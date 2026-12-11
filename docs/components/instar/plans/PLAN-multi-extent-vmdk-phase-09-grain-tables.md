# Multi-extent VMDK phase 9: sparse extent geometry

## Status: In progress

## Planning effort

**High.** The master plan's "In this project" note puts format-spec
interpretation and new shared-crate work at high effort, and this phase
is both. It also decides the one number every later phase depends on:
how much room a sparse extent's file needs before its data starts.
Phases 10 and 11 reserve that room, phase 12 measures it, and phase 14
generates baselines against it, so a wrong geometry is not a local
defect -- it is a wrong image that four later phases agree with.

The implementation, by contrast, is small and has no caller. The effort
is in deriving the layout from measurement rather than from the format
documents, and in deciding what this phase is allowed to leave open.

## Scope

**In scope.**

* A sparse-extent geometry function in `src/crates/vmdk/`: given an
  extent's capacity, grain size and entries per grain table, where
  every metadata region sits and how long the metadata is.
* A pure per-index grain **directory** fill, in the shape
  `vhdx::fill_fixed_bat` established, for both the primary and the
  redundant copy.
* Grain **table** emission, which at create time is a bounded zero
  region rather than a computed table -- see decision 4.
* Redundant-grain-directory support in `vmdk::build_sparse_header`,
  which cannot express one today.
* The geometry matrix: grain sizes and extent spans crossed, asserted
  against the pins where pins exist.
* A `metadata_length` field on the host's `OutputExtentRequest`, and
  `layout_output_extents` reserving it, which is the slot phase 8
  documented and left empty.
* Measuring whether `monolithicSparse` diverges, and filing it.
* Correcting, at source, the master plan claims the survey found
  false. Done in this phase's close-out commit, which is the first
  commit on this branch.

**Out of scope, each for a stated reason.**

* **Any operation accepting `twoGbMaxExtentSparse`.** `plan_vmdk`
  refuses it at `src/crates/create/src/lib.rs:853-857` and this phase
  does not remove that refusal. Phase 10 does. Decision 9 argues why
  landing with no caller is right rather than merely convenient, and
  phase 8's back brief asks for it in those words.
* **Any call-table or ABI change.** `CallTable::VERSION` stays 21
  (`src/shared/src/lib.rs:1759`). Decision 7.
* **Tightening `extents_are_sound`** so that a run must hold its
  extent's metadata as well as its span. That is #1036, and decision 7
  leaves it open on purpose, for phase 10 alongside #1069.
* **Changing `monolithicSparse`'s on-disk output.** Decision 6: it is
  measured and filed here, not changed. Changing shipped single-extent
  output is not a multi-extent change.
* **Convert's sparse writer.** Its grain tables are placed where the
  data landed, so they are not functions of their index at all
  (`src/operations/convert/src/main.rs:3391-3496`). Whether phase 11
  reuses this phase's emitter is phase 11's call. Decision 10.
* **Splitting the output layout out of `main.rs`.** Raised in phase
  8's review, now a master-plan Future work entry, and not made
  cheaper by doing it here.

## What the survey found

The master plan's phase 9 section was written before any phase ran.
Four of its claims hold and the rest needed correcting; the
corrections are made in the master plan itself, in this branch's
close-out commit, so the next reader meets the corrected text rather
than this list.

**(a) Nothing of this phase has shipped, and that is on the record
three times.** Phases 6, 7 and 8 each name geometry out of their own
scope: `PLAN-multi-extent-vmdk-phase-06-abi.md:44-48`,
`-phase-07-core.md:41-42`, `-phase-08-vmm.md:44-47`. Phase 8's words
are the sharpest -- "This phase reserves space; it does not decide how
much a sparse extent wants."

**(b) There are four metadata regions, not two.** The section names
"the per-extent grain directory and grain table". Measured from
`tests/golden/qemu-create-pins.json`, `flags` is **3** in every pinned
`twoGbMaxExtentSparse` case -- `FLAG_VALID_NEW_LINE` together with
use-redundant-GD -- and `rgd_offset_sectors` is 21 while
`gd_offset_sectors` is further in. So qemu writes a redundant
directory, its grain tables, the primary directory, and its grain
tables, in that order, before any data.
`vmdk::build_sparse_header` (`src/crates/vmdk/src/lib.rs:124-147`)
writes `RGD_OFFSET_OFFSET` as a literal 0 with the comment "No
redundant GD", and sets `FLAGS_OFFSET` to `FLAG_VALID_NEW_LINE` alone.
The redundant copy is therefore a capability the crate lacks, not a
parameter it is not passed.

**(c) The geometry is one formula, and it is version-independent.**
Each region's position follows from the extent's capacity, the grain
size and the entries per grain table. Let `C` be capacity in 512-byte
sectors, `g` the grain size in sectors and `E` the entries per grain
table (`vmdk::DEFAULT_NUM_GTES_PER_GT` = 512,
`src/crates/vmdk/src/lib.rs:80`):

```
grains      = ceil(C / g)
ngt         = ceil(grains / E)          # grain tables, and directory entries
dir_sectors = ceil(ngt * 4 / 512)
gt_sectors  = E * 4 / 512               # one grain table: 4 sectors at E = 512
gt_region   = ngt * gt_sectors
rgd_offset   = 1 + DESC_SECTORS         # 21: header sector, then 20 descriptor
rgd_gt_start = rgd_offset + dir_sectors
gd_offset    = rgd_gt_start + gt_region
gd_gt_start  = gd_offset + dir_sectors
metadata_end = gd_gt_start + gt_region
overhead     = round_up(metadata_end, g)
```

This was re-derived from the pins rather than taken from the format
documents, and it reproduces every pinned extent exactly:

| Pin case | `C` | `ngt` | derived `gd_offset` | pinned | derived `overhead` | pinned |
|---|---|---|---|---|---|---|
| `vmdk-multi-sparse-1M` | 2048 | 1 | 26 | 26 | 128 | 128 |
| `vmdk-multi-sparse-2G` | 4194304 | 64 | 278 | 278 | 640 | 640 |
| `-5G` extent 3 (1 GiB) | 2097152 | 32 | 150 | 150 | 384 | 384 |

It is **identical across all 80 pinned qemu versions**, 6.0.0 through
10.2.0, in all seven `vmdk-multi-sparse-*` cases including the 11-extent
`21G` one, and the grain is 128 sectors in every one of them. There is
no version boundary to find here. That is worth saying plainly, because
this plan has had to measure version boundaries elsewhere rather than
infer them, and a reader who expects one will otherwise go looking.

**(d) The pins do not record directory *contents*.** They record header
fields and file lengths. The sector arithmetic above implies
`RGD[k] = rgd_gt_start + k * gt_sectors` and
`GD[k] = gd_gt_start + k * gt_sectors`, but nothing measured says so,
and which directory points at which copy of the tables is exactly the
kind of thing it is easy to get backwards. Step 9a reads the bytes.

**(e) Every grain table a create writes is zero, so the streaming
protects a zero region.** Nothing is allocated when an image is
created, so every entry is `GTE_UNALLOCATED`
(`src/crates/vmdk/src/lib.rs:70`). Only the two directories are
computed per index, and at the default geometry they are one sector
each. What is large is the grain table region: 128 KiB per copy at the
default grain, and 2 MiB per copy at the 4 KiB grain floor that
`plan_vmdk` already accepts
(`src/crates/create/src/lib.rs:869-875`). So the section's instinct is
right and its reason is wrong: the bounded buffer is protecting against
writing a multi-megabyte zero region, not against holding a computed
table in memory.

Step 9a measured the corner this turns on and it **fits**. A 2 GiB
extent at the 4 KiB grain has 1024 grain tables, so 2.00 MiB of tables
per copy and 4.02 MiB of metadata in total, against a
`GUEST_CREATE_SCRATCH_LIMIT` of 8 MiB (`src/shared/src/lib.rs:773`).
This plan said "about 4 MiB per copy" when it was drafted, which was
wrong by a factor of two and would have made the largest geometry look
as though it overran the guest's scratch. Nothing in the supported
range does, so there is no scratch-limit refusal to build -- only
headroom to assert, which is what step 9e does.

**(f) `plan_vmdk` allocates no grain tables at all today.** It writes a
header sector, 20 descriptor sectors, and a zero-filled grain
directory -- `gd_region.fill(0)` with the comment "all zero entries --
no GTs allocated yet" (`src/crates/create/src/lib.rs:970-971`). So this
is new work rather than a rewrite, and the existing single-extent
sparse image has a directory pointing at tables that do not exist.

**(g) The `PLAN-bat-population.md` shape is real and is the right
precedent.** `vhdx::fill_fixed_bat` is at
`src/crates/vhdx/src/lib.rs:4513`: a pure fill into a caller-supplied
buffer, `no_std`, with every error decided before a byte is written
(`:4507-4512`), driven by the guest loop `emit_vhdx_fixed_bat`
(`src/operations/create/src/main.rs:1344-1372`) through a slot of at
most `MAX_SECTOR_SIZE` = 65536 (`src/shared/src/lib.rs:757`). That loop
is `#[inline(never)]`, citing the codegen triple-fault. The plan is
Complete, so the pattern is settled rather than in flight.

