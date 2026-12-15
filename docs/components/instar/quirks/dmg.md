# qemu-img quirks: DMG

How instar's read path for Apple DMG (UDIF) images compares with
qemu-img's. Part of [qemu-img quirks](/components/instar/quirks/).

## DMG convert-from (read path)

DMG (Apple UDIF) was graduated from detect + info only to a full read
format for convert, compare, dd, and bench, via a new
`src/crates/dmg/` parser crate wired into the qcow2 crate's chain
reader (the same pattern VDI, Parallels, and QCOW1 use). It is the
only one of those read paths whose error model *inverts* the others'
zero-fill posture.

### EIO Parity: DMG Reads ERROR Where Every Other Format Zero-Fills

**Classification: Safe Quirk** (a deliberate posture inversion, not
an inconsistency — matches qemu exactly)

#### Observed Behavior

Every prior read-only format ([VDI](/components/instar/quirks/vdi/), Parallels,
QCOW1) treats an unallocated or past-EOF region as **zero-fill**: a
block-map miss, a discarded entry, or a read that lands past the
declared capacity all resolve to zeros, matching qemu. DMG is the
opposite. qemu's `block/dmg.c` binary-searches a sector into its
chunk table and, when no chunk covers it, **fails the read** rather
than returning zeros — and the same applies to a raw chunk whose
bytes lie past EOF (a short `pread` becomes an I/O error) and to
truncated compressed data. This covers three distinct gap shapes:
a between-chunk hole in the mish table, a chunk dropped at open
(an unsupported codec, in qemu's build — see below), and the
tail of the virtual disk beyond mish coverage when the koly
trailer's `SectorCount` exceeds it (see the koly-wins section
below). All three are read ERRORS on real qemu, verified across
the static/host qemu-img matrix.

#### Why This Matters

Reusing the VDI/Parallels/QCOW1 arms' zero-fill shape for DMG would
have been a **silent data-integrity divergence from qemu**, not a
harmless simplification: a caller comparing instar's converted
output against `qemu-img convert` would see instar quietly
synthesise zeros for guest sectors that qemu-img explicitly refuses
to produce at all. Because DMG's chunk table is attacker-shaped
input (a plist string-scan and a lenient base64 decoder — see
below), an image can trivially manufacture gaps.

#### instar Behavior

**Always, and prominently commented in the reader arm**, because it
inverts every other format's posture: a sector covered by
no chunk (gap, dropped/refused chunk, or the koly-wins tail), a raw
span whose bytes are unavailable (past EOF or truncated), or a zlib
span with truncated compressed data all make the reader return
`false` — the same clean-failure signal QCOW1's truncated-table
corner uses, propagated up through `convert`/`compare`/`dd`/`bench`
as a non-zero exit — never zeros. Overlapping chunks are **not**
treated as an error: qemu's binary search deterministically resolves
to whichever chunk the search lands on first, and instar's sorted-
table walk matches that behaviour exactly (no shipped fixture
exercises an overlap; it is a recorded corner, matching the
established policy on the sibling quirks pages for un-fixtured
adversarial shapes). Pinned by the `dmg-gap` fixture: `info`
succeeds on both instar and qemu at virtual size 8192 bytes (a koly
`SectorCount` of 16 against 8 sectors of real mish coverage), while
`convert`/`dd` FAIL cleanly on **both** sides — qemu with an I/O
error on the uncovered tail, instar with its own clean gap refusal —
an error-parity fixture, deliberately never a byte-parity one.

### The qemu Zero-Chunk NULL-Deref Crash — instar Refuses Cleanly Instead

