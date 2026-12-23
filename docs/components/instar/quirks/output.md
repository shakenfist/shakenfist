# qemu-img quirks: sizes and output

How instar's output matches qemu-img's where it rounds, formats or
reports sizes, and where instar's default output differs. Part of
[qemu-img quirks](/components/instar/quirks/), which explains the safe and unsafe
classification and the `--ignore-quirks` and `--unsafe-quirks` flags.

## Extra Detail Mode

instar can provide additional format-specific information that qemu-img does not
output. This extra information is disabled by default for qemu-img compatibility,
but can be enabled with the `--extra-detail` flag.

### VDI Format-Specific Information

qemu-img does not output `format-specific` information for VDI (VirtualBox)
images, even though the format contains useful metadata:

```json
{
    "format": "vdi",
    "format-specific": {
        "type": "vdi",
        "data": {
            "image-type": "dynamic",
            "block-size": 1048576,
            "blocks-in-image": 10,
            "blocks-allocated": 0,
            "uuid": "914d94c9-e6a6-4968-9064-29fd03a9cdc2"
        }
    }
}
```

**Default behavior**: instar matches qemu-img by not outputting VDI format-specific
information.

**With `--extra-detail` flag**: instar outputs the VDI format-specific section,
providing additional metadata about the image structure.

### When to Use `--extra-detail`

Use this flag when you need:
- VDI image type (dynamic vs fixed)
- VDI block allocation statistics
- VDI image UUID

The extra information is particularly useful for:
- Debugging VirtualBox image issues
- Migration planning (understanding allocation patterns)
- Image inspection and auditing

---

## QCOW2 disk_size Calculation

**Classification: Safe Quirk**

### Observed Behavior

For QCOW2 files, `qemu-img info` reports a `disk size` that may differ from the
actual file size on disk. For example, with a generated QCOW2 v2 test file:

- Actual file size (from `stat` or `ls -l`): 196616 bytes
- qemu-img reported disk size: 197120 bytes (192 KiB)
- Difference: 504 bytes

### Root Cause

qemu-img calculates the "disk size" based on the QCOW2 internal structure,
specifically by finding the highest allocated offset in the file's metadata
(L1 table, refcount table, etc.) and rounding up to a sector boundary (512
bytes).

For the test file:
- L1 table offset: 196608 (0x30000)
- L1 table has 1 entry (8 bytes)
- Actual file end: 196608 + 8 = 196616 bytes
- qemu-img calculation: 196608 + 512 = 197120 bytes (sector-aligned)

### Why This Happens

qemu-img appears to calculate "disk size" as the expected size based on the
image's internal structure, not the actual filesystem size. This calculation:

1. Finds the highest used offset in metadata structures
2. Rounds up to the nearest sector boundary (512 bytes)
3. Reports this as the "disk size"

This approach makes sense for images that might be sparse or have trailing
allocations, but can report larger sizes than the actual file.

### instar Behavior

**Default behavior**: instar matches qemu-img by calculating disk size based
on the image's internal metadata structure, rounded up to sector boundaries.
This ensures drop-in replacement compatibility.

**With `--ignore-quirks` flag**: instar reports the actual file size from the
underlying storage, matching what `stat` or `ls -l` reports.

### Why Match qemu-img?

Since instar aims to be a drop-in replacement for `qemu-img info`, matching
the output exactly (including this calculation) reduces friction for users
migrating from qemu-img. Scripts and tools that parse qemu-img output will
work unchanged.

The `--ignore-quirks` flag provides an escape hatch for users who need the
true filesystem size.

### Test Implications

The test file `qcow2_v2.qcow2` in instar-testdata was generated with qemu-img
(`qemu-img create -f qcow2 -o compat=0.10 ...`). By matching qemu-img's
calculation, tests can perform exact output comparison.

## Block-Rounded Disk Size

**Classification: Safe Quirk**

### Observed Behavior

qemu-img reports "disk size" rounded up to filesystem block boundaries (4096
bytes), not the actual file size.

For the QCOW2 v2 test file:
- Actual file size: 196616 bytes
- qemu-img disk size: 200704 bytes (196 KiB)
- Calculation: ceil(196616 / 4096) * 4096 = 49 * 4096 = 200704

