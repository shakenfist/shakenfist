# `instar commit` — merge an overlay's data into its backing

`instar commit` merges every allocated cluster from an overlay
into its backing image, then zeroes the overlay's metadata so
the overlay reads as empty against the (now-updated) backing.
It is the safe, sandboxed equivalent of `qemu-img commit`, with
byte-equivalent post-commit `qemu-img info --output=json` output
for qcow2 across every qemu-img version 6.0.0 through 10.2.0.

The `commit.bin` guest runs in the KVM sandbox. The host opens
the **backing** as the output device (RW) and the **overlay**
as input slot 0 (RW, so the guest can run the overlay-clear
pass via `write_input_sector(0, ...)`). The backing's own
ancestor chain occupies input slots [1..N) read-only (v1
doesn't consult them, but the slots are populated for
forward compatibility).

## Synopsis

```
instar commit [OPTIONS] FILENAME
```

Common options:

```
  -f, --format <FMT>   qcow2 | vmdk
                       Default: auto-detect from the overlay's
                       magic bytes
  -b, --base <BASE>    Optional. Backing file to commit into.
                       When omitted, the host resolves the
                       overlay's recorded immediate parent.
                       v1 supports only the overlay's
                       immediate parent.
  -q, --quiet          Suppress the success line. Errors still
                       go to stderr.
      --output <FORMAT> human (default) | json
```

The full flag surface is reported by `instar commit --help`.

## `-b` resolution

When `-b BASE` is omitted (the common case), the host reads
the overlay's recorded backing-file pointer and uses that.
Relative paths in the recorded pointer resolve against the
overlay's parent directory.

