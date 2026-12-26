# Development: CI and GitHub automation

The GitHub Actions workflows, bot commands, self-hosted runners, the
merge queue, dependency updates and automated review. Part of
[development](/components/instar/development/).

## GitHub automation

This project uses Claude Code-powered GitHub automation for PR management.

### Bot commands

Comment on a PR with these commands (requires write access):

| Command | Description |
|---------|-------------|
| `@shakenfist-bot please re-review` | Request a fresh automated code review |
| `@shakenfist-bot please retest` | Re-run functional tests without pushing a new commit |
| `@shakenfist-bot please attempt to fix` | Attempt to fix failing tests |

### GitHub issues

The automated reviewer creates GitHub issues for actionable items (fix/document).
These issues are linked in the review comment with "Closes #N" syntax, so they're
automatically closed when the PR merges.

### Workflows

- **Automated Review**: same-repository PRs automatically receive code review
  after CI passes, and GitHub issues are created for actionable items
- **Test Fixing**: On-demand test failure resolution via PR comment

Pull requests from forks are not reviewed automatically. The reviewer runs
Claude Code with `--dangerously-skip-permissions` on a runner holding a token
with `pull-requests: write`, and the PR diff it reads is untrusted input, so a
prompt injection in a fork's diff could reach a write-capable token. Fork
contributions are reviewed by a human instead; asking a maintainer to push the
branch to this repository will get it the automated review as well.

The reviewer itself is not defined here. `automated_reviewer` in
`.github/workflows/functional-tests.yml` is a thin caller which names this
project's test jobs in its `needs:` list -- the "CI passed" gate -- and
delegates everything else to
`shakenfist/actions/.github/workflows/pr-auto-review.yml`, which is shared
across the Shaken Fist projects.

See `.github/workflows/` for implementation details.

### Linting the workflows' inline shell

A workflow's `run:` blocks are shell, and shellcheck cannot read YAML, so
the only thing that lints them is actionlint, which extracts each block
and hands it to shellcheck itself. Two properties have to hold for that
to mean anything, and `tools/ci/check-workflow-shell.sh` asserts both:

- **No shellcheck rule is suppressed for the workflows.**
  `.github/actionlint.yaml` can `ignore:` message patterns per path, and
  an ignored rule is not checked. The `Check no shellcheck rule is
  suppressed for the workflows` step in `check_paths` runs this half
  (`--config-only`), on docs-only pull requests too.
- **A working shellcheck is on PATH.** actionlint does not say when it
  cannot find one: it reports nothing and exits 0, so the hook is green
  whatever the workflows contain. The guard refuses a missing
  shellcheck, and refuses one that does not report SC2086 on a script
  with an unquoted expansion, so a stub of the right name cannot stand
  in for it. Only the `workflow-shell-lint` pre-commit hook runs this
  half, beside the actionlint that needs it -- this repository does not
  run `pre-commit run --all-files` in CI, and no CI job runs actionlint.

There is deliberately no allowlist: a construct that trips a rule is
rewritten (an array for a deliberate word split) or the guard is
amended in review. The lint covers the `run:` block itself, not shell
nested in a quoted `bash -c "..."` argument, which no tool in this
repository reads.

A third property is not asserted, and cannot be: which rules exist at
all depends on the shellcheck that happens to be installed. Debian
packages 0.10, which this page recommends; 0.12 added SC2337, and under
it three `run:` blocks that had always passed started reporting. So a
machine with an older shellcheck does not see every finding, and the
workflows are kept clean under both rather than under whichever one the
author has. When a newer shellcheck reports a block, fix the block: an
`.github/actionlint.yaml` entry would hide it from the machines that do
have the rule as well.

So: install shellcheck (`apt-get install shellcheck` on Debian) before
editing a workflow, or the lint on your edit is the one that passes
whatever you write. `tools/ci/test-check-workflow-shell.sh`, in
`ci-tooling`, breaks each property in turn and requires the guard to
notice.

### Capturing a Claude Code run's output

An automation that runs `claude -p` captures
`--output-format stream-json --verbose` and reads the resulting JSONL
with `tools/ci/claude-result.sh`, rather than `--output-format text`
or a plain `--output-format json`. Both of the alternatives were
measured, at CLI 2.1.238, and both lose output:

- **Plain `json` is written atomically at exit.** A run killed by a
  job timeout leaves zero bytes on *both* streams, so a failure that
  ran for hours reports nothing at all, and there is no live output in
  the CI log while it runs. The line-delimited stream can be piped
  through `tee`, so the log stays live and a killed run still leaves a
  usable partial file.
- **Turn exhaustion carries no text.** When `--max-turns` is hit --
  the dominant outcome for an unattended run -- `.result` is absent
  entirely, not null and not empty, `.errors` holds
  `["Reached maximum number of turns (N)"]`, and stderr is empty, so a
  fallback to stderr has nothing to fall back to. The assistant text
  reconstructed from the stream is a superset of what
  `--output-format text` prints, so a turn-exhausted attempt still
  reports what Claude actually said.

Two traps in reading the result line:

- **`.subtype` is not an error signal.** An unknown `--model` reports
  `"subtype": "success"` alongside `"is_error": true` and
  `"api_error_status": 404`. Gate on `.is_error` and the process exit
  status, never on `.subtype`.
- **`.modelUsage` is a map, and not always of one entry.** A subagent
  on a different model adds a key; a same-model subagent collapses
  into the existing one; it can also be `{}`. The helper takes the
  entry with the greatest `.outputTokens`, and reads the model id from
  `.canonicalModel` *inside* that value rather than from the map key,
  because the two differ -- for haiku the key carries a date suffix
  (`claude-haiku-4-5-20251001`) where `.canonicalModel` does not.

The `Co-Authored-By` trailer these automations commit therefore names
the model the CLI actually resolved to, derived per run. It emits the
canonical id verbatim -- `Claude claude-opus-5 (1M context)` -- and
deliberately does not prettify it to the `Claude Opus 5` form that
human commits here use. Prettifying needs either a lookup table, which
is the same staleness the derivation exists to remove, or a mechanical
de-slugging that mangles a dated id. Three automations once carried
three *different* hardcoded model names, two of them stale, which is
what the derivation replaced; only the automations use this path, so
human-authored commits are unaffected. A run whose stream cannot be
parsed falls back to an unqualified
`Co-Authored-By: Claude <noreply@anthropic.com>` rather than guessing.

### An artifact from a workspace that outlives the job

A self-hosted runner keeps its workspace between jobs. `test-drift-fix.yml`
checks out with `path: instar` and writes its outputs beside that
checkout, at the workspace root, so actions/checkout's own clean does
not reach them: every file the run's `Upload artifacts` step collects
is still there when the next job starts on that runner.

That upload runs with `if: always()`, and most of the steps that write
those files do not -- they gate on
`steps.claude_fix.outputs.claude_available`, which is set only when the
Claude step actually ran. A run that found nothing to fix therefore
uploads the *previous* run's logs under its own artifact name. Nothing
reads them as this run's output, so the only reader misled is a person
opening the artifact, which is the worst kind of wrong log: a real one,
of a different run.

`claude-logs/` is worse again. The transcripts are copied *into* it,
not written over it, so a run on a runner that has done this before
uploads its predecessors' transcripts beside its own whether or not its
own Claude step ran.

The workflow's first step removes each path the artifact collects, and
`tools/ci/check-artifact-cleanup.py` asserts that the two lists still
agree, in pre-commit and in the `ci-tooling` job. Two lists that have
to match is a rule nothing enforces on its own: the cleanup originally
covered `claude-stream.jsonl` and `claude-stderr.txt`, and when the
gzip step arrived the artifact began naming `claude-stream.jsonl.gz`,
which the cleanup did not remove. So the contaminated path returned
through a change that looked purely additive, which is what the guard
is there to catch.

Two runners carry the `claude-code` label, and each is its own VM with
its own workspace. A runner also takes one job at a time. So two of
these workflows cannot share a workspace concurrently, and a shared
concurrency group would not help: the contamination arrives in
sequence, from the last job this runner ran, not from a sibling
running beside it.

### Self-hosted runners and Docker

Almost every job in this repository runs on the self-hosted runner pool
(`[self-hosted, debian-13, ...]`), and those runners do **not** ship
Docker. Since instar is built and tested inside the devcontainer image,
any job that runs `docker`, `make instar`, `make test-rust`, `make lint`
or any other container-backed Makefile target must install it first. Do
not paste an apt block into the workflow -- call the shared installer,
after the checkout step that puts it on disk:

```yaml
    env:
      DOCKER_BUILDKIT: 1

    steps:
      - name: Checkout
        uses: actions/checkout@v7

      - name: Install Docker
        run: tools/ci/install-docker.sh
```

Anything else the job needs from the same apt run is passed as an
argument, which saves a second `apt-get update`:
`tools/ci/install-docker.sh qemu-utils`.

Omitting the step does not fail at job start -- it fails part way through
with `docker: command not found`, whenever the first container command is
reached.

The installer exists because the apt block it replaced was pasted into
fourteen steps across six workflows, and the paste is what broke when the
fleet moved to `debian-13`. On bookworm, `docker.io` shipped one package
that was client, daemon and builder; on trixie it is the daemon only, and
the other two live in separate `docker-cli` and `docker-buildx` packages
that `docker.io` merely *Recommends* -- which the runners do not install.
Each omission has its own failure, and both arrive seconds after a step
named "Install Docker" reported success:

- Without `docker-cli` there is no `/usr/bin/docker` at all, and four
  jobs failed with `docker: not found`.
- Without `docker-buildx` the client is present but cannot build. Every
  job here sets `DOCKER_BUILDKIT: 1`, and the docker 26 client
  implements `docker build` under BuildKit by delegating to the buildx
  plugin, so the build refuses to run -- "BuildKit is enabled but the
  buildx component is missing or broken" -- rather than falling back to
  the legacy builder.

Neither package exists before trixie, so the installer requires a
`debian-13` runner.

