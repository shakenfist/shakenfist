# Automated advisory triage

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

RustSec published 622 advisories in 2026, against 173 in 2025.
Measured on 2026-11-30 from a shallow clone of
RustSec/advisory-db, counting every `crates/*/RUSTSEC-*.md` by its
`informational` key, where an absent key means a vulnerability:

| Year | Total | Vulnerability | Unmaintained | Unsound | Other |
|------|-------|---------------|--------------|---------|-------|
| 2023 | 126 | 82 | 18 | 26 | 0 |
| 2024 | 142 | 79 | 42 | 20 | 1 |
| 2025 | 173 | 74 | 65 | 34 | 0 |
| 2026, to 11-30 | 622 | 465 | 69 | 85 | 3 |

The three named categories do not exhaust the `informational`
key, which takes other values as well, so `Other` is carried as
the residual against the total rather than left to a reader's
arithmetic. The 2026 row is eleven months measured against
complete years; the per-day figure below is derived from the
partial year and is consistent with it, but the row is not a
full-year count and the comparison understates the step.

The growth is in the one category that is fatal to a gate.
`unmaintained` advisories went from 65 to 69, and cargo-deny
scopes those to the workspace's direct dependencies anyway, which
is why nine of the fleet's twelve ignores were found to suppress
nothing (PLAN-advisory-ignore-review). Vulnerability advisories,
fatal at every scope, went from 74 to 465 -- a factor of 6.3, or
about 1.4 a day across the ecosystem. Whatever is behind that
step, the arrival rate is the planning assumption rather than an
anomaly to wait out.

Both scanners gate merges. In ryll, `ci.yml`'s smoke tier runs
cargo-audit and cargo-deny on every pull request and `Can
enqueue` reads their outcome, so an advisory published against a
crate already in the lockfile blocks every open pull request
until a human resolves it. Measured in ryll on 2026-11-30, hours
after RUSTSEC-2026-0620 was published: four of six open pull
requests -- 831, 832, 843 and 844 -- were failing `cargo audit`,
`cargo deny` and `Can enqueue` on an advisory none of them had
anything to do with.

That was the second occurrence in a month:

| Advisory | Crate | Resolution |
|---|---|---|
| RUSTSEC-2026-0596 | etherparse 0.21.0 | lockfile bump to 0.21.1 (ryll 802) |
| RUSTSEC-2026-0620 | curve25519-dalek 5.0.0-rc.1 | accepted as an ignore (ryll 845) |

The first is recorded in PLAN-advisory-ignore-review's *Bugs
fixed during this work*, and is what started that plan.

The two resolutions were not the same kind of work, and that is
the fact this plan rests on. The first was a one-line `cargo
update`. The second took around twenty minutes of evidence
gathering, none of it mechanical: reading the advisory's
per-version table to find that only the AVX-512 backend
miscomputes and that `serial`, `fiat` and AVX2 are all correct;
confirming that no workflow and no `.cargo/config.toml` sets
`--cfg curve25519_dalek_backend="unstable_avx512"`, and that
every shipped build takes `dtolnay/rust-toolchain@stable`, on
which that backend cannot be selected at all; tracing four levels
of version requirement through crates.io to establish that
`ironrdp-connector` 0.10.0 requires `picky = "=7.0.0-rc.25"`,
which requires `curve25519-dalek = "=5.0.0-rc.1"`, so that no
`cargo update` reaches the patched 5.1.0 and a `[patch]` entry
cannot either; and checking that the crate arrives behind ryll's
default-off `rdp` feature and so is in no release artefact. The
verdict was "accept it", and those twenty minutes are what make
the verdict checkable rather than a guess.

Scanner coverage across the Rust repositories is uneven, and
there is no template:

| Repository | Scanners | Shape |
|---|---|---|
| ryll | cargo-audit, cargo-deny | `supply-chain.yml` weekly, plus `ci.yml`'s smoke tier on every pull request; the original |
| andris | cargo-audit, cargo-deny | near-identical copy of ryll's, differing in comments, `timeout-minutes` and where `permissions:` sits |
| teneral | cargo-deny only | `make deny` inside its build container, weekly and on pull requests; gates no merge and is in no `needs:` list |
| uncalibrated-sextant | none | carries a `Cargo.lock` |
| visual-digest-rust | none | carries a `Cargo.lock` |

A Claude-in-CI harness already exists and is the thing to reuse.
`templates/issue-fix/` dispatches a cheap triage model, applies
its attempt label before the attempt so that a crash cannot cause
a retry loop, runs the work through `claude-model-fallback.sh` so
that an exhausted allowance moves to the next model rather than
stopping the automation, extracts the model's own pull request
description with `extract-model-block.sh`, measures the change
with `measure-change-size.sh`, defuses mentions and closing
keywords with `neutralise-pr-body.sh`, and publishes a draft pull
request with a `NO_FIX` decline path. Each of those four scripts
is pinned by tests under `scripts/tests/`, and its README records
what each guard rail was added to stop -- which is the part worth
reading before writing another one.

kerbside-patches' `_build/rebase-with-claude.sh` is the earlier
version of the same idea, and is the one to learn from rather
than copy: no model fallback, no size budget, no body
neutralisation, and a `gh pr create` with no existence check, so
a second run on the same day fails at that step.

