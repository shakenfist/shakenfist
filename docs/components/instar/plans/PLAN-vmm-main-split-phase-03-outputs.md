# Splitting the VMM's main.rs phase 3: sizes and outputs

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (VMM structure, guest operation layout,
shared crate conventions, test infrastructure), and ground your answers
in what the code actually does today. Do not speculate about the
codebase when you could read it instead. Flag any uncertainty explicitly
rather than guessing.

This is phase 3 of [PLAN-vmm-main-split.md](/components/instar/plans/PLAN-vmm-main-split/),
which holds the target layout and the rules every move follows.
[Phase 2](/components/instar/plans/PLAN-vmm-main-split-phase-02-guest-vm/) is the pattern.

## Planning effort

Medium, as the master plan asks. The method is settled; what needed
deciding was where the shared code that the layout did not name goes.

## Scope

In, about 2,500 lines out of `main.rs`:

| Module | About | Holds |
|--------|-------|-------|
| `size.rs` | 640 | The size parsers and `format_size_human` |
| `image_format.rs` | 60 | The `IMAGE_FORMAT_*` codes and `image_format_name` |
| `output_extents.rs` | 1,160 | The output extent table and the output config writer |
| `output_file.rs` | 490 | Cleanup of a failed run's output, preallocation, zero filling |
| `vhdx_output.rs` | 200 | The VHDX size limit, and opening a fixed VHDX output |
| `created_files.rs` | +40 | Gains `CreatedOutputCleanup` |

Out:

- anything one subcommand uses alone (decision 1);
- the read side: `layout_descriptor_extents`,
  `write_standalone_device_entry` and `write_single_image_chain_config`,
  which are phase 4's;
- prose elsewhere that says these items are in `main.rs`, which is
  phase 8's. The list is under "Left for phase 8".

## What the survey found

Line numbers are for `src/vmm/src/main.rs` at `95a3e14a`.

**Nothing in the master plan's section was false.** Every file it lists
for an import change is real, and none is missing. It was silent on four
things, and is corrected with this plan:

| Gap | Detail |
|-----|--------|
| A cycle | `CreatedOutputCleanup` (19432) wraps `created_files::CreatedOutputFiles`, whose `remove_created` calls `remove_output_file`. Both in `output_file.rs` would make the two modules import each other |
| A shared constant | `VMDK_SECTOR_SIZE` (3851) is used by the extent table and by `layout_descriptor_extents` (3987), which stays until phase 4 |
| Shared items with no module | `check_vhdx_virtual_size` (18882), `open_fixed_vhdx_output` (25365), `fixed_vhdx_open_error` (25408), `preallocation_metadata_refusal` (21322), `preallocation_is_noop_format` (21331) and `MAX_SECTOR_SIZE` (431). Two or more subcommands use each |
| Items one subcommand uses | `parse_resize_size`, `create_recorded_size` and `format_disk_size` look like size code and serve `resize`, `create` and `info` alone |

**Eight mutation cases follow the code**, not five. The two
`*-host-vhdx-fixed-efbig-mapping-removed` cases and one in
`tools/mutate/output-integrity.sh` go with `open_fixed_vhdx_output`.

**The layout was tried before this was written**, on a scratch copy that
was not compiled. The checker reported 111 items moved, 47 made
`pub(crate)` and one refused, which decision 3 explains. Both vCPU guards
stayed at 17. No new file passes 1,500 lines, holds a function over 320,
or imports from the crate root anything that is not a module.

**No macro, `include!` or `cfg` outside tests moves.** No crate the VMM
depends on shares a name with a new module.

**One pull request is in the way.** #1235, the fix for #1230, edits a
line in every subcommand. It touches none of the items moved here, but
the first step waits for it.

## Decisions

1. **An item only one subcommand uses is not moved.** `parse_resize_size`
   and `ParsedResizeSize` go to `resize` in phase 5 with
   `image_format_from_u32` for `commit`; `format_disk_size` to `info` in
   phase 6; `create_recorded_size` to `create` and `MAX_CLUSTER_SIZE` to
   `convert` in phase 7. Phase 1's rehearsal put the size-shaped ones in
   `size.rs`. That spreads one subcommand's rules over two files, and
   the long comment on `create_recorded_size` is about `create`.
