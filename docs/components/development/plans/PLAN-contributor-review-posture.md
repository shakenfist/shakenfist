# Contributor review posture

## Prompt

Before responding to questions or discussion points in this
document, explore this repository thoroughly. Read the relevant
files and ground your answers in what they actually say. Do not
speculate about the repository when you could read it instead.
Flag any uncertainty explicitly rather than guessing.

There is no application code here. The artifacts are the audit
specifications in `docs/audits/`, the tooling in `scripts/` that
measures them, the templates in `templates/` that the rest of the
fleet copies, and the workflows that run all of it every week
against every Shaken Fist repository.

Consult `AGENTS.md` for the conventions and the invariants that
are not visible in the code, and `ARCHITECTURE.md` for the shape
of the system. `docs/consistency-audits.md` is the reference for
what a run does, how to add a criterion, how to bring a
repository into scope, and how to test a change before it reaches
the fleet -- read it before changing anything under `scripts/` or
`docs/audits/`. `docs/code-review-tracking.md` covers the review
tooling, and `PUSH-AUDIT.md` is the pre-push review runbook that
every plan's final phase runs.

Two things make planning here different from planning in a
repository that holds a product, and both should shape any plan
written from this template:

* **The blast radius is other people's repositories.** The weekly
  workflow files and closes GitHub issues fleet-wide. A change
  that is merely wrong does not produce a red build; it produces
  issues in ten repositories, or silently closes ones that should
  have stayed open. Always pass `--dry-run` when running
  `audit-manage-issues.py` by hand.
* **This repository is in its own audit matrix.** A standard we
  exempt ourselves from is a standard we stop noticing the cost
  of. A change to a criterion is a change we are measured against
  on the next run, so a plan should say how many repositories --
  including this one -- it newly fails.

**In this plan.** This file is public, and its subject is named
external contributors -- people outside the project, who can read it.
The record this plan designs is therefore private by construction, and
this file names nobody: no GitHub login, no assessment of one, and no
example drawn from a real review goes into this document, into any
other document in this repository, or into a test fixture. A step that
needs to refer to a contributor says "the returning contributor", and
a fixture uses a placeholder such as `example-contributor`.

The distinction the design has to hold is between *how much we
explain*, which is a review setting and ours to record, and *what we
think of somebody*, which is not. The first is the same kind of fact
as a log level. The second is a dossier, it would be written about a
private individual without their knowledge, and discovering one in a
public repository is the single most likely way this work could cost
the project a contributor. The difference between them lives almost
entirely in what the record is permitted to contain, so design the
fields such that the second cannot be written rather than relying on
whoever fills them in.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

**In this repository.** Plans here keep their phases as sections
inside the master plan rather than as separate phase files, and
the Execution table's `Plan` column is dropped accordingly;
`docs/plans/index.md` says so. The shared convention above is the
fleet default, and a plan large enough to want phase files should
use them rather than argue with the block.

## Situation

`MERGE-TEMPLATE.md` opens by setting a teachy level: how much of the
reasoning behind a finding gets written out for the contributor, and
how many rounds of that we are willing to spend. Three repositories
now carry the template -- shakenfist/ryll, shakenfist/shakenfist and
shakenfist/client-python-k3s -- and in all three the level is recorded
in `REVIEW-STATE.md`.

That file is the wrong place for it, in a way that is structural
rather than accidental:

* **It is per review, not per contributor.** A second pull request
  from the same contributor starts a second review state, and the
  level is decided again from nothing.
* **It does not survive.** The adopters `.gitignore` it, so in a
  fork-review worktree it is untracked. It dies with the worktree, and
  `reap-src-tree` removes those on a timer.
* **It is invisible outside the repository it sits in.** An external
  contributor is not scoped to one repository; several are active
  across organisations. The next session to meet one is plausibly in a
  different repository, with none of this.

The occasion was a returning contributor whose later review had to
re-derive a level an earlier one had paid for, because what settled it
was history only the earlier review held. Had it arrived elsewhere, or
after the first worktree was reaped, none of that would have been in
reach, and the most likely outcome is that we repeat the mistake that
cost us the first review.

The cost of rediscovering a level is not the level. It is the review
that establishes it.

