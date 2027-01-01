# Splitting the VMM's main.rs

## Status: In progress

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

The request was to address
[#1216](https://github.com/shakenfist/instar/issues/1216), which asks
for the seams to be decided and the work sized before anything moves.
The survey below did that on 2026-12-28 against `2dc7946f`, and the
operator chose a master plan over an immediate split. No code has
moved.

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

`src/vmm/src/main.rs` is 32,639 lines, about 24,000 of them outside
test modules. It has no reading order, because it is not one thing.
237 commits touched it in the three months to 2026-12-28, as did 20 of
the last 60 merged pull requests.

### The seams

Each top-level item was attributed to the `run_<subcommand>` functions
that can reach it by name. This is a word-matching approximation rather
than a compiler's call graph, so treat the numbers as sizing, not as a
move list. Line counts include doc comments and are rounded.

| Part | Lines | What it is |
|------|-------|------------|
| Reached by one subcommand | 16,700 | The host half of each of the seventeen subcommands |
| Shared | 7,500 | Guest VM, serial decoding, chain discovery and layout, output extents, size parsing, image inputs, output files, `main` and the CLI enum |
| Test modules | 8,500 | Twenty-three modules, each naming the code it tests |

The per-subcommand code divides as follows:

| Subcommand | Lines | Subcommand | Lines | Subcommand | Lines |
|------------|-------|------------|-------|------------|-------|
| create | 2,200 | check | 1,200 | bitmap | 850 |
| info | 1,800 | resize | 1,000 | amend | 700 |
| snapshot | 1,300 | rebase | 1,000 | copy | 500 |
| bench | 1,250 | commit | 950 | convert | 450 |
| measure | 1,250 | compare | 900 | dd | 250 |
| | | map | 900 | config | 50 |

`convert` looks small only because `execute_convert`, 1,400 lines on
its own, is shared with `dd`.

So the four seams the issue proposed are nearly right. Argument parsing
is not one of them: only `Cli`, `Commands` and the size parsers are
shared, and each `*Args` struct is used by its own subcommand. The
backing-chain code is one the issue did not name.

### What makes this more than moving text

1. **Three checks go quiet when code leaves the file.**
   `check-vcpu-cpuid.py` and `check-run-guest.py` read one file. With
   `run_rebase_guest` removed from a copy of `main.rs`, both still
   exit 0 and merely report 16 where they had reported 17. Given only
   the two helper functions, `check-vcpu-cpuid.py` passes with
   "all 0 vCPU(s)". Every subcommand that moved out would lose the
   guard without a failure. The third is a unit test,
   `every_path_shaped_key_is_classified` in `fetch/scope.rs`, which
   scans `main.rs` for `-o` keys that name a path.
2. **58 mutation cases name the file.** `tools/mutate-differencing.sh`,
   `tools/mutate/output-integrity.sh` and `tools/mutate/image-lock.sh`
   pin literals in it. This half fails loudly: `--check-patterns` runs
   as a pre-commit hook and in CI. The two under `tools/mutate/` also
   list the files they back up and restore, and a repointed case whose
   file is missing from that list would leave a mutant in the tree.
3. **`bench` and `dd` are also crates the VMM depends on.** A
   `mod bench;` at the crate root makes `use bench::...` ambiguous.
   A `commands/` directory keeps those names out of the root.
4. **`ACTIVE_MMIO_BASE` is a `static mut`** read directly by `run_info`
   and `setup_page_tables` as well as by its accessor.
5. **Sibling modules already import from the crate root**, among them
   `vmdk_create`, `vmdk_convert`, `fetch`, `backing`, `output_finish`
   and `created_files`.
6. **The ratchets are per file.** A new file over 1,500 lines needs an
   entry in `tools/source-size-baseline`, and `main.rs`'s entry in
   `tools/comment-block-baseline` (626 lines of oversize blocks, the
   longest 81) has to be divided by hand among the files that receive
   those blocks.

Two things that might have been obstacles are not. `REVIEWS.md` holds
no review of `main.rs`, so nothing is discarded. And
`check-image-lock-sites.py` already reads the whole crate.

## Mission and problem statement

Split `src/vmm/src/main.rs` along the seams above, so that each part
can be named in a sentence, read in a sitting and changed without
touching the rest. Nothing a user can observe changes.

The target layout, all under `src/vmm/src/`:

| Module | Holds |
|--------|-------|
| `main.rs` | Module declarations, `main` and `run` |
| `cli.rs` | `Cli` and `Commands` |
| `size.rs` | qemu-style size parsing and human-readable size formatting |
| `guest_vm.rs` | Guest addresses, GDT, page tables, registers, CPUID, binary loading, the MMIO base, `DeviceSet`, `run_guest` |
| `serial.rs` | The serial ports, `SerialDecoder`, `SerialTransmitter`, `DebugBuffer`, `format_message` |
| `serial/failure.rs` | Why a guest failed, in words: exceptions, refused images and I/O failures |
| `image_format.rs` | The `IMAGE_FORMAT_*` codes and `image_format_name` |
| `runtime_files.rs` | Where the guest binaries and `instar-fetch` are found |
| `info_probe.rs` | The `info` guest run that discovery and other operations use to learn what an image is |
| `chain_discovery.rs` | `discover_backing_chain` and parent resolution |
| `chain_print.rs` | Printing a discovered chain, and the sizes it prints |
| `chain_devices.rs` | Descriptor extent layout, chain device opening, chain config writing |
| `output_extents.rs` | The output extent table and output config writing |
| `output_file.rs` | Empty-output cleanup, preallocation, zero filling |
| `vhdx_output.rs` | The VHDX size limit, and opening a fixed VHDX output |
| `image_input.rs` | `ImageInput`, `StandaloneImage` and how they are opened and attached |
| `commands/<name>.rs` | One subcommand: its `*Args`, config, launch, result decoding, rendering and tests |

`commands/<name>/` replaces the single file where one would pass 1,500
lines. That is certain for `create` and `info`, and likely for `map`
and `bench`, whose tests are about as long as their code.

### Rules for every move

- **Move, do not improve.** An item's text changes only in visibility,
  in paths and imports, and in what `rustfmt` then does to it. A defect
  or a duplicate found on the way is filed, not fixed, because a fix
  inside a 2,000-line move cannot be reviewed.
- **A comment moves with its code.** None is shortened to satisfy a
  ratchet.
- **Tests move with what they test**, keeping their function names,
  because the mutation harnesses select tests by name.
- **Visibility is the narrowest that compiles.** `main.rs` re-exports
  nothing: callers import from the module that owns the item, or the
  split exists only on disk.
- **Dependencies point one way.** `commands/` may use the shared
  modules; they may not use `commands/`. Known exceptions today are
  `fetch::scope`, which reads the CLI types and `parse_dd_operands`,
  and `vmdk_create`, which calls into the create path. Each is settled in
  the phase that meets it, and one left in place is recorded with a
  reason.

## Open questions

1. **Does this belong in 0.4.0?** Decided 2026-12-28: yes. The
   operator brought it into the release's scope, as an exception to the
   freeze on new plans, because the human review the release requires
   is much harder while this code is one file.
2. **How should `dd` and `convert` share `execute_convert`?**
   Recommendation: it lives in `commands/convert/` and `dd` imports it,
   since `dd` rides the convert guest binary already.
3. **Where does `execute_info_operation_on` go?** Eight subcommands
   reach it, through chain discovery and input probing. Settled in phase
   4: a shared `info_probe.rs`. The `info` subcommand keeps its arguments,
   its rendering and a guest launch of its own in `commands/info/`, since
   `run_info` uses the probe only for `--chain`.

## Execution

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Guards and move checker | [PLAN-vmm-main-split-phase-01-guards.md](/components/instar/plans/PLAN-vmm-main-split-phase-01-guards/) | Complete | `1b1e8353` (#1227) |
| 2. Guest VM and serial | [PLAN-vmm-main-split-phase-02-guest-vm.md](/components/instar/plans/PLAN-vmm-main-split-phase-02-guest-vm/) | Complete | `4e8dfe28` (#1233) |
| 3. Sizes and outputs | [PLAN-vmm-main-split-phase-03-outputs.md](/components/instar/plans/PLAN-vmm-main-split-phase-03-outputs/) | Complete | `be3486d2` (#1237) |
| 4. Chain, info probe and inputs | [PLAN-vmm-main-split-phase-04-chain.md](/components/instar/plans/PLAN-vmm-main-split-phase-04-chain/) | In progress | |
| 5. CLI and in-place subcommands | PLAN-vmm-main-split-phase-05-in-place.md | Not started | |
| 6. Reading subcommands | PLAN-vmm-main-split-phase-06-reading.md | Not started | |
| 7. Writing subcommands | PLAN-vmm-main-split-phase-07-writing.md | Not started | |
| 8. Documentation | PLAN-vmm-main-split-phase-08-docs.md | Not started | |
| 9. Push audit | PLAN-vmm-main-split-phase-09-push-audit.md | Not started | |

Phase files are written when each phase is planned. Each phase is one
pull request with one commit per module moved. Shared code goes first,
so that no subcommand module has to import from `main.rs` and be edited
again later.

### Phase 1: Guards and move checker

Plan at high effort. No Rust moves in this phase, though one test
changes.

- Make both guards read every `.rs` file under `src/vmm/src/`. The
  helper must be defined exactly once in the crate, call sites are
  checked in every file, and complaints name the file. Finding no vCPU
  at all becomes a failure in both.
- Make `every_path_shaped_key_is_classified` scan the whole crate,
  except the file that defines it.
- Extend the guards' mutation tests, which share
  `tools/ci/vmm_source_guard.py`, with the case that motivates this: an
  unguarded vCPU in a second file is reported.
- Write `tools/ci/check-moved-items.py`, which compares the crate at
  two revisions and fails unless the top-level items, with their
  attributes and comments, are the same collection. It ignores only
  what the rules above allow to change, and lists every item it had to
  normalise. Its own tests must show it catching a changed literal, a
  dropped comment, a dropped attribute and a missing item. It is run
  by hand on each move, and phase 9 deletes it.

### Phase 2: Guest VM and serial

Plan at high effort. `guest_vm.rs`, `serial.rs` and
`serial/failure.rs`, with the guest exception and debug buffer tests.
`ACTIVE_MMIO_BASE` becomes private to `guest_vm.rs`, read only through
`device_mmio_base`; the direct reads change to calls, which is the one
deliberate code edit here and has its own commit. Five mutation cases sit
in `SerialDecoder`, three in one new file and two in the other.

### Phase 3: Sizes and outputs

Plan at medium effort. `size.rs`, `image_format.rs`, `output_extents.rs`,
`output_file.rs` and `vhdx_output.rs`. The last was added when the phase
was planned, for code several subcommands share that the layout had not
placed. `CreatedOutputCleanup` goes to the existing `created_files.rs`,
because in `output_file.rs` the two modules would import each other.
Updates the imports in `vmdk_create`, `vmdk_convert`, `backing`,
`created_files`, `output_finish`, `fetch` and `serial/failure.rs`.

### Phase 4: Chain, info probe and inputs

Plan at high effort. `info_probe.rs`, `chain_discovery.rs`,
`chain_print.rs`, `chain_devices.rs` and `image_input.rs`. This is the
security-sensitive phase: the code decides which host paths an image
may cause to be opened. `PathOrigin` arguments must arrive unchanged,
and twenty mutation cases follow the code, thirteen of them in
`layout_descriptor_extents`. A separate read-only review of the branch
is its last step.

It also places what phase 2 left behind. `reclaim_probed_input` goes to
`info_probe.rs`, and `MAX_SECTOR_SIZE`, which most subcommands check
against, to `guest_vm.rs`. The other three would make modules import each
other in the obvious places. `fetch` uses `get_binary_path` and
`input_byte_length`, so they go to a new leaf, `runtime_files.rs`, and to
`backing.rs`. `DifferencingComposition` is used by `serial/failure.rs`,
which discovery reaches through the info probe, so it goes to `chain.rs`.
`resolve_output_profile`, which three subcommands share, goes to
`version.rs`.

### Phase 5: CLI and in-place subcommands

Plan at medium effort. `cli.rs` and the `commands/` directory, then
`config`, `resize`, `rebase`, `commit`, `amend`, `bitmap` and
`snapshot`. `config` goes first as the smallest proof of the pattern.
`parse_resize_size` and `ParsedResizeSize` go with `resize`, and
`image_format_from_u32` with `commit`. `action_str`, which `resize` and
`amend` share, needs a home outside `commands/`.

### Phase 6: Reading subcommands

Plan at medium effort. `info`, `check`, `compare`, `map`, `measure`
and `bench`. `format_disk_size` goes with `info`, and so do the size
helpers only it uses. `ExitCodeError`, which `check` and `compare` return
and `main` reads, leaves `main.rs` so that neither has to import it from
the crate root; `error.rs` is the likely place.

### Phase 7: Writing subcommands

Plan at high effort. `copy`, `create`, `convert` and `dd`, with open
question 2. `run_convert` and `execute_convert` carry at least ten
mutation cases between them. The file holding `execute_convert` is likely to
exceed 1,500 lines because of that one function; if it does, its
baseline entry says so. `create_recorded_size` goes with `create` and
`MAX_CLUSTER_SIZE` with `convert`. At the end `main.rs` has no entry in
`tools/source-size-baseline`.

### Phase 8: Documentation

Plan at medium effort.

- `docs/reading-guide.md`: "What this guide cannot explain" and the
  step 1 file list, which is the acceptance criterion recorded on
  #1216. The page arrives with #1218.
- `ARCHITECTURE.md`, `docs/guest-architecture.md` and
  `docs/commentary/`, for the VMM's component inventory.
- Every remaining reference to `src/vmm/src/main.rs` in `docs/`,
  `tests/`, `src/` and `tools/` that names something which moved.
  `docs/plans/` is history and is left alone.
- The "Left for phase 8" list at the end of each earlier phase's plan.

A reference that a phase makes wrong is corrected in that phase when a
check fails on it; this phase takes the rest.

### Phase 9: Push audit

Runs `PUSH-AUDIT.md` over the union of the recorded ranges. The
questions specific to this plan are whether any item's behaviour
changed, whether visibility is wider than its callers need, and whether
any tool still reads `main.rs` for something that has left it. The
pull request that closes the plan deletes `check-moved-items.py`,
`moved_items_rust.py` and `test_check_moved_items.py`.

### How a phase is verified

| Check | What it shows |
|-------|---------------|
| `tools/ci/check-moved-items.py` | Every item arrived, unaltered. Where each went, what became more visible and new module docs are printed for the reviewer to judge |
| `make instar`, `make lint`, `make test-rust` | It compiles and the unit tests pass, with the same set of test names as before |
| `instar --help` and each subcommand's `--help` | Byte-identical before and after |
| `--check-patterns` on the mutation harnesses | Every case still lands |
| Both vCPU guards | The vCPU and run-loop counts are the same before and after |
| The pull request's integration jobs | Guests still start and the qemu-img comparisons still hold |

<!-- shared-block: plan-push-audit-phase v6 -->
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
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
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

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

!!! note "In this project"

    instar does track whole-file review, so all three rules apply.
    Moving code adds in-scope files and stales the marks of the ones
    it edits; the `prune-reviews` workflow heals both on `develop`,
    so no phase runs `prune` or commits `REVIEWS.md`.

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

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

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

!!! note "In this project"

    Phases involving deep protocol research, format-spec
    interpretation, or architectural decisions (call-table
    changes, new operations, new shared crates, security
    boundary changes) should be planned at high effort. Phases
    that are mechanical or follow well-established patterns can
    be planned at medium effort.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

!!! note "In this project"

    The external references that push a step to high effort are
    format specs, the qemu-img source, and the KVM/virtio docs.
    The non-obvious constraints a brief should always state are
    memory layout, the 768KB guest binary cap, the `no_std`
    requirement of the format crates, and the call table
    boundary.

    Format-conversion work is the usual reason to need a
    large-context model: it tends to span the source format
    parser, the destination format writer, the call table, and
    the host-side glue at the same time.

    A worked brief for this codebase: instead of "add tests for
    the QCOW2 L2 parser", write "add tests for
    `parse_l2_entry()` in `src/crates/qcow2/src/lib.rs`. Use the
    adversarial fixtures in
    `instar-testdata/adversarial/qcow2/` (cluster boundary
    edges, OFLAG_COMPRESSED set with extended L2 cluster,
    refcount underflow). The function takes `(entry: u64,
    cluster_bits: u32)` and returns `Option<L2Entry>`."

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

!!! note "In this project"

    The project-specific checks referred to above are:

    - [ ] `make instar` builds and `make lint` is clean.
    - [ ] Guest binaries pass `make check-binary-sizes` (768KB
          limit per operation).
    - [ ] `make test-rust` and the relevant
          `make test-integration` targets pass.
    - [ ] `pre-commit run --all-files` passes.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* `main.rs` holds only module declarations, `main`, `run` and the
  exit-code error, and has no entry in `tools/source-size-baseline`.
* Each module's purpose can be stated in one sentence, and
  `docs/reading-guide.md` gives an order to read them in.
* Both vCPU guards read the whole crate and report as many vCPUs and
  run loops as they did before the split.
* The items in the crate are those that were there before it, apart
  from the edits this plan names.
* All mutation cases still land, and none was dropped to achieve that.
* No comment was removed or shortened to satisfy a ratchet.
* `make instar` builds, `make lint` is clean, and guest binaries pass
  `make check-binary-sizes`.
* `make test-rust`, `make test-integration` and
  `pre-commit run --all-files` pass.

### Documentation index maintenance

This plan has a row in `docs/plans/index.md` and an entry in
`docs/plans/order.yml`. Phase files are linked from the index row as
they are written and are not added to `order.yml`.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

...

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

...

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->

!!! note "For this plan"

    Future work:

    * The seventeen guest launch sequences look alike, and a shared
      launcher might remove much of `commands/`. It changes
      behaviour-bearing code, so it follows the split. The vCPU guards
      check each function on its own, so a launcher that creates the
      vCPU in one function and runs it in another must change them.
    * `execute_convert` is 1,400 lines in one function. Moving it does
      not make it readable.
    * `src/vmm/src/chain.rs` (4,064 lines) and `backing.rs` (3,314) are
      the next largest files in the crate.
    * `create_single_image_chain` is marked `#[allow(dead_code)]` as
      not currently called. Decide whether to delete it.
    * `DeviceSet`'s `len`, `is_empty` and `get`, and `DMA_POOL_BASE`, are
      marked the same way in `guest_vm.rs`. Decide whether to delete them.
    * Fields of `SerialDecoder` and `SerialTransmitter` are `pub(crate)`
      because run loops read them. Accessors would be narrower, and are
      easier to choose once every run loop is in its final file.

    Bugs fixed: none yet.