2. **`vhdx_output.rs` is a module the master plan did not have.** Four
   subcommands share the size limit, and `convert` and `create` share the
   opener. Left alone, a `commands/` module would have to import them
   from another, which the rules forbid. It sits beside `vmdk_create.rs`
   and `vmdk_convert.rs`, which are per-format host code already. Folding
   them into `output_file.rs` would put a format's limit in a file about
   any output.
3. **`CreatedOutputCleanup` goes to `created_files.rs`**, beside the type
   it wraps, so the dependency runs one way: `created_files` uses
   `output_file`. In that file the `created_files::` prefix has to go,
    from the struct and one doc link. This is the only moved text this
   phase changes.
4. **`VMDK_SECTOR_SIZE` moves with the extent table.** `main.rs` imports
   it, and phase 4's `chain_devices.rs` will. It aliases
   `shared::VMDK_SECTOR_SIZE`, so deleting it is tempting, but its
   comment says why the read and write sides must agree, and a move is
   not the place to lose that.
5. **The preallocation rules go to `output_file.rs`** beside
   `apply_preallocation`. `create` and `measure` both use them.
6. **`MAX_SECTOR_SIZE` is phase 4's**, added to its section. The input
   code there checks against it, and nothing moved here does.
7. **Mixed test modules are divided, and no test function is renamed.**
   `resize_size_parser_tests` gives eleven tests to `size.rs` and one to
   `image_format.rs`; its other eight stay under a `//!` line that
   describes what is left. The two size tests in `map_renderer_tests`
   follow the formatter. Three `fixed_vhdx_*` tests and
   `metadata_refusal_names_the_operation_and_format` leave
   `create_option_tests`. `the_ceiling_is_a_strict_greater_than` leaves
   `vhdx_virtual_size_limit_tests`, whose other two tests are about
   `measure`'s messages and stay.

The decision most open to argument is 2, because it adds a file of about
200 lines to a layout that was agreed. The alternative is to leave these
items in `main.rs` until phase 7. Phases 5 and 6 would then write
`use crate::check_vhdx_virtual_size` in `resize` and `measure`, and
phase 7 would edit those files again, which "shared code goes first"
exists to avoid.

## Steps

Sequential, in this phase's one worktree, after #1235 merges and this
branch is rebased on it. Each step is one commit. No step may use
`cargo`, `rustc` or `docker` directly; use the Makefile.

These apply to every step:

- Follow the master plan's "Rules for every move". Give an item
  `pub(crate)` only if something outside its file uses it. The scratch
  trial made everything it moved `pub(crate)`, so do not copy its list.
- Import by name, never with a glob outside tests, and re-export
  nothing from `main.rs`.
- Write a short, true `//!` comment that says what the module holds and
  what does not belong in it.
- Run `./scripts/check-rust.sh fix`, then `check`, since `fix` exits 0
  with warnings outstanding. Then `make instar`, `make test-rust` and
  `pre-commit run --all-files`.
- Run `python3 -I tools/ci/check-moved-items.py --base HEAD`, which must
  exit 0 with no `--expect-changed` except in 3a and 3d, and both vCPU
  guards, which must say 17.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | medium | opus | none | Create `src/vmm/src/size.rs` from `qemu_size_suffix_mul`, `parse_qemu_hex_size`, `parse_qemu_size_classified`, `parse_memory_size`, `QemuImgSizeError`, `parse_qemu_img_size`, `format_size_human`, `frexp_exponent`, `round_half_to_even` and `format_size_value`. Leave `create_recorded_size`, `parse_resize_size`, `ParsedResizeSize` and `format_disk_size`, which sit among them. Move the eleven tests of `resize_size_parser_tests` named `qemu_img_size_*` or `memory_size_*`, and `snapshot_human_vm_size_spot_checks` and `human_sizes_render_zero_with_its_unit` from `map_renderer_tests`. Update `vmdk_create.rs`, `fetch/progress.rs` and `fetch/spool.rs`. Add `17 17 src/vmm/src/size.rs` to `tools/comment-block-baseline`, in path order, and lower `main.rs`'s entry by what left it. Subject: `Move size parsing out of main.rs.` |
