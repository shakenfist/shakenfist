# Consistency audits

Every Shaken Fist project is expected to be packaged, tested and
automated the same way. The consistency audit is what makes that an
observable property rather than an intention: it measures each
repository against a set of criteria once a week, files an issue on
the repository for each criterion it fails, closes the issue when the
criterion passes again, and publishes the result as a table in this
repository.

This page is about the audit machinery itself -- how a run works, how
to add a criterion, how to bring a repository into scope, and how to
test a change before it reaches the fleet. What we audit *for*, and
why each rule exists, is in
[`docs/audits/`](/components/development/audits/README/), one page per criterion.

## The two layers

A criterion exists in two places, and both have to agree.

| Layer | Lives in | Audience |
|-------|----------|----------|
| Specification | `docs/audits/<check-id>.md` | Humans and agents. Why the rule exists, what is checked, what it does not cover, which template implements it, and a link to its section of the compliance page. Hand-written throughout. |
| Check | `scripts/audit/checks/<family>.py` | The runner. A `Check` subclass returning `self.ok()`, `self.fail()` or `self.skip()` with a reason, or raising when it cannot measure (see [What each status means](#what-each-status-means)), registered in `CHECKS` in `scripts/audit/registry.py`. `scripts/audit-check.py` is the entry point that runs the schedule and prints the results. |

The split is deliberate. The specification is where a rule explains
itself, and it is what an agent or a person reads when they pick up an
issue, so it links the template that implements the rule. The check is
what actually measures, and it is allowed to be narrower than the
specification: some criteria have no check at all, because judging
them takes reading rather than matching. The current set is listed
under "Criteria with no automated check" at the foot of
[`docs/audits/compliance.md`](/components/development/audits/compliance/), generated from
`AUDIT_METADATA` rather than written by hand -- at the time of
writing, `test-coverage`.

That listing replaced an older tell. Every specification used to
carry its own generated table, so a criterion with no check was the
one with no `consistency-audit` marker block in its file. Moving the
tables onto one page took that away, and the page states the set
instead, which a reader can see rather than having to grep for.

Not every criterion maps to exactly one check. `workflow-standards`
decomposes into several -- runner tags, permissions, linting, and more
-- which all render into its one section of the compliance page as
separate columns.

## What a run does

`.github/workflows/consistency-audit.yml` runs weekly at 18:00 UTC on
Sunday -- early on Monday morning in Canberra -- and can be started by
hand with `workflow_dispatch`. `export-repo-config`, whose output some
checks read, still runs daily at 00:30 UTC.

The audit used to run daily. It filed and closed issues faster than the
fleet could absorb them: in September 2026 consistency fixes were the
largest single category of PR in kerbside and ryll, and crowded out the
work those repositories exist for. Weekly turns that into a small
backlog to start the working week on.

One consequence is that an issue fixed mid-week stays open until the
next run unless the fixing PR closes it with `Fixes #N` in the PR body,
which the `standards-alignment` skill in `.claude/skills/` asks for. A
closed issue is not a passing criterion, though: the issue manager only
searches open issues, so if the check still fails after the merge -- a
partial fix, or a second finding under the same criterion -- the next
run files a new issue rather than reopening the old one, and the
discussion on it is left behind. After merging such a fix, dispatch the
workflow by hand to confirm the criterion passes, which also brings the
compliance page up to date.

`Fixes #N` only closes an issue when the PR merges into the repository
the issue was filed in. A fix that lands in this repository instead --
an override, a corrected check, a new matrix entry -- closes nothing
elsewhere, so dispatch the workflow after merging it and let the run
close the issues the fix resolved.

The audit workflow has four jobs.

**1. `audit`** -- a matrix job per repository. Each leg clones the
target with `gh repo clone -- --filter=blob:none`, installs a pinned
`skillsaw` into a virtualenv, asserts that skillsaw answers at that
pinned version, then runs `scripts/audit-check.py` and uploads its
result, `audit-result-<repo>.json`, as an artifact named
`audit-<repo>`. The two later jobs download every artifact matching
`audit-*`, so that prefix is what ties a leg's result to them.

The checkout is filtered of blobs rather than shallow because
`plan-retirement` reads the history of `docs/plans/index.md` to date a
plan's status change, and a shallow checkout carries no history to
read. A filtered checkout holds every commit and fetches a blob when
something reads one, which for every other criterion is no fetch at
all: the checkout brings the blobs at HEAD with it.

Most checks read files out of the clone, several of them by asking
`git` inside it what the index holds, and one by asking it what a file
used to say. A few reach the network instead: they query the GitHub
API through `gh`, clone another repository to compare against, or
fetch a public page over plain HTTP (`audit/web.py`). That
set is `NETWORK_CHECKS` in `scripts/audit_snapshot.py`, which a test
keeps in step with the code (see [Before and after a change to a
check](#before-and-after-a-change-to-a-check)). Repository visibility
is among what they query, live rather than hardcoded, because it
changes.

The one that asks what a file used to say reaches the network too,
without belonging to that set: a blob-filtered clone holds no
historical blobs, so reading one fetches it. What that means for a
failed read is in the same section.

The skillsaw pin is deliberate, and so is the assertion next to it.
`llm-context-lint` reports what skillsaw calls an error, and skillsaw's
rule set moves between releases, so an unpinned upgrade would change the
compliance page for reasons nobody chose. skillsaw's venv is its own
and stays off `PATH`: the audit step names the binary in
`AUDIT_SKILLSAW`, so its unpinned dependencies never load into the
interpreter running the checks (see
[llm-context-lint](/components/development/audits/llm-context-lint/)).

The workflow holds two tokens, and the legs get the weaker one. The
checks read files the audited repositories control, and some run
programs over them, so the legs hold `AUDIT_READ_TOKEN`, a
fine-grained personal access token that can read every repository in
the organisation and write to none. `AUDIT_TOKEN`, which files and
closes issues across the organisation, appears only in
`manage-issues` and `update-docs`. `AUDIT_READ_TOKEN` is minted with
the `shakenfist` organisation as its resource owner, access to all
repositories, no organisation permissions, and these repository
permissions, each read-only:

* **Metadata** -- the repository itself (default branch, visibility),
  its branch rules, and the organisation's repository listing.
* **Contents** -- cloning the private repositories.
* **Actions** -- the workflows and their runs, which
  `scheduled-workflow-health` reads.
* **Administration** -- `security_and_analysis`, which GitHub leaves
  out of the REST repository answer for a caller without admin access,
  the private vulnerability reporting setting `security-policy` reads,
  and `deleteBranchOnMerge`. The REST answer leaves that one, and every
  other merge setting, out even for this token, so
  `delete-branch-on-merge` reads it through GraphQL, which answers it.

The token's resource owner must be the `shakenfist` organisation, not
the account that creates it. Created under the account, "All
repositories" means that account's own repositories: the token still
reads the organisation's public ones, as any token can, but its
Administration permission does not reach them, and the probe below
fails with "cannot see repository settings". The organisation also
refuses a fine-grained token whose lifetime is over 366 days.

The minting account's own role matters as much. GitHub returns
`security_and_analysis` only to a caller with admin access to the
repository, and a fine-grained token never exceeds its account's
access. The token is `shakenfist-bot`'s, and the bot stopped being
an organisation owner on 2026-10-30; it reads the setting now
because the bot is an organisation **security manager**, through
the `sf-security-managers` team. That role reads every repository,
writes every security alert (code scanning, Dependabot and secret
scanning, including reading leaked values and dismissing alerts)
and can change code security settings such as secret scanning and
push protection at organisation and repository level; it grants no
ruleset, environment or branch right. It is wider than the audit
needs, and it belongs to the account, so every bot token whose
scopes allow it carries that reach too. A token re-minted under an
account without the role, or the team dropped from the security
managers, fails every leg at "Check the read token". The way out
is a read-only App identity for the legs, #352.

These are enough for `release-environment-protection` too: the token
was confirmed on 2026-10-19 to read both
`environments/<name>` and its `deployment-branch-policies` without a
separate Environments permission.

Each leg checks first, with `tools/check-audit-read-token.sh`, that
the read token is set -- an unset secret is an empty string, and `gh`
with an empty `GH_TOKEN` falls back to whatever login the runner's
user holds -- and that it can see those last two settings, each the
way its check reads it. Without them `delete-branch-on-merge` would
report `error` for every repository, and `github-security` would
stop checking secret scanning without saying so, so a token that
cannot see them fails every leg instead.

`AUDIT_READ_TOKEN` is a repository secret on this repository, and a
fine-grained token always has an expiry date. The current one expires
at 2027-10-24 21:29:44 UTC (2027-10-25 AEDT). `AUDIT_TOKEN` expires
on 2027-10-25 AEDT as well, though the token list shows it only as a
date, so the two share a local day rather than an instant. One
rotation covers both; update both dates here when they are replaced.
When `AUDIT_READ_TOKEN` lapses, every leg fails at "Check the read
token" and `report-failure` files its issue pointing at the run. Mint
a replacement with the permissions above and replace the secret,
then dispatch a run of `main` to confirm it.

`AUDIT_TOKEN` is also a fine-grained personal access token, with the
`shakenfist` organisation as its resource owner, access to all
repositories and no organisation permissions. It needs two repository
permissions beyond the Metadata every token gets: **Issues**, read
and write, which covers listing, filing, editing, commenting on and
closing issues, and creating the `consistency` label; and
**Contents**, read only, because `gh issue create` reads the
repository's default branch before it creates, and on a private
repository that read needs Contents. Issues alone was enough while
the bot was an organisation owner; once it became a member on
2026-10-30 the token could no longer file in private-ci (#349), and
Contents read was added to it on 2026-10-31; audit run 41140043392
then filed there again. `update-docs` uses it only to look up the
open issues the page links to, and its checkout keeps no credential
for the code it runs to find; the page is pushed by the `push-docs`
job below, as the review-marks App. The same lifetime limit applies:
the current token expires on 2027-10-25 AEDT, the local day
`AUDIT_READ_TOKEN` does. When it lapses, `manage-issues` fails and
`report-failure` files its issue, and `update-docs` still generates
the page, and `push-docs` lands it, but each issue link `update-docs`
could not look up is rendered as `?`.

`AUDIT_TOKEN` is not a repository secret. It is an environment secret
in the `audit-write` environment, whose deployment branch policy
allows only `main`, and `manage-issues` and `update-docs` are the only
jobs that name that environment (`test_audit_workflow.py` pins both).
A repository secret goes to every run that names it, including a
dispatch of any branch; an environment secret goes only to a job the
environment admits. So a branch that edits the `main`-only condition
out of its copy of a writing job fails at the deployment check, and
one that names `AUDIT_TOKEN` in an audit leg gets an empty string. The
environment is set up once, by a repository admin:

1. Settings, Environments, New environment, named `audit-write`.
2. Deployment branches and tags: Selected branches and tags, with the
   single rule `main` (a branch rule, not a tag rule).
3. Add the token as the environment secret `AUDIT_TOKEN`. GitHub
   cannot copy a secret from one scope to another, so this means
   pasting the token again, or minting a replacement.
4. Delete the repository secret `AUDIT_TOKEN`, so that nothing outside
   the environment can name it.

Do the first three before merging a change that adds the
`environment:` lines, and the fourth after: in between, both copies
exist and the workflow works whichever one it reads. Dispatch a run of
`main` to confirm, and check that a dispatch of a branch still shows
the writing jobs as skipped. Leave out required reviewers and wait
timers: the scheduled run has nobody to approve it.

The split between jobs is also a split between hosts. The audit legs
run on `[self-hosted, static]`, a mixed pool whose long-lived VMs (see
`docs/audits/workflow-standards.md`) run every job as one user, and
only `runner.temp` is emptied between jobs. A leg can land on one of
those VMs, so the jobs must assume it does. Code an audit leg runs
-- skillsaw's unpinned dependencies, or anything an audited repository
can steer -- could leave something in that user's home directory (a
`.pth` file in the user site-packages, a `~/.gitconfig` hook) for a
later job there to run. So `manage-issues`, `update-docs` and
`push-docs` run on ephemeral `[self-hosted, vm, debian-13, s]`
runners instead: each starts from the image and is thrown away after
one job, so nothing a leg wrote reaches a job holding `AUDIT_TOKEN` or
the review-marks App's key. The image has no `gh`, so the two jobs
that use it install it from Debian first.
`scripts/tests/test_audit_workflow.py` fails if any of the three
moves back to `static`.

Within a leg, the isolation is weaker. skillsaw runs as the same user
as `audit-check.py`, so taking the token out of its environment is
defence in depth, not isolation: it could still read its parent's.
That token is `AUDIT_READ_TOKEN`, though, and the split keeps
`AUDIT_TOKEN` out of every process the legs start.

**2. `manage-issues`** -- downloads every artifact and runs
`scripts/audit-manage-issues.py`, which files, updates and closes issues. See
[Issues are the work tracking](#issues-are-the-work-tracking) below.

**3. `update-docs`** -- runs `scripts/audit-update-docs.py`, which
rewrites everything between the `<!-- consistency-audit:begin -->` and
`<!-- consistency-audit:end -->` markers in
[`docs/audits/compliance.md`](/components/development/audits/compliance/) from the same
results -- one table per criterion, linking the issues the previous job
just filed, and uploads the result as an artifact. It pushes nothing.

**3b. `push-docs`** -- runs after `update-docs`, from `main` only, in
the `review-marks` environment on its own ephemeral VM.
`scripts/commit-audit-docs.sh` commits the downloaded page, as
`shakenfist-bot`, in a fresh clone at the commit the audit ran on,
rebases it in case another push landed while the audit ran, and pushes
that one file to `main` with a token minted from the
`shakenfist-review-marks` App. The App is used because a ruleset
requiring a pull request on `main` refuses a push with
`GITHUB_TOKEN`; the script fails rather than fall back to it. It is a
separate job so that `AUDIT_TOKEN`, held in `audit-write`, and the
App's key, held in `review-marks`, are never in one job. See
[bypass-actor-identity.md](/components/development/audits/bypass-actor-identity/).

If the rebase stops -- a pull request merged during the run changed
the same lines of the page, which in practice means its hand-written
prose next to a table that also changed -- `push-docs` fails, nothing
is pushed, and `report-failure` files its issue. Nothing is lost: the
next run regenerates the tables over the merged prose, so a re-run
by hand once the cause is understood is the whole fix.

It writes that page and nothing else. The criterion specifications are
hand-written, and are in scope for whole-file human review because of
it; a generated block in one would carry a timestamp that changes
every run and no review mark could survive it.

The tables are therefore always a rendering of the most recent run.
Never edit one by hand: the next run overwrites it.

**4. `report-failure`** -- runs only when one of the above fails, and
files or updates an issue labelled `audit-failure` on this repository,
with `tools/report-audit-failure.sh`.

That last job exists because this pipeline's worst failure mode is a
quiet one. A scheduled workflow that fails emails whoever pushed last,
which is nobody's inbox in particular before anyone is up -- and while
the audit is down the tables keep displaying the previous run's
verdicts, so the audit looks healthy from the outside. In August 2026
that ran for a full day; on a weekly cadence the same failure would
last a week. Nothing retries a failed run, so the issue says how to
start one by hand once the cause is fixed.

Only a run of `main` writes anything. Dispatched on another branch
(`gh workflow run consistency-audit.yml --ref <branch>`), the audit
matrix runs that branch's checks against the whole fleet and uploads
its results as artifacts, and `manage-issues`, `update-docs`,
`push-docs` and `report-failure` are skipped. That is the way to
measure a change to the checks against the fleet before merging it.
The `main`-only condition catches a dispatch of the wrong ref; the
`audit-write` environment above is what keeps `AUDIT_TOKEN` from a
branch that edits the condition out. The read token is another matter:
a branch run needs it to measure anything, and a branch controls the
code that runs with it, so a branch can read every private repository
in the organisation. For reading, the trust boundary is push access to
this repository, as it always was. Two runs of one ref never overlap:
the second waits for the first to finish. Runs of different refs do
not wait for each other, so a branch run can never hold up or displace
the scheduled run of `main`.

## Issues are the work tracking

`audit-manage-issues.py` files one issue per failing check, on the
repository the work has to happen in, labelled `consistency` (the label
is created if missing). The body names the failing check, quotes the
detail the check produced, and links the spec file and template so
whoever picks it up has the implementation to hand. The detail and
every listed item are quoted as code spans: they are text out of the
audited repository, and as prose an `@org/team` in them would notify,
and their markdown would render, under the bot's identity.

A check whose fix is per item can carry the items as well. Returning a
`missing` list renders them as bullets under **Missing items**, and a
`findings` list under **Findings** -- the same mechanism, worded for a
check that reports things present which should not be rather than
things absent. `details` still has to stand alone, because that is what
the compliance page prints into a table cell, so it carries the count
and the guidance while the list carries the locations. The worked
examples are `review-scope-completeness` and `eol-distro`. Those two
keys are the only ones the body renders, so a list under any other
name reaches the result JSON and nobody else;
`test_every_extra_result_key_is_one_the_issue_renders` in
`scripts/tests/test_metadata.py` refuses one.

Aggregate across the fleet with:

```
gh search issues 'org:shakenfist label:consistency is:open'
```

Issues replaced a hand-maintained checklist, and should not grow one
back beside them. From February 2026 the fleet was audited by hand
against thirteen criteria in one prose file, with a list per
repository of the cleanups it needed. That audit produced most of
what the fleet's automation is built from -- the `export-repo-config`
reusable workflow and the `review-pr-with-claude` action in
`shakenfist/actions` were extracted from per-project copies during
it -- but its lists decayed in both directions at once. By August
2026 they told five library projects to adopt a pinning variant that
had been withdrawn (see
[pin-indirect-dependencies](/components/development/audits/pin-indirect-dependencies/)),
called three repositories fully compliant that the audit measured as
failing seven to eleven criteria, carried items the ordinary issue
flow had already closed, and omitted repositories that had joined the
fleet since. Each mechanism here answers one of those: a criterion is
a specification a check can measure, so its verdict is recomputed
rather than remembered; a failure is an issue on the repository that
has to change, which closes itself when the check passes; and the
check runs against a fresh clone in CI, which describes what is
committed rather than what is on someone's disk. A per-repository
to-do list kept alongside would be a second copy of this result, and
would go stale the same way.

Two properties matter when changing any of this.

**Issue titles are the idempotency key.** They are
`Consistency: <issue_title>`, from the check's `issue_title` class
attribute, built by `issue_title_for()` in `scripts/audit_common.py`
and matched exactly to decide whether an issue already exists --
exactly, because several titles are prefixes of others, and "Workflow
standards" must not close a "Workflow standards (flake8wrap)" issue.
Renaming one silently orphans every open issue for it and files a
fresh set, so treat a check's `issue_title` as an interface, not a
label; retiring the old title, described under adding a criterion
below, is what closes them. `FROZEN_ISSUE_TITLES` in
`scripts/tests/test_metadata.py` holds every one as a literal, so a
rename fails the tests until it is made there too, on purpose.
(`ISSUE_TITLES` in `scripts/audit_common.py` is a view over the
registry, not the place to change one.)

**A failed listing is not an empty one.** Each repository's open
`consistency` issues are listed once per run and matched by title in
Python. If the listing fails, that repository's issues are not managed
at all -- read as "no issues", every failing check would file a
duplicate -- and `audit-manage-issues.py` carries on with the other
repositories and exits non-zero at the end. On the compliance page the
same failure renders the repository's Issue cells as `?` rather than
`-`, which would claim that no issue is open.

**A refused write fails the run.** A create, edit or close that GitHub
refuses, or that times out, is counted, and once every repository has
been managed the script exits non-zero and names them. An issue is
closed before its closing comment is posted, so a close that fails
leaves nothing behind for the next run to post again. A failed
`manage-issues` does not hold back the compliance page: `update-docs`
runs once it has finished, whatever its outcome, as long as every
`audit` leg passed, because a refused write does not make a verdict
wrong.

**Repository renames are handled, but noisily on purpose.** Repo names
are resolved to their canonical form before searching, because GitHub's
issue search does not follow renames while issue creation does -- so a
stale matrix entry would otherwise file a duplicate on every single
run. A rename still fails the job, so the matrix actually gets
updated. If duplicates exist anyway, the oldest is kept and the rest are
closed.

**An open issue's body is regenerated on every run.** While a check
keeps failing, its issue's body is re-rendered from the latest result
and rewritten with `gh issue edit` whenever it differs, so the counts,
the per-item lists and the spec links stay current rather than
remaining the snapshot taken at filing. `body_is_current()` in
`scripts/audit-manage-issues.py` ignores CRLF line endings and
whitespace at the start or end of the whole body, which GitHub
introduces without the content changing, so an unchanged result edits
nothing. Any other difference, including trailing whitespace on a line
inside the body, is an edit.
Hand edits to a body are not preserved -- anything worth saying to the
next reader belongs in a comment.

**A criterion's issues can be withheld.** `ISSUES_WITHHELD` in
`scripts/audit-manage-issues.py` names criteria whose verdicts are
reported but whose issues are not filed: the check runs, the result
JSON and the compliance page carry its `fail`, and neither the create
nor the body rewrite happens. Every entry states why and names what
clears it, because an unexplained one cannot be told from a hidden
failure, and a run prints a line per withheld check giving the verdict
and the reason -- in a dry run too, and in the same words, so the
rehearsal still describes the run it rehearses. Only the filing is held
back: a later `pass` or `not_applicable` still closes an issue that
somebody filed by hand, and a duplicate of one is still closed. Use it
for a criterion that measures something real which nothing can act on
yet. `only_checks` in `scripts/audit/repo.py` is the other tool and a
different statement -- that a repository is outside the criterion
altogether, rather than failing it with the work queued.

### What each status means

Every result carries one of four statuses. The first three are
verdicts about the audited repository; the fourth is a statement about
the audit.

| Status | Means | Effect on the criterion's issue |
|--------|-------|---------------------------------|
| `pass` | The repository meets the criterion. | Closes an open one. |
| `fail` | The repository does not, and `details` says how. | Files one, or refreshes the open one's body. |
| `not_applicable` | The criterion does not apply here, for the reason in `details`. | Closes an open one. |
| `error` | The audit could not reach a verdict. | None. |

A check that starts passing closes its issue. A check that becomes
`not_applicable` closes it too: "we decided this does not apply" and
"this now complies" are both reasons not to keep a work item open.

That is why a criterion must not answer `not_applicable` for a file
it was told is there and could not read. `Repo.props` and
`Repo.exists()` ask whether a name is occupied; `Repo.read()` asks
whether the audit will read what occupies it. A check that gates on
the first and then reads is reading in a state where the two can
disagree -- a directory called `pyproject.toml`, a file over the 2 MB
cap, a file that cannot be opened -- and six such sites, one in each
of six criteria, used to report that with the same `skip()` as the
absent case, saying the repository is not the kind of repository the
criterion is about and closing its issue on no evidence.
`Check.unreadable(repo, path)` is the verdict to return instead, and
`DeclaredReadsAreGuardedTest` in
`scripts/tests/test_containment.py`'s sibling
`scripts/tests/test_audit_seams.py` refuses the old shape at review
time.

It is a `fail` and not an `error`, which is worth stating because
development#472 asked for the opposite. `error` is for a tool that
did not answer, and a non-transient one fails the whole leg (see
below), which holds the fleet's compliance page back -- so raising
would let any audited repository do that by committing a directory
with the right name, which is audited content steering the audit, the
thing `scripts/tests/test_containment.py` exists to prevent. And no
verdict is missing: an unreadable file is the audited repository's own
content, so there is something true to say about that repository, and
an issue on it is where the finding belongs.

A dangling symlink and a symlink out of the checkout are not in that
gap. `exists_within()` resolves and follows, so the properties call
those absent too and the criterion skips at its first gate, which is
the right answer.

`error` means the audit failed rather than the repository, and it is
not a verdict: it touches no issue either way. Filing one would blame
the audited repository for a bug in the audit, and closing one would
read as the repository having fixed it. A check never returns it.
`registry.run_check()` reports it for a check that raised -- one
raising criterion costs that criterion rather than all of them for
the repository -- and prints the traceback to the audit step's log.
The leg then fails on its *Fail if any check raised* step
(`scripts/audit-raised.py`), after the results are uploaded, so
`manage-issues` still manages every other criterion for that
repository while `report-failure` makes the bug visible and
`update-docs` holds back the compliance page until it is fixed.

**When a check's own tooling fails, the status is `error`.** That
covers the GitHub API returning an error, `git ls-files` failing
(`audit.files.tracked_paths()` returning `None`), a clone failing,
and a subprocess timing out. The check has learned nothing about the
repository, so it has no verdict to give: it raises, and
`run_check()` reports `error`. It does not return `self.fail()`, and
it does not return `self.skip()`. Each of those is a claim about the
repository. A `fail` files an issue on it, under the bot's identity,
for an outage on our side. A `not_applicable` closes the issue it
already has, and does so for every repository the outage reached at
once. The line is whether the tool answered: an answer is evidence a
verdict can rest on, including an answer that the thing asked about
does not exist, while a failure to answer is not.

The exception a check raises for this is `audit.check.ToolFailure`,
whose message becomes the `details` of the `error` result -- so it
says what could not be asked and why, without the traceback a bug
gets, and the result carries `tool_failure: true`. Three helpers raise
it so a check does not have to: `require_tracked_paths()` in
`audit/files.py` for the index, `answer()` and `api_answer()` on the
GitHub client for a call whose every failure is GitHub not answering,
and `run_tool()` in `audit/check.py` for any other subprocess, which
raises for a timeout or a tool that cannot start and leaves the exit
status to the caller, since only the caller knows which statuses are
answers. `check-audit-smoke.py`, which runs in CI without a token,
excuses a `tool_failure` from the checks that ask GitHub and nothing
else.

The scheduled run excuses slightly more than that, for a reason the
smoke run does not have. *Fail if any check raised* prints a workflow
warning and does not fail the leg for a `tool_failure` from a check in
`NETWORK_CHECKS`, and also for one the raise site marked transient
(`transient_tool_failure()` in `scripts/audit_snapshot.py`). A failed
leg holds back the compliance page for the whole fleet, which one
transient 502, reset or rate limit in one repository is not worth. The
page shows that cell as a check error saying what could not be asked,
and the criterion's issue is left as it was. An outage that lasts is
not hidden by this. A token that has expired or lost access fails
every leg at *Check the read token*, before anything is measured. A
tool failure from any other check is the runner's own git, skillsaw or
`review-tracking.py` not answering, which the next run would meet too,
so it still fails the leg.

The mark exists because a criterion can read a remote without its
verdict depending on one, and only the raise site knows which of its
reads did. `plan-retirement` is the case. Its verdict comes from the
tree and from this repository's own history, so it is held to the
byte-for-byte comparison and stays out of `NETWORK_CHECKS` -- but it
reads a historical `docs/plans/index.md` with `git show`, and the
scheduled run clones with `--filter=blob:none`, where that read
fetches the blob from the promisor remote. So `ToolFailure(...,
transient=True)` is raised for that read and for the walk budget it
can exhaust, and not for the seven other things that can go wrong in
the same function: a shallow checkout, a failed `git log`, a tree
listing, the read cap. Marking the criterion by id instead would
excuse all of them, so a clone step regressing to `--depth 1` would
warn and pass on every leg of every run while the criterion reported
`error` fleet-wide -- stage 4's "a broken audit looks like a healthy
one", exactly.

The tests call `run()` directly and assert a verdict, so a check that
raises unexpectedly still fails them. A test of a tool-failure path
asserts that `run()` raises ToolFailure instead, with
`CheckTestCase.assert_tool_failure()`.

## Why the checker is shaped this way

`ARCHITECTURE.md` lists the modules of `scripts/audit/`. This is why
they are those modules, so that a change to the package does not undo
a choice it did not know had been made.

**Three classes, and no more.** `Check`, `Repo` and `GitHubClient`
are the only types, because each holds something that otherwise had
nowhere to live. `Check` holds the id, written once rather than as a
string literal in every result. `Repo` holds the cached reads.
`GitHubClient` holds a fake response, and it is the one that paid for
itself: before it existed, every check that queried the GitHub API was
untested, because there was nothing to substitute for `gh`. Everything
else is a module-level function and stays one. `mask_source()`,
`evaluate_merge_queue_rules()`, `split_runner_labels()`,
`blank_generated_blocks()` and their kin are the most testable code in
the package. Turning them into methods to tidy a diagram would make
their tests worse.

**Modules by specification family, not one file per check.** The
checks in a family share their parsing: the runner checks share label
parsing, and the LLM-document checks share heading iteration. One file
per check would scatter that across dozens of modules. Parsing used by
more than one module lives in `audit/text/`. That is also how a family
too long to review in one file is divided: the plan criteria are several
modules, and share the index reader in `audit/text/plan_index.py` and
the containment rules in `audit/plan_files.py` rather than importing
from each other. `audit/text/` also holds reading split out of a check
module for size alone: `audit/text/fork_jobs.py` has the one consumer,
`fork_lanes.py`.

**`scripts/audit-check.py` is a shim at its old path.** The workflows,
`README.md` and these documents name it by path, so it keeps the path,
the arguments and the JSON. Its hyphen means it cannot be imported,
which is why the implementation is a package beside it rather than the
script itself. `scripts/audit_common.py` survives for the same reason:
`audit-manage-issues.py` and `audit-update-docs.py` import the same
names from it as before, now views over the registry.

**Some criteria have neither `applies()` nor a `skip()` path, on
purpose.** They are pass-or-fail: every repository in scope is held to
them. A reviewer looking for a lost `not_applicable` guard should not
read their absence as one. When the checks moved into classes, seven
such criteria were checked against the tree from before the move.
None had ever reported `not_applicable`, so no guard had been dropped.

## Adding a criterion

Six files, all in this repository. This is the one list of them:
`PUSH-AUDIT.md` and `AGENTS.md` link here rather than keep their own,
so a step added to it reaches both.

1. **`scripts/audit/checks/<family>.py`** -- add a `Check` subclass to
   the module whose specifications it belongs with. It declares what it
   is as class attributes -- `id`, `spec`, `issue_title`, an optional
   `template`, and a `column` heading when it shares a specification
   page with another criterion -- and implements `run(repo)`, returning
   `self.ok()`, `self.fail()` or `self.skip()`.

   Put the applicability test in `applies(repo)` rather than at the top
   of `run()`. The scheduler asks the cheap question first, which is
   what lets a repository scoped by `only_checks` skip a criterion
   without paying for it -- several of them query the GitHub API, and
   on a private repository those calls fail for reasons that say
   nothing about compliance. The line is what the question costs:
   applicability that is cheap to answer -- a file's presence, the
   repository's identity, how it is scoped -- belongs in `applies()`,
   while a `not_applicable` that only the measurement itself can
   establish is reported from `run()`, which is why there are far more
   `skip()` calls than `applies()` definitions. `BypassActorIdentity`
   is the case where the two cost the same: answering whether it
   applies needs the environment and branch-rules reads the verdict
   needs, so an `applies()` would either make those calls twice or
   cache them for a `run()` that may never ask. Where a criterion
   decides in `run()` for a reason like that, say so in its docstring.

   Read the audited repository through the helpers rather than around
   them. `audit.files.tracked_paths(path, *pathspec)` is how to ask git
   what the index holds: it lists with `-z`, because `git ls-files`
   otherwise C-quotes any non-ASCII path into a name that opens
   nothing, and it returns `None` for a listing that failed, which is
   not the same answer as an empty index. `repo.read()` is how to open
   a repository file, and the only way: it returns `None` for anything
   that is not a regular file inside the checkout once symlinks are
   followed -- a dangling link, a directory, a link out of the clone,
   a device -- and for anything over `READ_MAX_BYTES` (2 MiB), so none
   of them is raised on, followed or read in part. `repo.isfile()`
   asks the same question without wanting the content,
   `repo.exists()` allows a directory but not a link out of the clone,
   and `repo.workflows()` lists only workflows `repo.workflow()` will
   read. A tree walk hands what it finds to `repo.read()` through
   `repo.relative()` rather than opening it.
   `scripts/tests/test_containment.py` runs every scheduled check with
   the files it read replaced by links out of the checkout, dangling
   links and directories, and fails on any `open()` of the checkout
   that did not come through that one guard. It also parses the
   package for any call that opens a file -- `open()`, `os.open()`,
   `Path.read_text()` and the like -- outside a short allowlist, which
   covers the branches no fixture reaches. A read is decoded as UTF-8
   whatever the runner's locale.

2. **`scripts/audit/registry.py`** -- register the instance in
   `CHECKS`, beside the rest of its family. That list is the order the
   results are reported in, and there is no second table to add the id
   to.

3. **`scripts/tests/test_<family>.py`** -- tests beside the check. Start
   with one suite per family; once a family's suite has grown past what
   a whole-file review can usefully re-read, split it by check or by the
   aspect of a check a suite reads, each named for what it covers. The
   plans family is the worked example: `test_plan_audit_phase.py`,
   `_headings.py` and `_index.py` for one check, `test_plan_retirement.py`
   and `_clock.py` for another, `test_plan_source_references.py` shared
   by two checks that read the same files, and `test_plans.py` left
   holding plan-index. Those last two are named for the family and a
   sibling check rather than for what they cover: `test_plans.py` because
   plan documents and `PLAN-TEMPLATE.md` point at it, the shared suite
   because both checks read the same files through the same walk.
   Scaffolding several suites share goes in a
   `*_fixtures.py` module, which discovery does not collect; a `test_*`
   method written into one fails
   `test_no_module_discovery_skips_defines_a_test` in
   `scripts/tests/test_hooks.py`. Follow the `CheckTestCase` convention in
   [Testing a change](#testing-a-change). A criterion no test module
   instantiates fails
   `test_every_check_is_reachable_from_a_test_module` in
   `scripts/tests/test_metadata.py`. A family whose suite is too long
   to review in one sitting has a module per check or closely related
   group of them instead, as `ci_workflows` does; what several of those
   share goes in a `<subject>_fixtures.py` beside them.

4. **`docs/audits/<check-id>.md`** -- the specification, following the
   structure in `docs/audits/README.md`. Under `## Projects`, link
   `compliance.md#<check-id>`; the section appears there at the first
   run. Do not add a `consistency-audit` marker block -- the tables
   live on the compliance page so that every specification stays
   reviewable, and `test_audit_update_docs.py` fails on a marker in a
   spec.

5. **`docs/audits/README.md`** -- a line for the specification in the
   criterion index. `test_every_spec_file_is_named_in_the_index` in
   `scripts/tests/test_audit_update_docs.py` fails on a spec the index
   does not name.

6. **`scripts/tests/test_metadata.py`** -- the criterion's lines in
   `FROZEN_METADATA` and `FROZEN_ISSUE_TITLES`, its id in
   `FROZEN_CHECK_ORDER`, and a line in `FROZEN_COLUMN_NAMES` when
   it declares a `column`. `test_check_order_matches_the_frozen_list`
   fails on a check `FROZEN_CHECK_ORDER` does not name, the same way
   the other frozen tables fail on an unlisted criterion. Why these
   are frozen is below.

A criterion that reaches the network needs one more line: its id in
`NETWORK_CHECKS` in `scripts/audit_snapshot.py`. `NetworkCheckListTest`
fails until it is there, and
[Before and after a change to a check](#before-and-after-a-change-to-a-check)
says what the list is for.

A criterion that reads a remote *without* its verdict depending on one
-- a blob out of history in the filtered clone, say -- stays out of
that list and marks the failures that can be the remote's instead:
`raise ToolFailure(..., transient=True)`, or `run_tool(...,
transient=True)` for a call whose timeout would be the remote's. Mark
only those; the same function's local failures have to keep failing
the leg. The same section says why.

`AUDIT_METADATA` and `ISSUE_TITLES` in `scripts/audit_common.py`, and
`COLUMN_NAMES` in `scripts/audit-update-docs.py`, are views over the
registry rather than tables to update. There is no longer a way to
schedule a criterion that is missing from one of them.

They are still an interface, though, which is why
`scripts/tests/test_metadata.py` freezes all three as literals. An
issue title is the idempotency key for filing and closing: renaming one
orphans every open issue for that criterion across the fleet. Adding a
criterion adds a line to the frozen table; changing an existing line is
meant to be difficult.

Removing a criterion orphans its issues the same way: no later run
measures it, so nothing would ever close them. Retire it instead, in
one commit:

1. Delete the check -- its class, its line in `CHECKS`, its lines in
   the frozen tables, its specification and its row in
   `docs/audits/README.md`.
2. Add its `issue_title`, spelled exactly as it was and without the
   `Consistency: ` prefix, to `RETIRED_ISSUE_TITLES` in
   `scripts/audit_common.py`.

Every later run of `audit-manage-issues.py` closes any open issue
carrying a retired title, with a comment saying the criterion was
retired. Leave the entry in place afterwards: it costs one comparison
per repository, and a repository whose audit leg failed on the first
run after the retirement is closed on a later one. Retirement only
reaches repositories still in the audit matrix, since it runs over
each run's results: issues in a repository dropped from scope have to
be closed by hand, as its live criteria's issues do. A retired title can
never be filed again by a live criterion, and
`RetiredIssueTitlesTest` in `scripts/tests/test_metadata.py` fails if
one is. Renaming a title safely is the second step on its own: change
the `issue_title` and its frozen line, retire the old spelling, and the
next run closes the old issues and files under the new title.

The column heading is the part with history. Before it was a class
attribute it was a fifth file to remember, and forgetting it broke the
2026-08-12 run: `review-marks-pre-commit` joined the workflow-standards
specification without a heading, and rendering crashed *after*
rewriting every `docs/audits/*.md` but before committing any, so the
whole fleet's tables silently stayed a day stale. Three things now
stand between that and a repeat. `column_name()` prints an ugly
heading and a warning rather than raising, because a run that
publishes a bad label beats a run that publishes nothing;
`test_multi_check_specs_have_a_heading_for_every_check` in
`scripts/tests/test_audit_update_docs.py` fails on the omission; and
`test_criteria_sharing_a_spec_page_all_declare_a_column` in
`scripts/tests/test_metadata.py` fails on it from the other direction,
reading the registry rather than the documentation.

A new criterion does not require a re-audit of anything else, and does
not require touching any project repository. The next run measures it
everywhere and files the issues; dispatch the workflow by hand if you
want to see that before Monday.

## Bringing a repository into scope

Add it to the matrix in `.github/workflows/consistency-audit.yml`,
and in `docs/audits/README.md` add it to the in-scope list and remove
it from the excluded list.

Adding a repository subjects it to every check at once, and every
failure becomes an issue on the next run. Check what that would file
before you commit:

```
python3 scripts/audit-check.py --repo-path ~/src/shakenfist/<repo> \
    --repo-name <repo> --github-org shakenfist
```

Fix what you already know will fail before the matrix change rather
than after it. A repository whose default branch is still `main`
fails `default-branch-naming`, so onboarding it first files an issue
on the next weekly run and leaves it open until the run a week later
closes it -- a week of noise that reads as the audit having broken
rather than as work waiting. Rename the branch through
GitHub's rename endpoint rather than creating `develop` and deleting
`main`: the rename moves the default branch and retargets any open
pull requests in one operation.

Repository properties that cannot be detected from a clone -- docs-only
repositories, repositories where Python is incidental -- are declared in
`REPO_OVERRIDES` in `scripts/audit/repo.py`.

A repository that should be audited for some checks but not others
takes an `only_checks` list in the same place. `private-ci` is the
worked example: it is internal tooling and exempt from the conventions,
but it vendors sfui, and a vendored copy drifts silently. The list is
expected to grow as a repository adopts more of the fleet's
conventions -- private-ci started at `sfui-vendor` alone and picked up
the four plan criteria when it adopted the plan template and index --
so widening it is a normal edit rather than a sign the scoping was
wrong. Each addition is still a decision that has to be stated in the
comment above the override, and checked against a real clone first.
Checks outside the list report `not_applicable` **with a reason**
rather than being omitted -- `audit-update-docs.py` renders a check it cannot find as
`unknown`, and "we decided not to" must not read as "we did not
measure".

A scoped repository does not follow the steps above. It goes in the
matrix, but stays *off* the in-scope list in `docs/audits/README.md`
and *on* the excluded list on the same page: both statements are true
of it, because it is excluded from the conventions and audited for a
few criteria anyway.
`test_matrix_matches_the_documented_scope` in
`scripts/tests/test_registry.py` subtracts the scoped repositories before
comparing, so onboarding one the way the steps above say will fail that
test.

## Testing a change

The full gate, which `ci.yml` also runs on every pull request:

```
pre-commit run --all-files
```

The scripts are standard library only and run on whatever `python3`
is on the path, which has to be Python 3.11 or later: the audit and
`review-tracking.py` read TOML with `tomllib`, which 3.11 added to the
standard library. That floor applies to a local run and to the
runners the workflows use alike, and an older interpreter fails at
import rather than measuring anything.

Every test suite lives in `scripts/tests/`, including the suites for
the scripts around the package -- `test_review_tracking.py`,
`test_audit_update_docs.py`, `test_audit_snapshot.py`,
`test_check_audit_smoke.py`, `test_manage_issues.py`,
`test_audit_clis.py`, `test_issue_fix_extraction.py` and
`test_audit_seams.py`. They sat in `scripts/` until there were two
directories with no rule telling them apart. A suite written anywhere
else is a suite no hook runs, and `SuiteLocationTest` in
`scripts/tests/test_hooks.py` fails on one.

A test whose subject is a *document* rather than a check goes in
`test_plan_documents.py`: a tripwire asserting that `PUSH-AUDIT.md`,
a canonical file under `templates/shared-blocks/`, or a plan file
that copies one still says what some other code or a convention
rests on, whose failure means the prose was reworded rather than that
a criterion regressed. It is the one suite named after neither a
check module nor a script, because the alternative is each tripwire
landing in whichever criterion's suite happened to want it first.

It also validates the shared blocks embedded in this repository's own
`PUSH-AUDIT.md` and `PLAN-TEMPLATE.md`, with the function and required
lists their criteria use, because the audit smoke run in CI does not
assert verdicts. A block bumped without re-embedding it here fails
the pull request.

A test whose subject is a check stays with its check, which is what
a `CheckTestCase` or a `Repo` nearly always means. The subject
decides it and not the instrument: a tripwire may build a fixture
tree to run a command the document spells, as
`PushAuditPlanReferenceGrepTest` does, and the fixture is then how
the document's claim is tested rather than the thing being tested.
Read the other way round -- as "no fixture tree" -- this rule would
evict that class from the suite it was written for, and put
`PlanSharedBlocksDeploymentTest`, which runs `plan-shared-blocks`
against this repository, somewhere it does not belong either.

The issue scripts are tested against `FakeIssueTracker` in
`scripts/tests/fake_issues.py`, which answers their `gh` invocations
out of an in-memory tracker and records every write, so a test asserts
what a run would do to a repository's issues rather than which helper
it called.

Two `local` pre-commit hooks run them. `audit-package-tests` discovers
the directory and runs all of it, on a change to any Python file under
`scripts/`, anything under `tools/` or `templates/`, a workflow,
`.pre-commit-config.yaml` or any `.md`. `review-tracking-tests` runs
that one suite again on every commit, whatever it touches: it is the
only hook with `always_run`, because it asserts properties of the
whole tree and a review-only commit matches nothing the other pattern
names. A commit that matches both runs that suite twice. The patterns
themselves are in `.pre-commit-config.yaml`, which is the authority
when this paragraph and it disagree.

One module at a time, which is quicker while iterating, and each runs
standalone:

```
python3 -m unittest discover -s scripts/tests -t scripts
python3 scripts/tests/test_review_tracking.py
python3 scripts/tests/test_plan_retirement.py
```

A test for a check subclasses `CheckTestCase` from
`scripts/tests/base.py` rather than building its own fixture and
assertion scaffolding. It provides `self.fixture`, a `FixtureRepo`
over a throwaway checkout (`write()`, `write_all()`, `workflow()`,
`workflows()`, `init_git()`, `commit()`, `commit_files()`);
`self.fresh_fixture()`, which replaces it with an empty one;
`self.check(**props)`, which runs `check_class` against the fixture
with repository properties supplied directly rather than detected;
`check_args=` on `self.check()` for the five checks whose
constructors take an argument (`PushAudit`, `PlanTemplate`,
`PlanSharedBlocks`, `MergeProcess` and `SfuiVendor` -- a set
`ContractTest` pins against the registry, so a sixth cannot appear
without this sentence failing); and the
`assert_pass(result)` / `assert_fail(result, containing=)` /
`assert_skip(result, containing=)` triple in place of a bare
`assertEqual` against `result['status']`. A class that tests a pure
helper rather than a `Check` subclass -- a regex, a parsing function,
a spec-page comparison -- correctly does not use it; it stays a plain
`unittest.TestCase`, since there is no check to run and nothing
`CheckTestCase` would add. A class that is on `CheckTestCase` may
still build a directory of its own for the methods in it that test a
pure helper, as `OrphanSkillMarkdownTest` and
`FuzzNightlyReporterTest` both do: that is this rule applied per
method, not scaffolding that escaped it.

`testscenarios` was weighed as the deduplication mechanism and
rejected. Nothing in the fleet uses it, it depends on `testtools`,
which [PLAN-stestr-testtools.md](/components/development/plans/PLAN-stestr-testtools/) is
blocked on pinning around, and these scripts are standard library
only. The stdlib `subTest` already does the parameterisation and is
what the suites use.

Moving a class onto `CheckTestCase` removes duplicated scaffolding,
not bulk, and no reduction in these files' length should be expected
of it. Measured over the migration of September 2026 (figures are
from then, not today's), which moved 30 classes across and cut the
suite's `TemporaryDirectory()` sites from 112 to 21, while
`test_plans.py` fell 35 lines and `test_packaging.py` 129. The count
of per-class `_check` helpers went *up* over it, 20 to 24, on purpose:
each migrated class keeps one thin helper holding what a compliant
fixture looks like for its criterion, and what the migration deleted
is the tempdir, the `makedirs` and the write loop underneath that. A
long suite is shortened by splitting it along the seam its criteria
already give it, which is also the only thing that reduces what a
whole-file review has to re-read.

A test that mutates a **real** shipped workflow or template, rather
than a fixture, derives the reference it substitutes instead of
writing it out: `current_ref(text, action)` for the reference, or
`uses_clause(text, action)` for the whole `uses:` clause including
any trailing comment, both from `scripts/tests/base.py`. The fleet
Renovate preset carries `helpers:pinGitHubActionDigests`, so every
third-party `uses:` in a repository that extends it becomes a sha
with a comment, and the digest then moves on each monthly CI-tooling
update. A hard-coded `uses: actions/checkout@v7` stops matching the
day the pin lands, and a hard-coded sha stops matching the month
after; five such tests broke here when the pin arrived, and a sixth
had an adjacency assumption rather than a literal. Substituting only
the reference is the near miss to avoid: it leaves the file's own
`# v7` behind, so whether a fixture carries a comment depends on
whether the shipped file is pinned yet -- `uses_clause()` exists for
that case. Both raise `RefNotFound`, an `AssertionError` subclass,
rather than returning the action or None: a substitution that finds
nothing would otherwise pass while measuring nothing.

Two conventions in `write_all()` are worth knowing before writing a
fixture. A `None` content means the file is *absent* and is skipped;
an empty file is spelled `''`. Both readings were in use before the
helper existed, and absence is the one that fails silently if a
caller guesses wrong -- a check that distinguishes a missing file
from an empty one would quietly pass. And a helper that runs the
check more than once in a single test method must rebuild the
fixture first, by calling `self.fresh_fixture()`, or the first
call's files are still on disk for the second.

A criterion that reads git history needs a fixture with one, and
`commit_files({path: content}, message, when=)` is a revision of it:
it writes the mapping and commits it, dated `when` if given, which
sets the author and the committer date together. A check reading an
age out of the history has to be handed commits that are not all a
moment old, and `plan-retirement`'s cases are built around the
ninety-day boundary, so they pass git the raw `<seconds> <offset>`
form computed from the same clock the check reads rather than a
formatted date.

A fixture's git commands must not inherit the environment of a
`git commit`. Git exports `GIT_INDEX_FILE` and similar variables to
its hooks, and a pre-commit hook runs these suites. A fixture
`git add` that inherits them writes into the outer repository's
index, not the fixture's, so the next commit records fixture files.
`FixtureRepo` does not clear these variables itself. The hook is safe
only because discovery imports `test_review_tracking.py`, which
deletes every `GIT_*` variable from the process as it loads. A single
fixture suite run on its own under a hook is not protected. Moving the
scrub into `scripts/tests/base.py` is
[#501](https://github.com/shakenfist/development/issues/501).

The tests cover the machinery, not what a check *decides* about a real
repository. Test that half against local clones:

```
mkdir -p /tmp/results
python3 scripts/audit-check.py --repo-path ~/src/shakenfist/<repo> \
    --repo-name <repo> > /tmp/results/audit-result-<repo>.json
python3 scripts/audit-manage-issues.py --results-dir /tmp/results/ --dry-run
python3 scripts/audit-update-docs.py --results-dir /tmp/results/ \
    --no-issues --page /tmp/compliance.md
```

Always pass `--dry-run` to `audit-manage-issues.py`. Without it the
script creates, edits and closes real issues on real repositories.

Run them from the root of this repository, and pass `--page` as well,
as above. A locally generated page only covers the repositories you
fed it, so it is never what you want to keep, and without `--page` the
script rewrites the real `docs/audits/compliance.md` in place. A
`--page` that does not exist yet is seeded with a copy of the real
page, because the generated block is spliced between markers the
hand-written page carries; an existing one, such as the output of an
earlier run, is rewritten.

Do not discard a stray result with `git restore docs/audits/`. Every
other file in that directory is hand-written, and a `git restore` of
the directory throws away whatever you were editing along with the
generated page.

### Before and after a change to a check

The tests and a one-repository run both answer "does this do what I
meant". Neither answers "does everything else still say exactly what
it said yesterday", and that is the question that matters when a
change touches shared code: a `details` string is published to
`docs/audits/compliance.md` and into the body of every issue filed
fleet-wide, so a rewording is a fleet-wide diff that no test fails on.

Capture a baseline before the change, and compare after it:

```
tools/audit-snapshot.sh ~/src/shakenfist /tmp/snap/before
# ... make the change ...
tools/audit-snapshot.sh ~/src/shakenfist /tmp/snap/after
tools/audit-snapshot.sh --diff /tmp/snap/before /tmp/snap/after
```

The capture takes about forty seconds for a dozen clones. It audits
every checkout in the directory, skipping git worktrees, and strips
the `timestamp` field so that two runs of an unchanged tree compare
equal. `--diff` exits non-zero if anything differs and prints the
status and details on both sides.

The checks in `NETWORK_CHECKS` in `scripts/audit_snapshot.py` reach
the network, so they can differ between two runs because something
outside the tree moved -- a repository setting, a workflow run, a new
repository in the organisation -- rather than because the code did.
They are reported under their own heading and do not affect the exit
code. Read the list there rather than from a copy on this page, which
is how this paragraph once fell two checks behind.

`mach33labs-homepage` and `mach33labs-package-urls` also read
mach33labs.com's sitemap, which is not recordable yet: `run_all_checks()`
takes a `web=` client so a harness can hold it still.

The API checks among them could be compared exactly. Recording `gh`
responses on the first run and replaying them on the second would
remove anything outside the tree from the comparison.
`RecordingGitHubClient` in `scripts/audit/github.py` can do that, but
the harness does not use it yet:
[#502](https://github.com/shakenfist/development/issues/502).
`sfui-vendor` would stay advisory even then. It does not read a
response. It clones the canonical sfui repository and runs that
repository's `tools/vendor.sh` against the result, and recording a
working tree is a different problem from recording a response. It has
the seam it needs already: `canonical_url` is a constructor argument,
and `SfuiVendorTest` drives the check against a local fixture
repository.

`NetworkCheckListTest` in `scripts/tests/test_audit_snapshot.py`
keeps the list honest. It takes the schedule from `CHECKS` in
`scripts/audit/registry.py`, and for each check follows its class
body, its base classes and the helpers it calls under
`scripts/audit/`, looking for the GitHub client (`_github()`,
`repo.github`, `GhCli(`), the web client (`repo.web`) or a `git clone`. It fails if the set it
derives differs from `NETWORK_CHECKS` in either direction, so a check
that grows a GitHub call has to join the list, and one that loses its
last call has to leave it.

The snapshots are not committed. Generated JSON under `scripts/` or
`docs/` would land in review scope and sit permanently stale in the
review queue; a scratch directory and a repeatable command give the
same guarantee without that.

`ci.yml` also runs the audit against this repository as a smoke test,
via `scripts/check-audit-smoke.py`. Linting cannot reach the scheduled
workflow's runtime assumptions -- the 2026-08-20 outage was a bare
`pip install` meeting a runner that enforces PEP 668 -- so the smoke job
asserts the audit *measured* rather than that it approved. Which checks
fail against this repository is not its business; several fail here by
design. A check reporting `error` has not measured anything -- it
raised -- so the smoke job fails on one, as the scheduled run's
`audit-raised.py` step would.

## Related

- [`docs/audits/README.md`](/components/development/audits/README/) -- what we audit for: the
  criterion index, and which repositories are in scope, excluded, or
  scoped to part of the audit.
- [`ci-review-automation.md`](/components/development/ci-review-automation/) and
  [`automated-pr-review.md`](/components/development/automated-pr-review/) -- the review
  automation several criteria check for.
- [`code-review-tracking.md`](/components/development/code-review-tracking/) -- human review
  tracking, which the `review-coverage` criterion measures.
- [`templates.md`](/components/development/templates/) -- when a template becomes a caller
  of `shakenfist/actions` and when it stays a copied template, and
  which criteria hold each case.
- The `standards-alignment` skill in `.claude/skills/` -- bringing a
  repository up to these standards, one change per commit.
