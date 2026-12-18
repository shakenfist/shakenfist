# Testing: qemu-img versions and baselines

How the suite models the qemu-img version a distro ships, and the
recorded per-version baselines it compares against. Part of
[testing](/components/instar/testing/).

## qemu-img version profiles and the distro matrix

instar emulates the `qemu-img` build installed on the host so its output
is byte-identical to the real tool. Two mechanisms cooperate:

**Runtime model (`src/vmm/src/version.rs`).** instar runs
`qemu-img --version`, parses `major.minor.patch`, and derives just two
booleans: `include_child_node` (qemu ≥ 8.0 adds the `Child node '/file'`
section) and `include_dirty_flag` (qemu ≥ 6.1 exposes the dirty flag).
If qemu-img is absent it falls back to the newest profile. `--qemu-version`
overrides detection.

**Baseline profiles (instar-testdata).** Because qemu changed some output
*within* stable series, `expected-outputs/<command>/version-map.json`
records several empirical profiles (e.g. `profile-6-1-0`, `profile-7-2-19`,
`profile-8-0-0`, `profile-8-1-0`, `profile-10-0-0`, `profile-10-2-0`) and a
`version_to_profile` map from full version strings to profile names.

**Selecting a profile for the host qemu.** `base.py`
`get_profile_for_installed_qemu` / `_pick_baseline_version_dir` resolve
the host version against the map with **full major.minor.patch matching**
(`_select_version_match`): exact match, else the highest enumerated
version ≤ the host within the same `major.minor`, else the highest
version ≤ the host overall. A `{major}.{minor}.` *prefix* match (the
previous behaviour) could not tell `7.2.0` (profile-6-1-0) from `7.2.22`
(profile-7-2-19) and mis-selected on any 7.2.19+ host such as Debian 12.
The single-qemu-version CI never exposed this; the distro matrix does.

**A profile where qemu-img itself refused the image is skipped, not
compared.** `test_info_safe` reads each baseline's `meta.json` and drops the
scenario when it records a non-zero `return_code`: there is no output parity to
assert against a refusal, and instar may deliberately not refuse. This is not a
malformed-fixture mechanism — those are excluded earlier, by safety class. It
exists because a *safe* fixture can be refused by only some qemu versions:
`parallels-bat-past-eof` is opened and zero-filled by every version except
8.1.0 through 8.1.5, which refuse a past-EOF BAT entry at open, a regression
closed again in 8.2.0. instar zero-fills uniformly, so on those two versions
there is a real, recorded divergence and nothing to compare. The mechanism is
deliberately general rather than special-casing that image, because a
version-gated open refusal is a property of qemu's history, not of one fixture,
and the next one should cost a baseline regeneration rather than a test change.
Such a fixture usually also forces its own profile bucket, as this one forced
`profile-8-1-0`, so the refusing versions do not contaminate a shared baseline.

**Portable vs version-specific tests.** `test_info_safe` and the
`--qemu-version` baseline suites (create/resize/amend/commit/bitmap)
drive instar with an explicit version per profile and compare to the
stored baseline — they are qemu-version-independent and pass identically
on every distro. The live-oracle suites (`test_convert`, `test_compare`,
`test_dd`, `test_check_*`, `test_map`, `test_measure`,
`test_oslo_crossval`) use the host's real qemu-img as the differential
oracle and pick their comparison profile from the detected version, so
they are the ones the matrix actually exercises.

**The CI matrix (`tools/probe-qemu-versions.sh`).** The `qemu-img`
version each matrix distro ships, and the profile it selects:

| Distro | `qemu-img --version` | Profile |
|--------|----------------------|---------|
| Debian 12 (bookworm) | 7.2.22 | `profile-7-2-19` |
| Debian 13 (trixie)   | 10.0.11 | `profile-10-0-0` |
| Ubuntu 22.04 (jammy) | 6.2.0  | `profile-6-1-0` |
| Ubuntu 24.04 (noble) | 8.2.2  | `profile-8-0-0` |
| Fedora latest        | 10.2.2 | `profile-10-2-0` |
| Rocky/RHEL 9         | 10.1.0 | `profile-10-0-0` |
| Rocky/RHEL 10        | 10.1.0 | `profile-10-0-0` |