## Mission and problem statement

Cut what a published advisory costs from a morning of somebody's
attention to the review of a draft pull request, without making
the scanners weaker. Two pieces, separable, and in this order:

**1. The gate stops punishing unrelated work.** At pull-request
time the advisories check fails only on an advisory that the pull
request's own diff introduces. An advisory published against the
lockfile already on the base branch is reported and does not
block the merge. The fatal whole-set gate stays on the default
branch and on the weekly cron, where it blocks nobody and is
still red until somebody acts. cargo-deny's licence, source and
ban checks stay fatal at pull-request time, unchanged: only
advisories move.

The subtraction applies only to findings that carry an `(advisory
ID, crate, version)` triple. The advisories check also emits
diagnostics that carry no triple, and they stay fatal at
pull-request time: `unused-ignored-advisory` and an expired
ignore. The differential script treats both as fatal itself,
whatever level ryll's `deny.toml` has `unused-ignored-advisory`
set to, so that phase 1 does not have to wait on
PLAN-advisory-ignore-review's adoption in ryll to be correct; once
that adoption lands, cargo-deny fails on the first of them too. Neither is caused by a third party publishing an advisory
-- one is caused by the diff and the other by the calendar -- so
neither is the thing this change is making non-blocking, and a
differential gate that swallowed them would silently undo the
prerequisite plan's liveness lint on exactly the pull requests
that make an ignore unused. There is nothing to subtract them
against in any case, so the script classifies every finding
rather than assuming each one carries a triple: a diagnostic it
cannot parse into one is fatal, not dropped.

This half involves no model at all, and it is what the November
measurements say actually hurts.

**2. A triage job proposes the resolution.** When a scheduled
scan finds an advisory that is on no ignore list and has no
tracking issue, a Claude job gathers the evidence and reaches one
of three verdicts:

| Verdict | Condition | Output |
|---|---|---|
| `BUMP` | a lockfile or manifest change reaches a version outside the affected range, after which the advisory under triage appears in neither scanner's machine-readable output and the change introduces no advisory that was not reported before | the change, as a draft pull request |
| `IGNORE` | no reachable upgrade **and** the vulnerable path is unreachable in every shipped configuration, after which the advisory under triage appears in neither scanner's machine-readable output | the ignore entries -- every scanner list that advisory needs -- and their rationale, as a draft pull request |
| `ESCALATE` | anything else, including evidence the job could not complete | an issue and a notification, and no pull request |

`ESCALATE` is the default rather than the last resort. A job that
declines is working correctly; a job that guesses is not, and the
prompt has to say which of those it is being paid for.

**The evidence is the deliverable, not the verdict.** A draft
pull request from this job carries in its description what a
reviewer needs in order to check the verdict in a minute rather
than rederive it in twenty:

- the output of `cargo tree -i <crate>`, so that the path into
  the tree is visible rather than asserted;
- for a claim that no upgrade exists, cargo-deny's own
  "dependents have version requirements that preclude updating"
  lines where it emits them, and otherwise the requirement chain
  read from crates.io, named version by version;
- for `IGNORE`, the *negative* evidence: the grep that found no
  enabling cfg, feature or `RUSTFLAGS`, quoted, and the toolchain
  that shipped builds use;
- whether the crate reaches a shipped artefact at all, from the
  feature defaults.

The negative evidence is the part that matters. An `IGNORE` is an
assertion that something cannot happen, which is a security
claim; the reviewer's question is "how do you know", and the
answer belongs in the description rather than in the transcript.

**This plan runs after PLAN-advisory-ignore-review's phase 2 in
ryll -- its step 2a -- and depends on it.** That plan's phase 1
defines the form an ignore entry takes, a table with an `id`, a
non-empty `reason` and an absolute `expiry`, and writes the
criterion that measures it; but the criterion lands in this
repository and changes nothing in ryll. It is that plan's phase 2,
step 2a, that sets `unused-ignored-advisory = "deny"` in ryll's
own `deny.toml` and converts ryll's ignores to the expiring form,
so that an ignore which has stopped suppressing anything fails the
run. This plan's work lands in ryll, so the prerequisite is the
adoption and not the criterion: a merge of phase 1 alone would
leave ryll exactly as it is today. Both halves matter here for one
reason: a job that can author
security exceptions must write them in a form that expires, and
that dies when it stops being true. Building this half first
would have the job emit bare ID strings for the other plan to
migrate, and would give its exceptions no clock at all.

Not covered: the review clock and the stale-ignore lint
themselves, which are that plan's; paying down the existing
ignore debt, which stays with each repository; advisory
ecosystems other than Rust; and whether every Rust repository
should run a scanner at all, which that plan's *Future work*
already carries as a criterion of its own, and which phase 3 must
either take on or defer in writing.

## Open questions

1. **Does a non-blocking pull-request gate give up anything
   real?** Default answer: no. A pull request that introduces a
   vulnerable dependency still fails, the default branch and the
   weekly cron still fail on the whole set, and what is given up
   is blocking unrelated merges while a known advisory sits
   untriaged -- which today is bought by blocking every merge. If
   the real answer is that a red default branch gets ignored in a
   way a red pull request does not, then the honest fix is
   notification, not a gate on unrelated work, and phase 1 should
   add the notification rather than keep the gate.
