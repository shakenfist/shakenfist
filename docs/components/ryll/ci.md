# Continuous integration

Ryll's CI runs in two tiers, and `develop` is behind a merge
queue. The short version: a pull request runs the cheap, fast
checks on our own hardware, and the expensive cross-platform
builds run exactly once, against the commit that is about to
land.

This page describes what runs where, how to read a failure, and
how the pieces fit together. For building and testing locally
see [development.md](/components/ryll/development/).

## Why two tiers

Every ryll change used to run about fifteen jobs, including four
fuzz builds and four cross-platform builds. The common failure
was a cheap job failing — most often `cargo deny` on advisory
drift — while eight heavy jobs ran to completion anyway. Most of
the compute in a failed run was wasted, and the slowest jobs sat
directly on pull request feedback latency.

The two-tier scheme is modelled on
`shakenfist/shakenfist`'s `functional-tests.yml`, which in turn
implements the [merge queue gate pattern described by
boinkor.net](https://boinkor.net/2023/11/neat-github-actions-patterns-for-github-merge-queues/).

## The two tiers

All of CI lives in `.github/workflows/ci.yml`.

The **smoke tier** runs on `pull_request` and gates the `Can
enqueue` status check:

| Job | Runner | What it does |
|-----|--------|--------------|
| `Lint` | self-hosted `l` | `make lint` (rustfmt + clippy) and `make package-check` (every crate packaged and built from its tarball, as `cargo publish` would) |
| `Cross-check Windows` | self-hosted `l` | `make check-windows` |
| `Build (Linux x86_64)` | self-hosted `l` | `make release`, both `--web` smoke tests, `make test`, `make test-crates` (each published crate's tests in its own cargo resolution), `.deb` and `.rpm` |
| `cargo audit` | self-hosted `s` | RustSec advisory check with the `cargo audit` CLI: fails on a vulnerability, prints unmaintained and unsound warnings without failing. It does not use `rustsec/audit-check`, whose check-run update fails intermittently ([rustsec/audit-check#56](https://github.com/rustsec/audit-check/issues/56)) |
| `cargo deny` | self-hosted `s` | Licence, ban, and advisory policy (`deny.toml`); `make deny` runs the same policy locally |
| `gitleaks` | self-hosted `s` | Secret scanning over full history |
| `shellcheck` | self-hosted `s` | `tools/run-shellcheck.sh`, `pre-commit run actionlint`, `tools/check-fork-guards.py` and `tools/check-ci-gates.py` (see ["The three gates"](#the-three-gates)), then `tools/check-lockfile-versions.py` (see [Two lockfiles move with the version](/components/ryll/releasing/#two-lockfiles-move-with-the-version)), then `tools/test-check-lockfile-versions.py`, `tools/audit/test-audit-range.sh`, `tools/audit/test-audit-waves.sh`, `tools/test-report-fuzz-failure.sh`, `tools/test-report-fuzz-run.sh`, `tools/test-fuzz-targets.sh`, `tools/test-check-fork-guards.sh`, `tools/test-check-ci-gates.py` and `tools/test-docker-pull-retry.sh` |
| `bidi and zero-width` | self-hosted `s` | `tools/check-bidi.sh` |
| `source size ratchet` | self-hosted `s` | `tools/source-size-ratchet.py`, which fails when a source file over 1,500 lines grows more than 5% past its entry in `tools/source-size-baseline`, or when a new file crosses that line with no entry, or when a comment block over 15 lines grows past its entry in `tools/comment-block-baseline` |
| `offline mount contract` | self-hosted `s`, docker | `tools/check-offline-mount.sh`, which starts a container with `DOCKER_RUN_OFFLINE`'s own mount flags and fails unless `.git/`, the in-checkout cargo cache, the cache cargo reads and a source file are all refused, `target/` is writable, and `make target-dir` still refuses a symlinked `target` (see ["Build network isolation"](#build-network-isolation)) |
| `runner label contract` | self-hosted `s` | `tools/check-runner-labels.py`, which fails when a `runs-on` carrying a `bind-` token carries anything but `self-hosted` and `bound-*` labels, when a `bound-*` label appears with no token, when a `bind-` token is not per-run, or when it cannot read a `runs-on` at all (see ["The Proxmox lane"](#the-proxmox-lane)), then `tools/test-check-runner-labels.py` |
| `skillsaw` | self-hosted `s` | `pre-commit run skillsaw` over the agent context, then `tools/test-wave0-scan.sh` |

Every job in that table except `gitleaks` is fork-guarded: a pull
request from a fork does not run it. The `vm` runners the smoke tier
uses are conductor-provisioned ephemeral VMs, and the conductor's
cloud-init writes `/srv/github/id_ci` — the key to every node in the
CI mesh — and `~/.shakenfist` onto each one, owned by the user job
steps run as, on a runner with passwordless sudo. Being ephemeral does
not help: a fresh VM per job stops persistence and cross-job
contamination, not theft, because both secrets are written again onto
every fresh runner.

Each of those jobs runs something a fork can edit — the Makefile and
dependencies' `build.rs` for the three build lanes, `tools/*.sh` for
`shellcheck` and `bidi and zero-width`, `tools/source-size-ratchet.py`
for `source size ratchet`, `tools/check-runner-labels.py` for `runner
label contract`, the Makefile and
`tools/check-offline-mount.sh` for `offline mount contract`,
`.pre-commit-config.yaml` and
`.skillsaw.yaml` (whose `custom-rules` skillsaw imports as Python) for
`skillsaw`, and `.cargo/config.toml`, whose `[alias]` and `[build]`
keys cargo honours, for `cargo audit` and `cargo deny`. `gitleaks` is
the exception because it reads the fork's content purely as data: it
installs its own binary and scans files without executing any of them,
so it is both safe to run and the one CI signal a fork pull request
still gets. It does read its configuration from the tree it scans, so
on a fork pull request `.gitleaks.toml` and `.gitleaksignore` are first
replaced with the base branch's; a fork that needs an ignore entry has
to have it added on `develop`.

**Every** pull request's `gitleaks` job then scans the pull request's
own commits a second time, each merge diffed against its first parent.
That second scan is not a fork measure: `git log -p` prints no patch
for a merge commit, so content that exists only in a merge resolution
— a conflict resolved by pasting a credential — reaches no scan at
all, and a branch on this repository can do that as easily as a fork
can. The history scan does not catch it even when the credential
survives into the final tree, because it reads patches.

The configuration swap leaves a fork two further ways to hide a
credential, and the second scan closes both for a fork only:

- An inline `gitleaks:allow` comment silences the finding on its line
  whatever the configuration says. On a fork pull request the scan
  reads every file through a textconv that renames the comment, so it
  suppresses nothing, and prose that only mentions it, with no
  credential on the line, is still not a finding. (Debian's gitleaks
  8.16 has no `--ignore-gitleaks-allow`; `tools/wave0-scan.sh` uses
  that flag.) It stays fork-only because someone with write access may
  legitimately add an allow for a false positive in the very pull
  request that adds the line, and neutralising it would reject their
  own exemption.
- A `.gitattributes` marking a file `-diff`, or a NUL byte in the
  file, makes `git log -p` print `Binary files differ` instead of its
  patch. The same textconv closes that, since git diffs a file with a
  textconv as text, and it is attached in `.git/info/attributes`,
  which outranks every `.gitattributes`.

The range starts at the merge ref's first parent rather than the
event's `base.sha`, which is stale when a run is repeated after
`develop` has moved, and a step before it checks that the checkout
really is that merge ref — on every pull request, since the range
depends on it.

There is no `merge_group` copy of the second scan. The queue builds
its own merge commit and ejects the entry if it conflicts, so no queue
merge carries a resolution a human wrote.

A merge of `develop` into the pull request's branch, diffed against
its first parent, shows everything `develop` brought across as added by that
merge. So a finding attributed to a merge commit may be content
`develop` already carries, which `.gitleaksignore` cannot match: its
fingerprints name the commit that added the line. Check the line on
`develop` first. If it is ours and already accepted, add the
merge-attributed fingerprint gitleaks printed to `develop`'s
`.gitleaksignore`, or ask the contributor to rebase rather than merge.

`Check paths` and the three gates are unguarded too, because they run
nothing from the tree: `Check paths` checks out only on `merge_group`,
and reads a pull request's changed files from the API. `Automated
reviewer` is unguarded here for a different reason: it is a
cross-repository `uses:` call, and the guard lives on the `review` job
in shakenfist/actions' `pr-auto-review.yml`, which is a stronger place
for it — a pull request to this repository cannot edit that file.

`tools/check-fork-guards.py` is what keeps that list honest. It walks
`.github/workflows/*.yml` and `*.yaml` and fails if any job that a
pull request can start on a self-hosted runner does not carry the
guard, unless the job is in the script's `ALLOWED` table — seven entries
across six job names: `gitleaks`, `can_see_status`, `can_enqueue`,
`can_merge` and `automated_reviewer` in `ci.yml`, plus `check_paths`
in both `ci.yml` and `codeql-analysis.yml`, each with the reason it
needs none. Adding a job to `ALLOWED` is a security decision and reads
like one in a diff; a *stale* entry is a finding too, because an
allowlist nobody is forced to prune stops reading like a decision at
all.

It refuses a `pull_request_target` trigger outright, because the
guard's own `github.event_name != 'pull_request'` arm is true for that
event and would permit it, and it fails rather than assuming a job is
GitHub-hosted whenever it cannot tell: a `runs-on` built from an
expression it cannot evaluate *and* naming no label it knows to be
self-hosted, a `runs-on: {group: ...}` with no labels (a runner group's
membership is not in this repository), a `uses:` naming a local
workflow that is not in the tree, or a cross-repository `uses:` with
neither the guard nor an `ALLOWED` entry.

An unreadable expression beside a label it does know is not
unresolvable, because GitHub *ands* the labels in a `runs-on` — a
runner matches only if it carries all of them — so an extra label can
only narrow which runners match and can never move a job off the pool
its other labels name. A bound lane is exactly that shape:
`[self-hosted, bound-debian-13-docker, bound-l, "bind-${{ github.run_id
}}-…"]` resolves to a self-hosted job that needs the guard, not to a
`runs-on` nobody can read. The narrowing argument says nothing about a
list with no recognised self-hosted label in it, so that case stays
unresolvable.

"Self-hosted" is decided by the fleet's whole label set — `vm`,
`static`, `debian-13`, `debian-13-docker`, `claude-code`, the
`xs`–`xl` sizes and the `bound-*` labels — not by the literal
`self-hosted` label, because
GitHub matches a runner on any subset of its labels and
`runs-on: [vm, debian-13, s]` reaches the pool without naming it. That
list is kept in the script rather than read from
`.github/actionlint.yaml`, since a pull request can edit that file and
`tools/wave0-scan.sh` runs the base branch's checker against the pull
request's tree; the check fails when actionlint knows a label the
script does not, so the two cannot drift apart quietly.

Its scope is workflows triggered by `pull_request`, plus local
`workflow_call` workflows, since a `pull_request` workflow can call
one. It does **not** cover the `issue_comment` lanes: `pr-re-review.yml`
checks out `refs/pull/N/merge` on `[self-hosted, claude-code]` and
`pr-retest.yml` on `[self-hosted, static]`, both gated by
`shakenfist/actions/pr-bot-trigger`'s `authorized` and `same-repo`
outputs rather than by this guard. Nothing checks that gating, so it
is the second load-bearing control in this document with no red light
behind it, after the fork-PR approval policy below.

Without it the guard's failure mode is silence: a new self-hosted job
added without one, or one copy dropped in a merge resolution, runs a
fork's code on a runner holding `/srv/github/id_ci` and turns nothing
red. The check reports how many guarded jobs it verified, and fails
when that count is zero, because every guard removed at once would
otherwise read exactly like a clean tree.

It runs in pre-commit, in the `shellcheck` job, and — because that job
is itself fork-guarded, so it does not run on the pull requests this
matters most for — in `tools/wave0-scan.sh`, from the base branch's
copy of the script and its allowlist. `tools/test-check-fork-guards.sh`
tests the checker itself, for the same reason the fuzz reporting has a
test: a checker that resolves no `runs-on` or reads no workflow passes
exactly as a clean tree does.

The guard is defence in depth, not the boundary. A pull request's
workflows run from the pull request's own copy of `ci.yml`, so a fork
can delete the guard in the same pull request that carries the hostile
code. What stops that is GitHub's fork workflow approval — on this
repository it requires approval for all external contributors, not
only first-time ones — together with the reviewer reading the diff to
`.github/` before approving. If that setting is ever relaxed, the guard
stops being worth much.

Nothing checks it automatically, and nothing in this repository can.
The endpoint is an administration-scoped read, and `GITHUB_TOKEN`
cannot be granted that scope at all: `administration` is not one of
the keys a workflow's `permissions:` block accepts. That is the same
limit that makes the daily configuration export record no
`bypass_actors` for any ruleset — see "Branch protection and the bot"
below — so adding the policy to the export would not capture it
either. An automated check needs a credential with
`Administration: read`, which means a stored PAT or a GitHub App
installation token: a decision about a new standing credential on the
fleet, not a workflow edit, and it is not made here.

So this is a by-hand check, and it is one of the two load-bearing
controls in this document with no red light behind it — the other
being `pr-bot-trigger`'s `same-repo` gating of the `issue_comment`
lanes, named above. Run it after any change to
the repository's Actions settings. It should print
`all_external_contributors`:

```sh
gh api repos/shakenfist/ryll/actions/permissions/fork-pr-contributor-approval \
  --jq .approval_policy
```

Both halves of that arrangement — a guard on each lane and an approval
gate in front of all of them — are declared to the fleet audit in
`.github/fork-posture.json` as posture `both`, pointing back at this
section. Beside it, `.github/fork-exposure.json` carries one entry per
self-hosted job a pull request reaches, saying what each does with the
checkout: `RUNS_PR_CODE` for the lanes that build or test the branch,
`READS_PR_CODE` for `gitleaks` and the mermaid lint, `NO_CHECKOUT` for
`check_paths` and the gates. `automated_reviewer` is `RUNS_PR_CODE`: it
checks out the merge ref and runs an agent over it, in a called
workflow. What a maintainer approves is a fork's code starting on a
runner holding the mesh key, and the approval screen names none of the
jobs it is about to start; the inventory is where that is written
down. Its scope is the `pull_request` workflows, the same as
`tools/check-fork-guards.py`; the `issue_comment` lanes
(`pr-re-review.yml`, `pr-retest.yml`) are outside it, and are gated by
`pr-bot-trigger` as described above. It is a statement, not a check:
nothing compares an entry against its job, so adding a job means
writing its entry, and changing what a job does means rewriting one.
The maintainer-side rubric for a fork-safe lane, and the runbook for
a fork's CI approved before its branch was read, are in
`MERGE-TEMPLATE.md` ("What a fork-safe lane may and may not do" and
"If CI was approved before the branch was read").
The five fork-reachable jobs that carry no guard — `check_paths` in
both workflows, `gitleaks`, and `Can see status` and `Can enqueue` —
carry an `audit-ok: fork-guards` comment immediately above their
`runs-on:` instead, with the same reason
`tools/check-fork-guards.py`'s own allowlist records.
`Can merge` is in that allowlist too and needs no comment: it runs
only on `merge_group`, which no fork reaches. The seventh entry,
`automated_reviewer`, is guarded in `shakenfist/actions`'
`pr-auto-review.yml` and has no local `runs-on:` to comment. The
`audit-ok` comment on `check_paths` in `codeql-analysis.yml` is the
file's one deviation from its template, so a re-sync of that template
must re-apply it; the note in the file's header is only a pointer to
this paragraph.

### Linting the workflow files

`actionlint` lints `.github/workflows/*.yml` from the
`actionlint` pre-commit hook, and `ci.yml`'s `shellcheck` job runs
that hook over the whole tree. It is there because a workflow's
mistakes are quiet ones: a `needs:` entry naming a job that does
not exist, a runner label the fleet does not have, or an
expression that cannot evaluate, each skip a job rather than
failing it, and `Can enqueue`'s jq counts a skipped dependency as
success. The gate then goes green having run less than its table
says.

`.github/actionlint.yaml` carries the configuration, and did so
for some time before anything ran it: the fleet's runner labels,
and the four shellcheck rules exempted inside `run:` blocks. Add
a new label there when a job starts using one, or actionlint
fails on it.

The hook is `actionlint`, not `actionlint-docker`, so the version
comes from `.pre-commit-config.yaml`'s `rev` rather than a
mutable image tag, and Renovate's pre-commit manager moves it.
pre-commit builds a Go toolchain and that release into the hook's
own environment, so neither the runner nor a developer's machine
installs anything.

One asymmetry is deliberate. actionlint shells out to
`shellcheck` for the shell inside each `run:` block and skips
that rule in silence when `shellcheck` is not on `PATH`, which is
the usual case on a developer's machine. The CI step therefore
runs after the job installs `shellcheck`, so the shell in a
`run:` block is linted there even when the hook alone did not
lint it locally. Nothing *executes* a `run:` block, which is why
anything in one whose failure mode is silence belongs in a
`tools/` script with a test instead, which is why the nightly
fuzz lane's reporting lives in `tools/` rather than in
`fuzz.yml`.

The trade-off is that a fork pull request is otherwise untested by CI,
and `Can enqueue`'s jq treats a skipped dependency as success, so the
gate goes green having run almost nothing. `MERGE-TEMPLATE.md`'s Wave 0
is what closes that gap: `tools/wave0-scan.sh` runs the same scanners
locally, from `develop`'s copies, before CI is approved, and is
documented there as the gate on that approval rather than something
that happens alongside it.

The **merge tier** runs on `merge_group` and gates `Can merge`:

| Job | Runner | What it does |
|-----|--------|--------------|
| `Build (Linux aarch64)` | `ubuntu-24.04-arm` | Build, test, `--web` smokes, `.deb`, `.rpm` |
| `Build (macOS aarch64)` | `macos-latest` | Build, test, tarball |
| `Build (Windows x86_64)` | `windows-latest` | Build, test, zip (no `capture`) |
| `Build (Windows aarch64)` | `windows-11-arm` | Build, test, zip (no `capture`) |

Every lint in the smoke-tier table runs only there, which has one
consequence worth stating: the tree the queue is about to land is
measured by the merge tier's builds and by nothing else. A verdict that
depends on the *combination* of two pull requests is therefore not
taken on the commit that merges. `source size ratchet` is the clearest
case — two changes to one file can carry it past its baseline entry's
5% headroom when neither does alone (the band absorbs a small overlap,
not a large one), and the queue's merge commit is the first tree
where that is true. The trade is deliberate, because a job in the merge
tier is a job every merge waits for, and the hole needs two pull
requests touching one file in the same batch to open. This workflow has
no `push` trigger, so what reports an overshoot that opened that way is
the next pull request's own copy of the job, measuring a tree that
already carries it.

In practice the smoke tier finishes in about ten minutes, paced
by the Linux build, and the merge tier in about fifteen, paced
by the Windows x86_64 build.

Each merge-tier leg is capped at 60 minutes, roughly three times
the slowest normal leg, and the release workflow's copy of the
matrix carries the same cap. Without one, a hung test runs to
GitHub's six-hour job ceiling, which is also the queue's
`check_response_timeout_minutes`, so the pull request is evicted
with no verdict at all. One hung test in the web signalling suite
did exactly that six times
([#330](https://github.com/shakenfist/ryll/issues/330)).

Fuzzing is not a tier. It runs nightly from `fuzz.yml`; see
[the nightly fuzz lane](#the-nightly-fuzz-lane) below.

`workflow_dispatch` deliberately runs **both** tiers, which is
what makes `@shakenfist-bot please retest` a full retest.
Fuzzing is not included in that: a retest runs both tiers and
the fuzz lane is neither, so a retest neither builds nor
format-checks the fuzz workspace. Exercise that with
`gh workflow run fuzz.yml`.

### The Windows cross-check is a proxy

`make check-windows` cross-compiles the
`x86_64-pc-windows-gnu` triple from the Linux devcontainer. It
is a cheap stand-in for the merge tier's real Windows builds,
not a replacement: it catches `cfg(windows)` and windows-sys
breakage, which is what actually breaks in practice, but not
`target_env = "msvc"` differences, link failures, or anything
aarch64-specific. The msvc triple cannot be checked from Linux
without an MSVC toolchain, because `cargo check` still runs
build scripts and `aws-lc-sys` compiles vendored BoringSSL C for
the target. Making it work would need `xwin`-fetched Windows SDK
and CRT headers plus `clang-cl`, which is materially heavier
tooling and a licensing question for a check that still cannot
link, so it was rejected (spike run 2026-08-09). The gnu triple
works once `mingw-w64` is in the devcontainer image, and the
`x86_64-pc-windows-gnu` target is baked into the image rather than
added per run, because `RUSTUP_HOME` is not volume-mounted and an
ad-hoc `rustup target add` does not persist.

The check is worth more than it looks because `--no-default-features`
does not make the graph slim: only `gui` is feature-gated in
`ryll/Cargo.toml`, and `shakenfist-spice-webrtc`, an unconditional
dependency, depends on `opus` directly, so the check also
cross-compiles the cmake-driven vendored libopus build along with
`ring`, `aws-lc-sys`, `zstd-sys` and `mozjpeg-sys`. A warm local
run takes about 24 seconds.

It is its own job rather than a step in `Build (Linux x86_64)`
because folding it in was measured and was wrong: on PR #256 that
job went from 8m56s to 12m3s, since an ephemeral runner compiles the
whole graph cold for the Windows target. As a separate job it runs
concurrently, so smoke-tier wall clock is unchanged; the cost moves
from latency to capacity, a second devcontainer image build on
another `l` runner. If capacity turns out to be the binding
constraint, folding it back is a two-line change, and if the gnu
target ever diverges enough from msvc to produce false failures the
job is one line to delete. Whether it earns its keep at all rests on
renovate lockfile churn breaking `windows-sys`, which is frequent in
this repository but has not been measured against merge-queue
ejection rates. The spike's full text is in the
[retired two-stage CI plan](https://github.com/shakenfist/ryll/blob/87f50f87483a5f93dc9e18d484b3cc00efd6cf39/docs/plans/PLAN-two-stage-ci.md).

## The nightly fuzz lane

`.github/workflows/fuzz.yml` builds and smoke-runs every
`cargo-fuzz` target in `shakenfist-spice-protocol/fuzz` at
12:00 UTC daily, and on `workflow_dispatch`. It is not part of
either tier and gates nothing. The targets are read from the
`[[bin]]` tables in `fuzz/Cargo.toml` rather than listed in the
workflow, so a new one is fuzzed because it exists rather than
because somebody remembered to add it. That manifest and not a
glob over `fuzz_targets/`, because it is what `cargo fuzz build
<name>` itself resolves against: a glob would pick up a helper
module dropped in the directory, and would miss a `[[bin]]` whose
`path` points elsewhere.

`fuzz_handler_dispatch` is the one target that is not a parser: it
drives all seven channels' message handlers through the renderer's
`harness` feature. It is the expensive build in the lane because it
links the whole renderer, with `usbredir` and `webdav` on, where the
parser targets link only the protocol crate.

The shared `fuzz-smoke-%` rule runs every target with two libFuzzer
limits, `-rss_limit_mb=4096` and `-malloc_limit_mb=1024`. The malloc
limit is the one that matters: it fails on the allocation *request*, so
a server-chosen length reaching a multi-gigabyte `vec!` aborts even
though Linux overcommits and the pages are never touched, which an RSS
ceiling cannot see. The 1 GiB figure leaves room for the largest
allocation the tree permits on purpose, one decoded image at the pixel
cap. The RSS limit is raised from libFuzzer's default as a backstop
against a leak, since the handler target can legitimately hold a full
surface set.

The extraction lives in `tools/fuzz-targets.sh` rather than
inline in the workflow. It decides which targets get fuzzed at
all, which makes its failure mode silence — a target it drops is
never built, never fails, and so is never reported — and nothing
in this repository *tests* a workflow `run:` block: `actionlint`
lints the shell in one, but no lane executes it. As a script it
gets both, the second through `tools/test-fuzz-targets.sh`.

The extraction is an `awk` pattern, not a TOML parser, so it can
be shown valid TOML it does not understand — `name="x"` without
the spaces is the practical one, and `cargo fuzz` accepts it. The
zero-target guard only catches losing *every* target, so the
script counts `[[bin]]` tables independently and fails if that
count and the number of names parsed disagree. The count
deliberately tolerates leading whitespace the parser does not: a
guard blind in the same places as the thing it guards would agree
with it and say nothing. The name is taken as the whole remainder
of its line rather than as `awk`'s third field, so a name
containing a space arrives whole and is rejected by the
`[A-Za-z0-9_-]` check; reading the third field would hand back
its first word, which looks like a clean shorter name, agrees
with the table count, and fuzzes a target that does not exist.

A quoted value is matched and unwrapped whole, in both of TOML's
string spellings, rather than having its quotes stripped and a
trailing `#` comment cut off afterwards. That order is the point.
Cutting at the first `#` first would turn `name = "fuzz#target"`
into `fuzz` — a plausible-looking shorter name that passes the
charset check and fuzzes a target that does not exist, which is
the same silent shortening every other guard here exists to
prevent. Unwrapping first means a `#` inside the literal survives
to be rejected loudly, and a `#` after it is never part of the
value at all. Both spellings and the trap are fixtures in
`tools/test-fuzz-targets.sh`.

It is one job, not a matrix leg per target. Every leg of the
matrix it replaced spent 255 of its 340 seconds on `ensure-cache
fuzz-devcontainer` — the same image build, four times, on four
separate runners, ahead of 78 seconds of work that actually
differed. Sharing it trades wall-clock the nightly does not need
(roughly 570s serial against 340s parallel) for the thing that
is actually scarce, which is `l` runners.

It used to be the merge tier's other half, running on
`merge_group` beside the cross-platform builds. That asked the
shared `l` pool for four runners at the moment a merge group
formed — the largest single request ryll makes of a pool six
workers wide across every repository — and when the pool was
starved the queue did not merely run slowly. GitHub's
`check_response_timeout_minutes` caps at 360, it is a wall clock
from when the merge group forms, and it does not distinguish a
job that is running slowly from one that has not been given a
runner. Three times in eight days
([#329](https://github.com/shakenfist/ryll/issues/329)) the fuzz
jobs waited out the full six hours and the pull request was
evicted from the queue. On the third occasion they got runners
and passed twenty minutes *after* the eviction, so the merge
group's run was entirely green and the PR had silently failed to
merge.

The fuzz crate's format check came along with them, and it is
worth saying why it did not stay behind in the smoke tier
instead. The fuzz crate is a detached workspace, so `cargo fmt
--all --check` in the `lint` job does not reach it, and a format
check is otherwise exactly the sort of cheap, deliver-it-early
job the smoke tier is for. It is not cheap here: `make
fuzz-fmt-check` depends on `ensure-cache fuzz-devcontainer`,
which is 255 of the 340 seconds a fuzz leg used to take, and it
needs an `l` runner to do it. Paying that on every push to every
pull request would spend more of the scarce pool than moving the
fuzz jobs off the merge queue gives back, so formatting drift in
`shakenfist-spice-protocol/fuzz` is caught by the nightly along
with everything else.

Within the nightly the format check is tolerant rather than
fatal, and reports as its own issue through the reporter's
`--fmt-failure` mode. Formatting drift here is both the most
likely non-target failure in this lane and the least urgent one,
and a check that aborted the job would mean a target that had
genuinely stopped compiling stayed invisible for as long as the
format nit went unfixed — inverting the priority the lane exists
to serve. Its marker lives in `fuzz-logs/fmt/` so the
`fuzz-logs/*.failed` glob the report job walks cannot mistake it
for a target.

The `fuzz-devcontainer` build is the one thing that does abort
the job, in a step of its own ahead of both. Everything below it
needs that image, so a broken build is not a per-target failure:
letting it through would fail every target and file an issue
about each of them for one problem. Failing early leaves no
markers at all, which the report job reads as a run that died
before the targets and files exactly one issue about.

A smoke run that panics leaves the input that produced it in
`shakenfist-spice-protocol/fuzz/artifacts/<target>/`, and a step
before the upload copies that into `fuzz-logs/artifacts/` so it
travels with the logs. The 40-line tail in the issue body
usually carries libFuzzer's base64 line, but that is a fallback
rather than a guarantee, and a crash found a day later against
develop is worth more to reproduce than one that was in front of
a human immediately. The copy is deliberate rather than a second
`path:` on the upload step: a second path moves the artifact's
root up to the workspace, which would nest `fuzz-logs/` a
directory deeper than `tools/report-fuzz-run.sh` walks and turn
every failing night into a `--no-artifact` issue.

The job's `timeout-minutes: 90` covers every target end to end.
It was previously per matrix leg, i.e. per target. Four targets
finish inside ten minutes so there is a great deal of headroom,
but the work is serial now and `tools/fuzz-targets.sh` exists
precisely so the target count can grow without anyone editing
the workflow, so the budget is worth revisiting when it does.
A timeout truncates the loop, and the targets never reached
write no marker and are indistinguishable from passing ones;
only `targets-ran.txt`'s absence catches that, as a single
run-level issue that cannot name them.

The `report` job runs only on `develop`. `workflow_dispatch` is
the documented way to exercise this lane on demand, and without
that guard a dispatch from a scratch branch would file genuine
`bug`-labelled issues — which the real nightly would then dedup
onto, commenting on somebody's test issue instead of filing its
own. A branch dispatch still runs the fuzz job and still uploads
its logs; it just does not file.

The trade is deliberate: a fuzz target that stops building is
now caught within a day rather than before the change lands.
That is acceptable here because this is a build-and-doesn't-panic
gate rather than a real fuzz campaign — long-running
coverage-guided fuzzing is [#135](https://github.com/shakenfist/ryll/issues/135) —
and because nothing else in the merge tier depended on its result.

### Failures are issues, not a red workflow

Nobody reads a scheduled workflow's result. A failing pull
request check stands between someone and their merge; a failing
nightly is a mark on the Actions tab, and GitHub's only
notification for it is an email to whoever pushed last, which at
12:00 UTC is nobody's inbox in particular.

So the `report` job files a GitHub issue per failing target, and
*that* is the notification. Two scripts do it:
`tools/report-fuzz-run.sh` walks the marker files the fuzz job
left behind and decides what gets reported, and
`tools/report-fuzz-failure.sh` writes each issue. Both are
scripts rather than workflow `run:` blocks for the reason given
above for `tools/fuzz-targets.sh`: nothing lints or tests a
`run:` block, and every one of these three has silence as its
failure mode. `tools/test-report-fuzz-run.sh` stubs the reporter
and asserts which invocations the walk chooses, which is the part
the reporter's own test cannot see.

Six details in the arrangement are load-bearing:

- The fuzzing step exits 0 whatever the target does, recording
  the verdict as a marker file. A step that aborted the job would
  take the log upload and the report job with it. The markers
  carry text rather than being `touch`ed empty: a zero-byte
  file's survival through `upload-artifact` and back is an
  assumption, and a marker that went missing would read to the
  report job as a run that failed outside the targets — an
  actively wrong diagnosis, filed under the wrong title.
- The log is uploaded before anything fails, because when issue
  filing is the thing that broke, the artifact is how the failure
  reaches a human.
- `fuzz-logs/` is created in a step of its own, immediately
  after `actions/checkout` and ahead of everything else that can
  fail, and the report job's `download-artifact` is
  `continue-on-error`. A job that died in the devcontainer build
  or the format check writes no marker and no log; an upload of
  an empty path creates no artifact, and a download of a missing
  artifact is a hard error that would take the report job — and
  with it the whole notification — down with the fuzz job. The
  step sits *ahead* of the cargo cache rather than after it
  because the two run-level modes below exist to be told apart:
  behind the cache restore, a cache failure wrote no run marker
  and so filed `--no-artifact`, whose body sends the reader to
  the upload and download steps — the wrong first move for a job
  that never got as far as having anything to upload.
- The target step writes `fuzz-logs/targets-ran.txt` *after* the
  loop, and the walk keys its run-level branch on that file's
  absence. A passing target writes no marker, so an empty marker
  set on its own is ambiguous between "every target passed" and
  "the loop never ran" — and the loop does abort, at an
  `exit 1`, when `tools/fuzz-targets.sh` rejects the manifest.
  Inferring the answer from the absence of *other* markers is
  what a second failure on the same night can mask: a formatting
  drift and an unreadable manifest together used to file the
  formatting issue and say nothing at all about no target having
  been fuzzed. A positive completion marker says which happened
  directly, so the two cannot interfere.
- The report job never finishes having reported nothing. It only
  runs when the fuzz job did not succeed, so a marker set that
  accounts for no failure is itself a failure worth hearing
  about — the run died before the loop, the loop was cut short,
  or something after it (the artifact upload, say) broke. Which
  of those gets said depends on `fuzz-logs/run-info.txt`, written
  immediately after checkout. Present, the artifact round-tripped
  and the failure really is in the run: `--run-failure`. Absent,
  either checkout itself failed — it is the one step ahead of the
  marker, and the `--no-artifact` body names it first — or the
  logs never arrived at all; both leave the fuzz job's own
  failure unread, so both are `--no-artifact` — unless the run
  is old enough to have waited out the queue limit, when it is
  `--queue-limit` (see ["The 24-hour queue
  limit"](#the-24-hour-queue-limit)). The
  modes are separate because they are different bugs with
  different first moves, and because they carry separate titles
  none of them can dedup on top of another and bury it.
- Reporting runs on the static runner, where the rest of this
  repository's `gh` calls run. The `debian-12-docker` image is not
  known to carry the CLI. A failure to report is counted rather
  than thrown, and fails the job at the end: one target nobody
  could file about must not stop the rest being filed.

Recurrences comment on the open issue for that target rather
than filing a duplicate: a target that stops compiling stays
broken until someone fixes it, and without dedup the nightly
would file one issue per target per night. The dedup lookup
matches on issue title alone and deliberately not on the `bug`
label the reporter applies, because a label stripped during
triage would silently switch dedup back off.

A lookup that fails falls through to filing — a duplicate issue
is a much smaller problem than a failure nobody hears about —
but it says so first. The `gh issue list` call and the `jq` that
reads it are separate steps with their statuses checked, and a
missing `jq`, a non-zero `gh`, or output `jq` cannot parse each
emit a `::warning::` before falling through. Without that,
a permanently broken lookup and a genuine first failure produce
the same empty answer, and the nightly quietly refiles the same
issue every night — which reads as ordinary nightly noise rather
than as the reporter being broken.

Because dedup keys on an *open* issue, closing one is part of
the fix. An issue left open after the target is repaired turns
every later failure of the same thing into a "Failed again"
comment on a thread people have stopped reading, rather than
into new work. Nothing closes them automatically — the fuzz job
runs on `debian-12-docker`, which is not known to carry `gh`,
and giving it `issues: write` to close what the static runner
filed would spread the credential across both — so every issue
this lane files says so in its own body, where the person doing
the fixing will read it.

The reporter is the only channel this lane has, so its failure
mode is silence — and silence is invisible until a fuzz target
happens to break. `tools/test-report-fuzz-failure.sh` pins its
behaviour against that: the excerpt bounds, the UTF-8 and NUL
scrubbing, the markdown fence, the `--run-failure`,
`--no-artifact`, `--queue-limit` and `--fmt-failure` bodies, and
the argument contract, all through `--dry-run` so it needs no
network and no `GH_TOKEN`.

Dedup is covered too, and that part cannot go through `--dry-run`
— a dry run returns before the reporter talks to GitHub at all,
which would leave the search qualifier, the `--json` field set
and the jq exact-title match untested. Those are the pieces a
`gh` or API change breaks *quietly*: a lookup that starts
returning nothing does not error, it just files a fresh issue
every night. So the reporter takes its `gh` command from `$GH`
and the test stubs it, driving the recurrence, first-failure,
near-miss-title, unparseable-response and failing-`gh` paths
against canned responses — the last two also asserting the
warning, which is the only thing separating a broken lookup from
a first failure.

The recurrence case asserts the recorded `gh` argv and not only
the outcome. The stub answers any `issue list` from its canned
response whatever it was asked, so an assertion that only reads
the result holds just as well for a lookup that has lost
`in:title` or asks for a field set the jq cannot read. The
qualifier, the `--state open` filter and the exact
`--json number,title` field set are each pinned directly, the
last of them as a substring with a trailing space so that a
widened field set does not satisfy it.

It runs in pre-commit and in `ci.yml`'s `shellcheck` job, beside
the audit-range test, `tools/test-report-fuzz-run.sh` and
`tools/test-fuzz-targets.sh`, which exist for the same reason.

Two of its assertions depend on tools the test does not itself
need — `iconv` for the UTF-8 scrub, `jq` for the dedup lookup —
and skip when they are absent. That is right in pre-commit, where
a missing tool must not block an unrelated commit, and wrong in
CI, where an image change that dropped `jq` would quietly delete
the most valuable coverage in the file and leave the check green.
So `ci.yml` sets `FUZZ_REPORTER_TEST_STRICT=1` and the skips
become failures there — and, because that turns the `jq` skip
into a hard failure, the job installs `jq` alongside `shellcheck`
rather than assuming the `debian-12` image carries it. Every
other `jq` user in this repository runs on the static runner, so
nothing had established that it does.

### What the reporting does not cover

Everything above protects against a *fuzz* failure going
unheard. It does not protect against the notification channel
itself being what broke, and that residual hole is worth naming
rather than leaving a reader to infer that the lane is
airtight.

If `gh` is missing from the static runner, the `GITHUB_TOKEN` is
under-scoped or expired, the `bug` label has been deleted, or
`tools/report-fuzz-run.sh` exits 1 on failures it counted but
could not file, the outcome is exactly the one this section
opens by rejecting: a red scheduled run and no issue. The tests
above make that unlikely for reasons inside the scripts —
argument handling, body construction, the marker walk, the dedup
lookup — but nothing exercises the live path, because the report
job only runs on `develop` and only when a fuzz job has already
failed. The first real execution of the filing path is the first
night something genuinely breaks.

Two things bound it in practice. The reporter fails the report
job rather than swallowing an error, so the run is at least red
on the Actions tab; and the fuzz job's own logs survive for 30
days in the `fuzz-logs` artifact, which is the fallback the
"upload before anything fails" ordering exists to guarantee. If
a stronger guarantee is ever wanted, the shape that would give
it is a low-frequency canary — a monthly dispatch that files a
known issue and immediately closes it — which detects a dead
reporter without waiting for a real failure to do it.

This shape is the fleet-wide standard, generalized from instar's
`coverage-fuzz.yml`; the criterion is
[fuzz-nightly-reporting](https://github.com/shakenfist/development/blob/main/docs/audits/fuzz-nightly-reporting.md)
in shakenfist/development.

## The mermaid lint lane

`mermaid-lint.yml` renders every tracked markdown file that
contains a mermaid diagram and fails on any that does not parse.
The checker is not here: the workflow is a caller stub whose one
step is `uses: shakenfist/actions/mermaid-lint@main`, and the
composite action behind it holds the pinned container, the fence
rules, the exclusion handling and the exit-status handling.
`tools/mermaid-lint.sh` is a wrapper for running the same checker
by hand, which finds a `shakenfist/actions` clone and execs its
copy, so a local run and the lane are the same code.

Both files are copies of `templates/mermaid-lint/` from
`shakenfist/development` and are byte-identical to the template,
so drift shows up as a diff rather than as a surprise. Sync from
there rather than editing either file here. What ryll legitimately
chooses stays in this repository: when the lane runs, on what
runner, and which of its own trees to leave alone, in
`tools/mermaid-lint-exclude`.

A mermaid syntax error is invisible to everything else in CI. It
commits cleanly, passes rustfmt, clippy, shellcheck and
skillsaw, and then shows an error box on GitHub and nothing at
all on the mkdocs site. Nothing else reads a diagram, which is
the gap this lane closes.

It runs on `pull_request` and on pushes to `develop`, filtered
to markdown plus this workflow and `tools/mermaid-lint-exclude`,
so a change to the lane that touches no markdown still runs it.
What the filter cannot name is the checker, which lives in
`shakenfist/actions` and is read at `@main`: a change to it
reaches this lane on the next run something else triggers, and
never triggers one of its own. That is the cost of sharing at a
moving ref, and the trade is that the checker's own repository
runs it against the fleet's fixtures on every pull request there.
`REVIEWS.md` is excluded on both sides — the workflow's filter
and the checker's own candidate set — because a review session
rewrites it without changing a diagram, and the two exclusions
have to move together.

The job needs a docker daemon, because `mmdc` renders through a
headless browser and the fleet keeps chromium off the runners.
That is why it asks for `debian-13-docker` rather than a static
runner: that pool is mixed, holding both persistent virtual
machines, which have docker, and runner pods, which do not. The
container runs with `--network none`: rendering is a local
operation, and this is third-party code driving a browser over
repository content.

To run it locally, which the pre-push audit's documentation
review should:

```bash
tools/mermaid-lint.sh            # every tracked markdown file
tools/mermaid-lint.sh docs/x.md  # just this one
```

Check the exit status directly rather than piping the script
into `tail` or `grep`, which reports the filter's status and
turns every failure green.

### It is deliberately not a gate

This lane is the one job that can fail a pull request without a
gate depending on it, and that is on purpose rather than an
oversight of the rule in [the three gates](#the-three-gates).

It is path-filtered, so it does not run at all on a pull request
that touches no markdown. A required status check that never
reports blocks the pull request forever, so making this one
required would mean every Rust-only change waiting on a check
that will never arrive. Adding `merge_group` instead does not
help either: `paths` is not supported on that event, so every
merge would spin a virtual machine to lint diagrams the pull
request already linted.

So it is advisory. A red **Mermaid lint** on a pull request is
visible and is expected to be fixed, but nothing enforces that
automatically.

## The Proxmox lane

`proxmox-functional.yml` proves that ryll's SPICE HTTP CONNECT
tunnelling actually works against a real Proxmox VE spiceproxy,
not just against the direct-qemu and Shaken Fist targets the
other functional lanes cover. It deploys a single-node PVE 9
through `shakenfist/actions`'
[`deploy-proxmox-on-shakenfist`](https://github.com/shakenfist/actions/blob/main/docs/actions.md),
builds the `ryll` under test first so a compile error never books
the ~20-minute node deploy, and then runs
`tools/proxmox-smoke.py`'s four checks (positive, expired ticket,
wrong pin, missing pin) against the node's spiceproxy, each
minting its own fresh ticket. See the script's own docstring for
the checks' oracles and timing.

It is advisory, for the same path-filter reason as [the mermaid
lint lane](#it-is-deliberately-not-a-gate): it is filtered to
`shakenfist-spice-protocol/src/**`,
`shakenfist-spice-renderer/src/**`, `ryll/src/config.rs`,
`ryll/src/main.rs`, the workflow itself and
`tools/proxmox-smoke.py`, so a required check on it would never
report on a pull request outside those paths and would block
that pull request forever. It runs on `pull_request` against
`develop` and on `workflow_dispatch`; there is no schedule,
because drift in the Proxmox substrate itself is the job of the
action repository's own weekly lane, not this one.

Like the mermaid lane, and unlike ryll's other self-hosted VM
lanes, it carries a fork guard: the runners hold
`/srv/github/id_ci`, the key to every node in the CI mesh, and
this lane uses it to create a Shaken Fist instance, so it does
not run against a pull request from a fork.

It is also the one ryll lane whose runner is **bound**, and for
the same reason it carries the fork guard: it creates a Shaken
Fist instance. That instance is admitted against the capacity
claim on the runner's own namespace, and the runner itself
already occupies that claim, so the claim has to cover the
runner *plus* the node. An unbound runner's claim is sized for
whichever jobs the conductor saw pending in its `(image, size)`
pool, and GitHub will then hand that runner any job whose labels
the runner's own labels cover — which is how this lane once
landed on a runner claimed for jobs that create nothing and had
its node refused with a non-transient 403
(`shakenfist/private-ci#337`). Binding gives the lane a pool of
one:

```yaml
runs-on:
  - self-hosted
  - bound-debian-13-docker
  - bound-l
  - "bind-${{ github.run_id }}-${{ github.run_attempt }}-proxmox-functional"
```

A bound runner advertises nothing beyond its `bound-` labels,
its `bind-` token and the `self-hosted`, `linux` and `x64`
labels GitHub adds to every self-hosted runner itself — so the
usual `vm` label is absent, because the conductor refuses a
binding carrying any other label and a runner advertising `vm`
could be taken by any unbound job asking for a subset of its
labels. `linux` and `x64` being advertised does not make them
writable in `runs-on`: the conductor reads the label set the job
*requests*, and refuses a binding that requests anything beyond
`self-hosted`, `bound-*` and the token — which is why the lint
below allows only those three, `linux` and `x64` included.

It is still a conductor-provisioned virtual machine,
with `/srv/github/id_ci` and `~/.shakenfist` written by the same
cloud-init as every other runner, which is why dropping `vm`
costs this lane nothing and why the fork guard above is
unchanged.

That label set is a contract, and breaking it is silent: the
conductor refuses a binding carrying anything else, so a future
edit "restoring" `vm` or `l` beside the bind token produces a job
that queues with no runner rather than a job that fails. Since
every other lane in the repository does carry those labels, that
is an easy edit to wave through — so it is checked rather than
left to the comment above.
`tools/check-runner-labels.py` reads every `runs-on` in
`.github/workflows/` and fails when a list carrying a `bind-`
token carries anything but `self-hosted` and `bound-*` labels,
when a `bound-*` label appears with no token to claim it, or when
a `bind-` token does not interpolate both `github.run_id` and
`github.run_attempt` — a token that is the same on every run is
shared between runs, which is the sharing binding exists to
prevent. It runs as a pre-commit hook and as the `runner label
contract` job in `ci.yml`, which `Can enqueue` and the automated
reviewer both depend on, so breaking the contract blocks the pull
request rather than only colouring a check red.

Because the whole point is to remove a silent pass, a `runs-on`
the checker cannot read as a list of labels — the
`{group:, labels:}` mapping form, an unterminated flow sequence,
a `runs-on:` with nothing under it — is a violation rather than a
block it skips. Only a single `${{ }}` expression, which names no
labels to check, is skipped. Two sentinels cover the parser
breaking wholesale: a scan that reads labels from no `runs-on` at
all fails, and so does one that finds no `bind-` token anywhere,
since the flow-style lanes alone would keep the first count
healthy while the one block-style bound lane went unread.
`tools/test-check-runner-labels.py` covers each of those shapes
and pins the real bound lane's parse, because an exit code of
zero is also what a parser that never saw that lane returns.

Binding trades the 403 for a dependency on the conductor, and
the shape of that failure is worth knowing because it is quieter
than the one it replaces. A bound job whose runner never appears
does not go red promptly: it sits queued, because
`timeout-minutes` bounds execution once a runner picks the job
up and not the wait beforehand, so the check stays pending for
about a day before GitHub's own job-queue limit ends it. Do not
plan around *how* it ends — see ["The 24-hour queue
limit"](#the-24-hour-queue-limit) — because the useful signal
arrives long before that: read a **Proxmox functional** check
that sits pending with no runner as a binding that was never
satisfied rather than as a GitHub outage, and look in that
order: that the run's `bind-` token appears as a registered
runner label on the repository, then the conductor's claim log.
A run cut short by `cancel-in-progress` is cheaper than it looks,
on the other hand — its runner is surplus for a token no job will
ever claim, and is reaped like any other idle runner.

Any future ryll lane that creates a Shaken Fist instance wants
the same treatment. The claim machinery, the label contract and
the roster of who binds live in `shakenfist/private-ci`, which
is private and so not reachable from the published copy of these
docs, in `docs/capacity-claims.md` under "Binding a job to its
runner".

## The RDP smoke lane

`rdp-smoke.yml` proves that `ryll --rdp` serves a real RDP client
end to end. It builds ryll with the default-off `rdp` feature
(`make release-rdp`), then runs `tools/rdp-smoke.py` in an image of
its own (`tools/rdp-smoke/Dockerfile`: Debian 13 with QEMU, OVMF,
Xvfb, FreeRDP, xdotool and xwd), so the build devcontainer stays
lean and the runner installs nothing. The driver boots the UEFI
latency guest in QEMU, starts `ryll --rdp` against it and connects
FreeRDP under Xvfb. Everything talks over the container's loopback
(`--network none`). QEMU is given `/dev/kvm` when the runner has
one and falls back to TCG when it does not; the driver prints which,
and the FreeRDP and QEMU versions it ran.

Any keypress in that guest advances a fixed eight-colour cycle, so
the oracle is the colour at the centre of FreeRDP's window, read
with `xwd` and compared with the guest's own screen as QEMU dumps
it. A colour change can only come from a key that went from FreeRDP
through ryll and SPICE to the guest, and a frame that came all the
way back; no ryll log line can make it pass. The seven checks run
in order, each building on the state the one before left:

1. **authenticate**: FreeRDP connects with the driver's fixed
   password, and ryll logs that it authenticated the client.
2. **frame**: the window's centre shows the guest's colour.
3. **input**: a key typed into FreeRDP moves the centre to the
   guest's next colour.
4. **client-reconnect**: FreeRDP is killed and started again, and
   input works through the new one.
5. **takeover**: a second FreeRDP connects, the first is
   disconnected, and input works through the second.
6. **spice-reconnect**: QEMU is stopped and started again on the
   same port. FreeRDP stays connected and shows its last frame at
   half brightness, then the new guest's frame, and input works.
7. **ctrl-c**: SIGINT to ryll with FreeRDP connected; ryll exits 0
   within 5 seconds and FreeRDP is disconnected.

Each check prints a `[rdp-smoke] <check>: PASS` or `FAIL` summary
line. Once one fails the rest print `SKIP`. A failure the
environment caused (Xvfb not starting, QEMU not starting, the guest
not booting, or QEMU restarting too slowly to land inside ryll's
retries) prints `FAIL (harness)` instead, so it is not read as
a ryll defect; the guest's boot is checked from its own screen
before ryll is started. The driver's docstring has the oracles and
the deadlines. Its pure parts, the pixel reads, the colour
comparisons, the ryll output lines it matches and the password
scrub, have unit tests in `tools/test-rdp-smoke.py`, which
pre-commit runs.

The password is a fixed test value, but it is still kept out of
the uploaded logs: ryll prints it at launch, so each process writes
to a private directory in the container, and only copies with the
password redacted are saved. The lane fails if ryll prints it
anywhere but its launch line.

To run it locally, which takes about half a minute once the image
and the build are warm (the checks themselves take under twenty
seconds with KVM, and barely longer without):

```bash
make rdp-smoke
```

It boots its own QEMU on a port it picks inside the container, so
it does not disturb a `make test-qemu` guest or anything listening
on this host. Logs land in `target/rdp-smoke/logs/` (set
`RDP_SMOKE_LOGS` to move them).

The guest image it boots is downloaded by the `$(QEMU_TEST_IMAGE)`
rule in the Makefile, which verifies it against a pinned SHA-256
(`QEMU_TEST_IMAGE_SHA256`) and only then moves it into place. Two
consequences worth knowing when this lane fails on the image rather
than on ryll. A download that fails or returns an error page now
fails the rule instead of being saved as the guest, and leaves
nothing behind for make to treat as up to date. And a deliberately
regenerated image fails every run until that digest is updated in
the same commit that publishes it -- which is the trade for a
substituted image being a checksum failure rather than a guest that
boots strangely. `make clean-testdata` removes the downloaded copy
(it is 640 KB, so re-fetching costs nothing).

It is advisory, for the same reason as [the mermaid lint
lane](#it-is-deliberately-not-a-gate): its `pull_request` trigger is
filtered to `.github/workflows/rdp-smoke.yml` alone, so it would
never report on any other pull request. It runs nightly against
`develop` at 14:40 UTC, which is what builds its flake record, and
on `workflow_dispatch`. The pull request trigger exists so that a
change to the lane runs before it merges: a workflow cannot be
dispatched or scheduled until it is on `develop`. Pull requests
that touch the RDP code do not run it, to keep `l` runners free; run
`make rdp-smoke` locally for those. Like the smoke tier it is fork-guarded:
its `vm` runner holds the same CI mesh key, and a fork reaches the
lane just by editing the workflow.

The criterion for moving it into `ci.yml`'s smoke tier, set before
the record exists so that it cannot drift to whatever is convenient
later: **fourteen consecutive green nightly runs, with no rerun
needed**. Once that is met, a pull request proposes the move, and
with it whether release builds should turn the `rdp` feature on.
Until then a red nightly is investigated, not re-run until green.

## The three gates

The `develop` ruleset requires exactly three status checks, and
none of them builds anything — they are aggregators over the
jobs that do:

* **`Can see status`** runs `true` on every event. It exists so
  the ruleset always has at least one check it can see, on both
  pull requests and merge groups.
* **`Can enqueue`** depends on every smoke-tier job and runs
  only when the event is not `merge_group`.
* **`Can merge`** depends on every merge-tier job and runs only
  when the event *is* `merge_group`.

Each gate uses `if: always()` so it still runs when a dependency
failed or was skipped, and then evaluates a jq expression over
the `needs` context that maps each dependency to "success or
skipped" and requires all of them:

```bash
jq '. | to_entries
      | map([.value.result == "success",
             .value.result == "skipped"] | any)
      | all'
```

Treating a skipped dependency as success is what makes the
review-only fast path work — see below. A failed or cancelled
dependency fails the gate.

The gate that does not apply to a given event is itself skipped,
and GitHub treats a skipped required check as satisfied. That is
why `Can merge` being skipped does not block a pull request, and
`Can enqueue` being skipped does not block a merge group.

!!! warning "Adding a job means editing a gate"

    A new job is not really required until it is in a gate's
    `needs` list. Add smoke-tier jobs to `can_enqueue` (and, if
    the automated reviewer should wait for them, to
    `automated_reviewer`); add merge-tier jobs to `can_merge`. A
    job that no gate depends on can fail without blocking
    anything.

    There is one deliberate exception: the mermaid lint lane,
    which is path-filtered and so cannot be required. See [the
    mermaid lint lane](#the-mermaid-lint-lane).

    `tools/check-ci-gates.py` checks this, as a pre-commit hook
    and as a step in the `shellcheck` job. A job added to no
    gate's `needs` list used to look exactly like a job that
    passes: the `runner label contract` job was added that way and
    caught in review, not by CI. The script reads `ci.yml`, and
    fails unless every job in it is a gate, is named in
    `can_enqueue`'s or `can_merge`'s `needs` list, or is in the
    allowlist in the script with the reason it gates nothing. The
    allowlist holds one entry, `automated_reviewer`: the reviewer
    waits on the smoke tier and gates nothing itself.

    Two things it does not check, both deliberately. Whether a job
    is in the *right* gate -- the tiers run on different events, so
    a job in the wrong list is skipped rather than run, and reading
    a job's tier means evaluating its `if:`. And whether a
    smoke-tier job is also in `automated_reviewer`'s `needs:`,
    which is the judgement above rather than a rule.

## The life of a pull request

1. You push a branch and open a pull request against `develop`.
2. The smoke tier runs. The automated reviewer runs once every
   smoke job has passed.
3. `Can enqueue` goes green. `Can merge` shows as skipped.
4. You merge the pull request. GitHub does not merge it
   immediately — it adds it to the merge queue.
5. The queue creates a `gh-readonly-queue/develop/pr-N-<sha>`
   ref containing your change merged onto the current `develop`,
   and CI runs on it with the `merge_group` event. Only the
   merge tier runs; every smoke-tier job is skipped.
6. `Can merge` goes green and the queue moves `develop` to the
   merge commit it just tested.

The queue is configured with ALLGREEN grouping and
`max_entries_to_build: 1`, which deliberately disables
speculative stacking: one entry builds at a time. For a
single-developer project on a loaded CI cluster that trades peak
throughput for never wasting a run on a speculative build that
gets ejected and rebuilt. With concurrency above one, a second
entry builds stacked on the first and any failure ahead of it
ejects that work and rebuilds the group on a new SHA; shakenfist's
merge-tier failures are mostly CI-cluster load, and stacked builds
were observed rebuilding one entry five times in a day while adding
the very load that causes the failures.

The remaining parameters are `merge_method: MERGE`,
`max_entries_to_merge: 5`, `min_entries_to_merge: 1`,
`min_entries_to_merge_wait_minutes: 5` and
`check_response_timeout_minutes: 360`, copied from shakenfist's
ruleset. With a minimum of 1 the wait timer never engages (it is
the timeout for reaching the minimum group size, which one entry
already satisfies), so each entry merges as soon as its own merge
group is green. Batching with `min_entries_to_merge >= 2` would add
latency and save nothing, because the queue builds one merge group
and runs one CI run per entry regardless.

## Reading a merge queue ejection

If a merge-tier job fails, `Can merge` fails, and GitHub removes
the pull request from the queue. This is the part that surprises
people:

**The failing checks do not appear in the pull request's checks
list.** They ran against the merge group ref, not against your
branch, so the pull request shows only a timeline event saying
it was removed from the merge queue.

To find out what happened:

* Follow the link in that timeline event, or
* go to **Actions → CI** and look for the run whose branch is
  `gh-readonly-queue/develop/pr-<your PR>-<sha>`.

An ejection usually means one of two things. Either your change really
does break a platform the smoke tier cannot see — the usual
suspects are the msvc Windows builds and anything that only
compiles on aarch64 — or the merge tier hit infrastructure
flakiness. Push a fix and merge again, or just re-queue the
unchanged pull request if you believe it was flaky.

For a pull request from a fork there is a third: the merge group is
the first CI build its code ever gets, because the smoke tier is
fork-guarded. An ejection there may be an ordinary build failure the
smoke tier never had the chance to report.

A queued entry is also rebuilt when `develop` moves underneath
it, which the `prune-reviews` bot does after most merges. With
one entry at a time this is usually invisible, but it is the
thing to look at if you see queue churn.

## Review-only changes

Changes that touch only the code-review artefacts —
`REVIEWS.md`, `.vscode/*.weaudit` and `.vscode/*.weaudit-shas.json`
— cannot affect the build, so `check_paths` skips every tier job
and every lint for them. Both gates still pass, because their jq
counts a skipped dependency as success, so such a pull request
goes through the queue without running a single build.

Only the content scanners still run: `gitleaks`, `bidi-check` and
`skillsaw` consume no filter at all, because review notes are
prose, and a secret, a smuggled character or an instruction
planted for an agent to load lands in prose as easily as in code.

`check_paths` publishes two outputs, and which one a job consumes
— or whether it consumes either — is decided by what the job
reads:

| Output | False when | Consumed by |
|--------|-----------|-------------|
| `code_changed` | the change is only `docs/**` or review state | the tier jobs and the lints that read source: `lint`, `build-linux`, `check-windows`, `build`, `cargo-audit`, `cargo-deny`, `shellcheck`, `offline-mount` |
| `non_review_changed` | the change is only review state | the whole-tree checks: `source-size-ratchet`, `runner-labels` |
| neither | — | the content scanners: `gitleaks`, `bidi-check`, `skillsaw` |

The whole-tree checks need the second output rather than the
first. They measure the tree against a baseline instead of
reading the diff, so their verdict turns on files the pull
request did not touch — including, for the ratchet, any `.sh` or
`.py` added under `docs/`, which `code_changed` would have
skipped. Review state is the one thing that cannot move them: the
ratchet measures files by extension, and neither `.md` nor
`.json` is in its `SOURCE_EXTENSIONS` or its comment-pass map. A
new job belongs in one of these three classes, and what it reads
decides which — not how much of the tree it reads.

That distinction was learned the hard way. Before it existed the
ratchet consumed no filter, on the whole-tree argument, and
[#921](https://github.com/shakenfist/ryll/pull/921) — five files
of review marks — went red on a three-line overrun in
`ryll/src/rdp.rs` that had landed on `develop` the day before.

`check_paths` uses `dorny/paths-filter` with
`predicate-quantifier: 'every'`. That matters: with the default
quantifier a file matches if it matches *any* pattern, so `'**'`
would match everything and silently defeat the `!REVIEWS.md`
exclusions. It is also why both outputs are spelled as negatives
— "something outside these paths changed" — since the quantifier
belongs to the step and not to a filter key, and under `every` a
positive key listing `REVIEWS.md` and the weaudit files would
match nothing at all. Keep the skip lists in sync with the
`.vscode` whitelist in `.gitignore` and with
`codeql-analysis.yml`, which alone also skips
`.vscode/review-scope.toml` because CodeQL does not read it.

## Retesting

Commenting `@shakenfist-bot please retest` on a pull request
dispatches `ci.yml` against the branch. `pr-retest.yml` is the
shared template verbatim and names no workflow itself: it
dispatches whatever the `RETEST_WORKFLOW` repository variable
names, and ryll sets that to `ci.yml`. Unset, it falls back to
the fleet default `functional-tests.yml`, which ryll does not
have, so every retest would fail with a comment saying why.
Because
`workflow_dispatch` runs both tiers, this exercises the merge
tier on the branch — useful for confirming a Windows or macOS
fix before queueing, rather than discovering it by ejection.

A dispatch run does **not** report into a queued entry. To
retest something already in the queue, remove it from the queue
and add it again.

## Where binaries come from

There is no longer a `push: branches: [develop]` trigger on
`ci.yml`. The merge queue already tests the exact commit that
lands, so a push-triggered run would only repeat it.

| You want | Look at |
|----------|---------|
| Binaries for a pull request | The `Build (Linux x86_64)` job's artifacts on the pull request's CI run (`.deb` and `.rpm`, 30-day retention) |
| Binaries for a `develop` SHA | The `merge_group` CI run that landed it — all four platform builds attach their artifacts there |
| Binaries for an arbitrary branch | Run `manual-build.yml` (Actions → Manual build) and pick the platforms |
| PyPI wheels for a branch | Run `manual-build.yml` with the opt-in `wheel-x86_64` and `wheel-aarch64` platforms; it builds them exactly as `release.yml` does |
| Release binaries | `release.yml`, triggered by a `v*` tag — see [releasing.md](/components/ryll/releasing/) |

## Branch protection and the bot

The `develop` ruleset ("Develop branch") requires a pull
request, enables the merge queue, requires the three gate
checks, and blocks deletion and non-fast-forward pushes.

The one thing that still pushes directly to `develop` is the
`prune-reviews` workflow, which drops review marks invalidated
by whatever just merged. It pushes with an installation token
for the `shakenfist-review-marks` GitHub App, which is the
ruleset's bypass actor; GitHub does not accept the built-in
Actions app as a bypass actor at all, so the App is
load-bearing rather than a preference. The commit itself is
authored as `shakenfist-bot`. The App's private key is the
`REVIEW_MARKS_APP_KEY` secret of the `review-marks`
environment, whose deployment branch policy admits `develop`
alone, so no other ref's run can mint a token. Each run mints
one token, limited to this repository and `contents: write`,
and revoked when the job ends. The ruleset's other bypass
actor, the "SF Can Skip Merge Queue" team, contains a human,
which is the escape hatch if the ruleset ever wedges.

An App push retriggers workflows, where a `GITHUB_TOKEN` push
does not, so `prune-reviews` triggers itself once. That is safe
rather than a loop: the second run finds nothing to prune and
exits before committing.

The workflow is guarded to the default branch, because every
push starts a run and only `develop`'s should land anything. It
runs on an ephemeral vm runner, a fresh machine per job, and
still treats the workspace as hostile: there is no checkout,
the script comes from a fresh depth 1 clone of `develop` in
`RUNNER_TEMP`, and it lands from a second fresh clone, with the
token given to the final `git push` alone. The workflow and its
script are byte-for-byte copies of shakenfist/development's
`templates/review-tracking/`, which documents them; change the
template, not the copy.

Ruleset changes are captured under `.github/exported-config/`
by `export-repo-config.yml`, which runs daily and on demand. The
export currently shows `"bypass_actors": []` although the live
ruleset has two, so the audit trail does not record who can bypass.
That is not a bug in the export: GitHub omits the field from a
ruleset's representation for a reader without administration access,
and `GITHUB_TOKEN` cannot be granted it — `administration` is not one
of the keys a `permissions:` block accepts. The shared workflow
therefore says it could not look rather than claiming there was
nothing to see. The same limit is why the fork-PR approval policy
above has no automated check.

Two properties of the ruleset bite when editing it. `PUT
/rulesets/{id}` replaces the `rules` array and `bypass_actors`
wholesale, so a change must restate `deletion`, `non_fast_forward`
and the bypass list or they are silently dropped. And the three
required contexts (`Can see status`, `Can enqueue`, `Can merge`,
with GitHub Actions' integration id 15368) must match the gate
jobs' `name:` fields exactly: a misspelling blocks every pull
request on a check that never reports. Recovery is to `PUT` a
corrected array, or to set `enforcement` to `evaluate` while doing
so. The ruleset was extended from the existing history-protection
one rather than added beside it, so two rulesets never disagree
about the same branch.

Enabling it was ordered so the bot's push was proven first: the
`pull_request` rule forbids the direct push `prune-reviews` makes,
so the bypass credential had to work on a real post-merge run
before the ruleset started blocking `GITHUB_TOKEN` pushes, or ryll's
own automation would have been locked out of the branch it
maintains.

## Reproducing CI locally

Every Linux x86_64 job runs inside the devcontainer via the
Makefile, so the local commands are the ones CI runs:

```bash
make lint            # rustfmt + clippy, as the Lint job
make check-windows   # the Windows cross-check
make test            # the unit test suite
make test-crates     # each published crate in its own resolution (slower: rebuilds)
make web-smoke       # --web startup and shutdown
make web-smoke-tls   # the same, with TLS
make rdp-smoke       # the RDP smoke lane (rdp-smoke.yml)
make deny            # deny.toml's licence, ban and advisory policy, as the cargo deny job
make offline-mount-check  # the offline build mount, as the offline mount contract job
```

`make deny` builds a container of its own
(`.devcontainer/deny/Dockerfile`: the devcontainer plus
cargo-deny) the first time, for the reason the fuzz container
exists separately -- every build job builds the base image, and
nothing else needs that binary. It is the one local check that
needs network while it runs, because cargo-deny clones the
advisory database; it compiles nothing, so no build script runs
in it.

The merge tier cannot be reproduced locally — we own no macOS,
Windows, or aarch64 Linux hardware, which is also why those jobs
use GitHub-hosted runners and carry `audit-ok:
github-hosted-runner` markers for the workflow-standards
consistency audit.

### The base image pull is retried

Every `vm` runner is ephemeral, so it starts with an empty Docker
image store and pulls the devcontainer's base,
`mcr.microsoft.com/devcontainers/base:debian`, from an external
registry on every job that touches a `make` target. That is most of
the smoke tier. There is no registry mirror in front of it, so a
layer blob that arrives truncated is a failure of the external
registry that reads as a failure of the change under test: `failed to
register layer: Error processing tar file: archive/tar: invalid tar
header`, in the build's first step, twenty-five seconds into the job,
with every later step skipped. One such pull ejected a lockfile-only
pull request from the merge queue
([#364](https://github.com/shakenfist/ryll/issues/364)).

`make devcontainer` and `make rdp-smoke-image` therefore pull their
base images through `tools/docker-pull-retry.sh` before building,
which retries a failed pull three times with a widening gap. Three
things it deliberately does not do:

- it does not pull an image the local store already has, so a warm
  machine builds exactly as it did before and still needs no network
  — `docker build` does not refresh a tag it already holds either,
  without `--pull`;
- it does not retry the build, only the pull. A `docker build` that
  fails for a reason in the tree should fail once and say so;
- it does not expand build arguments, so `.devcontainer/wheel/Dockerfile`
  and `tools/kasm/Dockerfile`, whose bases are templated, still pull
  in a single attempt.

It is covered by `tools/test-docker-pull-retry.sh`, which drives it
against a stub `docker`, and that test runs in the `shellcheck` job.
A digest pin and a pull-through mirror are the other two answers to
this, and neither is here: a digest pin makes the pull reproducible
without making it succeed, and a mirror is fleet infrastructure
rather than a change to this repository.

## Workflow inventory

Renovate is not in this table. Dependency updates reach ryll from
the fleet runner in shakenfist/development, which works over every
managed repository in one pass, so ryll carries only `renovate.json`
and no workflow of its own; see the fleet audit
[renovate](https://github.com/shakenfist/development/blob/main/docs/audits/renovate.md).

`renovate.json` extends that repository's `renovate-fleet.json`
preset, which is where the policy now lives: the weekly and monthly
schedules, the dependency dashboard, `automerge: false` for minor,
patch and digest updates, the three-day `minimumReleaseAge`,
enabling Renovate's pre-commit manager (which keeps the revs in
`.pre-commit-config.yaml` current), and the regex versioning that
lets it read `shellcheck-py`'s four-component tags. A change to any
of those is a pull request against shakenfist/development, not
ryll. What stays in ryll's file is what only ryll knows: the holds
and groupings that follow from its own dependency graph.

| Workflow | Purpose |
|----------|---------|
| `ci.yml` | Smoke tier and merge tier, the three gates, and the automated PR review |
| `manual-build.yml` | On-demand binary builds of arbitrary branches |
| `release.yml` | Build and publish release artifacts |
| `codeql-analysis.yml` | CodeQL security scanning; skipped on review-only pull requests and on pull requests from forks, which are scanned only by the post-merge push run, so a green `Analyze` on a fork pull request means skipped, not clean. Languages are pinned in the workflow; C is not scanned |
| `supply-chain.yml` | Weekly advisory drift against develop (cargo-audit, cargo-deny); the PR-time scanners live in `ci.yml` |
| `fuzz.yml` | Nightly `cargo-fuzz` build and smoke run against develop; failures filed as issues |
| `mermaid-lint.yml` | Renders every mermaid diagram in the repository's markdown; advisory, not a gate |
| `proxmox-functional.yml` | Deploys a real Proxmox VE node and runs the SPICE HTTP CONNECT smoke checks against it; advisory, not a gate |
| `rdp-smoke.yml` | Nightly FreeRDP against `ryll --rdp` against a QEMU guest: authentication, frames, input, reconnects, takeover and Ctrl+C; advisory, not a gate |
| `export-repo-config.yml` | Daily repository configuration export |
| `pr-re-review.yml` | Bot-triggered PR re-review (`@shakenfist-bot please re-review`) |
| `pr-retest.yml` | Bot-triggered CI re-run (`@shakenfist-bot please retest`) |
| `prune-reviews.yml` | Prune stale review marks after each push to develop |

## Concurrency

Every job a pull request or PR comment can trigger must declare
a job-level `concurrency:` block that cancels superseded runs.
The self-hosted fleet runs `MAX_WORKERS = 6` across every
Shaken Fist repository, and the `l` pool is its scarcest
resource: without a concurrency group a superseded run can hold
an `l` slot for its full 45-minute timeout while its replacement
queues behind it.

Use the job-level form rather than the workflow-level one, so
that unrelated jobs in the same workflow do not cancel each
other:

```yaml
jobs:
  my-job:
    runs-on: [self-hosted, vm, debian-12, s]
    concurrency:
      group: ${{ github.workflow }}-${{ github.ref }}-my-job
      cancel-in-progress: true
```

Comment-triggered workflows (`pr-retest`, `pr-re-review`) need a
different group key:

```yaml
      group: pr-retest-${{ github.event.issue.number }}
```

`github.ref` points at the default branch for `issue_comment`
events, so it does not distinguish one pull request from
another. The PR number does.

Merge queue jobs need a different key again. On `merge_group`,
`github.ref` is the per-attempt queue branch
`gh-readonly-queue/develop/pr-<N>-<SHA>`, and GitHub mints a
fresh SHA every time it rebuilds the group — which it does on
every push to `develop`. A group keyed on it is therefore unique
per rebuild, `cancel-in-progress` never matches, and superseded
merge groups run to completion holding runners the whole fleet
shares. Branch the key on the event:

```yaml
      group: >-
        ${{ github.workflow }}-my-job-${{
        github.event_name == 'merge_group'
        && format('merge_group-{0}', github.event.merge_group.base_ref)
        || github.ref }}
```

The `merge_group-` prefix keeps a queue run from sharing a group
with a `workflow_dispatch` run on `develop`, whose `github.ref`
is the same string.

Cancelling a merge group is only safe because the queue is
serial: the develop ruleset sets `max_entries_to_build: 1`, so
the queue builds one entry at a time and any other in-flight
`merge_group` run is by definition superseded, its queue branch
already abandoned by GitHub. That setting and this key have to
move together. See
[shakenfist/kerbside#284](https://github.com/shakenfist/kerbside/issues/284)
for what the unfixed version cost, and the fleet audit
[merge-group-cancellation](https://github.com/shakenfist/development/blob/main/audits/merge-group-cancellation.md).

Scheduled, push-to-default, and release workflows must **not**
enable `cancel-in-progress`. Cancelling a release mid-publish
leaves partial state behind.

`fuzz.yml` is the awkward case: it is scheduled, but it also
takes a `workflow_dispatch`, and a manual run *should* supersede
an in-flight nightly rather than queue behind it. It resolves
that by making the flag an expression rather than choosing one
answer for both events:

```yaml
      cancel-in-progress: ${{ github.event_name == 'workflow_dispatch' }}
```

A flat `true` there is the general rule's case exactly. The job
waits on the same starved `l` pool the lane exists to get out of
the way of, so a nightly can still be sitting unstarted when the
next one is created, and `cancel-in-progress` cancels *pending*
members of a group as well as running ones. Night N would be
cancelled by night N+1 within a day of being created, which
`tools/report-fuzz-run.sh` reads as a superseded run and stays
quiet about — so the lane would go silent every night the pool
stays starved, in precisely the condition it was written for.
Left to queue, night N is ended by GitHub's job-queue limit after
24 hours instead, and the walk reads that by the run's age and
files it: see ["The 24-hour queue limit"](#the-24-hour-queue-limit).
The only young cancellation the lane makes itself is a dispatch
superseding a nightly, and the walk is right to file nothing about
that run beyond the markers it uploaded.

`rdp-smoke.yml` has the same problem with a third event: it also
runs on `pull_request`, where the general rule wants superseded runs
cancelled. Its flag is therefore true only for a pull request. A
dispatch on `develop` shares the nightly's group, and must not
cancel a running nightly whose result is part of the lane's flake
record:

```yaml
      cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

The flag governs running jobs only. GitHub keeps at most one
pending run per concurrency group whatever it says, so a new run on
`develop` still replaces a queued one: two nightlies queued behind a
starved `l` pool collapse into one, and a dispatch replaces a queued
nightly (or a nightly a queued dispatch). On other refs, dispatches
no longer cancel each other's running jobs.

### The 24-hour queue limit

A job no runner picks up does not queue forever: GitHub ends it
after about 24 hours. Two lanes here care what that ending looks
like — the nightly fuzz lane, which has to speak for a night it
never got to run, and [the Proxmox lane](#the-proxmox-lane),
whose binding can go unsatisfied — so it is worth saying plainly
that **GitHub's own documentation gives both answers, and this
repository has never observed which one arrives.**

The usage-limits page for self-hosted runners puts it as a
cancellation: "A job can be in the queue for 24 hours before it
is automatically cancelled", and that page's preamble says the
expected behaviour at any limit is a cancellation. The
self-hosted runners reference page puts the same bound as a
failure: "If the job remains queued for more than 24 hours, the
job will fail". The distinction is not pedantry: a reporting job
gated on `failure` alone would see the one and not the other.

So do not write a lane that depends on the difference, and do
not read either sentence as settled. Concretely:

- The fuzz lane's `cancel-in-progress` expression is still the
  right choice, because being cancelled by the *next nightly* is
  strictly worse than reaching the queue limit — it happens
  within a day instead of after one, every night the pool stays
  starved.
- The Proxmox lane's triage guidance deliberately keys off the
  *pending* check with no runner, which is visible for the whole
  24 hours and means the same thing either way.

Settling it would need an observation, not another reading of the
docs: register a job against a token no runner advertises, leave
it, and record the `conclusion` it ends with. The fuzz lane does
not depend on the answer. Its report job runs for a `cancelled` fuzz
job as well as a failed one, and `tools/report-fuzz-run.sh` asks
something this repository *can* observe instead: how old the run is.

| Fuzz job ended | How old the run was | What the lane does |
|---|---|---|
| `failure`, artifact arrived | not read | reports from the markers |
| `failure`, no artifact | 20 hours or more | reports `--queue-limit` ("Nightly fuzz run never got a runner"): it waited out the queue limit |
| `failure`, no artifact | under 20 hours, or could not be read | reports `--no-artifact` |
| `cancelled` | 20 hours or more | reports `--queue-limit` when no artifact arrived |
| `cancelled` | under 20 hours | reports from any markers it uploaded, and files nothing about the run itself: a manual dispatch superseded it, or someone stopped it |
| `cancelled` | could not be read | reports `--no-artifact`, with the query's error in the warning |

`--queue-limit` has its own title and a body that sends the reader
to the `l` runner pool rather than to the artifact steps, so a
starved night and a lost artifact do not dedup onto one thread. It
applies only when no artifact arrived; a run that did upload its
markers is reported from them as usual.

A young cancellation explains why the run ended, not a target that
had already failed before it: the upload is `if: always()`, so a
nightly superseded part way through its loop still brings its
markers, and they are filed. What it suppresses is the run-level
issue for the loop it cut short. A job killed by `timeout-minutes`
is young as well, and if GitHub reports that as `cancelled` the
truncation itself goes unfiled; telling it from a supersession
needs evidence the run's age does not carry
([#906](https://github.com/shakenfist/ryll/issues/906)).

Reading the age needs `actions: read`, which the report job grants
itself: job-level permissions replace the workflow's, which grant
only `contents: read`. `tools/test-report-fuzz-run.sh` checks the
grant is there, since its stub `gh` answers regardless of scope.

The threshold is `FUZZ_STARVED_HOURS`, 20 by default: comfortably
under the limit it stands in for, and far above the minutes a
superseding dispatch takes to arrive. A value that is not a
positive whole number falls back to 20 with a warning, rather than
to a failed comparison that would read every cancellation as young,
or to a zero that would read every one as starved. A dispatch that happens to
supersede a nightly in the twentieth hour files an issue about a
night that was genuinely starved, which is the right answer for the
wrong reason rather than a wrong one.

One thing this cannot reach. `always()` schedules the report job
after a cancellation but does not exempt it from one, so a
run-level cancellation may take the job with it before it files.
The queue-limit report for a cancelled run is therefore
best-effort.

## Build network isolation

Cargo runs a dependency's `build.rs` as ordinary code at compile
time, so a compromised crate can execute during a plain `cargo
build` — before any ryll code runs, and on every job that merely
compiles. To contain that, the Makefile splits the build in two:

- `make fetch` (`cargo fetch`) downloads every crate named in
  `Cargo.lock` but compiles nothing, so no build script runs. It
  and `make fuzz-fetch`, which does the same for the detached fuzz
  workspace, are the only build steps allowed network access.
- the targets that compile — `build`, `build-tokio-console`,
  `release`, `release-rdp`, `check-windows`, `test`, `test-crates`,
  `lint`, `package-check`, and `fuzz-build-%` and `fuzz-smoke-%`
  for the detached fuzz workspace — then run in
  the devcontainer with `--network none`, the cargo cache mounted
  read-only, and the checkout mounted read-only with only `target/`
  writable. A malicious build script cannot reach a C2 or exfiltrate
  secrets (its download call fails and the build aborts loudly), and
  it cannot poison the cache or rewrite the tree for the rest of the
  job.

The read-only checkout is not redundant with the read-only cache.
`CARGO_CACHE` defaults to `.cargo-cache` *inside* the checkout, so
with a writable `/workspace` a build script could rewrite
`/workspace/.cargo-cache/registry/src` — which cargo trusts once a
source is marked `.cargo-ok`, and which CI's cargo-cache action then
saves and carries forward through its prefix `restore-keys` — or
plant `core.fsmonitor` or `core.hooksPath` in `/workspace/.git/config`
and have it run on the host, with network, at the next `git` command
there: pre-commit's own `git diff`, or a developer's `git status`.
Measured on this tree: under the old mount a container could write
`.git/config`, `.cargo-cache/` and `ryll/src/main.rs`; under the new
one all three are refused and `target/` still is not.

That measurement is re-taken on every pull request by the `offline
mount contract` job, which runs `tools/check-offline-mount.sh`. The
script takes the flags from the Makefile (`make
print-DOCKER_RUN_OFFLINE`) rather than restating them, starts a
`debian:13` container with them, and fails unless every path above
gives the verdict stated here -- including that `target/` *is*
writable, which is the positive control: without it a mount that
refused everything would satisfy the rest and leave a build that
simply does not work. A probe whose verdict is missing is a failure
too, because a container that never started satisfies every "cannot
write" vacuously. It also runs `make target-dir` against a symlinked
`target` in a scratch directory, and against an ordinary one, so the
refusal below is known not to be a target that always fails.

What the job does not check is which targets use the mount: an edit
moving a compile target from `DOCKER_RUN_OFFLINE` back to
`DOCKER_RUN` leaves the mount flags correct and unused. The list of
offline targets above is still only prose.

What a build script can still write is `target/`, so treat `target/`
as being exactly as trustworthy as the code compiled into it.

The `target-dir` prerequisite creates `target/` on the host first,
because docker cannot create a mountpoint inside a read-only mount,
and refuses to proceed if `target` is a symlink: it is gitignored
only as a directory, so a branch could commit a `target` symlink and
mounting that writable would hand a build script whatever it points
at.

`lint-fix` is the one exception. `cargo fmt` and `clippy --fix`
rewrite sources, and clippy compiles the dependency tree to do it, so
its build scripts run with the whole checkout writable. It is
documented as trusted-code-only and CI never runs it.

This is the same reason docs.rs builds every crate offline, and is
what would have turned the 2026-08-20 `arrayref` / `proc-macro1`
build-script dropper (RUSTSEC-2026-0260 and RUSTSEC-2026-0265;
`append-only-vec` and `internment` went out from the same
compromised account, as RUSTSEC-2026-0262 and RUSTSEC-2026-0266)
into a loud build failure rather than a silent compromise.

One target still compiles with the network up, and the lane it
serves is real: `publish-crates` runs on every release. It runs
`cargo publish`, which builds each crate as part of its verify step
and genuinely needs the network to upload, so it cannot be
isolated.

The detached fuzz workspace (see
`shakenfist-spice-protocol/fuzz/Cargo.toml`'s `[workspace]` table)
used to be a second exception, because `make fetch` does not
populate it and the fuzz targets therefore resolved and downloaded
at compile time -- executing every `build.rs` in that tree
unisolated, on every merge-group entry. `make fuzz-fetch` now
populates it, and `fuzz-build-%` and `fuzz-smoke-%` run under
`DOCKER_RUN_OFFLINE` like everything else that compiles.

Two details that isolation needs, both in the Makefile:

- cargo-fuzz writes its build output to `fuzz/target` and its
  corpus and crash reproducers to `fuzz/corpus` and
  `fuzz/artifacts`, all inside the read-only mount. The build
  output is redirected to `target/fuzz` with `--target-dir`; the
  other two are mounted writable over the checkout the way
  `target/` is, by `FUZZ_MOUNTS`, because the nightly lane reads
  reproducers from those host paths and they cannot move. A
  `fuzz-dirs` prerequisite creates them and refuses a symlink, for
  the reason `target-dir` does.
- cargo-fuzz has no `--frozen` to pass through, so frozen is split
  in two: `fuzz-fetch` resolves with `--locked`, and
  `CARGO_NET_OFFLINE=true` makes a build that wants to resolve
  anything further fail by name rather than time out against a
  severed network.

`package-check` builds what `publish-crates` would, offline, so a
crate that cannot publish fails in pull request CI rather than
mid-release. It needs one writable directory the read-only cache
cannot give it: `cargo package --workspace` unpacks the workspace's
own packaged crates into `$CARGO_HOME/registry/src`, and when that is
read-only cargo fails with a misleading "no hash listed for
<crate>". `tools/package-check-verify.sh` therefore runs cargo
against a throwaway `CARGO_HOME` inside the container, with the
shared registry linked in read-only and only `registry/src` itself
writable.

(`fuzz-fetch`, `fuzz-fmt-check` and `fuzz-fmt` also run networked,
but they fetch or run `cargo fmt` and compile nothing. So do
`deb`, `rpm` and the `web-smoke` targets, which repackage or run
the binary `release` already produced. `rdp-smoke-image` builds the RDP smoke
lane's image from Debian packages with the network up, and
`rdp-smoke` then runs the binary `release-rdp` produced in it with
`--network none`.)

Outside the Makefile but under the same split: release's
`build-ryll-wheels` job runs `tools/build-ryll-wheel.sh`, which
builds ryll with maturin in an image derived from
`quay.io/pypa/manylinux_2_28_*` (`.devcontainer/wheel/Dockerfile`)
rather than the devcontainer. That image carries the toolchain and
maturin, so nothing needs downloading at compile time. The script
runs `cargo fetch --locked` in it with the network up, then the
`maturin build --frozen` with `--network none` and the cache
mounted read-only, as the invoking user. That matters most for the
wheel, because it is a shipped artifact: it is what `pip install
ryll` gets. No pull request CI builds it: release.yml builds it
on a tag, and manual-build.yml's opt-in `wheel-x86_64` and
`wheel-aarch64` platforms build it the same way on any branch, so
a change to the wheel build can be exercised before a release.

Because that job writes the cargo cache with the network up while
compiling, it saves it under its own `actions/cache` key prefix
(`publish-cargo-cache`) rather than the shared one. Otherwise a
networked, writable-cache compile could hand the next run's
isolated build the very cache the read-only mount exists to
protect — the mount stops poisoning within a job, not across them.
The fuzz lane shared that treatment (`fuzz-cargo-cache`) until its
targets were isolated; now that it only fetches with the network
up, as every lane does, it uses the shared prefix.

What the isolation does not buy: the checkout stays mounted
read-write, because the build has to write `target/`. A build
script running offline can therefore still modify the source tree,
`tools/*.sh` and the build output — the defence stops exfiltration
and cache poisoning, not tampering. That matters because networked
steps run afterwards in the same workspace (`make deb`, `make
rpm`, `make web-smoke`, and the release job's upload of
`target/release/ryll` as a shipped artifact), against a tree an
earlier build script could have touched.

The download cache lives in `.cargo-cache` and is persisted across
runs by an `actions/cache` step, keyed on `Cargo.lock`, inserted
after `actions/checkout` — whose default `clean: true` runs `git
clean -ffdx` and would otherwise delete the gitignored cache every
run. Point `CARGO_CACHE` at a path outside the checkout to
relocate it. (The cross-platform merge-tier jobs build with a
natively installed cargo rather than in the devcontainer and use
`Swatinem/rust-cache`; the `--network none` isolation applies only
to the containerised Linux builds.)

Severing the network namespace leaves the container with only
`lo`, which the WebRTC tests notice: the default UDP bind policy
excludes loopback, so on such a host it correctly resolves to
nothing and refuses to build a peer connection (see
`shakenfist-spice-webrtc/src/bind_addrs.rs`). Tests go through
`bind_addrs_for_tests`, `bind_policy_for_tests` and
`WebrtcBridgeConfig::for_tests` instead, which fall back to
binding loopback when the host offers nothing else — the peers
they connect are in the same process, so a loopback candidate
serves. The production default is deliberately left alone: a
server that quietly bound loopback would advertise candidates no
browser could reach, which is what `--web-media-addr 127.0.0.1`
exists to make a deliberate choice.

The trade-off to know about: under isolation those tests no
longer exercise binding a real interface address, which is the
failure a wrong bind address produces. Nothing in CI covers that
— it is what the browser session in the webrtc-rs 0.20 upgrade's
soak phase is for. The inversion is worth stating too: every CI
run of the WebRTC suite now takes the loopback fallback, so the
branch that picks a real interface address runs only on developer
machines.

## Supply-chain policy

The scanner jobs above enforce policy that lives in files at the
repository root, and changing that policy has rules the files
themselves do not state:

- **Ignoring a RustSec advisory** means adding its ID to the
  ignore list of each scanner that actually fails on it —
  `deny.toml` for `cargo deny`, `.cargo/audit.toml` for
  `cargo audit` — with an inline comment giving the rationale,
  and a section in the supply-chain follow-ups plan. The two
  lists are not mirrors. `cargo audit` fails only on
  vulnerabilities and warns about unmaintained and unsound
  crates; `cargo deny` also fails on unmaintained and unsound
  advisories, but only for direct dependencies (the
  `unmaintained` and `unsound` scopes in `deny.toml`). So
  confirm a scanner fails without the entry before adding it:
  an ignore that suppresses nothing implies a gate that does
  not exist, and `cargo deny` reports one in its own list as
  `advisory-not-detected`. Ignores are debt and should not
  accumulate silently.
- **Warnings become issues, not ignores.** The weekly
  `Supply chain` cron runs `rustsec/audit-check`, which reads
  `.cargo/audit.toml` too, and on a scheduled run it opens one
  issue for each vulnerability and each unmaintained or unsound
  warning whose ID no issue or pull request title names, open
  or closed (the action's search has no state filter). A
  warning that fails neither scanner therefore gets one
  tracking issue, filed once. Leave it to do that rather than
  adding an ignore to stop it. An advisory that `cargo deny`
  fails on but `cargo audit` only warns about gets both: an
  entry in `deny.toml` and a tracking issue.
- **Allowing a new licence** means adding a permissive SPDX
  identifier to `deny.toml`'s `licenses.allow` array. The
  `licenses.exceptions` array is for a narrower case: a single
  crate declaring a licence that is not on the general allowlist,
  scoped so the grant does not apply repository-wide. The
  `epaint_default_fonts` / `Ubuntu-font-1.0` entry is the
  canonical example.
- **Suppressing a gitleaks false positive** goes in
  `.gitleaksignore`, with a comment explaining the pattern and
  why it is safe. ryll runs the upstream gitleaks binary
  directly rather than `gitleaks-action`, which requires a paid
  licence for organisation repositories.
- **Holding a dependency back** goes in `renovate.json`, as a
  `packageRules` entry whose `description` states the reason and
  the condition that would release the hold. Two shapes are in
  use. An `allowedVersions` ceiling stops the upgrade being
  offered at all, and suits a hold with a known upper bound
  (`sha1`, `rand`). `dependencyDashboardApproval` instead lets
  renovate find the upgrade but leaves it on the dependency
  dashboard until someone ticks it, and suits a group that
  cannot be split and is only occasionally landable — the
  `ironrdp` group, where every crate has to move in step with
  `ironrdp-server` and an opened PR would otherwise sit red
  until upstream releases a matching one. The cost is that a
  dashboard-approval hold is silent: no pull request appears, so
  the pending upgrade is only visible on the dashboard issue.
