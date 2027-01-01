# Splitting the VMM's main.rs phase 4: chain, info probe and inputs

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (VMM structure, guest operation layout,
shared crate conventions, test infrastructure), and ground your answers
in what the code actually does today. Do not speculate about the
codebase when you could read it instead. Flag any uncertainty explicitly
rather than guessing.

This is phase 4 of [PLAN-vmm-main-split.md](/components/instar/plans/PLAN-vmm-main-split/),
which holds the target layout and the rules every move follows.
[Phase 3](/components/instar/plans/PLAN-vmm-main-split-phase-03-outputs/) is the pattern.

## Planning effort

High, as the master plan asks. This code decides which host files an
image can cause to be opened. Review effort is high too: step 4g is a
separate security read of the whole branch.

## Scope

In, about 4,900 lines out of `main.rs`:

| Module | About | Holds |
|--------|-------|-------|
| `runtime_files.rs` | 50 | Where the guest binaries and `instar-fetch` are found |
| `info_probe.rs` | 560 | The `info` guest run other operations use to learn what an image is |
| `chain_discovery.rs` | 1,120 | The walk from an image to its backing files, and what it refuses |
| `chain_print.rs` | 460 | Printing a discovered chain, and the sizes it prints |
| `chain_devices.rs` | 1,060 | Descriptor extent layout, opening a chain's files, the chain config |
| `chain_devices/chain_config_writer_tests.rs` | 870 | Its tests |
| `image_input.rs` | 860 | `ImageInput`, `StandaloneImage`, and how they are opened and attached |
| `backing.rs` | +65 | Gains `input_byte_length` and its tests |
| `chain.rs` | +20 | Gains `DifferencingComposition` |
| `guest_vm.rs` | +3 | Gains `MAX_SECTOR_SIZE` |
| `version.rs` | +35 | Gains `resolve_output_profile` |

Out:

- anything one subcommand uses alone (decision 1 of phase 3), including
  the `info`-only code that sits among these items: `InfoDiskSizes`,
  `info_cluster_size`, `measure_extent_lengths`,
  `resolved_backing_filename` and `backing_reference_is_absolute`;
- `confirm_backing_opens` and `classify_probe_failure`, which are
  `check`'s, `probe_commit_target`, which is `commit`'s, and
  `attach_bench_input`, which is `bench`'s;
- `action_str` and `ExitCodeError`, which are shared but are not about
  chains or inputs. Phases 5 and 6 place them;
- prose elsewhere that names `main.rs` for these items, which is phase
  8's. The list is under "Left for phase 8".

## What the survey found

Line numbers are for `src/vmm/src/main.rs` at `7eaedc01`.

**The layout did not fit as written.** The master plan is corrected with
this one:

| Claim or gap | What is true |
|--------------|--------------|
| An info probe module leaves only arguments and rendering in `commands/info/` | `run_info` (14290) starts a guest of its own, and uses the probe only for `--chain` |
| Discovery calls `execute_info_operation_on` | It calls `execute_info_operation_measured` (2223), which does. With the probe in a shared module this is no exception to the dependency rule |
| Phase 3 said the input code checks `MAX_SECTOR_SIZE` | No moving code does, apart from one test. Ten subcommands do |
| `chain_discovery.rs` holds chain printing | About 1,575 lines together |
| `chain_devices.rs` holds its tests | About 2,010 lines together |
| `DifferencingComposition` cannot live in `chain_discovery.rs` | Confirmed: discovery, the probe and `serial/failure.rs` would import each other |
| Shared items the plan does not name | `refuse_windows_backing_argument`, `resolve_output_profile`, `action_str`, `ExitCodeError` and `create_single_image_chain` |

The open question's count is right. Eight subcommands reach the probe:
`bench`, `check`, `commit`, `compare`, `convert`, `dd`, `info` and
`rebase`.

**Two more placements would have made a cycle.** `fetch` calls both
`get_binary_path` and `input_byte_length`. The first cannot go in
`guest_vm.rs`, which reaches `fetch` through `virtio` and `backing`, and
the second cannot go in any of the new modules, all of which use
`backing`.

**Twenty mutation cases follow the code**, all in
`tools/mutate-differencing.sh`: 13 in `layout_descriptor_extents`, two in
`write_chain_device_entries`, one in `open_chain_devices_rw`, three in
`discover_backing_chain` and one in `resolve_image_input`. No
replacement uses a name its new file will lack.

