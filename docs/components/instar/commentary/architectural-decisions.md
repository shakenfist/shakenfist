# Architectural Decisions

*Why is instar built the way it is?*

Every non-trivial codebase embodies dozens of decisions that are obvious
to the people who made them and invisible to everyone else. This document
records the reasoning behind instar's major architectural choices. Where
a decision was driven by constraints or tradeoffs, we explain what was
considered and why the chosen path won.

---

## Decision 1: Bare-metal guest, not a unikernel or Linux VM

**The choice:** The guest runs as a flat binary on a single vCPU with
no kernel, no standard library, and no system call interface.

**Why not a Linux VM?** The whole point of instar is to isolate untrusted
format parsing. A Linux guest kernel is hundreds of thousands of lines
of code with its own history of exploitable bugs. If the guest kernel has
vulnerabilities, an attacker who compromises the parser could then
exploit the guest kernel to gain capabilities (networking, filesystem
access) that the isolation was supposed to prevent. A Linux guest also
takes seconds to boot, which is unacceptable for a tool that should feel
as fast as `qemu-img`.

**Why not a unikernel?** A unikernel would be smaller and faster than a
full Linux guest, but it still includes a library OS with a memory
allocator, a scheduler (even if trivial), and often a partial POSIX
layer. Each of these is code that could contain bugs. More practically,
unikernel frameworks (MirageOS, Unikraft, IncludeOS) each impose their
own language constraints, build system, and runtime model. Instar would
become dependent on a third-party framework rather than owning its entire
stack.

**Why bare metal works:** Instar's guest has extremely limited needs:
read sectors from a virtio device, write sectors, send messages over a
serial port, and do computation. It does not need processes, threads,
memory protection, a filesystem, or a network stack. A flat binary that
accesses MMIO registers directly can do everything the guest needs in
tens of kilobytes and boot in microseconds. The tradeoff is that you
must implement your own virtio driver and serial protocol, but those are
well-specified and straightforward.

---

## Decision 2: Two binaries (core + operation), not one

**The choice:** The guest consists of two separately compiled binaries.
`core.bin` handles device initialisation and the call table. The
operation binary (`info.bin`, `convert.bin`, etc.) is loaded at a
separate address and does the actual work.

**Why not a single binary?** Attack surface. If every operation were
compiled into a single monolithic guest binary, then running `instar info`
would load code for convert, check, and compare -- code that is not
needed and that increases the amount of code available to an attacker
who compromises the parser. By loading only the operation binary that is
needed, the guest contains the minimum code required for the current task.

**The mechanism:** The VMM loads `core.bin` at `0x10000` and the
operation binary at `0x30000`. Core initialises devices, writes a call
table to `0xF0000`, and then does a function call to `0x30000`. The
operation reads the call table and uses it for all I/O. The two binaries
share no Rust-level linking; their only contract is the `#[repr(C)]`
structs defined in the `shared` crate.

**The tradeoff:** This design requires careful ABI management. The call
table struct must have a stable binary layout, and both binaries must
agree on it. The `magic` and `version` fields in `CallTable` provide a
runtime check, and the shared crate provides a single source of truth
for types. But if someone changes a struct layout in `shared` without
recompiling both core and the operations, things will break silently.
The build system (`build.sh`, Makefile) always rebuilds all components
together to prevent this.

---

## Decision 3: Function pointers, not shared memory protocol

**The choice:** Operations communicate with the core via a table of
function pointers (`CallTable`), not a request/response protocol in
shared memory.

**Why not a shared memory ring buffer?** A ring buffer protocol would
require the operation to construct request messages, write them to
shared memory, and wait for responses. This adds latency (at least one
round trip per I/O) and complexity (message framing, flow control). Since
the core and operation run on the same vCPU in the same address space
with no memory protection, a function call is simpler and faster. The
operation calls `(call_table.read_input_sector)(0, sector, buf, len)`
and the function executes synchronously, returning when the data is
ready.

**Why this is safe:** The call table functions are `extern "C"` and
run in the same address space as the operation. There is no privilege
boundary to cross. If the operation corrupts the call table, it can only
harm itself -- the VMM is in a separate address space protected by KVM.

**The `extern "C"` ABI:** The function pointers use `extern "C"` calling
convention because the core and operations are compiled separately with
potentially different Rust compiler versions. The C ABI is stable across
compilations; the Rust ABI is not.

---

## Decision 4: Serial port for structured messages, virtio for data

