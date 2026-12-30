# Audit: audit scope against the organisation

## What we check

Every repository in the `shakenfist` organisation is either in the
audit matrix in `.github/workflows/consistency-audit.yml` or on the
excluded list in [README.md](/components/development/audits/README/), and every name in either of
those still resolves to a repository in the organisation.

This is the only criterion that measures the fleet rather than the
repository it was handed. It runs against the `development`
repository, because that is where the lists are written, and reports
`not applicable` everywhere else.

## Why this exists

Scope is written down three times: the `repo:` matrix, the in-scope
list and the excluded list. `AuditScopeIsStatedOnceTest` in
`scripts/tests/test_registry.py` holds those three in agreement with
each other, which catches a repository added to the matrix but not to
the documentation, or dropped from the matrix while the documentation
still claims it.

Nothing compared any of them to the organisation. A repository in none
of the three was not audited, was not documented as excluded, and
produced no finding anywhere -- silent by construction, because the
only signal was a repository missing from a list nobody diffs. When
this check was written, five repositories were in that state and three
names on the excluded list had not existed for over a year.

Both directions are the same missing reconciliation:

- **A repository nobody decided about.** Auditing it and excluding it
  are both fine. Having made neither decision is not, and it is
  indistinguishable from the outside from a decision to exclude.
- **A name that no longer resolves.** Harmless in itself -- an
  exclusion for a repository that does not exist excludes nothing --
  but it means the list has never been reconciled against reality, and
  a list nobody reconciles is one nobody can trust in the other
  direction either.

## Why it is a criterion rather than a job of its own

This is an ordinary `Check` whose `applies()` skips every repository
but `development`, and that shape was chosen over two alternatives.

A separate job in `.github/workflows/consistency-audit.yml` would
need its own issue filing, closing and idempotency logic -- the part
of `audit-manage-issues.py` that is easiest to get subtly wrong --
and it would appear in none of the compliance tables, so a reader
asking what the audit measures would not see it.

A unit test calling the API would run where there is no token.
`pre-commit` and the pull request gate have none, so the test would
either be skipped exactly where it matters or make the gate depend
on the network.

Being a registered criterion instead buys the whole lifecycle from
machinery that already exists: one `consistency` issue on
`development` when the lists drift, closed again when they do not,
and a section on the compliance page like every other criterion. A
check that is `not applicable` nearly everywhere is not unusual
here -- `sfui-vendor` is real for the repositories that vendor sfui
and skipped for the rest.

## Archived repositories are not exempt

`isArchived` is the obvious filter and is deliberately not used. Every
archived repository in the organisation is already on the excluded
list, so requiring a decision for all of them costs nothing to adopt.

The case that settles it is a repository dormant for years that nobody
archived: an `isArchived` filter passes it silently, which is the exact
failure this criterion exists to remove. `kerbside-client` was that
repository when this check was written -- a single "Initial commit"
from 2024 carrying real client code with an empty test tree, pushed
once and left, neither archived nor superseded, and in scope and held
to the standard like anything else.

It has since woken up, and that is the stronger form of the argument.
By December 2026 it carried ninety-nine commits on `develop`, its own
plans index, review tracking and a push that week. Dormancy is not a
durable property of a repository, so a filter keyed on it exempts one
for as long as nobody touches it and then silently re-admits it on the
first commit after -- which is the commit nobody has yet read the
conventions against, in the repository that has drifted from them
longest. A decision recorded in a list survives the repository waking
up; a filter inferred from activity does not.

Where a repository really is finished, archiving it and listing it as
excluded are both cheap, and between them they say so in two places a
reader can see.

## How to fix it

For a repository the check names as undecided, one of:

- Add it to the matrix in `.github/workflows/consistency-audit.yml`
  and to the in-scope list in [README.md](/components/development/audits/README/). See "Bringing a
  repository into scope" in
  [docs/consistency-audits.md](/components/development/consistency-audits/), and expect
  every failing criterion to file an issue on the next run.
- Add it to the excluded list in [README.md](/components/development/audits/README/), which is a
  decision with a reason attached rather than an omission.

For a name that is not in the listing, the check asks GitHub about it
directly rather than assuming, and says which of five things happened:

- **It no longer exists** -- the API answered 404. The entry goes with
  it, subject to the caveat below.
- **It was renamed inside the organisation.** The finding names the
  new name; write that in the matrix or the list. The API follows a
  rename redirect while issue listing and search do not, which is why
  a stale name is worth fixing rather than tolerating:
  `audit-manage-issues.py` has its own warning for the same trap.