| 3b | medium | sonnet | none | Create `src/vmm/src/image_format.rs` from the twelve `IMAGE_FORMAT_*` constants with the two-line comment above them, and `image_format_name` with its test `image_format_names_match_qemu`. Keep each `#[allow(dead_code)]`. `image_format_from_u32` stays. Update `output_finish.rs`, `vmdk_create.rs` and `serial/failure.rs`, whose test module imports one too. Subject: `Move the image format codes out of main.rs.` |
| 3c | medium | opus | none | Create `src/vmm/src/output_extents.rs` from `VMDK_SECTOR_SIZE`, `OutputExtentRequest`, `OutputExtentTable` with its `impl`, `layout_output_extents`, `output_extents_base`, the `const _` assertion after it, `write_output_config` and all of `output_config_writer_tests`. Stop before `write_standalone_device_entry`. `from_parts` keeps its `cfg(test)`; `vmdk_create`'s tests call it. Update `vmdk_create.rs`, `vmdk_convert.rs` and the test in `backing.rs`. Add `25 25 src/vmm/src/output_extents.rs` to `tools/comment-block-baseline` and lower `main.rs`'s entry. In `tools/mutate-differencing.sh` add a variable beside `VMM_FAILURE_LIB` and repoint the four `output-write-*` cases and `output-table-members-count`. Run those five for real; the script's header says how. Subject: `Move the output extents out of main.rs.` |
| 3d | medium | opus | none | Create `src/vmm/src/output_file.rs` from `remove_empty_output`, `remove_output_file`, `EmptyOutputCleanup` with its impls, `output_cleanup_tests`, `fill_zeros`, `fill_zeros_inner`, `apply_preallocation`, `preallocation_tests`, `preallocation_metadata_refusal`, `preallocation_is_noop_format`, and the test `metadata_refusal_names_the_operation_and_format`. Move `CreatedOutputCleanup` with its impls into `created_files.rs`, before its test module, dropping the `created_files::` prefixes, and correct that file's `//!` comment if it is no longer true. Its doc comment says "`EmptyOutputCleanup` above"; leave that, and add it to this plan's phase 8 list. `output_file.rs` must not import `created_files`. Update `fetch/spool.rs`, `created_files.rs` and `vmdk_create.rs`. The checker needs `--expect-changed CreatedOutputCleanup` and nothing else. Run `create-nonraw-removes-any-regular-file` and `create-cleanup-never-fires` from `tools/mutate/output-integrity.sh` for real. Subject: `Move output file handling out of main.rs.` |
| 3e | medium | opus | none | Create `src/vmm/src/vhdx_output.rs` from `check_vhdx_virtual_size`, `open_fixed_vhdx_output`, `fixed_vhdx_open_error`, the three tests in `create_option_tests` whose names start `fixed_vhdx_output_is` or `fixed_vhdx_open_error`, and `the_ceiling_is_a_strict_greater_than`. `no_create_short_target_error` sits between two of them and stays. In `tools/mutate-differencing.sh` repoint `create-host-vhdx-fixed-efbig-mapping-removed` and `convert-host-vhdx-fixed-efbig-mapping-removed`. In `tools/mutate/output-integrity.sh` repoint `fixed-vhdx-efbig-removes-any-regular-file`, and add the new file to `FILES`, or an interrupted run leaves a mutant in the tree. That case's replacement calls `remove_output_file`, which the new file does not import: write it as `crate::output_file::remove_output_file(path)`, or the mutant fails to compile and proves nothing. Run all three for real and read the output to confirm each mutant built and its named test failed. Subject: `Move fixed VHDX output out of main.rs.` |

The management session reviews each step by the checker's report: that
each item is in the right file, that each `pub(crate)` has a user outside
it, and that the module comment is true. It reads 3d's one declared
change itself.

## Risks and mitigations

- **A mutant that does not compile counts as killed.** Moving a case can
  change what its replacement text can see. Every repointed case is run
  for real, and the management session reads the output rather than the
  exit code.
- **`main.rs` changes under the branch.** 3a does not start until #1235
  has merged. The checker is run again on the final head, commit by
  commit, after any rebase.
