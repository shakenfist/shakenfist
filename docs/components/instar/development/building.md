# Development: building, containers and toolchains

How to build instar and its packages, the devcontainer images, the
Makefile, the repository layout and how the toolchain is pinned. Part
of [development](/components/instar/development/).

## Building instar

```bash
# Build the main instar project
make instar

# The binaries will be in src/target/release/
sudo src/target/release/instar info <IMAGE>
sudo src/target/release/instar copy <INPUT> <OUTPUT>
```

### Build and dev containers

The build runs in Docker, and there are **two** devcontainer images:

- **`instar-release`** — a minimal `debian:bullseye` image
  (`src/.devcontainer/build/Dockerfile`) carrying only the toolchain
  that produces the release artifacts: the C linker,
  `protobuf-compiler`, the pinned Rust nightly with `rust-src` +
  `llvm-tools`, `cargo-binutils`, `cargo-deb`, `cargo-generate-rpm`.
  Used by `make instar`, `make deb`, `make rpm`. It is built on
  bullseye deliberately: glibc is forward-compatible, so building the
  host binary against glibc 2.31 lets one artifact run on every distro
  down to Rocky/RHEL 9 and Ubuntu 22.04 (see
  [installation.md](/components/instar/installation/)).
- **`instar-build`** — the full Debian dev/test image
  (`src/.devcontainer/Dockerfile`, base pinned by digest) with
  `qemu-utils`, the libyal parsers, `cargo-fuzz`, `cargo-audit`, and
  `gh`. Used by everything else: `make test`, `make test-rust`, the
  `make test-container*` targets, `make audit`, the fuzz targets, and
  the VS Code devcontainer.

`make clean-devcontainers` removes both. To prove the release binary's
glibc floor empirically, `tools/verify-glibc-floor.sh <deb> <rpm>`
installs the packages on every target distribution and runs
`info`/`create`/`map` under KVM.

### Do not bump the release image's base

`src/.devcontainer/build/Dockerfile` pins `debian:bullseye`, and that
pin is the product rather than an implementation detail: the base's
glibc *is* the floor of every binary we ship, so a newer Debian is a
regression dressed as an update. `renovate.json` excludes the file for
that reason; the dev/test image next door stays managed normally.

Two checks back the pin up, because a comment is not a control:

- `tools/ci/check-glibc-floor.sh` runs on the line immediately after
  `make instar`, in both `build-and-test` and the release workflow, once
  per shipped binary — `instar` by default and `instar-fetch` by
  argument — and fails if either references a symbol above
  `GLIBC_2.31` — the
  floor published in [installation.md](/components/instar/installation/), not the matrix
  CI's oldest distro (Rocky 9, 2.34), which is looser than the promise
  and would let a smaller base movement through unnoticed. It needs
  nothing but the built binary, so it gates every pull request. The
  placement is deliberate: the unit test run that follows builds bin
  targets into the same `src/target/release/` from the *dev* image, so
  a later check could read a binary that image relinked.
- `tools/verify-glibc-floor.sh` is the empirical version above, and
  remains the real acceptance gate — but it needs containers, packages
  and `/dev/kvm`, so it runs in the merge queue matrix or by hand.

The gap between those two is not hypothetical. Renovate raised the base
to `debian:trixie` in #488; the floor went from `GLIBC_2.30` to
`GLIBC_2.39`; pull request CI passed completely, because nothing on the
pull request path looks at the floor; and the failure surfaced as three
red distros in the merge queue after the change was already on
`develop`. The cheap check exists to make that a pull request failure.

#### bullseye reached end of life: apt is pinned to a snapshot

