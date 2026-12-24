# Convert

`instar convert` converts between disk image formats, as a drop-in
replacement for `qemu-img convert`.

Convert accepts an `http://` or `https://` URL as its input, and refuses one as its output; see [remote-input.md](/components/instar/remote-input/).

```bash
# Convert QCOW2 to raw (flattens backing chains)
instar convert input.qcow2 output.raw

# Convert any input to QCOW2 v3 output
instar convert -O qcow2 input.raw output.qcow2

# Convert QCOW2 with backing chain to standalone QCOW2
instar convert -O qcow2 overlay.qcow2 standalone.qcow2

# Convert with compressed QCOW2 output (zlib/deflate compression)
instar convert -c -O qcow2 input.raw output.qcow2

# Convert with dense output (write all clusters including zeros)
instar convert --no-skip-zeros input.qcow2 output.raw

# Specify output cluster size for QCOW2 (512 to 2097152, default: 65536)
instar convert -O qcow2 --cluster-size 4096 input.raw output.qcow2
instar convert -O qcow2 --cluster-size 2097152 input.raw output.qcow2

# Write QCOW2 output with extended L2 entries (16-byte entries with subcluster bitmaps)
instar convert -O qcow2 --extended-l2 input.raw output.qcow2

# Write LUKS-encrypted QCOW2 output (AES-256-XTS, crypt_method=2)
instar convert -O qcow2 --luks-encrypt-passphrase 'secret' input.raw encrypted.qcow2

# Decrypt LUKS-encrypted QCOW2 back to raw
instar convert --luks-passphrase 'secret' encrypted.qcow2 output.raw

# Convert to VHD dynamic format
instar convert -O vpc input.qcow2 output.vhd

# Convert to VHDX dynamic format
instar convert -O vhdx input.qcow2 output.vhdx

# Convert to VHDX fixed format
instar convert -O vhdx --subformat fixed input.qcow2 output.vhdx

# Decrypt native LUKS v2 container (Argon2id KDF)
instar convert --luks-passphrase 'secret' --max-guest-memory 1G encrypted.luks output.raw

# Decrypt LUKS container wrapping a QCOW2 image
instar convert --luks-passphrase 'secret' luks-wrapped.img output.raw

# Specify VMDK grain size (4096 to 65536, default: 65536)
instar convert -O vmdk --grain-size 4096 input.raw output.vmdk

# Specify VHD block size (524288+, default: 2097152)
instar convert -O vpc --block-size 1048576 input.raw output.vhd

# Specify VHDX block size (a power of two from 1048576 to 268435456,
# default: qemu-img's for the size, 8388608 up to 1 GiB, 16777216 up to
# 100 GiB, 33554432 up to 32 TiB, then 67108864)
instar convert -O vhdx --block-size 4194304 input.raw output.vhdx

# Progress reporting
instar convert -p 5 input.qcow2 output.raw
```

