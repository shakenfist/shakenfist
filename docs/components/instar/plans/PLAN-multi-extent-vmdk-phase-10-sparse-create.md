# Multi-extent VMDK phase 10: sparse create

## Status: In progress

Phase 10 of [PLAN-multi-extent-vmdk.md](/components/instar/plans/PLAN-multi-extent-vmdk/).
The master plan's intent for this phase is one sentence --
`create -f vmdk -o subformat=twoGbMaxExtentSparse` through the guest,
on phases 6 to 9 -- so most of this file is the survey that established
what "on phases 6 to 9" actually means, and the decisions that sentence
leaves open.

## Planning effort

**High.** This is the phase that turns five phases of unused machinery
into an image a user can create, and it is the first caller of every
piece of it: the output extent table ABI (phase 6), the guest-side
resolver and its gate (phase 7), the host's extent lifecycle and the
concatenated store (phase 8), and the sparse geometry and directory
fill (phase 9). Three signature decisions deferred into this phase
(#1069, #1036, #1035) are cheaper to make before phases 11 to 13
compile against them, and one of them changes code phase 8 has already
landed.

The master plan's "In this project" note puts call-table work, new
operations and security-boundary changes at high effort. This phase
touches the guest, the call table's output side, and the host's output
lifecycle at once.

## Scope

**In scope.**

* `create -f vmdk -o subformat=twoGbMaxExtentSparse` and
  `create -f vmdk --subformat twoGbMaxExtentSparse`, end to end: host
  layout, the output config page, the guest writing each extent's
  header and both grain directories, finalisation, and the descriptor.
* Removing the four independent refusals of subformat 3 (decision 1),
  and closing the two silent `_ =>` fallbacks that would otherwise turn
  subformat 3 into a `monolithicSparse` image.
* #1069: making the laid-out extent table the only way to open a
  multi-extent output store.
* #1036: where the "a run holds its span plus its metadata" rule is
  enforced on the guest side.
* #1035: a `CreateResult` error code for an unsound output config, with
  host-side rendering.
* #1066: the output config gate requiring each run to be a whole number
  of *device* sectors, not just of 512-byte VMDK sectors. Folded in
  because the gate is being edited for #1035 anyway and the rule is two
  comparisons; see decision 8.
* The option rules for this subformat: `grain_size`, `zeroed_grain`,
  `preallocation`, and a backing file.
* Tests: Rust unit tests, a Python integration test modelled on
  `tests/test_create_vmdk_split_flat.py`, structural comparison against
  `qemu-img` through `tests/helpers/vmdk_structure.py`, and a mutation
  pass over the new guards.
* Documentation of the above.

**Out of scope, deliberately.**

* `convert -O vmdk -o subformat=twoGbMaxExtent*` -- phase 11.
  Phase 10 writes an *empty* image, so every grain table it emits is
  zero (survey finding C). Convert's grain tables are not, and whether
  convert reuses phase 9's per-index emitter or keeps its existing
  data-driven placement is the question phase 9 explicitly left to
  phase 11.
* `measure`, `check` and `resize` for the subformat -- phases 12 and 13.
* #1082 (`monolithicSparse` diverges from qemu-img) and #1081 (its
  missing structure pin). Phase 9 filed both. Phase 10 makes the
  redundant directory and the zero tables routine, so the fix becomes
  small, but it changes output instar has already written and needs its
  own baseline regeneration.
* #1026, a typed VMDK subformat in place of the bare `u8`. The two
  silent `_ =>` fallbacks that *are* in the path this phase opens are
  fixed here (decision 1); the type that would make the class
  impossible is not. See decision 9 for why that line is drawn where it
  is.
* Moving `OutputExtentRequest`, `layout_output_extents`,
  `output_device_capacity` and `write_output_config` out of
  `src/vmm/src/main.rs`. Phase 8's review judged that its own change;
  this phase adds its host code to `src/vmm/src/vmdk_create.rs`
  instead, so it does not make that file larger.
* Adding a `monolithicSparse` or a non-grain-multiple case to the
  cross-version pin set. Regenerating the 80-build sweep belongs to
  phase 14 and to `instar-testdata`. Step 10a measures against the
  host's `qemu-img` and files what phase 14 should pin.

## What the survey found

Surveyed 2026-12-12 against `385bc80f`. Every claim below carries a
`file:line` so the next reader can check it. The master plan's phase 10
section is one sentence, so there was little to falsify and a great
deal to establish; the corrections this survey made to the master
plan's *other* sections are listed under "Corrections made at source"
and have been applied in the same commit as this file.

### The refusal is four refusals, and removing them is not enough

Subformat 3 is refused in four independent places:

1. The `-o` parser, `src/vmm/src/main.rs:21705-21710`, with a message
   naming the four supported subformats. Pinned by a unit test at
   `main.rs:27325-27337`.
2. The `--subformat` clap `value_parser` list, `main.rs:12274-12276`,
   which omits the name. Test at `main.rs:27338-27352`.
3. The `validate_create_args` allowlist, `main.rs:26395-26407`.
4. `plan_vmdk`, `src/crates/create/src/lib.rs:852-857`, returning
   `CreateError::InvalidSubformat`, which the guest maps to
   `ERROR_INVALID_OPTION` at `src/operations/create/src/main.rs:112-116`.
   Test `plan_vmdk_rejects_deferred_subformat` at `lib.rs:2469-2489`.

**Two places would silently write the wrong image if only those four
were lifted.** The guest's `vmdk_opts_from`
(`src/operations/create/src/main.rs:482-485`) maps `1` to
`StreamOptimized` and `_` to `MonolithicSparse`; the host's
`run_create_nonraw` (`main.rs:25007-25010`) does the same with
`"streamOptimized" => 1, _ => 0`. A subformat-3 create that reached
either would produce a `monolithicSparse` image and report success.
That is the exact failure `OutputExtent::reserved_length`'s own doc
comment is written against -- "wrong-bytes-reported-as-success" -- and
it is why decision 1 closes both before the refusals come off.

The `unreachable!` arm the master plan cites is at
`src/vmm/src/main.rs:24891`, in `apply_create_overrides`, not at
`:22150`; the citation was stale and has been corrected.

### Nothing from phases 6 to 9 has a caller

Every piece is present with the signature the earlier phases claim, and
every one of them is reached only from tests. Most carry
`#[allow(dead_code)]` with a comment saying the allowance comes off
with the first caller, which is this phase.

| Piece | Where | Reached from |
|---|---|---|
| `OutputExtent`, `OutputConfig`, the page at `OUTPUT_CONFIG_ADDR` | `src/shared/src/lib.rs:6130`, `:6258`, `:624-632` | tests |
| `CallTable::get_output_config` | `lib.rs:1429`, core thunk `src/core/src/main.rs:496-511` | only `verify_output_config` |
| `verify_output_config`, `extents_are_sound`, `locate_virtual`, `extent_of` | `lib.rs:6805`, `:6650`, `:6538`, `:6472` | tests |
| `OutputExtentRequest` with `metadata_length` | `src/vmm/src/main.rs:6168-6187` | tests |
| `layout_output_extents`, `output_device_capacity`, `write_output_config` | `main.rs:6221`, `:6347`, `:6400` | tests |
| `BackingStore::open_concatenated_rw`, `finish_extents`, `ConcatWrites` | `src/vmm/src/backing.rs:430`, `:928`, `:86` | tests, plus `open_vmdk_split_extents` |
| `open_vmdk_split_extents`, `vmdk_split_descriptor_for_finished_extents` | `src/vmm/src/vmdk_create.rs:312`, `:422` | nothing |
| `vmdk::sparse_geometry`, `vmdk::fill_grain_directory` | `src/crates/vmdk/src/geometry.rs:222`, `:442` | tests and `tools/ci/check-vmdk-sparse-geometry.py` |
| `vmdk::build_sparse_header`'s `rgd_offset_sectors` | `src/crates/vmdk/src/lib.rs:141` | every caller passes 0 |

