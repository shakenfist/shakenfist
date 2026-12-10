# Multi-extent VMDK phase 8: the host side of a multi-extent output

## Status: In progress

## Planning effort

High, as the master plan asks for phases 3, 6, 7 and 8. The code is
not large -- a constructor, a write arm, a layout function and a page
writer -- but every signature in it is one that phases 10 and 11
compile against, and phase 8 lands with no caller of its own, so a
wrong shape is not discovered by this phase's own tests. Choosing the
shape is the work; writing it is not.

Review effort: the master plan sets none for this phase beyond the
standing "verification that is not optional" list, which this plan
carries into its definition of done.

## Scope

**In.** The host-side half of a multi-extent output, as the mirror of
the read side phase 3 shipped:

* a read-write concatenated `BackingStore`, and `write_concatenated`
  as the sibling of `read_concatenated`;
* refusing -- never clamping, never dividing -- a write that would
  leave one extent's reserved run;
* laying out N extents into reserved runs, and writing the
  `OutputConfig` page phase 6 specified and nothing writes yet;
* the derived-extent path rules and the pre-existing-target refusal,
  made reachable from a guest-driven path rather than rewritten;
* the lifecycle: which files a part-way failure removes, and the
  invariant that makes a half-written set harmless;
* host-level tests, mutation cases for the new refusals, and a
  re-measurement of the guest binaries.

**Out.**

* **Any guest code.** Phase 7 shipped `locate_virtual`,
  `OutputLocation` and `verify_output_config`. Nothing under
  `src/shared/`, `src/core/` or `src/operations/` is edited, and
  `CallTable::VERSION` stays 21. Phase 6 already added
  `get_output_config`; #1028 records that a further append costs ten
  hand-written stub tables.
* **Geometry.** Grain directories and grain tables, and anything that
  decides how much metadata a sparse extent needs, are phase 9. This
  phase reserves space; it does not decide how much a sparse extent
  wants.
* **Any operation.** No operation opens a multi-extent output when
  this phase lands. `create` is phase 10 and `convert` is phase 11.
  See decision 6.
* **Changing convert's cleanup policy.** Convert deliberately keeps a
  partially written output. Decision 5 keeps it. Changing it is a
  user-visible parity decision that needs its own measurement, not a
  rider on an enabling phase.
* **The seventeen run loops.** Nothing in this phase rebinds a device
  or touches a per-operation vCPU loop. Host-side routing is what
  bought that, and the 2026-12-02 amendment is where it was decided.
* **Raising the extent cap.** `MAX_OUTPUT_EXTENTS` stays an alias of
  `MAX_CHAIN_EXTENTS`, 64, so a split output tops out at 128 GiB.

## What the survey found

The survey read the tree at `develop` `65e614df`. I re-ran a sample
of its claims myself, as the master plan's "cite or measure" rule
requires; the re-verified ones are marked **(re-verified)**. The
headline is a real result and worth stating plainly: **the phase 8
intent is accurate in substance, and none of its write side is
shipped.** What the survey changed is the plan's shape in four
places, and it found six stale citations in the master plan, all
corrected at their source in this phase's planning commit -- noted
here so a later step does not redo them.

### Flushing every extent is already done (re-verified)

The intent lists "flushing every extent" as work. `BackingStore::sync`
already iterates members and `sync_all`s each one
(`src/vmm/src/backing.rs:454-466`), with a comment saying it "keeps
this honest if a write path is ever added" -- which is this day. A
guest `VIRTIO_BLK_T_FLUSH` reaches it via `backing.sync()`
(`src/vmm/src/virtio/block.rs:500`). So this is a test that the
existing code does the right thing for a writable store, not code to
write.

### The refusal is in three places, not one, and one of them must stay (re-verified)

The intent says `BackingStore` refuses writes "by explicit design
rather than by omission". It does, three times:

* `open_concatenated` refuses `!read_only` outright --
  `backing.rs:183-190`, "a backing store spanning several files cannot
  be opened for writing", with the doc at `:176-181` explaining that a
  write landing in the wrong file is worse than a device that will not
  open;
* `write_at` refuses `Storage::Concatenated` -- `:410-416`, "a backing
  store spanning several files is read-only";
* a unit test asserts the first message (`:915-925`).

This is why decision 1 adds a *separate* read-write constructor rather
than making `open_concatenated`'s `read_only` flag live. The existing
refusal is a documented safety property with a test on its wording;
leaving it untouched means no read-side caller can become writable by
passing a bool through.

### The page has no host writer at all (re-verified)

Phase 6 shipped the ABI: `OUTPUT_CONFIG_ADDR` (`src/shared/src/lib.rs:624`),
`OutputConfig` (`:6258`), `OutputExtent` (`:6130`, 32 bytes). In
`src/vmm/` the only mentions are three layout asserts in
`chain.rs:2797/2975/2976`. Nothing writes magic, version, count or a
single extent. The template to follow is `write_chain_config`
(`main.rs:5990`) and `write_chain_config_header` (`:5875`), which
write `ChainConfig` field by field with `guest_mem.write_obj`.

**The trap worth stating once:** the two page headers order their
fields differently. `OutputConfig` is `magic, version, extent_count,
_pad`; `ChainConfig` is `magic, device_count, version,
segment_count`. Version and count sit at `+4` and `+8` in opposite
orders, so a writer copy-pasted from the chain one is wrong in a way
that still produces a plausible page. `lib.rs:6234-6247` documents the
output layout, and `output_extent_layout_is_what_the_host_writes_by_hand`
(`lib.rs:9637`) exists precisely to pin it.

### The intent's cleanup sentence names a policy convert does not have

This is the finding that changed the plan most. The intent asks for
"cleanup when an operation fails part-way so a failure never leaves a
descriptor pointing at a half-written set". There are two cleanup
mechanisms and they disagree:

