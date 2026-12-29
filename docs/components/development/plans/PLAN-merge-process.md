# A merge process for external contributions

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

### What happened, and how often it happens

On 2026-12-16 one external contributor, `FranprzDev`, opened five
pull requests across four repositories in fourteen hours.

| Opened (UTC) | Pull request | Outcome |
|---|---|---|
| 06:02 | shakenfist/shakenfist#5306 | self-closed 14:21 |
| 06:47 | shakenfist/client-python#488 | self-closed 09:54, **zero comments** |
| 08:55 | shakenfist/client-python-k3s#194 | self-closed 14:45 |
| 09:50 | shakenfist/actions#323 | self-closed 09:54, **zero comments** |
| 19:39 | shakenfist/client-python-k3s#196 | open |

That is one contributor meeting four of this organisation's
repositories in a morning, withdrawing from all four within hours
and returning to one of them that evening. Two of the four were
never commented on by anybody and still have not been read.

Set against the organisation's whole history, measured over every
pull request in `org:shakenfist` not authored by one of the six
organisation members or by the `renovate`, `dependabot`,
`github-actions` or `claude` apps:

| Outcome | Count |
|---|---|
| Merged | 28 |
| Closed by the contributor | 8 |
| Closed by `mikalstill` | 6 |
| Open | 1 |
| **Total external pull requests, ever** | **43** |

So the fleet's record is 65% merged, and a contributor withdrawing
their own work was a once-a-year event -- shakenfist#1553 in 2022,
kerbside#2 in 2024, ryll#14 in April 2026, ryll#727 in November
2026 -- until 2026-12-16, when it happened four times in fourteen
hours. Four of the eight self-closures in this organisation's
history are that one day.

The second measurement is the one that says why. Three external
pull requests have ever been closed without a single comment of any
kind: shakenfist#1553 in 2022, and client-python#488 and actions#323
on 2026-12-16. Every other closure, self or maintainer, got at least
one comment. What was unusual about that morning was not the
closing. It was the silence.

`closed_by` has to come from the issues endpoint. The pulls
endpoint returns `null` for it on every pull request, merged or
not, which reads as "nobody closed any of them".

### What the contributor was looking at

shakenfist/shakenfist#5306 is the case the process was written
after: opened 06:02, CI approved at 10:10 by an operator who had
not read it and took it for an automated fix, closed by its author
at 14:21 having never received a check result.

The page a fork's pull request shows before approval was measured
on shakenfist/client-python-k3s#196 at `b00b9c18`: `check-runs`
`total_count` is **0** -- the checks box is empty rather than
pending -- and the three workflow runs that exist each report
`status=completed` with `conclusion=action_required`. With
`pr-auto-review.yml` refusing forks from the inside as well, no bot
comments either. The page is indistinguishable from one where
nothing is configured and nobody is coming, which is both why a
stranger's pull request reads as one of ours and why its author
concludes nobody is looking.

That measurement also sets a trap for any tooling that reads run
state: `status` says `completed`, so only `conclusion` carries the
meaning. A posture inferred from run state reads `completed`,
concludes there is no approval gate, and calls a gated repository
unguarded -- failing in the unsafe direction.
`PLAN-fork-guards.md` (landed in development#575, merge commit `49cdb71`) carries that as a prohibition; the merge
template carries it as advice to the operator.

### Where the fleet receives contributions

Eight of the 23 fully in-scope repositories have ever received an
external pull request:

| Repository | External pull requests, ever |
|---|---|
| shakenfist | 15 |
| ryll | 9 |
| kerbside | 3 |
| kerbside-patches | 3 |
| client-python | 2 |
| client-python-k3s | 2 |
| actions | 1 |
| agent-python | 1 |

Fifteen have received none. The excluded repositories `deploy` (4)
and `ostrich` (3) have history too, which is worth knowing because
"excluded from the audit" and "never visited by a stranger" are
not the same list.

All 23 in-scope repositories are public, so any of them can receive
one tomorrow. Fork counts, which are the nearest standing proxy:
shakenfist 14, ryll 5, client-python 4, kerbside 3,
kerbside-patches 2, one each for actions, agent-python,
client-python-k3s and occystrap, and zero for the remaining
fourteen.

The 43-count above excludes authors by name. That is fine for a
measurement taken once, and wrong for a criterion: the list drifts
the day the organisation gains a member. A criterion has to decide
"outside contribution" from provenance -- `head.repo.full_name !=
base.repo.full_name` -- which is the same test the approval gate
itself uses and needs no author list. The two will not agree
exactly, because members work from forks too, and phase 3's first
measurement is by how much.

### What exists to audit

**Three** of the 23 carry a `MERGE-TEMPLATE.md` today:

| Repository | Lines | Bytes | How it got there |
|---|---|---|---|
| shakenfist/ryll | 655 | 27,586 | the original |
| shakenfist/client-python-k3s | 714 | 32,176 | #195, merged 2026-12-16T20:52:45Z |
| shakenfist/shakenfist | 971 | 43,624 | #5311, merged 2026-12-17T04:58:01Z |

So a criterion asserting the file's presence across the in-scope
matrix would fail 20 of 23 on the day it landed, and **the
two-landed-adopter condition this plan's extraction waits on is met
with a copy to spare.** Phase 2 is not blocked.

This was measured wrong first, and the error is worth recording
because it is the one this plan's own tooling could make. A survey
run on 2026-12-17 reported client-python-k3s as having no
`MERGE-TEMPLATE.md`, and a `gh pr view 195` in the same session
reported #195 open, hours after it had merged. Both were single
unqualified reads -- `contents` with no `?ref=`, and `pr view`
trusting whatever it was handed -- and both were wrong in the same
direction. Read a negative against an explicit ref and confirm it
before building on it; a criterion that reports "no merge process"
from one such read files a finding against a repository that has
one.

The three copies are more alike than the line counts suggest, and
where they differ client-python-k3s's copy settles an argument
ryll's and shakenfist's could not. All three share `Prompt`,
`Philosophy`, `Process overview`, `Step 0`, `Step 2` through
`Step 9` and `Management session checklist`, and all three carry
every wave sub-section (`1a` to `1c`, `2a` to `2d`) under the same
name.

Two differences matter to the extraction.

**Step 1.** Two of the three copies carry a `## Step 1` section,
both on their default branches: client-python-k3s, added by
client-python-k3s#195, and shakenfist, added by shakenfist#5311.
ryll's copy has none; there Step 1 appears only in the Mermaid
diagram, as "operator does a first-pass read (already done before
invoking this template)". Only client-python-k3s#195 states the
reason for the step -- that the operator's read "is the only pass
made by someone who cannot be prompt-injected by what they are
reading" -- and shakenfist#5311 adding it independently shows the
omission was inherited rather than decided. The step whose absence
caused the incident therefore has a written home in two of the
three copies, and only ryll's omits it.

That is why this plan extracts from more than one adopter: an
extraction from ryll and shakenfist alone, before #5311, would have
frozen a missing step into the fleet standard and cited their
agreement as evidence.

**Step 7's title.** shakenfist renames it from "Operator runs CI" to
"Operator approves and runs CI"; client-python-k3s keeps ryll's
title. So shakenfist is the divergent one here, which is the
opposite of what the line counts imply, and the reason is its
approval-as-boundary posture rather than carelessness. Phase 2a
classifies this as deliberate.

Everything else is additive: shakenfist adds four `###`
sub-sections (the pinned-gitleaks note, the whole-tree
`check-bidi.sh` note, what a fork-safe lane may and may not do, and
what to do if CI was approved before the branch was read) and
client-python-k3s adds one `##` section. No shared passage has yet
been rewritten two different ways.

That is the window this plan exists to use. Divergence between
copies of a document is cheap to resolve while it is still additive
and expensive once two copies have rewritten the same paragraph
differently.

## Mission and problem statement

Every repository in this fleet that can receive a pull request from
a stranger can have 2026-12-16. Three of them now have a written
process for handling one, nothing holds the three to each other,
and the other twenty have no copy to start from. This plan makes the merge process a
fleet standard: the wording that must not drift extracted into
shared blocks, a criterion that a repository taking outside
contributions carries the process, and the fork-safety rubric both
this plan and `PLAN-fork-guards.md` lean on written down once
instead of twice.

It deliberately does not cover four things.

**The lane itself.** The unattended scanner lane that would put a
verdict on a fork's pull request before approval belongs to
`PLAN-fork-guards.md` phase 6 (that plan landed in
development#575, merge commit `49cdb71`), which is where the per-lane
remediation that produces the worked examples already lives.
`development#574` as filed says this plan owns "the lane's
existence", and that was written before the two sessions settled
the division; the correction is recorded in *Open questions* 1.
What survives here is one coupling assertion, in phase 4: that the
merge template's Step 7 names a lane whose harness is present.

**Posture.** Whether a repository with a fork-reachable
self-hosted job states how it handles fork pull requests, and
whether its job inventory matches the statement, is the
fork-guards criterion's. Anything workflow-shaped is that plan's.

**Whether a lane is safe.** Phase 1's rubric is what a human reads
a lane against. No criterion in either plan asserts it, and the
spec page for the Step 7 assertion has to say so in as many words:
a green check there means a file is present, never that the lane is
trustworthy. The two tiers are stated identically in both plans
(see phase 4).

**Making the operator read the branch.** The incident's proximate
cause was an approval given before a first-pass read. No audit can
make that read happen; what an audit can do is make sure the process
asks for it, and one of the three copies now does --
client-python-k3s#195 added a `## Step 1` where ryll's and
shakenfist's leave it as a box in a diagram marked already done. So
the section is in scope for phase 2's extraction, and making the
read itself more likely is the lane's job, which is the other plan's.
This plan does not claim to prevent a repeat.

Three further pieces of the same incident are filed and are nobody's
plan: shakenfist/shakenfist#5313 (the `None` entry that made
`transition_permitted()` raise), #5314 (issue-fix triage standing
down per issue rather than per file), and
shakenfist/private-ci#351 (the dashboard not distinguishing an
external contribution from an automated one). The last is the one
that would have prevented this particular approval, and it is not an
audit criterion.

## Open questions

