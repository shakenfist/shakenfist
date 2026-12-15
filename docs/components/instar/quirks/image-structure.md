# qemu-img quirks: block tables and copy-on-write

Differences in how instar reads and writes an image's allocation
structures: partial VHDX blocks, qcow2 subcluster entries, snapshot
copy-on-write and the scope of `check --repair=leaks`. Part of
[qemu-img quirks](/components/instar/quirks/).

## VHDX partial last block past the first chunk

**Classification: qemu defect, not mimicked.** It changes which images
`check` reports as corrupt, not how output is formatted, so no flag
restores qemu's behaviour.

### Observed Behavior

When a VHDX's virtual size is not a whole number of blocks, its last
payload block is partial, and `qemu-img` allocates a present one only as
far as the end of the virtual disk. qemu's `vhdx_check_bat_entries()` in
`block/vhdx.c` (qemu 7.0.0), which runs on every open, means to allow
that ("Allow that the last block exists only partially"), but
computes the block's length as `MIN(block_size, virtual_size - i *
block_size)` where `i` is the **BAT** index. The BAT interleaves one
sector bitmap entry after every chunk of payload entries, so past the
first chunk `i` is larger than the payload index, `i * block_size`
exceeds the virtual size, the unsigned subtraction wraps, and qemu
demands the whole block.

The result is that `qemu-img` writes fixed images it then refuses to
open. Measured on all 80 static `qemu-img` builds from 6.0.0 to 10.2.0:

```bash
$ qemu-img create -f vhdx \
    -o subformat=fixed,block_size=1M,block_state_zero=off f.vhdx 4608.5M
