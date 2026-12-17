# Multi-extent VMDK phase 13: check and resize

## Status: In progress

## Prompt

Plan the next phase of the multi-extent VMDK plan, which is phase 13:
`check` over instar's own multi-extent output, and a decision on
`resize`. Phase 12 landed `measure` for both `twoGbMaxExtent`
subformats on 2026-12-16 as `455e2e3f`, so every write path and every
prediction path now honours them, and what is left on the read side is
whether instar can tell a damaged split image from a sound one.

## Planning effort

**High.** The arithmetic is trivial and the plumbing turns out to be
already built, but the phase has to choose a correctness standard in a
place where instar and qemu-img disagree about *which stage* rejects a
damaged image, and that choice decides two exit codes a user scripts
against. Choosing it wrongly either ships a false clean or breaks
parity that ten phases have maintained.

Review effort: high, for the same reason.

## Scope

In:

- `check` validates every sparse extent of a `twoGbMaxExtentSparse`
  descriptor, not only the first.
- Per-extent length validation: an extent file shorter than its own
  metadata requires is an error, matching `qemu-img`'s open-time
  refusal.
- The "Backing file not found" wording when an extent file is absent.
  An extent is not a backing file.
- `resize`: the decision, the refusal message, and the two false
  sentences in `docs/resize.md`.
- `docs/check.md`'s sparse-led paragraph, which claims parity instar
  does not have.

Out, and why:

- **Growing a split VMDK by appending extents.** Decision 6. There is
  no oracle: `qemu-img resize` refuses *every* VMDK subformat at every
  pinned version, so this would be instar-only behaviour invented
  against nothing.
- `#1051`, the report lines qemu-img does not print. Pre-existing on
  every VMDK, not created here, and changing the report shape would
  collide with this phase's own test baselines.
- `#927`, `info --chain` reporting a descriptor's allocation without
  its extents. The same first-extent-only shape as the `check` defect
  and worth fixing with the same knowledge, but it is a different
  command with different baselines; decision 7 records why it stays
  filed rather than joining the phase.
- `#1026`, `#1036`. Pre-existing, filed, untouched by this work.

## What the survey found

The intent is three sentences and the survey falsified or qualified
all three. Corrections are made at source in the planning commit
(see *Corrections made at source*).

### check does not refuse split VMDK -- it accepts a broken one

The intent's framing, "`check` over instar's own multi-extent output",
implies the work is to make `check` handle these subformats. It
already handles them. The defect is worse than a refusal: on a
`twoGbMaxExtentSparse` image whose *second* extent is damaged, instar
reports the image clean and exits 0, where `qemu-img` refuses it.

Measured on this host, 2026-12-17, against a 3 GiB
`twoGbMaxExtentSparse` image instar itself created (two extents,
`sp-s001.vmdk` 327,680 bytes and `sp-s002.vmdk` 196,608 bytes), each
command's own exit code captured, no pipelines:

| Damage to extent 2 | `instar check` | `qemu-img check` 10.0.13 |
|---|---|---|
| `gdOffset` set to `0xffff_ffff_ffff_ffff` | **rc=0, "No errors were found on the image."** | rc=1, `Failed to read footer: Input/output error` |
| truncated by 64 KiB | **rc=0, "No errors were found on the image."** | rc=1, `File truncated, expecting at least 196608 bytes` |
| file deleted | rc=1, `error discovering backing chain: Backing file not found: .../sp-s002.vmdk` | rc=1, `Could not open 'sp-s002.vmdk': No such file or directory` |

The same `gdOffset` corruption applied to extent *1* is caught:
`instar check` exits 2 with "1 errors were found on the image."

So two of the three damage classes produce a false clean, and only
outright absence is caught -- with the wrong noun. This is the `#822`
shape recurring on the split subformat: the documentation describes
validation that does not happen.

### Why: the guest walks device 0's first extent and stops

`src/operations/check/src/main.rs:359-395` computes `led_by_sparse`
from the extent table and routes a sparse-led descriptor to
`check_vmdk`, which reads device 0 from offset zero -- that is the
first extent's own VMDK4 header, and its grain directory and tables
are what gets walked. The code comment at `check/main.rs:345-358`
justifies reading only device 0 on the grounds that "extents on a
later device are never read". That justification went stale at phase
3: the host now concatenates *every* extent of a descriptor behind one
device, so the later extents are on device 0, at known offsets.

### The plumbing the phase needs already exists, and this is the big simplification

`ChainExtent` (`src/shared/src/lib.rs:5540-5567`) already carries, per
extent, everything a walk and a length check need:

- `device_offset` (`:5542`) -- where this extent's file begins inside
  the concatenated device.
- `file_length` (`:5552`) -- the real length of the file, measured by
  the host when it opened it to attach it.
- `virtual_span` (`:5556`) -- what the descriptor declares.
- `kind` (`:5562`) -- `KIND_FLAT` or `KIND_SPARSE`.

The guest already reads this slice: `cc.device_extents(0)`
(`src/shared/src/lib.rs:5983-5993`) is called at
`check/main.rs:~381` to compute `all_flat` and `led_by_sparse`, and
`extents_are_sound` is already called at `check/main.rs:388`.

So there is **no ABI change, no call-table change and no new device**
in this phase. Walking extent *N* is the existing `check_vmdk`
machinery run at `device_offset`, and the truncation check is a
comparison between `file_length` and what that extent's header
implies -- two numbers already in the guest's hands and never
compared. This is the same shape as phase 10's finding that the guest
need not write grain tables at all: the intent implies more work than
the tree requires.

### check IS parity work; resize is not

The question that decided phase 12's shape, asked again and measured
rather than assumed (host 10.0.13, plus static builds 6.0.0, 8.2.0 and
10.2.0 from `instar-testdata/qemu-img-binaries/x86_64/<v>/qemu-img`):

- **`qemu-img check` does support split VMDK.** "No errors were found
  on the image.", exit 0, on both `twoGbMaxExtentFlat` and
  `twoGbMaxExtentSparse`, for images created by qemu-img and by
  instar alike. So `check` has an oracle and this half is parity work.
- **`qemu-img resize` supports no VMDK at all.** `qemu-img: Image
  format driver does not support resize`, exit 1, on every subformat
  including `monolithicSparse`, at every version measured. So `resize`
  has no oracle, which is what decision 6 turns on.

Split-flat `check` already agrees with qemu: both exit 0 on a sound
image (measured on a 3 GiB `twoGbMaxExtentFlat`). Nothing in the flat
half of `check` needs changing, which `docs/check.md:120-131` already
describes accurately.

