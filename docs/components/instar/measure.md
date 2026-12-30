# `instar measure` — predict file size for a target format

`instar measure` predicts the file size required to convert a source image
(or a hypothetical empty image of a given size) to a target format. It is
the safe, sandboxed equivalent of `qemu-img measure`, with byte-for-byte
output parity for the targets qemu-img supports plus instar-specific support
for vmdk, vpc (VHD), and vhdx targets that qemu-img cannot measure.

The input accepts an `http://` or `https://` URL; see [remote-input.md](/components/instar/remote-input/).

## Synopsis

```
instar measure [OPTIONS] [INPUT]
```

Exactly one of `--size SIZE` or a positional `INPUT` file path is required.

Common options:

```
  -O, --target-format <FMT>       raw | qcow2 | vmdk | vpc | vhdx
                                  Default: raw
  -s, --size <SIZE>               Hypothetical image size, qemu-img's grammar
                                  (case-insensitive B/K/M/G/T/P/E
                                  suffix, fraction allowed)
  -f, --format <FMT>              Source format override (usually auto-detected)
      --output <FORMAT>           human (default) | json
  -o, --options <KEY=VALUE,...>   qemu-img-style options (repeatable)
```

Per-target option flags (alternatives to `-o`):

```
  qcow2: --cluster-size, --refcount-bits, --extended-l2,
         --lazy-refcounts, --compat, --preallocation, --compress
  vmdk:  --subformat, --grain-size
  vpc:   --subformat, --block-size
  vhdx:  --subformat, --block-size
```

The full flag surface is reported by `instar measure --help`.

## Target formats

| Target | Source-image mode | --size mode | qemu-img parity |
|--------|-------------------|-------------|-----------------|
| raw    | Yes | Yes | byte-identical |
| qcow2  | Yes | Yes | byte-identical |
| vmdk   | Yes | Yes | instar-only |
| vpc    | Yes | Yes | instar-only |
| vhdx   | Yes | Yes | instar-only |

For raw and qcow2 targets, instar's `--output=human` and `--output=json`
output matches `qemu-img measure` exactly across every qemu-img version from
6.0.0 through 10.2.0 (verified by the cross-version baseline matrix in
`instar-testdata`).

## Output format

Human (default):

```
required size: 327680
fully allocated size: 1376256
```

JSON (`--output=json`):

```json
{
    "required": 327680,
    "fully-allocated": 1376256
}
```

Note the hyphen in `fully-allocated`. Four-space indent, no trailing comma
after the last field — these match qemu-img exactly.