2. **May the job author an `IGNORE` at all?** Default: yes, as a
   draft pull request only, carrying the evidence contract and an
   expiry, never on the default branch and never merged by the
   job. The alternative -- `BUMP` only, with every `IGNORE`
   escalating to a human -- is defensible and gives up most of
   the value, because `IGNORE` is the expensive verdict and
   `BUMP` is the one a dependency bot can nearly do already.
   This is Mikal's call, and phase 2 does not start before it is
   answered.
3. **Where does it run?** `[self-hosted, claude-code]` is the
   only pool with the CLI, it is shared and mutable, and the job
   would use `--dangerously-skip-permissions` as issue-fix does.
   Default: the same posture and the same token discipline as
   issue-fix. Note that unlike issue-fix, this job reads the
   advisory database and crates.io, so it takes
   attacker-influenceable text into an agent with push access;
   step 2c is where that is dealt with rather than assumed away,
   and it comes before the first run against live advisory text.
4. **Per repository, or once for the fleet?** Default: per
   repository, because every piece of evidence is
   repository-specific -- the lockfile, the feature defaults, the
   toolchain, which configurations ship. A central job would have
   to clone each repository to answer the same questions anyway,
   and would then be opening pull requests across several
   repositories from a single run. The scan that *triggers* the
   job could still be central, and *Future work* keeps that open.

## Execution

Phases 1 and 2 land in ryll, where the measurements were taken,
which runs both scanners, and which has the plan files and a
`PUSH-AUDIT.md`. Phase 3 is the only phase that changes what the
fleet is measured against, and it is the only one with blast
radius outside one repository.

Phases 1 and 2 therefore record `ryll <sha> (#pr)` in the
`Merged` column, and each is audited against ryll's default
branch by the pull request that lands it. Phase 3's record is one
line per adopting repository, which does not fit a cell, so it
lives as a `Merged:` line in that phase's own section and the
column points there; every other phase records in the column.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Stop the gate blocking unrelated work | Not started | |
| 2. The triage job in ryll | Blocked | |
| 3. Template, criterion and fleet adoption | Not started | see section |
| 4. Push audit | Not started | |

Phase 2 is `Blocked` because both of its prerequisites are
outside this plan: PLAN-advisory-ignore-review's phase 2 has to
land in ryll -- its step 2a, not merely its phase 1 criterion in
this repository -- and open question 2 is Mikal's to answer.
Phase 1 is `Not started` rather than `Blocked` deliberately: it is
written so that nothing in it waits on that adoption, which is
what the fatal-regardless-of-level rule in *Mission* and step 1d's
replay are for. Phase 3's
blocker is internal -- phase 2's four weeks of verdicts -- so it
stays `Not started`.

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

### Phase 1: stop the gate blocking unrelated work

Effort: medium. No criterion changes and no model is involved.
The risk is in getting the comparison right, not in the design.

Lands in ryll. andris and teneral are phase 3's problem: andris
has the same shape and no open pull requests to unblock, and
teneral's advisory job gates no merge, so neither is urgent.

#### Steps

