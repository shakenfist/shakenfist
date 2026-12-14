# Multi-extent VMDK phase 11: convert

## Status: In progress

Phase 11 of [PLAN-multi-extent-vmdk.md](/components/instar/plans/PLAN-multi-extent-vmdk/). The
master plan's intent for this phase is eight words -- "Both subformats
as convert targets" -- so nearly all of this file is the survey that
established what convert starts from, and the decisions those eight
words leave open.

The short version of the survey: the two subformats are not one piece
of work. `twoGbMaxExtentFlat` needs no guest change at all, because
convert's `monolithicFlat` path already writes a VMDK by overriding the
target format to Raw and letting the host write the descriptor
afterwards. `twoGbMaxExtentSparse` needs a guest writer that does not
exist in any reusable form, because convert's existing sparse writer
places grain tables *after* the data at data-determined offsets, which
is structurally the reverse of what qemu writes.

## Planning effort

**High.** The phase spans the host's output lifecycle, a new guest
writer under `no_std` with a binary-size cap, the call table's output
side, and a format-parity question settled only by measurement. The
master plan's "In this project" note puts format-conversion work at
high effort for exactly this reason: it tends to span the source
parser, the destination writer, the call table and the host glue at
once, and this phase does.

## Scope

In:

* `convert -O vmdk --subformat twoGbMaxExtentFlat`, host-only.
* `convert -O vmdk --subformat twoGbMaxExtentSparse`, through the
  guest, byte-identical to qemu-img's for the geometries instar
  accepts.
* A `vmdk-convert` pin kind, so both have a committed oracle.
* The refusal above 64 extents (128 GiB), stated as instar's own limit.
* #1067, the orphan-extent policy, settled by measurement rather than
  deferred again -- this phase is what makes orphans reachable.

Out:

* `measure`, `check` and `resize` for the subformats -- phases 12 and
  13.
* `-c` / `streamOptimized` with either split subformat. Compression
  forces a 512-byte output sector and a different layout, and qemu's
  `streamOptimized` is single-extent by construction. It stays
  refused, and the refusal is tested.
* Changing the single-extent `monolithicSparse` convert writer's
  data-driven layout. That is #1082's territory and it is a shipped
  output; this phase adds a writer beside it and does not touch it.
* Pinning the other 79 qemu versions. Phase 14 owns the version
  sweep; this phase measures the host's 10.0.13 and files what phase
  14 should pin.
* The newtype for `virtual_span` and `reserved_length` (#1036).

## What the survey found

Line numbers are at `09eebad3`. Everything in this section was either
reported by the survey with a reference and then re-checked here, or
measured in this session; the measurements are in `## Measurements`.

### The intent hides that these are two different pieces of work

`convert`'s `monolithicFlat` output is written by overriding the
target format to Raw and deriving the extent filename
(`src/vmm/src/main.rs:20339-20344`), after which the guest writes raw
sectors and the host writes the descriptor
(`src/vmm/src/main.rs:21189-21198`). The guest never learns it is
writing a VMDK.

So `twoGbMaxExtentFlat` is the same trick with a concatenated store in
place of one file, and it needs **no guest change**. That makes it the
same shape as phase 5's host-only flat create, which is already
written and tested.

`twoGbMaxExtentSparse` is not. See below.

### Convert's refusal is one refusal, not four

Phase 10 found create's refusal was four independent refusals plus two
`_ =>` arms that silently mapped an unknown subformat to
`monolithicSparse`. Convert is the opposite shape:

* the only allowlist is `src/vmm/src/main.rs:19675-19695`, whose
  `other =>` arm returns an error naming the three supported
  subformats;
* `ConvertArgs.subformat` (`src/vmm/src/main.rs:9436-9440`) is
  `default_value = ""` with **no `value_parser`**, unlike `CreateArgs`
  and `MeasureArgs`;
* `ConvertArgs` has no `-o` options field at all, so there is no
  second parser to keep in step;
* convert carries no subformat *number* -- only the booleans
  `is_vmdk_flat_output` / `is_vhdx_fixed` (`:19662`) -- so there is no
  wildcard number mapping to get wrong.

The hazard this path has instead is the mirror image, and it is worse:
the guest's `ImageFormat::Vmdk4` arm (`src/operations/convert/src/main.rs:547`,
`:1136`) unconditionally runs `convert_to_vmdk`. A host that lifted the
refusal without teaching the guest would write a **monolithicSparse
body into the first extent file and exit 0**. One refusal to lift, one
silent-wrong path behind it.

### Convert's grain tables go after the data; qemu's go before it

`convert_to_vmdk` documents its own layout at
`src/operations/convert/src/main.rs:3243-3246` as "Header (512B) |
Descriptor | Grain data | GTs | GD", with the comment "GTs and GD are
written at the end so their positions are known after all grain data
is written", allocated by a `next_free_byte` bump allocator (`:3298`).

qemu reserves all four metadata regions first and appends grains at
the overhead boundary -- measured, not assumed, in `## Measurements`.
So instar's existing sparse convert writer cannot be adapted into
parity; a new per-extent writer is needed. Keeping the data-driven
writer for the split subformat is the alternative, and it forfeits the
byte-for-byte oracle that is the entire verification strategy of
phases 1 to 10.

Phase 9 left this explicitly to this phase
(`PLAN-multi-extent-vmdk-phase-09-grain-tables.md:60-61`, decision
10). Decision 3 below answers it.

### Phase 9's machinery is half-called, and the half this phase needs does not exist

`vmdk::fill_grain_directory` has non-test callers
(`src/crates/create/src/vmdk_sparse.rs:295`, `:302`) and
`vmdk::sparse_geometry` has them too
(`src/operations/create/src/main.rs:1614`,
`src/vmm/src/vmdk_create.rs:869`). There is **no grain-*table*
emitter anywhere**: phase 9 established that every create-time table
entry is zero and so never built one
(`src/crates/vmdk/src/geometry.rs:23-32`). Convert needs populated
tables, and that code does not exist in any form this phase can reuse.

### The 65536-byte output sector is real, and smaller than the survey thought

