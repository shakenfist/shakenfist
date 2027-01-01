# Reading instar

An order to read instar's code in, and what to look at along the way.
It is for somebody who knows Rust and has not read this repository
before, and it assumes the background in
[technology-primer.md](/components/instar/technology-primer/): KVM, virtio, page tables,
protection rings and bare-metal execution. Read that first if any of
those is new.

This page is the front door. The per-file detail -- what each file
holds, its main types, and what to slow down over -- is the Lions-style
commentary under [commentary/](/components/instar/commentary/index/), which this guide
sends you into section by section:
[reading order](/components/instar/commentary/reading-order/) for the walkthrough, and
[architectural decisions](/components/instar/commentary/architectural-decisions/) for
why each part is shaped the way it is. Keep the second open beside the
first; the walkthrough says what the code does and the decisions say
what it was choosing between.

## The one idea to hold on to

**Never parse untrusted data with host privileges.** Format parsing
happens inside a KVM guest, so an exploit in a parser is contained
there. Everything else about the shape of this codebase -- why there
are three binaries rather than one, why the ABI is a struct at a fixed
address, why the format crates are `no_std` -- follows from that, and
is the first thing to ask of any code you are reading: which side of
the sandbox is this on?

The host's deliberate exceptions to the rule are listed in
[ARCHITECTURE.md](https://github.com/shakenfist/instar/blob/develop/ARCHITECTURE.md),
and a new host-side read of image bytes belongs in that list. Treat an
unlisted one as a bug.

## Conventions that hold everywhere

Worth knowing before you start, rather than deducing a file at a time:

- **Three binaries, no linking between them.** `instar` is the host
  VMM (`src/vmm/`), `core.bin` is the guest's runtime
  (`src/core/`), and each sandboxed subcommand is its own guest binary
  under `src/operations/` (`dd` rides the convert binary and `config`
  is host-only). They are compiled separately and loaded at fixed
  guest addresses, so their only connection is the byte layout of the
  `#[repr(C)]` types in `src/shared/`.
- **The call table is the guest's syscall table.** `CallTable` is a
  struct of function pointers that `core` writes to `CALL_TABLE_ADDR`
  and an operation reads to call back for I/O. It is
  append-at-end and versioned: adding an entry bumps `VERSION`, and no
  index is ever reordered or reused.
- **The guest has a memory map, and it is checked at compile time.**
  The address constants in `src/shared/src/lib.rs` carry
  `const _: () = assert!(...)` blocks proving the regions do not
  overlap, and `scripts/check-binary-sizes.sh` proves each binary fits
  the region its linker script gives it -- 128KB for `core`, 768KB for
  an operation. A binary that outgrows its region is a corruption bug,
  not a build failure.
- **Every format crate is `no_std`**; the host-side crates under
  `src/crates/` (`fetch-protocol`, `confine-probe`) are not. The
  sector-based parsers -- qcow2, qcow1, vdi, vhd, vhdx, vmdk and
  parallels -- read through `cached_read!`, which generates
  sector-caching accessors, and allocate, where they must, from
  `bump_allocator!` -- a bump allocator that never frees, which is
  sound only because a guest runs one operation and halts.
- **No `.unwrap()` in production code.** `clippy::unwrap_used` is on
  for everything but tests; use `?`, or `.expect("why this cannot
  fail")` where it provably cannot.
- **Every string that came out of an image is untrusted when
  printed.** Host output goes through `escape::terminal_safe`,
  `terminal_safe_path` or `json_escape`, never a bare `{}`.
- **Code is named by symbol, never by line number**, here and in the
  rest of `docs/`. A line number is wrong by the next commit.

## How one command travels

Tracing `instar info image.qcow2` end to end is the shortest path to
the whole architecture, and the commentary's
["complete data flow"](/components/instar/commentary/reading-order/#summary-the-complete-data-flow)
sets it out step by step: the VMM parses the arguments, builds a VM,
writes page tables and a GDT, loads `core.bin` and `info.bin` at their
addresses, writes an `InfoConfig` where the operation will look for it,
attaches the image as a virtio-block device and runs the vCPU; `core`
brings up virtio and the call table and jumps to the operation; the
operation reads sector 0 through the call table, parses the header, and
hands a result back through the call table to be sent over the serial
port; the VMM decodes it on the `IoOut` exit, and formats it after the
guest halts. Read that list before the files, and again after.

## The order

Each step is a section of
[the commentary's reading order](/components/instar/commentary/reading-order/), which is
where the per-file notes live.

1. **The host side**, `src/vmm/src/`. `main.rs` for argument parsing,
   VM construction and the run loop; `virtio/` for the device the
   guest sees; `io_thread.rs` for how reads are served without
   blocking the vCPU; `chain.rs` for backing-chain discovery;
   then `config.rs`, `error.rs`, `backing.rs` and `stats.rs`.
2. **The ABI**, `src/shared/src/lib.rs`. The most important file in the
   repository after the VMM's entry point: `CallTable`, one config
   struct per subcommand, the result structs, and the memory map. Read
   `format_detection.rs` and `bitmap.rs` beside it.
3. **The guest runtime**, `src/core/src/`. `main.rs` for the boot path
   and the jump to the operation, `virtio.rs` for the guest-side
   driver, `serial.rs` for how a result leaves the guest.
4. **One whole operation**, `src/operations/info/`. The smallest
   complete example of the guest side: detect, parse, report.
5. **One whole format crate**, `src/crates/qcow2/`. How a parser is
   written against the call table rather than against a file.
6. **A harder operation**, `src/operations/convert/`, which drives a
   read side and a write side at once.
7. **The tests and the fuzzers**: `tests/` for the differential suite
   against `qemu-img`, `src/fuzz/` for the coverage-guided targets and
   the mock `CallTable` that decouples a parser from KVM, and
   `scripts/differential-fuzz.py` for the valid-image side of the same
   question. [testing.md](/components/instar/testing/) is the reference.

Then the parts the commentary does not cover, in whatever order the
work takes you: `src/fetch/`, the separate sandboxed fetcher for remote
inputs, whose own protocol and syscall policies are documented in
[crates/fetch-protocol.md](/components/instar/crates/fetch-protocol/); and the build and
CI machinery described in [development.md](/components/instar/development/).

## What this guide cannot explain

`src/vmm/src/main.rs` is still tens of thousands of lines, the large
majority of them not tests, holding several hundred top-level items:
argument parsing, VM construction, the run loop, and the host-side half
of every subcommand. There is no
order to read it in and no summary of what it is for, because it is not
one thing. Step 1 above says "`main.rs` for argument parsing, VM
construction and the run loop" and that is a third of the truth at
best. This is a finding about the code rather than about the guide --
see [#1216](https://github.com/shakenfist/instar/issues/1216) -- and
until it is split, the honest advice is to arrive at that file through
the symbol you need rather than from the top.