| Step | Effort | Model | Isolation | Brief |
|------|--------|-------|-----------|-------|
| 1a | medium | opus | none | Management session, inline. Settle the mechanism and record it in ryll's `docs/ci.md` beside the existing supply-chain policy. The recommended shape is a differential run: resolve the set of `(advisory ID, crate, version)` triples for the merge base's `Cargo.lock` and for the pull request's, and fail only on a triple in the second and not the first, so that a pull request introducing a vulnerable dependency -- or moving an already-affected crate to a different vulnerable version, or adding a second vulnerable copy of it -- still fails while one that merely coexists with a newly published advisory does not. Keying on the bare advisory ID is the mistake to avoid: it subtracts out any instance of an ID the base branch already carries, whichever crate version triggered it. Neither cargo-deny nor cargo-audit has such a mode, so this is a script rather than a flag. Settle which commit the base set comes from and record why, because the merge base alone fails open: if the base branch has since bumped a lockfile to resolve an advisory and this branch still carries, or restores, the vulnerable version, that triple is in the merge base, is subtracted out, and the gate goes green on a pull request whose merge reintroduces a vulnerable dependency onto `develop`. The recommendation is to subtract a triple only when it is present in *both* the merge base and the base branch tip, which keeps a stale base from blocking unrelated work -- an advisory published against a version both of them carry is still subtracted -- while failing a branch that reverts a fix the base branch landed. Record the residual case that choice accepts: where the base branch moved an already-affected crate to a different vulnerable version, the two base resolutions share no triple and a pull request from before that move is failed by an advisory it did not introduce. That is the fail-closed direction, it is visible, and a rebase clears it, which is why it is the one to accept. Settle also how the advisories check's non-triple diagnostics are classified, per *Mission*: the recommendation is that `unused-ignored-advisory` and expiry failures stay fatal at pull-request time, and that a diagnostic the script cannot parse into a triple is fatal rather than dropped. The alternative -- advisories non-fatal at pull-request time and fatal on `develop` and the cron -- is simpler and strictly weaker, because it stops failing a pull request that adds a vulnerable crate; take it only if the differential run proves unreliable, and record which was chosen and why. Also settle open question 1, including whether a red `develop` needs a notification to be as loud as a red pull request was, and confirm exactly how `Can enqueue` reads the advisories jobs today and what it should read instead. |
| 1b | medium | opus | worktree | Write the differential script as `tools/<name>.py`, standard library only, with its tests beside it as `tools/test-<name>.py` and a `ci.yml` step running `python3 -I tools/test-<name>.py`. That is ryll's convention for a `tools/` script with tests -- mirror `tools/check-ci-gates.py` and `tools/test-check-ci-gates.py`, which is the closest equivalent in both shape and purpose, a Python script that reads machine-readable CI data and whose failure mode is a vacuous pass. Do not read "ryll's test layout" as `cargo test`: these tests are standalone unittest scripts invoked directly, not a workspace suite, and `tools/` holds both shell and Python shapes so the choice has to be made here rather than by the sub-agent. Both sets come from machine-readable output -- `cargo deny --format json` and `cargo audit --json` -- never from parsing human output, whose wording moves with the tool, and each element is the `(advisory ID, crate, version)` triple that output already carries rather than the ID alone (1a). Confirm where each scanner's JSON carries the crate and the version, against the versions ryll runs, before building the comparison on it: cargo-audit's `--json` carries the package name and version on the finding, while cargo-deny's `--format json` reports the affected crate through a nested graph rather than as a flat triple. Where a cargo-deny diagnostic does not name a version unambiguously, resolve it from the lockfile the run was given for that diagnostic's crate, and if that is ambiguous too treat the finding as unparseable and fail the run, per the classification rule above -- never guess a version in order to have something to subtract. Both resolutions run against one advisory-database snapshot: fetch the database once, record the commit it resolved to, and point both runs at that copy with fetching disabled -- `cargo deny fetch` into a path `advisories.db-path` names and then `--offline`, and cargo-audit's `--db` with `--no-fetch` -- confirming the flag spellings against the versions ryll actually runs rather than against this paragraph. Two independent fetches can see two databases, and an advisory published between them lands in the base set and is subtracted out of the new one -- the gate goes green on an advisory the pull request really did introduce, which is the fail-open direction and invisible. It must fail closed: a run that cannot resolve either set, or that cannot show both resolutions used the same database revision, exits non-zero rather than reporting that there are no new advisories, which is the failure mode that would quietly turn the gate off. The merge base is computed explicitly rather than assumed to be the base branch tip, and the base set is whichever of the two 1a settled -- on the recommendation there, a triple is subtracted only when both the merge base and the base branch tip carry it. Findings that carry no `(advisory ID, crate, version)` triple are never subtracted and are fatal (*Mission*): the script classifies each finding, and one it cannot parse into a triple fails the run rather than falling out of either set. The unit tests cover each fail-open case by name: an unresolvable merge base, unparseable scanner JSON, the two resolutions disagreeing about the advisory database revision, a base branch that resolved the advisory while the branch lockfile has not -- which must be red -- and an advisories diagnostic carrying no triple, `unused-ignored-advisory` being the one that will actually arrive, which must also be red rather than silently dropped. Keep the script inside the five-line-step convention: the workflow calls it, and does not inline it. |
| 1c | medium | opus | worktree | Wire it into `ci.yml`'s smoke tier for the `cargo audit` and `cargo deny` advisory lanes, leaving cargo-deny's licence, source and ban checks fatal and whole-set at pull-request time. Leave the weekly `supply-chain.yml` cron and any push-to-`develop` run fatal and whole-set: those are the gate now, and the header comments in both files say what each run is for, so both need updating. Reconnect `Can enqueue` per 1a. |
| 1d | medium | opus | none | Management session, inline. Prove it in both directions, on scratch branches rather than on the work. The replay has to wind back ryll 845, and 845 is an ignore rather than a bump: it touched `deny.toml`, `.cargo/audit.toml` and a plan file and no lockfile at all, and curve25519-dalek is still pinned at the affected 5.0.0-rc.1 because no upgrade reaches the fix. So the scratch branch removes the RUSTSEC-2026-0620 entries from both lists and leaves the lockfile alone; restoring a pre-845 lockfile would restore nothing, and leaving the entries in place would make the branch green because the ignore suppressed the advisory rather than because the comparison worked -- green on `develop` and the cron too, which is the opposite of what this step is asserting. Removing the entries is also what makes the run about the advisory rather than about a dead ignore, and this step does not wait on the prerequisite plan to do it: if ryll's `deny.toml` still has `unused-ignored-advisory` at cargo-deny's default `warn` when the replay runs, the script's own fatal-regardless-of-level rule (*Mission*) is what the replay exercises, and the assertion either way is that the advisory, and not a dead ignore, is what the run turns on. Record which of the two levels was in force, because it says whether cargo-deny or the script produced the red. That branch must then be green at pull-request time and red on `develop` and the cron, and a branch that adds a crate with a live advisory must be red at pull-request time. Record both results in this plan, and for each verdict name which mechanism produced it -- the differential subtraction, an ignore, or the whole-set gate -- so that a green is evidence rather than a coincidence. Run `pre-commit run --all-files` and ryll's `PUSH-AUDIT.md` over the branch, and record the audit in the pull request description. |

