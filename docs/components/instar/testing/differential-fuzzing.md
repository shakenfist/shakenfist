# Testing: differential fuzzing

Randomised comparison of instar against qemu-img. Part of
[testing](/components/instar/testing/).

## Differential Fuzzing

The project includes a differential fuzzer (`scripts/differential-fuzz.py`)
that compares instar against qemu-img on randomly generated images. It is
one of the two standing outputs of the security audit, alongside
coverage-guided fuzzing; both file their own `security-audit` issues
every night, and [security-audits.md](/components/instar/security-audits/) records what
the audit covered and found.

### How it works

For each iteration the fuzzer:

1. Picks a random seed (logged for reproducibility).
2. Generates a random disk image with `qemu-img create`, varying format
   (qcow2, raw, vmdk, vpc), virtual size (1M-1G), cluster size,
   compression, and data patterns (zeros, random, sparse, MBR).
3. Creates separate copies for instar and qemu-img.
4. Runs a random chain of 2-4 operations (info, check, convert,
   compressed convert, create, measure, resize, rebase, commit,
   map, snapshot) against both tools.
5. Compares outputs at each stage: exit codes, normalized JSON info
   output, and converted file content (SHA-256 of raw-flattened output).

The `op_snapshot` arm (the snapshot work) generates a
fresh qcow2, then applies an identical random chain of
`snapshot -c` / `-d` / `-a` and `qemu-io` write elements to the
instar and qemu-img copies, asserting **byte-identity of the
whole image after every chain element** (the qemu side runs with
`file.discard=ignore`; dates and dead padding bytes are
normalized per docs/snapshot.md). Its first runs surfaced a real
multibyte list-padding bug and delete's missing surviving-L2
COPIED refresh, both since fixed.