### resize refuses more than the intent says, in one place, with a message the docs contradict

"today it refuses every multi-extent subformat" is true but
understates it. `resize` refuses **every VMDK descriptor**, including
`monolithicFlat`, at a single host site: `probe_resize_target`'s
`other =>` arm at `src/vmm/src/main.rs:13557-13562`, reached from
`run_resize` (`:13378`), printing `resize: format VmdkDescriptor is
not supported for in-place resize`, exit 1. Measured on split sparse,
split flat and monolithicFlat: identical message, rc=1 for all three.

It is **not** a chain like measure's three refusal sites were. The
guest never sees a descriptor, so one site is all there is. The guest's
`UnsupportedSubformat` (`src/crates/resize/src/vmdk.rs:53,100,179`) is
reachable only for a non-`monolithicSparse` VMDK4 *file*, such as
`streamOptimized`, because the guest hardcodes
`subformat: VmdkSubformat::MonolithicSparse` at
`src/operations/resize/src/main.rs:1202`.

Neither `check` nor `resize` carries the `_ => MonolithicSparse`
hazard that phases 10, 11 and 12 each had to close. Verified: the
`_ =>` arms in `resize/main.rs` (`:134`, `:559`, `:901`, `:1315`) are
preallocation, encryption and format, and `check/main.rs:~521` is an
honest "other formats: not supported".

### Two false sentences in the docs, and one stale reason

- `docs/resize.md:646-651` says the multi-extent subformats are
  "currently rejected with `UnsupportedSubformat`". **False.** The
  rejection is host-side with a different message, and
  `UnsupportedSubformat` is a guest code no descriptor reaches. The
  same bullet's stated reason -- "the guest would need several output
  devices open at once" -- is **stale**: phases 3 and 6 replaced
  several devices with host-side concatenation plus a published extent
  table, which is precisely the mechanism that removes that obstacle.
  The bullet argues against the phase on grounds the plan itself
  retired, so leaving it would mislead the next reader into thinking
  appending extents is blocked by plumbing rather than by the absence
  of an oracle.
- `docs/check.md:139-142` says a sparse-led descriptor is "walked as
  before ... exiting 0 when clean, as `qemu-img check` does".
  **Misleading to false.** Only the first extent is walked, nothing in
  the output says so, and the "as `qemu-img check` does" clause is
  falsified by the table above: on a damaged later extent qemu-img
  exits 1 where instar exits 0.
- `docs/resize.md:108` ("monolithicSparse only") and
  `docs/resize.md:464-478` (qemu 6.0.0-10.2.0 cannot resize vmdk) are
  **accurate**; measured.

### #822 is closed and its fix held

