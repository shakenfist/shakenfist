# `instar resize` — change a disk image's virtual size

`instar resize` changes the virtual size of an existing disk image
in place. It is the safe, sandboxed equivalent of `qemu-img resize`,
with byte-equivalent post-resize `qemu-img info` output for raw and
qcow2 across every qemu-img version 6.0.0 through 10.2.0, plus
instar-only resize support for vmdk, vpc (VHD), and vhdx, which
`qemu-img resize` rejects.

Raw resize is host-only (`open(O_RDWR) + ftruncate` plus optional
preallocation post-pass). Every other format runs the `resize.bin`
guest in the KVM sandbox, which reads the existing header, plans the
metadata mutation, and applies the patches via virtio-block.

## Synopsis

```
instar resize [OPTIONS] FILENAME [+-]SIZE[bkKMGTPE]
```

Common options:

```
  -f, --format <FMT>           raw | qcow2 | vmdk | vpc | vhdx
                               Default: auto-detect from the existing
                               file's magic bytes
      --shrink                 Allow the new size to be smaller than
                               the current size (qcow2 + raw only)
      --preallocation <MODE>   off | metadata | falloc | full
                               Default: off
  -q, --quiet                  Suppress "Image resized." on success
      --output <FORMAT>        human (default) | json
```

The full flag surface is reported by `instar resize --help`.

## End-spec grammar

The SIZE positional accepts three forms, matching `qemu-img resize`:

| Form     | Effect                                                  |
|----------|---------------------------------------------------------|
| `64M`    | Absolute: set virtual size to 64 MiB.                   |
| `+1G`    | Additive: `current_virtual_size + 1 GiB`.               |
| `-512M`  | Subtractive: `current_virtual_size - 512 MiB`.          |

Suffix multipliers: `B`/`b`=1, `k`/`K`=1024, `M`=1024², `G`=1024³,
`T`=1024⁴, `P`=1024⁵, `E`=1024⁶. An absent suffix is bytes, and so is
`b` — qemu-img's `b` is one byte, not qemu-io's 512-byte block, so
`4096b` is 4096 bytes and shrinks a 1 MiB image.

A decimal fraction may precede any suffix that scales: `+1.5M`,
`20.5M` and `.5G` are all accepted, and so is `1.M`. A fraction with
no suffix, or with `B`/`b`, is refused, because a fraction of a byte
is not a size. A fraction that is not a whole number of bytes rounds
to the nearest byte, halves upwards.

