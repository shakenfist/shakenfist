# Every managed repository carries a pre-push audit runbook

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

Consult `AGENTS.md` for the conventions and the invariants that are
not visible in the code, and `ARCHITECTURE.md` for the shape of the
system. `docs/consistency-audits.md` is the reference for what a run
does, how to add a criterion, how to bring a repository into scope,
and how to test a change before it reaches the fleet -- read it
before changing anything under `scripts/` or `docs/audits/`.
`templates/shared-blocks/README.md` is the reference for the block
mechanism this plan leans on hardest, and `PUSH-AUDIT.md` is both
the runbook this plan is about and the one its final phase runs.

Two things make planning here different from planning in a
repository that holds a product, and both shape this plan in
particular:

* **The blast radius is other people's repositories.** The weekly
  workflow files and closes GitHub issues fleet-wide. A change that
  is merely wrong does not produce a red build; it produces issues
  in ten repositories, or silently closes ones that should have
  stayed open. Always pass `--dry-run` when running
  `audit-manage-issues.py` by hand.
* **This repository is in its own audit matrix.** A standard we
  exempt ourselves from is a standard we stop noticing the cost of.
  This plan newly fails nine repositories by design, and this one is
  not among them only because it already complies.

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

## Situation

`PUSH-AUDIT.md` is the pre-push review runbook. The `push-audit`
criterion checks that a repository's copy is named correctly, embeds
the fourteen required shared blocks at their current versions, and is
referenced from `AGENTS.md`. What it does not check is that the file
exists at all: `PushAudit.run()` in
`scripts/audit/checks/plans.py` returns `self.skip('No pre-push audit
file')`, and its docstring says why -- "whether every project should
have one is a separate decision". `docs/audits/push-audit.md` repeats
that sentence. development#232 was opened to be that decision and
scoped itself to three producer repositories.

**Fourteen repositories have a runbook and nine in-scope
repositories have none.** The nine are `agent-python`,
`client-python`, `client-python-ova`, `clingwrap`, `cloudgood`,
`kerbside-client`, `kerbside-patches`, `library-utilities` and
`visual-digest-rust`. Seven further repositories also have none, but
every one of them is held to a narrowed check list through
`only_checks` in `REPO_OVERRIDES` -- five to `security-policy` alone,
`images` to two criteria, `private-ci` to seven -- so `push-audit`
does not run against them at all and a change to its absent-file
verdict cannot reach them. The nine are therefore the whole of the
immediate blast radius, which is unusually easy to state for a
criterion change here.

**The runbooks are already heavily customised, and nobody syncs the
file.** Measured on each repository's default branch:

* Whole-file length runs from 348 lines (`occystrap`) to 906
  (`development`) -- a factor of 2.6.
* Prose that is not inside a shared block runs from 22% of the file
  (`occystrap`, 78 lines) to 67% (`instar`, 596 lines; `ryll`, 587).

So the objection that a fleet-wide rule would produce fourteen
near-identical files does not describe what is on disk. The sync
unit is the block, not the document.

**The fleet has already divided itself by execution shape, not by
language.** Twelve runbooks are wave-structured -- `Wave 1:
Mechanical checks`, then `Wave 2` as 2a code quality, 2b tests, 2c
documentation, 2d security, then a management-session checklist:
`actions`, `andris`, `development`, `divergulent`, `hunkydory`,
`instar`, `kerbside`, `ryll`, `sfui`, `shakenfist`, `teneral` and
`uncalibrated-sextant`. Two are flat single-session checklists --
Code quality, Style conformance, Tests, Documentation, Security
review, Build verification: `client-python-k3s` and `occystrap`. The
split tracks whether the audit fans out to sub-agents, which follows
the size of the change under review. Language appears in one place
only, the mechanical wave's commands and greps, and
`plan-references-in-code` already tells an adopter to adapt its grep
"to its languages".

**Thirteen of the fourteen are about to fail anyway.** The
compliance page was generated 2026-12-20T20:57Z, and four blocks
became required after it: `log-context` and
`reading-guide-discipline` on 2026-12-23, `test-tooling-separation`
on 2026-12-24, `evidence-controls` on 2026-12-25. Against the
canonical copies today:

* Twelve repositories are missing all four of those blocks and carry
  `source-file-size` at v2 where v3 is current. `divergulent` is
  missing `evidence-controls` only, and also carries
  `source-file-size` v2.
* `teneral` is additionally on `comment-proportion` v1 and
  `readme-discipline` v1, which is what shakenfist/teneral#29 is
  already open for.
* `development` is the only repository whose embedded blocks are all
  present and current.

So the next scheduled run files or rewrites thirteen issues on work
nobody has done, before this plan adds nine more.

**Where the N/A verdict is load-bearing.** The rationale is stated
twice: in `docs/audits/README.md`'s `private-ci` paragraph and in
`REPO_OVERRIDES`, which excludes `push-audit` for `private-ci` on the
stated grounds that it "would be a no-op either way: it reports
not_applicable when a repository has no PUSH-AUDIT.md, and private-ci
has none". That reason stops being true at the flip, and
`scripts/audit/repo.py` requires every override to carry a stated reason.

## Mission and problem statement

Make a pre-push audit runbook mandatory for every repository the
consistency audit holds to the full conventions, and give an
adopting repository something better to start from than somebody
else's file. Three things have to be true together: the requirement
has to exist, the common wording has to stay comparable across
adopters, and the per-project parts have to be genuinely free to
differ.

The plan deliberately does **not** attempt a single canonical
runbook. The `push-audit` criterion exists because these files
drifted independently in each repository -- several still told the
documentation reviewer that "`README.md` reflects any new features",
the exact feedback loop that bloats READMEs. Declaring reference
*files* and telling each repository to sync with the nearest one
reinstates that failure with nothing comparing them, because the
audit compares blocks and not files. What this plan adds is
therefore skeletons that are explicitly starting points and never
byte-compared, plus more shared blocks so that more of the common
wording is version-checked rather than copied.

It also does not decide the shape of any individual runbook's blast
radius section. development#232's argument stands: `development`'s
runbook is written for a repository whose defects break twenty
other repositories quietly, and that is the wrong question to ask of
an image build host. No skeleton can supply that paragraph.

Out of scope: the seven partially-scoped repositories, which phase 6
rules on without writing their runbooks; archiving decisions for the
four dormant ones; and any change to what the fourteen required
blocks say.

## Open questions

1. **Does `kerbside-patches` want a runbook at all?** It stages
   patches for upstream projects rather than shipping software, and
   most of the runbook's questions assume code under review in this
   organisation. Its `not_python` override already says it is not
   shaped like the rest. *Default if nobody answers:* it gets one,
   on the flat skeleton, with its code-quality section replaced by the
   question the repository actually has -- whether a staged series
   is mailable by accident, and whether its `config.yaml`
   disposition and human `Signed-off-by` discipline still hold. If
   answered 'no', record it as prose in `docs/audits/push-audit.md`
   with the repository still fully in scope, and drop 5c. **Do not
   reach for `only_checks`.** It is an allowlist, not an exclusion:
   `run_all()` reports every check *not* in the list as
   `not_applicable`, so exempting `kerbside-patches` from one
   criterion means enumerating the other 82 of the 83 registered
   checks in `scripts/audit/repo.py` and naming that same list again
   in the partial-scope paragraph of `docs/audits/README.md`, which
   `test_the_partial_scope_paragraph_matches_the_overrides` holds to
   exact equality against the overrides and also rejects any id not in
   the registry. Two consequences outlast the edit: every criterion
   added afterwards is silently `not_applicable` for the repository
   until somebody remembers to extend the list, and the repository
   leaves fork-lane scope entirely, which `AGENTS.md` defines as the
   matrix less the repositories `only_checks` names -- more than the
   snapshot refresh the `fork-lane-reconciliation` hook would
   otherwise ask for. Prose costs a paragraph and freezes nothing.
2. **Does `cloudgood` need a third skeleton?** It carries
   `is_docs_only`, which eight criteria already branch on, and a
   docs-only repository has no test review and no build
   verification to do. *Default:* a third `docs` skeleton, rather
   than a flat skeleton with half its sections marked not
   applicable, because a section nobody can act on is a section
   people learn to skip.
3. **Does the criterion flip before or after the rollout?** Flipping
   first files nine issues that the rollout then closes, which is
   how every other criterion here has been introduced. Flipping last
   means the fleet is never red. *Default:* flip first, because the
   issues are the work queue and a criterion that lands silently is
   one nobody notices has landed. Read this with decision 8, which
   qualifies it: phase 5 may run before any of the nine issues
   exists, so the queue is a backstop rather than the mechanism, and
   the cost of that is recorded there.