The recorded pointer is image data, so it is validated against
`backing-path-allowlist` (`$IMAGE_DIR` by default) exactly as
every other chain operation validates a backing reference; see
[Chain discovery](/components/instar/chain-discovery/#path-validation). A
pointer outside the allowlist is refused before anything is
opened, with the same message whether or not the file it names
exists, so an overlay cannot choose which host file a commit
writes into.

Unlike a read, commit never substitutes a file of the same name
beside the overlay for a recorded absolute pointer that cannot be
used as written (see step 3 of
[path validation](/components/instar/chain-discovery/#path-validation)). That
file is only a namesake of the parent, and committing into it
would change an unrelated image, so instar refuses instead and
says to pass `-b BASE` naming the file to commit into.

When `-b BASE` is supplied, the host resolves it relative to
the overlay's parent directory and checks that it names the
overlay's recorded parent. A recorded pointer spelled exactly
as the supplied path, either as given or with its symlinks
resolved, and with no `..` in either, matches without the
pointer being looked at, so it need not be inside the
allowlist: the operator has named the file. Otherwise the
pointer is resolved through the allowlist as a read resolves
it, including the same-name fallback, since the file written is
the one `-b` names. If they don't match, instar refuses with
`commit through an intermediate layer is not yet supported (the
overlay's immediate parent is X)`, where `X` is the pointer as
the overlay records it — intermediate-image commit is deferred
to a future release (see Future work). If the recorded pointer
cannot be resolved, for example because it is outside the
allowlist and spelled differently from `-b`, instar refuses with
`the overlay's recorded parent 'X' could not be resolved`.

### Overlays whose parent is in another directory

The default allowlist is `$IMAGE_DIR`, the overlay's own
directory, so an overlay in `/vms/overlays/` recording
`/vms/bases/base.qcow2` is refused by `instar commit
/vms/overlays/top.qcow2`, which 0.3.0 and earlier committed
into. Either name the parent explicitly:

```shell
instar commit -b /vms/bases/base.qcow2 /vms/overlays/top.qcow2
```

or add the directory to the allowlist in the
[configuration file](/components/instar/configuration/), keeping `$IMAGE_DIR`:

```toml
[security]
backing-path-allowlist = ["$IMAGE_DIR", "/vms/bases"]
```

This matches `qemu-img commit`'s implicit `-b` behaviour and
makes the explicit-`-b` form a self-documenting safety
assertion.

## Target formats

| Format                  | Implicit `-b` | Explicit `-b`       | Notes                                                       |
|-------------------------|---------------|---------------------|-------------------------------------------------------------|
| qcow2 v2 / v3           | ✓             | ✓                   | refcount_bits=16 only; cluster sizes must match between overlay and backing |
| vmdk monolithicSparse   | reject (gap)  | ✓                   | Implicit `-b` blocked by info-vmdk-backing-file follow-up   |
| Other formats           | reject        | reject              | qemu-img also rejects                                       |

For qcow2, the post-commit `qemu-img info --output=json` for
both the overlay and the backing matches `qemu-img commit`
byte-for-byte across every shipped qemu-img version (verified
by the cross-version baseline matrix at
`instar-testdata/expected-outputs/commit-overlay-info-json/`
and `commit-backing-info-json/`, exercised by
`tests/test_commit.py:TestCommitBaselineMatrix`).

For vmdk, the implicit-`-b` resolution path is gated by a
pre-existing gap in the host info operation — it doesn't yet
expose vmdk monolithicSparse's `parentFileNameHint` via the
`backing_file` field. The host's `-b`-against-recorded-parent
check therefore refuses every vmdk commit without an
explicit `-b`. The smoke + matrix + round-trip vmdk
cases all pass an explicit `-b base.vmdk`; once the info-side
gap lifts, the implicit form will work too.

## Output format

Human (default):

```
Image committed.
```

(matches `qemu-img commit` byte-for-byte.) JSON
(`--output=json`):

```json
{
  "overlay": "/path/to/overlay.qcow2",
  "overlay_format": "qcow2",
  "backing": "/path/to/base.qcow2",
  "backing_format": "qcow2",
  "clusters_committed": 16,
  "bytes_committed": 1048576,
  "overlay_clusters_cleared": 16
}
```

`-q` suppresses both forms on success and prints only errors.

## Atomicity guarantees

The commit guest applies its mutations in a strict order so
that crash recovery is straightforward:

1. **Cluster data into the backing.** For every overlay
   cluster, the guest reads its bytes from the overlay
   (input slot 0), allocates a cluster on the backing if
   the backing doesn't already cover that range, and
   writes the data to the backing's allocated cluster.
2. **Backing metadata.** Once every cluster is written,
   the guest flushes the backing's dirty L2 tables, then
   the L1 table, then the refcount blocks (refcounts
   last, so a crash never leaves a referenced cluster
   with a stale refcount). After this point the backing's
   metadata fully reflects the merged content.
3. **Overlay-clear pass.** Last, the guest issues a batch
   of `write_input_sector(0, ...)` calls that zero the
   overlay's L2 entries and refcount-block entries for
   every committed cluster. This is observable as
   "the overlay reads as empty against the new backing".
   This pass is **skipped when the overlay itself carries
   internal snapshots** (zeroing shared active metadata in
   place would corrupt them — see Known divergences): the
   overlay is left byte-unchanged, its snapshots preserved,
   and the committed clusters read identically through the
   new backing.

A crash between steps 1 and 2 leaves the backing in a
state qemu-img check can repair (clusters allocated but
no L2 references — leaks, not corruption). A crash between
steps 2 and 3 leaves both files internally consistent and
correctly merged — the overlay still owns the committed
clusters in its L2 tables but reading through it returns
the same bytes the backing now has. Subsequent `instar
commit` invocations are idempotent: on the second
invocation every committed cluster has matching data on
both sides, so step 1 is a no-op, and the overlay-clear
pass completes.

This matches `qemu-img commit`'s all-or-nothing observable
behaviour.

## What a zero-flag overlay cluster commits

`QCOW_OFLAG_ZERO` means "this range reads as zeros", whatever host
offset the L2 entry carries, so committing such a cluster means
making the base read as zeros there. commit asks the shared
classifier what each overlay entry means rather than reading its
host offset:

| Overlay entry | Committed as |
|---|---|
| `Normal` | its host cluster's bytes |
| `ZeroPlain` (flag, no host offset) | a cluster of zeros |
| `ZeroAlloc` (flag plus a host offset) | a cluster of zeros; the entry's own host bytes are stale and are **not** copied |
| `UnallocatedPlain` | nothing: the range already reads through to the base |
| `Compressed` | refused (error 16) |

It used to decode the entries itself and never test the flag, which
got both zero shapes wrong: a zero-plain entry looked unallocated and
was skipped, leaving the base's superseded bytes in place, and a
zero-alloc entry's stale host cluster was copied in as if it were
data. Both exited 0 and left a base that `qemu-img compare` reported
as differing from qemu-img's result at offset 0 ([issue
#795](https://github.com/shakenfist/instar/issues/795)).

**One divergence survives this, deliberately.** qemu's commit
discards the base cluster and records a zero-flag entry, so the base
reads as zeros with nothing allocated for it. instar writes a cluster
of zeros, through the same write planner data goes through, so the
base reads as zeros with a cluster allocated. The content is
identical -- `qemu-img compare` is clean, which is what the tests
assert -- but `qemu-img map` reports `zero: true, data: false` for
qemu's result where instar reports `data: true`. Emitting a zero-flag
entry instead needs a write-zeroes (or discard) planner that
`crates/qcow2-write` does not have; commit's output is in any case
already documented as not matching qemu's allocation placement, since
its copy-on-write writes do not either.

The cost is one allocated base cluster per zero-flag overlay
cluster, against none for `qemu-img commit`, plus the write I/O to
zero each one. An overlay whose guest wrote a large `write -z -u`
range therefore commits as a fully-allocated base region: size the
base for the zeroed range, not for the bytes it holds.

## Known divergences from `qemu-img commit`

- **A zero-flag overlay cluster commits as an allocated cluster of
 zeros**, where qemu records a zero-flag entry with nothing
 allocated for it. Content-identical, visible in `qemu-img map` and
 in the base's size; see "What a zero-flag overlay cluster commits"
 above for why and what lifting it needs.
- **`-d` (drop overlay after commit) not yet supported.**
 qemu-img deletes the overlay file after a successful
 commit when `-d` is set. instar leaves the overlay in
 place (now zero-allocated and reading as empty against
 the new backing). The user can `rm` it manually.
- **`-p` (progress bar) not yet supported.** instar
 reports cluster counts in the JSON envelope but does
 not emit a live progress bar.
- **`-r` (rate limit) not yet supported.** Commits run
 at full I/O speed.
- **`-t` (cache mode) not yet supported.** instar's
 backing-store layer doesn't expose cache-mode knobs.
- **Intermediate-image commit not yet supported.** When
 `-b BASE` names a backing that's two or more layers
 below the overlay (e.g. `overlay → intermediate → base`,
 `-b base.qcow2`), instar refuses with a clear "commit
 through an intermediate layer is not yet supported"
 message. qemu-img walks the chain and merges every
 layer between the overlay and BASE into BASE. Lifting
 the gap requires the chain-walking helper from
 rebase's chain walk to be promoted to a shared crate.
- **vmdk implicit-`-b` blocked.** The host pre-check
 refuses every vmdk commit without explicit `-b`
 because the host info operation doesn't currently
 expose vmdk monolithicSparse's `parentFileNameHint`
 via `backing_file`. Tracked as
 [#1007](https://github.com/shakenfist/instar/issues/1007).
- **Snapshot-bearing images copy-on-write (backing
 snapshots preserved).** Since issues #420 and #423 were
 resolved, commit no longer refuses images with internal
 snapshots — it copies the shared clusters instead (the
 shared allocate-on-write and copy-on-write machinery is
 documented in
 [qcow2/qcow2-write-planner.md](/components/instar/qcow2/qcow2-write-planner/)).
 Where
 the per-cluster loop previously blind-overwrote a
 snapshot-shared backing cluster, commit now COWs it (copy
 `D → D'`, repoint the L2, `rc(D')=1`, `rc(D)`−1; the old
 cluster is never freed), so every pre-existing backing
 snapshot is preserved bit-identically — matching qemu,
 which COWs and preserves. When the **overlay** has
 internal snapshots the post-commit overlay-clear pass is
 skipped (zeroing shared active metadata in place was the
 #423 corruption): the overlay is left byte-unchanged with
 its snapshots preserved, and its active view stays
 `qemu-img compare`-identical to qemu. The correctness bar
 is qemu-parity (`qemu-img check` clean + active-view
 compare + a snapshot read-back oracle asserting each
 backing snapshot equals its pre-commit content), not
 image-byte identity. **Known limitation:** because the
 clear pass is skipped, a snapshot-bearing overlay is not
 byte-emptied the way a snapshot-free overlay is — the
 committed clusters stay mapped in the overlay's active L2
 (reading identically through the new backing) rather than
 zeroed. Full byte-emptying parity would need an
 overlay-side COW-clear primitive (recorded follow-up).
- **Backings with unknown or compression feature bits
 refused.** Since commit's migration onto
 `crates/qcow2-write`, a backing whose header carries the
 zstd compression-type bit or any unknown
 incompatible-features bit refuses (error 16): ``the
 backing file uses features instar commit does not
 support (unknown or compression feature bits). Fall
 back to `qemu-img commit` ``. Spec-mandated (commit
 previously proceeded illegally); fires before any
 staging or mutation. qemu-img builds with zstd support
 proceed on the zstd shape.
- **Backings with inconsistent metadata refused.** A
 sparse (holed) refcount table, reserved bits in
 refcount-table/L1/L2 entries, or snapshot-shared /
 refcount-inconsistent clusters on a header that claims
 no snapshots refuse (error 17): ``the backing file's
 metadata is inconsistent (refcounts, table flags or
 layout); refusing to write into it. Run `qemu-img
 check` on the backing, or fall back to `qemu-img
 commit` ``. The sparse-table refusal fires at staging
 time, before any mutation; previously that shape —
 stock-producible and check-clean — was silently
 corrupted (see docs/quirks.md). qemu-img proceeds
 check-clean on it.
- **External data files refused.** A qcow2 overlay or
 backing with the external-data-file feature refuses before
 any byte changes, and the message names the image that
 owns the data file: ``qcow2 overlays with the
 external-data-file feature cannot be committed`` (error 3)
 for the overlay, ``the backing file uses the qcow2
 external-data-file feature; instar cannot commit into it.
 Fall back to `qemu-img commit` `` (error 18) for the
 backing. qemu-img commits both shapes.
- **Compressed backing clusters refused.** A committed
 extent landing on a compressed backing L2 entry refuses
 with the existing `ERROR_UNSUPPORTED_FORMAT` (the code
 the overlay side has always used for compressed
 entries). qemu-img allocates a fresh uncompressed
 cluster instead; previously instar silently
 destroyed every stream packed in the shared host
 cluster (see docs/quirks.md).
- **Refcount exhaustion refused instead of grown.**
 Commits that need more free clusters than the backing's
 existing refcount blocks provide refuse (error 11);
 qemu-img grows the refcount table and completes. v1
 never appends refblocks; retiring the ceiling is the
 refcount-growth generalization, tracked as
 [#1004](https://github.com/shakenfist/instar/issues/1004).
 Backing staging
 capacity itself is byte-driven now:
 `min(2048, 3 MiB / cluster_size)` staged refblocks
 (formerly a flat 32) and a windowed backing-L2 model
 with no total-count refusal, so strictly more images
 reach a successful commit. Overlay-side staging caps
 are unchanged.
- **Cluster-size mismatch refused.** If the overlay and
 backing have different qcow2 cluster sizes, the host
 pre-check refuses with `commit between mismatched
 cluster sizes is not yet supported`. qemu-img silently
 succeeds but with limited efficiency. Lifting the gap
 needs the planner to support cluster-size adapters.
- **Cross-format commit refused.** qcow2 → qcow2 and
 vmdk → vmdk only. Cross-format commit (e.g. qcow2
 overlay onto a vmdk backing) is refused with
 `ERROR_UNSUPPORTED_FORMAT`. Lifting needs planner
 extensions plus a cluster-size translation layer.
- **`-f raw` overlays refused.** Raw files don't have
 a backing chain — there's nothing to commit. qemu-img
 refuses for the same reason; the error message is
 slightly different.
- **LUKS-encrypted overlays / backings refused.** Same
 reason as rebase; deferred to convert-side LUKS
 plumbing.
- **Large cluster sizes refused.** The commit guest
 binary's `OVERLAY_RT_LIMIT` and `BACKING_RT_LIMIT`
 scratch regions are sized at `MAX_SECTOR_SIZE`
 (64 KiB), so a single-cluster refcount table for any
 `cluster_size > 64 KiB` overflows the budget and
 returns `ERROR_SCRATCH_TOO_SMALL`. Lifting the bound
 is a master-plan TODO; the differential fuzzer picker
 caps `cluster_size` at 64 KiB to match.

## Future work

For the per-format commit planners, see
[`src/crates/commit/src/lib.rs`](https://github.com/shakenfist/instar/blob/develop/src/crates/commit/src/lib.rs)
(`plan_commit_qcow2`, `plan_commit_vmdk`). For the divergence
whitelist applied during cross-version baseline comparison, see
[`tests/helpers/info_json.py`](https://github.com/shakenfist/instar/blob/develop/tests/helpers/info_json.py).

Still to do:

- `-d` (drop overlay after commit). A post-success
 `std::fs::remove_file(overlay_path)` call in
 `run_commit`. Trivial when the command-line surface
 is extended.
- `-p` (progress reporting). Reuse the existing
 `send_progress` call-table function pointer; the guest
 binary calls it every N committed clusters; the host
 renders a progress bar.
- `-r` (rate limit). Wire a delay-between-writes knob
 into the guest's per-cluster loop.
- `-t` (cache mode). Backing-store layer needs to
 expose cache-mode knobs first.
- Intermediate-image commit. Needs rebase's chain-walking
 helper promoted to a shared crate plus planner extensions
 to merge through intermediates.
- Cross-format commit (qcow2 ↔ vmdk). Needs planner
 extensions plus the cluster-size mismatch resolution.
- Cluster-size-mismatch commit. Needs cluster-size
 adapters in the planner's per-cluster loop.
- Implicit-`-b` for vmdk. Needs the host info operation
 to surface vmdk monolithicSparse's
 `parentFileNameHint` via the `backing_file` field
 (tracked as
 [#1007](https://github.com/shakenfist/instar/issues/1007)).
- Tighter `OVERLAY_RT_LIMIT` / `BACKING_RT_LIMIT` so
 large-cluster-size overlays don't surface
 `ERROR_SCRATCH_TOO_SMALL`.

## Examples

Implicit `-b` (commit into the overlay's recorded parent):

```
instar commit overlay.qcow2
```

Explicit `-b` (must match the overlay's recorded parent):

```
instar commit -b base.qcow2 overlay.qcow2
```

JSON output for scripting:

```
instar commit --output=json overlay.qcow2
```

Quiet mode (suppresses the success line):

```
instar commit -q overlay.qcow2
```

Vmdk commit (must use explicit `-b` until the implicit-`-b`
gap lifts):

```
instar commit -b base.vmdk overlay.vmdk
```

Auto-detect the overlay format from the file's magic bytes
(works for qcow2 and vmdk monolithicSparse):

```
instar commit overlay.qcow2
```
