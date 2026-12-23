# Testing: test images and test data

Where the test images live, how they are described, generated, added
and stored, and which images cover which format. Part of
[testing](/components/instar/testing/).

## Test Image Manifest

Test images are defined in `tests/manifest.json`:

```json
{
    "id": "cirros-qcow2",
    "path": "downloaded/cirros/cirros-0.6.3-x86_64-disk.img",
    "format": "qcow2",
    "safety": "safe",
    "run_in_ci": true,
    "description": "CirrOS minimal cloud image",
    "tags": ["qcow2", "cloud-image"]
}
```

### Manifest Fields

| Field | Description |
|-------|-------------|
| `id` | Unique identifier for the test image |
| `path` | Path relative to testdata root |
| `format` | Expected disk format (qcow2, vmdk, vhd, etc.) |
| `safety` | `safe`, `caution`, or `malicious` |
| `run_in_ci` | Whether to include in CI test runs |
| `unsafe_quirks_required` | If true, requires `--unsafe-quirks` flag for qemu-img compatibility |
| `description` | Human-readable description |
| `tags` | Searchable tags for filtering |
| `expected_override` | Path to expected output file (for malicious images) |

### Unsafe Quirks Testing

Images marked with `unsafe_quirks_required: true` do not have valid format
headers or partition tables. In default (secure) mode, instar rejects these
files as "unknown format" rather than accepting them as raw images.

To test qemu-img compatibility for these images, use `--unsafe-quirks`:

```bash
# Default mode: rejects files without valid structure
instar info random-garbage.raw
# Error: Unknown format (no valid disk image header or partition table)

# Unsafe quirks mode: matches qemu-img behavior
instar info --unsafe-quirks random-garbage.raw
# file format: raw
```

See [configuration.md](/components/instar/configuration/) and [quirks.md](/components/instar/quirks/) for details
on safe vs unsafe quirks.

**Safety levels:**
- `safe` - Run by default, known-good images
- `caution` - Edge cases that may expose bugs
- `malicious` - CVE exploit images, require explicit opt-in

## Test Data Location

Test images are stored in a separate repository (`instar-testdata`) to keep
the main repository small. The location is resolved in order:

1. `INSTAR_TESTDATA_PATH` environment variable
2. `../instar-testdata` (sibling directory)

### Binary fixtures are git-LFS backed

Every binary fixture in `instar-testdata` (`*.qcow2`, `*.raw`, `*.vhd`,
`*.vhdx`, `*.vmdk`, `*-backing`, the bundled `qemu-img` binaries) is tracked
with **git-LFS**. A checkout whose LFS objects have not been materialised
leaves each fixture on disk as a ~131-byte pointer file, and the whole suite
then fails with `file format: unknown` for every image — a failure that
looks like a mass instar regression but is really a testdata problem. If you
clone `instar-testdata` by hand, run `git lfs pull` after cloning; a working
tree with real images (the fixture starts with its true magic, e.g. `QFI\xfb`
for qcow2) rather than pointer text is required.

