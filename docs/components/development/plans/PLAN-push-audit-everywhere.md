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
every required shared block at its current version, and is
referenced from `AGENTS.md`. What it does not check is that the file
exists at all: `PushAudit.run()` in
`scripts/audit/checks/plans.py` returns `self.skip('No pre-push audit
file')`, and its docstring says why -- "whether every project should
have one is a separate decision". `docs/audits/push-audit.md` repeats
that sentence. development#232 was opened to be that decision and
scoped itself to three producer repositories.

**Fourteen audited repositories have a runbook and nine in-scope
repositories have none.** The nine are `agent-python`,
`client-python`, `client-python-ova`, `clingwrap`, `cloudgood`,
`kerbside-client`, `kerbside-patches`, `library-utilities` and
`visual-digest-rust`. Seven further repositories are outside the
criterion. Six have no runbook and `images` has had one since
2026-11-28, so fifteen repositories carry one and fourteen are
audited for it. Every one of the seven is held to a narrowed check
list through `only_checks` in `REPO_OVERRIDES` -- five to
`security-policy` alone, `images` to two criteria, `private-ci` to
seven -- so `push-audit` does not run against them at all and a
change to its absent-file verdict cannot reach them. The nine are
therefore the whole of the immediate blast radius, which is unusually
easy to state for a criterion change here.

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

It also unifies the three hand-written range resolvers, as a
byte-compared script template, because the skeletons' range rule is
unenforceable while the scripted waves disagree with it (decision 9).

It also does not decide the shape of any individual runbook's blast
radius section. development#232's argument stands: `development`'s
runbook is written for a repository whose defects break twenty
other repositories quietly, and that is the wrong question to ask of
an image build host. No skeleton can supply that paragraph.