4. **Do the four dormant repositories get runbooks or archiving?**
   `reproducables` (2020), `sonobouy` (2024), `uefi-latency-guest`
   (2025) and `performance` (2021) are all unarchived and all
   outside the full conventions -- three narrowed to `security-policy`
   through `only_checks`, `performance` excluded outright. *Default:* phase 6 recommends
   archiving and does not write them runbooks, because a runbook for
   a repository nobody pushes to is a document nobody reads.
5. **Is `AGENTS.md` still the only reference surface?** The
   criterion checks that `AGENTS.md` names the file, and the
   `plan-push-audit-phase` block is what makes it run. A repository
   with no master plans -- `kerbside-client` has none -- has the
   reference without the trigger. *Default:* unchanged; the floor in
   `plan-push-audit-phase` (v5) covers a repository writing its first
   master plan, and widening the trigger is a separate plan.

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

**In this repository.** The same term is written twice: once in this
plan's own phase table, and once in the row the plan carries in
`docs/plans/index.md`. The index row is the whole-plan status, so it
only reaches `Complete` once every phase has been completed,
abandoned or superseded.

<!-- shared-block: plan-push-audit-phase v5 -->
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
- That phase audits the accumulated diff of every phase in the plan
  against the default branch, not the diff of the last phase alone.
  Auditing one phase at a time would miss what the phases did to
  each other -- the duplicated helper that only exists once phases
  three and six have both landed, the doc page that phase two made
  wrong and phase five never revisited.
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

**In this repository.** `PUSH-AUDIT.md` takes every diff command's
range from `AUDIT_RANGE`, written
`"${AUDIT_RANGE:-origin/main...HEAD}"` so that an unset variable
diffs `origin/main...HEAD` rather than the working tree, which on a
clean checkout is empty and passes every check over nothing. Phase 7
runs over a plan that has already landed, so it sets `AUDIT_RANGE`
first: the recorded `Merged` entries give the range, read as
`<first>^..<last>` for a direct landing, after a `git fetch origin`.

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

### Phases

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Sync the thirteen existing runbooks | In progress | Landing table in phase 1 |
| 2. Promote the structural prose into shared blocks | Not started | |
| 3. Skeletons and mechanical appendices | Not started | |
| 4. Flip the criterion | Not started | |
| 5. Roll out to the nine | Not started | |
| 6. Rule on the seven partially-scoped repositories | Not started | |
| 7. Push audit | Not started | |

**A sweep phase's `Merged` cell carries a pointer, not the landings.**
Phases 1, 2d and 5 land roughly thirty-six pull requests in other
repositories, and `plan-push-audit-phase` wants each recorded as
`<repo> <sha> (#pr)`. Fourteen entries in one table cell is not a
record anybody reads, and phase 7 is the consumer that cannot do
without it. So each sweep phase's cell names the per-phase landing
table in that phase's execution notes -- the shape the block already
sanctions for a reconstructed record -- and phase 7 reads the table
rather than the cell. A phase that lands as a single pull request in
this repository still records its own merge commit in the cell.

### Decisions the plan takes

**Audit-week constraint.** Steps 2b-2d land inside one audit week,
since the other thirteen runbooks are non-compliant from 2b's merge
until 2d's pull requests merge. If they straddle a Sunday run the
*Recently enforced* entry is the accepted cost, and phase 4 does not
start until 2d has merged.

1. **The block set does not fork.** Every runbook, on every
   skeleton, carries the same fourteen required blocks. This binds
   the fourteen standards blocks only; the structural blocks
   phase 2 promotes are either required of every runbook or not
   required of any (see 2b), never required of some and not others. A
   block that is not required is still version-checked wherever it is
   embedded, so a bump costs a resync of its adopters and nothing in
   the repositories that do not carry it. A skeleton chooses the
   structure around them and the mechanical commands inside wave 1; it
   never chooses which standards apply.
2. **Skeletons are never byte-compared.** `templates/push-audit/` is
   a starting point, and no criterion reads it to judge an adopter.
   This is the opposite of `templates/source-size-ratchet/`, whose
   script the audit compares byte for byte, and the difference is
   stated in the template README so the next person does not
   "fix" it.
3. **The structural prose becomes blocks instead.** Anything
   genuinely common that is currently duplicated free prose -- how
   the runbook is invoked, what the waves are, the management
   checklist -- is promoted to a shared block, because that is the
   only mechanism here that notices drift.
4. **The criterion flips before the rollout** (open question 3).
   The nine issues are filed by the first scheduled run after phase 4
   merges, and phase 5 does not wait for it: see decision 8 for what
   that means for the closing stanzas.
5. **Phase 1 lands before phase 4.** Thirteen repositories are
   already non-compliant on the next run; adding nine more in the
   same week makes one queue out of two unrelated failures. This
   accepts two sweeps of the same fourteen repositories, phase 1 and
   2d, roughly thirty-six cross-repository pull requests in all with
   phase 5: folding 1c/1d into 2d would halve the churn but leave
   thirteen red runbooks red until phase 2 finishes, and those
   repositories are already failing on a rule they were told about.
6. **`push-audit`'s issue title does not change.** It is the
   fleet-wide idempotency key, so renaming it orphans every open
   issue for the check across the fleet. `FROZEN_ISSUE_TITLES` holds
   it and stays untouched.
7. **This plan does not edit the audit matrix.** No repository is
   brought into full scope, because that fails every other criterion
   at the same time and is its own piece of work. Phase 6 records
   decisions about the seven. Narrowing a repository through
   `only_checks` is permitted where an open question settles that way,
   with a stated reason -- but it is not the one-line tool it looks
   like. It is an allowlist of 83 check ids maintained in two files
   under an equality test, and it freezes the repository's scope
   against every future criterion, so a decision to exempt one
   criterion is recorded as prose unless the repository really does
   belong on a narrow list (open question 1).
8. **This plan sweeps the fleet by hand rather than letting the
   scheduled run file the queue.** `templates/shared-blocks/README.md`
   says nothing sweeps the fleet afterwards, and that still governs
   enforcement-only changes. Phase 1 is the exception: thirteen
   runbooks are already red, so waiting buys only a longer queue, and
   2d and 5 follow the same route so the fleet moves in one audit
   week. Phase 5 therefore may run before any of the nine issues
   exists: 5a-5c close an issue only if one is already open, and
   otherwise leave the closing stanza out, and 5d checks that
   `--dry-run` shows nine closures-or-no-issues. The cost is that
   phase 7 cites the landing-time audits instead of auditing every
   diff itself. The exception to the README's rule is landed by 1b,
   in its own pull request against this repository or in the
   planning pull request, in either case merged before the first
   sweep pull request opens and not after the second; 3d records
   that it has already landed rather than asking for it again.

### Phase 1: Sync the thirteen existing runbooks

Planned at medium effort. A documentation sweep with a worked
example already in the tree is what this repository's
planning-effort note calls medium, and nothing in the phase changes
what a criterion means or reaches `audit-manage-issues.py` other
than to read its `--dry-run` output.

**What the survey found (2026-12-26), and the three things it
changes.** The fleet measurement holds: the twelve are the twelve,
`divergulent` needs `evidence-controls` and `source-file-size` v3,
and `development` comes back with nothing missing and nothing
stale, which is the positive control this phase asked for. The step
mechanics are where it fails, and the corrections are made here
rather than carried.

* **The five-item floor was the wrong instrument.** The steps cited
  the checklist in `plan-push-audit-phase` v5, but that checklist
  sits under "A repository with no `PUSH-AUDIT.md` still carries
  the phase"
  (`templates/shared-blocks/plan-push-audit-phase.md:67`), and the
  same paragraph says not to borrow another repository's runbook
  (`:75`). All thirteen targets have a runbook. What governs them
  is `:40`: a phase landing in another repository "is audited
  against that repository's default branch, as part of the pull
  request that lands it". The instrument is that repository's own
  `PUSH-AUDIT.md`. The error was not confined to the steps -- the
  sentence they were told to land in
  `templates/shared-blocks/README.md` repeated it, and decision 8
  rests on that sentence -- so the steps and the sentence they
  dictate are both corrected, and phase 1 decision 1 below says what
  replaces it.