Convert's output device sector is `exec.sector_size`
(`src/vmm/src/main.rs:20884-20890`), whose default is **65536**
(`:9353`), validated only as a power of two in 512..=65536. Create
forces 512 in `validate_create_args`, which is why #1066's hazard was
convert's and not create's. All verified.

The survey called it the phase's hardest constraint and its biggest
unknown, on the grounds that every pinned metadata boundary -- rgd at
VMDK sector 21, gd at 278, overhead at 640 -- is sub-device-sector.
**That is resolved, by arithmetic rather than by a decision.**
`sparse_geometry` rounds the metadata region up to a whole grain
(`src/crates/vmdk/src/geometry.rs:222`, `overhead = round_up(metadata_end, g)`),
and qemu-img has **no grain-size option for VMDK at all** -- measured,
`qemu-img: Invalid parameter 'cluster_size'` -- so every extent qemu
writes has a 64 KiB grain, so its metadata region is always a whole
number of 65536-byte device sectors. Measured lengths bear it out
exactly: 327680 and 196608 bytes, five and three default sectors.

What remains is narrow and has no oracle: instar's own `--grain-size`
below 65536, where overhead is a multiple of the grain but not of the
device sector (grain 4096 gives overhead 4214784 bytes, 20480 past a
sector boundary). Decision 5 states the composition rule for it.

### Nothing of convert's scope has shipped

No `tests/test_convert*.py` exercises a multi-extent VMDK *output*;
`tests/test_convert.py:2390` and `:2474` are `twoGbMaxExtentFlat`
**inputs**. The one test that touches this phase's surface is
`tests/test_create_vmdk_split_sparse.py:827-854`,
`test_convert_and_measure_still_refuse_the_split_sparse_subformat`,
which this phase must rewrite rather than delete -- measure still
refuses, and that half of it stays true until phase 12.

### What is already in reach, and what the survey corrected in my brief

I briefed the survey that anything in `src/vmm/src/main.rs` would be
reusable only by moving it. That was wrong, and it matters because it
would have added a large refactor to this phase. `OutputExtentTable`
(`:6217`), `layout_output_extents` (`:6341`), `run_convert` (`:19601`)
and `execute_convert` (`:20182`) are all in the same module, so the
phase-8 layout helpers are directly callable from the convert path.
`open_vmdk_split_extents` (`src/vmm/src/vmdk_create.rs:334`) and
`vmdk_split_descriptor_for_finished_extents` (`:468`) are
`pub(super)`, so they are in reach too. `run_create_vmdk_split_sparse`
(`:823-990`) is a complete template for the host half.

Two things are private and need widening rather than moving:
`vmdk_split_create_plan` (`vmdk_create.rs:229`) and `vmdk_extent_paths`
(`:124`).

### Convert's contract on a pre-existing output is the opposite of create's

`vmdk_split_create_plan` refuses a derived extent path that already
exists (`src/vmm/src/vmdk_create.rs:256-266`), which phase 5 chose
deliberately. Convert's documented contract is to truncate the output
it was given, and the pins already measure that qemu does not refuse
(`EXISTING_EXTENT_SIZE`, `KEPT_LINK_SUFFIX`,
`tests/helpers/qemu_pins.py:82-95`). Reusing the create plan verbatim
would import a refusal convert does not have. Decision 6.

### A convert-side pin kind already exists to copy

`KIND_VHDX_CONVERT` / `_run_vhdx_convert` (`tests/helpers/qemu_pins.py:54`,
`:415`, cases at `:252-254`) with the deterministic source writer
`write_convert_source` (`:405`). A `vmdk-convert` kind is a row in
`CASES` (`:205`), a handler, and a `tools/sweep-qemu-create.py --write`
re-run. `CID_PLACEHOLDER` (`:64`) already masks the only
non-deterministic field.

### Limits

`MAX_OUTPUT_EXTENTS = MAX_CHAIN_EXTENTS = 64` (`src/shared/src/lib.rs:6107`,
`:5411`), with `SPLIT_EXTENT_SECTORS = 4_194_304`
(`src/crates/vmdk/src/lib.rs:332`), caps a split output at **128 GiB**.
`MAX_METADATA_WRITES = 96` (`src/crates/create/src/lib.rs:177`) bounds
one `MetadataPlan`, and is why phase 10 chose three writes per extent;
populated tables change that arithmetic, which decision 7 addresses.
`src/vmm/src/main.rs` is **30,950 lines** and pinned by the source-size
ratchet (`tools/source-size-baseline:40`), which is decision 8.

### Corrections made at source

In the planning commit, because the next reader should not trip over
them:

1. The master plan's phase 11 row and intent said only "Both
   subformats as convert targets"; the intent now says which half is
   host-only and which needs a new writer, so the row is not read as
   one undifferentiated piece of work.
2. `docs/plans/index.md:54` said phase 10's branch was "awaiting
   review"; it merged on 2026-12-13.
3. Issue #1069 was recorded in two places as closed by phase 10 but
   was still open on GitHub: #1094's body wrote `Closes #1035, #1066
   and #1069.` and the parser took the comma but stopped at the "and".
   It was closed by hand on 2026-12-14 citing `05484d88`. The plan
   text was already correct.

## Decisions

**1. One phase, with a hard gate between the two subformats, rather
than two phases.** The survey recommended splitting, and it is right
that the halves are different work. I am keeping them in one phase
anyway, and this is the decision most likely to be argued with.

Splitting costs one of two things, and both are worse than a gate.
Renumbering 12 to 18 falsifies the eight merged phase plan files that
cite "convert is phase 11", "phase 12 measure" and "phase 14 pins" by
number -- those are records of landed work and rewriting them to keep
a table tidy is the wrong trade. The alternative, a letter-suffixed
phase, collides with the step naming this repository already uses,
where `11b` is a step of phase 11 and nothing else.

What splitting was for is kept by other means: the flat half runs
first and completely, and **gate 2 holds the sparse half until the
flat half is green**, so the host plumbing -- layout, concatenated
open, `finish_extents`, descriptor-last -- is proved before the new
guest writer is built on it. If gate 2 fails, the flat half is a
shippable pull request on its own and the sparse half becomes a phase
of its own at that point, with the renumbering question answered by
then rather than guessed at now.