**The choice:** Bulk data (disk sectors) flows through virtio-block
devices. Control messages (configuration, progress, results) flow
through the serial port.

**Why two channels?** Virtio-block is optimised for transferring large
amounts of data with minimal overhead (descriptor chains, ioeventfd,
batch processing). But it is not well suited to structured, variable-
length messages like "here is the format detection result." The serial
port, by contrast, is simple (x86 IN/OUT instructions), low-throughput,
and naturally suited to framed messages. Using the right mechanism for
each type of traffic keeps both paths simple.

**The protocol:** Control messages are Protocol Buffer (protobuf) encoded
and framed with a length prefix. The guest writes bytes to I/O port
0x3F8 (COM1). Each byte write causes a VM exit (`IoOut`), which is
expensive -- but control messages are small and infrequent compared to
data I/O, so this cost is acceptable. If control message throughput ever
became a bottleneck, a dedicated virtio-console or virtio-vsock device
could replace the serial port.

---

## Decision 5: Host-side chain discovery, not guest-side

**The choice:** Backing chain discovery (following QCOW2 `backing_file`
references) happens on the host side, not inside the guest.

**Why not discover the chain in the guest?** If the guest discovered
backing files, it would need to tell the VMM "please open this file and
give me a new virtio device for it." This creates a file-open oracle:
a malicious image could craft a backing file path like `../../etc/shadow`
and trick the VMM into opening arbitrary host files. Even with path
validation, the interaction pattern (guest requests file opens) is
inherently dangerous.

**How it works instead:** The VMM iteratively runs `instar info` on the
primary image to extract its backing file path. It validates the path
against a security allowlist *before* opening the file. Then it runs
`instar info` on the backing file, and so on until the chain is complete.
Each iteration launches a fresh KVM guest for isolation. Once the full
chain is known and validated, the VMM opens all the files itself and
presents them as multiple virtio-block devices (device 0 = top image,
device 1 = first backing file, etc.).

**The guest's role:** The guest receives a `ChainConfig` struct in
memory that describes the chain (format, virtual size, cluster size of
each device). It uses the call table to read from specific devices by
index. It never knows or cares about file paths.

**Exception for VMDK monolithicFlat descriptors:** A
monolithicFlat VMDK is an ASCII descriptor file plus a separate
raw flat extent file. The descriptor has no binary magic for the
guest's format detector to latch onto, and its only purpose is to
name the flat extent. Running it through the guest info operation
would mean either (a) teaching the guest about every two-file
format as a special case, or (b) producing a "format=raw" report
that discards the extent information. Instead, the VMM recognises
the `# Disk DescriptorFile` prefix on the host, parses the extent
line via `vmdk::parse_descriptor_extents` (the same alloc-free
parser the guest would use), runs the extent filename through
the existing backing-file allowlist, and opens the flat extent as
device 1. The `ChainConfig` on device 0 is then marked
`VmdkDescriptor` with `data_device_idx = 1`, letting guest
operations reuse the QCOW2 external-data-file redirect for
content reads. This keeps the guest's role unchanged (still just
reads devices by index) while acknowledging that a plain-text
two-file format is a case where host-side parsing is
simpler and no less safe — the descriptor is pure ASCII with no
state, and every path it names still flows through the same
allowlist as a QCOW2 backing file.

---

## Decision 6: `no_std` format crates with feature flags

**The choice:** Format parsing crates (`qcow2`, `vmdk`, `vhd`, `vhdx`,
`luks`, `raw`, `vdi`, `parallels`, `qcow1`, `dmg`) are `no_std`
libraries with optional features behind Cargo feature flags.

**Why `no_std`?** These crates run inside the bare-metal guest, which
has no standard library. They must compile without `std`. This also
means they cannot use `Vec`, `String`, `HashMap`, or `std::io` -- all
data structures are fixed-size, all I/O goes through function pointers
passed as arguments.

**Why feature flags?** Not every operation needs every capability. The
info operation needs header parsing but not decompression. The check
operation needs L2 table walking but not compressed cluster reading.
The convert operation needs everything. Feature flags (`decompress`,
`decompress-zstd`, `compress`, `vmdk-input`, `vhd-input`, etc.) allow
each operation to pull in only the code it uses, reducing binary size
and attack surface.