**(h) It does not fit convert.** Convert's single-extent sparse writer
holds its directory in memory and places each grain table at
`next_free_byte`, wherever the data reached
(`src/operations/convert/src/main.rs:3211-3238`, `:3391-3496`). Its
entries are not functions of their index. The master plan's phase 9
text should not be read as having decided phase 11's reuse question.

**(i) Phase 8 left a documented, empty slot for this phase.** The
doc comment on `OutputExtentRequest` (`src/vmm/src/main.rs:6040-6055`)
says that how much more room than its span a sparse extent needs "is
the sparse geometry's to say, and no geometry states it yet, so every
extent's run is its span rounded up today. When one does, this is the
structure that carries it, and no caller's call has to change shape for
it." Phase 9 is the geometry that states it.

**(j) There is no pinned structure for `monolithicSparse`.** Phase 1
pinned the flat and multi-extent sparse cases; `prealloc-vmdk` records
modes only and `vmdk-flat-64M` records no structure. So whether
instar's existing single-extent header already diverges from qemu by
omitting the redundant directory could not be answered from the pins.
Step 9a answered it by measurement, and **it diverges**: qemu writes
`flags` 3 and a redundant directory at sector 21 for `monolithicSparse`
too, on all 80 pinned versions, where instar writes `flags` 1,
`rgd_offset` 0 and no grain tables at all. Decision 6 governs what this
phase does about it, which is to file it.

**(k) The bitmap plan has been retired.** The section's reference to
"the bitmap plan's phase 7" no longer resolves to a file in
`docs/plans/`; it is permalinked from `docs/plans/index.md:42`. The
defect was `stage_refblocks` staging a whole refcount table into a
fixed 64 KiB buffer and so refusing every larger cluster
(`src/operations/bitmap/src/main.rs:309-330`), fixed in `165b94c3`.
The moral stands and this phase takes it: the matrix is what found it.

## Decisions

**1. The geometry is a function in `src/crates/vmdk/`, not in the
create planner.** `plan_vmdk` is one caller; the host needs the same
number to reserve an extent's run (decision 8), phase 12's `measure`
needs it to answer without creating anything, and phase 14 needs it to
generate baselines. A function in the crate both sides already use is
the only home that serves all four. It returns a structure, not a
tuple, for the same reason phase 8 made `OutputExtentRequest` a
structure: the fields will be read by name in four phases.

**2. The formula is derived from measurement, and step 9a re-derives it
before anything is built.** The arithmetic in finding (c) reproduces
every pinned extent, which is strong evidence, but two things it
asserts are not measured: the directory contents (finding (d)) and
which copy each directory points at. The step that re-derives it is
gated -- it reports before any code is written -- because every later
step and three later phases are built on its answer. This repository
has been burned by plausible-but-unsourced qemu claims often enough
that "the arithmetic matches six header fields" is not sufficient on
its own.

**3. The directory fill mirrors `fill_fixed_bat` exactly.** A pure
`fill_grain_directory(geometry, which_copy, first_entry, out)`
returning a `Result`, `no_std`, panic-free, every error decided before
a byte is written, no state between calls. Not because consistency is
pretty, but because that function's contract is what makes a guest loop
over a bounded slot safe, and it has already survived a push audit.

**4. Grain tables are a zero region, and the phase says so rather than
building an emitter for them.** Finding (e). There is no computation to
stream, so what the phase provides is the region's position and length,
and the guest writes zeros through its existing bounded slot. Naming
this is the single largest simplification available to the phase, and
the alternative -- a `fill_grain_table` that writes 512 zeros per call
-- would be a function whose every output is known in advance. If
phase 11 ever allocates at create time, it needs a real emitter and
should add one then.

**5. `build_sparse_header` gains a redundant-directory parameter, and
`monolithicSparse`'s bytes do not move.** The signature grows an
`rgd_offset_sectors: u64`, and `FLAG_USE_REDUNDANT_GD` is set exactly
when it is non-zero. Passing 0 must produce the byte-identical header
it produces today, and a test asserts that against a captured copy of
the current output rather than against a re-derivation of it. This is
the one change in the phase that touches a shipped path, so it is the
one place a regression could reach an existing user.

**6. `monolithicSparse`'s divergence is measured and filed, not
fixed.** Finding (j) left a real question, and step 9a settled it:
qemu does write a redundant directory for `monolithicSparse`, so
instar's single-extent sparse create has been diverging since it was
written. The phase files that measurement and adds the missing pin so
phase 14 covers it. It does not change the output.
Changing shipped single-extent bytes is a parity fix with its own blast
radius -- baselines, the integration suite, and anyone reading an
instar-written image -- and bundling it into a multi-extent phase would
mean a reviewer could not tell which half broke something. **This is
the decision most likely to be argued with**, and the counter-argument
is decent: the fix is probably two lines once the header can express an
RGD, and leaving a known divergence in the tree is a cost. I am
choosing the narrow phase anyway, because "probably two lines" is
exactly what a measurement is for, and because phase 9 having no
caller is what keeps it off phase 10's critical path.

**7. No ABI change, and #1036 stays open on purpose.** The geometry
makes the honest rule expressible for the first time: an extent's
reserved run must hold its span **and** its metadata. Enforcing that in
the guest's `extents_are_sound` (`src/shared/src/lib.rs:6650`) would be
an ABI-adjacent change in a phase with no caller, and it would be the
second predicate change in two phases -- #1066 already routes a
stricter rule through the host's `verify_output_config` without an ABI
bump. So this phase supplies the rule and the host-side reservation
(decision 8), and the guest-side predicate is deferred to phase 10
alongside #1069, where the first caller computes both values and a
signature change is cheap. #1036's entry is updated to say that the
geometry now exists, so the issue is no longer blocked on this phase.

**8. `OutputExtentRequest` gains `metadata_length`, and
`layout_output_extents` reserves it.** This is the slot finding (i)
quotes. A flat extent's metadata length is 0; a sparse extent's is
`overhead * 512` from the geometry. `layout_output_extents`
(`src/vmm/src/main.rs:6099`) then reserves `span + metadata_length`
rounded up to the device sector size, instead of the span alone. The
functions keep their `#[allow(dead_code)]` until phase 10 calls them.
Doing this here rather than in phase 10 is deliberate: the rule is the
geometry's to state, and phase 10 should inherit a reservation that is
already right rather than discover the rule while wiring a caller.

**9. The phase lands with no caller.** `plan_vmdk` keeps refusing
`TwoGbMaxExtentSparse`. Phase 8 landed the same way and its back brief
asks for it here in terms: "Phase 10's `create` wiring is not pulled
forward, so phase 9's grain-table design stays off the critical path."
The cost is that verification is unit-level and crate-level, with no
integration test able to reach the new code, and the phase's definition
of done is written to that: it claims crate-level correctness against
the pins and claims nothing about an image instar can produce.

**10. The matrix is grain crossed with span, and it is a correctness
criterion.** Finding (k)'s moral, applied. The grains are 4 KiB, 8 KiB
and 64 KiB -- the floor `plan_vmdk` accepts, one in between, and the
default qemu uses -- and the spans are 1 MiB (a single grain table),
1 GiB, a full 2 GiB extent, and 2049 MiB (whose last extent is 1 MiB).
The 64 KiB column is asserted against the pins; the others are asserted
against the formula and against internal consistency, since no pin
exists for them. Which leads to the one thing step 9a must settle that
the pins cannot: whether qemu's `twoGbMaxExtentSparse` honours a
non-default grain at all. If it refuses one, instar refuses one too,
and the matrix's other columns become instar-only territory that the
plan must say is instar-only.

**11. Sector sizes.** A VMDK counts in 512-byte sectors whatever the
device it is read from, and the guest writes through a device whose
sector size is 65536 by default. So every region boundary this phase
computes is in VMDK sectors, and every write the guest eventually makes
is in device sectors, and the two do not divide each other. The
geometry stays in VMDK sectors and says so in its field names; turning
that into device-sector-aligned writes is `write_sector_aligned`'s job
(`src/operations/create/src/main.rs:1380-1403`) and phase 10's. Naming
this now because it is the kind of mismatch that produces an image
which is correct in a unit test and wrong on a disk.

**12. New code goes in a new module, and `lib.rs` grows only where it
must.** `src/crates/vmdk/src/lib.rs` is 4515 lines and
`tools/source-size-baseline` pins it at exactly 4515, so the ratchet
refuses any growth without a reviewed one-line edit to that baseline.
The ratchet never forces a split, so a baseline bump would be
legitimate -- but the crate is a single `lib.rs` with its tests inline,
and adding a geometry module and a matrix of tests to it would add
hundreds of lines to a file nobody reviews as a unit. So the geometry
and the directory fill live in `src/crates/vmdk/src/geometry.rs` with
their tests in `src/crates/vmdk/src/geometry/tests.rs`, which is the
shape `src/fetch/src/cache.rs` and `src/fetch/src/cache/tests.rs`
established. `lib.rs` still grows by the module declaration, the
re-exports and step 9d's few lines inside `build_sparse_header`, so the
baseline does get a one-line edit and the pull request body says why,
which is what phase 8's step 8a asks of any file that grows rather than
splits.

