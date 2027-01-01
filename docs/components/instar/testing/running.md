# Testing: running the tests, and CI

The make targets, the test runner, the distro matrix, and how the pull
request gate, the merge queue and the nightly runs divide the suite.
Part of [testing](/components/instar/testing/).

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

The Rust unit tests are capped a different way. `make test-rust` and
`make test-rust-one` run their container with `--memory`,
`--memory-swap` and `--pids-limit`, from `CONTAINER_MEMORY` and
`CONTAINER_PIDS` in the `Makefile`, defaulting to three quarters of the
machine's RAM and 4,096 processes. Being containerised is not the same
as being bounded: a container with no `--memory` has no cgroup limit
for the kernel to enforce, so when a unit test in the `instar` crate
ran away to 25.9 GB of anonymous memory the OOM killer went looking
across the whole host and chose its own victim. `--memory-swap` equals
`--memory` deliberately -- left out, docker allows swap up to twice the
limit, and the container grinds the machine instead of dying.

```bash
make test-rust CONTAINER_MEMORY=8g
```

Where `/proc/meminfo` cannot be read the cap falls back to `8g`; there
is no way to run the containers uncapped.
`tools/ci/check-container-limits.sh` asserts that what `make` renders
still carries the flags, since dropping them has no symptom until the
next runaway. The containerised Python suites are not capped: they run
`qemu-img` and `instar` over multi-GB images, where what a legitimate
run needs has not been measured, and a cap below that would fail a run
that should pass.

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
fast packaging smoke check (file layout, `--help`, info/create/map). Its
file-layout roster comes from the `/usr/bin` and `/usr/lib/instar`
assets of the packaging manifest for the package under test, checked
for mode as well as presence, and cross-checked against
`src/operations/`: a binary in neither place is in neither check.

Because this exercises instar against **older** qemu-img versions than
the dev host's, it is the first thing to surface output-format parity
gaps that single-version CI cannot: any command whose qemu-img output
changed across versions, where instar hard-codes the newest form, will
diverge here. See [qemu-img version profiles and the distro
matrix](/components/instar/testing/qemu-versions/#qemu-img-version-profiles-and-the-distro-matrix).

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
forever. See [CI and GitHub automation](/components/instar/development/ci/) for the ruleset itself.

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
counts as -- see
[Fork pull requests](/components/instar/development/ci/#fork-pull-requests) for what
that policy is for and what it covers. Measured on the
`rust-nightly-bump` pull requests #584, #604, #627 and #656, which are
opened the same way: every `pull_request` workflow run *is* created
within seconds, and attempt 1 of each ends `action_required`, waiting for an approval that never arrives on its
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
| `integration-convert-vhd` | `test-container-convert-vhd` | `test_convert\..*Vhd` |
| `oslo-crossval-master` | (inline) | `test_oslo_crossval` re-run against `oslo.utils` master |

`test_info_malicious.py` is intentionally excluded from every PR job
and runs only via `make test-malicious`.

Because `integration-core` is **exclude-based**, it silently absorbs
any new `test_*.py` module — convenient, but it means a future
refactor (e.g. turning it into an include-list like the convert jobs)
could drop a whole module from CI with no test failure. The two
convert jobs both turn on `Vhd`, so a `test_convert` test runs in one
or the other whatever its module or class is called. A `test_compare`
test with `Vhd` in its id has no such cover: the qcow2 job excludes it
and the vhd job does not select it, so the partition guard below fails.

The run-integrity guard that those jobs share (the rules it enforces
are in [qemu-versions.md](/components/instar/testing/qemu-versions/)),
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

It also fails on:

- a pull-request job or matrix leg that selects no tests;
- a selector, include or exclude, naming a test that does not exist.
  Only a `module.Class.test` id written out in full is checked. A
  wildcard, a prefix or ids sharing a factored-out group are not;
- a test id listed twice, which usually means one module imports a
  test class from another, so its tests run twice;
- a mutation harness naming a test that does not exist (see
  [the differencing mutation harness](/components/instar/testing/differencing/#mutation-harness-for-the-differencing-tests)).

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

## Environment Variables

| Variable | Description |
|----------|-------------|
| `INSTAR_TESTDATA_PATH` | Override default testdata location |
| `INSTAR_BINARY_PATH` | Override default instar binary location |
