# Multi-extent VMDK output: twoGbMaxExtentSparse and twoGbMaxExtentFlat

## Status: Complete

## Prompt

Before responding to questions or discussion points in this
document, explore the instar codebase thoroughly. Read relevant
source files, understand existing patterns (VMM structure, guest
operation layout, shared crate conventions, call table ABI,
format parsing, test infrastructure), and ground your answers in
what the code actually does today. Do not speculate about the
codebase when you could read it instead. Where a question touches
on external concepts (QCOW2, VMDK, VHD/VHDX, LUKS, KVM, virtio,
disk image formats), research as needed to give a confident
answer. Flag any uncertainty explicitly rather than guessing.

Consult `ARCHITECTURE.md` for the overall system structure
(host VMM, KVM guest, call table, device emulation).
Consult `AGENTS.md` for build commands, project conventions,
code organisation, and the security model summary. Consult
`docs/` for format-specific documentation (`docs/qcow2/`,
`docs/raw/`, etc.) and `docs/commentary/` for architectural
decisions and design rationale.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

The 2026 technical goal *VHD/VMDK writers done* has one leaf left.
`PLAN-differencing.md` closed the differencing leaves;
`PLAN-bat-population.md` closed VHDX fixed output, vmdk/vpc/vhdx
preallocation (as qemu parity, a no-op) and the per-format BAT
population pattern. What remains is VMDK `twoGbMaxExtent*` output and
the prerequisite the goals graph calls the *multi-output-device call
table*. Closing both turns the whole waypoint green.

