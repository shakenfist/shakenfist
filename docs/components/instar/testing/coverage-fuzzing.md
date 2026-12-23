# Testing: coverage-guided fuzzing

The cargo-fuzz targets over the parser, planner and protocol crates,
and how CI runs them. Part of [testing](/components/instar/testing/).

## Coverage-guided fuzzing

Coverage-guided fuzzing uses `cargo-fuzz` (libFuzzer) to exercise the
`no_std` parser crates directly, without the full VMM/KVM stack. A
mock `CallTable` backed by fuzzer input provides the I/O layer,
allowing libFuzzer to explore malformed input space that differential
differential fuzzing cannot reach.

### Fuzz targets

50 targets across the parser, planner and protocol crates, organized
in `src/fuzz/`:

| Target | Crate | Type |
|--------|-------|------|
| `fuzz_format_detect` | shared | Buffer-based |
| `fuzz_qcow2_header` | qcow2 | Buffer-based |
| `fuzz_qcow2_l1l2` | qcow2 | CallTable |
| `fuzz_qcow2_refcount` | qcow2 | CallTable |
| `fuzz_qcow2_decompress` | qcow2 | CallTable |
| `fuzz_vmdk_header` | vmdk | Buffer-based |
| `fuzz_vmdk_extents` | vmdk | Buffer-based |
| `fuzz_vmdk_split_plan` | vmdk | Buffer-based |
| `fuzz_vmdk_sparse_extent` | create | Buffer-based |
| `fuzz_vmdk_grain` | vmdk | CallTable |
| `fuzz_vhd_footer` | vhd | Buffer-based |
| `fuzz_vhd_bat` | vhd | CallTable |
| `fuzz_vhd_parent` | vhd | Buffer-based |
| `fuzz_vhdx_header` | vhdx | Buffer-based |
| `fuzz_vhdx_metadata` | vhdx | CallTable |
| `fuzz_vhdx_parent` | vhdx | Buffer-based |
| `fuzz_raw_partition` | raw | Buffer-based |
| `fuzz_luks_header` | luks | Buffer-based |
| `fuzz_vdi_header` | vdi | Buffer-based |
| `fuzz_vdi_bat` | vdi | CallTable |
| `fuzz_fetch_protocol` | fetch-protocol | Buffer-based |
| `fuzz_parallels_header` | parallels | Buffer-based |
| `fuzz_parallels_bat` | parallels | CallTable |
| `fuzz_qcow1_header` | qcow1 | Buffer-based |
| `fuzz_qcow1_table` | qcow1 | CallTable |
| `fuzz_dmg_table` | dmg | CallTable |
| `fuzz_dmg_chunk` | dmg | CallTable |
| `fuzz_measure_calc` | measure | Buffer-based |
| `fuzz_measure_scan` | all parsers | CallTable |
| `fuzz_create_emitters` | create | Buffer-based |
| `fuzz_vhdx_fixed_bat` | vhdx | Buffer-based |
| `fuzz_resize_planners` | resize | Buffer-based |
| `fuzz_rebase_planners` | rebase | Buffer-based |
| `fuzz_commit_planners` | commit | Buffer-based |
| `fuzz_amend_planners` | amend | Buffer-based |
| `fuzz_map_iter` | all parsers | CallTable |
| `fuzz_snapshot_parse` | qcow2 | CallTable |
| `fuzz_snapshot_refcount` | snapshot | Buffer-based |
| `fuzz_check_repair` | check | Buffer-based |
| `fuzz_dd_window` | dd | Buffer-based |
| `fuzz_chs_rounded_size` | dd | Buffer-based |
| `fuzz_dd_read` | dd | CallTable |
| `fuzz_bitmap_parse` | qcow2 | CallTable |
| `fuzz_bitmap_planners` | bitmap | Buffer-based |
| `fuzz_bench_schedule` | bench | Buffer-based |
| `fuzz_qcow2_write` | qcow2-write | Sim harness |
| `fuzz_qcow2_write_growth` | qcow2-write | Buffer-based |
| `fuzz_chain_compose` | qcow2 | CallTable (multi-device) |
| `fuzz_fetch_url` | instar (VMM) | Buffer-based |
| `fuzz_fetch_address` | instar (VMM) | Buffer-based |

**Buffer-based** targets call parser functions that take `&[u8]`
directly (e.g. `QcowHeader::parse(data)`). **CallTable** targets
use the mock CallTable from `src/fuzz/src/lib.rs` to simulate
sector-based I/O from the fuzzer input. **Sim harness** targets
(only `fuzz_qcow2_write`) drive a crate's own Vec-backed simulation
harness — here `crates/qcow2-write`'s `sim` module, feature-gated
`#[cfg(any(test, feature = "sim"))]` and OFF in the production build.