**2. The flat half changes no guest code.** Verified above:
`monolithicFlat` convert sets the target format to Raw. The split flat
path does the same with a concatenated store, so the guest writes raw
bytes and never learns the output is a VMDK. Any patch to
`src/operations/convert/` in the flat steps is a sign the step went
wrong.

**3. The sparse half gets a new per-extent writer; the existing
data-driven writer is not touched.** This answers phase 9's decision
10. Grain tables must sit at the reserved offsets qemu reserves,
because the oracle is byte-for-byte and the existing writer's offsets
are a function of where the data happened to land. The existing
`convert_to_vmdk` keeps its layout for `monolithicSparse`; that output
ships today and its divergence is #1082's, not this phase's.

**4. The default 65536-byte output sector stays, and is not forced to
512.** Forcing it would be a convert-wide behaviour change and a
throughput regression, and the arithmetic above shows it is
unnecessary: for every geometry qemu can write, the metadata region is
a whole number of default device sectors.

**5. The guest composes whole device sectors over the metadata
region.** The internal boundaries -- header at 0, rgd at VMDK sector
21, gd at 278 -- are interior to those sectors, which is not a problem
because the guest builds the buffer before writing it. Where instar's
own `--grain-size` leaves the metadata region ending mid-sector, the
device sector that straddles the boundary is written **once**, holding
the metadata tail and the first grain's leading bytes together. Never
twice: a read-modify-write of a sector the guest has already written
is how a grain gets half-zeroed.

Amended during 11f, which found the straddle makes an extent's true
length unrecoverable. The writer pads and emits the last partial device
sector, so a host high-water mark reads
`round_up(overhead + allocated * grain, sector)`, and because that
overshoot can itself be a whole number of grains no arithmetic recovers
the true length from it. The host driver therefore gives the device the
smaller of `--sector-size` and the grain, which is the rule convert
already applies to a QCOW2 output's cluster. The metadata region then
always ends on a device-sector boundary -- below the default grain the
device sector *is* the grain, and above it the grain is a multiple of
the sector -- so **the straddle is unreachable from convert**. It stays
in the writer, and stays unit tested, because `SectorSink` lets any
caller choose a sector size and a writer that silently corrupts for a
sector larger than the grain is a trap for the next one. The decision
stands as the writer's contract; it is no longer a path convert takes.

**6. Convert does not import create's pre-existing-extent refusal.**
Convert truncates the output it was given; that is its documented
contract and, per the pins, qemu's behaviour. So
`vmdk_split_create_plan` is split rather than reused: the extent count
and size refusals are shared, and the pre-existing-file refusal stays
create's alone. Gate 1 confirms qemu's behaviour on a pre-existing
extent for *convert* specifically before the step relies on it.

**7. #1067 is settled by this phase, not deferred a third time.** The
phase is what makes orphaned extent files reachable, so it is the
phase that owns the policy. Gate 1 measures what qemu leaves behind
when a split convert fails part-way; instar matches it, and #1067
closes with the measurement cited either way. The descriptor-last
invariant from phase 8 already guarantees that what is left is files
rather than an image that reads, so this is a tidiness question with a
measurable answer, not a correctness one.

**8. The host half goes in a new `src/vmm/src/vmdk_convert.rs`,
sibling to `vmdk_create.rs`.** `main.rs` is 30,950 lines and
ratcheted. This follows phase 10's division rather than contradicting
it: phase 10 kept the *shared* create machinery in `main.rs`
deliberately, because duplicating the config flags, subformat mapping
and binary loading is how two paths come to send the guest different
configurations, and put only the subformat-specific driver in
`vmdk_create.rs`. The same line is drawn here.

**9. Above 64 extents, convert refuses before opening anything**, with
a message naming instar's own limit and the size that reached it, as
create's does. qemu writes such an image; instar does not, and success
criterion 5 already records that divergence as deliberate.

**10. The oracle is a new `vmdk-convert` pin kind** reusing
`write_convert_source`, with CID masked. Measured deterministic, so
byte-for-byte comparison is sound.

**11. A `--grain-size` below the device sector size is accepted and
unpinned.** It is instar's own option; qemu-img cannot set one and so
cannot be an oracle for it. `docs/quirks.md` already says so, from
phase 10. The composition rule in decision 5 is what makes it correct;
unit tests cover it, and no pin can.

**12. instar's convert descriptor is its text, and is not padded to
match qemu's.** Found in review, not by a step, and measured in
`## Measurements`: qemu's convert pads the descriptor file up to a
multiple of 512 with NULs, but only when it wrote data -- an empty
source gets a descriptor file exactly as long as its text, and a
source with one data block in it gets the same text padded. That is
the rewrite-on-close step 11a found, and the padding is an artefact
of it.

instar does not reproduce it. Matching it would mean deciding a
descriptor file's length by whether the input happened to contain a
non-zero byte, so two images alike in every other respect would get
descriptors of different lengths; and instar writes its descriptor
exactly once, last, so it has no rewrite to pad. instar's descriptor
is the text in both operations, which is internally consistent and is
byte-identical to qemu's *create* descriptor. The divergence is
confined to the padding of a NUL-terminated text file, so every reader
parses both identically. Definition-of-done item 1 says text for this
reason, and 11i documents it.

## Steps