* `CreatedOutputCleanup` (`main.rs:17630`), the RAII wrapper over
  `created_files::CreatedOutputFiles`, removes what *this run*
  created and leaves pre-existing files truncated. `create` uses it
  (`:22728`). It already handles N files, and phase 5 already drives
  it over N extents in `write_vmdk_split_flat`
  (`src/vmm/src/vmdk_create.rs:500-537`).
* `EmptyOutputCleanup` (`main.rs:17592`), which `convert` uses
  (`:18202`), removes the output only if it is a regular file of
  length zero. Its doc at `:17519-17527` says a partially written
  output stays **on purpose**, matching qemu-img.

So there is no single policy to implement, and the intent's sentence,
read literally, would quietly reverse a deliberate parity choice in
convert. Decision 5 resolves it without touching either policy.

### The derived-path refusal exists but is out of reach (re-verified)

`vmdk_split_create_plan` (`src/vmm/src/vmdk_create.rs:220-272`)
already refuses `extent_count == 0`, `extent_count > vmdk::MAX_EXTENTS`
and any derived extent that already exists, by
`symlink_metadata(path).is_ok()` so a dangling symlink counts as
present. Its error names the path and says instar derived it rather
than being given it. But it is a private `fn` in a host-only module
and the only caller is the host-only flat writer, which never touches
a `BackingStore`. Phase 8 makes it reachable rather than writing a
second copy. Path derivation is `vmdk_extent_paths` (`:115-170`),
which refuses names that are not UTF-8 or that contain `"`, CR or LF.

### A measured hazard the master plan does not mention

The ABI requires whole-sector extent lengths, and says why:
`extents_are_sound` enforces it "because the guest writes through
virtio in sector units, so a boundary inside a sector leaves a sector
of the device that no write can ever reach"
(`src/shared/src/lib.rs:6105-6110`). But the sector it pins is
`VMDK_SECTOR_SIZE = 512`, and the output *device's* sector size is
not 512. I measured it: `--output-sector-size` defaults to **65536**
(`main.rs:7638-7639`), and for an uncompressed VMDK output the device
is built with exactly that value, `output_sector_size =
exec.sector_size` (`:18486-18491`, `:18496-18502`).

A 2 GiB extent is a whole number of 64 KiB sectors
(`SPLIT_EXTENT_SECTORS = 4_194_304` 512-byte sectors, so 2 GiB =
32768 × 64 KiB), so every full extent is safe by accident. The **last**
extent is the remainder, and a remainder that is 512-aligned but not
64 KiB-aligned puts a boundary inside a device sector. The guest then
has a sector it cannot write, and `extents_are_sound` says yes.
Decision 4 closes it host-side.

### Everything else the intent claims is true

`read_concatenated` is a private associated fn on `BackingStore`
(`backing.rs:364`), dispatched from `read_at` (`:320-322`), over
`Vec<ConcatMember>` (`:28-37`) where the N files and the boundary
table are the same vector. No site anywhere opens more than one
output file through a `BackingStore` -- the survey enumerated the
output opens (create `main.rs:22745` and `:23086`, convert `:18168`
and `:18185`, copy `:15170`, and seven in-place ops via
`open_rw_existing`) and all are single-file. There is no clamp to
convert into a refusal: `write_at`'s single-file path already refuses
past capacity (`backing.rs:431-444`). `run_guest` has 17 call sites,
as the master plan says.

### Facts corrected in the master plan, as part of this planning commit

| Claim | Was | Is |
|---|---|---|
| `open_concatenated` | `backing.rs:138` | `:183` |
| `read_concatenated` | `:319` | `:364` (dispatch `:320`) |
| `write_at`'s refusal | `:363-370` | `:410-416` |
| `sync()` iterating members | `:411-420` | `:454-466` |
| convert reads a failed `Complete` | `main.rs:18313` | `:18611-18616` |
| virtqueue region "exactly full" | `lib.rs:676` | `:699-702` |

`lib.rs:676` asserts `CALL_TABLE_ADDR > OPERATION_LOAD_ADDR`, nothing
about virtqueues; the region assert is `VQ_BASE_START +
MAX_CHAIN_DEVICES * 0x10000 <= DMA_POOL_BASE` at `:699-702`, and the
plan's "exactly full" is right -- it holds with equality
(`0x100000 + 16 × 0x10000 = 0x200000 = DMA_POOL_BASE`). The planning
commit also marks the two rotation-era sentences that assign phase 8 a
mid-operation lifecycle (`:369`, `:379`) as superseded by the
2026-12-02 amendment rather than deleting them, since open question 1
is deliberately a record of what was weighed; and it renames "the ABI
and rotation phases" in the planning-effort section, because rotation
is not built anywhere.

## Decisions

**1. A separate read-write constructor, not a live `read_only` flag.**
`BackingStore::open_concatenated_rw(extents: &[(PathBuf, u64)])` is
added beside `open_concatenated`, and `open_concatenated`'s refusal of
`!read_only` is left exactly as it is, message and test included. The
alternative -- honouring the flag it already takes -- is one line
shorter and strictly worse: the refusal is a documented safety
property, a dozen read-side callers pass that flag, and making it live
means any of them can become writable by passing the wrong bool. Two
constructors means the read path cannot reach the write path at all.

**2. Every extent is pre-extended to its reserved length at open.**
Each member is opened read-write and `set_len` to its reserved length
before the guest runs, so the device's address space is exactly the
concatenation of reserved runs from the first instant. This is the
"host extends at open" pattern `open_fixed_vhdx_output`
(`main.rs:23078-23090`) already uses, including its `EFBIG` →
`remove_created()` handling, which phase 8 needs per member.