`metadata_length` is on `OutputExtentRequest` as phase 9 claimed
(`main.rs:6186`); a flat request stating a non-zero value is refused
(`:6293-6305`) and the run is `(span + metadata_length)` rounded up to
the sector size (`:6312-6316`).

The `vmdk` crate's geometry module is **not** feature-gated -- the
crate's only feature is `decompress` (`Cargo.toml:14-15`) -- and
`src/crates/create/Cargo.toml` has no `[features]` section at all, so
there is nothing to gate against here. The `qcow2` crate's `create`
feature is a qcow2-internal gate that the `create` crate already turns
on, and it is not a pattern this phase has to follow.

### `create` is always 512-byte sectored, which changes two premises

`validate_create_args` refuses any `--sector-size` but 512
(`src/vmm/src/main.rs:26346-26350`), and the flag defaults to 512
(`:12244`). Both the input and the output device are built with
`args.sector_size` (`:25640-25660`, `:25702`).

So the "the output device's sector size defaults to 65536" reasoning in
#1066 and in `layout_output_extents`' doc comment describes **convert**
(`--output-sector-size`, `main.rs:9041`), not create. Under create, the
device sector and the VMDK sector are the same 512 bytes, every run is
trivially a whole device sector, and the guest's `write_plan`
alignment assertions hold by construction. The master plan's #1066
entry said otherwise and has been corrected.

### The guest need not write the grain tables at all

This is the finding that shapes the phase, and it falls out of three
facts that were each measured rather than assumed:

1. **Every grain table a create writes is zero.** Nothing is allocated
   in a fresh image, so every entry is `GTE_UNALLOCATED`. Phase 9
   established this and declined to write a grain-table fill for
   exactly this reason (phase 9 decision 4); `sparse_geometry`'s module
   doc says a caller "writes `grain_table_region_sectors` of zeros
   twice" (`src/crates/vmdk/src/geometry.rs:23-28`).
2. **`open_concatenated_rw` already `set_len`s every member to its full
   reserved length** (`src/vmm/src/backing.rs:508`), and records
   `readable_len` as the whole declared span because "the whole
   declared span is on disk and there is no zero-filled tail to account
   for" (`:511-514`). So every byte of every extent reads as zero
   before the guest writes anything.
3. **A fresh extent's true length is exactly its metadata length.** The
   pins give `file_length` = `overhead_sectors` × 512 for every
   `twoGbMaxExtentSparse` extent of every pinned version -- 327680
   bytes at overhead 640, 65536 at overhead 128
   (`tests/golden/qemu-create-pins.json`, case
   `vmdk-multi-sparse-2049M`). Phase 9 recorded the same fact in its
   "What later phases inherit" notes.

Taken together: the guest writes **three** regions per extent -- the
512-byte sparse header, the redundant grain directory, and the primary
grain directory -- and nothing else. The embedded descriptor area is
zeros too, because qemu "has those fields set but leaves the descriptor
area zeroed" in an extent of a multi-extent image
(`tests/helpers/vmdk_structure.py:60-62`, read out of `block/vmdk.c`),
and the file is already zeros. Then `finish_extents` trims each extent
to `overhead_sectors * 512`, which is precisely the pinned length.

Checked arithmetic for the 2 GiB extent at the default 64 KiB grain,
against the pin: grain 128 sectors, 32768 grains, 512 entries per
table, 64 tables, one 512-byte sector of directory, a 256-sector table
region. `rgd` 21, `rgd_tables` 22, `gd` 278, `gd_tables` 279,
`metadata_end` 535, `overhead` 640. The pin's header for
`vmdk-multi-sparse-2049M` extent 1 reads `rgd_offset_sectors` 21,
`gd_offset_sectors` 278, `overhead_sectors` 640, `flags` 3. It agrees.
The 1 MiB remainder extent: `gd_offset_sectors` 26, `overhead_sectors`
128, which the same formula gives.

### Two constants the shape of the plan turns on

* **`MAX_METADATA_WRITES` is 96** (`src/crates/create/src/lib.rs:145`),
  and a `MetadataPlan` stores its writes in a fixed array of that size
  (`:168`). Sixty-four extents at three writes each is 192. **A single
  plan cannot describe a split-sparse image**, and `MetadataPlan`
  returns one plan, so a per-extent entry point is forced by the return
  type rather than chosen. Decision 3.
* **`VMDK_MAX_METADATA_SCRATCH` is 4 MiB** (`lib.rs:48`, carrying a
  `TODO: tighten`), and the worst-case geometry -- a 2 GiB extent at the
  4 KiB grain floor -- needs 8232 sectors, 4,214,784 bytes, which
  exceeds it. This looks alarming and is not: the constant is used
  **only by tests** to size a `vec!` (`lib.rs:2407`, `:2481`, `:2496`,
  `:2512`, `:2522`, and the four consumer-crate test files), while the
  guest carves `GUEST_CREATE_SCRATCH_LIMIT` -- 8 MiB
  (`src/shared/src/lib.rs:773`, used at
  `src/operations/create/src/main.rs:1065`). And under decision 2 the
  per-extent plan stages only the header and the two directories: 17
  sectors, 8,704 bytes, at the 4 KiB grain, and 3 sectors, 1,536 bytes,
  at the default. The 4 MiB constant is a non-issue for this phase
  because nothing stages a table region; it would have been a live
  defect for a phase that streamed the zeros.

### `shared` has no dependencies, which settles #1036

`src/shared/Cargo.toml` declares no dependencies at all. So
`verify_output_config` cannot call `vmdk::sparse_geometry`, and
`OutputExtent` has no metadata field -- only `_reserved: u32`
(`src/shared/src/lib.rs:6130+`). The "run holds span plus metadata"
rule therefore cannot be enforced in the shared gate without either an
ABI change or inverting the dependency. Decision 7 puts it where the
grain is known.

Relatedly, `locate_virtual`'s own doc comment (`lib.rs:6515-6530`) and
`docs/vmdk/vmdk-format.md:297`, `:313` already say it is of no use to a
sparse writer. A sparse extent's metadata is addressed from
`OutputExtent::device_offset` plus a file offset, not from a virtual
one, and `device_offset` exists for exactly this
(`lib.rs:6130-6135`).

### The failed-FLUSH item is unreachable

The master plan's Future work says phase 10 "should decide whether a
failed flush must poison the store". It cannot happen:

* `BackingStore::sync` is `pub fn sync(&self)` (`backing.rs:1024`), so
  it cannot record a failure, as phase 8 measured. A failed *write*
  does poison, at `backing.rs:826` and `:875`.
* **No call-table entry flushes the output device.** The output side is
  `write_output_sector`, `read_output_sector`, `get_output_capacity`,
  `get_output_sector_size` and `get_output_config`
  (`src/shared/src/lib.rs:1190-1429`). The only flush entry is
  `fsync_input` (`:1354`, core thunk `src/core/src/main.rs:835-842`),
  and the create operation calls neither.
* `finish_extents` runs its own `self.sync()` after the trim and
  poisons the store if it fails (`backing.rs:1012-1015`), so the one
  sync that matters already withholds the finalisation token.

The virtio device does answer a guest `FLUSH` with `IOERR` via `sync()`
(`src/vmm/src/virtio/block.rs:500-505`), but no guest operation can
issue one. Decision 10 records it as unreachable rather than deciding
it.

### What the pins do and do not cover

* 80 versions, 6.0.0 to 10.2.0, in two answer groups split at 6.2.0,
  which adds `ddb.toolsVersion` (`tests/test_qemu_create_pins.py:19-31`).
* Seven sparse cases: `vmdk-multi-sparse-{1M,2G,2049M,4G,5G,21G}` and
  `vmdk-multi-sparse-5G-existing-extent`.