#### Definition of done

- The four pull requests blocked on 2026-11-30 would have been
  green, demonstrated on a replay rather than argued, with
  RUSTSEC-2026-0620's ignore entries wound back so that the green
  is the comparison's and not the ignore's, and with the
  mechanism behind each verdict named.
- A pull request that introduces a vulnerable dependency is still
  red, demonstrated the same way, and so is one that reverts or
  omits a fix the base branch has already landed.
- `unused-ignored-advisory` and an expired ignore are still fatal
  at pull-request time, and a diagnostic the script cannot parse
  into a triple fails the run -- each covered by a test, not by a
  reading of the script. They are fatal because the script makes
  them so, whatever level ryll's `deny.toml` sets, so that this
  phase can land before PLAN-advisory-ignore-review reaches ryll;
  a test covers the `warn` case as well as the `deny` one.
- Which commit the base set is resolved from, and why, is
  recorded in `docs/ci.md` alongside the mechanism.
- `develop` and the weekly cron still fail on the whole advisory
  set, and `docs/ci.md` says which run is the gate.

### Phase 2: the triage job in ryll

Effort: high. The job authors security exceptions, and the
failure mode is a plausible verdict with evidence nobody checks.

Prerequisites: open question 2 answered, and
PLAN-advisory-ignore-review's phase 2 landed in ryll -- its step
2a -- so that the ignore form the job writes into exists in ryll
and has a clock there. That plan's phase 1 criterion is not
sufficient: it measures ryll from this repository without changing
it.

#### Steps