Out of scope: the seven partially-scoped repositories, which phase 6
rules on without writing their runbooks; archiving decisions for the
four dormant ones; and any change to what the required standards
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
   criterion means enumerating the other 83 of the 84 registered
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
   `plan-push-audit-phase` (v6) covers a repository writing its first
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
| 1. Sync the thirteen existing runbooks | Complete | Landing table in phase 1 |
| 2. Promote the structural prose into shared blocks | Complete | `b829b7f6` (#660); landing table in phase 2 |
| 3. Skeletons, appendices and the shared range resolver | Complete | `950b2e56` (#671), `4f0df417` (#673, with #674 stacked on it), `a488795c` (#680); landing table in phase 3 |
| 4. Flip the criterion | In progress | |
| 5. Roll out to the nine | Not started | |
| 6. Rule on the seven partially-scoped repositories | Not started | |
| 7. Push audit | Not started | |

**A sweep phase's `Merged` cell carries a pointer, not the landings.**
Phases 1, 2e, 3g, 3i and 5 land roughly fifty-five pull requests in other
repositories, and `plan-push-audit-phase` wants each recorded as
`<repo> <sha> (#pr)`. Fourteen entries in one table cell is not a
record anybody reads, and phase 7 is the consumer that cannot do
without it. So each sweep phase's cell names the per-phase landing
table in that phase's execution notes -- the shape the block already
sanctions for a reconstructed record -- and phase 7 reads the table
rather than the cell. A phase that lands as a single pull request in
this repository still records its own merge commit in the cell, and a
phase that lands both here and elsewhere (phase 3: 3a-3f and 3h here,
3i and 3g across three repositories) records its own merge commits in
the cell and points at the landing table for the sweep.

### Decisions the plan takes

**Audit-week constraint.** If 2b makes a block required, steps 2b and
2d land inside one audit week,
since the other thirteen runbooks are non-compliant from 2b's merge
until 2d's pull requests merge. If 2b requires nothing, there is no
constraint and 2d is optional. If they straddle a Sunday run the
*Recently enforced* entry is the accepted cost, and phase 4 does not
start until 2e, 3g and 3i have merged.

1. **The block set does not fork.** Every runbook, on every
   skeleton, carries the same required blocks, which is whatever
   `PUSH_AUDIT_BLOCKS` lists. This binds
   the standards blocks only; the structural blocks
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
   "fix" it. The range resolver of decision 9 is a script rather than
   a skeleton, has a directory of its own, and is compared.
3. **The structural prose becomes blocks instead.** Anything
   genuinely common that is currently duplicated free prose -- how
   the runbook is invoked, what the waves are, the management
   checklist -- is promoted to a shared block, because that is the
   only mechanism here that notices drift. **Settled on 2026-12-28:
   none of the three is promoted.** Phase 2's execution notes say why,
   and the skeletons carry the text instead.
4. **The criterion flips before the rollout** (open question 3).
   The nine issues are filed by the first scheduled run after phase 4
   merges, and phase 5 does not wait for it: see decision 8 for what
   that means for the closing stanzas.
5. **Phase 1 lands before phase 4.** Thirteen repositories are
   already non-compliant on the next run; adding nine more in the
   same week makes one queue out of two unrelated failures. This
   accepts two sweeps of the same fourteen repositories, phase 1 and
   2d, and roughly fifty-five cross-repository pull requests in all
   once 3g, 3i and phase 5 are counted: folding 1c/1d into 2d would halve
   the churn but leave thirteen red runbooks red until phase 2
   finishes, and those repositories are already failing on a rule they
   were told about.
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
   like. It is an allowlist of 84 check ids maintained in two files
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
   `--dry-run` shows nine closures-or-no-issues. 3g is a fourth hand
   sweep, deliberately outside that week, and follows the same
   pattern: it does not wait for 3f's issues to be filed, and closes
   one only if it is already open. The cost is that phase 7 cites the
   landing-time audits instead of auditing every diff itself. The
   exception to the README's rule is landed by 1b, in its own pull
   request against this repository or in the planning pull request, in
   either case merged before the first sweep pull request opens and not
   after the second; 3d records that it has already landed rather than
   asking for it again.
9. **The range resolver is shared; the checks that use it are not.**
   Three repositories script their mechanical wave under
   `tools/audit/`: `ryll` (2026-04-20), `instar` (2026-05-08, adapted
   from `ryll`) and `kerbside` (2026-07-06, likewise). Their style
   greps and build commands differ because the projects do, and stay
   per-repository. The part that decides *which commits are being
   audited* has no such reason to differ, and was written three times
   with three interfaces:

   | Property | `ryll` | `instar` | `kerbside` |
   |----------|--------|----------|------------|
   | File | `audit-range.sh` | `audit-scope.sh` | `audit-scope.sh`, `plan-range.sh` |
   | Input | `AUDIT_BASE`, `AUDIT_HEAD` | `--range`, `--commits-file` | `AUDIT_RANGE`, `AUDIT_PATHS` |
   | Several landings | No | Yes | Yes |
   | Explicit range that is empty | Exit 6 | Exit 9 | **Passes, exit 0** |
   | Default base | Local `develop` | Local `develop` | Local `develop`, else `origin/develop` |
   | Git configuration pinned | `core.quotePath` only | Yes | `core.quotePath` only |
   | Reads file content from | The audited head | Working tree | Working tree |

   Measured 2026-12-27 on each default branch. In `kerbside`,
   `AUDIT_SKIP_TOX=1 AUDIT_RANGE=HEAD..HEAD tools/audit/wave1.sh`
   reports `all mechanical checks passed` over nothing, which is the
   failure its own header says the variable exists to prevent. All
   three prefer a local branch ref, the stale-ref half of
   development#616. No copy has every property, so no copy is simply
   promoted: 3e writes one that does, from all three.

   It is a script with no per-project substitution, so a byte-compared
   template is the right shape, as for `templates/source-size-ratchet/`.
   It lives in `templates/audit-range/`, outside `templates/push-audit/`,
   so that decision 2 stays true of everything in that directory. It is
   not required of anybody: a runbook whose wave 1 is inline commands,
   as every skeleton's is, needs only the `AUDIT_RANGE` variable.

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
   **Overtaken on 2026-12-27**: the v3 block describes that missing
   hook just as the prose would have, so each pull request now
   re-syncs the hook as well and corrects the prose with it. See
   *The sweep carries the ratchet after all* in the execution notes.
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
| 1e | low | sonnet | none | Runs only after 1b, 1c and 1d have all merged, including `instar`, except shakenfist#5453 (see "`shakenfist` is an exception to 1e" in the execution notes). Clone each of the fourteen audited repositories fresh at its default branch -- `main` for `actions` and `development`, `develop` for the other twelve -- and for each run `python3 scripts/audit-check.py --repo-path <clone> --repo-name <name> > <results>/<name>.json`, then record each clone's `push-audit` status from its JSON -- all fourteen must be `pass` -- and run `python3 scripts/audit-manage-issues.py --results-dir <results> --dry-run`. Neither script takes a per-check filter, so the dry run reports every criterion and most of its output is nothing to do with this phase: the question to answer is **whether any `push-audit` line is a creation or an update**, and the verdict is that every `push-audit` line is a closure or absent. Do not assert anything about the other criteria's lines beyond recording the count, and do not act on them. Then check, by script rather than by eye, that every block embedded in all fourteen runbooks is byte-identical to its canonical copy in `templates/shared-blocks/`, and confirm that each repository's `tools/source-size-ratchet.py` is byte-identical to `templates/source-size-ratchet/source-size-ratchet.py`, with `verbose: true` on its hook, and that no sweep landing changed an entry in either ratchet baseline. Record five verdicts in this section: (1) `push-audit` is `pass` for all fourteen; (2) the dry run has no `push-audit` creation or update; (3) every embedded block is byte-identical to its canonical copy; (4) every ratchet script matches the template, every hook is verbose and no baseline entry moved; (5) the count of other criteria's dry-run lines. The run needs an authenticated `gh` and network egress, and `error` verdicts on API-dependent criteria in a by-hand run are expected and not this phase's concern. |

**Landing table.** Phase 1's `Merged` cell points here, per the
sweep-phase note above. One row per pull request, filled as each
merges.

| Step | Repository | Merge commit | Pull request | Audit verdict |
|---|---|---|---|---|
| 1b | development | `f9794912` | #644 | Wave 1 pass (`pre-commit run --all-files`, 2026-12-26); wave 2 not run as sub-agents -- see execution notes |
| 1c | actions | `d8fdd5e1` | actions#338 | Wave 1 pass; judgment sections answered in one read |
| 1c | andris | `bcdc91b6` | andris#233 | Wave 1 pass; judgment sections answered in one read |
| 1c | client-python-k3s | `2c23e231` | client-python-k3s#205 | Mechanical checks pass; live cluster exercise not run, no orchestration change; judgment sections answered in one read |
| 1c | hunkydory | `a55c0a23` | hunkydory#206 | Wave 1 pass, `npm run corpus` one commit before the head; fuzz and container editor tests not run, no counting or editor change; judgment sections answered in one read |
| 1c | instar | `1e5f8a52` | instar#1203 | Wave 1 pass; one reason per judgment section, as the diff is block text only |
| 1c | kerbside | `aea3cbd8` | kerbside#904 | Wave 1 pass; judgment sections answered in one read |
| 1c | occystrap | `c5179d79` | occystrap#249 | Mechanical checks pass; judgment sections answered in one read |
| 1c | ryll | `0aaa5d0f` | ryll#970 | Wave 1 pass; judgment sections answered in one read |
| 1c | sfui | `95604a34` | sfui#99 | Wave 1 pass; judgment sections answered in one read |
| 1c | shakenfist | `3808c1d7` | shakenfist#5453 | Wave 1 pass except the Kerbside wiring hook, which needs Galaxy; judgment sections answered in one read |
| 1c | teneral | `257cc9b9` | teneral#48 | Wave 1 pass; judgment sections answered in one read |
| 1c | uncalibrated-sextant | `01bb3004` | uncalibrated-sextant#61 | Wave 1 pass, run by hand; judgment sections answered in one read |
| 1d | divergulent | `fc86142a` | divergulent#198 | Wave 1 pass; judgment sections answered in one read |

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

*The sweep carries the ratchet after all* (2026-12-27 and 28). The
thirteen pull requests opened with block changes only, as planned.
The automated reviews then raised one finding in repository after
repository: `source-file-size` v3 says a baselined file may grow 5%
and that the ratchet checks this on every commit, while the hook
beside it allowed no growth. 1a had seen half of this. It kept the
sweep away from the surrounding prose because that prose was true of
the old hook, and missed that the block being pasted in was false of
it for the same reason. Waiting for the later ratchet sweep would
have left twelve runbooks telling an auditor to accept what the hook
rejects.

Michael chose to re-sync the ratchet in the same twelve pull requests
rather than in twelve more ahead of them. `instar` is the exception,
because instar#1193 had already done it. Each of the twelve therefore
also carries the template's script, a verbose hook, the regenerated
baseline header, and local text corrected to match. No baseline entry
moves. The separate ratchet sweep expected above is no longer
needed in these thirteen repositories.

*What that did to the audits.* The minimum verdict set of phase 1
decision 1 is for a diff confined to block markers, so it stopped
applying. Each of the twelve branches was audited again with wave 1 in
full and the judgment sections answered in one read of the local text
and hook wiring, not by separate sub-agents: the script is a verbatim
copy of a template already reviewed here. In each, a copy of the tree
showed growth inside the headroom passing and growth past it failing.

*Two sessions worked on the same branches.* The review responders
re-synced the ratchet on eight branches before this session's question
about it was answered. Their commits were kept and reviewed, and
include a few "In this project" notes and, in `kerbside`, a unit test
holding the documented 5% to the script.

*Left for the template.* Several reviews flagged the vendored script's
own wording: its docstring cites "README.md, Headroom", which no
adopter has beside it. That is one change to the template followed by
a re-sync, not twelve local edits.

*`shakenfist` is an exception to 1e* (2026-12-28). Its pull request,
shakenfist#5453, cannot merge while `galaxy.ansible.com` is down: the
`Sanity checks` job gets an HTTP 503 from it, and has done for days.
The fault is not in the pull request. Michael decided that the outage
does not hold up phase 2, and will chase that pull request himself
once the service is back. So:

- 1e does not wait for shakenfist#5453. It waits for the rest of 1b,
  1c and 1d as written.
- 1e still runs over all fourteen repositories. A failure in
  `shakenfist` that shakenfist#5453 fixes is recorded as this exception,
  not as a pass and not as a failure of the phase. Verdicts 1 to 4, and
  definition of done items 1, 2, 3 and 5, must hold for the other
  thirteen.
- Phase 1 can be closed out with the `shakenfist` row of the landing
  table reading "open: Galaxy outage" in place of a merge commit. That
  is the one gap definition of done item 7 allows.
- When shakenfist#5453 merges, 1e's checks are repeated for
  `shakenfist` alone and the row is filled. Phase 2 edits the same
  runbook, so any `shakenfist` pull request it opens follows
  shakenfist#5453. Phase 7 reads this table, so it does not start with
  the row open.

*The exception is closed* (2026-12-31). shakenfist#5453 merged as
`3808c1d7`, and 1e's checks were repeated for `shakenfist` over a fresh
clone at `f873ee57ff`. `push-audit` passes. The dry run has 87 lines and
no `push-audit` creation or update. All sixteen embedded blocks are
byte-identical to their canonical copies. The ratchet script matches the
template, its hook is verbose, and shakenfist#5453 moved no baseline
entry: it changed only header comments in `tools/source-size-baseline`.

*1e's verdicts* (2026-12-28), over fresh clones. development#658 made
`embedded-languages` a required block at 02:46 UTC that day, after the
sweep was written and before its last pull request merged. 1e was
therefore run twice: against the criterion and blocks at `21e0c1f3`,
the parent of #658's merge, which is what this phase is judged by, and
against `bcd4b62a`, then the head of `main`.

1. *`push-audit` status.* At `21e0c1f3`, eleven repositories pass.
   `development` and `instar` fail only because they already embed
   `embedded-languages`, which that commit does not know. `shakenfist`
   fails on exactly what shakenfist#5453 fixes, confirmed by merging it
   in a scratch copy.
2. *Dry run.* At `21e0c1f3` the only creations are for `development`
   and `instar`, for the same reason. There are closures for andris#239
   and ryll#973, and shakenfist#5459 is open and current.
3. *Blocks.* Every phase 1 block is byte-identical to its canonical
   copy in the thirteen. `shakenfist` still has `source-file-size` v2.
4. *Ratchet.* In the twelve swept repositories other than `shakenfist`
   the script matches the template and the hook is verbose, and none of
   the twelve landings moved a baseline entry.
5. *Other criteria.* 1,148 dry-run lines. `llm-context-lint` reported
   `error` everywhere because `skillsaw` was not installed where this
   ran.

Checks 3 and 4 were each shown to fail on an altered copy. At
`bcd4b62a` the eleven fail only for the missing `embedded-languages`,
`development` passes, and `instar` fails because its copy is a draft
of that block. None of that is this phase's work: definition of done
items 1, 2 and 3 hold for the blocks that were required when the sweep
was written, and step 2e carries the new one. For item 4,
teneral#29 is closed; andris#239, ryll#973 and shakenfist#5459 were
filed after their pull requests were written, and now stay open until
2e lands in those repositories.

The audited head in the andris, occystrap and ryll pull requests is
the one before a final rebase. `git range-diff` showed the commits
unchanged for andris and ryll, and only a resolved table row for
occystrap, and `pre-commit` passed again on each rebased tree.

**Definition of done.**

1. `python3 scripts/audit-check.py --repo-path <clone> --repo-name
   <name>` reports `push-audit` as `pass` for all fourteen audited
   repositories (`shakenfist` excepted while shakenfist#5453 is open,
   see the execution notes), run against clones freshly made from
   their default branches.
2. Every block embedded in those fourteen runbooks (`shakenfist`
   excepted, as above) is byte-identical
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
5. In all thirteen swept repositories `tools/source-size-ratchet.py`
   is byte-identical to the template, the hook that runs it is
   `verbose: true`, and no landing changed an entry in
   `tools/source-size-baseline` or `tools/comment-block-baseline`.
   This replaces the original item, that every diff changes only
   shared-block regions, which held for the first commit on each
   branch and cannot hold for the landing.
6. `templates/shared-blocks/README.md` contains the exception sentence
   exactly once, inside the "Nothing sweeps the fleet afterwards"
   paragraph. That paragraph says the `plan-push-audit-phase`
   checklist is not the instrument, rather than citing it as one.
7. Once phase 2's first commit has closed this phase out, the landing
   table above has a merge commit, a pull request number and an audit
   verdict in every row. Phase 7 reads that table instead of
   re-running fourteen audits. The `shakenfist` row may read "open:
   Galaxy outage" until shakenfist#5453 merges.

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

Planned at high effort: 2b decides what every runbook is made to say,
and its mistakes are copied into fourteen repositories.

**Scope.** Bring the fleet up to date with `embedded-languages`, which
became required while phase 1 was landing (2e); decide which structural
prose becomes a shared block and write those blocks (2a, 2b); hold this
repository's own copies to the canonical text on every pull request
(2c); and carry any new block to the fleet (2d). Out of scope: the
skeletons and the range resolver (phase 3), any change to what a
standards block says, and restructuring a runbook to make a block fit.

**What the survey found (2026-12-28).** The mechanics this section
described hold: `PUSH_AUDIT_BLOCKS` is flat, blocks that are not
required are still version-checked wherever they are embedded, and
nothing guards a count of the required set. Six things did not hold,
and are corrected in the steps below.

* *There are fifteen required blocks, not fourteen.* development#658
  added `embedded-languages` on 2026-12-28. Eleven repositories lack it
  with nothing open to add it, `actions` has it in actions#347, and
  `instar` embeds a draft that differs from the canonical copy although
  both say v1. Nothing in this phase carried it, because 2d only sweeps
  what 2b adds.
* *2b may have no required block to write.* Two of the three candidates
  are wave-shaped, so decision 1 stops them being required. The third,
  the invocation preamble, is the least alike of the three.
* *Only `andris` and `ryll` have a "Two ways this runbook is invoked"
  section.* All twelve wave runbooks have a "How to use" preamble, with
  the wave definitions inside it, and eleven have a management
  checklist; `sfui` has none. The flat pair have none of the three.
* *2c's first assertion contradicted itself*, iterating
  `PUSH_AUDIT_BLOCKS` while claiming to cover wave blocks that are not
  in it. One call to `validate_shared_blocks` covers both.
* *2c's second assertion would have failed on arrival.*
  `PLAN-stestr-testtools.md` is `Blocked` and has neither the
  `plan-push-audit-phase` block nor the paragraph after it, because it
  has no phases. development#518 does not ask for this assertion; it is
  this plan's addition, and is kept.
* *`PlanRunbookParagraphTest` has no non-terminal carve-out to reuse.*
  It deliberately reads every plan. The carve-out is
  `PLAN_TERMINAL_STATUSES` in `scripts/audit/checks/plans.py`.

Similarity across the runbooks, measured on word sequences with the
shared blocks removed. This sizes 2a; it does not decide it.

| Candidate | Carried by | Median | Range | First impression |
|---|---|---|---|---|
| Invocation preamble | 12 of 12 | 0.28 | 0.09-0.84 | Mostly project content, and three ways of stating the range |
| Wave definitions | 12 of 12 | 0.65 | up to 1.0 | Drift, with a little project detail |
| Management checklist | 11 of 12 | 0.60 | 0.40-0.98 | A drifted common core with project items mixed in |

**Phase 2 decisions.** Cited as "phase 2 decision N".

1. **`embedded-languages` is swept by its own step, 2e, and goes
   first.** It is finished text that repositories already fail for
   lacking. Waiting for 2a and 2b would tie it to a design decision that
   may produce no sweep at all. The cost is that a runbook may be edited
   twice in this phase.
2. **`shakenfist` and `actions` get no 2e pull request.** The block is
   added to shakenfist#5453, which already edits the same regions and
   has to run its CI again once Galaxy returns. `actions` takes it from
   actions#347; 2e opens one there only if #347 closes without it.
3. **No block written here states an audit range.** Phase 3 settles how
   a runbook names its range. A block that froze today's wording would
   be bumped, and swept, one phase later. A candidate that cannot be
   written without stating a range is deferred to phase 3 and recorded.
4. **"No block" is an acceptable answer from 2a.** A block is worth its
   sweep when the text is the same rule in every runbook that carries it
   and its drift could mislead someone. Similar wording is not enough.
5. **A block holds only the common core.** Project items stay in local
   prose after the end marker. `sfui` has no test-review section and no
   checklist, and is not given either to make a block fit.
6. **2c does not wait for 2a or 2b.** It is what would have caught an
   un-embedded or stale block at pull request time, so it goes into the
   first pull request against this repository.

**Order.** 2e and 2c first, in parallel, since they touch different
repositories; then 2a, its gate, 2b, and 2d if 2b leaves it anything to
carry. The next scheduled audit is Sunday 2027-01-03 18:00 UTC. 2e aims
to merge before it, and an issue filed first is closed by the pull
request rather than raced.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | Read all twelve wave runbooks -- `actions`, `andris`, `development`, `divergulent`, `hunkydory`, `instar`, `kerbside`, `ryll`, `sfui`, `shakenfist`, `teneral`, `uncalibrated-sextant`, which is **not** the twelve four-block-stale repositories 1c and 1d sweep -- and find the prose that is genuinely common: the "How to use this template" and "Two ways this runbook is invoked" preambles, the wave definitions, and the management-session checklist. Produce a diff-backed report saying, for each candidate, how many of the twelve wave runbooks carry it, how far the wordings have already diverged, and whether the divergence is project-specific content or drift. A candidate only becomes a block if the divergence is drift. Phase 2 decisions 3, 4 and 5 bound the answer: "no block" is acceptable, nothing that states an audit range qualifies, and a block is the common core only. Start from the similarity table above and re-measure it, because runbooks have moved. For each candidate you recommend, give the proposed core text and list, per repository, the local lines that would stay outside it. Do not write any block yet; this step decides what phase 2b writes, and getting it wrong freezes the wrong wording into fourteen repositories. |
| 2b | high | opus | none | Runs only for the candidates approved at the gate after 2a; skip it if there are none. Write the blocks 2a justifies -- the candidates are `push-audit-invocation`, `push-audit-waves` and `push-audit-management-checklist`, but the approved list governs which are written and what they are called. Each goes in `templates/shared-blocks/<name>.md` at v1, wrapped at 70 columns or fewer as the block README requires, with no em dashes (a test rejects them), markers included and filename matching the block name. Add to `PUSH_AUDIT_BLOCKS` in `scripts/audit/checks/plans.py` only the blocks that are unconditional (`push-audit-invocation` plausibly is): that list is flat and `PushAudit.run()` hands it to `validate_shared_blocks` for every repository, and there is no per-repository requirement mechanism. Wave-shaped blocks (`push-audit-waves`, `push-audit-management-checklist`) are written and offered in the wave skeleton but are not *required* (not added to `PUSH_AUDIT_BLOCKS`), because that would fail the flat pair for lacking a wave; they are still version-checked wherever embedded; building conditional requirement would be a new concept in the criterion and is out of scope. Each block added to the list goes **and** to the required-block list in `templates/shared-blocks/README.md` and to `docs/audits/push-audit.md`, because a block required by the check but absent from its spec page files a fleet issue naming something the page never mentions, and a test asserts the two agree. Add a *Recently enforced* entry to `docs/audits/push-audit.md` dated the day the phase lands, saying every other repository with a runbook is non-compliant from the next run and the fix is a verbatim copy. Commit order within the branch: canonical block, then this repository's embedded copy, then the `PUSH_AUDIT_BLOCKS` entry. Embed each new required block in this repository's own `PUSH-AUDIT.md`, in the section `docs/audits/push-audit.md` names for it, in the same pull request -- the same rule 2d applies to the fleet -- so this repository does not fail its own criterion between 2b and 2d. Add a fixture attribute and a tuple entry in `PushAuditTest.setUp` for each block added to `PUSH_AUDIT_BLOCKS`, and no fixture for the wave blocks, because `test_the_fixture_covers_every_required_block` compares the fixture directory with `PUSH_AUDIT_BLOCKS` for exact equality. Extend `scripts/tests/test_plans.py` with a case per new required block. Nothing today guards a spelled-out count for this set: `templates/shared-blocks/README.md` lists the fifteen names in one bullet without counting them, and the only counting test, `MergeProcessRequiredBlocksTest.test_merge_process_blocks_are_listed_and_counted_in_both_readmes`, is specific to the merge-process blocks and that template's own README. So add the count and the guard together -- a spelled-out count for the `PUSH-AUDIT.md` required set in `templates/shared-blocks/README.md`, and an extension of that test to cover `PUSH_AUDIT_BLOCKS` the way it covers `MERGE_PROCESS_BLOCKS` -- or add neither. The list-membership guards (`test_every_required_block_is_named_in_the_blocks_readme` and the spec-page equivalent) do fire, so nothing breaks silently either way; what must not happen is citing a count guard that stays green. |
| 2c | medium | sonnet | none | Add the tripwire development#518 asks for to `scripts/tests/test_plan_documents.py`, where `scripts/tests/test_hooks.py` requires document tripwires to live. Assert that `validate_shared_blocks()` (`scripts/audit/text/shared_blocks.py`), given this repository's own `PUSH-AUDIT.md` and `required=plans.PUSH_AUDIT_BLOCKS`, returns an empty list. That one call checks presence, version and wording for the required blocks, and version and wording for any other block embedded there, so do not write a second comparison. #518 also suggests the same for `PLAN-TEMPLATE.md`: do it if it passes today with that document's own required list, and otherwise report why. The skeleton half does not exist yet and is added by 3a. Second assertion: every plan that carries the `plan-push-audit-phase` block and whose status in `docs/plans/index.md` is not in `plans.PLAN_TERMINAL_STATUSES` also carries the per-repository paragraph after it, found by `PlanRunbookParagraphTest.OPENING`. Key it on the block, not on the status alone: `PLAN-stestr-testtools.md` is `Blocked` with neither, because it has no phases, and is not a finding. Assert that at least one plan was examined, so an index that stops parsing fails rather than passes. Prove each assertion can fail by breaking a copy of the tree: one word of an embedded block, a stale version marker, a removed block, and a removed paragraph. Close development#518 from the pull request body. |
| 2d | medium | sonnet | worktree | Runs only if 2b wrote a block. If 2b added nothing to `PUSH_AUDIT_BLOCKS`, no repository is non-compliant, and whether to offer the wave blocks now or leave them to the phase 3 skeletons is asked at the gate after 2a. `shakenfist` follows shakenfist#5453. Re-sync all fourteen runbooks with every block 2b added to `PUSH_AUDIT_BLOCKS`, one pull request each, replacing hand-written equivalents rather than adding beside them, and additionally offer `push-audit-waves` and the management checklist to the twelve wave runbooks only. The two flat runbooks (`client-python-k3s`, `occystrap`) take the required blocks but not those two; they are not in `PUSH_AUDIT_BLOCKS` (2b), so nothing requires them of the flat pair. Do not force the flat pair into waves. Audit each landing with that repository's own `PUSH-AUDIT.md`, in its own pull request, with the minimum verdict set of phase 1 decision 1, `AUDIT_RANGE` set to `origin/<default-branch>...HEAD` after `git fetch origin` where the runbook carries that variable, and otherwise the equivalent range passed to each diff command by hand -- never the default working-tree diff -- before it merges, and record the verdict in this phase's landing table. Every one of the fourteen has a runbook, so the `plan-push-audit-phase` five-item floor is not the instrument here. |
| 2e | medium | sonnet | worktree | **Runs first.** Bring `embedded-languages` to the fleet: one worktree and one pull request each for `andris`, `client-python-k3s`, `divergulent`, `hunkydory`, `kerbside`, `occystrap`, `ryll`, `sfui`, `teneral` and `uncalibrated-sextant`, which lack it, and `instar`, whose copy is a draft to be replaced whole. Before starting, check each default branch and its open pull requests again: the block is being adopted by other work, and a repository that already has the canonical copy is reported and skipped. For `shakenfist`, add the block to the branch of shakenfist#5453 as one commit and open nothing (phase 2 decision 2); for `actions`, confirm that actions#347 carries the canonical copy. Copy verbatim, markers included, from `templates/shared-blocks/embedded-languages.md` on `origin/main`, by script and not by retyping. Placement: the code-quality section, beside `log-context`, as `docs/audits/push-audit.md` says. In `instar`, also search for the draft's `audit-ok: embedded-language` marker (singular) and change each to `embedded-languages`; at planning time the only one outside the runbook is `docs/development/conventions.md:476`, which tells contributors what to write. Nothing else changes, and existing embedded programs are not fixed: the block governs the change under review. Close the repository's open `Consistency: Pre-push audit file` issue if there is one, which at planning time means andris#239, ryll#973 and shakenfist#5459, the last from shakenfist#5453's body. Audit each landing with that repository's own `PUSH-AUDIT.md` as phase 1 decision 1 says, and report the verdict for the landing table. |

**Landing table.** Filled by phase 3's first commit, as phase 1's was
by this one. 2d adds its own rows if it runs. 2b and 2c land here, and
their merge commits go in the Execution table's `Merged` cell.

| Step | Repository | Merge commit | Pull request | Audit verdict |
|---|---|---|---|---|
| 2e | actions | `8b12d7f67aef` | actions#347 | Not this sweep; canonical copy confirmed on `main` |
| 2e | andris | `78d06eb7387e` | andris#247 | Wave 1 pass; judgment sections answered in one read |
| 2e | client-python-k3s | `03f22ed75645` | client-python-k3s#211 | Mechanical checks pass; live cluster exercise not run, no code change; judgment sections answered in one read |
| 2e | divergulent | `17ef7b7fed57` | divergulent#205 | Wave 1 pass on the second run; the first hit the flaky test in divergulent#199; judgment sections answered in one read |
| 2e | hunkydory | `60bb3c2c3dd6` | hunkydory#208 | Wave 1 pass; fuzz and container editor tests not run, no code change; judgment sections answered in one read |
| 2e | instar | `96587d6f2c95` | instar#1220 | Not this sweep; canonical copy confirmed on `develop` |
| 2e | kerbside | `19fe0dcb2644` | kerbside#914 | Wave 1 pass; judgment sections answered in one read |
| 2e | occystrap | `be56fbd3e704` | occystrap#255 | Mechanical checks pass; judgment sections answered in one read |
| 2e | ryll | `ec2a75ce96fb` | ryll#979 | Wave 1 pass; judgment sections answered in one read |
| 2e | sfui | `20086adac957` | sfui#101 | Wave 1 pass; judgment sections answered in one read |
| 2e | shakenfist | `3808c1d7` | shakenfist#5453 | Wave 1 pass except the Kerbside wiring hook, which needs Galaxy; judgment sections answered in one read |
| 2e | teneral | `2a7c553cd359` | teneral#53 | Wave 1 pass; judgment sections answered in one read |
| 2e | uncalibrated-sextant | `ac9cdc6959d9` | uncalibrated-sextant#63 | Wave 1 pass, run by hand; judgment sections answered in one read |

**Execution notes** (2026-12-28, AEDT).

*Back brief.* Michael approved the ten 2e pull requests, one commit on
shakenfist#5453, and pushing this branch and opening its pull request.

*2e needed ten pull requests, not eleven.* By the time it started,
`actions` had the canonical copy and instar#1220, opened by other work,
replaced `instar`'s draft and its marker in
`docs/development/conventions.md`. The step ran as three sub-agents,
grouped by toolchain, because the audits are slow. They committed
locally before auditing, since a runbook's range reads commits and would
have found nothing in an uncommitted change. Each commit was checked by
script before it was pushed: one file, no line removed, and the added
text equal to the canonical block.

*2a ran alongside 2e and 2c*, not after them. It only reads, and it
leaves shared blocks out of its comparison.

*2a's outcome: no block, so 2b and 2d do not run.* It read all fourteen
runbooks. Michael accepted the recommendation at the gate.

| Candidate | Decision | Reason |
|---|---|---|
| Invocation preamble | No block now | The part whose drift can mislead is the range rule, which phase 2 decision 3 leaves to phase 3; 3h takes it up |
| Wave definitions | No block | Three sentences every wave runbook already states correctly; the points on which they disagree could not go in a block |
| Management checklist | No block | The same seven items in eleven runbooks, with no drift that misleads; a block costs eleven pull requests at every wording change |

The cost is that nothing compares the skeletons' copies of this text
once a repository has adopted them.

*What else 2a found.*

* `shakenfist`'s sub-agent briefs use `$RANGE`, which a sub-agent's
  shell does not have: shakenfist#5467. `kerbside`'s hard-code
  `develop...HEAD`: kerbside#915.
* "Wave 1 passes" is not one rule. `actions`, `development`,
  `hunkydory` and `teneral` let the management session accept a grep
  hit; `divergulent` and `shakenfist` require clean greps. 3a's
  skeletons state their exit condition in full.
* The checklists name blocking findings from 2a, 2b and 2c only, though
  seven runbooks also run a style review. 3a's checklist names every
  review that can block.

*2c covers `PLAN-TEMPLATE.md` as well*, as development#518 suggested. It
passed on arrival. Each assertion was shown to fail on a broken copy:
a word added inside an embedded `PUSH-AUDIT.md` block, a block marker
reverted to an older version, and a whole block removed each fail
`test_push_audit_blocks_are_current`; the paragraph's opening replaced,
and unrelated text inserted between the block and the paragraph, each
fail `test_every_live_plan_with_the_block_carries_the_paragraph`.
development#518 closed when development#660 merged.

*Closing checks* (2026-12-29, AEDT). Over fresh clones of the default
branches, with this repository read at development#660, thirteen of the
fourteen report `push-audit` as `pass`, and all fifteen blocks in each
are byte-identical to the canonical copies. `shakenfist` fails, as the
exception allows; the same script reported its stale `source-file-size`
block, so it can fail. `instar` has no singular marker left.

*Review rounds added to some landings.* `client-python-k3s`,
`divergulent`, `hunkydory`, `kerbside`, `sfui` and
`uncalibrated-sextant` gained a note on how the block applies there,
after the audit the table records. Each answers that repository's
automated review, and none was audited again. The note is prose in
the runbook, except in `divergulent`, which also widened one grep and
added a comment to `tools/gitleaks-scan.sh`. The review items that were
unanswered when that pull request merged are divergulent#206.

*One review commit missed the merge.* The answer to development#660's
last review was pushed after it had merged, and lands with phase 3.

**Risks.**

* *2b freezes wording that is wrong for some runbooks.* The gate after
  2a puts the exact text in front of Michael before it is written, and
  2a lists what each repository keeps outside the block.
* *A canonical block changes after a repository has copied it.* This is
  how `instar` came to embed a draft. No pull request here embeds a
  block that is not yet on `main`, and 2e compares every copy with
  `origin/main` by script before pushing.
* *Another session edits the same runbooks.* 2e checks again just before
  it opens each pull request, and pushes only to its own branches and to
  shakenfist#5453.

**Definition of done.**

1. `python3 scripts/audit-check.py` from this repository's `main`
   reports `push-audit` as `pass` for thirteen of the fourteen audited
   repositories, over fresh clones of their default branches.
   `shakenfist` may be the exception while Galaxy is down, on the terms
   recorded in phase 1.
2. Every block embedded in those thirteen runbooks is byte-identical to
   its canonical copy, checked by a script shown to fail on an altered
   copy.
3. No `audit-ok: embedded-language` marker without the final "s" is left
   in `instar`.
4. Each of 2c's mutations fails the test it targets, and development#518
   is closed.
5. 2a's report is summarised in this phase's execution notes, with a
   decision and a reason for each of the three candidates, including any
   that did not become a block.
6. If 2b wrote a block: `PUSH_AUDIT_BLOCKS`, the block README, the spec
   page and this repository's own `PUSH-AUDIT.md` agree on whether it is
   required, and 2d has landed or been explicitly left to phase 3.

**Back brief gates.**

1. Before 2e opens anything: permission for eleven pull requests and
   one commit on shakenfist#5453.
2. After 2a: which candidates become blocks, with their exact text, and
   whether 2d offers the wave blocks to the fleet now.

### Phase 3: Skeletons, appendices and the shared range resolver

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Create `templates/push-audit/` with `wave/PUSH-AUDIT.md` and `flat/PUSH-AUDIT.md`, plus `templates/push-audit/docs/PUSH-AUDIT.md` for open question 2. Model the wave skeleton on this repository's runbook for structure and range prose and on `divergulent`'s for a Python wave 1, and the flat one on `client-python-k3s`'s, which has no diff command at all, so 3b's range rule is added to it and not carried over. Do not model on `sfui` (no test or security review) or `uncalibrated-sextant` (names `tools/audit/` scripts it does not have). Each is a complete runbook with every required block, 3h's `audit-range-rule` among them, embedded verbatim, its own invocation, wave and checklist text (phase 2 made none of them a block), a wave-1 exit condition stated in full, saying whether a grep hit may be accepted with a reason, a checklist that names every review able to block, every project-specific passage reduced to a marked placeholder, and a blast-radius section that is a placeholder with instructions and never prose to keep. Write `templates/push-audit/README.md` saying what to substitute, which skeleton to pick and on what evidence, and, in `docs/templates.md`'s vocabulary, how drift in copies is caught: drift in the shared blocks is caught by the `push-audit` criterion in each adopter's own `PUSH-AUDIT.md` and by the 2c tripwire in the skeletons themselves; everything outside a block is per-repository by decision and deliberately not compared, because the structure and mechanical commands are project-specific. This is the opposite of the ratchet template beside it, and the README says so. The skeletons enter whole-file human review scope (`.vscode/review-scope.toml` includes `*.md`), so they want a review session of their own; the by-hand judgement in the success criteria is not that review. Extend the 2c tripwire to cover every `templates/push-audit/*/PUSH-AUDIT.md` and to assert that at least one was found, so the loop cannot pass over an empty glob. `validate_shared_blocks(required=...)` already reports a missing block as missing, so call it per skeleton and add no second check. Judge the content as the code it will become in nine other repositories: no path that exists only here, placeholders consistent between skeletons. |
| 3b | high | opus | none | The skeletons hold their diff range in one `AUDIT_RANGE` variable, as this repository's runbook does, and carry the warning that goes with it. This is development#616 and development#631 reaching the skeletons before the skeletons reach nine repositories: an unqualified `<branch>...HEAD` has two failure modes, a stale local branch ref that silently widens the audit and -- against work that has already merged -- an empty range that reads as a clean audit rather than as no audit, and `A..B` excludes `A`, so a direct landing is read as `<first>^..<last>`. A runbook written without this is born with the defect, and a skeleton is the one place to fix it once rather than nine times. Say in `templates/push-audit/README.md` that the range is the first thing to check in an adopted copy. Parameterise `PushAuditRunbookRangeTest` and `PushAuditRunbookPathspecTest` over the root `PUSH-AUDIT.md` plus every `templates/push-audit/*/PUSH-AUDIT.md`, asserting the glob matched at least one skeleton (the empty-glob guard 3a specifies). Parameterising is not enough: `BARE_RANGE_RE` matches only `main...HEAD`, so `develop...HEAD`, which eight of the nine adopters would write, passes it. Widen it to any unqualified left-hand side, a placeholder included, and to a bare `$AUDIT_RANGE` outside a defaulted expansion, and show each form failing. The skeletons write the default as `origin/<default-branch>...HEAD`, which git rejects by name if an adopter forgets to fill it in. A skeleton with a bare range or an option after `--` fails here rather than in nine adopters. `PushAuditRunbookPathspecTest.test_every_git_command_is_found` asserts `assertEqual(15, len(self._commands()))`, a count specific to the root runbook and the guard against an empty list: keep it as a per-file expected count (root 15, each skeleton its own, read off the skeleton) alongside a per-file `assertGreater(len(...), 0)`, and never delete or loosen it to go green. `_commands()` takes a path for this; `PushAuditPlanReferenceGrepTest` deliberately stays on the root file only. The rule itself is 3h's block, which has settled development#631, so the prose around it states only what is specific to a skeleton. |
| 3c | medium | sonnet | none | Add `templates/push-audit/mechanical/` with one appendix per language family the nine span -- python, rust, docs-only, and patches-for-upstream for open question 1 -- each giving the wave-1 command set and greps for that family, including the `plan-references-in-code` grep adapted to its comment syntax and file extensions. These are fragments to paste into a skeleton's wave 1, not whole documents. No `node` appendix: none of the nine has any JavaScript. Add one case for each of python, rust and patches to `scripts/tests/test_push_audit_appendices.py`, mirroring `PushAuditPlanReferenceGrepTest`: a fixture file in that language with a plan reference in a comment must match, and one under a plans directory must not. The docs-only appendix has no such grep, because the root one excludes `*.md`, and says so. Two of the Python six differ from the rest and the appendix covers both: `library-utilities` runs only flake8 under `tox`, and `client-python` runs its tests from `pre-commit`. Keep the Python family's commands consistent with what the fleet's Python repositories actually run (`tox`, `stestr`, `pre-commit`), read off their `tox.ini` rather than assumed. |
| 3d | medium | sonnet | none | Document the whole thing where a human will find it: `docs/templates.md` (written as the third shape with a skeleton, not a fourth: the same kind of regions as `templates/merge-process/`, under its own criterion, the difference being that an adopter starts from a file nothing compares; rewrite the page's 'ships no document' clause so the shape is defined by where drift is caught, inside delimited shared-wording regions in each adopter's own file, with two members, one shipping no document and one shipping a skeleton nothing compares -- and contrasted with `templates/source-size-ratchet/`), `templates/shared-blocks/README.md` (its 'Updating a block' procedure gains the skeleton copies and the 2c/3a tripwire that fails when they are not re-copied. Its 'Nothing sweeps the fleet afterwards' paragraph is **not** touched here: 1b already amended it with the exception, and re-adding the sentence is the failure this instruction used to invite. Read the paragraph first; if the sentence is absent, 1b did not land and that is the finding), an entry for `templates/push-audit/` in `README.md`'s `## Templates` list, a paragraph in `docs/audits/push-audit.md` explaining the skeletons and the block set (`docs/consistency-audits.md` has no per-criterion sections), leaving that page's `## Template` section to 4b, and the summary-and-link in `README.md` if the documentation links changed. `.claude/skills/standards-alignment/SKILL.md` gains a step in its Recommended order, before 'Add the repo to the audit matrix', that picks a skeleton from `templates/push-audit/README.md`, fills in the blast-radius section and adds the `AGENTS.md` reference. `AGENTS.md` changes only if a convention changed -- adopting a skeleton is one, so a line is likely warranted, and it must be a line and not a transplanted explanation. `ARCHITECTURE.md` does not change: no component moved. |
| 3e | high | opus | none | Create `templates/audit-range/` with `audit-range.sh`, `test-audit-range.sh` and `README.md`, installed as `tools/audit/audit-range.sh` and `tools/audit/test-audit-range.sh`, to *The resolver's contract* below. Read all three resolvers and their tests on their default branches first (decision 9 has the table), carry over the strictest behaviour of each, and add a row to the contract for any case an old test covers that the table does not, so the template is frozen before 3g. Settle `AUDIT_PATHS` and `--commits-file` by evidence, measuring what calls each and why: `plan-range.sh` itself calls `AUDIT_PATHS` belt-and-braces once there is one range per merge, and a commits file can become one `<sha>^..<sha>` member per commit, so drop both unless a use survives, and record the finding. Answered by the survey: drop both. *Consumers the interface must serve* below lists what the three adopters call today; settle the interface against it before writing any script. No project-specific function goes in. The test script has a case for every row of the contract's table, builds its own throwaway repositories with a committer identity set and a bare repository cloned over a filesystem path as `origin`, and so needs neither network nor any checkout's history; it unsets the inherited `GIT_*` and `AUDIT_RANGE` variables and points git's global and system configuration at `/dev/null` before its first git command, as `ryll`'s does, because it runs as a hook and a leaked `GIT_DIR` would turn it on the real repository; it is run by this repository's suite from `scripts/tests/test_templates.py` or a module beside it. Prove each row and each numbered rule with `mutation-check`, each mutant under `timeout`. The README covers the interface, the statuses, landing order, the `set-head` opt-in, that uncommitted changes are invisible by design (new to `instar` and `kerbside`), and that an inline runbook command takes one range, quoted, and is run once per landing while a script takes the list: the two agree, and development#631 is about the wording and not this. Add `templates/audit-range/` to README.md's `## Templates` list. 3f freezes both scripts into the adopters, so keep every comment block to 15 lines or fewer, or land a `tools/comment-block-baseline` entry here with a stated reason, and narrow any shellcheck disable directive to its own line with its reason. |
| 3f | medium | opus | none | Add an `audit-range-template` criterion, titled `Audit range template`, by the six-file procedure in *Adding a criterion* in `docs/consistency-audits.md`. It applies to a repository that tracks any of `tools/audit/audit-range.sh`, `tools/audit/audit-scope.sh` or `tools/audit/plan-range.sh`; it fails where either installed file is missing or differs from its template by a byte, where either legacy name, `tools/audit/audit-scope.sh` or `tools/audit/plan-range.sh`, is still present, and where the literal install path of the test script appears in no workflow file under `.github/workflows/`. A hook `entry` does not count: neither `kerbside` nor `instar` runs `pre-commit run --all-files` in CI, so a hook alone would pass there while CI never ran the test. The specification says beside the fourth-resolver limit that an indirect caller, such as a `tox` target, is not recognised. Any new test or check module 3e and 3f add counts toward the review-coverage exception below. Compare bytes as `review-tracking-templates` does, reading the adopter's copy through `repo.read_blob()` and the template through `read_within(DEVELOPMENT_ROOT, ..., binary=True)`, raising `ToolFailure` when the template is unreadable, so the comparison stays inside the guarded opens that `scripts/tests/test_containment.py` enforces (`scripts/audit/checks/review.py:384-406`). `audit-range.sh` is deliberately not a legacy name, because it is the install path: `ryll`'s pre-adoption copy is caught by the byte comparison. The legacy names are listed because without them the repositories that most need the template would be `not_applicable`. State the limits in the specification: a fourth resolver written under another name is not noticed, and a repository that removes both installed files returns to `not_applicable` by design, because the template is offered and not required. Predict, then measure with `tools/audit-snapshot.sh`: `instar`, `kerbside` and `ryll` fail, every other repository is `not_applicable`, and no other criterion moves. With the criterion in place, say in `templates/audit-range/README.md` that it is what catches drift, and add the line to `docs/templates.md` that puts the template beside `templates/source-size-ratchet/` as a byte-compared script template. The criterion adds one to the registry count, so the same pull request re-counts `CHECKS` and updates the two spelled-out counts, "the other 83 of the 84 registered checks" in open question 1 and "84 check ids" in decision 7, to the measured value (83 before this change, 84 after it, measured on 2026-12-29). |
| 3g | high | opus | worktree | Adopt it in `kerbside`, `ryll` and `instar`, one worktree and one pull request each, **`kerbside` first** because it is the one whose audit passes over an empty range today. Copy the two files byte for byte, move that repository's wave-1 and mechanical wave-2 scripts (`wave1.sh` and `wave2-mechanical.sh` in all three, re-measured by grep) onto the new interface, each still resolving the range before its first check and exiting with its own bad-range status, delete the old resolver and its tests, wire `tools/audit/test-audit-range.sh` into that repository's CI the way it already runs shell tests, always from a workflow step, because that is what 3f looks for (`ryll` has one in `ci.yml` and keeps its `audit-range-test` hook, both re-pointed; `kerbside` and `instar` gain a step). Where 3e drops `AUDIT_PATHS`, remove or re-express every call site that sets it, re-measured by grep, and report a surviving use back to 3e's decision rather than working around it locally, list both installed paths in that repository's `tools/comment-block-exclude` where it has adopted the comment pass (the pass is inert without a `tools/comment-block-baseline`), never a baseline entry, per `templates/source-size-ratchet/README.md`'s byte-identical-copy rule: a baseline entry would fail every later template re-sync that lengthens a comment, in every adopter at once, confirm the installed copy passes that repository's own shell lint unchanged, and update that repository's `PUSH-AUDIT.md` and any documentation that names the old variables or options. The installed copies become reviewed by `review-tracking.py import` once the session here marks the three `templates/audit-range/` files, so an adopter's `review-coverage` may move in the interval, which is why the files are byte-identical rather than adapted. Do not change what any check looks for. Remove the old scripts' entries from `tools/comment-block-baseline` (`plan-range.sh` in `kerbside`, `audit-range.sh` in `ryll`, two in `instar`). 3i has already put `audit-range-rule` and the defaulted form in the runbook, with a note naming the variables or options the scripts still take: delete that note, which this step makes false. `instar` keeps its `scope.patch` handover, which the block permits. Consumers outside the wave scripts, re-measured on 2026-12-29: in `instar`, `scope-patch.sh`, `source-size.sh`, `test-source-size.sh`, `tools/verify-info-output-parity.sh` and two steps in `functional-tests.yml` (the audit-scope and source-size tests), and `docs/development/conventions.md`, with `audit_scope_parity_filter` and `audit_scope_parity_names` moving to a file of `instar`'s own along with their tests, and with them every parity case now in `test-audit-scope.sh`, which this step deletes; in `ryll`, `wave1-checks.sh`, `test-wave1-style.sh`, the `audit-range-test` hook, `ci.yml`, `docs/ci.md` and `docs/development.md`; in `kerbside`, `tools/README.md`, `kerbside/tests/unit/tools/test_plan_range.py` and the `-RANGE` arguments `wave1.sh` hands to `tox -eflake8`, which exits 1 when handed no member and so needs a whole-tree fallback for an empty default. `kerbside`'s `wave2-mechanical.sh` exits 1 on a bad range today and gets a status of its own. A case an old test covers and the template's does not is ported into the template, not into the copy; 3e should have caught it, and a template edit made during the phase is followed in the same series by a byte-resync pull request to every repository already adopted, with the criterion re-run for all adopted repositories before the phase closes. Verify each repository four ways and record the results: the new criterion reports `pass` for it before its pull request merges; over one landed plan's recorded merges, the old and new scripts name the same files, with every difference explained; an explicit empty range is refused; and an unset `AUDIT_RANGE` on a branch behind its remote still audits against the remote. Start each after 1c's and 2d's pull requests to that repository have merged, since all three edit its `PUSH-AUDIT.md`. Audit each landing with the receiving repository's own `PUSH-AUDIT.md`, as 1b's exception requires, and record it in a landing table in this phase's execution notes. Close that repository's `Consistency: Audit range template` issue if one is open. The last landing comments on development#616 naming the three repositories whose scripts are fixed. |
| 3h | high | opus | none | **Runs first.** Two edits to the shared blocks, in one pull request. *First, development#631:* reword bullet 2 of `plan-push-audit-phase` and bump it to v6. It says the phase covers what every phase landed, together and not only the last one; that this is read from the recorded landings, either as one pass per landing with the findings pooled or as the union of the per-landing diffs; and never as one span from the first landing to the last, which holds other people's work. Both forms are allowed because `shakenfist` does the first and `andris`, `instar`, `kerbside` and `ryll` do the second. Keep the reason bullet 2 gives for looking across phases. Resync `PLAN-TEMPLATE.md` and this repository's live plans in the same commit, or two tests fail (`test_plan_template_blocks_are_current` and `test_this_repository_passes_its_own_criterion`); leave terminal plans alone. *Second, development#616:* write `templates/shared-blocks/audit-range-rule.md` v1 to *What the range block says* below, embed it in this repository's `PUSH-AUDIT.md` in place of the prose it duplicates, and then add it to `PUSH_AUDIT_BLOCKS`, in that order, because this repository is in its own matrix. The files merge `5ebc7342` changed are the checklist: `docs/audits/push-audit.md` (*What we check* and *Recently enforced*), the required list in `templates/shared-blocks/README.md`, and the fixture, tuple and `test_<name>_is_required` in `scripts/tests/test_plans.py`. Predict, then measure over fresh clones with `tools/audit-snapshot.sh`: `push-audit` fails in the other thirteen audited repositories, `plan-template` wherever v5 was current, `plan-shared-blocks` where a live plan embeds it, and nothing else moves. Run `mutation-check` on any new assertion. |
| 3i | medium | sonnet | worktree | The sweep for 3h: one worktree and one pull request per repository, opened together as soon as 3h merges and merged before the next Sunday 18:00 UTC run, because 3h makes every runbook without the block, and every `PLAN-TEMPLATE.md` that carries v5, non-compliant at once. Measure the list by running `plan-template`, `plan-shared-blocks` and `push-audit` over fresh clones rather than trusting this row: expected are the fourteen audited repositories less this one, plus `client-python-ova`, `kerbside-patches` and `private-ci`, less any that carry neither block. Each pull request resyncs `plan-push-audit-phase` to v6 in `PLAN-TEMPLATE.md` and in live plans only, together with any other stale block in those files, most often `subagent-step-guidance`, which fails the same two criteria already. It also embeds `audit-range-rule` in `PUSH-AUDIT.md`, replacing what it duplicates and moving that runbook's own commands and briefs onto the defaulted form. The size differs: about twenty literal ranges in `divergulent`, about twelve in `hunkydory`, nineteen bare `$RANGE` lines in `shakenfist`, and almost nothing in `sfui`, `client-python-k3s` and `occystrap`, which state no range today. **`kerbside`, `ryll` and `instar` change their runbooks before their scripts**: move their briefs onto the block too (five in `ryll` and five in `kerbside` hard-code `develop...HEAD`; `kerbside`'s closes kerbside#915), and add a note after the block saying which variables or options their wave scripts still take, and that an empty explicit range passes in `kerbside`'s until 3g. Do not touch the scripts. `shakenfist` starts from shakenfist#5453 and waits for it; its pull request also covers the briefs `MERGE-TEMPLATE.md` reaches by name, and closes shakenfist#5467. The last landing other than `shakenfist`'s closes development#631, and comments on development#616, which stays open for `shakenfist` and 3g. Audit each landing with that repository's own `PUSH-AUDIT.md` and record it in the landing table. |

**What the range block says.** `audit-range-rule` states these things and
names no branch:

1. Fetch first. The default range runs from the remote-tracking default
   branch to `HEAD`, three dots, and is never written against a local
   branch.
2. A command holds that default in the expansion,
   `"${AUDIT_RANGE:-origin/<default-branch>...HEAD}"`, with the
   repository's own branch spelled in its own commands. An unset
   variable then audits the branch, where a bare `$AUDIT_RANGE`
   compares the working tree with the index and reads nothing.
3. Work that has landed is audited from its recorded landings:
   `<sha>^1..<sha>` for a merge, `<first>^..<last>` for a direct
   landing. Several are read one at a time or as the union of their
   diffs, never as one span.
4. A sub-agent's shell inherits nothing. Whoever starts a review gives
   it the resolved range or a patch file made from it. This holds
   equally for a brief another document names, such as one
   `MERGE-TEMPLATE.md` points at.
5. Every report states the insertion and deletion totals it read. An
   empty diff, or totals that do not match the range, is no audit and
   not a clean one.

It permits the patch file and does not require it: `instar`'s handover
is the strongest form, but it needs a script most adopters do not have.

**The resolver's contract.** 3e implements this, 3f freezes it and 3g
adopts it. The table is both the behaviour and the test list: every row
is a case in `test-audit-range.sh`, so a case nobody has decided is a
missing row rather than a gap between two sentences. The rows were
corrected on 2026-12-29 against the three resolvers and real history;
*What the survey found* says what changed.

`audit-range.sh` is bash. A wave script sources it; it is run directly
only to turn landings into an `AUDIT_RANGE`. The only input that selects
the audited commits is `AUDIT_RANGE`, the name the runbooks already
use. It defines:

* `audit_range_resolve`: sets `AUDIT_RANGE_MEMBERS`, an array of
  resolved members, and `AUDIT_RANGE_HEAD`, the commit content is read
  at. A member is stored as `<base-sha>..<head-sha>`, with `A...B`
  already reduced to its merge base, so a caller can read both ends.
  With no members, `AUDIT_RANGE_HEAD` is `HEAD`. Returns non-zero for
  every *fatal* row below.
* `audit_range_files [pathspec...]`: the paths the members changed,
  NUL-separated, omitting any absent at `AUDIT_RANGE_HEAD`.
* `audit_range_show <path>`: that path as of `AUDIT_RANGE_HEAD`.
* `audit_range_diff <git diff arguments>`: `git diff` once per member,
  the member placed before any `--` the caller passes.
* `audit_range_member_diff <member> <git diff arguments>`: the same for
  one member, for a caller that writes something between them.
* `audit_range_summary`: the lines a wave script prints last, which
  repeat any warning, because the opening one has scrolled away. Returns
  non-zero if there are no members (a member that only deletes files is
  still a member), so a wave script can fail on it, as
  `ryll`'s does today and continues to.

Rules that hold throughout:

1. The readers cover the union of what each member landed, never the
   span between them. Members are given in landing order, and content is
   read at the last one's head, never from the working tree.
2. The default branch is never spelled, because the fleet has both
   `main` and `develop`, and a local branch ref is never a fallback.
   "Landed" therefore means landed on the remote: `kerbside`'s test that
   a merge not yet pushed can be audited is dropped on purpose.
3. The resolver never writes to the caller's clone. Fetching is the
   caller's job, as step 2e does it. `git remote set-head origin -a` is
   an opt-in the README documents.
4. Every `git diff` pins the configuration that changes its output, as
   `instar`'s does.
5. A member is split on `...` before `..`, with globbing disabled; each
   endpoint is checked with `git rev-parse --verify <rev>^{commit}`,
   which cannot take a range itself; and the member is then passed as
   one quoted argument, with `--` before any pathspec.
6. Every fatal message names the member or ref at fault and what to
   write or run instead.

An empty default warns and an empty explicit range is fatal. Somebody
running the runbook on a branch that has already merged still wants the
whole-tree checks, and the closing summary says that nothing was
scoped. Somebody who names a range is asking for exactly that range to
be audited. The README gives this reason beside the statuses.

| Input or state | Outcome |
|----------------|---------|
| `AUDIT_RANGE` unset, or set to the empty string | `origin/<default>...HEAD`, the default branch read from `refs/remotes/origin/HEAD` |
| Same, on a branch behind its remote | Resolves against the remote-tracking ref, not a local branch |
| Same, and its diff is empty | Warns; returns zero; no members; unscoped checks run; the summary repeats it and returns non-zero |
| Same, `HEAD` is unborn | Fatal, no default: there is nothing to audit. An explicit member naming `HEAD` there is a bad range, because it is not a commit |
| Same, `refs/remotes/origin/HEAD` absent | Reads the name with `git ls-remote --symref origin HEAD`, with prompts off, ssh in batch mode and a short `timeout` |
| That lookup fails, times out, or finds no HEAD | Fatal, no default |
| Same, no `origin` remote | Fatal, no default: set `AUDIT_RANGE` |
| Same, the name resolves but `refs/remotes/origin/<default>` is absent | Fatal, no default: `git fetch origin <default>` |
| Same, no merge base with `HEAD` | Fatal, no default: the clone is probably shallow |
| `AUDIT_RANGE` set, whatever its value but empty | No default-branch lookup |
| `AUDIT_RANGE` only whitespace | Fatal, bad range: the caller meant to pass one, and a substitution came back with nothing |
| `A..B` or `A...B`, or several separated by any run of whitespace, forms mixed | Resolves, one member each |
| `A..`, `..B`, `^rev` or a bare revision | Fatal, bad range: write `<sha>^..<sha>` for one commit |
| A member that begins with `-`, holds a glob character, or names something that is not a commit | Fatal, bad range; a glob is never expanded |
| `A...B` with no merge base | Fatal, bad range |
| Any member whose diff is empty, measured from the merge base for `A...B` | Fatal, bad range, even when another member's is not; the message says to leave out a landing that changed nothing and to record that it was read and empty |
| `A..B` where `A` is not an ancestor of `B` | Fatal, bad range: additions would read as deletions. The message says to write `A...B` for a branch, or to swap reversed ends. Checked after the empty diff, so `X..X` is reported as changing nothing |
| A member's head is not an ancestor of the next member's head | Fatal, bad range: content would be read from before the change |
| Uncommitted changes in the working tree, untracked files that are not ignored among them | Warns that they are not audited; content is still the head's |
| A path a member changed that is absent at `AUDIT_RANGE_HEAD` | Not listed by `audit_range_files` |
| A path deleted by one member and added back by a later one | Listed |
| A path that is not ASCII, or holds a space or a glob character | Listed and shown exactly |
| `audit_range_show` on a path absent at the head | Prints nothing, returns non-zero |
| `audit_range_files` with a pathspec | Filtered to it |
| `audit_range_diff` under a `diff.*` or `core.*` setting that changes output | Output unchanged |
| A reader called before `audit_range_resolve`, or after it failed | Returns non-zero with a message; never an empty answer |
| A member with an unreadable blob | `audit_range_diff`, `audit_range_member_diff` and `audit_range_show` return non-zero and print nothing; never a shorter answer. `audit_range_files` reads trees, so it still lists every path, unless finding renames needs that blob, when it fails too |
| Run directly, with merge SHAs, oldest first | Prints the bare value, `<sha>^1..<sha>` for each, space-separated, ignoring any `AUDIT_RANGE` already set. The default branch is looked up as for an unset `AUDIT_RANGE`, with the same statuses |
| Same, a SHA is not a merge commit, is not on the default branch's first-parent chain, or is out of order | Fatal, bad range; for a direct landing the message says to write `<first>^..<last>` by hand. Being an ancestor is not enough: a merge of the default branch into a topic branch is one, and holds everybody else's work |
| Same, with no arguments | Fatal, bad range: prints the usage |
| Same, on any failure | Prints `derivation-failed` to stdout as well, which no later resolve accepts |

Fatal rather than warn-and-drop for an empty member is deliberate: a
member the tool quietly drops is the silent skip this block exists to
stop. The auditor leaves that landing out of `AUDIT_RANGE` by hand, and
the push-audit phase names it and records that its diff was empty, so
the exclusion is written down rather than inferred from a shorter range.
Three merges in the three adopters are of this shape.

`audit_range_resolve` returns one status for *bad range* and another for
*no default*, and a direct run exits with the same two. 3e picks the
numbers, avoiding 1, 2, 127 and 128+N, which git and the shell use, and
the README lists them. The README's usage checks the status:
`AUDIT_RANGE="$(tools/audit/audit-range.sh <sha> ...)" || exit 1`, then
`export AUDIT_RANGE` on its own line. The single-line
`export AUDIT_RANGE="$(...)"` form hides the script's exit status, as
`kerbside`'s `eval` does today, and an empty value would then audit the
default range; `derivation-failed` is printed so that the next resolve
is fatal even where the usage has been copied into that shape. A wave
script tests only for non-zero and exits with a status of its own,
because all three already number theirs (a bad range is 6 in `ryll` and
in `kerbside`'s wave 1, and 9 in `instar`).

**Consumers the interface must serve.** Beyond the functions above, the
three adopters today use: `instar`'s added-files-only listing
(`--diff-filter=A` through `audit_range_diff` serves it), a `-M` rename
listing, and a header per commit in `scope-patch.sh`
(`audit_range_member_diff`); `ryll`'s listing of the whole tree at the
audited head (`git ls-tree` at `AUDIT_RANGE_HEAD`) and its
`AUDIT_RANGE_USABLE` flag (the member count); and `instar`'s parity
script, which needs both ends of the first and last member and whether
the range was given (`AUDIT_RANGE` itself). `instar`'s long-line check
reads the working tree and moves to `audit_range_show`. `--commits-file`
becomes `<sha>^..<sha>` members, which must now be in landing order.

**Ordering.** Three pull requests here and two sweeps:

| Order | Steps | Lands as |
|-------|-------|----------|
| 1 | 3h | The pull request that carries this phase's plan |
| 2 | 3i | One pull request per repository, in the audit week 3h merges in |
| 3 | 3a to 3d | One pull request here |
| 4 | 3e, 3f | One pull request here |
| 5 | 3g | `kerbside`, then `ryll` and `instar` |

3a waits for 3h, because the skeletons embed its block; 3 and 4 do not
wait for 2. 3d lands before 3e and 3f, because all three edit README.md's
`## Templates` list or `docs/templates.md`. 3g waits for 3f, and for
3i's pull request to the same repository, since both edit its
`PUSH-AUDIT.md`. The review session 3a calls for comes after 3f. Phase 5
waits for 3a to 3d. Phase 4 waits for all of it, because 4c predicts
which criteria move.

**What the survey found** (2026-12-29, over fresh clones). The errors
below are corrected above, at their source.

* *3h was not ready to run.* It needs development#631 settled first,
  which no step did; the skeletons need its block; and a block that names
  `AUDIT_RANGE` is ahead of the scripts in `ryll` and `instar` until 3g
  changes them. It is now 3h and 3i, and runs first.
* *development#631's own proposal is too narrow.* It asks for one pass
  per merge, and four runbooks take a union instead.
* *3b's guard passed the commonest mistake.* `BARE_RANGE_RE` matches only
  `main...HEAD`.
* *"Selects no commits" does not detect an empty audit.* In all three
  adopters `origin/develop...<landed sha>` counts 11 to 17 commits and
  changes no file. Three real merges (`ryll` `608dd2dd99` and
  `2edb002893`, `kerbside` `d96b2a25f7`) have commits and an empty diff,
  which every resolver refuses today. The rule now reads the diff.
* *The derivation could fail quietly.* `eval "$(...)"` returns success
  when the command inside it fails.
* *3f would have passed an untested copy*, by accepting a hook that two
  of the three adopters never run in CI.
* *`ryll` has the brief defect kerbside#915 reports*, on five lines.
* *`divergulent` has no rule for merged work either*, so six runbooks
  lack one and not five.
* *`images` has a runbook*, outside the criterion. This phase leaves it
  alone; 6a rules on it.
* *`node` is not needed*, so the templates stay within the eight files
  the success criteria allow.
* Confirmed: decision 9's table, `kerbside` passing over an empty range,
  83 registered checks, 3f's code references, and no open pull request
  touching the files 3g edits. Landing order holds for the last 300
  merges in each adopter.

**Decisions this phase takes.**

1. **The range block is required as soon as it merges.** Michael chose
   this on 2026-12-29 over offering it first and requiring it after the
   sweep. A forgotten repository then gets an issue from the next audit
   run. The cost is that the sweep has one audit week, and that three
   runbooks change before their scripts do.
2. **`kerbside`, `ryll` and `instar` say so in the meantime.** Between 3i
   and 3g their runbooks carry the block and their wave scripts still take
   the old variables or options. A note after the block names them, so
   nobody sets `AUDIT_RANGE` for a script that ignores it, and 3g deletes
   the note. The alternative was to hold the block until 3g, which would
   leave eleven other runbooks waiting for three scripts.
3. **An unusable default is fatal.** All three resolvers have a tested
   case where a missing default branch only warns. That lets a shallow
   clone report a pass over nothing, which is what the template exists to
   stop. A caller that wants the whole-tree checks alone still gets them
   on an empty default.
4. **The template keeps the derivation**, because three merge SHAs are
   easy to mistype as ranges, and drops `AUDIT_PATHS` and
   `--commits-file`.
5. **The step letters stay.** Later phases cite 3a to 3g, so the new
   steps are 3h and 3i and the table above gives the order.

**Execution notes** (from 2026-12-29, AEDT).

*Back brief.* Michael approved the text of `audit-range-rule` v1 and of
bullet 2 in `plan-push-audit-phase` v6, up to fifteen sweep pull requests
to be opened once 3h merges, and pushing and opening this repository's
three pull requests. 3g's three are to be asked about separately.

*3h checked the block against all fourteen runbooks first.* No statement
is wrong for any of them. One has an edge: `<first>^` does not exist for
a repository's root commit. `andris` has such a landing and says how to
read it, so 3i keeps that passage.

*3h's prediction.* Which repositories fail each criterion was predicted
exactly. How many would newly fail was not: thirteen fail
`plan-template`, and eleven of those already did for another stale
block. The survey had also missed `private-ci`, which `plan-template`
measures, so the sweep is up to sixteen repositories -- one more than
the fifteen the back brief above approved, which was given before the
survey ran. Gate 2 asks for the sixteenth.

*3e runs beside 3h*, in a worktree of its own, because it uses nothing
3h writes. It still lands after 3d.

*3i opened fifteen pull requests on 2026-12-29*, after 3h merged.
Michael approved the one for `private-ci`, which made them fifteen
without `shakenfist`'s. In `ryll` and `instar` the runbook now passes the
range to the wave scripts explicitly, because by default they compare
with the local `develop`. An empty range therefore fails there instead of
passing.

*3a's skeletons were tried, not only written.* The wave one was filled in
for `clingwrap` and the docs one for `cloudgood`. The flat one was not
tried, so its first adopter in phase 5 is its trial.

*3c found that `tox -eflake8` hides earlier commits.* In five of the six
Python adopters it reads only the files changed since `HEAD~1`, so the
Python appendix lints every tracked file instead. `library-utilities` has
one existing error (F824 in `shakenfist_utilities/api.py`), which its
phase 5 pull request meets first. The root runbook's plan-reference grep
missed a reference at the start of a line, and is fixed in this series.
`teneral`'s copy has the same gap.

*3f's prediction held.* Over fresh clones of all 30 repositories in the
matrix, `instar`, `kerbside` and `ryll` fail, the other 27 are
`not_applicable`, and no other criterion changed. The check has a module
of its own, `scripts/audit/checks/audit_range.py`. Two choices the row
left open are in the specification: a workflow line that starts with `#`
does not count as naming the tests, and the executable bit is not
checked, because the template's tests fail when `audit-range.sh` lacks
it. A link to an identical file fails, which `review-tracking-templates`
allows.

**Landing table.** One row per landing outside this repository, filled
in by the step that lands it.

| Step | Repository | Merge commit | Pull request | Audit verdict |
|------|------------|--------------|--------------|---------------|
| 3i | actions | `723120c6` | actions#348 | Wave 1 pass, except the Ansible syntax check, which needs a collection not installed here; `ansible/` untouched; judgment sections answered in one read |
| 3i | andris | `0f82ae9c` | andris#249 | Wave 1 pass; judgment sections answered in one read |
| 3i | client-python-k3s | `5b5ad994` | client-python-k3s#213 | Mechanical checks pass; live cluster exercise not run, no code change; judgment sections answered in one read |
| 3i | client-python-ova | `96d3328e` | client-python-ova#85 | No runbook, so the `plan-push-audit-phase` checklist: `pre-commit` pass; judgment sections answered in one read |
| 3i | divergulent | `1ce90580` | divergulent#207 | Wave 1 pass on the second run; the first hit the flaky test in divergulent#199; judgment sections answered in one read |
| 3i | hunkydory | `891e430d` | hunkydory#209 | `pre-commit` pass; fuzz and container editor tests not run, no code change; judgment sections answered in one read |
| 3i | instar | `19dd1054` | instar#1229 | Wave 1 pass; judgment sections answered in one read |
| 3i | kerbside | `8857be0f` | kerbside#917 | Wave 1 pass; judgment sections answered in one read |
| 3i | kerbside-patches | `461bac70` | kerbside-patches#2245 | No runbook, so the `plan-push-audit-phase` checklist: `pre-commit` pass; judgment sections answered in one read |
| 3i | occystrap | `6daeddaf` | occystrap#273 | Mechanical checks pass; judgment sections answered in one read |
| 3i | private-ci | `ef5732b8` | private-ci#367 | No runbook, so the `plan-push-audit-phase` checklist: `pre-commit` pass; judgment sections answered in one read |
| 3i | ryll | `24ee4763` | ryll#981 | Wave 1 pass; judgment sections answered in one read |
| 3i | sfui | `0bc8a12c` | sfui#102 | Wave 1 pass; judgment sections answered in one read |
| 3i | shakenfist | `f873ee57` | shakenfist#5487 | `tox`, every hook and `mermaid-lint` pass; blocks compared by script |
| 3i | teneral | `fc3dd480` | teneral#54 | Wave 1 pass; judgment sections answered in one read |
| 3i | uncalibrated-sextant | `8c4a8da9` | uncalibrated-sextant#64 | Checks run by hand, as the wave scripts its runbook names do not exist; judgment sections answered in one read |
| 3g | kerbside | `1b53c526` | kerbside#920 | Wave 1 and mechanical wave 2 pass; diff read by the management session, not by sub-agents |
| 3g | instar | `439f5ffd` | instar#1234 | Wave 1 exits 11, because the parity gate refuses a change to itself with no build input; the checks before it pass, and those after it pass with builds stubbed; diff read by the management session, not by sub-agents |
| 3g | ryll | `11f79679` | ryll#1001 | Wave 1 pass, 2,241 tests; mechanical wave 2 has no findings in code; diff read by the management session, not by sub-agents |
| 3g | kerbside | `d844096c` | kerbside#921 | Template resync; every hook and the 149 cases pass |
| 3g | instar | `6ffb88ed` | instar#1236 | Template resync; every hook and the 149 cases pass |

*The template changed after 3g's first adopter.* `instar` showed that the
test script ran `git tag`, which `release-process` forbids there.
development#680 fixed it, and changed again in review after `kerbside`
and `instar` had copied it, so each has a second, two-file landing.

*What 3g measured.* Each adopter's old and new scripts were compared over
landed plans, and every difference is explained in its pull request.
Deliberate breakages caught: 67 of 67 in `kerbside`, 115 of 115 in
`instar`, 99 of 100 in `ryll`, whose survivor changes no behaviour.

*The definition of done, checked on 2026-12-31* over fresh clones of the
30 repositories in the matrix:

* Items 1 and 2 hold at `a15b9103`, for all fourteen repositories,
  `shakenfist` included. development#687, from another plan, then moved
  `plan-references-in-code` to v2, so `push-audit` fails in the other
  thirteen until that plan's own resync lands.
* Item 3 holds. The grep matches 8 to 20 lines in each of five runbooks
  as they stood on 2026-12-28. Today it matches lines in five, none a
  defect: `actions` handling a variable it has just given the default;
  `hunkydory` and `shakenfist` using a range set just before; wrapped
  prose in `images`; and a note in `andris` about one measurement.
* Items 4, 5 and 7 are held by the test suite, which passes. The mutants
  of item 5 were not run again.
* Item 6 holds. An empty range stops `wave1.sh` before its first section
  in all three: exit 6 in `kerbside` and `ryll`, 9 in `instar`.
* Items 8, 9 and 10 hold. development#616 and development#631 are closed.

*Left open.* A brief's inline `git diff "${AUDIT_RANGE:-...}"` takes one
range, so with several landings it fails rather than reading part of
them. The runbooks hand reviewers a patch in that case.
Two problems in adopters' own text are filed rather than fixed:
`teneral`'s grep for plan references misses one at the start of a line
(teneral#58), and `uncalibrated-sextant`'s runbook names wave scripts that
do not exist there (uncalibrated-sextant#67).

**Risks.**

* *3i straddles an audit run.* Every repository not yet merged gets a
  `push-audit` issue, and most a `plan-template` one. 3h does not merge
  until 3i's branches exist and have passed their own checks; if it is
  not merged by Friday it waits for the following Monday.
* *The block's wording is wrong for one runbook and is then in fourteen.*
  The gate below puts the text in front of Michael first, and 3h checks
  each of the five statements against all fourteen runbooks.
* *A reader sets `AUDIT_RANGE` for a script that ignores it*, in `ryll`
  or `instar` between 3i and 3g, and audits the default range instead.
  The note is the only guard, so 3g follows 3f without waiting for
  anything else.
* *3g weakens an audit while tidying it.* Each adopter compares the files
  named by the old and new scripts over a landed plan, and the old test
  cases are ported before the old tests go.
* *A template edit during 3g leaves an earlier adopter behind.* 3f's
  criterion is run over all three before the phase closes.
* *`shakenfist` stays blocked.* Its rows stay open on phase 1's terms, and
  phase 7 does not start before they are filled.

**Definition of done.**

1. `plan-push-audit-phase` is v6, and `audit-check.py` over fresh clones
   reports no repository failing `plan-template` or `plan-shared-blocks`
   because of it.
2. `audit-range-rule` is in `PUSH_AUDIT_BLOCKS`, and thirteen of the
   fourteen audited repositories report `push-audit` as `pass` over fresh
   clones, `shakenfist` excepted while shakenfist#5453 is open.
3. In those thirteen, a grep of `PUSH-AUDIT.md` outside its shared blocks
   finds no command or brief using an unqualified `<branch>...HEAD` or a
   bare range variable. The grep is first shown to match the runbooks as
   they stood at development#660.
4. The bare-range test covers the root runbook and every skeleton, and
   fails for `main...HEAD`, `develop...HEAD`, an unqualified placeholder
   and a bare `$AUDIT_RANGE`, each tried in turn.
5. Every row of the contract and each numbered rule has a case in
   `test-audit-range.sh`, and a mutant of each fails the case meant for it.
6. `audit-range-template` reports `pass` for `kerbside`, `ryll` and
   `instar` and `not_applicable` everywhere else, and
   `AUDIT_RANGE=HEAD..HEAD tools/audit/wave1.sh` exits non-zero before its
   first check in all three.
7. Each skeleton passes `validate_shared_blocks()` with the required list,
   and names no path that exists only in this repository.
8. The landing table has a merge commit, a pull request and a verdict in
   every row, except `shakenfist`'s.
9. development#631 and kerbside#915 are closed, and development#616 is
   closed or open only for `shakenfist`.
10. No runbook still carries the note 3i added about old variables.

**Back brief gates.**

1. Before 3h is committed: the exact text of `audit-range-rule` and of the
   reworded bullet in v6.
2. Before 3i opens anything: permission for up to sixteen pull
   requests -- the back brief approved fifteen, before the survey found
   `private-ci` -- and that 3h and all of them can merge in the same
   audit week.
3. Before 3e is written: the final interface, if serving the consumers
   above changes the contract.
4. Before 3g opens anything: permission for three pull requests.

### Phase 4: Flip the criterion

**Planning effort:** high. The code change is a few lines, but it files
an issue in nine repositories.

**Scope.** In: `push-audit` fails a repository with no runbook, every
place that states the old policy is corrected, and the effect on the
fleet is measured before the merge. Out: writing the nine runbooks
(phase 5), ruling on the seven partially-scoped repositories (phase 6),
and any change to the audit matrix or to an `only_checks` list.

**What the survey found** (2027-01-01, at `c4d53342`). The nine
repositories this plan names are exactly the ones the change reaches: of
the 23 held to the full conventions, 14 have a `PUSH-AUDIT.md` and those
nine have neither file name. All nine have an `AGENTS.md`, and no
repository has an open `Consistency: Pre-push audit file` issue. Five
things in the earlier version of this section were wrong, and are
corrected below:

* The check's tests are in `scripts/tests/test_push_audit.py`, not
  `test_plans.py`. Its `test_not_applicable_without_file` is the only
  test that pins the old result.
* `templates/push-audit/README.md` already sends a reader with a stale
  block to `templates/shared-blocks/`.
* Two places that state the old policy were not listed: the first
  sentence of *What we check* in `docs/audits/push-audit.md`, and a
  comment in `scripts/tests/test_registry.py`.
* The `review-coverage` exception in 4c is not needed. Nothing this
  phase does can change that verdict in a fixed set of clones.
* The baseline is not green. `plan-references-in-code` moved to v2 in
  development#687, so thirteen of the fourteen runbooks failed on the day
  of the survey. `PLAN-bare-plan-labels` resyncs them in its phase 2: one
  of those pull requests had merged and eleven were open, so two of the
  thirteen had no pull request yet. Decision 1's merge gate is a list,
  not a count: the management session names those repositories from
  `PLAN-bare-plan-labels` phase 2 on the day it checks.

**Decisions this phase takes.** Cited as "phase 4 decision N".

1. **One pull request, merged after the v2 resync.** 4a, 4b and 4c's
   record land together, once `push-audit` passes in all fourteen
   repositories that have a runbook. This is the plan's decision 5 (in *Decisions the plan takes*) again:
   nine new failures on top of thirteen unrelated ones make one queue out
   of two problems. The work can be written and reviewed before then.
   Which side of a Sunday run it lands on does not matter.
2. **`PushAudit.template` stays `templates/shared-blocks/`.** The earlier
   version moved it to the skeletons. The attribute gives one link to
   every failing repository, and it cannot tell a missing runbook from a
   stale block. After phase 5 every repository has a runbook, so nearly
   every later failure is a stale block, and the skeletons are the wrong
   place to send it. The finding for a missing file names the skeletons
   itself. `FROZEN_METADATA` therefore does not move.
3. **The effect is measured before the merge, over one set of clones.**
   Both captures read the same clones, one with the checker from this
   branch's base and one with the branch's own. The only thing that
   differs is the code, so no resync or merge between the captures can
   show up as a difference. It also means the measurement does not wait
   for the resync.
4. **The seven partially-scoped repositories need no code.** `only_checks`
   already keeps `push-audit` away from them. The `private-ci` comment
   keeps the exclusion and changes only its reason.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | high | opus | none | In `scripts/audit/checks/required_blocks.py`, `PushAudit.run()` returns `self.skip('No pre-push audit file')` when neither `PUSH-AUDIT.md` nor `PUSH-TEMPLATE.md` is present. Make it `self.fail(...)`, with a finding that says there is no `PUSH-AUDIT.md`, and that the fix is to copy a skeleton from development's `templates/push-audit/README.md`, which says which to pick. The text is published in issues filed on other repositories, so keep it to one sentence and qualify the path with `development`, as the per-block findings already do (`copy_hint()` says "in the development repository"); only the "unknown shared block" message names a bare path, and none of these strings changes. Leave the unreadable-file branch ahead of it, so an unreadable file still fails as unreadable, and leave the legacy-name handling alone. Do not touch `id`, `issue_title`, `spec` or `template` (phase 4 decision 2): `scripts/tests/test_metadata.py` must not change. Rewrite the docstring paragraph that says such repositories are N/A and that requiring a runbook "is a separate decision", stating the rule as it now is with no plan reference. In `scripts/tests/test_push_audit.py`, replace `test_not_applicable_without_file` with a test that an absent file fails, contains both `PUSH-AUDIT.md` and the substring `development's templates/push-audit/README.md`, and carries no `AGENTS.md` finding: `_check({})` supplies no `AGENTS.md` when no runbook is named, so that single case is the no-runbook-and-no-`AGENTS.md` one. Do not add a second test for it. The existing oversize, linked-out and unreadable-legacy tests already cover the other branches: keep them passing unchanged. Run the `mutation-check` skill on the changed branch, each mutant under `timeout`: at least restoring the skip, dropping the skeleton path, and moving the new failure ahead of the unreadable-file branch. |
| 4b | medium | opus | none | Correct every statement of the old policy, with no plan reference in any of them except where a file already links this plan. *`docs/audits/push-audit.md`:* the opening "Repositories that carry a pre-push audit runbook must"; the paragraph beginning "Repositories with no pre-push audit file are N/A", which becomes the requirement, with why the required blocks are the same for everyone and why a skeleton is never compared, keeping its sentences about unreadable files; the fix paragraph under *Template*, which gains the case of a missing file and keeps the `templates/shared-blocks/` lines; the existing paragraph (lines 79-86) saying a first runbook starts from a skeleton and that this criterion reads no skeleton, which folds into the requirement or the fix paragraph and keeps its "does not read the skeletons" sentence, since no other paragraph states it; and a *Recently enforced* entry dated the day of the merge, which names the nine and says they are non-compliant from the next run. *`docs/audits/README.md`:* the `private-ci` paragraph says `push-audit` "has no `PUSH-AUDIT.md` to read until that changes", and the index row for `push-audit.md` becomes "Every repository held to the full conventions carries a PUSH-AUDIT.md, with versioned shared blocks and an AGENTS.md reference". *`scripts/audit/repo.py`:* the `private-ci` comment calls `push-audit` "a no-op either way", which stops being true. Give the real reason: `private-ci` is opted into check by check, and enabling this one would now file an issue for a runbook nobody has decided it should have. *`scripts/tests/test_registry.py`:* the comment above `assertNotIn('push-audit', ...)` gives the old reason too. `audit/scope.py` parses `docs/audits/README.md` by literal phrases, so edit only the sentence and the row named, then run `AuditScopeIsStatedOnceTest` and `python3 scripts/audit-check.py --repo-path . --repo-name development`. Re-read the `plan-history-in-source` pairing sentence in `scripts/audit/repo.py`, `scripts/tests/test_registry.py` and `docs/audits/README.md`, each of which follows a `push-audit` sentence this step rewrites, and leave it alone if it still reads correctly. Finish with a search for other survivors: `git grep -nE -i 'N/A|not applicable|separate decision|optional' -- docs scripts templates .claude AGENTS.md README.md ARCHITECTURE.md PUSH-AUDIT.md ':!docs/plans' | grep -i 'push.audit\|runbook'`, read for anything that still says a missing runbook is N/A or optional, and list what was read and left. |
| 4c | medium | opus | none | Measure the effect on the fleet before the merge. Write the prediction into the execution notes first: exactly nine `push-audit` results go from `not_applicable` to `fail` -- `agent-python`, `client-python`, `client-python-ova`, `clingwrap`, `cloudgood`, `kerbside-client`, `kerbside-patches`, `library-utilities`, `visual-digest-rust` -- and nothing else differs. Make one set of fresh clones of the matrix's 30 repositories with full history (`--filter=blob:none`), and do not fetch in them again. Make a whole second worktree at the merge base (`git worktree add /tmp/base $(git merge-base HEAD origin/main)`), not an export of the checker: `tools/audit-snapshot.sh` finds `scripts/` relative to itself and the checker finds `templates/shared-blocks/` relative to its package, and without the templates every canonical block is reported missing in the baseline, a fleet-wide difference the flip did not cause. Run `tools/audit-snapshot.sh` from that worktree for the first capture and from this branch for the second. It needs the network, `gh` authentication, and `AUDIT_SKILLSAW` pointing at the skillsaw version `consistency-audit.yml` pins. One repository takes from one to two minutes, so split the clones into about six directories, capture those in parallel under `timeout` (the legs share one `gh` token, so a burst of differences under the network heading is expected to be throttling, and the remedy is a serial repeat of the affected repositories), and gather the results by capture. Count the result files, 30 each, before comparing: a killed capture leaves an empty file, which makes `--diff` crash. Then run `tools/audit-snapshot.sh --diff`. Differences under the heading for checks that use the network do not count, but name each. A timeout reading a mach33labs.com sitemap is noise only if a repeat of that repository clears it. Any other difference stops the phase. Run `audit-manage-issues.py --dry-run` over both captures: the second must show exactly nine `Consistency: Pre-push audit file` filings that the first does not, and none for the seven partially-scoped repositories. Compare the two; the absolute count is not the criterion, because the thirteen runbooks red for the v2 bump file issues in both. Record the table in this phase's execution notes. In the same commit, correct "about forty seconds for a dozen clones" in `docs/consistency-audits.md` to what was measured, and say there that the capture needs `AUDIT_SKILLSAW`. |

**Order.** 4a, then 4b, then 4c, in one worktree, with a commit for each.
4c measures the finished text, because the finding is published.

**Risks.**

* *The flip merges while runbooks are still red.* Nothing in the code
  prevents it, so the pull request description names the condition, and
  the management session checks all fourteen the day it is ready to
  merge.
* *The finding's text is wrong and reaches nine issues.* The management
  session reads it in 4c's dry run, as it will be filed.
* *A repository joins the matrix, or one of the nine gains a runbook,
  before the merge.* The nine are compared with the live default branches
  again on the day of the merge, and the *Recently enforced* entry is
  corrected to match.

**Definition of done.**

1. With neither file name present the check fails, and the finding names
   the substring `development's templates/push-audit/README.md`, the same
   one 4a's test asserts. Every mutant in 4a is caught.
2. `git diff origin/main -- scripts/tests/test_metadata.py` is empty.
3. This finds nothing. At `c4d53342` it finds five lines:

   ```
   git grep -nE 'no-op either way|with no pre-push audit file (at all )?are N/A|read until that changes' \
       -- docs scripts ':!docs/plans'
   ```
4. Over one set of clones, `--diff` shows nine changed `push-audit`
   results and nothing else outside the checks that use the network.
5. The dry run over the second capture shows nine `Consistency: Pre-push
   audit file` filings that the first does not, all for the repositories
   named, and none for a partially-scoped one.
6. `push-audit` passes in all fourteen repositories that have a runbook
   when the pull request is offered for merge, or Michael has accepted
   the named exceptions at the back brief gate, with the repositories
   and the reason recorded in the execution notes.
7. `pre-commit run --all-files` passes.
8. `docs/audits/push-audit.md` carries a *Recently enforced* entry dated
   the merge day naming the nine, `docs/audits/README.md`'s index row
   states the requirement, and `docs/consistency-audits.md` gives the
   measured capture time and names `AUDIT_SKILLSAW`.

**Back brief gates.**

* Phase 4 decision 2, which reverses the earlier brief, is settled: Michael
  chose to keep the link on 2027-01-01.
* When to merge (phase 4 decision 1), once 4c is recorded: whether to
  wait for a resync that is held up in one or two repositories.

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
1c, 1d, 2e, 3g, 3i and 5a-5c record for their own landings in the other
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
* `scripts/audit-check.py` run against this repository reports no new
  failures, and the nine verdicts that moved are the nine phase 4c
  predicted, with no movement in any other criterion and none in any
  repository held to `only_checks`; the criterion 3f adds is measured on
  its own, before that. The one accepted exception is `review-coverage`:
  phase 3 adds up to eight files under `templates/push-audit/`, three
  under `templates/audit-range/`, one criterion specification and any
  new test or check module 3e and 3f add, `.vscode/review-scope.toml`
  includes `*.md` and `*.sh` and excludes only `docs/plans/*`,
  `PLAN-*.md` and a short generated list, so every skeleton, appendix,
  audit-range file, new check and test module and the criterion
  specification enters whole-file human review scope, and five
  unreviewed files is the threshold. The files 3f modifies
  (`registry.py`, `test_metadata.py` and `docs/audits/README.md`'s
  spec-index line) are re-read in the same session, and any mark they
  carry when 3f lands is pruned; several are unreviewed already. The
  exception closes when the review session 3a calls for lands -- which
  must cover the appendices 3c adds, the three audit-range files, the
  new check and test modules and the criterion specification as well as
  the skeletons -- and it is the only new failure this plan accepts
  here. In `kerbside`, `ryll` and `instar` the same criterion may fail
  for the two copies 3g installs, until that session is imported there.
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
* `kerbside`, `ryll` and `instar` carry `templates/audit-range/` byte
  for byte, neither of the two legacy resolver names survives in any
  of them, and `AUDIT_RANGE=HEAD..HEAD tools/audit/wave1.sh` fails in
  each before its first check, with the resolver's empty-range message
  and a non-zero exit status.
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
  skeletons being born with it, and 3g fixes the scripts in `instar`,
  `kerbside` and `ryll`; carrying the fix to the inline commands in
  the five existing copies is that issue's own work.
* **development#631** -- `plan-push-audit-phase` v5 and the
  repositories' runbooks gave contradictory instructions for a push
  audit's range, and three phases independently stopped and corrected
  their own plan at source. v6 settles it: the audit reads the recorded
  landings, one at a time with the findings pooled or as the union of
  their diffs. 3i carries v6 to the other repositories and closes the
  issue.
* **development#611** and **development#614** -- the block's range
  rule and cross-repository citation rule, and the fact that nothing
  verifies the `Merged` column every push audit depends on. Phase 7
  depends on that column being right in this plan's own table.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