**The layout was tried on a scratch copy** that was not compiled. The
checker reported 147 items moved and refused two, which decisions 5 and 7
deal with. Both vCPU guards stayed at 17, no new module imports an item
from the crate root, and the only cycles were the two that exist today:
`backing`, `chain` and `fetch`, and `serial` with `serial/failure`.

**`device_field!` is the first macro to move.** Its place in the file
matters: it has to be defined above its uses. `create_single_image_chain`
has no caller.

**#1239 edits `tools/mutate-differencing.sh` and the size baseline**, in
other places. Expect a rebase and nothing more.

## Decisions

1. **The probe is a shared module, `info_probe.rs`.** This settles open
   question 3 as recommended, though not for the reason given. It holds
   the three `execute_info_operation*` functions, `DescribedInput`,
   `reclaim_probed_input` and the four `INFO_CONFIG_*` constants it
   writes. `run_info` will import those constants. The two flags only
   `run_info` sets stay with it.
2. **`chain_print.rs` is a module the master plan did not have.** It
   keeps discovery under 1,500 lines, and it leaves the file that
   decides what may be opened with nothing about display in it.
   `print_backing_chain_json` goes there beside its twin although only
   `info` calls it, because the two must agree.
3. **The chain config tests get a file of their own**,
   `chain_devices/chain_config_writer_tests.rs`. The alternative was to
   split the writers from the layout, but the tests cover both together
   and would have to be divided. No production code is separated from
   what it calls.
4. **`runtime_files.rs` is a leaf with two functions.** Nothing else can
   hold them without the cycle above. `guest_vm.rs` already says finding
   the binaries is its caller's job.
5. **`input_byte_length` goes to `backing.rs`**, beside the two functions
   it wraps. Its `backing::` prefixes have to go, which is the only
   change to code in this phase. It is declared to the checker, which
   cannot follow the shorter name because a test elsewhere also defines
   `open_input`. The reviewer confirms by eye that it is `backing.rs`'s
   own.
6. **`DifferencingComposition` goes to `chain.rs`**, not to
   `serial/failure.rs`, which only words an error about it. `ChainUse`
   stays with discovery, its only reader. `chain.rs` is then 44 lines
   short of the most its size baseline allows, so nothing else moves
   there: `refuse_windows_backing_argument` goes to
   `chain_discovery.rs`, whose refusal it anticipates.
7. **Test helpers are shared, not copied.** `sparse_extent` and four
   helpers of `chain_config_writer_tests` are needed by tests in two
   files. They become `pub(crate)` in a `pub(crate)` test module. A copy
   would be a second definition for the checker to refuse and a reader
   to compare.
8. **`create_single_image_chain` moves although nothing calls it.**
   Deleting it is a separate change. It is on the list below.

The decision most open to argument is 2 together with 4: three files the
agreed layout did not have. Decision 4 is forced. Decision 2 could
instead give `chain_discovery.rs` an entry in
`tools/source-size-baseline`, but starting a new file over the limit is
what this split is meant to end.

## Steps

Sequential, in this phase's one worktree. Each step but the last is one
commit. No step may use `cargo`, `rustc` or `docker` directly; use the
Makefile.

These apply to every step that moves code:

- Follow the master plan's "Rules for every move". Give an item
  `pub(crate)` only if something outside its file uses it. The scratch
  trial made everything it moved `pub(crate)`, so do not copy its list.
- Import by name, never with a glob outside tests, and re-export
  nothing from `main.rs`. A new module imports no item from the crate
  root. If one seems necessary, stop and report it.
- Write a short, true `//!` comment that says what the module holds and
  what does not belong in it.
- Leave every other comment as it is. Report any that now names
  something in another file.
- Run `./scripts/check-rust.sh fix`, then `check`, since `fix` exits 0
  with warnings outstanding. Then `make instar`, `make test-rust` and
  `pre-commit run --all-files`.
- Run `python3 -I tools/ci/check-moved-items.py --base HEAD`, which must
  exit 0 with only the declared names below, and both vCPU guards, which
  must say 17. If the checker lists a name under "Paths that changed",
  confirm that it still reaches the same item.
- Move the lines of each file's oversize comment blocks in
  `tools/comment-block-baseline`, and lower `main.rs`'s entries in both
  baselines by hand.