### instar Behavior

**Default behavior**: instar matches qemu-img by rounding file size up to
4096-byte blocks.

**With `--ignore-quirks` flag**: instar reports the actual file size.

## The size grammar on the command line

**Classification: Safe Quirk**

Every size instar takes on the command line -- `create`'s `SIZE`,
`resize`'s `[+-]SIZE`, `measure --size`, `bench`'s buffer, step and
offset, `map`'s window, `dd`'s `bs`, `count` and `skip` -- is parsed
with qemu's grammar: an integer, an optional decimal fraction, and an
optional one-character multiplier from `B` (one byte), `K`, `M`, `G`,
`T`, `P`, `E`. **The multiplier is case-insensitive**, here and in
qemu-img: `qemu_size_suffix_mul` upper-cases the byte before it
matches, so `1m` and `1M` are the same megabyte and the per-command
pages enumerate one case only for brevity. A fraction needs a
multiplier that scales, so `1.5M` is 1572864 and `1.5` and `1.5b` are
refused; a fraction that is not a whole number of bytes rounds to the
nearest byte, halves upwards.

The fraction is carried through an `f64`, scaled to 64.64 fixed point
and then multiplied by the suffix -- which is what qemu's `do_strtosz`
does, so it is a parity requirement and not a shortcut. A double's
53-bit mantissa runs out before a 64-bit fixed-point fraction does, so
a fraction at the top of the range is not the exact value: 1.1 EiB is
1268213655067531673.6 bytes exactly, and both tools answer
1268213655067531680. Computing the fraction exactly with integer long
division would make instar disagree with the oracle, so the inexactness
is pinned rather than fixed
(`qemu_img_size_fractions_carry_the_same_double_qemu_carries`).

A hexadecimal size -- `0x` or `0X` and hex digits -- is accepted, as
qemu accepts one. Two points of its grammar are not obvious:

* **`b` and `e` after `0x` are digits, not suffixes.** The base-16
  parse consumes hex digits greedily, so `0x200b` is 8203 bytes rather
  than 0x200 bytes and `0x1000e` is 65550 rather than 0x1000
  exbibytes. Measured on every static build from 6.0.0 to 10.2.0.

* **The `0x` has to start the number.** `00x10`, `10x5` and `0.0x10`
  keep the `x` as trailing input and are refused, by qemu-img as well.

A multiplier suffix on a hex number (`0x200k`, `0x10g`) is refused,
and that is where the versions disagree. Measured across all 80 static
builds, creating a raw file and reading its length back:

| | `0x10` | `0x10g` |
|---|---|---|
| qemu-img 6.0.0 - 7.2.22 | 16 bytes | 16 GiB, with `warning: Using a multiplier suffix on hex numbers is deprecated` |
| qemu-img 8.0.0 - 10.2.0 | 16 bytes | `Invalid image size specified` |
| instar | 16 bytes | refused |

So the boundary is **8.0.0**, not 10.0 as the deprecation text's age
suggests. instar takes the 8.0.0 rule on every profile, which leaves
one divergence: emulating a qemu-img older than 8.0 (`--qemu-version
7.2`, or a distro that ships one) refuses `0x10g` where the real
qemu-img would warn and accept it as 16 GiB. Gating it on the profile
would mean threading the resolved profile into every size-parsing call
site -- `create`, `resize`, `measure`, `bench`, `map` and `dd` all
parse before a profile is resolved -- for a syntax qemu deprecated and
then removed, so the divergence is recorded rather than implemented.

Two further things differ from qemu-img 10.0.13, both deliberate:

* **A size wider than `u64` is a range error.** `0xffffffffffffffffff`
  gets instar's overflow message rather than its syntax message, which
  is the distinction `bench` renders; qemu-img answers `Must be between
  0 and 9223372036854775807` for it, and for any size above `i64::MAX`.

* **A trailing space is tolerated.** instar's parsers trim their input,
  so `1.5M ` is a size; qemu-img refuses it, because its parser
  requires the suffix to be the last character. Leading whitespace and
  a leading `+` are accepted by both.