* Per extent they pin `flags`, capacity, grain size, descriptor offset
  and size, `rgd_offset`, `gd_offset`, `overhead`, `file_length`, the
  extent name and the descriptor text.
* **Not covered:** any grain but 64 KiB (qemu has no grain option for
  this subformat -- `tools/ci/check-vmdk-sparse-geometry.py:34-40`); any
  total size that is not a whole number of grains; grain directory
  contents; grain table contents; the extent's embedded descriptor
  area. `vmdk_structure.py:30-35` states those exclusions deliberately.
  Phase 9 read directory contents out of real images
  (`geometry.rs:16-19`) but that reading is not in the pin file.
* `vmdk-multi-sparse-2049M` is the useful shape: 2049 MiB becomes
  `RW 4194304` plus `RW 2048`, so an uneven *last extent* is pinned
  even though an uneven last *grain* is not.

### Corrections made at source

Applied to `docs/plans/PLAN-multi-extent-vmdk.md` in the same commit as
this file, so the next reader does not trip over them. A later step
should not redo these.

1. The typed-subformat Future work entry cited
   `src/vmm/src/main.rs:22150` for the `unreachable!` arm; it is at
   `:24891` (`apply_create_overrides`).
2. The extent-cap Future work entry cited
   `src/shared/src/lib.rs:8422` for `size_of::<ChainConfig>()`; the
   assertion is at `:9300`, with the const assert at `:5759-5762`.
3. The #1066 entry's "the output device's sector size defaults to
   65536" is true of convert and false of create, which is forced to
   512.
4. The #1069 entry says three unrelated arguments; there are four,
   because `open_vmdk_split_extents` also derives spans from its own
   `virtual_size` argument (`vmdk_create.rs:312-320`).
5. The failed-FLUSH entry asked phase 10 to decide; it is unreachable,
   for the reasons above.
6. The #1035 entry now names the next free `CreateResult` code, 16, and
   the host sites a new code has to reach.
7. `docs/create.md:144` is now `:151`; the refusal text is at `:265`.
8. The phase 10 intent itself now says that the descriptor is written
   by the host, that only the per-extent header and directories go
   through the guest, and that create is 512-byte sectored.

One thing the survey did **not** find: no part of phase 10's scope has
shipped. There is no multi-extent sparse writer anywhere in `src/`,
`tests/`, `tools/`, `scripts/` or the fuzz sources, behind a flag or
otherwise. Every `twoGbMaxExtentSparse` mention in `tests/` is a reader,
an oracle, or the refusal test.

## Decisions

**1. The four refusals come off, and the two silent fallbacks are
closed in the same step, before anything else can reach them.**
`vmdk_opts_from`'s `_ => MonolithicSparse`
(`src/operations/create/src/main.rs:482-485`) and
`run_create_nonraw`'s `_ => 0` (`src/vmm/src/main.rs:25007-25010`)
become exhaustive matches over every subformat number the parser can
produce, and `apply_create_overrides`' `unreachable!`
(`main.rs:24891`) gains a `3 => "twoGbMaxExtentSparse"` arm. A
subformat the host does not route must fail, not become a different
subformat. This ordering is not cosmetic: a step that lifted the
refusals first would, for the duration of that step, have a
`create -o subformat=twoGbMaxExtentSparse` that wrote a
`monolithicSparse` image and exited 0.

**2. The guest writes three regions per extent and does not write the
grain tables.** The header, the redundant directory and the primary
directory. The table regions, the embedded descriptor area and the
grain area are left as the zeros `open_concatenated_rw`'s `set_len`
already put there.

**Step 10a measured this and the decision needs no defending.** It was
planned as an accepted divergence -- identical contents, different
allocation -- and it is not a divergence at all. qemu's own grain
table regions are holes in qemu's own output: `filefrag -v` on a
qemu-created 2 GiB extent reports one extent of three 4 KiB blocks, at
logical blocks 0, 2 and 34, which are the header, the redundant
directory at sector 21 and the primary directory at sector 278. A
three-region write into an `ftruncate`d file reproduces qemu's extents
**byte for byte** (`cmp` exit 0 on all three extents of a 5 GiB image)
and **block for block** (12288 bytes allocated each, against qemu's
12288). The section that argued the trade-off has been replaced by
those measurements under `## Measurements`.

**3. A new per-extent planner entry point, and `plan_vmdk` keeps
refusing the subformat.** `MetadataPlan` holds at most 96 writes and
describes one file; a 64-extent image needs 192 writes across 64 files.
So the split-sparse path gets

```rust
pub fn plan_vmdk_sparse_extent<'a>(
    opts: &VmdkSparseExtentOpts,
    scratch: &'a mut [u8],
) -> Result<MetadataPlan<'a>, CreateError>
```

taking the extent's `device_offset`, its `capacity_sectors`, the grain
size and `num_gtes_per_gt`, and returning a three-write plan whose
`byte_offset`s are device-absolute. The guest calls it once per extent
and feeds each plan to the existing `write_plan`
(`src/operations/create/src/main.rs:752`), which already writes at
device-absolute offsets.

A consequence worth stating plainly: **phase 9's definition-of-done
item 12, "`plan_vmdk` still refuses `TwoGbMaxExtentSparse`", stays
true after this phase.** The monolithic planner is not taught the
subformat, because it structurally cannot describe one. Only
`VmdkSubformat`'s doc comment changes, which still says the split
subformats need "multi-output device support in the call table"
(`src/crates/create/src/lib.rs:249-268`) -- a sentence the 2026-12-02
amendment made obsolete.

**4. The host code goes in `src/vmm/src/vmdk_create.rs`, not
`main.rs`.** `run_create_vmdk_split_sparse` joins
`run_create_vmdk_split_flat` (`vmdk_create.rs:590`), beside the plan,
the paths, the store opener and the descriptor door it uses.
`main.rs` is 30,447 lines and the source-size ratchet is already a
consideration; the master plan carries an item about moving phase 8's
layout helpers *out* of it, and this phase should not make that worse.
`run_create` (`main.rs:24829`) gains one dispatch arm beside
`is_vmdk_split_flat_create`.

**5. #1069: the laid-out table becomes the only way to open the
store.** `open_vmdk_split_extents` currently takes `virtual_size` and
`reserved_lengths: &[u64]` as separate arguments and derives its own
`SplitLayout` from the former (`vmdk_create.rs:312-320`), so the spans
in the caller's `OutputExtentRequest`s and the spans the store is built
from are two independently computed things -- a fourth way to
disagree, on top of the three the master plan names. It becomes

```rust
pub(super) fn open_vmdk_split_extents(
    output: &Path,
    table: &OutputExtentTable,
    kind: vmdk::SplitKind,
    op: &str,
    opened: &mut CreatedOutputFiles,
) -> Result<(vmdk::SplitLayout, VmdkExtentPaths, BackingStore), SplitOpenError>
```

where `OutputExtentTable` is the value `layout_output_extents` returns:
it carries the extents, the device capacity and the sector size
together, so the store, the page and the device are three readings of
one value instead of three arguments. `output_device_capacity` and
`write_output_config` take it too, which removes their separate
capacity and sector-size parameters (`main.rs:6347`, `:6400`).

This is a change to code phase 8 landed ten days ago, and that is the
point: phase 8's review deferred it here precisely because phase 10 is
the first caller and the signature is cheaper to change before phases
11 to 13 compile against it. #1069 closes with this step.

**6. `finish_extents` is told `Some(overhead_sectors * 512)` for every
extent.** The pins give a fresh extent's file length as exactly its
overhead in bytes, for every size and every version, so the true length
is known before the guest runs and does not have to be measured
afterwards. `None` would leave each extent at its full reserved length
-- about 2.15 GB apparent -- and the descriptor would then name extents
whose files are a thousand times longer than qemu's.