* **Only one of the four new blocks is a documentation block.**
  `docs/audits/push-audit.md:11-16` puts `readme-discipline`,
  `llm-doc-discipline`, `diagram-discipline`,
  `reading-guide-discipline` and `plan-phase-references` in the
  documentation-review section; of the four this phase adds, only
  `reading-guide-discipline` is among them. `log-context` belongs
  in the code-quality section (`:34`), `test-tooling-separation`
  beside `functional-test-coverage` (`:46`), `evidence-controls`
  beside that (`:51`). The brief said "the three documentation
  blocks", which would have filed a code-quality or test block
  under documentation review in twelve repositories at once.
* **The old 1d's verdict was unreachable.** Neither script takes a
  per-check filter: `audit-check.py` accepts `--repo-path`,
  `--repo-name` and `--github-org`, `audit-manage-issues.py`
  accepts `--results-dir` and `--dry-run`, and nothing else. A dry
  run therefore reports every criterion, which across the fourteen
  today is seventy-four issue creations, almost none of them this
  phase's. "The only issue movement is closures" is unreachable for
  any phase in any plan. 1e asks the answerable question instead.

Four smaller corrections, each carried into the briefs:

* **Fifteen repositories carry a `PUSH-AUDIT.md`; fourteen are
  audited for it.** `shakenfist/images` has one, and is narrowed to
  `eol-distro` and `security-policy`
  (`scripts/audit/repo.py:146-148`), so `push-audit` never runs
  against it. 1a now names it, because a measurement that finds
  fifteen files where the plan says fourteen reads as a broken
  measurement rather than as an out-of-scope repository.
* **`sfui` has no test-review section.** Its wave-2 subsections are
  `Design-system conformance`, `Code quality` and `Documentation
  review`, and `functional-test-coverage` sits inside Code quality.
  Decision 3 rules on where its two test blocks go.
* **`instar` has an open pull request on the same file.**
  instar#1193, "Re-sync the source size ratchet from its
  template.", replaces `source-file-size` v2 with v3 and rewrites
  the prose around it. Decision 4 sequences around it.
* **Surrounding prose states the v2 rule in several
  repositories, and it is right to.** `andris`
  `PUSH-AUDIT.md:105-109` and `teneral` `:124-127` say a file over
  1,500 lines may not grow without a stated reason, where the v3
  block says the entry plus 5% against a reviewed baseline, and 1a
  found the same in `actions`, `shakenfist` and
  `uncalibrated-sextant`. The first reading was that the sweep
  should correct those sentences. It should not, and 1a is the step
  that proved it: see the execution notes below. The instruction
  not to touch surrounding prose stands as originally written.

**Starting state, measured on each default branch on 2026-12-26.**
This is the record 1a was written to gather. It is here instead, so
1a verifies it against the remote and reports what has moved --
cheaper than gathering it twice, and a verification has a failure
mode a measurement does not. `base10` is `comment-proportion` v2,
`source-file-size` v2, `plan-references-in-code` v1,
`python-version-discipline` v1, `functional-test-coverage` v1,
`readme-discipline` v2, `llm-doc-discipline` v1,
`diagram-discipline` v1, `plan-phase-references` v1 and
`path-traversal-review` v1. "The four" is `log-context`,
`reading-guide-discipline`, `test-tooling-separation` and
`evidence-controls`. Line counts are whole-file, with the lines
inside markers in brackets.