- Repoint the named mutation cases, and run each for real, one after
  another. From the logs, confirm that each mutant compiled and that its
  named test ran and failed.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | opus | none | Move the shared leaves. Create `src/vmm/src/runtime_files.rs` from `get_binary_dir` and `get_binary_path`, and update `fetch/spawn.rs` and `fetch/connect.rs`. Move `input_byte_length` and `input_length_tests` to `backing.rs`, dropping its two `backing::` prefixes, and update `fetch/input.rs`; `DifferencingComposition` to `chain.rs`, and update `serial/failure.rs`; `MAX_SECTOR_SIZE` with its comment to `guest_vm.rs`; `resolve_output_profile` to `version.rs`. Neither `backing.rs` nor `chain.rs` may need a higher entry in `tools/source-size-baseline`. Declare `--expect-changed input_byte_length` and nothing else. Subject: `Move shared leaf code out of main.rs.` |
| 4b | medium | opus | none | Create `src/vmm/src/info_probe.rs` from `execute_info_operation`, `execute_info_operation_measured`, `execute_info_operation_on`, `DescribedInput`, `reclaim_probed_input` with `probe_reclaim_tests`, and the constants `INFO_CONFIG_MAGIC`, `INFO_CONFIG_FLAG_DETAILED`, `INFO_CONFIG_FLAG_SECURITY_CHECK` and `INFO_CONFIG_FLAG_UNSAFE_QUIRKS`. `INFO_CONFIG_FLAG_EXTRA_DETAIL` and `INFO_CONFIG_FLAG_VERBOSE` stay under their heading comment. Update `output_finish.rs`, which also names `crate::PathOrigin`. Declare nothing. Subject: `Move the info probe out of main.rs.` |
| 4c | high | opus | none | Create `src/vmm/src/chain_discovery.rs` from `ChainUse`, `ParentWalk`, `UnresolvedParent` with its `impl`, `differencing_listing_stops`, `resolve_reported_parent`, `classify_parent_walk`, `discover_backing_chain` and `refuse_windows_backing_argument`. Leave `resolved_backing_filename` and `backing_reference_is_absolute`, which sit among them. Move `differencing_parent_classification_tests`, except `backing_reference_is_absolute_in_either_convention` and `a_remote_input_resolves_no_backing_filename`, which go into a new test module in `main.rs`; and `a_walked_top_is_not_resolved_again_by_chain_discovery` from `chain_config_writer_tests`. Add `102 81 src/vmm/src/chain_discovery.rs` to the comment baseline. Repoint `vmm-chain-hop-origin-not-carried`, `vmm-walked-top-canonicalised-again` and `vmm-walked-peek-failure-flattened`. Declare nothing. Subject: `Move chain discovery out of main.rs.` |
| 4d | medium | sonnet | none | Create `src/vmm/src/chain_print.rs` from `print_backing_chain`, `print_backing_chain_json`, `file_disk_size`, `measure_extent_files`, `sum_with_descriptor`, `chain_member_disk_size`, `chain_member_cluster_size` and all of `chain_member_disk_size_tests`. From `info_extent_figures_tests` take the three tests that call `chain_member_cluster_size`, with the helper `descriptor_member`, into a new `pub(crate)` module `chain_member_cluster_size_tests`. `sparse_extent` goes with them as `pub(crate)`, and the two tests that stay import it. The `//!` of `info_extent_figures_tests` stays true of what is left. Declare nothing. Subject: `Move chain printing out of main.rs.` |
| 4e | high | opus | none | Create `src/vmm/src/chain_devices.rs` from `MAX_CHAIN_DEVICES` with its comment, `chain_devices_base`, `chain_segments_base`, `chain_extent_count_addr`, `chain_extents_base`, `DescriptorExtent`, `layout_descriptor_extents`, `descriptor_device_capacity`, `open_chain_image_backing`, `device_field!`, `write_chain_device_entries`, `open_chain_devices`, `open_chain_devices_rw`, `write_chain_config_header`, `write_chain_config`, `write_standalone_device_entry`, `write_single_image_chain_config` and `create_single_image_chain`. Keep them in this order, so that the macro is defined above its uses. `chain_config_writer_tests` becomes `chain_devices/chain_config_writer_tests.rs`, declared `pub(crate)` under `cfg(test)`, with `config_memory`, `chain`, `image` and `read_back` made `pub(crate)`. Its three tests of inputs with no path, and their helper `standalone`, stay in `main.rs` in a new module `image_input_config_tests` until 4f. Add `75 32 src/vmm/src/chain_devices.rs` to the comment baseline, leaving `407 46` for `main.rs`. Repoint the 13 `layout_descriptor_extents` cases (three `vmm-descriptor-layout-*` or `vmm-descriptor-extent-*`, ten `check-split-*`), `vmm-data-device-written-unmarked`, `vmm-image-flags-keep-the-data-device-mark` and `vmm-descriptor-attached-for-writing`, and also run `vmm-chain-top-origin-derived-from-position`, whose test moves. Declare nothing. Subject: `Move chain devices out of main.rs.` |
| 4f | medium | opus | none | Create `src/vmm/src/image_input.rs` from `StandaloneImage`, `describe_standalone_image`, `ImageInput` with its `impl`, `resolve_image_input`, `attach_image_input_read_only`, `open_standalone_device`, `open_image_input_devices`, `write_image_input_device_entries`, `image_input_tests` and `image_input_config_tests`. The two test modules each have a `standalone` helper with a different signature, so keep them apart. Repoint `bench-host-capability-reverted-to-unsupported`. Declare nothing. Subject: `Move image inputs out of main.rs.` |
| 4g | high | opus | none | Read-only security review of the branch, by an agent that did none of the moves. Read `AGENTS.md`'s two rules for opening an image path and "What a path may name" in `docs/security.md`. Then, for each function in "What the security review checks", compare the merge base with the branch and say whether every open, allowlist walk, refusal and `PathOrigin` is the same and in the same order, whether each name still resolves to the same item, and whether the item can now be called from somewhere it could not before that matters. Edit nothing. Report a verdict per function with `file:line` on both sides. |