Steps run in order. 11c depends on 11b's split, 11d on 11c, and the
sparse steps on gate 2. Nothing here is parallel: every step after 11a
writes to the same worktree and most of them run `pre-commit`.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 11a | high | opus | worktree | **Measure qemu's split convert and commit the pin kind.** Read `## Measurements` here first: determinism, geometry and grain-table population are already measured for 10.0.13 and must not be re-measured, only extended. What is unmeasured and gate 1 needs: (i) what a split-sparse and a split-flat convert leave behind when it fails part-way -- interrupt with `SIGKILL` mid-write and also convert onto a filesystem that runs out of space -- for decision 7 and #1067; (ii) whether a pre-existing derived extent file is truncated, refused or appended for *convert* specifically, for decision 6; (iii) the grain table of an input with interior holes, to confirm an unallocated grain's entry is 0 and that allocated grains are placed in input order from the overhead boundary. Then add a `vmdk-convert` pin kind to `tests/helpers/qemu_pins.py`, copying `KIND_VHDX_CONVERT` / `_run_vhdx_convert` (`:54`, `:415`) and reusing `write_convert_source` (`:405`); cases for both subformats at 1 extent, 2 extents and a non-2-GiB-multiple remainder; mask CID with the existing `CID_PLACEHOLDER` (`:64`). Re-run `tools/sweep-qemu-create.py --write` to populate `tests/golden/qemu-create-pins.json`. **Cite or measure: no claim about a qemu version you did not run.** Commit subject: "Pin qemu's split VMDK convert output." |
| | | | | **GATE 1.** After 11a, before 11b. A measurement gate, like phase 10's. Report the three measurements with the commands that produced them. Decisions 6 and 7 are provisional until this gate, and no later step may assert a qemu convert behaviour this step did not measure. |
| 11b | high | opus | none | **Split the create plan so convert can reuse the layout.** `vmdk_split_create_plan` (`src/vmm/src/vmdk_create.rs:229`) currently does two jobs: it derives and bounds the layout, and it refuses a pre-existing derived extent path (`:256-266`). Separate them, so the layout half is `pub(super)` and callable from the convert path and the refusal stays create's (decision 6). Do **not** widen `vmdk_extent_paths` (`:124`): step 11b tried and found that its `naming` parameter is the module-private `VmdkExtentNaming` (`:33`), so widening the function alone trips the `private_interfaces` warning and widening it usefully would export the enum too; the tree's existing answer is a `pub(super)` wrapper per naming, as `vmdk_flat_extent_path` is. Convert reaches the derivation through the shared function instead. Change no behaviour on the create path: `tests/test_create_vmdk_split_sparse.py` and `tests/test_create_vmdk_split_flat.py` must pass unchanged, and that is the check that this step did nothing else. Commit subject: "Share the split extent layout with convert." |
| 11c | high | opus | none | **The flat half, host-only.** Before anything else, finish what 11b could not: `open_vmdk_split_extents` (`src/vmm/src/vmdk_create.rs:388`) calls `vmdk_split_create_plan` *itself*, so opening extents through it imports create's pre-existing-extent refusal and decision 6 cannot hold. Give the opener the layout and paths its caller already derived rather than re-deriving them, which is the same rule #1069 settled for the extent table -- one value ties the plan, the store and the device, and an opener makes no policy. Both create drivers already call the plan before opening, so their inner call is a second run of it; the two unit tests that hold the refusal there (`a_pre_existing_third_extent_refuses_before_the_first_is_opened`, `a_dangling_symlink_extent_refuses_before_any_member_is_opened`) move to the create drivers rather than being deleted. Do not add a second opener: duplicating it is how two paths come to open a store differently. Then the flat path itself. New `src/vmm/src/vmdk_convert.rs`, declared beside `mod vmdk_create` (`src/vmm/src/main.rs:36`). Use `run_create_vmdk_split_sparse` (`vmdk_create.rs:823-990`) as the template for the order of operations and `run_convert`'s existing `monolithicFlat` handling (`main.rs:20339-20344`, `:21189-21198`) for what convert does differently. Order: resolve the output virtual size from `out_vsize` (`main.rs:20318-20319`, known before any file is opened), refuse past 64 extents (decision 9), lay out the extents with `layout_output_extents`, open them with `open_vmdk_split_extents`, build the device from the table, override the target format to Raw so the guest writes raw sectors (decision 2), `finish_extents`, then the descriptor from `vmdk_split_descriptor_for_finished_extents`, last and only once every extent is finalised. Lift the subformat refusal at `main.rs:19675-19695` for `twoGbMaxExtentFlat` **only**; `twoGbMaxExtentSparse` stays refused until 11f, and `-c` with either stays refused permanently. **Touch nothing under `src/operations/`** -- if you find yourself wanting to, stop and report, because decision 2 says the flat path needs no guest change. Commit subject: "Convert to a split flat VMDK." |
| 11d | high | opus | none | **Test the flat half against the pins.** Integration tests under `tests/`, modelled on `tests/test_create_vmdk_split_flat.py` and on `tests/test_create_vmdk_split_sparse.py`'s four-class shape. Compare every extent byte for byte against the host's `qemu-img` and against the source slice it covers; the pins cannot supply extent bytes for this subformat, because a flat extent has no header to parse and its `structure` and `grains` fields are null, so what the pin pins is the lengths, the names, the descriptor and the exit codes. Assert the descriptor as normalised text with the CID substituted -- never as a file or by its length, per decision 12 -- and cover: the 64-extent refusal, `-c` refused, a pre-existing extent truncated per decision 6 and gate 1, and the leftovers policy per decision 7. Rewrite `test_convert_and_measure_still_refuse_the_split_sparse_subformat` (`tests/test_create_vmdk_split_sparse.py:827-854`) so its convert half covers flat-accepted / sparse-still-refused and its measure half is untouched. **Know the trap in `_test_vhd_convert`** (master plan Future work, `:1345`): it reads `cmp_rc == 4` as a parity failure when 4 is `COMPARE_EXIT_READ_ERROR`, and discards stderr. Do not copy that pattern; check for 0 and 1 explicitly and keep stderr. `tests/` is copied to `/tmp` for the packaged run, so no test may resolve a path outside it (`tools/ci/check-tests-relocatable.sh`). Classify the run with `tools/ci/check-stestr-run.sh`, never stestr's totals block. Commit subject: "Test split flat convert against qemu." |
| | | | | **GATE 2.** After 11d, before 11e. The flat half must be green -- byte parity on every pinned case, every refusal tested -- before the sparse half starts. This is what decision 1 substitutes for splitting the phase: if this gate fails, 11a to 11d are a shippable pull request on their own and the sparse half becomes its own phase. |
| 11e | xhigh | fable | worktree | **The guest's per-extent sparse writer.** The largest step in the phase and the one with no template. Add a writer beside `convert_to_vmdk` (`src/operations/convert/src/main.rs:3250`) that, for each extent in turn, reserves the four metadata regions from `vmdk::sparse_geometry` and places grain data from the overhead boundary, populating both copies of the grain tables as it goes -- the reverse of the existing writer's "GTs after the data" layout (`:3243-3246`), which you must leave alone (decision 3). For a sequential convert the placement is simple and that simplicity is the design: an allocated grain goes at `overhead + n * grain`, where `n` counts the allocated grains before it in that extent, and an all-zero grain is skipped with a 0 table entry. Read `src/crates/vmdk/src/geometry.rs` for the geometry and `fill_grain_directory`, and `src/crates/create/src/vmdk_sparse.rs` for how phase 10 used them. Compose whole output-device sectors over the metadata region, with the straddling sector written once (decision 5) -- `src/vmm/src/main.rs:20884-20890` for where the device sector comes from and `:9353` for its 65536 default. Constraints that are not optional: `no_std`; the 768 KB guest binary cap (`scripts/check-binary-sizes.sh` is part of the definition of done); the guest scratch bound at `init_vmdk_output_layout` (`src/operations/convert/src/main.rs:3216-3221`), noting that per-extent grain directories are 256 bytes each so this gets easier rather than harder, while one extent's grain tables are 128 KiB at the default grain and must be bounded, not assumed to fit. The `ImageFormat::Vmdk4` arm (`:547`, `:1136`) currently runs `convert_to_vmdk` unconditionally -- route on the new config flag, because that arm is the silent-wrong path the survey found. Unit tests for the placement arithmetic, including a sub-default `--grain-size` where the metadata region ends mid-sector. Commit subject: "Write split sparse extents from the guest." |
| 11f | high | opus | none | **The sparse half's host wiring.** In `vmdk_convert.rs`, beside 11c's flat driver. Same order of operations, with the guest writing sparse extents instead of raw: per-extent `sparse_geometry`, `OutputExtentRequest`s carrying the metadata length, `layout_output_extents`, `open_vmdk_split_extents`, the config flag 11e routes on, `run_convert`'s guest run, error check, `finish_extents`, descriptor last. Lift the remaining half of the refusal at `main.rs:19675-19695`. Keep `-c` refused. Commit subject: "Convert to a split sparse VMDK." |
| 11g | high | opus | none | **Test the sparse half against the pins.** Extend 11d's suite: byte parity on every pinned sparse case, an input with interior holes against gate 1's measurement, a remainder extent that is not a whole number of grains -- not merely one that is not a whole number of 2 GiB extents, which the 5 GiB case already pins as a 1 GiB remainder -- and `qemu-img check` clean on instar's output. Assert the derived geometry against the header instar wrote before comparing, as `tests/test_create_vmdk_split_sparse.py`'s `geometry_of` does (`:244-261`), so a wrong-but-self-consistent image cannot pass. Commit subject: "Test split sparse convert against qemu." |
| 11h | medium | sonnet | none | **Mutation-check the refusals and the table population.** The master plan requires it for any test meant to prove a refusal or a bound. Add cases to `tools/mutate-differencing.sh` for: the 64-extent refusal, the `-c` refusal, the subformat allowlist, the straddling-sector rule -- whose mutant belongs against the `vmdk` crate's own unit tests, because 11f made the rule unreachable from the convert host path and a mutant there would survive by construction rather than for want of a test -- and -- most important -- the grain table entry for an unallocated grain, because a writer that populates every entry rather than skipping holes produces an image that still reads correctly and diverges from qemu only in bytes. Phase 10's lesson is the one to apply here: a mutation that the host's own arithmetic makes unreachable will survive, and a surviving mutant means the rule is untested where it sits, not that the test is wrong. Run each mutant under `timeout`, count a timeout as killed, restore from a copy and never with `git checkout <dir>`, and clear `__pycache__` after restoring. Record the script path and the kill count in `## Execution notes`. Commit subject: "Mutation-check split convert's guards." |
| 11i | medium | sonnet | none | **Documentation.** `docs/convert.md` (its subformat list and any "not supported" sentence), `docs/format-coverage.md` (which says in prose that neither writer emits the split subformats -- phase 10 made that false for create and this phase makes it false for convert), `docs/vmdk/vmdk-extents.md`, `ARCHITECTURE.md`'s format roster, and `docs/quirks.md` only if this phase measures a *new* divergence. State the 128 GiB limit as instar's own with the reason, and the orphan-extent policy as gate 1 measured it. **No `file.rs:123` line references anywhere under `docs/` outside `docs/plans/`** -- the `docs-line-references` pre-commit hook rejects them; name the function instead. No plan phase, step or decision numbers in code, comments or shipped docs. Commit subject: "Document split VMDK convert." |

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| The guest writes a monolithicSparse body into the first extent file and exits 0, because `ImageFormat::Vmdk4` runs `convert_to_vmdk` unconditionally. | 11e routes that arm on the config flag as part of the step, and 11g's byte comparison against the pins is what catches it if the routing is wrong. A test that only runs `qemu-img info` would not: a monolithicSparse body in extent 1 parses. |
| The sparse half is bigger than one step and overruns. | Gate 2 is the stop. The flat half is independently shippable by construction, so an overrun costs a phase boundary rather than the phase. |
| Grain tables populated for holes produce an image that reads correctly and diverges only in bytes. | 11h mutates exactly this, and 11g compares bytes rather than `qemu-img info`. |
| `MAX_METADATA_WRITES = 96` is exceeded once tables are populated, found late. | 11e's unit tests cover the write count per extent at the default and the smallest grain, and the bound is read before the writer is designed rather than after. |
| A measurement from this host's qemu-img 10.0.13 is generalised to all 80 pinned versions. | Gate 1 reports the binary and the command for every measurement. Phase 14 owns the sweep, and 11a files candidates rather than asserting them. |
| `main.rs` grows and the source-size ratchet blocks the commit. | Decision 8 puts the host half in a new module. The ratchet runs tree-wide whatever `--files` says, so each step runs `pre-commit run --all-files` before proposing its commit. |
| A `test_convert` cluster on this host is read as a regression. | It is 16-worker contention; replay with `--select` at low concurrency before attributing, per the master plan's verification section. |