| Repository | Lines | Blocks embedded | Missing | Stale |
|---|---|---|---|---|
| actions | 785 (290) | base10 | the four | `source-file-size` v2 |
| andris | 689 (290) | base10 | the four | `source-file-size` v2 |
| client-python-k3s | 410 (290) | base10 | the four | `source-file-size` v2 |
| development | 906 (398) | all 14, current | none | none |
| divergulent | 854 (370) | base10 and three of the four | `evidence-controls` | `source-file-size` v2 |
| hunkydory | 610 (290) | base10 | the four | `source-file-size` v2 |
| instar | 886 (290) | base10 | the four | `source-file-size` v2 (instar#1193 open) |
| kerbside | 734 (290) | base10 | the four | `source-file-size` v2 |
| occystrap | 368 (290) | base10 | the four | `source-file-size` v2 |
| ryll | 877 (290) | base10 | the four | `source-file-size` v2 |
| sfui | 426 (290) | base10 | the four | `source-file-size` v2 |
| shakenfist | 781 (290) | base10 | the four | `source-file-size` v2 |
| teneral | 798 (270) | base10, but `comment-proportion` and `readme-discipline` at v1 | the four | `comment-proportion` v1, `source-file-size` v2, `readme-discipline` v1 |
| uncalibrated-sextant | 604 (290) | base10 | the four | `source-file-size` v2 |
| *images (not audited)* | *2912 (270)* | *base10, but `comment-proportion` and `readme-discipline` at v1* | *the four* | *three, as teneral* |

No block carries wording drift at the version it claims, so this
phase adds and replaces blocks and repairs nothing in place.

**Phase 1 decisions.** Cited below as "phase 1 decision N"; a bare
"decision N" is the plan-level list.

1. **Each landing is audited with that repository's own
   `PUSH-AUDIT.md`, not with the five-item floor.** The audit runs
   before the pull request merges, with `AUDIT_RANGE` set to
   `origin/<default-branch>...HEAD` of the landing branch, after
   `git fetch origin` so the remote-tracking ref is current; the merge commit
   does not exist yet, so it is recorded in the landing table
   afterwards, beside the verdict.
   The minimum verdict set for a landing whose diff touches only
   markdown between block markers is wave 1 in full, plus one
   sentence per judgment wave saying why a markers-only diff answers
   it; running the judgment waves as sub-agents is not required, and
   1c, 1d and 2d cite this sentence. The sentence 1b
   lands in `templates/shared-blocks/README.md` says this, not the
   floor.
2. **The README sentence is its own step, landing before any sweep
   opens -- in its own pull request or, as 1b did, in the planning
   pull request.** It was bundled into the step
   that also opens twelve cross-repository pull requests, and that
   overloading is why the plan cited two different owners for it
   through four review rounds. 1b is now that sentence and nothing
   else; 1c sweeps the twelve. The cross-references elsewhere in
   this plan were corrected with the split.
3. **`sfui` gains no test-review section.** Its two test blocks go
   beside `functional-test-coverage` where that block actually is,
   inside `### Code quality`. The criterion's operative words are
   "beside `functional-test-coverage`" and "beside
   `test-tooling-separation`", it does not read section headings at
   all, and giving `sfui` a test-review section means moving
   `functional-test-coverage` and the prose around it -- a
   restructuring this phase forbids itself, in the one repository
   whose runbook is least like the rest. Whether `sfui` should have
   a test-review section is a real question and it is recorded as
   future work, not answered by a sweep.
4. **`instar` is swept last.** Its pull request opens only after
   instar#1193 merges, and then adds the four blocks alone, because
   #1193 brings `source-file-size` v3 and repairs the v2 prose. If
   #1193 is closed unmerged, `instar` takes the same change as the
   other eleven. If it is still open a week after the other eleven
   have landed, `instar` takes the same change as the other eleven
   and #1193 rebases onto it; until then `instar` waits: two pull
   requests editing the same region of one file to the same end is a
   conflict bought for nothing.
5. **No surrounding prose is corrected -- including prose stating
   the superseded size rule.** Those sentences describe their own
   repository's hook accurately: `HEADROOM_PERCENT` reached
   `templates/source-size-ratchet/source-size-ratchet.py` on
   2026-12-25 and none of the thirteen adopters has re-synced, so a
   runbook saying a baselined file may not grow is true of the
   script that repository actually runs. Rewriting it to match the
   v3 block would describe a hook the repository does not have.
6. **Each pull request closes its own repository's `push-audit`
   issue if one is open by then, and says nothing about it if not.**
   The scheduled run is `0 18 * * 0`; the last was 2026-12-20, so
   the next is Sunday 2026-12-27 and it will file about twelve of
   these before the sweep lands. Phase 1 does not race it. This is
   the same shape plan-level decision 8 gives phase 5, and the
   issues are the queue rather than the mechanism.
7. **`images` is recorded by name as out of scope.** An unexplained
   fifteenth runbook is the kind of thing a later reader fixes.

**Back brief gate.** Before 1b opens, propose the exact wording of
the `templates/shared-blocks/README.md` sentence and wait. It is
one sentence, it is cheap to propose and expensive to redo once
twelve pull requests cite it, and the plan has already recorded the
wrong justification for it once.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | low | sonnet | none | Verify the starting-state table in this section against each repository's default branch, rather than gathering it afresh: for each of the fourteen audited repositories confirm the whole-file line count, every embedded block name and version, the count of lines inside shared-block markers, and which of `PUSH_AUDIT_BLOCKS` is absent. Report what has moved since 2026-12-26 and nothing else. The positive control is `development`, which must come back with nothing missing and nothing stale; if every repository comes back clean the verification is wrong, because `log-context` and `reading-guide-discipline` became required on 2026-12-23, `test-tooling-separation` on 2026-12-24 and `evidence-controls` on 2026-12-25 (`docs/audits/push-audit.md:139-181`). `shakenfist/images` also carries a `PUSH-AUDIT.md` and is not one of the fourteen: `scripts/audit/repo.py:146-148` narrows it to `eol-distro` and `security-policy`, so `push-audit` never runs against it -- record it as out of scope and do not sync it. Also grep each of the fourteen for prose stating the superseded source-file-size rule ("may not grow without a stated reason", or any sentence asserting a 1,500-line ceiling without the 5% headroom or the reviewed baseline) and name every hit with its line, so the hits are on record rather than left to whatever a sweeping agent happens to notice. Do not fix anything. |
| 1b | low | management session | none | One paragraph amendment, back-briefed verbatim, against this repository, before any sweep opens, in its own pull request or in the planning pull request. `templates/shared-blocks/README.md` ("Nothing sweeps the fleet afterwards") says nothing sweeps the fleet afterwards; amend that paragraph with the exception this plan takes, which is that a change sweeping rather than waiting has every landing audited in its own pull request **with the receiving repository's own `PUSH-AUDIT.md`**, `AUDIT_RANGE` (where the runbook carries that variable) set to `origin/<default-branch>...HEAD` (after `git fetch origin`) before it merges. Do **not** write "under the `plan-push-audit-phase` floor": that checklist is for a repository with no runbook (`templates/shared-blocks/plan-push-audit-phase.md:67`, and `:75` forbids borrowing another repository's), and every repository this plan sweeps has one. This step owns that sentence and nothing else does; it carries no block copy and is not one of the twelve. The wording is gated on a back brief, so propose it and wait. Audit this landing with this repository's own `PUSH-AUDIT.md` in its own pull request and record the verdict in the landing table below. |
| 1c | medium | sonnet | worktree | Copy the blocks by hand between the existing markers -- `template-resync` refuses `shared-blocks` ("the README has no Files table, so it is not a template of whole files to copy", the operator-local `template-resync` helper), as `PLAN-comment-discipline.md:1414` records and its decision 2 (`:1468`) worked around for `actions` -- one worktree and one pull request per repository, for all twelve four-block-stale repositories: `actions`, `andris`, `client-python-k3s`, `hunkydory`, `instar`, `kerbside`, `occystrap`, `ryll`, `sfui`, `shakenfist`, `teneral`, `uncalibrated-sextant`. These are **not** the twelve wave runbooks of 2a. Open eleven of them in any order; `instar` is this step's last pull request (phase 1 decision 4): it carries only the four blocks if instar#1193 has merged, and the same change as the other eleven -- the four blocks plus `source-file-size` v3 -- if #1193 was closed unmerged or is still open a week after the eleven landed. Each pull request adds `log-context`, `reading-guide-discipline`, `test-tooling-separation` and `evidence-controls` verbatim from `templates/shared-blocks/`, and replaces `source-file-size` v2 with v3 (`instar` as above). Placement, from `docs/audits/push-audit.md`: `reading-guide-discipline` is the only one of the four that is a documentation block and goes in the documentation-review section (`:11-16`); `log-context` goes in the code-quality section beside `comment-proportion` and `source-file-size` (`:34`); `test-tooling-separation` goes beside `functional-test-coverage` (`:46`) and `evidence-controls` beside `test-tooling-separation` (`:51`). The destination headings differ by repository and the criterion does not read them, so find `functional-test-coverage`'s own marker and work outwards from it rather than matching a heading name: nine of these use numbered wave subsections (`### 2a. Code quality`, `### 2b. Test review`, `### 2c. Documentation review`), `client-python-k3s` and `occystrap` have no waves (`## Code quality`, `## Tests`, `## Documentation`), and `sfui` has no test-review section at all -- per phase 1 decision 3 its two test blocks go beside `functional-test-coverage` inside `### Code quality`, and no section is created. Do not pile the blocks at the end, and do not reflow or rewrite surrounding prose at all -- phase 1 decision 5 and 1a's execution notes. Every line the diff touches is between a pair of shared-block markers. `teneral` additionally takes `comment-proportion` v2 and `readme-discipline` v2, and its pull request body closes shakenfist/teneral#29. Each pull request closes its own repository's open `Consistency: Pre-push audit file` issue if one exists by then (phase 1 decision 6). Before opening each, check every copied block is byte-identical to its canonical copy rather than trusting the paste. Audit each landing with that repository's own `PUSH-AUDIT.md` in that pull request, with the minimum verdict set of phase 1 decision 1, `AUDIT_RANGE` set to `origin/<default-branch>...HEAD` after `git fetch origin` where the runbook carries that variable, and otherwise the equivalent range passed to each diff command by hand -- never the default working-tree diff -- before it merges, and report each verdict with the pull request number and, once merged, the merge commit, for the landing table in `development` (you cannot write it from this worktree). |
| 1d | medium | sonnet | worktree | The same for `divergulent`, which needs `evidence-controls` and `source-file-size` v3 only. Separate step because its runbook already carries thirteen blocks and an edit written for the four-block-stale repositories would add blocks it has. `evidence-controls` goes in `### 2b. Test review`, beside `test-tooling-separation`. Audit the landing as 1c does and report the verdict as 1c does. The pull request closes divergulent's open `Consistency: Pre-push audit file` issue if one exists by then (phase 1 decision 6), and every copied block is checked byte-identical to its canonical copy before opening. |
| 1e | low | sonnet | none | Runs only after 1b, 1c and 1d have all merged, including `instar`. Clone each of the fourteen audited repositories fresh at its default branch -- `main` for `actions` and `development`, `develop` for the other twelve -- and for each run `python3 scripts/audit-check.py --repo-path <clone> --repo-name <name> > <results>/<name>.json`, then record each clone's `push-audit` status from its JSON -- all fourteen must be `pass` -- and run `python3 scripts/audit-manage-issues.py --results-dir <results> --dry-run`. Neither script takes a per-check filter, so the dry run reports every criterion and most of its output is nothing to do with this phase: the question to answer is **whether any `push-audit` line is a creation or an update**, and the verdict is that every `push-audit` line is a closure or absent. Do not assert anything about the other criteria's lines beyond recording the count, and do not act on them. Then check, by script rather than by eye, that every block embedded in all fourteen runbooks is byte-identical to its canonical copy in `templates/shared-blocks/`, and confirm that every `PUSH-AUDIT.md` diff the sweep landed changes only shared-block regions, markers included (run `extract_shared_blocks()` over both sides of each diff and assert the non-block remainder is identical with runs of blank lines collapsed, since the separator between adjacent blocks belongs to the remainder). Record five verdicts in this section: (1) `push-audit` is `pass` for all fourteen; (2) the dry run has no `push-audit` creation or update; (3) every embedded block is byte-identical to its canonical copy; (4) every sweep diff changes only shared-block regions; (5) the count of other criteria's dry-run lines. The run needs an authenticated `gh` and network egress, and `error` verdicts on API-dependent criteria in a by-hand run are expected and not this phase's concern. |

**Landing table.** Phase 1's `Merged` cell points here, per the
sweep-phase note above. One row per pull request, filled as each
merges.

| Step | Repository | Merge commit | Pull request | Audit verdict |
|---|---|---|---|---|
| 1b | development | | | Wave 1 pass (`pre-commit run --all-files`, 2026-12-26); wave 2 not run as sub-agents -- see execution notes |
| 1c | actions | | | |
| 1c | andris | | | |
| 1c | client-python-k3s | | | |
| 1c | hunkydory | | | |
| 1c | instar | | | |
| 1c | kerbside | | | |
| 1c | occystrap | | | |
| 1c | ryll | | | |
| 1c | sfui | | | |
| 1c | shakenfist | | | |
| 1c | teneral | | | |
| 1c | uncalibrated-sextant | | | |
| 1d | divergulent | | | |

