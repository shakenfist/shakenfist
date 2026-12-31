# Bare plan labels in code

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

The `plan-references-in-code` shared block forbids writing how the
code came to be where the reason for it belongs: "added in phase 5",
"per decision 3", "pending step 5f". The `plan-history-in-source`
criterion measures the backlog of those shapes, and this repository's
`PUSH-AUDIT.md` greps a diff for newly added ones.

None of it sees the abbreviated form. A plan numbers its decisions,
and the code cites one as a bare label -- `D13`, or `P7` where a phase
plan renumbers to avoid colliding with its master's, or `F5` and `N1`
for a survey's findings and its census. That is the same sentence with
the noun deleted, and it is worse than the spelled-out form in every
way that matters:

* **It does not resolve, even now.** Counting lines outside markdown
  and plans directories, shakenfist carries 137 in 31 files and only 4
  of them name a plan on the same line; private-ci carries 608 in 46
  files and 83 name one; instar carries 38 in 5 and none do. So for
  roughly nine citations in ten, a reader cannot reach the paragraph
  being cited with every plan still in the tree.
* **The number does not identify a plan.** Labels collide across
  plans, which is why a phase plan renumbers its own to `P<n>`. In the
  shakenfist cleanup a `D7` that read like the retired plan's
  response-validation decision turned out to be the scheduler
  reservations plan's SQL/Python split.
* **Retirement erases the referent silently.** `retire-plans` rewrites
  `PLAN-*.md` pointers because they are machine-visible; a bare `D5`
  is invisible to it, so the citation survives retirement reading
  exactly as it did before, now pointing at nothing.
  shakenfist/shakenfist#5480 and its fix in #5489 are that failure,
  for one retired plan's share of one repository.

shakenfist noticed independently and built an advisory pass into
`tools/check-plan-phase-references.py`, which matches `D`/`P`/`F`/`N`
labels in Python comments, docstrings and identifiers and prints
without failing. Nothing fleet-wide matches them at all.

A dry run over the fleet's clones says which letters can be matched on
a line, which is all a language-agnostic walk can do. `D` is clean:
788 hits outside markdown and plans directories, 772 of them genuine
(shakenfist 137, private-ci 608, instar 24, actions 3) and 16 false --
ryll's 2 JPEG framing markers (`FF D8` start of image, `FF D9` end of
image) and instar's 14 qcow2 data clusters (`D0`, `D1`). An earlier,
unreproducible run that included those directories is superseded.
`F` is not: all 111 of ryll's `F` hits are function keys
(F8/F10/F11/F12), and none is a citation. `N` and `P` are thin here
and ambiguous elsewhere -- instance types, pin numbers, priorities.