This is adjacent to #574, which audits whether a repository taking
external contributions has a merge process at all, and to
shakenfist/shakenfist#5315, which covers the fork-safe CI lane. Both
of those are about what a *repository* carries. This plan is about
what the *operator* carries between them, which no repository can hold.

## Mission and problem statement

A session that meets a returning external contributor, in any
repository in the fleet, should begin the review already holding the
posture the last review settled on and the one-line reason for it,
without having to find and read the previous pull request. That is the
whole of it: carry forward a decision that has already been paid for.

What this does not cover. It does not decide what the posture should
be in any given case -- that is `MERGE-TEMPLATE.md`'s Step 0 and stays
there. It does not extract or audit the merge-process template itself,
which is #574. It does not touch the fork-safe CI lane, which is
shakenfist/shakenfist#5315. And it adds no new judgement about
contributors: the only thing it moves is where an existing decision is
written down.

## Open questions

Each carries the decision the plan takes by default if nobody
answers. A session picking this up should settle 1, 2, 4 and 7 before
writing code (phase 1 answers them). Question 5 is already taken as
its default; phases 2 and 3 are what that answer determines, and
phase 5 inherits it as which repositories' audits it cites. Question 3
is recorded by phase 3, where the template's step is written, and
question 6 by phase 2, which is where a rename would land.

1. **Where does the record live?** *Default: a new `contributor`
   key space in the existing private `plan-blockers` state
   repository, with its own subcommands and no interaction with plan
   readiness.* It inherits
   the lock, the validated writes, the commit-and-push discipline
   and the session-start hook, and it is already private and already
   outside every repository, which is the hard part. Two
   alternatives were considered and rejected: a `note` against a
   plan, which is keyed on the wrong thing (plan plus repository,
   where this is keyed on a person across both), is invisible to any
   session not working that plan, counts against the note-pressure
   threshold, and is deleted outright when `retire-plans` clears the
   entry; and a tracked file in this repository, which is public.

2. **What may a record contain?** *Default: the contributor's
   GitHub login, the teachy level from `MERGE-TEMPLATE.md`'s own
   vocabulary, a reason drawn from a closed vocabulary (which includes a
   term for an automated pipeline, see question 4), the date
   it was last set, and the single repository the level was set
   in, as provenance for the one current level.* An entry is written
   only for a contributor outside the project, never for a member or
   the operator. Membership is decided at write time by an
   organisation-membership query; when that cannot be made (offline,
   no token) the write is declined rather than guessed, and the read
   path still degrades as question 7 requires. Phase 1 names the
   organisations the query runs against -- every organisation the
   operator owns in which the merge template is adopted, which today
   means more than shakenfist -- and membership of any one of them
   puts a login inside the project for all of them, so a contributor
   to one organisation who is a member of another gets no entry. A
   declined write is phase 3's problem rather than a silent loss: see
   its closing step. No member list is
   kept, because a list of people is the record this plan exists to
   avoid. `contributor list` is the one enumeration kept, and it
   exists only to service a removal: `prune` and `forget` cannot be
   checked, and a "what do you hold about me" request cannot be
   answered completely, without being able to enumerate the keys. It
   is therefore scoped to logins and their dates and never prints
   reasons or levels, it is operator-local to a private store, and a
   contributor's own enquiry is answered by `read` of their login
   rather than by it.

   The login is made a key in this order: surrounding whitespace is
   stripped, then it is lower-cased, then it is refused only if it
   would break the store -- a path separator, a control character, or
   over GitHub's 39-character bound. Validation is key hygiene, not
   input policing: its whole job is that whitespace and case cannot
   create a second entry for one person. Phase 1 confirms GitHub's
   current charset rule against GitHub's own documentation and may
   warn on a login outside it, but must not refuse one, because
   accounts predating a tightening of that rule still exist and the
   plan would then fail closed for exactly the contributor it is for.

   The reason is the field that will be abused if it is a free text
   box, so the default is a closed vocabulary a test can enumerate.
   If phase 1 declines a closed vocabulary, the only admissible
   alternative is that no reason field exists; a length cap or a
   substring list still leaves a field that can hold a judgement. See
   the standing constraint in the Prompt: the schema is where the
   distinction between a review setting and a dossier is actually
   enforced.