The management session reviews each step by the checker's report: that
each item is in the right file, that each `pub(crate)` has a user outside
it, and that the module comment is true. It reads each declared change
itself.

### What the security review checks

| Function | What has to survive |
|----------|---------------------|
| `execute_info_operation_measured` | A walked path is opened with `open_proved`, and only a typed one by name |
| `discover_backing_chain` | A walked top is not canonicalised; every hop, extent and data file passes the allowlist walk before it is opened or sized; each hop is then marked walked |
| `resolve_reported_parent` | Windows reference, depth, allowlist and circular checks, in that order |
| `layout_descriptor_extents` | The extent bound, the checked offsets and the refusal of a truncated extent |
| `open_chain_image_backing`, `open_chain_devices` | The origin comes from the chain, and data files are always opened as walked |
| `open_chain_devices_rw` | A descriptor and a walked path are both refused before the open that takes the lock |
| `write_chain_device_entries`, `write_image_input_device_entries` | The device and extent bounds |
| `describe_standalone_image` | Its refusal of descriptors, backing references and data files |
| `input_byte_length` | It calls `backing.rs`'s own `open_input`, with a typed origin |

## Risks and mitigations

- **A path is opened on weaker terms than before.** The checker proves
  the text of each function is the same, and lists every name that now
  resolves by a different path. The mutation cases prove the tests still
  notice the refusals. Step 4g reads the rest.
- **A security-relevant helper becomes callable from anywhere.** That is
  what `pub(crate)` does, and the crate is one binary, so the exposure is
  to future edits rather than to an attacker. Visibility stays the
  narrowest that compiles, and 4g judges each one listed.
- **A mutant that does not compile counts as killed.** Every repointed
  case is run for real and its build log read.
- **A module needs something that has not moved yet.** The order is
  leaves, probe, discovery, printing, devices, inputs, and each uses only
  what came before it. The one exception is the three tests held back in
  4e.
- **`main.rs` or the harness changes under the branch.** The checker is
  run again on the final head, commit by commit, after any rebase.
- **A cycle appears between two modules.** The compiler allows it and the
  checker does not report it, so the definition of done looks for it.

## Definition of done

- [x] The six new modules and the test file exist, each under 1,500 lines
      with no entry in `tools/source-size-baseline`. `main.rs` is under
      23,400 lines and its entry is lowered to match. The entries for
      `backing.rs` and `chain.rs` are unchanged.
- [x] `tools/comment-block-baseline` gains `102 81` for
      `chain_discovery.rs` and `75 32` for `chain_devices.rs`, and
      `main.rs` falls from `584 81` to `407 46`.
- [x] `check-moved-items.py --base <parent> --head <commit>` exits 0 for
      each step, with `--expect-changed input_byte_length` on 4a and
      nothing on the others.
