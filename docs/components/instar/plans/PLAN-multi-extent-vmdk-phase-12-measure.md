# Multi-extent VMDK phase 12: measure

## Status: In progress

## Prompt

Plan the next phase of the multi-extent VMDK plan, which is phase 12:
`measure` for the two `twoGbMaxExtent` subformats. Phase 11 landed
`convert` for both of them on 2026-12-14 as `16abd783`, and its own
plan and the rewritten refusal tests both say that `measure` still
refuses both spellings and that phase 12 owns lifting that.

## Planning effort

**High.** Not because the arithmetic is hard -- it is a sum over
extents and every term of it already exists in a crate the guest
already links -- but because the phase has no oracle. qemu-img cannot
measure VMDK at all, so nothing outside instar can say whether an
answer is right, and the standard of correctness has to be chosen
rather than copied. Choosing it wrongly ships a confident wrong
number, which is the worst failure mode a prediction command has.

Review effort: high, for the same reason.

## Scope

In:

- `measure -O vmdk` for `twoGbMaxExtentFlat` and `twoGbMaxExtentSparse`,
  by both spellings -- `-o subformat=` and `--subformat`.
- The size model for both, in `src/crates/measure`.
- Closing the guest-side fallback that currently maps any unrecognised
  subformat number to `monolithicSparse`.
- A self-consistency oracle: a test that compares what `measure`
  predicts against what `create` and `convert` actually write.
- `docs/measure.md`, and the master plan corrections this plan's survey
  forced.

Out, each with its reason:

- **The source-side refusal.** `measure` refuses a VMDK *descriptor
  source* -- `monolithicFlat` or either `twoGbMaxExtent` subformat --
  in a host-side pre-check, `peek_is_vmdk_descriptor`, before the guest
  starts (`docs/measure.md:221-228`, `docs/map.md:366-384`). That is a
  different mechanism from anything this phase touches: it is on the
  input path, it is shared with `map`, and what it needs is
  `measure`'s source scanner taught the chain config's extent table.
  Lifting it is its own piece of work. It has no issue, and this phase
  files one (decision 6).
- **#845's baseline regeneration.** See decision 7: the intent cites it,
  and it is about source fixtures for raw and qcow2 targets, not about
  this phase.
- **New qemu pins.** There is nothing to pin; see decision 1.
- **`check` and `resize`**, which are phase 13.
- **The output-extent newtype**, #1036, still open from phase 10.

## What the survey found

The intent for this phase is three sentences at
`docs/plans/PLAN-multi-extent-vmdk.md:1068-1071`. It makes two factual
claims. One is false, the other is aimed at the wrong hazard, and it
omits the only thing in the phase that can silently produce a wrong
answer.

### There is no qemu oracle, and there cannot be one

The intent says to measure "against the phase 1 baselines". The
baselines hold no measure data, and no mechanism exists to make any,
because **qemu-img cannot measure VMDK at any version**. Measured by
the management session against the pinned static builds, and
independently by the survey:

```
$ qemu-img measure -O vmdk --size 1G
qemu-img: Block driver 'vmdk' does not support size measurement
rc=1
```

Identical at 6.0.0, 10.0.7 and 10.2.0 from
`instar-testdata/qemu-img-binaries/x86_64/<v>/qemu-img`, and on the
host's own 10.0.13. Identical for both `twoGbMaxExtent` subformats and
for plain `monolithicSparse`; `vpc` and `vhdx` are refused the same
way. `tests/golden/qemu-create-pins.json` contains the string
`measure` zero times. `tests/helpers/qemu_pins.py:202` has a `measure`
key, but it is a false friend -- it selects which file to `stat` for
the preallocation cases, and has nothing to do with `qemu-img
measure`. The only measure baselines anywhere are
instar-testdata's `expected-outputs/measure-{human,json}/`, read at
`tests/test_measure.py:770-778`, and they cover raw and qcow2 targets
only.

`docs/measure.md:114` already says this in as many words -- "qemu-img
cannot measure these formats at all, so there is no qemu-img answer to
compare with". The master plan does not know it.

So this phase is not parity work, and the sentence is corrected at
source.

### The real hazard is a silent fallback in the guest

`src/operations/measure/src/main.rs:282-286`:

```rust
subformat: match c.vmdk_subformat {
    1 => VmdkSubformat::StreamOptimized,
    2 => VmdkSubformat::MonolithicFlat,
    _ => VmdkSubformat::MonolithicSparse,
},
```