3. **Does anything assert it?** *Default: no.* The record is
   operator state, not a repository artefact, so there is nothing
   in a repository for a consistency criterion to read. Asserting
   its presence would be the cry-wolf failure #574 names as its own
   reason for sequencing. If a check is wanted later it belongs on
   the template's *step* -- that `MERGE-TEMPLATE.md` tells a
   reviewer to consult the record -- not on the record's contents.

4. **Is the key a person or a source?** A contributor may be
   driving an automated pipeline, in which case the posture that
   matters fits the loop rather than the human, and the same person
   may drive it in one repository and hand-write in another.
   *Default: key on the GitHub login, because that is what a
   session has in hand, and let the reason carry the rest: the
   closed vocabulary in question 2 includes a term for "driving an
   automated pipeline", and the repository field is provenance only: a
   later review in another repository overwrites the earlier level.*

5. **Which repository does the code land in?** The tool is
   `~/bin/plan-blockers`, whose source and `docs/plan-blockers.md`
   live in the private llm-setup repository, while
   `MERGE-TEMPLATE.md` is a fleet template this repository will own
   once #574 extracts it. *Default: the plan stays here, phase 2
   lands in llm-setup, and phase 3 lands wherever the template is
   at the time.* A session picking this up should expect to work in
   at least two repositories and should say so in its phase plans.

6. **Is `plan-blockers` still the right name once it stores
   this?** *Default: yes, leave it.* It already stores notes that
   block nothing, and renaming a tool with a session-start hook, a
   skill and several callers costs more than the inaccuracy.

7. **How long does a record live, and what removes it?** *Default: an
   entry not set for 12 months is dropped by `contributor prune`, and
   `contributor forget <login>` removes one on request.* If a
   contributor asks what is held, the project tells them: the record
   holds only the fields in question 2, so the answer is complete.
   `plan-blockers clear` and `retire-plans` must not touch this
   namespace, and the session-start hook must not read it; a reviewer
   fetches one login on demand. Nothing unattended runs `prune`, so
   `contributor set` and `contributor read` prune expired entries
   opportunistically on each invocation. `read` applies the age test to
   its own answer, so an entry past 12 months is reported as no entry
   whether or not the prune succeeds, and a failed prune or push
   degrades to a warning rather than failing the read; there is no timer
   to fail silently. The phase 0 stopgap note is outside this namespace,
   so until it is deleted a "what do you hold" answer must cover it too.

## Execution

Phases are sections of this file rather than separate phase files,
per the convention above. Nothing here is scheduled yet; the
14-day clock in phase 0 is already running.

| Phase | Status | Merged |
|-------|--------|--------|
| 0. Capture live level lines (before phase 1; 14-day clock) | Proposed | |
| 1. Home and schema | Proposed | |
| 2. Key space and subcommands | Proposed | |
| 3. Teach the merge process | Proposed | |
| 4. Backfill live reviews | Proposed | |
| 5. Push audit | Proposed | |

### 0. Capture live level lines

Before phase 1, copy the level line and its reason from each of the
three adopters' live `REVIEW-STATE.md` files into a private
`plan-blockers` note against this plan. The note records levels and
reasons only, each keyed to its worktree path, which phase 4
re-associates with a login while the worktree exists. The path may
itself encode a fork owner or pull request, so the note holds no
login beyond whatever the path encodes. It is outside the `contributor`
namespace, so it surfaces at session start and is subject to `clear` and
`retire-plans`; that exposure is accepted, and no tool protects it.
Its lifetime is bounded by a date and not by another phase: **the note
is deleted on or before 2027-01-31 whether or not the `contributor`
namespace exists**, and whatever has not been migrated by then is
accepted as lost. Phase 4 would normally delete it sooner, but phase 4
depends on phase 2 landing in a second repository, and the one artefact
this plan admits is unprotected must not have a lifetime that an
unscheduled phase can extend. Record in the note the date of last activity in
each worktree when it is taken, so a later session can tell whether the
window has closed. If no such dates are present, the window cannot be
assessed: attempt the capture anyway and treat an absent worktree as
data lost, not as a reason to skip phase 4. The note also counts
against the note-pressure threshold for as long as it lives. Each
window closes no later
than 2026-12-31: the plan was written on 2026-12-17 (Sydney time), so no
worktree's last activity is later than that, and `reap-src-tree` removes
one 14 days after it.