**7. #1036: the "span plus metadata" rule is enforced in the create
operation, not in `verify_output_config`.** `src/shared` has no
dependencies and `OutputExtent` has no metadata field, so the shared
gate cannot compute a vmdk geometry. Putting one format's geometry into
the generic output-config gate would also make every future operation's
gate depend on vmdk.

So: the create operation, which has already computed each extent's
`SparseGeometry` in order to plan it, asserts
`geometry.metadata_len_bytes + extent.virtual_span <= extent.reserved_length`
for each `KIND_SPARSE` extent before it writes a byte, and fails with
the new error code from decision 8 if it does not hold. The host
already reserves on that rule (`main.rs:6312-6316`), so the guest's
check is the independent second opinion #1036 asks for rather than a
restatement.

A reviewer may prefer the alternative -- a metadata field in
`OutputExtent`'s `_reserved: u32` slot so the shared gate can check it.
That is an ABI page-format change for a rule only one format has, and
`_reserved` is four bytes where a metadata length is eight. #1036 is
updated to record that the rule now has a home and that the newtype it
asks for remains the only mechanical fix; the issue stays open for the
newtype.

**8. #1035 and #1066 are both closed in the gate, in one step.** A new
`CreateResult::ERROR_OUTPUT_CONFIG_UNSOUND = 16` -- the next free code,
and the codes are append-only (`src/shared/src/lib.rs:4077-4146`) --
with its host mirror constant (pattern at `main.rs:286-287`), a
`create_error_detail` arm (`main.rs:25866+`) and a host test (pattern
at `main.rs:28530`). The operation reports it for every refusal the
gate and decision 7's check can produce; the gate keeps its five
`debug_print` messages as the detail a developer reads, and the user
gets one rendered error naming the output config.

#1066 rides along because the gate already reads
`get_output_sector_size` for its capacity check (`lib.rs:6845-6847`):
each run must additionally be a whole number of device sectors.
Unreachable from create, where the device sector is 512, and testable
today with a mock call table reporting 65536 -- the pattern the gate's
existing tests use (`lib.rs:10504-10857`). Two comparisons in a
function already being edited is cheaper than leaving phase 11 to find
it.

**9. #1026, a typed VMDK subformat, stays out of scope, but its two
live hazards do not.** The bare `u8` travelling through the fuzz
override path is a maintainability problem; the two `_ =>` fallbacks
are a wrong-output problem in the path this phase opens. Decision 1
fixes the latter by making every match exhaustive, which is what a
typed subformat would have given for free. The type itself touches five
descriptor builders and every `-o` parser, and #965 already records
that the builders want unifying first.

**10. The failed-FLUSH Future work item is recorded as unreachable and
retired, not decided.** No call-table entry flushes the output device,
so no guest operation can fail a flush; and `finish_extents` already
poisons on its own sync failure. The entry is rewritten to say so, with
the note that it becomes a live question only if an output flush entry
is ever added -- at which point `sync` taking `&self` is the thing to
revisit.

**11. `grain_size` is accepted for this subformat, and labelled
instar-only.** qemu-img has no grain option for `twoGbMaxExtentSparse`
at all, so there is no oracle for a non-default grain and parity is
undefined rather than broken. Two things decide it anyway: instar's
`monolithicSparse` already accepts `grain_size`, and refusing it on the
split subformat would make instar's own subformats disagree with each
other -- which is the complaint #964 records about the `ddb.*` block and
is a bad pattern to repeat. And phase 9 built and tested the geometry
across the whole 4 KiB..64 KiB range for this reason.

**Step 10a confirmed it on 2026-12-13 and decision 11 stands**, more
firmly than planned: qemu-img 10.0.13 does not merely open a
4 KiB-grain split-sparse image, it `info`s it as `cluster_size: 4096`,
`check`s it clean, `convert`s it to a raw that is byte-identical to the
raw of qemu's own image, and `qemu-io`-writes across an extent boundary
and reads the patterns back. Grains 8192, 16384 and 32768 behave the
same. That is one version, not the 80 the pins cover, and it is
recorded as such.

`zeroed_grain` stays ignored for sparse subformats, matching
`monolithicSparse` and what `docs/create.md:145-146` already
documents. `preallocation=falloc|full` stays a no-op and `metadata`
stays refused, per `PLAN-bat-population.md`'s measured parity result.
A backing file is refused: the master plan puts `twoGbMaxExtent*` in a
backing chain out of scope, and the flat split writer already refuses
one (`vmdk_create.rs:457-478`).

**12. A size that is not a whole number of grains is measured in step
10a before the rule is written.** Every pinned size is a grain
multiple, so instar has no oracle for, say, `2049M + 512` bytes. The
geometry rounds the grain count up (`geometry.rs:255-257`, `div_ceil`),
which is almost certainly what qemu does, but "almost certainly" is the
word this plan has been burned by: nothing in a later phase may assert
a qemu-img behaviour phase 1 did not measure, and this one it did not.
Step 10a measured it against the host's qemu-img 10.0.13 on
2026-12-13, and instar already computes qemu's answer: the last
extent's declared sector count and its header capacity are the raw
remainder in 512-byte sectors, never grain-rounded, and only
`overhead_sectors` rounds up to a whole grain. qemu's headers matched
the formula at every capacity measured, 2049 and 1 sectors included, so
**10d needs no rounding rule written and `docs/quirks.md` needs no
entry for this.** A total size that is not a multiple of 512 rounds up
to the next sector, which is what `vmdk::split_layout` already does
(`src/crates/vmdk/src/lib.rs:406`).

## The argument against decision 2, retired

This section argued at length that decision 2 accepted an allocation
difference from qemu-img for three reasons. **Step 10a measured it away
on 2026-12-13: there is no difference to accept.** qemu does not write
the grain table regions either, so the three-region write is parity
rather than a departure from it, on content and on allocation both. The
measurements are under `## Measurements`; the reasoning that is still
load-bearing -- that writing the zeros would mean pushing 257 MiB
through an 8 MiB guest scratch budget for no byte of difference -- has
moved into decision 2 itself.

Kept as a heading rather than deleted because the master plan's phase 9
section and this plan's own earlier text both describe the metadata as
something a writer streams, and a reader who comes looking for the
trade-off should find the measurement that settled it.

## Steps

