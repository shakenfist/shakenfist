# Multi-extent VMDK phase 6: the output extent ABI

## Status: In progress

## Planning effort

High, as the master plan's *Planning effort* section requires for
phases 3, 6, 7 and 8: this phase decides the shape of a structure
that phases 7 to 11 compile against, at the guest/host boundary,
where a field whose meaning the two sides read differently is a
silent misparse rather than a failure.

The master plan sets no separate review effort for this phase.

## Scope

In scope:

* A shared `#[repr(C)]` structure describing the extents of a
  **multi-extent output**, with its own guest page, magic and
  version, and the accessors a guest reader needs.
* A soundness predicate over that structure, in the shape of
  `ChainConfig::extents_are_sound`, so a host and guest that
  disagree about the layout produce a refusal rather than a write
  into the wrong extent file.
* The guest page itself: a new address in the memory map, out of the
  48 KiB guard gap below the virtqueue region, with the compile-time
  assert that keeps it there.
* One appended `CallTable` entry that hands the guest a pointer to
  that page, and the `CallTable::VERSION` bump that goes with it.
* Core's thunk for that entry.
* Unit tests, including a round trip through a page-sized byte
  buffer, and mutation coverage of every soundness rule.

Out of scope, and each is somebody else's phase:

* **The host-side writer.** Opening N extent files read-write,
  computing each extent's reserved length, writing the page and
  `fsync`ing the set is phase 8. This phase ships the structure the
  writer fills, not the writer.
* **The write path through `BackingStore`.** `write_concatenated`,
  the mirror of `read_concatenated`, is phase 8.
* **Any guest consumer.** What a sparse writer does with the table
  is phases 9 and 10; what convert does with it is phase 11.
* **The reserved-length *values*.** How long a fully-allocated 2 GiB
  sparse extent can get is geometry, and geometry is phase 9. This
  phase fixes only that the host states a reserved length per
  extent and that the guest can read it.
* **Rotation, in any form.** See decision 1.
* **Any change to the serial `DeviceConfig` protocol.** See
  decision 6; this is a departure from the master plan's phase 6
  intent, corrected at source.