The alternative is growing members on demand, and it is worse here for
a specific reason: `ConcatMember.readable_len` is
`metadata.len().min(declared)` and `read_at` zero-fills past it, so a
growing member needs that field maintained on every write, and a
read-back of a just-written byte depends on getting that bookkeeping
right. Pre-extending makes `readable_len == declared_len` for every
member, permanently, and deletes the whole question.

**3. Final extent lengths are phase 10's call, but phase 8 provides
the hook.** Pre-extending means a sparse extent's file is its full
reserved length on disk, which is not necessarily the length qemu-img
leaves. I will not assert what qemu does here -- that is phase 1's
pinned measurement and the master plan forbids asserting an unmeasured
qemu behaviour. So phase 8 adds a per-extent finalise step
(`finish_extents`, see step 8d) that can truncate each member to a
caller-supplied length before the descriptor is written, and does not
itself decide the lengths. Phase 10 decides them against the pins.

**4. Reserved lengths are rounded to the output device's sector size,
not to 512.** The host's layout function rounds every extent's
reserved length up to the sector size the output device is actually
built with, and refuses to write a page whose reserved lengths are not
whole device sectors. This closes the hazard measured above: the ABI's
512-byte rule is necessary but not sufficient, and the last extent is
where it bites. The cost is that the last extent reserves up to one
device sector more than the image needs, which decision 3's finalise
hook trims. Phase 8 does **not** change `extents_are_sound` -- the
guest-side predicate cannot see the device sector size, which is why
the check belongs host-side; tightening the ABI's own rule would be a
phase 6 change and is recorded as future work instead.

**5. Each operation keeps its own cleanup policy; the descriptor-last
invariant is what makes a failure safe.** Phase 8 does not unify
`CreatedOutputCleanup` and `EmptyOutputCleanup`. Instead it establishes
one invariant that holds under both: **the descriptor is written last,
and is not written at all if any extent write failed.** Then convert
still leaves partial extents on the floor, exactly as it does today and
exactly as qemu-img does, but there is no descriptor pointing at them,
so what is left is not a VMDK image -- it is some files. And create
still removes what it created. The intent's requirement, "a failure
never leaves a descriptor pointing at a half-written set", is
satisfied by ordering rather than by deletion.

This is the decision a reviewer is most likely to dispute, and the
argument against it is reasonable: a failed convert leaving N orphaned
2 GiB extents is a worse mess than one orphaned file, and someone will
say phase 8 should clean them up. I am not doing it here for two
reasons. Convert's "keep the partial output" behaviour is deliberate,
documented at `main.rs:17519-17527`, and chosen for qemu-img parity, so
reversing it is a user-visible change that needs its own measurement
against qemu and its own changelog entry -- not a side effect of an
enabling phase whose own tests cannot even reach convert. And the
mess is bounded and inert: `write_vmdk_split_flat` already writes
extents before the descriptor (`vmdk_create.rs:500-537`), so ordering
is the established pattern, not a new rule. Filed as future work so
the question is on the record rather than lost.

**6. Phase 8 lands with no consumer, and that is accepted.** Nothing
calls `write_concatenated` when this phase merges; phases 10 and 11 are
its first callers. The consequence is honest and must be said in the
plan rather than discovered in review: this phase cannot be verified
by the integration suite, because no `instar` invocation reaches the
code. Its verification is therefore host-level and its own -- unit
tests in `backing.rs` against real temporary files, a byte-layout test
for the page, and mutation cases for each refusal. The alternative,
pulling phase 10's `create` wiring forward to give phase 8 a caller,
would merge two phases and put the grain-table question (phase 9) on
the critical path of a lifecycle change. Not worth it.

