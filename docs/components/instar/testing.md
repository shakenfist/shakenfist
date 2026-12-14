# Integration Test Suite

The instar project includes a Python-based integration test suite that runs
instar's subcommands and qemu-img's against the same images and compares the
results. Every subcommand that mirrors qemu-img has tests in `tests/`, and
`instar check` is also validated against deliberately corrupt images. Since
instar aims to be a drop-in replacement, any difference in output that is not
a documented quirk ([quirks.md](/components/instar/quirks/)) is considered a bug.

## Architecture

The test suite uses:

- **testtools** - Extended unittest framework with better assertions
- **testscenarios** - Parameterized test scenarios
- **stestr** - Parallel test runner with result storage

Tests compare instar output against either:
1. Live `qemu-img` output (for safe images - info, compare, convert)
2. Stored expected output files (for malicious images)

### Shared helpers and subprocess budgets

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
environment, and `tools/ci/check-test-partition.py` lists the pairing in
`ENV_REQUIRED_BY`, so whichever job claims that class has to set them. A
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
body part-way through, to redirect, to answer `404` or `403`, and to say
nothing until a deadline has passed. `RangeServer.over_tls` mints a throwaway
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
pin across two. See [Test Image Generation](#test-image-generation) for the full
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

## Running Tests

### Make Targets

```bash
# Create Python virtual environment (first time only). The venv sees
# system site-packages so the libvhdi oracle (python3-libvhdi) is
# importable; an older isolated venv is deleted and rebuilt from
# tests/requirements.txt, so anything installed into it by hand is lost.
make test-venv

# Run safe tests (default, suitable for development)
make test

# Run CI-suitable tests
make test-ci

# Run all tests including malicious images (explicit opt-in)
make test-malicious

# Run with verbose output (useful for debugging diffs)
make test-report

# Clean test artifacts
make clean-tests
```

Each of these that runs the Python suite runs four stestr workers, from
`STESTR_CONCURRENCY` in the `Makefile`; `make test-report` is the
exception and runs serially. (`make test` is the Rust unit tests and
then the Python suite, so the cap applies to its second half.) Four
rather than one per core
because each worker forks an `instar` and a `qemu-img` of its own, both
working on multi-GB images: a run at stestr's default of one worker per
core took a sixteen-core host to a load average of 69 and an IO
pressure of 68%, which made the machine unusable for anything else
sharing its disk. The containerised targets had the same four
hardcoded; they read `STESTR_CONCURRENCY` too, so the override below
reaches every target that runs the suite rather than the host-side ones
alone. Raise it on a machine with room:

```bash
make test-integration STESTR_CONCURRENCY=8
```

The temporaries still go to `TMPDIR`, which is usually `/tmp`; on a
host whose root filesystem is short of space or shared with anything
else that matters, point it elsewhere.

### Direct stestr Usage

```bash
cd tests
source .venv/bin/activate

# Run all tests. Note the concurrency: by hand there is no Makefile to
# supply it, and the default is one worker per core, which is what made
# a sixteen-core host unusable.
stestr run --concurrency 4

# Run specific test module
stestr run --concurrency 4 test_info_safe

# Run with verbose output
stestr run --serial -- --verbose

# List available tests
stestr list
```

### Running against an installed package (distro matrix)

The make targets above run the suite against the in-tree build
(`src/target/release/instar`). The distro-matrix CI instead runs it
against the **installed `.deb`/`.rpm`**, inside a target-distro
container, using that distro's own `qemu-img` as the differential
oracle. `tools/test-package-functional.sh` is the per-distro runner:

```bash
# Full suite, against the .deb installed on Debian 12 (qemu-img 7.2.x)
tools/test-package-functional.sh src/target/debian/instar_*.deb debian:12

# Fast subset, against the .rpm installed on Rocky 9 (proves the dnf path)
tools/test-package-functional.sh --smoke \
    src/target/generate-rpm/instar-*.rpm rockylinux:9

# Dial concurrency down when several matrix containers share one KVM host
tools/test-package-functional.sh --concurrency 2 \
    src/target/debian/instar_*.deb ubuntu:22.04

# Replay one failure on one distro without paying for the whole suite
tools/test-package-functional.sh --select 'test_convert\.' \
    src/target/debian/instar_*.deb debian:13
```

To reproduce a **CI matrix entry** exactly as the merge queue runs it —
same package resolution, same summary line — use the wrapper CI calls
rather than the runner directly:

```bash
make package
PACKAGE_DIR=src/target/debian \
TESTDATA_PATH=../instar-testdata \
MATRIX_SELECT='test_map\.' \
    tools/ci/run-matrix-entry.sh 'Debian 12' debian:12 deb
```

`MATRIX_SELECT` exists for exactly this and is never set in CI: it
makes the run partial, and a partial run must not be able to report as
a green matrix entry. The wrapper prints a warning whenever it is set.

**The wrapper call above still reproduces a merge-queue entry exactly
— what it runs by default does not.** The matrix suite is now split in
two, and `run-matrix-entry.sh` reads `MATRIX_SET` to pick which half:
`queue` (the default, and what the command above runs — this is the
half that gates a merge), `nightly` (the six heavy VHD conversion
tests that do not), or `all` (the whole suite, both halves together,
which is what every matrix entry ran before the split). To reproduce
the nightly's selection on one distro instead:

```bash
PACKAGE_DIR=src/target/debian \
TESTDATA_PATH=../instar-testdata \
MATRIX_SET=nightly \
    tools/ci/run-matrix-entry.sh 'Debian 12' debian:12 deb
```

The nightly itself runs in its own workflow,
`.github/workflows/nightly-matrix.yml`, once a night across all seven
distros, plus one further Debian-13-only leg that runs the whole suite
(`MATRIX_SET=all`) to measure `tests/stestr-timing.txt`, since no other
job executes the whole suite in one stestr repository any more; a second
job with no tests in it publishes the refresh. See
"CI job layout and the partition guard" below for the two Makefile
targets that define the split and the guard that keeps the queue and
nightly selections exact complements of what a matrix entry used to
run.

Measured before this split: per-distro matrix-leg suite medians ranged
30 to 38 minutes, and every distro's own maximum exceeded the
*slowest* distro's median -- host contention moved a leg's duration
more than the distro did. That is the baseline a later reader should
compare this split's own measurement against, to check whether the
spread is still this narrow; a fresh measurement is being taken on
#543 and is not included here.

**Classify before you attribute.** Running two matrix containers at
once — or any other heavy job on the host — starves the suite, and the
resulting failures do not look like resource problems. Nine such
failures appeared across the 2026-08-09 matrix inventory and **every
one passed on an idle host**. A failure counts as a divergence only
once it reproduces with the host otherwise quiet; `--select` gives
you that replay cheaply. Same discipline as the differential-fuzzing
spurious-divergence rule.

The signature that cluster used to carry is gone, and the history
matters when reading an old log. Large `test_convert` re-encodes
failed under load with `Error: "convert operation failed"`, aborting
early (~26s) rather than timing out at the ~110s they need when
passing, and from `compare` a read error (before #807,
`Content mismatch at offset 0!`) that read as data corruption. Both
came from the guest giving up on a host read it had waited a fixed
number of spin iterations for — about 1.3 s on a modern host, which
a loaded runner reaches with nothing wrong. The guest now waits for
the host however long it takes, so contention alone no longer
produces either message. In a current tree they mean something else:
`<op> operation failed` — `convert operation failed`,
`dd operation failed` — is a guest failure the host captured no
reason for, a genuine I/O error names the image and the offset it
stopped at, and a guest that faulted names the CPU exception and the
address it faulted at. Treat any of them as a real defect rather than
replaying it for load.

The design is **tests from the source tree, binary from the package**:
the whole `tests/` tree is copied into the container and driven by
`stestr`, while the harness is pointed at the installed
`/usr/bin/instar` via `INSTAR_BINARY_PATH` (so the packaged binary and
its packaged guest binaries under `/usr/lib/instar/` are what runs).
The container runs as root (package + prerequisite install need it) and
the repo is mounted read-only, so no `.stestr/` artefacts leak into the
host worktree. `test_info_malicious` and `test_bench` are excluded from
the matrix run; `--smoke` restricts to a fast version/create/map/info
subset for local one-distro checks.

`TESTDATA_PATH` (default `../instar-testdata`) must already be git-LFS
materialised — in CI that is `tools/ci/prepare-testdata.sh`; the script
canary-checks for pointer files and refuses to run against them. This
runner is distinct from `tools/test-package-install.sh`, which stays the
fast packaging smoke check (file layout, `--help`, info/create/map).

Because this exercises instar against **older** qemu-img versions than
the dev host's, it is the first thing to surface output-format parity
gaps that single-version CI cannot: any command whose qemu-img output
changed across versions, where instar hard-codes the newest form, will
diverge here. See "qemu-img version profiles and the distro matrix"
below.

### Pull requests versus the merge queue

`functional-tests.yml` runs two different sets of jobs depending on the
event, and the split is deliberate:

| Event | Jobs |
|-------|------|
| `pull_request` | `ci-tooling`, `build-and-test`, `package-smoke`, the three `integration-*` jobs, `snapshot-harnesses`, `oslo-crossval-master`, `automated_reviewer`, `can_enqueue` — all against the **in-tree build** |
| `merge_group` | `build-and-test`, `package-build`, `package-matrix` (seven distros), `can_merge` |
| `workflow_dispatch` | everything except `ci-tooling` and `can_merge` — this is how you dry-run the matrix without enqueuing anything. Note `automated_reviewer` also skips here, because it needs `ci-tooling` and a skipped dependency skips its dependents; the two aggregates use `always()` precisely so they report anyway |

The merge queue does **not** re-run the PR integration jobs. That is a
coverage argument rather than a cost one: each matrix entry runs the
Python suite against the installed package on its own distro, against
that distro's `qemu-img`, so the queue's coverage is a superset of the
PR jobs on seven distros instead of one, with two exceptions — the
libvhdi differencing oracle, and the six heavy VHD conversion tests
that moved to a nightly cross-distro run instead of gating every
merge. See "What runs where, and why" at the top of
`functional-tests.yml` for both, and "Running against an installed
package" above for where the moved tests run and at what cadence.
`build-and-test` is the deliberate exception to the split itself — it
stays in both as the cheap fast-fail, and `package-build` depends on
it.

`package-build` builds one `.deb` and one `.rpm` and uploads them as a
single artifact that all seven entries consume. This works only because
the release binary is built on `debian:bullseye` (symbol floor
`GLIBC_2.30`), so one artifact set installs everywhere down to Rocky
9's glibc 2.34. **If a matrix entry fails while *installing* the
package, that is a glibc-floor regression in the build image, not a
test failure.**

**`package-smoke` is floor coverage, not distro coverage.** It is the
only packaging signal a pull request gets, because `package-build` and
the matrix run in the queue alone. It builds both packages and installs
each on the *oldest* glibc of its family in the matrix — the `.deb` on
`ubuntu:22.04` (2.35) and the `.rpm` on `rockylinux:9` (2.34) — so a
package that will not install anywhere fails before enqueue instead of
ejecting the pull request from the queue. That is the class both
recorded misses belonged to: #488 raised the binary's floor to
`GLIBC_2.39` via a base-image bump, and #501 bumped to a Rust nightly
that marks glibc version needs `WEAK`, so the `.rpm` required
`libc.so.6(GLIBC_2.18)[WEAK](64bit)` and no RPM distro could install
it. Both passed the pull request gate. Neither could have failed here
before: the `.rpm` was not built at all, and the `.deb` was installed
on `debian:trixie`, the *newest* glibc in the matrix, where a floor
regression cannot fail by construction. Keep both targets at the floor
if the matrix distro list changes; trixie is still covered by the
Debian 13 matrix entry.

**Runner size is a merge-queue latency decision, not a comfort one.**
The `xl` pool is shared across the whole Shaken Fist fleet and is the
scarce resource in the queue; the `develop` ruleset gives a merge group
`check_response_timeout_minutes: 360`, after which GitHub ejects the
pull request even though nothing failed. Merge run 33799289895 spent 75
minutes executing and 322 minutes queueing, finished green at 397, and
lost the pull request. So a merge-queue job belongs on `xl` only if it
actually needs a VM: `package-matrix` does, because each entry installs
a package and runs the suite against a distro's `qemu-img`, and
`package-build` does not, because it only builds. Putting a
non-VM job on `xl` does not merely waste a big machine, it inserts an
unbounded queue wait into the critical path.

Two things this does not fix, both still open: the `xl` ceiling itself
(seven matrix entries measured at no more than three concurrent), and
the fact that a timeout eject is silent -- a green run whose pull
request was dropped reports nothing, and the operator finds out by
noticing the queue is empty.

`can_enqueue` and `can_merge` are the two aggregate gates, and they are
the names configured as required checks — never the individual jobs or
matrix entries, whose names change whenever the distro list does.
`can_enqueue` aggregates the pull-request jobs ("may this PR enter the
queue?"); `can_merge` aggregates the merge-queue jobs ("is this merge
group good?"). Both use `always()` plus an event test and a jq
expression asserting every dependency ended `success` or `skipped`,
because a required check that never reports leaves the queue waiting
forever. See [development.md](/components/instar/development/) for the ruleset itself.

Each entry writes a row to the job summary naming the distro, its
**live** `qemu-img` version, and the test totals. The version is what
distinguishes "instar broke" from "instar diverges at this qemu version
boundary", so read it before attributing a red row.

**Flake quarantine.** Every matrix entry carries an explicit
`allow_failure: false`. An entry that fails twice consecutively for an
established environmental reason may be flipped to `true` with a linked
issue, so one flaky distro cannot block every merge; the flag comes off
when the issue closes. Note the sharp edge: `continue-on-error` makes
the job report *success* to the `needs` context, so a quarantined entry
stops gating merges entirely rather than merely tolerating its own
failure. Never leave a flag behind after its issue is fixed.

Because `merge_group` does not inherit the `pull_request` trigger's
`paths:` filter, this workflow always runs in the queue, including for
docs-only changes. That is deliberate (a required check that never runs
hangs the queue). What it runs there is decided by the `check_paths`
job, as on a pull request: a merge group that changes only
documentation skips `build-and-test`, `package-build` and the matrix,
and `can_merge` reports success on the skips. The filter diffs the
group against `merge_group.base_sha` from the event payload, not
against `develop`, so a re-run of the queue run after the group has
merged sees the same diff rather than an empty one. `can_merge` lists
`check_paths` among its needs, because if the filter itself failed,
every job after it would skip and skips alone read as success.

This used to run everything in the queue, so a docs-only pull request
such as #659 spent seven `xl` legs and part of the 360-minute deadline
on code it did not touch. The release gate (`require-ci-success`)
counts the run, as it counts a docs-only pull request's: the code in
such a commit is identical to the most recent `develop` commit that
changed code, and that commit ran the full queue. This relies on
`develop` advancing only through the merge queue. What enforces that is
the repository's "Develop branch" ruleset, which requires a pull request
and the merge queue for `develop`; members of the "SF Can Skip Merge
Queue" team can bypass it, and a direct push by one of them would break
this argument for every docs-only group after it until the next change
to code went through the queue.

**Superseded merge groups are cancelled.** `build-and-test`,
`package-build` and `package-matrix` each carry a `concurrency:` block,
and its key is merge-group aware. `github.ref` is the obvious key and is
right on every other event, but on `merge_group` it is the per-attempt
queue branch `gh-readonly-queue/develop/pr-<N>-<SHA>`, and GitHub mints a
fresh SHA every time it rebuilds the group — which it does on every push
to `develop`. Keyed on that, every rebuild lands in a concurrency group
of its own, `cancel-in-progress` never matches, and superseded merge
groups run seven `xl` distro entries to completion on runners the whole
Shaken Fist fleet shares. So the key branches on the event and uses
`github.event.merge_group.base_ref` in the queue, with a `merge_group-`
prefix so a queue run does not share a group with a `workflow_dispatch`
run on `develop`.

Cancelling is only safe because the queue is serial: the develop ruleset
sets `max_entries_to_build: 1`, so any other in-flight `merge_group` run
is by definition superseded and its queue branch already abandoned.
Raising that setting and keeping this key would cancel a live queue
entry, which reports a failed required check and ejects the pull
request; the two have to move together. See
[shakenfist/kerbside#284](https://github.com/shakenfist/kerbside/issues/284)
for what the unfixed version cost across repositories, and the fleet
audit
[merge-group-cancellation](https://github.com/shakenfist/development/blob/main/audits/merge-group-cancellation.md).

### The nightly matrix's timing refresh and failure reporting

`nightly-matrix.yml` runs unattended, so everything it produces is
produced by a script: nobody opens the Actions tab on a morning when
nothing seems wrong. It fires at **22:00 UTC** — four hours ahead of the
other daily schedules, because this is the largest nightly the
repository runs and the shared `xl` pool once had a measured ceiling of
about three concurrent legs (by late October 2026 it ran all eight at
once, which is why `measure` now waits for the legs rather than relying
on the pool to separate them) — and holds two shapes of job:

| Job | Runs | Produces |
|-----|------|----------|
| `nightly-legs` (seven, one per distro) | the six moved VHD conversion tests (`MATRIX_SET=nightly`) | a GitHub issue per failing distro, and the leg's log as an artifact |
| `measure` (one, Debian 13, **after** the seven legs) | the **whole** suite (`MATRIX_SET=all`), deliberately unseeded, on a pool the legs have finished with | the measured timings as a 30-day artifact, and an issue if the suite fails |
| `publish-timing` (one, no tests) | nothing — it downloads that artifact, and the previous night's, and compares them | a pull request refreshing `tests/stestr-timing.txt`, an issue if the refresh itself fails, and an issue if there was no measurement to refresh from |

`measure` is redundant as coverage — every test in it either still gates
a merge or runs on the seven legs above — and that is not why it is
there. It is the only job left in CI that executes the whole suite in a
single stestr repository, which makes it the only place the timing data
can be measured rather than guessed.

It runs after the legs, not beside them, and a distro leg failing does
not stop it (only a failed package build or a cancelled run does). The
ordering is what makes the measurement one of the suite rather than of
the pool's load: on the nights of 2026-10-29 and 2026-10-30 it ran its
whole hour alongside the seven legs on the same pool, and the heavy
conversion tests swung by 40% between nights while the sub-second ones
did not move — the Hyper-V VHD roundtrip measured 647s, 357s and 600s on
three consecutive nights. That is not the uniform slowdown the
share-based comparison below cancels, and it opened two refresh pull
requests (#857 and #862) for a file that, two nights apart, was
immaterial against itself. The ~35 minutes of nightly wall time the
ordering costs is time nothing waits on.

**Measuring and publishing are two jobs because of the token.** The
workflow level is `contents: read`, because every leg that runs the
suite runs instar and `qemu-img` over deliberately malicious images
outside the KVM sandbox, over a working tree the container can read.
`publish-timing` is the only job that holds a write scope
(`contents: write` for the branch it pushes, `pull-requests: write` for
the pull request it opens), it is the only checkout in the workflow that
keeps its job token, and it runs no test, installs no package and reads
no testdata — it downloads one derived text file and pushes. The
invariant to preserve when editing this workflow: **no job both runs the
suite and holds a write scope.** `issues: write` is the one exception,
on every leg, because a leg files its own failure issue and that scope
cannot push code or touch a pull request.

**A failed night publishes nothing, and says so.** `publish-timing`
checks that a measurement actually arrived and skips the publisher when
one did not, so a morning with a failure issue does not also get a
timing pull request nobody should read. It no longer skips the whole
job, though, and that distinction matters: the refresh's own failure
issue is filed from this job, so while a failed measurement skipped it
entirely, a measuring leg that failed night after night left the
committed timings quietly ageing with nothing naming that. The same hole
swallowed the quieter case — the derivation inside the measuring leg is
a warning rather than an error on purpose, so a leg could go green,
upload no timing artifact, and leave the publisher red at its download
step with no issue. Both now file one, under a key of their own (see
"Failure reporting" below).

**The timing-refresh pull request arrives with its checks not running.**
It is opened with the job's own `GITHUB_TOKEN`, so its author is
`github-actions[bot]`, and this repository sets the Actions
contributor-approval policy to `all_external_contributors`, which a bot
counts as. Measured on the `rust-nightly-bump` pull requests #584, #604,
#627 and #656, which are opened the same way: every `pull_request`
workflow run *is* created within seconds, and attempt 1 of each ends
`action_required`, waiting for an approval that never arrives on its
own — on all four a maintainer approved them hours later, attempt 2 ran
green, and the pull request merged through the queue normally. So the
commonly repeated version of this, that a `GITHUB_TOKEN`-created pull
request triggers no workflow runs at all, is not what happens here; the
runs exist and wait. The effect is the same either way, since `develop`
requires those checks. **To unblock it, use "Approve and run workflows"
on the pull request's checks tab.** Closing and reopening is the usual
advice for a pull request whose checks never fired and is probably not
the fix here, because the gate is keyed on who authored the pull
request; a PAT for an account with write access would avoid the gate
altogether, at the cost of a secret to rotate and to leave in reach of a
nightly job. The pull request body says all of this too, so whoever
finds it does not have to come here.

**The timing data and the four scripts that maintain it.**
`tests/stestr-timing.txt` is a committed list of `<test id><TAB><duration
seconds>` lines, sorted by id and rounded to 0.01s. It is a *scheduling
hint*: stestr partitions a run across workers from durations held in its
own repository, and a repository created fresh in every CI container
starts with none, so without it a test that takes minutes lands wherever
round-robin puts it and that worker becomes the run's wall time. A stale
hint degrades packing gradually and can never make a run wrong, which
sets the bias for the whole mechanism — stay quiet unless the numbers
actually moved.

- **`tools/ci/seed-stestr-timing.sh STESTR_BIN TIMING_FILE`** is the
  consumer. `tools/test-package-functional.sh` calls it from the
  directory `stestr run` is about to run in; it converts the committed
  text into a synthetic subunit v2 stream and `stestr load
  --force-init`s it, which is the only mechanism stestr offers for this
  short of a hand-written worker-assignment file. A missing or unusable
  timing file is **not** an error: the run proceeds with the scheduler
  partitioning blind, exactly as it did before the file existed.
- **`tools/ci/generate-stestr-timing.py REPO_DIR OUTPUT_FILE`** is the
  derivation, reading the durations out of a stestr repository's on-disk
  `times.dbm`. Text rather than a subunit stream, sorted and rounded, so
  a nightly refresh is a small diff instead of a fresh ~700 KB binary
  blob every night. Generating twice from the same repository must give
  byte-identical output.
- **`tools/ci/compare-stestr-timing.py OLD NEW`** decides whether a
  measurement is worth a human's attention, and exits 0 for material, 10
  for immaterial, 1 for an error. Both of its rules are expressed in each
  test's *share of the suite's weight*, because bin packing is scale-free
  — a *uniformly* contended or slower runner changes every number in the
  file without changing a single scheduling decision. It calls a change
  material when one test's share moves by at least 2 percentage points,
  or when at least 10 points of the suite's weight relocate between
  tests. What it cannot cancel is non-uniform contention, which slows a
  ten-minute conversion far more than a sub-second case and so moves
  shares; the persistence check in the publisher below is the answer to
  that, and this stays a pure two-file comparison. It is also where the
  measured test ids are validated, because this is the path that
  publishes them: an id must be a dotted `module.Class.method` with an
  optional parenthesised scenario suffix, drawn from a conservative
  charset, and anything else stops the refresh rather than being
  dropped. The ids come from the job
  that ran the suite over the malicious images, and they travel from
  here into a Markdown report, into the body of a pull request opened
  unattended, and into the committed file — so a backtick, a pipe, a
  code fence or an `@name` in one would be rendering as Markdown in a
  pull request nobody wrote. Failing closed is the opposite of the
  seeding path's behaviour above, and deliberately: this one writes the
  file, that one only reads it.
- **`tools/ci/fetch-previous-stestr-timing.sh OUTPUT`** finds the most
  recent *earlier* night's measurement: it walks the nightly workflow's
  recent runs on the same branch newest first, skips the run it is part
  of and any run newer than it (so a re-run of an old night's publish
  job does not compare against a later night), and takes the `stestr-timing` artifact of the first run whose
  `measure` job concluded `success`. That is the same standard tonight's
  measurement had to meet to reach the publisher at all, and it matters
  because the artifact is uploaded even when the suite fails: a night
  where a heavy test failed in seconds rather than ran for minutes still
  leaves a timing file, and it is not a measurement of the suite. A
  night that did not measure is passed over rather than resetting the
  comparison. It leaves the file at `OUTPUT` with a one-line
  `OUTPUT.source` naming the run, or leaves nothing. It exits 0 either
  way, and a GitHub API failure — listing the runs, reading a run's
  jobs, or downloading the artifact of a run that did measure — is a
  warning quoting `gh`'s error: without a previous measurement the
  publisher falls back to publishing on one night's evidence, which is
  the visible failure (a pull request that may be noise) rather than
  the silent one (a file ageing with nothing to say why). The workflow
  holds it to that with `continue-on-error`, so even a fault in the
  fetcher itself leaves the publisher running without `--previous`. It
  needs `actions: read`, which only `publish-timing` holds.
- **`tools/ci/publish-stestr-timing.sh MEASURED [--previous FILE]
  [--dry-run] [--force]`** acts on those verdicts. A material change
  against the committed file is published only if it has **persisted**:
  compared against the previous measurement, with the same two rules,
  it must come back *immaterial*, and the previous measurement compared
  against the committed file must come back *material* — two
  consecutive measurements that agree with each other and both disagree
  with the committed file. The third comparison is not redundant: a
  threshold is not transitive, so a previous night just short of it and
  a tonight just over it agree with each other while only one of them
  has moved. Anything short of both is one night nobody can tell apart
  from contention, and the publisher logs every comparison, says it is
  waiting, and exits 0. That rule would have held back both
  #857 and #862; a genuine recomposition such as #840's 459 new tests
  publishes one night later than it otherwise would. With no previous
  measurement a material change publishes on one night's evidence, and
  the pull request body says so, pointing at the fetch step's log as
  the one place that tells "no earlier night measured" from "the fetch
  failed". A `--force` refresh of an immaterial change consults no
  previous measurement and says nothing about persistence, because
  there is no move to persist. When it does publish it copies the
  measurement over the committed file, force-pushes the single
  long-lived `stestr-timing/refresh` branch, and opens a pull request —
  or, if one is already open for that branch, says so and leaves it to
  be updated in place rather than opening a second. It never pushes to
  `develop`: a scheduling hint is nowhere near a good enough reason to
  be the first thing in this repository that writes to a
  merge-queue-protected branch. On an immaterial change it prints the
  comparison and exits 0 having done nothing, which is the normal case.
  It assigns the pull request to nobody unless `TIMING_PR_ASSIGNEE`
  names a login, and a failed assignment is a warning rather than a
  failed nightly: a hardcoded account that is renamed or loses access
  would turn a scheduling hint into a failure issue.

**Known gap: a run of waiting nights is silent.** A night that waits
exits 0, opens no pull request and files no issue, which is right for
one contended night. A run of nights that each fail to confirm the one
before leaves the committed file ageing with nothing saying so — the
silent failure the rest of this mechanism avoids. It means either the
thresholds sit below the measuring leg's night-to-night noise and want
raising, or something still contends with the measuring leg. It can
also be a busy stretch of changes to the suite itself: the previous
night's measurement is of whatever commit that night ran, so a night
that added or removed heavy tests differs from the one before, and
nights that each change the test set keep postponing the refresh. The
only record is the `publish-timing` job's uploaded log, where each waiting
night says `Waiting for a measurement that agrees with the one before
it`. Escalating after N consecutive waits is tracked in
[#864](https://github.com/shakenfist/instar/issues/864).

**Failure reporting.**
`tools/ci/report-nightly-matrix-failure.sh DISTRO IMAGE LOG_FILE` files
the issue, under the existing `test-failure` and `needs-attention`
labels so there is one queue of "CI found something and nobody has
looked" rather than two. The body names both the distro and the failing
tests, because that pair is the whole signal: one distro red and six
green is a `qemu-img` divergence at that distro's version, while all
seven red is an instar regression the pull-request jobs missed. It also
records the leg's live `qemu-img` version and the `Ran: N tests` totals,
and quotes a bounded excerpt anchored on stestr's failure block rather
than the end of the log — a matrix log ends with the totals and the
worker balance, so a plain tail says how long the run took and nothing
about why it failed.

Deduplication is **per distro**, keyed on a hidden `<!-- dedup_key: ...
-->` marker in the body rather than on the title alone, so a divergence
that takes a week to work through arrives as one issue with a comment
per night instead of seven issues. `--kind` switches to one of two
separate keys, because these are three different things with three
different places to look, and collapsing any of them into the others
sends a reader looking for a `qemu-img` difference that is not there:

- `--kind timing-refresh` is a bug in the publisher. The suite passed
  and the refresh broke, and the report opens by saying no test failed.
- `--kind timing-unmeasured` is no measurement to publish — the
  measuring leg did not succeed, or succeeded without deriving the file.
  Nothing is published from a run that fell over, which is right; this
  is the issue that stops the resulting staleness being invisible, and
  it collects a comment each night until a refresh lands again.

**Driving all of it by hand.** None of this needs CI:

```bash
# Re-derive the committed timing file from a local full run.
cd tests && ../tests/.venv/bin/stestr run --exclude-regex test_info_malicious
cd ..
tests/.venv/bin/python3 tools/ci/generate-stestr-timing.py \
    tests/.stestr tests/stestr-timing.txt

# Ask what the nightly would do with a measurement, touching neither
# git nor the GitHub API.
tools/ci/publish-stestr-timing.sh /path/to/measured-timing.txt --dry-run

# Ask what the reporter would file for a downloaded leg log.
tools/ci/report-nightly-matrix-failure.sh "Rocky 9" rockylinux:9 \
    matrix.log --dry-run
```

A manual `workflow_dispatch` of `nightly-matrix.yml` takes a
`force_timing_pr` input, which opens the refresh pull request even when
the comparison called the change immaterial; the scheduled run never
sets it. A dispatch runs in a concurrency group of its own, keyed on its
run id, so it cannot be the pending run that GitHub discards when the
22:00 schedule arrives — which also means a dispatch can run alongside
the schedule, and the two will share the `xl` pool rather than fit in
it. `publish-timing` carries its own group, so the branch push stays
serialised whatever the rest of the workflow does. The self-tests —
`tools/ci/test-seed-stestr-timing.sh`,
`test-generate-stestr-timing.sh`, `test-publish-stestr-timing.sh`,
`test-report-nightly-matrix-failure.sh` and
`tools/ci/test_compare_stestr_timing.py` — all run in the `ci-tooling`
job, and none of them needs docker, a venv or testdata beyond what they
build themselves.

### CI job layout and the partition guard

On a pull request the integration suite is split across several jobs
(in `.github/workflows/functional-tests.yml`) so the long-running
convert tests can run in parallel with everything else. Each job
selects a subset with stestr regex filters defined in the Makefile:

| Job | Make target | Selection |
|-----|-------------|-----------|
| `integration-core` | `test-container-core` | everything **except** `test_convert.`, `test_compare.`, `test_info_malicious.` (the catch-all) |
| `integration-convert-qcow2` | `test-container-convert-qcow2` | `test_convert.`/`test_compare.` minus `Vhd` |
| `integration-convert-vhd` | `test-container-convert-vhd` | `test_convert.TestConvert.*Vhd` |
| `oslo-crossval-master` | (inline) | `test_oslo_crossval` re-run against `oslo.utils` master |

`test_info_malicious.py` is intentionally excluded from every PR job
and runs only via `make test-malicious`.

Because `integration-core` is **exclude-based**, it silently absorbs
any new `test_*.py` module — convenient, but it means a future
refactor (e.g. turning it into an include-list like the convert jobs)
could drop a whole module from CI with no test failure. The
class-level convert split has a subtler gap: a `test_convert` class
containing `Vhd` but not matching `TestConvert.*Vhd` would be excluded
by the qcow2 job and missed by the vhd job.

The run-integrity guard that those jobs share,
`tools/ci/check-stestr-run.sh`, expects one run per file and refuses a
file holding two totals blocks: every number it reads is the last one
in the file, so a second run would hide whatever the first did. It
also matches the subunit packet-size failure in two shapes -- the
traceback line, and the bare message as a whole line -- because
anchoring on the traceback alone is what stops a test that merely
prints the phrase from making a complete run unreportable, and the
copy this replaced matched the phrase anywhere.

It reports a test stestr never resolved -- printed with an empty
elapsed time and left at `inprogress` -- as a failure, naming the test.
This matters because of how a failing `subTest` is reported: testtools
records the failure against the parent test's id, as a detail named
`traceback (params)`, and stestr's reporter leaves it out of the parent's
outcome. The subunit stream carries the failure, the totals block counts
it nowhere, and the worker loses its elapsed time, so a real assertion
failure arrives looking like a crashed worker with the rest of that
worker's tests silently dropped. `self.subTest` is this suite's dominant
per-fixture idiom, at 141 call sites across 18 modules, and testtools,
python-subunit and stestr are each already at their newest release, so
there is no version that reports it properly. Writing a per-fixture loop
with `subTest` is still fine; what it costs is that the failure is named
by the guard rather than by stestr's own totals.

The **`ci-tooling` CI job** guards against both. It runs
`tools/ci/check-test-partition.sh`, which enumerates the suite with
`stestr list`, reads the *actual* job selectors from the Makefile and
workflow (no duplicated copy to drift), and fails if any test is run
by zero jobs. The only hand-maintained input is the allowlist of
intentional exclusions in `tools/ci/check-test-partition.py`
(currently just the malicious suite); each entry carries a documented
reason. Run it locally with:

```bash
tools/ci/check-test-partition.sh
```

The same guard checks a **second partition**: the merge-queue distro
matrix and the nightly matrix, which between them must run everything
an unselected matrix entry used to run. It asserts the two halves cover
that baseline, that they do not overlap, that each half is actually
invoked by a workflow job, and that the two workflows' distro lists
agree entry for entry — those lists are deliberately copies, because
their entries carry comments and an audit marker a shared file could
not hold, so this check is the only thing keeping them in step.

Nothing there is restated in the guard. A matrix leg does not invoke a
Makefile target; it calls `tools/ci/run-matrix-entry.sh` with a
`MATRIX_SET` of `queue`, `nightly` or `all`, so the guard reads the
`MATRIX_SET` out of each workflow job (or its absence, which means that
script's own default), the set-to-target mapping out of the script, the
selector out of the named Makefile target, and the baseline exclusions
out of `tools/test-package-functional.sh`. A renamed target or a
typo'd `MATRIX_SET` is therefore a parse failure rather than a quietly
different selection.

One limit worth knowing when reading its output: `stestr list`
collapses a parameterised test to its bare id, so the figure it reports
is smaller than a run's (2378 against 3675 when last measured). Every
selector bar one is prefix-style, and a variant's id begins with its
bare id, so claiming the bare id claims every variant. The nightly's
selector is `$`-anchored instead, which means a future parameterised
variant of one of the six moved tests would stay on the merge gate
rather than move to the nightly — the safe direction.

Its own logic is unit-tested (stdlib only, no venv) via:

```bash
python3 -m unittest discover -s tools/ci -p 'test_*.py'
```

When you add a new integration job or change a test-container
selector, the guard validates the new partition automatically; if it
reports an orphan, either add the test to a job or (rarely) to the
documented allowlist.

## Test Image Manifest

Test images are defined in `tests/manifest.json`:

```json
{
    "id": "cirros-qcow2",
    "path": "downloaded/cirros/cirros-0.6.3-x86_64-disk.img",
    "format": "qcow2",
    "safety": "safe",
    "run_in_ci": true,
    "description": "CirrOS minimal cloud image",
    "tags": ["qcow2", "cloud-image"]
}
```

### Manifest Fields

| Field | Description |
|-------|-------------|
| `id` | Unique identifier for the test image |
| `path` | Path relative to testdata root |
| `format` | Expected disk format (qcow2, vmdk, vhd, etc.) |
| `safety` | `safe`, `caution`, or `malicious` |
| `run_in_ci` | Whether to include in CI test runs |
| `unsafe_quirks_required` | If true, requires `--unsafe-quirks` flag for qemu-img compatibility |
| `description` | Human-readable description |
| `tags` | Searchable tags for filtering |
| `expected_override` | Path to expected output file (for malicious images) |

### Unsafe Quirks Testing

Images marked with `unsafe_quirks_required: true` do not have valid format
headers or partition tables. In default (secure) mode, instar rejects these
files as "unknown format" rather than accepting them as raw images.

To test qemu-img compatibility for these images, use `--unsafe-quirks`:

```bash
# Default mode: rejects files without valid structure
instar info random-garbage.raw
# Error: Unknown format (no valid disk image header or partition table)

# Unsafe quirks mode: matches qemu-img behavior
instar info --unsafe-quirks random-garbage.raw
# file format: raw
```

See [configuration.md](/components/instar/configuration/) and [quirks.md](/components/instar/quirks/) for details
on safe vs unsafe quirks.

## Test Data Location

Test images are stored in a separate repository (`instar-testdata`) to keep
the main repository small. The location is resolved in order:

1. `INSTAR_TESTDATA_PATH` environment variable
2. `../instar-testdata` (sibling directory)

### Binary fixtures are git-LFS backed

Every binary fixture in `instar-testdata` (`*.qcow2`, `*.raw`, `*.vhd`,
`*.vhdx`, `*.vmdk`, `*-backing`, the bundled `qemu-img` binaries) is tracked
with **git-LFS**. A checkout whose LFS objects have not been materialised
leaves each fixture on disk as a ~131-byte pointer file, and the whole suite
then fails with `file format: unknown` for every image — a failure that
looks like a mass instar regression but is really a testdata problem. If you
clone `instar-testdata` by hand, run `git lfs pull` after cloning; a working
tree with real images (the fixture starts with its true magic, e.g. `QFI\xfb`
for qcow2) rather than pointer text is required.

CI does this through **`tools/ci/prepare-testdata.sh`** — the single,
LFS-aware testdata-prep helper shared by `functional-tests.yml`,
`coverage-fuzz.yml`, and `test-drift-fix.yml`. It clones or updates the
cached checkout, runs `git lfs pull`, and then **guards** against the pointer
failure mode: it inspects known canary fixtures and hard-fails the job with
an explicit "infrastructure problem, not a test regression" message if any is
still a pointer, so a git-LFS outage can never be silently misattributed to
instar (see GitHub issue #451 for the incident this guards against).

Which of its two branches ran is part of its output, because the two leave the
tree in materially different states and nothing else can tell them apart by
looking. Beside `TESTDATA_PATH` it exports:

| Variable | Meaning |
|---|---|
| `TESTDATA_SOURCE` | `clone` (fresh), `cache` (the fleet's testdata disk, updated in place) or `unverified-cache` (some other tree already at the cache path, updated in place). A fresh clone writes every image out fully allocated, so the whole tree needs resparsifying; the disk needs only what the update changed. That narrower treatment assumes the tree was already sparse, which the script cannot check, so it is given only when `TESTDATA_REQUIRE_CACHE=1` has asserted the tree is the fleet's pre-built disk. Any other cache — a long-lived one on a static runner, say — is `unverified-cache` and resparsified whole. |
| `TESTDATA_CHANGED_FILES` | For `cache` only: a file listing the paths the update changed, one per line, for the narrow resparsify above. Derived here because the reset that changed them happens here — by the time a later step runs there is nothing left to diff. |

The list has three sources, and the last two are not obvious. Besides the
diff between the two trees it carries every path whose index stat data was
stale before the update, and every file that was still an LFS pointer before
`git lfs pull`. Resparsifying is a `cp` and a `mv`, so the disk build's own
resparsify leaves the index disagreeing with the files it rewrote, and
`git reset --hard` then rewrites those entries even though their content is
identical — measured, with the clean-stat control alongside it, in
`tools/ci/test-testdata-changed-files.sh`. Under LFS they come back from the
smudge filter fully allocated, and no diff of the two trees names them, so a
list built from the diff alone would skip exactly the files the reset had just
re-expanded. Including them costs nothing extra: the reset already wrote them
into the overlay. The script emits a `::warning::` naming the count when it
finds any, because the real fix belongs to whatever built the cache — a
`git update-index --refresh` after its resparsify — and this is the only place
the cost is visible. The warning carries two counts, and the first is the one
to read: `git diff-files` reports every *tracked* path whose stat data
differs, images or not, and instar-testdata tracks around 770,000 of them
against a few thousand images. A total near the number of tracked files in the
tree means something other than a missed refresh — the index stat data did not
survive the trip from the disk build to the runner at all (a different uid, or
inode numbers that changed on the way), so the narrow resparsify has quietly
become a whole-tree one and the disk is saving nothing. That needs fixing in
how the disk is built or mounted; a refresh at build time will not help. The
second count, the in-scope images among them, is what the resparsify actually
pays for.

The pointers are the same kind of gap. `git lfs pull` writes each pointer out
fully allocated and then refreshes the index for it, so nothing afterwards —
not the tree diff, not a second `git diff-files` — names it; the script lists
them with `git lfs ls-files` beforehand instead, and warns, because a disk that
ships pointers was built without pulling them.

Both are printed as well as written to `$GITHUB_ENV`, and running the script
by hand with `$GITHUB_ENV` unset is fine.

`TESTDATA_REQUIRE_CACHE=1` turns a missing cache into an infra error instead
of a 7.46 GiB fallback clone, in the same idiom as the pointer guard: a job
that silently did the slow thing merely looks slow, which is the failure mode
that goes unnoticed for weeks. The assertion names the contractual mount path
(`/srv/ci/cached/instar-testdata`) literally rather than taking it from
`TESTDATA_CACHE`, so a change to either side of that contract fails there
instead of quietly following a defaulted path. `TESTDATA_CONTRACT_CACHE`
relocates it, and exists only so `tools/ci/test-prepare-testdata.sh` can
exercise both sides of the guard on a machine with no such disk; it is a
different variable from `TESTDATA_CACHE` on purpose, so the two cannot be
pointed at the same wrong place, and nothing under `.github/` sets it. What
it detects is a **path mismatch** — the disk mounted somewhere else, or a
runner advertising the disk's label without the disk. It cannot be a failed
mount: that stops the fleet's userdata before the runner registers, so such a
job stays queued and never runs this script at all.

### The `instar` runner label

Nine jobs prepare testdata. Two different eights are drawn from them below,
and they are not the same eight: the set that asks for the disk here, and the
set that resparsifies afterwards in the next section. Each lists its members,
and `coverage-fuzz` and `test-and-fix` are what separate them —
`coverage-fuzz` asks for the disk but does not resparsify, and `test-and-fix`
resparsifies but cannot ask for the disk.

All of them except `test-and-fix` ask the fleet for that disk with an extra
`runs-on` label:

```yaml
runs-on: [self-hosted, debian-13, xl, instar]
```

`instar` means "a runner carrying the pre-seeded instar-testdata dependencies
disk". The conductor matches labels as a set, so the order does not matter,
and it works with any size the conductor knows — but the arrangement is
verified for `debian-13` only, because the disk is owned by the uid `debian`
has on that image and a runner whose user has another uid fails at boot
rather than running the job. The label must also be listed under
`self-hosted-runner.labels` in `.github/actionlint.yaml`, or actionlint (which
runs in pre-commit) rejects the `runs-on` before it can be committed.

Those same eight jobs — call them the **label set** — also set
`TESTDATA_REQUIRE_CACHE: '1'` on their prepare step. A job that asked for the
disk and did not get it must say so, rather than quietly falling back to the
clone the label exists to avoid. They are `package-matrix`,
`integration-core`, `integration-convert-qcow2`, `integration-convert-vhd`
and `oslo-crossval-master` in `functional-tests.yml`; `nightly-legs` and
`measure` in `nightly-matrix.yml`; and `coverage-fuzz` in
`coverage-fuzz.yml`.

Nothing enforces that correspondence automatically. It was checked in both
directions when the label was introduced, by parsing the finished YAML rather
than reading the diff, and it is re-checked by hand when a job is added — but
a new consumer that forgets the label pays for a 7.46 GiB clone it did not
need, and a labelled non-consumer holds a scarce disk-bearing runner, and
neither shows up as anything but a slow job. Issue #674 tracks turning it into
a guard in `ci-tooling`.

The ninth testdata consumer, `test-and-fix` in `test-drift-fix.yml`, carries
neither, deliberately and permanently. It runs on `[self-hosted, claude-code]`
— the *static* runner fleet, which the conductor only watches and never
attaches a disk to, so no runner there will ever advertise `instar` and a
labelled job would queue until GitHub cancelled it 24 hours later. It keeps
cloning fresh. The reason is recorded next to that job as well as here,
because a reader about to tidy the inconsistency away is looking at the
workflow.

### Resparsifying

A different eight of those nine jobs — the **resparsify set**, which is the
label set with `coverage-fuzz` taken out and `test-and-fix` put in — then
resparsify the tree. They are every job that runs the Python integration
suite over it: five in `functional-tests.yml`, two in `nightly-matrix.yml`,
and `test-and-fix` in `test-drift-fix.yml`.

Seven of them call **`tools/ci/resparsify-prepared-testdata.sh`**, which
takes no arguments: it reads the `TESTDATA_SOURCE` and
`TESTDATA_CHANGED_FILES` above and calls `tools/ci/resparsify-testdata.sh` in
whichever of its two forms the tree needs — the whole tree for a fresh clone
or an `unverified-cache`, and only the paths the update changed for the
fleet's disk updated in place. An unset or unrecognised `TESTDATA_SOURCE` is
an error there rather than a fall back to the whole tree, because the
fallback is the expensive branch and taking it silently would cost the most
on exactly the runner that was supposed to save.

`test-and-fix` is the eighth and calls `resparsify-testdata.sh` with its one
positional argument instead, deliberately. That workflow runs from the
default branch while the scripts it invokes come from the pull request's own
checkout, so the two can be of different ages: a branch cut before the
wrapper existed would fail on a missing file, and one cut before
`prepare-testdata.sh` exported `TESTDATA_SOURCE` would have the wrapper
refuse for want of it — breaking other people's pull requests, not this
repository's own gates. The one-argument form is a cross-repository contract
and exists on every branch. The job also loses nothing by it: on the static
`claude-code` fleet it never meets the disk, so it always wants the whole
tree resparsified anyway.

`coverage-fuzz` is the one job that prepares testdata and does not
resparsify: it uses the tree only to seed fuzz corpora and never asks
`qemu-img info` for an allocated size, so the fully allocated tree costs it
disk and nothing else.

Resparsifying is needed at all because git and git-lfs write each file out
fully allocated, so a clone or an `lfs pull` fills the images' sparse holes
with real zeros: the tree becomes about 7.5 GiB of mostly zeros, and
`qemu-img info` reports an allocated size that belongs to git rather than to
the fixture, which the disk_size comparisons check. The script restores the
holes with `cp --sparse=always`, over `downloaded/` only and over the five
whole-disk image extensions only — `custom/` fixtures keep the allocation
their tests expect. It is a shared script rather than a step repeated in each
workflow because a mirrored copy's only symptom when it drifts is a slower
job.

That script is also a **cross-repository interface**: private-ci's
instar-testdata dependencies-disk image build fetches it from instar's default
branch over HTTPS and runs it against its own clone, outside GitHub Actions.
So its one-argument call means "the whole tree" permanently, it reads no
`GITHUB_*` variable, and it exits non-zero on failure so that a broken fetch
fails their build rather than quietly shipping an unsparsified image.
`tools/ci/test-resparsify-testdata.sh` exercises exactly that calling
convention, and measures allocated blocks before and after rather than
trusting the exit status.

Anything narrower therefore arrives as **further optional arguments** after
the tree path:

```
resparsify-testdata.sh <tree> [--files-from <list>]... [--] [<file>...]
```

The caller that needs this is a job whose tree came off a pre-built testdata
dependencies disk: that tree is a copy-on-write overlay of an image which was
resparsified when it was built, so rewriting all of it would write gigabytes
into the overlay the disk exists to avoid — while skipping it altogether would
leave the day's drift, which the job's own fetch and `lfs pull` land fully
allocated. Only what the update changed needs it. Paths may be tree-relative
or absolute inside the tree, and the two ways in differ on purpose:

- `--files-from <list>` takes a newline-separated **candidate** list — a
  changed-file list, which legitimately holds non-images, `custom/` fixtures
  and paths the update deleted. Entries that are not in-scope images that
  exist are dropped and counted, so the caller does not need a second copy of
  the extension list to drift from. (`--list-extensions` publishes that list
  for a caller that does want to filter.)
- Trailing positional paths are **named deliberately**, so anything the script
  will not act on is refused instead.

A path that resolves outside the tree is refused in both forms, and a refusal
resparsifies nothing at all. An empty narrow set is success, unlike the
whole-tree form: a cached tree whose update changed no image is the normal
case, not a misconfiguration.

That refusal is deliberate and its blast radius is worth knowing before you
meet it. The `--files-from` list on the cache path comes from git, not from an
operator, so a single instar-testdata commit adding a symlink under
`downloaded/` with an image extension and a target outside the checkout would
fail the resparsify step on **all seven jobs that call the wrapper at once**,
and keep failing until that commit is fixed. Fleet-wide CI failure with
`resparsify-testdata: refusing …: resolves outside …` in it is a testdata
commit to look at, not an instar regression; the refusal message names the
list file the entry came from for that reason. Refusing is still the right
behaviour — the alternative is writing outside the tree — but it is the one
failure here that is nobody's pull request.

Everything else in a list is filtered rather than refused, and the filtering
is done without resolving each entry: a candidate that is relative, free of
`..`, and either outside `downloaded/` or not an image extension is dropped on
the string alone, and refused if it was named as an argument rather than read
from a list. That applies to a symlink too, whatever it points at: the link's
own name has to pass before its target is looked at. That matters because the
list is not bounded by the number of images — its stat-dirty component names
every tracked path, so a cache whose index did not survive the handoff names
all ~770,000 — and a process per entry would turn the step into a job
timeout, hiding the warning that diagnoses it.
`tools/ci/test-resparsify-testdata.sh` counts the resolutions rather than
timing the run.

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

## Image Notes

The `docs/image_notes/` directory documents which test images exposed
specific quirks or implementation details. When a test image reveals
unexpected qemu-img behavior that requires compatibility work, create a
markdown file documenting:

- The specific values that revealed the behavior
- How qemu-img handles the case
- How instar now handles it
- Links to relevant quirks documentation

See [Image Notes](/components/instar/image_notes/README/) for existing documentation.

## Adding New Test Images

1. Add the image to `instar-testdata` repository
2. Add entry to `tests/manifest.json`
3. For safe images: add scenario to `test_info_safe.py`
4. For malicious images:
   - Create expected output file in `tests/expected_outputs/`
   - Add scenario to `test_info_malicious.py`
5. If the image exposes new quirks: create `docs/image_notes/<image-id>.md`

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
often differ *only* in these normalised fields (see below), so a profile
mismatch is invisible to the assertions until a genuinely version-gated
field changes.

## qemu-img version profiles and the distro matrix

instar emulates the `qemu-img` build installed on the host so its output
is byte-identical to the real tool. Two mechanisms cooperate:

**Runtime model (`src/vmm/src/version.rs`).** instar runs
`qemu-img --version`, parses `major.minor.patch`, and derives just two
booleans: `include_child_node` (qemu ≥ 8.0 adds the `Child node '/file'`
section) and `include_dirty_flag` (qemu ≥ 6.1 exposes the dirty flag).
If qemu-img is absent it falls back to the newest profile. `--qemu-version`
overrides detection.

**Baseline profiles (instar-testdata).** Because qemu changed some output
*within* stable series, `expected-outputs/<command>/version-map.json`
records several empirical profiles (e.g. `profile-6-1-0`, `profile-7-2-19`,
`profile-8-0-0`, `profile-8-1-0`, `profile-10-0-0`, `profile-10-2-0`) and a
`version_to_profile` map from full version strings to profile names.

**Selecting a profile for the host qemu.** `base.py`
`get_profile_for_installed_qemu` / `_pick_baseline_version_dir` resolve
the host version against the map with **full major.minor.patch matching**
(`_select_version_match`): exact match, else the highest enumerated
version ≤ the host within the same `major.minor`, else the highest
version ≤ the host overall. A `{major}.{minor}.` *prefix* match (the
previous behaviour) could not tell `7.2.0` (profile-6-1-0) from `7.2.22`
(profile-7-2-19) and mis-selected on any 7.2.19+ host such as Debian 12.
The single-qemu-version CI never exposed this; the distro matrix does.

**A profile where qemu-img itself refused the image is skipped, not
compared.** `test_info_safe` reads each baseline's `meta.json` and drops the
scenario when it records a non-zero `return_code`: there is no output parity to
assert against a refusal, and instar may deliberately not refuse. This is not a
malformed-fixture mechanism — those are excluded earlier, by safety class. It
exists because a *safe* fixture can be refused by only some qemu versions:
`parallels-bat-past-eof` is opened and zero-filled by every version except
8.1.0 through 8.1.5, which refuse a past-EOF BAT entry at open, a regression
closed again in 8.2.0. instar zero-fills uniformly, so on those two versions
there is a real, recorded divergence and nothing to compare. The mechanism is
deliberately general rather than special-casing that image, because a
version-gated open refusal is a property of qemu's history, not of one fixture,
and the next one should cost a baseline regeneration rather than a test change.
Such a fixture usually also forces its own profile bucket, as this one forced
`profile-8-1-0`, so the refusing versions do not contaminate a shared baseline.

**Portable vs version-specific tests.** `test_info_safe` and the
`--qemu-version` baseline suites (create/resize/amend/commit/bitmap)
drive instar with an explicit version per profile and compare to the
stored baseline — they are qemu-version-independent and pass identically
on every distro. The live-oracle suites (`test_convert`, `test_compare`,
`test_dd`, `test_check_*`, `test_map`, `test_measure`,
`test_oslo_crossval`) use the host's real qemu-img as the differential
oracle and pick their comparison profile from the detected version, so
they are the ones the matrix actually exercises.

**The CI matrix (`tools/probe-qemu-versions.sh`).** The `qemu-img`
version each matrix distro ships, and the profile it selects:

| Distro | `qemu-img --version` | Profile |
|--------|----------------------|---------|
| Debian 12 (bookworm) | 7.2.22 | `profile-7-2-19` |
| Debian 13 (trixie)   | 10.0.11 | `profile-10-0-0` |
| Ubuntu 22.04 (jammy) | 6.2.0  | `profile-6-1-0` |
| Ubuntu 24.04 (noble) | 8.2.2  | `profile-8-0-0` |
| Fedora latest        | 10.2.2 | `profile-10-2-0` |
| Rocky/RHEL 9         | 10.1.0 | `profile-10-0-0` |
| Rocky/RHEL 10        | 10.1.0 | `profile-10-0-0` |

Run `tools/probe-qemu-versions.sh` to refresh this table (it pulls each
image and prints its `qemu-img --version`). Rocky 10 is pulled from the
`rockylinux/rockylinux` org repo — the Docker Official `rockylinux`
library stops at 9. Regression tests pinning the parser and the selection
rule against these exact strings live in `tests/test_version_detection.py`
and `src/vmm/src/version.rs`.

**Profile selection is not the whole story.** Debian 12's 7.2.22 is the
only distro whose `major.minor` (7.2) transitions profile mid-series (at
7.2.19), so it is the only one the full-version fix re-points, and the
profile-6-1-0 vs profile-7-2-19 baselines differ *only* in normalised
fields (disk size, vmdk cid). Running the live-oracle suites against
every distro's real qemu-img (via
`tools/test-package-functional.sh`) then found divergences the baseline
comparison never could — see below.

**Known divergences (found 2026-08-09, fixed 2026-08-10).**
instar used to hard-code its newest-qemu behaviour for three things, so
it diverged on every distro shipping an older qemu. All three are now
version-gated:

| Divergence | Affected distros | Boundary | Status |
|------------|------------------|----------|--------|
| `map --output=json` emitted `compressed` unconditionally | Debian 12 (7.2.22), Ubuntu 22.04 (6.2.0) — 19 tests each | **8.2.0** (absent at 8.1.5) | Fixed: gated on `include_map_compressed` |
| `map --output=json` emitted `present` unconditionally | none in the matrix (oldest is 6.2.0) | **6.1.0** (absent at 6.0.1) | Fixed: gated on `include_map_present` |
| `snapshot -l` used the newer column layout unconditionally | Debian 12, Ubuntu 22.04, Ubuntu 24.04 (8.2.2) | **9.0.0** (8.2.2 is old-form) | Fixed: gated on `snapshot_underscored_columns` |
| Every VHD instar wrote declared a size its CHS geometry did not cover, so qemu < 10.0 read it short and truncated the tail | Debian 12, Ubuntu 22.04, Ubuntu 24.04, RHEL 9 | reader default changed at **10.0.0** | Fixed: the writer now stamps creator app `qem2` |

The third was not an output-format divergence at all but silent data
loss in the VHD writer, found because the qcow1→vpc test compares a
flattened round-trip. See `docs/quirks.md` ("VHD Virtual Size
Calculation") and the plan.

One divergence remains documented rather than fixed: instar applies the
qemu 10.0+ VHD size rule to VHDs with an *unrecognised* creator app,
where a pre-10.0 qemu-img would use the CHS product. It needs an image
whose creator app is outside the known table and whose CHS disagrees
with its disk_size, and no such image exists in the corpus. The rule is
evaluated guest-side, so gating it would mean widening the guest ABI.

**How the boundaries were measured.** instar-testdata ships 80 static
per-version `qemu-img` builds at `qemu-img-binaries/x86_64/<version>/`,
covering 6.0.0 to 10.2.0. Run the real binary rather than reasoning
from the version map or from qemu source — two of the three boundaries
above were initially recorded wrongly from indirect evidence:

```bash
TD=../instar-testdata
$TD/qemu-img-binaries/x86_64/8.1.5/qemu-img map --output=json image.qcow2
$TD/qemu-img-binaries/x86_64/9.0.0/qemu-img snapshot -l image.qcow2
```

Both `map` and `snapshot` accept `--qemu-version` (as `info` already
did), so both sides of every boundary are exercisable on the dev host
rather than only inside the matrix.

**Cross-profile baseline tests.** The ordinary baseline tests compare
only against the profile matching the *installed* qemu-img, so a
single-version host checks exactly one side of every boundary — which
is how the `compressed` divergence survived to the distro matrix.
`TestMapCrossProfile` drives `--qemu-version` for every profile the
version map declares and compares against that profile's own
baselines, so a new boundary is caught wherever the suite runs. It
immediately found one the matrix could not: `map --output=json` gained
`present` in 6.1.0, and no matrix distro is old enough to notice.

**qemu capability is not the same as qemu version.** Distro qemu builds
do not all carry the same block drivers, and the version-profile model
says nothing about this. RHEL-family `qemu-kvm` (Rocky/RHEL 9 and 10) is
built **without** the `qed`, `qcow` (qcow1), `parallels`, `dmg`, `bochs`
and `cloop` drivers that Debian's `qemu-utils` carries — so on those
distros qemu-img cannot act as the differential oracle for those formats
at all. Tests that need such an oracle call
`skip_unless_qemu_supports(fmt)` (`tests/base.py`), which probes the
driver by opening a nonexistent file with an explicit format and looking
for `Unknown driver`; tests that exercise instar alone (the check-refusal
and adversarial suites) keep running there. Detect capability this way
rather than from `qemu-img --help`, whose "Supported formats:" line qemu
10.x no longer prints.

**A truncated run must never look green.** subunit v2 refuses to write a
packet larger than ~4MB, so a failing assertion that renders a
multi-megabyte image buffer raises `ValueError: Length too long` and
kills the stestr worker. Every test still queued on that worker silently
never runs, and stestr exits 0 if nothing else failed — a partial run
that reports as a pass (one Rocky run "passed" having executed 454 of
3253 tests). Two defences: compare image buffers with
`assert_bytes_identical` (`tests/base.py`), which reports sizes and the
first differing offset rather than the buffers, and
`tools/test-package-functional.sh`, which fails the run outright on the
crash marker, on any worker reporting `N/A` elapsed time, or on a run
that executed fewer tests than `stestr list` found for the same
selection. That floor is derived per selection rather than being a
written-down total, so it covers the merge queue's half of the suite and
the nightly's six tests as well as an unselected full run; a constant
could only ever check the last of those, and drifted every time a test
was added.

**Nor must a run where everything skipped.** A skip reports a result, so
it counts towards stestr's `Ran:` total, which means the floor above is
satisfied by a selection in which every test skipped exactly as by one
in which every test executed. That is reachable: every test in the
nightly's six calls `skipTest` when its VHD fixture is missing, so one
absent file would give a green leg that tested nothing. So
`tools/test-package-functional.sh` also fails when `Ran:` minus
`Skipped:` is zero, and prints the executed count on every run. The rule
is "nothing executed at all" rather than a minimum fraction executed,
deliberately: skips are a property of the distro rather than of the
change — the EL streams with no `qemu-storage-daemon` skip the whole
bitmap oracle set, and the full suite legitimately skips hundreds — so
any fraction tight enough to catch a real loss on Debian would fail
Rocky on a good night. One consequence worth knowing before it surprises
you: a hand-run `--select` whose every case skips on this distro now
fails rather than passing.

## Environment Variables

| Variable | Description |
|----------|-------------|
| `INSTAR_TESTDATA_PATH` | Override default testdata location |
| `INSTAR_BINARY_PATH` | Override default instar binary location |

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
normalized per docs/quirks.md). Its first runs surfaced a real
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
[quirks.md](/components/instar/quirks/#check---repairleaks-scope-vs-qemu-img-check--r-leaks)).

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

Known quirks (see [quirks.md](/components/instar/quirks/)) are excluded from comparison:
disk size fields and format-specific metadata.

### What the create and convert arms draw

The `create` picker draws, beyond the qcow2 and raw shapes: VHDX
`subformat` (unset, `dynamic` or `fixed`) and both `block_state_zero`
values; VMDK `monolithicFlat`; and `preallocation=falloc` and `full` on
VMDK and VHDX. For `monolithicFlat` the two tools name the flat extent
after their own output file, so the info normaliser rewrites the
side-specific name before comparing. The fuzzer imports that normaliser
from `tests/helpers/info_json.py` rather than keeping a copy, so the
integration suite and the fuzzer cannot drift apart.

`convert` can also target VHDX. qemu-img cannot be the oracle for the
file layout, because instar's fixed convert deliberately writes qemu's
*create* layout, not its *convert* layout (see [quirks.md](/components/instar/quirks/)),
so a live convert-against-convert comparison would report that
documented difference on every iteration. Instead the output's content
is compared with qemu-img as for every other target, and its structure
is compared with the committed qemu-img pins (see
[qemu-img create pins](#qemu-img-create-pins)). The two differ in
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
`structural_outcomes` in `summary-<seed>.json` counts every VHDX
structural comparison by what became of it, keyed `<operation>:<outcome>`:
`compared`, `no_pin_for_geometry`, `no_virtual_size` (the `qemu-img
info` probe could not answer), `parse_failure`, and
`truncated_inside_region`. Only `compared` is coverage. The counts are
logged once at the end of a run as well, because an iteration that
parsed its output and then found no pinned case to judge it against
returns no divergence, which otherwise reads exactly like a clean
comparison -- so a pin set that stopped matching, or a probe that
stopped answering, could zero this arm with the summary still saying
nothing was wrong.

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
see the differencing oracle cross-check below, which CI treats as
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
removed coverage-guided fuzzing's post-merge run; see "CI integration"
under Coverage-Guided Fuzzing.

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

The VHDX structural comparison has the same bargain, for the same
reason. It can referee an iteration only when the pin set holds the
geometry that iteration produced; when it does not, the comparison
returns no divergence, which is indistinguishable from a clean one. The
outcomes are counted per operation -- `compared`, `no_pin_for_geometry`,
`no_virtual_size`, `parse_failure`, `truncated_inside_region` -- and a
run in which an operation reached the comparison and compared *none* of
it has a degraded oracle. `INSTAR_REQUIRE_STRUCTURAL`, which the
nightly workflow sets, makes that a failure naming the operation and
its outcomes; without it the run logs the problem and carries on, since
a short local run legitimately lands on no pinned geometry. The verdict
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

## Coverage-guided fuzzing

Coverage-guided fuzzing uses `cargo-fuzz` (libFuzzer) to exercise the
`no_std` parser crates directly, without the full VMM/KVM stack. A
mock `CallTable` backed by fuzzer input provides the I/O layer,
allowing libFuzzer to explore malformed input space that differential
differential fuzzing cannot reach.

### Fuzz targets

45 targets across the parser, planner and protocol crates, organized
in `src/fuzz/`:

| Target | Crate | Type |
|--------|-------|------|
| `fuzz_format_detect` | shared | Buffer-based |
| `fuzz_qcow2_header` | qcow2 | Buffer-based |
| `fuzz_qcow2_l1l2` | qcow2 | CallTable |
| `fuzz_qcow2_refcount` | qcow2 | CallTable |
| `fuzz_qcow2_decompress` | qcow2 | CallTable |
| `fuzz_vmdk_header` | vmdk | Buffer-based |
| `fuzz_vmdk_grain` | vmdk | CallTable |
| `fuzz_vhd_footer` | vhd | Buffer-based |
| `fuzz_vhd_bat` | vhd | CallTable |
| `fuzz_vhd_parent` | vhd | Buffer-based |
| `fuzz_vhdx_header` | vhdx | Buffer-based |
| `fuzz_vhdx_metadata` | vhdx | CallTable |
| `fuzz_vhdx_parent` | vhdx | Buffer-based |
| `fuzz_raw_partition` | raw | Buffer-based |
| `fuzz_luks_header` | luks | Buffer-based |
| `fuzz_vdi_header` | vdi | Buffer-based |
| `fuzz_vdi_bat` | vdi | CallTable |
| `fuzz_fetch_protocol` | fetch-protocol | Buffer-based |
| `fuzz_parallels_header` | parallels | Buffer-based |
| `fuzz_parallels_bat` | parallels | CallTable |
| `fuzz_qcow1_header` | qcow1 | Buffer-based |
| `fuzz_qcow1_table` | qcow1 | CallTable |
| `fuzz_dmg_table` | dmg | CallTable |
| `fuzz_dmg_chunk` | dmg | CallTable |
| `fuzz_measure_calc` | measure | Buffer-based |
| `fuzz_measure_scan` | all parsers | CallTable |
| `fuzz_create_emitters` | create | Buffer-based |
| `fuzz_vhdx_fixed_bat` | vhdx | Buffer-based |
| `fuzz_resize_planners` | resize | Buffer-based |
| `fuzz_rebase_planners` | rebase | Buffer-based |
| `fuzz_commit_planners` | commit | Buffer-based |
| `fuzz_amend_planners` | amend | Buffer-based |
| `fuzz_map_iter` | all parsers | CallTable |
| `fuzz_snapshot_parse` | qcow2 | CallTable |
| `fuzz_snapshot_refcount` | snapshot | Buffer-based |
| `fuzz_check_repair` | check | Buffer-based |
| `fuzz_dd_window` | dd | Buffer-based |
| `fuzz_chs_rounded_size` | dd | Buffer-based |
| `fuzz_dd_read` | dd | CallTable |
| `fuzz_bitmap_parse` | qcow2 | CallTable |
| `fuzz_bitmap_planners` | bitmap | Buffer-based |
| `fuzz_bench_schedule` | bench | Buffer-based |
| `fuzz_qcow2_write` | qcow2-write | Sim harness |
| `fuzz_qcow2_write_growth` | qcow2-write | Buffer-based |
| `fuzz_chain_compose` | qcow2 | CallTable (multi-device) |

**Buffer-based** targets call parser functions that take `&[u8]`
directly (e.g. `QcowHeader::parse(data)`). **CallTable** targets
use the mock CallTable from `src/fuzz/src/lib.rs` to simulate
sector-based I/O from the fuzzer input. **Sim harness** targets
(only `fuzz_qcow2_write`) drive a crate's own Vec-backed simulation
harness — here `crates/qcow2-write`'s `sim` module, feature-gated
`#[cfg(any(test, feature = "sim"))]` and OFF in the production build.

The two parent-locator targets cover the differencing-image read path
that an ordinary non-differencing VHD/VHDX never reaches, and that no
other target reached either. `fuzz_vhd_parent` drives
`VhdParentInfo::parse` over the eight-entry `VhdParentLocatorTable`,
`locator_defect`'s placement rules (rejecting defective, unused or
non-Windows entries), `preferred_locator`'s precedence and ambiguity
logic (a disagreeing duplicate must resolve to ambiguous, never to a
winner), and `decode_name`'s UTF-16BE decode. `fuzz_vhdx_parent`
drives `parse_parent_locator` directly against raw item bytes —
libFuzzer cannot synthesise a valid region table, a metadata table,
and an in-item offset past the 64 KB floor by chance, so the item
parser has to be fuzzed on its own rather than reached through
`parse_metadata` — and asserts that every offset and length reachable
from a returned locator lies inside the item it came from (checked
by index, not by trusting the parser's own arithmetic), that the
locator type comes from the item's GUID rather than a field the
parser set, that a declined key stays distinguishable from an absent
one, and that linkage comparison is case-insensitive.

Both targets exist because a measurement, not a guess, showed the
gap: before these tests `VhdParentInfo::parse`,
`VhdParentLocatorTable::parse`, `VhdParentLocator::parse`,
`locator_defect`, `preferred_locator`, `decode_name`,
`parse_parent_locator` and its nine helpers were all at 0.00% region
coverage, while the targets that were already running covered
unrelated code in the same crates well — `VhdState::init` at 89.26%
and `VhdFooter::parse` at 97.96% for VHD, `parse_metadata` at 33.91%
and `read_header` at 94.44% for VHDX. After adding the targets, the
VHD functions measured 86.67%-100% and the VHDX functions
75%-100% (`value_of` and `linkage_matches` are the two below 90%).
These targets assert invariants — a defective locator never winning
selection, a disagreeing duplicate never resolving to a winner, no
offset escaping its bounds — rather than only the absence of a
panic.

The two snapshot targets (the snapshot work) cover the
streaming snapshot-table parser (`fuzz_snapshot_parse` drives
`for_each_snapshot_entry` and the planner converter against
adversarial qcow2 fragments) and the mutator primitives
(`fuzz_snapshot_refcount` dispatches one of seven ops per exec —
refcount increment/decrement/swap, the COPIED-flag walker, the
contiguous allocator, the flag helpers, and the
table-serialisation round-trip — asserting semantic invariants
such as precheck-never-mutates, inc/dec byte-identity, and
allocator containment).

`fuzz_check_repair` (the check-repair work) dispatches one
of four `crates/check` repair planners per exec — leak
reclamation, count accumulation, refcount correction, and COPIED
reconciliation — asserting sub-byte-masked containment (co-resident
refcount entries in a shared byte are preserved at widths 1/2/4),
raised/lowered/freed tally correctness, the overflow→`AmbiguousCorruption`
and bounds→`MisalignedAccess` error classifications, idempotence,
and the "correct generalises reclaim" cross-check. The COPIED
walker's deep invariants are delegated to `fuzz_snapshot_refcount`.

The two `crates/qcow2-write` targets (the qcow2-write infrastructure work) fuzz the write planner rather than a
parser. `fuzz_qcow2_write` decodes a fixture archetype (clean /
backing-present / shared-data / shared-L2 nested / owned-L2 /
zero-flag-target) at a cluster size {512, 4 KiB, 64 KiB, 2 MiB} and
runs a bounded `plan_write` / `plan_flush` sequence through the `sim`
harness, asserting the copy-on-write invariant oracle after every
operation: `max_rc < 3` (the COW corruption signature — the single
most important invariant), snapshot-shared clusters byte-preserved and
never freed, no dangling / past-EOF L1/L2 pointer, and — after a flush
— `OFLAG_COPIED` set iff refcount is exactly 1. A `WriteError` refusal
is a valid outcome, not a crash. `fuzz_qcow2_write_growth` feeds
geometry to the `growth` module's `plan_refcount_growth`, asserting no
overflow, the self-coverage invariant, and cap adherence. Both are
registered in the fast tier (`tools/ci/fuzz-tier.sh`); their bring-up
shake-out found no planner bug. (Note: `plan_refcount_growth` has a
debug-only non-convergence `debug_assert!` guard that fires only in
debug builds on out-of-envelope petabyte-scale geometry; in release it
returns `GrowthOverflow` gracefully, and production only passes bounded
geometry — softening that guard to always return overflow is a recorded
follow-up, not a bug.)

`fuzz_chain_compose` is the only multi-device target, and the only one
that reaches `read_chain_virtual_cluster` — the backing-chain compose
path. Every other CallTable target serves one input device, so the
chain walk (the loop over devices, the descent into the device behind
one that does not hold a cluster, and the zero-fill at the bottom of a
chain) was unreachable rather than merely unexplored:
`fuzz_qcow2_l1l2`, which covers `cluster_lookup` at 93.67%, measured
0.00% region coverage on `read_chain_virtual_cluster`.

It opts the mock CallTable into a multi-device mode with
`instar_fuzz::set_fuzz_devices(&[child, parent])`, which installs one
buffer per device index. The mode is opt-in, and a target that never
calls it sees one input device backed by the single `set_fuzz_input`
buffer exactly as before — the default every other target depends on.
`set_fuzz_input` turns the mode back off, so a target using both calls
them in that order.

The target builds a `ChainConfig` as a Rust struct rather than
decoding one from bytes (`init_chain_states` and
`read_chain_virtual_cluster` both take `&ChainConfig` directly, so the
serialised form the host writes to guest memory is not on the path
under test), varies the declared segmentation across the three shapes
`init_chain_states` distinguishes — one chain of two, two chains of
one, and a segmentation that tiles nothing — and asserts four
invariants rather than the absence of a panic:

1. A read that reports success filled the whole buffer. Checked by
   reading the same span twice from two different sentinel prefills
   and requiring the results to agree: a byte the reader never wrote
   keeps whichever sentinel it started from, which no single sentinel
   could prove because any byte value is one an image could
   legitimately contain.
2. `init_chain_states` reporting success never leaves a device the
   reader needs state for uninitialised.
3. A device with no state refuses rather than serving its own zeros.
   This is the shape of a differencing child composed against a parent
   that was never resolved, which exits 0 with the parent's data
   replaced by zeros.
4. A device behind the child never overrides a byte the child holds,
   checked by comparing the composed read against the same span read
   as the child alone.

### Running locally

```bash
# Inside the instar-build container:
cd src/fuzz

# Run a single target for 60 seconds
cargo fuzz run fuzz_qcow2_header -- -max_total_time=60

# Run with specific corpus
cargo fuzz run fuzz_qcow2_header corpus/fuzz_qcow2_header/

# Minimize a crash
cargo fuzz tmin fuzz_qcow2_header artifacts/fuzz_qcow2_header/<crash>

# Generate coverage report
cargo fuzz coverage fuzz_qcow2_header
```

Per-function coverage — which functions a target actually reached, not
just a total — comes from `make fuzz-coverage`, which runs the same
coverage build inside the devcontainer and renders the report with
`llvm-cov`:

```bash
make fuzz-coverage FUZZ_TARGET=fuzz_vhd_parent
make fuzz-coverage FUZZ_TARGET=fuzz_vhd_parent FUZZ_COVERAGE_FILTER=locator
```

A filter narrows the report to matching function names across every
crate; `FUZZ_COVERAGE_SOURCES` narrows the files. This exists because a
target that runs clean while reaching none of the code it claims to fuzz
looks, from the outside, exactly like a target that found no bug. It
does not use `cargo cov` to render: cargo-fuzz 0.12 passes
`--no-default-features` to a clap parser that rejects it and panics.

### Corpus seeding

The seed corpus is extracted from `instar-testdata` using:

```bash
python3 scripts/extract-fuzz-corpus.py --testdata /path/to/instar-testdata
```

This copies test images into per-target corpus directories under
`src/fuzz/corpus/`, filtered by format. Header-only targets receive
truncated copies. Hand-crafted minimal valid inputs are also generated
for each format.

It additionally **restores the accumulated corpus** pushed by prior
nightly runs. Each nightly run pushes coverage-increasing inputs to
`instar-testdata/custom/fuzz-corpus/<target>/`; on the next run those
entries are copied straight back into `corpus/<target>/` *by target
name* (`restore_pushed_corpus()`), so coverage compounds across runs.
This matters most for the targets whose inputs are not recognizable
image formats — the window-math, CHS-geometry and planner fuzzers —
which would otherwise re-seed cold every night because format-based
routing cannot place their entries. Entries are content-addressed, so
restoration is idempotent.

### CI integration

The CI workflow (`.github/workflows/coverage-fuzz.yml`) runs:
- **Nightly** at 04:00 UTC, all targets, with **tiered per-target
  durations** (see below).
- **PR validation:** single-target smoke test when fuzz/parser code
  changes.
- **Manual dispatch:** configurable duration and target selection.

There is no post-merge run, on purpose. One used to fuzz every target
for 15s after each push to `develop` that touched `src/`, and it cost
about 75 minutes of an `xl` runner per merge -- corpus seeding and the
build, not the fuzzing -- from the pool the merge queue waits on, for a
strictly weaker copy of the nightly. It last found anything in August
(#485 and #492, one `fuzz_rebase_planners` crash twice). A merged change
that crashes a target is found by the next nightly instead, within a
day.

#### Tiered nightly durations

The nightly run's wall-clock budget is **what is left of the 480-minute
job timeout** once the targets are built, less 30 minutes held back for
the corpus push and everything after it, and never more than 450
minutes. The job records its deadline in its first step, and
`tools/ci/fuzz-tier.sh budget` turns that into seconds after the build.
Rather than splitting the budget evenly, the run plan is computed by
`tools/ci/fuzz-tier.sh plan`: the fast-saturating targets (pure window
math, CHS rounding, and the planner/emitter crates) take a short fixed
slice (300s — they reach steady coverage in well under a minute), and
the deep parser/format targets split the remainder. To see what that
gives each target today, for the full 450 minutes, ask the script
rather than this page:

```bash
tools/ci/fuzz-tier.sh plan 27000 300 $(ls src/fuzz/fuzz_targets | sed 's/\.rs$//')
```

It prints one `<target> <seconds>` line per target: 300 for each
fast-tier target, and an equal share of the rest for each deep one. A
plan never sums to more than its budget: a budget too
small for every target's fast slice is shared equally instead, with a
warning. `tools/ci/test-fuzz-tier.sh` asserts both, in `ci-tooling`.

The budget used to be a fixed 450 minutes, which left 30 for setup and
the push, and that is #519 twice over. In August the push alone took
22 minutes and the job died in it. In October setup grew instead:
seeding the corpus went from two minutes to twenty-five once the job
read testdata from the dependencies disk, because it reads every
accumulated corpus entry and those reads are cold there, where a fresh
clone had just left them in the page cache. The job then died in the
fuzzing step on seven nights out of nine, before the push ran at all.
Sizing from the deadline makes slow setup cost fuzzing time rather than
the night's corpus; the job summary records the budget each night got.

The plan is made before anything is fuzzed, so each target is also
clamped to the deadline as it starts: `fuzz-tier.sh budget` is asked
again, with that target's planned duration as the cap. Time an earlier
crash spent being minimised and reported comes out of the targets after
it, rather than out of the push, and a target with nothing left is
skipped with a warning (not run with `-max_total_time=0`, which
libFuzzer reads as no limit). The job summary counts the targets
shortened and skipped.

This is one of two levers for keeping per-target time useful as the
target count grows; the other is corpus persistence (see *Corpus
seeding*). **When the deep-tier share computed by `fuzz-tier.sh` falls
to the fast-tier floor (~300s), stop cutting time and shard the targets
across multiple CI jobs instead.** Sharding only adds real throughput
if the self-hosted runner pool has spare physical cores during the
nightly window, since each libFuzzer target pins a core — confirm core
availability before adding jobs.

#### The VHDX fixed-BAT targets

`fuzz_create_emitters` draws both VHDX subformats and both
`block_state_zero` values, and asserts invariants over the fixed BAT it
fills (numbered 6 to 10 in the source): the entry count matches the
layout; a payload entry is in the state asked for and its offset lies
inside the payload region; offsets strictly increase; the offset an
entry encodes is a whole number of MiB, asserted on the entry's bits;
and a sector-bitmap slot is zero.

`fuzz_vhdx_fixed_bat` drives `vhdx::fill_fixed_bat` directly, at
arbitrary layouts, index ranges and buffer sizes, which the emitter
target reaches only through a bounded window. It is also the target
that holds each offset to the exact place qemu's forward map
(`vhdx_create_bat` and `vhdx_block_translate`, `block/vhdx.c`) gives
that block, inverted from the BAT index independently of the filler's
own arithmetic — a stronger oracle than the emitter target's region
membership, and the one that catches a map right about its shape and
wrong about which block an index belongs to.

Run either by hand with the Makefile, which uses the devcontainer:

```bash
make fuzz-build FUZZ_TARGET=fuzz_vhdx_fixed_bat
make fuzz-run FUZZ_TARGET=fuzz_vhdx_fixed_bat FUZZ_DURATION=120
make fuzz-coverage FUZZ_TARGET=fuzz_vhdx_fixed_bat
```

#### Keeping the registration lists honest

Adding a target means editing several places by hand, and the
`TARGETS=(...)` array in `coverage-fuzz.yml` is the one that fails
silently: a target missing from it is never fuzzed in CI at all, while
its row in the table above keeps claiming it is.
`tools/ci/check-fuzz-targets.sh` fails the `check_paths` job unless the
`.rs` basenames, the `[[bin]]` names in `src/fuzz/Cargo.toml` and that
array name exactly the same set. `FAST_TIER` in `fuzz-tier.sh` is
checked as a subset rather than for equality, since an unlisted target
legitimately defaults to the deep tier. The guard needs no docker, no
cargo and no testdata, and `tools/ci/test-check-fuzz-targets.sh` proves
it still fails when one list loses an entry.

The same guard checks the three sentences that state how many targets
there are against the `.rs` files: "N targets across the parser, planner
and protocol crates" above, "N fuzz targets cover all parser crates" in
[development.md](/components/instar/development/) and "has grown to **N targets**" in
[security-audits.md](/components/instar/security-audits/). Reword one and the guard fails
until its pattern in `DOC_COUNTS` is updated too. It runs in
`check_paths` rather than `ci-tooling` because a docs-only pull request
skips `ci-tooling`, and the `fuzz-target-counts` pre-commit hook runs it
locally.

#### Crash reporting

Crashes are minimized with `cargo fuzz tmin` and filed as GitHub Issues
with the `security-audit` label immediately when found, by
`tools/ci/report-fuzz-crash.sh`. Minimization gets at most two minutes a
crash, and never time the corpus push needs before the job's deadline;
the limit is a `timeout` on the `docker run` client, with `--init` so
the signal it forwards ends the container, since a timeout inside it
would kill `cargo` and leave libFuzzer holding the log pipe open. A
crash out of time is reported as found. New corpus entries are pushed to
`instar-testdata/custom/fuzz-corpus/` after nightly runs, and restored
by target name on the next run so coverage compounds.

**The corpus push must stay cheap, and it is the step that decides
whether a night counted.** `tools/ci/push-fuzz-corpus.sh` adds files to
a repository it never wants to read: instar-testdata is ~12 GB with
LFS-backed fixtures, and `custom/fuzz-corpus/` alone is ~2.7 GB across
~560,000 entries. A plain `git clone` of that, followed by a per-file
walk of both trees, measured **22 minutes** — against the 30 minutes of
headroom `NIGHTLY_BUDGET_SECONDS` (450 min) leaves under the job's
480-minute timeout, which also has to cover setup. Five of six
scheduled runs in August were killed mid-push and threw away the corpus
they had just spent seven hours building (#519). The script therefore
clones with `--filter=blob:none --sparse` and reads the committed entry
names out of `git ls-tree`, so no corpus blob is ever fetched, and
copies only the entries `comm` says are new. If you change it, keep
two invariants: the index must stay fully populated (a `--no-checkout`
clone would make the commit *delete* every fixture in the repository),
and staging must use `git add --sparse`, because the corpus paths lie
outside the checked-out cone and plain `git add` refuses them. Both are
asserted by `tools/ci/test-push-fuzz-corpus.sh`, which runs against
local repositories in the `CI tooling guards` job. The step also
carries its own 20-minute `timeout-minutes`, so a future regression
fails loudly instead of eating the job.

**No GitLab token may be written into the testdata tree.** The nightly
seeds its corpus from that tree and pushes what the fuzzer keeps back
into instar-testdata, whose disk every instar runner mounts. From April
to September 2026 the push token travelled in the tree's remote URL,
the seed walk read `.git/config`, and eight corpus entries carrying the
token were pushed (shakenfist/shakenfist#4714). The token was rotated
and the entries removed. Now `tools/ci/prepare-testdata.sh` and
`tools/ci/verify-corpus-push-token.sh` keep the remote URL clean and
hand the token to git and git-lfs through a credential store on tmpfs,
set up by `tools/ci/gitlab-credential.sh` and removed on exit.
`push-fuzz-corpus.sh` refuses to push any new entry that contains a
credential URL (`oauth2:…@`), naming the files but never their
contents. `test-prepare-testdata.sh` and `test-push-fuzz-corpus.sh`
assert both.

These rules make that reporting safe, most of them learned from a month
of silently broken nightlies:

- **The log excerpt is bounded in bytes, and never travels on a command
  line.** `cargo fuzz` prints the failing input as a `std::fmt::Debug`
  dump on a *single* line, so with `-max_len=4194304` one crash can
  produce a 370KB log line. The excerpt is therefore clipped per line
  (`cut -b`), then per line count, then per byte, scrubbed to valid
  UTF-8, and handed to `jq` with `--rawfile`. The original code passed a
  `tail -30` through `jq --arg`, and an 81KB crash input in
  `fuzz_rebase_planners` made that a 371KB argv entry — over Linux's
  128KiB `MAX_ARG_STRLEN`, so `jq` exited with "Argument list too long".
- **A reporting failure is never fatal to the run.** The fuzz step runs
  under `bash -e`, so that `jq` failure aborted the whole step at the
  first crash: 21 of the 40 targets were never fuzzed, no issue was
  filed, and the corpus push was skipped — every night from 2026-07-16
  to 2026-08-11. Reporting failures are now counted and warned about
  per target, and the loop continues to the remaining targets. The
  failure is raised by a final `Fail on unreported crashes` step that
  runs with `if: always()` *after* the corpus push and the log upload,
  so an unreportable crash still turns the run red without costing the
  night's corpus — and without hiding the artifacts that are the only
  remaining way for that crash to reach a human.
- **Anything read out of a fuzz log is treated as hostile bytes.** Both
  the excerpt and the signature are NUL-stripped, length-bounded and
  re-encoded with `iconv -c`, because a panic message can itself carry
  fuzz data and `jq` — like the GitHub API — rejects invalid UTF-8. Log
  scraping uses `grep -a`: without it `grep` decides a log containing
  raw mutated bytes is binary, prints nothing, and every such crash
  silently degrades to a signature of `unknown crash`.
- **The excerpt is windowed on the crash, not on the end of the log.**
  A real `cargo fuzz run` failure prints the panic, then ~30 stack
  frames, the `SUMMARY`, the artifact path, the Debug dump and
  cargo-fuzz's reproduction block. In the 379KB log that motivated this
  change the panic is line 30 of 91, so a `tail -n 30` window starts at
  line 62 and contains no panic line and no panic message at all. The
  window is five lines before the first `panicked at`/`SUMMARY:` and 25
  after, trimmed from the *end* so the panic survives the byte cap; with
  no such line to anchor on — a build failure, a truncated log — it
  falls back to the tail.
- **The same crash is not refiled every night.** Since the run no longer
  stops at the first crash, a recurring crash would otherwise file one
  issue per target per night, and the `security-audit` queue is worked
  through by hand. An open `security-audit` issue whose title matches
  the target *and* whose body carries the same `dedup_key` gets a
  comment instead of a duplicate. A lookup that fails falls through to
  filing, because a duplicate issue is a much smaller problem than an
  unreported crash; `--no-dedup` forces that behaviour by hand.

The signature is the first `panicked at`/`SUMMARY:` line *and the line
after it*: Rust prints the location and the message separately, and
`panicked at fuzz_rebase_planners.rs:278:17` on its own does not
identify a crash.

Dedup matches on `dedup_key` rather than on that signature, because a
panic message interpolates the fuzz-derived values that provoked it —
the real crash behind this change reads `Write patch 0
(72057594037927944..72057594037928200) exceeds total_file_size
(281076066929798)`. Two inputs hitting one assertion produce two
different signatures, so exact matching would file a fresh issue every
night for a single bug. The key is the location plus the
message with standalone numbers collapsed to `N`. Digits *inside*
identifiers are left alone, so `qcow2` and `qcow3` do not merge: a
duplicate issue is only noise, whereas two different bugs sharing one
issue loses a crash. For the same reason the `file:line:col` is never
normalized — two assertion sites in one file stay two issues — but the
thread id in `thread '<unnamed>' (47) panicked at …` is dropped, since
it varies run to run.

Not every fuzz failure is a Rust panic. An OOM, a timeout or a deadly
signal anchors on libFuzzer's `SUMMARY:` line instead, and the line
after *that* is the `MS:` mutation line, which ends in a per-input
`base unit: <hex>`. Hex survives digit collapsing, so for a
SUMMARY-anchored failure the key is the `SUMMARY:` line alone;
including the `MS:` line would give every recurring OOM a new key and a
new issue every night. Issues filed before `dedup_key` existed are
still matched on their `signature`.

Run the reporter by hand against a downloaded `coverage-fuzz-logs`
artifact to check what an issue would say, without filing anything:

```bash
tools/ci/report-fuzz-crash.sh fuzz_rebase_planners \
    src/fuzz/artifacts/fuzz_rebase_planners/crash-<hash> \
    coverage-fuzz-logs/fuzz_rebase_planners.log --dry-run
```

`tools/ci/test-report-fuzz-crash.sh` exercises the reporter against
synthetic logs — the 370KB single line, raw mutated bytes, a missing
log, a missing crash file, and the dedup decisions with a stubbed `gh`
— and asserts the emitted body still carries the fields a triager
needs first. Its fixture reproduces the *layout* of a real libFuzzer
log, not just its content, because an earlier ten-line fixture let a
tail-anchored excerpt look correct while on a real log it captured 28
stack frames and no panic.

Both suites run on pull requests in the `ci-tooling` job, and need only
bash and `jq`:

```bash
tools/ci/test-report-fuzz-crash.sh
tools/ci/test-pick-fuzz-artifact.sh
```

#### Choosing which artifact to report

`tools/ci/pick-fuzz-artifact.sh` decides which file in
`src/fuzz/artifacts/<target>/` is the reproducer. It used to be inline
YAML in the workflow, which is where two of the three bugs behind the
broken month were hiding, so it is a script with tests now.

Do not pass `-max_len` to `cargo fuzz tmin`: it supplies its own, and a
second one trips libFuzzer's `assert(MaxInputLen == 0)`, so
minimization fails and leaves a 0-byte `minimized-from-*` artifact
behind — which an unsorted `find | head -1` would then happily report as
the reproducer for a later crash. The picker therefore skips
`minimized-from-*` when choosing what to minimize, and afterwards is
asked separately for the non-empty `minimized-from-*` that `tmin`
produced; without that second step the issue would quote the size of,
and the reproducer point at, the original large artifact, and
minimization would cost CI time without improving anything.

The empty-file filter applies *only* to `minimized-from-*`, where an
empty file means `tmin` failed. A 0-byte `crash-*` is a real crash —
libFuzzer writes one when a target panics on the empty input — and
filtering it out would send the workflow down its no-artifact branch,
filing nothing and telling the reader to go and check the build.

Artifacts are taken in an explicit order of preference — `crash-`,
`oom-`, `leak-`, `timeout-`, `slow-unit-`, then anything else — rather
than by sorting the names. Lexicographic order happens to put crashes
first, but it also puts `slow-unit-` ahead of `timeout-`, and libFuzzer
writes a `slow-unit-` file for any input over 10s (its default
`-report_slow_units`). Since these targets run against 4MB inputs, a
slow unit can easily be sitting in the directory when a real timeout
arrives, and the reported reproducer would then be the wrong file.

### Fixing fuzzer findings

Fuzzer crashes and differential divergences become `security-audit`
GitHub issues automatically (`tools/ci/report-fuzz-crash.sh`, called
from `coverage-fuzz.yml` and `differential-fuzz.yml`). They are fixed
by hand in interactive sessions.

The crash input itself is not in the issue. The `reproducer` field
`report-fuzz-crash.sh` writes is a `cargo fuzz run` command naming
`artifacts/<target>/<basename>`, and those bytes exist only in the
`coverage-fuzz-logs` artifact of the run the `ci_run` field links,
which `coverage-fuzz.yml` uploads with a 90-day retention. So an issue
older than 90 days carries a stack trace, a signature and a log
excerpt, but no input to replay: it has to be fixed from the trace, or
the crash re-found. There is also no make target that replays a single
input.

#### Why the fixing is not automated

A scheduled workflow did attempt the fix itself, until September 2026.
It picked the oldest eligible `security-audit` issue, branched from
`develop`, handed the issue to Claude Code, and opened a pull request
if the build and the core tests passed. It was measured and withdrawn,
and its machinery was deleted; the *reporting* half above is what was
kept. Four reasons, in the order they weigh:

- **The review was where the value was.** The one pull request the
  loop produced still needed a full human review round, and that
  review found both a wrong premise in the generated fix and a live
  defect the fix had missed. An autonomous fixer earns its keep when
  its output can be accepted without close reading, and a parser bug
  found by a fuzzer has to be read closely whoever wrote the fix. The
  premise is in tension with the domain, independently of any defect
  in the machinery.
- **The safety boundary could be rewritten by what it constrained.**
  The helper that decided what to stage was invoked by relative path
  out of the checkout the model had just edited, and modifying a
  tracked file was always permitted, so repairing its particular
  defects would not have made it a boundary. Two of those defects were
  measured against the real script: `git add -N` defeated all three of
  its refusals, because an intent-to-add entry is listed by neither
  `git diff --cached --diff-filter=A` nor `git ls-files --others`; and
  nothing in the loop ever inspected `HEAD`, so a commit the model
  made itself was pushed, and the retry's `reset`/`clean` did not undo
  it.
- **The orchestration could not be tested.** A single invocation of
  the staging helper was well pinned by its own tests, but the
  cross-attempt sequence -- refuse, read the refusal list, delete
  those paths, re-snapshot, invoke again -- existed only in workflow
  YAML, which no test reaches, and that is where two of the three bug
  classes that actually bit the loop lived.
- **There was no backlog.** Two open `security-audit` issues at the
  time, against 30 closed, 29 of them fixed by hand anyway.

The run count is the weakest of the arguments, and is recorded here so
that it is not leaned on: the loop ran 60 times and produced one pull
request, but 58 of those runs were made by a version that could not
have produced one under any circumstances, because it never checked
out `instar-testdata` and so could never pass its own verification
step. In the two days it was functional it went one for one. The fair
statement is that the sample is one, and the three arguments above do
not depend on it.

Two things the loop did badly are worth knowing before anything of
this shape is proposed again. Its pull requests said "verified" when
all that had been verified was that the build and the core tests
passed -- the reproducer was never executed, for the reason given
above. And every attempt exhausted its turn budget (31 of 30, 31 of
30, then 41 of 40), so the commit summary, which the prompt asked for
last, was never emitted and every message fell back to a generic one.
Raising the budget did not help; the model did more work and still ran
out.

## Differencing oracle cross-check

`tests/test_differencing.py`'s `TestDifferencingLibvhdiOracle`
runs `vhdiinfo` against a differencing VHD or VHDX child that `instar
create` wrote through the real CLI. It exists because `qemu-img`
cannot serve as the oracle for this output — it reads a differencing
image as though the parent were absent, surfacing no parent at all —
so `vhdiinfo` is the only external cross-check of the parent linkage
instar wrote, and this suite is the only place anything other than
instar's own parser reads a differencing image instar wrote.

The assertions are structural only: the disk type, the parent
filename for VHD, and the parent identifier for both formats,
each compared against what `vhdiinfo` reports for the parent itself
rather than a hardcoded GUID. No composed content is read by this
class — that is the data oracle's job, below. One limitation is
recorded rather than worked around: `vhdiinfo` prints no `Parent
filename` line for a VHDX, with or without `-v`, so the VHDX parent
locator's path key cannot be checked through this tool — the Rust
round-trip test pins it instead
(`src/crates/create/tests/round_trip.rs`).

The suite runs inside the `instar-build` devcontainer, which installs
`libvhdi-utils`, so locally these tests skip when `vhdiinfo` is absent
(`_require_vhdiinfo` in `tests/base.py`), the same bargain
`_require_qemu_img` strikes. In CI that same absence is a failure
instead: `INSTAR_REQUIRE_LIBVHDI=1` is set on the integration job's
test step and passed through by the `Makefile` to the container,
because a skipped test and a passing test look identical in a green
run and `stestr` does not name skipped tests in its output — parsing
the log could not have caught it. Removing `libvhdi-utils` from the
devcontainer turns that job red instead of leaving it quietly green.

### The data oracle: composed content, not just structure

`vhdiinfo` has no way to answer "what does this chain compose to" —
`libvhdi-utils` ships exactly two binaries, `vhdiinfo` and
`vhdimount`, a FUSE mount that is a worse thing to put in an
integration suite's path than a Python import. The `pyvhdi` binding
(package `python3-libvhdi`, installed in
`src/.devcontainer/Dockerfile` beside `libvhdi-utils` because both
come from the same upstream release) can: `pyvhdi.file.set_parent()`
stacks a parent behind a child so the pair reads as one image, making
libvhdi a second, independent reader of composed *bytes*.
`tests/base.py`'s `_require_pyvhdi` is modelled on
`_require_vhdiinfo` and honours the same `INSTAR_REQUIRE_LIBVHDI`
variable rather than a second one, so there is still one switch and
one place to look.

Two test classes in `tests/test_differencing.py` use it:

- **`TestDifferencingOracleComposes`** drives every real chain the
  project has — two formats, two and three images deep — through
  `set_parent` and compares the result, byte for byte, against both
  the recorded `*-composed.raw` golden and `instar convert -O raw`,
  three independent readers of the same bytes. `set_parent` chains
  cleanly to three levels, in either order, and still refuses a chain
  given only in part, so the depth-three chains add no new exception
  beyond the one below.
- **`TestDifferencingCreatedChildComposes`** closes a different gap:
  nothing previously read a byte back through a child
  `instar create -f {vpc,vhdx} -b PARENT` itself wrote, only its
  recorded identity fields. A freshly created child allocates
  nothing, so all three readers must agree with the parent's own
  content exactly — the one case here where a disagreement would
  indict the writer rather than the reader. A created VHD child
  composes exactly; a created VHDX child does not, for a reason that
  is libvhdi's rather than instar's (defect D, below).

**The one pinned exception.** libvhdi decodes a VHD per-block sector
bitmap with an unmasked shift, so once a higher bit in a bitmap byte
is set, every later sector that byte covers reads as present in the
child. `vhd-diff-child-mixed` is the fixture built to put parent-owned
and child-owned sectors in one bitmap byte, and sector 2 is where that
lands: libvhdi returns 512 **zero** bytes there, not the child's data
and not the parent's — it is reading the child's own (unwritten)
block, not merely using the wrong source. `vhd-diff-child-aligned` is
the fixture built to keep ownership out of shared bitmap bytes, and
libvhdi agrees with it on all 16,777,216 bytes, which is the control
that pins the fault on libvhdi's decoder rather than on the harness,
the generator, or instar. The test asserts the exception positively,
in both directions — that sector must differ, and the oracle's bytes
there must be exactly zero — so a disagreement anywhere else fails
loudly and an upstream fix turns this one test red rather than quietly
passing.

**Four libvhdi defects have been measured against this project's
fixtures in total**, recorded in `tests/manifest.json` and in the
docstrings of `TestDifferencingLibvhdiOracle`,
`TestDifferencingOracleComposes` and
`TestDifferencingCreatedChildComposes` in `tests/test_differencing.py`.
None is an instar defect — each is isolated from instar's own reader
and from the fixture generator by a control described at its source:

| Defect | What libvhdi gets wrong |
|---|---|
| A | Decodes a VHD per-block sector bitmap with an unmasked shift, so a higher set bit makes every later sector in that byte read as present in the child (`vhd-diff-child-mixed`, sector 2, above) |
| B | Looks up a VHDX parent locator's `relative_path` key with the wrong length, so `get_parent_filename()` returns `None` for a VHDX child instar wrote — instar writes that one key for the relative path `-b` was given, and the lookup never matches it |
| C | Over-reads two bytes past an unterminated 512-byte parent unicode name into the following locator table, reporting a 257th character (`vhd-diff-locator-overlong`) |
| D | Ignores a sector-bitmap BAT entry's `SB_BLOCK_NOT_PRESENT` state and reads the bitmap from file offset zero instead, misreading 56 of a freshly created, wholly unallocated VHDX child's 32768 sectors |

## Mutation harness for the differencing tests

`tools/mutate-differencing.sh` answers one question about
differencing support, on both sides of it — writing an image with
`instar create -f {vpc,vhdx} -b PARENT`, and composing one back
against its parent in the guest chain walker: **can the tests that
guard it actually fail?** It is not a coverage tool and it measures
nothing. Each case breaks one specific behaviour in `src/` and
requires one named test to notice; a test that still passes against a
deliberately broken emitter is not guarding what its name says it
guards. See the VHD and VHDX notes in
[chain-config.md](/components/instar/chain-config/#format-specific-notes) for the
composing path being guarded.

There are **254 cases**, in twenty-three groups. The prose below
describes each group, with sub-totals nested inside the larger ones; this
table is the flat version, so the sum can be checked in one pass. The
headline, `EXPECTED_CASES` and the case count the script itself reports
are checked against each other by `--check-patterns`, as are the reader
and survivor figures and every group figure that `check_case_count` has
a spec line for. A group with no spec line is checked only through the
total, so it is the figure to re-derive if two numbers disagree.

| Group | Cases |
|-------|------:|
| writer | 47 |
| fixed VHDX measure | 3 |
| reader | 47 |
| `compare` with two chains | 5 |
| `bench` and `rebase` | 6 |
| `commit` | 1 |
| `map`, `measure` and `check` | 15 |
| device count | 2 |
| subcluster | 3 |
| data device | 12 |
| descriptor attachment | 7 |
| split descriptor | 7 |
| split flat create | 5 |
| data-file entry | 8 |
| host-offset refusal | 2 |
| VHDX metadata | 6 |
| VHD footer copy | 4 |
| partial last block | 4 |
| output extent table | 12 |
| output locate and verify | 16 |
| multi-extent output, host side | 24 |
| split sparse create | 4 |
| split convert | 14 |
| **total** | **254** |

Forty-seven cover the writer. Twenty-four mutate a library crate
(`create`, `vhd`, `vhdx`) and are caught by a Rust unit or round-trip
test. Two of those twenty-four guard the region table and metadata table
every VHDX writer shares: one sets Required on the region entries
again, and one flags a virtual-disk metadata item IsRequired alone,
both of which qemu-img writes differently and no reader notices. Five
more guard a fixed VHDX's data start and the filler that writes its
BAT one buffer at a time: dropping the 5 MiB qemu-img leaves after the
BAT region, interleaving sector bitmap slots every `chunk_ratio`
entries instead of every `chunk_ratio + 1`, keeping a block offset on
a `ZERO` entry, writing a payload entry into a sector bitmap slot, and
writing one into the padding past the last entry. Each of those
produces a BAT `qemu-img info` accepts, so only the pinned qemu-img
structure and the forward map `p + p / chunk_ratio` catch them. Two
more guard the File Parameters `LeaveBlocksAllocated` bit, which
qemu-img sets for a fixed VHDX and only for one: setting it on a
dynamic image, caught because a fixed plan's metadata must then
differ from a dynamic one's by that bit alone, and clearing it on a
fixed one, caught by reading a fixed image back against its pin. One
more mutates the host: it removes the host's refusal of a backing file
for a fixed VHDX, which a host unit test of the argument resolution
catches, because the guest's own refusal of that combination does not
say what is wrong. The remaining twenty-two writer cases are caught by a
Python integration test through the real binary. Thirteen of those
twenty-two mutate the `create` guest operation, which is excluded from
`cargo test --workspace`, so a unit test written beside that code
would never run. Three of the thirteen are a fixed VHDX's: the
subformat read as dynamic whatever the host sent, the host's
`block_state_zero=off` ignored, and the BAT stream stopped one 64 KiB
slot early. One more mutates the host, opening a fixed output sparse
at the dynamic capacity hint, so the file ends with the metadata
region instead of at qemu-img's length. All four write a file every
reader opens, and are caught only by comparing it with the pinned
qemu-img structure. One more mutates the host too: it reports an
`EFBIG` from extending a fixed output as an ordinary open failure,
which does not say the file was too long and leaves the empty file
behind. The test that catches it reaches `EFBIG` through a file-size
limit, so it runs on every filesystem, not only where ext4 refuses a
16 TiB image. Five more are a fixed VHDX convert's, three in the
convert guest operation and two in the host. The first four are the
fixed subformat flag ignored so a dynamic image is written, the BAT
stream stopped one 64 KiB slot early, the payload packed at the data
region start instead of each block's fixed slot, and the host sizing
and opening the output as a dynamic convert would; all four are caught
by comparing instar's fixed convert with a live `qemu-img convert`, or
by the convert the guest refuses when the device is too short. The
fifth mutates the host too, and mirrors create's: it reports an `EFBIG`
from extending a fixed convert output as an ordinary open failure,
which does not say the file was too long and leaves the empty file
behind, and the test that catches it reaches `EFBIG` through a
file-size limit, so it runs on every filesystem, not only where ext4
refuses a 16 TiB convert. The other two mutate the `create` crate but
break something only an external parser can see.
Going through the real binary means `make instar` before the test and
again after the source is restored.

Three more are fixed VHDX **measure** cases, outside both the writer and
reader groups: `measure -O vhdx -o subformat=fixed` is a predictor, not
a writer. qemu-img cannot measure VHDX at all, so the oracle is the
length of the file instar's own fixed `convert` writes, and the test
(`TestMeasureVhdxFixed.test_matches_the_convert_output`) requires the
prediction to equal it exactly. One drops the host's flag bit, so a
fixed target is measured as a dynamic one. One returns the data region
start where the whole file length belongs, leaving the payload out. One
restores the old refusal of `subformat=fixed`. All three go through the
real binary.

The other **47 reader cases** cover the reader — the VHD and VHDX arms of
`read_chain_virtual_cluster`, the sector-bitmap helpers in the `vhd`
and `vhdx` crates, and the per-chain judgement in `init_chain_states`
that decides whether a differencing child composes or is refused.
Eight of them are on that judgement alone, four per format: widening
it back to an unconditional refusal, removing it, deriving it from the
device-array bound instead of the chain segmentation, and naming the
wrong format in the refusal it raises.

Five more cover the one thing only `compare` does: packing two
independent backing chains into the single device array the guest
walks, with one `ChainSegment` per chain and image2's first device
derived by adding the two chain lengths. Two mutate the host's
segmentation, collapsing both chains into one segment and giving each
segment the other chain's length. One reads image2 from image1's chain
start. One asks "is there a parent behind me" with a device's array
index instead of its offset within its own chain, which is identical
for the chain that begins at index 0 and wrong for the other. The
fifth reverts `init_chain_states`' per-chain judgement to the
array-bound form the segmentation replaced — the same clause two of
the reader cases mutate, caught here as a wrong verdict on the command
line rather than inside the crate, because that is the form issue #614
was reported in.

All five are caught by `TestDifferencingCompareTwoChains` in
`tests/test_differencing.py`, through the real binary: the host half is
unreachable from a guest unit test, and the wrong answers are verdicts
rather than errors — "identical", or a difference at an offset other
than the one that was altered — so an integration test that reads the
verdict is what has to notice. None of them can be caught by a
single-chain test.

The remaining **six cover `bench` and `rebase`**, the two operations
that read through the shared chain walker with no guest code of their
own to mutate. One reverts `run_bench`'s own host-side discovery call
to `DifferencingComposition::Unsupported`, caught by the test that
reads to the end of a chain's full declared virtual size. The other
five are `rebase`'s: its Cargo.toml never gaining the `vhd-input` /
`vhdx-input` features, its own chain reader's format allowlist
narrowed back to qcow2/raw, `compressed_buf` pointed back at
`CHAIN_CACHES` — aliasing the first chain device's own L1/BAT cache
slot, which a differencing VHD chunk's mixed-ownership arm genuinely
writes through, corrupting the cached sector mid-lookup, the actual
defect this pass of cases found — the new
`differencing_refusal_error` call site in `run_rebase_guest` removed,
so a differencing refusal in the chain renders the pre-existing
generic "the overlay's header could not be parsed" instead of naming
the format, and the second of two chains losing its `ChainSegment`,
which only a rebase given a real `-b` target rather than a detach can
reach. All six run through the real binary, caught by
`TestDifferencingBenchComposes` and `TestDifferencingRebaseThroughChain`
in `tests/test_differencing.py`.

**One case covers `commit`**, which reads through no shared chain
walker at all — its guest reads only the overlay and the backing it is
committed into, and the host never lets a differencing parent further
back in the backing's own chain reach it. The case reverts the
direction the other six go: `run_commit`'s own discovery call is
correct at `Unsupported`, and the mutation flips it to `Supported`, so
the host tries to resolve a differencing ancestor's own parent instead
of leaving it unresolved. The fixture that notices has that parent
missing on purpose — `TestDifferencingCommitDoesNotOpenTheAncestor`
builds a qcow2 overlay over a qcow2 backing whose own backing is a real
differencing VHD or VHDX with its own parent absent — so the mutated
walk fails during host-side chain discovery, before KVM is even opened,
where the unmutated walk never tried to resolve that file at all.

**15 cases guard `map`, `measure` and `check`**, which read through
none of the machinery above: each reads its source on its own and
declines a differencing one outright, so composing it is not a guest
change those operations can inherit. **6 refusal cases** are the first
of them, one per operation per format — a VHD arm testing the footer's
disk type, a VHDX arm testing the metadata's `has_parent` flag — and
every case disables its guard with an added `&& false` rather than
deleting it, so the mutation is a one-line, easily reviewed change to a
condition that already compiles. All six run through the real binary
and are caught by the existing
refusal test for that operation in `tests/test_differencing.py`
(`TestDifferencingMapStillRefuses`, and `TestDifferencingRefusal`'s
`measure` and `check` tests), which already iterates every differencing
fixture rather than one. These six exist so that a later change lifting
one of these three operations' refusals — the way the composition rollout lifted
`convert`, `dd`, `compare`, `bench` and `rebase` — cannot happen by
accident: removing a guard here must fail a named test before it can
land.

The other nine guard the one place these operations were not merely
non-composing but were answering differently from the readers. `map`
and `measure` never call `block_lookup`: each walks the whole BAT once,
through `VhdxState::map_extents` and `VhdxState::scan_allocation`
respectively. `block_lookup` refuses a present payload block on two
independent grounds — a file offset of zero, which is where the
headers live, and a byte range overlapping a region the image declares
— and until both reached both walks, `map` reported such a block as
data living at that offset and `measure` counted its bytes, while
`convert` refused to read it.

That is two cases per walk, one per guard, because neither guard
subsumes the other: in the fixture geometry a block at offset zero ends
exactly where the first declared region begins, so it touches without
overlapping and the overlap test does not catch it, while a block
inside a region has a perfectly non-zero offset. One case per walk
would have let either guard be deleted silently. All four are
`rust_case` rather than `integration_case` because the walks are crate
functions a unit test can drive directly, and because the fixture is a
hand-patched BAT entry no image in `instar-testdata` carries. Each
reverts one call site only, so the verdict names the walk and the guard
that was lost.

Two more are on the shared walk rather than on either guard, and exist
because those four cannot cover them. A refusal case cannot see a
miscount: disabling the sector-bitmap skip in
`for_each_payload_bat_entry` -- the arithmetic both the scanner and
the allocation counter go through -- leaves all four passing, because
a walk whose payload bookkeeping has drifted still reaches the
malformed entry and still refuses it. What a drift changes is where
the walk stops, since the "all payload blocks seen" cap then arrives
one slot early per chunk group. So these cases are caught by counts
taken from a **well-formed** two-group image with a block declared
either side of the group boundary, which reports one block instead of
two under the mutation -- once at 512-byte sectors and once at 4096.
They are the only cases in this group whose fixtures are not
malformed.

The last three are `check`'s, which was the fourth answer to the same
question and for a long time gave none: it builds no `VhdxState` and
runs its own file identifier, header CRC-32C, region table 1+2
cross-validation, metadata and BAT validation, so neither reader guard
reached it. Measured at the CLI before it had them, an image whose
first payload BAT entry was repointed at the metadata region, at the
BAT region or at file offset zero was refused by `convert`, `map` and
`measure` and reported by `check` as "No errors were found on the
image." with exit 0. Two of the three cases are one per guard, for the
reason above. The third is the one no "inside a region" case can
catch: an overlap test degraded into a high-water mark refuses every
block below the highest region's end, which leaves every malformed
case passing, and only a region declared *after* the blocks --
which SPEC(VHDX) permits -- tells the two apart. All three are
`integration_case`, because the arm lives in a `no_std` guest binary
with no test harness to drive it and the only observable verdict is
the real command's exit code.

Then **2 device-count cases**, guarding `bench` and
`check`'s own chain-device-count check (issue #633). Every other
operation that attaches a backing
chain -- `convert`/`dd`, `commit`, `rebase`, `compare` -- refuses one
whose device count exceeds `MAX_CHAIN_DEVICES` (16) before KVM opens;
`bench` and `check` did not, and reaching `DeviceSet::add_device` with
the device set already past that budget trips its own defensive
`assert!`, panicking with KVM and the VM already created rather than
failing cleanly. A plain backing chain cannot exercise this: a 17-image
chain is already refused by `discover_backing_chain`'s own, unrelated
`security.max_chain_depth` control (also defaulting to 16) before
either operation's code runs. The fixture has to make the chain's
*device* count exceed 16 while its *image* count does not, which a
qcow2 top image carrying an external data file (`-o data_file=`) does:
it contributes two devices for one backing-pointer hop. Both cases
disable the guard with `if false` and are caught, through the real
binary, by `TestAdversarialChainDeviceCount` in `tests/test_adversarial.py`
-- the same test module that builds the fixture, since no static
`instar-testdata` image has this shape.

Then **3 subcluster cases**, the first of the three groups not about
a differencing format at all. It is here because the defect it
guards is the same class as the rest -- a span the reader never wrote,
returned to the caller under a successful read -- and because the
differencing work's own fuzz target is what found it. An extended-L2
qcow2 entry can mark a subcluster allocated while naming host offset
zero, which is a contradiction: there is no host cluster to read it
from. The wide arm of the fill loop, taken when the device's sector
size exceeds `cluster / 32`, once matched no arm for it and left the
caller's buffer untouched (issue #650). qemu calls the entry INVALID
and fails the read, and instar now does the same, by name. One case
removes that refusal, so the read reports success over a buffer
nothing wrote; the other removes the classifier's alloc-bit check,
which is the vacuity guard -- without it a green test would prove only
that the read never reached the refusal. Both are `rust_case` against
the crate's in-memory subcluster fixture, whose test reads through
both the narrow and the wide arm. `docs/quirks.md` records the
refusal. The third removes the split that cuts a chunk at a qcow2
device's own cluster boundaries: without it, a run of unallocated
subclusters handed to a qcow2 backing file with smaller clusters reads
one backing cluster's worth from the wrong place and leaves the rest of
the buffer unwritten. Its test reads over backing files whose clusters
are stored in reverse order on the host, so a read that runs on into
the next host cluster cannot land on the right bytes by accident.

Then **12 data-device cases**, guarding the fix for issue
#792. The host puts a qcow2's external data file in the device slot
immediately after the image that owns it, inside its chain segment.
Before the chain config marked it, the reader took the slot after a
data-file image for the layer under it, and a cluster the image left
unallocated read the data file at the virtual offset instead of the
backing file or zeros, under success. Now the host sets
`FLAG_DATA_DEVICE` on each data device, the reader steps over a marked
device at the top of its device loop, `init_chain_states` refuses a
config whose marks are not where the host puts them
(`ChainConfig::data_devices_are_owned`), and a descriptor's extent walk
is bounded by its own slice of the extent table
(`ChainConfig::device_extents`) -- the extents take no device slots of
their own, so a descriptor and all of them are one device.

Three cases remove the reader's skip, each caught by a different test
in the crate's subcluster fixture, which now lays its devices out as the
host does: a wholly unallocated cluster with a backing file behind the
data device, the same with none, and a run of unallocated subclusters,
which reaches the next device by descending rather than by `continue`.
One removes the extent walk's bound, caught by a read past a
descriptor's last extent whose next device is the other input's image,
which is `compare`'s layout. Six remove one clause each of the layout
rule, caught through `init_chain_states` by a config that breaks only
that clause; one of the six loosens "the slot after the owner" to "any
later slot". The last two are the host's half, in `write_chain_device_entries`:
writing a data device unmarked, and passing an info operation's flags
through with the mark intact. Both are caught by a `vmm` unit test that
reads the host's config back as the guest's own type and checks it
against the same rule.

Then **7 descriptor-attachment cases**, on the host side of reading a
VMDK descriptor made of separate extent files. The extents are laid out
into the one device they make up twice over -- once for the table the
guest reads, once to open the files as that device -- so the first case
measures the files per pass instead of reading the one measurement
chain discovery took: a file rewritten between the passes then puts the
same extent at two offsets, and the guest reads inside the wrong extent
and is told it succeeded. The second reads an extent the host could not
measure as zero bytes long, which stacks every later extent on top of
it. The third guesses `FLAT` for an extent that reached attachment with
no kind, so a sparse extent's header is served as data. The fourth
attaches a descriptor for writing, where a write crossing a member
boundary cannot be routed to a file. The fifth and sixth restore an
unguarded `open` on a path the descriptor named -- the allowlist
constrains where such a path may point, not what kind of file it may
point at -- in the extent-header read `instar info` reaches and in the
device the extents make up; each is caught by a test that opens a FIFO
on a thread and fails if the answer does not come back, so the
regression is a failure rather than a suite that stops (issue #936).
The last stops the device requiring each member to be a regular file.
Only a regular file has a length to compare against the span the
descriptor declares, so a FIFO, a block device or a character device
among the extents would contribute its whole span as zero padding and
the read would succeed -- a wrong answer reported as a success, where
qemu-img cannot get the node's length and errors out.

Then **7 split-descriptor cases**, on the emitter that writes a
`twoGbMaxExtentSparse` or `twoGbMaxExtentFlat` descriptor. The
descriptor is compared byte for byte against what every pinned qemu-img
build writes, so most of these are caught by that comparison; what the
group is really checking is that a narrow test notices each one too,
because a single broad golden comparison tells you something broke
without saying what. They are described here in the order the script
runs them, so the group can be checked against `rust_case` entries
without matching prose to code by hand.

The first drops the `ddb.toolsVersion` line qemu has written since
6.2.0. The second gives a sparse layout the flat `-f` name infix, so
every extent line names a file that was never written. The third
formats the extent index to a floor of two digits instead of three,
turning `image-s001.vmdk` into `image-s01.vmdk`. The fourth stops
clamping the final extent to the remainder, so a 5 GiB image claims
three full 2 GiB extents and over-reports its own size; it is caught in
the layout rather than the descriptor, because that is where the clamp
lives. The fifth removes the blank line between `#DDB` and the first
`ddb.` line, which is the one piece of whitespace the three
single-extent emitters do not have and so the easiest to copy wrongly.
The sixth drops the ` 0` start offset from a flat extent line, the only
one of the four differences between the two subformats that had no
narrow test of its own until that case was added. The last makes a
`put` that does not fit copy the bytes that do, instead of skipping the
write whole, which is the buffer contract every descriptor builder in
the crate shares and the one thing a short-buffer test can check that a
full-buffer test cannot.

The third case is why the group exists in this form. The test named for
the padding rule asserted only that `image-s999.vmdk` and
`image-s1000.vmdk` appear, which checks that three digits is not a
*cap* -- both print in full at any width -- and never that it is a
*floor*. The mutant survived it, and only the broad golden comparison
failed. The test now also asserts `image-s001.vmdk` and
`image-s099.vmdk`, and kills it.

Then **4 split-flat-create cases**, on the host path that writes a
`twoGbMaxExtentFlat` image: the previous group guards the descriptor's
bytes, these guard what `create` refuses before it writes any. Three
turn a refusal into a plan that succeeds, which each named test sees as
an `unwrap_err` on an `Ok` rather than as a different assertion or a
build error. The first lets the extent count exceed what the guest's
extent table holds, by bounding at one past the limit instead of at it:
sixty-five extents stop being refused while sixty-four stay accepted,
so the mutant is confined to the boundary the test is named for. The
second disables the zero-size guard, which would otherwise emit a
descriptor with no extent lines at all. The third stops a derived
extent that already exists being refused, which is the divergence from
qemu-img this subformat chose deliberately.

The last is on the cleanup rather than a refusal. It records every
opened file as one this run created, which is what the code did before:
a failed create then deletes the descriptor it truncated even though
the user had it beforehand. It is caught by an assertion on the
surviving file rather than by an error, because the create fails either
way -- what differs is what is left on disk afterwards.

Then **8 data-file entry cases**, guarding the fix for
issue #803. qemu applies two rules to the L2 entries of an image with
an external data file, after an entry has classified as valid: a
compressed entry is refused, and so is a host cluster offset that is
not the guest cluster offset, because qemu maps a data file one to one.
Without the second rule instar read the data file at the entry's offset
and returned the wrong bytes under success. Two cases remove one rule
each, and each is caught through the chain reader by a test that reads
every entry shape the rule covers through both the narrow and the wide
arm. One removes the rules' deference to the invalid-entry refusal,
which qemu reaches first, caught by an entry that is both invalid and
moved. One removes the reader's refusal arm, so a refused entry reads
as success over a buffer nothing wrote. Two remove the rule from the
classic `measure` walk and the extended `map` walk, caught by a unit
test of the metadata walkers. The last two are the host's half: the
`vmm` decoder no longer captures the refusal, or the run loops no longer
see it, and the reason falls back to the generic failure text.

Then **2 host-offset refusal cases**, guarding the host's half of the
fix for issue #812. qemu applies two further rules when it turns any
L2 entry into a host offset, in `qcow2_get_host_offset` rather than in
its subcluster classifier: a host cluster offset that is not a multiple
of the cluster size, and the all-zeroes flag in an image whose version
predates it. Neither is a data-file rule, so the host renders them from
their own function behind the same entry point, and both cases break
that path rather than the rules themselves: the `vmm` decoder no longer
captures the refusal, or `l2_entry_refused` no longer reports it, so a
refusal the guest raised reaches the user as the generic failure text.
That is #665 again, which is why the data-file pair above exists, and
the pair here keeps the third refusal from drifting out of the same
guard. The rules' own guest-side half is checked by the `qcow2` crate's
unit tests and is not yet mutated here.

Then **6 VHDX metadata cases**, guarding the rules that decide whether
a VHDX metadata table and its parent locator are sound (#576, #662).
Three are the metadata table's: a recognised item listed twice
accepted, an item's extent taken from its declared Length even when
that is shorter than the bytes the reader reads, and the overlap check
itself removed. The overlap check is only as good as the extents it is
given, which is why the two rules that decide them are cases of their
own. The other three are `VhdxParentLocator::usable`: a locator with
more entries than the parser retains refused (a bound of instar's, not
a fault of the image), a locator whose `key_value_count` exceeds its
own item accepted, and a foreign `LocatorType` accepted. All six are
caught by `vhdx` crate unit tests. Writing the overlap case found that
the test it names had been passing for the wrong reason: it laid the
locator over File Parameters, so the image was refused for an invalid
block size whether or not the overlap was checked.

Then **4 VHD footer-copy cases**, guarding the refusal of a VHD whose
footer copy at offset 0 fails its checksum (#583). Detection probes a
cookie at offset 0 as a VHD, as qemu does, and the reader refuses; the
cases break each link in turn. One gates header detection on the
checksum again, which made every operation treat the file as raw and
had `convert` exit 0 writing the VHD's own structures out as disk
content; a `shared` unit test catches it. One stops the host capturing
`info`'s refusal marker, caught by a host unit test of the rendered
wording. The other two go through the real binary: `info` no longer
verifying the copy, and the host exiting 0 when `info` sends no result,
which is what `instar info` did for every refusal before this group
existed. Both are caught by
`TestVhdFooterCopyChecksum.test_a_differencing_child_is_refused`.

Another group is **4 partial-last-block cases**, guarding how `check`
sizes a VHDX's partial last block (#797) and how many BAT entries a
VHDX without a parent has (#626). When the virtual size is not a
multiple of the block size, the last payload block holds only the
remainder, and qemu allocates a fixed image's partial last block only
that far. `check` bounds that block by its short length against the
end of the file, but tests it against the declared regions as a whole
block, because its slot is still a whole block and a dynamic grow
makes the block whole in place. One case clamps the block to the
whole block size, which calls qemu's own fixed image truncated. One
takes the length from the BAT index instead of the payload index;
the two agree inside the first chunk only, so it is caught by the
image whose partial block lies past the first chunk, which the host
`qemu-img` writes at test time. One sizes the overlap test by the
short length, caught by a copy of the 17 MiB fixture whose region
tables declare a region in the unused tail of the slot. These three
run through the real binary and are caught by `TestVhdxFixedReads`
in `tests/test_vhdx_fixed_fixtures.py`. The fourth counts
`n + n / chunk_ratio` entries for `n` payload blocks instead of
`n + (n - 1) / chunk_ratio`, one too many whenever the blocks exactly
fill their last chunk, and is caught by the `vhdx` crate's test at
each group edge.

The last group is **12 output-extent cases**, guarding the table of
extents the host hands the guest to describe a multi-extent output. Ten
weaken one of the ten rules the guest checks before it trusts the
table, and each is caught by the one unit test in the `shared` crate that
breaks only that rule: the count dropping its non-zero check, the first
extent allowed away from offset zero, a zero kind accepted, a zero
reserved length accepted, a reserved length or a virtual span that is
not a whole 512-byte sector accepted, a zero virtual span accepted, and
the run-end and span-sum `checked_add`s made wrapping. One of the ten
weakens exact tiling to merely ascending, which is the rule the read
side applies. It matters most, because the
host computes this layout and a run one byte past the end of the one
before it means the two sides disagree about where bytes go; only a
test with exactly that gap tells the two rules apart.

The eleventh is not a table rule but the skew gate on the page itself:
it drops the version check from `OutputConfig::is_valid`, which is the
only thing in the tree that refuses a page written to a layout this
build does not know. The two sector-alignment cases are there because
the read side holds that invariant by rounding every extent's file
length up to a sector before laying the next extent after it, and a
boundary inside a sector would leave a sector of the output that no
write could reach.

The twelfth is not a table rule either. `OutputExtent::run_holds` is
the room rule a writer of sparse extents asks before it writes a byte:
whether an extent's reserved run holds the whole of its span as well as
the metadata length the caller states. The caller states that length
because the `shared` crate has no dependencies and cannot compute a
VMDK geometry, which is also why the rule is a method here and not a
clause of `extents_are_sound`. The case narrows `<=` to `<`, refusing a
run its span and metadata exactly fill — which is every run instar lays
out, since the host reserves each one as the span plus the metadata
rounded up to a sector. That reservation rule is why the `create`
operation's call is unreachable from the command line, and the rule
moved to the `shared` crate for exactly that reason: with the
comparison inline in the operation, replacing the whole condition with
`true` left all 17 integration tests of the split sparse subformat
passing, because the operation is excluded from the workspace and has
no unit tests where it lives. The guest's call stays as defence in
depth against a host that disagrees with itself, and the arithmetic is
now tested where a test can run.

The next group is **16 output-locate and verify cases**, guarding
`OutputConfig::locate_virtual` and `verify_output_config`. Four weaken
the resolver: the span walk, the device-address `checked_add` made
wrapping, the reserved-run refusal and the `remaining_in_span`
subtraction. Eight weaken the gate, one per refusal (a null pointer, a
zero length, a page shorter than the structure, an invalid page, an
unsound table, the capacity bound exactly and the capacity refusal
altogether) plus the sector-size multiplication that makes the
comparison one in bytes.

Three more guard the gate's rule that every reserved run is a whole
number of the *output device's* sectors, which is the gate's alone:
`extents_are_sound` holds a run to a whole 512-byte VMDK sector, and
takes `&self`, so it cannot ask the device how large its sectors are.
One removes the rule, one holds the run to the VMDK sector instead of
the device's — the bug the rule was written for — and one spells the
test as a remainder, which faults on the zero sector size the third
test hands it rather than refusing. `create` forces a 512-byte output
sector, so these unit tests are the whole of what exercises the rule.

The sixteenth is the survivor
`output-verify-reserved-total-overflow` described below.

The next group is **24 multi-extent output, host side cases**,
guarding the host's half of a multi-extent output. Three weaken the
concatenated writer: the refusal of a write that leaves its member's
run, the refusal of a write that begins past the last run, and the
half-open boundary that decides which member a write belongs to. Four
weaken the output config page writer: the whole-device-sector rule for
runs and for the capacity, and the two comparisons of the reserved
total against the capacity (widened by a whole device sector, and
tightened to refuse equality). The over-capacity case is widened by a
sector and not a byte because a total and a capacity are both whole
sectors by then, so a one-byte widening cannot change an outcome.

Three guard the refusals that run before anything is created: the
pairing of exactly one extent file with each of the laid-out table's
runs, a derived extent that already exists, and the extent ceiling.
Four more guard the store constructor's own rules: a reserved run of no
bytes and one that is not whole sectors, both of which the guest's
extent table refuses too; the mode a member is created with, which an
extent shares with the descriptor that names it; and the `?` on the
extension, which is the only thing refusing a member that is not a
regular file.

Eight guard the ordering that keeps a descriptor from naming
unfinished extents: a failed write being recorded, the same for a
write whose end overflows, the finalised state being entered, a second
finalise, a finalise after a failure, a write after a failure, a final
length past the member's run, and the wrong number of final lengths.
The last two are the token's extent-count cross-check, and the
decision that makes a pre-open refusal of the store constructor a
refusal to the caller rather than a raw errno.

One thing in this group is deliberately unguarded and worth naming:
nothing mutates away the `self.sync()` call in `finish_extents`. The
`fsync` is not observable from a test, here or in the store's own
`sync` tests, and the project has no portable way to inject a failed
one, so the case would be a documented survivor whose reason is "a
missing fsync cannot be seen" -- which is this paragraph. What holds
"every member is synced" is that the function reuses the store's own
`sync` loop rather than keeping a second one; what nothing holds is
that it calls it at all.

The last group is **4 split sparse create cases**, guarding the
per-extent planner each extent of a `twoGbMaxExtentSparse` create is
written from. Three are about the two grain directories, which hold
different entries because each addresses the grain tables immediately
following itself: one fills both copies as the redundant one, one
fills both as the primary, and the third hands the header builder a
redundant-directory offset of zero, which clears `FLAG_USE_RGD` and
declares an extent with no redundant copy. The fourth drops the rule
that an extent's file begins on a whole 512-byte sector. Each names a
unit test in the `create` crate, which is where the directories'
entries are asserted against the geometry the qemu pin corroborates --
the one property a structural comparison with `qemu-img` cannot
check, since the structural parser reads neither directory.

The final group is **14 split convert cases**, guarding the refusals
and the sparse writer behind `convert -O vmdk --subformat
twoGbMaxExtentFlat` and `twoGbMaxExtentSparse`. Four remove or loosen the
64-extent ceiling, which both subformats share: once as the host's own
unit test, once through each subformat's integration test, and once as
an off-by-one that admits 65 extents. Two let `-c` through for each
subformat, and two misspell a subformat so the allowlist no longer
admits it.

Three mutate the straddling-sector rule and name the `vmdk` crate's own
unit test, not the integration path. Convert gives the output device the
smaller of `--sector-size` and the grain, so the metadata region always
ends on a device-sector boundary and no convert produces a straddling
sector; a mutant judged through convert would survive because nothing
reaches it, which looks the same as a missing test. The three emit the
sector early (so it is written twice), never write it, and let the first
grain overwrite the room the metadata tail needs.

Three guard the table entry for an unallocated grain, which must stay 0:
the crate's unit test, the same mutation through a rebuilt guest against
the pinned bytes, and a guest that writes an all-zero grain instead of
skipping it. A writer that populated every entry reads back correctly and
differs from qemu-img only in bytes, so the byte comparison is the one
that matters.

Most of the reader cases name a test in the `qcow2` crate and run it
with the full input-format feature list, because the
arms are behind `vhd-input` and `vhdx-input` and a run without those
compiles the mutation away and reports a pass nobody earned. Several
also break a unit test in the `vhd` or `vhdx` crate, which is
deliberate duplication: the crate test pins the helper and the case
here pins the arm that calls it. Running one named test in one package
is what keeps them separate, since `make test-rust` stops at the first
failing crate and would otherwise never reach the arm.

Some name a `vhd` or `vhdx` test instead, because the property is
genuinely the crate's and not the arm's — `--list` shows which, so
the number is deliberately not written here. The arm calls the
ownership coalescer once per run, each time with a correct starting
byte, so a coalescer that stops at a bitmap byte boundary serves the
same bytes in two runs instead of one and no arm test can see the
difference. The same goes for a chunk group of no sectors, which is a
property of the state's geometry rather than of any read. That is not
a weak arm test; it is where the property lives. Each such case says
so where it is defined, and each was established by watching the case
fail while it named an arm test.

**3 survivor cases** are among them: `rust_survivor_case` asserts that
a mutation is *not* caught, with the reason recorded at the case.
`output-extent-count-non-zero` drops the zero half of the output
extent table's count rule; it survives because a count of zero leaves
the extent slice empty, so the first-entry rule refuses the table
anyway. The explicit check is kept so that the count rule does not
depend on a later rule's ordering, which makes the redundancy
deliberate rather than dead.
`output-verify-reserved-total-overflow` makes the capacity check's
overflow arm accept; it survives because the arm is unreachable once
`extents_are_sound` has passed, the runs then tiling exactly from zero
so that their total is the last run's end and cannot wrap. The arm is
kept because a wrapped total compares small and would admit the one
table nothing before it refuses.
`vhd-read-classify-stops-at-the-first-mixed-verdict` applies an early
exit a review suggested for `classify_vhd_chunk_ownership`; it
survives because the classifier's full walk is also the chunk's
validation, and `read_vhd_child_runs` repeats that walk and refuses an
undescribed stretch by itself. The change is therefore
behaviour-preserving, and declining it keeps two independent checks on
a fail-closed path rather than one. The verdict is inverted for these:
surviving scores `SURVIVOR` and passes, and being *killed* scores
`FAIL` — not because catching a bug is bad, but because it means the
recorded reason no longer holds and the comment is now lying. A
surviving mutation is a real result about the tests, and keeping it as
a case means the next person to meet it reads the reason instead of
concluding the test is weak.

Four of the integration cases (`oracle-*`) name the libvhdi
cross-check in `tests/test_differencing.py`, which skips without
`vhdiinfo` on `PATH` (Debian: `libvhdi-utils`). A skipped test scores
`BROKEN`, not `PASS`, so the harness needs that package installed to
report a clean run; it warns once up front when it is missing.

A full run took **4m59s** on a warm tree with `vhdiinfo` present and
everything passing, and 4m43s when it held 57 cases; an earlier run
of the same tree took 9m38s because it also had to build a docker
image. Before the reader cases existed the writer cases alone took
2m32s, 2m44s and 3m35s on three measured runs. Those are observations rather than estimates:
an earlier "about two minutes" here was a guess, and an understated
figure invites the reader to assume a run has hung. Expect a spread,
which is cargo and docker layer caching. The writer cases are
dominated by the 24 `make instar` rebuilds their integration tests
need; the reader cases need no rebuild but each recompiles the
`qcow2` crate in release with the full feature list. The five compare
cases are integration cases too, so they add ten more rebuilds: four
of them together measured 1m51s on a warm tree.

Both devcontainer images must already exist, because
`tools/cargo-in-container.sh` and the integration cases run them
rather than building them. On a machine that has neither, `make
instar-devcontainer` and `make instar` build them first, and that is
tens of minutes rather than minutes.

```bash
tools/mutate-differencing.sh          # every case
tools/mutate-differencing.sh --list   # the case names, run nothing
tools/mutate-differencing.sh NAME...  # only the named cases
tools/mutate-differencing.sh --self-test        # check the verdict classifier
tools/mutate-differencing.sh --check-patterns  # do the mutations still land?
```

Three things run in the `ci-tooling` job, because a full run needs
docker, testdata and `/dev/kvm` and so never runs on a pull request —
which would leave the harness free to rot unnoticed, and a harness
that has rotted quietly is worse than none, because its green is
trusted.

| Guard | Answers | Cost |
|---|---|---|
| `--self-test` | does the verdict classifier classify correctly? | milliseconds |
| `--check-patterns` | does every mutation still have exactly one place to land, and do the case, reader and survivor counts here and in the script still agree? | a few seconds |
| `tools/ci/test-replace-once.sh` | does the literal replace helper still refuse zero and multiple matches? | milliseconds |

None of them needs docker, a venv, testdata or a build.

`tools/mutate/output-integrity.sh` is a second, smaller harness, for
the output-integrity guards (#883, #946, #951, #985): which files a
finished conversion flushes, what a `--no-create` target is measured
against -- a regular file by the stat before the open, a device by a
seek to the end of the descriptor -- and whether its length, its own
bytes under the guest's zero-padded final sector, and its zero ranges
survive, which files a failed `create` removes, what a failed flush
does to each subcommand's output, and what the three passes that finish
an output do when the output is not a regular file. It also holds the
one guard on the JSON report's punctuation: the comma after the
`format` key, which only a remote source of a dirty-flag-omitting
format can make wrong. Twenty-one cases as
of round five. Each case breaks
one guard, rebuilds and requires a named test to fail -- an integration
test for most, and `make test-rust-one` for the three mutants only a
Rust unit test can reach. One is a reopen that waits for a FIFO reader,
which is not a state the integration suite can arrive at, because a
FIFO refuses a structured writer's first non-sequential write long
before any post-pass; it is killed by its timeout rather than by an
assertion, which is why every case runs under one. The other two are
the `-n` finishing pass acting on a file it never measured, and holding
a device to a length -- a replacement between the guest's last write
and the post-pass, and a block device, are both outside what the
integration suite can arrange.

Where it keeps the pristine copy of a file it is about to corrupt is
`tools/mutate/backups.sh`, shared with the differencing harness rather
than written twice: a copy inside the repository, gitignored so it
outlives a `kill -9`, named by the file's full relative path, and found
again at the start of the next run, which refuses to start on top of
one. Both properties were learned the hard way in the older harness --
a mutation compiles and passes pre-commit, so a tree left mutated is a
tree nothing else in the workflow objects to, and a run that backs the
mutant up as pristine turns a crash into a guard that silently stopped
being checked.

A full run needs docker, a venv and `/dev/kvm`, so like a full
differencing run it is a developer tool rather than a CI job.
`--check-patterns` needs none of them: it counts each case's search
literal and reports the ones with nowhere to land, in about a second,
and it runs in pre-commit and in the `ci-tooling` job. That exists
because the literals are pinned byte for byte, indentation included --
three cases drifted when the output-finishing passes moved out of
`main.rs` into `src/vmm/src/output_finish.rs`, and nothing said so
until the harness was next run by hand.

The harness is kept rather than improvised per round because a guard
whose mutant was never run is a guard nobody has shown can fail -- and
one of the first nine cases did survive its first run, which is how
`convert -n` into a symlink to a too-small target turned out to be
accepted rather than refused. The case count deliberately does not
appear here: a count in prose is one more place to go stale, which is
what it did. `--check-patterns` prints it.

`tools/mutate/address-policy.sh` is a third harness, for the remote
input's address policy, its two environment variables and the fetcher's
diagnostic bitset: the NAT64
and tunnel prefixes that carry an IPv4 address inside an IPv6 one, the
IANA special-purpose IPv4 ranges, the reading of
`INSTAR_FETCH_ALLOW_LOOPBACK`, the reading of
`INSTAR_FETCH_TRUST_ANCHOR` -- its bound, its refusal of an empty file
and the line it prints about having replaced the public roots -- the
refusal the fetcher owes a peer whose init datagram the socket layer
would not take, and the shift that chooses the bit a
reported failure class is recorded by. It is the cheapest of the three
to run: every guard it breaks is reachable from a Rust unit test, so a
case is a crate rebuild and one test module, with no `instar` binary, no
integration suite and no `/dev/kvm`. It shares
`tools/mutate/backups.sh` with the other two and has the same
`--check-patterns`, which pre-commit runs.

Some of its cases widen a range rather than removing a check, because a
deny list's tests are the ones most likely to be satisfied by a function
that does nothing: a table of refused addresses passes against a screen
that refuses everything, and a table of permitted ones against a screen
that refuses nothing, so both halves of the table need a mutant of their
own.

`tools/check-no-capability-claims.py` is a related but separate tool,
not one of the three above: it fails, naming the line, if anything in
the tree says instar cannot read or compose a differencing image — a
claim that was true when it was written and became false once
five operations learned to compose one. It runs in the `ci-tooling`
job, with its `--self-test` beside it; until #663 it ran nowhere, and
the only evidence the convention held was a one-off `exit 0` recorded
in a plan file.

It reads whole paragraphs — runs of non-blank lines, flattened —
across `src/**/*.rs`, `tests/**/*.py`, `docs/**/*.md`,
`tools/**/*.py` and `scripts/**/*.py`, so
Rust comments and block comments, Python docstrings, assertion
messages and Markdown prose all fall out of one pass. That breadth is
not incidental. A line-granular grep missed a claim in
`src/shared/src/lib.rs` that wrapped mid-phrase, and a
comment-granular version of the script then missed a second one in a
`tests/` assertion message, which is why it reads string literals and
prose rather than comments alone. Expect it to flag a docs page or a
test message, not only a `//` comment.

One tree is excluded on purpose: `docs/plans/` records what was true
when each plan was written and prescribes the sweeps that made it
false. Editing it to satisfy the script would falsify a record.

Build trees are excluded for a duller reason: `src/target/` and
`tests/.venv/` are inside two of the globs, and pathlib matches dotted
directories, so a developer who had built the tree scanned 1,199 files
where CI's fresh checkout scans 277. Those 922 extra files are
generated and vendored code, where a claim would be reported against a
path nobody can edit — and the two counts disagreeing makes the figure
the script prints useless as evidence.

Which trees those are is git's answer and not a list here: the scan
asks `git check-ignore` about everything its globs matched and drops
what git ignores. The first version of the exclusion was a hardcoded
prefix tuple and had already drifted — `.gitignore` is `**/target/`
and `src/fuzz` carries its own, so `src/fuzz/target/`, where the
cargo-fuzz crate builds outside the main workspace, was ignored by git
and scanned here. A tree git cannot be asked about, such as an
exported source drop, falls back to the prefixes, and the self-test
reports that check as skipped rather than failing on it.

The pattern is anchored on what a claim says instar cannot act *on*
rather than on the verb, because that is what decides whether the
claim is false. An unscoped claim naming a differencing image or a
parent as the thing instar cannot read or compose is flagged; a scoped
one that happens to use the same words is not — "a chain instar cannot
compose", said of a differencing image whose own parent is itself
differencing, is still true and stays clean, as does a statement about
any unsupported source. The script's own docstring and `--self-test`
carry the specimens; this page deliberately does not spell the flagged
form out, because a page containing it verbatim is indistinguishable,
to anyone skimming, from a page making the claim — and the checker
reads this page too.

`--self-test` pins sixteen checks: nine claim forms it must flag or
clear, each one that actually appeared in this repository, and seven
about the scan itself. That it reads files at all from a working
directory other than the repository root exists because the script
globbed relative to the current directory and reported a clean tree,
exit 0, having read nothing, whenever it was run from anywhere else;
it now resolves the repository from its own path and refuses to report
a clean tree on a scan that matched almost no files.

The other six are about what the widened scan reads, which the claim
forms cannot see: that every glob matches at least one file, that a
docs page below `docs/` itself is read, that nothing under
`docs/plans/` is, that nothing named in `EXCLUDED` is, that the
ignore filter drops the build trees git ignores and only those, and
that the prefix fallback drops the same two. The per-glob floor is the
load-bearing one.

The fallback is checked because git answers in every checkout, so the
branch that runs when it cannot be asked is the one nobody reaches --
and it is the half that has already rotted once. One expectation over
both halves means a prefix tuple that stops covering a build tree git
ignores fails here, rather than in an exported source drop where
nobody is running the self-test.
The aggregate floor was sized for three globs, and with five any
single glob could stop matching -- the precise failure a floor exists
to catch -- while the other four held the total in the hundreds. The
real scan refuses for the same reason: a glob that matches nothing it
may read means whatever that glob covers is not being checked, which
is reported rather than passed. The nested-docs check is there because
the glob *was* `docs/*.md`, non-recursive, which hid 36 pages
including every commentary page while the docstring presented the
`docs/plans/` exclusion as the deliberate one.

`--self-test` exists because the classifier is the one part of the
harness nothing else checks — everything else is checked *by* it — and
it shipped misreading `FAILED (errors=1)` as a caught mutation, which
no run of the harness itself would have revealed.

`--check-patterns` exists because every search string is pinned to
`src/` byte for byte, indentation included. A `rustfmt` change that
moves a space turns a case `BROKEN`, and without this nothing would
say so until someone spent the full run. It runs as the
`mutation-patterns` pre-commit hook on any `.rs` change, and as a step
of the `ci-tooling` job, which is the backstop for a commit made with
the hooks uninstalled. It reports `LANDS` and
`DRIFT` rather than `PASS` and `BROKEN`, because it applies no
mutation and runs no test and those words are defined above as facts
about a run that did both.

It also reads the case count out of *this page* and compares it with
the script's own constant, so the two cannot drift apart. That is a
recent correction: the check previously compared the script against
itself while the documentation claimed otherwise, which is the exact
species of unverified claim the rest of this section is about.

The verdicts are the point of the script:

| Verdict | Meaning |
|---|---|
| `PASS` | The mutation applied and the named test failed. The test guards the property. |
| `FAIL` | The mutation applied and the test still passed. The test does not guard the property. |
| `BROKEN` | The case proved nothing: the mutation could not be applied, the test never ran (a wrong package name, a build error, a filter that matched no test), the test skipped, or the test does not pass against unmutated source. |

`BROKEN` exists because the interesting failure mode of a mutation
harness is not a test that fails to fire, it is a case that scores a
pass without having earned it. There are three ways that happens, and
the harness closes each:

* **The mutation never lands.** A substitution matching nothing leaves
  the code unchanged, the test passes for the ordinary reason, and a
  naive harness calls that a pass. Every edit therefore goes through
  `tools/replace-once.py`, a **literal** find-and-replace — no regex,
  no `sed`, no escaping rules — that exits non-zero unless the search
  string occurs exactly once in the target file.
* **The test was already red.** A test broken on `develop`, or red for
  an environmental reason, fails again with the mutation applied and
  the failure gets credited to the mutation. Each named test is
  therefore run once against unmutated source first, and a case whose
  baseline does not pass is `BROKEN` rather than `PASS`. Baselines are
  cached per target, so the baseline cost is one run per distinct
  target rather than one per case, and no extra rebuilds
  — the integration baselines reuse the clean binary each case
  restores anyway.
* **The test errored rather than failed.** `unittest` reports an
  exception raised outside an assertion as `FAILED (errors=1)` — the
  same `FAILED` line a caught mutation produces. Matching on the word
  alone meant a missing testdata checkout, which makes `setUpClass`
  raise, scored `PASS` for every integration case without one
  assertion being evaluated. A genuine catch always says `failures=`,
  so `errors=` is now `BROKEN`, and the script refuses to start
  without testdata at all.

The script exits non-zero if any case is `FAIL` or `BROKEN`.

The log of any case that does not pass is kept under
`.mutation-backups/logs/` and named in the report, because the scratch
directory dies with the process and the one moment the `cargo` or
`unittest` output is wanted is when something went wrong. Those logs
are cleared at the start of each run, so a stale one cannot be read as
current.

Naming a case that does not exist is an error rather than an empty
pass: a mistyped name used to run nothing and report `0 cases: 0 PASS,
0 FAIL, 0 BROKEN` with exit 0.

Originals are copied into `.mutation-backups/` (gitignored) before each
edit and copied back afterwards, including on interrupt. Restoring with
`git checkout <path>` is deliberately avoided: it discards uncommitted
work. After a run, `git status --short` should be unchanged and the
`instar` binary rebuilt from clean source.

The backup lives inside the repository rather than in a `mktemp -d`
because a `mktemp -d` dies with the process: a run that is **killed**
rather than interrupted leaves its mutation applied with nothing to
restore from. Since a mutation is a small change that still compiles,
`pre-commit` and `cargo build` both pass on it and nothing downstream
would notice. So the script also **refuses to start when `src/` has
uncommitted modifications**, listing what changed and printing the
exact command to put it back — the surviving backup where there is one,
`git checkout -- src/` otherwise. That turns a killed run into a
refusal at the next invocation instead of a surprise at some later
commit. Pass `--allow-dirty-src` when the modifications are your own
work in progress and you want the harness to mutate on top of them.

Two properties in this area are deliberately **not** mutation-tested.
The `(_, true) => ERROR_PARENT_FORMAT_MISMATCH` arms of
`vhd_opts_from` and `vhdx_opts_from` are unreachable by construction —
the operation refuses a wrong-format parent, and then a format-right
but identity-less parent, before either arm can be reached — so no
single substitution in them changes observable behaviour. And a
fixed-subformat `vpc` child with `-b` is refused on the host before the
emitter sees it, so it is a host-argument case rather than an emitter
one.

## Related Documentation

- [Format Coverage](/components/instar/format-coverage/) - Comparison with oslo.utils format_inspector
- [Format Detection Safety](/components/instar/format-detection-safety/) - Security model for format auto-detection
- [Security Analysis](/components/instar/security/) - Catalogue of image-handling CVEs

## Test Image Generation

Synthetic test images that cannot be created by `qemu-img` are built
by scripts in `scripts/`, as are a few small `qemu-img` images whose
structure or contents the tests need to be exactly known:

- `create-vhd-testdata.sh` — Fixed VHD (disk_type=2); differencing
  VHD (disk_type=4) and differencing VHDX (HasParent) as type-only
  markers with no parent reference, via qemu-img patching; real VHD
  and VHDX differencing chains (parent, aligned and mixed children, a
  third differencing level over one child per format, and each
  chain's intended composed raw image) via Python struct packing
  against the published VHD and VHDX
  structure layouts; and six adversarial
  parent-locator VHDs (absolute path, relative traversal, UNC, URL,
  an over-long unterminated parent name, and mutually conflicting
  locator entries) that are structurally valid and hostile only in a
  path string; and five images written by the host `qemu-img`: fixed
  VHDX of 16M (two whole 8 MiB blocks) and 17M (a partial final
  block), each with the default `block_state_zero` and with
  `block_state_zero=off`, where the `off` ones carry known data
  written with `qemu-io` (0x11 at 0 and 0x22 at 12M; 0x33 at 0 and
  0x44 in the last 64 KiB), and a dynamic VHDX of 131041M with 1 MiB
  blocks, whose BAT exactly fills its region, the geometry #626 was
  about, in 8 MiB on disk. Each of the five must keep the structure of its
  case in `tests/helpers/qemu_pins.py`, which
  `tests/test_vhdx_fixed_fixtures.py` checks. It takes two output
  directories, `create-vhd-testdata.sh [output-dir] [audit-dir]`,
  because the six adversarial fixtures belong in `custom/audit/` and
  everything else in `custom/format-coverage/`. Given one argument the
  audit directory becomes `<output-dir>/audit`, so a scratch run
  writes everything under the directory it was given rather than
  sending twenty files to the scratch tree and six into the real
  testdata checkout. Every file it writes is byte-reproducible except
  the nine VHDX ones, where `qemu-img` stamps fresh GUIDs on each run;
  each is therefore skipped when it already exists, and rebuilding any
  of them needs `REGEN_VHDX=1`. The five qemu-written images are
  independent of each other and of the chains. The parent, the child
  and the grandchild must be committed together when they are rebuilt:
  each of the upper two records the DataWriteGuid of the one below it,
  so a regenerated parent invalidates both images above it. The
  generator re-checks both of those links on every run, including the
  runs that rebuild nothing, so a half-finished regeneration fails
  there rather than in the test suite.
- `create-vmdk-testdata.sh` — Binary VMDK4 with multi-extent descriptor
- `create-luks-testdata.sh` — LUKS v1 containers with inner formats
- `create-native-luks-testdata.py` — LUKS v1/v2 with known encrypted
  content (v1 raw, v2 Argon2id, v1 wrapping QCOW2)
- `create-qcow2-luks-testdata.sh` — QCOW2 with LUKS encryption (crypt_method=2)
- `create-check-testdata.sh` — QCOW2 images with specific corruptions

`tests/test_vhdx_fixed_fixtures.py` checks each of the five
qemu-written fixtures against the structure pin, reads the four fixed
ones through their BAT to check they hold exactly the data the
generator wrote (needing neither qemu nor instar, since both would
agree on an image whose writes never landed), then runs instar's
read operations on them (and on some fixed and convert-built images
made at test time) against `qemu-img`'s answers. Images at the 131041M
geometry get only `info`, `check`, `map` and `measure`, since a full
convert or compare would read 128 GiB; `measure` is compared on
`fully-allocated` only, because instar and `qemu-img` count a VHDX
source's allocation differently. The committed dynamic image at that
geometry is also converted to qcow2, which walks its all-`ZERO` BAT
without reading 128 GiB. A fixed `block_state_zero=off` image of
4608.5M with 1 MiB blocks, whose partial last block lies past the first
chunk, gets the same four operations; `qemu-img` cannot open it (see
"VHDX partial last block past the first chunk" in
[quirks.md](/components/instar/quirks/)), so its oracle is the size it was created with,
and a separate test requires the host `qemu-img check` to keep exiting
2 on it. The 17M fixture's partial last block is also checked cut short
in the file and cut off at its start, both of which `check` must report
as corrupt, and whole, where `check` must report the image as ending at
the end of the file. Its `KNOWN_READ_FAILURES` table is empty, because
instar reads every image there as `qemu-img` does; it is kept for the
next regression, whose entry must still fail with its recorded message
until the fix lands, and one that starts passing fails the test, asking
for the entry to be removed.

Most adversarial and CVE-reproducer image generation scripts live in
`instar-testdata/scripts/` (the private testdata repository), not in
the public `instar/scripts/` directory, and include scripts for
compression bombs, circular/deep chains, integer overflow headers,
boundary values, format confusion, and CVE reproducers.
`create-vhd-testdata.sh` above is the one public exception: its
adversarial parent-locator fixtures live alongside its differencing
chains so that both share one generator and one structure pin.

Generated images live in `../instar-testdata/custom/format-coverage/`
and `../instar-testdata/custom/audit/` (adversarial images).
The test manifest (`tests/manifest.json`) references them with
`generated_by` and `skip_qemu_img: true`.

## Cross-version qemu-img baselines

`instar-testdata` ships a per-qemu-version baseline matrix
generated by `make baselines-info` / `make baselines-check` /
`make baselines-measure` (and aggregated via `make baselines`),
plus a `create-info-json` matrix produced by
`python scripts/generate-baselines.py --command create`, and a
`dd-info-json` matrix (produced by `--command dd`) recording the
`qemu-img info` JSON of the dd output for each `(format, window)`
case across all 80 qemu-img versions
(`instar-testdata/expected-outputs/dd-info-json/`).
Each command writes recorded stdout / stderr / exit-code triples
to `expected-outputs/<output-type>/[bucket/]<version>/<image-id>.{stdout,
stderr,meta.json}`, then `make profiles` deduplicates them into
profile buckets via `scripts/detect-profiles.py`. instar's
integration tests select the matching baseline for the locally
installed qemu-img version. Currently 80 versions are covered
(6.0.0 through 10.2.0). The measure baselines additionally use
a `_size/` pseudo-bucket for `--size`-mode invocations that have
no source image, and a `__<target>` suffix on source-image
filenames to record both `-O raw` and `-O qcow2` measurements
of the same image. The create baselines bucket by target format
(`create-info-json/<target>/<version>/<case-name>.{stdout,…}`)
and run a two-step pipeline (`qemu-img create` then `qemu-img
info --output=json`) — the recorded artefact is the info JSON
on the produced fixture, not create's own log line. Case names
like `1M-default` recur under every target, so `detect-profiles.py`
names create-info-json's derived profile files `<target>-<case>`;
flattening them under bare names silently discarded four of the
five targets until 2026-08-11. Output types whose case names
already encode the target (dd, map, measure, snapshot-list) are
left unprefixed, so the prefix is decided per output type rather
than per file and a consumer can always build the name it wants
from `(target, case)`. Per-
invocation random fields (vmdk `cid` / `parent-cid`, vhdx
header-id) prevent dedup from collapsing duplicate-output
versions, so each version gets its own profile; the comparison logic excludes those random fields from the
field-equivalence check.

**`bench` has no baseline matrix, on purpose.** Its deterministic
output — the header line, the optional flush line, the validation
messages and the exit codes — depends only on the arguments, not on
the qemu-img version. The one line that does vary carries a timing
value, which is not comparable across versions, across hosts, or
even between repeat runs on one host. A bench baseline would
therefore record either nothing that moves or a number no comparison
may use. `tests/test_bench.py` cross-validates the header line
against the locally installed `qemu-img` instead, asserts the
completion line's shape rather than its value, and registers the
deliberate differences in `KNOWN_BENCH_DIVERGENCES`.

### Adding or refreshing one baseline

`scripts/generate-baselines.py` in `instar-testdata` takes repeatable,
exact-match filters, so a new fixture or create case no longer needs a
full run across all 80 versions. `--image ID` selects manifest images
and applies to `info`, `check`, `compare`, `measure`, `map` and
`snapshot-list`; `--case NAME` selects case names and applies to
`create`, `resize`, `amend`, `bitmap`, `dd`, `rebase`, `commit` and
`measure`. `measure` takes both (a `--size` axis and a source-image
axis); one filter runs the sub-mode it names, both run both. A filter
that matches nothing exits 1 rather than running empty.

Both filters match by name across every target that defines one, so
`--case 16M-fixed` regenerates the vhd case of that name as well as the
vhdx one; three of the current case names are shared that way. Check
`git status --porcelain expected-outputs` after a run to see what
actually moved rather than assuming the target you had in mind. Run
from the `instar-testdata` checkout:

```bash
scripts/generate-baselines.py --command map --no-commit --image vhdx-fixed-16M
scripts/generate-baselines.py --command create --no-commit --case 16M-fixed
scripts/detect-profiles.py --no-commit
make validate-profiles
```

`make baselines-create` and `make baselines-map` run the unfiltered
form; neither is part of the umbrella `baselines` target, because they
write real disk blocks (create) or walk every safe image at every
version (map), so prefer the filtered form.

**Always run `make validate-profiles` after a regeneration**, in the
`instar-testdata` checkout — it is a target there, not in instar. It
checks, for every version in each output type's `version-map.json`, that
the mapped profile holds a byte-identical copy of each of that version's
source files, and it exits non-zero on any mismatch, orphan file or
*profiled* output type that compared nothing. An output type with no
`version-map.json` is reported as "not a profiled output type" and
skipped, which is not a failure: several output types have no profiles
directory at all. The derived profiles have gone
silently wrong twice while the raw baselines were fine and the suite
stayed green: once by stamping a stale snapshot into every profile, once
by flattening buckets so a third of the files were dropped. Two
defects of the same shape have since been fixed in `detect-profiles.py`
(a raw change that never reached the profiles, and hand-authored goldens
dropped when a profile boundary moved). Nothing else notices these, so
the validator is the check.

**The create-case list is mirrored in two repositories.** `CREATE_CASES`
in `tests/test_create.py` mirrors the generator's `CREATE_CASES`, and
the two must land together. Drift shows as
`test_create_cases_match_baselines` failing in one direction: "baselines
on disk not in CREATE_CASES" means the generator and testdata moved
ahead of instar; "CREATE_CASES entries with no baseline" means instar
moved ahead of testdata. The coupling holds for reverts too, and that
is the direction that catches people: reverting the instar-side case
list needs the matching testdata commit reverted with it, and vice
versa, because `tools/ci/prepare-testdata.sh` clones testdata's
default branch unpinned and the assertion runs both ways.

**So is the placeholder vocabulary in recorded output.** A baseline has
the image's own path rewritten to `$FILENAME`, and a file a create
subformat wrote beside it — vmdk's monolithicFlat extent — rewritten to
`$FILENAME` plus the suffix its name adds, so a flat extent reads
`$FILENAME-flat`. The generator writes it from `sibling_placeholder()`
in `scripts/generate-baselines.py`; instar reproduces it in
`_placeholder_for()` in `tests/helpers/info_json.py`. The two rules are
deliberately not identical, and `_placeholder_for`'s docstring says how:
instar's is the stricter side, accepting only the suffixes it knows, so
an unrecognised neighbour fails the comparison with a visible path
rather than being normalised away. A new multi-file subformat has to be
taught to both.

**Reading a baseline failure: which side is "reference"?** In
`tests/test_map.py` and `tests/test_measure.py` the baseline
comparisons call `assertEqual(instar_output, baseline, ...)`, so
testtools labels *instar's output* "reference" and the baseline
"actual". That is the reverse of what the words suggest; read a
divergence there as "reference = instar, actual = qemu-img baseline".
`assert_info_equivalent` in `tests/test_create.py` passes the baseline
first and reads the conventional way. Check the argument order before
deciding which side moved.

### qemu-img create pins

`tests/golden/qemu-create-pins.json` records what every static
`qemu-img` build in `instar-testdata/qemu-img-binaries/x86_64/`
writes for the commands in `tests/helpers/qemu_pins.py` (`CASES`):
VHDX create and convert (as a structural summary from
`tests/helpers/vhdx_structure.py`, including the BAT), what
preallocation changes for vpc, vmdk and vhdx, the vmdk
monolithicFlat descriptor, and the vmdk `twoGbMaxExtentSparse` and
`twoGbMaxExtentFlat` subformats, which split an image into extents of
at most 2 GiB. Results are grouped by outcome, so a version boundary
shows up as a case with more than one group.

Each preallocation mode records whether its image has the same bytes
(`same_bytes_as_off`) and the same allocation
(`same_allocation_as_off`) as a `preallocation=off` image. The `off`
entry compares two `off` images, and the bytes that differ between
those images are masked out, so its `same_bytes_as_off` is true by
construction. Only its allocation comparison is measured. The `falloc`
and `full` entries are the ones that carry evidence.

Two masks decide which bytes are not evidence. Bytes that differ
between four `off` images are masked by observation, which catches
anything random at create time: GUIDs, CIDs and the checksums over
them. Observation cannot catch a field that changes slowly, so those
are masked by format in `known_volatile()`: the VHD footer's
timestamp, UUID and checksum, whole, in every footer qemu writes. The
timestamp is a big-endian seconds counter, and a sample a second wide
sees only its low byte move. When the mask was observed alone, a run
that crossed a 256-second boundary between the `off` images and a
mode image failed the pin (#939). A new format with a clock or
counter in its metadata needs an entry there; retrying does not cover
it.

A split-subformat case records the normalised descriptor and, beside
it, the extents it names: `extent_names`, each name with the image's
stem replaced by `$STEM`, so the pin holds the naming scheme and not
a scratch path; `extent_lengths`, the length of the file each extent
line names, resolved against the directory holding the descriptor,
`null` for one that is not there and the string `refused` for a name
that resolves outside that directory -- a writer that failed to create
a file it promised and one that pointed at a file the image does not
own are different findings; and, for a sparse extent, the
`structure` that `tests/helpers/vmdk_structure.py` reads, which
carries the VMDK4 header fields a reader walks the extent with. The
names and the lengths come from the descriptor qemu wrote rather than
from qemu's naming rule, so an extent named wrongly or never created
reads as a missing file instead of being looked for under the name it
should have had. Two cases, one per subformat, put a file where the
second extent is about to go and keep a second hard link to it, so
their `existing_kept_lengths` says whether qemu truncated that file in
place or replaced it. Both writers are measured because they take
different paths: a flat extent is extended to its full declared
length where a sparse one is written a header.

What a split image costs to store decides which of these can be
fixtures. A split-sparse image's extents are stored as fixtures; a
split-flat image's cannot be, because git-LFS stores a sparse file's
holes as bytes. Measured: `downloaded/qemu-iotests/d2v-zerofilled.vhd`
is 264,308,224 bytes apparent and 512 KiB allocated in the checkout, but
its LFS object is 264,314,880 bytes. A `twoGbMaxExtentFlat` extent is a
full-length 2 GiB sparse file, so a 33 GiB split-flat image would be a
33 GiB LFS object, where the same image's split-sparse extents are a few
hundred KiB each. That is why a test that needs a split-flat image makes
one at run time with `tests/helpers/vmdk_split.py` instead of checking
one out.

An image that carries `skip_qemu_img` in `tests/manifest.json` gets no
qemu baselines generated for it, at any version or for any command:
`scripts/generate-baselines.py` excludes it. Eleven of the VMDK
fixtures that carry it are malicious or malformed, where it needs no
explanation; four that the manifest calls safe are a different matter.
`vmdk-twogb-flat` genuinely cannot be opened, because it names extents
that deliberately do not exist. `vmdk-multi-extent`,
`vmdk-flat-parent` and `vmdk-flat-with-parent` carry it for no reason
anyone can now recover, and qemu-img opens all three. `vmdk-multi-flat`
had the flag removed, which is what gave the one complete multi-extent
flat image in the corpus its first baselines, and a shipping output
divergence on it had gone unnoticed for exactly that long.

A multi-file image's allocation figure is the sum over every file it is
made of, so a test helper that substitutes a live allocation into a
stored baseline has to sum the siblings, not resolve the top-level
object's own filename. Resolving that one name gets the descriptor's few
blocks and substitutes away the very figure such an image is being
compared on, which is what hid the divergence in
[#922](https://github.com/shakenfist/instar/issues/922). Each protocol
child still resolves to its own file.

Two traps wait when generating those baselines.
`scripts/generate-baselines.py`'s `find_manifest()` globs sibling
`instar*` directories when no `--manifest` is given, and the primary
clone sorts before an `instar-wt-*` worktree, so a run started from a
worktree whose manifest has new images can silently resolve to the
primary clone's older manifest, match none of them, generate nothing and
exit 0. Pass `--manifest` explicitly and check the path in the log.
And generating raw baselines is only half of it: `make profiles` must
run afterwards to derive the profile layer, and `make validate-profiles`
run straight after generation without it exits 2 with a `no-profile`
problem for every new file.

`tests/test_qemu_create_pins.py` keeps it honest. It fails when a
build is present that the pin does not list, when 6.0.0, 6.2.0,
8.2.0, 10.2.0 or the host `qemu-img` no longer produce what the pin
says, and when a VHDX create case gains a second group.

When instar-testdata gains a qemu build, re-pin every version and
case (about six minutes at `--jobs 2`):

```bash
tools/sweep-qemu-create.py --write tests/golden/qemu-create-pins.json --jobs 2
```

To replay a suspected boundary on its own, check a few versions and
cases against the committed pin; it exits 1 and names each differing
field:

```bash
tools/sweep-qemu-create.py --check tests/golden/qemu-create-pins.json \
    --versions 8.1.5,8.2.0 --cases vhdx-fixed-64M
```

Host load has made qemu commands fail spuriously here before, so
replay any new boundary before believing it. A new boundary is a
finding, not a re-pin: a VHDX create case with two groups means
instar has to decide which behaviour it matches, and that needs a
human decision before the pin is committed.

## Integration Testing

Integration tests compare `instar info` output against `qemu-img info` to verify
drop-in replacement compatibility, validate `instar check` against deliberately
corrupt test images, cross-validate `instar compare` output against
`qemu-img compare`, cross-validate `instar convert` output against
`qemu-img convert`, and cross-validate `instar measure` output against
`qemu-img measure` for raw and qcow2 targets. Tests use Python testtools/stestr.

instar emulates the host's `qemu-img` version; the harness selects the
matching output baseline profile by full `major.minor.patch`
(`base.py::_select_version_match`). `tools/probe-qemu-versions.sh`
records the `qemu-img` version each matrix distro ships. See
[docs/testing.md](https://github.com/shakenfist/instar/blob/develop/docs/testing.md)
("qemu-img version profiles and the distro matrix") for the model and
the per-distro table.

`tools/test-package-functional.sh <package> <distro-image>` runs the
full suite against the **installed** `.deb`/`.rpm` inside a target-distro
container, using that distro's own `qemu-img` as the oracle (tests from
the tree, binary from the package via `INSTAR_BINARY_PATH`). Run by hand like
that it selects nothing, so it really is the whole suite; the
distro-matrix CI reaches the same script through
`tools/ci/run-matrix-entry.sh`, which passes the half of the split that
entry is for. It is the first check to surface version-specific
output-format parity gaps that host-only CI cannot. It
is distinct from `tools/test-package-install.sh` (fast packaging smoke)
and is driven across seven distros by the `package-matrix` job, which
runs **only** in the merge queue and on `workflow_dispatch` — never on a
pull request. `tools/ci/run-matrix-entry.sh` is the CI wrapper; use it
(with `MATRIX_SELECT`) to reproduce an entry exactly as CI runs it.
`can_merge` is the queue's required check, not the individual entries.
`--select REGEX` replays a single failure on one distro, which matters
because two containers sharing a KVM host produce timeout failures that
mimic real divergences — always re-run uncontended before attributing
one. The runner also refuses to report a **truncated** run as a pass
(see docs/testing.md); do not weaken that guard.

Two facts about distro qemu that the version model does not capture:
RHEL-family `qemu-kvm` omits the `qed`, `qcow`, `parallels`, `dmg`,
`bochs` and `cloop` drivers, so tests needing qemu-img as the oracle for
those formats must call `skip_unless_qemu_supports()`; and image buffers
must be compared with `assert_bytes_identical()` rather than
`assertEqual`, because a multi-megabyte mismatch exceeds subunit's
packet limit and silently truncates the run. An oracle that is simply
absent (`qemu-storage-daemon` on some EL streams) is a `skipTest`, never
an error.

**Never guess a qemu version boundary — measure it.** instar-testdata
carries 80 static per-version `qemu-img` builds under
`qemu-img-binaries/x86_64/<version>/`, 6.0.0 through 10.2.0, that run
directly on the host. Every boundary in `version::OutputProfile` was
established by running the real binary; the version maps and profile
baselines have been wrong before, and so has reasoning from qemu source.
`info`, `map` and `snapshot` all accept `--qemu-version`, so both sides
of a boundary are testable on the dev host without a distro container.

**A green suite does not mean the baselines are right.** The derived
`expected-outputs/*/profiles/` directories have been silently wrong
twice while the `raw/` captures they come from were correct — once for
`snapshot-list-human`, once for `create-info-json`, where every profile
carried 10.2.0's output and four of five target formats had been
overwritten out of existence. Neither showed up as a failure: a test
that skips on the host's qemu version, or asserts only that a profile
*exists*, passes just as loudly as one that compares bytes. When a
baseline is suspect, diff `profiles/` against `raw/` and check the
recorded `*_stdout_bytes` in each `.meta.json`, which is what
`detect-profiles.py`'s `validate_profiles()` now does before it will
commit anything.

A green suite does not mean the assertions are right either. A test
suite written alongside a fix can pin the defect as intended: an
earlier version of the staging helper's suite -- written for the
automation described under *Fixing fuzzer findings* -- asserted that
files were dropped, which is exactly the behaviour that turned out to
be the bug, so the gap was locked in and the suite stayed green
through it (`ea036dd`). A green run means "matches the current
assertions", and when the assertions and the code were written
together it means little more than that. Where a test exists to prove
a fix, break the fix and watch the test fail.

```bash
# Set up test environment
make test-venv

# Run safe integration tests
make test

# Run tests with verbose output (shows diffs on failure)
make test-report

# Run all tests including malicious images (use with caution)
make test-malicious

# Run tests inside container (as CI does)
make test-container

# CI splits tests into three parallel jobs by format family:
make test-container-core              # info, check, security, oslo-crossval
make test-container-convert-qcow2    # QCOW2/VMDK/RAW convert + compare
make test-container-convert-vhd      # VHD/VHDX convert (slowest)

# Clean test artifacts
make clean-tests
```

**Test structure:** a guide to the modules a reader is most likely to
want, not an inventory -- `ls tests/test_*.py` lists a good many more,
and this section has never named all of them.

- `tests/manifest.json` - Defines test images and their safety levels
- `tests/test_info_safe.py` - Tests against known-safe images
- `tests/test_info_http.py` - `info` over `http://` and `https://`, with the
  misbehaving-server harness in `tests/helpers/range_server.py`
- `tests/test_info_malicious.py` - Tests against malicious images using expected overrides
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
- `tests/test_check_repair.py` - Tests for `check --repair`
  (leaks/all tiers repair the corrupt-fixture matrix to
  `qemu-img check`-clean with guest data preserved; the
  snapshot/compression/corrupt-bit refuse paths stay
  byte-identical; the overlapping case is a safe partial repair;
  plus `--repair`+`--chain` rejection, clean-image no-op,
  qcow2-only handling, and idempotence)
- `tests/test_compare.py` - Tests for compare operation
  (raw-vs-raw, QCOW2-vs-raw, QCOW2-vs-QCOW2, compressed
  QCOW2, backing chains, LUKS-in-QCOW2 decryption)
- `tests/test_convert.py` - Tests for convert operation
  (QCOW2-to-raw, raw-to-QCOW2, QCOW2 re-encoding,
  compressed output with `-c` flag, backing chains,
  round-trip validation, errors, large cluster sizes up to
  2MB, manifest-driven cross-validation against qemu-img
  including compressed output, encrypted QCOW2 decryption,
  LUKS-in-QCOW2 decryption, native LUKS v1/v2 decryption,
  LUKS v2 with Argon2id KDF and --max-guest-memory,
  LUKS-wrapping-QCOW2 conversion, snapshot extraction,
  extended L2 output with `--extended-l2`,
  LUKS-encrypted output with `--luks-encrypt-passphrase`)
- `tests/test_adversarial.py` - Adversarial image tests: compression bombs, circular
  backing chains, deep chains, integer overflow triggers, refcount order edges,
  oversized virtual sizes, VMDK grain size boundaries, VHDX conflicting dual
  headers, VHD/VHDX BAT beyond EOF, polyglot files (QCOW2+VMDK, QCOW2+ELF),
  truncated headers (QCOW2, VMDK, VHD), VMDK descriptor attacks (null bytes,
  multi-extent, huge size). Uses `run_adversarial()` helper with timeout/memory/
  signal enforcement.
- `tests/test_security.py` - Security feature detection tests (backing files,
  external data files, VMDK descriptors, raw format validation, backing chain
  security) and CVE reproduction tests (CVE-2024-32498 external data file,
  CVE-2015-5163 backing file traversal, CVE-2022-47951 VMDK descriptor,
  CVE-2015-5162 resource exhaustion, CVE-2014-0223 L1 integer overflow,
  CVE-2024-4467 json:{} format confusion). 19 CVE tests verify all 6 CVEs
  are mitigated.
- `tests/test_oslo_crossval.py` - Cross-validation against oslo.utils
  format_inspector (format detection, safety checks, virtual size).
  Skips if oslo.utils is not installed.
- `tests/test_snapshot.py` - Integration tests for the `instar snapshot`
  subcommand: 12-image list matrix vs cross-version baselines,
  12 JSON golden comparisons with structural cross-check, mutation
  round-trips (create/delete/apply) with `qemu-img check` post-op
  assertions, error paths and qcow2-only enforcement, empty-table
  behaviour. JSON goldens in `tests/golden/snapshot-list/`.
- `tests/test_output_durability.py` - A finished image with metadata in
  it must be on disk and not only in page cache, counted as flush
  syscalls under `strace -e trace=fsync,fdatasync,sync_file_range`; a
  raw target must still issue none, which is qemu-img parity. A flush
  that *fails* must be reported, with `convert` keeping the finished
  image and `create` removing one it made and keeping one it found
  (`strace -e inject=fsync:error=EIO`). See "Durability of a finished
  output" and "A flush that fails" in `quirks.md`
- `tests/test_slow_host_read.py` - A host read delayed by three
  seconds must make a conversion slow and not make it fail
  (`strace -e inject=read:delay_enter=`); see "Slow Host Read Tests"
  above
- `tests/test_luks_probe_read_failure.py` - A failed read of the
  first payload sector must fail the conversion rather than read as
  "no inner format" (`strace -e inject=read:error=EIO`); see "Failed
  Host Read Tests" above
- `tests/test_copy_read_failure.py` - A failed read of the input must
  fail `copy` rather than give exit 0 and a short output file
  (`strace -e inject=read:error=EIO`); see "Failed Host Read Tests"
  above
- `tests/test_failed_output_file.py` - A failed run must remove an
  output file it left empty and keep one holding bytes
  (`strace -e inject=write:error=ENOSPC`); see "Failed Host Read Tests"
  above
- `tests/strace_injection.py` - The shared syscall-injection rig: the
  capability probe the modules above use, and the read-line
  parsers (`_READ_LINE`, `_busiest_thread`) the read-injecting modules
  build on. Each module derives its own injection index and checks its
  own injection landed, because each aims at a different syscall or a
  different read
- `tests/test_bench.py` - Integration tests for the `instar bench`
  subcommand (62 tests): read/write request scheduling, host-side
  validation matrix, the qcow2 write-envelope gates, `--output json`
  schema validation, human-output byte-parity with `qemu-img bench`,
  and the `KNOWN_BENCH_DIVERGENCES` registry.
- `tests/expected_outputs/` - Expected output files for malicious images

**Adding new test images:**

Use the `/instar-add-test-image` skill for guided assistance, or manually:

1. Add the image to `instar-testdata/` repository
2. Add an entry to `tests/manifest.json` with appropriate safety level
3. Add a scenario to the appropriate test file (`test_info_safe.py` or `test_info_malicious.py`)
4. For malicious images, create an expected output file in `tests/expected_outputs/`

**Adversarial test images:** Generated by scripts in `instar-testdata/scripts/`
(compression bombs, circular/deep chains, integer overflow headers, boundary
values for refcount order, virtual size, grain size, dual headers, BAT entries,
polyglot files, truncated headers, VMDK descriptor attacks, CVE reproducers).
Images live in `../instar-testdata/custom/audit/`. Scripts that generate
adversarial or CVE-reproducer images must always be placed in the private
`instar-testdata` repository, never in the public `instar/scripts/` directory.

**LUKS test images:** Synthetic LUKS headers (luks-v1, luks-v2) are
generated by `scripts/create-luks-headers.py` for header parsing tests.
Real LUKS containers (luks-v1-raw-gpt, luks-v1-qcow2) are created by
`scripts/create-luks-testdata.sh` using cryptsetup, with known test
passphrases stored in the manifest. The `luks-v1-aes-xts` test image is
built by `scripts/create-native-luks-testdata.py` (no root required) with
known encrypted content for conversion testing. The `luks-v2-aes-xts`
test image is built by `scripts/create-native-luks-v2-testdata.py` with
low-memory Argon2id parameters for LUKS v2 conversion testing. The
`luks-v1-qcow2-inner` test image is created by
`scripts/create-luks-qcow2-inner-testdata.sh` for testing LUKS containers
wrapping QCOW2 images. LUKS-in-QCOW2 test images are created by
`scripts/create-qcow2-luks-testdata.sh`. These use `skip_qemu_img: true`
since qemu-img cannot inspect inside LUKS without a secret object.

See `docs/testing.md` for detailed documentation.

**Safety levels:**
- `safe` - Run by default, known-good images
- `caution` - Edge cases that may expose bugs
- `malicious` - CVE exploit images, require explicit opt-in

## Testing Prototypes

Each prototype has its own devcontainer with the required toolchain. Use the
Makefile for building and testing:

```bash
# Build a specific prototype
make build-prototype PROTOTYPE=virtio-block5

# Build the devcontainer for a prototype
make build-prototype-devcontainer PROTOTYPE=virtio-block5

# View run instructions
make run-prototype PROTOTYPE=virtio-block5
```

For manual testing without the Makefile:

```bash
cd prototypes/<prototype-name>
./build.sh                           # Build the prototype
sudo ./target/release/vmm guest.bin  # Run (requires KVM)
```

## Testing Considerations

- Test with malformed/malicious input images
- Verify sandbox containment
- Check for resource exhaustion (memory, disk, CPU)