The two parent-locator targets cover the differencing-image read path
that an ordinary non-differencing VHD/VHDX never reaches, and that no
other target reached either. `fuzz_vhd_parent` drives
`VhdParentInfo::parse` over the eight-entry `VhdParentLocatorTable`,
`locator_defect`'s placement rules (rejecting defective, unused or
non-Windows entries), `preferred_locator`'s precedence and ambiguity
logic (a disagreeing duplicate must resolve to ambiguous, never to a
winner), and `decode_name`'s UTF-16BE decode. `fuzz_vhdx_parent`
drives `parse_parent_locator` directly against raw item bytes —
libFuzzer cannot synthesise a valid region table, a metadata table,
and an in-item offset past the 64 KB floor by chance, so the item
parser has to be fuzzed on its own rather than reached through
`parse_metadata` — and asserts that every offset and length reachable
from a returned locator lies inside the item it came from (checked
by index, not by trusting the parser's own arithmetic), that the
locator type comes from the item's GUID rather than a field the
parser set, that a declined key stays distinguishable from an absent
one, and that linkage comparison is case-insensitive.

Both targets exist because a measurement, not a guess, showed the
gap: before these tests `VhdParentInfo::parse`,
`VhdParentLocatorTable::parse`, `VhdParentLocator::parse`,
`locator_defect`, `preferred_locator`, `decode_name`,
`parse_parent_locator` and its nine helpers were all at 0.00% region
coverage, while the targets that were already running covered
unrelated code in the same crates well — `VhdState::init` at 89.26%
and `VhdFooter::parse` at 97.96% for VHD, `parse_metadata` at 33.91%
and `read_header` at 94.44% for VHDX. After adding the targets, the
VHD functions measured 86.67%-100% and the VHDX functions
75%-100% (`value_of` and `linkage_matches` are the two below 90%).
These targets assert invariants — a defective locator never winning
selection, a disagreeing duplicate never resolving to a winner, no
offset escaping its bounds — rather than only the absence of a
panic.

The two snapshot targets (the snapshot work) cover the
streaming snapshot-table parser (`fuzz_snapshot_parse` drives
`for_each_snapshot_entry` and the planner converter against
adversarial qcow2 fragments) and the mutator primitives
(`fuzz_snapshot_refcount` dispatches one of seven ops per exec —
refcount increment/decrement/swap, the COPIED-flag walker, the
contiguous allocator, the flag helpers, and the
table-serialisation round-trip — asserting semantic invariants
such as precheck-never-mutates, inc/dec byte-identity, and
allocator containment).

`fuzz_check_repair` (the check-repair work) dispatches one
of four `crates/check` repair planners per exec — leak
reclamation, count accumulation, refcount correction, and COPIED
reconciliation — asserting sub-byte-masked containment (co-resident
refcount entries in a shared byte are preserved at widths 1/2/4),
raised/lowered/freed tally correctness, the overflow→`AmbiguousCorruption`
and bounds→`MisalignedAccess` error classifications, idempotence,
and the "correct generalises reclaim" cross-check. The COPIED
walker's deep invariants are delegated to `fuzz_snapshot_refcount`.

The two `crates/qcow2-write` targets (the qcow2-write infrastructure work) fuzz the write planner rather than a
parser. `fuzz_qcow2_write` decodes a fixture archetype (clean /
backing-present / shared-data / shared-L2 nested / owned-L2 /
zero-flag-target) at a cluster size {512, 4 KiB, 64 KiB, 2 MiB} and
runs a bounded `plan_write` / `plan_flush` sequence through the `sim`
harness, asserting the copy-on-write invariant oracle after every
operation: `max_rc < 3` (the COW corruption signature — the single
most important invariant), snapshot-shared clusters byte-preserved and
never freed, no dangling / past-EOF L1/L2 pointer, and — after a flush
— `OFLAG_COPIED` set iff refcount is exactly 1. A `WriteError` refusal
is a valid outcome, not a crash. `fuzz_qcow2_write_growth` feeds
geometry to the `growth` module's `plan_refcount_growth`, asserting no
overflow, the self-coverage invariant, and cap adherence. Both are
registered in the fast tier (`tools/ci/fuzz-tier.sh`); their bring-up
shake-out found no planner bug. (Note: `plan_refcount_growth` has a
debug-only non-convergence `debug_assert!` guard that fires only in
debug builds on out-of-envelope petabyte-scale geometry; in release it
returns `GrowthOverflow` gracefully, and production only passes bounded
geometry — softening that guard to always return overflow is a recorded
follow-up, not a bug.)

`fuzz_chain_compose` is the only multi-device target, and the only one
that reaches `read_chain_virtual_cluster` — the backing-chain compose
path. Every other CallTable target serves one input device, so the
chain walk (the loop over devices, the descent into the device behind
one that does not hold a cluster, and the zero-fill at the bottom of a
chain) was unreachable rather than merely unexplored:
`fuzz_qcow2_l1l2`, which covers `cluster_lookup` at 93.67%, measured
0.00% region coverage on `read_chain_virtual_cluster`.

It opts the mock CallTable into a multi-device mode with
`instar_fuzz::set_fuzz_devices(&[child, parent])`, which installs one
buffer per device index. The mode is opt-in, and a target that never
calls it sees one input device backed by the single `set_fuzz_input`
buffer exactly as before — the default every other target depends on.
`set_fuzz_input` turns the mode back off, so a target using both calls
them in that order.

The target builds a `ChainConfig` as a Rust struct rather than
decoding one from bytes (`init_chain_states` and
`read_chain_virtual_cluster` both take `&ChainConfig` directly, so the
serialised form the host writes to guest memory is not on the path
under test), varies the declared segmentation across the three shapes
`init_chain_states` distinguishes — one chain of two, two chains of
one, and a segmentation that tiles nothing — and asserts four
invariants rather than the absence of a panic:

1. A read that reports success filled the whole buffer. Checked by
   reading the same span twice from two different sentinel prefills
   and requiring the results to agree: a byte the reader never wrote
   keeps whichever sentinel it started from, which no single sentinel
   could prove because any byte value is one an image could
   legitimately contain.
2. `init_chain_states` reporting success never leaves a device the
   reader needs state for uninitialised.
3. A device with no state refuses rather than serving its own zeros.
   This is the shape of a differencing child composed against a parent
   that was never resolved, which exits 0 with the parent's data
   replaced by zeros.
4. A device behind the child never overrides a byte the child holds,
   checked by comparing the composed read against the same span read
   as the child alone.

`fuzz_fetch_url` and `fuzz_fetch_address` are the only targets that
cover code in the privileged process rather than in a parser crate, and
the only ones that reach their subject by including its source with
`#[path]`: the VMM is a binary crate with no library target, so there is
nothing for the fuzz crate to depend on, and a copy of either module
would be a test of the copy. Both are in the fast tier.

`fuzz_fetch_url` feeds arbitrary text to the `http`/`https` URL parser
under both schemes and asserts what the parse hands the fetcher, which
composes no part of a request itself: the request target is in origin
form and within the protocol's bound, the host is lowercased, within 255
bytes and carries none of the URL syntax that surrounded it, every
string is printable ASCII so nothing can end a request line or start a
header, the `Host` header spells the host and port as a second statement
of the rule agrees it should, the canonical URL the parse prints parses
back to the same target, and a query is replaced by the redaction marker
in both the redacted URL and the `Debug` form.

`fuzz_fetch_address` classifies arbitrary addresses in both families
against the deny list applied after resolution and before any
connection. Its property is not the absence of a panic but that an
address the classifier accepts is never in a denied class, checked
against a second statement of the same registry written as prefix
arithmetic over the address as one integer where the module works from
octets, segments and the standard library's predicates; the
disagreement is a crash in either direction, so a mask that widened is
caught as well as one that narrowed. Because sixteen random bytes never
land in the IPv4-in-IPv6 embeddings or the tunnel ranges — the half of
the list an attacker's answer reaches when nothing in the IPv4 half sees
the address — each of those prefixes is also filled with the fuzzer's
own host bits. The target also asserts that the loopback escape hatch
forgives loopback and nothing else, and that a refusal never repeats the
address a resolver chose. It reads the escape hatch from the
environment, as the shipped path does, and never sets it: the variable
is process-global, so a target whose property depended on its value
would be a target that asserted less when the shell that started it had
set it.

`fuzz_vmdk_extents` and `fuzz_vmdk_split_plan` are the read and write
sides of a multi-extent VMDK descriptor, and neither surface was
reachable from any other target: `fuzz_vmdk_header` covers the binary
header and the older key=value descriptor walk, while
`parse_descriptor_extents`, `parse_extent_line`, `split_layout` and
`build_split_descriptor` had inline unit tests only.

`fuzz_vmdk_extents` hands the parser `String::from_utf8_lossy` of its
input, which leaves valid UTF-8 untouched and replaces only invalid
sequences, so one parse reaches both the bytes libFuzzer chose and
arbitrary bytes. Beyond the absence of a panic it asserts that a successful parse holds at most `MAX_EXTENTS` extents
with every index below `len()` populated, that the whole-descriptor
walk and the single-line entry point agree field for field on every
extent line, and that an empty filename only ever belongs to a `ZERO`
extent. `ParsedExtents` hands out slices borrowed from the descriptor
text, so every accessor is read and the filename is walked byte by
byte: a miscounted slice has to be touched to fault.

`fuzz_vmdk_split_plan` goes at the emitter in the `vmdk` crate rather
than at `plan_vmdk`, which refuses both split subformats because split
create writes several files from a host-plus-guest path rather than one
`MetadataPlan`. Its oracle is the round trip: emit a descriptor with
`build_split_descriptor`, read it back with `parse_descriptor_extents`,
and require the extent count and every per-extent sector count to agree
with the `SplitLayout` that produced them. That needs no qemu, no
pinned baseline and no file on disk, and it is the check neither side's
unit tests can make. Each extent must read back under the name the
emitter's naming rule gives it, the one the differential fuzzer's info
normaliser relies on. It also asserts the emitter's snprintf semantics
— a half-sized buffer reports the same length as an empty one, and
holds only bytes the full emit wrote at the same place, since the
emitter skips a field that does not fit rather than writing part of it
— and the layout's own arithmetic: the CHS cylinder count, and that the
extents tile the disk exactly with no short extent in the middle and no
zero-length extent on the end. Both
documented refusals are outcomes rather than failures, each asserted
against the layout that must produce it: `NoExtents` for a zero-extent
layout, `TooManyExtents` past `MAX_EXTENTS`.

The virtual size that target draws is bounded a little above
`MAX_EXTENTS` worth of extents, and must stay bounded. Both of the
emitter's passes cost one iteration per extent, measuring as well as
writing, and nothing inside it bounds the count: a size of `u64::MAX`
yields 2^33 extents and hours of work in the measuring call alone. An
unbounded draw would not crash, it would hang, and a libFuzzer timeout
is filed as a crash against whatever input happened to be in hand. The
target also draws extent names only from a safe alphabet, because the
emitter copies the name verbatim into a quoted field and documents that
refusing one which is not UTF-8 or that holds a `"`, CR or LF is the
caller's obligation — `vmdk_flat_extent_path` in the host is where that
rule lives, and feeding such a name here would assert the opposite of
the contract.

`fuzz_vmdk_sparse_extent` covers the other half of split sparse create:
`plan_vmdk_sparse_extent`, which plans one extent's metadata where
`plan_vmdk` plans a whole file. Its oracle is agreement with
`vmdk::sparse_geometry` rather than a re-parse, because a 2 GiB
extent's `minimum_file_size` is past `fuzz_create_emitters`' 16 MiB
re-parse cap and because the geometry is what the planner builds all
three of its writes from. Every header field is read back at the public
offsets and compared with the geometry's, and every grain directory
entry against the formula the geometry documents — entry `k` of a copy
is that copy's own tables offset plus `k` table-sectors, which is what
makes the two copies differ and what a plan that filled one copy twice
would get wrong. The writes must be three, ascending and disjoint: a
plan whose directory write overlapped its header would produce an image
no reader could notice was wrong.

Its capacity is bounded for the same reason the split target's virtual
size is, and the unbounded draws are paired with a fixed small scratch
slice. A capacity of 2^40 sectors at the 4 KiB grain needs 2^28 grain
tables, so a gibibyte of grain directory twice, which the target itself
would have to allocate before the planner could fill it: unbounded
draws would swap rather than crash. The small-scratch pairing reaches
the overflow and `ScratchTooSmall` arms without asking for the memory.

### Running locally

```bash
# Inside the instar-build container:
cd src/fuzz

# Run a single target for 60 seconds
cargo fuzz run fuzz_qcow2_header -- -max_total_time=60

# Run with specific corpus
cargo fuzz run fuzz_qcow2_header corpus/fuzz_qcow2_header/

# Minimize a crash
cargo fuzz tmin fuzz_qcow2_header artifacts/fuzz_qcow2_header/<crash>

# Generate coverage report
cargo fuzz coverage fuzz_qcow2_header
```

Per-function coverage — which functions a target actually reached, not
just a total — comes from `make fuzz-coverage`, which runs the same
coverage build inside the devcontainer and renders the report with
`llvm-cov`:

```bash
make fuzz-coverage FUZZ_TARGET=fuzz_vhd_parent
make fuzz-coverage FUZZ_TARGET=fuzz_vhd_parent FUZZ_COVERAGE_FILTER=locator
```

A filter narrows the report to matching function names across every
crate; `FUZZ_COVERAGE_SOURCES` narrows the files. This exists because a
target that runs clean while reaching none of the code it claims to fuzz
looks, from the outside, exactly like a target that found no bug. It
does not use `cargo cov` to render: cargo-fuzz 0.12 passes
`--no-default-features` to a clap parser that rejects it and panics.

### Corpus seeding

The seed corpus is extracted from `instar-testdata` using:

```bash
python3 scripts/extract-fuzz-corpus.py --testdata /path/to/instar-testdata
```

This copies test images into per-target corpus directories under
`src/fuzz/corpus/`, filtered by format. Header-only targets receive
truncated copies. Hand-crafted minimal valid inputs are also generated
for each format.

It additionally **restores the accumulated corpus** pushed by prior
nightly runs. Each nightly run pushes coverage-increasing inputs to
`instar-testdata/custom/fuzz-corpus/<target>/`; on the next run those
entries are copied straight back into `corpus/<target>/` *by target
name* (`restore_pushed_corpus()`), so coverage compounds across runs.
This matters most for the targets whose inputs are not recognizable
image formats — the window-math, CHS-geometry and planner fuzzers —
which would otherwise re-seed cold every night because format-based
routing cannot place their entries. Entries are content-addressed, so
restoration is idempotent.

### CI integration

The CI workflow (`.github/workflows/coverage-fuzz.yml`) runs:
- **Nightly** at 04:00 UTC, all targets, with **tiered per-target
  durations** (see below).
- **PR validation:** single-target smoke test when fuzz/parser code
  changes.
- **Manual dispatch:** configurable duration and target selection.

There is no post-merge run, on purpose. One used to fuzz every target
for 15s after each push to `develop` that touched `src/`, and it cost
about 75 minutes of an `xl` runner per merge -- corpus seeding and the
build, not the fuzzing -- from the pool the merge queue waits on, for a
strictly weaker copy of the nightly. It last found anything in August
(#485 and #492, one `fuzz_rebase_planners` crash twice). A merged change
that crashes a target is found by the next nightly instead, within a
day.

#### Tiered nightly durations

The nightly run's wall-clock budget is **what is left of the 480-minute
job timeout** once the targets are built, less 30 minutes held back for
the corpus push and everything after it, and never more than 450
minutes. The job records its deadline in its first step, and
`tools/ci/fuzz-tier.sh budget` turns that into seconds after the build.
Rather than splitting the budget evenly, the run plan is computed by
`tools/ci/fuzz-tier.sh plan`: the fast-saturating targets (pure window
math, CHS rounding, and the planner/emitter crates) take a short fixed
slice (300s — they reach steady coverage in well under a minute), and
the deep parser/format targets split the remainder. To see what that
gives each target today, for the full 450 minutes, ask the script
rather than this page:

```bash
tools/ci/fuzz-tier.sh plan 27000 300 $(ls src/fuzz/fuzz_targets | sed 's/\.rs$//')
```

It prints one `<target> <seconds>` line per target: 300 for each
fast-tier target, and an equal share of the rest for each deep one. A
plan never sums to more than its budget: a budget too
small for every target's fast slice is shared equally instead, with a
warning. `tools/ci/test-fuzz-tier.sh` asserts both, in `ci-tooling`.

The budget used to be a fixed 450 minutes, which left 30 for setup and
the push, and that is #519 twice over. In August the push alone took
22 minutes and the job died in it. In October setup grew instead:
seeding the corpus went from two minutes to twenty-five once the job
read testdata from the dependencies disk, because it reads every
accumulated corpus entry and those reads are cold there, where a fresh
clone had just left them in the page cache. The job then died in the
fuzzing step on seven nights out of nine, before the push ran at all.
Sizing from the deadline makes slow setup cost fuzzing time rather than
the night's corpus; the job summary records the budget each night got.

The plan is made before anything is fuzzed, so each target is also
clamped to the deadline as it starts: `fuzz-tier.sh budget` is asked
again, with that target's planned duration as the cap. Time an earlier
crash spent being minimised and reported comes out of the targets after
it, rather than out of the push, and a target with nothing left is
skipped with a warning (not run with `-max_total_time=0`, which
libFuzzer reads as no limit). The job summary counts the targets
shortened and skipped.

This is one of two levers for keeping per-target time useful as the
target count grows; the other is corpus persistence (see *Corpus
seeding*). **When the deep-tier share computed by `fuzz-tier.sh` falls
to the fast-tier floor (~300s), stop cutting time and shard the targets
across multiple CI jobs instead.** Sharding only adds real throughput
if the self-hosted runner pool has spare physical cores during the
nightly window, since each libFuzzer target pins a core — confirm core
availability before adding jobs.

#### The VHDX fixed-BAT targets

`fuzz_create_emitters` draws both VHDX subformats and both
`block_state_zero` values, and asserts invariants over the fixed BAT it
fills (numbered 6 to 10 in the source): the entry count matches the
layout; a payload entry is in the state asked for and its offset lies
inside the payload region; offsets strictly increase; the offset an
entry encodes is a whole number of MiB, asserted on the entry's bits;
and a sector-bitmap slot is zero.

`fuzz_vhdx_fixed_bat` drives `vhdx::fill_fixed_bat` directly, at
arbitrary layouts, index ranges and buffer sizes, which the emitter
target reaches only through a bounded window. It is also the target
that holds each offset to the exact place qemu's forward map
(`vhdx_create_bat` and `vhdx_block_translate`, `block/vhdx.c`) gives
that block, inverted from the BAT index independently of the filler's
own arithmetic — a stronger oracle than the emitter target's region
membership, and the one that catches a map right about its shape and
wrong about which block an index belongs to.

Run either by hand with the Makefile, which uses the devcontainer:

```bash
make fuzz-build FUZZ_TARGET=fuzz_vhdx_fixed_bat
make fuzz-run FUZZ_TARGET=fuzz_vhdx_fixed_bat FUZZ_DURATION=120
make fuzz-coverage FUZZ_TARGET=fuzz_vhdx_fixed_bat
```

#### Keeping the registration lists honest

Adding a target means editing several places by hand, and the
`TARGETS=(...)` array in `coverage-fuzz.yml` is the one that fails
silently: a target missing from it is never fuzzed in CI at all, while
its row in the table above keeps claiming it is.
`tools/ci/check-fuzz-targets.sh` fails the `check_paths` job unless the
`.rs` basenames, the `[[bin]]` names in `src/fuzz/Cargo.toml` and that
array name exactly the same set. `FAST_TIER` in `fuzz-tier.sh` is
checked as a subset rather than for equality, since an unlisted target
legitimately defaults to the deep tier. The guard needs no docker, no
cargo and no testdata, and `tools/ci/test-check-fuzz-targets.sh` proves
it still fails when one list loses an entry.

The same guard checks the three sentences that state how many targets
there are against the `.rs` files: "N targets across the parser, planner
and protocol crates" above, "N fuzz targets cover all parser crates" in
[development/ci.md](/components/instar/development/ci/) and "has grown to **N targets**" in
[security-audits.md](/components/instar/security-audits/). Reword one and the guard fails
until its pattern in `DOC_COUNTS` is updated too. It runs in
`check_paths` rather than `ci-tooling` because a docs-only pull request
skips `ci-tooling`, and the `fuzz-target-counts` pre-commit hook runs it
locally.

#### Crash reporting

Crashes are minimized with `cargo fuzz tmin` and filed as GitHub Issues
with the `security-audit` label immediately when found, by
`tools/ci/report-fuzz-crash.sh`. Minimization gets at most two minutes a
crash, and never time the corpus push needs before the job's deadline;
the limit is a `timeout` on the `docker run` client, with `--init` so
the signal it forwards ends the container, since a timeout inside it
would kill `cargo` and leave libFuzzer holding the log pipe open. A
crash out of time is reported as found. New corpus entries are pushed to
`instar-testdata/custom/fuzz-corpus/` after nightly runs, and restored
by target name on the next run so coverage compounds.

**The corpus push must stay cheap, and it is the step that decides
whether a night counted.** `tools/ci/push-fuzz-corpus.sh` adds files to
a repository it never wants to read: instar-testdata is ~12 GB with
LFS-backed fixtures, and `custom/fuzz-corpus/` alone is ~2.7 GB across
~560,000 entries. A plain `git clone` of that, followed by a per-file
walk of both trees, measured **22 minutes** — against the 30 minutes of
headroom `NIGHTLY_BUDGET_SECONDS` (450 min) leaves under the job's
480-minute timeout, which also has to cover setup. Five of six
scheduled runs in August were killed mid-push and threw away the corpus
they had just spent seven hours building (#519). The script therefore
clones with `--filter=blob:none --sparse` and reads the committed entry
names out of `git ls-tree`, so no corpus blob is ever fetched, and
copies only the entries `comm` says are new. If you change it, keep
two invariants: the index must stay fully populated (a `--no-checkout`
clone would make the commit *delete* every fixture in the repository),
and staging must use `git add --sparse`, because the corpus paths lie
outside the checked-out cone and plain `git add` refuses them. Both are
asserted by `tools/ci/test-push-fuzz-corpus.sh`, which runs against
local repositories in the `CI tooling guards` job. The step also
carries its own 20-minute `timeout-minutes`, so a future regression
fails loudly instead of eating the job.

**No GitLab token may be written into the testdata tree.** The nightly
seeds its corpus from that tree and pushes what the fuzzer keeps back
into instar-testdata, whose disk every instar runner mounts. From April
to September 2026 the push token travelled in the tree's remote URL,
the seed walk read `.git/config`, and eight corpus entries carrying the
token were pushed (shakenfist/shakenfist#4714). The token was rotated
and the entries removed. Now `tools/ci/prepare-testdata.sh` and
`tools/ci/verify-corpus-push-token.sh` keep the remote URL clean and
hand the token to git and git-lfs through a credential store on tmpfs,
set up by `tools/ci/gitlab-credential.sh` and removed on exit.
`push-fuzz-corpus.sh` refuses to push any new entry that contains a
credential URL (`oauth2:…@`), naming the files but never their
contents. `test-prepare-testdata.sh` and `test-push-fuzz-corpus.sh`
assert both.

These rules make that reporting safe, most of them learned from a month
of silently broken nightlies:

- **The log excerpt is bounded in bytes, and never travels on a command
  line.** `cargo fuzz` prints the failing input as a `std::fmt::Debug`
  dump on a *single* line, so with `-max_len=4194304` one crash can
  produce a 370KB log line. The excerpt is therefore clipped per line
  (`cut -b`), then per line count, then per byte, scrubbed to valid
  UTF-8, and handed to `jq` with `--rawfile`. The original code passed a
  `tail -30` through `jq --arg`, and an 81KB crash input in
  `fuzz_rebase_planners` made that a 371KB argv entry — over Linux's
  128KiB `MAX_ARG_STRLEN`, so `jq` exited with "Argument list too long".
- **A reporting failure is never fatal to the run.** The fuzz step runs
  under `bash -e`, so that `jq` failure aborted the whole step at the
  first crash: 21 of the 40 targets were never fuzzed, no issue was
  filed, and the corpus push was skipped — every night from 2026-07-16
  to 2026-08-11. Reporting failures are now counted and warned about
  per target, and the loop continues to the remaining targets. The
  failure is raised by a final `Fail on unreported crashes` step that
  runs with `if: always()` *after* the corpus push and the log upload,
  so an unreportable crash still turns the run red without costing the
  night's corpus — and without hiding the artifacts that are the only
  remaining way for that crash to reach a human.
- **Anything read out of a fuzz log is treated as hostile bytes.** Both
  the excerpt and the signature are NUL-stripped, length-bounded and
  re-encoded with `iconv -c`, because a panic message can itself carry
  fuzz data and `jq` — like the GitHub API — rejects invalid UTF-8. Log
  scraping uses `grep -a`: without it `grep` decides a log containing
  raw mutated bytes is binary, prints nothing, and every such crash
  silently degrades to a signature of `unknown crash`.
- **The excerpt is windowed on the crash, not on the end of the log.**
  A real `cargo fuzz run` failure prints the panic, then ~30 stack
  frames, the `SUMMARY`, the artifact path, the Debug dump and
  cargo-fuzz's reproduction block. In the 379KB log that motivated this
  change the panic is line 30 of 91, so a `tail -n 30` window starts at
  line 62 and contains no panic line and no panic message at all. The
  window is five lines before the first `panicked at`/`SUMMARY:` and 25
  after, trimmed from the *end* so the panic survives the byte cap; with
  no such line to anchor on — a build failure, a truncated log — it
  falls back to the tail.
- **The same crash is not refiled every night.** Since the run no longer
  stops at the first crash, a recurring crash would otherwise file one
  issue per target per night, and the `security-audit` queue is worked
  through by hand. An open `security-audit` issue whose title matches
  the target *and* whose body carries the same `dedup_key` gets a
  comment instead of a duplicate. A lookup that fails falls through to
  filing, because a duplicate issue is a much smaller problem than an
  unreported crash; `--no-dedup` forces that behaviour by hand.

The signature is the first `panicked at`/`SUMMARY:` line *and the line
after it*: Rust prints the location and the message separately, and
`panicked at fuzz_rebase_planners.rs:278:17` on its own does not
identify a crash.

Dedup matches on `dedup_key` rather than on that signature, because a
panic message interpolates the fuzz-derived values that provoked it —
the real crash behind this change reads `Write patch 0
(72057594037927944..72057594037928200) exceeds total_file_size
(281076066929798)`. Two inputs hitting one assertion produce two
different signatures, so exact matching would file a fresh issue every
night for a single bug. The key is the location plus the
message with standalone numbers collapsed to `N`. Digits *inside*
identifiers are left alone, so `qcow2` and `qcow3` do not merge: a
duplicate issue is only noise, whereas two different bugs sharing one
issue loses a crash. For the same reason the `file:line:col` is never
normalized — two assertion sites in one file stay two issues — but the
thread id in `thread '<unnamed>' (47) panicked at …` is dropped, since
it varies run to run.

Not every fuzz failure is a Rust panic. An OOM, a timeout or a deadly
signal anchors on libFuzzer's `SUMMARY:` line instead, and the line
after *that* is the `MS:` mutation line, which ends in a per-input
`base unit: <hex>`. Hex survives digit collapsing, so for a
SUMMARY-anchored failure the key is the `SUMMARY:` line alone;
including the `MS:` line would give every recurring OOM a new key and a
new issue every night. Issues filed before `dedup_key` existed are
still matched on their `signature`.

Run the reporter by hand against a downloaded `coverage-fuzz-logs`
artifact to check what an issue would say, without filing anything:

```bash
tools/ci/report-fuzz-crash.sh fuzz_rebase_planners \
    src/fuzz/artifacts/fuzz_rebase_planners/crash-<hash> \
    coverage-fuzz-logs/fuzz_rebase_planners.log --dry-run
```

`tools/ci/test-report-fuzz-crash.sh` exercises the reporter against
synthetic logs — the 370KB single line, raw mutated bytes, a missing
log, a missing crash file, and the dedup decisions with a stubbed `gh`
— and asserts the emitted body still carries the fields a triager
needs first. Its fixture reproduces the *layout* of a real libFuzzer
log, not just its content, because an earlier ten-line fixture let a
tail-anchored excerpt look correct while on a real log it captured 28
stack frames and no panic.

Both suites run on pull requests in the `ci-tooling` job, and need only
bash and `jq`:

```bash
tools/ci/test-report-fuzz-crash.sh
tools/ci/test-pick-fuzz-artifact.sh
```

#### Choosing which artifact to report

`tools/ci/pick-fuzz-artifact.sh` decides which file in
`src/fuzz/artifacts/<target>/` is the reproducer. It used to be inline
YAML in the workflow, which is where two of the three bugs behind the
broken month were hiding, so it is a script with tests now.

Do not pass `-max_len` to `cargo fuzz tmin`: it supplies its own, and a
second one trips libFuzzer's `assert(MaxInputLen == 0)`, so
minimization fails and leaves a 0-byte `minimized-from-*` artifact
behind — which an unsorted `find | head -1` would then happily report as
the reproducer for a later crash. The picker therefore skips
`minimized-from-*` when choosing what to minimize, and afterwards is
asked separately for the non-empty `minimized-from-*` that `tmin`
produced; without that second step the issue would quote the size of,
and the reproducer point at, the original large artifact, and
minimization would cost CI time without improving anything.

The empty-file filter applies *only* to `minimized-from-*`, where an
empty file means `tmin` failed. A 0-byte `crash-*` is a real crash —
libFuzzer writes one when a target panics on the empty input — and
filtering it out would send the workflow down its no-artifact branch,
filing nothing and telling the reader to go and check the build.

Artifacts are taken in an explicit order of preference — `crash-`,
`oom-`, `leak-`, `timeout-`, `slow-unit-`, then anything else — rather
than by sorting the names. Lexicographic order happens to put crashes
first, but it also puts `slow-unit-` ahead of `timeout-`, and libFuzzer
writes a `slow-unit-` file for any input over 10s (its default
`-report_slow_units`). Since these targets run against 4MB inputs, a
slow unit can easily be sitting in the directory when a real timeout
arrives, and the reported reproducer would then be the wrong file.

### Fixing fuzzer findings

Fuzzer crashes and differential divergences become `security-audit`
GitHub issues automatically (`tools/ci/report-fuzz-crash.sh`, called
from `coverage-fuzz.yml` and `differential-fuzz.yml`). They are fixed
by hand in interactive sessions.

The crash input itself is not in the issue. The `reproducer` field
`report-fuzz-crash.sh` writes is a `cargo fuzz run` command naming
`artifacts/<target>/<basename>`, and those bytes exist only in the
`coverage-fuzz-logs` artifact of the run the `ci_run` field links,
which `coverage-fuzz.yml` uploads with a 90-day retention. So an issue
older than 90 days carries a stack trace, a signature and a log
excerpt, but no input to replay: it has to be fixed from the trace, or
the crash re-found. There is also no make target that replays a single
input.

#### Why the fixing is not automated

A scheduled workflow did attempt the fix itself, until September 2026.
It picked the oldest eligible `security-audit` issue, branched from
`develop`, handed the issue to Claude Code, and opened a pull request
if the build and the core tests passed. It was measured and withdrawn,
and its machinery was deleted; the *reporting* half above is what was
kept. Four reasons, in the order they weigh:

- **The review was where the value was.** The one pull request the
  loop produced still needed a full human review round, and that
  review found both a wrong premise in the generated fix and a live
  defect the fix had missed. An autonomous fixer earns its keep when
  its output can be accepted without close reading, and a parser bug
  found by a fuzzer has to be read closely whoever wrote the fix. The
  premise is in tension with the domain, independently of any defect
  in the machinery.
- **The safety boundary could be rewritten by what it constrained.**
  The helper that decided what to stage was invoked by relative path
  out of the checkout the model had just edited, and modifying a
  tracked file was always permitted, so repairing its particular
  defects would not have made it a boundary. Two of those defects were
  measured against the real script: `git add -N` defeated all three of
  its refusals, because an intent-to-add entry is listed by neither
  `git diff --cached --diff-filter=A` nor `git ls-files --others`; and
  nothing in the loop ever inspected `HEAD`, so a commit the model
  made itself was pushed, and the retry's `reset`/`clean` did not undo
  it.
- **The orchestration could not be tested.** A single invocation of
  the staging helper was well pinned by its own tests, but the
  cross-attempt sequence -- refuse, read the refusal list, delete
  those paths, re-snapshot, invoke again -- existed only in workflow
  YAML, which no test reaches, and that is where two of the three bug
  classes that actually bit the loop lived.
- **There was no backlog.** Two open `security-audit` issues at the
  time, against 30 closed, 29 of them fixed by hand anyway.

The run count is the weakest of the arguments, and is recorded here so
that it is not leaned on: the loop ran 60 times and produced one pull
request, but 58 of those runs were made by a version that could not
have produced one under any circumstances, because it never checked
out `instar-testdata` and so could never pass its own verification
step. In the two days it was functional it went one for one. The fair
statement is that the sample is one, and the three arguments above do
not depend on it.

Two things the loop did badly are worth knowing before anything of
this shape is proposed again. Its pull requests said "verified" when
all that had been verified was that the build and the core tests
passed -- the reproducer was never executed, for the reason given
above. And every attempt exhausted its turn budget (31 of 30, 31 of
30, then 41 of 40), so the commit summary, which the prompt asked for
last, was never emitted and every message fell back to a generic one.
Raising the budget did not help; the model did more work and still ran
out.
