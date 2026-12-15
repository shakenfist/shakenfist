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

## The parts of this guide

| Page | What it covers |
|------|----------------|
| [The harness and test categories](/components/instar/testing/harness/) | Shared helpers in `tests/base.py`, the test categories, every test module, expected-output overrides and output comparison |
| [Running the tests, and CI](/components/instar/testing/running/) | Make targets, stestr, the distro matrix, pull request versus merge queue versus nightly, and environment variables |
| [Test images and test data](/components/instar/testing/test-images/) | The manifest, where test data lives, git-LFS, resparsifying, image notes, adding and generating images, and which images cover which format |
| [qemu-img versions and baselines](/components/instar/testing/qemu-versions/) | Version profiles, the distro matrix and the cross-version baselines |
| [Differential fuzzing](/components/instar/testing/differential-fuzzing/) | Randomised comparison of instar with qemu-img |
| [Coverage-guided fuzzing](/components/instar/testing/coverage-fuzzing/) | The cargo-fuzz targets and how CI runs them |
| [Differencing oracles and the mutation harness](/components/instar/testing/differencing/) | The libvhdi oracle cross-check and the differencing mutation harness |

## What the integration tests cover

Every subcommand that mirrors qemu-img has integration tests in `tests/`.
Where qemu-img can perform the same operation they compare its results with
instar's, to verify drop-in replacement compatibility; where it cannot,
[quirks.md](/components/instar/quirks/) records the case and the tests check instar alone or
against recorded results. They also validate `instar check` against
deliberately corrupt test images. oslo.utils `format_inspector` cross-validation tests
verify that instar's format detection, safety checks, and virtual size
reporting agree with OpenStack's image safety gate. Adversarial image tests
verify safe handling of compression bombs, circular/deep backing chains,
integer overflow headers, boundary value edge cases (refcount order,
oversized virtual sizes, VMDK grain sizes, VHDX dual headers, BAT beyond EOF),
and format confusion attacks (polyglot files, truncated headers, VMDK
descriptor attacks). CVE reproduction tests build images in the shape of six
published CVEs in qemu-img or in the OpenStack services that call it
(CVE-2024-32498, CVE-2015-5163, CVE-2022-47951, CVE-2015-5162, CVE-2014-0223,
CVE-2024-4467) and check instar's handling of each.
`tests/test_snapshot.py` adds the snapshot-subcommand tests: the
12-image list matrix against cross-version baselines, 12 JSON golden
comparisons with a structural cross-check, mutation round-trips
(create/delete/apply) with `qemu-img check` post-op assertions, error paths
and qcow2-only enforcement, and empty-table behaviour. JSON goldens live in
`tests/golden/snapshot-list/`. Test images are in the sibling
`instar-testdata/` repository.

The test images live in the separate `instar-testdata` repository, cloned beside this
one or named by `INSTAR_TESTDATA_PATH`; its `README.md` is the test image
catalogue (benign, malicious, edge-case, and AFL-discovered images).

## Before trusting a green run

instar emulates the host's `qemu-img` version; the harness selects the
matching output baseline profile by full `major.minor.patch`
(`base.py::_select_version_match`). `tools/probe-qemu-versions.sh`
records the `qemu-img` version each matrix distro ships. See
[qemu-img version profiles and the distro matrix](/components/instar/testing/qemu-versions/#qemu-img-version-profiles-and-the-distro-matrix)
for the model and the per-distro table.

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
(see [running the tests](/components/instar/testing/running/)); do not weaken that guard.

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
automation described under [Fixing fuzzer findings](/components/instar/testing/coverage-fuzzing/#fixing-fuzzer-findings) -- asserted that
files were dropped, which is exactly the behaviour that turned out to
be the bug, so the gap was locked in and the suite stayed green
through it (`ea036dd`). A green run means "matches the current
assertions", and when the assertions and the code were written
together it means little more than that. Where a test exists to prove
a fix, break the fix and watch the test fail.

## Related Documentation

- [Format Coverage](/components/instar/format-coverage/) - Comparison with oslo.utils format_inspector
- [Security model](/components/instar/security/) - The threat model, format auto-detection, and the catalogue of image-handling CVEs