qemu's rules were read from `do_strtosz` and `suffix_mul` in
`util/cutils.c` (`instar-testdata/qemu-sources/7.0.0`) and then
measured against qemu-img 10.0.13, which is the oracle the suite
cross-validates against. The measurement reads a parsed size back
exactly by resizing a raw file, whose length is whatever was asked for;
`create` would round it up to 512 and hide the last byte. An
exbibyte-scale size needs no exbibyte of filesystem: `qemu-img create`
echoes the size it parsed (`size=1268213655067531680`) before it tries
to allocate it.

## Human-Readable Size Formatting

**Classification: Safe Quirk**

### Observed Behavior

qemu-img uses `%0.3g` printf format (3 significant figures) for human-readable
sizes. This rounds to 3 significant figures, with the number of decimal places
depending on the magnitude:

**For values >= 100** (displayed as integers):

Rounds to nearest integer using "round half to even" (banker's rounding):
- 126.998 GiB → "127 GiB" (rounds up from 126.998)
- 192.5 KiB → "192 KiB" (rounds to even from 192.5)
- 256.5 KiB → "256 KiB" (rounds to even from 256.5)
- 127.5 GiB → "128 GiB" (rounds to even from 127.5)

**For values 10-99** (displayed with 1 decimal place):

Standard rounding applies:
- 20.6875 MiB → "20.7 MiB" (rounds from 20.6875)
- 15.44 KiB → "15.4 KiB" (rounds from 15.44)

**A zero size** is `0 B`, with its unit like any other value:
`size_to_str` has no zero case, so for `val == 0` it takes `i = 0` and
`div = 1` and prints the empty prefix. instar rendered a bare `0` until
#941.

### Technical Details

This behavior stems from C printf's `%0.3g` format which:
1. Rounds to 3 significant figures using "round half to even" (banker's rounding)
2. Removes trailing zeros after the decimal point
3. For integer results, displays no decimal point

The key distinction is at exact midpoints (like 192.5): C rounds to the nearest
even number (192), while Rust's default `round()` rounds away from zero (193).

### instar Behavior

**Default behavior**: instar matches qemu-img's formatting using banker's rounding:
- Values >= 100: round to nearest integer (ties to even)
- Values 10-99: round to 1 decimal place (ties to even)
- Values 1-9: round to 2 decimal places (ties to even)
- Values < 1: round to 3 decimal places (ties to even)

**With `--ignore-quirks` flag**: instar uses consistent rounding with 1 decimal
place when the value is not a whole number (e.g., "192.5 KiB" instead of
"192 KiB").

## Child Node File Length

**Classification: Safe Quirk**

### Observed Behavior

In qemu-img 8.0+, the Child node '/file' section reports a "file length" (human)
or "virtual-size" (JSON) that may differ from the actual filesystem size.

qemu-img reports the **larger** of:
1. The actual filesystem file size
2. The calculated size based on internal metadata (e.g., L1 table offset
   rounded up to sector boundary for QCOW2)

For files with data beyond the metadata structures (like real disk images),
qemu-img reports the actual file size. For minimal files where the metadata
calculation exceeds the actual size (like empty test images), it reports the
metadata-based calculation.

### Example

For a minimal QCOW2 v2 test file:
- Actual file size: 196616 bytes
- L1 table calculation: (196608 + 512) = 197120 bytes
- qemu-img file length: max(196616, 197120) = 197120 bytes

For a real disk image (cirros):
- Actual file size: 21692416 bytes
- L1 table calculation: much smaller (metadata is at the start)
- qemu-img file length: max(21692416, calc) = 21692416 bytes

### instar Behavior

**Default behavior**: instar matches qemu-img by reporting the larger of the
actual file size and the internal metadata calculation.

**With `--ignore-quirks` flag**: instar reports the actual filesystem size.

## VHD Virtual Size Calculation

**Classification: Safe Quirk**

### Observed Behavior

qemu-img calculates VHD virtual size differently depending on the creator
application that produced the VHD file. The VHD footer contains both a
"current size" field (explicit virtual size in bytes) and CHS geometry values
(cylinders, heads, sectors per track).

**For Virtual PC and legacy qemu VHDs** (creator_app = "vpc " or "qemu"):

qemu-img calculates virtual size from CHS geometry:
```
virtual_size = cylinders × heads × sectors_per_track × 512
```

**For modern applications** (Hyper-V, Disk2vhd, XenServer, Azure, etc.):

qemu-img uses the disk_size field directly from the VHD footer.

### Example

For the `virtualpc-dynamic.vhd` test image (created by Virtual PC):
- Footer disk_size field: 136,365,211,648 bytes
- CHS geometry: 65,278 cylinders × 16 heads × 255 sectors
- CHS-calculated size: 65,278 × 16 × 255 × 512 = 136,363,130,880 bytes
- qemu-img reports: 136,363,130,880 bytes (CHS calculation)

The difference (2,080,768 bytes) exists because Virtual PC's geometry algorithm
cannot exactly represent the requested size, so it rounds down to the nearest
CHS-representable value.

### Why This Matters

Virtual PC and original qemu create VHD files that rely on CHS geometry for
compatibility with legacy systems. Using the disk_size field directly for
these images would report a larger virtual size than the geometry can address,
potentially causing data corruption if writes exceed the CHS-addressable range.

### Maximum CHS Geometry

When CHS geometry reaches maximum values (65,535 × 16 × 255 = 267,382,800
sectors = ~127 GiB), qemu-img falls back to using the disk_size field
regardless of creator application. This prevents truncation for large disks.

### Known Creator Applications

| Creator App | Size Method | Application |
|-------------|-------------|-------------|
| `vpc `      | CHS         | Microsoft Virtual PC |
| `qemu`      | CHS         | qemu (legacy) |
| `qem2`      | disk_size   | qemu (modern) |
| `win `      | disk_size   | Microsoft Hyper-V |
| `d2v `      | disk_size   | Disk2vhd |
| `tap\0`     | disk_size   | XenServer |
| `CTXS`      | disk_size   | XenConverter |
| `wa\0\0`    | disk_size   | Microsoft Azure |

### The rule changed in qemu-img 10.0

The table above is the **qemu-img 10.0+** rule, and it is the one instar
implements. Before 10.0, qemu-img worked from the opposite default: it used
CHS geometry for *every* creator application except `win ` and `qem2` (or when
CHS was at maximum). The two rules agree for every creator app in the table
whose behaviour anyone has documented — `vpc `, `qemu`, `win `, `qem2` and
`d2v ` all resolve identically on both sides of 10.0 — but they disagree for
any creator app not on that list.

Measured across qemu-img 6.0.0 to 10.2.0 on a VHD whose CHS addresses less
than its disk_size field:

| Creator app | qemu-img < 10.0 | qemu-img >= 10.0 | instar |
|-------------|-----------------|------------------|--------|
| `vpc `      | CHS             | CHS              | CHS |
| `win `, `qem2` | disk_size    | disk_size        | disk_size |
| anything else (e.g. `xen `, `azur`, zeros) | **CHS** | **disk_size** | disk_size |

### Known divergence: unknown creator apps under emulated qemu < 10.0

instar always applies the 10.0+ rule, so when it is emulating an older
qemu-img (`--qemu-version 7.2`, or running on a distro whose qemu-img predates
10.0) it reports the disk_size field for an unrecognised creator app where the
real older qemu-img would report the CHS product.

The exposure is narrow: it needs a VHD whose creator app is outside the table
*and* whose CHS geometry disagrees with its disk_size field. No such image
exists in the test corpus — the Virtual PC, Hyper-V and Disk2vhd fixtures all
resolve identically on every qemu version. instar's own VHD writer cannot
produce one either, because it stamps `qem2` (see below).

This is documented rather than fixed because the size rule is evaluated
**guest-side** (`src/operations/info`), so gating it on the output profile
would mean widening the guest ABI to carry the emulated version. That is a
disproportionate change for a case with no demonstrated real-world image; the
measurements behind it are the table above.

### instar's own VHD output uses `qem2`

instar writes `qem2` — qemu's `force_size` marker — as the creator app of
every VHD it produces, which makes every qemu-img version read the size from
the disk_size field.

This is deliberate and load-bearing. instar preserves the requested
virtual size (rounded up to a 512-byte sector, as every create does)
rather than rounding it up to a CHS-representable value the way
`qemu-img create -f vpc` does, so its footers can declare a size the CHS
geometry does not fully address (for a 2 MiB image, by 8192 bytes). Under any
creator app that resolves to CHS, every qemu-img before 10.0 would read those
images short and silently truncate the tail. `qem2` states explicitly that the
declared size is authoritative, which is what instar means.

### instar Behavior

**Default behavior**: instar matches qemu-img by checking the creator_app field
and using CHS calculation for "vpc " and "qemu" creators (unless CHS is at
maximum), or disk_size field for all others.

The rule is `VhdFooter::resolved_virtual_size` in `crates/vhd`. It was
implemented twice until #1015 -- once in `info`, which applied it, and
nowhere in the scanner path, which read `current_size` directly -- so
`instar measure` and `instar map` answered about 2 MiB more than `instar
info` for the same Virtual PC image.

Every reader of a VHD's size is one of these three, and which one any
call site is can be checked rather than taken on trust: grep for
`current_size` outside `crates/vhd` and every hit that *reads* a VHD's
size is in the table below. The grep also shows three kinds of hit
that do not -- `src/vmm/src/backing.rs`'s identically-named
`BackingStore` field, which has nothing to do with VHD; the `create`
and `resize` code that *writes* the field; and the fuzz targets and
crate tests.

| Reader | Size it uses | Why |
|---|---|---|
| `info`, `measure`, `map`, and every scanner-path operation (`convert`, `compare`, `dd`, `copy`, `bench`, `commit`, `rebase`) | resolved | they report or walk the disk a reader sees; the scanner path reaches it as `VhdState::virtual_size` |
| `create`'s `-b BACKING` probe | resolved | the parent is being read, and `qemu-img create` takes the inherited size from `bs->total_sectors`, which `vpc_open` has already resolved. Fixed in the same series as #1015: the rename that found the scanner path did not catch this one, because it goes through `VhdFooter` rather than `VhdState` |
| `check`, and `resize`'s current-size probe | declared (`current_size`) | neither is the virtual size the rule resolves. `check`'s cluster counts come from the BAT length and its fixed-VHD layout checks compare the file's length against the size the file was laid out for; `resize` rewrites that declared field and its planner verifies the old value first. qemu-img refuses to `check` or `resize` a VPC image at all, so there is no oracle either way |

**With `--ignore-quirks` flag**: Currently no change; the VHD size calculation
always matches qemu-img for maximum compatibility.

## Check JSON Schema Consistency

**Classification: Safe Quirk** - Affects JSON output schema predictability.

### Observed Behavior

`qemu-img check --output=json` leaves a key out when its value is zero,
and leaves every figure out for a format whose driver computes none.
A clean qcow2 with nothing allocated produces, on qemu-img 10.0:

```json
{
    "image-end-offset": 262144,
    "total-clusters": 16,
    "check-errors": 0,
    "filename": "test.qcow2",
    "format": "qcow2"
}
```

`corruptions`, `leaks`, `allocated-clusters`, `fragmented-clusters` and
`compressed-clusters` are absent, and appear only once they are greater
than zero. A VMDK or VHDX report has `check-errors`, `filename` and
`format` and nothing else.

### Why This Matters

1. **Inconsistent schema**: Callers must handle both the presence and
   absence of these fields, adding complexity to JSON parsing.

2. **Brittle tooling**: Tools that expect a fixed set of fields may
   break when corruptions are first encountered, or may silently
   treat missing fields as absent rather than zero.

3. **API contract ambiguity**: It is unclear whether a missing field
   means "zero errors" or "not checked".

### instar Behavior

**Default behavior (consistent schema)**: instar always includes
`corruptions`, `leaks`, `refcount-errors` and the five figures,
whatever their values and whatever the format. A VMDK or VHDX report
therefore carries the figures instar's guest computed, which qemu-img
has no equivalent for. instar also always adds `dirty`, `corrupt`,
`chain-errors`, `subcluster-errors` and `repair-incomplete`, which
qemu-img never prints. Keys come in a fixed, readable order rather than
qemu's hash order:

```json
{
    "filename": "/path/to/test.qcow2",
    "format": "qcow2",
    "check-errors": 0,
    "corruptions": 0,
    "leaks": 0,
    "refcount-errors": 0,
    "image-end-offset": 262144,
    "total-clusters": 16,
    "allocated-clusters": 0,
    "fragmented-clusters": 0,
    "compressed-clusters": 0,
    "dirty": false,
    "corrupt": false,
    "chain-errors": 0,
    "subcluster-errors": 0,
    "repair-incomplete": false
}
```

**With `--unsafe-quirks` flag**: instar leaves out `corruptions`,
`leaks`, `refcount-errors` and every figure whose value is zero, so the
keys qemu-img prints are exactly the ones present beside instar's own.
Key order is still instar's.

The human report has no schema to keep fixed, so it follows qemu-img in
both modes; see [The report](/components/instar/check/#the-report).

### Where the figures still differ

- `check-errors` is instar's total error count. qemu-img reports only
  errors internal to the check itself, normally 0 even for a corrupt
  image, and keeps corruptions and leaks separate.
- `refcount-errors` is instar's own count. qemu-img folds refcount
  errors into `corruptions`.
- A qcow2 with more clusters than the scratch tracking bitmap can hold
  is not leak-scanned, so its image end offset is the walk's alone and
  can be lower than qemu-img's.
- An overlay whose backing reference is absolute and missing, but whose
  backing file sits beside the overlay, is checked and exits 0 where
  qemu-img exits 1. Every instar chain reader finds a backing file
  beside the image that names it when the recorded path does not
  resolve; see [chain discovery](/components/instar/chain-discovery/).
- The post-run confirmation that a named backing file opens covers qcow2
  only. A VMDK whose `parentFileNameHint`, or a VHD or VHDX whose
  parent locator, does not resolve is still checked and can exit 0 where
  qemu-img exits 1.
- An ancestor whose sandboxed probe fails because the image is corrupt or
  unparsable is not refused: only the top image is read by the check
  guest, so a structurally sound overlay over such a base exits 0 where
  qemu-img exits 1, and `--repair` is not stopped from writing to it.
  Only a backing reference that does not resolve or is not permitted is
  refused.

## A raw source's virtual size is its file length, rounded to a sector

**Classification: Not a quirk** (recorded because it was one)

A raw or otherwise unidentified image has no header stating a virtual
size. `qemu-img` reports such an image's own file length rounded up to
a 512-byte sector, and so does every instar operation: `info`, the
backing chain discovery that `convert`, `dd`, `compare`, `rebase`,
`commit` and `bench` read (#821), and -- since #907 -- `map` and
`measure`, which have their own paths to the guest.

What made this a divergence is that the guest cannot see the file. It
sees a virtio device whose capacity is counted in input sectors, 64 KiB
by default, so a 1536-byte raw file looked 65536 bytes long from
inside: `map` emitted one extent of that length and `measure -O raw`
answered it, while `instar info` said 1536 for the same file. The host
now states the length in the operation's config
(`MapConfig::input_byte_length`, `MeasureConfig::input_byte_length`)
and the guest rounds that rather than the geometry.

An input whose `stat` length is zero used to be refused outright
rather than answered with a wrong size: an empty file, or a block or
character device, for which Linux reports no length, was attached with
no capacity and errored out of `info`, `map` and `measure`, where
qemu-img answers for it. Both halves are closed (#1030). The host
measures a device node by seeking to the end of it, which is what
qemu-img gets from `BLKGETSIZE64` for a block device and from `lseek`
for a character one, and the three operations answer for a source of
no bytes rather than failing the sector-zero read: `info` reports a
virtual size of `0 B`, `measure -O raw` answers `0` (and `-O qcow2`
answers 196608, the header, refcount and L1 clusters the target needs
whatever it holds, as qemu-img does), and `map` emits the one
zero-length extent qemu-img emits for such a source. That extent is
qemu-img's answer for any empty window, not only an empty source: it
seeds its walk with a zero-length entry at `--start-offset` and prints
it when the walk never runs, so a start offset at or past the end of
any image prints `[{ "start": <offset>, "length": 0, ...}]` in JSON
mode, from both tools, rather than an empty array.

Four things to know about the answers:

* `info` names a zero-length source `unknown` in secure mode and `raw`
  under `--unsafe-quirks`, which is the same rule it applies to every
  source whose format it does not recognise, a megabyte of plain bytes
  included. qemu-img says `raw`.
* a block device is read through its real length, not only measured
  by it. The store the guest reads from takes its length by the same
  seek (`backing::input_length`), because a store bounded by the stat
  answers zeros from the first byte: `info` named a qcow2 on a block
  device `unknown`, with the device's length as its virtual size. The
  `/file` child is `host_device`, as qemu-img names it for any device
  node, and the disk size is `0 B`, which is what qemu-img reports for
  a device's allocation. No block device is reachable from the test
  environment, so the suite asserts this on `/dev/null` and regular
  files, and `tools/verify-block-device-parity.sh` diffs these
  operations, and the ones below, against qemu-img on a loop device in
  a privileged container, by hand. A seek that *fails* on a block device is
  reported as an error rather than as a length of zero, since a block
  device always has one; only a character device answers zero when it
  cannot seek.
* **every operation measures a device it reads by the same seek.**
  The guest `info` probe that chain discovery and `commit` run, and the
  devices a composed chain attaches, external data files included,
  took an input's length from `stat` until #1045, so `convert`,
  `compare`, `dd`, `bench` and `commit` saw a block device as a source
  with no bytes; `check` measured it by the seek already. An in-place
  operation's writable target is still measured by `stat`.
* **the guest half of the #1030 fix reaches past `info`, `map` and
  `measure`**,
  because backing-chain discovery probes an image by running the guest
  `info` operation. Every operation that discovers a chain therefore
  stopped failing on a source with no bytes at the same moment `info`
  did; the table below says what each of them does instead.

| Operation | Before #1030 | Now |
|---|---|---|
| `bench` | `error discovering backing chain for <file>: ...`, and no header | the header, then `Failed request: Input/output error` -- what `qemu-img bench` prints for such a source |
| `compare` | the same discovery failure | `Images are identical.` for two sources of no bytes, which is what qemu-img says |
| `convert`, `dd` | the same discovery failure | a zero-byte output, as qemu-img writes (#1040); see "The size of the output" in [convert.md](/components/instar/convert/) |

`bench`'s divergence registry carried the old behaviour as
`zero-byte-early-failure` and no longer does. The parity both it and
`compare` now have is pinned by
`TestBenchReadBehaviour.test_zero_byte_source_fails_like_qemu_img` and
by `TestCompareZeroLengthSource`; that of `convert` and `dd` by
`tests/test_zero_length_source.py`. `check` does not discover a chain
for a plain input, so none of this reached it; it detects such a source
as raw and exits 63, as qemu-img does (#1041).

`map` also splits the final partial sector, as qemu-img does, because
the file's own bytes end before the virtual size does:

```
$ instar map --output=json odd.raw      # 1025-byte file
[{ "start": 0, "length": 1025, ... "zero": false, "data": true, "offset": 0},
 { "start": 1025, "length": 511, ... "zero": true, "data": false, "offset": 1025}]
```

## Durability of a finished output

An `instar` run that exits 0 has made its output durable, if that output
is an image with metadata in it. A raw target is the exception, and it is
qemu-img parity rather than an oversight.

Measured on qemu-img 10.0.13 (Debian 1:10.0.13+ds-0+deb13u1) with
`strace -f -e trace=fsync,fdatasync,sync_file_range` over a 1 MiB
source, flush syscalls per run:

| Target | qemu-img convert | instar convert | qemu-img create | instar create |
|---|---|---|---|---|
| raw | 0 | 0 | 0 | 1 |
| qcow2 | 4 | 1 | 4 | 1 |
| vmdk (monolithicSparse) | 1 | 1 | 1 | 1 |
| vpc | 1 | 1 | 1 | 1 |
| vhdx | 3 | 1 | 3 | 1 |
| vmdk monolithicFlat | 2 | 2 | 2 | 2 |

Before this was fixed ([#946](https://github.com/shakenfist/instar/issues/946)),
every instar cell except the raw and monolithicFlat rows read 0:
`execute_convert` contained no flush at all, and `create`'s only
`sync_all` sat inside a block gated on `preallocation=falloc|full`, so
"instar flushes a created qcow2 only when it preallocates" was the
accurate statement -- and the default is `off`.

### One flush where qemu issues several

instar issues a single `fsync` per output file, after the last write;
qemu issues up to four. That is not a durability difference. `fsync`
flushes that file's data and its metadata, so one call after the last
write is what "exit 0 means the image is on disk" requires.

qemu's extra calls are interleaved *during* writing, which buys ordering
guarantees part way through a conversion -- a crash mid-run leaves a
prefix qemu can reason about. instar does not claim that property and
this does not add it; `commit` and `rebase` already rely on write
ordering alone, because the guest has no flush primitive to reach an
output device through (see [Flush and durability posture](/components/instar/bench/#flush-and-durability-posture-fsync-census-preserved) for
bench's own census).

### Two measurements recorded rather than matched

* `qemu-img dd -O raw` issues one flush where `qemu-img convert -O raw`
  issues none. instar's `dd` issues none, like its `convert`. Which
  descriptor qemu's single call covers has not been established, and a
  flush added on a guess is worse than a recorded divergence.
* `instar create -f raw` issues one flush where `qemu-img create -f raw`
  issues none, so instar is the stricter of the two here. It predates
  #946 and is left alone. Pinned at exactly one, in both
  directions, by `test_a_raw_create_flushes_exactly_once`.

`instar copy` writes a raw output and flushes none, on the same
reasoning as `convert -O raw`.

### A flush that fails

A run whose final flush fails exits non-zero with a complete,
structurally valid image already written -- and `convert` and `create`
then do opposite things with it.

| Subcommand | After a failed flush |
|---|---|
| `convert` and `dd` (both run `execute_convert`) | the image is kept |
| `create` | the image is removed, if this run created the file |

`copy` writes a raw output and issues no flush, so it has no flush to
fail.

Neither is an oversight: each follows the rule its own subcommand
states. `convert`'s cleanup removes an output it left *empty* and keeps
one holding bytes, because those bytes are the only record of how far
the run got (see "What a failed conversion leaves behind" in
[convert.md](/components/instar/convert/)). `create`'s removes a file it brought into
existence, whatever that file holds, and keeps one the user already had
(see "What a failed create leaves behind" in [create.md](/components/instar/create/)).
A finished-but-unflushed image is "holding bytes" to one rule and "a
file this run made" to the other.

What both guarantee is the exit status: a run that exits 0 has flushed
the image, so a caller that checks the status is never told an
unflushed output succeeded.

All three outcomes are measured.
`tests/test_output_durability.py`'s `TestAFailedFlushIsReported` fails
the flush with `strace -e inject=fsync:error=EIO` and asserts the
non-zero exit, the message naming the file, and each subcommand's
answer about the file -- including the `create` case where the file was
the user's before the run.

A target that *cannot* be flushed is a different question with its own
answer: a device node whose `fsync` is refused with `EINVAL` or
`ENOTSUP` -- `/dev/null` defines no `fsync` at all -- is not a failed
run, because a device that cannot be made durable is not a conversion
that went wrong. The tolerance is only for a device and only for those
two errnos; a block device *can* be flushed and is, so a `-n`
conversion into `/dev/sdX` with a structured `-O` keeps the durability
this rule was added for.

`-O raw` into that same device issues no flush at all, on the same
qemu-img parity as `-O raw` into a file: the table above has 0 for both
tools on the raw row, and the flush rule is a list of the output files
that carry metadata, which a raw target is not. So the canonical `-n`
conversion -- `convert -n -O raw src /dev/sdX` -- reaches the tolerance
only in the sense that it never reaches the flush.
