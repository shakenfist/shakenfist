# Comment discipline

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

A human review pass over `shakenfist/actions` in December 2026 (its
`reviews` branch, 84c6179, which takes the repository to 190 of 190
in-scope files reviewed) concluded that the comments -- in
workflows and helper scripts above all -- are individually
reasonable but have grown far longer than they need to be. Measured
on `actions` main at 13be4f7, counting full-line `#` comments:

| Where | Comment lines | Blocks of 8+ lines | Longest block |
|---|---|---|---|
| `.github/workflows/*.yml` (12 files) | 1,469 of 2,839 (52%) | 64 | 63 lines, `smoke-cluster.yml:164`, explaining one `runs-on:` line |
| `tools/*.sh`, `tools/*.py` (53 files) | 3,014 of 10,640 (28%) | 107 | 112 lines, the header of `ci_headroom_collect.sh` |
| `*/action.yml` (11 files) | 167 of 1,551 (11%) | 6 | 24 lines |

The comment ratchet's own detector gives the same three rows at
fb012e9, and counts its oversize blocks (over 15 lines) as 30 in all
12 workflows, 50 in 36 of the `tools/` files and 1 in the
`action.yml` files; `--report` lists 138 repository-wide, the
other 57 in 30 files outside those three areas, mostly `ansible/`.

Reading the two longest blocks shows what the length is made of.
Three kinds of text are interleaved:

1. **Constraints the code cannot state**, which a reader needs at
   that line. `smoke-cluster.yml` explains that its runner labels
   are prefixed `bound-` so that no unbound job's labels can be a
   subset of the runner's. This is what a comment is for.
2. **History.** "the s-cloud and s-cluster tokens ... are all
   gone"; "That produced a *Capacity guard census* section with
   nothing to count on every run since the stage-event filter was
   fixed". This is the commit message, kept twice.
3. **Measurements and design reasoning.** "the slim-primary jobs
   peak at 2678-2714 MB while slim-tier sits at 2618 MB";
   "Measured across 204 CI job-runs". True on the day, stale soon
   after, and the class of material `llm-doc-discipline` already
   sends to `docs/`.

The growth has a mechanism, and it is ours. The automated reviewer
(`review-pr-with-claude` in `actions`) defines its `document` action
as "Documentation should be added or updated"; the
`respond-to-review` skill (in the operator's private `llm-setup`
repository) resolves a `document` item by addressing it "if it is a
comment or a docstring". Every review round therefore adds to a
comment and nothing ever takes away, and the comment becomes a
changelog of the review rounds that touched its code.

A policy already exists and has not held. `comment-proportion` v1
(`templates/shared-blocks/comment-proportion.md`) says a comment earns
its length by saying what the code cannot, and flags a block over
roughly fifteen lines on a body under ten -- but it is read only by a
push audit, it is advisory, and it says nothing about history. The
`push-audit` criterion requires it in every `PUSH-AUDIT.md` it covers:
14 repositories, 12 of them compliant (`docs/audits/compliance.md`,
*push-audit*). The source size ratchet's own README describes exactly
this failure for file length: "an advisory sentence caught neither".
This plan is that ratchet's argument applied to comments.

Two properties of the fleet shape what can be done:

* **Comment edits stale review marks.** Marks are keyed to blob
  SHAs and `prune` drops any mark whose file changed; there is no
  carry-forward for comment-only edits (`docs/code-review-tracking.md`,
  *Staleness*), and this plan does not add one, because the comments
  are exactly what was reviewed. Every file this plan trims must be
  re-reviewed. The operator has accepted that cost in exchange for
  a better codebase; the trimmed file is shorter, which makes the
  re-review cheaper. The pilot is still kept small, but so that the
  skill is corrected before it runs widely, not to save marks. In
  other repositories the steady state is trimming *during* a review
  session, before stamping.
* **The source size ratchet already has fleet machinery, and its
  script is deployed in 20 repositories.** The `source-size-ratchet`
  criterion requires a byte-identical copy of
  `tools/source-size-ratchet.py`, a pre-commit hook that runs it, and
  a CI lane that reaches the hook (`docs/audits/source-size-ratchet.md`).
  A comment ratchet built into that script reaches every adopter
  through the existing criterion, hook and lane, with no new criterion
  for the audit to carry. The distinction that matters for every
  number in this plan: the *criterion* applies to 23 repositories
  (`images` and `private-ci` are N/A), and the *script* is deployed
  in 20 of them, `shakenfist/actions` -- the repository this plan
  sweeps -- among them (read from each default branch on 2026-12-06).
  The three without it, client-python-k3s, divergulent and
  kerbside-patches, are `PLAN-size-ratchet`'s backlog, not this
  plan's. So the comment ratchet reaches nearly the whole fleet
  through resyncs of a script already deployed.

## Mission and problem statement

Make long comments a decision rather than a drift, the way the size
ratchet did for long files, and stop our own review tooling from
being the thing that lengthens them. Concretely:

1. **Write the rule down where it is read.** `comment-proportion` v2
   adds what v1 lacks: a comment describes the code as it is now;
   history appears only where it records a previous mistake that must
   not be made again -- a hard-won lesson the implementation does not
   make obvious -- and is written as the lesson rather than the
   story; measurements and design reasoning go to `docs/` with a
   pointer; and touching a comment means rewriting it, not appending
   to it.
2. **Close the inflow.** Change the reviewer's definition of
   `document` and `respond-to-review`'s handling of it, so a review
   round rewrites a comment rather than lengthening it, and have the
   reviewer notice a comment grown by appended history.
3. **Ratchet it.** Extend `source-size-ratchet.py` to baseline the
   comment blocks over a threshold in each file, so neither the
   total nor the longest of a file's long blocks may rise without a
   baseline edit a reviewer cannot scroll past. The length
   ratchet's threshold is crossed rarely -- a file reaches 1,500 lines
   once -- so its hand edits are genuinely occasional. A 16-line
   comment block in a new file is not rare, so the ongoing friction is
   an open empirical question rather than an assumption; step 3b
   measures it from history before the hook is enforced anywhere.
4. **Give the backlog a tool.** A `trim-comments` skill that
   rewrites a file's comment blocks to the v2 minimum, moving rather
   than deleting what belongs in `docs/`, and refuses to touch
   anything in the trimmed file but its comments. Pilot it on three
   files in `actions`.
5. **Let the audit carry it.** The ratchet reaches the fleet through
   the existing `source-size-ratchet` criterion, at the speed that
   criterion's own rollout reaches it -- three deployments today, 20
   repositories with an open adoption issue -- and the v2 block
   through the existing shared-block check, which reaches every
   repository with a `PUSH-AUDIT.md` immediately.

**Out of scope.** Trimming the backlog of every *other* repository
is not a phase: the ratchet stops growth there, and the backlog
shrinks as files come up for review and the skill is run on them
before stamping. `actions` is the exception -- its review prompted
this plan, so it is swept in full once the pilot has corrected the
skill. Docstrings and
Rust `///` / `//!` doc comments are out of scope (see *Open
questions*, 3). A carry-forward of review marks across comment-only
edits is deliberately not built (see *Situation*). No judgement
criterion -- "is this comment pithy?" -- is added; the audits here
measure, and `docs/consistency-audits.md` already records that
criteria needing reading get no check. Phase 1's push-audit resyncs
other than `actions` (4c) are background `template-resync` work driven
by the issues the audit files; the plan does not wait on them.

## Open questions

1. **Extend `source-size-ratchet.py`, or a separate template and
   criterion?** Default: extend. One script, one hook, one CI lane
   and one criterion are *already specified* for 23 repositories, and
   deployed in three; a second template would need its own criterion,
   its own frozen issue title and its own fleet sweep, for a check
   that is the same shape (a per-file baseline that may shrink and may
   not grow). Extending is still the right call on the real numbers --
   a second criterion would have 23 adoptions of its own to chase
   rather than inheriting a rollout already in progress -- but the
   argument is "no second rollout", not "reaches 23 today". The cost
   is that the script's name undersells it, and the criterion's
   specification must say it now checks two things.
2. **Threshold and metric.** Default: a *block* is a run of
   full-line comments not interrupted by a line of code (blank lines
   inside the run do not end it, so inserting one cannot split a
   block under the threshold); a block's *length* is its number of
   comment lines, so blank lines neither end it nor count towards
   it, and a file of nothing but comments and blank lines is one
   block; a block is *oversize* above 15 lines, the figure v1
   already uses, so 16 is the shortest that counts. A file's entry
   is two numbers, baselined as the size ratchet baselines a file's
   length: the *total* length of its oversize blocks, and the length
   of its *longest* block. Either rising past its entry fails.
   Totalling whole blocks rather than their excess over 15 means
   splitting a 40-line block into two 20-line blocks with a code
   line between them does not reduce the total. Splitting *below* the
   threshold does -- three 13-line blocks leave a total of 0 -- which
   is the limit of any per-block threshold, accepted: the
   `trim-comments` skill (step 4b) forbids splitting to pass, and 3b's
   numbers say whether a third per-file number, all comment lines, is
   needed. The converse also holds: deleting or moving the code line
   between two oversize blocks merges them, so the longest can rise
   on a commit that adds no comment line, and the comment-pass failure
   message says so. The longest is there
   because a total alone lets one block grow by paying for it
   elsewhere: a file with blocks of 16 and 20 lines (total 36) would
   pass with the 16 cut to 10 and the 20 grown to 26 (total 26). With
   both numbers, compensation is accepted only below the file's
   longest block -- the 16 may grow to 20 while the 20 shrinks -- and
   so is a new block that fits the file's existing budget: trim the 16
   to 15 and add a new 16 elsewhere, and both numbers stand. The
   guarantee is per file, not per block; growth is capped, placement
   is not.
   Blocks themselves are not baselined: they have no identity that
   survives an edit (lines move, blocks merge and split), and a
   per-file pair keeps a growth a one-line baseline diff.

   **The body condition is dropped, deliberately.** v1's test is
   two-part -- "any comment block over roughly fifteen lines attached
   to a body under ten" -- and the ratchet's is block length alone,
   because measuring the body means a parser per language. The
   consequence is that the mechanism is stricter than the policy: a
   16-line constraint comment on a 300-line function is fine to the
   block and oversize to the hook. v2 therefore says both rules (step
   1a, addition (vi)), so a reader who hits the hook knows that
   crossing the threshold asks for a baseline entry with a reason,
   not for the comment to be wrong.
3. **Doc comments.** Default: out of scope. Python docstrings need
   the tokenizer and Rust `///` is public API documentation with its
   own norms; both are *Future work*. Plain `//` comments in Rust,
   Go, TypeScript, JavaScript, C and C++ are in scope, since the Rust
   repositories are a large part of the fleet.
4. **Pilot scope against review marks.** Default: three files in
   `actions` -- `.github/workflows/smoke-cluster.yml`,
   `tools/ci_headroom_collect.sh`, `tools/mermaid-lint.sh`, the three
   largest offenders across the two kinds of file -- once `actions`'
   `reviews` branch has merged, so the marks the pilot stales are
   recorded first and their loss is visible as an ordinary prune. That
   has happened (`shakenfist/actions#288`). The operator has accepted
   re-reviewing every file trimmed (2026-12-05), so the pilot is
   followed by a sweep of the rest of `actions` (step 4f) rather than
   stopping at three files.
5. **Writing-time guidance.** The v2 block lives in `PUSH-AUDIT.md`,
   which is read at push time, after the comment is written. Default:
   add one line to the operator's global `CLAUDE.md` (in `llm-setup`)
   under *Code preferences*, pointing at the block, because that is
   the only file read in every session at the moment a comment is
   written. Not `AGENTS.md`: a fleet-wide line there costs context in
   every repository's every session for a rule that has one source.

## Execution

The phases are tabulated under *Phases*, after the shared conventions
they follow.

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

### Phases