This is phase 10's shape exactly, and the intent does not mention it.
Subformat 3 or 4 reaching the guest is measured as `monolithicSparse`
and reported with exit 0. The numbers are not hypothetical: `create`'s
own `-o` parser already assigns them at `src/vmm/src/main.rs:22194-22195`
(`twoGbMaxExtentSparse` → 3, `twoGbMaxExtentFlat` → 4), on the same
`vmdk_subformat` config byte, so the phase inherits the numbering and
cannot choose a safer one.

### The three host refusals are a chain, not three independent arms

| # | Site | Kind | Exit |
|---|------|------|------|
| 1 | `src/vmm/src/main.rs:12420-12425` | clap `value_parser` on `MeasureArgs.subformat` | 2 |
| 2 | `src/vmm/src/main.rs:22696-22703` | `run_measure`'s `--subformat` match, `other =>` | 1 |
| 3 | `src/vmm/src/main.rs:21858-21869` | `parse_o_options`' `("vmdk","subformat")` arm, `_ =>` | 1 |

The order matters. `run_measure` runs the `--subformat` match first and
*then* applies the `-o` override (`main.rs:22704-22706`):

```rust
let mut vmdk_subformat: u8 = match args.subformat.as_str() { ... };
if let Some(v) = overrides.vmdk_subformat {
    vmdk_subformat = v;
}
```

So the `-o` path does not pass through refusals 1 or 2 at all. Lifting
refusal 3 alone puts 3 or 4 straight into the config byte and into the
guest's fallback. They widen together, in one step (decision 5).

Note the two `-o` parsers are entirely separate: `parse_o_options` for
measure (`main.rs:21858`, three subformats) and
`parse_create_o_options` for create and convert (`main.rs:22190`, five).
Nothing is shared between them. `CreateArgs.subformat`
(`main.rs:12521-12523`) already lists all five; measure's list is the
odd one out.

### The multi-file question is already answered, and the test docstring is wrong

`tests/test_create_vmdk_split_sparse.py:865-867` says measure "has no
answer for a subformat whose cost is spread over a set of files rather
than being one". That is false today, for a subformat that already
ships. `monolithicFlat` is a two-file layout, and
`src/crates/measure/src/lib.rs:758-773` measures it as the sum of both:

```rust
/// Two-file layout (descriptor + extent), but for measurement we report the
/// sum of both files so the result is the total disk consumption.
```

So the semantic is established, not chosen (decision 2), and the
docstring is corrected at source when the test is rewritten.

### The 512-byte descriptor bound breaks on a split image

`measure_vmdk_flat` bounds the descriptor at one sector, "an upper
bound since in practice the descriptor is a short text file smaller
than one sector". That holds for one extent and fails for a split
image. Rendered from the pinned descriptors in
`tests/golden/qemu-create-pins.json`:

| case | extents | descriptor bytes | within 512? |
|---|---|---|---|
| `vmdk-multi-flat-1M` | 1 | 311 | yes |
| `vmdk-multi-flat-5G` | 3 | 386 | yes |
| `vmdk-multi-flat-21G` | 11 | **658** | **no** |

The bound is crossed somewhere around the eighth extent, and at the
64-extent ceiling a descriptor is some 2.7 KB. Reusing
`measure_vmdk_flat` for split-flat would therefore under-report, which
is the one direction a `required` figure must never go. Decision 3.

### What is already in reach

The arithmetic needs no new dependency, no ABI change and no host
work:

- `vmdk::split_layout` (`src/crates/vmdk/src/lib.rs:417`),
  `SplitLayout` (`:370`), `SplitKind` (`:355`) and
  `SPLIT_EXTENT_SECTORS = 4_194_304` (`:342`) are all `pub` and behind
  no feature gate -- `src/crates/vmdk/Cargo.toml` makes only
  `decompress` optional.
- `vmdk::sparse_geometry` (`src/crates/vmdk/src/geometry.rs:239`) gives
  `overhead_sectors` per extent.
- `src/crates/measure/Cargo.toml` already depends on
  `vmdk = { path = "../vmdk", default-features = false }`, and
  `src/crates/measure/src/lib.rs:558` already reaches into it for
  `vmdk::DEFAULT_NUM_GTES_PER_GT`.
- The config byte already carries the subformat; `create` already puts
  3 and 4 in it.

Host-side `layout_output_extents` (`src/vmm/src/main.rs:6403`) is *not*
what measure needs -- it computes device offsets for guest writes, not
file lengths -- and `BackingStore::finish_extents` is host I/O. Neither
belongs in this phase.

### Widening the enum forces three matches, one of which panics