- **Output cleanup deletes the wrong file, or stops deleting.** The
  drop-time behaviour of the two cleanup types is what issues #849 and
  #985 were about. The move changes no statement, and the two cases in 3d
  exercise it.
- **A cycle appears between two modules.** The compiler allows it and the
  checker does not report it, so the definition of done searches for it.
- **A build fails with `GLIBC_2.34 not found`.** `make test-rust` and
  `make instar` share `src/target`; run `make clean-instar` between them.

## Definition of done

- [x] The five new files exist, each under 1,500 lines and with no entry
      in `tools/source-size-baseline`. `main.rs` is under 28,200 lines
      and its entry is lowered to match.
- [x] `tools/comment-block-baseline` gains `17 17` for `size.rs` and
      `25 25` for `output_extents.rs`, and `main.rs`'s total falls by 42.
- [x] `check-moved-items.py --base <parent> --head <commit>` exits 0 for
      each step, with `--expect-changed resize_size_parser_tests` on 3a,
      `--expect-changed CreatedOutputCleanup` on 3d and nothing on the
      others.
- [x] `git grep -n 'created_files' -- src/vmm/src/output_file.rs` finds no
      import, and none of the five new files imports an item, as opposed
      to a module, from the crate root.
- [x] No file outside `main.rs` reaches a moved item as `crate::<item>`,
      and `main.rs` has no `pub use`.
- [x] Each moved item that is `pub(crate)` is used outside its file.
- [x] Both vCPU guards report 17.
- [x] The set of test function names equals the merge base's.
- [x] The eight repointed mutation cases and the two named in 3d each
      build and are killed by their named test, and `--check-patterns`
      passes for all five harnesses.
- [x] `instar --help` and each subcommand's `--help` are byte-identical
      to the merge base's.
- [x] `make instar`, `make test-rust`, `make lint` and
      `pre-commit run --all-files` pass.
- [x] `test_create`, `test_convert`, `test_resize` and `test_dd` from the
      integration suite pass locally, since they cover the outputs and
      sizes that moved.

## Back brief

Before executing any step, back brief the operator on your understanding
of this plan and how the work aligns with it. The operator approved
decision 2 on 2026-12-31, when this was planned.

There is no gate between steps. Phase 2 established the shape and the
operator approved it.

## Execution notes

Run on 2026-12-31 (AEDT), in the order planned, after #1235 merged and
this branch was rebased on it.

- The operator agreed to all five steps running without a pause, and to
  this session pushing and opening the pull request if the definition of
  done passed.
- This plan contradicted itself. Decision 7 has a divided test module
  keep a true `//!` line, but the steps allowed no declared change for
  it, and the checker refuses an edited one. 3a declares
  `resize_size_parser_tests`, and the steps and the definition of done
  now say so. Any later phase that divides a test module with a `//!`
  comment will need the same.
- `tools/mutate/output-integrity.sh` stops a case at its first failing
  test. `create-cleanup-never-fires` names two, so the second,
  `test_raw_removes_a_file_it_made`, was not run against the mutant. The
  move did not change that.
- `vhdx_virtual_size_limit_tests` in `main.rs` now holds only the tests of
  `measure`'s messages, and was renamed `measure_result_code_tests`. They
  leave with `measure` in phase 6.

## Left for phase 8

These say something is in `main.rs` that this phase moves, or were
already wrong. No check fails on them.

| Where | What |
|-------|------|
| Prose line counts for `main.rs` | `docs/reading-guide.md` now avoids a figure; sweep for others |
| `docs/guest-architecture.md`, near 450 | `apply_preallocation` is placed in `src/vmm/src/main.rs` |
| `src/vmm/src/size.rs`, on `parse_qemu_img_size` | "Used by `instar resize`"; `bitmap` and `dd` use it too |
| `src/vmm/src/output_extents.rs`, in `write_output_config` | It compares itself with `write_chain_config_header` and "the chain writer", which are in another file |
| `src/vmm/src/vhdx_output.rs`, on `open_fixed_vhdx_output` | The link to `CreatedOutputFiles` does not resolve. It did not in `main.rs` either |
