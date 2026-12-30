# Splitting the VMM's main.rs phase 2: guest VM and serial

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (VMM structure, guest operation layout,
shared crate conventions, test infrastructure), and ground your answers
in what the code actually does today. Do not speculate about the
codebase when you could read it instead. Flag any uncertainty explicitly
rather than guessing.

This is phase 2 of [PLAN-vmm-main-split.md](/components/instar/plans/PLAN-vmm-main-split/),
which holds the target layout and the rules every move follows.

## Planning effort

High, as the master plan asks. This is the first phase to move code, so
its module boundaries and its pull request are the pattern the next five
copy.

## Scope

In:

- `src/vmm/src/guest_vm.rs`, about 490 lines;
- `src/vmm/src/serial.rs`, about 560 lines, and
  `src/vmm/src/serial/failure.rs`, about 1,130 lines, tests included;
- making `ACTIVE_MMIO_BASE` private to `guest_vm.rs`, with one reader;
- correcting three comments that are wrong today about the code being
  moved (decision 4);
- the five mutation cases that follow the code;
- what the second automated review of phase 1 left open (decision 7).

Out:

- `reclaim_probed_input`, `input_byte_length`, `DifferencingComposition`,
  `get_binary_dir` and `get_binary_path`, which phase 4 places;
- `image_format_name` and the `IMAGE_FORMAT_*` constants, which phase 3
  places;
- prose elsewhere that says these items are in `main.rs`, which is
  phase 8's. The list is under "Left for phase 8".

## What the survey found

Line numbers are for `src/vmm/src/main.rs` as phase 1 left it.

**False in the master plan, and corrected there with this plan:**

| Claim | What is true |
|-------|--------------|
| The input length tests belong to this phase | `input_length_tests` (2413) tests `input_byte_length` (28246), which sizes input images. It goes with the inputs, in phase 4 |
| One `serial.rs` holds the serial code | With its tests it would be about 1,650 lines, over the 1,500 limit, and it would mix the wire protocol with wording for users |
| `ACTIVE_MMIO_BASE` has an accessor to call | It has `device_mmio_base(index)` (474), which adds an offset. Index 0 gives the base |

**True:** the base is read directly in `run_info` (17944) and
`setup_page_tables` (28658), and written only by
`set_mmio_base_for_mem_size` (461). Exactly five mutation cases sit in
`SerialDecoder`. No moved item holds a macro, an `include!`, a `cfg` or
a function over 320 lines, and no comment block on the ratchet's list
moves, so neither comment baseline changes.

**Dependencies.** `guest_vm.rs` needs nothing from `main.rs`, though six
run loops name `GDT_BASE` and `PAGE_TABLE_BASE` in log lines. The failure
text needs two things that stay behind: `image_format_name` (14590) and
`DifferencingComposition` (4909). `guest_vm.rs` and `serial.rs` do not
need each other.

**Comments that are wrong today:**

- The safety comment in `set_mmio_base_for_mem_size` says it is called
  once from `main()`. Its only caller is `run_info` (17939).
- The one in `device_mmio_base` says the base is always set first. Every
  operation but `info` never sets it, and relies on the static's initial
  value.
- The doc comment that describes the serial decoder (1034) is attached
  to `exception_name`. `SerialDecoder` has none.

**The layout below was tried before this was written**, on a scratch
copy that was not compiled. Moving `run_guest`, `setup_cpuid`, the
decoder and the failure text left both vCPU guards at 17, and
`check-moved-items.py` reported 23 items moved and nothing refused,
including the `impl` block split between two files.

**No other work is in the way.** #1227 was the only open pull request
when this was planned, and no other branch changed `main.rs`.

## Decisions

1. **The serial code becomes two modules, split by what they answer.**
   `serial.rs` is the wire: the two port numbers, `SerialDecoder` with
   its fields, `new` and `add_byte`, `MAX_SERIAL_BUFFER`,
   `SerialTransmitter`, `DebugBuffer`, `MAX_DEBUG_LINE` and
   `format_message`. `serial/failure.rs` says why a guest failed:
   `exception_name`, `IoFailureContext`, `IoFailureSide`,
   `vhd_footer_checksum_error`, `luks_structured_target_error`,
   `info_without_a_result`, `input_read_failure_error`, and the ten
   `SerialDecoder` methods from `l2_entry_refused` to
   `differencing_refusal_error`.
2. **`failure` is a child of `serial`, not a sibling.** A child module
   can read its parent's private fields, so the decoder's captured
   refusals stay private. As a sibling it would need all eight made
   `pub(crate)`. Callers import from `serial::failure`; `serial.rs`
   re-exports nothing.