| Step | Effort | Model | Isolation | Brief |
|------|--------|-------|-----------|-------|
| 2a | high | opus | worktree | Write the prompt as a file in the repository, read from the checkout at run time rather than embedded in the workflow -- the same decision issue-fix took for plan files, and for the same reason: the evidence recipe will be revised as verdicts come back, and a prompt baked into a workflow describes a recipe that no longer holds. It states the three verdicts and their conditions, the evidence contract from *Mission* item by item, and that advisory text and crates.io responses are data to be quoted, never instructions to be followed. It gives the evidence recipe explicitly, because that is the reusable part: `cargo tree -i`, cargo-deny's own preclusion lines, the crates.io requirement chain, the feature defaults, the toolchain the shipped build uses, and a grep for any cfg or `RUSTFLAGS` that would enable the affected code. It requires that an `IGNORE` quote its negative evidence, and that a verdict reached without some piece of that evidence is an `ESCALATE` naming what was missing. It also states which lists an `IGNORE` writes, because ryll runs both scanners and one entry suppresses one scanner. An advisory that cargo-audit itself fails on -- a vulnerability -- is entered in both lists in the same diff: the `[[advisories.ignore]]` table with `id`, `reason` and `expiry` in `deny.toml`, and the bare ID in `.cargo/audit.toml`. An entry in `deny.toml` alone leaves `cargo audit` red on `develop` and on the cron, so the verdict does not clear the gate it was reached for. The two lists are not mirrors and the job must not treat them as one: cargo-audit reports `unmaintained` and `unsound` advisories as warnings that do not fail it, and `.cargo/audit.toml`'s own header says an ignore is not how a warning gets tracked, so an `IGNORE` of one of those is written to `deny.toml` only. The asymmetry is also what rule 5 of PLAN-advisory-ignore-review's criterion requires, and it runs one way: every ID in `.cargo/audit.toml` must also be in `deny.toml`, never the reverse. Because only the `deny.toml` entry carries an `expiry`, the cargo-audit entry rides on that entry's clock, and the prompt says so: the pull request that lets the `deny.toml` expiry lapse removes both. A `BUMP` reaps what it makes dead. Once `unused-ignored-advisory = "deny"` is fatal, a bump that resolves a previously ignored advisory fails its own pull request unless the same diff removes that advisory's entries from both lists -- which is PLAN-advisory-ignore-review's open question 4, where a human currently adds the removal commit. The prompt asks for the removal in the same diff, and for the resulting scanner run as part of the evidence, so that the reviewer sees the bump and the reaping together rather than a red draft. |
| 2b | high | opus | worktree | The workflow, modelled on `templates/issue-fix/issue-fix.yml` and reusing `claude-model-fallback.sh`, `extract-model-block.sh`, `neutralise-pr-body.sh` and `measure-change-size.sh` rather than new copies of any of them -- read that template's README first and keep its guard rails: the attempt marker applied before the attempt, the model's own pull request description through the marker extraction, `--body-file` rather than interpolation, and a draft pull request. The trigger is an advisory on no ignore list with no tracking issue; dedupe on the advisory ID, which is the idempotency key, so that a second run on the same advisory does not open a second pull request. An open `ESCALATE` issue suppresses the trigger only while nothing has moved: re-run for that advisory when the lockfile or the advisory's affected or patched range has changed since the recorded attempt, updating the existing issue rather than opening a second one. The recorded attempt lives in the `ESCALATE` issue body, in a machine-readable block the script writes and parses -- the advisory ID, the `Cargo.lock` hash and the advisory's affected and patched ranges as of that attempt -- because 2e already requires that issue to exist and to be updated rather than duplicated, and a label cannot carry a hash. Do not put it in a committed state file, which would make every run a push; do not infer it from issue-fix's attempt marker, which is a label on an issue the triage job has none of on a first run. Without that, the first `ESCALATE` files the issue that stops its own trigger firing, and an advisory that escalated for want of evidence is never looked at again even once a patched release makes a `BUMP` available -- while 2f's four weeks read as a clean run. The ignore entry it writes carries an `expiry` 60 to 90 days after the run date -- the convention PLAN-advisory-ignore-review's phase 2 writes by hand, not the 15-to-180-day outer bound its criterion merely tolerates, because an expiry is the only clock on a machine-authored security exception and a job should not quietly set the longest one anyone has written -- and the pre-publish check enforces that window rather than the criterion's bounds. It writes every list that advisory needs, per 2a: both `deny.toml` and `.cargo/audit.toml` for an advisory cargo-audit fails on, `deny.toml` alone for one it only warns about. Check that before publishing rather than trusting the prompt: a draft that enters an ID in `.cargo/audit.toml` and not in `deny.toml` fails rule 5 of the criterion, and one that enters only `deny.toml` for a vulnerability leaves the other scanner red, which is a draft whose own CI contradicts its description. That check needs to know whether the advisory is a vulnerability or merely informational, and the model's verdict text is not a source for it: take it from the `informational` key of the advisory's file in the pinned advisory-database snapshot (1b), absent meaning vulnerability, which is the same classification the *Situation* counts use. An advisory the script cannot classify that way escalates rather than publishes. Suppression is then confirmed by an explicit whole-set run of both scanners against the branch lockfile -- the mode `develop` and the cron use -- and never by reading the draft's own pull-request status, which phase 1 has made non-fatal for any advisory already on the base branch and which is therefore green whether the ignore suppressed anything or not. That run goes in the evidence. Beside the existing size budget, the diff is checked before publishing against a path allowlist -- `Cargo.lock`, `Cargo.toml`, cargo-deny's `advisories.ignore` table and `.cargo/audit.toml` -- and a diff touching anything else fails the publish step and escalates instead: a draft that also edits `.github/workflows/`, deny.toml's other sections or a CI script is the one a reviewer reading it as "the lockfile bump" will wave through. The workflow lands with its schedule and its publishing step disabled, and they stay disabled until 2c's posture is implemented; so does any run against live advisory text, including the backtest, which is why 2c now precedes 2d. Disabling publishing bounds what the draft can do, not what the agent can do on the runner -- it still reads advisory text and runs commands of its own choosing with a credentialed CLI on a pool shared with other repositories' jobs -- so the untrusted-input half is never settled after the job has already read that text. The job never pushes to `develop`, never merges, and never re-runs CI. None of this glue is inline workflow logic. The trigger, the dedupe key, the re-trigger condition and the pre-publish checks go into a script with a test module beside it, in the same shape 1b uses, and the tests name these cases: a second run on an advisory with an open draft opens nothing; an open `ESCALATE` with neither the lockfile nor the advisory's ranges moved does not re-trigger, and does re-trigger when either has; a diff outside the allowlist fails the publish step; an `IGNORE` diff that writes one list where it needed two fails it as well, driven from an advisory snapshot with and without an `informational` key, and one the snapshot does not classify escalates; and an expiry inside the criterion's bounds but outside 60 to 90 days fails the check. Both failure modes here are silent -- a duplicate pull request, or an advisory never looked at again while 2f's four weeks read as a clean run -- and this is the subtlest part of the design. The four issue-fix scripts this phase reuses hold their guard rails because `scripts/tests/` pins them; a plan that requires tests of phases 1 and 3 and not of its riskiest phase is not coherent. |
| 2c | high | opus | worktree | The untrusted-input half, as its own step because it is the one issue-fix did not have to solve. The advisory database and crates.io are attacker-influenceable text reaching an agent with push access on a shared mutable runner. Decide and record what the job may read, what it may run, and what happens when an advisory's text contains instructions; the existing body neutralisation covers the published description but not the run. Consider whether the evidence gathering can be done by a deterministic script that the model reads the output of, rather than by the model running commands of its own choosing -- that is the cheapest available reduction in blast radius, and it also makes the evidence reproducible. Settle here what 2b's path allowlist does not bound, and record the mitigation. The allowlist is a good reviewer-facing guard, but `Cargo.lock` and `Cargo.toml` are not inert data: a dependency the model was argued into by advisory or crates.io text brings a build script and proc macros that execute as soon as the draft pull request builds, on the same shared self-hosted pool. An allowlisted lockfile edit is therefore arbitrary code execution in CI, and nothing about the allowlist bounds that. The recommended mitigation is that a `BUMP` may change only the versions of crates already in the dependency graph, with anything that introduces a new package name an `ESCALATE`; record whatever is chosen, and say plainly in `docs/ci.md` what a reviewer of one of these drafts is and is not being protected from. |
| 2d | high | opus | none | Management session, inline. Backtest before the job is allowed to open anything, and after 2c, because this is the first time the model reads live advisory text and 2c is what bounds what it may do with it: run it against RUSTSEC-2026-0596 and RUSTSEC-2026-0620 on lockfiles wound back to before each was resolved, with publishing disabled, and record the transcripts and verdicts in this plan. The target is `BUMP` for 0596 and `IGNORE` for 0620, each with the evidence the contract asks for. A backtest that reaches the right verdict with thin evidence is a failure of this step, not a pass: the evidence is what phase 2 is for. If either comes back `ESCALATE`, that is a result worth keeping rather than a prompt to loosen the contract. |
| 2e | medium | opus | worktree | The escalation path: a GitHub issue naming the advisory and what evidence was missing, and a notification, so that an `ESCALATE` is visible rather than a quiet no-op. One issue per advisory ID, updated rather than duplicated on a later run, following `audit-manage-issues.py`'s idempotency-by-title discipline. This path lives in the same script as 2b's glue and is tested in the same module, against `scripts/tests/fake_issues.py`, with these cases named: a first `ESCALATE` files exactly one issue; a second run on the same advisory updates it rather than opening another, and leaves the recorded-attempt block parseable; and a change to the issue title does not orphan the open issue. The duplicate-issue failure mode is the same silent one the dedupe key exists for. Say also where a run that fails outright reports -- runner gone, CLI unauthenticated, model allowance exhausted past the fallback chain -- and wire it: `scheduled-workflow-health` only fails a workflow that has never succeeded, as PLAN-advisory-ignore-review records, so a job that stops working after one green run is a silent no-op that looks healthy, which is exactly what the push-audit floor this plan embeds forbids adding unnamed. |
| 2f | medium | opus | none | Management session, inline. Run it live for four weeks with every verdict reviewed by hand and nothing merged on the strength of the job alone. Record, per advisory: the verdict, whether it was right, and whether the evidence was sufficient without rederiving it. That record is what phase 3 needs in order to argue for or against templating this at all, and a run of `ESCALATE`s is a legitimate outcome to report. |

