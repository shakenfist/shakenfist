# qemu-img quirks: QCOW1

How instar's read path for QCOW version 1 images compares with
qemu-img's. Part of [qemu-img quirks](/components/instar/quirks/).

## QCOW1 convert-from (read path)

QCOW1 ("qcow", qemu's original copy-on-write format, superseded by
qcow2 but not formally deprecated by qemu, magic `QFI\xfb` + version 1)
was graduated from a misdetected-as-QCOW2 dead end to a full read
format for convert, compare, dd, and bench, via a new
`src/crates/qcow1/` parser crate wired into the qcow2 crate's chain
reader (the same pattern VDI, Parallels, VHD, and VHDX use). QCOW1 is
the first non-QCOW2 format with backing-chain support.

### QCOW1 Was Misdetected as QCOW2 — Fixed

**Classification: closes an Unsafe Quirk** (was producing garbage
`info` output and a misleading convert error; also corrects a wrong
claim this document previously made)

#### Observed Behavior (before the fix)

`detect_format_from_header` (`src/shared/src/format_detection.rs`)
checked the 4-byte big-endian magic against `QCOW2_MAGIC =
0x514649fb` first and never consulted the version field. A real
QCOW1 image's magic **is** `QFI\xfb` — identical to QCOW2's, version
distinguishes them — so every real QCOW1 image detected as `Qcow2`.
The dead-code 3-byte `QCOW1_MAGIC` branch below it only matched
`"QFI"` plus a fourth byte that was *not* `0xfb`, which no real QCOW1
image has. `instar info` on a fresh `qemu-img create -f qcow` image
printed `file format: qcow2`, `virtual size: 0`, and a garbage
QCOW2-shaped `compat: 0.10` block; `instar convert` then failed with
the misleading `Error: "input image has zero virtual size"` — not a
silent raw read, but wrong info and a wrong error. This document
previously (incorrectly) listed QCOW1 detection as "Yes" in the
Format Detection Comparison table; that claim was wrong until QCOW1
detection was fixed.