The rows are written by phase 2's first commit under the close-out
rule (a phase is closed out in the first commit of the next phase),
from the pull requests the 1c and 1d sub-agents report; they cannot
write them, because they work in the receiving repository's worktree
and this table is in `development`, and 1e runs before the
close-out commit. Definition of done item 7
is therefore satisfied by that commit, not by phase 1's own branch.

**Execution notes** (2026-12-26, AEDT).

*Back brief.* Both gates answered on 2026-12-26. The
`templates/shared-blocks/README.md` sentence lands as drafted, in
three sentences rather than one, keeping the clause that says the
`plan-push-audit-phase` checklist is not the instrument. Permission
given to open 1b and all thirteen sweep pull requests in this run.

*1b was done in the management session, not by a sub-agent.* This
is a deliberate exception to `subagent-execution-model`, admissible
because a back-briefed verbatim sentence leaves no implementation
judgment to delegate. The row records a management session rather
than a sub-agent. The sentence's
wording was gated on a back brief and approved verbatim, so handing
it to an agent buys a chance of paraphrase and nothing else; it was
pasted here and audited here. It lands on the phase branch rather
than a branch of its own, which is still "its own pull request
against this repository" in the sense decision 8 means -- not a
sweep branch, and merged before the first adopter's pull request
opens.

*1b's audit verdict.* What exists is wave 1 of this repository's runbook:
`pre-commit run --all-files` passes on the phase branch, which
covers lint and every suite. Wave 2 was not run as sub-agents: the
change is one README paragraph, plan prose and one test case in
`scripts/tests/test_plan_documents.py` that pins the paragraph, with
no workflow and no criterion touched; the test is a document tripwire
with no production surface, which is why it did not warrant the
judgment waves. The automated review of the
branch is not that audit and is not counted as one. Merge commit
and pull request number are filled when it merges.

*1a found nothing moved and one thing wrong with the plan.* All
fourteen audited repositories match the starting-state table on line
count, embedded blocks, versions and missing set; `development` is
clean, which is the positive control. Default branches are as
recorded. `images` is still narrowed to `eol-distro` and
`security-policy` and was left alone.

*Why the sweep does not correct the size-rule prose.* 1a was asked for the list of prose
sentences stating the superseded size rule, so that the sweep could
correct them from a list. It produced the list -- `actions:117-118`
and `:403-405`, `andris:105-109`, `:232-235` and `:349-352`,
`shakenfist:388-391`, `teneral:124-127`,
`uncalibrated-sextant:254-257`, with `instar:412-414` already
handled by instar#1193 -- and also the reason not to use it.
`HEADROOM_PERCENT = 5` reached
`templates/source-size-ratchet/source-size-ratchet.py` on 2026-12-25
(`8fa659d`, the same series as `961629d`, which cut
`source-file-size` v3). All thirteen adopters carry
`tools/source-size-ratchet.py` and none of them carries headroom, so
a runbook sentence saying a baselined file may not grow describes the
hook that repository actually runs. Correcting it to the v3 wording
would have replaced thirteen true sentences with false ones, in the
one document an operator reads immediately before pushing. The
sweep therefore changes only shared-block regions, as the step
originally said.

*A second fleet sweep is coming over the same thirteen
repositories.* The audit last ran 2026-12-20, before headroom
existed, so only instar#1155 and kerbside-patches#2165 are flagged
today. The run on 2026-12-27 will file roughly thirteen
`Consistency: Source size ratchet` issues, and fixing each means
re-syncing the script and the prose together, which is what
instar#1193 does. That sweep is the one that makes the prose true,
and it is not this plan's. Phase 1 does not wait for it: a diff
confined to block markers rarely conflicts with a script-and-prose
re-sync, and `instar`, the one repository where the two overlap
today, is already sequenced last by phase 1 decision 4.

*Also on the same file.* development#642, "Retire the retest and
test drift templates", merged at `705a1ff2` and touched
`PUSH-AUDIT.md` outside every block marker; no collision remains.

**Definition of done.**

1. `python3 scripts/audit-check.py --repo-path <clone> --repo-name
   <name>` reports `push-audit` as `pass` for all fourteen audited
   repositories, run against clones freshly made from their default
   branches.
2. Every block embedded in those fourteen runbooks is byte-identical
   to its canonical copy in `templates/shared-blocks/`, checked by a
   script whose output is recorded, not by reading the diffs.
3. `audit-manage-issues.py --results-dir <results> --dry-run` over
   those results contains no `push-audit` creation and no
   `push-audit` update. Lines for other criteria are counted and
   ignored.
4. shakenfist/teneral#29 is closed, and every other
   `Consistency: Pre-push audit file` issue open when its repository's
   pull request body was written is closed by that pull request. An
   issue filed by the 2026-12-27 scheduled run is closed either by an
   edited body or by the next scheduled run once `push-audit` passes.
5. Every `PUSH-AUDIT.md` diff in the sweep changes only shared-block
   regions, markers included, and blank lines separating two such
   regions. `extract_shared_blocks()` over both sides of each landing
   leaves a non-block remainder that is identical once runs of blank
   lines are collapsed -- the separator between adjacent blocks is part
   of the remainder, so a byte comparison fails on every landing that
   adds a block. This is the mechanical form of phase 1 decision 5,
   checkable where "no prose was reflowed" is not.
6. `templates/shared-blocks/README.md` contains the exception sentence
   exactly once, inside the "Nothing sweeps the fleet afterwards"
   paragraph. That paragraph says the `plan-push-audit-phase`
   checklist is not the instrument, rather than citing it as one.
7. Once phase 2's first commit has closed this phase out, the landing
   table above has a merge commit, a pull request number
   and an audit verdict in every row, which is what phase 7 reads
   instead of re-running fourteen audits.

