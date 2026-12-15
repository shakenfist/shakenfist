# qemu-img quirks: VDI

How instar's read path for VirtualBox VDI images compares with
qemu-img's. Part of [qemu-img quirks](/components/instar/quirks/).

## VDI convert-from (read path)

VDI (VirtualBox Disk Image) was graduated from detect + info only to a
full read format for convert, compare, and dd, via a new
`src/crates/vdi/` parser crate wired into the qcow2 crate's chain reader
(the same pattern VHD and VHDX use). The five entries below record the
deliberate qemu-parity choices this introduced and the divergences that
remain.

### Odd `disk_size` Rounds Up to 512 (qemu Parity, oslo Divergence)

**Classification: Safe Quirk**

#### Observed Behavior

qemu's `vdi_open` does not reject a `disk_size` that is not a multiple
of 512 (VBoxManage-created images can have one); it rounds the value
up to the next 512-byte boundary in memory and reports the rounded
size everywhere, including `qemu-img info`'s `virtual size` field.

#### Why This Matters

instar's reader and its `info` parser (`parse_vdi_header`) must agree
with qemu's rounded value, not the header's raw bytes, to stay
byte-identical against the qemu-img baselines. oslo.utils'
`VDIInspector` does not round — it reports the raw `disk_size` — so
this is also a genuine oslo divergence, not just an internal
consistency question.

#### instar Behavior

**Always** (no flag toggles this): instar rounds `disk_size` up to 512
at open, both for the reader's virtual-size view and for `info`'s
reported size, matching qemu exactly. Pinned by the `vdi-odd-size`
fixture (`disk_size` patched to 1048577, rounds to 1049088) with a
byte-parity convert test and a `KNOWN_VSIZE_DIVERGENCES` entry in
`tests/test_oslo_crossval.py` recording the oslo/qemu split.

### Past-EOF Block Reads Zero-Fill, Never Error

**Classification: Safe Quirk**

#### Observed Behavior

qemu's VDI driver never validates the on-disk file length against the
header's declared geometry. A block-map entry pointing past the end
of the file opens fine, `qemu-img map` reports it as ordinary data,
and `qemu-img convert` exits 0 with that block read as all-zero — a
straddling block (starts in-file, extends past EOF) zero-fills only
the missing tail.

#### Why This Matters

A reader that instead errored on a past-EOF block would refuse images
qemu-img converts successfully — a parity regression, not a safety
improvement, since the sandboxed read of a header-consistent VDI
carries no additional risk from an undersized backing file.

#### instar Behavior

**Always**: the chain reader's VDI arm zero-fills any portion of an
allocated read at or past the device capacity, including the straddle
case, mirroring qemu exactly. Pinned by the `vdi-bmap-past-eof`
fixture (one block-map entry ~256 MiB past EOF) with a byte-parity
convert test against `qemu-img convert`.

### `image_type` Leniency and `block_extra` Is Ignored

**Classification: Safe Quirk**

#### Observed Behavior

qemu does not validate the VDI header's `image_type` field at all:
values 0, 3, and 4 all open and behave identically to the documented
"dynamic" type (1); only type 2 ("static") gets different handling,
and even that difference is just that a static image's block map
happens to be the identity map written at creation time — the read
path is the same block-map walk either way. Similarly, `block_extra`
is parsed by qemu but never used in any offset computation.

#### Why This Matters

Rejecting an unrecognised `image_type` would refuse images qemu-img
opens without complaint. Since a static image's identity block map is
just ordinary block-map data, no special-casing is needed or correct.

#### instar Behavior

**Always**: `VdiHeader::parse` accepts any `image_type` value and the
reader never special-cases type 2 — the block-map walk is identical
for dynamic and static images. `block_extra` is parsed but never
included in offset arithmetic. Pinned by unit tests in
`src/crates/vdi/src/lib.rs` and the `vdi-static-data` fixture's
byte-parity convert test.

### `check` Still Refuses VDI; `qemu-img check` Does Not (Future Work)

**Classification: Safe Quirk** (documented gap, not a defect)

#### Observed Behavior

qemu-img's VDI driver supports `qemu-img check`, which validates the
block map (duplicate/overlapping entries, out-of-range values). instar
`check` links format crates directly rather than through the chain
reader that gained VDI support, and has no VDI arm.

#### instar Behavior

**Unchanged by the graduation**: `instar check vdi-simple` exits 63
with `This image format (vdi) does not support checks`, exactly as it
did before VDI's convert/compare/dd graduation, which deliberately
left `check` alone. instar-testdata already carries unconsumed VDI
check baselines from `generate-baselines.py` (qemu-img generates them
because its own driver supports the operation); wiring instar's
`check` up to consume them is tracked as
[#1003](https://github.com/shakenfist/instar/issues/1003).

### Malformed VDI: `compare` Refuses, `info` Stays Lenient

**Classification: Safe Quirk**

#### Observed Behavior

The five malformed VDI adversarial fixtures (bad version, unaligned
block-map offset, wrong block size, non-NULL parent UUID, too many
blocks) each violate one of qemu's twelve `vdi_open` validation rules;
qemu-img refuses all five at open. instar's new reader refuses them
identically — but *how* each op surfaces that refusal differs, because
`info` uses a separate, more lenient parser than the reader.

#### Why This Matters

`convert`, `dd` and `compare` surface the reader's init failure as an
operation error on stderr. `compare` once reported a source it could
not open as a content mismatch on stdout, with exit 1, the "images
differ" code; it now refuses with exit 2, qemu-img's code for an image
it cannot open (#807). Either way it does not report "Images are
identical", which shows it is not silently falling back to a raw read
of the malformed container.
`info`'s header parser (`parse_vdi_header`) is intentionally out of
scope for the reader graduation — it still reports whatever
detection-level fields (format name, a plausible virtual size) the
raw header bytes yield, and exits 0, even for images the reader itself
refuses. This mirrors the same info-stays-lenient stance
established for malformed DMGs (see [the DMG page](/components/instar/quirks/dmg/)).

#### instar Behavior

**Always**: `convert`/`dd` exit non-zero with a clean error;
`compare` exits 2 or 4 with an error and never reports a mismatch;
`info` exits 0 with best-effort header fields. Pinned by
`TestAdversarialVdiManifest` in `tests/test_adversarial.py`, which
asserts exit codes and output for all four ops across the five
malformed fixtures without
pinning instar's exact error string (only qemu-img's error strings are
version-stable enough to pin).