## Definition of done

Falsifiable items. Each one is checked and reported as passed or
failed; an item that could not be checked is reported as unchecked.

1. `instar convert -O vmdk --subformat twoGbMaxExtentFlat` writes
   extents byte-identical to qemu-img 10.0.13's for every pinned case,
   and a descriptor whose **text** is identical with the CID
   substituted. The text, not the file: qemu's convert pads the
   descriptor file and instar's does not, which decision 12 settles
   and `## Measurements` records.
2. The same for `--subformat twoGbMaxExtentSparse`.
3. `qemu-img info` and `qemu-img check` are clean on instar's output
   for both subformats, and `check` prints "No errors were found on
   the image."
4. An input larger than 128 GiB is refused before any file is created,
   with a message naming instar's limit and the size that reached it,
   and the refusal leaves nothing behind.
5. `-c` with either split subformat is refused, and a test asserts it.
6. `measure -O vmdk -o subformat=twoGbMaxExtent*` still refuses, and
   the rewritten test asserts it -- phase 12 owns lifting that.
7. No path under `src/operations/` is changed by steps 11b, 11c or
   11d.
8. The guest's `ImageFormat::Vmdk4` arm routes on the config flag, and
   a test proves a split-sparse convert does not produce a
   monolithicSparse body in extent 1.
