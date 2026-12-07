# Multi-extent VMDK phase 7: the guest side of a multi-extent output

## Status: In progress

## Planning effort

High, as the master plan asks for phases 3, 6, 7 and 8: this phase
decides the shape of the resolver that phases 9, 10 and 11 compile
against, and the shape is the whole of the work. The code is perhaps
two hundred lines; choosing what it returns is the part that is
expensive to change later.

Review effort: the master plan sets none for this phase beyond the
standing "verification that is not optional" list, which this plan
carries into its definition of done.

## Scope

**In.** The guest-side half of a multi-extent output, as pure code
over the `OutputConfig` page phase 6 shipped:

* resolving a *virtual* offset -- a byte position in the image the
  output represents -- to the extent that owns it, that extent's base
  in the output device's address space, and how much of the extent is
  left after that position;
* the gate a guest runs once before it trusts the page at all: absent,
  present-but-unreadable, present-but-unsound, and present-but-at-odds
  -with-the-device;
* tests that prove the two resolvers agree, mutation cases that prove
  the new refusals bite, and a re-measurement of the guest binaries.

**Out.**

* **Everything that writes.** `write_concatenated`, opening extents
  read-write, computing reserved lengths, writing the page, refusing a
  write that would leave a reserved run, path rules, flushing and
  part-way cleanup are all phase 8, which owns the host side. Phase 7
  may compute whether an offset lies inside a run; it may not enforce
  anything about a write. The intent's "bounds" clause straddles that
  line and this plan draws it here deliberately.
* **Geometry.** Grain directories, grain tables and anything that
  decides how much metadata a sparse extent needs are phase 9.
* **Any operation.** No file under `src/operations/` is touched, and no
  operation calls the new code. The first real consumers are phases 9
  and 10. See decision 6 for why that is accepted rather than fixed
  here.
* **Any call-table change.** Phase 7 appends no entry and
  `CallTable::VERSION` stays 21. Phase 6 already added
  `get_output_config`, and #1028 records that a further append costs
  ten hand-written stub tables, one of them outside the workspace.
* **Raising the extent cap.** `MAX_OUTPUT_EXTENTS` stays an alias of
  `MAX_CHAIN_EXTENTS`, 64.

## What the survey found

The survey read the tree at `origin/develop` `2709e7e7`, which is the
commit phase 6 landed on. I re-ran a sample of its claims myself, as
the master plan's "cite or measure" rule requires; the five load-
bearing ones are marked **(re-verified)** below. Three findings
changed this plan's shape and two facts were wrong in the master plan
and are corrected at their source as part of the planning commit --
noted here so a later step does not redo them.

### The phase is named after the wrong component (re-verified)