- [x] None of the six new modules imports an item, as opposed to a
      module, from the crate root. `main.rs` has no `pub use`, and no
      other file reaches a moved item as `crate::<item>`.
- [x] `runtime_files.rs` has no `use crate::` line. `chain_discovery.rs`
      is not imported by `info_probe.rs`, `serial/failure.rs` or
      `chain.rs`. No file in `fetch/`, and neither `backing.rs` nor
      `guest_vm.rs`, imports one of the other five.
- [x] Each moved item that is `pub(crate)` is used outside its file, or
      is what a variant of one that is used outside carries.
- [x] Both vCPU guards report 17, and `check-image-lock-sites.py` passes.
- [x] The set of test function names equals the merge base's.
- [x] The 20 repointed mutation cases and
      `vmm-chain-top-origin-derived-from-position` each build and are
      killed by their named test, except `vmm-chain-hop-origin-not-carried`,
      which already survived at the merge base (#1240). `--check-patterns`
      passes for all five harnesses.
- [x] Step 4g reports no difference in any function it checks, or each
      one it reports is explained in the execution notes.
- [x] `instar --help` and each subcommand's `--help` are byte-identical
      to the merge base's.
- [x] `make instar`, `make test-rust`, `make lint` and
      `pre-commit run --all-files` pass.
- [x] The whole integration suite passes locally, except
      `test_info_malicious`, whose fixtures are left to CI. Eight
      subcommands go through this code, so a subset is not enough.

## Back brief

Before executing any step, back brief the operator on your understanding
of this plan and how the work aligns with it. The operator approved
decision 2 on 2027-01-01, when this was planned.

There is no gate between steps. If 4g reports a difference that the
declared changes do not explain, stop and ask before pushing.

## Execution notes

Run on 2027-01-01 (AEDT), in the order planned.

- The operator agreed to every step running without a pause, and to this
  session pushing and opening the pull request if the definition of done
  passed and 4g was clean.
- **A mutant survives, and did before the move.**
  `vmm-chain-hop-origin-not-carried` tags a backing hop as typed rather
  than walked. Its test uses a FIFO, and since `b3c993d9` a FIFO is
  refused under either tag. The same edit survives on the code as it was
  before 4c. The code still tags all three hops. The operator chose to
  file it as #1240 and carry on, so the definition of done names it as an
  exception.
- **The checker counts a heading as part of the item below it.** In 4b
  the heading above the `INFO_CONFIG_*` constants therefore moved with
  them, and the two flags left in `main.rs` have none until phase 6.
- 4d was allowed one declared change and did not need it. The module
  comment it was for is still true.
- This plan put `vmm-chain-top-origin-derived-from-position` in 4c. Its
  test moved in 4e, so it was run in both.
- `StandaloneImage` is `pub(crate)` with no user outside `image_input.rs`,
  because `ImageInput` carries it. The definition of done now allows that.
- **4g found no difference** in any function it checked, and nothing newly
  callable: a private item in the crate root was already visible to the
  whole crate. It noted that five functions rely on something their caller
  did first and do not all say so. They are listed below.

## Left for phase 8

These say something is in `main.rs` that this phase moves, or will be
wrong once it has moved. No check fails on them.

| Where | What |
|-------|------|
| `docs/chain-config.md`, near 243 and 269 | Places the chain config writer in `main.rs` |
| `tests/helpers/differencing.py`, near 239; `tests/test_differencing.py`, near 161 and 2637 | Name `main.rs` for discovery |
| `src/vmm/Cargo.toml`, near 49 | Places the lookup of the guest binaries in `main.rs` |
| `src/vmm/src/fetch/scope.rs`, near 168 and 474 | Speak of "the host-side probes in `main.rs`" |
| `print_backing_chain_json` | "keys built above" are not in its file |
| `open_chain_devices_rw` | "chain helpers elsewhere in this file" |
| `input_byte_length` | It says it measures a chain's data files, which `open_proved` does |
| `execute_info_operation`, `discover_backing_chain`, `open_chain_devices`, `write_standalone_device_entry`, `input_byte_length` | Each relies on its caller: a walked path already validated, an index in range, or a path that was typed. Say so where the doc comment does not |
| `tools/mutate-differencing.sh` | `VMM_MAIN_LIB` and `VMM_MAIN` name the same file |
| `create_single_image_chain` | Not prose: nothing calls it. Delete it in a commit of its own |
