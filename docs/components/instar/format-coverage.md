# Format Detection and Safety Check Coverage

This document tracks instar's format coverage along two axes:

1. **oslo.utils `format_inspector` parity** — instar's format detection and
   safety reporting compared against OpenStack's oslo.utils `format_inspector`
   module, ensuring instar detects all the same security-relevant metadata that
   OpenStack uses for image safety validation. The oslo.utils columns below
   were checked against oslo.utils 10.3.0,
   [`oslo_utils/imageutils/format_inspector.py`](https://github.com/openstack/oslo.utils/blob/10.3.0/oslo_utils/imageutils/format_inspector.py),
   whose `ALL_FORMATS` registers raw, qcow2, vhd, vhdx, vmdk, vdi, qed, iso,
   gpt and luks. instar detects every one of them.
2. **qemu-img roster coverage** — which of qemu-img's real on-disk image-format
   drivers instar supports, broken down per subcommand, and exactly where
   instar's behaviour diverges from qemu-img. See
   [qemu-img parity axis](#qemu-img-parity-axis) below for the consolidated
   op × format matrix, which exists so that a future gap lands in a table
   rather than being rediscovered by archaeology.

## Important Distinction: Detection vs Rejection

**oslo.utils format_inspector** performs **safety validation** - it rejects images
that fail safety checks (e.g., QCOW2 with backing files, VMDK with path traversal).

**instar** performs **safety detection** - it reports security-relevant metadata
to the caller but does not reject images for carrying it. Parsing runs in the
KVM sandbox, and the references themselves are followed only through the
backing path allowlist: the host opens a backing file, external data file or
VMDK extent only if it passes that check (see
[chain-discovery.md](/components/instar/chain-discovery/#path-validation)). See
[security.md](/components/instar/security/) for details on why
this approach is secure.

---

## Format Detection Comparison

| Format | oslo.utils | instar | Test Images |
|--------|------------|-------|-------------|
| QCOW2 (v2/v3) | Yes | Yes | cirros-qcow2, qcow2-v2, many edge-cases |
| QCOW1 ("qcow") | No | Yes‡ | qcow1-data, qcow1-compressed, qcow1-backing, qcow1-backing-base, and 8 more (see [test-images.md](/components/instar/testing/test-images/)) |
| VMDK (monolithic sparse) | Yes | Yes | plaso-vmdk, vmdk-multi-partition |
| VMDK (stream optimized) | Yes | Yes | vmdk-streamoptimized |
| VMDK (v3/COWD) | Yes | Yes | vmdk-v3 |
| VHD/VPC | Yes | Yes | hyperv-dynamic-vhd, virtualpc-vhd, vhd-d2v-zerofilled |
| VHDX | Yes | Yes | qemu-vhdx, vhdx-disk2vhd |
| RAW | Yes | Yes | raw-mbr-partitioned, raw-gpt-partitioned, etc. |
| MBR partition table | Yes | Yes | raw-mbr-partitioned |
| GPT partition table | Yes | Yes | raw-gpt-partitioned |
| VDI | Yes | Yes | vdi-simple, vdi-data-dynamic, vdi-static-data, vdi-odd-size, and 6 more (see [test-images.md](/components/instar/testing/test-images/)) |
| QED | Yes (banned) | Yes | qed-simple |
| ISO | Yes | Yes* | iso-simple |
| LUKS | Yes | Yes | luks-v1, luks-v2, luks-v1-raw-gpt, luks-v1-qcow2, luks-v1-aes-xts |
| Parallels | No | **Yes** | parallels-v1, parallels-v2, parallels-data-v1, parallels-data-v2, and 7 more (see [test-images.md](/components/instar/testing/test-images/)) |
| Bochs | No | **Yes** | bochs-growing |
| cloop | No | **Yes** | cloop-simple |
| DMG | No | **Yes**† | dmg-simple, dmg-mixed, dmg-multipart, dmg-rsrc-fork, and 12 more (see [test-images.md](/components/instar/testing/test-images/)) |

*\* ISO detection is controlled by `--unsafe-quirks` flag: by default instar reports "iso", but with `--unsafe-quirks` it reports "raw" to match qemu-img behavior. See [quirks.md](/components/instar/quirks/) for details.*

*† DMG is detected by content — scanning the file's final 1024 bytes for the koly trailer magic — not by the `.dmg` filename extension qemu-img probes for. A misnamed DMG (no `.dmg` suffix) still detects under instar but probes as raw under qemu-img. See [quirks.md](/components/instar/quirks/) for details.*

*‡ QCOW1 detection was broken until 2026-07-18, despite this document previously claiming "Yes": `detect_format_from_header` checked the QCOW2 magic first and never consulted the version field, so every real QCOW1 image (whose magic is byte-identical to QCOW2's, `QFI\xfb`) misdetected as QCOW2 — producing garbage `info` output (virtual size 0, a qcow2-shaped `compat: 0.10` block) and a misleading convert error. Detection is now version-aware: `QFI\xfb` + version 1 routes to QCOW1 ("qcow"), any other version keeps the QCOW2 route. See [quirks.md](/components/instar/quirks/) for the full record.*

### Formats Not Yet Detected by Instar

All formats detected by oslo.utils are now also detected by instar.

---

## qemu-img parity axis

This section tracks instar's coverage against qemu-img's **actual** on-disk
image-format roster — the 14 formats instar detects — for every subcommand
surface, and records where instar diverges from qemu-img. It is the
consolidated op × format matrix that the per-op tables further down
(Resize / Rebase / Commit / DD, and the Other Format Safety Checks table)
provide the detail behind.

The underlying evidence for every divergence recorded here lives in the
[quirks](/components/instar/quirks/) pages for format coverage:
[Parallels, Bochs, cloop and DMG detection](/components/instar/quirks/detection/#parallels-bochs-cloop-and-dmg-detection)
(detection, the #444 detect-only refusal, the DMG refusal in the in-place
ops),
[VDI](/components/instar/quirks/vdi/#vdi-convert-from-read-path) (VDI),
[Parallels](/components/instar/quirks/parallels/#parallels-convert-from-read-path)
(Parallels),
[QCOW1](/components/instar/quirks/qcow1/#qcow1-convert-from-read-path)
(QCOW1),
[DMG](/components/instar/quirks/dmg/#dmg-convert-from-read-path) (DMG),
and
[QED](/components/instar/quirks/detection/#qed-read-refusal-as-policy) (QED).
Cells with no recorded source were measured empirically on 2026-07-20 against
the built instar binary and qemu-img 10.0.11, using the existing
instar-testdata fixtures. The notes below carry a "Measured 2026-07-20" tag
where that is a cell's only provenance, so a reader can tell which cells rest
on a dated measurement rather than on a quirks record.

**Every cell must cite a record or be measured — never written from general
knowledge of qemu.** This is not a style preference. Twice while this matrix
and the work behind it were being written, a plausible-but-wrong claim about
what qemu-img can do was written down and caught only by running the tool:
most recently the claim that qemu-img cannot resize, rebase or commit QED,
when it does all three successfully, which would have understated the
divergence set by three ops. A claim about qemu's capabilities is cheap to
measure against the host binary or the per-version static builds in
instar-testdata, and expensive to unpick once a table asserts it. So when
extending the matrix, either point the cell at the [quirks](/components/instar/quirks/) page or
table row that already records the behaviour, or run both binaries against a
fixture and tag the cell with the date and the qemu-img version you ran.

**Legend**

| Symbol | Meaning |
|--------|---------|
| ✓ | instar supports the op with qemu-img parity |
| ✓‡ | instar supports the op where qemu-img **refuses** it (instar-only capability; recorded divergence) |
| R‡ | instar **refuses** the op where qemu-img supports it (recorded divergence) |
| R= | instar refuses and qemu-img also refuses / cannot perform it (parity refusal — neither tool supports it) |
| ~‡ | instar treats the container as **raw** (pass-through), not recognising the real format — diverges from qemu-img's format-aware handling (recorded divergence) |
| — | not applicable (format is not in the op's supported roster) |

Numbered cells carry a note in **Notes** below the tables.

### Read-side ops

These ops read an image without mutating it.

| Format | info | check | convert | compare | dd | bench | map | measure |
|--------|------|-------|---------|---------|----|-------|-----|---------|
| raw | ✓ | R= | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| qcow2 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| vmdk | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| vhd / vpc | ✓ | ✓‡ 9, 18 | ✓ | ✓ | ✓ | ✓ | ✓ 18 | ✓ 18 |
| vhdx | ✓ | ✓ 18 | ✓ | ✓ | ✓ | ✓ | ✓‡ 10, 18 | ✓ 18 |
| luks | ✓ | R= 16 | ✓ 16 | ✓ 16 | ✓ 16 | R= 16 | R= 16 | R= 16 |
| vdi | ✓ | R‡ 1 | ✓ | ✓ | ✓ | ✓ | R‡ 2 | R‡ 2 |
| parallels | ✓ | R‡ 3 | ✓ | ✓ | ✓ | ✓ | R‡ 2 | R‡ 2 |
| qcow (v1) | ✓ | R= 4 | ✓ | ✓ | ✓ | ✓ | R‡ 2 | R‡ 2 |
| dmg | ✓ | R= 5 | ✓ | ✓ | ✓ | ✓ | R‡ 6 | R‡ 6 |
| qed | ✓ | R‡ 7 | R‡ 7 | R‡ 7 | R‡ 7 | R‡ 7 | R‡ 7 | R‡ 7 |
| bochs | ✓ | R= 12 | R‡ 11 | R‡ 11 | R‡ 11 | R‡ 11 | R= 12 | R‡ 12 |
| cloop | ✓ | R= 12 | R‡ 11 | R‡ 11 | R‡ 11 | R‡ 11 | R= 12 | R‡ 12 |
| iso | ✓ | R= 13 | ✓ 13 | ✓ 13 | ✓ 13 | R‡ 13 | ✓ 13 | ✓ 13 |

### In-place ops

These ops mutate an existing image.

| Format | resize | rebase | commit | amend | snapshot | bitmap |
|--------|--------|--------|--------|-------|----------|--------|
| raw | ✓ | R= | R= | R= | R= | R= |
| qcow2 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| vmdk | ✓‡ 8 | ✓‡ 8 | ✓ 14 | R= | R= | R= |
| vhd / vpc | ✓‡ 8 | R= | R= | R= | R= | R= |
| vhdx | ✓‡ 8 | R= | R= | R= | R= | R= |
| luks | R= 16 | R= | R= | R= | R= | R= |
| vdi | R= | R= | R= | R= | R= | R= |
| parallels | R= | R= | R= | R= | R= | R= |
| qcow (v1) | R= | R= | R= | R= | R= | R= |
| dmg | R= 6 | R= | R= | R= | R= | R= |
| qed | R‡ 7 | R‡ 7 | R‡ 7 | R= 7 | R= 7 | R= 7 |
| bochs | R= | R= | R= | R= | R= | R= |
| cloop | R= | R= | R= | R= | R= | R= |
| iso | ✓ 13 | R= | R= | R= | R= | R= |

### Output side

The convert-output / `create` / `dd`-output roster is unchanged by the
format-coverage programme: instar writes **raw, qcow2, vmdk, vpc (VHD), and
vhdx** only. qemu-img can additionally *create* vdi / parallels / qcow (v1) /
qed images; instar refuses those by scope, not by inability (note 15).
For vmdk, `create` and convert output write monolithicSparse,
streamOptimized and monolithicFlat; `create` also writes both split
subformats, twoGbMaxExtentFlat and twoGbMaxExtentSparse, and so does convert
output (neither with `-c`; `measure` predicts both as an output target).
Only the split descriptors carry qemu's `ddb.*` lines; see
[VMDK descriptors omit qemu's DDB lines](/components/instar/create/#vmdk-descriptors-omit-qemus-ddb-lines).
For vhdx, `create` and convert output write both dynamic and fixed
(`--subformat fixed`). On vmdk, vpc and vhdx,
`-o preallocation` accepts `off`, `falloc` and `full` and all three
write the same image, so the modes are a no-op; `metadata` is refused.
This matches qemu-img.

| Format | create / convert-output / dd-output |
|--------|--------------------------------------|
| raw | ✓ |
| qcow2 | ✓ |
| vmdk | ✓ |
| vhd / vpc | ✓ |
| vhdx | ✓ |
| luks | — 15 |
| vdi | R‡ 15 |
| parallels | R‡ 15 |
| qcow (v1) | R‡ 15 |
| qed | R‡ 15 |
| dmg | R= 15 |
| bochs | R= 15 |
| cloop | R= 15 |
| iso | — 15 |

### Notes

1. **VDI `check`** — instar refuses (exit 63, "does not support checks");
 qemu-img validates the VDI block map (rc 0). Recorded in
 [quirks/vdi.md](/components/instar/quirks/vdi/#check-still-refuses-vdi-qemu-img-check-does-not-future-work).
2. **VDI / Parallels / QCOW1 `map` and `measure`** — instar refuses ("source
 format unrecognised" / "source image is unsupported format"); qemu-img
 supports both against these sources (rc 0). Deliberate scope divergence,
 tracked as future work; QCOW1's is recorded in [quirks/qcow1.md](/components/instar/quirks/qcow1/). Measured 2026-07-20 vs
 qemu-img 10.0.11.
3. **Parallels `check`** — instar refuses (exit 63); qemu-img has a Parallels
 check but **asserts and crashes** (`parallels_check_duplicate`) on
 adversarial BAT input on 10.x, where 6.0.0 reported cleanly — a real qemu
 regression. Recorded in [quirks/parallels.md](/components/instar/quirks/parallels/).
4. **QCOW1 `check`** — genuine parity: **both** refuse (qemu's qcow driver has
 no check implementation; instar exits 63 with a "(qcow)"-named message,
 qemu with a shorter one). Recorded in [quirks/qcow1.md](/components/instar/quirks/qcow1/).
5. **DMG `check`** — genuine parity: both refuse (exit 63). instar's message
 names the format, qemu's does not. Recorded in
 [quirks/dmg.md](/components/instar/quirks/dmg/).
6. **DMG `map` / `measure` / `resize`** — instar refuses all three, by asking
 the host before the guest launches (`peek_is_dmg` of the path for `map` and `measure`,
 `holds_dmg_trailer` of the open descriptor for `resize`). `map` and `measure` name
 `qemu-img` as the way forward, because neither instar's allocation walk nor
 its source scanner has a DMG arm (tracked as #1002) while qemu-img reads
 the image and answers about it: that pair is a divergent refusal. `resize`
 is parity — `qemu-img resize` on a `.dmg` refuses with "Image is
 read-only", since its extension probe finds dmg and dmg has no write
 support. Measured on qemu-img 10.0.13, 2026-12-26.

 Before #1001 all three returned success against the container's own bytes:
 `measure` answered 11,776 bytes where qemu-img answers the 4 MiB virtual
 size, `map` described the container as one allocated raw extent, and
 `resize` rewrote the container, which moves the koly out of the file's
 final 512 bytes and left an 11,747-byte image at 16,777,216 bytes that
 `instar info` then reported as `unknown`.

 instar is now stricter than qemu-img on a **misnamed** DMG, which the
 "Always" note above already describes for detection: instar refuses it on
 content, where qemu-img's extension probe guesses raw and grows the file
 (with a warning). Recorded in
 [quirks/detection.md](/components/instar/quirks/detection/#dmg-in-the-in-place-ops-refused-on-content-1001).
 The refusal is made on a local path only: an `http(s)://` input to
 `check`, `map` or `measure` has no path to probe and is still read as raw
 (tracked with #1002).
7. **QED (all cells)** — instar refuses every op except `info` **by policy**
 (nil demand + oslo.utils' explicit QED ban), not by inability. qemu-img
 performs convert / compare / dd / bench / check / map / measure / resize /
 rebase / commit on QED (all rc 0), so those are recorded divergences;
 `amend` / `snapshot` / `bitmap` are R= because qemu-img refuses them on QED
 too. Full per-op record in
 [quirks/detection.md](/components/instar/quirks/detection/#qed-read-refusal-is-deliberate-policy-not-a-parity-gap).
8. **VMDK / VHD / VHDX `resize` and VMDK `rebase` — instar-only** — qemu-img
 refuses these on every shipped version ("Image format driver does not
 support resize / rebase"); instar performs them (monolithicSparse for
 vmdk, dynamic for vhdx). See the Resize and Rebase Format Support tables
 below. Measured 2026-07-20.
9. **VHD `check` — instar-only** — instar runs full VHD footer/BAT validation
 (rc 0); qemu-img refuses `check` on vpc ("This image format does not
 support checks", exit 63). Measured 2026-07-20.
10. **VHDX `map` — instar-only** — instar emits the VHDX allocation map (rc 0);
    qemu-img `map` refuses dynamic VHDX ("File contains external, encrypted or
    compressed clusters", rc 1). Measured 2026-07-20.
11. **Bochs / cloop convert / compare / dd / bench** — instar refuses via the
    #444 detect-only gate ("detected but not supported for reading (detection
    and info only)"); qemu-img reads both (rc 0). Bochs and cloop are
    detect + info only in instar (see [quirks/detection.md](/components/instar/quirks/detection/)). Measured 2026-07-20.
12. **Bochs / cloop `map` and `measure`** — instar refuses both. qemu-img
    **measures** both (rc 0) — an R‡ divergence — but its `map` also refuses
    both ("File contains external, encrypted or compressed clusters"), so `map`
    is an R= parity refusal. `check` is likewise R= (both exit 63). Measured
    2026-07-20.
13. **ISO** — instar reads ISO as **raw** for convert / compare / dd / map /
    measure / resize, matching qemu-img (which has no ISO driver and also reads
    it as raw) — the deliberate #444 ISO exemption (see [quirks/detection.md](/components/instar/quirks/detection/)).
    `check` is R= (both exit 63, instar naming "raw"). The one divergence is
    `bench`, which instar refuses ("bench: unsupported input format") where
    qemu-img benches the raw container (rc 0). Measured 2026-07-20.
14. **VMDK `commit`** — both the explicit and the implicit `-b` forms work on
    an overlay with nothing to merge; an overlay with an allocated grain is
    refused by the guest
    ([#1198](https://github.com/shakenfist/instar/issues/1198)). See the Commit
    Format Support table below.
15. **Output side** — instar's write roster (raw / qcow2 / vmdk / vpc / vhdx)
    is deliberately unchanged: write, create and output support for the
    newly readable formats is out of scope. qemu-img
    additionally *creates* vdi / parallels / qcow / qed (rc 0), which instar
    refuses by scope (R‡). qemu-img itself refuses `create` for bochs / cloop /
    dmg ("Format driver ... does not support image creation"), so those are
    R= parity refusals. luks and iso are not standalone instar output formats
    (instar's only LUKS-output path is LUKS-encrypted qcow2 via
    `--luks-encrypt-passphrase`; qemu-img has no iso driver). Measured
    2026-07-20.
16. **LUKS non-decrypting ops** — instar's LUKS support is `info` plus
    decrypting convert / compare / dd via `--luks-passphrase` (see the Input
    Format Support table). `check` / `bench` / `map` / `measure` and every
    in-place op refuse; qemu-img cannot open a LUKS container for these without
    key material (`--object secret`) either, so on a bare LUKS fixture both
    tools refuse (R=). Measured 2026-07-20.
17. **vpc / vhdx differencing create — instar-only** — instar creates
    differencing VHD and VHDX children (`create -f vpc -b parent.vhd -F vpc`,
    `create -f vhdx -b parent.vhdx -F vhdx`); qemu-img refuses to create
    either ("Backing file not supported for file format 'vpc'" / `'vhdx'`),
    so there is no qemu-img oracle for this output. See the "VHD/VHDX
    differencing (parent composition)" section below and the "VHD/VHDX
    differencing" section of [quirks/differencing.md](/components/instar/quirks/differencing/). Measured 2026-09-20.
18. **VHD / VHDX differencing — `check`, `map`, `measure`** — these three
    refuse when the source is a differencing VHD or VHDX, a sub-state of
    these rows rather than a separate format; `convert`, `compare`, `dd`
    and `bench` compose such a source against its parent instead (as does
    `rebase`, when the differencing image is a member of the backing
    chain it was given). See the "VHD/VHDX differencing (parent
    composition)" section below for the full record.

### vvfat

vvfat is a directory-backed qemu **pseudo-format**: it synthesises a FAT
filesystem over a host directory on the fly and has **no on-disk single-file
container**. There is therefore nothing for instar to detect or refuse at the
file level — vvfat cannot arrive as an image file, so it appears in no row of
the matrix above.

qemu-img cannot create one either. Re-verified 2026-07-20 against
qemu-img 10.0.11:

```
$ qemu-img create -f vvfat /path/to/dir
qemu-img: /path/to/dir: Format driver 'vvfat' does not support image creation
```

Bochs, cloop, vvfat and QED are meant to produce clean, tested,
documented refusals rather than misdetection as raw. This meets that
for vvfat by documented rationale rather than code:
there is no on-disk artefact to misdetect, so no detection or refusal path is
owed.

### VHD/VHDX differencing (parent composition)

A differencing VHD (`disk_type == 4`) or differencing VHDX (`HasParent`
set) is a sub-state of the vhd/vpc and vhdx rows above, not a separate
format, so it gets no row of its own in the tables. `convert`, `dd`,
`compare`, `bench` and `rebase` compose such a source against its
parent, reading whichever image in the chain owns each sector; `check`
and `measure` refuse a differencing source by name instead of reading
it. `map` refuses too, with its own older message and error code.
`info` is the one exception in the table: it reports the parent as a
backing file and does not refuse, because it composes no sector data
and has no wrong answer to give.

This is a **recorded divergence, and instar is the stricter side**:
qemu-img 10.0.11 has no such refusal. On a differencing VHD, `qemu-img
convert -O raw` exits 0 and silently composes the output as though the
parent's sectors were zero — the same wrong answer instar itself used to
give (issue #547) — and qemu-img has not changed. instar does not follow
that behaviour; it refuses by name instead. On a differencing VHDX,
qemu-img's own `info` cannot open the file at all ("Operation not
supported"), which is the shape of undiagnosed failure issue #548 was
filed over on the instar side before this refusal existed. See
[quirks/differencing.md](/components/instar/quirks/differencing/#vhdvhdx-differencing-instar-refuses-where-qemu-img-silently-misreads)
for the full command transcripts, the exact refusal wording, and the
per-op record before and after the fix (commit `10ab838`).

The write side is the opposite divergence: `create -f vpc -b
parent.vhd -F vpc` and `create -f vhdx -b parent.vhdx -F vhdx` now
produce differencing children, which qemu-img refuses outright at
create time and can therefore never validate against — see note 17
above.

---

## Conversion Output Format Support

The `instar convert` operation supports writing output in the following formats:

| Output Format | Status | Key Features |
|---------------|--------|--------------|
| **raw** (default) | Supported | Flat byte-for-byte output, sparse by default (`--no-skip-zeros` for dense) |
| **qcow2** | Supported | QCOW2 v3, 16-bit refcounts, configurable cluster size (512B-64KB), optional zlib compression (`-c`) |
| **vmdk** | Supported | monolithicSparse (default), streamOptimized with `-c`, monolithicFlat with `--subformat monolithicFlat` (also from `instar create`, written on the host; the extent is named as qemu-img names it), twoGbMaxExtentFlat from `instar create` and `convert` (written on the host, at most 64 extents which is 128 GiB, a limit that is instar's own), twoGbMaxExtentSparse from `instar create` and `convert` (the same 64-extent ceiling; the host cuts the extents and writes the descriptor, the guest writes each extent's header and both grain directories, plus the grain tables for `convert`, and the extents are byte-identical to qemu-img 10.0.13's), configurable grain size (4KB-64KB via `--grain-size`) for sparse/streamOptimized |
| **vpc** (VHD) | Supported | Dynamic VHD, configurable block size (512KB+ via `--block-size`, default 2MB), BAT-based allocation |
| **vhdx** | Supported | Dynamic or fixed VHDX (`--subformat`, default dynamic), configurable block size (any power of two from 1MB to 256MB via `--block-size`, default qemu-img's for the size: 8MB up to 1GB, 16MB up to 100GB, 32MB up to 32TB, then 64MB), CRC-32C checksums |

### Input Format Support for Conversion

| Input Format | Status | Notes |
|--------------|--------|-------|
| raw | Supported | With MBR/GPT partition validation (unless `--unsafe-quirks`) |
| qcow2 (v2/v3) | Supported | Including compressed clusters (zlib and ZSTD), extended L2 entries, backing chain flattening |
| vmdk (monolithicSparse) | Supported | Grain directory/table two-level lookup, sector-cached reads. An overlay's `parentFileNameHint` is followed as a backing chain, so an unallocated grain resolves through the parent rather than reading as zeros, as `qemu-img` reads one; pinned against `qemu-img convert`, `dd` and `compare` by `tests/test_vmdk_parent_read.py`. |
| vmdk (streamOptimized) | Supported | DEFLATE decompression, footer-based GD offset resolution |
| vmdk (monolithicFlat) | Supported | Two-file descriptor + raw flat extent; descriptor is parsed host-side for extent discovery and allowlist validation, and the descriptor and its flat extent are attached as one virtio-block device whose extent table tells the guest where the extent begins. Descriptors with `parentFileNameHint` are followed as a backing chain. |
| vmdk (twoGbMaxExtentFlat) | Supported | Multi-extent flat descriptors with multiple flat extent files. The descriptor and all its extents are attached as one virtio-block device, with the extent boundaries carried in the chain config's extent table; reads are dispatched to the extent covering the offset. A descriptor may name at most 64 extents (`MAX_CHAIN_EXTENTS`); that bound is instar's own, qemu-img has none, and a larger descriptor is refused with a message naming it. A descriptor file may be at most 64 KiB (`MAX_DESCRIPTOR_BYTES`); that bound is instar's own too, and qemu-img converts one up to 1 MiB. `check` validates the descriptor and finds no grain metadata to walk, so it reports a sound descriptor clean at exit 0 as `qemu-img check` does, and refuses an absent extent file at exit 1. `measure` predicts this subformat as an output target (`-O vmdk -o subformat=twoGbMaxExtentFlat`) but refuses a descriptor as a source (#1110), and `map` refuses it as a source too. See [chain-config.md](/components/instar/chain-config/). |
| vmdk (twoGbMaxExtentSparse) | Supported for `info`, `check`, `compare` and `convert`, and for `measure` as an output target; `map` and `measure` refuse it as a source | Multi-extent descriptors whose extents are themselves sparse VMDKs, attached the same way as `twoGbMaxExtentFlat` (one device, extents named by the chain config's extent table, at most 64 per descriptor). `info`, `check`, `compare` and `convert` read the five registered fixtures (`vmdk-split-sparse-2049m`, `-5g`, `-5g-boundary`, `-33g` and the real-world 26-extent `osboxes-vmdk-split-sparse`); `info` agrees with qemu-img 10.2.0, including the virtual size (the sum of the extents' header capacities, which a well-formed descriptor also declares), the image's cluster size and each extent child's length. `convert -O raw` writes the size the descriptor declares -- exactly 2049 MiB for the 2049 MiB image, whose last extent holds 2048 sectors -- and `qemu-img compare` from the pinned build reads the descriptor itself and finds the output identical, for the four custom fixtures and the 26-extent one; `instar compare` of a descriptor against qemu's own conversion agrees too. The 131072 bytes of `0xAB` that `-5g-boundary` straddles its first extent's edge with read back whole, with zeros either side, so a read crosses an extent rather than stopping at the edge or repeating it (`tests/test_convert_split_sparse.py`). Compressed sparse extents and extents whose header capacity differs from the span the descriptor declares are refused, as are the other five shapes listed under [VMDK extents instar refuses and qemu-img reads](/components/instar/convert/#vmdk-extents-instar-refuses-and-qemu-img-reads). `map` and `measure` refuse every VMDK descriptor, flat or sparse, as a source, naming the descriptor rather than a subformat, even though `measure` predicts this subformat as an output target (#1110). `check` validates every sparse extent, not only the first: an extent whose magic is broken, whose header cannot be read, that is shorter than the metadata its own header declares (compared as whole sectors) or that is absent is refused before the guest runs, at exit 1, as `qemu-img` refuses it on open; damage the grain walk finds in any extent exits 2, where `qemu-img check` never exits 2 on a VMDK and answers 1 for the one grain-level fault it detects. The allocation and fragmentation figures in the JSON report (the human report prints neither for a VMDK, see [check.md](/components/instar/check/#the-report)) describe the first extent only, and an error report does not say which extent holds the errors. `info` still describes a descriptor whose sparse extent is damaged where `qemu-img info` refuses it ([#1115](https://github.com/shakenfist/instar/issues/1115)). See [check.md](/components/instar/check/#vmdk-validation) and [vmdk/vmdk-extents.md](/components/instar/vmdk/vmdk-extents/#instar-support). |
| vhd (fixed) | Supported | Raw sector reads with footer validation |
| vhd (dynamic) | Supported | BAT-based block lookup, sector-cached reads |
| vhdx (dynamic) | Supported | 64-bit BAT with interleaved SB entries, GUID-based metadata, CRC-32C validation |
| vdi (dynamic and static) | Supported | Header validated against qemu's 12 open-time rules; allocation-order block-map lookup, sector-cached reads; qemu parity for discarded blocks, past-EOF reads (zero-fill), and odd `disk_size` (rounded up to 512) |
| parallels (v1 and v2/ext) | Supported | Open validated against qemu's RO rules (tracks/bat_entries limits, both magics); per-magic BAT decoding (sector-valued under v1, cluster-valued under v2), sector-cached reads; past-EOF and out-of-BAT reads zero-fill, `inuse`-dirty images read normally, `ext_off != 0` refused |
| qcow (v1) | Supported | Header validated against qemu's exact RO rules (cluster_bits/l2_bits ranges, size bounds incl. the "Image too large" boundary, crypt_method, backing-name length); per-cluster walk (clusters down to 512 B), backing-chain fall-through to the next chain device on unallocated clusters (the first non-QCOW2 backing format), raw-DEFLATE compressed clusters (no zlib wrapper, unlike QCOW2's zlib-first two-try); past-EOF/truncated data clusters zero-fill; odd header sizes truncate down (opposite of VDI's round-up); encrypted (AES, crypt_method=1) images: `info` works and reports `encrypted: yes`, data ops refuse cleanly |
| dmg (UDIF) | Supported | koly-trailer detection (content-based, not the `.dmg` extension qemu-img probes for); XML-plist AND old resource-fork chunk-table paths, lenient (glib-parity) base64; zero/raw/ignore/zlib chunk codecs, typed refusals naming the codec for ADC/bzip2/lzfse/zstd/unknown; **reads ERROR on gaps and truncation — never zero-fill**, the inverse of every other format's posture; bounded-memory caps on plist size/chunk count/per-chunk staging (documented divergence from qemu's larger legal range); supported at any backing-chain position; `check`/`map`/`measure`/`resize` refuse a DMG on the host, naming the format, rather than passing the container through as raw (#1001) |
| luks (v1/v2, native) | Supported | Decrypts with `--luks-passphrase`; v1 PBKDF2, v2 Argon2id (`--max-guest-memory`); detects inner format (raw, QCOW2) |
| luks wrapping qcow2 | Supported | Transparent inner QCOW2 detection and decryption via CallTable function pointer wrapping |

### Limitations

- Compressed clusters up to 2MB (MAX_CLUSTER_SIZE) are fully supported. Both
  the decompression staging buffer and compressed input buffer handle up to
  MAX_CLUSTER_SIZE + MAX_SECTOR_SIZE (2MB + 64KB).
- QCOW2 legacy AES-128-CBC encryption (crypt_method=1) is supported via
  `--qcow2-password`. LUKS-in-QCOW2 encryption (crypt_method=2) is supported
  via `--luks-passphrase`. LUKS-encrypted QCOW2 output is supported via
  `--luks-encrypt-passphrase` (AES-256-XTS with PBKDF2-SHA256 key derivation,
  LUKS v1 headers). Encrypted output cannot be combined with
  compression. Native LUKS containers (v1 with PBKDF2, v2 with
  Argon2id) are supported via `--luks-passphrase` (v2 also requires
  `--max-guest-memory`). LUKS containers wrapping QCOW2 images are
  transparently detected and the inner QCOW2 is processed as the
  conversion source.
- QCOW2 snapshots: snapshot table parsing and extraction via
  `convert --snapshot <ID|name>` are supported (up to 16 snapshots).
- `instar compare` supports LUKS-in-QCOW2 decryption
  (crypt_method=2) via `--luks-passphrase`, matching the
  convert operation. This allows comparing encrypted QCOW2
  images directly against their decrypted equivalents.
- Extended L2 images with subclusters are fully supported
  for both input and output. The 16-byte L2 entry bitmap is
  parsed to determine per-subcluster state: Normal subclusters
  read host data, Zero subclusters are zeroed, and Unallocated
  subclusters preserve backing data or read as zeros if no
  backing image is present. QCOW2 output with `--extended-l2`
  writes 16-byte L2 entries with `incompatible_features` bit 4
  set. Written data clusters are marked fully allocated
  (alloc_bits=0xFFFFFFFF). Works with both uncompressed and
  compressed output.

---

## Resize Format Support

The `instar resize` operation mutates an existing image's virtual
size in place. Per-format support:

| Format | Grow | Shrink | Preallocation modes for grow | qemu-img parity |
|--------|------|--------|------------------------------|------------------|
| raw    | Yes  | Yes    | off, falloc, full            | Byte-equivalent across qemu-img 6.0.0–10.2.0 |
| qcow2  | Yes  | Yes (`--shrink`) | off, falloc, full (metadata planner gap) | Byte-equivalent (modulo `KNOWN_RESIZE_DIVERGENCES`) |
| vmdk (monolithicSparse) | Yes | reject | off, falloc, full | **instar-only** — qemu rejects |
| vmdk (other subformats) | reject | reject | n/a | n/a |
| vpc (VHD dynamic) | Yes | reject | off, falloc, full | **instar-only** — qemu rejects |
| vpc (VHD fixed)   | Yes | reject | off, falloc, full | **instar-only** — qemu rejects |
| vhdx (dynamic)    | Yes | reject | off, falloc, full | **instar-only** — qemu rejects |
| vhdx (fixed, differencing) | reject | reject | n/a | n/a — qemu rejects every VHDX |

For the formats marked **instar-only**, `qemu-img resize` rejects
on every shipped version (`6.0.0` through `10.2.0`) with `Image
format driver does not support resize`. Coverage for those formats
is via the internal consistency suite
(`tests/test_resize.py:TestResizeConsistency`) rather than a
cross-tool diff. See [docs/resize.md](/components/instar/resize/) and the
[Known divergences from `qemu-img resize`](/components/instar/resize/#known-divergences-from-qemu-img-resize).

For sparse-format grow with `--preallocation=falloc|full`, instar
preallocates only the newly-appended file region, not the entire
data region of the new virtual size. Documented in
[resize.md](/components/instar/resize/#preallocation-covers-only-the-appended-file-region) as a deliberate divergence from
qemu-img.

---

## Rebase Format Support

The `instar rebase` operation changes the backing-file
pointer recorded in an overlay (and, in safe mode, copies
divergent clusters from the old chain). Per-format support:

| Format | Unsafe (`-u`) | Safe (default) | qemu-img parity |
|--------|---------------|----------------|------------------|
| qcow2 v2 / v3 | Yes | Yes | Byte-equivalent across qemu-img 6.0.0–10.2.0 (modulo `KNOWN_REBASE_DIVERGENCES`) |
| vmdk monolithicSparse | Yes | Reject (planner gap) | **instar-only**: `qemu-img rebase` rejects vmdk on every shipped version |
| Other formats | Reject | Reject | n/a (both refuse; exception: qemu-img rebases QED — instar refuses by policy, see the qemu-img parity axis Note 7) |

For qcow2, the post-rebase `qemu-img info --output=json`
matches `qemu-img rebase` byte-for-byte across every
shipped version. Coverage is via
`tests/test_rebase.py:TestRebaseBaselineMatrix` (cross-
version) and `TestRebaseRoundTrip` (live cross-tool diff).

For vmdk — which `qemu-img rebase` rejects entirely with
`Could not change the backing file to '<path>': Operation not
supported` (wording as measured on 10.0.13) — coverage is via instar's smoke tests (`TestRebaseSuccessPaths`)
asserting the post-rebase descriptor records the new
`parentFileNameHint`. See [docs/rebase.md](/components/instar/rebase/) and
[Known divergences from `qemu-img rebase`](/components/instar/rebase/#known-divergences-from-qemu-img-rebase).

---

## Commit Format Support

The `instar commit` operation merges every allocated cluster
from an overlay into its backing image, then zeroes the
overlay's metadata. Per-format support:

| Format | Implicit `-b` | Explicit `-b` | qemu-img parity |
|--------|---------------|---------------|------------------|
| qcow2 v2 / v3 | Yes | Yes | Byte-equivalent across qemu-img 6.0.0–10.2.0 (modulo `KNOWN_COMMIT_DIVERGENCES`) |
| vmdk monolithicSparse | Yes | Yes | Cross-version baselines recorded; the implicit form resolves the parent from `parentFileNameHint`, as qemu-img does |
| Other formats | Reject | Reject | n/a (both refuse; exception: qemu-img commits QED — instar refuses by policy, see the qemu-img parity axis Note 7) |

For qcow2, post-commit `qemu-img info --output=json` for
both the overlay and the backing matches `qemu-img commit`
byte-for-byte across every shipped version. Coverage is via
`tests/test_commit.py:TestCommitBaselineMatrix` (cross-
version, both buckets) and `TestCommitRoundTrip` (live
cross-tool diff).

For vmdk monolithicSparse the implicit-`-b` form resolves
the parent from the descriptor, as qemu-img does: the info
operation reports `parentFileNameHint` through the
`backing_file` field, so the host pre-check has a recorded
parent to compare against.

What a vmdk commit still cannot do is merge a grain. An
overlay with an allocated grain is refused inside the guest
with `ERROR_HEADER_MISMATCH`, where qemu-img commits it
([#1198](https://github.com/shakenfist/instar/issues/1198)); an
overlay with nothing to merge commits in either `-b` form. The
matrix and round-trip suites skip their seeded vmdk cases on
that issue and run the empty ones. See [docs/commit.md](/components/instar/commit/) and [Known divergences from `qemu-img commit`](/components/instar/commit/#known-divergences-from-qemu-img-commit).

---

## DD Format Support

The `instar dd` operation performs a windowed block copy, writing
dense output. Per-format output support:

| Output Format | Status | Size rounding | qemu-img parity |
|---------------|--------|---------------|-----------------|
| raw           | Supported | `round_up(window, 512)` | Byte- and size-identical |
| qcow2         | Supported | `round_up(window, 512)` | Byte- and size-identical |
| vmdk          | Supported | `round_up(window, 512)` | Byte- and size-identical |
| vpc (VHD)     | Supported | CHS geometry rounding (may be larger; e.g. 3000-byte window ⇒ 34816) | Byte- and size-identical |
| vhdx          | Supported | `round_up(window, 512)` | Data/virtual-size identical; block size identical (qemu-img's default for the size) |

All input formats supported by `instar convert` are also accepted
as `dd` input. `-O` defaults to **raw** (not the input format).
Window semantics: `bs` (default 512), `count` (clamps down;
`count=0` ⇒ empty), `skip` (subtracts from front; skip-past-EOF
⇒ empty, exit 0). Output is always dense.

Known divergence from `qemu-img dd`: `count=0 -O vmdk` (qemu-img
itself exits 1). See [docs/dd.md](/components/instar/dd/) for the full reference.

---

## Safety Check Comparison

### QCOW2 Safety Checks

| Check | Description | oslo.utils | instar | Test Images |
|-------|-------------|------------|-------|-------------|
| backing_file | Detects external backing file reference | Rejects | Reports (FLAG_HAS_BACKING_FILE) | qcow2-overlay-chain, sf-vda, qcow2-backing-* |
| data_file | Detects external data file feature | Rejects | Reports (FLAG_HAS_EXTERNAL_DATA) | qcow2-external-data-file |
| unknown_features | Unknown incompatible feature bits | Rejects | Rejects in check/compare/convert; info reports | qcow2-unknown-features |
| dirty | Image not cleanly closed | N/A | Reports (FLAG_DIRTY) | qcow2-dirty |
| corrupt | Image marked corrupt | N/A | Reports (FLAG_CORRUPT) | qcow2-corrupt |
| encrypted | Encryption enabled | N/A | Reports (FLAG_ENCRYPTED), decrypts with passphrase | qcow2-luks, qcow2-encrypted-aes |

#### QCOW2 Incompatible Feature Bits

| Bit | Name | oslo.utils | instar |
|-----|------|------------|-------|
| 0 | Dirty bit | N/A | QCOW2_INCOMPAT_DIRTY |
| 1 | Corrupt bit | N/A | QCOW2_INCOMPAT_CORRUPT |
| 2 | External data file | Rejects | Supported (data file path in JSON, chain read) |
| 3 | Compression type | N/A | QCOW2_INCOMPAT_COMPRESSION |
| 4 | Extended L2 | N/A | QCOW2_INCOMPAT_EXTENDED_L2 |
| 5+ | Unknown | Rejects | Rejected by check/compare/convert |

### VMDK Safety Checks

| Check | Description | oslo.utils | instar | Test Images |
|-------|-------------|------------|-------|-------------|
| descriptor path traversal | Extent paths with `/` | Rejects | Rejects: an extent outside the allowed paths is refused before the guest starts. A descriptor whose extents are all allowed and flat checks clean; only one led by a flat extent that names a sparse one later is `FLAG_NOT_SUPPORTED` (see [check.md](/components/instar/check/#vmdk-validation)) | vmdk-path-traversal |
| descriptor missing extents | No extent declarations | Rejects | Validated via GD/GT walk | vmdk-no-extents |
| header/footer consistency | Signature mismatch | Rejects | Footer magic validated (streamOptimized) | vmdk-streamoptimized |
| createType validation | Unsupported types | Partial | Reports createType | vmdk-streamoptimized |
| grain directory bounds | GD offset within file | N/A | Validated | plaso-vmdk, vmdk-multi-partition |
| grain table bounds | GT offsets within file | N/A | Validated per GD entry | plaso-vmdk, vmdk-multi-partition |
| grain data bounds | Grain offsets within file | N/A | Validated per GTE | plaso-vmdk, vmdk-multi-partition |
| grain overlap | Two grains at same offset | N/A | 1-bit-per-grain bitmap | plaso-vmdk, vmdk-multi-partition |
| compressed grain markers | Validate LBA, size, bounds | N/A | Marker structure validated per compressed GTE | vmdk-streamoptimized |
| redundant GD (RGD) | Cross-check against primary GD | N/A | Entry-by-entry comparison when FLAG_USE_RGD set | qemu-img-created VMDKs |
| multi-extent detection | Multiple extents in descriptor | N/A | Supported for twoGbMaxExtentFlat and twoGbMaxExtentSparse | vmdk-multi-extent, osboxes-vmdk-split-sparse |
| fragmentation | Non-sequential grain layout | N/A | Reports fragmentation count | plaso-vmdk, vmdk-multi-partition |

### RAW/Partition Table Safety Checks

| Check | Description | oslo.utils | instar | Test Images |
|-------|-------------|------------|-------|-------------|
| MBR signature | 0xAA55 at offset 510 | Yes | Yes | raw-mbr-partitioned |
| MBR boot flag validity | Must be 0x00 or 0x80 | Rejects | Yes | raw-mbr-partitioned |
| GPT protective MBR | Partition type 0xEE detection | Yes | Yes | raw-gpt-partitioned |
| Partition table required | Reject files without valid table | N/A | Yes (default) | multiple raw-* images |

### Other Format Safety Checks

| Format | Check | oslo.utils | instar |
|--------|-------|------------|-------|
| QED | Banned entirely | Rejects | Detects format; `info` reads correctly (byte-parity with qemu-img) but every other op is **refused by policy**, not just detected — a deliberate decision, not a parity gap: qemu-img converts/checks/maps/measures/benches/resizes/rebases/commits QED normally (all rc 0) but instar refuses all of those; only amend/snapshot/bitmap match qemu's own refusals. See [quirks/detection.md](/components/instar/quirks/detection/#qed-read-refusal-as-policy) |
| LUKS | Version check (only v1) | Rejects v2+ | Detects format, version, cipher, hash, UUID, payload offset, key slots, inner format (with passphrase); convert decrypts v1/v2 containers |
| VDI | None | Pass-through | Detects format, UUID; convert/compare/dd read via a full reader — header validated against qemu's 12 open-time rules, block-map entries bounds-checked, past-EOF block reads zero-filled (`check` still refuses, exit 63) |
| Parallels | None | Pass-through | Detects format, magic, version; convert/compare/dd/bench read via a full reader — open validated per qemu's RO rules, BAT decoded per-magic (sector-valued v1, cluster-valued v2/ext), past-EOF and out-of-BAT reads zero-filled, `ext_off != 0` refused (`check` still refuses, exit 63) |
| QCOW1 ("qcow") | None | Pass-through | Detects format (version-aware split from QCOW2, since fixed), cluster/L2 bits, backing file, encryption; convert/compare/dd/bench read via a full reader — per-cluster walk, backing-chain fall-through, raw-DEFLATE compressed clusters, past-EOF zero-fill (`check` still refuses, exit 63; `map`/`measure` still refuse, a recorded divergence since qemu supports both) |
| DMG (UDIF) | None | Pass-through | Detects format via koly-trailer content scan; convert/compare/dd/bench read via a full reader — koly + mish/BLKX chunk table (XML-plist and resource-fork paths), zero/raw/ignore/zlib codecs, typed refusals for unsupported codecs and over-cap chunks, gaps and truncation are read ERRORS (never zero-fill) (`check` refuses, exit 63, naming the format "dmg"; `map` and `measure` refuse rather than describing the container, a divergence since qemu-img reads both, tracked as #1002; `resize` refuses, which is parity) |
| ISO | None | Pass-through | Detects format* |
| VHD | None | Pass-through | Detects creator app; full check validation (footer/header checksums, version/feature validation, BAT bounds, overlap detection, fragmentation, fixed VHD size check, footer copy consistency) |
| VHDX | None | Pass-through | Detects block size; full check validation (file identifier, dual header CRC-32C, region table 1+2 cross-check, metadata, BAT bounds/alignment/overlap, fragmentation) |

---

## Implementation Status

### Detections to Add

All oslo.utils formats are now detected. No remaining format detections needed.

### Safety Checks to Add

None currently outstanding. All VMDK safety checks are now implemented.

### Reporting Enhancements

**Security warnings** - Flag images with security-relevant features in
output. (`--output json` for `--chain`, once listed here, is done; see
[chain-discovery.md](/components/instar/chain-discovery/#json-output).)

---

## oslo.utils Cross-Validation Testing

Automated tests in `tests/test_oslo_crossval.py` run both instar and
oslo.utils `format_inspector` against every test image and compare
results. Three test classes cover format detection, safety checks,
and virtual size. `tests/requirements.txt` asks for `oslo.utils>=8.0.0`,
so the gating jobs run whichever release is newest when they install;
the tables on this page were last checked against 10.3.0.

### Running Locally

```bash
# With oslo.utils installed (included in tests/requirements.txt)
cd tests && ../.venv/bin/stestr run test_oslo_crossval

# Without oslo.utils — all tests skip gracefully
```

### Documented Divergences

The table below records instar-vs-oslo.utils divergences. For instar-vs-qemu-img
divergences per subcommand, see the [qemu-img parity axis](#qemu-img-parity-axis)
above.

| Area | Image(s) | instar | oslo.utils | Reason |
|------|----------|-------|-----------|--------|
| Format | raw-mbr-partitioned, raw-gpt-partitioned | raw | gpt | oslo GPTInspector detects partition tables; instar matches qemu-img |
| Format | vmdk-multi-partition | raw | gpt | File is raw with GPT despite .vmdk extension |
| Format | iso-simple | raw | iso | instar reports ISO as raw with --unsafe-quirks |
| Format | luks-v1, luks-v2 | luks | luks | Match (instar now reports LUKS format with full metadata) |
| Safety | QED images | pass | reject | oslo bans QED; instar uses KVM sandbox |
| Safety | LUKS v2 | pass | reject | oslo rejects LUKS v2+; instar detects both |
| Safety | qcow2-external-data-file | reports data-file | flags data_file | Match: both detect external data file path |
| Safety | vmdk-flat-with-parent | reports backing-filename | no backing_file flag | oslo's VMDKInspector does not look at `parentFileNameHint` |
| Vsize | VPC/VHD images | - | - | CHS geometry rounding (up to 8 MB delta allowed) |
| Format | parallels-v1, parallels-v2 | parallels | raw | oslo has no Parallels inspector; falls back to RawFileInspector |
| Format | bochs-growing | bochs | raw | oslo has no Bochs inspector; falls back to RawFileInspector |
| Format | cloop-simple | cloop | raw | oslo has no cloop inspector; falls back to RawFileInspector |
| Format | dmg-simple | dmg | raw | oslo has no DMG inspector; falls back to RawFileInspector |
| Format | qcow1-data and other safe qcow1 fixtures | qcow | qcow2 | oslo has no qcow1 inspector; magic-only detection (`QFI\xfb`) routes qcow1 through the qcow2 inspector — virtual size agrees (the size u64 field sits at the same offset 24 in both formats) |
| Vsize | qcow1-odd-size | 1048576 | 1048577 | oslo reads the header size u64 field verbatim; qemu/instar truncate down to `total_sectors*512` (see the QCOW1 Images fixture table) |
| Format | dmg-mixed, dmg-multipart, dmg-rsrc-fork, dmg-gap | dmg | raw | Same rule as dmg-simple: oslo has no DMG inspector and falls back to RawFileInspector on all four of these safe fixtures (vsize also diverges the same way as dmg-simple's, per `KNOWN_VSIZE_DIVERGENCES` in `test_oslo_crossval.py` — recorded, not runtime-asserted, since the format divergence skips the vsize test first) |

### CI Integration

The `oslo-crossval-master` job in `.github/workflows/functional-tests.yml`
installs oslo.utils from git master (over the PyPI release) and runs only
the crossval tests. It has `continue-on-error: true` so upstream changes
are surfaced as warnings rather than blocking PRs.

---

## References

- [oslo.utils format_inspector.py at 10.3.0](https://github.com/openstack/oslo.utils/blob/10.3.0/oslo_utils/imageutils/format_inspector.py)
- [Glance format inspector module](https://docs.openstack.org/glance/latest/_modules/glance/common/format_inspector.html)
- [security.md](/components/instar/security/) - Catalogue of image-handling CVEs and why instar's detection-only approach is secure
- [testing.md](/components/instar/testing/) - Test framework documentation
- [quirks.md](/components/instar/quirks/) - Safe vs unsafe quirks classification

---

*Document updated: 2026-07-20 (qemu-img parity axis added)*