CI does this through **`tools/ci/prepare-testdata.sh`** — the single,
LFS-aware testdata-prep helper shared by `functional-tests.yml`,
`coverage-fuzz.yml`, and `test-drift-fix.yml`. It clones or updates the
cached checkout, runs `git lfs pull`, and then **guards** against the pointer
failure mode: it inspects known canary fixtures and hard-fails the job with
an explicit "infrastructure problem, not a test regression" message if any is
still a pointer, so a git-LFS outage can never be silently misattributed to
instar (see GitHub issue #451 for the incident this guards against).

Which of its two branches ran is part of its output, because the two leave the
tree in materially different states and nothing else can tell them apart by
looking. Beside `TESTDATA_PATH` it exports:

| Variable | Meaning |
|---|---|
| `TESTDATA_SOURCE` | `clone` (fresh), `cache` (the fleet's testdata disk, updated in place) or `unverified-cache` (some other tree already at the cache path, updated in place). A fresh clone writes every image out fully allocated, so the whole tree needs resparsifying; the disk needs only what the update changed. That narrower treatment assumes the tree was already sparse, which the script cannot check, so it is given only when `TESTDATA_REQUIRE_CACHE=1` has asserted the tree is the fleet's pre-built disk. Any other cache — a long-lived one on a static runner, say — is `unverified-cache` and resparsified whole. |
| `TESTDATA_CHANGED_FILES` | For `cache` only: a file listing the paths the update changed, one per line, for the narrow resparsify above. Derived here because the reset that changed them happens here — by the time a later step runs there is nothing left to diff. |

The list has three sources, and the last two are not obvious. Besides the
diff between the two trees it carries every path whose index stat data was
stale before the update, and every file that was still an LFS pointer before
`git lfs pull`. Resparsifying is a `cp` and a `mv`, so the disk build's own
resparsify leaves the index disagreeing with the files it rewrote, and
`git reset --hard` then rewrites those entries even though their content is
identical — measured, with the clean-stat control alongside it, in
`tools/ci/test-testdata-changed-files.sh`. Under LFS they come back from the
smudge filter fully allocated, and no diff of the two trees names them, so a
list built from the diff alone would skip exactly the files the reset had just
re-expanded. Including them costs nothing extra: the reset already wrote them
into the overlay. The script emits a `::warning::` naming the count when it
finds any, because the real fix belongs to whatever built the cache — a
`git update-index --refresh` after its resparsify — and this is the only place
the cost is visible. The warning carries two counts, and the first is the one
to read: `git diff-files` reports every *tracked* path whose stat data
differs, images or not, and instar-testdata tracks around 770,000 of them
against a few thousand images. A total near the number of tracked files in the
tree means something other than a missed refresh — the index stat data did not
survive the trip from the disk build to the runner at all (a different uid, or
inode numbers that changed on the way), so the narrow resparsify has quietly
become a whole-tree one and the disk is saving nothing. That needs fixing in
how the disk is built or mounted; a refresh at build time will not help. The
second count, the in-scope images among them, is what the resparsify actually
pays for.

The pointers are the same kind of gap. `git lfs pull` writes each pointer out
fully allocated and then refreshes the index for it, so nothing afterwards —
not the tree diff, not a second `git diff-files` — names it; the script lists
them with `git lfs ls-files` beforehand instead, and warns, because a disk that
ships pointers was built without pulling them.

Both are printed as well as written to `$GITHUB_ENV`, and running the script
by hand with `$GITHUB_ENV` unset is fine.

`TESTDATA_REQUIRE_CACHE=1` turns a missing cache into an infra error instead
of a 7.46 GiB fallback clone, in the same idiom as the pointer guard: a job
that silently did the slow thing merely looks slow, which is the failure mode
that goes unnoticed for weeks. The assertion names the contractual mount path
(`/srv/ci/cached/instar-testdata`) literally rather than taking it from
`TESTDATA_CACHE`, so a change to either side of that contract fails there
instead of quietly following a defaulted path. `TESTDATA_CONTRACT_CACHE`
relocates it, and exists only so `tools/ci/test-prepare-testdata.sh` can
exercise both sides of the guard on a machine with no such disk; it is a
different variable from `TESTDATA_CACHE` on purpose, so the two cannot be
pointed at the same wrong place, and nothing under `.github/` sets it. What
it detects is a **path mismatch** — the disk mounted somewhere else, or a
runner advertising the disk's label without the disk. It cannot be a failed
mount: that stops the fleet's userdata before the runner registers, so such a
job stays queued and never runs this script at all.

### The `instar` runner label

Nine jobs prepare testdata. Two different eights are drawn from them below,
and they are not the same eight: the set that asks for the disk here, and the
set that resparsifies afterwards in the next section. Each lists its members,
and `coverage-fuzz` and `test-and-fix` are what separate them —
`coverage-fuzz` asks for the disk but does not resparsify, and `test-and-fix`
resparsifies but cannot ask for the disk.

All of them except `test-and-fix` ask the fleet for that disk with an extra
`runs-on` label:

```yaml
runs-on: [self-hosted, debian-13, xl, instar]
```

`instar` means "a runner carrying the pre-seeded instar-testdata dependencies
disk". The conductor matches labels as a set, so the order does not matter,
and it works with any size the conductor knows — but the arrangement is
verified for `debian-13` only, because the disk is owned by the uid `debian`
has on that image and a runner whose user has another uid fails at boot
rather than running the job. The label must also be listed under
`self-hosted-runner.labels` in `.github/actionlint.yaml`, or actionlint (which
runs in pre-commit) rejects the `runs-on` before it can be committed.

Those same eight jobs — call them the **label set** — also set
`TESTDATA_REQUIRE_CACHE: '1'` on their prepare step. A job that asked for the
disk and did not get it must say so, rather than quietly falling back to the
clone the label exists to avoid. They are `package-matrix`,
`integration-core`, `integration-convert-qcow2`, `integration-convert-vhd`
and `oslo-crossval-master` in `functional-tests.yml`; `nightly-legs` and
`measure` in `nightly-matrix.yml`; and `coverage-fuzz` in
`coverage-fuzz.yml`.

`tools/ci/check-runner-labels.py` enforces that correspondence, as a
`ci-tooling` step on every pull request. It parses the workflows rather than
grepping them — the one invocation it must not count is
`test-prepare-testdata.sh`, a step that tests the consumer script without
consuming anything — and it asks three things: a consumer has the label
unless it runs on `claude-code`, a labelled job consumes and carries
`debian-13` and `TESTDATA_REQUIRE_CACHE`, and no `claude-code` job asks for
the disk. It reads every `.yml` and `.yaml` file in `.github/workflows`, so a
workflow added later is covered without being named. A `runs-on` there must
be a literal label list, since an expression such as `${{ matrix.runner }}`
could hide `instar`: pin the labels per matrix leg, or extend the guard. The
invocation has to be textually in the job's own `run:`: a wrapper script or
composite action must keep the path in the step, or be added to `CONSUMER`.
It exits 2 rather than 0 if it
finds no consumer or no labelled job at all, because every rule it applies
is vacuous over a tree where the script or the label has been renamed.

The ninth testdata consumer, `test-and-fix` in `test-drift-fix.yml`, carries
neither, deliberately and permanently. It runs on `[self-hosted, claude-code]`
— the *static* runner fleet, which the conductor only watches and never
attaches a disk to, so no runner there will ever advertise `instar` and a
labelled job would queue until GitHub cancelled it 24 hours later. It keeps
cloning fresh. The reason is recorded next to that job as well as here,
because a reader about to tidy the inconsistency away is looking at the
workflow.

### Resparsifying

A different eight of those nine jobs — the **resparsify set**, which is the
label set with `coverage-fuzz` taken out and `test-and-fix` put in — then
resparsify the tree. They are every job that runs the Python integration
suite over it: five in `functional-tests.yml`, two in `nightly-matrix.yml`,
and `test-and-fix` in `test-drift-fix.yml`.

Seven of them call **`tools/ci/resparsify-prepared-testdata.sh`**, which
takes no arguments: it reads the `TESTDATA_SOURCE` and
`TESTDATA_CHANGED_FILES` above and calls `tools/ci/resparsify-testdata.sh` in
whichever of its two forms the tree needs — the whole tree for a fresh clone
or an `unverified-cache`, and only the paths the update changed for the
fleet's disk updated in place. An unset or unrecognised `TESTDATA_SOURCE` is
an error there rather than a fall back to the whole tree, because the
fallback is the expensive branch and taking it silently would cost the most
on exactly the runner that was supposed to save.

`test-and-fix` is the eighth and calls `resparsify-testdata.sh` with its one
positional argument instead, deliberately. That workflow runs from the
default branch while the scripts it invokes come from the pull request's own
checkout, so the two can be of different ages: a branch cut before the
wrapper existed would fail on a missing file, and one cut before
`prepare-testdata.sh` exported `TESTDATA_SOURCE` would have the wrapper
refuse for want of it — breaking other people's pull requests, not this
repository's own gates. The one-argument form is a cross-repository contract
and exists on every branch. The job also loses nothing by it: on the static
`claude-code` fleet it never meets the disk, so it always wants the whole
tree resparsified anyway.

`coverage-fuzz` is the one job that prepares testdata and does not
resparsify: it uses the tree only to seed fuzz corpora and never asks
`qemu-img info` for an allocated size, so the fully allocated tree costs it
disk and nothing else.

Resparsifying is needed at all because git and git-lfs write each file out
fully allocated, so a clone or an `lfs pull` fills the images' sparse holes
with real zeros: the tree becomes about 7.5 GiB of mostly zeros, and
`qemu-img info` reports an allocated size that belongs to git rather than to
the fixture, which the disk_size comparisons check. The script restores the
holes with `cp --sparse=always`, over `downloaded/` only and over the five
whole-disk image extensions only — `custom/` fixtures keep the allocation
their tests expect. It is a shared script rather than a step repeated in each
workflow because a mirrored copy's only symptom when it drifts is a slower
job.

That script is also a **cross-repository interface**: private-ci's
instar-testdata dependencies-disk image build fetches it from instar's default
branch over HTTPS and runs it against its own clone, outside GitHub Actions.
So its one-argument call means "the whole tree" permanently, it reads no
`GITHUB_*` variable, and it exits non-zero on failure so that a broken fetch
fails their build rather than quietly shipping an unsparsified image.
`tools/ci/test-resparsify-testdata.sh` exercises exactly that calling
convention, and measures allocated blocks before and after rather than
trusting the exit status.

Anything narrower therefore arrives as **further optional arguments** after
the tree path:

```
resparsify-testdata.sh <tree> [--files-from <list>]... [--] [<file>...]
```

The caller that needs this is a job whose tree came off a pre-built testdata
dependencies disk: that tree is a copy-on-write overlay of an image which was
resparsified when it was built, so rewriting all of it would write gigabytes
into the overlay the disk exists to avoid — while skipping it altogether would
leave the day's drift, which the job's own fetch and `lfs pull` land fully
allocated. Only what the update changed needs it. Paths may be tree-relative
or absolute inside the tree, and the two ways in differ on purpose:

- `--files-from <list>` takes a newline-separated **candidate** list — a
  changed-file list, which legitimately holds non-images, `custom/` fixtures
  and paths the update deleted. Entries that are not in-scope images that
  exist are dropped and counted, so the caller does not need a second copy of
  the extension list to drift from. (`--list-extensions` publishes that list
  for a caller that does want to filter.)
- Trailing positional paths are **named deliberately**, so anything the script
  will not act on is refused instead.

A path that resolves outside the tree is refused in both forms, and a refusal
resparsifies nothing at all. An empty narrow set is success, unlike the
whole-tree form: a cached tree whose update changed no image is the normal
case, not a misconfiguration.

That refusal is deliberate and its blast radius is worth knowing before you
meet it. The `--files-from` list on the cache path comes from git, not from an
operator, so a single instar-testdata commit adding a symlink under
`downloaded/` with an image extension and a target outside the checkout would
fail the resparsify step on **all seven jobs that call the wrapper at once**,
and keep failing until that commit is fixed. Fleet-wide CI failure with
`resparsify-testdata: refusing …: resolves outside …` in it is a testdata
commit to look at, not an instar regression; the refusal message names the
list file the entry came from for that reason. Refusing is still the right
behaviour — the alternative is writing outside the tree — but it is the one
failure here that is nobody's pull request.

Everything else in a list is filtered rather than refused, and the filtering
is done without resolving each entry: a candidate that is relative, free of
`..`, and either outside `downloaded/` or not an image extension is dropped on
the string alone, and refused if it was named as an argument rather than read
from a list. That applies to a symlink too, whatever it points at: the link's
own name has to pass before its target is looked at. That matters because the
list is not bounded by the number of images — its stat-dirty component names
every tracked path, so a cache whose index did not survive the handoff names
all ~770,000 — and a process per entry would turn the step into a job
timeout, hiding the warning that diagnoses it.
`tools/ci/test-resparsify-testdata.sh` counts the resolutions rather than
timing the run.

## Image Notes

The `docs/image_notes/` directory documents which test images exposed
specific quirks or implementation details. When a test image reveals
unexpected qemu-img behavior that requires compatibility work, create a
markdown file documenting:

- The specific values that revealed the behavior
- How qemu-img handles the case
- How instar now handles it
- Links to relevant quirks documentation

See [Image Notes](/components/instar/image_notes/README/) for existing documentation.

## Adding New Test Images

Use the `/instar-add-test-image` skill for guided assistance, or manually:

1. Add the image to `instar-testdata` repository
2. Add entry to `tests/manifest.json`
3. For safe images: add scenario to `test_info_safe.py`
4. For malicious images:
   - Create expected output file in `tests/expected_outputs/`
   - Add scenario to `test_info_malicious.py`
5. If the image exposes new quirks: create `docs/image_notes/<image-id>.md`

## Test Image Generation

Synthetic test images that cannot be created by `qemu-img` are built
by scripts in `scripts/`, as are a few small `qemu-img` images whose
structure or contents the tests need to be exactly known:

- `create-vhd-testdata.sh` — Fixed VHD (disk_type=2); differencing
  VHD (disk_type=4) and differencing VHDX (HasParent) as type-only
  markers with no parent reference, via qemu-img patching; real VHD
  and VHDX differencing chains (parent, aligned and mixed children, a
  third differencing level over one child per format, and each
  chain's intended composed raw image) via Python struct packing
  against the published VHD and VHDX
  structure layouts; and six adversarial
  parent-locator VHDs (absolute path, relative traversal, UNC, URL,
  an over-long unterminated parent name, and mutually conflicting
  locator entries) that are structurally valid and hostile only in a
  path string; and five images written by the host `qemu-img`: fixed
  VHDX of 16M (two whole 8 MiB blocks) and 17M (a partial final
  block), each with the default `block_state_zero` and with
  `block_state_zero=off`, where the `off` ones carry known data
  written with `qemu-io` (0x11 at 0 and 0x22 at 12M; 0x33 at 0 and
  0x44 in the last 64 KiB), and a dynamic VHDX of 131041M with 1 MiB
  blocks, whose BAT exactly fills its region, the geometry #626 was
  about, in 8 MiB on disk. Each of the five must keep the structure of its
  case in `tests/helpers/qemu_pins.py`, which
  `tests/test_vhdx_fixed_fixtures.py` checks. It takes two output
  directories, `create-vhd-testdata.sh [output-dir] [audit-dir]`,
  because the six adversarial fixtures belong in `custom/audit/` and
  everything else in `custom/format-coverage/`. Given one argument the
  audit directory becomes `<output-dir>/audit`, so a scratch run
  writes everything under the directory it was given rather than
  sending twenty files to the scratch tree and six into the real
  testdata checkout. Every file it writes is byte-reproducible except
  the nine VHDX ones, where `qemu-img` stamps fresh GUIDs on each run;
  each is therefore skipped when it already exists, and rebuilding any
  of them needs `REGEN_VHDX=1`. The five qemu-written images are
  independent of each other and of the chains. The parent, the child
  and the grandchild must be committed together when they are rebuilt:
  each of the upper two records the DataWriteGuid of the one below it,
  so a regenerated parent invalidates both images above it. The
  generator re-checks both of those links on every run, including the
  runs that rebuild nothing, so a half-finished regeneration fails
  there rather than in the test suite.
- `create-vmdk-testdata.sh` — Binary VMDK4 with multi-extent descriptor
- `create-luks-testdata.sh` — LUKS v1 containers with inner formats
- `create-native-luks-testdata.py` — LUKS v1/v2 with known encrypted
  content (v1 raw, v2 Argon2id, v1 wrapping QCOW2)
- `create-qcow2-luks-testdata.sh` — QCOW2 with LUKS encryption (crypt_method=2)
- `create-check-testdata.sh` — QCOW2 images with specific corruptions

`tests/test_vhdx_fixed_fixtures.py` checks each of the five
qemu-written fixtures against the structure pin, reads the four fixed
ones through their BAT to check they hold exactly the data the
generator wrote (needing neither qemu nor instar, since both would
agree on an image whose writes never landed), then runs instar's
read operations on them (and on some fixed and convert-built images
made at test time) against `qemu-img`'s answers. Images at the 131041M
geometry get only `info`, `check`, `map` and `measure`, since a full
convert or compare would read 128 GiB; `measure` is compared on
`fully-allocated` only, because instar and `qemu-img` count a VHDX
source's allocation differently. The committed dynamic image at that
geometry is also converted to qcow2, which walks its all-`ZERO` BAT
without reading 128 GiB. A fixed `block_state_zero=off` image of
4608.5M with 1 MiB blocks, whose partial last block lies past the first
chunk, gets the same four operations; `qemu-img` cannot open it (see
"VHDX partial last block past the first chunk" in
[quirks/image-structure.md](/components/instar/quirks/image-structure/)), so its oracle is the size it was created with,
and a separate test requires the host `qemu-img check` to keep exiting
2 on it. The 17M fixture's partial last block is also checked cut short
in the file and cut off at its start, both of which `check` must report
as corrupt, and whole, where `check` must report the image as ending at
the end of the file. Its `KNOWN_READ_FAILURES` table is empty, because
instar reads every image there as `qemu-img` does; it is kept for the
next regression, whose entry must still fail with its recorded message
until the fix lands, and one that starts passing fails the test, asking
for the entry to be removed.

Most adversarial and CVE-reproducer image generation scripts live in
`instar-testdata/scripts/` (the private testdata repository), not in
the public `instar/scripts/` directory, and include scripts for
compression bombs, circular/deep chains, integer overflow headers,
boundary values, format confusion, and CVE reproducers.
`create-vhd-testdata.sh` above is the one public exception: its
adversarial parent-locator fixtures live alongside its differencing
chains so that both share one generator and one structure pin.

Generated images live in `../instar-testdata/custom/format-coverage/`
and `../instar-testdata/custom/audit/` (adversarial images).
The test manifest (`tests/manifest.json`) references them with
`generated_by` and `skip_qemu_img: true`.

**Adversarial test images:** Generated by scripts in `instar-testdata/scripts/`
(compression bombs, circular/deep chains, integer overflow headers, boundary
values for refcount order, virtual size, grain size, dual headers, BAT entries,
polyglot files, truncated headers, VMDK descriptor attacks, CVE reproducers).
Images live in `../instar-testdata/custom/audit/`. Scripts that generate
adversarial or CVE-reproducer images must always be placed in the private
`instar-testdata` repository, never in the public `instar/scripts/` directory.

**LUKS test images:** Synthetic LUKS headers (luks-v1, luks-v2) are
generated by `scripts/create-luks-headers.py` for header parsing tests.
Real LUKS containers (luks-v1-raw-gpt, luks-v1-qcow2) are created by
`scripts/create-luks-testdata.sh` using cryptsetup, with known test
passphrases stored in the manifest. The `luks-v1-aes-xts` test image is
built by `scripts/create-native-luks-testdata.py` (no root required) with
known encrypted content for conversion testing. The `luks-v2-aes-xts`
test image is built by `scripts/create-native-luks-v2-testdata.py` with
low-memory Argon2id parameters for LUKS v2 conversion testing. The
`luks-v1-qcow2-inner` test image is created by
`scripts/create-luks-qcow2-inner-testdata.sh` for testing LUKS containers
wrapping QCOW2 images. LUKS-in-QCOW2 test images are created by
`scripts/create-qcow2-luks-testdata.sh`. These use `skip_qemu_img: true`
since qemu-img cannot inspect inside LUKS without a secret object.

## File Sparseness and Git

**Classification: Safe Quirk** (environmental, not a qemu-img behavior)

### Observed Behavior

qemu-img's reported "disk size" depends on the actual allocation of sparse
files on disk. When disk images are transferred through git (clone, fetch),
sparse holes may be filled with zeros, increasing the reported disk size.

For example, the `iotest-dynamic-1G.vhdx` file:
- Original (sparse): disk size 66.1 MiB
- After git clone: disk size 100 MiB (holes filled with zeros)
- After `fallocate -d`: disk size 66.1 MiB (holes restored)

### Root Cause

Git stores file contents as blobs and does not preserve sparse file semantics.
When git writes a file during checkout, it writes all bytes sequentially,
effectively "filling in" sparse holes with actual zero bytes. This increases
the file's allocated blocks on disk.

### CI/Testing Implications

Test baselines are generated with sparse files. When the testdata repository
is cloned in CI, the files may lose sparseness, causing disk_size mismatches.

### Solution

After cloning the testdata repository, restore sparse holes using
`cp --sparse=always` which is more robust than `fallocate -d`:

```bash
find downloaded/ -type f \( \
    -name "*.qcow2" -o \
    -name "*.vmdk" -o \
    -name "*.vhd" -o \
    -name "*.vhdx" -o \
    -name "*.img" \
\) -print0 | while IFS= read -r -d '' file; do
    cp --sparse=always "$file" "$file.sparse"
    mv "$file.sparse" "$file"
done
```

**Why `cp --sparse=always` instead of `fallocate -d`?**

`fallocate -d` (FALLOC_FL_PUNCH_HOLE) can only punch holes in contiguous
zero-filled regions that are aligned to filesystem block boundaries. Files
with partial zero blocks (blocks containing mostly zeros but a few non-zero
bytes) cannot have those regions converted to holes.

`cp --sparse=always` reads the file content and writes a new file, skipping
zero-filled blocks entirely. This correctly handles files with complex sparse
patterns where `fallocate -d` would leave extra blocks allocated.

### Test Framework Handling

Even with `cp --sparse=always`, re-sparsified files may not have identical
block allocation patterns to the original. Different filesystems, kernel
versions, or sparse detection algorithms can result in significantly different
allocation patterns.

For this reason, the test comparison framework (`tests/helpers/comparators.py`)
**looks up the actual disk size** from the filesystem at test time using
`os.stat().st_blocks * 512` and substitutes this value into the expected
output before comparison. This ensures:

1. Tests compare against the filesystem's actual view of the file
2. No reliance on potentially stale baseline values for disk size
3. Exact matching instead of arbitrary tolerance thresholds

This approach is more scientifically correct than using tolerance, because:
1. `actual-size` reflects filesystem allocation, not image content
2. We're testing that instar correctly reports what the filesystem says
3. Both instar and the test framework query the same filesystem state

### Note

This is not a qemu-img quirk per se, but rather a filesystem/git interaction
that affects qemu-img output consistency in CI environments.

## Test Image Coverage

### Current Test Images by Format

#### QCOW2 Images (25+)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| cirros-qcow2 | CirrOS minimal cloud image | safe | Production-like |
| qcow2-v2 | QCOW2 version 2 (compat=0.10) | safe | Version 2 format |
| qcow2-extended-l2 | Extended L2 entries | safe | Subcluster allocation |
| qcow2-zstd | ZSTD compression | safe | Compression type |
| qcow2-lazy-refcounts | Lazy refcounts enabled | safe | Crash-consistent mode |
| qcow2-min-cluster | 512-byte cluster size | safe | Parser stress test |
| qcow2-max-cluster | 2MB cluster size | safe | Parser stress test |
| qcow2-refcount-bits-64 | 64-bit refcount width | safe | Refcount edge case |
| qcow2-refcount-bits-1 | 1-bit refcount width | safe | Refcount edge case |
| qcow2-overlay-chain | Overlay with backing file | safe | Backing chain |
| qcow2-base-for-chain | Base image (no backing) | safe | Backing chain base |
| sf-vda | Shaken Fist production overlay | safe | Large cluster, 30GB virtual |
| sf-vda-backing | Shaken Fist production base | safe | Large cluster |
| debian-12-sfagent | Debian 12 production image | safe | Cloud image |
| aurel32-* | Historic Debian images (4) | safe | Various architectures |
| chain-top-qcow2 | Three-layer backing chain | safe | Cross-format chain |
| chain-middle-qcow2 | QCOW2 with VMDK backing | safe | Cross-format chain |
| qcow2-dirty | Dirty bit set | safe | Unclean shutdown |
| qcow2-corrupt | Corrupt bit set | safe | Corrupt flag |
| qcow2-backing-textfile | Backing file to text file | malicious | CVE-2015-5163 |
| qcow2-backing-etc-passwd | Backing file to /etc/passwd | malicious | CVE-2015-5163 |
| qcow2-backing-garbage | Backing file to garbage | malicious | CVE-2015-5163 |
| qcow2-external-data-file | External data file feature | malicious | CVE-2024-32498 |
| qcow2-unknown-features | Unknown feature bit set | malicious | Unknown features |

#### VMDK Images (8)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| plaso-vmdk | MonolithicSparse VMDK | safe | Basic VMDK |
| vmdk-multi-partition | Multi-partition VMDK | safe | Multiple partitions |
| vmdk-streamoptimized | streamOptimized VMDK | safe | OVA/OVF format |
| vmdk-v3 | VMDK version 3 | safe | Native version 3 |
| vmdk-multi-extent | Binary VMDK4 with two extent lines | safe | Multi-extent detection |
| chain-base-vmdk | VMDK base for chain test | safe | Cross-format chain |
| vmdk-path-traversal | Path traversal in extent | malicious | /etc/passwd reference |
| vmdk-no-extents | Missing extent declarations | malformed | Invalid descriptor |

#### VHD/VPC Images (6)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| hyperv-dynamic-vhd | Hyper-V 2012 R2 VHD | safe | Dynamic allocation |
| virtualpc-vhd | Virtual PC VHD | safe | Different creator |
| vhd-d2v-zerofilled | Disk2VHD zerofilled VHD | safe | Zerofilled |
| vhd-fixed | Fixed VHD (disk_type=2) | safe | Fixed allocation |
| vhd-differencing | Differencing VHD (disk_type=4) | safe | Differencing type |
| afl-vhd-max-table-entries | AFL-discovered malformed | malformed | Error handling |

#### VHDX Images (2)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| qemu-vhdx | QEMU iotest VHDX | safe | Dynamic disk |
| vhdx-disk2vhd | Disk2VHD created VHDX | safe | Different creator |

#### VDI Images (10)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| vdi-simple | Basic VirtualBox VDI, 10 MiB dynamic, empty | safe | Format detection + convert-from baseline |
| vdi-data-dynamic | 8 MiB dynamic VDI, data at 2 MiB and 5 MiB | safe | Allocation-order block map; one entry patched to discarded (0xfffffffe) |
| vdi-static-data | 3 MiB static (pre-allocated) VDI | safe | Identity block map, data pattern in the middle block |
| vdi-odd-size | 2 MiB dynamic VDI, disk_size patched to 1048577 | safe | Pins the round-up-to-512 rule (qemu reports 1049088); oslo divergence |
| vdi-bmap-past-eof | 8 MiB dynamic VDI, one entry ~256 MiB past EOF | safe | Pins the past-EOF zero-fill rule |
| vdi-bad-version | Version patched to 2.0 | malformed | Refused at open (unsupported version) |
| vdi-unaligned-bmap | offset_bmap patched to 0x201 | malformed | Refused (block-map offset not 512-aligned) |
| vdi-wrong-blocksize | block_size patched to 512 | malformed | Refused (block size must be the hard-fixed 1 MiB) |
| vdi-nonnull-parent | Nonzero byte in uuid_parent | malformed | Refused (VDI has no backing-file support) |
| vdi-too-many-blocks | blocks_in_image patched to 0xffffffff | malformed | Refused (exceeds qemu's max of 536870784) |

#### QED Images (1)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| qed-simple | QED format image | safe | `info` byte-parity with qemu-img; every other op refused by policy — not because qemu deprecates QED (it doesn't) |

#### QCOW1 Images (12)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| qcow1-data | 2 MiB QCOW1, default 4 KiB clusters, data in scattered guest clusters 0/5/17/100/300/511 | safe | Two-level uncompressed L1/L2 lookup baseline |
| qcow1-compressed | `convert -c` twin of qcow1-data, same content via raw-DEFLATE clusters | safe | Compare-identical to qcow1-data; pins the `qemu-img convert -c -O qcow` exit-1-despite-valid-output quirk (validated by roundtrip, not rc) |
| qcow1-backing-base | 1 MiB QCOW1 backing base, no backing file, guest clusters 0..4 filled | safe | Base of the qcow1-backing overlay pair |
| qcow1-backing | Overlay created with `-b qcow1-backing-base.qcow -F qcow` (relative name); create-with-backing uses 512-byte clusters | safe | Backing-chain fall-through and small-cluster (512 B) walk coverage; two overlay clusters mask the base, the rest read through |
| qcow1-encrypted | qcow1-data byte-patched to crypt_method=1 (AES-128-CBC) | safe | First baseline carrying the `encrypted: yes` info line; data ops refuse cleanly |
| qcow1-past-eof | qcow1-data with one data-cluster's L2 entry redirected ~4 GiB past EOF | safe | Pins past-EOF zero-fill (no 8.1.x window, version-stable) |
| qcow1-odd-size | 1 MiB QCOW1, header size u64 byte-patched to the odd value 1048577 | safe | Pins truncate-down to `total_sectors*512` = 1048576 (opposite of VDI's round-up); oslo.utils reads the field verbatim, a real vsize divergence |
| qcow1-bad-cluster-bits | cluster_bits (offset 32) patched to 17 (outside [9,16]) | malformed | Refused at open ("Cluster size must be between 512 and 64k") |
| qcow1-bad-l2-bits | l2_bits (offset 33) patched to 14 (outside [6,13]) | malformed | Refused at open ("L2 table size must be between 512 and 64k") |
| qcow1-huge-size | size (offset 24) patched to 562949951324161, the empirically-pinned smallest refused "Image too large" boundary | malformed | Refused at open ("Image too large") |
| qcow1-crypt-invalid | crypt_method (offset 36) patched to 2 (>= 2 unsupported) | malformed | Refused at open ("invalid encryption method in qcow header") |
| qcow1-backing-name-too-long | backing_file_offset nonzero, backing_file_size (offset 16) patched to 1024 (> 1023) | malformed | Refused at open ("Backing file name too long") |

#### Parallels Images (11)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| parallels-v1 | QEMU iotests image, old "WithoutFreeSpace" magic | safe | nb_sectors masked to low 32 bits |
| parallels-v2 | QEMU iotests image, new "WithouFreSpacExt" magic | safe | Full-width nb_sectors |
| parallels-data-v2 | 2 MiB v2 image, 64 KiB clusters, data in guest clusters 1/3/5/7 | safe | Two BAT entries and their data clusters swapped; pins non-contiguous/non-monotonic BAT decode |
| parallels-data-v1 | parallels-data-v2 rewritten to the v1 magic, every nonzero BAT entry multiplied by tracks | safe | Pins off_multiplier==1 and the v1 32-bit nb_sectors mask; reads identically to the v2 twin |
| parallels-inuse | parallels-data-v2 with `inuse` (offset 44) set to 0x746f6e59 | safe | Opened-dirty header; pins never-refuse-on-dirty (RO opens succeed) |
| parallels-bat-past-eof | 2 MiB v2 image, one guest cluster's BAT entry ~64 GiB past EOF | safe | Pins past-EOF zero-fill; also the fixture behind the qemu 8.1.0-8.1.5 open-refusal window (see quirks.md) |
| parallels-cluster-4k | 256 KiB v2 image, `-o cluster_size=4096` (tracks=8), scattered data clusters | safe | Pins small-cluster chunk-boundary handling |
| parallels-zero-tracks | tracks (offset 28) patched to 0 | malformed | Refused at open ("Zero sectors per track") |
| parallels-huge-tracks | tracks patched to 4186128 (> INT32_MAX/513) | malformed | Refused at open ("Too big cluster") |
| parallels-huge-catalog | bat_entries (offset 32) patched to 0x40000000 (> INT_MAX/4) | malformed | Refused at open ("Catalog too large") |
| parallels-ext-bad-magic | ext_off (offset 56) points at a zeroed in-file sector | malformed | Refused at open (bad format-extension magic) |

#### Bochs Images (1)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| bochs-growing | QEMU iotests `empty.bochs`, growing-mode image | safe | Detect + info test |

#### cloop Images (1)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| cloop-simple | QEMU iotests `simple-pattern.cloop`, V2.0 magic | safe | Detect + info test |

#### DMG Images (16)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| dmg-simple | Minimal valid 4 MiB UDIF, UDZO/zlib chunks + koly trailer | safe | Content-based trailer detection; convert/compare/dd/bench read baseline |
| dmg-mixed | ~2 MiB UDIF, one mish mixing zero + raw + zlib + ignore chunks plus a comment and terminator entry | safe | Full chunk-type mix in one table; byte-parity convert |
| dmg-multipart | 1 MiB UDIF composed of two mish blocks at absolute sectors (`out_offset`) | safe | Convert equals the concatenation of the two zlib parts |
| dmg-rsrc-fork | 512 KiB UDIF using the OLD resource-fork chunk-table path (`RsrcForkLength != 0`, `XMLLength = 0`) | safe | Pins the non-XML chunk-table source; byte-parity convert |
| dmg-gap | UDIF whose koly `SectorCount` (16) exceeds mish coverage (8 sectors) | safe (error-parity fixture) | `info` succeeds both sides (vsize 8192); `convert`/`dd` FAIL both sides (qemu EIO on the uncovered tail, instar a clean gap refusal) — never byte-parity |
| dmg-truncated-koly | koly magic present but trailer cut short | malformed | No valid 512-byte trailer at any candidate offset |
| dmg-sectorcount-negative | Valid koly trailer, SectorCount top bit set | malformed | Collapses koly *detection* to `unknown`; raw pass-through on the small container, exempted from the #444 gate |
| dmg-sectorcount-huge | Valid koly trailer, absurd-but-positive SectorCount | malformed | 128 PiB reported vsize, matches qemu |
| dmg-no-chunk-table | Valid koly trailer, RsrcForkLength and XMLLength both zero | malformed | `skip_qemu_img`: qemu's clean EINVAL (no chunk source at all, never reaches table-build) — distinct from dmg-empty-table's segfault shape |
| dmg-chunk-len-over | One zlib chunk with `comp_len` = 64 MiB + 1 | malformed | qemu refuses at open ("larger than max (67108864)"); instar refuses typed at reader init |
| dmg-sc-over | One raw chunk with `sector_count` = 131073 (raw is not cap-exempt) | malformed | qemu refuses at open ("larger than max (131072)"); instar refuses typed at reader init |
| dmg-codec-bzip2 | One real bzip2 (UDBZ, `0x80000006`) chunk | malformed | `skip_qemu_img`: qemu behaviour is build-dependent (decodes on static 6.0.0 and host 10.0.11; EIO elsewhere) — instar issues a typed UDBZ refusal |
| dmg-codec-lzfse | One lzfse (ULFO, `0x80000007`) chunk | malformed | No qemu build in the matrix ships lzfse (dropped at open, EIO on read); instar issues a typed ULFO refusal |
| dmg-codec-adc | One ADC (UDCO, `0x80000004`) chunk | malformed | qemu enum-names ADC but never implements it (dropped, EIO); instar issues a typed UDCO refusal |
| dmg-overcap-chunk | One qemu-legal zlib chunk, `sector_count` 8192 (4 MiB uncompressed) — under qemu's 131072-sector cap but over instar's 4096-sector (2 MiB) staging cap | malformed (capacity-divergence fixture) | qemu CONVERTS it fine on every version (md5 `dd8d16c0...`); instar refuses typed |
| dmg-empty-table | Valid koly + well-formed XML plist whose single `<data>` block decodes to a mish with a corrupted magic, so qemu parses ZERO chunks | malformed | The true qemu zero-chunk-table NULL-deref: `info` succeeds (rc 0), but convert/read SIGSEGVs (rc 139) on every qemu build tested; instar refuses cleanly at init. Shipped upstream-report reproducer |

#### LUKS Images (9)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| luks-v1 | LUKS v1 header (synthetic) | safe | Header parsing test |
| luks-v2 | LUKS v2 header with JSON metadata (synthetic) | safe | JSON metadata parsing |
| luks-v1-raw-gpt | LUKS v1 wrapping GPT raw image | safe | Inner format detection (raw) |
| luks-v1-qcow2 | LUKS v1 wrapping QCOW2 image | safe | Inner format detection (qcow2) |
| luks-v1-aes-xts | LUKS v1 with known encrypted content | safe | Native LUKS v1 conversion test |
| luks-v2-aes-xts | LUKS v2 with low-memory Argon2id | safe | Native LUKS v2 conversion test |
| luks-v2-raw-gpt | LUKS v2 wrapping GPT raw image | safe | Argon2id decryption test |
| luks-v1-qcow2-inner | LUKS v1 wrapping QCOW2 inner image | safe | LUKS-wrapping-QCOW2 conversion |
| qcow2-luks | QCOW2 v3 with LUKS encryption (crypt_method=2) | safe | LUKS-in-QCOW2 conversion test |

#### ISO Images (1)

| Image ID | Description | Safety | Key Features |
|----------|-------------|--------|--------------|
| iso-simple | Basic ISO 9660 image | safe | Format detection test |

#### RAW Images (12)

| Image ID | Description | Safety | Partition Table |
|----------|-------------|--------|-----------------|
| raw-mbr-partitioned | MBR partition table | safe | MBR |
| raw-gpt-partitioned | GPT partition table | safe | GPT |
| raw-fat-no-partition | FAT16 without partition table | safe | None (requires --unsafe-quirks) |
| raw-sparse-empty | Sparse 100MB file | safe | None (requires --unsafe-quirks) |
| raw-zeros-1mb | 1MB zeros | safe | None (requires --unsafe-quirks) |
| raw-mbr-truncated | Truncated MBR | malformed | Invalid |
| raw-gpt-truncated | Truncated GPT | malformed | Invalid |
| raw-mbr-corrupted | Valid signature, garbage entries | malformed | Invalid |
| raw-random-garbage | Random bytes | malformed | None |
| raw-misleading-header | QCOW2 magic but invalid | malformed | None |
| raw-minimal-1byte | 1-byte file | malformed | None |
| raw-qcow2-magic-wrong-offset | QCOW2 magic at offset 512 | malformed | None |

### Remaining Test Images to Create

#### High Priority - Security Relevant

All high-priority test images have been created (qcow2-encrypted-aes,
qcow2-luks).

---