**Classification: closes what would otherwise be an Unsafe Quirk**
(instar does not mirror qemu's crash; a candidate upstream report)

#### Observed Behavior

An image with a structurally valid koly trailer but **zero parsed
chunks** — a corrupted mish magic inside an otherwise well-formed
`<data>` block, a base64 blob that decodes to garbage, or a plist
with no `<data>` blocks at all — makes qemu's `dmg_open` build an
empty `sectors[]` table. `info` never touches this table and
succeeds normally (rc 0), but **any read dereferences the NULL
table pointer and SIGSEGVs**, verified universal: static qemu-img
6.0.0, static 10.2.0, and host 10.0.11 all crash with rc 139 on
`convert`. This is distinct from a simpler-looking case that is
**not** the crash: `dmg-no-chunk-table` (both `RsrcForkLength` and
`XMLLength` are zero, so qemu has no chunk-table *source* at all)
never reaches table-build and fails with a clean `EINVAL` at open on
every version — qemu's ordinary, non-crashing refusal path. The
actual crash requires a *source* that parses successfully down to
zero chunks, which is shipped as the dedicated `dmg-empty-table`
fixture (a well-formed
XML plist whose single `<data>` block decodes with a corrupted mish
magic).

#### Why This Matters

instar's sandboxed guest reads untrusted disk images by design; a
crash-on-read defect in the reference tool is exactly the class of
input instar's KVM isolation exists to survive without imitating.
Mirroring qemu's crash would have been actively worse than refusing
cleanly — a caller feeding instar a `dmg-empty-table`-shaped image
should get a clean non-zero exit, not a segfault.

#### instar Behavior

**Always**: `DmgState::init` refuses at reader init the moment the
assembled chunk table has zero entries (`DmgRefusal::EmptyChunkTable`
in `src/crates/dmg/src/lib.rs`), before any read is attempted —
convert/compare/dd/bench all fail cleanly and immediately, with no
crash on any input. Pinned by `dmg-empty-table` (`skip_qemu_img`,
since qemu crashes on convert and no baseline can exist) and kept
distinct in the manifest and in `test_adversarial.py` from
`dmg-no-chunk-table`'s ordinary EINVAL shape. The qemu NULL-deref
itself has not been reported upstream; `dmg-empty-table` is the
reproducer to send if it ever is.

### Bounded-Memory Capacity Caps: A Documented Divergence from qemu's Larger Legal Range

**Classification: Safe Quirk**

#### Observed Behavior

qemu's own per-chunk limits allow a compressed chunk up to 64 MiB
(`DMG_LENGTHS_MAX`) and an uncompressed span up to 64 MiB
(`DMG_SECTORCOUNTS_MAX`, 131072 sectors; zero/ignore chunks are
exempt from this cap). instar's guest sandbox has a fixed, much
smaller scratch budget, so those qemu-legal sizes cannot always be
staged. instar layers its own, smaller, typed caps distinct from
qemu's: the staged plist/resource-fork region is capped at 1 MiB
(real plists are KBs; qemu's own cap is 16 MiB), the chunk table at
32768 entries (~1 MiB of scratch, covering ~32 GiB of default
1 MiB-chunk UDZO output), and per-chunk staging at 4096 sectors
(2 MiB) for the uncompressed side. hdiutil's default UDZO chunk size
is 1 MiB, so real-world images fit with 2x headroom.

#### Why This Matters

A chunk that is entirely legal under qemu's own rules can still
exceed instar's staging budget — a genuine, unavoidable capacity
divergence rather than a bug, and one that needed an explicit
fixture so it reads as "documented" rather than "silently wrong."

#### instar Behavior

**Always**: a chunk whose `comp_len` or `sector_count` fits under
qemu's own limits but exceeds instar's smaller staging caps gets a
typed refusal (`dmg: chunk exceeds staging cap`) distinct from both
qemu's own cap-refusal messages and instar's codec refusals. Pinned
by `dmg-overcap-chunk` (one zlib chunk, `sector_count` 8192 = 4 MiB
uncompressed — under qemu's 131072-sector cap but over instar's
4096-sector cap): **qemu converts it fine on every version** (md5
`dd8d16c0893059dd98d1a3bf1f8675bd`), while instar refuses typed —
`skip_qemu_img` in the manifest, with an explicit divergence note.
Separately, `dmg-chunk-len-over` (comp_len 64 MiB + 1) and
`dmg-sc-over` (sector_count 131073) exceed *qemu's own* limits and
are refused by both tools — qemu at open with the exact recorded
strings ("length 67108865 for chunk 0 is larger than max
(67108864)"; "sector count 131073 for chunk 0 is larger than max
(131072)"), instar at reader init with its own typed message; these
two are ordinary cross-tool refusal parity, not a capacity
divergence.

### Codec Support: Typed Refusals vs qemu's Build-Dependent Bzip2/lzfse/ADC

**Classification: Safe Quirk** (a deliberate scope decision — no
single qemu parity target exists for these codecs anyway)

#### Observed Behavior

DMG chunk codec support is compile-flag dependent across the qemu-img
matrix: bzip2 (UDBZ, `0x80000006`) decodes only on static 6.0.0 and
host 10.0.11; every other static build in the matrix (8.2.0, 10.2.0,
...) lacks the module, opens with a "dmg-bzip2 module is missing"
warning (from 7.2.0 on; 6.0.0 emits none), and the chunk is dropped
from the table, producing a gap that reads EIO. lzfse (ULFO,
`0x80000007`) has no working module anywhere in the tested matrix —
always dropped, always EIO. ADC (`0x80000004`) is enum-named in
qemu's source but **never implemented** by any qemu version — always
dropped, always EIO, with a generic "unknown type 80000004" warning
from 7.2.0 on. zstd (`0x80000008`) and any other unrecognised type
code follow the same drop-then-EIO shape.

#### Why This Matters

Because qemu's own codec support is build-dependent, there is no
single "qemu converts this" oracle to byte-match for bzip2/lzfse/ADC
chunks — implementing decode support for any of them would still
diverge from *some* qemu build in the matrix. The plan's chosen scope
(zero/raw/ignore/zlib only, with typed refusals for the rest) sidesteps
that by making the divergence explicit and self-describing rather than
mimicking one arbitrary qemu build's behaviour.

#### instar Behavior

**Always**: an unsupported or unknown chunk type gets a typed refusal
at reader init naming the exact code (`dmg: unsupported chunk codec
0x80000006` for bzip2, `0x80000007` for lzfse, `0x80000004` for ADC,
and so on for any other unrecognised code), rather than qemu's
drop-then-gap-then-EIO shape. Comment (`0x7ffffffe`) and terminator
(`0xffffffff`) entries are still dropped silently, matching qemu.
Pinned by `dmg-codec-bzip2`, `dmg-codec-lzfse`, and `dmg-codec-adc`
(all `skip_qemu_img`, with the per-version build-dependence recorded
honestly in each fixture's manifest description rather than
asserting one qemu build as the oracle). bzip2/lzfse/ADC decode
support is recorded as future work.

### Chunk-Table Source: Both the XML-Plist and the Old Resource-Fork Paths, with Lenient (glib-Parity) Base64

**Classification: Safe Quirk**

#### Observed Behavior

qemu supports chunk-table discovery from **either** of two koly-
referenced regions: the modern XML plist (`XMLOffset`/`XMLLength`)
or the older Mac OS resource fork
(`RsrcForkOffset`/`RsrcForkLength`) — path selection is
`RsrcForkLength != 0` first, else `XMLLength != 0`, else `EINVAL`.
Plist parsing is **not** real XML parsing: qemu `strstr`s every
`<data>…</data>` span and base64-decodes each block with glib's
**lenient** decoder, which silently skips invalid characters rather
than erroring; the only well-formedness requirement is a matching
`</data>` — no `<key>blkx</key>` or plist schema validation at all. A
decoded block is accepted as a mish table only if it carries the
mish magic and is at least 244 bytes (the 204-byte header plus one
40-byte entry); everything else — including a block whose base64 was
mostly garbage — is silently ignored, not an error.

#### Why This Matters

Real-world DMGs from both eras exist, so read parity requires
supporting both table sources, not just the modern one. The lenient
base64 semantics matter for parity on real (and adversarial) images:
a strict base64 decoder would reject blocks qemu accepts, and would
accept blocks (or reject them) differently than qemu on hand-crafted
adversarial input — mismatching qemu's actual attack surface.

#### instar Behavior

**Always**: `src/crates/dmg/` implements both chunk-table paths —
the XML-plist `<data>` string scan plus a byte-for-byte port of
glib's lenient base64 (invalid characters skipped, never erroring;
a missing `</data>` is the one case that is "malformed XML" and
refused), and the older resource-fork walk (`u32 rsrc_data_offset`,
`u32 count`, then `[u32 size][mish]` resources). Pinned by
`dmg-rsrc-fork` (the resource-fork path, no XML) alongside
`dmg-simple`/`dmg-mixed`/`dmg-multipart` (the XML-plist path) — all
four are byte-parity convert fixtures.

### koly `SectorCount` Always Wins for Virtual Size

**Classification: Safe Quirk**

#### Observed Behavior

The koly trailer's `SectorCount` field is the sole source of the
reported and converted virtual size — the mish chunk table's actual
sector coverage is irrelevant to sizing. When `SectorCount` exceeds
what the assembled chunk table covers, the uncovered tail is not
truncated or resized away; it becomes exactly the gap shape the EIO
Parity section above describes, read as an error rather than
silently shrinking the disk to the mish-covered extent.

#### Why This Matters

A reader that derived virtual size from mish coverage instead of the
trailer would silently under-report DMGs whose SectorCount is
legitimately larger than any single mish block's range (e.g. a
disk with declared-but-unwritten trailing space) — a data-shape
divergence from qemu, not just a sizing cosmetic.

#### instar Behavior

**Always**: virtual size is `SectorCount * 512`, computed from the
koly trailer alone (reusing the shared trailer helpers), with
no cross-check against mish coverage at size-computation time. Pinned
by `dmg-gap`, which deliberately declares a SectorCount larger than
its single mish block's coverage: `info` reports the trailer-derived
8192-byte virtual size successfully on both tools, while `convert`
fails on the uncovered tail on both tools (see the EIO Parity section
above).

### Probe Divergence Extended to convert: The Extensionless-DMG Divergence

**Classification: Safe Quirk** (extends the detection
divergence into a real convert-time behavioural difference)

#### Observed Behavior

It is recorded in detection.md that qemu-img's DMG probe is almost
entirely `.dmg`-filename-extension based, while instar detects DMG
by content (the koly-trailer scan) regardless of filename (see
[DMG Detection: Content-Based Trailer Probing vs qemu's Filename
Extension](/components/instar/quirks/detection/#dmg-detection-content-based-trailer-probing-vs-qemus-filename-extension)). Previously, this divergence was purely a
detection-report difference, since convert/compare/dd refused all
detected-but-unsupported formats via the #444 gate either way. Now
that DMG has a real read path, the divergence has a real behavioural
consequence: a copy of a valid DMG renamed without its `.dmg` suffix
is a **different converted output** on the two tools. Under qemu-img
(no `-f` given), the missing extension makes the probe fall through
to raw, and `convert` emits the container's raw bytes — koly
trailer, XML plist, and all — as if it were the virtual disk.
Under instar, the koly-trailer scan still finds the trailer
regardless of filename, so `convert` emits the real, decoded guest
disk content.

#### Why This Matters

This is the sharpest illustration in all of the DMG work of *why*
instar's detection charter is content-based rather than extension-
based, for the reason given above — an extension is not a
security-relevant signal, and two tools disagreeing about what a
byte-identical file actually *is* is exactly the class of ambiguity
a sandboxed converter should resolve in the more conservative
direction (treating it as the format its content proves it to be).

#### instar Behavior

**Always, pinned by a dedicated test**
(`test_convert_dmg_extensionless_divergence`): both behaviours are
recorded, not just instar's — the test copies `dmg-simple` to an
extensionless filename, runs `qemu-img convert` with no `-f` (raw
pass-through of the 11776-byte container) and `instar convert` (the
real 4 MiB decoded disk), and asserts both succeed with their
respective, deliberately different outputs. No flag makes instar
adopt qemu's extension probe for DMG, consistent with the
decision (OQ2) that `--unsafe-quirks` does not touch DMG detection.

### `check` Names the Format "(raw)", Not "(dmg)"

**Classification: Safe Quirk**

#### Observed Behavior

Unlike VDI, Parallels, and QCOW1 — whose `check` refusal message
names the real format (`"(vdi)"`, `"(parallels)"`, `"(qcow)"`) because
those formats are header-detected at offset 0, which *is* wired into
`detect_format_from_header` — `check`'s own format dispatch has no
DMG arm and never runs the koly-trailer probe (that probe lives only
in the `info` op's guest chain, as established). So
`instar check` on a DMG image sees the UDIF container as `Raw` and
refuses with `This image format (raw) does not support checks`,
exit 63 — a message naming the *wrong* format, unlike every other
graduated format.

#### Why This Matters

This looks like a defect at first glance (the exit code and general
"not supported" shape are right, but the parenthetical names raw
instead of dmg), except that qemu-img's own `check` on the exact
same DMG **also** exits 63 with "does not support checks" — so the
exit-code and refusal-class parity is genuine; only the specific
wording differs, and qemu's message happens to omit a format name
entirely. Chasing exact wording here would require wiring the koly
probe into `check`'s dispatch for a cosmetic message-text gain with
no functional difference, which was out of scope (see
the [retained pass-through](/components/instar/quirks/detection/#dmg-pass-through-as-raw-in-the-in-place-ops-accepted-behaviour) entry).

#### instar Behavior

**Unchanged, pinned by `TestCheckDmgRefusal`**: `check` on a DMG
image (with or without `--output json`) exits 63 with `This image
format (raw) does not support checks` — genuine rc parity with
qemu-img's own dmg-check refusal, with only the named format
differing, a documented consequence of `check` not being a
chain-discovery consumer (see the
[retained pass-through](/components/instar/quirks/detection/#dmg-pass-through-as-raw-in-the-in-place-ops-accepted-behaviour)
entry, which covers `check` alongside `map`/`measure`/
`resize`). Real DMG check support is future work.

### `dmg-sectorcount-negative`: A Pre-Existing Unknown-Format Pass-Through, Now Pinned

**Classification: Safe Quirk** (a pre-existing, deliberately
exempted corner, newly pinned rather than newly introduced)

#### Observed Behavior

A koly trailer whose `SectorCount` has its top bit set (a negative
value when read signed) makes the shared trailer helper's detection
collapse to `unknown` rather than `dmg` — `dmg_sector_count` treats a
negative total as "not a DMG after all," so `discover_backing_chain`
never routes this image through the DMG reader at all. Because
`unknown`/raw-shaped detections are the deliberate exemption the
issue-#444 gate already carves out (see [Detect-Only Format Refusal
in convert / compare / dd (#444)](/components/instar/quirks/detection/#detect-only-format-refusal-in-convert--compare--dd-444)), `dmg-sectorcount-negative`
passes straight through as a raw read of its small container — no
gate refusal, no DMG reader involvement at all.

#### Why This Matters

This behaviour predates the DMG read work (the detection collapse is original
logic), but the graduation of DMG to a real read format makes
it worth pinning explicitly: without a test, a future change to the
#444 gate or the DMG reader's init path could accidentally start
routing this fixture through the DMG reader (which would then need
its own opinion about a negative SectorCount) without anyone
noticing the behavioural change.

#### instar Behavior

**Unchanged, newly pinned**: `dmg-sectorcount-negative` reads as raw
pass-through on both `convert` and `dd` — the unknown-format
exemption applies exactly as it does for any other raw-shaped
detection, with no DMG-specific code path ever entered. `info` still
reports whatever the trailer helper's `unknown`-collapsed view
produces (unchanged). This is treated as an accepted,
pre-existing corner of the #444 gate's design, not a DMG-reader defect.

### Typed Refusal Strings Are Guest-Side Debug Output, Not the User-Facing Failure

**Classification: Safe Quirk** (consistent with the VDI-era
precedent for adversarial pins)

#### Observed Behavior

Every DMG-specific refusal string this section describes (e.g.
`dmg: unsupported chunk codec 0x80000006`, `dmg: chunk exceeds
staging cap`, `dmg: empty chunk table`) is written via the guest's
debug-print channel at the point of refusal — it is diagnostic
output, not the message a caller actually receives. The user-facing
failure for every one of these fixtures is the generic "convert
operation failed" wrapper the host CLI already emits for any guest-
side refusal, regardless of the specific reason.

#### Why This Matters

This is the same shape already established for VDI's adversarial
pins: asserting on the specific debug string would couple tests to
an internal implementation detail that is not part of instar's
actual CLI contract, while asserting on rc + clean termination
matches what a real caller can observe and rely on.

#### instar Behavior

**Always, consistent across every DMG adversarial fixture**: the
typed guest-side strings are recorded as documentation in each
fixture's `expected_error` field in `tests/manifest.json` (so the
exact reason is discoverable and pinned at the source level), while
the adversarial test assertions themselves check rc and clean
termination — no hang, no crash, no partial output — per the
VDI-precedent posture, not string-matching the debug text.

### Scratch Design: Per-Device Slots, Any Chain Position, and Bit-63 Cache Keying

**Classification: Safe Quirk** (an implementation-detail note, not a
qemu-parity divergence)

#### Observed Behavior

Each DMG device in a chain gets a fixed `DMG_REQUIRED_SCRATCH`
(~3.25 MiB: a 1.25 MiB persistent chunk table plus a 2 MiB transient
plist/decode region) slot carved from the caller's reserved scratch
region. `convert` reuses its existing staging buffer for the
transient init suffix, so the net addition to convert's memory
layout is only the persistent 1.25 MiB table region, not the full
3.25 MiB. `compare` reserves two such slots (one per side of the
comparison, since either side may be a DMG). `bench` and `rebase`
only need the write-only overlay-scratch shape, since neither reads
two DMG sides at once. DMG has no backing-file field of its own — a
DMG image is always a chain-leaf — but the DMG *reader* itself is
usable at ANY position within a mixed-format chain, proven by a
`qcow2 -F dmg` overlay-over-DMG test whose converted output converges
byte-for-byte with qemu-img's own `-b ... -F dmg` chain. The
decompressed-chunk staging cache is keyed by the chunk's host file
offset with bit 63 OR'd in
(`cache_key = host_offset | (1u64 << 63)`) — safe because every real
file offset is well under 2^63, so tagging with the top bit yields a
key space that can never collide with the qcow2/vmdk staging cache's
own offset-keyed entries.

#### Why This Matters

This is purely an implementation note (no qemu-parity claim is being
made here), documented because it is a nontrivial memory-budget and
correctness design that a future consumer of the DMG reader (or support
for a further format) needs to understand before adding
another per-device scratch consumer to the same reserved region.

#### instar Behavior

**Internal to the reader arm, not user-visible**: the scratch layout
and bit-63 cache-keying scheme are implemented in
`src/crates/qcow2/src/lib.rs` (the chain-reader integration) and
`src/crates/dmg/src/lib.rs` (the parser crate itself), with the
convert memory-layout compile-time assertion
(`src/operations/convert/src/main.rs`) extended to account for the
new region. Binary size grew by roughly +9.5 KB per DMG-enabled
guest operation (convert now sits at roughly 41% of the 768 KB
per-operation cap, per `make check-binary-sizes`).