**The risk.** The way this phase fails is by pasting a block into
the wrong place in eleven repositories at once, or by pasting a
copy that is not quite canonical. The second is loud: `PushAudit.run()`
calls `validate_shared_blocks`, which compares each embedded block
with its canonical copy modulo trailing whitespace and fails the
criterion on the next scheduled run, in the repository pasted
into. The first is silent, because the criterion reads marker names
and versions and never the section. The mitigations are in the briefs
and in the definition of done rather than in the criterion: 1c works
outwards from `functional-test-coverage`'s marker instead of
matching a heading, and 1e compares every embedded block against
its canonical copy by script across all fourteen, which turns the
loud failure into one caught here rather than by the weekly run. The
tripwire for this repository alone (development#518) is not built
until phase 2c. The other
risk is smaller and worth naming: eleven pull requests opened in
one afternoon against repositories other people are working in.
1a reports what each default branch has done since the measurement,
and the survey found only `instar` with an open change to the same
file.

### Phase 2: Promote the structural prose into shared blocks

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | Read all twelve wave runbooks -- `actions`, `andris`, `development`, `divergulent`, `hunkydory`, `instar`, `kerbside`, `ryll`, `sfui`, `shakenfist`, `teneral`, `uncalibrated-sextant`, which is **not** the twelve four-block-stale repositories 1c and 1d sweep -- and find the prose that is genuinely common: the "How to use this template" and "Two ways this runbook is invoked" preambles, the wave definitions, and the management-session checklist. Produce a diff-backed report saying, for each candidate, how many of the twelve wave runbooks carry it, how far the wordings have already diverged, and whether the divergence is project-specific content or drift. A candidate only becomes a block if the divergence is drift. Do not write any block yet; this step decides what phase 2b writes, and getting it wrong freezes the wrong wording into fourteen repositories. |
| 2b | high | opus | none | Write the blocks 2a justifies -- expected to be `push-audit-invocation`, `push-audit-waves` and `push-audit-management-checklist`, but 2a's report governs the list and the names. Each goes in `templates/shared-blocks/<name>.md` at v1, wrapped at 70 columns or fewer as the block README requires, markers included and filename matching the block name. Add to `PUSH_AUDIT_BLOCKS` in `scripts/audit/checks/plans.py` only the blocks that are unconditional (`push-audit-invocation` plausibly is): that list is flat and `PushAudit.run()` hands it to `validate_shared_blocks` for every repository, and there is no per-repository requirement mechanism. Wave-shaped blocks (`push-audit-waves`, `push-audit-management-checklist`) are written and offered in the wave skeleton but are not *required* (not added to `PUSH_AUDIT_BLOCKS`), because that would fail the flat pair for lacking a wave; they are still version-checked wherever embedded; building conditional requirement would be a new concept in the criterion and is out of scope. Each block added to the list goes **and** to the required-block list in `templates/shared-blocks/README.md` and to `docs/audits/push-audit.md`, because a block required by the check but absent from its spec page files a fleet issue naming something the page never mentions, and a test asserts the two agree. Add a *Recently enforced* entry to `docs/audits/push-audit.md` dated the day the phase lands, saying every other repository with a runbook is non-compliant from the next run and the fix is a verbatim copy. Commit order within the branch: canonical block, then this repository's embedded copy, then the `PUSH_AUDIT_BLOCKS` entry. Embed each new required block in this repository's own `PUSH-AUDIT.md`, in the section `docs/audits/push-audit.md` names for it, in the same pull request -- the same rule 2d applies to the fleet -- so this repository does not fail its own criterion between 2b and 2d. Add a fixture attribute and a tuple entry in `PushAuditTest.setUp` for each block added to `PUSH_AUDIT_BLOCKS`, and no fixture for the wave blocks, because `test_the_fixture_covers_every_required_block` compares the fixture directory with `PUSH_AUDIT_BLOCKS` for exact equality. Extend `scripts/tests/test_plans.py` with a case per new required block, Nothing today guards a spelled-out count for this set: `templates/shared-blocks/README.md` lists the fourteen names in one bullet without counting them, and the only counting test, `MergeProcessRequiredBlocksTest.test_merge_process_blocks_are_listed_and_counted_in_both_readmes`, is specific to the merge-process blocks and that template's own README. So add the count and the guard together -- a spelled-out count for the `PUSH-AUDIT.md` required set in `templates/shared-blocks/README.md`, and an extension of that test to cover `PUSH_AUDIT_BLOCKS` the way it covers `MERGE_PROCESS_BLOCKS` -- or add neither. The list-membership guards (`test_every_required_block_is_named_in_the_blocks_readme` and the spec-page equivalent) do fire, so nothing breaks silently either way; what must not happen is citing a count guard that stays green. |
| 2c | medium | sonnet | none | Add the tripwire development#518 asks for, which this phase is the reason to stop deferring: in `scripts/tests/test_plan_documents.py` (where `scripts/tests/test_hooks.py` requires document tripwires to live), for each name in `plans.PUSH_AUDIT_BLOCKS`, extract that block from this repository's own `PUSH-AUDIT.md` (including the unmeasured wave blocks wherever embedded; the skeleton half does not exist yet and is added by 3a) and assert it equals the canonical copy, version marker included, modulo trailing whitespace as `validate_shared_blocks` does. Also assert that every plan the index records a non-terminal status for carries the per-repository paragraph that follows the `plan-push-audit-phase` block, using the same non-terminal carve-out as `plan-audit-phase`: `PlanRunbookParagraphTest` skips plans without it, so a plan that omits the paragraph is exempt from the range check. Without it a block added in 2b can be bumped here and left un-embedded, and the only thing that notices is the weekly fleet audit filing an issue against this repository -- which is precisely how the four blocks phase 1 is cleaning up got out of step. Close development#518 from the pull request body. Sequencing: see the audit-week constraint under *Decisions the plan takes*. |
| 2d | medium | sonnet | worktree | Re-sync all fourteen runbooks with every block 2b added to `PUSH_AUDIT_BLOCKS`, one pull request each, replacing hand-written equivalents rather than adding beside them, and additionally offer `push-audit-waves` and the management checklist to the twelve wave runbooks only. The two flat runbooks (`client-python-k3s`, `occystrap`) take the required blocks but not those two; they are not in `PUSH_AUDIT_BLOCKS` (2b), so nothing requires them of the flat pair. Do not force the flat pair into waves. Audit each landing with that repository's own `PUSH-AUDIT.md`, in its own pull request, with the minimum verdict set of phase 1 decision 1, `AUDIT_RANGE` set to `origin/<default-branch>...HEAD` after `git fetch origin` where the runbook carries that variable, and otherwise the equivalent range passed to each diff command by hand -- never the default working-tree diff -- before it merges, and record the verdict in this plan's execution notes. Every one of the fourteen has a runbook, so the `plan-push-audit-phase` five-item floor is not the instrument here. |

### Phase 3: Skeletons and mechanical appendices

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Create `templates/push-audit/` with `wave/PUSH-AUDIT.md` and `flat/PUSH-AUDIT.md`, plus `templates/push-audit/docs/PUSH-AUDIT.md` if open question 2 is answered as defaulted. Each is a complete runbook with every required block embedded verbatim, every project-specific passage reduced to a marked placeholder, and a blast-radius section that is a placeholder with instructions and never prose to keep. Write `templates/push-audit/README.md` saying what to substitute, which skeleton to pick and on what evidence, and, in `docs/templates.md`'s vocabulary, how drift in copies is caught: drift in the shared blocks is caught by the `push-audit` criterion in each adopter's own `PUSH-AUDIT.md` and by the 2c tripwire in the skeletons themselves; everything outside a block is per-repository by decision and deliberately not compared, because the structure and mechanical commands are project-specific. This is the opposite of the ratchet template beside it, and the README says so. The skeletons enter whole-file human review scope (`.vscode/review-scope.toml` includes `*.md`), so they want a review session of their own; the by-hand judgement in the success criteria is not that review. Extend the 2c tripwire to cover every `templates/push-audit/*/PUSH-AUDIT.md` and to assert that at least one was found, so the loop cannot pass over an empty glob. Per skeleton it asserts, before comparing any wording, that the set of embedded block names is a superset of `PUSH_AUDIT_BLOCKS`, so a missing block fails as missing rather than passing as uncompared. Judge the content as the code it will become in nine other repositories: no path that exists only here, placeholders consistent between skeletons. |
| 3b | high | opus | none | Both skeletons hold their diff range in one `AUDIT_RANGE` variable, as this repository's runbook does, and carry the warning that goes with it. This is development#616 and development#631 reaching the skeletons before the skeletons reach nine repositories: an unqualified `<branch>...HEAD` has two failure modes, a stale local branch ref that silently widens the audit and -- against work that has already merged -- an empty range that reads as a clean audit rather than as no audit, and `A..B` excludes `A`, so a direct landing is read as `<first>^..<last>`. A runbook written without this is born with the defect, and a skeleton is the one place to fix it once rather than nine times. Say in `templates/push-audit/README.md` that the range is the first thing to check in an adopted copy. Parameterise `PushAuditRunbookRangeTest` and `PushAuditRunbookPathspecTest` over the root `PUSH-AUDIT.md` plus every `templates/push-audit/*/PUSH-AUDIT.md`, asserting the glob matched at least one skeleton (the empty-glob guard 3a specifies), so a skeleton with a bare range or an option after `--` fails here rather than in nine adopters. `PushAuditRunbookPathspecTest.test_every_git_command_is_found` asserts `assertEqual(15, len(self._commands()))`, a count specific to the root runbook and the guard against an empty list: keep it as a per-file expected count (root 15, each skeleton its own, read off the skeleton) alongside a per-file `assertGreater(len(...), 0)`, and never delete or loosen it to go green. `_commands()` takes a path for this; `PushAuditPlanReferenceGrepTest` deliberately stays on the root file only. Do not attempt to resolve the contradiction development#631 reports between the shared block and the runbooks -- that is its own issue and phase 7 will meet it; carry the runbook's rule and note the conflict. |
| 3c | medium | sonnet | none | Add `templates/push-audit/mechanical/` with one appendix per language family the nine span -- python, rust, node, docs-only, and patches-for-upstream if open question 1 is answered as defaulted -- each giving the wave-1 command set and greps for that family, including the `plan-references-in-code` grep adapted to its comment syntax and file extensions. These are fragments to paste into a skeleton's wave 1, not whole documents. Add one case per appendix to `scripts/tests/test_plan_documents.py`, mirroring `PushAuditPlanReferenceGrepTest`: a fixture file in that language with a plan reference in a comment must match, and one under a plans directory must not. Keep the Python family's commands consistent with what the fleet's Python repositories actually run (`tox`, `stestr`, `pre-commit`), read off their `tox.ini` rather than assumed. |
| 3d | medium | sonnet | none | Document the whole thing where a human will find it: `docs/templates.md` (written as the third shape with a skeleton, not a fourth: the same criterion and regions as `templates/merge-process/`, the difference being that an adopter starts from a file nothing compares; rewrite the page's 'ships no document' clause so the shape is defined by where drift is caught, inside delimited shared-wording regions in each adopter's own file, with two members, one shipping no document and one shipping a skeleton nothing compares -- and contrasted with `templates/source-size-ratchet/`), `templates/shared-blocks/README.md` (its 'Updating a block' procedure gains the skeleton copies and the 2c/3a tripwire that fails when they are not re-copied. Its 'Nothing sweeps the fleet afterwards' paragraph is **not** touched here: 1b already amended it with the exception, and re-adding the sentence is the failure this instruction used to invite. Read the paragraph first; if the sentence is absent, 1b did not land and that is the finding), an entry for `templates/push-audit/` in `README.md`'s `## Templates` list, a section in `docs/consistency-audits.md` under the push-audit criterion's neighbours explaining the skeletons and the block set, and the summary-and-link in `README.md` if the documentation links changed. `.claude/skills/standards-alignment/SKILL.md` gains a step in its Recommended order, before 'Add the repo to the audit matrix', that picks a skeleton from `templates/push-audit/README.md`, fills in the blast-radius section and adds the `AGENTS.md` reference. `AGENTS.md` changes only if a convention changed -- adopting a skeleton is one, so a line is likely warranted, and it must be a line and not a transplanted explanation. `ARCHITECTURE.md` does not change: no component moved. |

### Phase 4: Flip the criterion

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | high | opus | none | In `scripts/audit/checks/plans.py`, make `PushAudit.run()` (the skip is in `PushAudit.run()`) fail rather than skip when neither `PUSH-AUDIT.md` nor `PUSH-TEMPLATE.md` is present, with a finding that names the skeletons and `templates/push-audit/README.md` as the fix. Change `PushAudit.template` from `templates/shared-blocks/` to `templates/push-audit/` and edit the `FROZEN_METADATA` line in `scripts/tests/test_metadata.py` deliberately, so the `**Template:**` line, which `build_issue_body()` renders for every failing repository, points at the skeleton README. That moves the link fleet-wide, including the thirteen stale-block repositories, for whom the README is the wrong destination: have `templates/push-audit/README.md` link `templates/shared-blocks/README.md` prominently, and keep the per-block detail strings naming `templates/shared-blocks/<name>.md`. Keep `id`, `issue_title` and `spec` exactly, so `FROZEN_ISSUE_TITLES` and `FROZEN_CHECK_ORDER` do not move and no open issue is orphaned fleet-wide. Rewrite the docstring: the sentence "whether every project should have one is a separate decision" is now false and is the thing a future reader will trust. Keep the unreadable-file branch ahead of the new failure, so an unreadable file still fails as an unreadable file rather than as an absent one, and keep the legacy-name handling. Extend `scripts/tests/test_plans.py`: absent file now fails and names the fix; unreadable file still fails with the unreadable reason; a readable file beside an unreadable legacy copy is still audited. Run `mutation-check` on the new branch, each mutant under `timeout`. |
| 4b | medium | opus | none | Rewrite the places that state the old policy as policy. `docs/audits/push-audit.md`: its hand-written `## Template` section (no test compares it with the check's attribute) and its fix-instruction paragraph, which says to copy blocks from `templates/shared-blocks/`, follow the new template; the "Repositories with no pre-push audit file are N/A" paragraph becomes the requirement, with the reasoning from this plan's *Mission* -- why the block set does not fork and why skeletons are not compared -- and a *Recently enforced* entry dated the landing day naming the nine. `docs/audits/README.md`: the `private-ci` partial-scope paragraph says `push-audit` has "no `PUSH-AUDIT.md` to read until that changes"; `test_the_partial_scope_paragraph_matches_the_overrides` compares check ids only, so it will not notice the stale reasoning. `scripts/audit/repo.py`: the `private-ci` comment says `push-audit` is excluded because it "would be a no-op either way", which stops being true here; rewrite it to the narrowest true reason -- `private-ci` is outside the conventions and this plan does not move it in, with phase 6a's ruling cited as where that is decided -- and say what the `plan-history-in-source` pairing now means. 6a updates the comment only if its ruling differs. Also update the `push-audit` line at `docs/audits/README.md:277` to "Every repository held to the full conventions carries a PUSH-AUDIT.md, with versioned shared blocks and an AGENTS.md reference". Keep the README edits inside the partial-scope paragraph and that line, never touching the phrases `audit/scope.py` splits on, and run `AuditScopeIsStatedOnceTest` and `audit-check.py --repo-path . --repo-name development` for `scope-coverage` before accepting the step. Check whether `docs/consistency-audits.md` or `templates/shared-blocks/README.md` restate the N/A rule anywhere, and fix what does. |
| 4c | high | opus | none | Measure the fleet effect with the before-and-after procedure in `docs/consistency-audits.md`: `tools/audit-snapshot.sh` before 4a and `--diff` after 4a and 4b have merged, against fresh clones of the matrix, with `audit-manage-issues.py --dry-run` only. Predict first, then check: exactly nine repositories newly fail `push-audit` and get an issue -- `agent-python`, `client-python`, `client-python-ova`, `clingwrap`, `cloudgood`, `kerbside-client`, `kerbside-patches`, `library-utilities`, `visual-digest-rust`; the fourteen that have a runbook do not move; no repository held to `only_checks` moves at all. A tenth repository failing, or any movement in a criterion other than `push-audit`, stops the phase. Record the table in this phase's execution notes. |

### Phase 5: Roll out to the nine

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | medium | opus | worktree | One worktree and one pull request per repository, for the six Python ones: `agent-python`, `client-python`, `client-python-ova`, `clingwrap`, `kerbside-client`, `library-utilities`. Pick the skeleton from the evidence in `templates/push-audit/README.md` rather than by preference, substitute the mechanical appendix for the repository's own commands read off its `tox.ini` and `.pre-commit-config.yaml`, write the blast-radius section from what the repository actually does -- not from `development`'s -- and add the `AGENTS.md` reference the criterion checks for, saying when to run it and not only that it exists. Close that repository's `Consistency: Pre-push audit file` issue from the pull request body if one is open; if none exists yet, leave the closing stanza out (decision 8). Do not copy another repository's runbook. Audit this landing against the repository's default branch in its own pull request, under the five-item floor in `plan-push-audit-phase` -- the floor applies here, and only here, because the repository has no runbook on its default branch until this pull request creates one -- and record the verdict in this plan's execution notes. |
| 5b | medium | opus | worktree | The same for `visual-digest-rust` on the rust appendix, and for `cloudgood` on whatever open question 2 settled. Audit this landing against the repository's default branch in its own pull request, under the five-item floor in `plan-push-audit-phase` -- the floor applies here, and only here, because the repository has no runbook on its default branch until this pull request creates one -- and record the verdict in this plan's execution notes. |
| 5c | high | opus | worktree | The same for `kerbside-patches`, which open question 1 says is the one whose questions have to be rewritten rather than substituted. Read `~/.claude/CLAUDE.md`'s "Sending things upstream" and the repository's own `upstream/<project>/` layout first: the review questions here are whether a staged series could be mailed by accident, whether each project's AI-assistance policy is recorded before the patch was written rather than after, and whether a human `Signed-off-by` is correctly absent. Its runbook is the one in this plan a reviewer should read closest. Audit this landing against the repository's default branch in its own pull request, under the five-item floor in `plan-push-audit-phase` -- the floor applies here, and only here, because the repository has no runbook on its default branch until this pull request creates one -- and record the verdict in this plan's execution notes. |
| 5d | medium | sonnet | none | Confirm all nine pass, with `audit-manage-issues.py --dry-run` showing each as a closure or as having no open issue (never a new filing), and report how many of each. Run the byte-identity check from the success criteria as a script: for all twenty-three adopted runbooks (the fourteen existing and the nine new), remove each shared-block region using `extract_shared_blocks()` in `scripts/audit/text/shared_blocks.py`, which returns `block_text` per block, hash the remainder, and report every collision and the count of files compared. Prove it first with a positive control: two copies of one skeleton must collide before substitution. Do not commit a regenerated `docs/audits/compliance.md`: confirm instead that the next scheduled run regenerates it with the nine moved verdicts, and that no `consistency-audit` marker block has been added to a criterion page. |

### Phase 6: Rule on the seven partially-scoped repositories

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | high | opus | none | Write the ruling for each of `divergulent-reviews`, `homebrew-tap`, `images`, `private-ci`, `reproducables`, `sonobouy` and `uefi-latency-guest`, as a comment on development#232 and as prose in `docs/audits/push-audit.md` saying which repositories the requirement reaches and why the others are outside it. `images` (shakenfist/images#85) and `private-ci` (shakenfist/private-ci#269) have issues open already and development#232's original argument covers them: say whether this plan writes their runbooks or leaves them to those issues, and do not quietly do both. For the four dormant ones -- `reproducables`, `sonobouy`, `uefi-latency-guest` and `performance` -- recommend archiving, with each repository's last push date (`performance` is excluded outright rather than partially scoped, so it gets no partial-scope ruling, only the archiving recommendation), and leave the archiving itself to Michael -- it is not a change this plan makes. |
| 6b | medium | sonnet | none | Close out development#232 if 6a settled everything it asked, or leave it open with a comment saying exactly what is left. Do not use a `Fixes` or `Closes` keyword in any commit body for it unless the intent really is to close it on merge: the keyword closes the issue even where the surrounding sentence says the fix is not claimed. |

### Phase 7: Push audit

Run `PUSH-AUDIT.md` over every landing this plan records in the
`Merged` column, reading each as `<first>^..<last>` where a phase
landed directly, and cite, rather than re-run, the audits that steps
1c, 1d, 2d and 5a-5c record for their own landings in the other
repositories, as `plan-push-audit-phase` requires; this repository's
own runbook applies to the phases that landed here. File findings as
issues rather than fixing them in the audit, and close this phase out
in its own pull request, which is the one row permitted to omit the
`Merged` cell.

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

**In this repository.** The project-specific checks referred to
above are:

- [ ] `pre-commit run --all-files` passes.
- [ ] `python3 scripts/audit-check.py --repo-path . --repo-name
      development` still reports what it reported before the change,
      or the plan says why the verdict moved.
- [ ] Anything that touches issue filing was exercised with
      `--dry-run` only.

The file-conventions, phase-landing, planning-effort and worked-brief
paragraphs are omitted: this plan states its own effort and model per
step, and phase landing follows the shared block as written.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* `pre-commit run --all-files` passes.
* `scripts/audit-check.py` run against this repository reports no
  new failures, and the nine verdicts that moved are the nine phase
  4c predicted, with no movement in any other criterion and none in
  any repository held to `only_checks`. The one accepted exception is
  `review-coverage`: phase 3 adds up to eight files under
  `templates/push-audit/`, `.vscode/review-scope.toml` includes
  `*.md` and excludes only `docs/plans/*`, `PLAN-*.md` and a short
  generated list, so every skeleton and appendix enters whole-file
  human review scope and five unreviewed files is the threshold. It
  closes when the review session 3a calls for lands -- covering the
  appendices 3c adds as well as the skeletons -- and it is the only
  new failure this plan accepts.
* The `push-audit` criterion has all six of its files in step, in
  the order *Adding a criterion* in `docs/consistency-audits.md`
  lists them, and its `id` and `issue_title` are unchanged, so no
  open issue for the check was orphaned anywhere in the fleet.
* Every repository the audit holds to the full conventions has a
  `PUSH-AUDIT.md` that carries the current block set and is
  referenced from `AGENTS.md`, and the criterion reports a verdict
  rather than N/A for all of them.
* Each of the seven partially-scoped repositories has a recorded
  decision with a reason, in `docs/audits/push-audit.md` and on
  development#232.
* `templates/push-audit/` is judged as the code it will become in
  nine other repositories: placeholders consistent, no reference to
  paths that only exist here, and its README says what to substitute
  and that nothing compares an adopter's copy against it.
* No two adopted runbooks are byte-identical outside their shared
  blocks. If any pair is, the skeleton has been copied rather than
  filled in, and the blast-radius section in particular has not been
  written. Checked by script in 5d, which owns the procedure.
* No `consistency-audit` marker block has been added to a criterion
  specification by hand, and the compliance tables in
  `docs/audits/compliance.md` have not been hand-edited.
* Python is wrapped at 120 characters, single quotes for strings and
  double quotes for docstrings, and no script has grown a dependency
  outside the standard library.
* Documentation in `docs/` describes the change. `AGENTS.md` changes
  only for the convention that a repository adopts a skeleton;
  `ARCHITECTURE.md` does not change, because no component moved.

### Documentation index maintenance

This plan carries one row in `docs/plans/index.md`, added when it was
written: the date, a link, a one-line intent and its whole-plan
status. The row only reaches `Complete` once every phase has been
completed, abandoned or superseded, and it is updated as the plan
progresses rather than only at the end. Phases are tracked in the
Execution table above and never duplicated into the index.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

* **Widen the trigger beyond master plans** (open question 5). The
  criterion checks that `AGENTS.md` names the runbook and
  `plan-push-audit-phase` makes it run at the end of a master plan. A
  repository with no master plans -- `kerbside-client` has none --
  has the reference without the trigger, so its new runbook is
  discoverable and still never runs. Whether a pull request, a git
  hook or a CI job should also trigger it is a separate plan.
* **Archive the four dormant repositories.** Phase 6 recommends it
  and deliberately does not do it: `reproducables` (last push 2020),
  `performance` (2021), `sonobouy` (2024) and `uefi-latency-guest`
  (2025). Archiving is Michael's call and costs nothing to defer.
* **A criterion that notices a skeleton copied rather than filled
  in.** This plan checks, by the script in 5d, that no two adopted
  runbooks are byte-identical outside their shared blocks, which is the only
  mechanical signal that a blast-radius section was actually
  written. A criterion could measure it, but it would be measuring
  the one thing the plan insists must be free to differ, so it needs
  its own argument before anybody writes it.
* **Thirteen repositories' runbook prose describes a ratchet
  without headroom.** `HEADROOM_PERCENT` reached the template on
  2026-12-25 and no adopter has re-synced, so the prose, the script
  and the `source-file-size` v3 block disagree three ways in every
  repository phase 1 touches. Phase 1 deliberately leaves the prose
  alone, because it is accurate about the script. Correcting both
  together is the `Consistency: Source size ratchet` sweep's work,
  which the 2026-12-27 run will file; instar#1193 is its first
  pull request and shows the shape.

* **Does `sfui` need a test-review section?** Its runbook has none:
  wave 2 is `Design-system conformance`, `Code quality` and
  `Documentation review`, and `functional-test-coverage` sits inside
  Code quality, which is where phase 1 decision 3 puts
  `test-tooling-separation` and `evidence-controls` too. That is the
  right call for a sweep that forbids itself any restructuring, and
  it leaves a real question unanswered: a repository with tests and
  no test-review wave reviews its tests under a heading about code.
  Moving `functional-test-coverage` and writing the section around it
  is a change to one repository's runbook, with its own argument
  about what a design-system repository's test review should ask.

* **Whether the mechanical appendices should ever be compared.**
  They are fragments today, by decision 2. If the same wave-1 command
  set ends up pasted into six Python repositories, the drift argument
  that created the block mechanism applies to them too, and the
  honest answer is to promote them to blocks rather than to start
  comparing files.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

Resolved by this plan:

* **development#232** -- the decision this plan is. Phase 6 closes
  it or says what is left.
* **development#518** -- the tripwire asserting this repository's
  embedded blocks equal their canonical copies, closed by phase 2c.
  Deferred until now; phase 2 adds blocks and is the reason to stop
  deferring it.
* **shakenfist/teneral#29** -- `comment-proportion` v1 and
  `readme-discipline` v1, closed by phase 1c.
* The nine `Consistency: Pre-push audit file` issues the first
  scheduled run after phase 4 files, each closed by phase 5 where it
  exists by then (decision 8).

Found while planning, not fixed here:

* **The stale dormancy example in `docs/audits/scope-coverage.md`**,
  which cited `kerbside-client` as a repository dormant since a
  single 2024 commit. Fixed on its own branch rather than here: it is
  a documentation correction that this investigation surfaced, and it
  should not wait behind a seven-phase plan.

Known and in this plan's path, to be aware of rather than resolved:

* **development#616** -- five other `PUSH-AUDIT.md` copies still
  audit an empty diff against merged work. Phase 3b stops the
  skeletons being born with it; carrying the fix to the five
  existing copies is that issue's own work.
* **development#631** -- `plan-push-audit-phase` v5 and the
  repositories' runbooks give contradictory instructions for a push
  audit's range, and three phases have independently stopped and
  corrected their own plan at source. Phase 7 will meet it.
* **development#611** and **development#614** -- the block's range
  rule and cross-repository citation rule, and the fact that nothing
  verifies the `Merged` column every push audit depends on. Phase 7
  depends on that column being right in this plan's own table.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