9. An unallocated grain's table entry is 0 in instar's output wherever
   it is 0 in qemu's, asserted per-entry on an input with interior
   holes and not only by file comparison.
10. `scripts/check-binary-sizes.sh` passes, and the convert binary's
    figure is recorded in `## Measurements` before and after 11e.
11. `make test-rust` is zero-fail, and the touched integration classes
    are classified with `tools/ci/check-stestr-run.sh` rather than by
    stestr's totals block.
12. `pre-commit run --all-files` passes, including the source-size
    ratchet.
13. `tools/mutate-differencing.sh --check-patterns` reports zero
    drifted patterns, and every case added by 11h either kills its
    named test or is recorded as a documented survivor with the reason.
14. #1067 is closed or has a comment recording gate 1's measurement
    and the policy chosen.
15. No shipped code, comment or doc page cites a plan phase, step or
    decision number, and no page under `docs/` outside `docs/plans/`
    carries a `file.rs:123` reference.
16. Every claim this phase makes about qemu-img names the binary
    version it was measured against.

## Measurements

### Management session, 2026-12-14

Re-run of the survey's measurements, plus the arithmetic that settles
the sector-size question. Host `qemu-img version 10.0.13 (Debian
1:10.0.13+ds-0+deb13u1)`. Source: a 5 GiB raw file, zero but for three
8 MiB blocks of `0x5a` at 8, 24 and 48 MiB. Command:
`qemu-img convert -f raw -O vmdk -o subformat=twoGbMaxExtentSparse source.raw <dir>/out.vmdk`,
run twice into separate directories.

* **Deterministic.** All three extent files `cmp`-identical between
  runs. The descriptor differs at byte 38 only, which is the CID the
  pins helper already masks. So a byte-for-byte oracle is sound.
* **Lengths:** `out-s001.vmdk` 25493504, `out-s002.vmdk` 327680,
  `out-s003.vmdk` 196608 bytes. Every one is a whole multiple of
  65536.
* **Geometry, from the extent headers:** `magic 0x564d444b version 1
  flags 3`, grain 128 sectors, 512 entries per table, descriptor at
  sector 1 for 20 sectors. The 2 GiB extents carry `rgd 21 gd 278
  overhead 640`; the 1 GiB remainder carries `rgd 21 gd 150 overhead
  384`. Identical to the create geometry phases 9 and 10 pinned, so
  qemu's convert and create share one geometry at this version.
* **qemu-img has no grain-size option for VMDK:**
  `-o subformat=twoGbMaxExtentSparse,cluster_size=4096` fails with
  `qemu-img: Invalid parameter 'cluster_size'` and writes nothing.
  This is what makes the metadata region always a whole number of
  65536-byte device sectors, and it is why decision 4 does not have to
  force the sector size.
* **The geometry formula reproduces the measurement.** Independently
  evaluating `src/crates/vmdk/src/geometry.rs:212-223` gives `rgd 21,
  gd 278, overhead 640` for a 2 GiB extent at grain 128 and `rgd 21,
  gd 150, overhead 384` for 1 GiB -- the measured values. At grain 8
  sectors it gives overhead 8232 sectors, 4214784 bytes, which is
  20480 bytes past a 65536 boundary; at grain 64 it gives 557056
  bytes, 32768 past. Those are the cases decision 5's composition rule
  exists for, and no oracle covers them.

Candidates for phase 14 to pin, filed here rather than as issues
because the master plan's phase 14 row is their home: whether the
convert geometry matches the create geometry at every one of the 80
pinned versions, and whether the CID is the only non-deterministic
byte at all of them.

### Step 11a, 2026-12-14

Gate 1. Host `qemu-img version 10.0.13 (Debian
1:10.0.13+ds-0+deb13u1)` at `/usr/bin/qemu-img` unless a version is
named. Every command converts a 5 GiB raw source, zero but for 8 MiB
blocks of `0x5a`, with
`qemu-img convert -f raw -O vmdk -o subformat=<subformat> <source> <dir>/out.vmdk`.
The scripts are in the step's scratch directory and each measurement
names the one that produced it.

**The two phase-14 candidates above are answered for convert, by the
sweep itself.** All six new `vmdk-convert` cases have exactly two
version groups, 6.0.0 to 6.1.1 and 6.2.0 to 10.2.0, and the *only*
field that differs between them is the descriptor's
`ddb.toolsVersion` line -- the same boundary the `vmdk-multi` create
cases already have. Extent lengths, headers, grain directories, grain
tables, `qemu-img check` and `qemu-img compare` are identical at all
80 versions, so convert's split geometry and grain placement are
version-invariant over 6.0.0 to 10.2.0.

