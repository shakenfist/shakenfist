# Development

How to set up, test, and release occystrap.

## Install for development

```
pip install -e ".[test]"
```

## Pre-commit hooks

This project uses pre-commit hooks to validate code before commits. Install them
with:

```
pip install pre-commit
pre-commit install
```

The hooks run:

- `skillsaw` - Lints the agent context (`AGENTS.md` and the skills) for
  malformed frontmatter, smuggled unicode and pasted secrets
- `actionlint` - GitHub Actions workflow validation
- `shellcheck` - Shell script linting
- `source-size-ratchet` - Stops a source file that is already over
  1,500 lines from growing more than 5% past its baseline entry, and a
  run of comment lines over 15 from growing at all, without a reviewed
  baseline edit (see below)
- `check-log-levels` - Enforces max LOG.info() calls per file
- `tox -eflake8` - Python code style checks
- `tox -epy3` - Unit tests

To run the hooks manually:

```
pre-commit run --all-files
```

## Source size ratchet

`tools/source-size-ratchet.py` lists every tracked source file longer
than 1,500 lines in `tools/source-size-baseline`. An entry is a floor
with 5% headroom (truncated) above it: growth inside that needs no edit
and prints a note, while growth past it, or a new file crossing the
threshold with no entry, fails. It never asks for a file to be split: a
listed file may stay as long as it is for ever.

The point is growth a review cannot see. A file that is too long rarely
got there in one pull request; it grows a few dozen lines at a time,
each change reasonable on its own, and no single diff is the one that
made it large. The baseline turns growth past the headroom into a
one-line diff a reviewer cannot scroll past.

So raising an entry is a deliberate hand edit, made in the pull request
that takes the file past its headroom, with the reason in the pull
request description.
Shrinking needs no edit by hand:

```
python3 -I tools/source-size-ratchet.py --update
```

lowers entries and drops files that fell back under the threshold, and
never raises one. `--init` is for adopting the ratchet, not for
clearing a failure: run it later and it silently accepts whatever has
grown since, which is the drift the tool exists to stop.

The same script has a second half, over line-comment blocks: a run of
more than 15 consecutive full-line comments (`#` and `//`, in
`.py`, `.sh`, `.bash`, `.yaml`, `.yml`, `.toml`, `.cfg` and the C, JS, Go
and Rust family; blank lines do not end a run, any other line does).
Each file's entry in `tools/comment-block-baseline` carries two numbers,
the total lines in oversize blocks and the longest block, and the
check fails when either grows. `tools/comment-block-exclude` lists
paths to skip; it applies to the comment pass alone, so a generated
tree needs a pattern in both exclude files. Docstrings, `/* */`
comments and `;` comments in `.cfg` are not measured.

That half is enforced in this repository: lengthening a block over 15
lines, or adding one, fails the hook and the CI job until its entry in
`tools/comment-block-baseline` is raised by hand, with the reason in the
pull request description. The baseline is a starting point rather than
an endorsement of every long comment in it. Shrinking a block needs no
edit: `--update` lowers entries. `python3 -I tools/source-size-ratchet.py
--report` lists the oversize blocks. Like the length half, `--init` is
for adoption only. `tools/comment-block-exclude` holds the template
copies whose oversize comments would otherwise need a baseline edit on
every re-sync.

The hook gates commits made by somebody who has pre-commit installed.
The `Source size ratchet` job in `python-unit-tests.yml` is what gates
merges, since CI here runs tox and skillsaw rather than `pre-commit run
--all-files`. That job is fork-guarded, because it runs a script from
the checkout on self-hosted runners, so a pull request from a fork
reports no ratchet verdict and `Can enqueue: unit` counts the skipped
job as passed; the ratchet is enforced on the push to `develop`
instead.

## Log level check