### 1. Home and schema

A review point, not code: answer open questions 1, 2, 4 and 7, write the
field list down, and name the enforcement mechanism for "the schema
cannot express a judgement about a person" (closed vocabulary, or the
free-text bound chosen). Each admissible term names a property of the
submission or the review loop, never of the contributor, and the
vocabulary is recorded in this plan so it can be reviewed against the
list. This phase also reconciles the three adopters' copies of the
level vocabulary; `MERGE-TEMPLATE.md` in shakenfist/ryll is the copy to
read first.

Two preconditions belong in the field list rather than in anybody's
memory, because every other control in this plan is protecting a
property they establish: **the state repository is private, and the
`contributor` namespace is never mirrored, exported, copied into
another clone, or included in any public artefact.** The plan is
otherwise careful to enforce its guarantees in the schema rather than
by convention, and this is the one that cannot be -- so it is written
down as a standing condition and carried in the success criteria.

Produces no artefact but a decision recorded in this plan.

### 2. Key space and subcommands

Implement the `contributor` namespace in `plan-blockers`: read, set,
list, `prune` and `forget`, with `set` and `read` pruning expired
entries as question 7 says. `list` prints logins and their dates only,
never reasons or levels, for the reason question 2 gives, and a test
asserts that a reason never reaches its output. Tests must assert that the namespace never
appears in plan readiness (not in `list`, `status`, a blocker or a
note), that `clear` and plan-scoped deletion leave it untouched, that
the session-start hook does not read it, and that the schema cannot hold
a judgement by the mechanism phase 1 chose. They must also assert that
`prune` drops an entry just past 12 months and keeps one just inside,
that `read` of an entry just past 12 months reports no entry even when
the prune or push fails, that `forget` removes exactly the named login
and leaves the others, and that `Example-Contributor`, `
example-contributor ` and `example-contributor` address one entry.
Refusal is tested only for what would break the store -- a path
separator, a control character, and a login over GitHub's 39-character
bound -- and a test asserts that a login GitHub would reject today but
which could exist as a legacy account, such as one with a double
hyphen, is still recorded rather than refused.
They must also assert that `set` declines a login the membership query
places inside the project, and declines with a non-zero exit when the
query cannot be made at all, writing nothing to the store in both cases;
the tests use a fake behind the query, so the suite needs no token.
Fixtures use a placeholder such as `example-contributor`. Phase 2 also
owns the degradation test: `read` against a missing or unreachable store
exits zero with no entry.

### 3. Teach the merge process

`MERGE-TEMPLATE.md` gains two touches: Step 0 consults the record before
choosing a level, and the closing step writes back the level and its
reason. Both must be safe to re-run, and must degrade to today's
behaviour when the store is absent, because the template is public.
Markdown is not executable, so the template's wording is reviewed by
hand and the machine assertion is phase 2's. The public text refers only
to "the reviewer's contributor posture record, if one is kept", without
naming the tool or its path (the command lives in llm-setup's
documentation), and tells an adopter with no record to choose a level as
today. The closing step skips anyone inside the project, and phase 2's
tests assert that the write path declines such a login.

A write declined because the membership query could not be made at all
is the failure this plan exists to prevent, so it is a decision rather
than an omission: the reviewer records the level in the review's own
`REVIEW-STATE.md` as today, notes there that the central write was
declined and why, and the posture is written centrally on the next
review in which the query succeeds. The round is not held up for it,
and the write is never guessed.

### 4. Backfill live reviews

Populate the record for the external contributions currently open or
recently closed across the three adopters. The phase 0 note is the
source of the levels and reasons; `REVIEW-STATE.md` is a fallback only
while a worktree survives. What phase 4 still needs from a worktree is
the path-to-login association: `reap-src-tree` removes worktrees idle
for 14 days by default, so the association is recoverable from the
worktree until it is reaped and afterwards only from whatever the
captured path encodes. A contribution whose login cannot be recovered
is skipped, not guessed. Phase 4 writes the real entries and deletes
the note, with its free-text reasons, in the same step.