Two gates, marked below. Effort and model per the master plan's
roster; the briefs front-load the survey above so the sub-agents do not
repeat it.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 10a | xhigh | opus | none | **Measure before anything is written.** Three questions, against the host's `qemu-img` (10.0.13, Debian `1:10.0.13+ds-0+deb13u1`) in a scratch directory, never against a belief. (1) A total size that is not a whole number of grains: `qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse x.vmdk <size>` for a size whose last extent is not grain-aligned, e.g. 2049 MiB + 512 bytes and 1 MiB + 512 bytes. Record the descriptor's `RW` sector counts, every extent's header via `python3 -c` against `tests/helpers/vmdk_structure.py`, and `overhead_sectors`. Compare with what `vmdk::sparse_geometry(capacity, 128, 512)` gives for the same capacity -- the formula is at `src/crates/vmdk/src/geometry.rs:222`, and `div_ceil` at `:255-257` is the rounding in question. (2) Does `qemu-img info` and `qemu-img check` open a split-sparse image whose grain is **not** 64 KiB? qemu cannot create one, so build one by hand: write the three regions decision 2 names into set_len'd files with a short Python script, using the geometry for a 4 KiB grain, then point qemu-img at the descriptor. This decides whether decision 11's accepted `grain_size` produces something only instar can read. (3) Confirm, by `du` on a qemu-created 5 GiB split-sparse image and on its extents, how much qemu's grain-table zeros actually allocate, so decision 2's claim is a number rather than an inference. **Write nothing into `src/`.** Report the measurements and stop -- this is gate 1. Put every command and its raw output in the report; `## Measurements` in this plan file is where they will land. |
| | | | | **GATE 1.** Report and stop. Step 10a decides decision 12's rule, confirms or breaks decision 11, and puts a number on decision 2. |
| 10b | high | opus | none | **#1069: one value ties the table, the store and the device.** Introduce `OutputExtentTable` in `src/vmm/src/main.rs` beside `layout_output_extents` (`:6221`) as what that function returns: the `Vec<OutputExtent>`, the device capacity and the sector size, with accessors and no public constructor that takes them separately. Change `output_device_capacity` (`:6347`) and `write_output_config` (`:6400`) to take it instead of their current separate capacity and sector-size arguments. Change `open_vmdk_split_extents` (`src/vmm/src/vmdk_create.rs:312`) to take `&OutputExtentTable` in place of `virtual_size` and `reserved_lengths: &[u64]`, and to derive its `SplitLayout` extent spans from the table rather than from its own `virtual_size` -- that independent derivation is the fourth disagreement path the survey found. `BackingStore::open_concatenated_rw` (`src/vmm/src/backing.rs:430`) keeps its `&[(PathBuf, u64)]` shape; the point is that only the table can produce that slice. Update `test_concatenated_rw_boundaries_match_the_published_table` (`backing.rs:1746-1830`) so the test's four independent inputs become one. Remove the `#[allow(dead_code)]` at `main.rs:6219`, `:6345`, `:6399`, `backing.rs:429`, `:927` and `vmdk_create.rs:311` only where a caller now exists -- some will still have none until 10f. Closes #1069; say so in the commit. |
| 10c | high | opus | none | **The gate reports, and #1066 closes.** Add `CreateResult::ERROR_OUTPUT_CONFIG_UNSOUND = 16` to `src/shared/src/lib.rs` (the existing codes are `:4077-4146`, append-only, last is `ERROR_PARENT_SIZE_MISMATCH = 15`). Mirror it host-side (pattern at `src/vmm/src/main.rs:286-287`), add a `create_error_detail` arm (`:25866+`, last arm `:25930`) whose text names the output extent table, and a host test (pattern at `:28530`). Then, in `verify_output_config` (`src/shared/src/lib.rs:6805`), add the #1066 rule: every `reserved_length` must be a whole number of `get_output_sector_size()` bytes, not only of `VMDK_SECTOR_SIZE`. The function already reads that call-table entry at `:6845-6847`, so no ABI change and no version bump -- `CallTable::VERSION` stays 21 (`:1759`). Test it with the mock call table the gate's existing tests use (`:10504-10857`), reporting a 65536 sector size against a run of whole 512-byte sectors that is not a whole device sector. Closes #1066. Do **not** add a span-versus-metadata rule here: `src/shared` has no dependencies and cannot compute a vmdk geometry; that check is 10e's, per decision 7. |
| 10d | high | opus | none | **The per-extent planner.** Add `plan_vmdk_sparse_extent` and `VmdkSparseExtentOpts` to `src/crates/create/src/lib.rs`, `no_std`, panic-free, returning a `MetadataPlan` of exactly three writes at device-absolute `byte_offset`s: the 512-byte sparse header at `device_offset`, the redundant grain directory at `device_offset + rgd_offset_sectors * 512`, and the primary grain directory at `device_offset + gd_offset_sectors * 512`. Build the header with `vmdk::build_sparse_header` (`src/crates/vmdk/src/lib.rs:141`) passing the real `rgd_offset_sectors` so `FLAG_USE_RGD` is set and `flags` is 3, as every pinned extent has. Fill each directory with `vmdk::fill_grain_directory` (`src/crates/vmdk/src/geometry.rs:442`), which takes the `GrainDirectoryCopy` and a first-entry index -- each directory addresses the tables that immediately follow *it*, which is why the two `*_tables_offset_sectors` fields differ; getting this backwards is the mutation step's first target. Write **no** grain tables and **no** embedded descriptor: decision 2. Scratch needed is 1 + 2 × `directory_sectors` sectors, 8,704 bytes at the 4 KiB grain. Refuse, rather than clamp, anything `sparse_geometry` refuses and anything whose three writes would overlap. `plan_vmdk` is **not** taught the subformat and `plan_vmdk_rejects_deferred_subformat` (`lib.rs:2469`) keeps passing; update `VmdkSubformat`'s stale doc comment (`:249-268`), which still says the split subformats need multi-output-device call-table support. |
| | | | | **GATE 2.** After 10b, 10c and 10d, before 10e. `OutputExtentTable`, `plan_vmdk_sparse_extent`'s signature and the new error code are what phases 11, 12 and 13 compile against, which is the reason phase 8 and phase 9 both gated on their signatures. Agree the shape before the guest and host are written against it. |
| 10e | xhigh | opus | none | **The guest writes the extents.** In `src/operations/create/src/main.rs`: make `vmdk_opts_from`'s subformat match exhaustive (`:482-485`, decision 1), and add a split-sparse arm to `_start`'s `match target` (`:1081-1100`) -- it cannot reuse the `(plan, resolved_unit_size)` shape, because one image needs one plan per extent. The arm reads the output extent table with `shared::verify_output_config` (`src/shared/src/lib.rs:6805`), which is this call's first non-test caller; then, for each `KIND_SPARSE` extent, computes `vmdk::sparse_geometry` from the extent's `virtual_span`, checks decision 7's rule (`metadata_len_bytes + virtual_span <= reserved_length`, failing with `ERROR_OUTPUT_CONFIG_UNSOUND`), calls `plan_vmdk_sparse_extent` with the extent's `device_offset` (`lib.rs:6130-6135`), and feeds the plan to the existing `write_plan` (`:752`). Addressing is from `device_offset` plus a file offset, **not** through `locate_virtual`, which its own doc comment says is of no use to a sparse writer (`shared/src/lib.rs:6515-6530`). Return the total bytes written. Constraints: `no_std`, the 768 KB per-operation binary cap, and `make check-binary-sizes` must pass -- `create.bin` was about 59 KB of 768 KB at phase 9, so there is room, but record the new figure. `write_plan` debug-asserts that offsets and lengths are whole device sectors; create forces a 512-byte device sector (`src/vmm/src/main.rs:26346-26350`), so that holds, and the plan must not rely on it holding for any other sector size. |
| 10f | xhigh | opus | none | **The host runs it, and the refusals come off.** Add `run_create_vmdk_split_sparse` to `src/vmm/src/vmdk_create.rs` beside `run_create_vmdk_split_flat` (`:590`): build the `OutputExtentRequest`s from `vmdk_split_create_plan` (`:220-262`, which already handles `SplitKind::Sparse`, the `-sNNN` naming, the extent-count cap and the pre-existing-extent refusal), each with `metadata_length` from `SparseGeometry::metadata_len_bytes`; lay them out; open the store through `open_vmdk_split_extents`; write the config page with `write_output_config`; run the guest; call `finish_extents` with `Some(overhead_sectors * 512)` per extent (decision 6); write the descriptor through `vmdk_split_descriptor_for_finished_extents` (`:422`), which is token-gated on finalisation; `render_create_success` (`:520`). On any error, `remove_created` -- create removes what it created, unlike convert. Then lift the four refusals: the `-o` parser (`src/vmm/src/main.rs:21705-21710`) and its test (`:27325`), the clap `value_parser` (`:12274-12276`) and its test (`:27338`), `validate_create_args` (`:26395-26407`), and the `run_create` dispatch (`:24829`) which gains an arm beside `is_vmdk_split_flat_create`. Close decision 1's two fallbacks: `run_create_nonraw`'s `_ => 0` (`:25007-25010`) becomes exhaustive, and `apply_create_overrides`' `unreachable!` (`:24891`) gains the `3` arm. Apply decision 11's option rules: `grain_size` accepted, `zeroed_grain` ignored, `preallocation` as for the other sparse subformats, backing file refused. Invert the refusal test at `tests/test_create_vmdk_split_flat.py:351-368`. |
| 10g | high | opus | none | **Prove it against qemu.** Rust unit tests for `plan_vmdk_sparse_extent` holding the three measured geometries as literals, and a Python integration test modelled closely on `tests/test_create_vmdk_split_flat.py` (443 lines: pinned lengths, the pre-existing-extent refusal, the 64-extent ceiling, a zero size, and its `FORBIDDEN_IN_REFUSALS` check). The test must, for each of the pinned sizes 1M, 2G, 2049M, 4G, 5G and 21G: create with instar, assert every extent's `file_length` equals `overhead_sectors * 512` and equals the pin's `extent_lengths` (`tests/golden/qemu-create-pins.json`, read through `tests/helpers/qemu_pins.py`), and `structural_diff` instar's image against a `qemu-img`-created one through `tests/helpers/vmdk_structure.py` with an empty diff. Add the non-grain-multiple size step 10a measured. The structural parser deliberately ignores grain directory and table contents (`vmdk_structure.py:30-35`), so **also** assert the directory bytes directly: read both copies out of instar's extent and check each entry is the sector of the table it addresses. That is the one thing no existing oracle covers and the thing decision 2 and `fill_grain_directory`'s copy argument can both get wrong. Do **not** run `make test-ci` or `make test-integration` on this host (instar#996 takes the host down); run the touched test classes only and let CI run the suite. |
| 10h | medium | sonnet | none | **Mutation-check the new guards**, with the `mutation-check` skill. At least: swap the two `GrainDirectoryCopy` arguments so each directory addresses the far copy's tables; drop the `FLAG_USE_RGD` bit by passing `rgd_offset_sectors` 0; pass `None` instead of `Some(overhead * 512)` to `finish_extents`; relax decision 7's `<=` to `<`; remove the #1066 device-sector rule; and make one of decision 1's exhaustive matches a `_ =>` again. Each must fail a named test, and the test that catches it must be the test aimed at it. Record the results in `## Measurements`. Restore every file afterwards and clear `__pycache__` -- a same-length restored mutant in the same second keeps running from a stale `.pyc`. |
| 10i | medium | sonnet | none | **Documentation.** `docs/create.md`: move `subformat=twoGbMaxExtentSparse` out of the "Rejected" list (`:150-151`), fix the refusal text at `:265-267`, and drop the split subformats from the future-work list at `:672-673`, which has been wrong since phase 5 shipped `twoGbMaxExtentFlat` -- one provably false line about this plan's own work, fixed here rather than left for phase 17. `docs/vmdk/vmdk-extents.md`: it currently says no operation asks for a multi-extent output, which this phase falsifies. `docs/quirks.md`: **not** an entry for decision 2 or decision 12 -- step 10a measured both as parity, so there is no divergence to document and an entry would be wrong -- but do record decision 11's `grain_size`, as an option qemu-img has no equivalent for rather than as a divergence, noting that 10.0.13 reads what instar writes and that the other 79 pinned versions are unmeasured. `docs/vmdk/vmdk-format.md`: that a created extent's tables are left as holes rather than written zeros. Master plan: `Future work` entries for #1035, #1036, #1066, #1069 and the failed-FLUSH item updated to what this phase did, and the phase 10 row and `index.md` row to `In progress`. Check that no fact about the geometry or the zero tables is stated differently on two pages. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Decision 2 is wrong and instar's images are missing something a reader needs. | **Largely retired by step 10a**, which showed a three-region write reproduces qemu's extents byte for byte and block for block. What remains is that instar's writer is not that script: step 10g's `structural_diff` against a `qemu-img`-created image at six pinned sizes with an empty diff required, a `cmp` of instar's extents against qemu's, and a direct assertion on both grain directories' bytes, which no existing oracle covers. |
| The refusals come off before the silent fallbacks are closed, and a `create` writes a `monolithicSparse` image reporting success. | Decision 1 makes both edits parts of step 10f, and the step's brief states the ordering. Step 10h mutates one match back to `_ =>` to prove a test notices. |
| Each directory addresses the far copy's tables. | Not derivable from the pins -- phase 9 settled it by reading real extents -- and it is invisible to `structural_diff`. 10g asserts the bytes and 10h's first mutation is this swap. |
| #1069's signature change breaks phase 8's tests subtly, so the test still passes while checking less. | 10b rewrites `test_concatenated_rw_boundaries_match_the_published_table` as part of the change rather than leaving it compiling against a shim, and the gate 2 review reads the test rather than the summary. |
| The 4 KiB grain is accepted, qemu cannot read the result, and instar ships an unreadable image. | Step 10a builds one by hand and points `qemu-img info` and `check` at it, before decision 11 is final. If qemu refuses it, `grain_size` is refused for this subformat and decision 11 is reversed in the gate-1 report. |
| A non-grain-multiple size silently writes a geometry qemu disagrees with. | Decision 12 forbids asserting it: step 10a measures it, and the plan records the answer before 10d writes the rule. |
| 64 extents × ~2.15 GB of `set_len` fills a filesystem without sparse support. | Pre-existing: phase 5's flat writer already `set_len`s 2 GiB per extent, and the master plan measured a 5 GiB flat image occupying 4 KiB. Not new behaviour, and not this phase's to change. |
| Scope creeps into phase 11 because convert now looks close. | Convert's grain tables are not zero, so none of decision 2 transfers, and the "reuse the emitter or keep the data-driven writer" question is phase 11's by phase 9's decision 10. The definition of done claims nothing about convert. |
| The guest grows past a binary limit. | `make check-binary-sizes` is a definition-of-done item and the new `create.bin` figure is recorded. `create.bin` was about 59 KB of 768 KB after phase 9. |