3. **The failure text imports `image_format_name` and
   `DifferencingComposition` from the crate root for now.** Each is one
   `use` line that a later phase changes. Moving them here would mean
   choosing homes for the format codes and for chain discovery's types
   ahead of the phases that study them. Phase 4 must not put
   `DifferencingComposition` in `chain_discovery.rs` without thought:
   discovery reaches the failure text through the info probe, so the two
   would import each other.
4. **All edits to code land first, in a commit of their own, in
   `main.rs`.** Both direct reads of `ACTIVE_MMIO_BASE` become
   `device_mmio_base(0)`, and the three comments above are corrected.
   The master plan's rule is that a defect found on the way is filed and
   not fixed. These comments are the exception because two of them are
   the safety argument for the static this phase makes private, and the
   third would otherwise land in a different file from the type it
   describes. The commit is a diff of about 30 lines that can be read.
   Every later move is then checked against the commit before it with no
   `--expect-changed` at all.
5. **`guest_vm.rs` takes the constants with the code.** That is 87 to 96
   and 430 to 520, except `SERIAL_PORT` and `DEBUG_PORT`, which go to
   `serial.rs`, and `MAX_SECTOR_SIZE` and `MAX_CLUSTER_SIZE`, which
   nothing here uses. `get_binary_path` finds files on the host and is
   used by the fetcher too, so it is not guest loading and stays.
6. **`guest_exception_tests` moves to `serial/failure.rs` without its two
   probe tests.** `a_probe_whose_read_failed_does_not_hand_its_store_to_the_operation`,
   `a_probe_that_read_cleanly_hands_its_store_on` and their helper
   `probed_input` test `reclaim_probed_input`, so they stay beside it in
   `main.rs`, in a module named `probe_reclaim_tests`. The
   `add_byte_captures_*` tests go with the rest: they check that a
   refusal the guest sends reaches the field the failure text reads.
   `debug_buffer_tests` goes to `serial.rs`. No test function changes its
   name.
7. **Phase 1's open review items are settled here, first.** Its second
   automated review was not answered. Taken: the phase number cited in
   `docs/development/conventions.md` and in `check-moved-items.py`, which
   `AGENTS.md` forbids; a test failure that prints a thousand tuples
   rather than the function that differs; `--source` problems exiting 1
   like a broken rule; the `setup_cpuid` pattern counting its own
   definition; and two messages in `fetch/scope.rs` that do not say what
   failed or what to do. Declined, because the checker is run by hand and
   deleted at the end: speeding up two scans that take no noticeable
   time, and replacing `git show` with plumbing when no misread is known.
   From the first review, caching the guard tests' fixtures stays
   declined, as no slowness was measured. A fixture test for the
   unclassified key is taken with the message change, since it is the
   only thing that would exercise that message.

The decision most open to argument is 1. The obvious alternative is one
`serial.rs` with a line in `tools/source-size-baseline`. It would match
the master plan as written and avoid splitting an `impl`. But the plan
exists to make files that can be read in a sitting, and starting it by
adding a file over the limit would set the wrong pattern. The seam is
also real: a change to the wording for a refused image and a change to
framing have nothing to do with each other.

## Steps