**The pattern:** A format crate exports public functions that take a
`&CallTable` and a device index. The function uses the call table to
read sectors from the device. This dependency-injection style keeps the
crates decoupled from the virtio layer -- they do not know they are
running in a KVM guest. They just read bytes through function pointers.

---

## Decision 7: Compile-time memory layout validation

**The choice:** Guest memory regions are defined as constants in
`shared/src/lib.rs`, and their non-overlap is verified with
`const _: () = assert!(...)` blocks.

**Why this matters:** In a bare-metal environment with no memory
protection, an overlap between the stack and the scratch memory region
(for example) would cause silent data corruption -- the most dangerous
class of bug. There is no MMU within the guest to catch it (the guest
uses identity-mapped pages). The compile-time assertions catch layout
errors before any code runs.

**What is checked:**

- Scratch memory does not overlap the DMA pool
- Scratch memory ends at least 64KB below the stack (guard gap)
- The allocator heap is within scratch memory
- Operation config does not overlap the call table

**What is not checked (and why):** The overlap between VMM-side constants
and shared-crate constants is not mechanically verified. The VMM is a
`std` binary and cannot depend on the `no_std` shared crate (or rather,
it duplicates the values). This is a known fragility; comments like "must
match shared crate" mark the duplication points.

---

## Decision 8: Iterative convergence for QCOW2 output metadata

**The choice:** When writing QCOW2 output, the convert operation
calculates the size of metadata (L1 table, L2 tables, refcount table,
refcount blocks) using iterative convergence rather than a closed-form
formula.

**Why iteration?** QCOW2 metadata is self-referential: the refcount
table tracks refcounts for all clusters, including the clusters that
hold the refcount table itself. If the image has N data clusters, you
need some number of refcount blocks (each tracking refcounts for M
clusters). But those refcount blocks are themselves clusters that need
refcounting. The refcount table that indexes the blocks is also one or
more clusters. And the L1 table, L2 tables, and header cluster all need
refcounting too.

A closed-form solution exists but is fiddly and error-prone (it depends
on cluster size, refcount width, and whether compression is enabled).
Iteration is simpler: start with a guess, calculate the metadata needed,
check if the metadata itself changes the count, and repeat until stable.
In practice, convergence happens in 2-3 iterations.

---

## Decision 9: Sector-cached reads, not bulk prefetch

**The choice:** Format crates use a one-sector cache for reads (the
`cached_read!` macro). If consecutive reads hit the same sector, only
one I/O is performed.

**Why not read multiple sectors at once?** The virtio-block protocol
supports multi-sector reads, but the guest's DMA pool is limited (64KB).
Reading many sectors at once would require larger buffers and more complex
buffer management. Since format metadata is often concentrated in a few
sectors (the QCOW2 header fits in one sector; L2 table entries are
adjacent), a one-sector cache captures most of the locality benefit with
zero buffer management complexity.

**When this is insufficient:** For compressed clusters that span multiple
sectors, the code reads the full compressed data into the
`COMPRESSED_BUF_SIZE` buffer in a dedicated loop. This is the only case
where bulk reads are needed, and it is handled explicitly rather than
through the general caching mechanism.

---

## Decision 10: qemu-img output compatibility as a hard requirement

**The choice:** Instar's output is byte-for-byte identical to `qemu-img`
for all supported operations (`info`, `check`, `compare`). The test
suite compares instar output against qemu-img output and fails on any
difference.

**Why?** Instar is intended as a drop-in replacement for `qemu-img` in
OpenStack and similar platforms. These platforms parse `qemu-img` output
programmatically. If instar's output differs in any way -- extra spaces,
different field order, different number formatting -- the integration
will break. Byte-for-byte compatibility means operators can switch from
`qemu-img` to `instar` without changing any parsing code.

**The cost:** This requirement drives complexity in the output formatting
code. Different versions of `qemu-img` produce slightly different output
(e.g., the "Child node '/file'" section appeared in qemu-img 8.0+).
Instar detects the installed qemu-img version and emits matching output.
This version detection logic is non-trivial but necessary for true
drop-in compatibility.

**Where we diverge intentionally:** The `--extra-detail` flag enables
instar-specific output (e.g., LUKS format detection) that qemu-img
does not support. The `--unsafe-quirks` flag matches qemu-img's less
secure behavior for compatibility testing. These are opt-in departures
from compatibility, not accidental differences.

---

## Decision 11: A shared qcow2 write planner + executor, with copy-on-write as data