The translation from a captured reason to the schema is where this
plan's central guarantee is actually exercised, because the captured
text is whatever the old template allowed somebody to write and is the
one place a judgement about a person may already exist. The rule is
therefore: a captured reason is either matched to an admissible term or
the entry is written with no reason at all. It is never paraphrased
into the nearest term, and never carried across as text. Dropping a
reason loses nothing the next review cannot re-establish; paraphrasing
one launders a judgement into a field built to exclude it.

### 5. Push audit

The mandatory final phase, per the shared block below. Phase 2 lands in
llm-setup, on GitLab, and phase 3 lands wherever `MERGE-TEMPLATE.md`
lives at the time. Each landing in another repository is recorded here as
`<repo> <sha> (#pr)` (`llm-setup <sha> (!N)` for the GitLab landing,
whose audit is cited from the merge request rather than recoverable
from here) and audited against that repository's default
branch in the pull request that lands it. Where a repository has no
`PUSH-AUDIT.md`, the floor checklist is applied there and cited here;
another repository's runbook is not borrowed. In this repository the
`AUDIT_RANGE` covers only this plan file's own commits and is prose, so
the substance of the audit is the cited landings. If #574 has brought
the template into this repository by then, phase 3 is audited here with
`AUDIT_RANGE` set to its merge commit rather than cited. An empty or
prose-only local diff is not a clean audit.

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

**In this repository.** The same term is written twice: once in
this plan's own phase table, and once in the row the plan carries
in `docs/plans/index.md`. The index row is the whole-plan status,
so it only reaches `Complete` once every phase has been
completed, abandoned or superseded. The `plan-index` criterion
reads that table, and this repository is inside its own audit
matrix, so a status that drifts out of the vocabulary fails our
own tooling before it fails anybody else's.

<!-- shared-block: plan-push-audit-phase v6 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

**In this repository.** `PUSH-AUDIT.md` exists at the repository
root and is referenced from `AGENTS.md`, so the final phase runs
it rather than explaining its absence. Every diff command in it
takes its range from `AUDIT_RANGE`, written
`"${AUDIT_RANGE:-origin/main...HEAD}"` so that an unset variable
diffs `origin/main...HEAD` rather than the working tree, which on
a clean checkout is empty and passes every check over nothing.
Work that has already landed sets `AUDIT_RANGE` explicitly; the
runbook says what to set it to for each shape of landing, and
requires a `git fetch origin` first, because `origin/main` is
itself a cached ref.

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

**In this repository.** The plan index is `docs/plans/index.md`.
`review-tracking-tests` deliberately does not assert the `REVIEWS.md`
header count, so a phase that adds or removes an in-scope file needs
no regeneration commit; `prune-reviews` corrects the count on the
next push to main.

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

### Planning effort

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

**In this repository.** High effort is anything that changes what
a criterion means, anything that touches the scheduler in
`audit-check.py`, and anything that reaches
`audit-manage-issues.py` -- those decide what the fleet is held
to and what lands in other people's issue trackers. Medium effort
covers adding a criterion that follows the shape of an existing
one, a documentation sweep, or a template change with a worked
example already in the tree.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