This was found while briefing step 9b, after the plan had been written
against `lib.rs`, and the plan is corrected here rather than left for
the implementer to discover.

**13. The pin check is a `tools/ci` guard, not a Rust test, and the
Rust side holds literals.** This plan asked for unit tests that parse
`tests/golden/qemu-create-pins.json`. They cannot exist: the Rust
workspace has no JSON parser, and `tools/ci/check-vmdk-split-pins.py`
was written for exactly this problem. Its docstring states the two
reasons, both of which apply unchanged here. First, a Rust test cannot
check its own copy of a pinned value -- "an emitter and its
expectations written from the same misreading agree with each other" --
so the check has to read the pin and the Rust source as two texts and
compare them. Second, a test that reads repository source is not
relocatable: `tools/test-package-functional.sh` copies `tests/` alone
and runs it against an installed package, and the last attempt at this
"passed every pull request and failed all seven merge queue legs".

So the geometry's Rust tests hold the three measured geometries as
literals, and a new `tools/ci/check-vmdk-sparse-geometry.py`, modelled
on the split-pins guard and reusing `tests/helpers/qemu_pins.py`,
checks those literals against every pinned extent. Adding
`serde_json` to a `no_std` guest crate to avoid this would be the
wrong trade twice over: it is a dependency the guest would carry for a
test, and it would still be the crate checking its own copy.

Found while briefing step 9b. The plan is corrected here, and its
definition of done with it, rather than leaving an implementer to
discover that item 2 asked for something unbuildable.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 9a | high | opus | none | **Gated: report and stop.** Settle the four things the pins do not record, before any code is written. (i) Re-derive the geometry formula in `## What the survey found` finding (c) programmatically against every `vmdk-multi-sparse-*` case in `tests/golden/qemu-create-pins.json`, across all 80 version groups, and confirm it reproduces `rgd_offset_sectors`, `gd_offset_sectors`, `overhead_sectors` and `extent_lengths` for every extent of every case. Report any case it misses. (ii) Read the actual grain **directory bytes** out of a real qemu-created `twoGbMaxExtentSparse` image to settle finding (d): what each directory's entries contain, and whether the directory at `rgd_offset` points at the tables immediately following it or at the far copy. Use the static per-version `qemu-img` builds in `instar-testdata` (see the `testdata_baseline_generator` notes; do not regenerate any baseline, and do not commit anything to that repository). (iii) Measure whether `twoGbMaxExtentSparse` accepts a non-default `grain_size`, which decision 10 turns on: try 4 KiB and 8 KiB and record whether qemu refuses, silently ignores, or honours it. (iv) Measure `monolithicSparse`'s `flags` and `rgd_offset_sectors` for decision 6. Record all of it in this plan under a `## Measurements` heading, with the commands used. **Cite or measure every claim; do not assert a qemu behaviour you have not run.** Commit subject: "Measure a sparse extent's real geometry." |
| 9b | high | opus | none | Add the geometry function in a **new module**, `src/crates/vmdk/src/geometry.rs`, with its tests in `src/crates/vmdk/src/geometry/tests.rs`, per decisions 1, 11 and 12. Not in `lib.rs`: that file is 4515 lines and `tools/source-size-baseline` pins it at exactly that, so a file already over the ratchet threshold may not grow without a reviewed baseline edit. `lib.rs` gains only the `mod geometry;` declaration and whatever `pub use` the crate's callers need, and the baseline entry is bumped by exactly those lines. Follow decisions 1 and 11, using the formula as step 9a confirmed it (not as this plan states it, if the two differ). A structure with named fields in **VMDK 512-byte sectors**, plus the metadata length in bytes. Reuse the existing constants rather than new literals: `DEFAULT_NUM_GTES_PER_GT` (`:80`), `DESC_SECTORS` (`:118`). All arithmetic checked, every error decided before anything is returned, `no_std` and panic-free like the rest of the crate. Refuse rather than saturate: a capacity or grain that overflows, a grain that is not a power of two in 4 KiB..=64 KiB (match `src/crates/create/src/lib.rs:869-875`), an entries-per-table that is not a whole number of sectors, and a grain table count above what a directory can address. Unit-test against the three measured geometries in the `## Measurements` (i) table as **literal** expected values. Do **not** try to read `tests/golden/qemu-create-pins.json` from Rust and do not add a JSON dependency: decision 13 says why, and the pin check is step 9e's `tools/ci` guard. Add no dependency to this crate at all. Commit subject: "Compute a sparse extent's metadata layout." |
| 9c | high | opus | none | Add the per-index directory fill to the same `src/crates/vmdk/src/geometry.rs` module that step 9b created, with its tests beside it, per decisions 3, 4 and 12. Mirror `vhdx::fill_fixed_bat` (`src/crates/vhdx/src/lib.rs:4513-4575`) -- read it first, including its doc comment and its error enum `BatFillError` (`:4440`), and follow its contract exactly: unaligned buffer and past-region are distinct errors, every error is decided before a byte is written so a caller never holds a half-filled buffer, and no state carries between calls. Entries are 4 bytes little-endian here, not 8. Cover both copies, primary and redundant, as step 9a established they differ. Do **not** add a grain-table fill: decision 4 says the tables are a zero region, and the geometry from 9b already gives its position and length. Unit-test: the first and last entry of each copy, a fill starting mid-region, a buffer that is not a multiple of 4, a request that would reach past the region, and a single-table extent where the directory is one entry. Commit subject: "Fill a sparse extent's grain directories." |
| 9d | medium | sonnet | none | Teach `vmdk::build_sparse_header` to express a redundant grain directory, per decision 5. It is at `src/crates/vmdk/src/lib.rs:124-147`, so unlike 9b and 9c this step does edit `lib.rs`, and decision 12 says what that costs: bump the `tools/source-size-baseline` entry by the lines it adds and say why in the pull request body. Add an `rgd_offset_sectors: u64` parameter, write it to `RGD_OFFSET_OFFSET`, and set `FLAG_USE_REDUNDANT_GD` alongside `FLAG_VALID_NEW_LINE` exactly when it is non-zero. The flag constant already exists as `vmdk::FLAG_USE_RGD` (`1 << 1`), which step 9a found, so use it rather than adding one; `FLAG_USE_REDUNDANT_GD` above is this plan's draft name for it and not a name to introduce. Update every caller, passing 0 so no existing output changes. There are **five**, not the one this plan first named: `src/crates/create/src/lib.rs`, `src/operations/convert/src/main.rs`, `src/crates/qcow2/src/lib.rs`, `src/crates/resize/src/vmdk.rs`, and a test helper inside the vmdk crate itself. Four of their files are in `tools/source-size-baseline`, so expect to bump the entries for `create`, `convert`, `qcow2` and `vmdk` by the line each call site gains; `resize/src/vmdk.rs` is under the threshold and needs none. A parameter every writer must fill is the point rather than the cost: it makes each one state whether it wants a redundant directory, where a defaulted variant would let a new writer omit the question. **The byte-identity test is the point of this step:** capture the current 512-byte header output for a `monolithicSparse` case as a literal byte array in the test, then assert the new code with `rgd_offset_sectors` 0 produces it byte for byte. Do not touch `build_streamoptimized_header`. Commit subject: "Let a sparse header name a redundant directory." |
| 9e | high | opus | none | Build the geometry matrix of decision 10: grains {4 KiB, 8 KiB, 64 KiB} crossed with spans {1 MiB, 1 GiB, 2 GiB, the 1 MiB last extent of a 2049 MiB image}. For the 64 KiB column, the pin assertion is **not** a Rust test: write the `tools/ci/check-vmdk-sparse-geometry.py` guard of decision 13 and wire it into `.pre-commit-config.yaml` beside the existing `vmdk-split-pins` stanza. Model it closely on `tools/ci/check-vmdk-split-pins.py`, whose docstring explains the whole problem, and reuse `tests/helpers/qemu_pins.py` the way that script does. It must read the pin and the Rust literals as text and compare them, exit 0 with a one-line summary, 1 naming every difference, and 2 when a file cannot be read. For the other columns assert the formula and internal consistency -- regions do not overlap, the directory addresses exactly `ngt` tables, `metadata_end` is inside `overhead`, and `overhead` is a whole number of grains -- and mark them in the test's own comments as **instar-only**, which step 9a settled: qemu-img exposes no grain or cluster size option for `vmdk` at all and rejects `grain_size` as an invalid parameter on all 80 pinned versions, so no pin for those columns can ever exist. This is the step that would have caught the bitmap defect of finding (k), so the thing it must actually prove is that no buffer or bound in 9b or 9c is sized for one geometry: include the 4 KiB/2 GiB corner, which is the largest geometry in the supported range at 1024 grain tables, 2.00 MiB of tables per copy and 4.02 MiB of metadata in all. Assert that total against `GUEST_CREATE_SCRATCH_LIMIT` (`src/shared/src/lib.rs:773`) as **headroom**, not as a refusal: step 9a measured that it fits inside the 8 MiB limit with room to spare, so there is no over-scratch case to refuse, and a test written as though there were would be asserting a branch that cannot be reached. Commit subject: "Cross the sparse geometry with its matrix." |
| 9f | medium | sonnet | none | Fill phase 8's documented slot, per decision 8. Add a `metadata_length: u64` field to `OutputExtentRequest` (`src/vmm/src/main.rs:6057`) and have `layout_output_extents` (`:6099`) reserve `virtual_span + metadata_length` rounded up to the device sector size instead of the span alone. Read the doc comment at `:6040-6055` first and **rewrite it**: it currently says no geometry states this yet, which stops being true with this commit. Keep the existing refusals and their wording, keep `#[allow(dead_code)]` (phase 10 is the first caller), and keep the VMM computing no directory or table contents -- it reserves room, it does not know the layout. Extend the existing `layout_output_extents` unit tests with a sparse request carrying a non-zero metadata length, and one where the metadata pushes a run past a device-sector boundary, which is the case phase 8's rounding exists for. Commit subject: "Reserve a sparse extent's metadata room." |
| 9g | medium | sonnet | none | Document the geometry. `docs/vmdk/vmdk-format.md` is where the on-disk layout belongs -- it already has a "Descriptor last" section at `:325`, so follow that register -- and it should carry the four-region order, the formula, and the fact that every grain table a create writes is zero. `docs/vmdk/vmdk-extents.md:345-351` currently says "No operation asks for one yet", which is still true after this phase and must stay true; add the geometry reference beside it without implying create works. State in both that the geometry is identical across all 80 pinned qemu versions, since a reader's first question is which version this matches. No `CHANGELOG.md`: it does not exist in this repository and a hook forbids creating one. Check `docs-line-references` and the `check-doc-links` script both pass, since this change adds line references and links. Commit subject: "Document a sparse extent's geometry." |
| 9h | medium | sonnet | none | File the issues and record the phase. One issue for decision 6's `monolithicSparse` divergence, carrying step 9a's measurement verbatim and saying what the fix would be now that the header can express a redundant directory; add the missing `monolithicSparse` structure pin to the pin set, or if that needs regeneration machinery this phase does not have, file that too and say so. Update #1036's master-plan entry to record that the geometry now exists and the issue is no longer blocked on phase 9, per decision 7. Then write this plan's `## Execution notes` in the style of phase 8's (`PLAN-multi-extent-vmdk-phase-08-vmm.md:387-669`): departures from this plan, and what later phases need -- phase 10 inherits the reservation rule, the guest-side predicate decision, and the scratch-limit refusal from 9e; phase 11 inherits decision 10's open reuse question; phase 14 inherits whichever pins 9a found missing. Commit subject: "Record phase 9's findings." |
| 9i | high | opus | none | Mutation-check the tests this phase added, using the `mutation-check` skill. The mutations that matter are the ones the phase's correctness turns on: swap the two directories so each points at the other's tables, drop the `round_up` to a grain boundary in `overhead`, use `floor` instead of `ceil` for the grain table count, hardcode the directory sector count to 1, which is the defect the matrix exists for and the one the smaller grains catch (the step that built the matrix already measured it failing eight tests), and separately hardcode the grain-table stride to 4 -- that one is a no-op at the default entries per grain table, since the stride follows from the entries and not from the grain, so if no test fails it is because the mutation changes nothing: say so rather than inventing a test for it, omit `FLAG_USE_REDUNDANT_GD` while still writing `rgd_offset`, and make `layout_output_extents` ignore `metadata_length`. Each must fail a **named** test, and the right one -- a mutation caught only by a byte-identity test it was not aimed at is a gap, not a pass. Note that `make test-ci` and `make test-integration` must not be run on this machine; scope every run to the crate and host tests this phase touched. Record the results in this plan beside the measurements they are evidence about. Commit subject: "Prove phase 9's tests bite." |