A hexadecimal size is accepted, without a multiplier suffix after it:
`+0x1000` adds 4096 bytes, and `+0x10M` is refused. See
[docs/quirks.md § The size grammar on the command line](/components/instar/quirks/#the-size-grammar-on-the-command-line)
for the full grammar and the places it differs from qemu-img.

A VHD resize is relative to the size the footer declares, which for a
Virtual PC image can be more than the virtual size `info` reports: the
creator-application rule `info`, `map` and `measure` apply resolves a
`vpc `-written footer down to what its CHS geometry addresses, and
`resize` does not. So typing the size `info` printed is a shrink, and
`+1M` grows from a size that is not shown anywhere. `qemu-img` refuses
to resize a VPC image at all, so there is no oracle either way; the
reasoning is in
[docs/quirks.md § VHD Virtual Size Calculation](/components/instar/quirks/#vhd-virtual-size-calculation).

The resolved size must be a whole sector for every format but raw --
512 bytes for qcow2, vmdk and vhd, and a VHDX's own logical sector
size, because each records its size in sectors:

```
$ instar resize disk.qcow2 33554433
Error: "resize: the new size must be a multiple of 512"
```

Nothing is written, and `qemu-img resize` refuses the same request on
a qcow2 ("The new size must be a multiple of 512"). A raw image takes
any byte count, as it does under qemu-img: it has no metadata to keep
aligned, so `instar resize -f raw disk.raw 33554433` leaves a file of
exactly 33554433 bytes.

`create` is deliberately more forgiving than `resize` here: `instar
create -f vhdx x 33554433` succeeds, because qemu's `vhdx_co_create_opts`
rounds a requested size up to a sector and instar matches it, while
`instar resize -f vhdx x 33554433` fails. The asymmetry is the safer
pair of the two defaults -- a create has no data to lose, so rounding
is a courtesy, whereas rounding a resize down would silently discard
what lies past the rounded size and rounding it up would hand back a
disk bigger than the one asked for. See the VHDX and VHD create-rounding
entries in [quirks.md](/components/instar/quirks/) for the rounding `create` applies.

A subtractive end-spec implies shrink, but `--shrink` must still be
passed explicitly — it documents the user's intent to discard data
beyond the new EOF.

## Target formats

| Target | Grow | Shrink         | Preallocation modes              | Notes                              |
|--------|------|----------------|----------------------------------|------------------------------------|
| raw    | ✓    | ✓              | off, falloc, full                | host-only (truncate + post-pass)   |
| qcow2  | ✓    | ✓ (`--shrink`) | off, falloc, full (metadata gap) | L1 + refcount-table grow           |
| vmdk   | ✓    | reject         | off, falloc, full                | monolithicSparse only              |
| vpc    | ✓    | reject         | off, falloc, full                | dynamic + fixed grow               |
| vhdx   | ✓    | reject         | off, falloc, full                | dynamic only; two-header dance     |

For raw and qcow2, the post-resize `qemu-img info --output=json`
matches `qemu-img resize` byte-for-byte across every shipped
qemu-img version (verified by the cross-version baseline matrix in
`instar-testdata/expected-outputs/resize-info-json/` and exercised
by `tests/test_resize.py:TestResizeBaselineMatrix`). For vmdk / vpc
/ vhdx — formats `qemu-img resize` does not support — the
post-resize state is verified by `tests/test_resize.py:TestResize
Consistency` (instar resize → instar info → instar check).

**A backed qcow2 overlay resizes like any other.** Growing an
overlay without touching its shared base is one of the commonest
resize shapes, and `qemu-img resize` has always allowed it. The
resize rebuilds the whole header cluster, so the guest reads the
overlay's backing reference out of the image -- the path bytes and
the backing-format record -- and the rebuild writes both back. A
reference that cannot fit the rebuilt header cluster is refused by
name rather than silently dropped; see the resize section of
[quirks.md](/components/instar/quirks/) for that case and for what happens to an
overlay that records no backing format.

**A qcow2 shrink keeps the size it was given.** The header records
the requested size, not a cluster-aligned version of it, as qemu does:
shrinking a 10 MiB image to 5 MiB + 4096 reports a virtual size of
5246976, which is not a multiple of the 64 KiB cluster. Only whole
clusters are discarded, so the cluster holding the new last byte stays
allocated. A size inside the first cluster is a size like any other --
`--shrink` to 4096 on a 64 KiB-cluster image gives a 4096-byte disk --
and only a size of zero is refused.

The kept cluster's tail is left as it was. Shrinking past the middle of
a cluster and then growing back exposes the bytes that were above the
new size again, rather than zeros, because the shrink discards whole
clusters and writes nothing into the one it keeps. qemu-img does the
same, measured on 10.0.13: a 10 MiB qcow2 holding `0xa5` across 6 MiB,
shrunk to 5246976 and grown back to 10 MiB, reads `0xa5` for all 61440
bytes from 5246976 to the end of that cluster under both tools. A grow
*past* the old EOF still reads as zeros, which is what the plan's
zero-check covers.

**Image-size ceiling.** qcow2 grow is bounded only by what the
filesystem can hold — the targeted refcount-block pre-pass keeps the
guest's metadata staging budget O(1) blocks regardless of image size.
Tested end-to-end through 1 TiB → 2 TiB in under 200 ms
(`tests/test_resize.py:TestResizeLargeImages`). qcow2 shrink retains
the older "stage every non-zero refcount block" pre-pass and so
retains a per-cluster-size ceiling (~128 GiB at the default 64 KiB
cluster); lifting it is the next follow-up in the Future-work section
below. Raw / vmdk / vpc / vhdx have no analogous metadata-staging step
and are bounded only by filesystem capacity.

Two things about that pre-pass are deliberate, and both are easy to
undo by accident. The grow flavour is decided from the header's scalar
fields -- chief among them the cluster size, refcount width, the
current and new virtual sizes, the current file size (the new L1
region is appended at EOF, so it decides which refcount blocks the
flavour touches), the L1 entry count and table offset, and the
refcount table's offset and cluster count -- plus the refcount
*table*, and from no refcount-block content. That is what makes the
targeted staging possible at all: the guest can choose the flavour,
ask which blocks that flavour will touch, and only then read them. A
change that made the decision depend on block content would put the
staging back where it started, because the guest would have to read
blocks to find out which blocks to read.

And when the planner reports `ScratchTooSmall` for a block the guest
did not stage, neither the guest nor the host retries with a wider
stage list. That path was considered and rejected: the
block-identification helper is the single
source of truth for what a flavour touches, so a `ScratchTooSmall`
from it is a bug in that helper, and a fallback that quietly stages
everything would turn each such bug into a silent return of the
per-cluster-size ceiling. Failing loudly is what makes the unit tests,
the crate integration test and the fuzz targets able to catch it.

## Output format

Human (default):

```
Image resized.
```

(matches `qemu-img resize` byte-for-byte.) JSON (`--output=json`):

```json
{
  "filename": "/path/to/disk.qcow2",
  "format": "qcow2",
  "action": "grow",
  "old_virtual_size": 1048576,
  "new_virtual_size": 67108864,
  "new_file_size": 262144
}
```

`action` is one of `grow` / `shrink` / `noop`. `-q` (quiet)
suppresses both forms on success and prints only errors.

## `--shrink` semantics

Required whenever the requested final size is smaller than the
current virtual size, for the formats that support shrink (qcow2 +
raw). The flag exists to make the user's intent explicit — a shrink
discards every data byte above the new EOF, and qemu-img has the
same requirement for the same reason.

A subtractive end-spec (`-N`) implies shrink-direction but does not
imply the flag: `instar resize -f raw foo.raw -32M` still requires
`--shrink` to succeed.

For vmdk / vpc / vhdx, `--shrink` is accepted but the planner rejects
the operation unconditionally with `shrink not yet supported for this
format`. Lifting any of these is queued under Future work; qemu-img
has no upstream shrink for vhdx either.

### What a qcow2 shrink frees

A shrink clears the L2 entries at or above the new size and
decrements the refcount of each host cluster they named. Whether an
entry names a host cluster at all is decided by the shared
classifier, which is a transcription of qemu's own cluster-type
rules, not by masking the offset out of the L2 word:

* an entry carrying the all-zeroes flag with **no** host offset
  (`ZERO_PLAIN`, what `qemu-io -c 'write -z -u ...'` writes) names no
  cluster, so nothing is freed for it. Its L2 word is non-zero while
  its masked offset is 0, so reading the offset without classifying
  the entry freed *cluster 0* -- the image header -- and left the
  image reporting `cluster 0 refcount=0 reference=1` after a resize
  that said it succeeded ([issue
  #794](https://github.com/shakenfist/instar/issues/794));
* an entry carrying the flag **and** a host offset (`ZERO_ALLOC`)
  does name one, and it is freed, as qemu frees it;
* an entry at host offset 0 in an image with an external data file is
  a real cluster, which is why the classifier takes the data-file
  flag. resize refuses such images outright, so the question does
  not arise here, but the rule lives in one place for every caller;
* a **compressed** entry names a byte range with a sector count
  packed above it, which can share host clusters with other
  compressed clusters, so there is no cluster the planner can
  safely free for it. A shrink that would discard one is refused
  (`ResizeResult::ERROR_SHRINK_DISCARDS_COMPRESSED`) rather than
  leaking the range. zlib-compressed clusters, which is what
  `qemu-img convert -c` writes, set no incompatible-features bit, so
  this is the only gate that sees them.

A `--shrink` of an image with internal snapshots that would free
any cluster is refused too; see the divergence list below.

## Preallocation modes

The mode controls how the newly-added file region is treated after a
grow. Shrink and noop ignore the mode; pairing
`--preallocation=falloc|full` with shrink is rejected outright with
`resize: --preallocation=<mode> is meaningless when shrinking`.

| Mode      | raw                                | qcow2                                 | vmdk / vpc / vhdx              |
|-----------|------------------------------------|---------------------------------------|--------------------------------|
| `off`     | sparse (default)                   | sparse (default)                      | sparse (default)               |
| `metadata`| rejected (no metadata to populate) | rejected (planner gap; Future work)   | rejected (planner gap)         |
| `falloc`  | `posix_fallocate` on the added region | `posix_fallocate` on the added region | `posix_fallocate` on the added region |
| `full`    | `fallocate(ZERO_RANGE)` with `pwrite` fallback | `fallocate(ZERO_RANGE)` with `pwrite` fallback | `fallocate(ZERO_RANGE)` with `pwrite` fallback |

For `falloc` and `full`, instar preallocates only the **newly-added
file region** (`[file_size_before, file_size_after)`), not the entire
data region of the new virtual size. qemu-img preallocates the
entire data region. This is a deliberate divergence — see
`docs/quirks.md` and Future work.

## If a resize is interrupted

`resize` mutates the file in place. It is opened `O_RDWR`, with no
temporary copy, no `O_TRUNC` and no atomic rename at the end, so an
interrupted grow leaves a partially resized file rather than either
the old image or the new one. That is qemu-img's posture too, and
matching it was a deliberate choice: a rename-based safety net would
need a full second copy of the image on the same filesystem, which for
the sizes this command is used on is worse than the failure it
prevents. There is also no advisory lock, so nothing stops a resize
running against an image another process has open -- see
[security-audits.md](/components/instar/security-audits/)'s standing properties.

What limits the damage is the order the patches are applied in. Each
planner emits an ordered patch list and the guest applies it in that
order; neither may reorder it, because for most formats the order is
what keeps the on-disk image consistent at every point. Each format
has a different commit point:

- **qcow2** appends the new L1 region and increments the refcount
  entries covering it, then rewrites the header to point at it -- the
  atomic commit -- and only then decrements the refcounts of the old
  L1's clusters. Refcounts are increment-only until after the commit,
  so a crash before it leaves the image at its old size with the new
  clusters merely leaked, which `qemu-img check` reports and repairs;
  a crash after it leaves the new size with the old L1's clusters
  leaked. Where one refcount block holds both an increment and a
  decrement, the planner writes that block twice rather than merge
  them, which costs a patch and keeps the invariant.
- **vhdx** uses the format's own two-header dance: it stages the
  changes, commits by writing the inactive header with a bumped
  sequence number, and only then restores redundancy in the other
  header. A crash mid-way leaves whichever header has the higher
  sequence number as the authority, which is exactly the mechanism
  VHDX defines for this.
- **vhd** writes the footer at the new EOF before zeroing the old
  one's bytes, so a crash between the two leaves two valid footers and
  parsers take the one at EOF, which is already the new size.
- **vmdk** writes the header's capacity field last, which is its
  atomic commit.

Those orderings are stated in each planner's module documentation
under `src/crates/resize/`, and the contract itself on
`ResizePatch` in `src/crates/resize/src/lib.rs`. They are asserted by
construction rather than by a crash-replay harness -- unlike the
shared qcow2 write path, which has one (see
[qcow2/qcow2-write-planner.md](/components/instar/qcow2/qcow2-write-planner/)) -- so a
change that reorders a planner's emission will not be caught by a
test. Treat the order as part of the format's contract, not as an
implementation detail.

After an interrupted resize, `instar check` (or `qemu-img check -r`
for a qcow2 needing repair) is the way to find out which side of the
commit point the file ended up on.

## What the header rebuild carries

Every qcow2 resize path rebuilds the whole header cluster through the
create writer's `build_header`, which zero-fills the buffer and then
writes the fields it is given. Anything the image carried that the
rebuild is not handed is therefore destroyed, so each such field has
to be either carried or refused. The table below is the enumeration:

| Header state | What resize does |
|---|---|
| The qcow2 version (4) | **Carried.** `qemu-img resize` leaves the version where it found it; instar rebuilt every image as v3, so a `compat=0.10` image came out `compat=1.1` ([issue #1034](https://github.com/shakenfist/instar/issues/1034)). A v2 header is not a v3 one with the version word changed: it has no feature words, no `refcount_order` and no `header_length`, and its extension chain starts at offset 72 where v3 keeps its feature words. Asking for a v2 header alongside extended L2, lazy refcounts or a refcount width other than 16 bits is refused, since each lives in a word v2 does not have |
| `nb_snapshots` (60), `snapshots_offset` (64) | **Carried.** `qemu-img resize` keeps a snapshot-bearing image's snapshots on grow and on shrink alike, so instar does too. These are fixed header fields rather than an extension, so nothing in the extension machinery covered them: the rebuild used to write zeros, orphaning the snapshot table -- clusters still allocated and refcounted, pointed at by nothing, every snapshot gone and `qemu-img check` reporting them leaked ([issue #1011](https://github.com/shakenfist/instar/issues/1011)). A zero count beside a non-zero offset is carried as it stands, as qemu carries it. Carrying the table is not the whole story for `--shrink`, which is refused when it would free a cluster the snapshots share, as the divergence list below records ([issue #1044](https://github.com/shakenfist/instar/issues/1044)) |
| Backing file path and format | Carried, from the parsed source header |
| `refcount_order` (96) | Carried; writing the default 16 over a sub-byte image corrupted it ([issue #365](https://github.com/shakenfist/instar/issues/365)) |
| `compatible_features` lazy-refcounts bit | Carried |
| Bitmaps extension and autoclear word (88) | **Refused** when the autoclear bitmaps bit is set: see the divergence list below. A bitmaps extension *without* the bit -- which includes every one in a v2 header, since v2 has no autoclear word -- is one qemu itself treats as inconsistent, so the rebuild drops it as qemu does. Measured against qemu-img 10.0.13 on a v2 image carrying a bitmaps record: `qemu-img check` already reports the bitmap directory and table clusters as leaked before any resize, because it does not count an inconsistent bitmap's clusters; `qemu-img resize`, grow or shrink, drops the record and leaves those clusters leaked, and instar's result reports the same leaks. `qemu-img check -r leaks` reclaims them |
| `crypt_method` (32) and the LUKS header-pointer extension | **Carried** for LUKS (`crypt_method = 2`), grow and shrink alike, with no passphrase: a resize rewrites only qcow2 metadata and never reads or writes an encrypted payload cluster. v2 images included, which qemu-img also creates and opens. The guest reads the `EXT_ENCRYPT_HEADER` record from cluster 0 and hands its `(offset, length)` pointer to `build_header`, which is what makes it write `crypt_method = 2` back. Without the pointer the rebuilt header would say `crypt_method = 0`, leaking the LUKS header clusters and leaving a payload nothing could decrypt ([issue #1043](https://github.com/shakenfist/instar/issues/1043)), so a LUKS image whose record is missing or zero, or whose `header_length` puts the extension chain outside the header cluster, is refused as unparseable. Legacy AES (`crypt_method = 1`) is **refused**, as is any undefined value: see the divergence list below. qcow2 encryption is signalled by `crypt_method` rather than an incompatible-features bit, so it has a gate of its own |
| Unknown header extensions | Dropped, which is why a bitmap-bearing image is refused rather than rebuilt |

`instar create` still writes v3 whatever `-o compat=0.10` asks for,
which is a create-side divergence of its own; `instar amend -o
compat=0.10` is the way to get a v2 image out of instar today.

## Known divergences from `qemu-img resize`

- **A qcow2 encrypted other than with LUKS is refused**, grow and
 shrink alike, with `refusing to resize a qcow2 encrypted other than
 with LUKS` (`ResizeResult::ERROR_ENCRYPTED_UNSUPPORTED`). Legacy
 AES (`crypt_method = 1`) is the case qemu-img writes; any undefined
 `crypt_method` is refused the same way. `build_header` can only
 write `crypt_method` 0 or 2, so such an image would come out
 unencrypted with a payload nothing can decrypt. LUKS-encrypted
 qcow2 is carried; see the table above.
- **`--shrink` of a qcow2 with internal snapshots is refused when
 it would free a cluster or change an L2 table**. Taking a snapshot shares every L2 table
 and data cluster with the active image. The shrink planner frees
 a cluster by setting its refcount to 0 and rewrites a straddling
 L2 table in place, where qemu copies a shared L2 table on write
 and decrements a shared cluster's refcount rather than freeing it.
 Freeing anyway lost the snapshots' data above the new size --
 silently when only a straddling table was rewritten, and with
 `qemu-img check` reporting `refcount=0 reference=1` when a whole
 L2 table the snapshot still points at was freed -- so instar now
 fails with:

  ```
  refusing to shrink past allocated data in an image with internal
  snapshots: the snapshots share those clusters and would lose them;
  delete the snapshots first, or shrink no further than the
  allocated data
  ```

 A zero-flag entry above the new size frees no cluster, but clearing
 it still rewrites the straddling table the snapshots share, so that
 is refused too. A shrink that changes nothing they share -- every
 allocated or zero-flag entry below the new size -- proceeds and
 keeps the snapshots. The refusal is
 broader than it has to be: a cluster written after the last
 snapshot is not shared, but telling it apart needs the
 copy-on-write machinery
 [issue #1044](https://github.com/shakenfist/instar/issues/1044)
 tracks.
- **`--shrink` past compressed clusters is refused**, where
 `qemu-img resize` frees them; see "What a qcow2 shrink frees"
 above. instar fails with `refusing to shrink past compressed
 clusters, which resize cannot free; convert the image without
 compression first`.
- **vmdk / vpc / vhdx supported by instar only**. `qemu-img resize`
 rejects every version of these formats with `Image format driver
 does not support resize`. instar resizes all three (vhdx only when
 dynamic: fixed and differencing images are refused); the baseline
 matrix has no qemu side to diff against, so coverage is via the
 internal consistency suite (`TestResizeConsistency`).
- **Sparse-format data-region preallocation**. For grow with
 `falloc`/`full`, instar preallocates only the appended file
 region; qemu preallocates the entire data region. Documented in
 `docs/quirks.md`. Full parity queued under Future work.
- **`--preallocation=falloc|full` + `--shrink`**. qemu silently
 accepts and discards the flag; instar rejects with a clear
 message. Deliberate divergence for user clarity.
- **`--preallocation=metadata` on raw**. qemu accepts and no-ops;
 instar rejects with `--preallocation=metadata is not supported
 for raw`. Same rationale.
- **qcow2 `--preallocation=metadata`**. The qcow2 grow planner
 rejects with `preallocation mode not supported by this format`;
 qemu supports it. Queued under Future work as the
 `Preallocation::Metadata` planner gap.
- **VHD CHS-rounded virtual_size carry-forward**. VHD's legacy
 geometry rounds virtual_size up to the next CHS-aligned multiple;
 qemu rounds during create, instar emits exact bytes (documented
 under `## create subcommand quirks`). The divergence persists
 through resize — the resize planner preserves whatever the create
 writer chose.
- **qcow2 images carrying persistent dirty bitmaps**. instar
 **refuses** to resize them, because resizing rebuilds the header
 cluster and would drop the qcow2 bitmaps extension (and its
 bitmaps). `qemu-img resize` instead resizes the image,
 dropping/invalidating the bitmaps. instar fails with:

  ```
  refusing to resize an image with persistent dirty bitmaps (would
  discard them); remove the bitmaps first with `instar bitmap
  --remove` or qemu-img
  ```

  The refusal prevents silent bitmap-data loss; remove the bitmaps
  first with `instar bitmap --remove` (see
  [docs/bitmap.md](/components/instar/bitmap/)).
- **The header rebuild drops every extension it is not handed**. It
 writes the backing path and its format record, both byte for byte as
 the image held them (a format name instar does not recognise
 included), and nothing else: the feature name table qemu writes into
 every qcow2 is gone after a resize, backed or not, and so is any
 extension of a type instar does not know. `qemu-img resize` keeps
 both. Losing the feature name table changes nothing a reader computes
 (it names feature bits for error messages); losing a third-party
 extension loses its data, and the resize still exits 0 (#1050).

- **A backed qcow2 overlay resizes without its parent present**.
 The backing reference is read out of the overlay's own header and
 carried into the rebuilt one; the parent is never resolved or
 opened, because a resize does not read through it. So `instar
 resize overlay.qcow2 32M` succeeds with the parent moved away, where
 `qemu-img resize` opens the chain and fails with "Could not open
 backing file" unless given `-u`.
- **A backed overlay whose extension area outruns 4 KiB is refused**.
 The backing-format record is found by walking the header extensions
 in the first 4 KiB of the image, bounded by the backing path. A
 qemu 10 overlay's extensions end near byte 520, so no image qemu or
 instar writes reaches the limit, but one whose chain runs past it
 without the record or the end marker is refused (`the image header
 could not be parsed`) rather than resized with its path and without
 the format it names.

The canonical resize-side divergence whitelist is
`KNOWN_RESIZE_DIVERGENCES` at the top of `tests/test_resize.py`.
The create-side carry-forwards are listed in
`tests/test_create.py:KNOWN_WRITER_DIVERGENCES`.

## Future work

- Copy-on-write the metadata a `--shrink` shares with an internal
 snapshot, lifting the refusal
 ([#1044](https://github.com/shakenfist/instar/issues/1044)).
- Preserve the header extensions a resize does not interpret,
 rather than rebuilding a header holding only the backing
 reference (see the divergences above;
 [#1050](https://github.com/shakenfist/instar/issues/1050)).
- qcow2 `Preallocation::Metadata`: emit the populated
 L1/L2/refcount layout for the new range, mirroring create's
 metadata mode.
- vmdk shrink: currently `UnsupportedShrink`; the
 monolithicSparse format itself permits shrink, the planner just
 doesn't implement the GD walk yet.
- vhd shrink: same — fixed grow + dynamic grow ship,
 shrink is deferred.
- vhdx shrink: qemu has no upstream implementation to
 mirror; we don't either.
- Sparse-format data-region preallocation: close the
 qemu-parity gap on `falloc`/`full` for qcow2 / vhdx / vmdk /
 vhd-dynamic. Each format needs a per-format walk-and-populate
 pass over its data region.
- vmdk multi-extent subformats (`twoGbMaxExtentSparse`,
 `twoGbMaxExtentFlat`, `monolithicFlat`): currently rejected
 with `UnsupportedSubformat`. Resizing one means rewriting the
 descriptor and an extent file together, so the guest would need
 several output devices open at once, which resize does not do
 today.
- Differencing VHD / VHDX as a resize target: both are refused
 (`ResizeResult::ERROR_UNSUPPORTED_SUBFORMAT`, "subformat does not
 support resize"), as qemu-img refuses a differencing VHDX. Growing a
 child alone would leave it claiming sectors its parent cannot
 describe, so neither can be supported until the parent-locator update
 path exists.
- A VHDX target size above 64 TiB (70368744177664 bytes), the largest
 VHDX qemu-img creates: refused on the host before the image is opened
 for writing (`resize: virtual size N exceeds the VHDX maximum of 64 TiB
 (70368744177664 bytes)`), and the file is left untouched. A VHDX
 already above the limit is still read by `info` and `check`, as
 qemu-img opens one, but a no-op or `--shrink` of it is refused with the
 same message: resize stages at most a 2 MiB BAT region, and above
 64 TiB even 256 MiB blocks need 3 MiB, so it could not resize one in
 any direction (#850).
- Fixed VHDX as a resize target: refused for every request, grow,
 no-op and `--shrink` alike (`ResizeResult::ERROR_FIXED_VHDX`,
 "refusing to resize a fixed VHDX"), and the file is left untouched.
 A fixed VHDX is one whose File Parameters `LeaveBlocksAllocated`
 flag is set, which is every fixed image qemu-img writes, and
 SPEC(VHDX) 2.6.2.1 says a writer "SHOULD NOT change the state of any
 blocks to a BLOCK_NOT_PRESENT state" on it. The dynamic grow adds
 exactly such blocks, so it would leave an image still flagged fixed
 whose new range is unallocated. To resize one, convert it to a
 dynamic VHDX (`instar convert -O vhdx`) and resize that. A grow that
 keeps the image fixed, by appending allocated blocks, is not
 implemented. qemu-img cannot resize any VHDX.
- `--object OBJDEF` and `--image-opts`: rejected at the host CLI.
 LUKS-encrypted qcow2 (`crypt_method = 2`) resizes in place without
 them because resize only mutates qcow2 metadata; `--object` /
 `--image-opts` support would only be needed for CLI syntax
 compatibility with `qemu-img resize`.
- Tightening `QCOW2_MAX_RESIZE_SCRATCH` (32 MiB) for non-default
 cluster sizes. The differential fuzzer surfaced this — 2 MiB
 cluster_size with even modest virtual sizes overflows the
 scratch buffer (`image too large for the resize scratch
 buffer`). The picker filters the combination today.
- Targeted shrink-side refcount-block pre-pass. The
 per-cluster-size image-size ceiling is already lifted for qcow2
 *grow*, by staging only the refcount blocks the chosen flavour
 will touch. Shrink retains the old "stage every non-zero
 block" pre-pass and so retains the ceiling (~128 GiB at the
 default 64 KiB cluster). Lifting it requires a two-phase
 shrink pre-pass: walk L2 tables first to identify which
 clusters will be discarded, then stage only the refcount
 blocks containing those clusters.
- Planner-side defensive checks for inconsistent host inputs (partially addressed by the
 vmdk `checked_mul`). The VHDX planner can return
 `Ok(plan { total_file_size: 0 })` when the host passes
 impossibly small file sizes — not reachable from real callers
 (the host derives `current_file_size` from `stat()`) but worth
 hardening; similar shapes elsewhere need a systematic sweep.
- Re-parse round-trip in `fuzz_resize_planners`: reconstruct a
 faithful starting image from the fuzzer's synthetic
 existing-state bytes and re-parse with the matching format
 crate.
- Curated seed corpus for `fuzz_resize_planners`. `scripts/
 extract-fuzz-corpus.py` doesn't have a resize codepath today.
- Populated-image differential coverage: today the differential
 harness creates empty start images. Once data-region
 preallocation parity lands, the populated-image variant
 becomes meaningful.
- vmdk / vhd / vhdx differential coverage via libyal tools
 (`vmdkinfo`, `vhdiinfo`) if they ever gain resize support.

For the per-format resize planners, see
`src/crates/resize/src/lib.rs` (the `plan_resize_*` functions).
For the divergence whitelist applied during cross-version
baseline comparison, see `tests/helpers/info_json.py` and the
`KNOWN_RESIZE_DIVERGENCES` set at the top of
`tests/test_resize.py`.

## Examples

Grow a qcow2 image by 1 GiB:

```
instar resize -f qcow2 disk.qcow2 +1G
```

Grow a raw image to an absolute size with preallocation:

```
instar resize -f raw --preallocation falloc disk.raw 64M
```

Shrink a qcow2 image, discarding data above the new EOF:

```
instar resize -f qcow2 --shrink disk.qcow2 -512M
```

Grow a VHDX image (qemu-img cannot — `Image format driver does
not support resize`):

```
instar resize -f vhdx disk.vhdx 100G
```

JSON output for scripting:

```
instar resize -f qcow2 --output=json disk.qcow2 16M
```

Auto-detect the format from the file's magic bytes (works for
any of raw / qcow2 / vmdk / vpc / vhdx):

```
instar resize disk.qcow2 +1G
```
