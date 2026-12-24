# Protect development's default branch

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

`shakenfist/development` is a moving-ref source, and nothing stops a
direct push to its default branch. This was raised as #393 by the
automated review of #392 and is recorded as a *Known gap* in
`docs/audits/moving-ref-source-protection.md`.

**What the fleet runs from here.**
`templates/review-tracking/ci-prune-reviews.sh` clones this repository
with no ref pin, exports it as `SHAKENFIST_DEVELOPMENT`, and
`templates/review-tracking/review-tracking.sh` then `exec`s
`scripts/review-tracking.py` out of that clone. That happens in the
`prune-reviews` job of all eight adopters listed in
`templates/review-tracking/README.md`, so whatever `main` holds when
one of those jobs starts executes inside it.

**What protects `main` today.** One repository ruleset, read on
2026-11-18:

| Field | Value |
|-------|-------|
| id | `21132499` |
| name | Protect default branch history |
| enforcement | `active` |
| rules | `deletion`, `non_fast_forward` |
| bypass_actors | `[]` |

`shakenfist/actions`, the other moving-ref source, carries
`deletion`, `non_fast_forward`, `pull_request` and
`required_status_checks`, with the review-marks App
(`shakenfist-review-marks`, actor id 5538020) as its only bypass;
`PLAN-workflow-ref-trust.md` phase 2 put that there.

**Why the fix in #393 cannot simply be applied.** Adding the two rules
today would refuse three automated writers and wedge one class of
pull request:

| Writer | How it reaches `main` now | Under the two rules |
|--------|---------------------------|---------------------|
| `prune-reviews.yml` (every push, and daily at 04:23 UTC) | `PUSH_TOKEN` falls back to `github.token`. The workflow already supports the App: its `Mint the push token` step runs when `secrets.REVIEW_MARKS_APP_KEY` is set, and was `skipped` in run 44094308347 on 2026-11-17. The `review-marks` environment exists with the correct `main`-only branch policy (and `bypass-actor-identity` reports this repository compliant), but holds no key. The adopter table records development as pushing with `GITHUB_TOKEN`. | Refused: GitHub does not accept the built-in Actions app as a bypass actor. |
| `consistency-audit.yml` `update-docs` (Sunday 18:00 UTC) | `scripts/commit-audit-docs.sh` runs `git push origin main` with the `GITHUB_TOKEN` that `actions/checkout` persisted, in the `audit-write` environment. | Refused, and the compliance page silently stops updating -- which is the failure `report-failure` exists to make loud, so it would at least file an `audit-failure` issue. |
| `export-repo-config.yml` (daily 00:30 UTC) | The shared workflow in `shakenfist/actions` pushes `export-repo-config-<date>` and opens a pull request with `GITHUB_TOKEN`, only when the exported settings changed. The last one was #39 on 2026-08-22, merged by hand. | Its pull request opens, but events created by `GITHUB_TOKEN` do not trigger `pull_request` workflows, so no required check ever reports and the merge button never appears. The ruleset change itself changes the exported settings, so the first such pull request arrives the morning after phase 3. |
| Review-only pull requests (`reviews` branches such as #420 and #423) | `ci.yml` filters `REVIEWS.md` and the `.vscode` weaudit files at the trigger, so the workflow never starts. #420's check rollup holds no `Lint and test`. | Wedged: a required check that never reports blocks the merge forever. A skipped job satisfies a required check; a workflow that never starts does not. |

Two further facts shape the design:

* `expensive-lane-path-filter` already states the rule phase 1
  follows: a workflow backing a required status check must filter
  with a `dorny/paths-filter` job feeding job-level `if:`
  conditions, never trigger-level `paths-ignore`. So today's `ci.yml`
  becomes non-compliant with our own standard on the day its checks
  are required. `shakenfist/actions`' `ci.yml` is the worked example.
* The filter job has to be a required check too. If it fails, every
  job gated on it is skipped, and a skipped required check passes: an
  unrequired filter job that errors waves the pull request through
  unchecked. `actions` requires its `Check paths` for that reason.
  Here `codeql-analysis.yml` already has a job named `Check paths`,
  and a required context is matched by name, so `ci.yml`'s filter
  job needs a distinct name.

Other pull-request checks, for the record: `secret-scan.yml`'s
`gitleaks` runs on every pull request with no path filter;
`issue-link-check.yml`'s `Issue links` runs on
`opened`/`synchronize`/`reopened`/`edited`; `mermaid-lint.yml` is
trigger-filtered to markdown and so cannot be required as it stands;
`Automated reviewer` is a reusable workflow that costs credits and
fails on API outages (#399), so it should not be required.

Renovate does not push to `main`: `renovate-fleet.json` sets
`automerge: false`, and its pull requests already trigger CI.
`allow_auto_merge` is off on this repository.

## Mission and problem statement

Make `development`'s `main` a gate rather than a place anyone with
write access can push, as `actions`' already is, and measure it so
it cannot regress: a `pull_request` rule with zero required
approvals, a `required_status_checks` rule naming this repository's
own CI jobs, the review-marks App as the only bypass, and
`shakenfist/development` in `MOVING_REF_REPOS`. Every automated
writer keeps working, and every kind of pull request this repository
actually sees can still merge.

Out of scope: pinning the adopters' clone of this repository to a
sha (the spec's argument against pinning `actions` applies here
too); a merge queue, which would answer #411 completely but is a
separate decision about every landing's latency (see open question
3); the reviewer-failure visibility in #399; and the audit's read
identity in #352.

## Open questions

1. **Which identity pushes the weekly compliance page?** Options:
   (a) split `update-docs` so a new job in the `review-marks`
   environment mints a review-marks App token and pushes the page
   artifact the generating job produced; (b) open a pull request for
   the page each week with `AUDIT_TOKEN`, merged by hand or by
   auto-merge; (c) move the page off `main`. **Decided 2026-11-18:
   (a).** It
   keeps the page current with no weekly chore, and
   `bypass-actor-identity` already defines the review-marks App as
   the one automation identity allowed to bypass. The cost is that
   the App's key becomes readable by a second workflow on `main`, and
   the App's role widens from "lands review marks" to "lands
   generated files"; phase 2 records that in
   `docs/audits/bypass-actor-identity.md` rather than leaving it
   implicit. (b) puts a pull request in front of you every Sunday
   night and leaves the page stale until it merges; (c) breaks every
   link to `compliance.md#...` across the fleet's issues.
2. **Which contexts are required?** **Default:** the new filter job,
   `Lint and test`, `Audit smoke run` and `gitleaks`, all with
   `integration_id` 15368. Not `Automated reviewer` (cost, and
   #399), not `Issue links` (it re-runs on description edits and is
   advisory), not CodeQL's `Analyze` (its own path filter), not
   `mermaid-lint` (trigger-filtered). **Decided 2026-11-28: the
   default, as `CI paths`, `Lint and test`, `Audit smoke run` and
   `gitleaks`.** Phase 3's survey read all four reporting on a code
   pull request (#452) and on a review-only one (#428) before
   requiring any of them.
3. **Merge queue?** **Decided 2026-11-18: no, not in this plan.** Required
   checks narrow #411 (a red pull request can no longer merge) but do
   not close it (two green pull requests can still merge into a red
   `main`). A merge queue would close it at the cost of a
   `merge_group` trigger on `ci.yml` and a queue wait on every
   landing. Recorded under *Future work* with #411 as its issue.
4. **Does anything outside these workflows push straight to
   `main`?** Your own habits and tools -- a plan close-out pushed
   directly, a script that commits to `main`. **Default:** assume
   not; the ruleset makes any such push fail loudly rather than
   silently, and `current_user_can_bypass` will read `never` for
   your credential, as on `actions`. Say so before phase 3 if there
   is one. **Answered 2026-11-28: nothing does.** Mikal confirmed it
   in phase 3's back brief: everything of his reaches `main` through
   a pull request, so the `pull_request` rule refuses nothing he
   relies on.
5. **`export-repo-config` pull requests.** **Decided 2026-11-18:
   document how a person clears the run GitHub parks at
   `action_required`, beside the ruleset template in
   `docs/audits/moving-ref-source-protection.md`, and do not change
   the shared workflow, which `actions` already lives with.** A
   shared-workflow fix -- opening the pull request with an App token
   -- belongs to `shakenfist/actions` and is *Future work*. The
   question assumed the workaround was a close and reopen, as an event
   from your own account that would start CI; #469 showed GitHub
   creates the run immediately with event `pull_request` and parks it
   having run no jobs, so the contexts report nothing rather than
   failing and re-running that run is the shorter route. The page
   documents the mechanism rather than the assumption, which is what
   phase 4 landed; the decision -- document it, do not touch the
   shared workflow -- is unchanged.

## Execution

| Phase | Status | Merged |
|-------|--------|--------|
| 1. CI that reports on every pull request | Complete | `c020ce7` |
| 2. Push identities for automated writers | Complete | `c020ce7` |
| 3. Apply the ruleset | Complete | `a08ed67` |
| 4. Measure it | Complete | `c66e844` |
| 5. Push audit | Complete | `d68f1dc` |

Phases 1 and 2 are independent and may be open at once (see
`plan-phase-landing` on concurrent branches). Phase 3 needs both
merged and their verification items done. Phase 4 needs phase 3,
because adding the table entry before the rules exist files an issue
no code change can close.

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

### Execution notes

* 2026-11-18 (AEDT): phases 1 and 2 land together in one pull request
  from `protect-development-main`, at Mikal's choice in the back
  brief, so both phases' `Merged` cells will record the same merge
  commit. This session may push and open that pull request.
* Phase 2's operator steps were done on 2026-11-18: the App was
  installed on this repository and `REVIEW_MARKS_APP_KEY` set in
  `review-marks`. `REVIEW_MARKS_APP_CLIENT_ID` needed no setting: it
  is an organisation variable this repository already sees. A
  dispatched `prune-reviews` run, 44154156673, showed `Mint the push
  token` as `success` (it was `skipped` in 44094308347); it had
  nothing to push, so the first App push is still to come.
* Steps ran in sequence in this worktree rather than 2a in an
  isolated worktree: every step runs `pre-commit` in the same tree.
* Step 1a departed from its brief in two ways, both kept and both
  corrected in the brief above: the gated jobs fail open
  (`!cancelled() && ... != 'false'`, as `actions` and
  `codeql-analysis.yml` do) rather than testing `== 'true'`, so a
  filter that errors costs a full run instead of a skip; and the
  `paths-filter` pin is this repository's own from
  `codeql-analysis.yml`, because `actions` refers to `@v4` by tag.
* Step 1b changed nothing: no document in this repository described
  its own `ci.yml` as filtered at the trigger. The `paths-ignore`
  advice in `docs/code-review-tracking.md` is adoption guidance for
  other repositories, which `expensive-lane-path-filter` already
  qualifies for workflows backing required checks.
* Step 2a went beyond its brief in three ways, all kept. `push-docs`
  commits in a clone checked out at the audited commit rather than at
  `main`'s tip, because the page carries that commit's copy of its own
  hand-written prose and would otherwise undo an edit landed during
  the run; the rebase then carries such an edit forward. It changed
  the workflow guard tests (`test_audit_workflow.py`,
  `test_registry.py`) to pin the new job's key, runner, token and
  gate, with four workflow mutations each caught. And
  `commit-audit-docs.sh` runs from a function called on its last line,
  because the rebase rewrites the clone the script runs from. The
  script was exercised against a local bare repository standing in for
  GitHub: missing or empty token, missing page, an unchanged page, and
  a concurrent prose edit, with the token seen only by `git push`.
* 2026-11-28 (AEDT): phases 1 and 2 closed out in the first commit of
  phase 3's branch, as `plan-phase-landing` provides, with their
  verification items read back from the live repository rather than
  taken from their own pull request's claims. Ten days ran between the
  merge and the close-out, which is what made the verification worth
  doing: both phases have since been exercised by real traffic -- four
  review-only pull requests, two audit runs and a fortnight of
  `prune-reviews` pushes -- rather than by one dispatched run.
* 2026-12-13 (AEDT): phase 5 ran. Three departures. The branch was
  rebased onto `origin/main` `d1128b9` before wave 1, because eleven
  hours and one Renovate merge had passed since the phase was planned
  at `44eaade`, and wave 1's `pre-commit` should run on the tree that
  is pushed. Wave 2's four agents ran in parallel in four detached
  worktrees rather than one, so that concurrent reads could not contend
  on a single index; they are hand-made worktrees under the session
  scratchpad, which `reap-claude-worktrees` does not cover, so they
  were removed by hand at the end. And 5g's close-out took the branch
  decision 7 treated as the less likely one: the audit raised findings
  whose pull request has not landed, so that pull request is the
  carrier of this phase's `Merged` cell and of `Complete`, and this
  phase does not set either.
* 2026-11-28 (AEDT): phase 3's ruleset PUT was made at 12:20 by this
  session with Mikal's `gh` credential, while #456 was open, as
  decision 5 provides. Two departures to note. The direct-push
  refusal, done item 2, could not be run from the session: Claude
  Code's auto-mode classifier refuses a push to a default branch,
  which is the harness rather than the ruleset, so that item is
  Mikal's to run. And the pull requests are held on `gitleaks` by a
  saturated ephemeral runner pool rather than by anything the rules
  do, which is recorded as a finding under phase 3 because it changes
  what requiring that context costs.

### Phase 1: CI that reports on every pull request

Planning effort: medium -- `shakenfist/actions`' `ci.yml` is the
worked example. Merged: `c020ce7`, the merge commit of #424, which
landed phases 1 and 2 together.

Replace `ci.yml`'s trigger-level `paths-ignore` with a filter job, so
that every required context reports on every pull request, success
or skipped.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | In `.github/workflows/ci.yml`, remove the `paths-ignore` list from the `pull_request` trigger and add a first job `ci_paths`, named `CI paths` (not `Check paths`: `codeql-analysis.yml` already has a job of that name and a required context matches by name). Mirror `check_paths` in `shakenfist/actions`' `.github/workflows/ci.yml` (read it with `gh api repos/shakenfist/actions/contents/.github/workflows/ci.yml --jq .content \| base64 -d`): static runner, `permissions: pull-requests: read`, no checkout, `dorny/paths-filter` pinned to the commit `codeql-analysis.yml` in this repository uses (`actions` refers to it by tag), an output that defaults to `'true'` when the filter step yields nothing (so `workflow_dispatch`, which has no pull request, runs everything). The filter's "code" set is everything except `REVIEWS.md`, `.vscode/*.weaudit` and `.vscode/*.weaudit-shas.json` -- exactly the three patterns being removed, and not `.vscode/review-scope.toml`, which the existing comment says is deliberately linted. Gate `lint-and-test` and `audit-smoke` on it with `needs:` and `if: !cancelled() && needs.ci_paths.outputs.code_changed != 'false'`, so that a filter that errors runs the gates rather than skipping them; `automated_reviewer` already needs both and so skips with them. Move the existing trigger comment's reasoning to the new job, and add a sentence saying why the filter job must itself be a required check (a failed filter skips the gated jobs, and a skipped required check passes). Keep every existing comment that is still true. Run `pre-commit run --all-files` (actionlint covers the workflow) and `python3 scripts/audit-check.py --repo-path . --repo-name development`, and confirm `expensive-lane-path-filter` and `ci-workflow`-family verdicts for this repository are unchanged or better; report any that moved. |
| 1b | medium | sonnet | none | Document the new shape where this repository describes its own CI: find it with `grep -rn "paths-ignore\|ci.yml" docs/ AGENTS.md`, and update any statement that review-only pull requests do not start `ci.yml` -- they now start it and skip its jobs. Do not touch `docs/audits/compliance.md` or `REVIEWS.md`. |

Verification before this phase is done, recorded here: on the phase's
own pull request (which changes code), `CI paths`, `Lint and test`
and `Audit smoke run` report success; on the next review-only pull
request after merge, `CI paths` reports success and the two gated
jobs report skipped. Record both pull request numbers.

**Both done, read on 2026-11-28.** The code pull request was #424:
`CI paths`, `Lint and test` and `Audit smoke run` all report success
(`gh pr checks 424`), alongside `gitleaks`, `Check paths`, `Analyze`,
`Issue links`, `Mermaid lint` and `Automated reviewer`. The next
review-only pull request after the merge was #428, a `reviews` branch
opened on 2026-11-20: `CI paths` and `gitleaks` report success while
`Lint and test`, `Audit smoke run`, `Automated reviewer` and CodeQL's
`Analyze` report skipping. That is the shape phase 3 needs -- a
required context that reports on a review-only pull request rather
than never starting -- and #428 is the evidence, two days before any
rule required it.

### Phase 2: push identities for automated writers

Planning effort: high -- it moves a bypass-holding key into a second
workflow. Merged: `c020ce7`, the merge commit of #424, which landed
phases 1 and 2 together.

Operator steps (Mikal, with an owner credential), done first and read
back:

1. Install `shakenfist-review-marks` on `shakenfist/development`
   (organisation settings, the App's repository access). GitHub
   refuses a ruleset bypass actor that is not installed, so phase 3
   depends on this too.
2. In the existing `review-marks` environment, set the secret
   `REVIEW_MARKS_APP_KEY` and the variable `REVIEW_MARKS_APP_CLIENT_ID`,
   as phase 1 of `PLAN-bot-bypass-identity.md` did for the other
   adopters. Do not change the environment's branch policy; it is
   already `main` only.
3. Read back: `gh api repos/shakenfist/development/environments/review-marks/deployment-branch-policies`
   still lists only `main`, and the next `prune-reviews` run on `main`
   shows `Mint the push token` as `success` rather than `skipped`.
   `prune-reviews.yml` itself needs no change.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | worktree | Implement open question 1's answer in `.github/workflows/consistency-audit.yml`. Default (a): keep `update-docs` generating the page in `audit-write`, but give its checkout `persist-credentials: false`, drop `contents: write` to `contents: read`, and upload `docs/audits/compliance.md` as an artifact instead of pushing. Add a job `push-docs`, `needs: update-docs`, guarded by `github.ref == 'refs/heads/main'` and the same success conditions, in `environment: review-marks`, on the ephemeral vm pool, which mints a token exactly as `prune-reviews.yml`'s `Mint the push token` step does (same pinned `actions/create-github-app-token` commit, `NODE_USE_ENV_PROXY`, no owner input, `permission-contents: write`) and runs `scripts/commit-audit-docs.sh` with that token. Follow `prune-reviews.yml`'s pattern of taking the script from a fresh clone of `main` in `RUNNER_TEMP` rather than the workspace, and change `commit-audit-docs.sh` to take the page path and a `PUSH_TOKEN` rather than relying on persisted checkout credentials -- it must still add only the one generated file, and must fail if `PUSH_TOKEN` is empty rather than fall back to `GITHUB_TOKEN`, which the ruleset will refuse. Add `push-docs` to `report-failure`'s `needs`. Run `pre-commit run --all-files`. |
| 2b | medium | sonnet | none | Documentation for 2a and the operator steps: in `docs/audits/bypass-actor-identity.md`, say that on `development` the review-marks key is also read by `consistency-audit.yml`'s `push-docs` job to land the compliance page, why (open question 1), and that the branch policy is what bounds it; in `templates/review-tracking/README.md`'s adopter table, change development's *Pushes as* to `App`; in `docs/consistency-audits.md`, wherever it says the weekly run pushes the page, say it pushes as the review-marks App. In `docs/audits/moving-ref-source-protection.md`, beside the ruleset template, add a paragraph on pull requests opened by `GITHUB_TOKEN` (the `export-repo-config` case): no workflow runs, so required checks never report; close and reopen the pull request to start CI. |

Verification, recorded here: a `workflow_dispatch` run of
`consistency-audit.yml` from `main` after merge pushes the page with
the App token (the commit's pusher is the App), or reports "No
changes" and the `push-docs` job's token step succeeds. A dispatched
run files and closes real issues fleet-wide exactly as the Sunday run
would, so take it only when that is acceptable, or wait for Sunday.

**Done, read on 2026-11-28.** Two runs exercised it. The scheduled
Sunday run 45080404513 (2026-11-22) and the dispatched run
45674865787 (2026-11-25) both succeeded with 24 `Audit <repo>` jobs,
`Manage consistency issues`, `Update the audit compliance page`, `Push
the audit compliance page`, and `Report audit failure` skipped. The
dispatched run pushed: `d04a24b`, *Regenerate the audit compliance
page*, authored `shakenfist-bot <bot@shakenfist.com>` as
`commit-audit-docs.sh` sets it. The push went through the App rather
than the persisted checkout credential, which the job log shows
rather than infers: `push-docs` ran with `HAS_REVIEW_MARKS_KEY: true`,
downloaded `actions/create-github-app-token@f418cff`, re-cloned into
`RUNNER_TEMP/audit-docs` and checked out `GITHUB_SHA` detached, and
`commit-audit-docs.sh` fails on an empty `PUSH_TOKEN` rather than
falling back -- so a successful push is an App push. The
`review-marks` environment still holds exactly one secret,
`REVIEW_MARKS_APP_KEY`, and exactly one branch policy, `main`.
`prune-reviews` has been pushing as the App since the key was set:
run 46081289818 on 2026-11-27 pushed from `main` with `Mint the push
token` succeeding.

### Phase 3: apply the ruleset

Planning effort: medium -- the template is in
`docs/audits/moving-ref-source-protection.md` and
`docs/audits/bypass-actor-identity.md`. Merged: `a08ed67`, the merge
commit of #456, which carried this phase's record; the ruleset change
itself is a settings change, dated and read back below. Planned
2026-11-28 on `protect-development-main-phase-03-ruleset`.

Make `main` a gate: one PUT to ruleset `21132499` adding the
review-marks App as the only bypass actor and the `pull_request` and
`required_status_checks` rules, then read it back and prove that every
automated writer and every kind of pull request this repository sees
still works.

**Scope.** In: the PUT, the read-back, the proofs, and the record of
all three here. Out: adding `development` to `MOVING_REF_REPOS`, which
is phase 4 and has to follow rather than lead (the table entry before
the rules files an issue no code change can close); a merge queue
(open question 3, *Future work*); turning `allow_auto_merge` on, which
is off here and on for `actions` -- nothing in this phase needs it,
and leaving it off keeps every merge a button you press; and any
change to the shared `export-repo-config` workflow (open question 5).

#### What the survey found

Read on 2026-11-28 against the live repository, with `main` at
`6dcb186`.

* **Nothing in the phase's premises has gone stale.** Ruleset
  `21132499` is still exactly what the *Situation* table records: name
  "Protect default branch history", `enforcement: active`, condition
  `~DEFAULT_BRANCH`, rules `deletion` and `non_fast_forward`,
  `bypass_actors: []` present and visible, and
  `current_user_can_bypass: "never"`. It is still the only ruleset on
  the repository, and no organisation ruleset reaches the branch. All
  four contexts open question 2 settles still exist as job names:
  `CI paths` and `Lint and test` and `Audit smoke run` in `ci.yml`,
  `gitleaks` in `secret-scan.yml`.
* **Every one of those four already reports on both kinds of pull
  request**, so none of them is at risk of being a context that never
  reports. On #452, a Renovate pull request, all four are success --
  which also re-confirms that Renovate's pull requests trigger CI. On
  #428, a review-only pull request, `CI paths` and `gitleaks` are
  success while `Lint and test` and `Audit smoke run` are skipping.
  Worth knowing before anything else is ever required here: the two
  contexts that come from reusable workflows report under a
  two-part name, `Automated reviewer / Automated reviewer` and
  `Issue link check / Issue links`, and a required context is matched
  by the whole string.
* **The worked recipe for this exact change is not where the master
  plan's step 1 points.** `bypass-actor-identity.md`'s *Template*
  adds a bypass actor and passes `rules` through untouched; it does
  not add rules, and it carries no parameter sets for the two new
  ones. What does carry them is `PLAN-workflow-ref-trust.md` step 2a,
  which records the whole of `actions`' ruleset as read back on
  2026-11-11 -- `pull_request` parameters copied there from instar's
  live ruleset, which is also where `integration_id: 15368` comes
  from -- along with the ordering it used and two proof reads this
  phase borrows. Decision 1 builds the body from that record.
* **Phase 2's writers are running, and they are the only two that
  reach `main`.** `git push` across `.github/workflows/`, `scripts/`,
  `templates/` and `tools/` finds exactly two sites that push to this
  repository's default branch: `scripts/commit-audit-docs.sh`, run by
  `consistency-audit.yml`'s `push-docs`, and
  `tools/ci-prune-reviews.sh`, run by `prune-reviews.yml`. Everything
  else is a template destined for another repository, or pushes a
  branch or a tag. Both of the two now push with the App token
  (phase 2's verification records the runs).
* **The daily export puts the rules in the tree, and not the bypass
  list.**
  `.github/exported-config/ruleset-protect-default-branch-history.json`
  is tracked, so the morning after the PUT the daily export opened a
  pull request whose diff is this phase's rule change, and merging it
  left a record in the tree that a reader can diff. The bypass actor
  is not in that diff. This phase expected it to be, on the premise
  that the `GITHUB_TOKEN` the shared export workflow authenticates
  with can read what the audit's read-only token is refused. #469
  disproved it, and phase 4's survey records how. So the exported file
  is not the cheaper half-measure for
  [#352](https://github.com/shakenfist/development/issues/352) this
  phase took it for, and *Future work* says so rather than offering
  it.
* **One live claim goes stale the moment the PUT lands, and it is
  phase 4's to fix:** the *Known gap* in
  `docs/audits/moving-ref-source-protection.md`, which says this
  repository's `main` "carries only `deletion` and `non_fast_forward`
  rules today". Phase 4 replaces it. The same sentence appears three
  times in `PLAN-workflow-ref-trust.md`, and this survey's reading of
  those three was wrong twice: phase 4's survey found that one is
  about `actions`' own ruleset rather than this repository, and that
  another sits in that plan's live *Future work* list rather than in a
  record, where it tells a reader #393 is open and this branch
  unprotected. Only the third is history. Phase 4 corrects the live
  one. `docs/code-review-tracking.md` step 3 names the same two rules
  as the *minimum* for a branch carrying review state, which stays
  true.
* Nothing else moved: no new workflow, no new push site, and no change
  to the `review-marks` environment, which still holds one secret and
  one branch policy.

#### Decisions

1. **One PUT, not two.** `actions` took its bypass actor and its two
   rules in separate PUTs. Here it is one, because two have an
   ordering hazard and one has none: rules first then bypass refuses
   every `prune-reviews` push in between, and bypass first then rules
   is harmless but is still two chances to mistype a `rules` array
   that a PUT replaces wholesale. A ruleset PUT is one resource and
   does not half-apply, so a rejection -- the symptom of an App that
   is not installed -- changes nothing. The installation is proven
   independently: `prune-reviews` minted an App token on run
   46081289818 on 2026-11-27.
2. **The body mirrors `actions`' ruleset parameter for parameter**,
   with this repository's four contexts in place of its four. Those
   parameter sets are already proven on a moving-ref source in this
   organisation and came from a live ruleset rather than from the API
   reference, and two moving-ref sources whose rulesets differ only in
   their context list is one less thing for the next reader to hold.
   The parameter that matters beyond consistency is
   `allowed_merge_methods`, which keeps `merge`: this plan's `Merged`
   column records merge commits read against their first parent, and a
   squash-only branch would quietly end that.
3. **`strict_required_status_checks_policy: false`** -- a branch need
   not be up to date with `main` to merge. Requiring it taxes every
   landing with a rebase, which this plan would have paid twice over
   already (phases 1 and 2 ran concurrently, and `size-ratchet` has a
   branch open now), and it does not buy what it appears to:
   [#411](https://github.com/shakenfist/development/issues/411), two
   green pull requests merging into a red `main`, is narrowed by
   required checks and closed only by a merge queue.
4. **`require_extra_approval_for_unattributed_changes: true`**, as on
   `actions`. This is the decision to argue with. It demands an
   approving review for commits GitHub cannot attribute to an account,
   which a sole maintainer with `required_approving_review_count: 0`
   cannot give, so on paper it can wedge a pull request. Kept, for
   three reasons: every commit that reaches a pull request here is
   authored by Mikal or by `shakenfist-bot`, and both resolve to
   accounts (checked on `d04a24b`, where the API names
   `shakenfist-bot` as author and committer); the bot's own writes to
   `main` arrive through the bypass rather than through a pull
   request; and `actions` has carried it since 2026-11-11 without
   trouble. Proof item 3 is what tests it here, and if it does wedge
   something the fix is to PUT the same body with the parameter
   `false` -- phase 4's criterion reads rule types and context names,
   not this parameter, so turning it off costs nothing that is
   measured. Mikal confirmed keeping it in the back brief on
   2026-11-28, with the escape understood. **It cost nothing:** both
   #456 and #457 reached `mergeStateStatus: CLEAN` with zero
   approvals, so the parameter admitted a code pull request and a
   review-only one without demanding a review neither could have.
5. **The PUT happens while this phase's pull request is open**, and
   that pull request merging is proof item 2. The pull request carries
   the record of the read-back, so it cannot land before the thing it
   records, and a real code pull request merging under the new rules
   is better evidence than a throwaway one. The consequence to accept:
   if a required context turns out never to report, the pull request
   that documents the way out is itself stuck behind the rule. The way
   out does not need it. If any required context never reports, the
   fix is an admin edit to the ruleset that removes the context, not
   the rule.

#### Step plan

Both steps are operator work, done by the management session together
with Mikal rather than by a sub-agent: a credential that can edit the
ruleset is involved, and a PUT replaces the ruleset wholesale.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Operator step. Pre-flight, in order, each read back before the next: (1) `gh api repos/shakenfist/development/rulesets/21132499 > ruleset-before.json` with the credential that will make the change, and confirm the file holds a `bypass_actors` key -- if GitHub omitted it, the credential cannot edit the ruleset and nothing else in this step may be run. Keep the file: PUTting it back restores the original verbatim, which is this phase's undo. (2) Confirm the four contexts still name jobs: `CI paths`, `Lint and test` and `Audit smoke run` in `.github/workflows/ci.yml`, `gitleaks` in `.github/workflows/secret-scan.yml`. Then build the body with the guarded transform below, diff it against `ruleset-before.json` to see that only `bypass_actors` and `rules` moved, and `gh api -X PUT repos/shakenfist/development/rulesets/21132499 --input ruleset-after.json`. Read back both `repos/shakenfist/development/rulesets/21132499` and `repos/shakenfist/development/rules/branches/main`, and check each of: four rule types present, `enforcement: active`, the `~DEFAULT_BRANCH` condition intact, exactly one bypass actor (`actor_id` 5538020, `actor_type` `Integration`, `bypass_mode` `always`), four contexts each with `integration_id` 15368, and `current_user_can_bypass: "never"` for the operator's own credential. Paste the read-back ruleset JSON, with `_links` removed, into this phase's section, and record the date and the time zone. |
| 3b | medium | sonnet | none | Record the proofs in this phase's section as each one lands, from the outputs the management session holds; do not re-derive them. Each proof gets a verdict and the identifier a reader can chase (a pull request number, a run id, a commit sha), or a sentence saying why it was declined. The six are listed under *Definition of done* below. The two with a clock on them: the `export-repo-config` pull request arrives the morning after the PUT and needs closing and reopening from Mikal's account before its checks report (`docs/audits/moving-ref-source-protection.md` says why), and the compliance-page push comes with the Sunday 18:00 UTC run or a `workflow_dispatch` -- a dispatch files and closes real issues fleet-wide, so take it only when that is acceptable. |

The transform, run against the live ruleset on 2026-11-28 and
confirmed to produce exactly the intended body. The guard is inside
it rather than before it: GitHub omits `bypass_actors` from a GET for
a credential it will not show them to, so appending to a key that is
not there would silently drop every actor the ruleset has, and
`error()` says so on stderr and exits non-zero where a separate
check would not. Dropping any existing `pull_request` or
`required_status_checks` rule before appending makes it idempotent,
so running it twice leaves one of each rather than two.

```bash
gh api repos/shakenfist/development/rulesets/21132499 > ruleset-before.json
jq -f ruleset.jq ruleset-before.json > ruleset-after.json
```

```jq
{name, target, enforcement, conditions,
 bypass_actors: (if has("bypass_actors")
                 then [.bypass_actors[] | select(.actor_id != 5538020)]
                      + [{actor_id: 5538020, actor_type: "Integration",
                          bypass_mode: "always"}]
                 else error("bypass_actors not visible to this credential: "
                        + "use one that can edit the ruleset") end),
 rules: ([.rules[] | select(.type != "pull_request"
                            and .type != "required_status_checks")]
         + [{type: "pull_request",
             parameters: {required_approving_review_count: 0,
                          dismiss_stale_reviews_on_push: true,
                          required_reviewers: [],
                          require_code_owner_review: false,
                          dismissal_restriction: {enabled: false,
                                                  allowed_actors: []},
                          require_last_push_approval: false,
                          required_review_thread_resolution: false,
                          require_extra_approval_for_unattributed_changes: true,
                          allowed_merge_methods: ["merge", "squash", "rebase"]}},
            {type: "required_status_checks",
             parameters: {do_not_enforce_on_create: false,
                          strict_required_status_checks_policy: false,
                          required_status_checks:
                            [{context: "CI paths", integration_id: 15368},
                             {context: "Lint and test", integration_id: 15368},
                             {context: "Audit smoke run", integration_id: 15368},
                             {context: "gitleaks", integration_id: 15368}]}}])}
```

#### Risks and mitigations

1. **A required context never reports and every pull request wedges.**
   The checked mitigation is the survey above rather than a promise:
   all four contexts were read reporting on a code pull request
   (#452) and on a review-only one (#428) before being required. If
   it happens anyway, Mikal edits the ruleset to remove the context,
   not the rule, and 3b records which context and why. **What
   happened was the softer variant this risk did not name:** a
   context that reports late rather than never, because the pool it
   runs on is contended. The survey proved each context *can* report
   and said nothing about when, which is the gap -- see *What the
   pool found*.
2. **The PUT drops a rule or the condition.** A ruleset PUT replaces
   rather than merges. Mitigated by building the body with the
   transform rather than by hand, diffing it against
   `ruleset-before.json` before sending, reading all four rule types
   and the condition back afterwards, and keeping
   `ruleset-before.json` as a verbatim undo. The management session
   checks each, in 3a.
3. **The App's key is cleared or expires and `prune-reviews` falls
   back.** `PUSH_TOKEN` is `steps.app-token.outputs.token ||
   github.token`, so an absent key means a `GITHUB_TOKEN` push, which
   the `pull_request` rule refuses because GitHub will not accept the
   built-in Actions app as a bypass actor. That fails the job and the
   workflow, so it is loud rather than silent -- which is the
   behaviour this phase wants, and is worth stating because the
   fallback reads like a safety net and is in fact a tripwire. The
   `bypass-actor-identity` criterion keeps measuring the environment
   and its branch policy weekly.
4. **A pull request carrying an unattributed commit cannot merge**
   (decision 4). Proof item 3 tests it; the fix is one PUT with the
   parameter `false`, and 3b records it if taken.

#### Definition of done

Each item is recorded in this section with the identifier a reader can
chase, or declined in writing with a reason.

1. `repos/shakenfist/development/rulesets/21132499` reads back with
   four rule types, `enforcement: active`, the `~DEFAULT_BRANCH`
   condition, exactly one bypass actor (5538020, `Integration`,
   `always`), the four contexts each with `integration_id` 15368, and
   `current_user_can_bypass: "never"`; and that JSON, less `_links`,
   is pasted here.
2. A direct `git push` of a trivial commit to `main` from Mikal's own
   credential is refused, with the refusal text recorded.
3. This phase's own pull request merged, with `CI paths`,
   `Lint and test`, `Audit smoke run` and `gitleaks` all reported.
4. A throwaway review-only pull request -- a branch touching only
   `REVIEWS.md` -- reached a mergeable state with `CI paths` and
   `gitleaks` success and `Lint and test` and `Audit smoke run`
   skipped, and was then closed unmerged with its branch deleted.
   Throwaway rather than the next real one because review-only pull
   requests here come from review sessions and may be weeks apart.
5. The first `prune-reviews` run on `main` after the PUT landed its
   push, and
   `repos/shakenfist/development/rulesets/rule-suites?time_period=day&rule_suite_result=bypass`
   names `shakenfist-review-marks[bot]` -- which is the only positive
   evidence that the bypass was used, as distinct from the rules not
   applying. `repos/shakenfist/development/deployments?environment=review-marks`
   is empty, as it is on `actions`.
6. The compliance page landed again -- the Sunday run, or a
   dispatched one -- and the `export-repo-config` pull request opened,
   reported its four contexts after a close and reopen, and merged,
   leaving
   `.github/exported-config/ruleset-protect-default-branch-history.json`
   holding the four rules and the bypass actor.

#### Back brief and gate

Two things were asked of Mikal before the PUT, both cheap to answer
and expensive to discover afterwards, and both answered on 2026-11-28
when this phase was planned:

* Open question 4, which this plan had been holding for phase 3: does
  anything of yours push straight to `main` -- a habit, a script, a
  plan close-out landed directly? **Nothing does.** So the only
  writers the rules have to accommodate are the two in the *Situation*
  table, both of which now push as the App.
* Decision 4, `require_extra_approval_for_unattributed_changes`.
  **Kept**, for consistency with `actions`, with the escape in that
  decision understood.

The PUT itself needs no gate beyond those: `ruleset-before.json` makes
it a reversible change, and 3a does not send it until the body has
been diffed against that file. What is left for the implementing
session is the back brief the template asks for -- a statement of what
it understands 3a and 3b to be -- before it touches the ruleset.

#### What was done

**Step 3a, 2026-11-28 12:20 AEDT.** Pre-flight first: the GET for
`ruleset-before.json` carried a `bypass_actors` key, visible and `[]`,
so the credential (`mikalstill`) can edit the ruleset and the
transform's guard had something to guard; the four contexts were
confirmed to name jobs at `ci.yml:68`, `ci.yml:115`, `ci.yml:159` and
`secret-scan.yml:29`; and the built body, diffed against
`ruleset-before.json`, moved `bypass_actors` and appended two rules
and nothing else -- `name`, `target`, `enforcement`, the
`~DEFAULT_BRANCH` condition and the `deletion` and `non_fast_forward`
rules came through untouched. The PUT was accepted. Read back, less
`_links`:

```json
{
  "id": 21132499,
  "name": "Protect default branch history",
  "target": "branch",
  "source_type": "Repository",
  "source": "shakenfist/development",
  "enforcement": "active",
  "conditions": {
    "ref_name": {
      "exclude": [],
      "include": [
        "~DEFAULT_BRANCH"
      ]
    }
  },
  "rules": [
    {
      "type": "deletion"
    },
    {
      "type": "non_fast_forward"
    },
    {
      "type": "pull_request",
      "parameters": {
        "required_approving_review_count": 0,
        "dismiss_stale_reviews_on_push": true,
        "required_reviewers": [],
        "require_code_owner_review": false,
        "dismissal_restriction": {
          "enabled": false,
          "allowed_actors": []
        },
        "require_last_push_approval": false,
        "required_review_thread_resolution": false,
        "require_extra_approval_for_unattributed_changes": true,
        "allowed_merge_methods": [
          "merge",
          "squash",
          "rebase"
        ]
      }
    },
    {
      "type": "required_status_checks",
      "parameters": {
        "strict_required_status_checks_policy": false,
        "do_not_enforce_on_create": false,
        "required_status_checks": [
          {
            "context": "CI paths",
            "integration_id": 15368
          },
          {
            "context": "Lint and test",
            "integration_id": 15368
          },
          {
            "context": "Audit smoke run",
            "integration_id": 15368
          },
          {
            "context": "gitleaks",
            "integration_id": 15368
          }
        ]
      }
    }
  ],
  "node_id": "RRS_lACqUmVwb3NpdG9yec5Ekk5MzgFCdNM",
  "created_at": "2026-08-21T17:25:37.853+10:00",
  "updated_at": "2026-11-28T12:20:18.421+11:00",
  "bypass_actors": [
    {
      "actor_id": 5538020,
      "actor_type": "Integration",
      "bypass_mode": "always"
    }
  ],
  "current_user_can_bypass": "never"
}
```

`repos/shakenfist/development/rules/branches/main` reports all four
rule types, each with `ruleset_id` 21132499,
`ruleset_source_type: "Repository"` and `ruleset_source:
"shakenfist/development"` -- no organisation ruleset reaches the
branch, which is what makes phase 4's criterion able to read the
enforcement at all.

**Step 3b, the proofs.** Numbered as the *Definition of done* above.

1. **Done.** The read-back is quoted in full above: four rule types,
   `enforcement: active`, the `~DEFAULT_BRANCH` condition, one bypass
   actor, the four contexts with `integration_id` 15368, and
   `current_user_can_bypass: "never"`.
2. **Done by Mikal, on the morning of 2026-11-29.** Two attempts,
   and the first one is worth recording because it proves nothing.
   Pushing this branch's tip to `main` was refused by Claude Code's
   auto-mode classifier as a destructive action, which is the harness
   protecting the default branch rather than the ruleset doing so. By
   the time Mikal ran it himself #456 had merged, which made that tip
   an ancestor of `main` and the push a non-fast-forward git refuses
   on the client without asking GitHub anything -- so that payload had
   stopped being a probe at all. What was pushed instead was an empty
   commit on top of `main`: a genuine fast-forward, and the smallest
   payload that reaches the server, whose worst case had the ruleset
   failed would have been one empty commit. The server answered
   `GH013: Repository rule violations found for refs/heads/main` and
   listed both rules -- `Changes must be made through a pull request.`
   and `4 of 4 required status checks are expected.` -- with git
   reporting `! [remote rejected] HEAD -> main (push declined due to
   repository rule violations)`. The second line is more than this
   item asked for: it says the four contexts are attached to the
   branch and counted, so a later edit that drops one is visible here
   as `3 of 3`.
3. **Checks done; the merge is Mikal's.** This phase's pull request
   is #456. At head `5cf1a49` all four required contexts report
   success -- `CI paths`, `gitleaks`, `Lint and test` and
   `Audit smoke run` -- and GitHub reads it as `mergeable: MERGEABLE`
   with `mergeStateStatus: CLEAN`. It sat at `BLOCKED` for about forty
   minutes first, on `gitleaks` alone, for the reason under *What the
   pool found*; the rollup named the missing context throughout, so
   the `pull_request` rule and decision 4 were never what held it.
4. **Done.** The throwaway was #457, a branch touching only
   `REVIEWS.md`. `CI paths` and `gitleaks` report success and
   `Lint and test`, `Audit smoke run`, `Automated reviewer` and
   CodeQL's `Analyze` all report skipped, and it reached
   `mergeable: MERGEABLE` / `mergeStateStatus: CLEAN` -- a skipped
   required check satisfies the rule, which is the whole of what
   phase 1 bought and the thing a required-checks rule would
   otherwise have wedged forever. Closed unmerged on 2026-11-28, with
   its remote and local branches and its worktree removed.
5. **Done, 2026-11-29.** The first `prune-reviews` push to `main`
   after #456 merged is `c605ae1`, and rule suite 5422241382 reads
   `actor_name: "shakenfist-review-marks[bot]"`, `ref:
   "refs/heads/main"`, `before: 252dd43a`, `after: c605ae1a` and
   `result: "bypass"`. `repos/shakenfist/development/deployments?environment=review-marks`
   is empty, as it is on `actions`. The reading expected to be the
   hard part was free, and the pair of suites dates the change as well
   as proving it: the same listing attributed this repository's
   review-mark pushes to the App before the PUT too -- `a075d040`,
   earlier the same day -- but with `result: "pass"`, because there
   was nothing to bypass yet.
6. **Half done, and half of it was unsatisfiable as written.** The
   `export-repo-config` half landed: #469 opened at 2026-11-28T08:12Z,
   reported all four required contexts, and merged, leaving
   `.github/exported-config/ruleset-protect-default-branch-history.json`
   holding all four rule types. Two things it records are not what
   this item expected. It took no close and reopen: GitHub created the
   run at once and parked it at `action_required` having run no jobs,
   and Mikal cleared it twelve hours later by re-running that parked
   run. And the exported file does not hold the bypass actor, which is
   not a timing accident -- phase 4's survey establishes that the
   exporting token cannot see the key and that the workflow's own jq
   cannot tell an invisible key from an empty list. So the clause
   asking for the bypass actor in the tree cannot be met from this
   file by any run, and is withdrawn rather than left pending. The
   compliance page is still outstanding: Mikal chose the Sunday 18:00
   UTC run over a dispatch, because it files and closes real issues
   across 24 repositories, and that run is 2026-11-29 18:00 UTC, after
   this phase was planned.

#### What the pool found

A finding this phase produced rather than inherited, recorded here
because it changes what a required context costs.

`gitleaks` is the only one of the four required contexts that runs on
the ephemeral VM pool: `runs-on: [self-hosted, vm, debian-13, s]`, and
the workflow's own comment says why it cannot move -- `gitleaks` is
packaged from Debian 13 onward and bookworm has no package. The other
three run on `[self-hosted, static]`, where two persistent runners sit
idle.

That pool was saturated when this phase applied the ruleset, and had
been for hours: instar's `Functional Tests` had been `in_progress`
since 2026-11-27 23:46 UTC holding 11 of the 12 VM slots, exactly one
runner carried the `s` label and it was busy, and `Mermaid lint` for
`advisory-ignore-review` had been queued 2h16m. Five branches' secret
scans were queued behind it, three of them nothing to do with this
plan. So the contention predates the PUT and is not caused by it.

What the PUT changed is the consequence. Before it, a starved `s` pool
delayed an advisory check; after it, it holds every merge on this
repository, because the one check that cannot run on a static runner
is now required. The ruleset is working exactly as designed -- a
required check that has not reported is not a check that passed --
and the cost is that `main`'s availability now depends on that pool's.
Dropping `gitleaks` from the contexts would buy the availability back
at the price of the gate the `secret-handling` audit asks for, so it
is recorded as a cost to decide on rather than fixed here, and filed
as #461 with the directions that were considered.

### Phase 4: measure it

Planning effort: medium -- an entry in an existing table, and the
claims phase 3's landing falsified. Planned 2026-11-29 on
`protect-development-main-phase-04-measure`. Merged: `c66e844`,
the merge commit of #479.

Make the audit say what phase 3 made true. Adding
`shakenfist/development` to `MOVING_REF_REPOS` turns this
repository's own default branch from something the criterion skips
into something it reads every Sunday, so a context dropped from
ruleset 21132499 becomes a finding rather than a silence.

**Scope.** In: the table entry, the tests that pin it, the
specification rewrite the entry forces, the test-module split the
size ratchet requires first, and the two claims elsewhere that phase
3's landing falsified. Out: a criterion that compares a required
context against the job names in another repository's `ci.yml`, which
is `PLAN-workflow-ref-trust.md`'s *Future work* and a second
criterion rather than a widening of this one; teaching any criterion
to read the exported ruleset file, which the survey below shows
cannot work; reopening #393 (decision 4); and the merge queue (open
question 3).

#### What the survey found

The master plan wrote this phase's two steps before phase 3 ran, and
enough has moved that the step table is rebuilt rather than followed.
Read on 2026-11-29.

* **The premise holds, and it is measured rather than assumed.** With
  `'shakenfist/development': ('CI paths', 'Lint and test', 'Audit
  smoke run', 'gitleaks')` patched into `MOVING_REF_REPOS` in memory
  and the criterion run against the live repository, it returns
  `pass`: "The default branch "main" requires a pull request, and
  requires Audit smoke run, CI paths, Lint and test, gitleaks before
  one can merge". Unpatched, the same run returns `not_applicable`.
  So both reads the criterion needs answer for this repository --
  `rules/branches/main`, and `rulesets/21132499` for the enforcement
  -- and the table entry is the whole of the code change.
* **A test welds the two briefed steps together, and neither brief
  mentions it.** `MovingRefSourceProtectionSpecTest.test_every_expected_context_is_named`
  asserts that the specification page names, in backticks, every
  context of every entry in the table. Step 4a as briefed would
  therefore have left a red test for 4b to clear: the code and the
  page are one change.
* **Step 4b as briefed leaves a failing test.**
  `test_the_page_carries_the_known_gap` asserts the page contains the
  string `Known gap`, which is exactly what that brief was told to
  remove. Decision 3 settles what happens to the test.
* **The size ratchet blocks the obvious edit.**
  `scripts/tests/test_github_config.py` is 1,816 lines and its
  `tools/source-size-baseline` entry is 1,816, so any test added to
  that file fails the `source-size-ratchet` hook. Decision 1 is how
  that is answered, and it is why this phase has three steps.
* **#393 is already closed, and was closed before the protection
  existed.** #424's body said `closes #393`, so GitHub closed it on
  2026-11-18T08:44Z when phases 1 and 2 merged; #456's body repeated
  the line to no effect, GitHub not reopening an issue in order to
  close it again. "The pull request body closes #393" was therefore a
  no-op in the briefed step, and *Bugs fixed during this work*'s
  "phase 4 closes" was wrong.
* **The reason this criterion publishes on every other repository
  goes stale.** `applies()` ends "the specification lists the
  moving-ref sources it does not yet measure", and
  `test_the_skip_reason_claims_only_what_the_table_knows` justifies
  that wording in its docstring by the known gap. After this phase
  there is no known source the table omits, so the sentence and the
  docstring's reasoning both have to change -- while the assertions
  themselves, on the words `measures` and `specification`, can stand.
* **The exported ruleset file cannot measure the bypass list, and a
  criterion reading it would report a false pass.** Phase 3's survey
  offered this as a cheaper half-measure beside #352, on the premise
  that the shared export workflow's `GITHUB_TOKEN` can read what the
  audit's read-only token is refused. #469, the export pull request
  that captured phase 3's change, disproves it: its diff adds the
  `pull_request` and `required_status_checks` rules and leaves
  `bypass_actors` at `[]`, while the live ruleset holds the
  review-marks App. The workflow's jq is `bypass_actors:
  [.bypass_actors[]? | ...]`, and that `?` makes "the key is not
  visible to this token" indistinguishable from "there are no bypass
  actors". So the file reads as an empty bypass list for a ruleset
  that has one, and a criterion reading it would report compliance
  for a ruleset whose bypass list had been widened to anybody.
* **The close-and-reopen workaround names a mechanism that is not
  what happens.** The specification says a pull request opened by
  `GITHUB_TOKEN` "starts no workflows" and that closing and reopening
  it from a person's account is what starts CI. #469 did neither:
  GitHub created the run at once, with event `pull_request`, and
  parked it at conclusion `action_required` having run no jobs, so
  the required contexts reported nothing at all rather than failing.
  Mikal cleared it twelve hours later by re-running that parked run
  -- attempt 2, `run_started_at` 2026-11-28T20:29:32Z -- with no
  close and no reopen, after which all four contexts reported and it
  merged. The page's conclusion is right and its remedy is longer
  than the one that works, which matters more now that those contexts
  are required.
* **One live false claim is in another plan, and phase 3's survey
  mislabelled it.** That survey said the "carries only `deletion` and
  `non_fast_forward`" sentence appears three times in
  `PLAN-workflow-ref-trust.md`, each inside a dated record, and left
  all three alone. Two of those readings are wrong. The mention in
  step 2a's brief is about `actions`' own ruleset, not this
  repository. The one in that plan's live "**In this repository.**
  Future work, as of writing" list is not a record of anything: it
  tells a reader that #393 is open and that this branch is
  unprotected, both of which are now false. Only the third, in phase
  2's step record, is history.
* **What the briefed steps got right.** `MOVING_REF_REPOS` and the
  class comment about the table not being the whole set are where 4a
  said they were; the tests are in `scripts/tests/test_github_config.py`
  as its grep suggests; `scripts/audit-check.py` takes `--repo-path`
  and `--repo-name`; the frozen metadata genuinely needs nothing,
  because `FROZEN_METADATA` keys on the id, spec and template and
  `FROZEN_ISSUE_TITLES` on the issue title, none of which change;
  `docs/audits/README.md`'s row for the criterion is written without
  naming a repository; and the specification's *Projects* section is
  generated from the compliance page, so neither is touched.

**Corrected at source in this phase's first commit**, so that no step
redoes it: phase 3's *Definition of done* items 2, 5 and 6; phase 3's
survey bullet on the exported file and its bullet on the three
`PLAN-workflow-ref-trust.md` sentences; this plan's *Future work*
entry beside #352; and *Bugs fixed during this work*'s claim that
phase 4 closes #393.

#### Decisions

1. **The moving-ref tests move to their own module before anything is
   added to them, and the move is a step of its own.** The ratchet
   leaves two legitimate exits, and Mikal chose this one on
   2026-11-29. Moving `MovingRefSourceProtectionTest` and
   `MovingRefSourceProtectionSpecTest` -- 375 lines, the last two
   classes before `ScopeCoverageTest` -- into
   `scripts/tests/test_github_config_moving_ref.py` leaves
   `test_github_config.py` at about 1,442 lines, under the 1,500-line
   threshold, so its baseline entry disappears rather than being
   raised, and the new module has room for this phase's tests and the
   next one's. The alternative was raising the entry by hand with a
   justification in the pull request body, which the baseline's own
   header sanctions; it was rejected because it would spend the
   ratchet's first exception, a week after that mechanism landed, on a
   phase whose actual change is one dictionary entry.
   `scripts/tests/test_packaging_renovate.py` is the precedent for a
   second test module on one check family.
2. **The criterion's code, tests and specification page land in one
   commit.** The spec test above welds them; splitting them to match
   the briefed step boundary would leave a commit in the history that
   fails its own test suite, which is worse than a larger diff.
3. **The *Known gap* section goes, and its test goes with it.** Not
   repurposed and not replaced: the section's subject was a moving-ref
   source the table omitted, and after this phase there is none to
   name. The two spec tests that remain already assert that every
   repository in the table and every one of its contexts appears on
   the page, so the deleted assertion is not coverage lost but
   coverage of something that has stopped existing. This is the
   decision a reviewer is most likely to argue with, because deleting
   a test is the shape of a test being worked around; the distinction
   is that nothing this phase does could make
   `test_the_page_carries_the_known_gap` pass except writing a gap
   back onto the page.
4. **#393 stays closed, and this phase's pull request references it
   without a closing keyword.** Mikal settled this on 2026-11-29. It
   was closed early rather than wrongly: the work it asked for is
   done, and reopening an issue to close it again would buy a tidier
   timeline at the price of two events that misdescribe what happened.
   The plan records that #424 closed it, so the next reader can see
   why the dates do not line up.
5. **The exported-file half-measure is withdrawn, not reworded.** A
   criterion reading that file could not distinguish an empty bypass
   list from a list it cannot see, so it would publish compliance for
   a ruleset anybody had been added to. #352 is the whole fix and
   stands on its own; a reviewer reading `bypass_actors` with a
   credential that can edit the ruleset remains the measurement until
   it lands.
6. **The close-and-reopen correction belongs to this phase.** The page
   is already being edited by step 4b, the claim is what a reader
   follows when a wedged `export-repo-config` pull request is blocking
   `main`, and #469 is the only run that has ever exercised it here.
   Leaving it for the shared-workflow fix in *Future work* would leave
   the wrong remedy on the page for as long as that takes.

#### Step plan

Steps run in order, sequentially, in one worktree. They cannot be
parallelised: 4a and 4b both write the new test module, and 4b and 4c
both write `docs/audits/moving-ref-source-protection.md`.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | sonnet | none | Move `MovingRefSourceProtectionTest` and `MovingRefSourceProtectionSpecTest` out of `scripts/tests/test_github_config.py` into a new `scripts/tests/test_github_config_moving_ref.py`, following `scripts/tests/test_packaging_renovate.py` as the precedent for a second test module on one check family. They are the last two classes before `ScopeCoverageTest`. The new module needs `json`, `os`, `sys` and `unittest`, the `sys.path.insert` line every module in that directory carries, `from audit.checks import github_config`, `from audit.github import CompletedCommand, FakeGitHub`, and `from tests.base import repo_text, run_check`. `GithubConfigTestCase` and `RefusingGitHub` are defined in `test_github_config.py` and used by other classes there, so import those two from `tests.test_github_config` and leave them where they are, with a comment saying why: moving `GithubConfigTestCase` would touch every class in the module this step exists to shrink. This is a pure move -- no renamed test, no reworded docstring, no assertion added, removed or changed. Then lower the `tools/source-size-baseline` entry for `scripts/tests/test_github_config.py` by hand to its new line count, or delete the entry if the file has fallen under the 1,500-line threshold (expected: about 1,442, so the entry goes). Do not run `tools/source-size-ratchet.py --update`, which would also tighten the unrelated `scripts/tests/test_registry.py` entry that is currently 12 lines looser than the tree. Report the number of tests `python3 -m unittest discover -s scripts/tests -t scripts` collects before and after the move; they must be equal. Verify with that command and `pre-commit run --all-files`. Commit subject: "Split the moving-ref tests into their own module." |
| 4b | medium | opus | none | Add `'shakenfist/development': ('CI paths', 'Lint and test', 'Audit smoke run', 'gitleaks')` to `MovingRefSourceProtection.MOVING_REF_REPOS` in `scripts/audit/checks/github_config.py`. Those are the contexts ruleset 21132499 requires, read back in phase 3's record, and each names a job this repository runs: `CI paths`, `Lint and test` and `Audit smoke run` in `.github/workflows/ci.yml` at lines 68, 115 and 159, and `gitleaks` in `.github/workflows/secret-scan.yml` at line 29. Rewrite the two `#:` comment paragraphs the entry falsifies -- the one explaining why `shakenfist/actions` is the only key, and the one ending "This table is not the whole set of moving-ref sources in the fleet; see the specification's 'Known gap' section". Rewrite `applies()`'s reason so it describes what the table is, the repositories the fleet reads at a moving ref, rather than saying the specification lists sources not yet measured; keep the words `measures` and `specification`, which `test_the_skip_reason_claims_only_what_the_table_knows` asserts, and update that test's docstring, which justifies the old wording by the known gap. In `docs/audits/moving-ref-source-protection.md`: delete the *Known gap* section, saying in its place that the table now holds every moving-ref source the fleet has and that a repository which becomes one has to be added to it; and generalise the two places that present `actions`' four contexts as the only set -- the prose beginning "The finding names the checks that belong there" and the JSON block under *Template* -- so each repository's contexts are named with its repository. Leave the *Required, but confirmed by a reviewer* paragraphs alone; another pull request corrected the residual there on 2026-11-29. In `scripts/tests/test_github_config_moving_ref.py`, add a class for development beside the existing one -- not a subclass of it, which would re-run all 23 of `actions`' cases -- with `REPO_PATH = 'repos/shakenfist/development'`, its own `CONTEXTS`, and a `run_with` passing `name='development'`, covering two cases: all four contexts present passes, and one context dropped fails naming the dropped one. Delete `test_the_page_carries_the_known_gap`, whose subject this step removes (decision 3). Do not touch `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` or `docs/audits/README.md`: the id, spec, template and issue title are unchanged, and that row names no repository. Verify with `python3 -m unittest discover -s scripts/tests -t scripts`, `pre-commit run --all-files`, and `python3 scripts/audit-check.py --repo-path . --repo-name development`, which must report `moving-ref-source-protection` as `pass` with details naming all four contexts. Commit subject: "Measure development's own default branch." |
| 4c | medium | sonnet | none | Two paragraph-sized corrections, both evidenced in this phase's survey above; change nothing else, and do not restate the survey. (1) In `docs/audits/moving-ref-source-protection.md`, the last paragraph of *Template* says a pull request opened by `GITHUB_TOKEN` "starts no workflows" and that closing and reopening it from a person's account is what starts CI. Replace it with what #469 showed: GitHub creates the run immediately, with event `pull_request`, and parks it at conclusion `action_required` having run no jobs, so the required contexts report nothing rather than failing, and the merge is blocked by checks that never arrive; re-running that parked run from a person's account clears it, which is what happened at 2026-11-28T20:29:32Z after twelve hours, and a close and reopen is a longer route to the same place. One paragraph, no code block. (2) In `docs/plans/PLAN-workflow-ref-trust.md`, the "**In this repository.** Future work, as of writing" list carries a bullet beginning "- #393: `development` is a moving-ref source nothing protects", every clause of which is now false. Mark it done using the convention that list already uses -- the bullet beginning "**Done, 2026-11-29.**" for the runner-controller residual -- naming `PLAN-protect-development-main.md` phase 3 for the ruleset and phase 4 for the table entry, and keeping the description of what the exposure was. Leave that file's two other mentions of "`deletion` and `non_fast_forward`" alone: one is about `actions`' own ruleset and one is phase 2's dated record. Commit subject: "Correct two claims #469 disproved." |

#### Risks and mitigations

1. **The audit's own token may not read what the planning credential
   read.** The simulation above ran as `mikalstill`; the scheduled
   audit runs as `AUDIT_TOKEN`, and this criterion needs
   `rules/branches/main` and `rulesets/21132499`. The failure mode is
   loud rather than silent: a read that fails or answers something
   unparseable raises `ToolFailure`, which the registry reports as a
   check error, and an organisation-sourced rule is an error for the
   same reason. `actions` has been measured through the same two
   endpoints with the same token since 2026-11-11, and both rulesets
   are repository-sourced. *Checked by* the management session, on the
   first scheduled run after the merge, reading development's row on
   `docs/audits/compliance.md`.
2. **4a could drop a fixture silently.** A class attribute left
   behind or a helper not imported would leave tests that still pass
   while measuring less. *Checked by* the equal collected-test counts
   4a is required to report, compared by the management session rather
   than taken on the report's word, and by reading the move as a diff
   with `git diff -M`.
3. **The new tests could pass for the wrong reason**, if the dropped
   context case fails before the comparison it is meant to exercise.
   *Checked by* the review restoring the dropped context and watching
   the test fail, which is the mutation the step's claim rests on.
4. **This phase's own pull request may sit `BLOCKED` for a long
   time.** `gitleaks` is required and runs on the contended ephemeral
   pool (#461), so the three static-runner contexts will report in
   minutes and the fourth may not. That is the coupling phase 3
   recorded, not a defect in this phase, and it is named here so that
   nobody diagnoses it twice.

#### Definition of done

1. `MOVING_REF_REPOS` holds both repositories, each with its own
   contexts, and no comment, page or skip reason still says the table
   is not the whole set of moving-ref sources.
2. `python3 scripts/audit-check.py --repo-path . --repo-name
   development` reports `moving-ref-source-protection` as `pass` with
   details naming `Audit smoke run`, `CI paths`, `Lint and test` and
   `gitleaks`, and that line is quoted in the record. Every other
   verdict in the run is compared against the same command on `main`
   before the change, and any that moved is named with its reason.
3. `python3 -m unittest discover -s scripts/tests -t scripts` passes
   and collects at least as many tests as it did on `main` before the
   phase; both counts are recorded.
4. Removing one of development's four contexts from
   `MOVING_REF_REPOS` makes a test fail, and the failure names the
   context that was removed. Run by hand, with the file restored
   afterwards.
5. `tools/source-size-ratchet.py` passes, `tools/source-size-baseline`
   has no entry for `scripts/tests/test_github_config.py`, and the new
   module is under the 1,500-line threshold.
6. `pre-commit run --all-files` passes.
7. No live page claims this branch is unprotected: `grep -rn 'only
   .deletion. and .non_fast_forward' docs/ scripts/` returns only
   dated records -- phase 2's step record in
   `PLAN-workflow-ref-trust.md` and this plan's own phase 3 survey
   text -- plus `docs/code-review-tracking.md`'s unrelated claim about
   the *minimum* rules for a branch carrying review state.
8. The pull request body references #393 without a closing keyword,
   and #393 is still closed when the phase merges.
9. The first consistency-audit run after the merge shows development
   as `pass` for this criterion on the compliance page and files no
   issue for it. This is the one item that outlives the merge, as
   phase 3's compliance-page item does.

#### Back brief and gate

Before 4a starts, the implementing session back briefs: what it
understands each of the three steps to be, and in particular that 4a
is a pure move whose only intended effect is a line count, and that
4b's code, tests and page have to land in one commit because
`test_every_expected_context_is_named` welds them.

Nothing in this phase touches a live system. There is no ruleset edit,
no secret, no dispatch and no push to `main`, so the only gate is the
back brief itself. One thing to carry into the pull request rather
than discover at the end: its body references #393 and must not close
it (decision 4).

#### Execution notes

Planned and implemented on 2026-11-29, AEDT, in one session. Mikal
approved the three-step shape in the back brief and granted the push
and the pull request in the same answer. The steps ran in plan order,
sequentially, in the one worktree, for the reason the step plan gives.

Departures and corrections, as they happened:

* **Step 4c's commit subject in the table was 53 characters**, and the
  commit hook enforces 50. It landed as "Correct two claims #469
  disproved." and the table now says so.
* **Four corrections were made in review rather than by a step.** 4b
  left the finding for a cleared context list telling an operator to
  confirm each context "still names a job in the repository's
  `ci.yml`", which is wrong for this repository, whose `gitleaks` job
  is in `secret-scan.yml`; the message and the paragraph that said the
  same thing about reading another repository's `ci.yml` were both
  rewritten. In 4c the step had asserted that GitHub parks the run
  "because the event was caused by the built-in token", which #469
  does not establish, and had credited the work to "Phase 4" without
  naming the plan; both were rewritten. The step reported both of its
  own, unprompted, which is why they were caught here rather than by a
  reader later.
* **A second verdict moved, which done item 2 requires naming.**
  `review-coverage` went from pass to fail. On `main` before the phase
  three in-scope files were awaiting review, under a threshold of
  five, none of them from this plan: the exported ruleset JSON that
  #469 landed, and the two audit specifications a pull request edited
  on 2026-11-29. This phase adds three more -- the new test module,
  never reviewed, and `test_github_config.py` and
  `github_config.py`, stale because their content changed -- which
  takes the count to six and over the threshold. Nothing in this phase
  can clear it; a review session can. Worth recording for the review
  tooling rather than for this plan: two of those three are the
  artefact of a pure move, because a mark is stamped against a blob in
  a path and does not follow reviewed lines into another file.
* **One failure predates the phase and is untouched.**
  `plan-phase-references` already failed on `main`, on two citations
  of the form "`PLAN-k3s-ci-runners.md` phase 5" at
  `docs/audits/bypass-actor-identity.md:173` and
  `docs/audits/moving-ref-source-protection.md:206`, landed on
  2026-11-29 by another pull request. It still names exactly those
  two. The audit files its own issues, so the next scheduled run
  raises it.

#### What was done

Numbered as the *Definition of done* above.

1. **Done.** The table holds `shakenfist/actions` with its four
   contexts and `shakenfist/development` with `CI paths`,
   `Lint and test`, `Audit smoke run` and `gitleaks`. No comment, page
   or skip reason still says the table is short of the set:
   `grep -rn 'not the whole set\|does not yet measure\|Known gap'
   scripts/ docs/audits/` returns nothing but the unrelated
   `plan-phase-references` specification.
2. **Done.** The verdict reads: "The default branch "main" requires a
   pull request, and requires Audit smoke run, CI paths, Lint and
   test, gitleaks before one can merge". The whole run was compared
   against the same command on `main` at `5fd3d69`: 72 checks, 41
   pass, 1 fail and 30 `not_applicable` before, against 41 pass, 2
   fail and 29 `not_applicable` after. Two verdicts moved, this one
   and `review-coverage`, both accounted for in the notes above.
3. **Done.** 2,929 tests on `main` before the phase, 2,930 after: two
   new cases, less the one test deleted with its subject.
4. **Done.** Dropping `Lint and test` from the table makes
   `test_a_dropped_context_fails_naming_it` fail with "'pass' !=
   'fail'" against details that name the three remaining contexts, so
   the case reads the entry rather than the shape of the response. Run
   against a copy and restored from it.
5. **Done.** `tools/source-size-ratchet.py` exits zero,
   `tools/source-size-baseline` has no entry for
   `scripts/tests/test_github_config.py` (1,439 lines), and the new
   module is 479.
6. **Done.** `pre-commit run --all-files` passes, which is the whole
   gate: actionlint, shellcheck, flake8, skillsaw, the ratchet and all
   five test suites.
7. **Done.** `grep -rn 'only .deletion. and .non_fast_forward' docs/
   scripts/` returns three hits, all in `docs/plans/` and none of them
   a live claim: this plan's own record of what phase 3 surveyed, the
   dated record of what an earlier phase of
   `PLAN-workflow-ref-trust.md` found, and that plan's *Future work*
   entry, now marked done and in the past tense.
8. **Done.** Recorded with the pull request.
9. **Done.** The phase merged at 2026-11-28 23:16 UTC, and the first
   scheduled consistency audit after it regenerated the compliance
   page at 2026-11-29 23:42 UTC in `09d9641`. That page reads
   `| development | compliant | - |` under
   `## moving-ref-source-protection`, so the criterion passed and no
   issue was filed for it; `gh issue list --state all --search
   'Moving ref source protection'` finds none for this repository,
   then or since. The two later regenerations, `4a4c9b0` on
   2026-12-07 and `f5873ec` on 2026-12-08, still read `compliant`.

### Phase 5: push audit

Planning effort: medium -- the runbook is written and two plans have
already run it over several merges, so the judgement here is which
ranges reach which agent rather than what to check. Review effort:
high for the security section, which is where this plan's own
questions land. Planned 2026-12-12 on
`protect-development-main-phase-05-push-audit`. Merged: none, and
deliberately so. This is the last row, so no later phase can record
it; `plan-phase-landing` makes the push-audit row the only one
permitted to omit the cell.

Run `PUSH-AUDIT.md` over everything this plan landed: the two merge
commits that carried code, the one that carried only phase 3's
record, and the live ruleset phase 3 changed by hand, which has no
diff at all.

#### Scope

In scope:

* Wave 1 and wave 2 of `PUSH-AUDIT.md` over the three recorded
  merges.
* A re-read of ruleset 21132499 against the read-back phase 3 pasted
  into this plan, because an operator PUT leaves no diff and the
  plan's copy is the only record of what was intended.
* The three plan-specific questions this phase was written with,
  corrected by the survey below.
* Findings, as their own pull request, and this phase's own
  close-out.

Out of scope:

* Fixing #461, the merge gate's dependence on the contended
  ephemeral runner pool, or #352, a read identity that can see
  `bypass_actors`. Both are *Future work* with open issues, and an
  audit that reopens them is not auditing.
* Other repositories' copies of `prune-reviews.yml`. This plan
  changed this repository's copy only. `templates/review-tracking/`
  `README.md` is in the first range and so is in scope, judged as
  the file it becomes in ten other repositories; the adopters' own
  workflows are not.
* Two failures that predate the ranges and will meet a wave-1 run:
  `plan-retirement`, which fails on `PLAN-scope-coverage.md` being
  terminal for 90 days, and `review-coverage`, which phase 4
  recorded itself pushing over its threshold. Neither is this plan's
  work. They are named here so that meeting them is a recognition
  rather than a finding.

#### What the survey found

Surveyed 2026-12-12 at `44eaade`. Most of what this section said was
true. Four things were not, and all four are corrected at their
source in the same commit as this plan rather than left for a reader
to trip over.

* **Phase 4's `Merged` cell was empty, so "the merge commits
  recorded in phases 1, 2 and 4" was not satisfiable from the plan.**
  Phase 4 landed as `c66e844` (#479), merged 2026-11-28 23:16 UTC.
  The close-out commit immediately before this one fills the cell,
  and the landings table below carries all three ranges.
* **`prune-reviews` is a workflow file, not a job.** The job that
  reaches the `review-marks` environment is `prune-and-import`
  (`.github/workflows/prune-reviews.yml:58`, its `environment:` at
  81-83). Exactly two jobs in this repository name that environment:
  that one and `push-docs`
  (`.github/workflows/consistency-audit.yml:398`, `environment:` at
  411-413). The question is reworded in 5e's brief.
* **`push-docs` does not take its script from `main`'s tip.** It
  clones `main` into `RUNNER_TEMP` and then
  `git checkout --quiet --detach "${GITHUB_SHA}"`, so the script and
  the tree it commits in come from the commit the run audited. The
  step's own comment says why: the page carries that commit's copy
  of its hand-written prose, and the tip would silently undo an edit
  landed during the run. Phase 2's brief said "a fresh clone of
  `main`", which is close enough to send a security agent to check
  the wrong property.
* **The third question already has a positive answer, recorded in
  the file it would audit.** `report-failure` is gated on
  `failure()` rather than `always()`
  (`.github/workflows/consistency-audit.yml:528-531`), and the
  workflow's comment at lines 29-31 says: "A cancelled run is not a
  failed one, so report-failure would not fire and the week's audit
  would be lost without a word." So the open question is not whether
  a silent path exists but whether the cancelled run is the only
  one.
* **One stale claim survived in this plan's own *Future work*, and
  this commit corrects it.** The #352 bullet still offered a
  criterion reading
  `.github/exported-config/ruleset-protect-default-branch-history.json`
  as a cheaper half-measure for measuring the bypass list -- while
  phase 3's record above says *Future work* "says so rather than
  offering it", and phase 4's decision 5 says the half-measure is
  "withdrawn, not reworded". The bullet contradicted two records of
  the plan it sits in. The file settles it: the key reads
  `"bypass_actors": null` today, having moved from `[]` to `null` on
  2026-12-01 in `235350e`, which also dates phase 4's survey text
  describing it as `[]` one export behind. Phase 4's text is a dated
  record of what #469 showed and is left as it stands; the live
  *Future work* bullet is rewritten.

Phase 3's read-back is the fenced JSON at lines 959-1041 above,
dated in the narrative just before it. Nothing else this section
named has moved: `PUSH-AUDIT.md` is still at the repository root at
731 lines, and no job it names exists under a different name beyond
the one above.

#### The landings

Confirmed at `44eaade` on 2026-12-12. Step 5a re-checks all four
columns before anything else runs, because a wrong range reads as a
clean audit.

| Phase | Range | Parents | Branch commits | `--shortstat` |
|-------|-------|---------|----------------|---------------|
| 1 and 2 | `c020ce7^1..c020ce7` (#424) | `b1e03d5` / `083530b` | 9 | 15 files, +1867/-100 |
| 3 | `a08ed67^1..a08ed67` (#456) | `aa8ae50` / `764e94b` | 5 | 1 file, +554/-31 |
| 4 | `c66e844^1..c66e844` (#479) | `0ce2079` / `0829dbf` | 6 | 8 files, +1005/-490 |

Under `':(exclude)docs/plans/*'` the first range is 13 files and
+967/-100 and the third is 5 files and +550/-432; the second is
nothing but `docs/plans/`. So of 3,426 insertions across the three
ranges, 1,909 are this plan's own prose and its index row and 1,517
are things that run, are imported, or are copied by another
repository. That ratio is what makes decision 2 affordable.

No range touches `templates/shared-blocks/`, so the shared-block
version-bump question does not arise for the audited work. One
`templates/` file is in the first range,
`templates/review-tracking/README.md`.

#### Decisions

1. **Every wave-2 agent reads all three ranges, not one range
   each.** The shared block's reason for auditing the accumulated
   diff is that a phase-at-a-time audit misses what the phases did
   to each other, and an agent handed one range cannot see that
   either. The join is real here rather than hypothetical:
   `scripts/audit/checks/github_config.py` and
   `docs/audits/moving-ref-source-protection.md` are in the third
   range, and the workflows and the page that describe the same
   mechanism are in the first. A duplicated claim or a page made
   wrong by a later phase lives exactly across that seam.

2. **The code-facing agents (5b, 5c, 5e) read the ranges under
   `':(exclude)docs/plans/*'`; the documentation agent (5d) reads
   them whole.** Decision 1 is only affordable because of this
   split: it takes each code-facing agent from 3,426 insertions to
   1,517. The excluded file is the one thing in the diff that
   nobody executes, imports or copies. 5d reads it because a plan's
   prose is documentation, and this plan's prose has now been
   caught contradicting itself twice -- once by phase 4 and once by
   the survey above. Each brief states the figure it must measure
   under its own pathspec, so an agent that reads the wrong thing
   is caught by the runbook's totals rule rather than triaged.

3. **Phase 3 is audited by re-reading the live ruleset, as its own
   step (5f), by the management session rather than a sub-agent.**
   An operator PUT leaves no diff, so a diff-reading agent has
   nothing to hold; and the field that matters most,
   `bypass_actors`, is withheld from any credential that cannot
   edit the ruleset (`docs/audits/moving-ref-source-protection.md`
   `:178`), which is the whole reason the audit measures everything
   about this branch except that. The read therefore needs Mikal's
   own credential and cannot be delegated. It is a read: nothing in
   this phase PUTs a ruleset, and the step says so.

4. **The three plan-specific questions reach 5e corrected, with
   their known answers stated.** A brief that asks an agent about a
   job that does not exist spends its budget rediscovering the name,
   and one that asks whether a silent path exists gets back the
   comment that says it does. Where the survey has already answered,
   the brief says so and asks the next question instead.

5. **Wave 2 keeps the runbook's own effort and model for each
   section**: sonnet at medium for 2a, 2b and 2c, opus at high for
   2d. `PLAN-size-ratchet.md`'s phase 5 raised 2a and 2b to opus,
   and the reason there does not hold here -- that audit read 6,599
   insertions over three ranges, where decision 2 leaves these
   agents 1,517. The security section keeps opus because the
   runbook asks for it and because this plan's landings are
   token-handling workflow code.

6. **The runbook's ten-item management checklist is answered with
   three items marked void.** "Any blocking findings fixed and
   re-verified", "branch is up to date with `main`" and "ready to
   push" are about a branch about to be pushed; this phase audits
   what merged a fortnight ago. The other seven apply and 5g
   answers each with its evidence. `PLAN-size-ratchet.md`'s phase 5
   set this precedent rather than ticking items that cannot be
   true.

7. **Findings land as their own pull request, and this phase closes
   itself out.** Where the findings pull request lands after this
   one, it carries the `Merged` cell; where it lands first, which
   `plan-phase-landing` says is the common ordering, 5g sets this
   phase's `Status` to `Complete` and the plan's index row to
   `Complete` in this phase's own pull request, naming the findings
   pull request in the row so what the audit produced stays
   reachable. No follow-up pull request is opened for the sake of
   one cell.

#### Step plan

Steps 5b to 5e are independent and read-only and may be launched
together. 5a gates all of them: wave 2 is not worth spending on
until wave 1 passes (`PUSH-AUDIT.md:18-19`), and a wave-2 brief
whose range was never confirmed audits whatever the range happens to
be.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a (wave 1) | medium | opus | none | Management session, inline. Wave 1 of `PUSH-AUDIT.md`, three times. `git fetch origin` first -- `origin/main` is a cached ref and a stale one widens every range silently. **Confirm each range before trusting it**, by all four columns of the landings table above: `git rev-list --parents -n1 <sha>` must give the recorded parent pair, `git rev-list --count <sha>^1..<sha>^2` must give 9, 5 and 6, and `git diff --shortstat <sha>^1..<sha>` must give `15 files changed, 1867 insertions(+), 100 deletions(-)`, `1 file changed, 554 insertions(+), 31 deletions(-)` and `8 files changed, 1005 insertions(+), 490 deletions(-)`. Measure the branch commits as `^1..^2`, never as `<sha>^2..<sha>`, which also collects the first parent's commits since the merge base and so fails this gate on a correct range. Where the parents and the commit count both hold and only a diffstat differs, the recorded figure is wrong rather than the range: correct the table above and carry the corrected figure into every wave-2 brief, because halting here would stop a phase whose range is in fact right. Where either of the other two disagrees, that range is wrong and nothing below is worth running for it. Then run `pre-commit run --all-files` once on this branch, and every grep-level check of the *Wave 1* section once per range, recording every result per range including the empty ones -- an empty grep is a result and a skipped grep is not. Expect `pre-commit` to be clean and expect the long-line, third-party-import and hand-edited-`compliance.md` greps to be empty; the touched-files-over-800-lines check will name `scripts/tests/test_github_config.py` and `scripts/tests/test_github_config_moving_ref.py` for the third range, which is phase 4's subject rather than a finding, and the docs-touched check will name most of the diff. Say that no range touches `templates/shared-blocks/`, so the version-bump question does not arise, rather than omitting the item. Name the review marks the ranges staled rather than pruning or regenerating `REVIEWS.md` (`PUSH-AUDIT.md:710`): for a merged range that is naming history, since `prune-reviews` healed them on each push to `main`. Keep every grep's output verbatim per range -- section 2a opens by taking it as input (`PUSH-AUDIT.md:213-217`), a sub-agent inherits nothing, and what is not pasted into 5b's brief does not reach it. |
| 5b (runbook 2a, code quality) | medium | sonnet | none | Section 2a of `PUSH-AUDIT.md`, code quality, read-only, in a detached worktree at `origin/main` after `git fetch origin`. Substitute the three literal ranges into every command in that section, each with `-- . ':(exclude)docs/plans/*'` appended (decision 2), and tell the agent which range each command reads: `c020ce7^1..c020ce7`, `a08ed67^1..a08ed67` and `c66e844^1..c66e844`. Never pass the `${AUDIT_RANGE:-origin/main...HEAD}` expansion itself -- a sub-agent inherits nothing, the expansion falls to the default, and against landed work the default is an empty diff that reads as a clean review (`PUSH-AUDIT.md:40-57`). Paste 5a's verbatim grep output for all three ranges into this brief; the section opens by reading it. The second range is `docs/plans/` only, so under this pathspec it is empty: say so in the report rather than silently skipping it. **Require the report to state, per range, the files, insertions and deletions `git diff --shortstat` measured under the pathspec it was given**, which must be `13 files changed, 967 insertions(+), 100 deletions(-)`, empty, and `5 files changed, 550 insertions(+), 432 deletions(-)`. A report whose totals do not match is re-run, not triaged. Front-load what the code is: a path-filter job and its two gated jobs in `.github/workflows/ci.yml`; `update-docs` and `push-docs` in `.github/workflows/consistency-audit.yml`; `scripts/commit-audit-docs.sh`, a shell script that takes a page path and a `PUSH_TOKEN`; and in the third range a `MOVING_REF_REPOS` entry in `scripts/audit/checks/github_config.py` plus a pure test-module move. The move is a move: a renamed test, a reworded docstring or a changed assertion inside it would be a finding. Judge the touched files whole where `source-file-size` is in play rather than only the hunks, as the section requires. |
| 5c (runbook 2b, test review) | medium | sonnet | none | Section 2b of `PUSH-AUDIT.md`, test review, read-only, same detached worktree discipline, same three literal ranges with `-- . ':(exclude)docs/plans/*'`, same prohibition on passing the expansion, and the same per-range totals requirement with the same three expected figures as 5b (`13 files changed, 967 insertions(+), 100 deletions(-)`, empty, `5 files changed, 550 insertions(+), 432 deletions(-)`); a mismatched report is re-run. What the tests are: the first range adds `scripts/tests/test_commit_audit_docs.py` and changes `test_audit_workflow.py`, `test_ci_workflow_guards.py` and `test_registry.py`, which pin the new job's key, runner, token and gate; the third range moves two classes into `scripts/tests/test_github_config_moving_ref.py`, adds `MovingRefSourceProtectionDevelopmentTest` beside rather than beneath the `actions` class, and deletes `test_the_page_carries_the_known_gap` with its subject. Two specific questions beyond the section's own. First, phase 2's record claims the workflow mutations were each caught -- four for the new job -- and that `commit-audit-docs.sh` was exercised against a local bare repository for a missing or empty token, a missing page, an unchanged page and a concurrent prose edit: does the committed test code actually assert those, or did the exercise happen only in the session? Second, `MovingRefSourceProtectionDevelopmentTest` covers two cases, all-four-present and one-dropped: is a test that would notice the four contexts being replaced by four different strings present, or does the suite only count them? Report what is asserted, not what a docstring says is asserted. |
| 5d (runbook 2c, documentation review) | medium | sonnet | none | Section 2c of `PUSH-AUDIT.md`, documentation review, read-only, same detached worktree discipline and same prohibition on passing the expansion. This agent alone reads the three ranges **whole**, with no pathspec (decision 2), so its expected per-range totals are the landings table's own: `15 files changed, 1867 insertions(+), 100 deletions(-)`, `1 file changed, 554 insertions(+), 31 deletions(-)` and `8 files changed, 1005 insertions(+), 490 deletions(-)`; state them per range and expect a re-run on a mismatch. The documentation surface is `docs/audits/bypass-actor-identity.md`, `docs/audits/moving-ref-source-protection.md`, `docs/consistency-audits.md`, `ARCHITECTURE.md`, `templates/review-tracking/README.md` and this plan. The question that matters most is the one a diff cannot answer: **is any fact about this repository's branch protection, its two writers to `main`, or the compliance-page push now stated differently on two pages?** Four phases edited overlapping prose about one mechanism, and phases 3 and 4 each had to withdraw a claim an earlier phase made. Check in particular that no page still describes `main` as carrying only `deletion` and `non_fast_forward` rules, that no page presents `actions`' four contexts as the only set, and that the close-and-reopen workaround is described as what #469 actually showed rather than as "starts no workflows". `templates/review-tracking/README.md` is judged as the file it becomes in ten other repositories: placeholders consistent, no reference to a path that exists only here. Do not treat the plan's dated records as live claims -- a record of what a phase surveyed is history and is meant to read as wrong; a *Future work* bullet or a specification paragraph is live. If that distinction is unclear for a passage, report it as a question rather than a finding. |
| 5e (runbook 2d, security review) | high | opus | none | Section 2d of `PUSH-AUDIT.md`, security review, read-only, same detached worktree discipline, same three literal ranges with `-- . ':(exclude)docs/plans/*'`, same prohibition on passing the expansion, same per-range totals requirement and the same three expected figures as 5b. The section asks for the actual code and not the diff summary, so name the files: `.github/workflows/consistency-audit.yml` (`update-docs` at 350, `push-docs` at 398, `report-failure` at 528), `.github/workflows/prune-reviews.yml` (`prune-and-import` at 58), `.github/workflows/ci.yml` and `scripts/commit-audit-docs.sh`, read whole and at `origin/main` rather than only as hunks. Then this plan's three questions, corrected by its survey, with what is already known stated so the budget goes on what is not. (1) Which jobs reach the `review-marks` environment? The survey found exactly two, `prune-and-import` in `prune-reviews.yml` and `push-docs` in `consistency-audit.yml` -- confirm that, and say whether anything else could reach the environment's secret by another route: a reusable workflow, a composite action, a job that inherits secrets, or `workflow_call`. Do not audit other repositories' copies of `prune-reviews.yml`. (2) Can a pull request change what `push-docs` pushes before it runs on `main`? The mechanism is not what phase 2's brief said: the job makes no workspace checkout, clones `main` into `RUNNER_TEMP` with `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1` and `GIT_CEILING_DIRECTORIES` set, then `git checkout --quiet --detach "${GITHUB_SHA}"`, so the script comes from the audited commit rather than from the tip. The workflow has no `pull_request` trigger, `permissions: {}` at workflow level, a `github.ref == 'refs/heads/main'` guard on both jobs, and the page arrives as the `compliance-page` artifact from `update-docs`. So test the properties that are actually load-bearing: that `GITHUB_SHA` on a scheduled run is necessarily a commit on `main`; that the artifact cannot be substituted by another job or another workflow in the same run; that `commit-audit-docs.sh` adds only `docs/audits/compliance.md` and that its `git pull --rebase` cannot carry an unrelated commit into the push; and that the token, passed by `GIT_CONFIG_COUNT`/`http.extraheader`, is not reachable by anything else in the job or recoverable from its logs. Note for judgement, not as a finding: the ruleset requires a pull request at zero approvals, so "it had to merge first" means reviewed by CI rather than by a person. (3) Does any path leave the compliance page silently stale rather than reported by `report-failure`? One is already known and is documented in the workflow's own comment at lines 29-31: `report-failure` is gated on `failure()` rather than `always()`, so a cancelled run -- a manual cancel, or a runner or VM loss reported as `cancelled` -- reports nothing. The question is whether that is the **only** such path; walk every result combination of `audit`, `manage-issues`, `update-docs` and `push-docs`, including a `skipped` upstream, and say which produce no report. Severity per finding, as the section requires. |
| 5f (phase 3 re-read) | medium | management session | none | Management session with Mikal's own `gh` credential, because the `bypass_actors` key is withheld from one that cannot edit the ruleset (decision 3). **Reads only. No PUT, no ruleset edit, nothing written to GitHub.** Read `gh api repos/shakenfist/development/rulesets/21132499` and `gh api repos/shakenfist/development/rules/branches/main`, strip `_links`, and diff both against the read-back phase 3 pasted at lines 959-1041 of this plan. Confirm, item by item, each of the five things phase 3 recorded: four rule types present, `enforcement: active`, the `~DEFAULT_BRANCH` condition intact, exactly one bypass actor (`actor_id` 5538020, `actor_type` `Integration`, `bypass_mode` `always`), and the four required contexts each with `integration_id` 15368. Then confirm each context still names a job that exists: `CI paths`, `Lint and test` and `Audit smoke run` in `.github/workflows/ci.yml`, and `gitleaks` in `.github/workflows/secret-scan.yml` -- a required context naming no job never reports, and a required check that never reports blocks every merge. Record what drifted and what did not. Drift is a finding whatever its direction: a context added by hand, a bypass actor added, an enforcement weakened, or the ruleset having been replaced. Also read `gh api 'repos/shakenfist/development/rulesets/rule-suites?time_period=week&rule_suite_result=bypass'` and say whether every bypass in the last week is a `prune-reviews` or compliance-page push by the App, which is the one check on the bypass being used for what it was granted for. |
| 5g (record and close-out) | medium | opus | none | Management session, inline, after every other step. One commit, subject `Record the protect-main push audit.` Write into this section, under a *Record* heading: the confirmed ranges; what wave 1 found per range; what each of 5b to 5e found, with a verdict and severity per finding; and what 5f read back. Re-run any wave-2 report whose per-range totals do not match the figures its brief required -- that is the one check on this that does not depend on the agent noticing its own mistake. Answer the runbook's ten-item management checklist, marking "fixed and re-verified before push", "branch is up to date with `main`" and "ready to push" void for landed work with one sentence saying why (decision 6), and answering the other seven with evidence. Where the audit found nothing, say so in one sentence: it is a real result. Triage each finding into fix now, file as an issue, or decline with a reason written where the next reader will find it; critical and high security findings are fixed, not declined. Then close this phase out per decision 7: set this phase's `Status` to `Complete` in the Execution table, leave its `Merged` cell empty, and set the plan's row in `docs/plans/index.md` to `Complete`, naming the findings pull request in the row if one landed before this phase. Add anything the audit deferred to *Future work* with its issue number, and anything it fixed to *Bugs fixed during this work*, which still reads "None yet." Do not regenerate `REVIEWS.md` or `docs/audits/compliance.md`. |

#### Landing

Findings land as their own pull request against `main`, as the shared
block requires, and this phase's own pull request carries the record
and the close-out. Where a finding is cheap and local to this
repository it is fixed in the findings pull request; where it belongs
to another repository or to a plan already in flight it is filed as
an issue there and cited here. The plan is not complete until every
finding is resolved or declined in writing.

#### Risks and mitigations

1. **A wave-2 agent silently audits an empty diff.** This is the
   failure the runbook calls out as the one that reads as a clean
   review. Mitigation: every brief carries literal ranges rather
   than the `AUDIT_RANGE` expansion, and every report must state the
   per-range figures it measured under the pathspec it was given.
   5g re-runs any report whose totals do not match, rather than
   triaging it. The management session checks this, not the agent.
2. **Decision 2's pathspec hides a finding that lives in the plan
   file.** The excluded file is 1,909 of 3,426 insertions, so this
   is a real exposure rather than a formality. Mitigation: 5d reads
   all three ranges whole and is briefed specifically on the
   contradiction pattern this plan has already shown twice. The
   survey above found the fifth instance before the audit started,
   which is evidence the pattern is live rather than theoretical.
3. **5f is one keystroke from being a ruleset change.** The step
   reads two endpoints whose write forms are what phase 3 used.
   Mitigation: the step says reads only, names the two `gh api`
   calls without `-X`, and is run by the management session rather
   than an agent. Mikal sees each command.
4. **Phase 3's record is the only thing the live ruleset is checked
   against, and the record could itself be wrong.** Mitigation: 5f
   checks the four contexts against the jobs that must exist for
   them to report, which is a check on the ruleset's effect rather
   than on the record's fidelity, and it reads the bypass rule
   suites for the week, which is a check on use rather than on
   configuration.
5. **The audit meets two pre-existing failures and files them as
   findings.** Mitigation: both are named in *Scope* as out of
   scope, with what they are and why they predate the ranges, and
   5a's brief says to expect them.

#### Definition of done

1. Each of the three ranges is confirmed by all four columns of the
   landings table -- parent pair, branch-commit count and
   `--shortstat` -- and the confirming command output is in the
   record. A corrected figure is corrected in the table above, with
   a note saying the range was right and the record was not.
2. `pre-commit run --all-files` passes on this branch, and every
   grep-level check of *Wave 1* has a recorded result for each of
   the three ranges, including the empty ones.
3. Each of 5b, 5c, 5d and 5e has reported, and each report states
   the per-range files, insertions and deletions it measured. Every
   report's figures match the ones its brief required, or the report
   was re-run until they did; the record says which were re-run.
4. 5f's read-back is in the record, with a verdict on each of phase
   3's five recorded properties, a verdict on each of the four
   contexts naming a job that exists, and a verdict on the week's
   bypass rule suites.
5. Every finding has a severity, and a disposition of fixed, filed
   with an issue number, or declined with a reason in this plan. No
   critical or high security finding is declined.
6. The runbook's ten management-checklist items are each answered:
   seven with evidence, three marked void for landed work with the
   sentence saying why.
7. `grep -n 'bypass_actors' docs/plans/PLAN-protect-development-main.md`
   shows no live claim that the exported configuration file can
   measure the bypass list. Dated records of what a phase once
   believed are not live claims and stay.
8. This phase's `Status` reads `Complete` and its `Merged` cell is
   empty, and the plan's row in `docs/plans/index.md` reads
   `Complete`, naming the findings pull request where one landed
   first.
9. No ruleset, secret, environment or workflow was changed by this
   phase. It reads and records; the findings pull request is what
   changes anything.

#### Back brief and gate

Before 5a starts, the implementing session back briefs: which three
ranges it will audit and how it will confirm each; that wave 2 is not
launched until wave 1 passes; and that 5b, 5c and 5e read under
`':(exclude)docs/plans/*'` while 5d does not, with the figures each
is expected to measure.

One gate, before 5f: 5f reads a live ruleset with Mikal's credential,
and the two endpoints it reads are the ones phase 3 wrote. The
session shows the exact commands and confirms they are reads before
running them. Nothing else in this phase touches a live system --
there is no PUT, no dispatch, no secret and no push to `main` -- so
the only other gate is the back brief itself.

#### Record

Run on 2026-12-13 (AEDT), at `origin/main` `d1128b9`, with the branch
rebased onto it first. Mikal approved the back brief, the three live
reads of 5f, and the push in one answer.

**Ranges confirmed (5a).** All three agreed with the landings table on
all four columns -- parent pair, branch-commit count and `--shortstat`
-- so no figure needed correcting and nothing was halted.

| Range | Parents | Commits | `--shortstat` |
|-------|---------|---------|---------------|
| `c020ce7^1..c020ce7` | `b1e03d5` / `083530b` | 9 | 15 files, +1867/-100 |
| `a08ed67^1..a08ed67` | `aa8ae50` / `764e94b` | 5 | 1 file, +554/-31 |
| `c66e844^1..c66e844` | `0ce2079` / `0829dbf` | 6 | 8 files, +1005/-490 |

**Wave 1.** `pre-commit run --all-files` passes: actionlint over the
workflows and the shipped templates, shellcheck, flake8, skillsaw, the
two Renovate validators, the audit package and script tests, the
source-size ratchet and the review-tracking suite. Every grep-level
check has a recorded result for each range. Empty in all three: long
new Python lines, hand-edits to `docs/audits/compliance.md`, generated
blocks in a criterion specification, `FROZEN_ISSUE_TITLES` and
`issue_title` changes, `RETIRED_ISSUE_TITLES`, TODO/FIXME/HACK/XXX, and
plan references added to code. **No range touches
`templates/shared-blocks/`**, so the version-bump question does not
arise for the audited work. Every added import is standard library or
local; the only suppressions added are `# noqa: E402` after a
`sys.path.insert`, which is the existing pattern in `scripts/tests/`
and new in neither kind nor placement. The touched files over 800 lines
are `scripts/tests/test_registry.py` (1,569) in the first range and
`scripts/tests/test_github_config.py` (1,439) and
`scripts/audit/checks/github_config.py` (1,330) in the third; none
grew, and `test_github_config.py` fell from 1,816, which is what
retired its baseline entry. The ranges stale review marks on the files
they touch; `prune-reviews` healed those on each push to `main`, so
naming them here is history rather than work.

**Wave 2.** Four read-only agents, each in its own detached worktree at
`origin/main`, each given the three literal ranges rather than the
`AUDIT_RANGE` expansion. **Every report's per-range totals matched the
figures its brief required, so no report was re-run.**

**Phase 3's read-back, re-read live (5f).** Three read-only `gh api`
calls, run by the management session with Mikal's credential because
`bypass_actors` is withheld from one that cannot edit the ruleset. **No
drift.** Each of the five properties phase 3 recorded still holds:
the four rule types are present (`deletion`, `non_fast_forward`,
`pull_request`, `required_status_checks`); `enforcement` is `active`;
the condition is `include ["~DEFAULT_BRANCH"]` with an empty `exclude`;
`bypass_actors` holds exactly one entry, `actor_id` 5538020,
`actor_type` `Integration`, `bypass_mode` `always`; and the four
required contexts each carry `integration_id` 15368.
`current_user_can_bypass` reads `never` for the operator's own
credential, and `pull_request` still requires zero approvals.
`repos/shakenfist/development/rules/branches/main` shows the effective
rules coming from exactly one contributing ruleset, 21132499, with
`ruleset_source_type` `Repository`: no organisation-level ruleset has
appeared, which is the case the criterion would have to route to a
tool failure.

Each required context still names a job that exists, which is the check
on effect rather than on configuration -- a required context naming no
job never reports, and a required check that never reports blocks every
merge. `CI paths` is `.github/workflows/ci.yml:68`, `Lint and test` is
line 115 and `Audit smoke run` line 159; `gitleaks` is
`.github/workflows/secret-scan.yml:29`. The first is written
`name: "CI paths"`, quoted, which is worth recording because an
unquoted grep for it finds nothing and reads as a missing job.

The bypass is being used only for what it was granted for. Seventeen
bypass rule suites in the week to 2026-12-13, every one
`shakenfist-review-marks[bot]` on `refs/heads/main`: fifteen "Prune and
import review marks." and two "Regenerate the audit compliance page."
No human bypass, no other actor, and nothing else pushed under it.

**Confirmed findings.** Three, all this plan's own work, none critical
or high. Each is recorded here and fixed in the findings pull request,
not in this one. They are not fixed here: a push audit records, and the fixes
land as their own pull request.

1. **`docs/audits/bypass-actor-identity.md:106-110` knows only one
   exception, and there are now two.** The page says in the present
   tense that `sf-can-skip-merge-queue` (`Team`, actor id `11722172`)
   is a bypass actor on every one of the organisation's pull-request
   rulesets "except `actions`' `21132503`", and explains that `actions`
   is the exception because its ruleset carries the review-marks App as
   its only bypass actor. Phase 3 made this repository's ruleset
   21132499 a second such exception, which 5f confirmed live: its
   bypass list holds exactly one actor, the App. So the page tells a
   reader that this repository still carries a team bypass it does not
   carry, and understates the fleet's compliance by one repository. The
   page carries a "checked 2026-11-11" caveat, but the claim is
   present-tense and names no second exception. This is the
   cross-phase failure the accumulated-diff rule exists to catch:
   phase 2 edited this very page, phase 3 changed the ruleset, and
   nothing went back. Severity: medium.
2. **The `development` entry in `MOVING_REF_REPOS` is guarded by no
   test, where the `actions` entry it was modelled on is.** Dropping
   `gitleaks`, `CI paths` or `Audit smoke run` from the development
   entry leaves all 28 tests in
   `scripts/tests/test_github_config_moving_ref.py` passing. The
   equivalent weakening of the `actions` entry fails two,
   `test_a_partly_cleared_context_list_fails_naming_what_went` and
   `test_a_status_checks_rule_requiring_nothing_fails_naming_the_checks`,
   both of which hard-code that repository's context set.
   `MovingRefSourceProtectionDevelopmentTest` has no equivalent: its
   pass case asserts each context appears in the check's details, but
   those details report what the *ruleset* requires, taken from the
   fixture, not what the table requires, so a weakened table still
   satisfies them. Its failure case drops a context from the ruleset
   rather than the table, and only `Lint and test`. Phase 4's decision
   to add two cases beside the `actions` class rather than inherit its
   twenty-three was sound; the two chosen leave unguarded the one
   artefact phase 4 exists to add. Phase 4's done item 4 is true as
   written and narrower than it reads. Measured by mutation on a copy
   of `github_config.py`, restored afterwards and verified clean.
   Severity: medium.
3. **Two live passages still carry the mechanism #469 disproved.** Open
   question 5 gives as its default documenting the workaround "close
   and reopen the pull request, which is an event from your account and
   so triggers CI", and unlike questions 1, 2 and 3 it carries no
   `Decided` marker, so a reader takes the default as the decision. The
   *Future work* bullet on `export-repo-config` says an App token would
   make "CI starts without a close and reopen", which names the
   inferior workaround as the thing being avoided. What #469 showed is
   that GitHub creates the run immediately, parks it at
   `action_required` having run no jobs, and that re-running it from a
   person's account clears it. These are the same class as the #352
   bullet corrected on 2026-12-12, which phase 4 withdrew at the
   specification and in `PLAN-workflow-ref-trust.md` while leaving this
   plan's own live sections carrying it. Severity: low.

**One finding withdrawn on verification.** Section 2a reported that the
test move was not pure, citing a reworded docstring and a deleted test.
It is not a finding: 2a measured the whole merge range, and purity was
step 4a's property. In `01916aa` the only added lines that were not
also removed are the new module's own header -- shebang, module
docstring, imports, the `sys.path.insert`, the comment explaining why
`GithubConfigTestCase` and `RefusingGitHub` stay behind, and the
`__main__` block -- and the only removed line that did not reappear is
the import that shed `CheckTestCase`, which stayed in the old module.
Not one line of test code changed. The docstring rewrite and the
deletion of `test_the_page_carries_the_known_gap` both arrived in
`5e4f234`, which step 4b and decision 3 directed.

**Where the audit found nothing.** Both questions that asked for a
negative answer have one. Nothing but `prune-and-import`
(`prune-reviews.yml:58`) and `push-docs`
(`consistency-audit.yml:398`) reaches the `review-marks` environment on
an admitted ref: no `.github/actions/` directory exists, no workflow
here carries `workflow_call`, and no caller of a cross-repository
reusable workflow passes `secrets: inherit` or any explicit `secrets:`
mapping. And no pull request can change what `push-docs` pushes before
it runs on `main`: the workflow has no `pull_request` trigger,
`permissions: {}` at workflow level and a `refs/heads/main` guard on
both jobs; the `compliance-page` artifact resolves per run and cannot
be substituted; `commit-audit-docs.sh` stages one literal path with no
glob and no `-a`; and the token is step-scoped, passed only via
`GIT_CONFIG_COUNT`/`extraheader` on the single `git push`, never
written to `.git/config`. No `permissions:` block was widened in any
range -- the first range *adds* `permissions: {}` and
`persist-credentials: false`, and drops the `|| github.token` fallback.
No credential-shaped string was added. No attacker-controlled value is
interpolated into a shell command, a `gh` call or a prompt.

**The cancelled run is the only silent path inside the job graph.**
Walking every result combination of `audit`, `manage-issues`,
`update-docs` and `push-docs` on `main`, any single failure anywhere
reaches `report-failure`, because `failure()` is true when any `needs`
ancestor failed and a skipped sibling does not suppress it; a job that
exceeds `timeout-minutes` is a failure and reports. Only cancellation
escapes, as the workflow's comment at lines 29-31 says -- and it is
wider than a manual cancel, because a VM-class runner that never picks
the job up is also surfaced as `cancelled`, at which point `!cancelled()`
skips everything downstream while `failure()` stays false.

**Observations, recorded and not actioned.** The `ci_paths` comment
block runs to about 40 lines on a roughly 15-line job, the
`lint-and-test` gate carries 8 lines of comment on a 2-line `if`, and
the `push-docs` "No actions/checkout" comment is 14 lines on one step;
a few sentences narrate what the step replaced rather than stating a
constraint, and the `update-docs` comment appends a paragraph to an
older one, which `comment-proportion` treats as a finding. Phase 2's
record says four workflow mutations were each caught; the guard tests
it names are committed and are text-level pins, but no mutation
harness or record is, and this repository does commit such harnesses
elsewhere (`scripts/tests/test_ci_workflows.py` has a `_mutate`
helper), so the number is unverifiable from the tree. The
`tools/source-size-baseline` entry for `test_registry.py` is 12 lines
looser than the file, which phase 4 recorded and predates these ranges.

**Problems that predate the plan**, raised by the audit and not
findings of it. Both were filed as issues on 2026-12-13, with Mikal's
agreement, rather than given a place in this plan: they predate
`c020ce7^1`, so a plan that did not cause them is the wrong place to
carry them, and they are not listed under *Future work* either, because
that list exists to be filed as issues when the plan retires and these
already are.

* [#561](https://github.com/shakenfist/development/issues/561):
  nothing notices a compliance page that stopped being regenerated.
  `report-failure` has no in-graph hole other than the cancelled run,
  but three shapes sit outside the result space it watches -- a run
  that is never created, `report-failure` failing itself, and a
  VM-class runner that never picks the job up being surfaced as
  `cancelled` rather than `failure`. Nothing measures the page's age:
  the only mention of `docs/audits/compliance.md` under
  `scripts/audit/checks/` is a docstring at `ci_workflows.py:254`.
* [#562](https://github.com/shakenfist/development/issues/562):
  `lint-and-test` runs pull request code on the static runner. `ci.yml`
  states at lines 82-86, about `ci_paths`, that "a fork's file content
  never reaches this long-lived static runner at all", and the next job
  checks out the pull request head on that same runner and runs
  `pre-commit run --all-files` from the pull request's own
  `.pre-commit-config.yaml`, which chooses the hook repositories that
  execute. The repository is public. Its checkout is also the only one
  here without `persist-credentials: false`. Whether a fork can reach
  it today turns on a repository setting the audit did not read, which
  is itself the point: the file states the property as though the code
  guaranteed it.

**A consequence of phase 2's detached checkout**, which belongs with
the findings rather than with the pre-existing problems: because the
clone is detached at `GITHUB_SHA`, `push-docs` compares the regenerated
page against *that* commit's copy rather than `main`'s tip, so a commit
landing on `main` during the run that alters the generated region can
leave the script exiting zero with "No changes to the audit compliance
page" while `main` keeps the other content and the run stays green.
Narrow, since only this workflow writes that region. Severity: low.

**Management checklist.** Of the runbook's ten items, three are void
for landed work and are marked so rather than ticked: "any blocking
findings from 2a/2b/2c fixed and re-verified", "branch is up to date
with `main`" and "ready to push" are about a branch about to be pushed,
and this phase audits what merged a fortnight ago. The other seven:
wave 1 passed and its greps are recorded above; wave 2's findings are
reviewed and listed; the security findings are assessed and none is
critical or high; no shared-block version was bumped, deliberately or
otherwise, because no range touches one; `docs/audits/compliance.md`
and `REVIEWS.md` are generated and were not hand-edited in any range,
and no criterion specification grew a generated block; the review marks
the ranges staled are named above rather than pruned; and the commit
history of this phase is two planning commits and this record, with no
fixups, no WIP subjects and no stray files.

**Close-out.** This phase raised findings, so by
`plan-phase-landing` the pull request that fixes them is the carrier
rather than this one. The audit record merged as `d68f1dc` (#560) with
phase 5 still reading `In progress`, because claiming `Complete` over
three open findings would have said the plan was done when it was not.
The findings pull request then filled this phase's `Merged` cell with
that commit and set both this row and the plan's index row to
`Complete` -- the ordering decision 7 treated as the less likely one,
and the only one available once the findings were real.

**What the findings pull request did.** Finding 1: the team-bypass
paragraph in `docs/audits/bypass-actor-identity.md` now names both
rulesets that carry the App as their only bypass actor, `actions`'
`21132503` and this repository's `21132499`, with both re-read on
2026-12-13, and says that a repository moving onto the App belongs in
that list. Finding 2: `MovingRefSourceProtectionDevelopmentTest` gained
`test_the_table_still_requires_all_four_contexts`, which asserts the
entry itself rather than inferring it from a fixture, and
`test_every_required_context_names_a_job_that_exists`, which reads the
job names out of `ci.yml` and `secret-scan.yml` -- the check 5f did by
hand, and the one the table cannot make for itself. The `actions`
entry gained the mirror of the first case on review, so each entry in
the table is now pinned by a case whose subject the entry is rather
than by two that hard-code its contexts for another purpose: the
finding was that an entry could be weakened in silence, and one of two
entries fixed would have left half of it standing. Seven mutations
hold the set, each run on a copy and restored afterwards: dropping
`gitleaks` from the development entry fails that entry's case and
nothing else, and from the actions entry fails its case plus the two
incidental ones, which is the asymmetry the mirror removes; renaming
the `Audit smoke run` job, and deleting a job's `name:` so its context
becomes the job id, each fail the job-existence case naming what it
could not find; and a quoted job name, a job name carrying a trailing
comment, and a reordered table entry each still pass, which is what
the key reader and the set comparison are for. Finding 3: open
question 5 carries a `Decided` marker and the mechanism #469
established, and the *Future work* bullet no longer names a close and
reopen as the thing an App token would avoid.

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
not-applicable." A brief that names four of the criterion's five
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
* Any new or changed criterion has all five of its files in step:
  the `Check` subclass in `scripts/audit/checks/<family>.py`, its
  registration in `CHECKS` in `scripts/audit/registry.py`, the
  specification under `docs/audits/`, its row in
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

* A merge queue on this repository, which would close #411 rather
  than narrow it (open question 3).
* `export-repo-config` in `shakenfist/actions` opening its pull
  request with an App token, so that its checks report on their own
  rather than needing a person to re-run a run GitHub parked at
  `action_required`, here and on `actions` (open question 5).
* #399: a failed re-review is invisible in the pull request's checks.
  Required checks make the visible checks matter more, which makes
  this gap matter more.
* #352: a read identity for the audit that can see `bypass_actors`,
  which would turn this plan's bypass read-back from a reviewer's
  confirmation into a measurement. Phase 3's survey offered a cheaper
  half-measure beside it -- a criterion reading `bypass_actors` out of
  `.github/exported-config/ruleset-protect-default-branch-history.json`,
  on the premise that the export workflow's `GITHUB_TOKEN` can read the
  key the audit's token is refused -- and phase 4 withdrew it rather
  than rewording it (phase 4, decision 5). #469 disproved the premise.
  The exported file reads `"bypass_actors": null` today, and read `[]`
  until `235350e` on 2026-12-01, while the live ruleset holds the
  review-marks App. The export workflow's jq is
  `[.bypass_actors[]? | ...]`, and that `?` makes "this token cannot
  see the key" indistinguishable from "there are no bypass actors", so
  a criterion reading the file would report compliance for a ruleset
  whose bypass list had been widened to anybody. There is no
  half-measure here, and #352 is the whole of it.
* #461: `main`'s merge gate is now coupled to the ephemeral runner
  pool, because `gitleaks` is the one required context that cannot run
  on a static runner (it needs trixie for the package). Filed from
  phase 3's *What the pool found*.

### Bugs fixed during this work

Three, all found by phase 5's push audit of this plan's own work and
all fixed in its findings pull request: a page naming one exception to
the team bypass where there were two, a table entry whose weakening no
test would have caught, and two live passages still carrying the
close-and-reopen mechanism #469 disproved. The audit also raised two
problems that predate the plan, filed as
[#561](https://github.com/shakenfist/development/issues/561) and
[#562](https://github.com/shakenfist/development/issues/562) rather
than carried here.

Related issues, as of writing: #393 is the issue this plan
answers, and it is already closed: #424's body closed it on
2026-11-18, when phases 1 and 2 merged and before the ruleset that
answers it existed, so phase 4 references it rather than closing it.
#411 is narrowed by phase 3 and stays open for the merge-queue
decision.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