Fifteen repositories embed the block, every one at v1, and ten of them
carry no bare label at all. The backlog is two repositories':
shakenfist, and private-ci, which holds two thirds of it and is
reached by none of the machinery -- it has no `PUSH-AUDIT.md`
(shakenfist/private-ci#269), and its `only_checks` entry in
`scripts/audit/repo.py` omits `plan-history-in-source`, for a stated
reason that ties opting in to adopting a runbook.

The rest is small and mostly not citations at all. actions carries
three, all genuine and each a one-line rewrite. ryll carries two, both
JPEG framing markers (`FF D8` start of image, `FF D9` end of image). instar carries 38 across five
files and is mixed: 14 are qcow2 data-cluster names, 12 in
`scripts/migration-proof.py` are a plan's labels leaked into persisted
verdict strings (`D9-VIRTUAL-EQUAL`) with citing prose around them,
and `tools/snapshot-cli-parity.sh` defines `D1` to `D3` as its own
divergence labels which `src/vmm/src/main.rs` then cites from another
directory with no definition in sight. divergulent is the one
repository the criterion currently reports non-compliant, on the
spelled-out shapes, as shakenfist/divergulent#202.

## Mission and problem statement

State in the shared block that a bare plan label is the same defect as
the spelled-out citation, catch newly added ones in the pre-push grep,
and stop the form being created in the first place by teaching
`retire-plans` to find a retiring plan's labels the way it already
finds its phases and steps. Pay down the small backlogs in the resync
pull requests the block bump requires anyway, and file the two large
ones as issues to be worked off over time.

Deliberately out of scope:

* **A weekly criterion for the label shape.** Once retirement resolves
  a plan's labels as it retires, what a criterion would add is the
  codes whose plan has *already* gone. That is a smaller and shrinking
  set, and measuring it can wait until the paydown has started. The
  `plan-history-in-source` spec will say why it is absent, so the
  absence is a recorded decision rather than an oversight.
* **`F`, `N` and `P` labels fleet-wide.** The measurement above says a
  line-based pattern cannot have them. shakenfist's Python-only
  tokenize and ast pass stays the authority there.
* **Clearing shakenfist's 137 citations.** Each needs the plan that
  defines it read before it can be rewritten, live-plan codes must
  survive, and PR #5489 was already a heavy review for about forty in
  one directory. It is several pull requests, sequenced by that
  repository, and this plan only files the issue.
* **Fixing private-ci's automated issue filing** (development#349).
  Its issue was filed by hand instead.

## Open questions

1. **Does private-ci get the local hook?** It carries the largest
   backlog and neither the criterion nor a pre-push grep reaches it.
   Default if nobody answers: no. Issue #368 there records the debt,
   and a hook in a repository with no `PUSH-AUDIT.md` would be the
   only guard of its kind in the fleet, enforcing a block that
   repository does not carry.
2. **Does the marker vocabulary need a third token?** The existing
   `audit-ok: phase-reference` reads oddly on a line exempted for a
   JPEG marker or a qcow2 cluster name. Default: no. A third token is
   another thing to remember, and the exemption is rare enough that
   the comment beside it carries the explanation.

## Execution

The phases are tabulated under *Phases*, after the shared conventions
they follow, and each is a section of this file: `docs/plans/index.md`
records above its table that no plan here uses separate phase files.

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


### Decisions

Each is numbered *and* named. A plan may cite its own decisions
freely, but this one argues that a number alone is not a reference, so
it does not ask a reader to carry one.

1. **`D` only, and only as a letter.** The fleet pattern matches
   `D<n>` and not `P`, `F` or `N`. Measured over the clones, `D`
   carries 772 genuine citations against 16 false outside markdown; `F` carries
   111 false and none genuine, every one a function key in ryll. `N`
   and `P` are thin here and ambiguous elsewhere. The other three
   letters stay with shakenfist's Python-only advisory pass, which
   reads comments, docstrings and identifiers through `tokenize` and
   `ast` and can afford them.

2. **The grep diverges from the audit pattern, deliberately and
   visibly.** `test_the_grep_matches_the_shapes_the_audit_matches`
   exists because the runbook grep is the audit's pattern rewritten
   for `grep -E`, and a gap closed in one and not the other is a bug.
   This plan opens such a gap on purpose: the label shape is a
   pre-push candidate a reviewer judges, not a weekly finding filed
   against somebody's repository. So the divergence is named in the
   test, in `docs/audits/push-audit.md` and in
   `docs/audits/plan-history-in-source.md`, and the test asserts it
   rather than being narrowed until it stops noticing. A reviewer who
   would rather close the gap than record it should say so now: the
   alternative is decision 3's opposite, and it files issues in five
   repositories on the next run.

3. **No new criterion in this plan.** `plan-history-in-source` keeps
   its four shapes. Its specification already holds itself to a
   standard -- *where the boundary sits was measured rather than
   argued* -- and a `D<n>` shape measured only over the clones on this
   machine does not meet it; the two repositories that would newly
   fail are the two already named in an issue or a plan. The spec
   gains a paragraph saying the shape is caught before a push and not
   measured weekly, so the absence is a recorded decision.

4. **The grep goes on its own line, not into the alternation.** The
   existing command runs `grep -niE`, and case-insensitively `d8`,
   `d1` and `d10` are hex bytes and identifiers. A case-sensitive
   label grep cannot share a command with a case-insensitive one.

5. **Retirement is where the form stops being created.** Teaching
   `retire-plans` to collect a retiring plan's labels is the only step
   here that prevents the defect rather than reporting it, and it is
   cheap: `numbering()` and `find_citations()` already do this for
   phases and steps, and already attach the plan stems a citing file
   names as evidence of which plan a bare number means.

### Phases

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Rule and pre-push grep | In progress | |
| 2. Resync the fifteen adopters | Not started | |
| 3. Retirement finds labels | Not started | |
| 4. File the shakenfist debt | Not started | |
| 5. Push audit | Not started | |

### Phase 1: rule and pre-push grep

Planning effort: high. This repository only.

In scope: the block's wording, the grep in all five places it lives
here, the tests that bind them, and the two specification pages. Out
of scope: `PLAN_HISTORY_RE`, by decision 3.

**What the survey found.** The grep is not in one place. It is
`PUSH-AUDIT.md:204`, `templates/push-audit/mechanical/python.md:59`,
`templates/push-audit/mechanical/rust.md:54`, and
`templates/push-audit/mechanical/patches.md:44` and `:50` -- the
second reading `+` lines inside `.patch` files with
`--output-indicator-new`. The three skeletons under
`templates/push-audit/{docs,flat,wave}/PUSH-AUDIT.md` carry no
plan-reference grep and are unaffected by the grep change, but
`EmbeddedSharedBlocksTest` requires all three to carry the block at
its current version, so the v2 bump reaches them. `test_push_audit.py`
hardcodes the v1 marker in a fixture at line 81.
`scripts/tests/test_metadata.py` is untouched: it owns the criterion
registry, and this phase adds no criterion.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | Bump `templates/shared-blocks/plan-references-in-code.md` to v2, adding one bullet after the existing "Do not write ..." bullet: a bare label is the same defect as the spelled-out citation, and name the shapes (`D13`; `P7` where a phase plan renumbers to avoid colliding with its master's; `F5`, `N1` for a survey's findings and census). Give the two reasons the Situation section measures -- the citing file usually does not name its plan, and retirement erases the referent because nothing machine-visible points at it -- not a third. `CanonicalSharedBlocksTest.test_canonical_blocks_wrap_at_seventy_columns` enforces a 70-column wrap on block prose, so wrap at 70, not 75. Then re-embed the block verbatim in `PUSH-AUDIT.md` and in all three skeletons under `templates/push-audit/{docs,flat,wave}/PUSH-AUDIT.md` (`EmbeddedSharedBlocksTest` reads all four), and update the hardcoded v1 begin-marker fixture string in `scripts/tests/test_push_audit.py:81`. Do not touch the grep in this step. |
| 1b | high | opus | none | Add the label grep. It is a new line of its own, case-sensitive, matching `D[0-9]{1,2}` on added lines, in five places: after the existing plan-reference grep in `PUSH-AUDIT.md` (around line 204), and in `templates/push-audit/mechanical/python.md`, `rust.md` and `patches.md` -- the last carries two forms of the command, one for the repository's own code and one reading `+` lines inside `.patch` files with `--output-indicator-new`, and both need the new line. Keep each neighbour's comment style and say in the comment why it is separate: the existing command runs `grep -niE`, and case-insensitively `d8`, `d1` and `d10` are hex bytes and identifiers. Verify by hand against a fixture that the new command matches `# D7 of the plan` and does not match `FF D8` written as hex in a comment -- if it does match, say so rather than widening the pattern, because that case is ryll's and is handled by a marker. |
| 1c | high | opus | none | Make the tests state the divergence instead of tripping over it. `test_the_grep_matches_the_shapes_the_audit_matches` in `scripts/tests/test_plan_documents.py:373` asserts the runbook grep agrees with `plan_references.PLAN_HISTORY_RE` shape by shape over a hardcoded `shapes` list; `scripts/tests/test_push_audit_appendices.py:331-348` does the same for the appendix commands and asserts the `PLAN-`-bearing commands are exactly `['patches', 'patches', 'python', 'rust']`. Read both before editing. The label shape is deliberately in the greps and not in the audit pattern (decision 2), so add a test that asserts exactly that -- the label grep matches `D13` and `PLAN_HISTORY_RE` does not -- and leave the existing parity assertions covering the four audited shapes unchanged. Do not add `D13` to the existing `shapes` list, which would make the parity test assert the opposite of the decision. Also confirm whether `_command()` still finds exactly one line carrying `PLAN-[A-Za-z0-9._-]+` and the word `grep` after 1b: it must, because the new line does not carry that marker, and if it does not then 1b put the pattern in the wrong place. |
| 1d | high | opus | none | The two specification pages. In `docs/audits/push-audit.md`: add a version-bump paragraph in the form the page already uses for `comment-proportion` (line 232) and `source-file-size` (249, 277) -- `**`plan-references-in-code` moved to v2**`, what changed, and that every repository carrying v1 is non-compliant from the next run; and extend the wave-1 prose at 297-300, which lists the grep's shapes as `phase 5`, `decision 3`, `step 2a`, `PLAN-foo.md`, to name the label shape too. In `docs/audits/plan-history-in-source.md`: add a row to the shapes table (29-34) only if decision 3 is overturned -- otherwise add a short section saying the label shape is caught before a push and deliberately not measured weekly, giving the false-positive measurement (ryll's 111 `F` hits are function keys; instar's `D0`/`D1` are qcow2 data clusters) as the reason, and extend *How it composes* (109-132) so the division of the rule lists the new grep. The page's own standard is that a boundary arrives with its measurement; this section is that measurement, for a shape it declines rather than adopts. |

Definition of done:

* `templates/shared-blocks/plan-references-in-code.md` carries v2,
  and no file outside `docs/plans/` names the block at v1. A plan may
  not quote a begin marker verbatim even in backticks: the
  `plan-shared-blocks` checker reads one as an embedded block, and
  this plan's own step table failed the criterion until the quote
  came out.
* `python3 -m pytest scripts/tests/` passes, including a test that
  fails if the label grep stops matching `D13` or if
  `PLAN_HISTORY_RE` starts matching it.
* `pre-commit run --all-files` passes.
* `python3 scripts/audit-check.py --repo-path . --repo-name
  development` reports `push-audit` compliant for this repository.
* Running the new grep over a diff that adds `# D7 of the plan`
  reports it. A capitalised `FF D8` is reported as well: a command
  that reads one line cannot see what the line is about. `d8`,
  `0xD8` and a label inside an identifier are not reported, and
  neither is the file header of a fixture named for a label.
* No fact about which letters are matched is stated differently on
  `docs/audits/push-audit.md` and
  `docs/audits/plan-history-in-source.md`.

### Phase 2: resync the fifteen adopters

Planning effort: medium. One pull request per repository, through the
`template-resync` skill, which exists for exactly this: the template
change merges, the daily audit reports the stale copy, the sweep
answers it.

Ten of the fifteen carry no bare label and get a byte-identical block
replacement and nothing else -- that is what keeps the sweep
reviewable. The appendix greps are not part of it: they reach the
adopters whose runbooks embed the mechanical appendices through
the ordinary runbook resync, and the specification pages ask for
them rather than promise them. The other five carry their paydown in the same pull
request, where it is small:

* **actions** (3 lines): all genuine citations, one-line rewrites --
  `build-smoke-cluster/action.yml:86`,
  `tests/test_check_issue_links.py:146`,
  `tests/test_ci_apply_deploy_profile.py:50`.
* **ryll** (2 lines): JPEG framing markers in
  `shakenfist-spice-compression/src/jpeg.rs:157` and
  `video.rs:651`. Not rewrites: give each an ordinary explanatory
  comment ("FF D8 is the JPEG start-of-image marker"). No `audit-ok`
  token -- no checker reads one for labels.
* **instar** (38 lines): mixed, and the only one needing judgement.
  The qcow2 cluster names in `qcow2-write/src/lib.rs` and `sim.rs`
  take an ordinary explanatory comment, as for ryll, not an `audit-ok` token. `scripts/migration-proof.py` keeps its persisted
  verdict strings -- renaming `D9-VIRTUAL-EQUAL` splits a committed
  dataset -- and rewrites the prose around them.
  `tools/snapshot-cli-parity.sh` defines `D1` to `D3` itself and
  `src/vmm/src/main.rs` cites them from another directory: rename them
  to descriptive words in both, which is the one real rewrite in this
  phase.
* **divergulent**: already non-compliant on the spelled-out shapes as
  shakenfist/divergulent#202. Fold it in or leave it to the existing
  issue, but do not file a second.
* **shakenfist** (137 lines in 31 files): the block resync only. The
  paydown is phase 4's issue.

### Phase 3: retirement finds labels

Planning effort: high. `src/private/llm-setup`, a private repository
outside the fleet audit, so it lands on its own and the sweep does not
reach it.

`numbering()` at `bin/retire-plans:893` returns a plan's phase numbers
and step ids; `find_citations()` at `:916` finds citations of those
outside the plans directory and attaches the plan stems each citing
file names. Neither knows about labels. The work is to collect a third
set and match it.

The definition forms, counted in shakenfist's plans: `### D1` headings
dominate at 260 lines across 34 files, `**D5.` inline bold is 90, and
`**D16**` with no trailing dot is a further 28 -- a pattern requiring
the dot misses those. A table row whose first cell is the bare label
occurs once and is not a definition form.

The citation grep is the hard part. `CITED_ERE` is a generic shape for
phases and steps, and the generic label shape `[A-Z][0-9]{1,2}` is far
noisier -- it is the one decision 1 confines to `D`, and here it does
not even need a shape: the labels a retiring plan actually defines are
known by then, so the grep is an alternation of those literals,
case-sensitively. That is narrower than anything the fleet pattern can
do, which is the whole argument for doing this at retirement.

### Phase 4: file the shakenfist debt

137 lines in 31 files, after #5489 landed. One issue, not a pull
request, and it carries: the count and the command; the v2 rule as the
citation; that live-plan codes stay and must be read against the plan
that defines them rather than guessed from the number; that the
repository is reported compliant on `plan-history-in-source`, so this
is debt the audit does not see; and the suggested split by directory.
Its title must not begin `Consistency:`, because
`audit-manage-issues.py` matches open issues by title prefix, and it
must not carry the `consistency` label, because `consistency-fix`
lists by that label and expects a specification page and a single-pull-request
fix. shakenfist/private-ci#368 is the worked example, filed already.

### Phase 5: push audit

`PUSH-AUDIT.md` run over everything phases 1 to 4 landed in this
repository, taken together, as the shared block above requires. Phases
2, 3 and 4 land outside this repository -- in fifteen adopters, in
`src/private/llm-setup` and as an issue -- so the audit's range is
phase 1's commits, and the audit says so rather than appearing to have
reviewed work it cannot see.

### Execution notes

**2026-12-31, AEDT. Phase 1 back brief.** Decision 2 confirmed: the
label shape goes in the greps and deliberately not in
`PLAN_HISTORY_RE`, and the tests assert that divergence rather than
being narrowed until they stop noticing it. Open question 2 answered
with its default: no third marker token, and step 1b found that the
question was narrower than it looked. The runbook greps read raw
diff text and honour no marker at all -- the existing marker is read
only by the criterion, whose pattern does not match labels -- so a
capitalised hex byte hits the label grep again on every push that
touches its line, and the comment beside it is what tells the
reviewer to pass over it.

**2026-12-31, AEDT. Step 1c.** `scripts/tests/test_plan_documents.py`
stands at 1,531 lines, past `source-size-ratchet`'s 1,500-line
threshold. The ratchet's policy is that the baseline entry is made by
the change that crosses the ceiling, so `tools/source-size-baseline`
carries one. The file should grow rather than split here because the
suite is one subject (the plan documents) and a seam would separate
tests that share fixtures.

**2026-12-31, AEDT. Definition of done.** One criterion was wrong
as written and is corrected above: it asked that the grep not
report a hex `FF D8`, which a command reading a single line
cannot do, and which step 1b's brief had already anticipated by
telling the implementer to report the match rather than widen or
narrow the pattern around it. The grep's behaviour is what was
intended; the criterion described it wrongly. Every other
criterion passed, with `reading-guide` and `review-coverage`
failing on this branch as they do on `main`.

**2026-12-31, AEDT. Step 1a.** Three facts in this file were wrong
and are corrected here rather than worked around. The step row
quoted a begin marker verbatim in backticks, which the
`plan-shared-blocks` checker reads as an embedded block, so this
plan failed that criterion the moment the canonical copy moved to
v2; the definition of done asked for a repository-wide grep that its
own text matched; and the out-of-scope bullet still carried the
pre-#5489 count of shakenfist's backlog.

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

* **A weekly criterion for the label shape**, if the paydown stalls or
  if retirement turns out not to catch enough. Decision 3 declines it
  for now; what it would add once phase 3 lands is the codes whose
  plan has already gone.
* **private-ci's 608 lines.** Recorded as shakenfist/private-ci#368.
  Opting the repository into `plan-history-in-source` is tied, by the
  stated reason in `scripts/audit/repo.py:119-123`, to it adopting a
  runbook (shakenfist/private-ci#269), so neither is this plan's.
* **`F`, `N` and `P` labels outside shakenfist.** No repository but
  shakenfist can see them today, and no measurement says a
  line-based pattern could.
* **Fixing automated issue filing into private-ci** (development#349),
  which is why #368 was filed by hand.

...

### Bugs fixed during this work

None yet.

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

**In this plan.** Before step 1b starts, confirm decision 2 with the
operator: the label shape goes in the greps and deliberately not in
`PLAN_HISTORY_RE`, so `test_the_grep_matches_the_shapes_the_audit_matches`
stops being a parity test and becomes a test of a recorded divergence.
Overturning it is cheap now and expensive after 1c -- it changes the
pattern, both test files, both specification pages, and files issues
in five repositories on the next run.