$ qemu-img info f.vhdx      # exits 1
$ qemu-img check f.vhdx     # exits 2
VHDX BAT entry 4609 end offset 4841275391 points after end of file (4840751104)
```

Payload block 4608 is BAT entry 4609 because one sector bitmap entry
follows the first 4096 payload entries (a chunk, at 1 MiB blocks and
512-byte sectors). At 2048.5M the partial block is inside the first
chunk and both commands are clean; at 4097M and 4609M there is no
partial block and both are clean. With `block_state_zero` on (the
default) every entry is `ZERO`, the test never applies, and qemu opens
the image.

### instar Behavior

`instar check` measures the partial block from its payload index, which
is what qemu's comment describes, and passes these images: every byte
the virtual disk needs is in the file. A present block must still start
inside the file, and the file must still hold all of the block the
virtual disk uses, so a truncated image is still reported as corrupt.
instar's other readers already read these images. A `qemu-img check`
failure of the form above, on a fixed VHDX whose virtual size is not a
whole number of blocks and that is larger than one chunk, is this
defect rather than damage to the image.

`tests/test_vhdx_fixed_fixtures.py` builds the 4608.5M image with the
host `qemu-img`, requires `instar info`, `check`, `map` and `measure` to
pass on it, and requires the host `qemu-img check` to exit 2 on it, so
a qemu that fixes the defect shows up there.

`instar create -f vhdx -o subformat=fixed,block_state_zero=off` writes
qemu-img's layout at those sizes too, so the image it makes is one
`qemu-img` cannot open either, while `instar check` reads it.
`TestCreateVhdxFixedLarge` in `tests/test_create.py` creates the
4608.5M image with both tools, requires the two structures to be
identical, and requires `instar check` to pass on instar's.

`instar convert -O vhdx --subformat fixed` does the same: it writes
qemu's `block_state_zero=off` layout at those sizes too, so the image
is one `qemu-img` cannot reopen while `instar check` reads it. That
layout is deliberate. It is the one `qemu-img create -o
subformat=fixed,block_state_zero=off` writes, not the one qemu's
default `convert -O vhdx -o subformat=fixed` writes, which appends new
data after the preallocated region and leaves untouched entries `ZERO`.

## `check --repair=leaks` Scope vs `qemu-img check -r leaks`

### Observed Behavior

`qemu-img check -r leaks` repairs more than literal leaks: it also trims an
*over-counted* but still-referenced cluster's refcount down to its true value
(it treats, for example, `refcount=2 reference=1` as a repairable leak).
`instar check --repair=leaks` does **not** — it only frees clusters that are
unreferenced (refcount > 0 with no L2 reference), and never lowers a
*referenced* cluster's refcount. So a refcount-too-high cluster stays flagged
by `qemu-img check` after `instar --repair=leaks`, but is cleaned by `qemu-img
-r leaks`.

### instar Behavior

This is intentional. instar's safe (`leaks`) tier is strictly lossless and
monotonic: freeing an unreferenced cluster cannot lose live data, whereas
lowering a referenced cluster's refcount is a metadata rewrite that belongs to
the lossy tier. Over-count correction is therefore deferred to `instar check
--repair=all`, which recounts every cluster and corrects in both directions
under the crash-safe `corrupt`-bit ordering. Run `--repair=all` to match (and
exceed) `qemu-img -r leaks`'s over-count trimming.

Note that the leaks tier reports its own work as *complete* once it has freed
every genuine leak — a residual over-count is simply outside its remit, not a
failure, so it is not flagged as `repair-incomplete`; a subsequent read-only
`instar check` still reports the over-count. The difference is surfaced by the
differential fuzzer (`scripts/differential-fuzz.py`, the `repair` op), which
gates its cleanliness-convergence check on the `all` tier precisely because
the two tools' `leaks` tiers have deliberately different scope.

## Copy-on-write for snapshot-bearing qcow2 images

**Classification: Safe behaviour** (qemu-parity, not a divergence).

Writes into a snapshot-bearing qcow2 image **copy-on-write** the
shared clusters, where they once corrupted them and then, under an
interim gate, refused.
This cross-cutting change lifts the snapshot caveats from `commit`
(issues #420 / #423), `rebase` safe mode (issue #421) and `bench -w`,
so all three now succeed on images that carry internal snapshots.

### The per-op snapshot-view semantic

This is net-new behaviour, so the correctness bar is **qemu-parity,
not before/after byte identity**: `qemu-img check` clean + the active
view `qemu-img compare`-identical to a qemu twin + a snapshot
**read-back oracle** that extracts each pre-existing snapshot's virtual
view (apply-on-a-copy → convert to raw → sha256) and compares it to
qemu's result for the same op. Byte placement of the COW output is
explicitly **not** constrained — qemu's own COW placement is
nondeterministic at 512-byte clusters, so instar takes its own layout
freedom.

The read-back oracle's expected value is **per op**, not a blanket
"snapshot unchanged":

- **commit** preserves every backing snapshot bit-identically — a
  snapshot's post-commit read-back equals its **pre-commit** content
  (qemu COWs and preserves).
- **rebase** safe mode covers the active view only; a snapshot's
  unallocated ranges read **through the new backing** afterwards, so
  its expected value is the snapshot applied against the new backing,
  not its pre-rebase content (qemu's read-through-new-backing
  contract). An overlay snapshot in the post-write shape resolves the
  same way.
- **bench -w** writes into the active view and preserves snapshots
  like commit.

### The refcount COW machinery

Two shared cluster shapes are copied before modification:

- **Data-cluster COW** (a shared `D`, `OFLAG_COPIED` clear, refcount
  > 1): copy `D → D'`, patch the L2 entry to `D' | COPIED`, set
  `rc(D')=1`, and **decrement** `rc(D)` (2→1). The old `D` is never
  freed — the snapshot still references it.
- **L2-table COW** (a shared L2 table `T`): copy `T → T'`, patch the
  L1 entry to `T' | COPIED`, set `rc(T')=1`, decrement `rc(T)`, and
  **leave the child data clusters' refcounts untouched**. This last
  point is a subtlety worth flagging for future maintainers: qemu
  eagerly bumps every reachable data cluster to refcount ≥ 2 at
  *snapshot-creation* time, so by the time an L2 table is COWed its
  children are already rc ≥ 2 with `OFLAG_COPIED` clear. Copying
  `T → T'` merely redistributes the reference (net child delta 0); a
  literal "increment every child" would drive them to rc 3 and make
  `qemu-img check` dirty. The children already classify shared, so a
  write through `T'` into a child triggers the per-child data-cluster
  COW above. The decrement is a net-new refcount primitive (v1 only
  ever incremented on allocation); an underflow maps to each op's
  existing inconsistency error.

### The zero-flag WRITE-target policy

Independent of the #432 read fix below, the write planner classifies a
v3 `QCOW_OFLAG_ZERO` (bit 0) *target* L2 entry by qemu's exact
semantic (qemu does **not** free the old host offset):

- **host offset == 0** (zero flag, no allocation) → treated as
  unallocated: allocate a fresh cluster / zero-fill the range.
- **host offset != 0, refcount 1** → overwrite in place, clearing the
  zero bit (qemu reuses the offset — no free).
- **host offset != 0, refcount > 1** → copy-on-write (shared).

The earlier blanket "treat as unallocated → allocate fresh" would have
leaked the old host cluster (rc 1, unreferenced → check-dirty) or
skipped a required COW.

### #432: classic-L2 zero flag reads as zeros (fixed)

The chain reader previously ignored `QCOW_OFLAG_ZERO` on classic
(non-extended) L2 entries, so a v3 zero-flagged backing cluster read as
the wrong bytes (host == 0 fell through to a lower backing; host != 0
read stale host bytes) — silent active-view corruption with blast
radius rebase / convert / compare / bench. Fixed fix-first:
`cluster_lookup` gained a `ClusterLookup::Zero` verdict and the chain
reader zero-fills for it (both host == 0 and host != 0). See also the
"qcow2 v3 standard-L2 `QCOW_OFLAG_ZERO` honoured (fixed)" entry in
[map.md](/components/instar/map/#qcow2-v3-standard-l2-qcow_oflag_zero-honoured-fixed) for the parser-side twin.

### Known limitations / follow-ups

- **commit does not byte-empty a snapshot-bearing overlay.** The
  overlay-clear pass is skipped for such overlays (zeroing shared
  active metadata in place was #423); the committed clusters stay
  mapped in the overlay's active L2, reading identically through the
  new backing. Full byte-emptying parity would need an overlay-side
  COW-clear primitive. Active view and snapshots are correct.
- **rebase's COW growth is coarsely sized** at
  `2 × overlay_cluster_count` (rebase writes into unowned clusters);
  the over-provisioned refblocks are check-clean via the #433
  materialization fix. A tighter bound is follow-up work.

Verified check-clean and read-back-parity against pinned qemu-img
6.2.0 / 7.2.0 / 8.2.0 / 9.2.0 / 10.2.0 by
`tests/test_cow_cross_version.py`, and at scale by the differential
fuzzer, whose snapshot-bearing `commit`/`rebase`/`bench` fixtures carry
the same oracle; `tests/helpers/snapshot_readback.py` is the reusable
read-back oracle both use.

## Invalid qcow2 subcluster entries are refused, as in qemu-img

**Classification: no divergence from qemu-img, either for the entries
qemu classifies as invalid or for the two data-file shapes qemu refuses
after classification (see the end of this entry). Recorded because
instar used to zero-fill these entries, and the reason it stopped is
worth keeping.**

### Observed Behavior

An extended-L2 qcow2 image can carry an L2 entry whose subcluster
bitmap contradicts itself or the host offset: a subcluster marked
allocated with no host cluster behind it, or one marked both allocated
and zero. qemu classifies such an entry as invalid
(`QCOW2_SUBCLUSTER_INVALID`) and fails the read with `EIO`.

### instar Behavior

instar refuses the same entries. `convert`, `dd`, `compare`, `bench`
and `rebase` fail with a message in the same class as qemu's:

```
convert: Invalid cluster entry found at virtual offset 65536 (0x10000): corrupt qcow2 L2 entry
```

(the operation name and offset vary; the message is one line). `map`
and `measure` refuse with the same text. The decision is made in one
place, `subcluster_type()` and `subcluster_range()` in the qcow2 crate,
a transcription of qemu's `qcow2_get_subcluster_type` (see
[qcow2-format.md](/components/instar/qcow2/qcow2-format/#subcluster-types)).

Earlier versions zero-filled these entries and reported the read as
successful, on the premise that no qcow2 writer produces them. That
premise was wrong. With an external data file, an entry of `COPIED` and
host offset zero is a normal cluster at offset 0, and qemu writes
exactly that for virtual cluster 0 of a data-file image, so a partly
written cluster 0 read back as zeros. The same ad hoc reading of a zero
host offset caused two neighbouring defects: a fully-allocated entry
with host offset zero and no data file served the image's own header as
guest data
([issue #653](https://github.com/shakenfist/instar/issues/653)), and a
subcluster with neither the allocation nor the zero bit set, which is
well-formed and reads from the backing file, read zeros instead
([issue #654](https://github.com/shakenfist/instar/issues/654)).

`check` follows what qemu-img 10.0.13 was measured to report: a host
cluster with an empty subcluster bitmap is not reported, and a
compressed entry with any non-zero bitmap is reported.

Two shapes in a data-file image are refused by qemu's read path after
classification, and instar refuses both by name
([issue #803](https://github.com/shakenfist/instar/issues/803)). The
refusal reads `<op>: <qemu wording> at virtual offset N (0x...)`. A
compressed entry is refused with qemu's `Compressed cluster entry found
in image with external data file`. A host offset that differs from the
guest offset is refused with `External data file host cluster offset
does not match guest cluster offset`, because qemu maps data-file
clusters one to one. The offset rule applies to zero and unallocated
entries with an allocated offset as well as to normal ones. instar's
message omits the host offset that qemu prints, because the refusal
carries only the virtual offset.

Two more shapes are refused the same way, from the other half of
qemu's `qcow2_get_host_offset` — the half that is not the subcluster
classifier, which is why transcribing the classifier did not pick them
up. Neither is a data-file rule: both apply to every qcow2 image
([issue #812](https://github.com/shakenfist/instar/issues/812)).

| Shape | instar and qemu-img | What instar did before |
|---|---|---|
| A host cluster offset that is not a multiple of the cluster size | refused: `Cluster allocation offset unaligned` | `map` printed the offset, `measure` counted the cluster, `convert` failed with the generic text |
| The all-zeroes flag (bit 0) in a v2 image, where the flag does not exist | refused: `Zero cluster entry found in pre-v3 image` | the cluster read as zeros, though its own host offset held data |

The second rule applies only to an entry that classifies as a zero
cluster, which is where qemu's own check sits. In a *compressed* entry
the low bits are part of the compressed size rather than the all-zeroes
flag, and real v2 images are full of them: the suite's 2007
`debian_etch_sparc_small.qcow2` carries `0x40800000000505e7` and two
more like it. Reading bit 0 before the cluster type would refuse an
image qemu-img converts without complaint.

Measured with qemu-img 10.0.13. For the unaligned offset, `qemu-img
map`, `measure` and `convert` all fail with `EIO` and `qemu-img check`
reports `Data cluster is not properly aligned; L2 entry corrupted`
(exit 2); `instar map` reported `"offset": 328192` and exit 0 for the
same entry. For the pre-v3 zero flag, qemu-img's read path fails while
`qemu-img check` reports no error at all, and instar's `check` likewise
leaves it alone: the rule belongs to the read path, and `check`
follows qemu-img.

`qemu-img info` opens both images and reports them, and so does
`instar info`: neither reads an L2 entry to answer.