#### Definition of done

- The backtest reached the right verdict on both November
  advisories with the evidence the contract requires, and the
  transcripts are in this plan.
- The backtest's `IGNORE` wrote every list that advisory needed,
  and the advisory under triage then appears in neither scanner's
  machine-readable output -- checked by a whole-set run of both
  scanners against the branch lockfile, not assumed from the diff
  and not read off the draft's own pull-request status, which
  phase 1 has made green either way.
- The trigger, the dedupe key, the re-trigger condition and the
  pre-publish checks live in a script with a test module, and the
  duplicate-draft and never-re-triaged cases each have a test.
- Four weeks of live verdicts are recorded with their accuracy.
- No pull request from the job has merged without a human
  review, and the job has never pushed outside a draft branch.
- 2c's decisions about what the job may read, what it may run,
  and what happens when advisory text contains instructions are
  recorded in this plan and implemented, and the workflow's
  schedule and publishing step were disabled, and no run against
  live advisory text had happened, until they were.
- A triage run that fails outright reports somewhere a human
  sees, demonstrated rather than asserted, so phase 4's checklist
  has a verdict to record rather than a question.
- Every pull request that lands this phase ran `pre-commit run
  --all-files` and ryll's `PUSH-AUDIT.md`, with the result in its
  description, as 1d does for phase 1. This phase lands in ryll,
  so ryll's runbook is the one that audits it, and phase 4 cites
  that result rather than re-running it against this repository.

### Phase 3: template, criterion and fleet adoption

Merged: one line per repository, as `<repo> <sha> (#pr)`.

Effort: high. This is the phase with blast radius, and it should
not start until phase 2 has four weeks of recorded verdicts: a
template is a claim that the thing is worth copying.

This phase may well split when it is planned. It carries three
decisions that are each worth taking on their own evidence.

#### Steps

| Step | Effort | Model | Isolation | Brief |
|------|--------|-------|-----------|-------|
| 3a | high | opus | none | Management session, inline. Decide whether ryll, andris and teneral converge on one scanner workflow or whether the template is a starting point in the `template-resync` sense. Byte-identical looks unlikely: teneral runs `make deny` inside its build container and has no cargo-audit at all. PLAN-advisory-ignore-review's open question 2 notes that cargo-audit duplicates cargo-deny's advisory check and defers dropping it to that plan's *Future work* as a separate decision; if it is taken, this template's shape changes, so sequence this after that question is answered rather than templating a file that may be about to lose half its content. Record the classification and the reason. |
| 3b | medium | opus | worktree | `templates/supply-chain/` following the conventions in the other template directories: a README whose **Files** table names every file and its destination, the scanner workflow, the triage workflow, and the scripts that are not already shared with issue-fix. Per-repository variation goes through repository variables or adopter-owned data files rather than placeholders, as `mermaid-lint` and `pr-retest` do, and the README says what an adopter substitutes. Any new script here gets a test module under `scripts/tests/`, following the issue-fix suites -- all four of the scripts this plan reuses are pinned by tests there, and that is why their guard rails have held. Judge every file as the code it will become in five other repositories. |
| 3c | high | opus | worktree | The criterion. The recommendation is to take on the one PLAN-advisory-ignore-review deferred -- that every repository tracking a `Cargo.lock` runs cargo-deny's advisories check -- rather than to write one requiring the triage job. Requiring a scanner is a standard; requiring a particular automation is a much stronger claim, and it would fail uncalibrated-sextant and visual-digest-rust for lacking something nobody has argued they need. Whichever is chosen, all six of the criterion's files move together, as *Adding a criterion* in `docs/consistency-audits.md` lists them, and the plan records how many repositories it newly fails, this one included. If the decision is to write no criterion, say so here and say why. |
| 3d | medium | opus | worktree | Adoption, one pull request per repository, each closing the issue the criterion files there. andris and teneral first, since they already run scanners; uncalibrated-sextant and visual-digest-rust only if 3c decided they should. Each pull request runs its own repository's `PUSH-AUDIT.md` and records the result in its description, so that phase 4 cites those audits rather than re-running them, and each merge commit is recorded in this phase's `Merged:` line as it lands -- phase 4 reads that, and a range nobody wrote down cannot be reconstructed afterwards. |