Run `tools/probe-qemu-versions.sh` to refresh this table (it pulls each
image and prints its `qemu-img --version`). Rocky 10 is pulled from the
`rockylinux/rockylinux` org repo — the Docker Official `rockylinux`
library stops at 9. Regression tests pinning the parser and the selection
rule against these exact strings live in `tests/test_version_detection.py`
and `src/vmm/src/version.rs`.

**Profile selection is not the whole story.** Debian 12's 7.2.22 is the
only distro whose `major.minor` (7.2) transitions profile mid-series (at
7.2.19), so it is the only one the full-version fix re-points, and the
profile-6-1-0 vs profile-7-2-19 baselines differ *only* in normalised
fields (disk size, vmdk cid). Running the live-oracle suites against
every distro's real qemu-img (via
`tools/test-package-functional.sh`) then found divergences the baseline
comparison never could — see below.

**Known divergences (found 2026-08-09, fixed 2026-08-10).**
instar used to hard-code its newest-qemu behaviour for three things, so
it diverged on every distro shipping an older qemu. All three are now
version-gated:

| Divergence | Affected distros | Boundary | Status |
|------------|------------------|----------|--------|
| `map --output=json` emitted `compressed` unconditionally | Debian 12 (7.2.22), Ubuntu 22.04 (6.2.0) — 19 tests each | **8.2.0** (absent at 8.1.5) | Fixed: gated on `include_map_compressed` |
| `map --output=json` emitted `present` unconditionally | none in the matrix (oldest is 6.2.0) | **6.1.0** (absent at 6.0.1) | Fixed: gated on `include_map_present` |
| `snapshot -l` used the newer column layout unconditionally | Debian 12, Ubuntu 22.04, Ubuntu 24.04 (8.2.2) | **9.0.0** (8.2.2 is old-form) | Fixed: gated on `snapshot_underscored_columns` |
| Every VHD instar wrote declared a size its CHS geometry did not cover, so qemu < 10.0 read it short and truncated the tail | Debian 12, Ubuntu 22.04, Ubuntu 24.04, RHEL 9 | reader default changed at **10.0.0** | Fixed: the writer now stamps creator app `qem2` |

