# Testing: the harness and test categories

How the integration test suite is built: the shared helpers in
`tests/base.py`, the test categories, expected-output overrides and
how output is compared. Part of [testing](/components/instar/testing/).

## Shared helpers and subprocess budgets

Helpers shared by more than one test module live on `InstarTestBase`
in `tests/base.py`, not copy-pasted into each class. In particular:

- `_run_tool(argv, cwd)` runs a reference qemu tool (`qemu-img`,
  `qemu-io`) with `cwd` inside a fixture directory and asserts it
  exited 0. It is the helper used to *build* fixtures and to produce
  qemu twins for differential comparison.
- `_require_qemu_img()` skips unless `qemu-img` is installed, and
  `_require_qemu_tools()` skips unless `qemu-io` is there too.
- `sha256(path)` digests a file's full contents.

**Require the narrowest guard the tests actually need.** The two are
not interchangeable, and the difference is not hypothetical: the `deb`
legs of the distro matrix install `qemu-utils`, which carries both
binaries, while the RPM legs install only `qemu-img` and never ask for
`qemu-io` at all (see `tools/test-package-functional.sh`). A class
gated on `_require_qemu_tools()` whose tests never run `qemu-io` is
therefore one packaging decision away from skipping everywhere on
half the matrix — and a skipped test is invisible in a green run.
`TestSnapshotErrorPaths` is the worked example: eighteen of its
nineteen tests only assert that instar refuses an image and leaves it
byte-identical, so the class takes `_require_qemu_img()` and the one
zstd test that needs a `qemu-io` write asks for it itself.

**A capability probe has to be able to succeed.** The same invisible
skip arrives by a second route: a probe that fails on every host,
whatever it supports. `TestZstdBackingChain`'s probe asked qemu-img to
create a qcow2 image on `/dev/null`, which fails on every build
because the result cannot be read back as qcow2, so both its tests
skipped from the day they were written in February 2026 until #813 was
fixed — in CI and locally, with nothing to distinguish that from two
passes. Probe by building the real thing in a temporary directory, and
assert the result carries what the probe claims: a build that accepted
`compression_type=zstd` and recorded zlib would otherwise look
supported, and the comparison that followed would prove nothing about
ZSTD.

What the probe cannot promise is read where it is needed rather than
assumed: `qemu-img map --output=json` only reports a `compressed` key
from 8.2.0 onwards (measured against instar-testdata's per-version
builds; it is absent at 6.0.0 through 8.1.0), while the
`compression_type=zstd` the probe tests has existed since 5.1. So a
map carrying no such key anywhere means the host cannot report
compression, and declares itself the same way a missing tool does; a
map that carries the key and reports nothing compressed is the fixture
having built the wrong thing, and stays an assertion.

An honest probe still skips, and a skip still reads as a pass, so the
probe is also made mandatory where the environment can promise the
tools: `INSTAR_REQUIRE_ZSTD` turns every reason
`TestZstdBackingChain` would skip -- no `qemu-img`, no `qemu-io`, or a
`qemu-img` that does not really produce ZSTD -- into a failure, and
the `integration-core` job sets it because the devcontainer supplies
all three. All three container targets pass the variable into the
container, not only that one, and `check-test-partition.py` asserts
that whichever pull-request job claims `TestZstdBackingChain` is a job
that sets it: a variable that reaches the tests only because of which
selection their module happens to fall in is a requirement waiting to
go quiet, and moving the class would unset it with nothing red. A
base-image bump that dropped ZSTD support would otherwise return both
tests to skipping on every run, which is the state #813 found them in. This is the same bargain `INSTAR_REQUIRE_LIBVHDI`
strikes for the libvhdi oracle, `INSTAR_REQUIRE_LIBYAL` for the
fuzzer's, and `INSTAR_REQUIRE_STRACE` for the latency injection in
`TestSlowHostRead` (below).

`INSTAR_REQUIRE_UNPRIVILEGED` strikes it for the process-limit denial in
`src/crates/confine-probe/tests/denials.rs`: the kernel does not enforce
`RLIMIT_NPROC` against root or a process holding `CAP_SYS_RESOURCE` or
`CAP_SYS_ADMIN`, so a privileged harness skips that test unless the variable
is set.

Every call `confine-probe` attempts is one syscall. The `execve`, `ptrace`,
`kill` and `sendmsg` wrappers are one call each and are used as they are;
`fork` is the exception, made as a raw `clone` through `libc::syscall`. A
wrapper that answers from a cache makes the filter look as though it allowed
a call nobody made, and one that makes a second call first gets the
process killed for that call instead, which reads exactly like the denial
being tested. glibc's `fork` blocks signals around the clone with
`rt_sigprocmask`: the file-source policy carries no such call and the remote
one does, so the probe uses the raw clone to let one binary answer for both. Three of
the calls are also given arguments the kernel refuses, so that an
unconfined control can show the call reaching the kernel without replacing
the process, needing a victim, or needing a socket.

`INSTAR_REQUIRE_LANDLOCK` and `INSTAR_REQUIRE_SECCOMP` strike it for the
fetcher's sandbox. A fetcher is only told to apply a layer the running kernel
provides, so on a kernel with no Landlock, or none that can kill a process for
a seccomp violation, the tests settle for the weaker claim that is owed there:
that a fetcher asked for the layer refuses to run, and that the run carries on
without it and says so. That is a real assertion and it passes, but it is not
the one that shows the policy biting -- a path denied while an inherited
descriptor still reads, a denied syscall ending in `SIGSYS` -- and nothing
would show that the strong one had stopped being run. With either variable
set, the corresponding weak branch is a failure instead of a pass, in the
fetcher's unit and end-to-end tests and in `TestInfoFileUrl`. In
`.github/workflows/functional-tests.yml` both are set by the `build-and-test`
job, which runs the unit tests through `make test-rust`, and by the
`integration-core` job, which runs `TestInfoFileUrl` through
`make test-container-core`; both targets pass them through from the caller's
environment, as does `make test-rust-one`, which is where one of these tests
is usually run by hand. `tools/ci/check-test-partition.py` lists the pairing
in `ENV_REQUIRED_BY`, so whichever job claims that class has to set them. A
runner whose kernel or container profile cannot provide a layer turns those
jobs red rather than quietly testing less.