Sequential, in this phase's one worktree. Each step is one commit, and
runs `./scripts/check-rust.sh fix` and then `pre-commit run --all-files`
first. No step may use `cargo`, `rustc` or `docker` directly; use the
Makefile.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | Settle phase 1's review items, as decision 7 lists. (1) In `docs/development/conventions.md` (the `check-moved-items.py` bullet) and in that script's docstring, replace "phase 9 of the main.rs split" with wording that names no phase; the docs page links `../plans/PLAN-vmm-main-split.md`. (2) `test_functions_end_where_the_guards_say_they_do` in `tools/ci/test_check_moved_items.py` reports the first function that differs, by file and name, and says which reader to teach. (3) `read_sources` in `tools/ci/vmm_source.py` exits 2 with its message on stderr when the source is missing or holds no `.rs` file; update its tests, and confirm no other test or workflow relies on 1. (4) The `setup_cpuid` call pattern in `tools/ci/check-vcpu-cpuid.py` skips the definition, as `check-run-guest.py` does for `run_guest`. (5) In `src/vmm/src/fetch/scope.rs`, `every_path_shaped_key_is_classified`: the skip assertion says that no file matched; the unclassified message says to add the key to `PATH_SHAPED_OPTION_KEYS`, or to `NOT_IMAGE_PATHS` with its reason. Move the filter that finds unclassified keys into a helper, and add a test that gives it a fixture string with an unknown key. Run `python3 -m unittest discover -s tools/ci -t tools/ci` and `make test-rust-one RUST_TEST_CRATE=instar`. Subject: `Settle review points on the split's guards.` |
| 2b | high | opus | none | Decision 4, in `src/vmm/src/main.rs` only; nothing moves. Change the direct reads of `ACTIVE_MMIO_BASE` in `run_info` and `setup_page_tables` to `device_mmio_base(0)` and drop their `unsafe` and safety comments. Rewrite the safety comments in `set_mmio_base_for_mem_size` and `device_mmio_base` to be true: only `run_info` sets the base, before it creates a device or a vCPU, and every other operation uses the initial value and never writes it. Check each statement against the callers, including which threads exist at that point, and stop and report if the argument does not hold. Move the three-line description of the serial decoder from `exception_name` to `SerialDecoder`, leaving `exception_name` its own two lines. Afterwards the name appears only at its definition, in the setter and in `device_mmio_base`. Subject: `Give the MMIO base a single reader.` |
| 2c | high | opus | none | Create `src/vmm/src/guest_vm.rs` by moving out of `main.rs`, unaltered: the constants of decision 5; `ACTIVE_MMIO_BASE`, `set_mmio_base_for_mem_size`, `device_mmio_base`, `device_vq_base`; the "Multi-device management" heading comment, `ManagedDevice`, `DeviceSet` and its `impl`; `run_guest`; `load_guest_binary`, `create_guest_memory`, `setup_gdt`, `setup_page_tables`, `setup_cpuid`, `setup_sregs`, `make_segment`, `setup_regs`, `read_mmio_data`, `write_mmio_data`. Follow the master plan's "Rules for every move". Give an item `pub(crate)` only if something outside the file uses it. `GDT_BASE` and `PAGE_TABLE_BASE` need it, each for six log lines that name it inside a format string. Not expected to need it: `ACTIVE_MMIO_BASE`, `DEFAULT_MMIO_BASE`, `MMIO_SIZE`, the `VQ_*` constants, `MAX_CHAIN_DEPTH`, `DMA_POOL_BASE`, the selectors, the control register and page table bits, `ManagedDevice`, `make_segment`, and `DeviceSet`'s `len`, `is_empty`, `get` and `find_device_for_mmio`. Import by name, never with a glob, in both files. Write a short `//!` comment saying what the module holds and what does not belong in it. Then run `python3 -I tools/ci/check-moved-items.py --base HEAD`, which must exit 0 with no `--expect-changed`, and both vCPU guards, which must say 17. Subject: `Move the guest VM code out of main.rs.` |
| 2d | high | opus | none | Create `src/vmm/src/serial.rs` and `src/vmm/src/serial/failure.rs` as decisions 1, 2, 3 and 6 set out, by the same rules and checks as 2c. `serial.rs` declares `pub(crate) mod failure;`. Of the decoder's fields, only `last_differencing_refusal`, `luks_structured_target` and `vhd_footer_checksum_refused` are read outside `serial`; `SerialTransmitter::buffer` is read by the run loops' logging. In tests, `super::` paths to things that stayed in `main.rs` become imports from `crate`. In `tools/mutate-differencing.sh` add variables for the two files beside `VMM_MAIN_LIB` and repoint: `vmm-data-file-refusal-not-captured`, `vmm-malformed-l2-refusal-not-captured` and `vmm-vhd-footer-checksum-refusal-not-captured` to `serial.rs`; `vmm-data-file-refusal-not-rendered` and `vmm-malformed-l2-refusal-not-rendered` to `serial/failure.rs`. Run those five cases for real, not just `--check-patterns`; the script's header says how. Subject: `Move the serial code out of main.rs.` |

The management session reviews 2b line by line, since nothing else
checks it, and reviews 2c and 2d by the checker's report: that each item
is in the right file, that each `pub(crate)` has a user, and that the
new module comments are true.

## Risks and mitigations

- **The first move sets a bad pattern.** The back brief gate shows the
  operator the report for 2c before 2d starts.
- **Behaviour changes in 2b.** `device_mmio_base(0)` is the base plus
  zero. The page tables are checked by every guest that starts, and
  `integration-core` starts them on the pull request.
- **A visibility is wider than it needs to be.** The compiler does not
  report this. The management session searches for a user of each
  `pub(crate)` the checker lists.
- **Code lands in `main.rs` during review.** The checker is run again on
  the final head after any rebase, commit by commit.
- **A test is lost.** The checker refuses a missing test, and the list
  of test names is compared before and after.

## Definition of done

- [x] `guest_vm.rs`, `serial.rs` and `serial/failure.rs` exist, each
      under 1,500 lines, with no new line in either baseline under
      `tools/`.
