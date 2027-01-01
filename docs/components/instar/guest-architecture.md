# Guest and VMM architecture

How instar actually parses a disk image: a host-side virtual machine
monitor drives a purpose-built bare-metal guest, and the parsers run
inside that guest where a malicious image cannot reach the host.

This page covers why the guest is bare metal, the guest's structure, its
call table, and its memory map. See
[Architecture](https://github.com/shakenfist/instar/blob/develop/ARCHITECTURE.md) for how it fits the rest of the tool,
and [How the design was reached](/components/instar/commentary/prototypes/) for the experiments that led here.

## Why a bare-metal guest

Three designs were considered for the sandbox: a minimal Linux guest,
a unikernel, and a custom bare-metal program with no operating system.
instar uses the third. The reasoning, and why the other two were
rejected, is
[Decision 1](/components/instar/commentary/architectural-decisions/#decision-1-bare-metal-guest-not-a-unikernel-or-linux-vm)
of the architectural decisions. The experiments that led to it are
summarised in [How the design was reached](/components/instar/commentary/prototypes/).

## Current implementation

The implementation in `src/` is a modular architecture with:
- **vmm/** - Host-side virtual machine monitor
- **core/** - Guest initialization (device init, call table). Also installs
 a minimal IDT (`core/src/idt.rs`) covering the CPU exception vectors
 (0..=31) as its first boot step, so any guest CPU exception — an invalid
 opcode (`#UD`) from a codegen miscompile, a page fault from a stray
 pointer — is caught and reported to the host as a clean `cpu-exception`
 error (naming the vector and faulting RIP) instead of escalating to a
 silent triple fault. See [issue #375](https://github.com/shakenfist/instar/issues/375).
- **crates/qcow2/** - Shared QCOW2 format crate: header parsing, L1/L2
 cluster lookup (including extended L2 with 16-byte entries
 and full subcluster bitmap parsing), subcluster bitmap validation
 (`validate_subcluster_bitmap()`, which reports what qemu-img check
 reports, on top of the `subcluster_type()` classifier), compressed
 cluster decompression (zlib via `decompress` feature, ZSTD via
 `decompress-zstd` feature using
 ruzstd), cluster compression (behind `compress` feature flag using
 raw deflate via miniz_oxide), refcount table reading (all widths:
 1/2/4/8/16/32/64-bit), compressed L2 entry parsing, backing file
 extraction, header extension parsing, incompatible feature bit
 validation. The chain reader honours the `QCOW_OFLAG_ZERO` (bit 0)
 flag on classic (non-extended) L2 entries: `cluster_lookup` returns
 a `ClusterLookup::Zero` verdict and the chain reader zero-fills for
 it, for both host == 0 and host != 0 (the fix for
 issue #432; previously a zero-flagged chain cluster read as
 fall-through or stale host bytes — silent active-view corruption
 affecting rebase / convert / compare / bench). Supports cluster
 sizes from 512B to 2MB (cluster_bits 9-21). Used by info, check, compare, convert, and measure
 operations. Also exposes `Qcow2State::scan_allocation` plus the
 pure helpers `count_allocated_in_l2_standard` /
 `count_allocated_in_l2_extended` to produce a
 `shared::AllocationSummary` consumed by the `measure` subcommand.
- **crates/raw/** - Shared RAW format crate: MBR/GPT partition table
 detection. Used by info operation. Also exposes a trivial
 `scan_allocation` (allocated_bytes == virtual_size) for the measure
 subcommand.
- **crates/vmdk/** - Shared VMDK format crate: VMDK4 binary header parsing
 (basic and full), descriptor I/O and text parsing, grain directory/table
 reading with sector-cached lookups, streamOptimized footer reading,
 grain marker handling, and write helpers for monolithicSparse and
 streamOptimized output. Used by info, check, convert, and compare
 operations. Also exposes `VmdkState::scan_allocation` plus
 `count_populated_gd_entries` / `count_allocated_in_gt` for the measure
 subcommand.
- **crates/vhd/** - Shared VHD/VPC format crate: footer parsing and
 validation (conectix cookie, CHS geometry, disk type), dynamic header
 parsing (cxsparse cookie, BAT offset, block size), BAT reading with
 sector-cached lookups, block-level data access via BlockLookup enum,
 VhdState for stateful block I/O, sub-sector-aligned read support
 (`read_offset_sectors` for VHD data spanning device sector boundaries),
 and write helpers (build_footer, build_dynamic_header,
 compute_vhd_geometry, plus footer_geometry / chs_rounded_geometry:
 build_footer writes qemu's upward-search CHS for qemu-roundable
 sizes — which can differ from the floor geometry of the same byte
 count, issue #413 — and the VHD-spec floor CHS for verbatim sizes
 qemu-img would never declare). Used by info, check, convert, and compare
 operations. Also exposes `VhdState::scan_allocation` for the measure
 subcommand, which counts the BAT entry by entry and refuses an
 allocated block placed on the image's own metadata, as the reader
 does, so measure never counts bytes the reader would refuse.
- **crates/vhdx/** - Shared VHDX format crate: CRC-32C (Castagnoli)
 checksum implementation, dual header parsing with sequence number
 selection, region table parsing with CRC validation, GUID-based
 metadata item lookup, 64-bit BAT reading with interleaved sector
 bitmap entry handling, VhdxState for stateful block I/O, and output
 builders (file identifier, headers, region table, metadata, BAT
 entries). Used by check, convert, and compare operations. Also
 exposes `VhdxState::scan_allocation` plus `count_allocated_in_bat`
 (which handles the chunk_ratio bitmap interleaving) for the measure
 subcommand.
- **crates/vdi/** - Shared VDI (VirtualBox Disk Image) format crate:
 header parsing and validation against qemu's twelve `vdi_open`
 rules (signature/version/geometry checks, odd `disk_size` rounded
 up to 512 rather than rejected, any `image_type` accepted,
 `block_extra` parsed but unused), allocation-order block-map
 reading with sector-cached lookups, and `VdiState` for stateful
 block I/O (`init`/`block_lookup`, mirroring `vhd::VhdState`).
 Read-only: no write/output support. Linked into the qcow2 crate's
 chain reader behind the `vdi-input` feature and used by convert,
 compare, bench, and rebase.
- **crates/parallels/** - Shared Parallels Disk Image format crate:
 header parsing and validation against qemu's RO `parallels_open`
 rules (both magics, version check, `tracks`/`bat_entries` limits,
 `ext_off != 0` refused), per-magic BAT decoding (sector-valued
 entries under the legacy `WithoutFreeSpace` magic, cluster-valued
 entries under `WithouFreSpacExt`), the v1-only 32-bit `nb_sectors`
 mask, and `ParallelsState` for stateful block I/O
 (`init`/`block_lookup`, mirroring `vdi::VdiState`). Read-only: no
 write/output support. Linked into the qcow2 crate's chain reader
 behind the `parallels-input` feature and used by convert, compare,
 bench, and rebase.
- **crates/qcow1/** - Shared QCOW1 ("qcow", qemu's original
 copy-on-write format, superseded by qcow2 but not formally
 deprecated by qemu) crate: header parsing and validation against qemu's exact
 RO `qcow_open` rules (magic + version == 1, `cluster_bits`/`l2_bits`
 ranges, size bounds including the empirically-pinned "Image too
 large" boundary, `crypt_method` <= 1 at parse, backing-file-name
 length), two-level L1/L2 block lookup (entries are absolute byte
 offsets; bit 63 marks a compressed cluster with a byte-granular
 `{host_offset, csize}` pair), and `Qcow1State` for stateful block
 I/O (`init`/`block_lookup`, mirroring `parallels::ParallelsState`;
 `init` additionally refuses `crypt_method != 0`, while `parse`
 stays lenient for info's benefit). Read-only: no write/output
 support. Linked into the qcow2 crate's chain reader behind the
 `qcow1-input` feature (which also pulls in the `decompress`
 feature for raw-DEFLATE compressed-cluster inflation) and used by
 convert, compare, bench, and rebase; the reader arm is the first
 non-QCOW2 format to support backing-chain fall-through, mirroring
 the QCOW2 arm's own unallocated-cluster recursion instead of the
 VDI/Parallels arms' zero-fill.
- **crates/dmg/** - Shared DMG (Apple UDIF) format crate: koly-trailer
 parsing (reusing the shared trailer helpers), chunk-table
 assembly from either the XML-plist path (string-scanned `<data>`
 blocks, decoded with a byte-for-byte port of glib's lenient base64)
 or the old resource-fork path, mish/BLKX chunk-entry parsing into a
 sorted, verified lookup table, and `DmgState` for stateful per-
 sector chunk lookup (`init`/`chunk_lookup`, returning span-typed
 Zero/Raw/Zlib results). Codec scope is zero/raw/ignore/zlib
 (zlib-WRAPPED inflate, unlike QCOW1's raw-deflate); ADC/bzip2/
 lzfse/zstd/unknown chunk types get a typed init refusal naming the
 code rather than qemu's drop-then-EIO shape, and a chunk table that
 parses to zero entries is refused cleanly at init (where qemu
 SIGSEGVs on every version tested). Enforces its own bounded-memory
 caps (`DMG_REGION_STAGE_CAP`, `DMG_MAX_CHUNKS`,
 `DMG_MAX_STAGED_SECTOR_COUNT`), distinct from qemu's own larger
 legal range, as typed refusals. Read-only: no write/output support;
 chunk *decompression* and byte copies live in the reader arm, not
 this crate. Linked into the qcow2 crate's chain reader behind the
 `dmg-input` feature (which also pulls in the `decompress` feature)
 and used by convert, compare, bench, and rebase; unlike every other
 read-only input format, DMG reads a missing/truncated span as an
 ERROR rather than zero-filling, matching qemu exactly.
- **crates/luks/** - Shared LUKS format crate: LUKS v1/v2 header
 constants, header parsing, PBKDF2 key derivation, Argon2id key
 derivation (behind `kdf-argon2` feature), AFsplitter key recovery,
 master key verification, and AES-XTS payload decryption (behind
 `decrypt` feature). Used by info and convert operations.
- **crates/measure/** - Shared size-calculator crate (`no_std`, no I/O):
 per-output-format estimators (raw / qcow2 / vmdk / vhd / vhdx) for the
 `required` and `fully-allocated` byte counts that `qemu-img measure`
 emits. The qcow2 estimator matches qemu-img's worst-case sizing
 semantics (L2 tables sized for the full virtual range; refcount layout
 sized once for the fully-allocated cluster count and reused for the
 sparse case). `AllocationSummary` has been moved to `crates/shared` so
 format crates can produce it without depending on `measure`; a
 back-compat re-export remains in this crate. Consumed by the
 `measure` operation in `src/operations/measure/` and by the
 size-estimation helpers shared with `create` and `resize`.
- **crates/qcow2-write/** - Shared qcow2 write-planner crate (`no_std`,
 no I/O, no guest addresses): the windowed step-program planner for
 "write N bytes at virtual offset X into an existing qcow2, allocating
 as needed". `plan_write`
 classifies each touched cluster from staged metadata (owned in-place
 overwrite with zero metadata churn / fresh allocation with
 sub-cluster zero-fill, including a fresh L2 table when the L1 slot is
 empty / typed refusals for compressed, snapshot-shared,
 unknown-bit-pattern and backing-fill shapes) and emits typed `Step`s
 (`#[repr(C)]`, const-asserted at 48 bytes or less) into a
 caller-provided `StepBuf`; the executor runs each window literally
 and resumes on `BufFull`, which doubles as the staged-L2 window's
 load boundary (the planner emits `LoadCluster` and closes the window,
 because the slot's bytes exist only after execution). Steps are
 address-free — staged buffers are named by `RegionId` + offset and
 devices by `TargetDevice` (`Input0`/`Output`) — and each planning
 call borrows a `StagedRegions` view of the executor's staged L1 /
 L2-window / refcount-table / refblock buffers, of which only the
 refblocks are mutable: the planner mutates staged refcounts in place
 at plan time (bench's single-copy model) while L1/L2 mutations stay
 `PatchEntryU64` steps, and `plan_flush` emits the epoch's write-backs
 refcounts-last. Barriers are explicit steps with
 `BarrierClass::{Ordering, Durability}`; because the call table
 exposes only `fsync_input`, executors map `Durability` to fsync on RW
 input devices and degrade it to `Ordering` where no fsync primitive
 exists (matching commit/rebase's current no-fsync output-device
 reality). The crash-ordering contract — data written before the L2
 patch that reaches it, fresh-L2 init before the L1 patch, refcount
 write-backs only at flush and last, Durability barriers between flush
 groups — is emission-order data, pinned mechanically by an
 ordering-contract property suite (window-invariance across buffer
 capacities down to a 1-step buffer) and a SimDisk simulation harness
 that replays the step journal truncated at every Durability barrier.
 Envelope gates (qcow2 v2/v3, 16-bit refcounts, no
 unknown-incompatible bits, no extended-L2 / external data /
 encryption, not dirty/corrupt, no internal snapshots) run at state
 construction, so a gated image can never yield a write plan. Three
 ops consume it: commit (2026-07-13 — the qcow2 backing-side
 write path), rebase safe mode including safe detach (2026-07-13
 — the overlay-side copy path, with an op-side skip probe
 against original pre-run L2 state deciding which clusters reach
 the planner at all), and bench `-w` (2026-07-13 — the qcow2
 write-benchmark path). All are planned by
 this crate and executed through `crates/qcow2-write-exec`, proven
 byte-invisible by the `scripts/migration-proof.py` before/after
 harness (73/73, 69/69 and — for bench, whose oracle is
 compare + check rather than byte identity — 56/56 fixture combos,
 300-iteration differential fuzz clean each; rebase carries one
 sanctioned beyond-EOV raw divergence with proven virtual equality,
 and bench's allocating shapes are content-equivalent but not
 byte-identical by design). The crate also owns the pure
 refcount-growth planner in its `growth` module (`plan_refcount_growth`,
 `GrowthCaps`, `RefcountGrowthPlan`, `GrowthOverflow`), moved out of
 `crates/bench`; growth execution moved to
 `crates/qcow2-write-exec` (see below). A later change
 (2026-07-13) added the crate's **copy-on-write branch**, lifting the
 three ops' interim snapshot-refusal gates (issues #420 / #421 / #423
 resolved). A COW-capable caller builds its `WriteState` via
 `new_state_cow` and relaxes the envelope with
 `check_envelope_with(hdr, allow_snapshots = true)`; the classifier
 then turns the `SnapshotShared` / `SnapshotSharedL2Table` verdicts
 from refusals into COW emission. Data-cluster COW copies the shared
 `D → D'`, repoints the L2, sets `rc(D')=1` and decrements `rc(D)`
 (the old cluster is never freed — the snapshot holds it); L2-table
 COW copies `T → T'`, repoints the L1, sets `rc(T')=1`, decrements
 `rc(T)`, and — critically — leaves the child data-cluster refcounts
 untouched (qemu eagerly bumps every reachable cluster to rc ≥ 2 at
 snapshot-creation time, so a child-increment would corrupt to rc 3;
 the children already classify shared and COW per-write). This needs
 a net-new refcount-**decrement** primitive (`dec_refcount`; v1 only
 ever incremented on allocation), whose underflow maps to
 `WriteError::RefcountInconsistent`. The zero-flag WRITE-target policy:
 host == 0 allocates fresh, host != 0 rc 1 overwrites
 in place clearing the zero bit, host != 0 rc > 1 COWs — qemu never
 frees the old offset. No new `StepKind`. The COW output is proven
 qemu-parity, never byte-identical to qemu (C11). The crate's
 Vec-backed simulation harness (`TestImg` + the executor role +
 `run_write` / `run_flush` `BufFull`-resume loops + the COW fixtures +
 the `rc_of` / `max_rc` assertion helpers) lives in a feature-gated
 `#[cfg(any(test, feature = "sim"))] pub mod sim`: the crate's
 own unit tests import it, the `sim` feature is OFF in the production
 build (it needs `std`, and the guest ops are `no_std`
 `x86_64-unknown-none`, so the ops' `.bin` sizes are unchanged), and the
 `fuzz_qcow2_write` coverage target enables it to fuzz the planner
 (see Coverage-Guided Fuzzing below).
- **crates/qcow2-write growth-execution move.** The
 imperative refcount-growth EXECUTION (previously in the bench op) is
 now the shared, region-agnostic `growth::grow_refcounts` in
 `crates/qcow2-write-exec`, so commit and rebase can grow the
 refcount structures during COW, not just bench. Behaviour is
 byte-identical to bench's prior execution (the #433 materialization
 fix and the single-fsync census are preserved).
- **crates/qcow2-write-exec/** - Shared guest-side step executor for
 `crates/qcow2-write` step programs (`no_std`): a literal interpreter of
 the `StepKind` doc contracts with zero planning logic —
 `execute(steps, regions, devices)` applies one planned window in
 emission order and aborts on the first failure with the step index
 and a typed cause (nothing panics; every region access is
 bounds-checked). The `DeviceIo` trait abstracts the per-device
 call-table entry points; `CallTableIo` maps `Input0` to
 `read/write_input_sector(0)` + `fsync_input(0)` and `Output` to
 `read/write_output_sector` with no fsync capability. Its byte-range
 layer (`read_bytes` / `write_bytes` / `fill_bytes`) sits over the
 strictly sector-addressed call table — whole aligned sectors
 transfer directly, sub-sector head/tail goes through
 read-modify-write on a caller-provided bounce sector — and is
 exposed as the shared replacement for the byte-range helpers the
 commit / rebase / bench / bitmap ops each hand-roll. `Regions`
 maps each planner `RegionId` to a caller-carved scratch slice --
 never a `static`, which would land in `.bss` and count against the
 operation's 768 KiB window instead of coming out of the 12.9 MiB
 scratch region -- plus the two executor service sectors (one shared
 RMW bounce — safe because all call-table I/O is synchronous and
 steps execute serially — and a fill-synthesis sector). Barrier
 policy: `Ordering` is a no-op (issue order is completion order,
 because the guest waits for each request without a deadline and the
 host completes every request it can read, with an error status when
 it cannot serve it — see "A request the host cannot answer" below
 for the one case that is not completed, which fails the run),
 `Durability` fsyncs where the capability exists and degrades to
 `Ordering` elsewhere (matching commit/rebase's no-fsync
 output-device reality). Host-unit-tested against a mock `DeviceIo`
 with journals and failure injection, including end-to-end
 compositions driving `plan_write` / `plan_flush` through the
 executor over a model disk. Consumed by the commit op,
 the rebase op's safe mode, and the bench op's qcow2 `-w`
 path, which also drives its refcount-growth I/O through
 the byte-range layer with the executor's fsync disabled so bench
 keeps its own single-fsync-per-cadence-point census). The
 shared `growth::grow_refcounts` lives here (moved out of the bench op)
 so all three ops can grow the refcount structures during
 copy-on-write, and all three now build COW-capable write states that
 route the crate's `SnapshotShared` / `SnapshotSharedL2Table` COW
 steps through this executor.
- **operations/info/** - Format detection operation
- **operations/copy/** - File copy operation
- **operations/check/** - Image integrity validation operation (with
 optional `--chain` backing chain validation, and optional in-place
 qcow2 repair via `--repair[=leaks|all]`: the safe `leaks` tier
 reclaims unreferenced clusters, the lossy `all` tier rebuilds
 refcounts and reconciles COPIED flags under a crash-safe
 `corrupt`-bit write ordering — set bit → correct refcounts →
 reconcile COPIED → clear bit, each fsync-separated — reusing the
 `crates/check` planner crate and `crates/snapshot`'s refcount
 mutators; refuses on compressed/corrupt images, on snapshots
 or persistent bitmaps whose tables could not be walked, and
 always on bitmaps under the `all` tier. The guest has a second
 module, `inactive_refs.rs`, which marks snapshot- and
 bitmap-owned clusters before the leak scan, and reads a
 `CheckConfig` carrying `input_byte_length`, as `map` does)
- **operations/compare/** - Image comparison operation (format-aware virtual
 content comparison between two images, supporting raw, QCOW2, VMDK,
 VHD, and VHDX inputs including compressed clusters, backing chain
 flattening, and LUKS-in-QCOW2 decryption via `--luks-passphrase`)
- **operations/convert/** - Image conversion operation (any input to raw,
 QCOW2 v3, VMDK, VHD, or VHDX output, with backing chain flattening
 and compressed cluster decompression). Scratch memory layout is computed
 at runtime via `ScratchLayout` based on output cluster size, enabling
 QCOW2 output with cluster sizes from 512B to 2MB. Three conceptual
 buffers (header, L2 table, refcount block) share a single multipurpose
 buffer since they are used in non-overlapping phases. QCOW2 writer
 uses linear cluster allocation with OFLAG_COPIED, 16-bit refcounts,
 and iterative convergence for refcount metadata sizing. Sparse output
 is the default (skip zero-filled clusters, matching `qemu-img convert`);
 use `--no-skip-zeros` for dense output. Optional compressed output
 (`-c` flag) packs clusters at sector granularity using raw deflate
 (via miniz_oxide), with fallback to uncompressed for incompressible
 data. VMDK writer emits monolithicSparse, streamOptimized, or
 monolithicFlat output (via `--subformat monolithicFlat`) with
 configurable grain size (4KB-64KB via `--grain-size`, default
 64KB) for sparse/streamOptimized. VHD writer emits dynamic VHD with configurable block size
 (512KB+ via `--block-size`, default 2MB), sector bitmaps, and BAT
 rewriting (blocks aligned to output sector size with carry-buffer
 assembly to handle bitmap+data spanning sector boundaries). VHDX
 writer emits dynamic and fixed VHDX with configurable block size
 (a power of two from 1MB to 256MB via `--block-size`; the default
 scales with the virtual size, 8MB up to 1GiB, 16MB up to 100GiB,
 32MB up to 32TiB and 64MB above, as qemu-img does), 1MB-aligned
 structures, CRC-32C checksums, and BAT rewriting.
- **operations/measure/** - Image-size measurement operation. Predicts
 `required` (sparse, holes skipped) and `fully-allocated` (every
 cluster/grain/block written) byte counts for a target output format.
 Supported targets: raw, qcow2, vmdk, vpc (VHD), vhdx. For raw and
 qcow2 targets the host CLI's output (human and `--output=json`)
 matches `qemu-img measure` byte-for-byte; vmdk, vpc, and vhdx are
 instar-only because `qemu-img measure` does not support them. CLI
 flags mirror qemu-img (`--size SIZE | FILENAME`, `-O target-format`,
 `-f source-format`, `--output {human,json}`) plus per-target options
 as individual flags (`--cluster-size`, `--refcount-bits`,
 `--extended-l2`, `--compat`, `--preallocation`, `--subformat`,
 `--grain-size`, `--block-size`). Accepts both individual flags and
 `-o key=value,...` (qemu-img parity); `-o` values override individual
 flags when both are given.
 Single-source-device only; backing-chain composition and VMDK
 monolithicFlat sources are deferred. Integration tests in
 `tests/test_measure.py` cross-validate `instar measure` against
 the `qemu-img measure` baselines in
 `instar-testdata/expected-outputs/measure-*` for every safe-tier
 image and every curated `--size` case, plus round-trip the
 vmdk / vpc / vhdx outputs through `instar convert` to verify the
 predicted size bounds. Known scanner-divergence cases (raw
 SEEK_HOLE detection, qcow2/vhdx/vmdk overcounts on some real-world
 images, VHD CHS rounding) are skipped with documented reasons
 pending follow-up work.
- **operations/create/** - Empty-image creation operation. Reads a
 `CreateConfig` (target format, virtual size, per-format options,
 optional backing reference) from `OPERATION_CONFIG_ADDR`, optionally
 recovers the virtual size from a backing image's header on input
 device 0, calls the matching `crates/create::plan_*` to build a
 `MetadataPlan`, and writes every entry to the output device via
 `write_output_sector`. Backing-file lookup supports raw, qcow2,
 vmdk, vhd, and vhdx source headers (the vhdx path goes
 via `vhdx::VhdxState::init`'s metadata-region walk). When the
 target and backing are both vmdk, the guest also reads the
 parent's descriptor via `vmdk::read_and_parse_descriptor` and
 plumbs the real `parentCID` into the new image's descriptor
 (no longer the deadbeef sentinel it first shipped with). A `vpc` or `vhdx`
 target with a backing reference is not merely a backing pointer
 but a *differencing child*, and the planner emits it as one:
 `crates/create::plan_vhd`'s Dynamic arm stamps
 `vhd::DISK_TYPE_DIFFERENCING` (`disk_type = 4`) into both footer
 copies, writes the parent path into the dynamic header's parent
 unicode name as UTF-16BE, and fills one 512-byte locator sector
 via `vhd::build_parent_locator_data` plus a single
 `vhd::build_parent_locator_entry` in the first of the eight
 slots (platform code `W2ku` for a POSIX-absolute path, `W2ru`
 for a relative one, which is rewritten to the Windows
 convention). `plan_vhdx` sets the File Parameters `HasParent`
 bit and appends a sixth metadata item through
 `vhdx::build_parent_locator`, which leaves the file layout — and
 so `minimum_file_size` — the same either way. The parent's
 identity is read off the parent on input device 0 and written
 into the child: footer `uuid` plus creation `timestamp` for vpc
 (`vhd_opts_from`), the active header's `DataWriteGuid` as
 `parent_linkage` for vhdx (`vhdx_opts_from`); a backing file
 whose identity is not the target's own format is
 `ERROR_PARENT_FORMAT_MISMATCH` rather than an all-zero linkage.
 A `Fixed` vpc target refuses a backing reference outright
 (`BackingFileUnsupported`) because a differencing VHD is
 Dynamic-only — a fixed VHD has neither a BAT nor a dynamic
 header to hold the locators. `convert`, `dd`, `compare`, `bench`
 and `rebase` read these children back, composing each sector
 from whichever image in the chain owns it; `create -b` itself
 refuses to build a new overlay on a differencing backing file,
 and `map`, `measure` and `check` still refuse a differencing
 source outright — see the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for the per-op record. The host CLI
 (`run_create` in `src/vmm/src/main.rs`, wired) handles
 the raw target entirely host-side via open + ftruncate +
 optional posix_fallocate; for every other format it opens the
 output as a writable virtio device, optionally attaches the
 backing file as input device 0, populates `CreateConfig`, and
 launches `create.bin`. Result rendering supports human
 ("Created:..."), JSON (`--output=json`), and quiet (`-q`)
 modes. The qemu-img-style
 `-o KEY=VAL,...` parser (`parse_create_o_options` +
 `apply_create_overrides` in `src/vmm/src/main.rs`) so the
 full per-format option matrix is reachable via either
 individual `--flag` forms or qemu-img-compatible `-o`
 syntax; `-o` wins on conflict. Two further error codes exist —
 `ERROR_BACKING_FORMAT_UNSUPPORTED` (recognised format but
 size extraction not implemented) and
 `ERROR_BACKING_SIZE_TOO_LARGE` (pre-flight ceiling check
 surfaces a clearer "try a larger cluster size" hint instead
 of plan_*'s generic `InvalidVirtualSize`). There are also
 preallocation modes for raw and qcow2: for qcow2,
 `Preallocation::{Metadata,Falloc,Full}` (any non-Off mode)
 extends the `qcow2::create::Qcow2Layout` to cover L2 tables
 and a data region, populates L1 entries with L2 offsets
 (each with `OFLAG_COPIED`), and marks every used cluster
 (header + L1 + reftable + refblocks + L2 + data) refcount=1.
 The L2 tables are emitted by the guest *outside* the
 `MetadataPlan` (via a reusable single-cluster scratch slot)
 because they can total far more than
 `GUEST_CREATE_SCRATCH_LIMIT` (128 MiB at 1 TiB virtual with
 64 KiB clusters); the plan's `minimum_file_size` carries
 the total file size so the guest also writes a final
 trailing zero sector to extend the file. `Falloc` and
 `Full` lay out the same metadata as `Metadata`; the host's
 `apply_preallocation` helper (`src/vmm/src/output_file.rs`) layers
 `posix_fallocate` or a `fill_zeros` pass (tries
 `fallocate(FALLOC_FL_ZERO_RANGE)` first, falls back to a
 `pwrite` loop with a 64 KiB zero buffer) over the data
 region. Raw also gains the same `full` zero-fill path via
 `fill_zeros(fd, 0, virtual_size)`. On the non-qcow2 sparse
 formats (vmdk / vpc / vhdx) `off`, `falloc` and `full` are
 accepted and write the same image, so they are a no-op, exactly
 as in qemu-img; `metadata` is refused. The host enforces
 `--sector-size=512` because the `crates/create` MetadataPlan
 entries are 512-byte aligned but not always to larger sector
 sizes — relaxing this needs a planner-side change to emit
 coalesced sector-sized writes; tracked in
 [docs/create.md](/components/instar/create/)'s future-work list. The binary builds at ~36 KiB / 384 KiB
 and is excluded from `cargo test --workspace` like the
 other `no_main` operation binaries. Integration tests in
 `tests/test_create.py` cross-validate the create writer on
 three surfaces: per-`(target, case)` comparison via
 `qemu-img info` against the recorded baselines
 (the `create-info-json` profile matching the host's
 qemu-img, whose files are named `<target>-<case>`);
 runtime cross-validation creating the same image twice
 (instar + system qemu-img) and comparing via `instar info`;
 and full-matrix `instar check` round-trip for writer/reader
 self-consistency. The normalisation filter in
 `tests/helpers/info_json.py` strips the divergence whitelist
 (filename, actual-size, vmdk cid + parent-cid, vhdx log-size,
 the wrapping-file physical size, cache hints) before
 comparison; remaining writer divergences (qcow2 compat
 hardcode, zstd accept-ignore, vhd CHS-rounded virtual_size) are
 documented as per-case skips rather than whitelist extensions so
 each gap stays visible.
- **operations/resize/** - In-place virtual-size mutation
 operation. Reads a `ResizeConfig` (target format, current and
 new virtual sizes, current file size, per-format hints from the
 existing header, preallocation mode, `--shrink` flag) from
 `OPERATION_CONFIG_ADDR`, reads sector 0 to confirm the format,
 walks the existing header / L1 / refcount / BAT / descriptor
 via the matching parser crate, calls the matching
 `crates/resize::plan_resize_*` to build a `ResizePlan` of up
 to 128 `ResizePatch` entries (`Write` / `Append` / `ZeroFill`),
 then applies each patch via `write_output_sector` plus the
 `read_output_sector` call-table primitive, which resize
 introduced as the first reader of the output device and
 `rebase`, `commit`, `snapshot` and `amend` all now reuse.
 Adding one function pointer was chosen over the two
 alternatives -- attaching the file twice, as input device 0
 read-only and the output device read-write, or giving input
 device 0 a read-write mode -- because the double attachment
 spends a device slot on an fd whose read-only label is a lie
 (it observes writes through the page cache) and leaves input
 device 0 mutable by accident, while a device mode bit changes
 device setup for every operation to serve one of them. Reading
 from what you write to because they are the same file is what
 the extra pointer says.
 Per-format support: raw is host-only (`open(O_RDWR) +
 ftruncate` plus optional preallocation post-pass; no guest
 launch); qcow2 grows and shrinks (L1 + refcount-table
 extension via `qcow2::plan_grow`, L2 walk + cluster discard
 via `qcow2::plan_shrink`); vmdk monolithicSparse grows
 (sparse extent header rewrite + descriptor update + GD
 relocate via `vmdk::plan_grow`); vhd dynamic + fixed grow
 (BAT extension + footer + dynamic-header rewrite); vhdx
 dynamic grow (two-header sequence-number protocol +
 metadata `VirtualDiskSize` update + BAT extension). vmdk /
 vhd / vhdx shrink is rejected (`UnsupportedShrink`). The
 host CLI (`run_resize` / `run_resize_raw` / `run_resize_nonraw`
 in `src/vmm/src/main.rs`, wired) parses the
 qemu-img-compatible `[+-]SIZE` end-spec grammar
 (`parse_resize_size`), opens the output `O_RDWR` (the same
 file is both input and output — the guest reads via
 `read_output_sector` and writes via `write_output_sector` to
 the device at slot 1; the stub-input-at-slot-0 pattern
 satisfies core's unconditional input-device probe, mirroring
 `run_create_nonraw`), launches `resize.bin`, and applies
 the preallocation post-pass via the shared op-agnostic
 `apply_preallocation` helper (`falloc` ⇒ `posix_fallocate` on
 the newly-appended file region; `full` ⇒ `fill_zeros`
 on the same range). Deliberate divergence from qemu: instar
 preallocates only the appended region, not the entire data
 region of the new virtual size; full parity is queued under
 Future work. `--preallocation=falloc|full` combined with
 shrink is rejected for clarity; `--preallocation=metadata`
 on raw is rejected (raw has no metadata to populate); qcow2
 `metadata` preallocation is rejected by the planner
 (`PreallocationUnsupported`, deferred). Output
 rendering supports human (`Image resized.`, matches
 qemu byte-for-byte), `--output=json` (filename / format /
 action / old & new virtual sizes / new file size), and
 `-q` quiet. Integration tests in `tests/test_resize.py`
 cover six surfaces — schema-drift tripwire, cross-version
 baseline matrix (qcow2 + raw), live cross-validation, full-
 matrix round-trip check, internal consistency for
 vmdk/vpc/vhdx (the formats qemu rejects), and targeted
 error-path tests — totalling 114 tests (83 active +
 31 documented skips). Coverage and differential fuzz live in
 `src/fuzz/fuzz_targets/fuzz_resize_planners.rs` and
 `scripts/differential-fuzz.py`'s `op_resize`. The binary
 builds at ~73 KiB / 384 KiB.
- **operations/map/** - Allocation-map operation. Reads a
 `MapConfig` (sector_size, input_device_count, start_offset,
 max_length window, input_byte_length) from `OPERATION_CONFIG_ADDR`, detects the
 source format on input device 0, refuses sources with chain
 composition (qcow2 backing-file references, vhd differencing
 disks, and vhdx differencing in an arm of its own, since
 `VhdxState::init` reports `has_parent` rather than rejecting it;
 vmdk multi-extent layouts fail the binary-header parse
 naturally), and dispatches to the matching
 per-format `<Format>State::map_extents` walker from the
 differencing work. `map` refuses a differencing source outright, like
 `measure` and `check`; `convert`, `dd`, `compare`, `bench` and
 `rebase` compose one against its parent instead. What is
 particular to `map` is the signalling — it reports the refusal
 through its own `MapResult::ERROR_HAS_BACKING` code, where the
 other ops raise `shared::DifferencingRefusal` on the call
 table's `send_error` channel for the host's
 `differencing_refusal_error` to render. Streams one
 `MapExtentRecord` per coalesced extent
 through the call table's `send_map_extent` function pointer,
 followed by a `MapResult` summary through `send_map_result`.
 The emit closure clips each extent against the configured
 window (with file-offset adjustment for front-trimmed Data
 extents) and signals walker abort once the window is
 exhausted. Single-image v1; chain composition is a follow-up.
 Binary builds at ~28 KiB / 384 KiB (7%). The host CLI wires `instar map [-f FMT] [--output={human,json}]
 [--start-offset=OFFSET] [--max-length=LEN] [--sector-size=N]
 FILENAME`: `run_map` in `src/vmm/src/main.rs` parses args
 (refusing `--image-opts`, VMDK monolithicFlat sources via
 `peek_is_vmdk_descriptor`, and `--start-offset >= file_size`
 on the host before launching the guest), writes `MapConfig`
 per-field at `OPERATION_CONFIG_ADDR`, attaches the source
 read-only as input device 0, and runs the vCPU loop. The
 streaming `MapRenderer<'a, W: Write>` writes each extent to
 stdout (via a `BufWriter` over `stdout().lock()`) as the
 `MapExtentMessage` arrives in the vCPU loop; host memory stays
 O(1) regardless of how fragmented the source is. Streaming is
 not an optimisation: `qemu-img map`'s output is unbounded, and
 a maximally fragmented 1 TiB qcow2 at the default 64 KiB
 cluster can emit on the order of 17 million extents, which
 neither the guest's 384 KiB binary nor the host can hold. The
 cost of the trade is channel traffic, at roughly 50 bytes per
 encoded extent, which the same worst case turns into hundreds
 of megabytes: bounded memory was judged worth that, and a
 fuzz corpus that reaches such sizes is capped by virtual size
 rather than by changing the design. Human and JSON output match
 `qemu-img map` byte-for-byte modulo the divergences
 documented in `docs/map.md` (raw `SEEK_HOLE` not
 implemented, qcow2 compressed clusters reported as
 `compressed: false`, VHDX partially-present treated as data,
 no backing-chain depth in v1). BrokenPipe on stdout (user
 piped into `head`) short-circuits cleanly with exit 0.
 Integration tests in `tests/test_map.py` cross-validate
 `instar map` against the `qemu-img map` baselines in
 `instar-testdata/expected-outputs/map-*` for every safe-tier
 image, plus in-test fixtures for window-filter behaviour,
 host-side error paths (`--image-opts` refusal, chain image
 refusal, invalid sector size), and a divergence-regression
 suite that catches accidental fixes to known instar-vs-
 qemu-img gaps so `KNOWN_MAP_DIVERGENCES` doesn't go stale.
 Current baseline: 95 active tests + 91 documented skips.
- **operations/snapshot/** - Internal-snapshot operation
 (qcow2-only, like `qemu-img snapshot`). Reads a
 `SnapshotConfig` (mode discriminator, argument bytes, flags,
 and for create the host-stamped `date_sec`/`date_nsec`) from
 `OPERATION_CONFIG_ADDR`, opens the image RW as input device 0,
 and dispatches on mode. MODE_LIST streams one
 `SnapshotEntryRecord` per table entry via the qcow2 crate's
 `for_each_snapshot_entry` (no in-memory cap; one entry
 resident at a time) followed by a `SnapshotResult` terminator;
 the host renderer produces byte-identical
 `qemu-img snapshot -l` output (modern ≥9.0 layout, local-time
 DATE column, byte-measured ID/TAG padding) or the
 `--output=json` QMP-keyed extension. The mutating modes
 (MODE_CREATE / MODE_DELETE / MODE_APPLY) compose the
 `src/crates/snapshot/` planner primitives — two-pass
 dry-run-then-apply refcount mutators, the COPIED-flag walker,
 the contiguous-cluster allocator, and the table
 serialisation/compaction helpers — into per-mode
 `fsync_input`-separated write groups with a single commit
 point each (create/delete: the 12-byte header write at offset
 60; apply: the raw L1 overwrite). Delete matches by name only;
 apply and `convert --snapshot` match ID-then-name in two full
 passes (qemu's asymmetry — docs/snapshot.md). Uniform feature
 gates refuse `refcount_bits != 16`, compressed clusters,
 encryption, external data files, bitmaps, and dirty images;
 v1 caps the table at 16 snapshots and never grows the
 refcount structures. Post-op images are bit-for-bit identical
 to qemu-img's under `file.discard=ignore` (see
 docs/qcow2/qcow2-snapshots.md for the write orderings and
 docs/snapshot.md for the user reference). Binary builds at
 ~55 KiB / 384 KiB. Verification: seven shell harnesses
 (`tools/snapshot-*.sh`, 241 assertions, `make
 snapshot-harnesses`, run in CI by functional-tests);
 `tests/test_snapshot.py` adds 94 tests covering
 the five snapshot families: list-matrix (12 images, TZ=UTC,
 profile-resolved), JSON goldens with structural cross-check
 and QMP-key schema pin, mutation round-trips
 (create/delete/apply with post-op qemu-img check), error
 paths and qcow2-only enforcement, and empty-table behaviour
 (JSON goldens live in `tests/golden/snapshot-list/`); two
 coverage-guided fuzz targets (`fuzz_snapshot_parse`,
 `fuzz_snapshot_refcount`); and the differential fuzzer's
 `op_snapshot` chain (byte-identity after every element).
- **operations/amend/** - In-place qcow2 header amendment operation
 (qcow2-only). Reads an `AmendConfig` (target compat
 version and/or lazy_refcounts flag) from `OPERATION_CONFIG_ADDR`,
 opens the image RW as the output device, reads the existing header
 to determine the current version and feature state, runs the
 `crates/amend` planner to derive a `AmendPlan` (a handful of
 byte-range patches to the header cluster), and applies them via
 `write_output_sector` — only the header cluster is rewritten; no
 cluster or refcount data is touched. v1 gates: v3→v2 downgrade
 refused if the image carries a v3-only incompatible feature
 (dirty, corrupt, external data, compression type, extended L2) or
 uses `refcount_bits != 16`; `lazy_refcounts=on` requires v3; and a
 version change that relocates the extension area refuses when the
 relocated tail would not fit inside the header cluster. Needs
 `/dev/kvm` (launches a guest VMM). See
 [docs/amend.md](/components/instar/amend/) for the full user reference.
- **operations/dd/** - Windowed block-copy operation (qemu-img dd
 compatible). There is no `dd` guest binary: dd is implemented
 host-side in `run_dd` (`src/vmm/src/main.rs`), which parses
 `name=value` operands (`if=`, `of=`, `bs=`, `count=`, `skip=`)
 and the `-O` output-format flag (default **raw**, not the input
 format), computes the input byte window via
 `crates/dd::compute_dd_window` (count-then-skip semantics:
 `count` clamps down, `skip` subtracts from the front,
 skip-past-EOF ⇒ empty output with exit 0), then launches the
 existing `convert.bin` guest with a windowed `ConvertConfig`
 (input byte-window + dense output). See
 [Decision 12](/components/instar/commentary/architectural-decisions/) for why dd
 reuses convert's binary rather than having its own. The
 `crates/dd` crate provides the pure window-math helper used by
 both the host CLI and tests.

 Two constraints govern the windowing. **The chain read
 primitives must be byte-accurate**, not sector-aligned:
 `read_raw_sectors` and `read_cluster_sectors` are required to
 return the exact bytes of a sub-sector range, because a dd
 window may start and end anywhere. Every reader in the guest
 depends on this, so a change that reintroduces alignment
 rounding in them breaks dd silently rather than loudly.
 **Device sector size is chosen by output kind**: raw output uses
 512 bytes, matching the 512-byte rounding of `qemu-img dd`'s
 raw output file size; structured output (qcow2, vmdk, vpc,
 vhdx) uses the same 64KB `MAX_SECTOR_SIZE` as `convert`, because
 the structured writers assemble whole maximum-size output
 sectors and the VHD/VHDX block path assumes it. The declared
 virtual size and the data are sized from the byte-granular
 window rather than from the device sector size, so neither
 choice affects where the window falls.

 The structured writers were hardened as part of this work, via
 `qcow2::read_chain_virtual_range`, to correctly fill output
 grains and blocks that span multiple input qcow2 clusters --
 fixing a pre-existing sub-cluster data-loss bug in `convert`.
 Output is byte- and size-identical to `qemu-img dd` for all five
 output formats (raw, qcow2, vmdk, vpc, vhdx). Known
 divergences: count=0 vmdk/vhdx edge cases. See
 [docs/dd.md](/components/instar/dd/) for the full user reference.
- **operations/bitmap/** - qcow2 persistent-dirty-bitmap management
 operation (qcow2 v3-only). The host side (`run_bitmap`
 in `src/vmm/src/main.rs`) validates the CLI surface (the repeatable
 CLI-order actions `--add`/`--remove`/`--clear`/`--enable`/
 `--disable`/`--merge`, the `-g` granularity, rejected qemu-only
 flags), pre-probes the image, and hands a `BitmapConfig` to the
 guest op, which mutates the image in place. The pure `no_std`
 `crates/bitmap` planner provides the bitmap directory/table/action/
 merge logic, reusing the snapshot refcount mutators to allocate and
 free bitmap-table clusters. The guest applies each action under the
 crash-safe **autoclear** dance (clearing the header's
 `bitmaps` autoclear bit while the extension is inconsistent and
 restoring it once the write settles) so a crash mid-update leaves
 the image safe rather than corrupt. Needs `/dev/kvm` (launches a
 guest VMM). The ABI appends one call-table callback
 (`send_bitmap_result`), bumping `CallTable::VERSION` from 18 to 19
 (same append-at-end discipline as amend's 17→18). Coverage:
 `tests/test_bitmap.py` integration parity against `qemu-img
 bitmap`, cross-version baselines, and fuzzing. See
 [docs/bitmap.md](/components/instar/bitmap/).
- **operations/bench/** - I/O benchmark operation, the
 sandboxed equivalent of `qemu-img bench`. Measures instar's own
 end-to-end sandboxed path (guest format layer → virtio-block →
 ioeventfd → host I/O thread → file I/O) rather than qemu's block
 layer over the page cache; running both tools against the same
 image and arguments is the reproducible sandbox-overhead
 measurement (see [docs/bench.md](/components/instar/bench/)). The host side
 validates the full option surface (echoed-but-unobeyed `-d`,
 buffer-size cap, cache/aio/image-opts postures) before launching
 the guest with a `BenchConfig`; the guest driver is synchronous
 and single-buffer in v1 (`effective-depth` always `1`), submitting
 each scheduled request in turn and timing the run between the
 `send_bench_start` marker (emitted once setup completes) and the
 terminal `send_bench_result`. Reads all five formats; write tests
 (`-w`) are supported on raw and qcow2 only (including qcow2
 overlays); a mid-run crash leaves at worst a repairable leak. Since
 its migration onto the shared write crate, the qcow2
 `-w` allocate-on-write path runs on the shared `crates/qcow2-write`
 planner and `crates/qcow2-write-exec` executor — bench is the third
 consumer after commit and rebase — staging metadata and writing it
 back refcounts-last at each flush epoch. qcow2 write setup
 preemptively grows the image's refcount structures to the
 schedule's worst-case coverage before the timing bracket opens (new
 refblocks at the file end; refcount-table relocation with an
 fsync-ordered header flip); the pure
 growth planner moved into `crates/qcow2-write`'s `growth` module, though growth execution stays op-side. bench keeps its own
 fsync census (the executor's fsync is disabled; the op issues one
 `fsync_input(0)` per `--flush-interval` cadence point). The pure
 `no_std` `crates/bench` crate provides the request-schedule math
 (and `worst_case_touched`, which stays BenchParams-coupled) shared
 by the guest, host CLI and tests. `bench.bin` builds at ~173 KiB of
 the 768 KiB operation-region budget. The ABI appends two
 call-table callbacks (`send_bench_start`, `send_bench_result`),
 bumping `CallTable::VERSION` from 19 to 20. Coverage:
 `tests/test_bench.py` (76 tests), the `fuzz_bench_schedule`
 coverage fuzzer, and the differential fuzzer's `op_bench` arm. See
 [docs/bench.md](/components/instar/bench/).
- **shared/** - Shared library code between components (call table, configs,
 format detection, memory layout constants, shared utilities,
 `bump_allocator!` macro for operations needing heap allocation,
 centralized byte-order helpers: `be_u16/32/64`, `le_u16/32/64`,
 `write_be_u16/32/64`, `write_le_u16/32/64`). Also defines
 `AllocationSummary`, the common result type produced by each format
 crate's `scan_allocation` function and consumed by the `measure`
 subcommand. `MeasureConfig` and `MeasureResult` structs carry
 options and results across OPERATION_CONFIG_ADDR and the
 `send_measure_result` CallTable callback (CallTable VERSION 14).
 create adds `CreateConfig` / `CreateResult` /
 `GUEST_CREATE_SCRATCH_LIMIT` here and a new `send_create_result`
 CallTable function pointer (appended at the end of the struct so
 existing operation binaries keep working unchanged). resize
 adds `ResizeConfig` / `ResizeResult` plus two
 more CallTable function pointers: `read_output_sector` (lets a
 guest read from the same device it writes to — the first
 in-place-mutation primitive, reusable by `rebase` / `commit`
 / snapshot-delete) and `send_resize_result`. Same
 append-at-end discipline. snapshot adds
 `SnapshotConfig` (magic `b"SNAP"`, carrying the mode, the
 snapshot name/needle argument, and the create-mode
 `date_sec`/`date_nsec` wall-clock fields) / `SnapshotResult` /
 the `SnapshotEntryRecord` wire record, and three more CallTable
 entries — `send_snapshot_entry` (streams one listed snapshot
 per call), `send_snapshot_result`, and `fsync_input` (the
 guest-visible write barrier the mutating modes use between
 write groups) — bumping CallTable VERSION from 16 to 17, same
 append-at-end discipline. The amend and bitmap work each append one
 more entry (`send_amend_result`, `send_bitmap_result`), bumping
 VERSION 17→18→19; bench appends two — `send_bench_start` (the
 timing-bracket start marker)
 and `send_bench_result` (the terminal result) — bumping VERSION
 from 19 to 20, same append-at-end discipline throughout. The
 multi-extent output work appends one more, `get_output_config`
 (the `OutputConfig` page describing a multi-extent output's
 extents, at `OUTPUT_CONFIG_ADDR`), bumping VERSION from 20 to
 21. `validate_call_table!` compares the version for **exact
 equality** rather than against a floor, so an append is a bump
 both sides must agree on: an operation binary built against 20
 refuses a core offering 21 as readily as the other way round.
 That is why the discipline is append-at-end and the version
 moves with every append — a new entry is never a widening a
 stale operation can ignore.

 An append also has to reach every test that builds a `CallTable`,
 because the literal must name all of its entries. Those tests take
 the entries they do not drive from one inert base,
 `shared::test_support::stub_call_table()`, behind `shared`'s
 `test-support` feature, so an append needs no edit in any of them.
 The base refuses every read and write and reports an empty device,
 so a test that forgets to wire up the entry it depends on fails
 rather than reading someone else's buffer;
 `cargo test -p shared --features test-support` pins that, and the
 Makefile and `tools/ci/rust-feature-tests.sh` both name it.

 **Moving a byte range through sector-granular entries.** The call
 table's reads and writes are whole-sector, and almost every operation
 needs a byte range that starts or ends inside one. The arithmetic for
 that -- walk the range a sector at a time, pass a sector-aligned whole
 sector straight through, and bounce a partial one through a scratch
 sector so a write preserves the bytes it does not cover -- is
 generated by `shared::sector_byte_range!`. Four arms, `input_read`,
 `input_write`, `output_read` and `output_write`, each taking the
 scratch address to bounce through.

 The macro keeps the arithmetic in one place with one set of unit
 tests, rather than reachable only through each operation's
 integration suite. It is a macro rather than a generic function so
 that each expansion is the code the operation would have written by
 hand: nothing new crosses a crate boundary to be inlined, and the
 `#[inline(never)]` discipline the guest needs is undisturbed. The
 bounce must be at least `sector_size` bytes and must not overlap the
 buffer being read into or written from, and `sector_size` must be
 nonzero (the operations get that from `verify_sector_sizes`); a zero
 divides by zero, the other two corrupt. Those are the three ways to
 misuse it.

**Chain validation in check (`--chain`):**
The check operation supports an optional `--chain` flag that uses the host-side
chain discovery infrastructure (same as `instar info --chain`) to discover the
full backing chain, then sets up each image as a separate virtio-block device
in the KVM guest. The guest validates each backing image for format consistency,
non-zero virtual size, and QCOW2 header integrity (magic, version,
cluster_bits, L1/refcount table bounds, corrupt feature flag). Backing file
paths are validated against the security allowlist before being opened. Chain
errors are reported separately from primary image errors.

**Giving the chain reader a new input format:**
A format instar can detect but not read is refused centrally, in
`discover_backing_chain`: the guest `info` op names the format, and a
name that maps to `chain::ImageFormat::Unknown` and is not `raw`,
`unknown` or `iso` is refused with a typed error naming it. Everything
that reads image content — convert, compare, dd, bench, rebase — funnels
through that one gate, which is why it catches a mid-chain backing
position as well as the top-level image. Graduating a format therefore
means removing it from that refusal, and the removal is the dangerous
half of the change: the chain reader's default arm reads an
unrecognised device as raw sectors, so a format that is named but has
no reader arm is read as its own container bytes, zero-padded to the
header-declared virtual size, with no error. That was issue #444, and
re-opening it is a two-line mistake.

Four places have to agree, and only the first is obvious:

- `chain::ImageFormat` gains the variant plus its `from_str`,
  `to_shared_format_u32` and `Display` arms (`src/vmm/src/chain.rs`).
  The `to_shared_format_u32` value must equal the format's
  `shared::ImageFormat` discriminant.
- The qcow2 crate gains an optional dependency and a `<fmt>-input`
  feature, a `ChainStates` slot, an `init_chain_states` arm and a
  `read_chain_virtual_cluster` arm.
- Every operation that links the chain reader — convert, compare,
  bench and rebase — enables that feature in its own `Cargo.toml`.
  Enabling it for convert alone leaves the other three reading the
  format as raw.
- `bench` keeps a second, independent guest-side allowlist, the
  `read_family` match in `src/operations/bench/src/main.rs`. The
  feature flag does not reach it, so bench refuses the format while
  every other consumer reads it until the arm is added there too.

Order the commits so the guest can read the format before anything
says it can: reader arm first, detection or `chain.rs` last. QCOW1 is
the worst case of getting this wrong, because its magic is
byte-identical to QCOW2's — until detection became version-aware, real
QCOW1 images were parsed as QCOW2 and `chain.rs` already mapped
`"qcow1"` past the gate with no arm behind it, so a lone detection fix
would have turned a wrong-info bug into a silent raw read.

The arms are not interchangeable, and the choice follows the format
rather than convenience: one lookup per chunk is only safe where the
format's block size is fixed and every chunk size divides it, as VDI's
1 MiB does, and a format whose cluster size the image controls has to
be walked one cluster at a time against the header-derived size.
Whether an unallocated cluster zero-fills or descends to the next
device likewise follows from whether the format can have a device
beneath it at all. Each arm in `read_chain_virtual_cluster` states
which precedent it follows and why; read the arm nearest the new
format's shape before writing another.

The VMM uses these crates from the rust-vmm project:
- `kvm-ioctls` - Safe KVM API wrappers
- `kvm-bindings` - KVM bindings
- `vm-memory` - Guest memory abstraction
- `virtio-queue` - Virtqueue implementation
- `virtio-bindings` - Virtio protocol bindings

## Guest Memory Map

The guest runs in 32 MiB of physical memory (`GUEST_MEM_SIZE = 0x2000000`).
Constants are defined in `src/shared/src/lib.rs` with compile-time overlap
checks. The core and operation regions, and the data pages that follow
them, were lifted on 2026-07-06 (commit `3a5e1e2`) to give both budgets
headroom after `core.bin` reached 94% of its previous 72 KiB limit
following the bench ABI additions; nothing at or above the virtqueue
region (`VQ_BASE_START`) moved.

```
Address         Size    Region
──────────────  ──────  ─────────────────────────────────────────
0x0000_1000             GDT
0x0000_2000             Page tables
0x0001_0000    128 KiB  core.bin (guest entry point)
0x0003_0000    768 KiB  Operation binary (whichever op is loaded)
0x000F_0000      4 KiB  Call table
0x000F_1000      4 KiB  Operation config
0x000F_2000      4 KiB  Chain config
0x000F_3000      4 KiB  VMM params
0x000F_4000      4 KiB  Output config
0x000F_5000     44 KiB  ── guard gap ──
0x0010_0000      1 MiB  Virtqueue memory (16 devices × 64 KiB)
0x0020_0000     64 KiB  DMA pool
0x0030_0000   12.9 MiB  Scratch memory (temporary bitmaps/buffers)
0x00FF_0000     64 KiB  ── guard gap ──
0x0100_0000      4 MiB  Stack (grows down from STACK_TOP)
0x0140_0000   12.0 MiB  (unused)
0x0200_0000             End of guest memory
```

`GUEST_CODE_BASE`/core loads at `0x10000` and may extend to
`OPERATION_LOAD_ADDR` (`0x30000`, 128 KiB max); the operation binary
loads at `0x30000` and may extend to `CALL_TABLE_ADDR` (`0xF0000`,
768 KiB max). `scripts/check-binary-sizes.sh` enforces both budgets
against each binary's `.bss`-inclusive ELF memory extent, not just the
flat `.bin` file size. The five data pages (call table, operation
config, chain config, VMM params, output config) occupy
`[0xF0000, 0xF5000)`, followed by a 44 KiB guard gap up to
`VQ_BASE_START` (`0x100000`).
Virtqueue memory and everything above it (DMA pool, scratch, the
64 KiB pre-stack guard gap, and the stack) is unchanged by the lift.

The virtio devices are not in this map because they must sit outside
guest memory: KVM only traps an access that no memory slot covers. They
start at `0x1000_0000` (256 MiB), or at the first 1 GiB boundary at or above the end of
guest memory when `--max-guest-memory` asks for more than that. The VMM
leaves the address in the VMM params page, where the core reads it before
it looks for a device.

See [docs/chain-config.md](/components/instar/chain-config/) for the chain config
structure layout and VMM-to-guest data flow.

## vCPU setup and what the guest can see

The guest runs in 64-bit long mode from its first instruction. The VMM
builds the GDT and page tables in guest memory, then sets `CR0.PE|PG`,
`CR3`, `CR4.PAE` and `EFER.LME|LMA` with `KVM_SET_SREGS`. KVM accepts
those control registers only if the vCPU's guest CPUID advertises long
mode, and a freshly created vCPU has an *empty* CPUID, so every vCPU is
given one with `KVM_SET_CPUID2` before anything else (`setup_cpuid` in
`src/vmm/src/main.rs`). Linux accepted a long-mode EFER without that
until 6.12.112 backported validation of EFER against the guest's
advertised capabilities; since then, omitting it fails every operation
with `Error: Error(22)` and nothing more informative.
`tools/ci/check-vcpu-cpuid.py` asserts in CI that each function which
calls `create_vcpu` itself calls `setup_cpuid` and then `set_sregs`. A
call in another function does not count. The guard reads every `.rs`
file in the VMM crate, needs no KVM and no build, and names the faulty
line.

What the vCPU is given is KVM's *supported* CPUID -- everything the host
advertises -- rather than a hand-built subset. That is a deliberate
choice about where the sandbox boundary sits, so it is worth stating
plainly: code running in the guest can read the host's CPU family, model
and stepping, its feature flags, its cache topology and its MAXPHYADDR.
No guest code in `src/` executes CPUID, so this changes no decision the
guest makes. It matters only to code already running there against
instar's intent -- which is to say, after a successful parser exploit --
where it offers a way to fingerprint the host and choose
micro-architecture-specific gadgets. Narrowing it is possible: the
identifying leaves (`0x1` EAX, and the brand string in `0x80000002` to
`0x80000004`) could be cleared while keeping `0x80000001` EDX.LM, which
is the only bit KVM needs here.

## A request the host cannot answer

The guest waits for a virtio request to complete with no deadline of
its own. That is the right wait -- a bound cannot be derived, because
the guest cannot tell a host that is slow from one that is stuck, and
a request cannot be cancelled once it is on the ring, so giving up
would leave the host writing into the fixed DMA buffers the next
request reuses. It does mean the host must answer every request,
including the ones it cannot serve, and in one case it does not.

**A request the host cannot serve is completed with an error status.**
A backing store that fails a read, a write or a flush -- `EIO`, a file
that shrank, a full filesystem -- produces a used-ring entry carrying
`VIRTIO_BLK_S_IOERR`. The guest's operation then fails and reports the
sector it was on, the host adds the errno it recorded, and the process
exits non-zero. This is the ordinary failure path and it is tested
both as a unit and end to end with an injected `EIO`.

**A request the host cannot *read* fails the run.** If the descriptor
chain is malformed, a descriptor names an address outside guest memory,
or a guest-memory access fails, the device has no status descriptor it
can trust, so there is nowhere to put a status byte and nothing reaches
the used ring. The guest's wait for that request can therefore never
end on its own, and the vCPU thread is inside `KVM_RUN` while the guest
spins on it, so neither thread can report the failure where it
happened.

The I/O thread hands it over instead. It records the failure in state
the run loop shares (`FatalIoError`) and signals the vCPU thread, whose
`KVM_RUN` returns `EINTR`; every run loop enters the guest through
`run_guest`, which renders the recorded failure rather than the
interruption that delivered it. `run_guest` checks for one on every
exit, not only an interrupted one, so a failure recorded while the vCPU
was already outside `KVM_RUN` cannot be lost to an exit the loop ends
on. The kick is repeated on each wake of the I/O loop while a failure
is recorded and the run loop has not read it, because a signal that
arrives in the moment before `KVM_RUN` is entered is simply lost; once
the run loop has read it the kick stops. The handler is installed with
`SA_RESTART`, which does not stop `KVM_RUN` returning `EINTR` but does
keep a late kick from failing an ordinary syscall the vCPU thread makes
afterwards, and a handler that cannot be installed is reported as a
warning, since without it the run would hang again. The vCPU-exit fallback
(`process_queue_for_device`) propagates the same error to the run loop,
so the two queue-service paths now agree; before, which one was active
decided whether the run hung or failed.

**An I/O thread that stops serving a queue fails the run too.** The
argument above is about one unreadable request, but the guest's wait
became unbounded in the same change, so anything that ends the polling
without ending the run is a hang rather than a bogus timeout. Four of
`io_loop`'s five exits used to print to stderr and return -- no devices
configured, `epoll` that could not be set up, an `epoll_wait` that
failed, and a device whose lock a panic had poisoned, which dropped the
request in silence. A panic inside `process_queue` was the fifth way:
the host build is not `panic=abort`, nothing calls `is_finished()`, and
the only use of the `JoinHandle` is `let _ = handle.join()`, so the
thread was simply gone. Each exit now records through `FatalIoError`,
and the thread is wrapped in a catch that records a panic, or a return
while `running` is still set, for any exit that does not record its own
(issue #1163).

An exit from outside the loop has no `epoll_wait` timeout left to hang
the repeat kick on, so it keeps kicking itself until the run loop reads
the failure or `stop` clears `running` -- one kick would be all such a
failure ever got, and a guest already waiting on a request would wait
for ever.

`tools/ci/check-run-guest.py` asserts in CI that every vCPU is entered
through `run_guest`, and that each function which calls `create_vcpu`
calls `run_guest` itself. It reads the whole VMM crate, as the CPUID
guard above does. Guest tests are not enough here: a loop that went back
to `vcpu.run()` works until a virtqueue cannot be read, so they can pass
over it. The guard also asserts that `run_guest` still consults the
recorded failure, since a passthrough of the same name satisfies every
call site while reporting nothing. `tools/ci/test_check_run_guest.py`
breaks each property in turn on a copy of the source and requires the
guard to notice.

Every way to reach this is an instar bug rather than anything a hostile
image can ask for: the guest builds its own descriptor chains, and the
addresses in them come from the guest's own fixed DMA pool. Image data
cannot steer it. So no fixture reaches it, and what is tested is the
mechanism rather than a trigger: that the first failure is the one
kept, and that recording one really does interrupt a thread blocked in
a syscall.

## Why the guest ops carry `#[inline(never)]`, and why the IDT is not a replacement

Several guest operation runners are marked `#[inline(never)]`; the
comments above the runners in, among others, `src/operations/amend`,
`bitmap`, `commit`, `rebase` and `bench` say why the attribute is
load-bearing. The history is issue
[#375](https://github.com/shakenfist/instar/issues/375): built for
`x86_64-unknown-none` with `opt-level = "z"` and `lto = true`, inlining
a large runner into the `extern "C"` `_start` produced a miscompiled
`_start`, and the guest jumped into the middle of an instruction, hit an
invalid opcode and -- with no IDT -- triple-faulted before doing any
work. The IDT described above is the safety net that makes a recurrence
legible; the attributes remain the primary defence. Both exist because
either alone is insufficient: the attributes stop the miscompile, and
the IDT stops a future recurrence from being silent.

Two explanations were tested and discarded before the IDT was written,
and neither is worth testing again:

- **It is not SSE without `CR4.OSFXSR`.** The guest boots with only
  `CR4.PAE` set, so an SSE instruction would `#UD`, which fits the
  symptom. But `x86_64-unknown-none` builds with `+soft-float`, and
  every guest op binary disassembles to zero `xmm` instructions.
  `CR4.OSFXSR` is irrelevant here.
- **The miscompile is intermittent, so its absence proves nothing.**
  On nightly `1.99.0` (2026-07-23) it did not reproduce even when
  forced: `#[inline(always)]` on `amend`'s `run_qcow2` genuinely
  inlines it -- the symbol disappears and `_start` grows to about
  1.7 KB -- and the op still ran correctly. The attributes were
  therefore non-load-bearing on that toolchain. That is an argument
  for keeping them, not for removing them: a bug that does not
  reproduce cannot be shown to be gone, so "remove the workaround and
  see" is not a test that can pass. The attributes come out when the
  miscompile has been reproduced and root-caused upstream, which is
  what #375 stays open for.

A standing fault-injection integration test was considered as an
end-to-end guard that the exception path still reports rather than
triple-faults, and deliberately not built: the VMM's guest setup is
duplicated per operation with no shared injection point, so the
plumbing would have cost more than the guard was worth against a
`ud2` injected by hand. The exception path is instead covered by the
host-side unit tests over `exception_name()` and the serial decoder,
and the IDT install itself runs on every guest boot, so a broken
install fails the whole integration suite rather than one test.