## Measurements

Step 9a, the gate. Everything below was run, not inferred. Where a
number comes from the pin file it says so; where it comes from a real
qemu-created image it names the binary that made it. Nothing in the
repository was changed to produce it, and nothing was written into
`instar-testdata`.

The binaries are the 80 static per-version builds at
`.../instar-testdata/qemu-img-binaries/x86_64/<version>/qemu-img`. The
host's own `/usr/bin/qemu-img` is 10.0.13, which is not a pinned
version, and was not used for anything.

### (i) The formula reproduces every pinned extent

`derive-geometry.py` parses `tests/golden/qemu-create-pins.json` and,
for every extent of every `vmdk-multi-sparse-*` case in every version
group, derives `rgd_offset_sectors`, `gd_offset_sectors`,
`overhead_sectors` and the extent file length from finding (c)'s
arithmetic, taking each extent's capacity from the descriptor-derived
`extents[].sectors` rather than assuming 2 GiB.

```
python3 -I derive-geometry.py tests/golden/qemu-create-pins.json
```

| Quantity | Value |
|---|---|
| `vmdk-multi-sparse-*` cases | 7 |
| Version groups per case | 2 (`6.0.0`-`6.1.1`, `6.2.0`-`10.2.0`) |
| Extents compared | 46 |
| Field comparisons | 414 |
| **Mismatches** | **0** |

The comparisons cover the four derived values plus `flags`, `version`,
`descriptor_offset_sectors` and `descriptor_size_sectors`, which the
formula assumes. `extents[].sectors` and the header's
`capacity_sectors` agree on all 46 extents, so neither is a guess. The
two version groups differ only in the descriptor text -- 6.2.0 adds
`ddb.toolsVersion` -- and not in a single geometry field, so finding
(c)'s version-independence claim is measured, not assumed.

Only three distinct geometries exist in the whole pin set, because
`twoGbMaxExtentSparse` caps an extent at 2 GiB:

| `C` (sectors) | `ngt` | `dir_sectors` | `rgd` | RGT start | `gd` | GT start | `overhead` | file length |
|---|---|---|---|---|---|---|---|---|
| 2048 (1 MiB) | 1 | 1 | 21 | 22 | 26 | 27 | 128 | 65536 |
| 2097152 (1 GiB) | 32 | 1 | 21 | 22 | 150 | 151 | 384 | 196608 |
| 4194304 (2 GiB) | 64 | 1 | 21 | 22 | 278 | 279 | 640 | 327680 |

The geometry function, as the script computes it:

```python
def geometry(capacity_sectors, grain_sectors, entries_per_table):
    grains = ceil_div(capacity_sectors, grain_sectors)
    ngt = ceil_div(grains, entries_per_table)
    dir_sectors = ceil_div(ngt * 4, 512)
    gt_sectors = entries_per_table * 4 // 512
    gt_region = ngt * gt_sectors
    rgd_offset = 1 + 20
    rgd_gt_start = rgd_offset + dir_sectors
    gd_offset = rgd_gt_start + gt_region
    gd_gt_start = gd_offset + dir_sectors
    metadata_end = gd_gt_start + gt_region
    overhead = round_up(metadata_end, grain_sectors)
```

Note that `dir_sectors` is **1 in every pinned case**, and must be: a
2 GiB extent at the default grain needs 64 directory entries, so a
`twoGbMaxExtentSparse` image can never exercise a multi-sector
directory. The pins therefore cannot distinguish `dir_sectors = 1`
from a hardcoded 1. That is settled separately, in (iv) below, with
`monolithicSparse` images whose directories span 2 and 256 sectors.

### (ii) What the directory entries actually contain

This is what the pins cannot answer, and the reason the step is gated.
Images were created and the directory regions read back as 4-byte
little-endian entries by `dump-directories.py`:

```
qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse disk.vmdk 1M
qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse disk.vmdk 5G
python3 -I dump-directories.py <each disk-s00N.vmdk>
```

run with 6.0.0 (first pin group) and 10.2.0 (second), and then with
all 80 versions by `sweep-versions.sh` and checked by
`verify-sweep.py`.

**Each directory points at the grain tables immediately following
itself, not at the far copy.** Stated as a formula, with `D` the
directory's own offset in VMDK sectors:

```
entry[k] = D + dir_sectors + k * gt_sectors
```

so `RGD[k] = rgd_offset + dir_sectors + k * gt_sectors` and
`GD[k] = gd_offset + dir_sectors + k * gt_sectors`. Finding (d)'s
prediction is confirmed, and the backwards reading is excluded: on
every extent measured, the primary directory's entries do **not**
match the redundant tables' addresses, nor the reverse.

The entry stride is `gt_sectors` = `E * 4 / 512` = **4 sectors** at
`E = 512`. It is a function of the geometry, not a constant 4, which
is exactly the mutation step 9i aims at.

Actual entries, 10.2.0, `twoGbMaxExtentSparse`:

| Image | `ngt` | RGD first..last | GD first..last |
|---|---|---|---|
| 1 MiB, `-s001` | 1 | `22` | `27` |
| 5 GiB, `-s001` (2 GiB) | 64 | `22, 26, 30, 34, ..., 266, 270, 274` | `279, 283, 287, 291, ..., 523, 527, 531` |
| 5 GiB, `-s003` (1 GiB) | 32 | `22, 26, 30, 34, ..., 138, 142, 146` | `151, 155, 159, 163, ..., 267, 271, 275` |

6.0.0 produces byte-identical directories for the same sizes.

Four further things the bytes settle, each checked on all 320 sparse
extent files the sweep produced (80 versions x 3 multi-extent extents,
plus 80 `monolithicSparse`), with zero failures:

* **Every grain table entry is zero.** Finding (e) holds: both table
  regions are all-zero bytes, so what a create writes is a bounded
  zero region and not a computed table.
* **The tail of the directory sector beyond `ngt` entries is zero.**
  A directory occupies whole sectors, and the slack is zero-filled.
* **The padding from `metadata_end` up to `overhead` is zero**, and
  the extent file length is exactly `overhead * 512` -- no data
  region is allocated at create time.
* **In a `twoGbMaxExtentSparse` extent the descriptor region is
  reserved but empty.** The header still says
  `descriptor_offset_sectors = 1`, `descriptor_size_sectors = 20`, but
  sectors 1..20 of the extent file are all zero: the descriptor lives
  in the separate `disk.vmdk`. The only non-zero sectors in a freshly
  created extent are the header sector, the RGD sector and the GD
  sector. An emitter must reserve those 20 sectors and write those two
  header fields while writing no descriptor text into the extent.

### (iii) `twoGbMaxExtentSparse` has no grain-size option at all

Decision 10 turns on this. There is no grain-size option to honour,
ignore or refuse: the vmdk driver's create options, on both pin
groups, are

```
qemu-img create -f vmdk -o help
  adapter_type, backing_file, backing_fmt, compat6, hwversion, size,
  subformat, zeroed_grain          (10.x adds toolsversion)
```

and no spelling of a grain or cluster size appears. Attempting one is
refused outright, on **all 80 versions**, for both sizes asked for:

```
qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse,grain_size=4096 x.vmdk 1M
qemu-img: x.vmdk: Invalid parameter 'grain_size'     (rc=1)
qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse,grain_size=8192 x.vmdk 1M
qemu-img: x.vmdk: Invalid parameter 'grain_size'     (rc=1)
```

`cluster_size=4096` and `grain_size=4K` are refused the same way.
Every one of the 320 extents the sweep created carries
`grain_size_sectors = 128`, so qemu-img creates at 64 KiB and only
64 KiB.

**Consequence for decision 10.** Its 4 KiB and 8 KiB columns are
instar-only and the matrix must label them so. They are not fiction --
`plan_vmdk` accepts any power of two in 4096..=65536
(`src/crates/create/src/lib.rs:869-875`) -- but no pin can ever exist
for them, and no qemu-created image can corroborate them. Two
instar-only consequences worth carrying into 9b, 9c and 9e, both of
which the 64 KiB column cannot reach:

* At a 4 KiB grain a 2 GiB extent needs `ngt` = 1024 and so
  `dir_sectors` = 8. The directory fill must handle a multi-sector
  directory, and nothing in the 64 KiB column does.
* `gt_sectors` is `E * 4 / 512` = 4 whatever the grain, so the table
  region grows only through `ngt`, and the pair's size is what step 9e
  must assert against the scratch limit.

Decision 10's matrix, derived with the same function as (i) and so
instar-only in every row but the last:

| grain | span | `ngt` | `dir_sectors` | table region per copy | `overhead` |
|---|---|---|---|---|---|
| 4 KiB | 1 MiB | 1 | 1 | 2 KiB | 32 sectors |
| 4 KiB | 1 GiB | 512 | 4 | 1 MiB | 4128 sectors |
| 4 KiB | 2 GiB | 1024 | 8 | 2 MiB | 8232 sectors (4.02 MiB) |
| 8 KiB | 1 GiB | 256 | 2 | 512 KiB | 2080 sectors |
| 8 KiB | 2 GiB | 512 | 4 | 1 MiB | 4128 sectors |
| 64 KiB | 2 GiB | 64 | 1 | 128 KiB | 640 sectors |

The 4 KiB/2 GiB corner is therefore **2 MiB per copy, 4 MiB for the
pair**, and 4.02 MiB of metadata in total against a
`GUEST_CREATE_SCRATCH_LIMIT` of 8 MiB -- it fits, with a factor of two
to spare, and step 9e's refusal assertion should be written against
that measured length rather than against finding (e)'s estimate, which
labels 4 MiB as the per-copy figure when it is the pair. A
`monolithicSparse` extent is not capped at 2 GiB, so there the region
is unbounded and the refusal is load-bearing.

### (iv) `monolithicSparse` writes a redundant directory too

Measured, not inferred: a `monolithicSparse` image was created with
each of the 80 static builds and its header and directories read back.

```
qemu-img create -f vmdk -o subformat=monolithicSparse mono.vmdk 5G
```

| Version | size | `flags` | `rgd_offset_sectors` | `ngt` | `dir_sectors` | `gd_offset_sectors` | `overhead_sectors` |
|---|---|---|---|---|---|---|---|
| 6.0.0 | 1 MiB | 3 | 21 | 1 | 1 | 26 | 128 |
| 10.2.0 | 1 MiB | 3 | 21 | 1 | 1 | 26 | 128 |
| 6.0.0 | 5 GiB | 3 | 21 | 160 | 2 | 663 | 1408 |
| 10.2.0 | 5 GiB | 3 | 21 | 160 | 2 | 663 | 1408 |
| 6.0.0 | 1 TiB | 3 | 21 | 32768 | 256 | 131349 | 262784 |
| 10.2.0 | 1 TiB | 3 | 21 | 32768 | 256 | 131349 | 262784 |

So `flags` is 3 and `rgd_offset_sectors` is 21 for `monolithicSparse`
as well, on every version, and the geometry is the *same* formula --
the only difference from a `twoGbMaxExtentSparse` extent is that the
descriptor is really present in sectors 1..20 and the capacity is not
capped at 2 GiB. The 5 GiB and 1 TiB rows are the measurement (i)
could not make: `ngt` = 160 is not a multiple of 128, so
`dir_sectors` = `ceil(160 * 4 / 512)` = 2 is a real `ceil`, and the
1 TiB row puts 256 sectors between each directory and its tables. The
entry formula from (ii) holds exactly in both, so the `dir_sectors`
term in the entry stride is measured rather than assumed.

**instar diverges.** Read from source, not from a run -- this is a
source reading and 9h's issue should say so:

| Field | qemu (measured, all 80 versions) | instar `build_sparse_header` / `plan_vmdk` |
|---|---|---|
| `flags` | 3 | 1 (`FLAG_VALID_NEW_LINE` alone, `src/crates/vmdk/src/lib.rs:134`) |
| `rgd_offset_sectors` | 21 | 0, literal, "No redundant GD" (`:140`) |
| redundant directory | present, with its own table region | absent |
| grain tables | `ngt` tables of zeros per copy | none allocated at all (`src/crates/create/src/lib.rs:970-971`) |
| `gd_offset_sectors` | `21 + dir_sectors + ngt * gt_sectors` | 21 (`:908`) |
| `overhead_sectors` | `round_up(metadata_end, grain)` | `21 + gd_sectors`, no grain rounding (`:915-922`) |

Worked through the source arithmetic, instar's 1 MiB `monolithicSparse`
header would say `gd_offset` 21 and `overhead` 22 where qemu says 26
and 128; at 5 GiB, 21 and 23 where qemu says 663 and 1408. The
divergence is therefore not only the missing redundant copy: instar's
single-extent sparse image has a directory pointing at grain tables
that were never allocated, which is finding (f), and an `overhead`
that does not reserve them. Per decision 6 this is measured and filed
(step 9h), not fixed here, and no instar source was touched by this
step.

One correction for step 9d's brief: the flag constant it asks for
**already exists** in the crate as `vmdk::FLAG_USE_RGD = 1 << 1`
(`src/crates/vmdk/src/lib.rs:48`), so 9d should use it rather than add
a `FLAG_USE_REDUNDANT_GD`. The measured `flags` of 3 is
`FLAG_VALID_NEW_LINE | FLAG_USE_RGD`.

### (v) The tests bite: step 9i's mutation results

Each measurement above is only load-bearing if a test would notice it
going wrong. Step 9i broke one part of the geometry at a time with the
`mutation-check` helper and recorded which named tests failed. The
runs were scoped to `make test-rust-one RUST_TEST_CRATE=vmdk` (129
tests) and `RUST_TEST_CRATE=instar` (717 tests); neither `make
test-ci` nor `make test-integration` was run. Every mutant was applied
from and restored to a pristine copy outside the worktree, under
`timeout`; nothing timed out, and `git diff` after the runs showed only
this plan file.