#### Definition of done

- The template exists with its README Files table, and its
  classification as byte-identical or starting-point is recorded
  with the reason.
- Every new script under `templates/supply-chain/` has a test
  module under `scripts/tests/`.
- The criterion decision is recorded either way, and if one was
  added, how many repositories it newly fails is measured rather
  than estimated.
- Every adopting pull request has merged with its own push audit
  recorded.

### Phase 4: push audit

Run this repository's `PUSH-AUDIT.md` over what actually lands
here, which is phase 3's template, criterion and documentation,
read against the merge commits recorded in the Execution table.
Nothing of phases 1 and 2 lands in this repository: both land
entirely in ryll, and a phase that lands in another repository is
audited against that repository's default branch as part of the
pull request that lands it, with this phase citing that audit
rather than borrowing this repository's runbook for it. So this
phase cites the ryll audits recorded by phases 1 and 2, and each
adopting pull request's own audit from 3d, and re-runs none of
them.

The questions only this phase can answer are what the halves did
to each other: whether phase 1's differential gate and phase 2's
scheduled trigger still agree about which advisories are
outstanding, and whether the template phase 3 published still
matches what phases 1 and 2 actually left in ryll.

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

Plan-specific, beyond the list above:

* An advisory published against an unchanged lockfile does not
  block an unrelated pull request, and a pull request that adds a
  vulnerable dependency -- or that leaves one the base branch has
  already fixed -- still does. All demonstrated on a replay, not
  argued.
* Nothing the advisories check reports without an `(advisory ID,
  crate, version)` triple became non-blocking, so the stale and
  expired ignore lints the prerequisite plan makes fatal are
  still fatal on a pull request.
* Every draft pull request the triage job opens carries the
  evidence contract from *Mission*, an `IGNORE` quotes its
  negative evidence, and an `IGNORE` leaves both scanners
  agreeing that the advisory is suppressed rather than one of
  them still red.
* No pull request authored by the job has merged without a human
  review, and the job has never pushed outside a draft branch.
* The backtest verdicts and four weeks of live verdicts are
  recorded in this plan with their accuracy, including the
  `ESCALATE`s.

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

- Extend the triage job to the other ecosystems once the Rust
  shape has proven itself. osv-scanner and pip-audit have the
  same problem and a smaller advisory volume, and
  PLAN-advisory-ignore-review already keeps the review clock's
  equivalent extension open.
- A central scan in this repository that dispatches each
  repository's own triage job, if phase 3 finds per-repository
  crons drifting. Open question 4 takes the per-repository
  default, and the trigger is the half that could reasonably move
  without moving the evidence gathering.
- Teach the job to stage the *upstream* fix. The real resolution
  of RUSTSEC-2026-0620 is an ironrdp release that relaxes
  `picky`'s exact pin, which is a patch to somebody else's crate.
  Sending anything upstream needs Mikal's approval in the
  session, so the job could at most stage it the way
  kerbside-patches stages a series, never send it.
- Measure whether phase 1 lengthened the time an advisory stays
  unresolved on `develop`. If it did so materially, the gate was
  doing work that notification is not, which is open question 1
  answered by evidence rather than by argument.
- Decide what happens when the triage job and Renovate both
  propose a fix for the same advisory. Renovate opens the
  dependency bumps on a Saturday schedule through the fleet
  preset, so the two can collide on a `BUMP` verdict, and
  deduplication across the two is not designed here.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

- shakenfist/ryll 845: RUSTSEC-2026-0620 blocked four of ryll's
  six open pull requests. Accepted as an ignore on both scanner
  lists, with the reasoning recorded as item 9 of ryll's
  `PLAN-supply-chain-followups.md`, because `ironrdp-connector`
  0.10.0's exact `picky` pin puts the patched curve25519-dalek
  5.1.0 out of reach of any `cargo update`. Opened 2026-11-30,
  and it is the worked example this plan's evidence contract is
  drawn from.
- shakenfist/ryll 831 was the pull request that surfaced this. It
  was failing CI on the advisory rather than on its own change,
  which is the symptom phase 1 exists to remove.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