**The choice:** The qcow2 allocate-on-write logic lives in one pure
`no_std` planner crate (`crates/qcow2-write`) that classifies each
touched cluster and emits a windowed **step program** as data, plus a
literal executor crate (`crates/qcow2-write-exec`) that runs those steps
against the call-table I/O. The three write consumers -- `commit`,
`rebase` safe mode, and `bench -w` -- share both, rather than each
hand-rolling its own per-cluster write loop. Copy-on-write and refcount
growth are features of the shared planner, adopted by every consumer.

**Why?** Before this work the three consumers independently
reimplemented allocate-on-write, and **none implemented copy-on-write**.
Writing into a snapshot-shared cluster in place silently corrupted the
snapshot -- three real data-corruption defects (#420 commit backing,
#421 rebase overlay with a data-loss chain, #423 commit overlay). A
single planner encodes the classification and the crash-ordering
contract (data durable before the pointer that reaches it; refcounts
flushed last; barriers between groups) **once**, as data. That makes the
hardest part -- the ordering and the COW refcount accounting -- unit- and
fuzz-testable as pure values, replayed through a Vec-backed simulation
harness with no KVM, and every consumer inherits the guarantees instead
of re-deriving them. The planner/executor split keeps the planner pure:
it contains **zero `unsafe`**, so no memory-safety bug is reachable in
write planning from any crafted image -- the worst case is a typed
refusal.

**The COW refcount subtlety:** L2-table copy-on-write copies the shared
table, repoints the L1 entry, decrements the old table's refcount, and
touches **no child refcount**. qemu bumps every reachable data cluster to
refcount >= 2 eagerly at *snapshot-creation* time, so by the time a table
is COWed its children are already shared; incrementing them would drive
them to refcount 3 and corrupt the image. The governing invariant, which
the fuzz target asserts after every operation, is `max_rc < 3`. COW also
needs a net-new refcount **decrement** primitive -- v1 allocate-on-write
only ever incremented.

**Where we diverge from Decision 10 intentionally:** COW output is the
one place instar's bytes are **not** identical to qemu's by design.
qemu's copy-on-write cluster placement is nondeterministic at 512-byte
clusters, so byte parity is neither achievable nor meaningful. The oracle
for COW is therefore qemu-*parity* -- `qemu-img check` clean + active-view
`qemu-img compare` + a snapshot read-back oracle (each pre-existing
snapshot's virtual view matches qemu's result) -- not image-byte
identity. The byte-identity oracle of Decision 10 still governs the
`info`/`check`/`compare` *reporting* paths; only the COW-written image
content is exempt.

**The cost:** two new crates and a step-program ABI to maintain; the
executor's generic byte-range layer only partially displaces the
per-operation raw-pointer staging helpers, which still coexist (a
recorded deferral); and refcount-growth *execution* stays op-side as a
shared helper rather than being expressed as steps. The payoff -- COW,
growth, and the crash-ordering contract implemented and verified once --
is worth it.

---

## Decision 12: `dd` is `convert` with a window, not its own guest binary

**The choice:** `instar dd` has no guest binary of its own. The host
parses the `bs`/`count`/`skip` operands, turns them into an input byte
window, and runs **`convert.bin`** with a `ConvertConfig` whose
`window_start`/`window_end` fields are set and whose `FLAG_DD_WINDOW`
flag is raised. There is no `dd.bin` and no second config magic: `dd`
and `convert` share one guest binary, one `"CONV"` config, and one host
entry point, `execute_convert`.

**Why not a dedicated `dd.bin`?** `dd` needs exactly what `convert`
already has -- the five output writers (`convert_to_raw`,
`convert_to_qcow2`, `convert_to_vmdk`, `convert_to_vhd`,
`convert_to_vhdx`), which live inside
`src/operations/convert/src/main.rs` rather than in a reusable crate.
Three options were weighed. A standalone `dd.bin` that **duplicated**
the writers was rejected outright: it would put a second copy of the
format-writing code inside the sandbox, and the writers are the code
held to byte-for-byte parity with `qemu-img` (Decision 10). Two copies
drift, and a drift in a writer is silent wrong output, not a crash.
It would also add a second `no_std` binary to audit and to keep inside
the per-operation budget that `make check-binary-sizes` enforces.
Extracting the writers into a shared `no_std` module linked by both
binaries was the clean version of the same idea, and remains the
fallback if `convert`'s config surface ever gets unwieldy -- but it is a
meaningful refactor of a large, hot file, bought for a subcommand that
is semantically *convert with a narrower read range*. Reuse won.

**Why `FLAG_DD_WINDOW` is a gate flag and not inferred from the
values.** It is tempting to drop the flag and let `window_start` and
`window_end` speak for themselves. They cannot. For `dd`,
`window_end == 0` means **copy nothing** -- a legitimate request,
`count=0`, which must produce a valid empty output and exit 0. For
`convert`, an all-zero window means **copy the whole image**, because
convert never sets one. The two are indistinguishable from the field
values alone, so inferring intent would make an empty `dd` window
silently copy the entire input: the maximum wrong answer for the
operand that asked for nothing. The flag is what separates "no window
requested" from "an empty window requested", and the guest ignores the
window fields entirely when it is clear, so `convert` behaves exactly
as it did before `dd` existed.

**Dense output is the absence of a flag, not a new one.** `qemu-img dd`
writes every sector in the window, including zero-filled ones, where
`convert` elides zero clusters. That difference is expressed by `dd`
simply **not** setting `FLAG_SKIP_ZEROS` -- it passes `flags = 0` and
lets `execute_convert` add `FLAG_DD_WINDOW` itself. No sparseness flag
was added, because dense is already what a convert config with no
`SKIP_ZEROS` means.

**Why `execute_convert` is shared rather than forked.** The host side
of a convert is roughly five hundred lines of chain discovery, output
sizing, guest construction, KVM setup and MMIO plumbing. `dd` differs
from it in two values: the window, and an output virtual size that is
the window's length rather than the input's. Those are carried as
`Option` fields on `ConvertExecution` (`window`, `output_vsize_override`)
and the function serves both callers. Because only `dd` passes a
window, `exec.window.is_some()` is also how the shared code names the
subcommand the user actually ran when it has to report an error.

**The cost:** `dd`'s quirks now have a presence in `convert`'s config
surface -- a flag, two fields and two `Option`s that mean nothing to a
plain convert -- and the writers carry a `read_start` offset that is
always zero for convert. That is the accepted price of one copy of the
format writers. The escape hatch (extract the writers, then give `dd`
its own binary) stays available and is deliberately unexercised.

---

## Decision 13: Rust, for the VMM and the guest

**The choice:** Both halves of instar -- the host-side VMM and the
bare-metal guest that parses images -- are written in Rust. Four
properties decided it together: memory safety without a runtime, the
ability to run with no operating system beneath it, an existing VMM
component ecosystem, and native performance with no garbage collector.

**Why memory safety matters here.** instar parses untrusted disk images,
and memory corruption bugs have been found in QEMU's image format
drivers, for example (descriptions from each NVD record):

| CVE | Affected | Description |
|-----|----------|-------------|
| [CVE-2014-0144](https://nvd.nist.gov/vuln/detail/CVE-2014-0144) | QEMU before 2.0.0 | Block drivers for CLOOP, QCOW2 version 2 and other formats: "potential memory corruptions, integer/buffer overflows or crash caused by missing input validations" |
| [CVE-2014-0222](https://nvd.nist.gov/vuln/detail/CVE-2014-0222) | QEMU before 1.7.2 | Integer overflow in `qcow_open` (QCOW version 1) via a large L2 table |
| [CVE-2014-0223](https://nvd.nist.gov/vuln/detail/CVE-2014-0223) | QEMU before 1.7.2 | Integer overflow in `qcow_open` (QCOW version 1) via a large image size, "which triggers a buffer overflow or out-of-bounds read" |

[security.md](/components/instar/security/) lists more image-handling CVEs. Safe Rust
rules out whole classes of these vulnerabilities:

| Vulnerability Class | C/C++ | Rust |
|---------------------|-------|------|
| Buffer overflows | Not prevented by the language | Bounds-checked (panics, does not corrupt memory) |
| Use-after-free | Not prevented by the language | Compile-time prevented |
| Double-free | Not prevented by the language | Compile-time prevented |
| Null pointer dereference | Not prevented by the language | Option type prevents |
| Data races | Not prevented by the language | Compile-time prevented |
| Integer overflow | Undefined (signed) or wraps (unsigned) | Checked (debug) / defined (release) |

The sandbox (Decision 1) contains a parser bug; memory safety makes one
less likely in the first place. The two are independent layers.

**Why the guest rules most languages out.** The guest has no operating
system (Decision 1), so its language must compile to bare metal, control
memory layout, reach hardware directly and need no runtime:

| Language | `no_std` Support | Notes |
|----------|------------------|-------|
| **Rust** | Native | First-class `#![no_std]`, `core` library |
| C | Native | Requires manual memory safety discipline |
| C++ | With effort | Exceptions, RTTI problematic |
| **Go** | Not with the standard toolchain | Runtime required (GC, scheduler, goroutines) |
| Python | Not possible | Interpreter required |
| Java | Not possible | JVM required |
| Zig | Native | Pre-1.0 (0.17.1, November 2026) |

The Go FAQ ([go.dev/doc/faq](https://go.dev/doc/faq), "Does Go have a
runtime?") says the runtime "is part of every Go program" and "implements
garbage collection, concurrency, stack management, and other critical
features of the Go language". With the standard toolchain, whose `GOOS`
targets are operating systems, that runtime expects an OS beneath it: the
garbage collector needs OS threads and memory management, the goroutine
scheduler needs OS primitives such as futexes and signals, and runtime
initialisation assumes an OS environment. Go could serve for the VMM, but
not for the guest that actually processes disk images.

**Why the VMM is Rust too.** The
[rust-vmm](https://github.com/rust-vmm/community) project provides
virtualization components used by Firecracker (AWS Lambda and Fargate),
crosvm (ChromeOS) and Cloud Hypervisor. The VMM uses `kvm-ioctls`,
`kvm-bindings`, `vm-memory`, `virtio-queue`, `virtio-bindings` and
`vmm-sys-util` (`src/vmm/Cargo.toml`); the guest uses none of them, and
its virtio driver is instar's own. One language for both halves also lets
the two share crates, such as `crates/guest-protocol`.

**Why not a garbage-collected language.** Rust compiles to native code
with no garbage collector, so a conversion of a 100 GB image has no
collection pauses in its I/O path; abstractions such as iterator chains
compile away rather than costing at run time.

**The alternatives considered:**

- **C:** mature, bare-metal capable and gives full control, but memory
  safety is left to the programmer, and it has no VMM component
  ecosystem. Rust provides C's capabilities with memory safety.
- **C++:** RAII and zero-overhead abstractions, but bare-metal support
  varies (exceptions and RTTI are problematic there) and memory safety is
  still manual. Rust's ownership model is simpler and safer than RAII.
- **Go:** memory safe, with a good standard library and fast compilation,
  but its runtime needs an OS, its collector pauses I/O, and it has no
  rust-vmm equivalent. Usable for the VMM only.
- **Zig:** optional memory safety, bare-metal capable, good C interop,
  but pre-1.0 (the latest release is 0.17.1, of 2 November 2026, per
  [ziglang.org/download](https://ziglang.org/download/)), with a smaller
  ecosystem and no VMM crate ecosystem.

**The cost:** Rust's bare-metal story needs a nightly toolchain for the
guest (see [building](/components/instar/development/building/#toolchain-pinning)), and
`unsafe` is unavoidable where the guest touches MMIO and the call table;
[security-audits.md](/components/instar/security-audits/) records how that `unsafe`
code is audited.

Further reading: [The Rust Programming Language](https://doc.rust-lang.org/book/),
the [Rust Embedded Book](https://docs.rust-embedded.org/book/), and
[Firecracker](https://firecracker-microvm.github.io/).

---

## Decision 14: Buffered file I/O, not `O_DIRECT` or `mmap`

**The choice:** The VMM serves the guest's virtio-block requests with
ordinary buffered reads and writes through the host page cache
(`backing.rs`).

**Why not `O_DIRECT`?** It was slower. The virtio-block5 prototype offered
it as an option, and sequential copies ran slower with it, because it
bypasses the kernel's read-ahead and its coalescing of small writes.
Converting an image is mostly sequential, so it benefits from both.
`O_DIRECT` suits programs that keep a cache of their own, such as
databases. The result was recorded without its figures, so measure again
before relying on how large the difference is.

**Why not `mmap`?** A mapping needs the file's size up front. Output files
grow as the guest writes them, and growing a mapped file means remapping it,
which is complex and easy to get wrong.

**The cost:** Reads and writes go through the host's page cache, so a large
conversion competes for it with everything else on the machine, and a
timing includes whatever the cache already held. `instar bench` refuses
`-t none`, which would bypass it.

The experiments behind this are in
[How the design was reached](/components/instar/commentary/prototypes/).