The convert operation reads the virtual content of an input image (including
backing chain flattening) and writes it in the requested output format.
Compressed clusters (zlib/deflate and ZSTD) are decompressed transparently,
including clusters up to 2MB. QCOW2 v3 images with extended L2 entries
(subclusters) are also supported. Legacy AES-128-CBC encrypted QCOW2 images
(`crypt_method=1`) can be decrypted with `--qcow2-password`. LUKS-in-QCOW2
images (`crypt_method=2`) and native LUKS containers can be decrypted with
`--luks-passphrase`. LUKS v2 containers using Argon2id KDF require
`--max-guest-memory` (e.g., `--max-guest-memory 1G`). Native LUKS
containers wrapping QCOW2 images are transparently detected and
decrypted, with the inner QCOW2 processed as the conversion source.
That detection reads the first payload sector, and a read that fails
fails the conversion: an unreadable sector is not evidence that the
payload is flat, and converting it as though it were would write the
inner image's encrypted-then-decrypted bytes out under the target
format's name at exit 0.
Individual snapshots can be extracted with `--snapshot <name-or-id>`; see
[the divergence below](#--snapshot-resolves-id-then-name-over-a-bounded-16-entry-table).

By default, convert produces sparse output by skipping zero-filled clusters
(matching `qemu-img convert` behavior). Use `--no-skip-zeros` for dense output.
The default can also be set via `convert.sparse` in the config file.

## Supported output formats

- **raw** (default) - Flat raw output
- **qcow2** - QCOW2 v3 output with 16-bit refcounts, configurable cluster
  size (512 bytes to 64KB, default 64KB), optional zlib compression (`-c`)
- **vmdk** - VMDK monolithicSparse output (default), streamOptimized
  with `-c`, monolithicFlat with `--subformat monolithicFlat`, or a split
  image with `--subformat twoGbMaxExtentFlat` or
  `--subformat twoGbMaxExtentSparse` (see
  [Split VMDK output](#split-vmdk-output)).
  Configurable grain size (4KB-64KB, default 64KB via `--grain-size`)
  for sparse/streamOptimized output.
  A monolithicFlat extent is named the way `qemu-img` names it: the output's
  basename is split at its last `.` and the extent is `<prefix>-flat<postfix>`
  in the same directory, and the descriptor records that name. `out.vmdk`
  gives `out-flat.vmdk`, `out.img` gives `out-flat.img`, `out` gives
  `out-flat`, `a.b.c` gives `a.b-flat.c`, and `.hid` gives `-flat.hid`.
  An extent name that holds `"`, CR or LF is refused before anything is
  written (see
  [create.md](/components/instar/create/#vmdk-flat-extent-names-must-fit-the-descriptor)).
- **vpc** - VHD dynamic output, configurable block size (512KB+,
  default 2MB via `--block-size`)
- **vhdx** - VHDX dynamic (default) or fixed (`--subformat fixed`)
  output, configurable block size (any power of two from 1MB to 256MB
  via `--block-size`; by default qemu-img's for the size: 8MB up to 1GB,
  16MB up to 100GB, 32MB up to 32TB, then 64MB). The virtual size is at
  most 64 TiB (70368744177664 bytes), the largest VHDX qemu-img creates:
  a larger source is refused before the output file is opened, with
  `convert: virtual size N exceeds the VHDX maximum of 64 TiB
  (70368744177664 bytes)`, and no output file is left behind. A size
  that is not a multiple of 512 is recorded rounded up to one, as
  qemu-img does.
  A fixed VHDX is written in place: every payload BAT entry is
  `FULLY_PRESENT` at its fixed offset, blocks that are all zero are left
  as holes, and the file is the fixed data start plus the virtual size
  long. If the filesystem cannot store a file that long, convert fails
  with `convert: a fixed VHDX of <N> bytes needs a <M>-byte file, which
  the filesystem holding '<f>' cannot store: <os error>`. `--subformat`
  with any other output format is refused with `--subformat is only
  supported with VMDK (-O vmdk) or VHDX (-O vhdx) output`, and a VHDX
  subformat other than `dynamic` or `fixed` with `unsupported VHDX
  subformat '<v>' (supported: 'dynamic', 'fixed')`. This is the layout
  of `qemu-img create -o subformat=fixed,block_state_zero=off`; see the [VHDX partial last block](/components/instar/quirks/image-structure/#vhdx-partial-last-block-past-the-first-chunk) entry.


### Split VMDK output

`--subformat twoGbMaxExtentFlat` and `--subformat twoGbMaxExtentSparse`
write a text descriptor at the output path plus one extent file per 2 GiB
of virtual size, the last covering the remainder. Extents are named as
`create` names them: `out-f001.vmdk`, `out-f002.vmdk` and so on for flat,
`out-s001.vmdk` and so on for sparse. Each sparse extent is a VMDK of its
own with its own header and grain directories. The output is byte-identical
to qemu-img 10.0.13's, apart from the descriptor's length (below), for
both subformats; this was checked at 1, 4 and 5 GiB.

- **At most 64 extents, 128 GiB.** The limit is instar's own: the guest's
  extent table is a fixed 64-entry array, and an image instar could not read
  back is not output worth writing. qemu-img has no such ceiling. A larger
  source is refused before any file is created.
- **Refused:** `-c` (neither subformat compresses), `--no-create` (the
  extents are paths instar derives from the descriptor's name, as for
  monolithicFlat above), and a LUKS input (see
  [A native LUKS container is refused as a structured target](#a-native-luks-container-is-refused-as-a-structured-target),
  which covers monolithicFlat as well).
- **A pre-existing extent file is emptied in place**, not refused and not
  unlinked: this is what qemu-img does, and it differs from `create`, which
  refuses (see [create.md](/components/instar/create/#twogbmaxextentflat)). A symlink at a
  derived extent path is written through, and its target emptied.
- **The descriptor is written last.** A convert that fails part-way leaves
  the extents it had written and no descriptor, so what remains cannot be
  opened as an image. qemu-img writes its descriptor first, so its failed
  convert leaves a descriptor naming every extent. instar keeps its order
  deliberately; see
  [VMDK split convert writes its descriptor last](#vmdk-split-convert-writes-its-descriptor-last).
- **The descriptor is exactly its text, not padded.** See
  [VMDK split convert does not pad its descriptor](#vmdk-split-convert-does-not-pad-its-descriptor).
- **The descriptor carries the `ddb.*` block** that convert's
  monolithicFlat descriptor omits; see
  [VMDK descriptors omit qemu's DDB lines](/components/instar/create/#vmdk-descriptors-omit-qemus-ddb-lines).

## The size of the output

The output is as big as the source's virtual size. For a structured
source that is the size its header records. A raw or otherwise
unidentified source has no header to ask, so its virtual size is its
own file length rounded up to a 512-byte sector, which is what
`qemu-img info` reports for one and what `instar info` prints: a
1536-byte raw file converts to a 1536-byte raw image, and to a qcow2
whose virtual size is 1536. A file shorter than one sector rounds up,
so a 100-byte source converts to 512 bytes. A length within 511 bytes of
`u64::MAX` cannot be rounded without wrapping to zero, so it is refused
with "cannot be rounded up to a whole 512-byte sector" rather than
converted; `instar info` refuses it the same way.

A source of no bytes, or an image whose header records a virtual size
of zero, converts to an empty image of the output format, as qemu-img
converts one: a zero-byte raw file, or a qcow2, VHD or VHDX that
`qemu-img info` reads with a virtual size of 0. The exception is a
sparse VMDK of zero virtual size, which instar refuses by name because
qemu-img cannot open one either (`Unsupported image type`).

`dd` is the exception, because its `count`, `skip` and `seek` operands
describe a window of the source rather than the whole of it; see
[dd.md](/components/instar/dd/).

## Malformed block tables

`convert` refuses a VHD or VHDX block whose table entry names a byte
range that is the image's own structure, rather than reading the
image's metadata out as disk content. For VHD that is a BAT entry whose
block overlaps a region the image declares, which at an entry of zero
is the footer copy and the dynamic header:

```
convert: source block table names a block inside the image's own
structure, at host offset 0 (0x0); the format is recognised, the image
is malformed
```

Exit 1, and the output file is removed if nothing was written to it.
The wording matches what `map` and `measure` say about the same image,
so one image gets one answer whichever operation is asked, with the
host offset added because only the chain reader knows it. qemu reads
such a block out instead -- measured: `qemu-img convert` of a crafted
fixture yields the image's own `cxsparse` header as payload -- so
instar is deliberately stricter here. See `docs/map.md` for the walk
side and `docs/format-internals.md` for the predicate they share.

## `--no-create`: writing into a target you already have

`-n` / `--no-create` writes into a target the user supplied instead of
creating one. The target is never created, never truncated and never
resized: its length is the user's, not the conversion's.

| The target | `instar convert -n` | `qemu-img convert -n` |
|---|---|---|
| larger than the source | written into, length unchanged | the same |
| exactly the source's size | written into, length unchanged | the same |
| a raw file smaller than the source | refused, target untouched | refused ("output file is smaller than input file") |
| a structured image whose own file is small | written into, and the file grows | the same |
| a structured image declaring a smaller virtual size than the source | refused, target untouched | refused ("output file is smaller than input file") |
| a file that is not an image of the `-O` format | refused, target untouched | refused ("Image is not in qcow2 format") |
| a symlink to a target large enough | followed, written through, link kept | the same |
| a block or character device | written into; measured by its capacity, refused if too small | the same |
| a `monolithicFlat` VMDK | refused | written into, through the extent its own descriptor names |
| missing | refused, nothing created | refused |

A raw target smaller than the conversion needs is refused rather than
grown, because `--no-create` is the promise not to make a new target and
extending the one it was given past the size the user set is the same
class of surprise as truncating it. The comparison is against the
source's virtual size in both cases, but what is measured depends on
what the target is. A regular file is stat'ed before it is opened. A
device node's length is not its capacity -- `st_size` on one is 0 -- so
a device is measured from the descriptor instead, with `lseek(fd, 0,
SEEK_END)`, immediately after the open and before anything is written:
opening a device `O_RDWR` changes nothing on it, so a refusal there
leaves it exactly as it was. A symlink is followed, as the open that
writes the image follows it, rather than measured as the few bytes of
path it holds.

A device with no size of its own -- `/dev/null`, whose seek to the end
answers 0 -- has no capacity to be held to and is written into. A zero
there is the absence of a measurement rather than a capacity of zero;
treating it as one would refuse `convert -n -O qcow2 src /dev/null` as
"0 bytes", which is what measuring a device as a file did.

> **Partly measured.** That a short *regular file* is refused is
> measured, as is that a device with no capacity of its own is still
> written into. That a short *block device* is refused is not: making
> one needs a loop device and privileges the test suite does not have,
> so no run confirms it end to end, and the qemu-img column for that
> case is read from its source rather than from a run.
>
> What is measured instead is the two pieces the behaviour is built
> from. `BackingStore::seek_end_capacity`'s unit tests pin that a seek
> to the end measures a length and that a zero answer is not a
> measurement, and `device_capacity`'s pin that only a device is
> measured there at all; the integration suite's
> `TestConvertNoCreate` pins the comparison against a short file, and
> `test_no_create_accepts_a_character_device_target` pins that a device
> is still accepted. The remaining link is that `lseek` to the end of a
> block device reports its capacity, which is a kernel property rather
> than one of instar's.

**A `monolithicFlat` VMDK target is refused.** A flat VMDK is two files,
and only one of them is the path the user named: the descriptor names an
extent, and instar *derives* the extent's path from the descriptor's name
rather than reading it out of the descriptor the target already has. So
there is no way to write into the pair the user supplied without
rewriting the descriptor to name the extent instar chose -- creating it
where it was absent, and repointing it where it named a different
extent. Both are the create `--no-create` promises not to make, and the
second is worse than the file damage, because it leaves an image naming
a file this run never wrote. Convert without `-n`, or write the extent
file itself with `-O raw`.

> **Divergence.** qemu-img supports the case, because it opens the
> descriptor as an image and writes through the extent *that descriptor*
> names. Measured on 10.0.13: `qemu-img convert -n -O vmdk src.raw
> tgt.vmdk` into a 2 MiB flat pair exits 0, leaves the extent 2 MiB
> long with the 1 MiB source at offset 0, rewrites the descriptor (338
> bytes to 512, a new CID) but keeps the extent name it read out of it,
> and the pair reads back as a 2 MiB image. Note that `-o
> subformat=monolithicFlat` with `-n` is an error there -- "`-o` has no
> effect when skipping image creation" -- because the subformat comes
> from the descriptor rather than the command line.
>
> Reading the user's descriptor is what instar would have to do to
> match, and nothing in the convert path does: it derives the extent
> name and writes the descriptor from the source's geometry.

Before the refusal, `-n` into a flat target was the one output `-n` did
not protect at all: both post-passes that finish an output skip the `-n`
rules for a flat target, so a run created the descriptor it had not been
given, resized the extent it had been given, and exited 0.

**Zero ranges of the source are written, not skipped.** `convert`
normally leaves a zero range of the source unwritten, which gives a
sparse output and the same image, because a file it created reads as
zero wherever nothing was written. A `-n` target is the user's file and
reads as whatever it held, so skipping a hole in the source leaves the
target's old bytes showing through it -- not a sparser copy of the
source but a different image. Zero-skipping is therefore off for a
non-structured `-n` target, whatever `-S` or `convert.sparse` ask for,
which is what `qemu-img convert -n` does. A structured target is
rewritten from offset zero, metadata included, so a range left
unallocated reads as zero through the new header and the optimisation
still holds there.

The length the conversion writes and the length the file keeps are also
two different numbers. The guest addresses the output in whole sectors,
so the capacity exposed to it is the virtual size rounded up to
`--sector-size` (65536 by default) and its last write can be a
zero-padded sector past the end of the image. A `-n` target between
those two lengths is truncated back to the length it had before the run,
discarding only that padding: its length is the user's, not the
conversion's.

**Nothing past the image is touched**, which is the other half of the
same rounding and a separate promise. That padded final sector lands on
bytes the target already held, and a length is not enough to put them
back: a target longer than the rounded capacity never grew, so there was
nothing to truncate, and up to a sector less 512 bytes of the user's own
file past the end of the image were left zeroed -- 65,024 of them with
the default sector size. A device, which has no length to be held to at
all, lost the same window with no pass running over it -- and `convert
-n -O raw src /dev/sdX` is the canonical use of `-n`, the one case where
the overwritten bytes cannot be had again. So the target's own bytes
under that sector are read before the guest runs and written back after
it, clipped to the end of the target, and `qemu-img convert -n` is the
oracle: it writes the image's bytes and nothing else, and the comparison
against it is byte for byte.

The boundary is the image's *virtual size*, not the source file's
length. The two differ when a source's length is not a multiple of 512,
because both tools round a declared virtual size up to 512 -- a
1,048,676-byte raw file is an image of 1,049,088 bytes to each of them
-- so the bytes between are part of the image, read as zeros, and
writing them is what both tools do. That is also why the window is never
larger than a sector less 512.

A structured target is a different matter: its file is usually much
smaller than its virtual size -- a freshly created 1 MiB qcow2 is a
couple of hundred kilobytes -- so the file has to be allowed to grow,
and the comparison qemu-img makes is against the target's *declared*
virtual size rather than its length. instar makes the same comparison,
and refuses a target that is not an image of the `-O` format at all, as
qemu-img does: both are read by the sandboxed `info` operation before
the target is opened, the way chain discovery reads an input, so the
host parses nothing of the target itself. A target whose format is
wrong, or whose declared size is smaller than the source's, is left
exactly as it was.

> **Divergence.** Only a regular file is read this way. A structured
> image written onto a block device is not, because the probe measures
> its input with `stat`, which reports 0 for a device node
> ([#1045](https://github.com/shakenfist/instar/issues/1045)); such a
> target is written into unchecked, as every structured `-n` target was
> before. qemu-img checks the target whatever it is.

> **Divergence.** Converting into a target in the right format that
> declares *more* than the source: qemu writes through the target's own
> metadata and keeps its declared size, where instar writes a fresh
> image of the source's size over it.

> **Divergence.** A structured `-n` target longer than the image this
> run writes keeps its trailing bytes, which are the previous image's.
> instar writes from offset zero and never truncates a structured
> target, so converting a 1 MiB source into a pre-existing 100 MiB
> qcow2 leaves about 99 MiB of the old image past the end of the new
> one. The file is a well-formed image of the source and a reader
> ignores the tail, so this is recorded rather than refused -- but it is
> a difference in kind from qemu-img, which opens the target as an image
> and writes guest data through the target's own metadata, and so never
> leaves a file that is part new image and part old. Anyone who assumed
> `-n` into a structured target overwrote the whole file should size the
> target, or create it fresh, rather than relying on the tail being
> gone.

Before this was fixed, `-n` had never worked for any format: the target
was opened with `O_CREAT|O_TRUNC`, which emptied it, and the capacity was
then taken from the resulting zero length, so every run failed at its
first write with the user's image already gone.

## What a failed conversion leaves behind

`convert` creates its output file before launching the guest, so a
conversion the guest fails has already created the target. What is left
there depends on how far the run got:

| The run | The output file |
|---|---|
| wrote nothing | removed |
| wrote some of the image | kept, holding what was written |
| wrote the whole image but could not flush it | kept, holding the image |
| was given the target with `--no-create` | kept, whatever it holds |

An output holding bytes is kept because `qemu-img convert` keeps its
own, and those bytes are the only record of how far the run got. An
empty one is removed because qemu-img never leaves one -- it diagnoses
the failures that would produce it before creating the target at all --
and because a file that holds nothing still tells a caller testing for
the file's existence that the conversion ran.

Under `--no-create` the target is an image the user supplied to be
written into, which is never instar's to delete. The same applies to
the `monolithicFlat` extent file, which is removed on the same terms as
the descriptor.

The rule holds however the run failed: a refusal the guest reports, a
guest that crashes, or a request the host could not read (see "A
request the host cannot answer" in
[guest-architecture.md](/components/instar/guest-architecture/)). And only a regular
file is ever removed. A block device, `/dev/null` or a FIFO reports a
length of zero as well, but an output path naming one is a target the
user supplied, so a failed `convert in.qcow2 /dev/sdb` leaves the
device node where it was; an output path that is a symlink is left
alone too, along with whatever it points at.

A conversion that wrote a complete, structurally valid image and then
failed to make it durable falls under the same "holding bytes" rule: the
image is kept and the run exits non-zero. The file is a conversion of
the source and may well be on disk already -- the failure is that
nothing was able to confirm it -- so the bytes are worth more to the
caller than a removal would be. The exit status is what says not to
trust the file yet. `create` answers the same failure the other way,
because its own rule is about files it made rather than bytes it wrote;
see "A flush that fails" in [quirks/output.md](/components/instar/quirks/output/), which states both.

`instar copy` follows the same rule.

Three cases produce an output that is sized up front rather than grown
as it is written, and such a file is never empty and so is always kept:
`dd`, `convert -S 0` or `--preallocation` on a raw target, and
`copy --preallocate-output`.

A fixed VHDX is sized up front too, and its file is opened one output
sector longer than its layout declares so that the guest's final write
-- a padded whole sector, where the image ends inside one -- is taken.
A successful conversion cuts the file back to the declared length; a
kept partial output is left at the rounded length, which is up to one
`--sector-size` (64 KiB by default) longer than a complete image of
that size. A partial output is not a valid image in any case, so
nothing reads that length, but it is not the length the layout states.

## Known divergences from `qemu-img convert`

### An empty source written as VMDK

`instar convert -O vmdk` of an empty source exits 0 and writes a
monolithicSparse VMDK of zero capacity that `qemu-img info` cannot
open. `qemu-img convert` writes the same kind of file and then exits 1,
because it cannot reopen it. `dd` with an empty window behaves the same
way; see [dd.md](/components/instar/dd/).

### `--snapshot` resolves ID-then-name over a bounded 16-entry table

`instar convert --snapshot ARG` resolves `ARG` with the same
two-full-pass matcher as `qemu-img convert -l` (qemu's
`find_snapshot_by_id_or_name`, shared with `snapshot -a`): one
full pass over the snapshot table comparing **IDs**, then — only
if no ID matched — a second full pass comparing **names**. A
later entry matching by ID beats an earlier entry matching by
name; see the
[`snapshot -a` matcher-asymmetry table](/components/instar/snapshot/#matcher-semantics--d-and--a-are-asymmetric)
for the collision example. (instar once returned the first per-entry
id-or-name hit, which picked the wrong snapshot on ID/name-collision
images.)

**Residual divergence**: the lookup walks the bounded in-memory
table from `parse_snapshot_table`, which caps at 16 entries
(`MAX_SNAPSHOTS`). A snapshot stored beyond the first 16 table
entries is reported not-found by `instar convert --snapshot`
where `qemu-img convert -l` finds it. This is the same v1
16-snapshot cap family as the snapshot subcommand's create cap
(see "16-snapshot cap" under
[v1 limits](/components/instar/snapshot/#v1-limits) in the snapshot page); raising
it is future work.

### A native LUKS container is refused as a structured target

`qemu-img convert -O vmdk` (or `qcow2`, `vpc`, `vhdx`) from a LUKS
container opened with its secret writes the requested format. instar
refuses the combination when the container's payload is not itself a
qcow2 image: the exit status is non-zero, the error names the LUKS input
and the requested format, and no output file is left behind. Only raw
output is written from such a container.

Writing the requested format from a raw payload, rather than refusing
it, would need a structured writer behind a native LUKS source; whether
instar should have one is an open question with no tracking issue.

The flat and split VMDK targets -- `monolithicFlat`,
`twoGbMaxExtentFlat` and `twoGbMaxExtentSparse` -- are refused on the
host instead, before the conversion starts, because the host declares
those outputs' sizes before the guest has decrypted anything and for a
LUKS-wrapped qcow2 the size it has is the payload's rather than the
inner image's. That refusal covers a raw payload too, by choice: the
host cannot tell a raw payload from a wrapped one until the container
is decrypted, which happens in the guest. A flat VMDK of decrypted raw
sectors is a conversion instar could do and now declines; narrowing the
refusal to the wrapped case is tracked in
[#1127](https://github.com/shakenfist/instar/issues/1127).

A container wrapping a qcow2 image is unaffected: the inner image is the
conversion source and the target format is honoured. The refusal of a
raw payload is raised by the guest, because only decrypting the first payload sector
tells it what the container holds.

### VMDK split convert writes its descriptor last

`convert -O vmdk --subformat twoGbMaxExtentFlat` and `twoGbMaxExtentSparse`
write every extent first and the descriptor after the last one has been
written and finalised. qemu-img does the opposite: a fifth of a second into
a dense 5 GiB convert it had already created every extent and written a
complete descriptor naming all of them, and the data took the rest of the
run. So a convert that fails or is killed part-way leaves, from qemu-img, a
descriptor and every extent, none of them unlinked, and from instar, extents
and no descriptor. instar's order is deliberate: a descriptor is what makes the
files an image that reads, so one written last cannot name extents that were
never completed. Do not reorder it to match qemu-img.

qemu-img's failure path is also worse than a different order. When an extent
cannot be created or extended it aborts on an assertion in its error
handling (`util/error.c`, `*errp == NULL`) rather than reporting an error,
measured at 7.2.0, 9.2.4, 10.0.7 and 10.0.13. A write that fails once data is
flowing fails cleanly, with `File too large` under an `RLIMIT_FSIZE`. A real
`ENOSPC` could not be measured. See [Split VMDK output](#split-vmdk-output).

### VMDK split convert does not pad its descriptor

qemu-img's convert writes the split descriptor as `round_up(text, 512)` bytes
when the convert wrote any data and as exactly the text when it did not: a
1 GiB empty source gives 349 bytes in a 349-byte file, and the same source
with one data block gives 349 bytes in a 512-byte file. It also formats the
CID with `%x`, so one descriptor in sixteen has a seven-digit CID and is one
byte shorter. instar writes the descriptor as exactly its text in every case.
Matching qemu-img would mean choosing a file's length by whether the input
contained a non-zero byte. Everything else in the descriptor, and every byte
of every extent, is identical. `create` does not diverge: instar and qemu-img
both write 412 bytes unpadded. A test comparing descriptors must compare the
text up to its first NUL, never the file's length.

### VMDK extents instar refuses and qemu-img reads

**Divergence.** The commands that do read a descriptor --
`info`, `check`, `compare` and `convert` -- refuse seven shapes of
image that `qemu-img` opens. Each is a refusal on a well-formed
image rather than a parse failure, so the whole image is refused,
not the extent. Five are caught on the host as the descriptor
resolves, and name the descriptor and the bound, plus the extent's
index where an extent is at fault:

- **A kind other than `FLAT` or `SPARSE`.** `ZERO`, `VMFS` and
  `VMFSSPARSE` are refused with "extent *N* has kind *K*; only
  FLAT and SPARSE extents are supported". `FLAT` and `SPARSE` are
  the kinds the chain config's extent table can describe: `ZERO`
  has no file to attach, and the VMFS kinds name a layout on a
  VMware filesystem rather than a file.
- **A non-zero start offset.** An extent line whose optional
  trailing sector offset is not 0 is refused with "extent *N* has
  non-zero offset (*S* sectors); only offset-0 extents are
  supported". qemu-img reads the extent from that offset inside
  the file.
- **More than 64 extents.** A descriptor declaring more extents
  than `MAX_CHAIN_EXTENTS` is refused with "declares more than
  the 64 extents a descriptor may have". The bound is instar's
  own -- it is the size of the extent table the guest reads --
  and qemu-img has none. It is not the sixteen-device-slot ceiling
  of #934, which no longer applies to extents at all: a
  descriptor's extents share its one device.
- **A descriptor longer than 65536 bytes.** The host reads at most
  `MAX_DESCRIPTOR_BYTES` of a descriptor and refuses a longer one
  with "VMDK descriptor '*path*' is longer than 65536 bytes". The
  bound is instar's own: qemu-img converts a descriptor anywhere in
  the window up to its own 1 MiB limit, so a descriptor between
  64 KiB and 1 MiB is refused here and converted there. The refusal
  replaces silent truncation, which dropped any extent line past
  the old 8 KiB cap (#1158).
- **A descriptor that is not a regular file.** The descriptor peek
  treats a block or character device as not a descriptor at all, so
  one whose text sits on a device is not read as one: it falls
  through to ordinary format detection and is refused there, where
  qemu-img reads the device. Only a regular file has the length
  the bound above is measured against. A FIFO named as the input is
  a separate answer: it is refused before any open, by the argument
  gate described in
  [docs/security.md](/components/instar/security/#what-a-path-may-name) (#1173).

The other two are caught in the guest as the extent's own header
is read, so the operation fails rather than printing a message
about the extent:

- **A compressed sparse extent**, one whose header carries
  `FLAG_COMPRESSED`. qemu-img decompresses these; instar's
  descriptor reader does not reach its compressed-grain path from
  an extent.
- **A sparse extent whose header capacity is not the span the
  descriptor line declares.** qemu takes the span from the
  extent's own header and ignores the descriptor line; the host
  writes the line into the extent table (`info` reports the header's
  capacity, as qemu-img does, see
  [vmdk-extents.md](/components/instar/vmdk/vmdk-extents/#instar-support)). Where
  the two differ every later extent sits at a different virtual
  offset for qemu than in instar's table, so the image is refused
  rather than read in a layout qemu does not see. qemu writes the
  same number in both places when it creates a split image, so
  this never fires on a qemu-created one.

A sparse extent whose header cannot be read, carries no VMDK4
magic, or declares a zero grain size is refused the same way;
`info` reports no cluster size for it rather than guessing, which
is as close as a description of the descriptor can come to
qemu-img's refusal to open the image at all.

## Differencing images

A differencing VHD (footer disk type 4) or VHDX (`HasParent` set) stores
only the sectors that differ from a parent image. `convert` composes such
a source against its parent: it reads the parent's own backing chain
(following relative references beside the source, rejecting anything
outside the allowlist) and serves each sector from whichever image in the
chain actually owns it, so the output is byte-identical to the chain
flattened by hand.

If the source's own chain has no parent to read — a differencing image
with an empty or absent parent reference — `convert` still refuses it,
rather than composing from nothing:

```
convert: a differencing <VHD|VHDX> image in the chain convert was given
has no parent behind it, so the sectors it leaves to its parent could
not be composed
```

and exits 1 with no output file left behind. If the chain names a parent
that cannot be resolved — the file is missing, or outside the backing
file allowlist — discovery fails before any guest device is attached and
`convert` reports that instead, again leaving no output file.

See the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for the
per-operation record.
