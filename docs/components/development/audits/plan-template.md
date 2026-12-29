# Audit: Plan template

## What we check

`PLAN-TEMPLATE.md` is the starting point for every master plan a
repository writes into `docs/plans/`. Most of what it says is not
project-specific -- how phase files are named, that sub-agents do the
implementation work, what the effort levels mean, which models are
available. That wording was copied between repositories by hand and
drifted, so it is now embedded as versioned shared blocks.

Repositories carrying a `PLAN-TEMPLATE.md` must embed the current
version of each of:

* **`plan-file-conventions`** -- where plans live, how phase files are
  named, how phases are tracked, and the one-commit-per-logical-change
  rule. Since v3 it says that a phase may be planned in a file of its
  own or as a prose section of the master plan, that both are
  allowed, and that the Execution table's `Plan` column is present
  with phase files and absent with sections, because there is no file
  to name. v2 described only the phase-file form while
  `plan-push-audit-phase` assumed the prose form was available, so a
  planner could not tell from the blocks whether the form this
  repository uses was sanctioned;
* **`plan-status-vocabulary`** -- the fixed set of terms a status cell
  may hold, in the plan's phase table and in `docs/plans/index.md`
  (the `plan-index` audit enforces the index half);
* **`subagent-execution-model`** -- implementation happens in
  sub-agents, the plan/spawn/review/retry/commit loop, and when to use
  worktree isolation;
* **`plan-planning-effort`** -- the master plan is planned at high
  effort, and each phase plan states its own planning effort;
* **`subagent-step-guidance`** -- the step table, the effort ladder
  (`low` through `max`), and what makes a good sub-agent brief,
  and, since v2, that a verification step names the files it tests
  and says why each is quiet when the work did nothing, and that a
  file the run itself rewrites -- because it carries a timestamp,
  or the very data the run bumps -- is in a did-anything-change
  test only if the brief says which part of it is excluded;
* **`subagent-model-roster`** -- which models sub-agents may be given,
  what each is for, their context windows, and the
  skew-to-the-more-capable-model rule;
* **`plan-review-checklist`** -- what the management session verifies
  after a sub-agent completes;
* **`plan-closeout-sections`** -- the Future work, Bugs fixed and Back
  brief sections;
* **`plan-push-audit-phase`** -- that every master plan ends with a
  phase running the repository's `PUSH-AUDIT.md` over the whole plan's
  work. This is what gives the pre-push audit a trigger; see the
  `push-audit` audit for the runbook it starts. Since v2 it also
  carries a plan-authoring requirement: because a diff against the
  default branch is empty once a plan's phases have merged, and
  unrelated work landing between phases makes the range underivable
  afterwards, each phase records what put it on the default branch as
  it lands -- the merge commit of its pull request, or every commit of
  the phase where it landed directly. That goes in a `Merged` column
  where the Execution phases are a table, added last so a row which
  omits it still reaches `Status`, or a `Merged:` line where they are
  prose sections. It never goes in the `Status` cell, which
  `plan-status-vocabulary` reserves for a single term. Since v3 the
  rule that a plan already in a terminal status is not reopened to
  acquire the phase names all three terminal statuses (`Complete`,
  `Abandoned` and `Superseded`), not `Complete` alone. Since v4 a
  repository with no `PUSH-AUDIT.md` is no longer left to invent its
  own checklist: the phase requires a floor of five items, applied to
  the recorded landings -- that each landing takes one of the
  recorded forms, that unattended work reports its own failure, that
  no secret or token entered a repository and no private hostname or
  address entered a more public one, that nothing removed has a
  consumer left, and that publishing fails closed -- each with a
  verdict or a reason it does not apply. Since v5 the block says that
  `first..last` is the label the `Merged` column records and not the
  range to diff: `A..B` excludes `A`, so a direct landing is read as
  `<first>^..<last>`, and the floor's first item says so too. This
  repository's runbook has carried that warning since it was written
  (`PUSH-AUDIT.md`), but a repository with no runbook had only the
  floor, and the commit a dropped caret loses is the first of the
  phase -- which is where a version bump or a column addition tends
  to live. Since v6 the block no longer asks for the plan's diff
  against the default branch, which is empty once the phases have
  merged: the phase reads the recorded landings, either one at a time
  with the findings pooled or as the union of their diffs, and never
  as one span from the first to the last; and