`#822` ("check refuses monolithicFlat VMDK, which docs/check.md says
it validates") was closed 2026-12-07 by `f534709f`, with baselines in
`41bc2e37`. The flat path it fixed still agrees with qemu-img.
The intent's "must not widen #822's docs/behaviour mismatch" is
therefore pointed at a closed issue -- but the *class* is live, and
this phase closes the split-sparse instance of it.

### Nothing of the phase has shipped

No per-extent grain walk, no per-extent length validation, and no
subformat-aware resize message exists anywhere in the tree.

### Limits of the survey

- The qemu comparison in the sub-agent's report for the extent-1
  corruption said qemu reported "No errors"; the management session
  re-measured and found qemu exits 1 in **both** corruption cases.
  The table above is the management session's own measurement. The
  sub-agent flagged its own qemu half as unconfirmed, correctly.
- The brief sent to the survey asserted `#934` was open. It is
  **closed**. No finding depended on it.
- Measurements used `src/target/release/instar` built 2026-12-14.
  `git log --since=2026-12-13` over `src/operations/check`,
  `src/operations/resize`, `src/crates/resize` and the two `vmm` sites
  is empty, so the binary is representative for both commands.
- Whether `qemu-img check` validates grain metadata *within* an extent
  it opened successfully is not established. It opened and passed an
  image whose extent-1 `gdOffset` instar rejects, which suggests it
  does not, but a header corruption that defeats open is not evidence
  about the walk. Step 13a settles it.

### Corrections made at source

In the planning commit, so the next reader does not trip over them:

- The master plan's phase 13 intent: rewritten to say that `check`
  accepts these subformats and silently passes a damaged one rather
  than refusing them, that `qemu-img check` supports them and
  `qemu-img resize` supports no VMDK at all, that resize's refusal is
  one host site covering every descriptor rather than a per-subformat
  refusal, and that `#822` is closed with the class still live.
- `docs/plans/index.md`'s row for the plan: the phase 13 description.

`docs/check.md` and `docs/resize.md` are **not** corrected in the
planning commit. They are wrong about behaviour this phase changes, so
they are fixed in step 13g alongside the change, not twice.

## Decisions

1. **The phase fixes the false clean rather than filing it.** A
   validator that calls a damaged image sound is the worst answer it
   can give, and "check over instar's own multi-extent output" is
   exactly this phase's sentence in the master plan. Filing it and
   moving on would leave the plan having shipped a writer for a format
   whose output it cannot validate.

2. **Parity where qemu has an opinion; instar's own strictness where
   it does not.** This is the decision the phase turns on and the one
   most likely to be argued with, so it is argued in full below under
   *The contestable decision*. The rule: damage that `qemu-img`
   rejects at **open** time -- an unreadable extent header, a file
   shorter than its metadata requires -- is rejected by instar at
   chain-discovery time with **exit 1**, matching qemu's stage and
   exit code. Damage that qemu opens through is reported by the grain
   walk as a check error with **exit 2**, which is where instar is
   already stricter than qemu on extent 1 and already documented as
   such.

   Step 13a qualified this, and the qualification belongs here rather
   than only in the measurements: **`qemu-img check` never exits 2 on a
   VMDK at all**, in any of 450 runs, so the open-versus-check stage is
   invisible in qemu's own exit codes. Following qemu's stage therefore
   buys parity only for the open-time cases. For the one grain-level
   fault qemu does catch -- a grain-table entry pointing past EOF --
   qemu exits 1 where instar exits 2. That divergence is deliberate and
   predates this phase: it is what instar already answers for extent 1
   and for every monolithicSparse image, and `docs/check.md:129-131`
   already says the report is instar's and not qemu's. So the second
   half of this rule rests on consistency with instar's own shipped
   convention, not on parity, and changing it would change
   monolithicSparse too. An absent extent is an open-time case and
   already exits 1.

3. **Walk every sparse extent, do not sample.** A walk that stops at
   the first extent is what produced the defect; a walk that stops at
   the first *error* is fine and is what `check_vmdk` already does.

4. **Reuse `check_vmdk` at an offset; do not write a second walker.**
   `device_offset` exists for this. A second walker would drift from
   the first, and the first is the one with mutation coverage.

5. **An extent file longer than its metadata requires is not an
   error.** Only short is. This mirrors the shipped flat rule
   (`docs/check.md:133-137`: a declared span longer than the file is
   served as zeros and qemu-img passes it) and avoids inventing a
   strictness qemu does not have.

6. **`resize` keeps refusing, with a better message.** The honest
   options the intent names are not equally honest. Appending extents
   has no oracle at any qemu version, would be the first instar-only
   write behaviour in a plan whose standard has been byte-identical
   parity, and would need the output-extent machinery pointed at an
   image that already exists -- a materially larger piece of work than
   the rest of this phase combined. The refusal message says that no
   VMDK subformat can be resized in place, by instar or by `qemu-img`,
   so a user who hits it learns it is not an instar gap, and points at
   what to do instead. The decline is recorded in writing in *Future
   work* with this reasoning, as the template requires.

   It does **not** name the subformat, which is what this decision
   first said and what step 13e corrected. The refusal is
   `probe_resize_target`'s `other =>` arm
   (`src/vmm/src/main.rs:13761`), which holds only a
   `shared::ImageFormat`; the descriptor's `createType` is not
   available there, and reading it would mean parsing descriptor text
   inside a pre-launch probe -- the second of the two audited
   exceptions to "format structures are parsed in the guest". That is a
   poor trade for a name the user already knows, having just typed the
   filename.

7. **`#927` stays filed.** `info --chain` has the same
   first-extent-only shape and the knowledge from 13b/13c would
   transfer, but it is a different command with its own baselines
   across the pinned matrix, and widening this phase to a second
   command's output format would put its baselines in the same commit
   as a correctness change. A comment on `#927` recording that phase
   13 established the mechanism is worth more than a rushed fix.

8. **No new issue for the false clean.** It is fixed here, in the
   phase whose scope it is. Filing an issue to close it in the same
   pull request is bookkeeping.

### The contestable decision

Decision 2 splits one defect across two exit codes, and a reviewer
could reasonably want one.

The case for a single code: a user scripting `check` cares whether the
image is sound, and two codes for "extent 2 is damaged" depending on
*how* it is damaged is a distinction the user did not ask for.

The case for two, which I am taking: the stage at which an image is
rejected is observable and already load-bearing elsewhere in instar.
qemu-img's vmdk driver validates extent headers and lengths when it
*opens* the chain, which is why its message is `Could not open
'sp.vmdk'` and its code is 1 -- the same thing it says for a missing
extent, which instar already matches at exit 1 today. If instar
instead walked a corrupt header and reported it as a check error,
`instar check` would exit 2 where `qemu-img check` exits 1 on the same
bytes, and ten phases of this plan have treated a divergence in exit
code from qemu-img as a defect. Meanwhile instar genuinely is stricter
than qemu inside an extent it opened -- `docs/check.md:129-131`
already says the report is instar's and not qemu's -- and collapsing
to exit 1 there would mean *losing* the grain-level errors instar
already finds on extent 1 today, which would be a regression.

So the split is not arbitrary: it follows where qemu-img's own
validation boundary sits. What would change my mind is step 13a
measuring that qemu-img's vmdk driver does *not* validate extent
length at open -- that the truncation refusal comes from somewhere
else -- in which case the truncation case moves to exit 2 and only the
unreadable-header case stays at exit 1. That is why 13a runs first and
gate 1 holds the rest.

**13a reported and the gate did not fire.** Truncation below the
metadata length is refused by `qemu-img info` itself at every version
measured, so it is an open-time case and stays at exit 1; the rule
stands as written. One sentence of the argument above does not. "Ten
phases of this plan have treated a divergence in exit code from
qemu-img as a defect" is the right standard for the open-time cases,
but it cannot be the reason for the exit-2 half, because qemu has no
exit 2 for VMDK to diverge from. Decision 2 carries that correction.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 13a | high | opus | none | **Establish the oracle boundary.** Build a damage matrix against `qemu-img` and record it in the plan's *Measurements*, changing no source. For both split subformats, for extent positions 1, 2 and last, apply each damage class: unreadable VMDK4 magic; `gdOffset` past EOF; `gdOffset` valid but grain-directory entry past EOF; file truncated below its metadata length; file truncated inside the grain data; file absent; declared span longer than the file; declared span shorter than the file. For every cell record `qemu-img check`'s stdout, stderr and exit code, and whether the refusal came at open or at check -- distinguish them by also running `qemu-img info`, which opens but does not check. Use the host's 10.0.13 and at least three static builds from `instar-testdata/qemu-img-binaries/x86_64/<v>/qemu-img` including 6.0.0 and 10.2.0. Build fixtures with `instar create -f vmdk -o subformat=...` and with `qemu-img create`, and confirm the two agree before damaging them. Capture each binary's own exit code, never a pipeline's, and never pipe evidence through `head`/`tail`. Work in a scratch directory under the session scratchpad, never in the repository. Report the matrix as a table plus the raw transcripts. **Commit subject: `Measure what qemu-img validates and when.`** |
| 13b | high | opus | none | **Host-side per-extent validation at chain discovery.** In `src/vmm/src/main.rs`, where the descriptor's extents are laid out (`layout_descriptor_extents`, ~`:5470-5500`) and where `run_check` discovers the chain (~`:18097-18120`), add the open-time validations that 13a's matrix assigns to exit 1, and fix the "Backing file not found" wording so a missing *extent* is named an extent rather than a backing file -- that message is shared with `map` and `measure`, so change it where it is produced and check every caller's tests. Every field you need is already on `ChainExtent` (`src/shared/src/lib.rs:5540-5567`): `file_length` is the measured length of the real file and `virtual_span` is what the descriptor declares. Do not add an ABI field. An extent file *longer* than required is not an error (decision 5). Match qemu's message shape as 13a recorded it, without copying its text verbatim where instar's own phrasing is clearer. Host unit tests for each new refusal. **Commit subject: `Validate a descriptor's extents at discovery.`** |
| 13c | xhigh | opus | worktree | **Walk every sparse extent in the guest.** In `src/operations/check/src/main.rs`, replace the first-extent-only behaviour with a loop over `cc.device_extents(0)`. For each `KIND_SPARSE` extent, run the existing `check_vmdk` grain walk rebased to that extent's `device_offset`; `KIND_FLAT` extents have nothing to walk, as today. Do not write a second walker (decision 4) -- parameterise the existing one by base offset. The stale justification comment at `check/main.rs:345-358` must be rewritten, not appended to: it argues that later extents are on later devices, which phase 3 made untrue. Aggregate errors across extents and report them as `check_vmdk` already reports them for one; stop at the first error within an extent, as it already does. Constraints: this is a `no_std` guest binary; `src/check.bin` is 65,504 of 786,432 bytes today, so there is room, but run `make check-binary-sizes` and record the new figure. Verify with `make test-rust` and the touched Python classes; do **not** run `make test-ci` or `make test-integration` -- they take this host down (instar#996). **Commit subject: `Check every sparse extent, not just the first.`** |
| 13d | high | sonnet | none | **Integration tests for the damage matrix.** Add a Python integration test module covering 13a's matrix for both split subformats, asserting instar's exit code and message against the oracle 13a recorded, including the cases that must stay exit 0 so a future change cannot quietly tighten them. Follow `tests/test_measure_vmdk_split.py` (phase 12, 14 tests in 4 classes) for structure, and the `instar-add-test-image` conventions for fixtures. Fixtures are created at test time, not committed: a split-sparse extent is mostly holes and git-LFS stores holes as bytes. Register the module wherever the suite requires it and run it with `stestr run <module>`, classifying the run with `tools/ci/check-stestr-run.sh <log> <expected>` rather than reading the totals block, which prints `Failed: 0` for a run that lost a worker. **Commit subject: `Test check against a damaged split VMDK.`** |
| 13e | medium | sonnet | none | **The resize refusal message.** At `src/vmm/src/main.rs:13557-13562`, make the message name the subformat it refused and state that `qemu-img` refuses every VMDK subformat too, so the user learns it is not an instar gap. Keep exit 1. Do not touch the guest's `UnsupportedSubformat` path (`src/crates/resize/src/vmdk.rs`), which is reachable only for a VMDK4 file such as `streamOptimized` and is not what a descriptor hits. Add or update host unit tests, and update any existing test that asserts the old message text. **Commit subject: `Explain why resize refuses a VMDK descriptor.`** |
| 13f | medium | sonnet | none | **Mutation-test the new validation.** Add cases to `tools/mutate-differencing.sh` for each new refusal in 13b and for the per-extent loop in 13c, proving a test fails when each is broken. Raise `EXPECTED_CASES` (260 today, `:655`), add the group, and update `docs/testing/differencing.md` -- the count appears at `:122`, in the group table, and in the total at `:157`, and all three must agree. **Bash reads a script incrementally as it runs, so never edit this script while a run of it is in flight** -- phase 11 lost a step to exactly that. Run each mutant under `timeout` and count a timeout as killed. Restore every mutated file from a copy, never with `git checkout <dir>`, and clear `__pycache__` after restoring a Python file: CPython trusts a `.pyc` on (mtime, size) at one-second granularity, so a same-length mutant restored in the same second goes on running. Confirm `git status --short` is empty afterwards. **Commit subject: `Mutate the split VMDK check validation.`** |
| 13g | medium | sonnet | none | **Documentation.** Fix the two false claims this phase's change makes fixable: `docs/check.md:139-142`, whose "as `qemu-img check` does" clause is falsified for a damaged later extent and which never says later extents were skipped; and `docs/resize.md:646-651`, which names the wrong refusal code and whose "several output devices" reason was retired by phases 3 and 6 -- replace the reason with the real one, the absence of any qemu oracle. Update `docs/format-coverage.md`'s check and resize rows if they distinguish these subformats, and `docs/check.md:120-131`'s flat paragraph only if 13a found it inaccurate. State the new per-extent guarantee in `docs/check.md` positively, so the next reader can tell what is validated without reading the code. No plan phase, step or decision numbers in any shipped file, and no reference to `PLAN-*.md`. **Commit subject: `Document what check validates across extents.`** |

Steps run in order. 13b and 13c both touch the check path and 13c's
test run would trip over 13b's half-finished tree, so they do not
parallelise. 13d depends on 13a's matrix and on both fixes being in
place. 13e and 13g touch disjoint files from each other but 13g must
read 13e's final message text, so it runs last.

## Gates

**Gate 1, after 13a and before 13b.** 13a's matrix decides decision
2's boundary. If it shows `qemu-img` validates extent length somewhere
other than open, the truncation case moves from exit 1 to exit 2 and
13b and 13c both change shape. Stop and report the matrix before
either runs.

**Gate 2, after 13c and before 13d.** If the per-extent walk costs
more guest binary than `make check-binary-sizes` allows, or if
rebasing `check_vmdk` turns out to need a second walker after all
(decision 4 failing), that is a design change and not a step
adjustment. Report rather than improvise.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The per-extent walk changes `check`'s report for *sound* split images, breaking existing baselines. | 13d asserts the sound cases stay exit 0 with an unchanged report before the damaged cases are added. The management session re-runs the existing `test_check*` classes after 13c and compares the report text for a sound image byte for byte against the pre-change binary. |
| Rebasing `check_vmdk` introduces an offset bug that reads extent 1's metadata while believing it is extent 2's, which would pass every sound-image test and fail only on damage. | 13d's matrix damages extent 2 specifically and asserts the error names extent 2. 13f mutates the base-offset computation; a mutant that drops the rebase must be killed. |
| Exit code 1 at discovery for a corrupt header regresses a user who today gets exit 0 and a scripted "clean". | That is the point of the phase, and it matches qemu-img. Called out in 13g's documentation as a behaviour change, and in the pull request body. |
| `make check-binary-sizes` fails because the loop costs more than the 720 KiB of headroom. | Gate 2. `src/check.bin` is 65,504 bytes today, 8% of the cap, so the risk is low but the gate is cheap. |
| The shared "Backing file not found" message is changed in 13b and breaks `map` or `measure` tests. | 13b's brief names the sharing explicitly and requires checking every caller's tests. The management session greps for the string across `tests/` before committing 13b. |
| Editing `tools/mutate-differencing.sh` during a run of it loses a step silently. | 13f's brief states the hazard. The management session confirms no run is in flight before 13f starts. |

## Definition of done

Falsifiable items. Each is checked and reported as passed or failed,
not ticked.

1. `instar check` on a `twoGbMaxExtentSparse` image whose **second**
   extent has a corrupt `gdOffset` exits non-zero. Today it exits 0.
2. The same, for the second extent truncated below its metadata
   length. Today it exits 0.
   13a widened this: truncation is a false clean at **every** position,
   extent 1 included, so the criterion covers extent 1 as well.
3. The same, for a corrupt grain-directory entry in the second extent.
4. The exit code in items 1-3 is the one 13a's matrix assigns, and the
   plan's *Measurements* records the matrix it was taken from.
5. `instar check` on a **sound** split image of either subformat still
   exits 0, and its report text is byte-for-byte what the pre-change
   binary produced for the same image.
6. `instar check` on a sound split image of either subformat agrees
   with `qemu-img check`'s exit code on the host version and on at
   least three pinned versions including 6.0.0 and 10.2.0.
7. A missing extent file produces a message that does not contain the
   words "Backing file", and `map` and `measure` still pass their own
   tests for the same condition.
8. `instar resize` on all three of split sparse, split flat and
   monolithicFlat says that instar cannot resize a VMDK descriptor in
   place and that `qemu-img` cannot resize any VMDK subformat either,
   and points at `convert` or `create`; exit stays 1. It does not name
   the subformat and does not print the format enum's `Debug` name --
   see decision 6, which 13e corrected. `monolithicSparse` still
   resizes at exit 0, so the message must not claim instar cannot
   resize any VMDK. Every other unsupported format keeps the previous
   generic wording.
9. No sentence in `docs/check.md` or `docs/resize.md` states a
   behaviour the binary does not have. Checked by re-reading every
   claim in `docs/check.md:118-150` and `docs/resize.md:104-112` and
   `:640-660` against a command run.
10. `docs/resize.md` no longer says the multi-extent subformats are
    rejected with `UnsupportedSubformat`, and no longer gives "several
    output devices" as the reason appending extents is unsupported.
11. `grep -rn 'PLAN-\|phase 1[0-9]\|decision [0-9]' ` over the diff's
    non-plan files returns nothing.
12. `make test-rust` passes with zero failures, and the test count is
    recorded against phase 12's 3,850.
13. `make test-rust-one RUST_TEST_CRATE=...` passes for every crate the
    diff touches.
14. The new Python module runs with zero failures and zero skips, and
    `tools/ci/check-stestr-run.sh` classifies the run as complete with
    no worker lost.
15. The existing `test_check*` classes pass with zero failures.
16. Every mutant added in 13f is killed, with the harness's own exit
    code captured, and `src/` and `tests/` are pristine afterwards
    (`git status --short` empty).
17. `tools/mutate-differencing.sh --check-patterns` reports every
    pattern landing and none drifted, and `--list` agrees with
    `EXPECTED_CASES`.
18. The case count agrees in `tools/mutate-differencing.sh`,
    `docs/testing/differencing.md:122`, its group table and its total.
19. `make check-binary-sizes` passes, and `src/check.bin`'s new size is
    recorded against today's 65,504.
20. `pre-commit run --all-files` exits 0, with new files `git add`ed
    first -- it is blind to untracked files and will report all-Passed
    without them.
21. The master plan's phase 12 row reads `Complete` with `455e2e3f`,
    and `docs/plans/index.md` carries the matching ✓.

22. `instar check` on an extent whose VMDK4 magic is overwritten exits
    1 at discovery, not 63. Today extent 1 exits 63 with "This image
    format (raw) does not support checks", because instar falls back to
    reading the first extent as a raw file, and a later extent exits 0.
    Found by 13a, beyond what the plan anticipated.

23. `instar check` on an extent truncated *inside* its grain data, with
    its metadata intact, still exits 0 **at the default 64 KiB sector
    size**, which is the size qemu-img uses and the one 13a measured.
    qemu-img accepts this and so must instar; it is the sparse analogue
    of decision 5, and 13d tests it as a case that must not tighten.
    At `--sector-size 512` or `4096` instar exits 2 instead, where
    qemu-img still exits 0. This is **pre-existing, with a
    qualification 13d measured that 13c's report did not**: a
    `monolithicSparse` image *written by qemu-img* already answered 2 at
    those sizes before this phase, but one written by instar answers 0,
    because instar's own writer places the grain directory after the
    grains, so cutting the tail removes metadata rather than a grain.
    The precedent therefore holds for qemu-layout images only, and the
    plan's earlier flat claim that "monolithicSparse already answered 2"
    was too general. The split subformats still gain no strictness that
    a qemu-layout monolithicSparse did not already have. Holding exit 0
    at every sector size would need a partial-grain tolerance that does
    not exist for either layout, so it is not invented here.

24. A grain-table entry in the **first** extent that points past that
    extent's own end now exits 2, where it exited 0 before because the
    first extent was bounded by the whole concatenated device rather
    than by its own file. An entry addressing another extent's bytes is
    corrupt, so this is a further false clean closed rather than a
    regression; it changes `Image end offset` on an error path for a
    damaged image, which definition-of-done item 5 does not cover
    because that item is about sound images. `monolithicSparse` is
    unaffected, its device being its one file.

## Measurements

### What qemu-img and instar do with a damaged split extent, 2026-12-17

Host `qemu-img` 10.0.13; `instar` built 2026-12-14 from sources
unchanged for `check` and `resize` since. Fixture: `instar create -f
vmdk -o subformat=twoGbMaxExtentSparse sp.vmdk 3G`, giving
`sp-s001.vmdk` (327,680 bytes), `sp-s002.vmdk` (196,608) and a 383-byte
descriptor. Each command's own exit code; no pipelines; files restored
and compared against backups after every case.

Baseline, undamaged: `instar check` rc=0, "No errors were found on the
image. / 64/32832 = 0.19% allocated, 0.00% fragmented / Image end
offset: 273920". `qemu-img check` rc=0, "No errors were found on the
image."

| Case | instar | qemu-img |
|---|---|---|
| extent 2 `gdOffset` = `0xffff...` | rc=0, "No errors were found" | rc=1, `Could not open 'sp.vmdk': Failed to read footer: Input/output error` |
| extent 2 truncated 64 KiB | rc=0, "No errors were found" | rc=1, `Could not open 'sp.vmdk': File truncated, expecting at least 196608 bytes` |
| extent 2 deleted | rc=1, `error discovering backing chain: Backing file not found: .../sp-s002.vmdk` | rc=1, `Could not open 'sp.vmdk': Could not open 'sp-s002.vmdk': No such file or directory` |
| extent 1 `gdOffset` = `0xffff...` | rc=2, "1 errors were found on the image. / Data may be corrupted ... / Image end offset: 524288" | rc=1, same footer error |

### Split-flat check agrees already, 2026-12-17

3 GiB `twoGbMaxExtentFlat` created by instar: `instar check` rc=0,
"No errors were found on the image. / Image end offset: 3221225472".
`qemu-img check` rc=0, "No errors were found on the image."

### resize refuses every VMDK, both sides, 2026-12-17

| Command | Result |
|---|---|
| `instar resize sp.vmdk 4G` (split sparse) | rc=1, `resize: format VmdkDescriptor is not supported for in-place resize` |
| `instar resize fl.vmdk 4G` (split flat) | rc=1, identical message |
| `instar resize mf.vmdk 2G` (monolithicFlat) | rc=1, identical message |
| `qemu-img resize sp.vmdk 4G` | rc=1, `qemu-img: Image format driver does not support resize` |

Cross-checked by the survey against static builds 6.0.0, 8.2.0 and
10.2.0: `qemu-img resize` refuses every VMDK subformat at each.

### Guest binary headroom, 2026-12-17

`src/check.bin` 65,504 of 786,432 bytes (8%). `src/resize.bin` 91,656
(12%).

### Where qemu-img's validation boundary sits, 2026-12-17 (step 13a)

Method. Three 5 GiB fixtures, so three extents (2 GiB, 2 GiB, 1 GiB
for the sparse and flat subformats alike): `sp` (blank
`twoGbMaxExtentSparse`, no grains), `spd` (the same with one 64 KiB
grain written into each extent, built by `qemu-img convert` from a raw
file) and `fl` (`twoGbMaxExtentFlat`). Each damage class was applied to
extent 1, 2 and 3 (last) in a fresh copy: 75 cells, each run through
`qemu-img info` and `qemu-img check` at 10.0.13, 6.0.0, 7.2.0, 8.2.0,
9.0.0 and 10.2.0, and `instar check`, 975 commands, each one's own exit
code, stdout and stderr captured, no pipelines. Transcripts are in the
13a session scratchpad (`results/<fixture>/<position>/<class>/`);
they are not committed. `qemu-img info` opens the image and does not
check it, so a failure there is an open-time refusal and a failure only
in `check` is a check-time one. The fixtures were never damaged in
place and the pristine copies were re-hashed afterwards.

Every qemu-img cell below is **identical across all six versions**
(exit codes, stdout and stderr, down to the message text, in all 75
cells) and **identical across extent positions 1, 2 and last** apart
from the extent's own length or sector number in the message. `sp` and
`spd` agree on every class they share.

| Damage (extent file unless stated) | qemu `info` | qemu `check` | Stage | `instar check`, extent 1 | `instar check`, extent 2 and last |
|---|---|---|---|---|---|
| 1. VMDK4 magic overwritten | rc 1 `Image not in VMDK format` | rc 1, same | **open** | rc 63 `This image format (raw) does not support checks` | rc 0, clean |
| 2. `gdOffset` = `0xffff_ffff_ffff_ffff` | rc 1 `Failed to read footer: Input/output error` | rc 1, same | **open** | rc 2, 1 error | rc 0, clean |
| 2b. `gdOffset` = `0x10000000` sectors (not the sentinel) | rc 0 | rc 0, clean | none | rc 2, 1 error | rc 0, clean |
| 3. grain-directory entry 0 = `0x10000000` | rc 0 | rc 0, clean | none | rc 2, 1 error | rc 0, clean |
| 3b. grain-table entry for the one grain = `0x10000000` | rc 0 | rc 1; stderr `ERROR: cluster offset for sector N points after EOF`, `qemu-img: Check failed: Invalid argument`; stdout empty | **check** | rc 2, 2 errors | rc 0, clean |
| 4a. truncated to metadata length minus 512 | rc 1 `File truncated, expecting at least 327680 bytes` (196608 for extent 3) | rc 1, same | **open** | rc 0, clean | rc 0, clean |
| 4b. truncated to 512 bytes | rc 1, same message | rc 1, same | **open** | rc 0, clean | rc 0, clean |
| 5. truncated 32 KiB into its grain | rc 0 | rc 0, clean | none | rc 0, clean | rc 0, clean |
| 6. file absent | rc 1 `Could not open 'sp.vmdk': Could not open 'sp-s002.vmdk': No such file or directory` | rc 1, same | **open** | rc 1 `Backing file not found: .../sp-s002.vmdk` | rc 1, same |
| 7. descriptor span +65,536 sectors, flat | rc 0 | rc 0, clean | none | rc 0, clean | rc 0, clean |
| 7. same, sparse | rc 0, virtual size unchanged | rc 0, clean | none | rc 0, clean | rc 0, clean |
| 8. descriptor span -65,536 sectors, flat | rc 0 | rc 0, clean | none | rc 0, clean | rc 0, clean |
| 8. same, sparse | rc 0, virtual size unchanged | rc 0, clean | none | rc 0, clean | rc 0, clean |

Classes 2b and 3b are additions to the brief's eight. 2b is needed
because `0xffff_ffff_ffff_ffff` is qemu's "grain directory is in a
footer" sentinel, so class 2 exercises the footer path and says nothing
about a merely wrong `gdOffset`. 3b is the only class that reaches the
grain walk.

#### What the matrix settles

1. **Truncation below the metadata length is refused at open, at every
   version.** `qemu-img info` fails with the same message as `check`,
   so the trigger for gate 1 ("qemu validates extent length somewhere
   other than open") is **not met** and decision 2's truncation case
   stays at exit 1 at discovery. The same holds for an unreadable
   magic, the footer sentinel and an absent extent.
2. **The open-time length test is sharp and measured to the byte.** On
   an extent whose header says 640 sectors of metadata (327,680 bytes),
   a file of 327,168 bytes is refused and one of 327,169 bytes opens.
   That is consistent with qemu comparing the file length rounded up to
   a whole sector against `overhead * 512`; the rounding is inferred
   from that threshold, the threshold itself is measured. A file longer
   than the metadata requires is never refused, which agrees with
   decision 5.
3. **qemu-img check never exits 2 on a VMDK.** Across all 450 qemu
   `check` runs the exit code is 0 or 1 and nothing else, including
   for the one class (3b) where it finds a grain-level fault. It
   reports that as `Check failed: Invalid argument` and exit 1, not as
   a corruption count. **This qualifies decision 2's rationale.** The
   plan argues that stage decides the exit code because qemu exits 1
   for an open-time refusal; but qemu also exits 1 for a check-time
   one, so the open/check split is **invisible in qemu's exit codes**.
   Exit 2 for a grain-level fault in a later extent is instar's own
   convention (it is what instar already does on extent 1, and
   `docs/check.md` already says the report is instar's), not parity.
   The decision can still stand on that basis, and the open-time cases
   still need exit 1 to match qemu, but the sentence "instar would
   exit 2 where `qemu-img check` exits 1 on the same bytes" is true of
   class 3b as well, so decision 2's text should say that this
   divergence already exists on extent 1 and is deliberate, rather than
   present parity as the reason for the split.
4. **qemu-img check does validate grain metadata inside an extent it
   opened, but only the grain-table entries, and weakly.** Class 3b is
   caught, at check, naming the guest sector. Classes 2b and 3 are not:
   qemu opens through a `gdOffset` or a grain-directory entry that points
   past EOF and reports the image clean. Reading such an image back
   with `qemu-img convert -O raw` exits 0 and silently returns zeros
   for the data that was in the unreachable table (measured: the first
   differing byte is the grain at 2 GiB + 1 MiB). The mechanism, a read
   past EOF being zero-filled by the file layer, is inferred, not
   measured. instar is stricter than qemu here on extent 1 (exit 2 on
   2b and 3 where qemu exits 0), as `docs/check.md` already says.
5. **qemu-img check does not catch a truncated grain.** It rejects a
   grain-table entry only when the grain *starts* at or beyond the end
   of the file: with the extent cut to exactly the metadata length
   (327,680) `check` exits 1, at 327,681 bytes it exits 0 with the grain
   missing 65,535 of its 65,536 bytes. Class 5 therefore exits 0 at
   qemu, and a read-back (`convert -O raw`, exit 0) returns zeros for
   the cut tail (first differing byte at offset 2 GiB + 1 MiB +
   32,768). `instar check` agrees with qemu on class 5, so no extra
   strictness is expected of the phase there, and the plan's "file
   truncated inside the grain data" case should be tested as **stays
   exit 0**, matching decision 5's spirit, not as an error.
6. **For a sparse extent qemu ignores the descriptor's declared span.**
   Editing a sparse extent's span in the descriptor leaves `qemu-img
   info`'s virtual size at 5 GiB for both a longer and a shorter span,
   so there is no span-versus-file test to mirror for sparse. (That
   qemu takes the size from the extent's own header is inferred.) For
   a flat extent the descriptor span is honoured (5.03 GiB and 4.97
   GiB) and qemu-img accepts a span that disagrees with the file in
   either direction. Both agree with the shipped flat rule in
   `docs/check.md:133-137`.

#### instar against the same cells

Extents 2 and last are checked for nothing. `instar check` exits 0 and
reports the image clean for classes 1, 2, 2b, 3, 3b, 4a and 4b on both
of them, which is the defect this phase exists for, now measured for
the whole matrix and for a third extent. The only non-zero results are
extent 1 (rc 2 for 2, 2b, 3 and 3b; rc 63 for 1) and an absent extent
at any position (rc 1).

**Three things the 2026-12-17 table above did not record:**

- **Truncating extent 1 is also a false clean.** `instar check` exits 0
  on an extent 1 cut below its metadata (4a, 4b); qemu-img exits 1. The
  four-row table above only truncated extent 2, so the fix is not
  confined to later extents.
- **A bad magic on extent 1 exits 63**, with `This image format (raw)
  does not support checks`: instar falls back to treating the first
  extent as a raw file. qemu-img exits 1. This is a third code on the
  same damage and should be an open-time exit 1 like the others.
- A missing extent produces `Backing file not found` at **all three
  positions and both subformats**, so the wording fix is needed for
  flat as well as sparse.

Nothing in the earlier table is contradicted: extent 2 `gdOffset` and
extent 2 truncation are false cleans again (rc 0), extent 2 deleted is
rc 1 with the same message, and extent 1 `gdOffset` is rc 2.

#### Notes and limits

- **Fixtures agree before damage.** `instar create` and `qemu-img
  create` give byte-identical extent files for both subformats. The
  descriptors differ in exactly one line, `CID=`: instar writes the
  fixed `fffffffe` and qemu a random value. Anything that calls the two
  outputs "byte-identical" is therefore comparing with the CID
  normalised. This is not a defect. Both fixtures check clean under
  both tools.
- **The data-bearing fixture is qemu-built only.** The release binary
  (built 2026-12-14) refuses `convert -O vmdk --subformat
  twoGbMaxExtentSparse`, listing only `monolithicSparse`,
  `streamOptimized` and `monolithicFlat`, although `docs/convert.md`
  describes it. Not investigated: the binary may predate that work.
  `check` and `resize` are unaffected, and the blank-fixture results,
  which use instar's own `create`, agree with the data fixture's.
- Class 7 and 8 on a sparse extent also show a pre-existing difference
  outside this phase: `instar info` reports the descriptor's span
  (5.03 GiB and 4.97 GiB) where qemu-img reports the header's 5 GiB.
  Not checked against the code and not part of `check`.

## Future work

- **Growing a split VMDK by appending extents is declined**, not
  deferred pending plumbing. The reason is the absence of an oracle:
  `qemu-img resize` refuses every VMDK subformat at every version
  measured, so there is nothing to be byte-identical to, and this plan
  has held to byte-identical parity for ten phases. The plumbing
  objection recorded in `docs/resize.md` was retired by phases 3 and 6
  and should not be cited again. Should instar ever want this, it is a
  plan of its own, and its first phase is deciding what "correct"
  means with no reference implementation.
- **`#927`**, `info --chain` reporting a descriptor's allocation
  without its extents, is the same first-extent-only shape this phase
  fixes in `check`. Decision 7 keeps it filed; a comment recording the
  mechanism goes on the issue when this phase lands.
- **`#1051`**, the report lines qemu-img does not print, is untouched
  and its fix would change this phase's own baselines.
- **`#1115`**, `info` describing a split VMDK whose sparse extent is
  truncated, where `qemu-img info` refuses it at exit 1 and `check`
  now refuses it too. Filed from this phase: the measurement is that
  `instar info` exits 0 and reports a sound 3 GiB image for a file
  `instar check` refuses at exit 1, so two subcommands disagree about
  whether it can be opened. Left alone here because making `info`
  refuse would change its describe-anything contract rather than fix a
  defect, and that is a decision rather than a patch.
- **`#1116`**, `info` sizing a split VMDK from the descriptor's
  declared spans where `qemu-img` uses each extent header's capacity.
  Also filed from this phase, and sharper than it first looked: with
  extent 1's declared span halved and its header untouched, `instar
  info` answers 2 GiB and `qemu-img info` answers 3 GiB, both at exit
  0, and the per-child sizes differ too. It is partly an internal
  inconsistency, since the attach-time tests already refuse some
  header-versus-span disagreements, so whichever source is made
  authoritative should match what those refusals enforce.
- **An error report does not say which extent was damaged.** `check`
  answers "1 errors were found on the image" for a fault in any extent,
  and neither the human report nor the JSON names the extent, so a
  reader of a sixty-four-extent image is left to find it. 13d measured
  this and its tests damage each position separately rather than
  asserting a name. Fixing it means carrying extent identity through
  the guest's error reporting, which is more than a wording change, so
  it is recorded here rather than taken on at the end of this phase.
  It is also the complement of the allocation limitation above: the
  report describes the first extent and names no other.

## Bugs fixed during this work

To be filled in as the phase runs. Expected: the false clean on a
damaged later extent, and the "Backing file not found" wording for an
extent.

## Execution notes

### The back brief, 2026-12-17

All four points answered before any step ran, in one sitting:

1. **Decision 2, the exit codes:** follow qemu's boundary. Exit 1 at
   discovery for damage qemu rejects when opening; exit 2 from the
   grain walk for damage it opens through. 13a then qualified the
   *reason* for the second half, and decision 2 records that.
2. **Decision 6, resize:** keep refusing, with a message that names the
   subformat and says qemu-img refuses too. Appending extents is
   declined, not deferred.
3. **The behaviour change ships as the fix.** `check` will exit
   non-zero on images it reports clean today; that is the defect being
   corrected, and it is called out in the documentation step and the
   pull request body.
4. **This session may push and open the pull request** when the
   definition of done has been run.

### Gate 1, after step 13a, 2026-12-17

**The gate did not fire; the plan's rule stands.** 13a ran 975
commands over 75 damage cells at six qemu versions. Truncation below
the metadata length is refused by `qemu-img info` itself, so it is an
open-time case and keeps exit 1, which is what gate 1 existed to
confirm. Every qemu cell agreed across all six versions and across
extent positions.

Three things 13a found that the plan did not anticipate, all recorded
at source rather than carried as a side note:

- **Truncation is a false clean at every position**, extent 1
  included, not only in later extents. Definition of done item 2 is
  widened accordingly. The per-extent length check fixes all positions
  at once, so this costs no extra work.
- **A corrupt magic on extent 1 exits 63**, because instar falls back
  to reading that extent as raw. That is a third exit code for one
  damage class and it is wrong on a VMDK that is checkable; it becomes
  an open-time exit 1 in 13b. New definition of done item 22.
- **Truncation inside the grain data must stay exit 0.** qemu accepts
  it, so 13d tests it as a case that must not tighten. New item 23.

Two observations outside the phase's scope, neither acted on:

- `instar info` reports a sparse extent's declared descriptor span
  where qemu-img reports the header's capacity, so a descriptor whose
  span was edited reads as 5.03 GiB against qemu's 5 GiB. Pre-existing,
  not part of `check`, and to be filed rather than fixed here.
- Instar's and qemu's split VMDK output differ in the `CID=` line --
  instar writes a fixed `fffffffe`, qemu a random value -- with the
  extent files byte-identical. Not a defect, but it means the
  "byte-identical to qemu-img" claims in phases 10 and 11 are
  comparisons with the CID normalised, which is worth knowing when
  reading them.

### Gate 2, after step 13c, 2026-12-17

**The gate did not trip.** A sound split image's report is byte-for-byte
what the pre-change binary produced -- verified independently in the
management session against a report measured before 13c ran, not only
against the step's own before-and-after -- and `src/check.bin` grew
from 65,504 to 66,688 bytes, 8% of the 786,432-byte cap, so
`make check-binary-sizes` passes.

The report is unchanged because only later extents' *errors* are folded
into the result; their cluster counts are not. So `check` still reports
allocation for the first extent alone on a multi-extent image. That is
deliberate for this phase: accumulating the counts would change the
`64/32832` line, which is the line `#1051` is already about and which
13d's tests assert. It is a limitation to state in the documentation,
not a silent one, and it is the same shape as `#927` on the `info`
side.

Three things needed a decision and all three are recorded as criteria
rather than left in a report. Truncation inside the grain data stays
exit 0 at the default sector size and exits 2 at 512 and 4096, which
13c measured to be what `monolithicSparse` already did, so no tolerance
was invented (item 23). A grain-table entry in the first extent that
points past that extent's own end now exits 2, a further false clean
closed (item 24). The source-size ratchet for the check operation was
raised from 4,656 to 4,789 lines, the whole of the growth being the
per-extent walk and its helper.

One brief premise of this session's was wrong again and the step
declined it. The comment at the top of the guest's chain handling says
"extents on a later device are never read"; the brief called that stale
after phase 3, but it refers to a descriptor further down a *backing
chain*, which check still does not walk, and it is true. What misled
was the neighbouring sparse-led paragraph, and that is what was
rewritten.

### Steps run out of order, 2026-12-17

13e ran before 13d, against the plan's table order. The resize message
is what criterion 8 asserts and what the documentation step has to
quote, so writing the integration tests before the message existed
would have meant writing them against a string that was about to
change. Nothing else in either step depends on the other.

### The binary used for measurement, 2026-12-17

13a's qemu-img columns are independent of instar's build, but its
`instar check` columns were taken with `src/target/release/instar` from
2026-12-14. That binary's own `convert --subformat` help lists only
`monolithicSparse`, `streamOptimized` and `monolithicFlat`, so it was
built from a tree predating phase 11's convert work despite its
timestamp, and the management session's first claim that it was
representative rested on too narrow a window of history -- the
`check` and `resize` paths were in fact touched repeatedly through
December. The binary was rebuilt from this branch before any of 13a's
instar-side results were relied on, and the headline cells were
re-measured against it.

## Back brief

Points for the operator before any step runs:

1. **Decision 2, the two exit codes.** Damage qemu-img rejects at open
   becomes exit 1 at discovery; damage it opens through becomes exit 2
   from the walk. The alternative is one code for both. This is the
   contestable decision and it is argued above; gate 1 is where 13a's
   evidence could overturn it.
2. **Decision 6, resize.** Keep refusing with a better message, rather
   than growing by appending extents. The intent presents both as
   honest; I judge only one is, because the other has no oracle.
   Confirm the decline is acceptable, since it is recorded in writing
   and closes the question for the plan.
3. **A behaviour change ships.** `instar check` will exit non-zero on
   images it today calls clean. Anything scripting `check` against a
   damaged split VMDK and expecting 0 changes answer. This is the fix,
   but it is worth knowing before it lands.
4. **May this session open the pull request** when the phase is done,
   or push only?