| # | Mutation | Verdict | Tests failed | The test it was aimed at |
|---|---|---|---|---|
| 1 | Swap the two directory copies in `fill_grain_directory`, so each addresses the far copy's tables | KILLED | 12 | `each_copy_addresses_the_tables_that_follow_it` |
| 2 | Drop the round-up to a grain boundary in `overhead_sectors` | KILLED | 9 | `regions_are_contiguous_and_inside_the_overhead` |
| 3 | Floor instead of ceiling for `grain_table_count` | KILLED | 7 | `measured_1mib_extent` |
| 4 | Hardcode `directory_sectors` to 1 | KILLED | 8 | `measured_5gib_image_directory_spans_two_sectors` |
| 5 | Hardcode `grain_table_sectors` to 4 | **SURVIVED (a no-op)** | 0 | none; see below |
| 6 | Omit `FLAG_USE_RGD` in `build_sparse_header` while still writing `rgd_offset` | KILLED | 1 | `sparse_header_with_rgd_sets_flag_and_offset` |
| 7 | `layout_output_extents` ignores `metadata_length` | KILLED | 3 | `layout_output_extents_reserves_a_sparse_extents_metadata_beside_its_span` |
| 8 | Floor instead of ceiling for `grain_count` (step 9i's own choice) | survived the step, **killed after it** | 1 | `regions_are_contiguous_and_inside_the_overhead` |

Each killed mutation failed the test it was aimed at, so none is a
WRONG-TESTS pass. Two are worth stating in full.

**Mutation 1, the one the arithmetic cannot settle.** The swap that
measurement (ii) exists to exclude is caught by twelve tests, among
them the four `*_directory_of_a_{1,2}gib_extent` literal-entry tests
and `each_copy_addresses_the_tables_that_follow_it`, which is the one
written for it. It also breaks
`refuses_a_table_a_four_byte_entry_cannot_address`, because the bound
the fill checks before writing is this copy's own last table.

**Mutation 6 is caught by the right test and not by the byte-identity
one.** `sparse_header_without_rgd_is_byte_identical` passes
`rgd_offset_sectors` 0, where the flag is not set either way, so it
cannot notice; the single failure is
`sparse_header_with_rgd_sets_flag_and_offset`. The byte-identity test
of step 9d is pinning the unchanged path, which is its job, and it is
not standing in for a test of the flag.

**Mutation 4 reproduces the count step 9e recorded: eight tests.**
Named: `each_copy_addresses_the_tables_that_follow_it`,
`every_matrix_cell_is_the_geometry_it_states`,
`every_matrix_cell_streams_both_directories_through_one_slot`,
`measured_1tib_image_directory_spans_many_sectors`,
`measured_5gib_image_directory_spans_two_sectors`,
`regions_are_contiguous_and_inside_the_overhead`,
`smallest_grain_2gib_extent_is_instar_only`,
`streams_a_multi_sector_directory_through_one_slot`. Step 9e's claim
that three are its own is right, though only two are new tests of
its own: the third is `regions_are_contiguous_and_inside_the_overhead`,
which existed before 9e but whose body 9e replaced with
`assert_layout_invariants`. The assertion that catches this mutation --
the directory region holds every entry and is no longer than its
entries need -- is 9e's; the test's pre-9e body asserted
`directory_sectors` only against itself and would have passed. The two
measured `monolithicSparse` rows of (iv), at 2 and 256 directory
sectors, are what kill it without any instar-only geometry at all.

**Mutation 5 is genuinely a no-op, and no test should be written for
it.** `grain_table_sectors` is `num_gtes_per_gt * 4 / 512`, which is 4
at the default 512 entries per table and so at every geometry in (i),
(iii) and (iv) -- the quantity the smaller grains change is
`directory_sectors` (mutation 4), not the stride. Checked rather than
assumed: of the three entry counts any vmdk test asks for, 512 gives a
stride of 4, 500 is refused as `InvalidEntriesPerTable` before a stride
is computed, and 128 -- used only by
`refuses_a_table_a_directory_entry_cannot_address`, at a 1 TiB capacity
and a 4 KiB grain -- gives 1. That is the one case where the mutation
changes a value, and it does not change the test's outcome: the last
table lands at sector 4328521748 truly and 17213423633 mutated, both
past what a 4-byte entry holds, so the call is refused as
`TableUnaddressable` either way. Every geometry the suite actually
asserts the fields of has `num_gtes_per_gt` 512, where the stride is 4.

**Mutation 8 survived, and that is a gap worth recording.** Step 9i
chose one further mutation: `grain_count` from
`capacity_sectors.div_ceil(grain_size_sectors)` to a plain division.
No test fails. `sparse_geometry`'s own doc comment says "The last grain
is whole even when the capacity ends inside it", and
`assert_layout_invariants` asserts exactly that -- `(grain_count - 1) *
grain < capacity_sectors` -- but every capacity in the suite is an
exact multiple of its grain (2048, 2097152, 4194304, 10485760 and
2147483648 sectors, against grains of 8, 16 and 128), so floor and
ceiling agree on all of them. The one capacity that is not a multiple,
`u64::MAX` in
`refuses_a_capacity_needing_more_tables_than_a_directory_counts`, is
refused on the table count under either rounding. The gap is reachable
rather than theoretical: a `monolithicSparse` capacity need not be a
whole number of grains -- a 1,000,000-byte image is 1954 VMDK sectors,
15.3 grains at the 64 KiB grain -- so a floor here would leave the
image's last partial grain with no entry addressing it. No test was
added for it in this step: the finding is reported rather than quietly
closed, and the step proposed a one-line case for
`regions_are_contiguous_and_inside_the_overhead`, `(1954, 128)`, to
close it.

**It was closed in review, on the step's own diagnosis.** The
management session added that capacity and re-ran the mutation: it now
fails one test, `regions_are_contiguous_and_inside_the_overhead`, which
is the test aimed at it. Worth recording how the review nearly got this
wrong. The reviewer first judged the proposed fix insufficient, on the
reasoning that at 1954 sectors and a 128-sector grain only
`grain_count` differs between the two roundings -- `grain_table_count`
is 1 either way, so every other field of the structure is identical --
and therefore added a covering assertion as well. The assertion already
existed, further down `assert_layout_invariants` than the reviewer had
read. It was removed again and the mutation re-run against the
pre-existing invariant alone, which kills it. So the gap was never a
missing invariant, only a missing capacity, exactly as the step said,
and the change is the six lines it proposed.

The mutant definitions and the two arithmetic checks behind mutation 5
are in
`/srv/nobackups/claude-tmp/claude-1000/s/827183446436/scratchpad/step-9i/`
(`mutants-vmdk.json`, `mutants-instar.json`, `stride-noop.py`,
`stride-case.py`), outside the worktree. No test, source file or
baseline was changed by this step.

### Corrections to this plan's own text

These were found by the step and **have been corrected above**, in the
findings and step briefs themselves, so the text a later reader meets
is already right. They are listed here because a measurement that
changes the plan is itself a result.

* There are **7** `vmdk-multi-sparse-*` cases in the pin file, not 8:
  `-1M`, `-2G`, `-2049M`, `-4G`, `-5G`, `-21G`,
  `-5G-existing-extent`. Finding (c) said "all eight".
* Finding (e)'s "about 4 MiB **per copy** at the 4 KiB grain floor" was
  the figure for the *pair* at a 2 GiB extent, and wrong by a factor of
  two per copy: it is 2.00 MiB per copy and 4.02 MiB of metadata in
  all, which **fits** inside the guest's 8 MiB scratch limit rather
  than threatening it. Step 9e's brief asked for a scratch-limit
  refusal to be tested on the strength of the wrong figure; there is no
  such case to refuse, so it now asks for the headroom to be asserted
  instead. This is the one correction that changed what a later step
  will build.
* Step 9d's brief offered to add the redundant-directory flag constant
  if it did not exist. It exists, as `vmdk::FLAG_USE_RGD` (`1 << 1`),
  so the brief now says to use it.
* Decision 6 and finding (j) were written conditionally, against a
  question the pins could not answer. It is answered, so both now state
  the divergence as the measured fact it is.
* Everything else in findings (b), (c), (d) and (e) is confirmed as
  written. Finding (d)'s predicted entry formula is confirmed exactly,
  including the direction a careless reading would have got backwards.

### Could not settle

* **Whether qemu can *read* a sparse VMDK with a non-default grain.**
  Not measured, because it cannot *create* one, and nothing in this
  phase needs it: the phase has no caller and writes no image. It
  would be settled by crafting an image by hand at a 4 KiB grain and
  running `qemu-img info` and `qemu-img compare` against it, which is
  phase 12's and phase 14's territory.
* **instar's actual emitted `monolithicSparse` bytes.** The divergence
  table above is read from the source, since measuring it would mean
  building and running the guest create operation, which this step is
  not allowed to do. The arithmetic is simple enough to be sure of,
  but 9h should present it as a source reading, and 9d's byte-identity
  test against a captured literal is what will pin the current bytes
  for real.

### Scripts

All in
`/srv/nobackups/claude-tmp/claude-1000/s/827183446436/scratchpad/step-9a/`,
outside the worktree:

| Script | What it does |
|---|---|
| `derive-geometry.py` | (i): re-derives the formula against every pinned case and group. |
| `dump-directories.py` | (ii), (iv): prints a sparse extent's header, both directories' entries, and the zero-ness of each region. |
| `sweep-versions.sh` | Creates a 5 GiB `twoGbMaxExtentSparse` and a 5 GiB `monolithicSparse` with each of the 80 builds, and records the grain-size refusals. |
| `verify-sweep.py` | Checks every swept extent's header, entry formula, zero tables, directory tail and file length; reports 320/320 OK. |

### (vi) Guest binary sizes

Measured 2026-12-11 after `make clean-instar && make instar`, with
`make check-binary-sizes` reporting all fifteen binaries and skipping
none.

| Binary | Footprint | Region | `.bin` |
|---|---|---|---|
| `core` | 70 KB (55%) | 128 KB | 70720 |
| `convert` | 371 KB (48%) | 768 KB | 380344 |
| `create` | 59 KB (7%) | 768 KB | 61008 |

`core` is 70720 bytes, exactly what the previous phase's notes predicted
after the nightly pin moved, so the guest core is unchanged by this
phase as item 11 claims. `create`'s size was recorded nowhere in the
repository before this, which is why the definition of done asked for
it: it has about 700 KB of headroom, so the emitter a later phase wires
into it is in no danger of the 768 KB limit.

`convert` is the one guest operation this phase edits, by one line
passing an explicit zero where the sparse header builder previously
hardcoded it. Its **emitted image bytes are provably unchanged**, which
is what matters and what the byte-identity test in step 9d establishes:
the builder given a zero redundant-directory offset produces the same
512 bytes it produced before the parameter existed, and `convert` passes
zero. Its compiled size was not diffed against the default branch's,
which would need a second clean build of that branch; the claim here is
about the image the operation writes, not about identical codegen.

Two traps worth recording, because both produced a green result that
meant nothing. `make instar` failed first time with the heapless build
script missing `GLIBC_2.32` through `2.34`: this worktree had already
run `make test-rust`, and the two targets share one directory across
container images with different glibc, so the dev-image artifact cannot
run in the release image. `make clean-instar` first, then `make instar`,
succeeds. And `make check-binary-sizes` with nothing built prints
`SKIP` for all fifteen binaries and then **"All binaries fit within
their memory regions"**, exiting 0 -- so the check passes vacuously on
an unbuilt tree, and the `SKIP` count is the thing to read rather than
the verdict.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The geometry is subtly wrong and three later phases agree with it. | Step 9a is gated and reports before any code exists, and it re-derives against all 80 version groups rather than the three extents this plan checked. Step 9b's tests parse the pin file rather than restating its numbers, so a pin change breaks the test instead of silently diverging. |
| Which directory points at which table copy is backwards. | Not derivable from the pins (finding (d)), so step 9a reads the bytes, and step 9i's first mutation is exactly this swap. |
| Decision 5 moves `monolithicSparse`'s bytes by accident. | The byte-identity test in 9d, against a captured literal rather than a re-derivation, is that step's stated point. It is the only shipped path this phase touches. |
| A buffer sized for the default geometry breaks at the 4 KiB grain. | This is finding (k)'s defect, repeated. Step 9e includes the 4 KiB/2 GiB corner deliberately, and 9i mutates the stride to prove the matrix bites. |
| The phase has no caller, so nothing proves the geometry against a real image. | Accepted and stated in decision 9 and in the definition of done, which claims nothing about an image instar can produce. Phase 10 is the first phase that can make that claim, and it inherits the pins to make it against. |
| `qemu` rejects a non-default grain and a third of the matrix is fiction. | Step 9a measures it before 9e is written, and decision 10 says what happens either way: the columns stay but are labelled instar-only. |
| Scope creeps into phase 10 because the geometry makes `create` look close. | `plan_vmdk`'s refusal staying in place is a definition-of-done item, so removing it fails the phase rather than quietly widening it. |

## Definition of done

Each item is falsifiable, and the ones about qemu name the measurement
rather than the belief.

1. A geometry function exists in `src/crates/vmdk/`, is `no_std` and
   panic-free, and returns every region's position in VMDK 512-byte
   sectors plus the metadata length in bytes.
2. The geometry is checked against **every** extent of **every**
   `vmdk-multi-sparse-*` case in **every** version group of
   `tests/golden/qemu-create-pins.json`, by the `tools/ci` guard of
   decision 13 rather than by a Rust test, which cannot read the pin.
   The guard is wired into `.pre-commit-config.yaml` and fails when the
   Rust literals and the pin disagree. Rust unit tests additionally
   hold the three measured geometries as literals; those alone do not
   meet this item, and neither does the guard alone.
3. The geometry refuses, rather than saturating or panicking on: an
   overflowing capacity, a grain outside 4 KiB..=64 KiB, a grain that
   is not a power of two, and a table count a directory cannot address.
   Each refusal has a test.
4. A per-index directory fill exists for both copies, with
   `fill_fixed_bat`'s contract: distinct errors for an unaligned buffer
   and a past-region request, and no partial write on any error. A test
   asserts the buffer is untouched after each error.
5. Step 9a's reading of real directory bytes is recorded in
   `## Measurements`, and the fill's entry values match what it found
   -- not what this plan's finding (d) predicted, if they differ.
6. No grain-table fill function was added. Decision 4.
7. `vmdk::build_sparse_header` can express a redundant directory, and a
   test asserts that passing 0 produces the byte-identical 512-byte
   header it produced before this phase, against a captured literal.
8. `make check-binary-sizes` passes, and the `create` operation's
   measured `.bin` size is recorded in `## Measurements`. It is not
   recorded anywhere in the repository today, which is why this phase
   writes it down; core's is 70720 B after the nightly pin moved in
   #1063 and should be unchanged, since this phase adds no guest code.
9. The matrix of decision 10 is tested: three grains crossed with four
   spans, the 64 KiB column asserted against the pins, and the
   4 KiB/2 GiB corner present with its table region length asserted
   against `GUEST_CREATE_SCRATCH_LIMIT`.
10. `OutputExtentRequest` carries `metadata_length`,
    `layout_output_extents` reserves it, and that function's doc
    comment no longer says no geometry states this yet.
11. `CallTable::VERSION` is still 21, nothing under `src/core/` or
    `src/shared/` changed, and the only change under `src/operations/`
    is one call site passing an explicit `0` where the sparse header
    builder previously hardcoded it, so the guest's emitted bytes are
    unchanged. **Amended during the run**: this item said the guest was
    untouched, which the work falsified. The explicit parameter of
    decision 5 reaches `convert`, which is a guest operation, so one
    guest file necessarily changes. The item now claims what holds --
    no ABI change, no behaviour change, and a diff of one line -- and
    the binary sizes in item 8 are what show the emitted code did not
    move. It was rewritten rather than ticked, because a tick here
    would have overclaimed.
12. `plan_vmdk` still refuses `TwoGbMaxExtentSparse`, and a test
    asserts the refusal. The phase has no caller. The existing
    `plan_vmdk_rejects_deferred_subformat` covered only
    `MonolithicFlat`, so it was extended in review to every subformat
    the planner declines, this phase's included: a geometry for the
    split subformats exists now, and the planner's refusal is what
    keeps it unreachable through `create` until a phase wires it up.
13. `extents_are_sound` is unchanged, and #1036's master-plan entry
    records that the geometry now exists and names phase 10 as where
    the predicate decision lands. Decision 7.
14. An issue exists for the `monolithicSparse` divergence, carrying the
    measurement, and the master plan's Future work points at it.
15. `docs/vmdk/vmdk-format.md` states the four-region order, the
    formula, that create's grain tables are all zero, and that the
    geometry is identical across the 80 pinned versions.
    `docs/vmdk/vmdk-extents.md` still says no operation asks for a
    multi-extent output.
16. No fact about the geometry is stated differently on two pages: the
    master plan's phase 9 section, this plan, `vmdk-format.md` and the
    crate doc comment agree on the region order and the formula.
17. `make test-rust` passes, `make lint` is clean, and
    `pre-commit run --all-files` passes with the new files `git add`ed
    first, since the gate is blind to untracked files.
18. `tools/source-size-baseline` is satisfied, or the growth is
    explained in the pull request body as phase 8's step 8a requires.
19. Step 9i's mutation results are recorded, every listed mutation
    fails a named test, and the test that catches each one is the test
    aimed at it.

## Execution notes

Departures from this plan and decisions taken while running it, in the
order they happened. Dates are Australia/Sydney.

### The back brief, 2026-12-10

All four questions answered by the operator before any step ran.
Decision 6 stands: `monolithicSparse` is measured and filed, not fixed.
Decision 7 stands: #1036 stays open for phase 10. Both of this plan's
gates are to be honoured rather than collapsed. This session may file
the issues step 9h needs, push the branch, and open the pull request.

### Gate 1, after step 9a, 2026-12-10

Cleared. The measurements are in `## Measurements` and the three
corrections they forced were made at their source rather than listed as
errata.

One design question the measurement created, which the plan could not
have asked: since qemu-img has no grain-size option for `vmdk` at all,
the 4 KiB and 8 KiB geometries can never be cross-validated against it,
so the generality costs a code path no oracle can check. The operator
chose on 2026-12-10 to **keep the grain general as planned**. The
reasoning for that choice rather than pinning the geometry to the
64 KiB grain qemu produces: `plan_vmdk` already accepts the whole
4 KiB..=64 KiB range for `monolithicSparse`, so the geometry would have
to express it anyway; and the cross-geometry matrix is the only thing in
the phase that tests for a buffer sized to one geometry, which is the
defect finding (k) records. Pinning would have removed the test along
with the capability.

### The source size ratchet, 2026-12-10

Found while briefing step 9b, after the plan was written. Decision 12
records it: the geometry and the directory fill go in a new
`geometry.rs` module rather than into `lib.rs`, which the baseline pins
at 4515 lines. Steps 9b, 9c and 9d were corrected accordingly before
9b ran.

### The pin check cannot be a Rust test, 2026-12-11

Found while briefing step 9b, before it ran. Decision 13 records it and
definition-of-done item 2 is rewritten: the Rust workspace has no JSON
parser, and a test that reads repository source breaks the relocatable
test tree. The pin check becomes a `tools/ci` guard in step 9e, modelled
on the existing `vmdk-split-pins` one, and step 9b's tests hold literals
instead. This is the second thing the plan asked for that the tree does
not support, after the ratchet; both were caught by checking a brief's
premises rather than by the step failing.

### Gate 2, after steps 9b and 9c, 2026-12-11

Cleared. The operator approved the public API as built, with all
fifteen `SparseGeometry` fields public: later phases read what they
need by name, the whole-struct test literals make every value asserted,
and the intermediate fields are what let a layout be checked against a
real image's bytes. The alternative considered and declined was
turning the derived values -- `metadata_len_bytes`, `grain_count`,
`metadata_end_sectors` -- into methods, which would have been a rewrite
of the struct and its literals before the matrix was built on it.

`sparse_geometry` and `fill_grain_directory`, with
`GrainDirectoryCopy`, are therefore the signatures phases 10, 11, 12
and 14 compile against.

### `build_sparse_header` has five callers, not one, 2026-12-11

Found while briefing step 9d. This plan said `create` was "the one that
matters"; `convert`, `qcow2`, `resize` and a vmdk test helper call it
too, and four of their files are baselined, so the added parameter
costs four one-line baseline bumps. The step brief is corrected and the
parameter kept rather than defaulted, so that every writer states
whether it wants a redundant directory.

### Step 9b, 2026-12-11

Three departures. The grain bounds the geometry publishes replaced
bare literals in the create planner, so the two cannot drift. The
geometry refuses a zero capacity as its own error. And the
unaddressable-table refusal was split in two, separating a table count
that will not fit a directory entry number from a table sitting past
the offset such an entry can hold; the second is the bound reached
first.

### Step 9c, 2026-12-11

The fill takes its own error type rather than extending the
geometry's. Every geometry error refuses to compute a layout at all,
and sharing one enum would make a caller holding a good geometry match
arms that cannot happen to it. The fill also keeps a refusal for a
self-contradictory geometry, which is reachable because the
structure's fields are public.

### Step 9d, 2026-12-11

The byte-identity literal was captured by running the builder before
it was changed, not derived from field offsets. The management session
then re-derived it independently from the pre-change source and
confirmed it byte for byte.

Verification had to be the whole workspace rather than the crate: the
qcow2 call site sits behind a feature that a bare crate test run does
not enable, so a crate-scoped pass would have left it uncompiled while
looking green. The full run compiled it under the feature set CI uses
and passed 3671 tests.

### Step 9e, 2026-12-11

`src/crates/vmdk/src/geometry/tests.rs` is 1463 lines against the
source size ratchet's 1500 threshold -- under 40 lines of headroom,
stated that way because a figure to the line goes stale on the next
small addition, as the 1457 first recorded here did when step 9i
added a partial-grain capacity case afterwards. A later phase adding
matrix cells will cross the threshold and need either a reviewed
baseline entry or a split.

Hardcoding the directory sector count to 1, the defect the crossing
exists for, fails eight tests, three of them added by this step.

### Step 9f, 2026-12-11

A test in the backing store also builds these requests, so a second
file and a second baseline entry moved. This was found when that test
failed to compile.

### Step 9g, 2026-12-11

The prose named the redundant-directory flag differently from the flags
table in the same file, and now uses the table's name.

### Step 9h, 2026-12-11

The `monolithicSparse` divergence is filed as
[#1082](https://github.com/shakenfist/instar/issues/1082), and the
missing `monolithicSparse` structure pin as a second, separate issue,
[#1081](https://github.com/shakenfist/instar/issues/1081): that is test
infrastructure which may need regeneration machinery, changes no
shipped output, and is worth landing first so the fix has an oracle to
be judged against. #1036's entry in the master plan records that the
geometry now exists and the issue is no longer blocked on this phase.

The issues were drafted by the step and filed by the management session
after their wording was reviewed and their largest measured row was
re-measured here: a 1 TiB `monolithicSparse` image on both pin groups
gives `flags` 3, the redundant directory at sector 21, a 256-sector
directory, the primary directory at 131349 and overhead 262784, with
both directories' entries matching the formula. That is the case which
proves the directory sector count is a real ceiling rather than a
constant, since every extent a 2 GiB cap allows has a one-sector
directory.

### Step 9i's mutation list had a wrong entry, 2026-12-11

This plan asked for a mutation making "the directory stride a fixed 4
sectors so the 4 KiB grain breaks". The stride is the entries per grain
table times four bytes over the sector size, so it is four sectors at
every grain in the matrix and the mutation changes nothing at the
default entries per table. The grain-dependent quantity is the
directory sector count, which is what the smaller grains actually
catch. The row is corrected to mutate that instead, and to keep the
stride mutation only as a stated no-op rather than one with a test
invented for it.

### Step 9i, 2026-12-11

Eight mutations, seven killed by the test each was aimed at and none by
only the wrong one, recorded in `## Measurements` (v) beside the
measurements they are evidence about. Two did not kill, for opposite
reasons: the grain-table stride is a no-op as this plan's corrected row
predicted, and the *grain* count's ceiling -- step 9i's own extra
mutation -- has no test at all, because every capacity the suite asks
for is an exact multiple of its grain. No test was added for either:
the first has nothing to test and the second is a finding to carry
forward. Phase 10 or 11, whichever first computes a geometry for a
capacity it did not round itself, should add the partial-grain capacity
case (v) names.

### Review round 1, 2026-12-11

One `fix` item, and it was the one the step had least reason to trust:
`test-check-vmdk-sparse-geometry.sh` called `fail` from inside a command
substitution, so the increment happened in a subshell and was discarded.
The script printed a FAIL line, skipped the case, and exited 0 saying all
cases passed -- which is what its own header calls a guard that cannot
fail. Measured, not reasoned: breaking one sed pattern left the run green.

The same defect was in `tools/ci/test-check-vmdk-split-pins.sh`, which
this script was modelled on and inherited it from, and it is fixed there
too. Both now record failures in a file under `${WORK}` rather than in a
variable, so the verdict is a function of every `fail` that ran and not
of which shell ran it. That is the whole class: no depth of subshell can
lose one.

Three narrower paths the review found in the guard, all taken:

* A literal whose capacity or grain drifted off a pinned geometry was
  silently reclassified as instar-only, and the `no Rust literal asserts`
  check was still satisfied by the geometry's other literals, so nothing
  failed. `EXPECTED_CHECKED` and `EXPECTED_UNCHECKED` now state both
  counts, beside `EXPECTED_EXTENTS`, and a new case drifts one literal of
  three to prove each count bites on its own.
* The literal scanner brace-matched over the raw source and stripped
  comments afterwards, so one unbalanced brace in a comment inside a
  literal would truncate it and the truncated body would be dropped as
  "not a literal". Comments are now blanked to spaces over the whole
  source before the braces are counted, which also keeps the line numbers
  exact, and a case puts a `}` in a comment in the first literal.
* `layout_output_extents` accepted any `metadata_length` on a `Flat`
  request, although the field's doc comment says a flat extent's is zero.
  It is refused by name now, so phase 10 cannot pass one by accident, and
  the `checked_add` backstop has a test of its own.

Ten mutations run from a pristine copy under `timeout`, all killed:
breaking a sed pattern in each guard test, removing each stated-count
check and falsifying each count, reverting the comment blanking, removing
the flat-metadata refusal, making the metadata addition unable to
overflow, and widening the grain-table entry constant.

Declined: rewriting `SparseGeometry`'s derived fields as methods (gate 2
settled that deliberately) and refusing a `Sparse` request whose metadata
length is zero -- nothing states that rule, and three layout tests that
predate this phase pass a sparse extent with no metadata because what
they test is the tiling.

### What later phases inherit, 2026-12-11

* **Phase 10** gets the reserved-run rule already applied on the host,
  with the guest-side predicate decision still open (#1036 and #1069
  together, where the first caller computes both values). It also gets
  `plan_vmdk` still refusing the sparse multi-extent subformat, which it
  must remove, and the `tests.rs` headroom above. One measured fact is
  worth stating plainly: the pins show each freshly created sparse
  extent's **file length equals its overhead times 512**, so a fresh
  extent's true length is exactly its metadata length, which is what
  `finish_extents` needs to be told.
* **Phase 11** gets decision 10's open question: whether to reuse this
  phase's per-index emitter or keep convert's existing data-driven
  grain table placement, which is not a function of the index at all.
  This phase did not decide it.
* **Phase 14** gets the missing `monolithicSparse` structure pin.

## Back brief

Before executing any step, back brief me on your understanding of this
plan and how the work you intend to do aligns with it.

Two gates, both because the thing being gated is cheap to propose and
expensive to redo:

* **After step 9a, before 9b.** The measurement decides the formula,
  the directory semantics, whether the matrix's non-default grains are
  real, and decision 6's issue. Three later phases build on it. Report
  the numbers and stop.
* **After step 9b and 9c, before 9e.** The geometry structure's field
  names and the fill's signature are what phases 10, 11, 12 and 14
  compile against, which is the same reason phase 8 gated on its three
  signatures. Agree the shape before the matrix is written against it.
