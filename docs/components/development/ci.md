# CI

What runs on a pull request against this repository, where it runs,
and what happens to a pull request opened from a fork. The weekly
consistency audit this repository runs *against other projects* is a
different thing and is documented in
[consistency-audits.md](/components/development/consistency-audits/); this page is about the
checks on changes to this repository itself.

## The lanes

| Workflow | Job | Runner | What it does |
|---|---|---|---|
| `ci.yml` | CI paths | static | Reads the changed-file list from the pull request API and decides whether the two gate jobs are needed |
| `ci.yml` | Lint and test | ephemeral VM | `pre-commit run --all-files`: actionlint, shellcheck, flake8, skillsaw, the Renovate config validators, the source size ratchet and every test suite under `scripts/tests/` |
| `ci.yml` | Audit smoke run | ephemeral VM | Runs the audit against this repository and asserts that every check reached a verdict; it exercises the install, the Python floor and the pin, not the static pool's image |
| `ci.yml` | Automated reviewer | set by the reusable workflow in `shakenfist/actions` | The review bot, which starts only when both gate jobs have passed |
| `codeql-analysis.yml` | Check paths, Analyze | static | CodeQL analysis of this repository's code |
| `mermaid-lint.yml` | Mermaid lint | ephemeral VM | Renders every mermaid diagram in the tree's markdown |
| `secret-scan.yml` | gitleaks | ephemeral VM | Scans the tree and the history behind it for credentials |
| `issue-link-check.yml` | Issue link check | static (via `shakenfist/actions`) | Checks the issue links in the pull request description |

Lint and test and the audit smoke run are the gates: a failure in
either blocks the merge, and the automated reviewer never starts. The
rest report on the pull request without gating it. Which checks are
required is repository configuration that a maintainer confirms; this
page and the audit cannot assert it.

"Static" and "ephemeral VM" are the two kinds of self-hosted runner
these lanes use. A static runner is long-lived and shared between
jobs; an ephemeral VM is built from an image for one job and destroyed
afterwards.

## Fork pull requests

**No lane in this repository runs on a pull request from a fork until
a maintainer approves that run.** That is true of every external
contributor, not only of first-time ones, and it is true of every
push: approval is granted to a run, so a contributor whose first push
was approved is asked for again on the next one.

What a contributor sees is a pull request whose checks have not
started rather than checks that passed. GitHub creates the runs within
seconds of the push and holds them, so the pull request carries runs
that report as waiting for approval and nothing has executed.

This rests on the repository's Actions contributor-approval policy
being set to cover all external contributors. Only an administrator
can read or change that setting, so none of the automation here can
assert it and nothing on a pull request will go red if it is relaxed;
a maintainer confirms it instead.

### What approving a run costs

Approving a fork's run is a decision to execute that contributor's
code on this project's runners. In detail, per lane:

* Lint and test runs the hook repositories and revisions the branch's
  own `.pre-commit-config.yaml` names, and that file's `repo: local`
  hooks are the branch's own test suites. The audit smoke run executes
  the audit driver and every criterion module out of the checkout.
  Both are the branch's code, and both run on an ephemeral VM so that
  nothing they leave behind reaches another job. What that VM can
  reach while the job runs, credentials and the CI network included,
  has not been characterised (tracked under Future work in
  [the fork-guards plan](/components/development/plans/PLAN-fork-guards/)): the destruction of the machine is the
  only containment claimed. The `runs-on` that puts them there is
  itself part of what approval accepts: a pull request runs the
  workflow files of its own branch, so a diff that moves a gate job
  off the `vm` pool is a reason not to approve.
* CI paths and CodeQL's Check paths never check out anything. They
  read the changed-file list from the pull request API, which is why
  they can stay on the static pool.
* Mermaid lint and CodeQL's Analyze each carry a condition that is
  false when the head repository is not this one, so approving a
  fork's run does not start them. A fork gets no diagram lint and no
  CodeQL result; the push after the merge covers both.
* gitleaks checks out the branch and its history and scans it with a
  binary installed from Debian on the runner. It reads the tree rather
  than running any of it, although the branch decides what is reported
  -- a `.gitleaks.toml`, a `.gitleaksignore` or an inline allow
  comment it adds is honoured.
* Issue link check and the automated reviewer are jobs that call a
  workflow in `shakenfist/actions`. The caller picks Issue link
  check's runner (`static`); the reusable workflow defines the
  reviewer's, so `ci.yml` cannot set it. Issue link check starts on a
  fork's approved run and reads the pull request description through
  the API; as far as the caller can see neither checks out the
  branch. Their steps are one
  repository away, so this page cannot vouch for them. `ci.yml` passes
  no `allow_external`, so the reusable workflow documents a
  same-repository guard and no review is expected on a fork (see
  [reviewing an external contribution](/components/development/ci-review-automation/#reviewing-an-external-contribution)). The
  comment-triggered workflows (`pr-retest.yml`, `pr-re-review.yml`)
  run only when a maintainer comments.

So the files to read before approving are the ones that decide what
and where the two gate jobs will run: `.pre-commit-config.yaml`,
`.github/workflows/` and anything under `scripts/` or `tools/` (the
`source-size-ratchet` and `fork-lane-reconciliation` hooks run
scripts from `tools/`).

### The per-job inventory

`.github/fork-exposure.json` carries one entry for each job a fork's
pull request can reach on a self-hosted runner, naming what that job
does with the pull request's code and why that is the right reading of
it. `.github/fork-posture.json` declares the posture this section
states and points at this section.

A job added to a workflow here needs an entry in that file, and an
entry has to be reread when the job it describes changes: the audit
checks that every such job has an entry and that each entry is well
formed, and nothing checks that an entry is true of its job.