- **It moved out of the organisation.** A transfer redirects exactly
  as a rename does, but the entry cannot be edited to follow it. The
  audit clones `shakenfist/${{ matrix.repo }}`, so a repository under
  another owner has no name that fits in the matrix, and the excluded
  list is a list of repositories here. The finding says to remove the
  entry, which is the only edit available -- and the two are told
  apart so that nobody is asked for one that is not.
- **It exists but the listing did not return it.** Then the lists are
  right and the listing is short. Nothing about the scope is wrong,
  and the finding says to check the token, because a listing that
  cannot see part of the organisation cannot answer the first question
  either.
- **It could not be resolved either way** -- a 404 this token cannot
  interpret (see below). Reported as exactly that. "Gone" is the one
  conclusion whose suggested fix is destructive, so nothing arrives at
  it by accident.

GitHub not answering at all is not one of the five. An expired token,
rate limiting, a timeout or an empty reply, on the listing or on any
one name, makes the check report `error` rather than a verdict, as
every criterion does when its tooling fails (see "What each status
means" in [docs/consistency-audits.md](/components/development/consistency-audits/)). So
does a listing that comes back empty, malformed, or as long as the
limit asked for, which may have been cut. That costs the undecided
finding for the run, which needs no API access; but an `error` leaves
the open issue as it is, so a finding already filed survives an
outage, and the alternative was filing an issue on `development` for
GitHub being unreachable.

## The 404 that means nothing

GitHub answers 404, not 403, for a private repository the token cannot
see, so one name at a time a blind token is indistinguishable from a
deletion. What tells them apart is the listing: if it returned no
private repositories at all, then this token 404s on every private
repository in the organisation, and a 404 carries no information.

Nothing is reported as gone in that state. The finding names the token
instead, because granting it private-repository read is the only edit
that can clear it -- and a criterion that is permanently red for a
reason nobody can act on is one people learn to skip past.

The listing is a bulk signal, and that bounds what it can tell
apart. A token scoped to *selected* repositories does see private
repositories -- the ones it was granted -- so it passes this guard
and then 404s on every other private repository in the organisation,
each of which is reported as gone: the one verdict whose suggested
fix is destructive. The guard holds today only because the checks
read with `AUDIT_READ_TOKEN`, which is minted with access to all
repositories in the organisation
([consistency-audits.md](/components/development/consistency-audits/) records its
permissions). It stops holding the first time the audit reads with a
selectively scoped token, and
[#552](https://github.com/shakenfist/development/issues/552) is
where that is fixed.

## The names it publishes

When this check fails, the repository names it reports -- private
ones included -- reach a public issue on `development`, the public
workflow log, and a 30-day artifact. Names only: no contents and no
settings.

That is accepted rather than filtered, because every resolution the
check can ask for publishes the name anyway. The excluded list in
[README.md](/components/development/audits/README/) is a public document and already names
`jenkins-private`, `performance` and `private-ci`, and the matrix in
`.github/workflows/consistency-audit.yml` is public too. Dropping
the names from the issue while keeping the count would make the
issue harder to act on without changing what acting on it discloses.

The limit of that argument is worth stating, because the case this
criterion exists for is not the same one. A repository created and
decided nowhere has its name published automatically at the next
scheduled run, before anybody has decided anything about it. The
audit shortens the delay rather than creating the disclosure, so the
reasoning still holds -- but a repository whose existence has to stay
quiet needs its scope decision recorded before it is created. If
that ever stops being acceptable, the alternative is reporting
undecided repositories by count in the issue and by name only in the
workflow log.

## Partially scoped repositories

A repository audited for a subset of the checks -- `private-ci` is the
worked example -- is decided by being in the matrix and on the excluded
list at once, which is what
[docs/consistency-audits.md](/components/development/consistency-audits/) already tells
you to do when you scope one. The "in scope for part of the audit
only" paragraph on [README.md](/components/development/audits/README/) is prose for a reader; it is
not one of the lists this check reads. A repository documented only
there would be reported as undecided, correctly: an `only_checks`
entry in `REPO_OVERRIDES` narrows what runs, it does not put a
repository in the audit.

## What this does not check

Whether a repository *should* be audited. That is a judgement about
the project, and the check makes no attempt at it: what it removes is
the third state, where nobody made the judgement either way.

It also knows nothing about repositories outside the GitHub
organisation. Projects on the private GitLab are invisible to it.

## Template

No template -- compliance is restored by editing the matrix and the
lists, which is per-decision by nature.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#scope-coverage).