## Definition of done

Falsifiable items. The ones about qemu-img name the measurement.

1. `instar create -f vmdk -o subformat=twoGbMaxExtentSparse out.vmdk 5G`
   writes `out.vmdk` plus `out-s001.vmdk`, `out-s002.vmdk`,
   `out-s003.vmdk`, exits 0, and `qemu-img info out.vmdk` opens it and
   reports a 5 GiB virtual size. The same holds for `--subformat`.
2. For each of 1M, 2G, 2049M, 4G, 5G and 21G, every extent's file
   length equals the corresponding `extent_lengths` entry in
   `tests/golden/qemu-create-pins.json`, and equals that extent's
   `overhead_sectors` × 512.
3. For each of those sizes, `vmdk_structure.structural_diff` between
   instar's image and a `qemu-img`-created image of the same size is
   empty.
4. Both grain directories of a created extent are asserted entry by
   entry against the tables they address, in a test, and the primary
   directory's entries differ from the redundant copy's. This is not
   covered by item 3.
5. Every created extent's header has `flags` 3 and a non-zero
   `rgd_offset_sectors`.
6. No grain table is written, and that is parity rather than a
   departure. A test shows the grain table region of a created extent
   reads as zeros, and that instar's allocated blocks **equal**
   qemu-img's for the same image rather than merely being below the
   apparent length -- step 10a measured both at 12288 bytes per 2 GiB
   extent, so the weaker inequality would pass a writer that allocated
   the tables. Where the comparison is run, the filesystem is recorded,
   since hole behaviour is a property of it and step 10a measured ext4
   only.
7. `plan_vmdk` still refuses `TwoGbMaxExtentSparse`, and
   `plan_vmdk_rejects_deferred_subformat` still passes. The split path
   does not go through the monolithic planner.
8. A single `MetadataPlan` is never asked to describe more than one
   extent: `plan_vmdk_sparse_extent` returns three writes, and the
   guest calls it once per extent.
9. `OutputExtentTable` is the only way to open a multi-extent output
   store, to compute its device capacity, and to write its config page.
   `open_vmdk_split_extents` no longer takes `virtual_size` or a
   separate `reserved_lengths`. #1069 is closed.
