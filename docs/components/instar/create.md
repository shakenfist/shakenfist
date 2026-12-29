# `instar create` — create a new empty disk image

`instar create` produces a new empty disk image in a target format. It is
the safe, sandboxed equivalent of `qemu-img create`: for every supported
format, `qemu-img info --output=json` on an `instar create`-produced
image matches `qemu-img info` on the corresponding `qemu-img create`
image, modulo a documented divergence whitelist (filename, actual-size,
vmdk per-invocation CIDs, vhdx log-size).

Raw output is host-only — `open(O_CREAT|O_TRUNC) + ftruncate` plus
optional preallocation — so it does not require KVM. A monolithicFlat or
twoGbMaxExtentFlat VMDK is written on the host too (see
[below](#monolithicflat) and [below](#twogbmaxextentflat)). Every other target
format runs the `create.bin` guest in the KVM sandbox and writes the
metadata via virtio-block.

A twoGbMaxExtentSparse VMDK is the one create where the host and the
guest each write part of the same image: the host decides how the disk
is cut into extents and how much room each extent's file gets, the
guest writes each extent's header and its two grain directories, and
the host writes the text descriptor afterwards. See
[below](#twogbmaxextentsparse).

## Synopsis

```
instar create [-f FMT] [OPTIONS] [-b BACKING [-F FMT] [-u]] \
              FILENAME [SIZE]
```

Common options:

```
  -f, --format <FMT>            raw | qcow2 | vmdk | vpc | vhdx
                                Default: raw
  -b, --backing <BACKING>       Backing file path (embedded verbatim)
  -F, --backing-format <FMT>    Backing file format hint
  -u, --backing-unsafe          Don't fail if backing isn't accessible
  -q, --quiet                   Suppress "Created: ..." line on success
      --output <FORMAT>         human (default) | json
  -o, --options <KEY=VALUE,...> qemu-img-style options (repeatable)
      --preallocation <MODE>    off | metadata | falloc | full
```

Per-target option flags (alternatives to `-o`):

```
  qcow2: --cluster-size, --refcount-bits, --extended-l2,
         --lazy-refcounts, --compat
  vmdk:  --subformat, --grain-size
  vpc:   --subformat, --block-size
  vhdx:  --subformat, --block-size
```

`SIZE` accepts a suffix from `{B,K,M,G,T,P,E}` and a decimal fraction
before any suffix but `B` (e.g. `1G`, `512M`, `1.5M`, `4608.5M`), which
is qemu-img's grammar. The suffix is case-insensitive, so `1g` is `1G`.
`B` is one byte, as is `b`, so a fraction with no suffix or a `b` suffix
is refused, as a fraction of a byte is not a size. A fraction that is
not a whole number of bytes is rounded to the nearest byte, with a half
rounding upwards. The resulting byte count is then rounded **up** to a
512-byte sector, which is the size the image records and the length a
raw file gets: `create -f raw x 1025` writes 1536 bytes, as `qemu-img
create` does for every format. A hexadecimal `SIZE` is accepted (`0x10` is 16 bytes),
without a multiplier suffix after it; see
[the size grammar](/components/instar/quirks/output/#the-size-grammar-on-the-command-line).
`SIZE` is required unless `-b BACKING` is given, in
which case it defaults to the backing file's virtual size. A monolithicFlat,
twoGbMaxExtentFlat or twoGbMaxExtentSparse VMDK
cannot have a backing file, so it always needs `SIZE`.

The full flag surface is reported by `instar create --help`.

## Target formats

| Target | Subformats             | Backing? | qemu-img info equivalence |
|--------|------------------------|----------|---------------------------|
| raw    | (host-only)            | No       | byte-equivalent (file size + zero-fill) |
| qcow2  | n/a                    | Yes      | info-equivalent (modulo refcount_bits, compat, zstd) |
| vmdk   | monolithicSparse, streamOptimized, monolithicFlat, twoGbMaxExtentFlat, twoGbMaxExtentSparse | Yes (monolithicSparse and streamOptimized only) | info-equivalent |
| vpc    | dynamic, fixed         | Yes (dynamic only) | info-equivalent (modulo CHS virtual_size rounding) |
| vhdx   | dynamic, fixed         | Yes (dynamic only) | info-equivalent |

A "No" in the *Backing?* column means the format cannot be created
*as a child* at all: `-b` / `-o backing_file` is rejected. Raw is the
only such target — it has no metadata to record a backing reference
in. vpc and vhdx may be used as the **parent** of a qcow2 or vmdk
child regardless of format, which is what `tests/test_create.py`'s
`test_vhdx_as_backing` exercises; they may now also be used as a
**child** of a parent of their own format — see the per-format
sections below. vpc's "Yes" is qualified because a differencing VHD
is necessarily `subformat=dynamic`: only a dynamic disk has the
header and BAT a parent reference lives in, so `-o subformat=fixed`
together with `-b` is refused. A fixed VHD is fine as the **parent**
of a differencing child.

The "info-equivalence" contract is verified by the cross-version baseline
matrix in `instar-testdata/expected-outputs/create-info-json/` across 80
qemu-img versions (6.0.0 through 10.2.0), exercised by
`tests/test_create.py`'s `TestCreateBaselineMatrix`.

The two split VMDK subformats are not in that matrix: its case list
(`CREATE_CASES` in `tests/test_create.py`, mirrored from the
generator in `instar-testdata`) carries no `twoGbMaxExtent*` entry.
They are held to the same 80 builds a different way, through
`tests/golden/qemu-create-pins.json`, which pins each build's
descriptor text and each extent's header fields and file length for
seven sizes per subformat; `tests/test_create_vmdk_split_flat.py` and
`tests/test_create_vmdk_split_sparse.py` compare instar against that
record, and additionally against the host's own `qemu-img` where one
is installed.

## Output format

Human (default):

```
Created: foo.qcow2 (format=qcow2, virtual_size=1073741824, unit_size=65536)
```

JSON (`--output=json`):

```json
{
    "format": "qcow2",
    "filename": "foo.qcow2",
    "virtual_size": 1073741824,
    "resolved_unit_size": 65536,
    "metadata_bytes_written": 196608,
    "file_size_after": 196608
}
```

`-q` (quiet) suppresses both forms on success and only prints errors.

## `-o key=value,...` reference

Repeatable; later `-o` invocations override earlier ones. Individual
flag values are overridden by matching `-o` keys when both are
specified.

### qcow2

Honoured:
- `size` (alternative to the positional `SIZE`)
- `cluster_size` (512..2 MiB power of two)
- `refcount_bits` — see Known divergences
- `extended_l2` (on|off; requires `cluster_size >= 16k`)
- `lazy_refcounts` (on|off)
- `compat` (0.10|1.1) — see Known divergences
- `compression_type` (zlib|zstd) — see Known divergences
- `preallocation` (off|metadata|falloc|full)
- `backing_file`, `backing_fmt` (alternative to `-b` / `-F`)

Rejected (future work):
- `data_file`, `data_file_raw`, `encrypt.*`

### vmdk

Honoured:
- `size`, `subformat`
  (monolithicSparse|streamOptimized|monolithicFlat|twoGbMaxExtentFlat|twoGbMaxExtentSparse)
- `backing_file`, `backing_fmt` (monolithicSparse and streamOptimized only;
  refused for monolithicFlat, twoGbMaxExtentFlat and twoGbMaxExtentSparse)
- `preallocation` (off|falloc|full; `falloc` and `full` are no-ops, `metadata` is refused)
- `zeroed_grain` (ignored for the sparse subformats, twoGbMaxExtentSparse
  included; `on` is refused for the flat subformats, as qemu-img refuses it)
- `grain_size` for the sparse subformats, twoGbMaxExtentSparse included —
  instar's own option, see the note below

Accepted and ignored: `adapter_type`, `hwversion`, `toolsversion`.

The capacity a sparse subformat records -- in the VMDK4 header and in the
descriptor's extent line -- is `SIZE` rounded up to a whole 512-byte
sector and no further, which is the figure qemu-img records: `qemu-img
create -f vmdk q.vmdk 16777728` writes capacity 32769. Until issue #904
the sparse path rounded on to the next grain and recorded 32896, claiming
up to a grain less a sector of address space that was never asked for.
The flat subformats always sized their extent to the sector, as the
monolithicFlat section below says.

Note: `grain_size` is instar's own extension, accepted for the sparse
subformats and refused for both flat ones, and qemu-img has no grain size
option at any subformat, so a non-default grain has no oracle. See
[VMDK `grain_size` is instar's own option, and qemu-img can only read the result](#vmdk-grain_size-is-instars-own-option-and-qemu-img-can-only-read-the-result)
for what was measured instead.

#### monolithicFlat

`-o subformat=monolithicFlat` and `--subformat monolithicFlat` are the
same request. The image is two files, written on the host with no guest:

- a raw extent, sized with `ftruncate` to `SIZE` rounded up to a whole
  512-byte sector (a 1000-byte request gives a 1024-byte extent, and a
  virtual size of 1024), and
- the text descriptor at `FILENAME`, naming the extent.

The extent is named the way qemu-img names it: the basename of
`FILENAME` is split at its last `.` and the extent is
`<prefix>-flat<postfix>` in the same directory (`out.vmdk` gives
`out-flat.vmdk`, `out.img` gives `out-flat.img`, `out` gives `out-flat`).
`instar convert` uses the same rule. Both files are replaced if they
exist.

The extent is sparse under every preallocation mode. qemu-img only
truncates it too, so `falloc` and `full` write what `off` writes. The
descriptor is the one `instar convert` writes, without qemu's DDB lines
and with a constant CID (see
[VMDK descriptors omit qemu's DDB lines](#vmdk-descriptors-omit-qemus-ddb-lines)).

Refused, before either file is opened:

| Request | Message |
|---|---|
| `-b` or `-o backing_file` | `create: vmdk monolithicFlat cannot have a backing file` |
| no `SIZE` | `create: vmdk monolithicFlat requires SIZE` |
| `-o zeroed_grain=on` | `create: vmdk monolithicFlat cannot enable zeroed_grain` |
| `--grain-size` or `-o grain_size` | `create: vmdk monolithicFlat has no grains, so it takes no grain size (got N)` |
| `preallocation=metadata` | `create: preallocation=metadata is not supported for vmdk` |
| an extent name holding `"`, CR or LF | `create: vmdk monolithicFlat cannot record the extent name "..." in its descriptor (it must be UTF-8 without '"', CR or LF)` |

qemu-img refuses the first, third and last too ("Flat image can't have
backing file", "Flat image can't enable zeroed grain", "Unsupported
preallocation mode: metadata"); it has no grain size option at all. It
writes any extent name verbatim (see
[VMDK flat extent names must fit the descriptor](#vmdk-flat-extent-names-must-fit-the-descriptor)). On
the metadata refusal qemu-img leaves a zero-byte descriptor behind;
instar leaves nothing. If a failure happens after a file has been opened
(the extent's name is taken by a directory, or the extent cannot be
sized), instar removes the files it created and leaves any that were
already there. A file it truncated before failing stays, empty: the
guarantee is that a file create did not make is not deleted, not that its
contents are preserved (qemu-img also leaves a truncated file behind).

On success, `--output json` reports the descriptor as `filename`, its
length as both `metadata_bytes_written` and `file_size_after`, and
`resolved_unit_size` 0.

#### twoGbMaxExtentFlat

`-o subformat=twoGbMaxExtentFlat` and `--subformat twoGbMaxExtentFlat` are
the same request. The image is a text descriptor at `FILENAME` plus one raw
extent per 2 GiB of virtual size, the last holding the remainder, all
written on the host with no guest. Each extent is sized with `ftruncate`, so
it is a hole: a 64-extent image of 2 GiB apparent length each allocates
almost nothing, and a split flat image costs its descriptor plus holes.

Extents are named from `FILENAME` the way qemu-img names them: the basename
is split at its last `.` and the extents are `<prefix>-f001<postfix>`
through `-f064<postfix>`, in the same directory (`out.vmdk` gives
`out-f001.vmdk`, `out-f002.vmdk` and so on). The descriptor is byte for byte
the one qemu-img 6.2.0 and later writes, including its disk database lines,
apart from the `CID`: qemu-img writes a random value there and instar writes
a constant one, so its output is reproducible. Builds from 6.0.0 to 6.1.1
differ by a single line — they write no `ddb.toolsVersion` and instar does;
see [VMDK descriptors omit qemu's DDB lines](#vmdk-descriptors-omit-qemus-ddb-lines).

Every extent is synced before the descriptor is created, so a `create` that
fails part-way leaves extent files with no descriptor, never a descriptor
naming extents that are not there. That ordering is for a failed create
rather than for a host crash: the containing directory is not synced, so
after a power loss the descriptor's directory entry can be on disk when an
extent's is not. On a failure, `create` removes the files it made and leaves
any that were already there.

Refused, before any file is opened:

| Request | Why |
|---|---|
| a `SIZE` needing more than 64 extents (over 128 GiB) | The limit is instar's own and qemu-img has none; the guest's extent table is a fixed 64-entry array. 128 GiB exactly is accepted. See [VMDK split flat create stops at 64 extents (128 GiB)](#vmdk-split-flat-create-stops-at-64-extents-128-gib). |
| a zero `SIZE` | A descriptor with no extent lines is one instar cannot read. |
| a derived extent that already exists | See below, and [VMDK split flat create refuses a pre-existing extent](#vmdk-split-flat-create-refuses-a-pre-existing-extent). |
| `-b` or `-o backing_file`, no `SIZE`, `-o zeroed_grain=on`, `--grain-size` or `-o grain_size`, `preallocation=metadata` | As for monolithicFlat, with the message naming twoGbMaxExtentFlat. |
| an extent name holding `"`, CR or LF | As for monolithicFlat. |

A pre-existing derived extent is refused and nothing at all is written, not
even the descriptor: the refusal happens before any file is opened. A
pre-existing descriptor is the other half of the asymmetry — a create that
proceeds overwrites it, as `create` has always promised for the path you
typed, while `out-f001.vmdk` and its siblings are paths instar derived, and
truncating files nobody named is not done silently.

The refusal is a deliberate divergence from qemu-img, which truncates a
pre-existing extent in place and succeeds. It is not unambiguously better;
the measurement, the exact message and the cost (a re-run of a failed
create needs the extent files removed by hand) are under
[VMDK split flat create refuses a pre-existing extent](#vmdk-split-flat-create-refuses-a-pre-existing-extent).

On success, `--output json` reports the descriptor as `filename`, its length
as both `metadata_bytes_written` and `file_size_after`, and
`resolved_unit_size` 0, as monolithicFlat does. The extents are not counted
in `file_size_after`: a 128 GiB image spread over 65 files reports the few
kilobytes of its descriptor, which is the only file `create` wrote bytes
into.

#### twoGbMaxExtentSparse

`-o subformat=twoGbMaxExtentSparse` and `--subformat twoGbMaxExtentSparse`
are the same request. The image is a text descriptor at `FILENAME` plus one
*sparse* VMDK per 2 GiB of virtual size, the last covering the remainder.
Each extent is a VMDK4 file of its own, with its own header, redundant
grain directory and primary grain directory, covering only its own span.

This is the only create whose work is divided between the host and the
guest. The host
cuts the disk into extents, reserves each extent's file enough room for
its span plus the metadata its geometry needs, and opens the extent
files as one virtio-block device whose address space is those files laid
end to end. The guest, which is where every binary format structure
instar writes is built, writes each extent's header and its two grain
directories through that device. The host then trims every extent to the
length its own metadata ends at, syncs it, and writes the descriptor
last — the descriptor is the only file that says what the other files
are, so a failure before that point leaves extent files that nothing
names rather than an image that is half there.

Extents are named from `FILENAME` the way qemu-img names them, with `-s`
where the flat subformat uses `-f`: the basename is split at its last `.`
and the extents are `<prefix>-s001<postfix>` through `-s064<postfix>`, in
the same directory (`out.vmdk` gives `out-s001.vmdk`, `out-s002.vmdk` and
so on). The descriptor carries the whole `ddb.*` block in the form
qemu 6.2.0 and later writes it, as the split flat descriptor does,
apart from the `CID`: qemu-img writes a random value there and instar a
constant one.

**A fresh extent's file is exactly its metadata**, because an empty image
allocates no grain: at the default 64 KiB grain a full 2 GiB extent is
327,680 bytes, a 1 GiB tail is 196,608, and the single extent of a 1 MiB
image is 65,536. Those are the lengths every pinned `qemu-img` build
writes, and an extent's file length is also its own header's
`overhead_sectors` × 512, which is where its first grain would have
started. The
grain table regions are not written at all — they would be zeros, and
`qemu-img` leaves them as holes too, so an extent of a `5G` image
allocates 12,288 bytes against `qemu-img`'s 12,288 (measured on ext4
with 4 KiB blocks; hole behaviour is the filesystem's property, and
`tests/test_create_vmdk_split_sparse.py` reports the filesystem it ran
on when the comparison fails).

Against the host's `qemu-img` 10.0.13 an image `instar` writes is byte
for byte the image `qemu-img create` writes: all three extents of a
`5G` image compare equal, and the descriptors differ only in the `CID`
and in the extent names the two output paths produced. `qemu-img info`
and `qemu-img check` accept it, and `qemu-img convert -O raw` reads the
whole virtual disk back as zeros.

`grain_size` is accepted, as it is for the other sparse subformats, and
is instar's own option; see the note above.

Refused, before any file is opened:

| Request | Why |
|---|---|
| a `SIZE` needing more than 64 extents (over 128 GiB) | As for twoGbMaxExtentFlat: the guest's extent table is a fixed 64-entry array, and an image instar cannot read back is not output worth writing. The message names twoGbMaxExtentSparse and says the limit is instar's own. |
| a zero `SIZE` | Refused by the generic `create: SIZE must be greater than zero` before the subformat is reached, and refused again below it, because a descriptor with no extent lines is one instar cannot read. `qemu-img create` accepts a zero size here and writes exactly that descriptor. |
| a derived extent that already exists | As for twoGbMaxExtentFlat, with the message naming twoGbMaxExtentSparse: instar derived that path rather than being given it. The descriptor is still overwritten by a create that proceeds, because that is the path the user typed. |
| `-b` or `-o backing_file` | `create: vmdk twoGbMaxExtentSparse cannot have a backing file`. An extent of a split image has nowhere to record a parent and this descriptor carries no parent fields, so a backing reference would be dropped in silence. |
| no `SIZE` | `create: vmdk twoGbMaxExtentSparse requires SIZE` |
| `preallocation=metadata` | `create: preallocation=metadata is not supported for vmdk`, as for every vmdk. `falloc` and `full` are accepted and write what `off` writes. |
| an extent name holding `"`, CR or LF | As for monolithicFlat. |

On success, `--output json` reports the descriptor as `filename` and its
length as `file_size_after`; `metadata_bytes_written` is the guest's
extent metadata and the descriptor together, since both are this image's
metadata, and `resolved_unit_size` is the grain. That is two differences
from the flat subformats, which report the descriptor's length twice and
a `resolved_unit_size` of 0 — a flat extent has no grain, and no bytes
pass through the guest. The human line therefore carries a `unit_size`:
`Created: out.vmdk (format=vmdk, virtual_size=5368709120,
unit_size=65536)`.

### vpc (VHD)

Honoured:
- `size`, at most 2040 GiB (`0xFF000000` sectors of 512 bytes), which
  is qemu's own `VHD_MAX_SECTORS`: `qemu-img create -f vpc` accepts
  exactly that size and refuses one sector more. The limit applies to
  both subformats, and a larger size is refused in the guest with the
  generic `create: virtual size out of range for format` rather than a
  size-specific message of the kind vhdx gets below.
- `subformat` (dynamic|fixed)
- `backing_file`, `backing_fmt` (alternative to `-b` / `-F`) — a VHD
  child with a parent is a *differencing* disk (`disk_type=4` plus a
  populated parent locator entry in the dynamic header). The guest
  reads the parent's identity — footer `uuid` and `timestamp` — off
  the parent itself and writes it into the child. The parent must
  itself be a VHD: format detection decides, not the `-F` hint, and a
  parent that detects as anything else (or a hint that contradicts
  detection) is refused with `ERROR_PARENT_FORMAT_MISMATCH`. Either
  subformat of VHD is acceptable as the parent — a fixed VHD carries
  its `conectix` cookie only in the trailing footer, and the parent
  probe reads the footer rather than trusting the first sector. The
  *child*, though, is necessarily dynamic: `subformat=fixed` with a
  backing file is refused ("invalid option for target format"),
  because a fixed VHD has no dynamic header to record a parent in.
  See [Backing-file semantics](#backing-file-semantics) below and the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page.

- `preallocation` (off|falloc|full; `falloc` and `full` are no-ops, `metadata` is refused)

Accepted but no size effect:
- `force_size`

### vhdx

Honoured:
- `size`, at most 64 TiB (70368744177664 bytes), the largest VHDX
  qemu-img creates. A larger size is refused before the output file is
  opened, so nothing is left behind (qemu-img leaves an empty file; see
  [A VHDX is at most 64 TiB, and its size is a multiple of 512](#a-vhdx-is-at-most-64-tib-and-its-size-is-a-multiple-of-512)):

  ```
  $ instar create -f vhdx big.vhdx 65T
  Error: "create: virtual size 71468255805440 exceeds the VHDX maximum of 64 TiB (70368744177664 bytes)"
  ```

  A size taken from a backing file is checked in the guest and refused
  with `backing file's virtual size exceeds the VHDX maximum of 64 TiB`.
  A size that is not a multiple of 512 is rounded up to one, as qemu-img
  does, because `VirtualDiskSize` must be a multiple of the logical
  sector size: `1073741825` records `1073742336`, and the `Created:`
  line reports the recorded size (the entry above covers both).
- `block_size` (1 MiB..256 MiB power of two). Unset, it is qemu-img's
  default for the size, which rises from 8 MiB to 64 MiB (the table is
  under
  [vhdx default `block_size` scales with the size, as qemu-img's does](#vhdx-default-block_size-scales-with-the-size-as-qemu-imgs-does)).
  The `Created:` line's `unit_size` reports the block size the image
  records.
- `preallocation` (off|falloc|full; `falloc` and `full` are no-ops, `metadata` is refused)
- `subformat` (dynamic|fixed). A fixed image sets the
  `LeaveBlocksAllocated` file parameter and has a BAT entry for every
  payload block. By default each entry is `PAYLOAD_BLOCK_ZERO`; with
  `block_state_zero=off` each is `PAYLOAD_BLOCK_FULLY_PRESENT`, at
  sequential offsets from the data start qemu-img uses. The file is
  sparse and as long as that data start plus the virtual size, so
  creating a large one is quick and allocates only the metadata. The
  data region is not written. A fixed image is refused in three cases:

  ```
  $ instar create -f vhdx -o subformat=fixed -b base.vhdx new.vhdx
  Error: "create: vhdx subformat=fixed cannot have a backing file"
  $ instar create -f vhdx -o subformat=fixed --preallocation metadata f.vhdx 1G
  Error: "create: preallocation=metadata is not supported for vhdx"
  $ instar create -f vhdx -o subformat=fixed big.vhdx 16T
  Error: "create: a fixed VHDX of 17592186044416 bytes needs a 17592198627328-byte file, which the filesystem holding 'big.vhdx' cannot store: File too large (os error 27)"
  ```

  The last is what a filesystem whose files top out at 16 TiB (ext4,
  for one) says, because the file is the virtual size plus the data
  start. No file is left behind; qemu-img leaves a small one (131152
  bytes, measured) and says "The image size is too large for file
  format 'vhdx'". At some sizes qemu-img writes a fixed image it
  cannot open again, and instar writes the same one; see the
  [VHDX partial last block](/components/instar/quirks/image-structure/#vhdx-partial-last-block-past-the-first-chunk) entry.
- `block_state_zero` (on|off, default on), which picks the state of a
  fixed image's BAT entries as above. Any other value is refused:
  `create: bad value 'bogus' for -o key 'block_state_zero' (expected on/off)`.
  It is parsed but changes nothing on a dynamic image, whose BAT stays
  `PAYLOAD_BLOCK_NOT_PRESENT`; that is also what qemu-img writes with
  `block_state_zero=off`.
- `backing_file`, `backing_fmt` — a VHDX child with a parent sets the
  `HasParent` file-parameter bit and writes a populated parent
  locator metadata item carrying the parent's active-header
  `DataWriteGuid`. The parent must itself be a VHDX, checked the same
  way as vpc above: detection decides, and a mismatch (or a
  contradicting `-F`) is refused with `ERROR_PARENT_FORMAT_MISMATCH`.
  See [Backing-file semantics](#backing-file-semantics) below and the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page.

Accepted but no size effect:
- `log_size`, which qemu-img honours; see
  [vhdx `log_size` is accept-ignored; qemu-img writes the log it is asked for](#vhdx-log_size-is-accept-ignored-qemu-img-writes-the-log-it-is-asked-for)

### raw

Honoured:
- `size`, `preallocation` (off|falloc|full)

Rejected:
- `preallocation=metadata` (raw has no metadata to preallocate)
- Any backing-file key (raw doesn't support backing)

## Backing-file semantics

This section describes `create` for the target formats that accept a
backing file: qcow2, vmdk, vpc and vhdx. Raw has no way to record one.

The user-typed path is embedded verbatim into the new image's metadata,
matching qemu-img: a relative path stays relative; an absolute path
stays absolute. This holds for qcow2, vmdk, and for the VHD parent
unicode name field, which is the field qemu and libvhdi resolve a VHD
parent through. It does **not** hold for the vpc/vhdx *locator* path
that records where a Hyper-V tool would look for the parent: a
relative path is normalised into the Hyper-V convention before being
written there (`/` becomes `\`, prefixed `.\`), while a POSIX-absolute
path is kept verbatim under the Windows-defined locator key, because
no honest Windows-style rendering of an absolute POSIX path exists.
See the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for
the rationale and the resulting path-length limits. The host resolves
the path **relative to the new image's directory** when opening the
backing file, so the resulting reference is portable across moves of
the parent.

A reference written in Windows convention is refused rather than
recorded, before any output file is opened: `C:\images\base.qcow2`,
`C:/images/base.qcow2`, the drive-relative `C:base.qcow2` and
`\\server\share\base.qcow2` all name no file on a POSIX host, and
chain discovery refuses such a reference when it reads one back, so
recording one would author an image whose chain neither instar nor
`qemu-img` can walk. `qemu-img create` writes it and leaves the
failure to whoever opens the image next; instar is deliberately the
stricter of the two here, as `rebase -b` is. A POSIX file genuinely
named `c:base.qcow2` is referenced as `./c:base.qcow2`, which the
classifier does not match. This is about the reference the *operator*
types: the Windows-convention locator a vpc or vhdx child records for
its parent is a rendering instar does itself, described above.

A backing file requires either `-F FMT` (explicit format hint) or `-u`
(unsafe; skip the accessibility check); newer qemu-img versions enforce
the same rule. `-u` is **not** a shorthand for
`-F raw` — it asserts nothing about the format at all. See
[`-u` is not `-F raw`](#-u-is-not--f-raw) below, which is the difference
that decides how a fixed VHD parent is sized. The hint is used as the
initial format guess; if
the backing file's first sector contradicts the hint via its magic
bytes, auto-detection wins and the metadata records the detected
format. A qcow2 child records that format as the name of the qemu
*driver* that reads it, from `ImageFormat::qemu_driver_name` — the
table `rebase` records from too — so a VHD backing is recorded as
`vpc`, and an ISO backing as `raw`, since qemu has no `iso` driver and
refuses to open an overlay that names one (instar wrote `iso` until
issue #972 was fixed). vpc and vhdx additionally require the parent to
be their own format — a vpc child needs a VHD parent, a vhdx child a VHDX one — and
refuse with `ERROR_PARENT_FORMAT_MISMATCH` otherwise, whether the
mismatch comes from detection or from an explicit `-F` that
contradicts it; qcow2 and vmdk are unaffected and continue to accept a
parent of any format they can detect. Three-level chains record only
the immediate parent — instar does not recurse to grandparents
(matches qemu-img). When the backing size would exceed the target
format's addressable range, `ERROR_BACKING_SIZE_TOO_LARGE` fires with
an actionable "try a larger cluster size" hint.

Every check reached through the backing probe — the differencing
refusal below, the parse check and format detection — now runs
whenever `-b` is given, including when an explicit `SIZE` is also
given. Previously `create -b <parent> child 64M` skipped all three
checks because the probe only ran to infer a missing size (#579).

Running the probe always does **not** mean every backing image must
be one the probe can size. It parses raw, qcow2, sparse VMDK, VHD
(either subformat) and VHDX; for anything else — vdi, qcow1, qed,
iso, luks, parallels, bochs, cloop, the VMDK v3 header, a VMDK text
descriptor as `monolithicFlat` produces, or a block device that
stats as zero-length — it reports the format it detected and no
size. That is only fatal where a size is actually needed: omit
`SIZE` and the create is refused, supply one and a qcow2 or vmdk
child is written as before, since those record a parent by path and
never ask it how big it is. A vpc or vhdx child is refused either
way — but with a diagnosis that distinguishes the two cases: a parent
of the wrong format is `ERROR_PARENT_FORMAT_MISMATCH`, while a parent
of the *right* format whose deeper structures will not parse (a VHD
missing its trailing footer, a VHDX with an unreadable region table)
is `ERROR_BACKING_PARSE_FAILED`, since telling the user their VHD is
not a VHD would be both false and unactionable.

### `-u` is not `-F raw`

`-u` is not a synonym for `-F raw` here. A fixed-subformat VHD keeps
no copy of its footer at offset 0, so header detection alone calls one
`raw`; instar falls back to reading the file's last sector for a VHD
footer, as `info`, `check` and `resize` all do, and sizes the parent
from `current_size` if it finds one. Any `-F` that positively asserts
a format suppresses that fallback — `-F raw` included, and `-F vpc`
excepted because it agrees with it — because that is the user
asserting what the file is, and it is also what the child records as
its backing format, so sizing from a footer while writing `raw` would
have the two disagree by the footer's 512 bytes. Detection reports
`raw` for anything it does not recognise as well as for a genuinely
raw file, so without this rule a raw parent whose last 512 bytes
happen to begin with `conectix` would be sized from those bytes even
under `-F qcow2`. Those bytes have to earn the promotion in any case:
the fallback verifies the footer's checksum, so a planted cookie no
longer makes a file a VHD parent, and no identity field is copied out
of it (see
[A `conectix` block is not a VHD footer on its own](#a-conectix-block-is-not-a-vhd-footer-on-its-own)).
`-u` asserts nothing about the
format (it only says "do not fail if the backing file is
inaccessible"), so the fallback still applies: `create -f qcow2 -b
fixed.vhd -u child.qcow2` sizes the parent from its VHD footer, while
`-F raw` on the same file sizes it from the file length. `-u` also
lets a fixed VHD be accepted as a vpc differencing parent without the
user naming a format.

A relative parent path is rewritten into a POSIX-*equivalent* form
rather than kept byte-for-byte: redundant leading `./` components and
repeated separators are collapsed before `/` is mapped to `\\`, so
`-b ./sub//parent.vhdx` emits the locator `.\\sub\\parent.vhdx`, and a
path that collapses to nothing (`./`) is refused. For vhdx this is
user-visible on the way back out, because the locator is the only
record of the path and so is what `info` reports: the child above
reports `sub/parent.vhdx`. A VHD child reports the path exactly as
typed, since `info` reads its parent unicode name field instead.

A differencing child **inherits its parent's virtual size**, and a
`SIZE` that disagrees with the parent is refused with
`ERROR_PARENT_SIZE_MISMATCH` rather than written. The child stores only
the blocks that differ and reads every other block from the parent at
the same offset, so a chain whose two images describe different disks
cannot be composed. Omitting `SIZE` is the right way to ask for a
differencing child. This bites most easily with a qemu-img-created
parent: qemu-img rounds a VHD's virtual size up to CHS geometry and
instar does not, so a parent qemu-img made as `64M` declares
67,125,248 bytes and `-b parent.vhd ... 64M` is a mismatch.

Two rules apply to the **parent path** a vpc or vhdx child records,
both covered in full in the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page:

- A relative path containing a literal backslash is refused with
  `ERROR_PARENT_PATH_NOT_REPRESENTABLE`. The locator holds a Windows
  path, so instar writes `/` as `\` when filling it, and a backslash
  already in the filename cannot be told apart from one instar
  produced. An absolute path keeps its POSIX bytes and is not subject
  to the rule.
- A relative path caps two code units shorter than an absolute one,
  because the `.\` prefix comes out of the same budget: 254 versus 255
  for VHD, 258 versus 260 for VHDX. Over the cap is
  `ERROR_PARENT_NAME_TOO_LONG`.

A **differencing VHD or VHDX is refused as a backing file**:

```
create failed: backing file is a differencing VHD or VHDX; create does
not support stacking a backing file on one
```

This has its own error code (`ERROR_BACKING_DIFFERENCING`) rather than
the generic `ERROR_BACKING_PARSE_FAILED`, because the backing header
parses perfectly well — the image is valid, `create` simply does not
support building an overlay on top of one. Their plain dynamic parents
are accepted normally.

Note that `convert`, `dd`, `compare`, `bench` and `rebase` do compose a
differencing VHD or VHDX against its parent elsewhere in instar, so an
overlay created outside instar on such a base — with `qemu-img rebase -u`,
for example — is readable through those operations today; this refusal is
`create`'s own restriction on what it will build, not a statement that
instar cannot read the result. See the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page.

## Preallocation modes

| Mode      | raw                   | qcow2                                                | vmdk / vpc / vhdx |
|-----------|-----------------------|------------------------------------------------------|-------------------|
| `off`     | `ftruncate` only      | header + L1 + refcount only                          | header + BAT only (monolithicFlat: a sparse extent) |
| `metadata`| rejected              | L1 + L2 + refcount populated; data region as a hole  | rejected |
| `falloc`  | `posix_fallocate`     | metadata mode + `posix_fallocate` on data region     | accepted, same as `off` |
| `full`    | `fallocate(ZERO_RANGE)` with `pwrite` fallback | metadata mode + zero-fill data region   | accepted, same as `off` |

For qcow2 metadata mode the L2 tables can total well over the guest's
8 MiB scratch limit at large virtual sizes, so the guest streams them
through a reusable single-cluster slot rather than packaging them into
the `MetadataPlan`. The host's `apply_preallocation` helper handles
`falloc` and `full` post-emission.

`falloc` and `full` on vmdk, vpc and vhdx are accepted and change nothing: the
image is the one `off` writes. That is qemu-img's behaviour, not a shortcut.
None of the three drivers lists a `preallocation` create option (see
`vpc_create_opts` in qemu 7.0.0's `block/vpc.c`); the key is consumed by the
file protocol that creates the image file (`raw_co_create_opts()` in
`block/file-posix.c`), which preallocates the empty file before the driver
writes anything. The committed `tests/golden/qemu-create-pins.json` records,
for all 80 qemu-img builds from 6.0.0, that `falloc` and `full` images equal
the `off` image in content and in allocated blocks. The host always tells
the guest `off` for these formats, so the result does not depend on the
guest ignoring the preallocation bits. `instar measure` takes the same
modes and refuses `metadata` the same way. `metadata` is refused
("Unsupported preallocation mode: metadata", from `handle_aiocb_truncate()`
in `block/file-posix.c`), and instar refuses it too, with
`create: preallocation=metadata is not supported for FORMAT`. By contrast,
`instar resize --preallocation falloc|full` on these formats does allocate
the newly appended region (see [format-coverage.md](/components/instar/format-coverage/)).

## What a failed create leaves behind

A failed `create` cleans up after itself, and only after itself.

**It removes only files it created.** A file that was already at the
output path is kept, whatever the failure was:

| The output path | After a failed create |
|---|---|
| did not exist | removed |
| held a file the user already had | kept, holding nothing it held before |
| named a device node, a FIFO or a symlink | left exactly as it was |

A file this run truncated and then kept holds none of what it held
before, because opening the output truncates it: it is empty if the
create failed before writing, and holds the part of the new image the
run wrote if it failed later. The guarantee is that `create` does not
delete a file it did not make, not that it preserves the contents of one
it overwrote -- that would mean copying the file aside before opening
it, which is a much larger promise, and not one `qemu-img create` makes
either: it also leaves a truncated file behind.

**Only a regular file is ever removed.** A block device, a character
device such as `/dev/null`, or a FIFO named as the output is a target
the invoking user supplied rather than a file this run made, so a failed
`create -f raw /dev/sdX` run as root leaves the device node where it
was. An output path that is a symlink is left alone too, along with
whatever it points at.

Both halves are one rule for every path: the raw writer, the
guest-written formats, the flat VMDK writers and the up-front sizing of
a fixed VHDX all open their output through the same bookkeeping and
clean up through the same helper. `convert`, `dd` and `copy` follow the
regular-file half as well -- see "What a failed conversion leaves
behind" in [convert.md](/components/instar/convert/).

The rule holds however the create failed, not only where it failed. The
guest-written formats open their output before they resolve a `-b`
backing file or build the guest's stub input, and both of those can fail
on their way out rather than through the error path at the end, so
`create -f qcow2 -b /nonexistent fresh.qcow2` used to leave the empty
output it had just created. The cleanup is armed when the output is
opened and disarmed as the run's last act instead, so there is no exit
it can be left out of. (`convert` learned the same thing from
[#849](https://github.com/shakenfist/instar/issues/849).)

A create that wrote its image and then could not flush it removes the
output, where a conversion keeps it: the two subcommands' rules differ
on that case and both are deliberate -- see "A flush that fails" in
[quirks/output.md](/components/instar/quirks/output/).

The multi-file VMDK subformats say more about which files they remove,
under [monolithicFlat](#monolithicflat),
[twoGbMaxExtentFlat](#twogbmaxextentflat) and
[twoGbMaxExtentSparse](#twogbmaxextentsparse).

## Known divergences from `qemu-img create`

The cross-version baseline matrix passes for the bulk of supported
options, but several categories of writer divergence are documented and
tracked as future work. The canonical list (with per-case rationale)
for the first three bullets is `KNOWN_WRITER_DIVERGENCES` in
`tests/test_create.py`; the Windows-convention and differencing bullets
have no entry there because there is no baseline to skip — qemu-img
cannot produce the output at all. The subsections after the list carry
the detail of each divergence, and of several not listed here.

- **VHD `virtual_size`**: qemu-img rounds up to the next CHS-aligned
  multiple, instar emits exact bytes; see
  [VHD `virtual_size` diverges from qemu-img by CHS rounding](#vhd-virtual_size-diverges-from-qemu-img-by-chs-rounding).
- **qcow2 `compat=0.10`**: the writer always emits `compat=1.1`, where
  qemu-img honours both; see
  [qcow2 `compat=0.10` is silently upgraded to `1.1`](#qcow2-compat010-is-silently-upgraded-to-11).
- **qcow2 `compression_type=zstd`**: the writer records `zlib` in the
  header regardless; see
  [qcow2 `compression_type=zstd` is accept-ignored](#qcow2-compression_typezstd-is-accept-ignored).
- **A Windows-convention `-b` is refused**: `C:\images\base.qcow2`,
  `C:/images/base.qcow2` and `\\server\share\base.qcow2` are refused
  before any output file is opened, where `qemu-img create` writes
  them. Deliberately stricter, for the reason given under
  "Backing-file semantics" above; `rebase -b` refuses the same
  spellings. No baseline entry, because nothing is produced to compare.
- **vpc / vhdx differencing children**: instar can create a
  differencing VHD or VHDX (`-b` with `-f vpc` / `-f vhdx`); qemu-img
  refuses to create either ("Backing file not supported for file
  format 'vpc'" / `'vhdx'`), so this is an instar-only capability with
  no qemu-img oracle to compare against. See the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page.

All `-o refcount_bits=` widths (1/2/4/8/16/32/64) are now written
correctly: `build_header` derives `refcount_order` from `refcount_bits`
and sub-byte widths pack LSB-first, so the produced files round-trip
through `instar check` and match `qemu-img` (instar #365).

### Raw `create` runs entirely host-side

`instar create -f raw` opens the output file with
`O_CREAT|O_TRUNC|O_RDWR`, calls `ftruncate(virtual_size)`, and
optionally applies `posix_fallocate` (`--preallocation falloc`)
or zero-fills via `fallocate(FALLOC_FL_ZERO_RANGE)` with a
`pwrite` fallback (`--preallocation full`). No KVM guest is
launched — raw has no metadata to emit, so the single-code-path
principle yields to a pure host-side shortcut. Every other target
format runs `create.bin` in the sandbox, and
[`resize`](/components/instar/resize/#raw-resize-runs-entirely-host-side) takes the same
shortcut for the same reason.

### VMDK descriptors omit qemu's DDB lines

A VMDK descriptor written by `qemu-img create` ends with a Disk Data Base:
`ddb.virtualHWVersion`, `ddb.geometry.cylinders`, `.heads` and `.sectors`,
`ddb.adapterType`, and from qemu 6.2.0 `ddb.toolsVersion`
(`tests/golden/qemu-create-pins.json` has the two groups either side of that
boundary). instar's descriptors stop at the `#DDB` comment for
monolithicFlat (from `create` and `convert`), for monolithicSparse and for
streamOptimized. The two split subformats are the exceptions, and the only
ones: `create -f vmdk -o subformat=twoGbMaxExtentFlat` and `-o
subformat=twoGbMaxExtentSparse`, and `convert -O vmdk --subformat
twoGbMaxExtentFlat` and `--subformat twoGbMaxExtentSparse`, each write a
descriptor carrying the whole `ddb.*` block in the form qemu 6.2.0 and later
writes it, matching the pin byte for byte apart from the CID. Retrofitting
those lines to the other subformats is #964. Either way `-o adapter_type`,
`hwversion` and `toolsversion` are accepted and change nothing — the split
descriptor's `ddb.*` values are constants too, not the values you pass.
`qemu-img info` reports the same image either way: the tests compare its
JSON for instar's and qemu's monolithicFlat images, ignoring only the CID
and allocation.

Every instar VMDK also carries the constant `CID=fffffffe` where qemu
writes a random one. That is the same missing identity source as the
all-zero VHD unique id (#566).

### VMDK flat extent names must fit the descriptor

A flat VMDK descriptor names each of its extents on a line of text, as
`RW <sectors> FLAT "<name>" 0`. qemu-img writes the name verbatim
(measured with qemu-img 10.0.13): a `"`, CR or LF in the output's
basename ends the quoted string or the line, so the descriptor names a
different file or gains lines of its own, and a non-UTF-8 name is
written as raw bytes. instar refuses the quote, CR and LF in `create`
and `convert`, before any file is opened, with `<op>: vmdk <subformat>
cannot record the extent name "..." in its descriptor` — naming
monolithicFlat or twoGbMaxExtentFlat, whichever was asked for. Under
twoGbMaxExtentFlat every extent name is derived from `FILENAME` by
inserting `-fNNN` before the last `.`, so a refused name is one the
output's own basename produced. It never sees a
non-UTF-8 name: its command line takes only UTF-8 arguments, and exits 2
with `invalid UTF-8 was detected in one or more arguments`. Its
descriptor reader requires UTF-8 too, so such an image could not be read
back.

### VMDK split flat create refuses a pre-existing extent

`create -f vmdk -o subformat=twoGbMaxExtentFlat` derives its extent
paths from `FILENAME` rather than being given them, and refuses to
overwrite one that already exists: `create: the vmdk
twoGbMaxExtentFlat extent '...' already exists; instar derived that
path rather than being given it and will not overwrite it, so nothing
has been written`. qemu-img truncates such a file in place and
succeeds — measured across all 80 static builds, where the planted
file comes back at the extent's length rather than its own, which is
what tells truncate-in-place from unlink-and-recreate. The refusal
happens before any file is opened, so a refused create leaves even the
descriptor untouched; the descriptor itself is still overwritten by a
create that proceeds, because that is the path the user typed. The cost
is that re-running a failed create in the same directory needs the
extent files removed by hand. `convert` to either split subformat does
not refuse: it empties a pre-existing extent in place, as qemu-img
does, and writes through a symlink at a derived extent path, emptying
its target, where `create` refuses it. See
[twoGbMaxExtentFlat](#twogbmaxextentflat).

### VMDK split flat create stops at 64 extents (128 GiB)

The guest's extent table is a fixed 64-entry array, so instar refuses a
twoGbMaxExtentFlat `SIZE` needing more than 64 extents of 2 GiB —
anything over 128 GiB — and says that the limit is its own rather than
qemu's. qemu-img has no such ceiling: it has been measured writing 1000
extents at 2000 GiB and 16384 at 32 TiB. An image instar could not read
back is not output worth writing, which is why this is a refusal rather
than a warning. The read side has the same ceiling, from the same array:
a descriptor declaring more extents than the table holds is refused on
input with `VMDK descriptor '...' declares N extents, more than the 64
the guest's extent table holds; refusing to read part of the image`.
`convert` to either split subformat stops at the same ceiling, for the
same reason. See [twoGbMaxExtentFlat](#twogbmaxextentflat).

### VMDK `monolithicSparse` omits the redundant grain directory and both copies of the grain tables

`qemu-img create -f vmdk` writes a sparse extent with four metadata
regions before any grain data: a redundant grain directory, that
directory's grain tables, the primary grain directory, and its grain
tables. The header says so — `flags` is 3, valid-newline together with
use-redundant-GD, and `rgd_offset` is sector 21 — and both copies of the
grain tables are present and zero-filled, with `overhead` reserving room
for all four regions. Measured on all 80 static qemu-img builds, 6.0.0
through 10.2.0, which write the same layout with the same 64 KiB grain.

`instar create -f vmdk` (and `convert -O vmdk`, whose default subformat
is the same) writes `flags` 1, `rgd_offset` 0 — no redundant directory —
and allocates no grain tables for either copy. So its primary grain
directory addresses tables that were never written, and its `overhead`
reserves no room for them. A fresh image's grain tables would read as
all-zero either way, which is why this has not surfaced as a read
failure, but the two files are not the same shape and a consumer that
trusts the directory offsets is reading past what the file reserved.

This is about the single-extent writer only, and it is the one sparse
writer instar has that diverges. Every extent of a
`create -f vmdk -o subformat=twoGbMaxExtentSparse` image carries
`flags` 3, a redundant directory at sector 21 and an `overhead` with
room for all four regions, and is byte for byte the extent `qemu-img`
writes. Neither qemu-img nor instar writes the grain table *regions*
out: they are holes in both writers' output, so the parity is on
allocation as well as on content, and that is why there is no entry
here for the regions instar's split sparse writer leaves unwritten.

Fixing it is #1082: `build_sparse_header` in the `vmdk` crate already
takes the redundant directory's offset as a parameter, and sets the
use-redundant-GD flag whenever it is non-zero, while the sparse geometry
computes every offset — so what is missing is the single-extent create
path passing a non-zero offset and writing both copies of the grain
tables, which is a small change. But it moves bytes in output already
written, so it wants its own baseline regeneration. #1081 adds the
missing `monolithicSparse` structure pin, without which nothing in CI
can compare this subformat at all; the measurement above came from a
one-off sweep across the static builds.
The region layout and its formula are in
[vmdk/vmdk-format.md](/components/instar/vmdk/vmdk-format/#sparse-extent-geometry).

### VMDK `grain_size` is instar's own option, and qemu-img can only read the result

`qemu-img create -f vmdk` has no grain or cluster size option at any
subformat: `-o help` lists none and `-o grain_size=` is an invalid
parameter. `--grain-size`, and `-o grain_size`, are instar's own
extension, accepted for every sparse subformat — monolithicSparse,
streamOptimized and twoGbMaxExtentSparse — as a power of two from
4 KiB to 64 KiB, and refused for both flat subformats, which have no
grains — the same outcome as qemu-img, which has no such option to
accept. So this is not a
divergence in output: at the only grain qemu-img can be asked for, the
default 64 KiB, instar writes what qemu-img writes. It is an option
qemu-img has no equivalent for, and the consequence worth knowing is
that **an image at any other grain has no oracle at all**, so nothing
in the pin set or the baseline matrix compares it.

What has been measured instead is that such an image is not
instar-only. `qemu-img` 10.0.13 opens a split-sparse image instar
created with `-o grain_size=4096`, reports `cluster_size: 4096` and the
5 GiB it was created with, reports no errors from `qemu-img check`, and
converts it to a raw byte-identical to the raw of qemu's own
64 KiB-grain image of the same size. On images of the same shape built
by hand before instar could write one, the same version also took
`qemu-io` writes across an extent boundary and read the patterns back
with `check` still clean, and grains of 8192, 16384 and 32768 behaved
as 4096 did.

That is **one qemu-img version**, not the 80 builds
(6.0.0 through 10.2.0) the create pins cover, and it could not be
otherwise: a pin records what qemu-img writes, and qemu-img cannot be
asked to write the image a pin would compare against. Treat a
non-default grain as measured against the qemu-img that was tested and
unmeasured against the rest. The 64 KiB default needs none of this
caveat.

### VHD `virtual_size` diverges from qemu-img by CHS rounding

`qemu-img create -f vpc` rounds the requested `virtual_size` up to the next
CHS-aligned multiple (legacy VHD geometry layout); `instar create -f vpc`
emits exact bytes. The divergence is typically < 256 KiB across the
supported size range. Both files are valid VHDs — the difference surfaces
only in the `virtual-size` field reported by `qemu-img info`. The
`tests/test_create.py::KNOWN_WRITER_DIVERGENCES` skips every affected case;
closing this gap is documented future work.

### qcow2 `compat=0.10` is silently upgraded to `1.1`

The writer hardcodes `compat=1.1` in the header. qemu-img
honours `compat=0.10` for compatibility with pre-3.0 qemu
releases. instar always emits the v3 header. Future work.

### qcow2 `compression_type=zstd` is accept-ignored

The `-o compression_type=zstd` option is accepted at parse
time but the header records `zlib` regardless. A fresh image
has no compressed cluster data so the field-only divergence
has no functional impact — the discrepancy only surfaces in
`qemu-img info`'s `format-specific.data.compression-type`
field. Future work: drop the accept-ignore and emit the zstd
header bit so a subsequent convert / write into the image can
emit zstd-compressed clusters. qemu-img switches over to the zstd
cluster encoder when zstd is requested.

### vhdx default `block_size` scales with the size, as qemu-img's does

With no `-o block_size` (or `--block-size`), `instar create -f vhdx`,
`convert -O vhdx`, `dd -O vhdx` and `measure -O vhdx` choose the block
size qemu-img does, from the virtual size rounded up to 512 bytes, each
threshold a strict `>` (`vhdx_co_create`, qemu 7.0.0 `block/vhdx.c`):

| Virtual size | Block size |
|--------------|------------|
| up to 1 GiB | 8 MiB |
| above 1 GiB, up to 100 GiB | 16 MiB |
| above 100 GiB, up to 32 TiB | 32 MiB |
| above 32 TiB, up to the 64 TiB limit | 64 MiB |

`tests/golden/qemu-create-pins.json` records each side of every threshold
on all 80 pinned qemu-img builds (6.0.0 to 10.2.0), and every build
agrees. instar used 32 MiB at every size until #645, so a VHDX it wrote
then has larger blocks than qemu-img would give it below 100 GiB, and
smaller ones above 32 TiB. Both are valid; only `qemu-img info`'s
`cluster-size` shows the difference. `measure -O vhdx` of a source image
chooses from the source's virtual size, as `convert` does.

### A VHDX is at most 64 TiB, and its size is a multiple of 512

qemu-img creates no VHDX larger than 64 TiB (70368744177664 bytes):
`vhdx_co_create` (qemu 7.0.0, `block/vhdx.c`) refuses a larger size with
"Image size too large; max of 64TB", a strict `>`, so 64 TiB itself is
accepted. instar applies the same limit to every VHDX it writes, in
`create`, `convert`, `dd`, `measure -O vhdx` and `resize`. Where the
host knows the size it refuses with `<op>: virtual size N exceeds the
VHDX maximum of 64 TiB (70368744177664 bytes)` before it opens or creates
the output; a size learnt only in the guest (a `create -b` that takes
its size from the parent, a source `measure` reads) is refused there,
by the shared VHDX layout, before anything is written.

The one difference is what a refusal leaves behind. qemu-img creates the
output file before the VHDX driver checks the size, so a refused
`create` leaves a zero-length file (measured with qemu-img 10.0.13, and
with the 6.0.0 and 10.2.0 static builds); instar leaves nothing, whether
the host refuses or, for `create -b`, the guest does. `convert` and `dd`
also check the size in the guest, after the host has created the output,
but from a size no larger than the one the host has already accepted, so
that check refuses nothing from the command line; were it to, it would
leave the empty output, as any convert the guest fails does (#849).

The limit is a rule for creating an image, not for opening one: qemu
does not check it on open, and nor do instar's readers. `info`, `check`
and `measure -O qcow2` read a VHDX that claims more than 64 TiB, and
`convert` to another format does not refuse one.

qemu-img also rounds a requested size up to a multiple of 512
(`vhdx_co_create_opts`, "Silently round up sizes"), because
`VirtualDiskSize` must be a multiple of the logical sector size. instar
does the same in `create` (`1073741825` records `1073742336`) and sizes
`measure -O vhdx` from the rounded size, which is what `convert` and
`dd` already declared. The thresholds of the limit and of qemu's
default block size are all multiples of 512, so rounding never changes
which side of one a size falls.

### vhdx `log_size` is accept-ignored; qemu-img writes the log it is asked for

`instar create -f vhdx -o log_size=N` accepts the key and ignores the
value: the arm for it in `parse_create_o_options` neither stores nor
parses what it is given. The writer's log is a constant, `LOG_LENGTH`
in the vhdx crate, fixed at 1 MiB, and `BAT_OFFSET` is `LOG_OFFSET`
plus it, so every VHDX instar writes carries qemu's default log size
whatever `-o` asked for.

qemu-img honours the option. Measured with the pinned static build of
qemu-img 10.2.0 at a 16 MiB and a 4 GiB virtual size — the two sides of
the 8 MiB / 16 MiB default block-size boundary, so the result is not an
artefact of one geometry — and re-run on all 80 pinned builds from
6.0.0 to 10.2.0, which agree with it:

```
$ qemu-img create -f vhdx default.vhdx 16M
Formatting 'default.vhdx', fmt=vhdx size=16777216 log_size=1048576 block_size=0
$ qemu-img create -f vhdx -o log_size=2M two.vhdx 16M
Formatting 'two.vhdx', fmt=vhdx size=16777216 log_size=2097152 block_size=0
```

Structurally compared with `tests/helpers/vhdx_structure.py`, three
fields move and only these three:

| Field | default | `log_size=2M` | `log_size=4M` |
|-------|---------|---------------|---------------|
| header `LogLength` | 1048576 | 2097152 | 4194304 |
| `bat` region offset, in both region tables | 2097152 | 3145728 | 5242880 |
| `metadata` region offset, in both region tables | 3145728 | 4194304 | 6291456 |
| file length | 8388608 | 9437184 | 11534336 |

The header's `LogOffset` stays at 1 MiB, both regions keep their 1 MiB
lengths, the metadata items keep their offsets, and every BAT entry is
unchanged: the log grows in place and pushes what follows it along.
`vhdx_create_new_headers` writes the requested size into the header's
`log_length`, and the new region table places the BAT at
`ROUND_UP(VHDX_HEADER_SECTION_END + log_size, MiB)` (qemu 7.0.0
`block/vhdx.c`). The 4 GiB virtual size gives the same four numbers.

Two values a user will try:

* **A value that is not a multiple of 1 MiB is rounded up, not
  refused.** `-o log_size=524288` and `-o log_size=1000000` both record
  `LogLength` 1048576 and produce a file structurally identical to the
  default; `-o log_size=1536K` and `-o log_size=1572864` both record
  2097152. `vhdx_co_create_opts` rounds the option up to a whole MiB
  before the validity check sees it.
* **`log_size=0` is refused, and leaves a zero-length file behind**, as
  a size over the 64 TiB limit does:

```
$ qemu-img create -f vhdx -o log_size=0 zero.vhdx 16M; echo "exit $?"; stat -c %s zero.vhdx
Formatting 'zero.vhdx', fmt=vhdx size=16777216 log_size=0 block_size=0
qemu-img: zero.vhdx: Log size must be a multiple of 1 MB
exit 1
0
```

The message names the multiple rather than the floor because the
rounding has already happened: zero rounds up to zero, which is then
below the 1 MiB minimum. `-o log_size=5G` is refused too, with "Log
size must be smaller than 4 GB", and also leaves the empty file; a
non-numeric value is refused by option parsing before the file is
created, with "Parameter 'log_size' expects a non-negative number below
2^64". Every one of the 80 pinned builds refuses the first two
identically (measured; the quoted text is 10.2.0's).

For a user: instar accepts every value qemu-img accepts, and the ones
it refuses as well, and writes the same default-log image for all of
them. An instar image created with `-o log_size=2M` is therefore not
the image qemu-img creates with it — at a 16 MiB virtual size it is
1 MiB shorter and its BAT and metadata regions sit 1 MiB earlier — and
`instar create -f vhdx -o log_size=0` succeeds where qemu-img exits 1.
Both images are valid, `qemu-img check` passes on each, and no reader
sees a difference in the data; only the region offsets and the declared
log length differ. `convert` is outside this entry: it parses no `-o`
at all and takes `--subformat`, so there is no way to ask it for a log
size. `measure -O vhdx` accept-ignores the key as well, and that one
has no qemu-img counterpart to diverge from — qemu-img cannot measure
VHDX on any pinned build ("Block driver 'vhdx' does not support size
measurement", measured on all 80) — and instar's measured numbers match
instar's own writer, which always uses the 1 MiB log. Honouring
`log_size` is future work.

### dynamic vhdx ignores `block_state_zero`; qemu-img's default writes a different BAT

A fixed image is the documented case, in [convert.md](/components/instar/convert/) and
in
[VHDX partial last block](/components/instar/quirks/image-structure/#vhdx-partial-last-block-past-the-first-chunk).
This entry is the dynamic one, where the option looks like a no-op and
is one for instar only.

`instar create -f vhdx -o subformat=dynamic,block_state_zero=off` is
accepted: `parse_create_o_options` parses the value for both
subformats, deliberately, because qemu-img refuses a non-boolean for
both, and only a fixed create reads the result — the fully-present
create flag is set only when `is_vhdx_fixed_create` holds. A dynamic
image instar writes therefore has every payload BAT entry
`PAYLOAD_BLOCK_NOT_PRESENT` whichever way the option is set, or if it
is absent (`VhdxCreateOpts::block_state_zero` in
`src/crates/create/src/lib.rs`).

qemu-img does not ignore it on a dynamic image. Measured with the
pinned static build of qemu-img 10.2.0, at a 16 MiB and a 4 GiB virtual
size; `stat -c %b` is the 512-byte blocks the filesystem has allocated:

```
$ qemu-img create -f vhdx -o subformat=dynamic on.vhdx 16M
$ qemu-img create -f vhdx -o subformat=dynamic,block_state_zero=on explicit-on.vhdx 16M
$ qemu-img create -f vhdx -o subformat=dynamic,block_state_zero=off off.vhdx 16M
$ stat -c '%n %s %b' on.vhdx explicit-on.vhdx off.vhdx
on.vhdx 8388608 2472
explicit-on.vhdx 8388608 2472
off.vhdx 8388608 424
```

Structurally compared with `tests/helpers/vhdx_structure.py`, the
option absent and `=on` are identical, and `=off` differs in exactly
one field:

```
bat run 0: 2 x payload ZERO from entry 0, offset 0 stride 0
        != 2 x payload NOT_PRESENT from entry 0, offset 0 stride 0
```

Every payload BAT entry is `PAYLOAD_BLOCK_NOT_PRESENT` (state 0)
instead of `PAYLOAD_BLOCK_ZERO` (state 2). The file length, the log,
both region tables, the metadata items, the block size and the BAT
entry count are all unchanged. The 4 GiB virtual size shows the same
one difference over its 256 payload entries. All 80 pinned builds from
6.0.0 to 10.2.0 produce the same three allocation figures for these
three commands, so this is not version-dependent.

Nothing a reader of the contents sees changes: both images convert to
16 MiB of zeros (`qemu-img convert -O raw` of each, compared against
`/dev/zero`, measured on 10.2.0), both pass `qemu-img check`, and
`qemu-img map --output=json` calls the whole disk one `data: true`
extent either way — it does not consult the BAT state, which is the
divergence recorded for
[VHDX zero-state blocks in `map`](/components/instar/map/#vhdx-blocks-in-a-zero-state-are-reported-as-zero-true).
What changes is how much of the file is allocated, because an all-zero
BAT region stays a hole: `qemu-img info` reports `disk size: 1.21 MiB`
for the zero-state image and `212 KiB` for the not-present one, on the
ext4 filesystem these were measured on. instar's reader tells the two
apart as well: `classify_vhdx_bat_entry` reports a `ZERO` block as a
zero-but-allocated extent and a `NOT_PRESENT` block as a hole.

For a user: instar and qemu-img agree at `block_state_zero=off`, where
both write not-present entries, and differ at the default and at
`=on`, where qemu-img's payload BAT entries are zero-state and
instar's are still not-present. The two read identically and both are
valid, so nothing downstream breaks, but they are neither byte-equal
nor structurally equal, and qemu-img's allocates the BAT region where
instar's leaves it sparse. `convert` is outside this entry: it parses
no `-o`, and its `--subformat dynamic`
has no block-state switch. `measure -O vhdx` accept-ignores
`block_state_zero` for either subformat, which changes no measured
number — a fixed target is dense either way, and qemu-img cannot
measure VHDX at all. Writing zero-state entries for a dynamic image
unless `block_state_zero=off` is given, as qemu-img does, is future
work.

### A `conectix` block is not a VHD footer on its own

A VHD footer is identified by its `conectix` cookie and by its own
checksum: the one's complement of its other 508 bytes, stored at footer
offset 64. instar verifies both wherever it is about to *act* on a
footer's fields — chain reads, `info`, `resize`, and the last-sector
probe that promotes an apparently-raw file to vpc — because the cookie
is eight bytes of payload that any file can hold by accident or by
design, while the checksum is the only field in a footer that constrains
the rest of it.

The two probes differ, as qemu's do. A cookie at offset 0 makes a file a
VHD by probe whatever its checksum says, and the reader then refuses it:
calling it raw instead would not be a refusal but a verdict every
operation acts on. (Measured, on an earlier revision that did exactly
that: `convert` of such a dynamic VHD exited 0 and wrote the VHD's own
footer, dynamic header and BAT out as disk content.) The last-sector
probe verifies before promoting, because a fixed VHD keeps no copy at
offset 0 and a planted tail is the only evidence there is.

Consequences, measured against qemu-img 10.0.13 and libvhdi 20240509:

| Image | instar | qemu-img | libvhdi |
|---|---|---|---|
| dynamic VHD, footer copy at 0 fails its checksum | refused ("Incorrect header checksum") | refused ("Incorrect header checksum") | sound |
| differencing VHD, footer copy at 0 fails its checksum | refused ("Incorrect header checksum") | cannot read differencing VHD | sound |
| fixed VHD, trailing footer fails its checksum | reported as `unknown`, i.e. not a VHD | reported as `raw` | sound |
| a raw file whose last sector begins with `conectix` | stays raw | stays raw | — |
| dynamic VHD, *trailing* footer fails its checksum (copy at 0 is sound) | opens | opens | sound |
| differencing VHD, *trailing* footer fails its checksum (copy at 0 is sound) | opens | cannot read differencing VHD | sound |

A VHD whose footer copy at offset 0 carries the cookie and a bad
checksum is refused rather than read from the trailing footer instead.
The fallback to the tail exists for a fixed VHD, which keeps no copy at
offset 0 at all; using it for a *bad* copy would open an image qemu will
not touch, with the image's two footers disagreeing about its geometry.

Every operation says so in qemu's words. The refusal is raised by name
from the reader, so `info`, `map`, `measure` and `convert` all print
`Could not open 'X': Incorrect header checksum`, as qemu-img does for
each of them. `map` used to say `source format unrecognised` and
`measure` `source image is unsupported format` -- for an image whose
format was recognised and then refused.

`check` is the exception, and deliberately: it parses a footer without
verifying it, so that it can decode a corrupt one and report
`VHD footer checksum mismatch` as a finding. A reader that refuses the
image cannot tell the user what is wrong with it.

libvhdi disagrees with both: `vhdiinfo` reports a VHD whose footer
checksum is wrong as a sound disk, whichever footer it is. For a footer
qemu-img does read, qemu-img is the one instar follows. For a
differencing VHD neither oracle backs the refusal: qemu-img cannot read
one at all, and libvhdi, instar's oracle for differencing VHD, reads the
bad copy as sound. instar refuses it anyway, for the same reason as the
dynamic case: the copy at offset 0 is where every field a reader acts
on comes from, including the parent identity, and a differencing child
is the one image where those fields choose which *other* file is read.
`TestVhdFooterCopyChecksum` in `tests/test_differencing.py` pins all of
it.

### VHD fixed subformat carries footer-only metadata

`instar create -f vpc -o subformat=fixed FILENAME SIZE` produces a file of
`SIZE + 512` bytes — zero data plus a 512-byte footer at end-of-file. The
footer is the only metadata. `qemu-img info` without an explicit `-f` flag
auto-detects the file as `format=raw` because the leading bytes carry no
magic; pass `-f vpc` explicitly to surface the vhd format. This is qemu's
native behaviour and not a bug in either tool. The baselines were recorded
without `-f`, so the matrix comparison naturally agrees on both sides.

## Future work

- VHD CHS-geometry round-trip matching (close the `virtual_size`
  divergence).
- qcow2 `compat=0.10` honouring.
- zstd-aware qcow2 create (drop the accept-ignore; emit the zstd
  header bit).
- qemu's DDB lines (`ddb.virtualHWVersion`, `ddb.geometry.*`,
  `ddb.adapterType`, `ddb.toolsVersion`) in the monolithicSparse,
  streamOptimized and monolithicFlat descriptors, which stop at the
  `#DDB` comment where the two split subformats write the whole block,
  and honouring `adapter_type`, `hwversion` and `toolsversion` rather
  than accepting and ignoring them.
- `--object OBJDEF` and `encrypt.*` for LUKS-encrypted create —
  pair with the existing convert-side passphrase plumbing.
- Atomic-rename safety: write to `FILENAME.tmp` and `rename()` on
  guest success, so a guest crash mid-emission doesn't leave a
  partial file.
- Refactor convert to call into `crates/create/` for the metadata
  emission step.

For the per-format metadata layouts implemented today, see
`src/crates/create/src/lib.rs` (the `plan_qcow2` / `plan_vmdk` /
`plan_vhd` / `plan_vhdx` functions). For the divergence-whitelist
applied during JSON comparison, see `tests/helpers/info_json.py`.

## Examples

Create a 1 GiB qcow2 with default options:

```
instar create -f qcow2 disk.qcow2 1G
```

Same but with extended L2, which needs a cluster size of at least 16 KiB
so that its 32 subclusters are 512 bytes or more:

```
instar create -f qcow2 -o cluster_size=16k,extended_l2=on disk.qcow2 1G
```

Create a vmdk with the stream-optimised subformat:

```
instar create -f vmdk -o subformat=streamOptimized disk.vmdk 1G
```

Create a 16 MiB fixed VHD (footer-only metadata at end of file):

```
instar create -f vpc -o subformat=fixed disk.vhd 16M
```

Create a 1 GiB vhdx. With no `block_size` it gets qemu-img's default
for the size, 8 MiB here; the default rises to 16 MiB above 1 GiB,
32 MiB above 100 GiB and 64 MiB above 32 TiB (see
[vhdx default `block_size` scales with the size, as qemu-img's does](#vhdx-default-block_size-scales-with-the-size-as-qemu-imgs-does)):

```
instar create -f vhdx disk.vhdx 1G
```

Create a vhdx with an explicit 32 MiB block size:

```
instar create -f vhdx -o block_size=32M disk.vhdx 1G
```

Create a qcow2 child image with a backing reference (virtual_size
defaults from the parent):

```
instar create -f qcow2 -b parent.qcow2 -F qcow2 child.qcow2
```

Create a differencing VHD child (the parent's identity is read off the
parent and the virtual size defaults from it):

```
instar create -f vpc -b parent.vhd -F vpc child.vhd
```

Create a raw image with `falloc` preallocation (reserves blocks
without writing them):

```
instar create -f raw --preallocation falloc disk.raw 1G
```

JSON output for scripting:

```
instar create -f qcow2 --output json disk.qcow2 1G
```