The `op_repair` arm (the check-repair work) builds a fresh
qcow2 with known data, injects one random qcow2 corruption
(refcount-zero / too-high / leaked / stale-copied / overlapping),
forks the corrupt file to two byte-identical copies, and repairs
one with `instar check --repair` and the other with `qemu-img check
-r` at a random tier. A three-tier oracle asserts: **safety**
(unconditional — instar must never produce check-errors or raise
the corruption/leak count above the original, even when it
refuses); **convergence** (`all` tier only, where the two tools
have matching scope — when instar claims a complete repair via
`repair-incomplete == false`, the image must be `qemu-img
check`-clean); and **data equivalence** (when both reach clean, the
raw-flattened guest data must match). instar's deliberate
refuse/partial behaviour is recorded as conservative, never a
divergence; the leaks tier is excluded from convergence because it
is intentionally narrower than `qemu-img -r leaks` (see
[quirks/image-structure.md](/components/instar/quirks/image-structure/#check---repairleaks-scope-vs-qemu-img-check--r-leaks)).

The `op_commit`, `op_rebase` and `op_bench` arms draw a snapshot flag
(40% probability, the qcow2-write infrastructure work) and, when
`qemu-io` is present, build a **snapshot-bearing** fixture that
exercises the copy-on-write paths opened — commit over a
backing- or overlay-snapshot span, safe rebase of a snapshot-bearing
overlay, and `bench -w` over a snapshot-shared span. For those fixtures
the oracle gains the read-back triple: active-view `qemu-img
compare` identical + `qemu-img check` clean (with a `refcount=1
reference=2` scan) + per-carrier snapshot read-back `instar == qemu
twin` (via `tests/helpers/snapshot_readback.py`), the last of which the
active-view compare alone cannot see. Non-snapshot fixtures keep their
existing oracle. This folds in and retires the standalone
`scripts/cow-soak.py` soak; a 300-iteration local soak ran
0 divergences.

A timeout on either side is recorded as `inconclusive_external_timeout`
rather than counted as a divergence. qemu-img hangs on some adversarial
qcow2 shrink inputs, and a hang against a clean instar exit says
nothing about instar; the iteration still appears in the summary, so
the information is not lost, but it neither inflates the divergence
count nor files an issue.

Known quirks (see [quirks/output.md](/components/instar/quirks/output/)) are excluded from comparison:
disk size fields and format-specific metadata.

### What the create and convert arms draw

The `create` picker draws, beyond the qcow2 and raw shapes: VHDX
`subformat` (unset, `dynamic` or `fixed`) and both `block_state_zero`
values; VMDK `monolithicFlat`, `twoGbMaxExtentSparse` and
`twoGbMaxExtentFlat`; and `preallocation=falloc` and `full` on VMDK and
VHDX (not on the split subformats, see below). For `monolithicFlat` the
two tools name the flat extent after their own output file, so the info
normaliser rewrites the side-specific name before comparing. The fuzzer
imports that normaliser from `tests/helpers/info_json.py` rather than
keeping a copy, so the integration suite and the fuzzer cannot drift
apart.

#### The split VMDK arm

The split subformats write a descriptor plus a numbered extent file per
2 GiB of virtual size, which the earlier VMDK draws could not produce
even by accident (they stopped at 256 MiB). The picker now draws
`twoGbMaxExtentSparse` and `twoGbMaxExtentFlat` at the pinned create
sizes up to 5 GiB: 1M, 2G, 2049M, 4G and 5G, which bracket the 2 GiB
boundary -- below it, on it, one MiB past it, an exact multiple, and a
multiple with a short last extent. The 21G size is pinned but is not
drawn, because an iteration would write eleven extent files to repeat
what the pin tests already referee once. These draws take no
`preallocation`, which both tools treat as a no-op on non-qcow2 targets
and which `full` would turn into real gigabytes per iteration if either
stopped ignoring it. Each split draw writes into a directory of its own,
because instar refuses to overwrite a derived extent where qemu-img
truncates it (a deliberate, pinned difference), and an iteration's chain
of creates would otherwise meet the first draw's extents.

The arm has two oracles, and the second is what makes it worth having:

1. **The qemu pin.** The output's extent count, extent names (reduced to
   the pin's naming scheme), per-extent lengths and, for a sparse
   layout, the sparse header fields are compared with what qemu-img
   wrote at that size across the pinned builds. It is compared against
   the pin and not against live qemu-img, because re-running qemu-img
   every iteration would rediscover every open VMDK divergence nightly.
   The descriptor text is deliberately not compared: its `ddb.*` lines
   are [#964](https://github.com/shakenfist/instar/issues/964), which
   would fire on every iteration, and the pinned builds disagree on them
   among themselves (`ddb.toolsVersion` appears from qemu 6.2.0). At
   these sizes the descriptor follows from the geometry, which the pin
   tests already compare. The text can come back into the compared set
   once #964 is fixed and the comparison takes the `ddb.*` block per
   pinned build rather than from one. Only a size
   whose pinned builds all agree on the compared fields is drawn.
2. **The consistency check.** `check_consistency` in
   `tests/helpers/vmdk_structure.py` needs no reference image: it holds
   the image to what its own descriptor says about it (a flat extent's
   span inside its file, a sparse extent's header capacity against its
   declared sectors, both grain directories addressing consecutive
   tables). It runs first and on every image. Every size the split arm
   draws is pinned today, so it is a second opinion there; it is the
   oracle that will judge the unpinned draws a later arm adds. An image
   that fails it is reported as
   `create_vmdk_split_inconsistent` rather than as the list of fields it
   then differs from the pin in. The pin answers "is it what qemu
   wrote"; this answers "is it a coherent image at all".

The other divergence types are `create_vmdk_split_structure_divergence`
(the pin comparison) and `create_vmdk_split_parse_failure`. The
subformat is part of a divergence's shape, so a sparse and a flat
finding file separate issues, while the consistency findings are
per-iteration detail and a distinct finding text does not file a
distinct issue.

`convert` can also target VHDX. qemu-img cannot be the oracle for the
file layout, because instar's fixed convert deliberately writes qemu's
*create* layout, not its *convert* layout (see [create.md](/components/instar/create/)),
so a live convert-against-convert comparison would report that
documented difference on every iteration. Instead the output's content
is compared with qemu-img as for every other target, and its structure
is compared with the committed qemu-img pins (see
[qemu-img create pins](/components/instar/testing/qemu-versions/#qemu-img-create-pins)). The two differ in
divergence type: `convert_content_divergence` is the content, and
`convert_vhdx_structure_divergence` (or `convert_vhdx_parse_failure`)
is the structure, so triage can tell which differed from the type
alone. Dynamic comparisons skip the fields that depend on the data
written. A geometry with no pin is not structurally compared.

Which pin referees an output is decided by the virtual size and block
size that were *asked for*, not by the ones the output claims: a wrong
`virtual_disk_size` or `block_size` is then reported as a difference,
rather than moving the image off the pinned geometry and silencing the
comparison that would have caught it. The block size is read back out
of the image only for the draw that leaves the option unset, which is
the one case where what was asked for is whatever the tool's own
default picked.

#### What the differential fuzzer does not cover

An exclusion that is not written down reads as coverage, so these are
stated. They are three different kinds of gap.

* **vpc is not a create target.** qemu-img rounds a VHD's virtual size
  up to CHS geometry and instar writes the exact byte count, so every
  vpc create would report that documented difference. vpc's
  preallocation no-op is covered by `test_vpc_noop_preallocation` and
  `test_vpc_fixed_noop_preallocation` instead. This is *not* "the fuzzer
  never touches vpc": `op_dd` does draw vpc, and dd compares flattened
  content, where virtual size never enters.
* **Fixed VHDX sizes are whole multiples of the block size**, so there
  is never a partial last payload block. Two independent defects force
  this: instar's #879 (`convert -O vhdx --subformat fixed` fails on a
  partial last block that holds data, and only for some source formats:
  it fails from qcow2 while the same geometry passes from raw), and a
  qemu-img bug, where it creates such an image with
  `block_state_zero=off` and then cannot open the file it wrote.
* **A file ending inside a declared region is a named divergence.** A
  declared region overrunning the end of the file, with an all-zero BAT,
  is reported as `<operation>_vhdx_truncated_inside_region` rather than
  as a generic parse failure. This was instar's own #883 -- `convert -O
  vhdx` ended a dynamic file inside its own declared metadata region
  when no payload block was allocated -- and while that was live the
  shape was *skipped* here, because it fired on most dynamic iterations
  and would have buried every other finding. #883 is fixed, so the shape
  is a divergence again. The predicate stayed when the suppression went:
  qemu-img `info` accepts such a file and `instar check` reports no
  errors, so this comparison is the only thing in the tree that would
  notice the defect coming back. What it refuses is pinned by
  `TestVhdxTruncatedInsideRegion` in `tests/test_vhdx_structure.py`.

Those proportions are reported rather than measured by hand.
`structural_outcomes` in `summary-<seed>.json` counts every structural
comparison by what became of it, keyed `<arm>:<outcome>`. The VHDX arms
are keyed by operation (`create`, `convert`) with the outcomes
`compared`, `no_pin_for_geometry`, `no_virtual_size` (the `qemu-img
info` probe could not answer), `parse_failure`, and
`truncated_inside_region`. The split VMDK create arm is keyed
`create_vmdk_split`, apart from the VHDX arm's `create`, with the
outcomes `compared`, `no_pin_for_geometry`, `parse_failure` and
`inconsistent` (the consistency check found the image disagreeing with
itself). Both arms run under create, and a run where one compared
everything and the other compared nothing must not read as a working
oracle. Only `compared` is coverage. The counts are logged once at the
end of a run as well, because an iteration that parsed its output and
then found no pinned case to judge it against returns no divergence,
which otherwise reads exactly like a clean comparison -- so a pin set
that stopped matching, or a probe that stopped answering, could zero
this arm with the summary still saying nothing was wrong.

A short mixed-operation run can easily compare nothing at all, and the
numbers below say how little. Both were measured on this tree, with
#883 fixed:

| Run (seed 2024, 60 iterations) | `convert:compared` | `convert:no_pin_for_geometry` |
|---|---|---|
| every operation | absent | 7 |
| `--ops convert` | 10 | 51 |

So a mixed run at this seed draws seven vhdx convert targets and
structurally compares none of them: every draw lands on a geometry with
no pin, and `convert:compared` does not appear in `structural_outcomes`
at all. Restricting the same seed and count to `--ops convert` yields 61
outcomes, of which 10 are comparisons. Both runs report no divergence
and an empty `known_defect_skips`, which is what the #883 fix looks
like from here: the skip key is gone rather than merely smaller.

To exercise this arm, run `--ops convert` -- and read
`structural_outcomes` out of `summary-<seed>.json` for the run you
actually did, rather than relying on the table above. These proportions
are a property of the pin set and of what the draws ask for, so they
move whenever either changes, and a count quoted in prose goes stale
without anything failing.

### libyal cross-validation

When libyal tools are installed in the environment (`libvmdk-utils`,
`libvhdi-utils`, `libqcow-utils`), the fuzzer adds two additional
comparison layers:

1. **Info cross-check**: Parsed fields from `vmdkinfo`, `vhdiinfo`,
   and `qcowinfo` (virtual size, format version, cluster size, etc.)
   are compared against instar's JSON output for the same image.
2. **Parse-success consistency**: For each format, if the libyal tool
   successfully parses the image, instar check should report no errors
   (and vice versa). Disagreements are flagged as divergences.

This closes the gap where VMDK/VHD/VHDX had no differential reference
for `check` validation (qemu-img check only supports QCOW2), and
provides a third independent opinion for QCOW2. libyal tools are
optional here — the fuzzer degrades gracefully when they are
unavailable. That is not true of every use of libvhdi in this suite;
see the [differencing oracle cross-check](/components/instar/testing/differencing/#differencing-oracle-cross-check), which CI treats as
mandatory.

### Running locally

```bash
python3 scripts/differential-fuzz.py \
    --instar src/target/release/instar \
    --iterations 100 \
    --seed 42 \
    --log-dir ./fuzz-logs
```

Add `--ops create,convert` (comma-separated op names) to restrict a run to
particular operations.

### CI integration

The fuzzer runs automatically via `.github/workflows/differential-fuzz.yml`
at two tiers, plus by hand:

| Trigger | Iterations | When |
|---------|-----------|------|
| `pull_request` | 100 | PR changes fuzzer script or workflow |
| `schedule` | 1000 | Nightly at 02:00 UTC |
| `workflow_dispatch` | configurable | Manual trigger |

There is no post-merge run. One of 200 iterations used to follow every
push to `develop` that touched `src/`, and was dropped as a fifth of
the nightly's work bought with about 20 minutes of an `xl` runner per
merge, from the pool the merge queue waits on. The same reasoning
removed coverage-guided fuzzing's post-merge run; see "CI integration" in
[coverage-fuzzing.md](/components/instar/testing/coverage-fuzzing/).

Both fuzzing jobs run on virtual-machine runners (`xl`) and not on
bare metal, and that is a containment decision rather than a capacity
one: these are the only jobs in the repository that run an unbounded
number of randomly generated images, for hours, against a tool that
writes files and starts VMs. A runaway run on a VM runner costs the
runner; on bare metal it could cost the host the whole label pool
depends on. Give a new long-running fuzz job a VM runner for the same
reason, even where it needs no KVM.

On failure, the workflow uploads logs as artifacts. The nightly and a
manual run also file GitHub Issues with the `security-audit` label,
including the seed, iteration, image attributes, and a reproduction
command; a pull-request run does not, because its divergences belong
on that pull request, as its red check and its uploaded logs.

Filing is grouped and capped (`--max-issues`, default 5). A run files
one issue per divergence *shape* -- the divergence type, the operation,
the fields that say what diverged (the target format, the libyal tool
and the fields it disagreed on, the measure or map field, the repair
corruption class, and the like; `SHAPE_FIELDS` in the script), and the
first line of instar's stderr with paths, hex values and numbers of
three or more digits taken out -- when it first sees that shape, and at
the end of the run comments on it with how many more iterations diverged
the same way. Once a run has tried its limit, further shapes are only
logged and counted in `summary-<seed>.json`. The limit counts attempts,
since a failed filing is nearly always `gh` itself failing, but the
summary reports `issues_filed` and `issues_failed` apart, so a run whose
filings failed does not claim them. Both rules exist because one
100-iteration pull-request run on 2026-10-17 filed 98 issues for a
single kernel fault (#787); under these rules it would have filed five,
and its log would have said why it stopped.
`tools/ci/test_differential_fuzz_issues.py` holds both, in `ci-tooling`.

### The libyal oracles are mandatory in CI

qemu-img is not the fuzzer's only reference. The libyal parsers --
`vmdkinfo`, `vhdiinfo` and `qcowinfo`, from `libvmdk-utils`,
`libvhdi-utils` and `libqcow-utils` -- are the only *independent* one
for VMDK, VHD and VHDX: qemu-img shares a family of assumptions with
instar, and for a differencing child it has no opinion at all.

Each is optional by default, because a developer host need not have the
packages: a missing tool is warned about, and that format's comparison
is dropped. The trap is that the run then exits 0 and reports the same
"N iterations, 0 divergences" as a run that had every oracle, so
dropping a package from the devcontainer image -- a Dockerfile edit, a
base-image bump that renames one, a Debian package split -- would halve
the oracle coverage of every later nightly with nothing turning red.

So `INSTAR_REQUIRE_LIBYAL` makes the tools mandatory: a missing one
exits 2 naming the tool, its package and the formats that lost their
cross-check, instead of warning. The nightly workflow sets it, since it
rebuilds the image that installs all three. This is the same bargain
`INSTAR_REQUIRE_LIBVHDI` strikes for the integration suite. Every run
also logs which oracles it used, reports them on its `PASSED` line and
records them as `libyal_tools` in `summary-<seed>.json`, so a degraded
run is distinguishable from a clean one after the fact.
`tools/ci/test_differential_fuzz_oracles.py` holds this, in
`ci-tooling`.

The structural comparisons (the VHDX arms and the split VMDK create
arm) have the same bargain, for the same reason. Each can referee an
iteration only when the pin set holds the geometry that iteration
produced; when it does not, the comparison returns no divergence, which
is indistinguishable from a clean one. The outcomes are counted per arm
-- `compared`, `no_pin_for_geometry`, `no_virtual_size`,
`parse_failure`, `truncated_inside_region`, and for the split VMDK arm
`inconsistent` -- and a run in which an arm reached its comparison and
compared *none* of it has a degraded oracle.
`INSTAR_REQUIRE_STRUCTURAL`, which the nightly workflow sets, makes that
a failure naming the arm and its outcomes; without it the run logs the
problem and carries on, since a short local run legitimately lands on no
pinned geometry. The verdict
is recorded as `structural_problems` in `summary-<seed>.json` beside the
raw `structural_outcomes`, so a reader of the summary need not
re-derive it. The rule is "compared nothing" rather than a minimum
ratio because there is no legitimate ratio to compare against: how many
iterations land on a pinned geometry depends on the seed and the
generator, so any fraction would need tuning and would eventually be
tuned down.

### Reproducing a divergence

Each divergence report includes the seed and iteration number. To
reproduce:

```bash
python3 scripts/differential-fuzz.py \
    --instar src/target/release/instar \
    --iterations <ITERATION + 1> \
    --seed <SEED> \
    --fail-fast
```