10. `CreateResult::ERROR_OUTPUT_CONFIG_UNSOUND` exists, is 16, is
    rendered by `create_error_detail` with text naming the output
    extent table, and a host test asserts the rendered message. #1035
    is closed.
11. `verify_output_config` refuses a run that is not a whole number of
    device sectors, and a unit test with a mock 65536-byte sector size
    proves it. `CallTable::VERSION` is still 21 and no page format
    changed. #1066 is closed.
12. The guest refuses an extent whose `reserved_length` is less than
    `virtual_span + metadata_len_bytes`, with the new error code, and a
    test drives it. #1036's entry records that the rule now has a home
    and that the issue stays open only for the newtype.
13. No subformat number reaches a `_ =>` arm that picks a different
    subformat: `vmdk_opts_from`, `run_create_nonraw` and
    `apply_create_overrides` all match exhaustively, and a test covers
    each.
14. `grain_size` is accepted for the subformat and step 10a's finding
    on whether qemu-img can read a non-default-grain image is recorded.
    If it cannot, `grain_size` is refused instead and decision 11 is
    marked reversed.
15. A backing file is refused for the subformat, with a test.
16. Step 10a's three measurements are in `## Measurements` with their
    raw commands and output, and decision 12's rule is whatever they
    showed.
17. Step 10h's mutation results are recorded; every listed mutation
    fails a named test and the test that catches it is the one aimed at
    it.
18. `make instar` builds, `make lint` is clean,
    `make check-binary-sizes` passes with the new `create.bin` size
    recorded, `make test-rust` passes, and
    `pre-commit run --all-files` passes with new files `git add`ed
    first, since the gate is blind to untracked files.
19. `tools/source-size-baseline` is satisfied, or the growth is
    explained in the pull request body. No new code was added to
    `src/vmm/src/main.rs` that could have gone in
    `src/vmm/src/vmdk_create.rs`.
20. `docs/create.md` no longer lists `twoGbMaxExtentSparse` as rejected
    nor the split subformats as future work;
    `docs/vmdk/vmdk-extents.md` no longer says no operation asks for a
    multi-extent output; `docs/quirks.md` records decision 11 and
    records **nothing** for decision 2 or decision 12. (As written this
    item asked for a decision 2 entry; gate 1 retired that, because
    step 10a measured the three-region write as parity on content and
    on allocation both, so there is no divergence to disclose and an
    entry would state a false one. Amended here rather than left
    contradicting the gate-1 note under `## Execution notes`.)
21. No fact about the four regions, the geometry or the zero tables is
    stated differently on two pages: the master plan's phase 10
    section, this plan, `docs/vmdk/vmdk-format.md` and the crate doc
    comments agree.
22. The failed-FLUSH Future work entry says it is unreachable and why,
    naming the absence of an output flush call-table entry.

## Measurements

### Step 10a, 2026-12-13

One version only: `qemu-img version 10.0.13 (Debian
1:10.0.13+ds-0+deb13u1)`, kernel `6.12.121+deb13-amd64`, scratch on
ext4 with 4 KiB blocks. The plan's standing rule is that no phase
asserts a qemu-img behaviour phase 1 did not pin across its 80 builds,
so everything here is evidence for an instar rule and a candidate for
phase 14 to pin, never a claim about all versions. The management
session reproduced the three load-bearing results independently before
recording them.

**(i) A size that is not a whole number of grains changes nothing.**
`qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse` exits 0 for
every size measured, and the last extent carries the raw remainder:

| size, bytes | descriptor `RW` lines |
|---|---|
| 1049088 (1M + 512) | `RW 2049` |
| 2148532736 (2049M + 512) | `RW 4194304`, `RW 2049` |
| 4294967808 (4G + 512) | `RW 4194304`, `RW 4194304`, `RW 1` |
| 1048577 (not a whole sector) | `RW 2049` |
| 513 | `RW 2` |

Headers read with `tests/helpers/vmdk_structure.py:parse_vmdk` and
compared against the geometry: every extent matched on
`rgd_offset_sectors`, `gd_offset_sectors`, `overhead_sectors` and
`file_length == overhead_sectors * 512`. The unaligned capacities 2049,
2 and 1 all give `(21, 26, 128)` and a 65536-byte file; a full 2 GiB
extent gives `(21, 278, 640)` and 327680; a 1 GiB tail gives
`(21, 150, 384)` and 196608. `flags` is 3 throughout. So the only
rounding qemu does is to the next 512-byte sector for a total that is
not a whole one, and to a whole grain for `overhead_sectors` -- which
`vmdk::split_layout` and `vmdk::sparse_geometry` already compute.

A divergence that is not this phase's: `qemu-img create ... 0` exits 0
and writes a descriptor with **no extent lines**, where instar refuses
(`src/vmm/src/vmdk_create.rs:228`). That refusal predates this phase
and is deliberate; 10g keeps a test for it.

**(ii) A 4 KiB-grain split-sparse image is not instar-only.** qemu-img
cannot create one, so it was built by hand; the default-grain control
built the same way is byte-identical to qemu's own output, which is
what makes the 4 KiB result about the grain rather than about the
builder. On that image qemu-img `info` reports `cluster_size: 4096` and
the right virtual size, `check` reports no errors, `convert -O raw`
produces a raw byte-identical to the raw of qemu's own image, and
`qemu-io` wrote patterns across an extent boundary and read them back
with `check` still clean. Grains 8192, 16384 and 32768 behave the same.

**(iii) qemu does not allocate the grain tables either.** Fresh
creates, after `sync`, `stat -c %s` / `du --block-size=1`:

| image, 5 GiB | apparent, per extent | allocated, per extent |
|---|---|---|
| qemu `twoGbMaxExtentSparse` | 327680, 327680, 196608 | 12288 each |
| hand-built, default grain | 327680, 327680, 196608 | 12288 each |
| hand-built, 4 KiB grain | 4214784, 4214784, 2113536 | 20480, 20480, 16384 |
| qemu `twoGbMaxExtentFlat` | 2147483648, 2147483648, 1073741824 | 4096 each |

`filefrag -v` on a qemu-created 2 GiB sparse extent reports **one
extent of three 4 KiB blocks**, at logical blocks 0, 2 and 34 -- the
header, the redundant directory at sector 21, and the primary directory
at sector 278. `SEEK_DATA`/`SEEK_HOLE` gives the same three ranges.
So the bytes qemu allocates that a three-region write would leave as a
hole is **zero**, at the default grain and at the 4 KiB floor. A
zeros-writing implementation would have allocated 262144 bytes per
2 GiB extent at the default grain and 4194304 at the floor; qemu
allocates neither.

Not measured: any filesystem but ext4, any qemu-img but 10.0.13, and
whether instar's own flat writer allocates the 4096-byte block at
offset 0 that qemu's flat extents carry (that needs a build, and the
flat writer is phase 5's).

Replay script, which rebuilds everything from an empty directory:
`scratchpad/step10a/scripts/run-all.sh`, with the full 1419-line
transcript beside it. The scripts are session scratch and are not
committed; what they established is recorded above.

### Step 10h, 2026-12-13

Six mutations, five killed by the test aimed at them. Four ran through
`tools/mutate-differencing.sh`, which already carried cases for them;
the rest were hand-mutated from a copy, with the file restored from
that copy and the restore verified by `md5sum`. Every integration run
was a single module, classified with `tools/ci/check-stestr-run.sh`
rather than read off the totals block.