**7. The write side refuses a spanning write rather than dividing it.**
Already the ABI's rule (`lib.rs:6112-6117`: "a write that would span
two extents' runs is refused rather than divided between their
files"), so this is implementation, not a decision -- recorded here
because it is the one place where the host is deliberately less
capable than it could be, and a future reader will wonder why
`write_concatenated` does not just do two writes. It does not because
the guest is the thing that knows where a grain boundary should fall,
and a host that silently divides writes would let the guest emit a
layout that only works by accident.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 8a | high | opus | none | **The read-write concatenated store and `write_concatenated`.** In `src/vmm/src/backing.rs`, add `pub fn open_concatenated_rw(extents: &[(PathBuf, u64)]) -> io::Result<Self>` beside `open_concatenated` (`:183`). **Do not touch `open_concatenated` or its `!read_only` refusal at `:183-190`, and do not touch the test asserting its message at `:915-925`** -- decision 1 is that the read-only constructor stays exactly as it is. The new constructor opens each extent `.read(true).write(true).create(true)` (mirror the flags `open_concatenated` uses at `:198-203`, keeping `O_NONBLOCK` if it sets it), then `set_len(declared_len)` per member so every member is pre-extended (decision 2), so `readable_len == declared_len` for all of them and `read_at`'s zero-fill past `current_size` can never apply. Map `EFBIG` the way `open_fixed_vhdx_output` does (`main.rs:23078-23090`). Refuse `extents.len() == 0` and `> shared::MAX_OUTPUT_EXTENTS` (64, `src/shared/src/lib.rs:6094`). Then add `fn write_concatenated(members: &mut [ConcatMember], offset: u64, buf: &[u8]) -> io::Result<()>` as the sibling of `read_concatenated` (`:364`), placed immediately after it, and dispatch to it from the `Storage::Concatenated` arm of `write_at` (`:410-416`), replacing the refusal there -- but keep a refusal in that arm for a store that was opened read-only, so the two constructors stay distinguishable at write time (add a bool or a third `Storage` variant; prefer the bool on `ConcatMember`'s owner, not per member). `write_concatenated` finds the member whose run `[start, start+declared_len)` contains `offset` by the same linear `find` the read side uses, and then **refuses, with `io::ErrorKind::InvalidInput`, a write whose end would leave that member's run** -- never clamps, never splits across two members (decision 7; the ABI rule is `src/shared/src/lib.rs:6112-6117`). Give that refusal a message in the house style naming the offset, the length and the run it would leave, and say in a comment that this is instar disagreeing with itself rather than bad user input. Also refuse an offset past the last member's end. Use `checked_add` throughout; `write_at` already computes `checked_end` at `:406`. Tests, against real `tempfile` extents (the module's existing `extent_file` helper builds them): a write wholly inside each of three members lands in that file and nowhere else; a write of the last byte of one member and a write of the first byte of the next; a write straddling a boundary is refused and **leaves both files unmodified**; a write past the end is refused; a zero-length write; and a read-back through `read_at` of every byte written, which is the test that proves decision 2's pre-extension actually removed the `readable_len` problem. Name tests in the established style (`test_concatenated_write_*`). Do not run `make test-ci` or `make test-integration` -- they take this host down (instar#996). |
| 8b | high | opus | none | **The host-side layout and the `OutputConfig` page writer.** In `src/vmm/src/main.rs`, add a layout function in the shape of `layout_descriptor_extents` (`:5305`, the read-side equivalent, which rounds each extent to a sector and refuses more than the table holds -- read it first and mirror its refusal style and its tests at `:6809`, `:6834`, `:6969`), and a page writer in the shape of `write_chain_config` (`:5990`) with its header helper `write_chain_config_header` (`:5875`), which write field by field with `guest_mem.write_obj`. **The trap: `OutputConfig`'s header is `magic, version, extent_count, _pad` while `ChainConfig`'s is `magic, device_count, version, segment_count`, so version and count are at `+4` and `+8` in opposite orders.** A writer copied from the chain one produces a plausible but wrong page. `src/shared/src/lib.rs:6234-6247` documents the output layout and `:6258` is the struct; `OutputExtent` is `:6130`, 32 bytes, `device_offset, reserved_length, virtual_span, kind (KIND_FLAT=1, KIND_SPARSE=2), _reserved`. Write the page at `OUTPUT_CONFIG_ADDR` (`:624`), bounded by `OUTPUT_CONFIG_MAX_SIZE` (`:632`, 4096). The layout function takes the per-extent virtual spans and kinds and the **output device's sector size**, and per decision 4 rounds every `reserved_length` up to that sector size -- not to `VMDK_SECTOR_SIZE` (512) -- and refuses to produce a layout whose reserved lengths are not whole device sectors. Note why: `--output-sector-size` defaults to 65536 (`main.rs:7638-7639`) and an uncompressed VMDK output uses it directly (`:18486-18491`), a full 2 GiB extent is a whole number of 64 KiB sectors but the last extent's remainder need not be, and the guest-side `extents_are_sound` only checks 512. Do **not** change `extents_are_sound` -- that is a phase 6 ABI change and is recorded as future work. The host must also keep `sum(reserved_length) <= capacity * sector_size`, which is the exact check the guest's `verify_output_config` makes (`src/shared/src/lib.rs:6844`), so the device capacity the caller exposes must cover the reserved total; refuse rather than write a page the guest will reject. Tests: a byte-layout test mirroring `output_extent_layout_is_what_the_host_writes_by_hand` (`src/shared/src/lib.rs:9637`) that asserts the offsets of magic, version, `extent_count` and the first two extent entries against hand-computed numbers, so a field-order mistake fails; a test that the produced table is accepted by the **real** `OutputConfig::is_valid`/`extents_are_sound` rather than a copy of their rules; a test that a non-sector-multiple reserved length is refused; and a test that a reserved total one byte over the capacity is refused while exactly equal is accepted (the guest's check is `<=`). |
| 8c | medium | sonnet | none | **Make phase 5's path rules reachable, and refuse before anything opens.** The derived-extent rules already exist and must not be rewritten: `vmdk_split_create_plan` (`src/vmm/src/vmdk_create.rs:220-272`) refuses `extent_count == 0`, `extent_count > vmdk::MAX_EXTENTS` and any derived extent that already exists via `symlink_metadata(path).is_ok()` (so a dangling symlink counts as present), with an error naming the path and saying instar derived it rather than being given it; `vmdk_extent_paths` (`:115-170`) derives the names and refuses non-UTF-8 names and names containing `"`, CR or LF. Change its visibility to `pub(super)` (the sibling `vmdk_flat_extent_path` at `:176-186` is already `pub(super)`, so follow that) and call it from the multi-extent open path, so the guest-driven path and the host-only flat writer share one implementation and one error message. **The ordering constraint is the point of this step and it is not optional:** `BackingStore::open` is hard-wired `create(true).truncate(true)` (`backing.rs:118-123`), so opening a derived extent that already exists destroys it. The pre-existing refusal must therefore run and pass for **every** derived path before **any** member is opened, and each member's `record_open` (`created_files.rs:135`) must be called immediately before that member opens, so a failure part-way through opening knows which files it created. Test: with three derived extents of which the third already exists, the call is refused, the existing third is byte-for-byte unchanged, and the first two were **not created** -- that last assertion is the one that catches a loop which opens as it goes. Do not add a `create_new`-based TOCTOU fix: phase 5 weighed the advisory-stat race and accepted it (`vmdk_create.rs:191-218`), and re-litigating it here would change a decision this phase does not own. |
| 8d | high | opus | none | **The lifecycle: N-extent cleanup and the descriptor-last invariant.** Wire the multi-extent open into the existing cleanup machinery rather than adding a third mechanism. `created_files::CreatedOutputFiles` (`src/vmm/src/created_files.rs:42`) already handles N files -- `open` `:75`, `open_read_write` `:92`, `record_open` `:135`, `remove_created` `:149` -- and phase 5 already drives it over N extents in `write_vmdk_split_flat` (`src/vmm/src/vmdk_create.rs:500-537`), which is the pattern to follow. `CreatedOutputCleanup` (`main.rs:17630`) is the RAII wrapper and `create` uses it at `:22728`. Per decision 5, **do not change `EmptyOutputCleanup` (`main.rs:17592`) or convert's use of it at `:18202`**: convert deliberately keeps a partially written output for qemu-img parity, documented at `:17519-17527`, and this phase does not reverse that. Instead implement the invariant that makes both policies safe: add `finish_extents`, a per-extent finalise step that (a) takes an optional true length per member and `set_len`s it -- the hook decision 3 provides for phase 10, which decides the lengths against phase 1's pins, and which phase 8 itself calls with `None` everywhere -- then (b) `sync`s every member, reusing `BackingStore::sync` (`backing.rs:454-466`), which already iterates members. Document, at the function and in `ARCHITECTURE.md`, that **the descriptor is written last and is not written at all if any extent write or finalise failed**, which is what makes a part-way failure leave files rather than a VMDK image. There is no descriptor writer on this path yet -- phase 10 adds it -- so this step's job is to make the ordering impossible to get wrong later: express it in the type if you can (a `finish_extents` that returns the token the descriptor writer requires is better than a comment asking for discipline), and if you cannot, say so plainly in the execution notes rather than leaving a comment pretending to be an invariant. Tests: `finish_extents` syncs every member; a failed member write means no descriptor token is produced; and a `remove_created` after a part-way failure removes the members this run created and leaves a pre-existing one. |
| 8e | medium | sonnet | none | **Prove the refusals bite, re-measure the binaries, and document the host side.** First, mutation-check every refusal 8a-8d added, extending `tools/mutate-differencing.sh` with one case each, following the `output-extent-*` cases phase 6 added at `:3146-3191` exactly -- same helper functions, same naming, placed after them. The cases are: `write_concatenated`'s leaves-the-run refusal, its past-the-end refusal, the member-finding boundary condition, 8b's sector-multiple refusal, 8b's reserved-total-over-capacity refusal, and 8c's refuse-before-any-open ordering. A surviving mutant is either a missing test (add it) or a documented survivor, and a survivor must be registered the way phase 6's `output-extent-count-non-zero` is: `rust_survivor_case` in the script **and** a matching bump to the survivor count in `docs/testing.md:3442-3449`, because the script's consistency check at `:668-689` compares the two and fails the build if they disagree. Do not convert a surviving mutant into a survivor case to make the run green -- say which it is and why. Second, re-measure: run `make instar` **before** any `make test-rust`, since they share one target directory with different container images and a cold build in the wrong order dies as `GLIBC_2.34' not found`; then `./scripts/check-binary-sizes.sh` and record the `.bin=` byte counts, not just percentages, since the script SKIPs and returns 0 when an ELF is missing. **No guest code changed in this phase, so core's figure must not move for any reason this phase caused.** The expected figure is **70720B**, not phase 7's 70728B: the nightly pin moved to `nightly-2026-12-07` in `f3038e87` after phase 7 merged, and step 8a measured the 8-byte difference with the guest sources untouched. Confirm the figure is 70720B and that `git diff --name-only develop...HEAD` lists nothing under `src/core/`, `src/shared/` or `src/operations/`; if it is anything else, stop and say so rather than adjusting the expectation. Third, documentation: `ARCHITECTURE.md:94-103` currently says the `OutputConfig` page exists, that nothing writes it yet, and that a multi-extent write is refused. The first of those is now false and the second half-false -- rewrite that passage to say the host writes the page and routes concatenated writes, and that no operation requests one yet. Add the host-side rules to `docs/vmdk/vmdk-format.md` beside the material phase 7 added, stating the span-versus-reserved distinction and the descriptor-last invariant once each, in one place. Do **not** touch `docs/create.md`, `docs/convert.md`, the CHANGELOG or `AGENTS.md`: phase 17 owns user-facing documentation, nothing user-visible changed because no operation reaches this code, and no convention changed. Then file the future-work items this phase defers (decision 4's `extents_are_sound` sector-size gap, decision 5's orphaned-extent question for convert) as GitHub issues against `shakenfist/instar` and add them to the master plan's `### Future work` with their numbers. **The master plan's six stale citations, its phase 8 intent, its rotation-era phase 8 sentences, the planning-effort wording and the `index.md` row were all corrected in this phase's planning commit -- do not redo them.** |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Phase 8 has no caller, so a wrong signature is found only in phase 10. | The back brief gates on the signatures before 8c starts. The management session reviews `open_concatenated_rw`, `write_concatenated` and `finish_extents` against what phases 9-11 need, not against what 8a's tests pass. |
| A writer copy-pasted from `write_chain_config` gets version and count the wrong way round, producing a plausible page. | 8b's byte-layout test asserts hand-computed offsets, and a second test runs the real `is_valid`/`extents_are_sound` over the produced table rather than a copy of their rules. The management session re-reads the field order against `lib.rs:6234-6247` itself. |
| Making `open_concatenated`'s `read_only` flag live would silently make a read path writable. | Decision 1 forbids it: a separate constructor. The management session greps that `open_concatenated`'s refusal at `:183-190` and its test at `:915-925` are untouched in the diff. |
| The last extent's reserved length is 512-aligned but not device-sector-aligned, leaving an unwritable sector that `extents_are_sound` approves. | Decision 4: the host rounds to the device sector size and refuses otherwise. 8b tests the refusal; 8e mutation-checks it. The residual ABI gap is filed, not fixed. |
| Pre-extending every member makes a sparse extent's file longer than qemu-img's. | Decision 3 does not assert what qemu does; it provides `finish_extents` and leaves the lengths to phase 10 and phase 1's pins. 8e's docs state the hook exists and that nothing uses it yet. |
| A part-way failure leaves orphaned extents for convert. | Accepted and argued in decision 5; the descriptor-last invariant means what is left is files, not an image. Filed as future work so the question survives the phase. |
| `make instar` and `make test-rust` poison `src/target` ownership, or a cold build runs in the wrong order. | 8e's brief orders them and the known-trap note is in the brief. Redirect cargo's target dir to an owned directory if clippy has already run as root in this worktree. |

## Definition of done

Each item is falsifiable by inspection or by one command.

1. `BackingStore::open_concatenated_rw` exists in `src/vmm/src/backing.rs`, and `git diff` shows `open_concatenated`'s `!read_only` refusal (`:183-190`) and the test asserting its message (`:915-925`) unchanged.
2. `write_concatenated` exists as a sibling of `read_concatenated`, and `write_at`'s `Storage::Concatenated` arm dispatches to it for a store opened read-write while still refusing one opened read-only.
3. A write straddling two reserved runs returns `InvalidInput` **and leaves both extent files byte-for-byte unmodified**, proven by a test that asserts the file contents, not just the error.
4. A write past an extent's reserved run is refused, not clamped: no test anywhere asserts a short write.
5. Every byte written through the concatenated store reads back identically through `read_at`, over a three-member fixture, including the first and last byte of each member.
6. The host writes the `OutputConfig` page, and a test asserts the byte offsets of `magic`, `version`, `extent_count` and the first two `OutputExtent` entries against hand-computed values.
7. A table the host produces is accepted by the real `OutputConfig::is_valid` and `extents_are_sound`, called directly rather than reimplemented in the test.
8. Every `reserved_length` the host writes is a whole multiple of the output device's sector size, and a layout whose lengths are not is refused by name.
9. A reserved total exactly equal to the device's capacity is accepted, and one **device sector** more is refused, against the guest's `<=` at `src/shared/src/lib.rs:6844`. Not one byte more: with every run and the capacity in whole device sectors a one-byte excess cannot be constructed, and a sub-sector value is refused earlier by the alignment rule -- see the execution notes.
10. With three derived extents of which the third exists, the open is refused, the third is unchanged, and the first two do not exist afterwards.
11. `vmdk_split_create_plan` has exactly one definition in the tree, and both the host-only flat writer and the new path call it. `grep -c` proves it.
12. `finish_extents` syncs every member, and no descriptor-write token is produced when a member failed.
13. `git diff --name-only develop...HEAD` lists nothing under `src/operations/`, `src/core/` or `src/shared/`, and `CallTable::VERSION` is still 21.
14. `./scripts/check-binary-sizes.sh` reports core's `.bin` unchanged by this phase, which this phase proves by changing no guest source at all: `git diff --name-only develop...HEAD` lists nothing under `src/core/`, `src/shared/` or `src/operations/`. The measured figure is **70720B**, not the 70728B phase 7 recorded -- see the execution notes.
15. `tools/mutate-differencing.sh` has a case per new refusal; every mutant is killed or registered as a survivor in both the script and `docs/testing.md`, and the script's own consistency check at `:668-689` passes.
16. `ARCHITECTURE.md` no longer says nothing writes the `OutputConfig` page, and says no operation requests a multi-extent output yet.
17. The span-versus-reserved distinction and the descriptor-last invariant are each stated in exactly one place in `docs/`, so neither is available to be stated two ways.
18. `pre-commit run --all-files` passes with every new file `git add`ed first (it is blind to untracked files and will report all-Passed without them).
19. The two future-work items have issue numbers, and both appear in the master plan's `### Future work`.

## Back brief

**Gate before step 8c.** Steps 8a and 8b fix the three signatures that
phases 9, 10 and 11 compile against -- `open_concatenated_rw`,
`write_concatenated` and the layout function's parameters -- and a
signature is cheap to propose now and expensive to redo once three
phases call it. After 8b, bring back: the three signatures, the
`ConcatMember`/`Storage` change that distinguishes a writable store,
and the layout function's inputs and refusals. Do not start 8c until
the management session has agreed them.

Confirm back, before any code is written:

1. What `write_concatenated` does with a write that straddles two
   members, in one sentence, and what the files look like afterwards.
2. Which of `open_concatenated` and `open_concatenated_rw` the read
   path uses after this phase, and why the other cannot reach it.
3. Why reserved lengths round to the output device's sector size and
   not to `VMDK_SECTOR_SIZE`, and which extent the difference bites.
4. What a failed convert leaves on disk after this phase, and why that
   is not a descriptor pointing at a half-written set.
5. Which phase decides a sparse extent's final file length, and what
   phase 8 provides instead of deciding it.
6. What calls `write_concatenated` when this phase merges.

## Execution notes

All times are AEDT.

### Back brief, 2026-12-09

Michael answered the back brief before any step ran, and confirmed both
of the decisions this plan flagged as contestable, as planned:

* **Decision 5 stands.** Each operation keeps its own cleanup policy and
  safety comes from the descriptor-last invariant, rather than unifying
  the two mechanisms or reversing convert's documented qemu-img parity
  behaviour. A failed convert may therefore leave orphaned extents, with
  no descriptor pointing at them.
* **Decision 6 stands.** The phase lands with no caller, verified
  host-level only. Phase 10's `create` wiring is not pulled forward, so
  phase 9's grain-table design stays off the critical path.
* This session may push the branch and open the pull request once the
  definition of done passes.

### Step 8a, 2026-12-09: core's binary size, and a stale expectation

Step 8a measured core's `.bin` at **70720B**, where this plan's
definition of done and step 8e's brief both asked for 70728B, the figure
phase 7 recorded. The master plan requires a movement in that figure to
be treated as a defect to investigate rather than as the phase working,
so it was investigated rather than accommodated.

It is not a defect, and it cannot be one caused here: `core.bin` is
built from `src/core/` and `src/shared/`, and this phase changes neither
-- step 8a's diff is `src/vmm/src/backing.rs` and
`tools/source-size-baseline` only. What changed is the toolchain. The
Rust nightly pin moved to `nightly-2026-12-07` in `f3038e87` (#1063),
which merged *after* phase 7 landed as `b675416a`, so phase 7's figure
was recorded under the previous nightly and was already stale when this
plan quoted it. `./scripts/check-binary-sizes.sh` reports
`core (0x10000-0x30000) - 70KB / 128KB (55%, .bin=70720B)`, well inside
its budget.

Both the definition of done and step 8e's brief are corrected at their
source to expect 70720B, with the reason, so that step 8e checks
something true rather than stopping on a figure this plan got wrong.

### Step 8a, 2026-12-09: two things later steps inherit

* **`tools/source-size-baseline` grew an entry** for `backing.rs`
  (1625 lines). The ratchet hook fails without it, and it will need
  raising again as 8c and 8d grow the same file. The hook also requires
  the pull request description to say why the file grows rather than
  splits, which the pull request must carry.
* **`open_concatenated_rw` has nowhere to record what it created**, so
  8c's "`record_open` immediately before each member opens" needs a
  `CreatedOutputFiles` parameter added to the constructor. Until then
  the `set_len` error is returned unwrapped so that a caller can still
  recognise `EFBIG` by its errno, which is the only way to honour the
  `open_fixed_vhdx_output` pattern from inside a constructor that holds
  no cleanup record.

The writable flag was placed on the `Storage::Concatenated` variant
rather than on each member or as a third variant: it is a property of
the store rather than of a file, and keeping it inside the variant
means no other constructor can produce a writable store.

### Step 8b, 2026-12-09: a definition-of-done item that could not be met

Item 9 asked for a reserved total "one byte more" than the capacity to
be refused. It cannot be: once every run and the capacity are whole
device sectors, which is what decision 4 requires, a total can only
differ from the capacity in sector steps, and a sub-sector value never
reaches the capacity comparison because the alignment rule refuses it
first. The item was unreachable as written rather than merely awkward,
so it is corrected at its source to say one device sector, the smallest
excess that can exist. The test
`write_output_config_refuses_a_table_the_device_cannot_hold` asserts
equality accepted and that excess refused.

This is a plan error found by implementing it, not a weakened
criterion. The refusal itself is unchanged and still tested, and the
stricter-looking original could only have been satisfied by a test that
reached around the layout function to hand the writer a table it would
never produce.

### Step 8b, 2026-12-09: the signature gate

The back brief gates the next step on the signatures phases 9 to 11
compile against. They were reviewed and accepted unchanged:

```rust
struct OutputExtentRequest { virtual_span: u64, kind: crate::chain::VmdkExtentKind }

fn layout_output_extents(requests: &[OutputExtentRequest], sector_size: u64)
    -> Result<Vec<shared::OutputExtent>, Box<dyn std::error::Error>>
fn output_device_capacity(extents: &[shared::OutputExtent]) -> u64
fn write_output_config(guest_mem: &GuestMemoryMmap, extents: &[shared::OutputExtent],
                       device_capacity: u64, sector_size: u64)
    -> Result<(), Box<dyn std::error::Error>>
```

Three properties were the reason for accepting them. The request names
its kind with the existing `VmdkExtentKind` rather than a raw `u32`, so
there is no unstated-kind state to refuse -- the defect the read side's
`layout_descriptor_extents` carries a refusal for. It is a struct
rather than a tuple, so the per-extent metadata headroom phase 9 will
need can arrive as a field without touching a caller. And
`output_device_capacity` is in **bytes**, the figure its caller hands
`VirtioBlockDevice::new`, not sectors: virtio advertises
`div_ceil(bytes, sector)`, so a sector count would let the host approve
a last sector the device holds only part of. The host's rule is
therefore stricter than the guest's by exactly the safe margin, and
because the writer separately refuses a capacity that is not whole
device sectors, the two agree exactly.

The error type and parameter order follow `layout_descriptor_extents`
and `write_chain_config`, the read-side equivalents in the same file.

### Step 8c, 2026-12-09: a narrower change than the step asked for

The step said to widen `vmdk_split_create_plan`'s visibility so a
guest-driven path could reach it. That turned out to be unnecessary and
was not done. The new entry point, `open_vmdk_split_extents`, lives in
`vmdk_create.rs` beside the rules it reuses, so nothing needs to become
visible outside the module: the plan function and `vmdk_extent_paths`
stay private, and `vmdk_extent_paths` in particular takes a private
type, so exposing it would have tripped the private-interface lint.
Reviewed and kept, because a module boundary that does not move is
worth more than the symmetry with `vmdk_flat_extent_path` the step
imagined. The visibility change remains a one-word edit if a later
phase wants the plan function directly.

`open_concatenated_rw` gained the `&mut CreatedOutputFiles` parameter
step 8a found it needed, and `record_open` runs immediately before each
member's open -- which is the order `record_open`'s own documentation
requires, since a stat taken after the open would call every output a
file that was already there.

The step left one thing unconfirmed: whether a member recorded before
an open that then fails is safe to pass to `remove_created`, since the
file may not exist. It is. `remove_output_file` stats the path and
removes it only when it is a regular file, so a recorded path that was
never created is a no-op. Confirmed here rather than left in the
report.

The new `SplitOpenError` keeps a refusal and an I/O error apart so that
the `EFBIG` errno survives to a caller that recognises it, which is
what the fixed-VHDX output path does with the same error.

### Step 8d, 2026-12-09: how far the type carries the invariant

The step asked whether the descriptor-last ordering can be expressed in
the type system rather than as a comment asking for discipline. It can
be, almost all the way, and the honest statement of where it stops is
the point of this note.

What the type does enforce. `BackingStore::finish_extents` returns a
`FinalisedExtents`, whose only field is private to `backing`, so the
one thing in the tree that can produce one is that function returning
`Ok` -- which it does only after every member has been trimmed to its
final length and the whole store synced. A function that asks for one
of those tokens therefore cannot be called before its extents are
finished, and cannot be called at all for a store whose write or whose
finalise failed. `vmdk_split_descriptor_for_finished_extents` is that
function for a split VMDK, and it reads the token rather than merely
demanding it: a token counting a different number of extents from the
descriptor it is being used to build is refused, because both halves of
that mistake would otherwise be internally consistent.

Two further orderings came out of the same mechanism, and both are
cheaper as state than as a rule. A write or a finalise failure is
sticky, so no later write lands and no token is ever issued for that
store: that is the "not written at all if any extent write failed" half
of the invariant, mechanical rather than documented. And a finalised
store refuses every further write and a second finalise, so the extents
a descriptor names cannot move after it is built. The `writable: bool`
step 8a put on `Storage::Concatenated` became a four-state
`ConcatWrites` to carry this; one state is clearer than two booleans
whose combinations do not all exist.

What the type cannot enforce, stated plainly rather than papered over:
Rust can make a token unforgeable, but it cannot make a future function
ask for one. Phase 10's descriptor writer going through the gated door
is review-enforced, not compile-enforced, and `vmdk_split_descriptor`
beside the gate stays directly callable because the host-only flat
writer -- which has no `BackingStore` and so can hold no token -- calls
it. Giving that writer a second way to mint a token would have made the
token mean less than it does now, so it was not done.

One residual gap, measured rather than assumed: a guest `FLUSH` that
fails mid-run is not recorded on the store, because `sync` takes
`&self`. The device reports that failure to the guest and keeps its
errno in `last_io_error`, which is where the operation's own failure
comes from, so the path is covered -- but it is covered by the
operation failing rather than by the token being withheld. Changing
`sync`'s signature to close that was judged out of this step's scope
and is worth considering when phase 10 gives the path a caller.

`tools/source-size-baseline`'s `backing.rs` entry rose from 1,690 to
2,158 lines: the finalise function, its states and its tests.

The stale passage in `ARCHITECTURE.md` describing this work was
corrected here rather than left to the documentation step. Step 8d
added an accurate sentence about the ordering directly beneath a
paragraph still saying that nothing writes the output config page, that
a concatenated write is refused outright, and that an output is always
a single file -- claims the three preceding steps had each made false,
and which contradicted the new sentence on the page. The step that owns
the documentation keeps the additive work; a section that argued with
itself was not worth carrying to it.

### Step 8e, 2026-12-09: the "ABI change" this plan asserted twice, wrongly

Decision 4 and step 8b's brief both say that tightening
`extents_are_sound` to the device's sector size would be an ABI change
belonging to the phase that defined the page. That is wrong, and the
error is this plan's rather than any step's: both sentences were
written here before the gate was read closely.

`extents_are_sound` takes `&self`, so it genuinely cannot see the
device's sector size, and from the predicate alone the only route looks
like a new field in the page -- hence a version bump and a phase 6
change. But the predicate is not the gate. `verify_output_config` takes
the call table and already reads `get_output_sector_size` there for its
capacity bound, so the stricter rule can be added beside that check
with no new field, no ABI change and no version bump.

The two step briefs are left as they were written, because they are the
record of what the implementing agents were told, and nothing they
produced depends on the claim: the host-side rounding and refusals are
right either way, and declining to touch the guest predicate in a
host-side phase remains the correct scope call for a reason that
survives the correction. What is corrected is the entry someone will
act on -- the master plan's Future work -- and the issue filed from it,
both of which had inherited the wrong reasoning and would have sent the
next reader looking for an ABI change to make.

### Review round 1, 2026-12-09: what the round changed and what it did not

One `fix`, one `document` and eleven `consider` items. Four of the
`consider` items were real defects in code this phase added and were
taken: an overflowing write returned before the arm that records a
failed write, so the store stayed writable and a token could still be
issued for it; the store constructor accepted a reserved run of zero
bytes and one that is not whole sectors, both of which the guest's own
extent table refuses; an extent file was created with whatever the
umask allowed while the descriptor naming it is pinned to 0644; and a
pre-open refusal of the store constructor reached the caller as
`SplitOpenError::Io`, whose documentation says a file was made.

The last of those is decided by the record of opened files rather than
by the error kind, which is a rule about the whole class instead of the
two refusals that exist today. The kind could not answer it anyway:
`set_len` fails `InvalidInput` on a FIFO, which is the same kind a
refused argument carries and happens only after a file was created --
which the FIFO test the `fix` item asked for is what established.

Two items were declined.

The typed tie between the laid-out table and the store it opens is
filed as [#1069](https://github.com/shakenfist/instar/issues/1069) and
entered in the master plan, to be done at the start of phase 10 rather
than here: it is a signature change, this phase has no caller, and
phase 10 is the first code that computes both values. What the round
did take from it is the missing test that pairs them,
`test_concatenated_rw_boundaries_match_the_published_table`.

Splitting the layout and the page writer out of `main.rs` was declined
for the reason the pull request already gives: the two writers sit
beside the read-side equivalents whose field order differs from theirs
in a way that produces a plausible wrong page, and keeping them
adjacent is why `main.rs` grows. The split is worth doing as its own
change.

A third item asked for `ConcatMember`'s doc comment and the master
plan's phase 8 intent to be rewritten rather than appended to. The
comment was; the intent was not, because every other intent in that
plan carries its survey corrections the same way -- phases 6 and 7 both
open by saying the intent was rewritten and then what the survey
found -- so rewriting phase 8's alone would make it the odd one out.

One gap is now on the record rather than implied: nothing mutates away
the `self.sync()` call in `finish_extents`, so definition-of-done item
12's first half is held by the function reusing the store's own `sync`
loop and by nothing else. `docs/testing.md` says so in the group's own
paragraph.
