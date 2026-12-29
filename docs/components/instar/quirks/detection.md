# qemu-img quirks: format detection

How instar decides what format an image is, where that differs from
qemu-img's probing, and the formats instar detects but refuses to read.
Part of [qemu-img quirks](/components/instar/quirks/). The security reasoning behind
the raw fallback is in [the security model](/components/instar/security/#format-auto-detection).

## RAW as Fallback Format

**Classification: Unsafe Quirk** - This behavior enables security vulnerabilities.

### Observed Behavior

qemu-img treats **any** file that does not match a known format's magic number
as a "raw" disk image. This includes:

- Actual raw disk images (with MBR/GPT partition tables)
- Plain text files
- Binary data files
- Corrupted or truncated images
- Random garbage

For example, a simple text file:

```bash
$ echo "This is just a plain text file." > /tmp/test.txt
$ qemu-img info /tmp/test.txt
image: /tmp/test.txt
file format: raw
virtual size: 512 B (512 bytes)
disk size: 4 KiB
```

### Why This Matters

This behavior has important implications:

1. **No format validation**: qemu-img reports any file with no recognised
   header as a "raw" disk image, so a PDF, JPEG, or executable is reported as
   `file format: raw`, as the plain text file above is.

2. **Testing considerations**: When testing format detection, any file that
   fails to match known formats will be reported as "raw" rather than
   "unknown" or generating an error.

### Security Implications for Backing File Attacks

**This "raw as fallback" behavior is one ingredient of backing file disclosure
attacks (CVE-2015-5163, CVE-2024-32498, etc.).**

Consider what happens when qemu-img processes a QCOW2 image with
`backing_file = "/etc/shadow"`:

1. qemu-img opens the QCOW2 image and parses its header
2. qemu-img sees the backing file reference to `/etc/shadow`
3. qemu-img opens `/etc/shadow` and tries to detect its format
4. `/etc/shadow` has no recognized magic number (it's a text file)
5. qemu-img treats `/etc/shadow` as a "raw" disk image
6. qemu-img reads the file contents as disk data

A rule rejecting files that match no known disk image format would stop the
attack at step 5. Requiring backing files to have recognizable disk image
headers (QCOW2, VMDK, VHD, or at minimum a valid MBR/GPT partition table for
raw images) is one such rule.

**Note**: instar does not rely on that rule for backing files. It reads an
unidentified backing member as raw, as qemu-img does. What stops a backing
reference reaching `/etc/shadow` is the backing path allowlist: the host
checks every backing, data-file and extent reference against it before
opening anything, and the guest cannot open files at all. See
[chain-discovery.md](/components/instar/chain-discovery/#path-validation) and
[security.md](/components/instar/security/) for details.

### Cloud Environment Implications

In cloud environments (OpenStack, etc.), format validation cannot rely solely
on qemu-img. OpenStack's Glance uses oslo.utils `format_inspector` which
detects GPT/MBR partition tables to distinguish "actual disk images" from
"files we don't recognize."

### Comparison with oslo.utils format_inspector

oslo.utils takes a different approach:

| File Type | qemu-img | oslo.utils |
|-----------|----------|------------|
| MBR-partitioned disk | raw | gpt (detects MBR) |
| GPT-partitioned disk | raw | gpt |
| FAT filesystem (no partition) | raw | raw |
| Plain text file | raw | raw |
| Random garbage | raw | raw |
| Corrupted QCOW2 | raw (usually) | error or raw |

oslo.utils can distinguish between "files with valid partition tables" (likely
real disk images) and "files we don't recognize" (both labeled "raw" but with
different confidence levels).

### instar Behavior

**Default behavior (secure)**: instar requires files detected as "raw" to have
a valid partition table (MBR or GPT). Files without recognized format headers
AND without valid partition tables are *named* "unknown" rather than "raw".

The gate decides the name; each operation decides what to do with it. `instar
bench` declines an `unknown` file named on its command line. The backing-chain
reader reads an `unknown` chain member as raw, as qemu-img does, so a chain
instar reads is a chain qemu-img reads.

So this gate is not what prevents the backing file disclosure attacks described
above. The backing-path allowlist is: a backing, data-file or extent reference
is checked against it before anything on disk is opened, so a reference to
`/etc/shadow` never resolves. See
[chain-discovery.md](/components/instar/chain-discovery/#path-validation).

**With `--unsafe-quirks` flag**: instar matches qemu-img's behavior, treating
any unrecognized file as a valid raw image. This is required for exact
qemu-img output compatibility but should only be used in controlled testing
environments, never in production.

**Partition table detection**: instar checks for:
- **MBR**: Valid 0xAA55 signature at offset 510-511, with at least one
  partition entry having a valid boot flag (0x00 or 0x80)
- **GPT**: Protective MBR with partition type 0xEE, followed by valid
  GPT header at LBA 1

See [format-coverage.md](/components/instar/format-coverage/) for comparison with oslo.utils
format_inspector.

### Test Images

The instar-testdata repository includes several test cases for this behavior:

- `raw-random-garbage.raw` - Random bytes (detected as raw)
- `raw-misleading-header.raw` - QCOW2 magic but invalid header (detected as raw)
- `raw-minimal-1byte.raw` - Single byte file (detected as raw)

## ISO 9660 Detection vs RAW

**Classification: Unsafe Quirk** - Related to format identification accuracy.

### Observed Behavior

qemu-img does not specifically detect ISO 9660 (CD/DVD image) format. Instead,
it treats ISO files as "raw" disk images:

```bash
$ qemu-img info ubuntu.iso
image: ubuntu.iso
file format: raw
virtual size: 4.7 GiB (5046586880 bytes)
disk size: 4.7 GiB
```

### Why This Matters

ISO 9660 is a distinct filesystem format used for CD/DVD images, with a
well-defined structure:
- Primary Volume Descriptor at sector 16 (byte offset 32768)
- Standard identifier "CD001" at bytes 1-5 of the PVD

Treating ISO files as "raw" means:
1. Cloud platforms cannot distinguish ISOs from actual raw disk images
2. Policy decisions (e.g., "reject ISO uploads") require external detection
3. Format-specific handling (e.g., mount options) cannot be automated

### instar Behavior

**Default behavior (secure)**: instar detects ISO 9660 format by checking for
the "CD001" magic at byte offset 32769. ISO files are reported as `file format: iso`
rather than raw. This allows:
- OpenStack/Glance to identify and policy-control ISO uploads
- Better format reporting for administrators
- Accurate format statistics

**With `--unsafe-quirks` flag**: instar matches qemu-img's behavior, treating
ISO files as "raw" disk images. This is required for exact qemu-img output
compatibility but provides less information about the actual file format.

### Technical Details

ISO 9660 detection checks for:
- "CD001" identifier at byte offset 32769 (32768 + 1)
- Works with both small (512-byte) and large (65536-byte) sector sizes

The detection is performed after other format checks (QCOW2, VMDK, VHD, etc.)
but before the partition table validation for raw images.

## Check Operation Format Handling

**Classification: Unsafe Quirk** - Related to format identification and validation
accuracy.

### Quirk 1: Format Misidentification

#### Observed Behavior

`qemu-img check` only recognizes QCOW2 format. All other image formats (VMDK,
VHDX, VHD, VDI, etc.) are treated as "raw" format:

```bash
$ qemu-img check image.vmdk
qemu-img: Could not open 'image.vmdk': Unknown image format
# Or with older versions:
This image format does not support checks
```

qemu-img does not attempt to detect the actual format when running check.

#### Why This Matters

1. **Format misidentification**: A valid VMDK image is not recognized as VMDK -
   it's either rejected or processed as unknown/raw format.

2. **Reduced visibility**: Administrators cannot determine what format an image
   actually is using `qemu-img check`.

#### instar Behavior

**Default behavior (secure)**: instar detects the actual format of the image
using the same detection logic as `instar info`. VMDK images are identified as
"vmdk", VHDX as "vhdx", etc.

**With `--unsafe-quirks` flag**: instar matches qemu-img's behavior, only
detecting QCOW2 format. All other formats are reported as "raw".

### Quirk 2: Lack of Validation for Non-QCOW2 Formats

#### Observed Behavior

`qemu-img check` only performs structural validation for QCOW2 images. For all
other formats, it reports that checks are not supported and exits with success:

```bash
$ qemu-img check simple.vmdk
This image format does not support checks
$ echo $?
0  # Success exit code despite no validation performed
```

This means a corrupt VMDK, VHDX, or VHD file would appear to "pass" the check
simply because qemu-img didn't actually examine it.

#### Why This Matters

1. **False sense of security**: Users may believe an image has been validated
   when no validation occurred.

2. **Missed corruptions**: Corrupt headers, invalid offsets, and malformed
   metadata are not detected for non-QCOW2 formats.

#### instar Behavior

**Default behavior (secure)**: instar performs format-appropriate validation for
supported formats:

- **VMDK**: Validates header version (1-3), capacity > 0, grain size power of 2,
  descriptor offset within file bounds
- **VHDX**: Validates file signature and region table signature at offset 0x30000
- **VHD**: Validates footer cookie, footer checksum and disk type (2=fixed,
  3=dynamic, 4=diff). See
  [A `conectix` block is not a VHD footer on its own](/components/instar/create/#a-conectix-block-is-not-a-vhd-footer-on-its-own)

Images with structural problems are marked with `FLAG_HAS_CORRUPTIONS` and
report specific error counts. Images that pass validation are marked `FLAG_VALID`.

**With `--unsafe-quirks` flag**: instar skips validation for non-QCOW2 formats,
matching qemu-img's behavior. Non-QCOW2 images are marked as
`FLAG_NOT_SUPPORTED | FLAG_VALID` without examination.

### Test Images (Planned)

The following corrupt test images are planned for instar-testdata to validate
corruption detection. Tests skip gracefully if these files do not exist:

| Image | Format | Corruption |
|-------|--------|------------|
| `vmdk-corrupt-version.vmdk` | VMDK | Invalid version (255) |
| `vhdx-corrupt-region.vhdx` | VHDX | Invalid region table signature |
| `vhd-corrupt-disktype.vhd` | VHD | Invalid disk type (255) |

These images should be placed in `custom/format-coverage/` when created.

### Summary

| Mode | Format Detection | Validation |
|------|------------------|------------|
| Default (secure) | All formats | QCOW2, VMDK, VHDX, VHD |
| `--unsafe-quirks` | QCOW2 only | QCOW2 only |

## Fixed VHD Footer Probing vs qemu's Cookie-at-Offset-Zero Probe

**Classification: Safe Quirk**

### Observed Behavior

A fixed VHD carries no header: its only `conectix` block is the footer in
the file's last 512 bytes. qemu-img's `vpc` probe looks only at offset 0,
so it reports every fixed VHD as `raw` — including the ones it writes
itself. instar probes the footer by content, as it does the DMG trailer,
and reports `vpc`.

### instar Behavior

The footer is the file's last 512 bytes. instar finds it there at any
`--sector-size` for any file length that is a whole number of 512-byte
sectors, in `info` and in the chain reader every data operation uses. The
device's capacity is the file's length rounded up to a whole input sector,
64 KiB by default, so the footer can sit anywhere in the last sector.
`qemu-img create -f vpc -o subformat=fixed` rounds the size to whole CHS
geometry, so its images end mid-sector (#1162).

The remaining gap: a length that is not a multiple of 512 puts the footer
across two device sectors when the sector size exceeds 512, and such a
file is reported as `raw` rather than as a truncated VHD.

`check` validates such an image as a VHD, which includes comparing its
declared size against the file's own length: a fixed VHD truncated by less
than one input sector fits inside the device's padding, so the padded
capacity cannot see it.

## Parallels, Bochs, cloop and DMG detection

Instar added content-based detection and info parity for Parallels,
Bochs, cloop, and DMG. The five entries below record the deliberate
divergences this introduced, plus the closure of a pre-existing consumer
defect the work surfaced along the way.

### DMG Detection: Content-Based Trailer Probing vs qemu's Filename Extension

**Classification: Safe Quirk**

#### Observed Behavior

qemu-img's DMG probe is almost entirely extension-based: it recognises a
file as DMG chiefly by the `.dmg` filename suffix, not by content. A
file containing a byte-perfect UDIF koly trailer but named without a
`.dmg` suffix probes as `raw` under qemu-img.

instar instead detects DMG the same way it already detects fixed VHD:
by content. When the header probe returns Raw, instar scans the file's
final 1024 bytes for the `koly` magic (mirroring qemu's own
`dmg_find_koly_offset` candidate window, `[len-1023, len-512]`) and, if
found, reports `dmg` regardless of filename.

#### Why This Matters

Reporting "this raw-looking file is actually a compressed UDIF
container" is precisely the class of fact instar's safety-detection
charter exists to surface — the same stance already taken for ISO 9660
(see "ISO 9660 Detection vs RAW" above). Extension-based detection
would make instar's format report dependent on how a file happens to be
named, which is not a security-relevant signal.

#### instar Behavior

**Always** (no flag toggles this): instar reports `dmg` for any file
whose final bytes carry a valid koly trailer, independent of filename.
For fixtures actually named `*.dmg` (the baseline fixture
`dmg-simple`), both tools agree. The divergence is confined to misnamed
files: a koly-bearing file without a `.dmg` suffix reports `dmg` under
instar and `raw` under qemu-img. Unlike the other safe quirks in this
document, `--unsafe-quirks` does **not** change DMG detection — instar
never adopts qemu's extension probe. Detecting by content is the whole
point of the probe: "this raw-looking file is actually a compressed
container" is exactly the class of fact instar exists to report, and
instar has no extension-based detection anywhere else. Probing the
trailer is also free for every other format, because it runs only after
the header probe has already returned Raw — the same structural
precedent as the fixed-VHD footer probe.

### cloop Full-Magic Match vs qemu's Prefix-Match Truncation

**Classification: Safe Quirk**

#### Observed Behavior

qemu's cloop probe compares `min(strlen(magic), buf_size)` bytes of the
83-byte V2.0 shell-script magic against the file's leading bytes. A
file shorter than 83 bytes whose available bytes are a prefix of the
magic still probes as `cloop` under qemu-img — the comparison degrades
to "how many bytes do we have" rather than "is the full magic present."

instar requires the complete 83-byte magic (`len >= 83` and an exact
match); a truncated file that qemu-img would call `cloop` detects as
`raw` (or falls through to the partition-table gate) under instar.

#### Why This Matters

This is a degenerate edge case — only files truncated mid-magic are
affected, which in practice means a corrupted or incomplete cloop
image, not a legitimate one. qemu's prefix-match behaviour arguably
over-detects; instar's stricter full-match requirement is the more
conservative reading of the same magic string, not a loss of format
identification accuracy for any real cloop image (the shortest real
cloop file must carry the full 83-byte header to be valid anyway).

#### instar Behavior

**Default and only behavior**: instar always requires the full 83-byte
magic. There is no flag to relax this to qemu's prefix-match rule.

### DMG Info: Trailer-Only Report vs qemu's Chunk-Table Open Requirement

**Classification: Safe Quirk** (adversarial fixtures only)

#### Observed Behavior

`qemu-img info` on a DMG must fully *open* the image, which requires
parsing a valid BLKX chunk table (from the rsrc-fork or XML plist
region referenced by the koly trailer). A DMG with a structurally valid
koly trailer but no parseable chunk table fails to open, and
`qemu-img info` errors out.

instar's `info` support parses only the koly trailer — it does not
walk the chunk table, even now that convert/compare/dd/
bench a full chunk-table reader
— so it reports format name and virtual size directly from the
trailer's `SectorCount` field, successfully, even when the chunk
table is missing or empty. This is a deliberate scope boundary, not
an oversight: `info` never needed the chunk table, and the read work did
not add one to it.

#### Why This Matters

For every well-formed DMG (a real UDIF image with a working chunk
table), both tools agree. The divergence is confined to the
`dmg-no-chunk-table` adversarial fixture (`RsrcForkLength` and
`XMLLength` both zero): `qemu-img info` errors, instar reports `dmg`
with the trailer's declared virtual size. This fixture carries
`skip_qemu_img: true` in `tests/manifest.json` precisely because no
qemu-img baseline exists to compare against.

#### instar Behavior

**Default behavior**: instar reports whatever the koly trailer alone
can support, without requiring the chunk table to be present or valid.
This is intentionally more permissive than qemu-img for `info`
specifically — instar's sandboxed architecture means there is no
safety cost to reporting a best-effort trailer-derived size for a
container it cannot fully open, unlike qemu-img's open-then-read model.

### Detect-Only Format Refusal in convert / compare / dd (#444)

**Classification: closes an Unsafe Quirk** (was silently mimicking
qemu-img's raw-fallback behaviour; now refuses instead)

#### Observed Behavior (before the fix)

`instar convert`, `compare`, and `dd` discover their input's format via
a guest-side `info` probe, then map the reported format string to a
`chain::ImageFormat`. Any format instar detects but has no read path
for (`qed`, `vdi` and `parallels` at the time, joined by `bochs`,
`cloop` and `dmg` once those were detected) collapsed to
`ImageFormat::Unknown`, and the
chain reader's default arm read `Unknown` images as **raw bytes** —
emitting the container's bytes zero-padded to the header-declared
virtual size, with no error and no indication anything was wrong. This
was tracked as [#444](https://github.com/shakenfist/instar/issues/444),
confirmed by running every affected op against a QED and a VDI fixture
and byte-comparing the output against the container, and then fixed.
`vdi` and `parallels` have since gained full read paths, so neither is
part of this refused set any longer — see [VDI](/components/instar/quirks/vdi/#vdi-convert-from-read-path) and
[Parallels](/components/instar/quirks/parallels/#parallels-convert-from-read-path) convert-from.

#### instar Behavior (after the fix)

`discover_backing_chain` now refuses centrally — covering the top-level
image and every mid-chain backing position identically — whenever the
guest-reported format string is detected but maps to `Unknown` and is
not `raw`, `unknown`, or `iso`. The typed error names the format,
e.g.:

```
convert: input format 'bochs' is detected but not supported for
reading (detection and info only)
```

This closed the hole for `qed` (previously silently read as raw,
contradicting its documented "detected, refused" stance) as well as
the four newly detected formats. `vdi` and `parallels` were in the
same set at the time; both were later graduated to full read paths
instead, so neither appears among the refused formats any longer (see
[VDI](/components/instar/quirks/vdi/#vdi-convert-from-read-path) and
[Parallels](/components/instar/quirks/parallels/#parallels-convert-from-read-path) convert-from). There is no flag to
disable this refusal — unlike `instar info`, convert/compare/dd have
no `--unsafe-quirks` path at all, so the refusal is unconditional.

#### The ISO exemption and the info-vs-consumer asymmetry

**iso is deliberately exempt** and keeps its raw pass-through
everywhere: unlike qed/bochs/cloop/dmg — where a raw interpretation
misrepresents the content (container metadata plus zero padding, not
the virtual disk) — an ISO's container bytes *are* its virtual disk
content, so reading it as raw is semantically correct. qemu-img
(which has no ISO driver at all) converts ISOs as raw routinely;
refusing them would be a parity regression on a common workflow, not
a safety fix. `vdi` and `parallels` were in the same "raw would
misrepresent it" group as the others until they were graduated, which
gave them full readers instead of a refusal — see [VDI](/components/instar/quirks/vdi/#vdi-convert-from-read-path) and
[Parallels](/components/instar/quirks/parallels/#parallels-convert-from-read-path) convert-from.

This produces an asymmetry worth noting explicitly: standalone `instar
info` on an ISO reports `iso` by default (secure mode) and `raw` only
with `--unsafe-quirks` (see "ISO 9660 Detection vs RAW" above). But
`discover_backing_chain` always probes via `info` in secure mode
internally — regardless of any flag convert/compare/dd don't even
accept — so it always sees `"iso"`, and then explicitly declines to
refuse it. In other words, convert/compare/dd behave *as if* they were
always in `--unsafe-quirks` mode for ISO specifically, while every
other detect-only format is refused unconditionally in every mode.
This is intentional, for the reason given above, and is pinned by
tests asserting the exact ISO pass-through byte size, 376832 for
`convert` and for `dd` alike: the container length, with no padding.
Before issue #821 was fixed, `convert` wrote 393216 here, padding the
ISO out to a 64 KiB boundary that neither `dd` nor qemu-img adds.

### DMG in the in-place ops: refused on content (#1001)

**Classification: Fixed** (a DMG is refused by `resize`, `map`, `measure`
and `check`; reading one in `map` and `measure` is tracked as #1002)

#### instar Behavior

**The in-place operations refuse a DMG, naming it.** `check`, `map` and
`measure` ask
[`chain::peek_is_dmg`](https://github.com/shakenfist/instar/blob/develop/src/vmm/src/chain.rs)
of the path before any guest launches. `resize` instead asks
`chain::holds_dmg_trailer` of the descriptor its header probe already
holds, so the refusal rests on the bytes the rest of the probe read (two
resolutions of one name are two files). `resize` routes `Dmg` to its
unsupported-format arm, `map` and `measure` raise a refusal naming
`qemu-img` as the way forward, and `check` refuses with exit 63 as it
always did but now names `dmg` rather than the raw container.

The question is asked on the host because that is where the file's real
length is. A DMG's identity is a trailer in the file's final 512 bytes,
located by scanning `[len - 1023, len - 512]`; the guest is handed a
virtio capacity of `round_up(file_size, sector_size)` and so cannot
derive that window without first recovering the length (which is what
`probe_dmg_trailer` in the info operation does, and why its reasoning is
worth reading). `metadata().len()` answers it outright. The guest's
`detect_format_from_header` is unchanged and still answers `Raw` for a
DMG; these four operations no longer reach it with one.

**Only a source with a local path is asked.** `check`, `map` and
`measure` accept an `http(s)://` source, and one of those still reaches
the guest and is still answered as raw. The adjacent VMDK-descriptor
refusal has a fallback for this -- it asks the same question of the
fetched bytes once the fetcher serving them is running -- and DMG has no
counterpart, because nothing in these three reads a byte of a remote
source before the guest does, and probing the request target instead
would be a guess about somebody else's naming. Growing the refusal to a
fetched source is tracked with
[#1002](https://github.com/shakenfist/instar/issues/1002).

#### What it used to do

**Pass-through as raw** (#1001). `measure` answered the container's own
length — 11,776 bytes for a `dmg-simple.dmg` whose virtual size is
4 MiB, which `qemu-img measure` reports instead — and that number is
what a caller sizes a conversion from. `map` described the container's
bytes as one allocated extent of a raw disk, where `qemu-img map`
declines the image. `check` refused correctly but named a file it had
misidentified. And `resize` was destruction rather than divergence: the
koly must be the file's final 512 bytes, so a grow appends zeros behind
it and a shrink cuts it off. Measured before the probe existed, an
11,747-byte DMG became 16,777,216 bytes and `instar info` then reported
the result as `unknown`. `qemu-img resize` refuses the same image.

Before the fix the guest-side in-place ops never saw the trailer probe,
so they detected a DMG as `Raw` and passed it through, which mirrors
how qemu-img's extension probe treats a *misnamed* DMG.

**Remaining divergence.** `qemu-img map` and `qemu-img measure` read a
DMG and answer about the image; instar refuses, because neither its
allocation walk nor its source scanner has a DMG arm. Growing those is
tracked as
[#1002](https://github.com/shakenfist/instar/issues/1002). Pinned by
`test_dmg_refused_rather_than_read_as_raw` (map),
`test_dmg_refused_rather_than_sized_as_raw` (measure),
`test_dmg_refused_and_left_byte_unchanged` and
`test_dmg_shrink_refused_and_left_byte_unchanged` (resize), and
`test_check_refuses_dmg` with
`test_check_dmg_json_reports_dmg_format` (check).

## QED read-refusal as policy

QED is the one format in qemu-img's roster that instar detects and
deliberately does not read, where VDI, Parallels, QCOW1 and DMG were
each graduated to a full read path. The refusal is settled policy
rather than an unfinished job: every op that could refuse QED has a
QED-named pin (check, map, measure, bench, resize, rebase, commit,
amend, snapshot and bitmap, alongside the convert/compare/dd/oslo pins
that predate the decision), and the unconsumable QED `check` and
`compare` baseline trees in instar-testdata were retired to match,
while its `info` baselines — QED's one supported op — were kept.

### QED Read-Refusal Is Deliberate Policy, Not a Parity Gap

**Classification: Safe Quirk** (a recorded scope decision, not a
defect)

#### Observed Behavior

Every other format that began as detect-only (VDI, Parallels, QCOW1
and DMG) has since graduated to a full read path. QED does not get one. `instar info` reads QED
correctly (byte-parity with qemu-img, human and JSON); every other
subcommand refuses it cleanly with a typed message and no file
modification, verified by byte-hash after every mutating op. The
per-op audit behind this decision — the table at the end of this
section — found **zero dangerous cases**: no raw pass-through, no
crash, no silent-wrong output for any of the fourteen subcommands in
that table. `create` and `copy` have no row, and `config` reads no image.
QED's magic sits at offset 0, so unlike DMG every probe path sees it:
the guest `info` op, chain discovery, and the host prefix probes for
the in-place ops alike. That is why settling on refusal needed no new
code, only test pins — the DMG-class hazard of a format one probe path
can identify and another cannot does not arise here.

#### Why This Matters

Three grounded facts justify refusal over a read path:

1. **Nil demand.** QED was a short-lived qcow2 alternative that never
   saw wide deployment; no user demand for reading QED archives has
   surfaced during the format-coverage work.
2. **oslo.utils bans QED outright.** `format_inspector.detect_file_format`
   returns a real `QEDInspector`, whose safety check then raises
   `SafetyCheckFailed: ... banned` ("This file format is not
   allowed") — a stronger ecosystem statement than the DMG/VDI/
   Parallels/QCOW1 case, where oslo merely *lacks* an inspector and
   instar deliberately reads what oslo cannot. For QED, oslo has an
   inspector and refuses by policy; instar's refusal aligns with that
   stance rather than filling a gap oslo doesn't have.
3. **The refusal is already complete and safe.** The audit's
   zero-dangerous-cases result means finishing the job costs only
   test pins and documentation, not new parser code.

**Revisit criteria**, recorded so the decision is cheap to reverse: a
real user request to read QED input, or QED images surfacing in a
workload instar serves. The starting point if that day comes is a
qcow1-class reader, and it is small: a 68-byte little-endian header
(cluster size a power of two in [4 KiB, 64 MiB], table size 1 to 16
clusters), two-level L1/L2 cluster-offset tables, no compression and
no encryption, and a backing-file name carried in the header with a
no-probe flag. The readability gate is `features & ~QED_FEATURE_MASK
== 0`, where the only known bits are `QED_F_BACKING_FILE`,
`QED_F_NEED_CHECK` and `QED_F_BACKING_FORMAT_NO_PROBE`, so an unknown
feature bit means refuse. `qemu-img create -f qed` still works, so
deterministic fixtures and a regenerated baseline corpus are both
available.

#### instar Behavior

**Always**: `info` supports QED; every other subcommand refuses it.
The per-op refusal/divergence table:

| Op | qemu-img on QED | instar on QED | Notes |
|----|------------------|----------------|-------|
| info | Supported (rc 0) | Supported (rc 0), byte-parity | Only fully-supported op |
| convert | Supported (rc 0) | Refused (issue-#444 chain gate) | "input format 'qed' is detected but not supported for reading (detection and info only)"; mid-chain backing position also refused |
| compare | Supported (rc 0) | Refused (chain gate) | Same message shape as convert |
| dd | Supported (rc 0) | Refused (chain gate) | Same message shape as convert |
| bench | Supported (rc 0) | Refused (chain gate) | Same underlying gate as convert, but with no `"bench:"` message prefix — a deviation from the other three ops, and empty stdout |
| check | Supported (rc 0) | Refused, exit 63 | "This image format (qed) does not support checks" — check's own probe DOES see QED's offset-0 magic, so (unlike DMG) it names the real format |
| map | Supported (rc 0) | Refused, exit 1 | "source format unrecognised" |
| measure | Supported (rc 0) | Refused, exit 1 | "source image is unsupported format" |
| resize | Supported (rc 0) | Refused | "format Qed is not supported for in-place resize" — divergence, qemu's QED driver resizes fine |
| rebase | Supported (rc 0) | Refused | "format 'Qed' does not support rebase (qcow2 and vmdk only)" — divergence, qemu rebases QED overlays fine |
| commit | Supported (rc 0) | Refused | "format 'qed' does not support commit (qcow2 and vmdk only)" — divergence, qemu commits QED overlays fine |
| amend | Refused (rc 1) | Refused | qemu: "Format driver 'qed' does not support option amendment"; instar: "only qcow2 images can be amended" — not a divergence |
| snapshot | Refused (rc 1) | Refused | qemu: "Operation not supported"; instar: "snapshot: source is not qcow2" — not a divergence |
| bitmap | Refused (rc 1) | Refused | qemu: "Operation not supported" (no persistent-bitmap store); instar: "not a qcow2 image" — not a divergence |

The convert/compare/dd/bench/check/map/measure/resize/rebase/commit
rows are genuine divergences — qemu-img performs these successfully on
QED (all rc 0, empirically verified against qemu-img 10.0.11), instar
refuses by policy, in the same recorded-divergence class as the
map/measure scope refusals chosen for VDI/Parallels/QCOW1/
DMG. Only the amend/snapshot/bitmap rows are **not** divergences:
qemu-img itself refuses those on QED (no amend driver, no internal
snapshots, no persistent-bitmap store), so there instar's refusal
matches qemu's own posture.

### Cosmetic Refusal Inconsistencies, Pinned As-Is

**Classification: Safe Quirk**

#### Observed Behavior

Two wording/exit-code inconsistencies exist across the QED refusal
surface, both pre-existing and orthogonal to the DMG read path:

- `resize` and `rebase` render the Rust `Debug` spelling `"Qed"`
  (capital Q) in their refusal messages, while `commit`, `check`, and
  the chain-gate messages use lowercase `"qed"`.
- `check` exits 63 ("This image format (qed) does not support
  checks"), matching qemu-img's own check-refusal exit code for
  unsupported formats; every other QED refusal in the table above
  exits 1.

#### Why This Matters

Normalising these would touch shared refusal-message code paths used
by every other format's equivalent refusals, for a purely cosmetic,
zero-user-value gain — explicitly out of scope.

#### instar Behavior

**Unchanged, pinned as-is with comments** in the test suites:
`resize`/`rebase`'s `"Qed"` spelling and `check`'s 63-vs-1 exit code
are asserted verbatim, not normalised.

### The qemu-Deprecation Claim Was Wrong — Corrected

**Classification: closes a stale documentation claim** (not a code
behaviour change)

#### Observed Behavior

Instar's own documentation used to describe QED as "(deprecated)" in
qemu-img. Empirical research found this to be **false**: QED has no entry in any
`deprecated.rst`/`removed-features.rst`, no runtime warning on any op
or qemu version, and `qemu-img create -f qed` still succeeds on
10.2.0. qemu-img reads, writes, checks, maps, measures, and benches
QED normally on every version in the matrix (all rc 0, convert md5
version-stable).

#### Why This Matters

The refusal decision is instar's own scope choice (nil demand +
alignment with oslo.utils' explicit ban), not a response to qemu
sunsetting the format. Documenting QED as "deprecated" would have
implied a removal timeline that does not exist and misattributed the
rationale for instar's refusal.

#### instar Behavior

**Documentation only**: the docs state plainly that qemu does not
deprecate QED, rather than calling it "(deprecated)". QED
detection and refusal behaviour is unchanged by this correction — it
is a documentation-accuracy fix, not a functional one.