Three earlier plans deferred to that prerequisite by name and none of
them built it: [`PLAN-create-phase-05-backing-file.md`](https://github.com/shakenfist/instar/blob/979386a24c1de6c67b2c21decde71833aec830a7/docs/plans/PLAN-create-phase-05-backing-file.md) ("Future work;
requires multi-output-device call-table support"), [`PLAN-resize.md`](https://github.com/shakenfist/instar/blob/b250894a9053e2296baf7de37c28b73e96b62502/docs/plans/PLAN-resize.md)
(multi-file resize, twice), and `PLAN-bat-population.md`, which put it
out of scope because nothing in that plan needed it -- monolithicFlat
create is host-only and the convert path that writes it already uses
one output device.

### What was measured

Everything in this section was measured on 2026-11-16 against
`24b629cb` (the merge of #912), with the host's qemu-img 10.0.13
(Debian `1:10.0.13+ds-0+deb13u1`). The instar binary used was
`src/target/release/instar` dated 2026-10-19, which predates several
merges; every instar result below is a *host-side* refusal or a
host-side descriptor walk, reached before any guest operation starts,
so the stale binary does not affect them. Phase 1 re-measures against
a freshly built binary anyway.

qemu-img creates both subformats:

```
$ qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse sp.vmdk 5G
$ ls
sp.vmdk (417 bytes)  sp-s001.vmdk  sp-s002.vmdk  sp-s003.vmdk
$ qemu-img create -f vmdk -o subformat=twoGbMaxExtentFlat fl.vmdk 5G
$ ls
fl.vmdk (415 bytes)  fl-f001.vmdk  fl-f002.vmdk  fl-f003.vmdk
```

So there is a real oracle for both. This is the question that
collapsed the preallocation leaf in `PLAN-bat-population.md` into a
parity no-op, and here it answers the other way.

Extent naming is `<stem>-s%03d.vmdk` for sparse and `<stem>-f%03d.vmdk`
for flat. Flat extents are the full 2 GiB in length but sparse on disk
(the 5G flat image occupies 4 KiB). The descriptor qemu wrote:

```
# Disk DescriptorFile
version=1
CID=4de986e1
parentCID=ffffffff
createType="twoGbMaxExtentSparse"

# Extent description
RW 4194304 SPARSE "sp-s001.vmdk"
RW 4194304 SPARSE "sp-s002.vmdk"
RW 2097152 SPARSE "sp-s003.vmdk"

# The Disk Data Base
#DDB

ddb.virtualHWVersion = "4"
ddb.geometry.cylinders = "10402"
ddb.geometry.heads = "16"
ddb.geometry.sectors = "63"
ddb.adapterType = "ide"
ddb.toolsVersion = "2147483647"
```

Note the `ddb.*` block. `docs/create.md`'s Future work records that
instar emits none of those lines; open question 3 takes that up.

The 80-build sweep (qemu 6.0.0 to 10.2.0) confirmed the naming and
descriptor shape above for both subformats; the only difference
across builds is `ddb.toolsVersion = "2147483647"` appearing from
6.2.0 onward. The pin is `tests/golden/qemu-create-pins.json`.

**The ceiling.** A 40 GiB image is 20 extents, which qemu-img reads
without complaint. instar refuses it:

```
$ instar convert -O qcow2 big-flat.vmdk out.qcow2
Error: "chain depth 21 plus output device exceeds maximum of 16 devices"
$ instar convert -O qcow2 fl.vmdk out.qcow2        # 3 extents
(succeeds)
```

So instar cannot read any `twoGbMaxExtent*` image past 15 extents --
about 30 GiB -- today. That is a shipping limitation, not a
hypothetical, and it bounds any writer built on the same device model.

Two other current refusals, both clean and both consistent with the
docs: sparse extents are refused at descriptor resolution ("extent 0
has kind Sparse; only FLAT extents are supported"), and `instar map`
refuses every flat source ("monolithicFlat source images are not yet
supported"). `instar info` walks a 20-extent flat descriptor fine and
lists `/extents.0` through `/extents.19`, because `info` resolves the
descriptor on the host and never opens the extents as devices.

### What the code does today

Source citations are to `24b629cb`. Each phase re-reads the lines it
depends on, because unrelated merges move them.

The device model is already N-device capable at the virtio layer.
`DeviceSet` (`src/vmm/src/main.rs:730` at `5e085a1c`, `:717` at
`24b629cb`) holds a `Vec<ManagedDevice>`, each with an `is_input` flag
(`:703-710`), assigns sequential MMIO bases, and dispatches MMIO by
address (`:796-838`). What is capped is the total:
`MAX_CHAIN_DEPTH = 16` (`:425`, still a bare literal rather than an
alias of `MAX_CHAIN_DEVICES`), and `add_device` *panics* past it
(`:757-770`, the `assert!` at `:758-761`). Operations guard with an explicit error first --
`:15088` is the convert guard that produced the message above -- so the
panic is not reachable through the CLI today. That guard is the
ceiling, and it counts inputs and the output together.

The call table is asymmetric. Input devices are indexed:

```rust
pub get_input_device_count: unsafe extern "C" fn() -> u32,
pub read_input_sector:  unsafe extern "C" fn(u32, u64, *mut u8, usize) -> bool,
pub get_input_capacity: unsafe extern "C" fn(u32) -> u64,
pub get_input_sector_size: unsafe extern "C" fn(u32) -> usize,
```

(`src/shared/src/lib.rs:1068-1090` at `5e085a1c`; `:1060` is now the
head of `CallTable` itself.) Output devices are not:

```rust
// Output device functions (single device)
pub write_output_sector: unsafe extern "C" fn(u64, *const u8, usize) -> bool,
pub get_output_capacity: unsafe extern "C" fn() -> u64,
pub get_output_sector_size: unsafe extern "C" fn() -> usize,
```

(`:1093-1104`), with `read_output_sector` (`:1239-1246`) appended later
for resize. The table is append-only by convention: several entries
carry the comment "Appended at the end of `CallTable` so existing
operation binaries do not need to recompile against shifted offsets to
keep working". Anything this plan adds goes at the end, after
`send_bench_result` (`:1387`).

That comment is about field offsets and not about binaries, which
phase 6's survey established and this paragraph used to obscure.
`CallTable` carries a `version` (`:1060`), `CallTable::VERSION` is 20
(`:1716`), and `validate_call_table!` (`:6012`) refuses on
`version != CallTable::VERSION` -- an exact match, not a floor. So any
append makes every operation binary built against the previous version
refuse to run. Core and the operations are always built together by
`make instar`, so this costs nothing in practice; it does mean the
version bump that goes with an append is load-bearing rather than
bookkeeping.

In the guest core, inputs are an array and the output is a single
cell: `INPUT_DEVICES: [Option<VirtioBlock>; MAX_INPUT_DEVICES]`
(`src/core/src/main.rs:129-130`, `MAX_INPUT_DEVICES = 16` at `:49`)
against `OUTPUT_DEVICE: SingleThreadCell<Option<VirtioBlock>>`
(`:135`). Device init (`:176-231`) fills inputs from index 0, then
places the output at index `active_count` -- so the output's device
index already varies with chain depth -- and bounds-checks it against
`MAX_INPUT_DEVICES` (the `if output_idx >= MAX_INPUT_DEVICES` at
`:213`).

The host tells the guest about devices over serial, **by name**:
`read_config` (`src/core/src/serial.rs:112-170`) matches `"input"`
(`:153`), then `"input1"` through `"input15"` via `parse_device_index`
(`:156-162`), then `"output"` (`:163`). Extending that to
`"output1".."outputN"` would need no `.proto` change, only new device
names, a wider `DeviceConfig` (`:73`) and an edit to
`crates/guest-protocol/build.rs:25-26`, which caps `devices` at
`max_len(17)` -- "16 chain inputs + 1 output". **Nothing in this plan
now does that:** open question 1's second amendment resolves the write
path to host-side routing, which keeps the output at one device, so
phase 6 adds no device names. Had it, the host's builders would have
needed fixing first, because they push with
`let _ = config.devices.push(..)`
(`crates/guest-protocol/src/lib.rs:1219`) and so drop an over-cap
device silently.

**The `.bss` hazard.** `OUTPUT_DEVICE` and `INPUT_DEVICES` are exactly
the statics that have twice forced the guest memory map to move.
`OPERATION_LOAD_ADDR` (`src/shared/src/lib.rs:640`, with the history
at `:621-639`) documents it: core's
`.bss` once overflowed 0x20000 and device init wrote a `VirtioBlock`
over the loaded operation's code at 0x20380-0x203c7, corrupting amend's
header cross-check; the flat-binary size check missed it because the
flat image excludes `.bss`. The address was raised to 0x22000, then to
0x30000, and `scripts/check-binary-sizes.sh` now measures the
`.bss`-inclusive ELF extent with an 85% warning threshold. The 68 KiB
of 128 KiB (53%) measured here on 2026-11-16 moved during phase 3,
which recorded 70 KB / 128 KB (55%) both before and after itself.
Turning `OUTPUT_DEVICE` into a 16-slot array would add roughly a second
copy of the `INPUT_DEVICES` region to that figure. Open question 1
turned on this as much as on the ceiling; under its second amendment
the figure should not move at all, because there is still one output
device and the output extent table is read in place rather than held in
a static.

Finally, the surfaces that refuse these subformats today, all of which
this plan changes or deliberately leaves: `create` rejects
`subformat=twoGbMaxExtent*` (`docs/create.md:151`, with the refusal
text at `:265`), `resize` rejects
every multi-extent subformat (`docs/resize.md:263-264`),
`format-internals.md:89` records sparse multi-extent as "detected and
rejected gracefully", and `docs/check.md:58` claims check validates
multi-extent twoGbMaxExtentFlat while issue #822 says check refuses
monolithicFlat outright.

## Mission and problem statement

Give instar a device model that can write -- and read -- a VMDK split
across an arbitrary number of extent files, and use it to emit
`twoGbMaxExtentSparse` and `twoGbMaxExtentFlat` the way qemu-img does,
at any virtual size qemu-img supports.

The goals graph calls the prerequisite "multi-output-device call
table", and the measurement above is the reason this plan does not
simply build that. Extents are capped at 2 GiB each and the device
model is capped at 16 slots, so *simultaneous* output devices reach
about 30 GiB and stop. qemu-img does not stop there. A design that
opens every extent at once moves instar's ceiling by one device and
leaves a parity gap that grows with image size; it would also roughly
double the virtio statics in core's `.bss`, the one region of the guest
memory map with a history of silently corrupting loaded operations.
Open question 1, resolved on 2026-11-16, takes sequential extent
rotation instead, which bounds the device count at one regardless of
extent count and fixes the read-side ceiling with the same mechanism.

In scope:

* A device-rotation mechanism in the call table, core and VMM, letting
  a guest operation write (and read) a sequence of extent files
  through a bounded number of device slots.
* Lifting the read-side ceiling: `twoGbMaxExtent*` sources with more
  than 15 extents, and `twoGbMaxExtentSparse` sources at all.
* `instar create -f vmdk -o subformat=twoGbMaxExtentFlat` (and
  `--subformat`), host-only, matching qemu's extent naming, descriptor
  and per-extent sizing.
* `instar create -f vmdk -o subformat=twoGbMaxExtentSparse`, through
  the guest, with a streaming per-extent grain directory and grain
  tables in the same shape `PLAN-bat-population.md` established for the
  VHDX BAT: compute each entry from its index, stream through one
  bounded buffer, never hold the table in memory.
* `instar convert -O vmdk --subformat twoGbMaxExtentSparse|Flat`.
* `instar measure -O vmdk -o subformat=twoGbMaxExtent*`.
* A multi-extent descriptor emitter in the crates (`no_std`,
  panic-free), shared by create and convert.
* `check` over instar's own multi-extent output, and a decision on
  what `resize` does with one.
* Extent path derivation and its safety: N files written from one CLI
  argument is a new blast radius for a tool whose threat model assumes
  hostile images.
* A structural multi-extent comparator for the tests and the
  differential fuzzer, since `qemu-img info` alone cannot tell a
  correct extent split from a wrong one.

Out of scope:

* `twoGbMaxExtent*` as a *backing file* or in a backing chain. The
  chain machinery addresses images by device slot, and rotation
  changes what a slot means mid-operation; combining the two wants its
  own plan.
* Real preallocation of the new subformats, for the reasons
  `PLAN-bat-population.md` open question 1 gives: qemu-img leaves them
  sparse, so allocating would be an unflagged instar-only behaviour
  with no oracle. `falloc` and `full` stay accepted no-ops and
  `metadata` stays refused.
* Retrofitting `ddb.*` lines onto the existing VMDK subformats. Open
  question 3 keeps it out and says why.
* `instar map` on flat sources. It refuses every flat source today,
  not just multi-extent ones, and that refusal is older and wider than
  this plan.
* Fixing #822 (check refuses monolithicFlat while `docs/check.md` says
  it validates it). This plan's check phase must not *widen* that
  inconsistency, but closing it belongs to the issue.

## Open questions

Each question carries the planner's recommendation and its reasoning.
The operator resolved questions 1 and 2 on 2026-11-16, before phase 1's
plan was written, adopting both recommendations as drafted; each
question records it. Every question is now resolved: 3 by phase 4
adopting its recommendation in the shipped emitter, 4 and 5 by the
operator on 2026-11-26 as phase 5 was planned, and 6 by phase 5's
survey confirming its premise in the code. Phase 1's measurements
settled much of 4 and 5, and in both cases changed what was being
asked -- each records how.

1. **Simultaneous output devices, or sequential extent rotation?**
   *Recommendation: rotation.* Four reasons, in order of weight.

   *Parity.* Measured above: 16 slots total, 2 GiB per extent, so
   simultaneous devices support 15 extents against qemu's 20-and-up.
   Rotation bounds the device count at one and has no size ceiling of
   its own.

   *The access pattern already suits it.* Conversion and creation walk
   the virtual disk in ascending order, and extent *k* owns exactly
   `[k*2GiB, (k+1)*2GiB)`. Two data extents are never live at once. A
   sparse extent's grain directory and grain tables live inside that
   same extent, and the streaming emitter from
   `PLAN-bat-population.md` finalises them without a second pass.

   *It fixes the read side.* The shipping bug is the same ceiling. One
   mechanism, rotated over inputs as well as outputs, closes both; an
   indexed-output design closes neither.

   *Core `.bss`.* Rotation keeps `OUTPUT_DEVICE` a single cell. A
   16-slot output array adds roughly another `INPUT_DEVICES` to the
   region that has twice forced `OPERATION_LOAD_ADDR` to move and once
   silently corrupted a loaded operation.

   The cost is honest and should be weighed: rotation adds control flow
   to a boundary that currently has none. A new call-table entry
   ("finish the current output extent and bind the next") means the
   host opens, closes and `fsync`s files mid-operation, and a failure
   between extents leaves a partially written image the guest cannot
   see. Phase 8 owns that lifecycle and its cleanup. *Superseded by
   the 2026-12-02 amendment below: rotation is not built, so this
   mid-operation lifecycle does not exist. What phase 8 does own is in
   that amendment and in the phase 8 intent.*

   *Alternative, if the operator prefers the simpler change:* indexed
   output devices capped at the slot budget, with sizes above the cap
   refused and the divergence documented. That is less code and no new
   control flow, and it would still close the goals-graph node as
   drawn, but instar would carry a size limit qemu does not.

   **Resolved 2026-11-16: rotation**, as recommended. The alternative
   stays recorded here so a later reader knows it was weighed and why
   it lost, not to leave the decision open. Phase 8 owns the lifecycle
   cost this choice accepts. *This resolution was itself reversed for
   the write path on 2026-12-02; the cost named here was avoided rather
   than accepted.*

   **Amended 2026-11-19, for the read path only.** Phase 3's survey
   found that this architecture has no guest-to-host request channel:
   the host writes `CHAIN_CONFIG_ADDR` before the guest starts and the
   guest does I/O through virtio, so rotation would have to invent a
   channel for the guest to say "bind extent k" and block until it was
   done. Reads do not need one, because a virtio request already
   carries the offset the guest wants: the host concatenates a
   descriptor's extents behind one device and publishes an extent table
   in `ChainConfig` so the guest can still parse each sparse extent's
   own header. Phase 3 therefore does not rehearse a rotation
   mechanism, which was one of the reasons given above for doing the
   read side first. Whether the write path can also route host-side
   instead of rotating is left open for phases 6 to 8; this amendment
   does not decide it.

   **Amended again 2026-12-02, for the write path: host-side routing,
   not rotation.** The question the previous amendment left open is
   resolved, and the answer reverses this question's original one for
   writes as well as reads. Rotation is therefore not built anywhere,
   and the plan's mechanism is one device whose address space is a
   concatenation of extent files, in both directions.

   Phase 6's survey corrected the previous amendment's premise before
   the decision was taken. It is not true that this architecture has no
   guest-to-host request channel: a guest `out 0x3f8` is a synchronous
   `KVM_EXIT_IO` which the host already decodes inline and already acts
   on (convert reads a failed `Complete` at
   `src/vmm/src/main.rs:18611`), and the guest already requests a host
   action in band over virtio, since `VIRTIO_BLK_T_FLUSH` runs
   `backing.sync()` at `src/vmm/src/virtio/block.rs:500`. Rotation was
   buildable. It lost on cost and on blast radius, not on possibility:

   * The read-side mirror ships and is tested.
     `BackingStore::open_concatenated` and `read_concatenated` are at
     `src/vmm/src/backing.rs:183` and `:364`, and the write side is
     refused *by design* rather than missing -- `open_concatenated`
     refuses a writable request at `:183-190`, `write_at` returns
     `InvalidInput` for `Storage::Concatenated` at `:410-416`, and
     `sync()` already iterates members at `:454-466` against the day a
     write path arrives. So the write mechanism is one function and a
     layout rule.
   * A rebind channel would be new code in seventeen places. The VMM
     has one vCPU run loop per operation with no shared dispatch, and
     nothing in any of them rebinds a device.
   * The guest has no timeout on a virtio wait, so a host reaction that
     stalls hangs the guest rather than failing it -- a worse failure
     than the partially written image this question's cost paragraph
     already accepted.
   * Neither design gets more device slots: the virtqueue region is
     exactly full, asserted at `src/shared/src/lib.rs:699-702`
     (`VQ_BASE_START + MAX_CHAIN_DEVICES * 0x10000 <= DMA_POOL_BASE`,
     which holds with equality).

   What host-side routing gives up is the per-extent durability point
   rotation would have had: the host no longer closes and `fsync`s each
   extent as the guest advances, so a multi-extent output is durable at
   the end, like every other instar output. Phase 8 still owns
   lifecycle and cleanup.

   This amendment also makes the core `.bss` argument above moot rather
   than merely satisfied. `OUTPUT_DEVICE` stays a single cell because
   there is still one output device, and the output extent table is read
   in place at a fixed guest address rather than held in a static, so
   phase 6 adds nothing to that region at all.

2. **Does lifting the read-side ceiling belong in this plan?**
   *Recommendation: yes.* It is the same mechanism and the same
   ceiling, it is a bug users can hit today on images instar otherwise
   supports, and the differential fuzzer cannot check what this plan
   writes unless instar can read a 20-extent image back. Doing it first
   (phase 3) also exercises rotation on the read path, where a mistake
   corrupts nothing, before the write path trusts it.

   *Against:* it widens a plan that is already large, and the read fix
   has value on its own. If the operator wants it split, phase 3 is the
   clean seam -- it would become its own small plan that this one
   depends on.

   **Resolved 2026-11-16: in this plan, as phase 3**, as recommended.

3. **Does multi-extent output emit qemu's `ddb.*` lines?**
   *Recommendation: yes for the new subformats, and do not retrofit the
   existing ones here.* The descriptor is small, text, and compared
   byte-for-byte against qemu's in the pin tests; omitting six lines
   qemu always writes would mean either a weaker oracle or a documented
   divergence on brand-new output, and the geometry values are
   computable from the virtual size. Retrofitting `monolithicSparse`,
   `streamOptimized` and `monolithicFlat` would change the bytes of
   every VMDK instar has ever written, churn every VMDK baseline, and
   deserves its own differential-fuzz exposure. Phase 4 files the
   retrofit as an issue and names it in Future work.

   *The cost of the recommendation:* instar's VMDK descriptors become
   inconsistent with each other until that retrofit lands -- new
   subformats carry `ddb.*`, old ones do not. Phase 17 documents it
   explicitly rather than leaving a reader to discover it.

   **Resolved by adoption in phase 4**, as recommended.
   `build_split_descriptor` emits the whole block --
   `ddb.virtualHWVersion`, the three `ddb.geometry.*` values,
   `ddb.adapterType` and `ddb.toolsVersion` -- and the retrofit for
   `monolithicSparse`, `streamOptimized` and `monolithicFlat` is filed
   as [#964](https://github.com/shakenfist/instar/issues/964) and named
   in Future work. The inconsistency the cost paragraph predicts is
   therefore live from phase 4 onwards. It is documented in
   `docs/create.md` ("VMDK descriptors omit qemu's DDB lines"), where
   the 204dff35 docs restructure moved it from `docs/quirks.md`; phase
   17 corrects that section's account of convert and points the other
   split VMDK pages at it.

4. **How are extent paths derived, and what is refused?**
   *Recommendation:* derive strictly from the output argument's own
   stem and directory (`out.vmdk` -> `out-s001.vmdk`), never from any
   string in an input descriptor; refuse if any target already exists;
   refuse a stem that would collide with the descriptor itself; and
   write every extent before the descriptor, so a failure never leaves
   a descriptor pointing at files that do not exist. Phase 1 must
   measure what qemu-img actually does on each of those -- particularly
   pre-existing targets -- because matching it matters more than any
   rule invented here.

   *Measurement (phase 1, 80 qemu builds; not a resolution):* a
   pre-existing file where an extent goes is not refused, in either
   split subformat. On all 80 builds qemu returns rc 0 with empty
   stderr and writes the image exactly as it does without the
   obstruction. A second hard link kept to the file reports the
   extent's length, not the original 1 MiB, so qemu truncated it in
   place rather than unlinking it and creating its own file --
   shrinking it for a sparse extent and growing it for a flat one,
   which is the same `ftruncate` in both directions. Any other hard link, and any open
   descriptor, follows the image. What qemu does is not by itself
   what instar should do: silently truncating a file the user did not
   name is a different risk calculus for a tool whose threat model
   assumes hostile input. The recommendation above stands
   unresolved; the decision is the operator's.

   **Resolved 2026-11-26: refuse a derived extent that already
   exists, and keep overwriting the descriptor the user named.** Not
   the recommendation as drafted, which refused everything. Phase 5's
   survey found that `create` already advertises the opposite for its
   own output -- `CreateArgs::filename`'s help text reads "Overwrites
   if it already exists (matches qemu-img)" and
   `run_create_vmdk_flat` implements it -- so refusing the named path
   would make the split subformats the one `create` path that breaks
   that promise. The line is drawn at what the user typed: `out.vmdk`
   is theirs to lose, `out-f001.vmdk` is instar's invention. The cost
   is that a user re-running a failed create must remove the extents
   themselves, which phase 5 documents rather than presents as
   unambiguously better.

5. **What is the maximum extent count, and what happens past it?**
   The `%03d` naming implies 999 extents, about 2 TiB. *Recommendation:*
   measure qemu's real ceiling in phase 1 and match it, refusing above
   it with a message that names the limit and the size that would reach
   it, before the output file is opened -- the shape
   `PLAN-bat-population.md` used for VHDX's 64 TiB refusal, which
   leaves nothing behind where qemu-img leaves an empty file.

   *Measurement (phase 1; not a resolution):* the premise above is
   false. `%03d` is a minimum field width, not a cap. Probed on
   6.0.0, 7.2.0, 8.2.0 and 10.2.0, both split subformats: at 2000 GiB
   all four builds write 1000 extents, rc 0, empty stderr, and the
   thousandth descriptor line is verbatim
   `RW 4194304 SPARSE "image-s1000.vmdk"`. At 32 TiB all four write
   16384 extents. At 1 PiB 10.2.0 still does not refuse; a 60 s
   timeout stopped it at extent 70168 of 524288. The only refusal
   anywhere near is qemu-img's generic size parser, identical on
   every build: `qemu-img: Invalid image size specified. Must be
   between 0 and 9223372036854775807.` So there is no qemu ceiling
   to match. The recommendation above was written before this
   measurement and its "measure and match" reasoning no longer
   applies as stated. Whether instar matches qemu or imposes a
   documented limit of its own is the operator's decision, still
   open.

   **Resolved 2026-11-26: a documented limit of instar's own, at
   `MAX_EXTENTS` extents -- 64, which is 128 GiB.** Phase 5's survey
   found the choice already foreclosed by phase 3, which landed after
   this question was written: `shared::MAX_CHAIN_EXTENTS = 64` caps
   the guest's extent table, and `layout_descriptor_extents` refuses a
   descriptor declaring more rather than reading part of the image. So
   matching qemu would mean writing images instar's own reader
   refuses, leaving the differential fuzzer blind above the cap --
   which is the reverse of question 2's reason for doing the read side
   first. Phase 4 had reached the same conclusion from the emitter's
   side and documented it there: a caller that wants readable output
   must bound `extent_count` at `MAX_EXTENTS`. Phase 5 refuses above
   it before opening any file, naming the limit, the extent count the
   size needs, and the size.

6. **Is flat create host-only, like monolithicFlat?**
   *Recommendation: yes,* and it should land *before* the ABI work.
   A flat multi-extent image is N sparse files of known length plus a
   text descriptor -- no format emission, nothing the guest is needed
   for. `PLAN-bat-population.md` already established host-only
   monolithicFlat create. That makes phase 5 a cheap, user-visible
   delivery that does not depend on phases 6 to 8, and it de-risks the
   descriptor emitter and the path rules by exercising them first.

   **Resolved by adoption in phase 5**, as recommended. Its survey
   found the seam already where this answer assumed: `run_create`
   returns early into `run_create_vmdk_flat` before any VM is
   launched, and the VMM already links the `vmdk` crate and calls its
   descriptor builder directly. Host-only was not a choice phase 5 had
   to make, which is why it carries no ABI change and lands before the
   rotation phases.

## Execution

<!-- shared-block: plan-push-audit-phase v5 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits the accumulated diff of every phase in the plan
  against the default branch, not the diff of the last phase alone.
  Auditing one phase at a time would miss what the phases did to
  each other -- the duplicated helper that only exists once phases
  three and six have both landed, the doc page that phase two made
  wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

The phase order is chosen so that the cheap, user-visible delivery
(phase 5, host-only flat create) lands before the ABI change, and so
that rotation is proved on the read path (phase 3), where a mistake
cannot corrupt an output, before the write path depends on it.

A phase's row reaches `Complete` only once its merge commit is known,
which is after the pull request lands, so a phase whose own plan file
reads `Complete` sits here as `In progress` until then. The two are not
in disagreement: the phase file records whether the work is finished,
this table whether it is merged.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Pin and measure qemu's output | [PLAN-multi-extent-vmdk-phase-01-pin.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-01-pin/) | Complete | 34832d47 |
| 2. Fixtures and baselines | [PLAN-multi-extent-vmdk-phase-02-fixtures.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-02-fixtures/) | Complete | 2e8a3022; shakenfist/instar-testdata 9649f3333f..cfa419d591 |
| 3. Read side: lift the extent ceiling | [PLAN-multi-extent-vmdk-phase-03-read-ceiling.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-03-read-ceiling/) | Complete | 64e6fbc6 |
| 4. Multi-extent descriptor emitter | [PLAN-multi-extent-vmdk-phase-04-descriptor.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-04-descriptor/) | Complete | 3aa85cc5 |
| 5. Host-only flat create | [PLAN-multi-extent-vmdk-phase-05-flat-create.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-05-flat-create/) | Complete | 31e8391c |
| 6. ABI: the output extent table | [PLAN-multi-extent-vmdk-phase-06-abi.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-06-abi/) | Complete | 2709e7e7 |
| 7. Guest-side output extent resolution | [PLAN-multi-extent-vmdk-phase-07-core.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-07-core/) | Complete | b675416a |
| 8. VMM: extent lifecycle and safety | [PLAN-multi-extent-vmdk-phase-08-vmm.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-08-vmm/) | Complete | 12ec80d5 |
| 9. Streaming grain tables | [PLAN-multi-extent-vmdk-phase-09-grain-tables.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-09-grain-tables/) | Complete | 05455088 |
| 10. Sparse create | [PLAN-multi-extent-vmdk-phase-10-sparse-create.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-10-sparse-create/) | Complete | 05484d88 |
| 11. convert -O vmdk multi-extent | [PLAN-multi-extent-vmdk-phase-11-convert.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-11-convert/) | Complete | 16abd783 |
| 12. measure | [PLAN-multi-extent-vmdk-phase-12-measure.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-12-measure/) | Complete | 455e2e3f |
| 13. check and resize | [PLAN-multi-extent-vmdk-phase-13-check-resize.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-13-check-resize/) | Complete | b17bbcd9 |
| 14. Baselines across the version matrix | [PLAN-multi-extent-vmdk-phase-14-baselines.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-14-baselines/) | Complete | 3d74551a |
| 15. Integration tests | [PLAN-multi-extent-vmdk-phase-15-integration.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-15-integration/) | Complete | d4dab571 |
| 16. Fuzzing | [PLAN-multi-extent-vmdk-phase-16-fuzz.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-16-fuzz/) | Complete | 81f2c81f |
| 17. Documentation | [PLAN-multi-extent-vmdk-phase-17-docs.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-17-docs/) | Complete | 428af293 |
| 18. Push audit | [PLAN-multi-extent-vmdk-phase-18-push-audit.md](/components/instar/plans/PLAN-multi-extent-vmdk-phase-18-push-audit/) | Complete | a38501e7 |

### Phase intents

Each phase gets its own plan file before it is implemented; these are
the one-paragraph intents the phase plans expand.

**1. Pin and measure qemu's output.** Establish the oracle before
writing anything. Phase 1's survey corrected this section: the
cross-version sweep already exists, built by
`PLAN-bat-population-phase-01-pin.md` -- `tools/sweep-qemu-create.py`,
`tests/helpers/qemu_pins.py`, `tests/golden/qemu-create-pins.json` and
`tests/test_qemu_create_pins.py`, over the 80 static builds in
`instar-testdata/qemu-img-binaries/x86_64/<version>/qemu-img` -- and
this phase extends it rather than starting one. It also adds the VMDK
structural parser that phases 10, 11 and 16 depend on, and makes the
pinned descriptor able to prove an extent naming scheme and ordering,
which it cannot today. Measure, per version: descriptor bytes for both
subformats; extent naming; per-extent sector counts for sizes that are
and are not multiples of 2 GiB; the `ddb.*` values and how geometry is
derived; the maximum extent count and the refusal past it; behaviour
when a target extent already exists; and whether any of this moved
between versions. Record every answer as a measurement with the version
that produced it. **Nothing in later phases may assert a qemu-img
behaviour this phase did not measure** -- sub-agents have asserted
plausible-but-wrong qemu-img capabilities repeatedly in this
repository, and the preallocation leaf in `PLAN-bat-population.md`
turned on exactly this kind of check.

**2. Fixtures and baselines.** Add `twoGbMaxExtentSparse` fixtures to
`instar-testdata` with their manifest entries, and a test-time
generator for `twoGbMaxExtentFlat`. Phase 2's survey corrected this
section in three ways. An image past the current 15-extent ceiling
already exists -- `osboxes-vmdk-split-sparse`, a real VMware
Workstation image of 26 extents with full baselines -- but its extents
are 8304640 sectors (3.96 GiB) each under a
`createType="twoGbMaxExtentSparse"` descriptor, so it covers the
device-slot ceiling and not qemu's geometry, and it is kept as a
real-world foil rather than replaced. A split-flat fixture cannot be
stored at all: its extents are full-length sparse files and git-LFS
stores holes as bytes, measured at 22,548,578,304 bytes apparent for
the 11-extent case against 3,473,408 for the sparse one, which is why
`scripts/create-vmdk-flat-testdata.sh` already creates a split-flat
image and deletes its extents. And the pin's structural oracle is
sparse-only by design, so the `vmdk-multi-flat-*` cases record a null
structure and that is not a gap. Remember that repository takes direct
commits to `main`, never a merge request, and that it is git-LFS
backed. Generate baselines with `--no-commit` and validate the derived
profile directories rather than trusting them; they have twice been
silently wrong while the raw baselines were fine. A fixture that
carries `skip_qemu_img` gets no baselines at all, which is how the
existing multi-extent fixtures came to have none. The phase also fixes
the `info` divergences on multi-file VMDK that the operator pulled
forward from phase 3: the two its survey found, and a third the
80-build `children[]` sweep turned up while the phase ran.

**3. Read side: lift the extent ceiling.** Implement rotation on the
input path and remove the 15-extent limit for multi-extent sources, and
add `twoGbMaxExtentSparse` as a readable input. Read each extent's
declared sector count rather than inferring 2 GiB from the create type:
phase 2 measured the one real-world split-sparse image in the corpus
declaring 3.96 GiB extents under `twoGbMaxExtentSparse`. The `info`
divergences on multi-file VMDK -- the top-level `actual-size` reporting
the descriptor's allocation where qemu reports the sum over the
descriptor and every extent, `children[]` coming back in the opposite
order, and the version gate the array bypassed -- were first deferred
to this phase and then pulled back into phase 2 by the operator,
together with the
single-file substitution in `tests/helpers/comparators.py` that masked
the first of them. So this phase inherits a VMM that sums extent
allocations on the non-chain `info` paths only: phase 3's survey found
the chain walk still reporting the descriptor's own apparent length at
`src/vmm/src/main.rs:3809`, filed as
[#927](https://github.com/shakenfist/instar/issues/927) and pulled into
phase 3. That survey also replaced this paragraph's mechanism: the read
path concatenates a descriptor's extents into one device host-side and
hands the guest an extent table, rather than rotating a device slot,
because there is no guest-to-host request channel for a rebind to use
(open question 1 records the change). A mistake here fails a read, not
an image. Includes the four over-deep-chain guards at
`src/vmm/src/main.rs:6719`, `:13573`, `:14405` and `:15462` -- the
`:15088` this section used to cite is now sector-size validation -- and
`DeviceSet::add_device`'s panic, which should become unreachable by
construction rather than by a caller remembering to check.

**4. Multi-extent descriptor emitter.** One `no_std`, panic-free
emitter in the crates that writes a multi-extent descriptor from a
geometry, used by both create and convert, carrying the `ddb.*`
decision from open question 3. Files the retrofit issue for the
existing subformats.

**5. Host-only flat create.** `create -f vmdk -o
subformat=twoGbMaxExtentFlat`, written entirely on the host: N sparse
extent files of the measured lengths plus the descriptor. No ABI
change, no guest involvement. Carries the path-derivation rules from
open question 4 and the extent-count refusal from question 5.

**6. ABI: the output extent table.** This intent was rewritten when
phase 6 was planned, because the operator resolved the write path to
host-side routing rather than rotation on 2026-12-02 (open question 1's
second amendment). The phase adds an `OutputConfig` structure on its
own guest page at `0xF4000`, out of the guard gap below the virtqueue
region, describing the extents of a multi-extent output the way phase
3's extent table describes a multi-extent input -- with one field
deliberately different, a *reserved* length rather than a measured
one, because an output extent's file does not exist yet. One appended
`CallTable` entry hands the guest a pointer to it, which bumps
`CallTable::VERSION` to 21: that version is checked for exact equality
by `validate_call_table!`, so the bump is not bookkeeping and every
operation must be rebuilt. **There is no serial `DeviceConfig`
extension** -- the intent used to name one, and host-side routing keeps
the output at a single device, so no `output1`..`outputN` names are
needed. Re-measure core's `.bss`-inclusive extent with
`scripts/check-binary-sizes.sh` as part of the phase's definition of
done, and expect it *unchanged*: the page is read in place through a
returned pointer and core gains no static.

**7. The guest side of a multi-extent output.** Rewritten with phase
6's, and renamed when phase 7 was planned: this intent and the
Execution row both said "Core", and phase 7's survey found core holds
no extent walker at all. On the input side `src/core/` has only a
pointer thunk (`ct_get_chain_config`, and phase 6's
`ct_get_output_config`) and the walker lives in the qcow2 crate, so
the output-side resolver goes in `src/shared/` beside
`OutputConfig::extent_of` and core is not edited. The row also still
said "rotation", which open question 1's second amendment abandoned.
What an operation sees: reading the output extent table, resolving a
virtual offset to the extent that owns it and to that extent's base in
the device's address space, bounds, and what happens when the table is
absent or unsound. Phase 7's survey found half of that already
shipped -- `extent_of` resolves by *device* offset -- so the phase adds
the virtual-offset sibling and a test that the two agree. It also
found the soundness predicate cannot check the table against the
device, because it is a pure function on the struct, so the gate
phase 7 adds makes that comparison against `get_output_capacity`.
Guest operations are `no_std` and panic-free; an unsound table is an
error code, never a fault -- which phase 7's survey found is a property
held by review and checked arithmetic, since nothing lints against
indexing or arithmetic and a guest panic is a halt rather than a code.

**8. VMM: extent lifecycle and safety.** Rewritten with phase 6's, and
again when phase 8 was planned. The host side: `write_concatenated`,
the mirror of the `read_concatenated` phase 3 shipped, which
`BackingStore` refuses today by explicit design rather than by
omission; a read-write concatenated constructor, since
`open_concatenated` refuses a writable request outright; computing
each extent's reserved length and writing the `OutputConfig` page,
which phase 6 specified and no host code writes yet; refusing rather
than clamping a write that would run past an extent's reserved run;
the path rules; refusing pre-existing derived targets as phase 5 does;
and cleanup when an operation fails part-way so a failure never leaves
a descriptor pointing at a half-written set.

Phase 8's survey found none of the write side shipped, and three
things this intent had wrong. Flushing every extent is already done --
`sync()` iterates members against exactly this day -- so it is a test
rather than work. Phase 5's derived-path refusal is a private function
in a host-only module that no guest-driven path reaches, so phase 8
makes it reusable rather than writing it. And the cleanup sentence
above names a policy convert does not have: convert deliberately keeps
a partially written output and removes only an empty one, where create
removes what it created, so phase 8 decides the multi-extent policy
per operation rather than assuming one. Host-side routing shrinks this
phase's blast radius relative to rotation -- there is no mid-operation
rebind that can fail between extents -- but it does not remove it.
The phase lands with no consumer, because phases 10 and 11 are its
first callers, so its verification is host-level and its own.

**9. Streaming grain tables.** The per-extent metadata emitter. A
sparse extent reserves four regions before any grain data -- a
redundant grain directory, that directory's grain tables, the primary
grain directory, and its grain tables -- and this phase works out
where each one sits. In the shape `vhdx::fill_fixed_bat` established
for the VHDX BAT: computed per index, streamed through one bounded
buffer, never held in memory. The cluster-size and geometry matrix
matters here -- a fixed staging buffer that only ever saw one geometry
is exactly the defect `stage_refblocks` had, staging a whole qcow2
refcount table into a fixed 64 KiB buffer and so refusing every larger
cluster (fixed in `165b94c3`), and the matrix is what found it.

Planned 2026-12-10. Nothing of this phase had shipped, which phases 6,
7 and 8 each confirm by naming geometry out of their own scope. The
survey left four of this section's claims standing and corrected the
rest in the text above; what the corrections measured is below.

*The four regions, measured.* From
`tests/golden/qemu-create-pins.json`, qemu's `twoGbMaxExtentSparse`
writes a **redundant** grain directory and its grain tables, then the
primary directory and its grain tables, before any data: `flags` is 3
-- valid-newline together with use-redundant-GD -- in every pinned
case. `vmdk::build_sparse_header` wrote `rgd_offset` 0 and set only
`FLAG_VALID_NEW_LINE`, so the redundant copy was a capability the
crate did not have; it now takes that offset as a parameter, which
every caller still passes as zero.

*The geometry is one formula and it is version-independent.* Each
region's position is a pure function of the extent's capacity, the
grain size and the entries per grain table, and the arithmetic
reproduces every pinned extent exactly: the redundant directory at
sector 21, its grain tables immediately after, the primary directory
after those, its grain tables after that, and the data rounded up to
the next grain boundary. It is **identical across all 80 pinned qemu
versions from 6.0.0 to 10.2.0**, and the grain is 128 sectors in every
one of them, so there is no version boundary to find here -- which is
worth stating, because this plan has had to measure version boundaries
elsewhere rather than infer them.

*Every grain table a create writes is zero, so the streaming is of a
zero region.* Nothing is allocated when an image is created, so every
grain table entry is `GTE_UNALLOCATED`. Only the two directories are
computed per index, and at the default geometry each holds 256 bytes
of entries in a whole 512-byte sector. What is actually large is the
grain table region: on a 2 GiB extent, 128 KiB per copy at the default
64 KiB grain, and 2.00 MiB per copy at the 4 KiB grain floor, where
the metadata comes to 4.02 MiB in all -- which **fits** inside the
guest's 8 MiB scratch limit with room to spare, so there is no
over-scratch case to refuse. And it is all zeros. So the
bounded-buffer discipline the section
asks for is right, but it is protecting against writing a
multi-megabyte zero region, not against holding a computed table in
memory. `plan_vmdk` allocates no grain tables at all today
(`src/crates/create/src/lib.rs`, "all zero entries -- no GTs allocated
yet"), so this is new work rather than a rewrite.

*The `PLAN-bat-population.md` shape fits the create path and not
convert's.* `vhdx::fill_fixed_bat` is real and is the right precedent:
a pure per-index fill into a caller-supplied buffer, in a `no_std`
crate, with every error decided before a byte is written, driven by a
guest loop through a bounded slot. But convert's existing single-extent
sparse writer places each grain table where the data happened to land,
so its entries are not functions of their index at all. Whether phase
11 reuses this phase's emitter or keeps that data-driven writer is
phase 11's decision, and this section should not be read as having made
it.

*instar's `monolithicSparse` output does diverge, and it is not this
phase's to fix.* There is no pinned structure for `monolithicSparse`
-- phase 1 pinned the flat and the multi-extent sparse cases only --
so this phase measured the single-extent subformat directly, on all 80
static builds. qemu writes `flags` 3, a redundant grain directory at
sector 21 and zero-filled grain tables for both copies; instar writes
`flags` 1, no redundant directory and no grain tables at all, so its
lone directory points at tables that were never allocated and its
`overhead` reserves no room for them. Filed as **#1082**, with the
missing `monolithicSparse` structure pin as **#1081** so the fix has
an oracle to land against. Changing shipped single-extent output is
not a multi-extent change, so it stays an issue; `docs/quirks.md`
records the divergence a user can hit today in the meantime.

**10. Sparse create.** `create -f vmdk -o
subformat=twoGbMaxExtentSparse` through the guest, on phases 6 to 9. It
is the first caller of every piece those four phases built, and it is
where the signature decisions they deferred land (#1069, #1036, #1035).

Planned 2026-12-12. Nothing of this phase's scope had shipped: there is
no multi-extent sparse writer anywhere in `src/`, `tests/`, `tools/`,
`scripts/` or the fuzz sources. The survey corrected five citations
elsewhere in this plan -- they are listed in the phase file and applied
above -- and established four things this one-sentence intent hides.

*Only part of it goes through the guest.* The host lays the extents
out, opens them as one concatenated store, publishes the extent table,
and writes the descriptor last through the token-gated door phase 8
built. The guest writes each extent's sparse header and its two grain
directories, and nothing else. `create` is also forced to a 512-byte
output sector (`validate_create_args`,
`src/vmm/src/main.rs:26346-26350`), so the device sector and the VMDK
sector are the same size on this path and the 65536 reasoning that
appears elsewhere in this plan is convert's.

*The refusal is four refusals, and two further places would silently
write the wrong image.* Subformat 3 is refused by the `-o` parser, the
clap `value_parser`, `validate_create_args` and `plan_vmdk`; and both
`vmdk_opts_from` (`src/operations/create/src/main.rs:482-485`) and
`run_create_nonraw` (`src/vmm/src/main.rs:25007-25010`) map an
unrecognised subformat number to `monolithicSparse` through a `_ =>`
arm. Lifting the refusals without closing those would produce a
`monolithicSparse` image reporting success.

*The guest does not write the grain tables.* Every grain table entry a
create writes is zero, and `open_concatenated_rw` already `set_len`s
each extent to its full reserved run
(`src/vmm/src/backing.rs:508`), so every byte reads as zero before the
guest starts. `finish_extents` then trims each extent to
`overhead_sectors * 512`, which is exactly the length every pinned
version writes. So the bounded streaming phase 9's section asked for is
not work this phase needs. The survey expected this to cost an
allocation difference from qemu, as phase 5's flat extents do, and step
10a measured that it costs none: qemu's own grain table regions are
holes in qemu's own output, reported as such by both `filefrag -v` and
`SEEK_DATA`/`SEEK_HOLE`, so a three-region write reproduces qemu's
extents byte for byte and block for block -- 12288 bytes allocated per
2 GiB extent on either side. The phase file argued the trade at length
before measuring it; that argument is retired there to a pointer at the
measurement.

*A single `MetadataPlan` cannot describe a split image.* It holds 96
writes (`src/crates/create/src/lib.rs:145`) and describes one file; 64
extents at three writes each is 192. So a per-extent planner entry
point is forced by the return type, and `plan_vmdk` keeps refusing the
subformat -- phase 9's definition-of-done item 12 stays true after this
phase.

**11. convert -O vmdk multi-extent.** Both subformats as convert
targets. Phase 11's survey corrected this section, which said only
that: the two subformats are not one piece of work, and reading the row
as undifferentiated hides which half is cheap. `twoGbMaxExtentFlat`
needs no guest change at all, because convert's `monolithicFlat` path
already writes a VMDK by overriding the target format to Raw and
letting the host write the descriptor afterwards -- so it is host-only,
the same shape as phase 5. `twoGbMaxExtentSparse` needs a guest writer
that does not exist in any reusable form: convert's existing sparse
writer places grain tables *after* the data at the offsets the data
left, which is the reverse of the order qemu reserves them in, so
parity needs a new per-extent writer rather than an adaptation. The
refusal to lift is a single allowlist arm, not create's four, but the
guest's `ImageFormat::Vmdk4` arm runs the monolithicSparse writer
unconditionally, so lifting the host refusal alone would write a
monolithicSparse body into the first extent file and exit 0. Convert's
output device also defaults to a 65536-byte sector where create forces
512; that is survivable without forcing the sector size, because
qemu-img has no grain-size option for VMDK and so every extent it
writes has a metadata region that is a whole number of 65536-byte
sectors. The phase also settles #1067, the orphan-extent policy, since
it is what makes orphans reachable.

**12. measure.** `measure -O vmdk -o subformat=twoGbMaxExtent*`.
Phase 12's survey corrected this intent at source. It said "against the
phase 1 baselines", and there are none: **qemu-img cannot measure VMDK
as a target** at any version, measured at 6.0.0, 10.0.7 and 10.2.0 and
on the host's 10.0.13, all answering `Block driver 'vmdk' does not
support size measurement` for `-O vmdk`. Phase 14 measured the other
half and found this sentence had been too broad: qemu-img measures a
VMDK *source* without complaint, `measure -f vmdk` on a split
descriptor answering `required size: 5368709120` at 6.0.0, 10.2.0 and
on the host. That is the oracle #1110 needs. Phase 12 was target-side
work, so its own conclusion stands unchanged. The pins hold no measure
data at all, and the `measure`
key in the pin helper selects which file to `stat` for the
preallocation cases rather than running `qemu-img measure`. So this
phase is not parity work: its oracle is instar's own `create` and
`convert` output, which phases 10 and 11 proved byte-identical to
qemu-img, used as a self-consistency check. The intent also pointed at
the wrong hazard. #845's 81 baseline-less fixtures are *source*
fixtures measured to raw and qcow2 targets; this phase adds *target*
subformats, which have no baseline directory to join, so that warning
belongs to phase 14, where new fixtures arrive. What the intent omitted
is the one thing here that can report a wrong answer with exit 0: the
guest maps any unrecognised subformat number to `monolithicSparse`
through a `_ =>` arm, phase 10's shape exactly, and `create` already
assigns the two split numbers on the same config byte. Measure's three
host refusals are also a chain rather than three gates, because the
`-o` override is applied after the `--subformat` match, so they have to
widen together.

**13. check and resize.** `check` over instar's own multi-extent
output, and a decision on `resize`. Phase 13's survey corrected this
intent at source on every claim it made. `check` does not refuse these
subformats: it accepts them and, for `twoGbMaxExtentSparse`, walks only
the *first* extent, so a corrupt `gdOffset` or a truncation in a later
extent is reported clean at exit 0 where `qemu-img check` refuses the
image at exit 1 -- measured both ways. That false clean, not a refusal,
is the defect. `qemu-img check` **does** support both split
subformats, so this half is parity work, unlike phase 12; `qemu-img
resize` supports **no** VMDK subformat at any pinned version, so the
resize half has no oracle at all, which is what decides it. The resize
refusal is also not per-subformat: one host site refuses every VMDK
descriptor, `monolithicFlat` included, and the guest never sees a
descriptor, so it is not the chain of refusals measure's was. `#822` is
closed and its flat fix held, but its class -- documentation promising
validation that does not happen -- is live again in
`docs/check.md`'s sparse-led paragraph, and `docs/resize.md` names a
refusal code no descriptor reaches and gives a plumbing reason phases 3
and 6 retired. The phase needs no ABI change: `ChainExtent` already
publishes each extent's `device_offset`, `file_length`, `virtual_span`
and kind, so the walk and the length check are a loop and a comparison
over data the guest already holds.

**14. Baselines across the version matrix.** Phase 14's survey
falsified both halves of this intent as work still to do, and corrected
it here. The baselines exist: the survey found 80 versions and 55 cases (the pin now holds 57), of
which twenty are split-relevant, each with exactly two version groups at
the `ddb.toolsVersion` boundary, and `instar-testdata` carries `check`,
`map`, `measure` and `qemu-img` baselines at all 80 versions for the
five split fixtures. The distro matrix is covered too: the merge-queue
selection runs the whole suite less six named VHD tests, so the split
VMDK tests run on all seven distros, and
`test_host_qemu_img_matches_nearest_pin` compares each distro's own
qemu-img with the nearest pinned build on every leg -- and `vmdk` is
not among the drivers RHEL's `qemu-kvm` omits, so this phase gains no
new capability probe. What is left is validation rather than
generation. Seventy-six of the eighty pinned version groups are
re-read by nothing, because `tools/sweep-qemu-create.py --check` is
invoked by no workflow, no `tools/ci` script and no `Makefile` target;
the full check passes and costs about 104 seconds, so the phase wires it into
continuous integration. The one case genuinely absent is #1081's
`monolithicSparse` structure case, which this phase adds, giving
#1082's fix the oracle it has been waiting for.

**15. Integration tests.** Phase 15's survey falsified both halves of
this intent and corrected them at source. It said "Python integration
coverage for every new surface, including the structural comparator".
The comparator has existed since phase 1, added as `3194a688`:
`tests/helpers/vmdk_structure.py` is 590 lines, parses the descriptor
and every extent's VMDK4 header, and is already a differential oracle,
because `tests/helpers/qemu_pins.py` builds every sparse pin's
`structure` through it and `tools/sweep-qemu-create.py` compares those
structures across all 80 pinned builds. The surfaces are covered too,
across eleven test modules: create and convert for both subformats
against the pins and against live `qemu-img`, measure target-side,
check with damaged-input cases, the resize refusal, info, and the
read-side extent concatenation including the 26-extent real-world
image. So this phase is gap-closing rather than coverage-writing. The
gaps are narrow: `compare` is asserted on one fixture and
`vmdk-multi-flat` has none; no test reads a multi-gigabyte split-*flat*
image as a source, the only existing-image flat read being 1.5 MiB; the
host-side `map` and `measure` refusals of a descriptor source are
asserted nowhere, and `TestMapBaselineSource` reaches the split
fixtures and then discards them under its own "instar returned
non-zero" skip, so the suite looks like it covers `map` on them and
does not; and the self-consistency rules phases 10 and 11 wrote live in
those suites rather than in the parser, so no other caller gets them.
Wiring the parser into `scripts/differential-fuzz.py` stays phase 16's.
Phase 16's survey qualified the claim made here that it is the half of
phase 1's step 1b the commit subject dropped: phase 1's own
out-of-scope list already assigned the fuzz comparison arm to phase 16,
so only the planned commit subject ever promised the fuzzer, and the
arm was never phase 1's to drop.
The subunit attachment trap is real -- an attachment over 4 MiB kills a
stestr worker and the run still exits 0 -- but this intent's advice to
check "Ran: N" is superseded by `tools/ci/check-stestr-run.sh`, which
catches a lost worker, a failing `subTest`, a short run and an
all-skipped run as well, and which continuous integration already
calls.

**16. Fuzzing.** Coverage targets for the emitter and the descriptor
parser, and differential-fuzz arms for both subformats with a
structural comparator -- `qemu-img info` cannot tell a correct extent
split from a wrong one, the same reason phase 11 of
`PLAN-bat-population.md` needed a VHDX structural comparator. Make sure
the new options are actually drawn: an option the picker never draws is
not coverage. Phase 16's survey corrected this section. The emitter
already has a coverage target and three fifths of its VMDK draws reach
nothing: `fuzz_create_emitters` draws all five subformats while
`plan_vmdk` returns `InvalidSubformat` for `MonolithicFlat` and both
split kinds on its first match arm, and the target ignores every error
by design -- #664's shape, in a target nobody had reason to doubt. The
emitter this phase must cover is `vmdk::split_layout` and
`vmdk::build_split_descriptor`, which no target reaches, and the
descriptor parser is `parse_descriptor_extents` and `parse_extent_line`,
which no target reaches either; `fuzz_vmdk_header` covers the older
`parse_descriptor` instead. On the differential side the warning about
drawn options is the exact state of things rather than a caution:
`scripts/differential-fuzz.py` does not import `helpers.vmdk_structure`
at all, and its vmdk create arm draws three non-split subformats at
sizes capped at 256 MiB, so it could not produce a split image even by
accident. The comparator compares against the pin phase 14 populated,
as the VHDX one does, rather than against live qemu, because every
known VMDK divergence is already filed and refiling them nightly is
#838. The drawn-option guard the last sentence asks for exists for
VHDX, in a file CI runs by directory discovery, and one of its two
tests asserts that no non-VHDX target carries a structural shape -- so
it fails the moment this phase's vmdk draw carries one, which makes it
part of the work and not a tidy-up.

**17. Documentation.** `docs/create.md`, `docs/convert.md`,
`docs/measure.md`, `docs/resize.md`, `docs/check.md`,
`docs/format-internals.md`, `docs/vmdk/vmdk-format.md`, the CHANGELOG,
and `ARCHITECTURE.md` -- the last only because rotation changes the
shape of the device model, which is exactly what that file is for.
Documents the `ddb.*` inconsistency from open question 3 explicitly.
Phase 17's survey corrected this section. There is no CHANGELOG to
update: the repository keeps none, and a pre-commit hook refuses one.
Rotation was never built, and phase 6 already wrote the concatenated
output device into `ARCHITECTURE.md`. Phases 3 to 16 documented their
own work as they landed, so `create.md`, `measure.md`, `resize.md` and
`check.md` are complete, and the `ddb.*` section already exists in
`docs/create.md`. What the phase does is correct nine statements that
later phases made false, fix the `ddb.*` section's claim that only
`create` writes the block, point three pages at that section, link
three open issues, and tidy `ARCHITECTURE.md`'s output-extent
paragraph.

**18. Push audit.** Per the shared block above.

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

### Planning effort

The ABI and routing phases (3, 6, 7, 8) turn on design decisions at
the guest/host boundary and are planned at high effort. They were the
"rotation phases" until the 2026-12-02 amendment abandoned rotation.
The effort level is unchanged, because what they decide at that
boundary is. Phase 1 is
high effort because everything downstream rests on its measurements.
Phases 4, 5, 10, 11 and 12 follow patterns already established by
`PLAN-bat-population.md` and [`PLAN-create.md`](https://github.com/shakenfist/instar/blob/b250894a9053e2296baf7de37c28b73e96b62502/docs/plans/PLAN-create.md) and can be planned at
medium -- phase 4 because phase 1 pinned every byte it emits and the
crate already holds three emitters like it. Phases 14, 15 and 17 are
mechanical.

### Verification that is not optional

* **Cite or measure.** No phase asserts a qemu-img behaviour without
  either a measurement in this plan or a citation to qemu source. The
  management session re-runs a sample of any sub-agent's measurements.
* **Never trust a single green run.** The integration suite is
  zero-fail on healthy testdata, but a `test_convert` cluster on this
  host reporting "Content mismatch at offset 0" or "convert operation
  failed" is 16-worker contention, not a regression; replay at low
  concurrency with `--select` before attributing it.
* **Run the consumer suites.** A change to a crate can alter
  non-gated behaviour in the operations that link it; crate tests
  alone are not enough.
* **Re-measure the binary sizes.** `scripts/check-binary-sizes.sh` is
  part of the definition of done for every phase that touches guest
  code. This item used to say phases 6 and 7 change core's `.bss`;
  that was always in tension with the phase 6 intent above, and phase
  6 measured the figure unchanged (RW program header `FileSiz 0xa0`,
  `MemSiz 0x6f0` on both develop and its branch, with 64 bytes of
  `.text` growth for the thunk). It was corrected when phase 7 was
  planned. Expect core's figure *unchanged* in both phases and treat a
  movement as a defect to investigate rather than as the phase
  working: the script is `.bss`-inclusive, and core `.bss` growth
  silently corrupting a loaded operation is the defect class that
  twice moved `OPERATION_LOAD_ADDR`.
* **Mutation-check the guards.** Where a phase adds a test that is
  meant to prove a refusal or a bound, prove the test would notice its
  absence.

## Administration and logistics

### Success criteria

1. `instar create -f vmdk -o subformat=twoGbMaxExtentSparse` and
   `...=twoGbMaxExtentFlat` produce images byte-identical to
   qemu-img's for every measured geometry instar accepts, or divergent
   only where a divergence is documented and justified. Open question
   5's resolution bounds that at 64 extents (128 GiB); above it instar
   refuses where qemu writes.
2. `instar convert -O vmdk --subformat twoGbMaxExtent*` likewise.
3. `instar measure` reports what qemu-img reports for both subformats.
4. instar reads a `twoGbMaxExtent*` image with more than 15 extents,
   and reads `twoGbMaxExtentSparse` sources at all.
5. The size at which instar refuses a multi-extent image is its own
   documented limit, not qemu-img's -- phase 1 measured that qemu has
   no ceiling, and open question 5 resolves to 64 extents (128 GiB)
   because that is what the guest's extent table can read back. The
   message names the limit and the size that reached it, and the
   refusal leaves nothing behind. This criterion previously asserted a
   match with qemu-img; that rested on the `%03d`-implies-999 premise
   phase 1 disproved, and was corrected when phase 5 was planned.
6. A failure part-way through writing a multi-extent image never
   leaves a descriptor pointing at a set of extents that does not
   match it.
7. The differential fuzzer compares multi-extent output structurally,
   not just through `qemu-img info`, and the new options are drawn.
8. `make test` and the integration suite are zero-fail, with "Ran: N"
   checked rather than the exit code trusted.

### Documentation index maintenance

This plan is registered in `docs/plans/index.md` and `docs/plans/order.yml`
when it is created, and its status there is kept in step with the
Status line above.

### Future work

Filled in as the plan runs. Already known:

* [#964](https://github.com/shakenfist/instar/issues/964), retrofitting
  `ddb.*` onto `monolithicSparse`, `streamOptimized` and
  `monolithicFlat` descriptors (open question 3), which churns every
  existing VMDK baseline and wants its own differential-fuzz exposure.
  Filed by phase 4, which resolved open question 3 by writing the block
  on the new subformats only. qemu writes it for `monolithicFlat` too,
  so this is a live divergence rather than only an internal
  inconsistency, and until it lands instar's VMDK subformats disagree
  with each other.

* [#965](https://github.com/shakenfist/instar/issues/965), five VMDK
  descriptor builders across the `vmdk` and `create` crates, one of
  them re-implementing another because the first hard-codes
  `parentCID` and has no hook for a parent filename, and carrying a
  second copy of the decimal formatter. The master plan's phase 4
  intent assumed there was one; the survey found four, and phase 4
  added the fifth rather than unifying them, which would have touched
  every VMDK instar writes.

* [#966](https://github.com/shakenfist/instar/issues/966), the
  descriptor builders' `snprintf` interface -- return the length
  needed, copy only what fits -- which is not idiomatic Rust and
  leaves a caller that does not measure first writing a silently
  truncated descriptor. Unreachable while every descriptor was a
  fixed length; reachable from phase 4, because a split descriptor's
  length grows with its extent count. Raised at phase 4's back brief,
  where the operator kept the contract for now and asked for this
  issue.

* [#985](https://github.com/shakenfist/instar/issues/985),
  `create -f raw` unlinking its output on a late failure whether or not
  that run created it -- the same defect class phase 5 fixed for the
  flat VMDK writers, left in raw. Reproducible in one command on ext4
  (`ftruncate` past the 16 TiB file-size maximum), so it is not a race
  or a corner of a full filesystem. Found by phase 5's review and filed
  rather than folded in, because raw is outside this plan's scope and
  the fix wants its own tests: this is the class that was pinned as
  intended behaviour by two green tests before phase 5 inverted them.

* [#986](https://github.com/shakenfist/instar/issues/986), two
  follow-ups on `VmdkCreatedFiles` raised in phase 5's review and
  deferred there: opening derived extents with `O_EXCL` so the
  "this run created it" flag is true by construction rather than by a
  preceding stat, and moving the single-extent writer to
  `terminal_safe_path` so the `render` closure that exists only to keep
  the two writers' quoting apart can go. Neither is a defect; the
  closure should not outlive the deferral that created it.

* [#1035](https://github.com/shakenfist/instar/issues/1035), the output
  config gate `verify_output_config` signalling an unsound table only by
  returning `None` plus a `debug_print` message, with no per-operation
  `ERROR_*` code and no host-side rendering. Deferred by phase 7
  because no operation consumed the table. **Closed by phase 10**,
  which added `CreateResult::ERROR_OUTPUT_CONFIG_UNSOUND = 16` -- the
  next free code, the set being append-only -- its host mirror
  constant, a `create_error_detail` arm and a host test that asserts
  the rendered wording. Two choices a later reader should not have to
  re-derive. The rendered line deliberately does *not* reuse the
  gate's `debug_print` wording, which the issue asked for: those five
  messages are what `--verbose` prints for a developer, and the
  rendered line is the one sentence a user reads, so it says instead
  that the fault is instar's and that no size or option they passed
  explains it. And the code's first producer is not the gate but
  `CreateError::InvalidExtentLayout`, added in the same phase, because
  the alternative mapped an unaligned extent base onto
  `InvalidVirtualSize`, whose detail sends the user to vary the one
  thing not at fault.

* [#1036](https://github.com/shakenfist/instar/issues/1036),
  `extents_are_sound` relating an output extent's `virtual_span` to its
  `reserved_length` by no rule, deliberately, so a table can satisfy
  every rule while describing a flat extent whose reserved run is too
  short for its data. `locate_virtual` refuses such a byte at the point
  of use, so this is an open edge rather than a live defect. Only a
  newtype over the two `u64`s would catch a mix-up mechanically.
  Deferred by phase 7. Phase 9 added a geometry that makes the honest
  rule expressible: a run must hold its span plus its metadata, and the
  host already reserves on that rule. **Phase 10 gave the rule a home
  and left the issue open for the newtype**, which is still the only
  mechanical fix: `virtual_span` and `reserved_length` are two bare
  `u64`s, distinguished only by position, and nothing stops a caller
  passing them the wrong way round. The rule is now
  `OutputExtent::run_holds`, a method in `src/shared` taking the
  metadata length from the caller that computed the geometry, because
  that crate has no dependencies and cannot compute a VMDK one and
  putting one format's arithmetic in the generic gate would make every
  future operation's gate depend on vmdk. It is a method rather than a
  clause of `extents_are_sound` for a second reason the mutation pass
  found: the predicate had first been written inline in the create
  operation, where replacing it with `true` left all seventeen
  integration tests passing, since the host reserves on the same rule
  and `src/operations/create` is in neither workspace clippy nor
  `make test-rust`. Moving it put it somewhere a test can reach it; the
  guest's call stays unreachable from the command line on purpose, as
  defence against a host that disagrees with itself.

* Extending phase 4's pin-literal guard,
  `tools/ci/check-vmdk-split-pins.py`, to the VHDX literals in
  `src/crates/create/tests/round_trip.rs`. Those are copied from the
  same pin file by hand for the same reason -- the Rust workspace has
  no JSON parser -- and nothing checks that copy either. The guard is
  about thirty lines of Python per literal family and would have
  caught a drifted VHDX expectation as readily as a VMDK one.
* `twoGbMaxExtent*` as a backing file or in a backing chain, excluded
  from scope above.
* `instar map` on flat sources, which is refused today for all flat
  sources and is wider than this plan.
* Making `tests/helpers/vmdk_structure.py` check an image against
  itself, rather than only against another image. It never compares an
  extent line's declared sector count with the sparse header's capacity
  or with a flat extent's file length, so an image whose descriptor and
  extents disagree parses cleanly and is caught only if the image it is
  compared against happens to be right. Raised in review on
  [#921](https://github.com/shakenfist/instar/pull/921) and left to the
  phases that use the parser as an oracle (10, 11 and 16), because what
  counts as internally consistent is a property of the writer those
  phases build, and a refusal added now would be guessing at it.
  Phases 10 and 11 then defined that property, but test-locally rather
  than in the helper -- `geometry_of` in
  `tests/test_create_vmdk_split_sparse.py:244` and
  `assert_the_geometry_is_the_header_it_wrote` in
  `tests/test_convert_vmdk_split_sparse.py:312` -- so the guessing
  objection has expired while the gap in the parser has not, and
  phase 15 hoists those rules into it. The same entry covers two
  neighbours raised in the same review: a start offset is carried
  through on any extent kind although only `FLAT` lines are supposed
  to have one, and a `ZERO` extent that carries a filename is opened
  and measured as though it held data. No writer produces either, so
  each is a rule about malformed input rather than a defect against
  anything that exists.
* Three VMDK fixtures, `vmdk-multi-extent`, `vmdk-flat-parent` and
  `vmdk-flat-with-parent`, carry `skip_qemu_img` for no recoverable
  reason. Measured with qemu-img 10.2.0, it opens all three
  successfully (rc=0; `vmdk-multi-extent` reports 2 GiB without opening
  its absent extents). Only `vmdk-twogb-flat` is genuinely refused
  (rc=1, "Could not open ... vmdk-twogb-flat-f001.vmdk: No such file or
  directory"). `git log -S` puts each flag in the commit that created
  its fixture with no explanation, so the original reason is
  unrecoverable, and the flag costs those three images every qemu
  baseline they could have.
* `info --ignore-quirks` has no test coverage anywhere in the suite; no
  test file mentions it. This work changed its behaviour for a
  multi-file VMDK (it now sums the extents' apparent lengths rather than
  printing the descriptor's length on every line), and nothing would
  have caught that being wrong.
* `tests/test_convert.py`'s `_test_vhd_convert` asserts `cmp_rc == 0`
  and reports any other value as "differs from qemu-img", but 4 is
  `COMPARE_EXIT_READ_ERROR` (`src/vmm/src/main.rs`), not the exit code
  for a content difference, and the helper discards compare's stderr. A
  load-induced read error therefore reads as a parity failure with an
  empty message, which has cost real debugging time.
* The human-format path of `tests/helpers/comparators.py` treats every
  `disk size:` line after the first `Child node '` line as belonging to
  a child. That is correct for one image's output and wrong for the
  concatenated text of several, which `info --chain` human output would
  be. No baseline comparison feeds it such text today, so this is latent
  rather than live.
* A VMDK descriptor's extents are capped at `MAX_CHAIN_EXTENTS` (64,
  set by phase 3), which is 128 GiB at qemu's 2 GiB default. qemu has no
  equivalent limit. **This entry used to say the bound was the
  4096-byte config page. Phase 6's survey measured that and it is
  false:** `size_of::<ChainConfig>()` is 2904 bytes, asserted at
  `src/shared/src/lib.rs:9300` (with the const assert at
  `:5759-5762`), and a `ChainExtent` is 32, so the page
  has 1192 bytes of slack -- about 37 more entries, or roughly 101
  extents in total. 64 is a chosen number, not a measured ceiling.
  Phase 3's own back brief has the conservative version of the same
  arithmetic, that the region has to move "above roughly 128". Lifting
  the cap past about 101 means moving the config region; lifting it to
  anything below that is changing a constant, two array bounds and
  whatever the extra 2 KiB of guest page costs.
* An extent line with a non-zero start offset is refused
  (`src/vmm/src/chain.rs:967`). qemu's split subformats give each extent
  its own file at offset 0, so nothing this plan writes or reads needs
  it; a monolithic multi-extent descriptor that packs extents into one
  file at offsets would still be refused.

* A typed VMDK subformat, in place of the bare `u8` that round-trips
  through the fuzz-override path and lands on an `unreachable!` arm at
  `src/vmm/src/main.rs:24891`, in `apply_create_overrides`. The arm is
  not reachable today -- the
  `-o` parsers produce 0, 1, 2 and 4, and 3
  (`twoGbMaxExtentSparse`) is refused before it gets there -- so this
  is maintainability rather than a live panic. Phase 5's own plan calls
  the structural fix "one source of truth for the number-to-name
  mapping", and its review round 1 declined removing the arm on the
  grounds that the fix is a typed subformat; neither recorded the
  follow-up anywhere outside that phase's prose, which is why it is
  written down here. Filed as #1026.

* [#1066](https://github.com/shakenfist/instar/issues/1066), the guest's
  `extents_are_sound` holding an output's extent runs to 512 bytes
  while the output device's sector size can be larger. 65536 is
  convert's `--output-sector-size` default and not create's, which
  `validate_create_args` forces to 512
  (`src/vmm/src/main.rs:26346-26350`), so the gap is reachable from
  convert and not from the sparse create. The host
  now rounds every run to the device's sector size and refuses a table
  that is not, so no table the host writes reaches the gap, but the
  guest-side predicate would still approve a run of whole 512-byte
  sectors that is not whole device sectors, leaving a device sector no
  write can reach. It was left because closing it host-side made the
  gap unreachable, not because it is expensive. **Closed by phase 10**,
  in the gate rather than the predicate: `extents_are_sound` takes
  `&self` and cannot see the device's sector size, but
  `verify_output_config` already takes the call table and already read
  `get_output_sector_size` there for its capacity check, so the
  stricter rule went in beside it with no ABI change and no version
  bump -- `CallTable::VERSION` is unchanged. A device reporting a
  sector size of zero is refused by the same comparison, since no
  non-zero run is a multiple of zero. It is unreachable from `create`,
  which forces 512, so two unit tests with a mock call table -- one
  reporting a 65536-byte sector against a run of whole 512-byte
  sectors, one reporting a sector size of zero -- are the whole of what
  exercises it, and three mutation cases guard them. It was folded
  into phase 10 because the gate was being edited for #1035 anyway and
  the rule is two comparisons.

* [#1067](https://github.com/shakenfist/instar/issues/1067), a failed
  `convert` to a multi-extent output can leave orphaned extent files,
  because convert deliberately keeps a partially written output for
  qemu-img parity. The descriptor is written last and only once every
  extent is finalised, so what is left is files rather than an image
  and nothing reads them, but they remain. Whether convert should
  remove them is a user-visible parity question that needs its own
  measurement against qemu-img.

* [#1069](https://github.com/shakenfist/instar/issues/1069), nothing
  ties a multi-extent store's member runs to the extent table
  published for the same output. The reserved lengths the store opens
  with, the spans `open_vmdk_split_extents` derives from its own
  `virtual_size` argument (`src/vmm/src/vmdk_create.rs:312-320`), the
  table `layout_output_extents` produced, and the capacity
  and sector size the device is built with are three unrelated
  arguments, so a caller that computes the lengths twice gets a store
  whose boundaries differ from the table the guest resolves against.
  Phase 8 pairs the two for one layout in
  `test_concatenated_rw_boundaries_match_the_published_table`, which
  catches a disagreement in the data it uses but not one a caller
  introduces. Raised in phase 8's review and deferred there because the
  phase had no caller at all, so it was a signature decision rather
  than a live defect. **Closed by phase 10**, at the start of it, while
  phase 10 was the first caller and before phases 11 to 13 could
  compile against the old shape. `layout_output_extents` now returns
  one `OutputExtentTable` carrying the extents, the device capacity and
  the sector size; its fields are private, laying a request list out is
  the only way to get one outside the module's own tests, and its
  `members` method is the only thing that pairs the runs with the files
  that hold them. The page writer and the split opener take the table.
  Two departures from the plan's wording were kept.
  `output_device_capacity` was deleted rather than re-signed, a free
  function taking the table and returning its own field being a no-op
  wrapper, so the capacity is computed once at layout off the running
  offset the loop already checks for overflow. And the split opener
  still cuts the image with `vmdk::split_layout` rather than assembling
  a `SplitLayout` itself, because that type has one constructor
  precisely so two callers cannot derive the cut differently -- the
  same invariant -- so the table feeds the virtual size in and the cut
  is then verified against it, extent count and per-extent span, before
  anything is opened. A test-only constructor exists because every
  refusal the page writer and the store constructor make is now
  unreachable from a laid-out table.

* **The output extent layout and the `OutputConfig` page writer live in
  `main.rs`.** `OutputExtentRequest`, `layout_output_extents`,
  `output_device_capacity` and `write_output_config` were added to a
  file that is already the largest in the VMM, and phase 8's first
  review round judged that splitting them into a module of their own is
  "worth doing as its own change" rather than inside a phase whose
  diff was already host-wide. It was recorded in that phase's plan and
  nowhere else, which is how it came to be written down here: phase 9's
  completion check found it had no landing place. It is tidying rather
  than a defect, and `tools/source-size-baseline` is the thing that
  will eventually force it.

* **A failed guest `FLUSH` is not sticky on a concatenated store.**
  `BackingStore::sync` takes `&self`, so it cannot record a failure in
  the `ConcatWrites` state the way a failed write does, which means a
  flush that fails mid-run does not withhold the finalisation token
  that `finish_extents` issues. Phase 8 measured this rather than
  assuming it, and judged changing `sync`'s signature out of the step's
  scope while the path had no caller. **Phase 10's survey found it
  unreachable rather than undecided:** no call-table entry flushes the
  output device at all -- the output side is `write_output_sector`,
  `read_output_sector`, `get_output_capacity`, `get_output_sector_size`
  and `get_output_config` (`src/shared/src/lib.rs:1190-1429`), and the
  only flush entry is `fsync_input` (`:1354`) -- so no guest operation
  can fail an output flush. The virtio device does answer a guest
  `FLUSH` with `IOERR` through `sync()`
  (`src/vmm/src/virtio/block.rs:500-505`), and `finish_extents` runs
  its own `sync` after the trim and poisons the store if it fails
  (`src/vmm/src/backing.rs:1012-1015`), which is the one sync that
  gates the finalisation token. This becomes a live question only if an
  output flush entry is ever added, at which point `sync` taking
  `&self` is the thing to revisit. Recorded here because phase 8's plan
  was its only home.

* [#1082](https://github.com/shakenfist/instar/issues/1082),
  `monolithicSparse` output differs from qemu-img. Measured on all 80
  pinned builds while phase 9 settled the sparse geometry: qemu writes
  `flags` 3, a redundant grain directory at sector 21 and zero-filled
  grain tables for both copies, where instar writes `flags` 1, no
  redundant directory and no grain tables at all, so its single
  directory points at tables that were never allocated and its overhead
  reserves no room for them. The header builder can express a redundant
  directory from phase 9 onward and the geometry computes every offset,
  so the fix is small, but it changes output instar has already written
  and so needs its own change with its own baseline regeneration and a
  decision about opening existing images. instar's side of the
  comparison is read from source rather than from a run.

* [#1081](https://github.com/shakenfist/instar/issues/1081), the qemu
  create pin set has no `monolithicSparse` structure case, so nothing in
  continuous integration can compare that subformat's header, directory
  placement or overhead against qemu-img at all. Worth landing before
  #1082, so that fix has an oracle. Phase 14 closes it.

* **`create -q --output json` still prints JSON for the multi-file VMDK
  subformats.** `run_create_nonraw` and `run_create_raw` both wrap
  their success rendering in `if !args.quiet`, so `-q --output json`
  prints nothing at all for qcow2, vpc, vhdx, monolithicSparse,
  streamOptimized and raw. The three writers in
  `src/vmm/src/vmdk_create.rs` -- monolithicFlat, twoGbMaxExtentFlat and
  twoGbMaxExtentSparse -- call `render_create_success` unconditionally,
  and that function emits JSON regardless of `-q` by its own documented
  design, so those three print the object where their siblings print
  nothing. Measured on the branch: `create -f vmdk -o
  subformat=twoGbMaxExtentSparse -q --output json` emits the whole
  object. Pre-existing, inherited from phase 5's flat writer and not
  introduced by phase 10, which is why it is recorded here rather than
  fixed inside the phase. Which behaviour is right is the actual
  question -- the suppression in `run_create_nonraw` contradicts
  `render_create_success`'s own doc comment, which says JSON is always
  emitted so scripts can rely on it -- so this wants a decision about
  `-q` with `--output json` across every target, and then one rule, not
  a patch to the vmdk writers.

### Bugs fixed during this work

Filled in as the plan runs.

* [#934](https://github.com/shakenfist/instar/issues/934), a VMDK with
  more extents than the 16 device slots cannot be read -- the read-side
  ceiling measured in the Situation, filed when phase 3 was planned.
  Phase 3 fixed it by making a descriptor's extents cost one slot
  between them instead of one each. The issue also recorded a trap for
  whoever changes the slot count: the virtqueue-region assert
  hard-coded its own `16` rather than deriving it from
  `MAX_CHAIN_DEVICES`, so raising the constant did not trip it. Phase 3
  removed that trap as well -- the assert now derives the bound, and
  setting `MAX_CHAIN_DEVICES` to 17 fails the build.

* [#922](https://github.com/shakenfist/instar/issues/922), `info`
  reports the wrong allocation and child order for a multi-file VMDK.
  Three divergences, all on a VMDK whose descriptor resolves to
  separate extent files, `monolithicFlat` as much as the
  `twoGbMaxExtent*` split subformats:
  * The top-level allocation figure was the descriptor's own block count
    alone, where qemu-img reports the sum over the descriptor and every
    extent; `vmdk-multi-flat` read 4096 bytes against qemu's 1576960.
  * The human-format rendering printed the descriptor's allocation on
    every per-extent child line, instead of that extent's own.
  * `children[]` was emitted in descriptor order and unconditionally,
    bypassing the version gate, so `--qemu-version 7.2` produced an
    array that no qemu build before 8.0.0 emits. qemu walks the extents
    from last to first, keeping each index, descriptor afterwards.

  All three are fixed on the phase 2 branch, together with the test
  helper that was masking the first one.

* Eight issues this plan's phases filed and left open, which the push
  audit found were cited in the Execution table's prose or in a phase
  plan but were absent from this section, as
  `PUSH-AUDIT.md`'s plan-file check requires:
  [#927](https://github.com/shakenfist/instar/issues/927),
  `info --chain` reporting a VMDK descriptor's allocation without its
  extents, filed from phase 2's review;
  [#948](https://github.com/shakenfist/instar/issues/948), host-side
  VMDK extent header reads happening for every operation rather than
  only `info`, from phase 3's review;
  [#973](https://github.com/shakenfist/instar/issues/973), five copies
  of the testdata-root resolution under `tests/`, from phase 4;
  [#1028](https://github.com/shakenfist/instar/issues/1028), ten
  hand-written stub call tables with one outside the workspace, raised
  by the automated review of phase 6's pull request;
  [#1110](https://github.com/shakenfist/instar/issues/1110), `measure`
  refusing VMDK descriptor sources that `info`, `check`, `compare` and
  `convert` read, from phase 12;
  [#1115](https://github.com/shakenfist/instar/issues/1115), `info`
  describing a split VMDK whose sparse extent is truncated where both
  `qemu-img` and `instar check` refuse it, from phase 13;
  [#1119](https://github.com/shakenfist/instar/issues/1119), `check`
  not saying which extent of a split VMDK holds the errors, phase 13's
  finding filed during phase 14; and
  [#1134](https://github.com/shakenfist/instar/issues/1134), no fuzz
  target reaching `plan_vmdk_sparse_extent`, from phase 16's review.

### Back brief

Before implementation begins, the implementing session restates this
plan's mission, the resolved open questions, and the phase it is
starting, in its own words, and the operator confirms. Questions 1 and
2, which change the shape of the whole plan, were resolved on
2026-11-16; questions 3 to 6 remain open, and phase 1's plan file names
which of them its measurements settle.
