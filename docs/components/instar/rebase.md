# `instar rebase` — change an overlay's backing-file reference

`instar rebase` changes the backing-file pointer recorded in an
overlay image and, in safe mode, copies divergent clusters from
the old backing chain into the overlay so the post-rebase result
is content-equivalent to the pre-rebase result. It is the safe,
sandboxed equivalent of `qemu-img rebase`, with byte-equivalent
post-rebase `qemu-img info --output=json` output for qcow2
across every qemu-img version 6.0.0 through 10.2.0.

Both modes run the `rebase.bin` guest in the KVM sandbox. The
host opens the overlay as the output device (RW), the old
backing chain as input slots [0..N), and (in safe mode) the
new backing chain as input slots [N..M). The guest reads the
overlay's header, plans the metadata mutation, and applies the
patches via virtio-block.

## Synopsis

```
instar rebase [OPTIONS] -b BACKING FILENAME
```

Common options:

```
  -f, --format <FMT>           qcow2 | vmdk
                               Default: auto-detect from the
                               existing file's magic bytes
  -b, --backing <BACKING>      Required. New backing file path,
                               or empty string ("") to detach.
  -F, --backing-format <FMT>   qcow2 | vmdk | raw. Optional.
                               The guest probes the new backing
                               either way; this is what gets
                               recorded in the overlay.
  -u, --backing-unsafe         Unsafe (metadata-only) rebase.
                               Trusts the caller that the new
                               backing has the same content as
                               the old; no chain comparison, no
                               data copy.
  -q, --quiet                  Suppress the success line.
                               Errors still go to stderr.
      --output <FORMAT>        human (default) | json
```

The full flag surface is reported by `instar rebase --help`.

## Mode grammar

The rebase planner runs in one of two modes:

| Mode             | Trigger             | What it does                                                                                                  |
|------------------|---------------------|---------------------------------------------------------------------------------------------------------------|
| Unsafe (`-u`)    | `-u` flag           | Rewrites only the backing-file pointer in the overlay's header. No chain comparison, no cluster copying.       |
| Safe (default)   | absence of `-u`     | Walks the old and new backing chains, copies clusters whose content differs into the overlay, then rewrites the backing pointer. |

Detach is encoded as `-b ""` — the overlay's backing pointer
is zeroed, and the overlay becomes standalone. Detach is valid
in either mode and is essentially equivalent to "rebase to no
backing"; unsafe-mode detach is instant, safe-mode detach
flattens every cluster the old chain provided.

## Target formats

| Format                  | Unsafe (`-u`) | Safe (default) | Notes                                            |
|-------------------------|---------------|----------------|--------------------------------------------------|
| qcow2                   | ✓             | ✓              | v2 and v3; refcount_bits=16 only                 |
| vmdk monolithicSparse   | ✓             | reject         | Safe mode is a planner gap (Future work)         |
| Other formats           | reject        | reject         | qemu-img also rejects                            |