* **`plan-phase-landing`** -- that a phase is closed out in the first
  commit of the next phase rather than in a pull request of its own,
  so that the merge commit the `Merged` cell records is known by the
  time it is written; that the push-audit phase, being last, closes
  itself out and is the one row permitted to omit that cell; and that
  `REVIEWS.md` is not pruned or regenerated in a pull request that
  changes code or documentation, because the `prune-reviews` workflow
  heals it on the next push to the default branch. It amends the
  block above, whose account of the `Merged` column it states the
  single exception to. Since v2 that exception is stated as a test --
  whether any pull request lands after the audit phase's own -- and
  it covers the ordering v1 did not: findings whose pull requests
  land while the audit phase is still in review, which leaves no
  carrier even though the audit found plenty. v1 granted the free
  pass only where the audit found nothing, so a plan in the inverted
  ordering had to argue the carve-out in prose outside the conditions
  the block stated, which one plan's push audit duly did
  ([shakenfist/development#163](https://github.com/shakenfist/development/issues/163)).

Every embedded block must be verbatim and at the current version.

Repositories with no `PLAN-TEMPLATE.md` are N/A. Whether every project
should have one is a separate decision, not smuggled in here: a
template's project-specific half has to be written with real knowledge
of the project, and an empty one is worse than none.

A `PLAN-TEMPLATE.md` that is there but cannot be read -- over the 2 MB
read limit, or a symlink out of the repository -- fails rather than
being treated as absent: standing down would close an open issue about
a file nobody could check.

The roster is its own block because it changes on a different cadence
-- models ship and retire while the effort ladder sits still. That is
also how models are *managed* fleet-wide: edit
`templates/shared-blocks/subagent-model-roster.md`, bump its version,
commit, and the next audit run files an issue against every lagging
repository.

### What stays project-specific

A section of `PLAN-TEMPLATE.md` is either wholly shared or wholly
project-specific; generic rules and local examples are not interleaved
within a section. Where a section is a generic rule plus a local
example, the rule is the shared block and the example follows it in an
`!!! note "In this project"` admonition.

The admonition is deliberate. Template sections survive into the plans
written from them, which publish through mkdocs-material, so it renders
as a proper callout -- whereas a repeated `### In this project` heading
would mint duplicate anchor IDs and duplicate table-of-contents entries
in every one of those plans.

That justification applies to repositories whose plans publish through
mkdocs. A repository that publishes nothing (one with no `mkdocs.yml`)
may mark its project-specific runs with any non-heading marker, such as
a bold lead-in paragraph. The check tests for neither form.

Only the short runs trailing a shared block need the admonition. Whole
sections that are project-specific in their entirety -- `## Prompt`,
`### Success criteria`, `### Documentation index maintenance` --
announce themselves by their headings and are left alone, as are the
`...` placeholder sections.

Project-specific, and therefore never a shared block:

* the `## Prompt` preamble -- which codebase to explore, which files to
  read first, which external concepts may need research;
* `### Success criteria` -- the project's own build, lint, test and
  documentation gates;
* the worked examples under `### Planning effort` and the
  project-specific entries under the review checklist; and
* `### Documentation index maintenance`, where the project has one.

### Shared blocks

Shared blocks are canonical wording embedded verbatim across
repositories between `<!-- shared-block: <name> v<N> -->` and
`<!-- shared-block-end -->` markers; the canonical copies live in
`templates/shared-blocks/`, whose `README.md` describes the
mechanism. The check fails when a required block is missing, and
when any embedded block is stale, has drifted from the canonical
wording, is unknown, is embedded more than once, or has no end marker
of its own. Each begin marker pairs with the first end marker after
it, so a block left open when the next one begins -- never closed, or
with another block nested inside it -- is reported as having no end
marker rather than being measured against the next block's. Each
problem names the one block it is about, and a stale, drifted or
missing block's names the canonical file to copy. A version of more
than six digits is not read as a marker, so a block carrying one is
reported missing.

### Recently enforced

**`plan-phase-landing` became a required block on 2026-09-20**, and the
repositories that do not yet embed it are non-compliant on the
generated compliance page from that date rather than from any change
of their own. The fix is a verbatim copy of
`templates/shared-blocks/plan-phase-landing.md` from
`shakenfist/development`, markers included;
`templates/shared-blocks/README.md` describes the copy discipline, and
says under *Requiring a block in a document* why a block here is
enforced with a backlog open rather than after a sweep.

## Template

`templates/shared-blocks/` holds the canonical copy of each block
listed above. Copy each one verbatim, markers included, into the
matching section of the repository's `PLAN-TEMPLATE.md`.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#plan-template).