`measure::VmdkSubformat` (`src/crates/measure/src/lib.rs:103-110`) has
three variants. Adding two makes three matches non-exhaustive:
`:541` (the dispatch), `:582` (inside
`measure_vmdk_sparse_or_stream`), and the guest's `:282`. The compiler
will find all three, which is the point of decision 4.

`:599` is a trap: `VmdkSubformat::MonolithicFlat => unreachable!()`. In
a `no_std` guest `unreachable!()` is a panic, not a safety net. A new
arm must not join it without proof it cannot be reached.

### Nothing of the phase has shipped

Confirmed against the merged phase plans: phase 11's `:421` ("phase 12
owns lifting that"), `:45`, `:171`, `:246`; phase 10's `:66`; phase 9's
`:11` and `:217`. No measure code was shipped by any phase.

### Limits

- Nobody has measured what instar's `measure` answers for a split
  target today, because every path to it is refused; the fallback is
  read from the code, not observed.
- The descriptor bound in decision 3 is checked against pinned
  descriptors up to 11 extents. 64 extents is arithmetic, not a
  measurement.

### Corrections made at source

In the planning commit, so the next reader does not trip over them:

- `docs/plans/PLAN-multi-extent-vmdk.md:1068-1071`: the "against the
  phase 1 baselines" sentence is replaced with what the oracle actually
  is, and the #845 sentence re-aimed. The silent fallback is named.
- `docs/plans/index.md:54`: phase 11 ticked and its merge recorded; the
  phase 12 entry linked and described by what the survey found.

The false docstring at `tests/test_create_vmdk_split_sparse.py:865-867`
is corrected in step 12d rather than here, because the test it
documents is being rewritten in the same step.

## Decisions

**1. The oracle is instar's own writers, not qemu.** qemu-img cannot
measure VMDK, so parity is not available at any price. The standard of
correctness becomes self-consistency: for a given source and size,
`measure`'s prediction is checked against the bytes `create` and
`convert` actually write for the same subformat -- which phases 10 and
11 have already proved byte-identical to qemu-img. This is a *stronger*
oracle than a qemu measure comparison would have been, because it
checks the prediction against the real artefact rather than against
another tool's prediction. `docs/measure.md` must say plainly that
there is no qemu answer here.

**2. The answer is the sum of every file the subformat writes,
descriptor included.** Not a new choice: `measure_vmdk_flat`
(`src/crates/measure/src/lib.rs:758-773`) already reports the sum of
both files for the two-file `monolithicFlat` layout, and says so in its
own doc comment. Split extends 2 files to N+1. The alternative --
reporting the largest single file, or the extent bytes only -- would
contradict a shipped subformat's documented behaviour for no gain.

**3. The descriptor stays an upper bound, and the bound scales with
extent count.** `measure` never sees an output path -- it predicts a
hypothetical target -- and a split descriptor's length depends on the
extent filenames, which derive from that path. An exact descriptor
length is therefore not computable, and the honest answer is a bound,
as it already is for one extent.

The bound becomes `512 + 128 * extent_count` bytes: 512 for the
preamble and the ddb block, 128 per `RW <sectors> FLAT "<name>" 0`
line. A real line with instar's own naming is 36 bytes
(`RW 4194304 FLAT "out-f001.vmdk" 0`), so 128 leaves room for a stem
of about 90 characters. At the 64-extent ceiling the bound is 8,704
bytes against a real descriptor of some 2.7 KB -- an overshoot of
6 KB on an image of at least 126 GiB.

This is the decision a reviewer is most likely to argue with, and the
argument against it is good: a prediction that overshoots by a bounded
constant is still wrong, and `measure` is a command people size volumes
with. Two things decide it anyway. First, the overshoot is in the safe
direction and the existing one-extent code already overshoots by 201
bytes for exactly the same reason. Second, the alternative that would
be exact -- taking an output path on `measure` so the filenames are
known -- changes the command's contract to make a rounding error
disappear, and `measure` deliberately has no output. If a reviewer
prefers a tighter per-line constant, that is a one-line change and the
test in step 12c will hold it honest either way.

**4. The guest's match becomes exhaustive; the fallback is deleted,
not extended.** `_ => VmdkSubformat::MonolithicSparse` at
`src/operations/measure/src/main.rs:285` goes, replaced by arms for
every number and an explicit refusal for anything else. A number the
guest does not know must not become a measurement. After this, adding
a sixth subformat fails to compile instead of silently measuring the
wrong thing -- which is the property phase 10 had to learn the hard
way, and the one this phase's mutation cases prove.

No new `unreachable!()`. The arm at
`src/crates/measure/src/lib.rs:599` is already one, and in a `no_std`
guest it panics; a second one added for the split variants would be a
latent guest panic rather than a safety net.