For qcow2, the post-rebase `qemu-img info --output=json` matches
`qemu-img rebase` byte-for-byte across every shipped qemu-img
version (verified by the cross-version baseline matrix in
`instar-testdata/expected-outputs/rebase-info-json/` and
exercised by
`tests/test_rebase.py:TestRebaseBaselineMatrix`). For vmdk —
which `qemu-img rebase` rejects on every shipped version — see
[qemu-img 6.0.0 to 10.2.0 cannot rebase vmdk / vhd / vhdx](#qemu-img-600-to-1020-cannot-rebase-vmdk--vhd--vhdx).

## Output format

Human (default):

```
Image rebased.
```

(matches `qemu-img rebase` byte-for-byte; the string is
trailing-newline-terminated.) When `-b ""` is
supplied:

```
Image detached.
```

JSON (`--output=json`, non-detach):

```json
{
  "overlay": "/path/to/disk.qcow2",
  "overlay_format": "qcow2",
  "mode": "unsafe",
  "clusters_copied": 0,
  "bytes_copied": 0,
  "new_backing": "next.qcow2"
}
```

Detach JSON drops `new_backing` and adds `"detached": true`.
`mode` is one of `"unsafe"` or `"safe"`. `-q` suppresses both
forms on success and prints only errors.

## `-u` (unsafe) semantics

Unsafe-mode rebase rewrites only the qcow2 `backing_file_offset`
and `backing_file_size` header fields (or the vmdk descriptor's
`parentFileNameHint=` line). No backing-chain content is read;
no overlay cluster data is touched. The caller is asserting
that the new backing is content-equivalent to the old backing,
so existing overlay clusters remain coherent against the new
chain without copying.

Use `-u` when:

- You renamed or moved the backing file but haven't changed
  its bytes.
- You're swapping in a backing image you know is bit-identical
  to the old one (e.g. a copy, a hardlink, a snapshot you took
  immediately after the original was finalised).

Avoid `-u` when:

- The new backing's data could legitimately differ from the
  old. The overlay's existing-data assumptions would be
  silently broken; reads through the rebased overlay would
  return stale or incorrect content.

Neither the overlay's current chain nor a new backing that is not
there yet has to be openable. `-u` reads no backing content, so it
discovers neither of those, and both of the shapes that follow from
that work, as they do under `qemu-img rebase -u`:

- the new backing does not exist yet (`instar rebase -u -F raw
  -b not-yet-there.raw overlay.qcow2`), which is what `-u` is
  for when an image is being staged;
- the overlay's *current* backing has been moved away, which is
  the other reason to reach for it.

A new backing that *does* exist is still discovered under `-u`,
because the format it records is taken from that discovery (see
below), so a new backing chain discovery refuses -- a format it does
not read, or a chain it will not walk -- still refuses the run where
`qemu-img rebase -u` would write the reference without opening it.

Without `-u` the new backing must exist, and the error says to
pass `-u` to skip that check.

## `-b` (new backing) semantics

`-b BACKING` is required (no implicit "current parent" — that's
commit's job). Relative paths resolve against the overlay's
parent directory at parse time, matching qemu-img's convention.
The path is stored in the qcow2 header (or the vmdk descriptor)
verbatim — instar does not canonicalise to absolute paths.

Detach is signalled by `-b ""`. The backing pointer is zeroed
and the overlay becomes standalone.

A reference written in Windows convention is refused rather
than recorded: `C:\images\base.qcow2`, `C:/images/base.qcow2`,
the drive-relative `C:base.qcow2` and `\\server\share\base.qcow2`
all name no file on a POSIX host, and chain discovery refuses such a
reference when it reads one back, so recording one would author an
image whose chain neither instar nor `qemu-img` can walk.
`qemu-img` writes it and leaves the failure to whoever opens the
image next; instar is deliberately the stricter of the two here.
`create -b` refuses the same spellings. A POSIX file genuinely named
`c:base.qcow2` is referenced as `./c:base.qcow2`, which the classifier
does not match.

A qcow2 overlay also records its backing's *format*, in a header
extension, and a reader trusts that field over probing the file. So
a rebase that changes format rewrites it: without `-F`, to the
format chain discovery found for the new backing; with `-F`, to
what `-F` says. `-u` is no exception while the new backing is
there -- it is still opened to discover its format, so `rebase -u
-b new.raw` records `raw` with no `-F` given. A `-u` naming a
backing file that does not exist yet has nothing to discover, so
it records what `-F` says, or no format at all. A v2
(`compat=0.10`) overlay is no exception either: qemu writes the
record into v2 headers too, at offset 72, and rebase finds and
rewrites it there. The record is
looked for in the overlay's first sector, where qemu and instar
always put it; one a third-party writer placed further out is left
as it was.

The name written is the driver's, as `qemu-img rebase -F <driver>`
would write it, for every format discovery identifies: `vpc` for
VHD, `vmdk` for a VMDK descriptor or a VMDK3 image as well as a
VMDK4 one, `qcow` for qcow version 1, `vdi`, and so on; an ISO is
`raw`, since qemu has no ISO driver. `-F` spells only `qcow2`,
`vmdk` and `raw`, so the rest are reached without it -- `-u` in
particular accepts a backing in a format rebase cannot read, and
records it all the same. `create` writes the record from the same
table, so the two cannot come to spell a format differently.

The record is rewritten in place, at the width it already has.
Every driver name pads to the same 8 bytes except `parallels`,
which pads to 16, so a rebase that would change an overlay's record
between `parallels` and any other name is refused, in either mode,
with "the overlay's recorded backing format cannot be updated in
place", and the overlay is left untouched. Leaving the old name
behind instead would write an overlay that `qemu-img` refuses to
open. `qemu-img rebase` relays the header out and handles this.

An overlay that recorded no format keeps recording
none -- a reader then probes the backing file, as it did before --
because adding a record means relaying the extension chain out, and
that is the same deferred work as long-path relocation. A detach
leaves the record alone: there is no backing left for it to
describe.

## The old chain is resolved through the allowlist

Safe mode reads the overlay's current chain, so the recorded pointer to
its parent is a backing reference like any other and is validated
against `security.backing-path-allowlist` (`$IMAGE_DIR` by default) and
`security.max-chain-depth` from the
[configuration file](/components/instar/configuration/), exactly as `commit` and every
other chain operation validate one (see
[Chain discovery](/components/instar/chain-discovery/#path-validation)).

The default allowlist is the overlay's own directory, so an overlay in
`/vms/overlays/` recording `/vms/bases/base.qcow2` is refused by a safe
`instar rebase` unless the directory is added to the allowlist, keeping
`$IMAGE_DIR`:

```toml
[security]
backing-path-allowlist = ["$IMAGE_DIR", "/vms/bases"]
```

`-u` discovers none of the overlay's own parents, so neither setting
constrains the old chain there. They still apply to a new backing that
exists, whose own chain `-u` does discover (see
[`-u` (unsafe) semantics](#-u-unsafe-semantics)); a new backing that
does not exist yet has no chain to walk.

## Differencing images in the backing chain

`rebase` only accepts a qcow2 or vmdk overlay as the image being
rebased — any other format, VHD and VHDX included, is refused outright
(`rebase: format '<fmt>' does not support rebase (qcow2 and vmdk
only)`), so a differencing VHD or VHDX is never the file `rebase` is
asked to act on.

It can, however, sit further back in that overlay's own backing chain —
attached with `qemu-img rebase -u`, since `instar create -b` refuses a
differencing backing file directly. Detaching (`-b ""`) reads the whole
old chain and copies every sector the overlay does not already own into
it, so a differencing image behind the overlay is composed against its
own parent exactly as `convert`, `dd`, `compare` and `bench` compose one:
each sector comes from whichever image in the chain actually owns it.

If that differencing image's own chain has no parent to read, `rebase`
refuses the detach with the same typed message the other composing
operations use:

```
rebase: a differencing <VHD|VHDX> image in the chain rebase was given
has no parent behind it, so the sectors it leaves to its parent could
not be composed
```

## Known divergences from `qemu-img rebase`

This section records the measured parity findings and migration notes alongside the divergences.

### Unsafe (`-u`) is byte-equivalent across qemu-img versions

The post-rebase `qemu-img info --output=json` for `instar
rebase -u` matches `qemu-img rebase -u` byte-for-byte across
qemu-img 6.0.0 through 10.2.0 after the
`KNOWN_REBASE_DIVERGENCES` whitelist
(`tests/helpers/info_json.py`). Cross-version coverage:
`tests/test_rebase.py:TestRebaseBaselineMatrix`.

### qemu-img 6.0.0 to 10.2.0 cannot rebase vmdk / vhd / vhdx

`qemu-img rebase -f vpc|vmdk|vhdx ...` rejects with
`qemu-img: Could not change the backing file to '<path>': Operation
not supported`, in safe and unsafe mode alike. The wording is as
measured on 10.0.13; the refusal itself holds across 6.0.0 to 10.2.0
but its phrasing was not re-measured on the pinned matrix. instar rebase unsafe-mode supports vmdk
monolithicSparse; the
post-rebase descriptor records the new
`parentFileNameHint` via the cross-tool comparison in
`TestRebaseSuccessPaths` (the vmdk smoke in
`tests/test_rebase.py` plus the qemu-img info readback).

The cross-version baselines cover qcow2 only: there is nothing
to record for the instar-only targets. qemu-img rebase rejects
vmdk / vhd / vhdx with "Operation not supported" on every
shipped version, so there is no cross-tool diff to record for
those targets.

### Safe-mode rebase for vmdk is not yet supported

instar's safe-mode planner refuses vmdk with
`ERROR_UNSUPPORTED_FORMAT`; qemu-img refuses vmdk rebase
entirely (there is no upstream vmdk rebase at all). The vmdk
smoke tests use unsafe mode. Lifting the gap (cluster
comparison loop + descriptor rewrite atomicity for vmdk grain
tables) is tracked in the [Future work](#future-work) list.

### A Windows-convention `-b` is refused

`C:\images\base.qcow2`, `C:/images/base.qcow2` and
`\\server\share\base.qcow2` are refused before the overlay is
touched, where `qemu-img rebase` records them and leaves the
failure to whoever opens the image next. Deliberately stricter:
chain discovery refuses such a reference when it reads one back,
so recording it would author a chain neither tool can walk. See
[`-b` (new backing) semantics](#-b-new-backing-semantics);
`create -b` refuses the same spellings.

### Long-path relocation is rejected

If the new backing-file path is longer than the overlay's
existing slot (qcow2 `backing_file_size` field), instar
refuses with `ERROR_BACKING_PATH_TOO_LONG` (the planner's
in-place rewrite path is bounded by the existing slot size).
qemu-img silently relocates the path string to a fresh cluster and
updates the header offset. Lifting the gap (planner +
guest scratch budget for the appended path cluster) is
tracked in the [Future work](#future-work) list; until then,
keep the new backing path's length ≤ the overlay's
existing slot. The picker in the differential fuzzer matches the
backing-name length to the overlay's existing slot.

### Cross-cluster-size rebase is rejected

Safe-mode rebase requires the old and new backings to
share a cluster size (the new backing's qcow2 cluster size must
equal the overlay's). If they differ, instar refuses with
`ERROR_NEW_BACKING_INCOMPATIBLE`. qemu-img silently
succeeds but the resulting overlay has inconsistent
metadata; refusing it is tracked as future
hardening work. Use unsafe-mode rebase (`-u`) when the
caller knows the new backing's data is bit-identical to
the old.

### Safe-mode rebase copy-on-writes snapshot-bearing overlays

Since copy-on-write landed (issue #421 resolved),
safe-mode rebase (including safe-mode detach) of an overlay that
carries internal snapshots no longer refuses — it succeeds by
copying. Where the safe-mode allocator would previously
have mutated a snapshot-shared active L2 table in place and
under-counted refcounts (`refcount=1 reference=2` on the newly-allocated
clusters, enabling data loss via a later `snapshot -d`,
issue #421), it now COWs the shared L2 (copy `T → T'`,
repoint the L1, `rc(T')=1`, `rc(T)`−1) so no live cluster is
ever left with a refcount below its reference count. The shared
write path is documented in
[qcow2/qcow2-write-planner.md](/components/instar/qcow2/qcow2-write-planner/).

The load-bearing subtlety is the **snapshot-view semantic**,
matching qemu's contract exactly: `qemu-img rebase` covers
the **active view only** and leaves internal snapshots
untouched, so after the rebase a snapshot's unallocated
ranges silently **read through the NEW backing** rather than
staying at their pre-rebase content. instar reproduces that
read-through-new-backing semantic; the snapshot read-back
oracle asserts each snapshot resolves to qemu's result for
the same op, not to a frozen pre-rebase baseline. The proof
is qemu-parity — `qemu-img check` clean + active-view
`qemu-img compare`-identical to a qemu twin + the snapshot
read-back oracle — never image-byte identity (qemu's own COW
placement is nondeterministic at 512-byte clusters). See
`tests/test_rebase.py:TestRebaseSnapshotGate`,
`tests/test_cow_cross_version.py` and the cross-cutting
[Copy-on-write for snapshot-bearing qcow2
images](/components/instar/quirks/image-structure/#copy-on-write-for-snapshot-bearing-qcow2-images)
section.

Unsafe (`-u`) rebase is unchanged: it only rewrites the
header backing-pointer region, which is never
snapshot-shared, and stays parity-tested against qemu-img.

**Growth sizing (known limitation).** rebase's COW gates
refcount growth on `nb_snapshots > 0` and sizes it at
`2 × overlay_cluster_count` — coarser than commit's
allocated-cluster bound, because rebase writes into clusters
it does not own and cannot cheaply bound the allocation
ahead of the walk. The over-provisioned refblocks are
check-clean (they carry the #433 materialization fix), so
this is a sizing conservatism, not a correctness gap; a
tighter bound is recorded follow-up work.

### Overlays with extended L2 entries or unknown/compression feature bits are refused

Since rebase's migration onto `crates/qcow2-write`,
safe-mode rebase (including safe detach) refuses an overlay
whose header carries the extended-L2 incompatible bit, the
zstd compression-type bit, or any unknown
incompatible-features bit (`RebaseResult` error 15): ``the
overlay uses features instar rebase does not support
(extended L2 entries, or unknown/compression feature bits).
Use -u for a metadata-only rebase or fall back to `qemu-img
rebase` ``. qemu-img builds with the matching feature support
proceed.

The extended-L2 half is a live-defect fix: previously
the safe-mode walk misread the 16-byte extended-L2 entries
as 8-byte classic entries and silently corrupted the
overlay's virtual content — exit 0, damage visible only on
read-back (issue
[#431](https://github.com/shakenfist/instar/issues/431)). The
zstd/unknown-bit half is spec-mandated (the qcow2 spec
requires refusing unknown incompatible bits) and is a
narrowing: the zstd bit is inert when the image contains no
compressed clusters, so such images rebased correctly
previously and now refuse — the same posture as
commit's error 16. The refusal fires before any staging or
mutation; `-u` metadata-only rebase only rewrites
header/path bytes and stays allowed.

### Overlays with inconsistent metadata are refused

Safe-mode rebase refuses overlays whose metadata is
inconsistent as a write substrate (`RebaseResult` error
16): ``the overlay's metadata is inconsistent (refcounts,
table flags or layout); refusing to write into it. Run
`qemu-img check` on the overlay, or fall back to `qemu-img
rebase` ``. This covers a sparse (holed) refcount table,
reserved bits in refcount-table/L1/L2 entries, and
qcow2-write classification refusals (snapshot-shared or
refcount-inconsistent clusters on an image whose header
says it has no snapshots).

The sparse-refcount-table shape matters, exactly as it did
for commit's backing side
([#428](https://github.com/shakenfist/instar/issues/428)):
it is stock-producible (a discard history followed by
`qemu-img resize --shrink` frees all-zero refblocks below
still-populated ones), passes `qemu-img check` cleanly, and
previously rebase's staging compacted the nonzero table
entries and indexed them as if dense — silently writing
refcounts into the wrong refblocks (1092 check errors plus
32 leaked clusters at exit 0 in the probe that found it;
the overlay-side rebase sibling of #428; issue
[#430](https://github.com/shakenfist/instar/issues/430)). qemu-img
rebases the same shape check-clean. The
refusal fires at staging time, before any mutation, and is
byte-idempotent
(`tests/test_rebase.py:TestRebaseOverlayClassification`).

### Overlays whose backing-path slot is not where the format says it should be are refused

The header's `backing_file_offset` and `backing_file_size`
describe where the existing backing name is stored, and
rewriting the backing name in place writes to that slot. The
slot must lie wholly within the overlay's first cluster and
must start after the fixed header; a slot that runs past the
end of the first cluster or of the file, that overlaps the
header instar rewrites itself, or whose end overflows 64 bits
is refused with `ERROR_HEADER_MISMATCH` (issue #485) instead
of becoming a write at an offset the header picked. This is
the same rule qemu-img applies when opening an image, so no
image qemu-img will open is refused for this reason. A detach
is exempt, because it zeroes the header pointer without
writing to the slot at all.

### vmdk overlays whose descriptor slot lies outside the file are refused

The vmdk binary header's `desc_offset_sectors` /
`desc_size_sectors` say where the descriptor text lives, and a
rebase rewrites it in place. A slot that ends past the
overlay's end-of-file, or whose end overflows 64 bits, is
refused with `ERROR_HEADER_MISMATCH` — the vmdk counterpart of
the qcow2 rule above.

### Overlay staging capacity widened by the write-infrastructure migration

The migrated safe mode retires the stage-everything model
for existing L2 tables (and with it the growable L2 arena
and its count caps — the #422 hazard class of the arena
clobbering refblock staging is gone by construction).
Overlays whose populated-L2 count previously refused
`ERROR_SCRATCH_TOO_SMALL` at staging time — even when
nothing needed copying — now rebase: the probe exemplar
(cs=512, 64 MiB overlay, 512 populated L2 tables, identical
chains) refused previously and now succeeds check-clean
with qemu-img parity. The L2 window is
`min(256, 2 MiB / cluster_size)` slots with reachable (and
safe) eviction; refblock staging is byte-capacity-driven at
`min(2048, 3 MiB / cluster_size)` refblocks (formerly a
joint 4 MiB bump arena shared with L2 staging); the
refcount table stages as a bounded prefix (the planner
reads only the entries covering the staged refblocks), so
large-cluster refcount tables no longer bound the run. The
remaining ceiling is refcount exhaustion (`RebaseResult`
error 10 — v1 never appends new refblocks); retiring it
needs refcount growth, which is future work.

### Deep-allocation safe rebase refuses on refcount exhaustion instead of hanging

Issue #422's apparent 512-byte-cluster livelock was a guest
panic spinning in the panic handler (the staged-L2 lookup slice
went stale after arena growth; the growth arena could also
clobber the refblock staging regions). Safe-mode rebases
that allocate deeply no longer hang: staging was reordered so
the growable L2 arena can no longer clobber refblock staging
(the migration then retired the arena outright; see the
previous section), and shapes that exceed the
overlay's existing refcount-block capacity now terminate
promptly with `ERROR_REFCOUNT_EXHAUSTED`: ``the overlay's
refcount blocks are full; v1 doesn't append new ones. Fall back
to -u or use `qemu-img rebase` `` — qemu-img completes these (it
grows the refcount table; v1 never appends refblocks). Retiring
that capacity ceiling needs refcount growth, which is future
work. Note the exhaustion refusal is not
byte-idempotent (semantically-inert data clusters are written
before the guest refuses; the image stays check-clean); making
envelope refusals mutation-free is folded into the ordering
contract.

### Beyond-EOV tail bytes of copied clusters are zeros

When the old backing chain is LARGER than the overlay's
virtual size and the tail cluster diverges, safe-mode
rebase copies the tail cluster with bytes beyond
end-of-virtual-size zero-filled. Both the pre-migration instar
and `qemu-img rebase` instead carry the old chain's
beyond-EOV bytes into the overlay's raw file. Virtual
content is identical either way (bytes past EOV are not
virtual content, and no tool reads them back); this is the
one sanctioned raw-level divergence from the migration
proof (the only non-byte-identical
row in the 69-combo matrix, isolated to this shape by its
byte-identical plain-unaligned twin).

### Compressed chain members still refuse where qemu succeeds

A compressed cluster in an old-chain member surfaces
`ERROR_PARSE_FAILED` (error 12) mid-loop — the rebase
binary does not enable the decompress feature — where
`qemu-img rebase` succeeds. Pre-existing divergence,
unchanged by the migration (lifting it means
enabling decompression in the rebase binary, a size and
scope question tracked as future work). Compressed entries
in the OVERLAY itself are skipped, before and subsequently: the skip probe treats any non-zero L2 entry as
mapped.

### A chain member rebase cannot read is refused by its own reason

Safe mode reads the old and new chains through the
guest's chain reader, which serves qcow2, raw, VHD and VHDX
members; a chain holding any other format -- a VMDK backing
file, say, which `qemu-img rebase` reads -- is refused before
anything is read or written, with a message naming the formats
it can read. That includes an overlay with internal snapshots,
where a safe rebase grows the refcount structures before it
copies anything: the chain is checked first, so the refused
overlay is byte-for-byte what it was. It used to be refused inside the per-cluster reader,
which could only report that a read had failed, and that
surfaced as `ERROR_PARSE_FAILED`: "the overlay's header could
not be parsed", about an overlay that parses perfectly well.

### The chain reader honours the zero flag on classic L2 entries (fixed)

Historically `cluster_lookup`'s classic (non-extended-L2)
arm in `crates/qcow2` ignored bit 0 (`QCOW_OFLAG_ZERO`) of
v3 standard L2 entries, so a zero-flag cluster (e.g. from
`qemu-io write -z`) in a chain member read as fall-through
to the backing (`host_offset == 0`) or as stale data bytes
(`host_offset != 0`) instead of zeros — silent active-view
corruption. Blast radius: every consumer of the chain
reader — rebase, convert, compare and bench. Pre-existing
`crates/qcow2` defect
([#432](https://github.com/shakenfist/instar/issues/432)), found
while migrating rebase onto the shared write crate and deliberately
left out of that migration's scope.

**Fixed** separately, fix-first (the standalone read-path
fix landed before any COW work): `cluster_lookup` now
returns a dedicated `ClusterLookup::Zero` verdict whenever
bit 0 is set on a classic entry — for both `host_offset ==
0` and `host_offset != 0` — and `read_chain_virtual_cluster`
zero-fills that cluster without falling through to a backing
layer or reading the host offset. The map subcommand's
sibling classifier `classify_qcow2_l2_standard` was fixed in
the same change (see [qcow2 v3 standard-L2 `QCOW_OFLAG_ZERO`
honoured (fixed)](/components/instar/map/#qcow2-v3-standard-l2-qcow_oflag_zero-honoured-fixed)).
Differential matrices no longer need to
avoid `write -z` seeds.

### External-data-file qcow2 overlays are refused

Rebase refuses any overlay with the `INCOMPAT_EXTERNAL_DATA`
feature bit set; that's the qcow2 v3 external data file
feature, which is incompatible with backing chains.
qemu-img refuses for the same reason.

### LUKS-encrypted overlays / backings are refused

Lifting the gap depends on the matching LUKS plumbing
on the convert side, which is future work.

### `--object OBJDEF` and `--image-opts` are not implemented

Rejected at the host CLI surface; the
qemu-img features they unlock require complex
plumbing not in scope for v1.

## Future work

For the per-format rebase planners, see
[`src/crates/rebase/src/lib.rs`](https://github.com/shakenfist/instar/blob/develop/src/crates/rebase/src/lib.rs)
(`plan_rebase_qcow2`, `plan_rebase_vmdk`). For the divergence
whitelist applied during cross-version baseline comparison, see
[`tests/helpers/info_json.py`](https://github.com/shakenfist/instar/blob/develop/tests/helpers/info_json.py).

Still to do:

- Long-path relocation in qcow2 unsafe-mode rebase (planner +
  guest scratch budget for the appended path cluster).
- Vmdk safe-mode rebase (planner gap; cluster comparison loop
  + descriptor rewrite atomicity).
- Cross-cluster-size rebase (planner gap; would need
  cluster-size adapters in the safe-mode allocator).
- `--object` / `--image-opts` for LUKS-wrapped overlays
  (depends on convert-side LUKS plumbing).
- Targeted seed corpus for `fuzz_rebase_planners` and
  `fuzz_commit_planners`. Both decode a structured header,
  so neither is seeded by `scripts/extract-fuzz-corpus.py`,
  which seeds the format parsers from whole images; a
  planner seed is a header triple rather than an image, and
  would need a builder of its own alongside that script's
  `extract_snapshot_parse_seed` and
  `extract_vhd_parent_seed`.
- Lifting the 1 MiB cluster-size cap on safe mode (the
  per-side compare buffers are 1 MiB; larger cluster sizes
  surface `ERROR_SCRATCH_TOO_SMALL`). The migration
  onto `crates/qcow2-write` retired the old allocator's
  staging-count refusals, so this cap is the remaining
  scratch bound.

## Examples

Unsafe rebase to a new backing in the same directory:

```
instar rebase -u -b new-backing.qcow2 disk.qcow2
```

Safe rebase to a new backing of the same virtual size:

```
instar rebase -b new-backing.qcow2 -F qcow2 disk.qcow2
```

Detach the overlay (zero its backing pointer):

```
instar rebase -u -b "" disk.qcow2
```

JSON output for scripting:

```
instar rebase -u -b new-backing.qcow2 --output=json disk.qcow2
```

Auto-detect the overlay format from the file's magic bytes:

```
instar rebase -u -b new-backing.qcow2 disk.qcow2
```