The one exception is `mermaid-lint.yml`, which runs on
`[self-hosted, vm, debian-13-docker, s]`. That is the fleet image that
ships `docker.io`, so it needs no install step -- but the label has to be
listed in `.github/actionlint.yaml` or actionlint rejects the workflow.

### Fork pull requests

**A pull request from a fork runs no `pull_request` job until a
maintainer releases it.** That is the boundary, and it is one setting
rather than a property of the workflows: this repository's Actions
contributor-approval policy is `all_external_contributors`, not the
default that covers first-time contributors only. Two `pull_request` jobs
also carry a guard of their own, for reasons the gate does not remove:
[`codeql-analysis.yml`](https://github.com/shakenfist/instar/blob/develop/.github/workflows/codeql-analysis.yml)
because a fork's read-only token cannot upload SARIF, and a red check
teaches contributors to ignore red checks; and
[`mermaid-lint.yml`](https://github.com/shakenfist/instar/blob/develop/.github/workflows/mermaid-lint.yml)
as defence in depth for a lane a pull request can itself edit. Do not
delete either as redundant. `automated_reviewer`'s fork restriction is a
third, but it lives in the shared reusable workflow rather than here.

The gate is what makes the runner pool above safe to point at a
contributor's code. Almost every job here runs on the self-hosted pool,
those runners hold credentials that reach the rest of the fleet, and a
job that runs `make instar` runs a build script out of the checkout. A
guard on every job would be the other way to arrange this, and would
cost every fork pull request its CI signal; the gate costs a maintainer
an explicit decision per run instead.

Three things about what the gate does and does not do, each of which
has been got wrong here before:

- **The runs are created, and wait.** They are not suppressed. Each
  `pull_request` run appears within seconds and attempt 1 ends
  `action_required`. Anything reading a run's status alone -- a
  dashboard, a script -- sees completed runs on a pull request where
  nothing executed. Release them with "Approve and run workflows" on
  the checks tab.
- **Approval is per run, not per contributor.** A contributor approved
  on one commit does not inherit that approval for the next push, which
  is the difference between this policy and the default.
- **It holds `pull_request` only.** `pull_request_target`,
  `issue_comment` and `workflow_run` are outside it. This repository
  declares no `pull_request_target` workflow, and a job added under it
  would need a fork guard of its own, or to read the head as data and
  never check it out. It does declare three `issue_comment` workflows,
  `pr-re-review.yml`, `pr-retest.yml` and `pr-fix-tests.yml`, which run
  on the base ref with write scopes; `shakenfist/actions/pr-bot-trigger`
  refusing fork pull requests and unauthorised commenters is what
  stands in for the gate there. `pr-re-review.yml` and `pr-retest.yml`
  also gate their work job on `needs.<trigger>.outputs.same_repo` in the
  file, deliberately repeating what `pr-bot-trigger` already folded into
  `authorized`, so that a regression in the shared action cannot widen
  what runs. Do not delete those as redundant either.

The setting itself is not in any file here. It is read with

```bash
gh api repos/shakenfist/instar/actions/permissions/fork-pr-contributor-approval
```

which answers `{"approval_policy": "all_external_contributors"}` and
needs a credential with administrative access -- `GITHUB_TOKEN` cannot
be granted it, so no workflow can check this. `.github/fork-posture.json`
declares the posture in the form the fleet's `fork-guards` consistency
audit reads, and points back at this section; that file is a statement
of what the setting is, and nothing in the repository can prove it, so
the two are kept in step by whoever changes either.

**What approving a run starts is listed in
`.github/fork-exposure.json`.** It has one entry per self-hosted job a
fork's pull request can reach, keyed `<workflow file>:<job id>`, giving
an `exposure` level (`RUNS_PR_CODE`, `READS_PR_CODE`, `NO_CHECKOUT`,
`ELSEWHERE` or `UNREACHABLE`) and a `reason` saying what the job runs
from the checkout. `ELSEWHERE` is a job whose runner and guards come
from a reusable workflow in another repository (`automated_reviewer`),
and `UNREACHABLE` a self-hosted job no fork `pull_request` event can
start; no job is currently the second. Nearly every lane is `RUNS_PR_CODE`, because nearly
every lane runs `make instar` or a script from `tools/`, and that is
what a maintainer is agreeing to by approving the run. A new
self-hosted `pull_request` job needs an entry, or the fleet's
`fork-inventory` consistency audit fails. A changed job needs its entry
re-read, because the audit checks only that each entry exists and is
well formed, not that it is true.

### apt and its locks

A runner can still be running its own apt job (`apt-daily`, or an
unattended upgrade) when a job's first step arrives, and by default
`apt-get` does not wait for a held lock -- it fails at once. That failed
`integration-convert-vhd` on a PR that never touched it, with `Could
not get lock /var/lib/dpkg/lock-frontend`.

So every host-side `apt-get` in CI goes through `tools/ci/apt-get.sh`,
and so should any new one -- in a workflow step and in an installer
script alike:

```yaml
      - name: Install gitleaks
        run: |
          tools/ci/apt-get.sh update
          tools/ci/apt-get.sh install -y gitleaks
```

Passing `-o DPkg::Lock::Timeout=300` yourself is not the same thing.
Measured against apt 3.0.3, the version on the `debian-13` runners, that
option makes apt wait for the dpkg frontend lock and nothing else: the
lists lock that `update` takes and the archives lock that `install`
takes to download both still fail at once, and those are the two locks
`apt-daily` itself holds. The wrapper passes the option and also retries
any command that failed on a held lock, inside one five-minute deadline
-- far longer than the competing job takes, and short enough that a
genuinely wedged apt still fails the step. `tools/ci/test-apt-get.sh`
checks the retry logic against a fake `apt-get`.

`apt-get` run inside a fresh container needs none of *this*: nothing
else in the container is running apt, so no lock is contended. It needs
the other half of the same wrapper, because the mirrors it resolves
against are the same mirrors -- see the next section.

### Distro mirrors, apt and dnf

The container legs have the mirror-image problem, and it is not about
locks. Installing a package resolves its dependencies against the
distro's repositories -- a local `.rpm` included, since its `Requires`
have to come from somewhere -- so those legs depend on a third party's
metadata being self-consistent at the moment they run. A point release's
repodata rotation breaks that: a `repomd.xml` served from a stale mirror
or edge cache names `primary` and `filelists` files the mirrors have
already deleted, every mirror answers 404, and dnf stops before it has
looked at the package at all:

```
  - Status code: 404 for https://.../9.9/AppStream/x86_64/os/repodata/
      8dad4ae7...-primary.xml.gz
Error: Failed to download metadata for repo 'appstream': ... Cannot
download, all mirrors were already tried without success
```

Nothing in this repository is wrong when that happens, and it is
expensive to be told so: the matrix legs are the last to run, so a 404
in one of them can cost most of a day of queue wait before the ejected
pull request can go back.

So every dnf that resolves against a distro repository goes through
`tools/ci/dnf.sh`, which retries that failure with a `clean metadata` in
between -- so the retry cannot be answered from the copy that just
failed -- inside one five-minute deadline. The deadline is checked
between attempts, so it bounds when the last retry starts rather than
when the wrapper returns: an attempt against wedged mirrors is not cut
short, and can run past it. Any other failure, an unknown package or an
unsatisfied dependency, is returned at once: that is an answer about the
package, and retrying it would only make a clear failure slow.
`tools/ci/test-dnf.sh` checks all of that against a fake dnf, including
that the wrapper adds nothing to the arguments it is given -- and fails
on any dnf in `tools/` or the workflows that does not go through the
wrapper, unless its line ends in `# direct dnf: <reason>`.

A rotation deletes packages as well as repodata, and a deleted package
is retried too -- but not on the mirror line. librepo reports running
out of mirrors as "all mirrors were already tried", which is how a
metadata failure ends, while a payload that has spent its allowance of
mirror failures ends in the bare transfer error (`Status code: 404 for
...`), naming no mirrors. So the wrapper also matches the wordings dnf
wraps a failed payload in: `Error downloading packages:` from dnf4 and
`Failed to download packages` from dnf5. That is deliberately broad --
a repository with `skip_if_unavailable` turns an unreachable mirror into
a warning and carries on, so an unrelated failure in the same run can
carry a matching line and be retried for the whole deadline. One wasted
deadline on a failure that would have failed anyway is the cheaper
mistake; `tools/ci/test-dnf.sh` pins that trade rather than leaving it
to a comment.

Two things follow for callers. The wrapper merges dnf's stderr into its
stdout, because that is what it matches on, so a caller that captures
the wrapper's stdout captures dnf's diagnostics with it -- group an
`||` chain before redirecting it (`{ a || b; } >/dev/null 2>&1`), since
a redirection on a list binds to its last command alone. And where a
fallback arm exists at all, give it a short `DNF_RETRY_TIMEOUT` so that
the waiting is paid once per install rather than once per arm.

apt fails the same way and for the same reason -- a mirror part way
through publishing answers `Hash Sum mismatch` while its indices
disagree with what `InRelease` signs, or 404s a payload that index still
names -- so `tools/ci/apt-get.sh` retries those wordings too, on the
same five-minute deadline it uses for locks. Every `apt-get` in
`tools/` and the workflows goes through the wrapper, including the deb
arms of the container legs (`tools/test-package-functional.sh`,
`tools/test-package-install.sh`, `tools/probe-qemu-versions.sh` and the
deb branch of `tools/validate-published-release.sh`). `tools/ci/test-apt-get.sh`
fails on any that does not, unless its line ends in
`# direct apt-get: <reason>`, exactly as `tools/ci/test-dnf.sh` does for
dnf (#955).

What the wrapper does between attempts depends on the subcommand, which
is why it has to come first. An `update` is retried as it stands, with
the partial downloads discarded so a half-fetched index cannot be
reused; anything else is retried after an `update`, because a payload
the mirror has rotated away stays missing for as long as the local
index names it. That recovery update is best-effort: a retry against a
stale index is no worse than no retry at all. Inside a container, set
`APT_GET=apt-get` -- the wrapper defaults to `sudo apt-get`, and no
distro image carries sudo.

It has four callers:

- `tools/test-package-install.sh` and `tools/probe-qemu-versions.sh` run
  dnf inside a container, where the wrapper has to be mounted to be
  callable; that is what `-v "$REPO_ROOT/tools/ci/dnf.sh:/dnf.sh:ro"`
  is for.
- `tools/test-package-functional.sh` already mounts the repository at
  `/workspace` and calls it from there. dnf loads every enabled
  repository's metadata on its first transaction, so later calls reuse
  that, but they still download packages from the mirrors, which a
  rotation deletes too. So every dnf in the leg goes through the
  wrapper, the best-effort installs ending in `|| true` included: losing
  the newer interpreters to a 404 fails the leg later at the Python
  check, with a message that hides the mirror, and losing
  `qemu-storage-daemon` skips the bitmap oracle tests without a word.
- `tools/validate-published-release.sh`, the manual release check, finds
  the wrapper relative to itself, so it only has it when run from a
  clone. "From a clone" means the script's own resolved directory is
  the enclosing tree's `tools/`, not merely that something exists at
  `tools/ci/dnf.sh`: a lone copy run from `/tmp/foo/` would otherwise
  resolve the probe to `/tmp/tools/ci/dnf.sh` and run whatever a local
  user had left there with `sudo` already primed. The check compares
  `realpath`-derived names rather than inodes, because `test -ef`
  follows a symlink planted at `/tmp/tools/validate-published-release.sh`
  back to the real file and passes. A lone copy falls back to plain dnf
  and prints a note saying so, because there a mirror mid-rotation looks
  like a broken artifact.

The wrapper needs bash, `mktemp`, `tee` and `grep` wherever it runs,
which every image in the matrix has.

The deb arms of the same container legs carry the same third-party risk
-- a Debian or Ubuntu mirror caught mid-push fails with `Hash Sum
mismatch`, or a 404 for a `Packages` file its `InRelease` still names --
and still call `apt-get` directly. That is deliberate for now, to keep
this wrapper about dnf, and is tracked in
[#955](https://github.com/shakenfist/instar/issues/955).

### Self-hosted runners and the GitHub CLI

The same applies to `gh`: the `[self-hosted, debian-13, ...]` runners do
not ship it either, so any job that files an issue, opens a PR or
otherwise calls the GitHub CLI must install it first. Do not paste an
apt block into the workflow -- call the shared installer, which is a
no-op when `gh` is already present:

```yaml
      - name: Install GitHub CLI on host
        run: tools/ci/install-gh-cli.sh
```

The `[self-hosted, claude-code]` and `[self-hosted, static]` runners do
have `gh` preinstalled, which is why the Claude Code workflows and the
comment-triggered bot workflows call it directly. The `static` case is
load-bearing rather than incidental: `shakenfist/actions`'
`pr-bot-trigger` composite action -- the first step of every
`@shakenfist-bot please ...` workflow across the fleet -- is built
entirely on `gh api` and `gh pr comment`, so if those runners lacked
`gh` no bot trigger anywhere would work. Instar's own
`pr-address-comments.yml` run 24368074053 (2026-04-13) has that step
passing on a `static` runner.

So the rule is per runner label, not per workflow: add the installer
step on `debian-13` (and any new pool that turns out to lack `gh`), and
leave the `claude-code` and `static` jobs alone.

This one bites late rather than early. The `gh` call is usually the last
thing a job does -- open the PR, file the issue -- so the job burns its
full runtime, succeeds at the real work, and then dies on
`gh: command not found`. That is exactly what happened to
`rust-nightly-bump` on 2026-08-24: it validated `nightly-2026-08-24`,
committed it and pushed the branch, then failed the run without opening
the PR. Worse, an `if: failure()` error-reporting step that calls `gh`
silently swallows the report of the original failure when `gh` is
missing.

### Merge queue and the `develop` ruleset

`develop` is gated by a repository **ruleset** named "Develop branch"
(not classic branch protection — the whole Shaken Fist fleet uses
rulesets). It requires merges to go through GitHub's merge queue, which
is what runs the seven-distro package matrix; see
[running the tests](/components/instar/testing/running/) for what runs on a pull request versus in the
queue.

The configuration is recorded here so it can be recreated if the
repository ever is. It mirrors `shakenfist/shakenfist`'s ruleset of the
same name:

| Setting | Value |
|---------|-------|
| Ruleset | "Develop branch", id `20783686` (created 2026-08-12) |
| Target | `refs/heads/develop` |
| Enforcement | active |
| Bypass | team `shakenfist/sf-can-skip-merge-queue`, mode `always` |
| Rules | `deletion`, `non_fast_forward`, `merge_queue`, `pull_request`, `required_status_checks` |
| Required checks | `Can enqueue` and `Can merge` (GitHub Actions, integration 15368) |
| Queue grouping | `ALLGREEN`, `max_entries_to_build: 1`, `max_entries_to_merge: 5` |
| Queue merge method | `MERGE`, min 1 entry, 5 minute wait |
| Check timeout | 360 minutes |
| Required approvals | 0 (`dismiss_stale_reviews_on_push: true`) |

**`Can merge` was added second, and the gap between the two was not
theoretical.** `Can merge` only runs on `merge_group` events, so until
a real merge group had executed GitHub had never seen that check
context — and requiring a context that has never reported blocks every
merge, on a branch that had no protection to fall back to. The ruleset
therefore shipped on 2026-08-12 requiring `Can enqueue` alone, and
`Can merge` was added on 2026-08-15 once the queue had made the context
exist.

In between, two PRs merged through the queue **without the matrix
gating them**, because a job that is *skipped* reports success while a
job that never runs reports nothing at all. `Can enqueue` carries an
`if` test that excludes `merge_group`, so inside a merge group it skips,
reports success, and satisfies the only required check. Both merges
followed the same clock: `Can enqueue` skipped, and GitHub merged the
entry thirty one seconds later with the seven-distro matrix still
running. #496's matrix then took until 14:10Z to finish, and was green.
#493's was not — Rocky 9 went red seventeen minutes after that PR had
already merged, Ubuntu 22.04 and Debian 12 followed, and the `Can
merge` aggregate reported `failure` seventy five minutes post-merge.
The regression it was reporting (the release image's glibc floor) sat
on `develop` until #496 fixed it.

If you are recreating this repository, add both contexts up front only
if you can also arrange for a merge group to have run; otherwise
reproduce the two-step order above. To add a required context to a live
ruleset, transform the exported object rather than PUTting the `GET`
response back unchanged — the response carries fields that are not part
of the update schema (`id`, `_links`, and `"parameters": null` on the
rules that take no parameters):

```bash
gh api repos/shakenfist/instar/rulesets/20783686 | jq '{
  name, target, enforcement, conditions,
  bypass_actors: [.bypass_actors[] | {actor_id, actor_type, bypass_mode}],
  rules: [.rules[]
    | if .type == "required_status_checks"
      then .parameters.required_status_checks
             += [{context: "Can merge", integration_id: 15368}]
      else . end
    | if .parameters == null then {type: .type} else . end]}' > ruleset.json
gh api -X PUT repos/shakenfist/instar/rulesets/20783686 --input ruleset.json
```

Read it back and diff it against the intent afterwards; dropping
`bypass_actors` from the payload silently removes the bypass.

Two other settings deserve explanation:

- **`max_entries_to_build: 1`** bounds the cost of the matrix. Only one
  merge group builds at a time, so the seven-wide fan-out is seven
  on-demand runners for one PR, not seven per queued PR.
- **The required checks are the two aggregate jobs, never the individual
  matrix entries.** Entry names change whenever the distro list does,
  and a required check whose name no longer exists blocks every merge
  permanently. `can_enqueue` aggregates the pull-request jobs;
  `can_merge` aggregates the merge-queue jobs. Both use `always()` plus
  an event test so they always report, because a required check that
  never reports leaves the queue waiting forever.

To inspect or recreate it:

```bash
gh api repos/shakenfist/instar/rulesets --jq '.[] | "\(.id) \(.name) \(.enforcement)"'
gh api repos/shakenfist/instar/rulesets/<id>
```

`.github/exported-config/` carries the nightly export of the live
ruleset state, which is the machine-readable companion to the table
above; the export proposes its updates as pull requests rather than
committing directly.

### Differential fuzzing

On-demand differential fuzzing compares instar against qemu-img on randomly
generated images to find behavioral divergences:

```bash
# Run locally (requires instar binary and qemu-img)
python3 scripts/differential-fuzz.py \
    --instar src/target/release/instar \
    --iterations 100 \
    --seed 42

# Trigger via GitHub Actions (workflow_dispatch)
gh workflow run differential-fuzz.yml \
    -f iterations=1000 \
    -f seed=42
```

The fuzzer generates random images (varying format, size, cluster size,
compression, data patterns), runs chains of operations (info, check, convert)
against both tools, and reports divergences with full reproduction details.

When libyal tools are available (`vmdkinfo`, `vhdiinfo`, `qcowinfo`), the
fuzzer also cross-checks instar output against these independent forensic-grade
parsers. This provides a third opinion for QCOW2 (alongside qemu-img) and
fills the gap for VMDK/VHD/VHDX where qemu-img check is unavailable.

See `scripts/differential-fuzz.py` for implementation details.

### Coverage-guided fuzzing

Coverage-guided fuzzing uses `cargo-fuzz` (libFuzzer) to exercise the
parser crates directly without the VMM/KVM stack:

```bash
# Inside the instar-build container:
cd src/fuzz
cargo fuzz run fuzz_qcow2_header -- -max_total_time=60
```

50 fuzz targets cover all parser crates (QCOW2, VMDK, VHD, VHDX,
VDI, Parallels, QCOW1, DMG, RAW, LUKS) including header parsing,
L1/L2 lookup, refcount traversal, and decompression, plus the
create / resize / rebase / commit planners, the qcow2 check-repair
planners (`fuzz_check_repair`), the map extent walkers, the
snapshot table parser (`fuzz_snapshot_parse`), the snapshot
refcount mutators (`fuzz_snapshot_refcount`), the dd window math
(`fuzz_dd_window`), CHS geometry rounding
(`fuzz_chs_rounded_size`), windowed read primitives
(`fuzz_dd_read`), the multi-extent VMDK descriptor parser
(`fuzz_vmdk_extents`) and the split VMDK emitter that round-trips
against it (`fuzz_vmdk_split_plan`), and the qcow2-write planner
(`fuzz_qcow2_write`, which drives the write/copy-on-write planner
through the crate's `sim` harness asserting the `max_rc < 3` COW
invariant oracle, and `fuzz_qcow2_write_growth`). Seed the corpus
from `instar-testdata`:

```bash
python3 scripts/extract-fuzz-corpus.py --testdata /path/to/instar-testdata
```

A whole-image seed above `MAX_SEED_SIZE` (4 MiB) is refused, which
matters for the fixtures curated to be hostile input: a manifest
fixture a few kilobytes over the cap used to be absent from every
untruncated target while the manifest, the documentation and the
nightly run all looked healthy. The run now names those fixtures,
nearest the cap first, in two groups -- the ones a compact-seed
builder reshaped, which are in a target in the shape it consumes,
and the ones in no target at all, which is the gap worth acting on.
The fix for one of those is a compact seed in the shape the target
reads (`extract_snapshot_parse_seed` and `extract_vhd_parent_seed`
are the examples), not a larger cap: most of what the report names
is hundreds of megabytes, and a corpus of those slows every job
that reads it.

The CI workflow runs nightly at 04:00 UTC. Crashes are minimized and
filed as GitHub Issues with the `security-audit` label immediately.
See `src/fuzz/` for target implementations.

### Review-only pull requests

A review session's pull request changes `REVIEWS.md` and the weAudit
files under `.vscode/`, and nothing a build reads. Three classes of
check, three answers, which is the fleet convention and is argued in
[code review
tracking](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md):

- The code-shaped and expensive jobs skip. `check_paths`'s `code`
  filter in `functional-tests.yml` excludes the two weAudit paths
  (`REVIEWS.md` falls under its existing `!**/*.md`), so `ci-tooling`,
  `build-and-test`, the integration jobs and the package matrix all
  skip; `Can enqueue` and `Can merge` count a skipped dependency as
  success, so the pull request is still mergeable.
  `codeql-analysis.yml` skips them with a trigger-level `paths-ignore`,
  which it can because `Analyze` is not a required check here.
- The content scanners do not skip. gitleaks in `supply-chain.yml`
  reads the whole tree and gets no filter of any kind: review notes
  are prose, and prose is where a secret or a smuggled Unicode
  character would land. `mermaid-lint.yml` drops `REVIEWS.md` alone,
  since it has no diagrams, and still renders every other markdown
  file.
- The whole-tree checks skip, but on a filter of their own. The source
  size ratchet measures the tree against
  `tools/source-size-baseline` and `tools/comment-block-baseline`
  rather than reading the diff, so the `code` output is the wrong gate
  for it: that output also drops `docs/**`, and a source file under
  `docs/` does move the ratchet. It is gated on `check_paths`'s second
  filter key, `non_review`, which excludes the review paths and
  nothing else. Without that, a review-only pull request inherits
  whatever overrun is already on `develop` -- a failure the review
  session did not cause and cannot fix on its branch.

`.vscode/review-scope.toml` is deliberately in none of the
pull-request filters but CodeQL's. It decides which files are reviewed
at all, so a pull request narrowing it gets the full gate and the
automated reviewer like any other change; CodeQL skips it because
CodeQL does not analyse it. Such a pull request happens a few times a
year and paying for a full run is the point.

Adding a workflow with a `pull_request` trigger means deciding which
of the three classes it falls in. The `review-tracking-adoption` skill
in shakenfist/development carries the verification procedure; it is a
judgment call rather than a deterministic audit, because which
mechanism a workflow needs depends on whether it backs a required
status check.

## Dependency updates

No workflow here runs Renovate. It runs centrally, from
`shakenfist/development`'s fleet runner, over every repository in the
organisation, and `renovate.json` extends that repository's
`renovate-fleet` preset. The preset holds the policy shared across the
fleet: the schedule (Saturdays, Sydney time, with majors and the
grouped "CI tooling" pull request on the first of the month), the
3-day `minimumReleaseAge`, automerge off, the pre-commit manager, SHA
pins for third-party actions, the dependency dashboard and the
assignee. [The Renovate audit](https://github.com/shakenfist/development/blob/main/docs/audits/renovate.md)
describes the runner, its cadence and the preset's contents.

`renovate.json` keeps only what is instar's own: the bullseye freeze on
the release image's base (see [Do not bump the release image's
base](/components/instar/development/building/#do-not-bump-the-release-images-base)), the crate groups, and the `customManagers` entry for the cargo
tool pins, which `tools/ci/check-devcontainer-pins.sh` cross-checks
against both Dockerfiles. Local `packageRules` are applied after the
preset's, so they win where the two overlap.

Do not add a `.github/workflows/renovate.yml` back: two Renovate
instances over one repository race on branch creation. If updates seem
to have stopped, the dependency dashboard issue shows when Renovate
last saw this repository, and the fleet runner's run history in
`shakenfist/development` shows why.

## How automated review works

The review job lives in the shared workflow
`shakenfist/actions/.github/workflows/pr-auto-review.yml`, not in this
repository. `automated_reviewer` in `functional-tests.yml` is only the caller:
its `needs:` list names this project's test jobs, which is what gates the
review on CI passing. The runner, the timeout, the bot-commit check and the
fork restriction all live in the shared workflow.

Reviews run on same-repository pull requests only. The reviewer runs Claude
Code with `--dangerously-skip-permissions` while holding a token with
`pull-requests: write` and `issues: write`, and the PR diff is untrusted
input, so a fork PR is skipped rather than reviewed. Fork PRs get a skipped
job, not a failing one.

The automated reviewer outputs structured JSON. The shared workflow validates
it, creates GitHub issues for actionable items (action=fix or action=document),
and posts a human-readable rendering as a PR comment with the raw JSON embedded
in a collapsed `<details>` section. The schema and the renderer live in
`shakenfist/actions` alongside the reviewer.

The review comment includes links to the created issues with "Closes #N" syntax,
so issues are automatically closed when the PR merges.

Each review item has an `action` field:
- `fix` - Must be fixed before merging (creates an issue)
- `document` - Documentation should be added (creates an issue)
- `consider` - Optional improvement (reviewer suggestion)
- `none` - Informational observation only

## Workflow Files

- `.github/workflows/functional-tests.yml` - Main CI, and the caller for the
  shared automated review workflow
  (`shakenfist/actions/.github/workflows/pr-auto-review.yml`)
- `.github/workflows/release.yml` - Release workflow, on a `v*` tag: the CI gate, the version check, the build, then Sigstore-signed tags and GitHub Releases with pre-compiled binaries (see [Releases](/components/instar/development/releases/))
- `.github/workflows/pr-re-review.yml` - Manual re-review trigger
- `.github/workflows/pr-retest.yml` - Manual retest trigger via bot command
- `.github/workflows/pr-fix-tests.yml` - Test failure fixing
- `.github/workflows/test-drift-fix.yml` - Scheduled/on-demand test maintenance
- `.github/workflows/differential-fuzz.yml` - On-demand differential fuzzing (instar vs qemu-img + libyal)
- `.github/workflows/coverage-fuzz.yml` - Coverage-guided fuzzing of parser crates (nightly + PR)
- `.github/workflows/nightly-matrix.yml` - The nightly half of the distro matrix: the six heavy VHD conversion tests on all seven distros, plus a full-suite leg that measures `tests/stestr-timing.txt` and a separate job, holding the only write scopes in the workflow and running no tests, that publishes the refresh. Files an issue when a leg fails, when the refresh fails, and when there was no measurement to refresh from (see "The nightly matrix's timing refresh and failure reporting" in `docs/testing/running.md`)
- `.github/workflows/rust-nightly-bump.yml` - Weekly devcontainer Rust nightly pin bump (see [Toolchain pinning](/components/instar/development/building/#toolchain-pinning))
- `.github/workflows/codeql-analysis.yml` - CodeQL static analysis (push/PR to develop, plus weekly cron)
- `.github/workflows/supply-chain.yml` - gitleaks secret scanning on debian-13 (PR/push, plus weekly cron)
- `.github/workflows/agent-context.yml` - skillsaw lint of `AGENTS.md`, `CLAUDE.md` and `.claude/`, by running the pre-commit hook (PR and push to develop, both path-filtered)
- `.github/workflows/lint.yml` - rustfmt and clippy in the containerised toolchain (PR, path-filtered to the Rust tree)
- `.github/workflows/export-repo-config.yml` - nightly export of this repository's GitHub settings for the fleet configuration audit
- `.github/workflows/prune-reviews.yml` - on `develop` only (push, daily cron and dispatch): prunes whole-file review marks the pushed change made stale, imports reviews of byte-identical files from shakenfist/development, and lands both as one shakenfist-bot commit (see [Review tracking](/components/instar/development/conventions/#review-tracking))
- `.github/workflows/mermaid-lint.yml` - renders every mermaid diagram in the repository's markdown and fails on any that does not parse, by calling the shared `shakenfist/actions/mermaid-lint@main` composite action over this checkout (PR, push to develop, and workflow_dispatch; path-filtered to markdown)

The self-hosted runners have no Docker preinstalled, so any job touching
`docker` or a container-backed Makefile target needs an "Install Docker"
step -- see
[Self-hosted runners and Docker](#self-hosted-runners-and-docker).

The `debian-13` runners have no `gh` preinstalled either, so any job on
those that calls the GitHub CLI needs a `tools/ci/install-gh-cli.sh`
step -- see
[Self-hosted runners and the GitHub CLI](#self-hosted-runners-and-the-github-cli).