**5. All three host refusals widen in one step.** Because the `-o`
override is applied after the `--subformat` match, they are a chain
rather than three independent gates: widening refusal 3 alone carries
3 and 4 past refusals 1 and 2 into the guest. Splitting them across
steps would leave a commit in history where `-o` reaches the fallback.

**6. The source-side refusal is filed, not fixed.** Phase 12 leaves
instar able to *write* a split VMDK it cannot *measure as a source*.
That asymmetry is coherent -- it is the same state `map` is in, it is
documented at `docs/map.md:366-384`, and the refusal is policy rather
than inability -- but it is undocumented as an issue, and no open issue
covers it (#1002 is the VDI/Parallels/QCOW1/DMG sibling, not this).
The phase files one and links it from `docs/measure.md`.

**7. #845 is not this phase's hazard, and the intent is re-aimed.**
#845 is open and accurate -- 81 safe fixtures have no measure baselines
at any version, and the silent-join mechanism is real, a bare
`if not meta_path.exists(): self.skipTest(...)` at
`tests/test_measure.py:777-778`. But it concerns *source* fixtures
measured to raw and qcow2 targets. This phase adds *target* subformats,
which have no baseline directory at all and so cannot quietly join the
81. The warning is kept in the master plan, pointed at phase 14, where
new fixtures actually arrive.

**8. No new qemu pins.** The pins gain nothing from this phase, because
qemu has no measure answer for VMDK to pin. The oracle is the
`extent_lengths` the pins already carry, used for self-consistency.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 12a | high | opus | none | **The size model, crate-only.** In `src/crates/measure/src/lib.rs`: add `TwoGbMaxExtentSparse` and `TwoGbMaxExtentFlat` to `VmdkSubformat` (`:103-110`), then make the dispatch at `:541` route them to two new functions. Split-flat: `512 + 128 * extent_count` for the descriptor (decision 3) plus the sum of extent lengths, which is exactly `virtual_size`; `required == fully_allocated`, as for `monolithicFlat`. Split-sparse: per extent, `overhead_sectors * 512` from `vmdk::sparse_geometry` (`src/crates/vmdk/src/geometry.rs:239`) -- an empty extent still costs its overhead, because phases 9 and 10 write the file regardless -- plus `allocated_grains * grain_size` summed over all extents, which does not depend on how the grains distribute between them. Extent count and the last extent's sector count come from `vmdk::split_layout` (`src/crates/vmdk/src/lib.rs:417`) with `SplitKind`; all of it is `pub` and ungated and the crate already depends on `vmdk`. The match at `:582` inside `measure_vmdk_sparse_or_stream` also becomes non-exhaustive -- route so the split variants never reach it, and **do not add an `unreachable!()` arm**: `:599` already has one and in a `no_std` guest it panics. Unit tests in the crate, including the 1-extent, 3-extent and 11-extent sizes whose real extent lengths are in the plan's Measurements. No host file, no guest file, no `src/vmm`. Verify with `cargo test -p measure`. Commit subject: `Measure the two split VMDK subformats.` |
| 12b | high | opus | none | **Wire it up, all three refusals at once (decision 5).** Host: widen the clap `value_parser` at `src/vmm/src/main.rs:12420-12425` and its doc comment, the `run_measure` match at `:22696-22703`, and the `parse_o_options` arm at `:21858-21869` including its error text, to accept both split subformats using **numbers 3 and 4 as `create` already assigns them** at `:22194-22195`. Guest: in `src/operations/measure/src/main.rs:282-286`, delete `_ => VmdkSubformat::MonolithicSparse` and make the match exhaustive over every number the host can send, refusing anything else rather than measuring it (decision 4) -- the refusal channel is the one the op already uses for a bad option. `src/vmm/src/main.rs` is ratcheted by `tools/source-size-baseline`: if your change grows it, bump the baseline in the same commit and say so. Run `make check-binary-sizes`; `src/measure.bin` is 44,112 of 786,432 bytes today, so there is room, but record the new figure. Commit subject: `Accept the split VMDK subformats in measure.` |
| 12c | high | opus | none | **The self-consistency oracle (decision 1).** A new `tests/test_measure_vmdk_split.py`. For each subformat and each of 1 GiB, 5 GiB (3 extents) and a size whose last extent is a partial grain, `measure` the target, then actually `create` it, then compare: the **extent bytes must match exactly**, and the **total must be greater than or equal to** the real total, with the overshoot asserted to be within the bound decision 3 states. Assert on the descriptor's real length too, so a future bound change is caught. Also measure a non-empty source through `convert`'s path. Import constants from the sibling split suites rather than restating them, as `tests/test_convert_vmdk_split_sparse.py` does. Classify every run with `tools/ci/check-stestr-run.sh <log> <expected>`, which needs the subunit-trace `Ran: N tests` line -- `--no-subunit-trace` defeats it. **Do not run `make test-ci` or `make test-integration`**: they take this host down (#996). Run your own class only. Commit subject: `Prove measure's split answer against what gets written.` |
| 12d | medium | sonnet | none | **Rewrite the two refusal tests into positive tests.** `tests/test_create_vmdk_split_sparse.py:862` `test_measure_still_refuses_the_split_sparse_subformat` and `tests/test_create_vmdk_split_flat.py:457` `test_measure_still_refuses_the_split_flat_subformat` each assert both spellings with different exit codes (`-o` → 1, `--subformat` → 2) and that `monolithicSparse`/`monolithicFlat` appears in stderr. Rewrite them to assert that both spellings now **succeed and agree with each other**, keeping the both-spellings structure, which is what caught that the two parsers are separate. Correct the docstring at `tests/test_create_vmdk_split_sparse.py:865-867`, which says measure "has no answer for a subformat whose cost is spread over a set of files rather than being one" -- false even before this phase, because `monolithicFlat` is a two-file layout measured as the sum (`src/crates/measure/src/lib.rs:758-773`). Keep a refusal test for a genuinely unknown subformat name, so the parsers are still proved to refuse something. Commit subject: `Turn the measure refusal tests into parity tests.` |
| 12e | medium | sonnet | none | **Mutation cases.** Add cases to `tools/mutate-differencing.sh` (currently `EXPECTED_CASES=254` at `:655`) for: the per-extent overhead term, the descriptor bound's per-extent coefficient, the extent-count calculation, and -- the one that matters -- restoring `_ => VmdkSubformat::MonolithicSparse` in the guest, which must be killed by step 12c's suite and not merely by a unit test. Update the count and `docs/testing/differencing.md`, which states the total at `:122` and the split-convert group at `:734`. Run each mutant under `timeout`, on a copy, never mutating the checkout in place; a timed-out mutant counts as killed; clear `__pycache__` and bump mtimes after restoring. Then `--check-patterns` must report zero drifted. Commit subject: `Mutation-test the split measure arithmetic.` |
| 12f | medium | sonnet | none | **Docs, and the issue decision 6 asks for.** `docs/measure.md`: add both subformats to the honoured list at `:106`; state decision 2's rule, that the answer is the sum of every file including the descriptor, and decision 3's bound and why it is a bound; strengthen `:114` so the absence of a qemu answer is stated for the split subformats specifically. Cross-reference the new source-refusal issue from `:221-228`. Update `docs/format-coverage.md`. Do not cite plan phase, step or decision numbers anywhere outside `docs/plans/` -- the `docs-line-references` hook also rejects `file.rs:123` references under `docs/` outside `docs/plans/`. Commit subject: `Document measure's split VMDK answer.` |

Steps run in sequence. 12a is crate-only and 12b wires it, so 12b depends on it; 12c cannot write assertions before 12b makes the command work; 12d and 12e depend on 12c's suite existing; 12f documents what the rest settled. None of them may run in parallel against this one worktree, since each runs `pre-commit` or a test tier.

**Gate after 12a.** The size model is cheap to propose and expensive to redo once tests and docs are written against it. Before 12b starts, the management session reads the two new functions and confirms decision 3's bound against the plan's measured descriptor lengths. If the bound has changed, this plan changes with it.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| A wrong answer reported with exit 0 -- the phase's whole failure mode, since the guest fallback already does exactly this. | Decision 4 deletes the fallback; step 12e's mutation case restores it and requires 12c's suite to kill it. A unit test alone is not accepted as the kill. |
| The descriptor bound under-reports, making `required` smaller than the real file. | Step 12c asserts the real descriptor length against the bound at three extent counts, and the bound is a bound, not an estimate. The one-extent case regresses nothing: 311 bytes against 512 today. |
| An `unreachable!()` arm added for the new variants panics in the guest. | Named in 12a's brief; the management session reads the diff for new `unreachable!()`, `panic!`, `unwrap` and `expect` in crate code. |
| `make test-ci` or `make test-integration` run on this host, taking it down (#996). | Stated in every step brief that runs tests. Steps run their own classes only; CI runs the full suite. |
| A stestr run that lost a worker read as a pass -- the totals block prints `Failed: 0`. | Every suite run is classified with `tools/ci/check-stestr-run.sh`, with the subunit-trace line left on. |
| The guest binary outgrows its region. | Low: `src/measure.bin` is 44,112 bytes of 786,432 (5.6%), unlike convert at 49%. `make check-binary-sizes` in 12b, with the figure recorded. |

## Definition of done

Each item is checkable, and the check is named.

1. `instar measure -O vmdk -o subformat=twoGbMaxExtentFlat --size 5G` exits 0 and reports a figure; so does `--subformat twoGbMaxExtentFlat`, and the two agree byte for byte.
2. The same two, for `twoGbMaxExtentSparse`.
3. For a 5 GiB split-flat target, the predicted extent bytes equal the sum of the extent files `create` actually writes, exactly.
4. For a split-sparse target with a known hole pattern, the same equality holds for the extent bytes.
5. The predicted total is greater than or equal to the real total of every file including the descriptor, at 1, 3 and 11 extents, and the overshoot is within the bound decision 3 states.
6. `grep -n '_ =>' src/operations/measure/src/main.rs` shows no arm mapping an unrecognised subformat number to a measurement.
7. Removing one variant's arm from `measure::VmdkSubformat`'s dispatch fails to compile, demonstrated by doing it and pasting the error.
8. No new `unreachable!()`, `panic!`, `unwrap()` or `expect()` in `src/crates/measure` or `src/operations/measure`, by diff inspection.
9. All three host refusal sites accept both subformats: checked by running both spellings, and by reading `main.rs:12420`, `:21858` and `:22696`.
10. An unknown subformat name is still refused by both spellings, with exit 2 and 1 respectively.
11. `cargo test -p measure` passes, with the count stated.
12. `make test-rust` passes with no failures, count stated, compared against the 3,833 of phase 11.
13. `tests/test_measure_vmdk_split.py` and the two rewritten tests pass, each run classified by `tools/ci/check-stestr-run.sh`, with no worker lost.
14. Every mutation case in the `measure-split-*` group is killed, with the harness's own output pasted, and `--check-patterns` reports zero drifted.
15. `make check-binary-sizes` passes, with `src/measure.bin`'s new size against 786,432 recorded in Measurements.
16. `pre-commit run --all-files` passes, **run as its own command with its own exit code captured** -- not piped into `tail`, which reports the pipe's status.
17. `docs/measure.md` lists both subformats, states the sum-of-all-files rule and the descriptor bound, and says there is no qemu answer for them.
18. No file outside `docs/plans/` cites a plan phase, step or decision number, checked by grep.
19. The source-refusal issue of decision 6 exists and is linked from `docs/measure.md`.

## Measurements

### qemu-img cannot measure VMDK, 2026-12-16

Management session, against `instar-testdata/qemu-img-binaries/x86_64/<v>/qemu-img` and the host's own build:

| Version | `measure -O vmdk --size 1G` | rc |
|---|---|---|
| 6.0.0 | `Block driver 'vmdk' does not support size measurement` | 1 |
| 10.0.7 | same | 1 |
| 10.2.0 | same | 1 |
| 10.0.13 (host, Debian) | same | 1 |

`grep -o measure tests/golden/qemu-create-pins.json | wc -l` → 0.

### Pinned split-flat descriptor lengths, 2026-12-16

Rendered from `tests/golden/qemu-create-pins.json` with an eight-digit
CID and a three-character output stem, which is what makes these
figures reproducible. Decision 3 is built on them.

**Corrected during step 12a.** The figures first recorded here were
rendered from the `6.0.0..6.1.1` pin variant alone, because the
management session read only the first of each case's two version
groups. Every qemu from 6.2.0 to 10.2.0 writes a `ddb.toolsVersion`
line the older ones do not, adding 32 bytes. Both variants are given
below; decision 3's bound clears both, and eleven extents exceeds the
shipped 512-byte bound either way, so the model is unaffected and only
the figures a test may assert against change.

| Case | Extents | 6.0.0..6.1.1 | 6.2.0..10.2.0 | Bound | Sum of extents |
|---|---|---|---|---|---|
| `vmdk-multi-flat-1M` | 1 | 311 | 343 | 640 | 1,048,576 |
| `vmdk-multi-flat-5G` | 3 | 386 | 418 | 896 | 5,368,709,120 |
| `vmdk-multi-flat-21G` | 11 | 658 | 690 | 1,920 | 22,548,578,304 |

The shipped bound is 512 bytes (`src/crates/measure/src/lib.rs:766-773`
before this phase), so 11 extents already exceed it.

The longest extent line in any pinned descriptor is 34 bytes including
its newline, naming a file of 13 characters, and the `FLAT` and
`SPARSE` forms are the same length: `SPARSE` is two characters longer
than `FLAT`, and only the flat form carries the trailing ` 0`. The
largest part of a pinned descriptor that does not grow with the extent
count is 318 bytes.

### Per-extent sparse overhead, pinned, 2026-12-16

The whole of the split-sparse model, and `file_length == overhead_sectors * 512` in every case:

| Extent capacity | Sectors | `overhead_sectors` | File length when empty |
|---|---|---|---|
| 2 GiB | 4,194,304 | 640 | 327,680 |
| 1 GiB | 2,097,152 | 384 | 196,608 |
| 1 MiB | 2,048 | 128 | 65,536 |

Per case: `vmdk-multi-sparse-5G` is [640, 640, 384] summing to 851,968;
`vmdk-multi-sparse-2049M` is [640, 128] summing to 393,216;
`vmdk-multi-sparse-21G` is ten at 640 then 384, summing to 3,473,408.
Grain is 128 sectors in every pinned extent at every pinned version.
`vmdk::sparse_geometry` returns exactly these, re-derived in step 12a
rather than taken on trust.

### The search for an oracle outside qemu, 2026-12-16

Michael asked at the back brief whether anything else open source could
baseline this. The survey's answer, with every capability either cited
or measured:

| Tool | Licence | In trixie | Writes split? | Reads split? | Reports geometry? |
|---|---|---|---|---|---|
| libvmdk / pyvmdk | LGPL-3+ | yes | no | yes | no |
| dissect.hypervisor | AGPL-3+ | no | no | yes | **yes** |
| VirtualBox | GPL-3 | no | **yes** | yes | n/a |
| xmount | GPL-3+ | yes | monolithicFlat only | n/a | no |
| python3-vmdkstream | GPL-2 | yes | streamOptimized only | n/a | no |

**No size predictor exists outside qemu**, for any VMDK subformat, so
decision 1 stands unchanged: nothing can baseline the prediction, and
only instar's own writers can check it.

Two findings are worth more than that summary. pyvmdk, reading back
through the grain tables with `open_extent_data_files()`, raised a
precise error on a corrupted grain-table entry that `qemu-img convert
-O raw` accepted silently while writing 65,536 wrong bytes -- a
validation capability qemu does not have. And `vmdkinfo` alone is not
that validator: it parses the descriptor without opening the extents,
and passed an image with a destroyed extent magic that `qemu-img info`
refused.

VirtualBox is the only genuine second generator and still cannot
baseline anything here, because its `VMDK_2G_SPLIT_SIZE` is 2047 MiB
against qemu's 2048, so its extent count, extent lengths and descriptor
text can never match. It is a spec-divergence probe, not a reference.

dissect.hypervisor is the only tool that reports the per-extent
`overhead` this phase computes, and its figures agree with the table
above -- which is why the 640/384 split is recorded here as confirmed
by two independent implementations rather than by the pins alone.

### The measure guest binary, before the split model

| | Bytes | Of 786,432 |
|---|---|---|
| `src/measure.bin`, develop @ 90796e3b | 44,112 | 5.6% |

### The measure guest binary, after the split model

| | Bytes | Of 786,432 |
|---|---|---|
| `src/measure.bin`, develop @ 90796e3b | 44,112 | 5.6% |
| `src/measure.bin`, this phase | 45,296 | 5.8% |

The split model costs 1,184 bytes of guest binary.

### The eleven-extent case end to end, 2026-12-16

Measured by the management session against the built binary, `create`
writing a real 21 GiB split-flat image beside the prediction. This is
the case decision 3 exists for.

| | Bytes |
|---|---|
| extents written | 11 |
| extent bytes, real | 22,548,578,304 |
| extent bytes, predicted | 22,548,578,304 |
| descriptor, real | 690 |
| total, real | 22,548,578,994 |
| total, predicted | 22,548,580,224 |
| overshoot | 1,230 |

The extent bytes are exact. The overshoot is the bound of 1,920 less
the real descriptor of 690, which is decision 3's rule holding to the
byte. The 690 confirms the corrected pinned figure above rather than
the 692 step 12a first reported.

**The old bound would have been wrong, not merely loose.** Carrying the
512-byte descriptor bound into the split model would have predicted
22,548,578,816 against a real total of 22,548,578,994: short by 178
bytes, and short is the direction that matters.

## Execution notes

### The back brief, 2026-12-16

Answered before any step ran:

1. **Decision 3's descriptor bound accepted** as `512 + 128 * extent_count`, an upper bound rather than an exact length.
2. **Decision 1's oracle accepted**, with the addition that other open-source VMDK validators and generators be sought as a possible baseline. That search ran as a read-only survey in parallel with step 12a and is recorded in Measurements; it changed nothing in decision 1, because no size predictor exists outside qemu.
3. **The source-refusal issue of decision 6 approved and filed** as #1110, "measure refuses VMDK descriptor sources that info, check, compare and convert read". Step 12f links it from `docs/measure.md`.
4. **This session may push and open the pull request** when the definition of done has been run.

### Gate 1, after step 12a, 2026-12-16

The gate held the rest of the phase until the size model was read and
decision 3's bound checked against the measured descriptor lengths. It
passed, and the bound is unchanged -- but the figures it was checked
against were not the ones this plan first recorded. Step 12a found the
plan's descriptor table rendered from the oldest pin variant only; the
table is corrected at source in Measurements, and the finding cost
nothing because the bound clears both variants.

Step 12a also departed from its brief in one way worth recording: the
shared monolithic helper's parameter became a private two-variant
layout selector, which deleted a pre-existing `unreachable!()` instead
of leaving it beside a new arm. The management session kept that, and
the crate's non-test code now holds no panicking idiom at all. Three
factual claims in its comments were corrected in review -- the extent
line length, the equality of the `FLAT` and `SPARSE` line forms, and
the eleven-extent descriptor length -- and the grain-count invariant it
relies on is now stated where it is relied on.

### Steps 12b to 12f, and the close, 2026-12-16

Steps ran in table order, each reviewed and committed by the management
session before the next began, because every one of them writes to the
shared worktree.

What the review changed or settled:

- **12c corrected two figures the management session had given it.** A
  one-extent descriptor at 1 GiB is 349 bytes, not the 343 in its brief:
  343 is the pinned 1 MiB case, and a descriptor's length tracks the
  digit count of its sector counts and cylinder figure as well as its
  extent count. A sparse descriptor is two bytes longer than its flat
  sibling at every size. Both were reproduced against real `create`
  output before being accepted.
- **#904's rounding does not apply to the split writers.** The plan
  warned it might. A 2049 MiB and a sector image records `RW 2049` and
  writes a tail extent of exactly 1,049,088 bytes. The issue still
  reproduces for `monolithicSparse` at that size, so the warning named
  the right issue and the wrong writer.
- **12c's qcow2 source was kept** in place of the brief's raw file.
  instar's raw scanner has no `SEEK_HOLE` and reports a sparse raw file
  as fully allocated, so a raw source would have put the scanner under
  test rather than the prediction.
- **12d found a second stale claim** beyond the one it was sent for: a
  neighbouring convert test's docstring still called measure's half the
  one "which still refuses". The management session's own sweep had
  looked for stale claims about the subformats and missed one phrased
  as a cross-reference.
- **12e declined to add a mutant for the refusing arm itself**, and was
  right to. The host validates the subformat name before the guest sees
  a number and never sends one above 4, so a mutation there would
  survive by construction rather than by any weakness in the tests.
- **12f's figures were re-measured** against the binary by the
  management session before the commit; all eight matched.

The management session re-ran every one of 12e's six mutation cases
itself, from a script that was not being edited while it ran. Phase 11
learned that the hard way: bash reads a script incrementally as it
executes, so an edit mid-run resumes the shell in different text.

One count in the management session's own running commentary was wrong
and is corrected here: this phase adds **17** Rust tests, 15 in the
measure crate and 2 in the vmm host tests, which reconciles phase 11's
3,833 with this phase's 3,850. It was reported as 18 in conversation.
Nothing in the repository ever carried the wrong figure.

## Back brief

Points for the operator before any step runs:

1. **Decision 3, the descriptor bound.** `512 + 128 * extent_count`,
   an upper bound rather than an exact length, because `measure` never
   sees the output path the extent filenames come from. It overshoots
   by about 6 KB at the 64-extent ceiling. The alternative that would
   be exact changes `measure`'s contract. This is the decision most
   likely to be argued with.
2. **Decision 1, the oracle.** There is no qemu answer, so correctness
   is self-consistency against what `create` and `convert` write. Is
   that acceptable as the standard for a prediction command, given
   those writers are themselves proved byte-identical to qemu-img?
3. **Decision 6, scope.** The phase leaves instar able to write a
   split VMDK it cannot measure as a source, and files an issue rather
   than fixing it. Confirm that filing the issue is wanted, since it is
   an outward-facing action.
4. **Whether this session may push and open the pull request** when the
   phase is implemented, or should stop at the last commit.