A second, latent hazard sat behind the misdetection:
`chain::ImageFormat::from_str` already mapped `"qcow1"` to a real
`Qcow1` variant with `supports_backing() == true`, so the #444
detect-only-format gate (see [Detect-Only Format Refusal](/components/instar/quirks/detection/#detect-only-format-refusal-in-convert--compare--dd-444)) would **not** have refused it —
the guest chain reader's `_ => read_raw_sectors` default arm would
have read the container's bytes as raw the moment detection became
version-aware without a reader arm in place. This is why the reader
arm had to land strictly before the detection fix — see "Giving the
chain reader a new input format" in
[guest-architecture.md](/components/instar/guest-architecture/).

#### instar Behavior (after the fix)

**Always**: detection is now version-aware — `QFI\xfb` + version u32
BE at offset 4 `== 1` routes to `Qcow1`; any other version keeps the
existing QCOW2 route (whose own open-time version check produces the
refusal for QCOW2-driver-incompatible versions, the same division of
labour qemu's own probes use). The dead 3-byte-magic branch was
removed in the same commit (`c421f75`). One latent divergence from
qemu was found and recorded, not fixed: a `QFI\xfb` image with
version 0 probes as **raw** under qemu (its QCOW2 probe requires
version >= 2, its qcow probe requires version == 1, so version 0
satisfies neither and qemu's generic probe falls through to raw),
but instar routes any non-1 version to the QCOW2 driver, which
refuses version 0 — so instar refuses an image qemu would read as
raw. Version 99 is not a divergence: both instar and qemu refuse it
via the QCOW2 driver's own version check. No fixture exists for the
version-0 case (it is a probe-routing curiosity, not a data-safety
issue); the pin was verified against the qemu-img matrix
when QCOW1 detection was added.

### Naming: `"qcow"`, Not `"qcow1"` — With `"qcow1"` Kept as an Input Alias

**Classification: Safe Quirk**

#### Observed Behavior

qemu-img and oslo.utils both call this format `"qcow"` (the `-f
qcow` driver name); instar previously emitted `"qcow1"` in both
`format_to_str` (`src/operations/info/src/main.rs`) and
`chain::ImageFormat`'s `Display` impl (`src/vmm/src/chain.rs`) —
harmless while QCOW1 was detect+info only and no byte-parity
baseline existed, but the new QCOW1 info baselines require exact
`"qcow"` to match qemu-img's `file format:` line and JSON `format`
key.

#### instar Behavior

**Always**: instar now emits `"qcow"` everywhere a format string is
reported (human and JSON `info` output, JSON backing-format
reporting). `chain::ImageFormat::from_str` accepts **both** `"qcow"`
and `"qcow1"` as input aliases (so any config or script still using
the old string keeps working), but `Display` and every emitter only
ever produce `"qcow"`. Two related emitter-parity fixes landed in the
same pass: the JSON `backing-filename-format` field is now suppressed
for `"qcow"` backing (the format stores no backing-format field in
its header — qemu probes it at open instead — so reporting one would
be fabricated), and `"qcow"` joined the protocol-length 512-rounding
sets alongside the other formats whose child-node file length qemu
rounds to a sector boundary.
`instar-testdata/scripts/generate-baselines.py`'s check/compare
allowlists already used `'qcow'`; its measure/info source
allowlists, which had drifted to `'qcow1'`, were aligned to
`'qcow'` alongside them.

### `encrypted:` Info Line — New Emitters, Gated Off for LUKS

**Classification: Safe Quirk** (pre-existing gap fix; QCOW1 is the
first fixture to exercise it)

#### Observed Behavior

`INFO_RESULT_FLAG_ENCRYPTED` (`src/vmm/src/main.rs`) has existed
since long before QCOW1 gained a read path, but was never consumed by
either host
emitter — instar never printed qemu's `encrypted: yes` human line or
JSON `"encrypted": true`, for *any* format, because no baseline in
the whole tree needed it (verified by grep; the hand-maintained LUKS
goldens match qemu in omitting the line for bare LUKS containers).
The QCOW1 AES fixture (`qcow1-encrypted`, crypt_method=1) is the
first baseline in the tree to require it.

#### Why This Matters

Consuming the flag naively for every format would have broken the
LUKS goldens, since qemu prints no `encrypted:` line for bare LUKS
containers even though instar's LUKS info parser does set the flag —
the emitter had to be gated per-format to keep those goldens
byte-identical, not just wired up.

#### instar Behavior

**Always**: both emitters now consume `INFO_RESULT_FLAG_ENCRYPTED`.
The human emitter prints `encrypted: yes` between the disk size and
`cluster_size:` lines; the JSON emitter adds `"encrypted": true`
positioned after `actual-size` and before `dirty-flag`, matching
qemu's real `info --output=json` field order on an AES QCOW1 image.
The line is **gated off for the `"luks"` format string** specifically
— qemu prints no encrypted line for bare LUKS, and the hand-maintained
LUKS goldens pin that — verified by a full `test_info_safe` run with
zero regressions before the emitter change landed. Encrypted QCOW2
images (crypt_method=1 AES, or LUKS-wrapping) also gain the line now
that the consumption is general rather than QCOW1-specific; this is a
**pre-existing gap fix with no baseline churn**, since no existing
fixture's golden covers an encrypted-QCOW2 info baseline. The QCOW1
info parser itself sets the flag whenever `crypt_method != 0`;
`crypt_method == 1` (AES) is the only value that reaches the flag,
since `crypt_method >= 2` is refused at parse time.

### Backing Fall-Through: QCOW1 is the First Non-QCOW2 Backing Format

**Classification: Safe Quirk**

#### Observed Behavior

Every prior read-only format's chain-reader arm (VDI, Parallels)
zero-fills unallocated regions directly, because none of them
support backing files. QCOW1 does: an unallocated L1 or L2 entry
(entry value 0) must fall through to the **next device in the
backing chain** — the base image, if present, else zeros — exactly
like QCOW2's own backing semantics. `qemu-img create -f qcow -b
...` and its overlay reads were byte-verified to match this rule
during the QCOW1 research.

#### Why This Matters

Zero-filling unallocated QCOW1 clusters unconditionally (the
VDI/Parallels arms' approach) would silently discard base-image data
on any QCOW1-over-something overlay — a correctness bug specific to
the one format in this batch that actually supports backing files.

#### instar Behavior

**Always**: the QCOW1 reader arm (in `src/crates/qcow2/`, behind the
`qcow1-input` feature) mirrors the existing QCOW2 arm's mechanism for
signalling "unallocated, recurse into the backing device" to the
chain walker, rather than reusing the VDI/Parallels arm's zero-fill
shape — the same sub-span recursion the QCOW2 arm already uses for
its own backing chains, now shared by QCOW1. The reader also walks
**per-cluster**, not one-lookup-per-chunk like the VDI arm: QCOW1
clusters go down to 512 bytes (`create -f qcow -b ...` defaults to
512-byte clusters, `cluster_bits=9`), far smaller than typical chunk
sizes, so a single chunk can span many clusters. Pinned by the
`qcow1-backing`/`qcow1-backing-base` fixture pair (relative backing
name, `-F qcow` hint, two overlay clusters masking the base, every
other offset reading through) which doubles as the small-cluster
walk coverage.

### Compressed Clusters Are Raw DEFLATE, Not zlib

**Classification: Safe Quirk**

#### Observed Behavior

QCOW1's bit-63 compressed L2 entries (`coffset = entry & ((1 << (63
- cluster_bits)) - 1)`, `csize = (entry >> (63 - cluster_bits)) &
((1 << cluster_bits) - 1)`, byte-granular size) decompress with
**raw DEFLATE** (`windowBits -12`, no zlib header/trailer) —
`zlib.decompress` fails on them, `decompressobj(-12)` succeeds. This
is *not* the same as QCOW2 compressed clusters, which try zlib
framing first and fall back.

#### Why This Matters

Reusing QCOW2's zlib-first two-try decompression helper on QCOW1
data would either misdecompress or spuriously fail every compressed
QCOW1 cluster; the two formats' compressed-cluster encodings look
similar (DEFLATE-family) but are not byte-compatible framings.

#### instar Behavior

**Always**: the QCOW1 reader arm inflates compressed clusters via
`miniz_oxide` with the zlib-header-parsing flag *off* — raw
DEFLATE only, matching qemu's `qcow_decompress_cluster` — never the
QCOW2 crate's zlib-first helper. Inflate failure is a clean guest
failure, not a panic. Pinned by the `qcow1-compressed` fixture (a
`convert -c` twin of `qcow1-data`), which compares identical to its
uncompressed twin and round-trips to the same raw md5; the fixture
generator tolerates qemu's `convert -c -O qcow` exit-1-despite-valid-
output quirk (see below) by validating via roundtrip instead of exit
code.

### Odd Header Sizes Truncate Down (Opposite of VDI's Round-Up)

**Classification: Safe Quirk**

#### Observed Behavior

qemu's `qcow_open` computes `total_sectors = size / 512` (integer
division) and uses `total_sectors * 512` as the effective virtual
size wherever the header's `size` field is not a multiple of 512 —
an odd size **truncates down**. Byte-patch verified and
version-stable (6.0.0 through 10.2.0): `size = 1048577` reports and
converts as `1048576`. This is the opposite of VDI's rule (an odd
`disk_size` rounds **up** to the next 512-byte multiple).

#### Why This Matters

A reader that rounded QCOW1 sizes up (following the VDI precedent
uncritically) would report and convert one sector's worth of extra
data qemu never exposes — silent size drift on a header a real tool
would never produce via `create`, but which a byte-patched or
hand-authored image can carry.

#### instar Behavior

**Always**: the QCOW1 parser truncates the header `size` down to the
nearest 512-byte boundary before treating it as virtual size,
matching qemu exactly. Pinned by the `qcow1-odd-size` fixture (`size`
byte-patched to 1048577; instar and qemu both report/convert
1048576). oslo.utils diverges here — it reads the header `size` field
verbatim (1048577) with no truncation, recorded as a genuine vsize
divergence in `docs/format-coverage.md`'s oslo cross-validation
table.

### Past-EOF Zero-Fill, Except a Truncated L1/L2 Table Read

**Classification: Safe Quirk** (with one unpinned adversarial corner)

#### Observed Behavior

qemu zero-fills any portion of a DATA cluster read that lands past
EOF or in a truncated file, on every qemu version — unlike Parallels,
there is no 8.1.x-style regression window here; this behaviour is
version-stable 6.0.0 through 10.2.0. Separately, qemu also
zero-fills a read that lands in a **truncated or past-EOF L1/L2
TABLE** (not just a data cluster) — the table lookup itself silently
reads zeros for the missing bytes rather than erroring.

#### Why This Matters

instar's reader matches qemu for the DATA-cluster case, which is the
one every safe and malformed fixture exercises. The TABLE case is a
narrower, more adversarial corner: it requires a file truncated
partway through the L1 or L2 metadata itself, which no shipped
`qemu-img` tooling produces and no shipped fixture constructs.

#### instar Behavior

**Data clusters, always**: the QCOW1 reader arm zero-fills any
allocated-but-past-EOF or straddling read, capacity-clamped exactly
like the VDI/Parallels arms. Pinned by the `qcow1-past-eof` fixture
(one data cluster's L2 entry redirected ~4 GiB past EOF; the other
clusters stay intact).

**Truncated L1/L2 table reads**: instar's reader returns a **clean
failure** rather than zero-filling — a documented divergence from
qemu's more permissive table-read behaviour. No fixture pins this
corner; it carries the same unpinned posture as the equivalent
truncated-table-read corners already recorded for VDI and Parallels
(their block-map/BAT reads have the same instar-refuses-qemu-
zero-fills shape). Revisit only if a real adversarial-table fixture
need appears.

### Malformed QCOW1 Images: `info` Falls Back to an Empty Default (Diverges from VDI/Parallels' Leniency)

**Classification: Safe Quirk** (documented posture difference, not
a defect)

#### Observed Behavior

VDI and Parallels' `info` parsers are lenient on malformed input by
design: they check only the magic/version and report best-effort
nonzero fields even when a malformed field (block size, tracks,
BAT/catalog size) would cause the *reader* to refuse. QCOW1's new
`info` arm is stricter: it validates `cluster_bits`, `l2_bits`,
`size`, `crypt_method`, and the backing-name length — the same rules
the reader enforces — and falls back to an **empty default** (virtual
size 0) on any validation failure, rather than reporting whatever
partial fields it could still read.

#### Why This Matters

This is a deliberate, pinned posture choice rather than an oversight:
all five malformed QCOW1 fixtures still detect correctly (`format:
qcow`, exit 0) but report virtual size 0, and `convert`/`dd` then
refuse cleanly on the zero-size input rather than attempting a read
that the reader would refuse anyway. The behaviour is consistent and
tested, just a different leniency posture from VDI/Parallels — worth
calling out explicitly so a future change doesn't assume all
detect-then-refuse formats behave identically on malformed input.

#### instar Behavior

**Always, pinned in `test_adversarial`**: all five malformed QCOW1
fixtures (`qcow1-bad-cluster-bits`, `qcow1-bad-l2-bits`,
`qcow1-huge-size`, `qcow1-crypt-invalid`,
`qcow1-backing-name-too-long`) get `info` exit 0, format `"qcow"`,
virtual size 0 — the info arm's parse validates the same fields the
reader does and falls back to the empty default on failure.
`convert`/`compare`/`dd` then refuse cleanly on the zero virtual
size, never hanging or misreading.

### `check`, `map`, and `measure`: a Wording Coincidence and Two Recorded Divergences

**Classification: Safe Quirk**

#### Observed Behavior

`instar check` on a QCOW1 image exits 63 with "This image format
(qcow) does not support checks" — and, unlike the Parallels case
(where qemu's own check crashes on newer versions), this is **actual
parity with qemu**: qemu's own qcow driver refuses `qemu-img check`
outright on every version (it has no qcow1 check implementation),
just with a shorter message that omits the `"(qcow)"` parenthetical
instar's generic not-supported wording always includes. `map` and
`measure` remain refusals in instar, but qemu-img actually **supports
both** on qcow1 sources — a deliberate divergence, not an accident,
recorded as future work alongside the existing VDI and
Parallels map/measure gaps.

#### instar Behavior

**Unchanged by the graduation**: `check` exits 63 (the wording difference
is cosmetic and not worth chasing — only qemu-img's own error strings
are pinned as version-stable, per the established policy for
malformed-fixture messages on the sibling quirks pages). `map` and
`measure` stay clean refusals on qcow1 input, fuzzer-gated like the
VDI/Parallels refusals, tracked as future work rather than part of this
format's current support.

### Two External-Tool Oddities: qemu's `convert -c` Exit Code and oslo's qcow1→qcow2 Detection

**Classification: Safe Quirk** (both are properties of the external
tools, not instar defects)

#### Observed Behavior

`qemu-img convert -c -O qcow` writes a **valid** compressed qcow1
image but **exits 1 with empty stderr**, on every qemu version
spot-checked — a real qemu quirk on the *output* side (instar does
not write qcow, so this never affects instar's own behaviour
directly, only the testdata fixture generator that has to create the
`qcow1-compressed` fixture using qemu-img). Separately, oslo.utils
(git master) detects qcow1 as `"qcow2"` purely by magic — it never
consults the version field, matching instar's own pre-fix bug almost
exactly — with the *virtual size* agreeing regardless (the `size` u64
field sits at the same offset 24 in both formats' headers), and
`safety_check()` raises `SafetyCheckFailed` since there is no
`get_inspector('qcow')`.

#### Why This Matters

Both are worth recording so a future differential-fuzz or baseline
regeneration doesn't misread rc=1 or oslo's qcow2 report as a new
instar regression.

#### instar Behavior

**Fixture generation and differential fuzzing tolerate rc 0/1** for
`qemu-img convert -c -O qcow` and verify the output independently
(roundtrip md5 / re-read), rather than gating on the exit code.
**oslo cross-validation** records `KNOWN_FORMAT_DIVERGENCES` entries
(`'qcow'`, `'qcow2'`) for every safe QCOW1 fixture and handles the
`SafetyCheckFailed` exception per the existing test flow, with no
`KNOWN_VSIZE_DIVERGENCES` entry needed for the safe fixtures (only
`qcow1-odd-size` diverges on vsize, per the odd-size section above)
— confirmed live against real oslo.utils.