| Mutation | Killed by | Aimed? |
|---|---|---|
| The two grain directory copies swapped | `the_two_directories_hold_different_bytes`, `each_directory_addresses_the_tables_that_follow_it`, and the Python directory assertion | Yes |
| `rgd_offset_sectors` passed as 0, dropping the redundant-directory flag | `the_header_flags_declare_the_redundant_directory`; the pin and structure tests catch it on the Python side | Yes, in Rust |
| `finish_extents` given `None`, leaving extents at their full run | `test_every_extent_is_exactly_its_overhead_long`, and the whole-pin comparison | Yes |
| The guest's run check relaxed from `<=` to `<` | about ten of the seventeen tests, because the host reserves exactly the amount the relaxed check then refuses | **No -- a boundary kill, not a test aimed at a short run** |
| The device-sector rule removed from the gate | `verify_output_config_refuses_a_run_that_is_not_whole_device_sectors` and `..._refuses_a_device_whose_sectors_have_no_size` | Yes |
| An exhaustive subformat match made a wildcard again | `only_the_guest_written_vmdk_subformats_reach_the_guest_dispatch` | Yes |

**A seventh mutation, added beyond the brief, survived.** With the
guest's run check replaced by `true` rather than loosened to `<`, all
seventeen tests passed. The `<=`-to-`<` kill above is therefore about
the exact-fit boundary and not about refusing a short run at all: the
rule the check exists for was **untested**.

That made definition-of-done item 12 false as written -- it promises a
test drives the refusal -- and the check could not be tested where it
sat. It is unreachable from the CLI by construction, because the host
reserves on the same rule, and `src/operations/create` is excluded
from both workspace clippy and `make test-rust`, so there is no
unit-test harness in that crate either. The predicate was therefore
moved to a method on `shared::OutputExtent`, which `make test-rust`
does cover, with the metadata length supplied by the caller so that
`src/shared` keeps its zero dependencies -- the same constraint that
kept the rule out of `verify_output_config` in the first place. The
guest's use of it stays unreachable, which is correct: it is defence
against a host that disagrees with itself, and the rule is now tested
even though that path is not.

Recorded rather than quietly fixed because the survivor is the
finding. A mutation suite that only ever confirms what its author
expected is not evidence, and this one earned its cost on the one
case nobody had asked for.

## Execution notes

Departures from this plan and decisions taken while running it, in the
order they happened. Dates are Australia/Sydney.

### The back brief, 2026-12-13

Decisions 2, 5 and 8 were put to the operator before any step ran, each
being a call a reviewer could reasonably take the other way: leaving the
grain tables as holes, changing a signature phase 8 landed three days
earlier, and folding #1066 into a gate being edited for #1035. All
three were confirmed as planned. Permission to push the branch and open
the pull request was granted for this phase at the same time, so step 5
of the run does not ask again.

### Gate 1, after step 10a, 2026-12-13

The gate's three questions all resolved in the planned direction, so no
step's scope changed -- but one of them resolved for a different reason
than the plan gave, and that is recorded rather than quietly absorbed.

**Decision 2 was planned as an accepted divergence and is not a
divergence.** The plan said instar's extents would match qemu's
contents and differ in allocation, and argued that trade at length.
qemu's grain table regions are holes in qemu's own output, so a
three-region write reproduces its extents byte for byte and block for
block. `## The argument against decision 2` is retired to a pointer,
decision 2 now carries the measurement, definition-of-done item 6 was
tightened from "allocated blocks below the apparent length" to
"allocated blocks equal qemu's" -- the weaker form would have passed a
writer that allocated the tables -- and step 10i no longer writes a
`docs/quirks.md` entry for it, because there is nothing to disclose.

**Decision 12 needs no rule written.** instar already computes qemu's
answer for an unaligned size, so 10d is unchanged and `quirks.md` gains
nothing here either.

**Decision 11 stands, strengthened.** qemu-img 10.0.13 reads, checks,
converts and writes a 4 KiB-grain split-sparse image. Step 10i's
`quirks.md` entry is re-aimed from "an instar-only divergence" to "an
option qemu-img has no equivalent for", with the 79 unmeasured versions
stated.

Six candidates for phase 14 to pin came out of the step and are in
`## Measurements`; they are phase 14's, not this phase's, and no issue
is filed for them because the master plan's phase 14 row is their home.

### Steps 10b, 10c, 10d and gate 2, 2026-12-13

Three steps landed before gate 2, each reviewed against the tree
rather than against its report.

**10b**, #1069, `a1e63c16`. Two departures from decision 5 were kept.
`output_device_capacity` is deleted rather than re-signed, because a
free function taking the table and returning its own field is a no-op
wrapper; the capacity is computed once at layout, off the running
offset the loop already checks for overflow. And the split opener
still cuts the image with `vmdk::split_layout` rather than assembling
a `SplitLayout` itself: that type has one constructor precisely so two
callers cannot derive the cut differently, which is the same invariant
#1069 is about, so the table feeds the virtual size in and the cut is
then verified against it -- extent count and per-extent span --
refusing a disagreement before anything is opened. A test-only
constructor exists because every refusal `write_output_config` and the
store constructor make is now unreachable from a laid-out table, which
is the point of the type and would otherwise have deleted six tests.

The same commit corrects a paragraph in `docs/vmdk/vmdk-format.md`
that has been false since phase 9: a sparse extent reserves its span
*plus its metadata*, and the headroom the page said "will arrive" on
`OutputExtentRequest` is already there. Fixed rather than left to 10i
because 10b added text immediately above it.

**10c**, #1035's code and #1066, `09f70d80`. The rendered message was
tightened in review -- it said twice that nothing on the command line
was at fault -- and checked against its siblings in
`create_error_detail` first, which really are 40-60 words of prose
with advice, and against the two existing places instar tells a user a
failure is its own. #1035's issue text asks that the rendered message
reuse the `debug_print` wording; this phase deliberately did not,
because those five messages are what `--verbose` prints for a
developer and the rendered line is what a user reads. #1035 stays open
until 10e gives the code a producer.

One extra was kept: a test that only asserted every create code has a
non-empty detail now also asserts it is not the generic fallback,
which a code with no arm of its own had been passing.

**10d and gate 2**, `74d40627`. The signature is accepted as built,
including `grain_size` in bytes while `capacity_sectors` is in
sectors: taken in sectors, a 4097-byte grain arrives pre-divided as 8
and passes the power-of-two check as 4096, so that check has to see
the caller's bytes, and the unit matches `VmdkCreateOpts::grain_size`.

The gate took the two decisions the step raised. **A new
`CreateError::InvalidExtentLayout`**, because the alternative mapped an
unaligned extent base onto `InvalidVirtualSize`, which
`create_error_detail` renders as "virtual size out of range for
format" -- sending a user to vary the one thing not at fault, which is
the failure 10c's own message exists to prevent. It reports as
`ERROR_OUTPUT_CONFIG_UNSOUND`, giving that code its first producer.
And **the planner moved to its own module** beside its tests, on the
`vmdk::geometry` precedent, re-exported so the public paths later
phases compile against do not move; +686 lines into a `lib.rs` the
source-size ratchet already tracks is what module extraction is for,
and it is cheaper now than after phases 11 to 13 land on it.

`make instar` was run on 10d rather than only `make test-rust`,
because `src/operations/create` is excluded from both workspace
clippy and `test-rust`, so the new `map_create_error` arm compiles
nowhere else. It exits 0.

## Back brief

Before executing any step, back brief me on your understanding of this
plan and how the work you intend to do aligns with it.

Two gates, both because the thing being gated is cheap to propose and
expensive to redo:

* **After step 10a, before 10b.** The measurement decides decision
  12's rounding rule, confirms or reverses decision 11's accepted
  `grain_size`, and turns decision 2's allocation claim into a number.
  Report the raw commands and output and stop.
* **After steps 10b, 10c and 10d, before 10e.** `OutputExtentTable`,
  `plan_vmdk_sparse_extent`'s signature and
  `ERROR_OUTPUT_CONFIG_UNSOUND` are what phases 11, 12 and 13 compile
  against, and 10b changes a signature phase 8 landed. Agree the shape
  before the guest and the host are written against it.