**(i) What a failed split convert leaves behind.** Decision 7 and
#1067. qemu's split convert is **descriptor-first**, which is the
opposite of the descriptor-last invariant phase 8 chose: within 21 ms
of starting, every extent file exists -- at its full declared length
for flat, holding its metadata for sparse -- and a complete descriptor
naming every extent is already readable. The data then takes seconds.

* `SIGKILL` 1.5 s into a dense 5 GiB convert leaves the descriptor and
  every extent in place, the extent being written truncated part-way
  (sparse: `out-s001.vmdk` 1380581376 bytes, `out-s002.vmdk` 327680
  and `out-s003.vmdk` 196608, both metadata-only; flat: the first two
  extents 2147483648 each with data in them, the third 1073741824 and
  untouched). Nothing is removed.
* A write that cannot complete, with `RLIMIT_FSIZE` standing in for a
  full filesystem (see the limitation below): sparse exits 1 with
  `qemu-img: error while writing at byte 27262976: File too large` and
  leaves the descriptor plus all three extents, the failing one
  truncated at the limit.
* A failure while *creating or extending* an extent, rather than while
  writing data, makes `qemu-img` **abort on an assertion** --
  `qemu-img: util/error.c:68: error_setv: Assertion '*errp == NULL' failed.`,
  signal 6 -- leaving zero-length or part-written files and no usable
  image. Reproduced in both subformats, and at 7.2.0, 9.2.4, 10.0.7
  and 10.0.13, so it is long-standing rather than a recent regression.
  It is a qemu defect in the split creation error path, and the one
  qemu behaviour here that instar must not copy.

So there is no cleanup to match: whatever instar leaves after a failed
split convert, qemu leaves more. The policy for #1067 is a choice
between matching qemu's "leave it all" and tidying up, not a parity
question.

**(ii) A pre-existing derived extent file.** Decision 6. A 1 MiB file
of `E` at `out-s001.vmdk` / `out-f001.vmdk`, with a second hard link
kept to it: the convert succeeds, and the kept link holds the new
extent (25493504 bytes beginning `KDMV` for sparse, 2147483648 for
flat). So qemu **truncates the file in place** rather than refusing,
unlinking or appending -- the same answer the create pins record. With
a symlink at the extent's name instead, qemu writes through it: the
link survives as a link and the file it points at holds the extent.
Convert therefore has no pre-existing-extent refusal to import.

**(iii) Grain tables for an input with interior holes.** Parsed from
the bytes. An unallocated grain's table entry is `0`, in both the
primary and the redundant tables, and the two copies are identical
entry for entry. Allocated grains are placed from the overhead
boundary in input order with no gaps: for data at 8, 24 and 48 MiB in
a 2 GiB extent at grain 128 sectors and overhead 640, grains 128-255
are at sectors 640, 768, ... 17 024 is where grains 384-511 start
(640 + 128 * 128) and 33 408 where grains 768-895 start, each run
stepping by one grain. The extent's length is exactly
`overhead + allocated grains * grain`. This is what the pin's new
`grains` field records, folded into runs.

**A trap for every later step: the descriptor block is not stable,
and its text has two different lengths.** Two separate facts, measured
separately, and the step's report ran them together as one -- the
management session's re-measurement corrected that, so they are stated
here as what each measurement actually shows.

* **The descriptor's text length varies by a byte, about one time in
  16.** qemu formats the CID with `%x` and not a fixed width, so a CID
  whose top nibble is zero is seven hex digits instead of eight. Over
  300 converts at 10.0.13: 282 descriptors of 351 bytes with an
  eight-digit CID, **18 of 350 bytes with a seven-digit one**. This is
  the common case and the one a later step will actually hit.
* **A convert occasionally leaves a stray byte past the terminator**,
  about one in 300 at 10.0.13 and 10.2.0 and three in 300 at 10.1.3,
  against none in 300 creates at 10.2.0. The step attributed this to a
  shorter CID overwriting a longer one; that mechanism would predict
  roughly one in 16, not one in 300, so the rate and the explanation
  do not fit each other and **the cause is not established**. The
  observation stands, the explanation does not, and nothing later may
  rest on it.

Together they say the same thing about method: a descriptor is
compared as **normalised text**, never as a block and never by its
length. `normalise_descriptor` now cuts at the first NUL, which
changed no pinned result -- the pin file's diff is 834 insertions and
**0 deletions**, which is the proof. Steps 11d and 11g must compare
the normalised text; a test asserting a descriptor length, or
comparing the 512-byte block, will pass 15 times and fail the 16th.
Worth a `docs/quirks.md` entry in 11i only for the length variation,
which is established; not for the stray byte, whose cause is not.

**qemu's split convert is descriptor-first, and instar's is
descriptor-last.** Re-measured in the management session: 0.4 s into a
dense 5 GiB convert, with data still being written, the complete
descriptor naming all three extents is already on disk. Phase 8 chose
the opposite order deliberately, so this is a divergence instar
**keeps** rather than a parity gap to close -- it is what makes a
failed convert leave files rather than an image that reads. Say so in
11i where the orphan policy is documented, so a later reader does not
"fix" the order to match qemu.

**What could not be measured.** A genuine `ENOSPC`. It needs a small
filesystem, and making one needs either root or a FUSE mount, both of
which this host refuses; `RLIMIT_FSIZE` stands in for it, which fails
the same write with `EFBIG` instead. The distinction matters only if
qemu's error path differs by errno, which nothing here suggests.

### The convert guest binary, before and after the sparse writer

Measured with `make check-binary-sizes`, whose cap is 786,432 bytes:

| Point | `convert.bin` | Of cap |
|---|---|---|
| Before the guest writer | 380,344 | 48% |
| After it | 390,552 | 49% |
| After the host driver | 390,552 | 49% |

The writer cost 10,208 bytes. The figure is recorded because convert
starts at roughly six times create's share of the same cap -- create,
which the previous phase grew, sits at 8% -- so this phase's headroom
was never the comfortable margin the create phases worked with, and
the next operation to gain a writer should start from the measurement
rather than from that precedent. The host driver added nothing, as
expected: it runs outside the guest.

## Execution notes

### Step 11c, reviewed 2026-12-14

