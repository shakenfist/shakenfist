# Check

`instar check` validates image structural integrity, as a drop-in
replacement for `qemu-img check`.

A check accepts an `http://` or `https://` URL and `--repair` refuses one. A server that cannot serve byte ranges is read with `--spool DIRECTORY`, which copies the whole object first, so a check of one costs the object's size; see [remote-input.md](/components/instar/remote-input/#a-source-that-cannot-serve-byte-ranges).

```bash
# Validate image structural integrity (matches qemu-img check output)
instar check image.qcow2

# JSON output for programmatic consumption
instar check --output json image.qcow2

# Validate the entire backing chain
instar check --chain image.qcow2

# Repair a qcow2 image in place: safe leak reclamation (the default tier)
instar check --repair image.qcow2

# Lossy repair: also rebuild refcounts and reconcile COPIED flags
instar check --repair=all image.qcow2
```

## QCOW2 validation

For QCOW2 images, check validates:

- Header integrity (version, cluster_bits, virtual_size)
- Incompatible feature bit validation (rejects unknown bits per spec)
- Full L1/L2 table consistency (all sectors, including extended L2)
- Extended L2 subcluster bitmap validation, reporting what `qemu-img
  check` reports: alloc/zero overlap, alloc-without-host, and a
  compressed entry with a non-zero bitmap. A host cluster with an empty
  bitmap is not reported, because qemu reads it as unallocated
  subclusters and accepts it
- Overlap detection (two L2 entries referencing same host cluster)
- Refcount validation for all widths (1/2/4/8/16/32/64-bit refcounts)
- Leak detection (clusters with refcount > 0 but no L2 reference),
  including correct handling of compressed cluster host ranges. A
  cluster that only an internal snapshot or a persistent dirty bitmap
  references is not a leak: the snapshot table, each snapshot's L1 and
  L2 tables and the data they map, and the bitmap directory, tables and
  data are walked for their references before the scan, as `qemu-img
  check` counts them. They are walked for references only; a fault
  inside a snapshot's tables is not reported. Bitmaps whose autoclear
  bit is clear are not counted, because qemu treats them as absent and
  reports their clusters as leaked too