**In this repository.** A worked brief: instead of "add a check
that plans are indexed", write "add a `PlanIndex` class to
`scripts/audit/checks/plans.py` declaring the id `plan-index`, its
`spec` and its `issue_title` as class attributes and implementing
`run(repo)`, register the instance in `CHECKS` in
`scripts/audit/registry.py` beside the other plan checks, write
`docs/audits/plan-index.md` following the structure in
`docs/audits/README.md` and linking to `compliance.md#plan-index`,
add the file to `docs/audits/README.md`, add its lines to
`FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
`FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py`, and
add tests to `scripts/tests/test_plans.py` covering pass, fail and
not-applicable." A brief that names five of the criterion's six
files is the characteristic defect here, and the frozen tables are
the one most often left out.

A check that does not apply reports
`not_applicable` with a reason rather than being omitted, because
an omitted check renders as `unknown`.

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

**In this repository.** The project-specific checks referred to
above are:

- [ ] `pre-commit run --all-files` passes. It runs actionlint,
      shellcheck, flake8, skillsaw and all five test suites, and
      `ci.yml` runs the same command on every pull request.
- [ ] `python3 scripts/audit-check.py --repo-path . --repo-name
      development` still reports what it reported before the
      change, or the plan says why the verdict moved.
- [ ] If the change touches issue filing, it was exercised with
      `--dry-run` only.

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* A session that meets a returning external contributor can
  recover the previous review's teachy level, and the one-line
  reason for it, with a single command and without opening the
  previous pull request.
* That is true from a different repository than the one the
  previous review happened in, and after the previous review's
  worktree has been removed.
* The record cannot express a judgement about a person: the schema
  has no field that would hold one, and this is asserted by a test
  rather than by a convention.
* Nothing in the contributor key space can place a plan in any
  readiness state, and a test asserts it.
* `MERGE-TEMPLATE.md` still works unchanged in a checkout with no
  store, since the template is public and its adopters are not all
  on this operator's machines.
* The state repository is private, and the `contributor` namespace
  has not been mirrored, exported or copied anywhere public. This is
  a standing precondition rather than a test: every other control
  here protects a property it establishes, so a change to that
  repository's visibility removes the guarantee silently.
* No contributor is named, and no assessment of one is recorded
  here. The three adopter repositories are named in Situation, so a
  reader could narrow the subject from their pull request lists; a
  later editor must not add detail that closes that gap.
* `pre-commit run --all-files` passes.
* `scripts/audit-check.py` run against this repository reports no
  new failures, or the plan states which verdicts moved and why.
  Stated up front: this plan adds no criterion and changes no
  audited artefact, so it newly fails no repository, this one
  included. Question 3 is why, and if that default is ever
  overturned the count becomes this plan's to state.
* Any new or changed criterion has all six of its files in step,
  in the order *Adding a criterion* in
  `docs/consistency-audits.md` lists them -- that page is the one
  list, and this is a restatement of it: the `Check` subclass in
  `scripts/audit/checks/<family>.py`, its registration in `CHECKS`
  in `scripts/audit/registry.py`, its tests in
  `scripts/tests/test_<family>.py`, the specification
  `docs/audits/<check-id>.md`, its row in
  `docs/audits/README.md`, and its frozen lines in
  `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
  `FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py` --
  plus a `FROZEN_COLUMN_NAMES` line where a spec page carries
  more than one check. `AUDIT_METADATA`, `ISSUE_TITLES` and
  `COLUMN_NAMES` are derived from the registry rather than tables
  anybody edits;
  the issue title is the fleet-wide idempotency key, so renaming
  one orphans every open issue for that check across the fleet.
* No `consistency-audit` marker block has been added to a
  criterion specification by hand, and the compliance tables in
  `docs/audits/compliance.md` have not been hand-edited.
* Any entry added to `REPO_OVERRIDES` carries a stated reason.
* Anything under `templates/` is judged as the code it will
  become in ten other repositories: placeholders consistent, no
  reference to paths that only exist here, and the README beside
  it saying what to substitute.
* Python is wrapped at 120 characters, single quotes for strings
  and double quotes for docstrings, and no script has grown a
  dependency outside the standard library.
* Documentation in `docs/` describes any user-visible change.
  `AGENTS.md` changes only if a convention changed;
  `ARCHITECTURE.md` only if the shape of the system changed;
  `README.md` only if the pitch, the install story or the
  documentation links changed.

### Documentation index maintenance

When creating a new master plan from this template, add one row to
the table in `docs/plans/index.md`: the date the plan was written,
a link to it, a one-line intent, and its status from the
vocabulary above. Rows run oldest first. One row per master plan,
never one per phase -- the phases are tracked in the plan's own
Execution table, and duplicating them in the index is how the two
drift apart.

There is no phase-arithmetic column and no `order.yml` here; both
belong to repositories whose documentation is published through a
generated navigation. The `plan-index` criterion checks the
columns this index actually has.

The index row carries the whole-plan status, so it only reaches
`Complete` once every phase has been completed, abandoned or
superseded. Update it as the plan progresses, not only at the end.

Once a plan has been finished for 90 days it is retired as
`docs/plan-retirement.md` describes: its reasoning is moved into
docs/ and its *Future work* is filed as issues. Write both so they
survive being read by someone who was not here.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

...

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

...

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