Re-measured in the management session against qemu-img 10.0.13, on a
5 GiB source with four 8 MiB data blocks: all three extents of
`--subformat twoGbMaxExtentFlat` are `cmp`-identical to qemu's, the
descriptor text differs only at the CID, `qemu-img check` reports "No
errors were found on the image.", and the descriptor and extents are
mode 0644 as qemu's are.

The descriptor file's length is the one thing that is not identical,
and the step's report did not separate the text from the file. qemu's
convert descriptor file is `round_up(text, 512)` when it wrote data
and exactly `text` when it did not, measured over five cases: a 1 GiB
empty source gives 349 bytes of text in a 349-byte file and a 1 GiB
source with one data block gives the same 349 bytes in a 512-byte
file; 21 GiB gives 690 in 690 and 690 in 1024; the 5 GiB case gives
418 in 512. instar writes 418 in 418. Decision 12 settles it as a
divergence instar keeps. Neither the pins nor a pin-driven test would
have caught this, because the pinned `descriptor` field is normalised
text with no byte length beside it.


### Step 11h

`tools/mutate-differencing.sh` gained 14 `convert-split-*` cases
(254 in all); all 14 were killed, none survived and none was BROKEN.
They are: the 64-extent ceiling (host unit test, flat integration,
sparse integration, and an off-by-one admitting 65), `-c` for each
split subformat, the subformat allowlist arm for each, the straddling
sector (emitted early, never written, grains over the metadata tail --
all against the `vmdk` crate's own `the_straddling_sector_is_written_once_*`
unit test, because convert cannot reach the rule), and the unallocated
grain's table entry (crate unit test, the same mutation through a
rebuilt guest against the pinned bytes, and a guest that writes
all-zero grains instead of skipping them). The five cargo cases took
21 s and the nine integration cases, each with its own `make instar`
rebuild, 258 s.

### The back brief, 2026-12-14

Michael answered all four points before step 11a ran, confirming the
plan as written:

1. **Decision 1 stands**: one phase, with gate 2 holding the sparse
   half until the flat half is byte-green, rather than splitting the
   phase and renumbering 12 to 18.
2. **Decision 7 stands**: #1067 is settled by measuring what qemu
   leaves behind, not deferred a third time.
3. **Step 11e runs on fable at xhigh**, as the table says.
4. **This session may push and open the pull request** for this phase.

### Departure: step 11a's isolation, 2026-12-14

The step table gives 11a `worktree` isolation and it ran in the phase
worktree instead. Two reasons, and the second is why the column is
wrong rather than the run. A sub-agent worktree branches from the
primary checkout, which is on `develop` and does not carry this plan
file, so the agent could not have read the row it was implementing.
And the isolation the column was reaching for is already there: the
phase worktree is a committed branch, so every change the step made
shows in `git diff` and nothing reached a commit without review here.
The same applies to 11e, which the table also marks `worktree`.

### Step 11b, 2026-12-14

The split landed as `vmdk_split_layout_and_paths`, `pub(super)`,
holding `split_layout`, the zero-extent refusal, the `MAX_EXTENTS`
refusal and the path derivation; `vmdk_split_create_plan` keeps its
signature and is now a wrapper that adds the pre-existing-path
refusal. No flag parameter, and the doc comment that says every
refusal runs before a file is opened moved to the wrapper, where it is
true. Verified here rather than taken from the report: `make test-rust`
3,764 passed over 84 binaries, and the two create suites pass with
both files untouched -- 31 of 31 executed, 0 skipped, no worker lost,
classified with `tools/ci/check-stestr-run.sh`.

Two plan facts the step disproved, both corrected in their rows above.
`vmdk_extent_paths` cannot be widened, because its `naming` parameter
is a module-private enum. And the step found what the plan had missed:
`open_vmdk_split_extents` runs `vmdk_split_create_plan` internally, so
the refusal convert must not have is enforced by the opener convert
needs. The step was right to leave it rather than change behaviour
under a brief that said to change none; it is now 11c's first task,
and the row says how.

`tools/source-size-baseline` rose for `src/vmm/src/vmdk_create.rs`
from 1,819 to 1,841 lines, which is the ratchet recording the split's
two doc comments where there was one. The same file notes
`src/operations/create/src/main.rs` as looser than the tree, 1,696
against 1,691; that predates this phase and a loose entry only ever
permits growth, so it was left alone.

### Steps 11d and gate 2, 2026-12-14

**Gate 2 passes, and the sparse half is cleared to start.** Verified
in the management session by running instar and qemu-img 10.0.13
against the same source at each pinned size, rather than by reading
the suite's result: 1 GiB gives one extent, 4 GiB two and 5 GiB three,
every extent `cmp`-identical to qemu's at all three, the descriptor
text identical once the CID line is dropped, and `qemu-img check`
reporting "No errors were found on the image." for each. The three
suites run 14 of 14, 15 of 15 and 18 of 18 with no worker lost, and
`make test-rust` is 3,768 passed over 84 binaries.

The test that step 11c left failing is fixed, so the branch is green
again; it was red for exactly one commit, which is recorded here
because the history shows it.

Two things the step surfaced that the plan had wrong or missing. The
pins cannot supply extent bytes for a flat extent, corrected in the
row. And convert's `--subformat` help text still listed only the three
older subformats, which the step could not fix because it was scoped
to tests; the management session fixed it in its own commit. Nothing
asserts help text, so a flag can go on describing behaviour it no
longer has -- worth remembering when 11f lifts the sparse refusal.

## Back brief

Points for Michael before step 11a runs:

1. **Decision 1, one phase with a gate rather than two phases.** The
   survey recommended splitting and I declined, because the
   renumbering falsifies eight merged phase plans. Gate 2 is the
   substitute. This is the call most worth overruling if you disagree.
2. **Decision 7, #1067.** The phase closes it on a measurement rather
   than deferring it again. If you would rather it stayed open, say
   so and 11a drops its first measurement.
3. **Whether this session may push and open the pull request** for
   this phase, or should stop at the last commit.
4. **Step 11e's model.** It is set to fable at xhigh, where every
   other step is opus or sonnet. It is the one step with no template,
   under `no_std` with a binary-size cap, and a wrong answer there is
   expensive to find.