**1. Does the lane stay with `PLAN-fork-guards.md`?** Settled
between the two sessions on 2026-12-17, and no longer open on that
plan's side: `PLAN-fork-guards.md` phase 4 now states the division
itself, in `docs/plans/PLAN-fork-guards.md` on `main` (landed with development#575), and marks its earlier
"the template and the lane's existence" wording as a withdrawn draft
rather than deleting it, so a reader who meets the old sentence
elsewhere knows it was withdrawn. The division: fork-guards owns
anything workflow-shaped, which is the lane, its template and the
posture; this plan owns `MERGE-TEMPLATE.md`, the human process, and
the one assertion that Step 7 names an existing lane.

What is still open is `development#574`'s own body, which was
written before the division was settled and still assigns "the
lane's existence" here. Amending it is the operator's to do outside this plan, and
until it is, the issue and the two plans disagree in public. **Default if
nobody answers:** as recorded here; this plan does not build a lane.

**2. Which repositories the criterion applies to.** Three candidate
answers, and the volume differs by a factor of three.

- *All 23 in-scope repositories*, because every one is public and
  can receive a fork pull request tomorrow. Fails 20 of 23 on the
  day it lands.
- *Repositories that have received at least one fork pull
  request*, measured from provenance. Eight have history today. The
  three that already carry a `MERGE-TEMPLATE.md` (ryll,
  client-python-k3s and shakenfist) predate the shared blocks, so
  they fail the block checks like the other five: all eight fail on
  the day it lands (seven if shakenfist's landed copy is converted
  first). A repository's first outside contribution files the issue
  the same morning.
- *Repositories with a fork-reachable self-hosted job*, which is the
  fork-guards criterion's own applicability test and would make the
  two criteria apply to the same set.

**Default: the second.** The first is the cry-wolf shape this plan
spends a phase avoiding, and the third conflates "can run a
stranger's code" with "receives strangers' contributions", which
are different questions -- a repository with no CI at all still
needs a process. The second's cost is real and should be stated
rather than argued away: a repository's *first* contributor still
meets no process, and if that contribution is also its only one the
issue arrives after the moment it would have helped. Accepted
because the remedy is a document that can be adopted in a day.

**3. Whether the criterion also requires the review-state template
and the scanners.** `development#574` asks for "the review-state
template beside it, and the scanners the template's Wave 0 step
names, each present and executable". The scanners are
language-specific -- ryll ships `check-fork-guards.py`, shakenfist
ships `wave0-scan.sh` and `fork-exposure.py`, and only
`check-bidi.sh` is byte-identical between them -- so requiring any
named scanner would be requiring ryll's Rust assumptions of a Python
repository. **Default:** the criterion requires that every path the
adopter's own Wave 0 step names exists, and is executable where the step invokes it as a command, and
requires no particular scanner. That makes the check a coupling
assertion between two files in the adopter's tree rather than a
fleet inventory, which is the same shape as the rest of this plan.

**4. Settled: the sequencing rule stays prose.** "A criterion
fires on non-adoption, never on the absence of something to adopt"
is written into two plans in this repository and is not extracted as
a shared block. Two plans in one repository is weaker evidence than
the cross-repository two-adopter condition this fleet uses for
extracting a template, and requiring the block would newly fail
`plan-template` across most of the fleet, counted with its reading
date in phase 3's Decision 3, which holds the argument; *Future
work* holds the trigger for revisiting it.

**5. Settled: `teneral` and the partial-scope repositories.**
`teneral` is one of the 23 in-scope repositories and follows
question 2's answer, which today means `not_applicable`. The seven
partial-scope repositories (`private-ci`, `images`,
`uefi-latency-guest` and the rest) keep their `only_checks` scoping.
No `REPO_OVERRIDES` entry is added by this plan.

## Execution

The phases, as a table. Where a phase is a section below rather
than a file, the table names the section.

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

The `Plan` column is absent because every phase here is a section
of this file, as `docs/plans/index.md` records for this
repository.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. The fork-safety rubric | Complete | `486471d` (#582), `7cc7a8d` (#584), `3fe0a2c` (#588), `dd99f65` (#591) |
| 2. Extract the merge-process blocks | Complete | `9e204e1` (#593), `7171c05` (#596) |
| 3. The merge-process criterion | In progress | |
| 4. The Step 7 coupling and the fleet sweep | Not started | |
| 5. Push audit | Not started | |

Phase 4 enters `Blocked` rather than `In progress` if it is reached before
`PLAN-fork-guards.md` phase 6 lands: the sweep is unblocked, step 4a is not.

The two-adopter condition is met with a copy to spare:
shakenfist/ryll, shakenfist/client-python-k3s (#195, 2026-12-16) and
shakenfist/shakenfist (#5311, 2026-12-17) all carry a landed copy, so
the phase can run on all three. shakenfist's is the one carrying the
approval-as-boundary material the other two do not, so the judgement
about whether to extract from two or wait for a third no longer
arises.

**No criterion in this plan turns on before there is a worked
example to copy.** The rule is the same one `PLAN-fork-guards.md`
carries, and it is a rule rather than a preference because of what
the numbers do to it. A criterion asserting that a repository has a
`MERGE-TEMPLATE.md` would, today, open a finding in 20 of 23
repositories, and the fix instruction in every one of them would be
"copy the template" naming a `templates/` directory with no
template in it. That is not a check that gets adopted slowly; it is
a check that teaches 23 repositories to ignore an issue title.

So the order is: a worked example lands in one repository, a second
lands, the shared wording is extracted from *both*, and only then
does the criterion turn on -- firing against repositories that have
not adopted it rather than against the absence of something to
adopt.

**Two adopters, not one, and that condition is this plan's and not
the fleet's.** Elsewhere a template is extracted from a single
worked example. Here it cannot be: ryll's copy and shakenfist's
already differ, deliberately in places and accidentally in others,
and with one example there is no way to tell which is which, so the
extraction would canonise one repository's accidents as the fleet
standard. The difference between the two is still additive rather
than divergent (see *Situation*), which is why waiting for a third
copy is cheap now and would not be later. The condition was raised
by the session reviewing shakenfist/client-python-k3s#194.

**One criterion in this plan waits on another plan's phase.** The
Step 7 coupling assertion in phase 4 cannot turn on until
`PLAN-fork-guards.md` phase 6 has shipped a lane harness for it to
name, and that phase is itself held by its plan's phase 1. Carrying
a criterion across that seam is deliberate: the alternative is each
plan describing the other's half, and a description is what the
coupling pattern exists to replace. Phase 4 says what to do if that
phase never ships.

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

### Phase 1: the fork-safety rubric

The one artefact in this plan that depends on nothing, and the one
both plans lean on. Four conditions make a check safe to run
unattended on a fork pull request:

1. the tool and its entry point come from the base branch;
2. its configuration comes from the base branch;
3. it reads the branch as *data* and never imports or executes it;
4. it installs no dependency the branch chose.

Condition 3 does the work, and the worked pair is what makes it
teachable: `flake8` passes it, because it parses to an AST and
never imports what it reads, while `tox -e flake8` fails it,
because the branch's `tox.ini` chooses both the dependency set and
the command. `mypy` passes only with the base branch's
configuration, because plugins named in configuration execute.

This wording already exists in two places -- shakenfist/shakenfist's
`MERGE-TEMPLATE.md`, under "What a fork-safe lane may and may not
do", and the four-part test inside step 1b's brief in
`PLAN-fork-guards.md` (`:969`; no rubric section exists there yet) --
which is the fleet's own condition for extracting a block, and both
are landed: shakenfist/shakenfist's copy by #5311, and the
four-part test in `PLAN-fork-guards.md` on `main`. *Decisions* 2
holds the pin.

Extraction is what this phase does; converting those two copies to
embed it is adoption work in their own pull requests on their own
schedules, and neither is a prerequisite here.

The block has no criterion requiring it until phase 3. That is the
sequencing rule applied to this plan's own first artefact: the
block ships, two documents carry the wording, and the check that
requires it arrives once there is a template to point a finding at.

#### Scope

In scope: `templates/shared-blocks/fork-safe-check.md` at v1, the
`templates/shared-blocks/README.md` section that accounts for a block
nothing requires yet, a documents-suite tripwire over the block's
content, and a check that this repository's own audit verdicts do not
move.

Out of scope, and each belongs somewhere named: adding the block to a
requirement list, which is phase 3; converting
shakenfist/shakenfist's `MERGE-TEMPLATE.md` or `PLAN-fork-guards.md`
to embed it, which is adoption work in their own pull requests; the
unattended scanner lane itself, which is `PLAN-fork-guards.md` phase
6; and the `pull_request_target` trigger argument that
`MERGE-TEMPLATE.md` carries beside the rubric, which is
workflow-shaped and fork-guards' under the settled division. Leaving
that last one out is a decision, not an oversight.

#### What the survey found

Every premise this phase rests on was checked and confirmed; nothing
came back false or unlocatable. That is a real result and it is worth
one sentence, because the usual outcome of a survey is that the phase
section has gone stale. Four things it turned up do change the phase.

**The two sources disagree on one word, and it is the word that
matters for a fleet block.** `PLAN-fork-guards.md:969` states
conditions 1 and 2 as "the base branch"; shakenfist/shakenfist's
`MERGE-TEMPLATE.md:804-812` states them as "`develop`". The plan's
own tie-break rule -- prefer the copy that states a condition over
the copy that gives an example -- does not reach this, because both
state it as a condition. See *Decisions* 1.

**Step 1b's "no verdict moved" check cannot catch a malformed
block.** Blocks are loaded only by name through
`load_canonical_block()` (`scripts/audit/text/shared_blocks.py:95-104`),
and nothing in `scripts/audit/` lists that directory, so the survey
confirms a block nothing requires moves no verdict. But
`CanonicalSharedBlocksTest.test_real_canonical_blocks_parse`
(`scripts/tests/test_plan_documents.py:300-318`) *does* iterate
`templates/shared-blocks/` and asserts every file there carries a
block whose name matches its filename. A malformed marker therefore
fails the unit suite rather than showing up as a moved verdict, which
is the opposite of where step 1b looks. See *Decisions* 5.

**A tripwire over the block's content has only one legal home.**
`scripts/tests/test_hooks.py:360-400` enforces that a test class
naming `templates/shared-blocks` or calling `load_canonical_block` /
`SHARED_BLOCKS_DIR` which also reads the real repository must live in
the documents suite. So the assertion belongs in
`scripts/tests/test_plan_documents.py` and nowhere else.

**`PLAN-fork-guards.md` has landed, and its rubric subsection has
not.** #575 merged at 2026-12-17T00:36:33Z, so the file is on `main`,
but `#### The rubric` does not exist yet -- fork-guards step 1b
creates it. The four-part test as it stands today is prose inside
that step's own brief at `PLAN-fork-guards.md:969`, restated at
`:1038-1040` and `:1278-1293` (all on `main` at `82d2220`).
fork-guards phase 1 is `In progress` (`PLAN-fork-guards.md:603`), so
the better source may appear while this phase is still open. See *Decisions* 2.

Three further confirmations worth recording because a later step
would otherwise re-derive them. The marker format is
`README.md:11-24`, the name must match the filename and the version
is at most six digits (`:22`). The marker regex at
`scripts/audit/text/shared_blocks.py:26` is not line-anchored and is
run with `finditer` over whole content (`:76`), so this phase
inherits the rule "quote no begin marker outside a fence" (a begin
marker outside a fence in a plan file is version-compared by
`plan-shared-blocks`, so it becomes a finding at the next version
bump; a complete one is also the phantom-block case for
`PUSH-AUDIT.md` and `PLAN-TEMPLATE.md`) rather than a fix; the
plan already records that defect under *Bugs fixed during this work*,
and the survey verified that all ten of this plan's shared blocks (twenty
markers) pair correctly today. The two requirement lists are
`PUSH_AUDIT_BLOCKS` (`scripts/audit/checks/plans.py:268-275`) and
`PLAN_TEMPLATE_BLOCKS` (`:1248-1258`), wired in at `:1872` and
`:1935`; `plan-shared-blocks`
(`scripts/audit/checks/plan_blocks.py:121-134`) takes no list at all
and skips a name with no canonical file (`:96-99`, `:112-114`). All
twenty blocks on `main` are required somewhere, ten by
`PLAN-TEMPLATE.md` and ten by `PUSH-AUDIT.md`, so `fork-safe-check`
would be the first that is not.

One finding is phase 2's rather than this phase's, and is corrected
at source in the same commit as this planning: phase 2a pinned
`MERGE-TEMPLATE.md` at `dabd7acb59`, and that pin is now stale for
everything except the rubric. The branch tip was `5235c88323`,
which merged to `develop` as `baaa74206f` on 2026-12-17, 66 lines
added and 35 removed against the pin; Wave 0 now fetches
`pull/<NN>/head` without checking it out, gitleaks no longer ignores
`:allow`, and the document gained a "Step 1: Operator's
first-pass read" section (the management session checklist is at both
commits, `:901` at the pin and `:930` at the tip). The
rubric section itself is byte-identical between the two commits
(`:769-827` at the pin, `:798-856` at the tip), so this phase is
unaffected. The Step 1 section is now on `develop`, so the *Situation* finding
is about ryll alone, and phase 2a reads shakenfist's default branch
rather than trusting the pin.

#### Decisions

1. **Conditions 1 and 2 say "the base branch", taking
   `PLAN-fork-guards.md`'s wording; the worked examples come from
   `MERGE-TEMPLATE.md`.** The fleet's standard default branch is
   `develop` (`docs/audits/default-branch-naming.md`) and this
   repository is a recorded exception on `main`, but the property the
   rubric is about is the base branch of the pull request under
   review, which may be neither (a fork pull request against a release
   branch) -- so a block naming any concrete branch is wrong
   somewhere. This is the decision most open to
   argument, because the plan's stated tie-break rule does not decide
   it and I am adding a rule rather than applying one: where both
   copies state a condition, prefer the portable spelling. Say so in
   the provenance note, which lives in step 1b's README entry and
   never between the markers (Decision 4), so the next reader sees
   the choice rather than inferring agreement.
2. **Pin the fork-guards source to `PLAN-fork-guards.md:969` on
   `main` at `82d2220`, and re-pin if the four-part test's wording
   there has changed since, by `#### The rubric` landing or
   otherwise.** Re-pinning is cheap: provenance sits outside the
   markers, so it is a README edit and never a version bump or fleet
   re-copy. Silently preferring whichever text is newer at
   implementation time is not acceptable, because it would make the
   block's provenance line false. On a change, record both the old
   and the new pin.
3. **The block states the rubric and says nothing about triggers.**
   `pull_request_target` versus `pull_request` is a property of a
   workflow, not of a check, and the division settled with the
   fork-guards session puts workflow-shaped material there. A reader
   who needs both will have both, in the two documents that embed
   them.
4. **Step 1b adds a "Blocks not yet required" section rather than
   extending a requirement list.** The README's inventory *is* the
   requirement list: every block is listed under the document that
   requires it. A block required nowhere therefore has no row, and
   leaving it unmentioned would make the file's own inventory wrong on
   the day the block lands. The section is the honest shape, and phase
   3 deletes its entry when the criterion starts requiring the block.
5. **Add a tripwire in `scripts/tests/test_plan_documents.py`
   asserting the block parses and names all four conditions.** The
   survey showed step 1b's verdict check structurally cannot catch a
   malformed block, and that the real-directory test can. Without this
   the phase's own definition of done would rest on a check that does
   not look where the failure would be.
6. **Replace phase 2a's `dabd7acb59` pin with a read of shakenfist's
   default branch in this commit**, recording `baaa74206f` as the
   landing commit and `5235c88323` as its content, with the three
   substantive changes named, as the survey
   step requires corrections to be made at their source rather than
   recorded only here.

#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | Write `templates/shared-blocks/fork-safe-check.md` holding one shared block named `fork-safe-check` at v1 in the format `templates/shared-blocks/README.md` specifies (`README.md:11-24`): a begin marker naming the block and its version, the body, then the end marker that README shows, with the name matching the filename and the version at most six digits (`README.md:22`). Assemble those markers from README rather than copying one out of this plan: the marker regex at `scripts/audit/text/shared_blocks.py:26` is not line-anchored and runs over whole content (`:76`), so a complete marker quoted outside a fence in a plan file is found as a real one (`plan_blocks.py` blanks fenced lines, but `extract_shared_blocks` does not -- the reason `PLAN-TEMPLATE.md` and `PUSH-AUDIT.md` carry the ban unqualified). Content: the four conditions as a numbered list, the `flake8` / `tox -e flake8` pair and the `mypy` case as prose, and one sentence saying what the rubric is *not* -- it is read by a person against a lane, and no audit criterion can assert that a lane *satisfies* it, only that the wording is present (`PLAN-fork-guards.md:1278-1289` states the existence-versus-safety split in words to borrow). Say too, trigger-agnostically, that "comes from the base branch" means the bytes read are the base branch's, not merely that a file of that name exists in whatever the job checked out. **Conditions 1 and 2 say "the base branch"**, taking `PLAN-fork-guards.md:969` pinned on `main` at `82d2220`, not `MERGE-TEMPLATE.md`'s `develop`, which is one repository's branch name (*Decisions* 1); take the worked examples from `MERGE-TEMPLATE.md:804-812` at `5235c88323`. Write nothing about `pull_request_target` or any other trigger (*Decisions* 3). Open the body with the standard header line naming the canonical copy, in the shape `templates/shared-blocks/plan-planning-effort.md:2-4` uses ("<Title> (shared block; do not edit -- the canonical copy lives in shakenfist/development at `templates/shared-blocks/fork-safe-check.md`):" then a blank line); nothing in the audit enforces it. Diff `PLAN-fork-guards.md` against `82d2220` before you start: if the four-part test's wording has changed or `#### The rubric` has landed, the new text becomes the source and both pins get recorded (*Decisions* 2). Cite sources in 1b's README entry as commit plus a stable locator (the step or section heading, or a short quoted phrase) with the line number as an aid, so a later edit to `PLAN-fork-guards.md` does not make the note look wrong. Put no provenance inside the markers -- only the header and the rubric go there; the provenance goes in 1b's README entry. Wrap at 70 characters like the other blocks. Commit the file as this step's commit, so 1c's restore has something to restore to. Do **not** add it to any requirement list -- phase 3 does that, and the README section is step 1b's. |
| 1b | medium | sonnet | none | Add a "Blocks not yet required" section to `templates/shared-blocks/README.md`. The survey confirmed it has none and that all twenty existing blocks are required somewhere, so `fork-safe-check` is the first (*Decisions* 4); the file has exactly three `##` sections today, at `:11`, `:26` and `:87`. Append it after `## Updating a block` (`README.md:87`), never between the paragraph at `README.md:74-85` and the phrases `SharedBlocksReadmeExceptionTest` requires within the 800 characters after it (`test_plan_documents.py:557-570`). The entry gives the provenance -- both sources, both pins, the "base branch" over `develop` choice and which wording was taken where they differ -- and that no criterion requires the block until the `merge-process` criterion lands. Then run `python3 scripts/audit-check.py --repo-path . --repo-name development` and record its pass / fail / not-applicable counts beside the same run on the phase's base commit, taken from a throwaway worktree (`git worktree add /tmp/mp-base <base-sha>`, then the same command with `--repo-path /tmp/mp-base`, then remove it) rather than by checking the base out in this tree; they should be identical, because blocks are loaded only by name through `load_canonical_block()` (`scripts/audit/text/shared_blocks.py:95-104`) and nothing in `scripts/audit/` lists the directory. If a verdict does move, stop and say which -- but a status differing only as `error`, or a difference confined to the `gh`- or network-backed checks, is re-run once and reported with both runs' JSON if it persists, and both runs are tallied the same way (pipe the JSON through a `collections.Counter` over the `status` field). Note that this check cannot catch a malformed block, which is step 1c's job, so do not report it as evidence that the block is well formed. |
| 1c | medium | sonnet | none | Add a test to `scripts/tests/test_plan_documents.py` asserting that `fork-safe-check` parses as exactly one block at v1 and that its text names all four conditions by pinned phrases (not by whatever the block says today: 'the tool and its entry point come from the base branch', 'its configuration comes from the base branch', 'reads the branch as data', 'installs no dependency', agreed at the back brief with the "base branch" wording; flatten the block first with `' '.join(text.split())`, as `SharedBlocksReadmeExceptionTest` and `test_the_condition_is_the_one_the_block_states` do at `test_plan_documents.py:564` and `:584`, because a phrase wrapped at 70 columns straddles a line break), including that conditions 1 and 2 say "base branch" and not `develop`. Scope that negative assertion to the extracted numbered conditions, or assert the absence of the backticked token `` `develop` ``: the mandatory header names `shakenfist/development`, which contains the bare substring, so a whole-body `assertNotIn('develop', body)` fails on a correct block. It goes in that file and no other: `scripts/tests/test_hooks.py:360-400` fails any test class that names `templates/shared-blocks` or calls `load_canonical_block` / `SHARED_BLOCKS_DIR` while reading the real repository from outside the documents suite. Confirm `CanonicalSharedBlocksTest.test_real_canonical_blocks_parse` (`test_plan_documents.py:300-318`) still passes, since it iterates the directory and is what would actually fail on a bad marker. Then mutate the block once -- drop a condition -- and confirm your test fails, before restoring it from a saved copy (never `git checkout`, which discards uncommitted work) and proving the restore with `git diff --exit-code` over that file. |

#### Risks and mitigations

**The block is extracted before any adopter embeds it.** The fleet's
two-adopter rule governs the merge-process document, not this block,
and the plan already accepts extracting ahead of adoption because a
rubric with no copies is cheaper to get right once. The exposure is
that the wording is agreed with nobody. Mitigation: *Decisions* 1
records the one word the two sources disagree on, and the back brief
gates the wording before the block is written, so the choice is
reviewed rather than discovered in phase 3.

**fork-guards lands `#### The rubric` while this phase is open, and
the two texts diverge.** Mitigation: *Decisions* 2 makes re-pinning
the required action rather than a judgement call, and requires both
pins be recorded. Whoever implements 1a diffs
`PLAN-fork-guards.md` against `82d2220` first.

**A quoted complete marker creates a phantom block.** The regex is
not line-anchored, and this phase writes about markers more than any
other. Mitigation: 1a's brief names the parts without assembling
them, which the survey verified is what the existing briefs already
do; the 1c tripwire and
`CanonicalSharedBlocksTest.test_real_canonical_blocks_parse` both
fail on a malformed file. The ban outlives phase 1: once the
canonical file exists, `plan_blocks.py:112-114` stops skipping the
name, so a quoted complete `fork-safe-check` marker outside a fence in any plan
becomes a `plan-shared-blocks` finding on the next version bump.

**The "Blocks not yet required" section becomes a graveyard.** A
section for things nothing requires invites a second and a third
entry that nobody removes. Mitigation: phase 3 deletes
`fork-safe-check`'s entry when the criterion starts requiring it, and
that deletion is in step 3d's brief rather than left to whoever
notices.

#### Definition of done

1. `templates/shared-blocks/fork-safe-check.md` exists and
   `extract_shared_blocks()` over it returns exactly one block, named
   `fork-safe-check`, at version 1, whose text (markers inclusive) is
   not `None` and whose lines after the begin marker open with the standard
   "shared block; do not edit" header, wrapped as in
   `plan-planning-effort.md:2-4`, followed by a blank line.
2. The block names all four conditions, and conditions 1 and 2 say
   "base branch" rather than `develop`.
3. The provenance -- both sources, the pinned commit for each, and
   which wording was taken where they differ -- is in the README
   entry, and nothing between the block's markers carries a commit.
4. `fork-safe-check` appears in neither `PUSH_AUDIT_BLOCKS`
   (`scripts/audit/checks/plans.py:268-275`) nor
   `PLAN_TEMPLATE_BLOCKS` (`:1248-1258`).
5. `templates/shared-blocks/README.md` carries a "Blocks not yet
   required" section naming `fork-safe-check`, where its wording came
   from, and that no criterion requires it until the `merge-process`
   criterion lands.
6. A test in `scripts/tests/test_plan_documents.py` asserts the block
   parses and names the four conditions, and
   `test_hooks.py:360-400`'s suite-location tripwire passes with it in
   place.
7. `python3 scripts/audit-check.py --repo-path . --repo-name
   development` reports the same pass / fail / not-applicable counts
   as `main` at the phase's base commit, and the set of failing check ids is the same (at
   planning time, only `review-coverage`); differences confined to
   `error` on the `gh`- or network-backed checks are excluded, and
   are re-run once before being reported. Record both runs' counts in the pull request,
   not just the claim that they match.
8. `scripts/tests/test_plan_documents.py` and
   `scripts/tests/test_plans.py` pass, and `pre-commit run
   --all-files` exits 0.
9. Phase 2a's brief instructs a read of shakenfist's default branch
   and records `baaa74206f` as the landing commit with content at
   `5235c88323`, and the three substantive changes since
   `dabd7acb59` are named in the phase 1 survey.

#### Back brief

Before executing any step of this phase, back brief the operator on
your understanding of it and how the work you intend to do aligns
with it.

One gate beyond the usual: **bring the proposed wording of the four
conditions before writing the block.** Re-wording a block after it
ships costs a version bump and a re-copy in every adopter, while
re-wording a proposal costs a sentence. The specific thing to put in
front of the operator is the *Decisions* 1 choice -- "base branch"
over `develop` -- together with the two source wordings side by side,
so the portable spelling is agreed rather than assumed.

**Execution notes** (2026-12-18, AEDT).

- Back brief answered: conditions 1 and 2 say "the base branch", with
  both source wordings put side by side; and this session may push and
  open the pull request.
- *Decisions* 2's re-pin did not fire. `PLAN-fork-guards.md` is
  byte-unchanged since `82d2220` and `#### The rubric` has not landed,
  so there is one pin to record rather than two.
- Steps ran 1a, then 1b, then 1c, strictly in sequence: all three
  write to one worktree, and two of them run `pre-commit` over it.
- The branch is `merge-process-phase-01-fork-safe-check` rather than
  the `-rubric` the planning pull requests used. The reason recorded
  here at the time -- that reusing the name would have been refused as
  a non-fast-forward -- was wrong. `0936bc6`, where the remote
  `-rubric` branch still points, is the first commit of #584 and so an
  ancestor of `main`; a branch of that name cut from `main` would have
  pushed as a fast-forward. The rename was harmless and unnecessary.
- Step 1c's row originally said to restore the mutated block with
  `git checkout -- <file>`; the project requires a saved copy for any
  test mutation, so the row now says that and the restore was proven
  with `git diff --exit-code`.
- The block carries one sentence beyond what step 1a's row specified:
  `stestr` and `pytest` never qualify, because running a test suite
  executes the branch. It is `MERGE-TEMPLATE.md`'s, it is true of any
  test runner, and it answers the question a reader most often
  arrives with. `MERGE-TEMPLATE.md`'s `skillsaw` and Wave 0 sentences
  beside it stayed out as one repository's.
- The block's flake8 sentence is this phase's own wording, added in
  review: it says `flake8` meets condition 2 only with the base
  branch's configuration (`--isolated` or `--config`), because
  `[flake8:local-plugins]` executes branch code. Neither source says
  so. The block stays at `v1`, since nothing embeds it yet, and its
  test still pins version 1.
- Condition 3 keeps the `*data*` emphasis `MERGE-TEMPLATE.md` carries;
  `PLAN-fork-guards.md:969` writes it unemphasised. The draft had
  dropped it so that 1c's pinned phrase would match without
  stripping asterisks; the test pins the asterisked form instead,
  which is what `test_the_condition_is_the_one_the_block_states`
  already does.
- Two claims in step 1b's draft were wrong and were corrected before
  committing. It cited the existence-versus-safety sentence by a
  quoted phrase that occurs nowhere in `PLAN-fork-guards.md`, which is
  worse than a bare line number because it reads as checkable; the
  anchor is now "Byte-identity carries only half". And it said the
  audit does not look for an unrequired block, where `plan-shared-blocks`
  does check the *version* of every block a live plan carries without
  consulting a requirement list. It reads only indexed, non-terminal
  plans, ignores fenced markers and never compares a plan copy's
  body, so a copy in a plan is protected against a stale version and
  not against drifted wording until phase 3. A copy in `PUSH-AUDIT.md`
  or `PLAN-TEMPLATE.md` is already compared body and version, because
  `push-audit` and `plan-template` validate every embedded block.
- `scripts/audit-check.py`: 46 pass, 1 fail, 30 not-applicable both on
  this branch and on `main` at `7cc7a8d`, `review-coverage` the only
  failure in each, nothing in error. Run twice, once by the step and
  once in the management session after the README changed.
- Mutation checks, both restored from a copy: dropping condition 4
  fails `test_names_all_four_conditions` and the ordered-numbering
  assertion; rewriting condition 1 to say `develop` fails two
  assertions.

### Phase 2: extract the merge-process blocks

Unblocked. shakenfist/ryll, shakenfist/client-python-k3s and
shakenfist/shakenfist all carry a landed copy, which is the condition
and one more than it asks for. shakenfist's is the only copy written
around an approval boundary, and 2a's deliberate-or-accidental
judgement is better made with it than without, so there is nothing
left to wait for.

The mechanism this phase chooses is not the one
`development#574` proposed, and the reason is
`docs/templates.md`. That page requires a template that stays a
template to answer one question in its README -- how is drift in
its copies caught -- and ranks the answers: byte comparison is
strongest, comparison outside a delimited customisation region is
next. Neither fits these three copies, and 2a measured why. The
shared part is not the minority this section first guessed at but
the majority, 52 to 64 per cent of each copy; what defeats a customisation
region is that the differences are interleaved through the shared
text rather than gathered anywhere a boundary could follow, and
one copy is wrapped to a different width throughout. So the
relationship is inverted:
the canonical wording lives in shared blocks embedded in each
repository's own `MERGE-TEMPLATE.md`, and everything outside the
blocks is that repository's own. That is also the thing
`development#574` actually asks for -- a record of which
differences are deliberate -- because a block is exactly a
statement that a passage is shared on purpose.

Planning effort: high. The phase turns on which passages are shared
on purpose, which is a judgement about three maintainers' intent
rather than a measurement, and on what a block's byte-identity
requirement costs the adopters.

#### Scope

In scope: measuring what the three copies actually share; writing one
shared block per shared passage into `templates/shared-blocks/` at
v1; extending the README's *Blocks not yet required* section to cover
them; and `templates/merge-process/README.md`, a template directory
that ships no file of its own.

Out of scope, and each for a stated reason:

* **Changing any adopter's copy.** Extraction and adoption are
  separate. An adopter's conversion is a pull request in that
  repository, and the fleet sweep is phase 4.
* **The `merge-process` criterion.** Phase 3. Nothing this phase
  writes is required by anything, exactly as `fork-safe-check` is
  not.
* **Asserting the `##` heading skeleton.** See *Decisions* 1. The
  survey withdrew the premise that there is a shared skeleton, and
  asserting one is a criterion's job.
* **ryll's missing `## Step 1`.** 2a judges whether it is deliberate
  and records the judgement; it does not fix it. If the verdict is
  accidental, that is an issue and a phase 4 item.

#### What the survey found

The survey read the Phase 2 section against the tree and the three
default branches. The previous text of this section was wrong in
three places, each corrected here rather than left for a reader to
trip over.

1. **There is no README inventory.** 2b's brief said to add each
   block to "the README's inventory".
   `templates/shared-blocks/README.md` has four sections -- Format,
   How the audit uses these, Updating a block, and *Blocks not yet
   required* at `:107` -- and no inventory. The new blocks belong in
   *Blocks not yet required*, because like `fork-safe-check` they
   will be in no requirement list.
2. **There are no "wording rules the three copies agree on".** 2b's
   brief invoked them. The only wording rule in the tree is the one
   phase 1 wrote: *prefer the portable spelling where both copies
   state a condition* (`templates/shared-blocks/README.md:~128`).
   It is this repository's rule, not an agreement between copies.
3. **The `##` heading skeleton is not shared.** This section claimed
   it was. Two independent divergences, both on the default branches:

   | Copy | Pin | `## Step 1` | Wave headings |
   |---|---|---|---|
   | shakenfist/ryll | `71a192ca` | absent (Step 0 then Step 2) | em dash |
   | shakenfist/client-python-k3s | `523dbcc` | present | `--` |
   | shakenfist/shakenfist | `baaa74206f`, content `5235c88323` | present | em dash |

   So ryll is the outlier on Step 1 and client-python-k3s is the
   outlier on punctuation, and no two copies are outliers together.

The survey confirmed the rest, and that is worth saying plainly: the
line and byte counts (ryll 655 lines / 27,586 bytes;
client-python-k3s 714 / 32,176; shakenfist 971 / 43,624), the 66
added and 35 removed lines between `dabd7acb59` and `5235c88323`,
the 23-repository and 20-of-23 figures at `:211-223`, shakenfist's
four extra `###` sub-sections and its Step 7 title, and that all
four candidate passages exist as headings in all three copies. It
also confirmed `templates/merge-process/` does not exist and that
`docs/templates.md:82-87` ranks the drift answers as this section
describes.

Two claims this section makes are measurements for 2a rather than
facts, and are labelled as such below: that the shared part is the
minority rather than the majority, and that everything beyond the
known-deliberate differences is additive rather than divergent.
Ryll's missing Step 1 is already a counter-example to the second.

#### What 2a measured

Every copy was read from its default branch, never from a working
tree -- ryll's is checked out on `release-0.4.0`. The pins actually
read, on 2026-12-18:

| Copy | Pin read | Read as | Lines / bytes |
|---|---|---|---|
| shakenfist/ryll | `origin/develop` at `1fc362e1`, blob `0140d2ec` | `git show origin/develop:MERGE-TEMPLATE.md` | 655 / 27,586 |
| shakenfist/client-python-k3s | `origin/develop` at `523dbcc5`, blob `04798c6c` | `git show origin/develop:MERGE-TEMPLATE.md` | 714 / 32,176 |
| shakenfist/shakenfist | `develop` at `7cb1e31f`, blob `658006c6` | `git show develop:MERGE-TEMPLATE.md` | 971 / 43,624 |

All six counts match the survey's. Two of the pins above are not the
ones the survey recorded, and neither changes a finding. Ryll's
default branch has moved to `1fc362e1`, with `71a192ca` an ancestor
of it, and `MERGE-TEMPLATE.md` is blob `0140d2ec` at both, so the
file is byte-identical at the survey's pin and at this one.
Shakenfist's `5235c88323` is a commit, not a blob: it is the last
content commit on the `merge-template` branch, and
`5235c88323:MERGE-TEMPLATE.md`, `baaa74206f:MERGE-TEMPLATE.md` and
`develop:MERGE-TEMPLATE.md` are all blob `658006c6`, so the file has
not changed since #5311 merged.

Two differences run through the whole of client-python-k3s's copy
and account for most of its adopter cost. Its prose is wrapped
wider -- about 65 columns against the other two's 60 -- so almost
every shared paragraph is broken at different points; and it
contains no em dash at all, writing `--` in all 51 places the other
two write one. Neither is a repository constraint. Nothing in that
repository lints for either, `tools/check-bidi.sh` looks for Trojan
Source and homoglyphs rather than punctuation, and four of its own
plan files do use em dashes, so the uniform `--` is this one file's
house style and not the repository's. Shakenfist is not wholly
consistent either: it writes `--` four times, all inside the Step 7
fork section that is its own.

Both claims this section labelled as measurements rather than facts
are false as stated.

* **The shared part is the majority, not the minority.** Normalising
  only wrapping and the dash, 140 of ryll's 220 non-blank
  paragraphs, list items, table rows and fenced lines (64 per cent)
  appear in all three copies, as do 140 of client-python-k3s's 219
  (64 per cent) and 140 of shakenfist's 268 (52 per cent). Byte for
  byte and before any normalisation, 408 of ryll's 655 lines (62 per
  cent) are already identical to shakenfist's.
* **Not everything beyond the known-deliberate differences is
  additive.** Ryll's missing Step 1 is one counter-example. There
  are four more, each a substitution rather than an addition:
  client-python-k3s's rewrap and dash substitution; Step 6's
  "robustness / platform issues" against its "robustness and
  conformance issues"; Step 8's `/loop` against its
  `/respond-to-ci`; and three incompatible spellings of the
  `PUSH-AUDIT.md` cross-reference.

One row per passage two or more copies share, in document order.
"Adopter changes" is organised by repository, because adoption is
one pull request per repository. Where a cell says "none", that
copy already carries the passage byte for byte and its pull request
would only wrap the passage in markers.

The column was first written on the assumption that a block would
carry the em dash the majority of copies use, and so that
client-python-k3s would restore one wherever it writes `--`. That is
backwards. Not one of the canonical blocks in
`templates/shared-blocks/` contains an em dash; every one of them
writes ` -- `, so a block written here does too. The dash work
therefore lands on ryll and shakenfist, whose dashes change, and
client-python-k3s's are already correct. The cells below were
corrected to that direction, with the counts re-measured from
shakenfist's copy.

| Passage | Copies | Deliberate or accidental, and why | Adopter changes |
|---|---|---|---|
| The title line, `# Merging an external contributor's PR` | all three | Deliberate: the document has one name across the fleet. | ryll none; k3s none; shakenfist none. One line, so not block material on its own. |
| Philosophy lead-in and principles 1, 2, 4, 5 and 6 | all three | Accidental where they differ. These are the project's stance on external contributions, not any repository's circumstances, and a maintainer who improved one would want all three. | ryll replace 6 em dashes with `--`; k3s rewrap about 33 lines and move its `automated_reviewer` sentences out of principle 4 into prose after the list, its `--` already matching the block; shakenfist replace the same 6 em dashes, with principle 7 left outside the block. |
| Philosophy principle 3, the follow-up plan before merging | all three | Accidental for the three shared sentences. Ryll's appended "See `docs/plans/PLAN-pr23-followup.md` ... for the canonical example" is its own history, and deliberate. | ryll drop the appended example sentence from the block body, keeping it as prose after the list if still wanted; k3s rewrap 2 lines; shakenfist none. |
| The `## Process overview` mermaid flowchart, nodes s0 to s8 and the edge line | all three | Cannot tell. Fourteen of its fifteen lines are byte-identical in all three; the fifteenth is node s7, which tracks the Step 7 title that this section already lists as known-deliberate. Whether the node's label should be shared is the Step 7 question, which phase 4 owns. | ryll none; k3s none -- its diagram is byte-identical to ryll's; shakenfist would have to drop "approves and" from s7. A block cannot exclude one line inside a fence, so no block until the Step 7 title is settled. |
| "Throughout, REVIEW-STATE.md is updated whenever a step completes ..." | all three | Accidental: the difference is wrapping alone. | ryll none; k3s rewrap 3 lines; shakenfist none. |
| Step 0's lead-in, the three teachy-level options, and the "ask once at the start" sentence | all three | Accidental for the shared text. The `PR-COMMENT-DRAFT.md` parenthesis in client-python-k3s's **Light** option is its own local-file convention, and deliberate. | ryll replace 4 em dashes with `--`; k3s rewrap 14 lines and move the `PR-COMMENT-DRAFT.md` parenthesis out of the shared sentence, its `--` already matching; shakenfist replace the same 4 em dashes. |
| Step 0's paragraph on copying `REVIEW-STATE-TEMPLATE.md` into the worktree | all three | Accidental. Client-python-k3s appends "`.gitignore` carries it so that a `git add -A` cannot take it by accident", which is true of shakenfist as well -- both repositories carry the entry -- and false only of ryll, which does not. That is an improvement two copies have and one was not told about. | ryll replace 1 em dash with `--`; k3s rewrap 9 lines and lift its appended `.gitignore` sentence out of the block, its `--` already matching; shakenfist replace the same 1 em dash. The block takes the wording ryll and shakenfist share, because the appended sentence is a claim about one repository's `.gitignore` and ryll's does not carry the entry; adding that entry to ryll is a separate phase 4 item if anyone wants it. |
| The `## Step 1: Operator's first-pass read` heading | k3s and shakenfist | Deliberate that the bodies differ: they share no sentence, and each describes its own repository's ordering. The heading itself is shared. | ryll see the judgement below; k3s none; shakenfist none. Heading only, so not block material. |
| "These tools are run first because they cannot be manipulated by adversarial content in the diff ..." | all three | Accidental: ryll's and shakenfist's are byte-identical and client-python-k3s differs only by wrapping and one dash. | All three replace "comes from `develop`" with "comes from the base branch", which the block states as a rule and `fork-safe-check` already words that way. Beyond that: ryll replace 1 em dash with `--`; k3s rewrap 6 lines, its `--` already matching; shakenfist replace the same 1 em dash. One of the two cleanest block candidates in the document. |
| The Wave 0 invocation, `bash <(git show origin/develop:tools/wave0-scan.sh) pr<NN>-review` | all three | Deliberate and already identical: the same script name and the same base-branch-only invocation. | ryll none; k3s none; shakenfist none. One fenced line. |
| The Wave 0 check table's "Unicode safety", "Unicode in metadata" and "Prompt-injection shapes" rows, and separately its "Smuggled agent instructions" row | all three | Deliberate that they are shared: these four checks read the branch as data with base-branch tooling, so they are repository-independent by construction, and all four rows are byte-identical in all three copies. | ryll none; k3s none; shakenfist none. Not blockable: the markers are HTML comments and would sit inside a GFM table, and shakenfist's two extra gitleaks rows separate the fourth row from the other three. |
| "A branch that edits the scanners' own documentation, this file and `tools/wave0-scan.sh` included ..." | all three | Accidental: ryll's and shakenfist's are byte-identical, client-python-k3s differs by wrapping alone. | ryll none; k3s rewrap 4 lines; shakenfist none. Five lines in ryll's and shakenfist's copies, and a clean block candidate. |
| "Each scanner was chosen, and is invoked, so that the contributor cannot pick what runs or what passes." | all three | Accidental for that sentence, which is the principle; the rest of the paragraph names each repository's own scanners and is deliberate. | ryll none; k3s rewrap 2 lines; shakenfist none. One sentence, so block material only if the paragraph is split after it. |
| Fetching the contributor's branch, the `git fetch` fence, and the paragraph on what checking out does and does not run | ryll and k3s | Accidental. Shakenfist replaced it with a fetch that checks nothing out until Wave 0 has cleared, on a reason that holds everywhere -- no installed `post-checkout` hook runs against the fork's tree. A maintainer told that ryll and client-python-k3s still check out first would want them changed. | ryll and k3s would each have to adopt shakenfist's procedure, which is a change to what the operator does and not a rewording; shakenfist none. Not block material until all three agree on the procedure, so this is an issue and a phase 4 item rather than a block. |
| "If any of these fail or surface something, stop and escalate to the operator before spending compute on the LLM waves, and before approving CI." | ryll and k3s | Cannot tell. Shakenfist has no equivalent sentence, and it is not clear whether that is because its Step 7 section says the same thing at greater length or because the sentence was simply not carried over. | ryll none; k3s rewrap 2 lines; shakenfist would have to add the sentence, which is the part nobody can judge from the wording. |
| The `### What CI adds, and why it is not a substitute` and `### Known alternatives` headings | all three | Deliberate that only the headings are shared: every sentence under them names a repository's own CI lanes and its own candidate tools. | ryll none; k3s none; shakenfist none. Headings only. |
| Step 3's "Goal: catch anything that could harm our runtime state, our users, or our supply chain. These run in parallel." | all three | Accidental: identical in ryll and shakenfist, wrapping only in client-python-k3s. | ryll none; k3s rewrap 2 lines; shakenfist none. |
| The 1a brief: the question, the "Look at:" bullets on comments, string literals, markdown files and unclear new files, the severity sentence, and the self-exposure note | all three | Accidental for the frame. Shakenfist's extra bullet on `AGENTS.md` and its paragraph on this repository's own review bots are additions and deliberate; client-python-k3s's additions are deliberate too but sit *inside* three of the shared bullets' sentences. | ryll replace 2 em dashes with `--`; k3s rewrap 16 lines and lift its kubectl-fixture, comment-length and `docs/` clauses out of the shared bullets into prose after the list, its `--` already matching; shakenfist replace the same 2 em dashes, with its extra bullet and paragraph outside the block. The hardest adoption in the document, because of where client-python-k3s's additions sit. |
| The 1b brief: "Review supply-chain-relevant changes in the diff:" and the closing "Report anything that doesn't fit the contributor's stated goal for the PR ..." | all three | Accidental for both fragments; the dependency-manifest bullets between them name each toolchain and are deliberate. | ryll none; k3s rewrap 3 lines; shakenfist none. Two short fragments either side of repository-specific material, so two blocks or none. |
| The 1c brief's closing "Report findings with severity (critical / high / medium / low / informational). For each finding, state the file, line, vulnerability class, and a recommended fix." | all three | Accidental: identical in ryll and shakenfist, wrapping only in client-python-k3s. | ryll none; k3s rewrap 3 lines; shakenfist none. |
| The Wave 1 and Wave 2 briefs' cross-references to `PUSH-AUDIT.md` | all three | Deliberate by necessity, and accidental in one detail. The section identifiers differ because each repository's `PUSH-AUDIT.md` numbers its sections differently: ryll's "section 1b" is shakenfist's "2a. Code quality". Only the citation style is accidental -- ryll alone writes the filename without backticks. | ryll put `PUSH-AUDIT.md` in backticks in four places; k3s none; shakenfist none. The sentences themselves are not block material: their referents genuinely differ. |
| Step 4's "Only run wave 2 after wave 0 and wave 1 pass or their findings have been triaged." | all three | Accidental: identical in ryll and shakenfist, wrapping only in client-python-k3s. | ryll none; k3s rewrap 2 lines; shakenfist none. |
| The seven sub-agent setting tables, 1a to 1c and 2a to 2d, with their model, effort and isolation values | all three | Deliberate: the same seven sub-agents at the same model, effort and isolation in all three copies, byte for byte, which is the strongest agreement in the document. | ryll none; k3s none; shakenfist none. Not one block: each table sits under its own heading, separated by repository-specific briefs, so this is seven six-line blocks or none. |
| The whole of `## Step 5: Triage`: the lead-in, the four-class table, the bias-toward-follow-up paragraph and the closing sentence | all three | Accidental: ryll's and shakenfist's twenty lines are byte-identical, and client-python-k3s differs by wrapping alone. The triage classes are the process, not any repository's circumstances. | ryll none; k3s rewrap 8 lines; shakenfist none. The cleanest block candidate in the document, and the largest. |
| Step 6's "This step is **mandatory** and happens **before merge**", the six plan-section bullets and the "Also update:" lead-in | all three | Accidental. Ryll's and shakenfist's bullets are byte-identical; client-python-k3s writes "robustness and conformance issues" where the other two write "robustness / platform issues", which is wording drift with nothing behind it. Its other three bullet additions are its own tooling and deliberate. | ryll replace 6 em dashes with `--`; k3s rewrap 7 lines, take "robustness / platform issues", and lift its mutation-check and closed-issue clauses out of the shared bullets, its bullet dashes already matching; shakenfist replace the same 6 em dashes. The sentence naming the model plan file differs in all three and stays outside the block. |
| Step 7's opening paragraph, "The operator, not the assistant, kicks off CI on the PR and monitors it ..." | ryll and k3s | Deliberate. Shakenfist rewrote it to put the approval click in the operator's hands, which is the Step 7 coupling this section already lists as known-deliberate. | ryll none; k3s rewrap 3 lines; shakenfist would have to drop "approves the workflow run and", which is exactly what phase 4 must decide rather than assume. |
| The `### Approving CI on a fork is a privileged act` heading and its first paragraph, "For a pull request from a fork, read this before clicking anything. Wave 0 and Wave 1 must be clear first." | all three | Accidental: identical in ryll and shakenfist, wrapping only in client-python-k3s. Everything after that paragraph is each repository's own fork posture and is deliberate. | ryll none; k3s rewrap 2 lines; shakenfist none. A clean three-line block candidate. |
| Step 8's lead-in and items 1 and 2 | all three | Accidental for the shared text; client-python-k3s's merge-queue sentences in item 1 describe a queue the other two do not have the same way, and are deliberate. | ryll none; k3s rewrap 8 lines and move its merge-queue sentences after the list; shakenfist none. |
| Step 8 item 3, the CI-babysitting skill reference | all three | Cannot tell. Ryll cites the `/loop` skill, client-python-k3s the `/respond-to-ci` skill and shakenfist names none. The skills are the operator's and not any repository's, so all three could cite either, but `/loop` and `/respond-to-ci` are not the same tool and nothing in the wording says which one the sentence wants. | Unresolved in all three until somebody says which skill the sentence means. No block. |
| Step 8 item 4, the CodeQL check on the post-merge push | all three | Deliberate. Ryll's added explanation -- that CodeQL skips fork pull requests, so the green `Analyze` means the job was skipped -- is true of ryll and false of shakenfist, whose own Step 2 records that CodeQL's autobuild does run on an approved fork pull request. | ryll none; k3s rewrap 1 line; shakenfist none. Only the one-sentence item is shared, and it is short. |
| The whole of `## Step 9: Maintain REVIEW-STATE.md` | all three | Accidental. Client-python-k3s is identical to ryll but for wrapping and six dashes, and shakenfist differs in exactly one bullet, where it folds in a CI-approval record -- which is the Step 7 coupling again, and deliberate. | ryll replace 5 em dashes with `--` in the shared text; k3s rewrap 17 lines, its `--` already matching; shakenfist replace the same 5, with its CI-approval bullet left outside the block. The second-cleanest block candidate, if the bullet list is split at that bullet. |
| The `## Management session checklist` lead-in and its shared items | all three | Accidental for the shared items. Each copy's extra items name its own tooling and are deliberate; so is each omission that follows from a repository's own `.gitignore` or plan tooling. One omission is not: neither ryll nor client-python-k3s has a Step 1 item, and client-python-k3s does define a Step 1, so its own checklist omits a step it carries. | ryll none for the shared items; k3s rewrap 24 lines and add the Step 1 item it is missing; shakenfist none. The shared items are not contiguous in any copy -- every copy interleaves its own -- so this is several small blocks or none. |

What each repository's single adoption pull request would contain,
assuming phase 4 takes every block the rows above support:

* **shakenfist/ryll.** Its wrapping already matches, and its copy is
  byte-identical to shakenfist's wherever both carry a passage, so
  its only wording change inside the blocks is punctuation: about 25
  em dashes to replace with `--`. Two edits outside the blocks --
  drop the PR-23 example sentence from philosophy principle 3, and
  backtick `PUSH-AUDIT.md` in four cross-references -- plus wrapping
  the blocks in markers.
* **shakenfist/client-python-k3s.** Every block it adopts has to be
  rewrapped to about 60 columns, about 165 lines in all; its
  additions inside the shared bullets and sentences have to be
  lifted out into prose around the blocks; "robustness and
  conformance issues" reverts to "robustness / platform issues"; and
  its checklist gains the Step 1 item. Its dashes need no work at
  all, which is the correction described above.
* **shakenfist/shakenfist.** Its wrapping already matches too, so
  like ryll its only wording change inside the blocks is the same
  25 em dashes. The rest of its work is placing markers so that its
  four extra sub-sections, principle 7, its Step 9 CI-approval
  bullet and its own Step 7 wording all fall outside the blocks.

Client-python-k3s is still the largest of the three, but not by the
margin the first draft of this section claimed. Its 165 rewrapped
lines against about 25 single-character substitutions each in the
other two is a sixfold difference rather than the difference between
work and no work, and all three pull requests are now mechanical
rather than one of them being so.

**Ryll's missing `## Step 1` is accidental.** The evidence is
internal to ryll rather than comparative. Its own process-overview
flowchart carries node s1, "Step 1: operator does a first-pass read
(already done before invoking this template)", and its philosophy
principle 4 makes the operator's read the first layer of defence in
depth; the headings then run Step 0, Step 2, with nothing renumbered.
A deliberate decision to drop a step would have removed the node and
closed the numbering. So the document promises a Step 1 that it never
defines. This is a hole rather than drift, and it cannot be filled by
copying a block: client-python-k3s's Step 1 body and shakenfist's
share no sentence, so there is no canonical wording to take. Ryll's
copy is not changed here. It is an issue and a phase 4 item, and the
smallest honest fix is a Step 1 section in ryll's own words -- two or
three sentences -- plus the checklist item that goes with it.

#### Decisions

1. **The heading skeleton is 2a's finding, not this phase's
   premise, and asserting it moves to phase 3.** The survey
   disproved the claim that it is shared. Two of the three copies
   would have to change before a skeleton could be asserted at all,
   and which of them changes depends on whether ryll's missing Step
   1 is deliberate -- precisely the judgement 2a exists to make.
   Asserting a skeleton is also a criterion's job, and the criterion
   is phase 3. So 2c describes the skeleton question and cites 2a's
   measurement; it asserts nothing.

2. **A block's wording wins, and the adopters change to match.** A
   block is byte-compared: `normalize_block`
   (`scripts/audit/text/shared_blocks.py:46-55`) strips trailing
   whitespace and normalises line endings and nothing else, so an em
   dash where another copy writes `--` is drift. The alternative was
   to choose block boundaries that dodge each disagreement, and that
   is the tail wagging the dog -- it would carve a shared passage
   into fragments to avoid a dash. The cost lands on the adopters,
   so **2a's table carries a column naming what each adopter would
   have to change to match**, and phase 4 inherits a list rather
   than discovering one. This is the decision a reviewer is most
   likely to argue with, and the argument against it is real: it
   makes adoption a wording change in three repositories rather than
   a wrapping of text already there.

3. **The new blocks go in *Blocks not yet required*, and 2b
   generalises that section's prose.** Phase 1 wrote it about one
   block: it says "`fork-safe-check` is such a block" and its
   opening sentence is singular.
   `ForkSafeCheckBlockTest.test_not_yet_required_section_tracks_the_requirement_lists`
   (`scripts/tests/test_plan_documents.py`) asserts the section
   names both `fork-safe-check` and `merge-process`, so 2b keeps
   both named while making the prose plural. The section is deleted
   wholesale when phase 3's criterion lands, which is why it is
   worth no more effort than that.

4. **Every block is v1 and is required by nothing.** Same shape as
   `fork-safe-check`. `plan-shared-blocks` compares the version only
   (`scripts/audit/checks/plan_blocks.py:115`), while `push-audit`
   (`scripts/audit/checks/plans.py:1870`) and `plan-template`
   (`:1933`) compare version and body through
   `validate_shared_blocks`. So a copy embedded in a plan is
   version-checked and a copy in `PUSH-AUDIT.md` or
   `PLAN-TEMPLATE.md` is body-checked, and neither of those is where
   these blocks go.

5. **Any test these steps add lives in the documents suite.**
   `scripts/tests/test_hooks.py:360-400` fails a test class that
   names `templates/shared-blocks` or calls `load_canonical_block`
   or `SHARED_BLOCKS_DIR` while reading the real repository from
   outside `scripts/tests/test_plan_documents.py`. A test written
   anywhere else passes by hand and fails in `pre-commit`.

6. **No table in this plan writes a complete begin marker outside a
   code fence.** `extract_shared_blocks` runs an unanchored regex
   over whole content and would find it as a real block
   (`development#583`, open). Refer to a block by name, or fence the
   example.

#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | Read all three `MERGE-TEMPLATE.md` copies on their default branches and produce a table, in this plan, with one row per passage that two or more copies share: the passage, which copies carry it, whether the differences between them are deliberate (a repository's language, toolchain or CI posture) or accidental (one copy improved and the others not told), and **what each adopter would have to change for a block of that passage to match byte for byte** (see *Decisions* 2 -- phase 4 inherits this column). Record the pin you read: ryll `71a192ca`, client-python-k3s `523dbcc`, shakenfist content `5235c88323` behind merge commit `baaa74206f`. Those pins and the counts in *What the survey found* are from 2026-12-18 and are yours to re-measure, not to trust; never record "no `MERGE-TEMPLATE.md`" from an unqualified read of shakenfist's default branch, a read this plan has already got wrong once. Judge "accidental" by whether a maintainer would want both copies changed together; where you cannot tell, say so in the row rather than picking. Known deliberate: shakenfist's four extra `###` sub-sections and its Step 7 title ("Operator approves and runs CI" against the others' "Operator runs CI"). Known divergences you must account for: ryll has no `## Step 1: Operator's first-pass read`, and client-python-k3s writes `--` where the other two write an em dash in the wave headings. Judge ryll's missing Step 1 explicitly -- it is the counter-example to this plan's "additive rather than divergent" claim -- and if you find it accidental, say so and leave it to phase 4. Candidate passages, to confirm rather than assume: the philosophy principles; the wave model (0, 1a to 1c, 2a to 2d) and what each wave is for; the triage categories; and the `REVIEW-STATE.md` discipline. |
| 2b | high | opus | none | From 2a's table write one shared block per shared passage into `templates/shared-blocks/`, following the format in that directory's README. Each block is v1 and is required by nothing. Where the copies disagree on wording, apply the rule phase 1 wrote -- *prefer the portable spelling where both copies state a condition* (`templates/shared-blocks/README.md:~128`) -- and record in the README which spelling you took and why, as the `fork-safe-check` provenance prose does. Then extend the *Blocks not yet required* section at `templates/shared-blocks/README.md:101` to cover the new blocks: it is currently written about one block, so make its prose plural while keeping both `fork-safe-check` and `merge-process` named, because `ForkSafeCheckBlockTest.test_not_yet_required_section_tracks_the_requirement_lists` asserts both. Do not change any adopter's copy. Any test you add goes in `scripts/tests/test_plan_documents.py` and nowhere else (*Decisions* 5). |
| 2c | medium | sonnet | none | Write `templates/merge-process/README.md`. It ships no file of its own: it names the blocks 2b wrote and, as `docs/templates.md:62` requires of any template that stays a template, answers how drift in its copies is caught -- "the blocks are byte-compared; everything else is the repository's own". Say plainly that there is no byte-identical document template and why, citing 2a's measured difference between the copies. On the `##` heading skeleton, state the question and cite 2a's table; assert nothing (*Decisions* 1), and say that phase 3 decides whether the criterion asserts a skeleton. Add a `templates/merge-process/` bullet to the `## Templates` list in `README.md`, in the shape of the `templates/shared-blocks/` entry at `README.md:98` (the `## Templates` heading itself is at `:52`); the entries are full GitHub URLs, not relative links. |

#### Risks and mitigations

* **2a judges "deliberate" from wording alone.** The row is then a
  guess wearing a verdict's clothes. Mitigation: the brief requires
  "cannot tell" as an answer, and the management session rejects any
  row whose evidence is only that the wording differs.
* **The adopter column makes phase 4 look larger than it is.** It
  will list a dash in three places as readily as a reworded
  paragraph. Mitigation: the column records the change, and phase 4
  decides what is worth a pull request; the management session
  checks that trivial and substantive edits are distinguishable in
  the table.
* **2b writes a block the copies cannot adopt**, because the passage
  it covers is only shared in outline. Mitigation: every block must
  trace to a 2a row whose adopter column is filled in; a block whose
  row says "cannot tell" is not written.
* **The README section is edited twice**, once here and once when
  phase 3 deletes it. Mitigation: accepted, and the reason is in
  *Decisions* 3. The cheaper alternative -- leaving the prose
  singular and wrong -- fails the test phase 1 wrote.
* **A new test lands outside the documents suite** and passes by
  hand. Mitigation: *Decisions* 5, and `pre-commit run --all-files`
  catches it before the commit.

#### Definition of done

1. `templates/merge-process/README.md` exists, names every block 2b
   wrote, and contains the drift answer required by
   `docs/templates.md:62`.
2. `README.md`'s `## Templates` list has a `templates/merge-process/`
   bullet.
3. Every block 2b wrote parses as exactly one block at v1:
   `extract_shared_blocks` over each file returns a single
   `(name, 1, text)` tuple whose name equals the filename stem.
4. Every block file's prose lines are 70 characters or fewer, and a
   test in the documents suite says so for every file in
   `templates/shared-blocks/`. Markdown table rows are exempt, which
   this item first got wrong: `plan-file-conventions.md` and
   `subagent-step-guidance.md` carry rows wider than 70, so the
   unqualified `awk 'length > 70' templates/shared-blocks/*.md` it
   asked for never printed nothing. The qualified form is
   `awk 'length > 70 && $0 !~ /^[[:space:]]*\|/'`.
5. No block 2b wrote appears in any requirement list:
   `grep -n '<block name>' scripts/audit/checks/plans.py` returns
   nothing for each.
6. The *Blocks not yet required* section names every new block as
   well as `fork-safe-check`, and its prose is plural.
7. Each new block traces to a row in 2a's table, and no row whose
   deliberate-or-accidental verdict is "cannot tell" has a block.
8. 2a's table has a filled adopter column for every row that a block
   was written from.
9. `python3 -B -m unittest tests.test_plan_documents tests.test_plans
   tests.test_hooks` from `scripts/` reports OK.
10. `pre-commit run --all-files` exits 0.
11. `python3 scripts/audit-check.py --repo-path . --repo-name
    development` reports the same pass, fail and not-applicable
    counts as it did before the phase, or this section says which
    verdict moved and why.

#### Back brief

Before any step runs, the management session puts these to Michael:

1. **Decisions 2, the adopter cost.** A block's wording wins and the
   three copies change to match, including for a dash. The
   alternative is to choose block boundaries that avoid every
   disagreement. Confirm the direction before 2b writes anything,
   because it is cheap to decide now and expensive to redo.
2. **Whether ryll's missing `## Step 1` is in scope at all.** This
   plan says 2a judges it and phase 4 fixes it if accidental. The
   other reading is that it is ryll's business and this plan should
   not have an opinion.
3. **Whether the blocks should be written to adopt in one pull
   request per repository, or one per block across repositories.**
   Phase 4 executes it either way, but 2a's adopter column is
   organised by whichever answer holds.

**Execution notes** (2026-12-18, AEDT).

- The back brief was answered before any step ran: a block's wording
  wins and the adopters change to match, including for punctuation;
  2a judges ryll's missing Step 1 and phase 4 fixes it if accidental;
  and adoption is one pull request per repository, which is how 2a's
  adopter column is organised.
- Steps run strictly in sequence. All three write to one worktree and
  two of them run `pre-commit` over it, and 2b consumes 2a's table.
- 2a found both claims this section had labelled as measurements to be
  false, and the mechanism's stated reason is corrected above: the
  shared part is the majority, and it is interleaving rather than bulk
  that rules out a customisation region. The conclusion is unchanged.
- Two pins the survey recorded were stale and 2a corrected them.
  Ryll's default branch has moved to `1fc362e1`, where
  `MERGE-TEMPLATE.md` is the same blob as at `71a192ca`, and
  shakenfist's `5235c88323` is a commit rather than the content
  itself. Neither moved a measurement.
- The management session rewrapped one fragmented sentence in 2a's
  per-repository summary and changed nothing else in its table.
- The adopter column ran the dash the wrong way. No canonical block
  in `templates/shared-blocks/` contains an em dash; all 22 write
  ` -- `. So client-python-k3s's punctuation is already right and
  ryll's and shakenfist's is what changes, which is the opposite of
  what 2a recorded. 2b corrected every affected cell and the
  per-repository summary beneath them, and re-measured the counts
  from shakenfist's copy: 25 em dashes across the passages that got
  a block, not the 30 the summary charged to client-python-k3s.
- 2b wrote twelve blocks from the eighteen accidental rows and the
  two deliberate-and-identical ones, and the reasons for each
  omission are in `templates/shared-blocks/README.md` rather than
  here, because that is where a reader of the blocks will look.
- `fork-safe-check` had two prose lines over 70 columns, 71 and 99,
  from a review round on #591 that reworded the `flake8` sentence
  without rewrapping it. 2b rewrapped them, changing no wording and
  leaving the block at `v1` -- it has no adopters and no
  requirement, so there is nothing to invalidate -- and added the
  width guard that would have caught it. Nothing in `pre-commit`
  checked block width before.
- Definition of done 4 asked for an `awk` that could never print
  nothing, because two existing blocks carry markdown table rows
  wider than 70 columns. It is corrected above, and the guard
  exempts table rows for the same reason.
- The Wave 0 block is the one place a block departs from its
  sources. All three copies say its tools and configuration come
  from `develop`; the block says "the base branch", because that is
  the same rule `fork-safe-check` states in its conditions 1 and 2
  and a test pins that block against the spelling `develop`. Two
  blocks in this directory stating one rule two ways would be the
  defect, and the branch they are canonical on is `main`. The
  prompt-injection brief keeps `git diff develop...HEAD`, because a
  placeholder inside a command that gets pasted is a worse trap. The
  management session made that split, not 2b. (`audit-range-rule`
  later reversed it: see the versions section of
  `templates/shared-blocks/README.md`.)
- 2c's `README.md` bullet is two lines where its neighbours are
  three. `README_MAX_LINES` in `scripts/audit/checks/docs_content.py`
  is 150 and the file is now exactly at it, so a fuller bullet failed
  `readme-structure`. Recorded in *Future work*: the next template
  added cannot have a bullet at all.
- 2c claimed block byte-comparison was the strongest answer
  `docs/templates.md` accepts. It is not: that page ranks
  byte-comparing the whole copy first and comparing outside a
  customisation region second, and comparing inside delimited shared
  regions is a third shape that is weaker than both, because it says
  nothing about text no block covers. Corrected by the management
  session in the template's README.
- 2c left a bare phase number in `docs/templates.md`. The passage
  it added at `:94` ended "until that template's phase 3 criterion
  exists the README says so", where the convention permits a plan
  link and not a phase citation. It landed in `111dd76` and nothing
  recorded it, and the claim that nothing enforced it was wrong:
  `plan-phase-references` enforces it and had been failing on `main`
  ever since, naming that line. `7171c05` (#596) fixed the line.
  The passage still says no criterion enforces the third drift shape,
  which phase 3's step 3d makes false.

### Phase 3: the merge-process criterion

**Planning effort: high.** This repository's rule in
`PLAN-TEMPLATE.md` makes anything that changes what a criterion
means, or that reaches `audit-manage-issues.py`, a high-effort
phase, and this does both.

Six files, in the order *Adding a criterion* in
`docs/consistency-audits.md:613-715` lists them, plus the
`NETWORK_CHECKS` line that page adds at `:702` as a seventh. The
family module is new: `scripts/audit/checks/ci_workflows.py` is
3,160 lines and sitting exactly on its ratchet baseline
(`tools/source-size-baseline:13`), and this criterion is not a CI
criterion anyway. `PLAN-fork-guards.md` did put `ForkGuards` in
that module rather than a new one
(`scripts/audit/checks/ci_workflows.py:3062`), so the other choice
has a recent precedent; Decision 4 says why this phase does not
follow it.

The applicability test is the interesting part. "Has this
repository received an outside contribution" must be decided from
provenance -- a pull request whose `head.repo.full_name` differs
from its `base.repo.full_name` -- and not from an author
exclusion list, which is what the *Situation* measurement used and
which drifts the day the organisation gains a member. The two
counts will not agree, because members work from forks too, and
measuring the gap is this phase's first step rather than a thing
to assume.

#### Scope

In scope: the `merge-process` criterion and everything it takes to
make it real and enforceable -- a new check module, its tests, its
spec page, its registry and frozen-table lines, the measurement
that decides which repositories it selects, and the move of
`fork-safe-check` and the twelve `merge-process-` blocks out of
*Blocks not yet required* into a requirement list, with the
documents-suite guards that pin that state.

Out of scope, each for a stated reason:

* **A `##` heading skeleton.** Decision 1. Phase 2 deliberately
  left this to the criterion rather than deciding it, and the
  criterion declines it on the evidence phase 2 gathered.
* **The Step 7 lane-coupling assertion and the fleet sweep.**
  Phase 4 owns both. The sweep is what would make the three landed
  copies agree; this phase measures them and requires the blocks,
  it does not edit anybody's `MERGE-TEMPLATE.md`.
* **Extracting the sequencing rule as a shared block.** Decision 3.
  The step that did this was dropped in planning, and *Open
  questions* 4 is settled the other way in this commit.
* **Fixing shakenfist/development#583,** the unanchored shared-block
  begin-marker regex. The criterion becomes the third caller of
  `validate_shared_blocks` and the fourth criterion to compare
  embedded copies, so it inherits the bug; it is filed, not worked
  around in adopters' documents.
* **Amending `development#574`'s body.** The operator's, outside
  this plan, as *Open questions* 1 records.

#### What the survey found

The survey verified every factual claim this section made before
planning, against `main` at `8fd5e1b`. Six were wrong or stale and
are **corrected at their source in this commit**, so a later step
does not need to rediscover them:

| Claim as it stood | Verdict | What is true |
|---|---|---|
| `ci_workflows.py` is 2,613 lines | False | 3,160, and exactly at `tools/source-size-baseline:13` |
| shakenfist has "over 5,300 pull requests" | False | 3,662 (`pullRequests.totalCount`); 5,333 is the highest *number*, and issues and pull requests share that space |
| "the `##` skeleton phase 2c names" | False | 2c named none. `templates/merge-process/README.md:85-93` says the criterion decides whether to assert one |
| `REVIEW_TRACKING_TEMPLATE_COPIES` has a test that it agrees with a prose description, to mirror | Partly | The constant is at `scripts/audit/checks/review.py:107` and tests iterate it (`scripts/tests/test_review.py:611`), but no test compares it with README prose. That test is new work, not a mirror |
| `path_is_within` before `os.stat`, mirroring `release_rust.py:850-858` | Partly | That code calls `repo.read_blob()` then `os.stat()` and never calls `path_is_within`. Containment lives *inside* `read_blob` (`scripts/audit/repo.py:352`; `path_is_within` at `:202`), so mirroring it means calling `read_blob` and not reaching for `path_is_within` at all |
| `test_containment.py` covers `../`, absolute paths and symlinks | Partly | Symlink, dangling-link and directory cases are at `scripts/tests/test_containment.py:330-381`; the `../` and absolute-path cases are `test_a_relative_or_absolute_escape_reads_as_none` at `scripts/tests/test_repo.py:152` |

Two smaller corrections: `PLAN_TEMPLATE_BLOCKS`
(`scripts/audit/checks/plans.py:1248`) has an explanatory comment
above it, but it does not say "append last"; and 3c's claim to
"name all six" conflated the three frozen tables it names with the
six files `docs/consistency-audits.md` lists.

Everything else the section asserted about the audit framework
holds, which matters because the step briefs are built on it:
`GitHubClient` at `scripts/audit/github.py:67` and `FakeGitHub` at
`:129`; `self.skip()` at `scripts/audit/check.py:164` returning
`NOT_APPLICABLE`, with `applies()` at `:132`; `ToolFailure` at
`scripts/audit/check.py:38`, which `registry.run_check()` reports
as `error` and which touches no issue; `BypassActorIdentity` at
`scripts/audit/checks/github_config.py:615` with the model
docstring at `:637-666` and its skip at `:691`; `CHECKS` at
`scripts/audit/registry.py:33`, pinned by `FROZEN_CHECK_ORDER` at
`scripts/tests/test_metadata.py:457` and asserted at `:562`;
`NETWORK_CHECKS` at `scripts/audit_snapshot.py:42` with
`NetworkCheckListTest` at `scripts/tests/test_audit_snapshot.py:232`;
`FROZEN_METADATA` at `scripts/tests/test_metadata.py:59` and
`FROZEN_ISSUE_TITLES` at `scripts/tests/test_metadata.py:368`;
`validate_shared_blocks` at `scripts/audit/text/shared_blocks.py:123`,
comparing version at `:156` and body at `:161`, called from
`scripts/audit/checks/plans.py:1870` and `:1933`; `ScopeParseError`
at `scripts/audit/scope.py:38` with its anchor constants at
`:47-53`; and `audit-manage-issues.py --dry-run` at `:599`.

Three findings about the ground this phase lands on:

* **Nothing implements any of it yet.** Neither
  `scripts/audit/checks/contribution.py`,
  `scripts/tests/test_contribution.py` nor
  `docs/audits/merge-process.md` exists, and no file under
  `scripts/` mentions `MERGE-TEMPLATE` at all; the only
  merge-process references are the phase 2 block tests at
  `scripts/tests/test_plan_documents.py:359-439` and `:541`.
* **`PLAN-fork-guards.md` does not overlap.** Its
  `docs/audits/fork-guards.md`, new in #595, covers fork-reachable
  self-hosted jobs; `ForkGuards`
  is not in `NETWORK_CHECKS` and its applicability turns on workflow
  shape, not provenance. Its phase 6, which phase 4 of this plan is
  gated on, has not started -- that plan's phase 2 is blocked and its
  table still reads `In progress` for the phase #595 landed -- so
  phase 4 is further off than the table suggests.
* **The two-adopter condition still holds with no drift.** All three
  copies are on their default branches at the byte counts this plan
  measured: ryll `0140d2ec` (27,586), client-python-k3s `04798c6c`
  (32,176), shakenfist `658006c6` (43,624).

The fleet reading the old 3e turned on was re-read:
`docs/audits/compliance.md#plan-template` lists 30 rows, 14 of them
not `not_applicable`, so 13 repositories besides this one, of which
4 carry stale blocks -- client-python-k3s, divergulent,
kerbside-patches and occystrap. The numbers are unchanged; the date
was not a reading date at all, since `docs/audits/compliance.md:29`
records that page as generated 2026-12-14.

#### Decisions

1. **The criterion asserts no `##` heading skeleton.** Phase 2
   handed this decision here rather than making it
   (`templates/merge-process/README.md:85-93`), and the answer is
   no. The three copies do not share a skeleton to assert: ryll has
   no `## Step 1` at all, and client-python-k3s writes its wave
   headings with `--` where the other two use an em dash. That
   divergence makes any skeleton wrong for at least one copy, and
   the shape most likely to be written -- the union of the three
   copies' headings in canonical punctuation -- fails all three on
   the day it lands: ryll on Step 1, client-python-k3s on the dash,
   shakenfist on whichever heading it alone lacks. An
   intersection-shaped skeleton escapes that only by asserting so
   little that it is not worth a criterion. Either way the failures
   would be about typography and a missing back-port rather than
   about the merge process, and the blocks already carry the
   wording that matters. Phase 4's sweep
   is what could make a skeleton assertable; whether it then should
   be asserted is recorded in *Future work*, not promised here.
2. **Applicability is fork provenance, decided in `run()`.** *Open
   questions* 2's default stands. The test goes in `run()` and not
   `applies()`, because `docs/consistency-audits.md` keeps
   `applies()` for cheap questions and a provenance scan over
   thousands of pull requests is not one; `BypassActorIdentity` is
   the model. Two cases are decided here rather than left to the
   implementer, because getting either wrong closes open issues
   across the fleet: a pull request whose `head.repo` is null --
   its fork was deleted, which is common for self-closed
   contributions -- **counts as fork provenance**, since a
   base-repository branch always has a head repository; and an
   incomplete read of any kind, whether an API error, a timeout or
   a scan that exhausts its page cap, is **`error` and never
   `not_applicable`**. An incomplete read is not a negative, and
   `not_applicable` closes the issue.
3. **The sequencing rule stays prose.** The planned fifth step,
   which would have extracted "a criterion fires on non-adoption,
   never on the absence of something to adopt" as
   `templates/shared-blocks/audit-sequencing.md` and required it in
   `PLAN-TEMPLATE.md`, is dropped, and *Open questions* 4 is
   settled the other way in this commit. Two reasons. Its own
   stated condition -- "once this plan and `PLAN-fork-guards.md`
   have both landed" -- cannot be met inside this plan's phase 3,
   and fork-guards is four phases from landing. And the evidence
   standard is the one this plan applies to other people: two plans
   in one repository is weaker than the cross-repository
   two-adopter condition phase 2 argued for, and requiring the
   block would fail `plan-template` in 13 repositories, newly in
   nine of them, whose own documents have nothing to do with the
   merge process. Those two figures are this plan's single copy of
   them, read from `docs/audits/compliance.md#plan-template` as
   generated on 2026-12-14 (30 rows, 14 not `not_applicable`); the
   page is regenerated weekly, so anything else that needs them
   cites this decision rather than repeating them. The extraction
   is recorded in *Future work* for the day a third plan needs
   it.
4. **A new module, not `ci_workflows.py`.** `ForkGuards` went into
   `ci_workflows.py` because it reads workflow files; this check
   reads a contribution process. The practical argument is the same
   either way: that module is at its ratchet baseline, so any
   addition raises a fleet-visible baseline, and the module is
   already 3,160 lines. `scripts/audit/checks/contribution.py` is a
   new family group, appended at the end of `CHECKS`.
5. **The required-block list is a module constant, and a test holds
   it against the prose.** The constant has thirteen names:
   `fork-safe-check` and the twelve `merge-process-` blocks.
   `templates/merge-process/README.md`'s table lists the twelve
   and not `fork-safe-check`, which belongs to the fork-safety
   rubric and is described in the shared-blocks README, so the
   test asserts the constant equals the table's twelve names plus
   `fork-safe-check`, and 3d leaves the table at twelve. The
   `words = {12: 'twelve'}` map in
   `test_merge_process_blocks_are_listed_and_counted_in_both_readmes`
   (`scripts/tests/test_plan_documents.py:424`) keys on the
   twelve and is unaffected. The constant in
   `contribution.py` is what the check enforces. That test does not
   exist to be copied -- the survey found that
   `REVIEW_TRACKING_TEMPLATE_COPIES` has no such test -- so 3c
   writes it new, in `scripts/tests/test_plan_documents.py` beside
   `PlanStatusVocabularyBlockTest` and the other merge-process
   tripwires, because a test whose subject is a shipped document
   goes there (`docs/consistency-audits.md:851-858`). Without it the
   table and
   the check drift and adopters are told one thing and measured
   against another, which is the failure
   `PlanStatusVocabularyBlockTest` already guards against elsewhere.
6. **Appending to `CHECKS` is the safe operation, though not the
   only convention.** `fork-guards` was inserted mid-list, which is
   legal because `FROZEN_CHECK_ORDER` is updated in the same change.
   Appending is chosen anyway: it keeps the results JSON's leading
   bytes stable for every existing consumer, and the diff to the
   frozen list is one line rather than a re-indexing.
7. **The query shape and the page cap come from 3a's measurement,
   not from a guess.** 3a measures API calls, pages and wall time
   per repository, reporting the worst steady-state case (the largest
   history among repositories with no fork contribution, which must
   be exhausted every run) separately from the worst single history
   (shakenfist, 3,662 pull requests), and finds whether any single
   search or GraphQL query answers provenance without enumerating
   history. 3b takes its
   bounded form from that evidence. The cap is set above the
   largest pull-request history among the repositories with no fork
   contribution, with the margin stated, and 3b's docstring names
   any repository the cap can reach today -- those report `error` by
   design, which is the honest verdict for a read that did not
   finish. Because `merge-process` is in `NETWORK_CHECKS`,
   `transient_tool_failure()` (`scripts/audit_snapshot.py:94-126`)
   excuses that `error` from failing the audit leg: a capped read
   shows as an `error` cell on the compliance page and files no
   `audit-failure` issue. Growth alone would make that permanent
   and silent, so the cap is re-measured whenever 3a's table is
   re-run (see *Future work*), and 3c tests the boundary just
   under the cap, which must be `not_applicable`, not `error`.
8. **3d rewrites the `docs/templates.md` passage that says nothing
   enforces the third drift shape.** The bare phase number phase 2
   left there was fixed by `7171c05` (#596). What remains is
   `docs/templates.md:89-95`, which says "no criterion enforces it
   yet, so for that template the README is the whole of the
   answer". That is false the day this criterion lands, so 3d
   rewrites it to name `merge-process` as the criterion.
9. **No `column`, so `FROZEN_COLUMN_NAMES` is untouched.**
   `docs/audits/merge-process.md` carries one criterion, so the
   check declares no column and the fourth frozen table
   (`scripts/tests/test_metadata.py:538`) needs no entry. Three
   frozen tables change, not four.
10. **A Wave 0 anchor that stops delimiting a list is a `fail`, not
    an `error`.** The malformed document belongs to the audited
    repository, so the finding is about that repository: `fail`,
    naming the anchor and the file. `scope.py` raises
    `ScopeParseError` and its check turns it into `fail()`
    (`scripts/audit/scope.py:41-43`); this check does the same.
    `error` is reserved for the audit's own tooling failing, per
    `docs/consistency-audits.md`'s *What each status means*. It
    matters here because `error` touches no issue and
    `NETWORK_CHECKS` membership excuses it from failing the leg, so
    an `error` would let an adopter suppress the criterion by
    breaking its own anchor.
11. **Existence and command-ness are decided separately, by
    position.** Existence of a named path is answered by
    `repo.exists()` (`scripts/audit/repo.py:310`), which refuses a
    link out of the clone and has no size cap, and never by a read,
    because a file over `READ_MAX_BYTES` (2 MiB) reads as `None` and
    would otherwise be reported missing. The document itself is read
    with `repo.read()`, not `read_blob()`: `read_blob()` returns bytes
    for the checks that compare a copy with its template byte for
    byte, while `validate_shared_blocks` compares normalised text, and
    `plans.py`'s two callers read it the same way (`:1869`). Corrected
    here during 3b, which found this sentence named the wrong reader;
    containment is inside `read_within()`, which both go through, so
    nothing about containment changes. A path is *invoked as a
    command* only when it is the command word of a line in a fenced
    `sh` block of the Wave 0 section, or the script argument to
    `bash`, `sh` or `python3` there, including through `git show
    <ref>:<path>` as in `bash <(git show
    origin/develop:tools/wave0-scan.sh)`, which is the form ryll's and
    shakenfist's copies use. Such a path must exist and carry the
    executable bit. A path the step *reads*, such as `.gitleaks.toml`
    or `tools/check-bidi.sh`, is data: existence only, and is taken
    from the Tool column of the Wave 0 scanner table and from nowhere
    else. This decision first said "prose or a table cell"; 3b
    implemented that, measured it against all three copies and
    narrowed it. The prose around the table is about the
    *contributor's* branch -- its scanner configuration, the files a
    reviewer should watch for being added, and scanner rule names that
    are not paths -- so reading it reports a repository missing files
    it is right not to have. On shakenfist's copy, harvesting the
    prose as well yields 17 further path-shaped spans, 9 of them
    absent from the repository, including `p/security-audit` and
    `core.hooksPath=/dev/null`. Both of this decision's own examples
    are in the Tool column. The executable bit is read with
    `os.stat(repo.join(path))` only after `repo.exists(path)` has
    returned true, the ordering `scripts/audit/repo.py:310` and
    `release_rust.py:852` (which separates a link from a regular file)
    both follow, and a path invoked as a command must also be a
    regular file, tested with `os.path.isfile(repo.join(path))`
    because `exists()` admits a directory. Not `repo.isfile()`, which
    is `read() is not None` (`scripts/audit/repo.py:319-327`) and so
    reports an oversize file as no file, the misreport `exists()` was
    chosen to avoid. The harvested text reaches issue bodies authored
    by the bot, where `defuse_item()`
    (`scripts/audit-manage-issues.py:171-193`) and
    `audit_common.defuse()` neutralise it. A path inside a fenced
    block that fits neither shape is reported as a `fail` saying the
    check cannot classify it, never passed silently, which is the same
    answer as a path it cannot read. Choosing `exists()` makes this
    criterion an exception to the reading rule
    `docs/audits/README.md:31-37` states on behalf of every criterion,
    where a directory and a file over 2 MiB are both absent: here a
    data path over `READ_MAX_BYTES` is present, and `exists()` admits
    a directory, which only the command-path `isfile()` test excludes.
    The exception is deliberate -- the alternative misreports a large
    data file as missing -- so 3b states it on both pages rather than
    leaving two documents disagreeing.
12. **A `MERGE-TEMPLATE.md` with no Wave 0 anchor at all is a
    `fail`.** The three states each have a verdict: anchor absent is a
    `fail` saying the Wave 0 step is missing, naming the anchor and
    the file to copy it from; anchor present and well formed is
    checked path by path; anchor present but no longer a list is
    Decision 10's `fail`. Passing or skipping the absent case would
    let an adopter embed the prose block and name no tool, which is
    the failure the criterion exists to catch.

#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | medium | sonnet | none | Measure, for each of the 23 in-scope repositories (the list under `## In-scope projects` in `docs/audits/README.md`), how many pull requests have a head repository different from their base repository, using the `GitHubClient` seam at `scripts/audit/github.py:67` rather than raw `gh` calls. Note before you start that the seam has no paging helper and no pull-request listing method: `--paginate` appears nowhere under `scripts/audit/`, and the only existing GraphQL use is a bare `repo.github.answer(['api', 'graphql', '-f', ...])` at `scripts/audit/checks/github_config.py:379`. So part of what you are measuring is what 3b will have to add. Record the provenance count beside the author-exclusion count from *Situation* (`docs/plans/PLAN-merge-process.md:178-189`, which sums to eight repositories) in a table in this plan, and say where they disagree and why. Record, per repository, the API calls, pages fetched and wall time the provenance query takes, and the position within the history (as a fraction of pull requests) of its earliest and its latest fork-provenance pull request, because that table, not an assumption, decides whether the scan runs oldest-first, newest-first or as a single query. shakenfist is the worst single history at 3,662 pull requests (see *What the survey found*), but the worst weekly cost is the largest history among the repositories with no fork contribution, which cannot exit early, so report both and label each. Report the largest pull-request history among the repositories with no fork contribution, since that number sets 3b's page cap. If you use GraphQL, select `headRepository { nameWithOwner }` and not `headRepositoryOwner`, which cannot tell a fork under the base repository's own owner from the base repository and so reads it as base provenance; a null `headRepository` is fork provenance (Decision 2). Report whether any single search or GraphQL query answers provenance without enumerating history; `gh search prs` has no qualifier for head repository, so do not propose it. Change no check in this step and add no files outside this plan and your scratch directory. The question this answers is whether provenance alone selects the eight repositories the author-list measurement found or a different set: if provenance selects more than twelve, narrow the applicability test to fork-provenance pull requests whose author was not an organisation member at measurement time, or fall back to an explicit scoping list with a stated reason, and record which in this plan before 3b starts. |
| 3b | high | opus | none | Add `scripts/audit/checks/contribution.py` with a `MergeProcess` check: id `merge-process`, `spec` `docs/audits/merge-process.md`, `issue_title` `External contribution merge process`, which is never renamed -- it is the fleet-wide idempotency key, and 3c freezes it in `FROZEN_ISSUE_TITLES` (`scripts/tests/test_metadata.py:368`). Declare `template = 'templates/merge-process/'`, with the trailing slash `build_issue_body()` assumes (`scripts/audit-manage-issues.py:310,324-329`), so every filed issue links the page naming the twelve blocks; 3c freezes it in `FROZEN_METADATA`. Declare no `column`: the spec page carries one criterion, so `FROZEN_COLUMN_NAMES` (`:538`) stays untouched. Define no `applies()`; decide applicability in `run()` with `return self.skip(reason)` (`scripts/audit/check.py:164`, which returns `NOT_APPLICABLE`), exactly as `BypassActorIdentity` does at `scripts/audit/checks/github_config.py:615`, whose docstring at `:637-666` and skip at `:691` are the model. The convention in `docs/consistency-audits.md` keeps `applies()` for cheap questions and this one is not cheap, so the docstring must say why the test is in `run()`. Decision 2 fixes two behaviours you must implement exactly: a pull request whose `head.repo` is null counts as fork provenance, because a base-repository branch always has a head repository and comparing `full_name` without that case reports `not_applicable` and closes the open issue; and any incomplete read -- API error, timeout, or a scan that exhausts its page cap -- raises `ToolFailure` (`scripts/audit/check.py:38`), which `registry.run_check()` reports as `error` and which touches no issue. `GitHubClient.answer()` already raises `ToolFailure` on a non-zero exit or a timeout (`scripts/audit/github.py:80-109`), so the error path for a failed query is partly free; the page-cap case is yours to add. Any paging or GraphQL helper goes in `GitHubClient` (`scripts/audit/github.py`), not in `contribution.py`, so the check has one way to talk to `gh`: add cases for it to `scripts/tests/test_audit_seams.py`, beside `GitHubClientTest` (`:458`) and the `answer()` class (`:533`), including one that it stops at the cap and raises rather than looping, and keep its `FakeGitHub` key greppable. Return on the first fork-provenance pull request found, and where 3a reports no single query that answers provenance, choose the enumeration order from 3a's per-repository positions of the earliest and latest fork-provenance pull request, not from an assumption. The expectation 3a confirms or refutes, and which nothing here may rely on, is that contributions sit near the newest end of a history, so that oldest-first would not exit early: the *Situation* table records counts per repository and nothing about position, so no measurement stands behind it yet. Take the query shape and the page cap from what 3a recorded, and match the retry and backoff posture of `api_get()` (`scripts/github_api.py`, just above `api_get_all()`) or record why not; `api_get_all()` is not the paging model, because its `while url:` loop has no cap. Set the cap above the largest pull-request history among the repositories with no fork contribution with the margin stated in this plan, and name in the docstring any repository the cap can reach today. `run()` fails when `MERGE-TEMPLATE.md` is absent; when a block from the required-block list is missing, carries a stale version, or does not match canonically; or when a path the adopter's own Wave 0 step names is missing, or is not executable where the step invokes it as a command. The required-block list is a module constant in `contribution.py` whose prose description is `templates/merge-process/README.md`'s table; 3c writes the test that holds the two together, and note that `REVIEW_TRACKING_TEMPLATE_COPIES` (`scripts/audit/checks/review.py:107`) has no such test to copy. Wave 0 paths are checked as Decision 11 fixes: existence through `repo.exists()` (not `read_blob()`, which returns `None` over `READ_MAX_BYTES`), the executable bit only for a path invoked as a command by Decision 11's positional rule, and a fenced-block path that fits neither shape is a `fail` saying it cannot be classified. Wave 0 paths are recognised by a named constant for the anchor plus a guard, as `scripts/audit/scope.py:38,47-53,175-226` does with `ScopeParseError`; a guard that trips is a `fail` naming the anchor and the file (Decision 10), not an `error`. Containment is already inside `exists()`, so do not reach for `path_is_within` (`scripts/audit/repo.py:202`) directly. Read the document with `repo.read()`; `read_blob()` returns bytes and is for byte-for-byte template comparisons, which this is not. Each failure names the file here to copy from. Write `docs/audits/merge-process.md` in this step, not 3d, following the file structure at `docs/audits/README.md:39-66`, saying in its own words that existence of a Wave 0 path means the path is present in the clone rather than "a regular file the audit will read", which is Decision 11's deliberate exception to `docs/audits/README.md:31-37`; qualify that paragraph in the same commit so the statement it makes for every criterion stays true with one named exception, linking to `compliance.md#merge-process`, with no `consistency-audit` marker block, and add its row to the `| File | Criterion |` table at `docs/audits/README.md:205` (the `fork-guards` row at `:245` is the most recent example); its *How to fix it* section names the blocks and the file to copy each from. `test_every_spec_file_exists` (`scripts/tests/test_metadata.py:628`) fails any registration whose spec is missing, so registration and spec must land together. Register the instance in `CHECKS` (`scripts/audit/registry.py:33`) as a new family group appended at the end, per Decision 6. Add `merge-process` to `NETWORK_CHECKS` (`scripts/audit_snapshot.py:42`), because the criterion reaches the network; `NetworkCheckListTest` (`scripts/tests/test_audit_snapshot.py:232`) re-derives network use from source and fails the suite in both directions without the line. Reword the module docstring at `scripts/audit/text/shared_blocks.py:5`, which says three criteria check their copies: the check is the fourth such criterion, and the third caller of `validate_shared_blocks` (`:123`) -- its only callers today are `push-audit` (`scripts/audit/checks/plans.py:1870`) and `plan-template` (`:1933`), because `plan-shared-blocks` scans markers itself and never calls it. It inherits the unanchored marker regex recorded under *Bugs fixed*: that is shakenfist/development#583, not something to work around in adopters' documents. Before the check is registered anywhere a scheduler will reach it, run it with `scripts/audit-check.py` against each selected repository locally and rehearse the filing with `scripts/audit-manage-issues.py --dry-run` (`:599`), and record the predicted issue list in this plan. |
| 3c | high | opus | none | Write `scripts/tests/test_contribution.py`, following the `CheckTestCase` convention in `docs/consistency-audits.md:826` and `:897-916`, using `FakeGitHub` (`scripts/audit/github.py:129`) for provenance and never the network -- note it keys on the argument list joined with spaces, returns returncode 1 with "no response for <key>" for an unscripted call, and raises a scripted exception instance. Cover: a repository with no fork-provenance pull request (`not_applicable`, with the reason asserted); one with a null `head.repo` pull request (applicable -- assert both that `applies()` returns `None` and that the verdict comes from `run()`); one whose head repository is a fork under the base repository's own owner, such as `shakenfist/<name>-fork` (fork provenance, applicable), with a plain base-repository branch beside it in the same fixture (not fork provenance), which pins the comparison to the full name and is the third way 3a's `headRepository` instruction stops a wrong negative; one whose provenance query raises (`error`, not `not_applicable`); one whose provenance scan exhausts the page cap (`error`, and assert it is distinguishable from the query-raises case); one with history and no `MERGE-TEMPLATE.md` (fail); one with the file and a missing block (fail, naming the block and the file to copy); one with a block at the wrong version (fail); one with the current version and altered wording (fail, naming drift); one with a complete document (pass); one whose Wave 0 step names a path that does not exist (fail); one whose Wave 0 step invokes a path that exists but is not executable (fail); one that invokes a path that is a directory (fail); one naming a path containing a backtick and one with leading or trailing whitespace (the `details` string must be renderable by `defuse_item()`); one whose history is fully enumerated just under the page cap with no provenance pull request (`not_applicable`, not `error`); one that names a non-executable data file in prose or a table cell (pass); one that names a data file over `READ_MAX_BYTES` (pass, not reported missing); one with a fenced-block path that fits neither command shape (fail, saying it cannot be classified); a `MERGE-TEMPLATE.md` that exists but is unreadable (a directory, a dangling link, over the cap), distinguished from absent; a Wave 0 step invoking `bash <(git show origin/develop:tools/wave0-scan.sh)` (the extracted path is the one stat'ed and the ref is not treated as part of it), and the same with a ref-colon-path naming a file that does not exist (fail); a `MERGE-TEMPLATE.md` carrying all thirteen blocks but no Wave 0 anchor (fail, per Decision 12); a Wave 0 step naming `../something`, an absolute path, and a symlink pointing out of the clone, each refused rather than stat'ed, asserted by patching `os.stat` in the check's module and checking it was never called with a path outside the clone, as the existing coverage asserts reads and not stats -- the existing coverage to follow is `test_a_relative_or_absolute_escape_reads_as_none` at `scripts/tests/test_repo.py:152` for the first two and `scripts/tests/test_containment.py:330-381` for the symlink, dangling-link and directory cases; a `MERGE-TEMPLATE.md` carrying a required block twice, and one carrying a begin marker with no end marker, both reported as `validate_shared_blocks` reports them; and one whose Wave 0 anchor is present but no longer introduces a list (`fail` naming the anchor and the file, per Decision 10, not `error`; follow the `ScopeParseError` tests in `scripts/tests/test_registry.py:123,167,293,314,454`); assert that the `details` string names the canonical file for each kind of block failure; one that invokes an oversize path as a command (pass: the regular-file test must not use `repo.isfile()`). Beside the README-table test, add the two analogues of `test_every_required_block_has_a_canonical_copy` and `test_every_required_block_is_named_in_the_spec` (`scripts/tests/test_plans.py:3281,3291`) over the new constant: every name has a `templates/shared-blocks/<name>.md`, and every name appears in `docs/audits/merge-process.md`. The fleet-wide `scripts/tests/test_containment.py` will not reach this check's reads: it runs every check against `FakeGitHub()` with nothing scripted, so the provenance query fails first and `cls.opened['merge-process']` stays empty. The containment cases above are therefore the whole of that coverage, not a duplicate of it. Do not write a heading-skeleton case: Decision 1 asserts no skeleton. Then write the test Decision 5 calls for, in `scripts/tests/test_plan_documents.py` and not in this file, which does not exist anywhere to copy: the required-block constant in `contribution.py` agrees with the block table in `templates/merge-process/README.md`'s twelve names plus `fork-safe-check` (Decision 5, `:1721-1728`). Then add the frozen lines: `FROZEN_METADATA` (`scripts/tests/test_metadata.py:59`, including `template`), `FROZEN_ISSUE_TITLES` (`:368`) and `FROZEN_CHECK_ORDER` (`:457`, asserted at `:562`). Leave `FROZEN_COLUMN_NAMES` (`:538`) alone; the check declares no column. Mutation-test at least the two verdicts that close or open fleet issues: break the null-`head.repo` case and the page-cap-exhausted case in turn and confirm a named test fails each time, under `timeout`, on a copy, restored with the inverse edit and never with `git checkout`. |
| 3d | high | opus | none | The step that flips the blocks from optional to required, which is why it is high rather than the documentation sweep it looks like: three guards in the documents suite pin the current state: one fails the moment the README moves, one passes vacuously and must be rewritten, and one must be confirmed still passing. Edit `templates/shared-blocks/README.md`: move `fork-safe-check` and the twelve `merge-process-` blocks out of *Blocks not yet required* (`:107-307`) into the requirement list as required in `MERGE-TEMPLATE.md`. The section is about 200 lines of provenance, so do not drop it: rename it `## Blocks required in MERGE-TEMPLATE.md`, keeping the `fork-safe-check` description and pinned sources, the table of twelve, the em-dash decision, the omitted-passage classes, the list-splitting note and the presupposition paragraph, and leaving the provenance prose in the renamed section. Put the thirteen block names into the requirement bullet list at `:37-49` as a new `MERGE-TEMPLATE.md` clause beside the `PUSH-AUDIT.md` and `PLAN-TEMPLATE.md` clauses. Delete `### What "not yet required" means` except for its `plan-shared-blocks` version-only note, which is still true of plans, and move that note to be its own trailing sentence under the renamed section, not a clause of a list about which documents embed which blocks. `test_merge_process_blocks_are_listed_and_counted_in_both_readmes` (`:424`) must still find all twelve names and the word 'twelve'. Update the "How the audit uses these" sentence at `:34`, which names two consumers, to name `merge-process` as a third. That move breaks `test_not_yet_required_section_tracks_the_requirement_lists` (`scripts/tests/test_plan_documents.py:525`), which asserts the section exists exactly while `fork-safe-check` is in neither `PUSH_AUDIT_BLOCKS` nor `PLAN_TEMPLATE_BLOCKS` -- a `MERGE-TEMPLATE.md` list satisfies neither, so the guard must learn the third list rather than be deleted or weakened, and the assertion must stay bidirectional. Rewrite the comment and the assertion of `test_merge_process_blocks_are_required_by_nothing` (`:417`), whose own comment says the not-yet-required sections are the text to delete when a later phase changes it: its current assertion keys on the two plan lists and so keeps passing vacuously, which is the trap. Reword the `ForkSafeCheckBlockTest` class docstring (`scripts/tests/test_plan_documents.py:442-450`), whose last sentence says the block must stay out of every requirement list while the README says it is not yet required. Check that `test_merge_process_blocks_are_listed_and_counted_in_both_readmes` (`:424`) still passes after the move, and say in the commit message whether it needed changing. Prove the extended guard with a mutation: put `fork-safe-check` back under a *Blocks not yet required* heading and confirm the test fails naming it, then restore with the inverse edit. Then rewrite `docs/templates.md:89-95`, which says no criterion enforces the third drift shape and that the README is the whole of the answer: name `merge-process` as the criterion that enforces it, per Decision 8. Finally rewrite `templates/merge-process/README.md` into the present tense, with one clause saying the criterion applies where the repository has received an external pull request and that a copy in a repository with no fork history is compared by nothing: "How drift is caught" names the criterion and drops "Nothing compares these blocks today" and the "Until then ..." paragraph. Add one sentence outside the block table saying the criterion also requires `fork-safe-check`, the fork-safety rubric described in the shared-blocks README, so the page `template` links to names all thirteen without disturbing the twelve-count test. "The heading skeleton" gives Decision 1's answer and its reason in place of "is open", and the "(phase 3 of `PLAN-merge-process.md`)" citation becomes a plain link to the plan. |

3b and 3c land as one commit: registering the check without its
frozen lines and test module fails
`test_check_order_matches_the_frozen_list`, the other frozen-table
tests and `test_every_check_is_reachable_from_a_test_module`.

#### 3a measurement

Measured 2026-12-18 with `GhCli` from `scripts/audit/github.py`, one
GraphQL query per page (100 pull requests, oldest first, selecting
`headRepository { nameWithOwner }`; fork provenance is a null
`headRepository` or a `nameWithOwner` different from the base
repository's). Each history was fully enumerated so the positions are
exact; a real scan would stop earlier. Sequential, one process, no
retries. Scripts are in the 3a scratch directory, not in the tree.
Counts moved while measuring: shakenfist is 3,667 here against the
3,662 recorded in *What the survey found*, five newer pull requests
and not a disagreement.

Position is the pull request's ordinal divided by the history size,
counting from the oldest (0.00) to the newest (1.00). "Pages to first
hit" is the number of 100-pull-request pages an early-exit scan reads
before it can stop, oldest-first / newest-first.

| Repository | PRs | Provenance | Author-exclusion | Calls (= pages) | Wall s | Earliest / latest position | Pages to first hit (old / new) |
|---|---|---|---|---|---|---|---|
| actions | 228 | 1 | 1 | 3 | 1.9 | 1.00 / 1.00 | 3 / 1 |
| agent-python | 151 | 1 | 1 | 2 | 1.2 | 0.25 / 0.25 | 1 / 2 |
| client-python | 367 | 22 | 2 | 4 | 2.8 | 0.01 / 0.99 | 1 / 1 |
| client-python-k3s | 122 | 2 | 2 | 2 | 1.3 | 0.97 / 0.98 | 2 / 1 |
| kerbside | 602 | 3 | 3 | 7 | 4.6 | 0.00 / 0.00 | 1 / 6 |
| kerbside-patches | 2133 | 3 | 3 | 22 | 17.3 | 0.00 / 0.09 | 1 / 20 |
| ryll | 617 | 9 | 9 | 7 | 4.4 | 0.02 / 0.82 | 1 / 2 |
| shakenfist | 3667 | 181 | 15 | 37 | 25.1 | 0.01 / 1.00 | 1 / 1 |
| development | 457 | 0 | 0 | 5 | 3.1 | - | - |
| instar | 407 | 0 | 0 | 5 | 3.1 | - | - |
| andris | 143 | 0 | 0 | 2 | 1.2 | - | - |
| clingwrap | 149 | 0 | 0 | 2 | 1.5 | - | - |
| hunkydory | 151 | 0 | 0 | 2 | 1.3 | - | - |
| occystrap | 179 | 0 | 0 | 2 | 1.2 | - | - |
| divergulent | 113 | 0 | 0 | 2 | 1.3 | - | - |
| library-utilities | 93 | 0 | 0 | 1 | 0.6 | - | - |
| visual-digest-rust | 70 | 0 | 0 | 1 | 0.6 | - | - |
| sfui | 68 | 0 | 0 | 1 | 0.5 | - | - |
| client-python-ova | 59 | 0 | 0 | 1 | 0.5 | - | - |
| cloudgood | 30 | 0 | 0 | 1 | 0.6 | - | - |
| kerbside-client | 29 | 0 | 0 | 1 | 0.6 | - | - |
| uncalibrated-sextant | 25 | 0 | 0 | 1 | 0.5 | - | - |
| teneral | 17 | 0 | 0 | 1 | 0.5 | - | - |

The Author-exclusion column is the *Situation* table; repositories
absent from it are 0 (the fork-count prose below it gives occystrap
one, which is a fork and not a pull request).

* **Selected set.** Provenance selects eight repositories: actions,
  agent-python, client-python, client-python-k3s, kerbside,
  kerbside-patches, ryll and shakenfist. That is the same eight the
  author list found and below the twelve at which the plan offers
  its two fallbacks, so neither fallback is triggered. The management
  session owns that decision; this records only that the threshold is
  not reached. `development` is not selected (0).
* **Where the counts disagree.** Six repositories agree exactly.
  shakenfist is 181 against 15 and client-python 22 against 2. Every
  one of the extras is a pull request from an organisation member
  working from a personal fork (165 of 181 and 20 of 22; the
  organisation has six members); the non-member residue is 16 and 2,
  against 15 and 2. The one extra in shakenfist is most likely a
  pull request opened after the *Situation* count. No fork was found
  under the base repository's own owner, and no pull request had a
  null `headRepository`, so neither of Decision 2's edge cases is
  exercised by live data; both stay covered by 3c's fixtures only.
  The disagreement changes the count and not the set today, so it
  does not move applicability now.
* **What that disagreement is a fragility about.** Because members
  work from personal forks, the applicability test keys on a
  behaviour that is not external contribution: 165 of shakenfist's
  181 and 20 of client-python's 22 are members. The sets agree only
  because no repository's fork pull requests are *all* from members.
  One member fork pull request against any of the fifteen selects
  it, and the issue it then files is titled "External contribution
  merge process" on a repository that has received none -- the
  cry-wolf the back brief's first question is about. Recorded, not
  fixed: the narrowing to non-member authors at measurement time is
  already written as Decision 2's first fallback, and the trigger
  for reaching for it is a repository selected whose provenance
  count and author-exclusion count differ by its whole count.
* **Worst single history.** shakenfist: 3,667 pull requests, 37
  calls, 25.1 s to enumerate in full. It has fork contributions at
  both ends, so an early exit reads one page either way.
* **Worst steady-state weekly cost.** The largest history among the
  fifteen repositories with no fork contribution is `development` at
  457 pull requests, 5 pages, 3.1 s. These cannot exit early. All
  fifteen together are 28 calls and 17.1 s; the whole fleet in full
  is 112 calls and 75.7 s. **3b's page cap must exceed 5 pages of 100
  with margin** (`instar`, 407, is next).
* **Order.** The expectation that contributions sit near the newest
  end is refuted. kerbside, kerbside-patches, client-python, ryll and
  shakenfist have their earliest hit in the oldest 2 percent;
  actions, client-python-k3s and agent-python are late or mid. Worst
  case across the eight selected repositories is 3 pages oldest-first
  (actions) and 20 newest-first (kerbside-patches), so oldest-first
  is the cheaper order on this data. It is not safe in general: a
  repository whose only contribution is recent costs a full read, as
  actions nearly does.
* **No single query.** None found. GraphQL `pullRequests` takes
  `states`, `labels`, `headRefName`, `baseRefName`, `orderBy` and
  `after`, with no head-repository filter, and the REST pulls list's
  `head` filter needs a `user:branch`. `totalCount` is available
  without paging, so the cap can be checked in the first call and
  raised as an error before reading further. Aliasing several
  repositories into one GraphQL document would cut calls, not pages.
* **What 3b adds to the seam.** `GitHubClient` has no GraphQL
  helper, no cursor loop and no pull-request listing method;
  everything above was a loop of `answer(['api', 'graphql', '-f',
  'query=...', '-F', ...], what, timeout=...)` in a scratch script,
  with cursor and owner passed as `-F` variables. Nothing was done
  outside the seam, but 3b needs a method that owns the loop, the
  cap and the cursor, and `FakeGitHub` keys on the joined argument
  list, so each page's cursor needs to be scriptable. No call failed
  or needed a retry, so retry behaviour is unmeasured.

#### Risks and mitigations

* **The provenance scan is expensive enough to matter weekly.**
  Twenty-three repositories on a weekly schedule. The recurring cost
  is the fifteen with no fork contribution, which can only answer
  "none" by exhausting their history every run, plus any repository
  whose earliest contribution sits at the far end of the order
  chosen. shakenfist's is the largest single history (3,662 pull
  requests), but it has external contributions and so exits early,
  which is why it is the worst single read and not the recurring
  cost. Mitigated by making 3a measure it before 3b writes anything,
  by the early exit on the first fork-provenance pull request, and
  by preferring whatever single query 3a finds. The management
  session checks 3a's wall-time table against the scheduler's
  existing budget before approving 3b's brief, and refuses a form
  whose weekly cost is the sum of full enumerations over the
  no-contribution repositories -- the steady-state worst case 3a
  labels, and the figure the gate is set against.
* **A wrong negative closes open issues across the fleet.** This is
  the expensive failure: `not_applicable` closes the criterion's
  issue in every repository it fires in. Mitigated by Decision 2's
  two fixed behaviours and by 3c's four separate error-path cases,
  two of them mutation-tested. The management session reproduces
  the null-`head.repo` and page-cap mutations itself rather than
  reading the agent's report of them.
* **The required-block constant and the README table drift.** The
  check would then enforce something the adopter was never told.
  Mitigated by Decision 5's new test. The management session
  verifies it by adding a fourteenth name to the constant and
  confirming the test fails.
* **3d weakens a guard instead of extending it.** The easiest way
  to make `test_not_yet_required_section_tracks_the_requirement_lists`
  pass is to delete it. Mitigated by naming that explicitly in the
  brief, by requiring the assertion stay bidirectional, and by the
  mutation the brief demands. The management session reads the diff
  of that test before the rest of 3d.
* **The criterion fails all eight selected repositories on the day
  it lands.** *Open questions* 2 accepted this with its eyes open:
  the three that carry a `MERGE-TEMPLATE.md` predate the shared
  blocks, so they fail the block checks like the five that carry
  nothing. Mitigated by 3b rehearsing with
  `audit-manage-issues.py --dry-run` and recording the predicted
  issue list in this plan before anything files, so the first
  filing is a decision rather than a surprise. Phase 4's sweep is
  what clears it.

#### Definition of done

1. `scripts/audit/checks/contribution.py` exists, and run from
   `scripts/`, importing `CHECKS` from `audit.registry` and
   counting `merge-process` among `[c.id for c in CHECKS]` gives
   exactly one.
2. `merge-process` is in `NETWORK_CHECKS` and
   `python3 -m unittest tests.test_audit_snapshot` reports OK.
   (A `grep -c` that prints `0` exits 1; in this list read the
   printed count, or append `|| true` under `set -e`.)
3. `scripts/tests/test_contribution.py` exists and covers every
   case 3c's brief names; the count is recorded in the Execution
   notes, and `python3 -B -m unittest discover tests` reports OK
   with the before and after totals recorded.
4. `python3 -m unittest tests.test_metadata` reports OK, and
   `git diff -U0 origin/main -- scripts/tests/test_metadata.py | grep -c
   FROZEN_COLUMN_NAMES` prints `0`, while the same diff names each
   of `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
   `FROZEN_CHECK_ORDER`.
5. `grep -c '^ *column *=' scripts/audit/checks/contribution.py`
   prints `0`.
6. `docs/audits/merge-process.md` exists, carries no
   `consistency-audit` marker block
   (`grep -c 'consistency-audit' docs/audits/merge-process.md`
   prints `0`), and `docs/audits/README.md` has its row.
7. A `grep -c` for `Blocks not yet required` over
   `templates/shared-blocks/README.md` prints `0`, and the "How the
   audit uses these" sentence names three consumers.
   `templates/merge-process/README.md` contains none of `Nothing
   compares these blocks today`, `Until then a copy can drift`,
   `is open` or `phase 3 of`.
8. The extended
   `test_not_yet_required_section_tracks_the_requirement_lists`
   fails when `fork-safe-check` is put back under a *Blocks not yet
   required* heading, with the mutation and its restoration
   recorded. The same for the required-block constant against the
   README table, mutated by adding a name.
9. `templates/merge-process/README.md` names `fork-safe-check`
   outside its table. Any paging helper 3b added lives in
   `scripts/audit/github.py` with cases in
   `scripts/tests/test_audit_seams.py` beside `GitHubClientTest` and
   the `answer()` class, and `contribution.py` calls `gh` only
   through it.
10. `docs/templates.md` names `merge-process` as the criterion
    enforcing the third drift shape. The prose is wrapped, so
    normalise first: `tr -s '[:space:]' ' ' < docs/templates.md |
    grep -c 'criterion `merge-process`'` is `0` today and non-zero
    after, and the same pipeline with `'no criterion enforces it
    yet'` prints `1` today and `0` after. Item 7's four phrase
    greps over `templates/merge-process/README.md` use the same
    normalisation, so a reflow cannot flip them.
11. `scripts/audit-check.py` has been run locally against every
    repository the applicability test selects, and
    `scripts/audit-manage-issues.py --dry-run` rehearsed; both
    outputs are recorded in this plan, and the predicted issue list
    names every repository and no others.
12. `tools/audit-snapshot.sh <clones-dir> <before>` captured with a
    clone on `main`, the phase's changes applied in that same clone
    (not a worktree, whose `.git` file the capture loop skips),
    `tools/audit-snapshot.sh <clones-dir> <after>` captured again,
    and `tools/audit-snapshot.sh --diff <before> <after>`
    (`docs/consistency-audits.md:998-1028`) differ only by the new
    criterion, which is expected under the network heading rather
    than in the exit-code-bearing diff; the pre-existing
    `review-coverage` failure is expected in each.
13. `pre-commit run --all-files` exits 0, with the real exit code
    captured rather than a pipeline's.

#### Back brief

Answer before any step runs:

1. **The applicability set, once 3a has measured it.** The
   provenance count and the author-exclusion count will not agree.
   If provenance selects more than twelve repositories, Decision 2
   and the old 3a brief offer two fallbacks -- narrowing to
   non-member authors at measurement time, or an explicit scoping
   list -- and which to take is a judgement about how much
   cry-wolf the fleet will absorb, not a measurement. The
   management session brings 3a's table rather than choosing.
   If 3a's provenance set includes `development` itself, which has
   no `MERGE-TEMPLATE.md` and which no step here writes, say which
   follows: this phase writes it, phase 4's sweep owns it, or the
   outcome reopens the applicability question. If 3a does not
   select it, nothing is needed.
2. **Whether the first filing goes out at all in this phase.** 3b
   rehearses with `--dry-run` and records the predicted list; the
   criterion then files for real the next time the weekly audit
   runs, in eight repositories at once, each of which fails. Phase
   4's sweep is what clears them. Landing phase 3 and phase 4
   together, or registering the check but leaving it out of the
   scheduled run until the sweep lands, are both available and both
   change this phase's shape.
3. **Decision 1, the heading skeleton,** is the one most likely to
   be argued with, since the criterion's value is partly that it
   notices a copy that has drifted structurally and a block check
   notices nothing outside the blocks. It is recorded as a decision
   rather than a question because the evidence is one-sided -- no
   skeleton exists that all three copies satisfy -- but the gate is
   here if the answer should be a skeleton asserted after phase
   4's sweep instead.
4. **Decision 3, dropping the sequencing block,** overrides *Open
   questions* 4's recorded default. It is settled the other way in
   this commit and the extraction moved to *Future work*;
   reinstating it is a one-line change to this section and touches
   nothing else in the phase.

**Execution notes** (2026-12-18, AEDT).

- This phase landed as two pull requests rather than one. The plan
  itself merged as `d748670` (#597), which carried the close-out of
  phase 2 and this section but no implementation, because the pull
  request was opened at planning time and then drew seven rounds of
  automated review. The implementation is a second branch and a
  second pull request. Every earlier phase here put the close-out,
  the plan and the work on one branch; a phase whose plan is
  reviewed on its own needs the second branch, which is worth
  knowing before the next phase is opened early.
- The back brief was answered before any step ran. The criterion is
  registered but withheld from filing until the fleet sweep can
  clear what it finds, rather than filing in eight repositories that
  cannot act on it; Decision 1 stands, so the criterion asserts no
  heading skeleton; and this session may open the pull request.
- Withholding needed a mechanism that did not exist. Nothing could
  register a criterion and hold its issues: `audit-check.py` takes
  no check filter, `audit-manage-issues.py` files on any `fail`, and
  `REPO_OVERRIDES`'s `only_checks` is a per-repository allowlist
  that would have to be stated in eight entries and then removed
  again. `ISSUES_WITHHELD` in `audit-manage-issues.py` is the
  answer, and it is this phase's one piece of work that is in no
  step of the table above.
- Steps ran strictly in sequence: 3a, then the filing gate, then 3b,
  then 3c, then 3d. All but 3a write to one worktree and most run
  `pre-commit` over it, and 3b consumes 3a's measurement for its
  page cap and scan order. 3b and 3c are one commit, as the step
  plan requires.
- 3a answered the back brief's first question rather than leaving
  it: provenance selects the same eight repositories the author list
  found, so neither fallback is needed, and `development` is not
  selected, so this repository is not audited against a document it
  does not have.
- 3a also refuted the expectation this section had asked it to
  confirm. Contributions do not sit near the newest end: five of the
  eight have their earliest fork pull request in the oldest two per
  cent, so the walk runs oldest first. The expectation had been
  written here as a fact during review and was corrected to an
  expectation before 3a ran, which is the only reason the measured
  answer was allowed to contradict it.
- Decision 11 was wrong twice and is corrected above, both found by
  implementing it. It named `read_blob()` as the reader for the
  block comparison, but `read_blob()` returns bytes for
  byte-for-byte template comparisons while `validate_shared_blocks`
  compares normalised text, so the document is read with
  `repo.read()` as `plans.py`'s two callers read it. And it took a
  data path from "prose or a table cell"; 3b implemented that,
  measured it against all three copies and narrowed it to the
  scanner table's Tool column, because the prose is about the
  contributor's branch. On shakenfist's copy the prose yields
  seventeen further path-shaped spans, nine of them files the
  repository is right not to have.
- The withholding mechanism shipped without a test that its listed
  ids are registered checks, because with an empty list such a test
  could only pass vacuously and no mutation could kill it. 3b added
  it with the first real entry.
- **The rehearsal.** `audit-check.py` was run against all eight
  selected repositories and against this one, and
  `audit-manage-issues.py --dry-run` was run over the nine results.
  Every selected repository reports `fail` and this one reports
  `not_applicable`, so the predicted issue list names every repository
  the applicability test selects and no others. The rehearsal files
  nothing: each of the eight prints `FAIL -- no issue filed, issue
  filing withheld` with the reason, which is the withholding working
  end to end rather than only in its unit tests.
- **What the eight fail on splits as the plan expected.** Five have no
  `MERGE-TEMPLATE.md` at all and are told so with the pull request and
  fork that selected them, which for `agent-python` is #38 from a
  contributor's own fork. The three that carry the document fail on
  all thirteen blocks, each named with the canonical file to copy it
  from, because phase 2 extracted the blocks here and no adopter has
  taken them yet. That is the fleet sweep's work, and it is why the
  issues are withheld.
- **A stale clone changes the reason, not the verdict.** The local
  `client-python-k3s` checkout predates its `MERGE-TEMPLATE.md`, so
  the first rehearsal reported the document absent there. Re-run
  against the current head it reports the thirteen missing blocks
  instead, joining the other two adopters. The verdict is `fail`
  either way and the predicted issue list is unchanged, but the body
  is not: a rehearsal of what the scheduled run would say needs
  current checkouts, because the scheduled run clones fresh.


### Phase 4: the Step 7 coupling and the fleet sweep

Two unrelated-looking pieces that land together because the sweep
is what proves the criterion files a fixable issue.

**The coupling.** The merge template's Step 7 tells an operator to
read a verdict before approving CI. Where there is no lane, there
is no verdict, and the document is telling the operator to read
something that does not exist. The assertion is that Step 7 names a
lane whose harness file is present and matches
`templates/fork-safe-lane/`, and whose per-repository checker path
exists -- both path-shaped, both readable from the base branch,
neither reading behaviour. `PLAN-fork-guards.md` phase 6 ships that
harness; the shape is the one
`templates/mermaid-lint/mermaid-lint.yml` already uses, where the
workflow is byte-identical across adopters and the per-repository
variation lives in a data file at a path the workflow names, asserted
on bytes the way `ReviewTrackingTemplates` does
(`scripts/audit/checks/review.py:360`).

**And what it does not assert, which the spec page has to say in as
many words.** Byte-identity of a harness carries conditions 1 and 2
of phase 1's rubric, because the tool, its entry point and its
configuration are in the harness. It carries neither 3 nor 4: if the
per-repository hole is a script rather than a datafile, that script
can import the fork's code or install a dependency the fork chose,
and the harness matching says nothing about it. So:

- **Existence** is path-shaped and is what this criterion asserts.
- **Safety** is behavioural, is read by a person against phase 1's
  rubric, and is asserted by neither plan.

The failure to avoid is a green check meaning "a file is there"
that a reviewer reads as "the lane is trustworthy". Both plans state
these two tiers the same way, by agreement between the sessions on
2026-12-17.

**If fork-guards phase 6 never ships a harness**, this half of the
phase is dropped rather than approximated: an assertion that Step 7
names *something* is an assertion about prose, and this plan does
not check a repository's intent. Say so in the plan and close the
phase with the sweep alone.

**The sweep.** Drive the issues the criterion files to closure in
the repositories that fail it -- eight on the default answer to
*Open questions* 2, as of 2026-12-17 (seven if shakenfist's
landed copy is converted first). The three existing
adopters are in that set on purpose: their copies predate the
blocks, converting them is the sweep's work and not a separate
schedule, and the issue is how the conversion gets owned. One pull
request per repository, each adopting the blocks. Count them: the first run after a criterion
lands is the only chance to measure what it cost, and this plan's
whole argument is about that number.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | high | opus | none | Blocked until `PLAN-fork-guards.md` phase 6 lands. Add the Step 7 coupling to `MergeProcess` and its spec page, as described above, once `PLAN-fork-guards.md` phase 6 has landed a harness. The spec page states the two tiers explicitly and says that a pass means a file is present and not that the lane is safe. Tests mirror 3c's shapes: harness absent, harness present but drifted, checker path missing, all three present. |
| 4b | medium | sonnet | none | Work the filed issues to closure, one pull request per repository, and record in this plan: how many issues the first run filed, how many repositories, and how long each took from filing to merge. Where a repository's maintainer declines, record the decline and its reason rather than closing the issue. |


### Phase 5: push audit

Runs `PUSH-AUDIT.md` over what every phase landed, taken together:
one pass per landing with the findings pooled, `AUDIT_RANGE` set
from the `Merged` cells above and a `git fetch origin` first. Two
questions this plan's blast radius raises, beyond the runbook's own:

* Did any criterion this plan added fire against the absence of
  something to adopt, in any repository, at any point? That is the
  one failure the plan is organised around, and the evidence is the
  issues the scheduled runs actually filed, not the criterion's
  tests.
* Does any block this plan extracted say something only true of the
  repository it was extracted from? A block is copied verbatim into
  other people's documents, so a passage that assumes ryll's
  toolchain or shakenfist's approval posture becomes wrong in eight
  places at once. Judge each block as the text it will become
  elsewhere, which is what the *Success criteria* require of
  anything under `templates/`.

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

* `pre-commit run --all-files` passes.
* `scripts/audit-check.py` run against this repository reports no
  new failures, or the plan states which verdicts moved and why.
* Any new or changed criterion has all six of its files in step
  (plus the `NETWORK_CHECKS` line where it reaches the network),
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
* A repository that has received an outside contribution carries a
  `MERGE-TEMPLATE.md` whose shared blocks match this repository's
  canonical copies, and the weekly run says so on
  `docs/audits/compliance.md`.
* No run of the `merge-process` criterion has ever filed an issue
  whose fix instruction names a template that does not exist.
* The fork-safety rubric exists in exactly one place, and every
  document that states it embeds that block rather than restating
  it.
* `docs/audits/merge-process.md` says, in as many words, that a
  pass means the lane's files are present and not that the lane is
  safe to run.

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

* **Re-measuring the provenance page cap.** A repository whose
  history outgrows the cap makes `merge-process` report `error`
  every week, which `transient_tool_failure()` excuses, so it files
  nothing and fails no leg. Re-run 3a's measurement whenever a
  no-fork-contribution repository nears the cap, and consider
  having the check `fail` rather than `error` on exhausting the
  cap for a repository its docstring does not name.

* **Extracting the sequencing rule as a shared block.** Settled
  against in *Open questions* 4 and argued in phase 3's Decision 3.
  The day a third plan derives the same rule, extract it as
  `templates/shared-blocks/audit-sequencing.md` and add it to
  `PLAN_TEMPLATE_BLOCKS` (`scripts/audit/checks/plans.py:1248`),
  the `PLAN-TEMPLATE.md` requirement list in
  `templates/shared-blocks/README.md`, and the block-list guards in
  `scripts/tests/test_plans.py:3563` and
  `scripts/tests/test_plan_documents.py`.

* **Whether a `##` heading skeleton should ever be asserted.**
  Phase 3 Decision 1 says the criterion asserts none, because the
  three copies share no skeleton to assert: ryll has no `## Step 1`
  and client-python-k3s writes its wave headings with `--` where
  the other two use an em dash. Phase 4's sweep is what could make
  one assertable. Whether it should then be asserted is a separate
  question, and the honest cost of leaving it is that the criterion
  says nothing about text no block covers -- which
  `templates/merge-process/README.md` already records as the
  weakness of its drift shape.

* **`README.md` is at its line cap.** `README_MAX_LINES` in
  `scripts/audit/checks/docs_content.py` is 150 and the file is
  exactly 150 lines after this phase's `templates/merge-process/`
  bullet, which had to be shortened to two lines to fit. The next
  template that wants a bullet cannot have one without the README
  being restructured or the cap being reconsidered. Phase 2 did
  neither, because both are changes to how this repository documents
  itself rather than to the merge process.
* **Two external contributions nobody has read.**
  shakenfist/client-python#488 ("instance: refuse a malformed
  networkspec element at the command line") and
  shakenfist/actions#323 ("sync_component_docs: keep a directory's
  own page at its directory") were opened and self-closed on
  2026-12-16 with zero comments and zero review comments, and
  neither has been looked at since. shakenfist/shakenfist#5306,
  the one that *was* read, turned out to contain a real defect
  (filed as shakenfist/shakenfist#5313) that the automated fix for
  the same function missed. These two may do the same. Reading them
  is not this plan's work and not an audit's -- it was flagged to
  the operator on 2026-12-17 and is recorded here so it is not
  lost.
* **Whether `REVIEW-STATE-TEMPLATE.md` belongs in the criterion.**
  `development#574` asks for it; *Open questions* 3 only settles
  the scanners. All three copies carry it, so the measurement
  is there; the question is whether a repository that reviews
  without a state file is failing a standard or choosing a
  workflow.
* **Back-porting Step 1 to the copies that lack it.** On `develop`,
  ryll's document leaves the operator's first-pass
  read as a box in the Mermaid diagram; client-python-k3s#195 wrote it a
  section, with the reason the others never give -- it is the only
  pass made by someone who cannot be prompt-injected by what they
  are reading. Phase 2 extracts it as a block; adopting it is a pull
  request in ryll, and not this plan's to open.
* **`PLAN-fork-guards.md` staleness after #5311.** Its Situation
  count (`:635-638`, two adopters) and its phase 3 reference to the
  matcher on the unmerged `merge-template` branch (`:1143-1144`) are
  both stale; correct them in that plan's own pull request.
* **Anchoring the shared-block marker regex.** Filed as
  shakenfist/development#583; phase 1 only works around it.
* **Holding the private repositories to the same standard.**
  `PLAN-external-audit-targets.md` brings repositories in another
  organisation into the audit. A merge process matters more, not
  less, where the audit's results stay inside the adopting
  organisation.
* **A fleet count on the compliance page.** External contributions
  per repository, so the eight-of-23 figure in *Situation* does not
  have to be re-measured by hand the next time somebody asks who
  receives them.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

None found here yet. Three defects from the same incident are filed
and belong to the repositories that own them rather than to this
plan, and a fourth is owned by `PLAN-fork-guards.md` phase 6:
shakenfist/shakenfist#5313 (`transition_permitted()` raising
`TypeError` on a `None` entry, which is the defect the external
contribution was reporting and which the automated fix for the same
function did not address), #5314 (the issue-fix lane standing down
per issue rather than per file, which is why two pull requests
collided on one function) and shakenfist/private-ci#351 (the
dashboard not distinguishing an external contribution from an
automated one). The fourth is #5315, the unattended scanner lane.

One defect in this repository's own tooling, found while writing
this plan and not yet fixed (shakenfist/development#583): the shared-block marker regex in
`scripts/audit/text/shared_blocks.py:26` is not line-anchored, so a
document that quotes a complete marker acquires a phantom block with
no end marker. `templates/shared-blocks/README.md` escapes it only
by accident, because its placeholders are `<name>` and `v<N>` and
match neither capture group. The consumers it exposes are the ones
that run `validate_shared_blocks`: `push-audit` on PUSH-AUDIT.md and
`plan-template` on PLAN-TEMPLATE.md. `plan-shared-blocks` does read
plan files, this one included, but it only version-compares markers
outside fences, so quoting a marker here risks a stale-version
finding, not a phantom block.

One measurement trap, recorded because the next person pays for it:
`closed_by` is populated on the issues endpoint and `null` on the
pulls endpoint for every pull request, merged or not. Reading the
obvious field returns "nobody closed any of them", which looks like
data.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