The third was not an output-format divergence at all but silent data
loss in the VHD writer, found because the qcow1→vpc test compares a
flattened round-trip. See `docs/quirks/output.md` ("VHD Virtual Size
Calculation") and the plan.

One divergence remains documented rather than fixed: instar applies the
qemu 10.0+ VHD size rule to VHDs with an *unrecognised* creator app,
where a pre-10.0 qemu-img would use the CHS product. It needs an image
whose creator app is outside the known table and whose CHS disagrees
with its disk_size, and no such image exists in the corpus. The rule is
evaluated guest-side, so gating it would mean widening the guest ABI.

**How the boundaries were measured.** instar-testdata ships 80 static
per-version `qemu-img` builds at `qemu-img-binaries/x86_64/<version>/`,
covering 6.0.0 to 10.2.0. Run the real binary rather than reasoning
from the version map or from qemu source — two of the three boundaries
above were initially recorded wrongly from indirect evidence:

```bash
TD=../instar-testdata
$TD/qemu-img-binaries/x86_64/8.1.5/qemu-img map --output=json image.qcow2
$TD/qemu-img-binaries/x86_64/9.0.0/qemu-img snapshot -l image.qcow2
```

Both `map` and `snapshot` accept `--qemu-version` (as `info` already
did), so both sides of every boundary are exercisable on the dev host
rather than only inside the matrix.

**Cross-profile baseline tests.** The ordinary baseline tests compare
only against the profile matching the *installed* qemu-img, so a
single-version host checks exactly one side of every boundary — which
is how the `compressed` divergence survived to the distro matrix.
`TestMapCrossProfile` drives `--qemu-version` for every profile the
version map declares and compares against that profile's own
baselines, so a new boundary is caught wherever the suite runs. It
immediately found one the matrix could not: `map --output=json` gained
`present` in 6.1.0, and no matrix distro is old enough to notice.

**qemu capability is not the same as qemu version.** Distro qemu builds
do not all carry the same block drivers, and the version-profile model
says nothing about this. RHEL-family `qemu-kvm` (Rocky/RHEL 9 and 10) is
built **without** the `qed`, `qcow` (qcow1), `parallels`, `dmg`, `bochs`
and `cloop` drivers that Debian's `qemu-utils` carries — so on those
distros qemu-img cannot act as the differential oracle for those formats
at all. Tests that need such an oracle call
`skip_unless_qemu_supports(fmt)` (`tests/base.py`), which probes the
driver by opening a nonexistent file with an explicit format and looking
for `Unknown driver`; tests that exercise instar alone (the check-refusal
and adversarial suites) keep running there. Detect capability this way
rather than from `qemu-img --help`, whose "Supported formats:" line qemu
10.x no longer prints. `vmdk` is not one of the omitted drivers, so the
split VMDK tests meet no new capability gap on the RHEL legs.

**The distro matrix covers the split VMDK work without a job of its own.**
The merge-queue selection (`test-container-matrix-queue` in the `Makefile`)
is the whole suite less the malicious-image and benchmark sets and six
named VHD conversion tests, the last of which moved to the nightly
selection for their cost. Every split VMDK module -- check, info,
convert, measure and the create pins -- therefore runs on all seven distros
(Debian 12 and 13, Ubuntu 22.04 and 24.04, Fedora, Rocky 9 and Rocky 10)
on every merge. The pins add a check no baseline can:
`test_host_qemu_img_matches_nearest_pin` (`tests/test_qemu_create_pins.py`)
runs each pinned create case against the leg's *own* `qemu-img` and
compares it with the nearest pinned build at or below that version, so a
distribution that patches qemu's VMDK or VHDX writer shows up as a
difference on that leg alone.

The run-integrity rules below are enforced by the guard described in
[running.md](/components/instar/testing/running/).

**A truncated run must never look green.** subunit v2 refuses to write a
packet larger than ~4MB, so a failing assertion that renders a
multi-megabyte image buffer raises `ValueError: Length too long` and
kills the stestr worker. Every test still queued on that worker silently
never runs, and stestr exits 0 if nothing else failed — a partial run
that reports as a pass (one Rocky run "passed" having executed 454 of
3253 tests). Two defences: compare image buffers with
`assert_bytes_identical` (`tests/base.py`), which reports sizes and the
first differing offset rather than the buffers, and
`tools/test-package-functional.sh`, which fails the run outright on the
crash marker, on any worker reporting `N/A` elapsed time, or on a run
that executed fewer tests than `stestr list` found for the same
selection. That floor is derived per selection rather than being a
written-down total, so it covers the merge queue's half of the suite and
the nightly's six tests as well as an unselected full run; a constant
could only ever check the last of those, and drifted every time a test
was added.

**Nor must a run where everything skipped.** A skip reports a result, so
it counts towards stestr's `Ran:` total, which means the floor above is
satisfied by a selection in which every test skipped exactly as by one
in which every test executed. That is reachable: every test in the
nightly's six calls `skipTest` when its VHD fixture is missing, so one
absent file would give a green leg that tested nothing. So
`tools/test-package-functional.sh` also fails when `Ran:` minus
`Skipped:` is zero, and prints the executed count on every run. The rule
is "nothing executed at all" rather than a minimum fraction executed,
deliberately: skips are a property of the distro rather than of the
change — the EL streams with no `qemu-storage-daemon` skip the whole
bitmap oracle set, and the full suite legitimately skips hundreds — so
any fraction tight enough to catch a real loss on Debian would fail
Rocky on a good night. One consequence worth knowing before it surprises
you: a hand-run `--select` whose every case skips on this distro now
fails rather than passing.

## Cross-version qemu-img baselines

`instar-testdata` ships a per-qemu-version baseline matrix
generated by `make baselines-info` / `make baselines-check` /
`make baselines-measure` (and aggregated via `make baselines`),
plus a `create-info-json` matrix produced by
`python scripts/generate-baselines.py --command create`, and a
`dd-info-json` matrix (produced by `--command dd`) recording the
`qemu-img info` JSON of the dd output for each `(format, window)`
case across all 80 qemu-img versions
(`instar-testdata/expected-outputs/dd-info-json/`).
Each command writes recorded stdout / stderr / exit-code triples
to `expected-outputs/<output-type>/[bucket/]<version>/<image-id>.{stdout,
stderr,meta.json}`, then `make profiles` deduplicates them into
profile buckets via `scripts/detect-profiles.py`. instar's
integration tests select the matching baseline for the locally
installed qemu-img version. Currently 80 versions are covered
(6.0.0 through 10.2.0). The measure baselines additionally use
a `_size/` pseudo-bucket for `--size`-mode invocations that have
no source image, and a `__<target>` suffix on source-image
filenames to record both `-O raw` and `-O qcow2` measurements
of the same image. The create baselines bucket by target format
(`create-info-json/<target>/<version>/<case-name>.{stdout,…}`)
and run a two-step pipeline (`qemu-img create` then `qemu-img
info --output=json`) — the recorded artefact is the info JSON
on the produced fixture, not create's own log line. Case names
like `1M-default` recur under every target, so `detect-profiles.py`
names create-info-json's derived profile files `<target>-<case>`;
flattening them under bare names silently discarded four of the
five targets until 2026-08-11. Output types whose case names
already encode the target (dd, map, measure, snapshot-list) are
left unprefixed, so the prefix is decided per output type rather
than per file and a consumer can always build the name it wants
from `(target, case)`. Per-
invocation random fields (vmdk `cid` / `parent-cid`, vhdx
header-id) prevent dedup from collapsing duplicate-output
versions, so each version gets its own profile; the comparison logic excludes those random fields from the
field-equivalence check.

**`bench` has no baseline matrix, on purpose.** Its deterministic
output — the header line, the optional flush line, the validation
messages and the exit codes — depends only on the arguments, not on
the qemu-img version. The one line that does vary carries a timing
value, which is not comparable across versions, across hosts, or
even between repeat runs on one host. A bench baseline would
therefore record either nothing that moves or a number no comparison
may use. `tests/test_bench.py` cross-validates the header line
against the locally installed `qemu-img` instead, asserts the
completion line's shape rather than its value, and registers the
deliberate differences in `KNOWN_BENCH_DIVERGENCES`.

### Adding or refreshing one baseline

`scripts/generate-baselines.py` in `instar-testdata` takes repeatable,
exact-match filters, so a new fixture or create case no longer needs a
full run across all 80 versions. `--image ID` selects manifest images
and applies to `info`, `check`, `compare`, `measure`, `map` and
`snapshot-list`; `--case NAME` selects case names and applies to
`create`, `resize`, `amend`, `bitmap`, `dd`, `rebase`, `commit` and
`measure`. `measure` takes both (a `--size` axis and a source-image
axis); one filter runs the sub-mode it names, both run both. A filter
that matches nothing exits 1 rather than running empty.

Both filters match by name across every target that defines one, so
`--case 16M-fixed` regenerates the vhd case of that name as well as the
vhdx one; three of the current case names are shared that way. Check
`git status --porcelain expected-outputs` after a run to see what
actually moved rather than assuming the target you had in mind. Run
from the `instar-testdata` checkout:

```bash
scripts/generate-baselines.py --command map --no-commit --image vhdx-fixed-16M
scripts/generate-baselines.py --command create --no-commit --case 16M-fixed
scripts/detect-profiles.py --no-commit
make validate-profiles
```

`make baselines-create` and `make baselines-map` run the unfiltered
form; neither is part of the umbrella `baselines` target, because they
write real disk blocks (create) or walk every safe image at every
version (map), so prefer the filtered form.

**Always run `make validate-profiles` after a regeneration**, in the
`instar-testdata` checkout — it is a target there, not in instar. It
checks, for every version in each output type's `version-map.json`, that
the mapped profile holds a byte-identical copy of each of that version's
source files, and it exits non-zero on any mismatch, orphan file or
*profiled* output type that compared nothing. An output type with no
`version-map.json` is reported as "not a profiled output type" and
skipped, which is not a failure: several output types have no profiles
directory at all. The derived profiles have gone
silently wrong twice while the raw baselines were fine and the suite
stayed green: once by stamping a stale snapshot into every profile, once
by flattening buckets so a third of the files were dropped. Two
defects of the same shape have since been fixed in `detect-profiles.py`
(a raw change that never reached the profiles, and hand-authored goldens
dropped when a profile boundary moved). Nothing else notices these, so
the validator is the check.

**The create-case list is mirrored in two repositories.** `CREATE_CASES`
in `tests/test_create.py` mirrors the generator's `CREATE_CASES`, and
the two must land together. Drift shows as
`test_create_cases_match_baselines` failing in one direction: "baselines
on disk not in CREATE_CASES" means the generator and testdata moved
ahead of instar; "CREATE_CASES entries with no baseline" means instar
moved ahead of testdata. The coupling holds for reverts too, and that
is the direction that catches people: reverting the instar-side case
list needs the matching testdata commit reverted with it, and vice
versa, because `tools/ci/prepare-testdata.sh` clones testdata's
default branch unpinned and the assertion runs both ways.

**So is the placeholder vocabulary in recorded output.** A baseline has
the image's own path rewritten to `$FILENAME`, and a file a create
subformat wrote beside it — vmdk's monolithicFlat extent — rewritten to
`$FILENAME` plus the suffix its name adds, so a flat extent reads
`$FILENAME-flat`. The generator writes it from `sibling_placeholder()`
in `scripts/generate-baselines.py`; instar reproduces it in
`_placeholder_for()` in `tests/helpers/info_json.py`. The two rules are
deliberately not identical, and `_placeholder_for`'s docstring says how:
instar's is the stricter side, accepting only the suffixes it knows, so
an unrecognised neighbour fails the comparison with a visible path
rather than being normalised away. A new multi-file subformat has to be
taught to both.

**Reading a baseline failure: which side is "reference"?** In
`tests/test_map.py` and `tests/test_measure.py` the baseline
comparisons call `assertEqual(instar_output, baseline, ...)`, so
testtools labels *instar's output* "reference" and the baseline
"actual". That is the reverse of what the words suggest; read a
divergence there as "reference = instar, actual = qemu-img baseline".
`assert_info_equivalent` in `tests/test_create.py` passes the baseline
first and reads the conventional way. Check the argument order before
deciding which side moved.

### qemu-img create pins

`tests/golden/qemu-create-pins.json` records what every static
`qemu-img` build in `instar-testdata/qemu-img-binaries/x86_64/`
writes for the commands in `tests/helpers/qemu_pins.py` (`CASES`):
VHDX create and convert (as a structural summary from
`tests/helpers/vhdx_structure.py`, including the BAT), what
preallocation changes for vpc, vmdk and vhdx, the vmdk
monolithicFlat descriptor, the vmdk `twoGbMaxExtentSparse` and
`twoGbMaxExtentFlat` subformats, which split an image into extents of
at most 2 GiB, and single-extent `monolithicSparse` at two sizes, 64 MiB
and 5 GiB. The 5 GiB image exists because it needs 160 grain tables, so
its grain directory spans two sectors; the 64 MiB image's directory is one
sector, which cannot witness a directory placed wrongly across a sector
boundary. Results are grouped by outcome, so a version boundary
shows up as a case with more than one group.

Each preallocation mode records whether its image has the same bytes
(`same_bytes_as_off`) and the same allocation
(`same_allocation_as_off`) as a `preallocation=off` image. The `off`
entry compares two `off` images, and the bytes that differ between
those images are masked out, so its `same_bytes_as_off` is true by
construction. Only its allocation comparison is measured. The `falloc`
and `full` entries are the ones that carry evidence.

Two masks decide which bytes are not evidence. Bytes that differ
between four `off` images are masked by observation, which catches
anything random at create time: GUIDs, CIDs and the checksums over
them. Observation cannot catch a field that changes slowly, so those
are masked by format in `known_volatile()`: the VHD footer's
timestamp, UUID and checksum, whole, in every footer qemu writes. The
timestamp is a big-endian seconds counter, and a sample a second wide
sees only its low byte move. When the mask was observed alone, a run
that crossed a 256-second boundary between the `off` images and a
mode image failed the pin (#939). A new format with a clock or
counter in its metadata needs an entry there; retrying does not cover
it.

A split-subformat case records the normalised descriptor and, beside
it, the extents it names: `extent_names`, each name with the image's
stem replaced by `$STEM`, so the pin holds the naming scheme and not
a scratch path; `extent_lengths`, the length of the file each extent
line names, resolved against the directory holding the descriptor,
`null` for one that is not there and the string `refused` for a name
that resolves outside that directory -- a writer that failed to create
a file it promised and one that pointed at a file the image does not
own are different findings; and, for a sparse extent, the
`structure` that `tests/helpers/vmdk_structure.py` reads, which
carries the VMDK4 header fields a reader walks the extent with. The
names and the lengths come from the descriptor qemu wrote rather than
from qemu's naming rule, so an extent named wrongly or never created
reads as a missing file instead of being looked for under the name it
should have had. Two cases, one per subformat, put a file where the
second extent is about to go and keep a second hard link to it, so
their `existing_kept_lengths` says whether qemu truncated that file in
place or replaced it. Both writers are measured because they take
different paths: a flat extent is extended to its full declared
length where a sparse one is written a header.

What a split image costs to store decides which of these can be
fixtures. A split-sparse image's extents are stored as fixtures; a
split-flat image's cannot be, because git-LFS stores a sparse file's
holes as bytes. Measured: `downloaded/qemu-iotests/d2v-zerofilled.vhd`
is 264,308,224 bytes apparent and 512 KiB allocated in the checkout, but
its LFS object is 264,314,880 bytes. A `twoGbMaxExtentFlat` extent is a
full-length 2 GiB sparse file, so a 33 GiB split-flat image would be a
33 GiB LFS object, where the same image's split-sparse extents are a few
hundred KiB each. That is why a test that needs a split-flat image makes
one at run time with `tests/helpers/vmdk_split.py` instead of checking
one out.

An image that carries `skip_qemu_img` in `tests/manifest.json` gets no
qemu baselines generated for it, at any version or for any command:
`scripts/generate-baselines.py` excludes it. Eleven of the VMDK
fixtures that carry it are malicious or malformed, where it needs no
explanation; four that the manifest calls safe are a different matter.
`vmdk-twogb-flat` genuinely cannot be opened, because it names extents
that deliberately do not exist. `vmdk-multi-extent`,
`vmdk-flat-parent` and `vmdk-flat-with-parent` carry it for no reason
anyone can now recover, and qemu-img opens all three. `vmdk-multi-flat`
had the flag removed, which is what gave the one complete multi-extent
flat image in the corpus its first baselines, and a shipping output
divergence on it had gone unnoticed for exactly that long.

**The `compare` corpus is uneven, deliberately.** `expected-outputs/compare-human`
holds baselines for `osboxes-vmdk-split-sparse` but none for the four
`vmdk-split-sparse-*` fixtures or for `vmdk-multi-flat`. They are not
generated because `compare` on a split image is checked more strongly
elsewhere: `TestCompareSplitSparse` in `tests/test_convert_split_sparse.py`
has qemu-img convert a split descriptor to raw and then has `instar
compare` read the same descriptor against that output, so the oracle is
qemu's own reading of the image rather than a recorded string. That test
uses `vmdk-split-sparse-5g-boundary` only. The other split-sparse
fixtures are compared against qemu's own reading of them by the convert
tests in the same module, which exercise the same guest read path, and
`vmdk-multi-flat` has no `compare` case of its own. Recording a baseline
string for each would add many files to instar-testdata and prove less than
a comparison against qemu's live output does.

**Limit of what has been checked.** The split-fixture baselines in
instar-testdata (`check`, `map`, `measure` and `qemu-img`, at all 80
versions) were confirmed to be present, not diffed against a regenerated
set. Regenerating and diffing them is
[#845](https://github.com/shakenfist/instar/issues/845)'s subject, and a
green suite does not vouch for them until that is done.

A multi-file image's allocation figure is the sum over every file it is
made of, so a test helper that substitutes a live allocation into a
stored baseline has to sum the siblings, not resolve the top-level
object's own filename. Resolving that one name gets the descriptor's few
blocks and substitutes away the very figure such an image is being
compared on, which is what hid the divergence in
[#922](https://github.com/shakenfist/instar/issues/922). Each protocol
child still resolves to its own file.

Two traps wait when generating those baselines.
`scripts/generate-baselines.py`'s `find_manifest()` globs sibling
`instar*` directories when no `--manifest` is given, and the primary
clone sorts before an `instar-wt-*` worktree, so a run started from a
worktree whose manifest has new images can silently resolve to the
primary clone's older manifest, match none of them, generate nothing and
exit 0. Pass `--manifest` explicitly and check the path in the log.
And generating raw baselines is only half of it: `make profiles` must
run afterwards to derive the profile layer, and `make validate-profiles`
run straight after generation without it exits 2 with a `no-profile`
problem for every new file.

`tests/test_qemu_create_pins.py` keeps it honest. It fails when a
build is present that the pin does not list, when 6.0.0, 6.2.0,
8.2.0, 10.2.0 or the host `qemu-img` no longer produce what the pin
says, and when a VHDX create or monolithicSparse case gains a second
group.

**What the pin proves, and what re-reads it.** The unit tests execute
four of the eighty versions, each reproducing every case: the oldest
(6.0.0), the first version whose monolithicFlat descriptor carries
`ddb.toolsVersion` (6.2.0, where the split cases change group), one
between (8.2.0) and the newest (10.2.0). They are four tests rather than
one loop so stestr can spread them across workers, since each takes ten
to twenty-odd seconds. The other seventy-six versions are re-checked in CI by
the "Check the qemu create pin matrix" step of the `integration-core` job in
`.github/workflows/functional-tests.yml`, which runs
`tools/sweep-qemu-create.py --check` over the whole pin on every pull
request. It sits in that job rather than beside the other half of the
split VMDK pin guard in the lint job because the eighty static
`qemu-img` builds are 1.1 GiB of git-LFS objects, so the check needs a
runner that already has instar-testdata, and the lint job deliberately
has none. The step fails on a difference, or on a pinned version with no build
present, and never re-pins: a pin
changes only when a person runs the tool with `--write` and reads the
diff.

Measured on 2026-12-18, the whole matrix -- 80 versions by 57 cases --
re-checks in 80 to 105 seconds at `--jobs 4`, the spread being host
load across repeated runs. That includes the two `monolithicSparse`
cases; the 5 GiB one is the expensive one because of the metadata qemu
writes for a 5 GiB capacity, not the file's length (704 KiB, the
`file_length` the pin records), and it took the check up from around 60
seconds. It is small against an `integration-core` leg that runs for
many minutes.

When instar-testdata gains a qemu build, re-pin every version and
case. It took 114 seconds at `--jobs 2` on 2026-12-18. The earlier
"about six minutes" figure is withdrawn: it was measured under different
host load, and the CI step's `--jobs 4` was measured only in the 80-105
second runs above, so the two timings do not show a speedup from more
workers. A re-pin of the unchanged builds is byte-identical to the committed file:

```bash
tools/sweep-qemu-create.py --write tests/golden/qemu-create-pins.json --jobs 2
```

To replay a suspected boundary on its own, check a few versions and
cases against the committed pin; it exits 1 and names each differing
field:

```bash
tools/sweep-qemu-create.py --check tests/golden/qemu-create-pins.json \
    --versions 8.1.5,8.2.0 --cases vhdx-fixed-64M
```

Host load has made qemu commands fail spuriously here before, so
replay any new boundary before believing it. A new boundary is a
finding, not a re-pin: a VHDX create case with two groups means
instar has to decide which behaviour it matches, and that needs a
human decision before the pin is committed.