For qcow2 v3 sources targeting qcow2, instar emits an additional `bitmaps`
field (count of persistent qcow2 bitmaps the conversion would preserve,
currently always 0). qemu-img has the same rule. The gate uses a 4+4 byte
peek of magic and version; see
[`bitmaps` field emission rule](#bitmaps-field-emission-rule).

## `-o key=value,...` reference

Repeatable; later `-o` invocations override earlier ones. Individual flag
values are overridden by matching `-o` keys when both are specified.

### qcow2

Honoured:
- `cluster_size`, `compat` (0.10|1.1), `refcount_bits`
- `extended_l2` (on|off; requires `cluster_size >= 16k`, as `create`
  does -- a target nothing can create is not one to measure),
  `lazy_refcounts` (on|off)
- `compression_type` (zlib|zstd), `preallocation` (off|metadata|falloc|full)

Rejected (future work):
- `backing_file`, `backing_fmt`, `data_file`, `data_file_raw`, `encrypt.*`

### vmdk

Honoured:
- `subformat` (monolithicSparse|streamOptimized|monolithicFlat|
  twoGbMaxExtentFlat|twoGbMaxExtentSparse), `grain_size`; also accepted
  as `--subformat`
- `preallocation` (off|falloc|full) — accepted for vmdk, vpc and vhdx
  alike, and the answer is the one `off` gives. `preallocation=metadata`
  is refused (`measure: preallocation=metadata is not supported for
  FORMAT`), through `-o` and through `--preallocation`. qemu-img refuses
  metadata preallocation for these formats when it creates them
  (`handle_aiocb_truncate()` in qemu 7.0.0's `block/file-posix.c`), and
  measure predicts what instar's own writer produces.

The answer is the sum of every file the subformat writes, descriptor
included. That is not new with the split subformats: `monolithicFlat` is
a descriptor plus one extent and has always been measured as the sum of
both. For a layout of up to 65 files (a descriptor and at most 64
extents) it needs saying. For a 1 GiB image, `twoGbMaxExtentFlat` gives a
required size of 1,073,742,464 bytes, which is also its fully allocated
size, and an empty `twoGbMaxExtentSparse` gives 197,248; at 5 GiB they
are 5,368,710,016 and 852,864.

The descriptor's contribution is an upper bound, not a length, and the
bound grows with the extent count: `512 + 128 * extent_count` bytes. This
looks like a bug and is not. `measure` is never given an output path, and
every extent line in a split descriptor names a file derived from that
path, so the exact length cannot be known when the prediction is made. A
bound that is too large makes `required` safe; one that is too small
makes it a lie. The bound holds for output names up to roughly 95
characters of stem (an extent line is about 31 bytes plus the stem
against the 128 allowed); `create` does not limit the length, so a longer
name makes the descriptor term short by the excess, a few bytes per
extent. The real descriptors are 349 bytes for a one-extent flat
image and 418 for a three-extent one (351 and 420 for the sparse
siblings, `twoGbMaxExtentSparse` being two characters longer than
`twoGbMaxExtentFlat`), against bounds of 640 and 896.

qemu-img cannot measure these formats as a *target*, so there is no
qemu-img answer to compare with: `qemu-img measure -O vmdk` answers
`Block driver 'vmdk' does not support size measurement` and exits 1 at
every version (measured at 6.0.0, 10.0.7, 10.2.0 and 10.0.13). The
refusal is target-side only -- `qemu-img measure -f vmdk` reads a VMDK
*source*, including a split descriptor, and answers normally -- so the
missing oracle is for what instar would write, not for what it reads.

For the split subformats the figures are instead checked against what
instar's own `create` and `convert` write, which match qemu-img's
structure and extent lengths across the eighty pinned builds and its
bytes against the host build; `tests/test_measure_vmdk_split.py` does
the checking.

Accepted but no size effect:
- `adapter_type`, `hwversion`, `toolsversion`, `zeroed_grain`
- `grain_size` for the two flat subformats, which have no grains (`create`
  refuses it there)

The split subformats are predicted for any size, including above the 64
extents (128 GiB) that instar's `create` and `convert` refuse; qemu-img
has no such limit and the arithmetic is the same.

### vpc (VHD)

Honoured:
- `subformat` (dynamic|fixed)

Accepted but no size effect:
- `force_size`, `force_size_calc`

### vhdx

Honoured:
- `subformat` (dynamic|fixed), `block_size`

The virtual size is at most 64 TiB (70368744177664 bytes), the largest
VHDX qemu-img creates. A larger `--size` is refused before the guest
runs (`measure: virtual size N exceeds the VHDX maximum of 64 TiB
(70368744177664 bytes)`). A larger source is read, and then refused with
`measure failed: source virtual size exceeds the VHDX maximum of 64 TiB
(70368744177664 bytes)` (`MeasureResult::ERROR_TOO_LARGE`), not as an
unsupported source format. A size that is not a multiple of 512 is
measured rounded up to one, as convert and create record it.

Accepted but no size effect:
- `log_size`, `block_state_zero`

`-o subformat=fixed` measures a fixed VHDX, which is dense: every payload
byte is in the file whether or not the source block held data. `required
size` and `fully allocated size` are therefore equal, and both are the
fixed file length: the fixed data start — the end of the BAT and metadata
regions plus the 4 MiB qemu-img leaves for future expansion, which
`block_size` sizes through the BAT and which is 4 MiB past the data start
a dynamic image uses (8 MiB rather than 4 MiB for a small image) — plus
the virtual size rounded up to 512 bytes. The source's
allocation is not read, so the answer does not vary with its content.
`block_state_zero` does not change the answer either: `off` and `on`
differ in the BAT entry state written (`FULLY_PRESENT` versus `ZERO`),
not in the file length.

qemu-img cannot measure VHDX (`Block driver 'vhdx' does not support size
measurement`), so this number, like the dynamic one, has no external
oracle. It is checked against the length of the file `convert -O vhdx
--subformat fixed` writes for the same source and block size.

### raw

No options accepted. Any `-o` key with `-O raw` is rejected with an error.

A raw target's `required` and `fully allocated` are the virtual size
rounded up to a 512-byte sector, which is what qemu's `raw_measure`
answers: `--size 1025` is 1536 and `--size 1` is 512.

`--size` takes qemu-img's full size grammar, including a hexadecimal
value without a multiplier suffix after it (`--size 0x10` is 16 bytes);
see
[docs/quirks/output.md § The size grammar on the command line](/components/instar/quirks/output/#the-size-grammar-on-the-command-line).
The largest accepted size is `i64::MAX`, as `qemu-img measure`'s is;
above that instar refuses with a message naming the limit.

## Known divergences from qemu-img

For raw and qcow2 targets, instar measure matches qemu-img exactly on the
cross-version baseline matrix. The divergences are the source-image scanner
cases below and the refused options and extreme sizes after them.

### Known scanner divergences from qemu-img

A handful of source-image cases exhibit small numeric divergences because
instar's parser scanners are simpler than qemu-img's:

- **Raw sources with on-disk sparse extents**: instar over-reports `required`
  because the raw scanner does not use `SEEK_HOLE`/`SEEK_DATA`. qemu-img does.
- **QCOW2 sources for some real-world images**: instar's scanner counts
  allocated bytes slightly differently. Likely a compressed-cluster or
  extended-L2 subcluster edge case under investigation.
- **QCOW2 sources with backing chains**: instar reports the top layer's
  allocations only. qemu-img consults the chain. Tracked as
  [#642](https://github.com/shakenfist/instar/issues/642); the same
  plumbing closes this for a VHD or VHDX chain, whichever format the
  chain is in.
- **VHDX sources**: instar counts only blocks whose BAT entry is fully or
  partially present, so it reports a smaller `required` than qemu-img for
  any source with `ZERO`, `NOT_PRESENT` or unmapped blocks, and an equal
  one when every payload block is present. qemu-img counts every block of
  a VHDX source as allocated: its `required` equals its `fully allocated`,
  whatever the BAT says. A partially present block counts as a whole block
  on both sides, so instar can over-report within such a block. For a
  64 MiB dynamic VHDX with 2 of 8 blocks written, `measure -O qcow2` gives
  instar `required size: 17104896` and qemu-img `required size: 67436544`;
  both report `fully allocated size: 67436544`.

  A `fixed` VHDX *source* is not automatically the equal case: it is
  `block_state_zero` that decides what its BAT says. Written with
  `block_state_zero=on`, qemu-img's default, every payload entry is `ZERO`
  however dense the file is, so instar counts none of them and reports the
  bare target-metadata floor — 327680 against qemu-img's 17104896
  (which is also its `fully allocated`) for a 16 MiB fixed VHDX
  (`vhdx-fixed-16M`) measured to a qcow2 target against qemu-img 10.0.
  Written with `block_state_zero=off` and content in the blocks, the
  entries are `FULLY_PRESENT` and the two agree. (This is about measuring
  a fixed VHDX as the *source*; measuring one as the *target*,
  `-O vhdx -o subformat=fixed` above, is unaffected by `block_state_zero`.)
- **DMG sources are refused**: a source whose final 512-byte window holds a
  koly trailer is refused host-side before the guest starts, with
  `measure: DMG source images are not supported (use qemu-img measure
  instead)`. `qemu-img measure` reads a DMG, so it is the workaround.
  Only a local path is probed: an `http(s)://` source still reaches the
  guest and is measured as raw. See
  [quirks/detection.md#dmg-in-the-in-place-ops-refused-on-content-1001](/components/instar/quirks/detection/#dmg-in-the-in-place-ops-refused-on-content-1001).
- **VMDK descriptor sources are refused**: a source whose VMDK is a text
  descriptor — `monolithicFlat`, or either `twoGbMaxExtent` subformat —
  is refused in a host-side pre-check before the guest starts, with
  `measure: VMDK descriptor source images are not supported (use
  convert -f / qemu-img instead)`. `qemu-img measure` reads these images,
  so it is the workaround. The refusal is policy rather than inability:
  `info`, `check`, `compare` and `convert` read the same images. The
  asymmetry is deliberate for now: instar can write a split VMDK, and
  measure one as a target, that it still refuses to measure as a source
  (issue #1110). See
  [map.md](/components/instar/map/#vmdk-multi-extent-sources-are-refused).
- **VMDK multi-extent source layouts**: instar's extent map propagation
  differs from qemu-img for some non-trivial layouts.

The canonical list of test cases skipped due to these divergences is
`KNOWN_SOURCE_SCANNER_DIVERGENCES` in `tests/test_measure.py`. Each entry
names the divergence category.

### `--image-opts` is rejected

`qemu-img measure --image-opts driver=qcow2,file.filename=...`
accepts a descriptor-based source specification. instar does
not support this form and errors out with a clear message.
Use the positional `INPUT` argument or `--size SIZE` instead.

### `-o help` is rejected

`qemu-img measure -o help -O qcow2` prints the available
options for the target format. instar errors out with a
clear message. Use `instar measure --help` for the available
individual flags; the [`-o key=value,...` reference](#-o-keyvalue-reference)
above lists the `-o` keys per target.

### `bitmaps` field emission rule

For `--output=json` with `-O qcow2` and a qcow2 v3 source
image, instar emits a leading `"bitmaps": 0` field (and the
equivalent `bitmaps size: 0` trailing line in human output).
This matches qemu-img's behaviour exactly:

- target = qcow2 AND source = qcow2 v3 (compat=1.1): emit
  the field.
- target = qcow2 AND source = qcow2 v2 (compat=0.10): omit.
- target = qcow2 AND `--size SIZE` mode: omit.
- target ≠ qcow2: omit.

instar's gate is a 4+4 byte peek of the source's first
sector (magic + version field). See `src/vmm/src/chain.rs`
for the helper `peek_is_qcow2_v3`.

### `--size` has qemu-img's ceiling, and the top 511 bytes of it are unanswerable

`qemu-img measure` refuses a `--size` above `i64::MAX` --
`Invalid image size specified. Must be between 0 and
9223372036854775807.` -- and so does instar, with its own wording,
matching `create`'s ceiling message.

Below that ceiling the two agree except at the very top. `-O raw`
rounds the size up to a 512-byte sector (qemu's `raw_measure` does the
same), so every size from `2^63 - 511` to `i64::MAX` rounds to exactly
`2^63`. instar's `MeasureOutput` carries a summability invariant --
`required + fully_allocated` must fit in a `u64`, which
`fuzz_measure_calc` checks and which fifteen issues were filed against
-- and two values of `2^63` sum to `2^64`, so those 511 sizes answer an
overflow error where qemu-img answers `required size:
9223372036854775808` (measured against qemu-img 10.0.13).

This is a chosen failure mode rather than an oversight: before the
#903 rounding those sizes answered the unrounded size, which was
simply the wrong number, and an error for an absurd input is better
than a wrong answer for one. Pinned by
`raw_measure_near_the_i64_ceiling_chooses_its_failure_mode`.

### Convert-vs-measure size bounds for vmdk / vpc / vhdx

For target formats qemu-img cannot measure, the bound that
`instar measure` predicts must accommodate the convert
writer's actual output size. The relationship is:

- `instar convert -O <fmt>` output ≤
  `fully_allocated + max(1 MiB, fully_allocated / 16)`.
- The lower bound (`actual >= required`) is permissive:
  instar's parser scanners can over-report `allocated_bytes`
  and convert's zero-skipping can produce strictly less than
  `required`. That is not a bug.

The cushion absorbs the convert writer's per-block sector
alignment slack — each allocated block and metadata region
is padded to the output sector size (default 64 KiB), so the
cumulative overhead scales with block count.
`scripts/differential-fuzz.py::op_measure` and the round-
trip tests in `tests/test_measure.py::TestMeasureRoundTrip`
both use this same bound.

## Malformed block tables

`measure`'s VHDX and VHD allocation scans refuse a block whose table
entry names a byte range that is the image's own structure, rather than
counting it as allocated. For VHDX that is file offset zero, where the
file identifier and headers live, or a range overlapping any region the
image's region table declares; for VHD it is a BAT entry whose block
overlaps a region the image declares, which at an entry of zero is the
footer copy and the dynamic header. This is the same test the guest
chain walker already applies when reading such a block for `convert`,
`dd`, `compare`, `bench` and `rebase`; `measure`'s own whole-table scan
did not apply it until recently, so it could count a block one of those
operations already refused to read:

```
measure: source block table names a block inside the image's own
structure (at file offset zero, or overlapping a region the image
declares); the format is recognised, the image is malformed
```

Exit 1, the same as any other refused source.

The format is recognised and the image parsed far enough to walk its
BAT, so the message deliberately does not say "unsupported format" —
that would send a user hunting a format problem that is not there. A
block declared immediately past the last region in the table is
unaffected and still measures normally. See
[docs/format-internals.md § vhdx](/components/instar/format-internals/#vhdx) for the
predicate both the readers and this scan share.

The VHD half said `measure: source image is unsupported format` until
recently, which is the one thing it is not: the format was understood
well enough for the scan to find the contradiction. The two formats now
answer alike.

## Future work

- SEEK_HOLE detection in the raw scanner.
- VHDX scanner partial-block-state walk.
- VMDK multi-extent sparse propagation.
- QCOW2 scanner backing-chain composition.
- QCOW2 compressed-cluster / extended-L2 subcluster overcount investigation.
- `encrypt.format=luks` aware sizing.
- `-l SNAPSHOT` snapshot-targeted measurement.
- `--image-opts` parsing.
- `-o help` listing.

For per-format size formulas implemented today, see
`src/crates/measure/src/lib.rs`.

## Examples

Predict size for a 1 GiB hypothetical qcow2 with the default cluster size:

```
instar measure --size 1G -O qcow2
```

Same but with a 4 KiB cluster size:

```
instar measure --size 1G -O qcow2 -o cluster_size=4k
```

Predict size for converting a qcow2 image to raw:

```
instar measure -O raw mydisk.qcow2
```

JSON output for scripting:

```
instar measure -O qcow2 --output=json mydisk.vmdk
```

Predict an instar-only target (qemu-img cannot do this):

```
instar measure -O vhdx mydisk.qcow2
```

## Differencing images

A differencing VHD (footer disk type 4) or VHDX (`HasParent` set) stores
only the sectors that differ from a parent image. `measure` reads an
image on its own rather than composing a parent chain into it, so it
refuses such a source by name and exits 1 rather than reporting a
required-size estimate that ignores the parent's data:

```
measure: source is a differencing <VHD|VHDX> image, and measure reads an
image on its own rather than composing a parent into it, so the sectors
it leaves to its parent could not be composed
```

`instar info` is the exception — it reports the parent as a backing file
instead of refusing. `convert`, `dd`, `compare`, `bench` and `rebase` do
compose a differencing source against its parent; see the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for the per-operation
record.

This refusal is deliberate, not merely unimplemented: `measure` reports
on one image, and a differencing child's own blocks are almost always
intact while the required size they describe only covers part of the
image. Whether that should change anyway is tracked as
[#643](https://github.com/shakenfist/instar/issues/643), open and not
settled either way.