**Debian 11 LTS ended on 2026-08-31**
([wiki.debian.org/LTS](https://wiki.debian.org/LTS)), and it broke the
image within a week, exactly as predicted: not as a glibc change but as
an `apt-get` failure on a runner with no cached `instar-release`, while
every warm runner stayed green. First the `deb.debian.org` CDN began
returning 404 for pool objects the `bullseye-security` index still
advertised (`gnupg2`, `glibc`, `xz-utils`), then the final
`bullseye-security` `Release` expired at 2026-09-07 21:13 UTC, after
which apt rejects the suite outright. See
[#550](https://github.com/shakenfist/instar/issues/550).

**The decision taken was the snapshot pin.**
`src/.devcontainer/build/Dockerfile` still says `FROM debian:bullseye`,
but rewrites `/etc/apt/sources.list` to a frozen
[snapshot.debian.org](https://snapshot.debian.org/) timestamp
(`ARG DEBIAN_SNAPSHOT`, currently `20260901T000000Z` — just after the
last `bullseye-security` publication, so the image carries the final
security state of the suite) and sets
`Acquire::Check-Valid-Until "false"`, because a snapshot serves the
historical `Release` file including its long-past `Valid-Until`. gpg
signature verification stays on; the sources stay `http://` because the
base ships no `ca-certificates` and that is the layer installing it.
`archive.debian.org` was not usable: it carries
`debian/dists/bullseye` but still has no
`debian-security/dists/bullseye-security`.

The cost is a build toolchain that no longer receives updates. That is
accepted deliberately — the shipped binary's security posture rests on
the Rust toolchain (pinned, and bumped weekly by
`rust-nightly-bump.yml`) and on our own code, not on the build image's
C library, none of which is linked into the artifact beyond glibc
itself.

To move the pin, change `DEBIAN_SNAPSHOT` only. Do not change
`FROM debian:bullseye`, and do not "fix" a future apt failure by
pointing back at `deb.debian.org`.

**Both devcontainer images set `Acquire::Retries "3"`.** Pinning to a
snapshot removed the 404 failure mode and left the transport one, and if
anything raised it: `snapshot.debian.org` is a single origin behind a
CDN, not the `deb.debian.org` mirror network. A fetch failure here is
not an ordinary build failure — the release image is built in the merge
queue, and when it fails there it ejects the pull request from the queue
(#531). That pull request was docs-only, which had no pull-request run
to catch the failure first; a docs-only merge group now skips the build
altogether (see "Pull requests versus the merge queue" in
[testing/running.md](/components/instar/testing/running/)). The occurrence on PR #560 was one object out
of 150 dying with a TCP reset ten seconds in, after 125 MB had come down
from the same host at 15.3 MB/s, with the next object succeeding. apt
retries the failed object rather than the transaction, so a retry costs
nothing on a healthy run and still fails promptly against a genuinely
missing object. If this class of failure returns despite the retries,
the next step is a local caching apt proxy or a BuildKit cache mount
over `/var/cache/apt`, not a longer retry count.

##### The options that were not taken

No option was free, because "move to the next Debian" is not available:
bookworm ships glibc 2.36, above both the 2.31 we publish and the 2.34
the matrix needs, so taking it silently drops Debian 11, Ubuntu 22.04
and Rocky 9.

- **Move to bookworm and narrow the promise** to glibc 2.36. This drops
  Debian 11, Ubuntu 22.04 LTS and Rocky/RHEL 9 — the last of which is
  in the matrix CI and was the reason the floor was set this low in
  the first place. It needs
  `installation.md`, `README.md`, `MAX_GLIBC` in
  `check-glibc-floor.sh`, and the matrix distro list all updated
  together.
- **Change build strategy** — a `zig cc` or `cargo-zigbuild` style
  cross-link against an explicitly chosen older glibc, decoupling the
  floor from the base image entirely. The most work, and the only
  option that stops this recurring every few years.

## Makefile

A Makefile is provided for common development tasks:

```bash
# Show all available targets
make help

# List available prototypes
make list-prototypes
```

**Main Instar Project:**
```bash
# Build instar
make instar

# Clean instar build
make clean-instar

# Show how to run instar
make run-instar
```

**Prototypes:**
```bash
# Build a specific prototype
make build-prototype PROTOTYPE=virtio-block5

# Build all prototypes
make build-all

# Build the shared guest-protocol crate
make guest-protocol

# Build devcontainer for a prototype
make build-prototype-devcontainer PROTOTYPE=virtio-block5

# Build the rust-lint Docker container
make build-lint-container
```

**Cleaning:**
```bash
# Clean a specific prototype's target directory
make clean-prototype PROTOTYPE=virtio-block5

# Clean all build directories (main + prototypes)
make clean-all

# Remove all devcontainer Docker images
make clean-devcontainers

# Remove the rust-lint Docker image
make clean-lint-container

# Remove everything (all targets + all containers)
make distclean
```

**Linting:**
```bash
# Run rustfmt and clippy checks
make lint

# Run with auto-fix
make lint-fix

# Install pre-commit hooks
make install-hooks
```

**Integration Testing:**
```bash
# Create Python venv for tests (testtools/stestr)
make test-venv

# Run safe integration tests
make test

# Run tests with verbose output (shows diffs)
make test-report

# Run all tests including malicious images (explicit opt-in)
make test-malicious

# Run tests inside container (as CI does)
make test-container

# Run split test targets (used by CI for parallel execution)
make test-container-core              # info, check, security, oslo-crossval
make test-container-convert-qcow2    # QCOW2/VMDK/RAW convert + compare
make test-container-convert-vhd      # VHD/VHDX convert (slowest)

# Clean test artifacts
make clean-tests
```

**Fuzz Testing:**
```bash
# Build a single coverage-guided fuzz target (uses the devcontainer)
make fuzz-build FUZZ_TARGET=fuzz_resize_planners

# Build every coverage-guided fuzz target
make fuzz-build

# Run a single target for a bounded wall-clock budget (seconds; default 60)
make fuzz-run FUZZ_TARGET=fuzz_resize_planners FUZZ_DURATION=300

# Per-function coverage for one target, to show what it actually reached
make fuzz-coverage FUZZ_TARGET=fuzz_vhd_parent
make fuzz-coverage FUZZ_TARGET=fuzz_vhd_parent FUZZ_COVERAGE_FILTER=locator

# Run the seven snapshot shell harnesses (live differential
# verification against qemu-img; needs a built instar + /dev/kvm)
make snapshot-harnesses
```

See [Testing: coverage-guided fuzzing](/components/instar/testing/coverage-fuzzing/) for the target list and the
nightly CI rotation.

**Running:**
```bash
# Show run instructions for a prototype
make run PROTOTYPE=virtio-block5
```

## Directory structure

```
instar/
├── .devcontainer/  # Development containers
│   └── rust-lint/  # Stable Rust for linting
├── src/            # Main instar implementation
│   ├── vmm/        # Virtual machine monitor (host-side)
│   ├── fetch/      # instar-fetch, the untrusted host-side byte server
│   ├── core/       # Core guest initialization
│   ├── shared/     # Shared library code (byte-order helpers, configs)
│   ├── crates/     # Shared format parsing crates (no_std)
│   │   ├── qcow2/  # QCOW2 header, L1/L2, decompression, refcounts
│   │   ├── raw/    # MBR/GPT partition table detection
│   │   ├── vhd/    # VHD footer, dynamic header, BAT parsing
│   │   ├── vhdx/   # VHDX headers, region table, metadata, BAT, CRC-32C
│   │   ├── vmdk/   # VMDK4 header and descriptor parsing
│   │   ├── luks/   # LUKS header parsing, KDF, AFsplitter, decryption
│   │   ├── vdi/    # VDI header parsing, block-map lookup
│   │   ├── parallels/ # Parallels header parsing, BAT lookup
│   │   ├── qcow1/  # QCOW1 (v1) header, L1/L2 block-lookup
│   │   ├── dmg/    # DMG koly trailer, chunk-table, chunk lookup
│   │   └── ...     # Planner crates (amend, bench, bitmap, check, commit,
│   │               # create, dd, measure, rebase, resize, snapshot,
│   │               # qcow2-write, qcow2-write-exec) and fetch-protocol
│   ├── operations/ # Pluggable operations (info, copy, check, compare, convert, measure, create, resize, rebase, commit, map, snapshot, amend, bitmap, bench; dd runs convert's binary)
│   └── build.sh    # Build script
├── crates/         # Shared Rust crates
│   └── guest-protocol/ # Protocol Buffers messaging for guests
├── prototypes/     # Experimental implementations (reference)
│   ├── helloworld/     # Minimal KVM VMM with bare-metal guest
│   ├── helloworld2/    # Same, using rust-vmm vm-memory crate
│   ├── virtio-block/   # Virtio-block device emulation
│   ├── virtio-block2/  # With guest-protocol integration
│   ├── virtio-block3/  # With configurable sector sizes
│   ├── virtio-block4/  # With performance statistics
│   ├── virtio-block5/  # With ioeventfd optimization
│   ├── virtio-block6/  # With sparse/dynamic output support
│   ├── pluggable/      # Modular operations architecture
│   ├── pluggable2/     # Separate binary loading for operations
│   └── info/           # Image format detection (qemu-img info)
├── scripts/        # Build and check scripts
├── tools/          # CI guards, audits and development helpers
│   ├── ci/         # Guard scripts and their tests, run in ci-tooling
│   ├── audit/      # Audit helpers
│   └── mutate/     # Mutation-testing helpers
├── .github/        # Workflows and the fork posture and exposure inventories
├── .claude/        # Agent skills and settings
├── tests/          # Integration tests (Python/testtools)
│   ├── base.py         # Base test class
│   ├── manifest.json   # Test image definitions
│   ├── helpers/        # Test utilities
│   └── test_*.py       # Test files
├── docs/           # Design documents and research
│   ├── index.md    # Documentation index
│   ├── platform-usage.md  # Platform usage analysis (oVirt, Proxmox, OpenStack)
│   ├── security.md # CVE analysis for image handling
│   ├── qcow2/      # QCOW2 format documentation
│   ├── vmdk/       # VMDK format documentation
│   └── raw/        # Raw format documentation
├── Makefile        # Build and development automation
├── SECURITY.md     # Vulnerability reporting and security policy
└── README.md
```

## Adding a prototype

`prototypes/` holds the experiments instar was built from. They are
kept as reference material and are not shipped: only the `info`
prototype was promoted into `src/`. To add one:

1. Create a subdirectory under `prototypes/` with a descriptive name.
2. Include a README explaining the approach being tested.
3. Document any dependencies or build requirements.

## RPM dependency generation

`make rpm` runs `cargo generate-rpm`, and `src/vmm/Cargo.toml` sets
`auto-req = "auto"` so the `Requires` list is derived from the built
binary rather than hand-maintained. "auto" is not one implementation:
cargo-generate-rpm uses `/usr/lib/rpm/find-requires` when that path
exists, and otherwise silently falls back to a builtin parser of
`ldd -v` output.

**The fallback is broken and must never be taken.** The builtin parser
strips whitespace out of each `ldd -v` line, so a *weak* symbol-version
reference — which glibc's `ldd` renders as
`libc.so.6 (GLIBC_2.25) [WEAK]` — collapses into the dependency
`libc.so.6(GLIBC_2.25)[WEAK](64bit)`. No glibc package Provides that
string, so the .rpm fails to install on every RPM distro with
`nothing provides libc.so.6(GLIBC_2.25)[WEAK](64bit)`. rpm's own
`elfdeps` ignores `VER_FLG_WEAK` and emits the plain
`libc.so.6(GLIBC_2.25)(64bit)`, which resolves normally.

Both container images therefore install Debian's `rpm` package purely
so `/usr/lib/rpm/find-requires` is present. It is not used to *build*
the package. Do not remove it from either Dockerfile.

This is latent, not theoretical: it only bites when the toolchain
starts marking glibc version needs weak. `nightly-2026-07-22` emitted
`Flags: none` for `GLIBC_2.18/2.25/2.28/2.29/2.30`;
`nightly-2026-08-17` emitted `Flags: WEAK` for the same five, which
took out the Rocky 9, Rocky 10 and Fedora matrix jobs in the merge
queue. `.deb` packaging is unaffected — cargo-deb uses
`dpkg-shlibdeps`. To inspect what a built package actually requires:

```bash
rpm -qpR src/target/generate-rpm/instar-*.rpm
readelf -V src/target/release/instar   # Version needs section
```

Note that this class of breakage is only caught by the distro matrix,
which runs in the merge queue rather than in the pull-request gate.

## Toolchain pinning

Both devcontainer Dockerfiles pin the same Rust nightly via
`ARG RUST_NIGHTLY=nightly-YYYY-MM-DD` — a broken floating nightly
otherwise breaks every from-scratch image build (a 2026-07-24 nightly
ICE'd compiling tokio inside `cargo install cargo-audit` and took out
CI's "Build devcontainer" step). Renovate cannot bump rustup toolchain
pins; instead the weekly `rust-nightly-bump` workflow
(`tools/ci/bump-rust-nightly.sh`) rewrites and test-builds **both**
images, then instar and the Rust test suite, then `make package`, the
glibc floor check and an install of each package on the oldest glibc of
its family, against the newest published nightly — and opens a bump PR
only when everything passes. Do not un-pin the toolchain, and do not
bump the pin by hand without at least building both images.

**Packaging is part of a toolchain change's blast radius, which is why
the validation goes that far.** `cargo-generate-rpm` derives the
`.rpm`'s dependencies from the built binary's ELF, so a nightly can
change the package without changing a line of our code, and neither
building nor testing can see it. `nightly-2026-08-17` passed the build
and the whole Rust suite, then produced an `.rpm` requiring
`libc.so.6(GLIBC_2.18)[WEAK](64bit)`; nothing provides that, and all
three RPM legs of the matrix failed before a test ran (#504). Installing
the package is the only step that finds an unsatisfiable dependency, so
if you add validation here, add it before the PR is opened rather than
relying on the bump PR's own CI. (The lint container is separate and uses a
stable `rust:` tag Renovate does manage; the dev image's Debian base is
pinned by digest and Renovate walks it forward.)

### Cargo tool pinning

The Rust nightly is not the only thing a from-scratch image build
resolves at build time. Both Dockerfiles `cargo install` their tooling
from crates.io — `cargo-binutils`, `cargo-deb` and `cargo-generate-rpm`
in both images, plus `cargo-fuzz` and `cargo-audit` in the dev image —
and those installs are pinned two ways:

* **An `ARG <TOOL>_VERSION` per crate**, so the tool version itself does
  not float. Each ARG carries a `# renovate: datasource=crate
  depName=<crate>` comment directly above it, which a `customManagers`
  entry in `renovate.json` matches. Keep the comment adjacent to its
  ARG or the pin silently stops being managed. Renovate raises one PR
  per crate covering every file it appears in, so the dev and build
  images move together — never bump one file alone.
* **`cargo install --locked`**, so each tool builds against the exact
  dependency versions its author released it with instead of
  re-resolving to the newest semver-compatible transitive dependencies.

`tools/ci/check-devcontainer-pins.sh` enforces both, from pre-commit
and from the `build-and-test` CI job: it fails if the two images
disagree about the nightly or about a shared tool version, if any
`cargo install` line has lost its `--locked`, if a crate is installed
at a hardcoded version rather than through its ARG, or if a pin's
`# renovate:` comment is missing, detached, or names a different crate
than the ARG. A quoted pin value fails too — `renovate.json` captures
`[^\s"]+`, so `ARG CARGO_DEB_VERSION="3.8.0"` would match nothing and
freeze silently.

Nothing in the guard is keyed off a list of tool names or a `cargo-`
prefix. The shared set it compares across the two images is the
*intersection of what they actually install*, so a tool added to both
later is covered from the day it is added rather than when someone
remembers to extend a list; and the Renovate-visibility rules are
applied to whatever crates the install lines name, so a dependency
whose crate is not called `cargo-something` gets the same treatment.

The guard also runs the `customManagers` regex **as it is written in
`renovate.json` today** over both Dockerfiles, and requires it to find
exactly the pins the guard found by its own parse — same crates, same
versions, no more and no fewer (`tools/ci/check-renovate-manager.py`).
Without that, the format rules above are only this repository's memory
of what Renovate needs: a typo in `matchStrings`, or a
`managerFilePatterns` entry that stops naming these files, would freeze
all eight pins forever while the guard still reported them healthy. A
frozen pin is worse than the floating install it replaced, because
nothing errors anywhere.

The second is what protects against a broken *transitive* dependency,
and it is not hypothetical: on 2026-09-03 `tinyvec` 1.13.0 was
published with `use alloc::vec::{self, Vec}`, which shadows the `vec!`
macro so the crate does not compile at all. `cargo install cargo-audit`
picked it up within the hour and failed the "Build and test via
devcontainer" step on every PR until upstream shipped 1.13.2. Nothing
in the repository had changed. `--locked` would have held cargo-audit
to the tinyvec its lockfile names.

Note the interaction with the Renovate rule that freezes
`src/.devcontainer/build/Dockerfile`: that rule is scoped to the
`docker` datasource, so it still pins `debian:bullseye` (whose glibc
2.31 sets the floor of the shipped binary) while leaving the crate
pins in the same file managed.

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