* **Raising any of the three independent `16`s** (`MAX_CHAIN_DEPTH`,
  `MAX_INPUT_DEVICES`, `MAX_CHAIN_DEVICES`). Phase 3 declined it and
  filed [#934](https://github.com/shakenfist/instar/issues/934);
  host-side routing is what makes it unnecessary.

## What the survey found

The survey read develop at `5e085a1c` on 2026-12-02. Every line
number below is from that commit. The master plan's *What the code
does today* was written against `24b629cb` and its line numbers have
all moved; the ones this phase depends on are corrected in the
master plan as part of this phase's planning commit, and the
corrections are recorded here so a later reader does not redo them.

### The master plan's premise for this phase was wrong in the operator's favour

The master plan says, in open question 1's 2026-11-19 amendment,
that "this architecture has no guest-to-host request channel". For
rebind-shaped requests that is true. As a statement about the
architecture it is not:

* Every guest `out 0x3f8` is a `KVM_EXIT_IO` on the vCPU thread,
  decoded inline by the VMM while the vCPU stays stopped. The guest
  already sends framed protobuf `GuestMessage`s this way, and the
  host already acts on some of them synchronously inside the run
  loop — convert reads a failed `Complete` at
  `src/vmm/src/main.rs:18313`, resize harvests a `ResizeResult` at
  `:11875`, info captures an `InfoResult` at `:4113`.
* The guest already makes an in-band request for a host action over
  virtio: `VIRTIO_BLK_T_FLUSH` runs `backing.sync()` at
  `src/vmm/src/virtio/block.rs:500`, and `ct_fsync_input`
  (`src/core/src/main.rs:808`) exposes it.

So rotation was buildable. What the survey also found is that it is
the more expensive of two buildable options, and that the cheaper
one has a shipped precedent:

* **There are no spare device slots, for either design.** The
  virtqueue region is exactly full:
  `VQ_BASE_START + MAX_CHAIN_DEVICES * 0x10000 == DMA_POOL_BASE`,
  asserted at `src/shared/src/lib.rs:676`. Every additional output
  device costs an input slot.
* **A rebind would be new control flow in 17 places.** The VMM has
  seventeen copies of the same vCPU run loop, one per operation,
  with no shared dispatch — their `VcpuExit::Hlt` arms are at
  `src/vmm/src/main.rs:4110`, `:8740`, `:11853`, `:12837`, `:13249`,
  `:13703`, `:14108`, `:14693`, `:15104`, `:15683`, `:16555`,
  `:18308`, `:19997`, `:20422`, `:21147`, `:21606` and `:22999`.
  Nothing uses either channel to rebind a device, so every part of
  it would be new.
* **The guest has no timeout on a virtio wait** (the loop in
  `src/core/src/virtio.rs`), so a host reaction that never completes
  hangs the guest rather than failing it.
* **The read-side mirror ships and is tested.**
  `BackingStore::open_concatenated` is at `src/vmm/src/backing.rs:138`
  and `read_concatenated` at `:319`. The write side is refused *by
  explicit design*, not by omission: `open_concatenated` rejects
  `read_only == false` at `:139-144` and `write_at` returns
  `InvalidInput` for `Storage::Concatenated` at `:363-370`, with the
  reason recorded as "a write silently landing in the wrong file is
  worse than a device that will not open". `sync()` already iterates
  members at `:411-420`, with the comment that it "keeps this honest
  if a write path is ever added". The tests that pin the refusal are
  `test_concatenated_refuses_writable` (`:862`) and
  `test_concatenated_write_rejected` (`:878`).
* **A 128 GiB output device addresses correctly.** The virtio
  capacity register's high half is served at
  `src/vmm/src/virtio/block.rs:226` and the guest reads both halves
  at `src/core/src/virtio.rs:193`. Phase 3 already drives a
  concatenated *input* past 4 GiB, so this is exercised rather than
  assumed.

The operator resolved the write path on 2026-12-02 on this evidence.
Open question 1 carries a second amendment recording it.

### There is room in the memory map, and the master plan's reason for 64 is wrong

The guest data pages are documented at `src/shared/src/lib.rs:570-577`:
call table `0xF0000`, operation config `0xF1000`, chain config
`0xF2000`, VMM params `0xF3000`, and then **`[0xF4000, 0x100000)` is
a 48 KiB guard gap** below `VQ_BASE_START`. The assert that holds it
is `VMM_PARAMS_ADDR + 0x1000 <= VQ_BASE_START` at `:665-669`. A new
4 KiB page at `0xF4000` leaves 44 KiB of gap.

That matters because the obvious alternative does not fit. The
master plan's Future work says the 64-extent cap "is the 4096-byte
config page". It is not:

* `size_of::<ChainConfig>() == 2904`, asserted at
  `src/shared/src/lib.rs:8422`, and `size_of::<ChainExtent>() == 32`.
* 4096 − 2904 = 1192 bytes of slack, about 37 more entries. The
  page would take roughly 101 extents, not 64.

So 64 is a chosen number, and `MAX_CHAIN_EXTENTS = 64`
(`src/shared/src/lib.rs:5319`) is a decision rather than a
measurement. Phase 3's own back brief says the region has to move
"above roughly 128", which is the conservative version of the same
arithmetic. The Future work entry is corrected at source by this
phase's planning commit. Nothing in this phase changes the cap —
decision 7 keeps it — but the reason recorded for it had to stop
being wrong before phase 6 reasoned from it.

### The call table has an exact-match version, so "append-only" buys less than it says

The appended entries each carry the comment, first on
`send_create_result` at `src/shared/src/lib.rs:1233-1237`:

> Appended at the end of CallTable so existing operation binaries do
> not need to recompile against shifted offsets to keep working.

That is true about offsets and misleading about binaries.
`CallTable` carries `magic` and `version` (`:1060`),
`CallTable::VERSION = 20` is at `:1716`, and every operation checks
it with `validate_call_table!` (`:6012`), which refuses on
`$ct.version != CallTable::VERSION` — an exact match, not a floor.
So any append makes every operation binary built against the old
version refuse to run. In practice core and every operation are
built together by `make instar`, so this costs nothing; but it means
the version bump is not optional bookkeeping, and the test
`call_table_version_is_twenty` (`src/shared/src/lib.rs:7932`) and the
doc comment at `:1708-1715` move with it.

The current end of the struct is `send_bench_result` at `:1387`,
closing at `:1388`. This phase's entry goes after it.

### The structure to mirror, and the one field that cannot mean the same thing

Phase 3's read-side table is the model, and it is a good one:

| Thing | Where |
|---|---|
| `ChainExtent`, 32 bytes, `device_offset` / `file_length` / `virtual_span` / `kind` / `_reserved` | `src/shared/src/lib.rs:5424-5446` |
| `KIND_FLAT = 1`, `KIND_SPARSE = 2`, zero refused | `:5449-5464` |
| `has_known_kind` | `:5473` |
| `ChainConfig::extents`, `extent_count` | `:5646-5668` |
| `ChainConfig::VERSION = 5`, with its history | `:5701` |
| `device_extents`, which returns an empty slice rather than panicking | `:5862` |
| `extents_are_sound`, the seven-rule predicate | `:5911` |
| The compile-time page assert | `:5675-5678` |
| Host writer `write_chain_device_entries` / `write_chain_config` | `src/vmm/src/main.rs:5200`, `:5741` |
| `layout_descriptor_extents`, which rounds each file length up to 512 | `:5056`, `:5120-5130` |
| The accessor pattern: `get_chain_config` returns a pointer, never a copy | `src/shared/src/lib.rs:1137`, `src/core/src/main.rs:468` |

One field cannot carry over. On the read side `device_offset` is the
running sum of the extents' `device_len`s — each file's **actual**
length, measured from a file that already exists and then rounded up
to a 512-byte sector (`:5120-5130`). So the read side already keeps
the measurement and the device-space run apart, under `file_length`
and `device_len`, and it is `file_length` that is written into the
guest's extent table (`:5356`). On the write side the extent files
do not exist yet and a sparse extent's final length is unknowable
before the guest has finished writing it: the header, grain
directory, grain tables and allocated grains all grow as data
arrives. The host must therefore assign each output extent a
**reserved** run of the device's address space, and the file ends up
as long as the guest's highest write into it. Decision 3 names the
field for that difference rather than reusing `file_length`.
`reserved_length` is a third name for the quantity `device_len`
already names on the read side, and its doc comment says so, because
the two are the same kind of thing — a run of the device — and differ
only in that one is derived from a measurement and the other is
chosen before there is anything to measure.

### Nothing of this phase has shipped already

The survey grepped `src/core`, `src/shared`, `src/vmm`,
`crates/guest-protocol` and the operations for `rotat`, `rebind`,
`output[0-9]`, `bind_output`, `advance_extent` and `output_extent`.
The only hits are an unrelated "rotates" comment about descriptor
slots (`src/core/src/virtio.rs:320`) and bit rotations in the format
crates. `CallTable` still ends at the bench entry and `DeviceConfig`
is unchanged.

The constants this phase must agree with are already one number in
two names, which is the pattern to follow:
`shared::MAX_CHAIN_EXTENTS = 64` (`src/shared/src/lib.rs:5319`) and
`vmdk::MAX_EXTENTS`, an alias of it at
`src/crates/vmdk/src/lib.rs:1876`, used by phase 5's refusal at
`src/vmm/src/vmdk_create.rs:237-244`.

### Everything else the phase intent claims is true

The device model is as described, with lines moved: `ManagedDevice`
and its `is_input` flag at `src/vmm/src/main.rs:703-710`, `DeviceSet`
at `:730`, `add_device` at `:757`, MMIO dispatch by address at
`:796-838`. Core's statics are exactly where the plan says —
`MAX_INPUT_DEVICES = 16` at `src/core/src/main.rs:49`,
`INPUT_DEVICES` at `:129`, `OUTPUT_DEVICE` at `:135`, device init
placing the output at index `active_count` and bounds-checking it at
`:213`. `read_config` is a name-matched protocol over a framed
protobuf sent once before the guest starts
(`src/core/src/serial.rs:112-170`), and the `.proto` would indeed not
need changing — but nothing needs to change there at all, which is
decision 6.

Two claims came back stale rather than wrong, and are corrected in
the master plan:

* `MAX_CHAIN_DEPTH = 16` is at `src/vmm/src/main.rs:425`, not `:412`,
  and is still a bare literal rather than an alias of
  `MAX_CHAIN_DEVICES`.
* `add_device`'s panic survives, as
  `assert!(devices.len() < MAX_CHAIN_DEPTH)` at `:758-761`. Phase 3
  made *extents* unable to reach it — a descriptor and its extents
  are one device, and `ChainImage::data_devices` returns nothing for
  a descriptor — but it is still guarded by callers' pre-checks
  rather than by construction, which the phase 3 intent said it
  should become. Host-side output routing does not make it worse:
  the output is still one device, added at
  `output_idx = input_device_count` (`:18198`, `:18219`).

The master plan's claim that core sits at "68 KiB of its 128 KiB
budget (53%)" is stale. The figure moved to 70 KB / 128 KB (55%)
during phase 3, which recorded it both before and after. That is
recorded here rather than treated as a measurement of this phase's
baseline: there is no build in the primary tree, the survey's figure
came from a borrowed worktree whose ELF and `.bin` may be from
different builds, and step 6c re-measures properly.

## Decisions

**1. The write path routes host-side. There is no rotation.**

One output device whose address space is the concatenation of N
extent files; the host routes each write to the file whose reserved
run contains it, refusing one that would span two; the guest is told
the boundaries through a published table so it can lay
each sparse extent's own header, grain directory and grain tables at
that extent's base. This is phase 3's mechanism, applied to writes.

Resolved by the operator on 2026-12-02, on the survey evidence
above, which reverses open question 1's 2026-11-16 answer *for the
write path only* — the amendment of 2026-11-19 had already left that
open "for phases 6 to 8". The reasons, in order of weight: the
read-side mirror already ships and is tested, so the new code is one
function and its layout rule rather than a control-flow channel;
rotation's channel would be new in all seventeen run loops; and the
failure mode rotation introduces — a partial image the guest cannot
see, with a guest that hangs rather than fails if the host reaction
stalls — is avoided rather than mitigated.

What is given up, honestly: the host no longer closes and `fsync`s
each extent at a known point as the guest advances, so a multi-extent
output is durable only at the end, like every other instar output
today. Phase 8 still owns the cleanup blast radius; it just owns a
smaller one.

**2. The output extent table is its own structure on its own page,
not a widened `ChainConfig`.**

`OutputConfig` at a new `OUTPUT_CONFIG_ADDR = 0xF4000`, with its own
magic and its own `VERSION` starting at 1.

Three reasons. `ChainConfig` has 1192 bytes of slack, about 37
entries, and this phase needs 64 — so widening it means moving the
config region, which is the thing phase 3's decision 4 declined.
`ChainConfig` describes the *input* chain, and its soundness rule is
written in terms of input devices: `extents_are_sound` keys each
slice off `is_data_device()` and `ImageFormat::VmdkDescriptor`
(`src/shared/src/lib.rs:5920-5930`), so an output's extents would be
a run of entries belonging to no device, and either the rule or the
entries would have to be bent. And the output's entries mean
something different (decision 3), which a shared array would hide.

The cost is a page out of the guard gap, 48 KiB down to 44 KiB. The
gap exists so that an overrun below `VQ_BASE_START` cannot reach the
virtqueues, and 44 KiB still gives that; the compile-time assert
moves to the new page so a further page fails the build.

**3. An output extent states a *reserved* length, not a file length.**

`OutputExtent` carries `device_offset`, `reserved_length`,
`virtual_span`, `kind` and `_reserved`, and `device_offset` is the
running sum of the `reserved_length`s. The field is deliberately not
called `file_length`, because the read side's field of that name is
a measurement of a file that exists and this one is a budget for a
file that does not.

This is the decision a reviewer is most likely to argue with, and
the argument against it is good: two 32-byte structures with four
fields in common, differing in one field's name and meaning, is
exactly the duplication that [#965](https://github.com/shakenfist/instar/issues/965)
was filed about for the descriptor builders. A single `ChainExtent`
used by both sides would be less code.

It is still the right call, because the thing the two fields have in
common is their width and nothing else. A reader who sees
`file_length` on the output side will reasonably believe the host
measured something, and will compute a descriptor's extent length,
or a total image size, from a number that is a ceiling. That is a
wrong-bytes-reported-as-success failure, which is the class phase 3's
decision 3 refused to leave open when it made `kind` explicit rather
than inferred. If the two structures later converge, they should
converge on a name that is honest about both — and that is a
refactor with a test suite behind it, not a naming shortcut taken
now. Each structure's doc comment names the other and says how its
own length field differs.

**4. A write past an extent's reserved length is refused, never
clamped or wrapped.**

`read_concatenated` zero-pads the gap between a member's declared
span and its readable length, which is right for reads: a short file
reads as zeros. The write mirror must not have an equivalent
kindness. A write that ran past extent *k*'s reserved run and landed
in extent *k+1*'s file would produce a descriptor pointing at a set
of files that all exist, all have plausible lengths, and hold the
wrong bytes — and `qemu-img info` would not notice, which is the
whole reason the master plan's phase 16 wants a structural
comparator.

Phase 6 writes the predicate that makes this checkable; phase 8
writes the enforcement in `write_concatenated`. The DoD requires a
test per rule here so that phase 8 inherits a guard it cannot
quietly satisfy.

**5. Phase 6 is additive and ABI-only, and it is wired end to end
even though nothing consumes it yet.**

The struct, the page, the accessor on the call table, core's thunk,
the version bumps, the asserts and the tests. No host writer, no
guest reader, no operation change.

An ABI with no consumer cannot be proved by using it, so it is
proved two other ways: a round trip through a page-sized byte buffer
in the crate's own tests, and mutation coverage of every soundness
rule. The thunk is what keeps the page live rather than dead — core
references `OUTPUT_CONFIG_ADDR` the same way `ct_get_chain_config`
references `CHAIN_CONFIG_ADDR` (`src/core/src/main.rs:468`), by
returning a pointer and never a copy, which is also why this phase
adds nothing to core's `.bss` (decision 8).

**6. No serial `DeviceConfig` change, and no new device names.**

The master plan's phase 6 intent names "the serial `DeviceConfig`
extension" as part of this phase. Host-side routing keeps the output
at one device, so `output1`..`outputN` is never needed:
`src/core/src/serial.rs:163` keeps matching the single `"output"`,
and `crates/guest-protocol/build.rs:25-26` keeps `max_len(17)` —
"16 chain inputs + 1 output" — unchanged.

This is worth stating as a decision rather than an omission because
the survey found a trap in the alternative: the host's builders use
`let _ = config.devices.push(..)`
(`crates/guest-protocol/src/lib.rs:1219`), so a push past the cap is
dropped silently. A design that added device names would have had to
fix that first. The master plan's phase 6 intent is corrected at
source.

**7. `MAX_OUTPUT_EXTENTS` is an alias of `MAX_CHAIN_EXTENTS`, not a
number of its own.**

Following phase 3's decision 9 and phase 5's `vmdk::MAX_EXTENTS`.
Output and input must agree, because the differential fuzzer has to
read back what instar writes, and open question 5 resolved the
writable ceiling to exactly the readable one for that reason. One
number in three names is already the house pattern; a second 64
would be a divergence waiting to happen.

**8. Core's `.bss` must not move, and the phase proves it.**

The master plan's phase 6 intent expects a `.bss` change and makes
`scripts/check-binary-sizes.sh` part of the DoD. Under this design
there should be no change at all: the page is at a fixed guest
address, read in place through a returned pointer, with no static
array anywhere in core. The DoD therefore asks for the figure before
and after and requires them *equal*, which is a stronger and more
falsifiable claim than "re-measured". A build that grows core's
`.bss` under this phase means a static crept in, and that is the
defect the whole `OPERATION_LOAD_ADDR` history is about.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | high | opus | none | **The shared structure and its soundness rule.** In `src/shared/src/lib.rs`, add `OutputExtent` and `OutputConfig`, mirroring `ChainExtent` (`:5424-5480`) and the extent half of `ChainConfig` (`:5646-5668`, `:5862`, `:5911`) closely enough that a reader of one recognises the other. `OutputExtent` is `#[repr(C)]`, `Clone, Copy, Default`, exactly 32 bytes: `device_offset: u64`, `reserved_length: u64`, `virtual_span: u64`, `kind: u32`, `_reserved: u32`, with `KIND_FLAT = 1` / `KIND_SPARSE = 2` / zero refused, `new()` and `has_known_kind()` copied in shape from `ChainExtent`. **The doc comment on `reserved_length` must say that it is a budget for a file that does not exist yet, name `ChainExtent::file_length` as the read-side field that is a measurement instead, and say why conflating them is a wrong-bytes-as-success failure** — see decision 3; this comment is the main deliverable of the field. `OutputConfig` is `#[repr(C)]`, `Clone, Copy`, with `magic: u32` (pick a four-byte ASCII constant in the house style of `ChainConfig::MAGIC = 0x4348414E` "CHAN" at `:1706`; `0x4F455854` "OEXT" is suggested), `version: u32` (`VERSION: u32 = 1`, with a doc comment in the shape of `ChainConfig::VERSION`'s history block at `:5683-5700` saying version 1 is the first), `extent_count: u32`, `_pad: u32` to keep the array 8-aligned, `extents: [OutputExtent; MAX_OUTPUT_EXTENTS]`, and `_reserved: [u8; 64]`. Add `pub const MAX_OUTPUT_EXTENTS: usize = MAX_CHAIN_EXTENTS;` as an **alias, not a second 64** (decision 7), following `vmdk::MAX_EXTENTS` at `src/crates/vmdk/src/lib.rs:1876`, and doc it as that. Add `OUTPUT_CONFIG_ADDR: usize = 0x000F4000` and `OUTPUT_CONFIG_MAX_SIZE: usize = 4096` beside the other data-page constants at `:578-618`, **and update the memory-map doc comment at `:570-577`** which currently says `[0xF4000, 0x100000)` is a 48 KiB guard gap: it becomes output config at `0xF4000` and a 44 KiB gap. Accessors: `extents()` returning `&self.extents[..(self.extent_count as usize).min(MAX_OUTPUT_EXTENTS)]` (clamped, so a caller indexing the result stays in bounds whatever the config says — copy the reasoning comment from `device_extents` at `:5855-5861`), and `extent_of(device_offset: u64) -> Option<(usize, &OutputExtent)>` returning the extent whose reserved run contains that offset. `extents_are_sound(&self) -> bool`, in the shape of `ChainConfig::extents_are_sound` (`:5911-5956`) but over one implicit device, enforcing exactly these rules, each stated in the doc comment as that function states its seven: `extent_count` is non-zero and fits the table; the first entry's `device_offset` is 0; every entry states a known kind; `device_offset` is the running sum of the preceding `reserved_length`s **exactly**, with no gap and no overlap (stricter than the read side's ascending-and-non-overlapping, because the host computes this layout and a gap means the two sides disagree); `reserved_length` is non-zero for every entry; no `device_offset + reserved_length` overflows; and the `virtual_span`s sum without overflowing. Use `checked_add` throughout as that function does. The crate is `no_std` and panic-free: no indexing that can panic, no `unwrap`. Add the compile-time assert beside the struct, copying the comment style of `:5670-5678`: `size_of::<OutputConfig>() <= OUTPUT_CONFIG_MAX_SIZE`. Also **move** the guard-gap assert at `:665-669` so it reads `OUTPUT_CONFIG_ADDR + 0x1000 <= VQ_BASE_START`, keeping its comment and extending it to say the gap is now 44 KiB. Unit tests: `size_of::<OutputExtent>() == 32`; a `MAX_OUTPUT_EXTENTS`-entry config fits the page; a round trip that writes a filled `OutputConfig` into a `[u8; OUTPUT_CONFIG_MAX_SIZE]` buffer via `write_unaligned`, reads it back through a raw pointer, and checks every accessor agrees — this is the only proof the ABI works, because nothing consumes it yet; `extent_of` at the first byte, the last byte and one past the end of each of three extents; `extents()` clamping when `extent_count` is `MAX_OUTPUT_EXTENTS + 1`; and **one named test per soundness rule, each rejecting a config that breaks only that rule** — step 6c mutation-checks these by name, so a test that rejects for two reasons at once is a defect. Commit subject: `Describe a multi-extent output to the guest.` |
| 6b | medium | sonnet | none | **The call-table entry and the version bump.** In `src/shared/src/lib.rs`, append one entry **after** `send_bench_result` (`:1387`), immediately before the struct closes at `:1388`: `pub get_output_config: unsafe extern "C" fn() -> ConfigResult`. Doc it following `get_chain_config` (`:1137`) and carry the appended-at-the-end back-compat comment that `send_create_result` (`:1233-1237`) and the entries after it carry — but **also say, in that doc comment, that the comment is about field offsets and not about binaries**: `validate_call_table!` (`:6012`) compares `version` for exact equality, so every operation must be rebuilt after a bump, and `make instar` is what does that. Bump `CallTable::VERSION` from 20 to 21 at `:1716` and extend its history doc at `:1708-1715` with `get_output_config` in the same style as the existing entries. Rename the test `call_table_version_is_twenty` (`:7932`) to `call_table_version_is_twenty_one`, update its assertion and extend its history comment. Then add core's thunk in `src/core/src/main.rs`: `ct_get_output_config`, placed beside `ct_get_chain_config` (`:468`) and written to match it exactly — check `magic == OutputConfig::MAGIC` and return `ConfigResult { ptr: OUTPUT_CONFIG_ADDR as *const u8, len: OUTPUT_CONFIG_MAX_SIZE }`, or the null/zero result when the magic does not match. **Return a pointer, never a copy**: core must gain no static for this, because a static is what moved `OPERATION_LOAD_ADDR` twice (see the history at `src/shared/src/lib.rs:621-639`) and decision 8 requires core's `.bss` figure to come out unchanged. Wire it into the table literal beside `get_chain_config: ct_get_chain_config` (`:289`). Do not add any guest consumer and do not touch `src/core/src/serial.rs`, `crates/guest-protocol/` or any operation: decisions 5 and 6. Verify with `make instar` and then by running one guest operation against a fixture (`instar info` on any safe image is enough) — it exercises `validate_call_table!` against the new version, which is the only thing that proves the bump did not strand the operations. Commit subject: `Hand the guest an output extent table.` |
| 6c | medium | sonnet | none | **Prove the guards and the sizes.** First, mutation-check 6a's soundness rules: extend `tools/mutate-differencing.sh` with one case per rule, following the existing cases' shape (a `rust_case`, a `--check-patterns` entry, and `EXPECTED_CASES` bumped to match) — drop the non-zero `extent_count` check; let the first `device_offset` be non-zero; accept a zero `kind`; let `device_offset` be merely ascending rather than exactly the running sum (this is the one that matters most, since it is the gap-and-overlap rule decision 4 rests on); accept a zero `reserved_length`; and replace a `checked_add` with a wrapping one. Each must be killed by a test 6a named, and the report must say which test caught each and that nothing was counted as killed by a skip. Run every mutant under `timeout`, and restore from a copy rather than with `git checkout` on a directory — a same-length mutant restored within the same second keeps running from a stale `.pyc` for Python, and for Rust the risk is a restore that silently did nothing, so `cmp` each file after restoring. Second, the size claims: run `scripts/check-binary-sizes.sh` on a clean `make instar` build **before** this phase's commits (build from `develop` in a scratch checkout, or use `git stash`) and again after, and record both in the execution notes. Core's `.bss`-inclusive figure must be **identical**, not merely under budget — decision 8. Third, prove the asserts bite: temporarily set `MAX_OUTPUT_EXTENTS` to 128 and confirm the build fails on the `OutputConfig` page assert; temporarily set `OUTPUT_CONFIG_ADDR` to `0xFF000` and confirm it fails on the guard-gap assert; restore both and `cmp`. Fourth, run `make test-rust` and `pre-commit run --all-files`, `git add`ing any new file first because `pre-commit run --all-files` skips untracked files and still reports all-Passed. **Do not run `make test-ci` or `make test-integration`** — they take this host down through sparse-image page-cache pressure (instar#996); this phase changes no Python-visible behaviour, so CI runs the suite. Commit subject: `Mutation-check the output extent guards.` |
| 6d | low | haiku | none | **Document the shape and file the deferred work.** Update `ARCHITECTURE.md`'s device-model section — the master plan's phase 17 owns the user-facing docs, but `ARCHITECTURE.md` is for the shape of the system and this phase changes it: say that an output may be a concatenation of extent files behind one device, that the boundaries are published to the guest through `OutputConfig` at `OUTPUT_CONFIG_ADDR`, and that this mirrors the read side phase 3 built. Two or three sentences and a pointer to `docs/vmdk/vmdk-extents.md`; do not turn it into a reference. In `docs/vmdk/vmdk-extents.md`, add a short section on the output side: one device, N files, the reserved-length rule, and that a write past an extent's reserved run is refused rather than clamped. Then file one GitHub issue, which is phase 5's dropped follow-up rather than this phase's: the VMDK subformat round-trips through the fuzz-override path as a bare `u8` with an `unreachable!` arm at `src/vmm/src/main.rs:22150`, and the structural fix is a typed subformat. Say in the issue that the arm is **not reachable today** — the `-o` parsers produce 0, 1, 2 and 4, and 3 (`twoGbMaxExtentSparse`) is refused before it gets there — so this is maintainability, not a live panic; that phase 5's review declined removing the arm and named the typed-subformat fix; and that phase 5's own plan calls the structural fix "one source of truth for the number-to-name mapping" at `docs/plans/PLAN-multi-extent-vmdk-phase-05-flat-create.md:603`. Then add the issue number to the master plan's Future work entry for it, which this phase's planning commit already wrote without a number. Do not create or edit a changelog file: this repository keeps none and the `no-changelog` hook refuses one wherever it is put. Commit subject: `Document the output extent shape.` |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| An ABI with no consumer is wrong in a way no test catches, and phases 7 to 11 all compile against it. | Two independent proofs rather than one: 6a's round trip through a page-sized buffer, and 6c's mutation coverage of every soundness rule. Plus the back-brief gate below, which puts the field semantics in front of the operator before any code is written — this is the cheap-to-propose, expensive-to-redo item of the phase. The management session reads the struct definition itself rather than the sub-agent's summary of it. |
| The version bump to 21 strands every operation binary, and the failure mode is a silent "bad version" with the op returning 0. | 6b's verification is not "it builds" but "a guest operation runs": `make instar` then `instar info` on a fixture, which exercises `validate_call_table!` against the new table. The management session re-runs that itself. |
| `reserved_length` is read as a measurement by a later phase, which is the exact failure decision 3 exists to prevent. | The field's doc comment is a named deliverable of step 6a, not a nicety, and it must name `ChainExtent::file_length` as the field it is not. The management session checks that comment exists and says that, and 6d's `docs/vmdk/vmdk-extents.md` section states the rule where a human will find it. |
| The new page shrinks the guard gap below the virtqueue region from 48 KiB to 44 KiB, and a later page shrinks it again without anyone noticing. | The guard-gap assert moves to the new page in 6a, and 6c proves it bites by moving the address until the build fails. **This mitigation was overstated when the plan was written and is corrected here:** the assert proves that the highest page *named in it* clears the virtqueue region, so it catches that page moving up, but it does not reserve the gap -- `0xFF000` satisfies it with no gap left. A page carved out of the gap is covered only once it is added to the assert, which is a convention held by review, not by the compiler. The comment beside the assert now says so rather than claiming the stronger guarantee. |
| Core gains a static for the new page and `.bss` grows, which is the defect class that twice moved `OPERATION_LOAD_ADDR` and once corrupted a loaded operation. | The thunk returns a pointer and never a copy, mirroring `ct_get_chain_config`. The DoD requires core's `.bss`-inclusive figure to be *identical* before and after, not merely under budget, and 6c measures both ends from clean builds. |
| The exact-tiling rule in `extents_are_sound` is stricter than the read side's, so a host layout that is merely valid is refused and phase 8 loosens the rule to make its writer pass. | The rule and its reason are decision 4, and the mutation case for it is called out in 6c as the one that matters most. A phase 8 that needs the rule loosened has found a design problem, not a test problem, and should say so in its own plan rather than edit this one. |
| `make instar` on a cold `src/target` dies as `GLIBC_2.34' not found`. | Build order: `make instar` before `make test-rust`, since they share a target dir with different container images. If it has already happened, only `make clean-instar` clears it. |

## Definition of done

Each item is falsifiable, and the result goes in the execution notes.

1. `OutputExtent` and `OutputConfig` exist in `src/shared/src/lib.rs`,
   and `core::mem::size_of::<OutputExtent>() == 32` is asserted by a
   test that fails if a field is added.
2. `OUTPUT_CONFIG_ADDR == 0x000F4000`, and the memory-map doc comment
   at the head of the data-page constants describes the page and a
   44 KiB guard gap — `grep -c '48 KiB guard gap' src/shared/src/lib.rs`
   returns 0.
3. `size_of::<OutputConfig>() <= OUTPUT_CONFIG_MAX_SIZE` is a
   compile-time assert, and setting `MAX_OUTPUT_EXTENTS` to 128 fails
   the build on it. Demonstrated, with the error quoted.
4. `OUTPUT_CONFIG_ADDR + 0x1000 <= VQ_BASE_START` is a compile-time
   assert, and setting `OUTPUT_CONFIG_ADDR` to `0x100000` fails the
   build on it. Demonstrated, with the error quoted.

   This item first named `0xFF000`, which was an arithmetic error
   found while the phase ran: `0xFF000 + 0x1000` is exactly
   `VQ_BASE_START`, so the assert holds there, with a zero-byte gap
   left. `0x100000` is the first address that fails. Corrected here
   rather than worked around, because the demonstration is the item.
5. `MAX_OUTPUT_EXTENTS` is written as an alias of
   `MAX_CHAIN_EXTENTS`; `grep -n '= 64' src/shared/src/lib.rs` shows
   one definition, not two.
6. `extents_are_sound` has one named test per rule, each rejecting a
   config that breaks only that rule, and `cargo test -p shared`
   runs them. The test names are listed in the execution notes.
7. Every one of 6c's mutation cases is killed by a named test, or is
   recorded as a `rust_survivor_case` with the reason stated at the
   case, and the report says which test caught which. No mutant is
   counted as killed by a skip, and no mutant is counted as killed by
   a timeout.

   The survivor clause was added while the phase ran, for one case.
   Dropping the zero half of rule 1 is not caught, because a count of
   zero leaves the extent slice empty and rule 2's catch-all refuses
   the table anyway. The check is kept regardless, so that rule 1
   does not depend on rule 2's ordering, which makes it a documented
   survivor rather than either a dead rule or a missing test.
8. `CallTable::VERSION == 21`, the version test asserts 21 by that
   name, and the history doc comment names `get_output_config`.
9. `make instar` builds, and `instar info` on a safe fixture succeeds
   — which proves `validate_call_table!` accepts the new table and
   the bump stranded nothing.
10. Core's `.bss`-inclusive figure from
    `scripts/check-binary-sizes.sh` is **identical** before and after
    the phase, both from clean builds. Both figures in the execution
    notes.

    To be read as the figure the script prints -- the KB extent and
    the percentage -- and not as the whole line. The `.bin=` byte
    count in the parentheses is expected to grow by the thunk's own
    code, which is `.text` and not `.bss`. What the item is for is
    proving no static crept in, so the execution notes also record
    core's RW program header, where `MemSiz - FileSiz` is `.bss`
    itself and must be byte-identical.
11. No new device name exists anywhere:
    `grep -rn 'output[0-9]' src/core src/vmm crates/guest-protocol`
    returns nothing, and `crates/guest-protocol/build.rs` is
    unmodified (`git diff --stat` names it zero times).
12. No guest operation and no file under `src/operations/` is
    modified by this phase.
13. `make test-rust` is zero-fail, and `pre-commit run --all-files`
    passes with every new file `git add`ed first.
14. `ARCHITECTURE.md` says an output may be a concatenation of extent
    files behind one device, and `docs/vmdk/vmdk-extents.md` states
    the reserved-length rule and the refusal in decision 4.
15. The typed-subformat issue is filed, and the master plan's Future
    work entry for it carries its number.
16. No fact about the output extent table is stated differently in
    `ARCHITECTURE.md`, `docs/vmdk/vmdk-extents.md` and the struct's
    own doc comments — specifically the extent cap, the page address,
    and what `reserved_length` means.

## Back brief

Before step 6a writes any code, the implementing session restates,
and the operator confirms:

* the mission of the master plan and the resolved open questions,
  including open question 1's two amendments and that the write path
  is host-side routing rather than rotation;
* **the exact field list of `OutputExtent` and `OutputConfig`, the
  magic constant, and the page address** — this is the gate. Phases
  7 to 11 compile against this structure, and changing a field after
  phase 8 has a writer and phase 9 has a reader is expensive, while
  changing it now costs a paragraph. The restatement must say in its
  own words why `reserved_length` is not `file_length`;
* the seven soundness rules, and which of them is stricter than the
  read side's and why.

No other step carries a gate. 6b, 6c and 6d are mechanical once the
structure is agreed.

## Execution notes

Implemented 2026-12-03, AEDT (UTC+11), in worktree
`instar-wt-multi-extent-p06` on branch
`multi-extent-vmdk-phase-06-abi`, from develop at `5e085a1c`.

The back brief was answered before step 6a wrote anything. The
operator confirmed the ABI exactly as proposed -- `OutputExtent`'s
five fields, `OutputConfig`'s magic `0x4F455854`, `VERSION = 1`, the
page at `0xF4000`, and `MAX_OUTPUT_EXTENTS` as an alias -- and
confirmed keeping the tiling rule stricter than the read side's. The
same answer granted this session permission to push and open the pull
request.

The four steps ran in order, 6a to 6d, never in parallel: each one
either edits `src/shared/src/lib.rs` or runs `make` and `pre-commit`
in the single worktree.

### Departures from the plan, and facts corrected at their source

1. **Seven mutation cases, not six.** The step row listed six,
   folding rules 6 and 7 into a single "replace a `checked_add`"
   case. Both `checked_add`s got their own, so there is one case per
   rule as the row's opening sentence asks.
2. **One mutant is a documented survivor.** Dropping the zero half of
   rule 1 changes no behaviour: a zero count leaves the extent slice
   empty, so rule 2's catch-all refuses the table a few lines later.
   The check is kept so rule 1 does not depend on rule 2's ordering,
   and the case is a `rust_survivor_case` with the reason recorded at
   it and in `docs/testing.md`. Definition of done item 7 is amended
   to allow this.
3. **Definition of done item 4 was arithmetically wrong.** It asked
   for `OUTPUT_CONFIG_ADDR = 0xFF000` to fail the guard-gap assert,
   but `0xFF000 + 0x1000` is exactly `VQ_BASE_START`, so the assert
   holds there -- with no gap left at all. Corrected to `0x100000`,
   the first address that fails.
4. **The guard-gap assert holds less than this plan and the code
   comment claimed.** It proves the highest page *named in it* clears
   the virtqueue region; it does not reserve the gap. The comment
   beside the assert and the risk row now say so rather than
   promising that any further page fails the build. Commit
   `f07c0ca2`.
5. **Definition of done item 10 clarified.** The `.bss`-inclusive
   figure is identical; the `.bin` byte count grows by the thunk's own
   code, which is `.text`. Both figures are below.
6. **The 48 KiB guard gap was stated in four places**, not the one
   the step row named: also the ASCII map and the prose in
   `docs/guest-architecture.md`, and a comment in
   `src/vmm/src/chain.rs`. All four now read 44 KiB. That map's
   "Chain config 1 KiB" row was stale -- the bound became the whole
   page during phase 3 -- and is corrected in passing.
7. **`chain.rs`'s runtime layout assertion was measuring the wrong
   page.** It asserted the data pages clear the virtqueue region from
   `VMM_PARAMS_ADDR`, which is no longer the highest data page, so it
   would have kept passing while the invariant it names was broken.
   It now measures from `OUTPUT_CONFIG_ADDR`.
8. **Appending to `CallTable` broke nine mock tables.** The crate test
   fixtures build `CallTable` field by field, so the append failed
   them with `E0063`. Step 6b verified with the shared crate's own
   tests and a guest-operation run, neither of which compiles those
   crates, so the break surfaced only when 6c ran the whole suite.
   Fixed in its own commit, `7f44c9e7`, rather than folded into the
   step that found it.
9. **The write-routing rule was stated four ways**, two of them
   saying the host splits a boundary-crossing write -- the opposite of
   decision 4, which refuses it. The `OutputExtent` and `OutputConfig`
   doc comments, `ARCHITECTURE.md`, `docs/vmdk/vmdk-extents.md` and
   decision 1 now all say the host routes each write to the file whose
   reserved run contains it and refuses one that would span two.
10. **`src/fuzz` is excluded from the workspace** (`exclude =
    ["fuzz"]` in `src/Cargo.toml`), so its mock table is compiled by
    neither `make test-rust` nor pre-commit's clippy. Verified
    separately with `make fuzz-build FUZZ_TARGET=fuzz_bitmap_parse`,
    which compiled `instar-fuzz` clean.
11. **Ten soundness rules, not seven, and a skew gate.** The review
    round on the pull request found that the predicate dropped the one
    layout invariant the read side holds -- every extent boundary is a
    whole 512-byte sector, because `layout_descriptor_extents` rounds
    each file length up to one before laying the next extent after it
    -- and that a zero `virtual_span` was not only accepted but
    asserted sound by the span-overflow test. Rules 8, 9 and 10 were
    added for that: `reserved_length` and `virtual_span` are whole
    sectors and `virtual_span` is non-zero. The span-overflow test was
    rewritten so that its "just fits" case uses two non-zero,
    sector-aligned spans summing to the largest whole number of
    sectors a `u64` holds, rather than proving the sum is checked with
    a zero it should have refused. `OutputConfig::is_valid` was added
    alongside, mirroring `ChainConfig::is_valid`: the `VERSION` doc
    comment promised that a guest refuses a version it does not know,
    and nothing in the tree performed that check. The three sector
    constants -- `vmdk::VMDK_SECTOR`, the host's `VMDK_SECTOR_SIZE`
    and the new rules' -- are now one `shared::VMDK_SECTOR_SIZE` with
    two aliases, the same treatment `MAX_OUTPUT_EXTENTS` gets.
12. **The user-facing documentation was written in the present
    tense** for routing that phase 8 owns, against AGENTS.md's rule
    that documentation describes what the software does today.
    `ARCHITECTURE.md` and `docs/vmdk/vmdk-extents.md` now say the ABI
    is defined and the behaviour is not built, and link the master
    plan.

### Measurements

| Figure | Value |
|---|---|
| `size_of::<OutputExtent>()` | 32 bytes |
| `size_of::<OutputConfig>()` | 2128 bytes of the 4096-byte page |
| core, develop `5e085a1c` | `70KB / 128KB (55%, .bin=70664B)` |
| core, this branch | `70KB / 128KB (55%, .bin=70728B)` |
| core RW program header, both builds | `FileSiz 0xa0`, `MemSiz 0x6f0` |
| `make test-rust` | 3276 passed, 0 failed, 3 ignored, 83 suites |
| Mutation cases in the repository | 195, of which 11 are this phase's |

`.bss` is `MemSiz - FileSiz` and is byte-identical across the two
builds, so no static crept into core. The 64-byte `.bin` growth is the
thunk's code in `.text`.

### Definition of done

| # | Item | Result |
|---|---|---|
| 1 | Structures exist, 32 bytes asserted by a test | Pass |
| 2 | `OUTPUT_CONFIG_ADDR` is `0x000F4000`, 44 KiB gap documented | Pass; `48 KiB guard gap` greps to 0 |
| 3 | Page assert bites at 128 extents | Pass; `E0080 ... does not fit the page reserved for it` |
| 4 | Guard-gap assert bites | Pass at `0x100000`; see departure 3 |
| 5 | Cap is an alias, one definition | Pass |
| 6 | One named test per rule, run by the shared crate | Pass; ten names below |
| 7 | Every mutant killed, or a documented survivor | Pass; 10 killed, 1 survivor |
| 8 | `CallTable::VERSION == 21`, test and history updated | Pass |
| 9 | `make instar` builds and a guest operation runs | Pass; `create` then `info` both exit 0 |
| 10 | `.bss`-inclusive figure identical | Pass; see Measurements |
| 11 | No new device name, `build.rs` unmodified | Pass |
| 12 | No operation or `src/operations/` file touched | Pass |
| 13 | `make test-rust` zero-fail, `pre-commit` passes | Pass |
| 14 | `ARCHITECTURE.md` and the VMDK extent page state the shape | Pass; reworded in review, see departure 12 |
| 15 | Typed-subformat issue filed and recorded | Pass; [#1026](https://github.com/shakenfist/instar/issues/1026) |
| 16 | No fact stated two ways across the three places | Pass after departure 9 |

The ten rule tests are
`output_extent_table_refuses_a_count_the_table_cannot_hold`,
`..._refuses_a_first_extent_away_from_zero`,
`..._refuses_an_entry_that_does_not_say_what_it_is`,
`..._refuses_a_gap_or_an_overlap_between_runs`,
`..._refuses_an_extent_with_no_room_reserved`,
`..._refuses_a_run_that_leaves_the_device`,
`..._refuses_spans_that_do_not_sum`,
`..._refuses_a_run_that_is_not_whole_sectors`,
`..._refuses_an_extent_covering_no_span` and
`..._refuses_a_span_that_is_not_whole_sectors`, with
`output_config_rejects_a_version_it_does_not_know` guarding the skew
gate that is not one of the rules. Their mutation cases are the
`output-extent-*` entries in `tools/mutate-differencing.sh`, with
`output-extent-count-non-zero` the documented survivor and
`output-extent-exact-tiling` the one that guards decision 4.
