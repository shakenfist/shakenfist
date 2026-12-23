# Audit: Third-party action pinning

## What we check

### Measured

These are the requirements the check decides a pass or a failure on,
and the only ones that produce an issue.

* Every remote `uses:` reference whose owner is not `shakenfist` ends
  in `@` and exactly 40 lowercase hex characters. That covers a step's
  action and a job's reusable workflow alike. A tag, a branch, a short
  sha, an upper-case sha and a reference with no `@` are all findings.

The owner is compared without regard to case, so `Shakenfist/` is
first party too. A `./` path and a `docker://` image are not remote
references to somebody's repository, and a commented-out line is not a
reference at all. A reference whose ref is a GitHub Actions expression
(`owner/repo@${{ env.REF }}`) is a finding, because what runs cannot be
read from the file; resolve the expression, or pin the action at the
step.

Workflows are read only from `.github/workflows/`, so workflow copies
under `templates/` or vendored elsewhere in a tree are not read, and **a
pass does not mean that every workflow `uses:` in the tree is pinned**. A
template copy is measured in the repository that adopts it, where it
runs. Every tracked `action.yml` or `action.yaml` is read wherever it
sits, including under `templates/` and in a vendored tree, because a
manifest beside its code is the action.

Steps are read as a YAML block sequence, which is how the fleet writes
them. Two spellings are not read, so an unpinned reference written
either way would pass: a step in flow style (`- {uses: owner/repo@v1}`),
and a `uses:` whose value is wrapped onto the following line. No
workflow in the fleet writes either today. The checker is line based
throughout, by design, and reading them would mean parsing YAML; until
something in the fleet needs it, this is recorded rather than fixed.

A step's reference is read from the step's own `uses:` key, so a `uses:`
line inside a `run:` script, or a `with:` input of that name, is not a
reference and is not a finding.

A repository with no workflow file and no tracked action manifest is
`not_applicable`.

### Required, but confirmed by a reviewer

* The sha carries a trailing comment naming what it stands for, which
  Renovate writes and maintains:

  ```yaml
  - uses: owner/repo@<40 lowercase hex> # <tag>
  ```

  The comment is whatever Renovate writes, so it may name a full
  release, a major tag such as `v7`, or a branch.

* The pins are kept current by the fleet Renovate preset,
  `renovate-fleet.json`, which carries
  `helpers:pinGitHubActionDigests`. The
  [renovate](/components/development/audits/renovate/) criterion is what measures that a repository
  extends it.

## Why

A tag or a branch is a pointer its owner can move. Whoever controls
the action's repository, or gains control of it, can point `v4` at any
commit, and the next run of every workflow naming `v4` executes that
code with the job's token and whatever secrets the job holds. Nothing
in the calling repository changes, so nothing is reviewed. A full
commit sha names one tree and cannot be moved.

A survey on 2026-10-02 found 540 third-party references across the
fleet's default branches: 539 by tag, one by branch, and none by sha.

Renovate pins a branch ref, and a job-level reusable workflow, the
same way it pins a tagged action, so there is one rule with no
carve-out, for GitHub's own actions included.

The fleet's own `shakenfist/` references are exempt on purpose. They
are consumed at a moving ref so that a fix to a shared action reaches
every repository at once, and the
[moving-ref-source-protection](/components/development/audits/moving-ref-source-protection/)
criterion is what protects the branch they point at.

The history of the decision is in
[PLAN-workflow-ref-trust.md](/components/development/plans/PLAN-workflow-ref-trust/).

## Fixing a finding

A repository that extends the fleet preset gets a pull request from
Renovate which pins its references; merge it. A reference written by
hand takes the same form, with the sha of the release it was using.

A finding in a vendored or copied `action.yml` is fixed by re-vendoring
from a pinned upstream or deleting the copy, not by hand-editing somebody
else's file.

A pin pull request breaks any test that asserts against the literal
`uses:` line of a real workflow or template, and the digest moves
again at later updates. Such a test should derive the reference with
`current_ref()` or `uses_clause()`, as
[consistency-audits.md](/components/development/consistency-audits/#testing-a-change)
describes; see also
[shakenfist/development#410](https://github.com/shakenfist/development/issues/410).

## Template

No template -- the pins arrive as a Renovate pull request in a repository that extends the fleet
preset; there is no file to copy.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#third-party-action-pinning).
