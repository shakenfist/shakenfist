# Audit: Audit range template

## What we check

A repository whose push audit scripts pick their own commit range picks
it with the shared script from
[templates/audit-range/](https://github.com/shakenfist/development/tree/main/templates/audit-range).
The criterion applies to a repository that tracks any of these:

| Path | What it is |
|------|------------|
| `tools/audit/audit-range.sh` | Where the template is installed |
| `tools/audit/audit-scope.sh` | An older resolver the template replaces |
| `tools/audit/plan-range.sh` | An older resolver the template replaces |

It then fails for each of these, and reports all that it finds:

* `tools/audit/audit-range.sh` or `tools/audit/test-audit-range.sh` is
  missing, or differs from its template by a byte. Line endings count.
* Either path is a link, a directory, over the 2 MiB read cap or
  otherwise unreadable. A link fails even if it leads to an identical
  file.
* Either older resolver is still there. Two resolvers are two answers to
  which commits were audited.
* No file under `.github/workflows/` names
  `tools/audit/test-audit-range.sh` on a line that is not a comment.

Any other repository is reported as not applicable. The template is
offered and not required: a runbook made of commands to paste needs no
script.

## Why

An audit that reads the wrong commits usually reads none, and an audit
of nothing looks like a clean one. Three repositories each wrote a
resolver, and each got a different case wrong. A single script that
stays byte-identical is fixed once, and one review of the template
covers every copy.

The tests have to run in CI because what they check depends on the
versions of git and bash there. A pre-commit hook does not count, since
some repositories do not run their hooks in CI.

## What this does not check

* **A resolver under another name** is not noticed.
* **A repository that removes the scripts** is not applicable again, by
  design.
* **Whether the workflow runs the tests.** The rule is textual: the path
  appears on a line that does not start with `#`. A `paths:` filter, a
  lint step or a comment at the end of a line that names the path
  satisfies it. In the other direction, an indirect caller such as a
  `tox` target or a wrapper script is not recognised, so name the path
  in a workflow step.
* **The executable bit.** Losing it cannot go unnoticed. The tests run
  `audit-range.sh` directly, so they fail in CI if it is not
  executable, and a workflow step that runs a non-executable test script
  directly fails too. A step that runs it as `bash <path>` does not
  need the bit.
* **Whether the audit scripts use the resolver**, or use it correctly.

## How to fix it

Follow "Adopting it" in the template's README: copy both scripts
unmodified, move the audit scripts onto the resolver, delete the older
one with its tests, and add a workflow step that runs
`tools/audit/test-audit-range.sh`. Check each copy with `git
hash-object` against the template.

Make changes in the template, not in a repository's copy, and then
re-sync every copy.

## Template

[templates/audit-range/](https://github.com/shakenfist/development/tree/main/templates/audit-range).
Its README describes the interface and the exit statuses.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#audit-range-template).