- [x] `git grep -nw ACTIVE_MMIO_BASE -- src/vmm` finds it only in
      `guest_vm.rs`, where it has no `pub`, one writer and one reader.
- [x] `check-moved-items.py --base <parent> --head <commit>` exits 0 for
      2c and for 2d with no `--expect-changed`.
- [x] Over the whole branch it exits 0 when given only the items 2a and
      2b changed, which the pull request lists.
- [x] `git grep -nE 'use (crate|super)::\{?\*' -- src/vmm/src/guest_vm.rs
      src/vmm/src/serial.rs src/vmm/src/serial` finds nothing outside a
      test module, and `main.rs` has no `pub use`.
- [x] `serial/failure.rs` imports only `image_format_name` and
      `DifferencingComposition` from the crate root outside its tests,
      and `guest_vm.rs` and `serial.rs` import nothing from it.
- [x] Both vCPU guards report 17.
- [x] The set of test function names is the same as on `develop`, apart
      from the test 2a adds.
- [x] The five repointed mutation cases are killed, and
      `--check-patterns` passes for every harness.
- [x] `instar --help` and each subcommand's `--help` are byte-identical
      to `develop`'s.
- [x] `git grep -n 'phase [0-9]' -- tools/ci/check-moved-items.py
      docs/development/conventions.md` finds nothing about this plan.
- [x] `make instar`, `make test-rust`, `make lint` and
      `pre-commit run --all-files` pass.

## Back brief

Before executing any step, back brief the operator on your understanding
of this plan and how the work aligns with it.

One gate follows step 2c. Show the operator the checker's report for the
first real move before 2d starts. The rest of the plan repeats its shape,
so a change is cheap there and expensive later.

## Execution notes

Run on 2026-12-30 (AEDT), in the order planned.

- The operator agreed to the plan, saw the report for 2c before 2d
  started and approved its shape. They also agreed that this session
  would push and open the pull request if the definition of done passed.
- Checking the safety argument for 2b found a bug that was already
  there: `convert` writes wrong data and exits 0 when
  `--max-guest-memory` is above 256M, because only `info` moves the MMIO
  base. It is filed as
  [#1230](https://github.com/shakenfist/instar/issues/1230) for 0.4.0 and
  fixed after this phase, which only moves code. The fix adds a second
  writer of `ACTIVE_MMIO_BASE`, so it has to revisit the safety comments
  2b wrote.
- `serial.rs` imports `exception_name` from its child `failure`, for
  `format_message`. The plan did not foresee that. It is `pub(super)`.
- No pull-request test covers what 2b changed with a guest larger than
  256M, so `info` was run by hand at 32M, 256M, 512M and 1G. Its output
  was the same at each.
- `./scripts/check-rust.sh fix` exits 0 with compiler warnings
  outstanding, so later phases should run `check` after it.
- The harnesses are `tools/mutate-differencing.sh` and four of the five
  scripts under `tools/mutate/`. The fifth, `backups.sh`, is a helper.

## Left for phase 8

These say something is in `main.rs` that this phase moves. No check
fails on them.

| Where | Names |
|-------|-------|
| `src/shared/src/lib.rs`, near 892 to 943 | The virtqueue, DMA and stack constants |
| `src/core/src/idt.rs`, near 38 | `CODE_SELECTOR` |
| `src/crates/vhdx/src/lib.rs`, near 34 | `STACK_SIZE` |
| `src/vmm/src/vmdk_convert.rs`, the module comment | The device set |
| `docs/guest-architecture.md` | `setup_cpuid` |
| `docs/security-audits.md` | `ACTIVE_MMIO_BASE`, `SerialDecoder`, `DebugBuffer`, the page tables |
| `docs/reading-guide.md`, near 95 to 99 and 131 | The host-side reading order names `main.rs` for VM construction, and lists no `guest_vm.rs` or `serial.rs` |

These are in the code that moved, and name something in another file
now:

| Where | What |
|-------|------|
| `src/vmm/src/serial.rs`, on `SerialDecoder` | The link to `info_without_a_result` |
| `src/vmm/src/serial/failure.rs`, on `io_failure_error` | The link to `compare_failure_error` |
| `src/vmm/src/serial/failure.rs`, on `differencing_refusal_error` | The link to `discover_backing_chain` |
| `src/vmm/src/main.rs`, in `probe_reclaim_tests` | "the no-result path above" |

The comment on `DeviceSet` in `guest_vm.rs` was wrong before it moved, and
is corrected in this phase's review round: it named `MMIO_BASE_START`, which
does not exist, and called `convert` and `compare` future work.