Phases are sections of this plan, as `docs/plans/index.md` says
plans here are written. Phases 2 and 4 land partly outside this
repository, in `shakenfist/actions` and in the operator's private
`llm-setup` repository (GitLab, `private/claude`), and partly here
(steps 2c and the template work). A `Merged` cell records a landing
here as `<sha> (#pr)` and one in another repository as `<repo> <sha>
(#pr)`. A landing with no pull request drops the `(#pr)`, and one of
more than one commit records `<first>..<last>`, as
`plan-push-audit-phase` requires. Landings are separated by
semicolons.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. `comment-proportion` v2 | Complete | d9dc7fc (#517); llm-setup 4ea1cf2 |
| 2. Close the review inflow | Complete | fc305a8 (#519); f6f108d (#520); actions 914ce70 (#291); actions fb012e9 (#293); llm-setup b906421 |
| 3. The comment ratchet | Complete | 64b6a7c (#521) |
| 4. `trim-comments` and the `actions` pilot | Complete | 3646924 (#522); a735032 (#524); 50d0aed (#526); llm-setup 61f6bb7; llm-setup 2afa5b6; actions 3c7079b (#294); actions b4032e0 (#295); actions e1935f3 (#299); actions 87e6f0d (#300); actions a17d2e1 (#301); actions c84dce3 (#302); actions 4350243 (#303); actions 7927fa7 (#304); actions ca0462d (#305); actions 70ea866 (#308) |
| 5. Fleet rollout through the audit | Not started | |
| 6. Push audit | Complete | |

Ordering: 1 before everything, because 2, 3 and 4 all cite the
block. 3 before 4, because the skill uses the ratchet's report mode
to find its targets and the pilot tightens both baselines. 4 before
5, because the pilot is the first other repository the new script runs
in, and a script a criterion holds 23 repositories to byte for byte
should have run somewhere other than its own home first. 2 is
independent of 3 and 4 and can run in parallel with them.

### Phase 1: `comment-proportion` v2

Effort: high to plan (it changes what every push audit asks of a
comment), medium to execute. Planned 2026-12-06 on branch
`comment-discipline-phase-01-comment-proportion-v2`.

**What the survey found** (2026-12-06, against main at 35db845).
The false claims below are corrected in place in this section; a
later step need not redo that.

- The block is as described: `templates/shared-blocks/comment-proportion.md`
  is v1, 21 lines with its markers, one commit (`fbcd759`), no v2
  anywhere. v1's fourth bullet (lines 18-20) is the `docs/` pointer
  rule this phase merges into (iii). The copy in `PUSH-AUDIT.md`
  (lines 270-289) is identical to it.
- A bump fails a copy on the marker alone. `validate_shared_blocks`
  (`scripts/audit/text/shared_blocks.py:156`) reports a stale version
  before it compares text, and the `push-audit` check
  (`scripts/audit/checks/plans.py:1813`, issue title *Pre-push audit
  file*) runs it over `PUSH_AUDIT_BLOCKS` (`plans.py:266-275`).
  *Updating a block* (`templates/shared-blocks/README.md:87-96`) asks
  for exactly three things -- edit, bump, commit -- and no changelog.
- **The block is embedded in 15 runbooks, not "20+".** All 15
  repositories with a `PUSH-AUDIT.md` carry it at v1 on their default
  branch (read with `gh api` in step 1b; the survey's own read found
  14, missing `images`, whose `PUSH-AUDIT.md` landed in images#61
  after the 2026-11-29 compliance page was generated). Thirteen are
  compliant on `push-audit`; the other two, client-python-k3s (#175)
  and divergulent (#157), are already non-compliant over a stale
  `source-file-size` and have an open issue, which the bump adds a
  second reason to rather than filing a new one. Thirteen less
  development, which 1b updates: **12 newly failing, not the 11 the
  plan expected.**
- **The snapshot recipe cannot measure that number on its own.**
  `tools/audit-snapshot.sh` audits the working trees under
  `~/src/shakenfist` and skips any directory with `-wt-` in its name
  (line 60). On 2026-12-06 those checkouts were 5 to 275 commits
  behind their remotes, most on `develop`; teneral, one of the 12,
  has no checkout; and the `development` row is the stale primary
  clone, never this worktree, so it cannot show 1b's update. Decision
  1 says what replaces it.
- Prose references, with verdicts recorded here so 1b only
  re-confirms them: the `source-file-size` block
  (`templates/shared-blocks/source-file-size.md:49-51`, and its copy
  at `PUSH-AUDIT.md:341`) names the block and depends on nothing in
  it -- **stands**, so there is no second bump.
  `docs/audits/test-coverage.md:53-55` and `docs/audits/push-audit.md:16`
  name it -- **stand**. `docs/audits/push-audit.md:76-86`, *Why
  comment proportion is a judgment check* -- **deferred to 5a**, as
  planned. Not in the plan's list, and standing:
  `templates/shared-blocks/README.md:33` (the required-blocks list),
  `PUSH_AUDIT_BLOCKS`, and test references in
  `scripts/tests/test_plans.py` and `test_plan_documents.py`, none of
  which depends on the version. `REVIEWS.md` and `.vscode/` carry a
  review mark on the block that the new bytes invalidate; those are
  regenerated, never edited.
- `~/src/private/llm-setup/dot-claude/CLAUDE.md` is the file
  `~/.claude/CLAUDE.md` links to. Its *Code preferences* section
  (line 92) opens "When generating python:" and holds only Python and
  CI-step rules; nothing in it mentions comments. The repository
  (GitLab `private/claude`) takes both direct commits to `main` and
  merged topic branches.

**Decisions.**

1. **The fleet count comes from GitHub, and the snapshot checks the
   mechanism.** 1b reads each fleet repository's default-branch
   `PUSH-AUDIT.md` with `gh api` and records which carry
   `comment-proportion v1`; that list, less development, is the
   newly-failing count, because the check compares markers only. The
   snapshot recipe still runs, because it is the one measurement
   that runs the real check against the real canonical file. Its
   expected diff is falsifiable: every local checkout whose
   `PUSH-AUDIT.md` carries v1 flips to non-compliant on `push-audit`
   with a stale `comment-proportion` reason, and nothing else changes
   in any repository or criterion. Snapshots go under the session
   scratchpad, not `/tmp`.
2. **The 40-line budget is the whole file, markers and header
   included.** Every copy costs its full length in 15 runbooks and in
   every sub-agent brief built from them, so the budget is that
   length. That leaves about 33 lines for the rules after the header
   paragraph, the markers and blank lines, against v1's 15. If they
   will not fit, (vi) shrinks first, as the brief already says.
3. **No `source-file-size` bump.** Its reference is to the block's
   name, and v2 keeps the name.
4. **The `CLAUDE.md` line goes first in *Code preferences*, above
   "When generating python:", not among the Python bullets.** It is
   language-independent, and under that heading it would read as a
   Python rule. Direct commit to `llm-setup` `main`, pushed to GitLab
   when the phase lands.
5. **The 12 issues the bump files are not this phase's work.** That
   is the design in *Updating a block*: the next audit run files
   them, and `template-resync` works them. Phase 4c works `actions`'
   one. The rest are recorded as filed, not chased.
6. **The wording gets the operator's read before merge, and review
   rounds rewrite within the budget.** After merge, any change to the
   wording is v3 and another 12-repository sweep. A v2 found wanting
   in review is cheap to fix before merge and expensive after it. A
   bot review item on the block is applied by rewriting the bullet it
   concerns, never by adding one, and the file stays under 40 lines
   after every round.

The decision most open to argument is 2. Counting the header and
markers costs about seven of the 40 lines. The alternative, 40 lines
between the markers, would give the wording more room but make every
copy longer. The operator chose the whole-file reading on
2026-12-06.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | **First**, before editing anything, take the `before` snapshot from this worktree: `tools/audit-snapshot.sh ~/src/shakenfist <scratchpad>/snap/before` (the management session names the scratchpad path). It must run before the canonical block changes, because the checker reads the canonical copy from the worktree it runs in. Then rewrite `templates/shared-blocks/comment-proportion.md` as v2 (bump the begin marker to `v2`; keep the header paragraph as it is). Keep **all four** of v1's bullets in substance; v1's fourth ("prose that documents user-visible behaviour rather than the implementation usually belongs in `docs/`, with the comment reduced to a pointer") merges into addition (iii) as one rule covering both classes of material -- do not drop it. Add, in this order: (i) a comment describes the code as it is now; the history of a block -- what it replaced, what was removed, which fix came when -- belongs in the commit message; (ii) the one exception is history recording a previous mistake that must not be made again, a hard-won lesson the implementation does not make obvious, and it is written as the lesson ("do not X: Y happens") rather than as the story of learning it; (iii) measurements, figures, comparisons of alternatives and prose about user-visible behaviour go stale in a comment and belong in `docs/`, the comment keeping the conclusion and a pointer; (iv) when code a comment describes changes, rewrite the comment to fit, never append a paragraph to it; (v) in configuration (a workflow, an action, an Ansible task) the commented code is often a single line, so the length test is whether each sentence is still a constraint on that line; (vi) the judgment rule is a block over roughly fifteen lines on a body under ten; where a repository runs the `source-size-ratchet` hook, it separately ratchets block length alone, so a block the judgment rule endorses can still fail the hook -- which asks for a baseline entry with a reason in the pull request, not for the comment to be shortened. **The whole file, markers and header included, stays under 40 lines** (decision 2): it is embedded in 15 runbooks and is itself subject to the rule. If 40 will not hold the additions, (vi) gives way first: one sentence, with a pointer to `templates/source-size-ratchet/README.md` for the mechanism. Wrap at the width v1 uses. Read `templates/shared-blocks/README.md` *Updating a block* first. Commit subject: "Bump comment-proportion to v2." |
| 1b | medium | sonnet | none | Re-embed the v2 block byte for byte in this repository's `PUSH-AUDIT.md`, replacing the v1 copy between its markers (lines 270-289 on 35db845). `grep -rn 'shared-block: comment-proportion'` outside `docs/plans/` should then find only the canonical file, that copy and the `v3` fixture in `scripts/tests/test_plans.py`. Re-confirm the prose-reference verdicts in *What the survey found* with `grep -rn comment-proportion` outside `docs/plans/`, and report any reference not listed there; do not edit them. Then take the `after` snapshot and the diff (`tools/audit-snapshot.sh ~/src/shakenfist <scratchpad>/snap/after`, then `--diff`), and report it against decision 1's expected diff. Then, read-only, list every `shakenfist` repository whose default-branch `PUSH-AUDIT.md` carries `shared-block: comment-proportion`, with its version (`gh api repos/shakenfist/<repo>/contents/PUSH-AUDIT.md`; take the repository list from the audit matrix in `.github/workflows/consistency-audit.yml`, not from local checkouts). Hand both results back; the management session records them in this section. Run `pre-commit run --all-files`. Commit subject: "Embed comment-proportion v2 here." |
| 1c | medium | sonnet | none | In `~/src/private/llm-setup/dot-claude/CLAUDE.md`, under *Code preferences* (line 92), add one bullet **above** "When generating python:", as a line of its own rather than among the Python bullets (decision 4): comments state what the code cannot; history only as a lesson not to repeat; rewrite rather than append; the canonical rule is `comment-proportion` in shakenfist/development. Two lines at most. Separate commit on `llm-setup` `main`; the operator approved this edit by approving this plan. Do not push; the management session pushes when the phase lands. Leave the untracked `dot-claude/skills/.trash/` alone. |

Landing: 1a and 1b, and the measurements recorded in this section,
are one pull request here. 1c is one commit in `llm-setup`. The
`Merged` cell records both, as `<merge sha> (#pr); llm-setup <sha>`.

**Execution notes** (2026-12-06, AEDT).

- Steps ran 1a, then 1b and 1c in parallel: 1c writes only to
  `llm-setup`, so the two never shared a tree. 1a took the `before`
  snapshot before it edited the block.
- v2 is 37 lines with its markers and header. v1's text is kept word
  for word apart from its fourth bullet, which (iii) absorbs, and
  (vi) did not have to shrink.
- Snapshot diff, 20 local checkouts: `push-audit` went from pass to
  fail on a stale `comment-proportion` for actions, development (the
  stale primary clone), hunkydory, kerbside, ryll, sfui and
  shakenfist, and gained that reason beside a stale
  `source-file-size` for andris, client-python-k3s, divergulent,
  instar, occystrap and uncalibrated-sextant. Of those, andris,
  instar, occystrap and uncalibrated-sextant are compliant on
  GitHub, their local checkouts predating their `source-file-size`
  resync; client-python-k3s and divergulent are the two already
  non-compliant. The 13 rows are the 15 fleet repositories carrying
  v1 less teneral, which has no checkout, and images, whose checkout
  predates images#61 and has no `PUSH-AUDIT.md`. Nothing else changed in any repository
  or criterion, apart from one `gh` timeout on instar's networked
  `scheduled-workflow-health`, which is not a finding. That is
  decision 1's expected diff.
- Fleet read, default branches: `comment-proportion v1` in actions,
  andris, client-python-k3s, development, divergulent, hunkydory,
  images, instar, kerbside, occystrap, ryll, sfui, shakenfist,
  teneral and uncalibrated-sextant; no `PUSH-AUDIT.md` in the other
  ten. **12 newly failing.** The counts above in this section and in
  step 2b's brief are corrected to match.
- The operator chose when each push happens. The development pull
  request is opened by this session once the definition of done
  passes. The `llm-setup` commit is pushed only after that pull
  request merges, so the wording it points at can still change in
  review.
- Review round 1 on #517 rewrote one bullet and added one
  paragraph. The ratchet bullet now applies "where a repository's
  `source-size-ratchet` baselines comment blocks": today's hook
  baselines whole files only, and brief (vi) described the hook
  phase 3 ships. v2 stays 37 lines. `docs/audits/push-audit.md`
  *Recently enforced* gains a v2 paragraph, as the two block bumps
  before it did. Two choices stand as deliberate: (iii) drops v1's
  "usually", as brief (iii) worded it, so material that belongs in
  `docs/` is a finding rather than usually one; and the append rule
  is not labelled advisory, because the runbook has the auditor
  triage each finding as blocking or advisory, and the block labels
  only length, which alone is not a defect.

**Risks.**

- *The block outgrows its budget across review rounds.* This is
  what happened to this plan in review. Mitigation: decision 6. The
  management session runs `wc -l` on the canonical file before every
  push, and the operator reads the block in the pull request before
  merging.
- *The snapshot shows changes beyond `push-audit`.* That would mean
  the checker does something other than what the survey read.
  Mitigation: 1b reports the diff against decision 1's expectation,
  and anything outside it stops the phase before merge.
- *The count moves between planning and merge.* A repository may
  gain or lose a `PUSH-AUDIT.md`. Mitigation: 1b's `gh api` read is
  taken at implementation time, and its number is the one recorded,
  not this plan's first estimate.

**Definition of done.**

- `head -1 templates/shared-blocks/comment-proportion.md` shows `v2`,
  and `wc -l` on the file is under 40.
- v1's four rules and additions (i) to (vi) can each be pointed to in
  the v2 text; the management session lists them against line
  numbers in the pull request description.
- `diff <(sed -n '/shared-block: comment-proportion/,/shared-block-end/p' PUSH-AUDIT.md) templates/shared-blocks/comment-proportion.md`
  is empty.
- `audit-check.py --repo-path . --repo-name development` reports
  `push-audit` compliant from this worktree.
- The `CLAUDE.md` line is on `llm-setup` `main` on GitLab, and its
  sha is in the `Merged` cell.
- This section records the `gh api` repository list, the
  newly-failing count and the snapshot diff's outcome.

### Phase 2: close the review inflow

Effort: medium to plan and to execute. Three repositories, three
landings. Planned 2026-12-06 on branch
`comment-discipline-phase-02-review-inflow`.

**What the survey found** (2026-12-06; `actions` main at fc6fa35,
this repository's main at d9dc7fc, `llm-setup` at 4ea1cf2). The
false claims below are corrected in place in this section; a later
step need not redo that.

- **Nothing files an issue for a review item.** The old 2a brief
  ended "otherwise let the auto-filed issue carry it", copying
  `respond-to-review`'s *Triage* bullet (`SKILL.md:172-173`) and its
  example table row (`SKILL.md:138`, "one to the auto-filed issue").
  The shared action files no issues (`actions` `docs/consuming.md:440`),
  and this repository's `docs/automated-pr-review.md:332-334`
  records that filing one per `fix` and `document` item was built
  and removed because it never filed one. A `document` item the
  pull request does not take therefore goes nowhere unless someone
  files it. Decision 1 replaces the clause.
- The prompt is as described. *Action Types* is at
  `review-pr-with-claude.sh:543`, `document` at 546 ("Documentation
  should be added or updated"); the only other wording about
  documentation is the checklist entry "Documentation (are changes
  documented?)" at 509. Nothing in the prompt mentions comment
  length or history. The script is 846 lines, far from the
  1,500-line ratchet.
- `review-schema.json:46` describes the actions in one string
  ("fix=must fix, document=add docs, ..."). The script validates the
  model's output against the schema (`review-pr-with-claude.sh:18`,
  786-810); the model is never shown it.
- **The unit test asserts nothing about the prompt's wording.**
  `tests/test_review_pr_with_claude.py:104-115` stubs the CLI, which
  records only the prompt's size, and `:199-200` asserts it is
  non-zero. That stub is the one seam before merge.
- **There is no prompt artifact**, so the old definition of done
  ("shows the new `document` wording in its prompt artifact") could
  not be checked. The prompt is written to a `mktemp -d` directory
  (`review-pr-with-claude.sh:61,487`) that the exit trap removes, and
  the action uploads nothing. Decision 3 replaces it.
- **`review-pr-with-claude.sh` carries no review mark.**
  `shakenfist/actions#288` touched only the mark files, and the
  script is not in `REVIEWS.md`. `review-schema.json` is
  (`REVIEWS.md:99`, 2026-10-21), so 2b stales that mark instead. The
  paragraph claiming otherwise is removed.
- No `actions` document describes the action types (`docs/actions.md`,
  `AGENTS.md`, `ARCHITECTURE.md`; `docs/ci.md:188` mentions `fix` and
  `document` only as history). Here, `docs/automated-pr-review.md`
  defines them in the table at 87-92 (`document` at 90), and the
  paragraph after it (94-96) says nothing consumes the field. Its
  *Example Prompt Structure* (149-173) is illustrative and lists
  "Missing documentation" as a focus, not an action definition.
  `shakenfist`'s `docs/components/development/automated-pr-review.md`
  is a synced copy and follows by the docs sync.
- The action values do not change, so nothing that counts them
  does: `session-relay`'s `COUNT_KEYS` (`llm-setup`
  `bin/session-relay:144`) and `render-review.py:99,384` read the
  same four keys.
- Nothing in this phase has shipped, and no open pull request in
  `actions` or here touches these files.

**Decisions.**

1. **A `document` item is the pull request's to take or to file.**
   With no issue filed for it, "let the issue carry it" means
   dropping it. 2a's bullet says: rewrite the comment or docstring
   it concerns to the `comment-proportion` minimum; put design
   reasoning or a measurement in `docs/` with a one-line pointer;
   and file an issue, saying so in the reply, only where the item is
   about something the pull request did not touch. The example
   table row at `SKILL.md:138` changes with it, so the skill does not
   contradict itself.
2. **The append rule sits under *Action Types*, not in the
   checklist or *Important Rules*.** It says which action an item
   gets, as the four definitions do; *Important Rules* are about
   the JSON's shape. It is one short paragraph after the four
   bullets.
3. **2b adds a test that pins the two prompt changes.** The stub
   records the prompt as well as its size, and a test asserts the
   new `document` definition and the append rule are in it. It is
   the only check before a merge that reaches every repository at
   once, and the measurement that replaces the prompt artifact.
   Each assertion is mutation-checked: deleting the wording it
   pins must fail it.
4. **The two pull requests merge in order: `actions` first, then
   this one.** This one carries 2c, the fleet's account of the
   prompt, and merged first it would describe a reviewer that is not
   yet deployed. The `llm-setup` commit is pushed when this pull
   request merges, as phase 1's was. `Merged` records all three as
   `<sha> (#pr); actions <sha> (#pr); llm-setup <sha>`.
5. **2a and 2b run in parallel, 2c after 2b.** They write to three
   different trees. 2c copies 2b's wording, so it waits for it.

The decision most open to argument is 3. A test that pins prompt
prose fails on every rewording, and a later edit has to touch it.
That cost is wanted here: nothing else stops a later prompt edit
from silently dropping either rule. The assertions pin short
phrases, not whole sentences, to keep that cost small.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | In `~/src/private/llm-setup/dot-claude/skills/respond-to-review/SKILL.md`, *Triage*, replace the `document` bullet (lines 172-173: "address if it is a comment or a docstring; otherwise let the auto-filed issue carry it"). No issue is filed for review items any more -- that clause points at nothing (decision 1). New content: address it in the pull request. A comment or docstring is addressed by rewriting the block it concerns to the `comment-proportion` minimum: merge the new point into what is there, cut what it supersedes, never append a paragraph, and never record the review round itself in the comment. Design reasoning or a measurement goes in `docs/` with a one-line pointer from the code. Where the item is about something this pull request did not touch, file an issue and say so in the reply. Keep it to that bullet plus at most two sentences. Also change the example table's `document` row at line 138 ("one docstring, one to the auto-filed issue") to an example consistent with the new bullet, and `grep -n 'auto-filed' SKILL.md` must then find nothing. Commit on `llm-setup` `main`; the operator approved this edit by approving this plan. Do not push. Leave the untracked `dot-claude/skills/.trash/` alone. |
| 2b | medium | sonnet | worktree | In `shakenfist/actions`, in the worktree the management session names: read `AGENTS.md` first -- a merge to main deploys to every repository at once. In `review-pr-with-claude/review-pr-with-claude.sh`'s prompt heredoc, *Action Types* (line 543 on fc6fa35): redefine `document` as documentation in `docs/` that should be added or corrected, or a code comment that is missing or wrong -- and say it is not a request to lengthen a comment that is already correct. After the four bullets, add one short paragraph: a comment block this pull request lengthened by appending history, or a narrative of the change, rather than rewriting it, is a `consider` item in category `style` (decision 2). Write both so they stand on their own; do not cite `comment-proportion`, which 14 repositories still carry at v1. Update `review-schema.json:46`'s `document` wording to match. In `tests/test_review_pr_with_claude.py`, extend the `FAKE_CLAUDE` stub (lines 104-115) to record the prompt text alongside `prompt_bytes`, and add a test asserting both changes are present, pinning short phrases rather than whole sentences (decision 3). Mutation-check each assertion on a copy of the script, under `timeout`: removing the wording it pins must fail the test. Run `python3 -m unittest discover -s tests -t .` and `pre-commit run --all-files`. Do not hand-edit `REVIEWS.md` or `.vscode/`; the stale mark on `review-schema.json` is expected. Never write a bot trigger phrase anywhere (`AGENTS.md`, *Traps*). Commit subject: "Narrow the reviewer's document action." |
| 2c | low | sonnet | none | In **this** repository, update `docs/automated-pr-review.md` to 2b's wording, copied from 2b's diff: the *Action Types* table's `document` row (line 90, "Documentation should be added"), and the paragraph after the table (94-96), which gains the append rule in a sentence. Leave the schema block (57-81; the values do not change) and *Example Prompt Structure* (149-173; illustrative) alone. Do not edit `shakenfist`'s synced copy. Run `pre-commit run --all-files`. Commit subject: "Describe the narrowed document action." |

`review-schema.json`'s review mark on `actions` main goes stale with
2b, which is expected: marks are regenerated by
`tools/review-tracking.sh`, never edited, and the file goes on the
re-review list with the pilot's files.

**Execution notes** (2026-12-06, AEDT).

- Steps ran 2a and 2b in parallel, then 2c, which copied 2b's
  committed wording.
- 2a found the same false claim a third time, in the re-review
  paragraph ("a fresh set of auto-filed issues"), and fixed it too.
  The management session put back the pointer to `comment-proportion`
  the agent's bullet had dropped. `llm-setup` b906421, not pushed.
- 2b pins four phrases, matched with whitespace collapsed: "or a code
  comment is missing or wrong", "not a request to lengthen a comment
  that is already correct", "lengthened by appending history" and
  "is a **consider** item in category `style`". Four mutants on a copy
  of the tree, each deleting one phrase, all failed the test; the
  management session reproduced one. `actions` suite: 1081 tests OK.
  Landed for review as `shakenfist/actions#291`.
- The operator chose to have this session push both branches and
  open both pull requests once the definition of done passed. The
  `llm-setup` commit is pushed when this repository's pull request
  merges.

**Risks.**

- *A wording mistake reaches every repository's next review.*
  Nothing in `actions` CI runs the pull request's version of the
  reviewer. Mitigation: decision 3's test; the operator reads the
  prompt diff in the `actions` pull request before merging; and the
  management session reads the first automated review posted after
  the merge.
- *The reviewer stops asking for comments that are genuinely
  missing.* Mitigation: the definition keeps "missing or wrong";
  only lengthening a correct comment is excluded.
- *The append rule adds noise.* It is a `consider`, which
  `respond-to-review` already treats as optional, and it fires only
  on a comment the pull request lengthened by appending.
- *The two pull requests merge out of order.* Mitigation: decision
  4, stated in both pull request descriptions.

**Definition of done.**

- `actions` main carries both prompt changes: `git show
  origin/main:review-pr-with-claude/review-pr-with-claude.sh | grep -n
  'lengthen'` finds the `document` definition and the append rule.
- `python3 -m unittest tests.test_review_pr_with_claude` passes on
  `actions` main, and the mutation results for decision 3's
  assertions are recorded in this section.
- `review-schema.json:46` no longer says "document=add docs".
- `grep -c 'auto-filed' ~/src/private/llm-setup/dot-claude/skills/respond-to-review/SKILL.md`
  is 0 on `llm-setup` `main` on GitLab.
- `docs/automated-pr-review.md`'s `document` row says the same thing
  as the prompt's definition, with the same exclusion.
- The first automated review posted on any pull request after the
  `actions` merge is a review, not a schema-validation failure.
- The `Merged` cell records all three landings.

### Phase 3: the comment ratchet

Effort: high to plan and execute -- this script is the subject of a
criterion specified for 23 repositories, compared byte for byte, and
deployed in 20 of them. Planned 2026-12-06 on branch
`comment-discipline-phase-03-comment-ratchet`.

**What the survey found** (2026-12-06, against main at ce15c3f; fleet
copies read from each default branch with `gh api`). The false claims
below are corrected in place in this section and in *Situation*, and
flagged in phases 4 and 5 for their own planning; a later step need
not redo that.

- **The script is deployed in 20 repositories, not three.** Of the
  23 the criterion covers, only client-python-k3s, divergulent and
  kerbside-patches lack `tools/source-size-ratchet.py`. `actions`
  adopted it on 2026-11-30 (shakenfist/actions#277, closing #276),
  with a length baseline and a hook (`.pre-commit-config.yaml:142`
  there). The plan's "three" came from `docs/audits/compliance.md`,
  generated 2026-11-29, ahead of the size ratchet's rollout.
- **Most copies already differ from the template.** 2884c7b ("End an
  empty size baseline with one newline", 2026-12-06) changed the
  template and this repository's copy. Four copies match it --
  development, client-python-ova, sfui and visual-digest-rust -- and
  the other 16 hold 756c82e's bytes. The old expectation, "instar and
  ryll newly fail", was wrong both ways: they fail already, and three
  other repositories would newly fail. Decision 1 replaces it.
- Everything else here holds at ce15c3f. In
  `templates/source-size-ratchet/source-size-ratchet.py`:
  `SOURCE_EXTENSIONS` (line 98) is exactly the list 3a maps, with
  `.css` the one entry lacking a line comment; `ToolError` (140),
  `shown()` (144), the 1 MiB chunked `count_lines()` (171-185),
  `is_regular()` (187), the extension test ahead of the excludes in
  `measure()` (269) and its line-break guard (293-294),
  `write_baseline()`'s temporary file and `os.replace` (320-352), the
  length-failure message (399), and `--init` and `--update` as
  `store_const` members of one group (473-480). `--report` does not
  exist yet. The argparse claim holds on Python 3.13.5. The README
  sections the steps name exist as named (`README.md:35-193` there),
  as do the hook prose (`pre-commit-hook.yaml`;
  `.pre-commit-config.yaml:247-259`), `AGENTS.md:78-82`,
  `ARCHITECTURE.md:26-28`, `README.md:96-98` and the review-scope
  entry with its reasoning (`.vscode/review-scope.toml:78-89, 111`).
  `test_script_matches_the_template`
  (`scripts/tests/test_source_size_ratchet.py:672`) runs under the
  `audit-package-tests` hook. `tools/comment-block-baseline`,
  `tools/comment-block-exclude` and `tools/source-size-exclude` do
  not exist, and nothing of this phase has shipped.

**Decisions taken in planning.** These settle what the phase's own
design, below, left to the implementer or got wrong.

1. **The newly-failing count comes from GitHub, as phase 1's did.**
   The snapshot recipe still runs for the mechanism, with the limits
   phase 1 recorded: it reads local checkouts that lag their remotes,
   skips `-wt-` trees, and its development row is never this branch.
   Its expected diff: a repository whose local copy matches the
   template at `before` flips to non-compliant on
   `source-size-ratchet` with a bytes reason, and nothing else
   changes in any repository or criterion. The number recorded is the
   adopters, less development, whose default-branch copy matches
   main's template on the day of merge -- three at planning:

   ```
   T=$(git show origin/main:templates/source-size-ratchet/source-size-ratchet.py | sha256sum | cut -d' ' -f1)
   for r in $(yq -r '.jobs.audit.strategy.matrix.repo[]' .github/workflows/consistency-audit.yml); do
     gh api "repos/shakenfist/$r/contents/tools/source-size-ratchet.py" --jq .content 2>/dev/null |
       base64 -d 2>/dev/null | sha256sum | grep -q "$T" && echo "$r"
   done
   ```
2. **This phase neither holds nor chases the 2884c7b drift.** Those
   16 copies are the size ratchet's own resync, filed by the audit
   and worked with `template-resync` whenever it is. A resync after
   3a merges carries both changes at once, so phase 3 first is the
   cheaper order; but holding a fleet resync for a phase that can
   stop at 3b's gate would leave 16 repositories non-compliant for an
   unknown time, so it is not held.
3. **Each file is read once.** The hook runs on every commit in 20
   repositories, and the comment pass covers more extensions than the
   length pass. A file in both scopes is measured in one chunked
   read that yields its line count and its comment blocks together,
   not by a second walk. Decision 5's time bar holds 3a to it.
4. **The comment pass's tests go in a new
   `scripts/tests/test_comment_block_ratchet.py`.** The list below is
   about thirty cases on top of a 680-line module; if they fit under
   1,500 today, the next change to either pass crosses it. The new
   module imports the existing one's repository-building helpers
   rather than copying them; the byte comparison stays where it is.
5. **3b's gate has numbers.** Friction is too high, and 3c waits for
   the operator, if in any one of the three repositories more than 2
   of the last 20 merged pull requests would have needed a
   comment-baseline edit. Time is too high if a full run of the new
   script in shakenfist/shakenfist, the largest repository the
   criterion covers, takes more than twice the old script's time and
   more than a second longer (median of three warm runs each). Within
   both bars 3c proceeds, and the numbers go in the pull request for
   the operator to accept at merge.
6. **3a runs in the phase worktree, not one of its own.** The steps
   run in sequence, 3b reads 3a's script where it was written, and
   3c commits on the same branch, so an agent worktree adds a merge
   and nothing else.

The decision most open to argument is 5. One in ten pull requests
needing a reasoned baseline edit is a guess at what a contributor
will tolerate before the ratchet reads as noise, made before the
numbers exist; 3b may show that the honest bar is a different one.


The six design decisions that follow were settled when the plan was
written rather than left to a sub-agent, because each of them is a
way the step could quietly change what the fleet is held to.

**Comment detection is line-based, and its limits are stated rather
than engineered away.** A line is a comment line when, after leading
whitespace, it begins with its file's marker -- `#`, or `//` but not
`///` or `//!` -- except that a first line beginning `#!` is a
shebang. The file is read in binary in the bounded chunks
`count_lines()` uses, lines split out of each chunk and an over-long
line kept only to its first bytes, which are all the marker match
needs; the marker is matched as bytes, never decoded. So an
undecodable byte cannot raise and a vendored single-line bundle
cannot cost memory where `count_lines()` would not. Nothing else is parsed: no heredoc
tracking, no YAML scalar indentation, no string awareness. The README
already declined "a lexer per language" for the length ratchet, and a
per-family scanner in a byte-identical script is a bug surface every
adopter carries. What follows, by construction:

* Right without effort: a marker anywhere but the start of a line --
  in a string literal, a URL, after code -- never makes a comment
  line, because only full-line comments count; a line with a
  trailing comment is code and ends a block.
* Counted though not a comment: a line beginning with the marker
  inside a heredoc body, a YAML block scalar or a multi-line string.
  In a workflow's `run: |` scalar those lines are shell comments and
  counting them is right; a heredoc that writes a configuration file
  is the case that is wrong.
* Not counted though a comment: `/* */` blocks, docstrings, doc
  comments (*Open questions* 3), and `;` comments in `.cfg`, where
  only `#` is recognised.

A false positive is stable rather than a surprise: the baseline is
written by the same detector, so the block is already in its entry
and surfaces only when someone lengthens it past that. The remedy is
a reasoned baseline edit, as for a real comment, or for a file that
is mostly generated text an entry in `tools/comment-block-exclude`.
The tests pin this behaviour, false positives included, so changing
the detector later is a visible change to what the fleet is held to.

**The extension list is separate from `SOURCE_EXTENSIONS`.** The
`source-size-ratchet` criterion reads the tool's own list to decide
whether it applies at all: `source_extensions()` parses
`SOURCE_EXTENSIONS` out of the template with `ast` and `applies()`
skips "a repository with no tracked source to measure" using it
(`scripts/audit/checks/source_size.py`, and
`docs/audits/source-size-ratchet.md` documents it). Widening
`SOURCE_EXTENSIONS` to reach `.yml`, `.toml` and the rest would make
`images` and `private-ci` -- currently N/A -- applicable and
immediately non-compliant, filing consistency issues in two
repositories deliberately outside this criterion's reach. The
consequence is accepted: `images` and `private-ci`, mostly workflows
and configuration -- the worst class in *Situation* -- get no comment
ratchet at all (*Future work*). So the comment pass gets its own
module-level marker map (`COMMENT_MARKERS`),
`SOURCE_EXTENSIONS` is untouched, and `applies()` does not move. The
same short-circuit is why the comment pass gets its own exclude file,
`tools/comment-block-exclude`: `measure()` tests the extension before
applying `tools/source-size-exclude`, so sharing one file would change
which of its patterns count as used and silence existing
unused-pattern notes. Everything else in `measure()`'s walk applies to
the comment pass unchanged: `BUILTIN_EXCLUDES` and the skip of tracked
paths that are not regular files. A missing exclude file is an empty
one, as now. Note the asymmetry the README already records for review
scope: a baseline is machine-written and wants an `exclude` entry,
while an exclude file is hand-written reasoning and wants an `include`
one.

**Extensionless files are out of scope.** The script decides what is
source by extension and nothing else, and both the module docstring
and the README record why: "neither is a file with no extension, such
as a script known only by its shebang: telling those from data would
mean reading every tracked file". Shebang detection would reverse a
documented decision for a cost the gain does not justify, so the
comment pass has the same blind spot and the README says so. (A
shebang *line inside* an in-scope file is a different thing, and is a
detection case the tests must cover: `#!/bin/bash` must not open a
comment block.)

**The baseline modes.** The script has `--update` and `--init`, not
`--update-baseline`, and the two are not interchangeable: `--update`
"never raises an entry or adds a file", so it cannot write a baseline
from scratch, and `--init` writes from scratch, which the README
restricts to adoption because "run it later and it silently accepts
whatever has grown since, which is the drift the tool exists to stop".
Neither mode can do the operation phase 5 needs -- an existing adopter
resyncing the new script must initialise the *comment* baseline while
leaving the *length* baseline alone. So `--init` gains an optional
argument naming which baselines to write: `--init` (both, for a new
adopter, and its explicit spelling `--init both`), `--init comments`,
`--init length`, and any other value a usage error (exit 2) that
writes nothing. `--update` tightens
whichever baselines are loose, independently, and still never raises
an entry in either.

**An absent comment baseline means not yet adopted, not empty.** The
length ratchet treats a missing baseline as an empty one and that
stays: few files exceed 1,500 lines, and three repositories already
depend on it. For comments almost every repository has oversize
blocks, so failing closed would make a resync that copies the script
and stops block every commit. So when `tools/comment-block-baseline`
does not exist at all, the comment pass prints a note -- how many
oversize blocks there are and that `--init comments` turns
enforcement on -- and exits 0 for that half; once the file exists,
even header-only, it is enforced: a file with an oversize block and
no entry fails, as for the length baseline, and a file with neither
passes.
`--init comments` is therefore the one switch, which is why the
resync's follow-on edit runs it (step 5b). Because the hook's note
is invisible on a passing commit, the unenforced state is made an
audit finding instead (step 5a).

**The length ratchet's "do not delete comments" message has to be
reconciled.** The script prints "Shrinking by deleting comments is not
a fix: rationale is worth more than the line count" on every length
failure, and the README says the same at more length ("Comments count.
A comment-blind count would need a lexer per language, and the
baseline already removes the pressure to delete rationale to get under
the line"). Without an edit, one tool says both "do not shorten
comments to pass me" and "shorten comments to pass me". The
distinction to write down, in both places: the length ratchet forbids
deleting a reason in order to pass it, while the comment ratchet is
passed by *rewriting* a block to the `comment-proportion` rule and
moving measurements to `docs/` with a pointer -- never by deleting
rationale to make a number.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Extend `templates/source-size-ratchet/source-size-ratchet.py` (read all of it and its README first) with a comment-block ratchet beside the length ratchet, using the definitions in *Open questions* 2 and the six decisions above. Detection is the line rule of the first decision and nothing more: no heredoc, scalar or string tracking. Markers in a new `COMMENT_MARKERS` map keyed by extension, leaving `SOURCE_EXTENSIONS` exactly as it is: `#` for `.sh .bash .py .yml .yaml .toml .cfg`; `//` for `.rs .go .ts .tsx .mts .cts .js .jsx .mjs .cjs .c .h .cc .cpp .cxx .hh .hpp`, excluding lines beginning `///` or `//!` -- every `SOURCE_EXTENSIONS` entry but `.css`, which has no line comment, so the lookup is defaulted and a file whose extension has no marker is skipped by the comment pass rather than raising. Read in chunks as the first decision says, never a line at a time, and measure a file in both scopes in one read (planning decision 3). Files with no extension are out of scope, `Dockerfile` included (*Future work*). A block's length counts comment lines only; oversize is 16 or more. Baseline `tools/comment-block-baseline`, one `<total> <longest> <path>` per file sorted by path under a header of its own, written by the existing temporary-file-and-rename writer and `is_regular()` guard generalised over the destination rather than copied. Exclude `tools/comment-block-exclude`, the format of `tools/source-size-exclude`. A missing exclude file is an empty one, a missing length baseline stays an empty one, and a missing comment baseline is the not-adopted state of the decision on an absent comment baseline: a note and exit 0 for that half. In an existing comment baseline, a file with an oversize block and no entry fails, either number above its entry fails, and shrinkage passes and is noted. Mirror the length pass's line-break guard in `measure()`: a file with an oversize block whose path holds `\n` or `\r` is a `ToolError` naming `tools/comment-block-exclude`. `--init` takes an optional `comments`/`length` argument, which a `store_const` member of the mode group cannot: make it `nargs='?'` with `const='both'` and `choices=('both', 'comments', 'length')` -- `const` must be one of the `choices`, because argparse checks a bare `--init`'s const against them and with `choices=('comments', 'length')` rejects it as an invalid choice (checked on Python 3.13) -- on `dest='init'` with `default=None`, while `--update` and `--report` stay `store_const` on `dest='mode'` in the same mutually exclusive group, and the mode is `'init'` when `args.init` is not `None`, else `args.mode` or `'check'`; argparse's usage error is already exit 2; `--update` tightens each number of each baseline independently and never raises one. Add a `--report` mode, needing no baseline, listing every oversize block as `path:line length`, longest first, for step 3b and the skill in phase 4; it exits 0 whenever it produced a listing, oversize blocks or not, and 2 only on tool failure, since 3b loops it and the skill reads it for discovery -- say so in the module docstring's modes and the argparse epilog; every path through `shown()`, the invariant the rest of the script keeps for paths that reach a CI log. Describe the comment pass, its detector's limits and the absent-baseline rule in the module docstring. Reword the length-failure message and its README passages per the decision on the length-failure message. The comment-pass failure message names its remedy -- rewrite the block to the `comment-proportion` rule, measurements to `docs/` -- and says that two blocks may have merged because the code between them moved, since that fails a commit adding no comment line. Keep it stdlib-only, single-quoted, wrapped at 120. The comment pass's tests go in a new `scripts/tests/test_comment_block_ratchet.py`, importing the existing module's helpers rather than copying them (planning decision 4). Copy the script to this repository's `tools/source-size-ratchet.py` in the same commit: `test_script_matches_the_template` in that file compares the two byte for byte under `pre-commit run --all-files`, so a template-only commit is red. With no comment baseline yet, the copy's hook passes on the absent-baseline rule, so nothing is enforced before 3b. |
| 3b | high | opus | none | Measure before anything enforces or merges, with the 3a script run from its worktree as `python3 -I /abs/path/source-size-ratchet.py --report` -- `-I` as the hook runs it, since historical checkouts are the content that flag guards against -- and nothing committed in any repository. (1) Run `--report` over `actions` main and record the three areas of *Situation*'s table under the final block definition, beside the table, so the table and the ratchet count the same thing. (2) Friction: for `actions`, this repository and `ryll`, take the last 20 merged pull requests and run `--report` at each one's first parent and merge commit, in a scratch `git worktree` per commit removed afterwards; count those that would have needed a comment-baseline edit -- a new oversize file, or a file whose total or longest rose. Record the counts here, with the wall-clock time of a full run of the old and new scripts in the largest repository the criterion covers. The threshold of 15 is confirmed or revisited on these numbers. If either number is over planning decision 5's bars, stop before 3c, with 3a unmerged, and put the numbers to the operator; a revision changes the design rather than the documentation: the grace shape to consider is failing only on growth of a file already in the baseline, and reporting rather than failing a file's first oversize block. |
| 3c | medium | sonnet | none | With the copy 3a committed in `tools/`, generate `tools/comment-block-baseline` with `--init comments`, and run `pre-commit run --all-files`. Add `tools/comment-block-baseline` to `.vscode/review-scope.toml`'s `exclude` list, with the same reasoning the `tools/source-size-baseline` entry carries (the tool rewrites the whole file, a mark on a column of numbers attests to nothing, and because it has no extension no `include` pattern matches it, so left alone `review-scope-completeness` reports it as an orphan). Update `templates/source-size-ratchet/README.md`: files table; a *Comment blocks* section stating the metric (total and longest), the detector and its stated limits, and the absent-baseline rule, and pointing at `comment-proportion` as the policy half, as it already does for `source-file-size`; *What it counts*, whose *Source only* bullet must say the comment pass is extension-driven too and names its own marker map; the two passages about deleting comments -- the *Lines as `wc -l` counts them* bullet and the last line of *Growing a baselined file* -- per the decision on the length-failure message above; *Repository-local exclusions*, for the second exclude file -- a generated tree needs its pattern in both files, and `--report` is how to find one in the comment pass's wider extensions before `--init comments`; and *Adopting it* step 4 (the `--init` argument) and step 5 (both baselines get a review-scope `exclude` entry and an exclude file gets an `include` one, so every later adopter gets it). Rewrite, per v2 rather than by appending, the hook prose that names one baseline and one exclude file as the inputs that change the verdict: the comments in `templates/source-size-ratchet/pre-commit-hook.yaml`, which every adopter copies, and this repository's copy of that prose above the `source-size-ratchet` hook in `.pre-commit-config.yaml`. Add one clause to the root `README.md` bullet for `templates/source-size-ratchet/` naming the comment-block ratchet; one to `AGENTS.md`'s description of the hook -- it now also fails a commit that grows a file's oversize comment blocks past its entry in `tools/comment-block-baseline`; and one to `ARCHITECTURE.md`'s `tools/` bullet naming the second baseline. `llm-doc-structure` measures `AGENTS.md` and `ARCHITECTURE.md`, and `readme-discipline` the README. Record the generated baseline's entry count in this section. |

**3a does not merge until 3b's numbers are accepted.** Merging the
template is what makes every adopter's copy drift, so a design
change 3b asks for after that is a second template change and a
second drift cycle. 3a stays on its branch while 3b runs against
it, 3c is committed on the same branch, and phase 3 lands as one
pull request.

Phase 3 is the change that makes every adopter's copy drift from the
template, so it carries the blast-radius measurement in planning
decision 1's form: the `tools/audit-snapshot.sh` recipe for the
mechanism, `before` ahead of 3a and `after` once 3c is done and before
the merge, and the newly-failing count from GitHub on the day of
merge -- three at planning (client-python-ova, sfui and
visual-digest-rust), with the other 16 adopters already failing on
2884c7b. The length half of the diff should be empty. Record the
count here. Those issues are worked after phase 4, per the ordering
above.

Phases 1, 3 and 5 stale review marks here as the pilot does in
`actions`: the shared block and its embedded copies, both copies of
the script, the template README and hook prose,
`.pre-commit-config.yaml`, `AGENTS.md`, `ARCHITECTURE.md`,
`README.md`, `scripts/audit/checks/source_size.py` and the
`docs/audits/` pages. They add to this repository's `review-coverage`
finding (shakenfist/development#449, open at the time of writing) and
go on the re-review list phase 4 hands over. The template script
comes first on it: every adopter's mark for its copy is imported
from its review here, so until it has one every
resync carries an unreviewed copy.

**The test list for 3a**, in
`scripts/tests/test_comment_block_ratchet.py`. The detection cases come
first because they are the ones most likely to be wrong, and leaving
them to phase 6 would mean the script reaches its adopters -- and
through the byte-identical criterion the fleet -- untested. They pin
the line rule's behaviour, its known false positives included, so a
later change to the detector shows up as a changed test.

* Detection: a first-line shebang does not open a block, and `#!` on a
  later line is a comment; `#` or `//` after code, inside a string
  literal on a code line (Python, Rust, Go, TypeScript) and inside a
  URL is not a comment line; a line beginning `#` in a YAML block
  scalar, a shell heredoc body and a Python triple-quoted string *is*
  counted -- the documented false positives; a file holding an
  undecodable byte is measured, not a failure; `///` and `//!`
  excluded; blank lines neither splitting a block nor counting towards
  it; a code line splitting one; a file of only comments and blank
  lines as one block; CRLF line endings, which `read_baseline()`
  already handles explicitly.
* Threshold: a 15-line block is not oversize and a 16-line block is.
* Verdicts: pass; the total past its entry; the longest past its
  entry while the total falls; a new oversize file; shrink noted
  rather than failed; an absent comment baseline passing with a note
  that names `--init comments`; in an existing comment baseline, a
  file with an oversize block and no entry failing, and one with
  neither passing.
* The two baselines are independent in both directions -- initialising
  or tightening one must not rewrite the other -- and `--init
  comments` works on a repository that already has a length baseline;
  a bare `--init` writes both and exits 0; `--init` with any other
  value exits 2 and writes nothing.
* Merging and splitting: two oversize blocks with one code line
  between them, that line deleted and no comment line changed, fail
  on the longest; a 16-line block split into two 8-line blocks around
  a code line passes, and `--update` drops the file's entry.
* `BUILTIN_EXCLUDES` and a tracked path that is not a regular file are
  skipped by the comment pass as by the length pass.
* A file whose oversize blocks all fall under the threshold leaves the
  comment baseline on `--update`, and re-adding a block then fails.
* A path with a line break and an oversize block is a tool failure
  naming `tools/comment-block-exclude`, beside the length pass's test.
* An unused `tools/comment-block-exclude` pattern is noted separately
  from an unused `tools/source-size-exclude` one.
* A malformed `tools/comment-block-baseline` line is a tool failure
  naming the file, the line number and the expected `<total>
  <longest> <path>`, and so is a path listed twice, as for the length
  baseline; a comment baseline holding only its header is enforced,
  not treated as absent.
* `--report` output format, with nothing oversize, with no comment
  baseline, and path escaping through `shown()`; it exits 0 with
  oversize blocks present.
* Every `SOURCE_EXTENSIONS` entry but `.css` has a `COMMENT_MARKERS`
  entry, so widening the length pass cannot leave a language outside
  the comment pass unnoticed; and a tracked `.css` file with
  comment-shaped content is measured by the length pass, skipped by
  the comment pass, and exits 0.
* A file of one enormous line in an in-scope extension is measured
  without being held in memory whole.
* With no comment baseline, `--update` and `--init length` both leave
  it absent.
* End to end: the hook in a repository where the comment baseline is
  absent, which is the state a template resync leaves behind, passes
  and prints the note.

**Execution notes** (2026-12-07, AEDT).

- The `before` snapshot was taken ahead of 3a, over the 20 local
  clones `tools/audit-snapshot.sh` found.
- 3a's review moved the comment-failure remedy's history to the
  commit message rather than `docs/`, and made the bounded-memory test
  skip where the interpreter cannot start under its address-space cap.
- **3b was over decision 5's friction bar and within its time bar.**
  Over each repository's last 20 merged pull requests, a
  comment-baseline edit would have been needed in 7 in `actions`
  (#266-#293), 1 here (#493-#520) and 9 in `ryll` (#831-#877). In
  `actions` those are existing blocks growing -- `canary.yml` from
  83 to 110 lines in total, `smoke-cluster.yml` from 194 to 239,
  `export-repo-config.yml` from 19 to 68 -- the growth this plan
  exists to stop. In `ryll` five of the nine are a new file's first
  block of 16 to 22 lines. Neither revision moves `actions` under the
  bar: failing only files already in the baseline leaves `actions`
  at 7 and `ryll` at 4, and a threshold of 40 still leaves `actions`
  at 5. Time, at
  shakenfist develop 94ca603 (853 in-scope files, the largest the
  criterion covers): median 0.099 s against 0.048 s, over twice the
  old but 0.05 s longer, inside the bar.
- **The operator accepted the friction and kept the design.** The
  pull requests measured were written with no rule in force, and the
  bar was the guess decision 5 named as most open to argument. The
  threshold stays at 15 and 3c runs unchanged.
- 3c's `--init comments` wrote 52 entries to
  `tools/comment-block-baseline`; `--report` listed nothing generated
  or vendored, so there is no `tools/comment-block-exclude`.
- **Newly failing on merge: three**, client-python-ova, sfui and
  visual-digest-rust, by decision 1's loop on 2026-12-07; the other 16
  adopters already differ on 2884c7b, and nothing reached the
  template on main after ce15c3f. The snapshot diff (`before` ahead
  of 3a, `after` after 3c) is empty: no local checkout held
  ce15c3f's copy, so none could flip, and nothing else changed in any
  repository or criterion.

**Risks.**

- *The blast radius is fleet-wide.* The merge makes every adopter's
  copy drift, and each resync puts a new detector on every commit in
  that repository. Mitigation: decision 1's count is taken on the day
  of merge and stated in the pull request; the absent-baseline rule
  means a resync that copies the script and stops passes with a note;
  phase 4 runs the script in `actions` before phase 5 resyncs anyone
  else.
- *Another change reaches the template while this branch is open.*
  2884c7b landed the day this was planned, and the size ratchet's
  rollout is live. Mitigation: before each push the management
  session runs `git log --oneline ce15c3f..origin/main --
  templates/source-size-ratchet tools/source-size-ratchet.py` and
  rebases 3a over anything it lists, re-running the byte test.
- *A detector bug reaches the fleet.* Mitigation: the test list pins
  detection first, false positives included, and 3b runs the script
  over 60 pull requests of real history in three repositories before
  anything merges.
- *3b stops the phase.* Then 3a stays unmerged, as the gate above
  says, and the stop costs this branch rather than a fleet drift.

**Definition of done.**

- `cmp templates/source-size-ratchet/source-size-ratchet.py
  tools/source-size-ratchet.py` is silent.
- `source_extensions()` in `scripts/audit/checks/source_size.py`
  returns the same set for the branch's template as for ce15c3f's.
- `python3 -m unittest discover -s scripts/tests -t scripts` passes,
  and the pull request description lists each bullet of the test
  list against the tests that cover it.
- `tools/comment-block-baseline` exists, its entry count is recorded
  here, and `pre-commit run --all-files` passes with it present.
- `python3 -I tools/source-size-ratchet.py --report` exits 0 here.
- 3b's numbers are recorded here against decision 5's bars, and
  decision 1's newly-failing count and the snapshot diff's outcome
  are recorded here.
- `grep -l comment-block templates/source-size-ratchet/README.md
  templates/source-size-ratchet/pre-commit-hook.yaml
  .pre-commit-config.yaml README.md AGENTS.md ARCHITECTURE.md
  .vscode/review-scope.toml` lists all seven files.

### Phase 4: `trim-comments` and the `actions` pilot

Effort: high to plan and execute. The skill's judgement is the part
of this plan that can do damage: a block cut from 63 lines to 5 can
lose the sentence that stopped someone "fixing" the code under it.
Planned 2026-12-07 on branch
`comment-discipline-phase-04-trim-comments`.

**What the survey found** (2026-12-07, against main at 19ec43f,
`actions` main at fb012e9 and `llm-setup` main at b906421). This
section is rewritten from it, and the claims it disproved are
corrected at their other sources too (*Situation*, *Out of scope*,
*Open questions* 2 and 4, phase 1's decision 5); a later step need
not redo that.

- **The `bind-smoke-cluster-runners` branch has merged**
  (shakenfist/actions#284, cadb0c1, 2026-12-02), so the must-keep
  list this section gave for `smoke-cluster.yml` described a comment
  that no longer exists. The block above `runs-on` (line 164, 63
  lines) now argues for binding: the `s-cloud`/`s-cluster` tokens,
  the topology expression and the `audit-ok: vm-runner-size` marker
  are gone, and it points at private-ci `docs/capacity-claims.md`
  *Binding a job to its runner* (line 873 there), not *Cloud-building
  jobs*. The measurements are still in it (lines 179-185), and none
  of them is in `docs/`. `actions`' `docs/consuming.md:139` holds
  *Runner sizes for jobs that build a cloud* and already describes
  the bound form. No pull request is open in `actions`.
- **`actions` already runs the length ratchet**, so its step is a
  resync, not an adoption. #277 adopted it on 2026-11-30 and closed
  #276. The hook is at `.pre-commit-config.yaml:142`, and `ci.yml:177`
  runs `pre-commit run --all-files`, so CI reaches it with no lane of
  its own. `tools/source-size-baseline` has one entry
  (`tests/test_workflow_references.py`); there is no exclude file and
  no comment baseline; `.vscode/review-scope.toml:66` excludes the
  length baseline. The copy holds 756c82e's bytes, differing from the
  template by 2884c7b and phase 3 alone.
- **There is no issue yet for the resync to close.** `PUSH-AUDIT.md:302`
  is still at `comment-proportion` v1, but the consistency audit last
  ran on 2026-11-29. It is scheduled for Sundays at 18:00 UTC, and
  its scheduled runs have started four to five hours late, so the
  push-audit issue phase 1 expected and the drifted-copy issue phase
  3 expected are both still to be filed, in `actions` and across the
  fleet.
- **`template-resync` would damage an adopter's configuration.** Its
  `parse_files` takes the first code span in each *Destination*
  cell, so on the ratchet's README it returns
  `('pre-commit-hook.yaml', '.pre-commit-config.yaml')` and
  `('ci-job.yaml', 'jobs:')` beside the script: `apply --apply` would
  overwrite the adopter's `.pre-commit-config.yaml` with the bare hook
  stanza and write a file named `jobs:` (reproduced while planning).
  It also refuses `shared-blocks` ("no Files table"), so it cannot
  re-embed `PUSH-AUDIT.md`. Its skill's description sends a
  drifted-copy issue to it, and the next audit files one in each of
  19 adopters.
- **`--report` lists a fourth area.** At fb012e9 it gives 138 blocks
  in 79 files: 30 in 12 workflows, 50 in 36 `tools/` files, 1 in an
  `action.yml`, and 57 in 30 other files -- mostly `ansible/`, plus
  `review-pr-with-claude/review-pr-with-claude.sh`, two tests and
  `.pre-commit-config.yaml`. The sweep's order named only the first
  three.
- The pilot's blocks: `smoke-cluster.yml` (825 lines) has 7, the
  longest 63; `tools/ci_headroom_collect.sh` (414) has one, its
  112-line header; `tools/mermaid-lint.sh` (782) has 10, the longest
  50. None of the three is in `tools/source-size-baseline`, so the
  pilot moves only the comment baseline.
- **The template copies in `actions` are not the ones this section
  named.** Five byte-identical copies hold oversize blocks:
  `tools/ci-prune-reviews.sh` (2), `tools/review-tracking.sh` (1) and
  `.github/workflows/prune-reviews.yml` (2) from `review-tracking`,
  which `review-tracking-templates` compares as bytes
  (`scripts/audit/checks/review.py:107-111`); and `pr-re-review.yml`
  (2) and `pr-retest.yml` (1) from `ci-review-automation`, which no
  criterion compares but `template-resync` does. No audit compares a
  caller stub or a mermaid wrapper as bytes: `mermaid_lint.py` checks
  structure, and only this repository's own test compares its copy.
  So trimming a copy files an issue for the ratchet and the
  `review-tracking` files only; elsewhere it is silent drift that the
  next resync reverts. The stop is still right, for that weaker
  reason. `actions`' `tools/mermaid-lint.sh` -- the checker itself --
  and `.github/workflows/mermaid-lint.yml` match no version of the
  template files at those paths.
- **The review-coverage issue is already open**: shakenfist/actions#275,
  since 2026-11-29. `REVIEWS.md` reads 184 of 190, the six being
  files #289-#293 changed, `review-pr-with-claude.sh` among them. The
  criterion files at five (`review.py:91,262`).
- **`llm-setup` puts deterministic work in a script.** Its
  `AGENTS.md` says parsing and bookkeeping belong in `bin/`, with a
  test, as `retire-plans` and `template-resync` have them. This
  section's skill step wrote `SKILL.md` alone, though the diff check
  and the template-copy stop are both deterministic.
- `actions#288` (82fc181, carrying 84c6179) is as stated, and the
  marks the pilot stales are recorded.

**Decisions.**

1. **`template-resync` is fixed first, in this phase.** A
   *Destination* cell that is not exactly one code span names a
   follow-on edit, not a file: the helper lists it as a manual step
   and never writes or compares it. Phase 5 is the fix's consumer,
   but the audit's next run hands 19 adopters a drifted-copy issue
   whose named remedy is this helper, and the damage -- an adopter's
   hook configuration replaced -- is done by whichever session gets
   there first. Teaching it the comment-baseline obligation stays in
   5b.
2. **`actions` is resynced by hand, in a pull request of its own.**
   The script, v2 re-embedded in `PUSH-AUDIT.md` between its markers
   as 1b did here, `--init comments`, the review-scope entry, and the
   prose that names one baseline: the hook stanza's comments,
   `AGENTS.md`'s *Source file size* convention and `docs/ci.md` *The
   source-size ratchet*. It closes whatever the audit has filed
   against `actions` by then; merged first, it leaves nothing to
   file. The pilot is a second pull request, cut after the resync
   merges, so the trims run under the enforced hook.
3. **The skill is `SKILL.md` plus `bin/trim-comments`, with tests.**
   The helper does what has one right answer: `targets` (the
   repository's `--report`, less refused paths, longest first);
   `classify <path>` (decision 4); and `check <path> [<docs page>]`,
   which fails on any line added or removed in the file's
   `git diff -U0` that is neither blank nor a comment line by the
   repository's own `COMMENT_MARKERS`, fails on any other changed path
   but the one `docs/` page named, and lists every identifier in a
   removed line that occurs in `AGENTS.md` or under `tests/`. It
   imports the markers from the repository's
   `tools/source-size-ratchet.py`, so a repository still on a copy
   without them is told to resync first, and the line rule has one
   source. Sorting sentences into keep, lesson, history, measurement
   and restatement is the model's, in the skill.
4. **The template-copy stop is keyed on content history.** A path
   whose bytes equal any version, on this repository's main, of a
   template file whose destination is that path is a copy, and is
   refused. A path at a template destination that matches no version
   is unclassified, and is refused unless the operator names it with
   `--own`. Any other path proceeds. Destinations come from the
   templates' *Files* tables through `template-resync`'s parser,
   imported rather than copied. In `actions` that refuses the five
   copies and an adopter's stale wrapper alike, and this plan passes
   `--own` for five files there that match no version:
   `tools/mermaid-lint.sh` and `.github/workflows/mermaid-lint.yml`;
   `export-repo-config.yml` and `issue-link-check.yml`, the reusable
   workflows those templates' caller stubs call; and
   `codeql-analysis.yml`, written for this repository's two languages.
5. **The sweep covers all four areas**, in the order workflows,
   `tools/`, `*/action.yml`, `ansible/`, then the rest. The five
   copies are left, each with a sentence here; trimming one is a
   change to its template in this repository, which is *Future work*.
6. **Two pull requests land here.** This branch carries the plan and
   the records of 4a-4e, and merges once the pilot has merged and 4e
   is recorded. The sweep's records -- counts by area before and
   after, and every block left with its reason -- go in a second.

The decision most open to argument is 4's unclassified rule. It makes
the operator vouch for each of a repository's own files that sits at
a template's path, and `actions` is where that happens most. The
alternative, proceeding on anything that matches no version, would
trim an adopter's locally edited copy of a template file without a
word, which is the drift the stop exists to prevent.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | sonnet | none | In `~/src/private/llm-setup/bin/template-resync`, fix `parse_files` (line 160) per this section's decision 1: a *Destination* cell is a copy target only when, stripped, it is exactly one code span; any other row whose *File* cell holds a code span is a manual follow-on, returned separately with its cell text, printed by `status` and `apply` as a step to do by hand, and never written or compared. **Before editing**, run the current parser over every `templates/*/README.md` on development's `origin/main` and save the result under the scratch directory you are given; after, run it again and report the difference -- only prose destinations may move (today the ratchet's two; report any other). Add tests to `tests/test_template_resync.py`: the ratchet README's table yields one copy pair and two manual rows, and `apply --apply` against a fake adopter leaves its `.pre-commit-config.yaml` byte-identical and writes no `jobs:`. Mutation-check both on a copy of the helper, under `timeout`. Say what `apply` now leaves to the operator in one sentence of `dot-claude/skills/template-resync/SKILL.md`. Run `python3 -m unittest discover tests`. Commit on `llm-setup` `main`; the operator approved this edit by approving this plan. Do not push. Leave the untracked `dot-claude/skills/.trash/` alone. Commit subject: "Never write a prose template destination." |
| 4b | high | opus | none | Write the `trim-comments` skill in `~/src/private/llm-setup` -- `dot-claude/skills/trim-comments/SKILL.md`, `bin/trim-comments` (stdlib Python, executable) and `tests/test_trim_comments.py` -- shaped like `retire-plans` and `template-resync`; read both, and `AGENTS.md`, first. The helper is this section's decisions 3 and 4: `targets`, `classify` and `check`, each taking `--own <path>` (repeatable). It reads templates from development's freshly fetched `origin/main` as `template-resync` does, and imports `template-resync`'s *Files*-table parser as 4a left it. Tests: a copy refused at the current and at an old template version; an own file at a template path refused as unclassified and passed with `--own`; a file at no template path passed; `check` failing on one non-comment line among comment edits, on a second `docs/` page and on a path outside `docs/`, and passing on blank and comment lines alone; the identifier listing; a repository whose ratchet copy has no `COMMENT_MARKERS`. Mutation-check each guard on a copy, under `timeout`. The skill decides, so it keeps the session model (no `model:` line), and it is not forked: it may need to ask the operator for `--own`. It takes its targets from `targets`, or files as arguments. For each block, every sentence is a constraint or trap (keep), lesson-history (keep, written as the lesson: "do not X: Y happens"), plain history (drop: it is in `git log`), a measurement or design reasoning (move to the `docs/` page that owns the topic, leaving the conclusion and a pointer, in the same commit), or a restatement of the code (drop). It never splits a block with a code line to pass. Before cutting a sentence it reads the identifiers `check` lists, and keeps the sentence if a test, an assertion or `AGENTS.md` depends on it. A `#` line inside a heredoc, a YAML block scalar or a string is data that the ratchet's line rule counts as a comment and `check` cannot tell apart: the skill reads the context and never edits such a line. It runs `check`, then `--update` for both baselines, and makes one commit per file, naming the `docs/` page in the message; it reports which trimmed files carried a review mark, since each needs re-review. A refusal is reported, never skipped silently, with its remedy: change the template in shakenfist/development and resync. Inside a review session the skill runs before `stamp`, so the reviewer stamps the trimmed file. The description triggers on "trim/prune/shorten comments", "comments are too verbose" and the ratchet failing on comment blocks. Run `python3 -m unittest discover tests`. Commit on `llm-setup` `main`; do not push; leave `.trash/` alone. Commit subject: "Add the trim-comments skill." |
| 4c | medium | sonnet | worktree | In `shakenfist/actions`, in the worktree off `origin/main` the management session names; read `AGENTS.md` first -- a merge to main deploys to every repository. Resync by hand, never with `template-resync apply` (this section's survey and decision 2). Commit 1, "Resync the source size ratchet.": copy development `origin/main`'s `templates/source-size-ratchet/source-size-ratchet.py` byte for byte to `tools/source-size-ratchet.py`, keeping mode 100755. Commit 2, "Embed comment-proportion v2.": replace the v1 block in `PUSH-AUDIT.md` (line 302) between its markers with `templates/shared-blocks/comment-proportion.md`, byte for byte. Commit 3, "Baseline comment blocks.": run `python3 -I tools/source-size-ratchet.py --report` and confirm nothing it lists is generated or vendored -- if something is, write `tools/comment-block-exclude` with a `#` reason per pattern and give it an `include` entry in `.vscode/review-scope.toml`; run `--init comments`; add `tools/comment-block-baseline` to review-scope's `exclude` list with the reason the length baseline's entry carries; and rewrite, never append to, the prose that names one baseline -- the comments above the `source-size-ratchet` hook in `.pre-commit-config.yaml` (the template's `pre-commit-hook.yaml` prose is the model), one clause in `AGENTS.md`'s *Source file size* convention, and a paragraph in `docs/ci.md` *The source-size ratchet* pointing at development's template README for the mechanism. Do not hand-edit `REVIEWS.md` or anything else in `.vscode/`. Run `pre-commit run --all-files`, `python3 -m unittest discover -s tests -t .`, and development's `scripts/audit-check.py --repo-path <worktree> --repo-name actions`, which must report `push-audit` and `source-size-ratchet` compliant. Report the baseline's entry count. Never write a bot trigger phrase. |
| 4d | high | opus | worktree | After 4c's pull request merges, in a new `actions` worktree off `origin/main`, run `trim-comments` on `.github/workflows/smoke-cluster.yml`, `tools/ci_headroom_collect.sh` and `tools/mermaid-lint.sh` (with `--own tools/mermaid-lint.sh`: decision 4), one commit each. Re-read the block above `smoke-cluster.yml`'s `runs-on` (line 164 at fb012e9) and derive its must-keep list, then check it against this one, read at fb012e9, rather than copying it: an omitted size falls back to `xs`; the runner has no swap, so the conductor's swap-based upsize triggers cannot see the need (shakenfist/shakenfist#3696); `bound-s` is the `s` footprint, which covers the measured worst case, and one footprint serves all three topologies; the `bound-` prefix keeps an unbound job's labels from being a subset of the runner's; the `bind-` token keys on `concurrency_key` because `run_id` and `run_attempt` are the caller's, falls back to the topology, and must be lower case; a token collision degrades to a pool rather than stalling; the conductor's idle reap owns a runner nothing claims; the pointer to private-ci `docs/capacity-claims.md` *Binding a job to its runner*; and `tests/test_smoke_cluster_runner.py` pinning the invariants actionlint cannot read. What the tokens and the marker were, and that they are gone, is history. The figures (2.54-2.72 GB, ~1.85 GB of 1927 MB, ~110 MB, 2678-2714, 2618, 2714 and 2719 MB) and the recommender's downsize evidence move to `docs/consuming.md` under *Runner sizes for jobs that build a cloud*, in the same commit. Record each file's lines and oversize blocks before and after. `pre-commit run --all-files` and `python3 -m unittest discover -s tests -t .` pass after each commit. Report every place you overrode the skill's classification, with the sentence and the reason: 4e is built from that list. Never write a bot trigger phrase. |
| 4e | medium | opus | none | Revise `trim-comments` from 4d's overrides, and from any the management session made reviewing 4d: each is a rule the skill lacked. Add it to `SKILL.md`, or to the helper with a test where it is mechanical. Record the overrides and the revisions in this section. Run `python3 -m unittest discover tests`. Commit on `llm-setup` `main`; do not push. Commit subject: "Teach trim-comments the pilot's lessons." |
| 4f | high | opus | worktree | Once the operator has read the pilot (*Back brief*), sweep the rest of `actions` with the revised skill: every file `targets` lists, in decision 5's order, with `--own` for decision 4's four workflows; one sub-agent and about ten files per pull request, one commit per file ("Trim the comments in <file>."). Each pull request passes `pre-commit run --all-files` and the unit suite and tightens both baselines. They may be open together; a baseline conflict on rebase is resolved by taking main's baselines and re-running `--update`, never by hand. `review-pr-with-claude/review-pr-with-claude.sh` holds the reviewer's prompt in a heredoc: no `#` line inside it is a comment. Leave the five copies, and any block the skill keeps whole, with a sentence each for this section. The management session reads every diff, not the summary. Never write a bot trigger phrase. |

Landing: 4a, 4b and 4e are commits on `llm-setup` `main`, pushed to
GitLab when this branch merges. 4c and 4d are a pull request each in
`actions`, 4d cut after 4c merges, and 4f is as many as decision 5
needs. Here, decision 6's two pull requests. The `Merged` cell
records them all.

At the end of the phase the operator gets the re-review list:
#275's six files, every file 4d and 4f trim, and the files here that
phases 1 and 3 staled (phase 3's section names them). A
`review-coverage` issue in `actions` is an expected output, not a
regression, and its file list should be a subset of that one.

**Execution notes** (2026-12-07, AEDT).

- Back brief: the operator allowed this session to push and open the
  pull requests of 4c, 4d and 4f, and this branch's, as each step
  finishes; merging stays with the operator.
- 4a and 4c ran together, since they touch different repositories;
  4b ran after 4a, because it imports 4a's parser.
- **4a refined decision 1.** A destination is a copy target when it
  is one code span, optionally followed by a parenthetical gloss:
  `renovate`'s `` `renovate.json` (repo root) `` and
  `release-automation`'s like it are real targets, which the strict
  rule made errors. Across all 14 template READMEs only
  `source-size-ratchet`'s two prose rows moved (`llm-setup` d2f049b).
- 4c is shakenfist/actions#294. `--init comments` wrote 79 entries
  for 138 blocks, and `--report` listed nothing generated or
  vendored, so there is no `tools/comment-block-exclude`. The audit
  had still not run since 2026-11-29, so there was no issue for it to
  close. `audit-check.py` reports `push-audit` and
  `source-size-ratchet` compliant in it; `mermaid-lint-ci`,
  `cloud-runner-size`, `review-coverage` (#275) and
  `review-scope-completeness` (`tools/mermaid-lint-exclude`) fail on
  files it does not touch.
- 4b is `llm-setup` b686a5c: 24 tests, 26 mutants all killed. It
  refined the data rule: a workflow's `run:` scalar is a script, so
  its `#` lines are comments and may be trimmed, while a heredoc, a
  string or a data scalar is never edited; the literal rule would
  have put most workflow blocks off limits. Its `classify` run against
  `actions` matched the survey, and found three more unclassified
  workflows, each `actions`' own on reading it, which decision 4 now
  names.
- The plan's first pull request (#522) merged before the pilot did, so
  4d's and 4e's records are a pull request of their own. 4a's and 4b's
  `llm-setup` commits went to GitLab as merge request 29, not as a
  push to `main`.
- 4d is shakenfist/actions#295 (b232de4, 581924f, 8fdf1ab). The pilot
  agent committed each file as the skill's last step does, since the
  shared baselines cannot be split by path afterwards; the management
  session read all three diffs before the push and changed nothing.

  | File | Lines | Oversize blocks (count / total / longest) |
  |---|---|---|
  | `smoke-cluster.yml` | 825 → 684 | 7 / 239 / 63 → none |
  | `ci_headroom_collect.sh` | 414 → 317 | 1 / 112 / 112 → none |
  | `mermaid-lint.sh` | 782 → 651 | 10 / 284 / 50 → 4 / 79 / 23 |

  `--report` went from 138 blocks to 124. The must-keep list the pilot
  derived for the `runs-on` block matched this section's; the pull
  request maps each item to its line. Three comments were wrong, not
  only long, and were fixed. `mermaid-lint.sh`'s four remaining blocks
  sit inside its `awk` program and its container's `sh -c` script,
  which the skill as written put off limits.
- The pilot's overrides, each a rule the skill lacked, and what 4e
  (`llm-setup` dea32ae) made of it:
  - comments in a program embedded in a string or heredoc (`awk`,
    `sh -c`, `bash -s`) were left alone: now trimmable, data still
    never edited, the quoting must not change, and the file's own
    syntax check runs after the edit, since `check` cannot see a
    quoting change (`SKILL.md`);
  - a caller list and usage example the docs held were dropped as
    restatement: inventory now sits in that row (`SKILL.md`);
  - wrong comments were fixed: now the rule, named in the commit
    message (`SKILL.md`);
  - `test_ci_headroom_verdict` slices `smoke-cluster.yml` between two
    step names, which made comment text load-bearing where `check`
    could not see it: `check` now lists every test line naming the
    file, before any edit too (helper, with tests);
  - a fixture and a docstring naming what `mermaid-lint.sh` names were
    kept as dependents though nothing asserts them (`SKILL.md`);
  - no page owns `tools/`, so the collector's design went to the page
    of its output's consumer: now the rule (`SKILL.md`);
  - the ratchet's block rule, that only a code line ends a block, and
    that shorter blocks in a trimmed file are out of scope, were
    unstated (`SKILL.md`);
  - `check`'s identifier list was noisy: a token now counts only in a
    code span or with `_ . / -` inside it; hyphenated words stay,
    being indistinguishable from names like `bound-s` (helper, with
    tests);
  - the helper fetches development by default, moving that clone's
    remote refs: kept, and `SKILL.md` says `--ref` skips it.

  `$HOME/bin/trim-comments` was missing until `install.sh` was re-run;
  no change was needed. 928 tests pass; 6 mutants were killed.
- **4f ran as seven pull requests** in `actions`, one sub-agent each,
  every diff read by the management session before its push. Batches
  5 and 6 split `ansible/` and ran together in separate worktrees, so
  they agreed the text of the mesh-interface blocks that three
  playbooks carry identically. Every rebase conflict was in the
  baselines and was resolved by this section's rule.

  | Pull request | Files | Merged |
  |---|---|---|
  | shakenfist/actions#299 | 8 workflows, `pr-bot-trigger/action.yml`, `review-pr-with-claude.sh` | e1935f3 |
  | shakenfist/actions#300 | 11 in `tools/` | 87e6f0d |
  | shakenfist/actions#301 | 11 in `tools/`, `mermaid-lint.sh`'s last four blocks included | a17d2e1 |
  | shakenfist/actions#302 | 11 in `tools/` | c84dce3 |
  | shakenfist/actions#304 | 12 in `ansible/` | 7927fa7 |
  | shakenfist/actions#303 | 12 in `ansible/` | 4350243 |
  | shakenfist/actions#305 | `.vscode/review-scope.toml`, `.gitleaks.toml`, `.pre-commit-config.yaml` and two tests | ca0462d |

  Oversize blocks by area, as files / blocks / comment lines, from
  `--report` at the merge of 4c, of 4d and of the last sweep pull
  request:

  | Area | Before 4d (3c7079b) | After 4d (b4032e0) | After 4f (c84dce3) |
  |---|---|---|---|
  | Workflows | 9 / 25 / 694 | 8 / 18 / 455 | none |
  | `tools/` | 34 / 47 / 1453 | 33 / 40 / 1136 | none |
  | `*/action.yml` | 1 / 1 / 24 | 1 / 1 / 24 | none |
  | `ansible/` | 24 / 48 / 1322 | 24 / 48 / 1322 | 1 / 1 / 16 |
  | The rest | 6 / 9 / 195 | 6 / 9 / 195 | none |
  | The five copies | 5 / 8 / 207 | 5 / 8 / 207 | 5 / 8 / 207 |
  | Total | 79 / 138 / 3895 | 77 / 124 / 3132 | 6 / 9 / 223 |

- **What is left over fifteen lines, and why.**
  - `ansible/tasks/proxmox/network.yml:142`, 16 lines: comment lines
    inside the dnsmasq configuration a `copy: content:` task writes.
    They are data, so the skill does not edit them, and the file keeps
    its baseline entry.
  - `tools/ci-prune-reviews.sh` (39 and 31 lines),
    `tools/review-tracking.sh` (35) and
    `.github/workflows/prune-reviews.yml` (21 and 16) are copies of
    `templates/review-tracking/` at its current version, and
    `.github/workflows/pr-re-review.yml` (31 and 16) and
    `.github/workflows/pr-retest.yml` (18) of
    `templates/ci-review-automation/`. `classify` refuses each, since
    the next resync would revert a trim; trimming them is a change to
    those templates here (*Future work*).
- **Departures.**
  - `proxmox-publish-node.sh` moved its header's reasoning beside the
    steps it explains, lengthening two blocks that stay under the
    limit.
  - Batch 4 dropped two figures rather than moving them, since no
    `docs/` page covers the oVirt lane: the `seavgabios-bin` release
    numbers in `ovirt-enable-el9-spice.sh`, and the runtime of the
    per-package loop `ovirt-gather-artifacts.sh` replaced.
  - Two subjects read "Trim comments in" to fit fifty characters, and
    `ci-topology-slim-primary.yml` took a second commit to match the
    mesh text #303 settled.
  - Two management-session commits: a255cf9 repointed
    `proxmox-api-lib.sh` at the secrets section an earlier batch had
    moved, and abf1f38 corrected a sentence moved into `docs/ci.md`,
    whose comment had called the two `.j2` files Ansible templates
    that provision the CI clusters; they are the oVirt `engine-setup`
    answer files kerbside's functional tests render.
  - `review-pr-with-claude.sh`'s six heredocs are byte-identical before
    and after its trim, so its prompt was not touched.
- **Comments fixed because they were wrong:** `proxmox-substrate.yml`
  called its action the only one here a relative reference can test
  before merge, where `mermaid-lint` is a second;
  `ci_node_checks.sh` claimed to run through `run_remote`;
  `ci_headroom_launch.sh` said a value was never hard-coded;
  `proxmox-publish-node.sh`'s step list did not match its steps;
  `ansible-syntax-check.sh` said nothing else gates the playbooks;
  `install-collection.sh` placed `build-collection.py` wrongly;
  `ci-make-inventory.py`'s group list missed `etcd_master`;
  `ci-node-checks.yml` listed `ignore_unreachable` among settings it
  avoids, which its `all` play sets, and its invocation example was
  stale; `tasks/proxmox/install.yml` named only the Debian 13 install.
- **Wrong text found outside the trimmed comments**, fixed in
  shakenfist/actions#308:
  - `docs/ansible.md` *Linting* says nothing in the repository calls
    the playbook syntax checks, and `tests/test_ansible_syntax_check.py`
    calls itself the only gate;
  - `ARCHITECTURE.md` (around line 211) says `ci_node_checks.sh` runs
    through `run_remote`;
  - the galaxy paragraph in `docs/ansible.md` sits under *Waiting for
    capacity*;
  - `tests/test_workflow_references.py` and `docs/ci.md` say the scope
    file's header argues `.flake8` and `.gitignore` out of scope, where
    the reasons are comments on the exclude list.

  The sweep also flagged `docs/actions.md`'s `pr-bot-trigger` usage
  example as carrying a trigger phrase. It does not: the example's
  `trigger-phrase` has no `@shakenfist-bot` prefix, and only the
  prefixed phrase fires.
- **Definition of done**, checked on 2026-12-08 against `actions` main
  at bc5340d, development main at a735032 and `llm-setup` main at
  2afa5b6:
  - `template-resync status` lists one copied file, in sync, and two
    steps by hand; `llm-setup`'s 928 tests pass;
  - `classify` refuses `tools/ci-prune-reviews.sh` as a copy, and
    refuses `tools/mermaid-lint.sh` as unclassified without `--own` and
    passes it with;
  - `cmp` against the template script is silent; `audit-check.py`
    reports `push-audit` and `source-size-ratchet` compliant;
    `tools/comment-block-baseline` exists and is in review-scope's
    `exclude` list;
  - `grep -c 2714 docs/consuming.md` gives 2;
  - `--report` lists the five copies and `network.yml:142`, and
    nothing else;
  - `review-coverage` lists 83 files, every one changed by this
    phase in `actions` or already on shakenfist/actions#275, as
    expected above. The re-review list went to the operator.

**Risks.**

- *A trim removes a load-bearing sentence.* Mitigation: `check`'s
  identifier list; one commit per file; the management session
  reads every diff; the gate before 4f; the unit suite and pre-commit
  after each commit.
- *A trim edits data that looks like a comment* -- a `#` line in a
  heredoc or a block scalar, which the line rule counts and `check`
  passes. Mitigation: the skill's rule; 4f's brief names the one known
  case; the management session reads any such file's diff against
  its heredocs.
- *The resync's hook catches work in flight.* After 4c, any `actions`
  pull request that grows an oversize block fails its hook; 3b
  measured 7 of the last 20. Mitigation: 4c's pull request says so,
  and the remedy is the README's baseline entry with a reason.
- *The audit runs mid-phase.* It files push-audit and drifted-copy
  issues in `actions` and across the fleet. Mitigation: that is the
  plan's design; 4c closes `actions`' pair if they exist by then, and
  the rest are phase 5's. Until 4a lands, the operator does not run
  `template-resync apply` for `source-size-ratchet`.
- *The sweep's pull requests conflict on the baselines.* Mitigation:
  4f's rebase rule.

**Definition of done.**

- `$HOME/bin/template-resync status source-size-ratchet --repo
  shakenfist/actions` lists one copied file and two steps by hand,
  and `python3 -m unittest discover tests` passes in `llm-setup`.
- `bin/trim-comments`, its test and `trim-comments/SKILL.md` are on
  `llm-setup` `main` on GitLab, their shas in the `Merged` cell.
- In an `actions` checkout, `trim-comments classify
  tools/ci-prune-reviews.sh` refuses it as a copy, and `classify
  tools/mermaid-lint.sh` refuses it as unclassified without `--own`
  and passes it with.
- On `actions` main: `cmp` against development main's template script
  is silent; `audit-check.py --repo-path <actions> --repo-name
  actions` reports `push-audit` and `source-size-ratchet` compliant;
  `tools/comment-block-baseline` exists and is in review-scope's
  `exclude` list.
- 4d's pull request lists each must-keep item against its line in
  the trimmed block, and `grep -c 2714 docs/consuming.md` in `actions`
  is at least 1.
- Oversize counts before and after are recorded here by the four
  areas, and 4e's overrides and revisions are recorded here.
- `python3 -I tools/source-size-ratchet.py --report` on `actions`
  main lists blocks only in the five copies and in files with a
  sentence here saying why.
- The re-review list is handed to the operator.

**Back brief.** Two gates. Before 4c, whether this session may open
`actions`' pull requests itself. Before 4f, the operator reads the
pilot's three diffs and 4e's revisions: seventy files trimmed by a
skill with a wrong rule is this phase's expensive mistake, and three
is the cheap one.

### Phase 5: fleet rollout through the audit

**To be superseded by [PLAN-size-audit.md](/components/development/plans/PLAN-size-audit/)**
(written 2026-12-08). That plan removes the per-pull-request
ratchet, comment pass included, from every repository and measures
comment blocks in the weekly audit instead, filing one issue per file
with a block over 15 lines that is not on an accepted list. The resync
and `--init comments` this phase would drive are the work it
removes. Its phase 1 sets this phase to `Superseded`; phases 1 to 4
and phase 6 here are unaffected, except that the comment pass phase 3
added moves to `scripts/source-size.py` and stops gating commits.

Effort: medium to plan; high where it touches what the
`source-size-ratchet` criterion reports.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | high | opus | none | Update `docs/audits/source-size-ratchet.md` (*What we check*: the script also ratchets comment blocks and carries a second baseline and a second exclude file; the copy is still compared as bytes, so the template change makes every adopter's copy drift; and the comment baseline must exist) and `docs/consistency-audits.md` if it describes the criterion's scope. Reconcile `docs/audits/push-audit.md` *Why comment proportion is a judgment check*, deferred here from 1b: it says "comment volume has no honest mechanical threshold" and that what can be mechanised is "a report-only grep"; keep the judgment framing for proportion, say that where a repository runs the `source-size-ratchet` hook a block's growth past its per-file baseline is ratcheted mechanically, and replace the report-only-grep sentence with a pointer to `--report`. The check class gains one finding in `run()` of `scripts/audit/checks/source_size.py`, beside its three: where the copy matches the template, a missing `tools/comment-block-baseline` is non-compliant, with a reason naming `--init comments`, because the hook passes without one (phase 3's decision on an absent comment baseline) and nothing else would report it. Rewrite the `run()` docstring's sentence that no baseline is required to exist, keep it true for the length baseline, and add pass and fail cases to `scripts/tests/test_source_size_checks.py`. The issue title does not change, so the frozen tables do not. `applies()` should need no change, because phase 3 deliberately leaves `SOURCE_EXTENSIONS` alone -- **verify** rather than assume it: read `scripts/audit/checks/source_size.py`, confirm `source_extensions()` still parses, confirm `applies()` returns the same verdict for every repository, and confirm `images` and `private-ci` are still N/A. Say so in the pull request. If the extension list did move after all, the two newly applicable repositories are a decision for the operator, not a side effect to absorb. |
| 5b | medium | sonnet | none | Measure 5a's new finding alone, with the same snapshot recipe -- phase 3 already recorded the template drift, so this `before` includes it. Expected: no newly failing repository until the adopters are resynced, since the finding applies only where the copy matches the template. Then put the resync obligations in the template README so `template-resync` picks them up, and work every adopter but development and `actions` with it -- 18 at phase 3's planning: the resync commit runs `--report`, copies every still-applicable `tools/source-size-exclude` pattern and any generated tree `--report` finds into `tools/comment-block-exclude`, then runs `--init comments` to write `tools/comment-block-baseline` (without it the hook passes with a note and the 5a finding reports it); and any later resync whose template change lengthens a comment block -- in the script itself, in another byte-compared file, or in the `pre-commit-hook.yaml` prose -- raises that file's entry in the same commit, with the reason in the pull request, because `--update` never raises one. |

Definition of done: documentation merged; the comment-baseline
finding landed with its tests and `applies()` verified unchanged; the newly failing count recorded;
the first scheduled audit run after merge read, and its filed issues
counted against the prediction.

### Phase 6: push audit

Effort: medium to plan; high where it judges whether a trimmed comment
lost a constraint. Planned 2026-12-09 on branch
`comment-discipline-phase-06-push-audit`, to run before
[PLAN-size-audit.md](/components/development/plans/PLAN-size-audit/) phase 1 rather than after it.

**What the survey found** (2026-12-09, against development main at
7a94db0, `actions` main at 6cf3eca and `llm-setup` main at 2afa5b6).
This section's premises hold, with these refinements:

- **No earlier phase ran a push audit.** Phase 4's management session
  read every sweep diff, and shakenfist/actions#308 fixed the wrong
  text that reading found. That was a review of each trim as it was
  made, not a pass over what the phases did together.
- **Phase 4's `Merged` cell lacked two landings**, development#526
  (50d0aed, a merge on main) and shakenfist/actions#308 (70ea866).
  #526 wrote phase 4's sweep record but could not name its own merge,
  so this branch's first commit, phase 4's close-out, adds both, and
  the table below is the whole record.
- **`llm-setup` has no `PUSH-AUDIT.md`.** The floor checklist is the
  five numbered items of `plan-push-audit-phase` v5, embedded under
  *Execution* above. Two of its four landings are direct commits, so
  they are read as `<sha>^..<sha>`.
- **Phase 3's tests pin the false positives rather than exclude
  them.** `scripts/tests/test_comment_block_ratchet.py` has two shebang
  tests (lines 76 and 81) and one test,
  `test_marker_lines_inside_scalars_heredocs_and_strings_are_counted`
  (line 101), that measures a YAML block scalar, a shell heredoc and a
  Python string together as the documented false positives. That is
  what phase 3 decided. The 54 tests in the file pass on main.
- **What a criterion compares against a template in `actions`:**
  `tools/source-size-ratchet.py` (`scripts/audit/checks/source_size.py`),
  the three `review-tracking` files
  (`scripts/audit/checks/review.py:105-110`), and the wording of the
  shared blocks in `PUSH-AUDIT.md` (`push-audit`, through
  `validate_shared_blocks` at `scripts/audit/text/shared_blocks.py:161`).
  `AGENTS.md` is only required to name `PUSH-AUDIT.md`
  (`scripts/audit/checks/plans.py:1880-1889`), and `actions` has no
  `PLAN-TEMPLATE.md`, so `plan-template` is N/A there. No landing
  touched the `review-tracking` files. `mermaid-lint.sh`,
  `mermaid-lint.yml` and `codeql-analysis.yml` were trimmed and differ
  from their templates, but nothing compares them: the workflow is a
  caller stub (`scripts/tests/test_templates.py:39-40`), the wrapper is
  deliberately not required (`scripts/audit/checks/mermaid_lint.py:196`),
  and `scripts/audit/checks/github_config.py:247` asks only that
  `codeql-analysis.yml` exists.
- **`PLAN-size-audit.md` removes much of what phase 3 shipped.** Its
  1b deletes this repository's ratchet copy, both baselines and the
  hook; 2a moves the template script to `scripts/source-size.py`; 5b
  deletes `templates/source-size-ratchet/` and rewrites the
  `PUSH-AUDIT.md` passage that runs the ratchet; 6a removes the copy,
  hook and baselines from every adopter, `actions` included. Its 1d
  sets phase 5 here to `Superseded`.

The landings this phase audits, each a merge read against its first
parent unless marked direct. File counts come from the first-parent
diff.

| Repository | Landing | Files |
|---|---|---|
| development | d9dc7fc (#517), fc305a8 (#519), f6f108d (#520), 64b6a7c (#521), 3646924 (#522), a735032 (#524), 50d0aed (#526) | 5, 2, 2, 13, 1, 1, 1; 18 distinct |
| `actions` | 914ce70 (#291), fb012e9 (#293), 3c7079b (#294), b4032e0 (#295), e1935f3 (#299), 87e6f0d (#300), a17d2e1 (#301), c84dce3 (#302), 4350243 (#303), 7927fa7 (#304), ca0462d (#305), 70ea866 (#308) | 3, 2, 7, 6, 12, 15, 13, 13, 14, 14, 7, 5; 86 distinct |
| `llm-setup` | 4ea1cf2 (direct), b906421 (direct), 61f6bb7 (merge request 29), 2afa5b6 (merge request 30) | 1, 1, 9, 4; 11 distinct |

**Decisions.**

1. **Audit the tree as it is, before `PLAN-size-audit.md` phase 1
   lands.** The operator chose this on 2026-12-09. The code that plan
   removes is live until it does: the `actions` copy runs on every
   `actions` pull request, and the fleet's other adopters carry older
   copies. An audit after the removal would read a smaller tree, but
   one that no longer contains what the phases did.
2. **Findings about code `PLAN-size-audit.md` deletes are declined in
   writing, naming the step that deletes it.** That covers
   the ratchet's copies, both baselines, the hook prose and the
   template README. The template script itself is moved, not deleted,
   by size-audit's 2a, so its comments travel with it: findings about
   them, 6e's included, are fixed. The exception is a finding that
   makes the live hook give a wrong verdict, or a security finding.
   Those are fixed in the template and the two copies here and in
   `actions`, because the copies keep running until size-audit's 6a.
   Findings about trimmed prose, the v2 block, the skills, the
   reviewer's prompt and the documentation survive, and are fixed.
3. **Each repository is audited by its own runbook:** development's
   `PUSH-AUDIT.md` over its seven landings, `actions`'
   `PUSH-AUDIT.md` over its twelve, and `llm-setup` against the floor
   checklist plus the two questions its own changes raise, which 6c
   names. The plan's three questions are not repeated there: decisions
   4, 5 and 6 answer them where the trims, the compared copies and the
   new comments are. No runbook is borrowed for a repository it was
   not written for.
4. **The question of lost constraints gets three readers who did not
   review the sweep.** Each reads the diffs cold, not phase 4's
   conclusions, which would anchor them. Every removed sentence is
   asked whether code, a test, `AGENTS.md`, a `docs/` page or a
   consuming repository still depends on it. Where the sentence moved
   to `docs/`, the reader checks that the page actually says it. All
   twelve `actions` landings are read, in three groups: A is #291,
   #293, #295, #299 and #300 (31 distinct files); B is #294, #301,
   #302 and #308 (34); C is #303, #304 and #305 (32). Some files are
   in more than one group, so the groups add up to more than the
   table's 86. #291 and #293 changed the reviewer's prompt rather than
   trimming, but each removes a comment, so each has a reader.
5. **The two mechanical questions are the management session's.**
   Whether a trim touched a file a criterion compares with its
   template is answered with `cmp` and `audit-check.py`. Whether phase 3's tests exist and pass is
   answered by running them. Both go in the record with their
   commands.
6. **The v2 question covers the comments the plan itself added:** in
   this repository's ratchet script, its tests and its audit check,
   and in `llm-setup`'s `trim-comments` and `template-resync`. The
   sweep's own comments are question 4's.
7. **This branch carries the record; findings land as their own pull
   requests,** one per repository, and a merge request for
   `llm-setup`. The phase closes itself out as `plan-phase-landing`
   describes. The plan reaches `Complete` only once phase 5 is
   `Superseded`. If size-audit's 1d has landed by then, this phase
   sets the plan `Complete`. If it has not, 1d does; its brief is
   edited in this planning commit to say so.

The decision most open to argument is 2. Declining findings because
the code is going away trusts `PLAN-size-audit.md` to finish, which
it has not started. The alternative is fixing code that the next plan
deletes within weeks. The carve-out for wrong verdicts and security
findings is what makes the trade safe while the copies still run.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | medium, then high | sonnet | none | Five agents in two waves, all read-only, in a detached worktree of `~/src/shakenfist/development` at `origin/main` after `git fetch origin` (under the scratch directory, removed afterwards). The management session launches one wave 1 agent: run `PUSH-AUDIT.md`'s wave 1 once per development landing in this section's table, with `AUDIT_RANGE=<sha>^1..<sha>` for each merge, and give a verdict per wave 1 item with `file:line` evidence. If wave 1 passes, the session launches four wave 2 agents together, one per runbook brief 2a-2d, each handed its brief with the seven concrete ranges written in rather than the `AUDIT_RANGE` expansion, as the runbook requires. Every agent states, per range, the insertions, deletions and files `git diff --shortstat` measured; lists findings separately, each with the range it came from; fixes nothing; never writes a bot trigger phrase; and stays under 600 words. |
| 6b | medium, then high | sonnet | none | The same five agents, in their own detached worktree of `~/src/shakenfist/actions` at `origin/main`, with that repository's `PUSH-AUDIT.md`, over the twelve `actions` landings in this section's table. Read `AGENTS.md` first: a merge to main deploys to the whole fleet. `tools/gitleaks-scan.sh` needs `gitleaks` and full history, which a worktree of that clone shares; if `gitleaks` is not installed, say so rather than skip silently. |
| 6c | medium | sonnet | none | Read-only. In `~/src/private/llm-setup`, apply the five floor-checklist items of `plan-push-audit-phase` (in development's `templates/shared-blocks/plan-push-audit-phase.md`) to its four landings in this section's table. Read 4ea1cf2 and b906421 as `<sha>^..<sha>` and the two merges against their first parent. Add the plan's questions: does `bin/trim-comments` refuse what decision 4 of phase 4 says it refuses, and do `python3 -m unittest discover tests` and `install.sh`'s link of the helper still hold. State, per range, the insertions, deletions and files `git diff --shortstat` measured. Item 4's greps cover `~/src/shakenfist/*` and `~/src/private/*`; state them. This repository is private: report verdicts, paths and counts only, and quote none of its content. Under 500 words. |
| 6d | high | opus | none | Three agents, one per group of decision 4 (A, B, C), launched together. Read-only, each in its own detached worktree of `~/src/shakenfist/actions` at `origin/main` (under the scratch directory, removed afterwards). For each landing in your group, read `git diff <sha>^1 <sha>` and state the insertions, deletions and files `git diff --shortstat` measured for it. For every comment sentence it removed, decide whether code, a test, `AGENTS.md`, a `docs/` page or a consuming repository depends on it. Grep `~/src/shakenfist/*` for consumers of anything under `tools/`, since consumers run those scripts from their own checkouts. Classify each sentence as kept, moved, safely dropped or lost. For a sentence that moved, open the `docs/` page the commit names and confirm it says what the comment said. Report only the lost ones and the moves that did not arrive, each with the sentence's old `file:line` and what depends on it. Report "none" if there are none, with the number of removed sentences you classified. Do not edit. Never write a bot trigger phrase. Under 500 words each. |
| 6e | medium | opus | none | Read-only. Read `templates/shared-blocks/comment-proportion.md` (v2). Apply it to every comment the plan's landings added or rewrote in development (the ratchet script and its copy, `scripts/tests/test_comment_block_ratchet.py`, `scripts/tests/test_source_size_ratchet.py`, `scripts/audit/checks/source_size.py`) and in `~/src/private/llm-setup` (`bin/trim-comments`, `bin/template-resync`, their tests). The changes come from the ranges in this section's table. Report each violation with `file:line` and which v2 rule it breaks, or "none" with the number of comment blocks read. `llm-setup` is private: quote none of its content, only paths and line numbers. Under 400 words. |
| 6f | high | management session | none | The management session. Answer decision 5's two questions with the commands in *Definition of done*. Re-run any report from 6a-6d whose per-range totals do not match `git diff --shortstat` over the same range, rather than triaging it. Verify every finding from 6a-6e against the tree before accepting it, since a report is evidence, not a verdict. Sort each into fixed, declined (with the reason and, under decision 2, the size-audit step) or not a finding. Write the record into this section with a verdict per landing per runbook item, and one sentence where the audit found nothing. Run the private-data probe set over the added text. Commit subject: "Record the comment-discipline push audit." |

Landing: 6a-6e write nothing and run in parallel, each agent in its
own worktree or clone; only 6a's and 6b's wave 2 waits, on its own
wave 1. 6f's record
is this branch's second commit. Each finding is fixed in its own pull
request, or merge request for `llm-setup`, cut from that repository's
default branch, one commit per finding. The record names each pull
request.

**Risks.**

- *An audit that reads nothing reads as clean.* Mitigation: every
  agent in 6a-6d states, per range, the insertions, deletions and
  files it measured, and 6f re-runs any report whose totals do not
  match `git diff --shortstat` over the same range before accepting a
  "none". Decision 4's groups cover all twelve `actions` landings, so
  no range is left without a reader to report it.
- *A reader anchors on the earlier review.* Mitigation: 6d's briefs
  give the diffs and no conclusions; phase 4's notes are not in them.
- *Private content enters a public record.* `llm-setup` is private,
  and development is public. Mitigation: 6c and 6e report paths and
  counts only, and 6f runs the probe set over the added text before
  committing.
- *Effort is spent on code about to be deleted.* Mitigation:
  decision 2.
- *A trigger phrase in a record or a fix comment books a runner.*
  Mitigation: every brief says so, and 6f greps the added text
  against the phrase list.

**Definition of done.**

- The record names every landing in the table, with a verdict per
  `PUSH-AUDIT.md` item, or per floor-checklist item for `llm-setup`,
  for each.
- `python3 -m unittest discover -s scripts/tests -t scripts -p
  test_comment_block_ratchet.py` passes on development main at the
  audit's sha, and the record gives the count.
- `cmp` of `actions`' `tools/source-size-ratchet.py` and its three
  `review-tracking` files against their templates is silent.
  `scripts/audit-check.py --repo-path <actions> --repo-name actions`
  reports `source-size-ratchet`, `review-tracking-templates` and
  `push-audit` compliant, and `plan-template` N/A. Both results are
  recorded with the shas read. They assume decision 1's order: if
  size-audit's 1a or 1b lands first, the record says so, and reads
  `source-size-ratchet` failing on the `actions` copy as that plan's
  intended verdict rather than a finding.
- Every finding is fixed by a merged pull request named in the
  record, or declined in a sentence that gives the reason.
- Phase 6 is `Complete` in the Execution table. The plan's
  `docs/plans/index.md` row is `Complete` if and only if phase 5
  reads `Superseded`.
- The text this phase adds contains no `llm-setup` content beyond
  paths, line numbers and counts, and no bot trigger phrase.

**Back brief.** One gate: whether this session may open the findings'
pull requests, and the `llm-setup` merge request, as each finding is
verified. Merging stays with the operator. The operator answered yes on
2026-12-09.

**Record** (run 2026-12-10 AEDT, against development e95c1cc, `actions`
8753cc7 and `llm-setup` 2afa5b6). No phase of `PLAN-size-audit.md` had
started, so decision 1's order held. Every reader's per-range
`git diff --shortstat` matched the others' and the landings table, so
no report was re-run.

*Decision 5.* `python3 -m unittest discover -s scripts/tests -t scripts
-p test_comment_block_ratchet.py` ran 54 tests, OK. `cmp` of the
`actions` `tools/source-size-ratchet.py` and its three
`review-tracking` files against their templates was silent.
`scripts/audit-check.py --repo-path <actions> --repo-name actions`
reported `source-size-ratchet`, `review-tracking-templates` and
`push-audit` pass and `plan-template` not applicable. Its other
non-passing results, `review-coverage` and `llm-context-lint`
(`skillsaw` not on the path), are not about these landings.

*development*, by `PUSH-AUDIT.md`. Wave 1's whole-tree run,
`pre-commit run --all-files`, passed. A cell names a finding when
there is one; the findings are sorted below.

| Landing | Wave 1 greps | 2a | 2b | 2c | 2d |
|---|---|---|---|---|---|
| d9dc7fc (#517) | pass | n/a, prose | D6 | pass | pass |
| fc305a8 (#519) | pass | n/a, prose | n/a | pass | pass |
| f6f108d (#520) | pass | n/a, prose | n/a | pass | pass |
| 64b6a7c (#521) | pass | D1, D3, D4 | D2, D5 | pass | D7 |
| 3646924 (#522) | pass | n/a, prose | n/a | D8 | pass |
| a735032 (#524) | pass | n/a, prose | n/a | pass | pass |
| 50d0aed (#526) | pass | n/a, prose | n/a | D8 | pass |

*`actions`*, by its `PUSH-AUDIT.md`, with decision 4's readers in the
last column. Wave 1's whole-tree items: `pre-commit run --all-files`
passed, and the unit tests ran 1,081, OK. `gitleaks` is not installed
here, so the secret-scan item rests on `ci.yml`'s `gitleaks` job,
which passed on all twelve pull requests. The ansible syntax check
could not run without the `shakenfist.shakenfist` collection. The two
landings that touched `ansible/`, #303 and #304, are covered by the
canary at c84dce3 instead: it contains both, its `ansible/` tree is
identical to 7927fa7's, and the canary succeeded. Wave 2 compared
every file of the ten trim landings with comments stripped, by
`ast.dump` for Python and by parsed values for YAML and TOML, and
found no change outside comments except a docstring and the ratchet
re-sync.

| Landing | Wave 1 greps | 2a | 2b | 2c | 2d | Readers |
|---|---|---|---|---|---|---|
| 914ce70 (#291) | pass | pass | pass | pass | pass | A, none lost |
| fb012e9 (#293) | pass | n/a | pass | pass | pass | A, none lost |
| 3c7079b (#294) | pass | pass | pass | A3 | pass | B, none lost |
| b4032e0 (#295) | pass | n/a | n/a | pass | pass | A, A1 |
| e1935f3 (#299) | pass | n/a | n/a | pass | pass | A, none lost |
| 87e6f0d (#300) | pass | n/a | n/a | pass | pass | A, none lost |
| a17d2e1 (#301) | pass | n/a | n/a | pass | pass | B, A2 |
| c84dce3 (#302) | pass | n/a | n/a | pass | pass | B, none lost |
| 4350243 (#303) | pass | n/a | n/a | pass | pass | C, none lost |
| 7927fa7 (#304) | pass | n/a | n/a | pass | pass | C, none lost |
| ca0462d (#305) | pass | n/a | n/a | pass | pass | C, none lost |
| 70ea866 (#308) | pass | n/a | pass | pass | pass | B, none lost |

"n/a" means the landing changed no code once comments are stripped.
The three readers classified about 1,300 removed sentences: 594 for
A, 277 for B and about 440 for C. None reported a sentence lost or a
move that did not arrive. The session re-read the readers' borderline
drops and counted two of them as lost, A1 and A2.

*`llm-setup`*, by the floor checklist. Item 1, the range form, passes
for all four. Item 2, unattended work, is not applicable to any:
nothing added runs unattended. Item 3, secrets and hosts, passes for
all four. Item 4, anything removed or renamed, is not applicable to
4ea1cf2. It passes for the other three: `parse_files` and one helper
in `bin/trim-comments` changed shape, and a grep of
`~/src/shakenfist/*` and `~/src/private/*` found no consumer outside
the files changed with them. Item 5, anything published, is not applicable to any. On 6c's
own questions, `bin/trim-comments` refused a template copy, an old
copy and an unclassified file at a template path, and `--own`
admitted the last. `python3 -m unittest discover tests` ran 928
tests, OK, and `install.sh` links every `bin/*`. No findings.

*The plan's own comments* (6e) read 24 added or rewritten blocks in
the ratchet script, 16 in its comment tests, 2 in its length tests and
23 in `llm-setup`: one finding, D9. The 116-line module docstring was
also raised, as repeating the template README. It is not a finding:
the README is not copied to adopters, so there the docstring is the
only documentation.

*Findings.*

| | Where | Finding | Outcome |
|---|---|---|---|
| D1 | `templates/source-size-ratchet/source-size-ratchet.py`, `SLASHES` | `////` matched the `///` doc-comment prefix, so a ruler split a comment block in any `//` language and hid an oversize block | fixed, development#542 and actions#314 |
| D2 | `scripts/tests/test_comment_block_ratchet.py` | the marker test passed whichever marker an extension had; nine swap mutants survived | fixed, development#542 |
| D9 | the ratchet's module docstring | the comment pass was described by a sentence appended to the length ratchet's paragraph | fixed, development#542 and actions#314 |
| D3 | `templates/source-size-ratchet/ci-job.yaml:55` | still names one baseline and one exclude file | declined: size-audit 5b deletes the file |
| D4 | `docs/audits/source-size-ratchet.md` | silent on the comment pass | declined: size-audit 4a writes the new criteria's specs and 6b retires this one |
| D5 | the ratchet's `--init` notes and its "looser than the tree" message | untested | declined: they report on baselines, which size-audit 1b and 6a delete and 2a's script does without |
| D6 | `comment-proportion` v2 | no test that the canonical block still states each rule | declined: size-audit 5a rewrites the block as v3, and its brief now asks for that test |
| D7 | the ratchet's oversize-block listing | uncapped, so a crafted file can fill its own pull request's log | not a finding: only the author's own log fills, a `::` path is escaped, and a lstat-then-open race and the by-name built-in excludes need a writer in the checkout or are by design |
| D8 | this plan, *Bugs fixed during this work* | still read "None yet." | fixed in this commit |
| A1 | `actions` `tools/mermaid-lint.sh`, dropped by #295 | the security reason for `--network none`: a third-party image driving a browser over repository content | fixed, actions#314 |
| A2 | `actions` `tools/ci_headroom_launch.sh`, dropped by #301 | why the probe lives in shakenfist: its JSONL format is unit-tested there on an ordinary pull request | fixed, actions#314 |
| A3 | `actions` `docs/ci.md:1010` | says about half the comment baseline is workflows, `action.yml` files and playbooks; it now holds six entries and no `action.yml` | declined: size-audit 6a removes the ratchet from `actions`, and its brief now names this section and `AGENTS.md`'s paragraph |

Problems that predate the plan are not findings. One was filed:
shakenfist/actions#315, nothing tests the five alternatives of the
headroom census filter. The others are already known: the shellcheck
backlog `AGENTS.md` names, and `review-coverage`.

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
`FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py`, and add
tests to
`scripts/tests/test_plans.py` covering pass, fail and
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
  `FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py` -- plus a
  `FROZEN_COLUMN_NAMES` line where a spec page carries more than
  one check. `AUDIT_METADATA`, `ISSUE_TITLES` and `COLUMN_NAMES`
  are derived from the registry rather than tables anybody edits;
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
* `comment-proportion` v2 is canonical here, and this repository's
  `PUSH-AUDIT.md` carries it.
* The automated reviewer's `document` action no longer asks for
  longer comments, and `respond-to-review` rewrites rather than
  appends.
* `tools/source-size-ratchet.py` here, in `actions`, and in the
  template are byte-identical and ratchet comment blocks; both
  repositories carry `tools/comment-block-baseline`.
* `actions`' comments are swept: shorter, their constraints
  intact, and the material moved out of them findable in `docs/`.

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

* Python docstrings and Rust `///` / `//!` doc comments in the
  ratchet (*Open questions* 3).
* `Dockerfile` and its variants (`Dockerfile.alpine`,
  `*.Dockerfile`) in the comment pass. The first cut matches by
  extension alone, as the length pass does, so a name-matched
  exception waits until it can cover the spellings in use.
* A fleet-wide trend of total oversize comment lines on the
  compliance page, so the backlog shrinking is visible without
  reading 23 baselines.
* Sweeping another repository the way `actions` is swept, where
  its own review finds the same accretion.
* Trimming the oversize blocks in the templates here -- the
  `review-tracking` scripts and workflow and `ci-review-automation`'s
  two workflows among them -- which every adopter then takes in a
  resync. `trim-comments` refuses an adopter's copy, so this is the
  only way their blocks shrink.
* Whether a repository with tracked workflows but no
  `SOURCE_EXTENSIONS` source -- `images`, `private-ci` -- should be
  brought under the comment ratchet by a criterion of its own.
* A test that fails a pull request here when a shared block
  embedded in `PUSH-AUDIT.md` differs from its canonical copy
  (shakenfist/development#518, from the review of phase 1). The
  `push-audit` criterion already compares them, but CI asserts only
  that the audit ran, so a missed re-embed is caught a week later by
  the fleet audit rather than at review.
* A check that `docs/automated-pr-review.md`'s action table and
  `review-schema.json`'s `action` description still match the
  *Action Types* the reviewer's prompt in `actions` defines; the
  test 2b added pins the prompt, not these two copies.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

- `template-resync` took the first code span of each *Destination*
  cell as a copy target, so it would have overwritten an adopter's
  `.pre-commit-config.yaml` with the ratchet's bare hook. Fixed in
  `llm-setup` merge request 29 (phase 4, step 4a).
- The comment sweep of `shakenfist/actions` corrected the comments it
  found wrong as it trimmed them, and shakenfist/actions#308 fixed the
  wrong text its reading turned up in docs and tests.
- The ratchet's comment pass let a `////` ruler split a block, and two
  reasons were lost from `actions` comments in the sweep. The push
  audit's record, under phase 6, lists them with their fixes.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
