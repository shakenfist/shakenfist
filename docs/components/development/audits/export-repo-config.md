# Audit: Exporting repo configuration changes

## What we check

### Measured

These are the requirements the check decides a pass or a failure on,
and the only ones that produce an issue.

* `.github/workflows/export-repo-config.yml` exists.
* It is byte-identical to
  [the template](https://github.com/shakenfist/development/blob/main/templates/export-repo-config/export-repo-config.yml),
  so it delegates to the shared reusable workflow in
  `shakenfist/actions`, is scheduled daily at 00:30 UTC and carries no
  local modifications. The comparison is of bytes, not text: a changed
  comment or line ending fails. `shakenfist/actions` is not compared,
  as described below.
* No job passes `secrets: inherit` to `export-repo-config.yml`.

### Required, but confirmed by a reviewer

* The export is actually running. The check reads the file, not the
  workflow's run history, so a workflow disabled in GitHub's settings
  or failing every night still passes.

## Why

**No `secrets: inherit`.** The shared workflow declares and reads no
secrets: it authenticates with `github.token`, which comes from the
calling workflow's `permissions:` block. Inheriting therefore buys
nothing while putting every secret the repository holds, publishing
tokens included, within reach of a workflow in another repository
called at a moving `@main`. The template passed it until September
2026, which is how every caller came to, so it is checked rather than
left to the template. The matcher is the one the `ci-review-automation`
criterion uses for `pr-auto-review.yml`: a quoted or trailing-commented
`inherit` is still a finding, a commented-out line is not, and the
explicit mapping form (naming each secret) is not matched.

## Why byte-identical

The caller is project-agnostic: there is nothing in it for a
repository to adapt. Any difference from the template is therefore
drift, and a comparison of bytes measures the callee, the schedule,
the permissions and the trigger at once, without a rule for each.

A copy that is byte-identical to the template also has the template's
blob SHA, so `import` can mark it reviewed from the development
repository's review of the template.

## The repository holding the shared workflow

`shakenfist/actions` carries a file at the same path, and it is not a
copy of the template: it is the reusable workflow every adopter calls.
It is not compared, because the remedy a comparison would name --
copy the stub over it -- would break every caller in the fleet. The
other two measurements still apply to it.

The exemption keys on the repository's org and name rather than on
anything readable in the file, for the reason
[mermaid-lint-ci](/components/development/audits/mermaid-lint-ci/#the-actions-own-repository) gives
for its own: a fork, or anybody else's repository called `actions`, is
judged as an adopter.

## How to fix it

Copy `export-repo-config.yml` from `templates/export-repo-config/` in
shakenfist/development, unmodified, to `.github/workflows/`. Make
changes in the template rather than in a repository's copy, and then
re-sync the adopters.

## Template

Template: `templates/export-repo-config/`
See: `templates/export-repo-config/README.md`

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#export-repo-config).