The master plan calls this phase "Core", in the Execution table ("7.
Core: rotation in the guest") and in the intent ("7. Core: the guest
side of a multi-extent output"). Core is not where any of this goes.

On the input side, `src/core/` holds only a pointer thunk --
`ct_get_chain_config` at `src/core/src/main.rs:470-485`, and phase 6's
`ct_get_output_config` at `:496-510` -- and the actual extent walker
lives in the qcow2 crate, `vmdk_extent_at` at
`src/crates/qcow2/src/lib.rs:18461`. Nothing in `src/core/` walks an
extent table; `grep extent src/core/src/main.rs` finds the thunks and
the `map` sender and nothing else.

The table row also still says "rotation", which open question 1's
second amendment abandoned on 2026-12-02 in favour of host-side
routing. Both are corrected at source in the planning commit: the row
becomes "7. Guest-side output extent resolution" and the intent drops
"Core:". The plan *file* keeps its `-phase-07-core` name, and the
branch keeps `multi-extent-vmdk-phase-07-core`, because the table's
placeholder and the branch were both created under the old name and
renaming them buys nothing.

### Half of what the intent asks for already shipped (re-verified)

The intent lists "resolving a virtual offset to the extent that owns
it and to that extent's base in the device's address space". The
second half is a field read -- `OutputExtent::device_offset`,
`src/shared/src/lib.rs:6115` -- and a resolver already exists, but for
the *other* key: `OutputConfig::extent_of(device_offset)` at `:6356`
returns `Option<(usize, &OutputExtent)>` by walking reserved runs,
`[device_offset, device_offset + reserved_length)`.

Nothing resolves by virtual offset. Every `virtual_span` reader in the
tree is on the input side: `src/vmm/src/main.rs:5149-6566` writing the
chain table, and `src/crates/qcow2/src/lib.rs:18464-18558` reading it.
So phase 7's resolver is a sibling of `extent_of`, not a replacement,
and the two keyed-differently resolvers must agree. Decision 2 makes
that agreement a test rather than a hope.

### The master plan contradicts itself about core's `.bss` (re-verified)

`PLAN-multi-extent-vmdk.md:958` says "Phases 6 and 7 change core's
`.bss`." The phase 6 intent at `:820-823` says the opposite -- "expect
it *unchanged*: the page is read in place through a returned pointer
and core gains no static" -- and phase 6 measured it unchanged: RW
program header `FileSiz 0xa0`, `MemSiz 0x6f0` on both develop
`5e085a1c` and its branch, with only 64 bytes of `.text` growth for
the thunk.

Line 958 is the stale one and is corrected in the planning commit.
This matters beyond tidiness: it is the sentence that would tell a
later reader that a `.bss` change is expected here, which is exactly
the wrong expectation for the phase whose definition of done asserts
the figure does not move. Note the real hazard is undisturbed --
`scripts/check-binary-sizes.sh` is `.bss`-inclusive (highest LOAD
`VirtAddr + MemSiz`, `:47-59`), and this repository has twice had core
`.bss` growth corrupt a loaded operation.

### There is no mechanism that makes an unsound table "an error code"

The intent's last sentence -- "an unsound table is an error code,
never a fault" -- describes an intention, not a facility. What exists:

| Thing | Where |
|---|---|
| `#![no_std]` | `src/core/src/main.rs:11`, `src/shared/src/lib.rs:6` |
| `panic = "abort"` for core, possibly inert under the workspace | `src/core/Cargo.toml:14`, and #969 |
| `unwrap_used = "warn"`, CI `-D warnings` | `src/Cargo.toml:6-8`, `AGENTS.md:99-104` |
| Core's panic handler: error `0xDEAD` and halt | `src/core/src/main.rs:896-900` |
| The gate pattern: `debug_print` then `return false` | `init_chain_states`, `src/crates/qcow2/src/lib.rs:21008-21014` |
| Typed error mapped to a per-result `u32` | `CreateError` → `map_create_error`, `src/operations/create/src/main.rs:108-139` |
| Slice accessors that return `&[]` rather than panicking | `device_extents` `:5927`, `extents()` `:6336` |

There is **no** lint against indexing, arithmetic or `panic!`, and no
CI panic-free check: the property is held by review and checked
arithmetic. A guest panic is a halt, not an error code, so "never a
fault" is a thing this phase must achieve by construction. Decision 5
settles which of the two conventions the gate uses, and why the typed
per-operation error code is deferred.

### The soundness predicate has ten rules, not seven, and two gaps (re-verified)

`extents_are_sound` at `src/shared/src/lib.rs:6423` enforces ten
rules; the master plan's phase 3 prose calls the input-side
counterpart "the seven-rule predicate" and phase 6's departure 11
added rules 8 to 10 after review. The two gaps that bear on phase 7:

1. **No rule relates `virtual_span` to `reserved_length`.** A FLAT
   extent with `reserved_length` smaller than its `virtual_span`
   passes. Decision 3 explains why that is correct rather than a
   defect, and what the resolver must therefore do.
2. **Nothing ties the table to the device.** `span_total` is
   accumulated purely to overflow-check it and then discarded -- I
   read the function to confirm there is no comparison after the loop
   -- and nothing compares the reserved total with
   `get_output_capacity` (`src/shared/src/lib.rs:1124`). The predicate
   is a pure function on the struct and structurally cannot do this.
   Decision 4 makes it the gate's job.

### Everything else the intent claims is true

The three-state "absent" the intent implies is real and deliberate:
the thunk returns `{null, 0}` when the magic does not match and
`{OUTPUT_CONFIG_ADDR, OUTPUT_CONFIG_MAX_SIZE}` when it does, so a
version skew or a zero count arrives as a readable page that
`is_valid` (`:6326`) then refuses, and `:6317-6325` says in terms that
this is not collapsed into the null case. `len` is the whole 4096-byte
page rather than `size_of::<OutputConfig>()`, and `:6230-6236` warns
that a reader must use `extent_count`. Nothing in `src/core/`,
`src/operations/`, `src/vmm/` or `src/crates/` reads `OutputConfig`
today beyond the thunk, the table entry and layout asserts, so phase
6's claim to have touched no operation holds and phase 7 starts from
nothing. `write_concatenated` does not exist; `src/vmm/src/backing.rs`
refuses a non-read-only concatenated open at `:139-145` and refuses
`write_at` at `:360-367`.

One qualification I could not close: the survey assumed guest memory
is zero-filled, which is what makes the absent case reach the thumb as
a magic mismatch rather than as garbage. `GuestMemoryMmap` over an
anonymous mapping gives that, but nothing asserts it, and the gate is
written so that garbage lands in the refusal path regardless.

## Decisions

1. **The resolver lives in `src/shared/`, beside `extent_of`, not in
   core and not in the qcow2 crate.** The input side splits accessor
   from walker -- `ChainConfig::device_extents` in shared,
   `vmdk_extent_at` in qcow2 -- but phase 6 already put a walker
   (`extent_of`) in shared, and the two output resolvers have to agree
   about one table's rules. Splitting siblings across crates is how
   they drift. qcow2 is also the wrong home on the merits: it holds
   the *input* VMDK reader, while the output writers phases 9 to 11
   build live in the `create` crate and in convert, and shared is the
   only crate all of them already link.

2. **The resolver returns a struct, not a tuple, and that struct is
   the phase's ABI.** `vmdk_extent_at` returns
   `Option<(&ChainExtent, u64)>` and leaves the caller to add the base
   itself. Every caller then repeats the one piece of arithmetic that
   is worth getting wrong. Phase 7 returns instead:

   ```rust
   pub struct OutputLocation<'a> {
       pub extent_index: usize,
       pub extent: &'a OutputExtent,
       pub within: u64,            // offset into this extent's virtual span
       pub device_offset: u64,     // where that byte lives on the output device
       pub remaining_in_span: u64, // bytes left in this extent's span
   }
   ```

   `device_offset` is computed once, with checked arithmetic, by the
   code that owns the table's rules. `remaining_in_span` exists so a
   caller that writes a run has a straddle bound it did not compute
   itself: the defect this phase is really guarding against is a grain
   written across an extent boundary, landing half in one file and
   half in the next, and reported as success. A caller that must clamp
   and cannot see the bound will eventually forget to.

   This field list is what phases 9, 10 and 11 compile against, so it
   is the back brief's gate.

3. **No new predicate rule relating `virtual_span` to
   `reserved_length`.** It is tempting, and it is wrong. For a SPARSE
   extent the file holds metadata plus only the grains that were
   allocated, so a reserved run legitimately smaller than the virtual
   span is the normal case for a sparse image, and a run legitimately
   larger is the normal case once metadata is counted. The honest
   relationship is kind-dependent and depends on geometry, which is
   phase 9's. A blanket rule added now would be a guess that phase 9
   then has to loosen -- which is precisely the failure phase 6's own
   risk register named for `extents_are_sound`'s exact-tiling rule.

   What the resolver does instead: it answers in *span* terms and says
   so in its name and its doc, and it refuses to hand back a
   `device_offset` whose byte falls outside the extent's reserved run,
   because that is instar disagreeing with itself. The gap is recorded
   in Future work rather than closed.

   This is the decision a reviewer is most likely to argue with, so
   the argument is stated in full in the risks table.

4. **The gate checks the table against the device; the predicate
   cannot.** A fifth refusal joins the three the page already implies:
   the sum of the extents' reserved lengths must not exceed the
   device's size. **This decision was wrong as first written and is
   corrected here:** it said "must not exceed `get_output_capacity()`",
   but that call returns a *sector count* (`src/shared/src/lib.rs:1124`,
   "Get output device capacity in sectors"), so holding a byte total
   against it directly would accept a table whose runs overrun the
   device by a factor of the sector size. The comparison is made in
   bytes, against `get_output_capacity()` multiplied by
   `get_output_sector_size()`. Step 7b found this. `extents_are_sound` is a pure function on
   a struct and has no way to ask, which is why nothing checks it
   today; a gate that holds the call table does. The precedent is
   `verify_sector_sizes` (`src/shared/src/lib.rs:6512`), which is
   already an `unsafe fn` in shared taking `&CallTable`, and the
   `capacity_sectors` check at `src/crates/qcow2/src/lib.rs:18558`,
   which does the same comparison on the input side.

   So the gate's order is: pointer null → version/magic/count
   (`is_valid`) → `extents_are_sound` → capacity. Each refusal gets
   its own `debug_print` string, because a single message for five
   causes is a debugging session.

5. **The gate signals with `bool` plus `debug_print`, and the typed
   per-operation error code is deferred.** The two conventions in the
   tree are the `init_chain_states` pattern and the
   `CreateError`/`map_create_error` pattern. The second requires a new
   `ERROR_*` constant on a per-result struct and host-side rendering
   of it -- host work, in a phase whose scope is guest code, for a
   code no operation can yet return because no operation consumes the
   table. Phase 7 therefore mirrors `init_chain_states`: refuse, name
   the reason through `debug_print`, return false. The operation that
   first consumes this -- phase 10's sparse create -- adds the
   `ERROR_*` code and its host rendering, and Future work records it
   so the deferral does not evaporate.

6. **The phase ships with tests as its only consumer, and says so.**
   Phase 6 carried the same risk and the same mitigation; there is
   genuinely nothing to wire into, because no host writes the page and
   a multi-extent write is still refused at
   `src/vmm/src/backing.rs:360-367`. The mitigation is decision 7
   rather than a token caller: a caller invented now would be phase 9
   or 10's design decided a phase early and without their geometry.

7. **Agreement between the two resolvers is a test, not a comment.**
   For every sound table and every virtual offset in it, resolving
   virtually and then asking `extent_of` for the resulting
   `device_offset` must return the same extent index. That property
   covers both functions at once, and it is the nearest thing to a
   real consumer this phase can have: it is the exact invariant a
   phase 9 writer will rely on without knowing it does. It is
   exhaustive over boundaries -- first byte, last byte, one past -- for
   a table of three extents of differing kinds and spans, which is
   small enough to enumerate fully.

8. **Core is not edited, and the definition of done asserts the
   binaries did not move.** Phase 7 adds pure functions to shared and
   an `unsafe fn` taking `&CallTable`; it adds no static anywhere.
   Core's `.bin` figure should be byte-identical this time, not merely
   `.bss`-identical as in phase 6, because core gains not even a
   thunk. Operations that link the new shared code grow only in
   `.text`, and none links it yet.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 7a | high | opus | none | **The virtual-offset resolver and its location struct.** In `src/shared/src/lib.rs`, add `OutputLocation<'a>` with exactly the five fields in decision 2, and `OutputConfig::locate_virtual(&self, virtual_offset: u64) -> Option<OutputLocation<'_>>`, immediately after `extent_of` (`:6356`) so the two resolvers read as the pair they are. Mirror `vmdk_extent_at` (`src/crates/qcow2/src/lib.rs:18461`) for the walk -- subtract each `virtual_span` until the offset falls inside one -- but return the struct rather than a tuple, and compute `device_offset` as `extent.device_offset.checked_add(within)`, returning `None` on overflow rather than wrapping. `remaining_in_span` is `virtual_span - within`, which cannot underflow given the walk's own condition; say so in a comment rather than using `saturating_sub`, because a `saturating_sub` here would hide a broken walk. Refuse (`None`) when the resolved `device_offset` falls outside the extent's reserved run `[device_offset, +reserved_length)` -- decision 3 -- and give that refusal its own doc paragraph explaining it is instar disagreeing with itself, not bad user input. No panics, no indexing: iterate `self.extents()`, which is already clamped. `no_std`, no allocation, no new static. Doc every field with what it is *not*: `within` is in span terms, and `reserved_length` is a budget for a file that does not exist, never a measurement -- `OutputExtent::reserved_length`'s own doc at `:6117-6144` has the wording to stay consistent with. Then write the tests of decision 7: a three-extent fixture of differing kinds and spans (mirror the `output_config`/`mixed_output_config` helpers at `:9207` and `:9224`), exhaustive over first byte, last byte and one-past for each extent, plus the agreement property against `extent_of`, plus the overflow and outside-the-reserved-run refusals. Name tests in the established sentence style (`output_location_*`, `locate_virtual_refuses_*`). |
| 7b | high | opus | none | **The gate, including the one check the predicate cannot do.** In `src/shared/src/lib.rs`, add `pub unsafe fn verify_output_config(call_table: &CallTable) -> Option<&'static OutputConfig>`, modelled on `verify_sector_sizes` (`:6512`), which is the existing precedent for an `unsafe fn` in shared that takes `&CallTable`. It calls `(call_table.get_output_config)()`, and refuses, in this order, with a distinct `debug_print` message each: a null pointer or zero `len`; a `len` smaller than `size_of::<OutputConfig>()`; `!is_valid()` (magic, version, non-zero count); `!extents_are_sound()`; and finally the capacity check of decision 4 -- the sum of `reserved_length` over `extents()`, computed with `checked_add`, must not exceed `(call_table.get_output_capacity)()`. Follow `init_chain_states` (`src/crates/qcow2/src/lib.rs:21008-21014`) for the message style: name the component and what rule broke, ending `\n\0`, and say in a comment that these are instar disagreeing with itself rather than anything about the user's image. Do not collapse the null case into the invalid case -- `:6317-6325` is explicit that the thunk keeps them distinct and the gate must preserve that, because they mean different things to whoever is debugging. Use `extent_count` rather than `len` to bound the table (`:6230-6236`). Return `None` on every refusal; the caller returns its own error. Tests: one per refusal path, each asserting `None`, driven through a mock call table -- there are nine hand-written stub tables in the tree (#1028) and the test ones to copy are in the shared crate's own test module; find the `get_output_config` stub phase 6 added and build the fixtures from it. Add a test that a sound table whose reserved total is exactly the capacity is accepted and one byte over is refused. |
| 7c | medium | sonnet | none | **Prove the new refusals bite, and prove the binaries did not move.** First, mutation-check 7a's and 7b's guards: extend `tools/mutate-differencing.sh` with one case per new refusal, following the `output-extent-*` cases phase 6 added at `:3146-3191` exactly -- same helper functions, same naming, placed after them. The cases are: the overflow check in `locate_virtual`, its outside-the-reserved-run refusal, the `remaining_in_span` arithmetic, and each of 7b's five refusals. Any mutant that survives is either a missing test (add it) or a documented survivor -- and a survivor must be registered the way phase 6's `output-extent-count-non-zero` is, which means `rust_survivor_case` in the script *and* a matching bump to the survivor count in `docs/testing.md:3442-3449`, because the script's own consistency check at `:668-689` compares the two and will fail the build if they disagree. Do not quietly convert a surviving mutant into a survivor case to make the run green: say which it is and why. Second, re-measure the guest binaries: run `make instar` **before** any `make test-rust`, since they share one target directory with different container images and a cold build in the wrong order dies as `GLIBC_2.34' not found`. Then `./scripts/check-binary-sizes.sh` and record core's figure and the largest operation's. Note the script SKIPs and returns 0 when the ELF is missing, so a figure from an unbuilt tree is vacuous -- record the `.bin=` byte count, not just the percentage, and compare it with phase 6's `70728B`. Decision 8 expects it byte-identical; if it moved, stop and say so rather than adjusting the expectation. Do **not** run `make test-ci` or `make test-integration`: they take this host down. |
| 7d | medium | sonnet | none | **Document the guest side and close the phase.** `ARCHITECTURE.md:94-103` already describes the `OutputConfig` page and says plainly that nothing writes it yet and that a multi-extent write is refused; both remain true, so change only what phase 7 changes -- that the guest can now resolve a position in that table and what it refuses -- and keep the "nothing writes it yet" sentence, which is still the single most useful line on the page. Add the guest-side resolution rules to `docs/vmdk/vmdk-format.md` beside the extent material, including the span-versus-reserved distinction of decision 3 stated once, in one place, so it is not available to be stated two ways. Do not touch `docs/create.md`, `docs/convert.md` or the CHANGELOG: phase 17 owns the user-facing documentation and nothing user-visible changed, since no operation reaches this code. Do not touch `AGENTS.md` -- no convention changed. Then file the two Future work items this phase defers (decision 5's per-operation error code, decision 3's span/reserved relationship) as GitHub issues against `shakenfist/instar`, and add them to the master plan's `### Future work` with their numbers. **The master plan's phase title, its stale `.bss` line at `:958` and the `index.md` row were already corrected in this phase's planning commit -- do not redo them.** |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| **The decision most likely to be argued with:** decision 3 leaves the predicate unable to refuse a FLAT extent whose reserved run is shorter than its virtual span, so a table that is "sound" can still describe an extent that cannot hold its own data. The counter-argument is that this is exactly the check a reader expects a soundness predicate to make, and that deferring it to phase 9 leaves a window in which a wrong host layout is accepted. | The window is closed from the other end rather than left open: `locate_virtual` refuses any offset whose resolved `device_offset` leaves the reserved run (7a), so a short FLAT extent fails at the first byte past its run instead of silently resolving. That is a refusal at the point of use, which is where the kind and the geometry are actually known. Adding the blanket rule instead would be a guess at phase 9's geometry, and the exact-tiling rule phase 6 shipped is already the cautionary example of a rule written one phase too early. The gap is in Future work with an issue number, so the next reader meets it as a known open edge, not as an oversight. |
| An ABI with no consumer is wrong in a way no test catches, and phases 9, 10 and 11 all compile against `OutputLocation`. | Decision 7's agreement property is the substitute consumer: it exercises both resolvers against each other exhaustively over every boundary of a three-extent table, which is the invariant a phase 9 writer will lean on. Plus the back brief gates on the field list before 7a is written, so the shape is agreed while it is still cheap. |
| `reserved_length` is read as a measurement by this phase or by a later one -- the precise failure phase 6 built the field's name and doc to prevent, and for which no mechanical guard exists (both quantities are bare `u64`; a newtype was not added). | 7a's brief makes the doc wording a deliverable and keeps it consistent with `:6117-6144`, and `locate_virtual` answers in span terms by name. The residual risk is real and unmitigated by anything mechanical: recorded in Future work, with the newtype named as the only thing that would actually catch it. |
| A guest panic is a halt (`0xDEAD`), not an error code, and nothing lints against indexing or arithmetic -- so "never a fault" is held by review alone. | 7a and 7b are briefed to iterate clamped slices and use `checked_add` throughout, and 7c mutation-checks the arithmetic guards specifically, so a mutant that removes an overflow check has to fail a test. |
| Core's `.bss` grows and corrupts a loaded operation -- the defect class that twice moved `OPERATION_LOAD_ADDR`. | Decision 8 forbids editing core at all, and 7c records the `.bin=` byte count rather than the percentage, comparing against phase 6's `70728B`. A moved figure stops the step. |
| 7c's mutation run turns a surviving mutant into a "documented survivor" to get a green run, hiding a missing test. | The brief forbids it explicitly and names the two-place registration (`rust_survivor_case` plus `docs/testing.md`) that the script's own consistency check at `:668-689` enforces, so a silent addition fails the build rather than passing quietly. |
| `make instar` on a cold `src/target` dies as `GLIBC_2.34' not found`. | Build order is in 7c's brief: `make instar` before `make test-rust`. Only `clean-instar` clears the poisoned state. |
| Phase 7 drifts into phase 8 by "just adding" the write-bound enforcement its intent's "bounds" clause hints at. | Scope names it as out, decision 3 draws the line at computing versus enforcing, and 7a's brief has the resolver return a bound rather than check a write. |

## Definition of done

Each item is falsifiable, and the command that falsifies it is given
where there is one.

1. `OutputLocation` exists with exactly the five fields of decision 2,
   each with a doc comment, and `grep -c 'pub struct OutputLocation'
   src/shared/src/lib.rs` is 1.
2. `OutputConfig::locate_virtual` exists immediately after
   `extent_of`, returns `Option<OutputLocation<'_>>`, and contains no
   indexing operator and no unchecked addition: `grep -n
   'checked_add' ` finds the base computation, and a reviewer reading
   the function finds no `[` subscript.
3. The agreement property of decision 7 is a named test that walks
   first byte, last byte and one-past for every extent of a
   three-extent mixed-kind table, and asserts the same extent index
   from both resolvers.
4. `locate_virtual` returns `None` for an offset past the last span,
   for a base-plus-within overflow, and for a byte outside the
   extent's reserved run, each proved by its own named test.
5. `verify_output_config` refuses all five of decision 4's cases, in
   that order, each with its own distinct `debug_print` string, each
   proved by its own named test, and the null and invalid cases are
   not collapsed.
6. A table whose reserved total exactly equals the device's size in
   bytes is accepted, and the smallest expressible excess is refused,
   by test. That excess is one *sector*, not one byte: the device's
   size is a sector count and rule 8 of `extents_are_sound` forces
   whole-sector reserved lengths, so a one-byte overrun cannot be
   represented. Amended when step 7b proved the one-byte form
   unsatisfiable.
7. One mutation case per new refusal exists in
   `tools/mutate-differencing.sh`, every mutant is killed, or each
   survivor is registered both as a `rust_survivor_case` and in
   `docs/testing.md`'s count -- and the script's consistency check
   passes, which proves the two agree.
8. `CallTable::VERSION` is still 21 and no file under `src/operations/`
   or `src/core/` was modified: `git diff --name-only develop...HEAD |
   grep -E '^src/(operations|core)/'` is empty.
9. Core's `.bin` figure is byte-identical to phase 6's `70728B`, from
   `./scripts/check-binary-sizes.sh` on a tree built by `make instar`,
   and the figure is recorded in the execution notes rather than
   described as unchanged.
10. `make test-rust` is zero-fail, with the suite count recorded, and
    `pre-commit run --all-files` passes with new files `git add`ed
    first -- it is blind to untracked files and will otherwise report
    all-Passed.
11. `ARCHITECTURE.md` still says nothing writes the page and a
    multi-extent write is refused, and additionally says the guest can
    resolve the table. No fact about the span-versus-reserved
    distinction is stated differently in `ARCHITECTURE.md`,
    `docs/vmdk/vmdk-format.md` and `src/shared/src/lib.rs`: the
    distinction is stated in exactly one documentation place and
    referenced from the other.
12. Both deferred items of decision 5 and decision 3 are filed as
    issues and recorded in the master plan's Future work with their
    numbers.
13. `docs/create.md`, `docs/convert.md`, the CHANGELOG and `AGENTS.md`
    are untouched: `git diff --name-only develop...HEAD` lists none of
    them.

## Back brief

Before 7a is written, the implementing session restates this phase's
scope, the host/guest line decision 3 and the scope section draw, and
its understanding of what `reserved_length` means, in its own words.

**The gate is the `OutputLocation` field list.** Phases 9, 10 and 11
compile against it, so the operator confirms the five fields and their
meanings -- in particular that `within` and `remaining_in_span` are in
span terms while `device_offset` is a device address -- before any code
is written. This mirrors phase 6's back brief, which gated on the
`OutputExtent`/`OutputConfig` field list for the same reason, and it is
the one thing in this phase that is cheap to agree now and expensive
to change after three phases have been written against it.

The operator also confirms decision 3, since it is the one a reviewer
is most likely to want changed.

## Execution notes

Implementation began 2026-12-06 (AEDT).

### Back brief

Both gates were put to the operator before any code was written, and
both were confirmed as the plan proposes:

* **The `OutputLocation` field list** is the five fields of decision 2
  and no more. A sixth field carrying the bytes left in the *reserved
  run*, so a writer could clamp to `min(span, reserved)` rather than
  meeting the run as a refusal, was offered and declined.
* **Decision 3 stands.** `extents_are_sound` gains no rule relating
  `virtual_span` to `reserved_length`; `locate_virtual` refuses at the
  point of use. Adding the rule for `KIND_FLAT` alone, and adding it
  for both kinds, were both offered and declined.

### Departures from the plan, and facts corrected at their source

1. **The reserved-run refusal is written in span terms.** Step 7a's
   brief described holding the resolved device address to
   `[device_offset, device_offset + reserved_length)`. The implemented
   test is `within >= extent.reserved_length`, which is the same
   predicate -- the run and the span share the extent's base -- and
   needs no second addition that could overflow. It also matters for
   the mutation step: with the run-end form, the `checked_add` guard
   is subsumed by the run-end overflow check and a mutant weakening it
   survives. The form used leaves the overflow guard independently
   killable, and
   `locate_virtual_refuses_a_device_offset_that_overflows` is the test
   that kills it, with `within` (512) well inside `reserved_length`
   (`u64::MAX`) so that only the addition can refuse it.
2. **`tools/source-size-baseline` is bumped** for
   `src/shared/src/lib.rs`, 9746 to 10169 in this step, and again in
   the steps after it. The `source-size-ratchet` pre-commit hook
   requires it and the plan did not mention it; phase 6 did the same.
   (The figures first recorded here, 9745 to 10163, were neither the
   branch's own: 9745 is what `develop` holds today, after the branch
   was cut.)
3. **A doc claim was corrected in review.** `locate_virtual`'s doc
   said a device-address overflow is something "only a table
   `extents_are_sound` refuses can bring about". That is false as
   stated: a table satisfying all ten rules may declare a span
   reaching past its own reserved run, and a byte in that part of the
   span can overflow the addition. The claim is true only of a byte
   *inside* the reserved run, which is how the test's own comment
   already put it, and the doc now says that and gives both reasons
   the guard is checked rather than assumed. Left as it was, it is the
   kind of claim a later reader uses to justify deleting the
   `checked_add`.

4. **`get_output_capacity` is a sector count, and decision 4 said
   bytes.** Corrected at its source above, together with definition of
   done item 6, which asked for a one-byte overrun that cannot be
   represented. The gate multiplies by `get_output_sector_size()`,
   saturating, so a device whose byte count does not fit a `u64` reads
   as larger than any total that does rather than as a refusal, and
   `verify_output_config_measures_the_device_in_bytes_not_sectors`
   pins it. Had this gone in as written, the gate would have accepted
   a table overrunning the device by a factor of the sector size --
   the one thing it exists to catch.
5. **The shared crate had no stub call table**, contrary to step 7b's
   brief, which asserted one was there to copy. The brief was wrong:
   the stubs live in the operations and in other crates' test modules.
   One is adapted from `src/crates/vdi/src/lib.rs:699`, which makes
   the tree's hand-written stub count worse by one and so makes
   [#1028](https://github.com/shakenfist/instar/issues/1028) slightly
   worse. Accepted rather than fixed: a function taking `&CallTable`
   cannot be tested without one, and factoring the stubs together
   touches every crate that has one, which is #1028's own job.
6. **One `checked_add` arm is unreachable and shares its message.**
   The reserved-total sum in the gate is computed with `checked_add`,
   but by the time it runs `extents_are_sound` has already proved the
   runs tile exactly from zero with no run end overflowing, so the
   total is the last run's end and cannot wrap. The arm is kept --
   a wrapped total compares small, and would let through the one table
   nothing before it refuses -- but it reuses the capacity message
   rather than inventing a sixth that no test could reach. **Step 7c
   should expect a mutant weakening that `checked_add` to survive, and
   register it as a documented survivor rather than contriving a test
   for it.**

7. **Two named tests in steps 7a and 7b did not kill what they
   looked like they killed.** Step 7c's first mutation run found that
   `locate_virtual_refuses_an_offset_past_the_last_span` does not
   catch the span walk's `>=` weakened to `>`, and that
   `locate_virtual_never_leaves_the_table` does not examine
   `remaining_in_span` at all. Both mutants are killed by
   `output_location_resolves_every_boundary_of_every_extent`, and the
   cases now name that test. This is worth recording as a result in
   its own right: it is a weakness in the tests' reach, found only
   because the mutants were run, and it is the reason the step exists.
8. **Dropping the null half of the absent-page check was a surviving
   mutant until a test was added.** The existing refusal test used a
   null pointer with length zero, so the length half alone still
   refused it.
   `verify_output_config_refuses_a_null_page_of_any_length` closes it,
   deliberately with a length of 1 rather than a realistic page
   length: with a full length the mutant dereferences null, which in a
   guest is a halt and which a mutation harness scores as broken
   rather than killed, so the mutant is told apart by *which message*
   the gate printed. That is what makes asserting the message, rather
   than only the `None`, load-bearing here -- a later simplification
   of that test to check only the refusal would silently stop killing
   this mutant.
9. **One documented survivor, as predicted.**
   `output-verify-reserved-total-overflow` survives and is registered
   in both places, taking the tree from 2 survivor cases to 3 and from
   195 cases to 208. The `checked_add` in `locate_virtual` died, as
   departure 1 said it should. An equivalent `saturating_sub` mutant on
   `remaining_in_span` would survive by construction and was
   deliberately not added: a case that cannot be killed teaches
   nothing and would need registering as a second survivor.
10. **Only the thirteen new cases were run, not the full 208.** The
    suite's full run is long and nothing in this phase touches the
    other cases; `--check-patterns` confirms all 208 patterns still
    land with none drifted, which is what detects a case whose search
    text has gone stale.

11. **The span-versus-run explanation now lives in one place**, the
    new "Multi-extent output: resolving a position in the guest"
    section of `docs/vmdk/vmdk-format.md`. `ARCHITECTURE.md` and the
    doc comments on `OutputLocation::within` and `locate_virtual` were
    trimmed to point at it rather than restate it, which is what
    definition of done item 11 asks for and which cost two paragraphs
    step 7a had written. `OutputExtent::reserved_length`'s own doc was
    left alone deliberately: it contrasts a reserved budget with the
    read side's *measured* `file_length`, which is a different fact and
    agrees with the new section.
12. **A claim was tightened in review.** The new section said the
    table's rules make the spans tile the virtual disk. They do not,
    and nothing checks it: an entry states no virtual offset, so the
    spans lie end to end by construction rather than by a rule, and
    there is nothing they could disagree with. Left as written it
    invites a reader to look for a check that is not there, or to add
    one.
13. **Deferred work filed**:
    [#1035](https://github.com/shakenfist/instar/issues/1035) for the
    missing per-operation error code and host rendering, and
    [#1036](https://github.com/shakenfist/instar/issues/1036) for the
    unrelated `virtual_span` and `reserved_length`. Both are recorded
    in the master plan's Future work.
14. **The kind-dependence of a resolved address was made explicit in
    the review round.** `OutputLocation::device_offset` was documented
    as "what a write to the output device is issued at", with the
    sparse qualification at the end of the same paragraph; and the
    comment on the reserved-run refusal said `within` was an offset
    into the run as well as into the span. Both read as licence to
    treat `base + within` as a sparse extent's write address, which it
    is not: only a `KIND_FLAT` file is its sectors byte for byte. The
    device-address invariant the refusal protects holds for both
    kinds; what does not is the claim about the byte's position in the
    file. So the field doc, the refusal's comment and the format doc
    now lead with the kind, and say that `locate_virtual` resolves a
    flat output as it stands and for a sparse one names only the
    extent, pointing at #1036. The same round corrected the format
    doc's claim that `remaining_in_span` is *the* bound a write clamps
    to -- the field's own doc already said it is not how much of the
    run is left -- and the group count in `docs/testing.md`, which
    still said nineteen after this phase added a twentieth.

### Measurements

| Figure | Value |
|---|---|
| `make test-rust`, develop `2709e7e7` | 3291 passed, 0 failed, 3 ignored, 83 suites |
| `make test-rust`, after step 7a | 3297 passed, 0 failed, 3 ignored, 83 suites |
| `make test-rust`, after step 7b | 3306 passed, 0 failed, 3 ignored, 83 suites |
| New `#[test]` functions in 7a | 6 |
| New `#[test]` functions in 7b | 9 |
| `make test-rust`, after step 7c | 3307 passed, 0 failed, 3 ignored, 83 suites |
| New `#[test]` functions in 7c | 1 |
| `make test-rust`, branch head, re-measured in the review round | 3318 passed, 0 failed, 3 ignored, 83 suites |
| Mutation cases in the repository | 208, of which 13 are this phase's |
| Documented survivors | 3, of which 1 is this phase's |
| core, phase 6 and this branch | `70KB / 128KB (55%, .bin=70728B)`, identical |
| Largest operation, `convert` | `373KB / 768KB (48%, .bin=382272B)` |
| `src/shared/src/lib.rs` | 11,016 lines (baseline raised from 9,746; 10,965 before the review round's doc corrections) |
| `tools/mutate-differencing.sh` | 3,311 lines (baseline raised) |

The develop baseline is **3291**, not the 3276 phase 6's execution
notes record. Phase 6 measured its figure before its final rebase onto
`9fb87e8e`, which brought fifteen tests with it, so the two numbers are
both right about different trees. Phase 8 should compare against the
figure for the commit it branches from rather than against either of
these. Step 7a's own contribution is the arithmetic difference, six
tests, and the branch changes no other test file --
`git diff --stat develop...HEAD` lists only plan documents besides
`src/shared/src/lib.rs` and `tools/source-size-baseline`.

The same trap caught this phase, which is why the measured head figure
is recorded above as well. The branch's merge base is `717edf9e`, which
is eleven tests *ahead* of the `2709e7e7` the baseline row names:
`717edf9e` is #1031, which brought eleven of its own. So the branch's
own tree runs 3318, not the 3307 the step rows add up to, and both
figures are right about different trees in exactly the way phase 6's
were. **Take the figure for `git merge-base HEAD origin/develop`, not
for whatever a local `develop` points at while the measurement is being
made** -- a local `develop` that has not been fetched is behind the
branch's own base, which is how an arithmetic total came to disagree
with a measurement of the same tree.

### Definition of done

| # | Item | Result |
|---|---|---|
| 1 | `OutputLocation`, five documented fields | Pass; one struct, five `pub` fields |
| 2 | `locate_virtual` after `extent_of`, no indexing, checked base | Pass; `:6475` after `:6423`, zero `extents[` subscripts, one `checked_add` |
| 3 | Agreement property over every boundary | Pass; `output_location_agrees_with_extent_of` walks all 14,336 bytes |
| 4 | Three refusals, each its own test | Pass; past-last-span, overflow, outside-reserved-run |
| 5 | Five gate refusals, distinct messages, null not collapsed | Pass; five unique message strings, each asserted by its test |
| 6 | Exact fit accepted, smallest excess refused | Pass; one sector, not one byte -- see the amendment above |
| 7 | One mutation case per refusal, all killed or registered | Pass; 13 cases, 12 killed, 1 survivor registered in both places |
| 8 | `CallTable::VERSION` 21, no core or operation file touched | Pass; `grep -cE '^src/(operations\|core)/'` over the branch diff is 0 |
| 9 | Core `.bin` byte-identical to phase 6's `70728B` | Pass; `70KB / 128KB (55%, .bin=70728B)` from real output |
| 10 | `make test-rust` zero-fail, `pre-commit` passes | Pass; 3307 passed, 0 failed, 3 ignored, 83 suites; 18 hooks |
| 11 | Span-versus-run stated once; ARCHITECTURE.md keeps its caveat | Pass; stated in `docs/vmdk/vmdk-format.md` only, other two point at it |
| 12 | Both deferrals filed and recorded | Pass; #1035 and #1036, in the master plan's Future work |
| 13 | User-facing docs, `AGENTS.md`, CHANGELOG untouched | Pass; branch diff matches none of them |

Every item was re-checked in the management session rather than taken
from a step's report. Two of the step reports' own claims did not
survive that: see departures 4 and 12.
