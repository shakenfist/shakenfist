# Size audit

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

Surveyed on 2026-12-08 against this repository's `main` at
`a735032`, shakenfist/shakenfist `develop` at `8c792ae300`, and
every in-scope repository's default branch read through the GitHub
contents API the same day. Where a figure came from a local clone
instead, it says so.

**What runs today.** `templates/source-size-ratchet/` ships one
stdlib script, `source-size-ratchet.py` (740 lines), and every
adopter copies it byte for byte to `tools/source-size-ratchet.py`,
runs it from a pre-commit hook and reaches that hook from CI. It
makes two passes over the tracked tree in one read:

* **Length.** A file over `THRESHOLD = 1500` lines
  (`source-size-ratchet.py:134`) must be listed in
  `tools/source-size-baseline` as `<lines> <path>`, and may not grow
  past its entry.
* **Comment blocks.** A file with a run of full-line comments longer
  than `BLOCK_THRESHOLD = 15` (`source-size-ratchet.py:139`) must be
  listed in `tools/comment-block-baseline` as `<total> <longest>
  <path>`, and neither number may rise. This half arrived with
  `PLAN-comment-discipline.md` phase 3 (64b6a7c, #521). An absent
  comment baseline means "not adopted" and passes with a note.

`--update` only ever lowers an entry, and raising one is a hand edit
"in the pull request that grows the file" (the header the tool
writes, `source-size-ratchet.py:194`). The
`source-size-ratchet` criterion
(`scripts/audit/checks/source_size.py:149`, `SourceSizeRatchet`)
checks the copy's bytes, the hook and the CI lane, and deliberately
does not re-run the ratchet (`docs/audits/source-size-ratchet.md`,
*What this does not check*).

**Why that is a merge hot spot.** An entry is a ceiling, but in
practice it equals the file's current length: a pull request that
grows a listed file raises the entry to exactly the new length, and
`--update` pulls any slack back down. So every concurrent pull
request that grows the same file edits the same line, and two that
grow neighbouring files conflict as well, because the baseline is
one sorted line per file and git needs an unchanged line between two
hunks to merge them. A conflicting entry has no right answer on
either side -- the merged file has both growths -- so the resolution
is always "count again". Measured over the 30 days to 2026-12-08:

| Repository | Commits touching a baseline | Non-merge commits | Share |
|------------|-----------------------------|-------------------|-------|
| shakenfist/shakenfist (`develop`) | 32 | 636 | 5% |
| shakenfist/development (`main`) | 28 | 392 | 7% |

The case that prompted this plan was shakenfist/shakenfist#5212: a
rebase onto `develop` conflicted in `tools/source-size-baseline`
because `develop` had raised `shakenfist/instance.py` and
`shakenfist/mariadb.py` and the pull request had raised
`mariadb.py`, on adjacent lines. `mariadb.py` is 35,313 lines; every
pull request that touches the database layer touches that one
entry.

**A clean merge is the worse case**, added 2026-12-13 from
shakenfist/ryll#923. The baseline and the file it measures are
merged independently, so they can come out of a merge disagreeing
with no conflict to force a recount. `ryll/src/rdp.rs` was 1,460
lines and unlisted at the merge base (`52536c93`); `develop` grew
it to 1,593 and added that entry in the pull request that did it,
while the branch of ryll#919 added three `use` lines to the same
file, whose own module split had taken it to 1,463 and so off the
list, leaving that branch no entry to raise. The merge
(`97593d12`) applied both diffs correctly and kept `develop`'s
added entry, which left the file at 1,596 against a baseline of
1,593. Nothing conflicted, so nobody counted again, and `develop`
has failed its own ratchet from that commit onwards; ryll#923
raises the entry to 1,596.

So the conflict #5212 hit is the case that works: it stops a human
and makes them recount. Where the entries merge cleanly the
failure lands on whoever opens the next pull request -- here
ryll#922, which changes nothing in `rdp.rs` -- and the ratchet
reports it against their branch, where it reads as their problem.
This is also the sharpest argument for measuring absolute size
rather than growth, as *Ordering* below does: an accepted list
holds a reason and no number, so there is nothing for a merge to
leave stale.

**The fleet.** From the compliance page (`docs/audits/compliance.md`,
section `source-size-ratchet`) and the contents API:

* 23 of the 25 repositories in the matrix are in scope; `images` and
  `private-ci` are N/A. Two pass (`actions`, `development`), 21 fail,
  and each failing repository has an open `Consistency: Source size
  ratchet` issue. Eighteen fail because their copy has drifted --
  the comment pass changed the template -- and three
  (`client-python-k3s`, `divergulent`, `kerbside-patches`) never
  adopted. Those 21 issues are queued resync work for
  `template-resync` and `consistency-fix`, and every one is work this
  plan would throw away.
* Ten repositories carry a non-empty length baseline, 141 entries in
  all: shakenfist 44, instar 41, ryll 23, development 10, teneral 10,
  client-python 4, andris 3, kerbside 3, occystrap 2, actions 1.
* Two carry a comment baseline: development (52 files) and `actions`
  (6, after the `trim-comments` sweep recorded in development#526).
* Six carry a non-empty `tools/source-size-exclude` (andris 2,
  sfui 2, cloudgood, instar, kerbside, ryll 1 each), all generated,
  vendored or prototype trees. None carries a
  `tools/comment-block-exclude`.
* `--report` run in local clones (not fresh; most on `develop`, one
  on a branch) finds about 700 files with an oversize comment block
  across 20 repositories, led by shakenfist (177 files, 355 blocks),
  instar (115), kerbside (90) and ryll (65). The comment pass has
  never been enforced outside `actions` and here, so nothing has
  held that number down. Phase 4 measures it properly.

**How the audit runs.** `.github/workflows/consistency-audit.yml`
runs weekly (`cron: '0 18 * * 0'`) over the matrix, cloning each
repository with `--filter=blob:none`, which still checks out every
blob at `HEAD` (the comment above the clone step says why). Checks
are classes in `scripts/audit/checks/`, registered in
`scripts/audit/registry.py`. `scripts/audit-manage-issues.py` files
exactly one issue per failing check per repository, titled
`Consistency: <issue_title>`, labelled `consistency`, and matched by
exact title (`issues_titled()`, `scripts/audit_common.py:183`); a
pass or N/A closes it, an error leaves it alone
(`process_results()`, `scripts/audit-manage-issues.py:408`). A
retired criterion's title goes in `RETIRED_ISSUE_TITLES`
(`scripts/audit_common.py:61`, empty today), and `close_retired()`
(`scripts/audit-manage-issues.py:567`) closes its issues on every
run.

**The model to copy.** `review-coverage`
(`scripts/audit/checks/review.py:192`) is the precedent the operator
named. It runs this repository's own `scripts/review-tracking.py`
against the audited checkout (`cwd=repo.path`, with no credential),
recomputes coverage at `HEAD` instead of trusting a committed file,
and files only once the backlog passes `REVIEW_BACKLOG_THRESHOLD = 5`
(`review.py:91`). Nothing in the audited repository is copied from
here for it to work, and no pull request edits a number.

**Who else assumes the hook.**

* Here: the hook at `.pre-commit-config.yaml:259`, run in CI by
  `ci.yml`'s `pre-commit run --all-files`; `AGENTS.md:78-83`;
  `ARCHITECTURE.md:26-30`; `README.md:96`; `docs/templates.md:71`;
  `docs/audits/README.md:254`; `docs/audits/push-audit.md:23,118-146`;
  `docs/audits/pyproject-usage.md:24-31` and
  `template_python_blobs()` in `scripts/audit/files.py`, whose only
  template Python is the ratchet; `.vscode/review-scope.toml:78-112`;
  `PUSH-AUDIT.md:90-107` (wave 1's `wc` over touched files) and its
  embedded blocks; and comments in `scripts/audit/checks/source_size.py`,
  `scripts/audit/checks/plan_blocks.py:23`,
  `scripts/tests/test_plan_documents.py:15`,
  `scripts/tests/test_packaging_pyproject.py:6` and
  `scripts/tests/test_packaging_unreadable.py:19` that justify a module
  split by a file sitting "at its baseline entry"; comments in
  `scripts/audit/checks/packaging.py:1173` and `scripts/audit/files.py`
  that use the ratchet as their example; and the test hook's comment
  at `.pre-commit-config.yaml:222-232`.
* Shared blocks: `source-file-size` v2
  (`templates/shared-blocks/source-file-size.md:16-25`, "checks that
  on every commit", and the ratchet as the counter at `:34-37` and
  `:43-51`) and `comment-proportion` v2
  (`templates/shared-blocks/comment-proportion.md:33-36`). Both are
  embedded in every fleet `PUSH-AUDIT.md`, and the `push-audit`
  criterion holds each copy to the current version.
* The operator's skills, in `~/src/private/llm-setup`:
  `trim-comments` (`dot-claude/skills/trim-comments/SKILL.md`,
  `bin/trim-comments`, `tests/test_trim_comments.py`,
  `docs/helper-scripts.md`) loads `COMMENT_MARKERS` from, and runs
  `--report` through, the audited repository's own
  `tools/source-size-ratchet.py`, refuses to run without one, and
  ends by tightening both baselines with `--update`. Its skill
  description says to use it "when the source-size-ratchet hook fails
  on comment blocks". `tests/test_template_resync.py` uses the
  template README's file table as a fixture. `respond-to-ci` and
  `consistency-fix` do not mention the ratchet.

**Plans in flight.**

* `PLAN-size-ratchet.md` is `Complete`: phase 5's push audit ran on
  2026-11-29 and raised eight findings, and its findings pull
  request landed on 2026-12-10, after this plan was written. That
  pull request fixed findings 2, 3, 4, 7 and 8, recorded that
  finding 1 needed no action, and deferred findings 5 and 6 to #436
  because the criterion compares the script byte for byte against
  instar's and ryll's copies. Read its *How the findings were
  resolved* and *Findings deferred, with reasons* rather than the
  audit report. What that leaves this plan is the two in #436: the
  baseline writer's `chmod` by name, which is about code this plan
  deletes, and finding 6, an `is_regular()`-then-`open()` window on
  the files the script reads from the checkout, which survives into
  the script this plan keeps.
* `PLAN-comment-discipline.md` is `In progress`: phases 1 to 3 are
  complete, phase 4 (`trim-comments` and the `actions` sweep) is
  being recorded in development#526, and phase 5, "fleet rollout
  through the audit", is not started. Phase 5 rolls the comment
  ratchet out by resyncing the 18 drifted copies and writing a
  comment baseline in each, which is exactly the per-PR gate this
  plan removes.

## Mission and problem statement

Keep the two size standards and stop them costing a rebase. The
1,500-line file and the 15-line comment block stay the lines at
which `source-file-size` and `comment-proportion` say something owes
a reason. What changes is who checks, and when:

1. **No gate.** Nothing runs on a pull request, in pre-commit or in
   CI, in any repository. The script copies, hooks, CI lanes and
   both baselines are removed from the fleet, and the template is
   retired.
2. **A weekly measurement, like human review.** The consistency
   audit measures each repository's default branch with a script
   that lives only here, as `review-coverage` does, and files **one
   issue per file**: `Source size: <path>` for a file over 1,500
   lines, `Comment blocks: <path>` for a file with a block over 15.
   The issue says the file should be considered for a refactor. It
   closes when the file drops under the line, is deleted or
   excluded, or is accepted.
3. **Accepted, with a reason.** A file may stay large if it is on
   the repository's accepted list with a stated reason. The list
   changes when someone decides a file may stay whole, not when it
   grows, so it is not a hot spot: there is no number in it to bump.
4. **Caught at the push audit, not the pull request.** Every fleet
   `PUSH-AUDIT.md` gains a step: for the files a plan's work
   touched, ask the same script whether either audit would file on
   the next weekly run, and decide there whether the refactor
   belongs in this plan.

**Out of scope.** Splitting any file: the issues are the queue, and
the refactors are each repository's own work. The
`rust-function-length-lint` criterion stays as it is -- it is a
clippy setting with no baseline file, so it has no hot spot. Python
docstrings and Rust doc comments stay uncounted, as they are today.
The thresholds do not move.

## Open questions

Each has the default the plan takes if nobody answers.

1. **How many issues per repository at once?** About 141 files are
   over 1,500 lines and about 700 have an oversize comment block, so
   filing one issue for each on the first run would put roughly 850
   issues into 23 trackers -- the failure `docs/consistency-audits.md`
   (*What a run does*) records the move to a weekly cadence was made
   to avoid. Default: **at most five open issues per family per
   repository**, filed worst first (the longest file, or the file
   with the longest block), and *sticky*: an open issue stays open
   while its file is still oversize and not accepted, even if a
   worse file appears, and a vacancy is filled on the next run. The
   rest are counted in each open issue's body ("and 39 more"), so
   the size of the queue is never hidden. Five is
   `REVIEW_BACKLOG_THRESHOLD`'s figure, chosen for the same reason:
   a backlog a session can clear. The cost: a file that has just
   crossed the line is the smallest in its family, so behind a full
   queue it is not filed at all. Catching a crossing is therefore
   the push audit's job alone (*Decisions* 7), so a crossing in work
   done outside a plan with a push-audit phase is reported by
   nothing until the queue drains, and the weekly issues work the
   backlog; 4b measures how deep each queue is, which is
   what says whether that trade holds. *Decided by Mikal on
   2026-12-08: the default.*
2. **Should the comment family be per file at all?** About 700
   candidate files is a different scale from 141, and many of them
   are blocks in workflows and Ansible that `comment-proportion`
   accepts as constraints on one line. Default: per file, with the
   cap from question 1, because that is what was asked and the cap
   bounds the noise. The alternative is one issue per repository
   listing its worst files, which is the existing machinery and
   needs no cap. *Decided by Mikal on 2026-12-08: per file, with
   the cap.*
3. **Label and title prefix.** Default: a new label, `source-size`,
   and titles without the `Consistency: ` prefix -- `Source size:
   <path>` and `Comment blocks: <path>`. A refactor is not a
   consistency fix, and the `consistency-fix` skill picks up every
   issue labelled `consistency`; a separate label keeps refactors out
   of its queue, and keeps them out of the one-per-check listing that
   `OPEN_ISSUE_LIMIT` bounds. *Decided by Mikal on 2026-12-08: the
   default.*
4. **Does an accepted entry carry a length?** Default: no. An entry
   is a path and a reason. Recording the length it was accepted at
   would let the audit reopen a file that doubles after acceptance,
   but it puts a number back in the file, and someone will bump it
   in the pull request that grows the file -- the hot spot again, at
   lower frequency. If the operator wants the reopening, the
   alternative is a coarse ceiling (the next multiple of 1,000) that
   moves rarely.
5. **Reuse the 21 open issues, or retire and refile?** Default:
   reuse. Phase 1 turns the `source-size-ratchet` criterion inside
   out -- it now fails where the ratchet is still present -- keeping
   its id and issue title, so each open issue's body is rewritten on
   the next run to ask for removal instead of a resync, and nothing
   is closed only to be refiled. The cost is a criterion whose name
   no longer matches what it asks for, for the weeks the removal
   takes; its specification says so in its first line. The
   alternative is to retire the title now (closing 21 issues) and
   add a `source-size-ratchet-removal` criterion that files about 19
   new ones.

## Execution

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
plans here are written. Phase 1 lands partly in
shakenfist/shakenfist, phase 6 mostly in other repositories through
the issues the audit files, and the skill items in the operator's
private `llm-setup` repository. A `Merged` cell records a landing
here as `<sha> (#pr)` and one elsewhere as `<repo> <sha> (#pr)`,
separated by semicolons.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Stop the gate | Not started | |
| 2. The measuring script | Not started | |
| 3. Per-file issues | Not started | |
| 4. The `source-size` and `comment-blocks` criteria | Not started | |
| 5. Shared blocks, runbook and documentation | Not started | |
| 6. Fleet removal and retirement | Not started | |
| 7. Push audit | Not started | |

**Ordering.** Removal comes first, before the replacement exists,
because nothing is lost in the gap. The new audit measures absolute
size against an accepted list, not growth against a baseline, so a
file that grows while no gate and no audit is running is still found
by the first run that measures it; and the baselines record no reasons
to preserve. Taking the gate away first removes the hot spot in the
weeks the rest of the plan takes, and stops the 21 resync issues
spending effort on copies that are about to be deleted. The cost is
`trim-comments`, which refuses a repository without its own copy of
the script: from 1b until phase 2's skill items land it cannot run
here, nor in shakenfist after 1e. 2 and 3 are independent and can run
in parallel; 4 needs both; 5 needs 4, because the shared blocks name
the command 2 builds and the behaviour 4 schedules; 6 can start as
soon as 1 lands and finishes after 5.

### Decisions the plan takes

These were not specified by the operator. Each is the plan's
default and can be overturned at review.

1. **The measuring code lives only here, as
   `scripts/source-size.py`, with no copy and no wrapper in any
   other repository.** The copies are what the hot spot rides on and
   what 18 of today's 21 open issues are about: a byte-identical
   copy is a resync every time the template changes. The audit does
   not need one -- it runs this repository's script against the
   clone, as `review-coverage` runs `review-tracking.py`. The push
   auditor is the only other caller, and it runs in the operator's
   environment, where a clone of this repository is already what
   `tools/review-tracking.sh` finds. A wrapper would be a fleet copy
   with a template, a criterion and a resync of its own, to save one
   path. So the shared block names the command with the same search
   order the review wrapper uses, written out:
   `"${SHAKENFIST_DEVELOPMENT:-$HOME/src/shakenfist/development}"`.
2. **The accepted list is one TOML file,
   `tools/source-size-accepted.toml`**, with a `[length]` and a
   `[comments]` table whose keys are repository-relative paths and
   whose values are non-empty reasons. TOML because a reason is
   prose and a path can hold a space, which the baselines' `<number>
   <path>` line format cannot carry beside a reason, and because
   `tomllib` is in the standard library the audit already requires
   (the consistency-audit workflow already requires Python 3.11 for
   it, and `review-tracking.py` reads `review-scope.toml` the same
   way). An
   entry for a path that is not tracked, or that is not oversize, is
   reported in the issue body as stale, never as a failure.
3. **The exclude files stay as they are.**
   `tools/source-size-exclude` and `tools/comment-block-exclude` keep
   their format and meaning (generated and vendored trees, not
   reviewed as source), and the new script reads them with the code
   that reads them today. Six repositories have one, and folding them
   into the TOML would be a migration with no reader who gains.
4. **No accepted list is seeded from a baseline.** A baseline entry
   is a length, not a decision: the 141 entries are the files that
   *owe* a reason, which is the opposite of an accepted list. Seeding
   would accept every oversize file in the fleet, without a reason,
   on the day the audit starts asking. Each file is accepted, if at
   all, on its own issue, by someone who wrote down why.
5. **A file in the comment family is one with any block over 15
   lines**, and the issue names each such block by line and length,
   from what `--report` prints today. The total and longest numbers
   the baseline kept were there to stop compensation between blocks
   under a ratchet, and have no use once nothing ratchets.
6. **An accepted file that will not parse, or holds a bad reason,
   fails the criterion**, with the parse error, rather than
   erroring. It is the repository's file and the repository's fix,
   which is what a `fail` means in *What each status means* in
   `docs/consistency-audits.md`; a tool failure here -- the script
   crashing, an unparseable JSON answer, an accepted file that is a
   link or a FIFO and is refused like the exclude files -- is still
   `error`, which leaves every issue alone. Both families' fails are *incomplete*
   (phase 3a) and close nothing, because without the list the audit
   cannot tell an accepted file from one whose issue should stay
   open. Only the length family files an issue for it, keyed on
   `tools/source-size-accepted.toml`: `.toml` is outside
   `SOURCE_EXTENSIONS`, so no length item can have that key, but it
   is in `COMMENT_MARKERS`, where a long header comment in the
   accepted file is a genuine `Comment blocks:` item and the same
   title would mean two things. That issue sits outside the cap --
   it is one issue, and it blocks every close in both families, so
   it must not wait behind five files -- and the first complete run
   after the file parses closes it, as any key that is no longer an
   item. A repository with configuration but no source has
   `SourceSize` N/A (phase 4a), so there the malformed file is a
   `fail` on the compliance page with no issue, and its comment
   issues stay open until it is fixed: the safe direction.
7. **The push-audit rule.** Work that made a file cross 1,500 lines,
   or made a new block cross 15, is resolved inside the plan: split,
   trim, or accept with a reason in the findings pull request. A file
   that was already oversize and that the work only touched is the
   auditor's call, and "leave it to the weekly issue" is an answer as
   long as it is written down. That is the distinction the ratchet
   drew between crossing and growing, kept, but judged once per plan
   by someone reading the code rather than once per commit by a
   counter.
8. **The shared blocks are bumped once, in phase 5**, after the
   command they name exists. Between phase 1 and phase 5 the v2
   blocks say a ratchet checks every commit, which is no longer true
   in repositories that have removed it. Bumping twice would make
   every fleet `PUSH-AUDIT.md` non-compliant twice in a month for the
   sake of a sentence that is wrong for a few weeks.
9. **`PLAN-size-ratchet.md` becomes `Superseded`** in phase 1. Six
   of its eight push-audit findings were disposed of in that plan
   by its own findings pull request, which landed on 2026-12-10,
   after this decision was written; phase 1 does not revisit them.
   The two left are the ones it deferred to #436, and phase 1 says
   where each goes: finding 6 carried into phase 2 of this plan,
   finding 5 declined because the baseline writer it is about is
   deleted here, with #436 updated to match.
   `PLAN-comment-discipline.md` keeps phases 1 to 4 and its
   push audit, and its phase 5 becomes `Superseded` by this plan's
   phase 6; the plan stays `In progress` until its own push audit
   runs. The notes that say so are already in both plans and in
   their index rows, added with this plan; the statuses change when
   phase 1 lands.

### Phase 1: Stop the gate

Effort: high to plan, because it changes what a criterion means and
the issues 21 repositories carry; medium to execute.

Turn `source-size-ratchet` inside out so it asks for removal, remove
the ratchet from this repository and from shakenfist/shakenfist, and
record what this supersedes.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | Rewrite `SourceSizeRatchet.run()` in `scripts/audit/checks/source_size.py` so the criterion passes when the ratchet is absent and fails, naming each item, when any of these is tracked: `tools/source-size-ratchet.py` (any bytes), a `.pre-commit-config.yaml` hook whose `entry:` runs it (keep `ratchet_hook_ids()`), a workflow line matching `RATCHET_INVOCATION_RE`, `tools/source-size-baseline` or `tools/comment-block-baseline`. `tools/source-size-exclude` and `tools/comment-block-exclude` are **not** findings -- say so in the docstring, because phase 2's script reads them. Keep `id` and `issue_title` exactly (*Open questions* 5), so `FROZEN_ISSUE_TITLES` does not move; update `FROZEN_METADATA` only if the `template` attribute changes, and set it to `None` since adoption is no longer the fix. `applies()` keeps its verdicts. `images` and `private-ci` are out of scope through `only_checks` in `REPO_OVERRIDES` (`scripts/audit/repo.py`), not through `applies()`: confirm neither list names `source-size-ratchet`. Rewrite the class and module docstrings, which describe a ratchet that is being removed; keep `RustFunctionLengthLint` untouched. Rewrite `docs/audits/source-size-ratchet.md` so its first sentence says the criterion now checks that the ratchet has been *removed*, with *How to fix it* listing exactly what to delete and that the exclude files stay, and link this plan for why. Replace the adoption cases in `scripts/tests/test_source_size_checks.py` with: nothing present (pass); each of the five items alone (fail, naming it); all five (one fail naming all); an exclude file alone (pass); no tracked source (N/A). Delete the tests that pin the copy's bytes, the hook shape and the lane shapes, unless an assertion still applies to the removal check. |
| 1b | medium | sonnet | none | Remove the ratchet from this repository: delete `tools/source-size-ratchet.py`, `tools/source-size-baseline`, `tools/comment-block-baseline`, and the `source-size-ratchet` hook and its comment at `.pre-commit-config.yaml:244-264`. Keep `templates/source-size-ratchet/` and `scripts/tests/test_source_size_ratchet.py` and `test_comment_block_ratchet.py` for now -- they test the template script, which phase 2 moves -- but point any test that imports `tools/source-size-ratchet.py` at the template copy. Remove the two baselines from `.vscode/review-scope.toml` and rewrite its comment. Rewrite the test hook's comment at `.pre-commit-config.yaml:222-232`, which names the ratchet tests as pinning a deployed copy. Rewrite the paragraph at `AGENTS.md:78-83` to say sizes are measured weekly by the audit and nothing runs on a commit, and `ARCHITECTURE.md:26-30` to drop the deployed copy. Rewrite the comments that justify a module split by a file "at its baseline entry" (`scripts/audit/checks/source_size.py` docstring, `scripts/audit/checks/plan_blocks.py:23`, `scripts/tests/test_plan_documents.py:15`, `scripts/tests/test_packaging_pyproject.py:6`, `scripts/tests/test_packaging_unreadable.py:19`) to give the reason that still holds -- the file is over 1,500 lines and a criterion added to it would make it longer -- without naming a baseline. `pre-commit run --all-files` and `python3 scripts/audit-check.py --repo-path . --repo-name development` must both pass, the second with `source-size-ratchet` now passing. |
| 1c | high | opus | none | Measure the fleet effect with the before-and-after procedure in `docs/consistency-audits.md` (*Before and after a change to a check*): `tools/audit-snapshot.sh` before 1a and `--diff` once 1a and 1b have both merged to `main`, since a fresh clone reads `main` and `development` only passes after 1b, against fresh clones of the matrix, and `audit-manage-issues.py --dry-run` only. Predict, then check: `client-python-k3s`, `divergulent` and `kerbside-patches` newly pass and their issues close; `actions` newly fails and gets an issue; the 18 drifted repositories stay failing with their issue body rewritten; `development` passes. Record the table in this phase's execution notes. |
| 1d | medium | opus | none | Record the supersessions (*Decisions* 9). This step was written before `PLAN-size-ratchet.md`'s findings pull request landed on 2026-12-10, and that pull request already did most of it: read its *How the findings were resolved* and *Findings deferred, with reasons* first and redo none of it. The phase table's statuses and phase 5's `Merged` cell of `0ce2079 (#478)` stay as it left them -- `plan-phase-landing` permits the carrier landing after the audit phase to record that commit, and it is a true record of what landed. What is left: in `docs/plans/PLAN-size-ratchet.md`, add a disposition for the two findings it deferred to #436 -- finding 6 carried to this plan's phase 2, step 2a, finding 5 declined because the baseline writer's `chmod` is deleted here -- comment on #436 saying so, and set the plan's own status and its `docs/plans/index.md` row to `Superseded`, which is a whole-plan judgement about the ratchet those phases built rather than a claim that a phase did not finish. In `docs/plans/PLAN-comment-discipline.md` set phase 5 to `Superseded`, and set the plan's `docs/plans/index.md` row to `Complete` if its phase 6, the push audit, is already `Complete`, otherwise leave it `In progress`; do not edit phase 4's text, which development#526 owns. One commit, separate from 1a and 1b. |
| 1e | medium | sonnet | worktree | After 1a-1d merge, in shakenfist/shakenfist off `origin/develop`: delete `tools/source-size-ratchet.py`, `tools/source-size-baseline` and the hook, and any CI step invoking the script (there should be none: `pre-commit run --all-files` reaches the hook). Keep any exclude file. Close shakenfist#5222, that repository's `Consistency: Source size ratchet` issue, from the pull request body. This is the repository the hot spot hurt, so it goes ahead of the issue queue rather than waiting for phase 6. |

Definition of done: the inverted criterion and its tests merged; this
repository has no ratchet; the snapshot diff recorded and matching the
prediction, or the prediction corrected; both plans' statuses
changed; shakenfist's removal merged; the next scheduled run read and
its issue changes counted against the prediction.

### Phase 2: The measuring script

Effort: high. This is the code every later phase and every push audit
runs, and it reads files out of other people's checkouts.

Move `templates/source-size-ratchet/source-size-ratchet.py` to
`scripts/source-size.py` and turn it from a gate into a measurement.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | `git mv` the template script to `scripts/source-size.py` (keep it stdlib, `#!/usr/bin/env -S python3 -I`). In the same commit, repoint `source_extensions()` in `scripts/audit/checks/source_size.py` at the new path, renaming `RATCHET_TEMPLATE`: `SourceSizeRatchet.applies()` reads it on every run and raises `ToolFailure` when it is missing, so without this the inverted criterion reports `error` in every repository and the 21 issues stay frozen at phase 1's bodies. Add a test that the inverted criterion still reports a verdict with `templates/source-size-ratchet/` absent, since 5b deletes it. Keep, unchanged in behaviour: `SOURCE_EXTENSIONS`, `COMMENT_MARKERS`, `BUILTIN_EXCLUDES`, `THRESHOLD`, `BLOCK_THRESHOLD`, the exclude-file reading and its pattern semantics, `count_lines()`, the comment scan and the escaping of printed paths. Delete `refuse_line_breaks()`: it exists because a `<number> <path>` baseline line cannot hold a newline, and with no baseline it would only turn one oddly named file into an `error` that freezes both families' issues in that repository, while `--json` carries any path and 3a's `ascii()` key files it. That holds for an undecodable byte too only if `measure --json` keeps `json.dumps`' default `ensure_ascii=True`: `os.fsdecode` leaves the byte as a lone surrogate, which the default escapes and any other encoding of the document raises `UnicodeEncodeError` on, an `error` again. Delete the baseline modes (`--update`, `--init`, the default ratchet), `write_baseline()`, `growth()`, `slack()` and both baseline headers. Add reading `tools/source-size-accepted.toml` (*Decisions* 2) with `tomllib`, refusing a link, FIFO or device as the exclude files are refused, and **open each of these files once and check the descriptor with `os.fstat`, instead of `is_regular()` then `open()`** -- that is `PLAN-size-ratchet.md`'s push-audit finding 6, carried here. Subcommands: `measure --json`, printing `{"length": [...], "comments": [...], "accepted": {...}, "stale_accepted": [...]}` where each oversize item carries its path, its length or its blocks as `(line, length)`, and whether it is accepted; and `report [--base REV] [PATH...]`, a human listing narrowed to the given paths, which with `--base` also measures each path at `REV` through `git cat-file --batch` and says whether this range made it cross, grew it, or left it oversize. `report` also lists each given path over `CANDIDATE_THRESHOLD = 800` lines as a candidate -- `source-file-size`'s first tier, advisory and never a finding on its own, but the number wave 1 of a push audit needs so that the question is asked about a named file (the `wc` pipeline 5b replaces produces it today). Three exit codes, all stated in the script's docstring: 0 when it measured everything, whatever it found; 1 when it measured the tree but the accepted file would not parse as TOML or holds an empty or non-string reason -- `measure --json` still prints the whole document, with `accepted` empty and the parse error in an `accepted_error` field, which is what phase 4 turns into an incomplete `fail`; 2 when it could not measure, as today, which includes an accepted file that is a link, FIFO or device, refused as the exclude files are. Port `scripts/tests/test_source_size_ratchet.py` and `test_comment_block_ratchet.py` into one `scripts/tests/test_source_size.py`, keeping every measurement and hostile-checkout case and deleting the baseline ones, and add cases for: an accepted file in each table; an accepted path that is untracked or under the threshold (stale, not a failure); an empty reason, a non-string reason and malformed TOML (each exit 1, with the full document on stdout and `accepted_error` set); the accepted file as a symlink, a directory and a FIFO (exit 2); `--base` for crossed, grew, shrank and new-file; a path between 800 and 1,500 lines (candidate only); an oversize path holding a newline, and one holding an undecodable byte (each measured, exit 0, the path round-tripping through `json.loads` to the string `os.fsdecode` gave). Run `mutation-check` on the accepted-list filter and the `--base` classification, each mutant under `timeout`. No hook is added or removed: the `unittest discover` hook over `scripts/tests` picks the new module up and drops the two it replaces. Rewrite the comments that cite those two modules: `scripts/tests/test_mermaid_lint.py:520-526`, which names one as precedent for executing a script under test, and `scripts/tests/test_source_size_checks.py`'s docstring, whose case for its name -- two suites a letter apart -- now has to be made against `test_source_size.py`. If the merged module would pass 1,500 lines, keep two modules split at a stated seam -- measurement and hostile checkout in one, the accepted list and `--base` in the other -- rather than have phase 4's first run file against this repository. |
| 2b | medium | sonnet | none | Wire 2a's script into `.pre-commit-config.yaml`'s Python linters where the template script was excluded or included by path, and rewrite the flake8 comment at `.pre-commit-config.yaml:88-91`, which justifies linting `templates/` by the template script; update `template_python_blobs()` in `scripts/audit/files.py` and `docs/audits/pyproject-usage.md` (no template Python remains once phase 5 deletes the directory; say what the exemption is now for, or remove it with its test if nothing is left for it to exempt -- `scripts/tests/test_packaging_pyproject.py:70-101` reads the template's bytes as its fixture, so it moves to another fixture or goes either way), and confirm `git ls-files templates | grep '\.py$'` is empty at the end of phase 5, not here. |

**Skill items for the operator** (llm-setup, not this repository;
listed so the phase cannot be called done without them):
`bin/trim-comments` loads `COMMENT_MARKERS` and runs `--report`
from `scripts/source-size.py` in a development clone, found the same
way, instead of the repository's `tools/source-size-ratchet.py`, and
stops refusing a repository without a copy; its step 6 ("tighten the
baselines") goes; its tests and `docs/helper-scripts.md` follow; and
`SKILL.md`'s description says to use it when a `Comment blocks:`
issue is filed, not when a hook fails. `tests/test_template_resync.py`
needs a fixture that is not this template's README once phase 5
deletes it. Until the skill change lands, `trim-comments` cannot run
in a repository that has already removed its copy.

Definition of done: the script and its tests merged with every
measurement case preserved; finding 6 closed with a test; the skill
items landed in llm-setup.

### Phase 3: Per-file issues

Effort: high. Everything here reaches `audit-manage-issues.py`.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Add a per-item result shape and the machinery for it, without registering any check that uses it. A `Check` subclass opts in with a class attribute `issue_prefix` (for example `'Source size: '`) and `issue_label` (`'source-size'`, *Open questions* 3) instead of filing through `issue_title`; its `fail()` carries `items`, a list of `{key, details}` ordered worst first, and a `complete` flag, true by default; `pass`/`N/A`/`error` keep their meaning. Both are result keys `test_every_extra_result_key_is_one_the_issue_renders` in `scripts/tests/test_metadata.py` refuses today (`RENDERED_ITEM_KEYS` is `missing` and `findings`): extend it to accept `items` from a per-item check and `complete` as a key `audit-manage-issues.py` reads rather than renders. A complete per-item `fail` with no items is a bug in the check, because closing everything not in an empty list is a pass by another name: the machinery raises, so it reports `error` and no issue moves. A `fail` with `complete=False` -- the measurement could not finish, as with *Decisions* 6's malformed accepted file -- files or updates its items without counting them against the cap, so a family may have its cap plus those open, closes nothing, and may carry no items, since it closes nothing. Exclude per-item checks from `_issue_titles()` in `scripts/audit_common.py`: their `issue_title` is `None`, which `issue_title()` would concatenate, so `FROZEN_ISSUE_TITLES` never names them. Make `issue_title_for()` raise for an id registered as per-item, keeping its fallback to the id for ids absent from the registry: otherwise a caller not taught about per-item checks searches for `Consistency: source-size`, finds nothing, and reports no issue open. `gh_ensure_label()` hardcodes the `consistency` label's description and colour; give each label its own, in a table beside the prefixes, so `source-size` is not created describing itself as a consistency item. In `scripts/audit-manage-issues.py`, a per-item check lists open issues with its own label (one listing per label per repository, through `gh_open_issues()`'s existing guards) and considers only the titles that start with its own `issue_prefix`, ignoring the rest: both families share the `source-size` label, so without that filter each would close the other's issues as items it no longer has. The key is the title with the prefix stripped, matched **exactly**, never by prefix, so a path that is a prefix of another path cannot close the other's issue. For a `fail`: keep every open issue whose key is still an item, updating its body; close every open issue whose key is no longer an item, with a comment saying why (under the threshold, gone, excluded, accepted, or -- for the accepted file's own key -- the accepted file parses again; the item list carries enough to say which, and the comment names the reason without quoting an accepted entry's text); then file new issues worst first until `ITEM_ISSUE_CAP` (5, *Open questions* 1) are open. A `pass` or `N/A` closes them all; an `error` touches none. Each body lists the item's details, links the spec, says how to accept the file, and ends with how many more items are waiting. The title key and the rendered path are different things. `defuse_item()` collapses whitespace and wraps the path in backticks, so it is lossy -- `a<TAB>b.py` and `a b.py` defuse alike -- and cannot be the key that decides which issue to keep or close. The key is the path itself when every character is printable, it does not start with a quote, and it has no leading or trailing space -- GitHub strips those from a title, so `a.py ` would come back titled as `a.py` -- and `ascii(path)` otherwise; that is injective because every `ascii()` result starts with a quote. After creating an issue, compare the title GitHub returns with the one sent and raise on any difference, so a normalisation nobody listed is an `error` rather than a duplicate filed every week. `defuse_item()` is for rendering only. Every string in an item's `details` -- the path, a stale accepted path, a parse error -- is read out of the audited checkout, so it goes through `defuse_item()` and `render_details()` and counts against `ISSUE_BODY_BUDGET` exactly as `findings` does, because the body is posted as `shakenfist-bot`. Refuse an item whose title would exceed GitHub's 256 characters by filing it under a truncated, hashed key instead -- say in a comment why truncation alone would break the exact match. Teach `scripts/audit-update-docs.py` to render a per-item check's issue cell as a count with a link to the label's issue list. Add a frozen table for prefixes and labels beside `FROZEN_ISSUE_TITLES` in `scripts/tests/test_metadata.py`, and a test that no prefix is a prefix of another or of a live issue title. Tests in `scripts/tests/test_manage_issues.py` and `test_audit_update_docs.py` with the fake GitHub client, covering: first run filing exactly the cap, worst first; an open issue staying open when a worse file appears; a vacancy filled next run; closing on each of the five reasons, the last by filing the accepted file's incomplete item and closing it on the next complete run; an incomplete item opened with the family already at its cap; item details carrying a newline, a backtick and a team mention, rendered defused in the body; two paths where one is a prefix of the other; two paths differing only in whitespace, a path differing from another only by a trailing space, and a printable path spelling another path's `ascii()` form, each getting their own issue and keeping it across two runs; both families' issues open under the shared label with one family failing and the other's untouched; a created title returned altered (raises); `issue_title_for()` raising for a per-item id; a per-item fail with no items raising; an incomplete fail closing nothing; the `source-size` label created with its own description; an error leaving everything; a listing failure managing nothing; a renamed repository; `--dry-run` writing nothing. Run `mutation-check` on the keep, close and fill-to-cap selection, each mutant under `timeout`: a surviving mutant there closes issues in 23 repositories, which makes it a better target than 2a's local measurement code. |
| 3b | medium | sonnet | none | Teach `tools/audit-snapshot.sh` and its diff to show per-item results as item lists, so phase 4 can measure what the first run would file, and add the case to `scripts/tests/test_audit_snapshot.py`. Document the per-item shape in `docs/consistency-audits.md` under *Issues are the work tracking* and *Adding a criterion*: when a criterion should use it (each item is a separate piece of work a different person might pick up) and how it differs from a `missing` or `findings` list, which are items on one issue rather than an issue each, the cap, the label, and that a per-item family is retired by prefix, which `RETIRED_ISSUE_TITLES` does not yet support -- name that gap rather than build it. |

Definition of done: the machinery and its tests merged, no check
using it yet, and every case above passing under `--dry-run` against
the fake client.

### Phase 4: The `source-size` and `comment-blocks` criteria

Effort: high to plan and to land: this is the change that files
issues.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | high | opus | none | Add `SourceSize` (`id = 'source-size'`, `issue_prefix = 'Source size: '`) and `CommentBlocks` (`id = 'comment-blocks'`, `issue_prefix = 'Comment blocks: '`), both `issue_label = 'source-size'`, to `scripts/audit/checks/source_size.py`. Both run `scripts/source-size.py measure --json` once per repository -- share one run between the two checks, cached on the clone path with `functools.cache` as `template_python_blobs()` in `scripts/audit/files.py` caches its read -- with `cwd=repo.path` and `environment_without_credentials()`, as `ReviewCoverage.run()` does, raising `ToolFailure` on exit 2, on any other code, or on unparseable output; exit 1's output is parsed as exit 0's is, and fails incomplete -- `SourceSize` with one item for the accepted file carrying the parse error, `CommentBlocks` with none (*Decisions* 6). `run_tool()` requires a timeout and turns expiry into `error`: start at 300 seconds, since the script reads every tracked source file where `ReviewCoverage`'s 60 covers much less, say why beside the constant, and have 4b correct it from measured wall time on the largest repositories. `functools.cache` does not cache a raise, so a `ToolFailure` costs one run per check. The two gates differ because the two scopes do. `SourceSize.applies()` reads the source extensions through the `source_extensions()` that 2a repointed at the script, so it and the inverted criterion cannot disagree. `CommentBlocks.applies()` reads `COMMENT_MARKERS`' keys from the same script the same way, through a `comment_extensions()` beside it that parses the dict literal's string keys and raises `ToolFailure` as `source_extensions()` does: that table is deliberately wider (`.yaml`, `.yml`, `.toml`, `.cfg`, `.bash`), and a repository of workflows and configuration has blocks to measure and no source. Neither is added to `only_checks` for `images` or `private-ci` in `REPO_OVERRIDES`: both entries name what each repository has opted into, and this plan opts neither into anything; say so in a line of that comment. `fail()` with one item per oversize file not accepted, worst first; `ok()` when there is none, with the accepted count and any stale entries in the details. Write `docs/audits/source-size.md` and `docs/audits/comment-blocks.md` following `docs/audits/README.md`: what is measured, the thresholds and where they come from, how to accept a file and that the reason is the point, that the accepted file belongs in the repository's review scope where it has one, that nothing runs on a pull request and why (the hot spot, with this plan linked for the measurements), the cap, and what the issue asks for. Add both to `docs/audits/README.md`, `CHECKS` in `scripts/audit/registry.py` (appended, as its docstring requires), `FROZEN_METADATA`, `FROZEN_CHECK_ORDER` (appended), `FROZEN_COLUMN_NAMES` if either declares a `column`, and 3a's frozen prefix table -- but not `FROZEN_ISSUE_TITLES`, which 3a's change to `_issue_titles()` keeps per-item checks out of. Tests in `scripts/tests/test_source_size_checks.py` as `CheckTestCase`s: nothing oversize (pass); one oversize file (fail, one item); accepted (pass); malformed accepted file (`SourceSize` an incomplete fail with one item for the accepted file, `CommentBlocks` one with none, both closing nothing under the fake client); the accepted file's extension absent from `source_extensions()`, so its key cannot be a length item; script exit 2 (error); script timing out (error); no source (N/A); only `.yml` tracked (`SourceSize` N/A, `CommentBlocks` applicable); an undecodable byte in an oversize path, from the script's output to the filed `ascii()` title; both families at their cap in one repository, with neither family's run closing the other's issues; and that the two checks run the script once between them. If `scripts/audit/checks/source_size.py` or its test module would pass 1,500 lines, split it in the same commit at a stated seam -- the inverted criterion apart from the two new ones -- rather than have the new criteria file against this repository on their first run. |
| 4b | high | opus | none | Measure before landing, with the snapshot procedure and `audit-manage-issues.py --dry-run` only. Report per repository: the script's wall time against 4a's timeout, oversize files and blocks found, how many issues the first run would file (the cap bounds it at 5 per family), the total waiting behind the cap, and, where `.vscode/review-scope.toml` exists, whether its includes already match `tools/source-size-accepted.toml` -- a repository whose do not gets a `review-scope-completeness` failure with its first acceptance. Compare against *Situation*'s figures -- 141 length entries, about 700 comment files from stale local clones -- and correct *Situation* and *Open questions* 1 and 2 where they are wrong. Stop and report to the operator before the pull request is marked ready: the cap and the comment family's scale are his decisions, and this is the first measurement that settles them. |

Definition of done: both criteria merged; the measured first-run
filing recorded; the first scheduled run read and its filed issues
counted against 4b's prediction.

### Phase 5: Shared blocks, runbook and documentation

Effort: medium to plan, high to land: a block bump makes every fleet
`PUSH-AUDIT.md` non-compliant until it is copied.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | high | opus | none | `source-file-size` to v3: replace the ratchet bullet (`templates/shared-blocks/source-file-size.md:16-25`) with the weekly audit -- a file over 1,500 lines that is not on `tools/source-size-accepted.toml` gets an issue asking whether it should be split, and accepting it is a reasoned entry, never a number -- and add the push-audit step: run `python3 -I "${SHAKENFIST_DEVELOPMENT:-$HOME/src/shakenfist/development}/scripts/source-size.py" report --base <the range's base> <the files the range touched>` and, for each file it reports, apply *Decisions* 7: work that made a file cross is resolved in the plan (split, or accepted with a reason in the findings pull request); a file already oversize that the work only touched is the auditor's call, written down either way; the 800-line candidates it lists are the existing "grows a file already over 800 lines" bullet's input. The block names the ratchet twice more, as the counter: exclusions belong in its exclusion list (`:34-37`), and a shrink that deletes rationale is the reviewer's to catch because the ratchet only counts lines (`:43-51`). Both points still hold; reword them with the weekly audit as the counter and the exclude files named. `comment-proportion` to v3: replace its last bullet (`comment-proportion.md:33-36`) with the same rule for blocks over 15 lines, pointing at the same command, and keep the judgment framing of the rest. Bump both version markers; read `templates/shared-blocks/README.md` first and follow its procedure for a version bump. Add a test that the canonical v3 block still states each rule, as `scripts/tests/test_plan_documents.py` has for its neighbours; v2 has none. |
| 5b | medium | sonnet | none | Copy both v3 blocks into this repository's `PUSH-AUDIT.md` and rewrite its wave-1 command at `PUSH-AUDIT.md:90-107`, which counts touched files with `wc`, to run the script's `report` over the range instead, keeping the range rule (`AUDIT_RANGE`), the `-z` handling and both tiers -- the 800-line candidates `wc` found and the 1,500-line line -- and rewrite the comment above it to match. Update `docs/audits/push-audit.md` (the ratchet rule at line 23, the v2 paragraphs at lines 118-146, and finding 4 of `PLAN-size-ratchet.md`'s push audit, which this supersedes). `PLAN-TEMPLATE.md` embeds neither block, so it does not change. Delete `templates/source-size-ratchet/` and the test exclusions for it in `.pre-commit-config.yaml:52-62` and `scripts/tests/test_templates.py`'s `_workflow_templates()` docstring. Rewrite `README.md:96`, `docs/templates.md:71` (the population argument cited a template that no longer exists), and `docs/audits/README.md:254`, and the comments that cite the ratchet as their example in `scripts/audit/checks/packaging.py:1173` and `scripts/audit/files.py` -- except those describing `RATCHET_INVOCATION_RE` and the patterns beside it, which 6b deletes with the criterion. `AGENTS.md` and `ARCHITECTURE.md` change only if 1b left them naming the template. |
| 5c | medium | sonnet | none | Measure the bump with the snapshot procedure and `--dry-run`: every repository with a `PUSH-AUDIT.md` should newly fail `push-audit` and no other criterion should move. Record the count. |

Definition of done: v3 blocks merged here; the template gone; no
reference to the ratchet left outside `docs/plans/` and the removal
criterion. Check that with the bare word, since the stale sentences
in the blocks say "the ratchet" and name no file:
`git grep -n -i '\bratchet' -- ':!docs/plans'`, with every remaining
hit recorded in the execution notes as one of the removal criterion
(its class, spec, tests and frozen lines, until 6b), the generated
compliance page, the review-tracking files (`REVIEWS.md`,
`.vscode/`), or a link to `PLAN-size-ratchet.md` by name. The
`push-audit` count recorded.

### Phase 6: Fleet removal and retirement

Effort: medium. The work is mechanical and the issues drive it.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | medium | sonnet | worktree | Work the `Consistency: Source size ratchet` issues with `consistency-fix`, one pull request per repository: delete the copy, the hook, any CI lane and both baselines; keep the exclude files; rewrite every passage in the repository that documents the ratchet (in `actions`, `docs/ci.md` "The source size ratchet" and the *Source and comment size* paragraph of `AGENTS.md`); close the issue from the body. Where a repository also has a `Consistency: Pre-push audit file` issue from 5a, the same pull request copies the v3 blocks, so each repository is touched once. Track each repository's merge in this phase's execution notes. |
| 6b | high | opus | none | Once the compliance page shows every repository passing `source-size-ratchet`, retire it: add `'Source size ratchet'` to `RETIRED_ISSUE_TITLES` in `scripts/audit_common.py`, delete `SourceSizeRatchet`, its registration, `docs/audits/source-size-ratchet.md`, its `docs/audits/README.md` row and its frozen lines, following the retirement steps at the end of *Adding a criterion* in `docs/consistency-audits.md`. Delete `ratchet_hook_ids()`, `RATCHET_INVOCATION_RE` and anything else only it used, after a `git grep` for each across `scripts/`. Snapshot and `--dry-run` first: the run should close nothing, since every issue is already closed. |

Definition of done: every repository free of the ratchet; the
criterion retired; `PLAN-comment-discipline.md`'s phase 5 left
`Superseded` with a pointer here.

### Phase 7: Push audit

Run `PUSH-AUDIT.md` over the union of every phase's recorded
landings, here and in shakenfist/shakenfist; the llm-setup landings
are audited against the shared block's floor checklist, since that
repository has no runbook. Specific questions: does any path the
script reads out of an audited checkout -- an exclude file, the
accepted file, a tracked file -- reach `open()` without the
descriptor check; can a hostile path in a repository put a title or
body on an issue that closes or rewrites another repository's issue,
or another check's; does any open `source-size` issue name a file
that is accepted, excluded or under the threshold on the run after
it changed; and is there any reference to the ratchet left in a
fleet repository, checked by searching each one rather than by
trusting the compliance page.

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
`FROZEN_METADATA` and `FROZEN_ISSUE_TITLES` in
`scripts/tests/test_metadata.py`, and add tests to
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
  `FROZEN_METADATA` and `FROZEN_ISSUE_TITLES` in
  `scripts/tests/test_metadata.py` -- plus a
  `FROZEN_COLUMN_NAMES` line where a spec page carries more than
  one check. A per-item criterion (phase 3a) has no
  `FROZEN_ISSUE_TITLES` line; its prefix and label are frozen in
  3a's table, and its id in `FROZEN_CHECK_ORDER` like every
  check's. `AUDIT_METADATA`, `ISSUE_TITLES` and `COLUMN_NAMES`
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
* No repository in the matrix runs the ratchet in pre-commit or CI,
  carries `tools/source-size-ratchet.py`, or carries either baseline.
* `scripts/source-size.py` is the only copy of the measuring code,
  and the audit, the push audit and `trim-comments` all run it.
* The weekly run files `Source size:` and `Comment blocks:` issues
  per file, never more than the cap open per family per repository,
  and closes each one on the run after its file is split, trimmed,
  excluded or accepted.
* No pull request in any repository has to edit a file because
  another pull request grew a file.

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

* Retiring a per-item family by prefix. `RETIRED_ISSUE_TITLES`
  matches exact titles, so a family like `Source size: ` could not be
  retired without one entry per path. Phase 3b names the gap; build
  it when a per-item family is first retired.
* A fleet-wide trend of oversize files and comment blocks on the
  compliance page, so the queue behind the cap shrinking or growing
  is visible without opening the issues.
* Recording the length an accepted file was accepted at, if the
  operator wants an accepted file that later doubles to be asked
  about again (*Open questions* 4).
* Splitting `shakenfist/mariadb.py` (35,313 lines), the file that
  made the hot spot visible. Its issue will be one of shakenfist's
  first five.
* Python docstrings and Rust doc comments in the comment family,
  carried over from `PLAN-comment-discipline.md`'s own future work.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

None yet. Carried in rather than found here:
`PLAN-size-ratchet.md`'s push-audit finding 6, an
`is_regular()`-then-`open()` window on the files the script reads out
of a checkout, which phase 2 closes.

Directly related open issues: the 21 `Consistency: Source size
ratchet` issues listed in *Situation*, which phase 1 rewrites and
phase 6 closes.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