`tools/check-log-levels.sh` fails any file under `occystrap/` with more
than ten `LOG.info()` calls. The level policy it defends is in
[AGENTS.md](https://github.com/shakenfist/occystrap/blob/develop/AGENTS.md#logging-conventions):
INFO is milestones, and per-layer, per-request and per-blob detail is
DEBUG.

It counts call sites rather than judging levels, which is the only part
of the policy a script can check. What it actually catches is verbosity
creep -- a change that adds a dozen `info` calls without anyone asking
whether they should have been `debug` -- rather than a single call at
the wrong level, and the threshold is set for that: after the audit
which set the policy, no file had more than seven.

Three stricter options were considered and rejected when the check was
written. `black` would have fixed the line wrapping the audit was also
about, but it imposes a whole formatting style to get there. Asserting
an exact log line count in the tests is too fragile to survive ordinary
changes. A grep for a `with_fields()` call preceding each new log call
would nudge towards structured context, but it cannot tell a function
that needs fields from one that does not, and the level check already
catches the regression that matters.

Counting call sites does leave one hole: a single `LOG.info()` inside a
per-layer loop passes the hook and still floods an ordinary run. Nothing
measures how many lines a run actually emits
([occystrap#260](https://github.com/shakenfist/occystrap/issues/260)).

## Running tests

Unit tests are in `occystrap/tests/` and can be run with:

```
tox -epy3
```

Arguments after `--` are passed to `stestr run` as a test filter, so a
single test or module runs with:

```
tox -epy3 -- occystrap.tests.test_quay
```

`tox -eflake8` lints only the Python files changed in the most recent
commit (it runs `tools/flake8wrap.sh -HEAD`), and the pre-commit hook
inherits that scope. To lint the whole tree:

```
flake8 --max-line-length=120 occystrap/
```

Functional tests are in `deploy/occystrap_ci/tests/` and are run in CI.
They need Docker and two local registries. The upstream registry at
`localhost:5000` is populated with test images by the workflow. The
downstream registry at `localhost:5001` starts empty, and is the
downstream the pull-through tests point the proxy at.
`tools/push-pull-through-tags.sh` pushes one busybox tag per pull-through
test to the upstream registry. Each such test needs its own tag, because
the suite runs concurrently and two tests sharing a downstream `repo:tag`
would see each other's cache state. Someone adding a pull-through test
therefore adds a tag in both `tools/push-pull-through-tags.sh` and
`deploy/occystrap_ci/pull_through_tags.py`, rather than reusing an existing
one; `deploy/occystrap_ci/tests/tools/test_pull_through_tags.py` asserts the two agree.

The suite can be run on any machine with Docker, not just in CI:

```
docker run -d -p 5000:5000 --name registry mirror.gcr.io/registry:2
docker run -d -p 5001:5000 --name registry-downstream mirror.gcr.io/registry:2
docker pull mirror.gcr.io/library/busybox:latest
docker tag mirror.gcr.io/library/busybox:latest \
    localhost:5000/library/busybox:latest
docker push localhost:5000/library/busybox:latest
tools/push-pull-through-tags.sh localhost:5000
cd deploy && stestr run test_pull_through
```

The images come from `mirror.gcr.io` rather than Docker Hub because that
is what CI uses, which avoids both Hub's rate limits and the proxy
problems the workflow records.

`stestr` runs from `deploy/`, so the `occystrap` these tests import is
whichever one is installed, which need not be the tree being edited: an
editable install pointing at another clone or worktree is tested instead,
silently and successfully. Prefix the run with
`PYTHONPATH=$(git rev-parse --show-toplevel)` to be sure the tests
exercise this checkout. CI does not have the problem, because it installs
the pull request's own tree.

The script takes the upstream registry as its first argument, defaulting
to `localhost:5000`. The downstream registry starts empty in CI, and
recreating its container resets it, but a second local run against a
downstream that is already populated is still valid: each test starts
its own proxy, a fresh proxy holds no freshness record for a tag the
downstream has cached, and so re-fetches it -- which is why the cache
assertions name `hits` and `misses` and leave `stale` alone. The test
module says so at each assertion and is the authority. If port 5000 or
5001 is already taken, set
`OCCYSTRAP_CI_UPSTREAM` and `OCCYSTRAP_CI_DOWNSTREAM` to override the
two registry locations, for example
`OCCYSTRAP_CI_UPSTREAM=localhost:5100 OCCYSTRAP_CI_DOWNSTREAM=localhost:5101`,
and pass the matching upstream to the script.

CI runs the whole functional suite under `sudo`, because some of its
tests need root. The pull-through tests do not, so the commands above
run as an ordinary user. If you copy CI's invocation anyway, pass the
environment through with `sudo -E`: `sudo` strips
`OCCYSTRAP_CI_UPSTREAM` and `OCCYSTRAP_CI_DOWNSTREAM` otherwise, and the
suite silently falls back to ports 5000 and 5001 -- exactly the case the
overrides exist for. The same applies to `no_proxy`: the pull-through
tests set a loopback `no_proxy` for themselves and for the proxy they
start, but an `http_proxy` which `sudo` keeps while dropping `no_proxy`
would send the rest of the suite's registry traffic off the machine.

Both CI lanes -- `Sanity checks` and `Functional tests` -- run on
ephemeral VM runners. A pull request that touches only `docs/**` or
markdown skips them, because nothing they run reads those files: a
`Check paths` job in each workflow decides, and the lane's jobs skip on
its output. A push to `develop` (and a merge queue entry, when the
queue is enabled) always runs both in full. To test a documentation-only
branch anyway, run the functional workflow by hand, since the filter
does not apply to `workflow_dispatch`:
`gh workflow run functional-tests.yml --ref <branch>`. The `Supply chain`
lane is deliberately not filtered.

### Fork pull requests

[MERGE-TEMPLATE.md](https://github.com/shakenfist/occystrap/blob/develop/MERGE-TEMPLATE.md) is the process for reviewing
and merging one, and its Step 7 is what this section is read for. The
posture below says what approving a fork's run releases; that step says
what to read first.

This repository's posture is **approval**: every run from an external
contributor waits for a maintainer to release it, and that one gate
stands in front of all of the jobs rather than a guard sitting inside
each. The setting is GitHub's `fork-pr-contributor-approval`, set to
`all_external_contributors`, which is a repository setting rather than
something these workflow files can assert. `.github/fork-posture.json`
declares it so that the fleet's `fork-guards` audit can read it, and
points back at this section.

Every lane that runs on a pull request checks out the pull request's own
tree and runs scripts from it, so a pull request can change what CI
executes -- `tools/gitleaks-scan.sh` as much as the test suite. For the
`vm` lanes that is contained by the runner rather than by the workflow:
the `vm` label means an ephemeral virtual machine which is discarded after
the job. The two jobs which run the pull request's own code on the
persistent `[self-hosted, static]` pool, CodeQL's `analyze` and
`source-size-ratchet`, have no such container, so their fork guard is
what keeps a stranger's code off that pool. The `check_paths` jobs
check the tree out there without running it. The
`debian-13-docker` image the mermaid lane needs has its docker daemon
inside that VM. For a fork's pull request the approval gate above
stands in front of all of that. The mermaid lane also refuses a fork's
pull request outright, as defence in depth: its checker comes from
`shakenfist/actions` and runs on the VM outside the container it
starts, and a fork can edit the workflow which calls it. A lane which
needed more than that would have to run from the base branch's copy
instead.

What each job reachable from a `pull_request` event does with the
checkout, job by job, is `.github/fork-exposure.json`; the
`merge_group`-only aggregators `can-merge` and `can-merge-unit` are out
of its scope. It is a declaration for a reader rather than a verdict:
nothing checks an entry against its job, so a lane described wrongly and
one described rightly look the same. The three values mean: `NO_CHECKOUT`,
the job never checks out this repository; `READS_PR_CODE`, it checks the
tree out, or reads files from it as data, but executes nothing the pull
request supplies; `RUNS_PR_CODE`, it executes something from the pull
request's tree. The fleet's `fork-guards` audit, which reads
`fork-posture.json`, is the wider context.

## Supply chain checks

The `Supply chain` workflow runs the two checks which look at the
content of the repository itself rather than at the code it builds:
credential scanning, and the agent context lint.

### Credential scanning

It scans every commit reachable from `HEAD` for
leaked credentials with [gitleaks](https://github.com/gitleaks/gitleaks),
on every pull request, on pushes to `develop`, and weekly. It is
deliberately not path filtered: a credential pasted into a documentation
code sample is still a credential.

To run the same scan locally:

```
sudo apt-get install -y gitleaks    # Debian 13 or later
tools/gitleaks-scan.sh
```

The script needs a full clone, not a shallow one -- a secret which was
committed and later reverted is still in the history, and still needs
rotating. Before it trusts a clean result it plants a GitHub token and
an SSH private key in a scratch directory and fails if gitleaks does not
report both, so a pass means "scanned and found nothing" rather than
"the scanner is broken". Pass `--gitleaks PATH` to use a downloaded
binary instead of the packaged one.

If the scan reports something, the credential needs rotating wherever it
was trusted -- history cannot be rewritten to unpublish it. A recurring
false positive (a documentation placeholder, a test fixture) is
allowlisted by adding a `.gitleaks.toml` keyed on the text; there is no
such file yet, because there has been nothing to forgive.

### Unicode control characters and fork pull request scanning

`tools/check-bidi.sh` looks for bidi override and isolate controls
(Trojan Source, CVE-2021-42574) and zero-width characters. With no
arguments it scans every tracked file; given file names it scans only
those. It exits 0 when clean, 1 when it finds a codepoint, and 2 when a
file could not be read, which is not the same as clean.

`tools/wave0-scan.sh REF` is the operator-run first pass over a fork
branch described in [MERGE-TEMPLATE.md](https://github.com/shakenfist/occystrap/blob/develop/MERGE-TEMPLATE.md).
It runs from the base branch's copy of every tool, never from CI, and
uses `check-bidi.sh` over the changed files. `check-bidi.sh` has no CI
caller today; it exists for the fork-review path.

### Agent context lint

The `agent context` job runs the `skillsaw` pre-commit hook over the
files an agent obeys. CI runs the hook rather than the linter, so
`.pre-commit-config.yaml` stays the only place the skillsaw version is
written down, and running it in both places is deliberate: a hook can be
skipped with `--no-verify`, or by a clone which never ran `pre-commit
install`.

## Diagrams

Diagrams of structure or flow are written as fenced `mermaid` blocks
rather than drawn in characters: GitHub renders them natively, and one
source is then a picture everywhere rather than a picture nowhere.
Character art that is not a diagram -- a file tree, an on-disk byte
layout, captured terminal output -- stays in a plain code fence, because
converting it would destroy the column alignment that carries its
meaning.

Mermaid fails at render time rather than at commit time, so a broken
diagram commits cleanly and then shows an error box on the rendered
page. The `Mermaid lint` workflow renders every tracked markdown file
that contains a diagram and fails if any of them does not parse, using
the shared `shakenfist/actions/mermaid-lint` action. To run the same
checker locally you need a docker daemon and a clone of
[shakenfist/actions](https://github.com/shakenfist/actions), either next
to this repository or named by `SHAKENFIST_ACTIONS`:

```
tools/mermaid-lint.sh              # every tracked markdown file
tools/mermaid-lint.sh docs/foo.md  # just this one
```

It is not in the `Supply chain` workflow because it needs a docker
daemon and therefore a different runner image.

## Merging

The merge queue on `develop` is disabled while
[occystrap#169](https://github.com/shakenfist/occystrap/issues/169) is
open: the queue never built a merge group, so nothing could merge
through it. Pull requests merge to `develop` directly, once "Can
enqueue" and "Can enqueue: unit" pass; those are the checks the
`Develop branch` ruleset requires. `Sanity checks` and `Functional
tests` then run again on the push to `develop`, in full, and that push
run is the one a release counts (see below). Each workflow has an
aggregator of its own, because a job's `needs:` cannot reach across
workflows. A push run is keyed by commit in each `concurrency` group,
so a later merge never cancels or drops an earlier commit's run.

Without the queue, a pull request's checks ran on its merge with
`develop` as it was when they started. If `develop` has moved since,
two pull requests that were each green can still break it together.
The push run is what catches that, and the release gate will not
accept a tag on the broken commit, so the fix is a follow-up pull
request.

The `merge_group` trigger and the "Can merge" and "Can merge: unit"
jobs are kept, so re-enabling the queue is a ruleset change only: add
a `merge_queue` rule with merge method `MERGE`,
`max_entries_to_build: 1`, `min_entries_to_merge: 1`,
`max_entries_to_merge: 5`, `min_entries_to_merge_wait_minutes: 5`,
grouping strategy `ALLGREEN` and `check_response_timeout_minutes: 360`,
and add "Can merge" and "Can merge: unit" to the required checks. The
queue run then becomes the one a release counts, and the push run tests
the same commit again. The `merge_group` `concurrency` groups depend on
the queue building one entry at a time: a queue run shares a group
with whatever the queue builds next, so that a superseded run is
cancelled. Raising `max_entries_to_build` would make each entry cancel
the one ahead of it, so revisit those groups first.

A new job in either workflow goes in the `needs:` of that workflow's
two aggregator jobs.

The wheel check in the functional lane is
[`check-dist`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#check-dist).
It fails if the wheel holds a test directory, so a packaging change
that would ship the tests fails on its pull request rather than at
release time.

## Releasing

Pushing a `v*` tag triggers `release.yml`. Its jobs, in order:

1. `ci-gate` checks that `python-unit-tests.yml` and
   `functional-tests.yml` both succeeded on the tagged commit, in their
   runs from the push to `develop` (or their merge queue runs, when the
   queue is enabled). A run started by hand with `workflow_dispatch`
   does not count. A failed push run can be
   re-run with "Re-run jobs", and then `ci-gate` with it. With the
   queue enabled, a queue run that fails, flaky or not, ejects its
   entry, so the commit it built never reaches `develop` and
   re-running that run cannot make any tag pass: re-queue
   the pull request and tag the commit that merges. Re-running a queue
   run helps only when the tagged commit's run was re-run after it
   merged and that later attempt failed, because the gate judges each
   run at its latest attempt; then use "Re-run jobs" on it.
   How the gate decides is documented with the action, as
   [`require-ci-success`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#require-ci-success).
   It has no override.
2. `build` builds the sdist and wheel, then runs `twine check` and the
   same wheel check as CI. It runs only if the gate passed.
3. The publishing jobs wait for approval in the `release`
   environment, re-sign the tag with gitsign, and publish to PyPI with
   attestations.

So tag a commit that is on `develop`, and wait for both workflows'
runs on it to finish first. A gate failure means nothing was signed
or published, so every failure is recoverable: the template's
[recovery table](https://github.com/shakenfist/development/blob/main/templates/release-automation/README.md#recovering-from-a-gate-failure)
says what to do for each cause, which is usually moving the tag or
re-running CI and then the `ci-gate` job.

```
git tag -s v0.5.0 -m "Release v0.5.0"
git push origin v0.5.0
```

Running `release.yml` by hand with `workflow_dispatch` skips the gate
and the publishing jobs, and only builds and checks the packages. See
[RELEASE-SETUP.md](https://github.com/shakenfist/occystrap/blob/develop/RELEASE-SETUP.md)
for one-time configuration steps.

## Developer automation

Comment `@shakenfist-bot please re-review` on a pull request to request
another automated code review. The command is only available to
repository collaborators with write access, on pull requests from this
repository rather than from a fork.

To run the tests again on a pull request whose checks failed, use
"Rerun CI" on the fleet's CI dashboard, or "Re-run jobs" in the Actions
tab. Otherwise -- the checks are green, or never ran -- start the suite
by hand:

```bash
gh workflow run functional-tests.yml --ref <branch>
```

## Human review tracking

Whole-file human review state records which files a person has
actually read, as distinct from which ones a tool has checked. It is
complementary to pull request review, which only ever sees a delta,
and to the consistency audits, which only catch mechanical drift.
The design, the attestation model and the adoption procedure are in
shakenfist/development's
[code-review-tracking](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md);
what follows is only what is specific to this repository.

`tools/review-tracking.sh` is the by-hand wrapper. It finds a clone of
shakenfist/development -- `$SHAKENFIST_DEVELOPMENT`, then a sibling
`../development`, then `~/src/shakenfist/development` -- and passes its
arguments through:

```bash
./tools/review-tracking.sh next            # pick an unreviewed file
./tools/review-tracking.sh stamp           # record what was just read
./tools/review-tracking.sh regen           # rebuild REVIEWS.md
./tools/review-tracking.sh status          # coverage at HEAD
./tools/review-tracking.sh scope-orphans   # files in neither list
```

`REVIEWS.md` is generated. Never edit it by hand: `stamp`, `prune` and
`regen` all rewrite it from the marks in `.vscode/*.weaudit` and the
stamped blob SHAs beside them, so a hand edit is discarded by the next
run of any of the three -- silently, because what replaces it looks
like a normal regeneration.

`.vscode/review-scope.toml` is the exception, and the one file here
that is a decision rather than a record: it says which files are
subject to review, and every tracked file has to be either in scope or
named by an `exclude` entry with a reason. Run `scope-orphans` after
editing it.

`.gitignore` ignores `.vscode/*` with exceptions for the review state,
rather than ignoring `.vscode/` wholesale -- git cannot re-include a
file whose parent directory is excluded, so the exceptions under a bare
`.vscode/` would do nothing. Everything else weAudit writes there,
including its per-session day log, stays ignored.

### What review-only changes do to CI

A review session's commit, and the daily `prune-reviews` run, change
`REVIEWS.md` and the weAudit files and nothing else. Those paths are
excluded from the `code` filter in `functional-tests.yml` and
`python-unit-tests.yml` and from CodeQL's, so the functional suite,
lint, the unit tests and the analysis all skip such a pull request;
`Can enqueue` and `Can enqueue: unit` count the skips as passes, so the
merge is not wedged. The source size ratchet skips them too, but on
`check_paths`' second output, `non_review_changed`, because it measures
the whole tree and a source file under `docs/` -- which the `code`
filter drops -- does change its verdict.

The supply-chain scanners deliberately do not skip. Review notes are
prose, and prose is where a secret or a smuggled Unicode character
would land, so gitleaks and the agent context lint read every change.

On a push to `develop` -- which is what the prune run makes -- the two
test workflows drop the same three paths at the trigger instead, so the
lane never starts. Nothing required hangs on a push, and `release.yml`'s
CI gate steps across a commit that changed nothing but those paths, so a
tag landing on a prune commit still finds the CI run on its parent. That
is why `docs/**` is dropped from the pull request filter but not from
the push one: the gate does not step across a docs-only commit, so a tag
on one would have nothing to count.

`.vscode/review-scope.toml` is in no pull request filter but CodeQL's.
It decides what is reviewed at all, so a pull request narrowing it gets
lint, the tests and the automated reviewer like any other change.

### The GitHub side

`prune-reviews.yml` needs configuration that is not in the tree: a
`review-marks` environment whose deployment-branch policy is what keeps
the push credential unreadable from any other branch, and -- because
this repository's `develop` ruleset requires a pull request -- the
`shakenfist-review-marks` App, its key in that environment, and a
bypass for it on the ruleset. Without them the workflow mints nothing,
pushes with `GITHUB_TOKEN`, and the ruleset refuses the push; the
failed run is the only signal. The commands are in
[code-review-tracking](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md#adopting-a-repository).

## Workflows taken from the fleet templates

`SECURITY.md` is a copy of the fleet security-policy template with one
local section, between its `per-repository section` markers; it is not in
the table below because it is not byte-identical. Eight files here are
byte-identical copies of templates in
[shakenfist/development](https://github.com/shakenfist/development),
kept that way so that drift is a `diff` rather than a judgement:

| This repository | Template | Taken at |
|-----------------|----------|----------|
| `.github/workflows/pr-re-review.yml` | `templates/ci-review-automation/pr-re-review.yml` | `3b5142c` |
| `.github/workflows/mermaid-lint.yml` | `templates/mermaid-lint/mermaid-lint.yml` | `4859ea9` |
| `tools/mermaid-lint.sh` | `templates/mermaid-lint/mermaid-lint.sh` | `4859ea9` |
| `tools/source-size-ratchet.py` | `templates/source-size-ratchet/source-size-ratchet.py` | `a75d760` |
| `.github/workflows/codeql-analysis.yml` | `templates/codeql/codeql-analysis.yml` | `37bd666` |
| `.github/workflows/prune-reviews.yml` | `templates/review-tracking/prune-reviews.yml` | `8eed24b` |
| `tools/ci-prune-reviews.sh` | `templates/review-tracking/ci-prune-reviews.sh` | `b9fc3af` |
| `tools/review-tracking.sh` | `templates/review-tracking/review-tracking.sh` | `3d50a6b` |

The same eight paths are listed in `tools/comment-block-exclude`, so
adding a copy here means adding it there too, and a copy that stops
being byte-identical moves to `tools/comment-block-baseline` instead.
The `review-tracking-templates` consistency audit fails this repository
if any of the last three drifts, so a template change upstream is
re-synced here rather than carried.

Fix them upstream and re-copy, rather than editing them here: the
comments they carry are the template's, and the reason the bot trigger
was rewritten was that the previous hand-rolled copy had quietly
diverged from the shared action's fork handling. Anything genuinely
occystrap-specific belongs in this file instead, which is why the note
about runner containment above is here and not in a workflow header.

## Dependency updates

Renovate does not run from this repository. The fleet runner,
`.github/workflows/renovate-fleet.yml` in
[shakenfist/development](https://github.com/shakenfist/development),
works over every `shakenfist/*` repository that carries a Renovate
configuration, so `renovate.json` here is configuration only, and the
updates stop if it is deleted. It extends the fleet preset,
`renovate-fleet.json` in that repository, which holds the whole update
policy, including the `pre-commit` manager that keeps the hook
revisions in `.pre-commit-config.yaml` current; what each setting is
lives there, not here, so that it cannot drift. This file adds only
`constraints.python`, which moves with `requires-python` in
`pyproject.toml`. How the runner is dispatched, and what to check when
updates stop arriving, is in the
[Renovate audit spec](https://github.com/shakenfist/development/blob/main/docs/audits/renovate.md#the-central-runner).

## Claude Code skills

The `.claude/skills/` directory contains guidance for AI agents working on
this codebase, covering documentation updates, testing discipline, and PR
preparation.

Each skill lives in its own directory as `.claude/skills/<name>/SKILL.md`,
with `name` and `description` frontmatter. That layout is what an agent
discovers -- a bare markdown file directly in `.claude/skills/` is never
loaded, and is not linted by skillsaw either, so it looks like guidance
while doing nothing.