**A `_run_tool` timeout is a hang guard, not a performance
assertion.** The budget (`QEMU_TOOL_TIMEOUT`, 300s) exists so a wedged
`qemu-img` cannot block a stestr worker forever; it is not a claim
about how long qemu should take. The distro matrix fans several
4-worker suites out onto one self-hosted runner, so ~20 concurrent
qemu processes routinely stretch a five-second operation past a
minute. A tight budget there does not catch a regression — it
converts host contention into a merge queue ejection, which is
exactly what a 60s budget on one `qemu-img commit` did in
[#528](https://github.com/shakenfist/instar/issues/528). Pass a lower
`timeout=` only for a call whose duration is itself under test, and
never to "tighten up" a reference invocation.

This is distinct from the budgets on the `run_instar_*` helpers,
where a timeout *is* a real assertion: instar hanging is a product
bug, and those calls should stay bounded.

Note that the contention this budget exists for cannot be reproduced
by a pull request's own checks: the distro matrix runs only in the
merge queue (and on `workflow_dispatch`), so the first real signal
arrives at enqueue time. If a `_run_tool` `TimeoutExpired` recurs,
diagnose before raising the number. Read the failing leg's per-suite
wall clock and how many stestr workers were live alongside it; a
budget that was ample at ~20 concurrent qemu processes and blows at
~20 again is a contention change worth understanding, not a number
that wants doubling. Raising 300 to 600 reflexively buys one more
round of the same ejection.

**Never make a LUKS image at runtime in a test.** Before it writes a
LUKS header, qemu-img times a key derivation to choose the
iteration count. On some builds, Debian 12's qemu-img 7.2 among them,
that timing reads zero CPU time about one time in three, and the create
fails with `Unable to get accurate CPU usage`. Setting
`encrypt.iter-time` does not help, because the timing runs either way.
A fixture built like this ejected three unrelated pull requests from
the merge queue
([#905](https://github.com/shakenfist/instar/issues/905)). Use the
prebuilt `qcow2-luks` image, `self.get_image('qcow2-luks')`, and skip
when it is missing, as `TestCompareLuksQcow2` does. Copy it into the
temporary directory first if the code under test could write to it.
Opening an existing LUKS image with `--object secret` does no timing
and is fine.

`tools/ci/check-no-runtime-luks-create.sh` enforces this, as a
pre-commit hook and in the `ci-tooling` job. It rejects any
`encrypt.format=luks` or `luksFormat` in a Python or shell file under
`tests/`, whatever the command around it, so a test that only mentions
the option has to be exempted by name in the script, with its reason;
`tests/test_measure.py`, which passes it to `instar measure` to check
the refusal, is the one exemption.

**Never use `tempfile.NamedTemporaryFile` in a test; use `ScratchFile`
from `tests/helpers/scratch.py`.** A failed `convert`, `dd` or `copy`
removes an output file it left empty
([#849](https://github.com/shakenfist/instar/issues/849)), so a test
that expects a refusal can reach the end of its `with` block with the
temporary file already gone. Python 3.12 and later ignore that, but
3.10 and 3.11 raise `FileNotFoundError` from the cleanup and fail the
test. The PR gate runs Python 3.13 and cannot see the difference. Only
the merge queue's Debian 12 and Ubuntu 22.04 legs can, and 25 tests
built like this ejected every queued pull request
([#959](https://github.com/shakenfist/instar/issues/959)).
`ScratchFile` takes the same arguments, apart from Python 3.12's
`delete_on_close`, which it refuses because forwarding it would fail
on 3.10 and 3.11, and it behaves the same on every Python. Do not
assert that a refused run leaves its output in place, or read it
without checking it exists: an absent output is the expected result.

`tools/ci/check-no-named-temporary-file.sh` enforces this, as a
pre-commit hook and in the `ci-tooling` job. It matches the name
anywhere under `tests/`, comments included, because whether instar
writes to a given temporary file is a property of the test that can
change in an edit the `with` statement never sees.
`tests/helpers/scratch.py` itself is the one exemption.

**Never build a path into the repository outside `tests/`.** The suite's
tree is relocatable: `tools/test-package-functional.sh` copies `tests/`
alone to `/tmp/instar-tests` and runs it there against an installed
package, with no repository around it. A test that reaches out of
`tests/` resolves its path against `/tmp` and raises
`FileNotFoundError`. The PR gate cannot see it, because it runs the
suite from the checkout where the path exists; only the seven
`package-matrix` legs can, and two tests reading
`src/crates/vmdk/src/lib.rs` ejected
[#968](https://github.com/shakenfist/instar/pull/968) from the queue
after a green pull request. The `instar-testdata` clone is a sibling of
the repository rather than part of it, and is addressed through
`INSTAR_TESTDATA_PATH`, so it is not covered by this rule.

A check that must read the repository's own source belongs in
`tools/ci` instead, where the whole tree is present and it runs on every
pull request. `tools/ci/check-vmdk-split-pins.py` is the one moved out
for this reason: it compares the split VMDK descriptor literals in the
vmdk crate with `tests/golden/qemu-create-pins.json`, which Rust cannot
read for want of a JSON parser. Its `--no-fixture` form needs only the
checkout and runs in `ci-tooling` and as a pre-commit hook; the full
form also compares the hand-copied 33 GiB descriptor with the committed
fixture, needs a testdata clone, and runs in `integration-core`. A
missing clone fails that check rather than passing it quietly, because
the fixture is the only committed witness past sixteen extents and past
65535 cylinders.

`tools/ci/check-vmdk-sparse-geometry.py` is there for the same reason. It
compares the sparse extent geometry literals in the vmdk crate's
`geometry/tests.rs` with every sparse extent of every version group of
the same pin, and first checks that each pinned extent's recorded header
fields still match the layout derived from its own capacity and grain, so
a qemu that changed the layout fails rather than quietly re-deriving one.
It needs only the checkout. Both guards have a test script beside them
that points them at a deliberately wrong copy, because a guard that
cannot fail is worth less than none.

`tools/ci/check-tests-relocatable.sh` enforces the rule, as a
pre-commit hook and in the `ci-tooling` job. It matches the pathlib
join form against the repository's own top-level directories, read from
git so a new one is covered the day it appears. `tests/base.py` is the
one exemption: `get_instar_binary` falls back to the build tree at
`src/target/release/instar`, and only when `INSTAR_BINARY_PATH` is
unset, which the packaged harness sets to `/usr/bin/instar`.

## Test Categories

### Safe Images (`test_info_safe.py`)

Tests against known-safe disk images. These run `qemu-img` directly and
compare outputs character-for-character.

### Remote inputs (`test_info_http.py`)

`instar info` over `http://` and `https://`, end to end against a server on
the machine running the suite. The server is `tests/helpers/range_server.py`:
it serves one local file by byte range on a loopback port the kernel chooses,
counts every request it answers, records the `If-Range` of each ranged GET,
and can be told to misbehave -- to ignore the range, to change its validator
once the probe has been answered, to offer no validator at all, to stop a
body part-way through or stall in the middle of one, to answer `416`, to send
a `Content-Range` that disagrees with its `Content-Length`, to redirect, to
answer `404` or `403`, and to say nothing until a deadline has passed.
Behaviour can vary per request: a `sequence=` of behaviours is consumed one
per GET, the last entry repeats, and `HEAD` consumes none.
`RangeServer.over_tls` mints a throwaway
CA and a leaf for `127.0.0.1` with `cryptography`, which
`tests/requirements.txt` already declares, so the TLS path needs no `openssl`
binary and no public trust store.

Three things to know before adding a test here.

**Nothing may reach the network, and two tests assert exactly that.** Every
server binds loopback, every certificate is minted into the test's own
temporary directory, and the refusal tests that name an address off this
machine never get as far as a connection -- which they prove by the server
they are pointed at having answered nothing. A test that resolves a public
name is a defect even when it passes: a scheme instar serves resolves the
host it is given, which is why `http` and `https` are not in
`test_info_safe.py`'s `REFUSED_SCHEMES`.

**Two environment variables are not optional.** Every address a server can
bind to on a developer machine or a CI runner is on the address deny list, so
`INSTAR_FETCH_ALLOW_LOOPBACK` is what makes a permitted address exist at all;
it forgives a loopback denial and nothing else.
`INSTAR_FETCH_TRUST_ANCHOR` names one DER certificate, read by the privileged
process and passed to the fetcher over the protocol because the fetcher can
open no path. Both print a line saying they were honoured, so that line is
part of what a test reads on stderr rather than noise to filter out. See
`docs/remote-input.md` for what they mean to a user.

**A remote report differs from a local one in exactly two ways**, and a
comparison that allows more than that is not asserting much: the name, which
is the URL, and the disk-size column, which reads `disk size: unavailable` in
human form and is omitted as `actual-size` from the JSON, matching
`qemu-img`. Nothing else, and no line count, may move.

### Malicious Images (`test_info_malicious.py`)

Tests against images designed to exploit vulnerabilities (e.g., backing file
references to `/etc/passwd`). These use pre-stored expected output files
instead of running `qemu-img`, since running `qemu-img` on malicious images
defeats the security purpose of instar.

### Check Validation Tests (`test_check_formats.py`)

Tests for the `instar check` operation:
- **Format detection**: Verifies check correctly identifies QCOW2, VMDK, VHD formats
- **Per-format refusal**: `TestCheckVdiRefusal`, `TestCheckParallelsRefusal`,
  `TestCheckDmgRefusal`, and `TestCheckQedRefusal` verify `check` refuses each
  read-only-input format with the correct exit code and message
- **Corrupt images**: Tests against deliberately corrupt format headers (VMDK, VHDX, VHD)
- **QCOW2 structural validation**: Uses 4 script-generated corrupt QCOW2 images:
  - Clean baseline (should pass with 0 errors)
  - Overlapping clusters (two L2 entries pointing to same host cluster)
  - Refcount-zero (referenced cluster with refcount=0)
  - Leaked cluster (refcount>0 but no L2 reference)
- **Unsafe quirks mode**: Verifies non-QCOW2 formats are treated as raw with
  `--unsafe-quirks`

Corrupt QCOW2 test images are generated by
`instar-testdata/custom/check-validation/create-corrupt-images.py`, which creates
images with `qemu-img`/`qemu-io` and then surgically corrupts specific QCOW2
structures via binary manipulation.

### Repair Tests (`test_check_repair.py`)

Tests for `instar check --repair`, codifying the empirically verified
behaviour against the corrupt-fixture matrix (each on a tempdir
copy, never the committed fixture):

- **Leaks/all tiers repair to clean**: `leaked` + `--repair=leaks`,
  and `refcount-zero` / `refcount-too-high` / `stale-copied` +
  `--repair=all`, are asserted `qemu-img check`-clean afterward with
  the surviving data patterns still readable via `qemu-io read -P`.
- **Refuse paths stay byte-identical**: `corrupt-bit-set`,
  `snapshot-leak`, and `compressed-leak` are sha256-identical after
  repair, with the snapshot and compressed data intact.
- **Overlapping is a safe partial repair**: the genuine leak is
  reclaimed, the structural overlap remains, no new error classes
  appear, and instar exits 2 with `repair-incomplete`.
- **CLI**: `--repair`+`--chain` rejection, clean-image no-op,
  qcow2-only not-supported on a raw image, and idempotence.
- **Repaired counters** (`TestRepairCounters`): the per-class
  `repaired-leaks` / `repaired-refcounts` / `repaired-corruptions`
  counts reach the host over the `CheckResultMessage` protobuf and
  render in both the JSON and human `--repair` output, and are
  *omitted* on a read-only check so its schema is unchanged.

The structural tests assert post-repair *state* (`qemu-img
check`-clean, data reads, byte-identity) rather than instar's exit
code, since the exit code still reflects the detected corruption
after a clean repair; the repaired-counter output is asserted
separately by `TestRepairCounters` now that those counts travel on
the guest→host wire.

### Compare Tests (`test_compare.py`)

Tests for the `instar compare` operation, cross-validated against `qemu-img
compare`:

**Raw-vs-raw (`TestCompareRawIdentical`, `TestCompareRawDifferent`,
`TestCompareRawSizeMismatch`, `TestCompareRawJson`):**
- **Identical images**: Self-compare and two identical files
- **Different content**: Mismatch at offset 0 and at mid-file offsets
- **Size mismatch**: Non-strict (zeros = identical), non-strict (non-zero =
  differs), and strict mode (always fails on size difference)
- **JSON output**: Validates `identical`, `first-mismatch-offset`,
  `total-bytes-compared`, and `size-mismatch` fields

**QCOW2-vs-raw (`TestCompareQcow2VsRaw`):**
- Identical content across formats (including all-zeros)
- Different content reports correct mismatch offset
- Cross-validated against `qemu-img compare`

**QCOW2-vs-QCOW2 (`TestCompareQcow2VsQcow2`):**
- Identical and different content between two QCOW2 images
- Virtual size mismatch handling
- Cross-validated against `qemu-img compare`

**Compressed QCOW2 (`TestCompareQcow2Compressed`):**
- Compressed QCOW2 vs raw with same content (zlib decompression)
- Compressed vs uncompressed QCOW2 with same content
- Cross-validated against `qemu-img compare`

**Backing chains (`TestCompareBackingChain`):**
- QCOW2 overlay with raw backing file vs flattened raw (identical)
- QCOW2 overlay vs different raw (mismatch detected)
- Deep chain (3-level: top -> mid -> base) vs flattened raw (identical)
- Two different QCOW2 backing chains with same virtual content (identical)
- All scenarios cross-validated against `qemu-img compare`

Test images are created at runtime using `qemu-img create`, `qemu-io write`,
`qemu-img convert -c` (for compressed), and `qemu-img create -b` (for backing
chains), so no external testdata is needed.

**qemu-img cross-validation**: Every scenario verifies byte-for-byte
identical stdout and matching exit codes with `qemu-img compare`.

### Convert Tests (`test_convert.py`)

Tests for the `instar convert` operation (QCOW2 to raw), cross-validated
against `qemu-img convert`. Per-format convert matrices cover VDI
(`TestConvertVdiToRaw`), Parallels (`TestConvertParallelsToRaw`), QCOW1
(`TestConvertQcow1ToRaw`), and DMG (`TestConvertDmgToRaw`) input; QCOW1
also gets a dedicated smoke test module, `tests/test_qcow1_smoke.py`.

**Basic conversion (`TestConvertBasicQcow2ToRaw`):**
- Empty QCOW2 image to raw
- QCOW2 with written data to raw
- Output size matches virtual size
- All cross-validated against `qemu-img convert`

**Compressed QCOW2 (`TestConvertCompressed`):**
- Compressed QCOW2 to raw (zlib decompression)
- Compared against original raw source

**Backing chains (`TestConvertBackingChain`):**
- QCOW2 overlay with raw backing flattened to raw
- Deep chain (3-level: top -> mid -> base) flattened to raw
- Cross-validated against `qemu-img convert`

**Raw passthrough (`TestConvertRawToRaw`):**
- Raw to raw identity conversion

**Error handling (`TestConvertErrors`):**
- Unsupported output format rejected
- Nonexistent input file rejected

**Manifest images (`TestConvertManifestImages`):**
- Converts real-world QCOW2 images from the test manifest
- Cross-validates against `qemu-img convert` output
- Skips images with cluster_size > 64KB (unsupported)
- Skips images whose virtual_size exceeds available temp space

### Resize Tests (`test_resize.py`)

Tests for the `instar resize` operation, structured around six
surfaces totalling 114 tests:

**Schema-drift tripwire
(`TestResizeBaselineMatrix.test_resize_cases_match_baselines`):**
- Walks `instar-testdata/expected-outputs/resize-info-json/<target>/<version>/`
  and asserts the on-disk case set matches the in-test `RESIZE_CASES`
  mirror. Catches drift between this mirror and the testdata
  generator.

**Cross-version baseline matrix (`TestResizeBaselineMatrix`):**
- Per-`(target, case)` factory diffs `instar create → instar resize`
  output against the pinned `qemu-img info` JSON baseline.
- ~22 active cases for qcow2 + raw; ~20 skipped (vmdk/vhd/vhdx where
  qemu rejects, `-no-shrink` rejection cases that surface 6 covers,
  and `KNOWN_RESIZE_DIVERGENCES` carry-forwards).

**Live cross-validation (`TestResizeCrossValidation`):**
- 7 curated qcow2 + raw cases comparing instar end-to-end against
  the system `qemu-img` via `instar info` on both outputs.

**Round-trip check (`TestResizeRoundTripCheck`):**
- `instar create → resize → check` for ~30 non-raw cases.
- Catches resize-emitter regressions that produce files qemu-img
  info accepts but `instar check` flags.

**Internal consistency for vmdk/vpc/vhdx (`TestResizeConsistency`):**
- 14 cases for the formats qemu can't resize, verified via
  `instar info` virtual-size match + `instar check`.

**Targeted error paths (`TestResizeErrorPaths`):**
- 9 fixed tests pinning the host CLI rejection contracts:
  shrink-without-flag for raw + qcow2, subtractive-size without
  --shrink, invalid size strings, --preallocation=metadata on
  raw, --preallocation=falloc + --shrink, --object,
  --image-opts.
- The differencing and fixed VHDX refusals, each on a scratch copy of
  a qemu-written fixture that must come back byte-identical, and a
  qemu-written dynamic VHDX that must still grow.

Wall clock: ~32 s serial / ~10 s with `make test-container`'s
`--concurrency 4`.

### Snapshot Tests (`test_snapshot.py`)

Tests for the `instar snapshot` subcommand (the snapshot work), 94 tests across five families:

- **List matrix (human)**: per baselined image, `TZ=UTC instar
  snapshot -l` byte-equals the host-resolved profile baseline
  from `instar-testdata/expected-outputs/snapshot-list-human/`
  (80 qemu-img versions captured; instar tracks the modern
  ≥9.0 layout); plus the bare-filename-defaults-to-list check.
- **List goldens (JSON)**: `--output=json` byte-equals the
  instar-side self-baselines in `tests/golden/snapshot-list/`,
  plus a structural vmstate cross-check and a QMP-key schema
  test.
- **Mutation round-trips**: create / delete / apply on tempdir
  copies with post-op `qemu-img check` clean, content verified
  via `qemu-img compare`, and structural behaviour on the
  name-collision / duplicate-name / cap-boundary fixtures.
- **Error paths**: qcow2-only enforcement across raw / vmdk /
  vhdx, feature-gate refusals (zstd, dirty bit, external data
  file, LUKS), not-found exit codes, `-U`+mutating refusal,
  `--image-opts` rejection.
- **Empty table**: empty stdout + exit 0; JSON emits `[]`.

The suite is the CI regression net. The **snapshot shell
harnesses** (`tools/snapshot-{create,delete,apply}-{matrix,
refusals}.sh` and `tools/snapshot-cli-parity.sh` — seven
scripts, 241 assertions) are the live differential layer:
byte-identity against the host `qemu-img` from identical
inputs, run with `make snapshot-harnesses` (requires a built
instar and `/dev/kvm`; CI runs it in the functional-tests
workflow's `snapshot-harnesses` job). They overlap by design.

### Adversarial Image Tests (`test_adversarial.py`)

Tests verifying that instar safely handles malicious and malformed images
without crashing, hanging, or consuming excessive resources. Uses the
`run_adversarial()` helper in `base.py` which enforces timeouts (hang
detection), memory limits via `RLIMIT_AS` (resource exhaustion), and signal
checks (crash detection).

**CVE-adjacent attacks:**
- **Compression bombs**: Zlib and ZSTD compressed QCOW2 images with extreme
  expansion ratios. Verifies decompression buffer bounds are enforced and
  output files stay small.
- **Circular backing chains**: 2-level cycle (A→B→A), 3-level cycle
  (A→B→C→A), and self-referencing (A→A). Verifies chain discovery detects
  the cycle and rejects it.
- **Deep backing chains**: Chains at 16 levels (device limit) and 17 levels
  (exceeds limit). Verifies depth enforcement and correct rejection.
- **Integer overflow**: L1 table size near u32::MAX, L1 size = 0, cluster_bits
  below minimum (8) and above maximum (22). Verifies checked arithmetic
  prevents undefined behavior.

**Boundary value cases:**
- **Refcount order edges**: refcount_order = 7 (128-bit, invalid) and 255
  (extreme value). Verifies clamping or rejection.
- **Oversized virtual size**: 1 petabyte and u64::MAX virtual sizes. Verifies
  info reports the size and check doesn't allocate based on virtual size alone.
- **VMDK grain size**: Zero and huge (2^63) grain sizes. Verifies checked_mul
  prevents division by zero and overflow.
- **VHDX conflicting headers**: Dual headers with different sequence numbers
  and valid CRC-32C checksums.
- **BAT beyond EOF**: VHD and VHDX images with BAT entries pointing past end
  of file. Verifies I/O error handling.

**Parent-locator attacks:**
- **Hostile parent references**: Six differencing VHDs in
  `custom/audit/vhd-diff-locator-*.vhd`, each structurally valid with correct
  footer and header checksums, a real BAT and real allocated blocks, and
  hostile only in the path string its parent unicode name and locator entries
  carry. `-etc-passwd` (absolute `/etc/passwd`) and `-dotdot`
  (`../../../etc/passwd`) verify a reader never opens or resolves the path,
  and never walks a relative one out of the child's directory. `-unc`
  (`\\attacker\share\probe`) and `-url`
  (`http://attacker.example/probe`) verify it never turns a locator into a
  network fetch. `-overlong` fills the whole 512-byte name field with no NUL
  terminator, verifying the reader stops at the field boundary instead of
  scanning past it. `-conflicting` populates all eight locator entries with
  mutually disagreeing parents, verifying the reader selects by platform code
  or refuses the table rather than silently picking one.

**Format confusion:**
- **Polyglot files**: QCOW2 magic header with VMDK descriptor body, and
  QCOW2 magic with ELF binary content. Verifies format detection works
  (magic wins) and structural validation catches inconsistencies.
- **Truncated headers**: QCOW2 v2 header cut at 32 bytes, VMDK with only 8
  bytes (magic + version), VHD footer at 48 bytes. Verifies all operations
  fail gracefully with no crash.
- **VMDK descriptor attacks**: Null bytes in descriptor, multiple extent
  declarations, and inflated 1MB descriptor size claim. Verifies parser
  handles adversarial text safely.

Test images are generated by scripts in `instar-testdata/scripts/` (the private
testdata repository). Scripts that generate adversarial or CVE-reproducer images
belong in `instar-testdata`, not in the public `instar` repository, with one
exception: `create-vhd-testdata.sh` also writes the six parent-locator fixtures
above, because they are differencing children of the chains that same script
generates and splitting them across two repositories would split one structure
pin across two. See [Test Image Generation](/components/instar/testing/test-images/#test-image-generation) for the full
list of generators and where each writes. Any further exception needs the same
justification: the adversarial images share a generator with non-adversarial
ones that must stay byte-identical to them.

All generated images live in `instar-testdata/custom/audit/`.

### Security Tests (`test_security.py`)

Tests verifying instar's security properties:
- Backing file references are detected but not followed
- External data file references are reported but not read
- VMDK descriptor extent paths are not accessed

### Slow Host Read Tests (`test_slow_host_read.py`)

A guest operation reads every byte through the host, and waits on the
host while it does. A read that takes seconds -- a loaded runner, a
network filesystem, a backing store that is not a local disk -- must
therefore make an operation slow and not make it fail. The test
injects a three second delay into one host read with
`strace -e inject=read:delay_enter=...:when=N` and requires the
conversion to exit 0 with bytes identical to an undelayed run.

Three things about it are worth knowing before changing it.

**The injection index is derived, never hardcoded.** `when=N` counts
a syscall's invocations *per thread*, so the number names a different
read as soon as anything changes how many reads the VMM does before
the guest starts. The test traces the very conversion it is about to
run, finds the thread servicing the virtio queue (the one reading an
order of magnitude more than anything else in the process, because it
reads once per guest request), and picks a data read in the middle of
that thread's sequence, past the read count of every other thread so
that no other thread can reach the index.

**The test asserts the delay landed.** Everything else it checks
passes just as well with no injection at all: an undelayed conversion
also exits 0 and also produces identical bytes. So it reads strace's
own per-syscall timing (`-T`) back and insists that the read at the
derived index took most of the injected delay, and that it was a data
read rather than a queue notification. An injection that silently
stopped working is the most likely way for this test to rot, and that
assertion is what stops it.

**The capability is probed, not the binary.** strace can be installed
and unable to inject: `-e inject=` and its `delay_enter` are not in
every build old enough to be packaged somewhere, a container that
cannot `ptrace` traces nothing at all, and `yama/ptrace_scope` of 2 or
more refuses an unprivileged tracer. So the probe delays a real
syscall in `/bin/true` and insists on seeing the delay. A host that
fails the probe skips, unless `INSTAR_REQUIRE_STRACE` is set, which
the `integration-core` job does because the devcontainer installs
strace -- dropping the package turns that job red rather than quietly
green.

The probe, and the parser that reads an injection back out of a trace,
live in `tests/strace_injection.py` because the test below shares
them.

**Triaging a red from either test.** Both derive the index from a
baseline run and then inject into a second run, so anything that
changes the read sequence between the two -- scheduling on a loaded
runner, a buffering difference, whether an ioeventfd could be
registered -- moves the read the index names. That is deliberately a
red rather than a skip: the alternative is a test that stops
exercising anything and still passes. It is also why the first thing
to read is *which* assertion failed. A failure from the
injection-landed assertion ("strace was asked to...", "the injected
run read...") is index drift, and re-running is the right response. A
failure from the behavioural assertion -- a delayed conversion that
exited non-zero, or a failed probe read that converted anyway -- is
the defect these tests exist for, and re-running it is not.

### Failed Host Read Tests (`test_luks_probe_read_failure.py`, `test_copy_read_failure.py`)

The siblings of the test above, and the same machinery pointed the
other way: `strace -e inject=read:error=EIO:when=N` fails one host
read instead of delaying it. What it guards is `convert`'s choice
between a LUKS container's two payload shapes, which it makes by
reading the first payload sector and looking for QCOW2 magic. A read
failure there must not read as "no inner format", because the
conversion would then write a decrypted QCOW2 out as a flat payload
and exit 0.

Two differences from the slow-read test matter if you change either.

**The index is derived from an offset, not from a thread's busiest
stretch.** strace is run with `-P` on the image path, so only reads of
the image are traced -- and therefore counted by `when=`, which keeps
instar's own binaries and the eventfd queue notifications out of the
numbering. The test reads the payload offset out of the fixture's own
LUKS v1 header and injects into the first read of that offset, which
is the probe's.

**One read must fail where the next identical read succeeds.** The
flat payload path re-reads the sector the probe read, and treats a
failure there as fatal, so a hard error on every read of that offset
is reported correctly and proves nothing. `when=N` failing exactly one
invocation is what reproduces the transient failure the defect needed.

`test_copy_read_failure.py` points the same injection at `copy`, whose
defect was the whole verdict rather than one decision inside it: the
host inferred success from the guest reaching HLT, which every failure
path also reaches, so a failed read gave exit 0 and an output file
holding only the sectors written before it. It needs no fixture -- the
input is generated, since nothing about the test depends on a format --
and it fails a read in the middle of the copy rather than the first
one, so the half-written file the defect leaves behind is part of what
is asserted. Its index is derived the same way, from a trace of the
very copy it is about to inject into.

`test_failed_output_file.py` is the one of these that injects into
`write` rather than `read`, because which write fails is what selects
the behaviour under test: the first write failing leaves the output
empty and the second leaves one sector in it, which are the two halves
of the rule about what a failed run leaves on disk. It needs no index
derivation for that reason, and asserts instead that exactly one write
was injected -- an uninjected run writes the whole output and exits 0,
so without that assertion the test would be measuring a successful run.

## Test modules

Every `tests/test_*.py` module, and every `tests/test_*/test_*.py` module
inside a package, one line each. The list is complete, and
`tools/ci/check-test-modules.py` fails when it and `tests/` disagree, so a
new module is added here in the same change. It also fails on a package laid
out so that its tests would be skipped or run twice.

- `tests/test_adversarial.py` - Adversarial image tests: compression bombs, circular
  backing chains, deep chains, integer overflow triggers, refcount order edges,
  oversized virtual sizes, VMDK grain size boundaries, VHDX conflicting dual
  headers, VHD/VHDX BAT beyond EOF, polyglot files (QCOW2+VMDK, QCOW2+ELF),
  truncated headers (QCOW2, VMDK, VHD), VMDK descriptor attacks (null bytes,
  multi-extent, huge size). Uses `run_adversarial()` helper with timeout/memory/
  signal enforcement.
- `tests/test_amend.py` - Live differential suite for `instar amend`: each
  `AMEND_CASES` entry is amended by instar and by `qemu-img amend` on copies
  of one image, and the two must agree under `qemu-img info`, pass `qemu-img
  check` and keep the guest data
- `tests/test_bench.py` - Integration tests for the `instar bench`
  subcommand (62 tests): read/write request scheduling, host-side
  validation matrix, the qcow2 write-envelope gates, `--output json`
  schema validation, human-output byte-parity with `qemu-img bench`,
  and the `KNOWN_BENCH_DIVERGENCES` registry.
- `tests/test_bitmap.py` - Live differential suite for `instar bitmap`: the
  same bitmap actions from `BITMAP_CASES` are applied by instar and by
  `qemu-img bitmap`, and the two images must pass `qemu-img check` and carry
  equivalent `bitmaps` arrays
- `tests/test_check_chain.py` - `check --chain` backing chain validation
- `tests/test_check_formats.py` - Tests for check operation
  (format detection, corruption, validation, incompatible
  feature bits, ZSTD compression, extended L2 entries, ZSTD
  + backing chains, extended L2 + compressed clusters,
  refcount widths 1-64 bit, compressed cluster leak
  detection, large cluster sizes 256K-2MB, VMDK GD/GT
  validation with overlap/compressed grain marker/RGD checks,
  VHD fragmentation/version/feature/fixed size validation,
  VHDX file identifier/region table cross-check/fragmentation,
  QCOW2 snapshot detection, TestExtendedL2Subclusters for
  partial subcluster allocation with Normal/Zero/Unallocated
  states)
- `tests/test_check_report.py` - `check`'s report against `qemu-img check`'s:
  the allocation figures and line of images generated with qemu-img,
  compared figure by figure with qemu's, and which lines and keys a
  report carries for qcow2, VMDK and VHDX. `TestCheckBaselineSource`
  holds every image to its stored `check-human` and `check-json`
  baseline from instar-testdata; `KNOWN_CHECK_DIVERGENCES` names the
  images a tracked issue excludes, and an entry should go when its issue
  closes
- `tests/test_check_vmdk_split.py` - `check` and `resize` against a damaged
  `twoGbMaxExtent` VMDK, one extent at a time: damage `qemu-img` refuses at
  open exits 1 before the guest runs, damage found by the grain walk exits 2,
  images `qemu-img` accepts stay exit 0, a sound image agrees with six pinned
  `qemu-img check` builds, and `resize` refuses a descriptor with an
  explanation while `monolithicSparse` still resizes
- `tests/test_check_repair.py` - Tests for `check --repair`
  (leaks/all tiers repair the corrupt-fixture matrix to
  `qemu-img check`-clean with guest data preserved; the
  snapshot/compression/corrupt-bit refuse paths stay
  byte-identical; the overlapping case is a safe partial repair;
  plus `--repair`+`--chain` rejection, clean-image no-op,
  qcow2-only handling, and idempotence)
- `tests/test_commit.py` - Integration tests for `instar commit`: host CLI
  rejection contracts, the backing-path allowlist, success paths and qemu
  parity
- `tests/test_compare.py` - Tests for compare operation
  (raw-vs-raw, QCOW2-vs-raw, QCOW2-vs-QCOW2, compressed
  QCOW2, backing chains, LUKS-in-QCOW2 decryption)
- `tests/test_compare_mismatch_offset.py` - A difference is reported at the
  start of the 512-byte sector it falls in, in the common region and past a
  shorter image alike, measured against qemu-img rather than asserted from
  the rule
- `tests/test_convert/test_backing.py` - Convert from a backing chain
  (zero-flagged clusters included) to raw, flattening a chain to
  standalone QCOW2, and snapshot extraction by name or ID
- `tests/test_convert/test_basic.py` - Basic convert: QCOW2 (compressed
  included) to raw, raw-to-raw passthrough, raw to QCOW2, round trips and
  QCOW2 re-encoding, errors, the source's virtual size carried to the
  output, the same output at every guest memory size, and the refusal of
  detect-only input formats
- `tests/test_convert/test_luks.py` - Encrypted convert: encrypted QCOW2
  decryption, LUKS-in-QCOW2 decryption, native LUKS v1/v2 decryption, LUKS
  v2 with Argon2id KDF and `--max-guest-memory`, LUKS-wrapping-QCOW2
  conversion, and LUKS-encrypted output with `--luks-encrypt-passphrase`
- `tests/test_convert/test_manifest.py` - Manifest-driven
  cross-validation against qemu-img: QCOW2 images to raw, and raw and
  QCOW2 images to QCOW2, including compressed output
- `tests/test_convert/test_no_create.py` - `convert -n` into an existing
  target (what is kept, and which targets are refused), and structured
  output to a character device
- `tests/test_convert/test_qcow2_output.py` - QCOW2 output: `check` and
  qemu-img reading it, compressed output with `-c` flag, large cluster
  sizes up to 2MB (as input too), and extended L2 output with
  `--extended-l2`, its sparse subcluster bitmaps and narrow reads
- `tests/test_convert/test_read_only_inputs.py` - Convert from the
  read-only input formats: Parallels, QCOW1, VDI and DMG to raw against
  qemu-img, to qcow2 and VPC, and in backing chains
- `tests/test_convert/test_vhd.py` - VHD convert: VHD to raw, `compare`
  of VHD images against raw, VHD output and `check` on it, the
  VHD-to-QCOW2-to-raw round trip, and output block sizes
- `tests/test_convert/test_vhdx.py` - VHDX convert: VHDX to raw,
  `compare` of VHDX images against raw, dynamic and `--subformat fixed`
  output and `check` on it, output structure against qemu-img's, block
  sizes, and the 64 TiB output limit (`dd` included)
- `tests/test_convert/test_vmdk.py` - VMDK convert: sparse,
  streamOptimized and flat VMDK to raw (backing chains and multi-extent
  included), `compare` of VMDK images against raw, VMDK output and `check`
  on it, the VMDK-to-QCOW2-to-raw round trip, and output grain sizes
- `tests/test_convert_split_sparse.py` - Split VMDK images read byte for
  byte through the guest, which `info` on a descriptor cannot show: split
  sparse, a stored split-flat fixture, and a generated multi-gigabyte
  split-flat image as sources
- `tests/test_convert_vmdk_luks_refusal.py` - A LUKS input is refused for
  monolithicFlat and both split subformats, leaving no file behind
- `tests/test_convert_vmdk_split_flat.py` - `convert -O vmdk --subformat
  twoGbMaxExtentFlat` against qemu-img's own output
- `tests/test_convert_vmdk_split_sparse.py` - `convert -O vmdk --subformat
  twoGbMaxExtentSparse` against qemu-img's own output
- `tests/test_copy_read_failure.py` - A failed read of the input must
  fail `copy` rather than give exit 0 and a short output file
  (`strace -e inject=read:error=EIO`); see "Failed Host Read Tests"
  above
- `tests/test_cow_cross_version.py` - Copy-on-write parity for qcow2 writes
  into snapshot-shared clusters, across the pinned qemu-img builds in
  instar-testdata
- `tests/test_create.py` - Integration tests for `instar create`: smoke
  tests per target format, `-o` options, backing files, preallocation, and
  the `CREATE_CASES` matrix against cross-version `qemu-img info` baselines
- `tests/test_create_vmdk_split_flat.py` - `create -f vmdk -o
  subformat=twoGbMaxExtentFlat` against qemu-img's own committed output
- `tests/test_create_vmdk_split_sparse.py` - `create -f vmdk -o
  subformat=twoGbMaxExtentSparse` against qemu-img's own committed output
- `tests/test_dd.py` - Integration tests for `instar dd`: whole-image
  copies, a raw source's default window, and an output-window matrix
  byte-identical with `qemu-img dd`
- `tests/test_dd_baselines.py` - Cross-version baseline tests for `instar
  dd`, one per `DD_CASES` entry
- `tests/test_differencing/test_composition.py` - Reading a differencing VHD
  or VHDX chain: composition by the operations that read through the guest
  chain walker, and `info`, which only reports the parent
- `tests/test_differencing/test_in_place.py` - `rebase` and `commit` over
  backing chains that hold a differencing VHD or VHDX
- `tests/test_differencing/test_malformed.py` - Hostile parent locators and
  malformed VHD and VHDX images
- `tests/test_differencing/test_oracle.py` - The libvhdi oracle cross-check of
  differencing chains and of the children instar creates (see
  [differencing oracles](/components/instar/testing/differencing/))
- `tests/test_differencing/test_refusal.py` - Differencing VHD and VHDX images
  that are not composed: refusals, an absent parent, and the negative controls
- `tests/test_differencing_parent_format.py` - A differencing parent that
  resolved but is the wrong format (issue #608)
- `tests/test_failed_output_file.py` - A failed run must remove an
  output file it left empty and keep one holding bytes
  (`strace -e inject=write:error=ENOSPC`); see "Failed Host Read Tests"
  above
- `tests/test_helpers.py` - Unit tests for the pure-Python helpers in
  `tests/helpers/`, which touch neither the binary nor the test data
- `tests/test_http_faults.py` - A remote read that fails partway through
  rather than at its start, driven by the behaviour sequence
  `tests/helpers/range_server.py` consumes one entry per request: a
  416, a `Content-Range` that contradicts itself, a stall mid-body, and
  `compare` naming the side and the virtual offset of the read that
  failed
- `tests/test_http_one_object.py` - A remote `convert` against a server that
  answers its first connection with one object and every later one with a
  different object, which either reports the first whole or fails naming
  the change
- `tests/test_http_spool.py` - A remote `convert`, `info` and `check` of a
  server that cannot serve byte ranges, read once into a copy with
  `--spool DIRECTORY`: the output matches a local conversion of the same
  bytes, the refusal without the flag names it, an object over the size
  limit and one with no `Content-Length` are refused by name, and the
  directory is listed to prove no copy outlives a success, a refusal or a
  transfer that fails part-way through
- `tests/test_image_lock.py` - mutating subcommands refuse an image another
  process holds an OFD lock on (`Failed to get "write" lock`) and leave its
  bytes alone; the locks are taken by the test process, not by a VM
- `tests/test_input_gate.py` - `info` refuses a FIFO or socket named as its
  input instead of waiting on it (#1173), while a symlinked argument still
  opens; `TestWalkedReferenceType` pins a backing reference naming a FIFO
  being refused from the opened descriptor rather than waited on, and
  `TestRelativeBackingReferenceType` pins the same for a relative `rebase -b`,
  which the gate resolves beside the image. Each hang is asserted by the
  subprocess timeout
- `tests/test_info_chain_sizes.py` - `info --chain` reports a VMDK
  descriptor's allocation as the whole image's, as qemu-img does
- `tests/test_info_http.py` - `info` over `http://` and `https://`, with the
  misbehaving-server harness in `tests/helpers/range_server.py`
- `tests/test_info_malicious.py` - Tests against malicious images using expected overrides
- `tests/test_info_safe.py` - Tests against known-safe images
- `tests/test_info_split_sparse.py` - `instar info` reads split-sparse VMDK
  images and reports the virtual size they declare
- `tests/test_info_v2_extensions.py` - `instar info` reads a qcow2 v2
  header's extensions, as qemu-img does (#987)
- `tests/test_info_vmdk_parent.py` - `instar info` reports a VMDK
  descriptor's `parentFileNameHint` as the image's backing file, in both
  subformats, which is what lets `commit` find a parent without `-b`
  (#1007)
- `tests/test_luks_payload_size.py` - A LUKS container's payload size comes
  from the file's length, not the device's padded capacity, at any
  `--sector-size`; truncates a stored fixture rather than creating a
  container, which costs four seconds of PBKDF
- `tests/test_luks_probe_read_failure.py` - A failed read of the
  first payload sector must fail the conversion rather than read as
  "no inner format" (`strace -e inject=read:error=EIO`); see "Failed
  Host Read Tests" above
- `tests/test_map.py` - Integration tests for `instar map` against the
  cross-version `qemu-img map` baseline matrix
- `tests/test_measure.py` - Integration tests for `instar measure`: `--size`
  mode, `-o` options, the cross-version baseline matrix, registered
  divergences (`KNOWN_SOURCE_SCANNER_DIVERGENCES`) and a convert round trip
- `tests/test_measure_vmdk_split.py` - `measure -O vmdk` for the two
  `twoGbMaxExtent` subformats against what `create` and `convert` actually
  write, there being no `qemu-img measure` answer for VMDK at any version:
  the predicted extent bytes exactly, the total as an upper bound, and the
  overshoot as the descriptor bound less the descriptor written
- `tests/test_oslo_crossval.py` - Cross-validation against oslo.utils
  format_inspector (format detection, safety checks, virtual size).
  Skips if oslo.utils is not installed.
- `tests/test_output_durability.py` - A finished image with metadata in
  it must be on disk and not only in page cache, counted as flush
  syscalls under `strace -e trace=fsync,fdatasync,sync_file_range`; a
  raw target must still issue none, which is qemu-img parity. A flush
  that *fails* must be reported, with `convert` keeping the finished
  image and `create` removing one it made and keeping one it found
  (`strace -e inject=fsync:error=EIO`). See "Durability of a finished
  output" and "A flush that fails" in `quirks/output.md`
- `tests/test_qcow1_smoke.py` - Smoke pins for QCOW1 read support, on images
  created locally with the host `qemu-img`
- `tests/test_qcow2_subclusters.py` - Differential tests for qcow2
  subcluster classification, one test per operation and fixture
- `tests/test_qemu_create_pins.py` - Checks `golden/qemu-create-pins.json`
  against the real qemu-img builds it was recorded from
- `tests/test_rebase.py` - Integration tests for `instar rebase`: host CLI
  rejection contracts, success paths, qemu parity and the overlay shapes
  safe mode can write into
- `tests/test_rebase_chain_formats.py` - `instar rebase` over chains that
  are not all qcow2
- `tests/test_remote_progress.py` - A remote input's progress display:
  drawn only when stderr is a terminal, sent to the debug log otherwise
- `tests/test_remote_redaction.py` - Failure messages name a remote input's
  URL with its query string, which can carry a credential, redacted
- `tests/test_resize.py` - Integration tests for `instar resize`: the
  `RESIZE_CASES` matrix against cross-version baselines, and the host CLI
  rejection contracts
- `tests/test_scope_http.py` - Which operations accept an `http://` input
  and which refuse a URL before connecting
- `tests/test_security.py` - Security feature detection tests (backing files,
  external data files, VMDK descriptors, raw format validation, backing chain
  security) and CVE reproduction tests (CVE-2024-32498 external data file,
  CVE-2015-5163 backing file traversal, CVE-2022-47951 VMDK descriptor,
  CVE-2015-5162 resource exhaustion, CVE-2014-0223 L1 integer overflow,
  CVE-2024-4467 json:{} format confusion). 19 CVE tests verify all 6 CVEs
  are mitigated.
- `tests/test_slow_host_read.py` - A host read delayed by three
  seconds must make a conversion slow and not make it fail
  (`strace -e inject=read:delay_enter=`); see "Slow Host Read Tests"
  above
- `tests/test_snapshot.py` - Integration tests for the `instar snapshot`
  subcommand: 12-image list matrix vs cross-version baselines,
  12 JSON golden comparisons with structural cross-check, mutation
  round-trips (create/delete/apply) with `qemu-img check` post-op
  assertions, error paths and qcow2-only enforcement, empty-table
  behaviour. JSON goldens in `tests/golden/snapshot-list/`.
- `tests/test_version_detection.py` - Detection of the installed qemu-img
  version and the output profile it selects
- `tests/test_vhd_footer_rounding.py` - A fixed VHD is found by its footer at
  any file length and any `--sector-size`, built from qemu-img's own
  CHS-rounded images rather than a fixture, which pins one length
- `tests/test_vhdx_fixed_fixtures.py` - What qemu's fixed VHDX fixtures
  contain, and what instar reads from them
- `tests/test_vhdx_structure.py` - Checks the structural VHDX parser in
  `tests/helpers/vhdx_structure.py` against qemu-img, never against instar
- `tests/test_vmdk_descriptor_refusal.py` - `map` and `measure` refuse a
  descriptor-driven VMDK source host-side and point at `qemu-img`, against the
  stored qemu-img-written split fixtures; pins what
  `TestMapBaselineSource` discards under its non-zero-exit skip
- `tests/test_vmdk_exact_capacity.py` - A VMDK records the size asked for,
  not the next grain, in both its header and its descriptor's extent line,
  and data in the final partial grain round-trips through both tools
- `tests/test_vmdk_parent_read.py` - A monolithicSparse VMDK overlay read
  through the parent its descriptor records: `convert`, `dd` and `compare`
  against qemu-img on a chain whose three seeded windows each catch a
  different way of getting composition wrong, plus what `info --chain` and
  single-image `info` do when the recorded parent is gone
- `tests/test_vmdk_split.py` - Unit tests for the split-flat VMDK generator
  in `tests/helpers/vmdk_split.py`, which needs a pinned qemu-img build
- `tests/test_vmdk_structure.py` - Checks the structural VMDK parser in
  `tests/helpers/vmdk_structure.py` against qemu-img, never against instar,
  and `check_consistency`, which reports where one image disagrees with
  itself, one test per rule
- `tests/test_zero_length_source.py` - `check`, `convert` and `dd` given
  a source with no bytes, compared with qemu-img

Supporting files:

- `tests/manifest.json` - Defines test images and their safety levels
- `tests/strace_injection.py` - The shared syscall-injection rig: the
  capability probe the modules above use, and the read-line
  parsers (`_READ_LINE`, `_busiest_thread`) the read-injecting modules
  build on. Each module derives its own injection index and checks its
  own injection landed, because each aims at a different syscall or a
  different read
- `tests/expected_outputs/` - Expected output files for malicious images

## Expected Output Overrides

For malicious images where running `qemu-img` would be dangerous, store the
expected output in `tests/expected_outputs/`:

```
tests/expected_outputs/
└── qcow2_backing_etc_passwd.txt
```

Reference this file in the manifest:

```json
{
    "id": "qcow2-backing-passwd",
    "expected_override": "expected_outputs/qcow2_backing_etc_passwd.txt"
}
```

## Output Comparison

The test suite performs exact string comparison. On failure, it shows:

- Unified diff with whitespace made visible
- `␣` for trailing spaces
- `→` for tabs
- `↵` for trailing newlines
- Raw repr() of both outputs for debugging

Before comparing, the harness normalises the fields that legitimately
vary between runs rather than between qemu versions:

- **Disk size / actual-size** is substituted from the live filesystem
  (`st_blocks * 512`, `helpers/comparators.get_disk_size`), because it
  reflects the current file's allocation, not a format decision. instar
  computes it the same way, so it always matches. An image that is more
  than one file -- a VMDK descriptor with separate extents -- is the sum
  over the descriptor and every extent, which is what qemu-img reports,
  and that sum is all or nothing: if the output names several files and
  only some of them resolve, the comparison is refused naming the
  unresolved paths rather than summing the subset that happened to stat.
  A short sum reads exactly like a correct one, and the test then fails
  on a size difference pointing at the allocation logic instead of at
  the missing path -- usually a relative filename, an un-substituted
  `$TESTDATA_ROOT`, or an LFS pointer that was never fetched. The
  concatenated human output of `info --chain` is split per image first,
  so one image's total is never summed over the chain and no image
  inherits its neighbour's child-node path.
- **vmdk `cid`/`parent-cid`, the dirty flag, and vhdx log-size** are
  stripped by `assert_info_equivalent` — a vmdk content-ID is a random
  nonce written at creation, not a stable output.

This matters for the version matrix: two adjacent baseline profiles
often differ *only* in these normalised fields (see [the version matrix](/components/instar/testing/qemu-versions/#qemu-img-version-profiles-and-the-distro-matrix)), so a profile
mismatch is invisible to the assertions until a genuinely version-gated
field changes.