- Cluster sizes from 512B to 2MB (cluster_bits 9-21)
- Dirty/corrupt incompatible feature flags. Both are reported as flags
  (`"dirty"` and `"corrupt"` in the JSON report), not counted as errors:
  as in `qemu-img check`, a corrupt-flagged image whose walk finds nothing
  wrong exits 0. This covers the image under check; with `--chain`, the
  chain validator (instar's own, with no `qemu-img` equivalent) still
  counts a backing image's corrupt bit as a chain error. The bit says an earlier writer saw corruption, not that
  the image has any. It still keeps the lossy `all` repair tier off the
  image
- External data files: data clusters are bounds-checked against the
  data file's length (when one was provided), and overlap and refcount
  validation is skipped for them, because those track the metadata
  file only

## QCOW2 repair

For QCOW2 images, `instar check --repair[=leaks|all]` additionally repairs the
image in place: the safe `leaks` tier reclaims unreferenced clusters
(crash-safe, lossless), and the lossy `all` tier rebuilds refcounts and
reconciles COPIED flags under a crash-safe `corrupt`-bit write ordering —
mirroring `qemu-img check -r leaks`/`-r all`. It refuses rather than guessing:
snapshotted images are repaired by neither tier, nor is an image whose
persistent bitmaps could not be walked, and the lossy `all` tier declines its
rebuild on compressed, external-data, already-corrupt or bitmap-carrying
images (the safe leak reclamation still runs, and the result is reported
incomplete).
See
[qcow2/qcow2-refcount.md](/components/instar/qcow2/qcow2-refcount/#repairing-refcount-inconsistencies).

There is no `--dry-run` flag, and there deliberately is not one: plain
`instar check`, with no `--repair`, *is* the dry run. It walks the image
and reports every finding without writing a byte, so what a repair would
target can always be previewed by leaving `--repair` off — the same
arrangement `qemu-img` uses.

Repair patches the live file in place, through the same sector writes
`resize`, `commit` and `snapshot` use. It does not copy the image, stage
to a temporary file and rename, or write a `.bak`. The `all` tier is
destructive, so **back up an image you care about before running it** —
a recommendation rather than a requirement, matching `qemu-img`'s
posture. What protects an interrupted repair is the write ordering
described above, which no backup can provide; what a backup protects
against is a repair that completes and produces an outcome you did not
want.

## Exit codes

`check` mirrors `qemu-img check`'s exit codes, and with `--repair` they
describe the image *after* the repair:

| Code | Meaning |
|------|---------|
| 0 | No errors and no leaks |
| 1 | Ordinary failure: a refusal, a bad argument, or an I/O error |
| 2 | Corruptions, refcount errors or chain errors were found |
| 3 | Leaks only, with no other error class |
| 63 | The format does not support checks (qemu's `EXIT_NOT_SUPPORTED`) |

The post-repair rule is why 0 and 3 are not interchangeable: a leaky
image exits 3, and the same image after `--repair` reclaimed every leak
exits 0, because the leak count the exit code is computed from has been
decremented by what was freed. An `all`-tier rebuild that was declined
still exits 2 or 3 according to what it left behind.

A source with no bytes detects as raw, as qemu-img probes it, and so
exits 63 with `This image format (raw) does not support checks`.

Exit 1 is the ordinary failure code and is distinct from 2: a refused
image is not a corrupt one. The differencing refusal below is the case
where that distinction is easiest to trip over.

A read that failed is exit 1 as well, and it outranks the verdict rather
than being folded into it. The guest carries on past a failed read of
anything but sector zero -- a dynamic VHD's end-of-file footer is read
conditionally, so a failure there skips the comparison against the copy at
the file's start -- and sends a result regardless. That result is not
printed: a verdict missing the comparison the failed read was for is not
one to act on, so the read is named and nothing else is reported. Under
`--repair` the message says the repair may be incomplete, because a repair
that stopped partway has already written. `info` answers a failed read the
same way; see [remote input](/components/instar/remote-input/).

## The report

A clean qcow2 check ends with qemu-img's allocation line and image end
offset:

```
No errors were found on the image.
354/1792 = 19.75% allocated, 51.98% fragmented, 41.53% compressed clusters
Image end offset: 21692416
```

The JSON form carries the same figures as `total-clusters`,
`allocated-clusters`, `fragmented-clusters` and `compressed-clusters`.
Each is a count of clusters, counted as qemu counts them:

- **Total** clusters are the virtual size in clusters, rounded up,
  however much of the L1 and L2 tables is allocated.
- **Allocated** clusters are guest clusters with a host cluster behind
  them, including compressed ones and, with an external data file, the
  clusters in that file. Metadata such as L2 tables is not counted.
- **Fragmented** clusters are allocated clusters whose host offset does
  not follow on from the previous allocated cluster *of the same L2
  table*. The first cluster of each table starts a new run. Every
  compressed cluster counts as fragmented, because neighbouring
  compressed clusters still share host sectors.
- **Compressed** clusters are allocated clusters stored compressed.
- In the human line, both are shares of the *allocated* clusters, not
  of the total.

The **image end offset** is the end of the highest cluster in use: the
highest whose stored refcount is non-zero, or that the walk reached,
whichever is later. It is a whole number of clusters, and it counts
refcount blocks, snapshot tables and bitmap structures, which the walk
does not visit, through their refcounts.

Which of these a report contains follows qemu-img too:

- The allocation line is printed only when there is a total and
  something is allocated. An empty image's report ends with its image
  end offset alone.
- A VMDK or VHDX report prints neither line, because qemu's drivers for
  those formats compute no figures. The default JSON still carries the
  figures instar's guest computes, so that every report has the same
  keys; see [Check JSON schema consistency](/components/instar/quirks/output/#check-json-schema-consistency).
- A VHD report keeps both lines. qemu-img refuses to check a VHD at all,
  so there is no qemu form to follow.
- Under `--unsafe-quirks` the JSON leaves out every figure that is zero,
  as qemu-img does.

## VMDK validation

For VMDK images (monolithicSparse, streamOptimized, and
monolithicFlat — including the multi-extent twoGbMaxExtentFlat
and twoGbMaxExtentSparse subformats, and flat-in-backing-chain
via parentFileNameHint), check validates:

- Full header parsing (version, capacity, grain size, flags, compression)
- Descriptor bounds and multi-extent layout (at most 64 extents and
  65536 bytes per descriptor; a larger one is refused)
- Grain directory offset within file bounds
- Full grain directory and grain table walk
- Grain data offsets within file bounds
- Compressed grain marker validation (LBA consistency, compressed size
  bounds, marker-plus-data within file)
- Redundant Grain Directory (RGD) cross-check when FLAG_USE_RGD is set
- Overlap detection via 1-bit-per-grain bitmap (same pattern as QCOW2)
- streamOptimized footer validation (magic, GD offset). The footer is
  found 1024 bytes before the end of the file itself, not of the device the
  file is served through, whose capacity is rounded up to a whole sector
- Fragmentation measurement

A flat extent has none of that to walk: it is its own sectors, byte
for byte, with no grain directory, no grain table and no overlap to
find. So a descriptor whose extents are all flat -- monolithicFlat,
and twoGbMaxExtentFlat -- is reported clean, exit 0, which is what
`qemu-img check` reports for one. What is validated for it is the
descriptor: its extent lines, each line's kind and declared span, and
the bound on how many extents there may be, all of which are checked
before the guest starts, so a descriptor that fails any of them is
refused rather than reported on. The verdict, the exit code and the
human report are qemu-img's; see [The report](#the-report) for the
figures a VMDK's JSON keeps.

An extent whose declared span is longer than the file behind it is
not a corruption. The bytes past the end of the file are served as
zeros, which is what a flat extent means, and `qemu-img check` passes
such an image too (measured on qemu-img 10.0.13 against a flat extent
truncated to a quarter of its declared span).

A descriptor whose first extent is *sparse* -- twoGbMaxExtentSparse --
has every one of its sparse extents validated, not only the first.
Its device is the extents laid end to end, each beginning with its own
VMDK4 header, and the guest walks the grain directory and tables of
each at that extent's own place in the device, exactly as it does for
monolithicSparse. An offset inside an extent is bounded by that
extent's file rounded up to a whole device sector, as a single-file
image's is, so a grain-table entry more than one device sector past
the end of an extent's file is an error rather than a read of the next. A flat
extent in such a descriptor has nothing to walk and is skipped. Only a
descriptor that starts with a flat extent and names a sparse one later
answers "does not support checks" and exits 63, under the name `vmdk`;
its sparse extents still get the header and length tests below, but
their grain metadata is not walked.

Two kinds of damage to an extent, and two exit codes:

- Damage that `qemu-img` refuses when it opens the image is refused by
  instar before the guest runs, at exit 1, with the extent named: a
  broken VMDK4 magic, a header that cannot be read, a file shorter
  than the metadata its own header declares, and an extent file that
  is absent. The length test compares the file's length rounded up to
  a whole sector with the declared metadata, which is qemu's own
  boundary: an extent declaring 640 sectors of metadata is refused at
  327,168 bytes and accepted at 327,169. A file longer than its
  metadata needs is never an error. The test is made when the
  descriptor is attached, so `convert`, `compare`, `dd` and `bench`
  refuse the same files with the same message; `info` is the
  documented exception.
- Damage found by the grain walk -- a grain directory offset or entry
  past the end of the extent, a grain-table entry past it, a
  redundant-directory mismatch -- answers exit 2, in any extent.

Instar and `qemu-img check` agree on detecting this damage but not
always on the code it is reported with. `qemu-img check` never exits 2
on a VMDK, at any version measured (6.0.0 to 10.2.0, 450 runs): it
answers 1 for an open-time refusal and 1 for the one grain-level fault
it finds, a grain-table entry past the end of the file. So the exit-1
cases above match it code for code, and a grain-level fault in a
split extent is exit 2 where `qemu-img check` answers 1, as it already
is for the first extent and for monolithicSparse. Instar also finds
more than `qemu-img check` does: an extent whose grain directory
offset or entry points past the end of the file opens and checks clean
under `qemu-img`, and is an error here. A sound image exits 0 under
both.

Two limits on what the report says about a descriptor of several
sparse extents:

- The allocation and fragmentation figures in the JSON describe the
  **first** extent only, not the whole descriptor. Only the errors found
  in later extents are added to the result, so `"allocated-clusters":
  64` and `"total-clusters": 32832` are the first extent's counts, and
  so is the image end offset. `info --chain` has the same first-extent-only shape
  ([#927](https://github.com/shakenfist/instar/issues/927)).
- An error report says how many errors were found, and never which
  extent holds them: "1 errors were found on the image" is the same
  for damage in the first extent and the sixty-fourth, and the JSON
  names no extent either. To find which, run `instar check` on each
  extent file on its own
  ([#1119](https://github.com/shakenfist/instar/issues/1119)).

An extent cut off inside its grain data, with its metadata intact, is
not an error at the default 64 KiB sector size, and `qemu-img check`
agrees. At `--sector-size 512` or `4096` the walk can answer 2 for an
extent written by `qemu-img`, as it can for a monolithicSparse image
written by `qemu-img`, where `qemu-img check` answers 0.

`instar info` is the exception to all of this: it still exits 0 and
describes a descriptor whose sparse extent fails the open-time tests,
where `qemu-img info` refuses it at exit 1. That is deliberate and is
described in [vmdk/vmdk-extents.md](/components/instar/vmdk/vmdk-extents/#instar-support);
`check` is the command that refuses.

Under `--unsafe-quirks` a flat descriptor is detected as the raw
payload its device holds, which is what that mode means everywhere
else, and so it is not checked: it exits 63 with `This image format
(raw) does not support checks`. That is the one place the quirks mode
is further from `qemu-img check` than the secure default, which exits
0 for the same image.

## VHD validation

For VHD images (dynamic and fixed), check validates:

- Footer cookie and checksum (from first or last sector)
- Format version (must be 1.0) and features (reserved bit required)
- Disk type validity (fixed or dynamic; a differencing VHD is refused
  rather than validated — see "Differencing images" below)
- Fixed VHD: data_offset check, file size vs virtual size validation
- Dynamic header cookie, checksum, and version
- BAT offset within file bounds
- BAT entry validation: allocated block offsets within file
- Overlap detection (no two BAT entries reference same block)
- Fragmentation tracking (non-sequential block allocation)
- Footer copy consistency (start vs end of file)

## VHDX validation

For VHDX images, check validates:

- File identifier signature at offset 0 ("vhdxfile")
- Header 1 and Header 2: signature, CRC-32C checksum, active header
  selection by sequence number
- Dirty log detection (non-zero log GUID)
- Region table 1: signature, CRC-32C, BAT and metadata region presence
- Region table 2: cross-validation against region table 1
- Metadata: required items (FileParameters, VirtualDiskSize,
  LogicalSectorSize, PhysicalSectorSize)
- Differencing disk detection — refused rather than validated, see
  "Differencing images" below
- BAT entries: block offsets within file bounds, 1MB alignment,
  overlap detection, state validation. A present block must start
  inside the file and the file must hold all of it, except that the
  last block ends with the virtual disk: when the virtual size is not
  a whole number of blocks, the file need hold only the part of that
  block the virtual disk uses, which is all `qemu-img` allocates. That
  part is measured from the block's position in the virtual disk, so
  `check` accepts some fixed images `qemu-img check` calls truncated;
  see "VHDX partial last block past the first chunk" in
  [quirks/image-structure.md](/components/instar/quirks/image-structure/).
- A payload block naming file offset zero, or a byte range
  overlapping any region the image's own region table declares (the
  BAT region, the metadata region, or one this build does not
  recognise), is counted as a corruption rather than validated as
  data — the same test `convert`, `dd`, `compare`, `bench` and
  `rebase` already apply when reading such a block, applied here
  against `check`'s own parsed region table so the two agree. See
  "Malformed block tables" below.
- Fragmentation tracking (non-sequential block allocation)

## Backing files

Without `--chain`, `check` validates the image it was given and nothing
behind it, but it still requires that image's backing chain to open, as
`qemu-img check` does: qemu opens the whole chain and exits 1 when a
backing file is missing. When the guest reports that a qcow2 image names a
backing file, the host runs the same sandboxed discovery `--chain` uses.
If that fails, `check` prints no report and exits 1, naming the reason:

```
$ instar check top.qcow2
Error: "check: could not open the backing chain of top.qcow2: Backing file not found: /images/base.qcow2"
```

Discovery is instar's, not qemu's, so it differs from qemu in the two ways
every chain reader does (see [chain-discovery.md](/components/instar/chain-discovery/)): a
backing file outside the backing path allowlist is refused, where qemu
would open it, and a missing absolute reference is found under the same
name beside the image, where qemu would fail. Only the image itself is
read, so an ancestor's external data file is not refused.

`--repair` asks before the guest starts, because a repair writes and must
not write to an image `qemu-img` would refuse to open. The guest cannot say
whether the image names a backing file until it has run, so a repair
confirms the chain of every image, at the cost of one sandboxed probe per
image in the chain (at least one, even when no backing file is named).
An image read from a URL has no directory to resolve a backing reference
against, so its backing file is not confirmed.

Only the discovery failures that mean a backing reference will not open end
the command there: a missing backing file, one outside the allowlist, a
circular reference, a chain past the depth limit, and a reference in Windows
or URL convention. Discovery refuses plenty besides, and those images name no
backing file at all — a format it will not describe, which `check` answers
with exit 63; an image whose probe cannot parse it, which is the very damage
`--repair` exists for; a path that does not resolve, which is a missing image
— so each is left to the guest, or to the open, to report in its own words.

## DMG images

A DMG (identified by its koly trailer, not its name) is refused with exit 63
and a report naming the format `dmg`, as `qemu-img check` also refuses it. The
probe runs host-side for a local path only; an `http(s)://` source is still
answered as raw. See [quirks/detection.md#dmg-in-the-in-place-ops-refused-on-content-1001](/components/instar/quirks/detection/#dmg-in-the-in-place-ops-refused-on-content-1001).

## Chain validation

The `--chain` flag discovers the full backing chain (using the same chain
discovery infrastructure as `instar info --chain`), sets up each image as a
separate virtio-block device in the KVM guest, and validates:

- Format consistency: each backing image's format matches what chain
  discovery found. A backing file that discovery could not identify --
  a raw image with no partition table, which secure-mode `info` names
  `unknown` -- is checked as raw, because that is how every operation
  that reads the chain reads it; it is not reported as a mismatch
  against the name discovery gave it
- Virtual size validity: backing images must have non-zero virtual size
- QCOW2 header validation: backing images that are QCOW2 get basic header
  checks (magic, version, cluster_bits, L1/refcount table bounds, corrupt
  feature flag)

Chain errors are reported separately as `chain-errors` in JSON output and
in human-readable output. Without `--chain`, `chain-errors` is always 0.

**Note:** The `chain-errors` field is always present in JSON output,
even when `--chain` is not used. This is a schema addition relative to
previous versions.

## Differencing images

A differencing VHD (footer disk type 4) or VHDX (`HasParent` set) holds
only the sectors that differ from a parent image. `check` reads an image
on its own rather than composing a parent chain into it, so it
**refuses** such an image instead of validating it:

```
$ instar check vhdx-diff-child.vhdx
check: source is a differencing VHDX image, and check reads an image on
its own rather than composing a parent into it, so the sectors it leaves
to its parent could not be composed
$ echo $?
1
```

This is unchanged by `--chain`: a differencing source is refused whether
or not the chain flag is given, since the refusal happens before any
chain is walked.

Two things about that are worth knowing if you script against `check`:

- **The exit code is 1, not 2.** Exit 2 means "corruption found"; a
  differencing image is not corrupt, it is unsupported, so it takes the
  ordinary failure code. A differencing VHDX previously exited 2 with
  `"1 errors were found on the image."`, and a differencing VHD
  previously exited **0** having validated only the child's own blocks.
- **`--output json` produces no JSON document.** The refusal happens
  before there is a result to serialise, so stdout is empty and the
  message goes to stderr. Every other `check` outcome, including
  corruption, still writes a JSON object.

`convert`, `dd`, `compare`, `bench` and `rebase` do compose a
differencing source against its parent; see the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for the per-operation record.

This refusal is deliberate, not merely unimplemented: `check` validates
one image's structure, and a differencing child's own structure is
almost always intact while the image as a whole is unusable without
its parent — a clean verdict would describe a partial view as though
it were the whole image. Whether that should change anyway is tracked
as [#643](https://github.com/shakenfist/instar/issues/643), open and
not settled either way.

## Malformed block tables

Separately from the differencing refusal above, `check` counts a
*non*-differencing VHDX as corrupt when its BAT names a payload block
that is the image's own structure: file offset zero, where the file
identifier and headers live, or a byte range overlapping any region
the image's region table declares. Before this, `check`'s own BAT and
region-table validation never cross-checked a block's offset against
the regions it had just parsed, so such a block claimed an
overlap-bitmap slot nothing else held and the image came back clean:

```
$ instar check malformed.vhdx
1 errors were found on the image.
$ echo $?
2
```

(`--verbose` additionally traces `"[GUEST] check: VHDX block inside a
declared region"`, or `"[GUEST] check: VHDX block at file offset
zero"` for the other ground; the default output above only ever
reports the count.) This is unchanged by `--chain`. The same two
conditions are what `map` and `measure` refuse outright rather than
count, and what `convert`, `dd`, `compare`, `bench` and `rebase`
already refused to read before `check` gained this check — see
[docs/map.md § Malformed block tables](/components/instar/map/#malformed-block-tables)
and [docs/measure.md § Malformed block tables](/components/instar/measure/#malformed-block-tables).
