# Bot bypass identity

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

[#211](https://github.com/shakenfist/development/issues/211) asks
for `DEPENDENCIES_TOKEN` to be replaced, because
`PLAN-workflow-ref-trust.md`'s step 2a would make `shakenfist-bot`
a bypass actor on `shakenfist/actions` main. It frames the problem
as one that step would create. Read through the GitHub API on
2026-10-07, it already exists in six repositories, and is wider
than the issue says in four ways. Everything below was re-read
on 2026-10-14 (Australian Eastern Daylight Time, UTC+11, which is
the evening of 2026-10-13 in UTC), before the plan went to review,
and the figures are from that day. The rulesets, the bypass team's
membership and the bot's role were read again later on 2026-10-14,
while the review was being answered, and had not changed. The
rulesets, the team, the bot's role and permissions, the secrets
each repository holds and the bypass history were read again on
2026-10-29, when phase 1 was planned; the tables below carry that
reading, and phase 1's survey records what had changed.

**The bypass is already in place.** Seven default-branch rulesets
require a pull request, status checks and the merge queue, and
every one of them names the same bypass actor, the team
`sf-can-skip-merge-queue` (id 11722172), with `bypass_mode:
always`. The 2026-10-14 reading found six: andris, whose ruleset
dates from 2026-10-08, was missed then and first read on 2026-10-29
(its bot permission checked 2026-10-30), and hunkydory's merge
queue arrived between the readings.

| Repository | Rules on the default branch | Bypass |
|------------|-----------------------------|--------|
| shakenfist | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |
| kerbside | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |
| ryll | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |
| instar | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |
| hunkydory | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |
| client-python-k3s | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |
| andris | pull request, status checks, merge queue | `sf-can-skip-merge-queue` |

The team has three members: `mikalstill`, `shakenfist-bot` and
`sfconductor`. A ruleset bypass belongs to an identity, not to a
token, so **every credential that authenticates as
`shakenfist-bot` can push straight to those seven default branches**,
skipping review, required checks and the merge queue.

**The bot is also an organisation owner** (as the plan found it;
phase 1 step 1b demoted it on 2026-10-30, since when it is a member
and, through `sf-security-managers`, an organisation security
manager; the rest of this paragraph is the state before that).
`orgs/shakenfist/memberships/shakenfist-bot` reported `role: admin`,
and `repos/shakenfist/<r>/collaborators/shakenfist-bot/permission`
reports `admin` in all eleven of shakenfist, kerbside, ryll,
instar, hunkydory, client-python-k3s, actions, development, sfui,
kerbside-client and andris. (`sfconductor` is an ordinary member.) No ruleset
names `OrganizationAdmin` or the admin repository role as a bypass
actor today, so ownership does not bypass anything by itself. But a
repository admin can rewrite the ruleset, and can widen an
environment's deployment branch policy. So a bot credential with
enough scope can add a bypass back, delete the ruleset, or open the
environment this plan puts the App's key in, whatever team the bot
is in. Taking the bot out of the team is necessary and
not sufficient (open question 5).

**More than one credential is the bot.** `DEPENDENCIES_TOKEN` is
not the only one. `RENOVATE_TOKEN` is a separate secret, but every
Renovate pull request in shakenfist, kerbside and ryll (the last
14 in each) is authored by `shakenfist-bot`, so it is the
bot's credential too. Live workflows on default branches that put
one of the two in scope:

| Secret | Workflows | Triggers |
|--------|-----------|----------|
| `RENOVATE_TOKEN` | `renovate.yml` in 21 repositories (17 on 2026-10-14), including all seven above | `schedule`, `workflow_dispatch` |
| `DEPENDENCIES_TOKEN` | `prune-reviews.yml` in andris, hunkydory, kerbside, ryll (in actions, development, kerbside-client and sfui it resolves to nothing, so the push uses `github.token`) | `push`, `schedule`, `workflow_dispatch` |
| `DEPENDENCIES_TOKEN` | `pin-indirect-dependencies.yml` in shakenfist, kerbside | `pull_request`, `schedule`, `workflow_dispatch` |
| `DEPENDENCIES_TOKEN` | `code-formatting.yml` in shakenfist, client-python | `pull_request`, `schedule`, `workflow_dispatch` |
| `DEPENDENCIES_TOKEN` | `functional-tests.yml` (claude-code delinter job) in shakenfist | `pull_request`, `merge_group` |
| `DEPENDENCIES_TOKEN` | `sync-external-docs.yml` in shakenfist | `schedule`, `workflow_dispatch` |

None runs on `pull_request_target`, `issue_comment` or
`workflow_run`, so nobody outside the organisation can fire one.
The exposure is to whoever and whatever can run code beside the
secret. That includes every Renovate run, which executes
`renovatebot/github-action` (referenced by tag, not sha, until
`PLAN-workflow-ref-trust.md` phase 3) and whatever package-manager
code a lockfile update runs. It also includes the pull-request jobs
above, which the templates already say are guarded against forks
and against accident, but not against a writer
(`templates/pin-indirect-dependencies/pin-indirect-dependencies.yml:58-65`).

**Where the secrets live is not visible to this repository.**
`actions` has no repository secrets at all, and its
`prune-reviews` commits are authored by `shakenfist-bot`, but that
is `ci-prune-reviews.sh` setting `git config user.name`, not the
token: its ruleset rule suites show those pushes made by
`github-actions[bot]`, as are sfui's and kerbside-client's, while
ryll's are made by `shakenfist-bot` (checked 2026-10-29). Checked
with `repos/<r>/actions/secrets` and
`repos/<r>/actions/organization-secrets` the same day:
`DEPENDENCIES_TOKEN` is a repository secret in shakenfist,
client-python, hunkydory, kerbside and ryll, and absent from
actions, development, kerbside-client and sfui. andris lacked it
until 2026-10-29 18:39 UTC, so its `prune-reviews` pushes, made by
`github-actions[bot]`, were rejected by its ruleset (six times that
month); since it was added they land as `shakenfist-bot`. The only
organisation secrets those ten can see are `RENOVATE_TOKEN`, and
`GITLAB_TESTDATA_TOKEN` in shakenfist. Their visibility beyond that
needs `admin:org` to read.

**Only one job needs the bypass.** The ruleset rule-suite history
for the month to 2026-10-29 shows what the bypass is actually used
for (the month to 2026-10-14 told the same story with smaller
numbers):

| Repository | `shakenfist-bot` | `sfconductor` | `mikalstill` |
|------------|------------------|---------------|--------------|
| shakenfist | 0 | 52 | 5 |
| kerbside | 37 | 7 | 3 |
| ryll | 76 | 1 | 6 |
| hunkydory | 28 | 0 | 5 |
| instar | 0 | 1 | 2 |
| client-python-k3s | 0 | 2 | 3 |
| andris | 0 | 0 | 5 |

Every `shakenfist-bot` bypass is a `prune-reviews` push of review
marks to `develop`: each one's commit subject is "Prune stale
review marks." or, since `PLAN-review-import.md` added the import
step, "Prune and import review marks.". The bot's other writers do
not need one:
Renovate, `pin-indirect-dependencies`, `code-formatting`, the
delinter and `sync-external-docs` (through
`actions/tools/ci_sync_docs.sh:59-65`) all push a branch and open a
pull request. No workflow in the fleet merges a pull request as the
bot. `sfconductor`'s bypasses are pull request merges that skip the
queue (for example shakenfist#4467, a Renovate bump); it is a
separate identity, outside this plan except as open question 3.

**Nothing in the fleet mints a GitHub App token today.** There is
no `actions/create-github-app-token` reference in any workflow or
template.

**How `prune-reviews` uses the token today.** The template and this
repository's deployed copy are byte-identical, and all eight live
copies still name `DEPENDENCIES_TOKEN`. Its one job,
`prune-and-import`, runs on `[self-hosted, static]` and has no
`actions/checkout`. Since #254 its first step, `Fetch the prune
script`, has no token. It clones the default branch into
`RUNNER_TEMP`, ignoring the runner's git configuration. The second
step, `Prune and import review marks`, runs
`prune-script/tools/ci-prune-reviews.sh` from that clone, and hands
the push credential to it as the `PUSH_TOKEN` environment variable
(`secrets.DEPENDENCIES_TOKEN || github.token`). The script gives it
to its one `git push`. `scripts/tests/test_ci_prune_reviews.py`
holds the workflow to that shape (see step 2a). The template
README's "Runner isolation" section says why: the static runners
are long-lived, share one home directory across jobs and
repositories, and run pull-request code. The commit's author and committer are
set by the script (`git config user.name 'shakenfist-bot'`), not by
the credential, so the commit metadata does not say which identity
pushed it; the rule-suite history's `actor_name` does.

## Mission and problem statement

Make the identity that can bypass a default-branch ruleset one that
only reviewed default-branch code can use, and take that power away
from every credential the bot carries elsewhere. Concretely:

1. A GitHub App, with `contents: write` and nothing else, becomes
   the only automation bypass actor on the rulesets whose
   repositories run `prune-reviews`, and on
   `actions` when `PLAN-workflow-ref-trust.md` step 2a adds one.
2. Its private key is an **environment** secret, in an environment
   whose deployment branch policy admits only the default branch.
   A job on any other ref, including a pull request that edits the
   workflow, cannot read it. That is the property a repository or
   organisation secret cannot have. The branch policy decides which
   job is given the key, not what else has run on the machine that
   job runs on, so the job also moves off the shared static runners
   (open question 6).
3. `prune-reviews` mints a short-lived installation token from it,
   and the template, its README and every adopted copy change to
   match.
4. `shakenfist-bot` leaves `sf-can-skip-merge-queue`, and stops
   being an organisation owner (open question 5). Its PATs keep
   working for what they actually do, pushing branches and opening
   pull requests that retrigger CI. They can no longer reach a
   protected branch directly, rewrite the ruleset that protects it,
   or widen the environment that holds the App's key.

This closes #211 and lets `PLAN-workflow-ref-trust.md` step 2a name
the App as its bypass actor rather than a team of one.

Out of scope:

- Replacing `DEPENDENCIES_TOKEN` and `RENOVATE_TOKEN` with
  fine-grained or App tokens. Once neither can bypass, what they can
  do is push branches and open pull requests, which still need
  review and CI to land. Narrowing them is worth doing and is listed
  in Future work.
- `sfconductor` and `mikalstill` as bypass actors (open question
  3).
- Moving `prune-reviews` to open pull requests instead of pushing.
  `PLAN-review-import.md` keeps the push, and this plan does too.
- Pinning `renovatebot/github-action` to a sha.
  `PLAN-workflow-ref-trust.md` phase 3 owns pinning. The one
  exception is the new `actions/create-github-app-token` reference.
  It handles the bypass identity's private key, so step 2a pins it
  to a sha with a `# vX.Y.Z` comment, in the form that criterion
  will accept, rather than waiting for phase 3.

## Open questions

1. **One App for the fleet, or one per repository?** One App
   installed on selected repositories, with the key duplicated into
   each repository's environment, is one thing to rotate and one
   bypass actor id for every ruleset and for the
   `moving-ref-source-protection` criterion to compare against. Per
   repository Apps contain a leaked key to one repository but
   multiply everything else by seven. *Default:* one App, installed
   only on the repositories whose `prune-reviews` must bypass a
   ruleset: today andris, hunkydory, kerbside and ryll, since
   shakenfist, instar and client-python-k3s carry no
   `prune-reviews`, plus `actions` once step 2a lands and any of
   the three that adopts
   review tracking later. It is
   named for what it does rather than for the bot, for example
   `shakenfist-review-marks`.
2. **What do repositories without a pull-request ruleset use?**
   development, sfui and kerbside-client push review marks today with
   `DEPENDENCIES_TOKEN || github.token`, and `actions` does until
   step 2a; in the month to 2026-10-29 all four in fact pushed with
   `github.token` (phase 1, survey item 2). A repository with no ruleset to bypass gains nothing from
   the App, and `github.token` with `contents: write` already pushes
   there. *Default:* they move to `github.token`, which needs no
   secret. They still get an empty `review-marks` environment with
   the default-branch policy (open question 4). The template mints the App token only
   when the environment's secret is present, and `PUSH_TOKEN` falls
   back to `github.token` otherwise, so one file still serves both
   kinds (as the `DEPENDENCIES_TOKEN` bullet in
   `templates/review-tracking/README.md` promises today). Note that
   `github.token` pushes do not start workflows, where PAT pushes
   did (an App installation token's pushes do): confirm nothing in
   those four repositories depended on the retrigger. The token
   comment above the job's `permissions:` block says the retrigger
   finds nothing to do, so this should be a no-op.
3. **What about `sfconductor`?** It is a user account in the same
   team, with more bypasses than the bot, and this repository does
   not know where its credential lives. *Default:* out of scope.
   Phase 1 records what it is and where its token is held, and files
   an issue if the same reasoning applies, rather than changing its
   access here.
4. **Does a missing environment fail closed?** GitHub creates an
   environment on first reference if it does not exist, with no
   branch policy. A repository adopted later, whose operator forgot
   to create the environment first, would run the job in a new,
   unprotected environment holding no secret, mint nothing, and fall
   back to `github.token`, whose push the ruleset then refuses.
   *Default:* that is failing closed, and acceptable. But an empty,
   unprotected environment is a trap for whoever later adds the key
   to it. So every repository that runs `prune-reviews` gets a
   `review-marks` environment with the default-branch policy before
   its first run of the new template, whether or not it will hold
   the key (steps 1b and 2b). Then "the environment exists" implies
   "it admits only the default branch" everywhere. The adoption skill
   and the template README say so. They also say the key is only
   ever an environment secret, never a repository or organisation
   secret: `secrets.REVIEW_MARKS_APP_KEY` resolves at all three
   levels, and the mint-when-present guard would work just as
   quietly with a key that any branch can read. Step 3c reports
   both an environment without the policy and the key held at
   repository level.

   **The default-branch policy**, wherever this plan uses the
   phrase, means exactly this, and nothing looser.
   `repos/{org}/{repo}/environments/review-marks` has
   `deployment_branch_policy` equal to
   `{"protected_branches": false, "custom_branch_policies": true}`.
   `.../deployment-branch-policies` holds exactly one entry, with
   `type: branch` and `name` equal to the default branch, containing
   no glob characters. "Admits the default branch" is not the test.
   A `protected_branches: true` policy admits any protected branch,
   a branch name is a glob, and a policy can be `type: tag`, so a
   set such as {`develop`, tag `*`} admits the default branch and
   also lets any writer push a tag at a commit with an edited
   workflow and read the key.
5. **Does `shakenfist-bot` stay an organisation owner?** It is one
   today (Situation), which makes it an admin of every repository,
   able to edit any ruleset and any environment's deployment branch
   policy. The second matters as much as the first. A bot credential
   that widens the `review-marks` policy lets a branch workflow read
   the App's key, which mints bypass tokens for every repository the
   App is installed on. `DEPENDENCIES_TOKEN` is reachable from
   pull-request jobs and Renovate runs. None of its known jobs needs that:
   Renovate, `pin-indirect-dependencies`, `code-formatting`, the
   delinter, `sync-external-docs` and, after phase 2, nothing that
   pushes to a protected branch only need to push branches and open
   pull requests. `AUDIT_TOKEN` is the bot's too (it authors the
   audit's issues; phase 1, survey item 3); it only files issues,
   since `update-docs` pushes the compliance page with the job's
   own `GITHUB_TOKEN` (`docs/consistency-audits.md`). Reading
   `bypass_actors` may need a caller that can edit the ruleset, and
   reading `security_and_analysis` does need admin access
   (`docs/consistency-audits.md`); both are `AUDIT_READ_TOKEN`'s,
   whose account phase 1 measures, and the second is what the
   demotion broke until the bot became a security manager.
   *Default:* demote it to an organisation member with write, not
   admin, on the repositories its credentials push to. Step 1a
   records whose account each of `DEPENDENCIES_TOKEN`,
   `RENOVATE_TOKEN` and `AUDIT_TOKEN` is, and its scopes. If any of
   them is the bot's and needs admin, the demotion waits until that
   credential moves to an identity of its own. That wait is a hard
   gate, not something to record and move past. Step 1b demotes the
   bot before it adds the key anywhere. No repository's environment
   is given the key while any automation identity is an admin there,
   because Mission item 2 would be false in that repository from the
   moment the key arrived.
6. **Which runner holds the key?** `prune-and-import` runs on the
   static pool, which runs pull-request code from every repository
   and shares one home directory across jobs (template README,
   "Runner isolation"). The environment's branch policy decides which
   ref's job is given the key. It does not decide what else has run
   on the machine: a process an earlier pull-request job left behind
   can read the key from the token step's environment, or the minted
   token from the script's. The PAT has the same exposure today, so
   this is not a new hole, but Mission item 2's claim is stronger
   than a static runner delivers. *Default:* move `prune-and-import`
   to the fleet's ephemeral vm runners, as `pin-indirect-dependencies`
   uses (`[self-hosted, vm, debian-13, m]`), in the one template.
   Step 1a confirms those labels serve all eight repositories that
   run `prune-reviews`. If they do not, or the boot time makes the
   job impractical on every push, keep `static` and say so instead,
   in Mission, the template comment and the criterion spec's
   reviewer-confirmed half: anyone who can run a pull-request job on
   the static pool can reach the key.

## Execution

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Operator inventory and App creation | Complete | 2a24d00 (#348) |
| 2. `prune-reviews` mints an App token | Complete | 9f080cd (#354), b3ff906 (#356), 55f554e (#357), 9d1301b (#368) |
| 3. Move the bypass and enforce it | Complete | e460a2b (#377), 38f15f1 (#380) |
| 4. Push audit | Complete | b6c315a (#385) |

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

### Phase 1: operator inventory and App creation

Planning effort: medium. Review effort: high, because it changes
organisation settings that no test in this repository covers.
Planned on 2026-10-29 against `d2044c3`, on the branch
`bot-bypass-identity-phase-01-app-creation`.

This phase is done by the management session with the operator.
It needs `admin:org`, which neither the audit token nor a sub-agent
has (the operator's `gh` token carried `gist`, `read:org`, `repo`
and `workflow` on the day of planning), and nothing in it lands as
code here except what it records in this section. The phase's pull
request is therefore this section: the plan, and then the record
under *Record* below, filled in as each step is done.

#### Scope

In: the credential inventory, settling open questions 3, 5 and 6
from it; demoting `shakenfist-bot`; creating the App, the eight
`review-marks` environments, the four key secrets and the one
client-id variable; adding the App as a bypass actor beside the
team on the four rulesets whose `prune-reviews` must bypass them;
reopening #211.

Out: any change to a workflow, a template or a check (phases 2 and
3); removing the bot from the team (step 3a); anything about
`sfconductor` beyond recording what it is; narrowing the
`shakenfist-k3s-ci-arc` App (survey item 5, Future work).

#### What the survey found

Read through the GitHub API on 2026-10-29 (Australian Eastern
Daylight Time) with the operator's token, and against the tree at
`d2044c3`. Everything Situation says about the team, the bot's role
and its ten repository permissions is unchanged. Seven things are
not as the plan assumed.

1. **andris is an eighth adopter and a seventh ruleset, and its
   review marks are not landing.** `shakenfist/andris` was created
   on 2026-10-08, the day after Situation was first read, and its
   ruleset at 17:15 AEDT that day, so the 2026-10-14 re-read missed
   it and there were already seven then. It carries a
   `prune-reviews.yml` byte-identical to the template, a `Develop
   branch` ruleset (id 24700229) requiring a pull request, the merge
   queue and status checks with the same team bypass, no repository
   secrets, and no `review-marks` environment. Its last two
   `prune-reviews` runs on `develop`, on 2026-10-28 (runs
   40650167261 and 40748674829), failed: the push, as
   `github-actions[bot]`, was refused with "Changes must be made
   through a pull request" (rule suites 4764862516 and 4777473307).
   `templates/review-tracking/README.md:198` already lists it with
   `DEPENDENCIES_TOKEN`, but no secret of that name reaches it. The
   plan's seven repositories are eight, its three key holders are
   four, and andris is the natural first rollout in phase 2 because
   nothing there can regress. *Overtaken the same day:* #343 records
   that andris was given `DEPENDENCIES_TOKEN` as a repository secret
   at 2026-10-29 18:39 UTC, after which its pushes land as the bot,
   so andris now works the way hunkydory, kerbside and ryll do and
   the four key holders stand on the same footing.
2. **`DEPENDENCIES_TOKEN` no longer reaches the repositories without
   a pull-request ruleset.** Situation inferred an organisation
   secret from `actions` pushing as the bot 44 times in a quarter.
   In the month to 2026-10-29, every `prune-reviews` push to the
   default branch of actions (40), development (37), sfui (4) and
   kerbside-client (2) was by `github-actions[bot]`, which is
   `github.token`, and andris's two failed the same way. Only
   hunkydory (28), kerbside (37) and ryll (76) pushed as
   `shakenfist-bot`, and each of those holds `DEPENDENCIES_TOKEN` as
   a repository secret (so do shakenfist and client-python). So the
   organisation secret has gone, or its visibility has narrowed,
   since 2026-10-07; step 1a records which. Open question 2's
   default is already the live state in four repositories, and the
   retrigger question it raises is answered: those four have run on
   `github.token` for at least a month without anybody noticing.
3. **`AUDIT_TOKEN` is the bot's, and cannot be probed from a
   branch.** The audit's issues are authored by `shakenfist-bot`
   (#247, filed by `manage-issues`), so `AUDIT_TOKEN` is a bot
   credential. It is an environment secret of `audit-write` on this
   repository, whose deployment branch policy is exactly open
   question 4's default-branch policy for `main` (one policy, id
   64166004, `type: branch`, `name: main`). A throwaway workflow on a
   branch cannot read it, so the old 1a brief's "all three secrets
   are in scope here" was wrong for that one. `AUDIT_READ_TOKEN`, a
   repository secret here and a fine-grained read-only token
   (`docs/consistency-audits.md:107-120`), is the identity every
   audit leg reads with, and is what step 3c's `bypass_actors`
   question is really about; whose account minted it is recorded
   nowhere, and the probe settles it. `AUDIT_TOKEN` is documented
   on the same page as a fine-grained token with the organisation
   as resource owner, all repositories, and Issues read and write
   only; `update-docs` uses it to look up issues and pushes the
   page with the job's own `GITHUB_TOKEN`. *Corrected after
   review (2026-10-31):* this item first said neither audit job
   needs admin. The same page says `AUDIT_READ_TOKEN` needs
   Administration read for `security_and_analysis` and that a
   fine-grained token's reach follows its account's access, so the
   audit's dependence on the bot's owner role was knowable before
   the demotion; item 4 and decision 3 missed it, and the soak
   found it (execution notes, 06:30).
4. **The organisation's base permission is `write`.**
   `orgs/shakenfist` reports `default_repository_permission: write`,
   so an ordinary member can push branches, open pull requests and
   file issues in every repository. Demoting the bot from owner to
   member costs none of its credentials anything they are known to
   do, and no per-repository grant is needed. (*Wrong for
   `AUDIT_READ_TOKEN`*, see item 3.) The organisation has
   two owners, `mikalstill` and `shakenfist-bot`; `sfconductor` is a
   member; the two teams then, `sf-can-skip-merge-queue` and
   `sf-team`, have the same three members, and neither grants a
   repository permission (`sf-can-skip-merge-queue` has no
   repositories). A third, `sf-security-managers`, was added on
   2026-10-30 (execution notes, 06:30).
5. **A GitHub App with `administration: write` has been installed
   since the plan was written.** `orgs/shakenfist/installations`
   lists one installation: `shakenfist-k3s-ci-arc` (app id 5336982,
   installation 171876156, created 2026-10-16) with
   `administration: write` and `metadata: read` on selected
   repositories. Situation's "nothing in the fleet mints a GitHub
   App token" still holds for workflows (no
   `create-github-app-token` in any of the 30 repositories'
   workflows), but this App is an automation identity with
   repository-admin reach wherever it is installed, because
   `administration: write` is the permission that edits rulesets and
   environments. It is the Actions Runner Controller's registration
   identity for the k3s runners, and holds its key outside GitHub.
   Which repositories it is installed on needs an owner to read.
   Step 1a records them, and 1b's gate (no key where an automation
   identity is an admin) applies to it exactly as to the bot
   (decision 4).
6. **#211 is already closed.** It was closed on 2026-10-14 by the
   merge of #255, the pull request that added this plan, whose body
   referenced it with a closing keyword. Nothing it asks for has
   been done. Step 1a reopens it, so that phase 3's "closed from the
   pull request that lands 3c" is a real event (decision 5).
7. **Smaller corrections.** hunkydory's ruleset now requires the
   merge queue, so all seven pull-request rulesets do. The bypass
   history for the month to 2026-10-29 is in the corrected Situation
   table; every one of the bot's 141 bypasses is a "Prune and import
   review marks." push, so phase 3 still breaks nothing else. The
   ephemeral vm pool serves 20 of the 30 repositories, including all
   eight adopters, so open question 6's labels exist; the audit's own
   key-holding jobs use `[self-hosted, vm, debian-13, s]`, and that
   image has no `gh` (`docs/consistency-audits.md:206-209`), which
   phase 2 must allow for (the prune job needs git, python3 and the
   gitsign it downloads itself). `actions/create-github-app-token`
   v3.3.0 (2026-10-12) is commit
   `64ab729a6294000f5aa4a4bc0b73d1f32bc45510`.
   `docs/audits/merge-queue-config.md` has the "Template" section
   with the GET-then-PUT shape 1c cites. `sfconductor` is named in no
   document in this repository.

Corrected at source in the planning commit: the Situation table of
rulesets and the bypass-history table (re-read, andris added,
hunkydory's merge queue), the organisation-secret inference, the
paragraph on `AUDIT_TOKEN` in open question 5, open question 1's
default, the repository lists and counts in phases 2 and 3, phase
3's definition of done, the Related issues entry for #211, and the
`docs/plans/index.md` row.

#### Decisions

1. **andris joins the key-holding set.** Eight repositories run
   `prune-reviews`; four of them (andris, hunkydory, kerbside, ryll)
   have a pull-request ruleset and get the key, the App installation
   and the bypass actor; the other four (actions, development, sfui,
   kerbside-client) get the environment only. Phase 2's rollout
   starts with andris: it was failing when this was planned and is
   the smallest adopter, so it proves the App path before the three
   larger repositories change (its pushes have landed as the bot
   since 2026-10-29 18:39 UTC, per #343, so the order is now about
   size rather than regression).
2. **The probe covers the three secrets a branch can read, and the
   bot's own token list covers the rest.** `DEPENDENCIES_TOKEN`,
   `RENOVATE_TOKEN` and `AUDIT_READ_TOKEN` are probed from a
   throwaway workflow on a branch of this repository.
   `AUDIT_TOKEN`'s account is settled by authorship (survey item 3)
   and its type and scopes come from the bot's settings page, which
   lists every token the account has issued, with type, scopes and
   expiry. That list is the complete inventory the plan previously
   had no way to get. The probe prints, per secret, the login, the
   `X-OAuth-Scopes` header and the
   `github-authentication-token-expiration` header, and never the
   token; scopes plus expiry match a secret to a row in the list.
3. **The demotion is not held by `AUDIT_TOKEN`.** Open question 5
   waits only for a bot credential that needs admin. With base
   permission `write` (survey item 4), nothing the bot's credentials
   are known to do needs it, and the bot's token list shows whether
   there is a credential nobody knows about. A row no secret
   accounts for is recorded as unknown reach, but it does not hold
   the demotion either: an owner's token is only as powerful as the
   owner, and demotion narrows every one of them at once. What the
   demotion may cost is `AUDIT_READ_TOKEN`'s view of
   `bypass_actors`, if that token is the bot's; the record says
   which, and step 3c takes its fallback shape if so. This is the
   decision most likely to be argued with: the plan's wording reads
   as "any bot credential that is an admin today holds the gate",
   and this reads it as "any bot credential that needs admin". The
   second is what Mission item 2 needs, and the first would hold the
   gate forever, since every token of an owner is an admin today.
   *After the soak (2026-10-30):* `AUDIT_READ_TOKEN` did need the
   owner's reach, as `docs/consistency-audits.md` already said; the
   security manager role now stands in for it (execution notes).
4. **The runner-controller App is held to the same gate as the
   bot.** `shakenfist-k3s-ci-arc` has `administration: write`, which
   edits rulesets and environments. If 1a finds it installed on any
   of the four key-holding repositories, 1b stops before adding the
   key there, and the way out is uninstalling it from that
   repository: it needs admin only to register runners, and
   client-python-k3s is where the runners are. Narrowing its
   permissions is Future work, not this phase.
5. **#211 is reopened in 1a**, with a comment saying #255 closed it
   on merge and the work is this plan. Phase 3 closes it from the
   pull request that lands 3c, as written.
6. **Open question 6 is settled as the vm pool, size `s`.** The
   labels serve every adopter (survey item 7), and the audit's own
   jobs that hold `AUDIT_TOKEN` already use `[self-hosted, vm,
   debian-13, s]` for the same reason. 1a confirms, with
   `admin:org`, that the runner group behind `vm` is not restricted
   to selected repositories. Phase 2 checks the image has what the
   prune job needs.
7. **Names are as the plan proposed.** The App is
   `shakenfist-review-marks`, the environment `review-marks`, the
   secret `REVIEW_MARKS_APP_KEY`, the variable
   `REVIEW_MARKS_APP_CLIENT_ID`. `contents: write` only, no webhook,
   no user authorisation, installed on the four.
8. **1b waits for proof before 1c.** The demotion lands first and
   alone, and 1b does not add a key until the next scheduled audit
   run, the next Renovate run and the next `prune-reviews` push in
   each of hunkydory, kerbside and ryll have succeeded as the bot
   under its new role. Record the wait with `plan-blockers` as a
   soak.

#### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | Operator step, with the operator's own `gh` after `gh auth refresh -s admin:org`. Fill the *Record* tables below in this order. (1) Organisation secrets and variables: `gh secret list --org shakenfist`, and for each `selected` secret its repositories (`gh api orgs/shakenfist/actions/secrets/<name>/repositories --jq '.repositories[].name'`); `gh variable list --org shakenfist`; and `gh secret list --repo shakenfist/<r>` for all 30 non-archived repositories, listing which hold `DEPENDENCIES_TOKEN`, `RENOVATE_TOKEN` or any `REVIEW_MARKS_APP_KEY` (there must be none of the last, at either level). (2) The bot's token list: logged in as `shakenfist-bot`, read Settings, Developer settings, Personal access tokens (both tabs) and record each token's name, type (classic or fine-grained), scopes or permissions, and expiry; never a token value. (3) The probe: on a branch of this repository, a workflow with one job on `[self-hosted, vm, debian-13, s]`, never `static`, with a step per secret for `DEPENDENCIES_TOKEN`, `RENOVATE_TOKEN` and `AUDIT_READ_TOKEN` that runs (with `curl` and `python3`, since the vm image has no `gh`) the equivalent of `gh api user --jq .login` and `gh api -i user \| grep -iE '^(x-oauth-scopes\|github-authentication-token-expiration):'`, plus, for `AUDIT_READ_TOKEN` alone, `gh api repos/shakenfist/hunkydory/rulesets/23805020 --jq 'has("bypass_actors")'`. A missing `X-OAuth-Scopes` header means fine-grained or App, not scopeless: record the type and work out its reach from the token list instead. Run it on a `push` trigger for its own branch (`workflow_dispatch` refuses a workflow that is not on the default branch), copy the three results into the record, then delete the workflow run (`gh run delete`), the branch and the file, and confirm `gh run list --branch <branch>` is empty. `AUDIT_TOKEN` is not probed: it lives in the `audit-write` environment, which admits only `main`; its account is `shakenfist-bot` (it authored #247) and its row in the token list gives the rest. (4) `sfconductor`: record what it is, who operates it, where its credential is held and what it is for (open question 3), from the operator's knowledge; it appears in no document here. (5) The runner-controller App: `gh api orgs/shakenfist/installations` and, as an owner, the installation's repository list from the organisation's GitHub Apps settings page; record them. (6) Runner groups: `gh api orgs/shakenfist/actions/runner-groups --jq '.runner_groups[] \| {name, visibility, selected_repositories_url}'` and record whether the group serving the `vm` label is visible to all repositories. (7) Re-run the rule-suite query from Situation for all seven pull-request rulesets (`repos/shakenfist/<r>/rulesets/rule-suites?time_period=month&rule_suite_result=bypass&per_page=100`, paginated), and for every `shakenfist-bot` entry resolve `after_sha` to its commit subject; if anything other than a prune commit appears, stop, because phase 3 would break it. (8) `gh api orgs/shakenfist/rulesets` and whether any applies to a default branch (none existed on 2026-10-14, and the token could not read the endpoint on 2026-10-29). (9) Reopen #211 with a comment that #255 closed it on merge and the work is this plan. Then settle open questions 3, 5 and 6 in the record, in a sentence each, citing the rows. The `bypass_actors` boolean decides which shape step 3c takes, and `PLAN-workflow-ref-trust.md` step 2a cites this record rather than measuring again. |
| 1b | high | opus | none | Operator step, after 1a is recorded. First, the demotion, alone: `gh api -X PUT orgs/shakenfist/memberships/shakenfist-bot -f role=member`, then record `gh api orgs/shakenfist/memberships/shakenfist-bot --jq .role` and `repos/shakenfist/<r>/collaborators/shakenfist-bot/permission` for the eleven repositories in the record (the ten in Situation plus andris); each must read `write`, from the base permission, not `admin`. If any still reads `admin`, there is a direct collaborator grant or a team grant to remove, and the key goes nowhere until none remains. Then wait (decision 8): record the URLs of the next successful scheduled `consistency-audit` run here, of the next Renovate run that opened or updated a pull request as the bot, and of the next `prune-reviews` push in each of hunkydory, kerbside and ryll whose rule-suite `actor_name` is still `shakenfist-bot`. If `AUDIT_READ_TOKEN` was the bot's, re-run 1a's `bypass_actors` probe now, since 3c runs under this state, and record the answer. Second, the gate for the runner-controller App: if 1a recorded `shakenfist-k3s-ci-arc` installed on andris, hunkydory, kerbside or ryll, stop and put decision 4 to the operator; the key is not added to that repository while it is. Third, create the App under the organisation (Settings, Developer settings, GitHub Apps): name `shakenfist-review-marks`, repository permission `contents: write` only, no webhook, no user authorisation, and install it on andris, hunkydory, kerbside and ryll only. Generate one private key and keep the file out of every repository and scratchpad that outlives the step; `shred` it once the four secrets are set. Put the App's client id in an organisation variable `REVIEW_MARKS_APP_CLIENT_ID` (`gh variable set REVIEW_MARKS_APP_CLIENT_ID --org shakenfist --visibility all`), since a client id is not a secret. Fourth, in each of the eight repositories that run `prune-reviews` (andris, hunkydory, kerbside, ryll, actions, development, sfui, kerbside-client), create the environment with the default-branch policy exactly as open question 4 defines it: `gh api -X PUT repos/shakenfist/<r>/environments/review-marks --input -` with `{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}`, then `gh api -X POST repos/shakenfist/<r>/environments/review-marks/deployment-branch-policies -f name=<default branch> -f type=branch`, where the default branch is `develop` everywhere except actions and development (`main`). Record the GET of both endpoints for every repository. Fifth, in andris, hunkydory, kerbside and ryll alone, `gh secret set REVIEW_MARKS_APP_KEY --repo shakenfist/<r> --env review-marks < key.pem`; never `gh secret set` without `--env`, and never at organisation level. Record the App's id, client id and installation id, the four environments' secret listings (`repos/shakenfist/<r>/environments/review-marks/secrets`, names only) and `gh secret list --repo` for all eight showing no repository-level copy. |
| 1c | high | opus | none | Operator step. On the pull-request rulesets of andris (24700229), hunkydory (23805020), kerbside (20252051) and ryll (18708684), add the App as a bypass actor beside the existing team, preserving every other field, with the GET-then-PUT shape under "Template" in `docs/audits/merge-queue-config.md`: fetch the ruleset JSON, append `{"actor_id": <app id>, "actor_type": "Integration", "bypass_mode": "always"}` to `bypass_actors`, and PUT it back. Do andris first and confirm from the GET that the actor is there before the other three: GitHub is expected to refuse an App that is not installed on the repository as a bypass actor, so if andris refuses it the installation in 1b is wrong, and that is the thing to fix. This changes nothing on the day, because every live copy still pushes with `DEPENDENCIES_TOKEN` or `github.token`, but it must be in place before phase 2 merges a copy into any of the four. Add the App to no other ruleset: a repository that adopts review tracking later gets the bypass when it gets its environment and installation. Record the GET of each ruleset's `bypass_actors` afterwards. |

#### Record

Filled in by the operator as the steps run. Every cell cites the
command or page it came from and the date it was read; a cell that
could not be read says so rather than staying blank. Dates are
Australian Eastern Daylight Time (UTC+11).

**Credentials (1a).** Read on 2026-10-30 (the probe itself ran on
2026-10-29 at 12:50 AEDT) from the probe run
(development run 40802724777, deleted once read), from
`gh secret list` with `admin:org`, and from issue authorship.

| Secret | Level and visibility | Repositories holding it | Account | Type | Scopes or permissions | Expiry |
|--------|----------------------|-------------------------|---------|------|-----------------------|--------|
| `DEPENDENCIES_TOKEN` | repository only; no organisation secret of that name exists | client-python, hunkydory, kerbside, ryll, shakenfist, and andris since 2026-10-29 18:39 UTC (#343) | `shakenfist-bot` (rule-suite `actor_name` of every push made with it) | classic, four tokens | `public_repo`, `read:org`, `read:project`, except the kerbside token which lacks `read:org`; `public_repo` is write access to every public repository the account can write to, so none of the four is scoped to the repository it is named for | none: no classic token on the account expires |
| `RENOVATE_TOKEN` | organisation, selected: the 22 repositories in the next table | none at repository level | `shakenfist-bot` (probe) | classic PAT | `read:org`, `read:project`, `repo`, `workflow` | none: no expiration header |
| `AUDIT_READ_TOKEN` | repository, development | development | `shakenfist-bot` (probe) | fine-grained | read-only, as `docs/consistency-audits.md` lists | 2027-10-24 21:29:44 UTC |
| `AUDIT_TOKEN` | environment `audit-write`, development; policy `main` only | development | `shakenfist-bot` (authored #247) | fine-grained (`docs/consistency-audits.md`) | Issues read and write, all repositories, organisation as resource owner (documented), plus Contents read since 2026-10-31 09:45 AEDT (#349, closed on audit run 41140043392; the token list confirms the token and its expiry, but its index does not itemise permissions, so not the Contents half) | 2027-10-25 AEDT (token list) |

The probe could not read `DEPENDENCIES_TOKEN` at all ("secret not
set in this context"): no copy is visible to this repository, which
is also why its `prune-reviews` pushes with `github.token`.

`AUDIT_READ_TOKEN` sees `bypass_actors` on hunkydory's ruleset
23805020 before the demotion (1a, probe of 2026-10-29): **yes**, `has
bypass_actors: True`. After the demotion (1b, 2026-10-30, run
40936327542, deleted once read): **no**, `has bypass_actors:
False`, with `current_user_can_bypass: always` because the bot is
still in the team. That run predates the security manager grant
(06:40), so it was measured again under that role on 2026-10-31
(run 41130157778, deleted once read): `has bypass_actors: False`
still, and `repos/shakenfist/hunkydory/actions/secrets` answers
"Resource not accessible by personal access token". So step 3c
takes its fallback shape on a current measurement: the audit
measures only the environment half, and both the bypass list and
the repository-level key check move to the spec's
reviewer-confirmed half, as the plan provides.

**The bot's token list (1a).** Read on 2026-11-15 by the operator
as `shakenfist-bot`, from Settings, Developer settings, both
personal access token tabs. This is the cell phase 1 closed without
on 2026-10-31, and reading it clears plan-blocker b9, the remaining
half of what phase 1 recorded as b2. Ten tokens, eight classic and
two fine-grained; no token value was read or recorded. Both secrets
the plan guessed would appear here are rows, kerbside-patches'
`DAILY_REBASE_TOKEN` and ryll's `HOMEBREW_TAP_TOKEN`, while the two
`GITLAB_TESTDATA_*` tokens are GitLab's and not GitHub's and so are
not. The account holds no SSH authentication key, no SSH signing
key and no GPG key (`users/shakenfist-bot/keys`,
`.../ssh_signing_keys` and `.../gpg_keys`, all three empty when
read on 2026-11-15, the `ssh_signing_keys` one from a session that
was not the bot's, since the endpoint is public). So the account's
personal access tokens and keys are these ten tokens and nothing
else. They are not the whole of what the account can reach with:
its password and web session, the OAuth and GitHub App
authorisations it has granted (Settings, Applications), and deploy
keys, which are per repository rather than per account, were not
enumerated.

Tokens are matched to secrets by name, since no value was read:
each token's name against the secrets the tables in this record
list, and `pin-dependencies` by elimination. The finding below that
exactly one token matches no secret rests on that matching, not on
a comparison of values.

| Token name | Type | Scopes or permissions | Expiry | Matched secret |
|------------|------|-----------------------|--------|----------------|
| `AUDIT_TOKEN` | fine-grained | Issues read and write, all repositories, organisation as resource owner, plus Contents read; the tab's index does not itemise permissions, so this is the documented set rather than a reading of it | 2027-10-25 AEDT | `AUDIT_TOKEN`, development, environment `audit-write` |
| `AUDIT_READ_TOKEN` | fine-grained | read-only, as `docs/consistency-audits.md` lists | 2027-10-25 AEDT, which is the probe's 2027-10-24 21:29:44 UTC rendered in local time | `AUDIT_READ_TOKEN`, development, repository |
| `Renovate v3` | classic | `read:org`, `read:project`, `repo`, `workflow` | none | `RENOVATE_TOKEN`, organisation, the 22 repositories above |
| `audit_token` | classic | `repo` | none; revoked 2026-11-15 09:22 AEDT (#404) | none found; see below |
| `Homebrew taps CI token` | classic | `repo` | none | `HOMEBREW_TAP_TOKEN`, ryll |
| `kerbside daily rebase` | classic | `public_repo`, `read:org`, `read:project` | none | `DAILY_REBASE_TOKEN`, kerbside-patches |
| `pin-dependencies-andris` | classic | `public_repo`, `read:org`, `read:project` | none | `DEPENDENCIES_TOKEN`, andris |
| `pin-dependencies-hunkydory` | classic | `public_repo`, `read:org`, `read:project` | none | `DEPENDENCIES_TOKEN`, hunkydory |
| `pin-dependencies-kerbside` | classic | `public_repo`, `read:project` | none | `DEPENDENCIES_TOKEN`, kerbside |
| `pin-dependencies` | classic | `public_repo`, `read:org`, `read:project` | none | `DEPENDENCIES_TOKEN`, client-python, ryll and shakenfist, by elimination: six repositories hold the secret and four tokens exist |

**What the scopes say, which the names do not.** Every classic token
is non-expiring: eight of eight read "This token has no expiration
date". Only the two fine-grained tokens expire, both on 2027-10-25
AEDT; the list shows a date and no time.

A classic token's scopes cap what it may do as the account; they
grant nothing the account itself cannot do. Three classic tokens
hold `repo` rather than `public_repo`: `Renovate v3`, `Homebrew
taps CI token` and `audit_token`, the last since revoked (below).
`repo` is write access to private repositories as well as public
ones, so each of the three reaches every repository, private or
public, that the account can write to. `Renovate v3` also holds
`workflow`, which lets it change `.github/workflows` in every one
of those repositories: its secret is offered to 22 repositories,
which limits the workflows that can read the token, not what the
token can reach once read.

The four `pin-dependencies*` tokens hold `public_repo`, which is
write access to every public repository the account can write to,
so their per-repository names are cosmetic: the andris token can
push to shakenfist. A classic token cannot be scoped to one
repository at all. Narrowing `DEPENDENCIES_TOKEN` therefore means
converting it to fine-grained tokens, which the Future work entry
on narrowing already proposes, rather than splitting or renaming
the classic ones further.
`pin-dependencies-kerbside` also lacks the `read:org` its three
siblings hold, so the four were cut by hand at different times
rather than from one procedure.

**One token matches no secret.** The classic `audit_token` carries
`repo` and never expires, and no holder that was searched is
carrying it: the audit's two credentials are both fine-grained (the
rows above, and `docs/consistency-audits.md`), the organisation
holds only `RENOVATE_TOKEN` and `GITLAB_TESTDATA_TOKEN`, development
holds `AUDIT_READ_TOKEN` and the `audit-write` environment's
`AUDIT_TOKEN`, and neither this repository's `tools/` and `scripts/`
nor 33fl names a classic audit token. Holders that were not searched
could still be: a self-hosted runner host's environment or units,
a cron on an operator machine or server, non-GitHub CI, and the
secrets of the other repositories that hold any, whose names were
read but not their values. It reads as the credential the audit used
before it moved to fine-grained tokens. Its last-used date is not
settled: the tab was read as a list whose last-used line precedes
each token's name, which puts it inside two months, while the other
alignment puts it at eight, and the two answers disagree about
whether an unsearched holder still has it. It was tracked as #404
on 2026-11-15 rather than left to Future work, because retirement
reads Future work up to 90 days after the plan went terminal and a
non-expiring `repo` token should not wait that long. The token's
own page did not settle the date either: it shows no last-used
value more precise than the list's. The operator revoked the token
as `shakenfist-bot` at 2026-11-15 09:22 AEDT without waiting to
find a consumer, since a classic token is cheap to re-mint. A
workflow that still held it now fails in its run log. The
unsearched holders above fail only wherever each of them logs,
which nothing here watches, so a breakage there surfaces when the
job it served is missed; that is the cost accepted by revoking
first. Its last-used date stays unsettled, and no longer matters.

**Organisation secrets and variables (1a).** `gh secret list --org
shakenfist` and `gh variable list --org shakenfist`, 2026-10-30.
There are no organisation variables, and no secret named
`REVIEW_MARKS_APP_KEY` at organisation level or in any of the 30
non-archived repositories (`gh secret list --repo` for each; the
nine repositories with any secret are agent-python, client-python,
development, hunkydory, instar, kerbside, kerbside-patches, ryll
and shakenfist).

| Name | Kind | Visibility | Repositories (if selected) |
|------|------|------------|----------------------------|
| `GITLAB_TESTDATA_TOKEN` | secret | selected | client-python-ova, shakenfist |
| `RENOVATE_TOKEN` | secret | selected (22; kerbside-client holds it without a `renovate.yml`, hence Situation's 21) | actions, agent-python, andris, client-python, client-python-k3s, client-python-ova, clingwrap, cloudgood, development, divergulent, hunkydory, images, instar, kerbside, kerbside-client, kerbside-patches, library-utilities, occystrap, ryll, sfui, shakenfist, visual-digest-rust |

**Other identities (1a).**

- `sfconductor`: Mikal's own merge automation, a user account he
  operates with a credential held outside GitHub Actions (back
  brief, 2026-10-30; where it is held was not stated). Open question
  3 stays out of scope: the exposure this plan closes is a credential
  that branch code and third-party actions can read, and that one is
  not in a workflow.
- `shakenfist-k3s-ci-arc`: installed on hunkydory only (Mikal, from
  the organisation's GitHub Apps page, 2026-10-30; the installation
  endpoints refuse every token that is not a GitHub App's, so the
  API could not read it). hunkydory also carries a repository-level
  runner `k3s-static-hunkydory-runner-q57jl`. It is the k3s CI
  plan's credential (33fl `PLAN-k3s-ci-runners-phase-03-runners.md`,
  decision 4 and open question 1), which accepted Administration on
  hunkydory on 2026-10-15 as the minimum for a repository-scoped
  scale set, to be narrowed to "Self-hosted runners" at an org-level
  scale set in its phase 5. Gate for decision 4: **hit on hunkydory,
  and relaxed for that one repository** (execution notes,
  2026-10-30 18:15 AEDT).
- Runner group serving `vm`: one group, `Default`, `visibility: all`
  (`orgs/shakenfist/actions/runner-groups`, 2026-10-30). The runners
  registered at the time carried `self-hosted, Linux, X64, debian,
  debian-13, vm, s` and `..., vm, s, debian-13-docker`: the vm pool
  registers ephemeral runners per job.
- Organisation rulesets: none can exist. The endpoint answers
  "Upgrade to GitHub Team to enable this feature" (2026-10-30), so
  only repository rulesets apply to the default branches.
- Rule-suite bypasses by `shakenfist-bot` in the month to
  2026-10-29, all seven pull-request rulesets: 141 (kerbside 37,
  ryll 76, hunkydory 28, none elsewhere), every one with the commit
  subject "Prune and import review marks.".
- #211 reopened on 2026-10-29 12:48 AEDT with a comment naming #255.

**Open questions settled (1a).** 3: `sfconductor` is Mikal's merge
automation and stays out of scope; nothing is filed. 5: the
demotion proceeds. All four known bot credentials are the bot's.
Written before the soak, this said none needs admin;
`AUDIT_READ_TOKEN` did (survey item 3, corrected) and reads with
the security manager role since 06:40, `AUDIT_TOKEN` lost
issue filing in private-ci until it was granted Contents read on
2026-10-31 (#349, closed), and `update-docs` pushes with
the job's own `GITHUB_TOKEN`, so it never depended on the bot.
6: the ephemeral vm pool, `[self-hosted, vm, debian-13, s]`, which
the one runner group serves to every repository.

**Demotion (1b).** Done 2026-10-30 06:01 AEDT with
`gh api -X PUT orgs/shakenfist/memberships/shakenfist-bot -f
role=member`. Role after: `member` (re-read). Permissions after,
on shakenfist, kerbside, ryll, instar, hunkydory,
client-python-k3s, actions, development, sfui, kerbside-client
and andris: `write` on every one, from the base permission.
`orgs/shakenfist/members?role=admin` lists `mikalstill` alone.
Soak evidence: audit run 40936371270, dispatched on `main` at
2026-10-30 06:03 AEDT, **failed in every leg** at "Check the read
token": `AUDIT_READ_TOKEN cannot see repository settings
(security_and_analysis: false, deleteBranchOnMerge: true)`. The
API returns `security_and_analysis` only to a repository admin,
so the audit's read token does need admin, and decision 3's
premise was wrong for that one credential; open question 5's
gate applies to it. See the execution notes for what was done.
Renovate run: development run 40936378714, dispatched
2026-10-30 06:03 AEDT after the demotion, finished as the bot
("Repository finished"). Prune runs dispatched at the same time in
hunkydory (40936384188), kerbside (40936389176) and ryll
(40936394700) all succeeded with "No review marks to prune or
import", which proves the job and not the push. The push proof came
at 06:56 AEDT: hunkydory's rule-suite history shows a `bypass` push
by `shakenfist-bot` to `develop` (d0a36f2f, "Prune and import
review marks.", run 40944610032) after the demotion, so
`DEPENDENCIES_TOKEN` still pushes through the team bypass with the
bot a member. By 2026-10-31 07:58 AEDT the rule-suite histories
also showed post-demotion bot prune pushes in kerbside (rule suites
4803835127 at 09:03 and 4811205885 at 19:20 on 2026-10-30, commits
5ba1d191 and 00796bb9) and ryll (rule suite 4813612660 at 21:56,
commit 21577cd6), all `bypass` by `shakenfist-bot`, so all three
are proven. In fairness to the gate: the key was set at 19:16 on
2026-10-30, after hunkydory's push and kerbside's first but before
kerbside's second and ryll's only one, so decision 8's prune-push
leg was waived at 07:45 on hunkydory's evidence alone and the
other two confirmed it afterwards.

The audit dispatched again under the security manager role
(40943433199, 06:40 AEDT): all 25 legs passed their read-token
check and their audit, `update-docs` pushed the compliance page to
`main` (with the job's own `GITHUB_TOKEN`, so that proves the job
and not a bot token), and `manage-issues` filed 14 issues in
eight public repositories, but failed on private-ci: both of its
creations there got `GraphQL: Resource not accessible by personal
access token (repository.defaultBranchRef)`. `gh issue create`
reads the repository's default branch (for issue templates) before
creating, and in a private repository that needs contents read,
which `AUDIT_TOKEN` evidently had as an owner and does not have as
a member with `write` (it filed private-ci#219 on 2026-10-24). So
the soak passed for Renovate, the prune push and the audit legs,
and found one more thing the owner role was quietly
serving: `AUDIT_TOKEN`'s read of private repositories. The fix is
in the token (grant it contents read, as the bot, when its token
list is read) or in the script (create issues through the REST API,
which needs only issues write); it was tracked as #349, and the
`AUDIT_TOKEN` paragraph of `docs/consistency-audits.md` changed
with it. Resolved in the token: Mikal added Contents read to
`AUDIT_TOKEN` on 2026-10-31 09:45 AEDT, and audit run 41140043392,
dispatched on `main` at 09:44 AEDT, succeeded end to end, every
leg and all three writing jobs, with `manage-issues` filing
private-ci#259 and private-ci#260 as `shakenfist-bot`. That run
is the first audit to succeed end to end since the demotion, so
the soak's audit item is met by a run as well as by the 07:45
waiver, and #349 was closed on 2026-10-31 citing it. The
mechanism, inferred on 2026-10-30 from the symptom (public
repositories fine, the private one refused on `defaultBranchRef`)
and from private-ci#219 having been filed as an owner, is now
measured: Contents read alone restored the creation.

**App (1b).** `shakenfist-review-marks`, created by Mikal in the
web UI on 2026-10-30 at 18:00 AEDT: app id 5538020, client id
`Iv23li7GsD5p4UvnqE4Y`, installation id 176803138, no webhook, no
events, permissions `contents: write` and `metadata: read` (the
latter is implicit), installed on selected repositories: andris,
hunkydory, kerbside and ryll (read with a one-off installation
token minted from the key, which listed exactly those four and
expired within the hour). `apps/shakenfist-review-marks` and
`orgs/shakenfist/installations` agree. The client id is the
organisation variable `REVIEW_MARKS_APP_CLIENT_ID`, visibility
`all`, set 2026-10-30. Private keys held by the App: one, the
second, from which the four environment secrets were set; the
first (lost at 18:19, after minting one live installation token)
is deleted. Confirmed by Mikal from the App's page on 2026-10-31
14:05 AEDT; no API lists an App's keys.

**Environments (1b).** For each of andris, hunkydory, kerbside,
ryll, actions, development, sfui, kerbside-client: the
`environments/review-marks` response's `deployment_branch_policy`
and the `deployment-branch-policies` response, verbatim; for the
first four, the environment's secret names; for all eight,
`gh secret list --repo` showing no `REVIEW_MARKS_APP_KEY`.

Created 2026-10-30 18:05 AEDT with `PUT
repos/shakenfist/<r>/environments/review-marks` (body
`{"deployment_branch_policy": {"protected_branches": false,
"custom_branch_policies": true}}`) and `POST
.../deployment-branch-policies` (`name=<default>`, `type=branch`).
Read back the same minute; every row is the definition of done's
script printing `ok`:

| Repository | `deployment_branch_policy` | `deployment-branch-policies` |
|------------|----------------------------|------------------------------|
| andris | `{"protected_branches": false, "custom_branch_policies": true}` | one: id 64885235, `branch`, `develop` |
| hunkydory | same | one: id 64885238, `branch`, `develop` |
| kerbside | same | one: id 64885239, `branch`, `develop` |
| ryll | same | one: id 64885244, `branch`, `develop` |
| actions | same | one: id 64885247, `branch`, `main` |
| development | same | one: id 64885248, `branch`, `main` |
| sfui | same | one: id 64885251, `branch`, `develop` |
| kerbside-client | same | one: id 64885253, `branch`, `develop` |

Environment secrets, set 2026-10-30 19:16 AEDT with `gh secret set
REVIEW_MARKS_APP_KEY --repo shakenfist/<r> --env review-marks` from
the regenerated key and read back the same minute:
`environments/review-marks/secrets` lists exactly
`REVIEW_MARKS_APP_KEY` in andris, hunkydory, kerbside and ryll, and
nothing in actions, development, sfui and kerbside-client.
`gh secret list --repo` for the eight shows no
`REVIEW_MARKS_APP_KEY` (andris and hunkydory: `DEPENDENCIES_TOKEN`;
kerbside: `ANSIBLE_GALAXY_TOKEN`, `DEPENDENCIES_TOKEN`; ryll:
`CARGO_REGISTRY_TOKEN`, `DEPENDENCIES_TOKEN`, `HOMEBREW_TAP_TOKEN`;
development: `AUDIT_READ_TOKEN`; actions, sfui, kerbside-client:
none), and the organisation holds only `GITLAB_TESTDATA_TOKEN` and
`RENOVATE_TOKEN`. The key file was shredded after the read-back.

The environment half is still readable by the audit after the
demotion: the compliance page regenerated by run 40943433199
(`main` e135d57, 2026-10-30 07:20 AEDT) reports
`release-environment-protection` compliant in 14 repositories and
not applicable in 10, with no error, so `AUDIT_READ_TOKEN` reads
`environments/<name>` and `deployment-branch-policies` under the
security manager role, which is the half step 3c measures.

**Rulesets (1c).** Done 2026-10-31 07:55 to 07:58 AEDT, andris
first and read back before the others, by GET, append and PUT with
`name`, `target`, `enforcement`, `conditions` and `rules` carried
over unchanged (diffed before and after). GitHub accepted the App
as an actor on all four, each of which it is installed on; whether
it refuses an uninstalled App was not tested. `bypass_actors`
after the PUT, identical on andris (24700229), hunkydory
(23805020), kerbside (20252051) and ryll (18708684):

```json
[{"actor_id": 5538020, "actor_type": "Integration", "bypass_mode": "always"},
 {"actor_id": 11722172, "actor_type": "Team", "bypass_mode": "always"}]
```

#### Execution notes

- 2026-10-29 12:40 AEDT: back brief answered. Decisions 3, 4 and 7
  stand; step 1a was approved in full; this session may push the
  branch and open the pull request when the definition of done
  passes. The bot's token list is held for later.
- 2026-10-29 12:50 AEDT: the probe could not be started by `workflow_dispatch`,
  which GitHub refuses (404) for a workflow that is not on the
  default branch, so it ran on a `push` trigger for its own branch
  instead. It read its secrets with `curl` and `python3` rather than
  installing `gh`. Its run, the two skipped `prune-reviews` runs the
  branch pushes caused, the branch and the file were deleted
  afterwards; `gh run list --branch bbi-p1-token-probe` is empty.
- 2026-10-30 05:55 AEDT: the last scheduled audit run (40229216560, 2026-10-25)
  failed in `manage-issues` on a transient GraphQL error updating
  one issue, after every leg passed. Not this plan's; noted because
  decision 8's soak reads the next run.
- 2026-10-30 06:10 AEDT: the post-demotion re-probe ran the same way as the
  first, on a `push` trigger, with one step for `AUDIT_READ_TOKEN`,
  and was deleted with its branch and the skipped `prune-reviews`
  run the push caused.
- 2026-10-30 06:30 AEDT: the dispatched audit (40936371270) failed
  in every leg because `AUDIT_READ_TOKEN` no longer sees
  `security_and_analysis`, which the API returns only to a
  repository admin. Decision 3 was wrong for that credential.
  Rather than restore the owner role, Mikal chose to try the
  organisation security manager role: a team
  `sf-security-managers` (id 20418434, no repositories, base
  permission `pull`) holding the bot was made a security manager
  (`PUT orgs/shakenfist/security-managers/teams/
  sf-security-managers`). That role grants no ruleset, environment
  or branch right, so Mission item 2 holds, but it is wider than
  first described here: a security manager reads every repository,
  writes every security alert (code scanning, Dependabot and secret
  scanning, including reading leaked values and dismissing alerts)
  and can change code security settings such as secret scanning
  and push protection, at organisation and repository level. It is
  a role on the account, so every bot token whose scopes allow it
  (`RENOVATE_TOKEN`'s `repo`, `DEPENDENCIES_TOKEN`) carries that
  reach too: narrower than the owner role it replaced, wider than
  the audit needs. The exit is a read-only App for the audit legs,
  #352. The bot's role (`member`) and
  permissions (`write`) were re-read and unchanged. The audit was
  dispatched again (40943433199) as the test; its result is in
  the soak evidence. The read-only App for the audit stays Future
  work, and the fallback if the role does not suffice is the
  plan's own: restore the owner role and move the credential
  first.
- 2026-10-30 07:30 AEDT: the second audit run shows the security
  manager role is enough for the legs, and that `AUDIT_TOKEN`
  cannot create issues in private-ci any more (see the soak
  evidence). The next scheduled run, 2026-11-02 05:00 AEDT, will
  fail the same way unless the token or the script changes first.
- 2026-10-30 07:45 AEDT: Mikal ruled the soak passed on the
  Renovate, prune-push, audit-leg and docs-push evidence, and chose
  to fix the private-ci gap by editing `AUDIT_TOKEN` as the bot to
  add contents read when its token list is read, rather than
  changing the script or restoring the owner role. Whichever
  lands, `docs/consistency-audits.md` changes with it; #349 tracks
  the failure (filed 2026-10-31 after review). The App,
  environments and key proceed once the token list and the
  runner-controller App's repositories are recorded.
- 2026-10-30 18:15 AEDT: decision 4 relaxed for hunkydory. The
  runner-controller App already defeats hunkydory's ruleset outright
  (Administration can delete it), a cost the k3s plan accepted on
  2026-10-15; what the review-marks key adds is that whoever holds
  the ARC key (the cluster kubeconfig or the SOPS key on kasm) could
  widen hunkydory's `review-marks` policy, read this key from a
  branch workflow, and mint push tokens for andris, kerbside and
  ryll too. Holding hunkydory's key instead would stop phase 2
  finishing and phase 3 starting until k3s phase 5 moves all 19
  repositories. Mikal chose to key all four and record the residual
  here and in `bypass-actor-identity`'s reviewer-confirmed half
  (step 3c); 33fl's plan now says at phase 5 and open question 1
  that the narrowing closes it (33fl commit 51d5eda8).
- 2026-10-30 18:19 AEDT: the first attempt to set the four
  environment secrets failed on the API rate limit (5,000 requests
  an hour, spent by the day's inventory), and the key file was
  shredded by the same command before the failure was read. No
  secret was set and no copy of the key exists, so the App's key is
  regenerated: Mikal generates a new one on the App's page and
  deletes the old, and the four secrets are set from it once the
  limit resets, with the read-back checked before the file is
  shredded.
- 2026-10-31 08:00 AEDT: definition of done run from the record and
  the API. Every GitHub-side item but one passed (role, owners, eight
  environments by script, four environment secrets and no
  repository or organisation copy across 30 repositories, the
  variable, the App's permissions, four rulesets with exactly the
  team and the App, #211 open, no probe branch or run, prune pushes
  as the bot in all three repositories after the demotion). The
  soak item is met by Mikal's 07:45 waiver, not by a run: neither
  dispatched audit succeeded end to end. `pre-commit` passes and
  the audit verdicts match `main`. Two record
  cells stay pending on the operator: the bot's token list, and
  with it the contents-read grant to `AUDIT_TOKEN` that Monday's
  scheduled audit needs to file in private-ci.
- 2026-10-31 08:25 AEDT: the automated review of #348 (7 fix, 1
  document, 4 consider) found the record overstating what the soak
  proved (`update-docs` pushes with the job's own `GITHUB_TOKEN`,
  not the bot's), the audit's dependence on the owner role already
  documented in `docs/consistency-audits.md`, and the
  `bypass_actors` re-probe predating the security manager grant.
  All corrected in this section; the re-probe was run again under
  the role (same answer), the security manager dependency is now
  in `docs/consistency-audits.md`, the private-ci failure is #349,
  and the hunkydory residual is written into step 3c's brief.
- 2026-10-31 08:45 AEDT: the second review round corrected the
  description of the security manager role above and in
  `docs/consistency-audits.md`, recorded that it widens what every
  bot token can reach, filed #352 for the read-only audit App that
  lets the role go, cited the kerbside and ryll push proofs by rule
  suite and commit, marked the soak item as met by waiver, dated
  the 2026-10-29 notes correctly, and put the notes in time order.
- 2026-10-31 09:20 AEDT: the third review round: the probe's date
  in the record cells, step 3a's probe placed in hunkydory with an
  unset secret failing it, step 3c's brief leading with the
  measured fallback shape, the key-set order against the soak said
  plainly, the App's key count added to the record and the
  definition of done as an operator confirmation, the environment
  half confirmed readable from the regenerated compliance page,
  andris's ruleset dated, and the security manager role named in
  Situation. Two decisions recorded for Mikal with `plan-blockers`:
  the key confirmation, and whether #352 lands before phases 2 and
  3.
- 2026-10-31 09:45 AEDT: Mikal added Contents read to `AUDIT_TOKEN`
  (the existing token, same expiry) for #349, and
  `docs/consistency-audits.md` now says so. The test was audit run
  41140043392, dispatched on `main` at 09:44 AEDT, read at 11:30:
  it succeeded end to end, and its `manage-issues` job filed
  private-ci#259 and #260 as `shakenfist-bot` without the
  `defaultBranchRef` error. #349 closed citing the run; the
  REST-creation route was not needed. No fourth review round
  arrived on #348, which merged at 11:07 AEDT as 2a24d00 (branch
  head 2fbf7c7).
- 2026-11-11: the one-key property recorded below is no longer
  true, and it was this plan's reading rather than the other
  plan's, so it is corrected here. `PLAN-workflow-ref-trust.md`
  step 2a installed the App on `shakenfist/actions` and set a
  newly generated key in that repository's `review-marks`
  environment without rotating the other four, which
  `docs/code-review-tracking.md` step 7.3 requires. The App should
  therefore hold two private keys, `actions` now holds the key
  where the definition of done below says it holds nothing, and
  completing the rotation is tracked as #389. Nothing measures the
  key count: an App's keys are visible only on its settings page.
- 2026-10-31 14:05 AEDT: phase 1 closed out. Mikal confirmed from
  the App's page that exactly one private key remains (b4
  resolved), and chose to close the phase with the bot's token list
  deferred (the remaining half of b2), the one record cell not
  filled. Every other definition-of-done item was checked at 08:00,
  and the soak item is now met by run 41140043392 as well as by
  the waiver. Re-read at 14:00: #211 open, the bot's role `member`,
  `mikalstill` the only owner, `shakenfist-review-marks` and
  `shakenfist-k3s-ci-arc` the installed Apps. Phase 1's pull
  request was #348 (2fbf7c7); this close-out is its own. Open
  before phase 2: b5, whether #352 lands first or the security
  manager role is accepted meanwhile.

#### Risks and mitigations

* **The demotion breaks something the bot's ownership was quietly
  serving.** Decision 8: the demotion lands alone and the next
  audit, Renovate and prune runs are watched before any key exists.
  If one fails for a permission reason, restore the owner role,
  record what needed it, and that credential moves to its own
  identity before the demotion is retried. The management session
  checks the three run URLs in the record, not the operator's
  word.
* **The probe leaks a token.** It prints two headers and a login,
  runs on an ephemeral runner, and its run, branch and file are
  deleted; the management session confirms `gh run list --branch`
  is empty before 1a is recorded as done.
* **An environment is created without its policy.** The PUT and
  the POST are two calls, and a PUT alone leaves an environment any
  branch can use. The definition of done reads both endpoints back
  for all eight, by script, and 2b re-reads them before each merge.
* **The App is refused as a bypass actor.** 1c does andris first
  and reads the GET back; a refusal means the installation, not the
  ruleset, is wrong.
* **The key lands at the wrong level.** `gh secret set` without
  `--env` writes a repository secret. The definition of done lists
  repository secrets for all eight and the organisation's, and
  expects no `REVIEW_MARKS_APP_KEY` at either level.
* **The demotion hides `bypass_actors` from the audit.** It did:
  the token is the bot's and lost `bypass_actors` and the secret
  listing with the demotion (record, 1a and 1b), so 3c takes its
  fallback shape. Not a reason to keep the bot an owner.

#### Definition of done

Every item is checked by the management session from the record
and the API, not from the operator's summary.

* Every table and placeholder under *Record* is filled or says why
  it could not be, and open questions 3, 5 and 6 each have a
  settled sentence.
* `gh api orgs/shakenfist/memberships/shakenfist-bot --jq .role`
  prints `member`, and for each of the eleven repositories
  `repos/shakenfist/<r>/collaborators/shakenfist-bot/permission`
  prints `write`.
* `gh api 'orgs/shakenfist/members?role=admin' --jq '.[].login'`
  prints `mikalstill` alone.
* For each of the eight repositories, this prints `ok`:

  ```bash
  r=<repo>; d=$(gh api repos/shakenfist/$r --jq .default_branch)
  p=$(gh api repos/shakenfist/$r/environments/review-marks \
      --jq '.deployment_branch_policy | "\(.protected_branches) \(.custom_branch_policies)"')
  b=$(gh api repos/shakenfist/$r/environments/review-marks/deployment-branch-policies \
      --jq '[.branch_policies[] | "\(.type):\(.name)"] | join(",")')
  [ "$p" = "false true" ] && [ "$b" = "branch:$d" ] && echo ok || echo "FAIL $r $p $b"
  ```

* `repos/shakenfist/<r>/environments/review-marks/secrets` lists
  `REVIEW_MARKS_APP_KEY` in andris, hunkydory, kerbside and ryll,
  and lists nothing in actions, development, sfui and
  kerbside-client. *(`actions` has held it since 2026-11-11, from
  `PLAN-workflow-ref-trust.md` step 2a; the other three still hold
  nothing.)*
* `gh secret list --repo shakenfist/<r>` for all 30 repositories
  and `gh secret list --org shakenfist` show no
  `REVIEW_MARKS_APP_KEY`.
* `gh variable list --org shakenfist` shows
  `REVIEW_MARKS_APP_CLIENT_ID`, visible to all repositories.
* `gh api orgs/shakenfist/installations --jq '.installations[].app_slug'`
  lists `shakenfist-review-marks`, and its permissions are
  `contents: write` and `metadata: read` only.
* For each of the four rulesets, `bypass_actors` contains exactly
  two entries: the team (11722172, `Team`, `always`) and the App
  (`Integration`, `always`).
* `gh issue view 211 --json state --jq .state` prints `OPEN`.
* The App's page lists exactly one private key, the one the four
  secrets were set from, and the record says so. *(True when
  checked on 2026-10-31; falsified on 2026-11-11 by
  `PLAN-workflow-ref-trust.md` step 2a, which generated a second
  key for `actions` rather than rotating all five. Tracked as
  #389.)*
* The probe branch does not exist, and `gh run list --repo
  shakenfist/development --branch <probe branch>` prints nothing.
* The three soak URLs in the record are runs that succeeded after
  the demotion, and the three prune pushes have `actor_name:
  shakenfist-bot` in their rule suites.
* `pre-commit run --all-files` passes, and
  `python3 scripts/audit-check.py --repo-path . --repo-name
  development` reports the same verdicts as on `d2044c3`.

#### Back brief

Before 1b, back brief Mikal on decisions 3 (the demotion is not
held by `AUDIT_TOKEN`), 4 (the runner-controller App is gated like
the bot) and 7 (the App's name and installation set). Creating an
App and a key is cheap to do and tedious to redo across four
repositories, and the demotion is the one step in the plan that
could break a scheduled job overnight.

### Phase 2: `prune-reviews` mints an App token

Planning effort: medium, as the master plan set it: the template
change has a worked example in its own token comment. Review
effort: high, because the template lands on eight default branches
and a presence guard that is always false falls back to
`github.token` without saying so. Planned on 2026-10-31 against
`41a4c92`, on the branch `bot-bypass-identity-phase-02-app-token`.
This section replaces the two-row phase 2 the master plan carried
(survey item 11), and is the phase's plan and record, as phase 1's
section was.

**Order matters.** Until phase 3, the bot is still in the bypass
team, so a copy that still uses `DEPENDENCIES_TOKEN` keeps working.
A copy that has merged pushes as the App instead, which only works
because step 1c made the App a bypass actor on andris, hunkydory,
kerbside and ryll (record, 1c). With both bypasses in place,
nothing breaks partway through. Phase 3 must not start until the
copies in those four repositories have merged and pushed as the
App.

#### Scope

In: the template workflow, the comments in the template script
that justify its design in static-runner terms, the workflow-shape
tests, the template README, the adoption steps in
`docs/code-review-tracking.md` and a pointer from the adoption
skill; this repository's own deployed copies, which merge with the
template; the rollout to the other seven adopters, one pull request
each, carrying the workflow and the already-stale script (survey
item 1); closing the seven `Consistency: Review tracking templates`
issues those pull requests resolve; and the record of each
repository's first run under the new copy.

Out: removing the bot from `sf-can-skip-merge-queue` (step 3a);
the `bypass-actor-identity` criterion (3c); the edits to
`PLAN-workflow-ref-trust.md` (3b); the script's commit identity
(`git config user.name 'shakenfist-bot'`), which is not the push
identity; `DEPENDENCIES_TOKEN` in the pin-indirect-dependencies
template, its README and `docs/audits/pin-indirect-dependencies.md`
(Future work, first item); #352, which Mikal accepted as interim on
2026-10-31 (decision 8).

#### What the survey found

Read on 2026-10-31 (Australian Eastern Daylight Time) against the
tree at `41a4c92` and the GitHub API. The workflow is as the master
plan describes it, and the App, environments, key and bypass
actors are as phase 1 recorded them. Eleven things are worth
knowing before the step briefs are read.

1. **The adopters' copies of the script are already stale.**
   `templates/review-tracking/prune-reviews.yml`, this repository's
   deployed copy and all eight live copies are byte-identical, as
   Situation says. But `tools/ci-prune-reviews.sh` in every other
   adopter (andris, hunkydory, kerbside, ryll, actions, sfui,
   kerbside-client) is blob `b4ce5b64`, and the template is
   `d58e2363`: the template's comments changed on 2026-10-24
   (`3d50a6b`) and three times on 2026-10-29 (`ad34d5e`, `e0ab735`,
   `b2afdf5`, the review-token-stance work), and nobody re-synced.
   The `review-tracking-templates` audit has filed `Consistency:
   Review tracking templates` in all seven (ryll#636 on 2026-10-25;
   actions#215, andris#59, hunkydory#132, kerbside#651,
   kerbside-client#14 and sfui#61 on 2026-10-29). `review-tracking.sh`
   matches everywhere. So the master plan's 2b, written for one
   file that "changes nothing else", carries two files per
   repository, and its pull requests close those issues (decision
   4).
2. **`deployment: false` is a real key.** GitHub's "Control
   deployments" page documents `jobs.<job_id>.environment.deployment`:
   `true` by default, and `false` stops the run creating a
   deployment object, with environment secrets and variables still
   resolved and wait timers still applied; a job that sets it on an
   environment with custom deployment protection rules fails at
   once. The `review-marks` environments carry a branch policy and
   nothing else (phase 1 record, 1b). `actionlint` at the rev
   `.pre-commit-config.yaml` pins (v1.7.12) accepts it and names
   `deployment`, `name` and `url` as the only keys it allows, tested
   on a scratch workflow against `.github/actionlint.yaml`. The
   master plan's "if actionlint and GitHub accept" is settled
   (decision 1).
3. **The presence guard's form is settled too.** The `secrets`
   context is not available in a step's `if:`, so the guard is a
   job-level `env:` entry, `HAS_REVIEW_MARKS_KEY: ${{
   secrets.REVIEW_MARKS_APP_KEY != '' }}`, tested by the token step
   as `if: env.HAS_REVIEW_MARKS_KEY == 'true'`. That shape, with
   `runs-on: [self-hosted, vm, debian-13, s]`, the pinned action,
   `client-id`, `private-key`, `permission-contents: write` and
   `PUSH_TOKEN: ${{ steps.app-token.outputs.token || github.token
   }}`, passes `actionlint` with the repository's label
   configuration, which already declares `vm`, `debian-13` and `s`.
4. **The action pin is current.** `actions/create-github-app-token`
   v3.3.0 (2026-10-12) is still the latest release; its tag is a
   plain commit, `64ab729a6294000f5aa4a4bc0b73d1f32bc45510`, so the
   `@<sha> # v3.3.0` form pins what the tag names. Its `action.yml`
   takes `client-id`, `private-key`, `owner`, `repositories` and
   `permission-contents`, and deprecates `app-id` in favour of
   `client-id`, as the master plan read it on 2026-10-14.
5. **The vm image has what the job needs, bar one unverified
   tool.** `.github/workflows/consistency-audit.yml` says the image
   has git and python3 but not gh; the script also needs bash,
   curl, sha256sum and uname. curl is not confirmed from this
   repository, and the first run on andris is the test (risk 4).
   A vm job's queue-to-start was 98 seconds on shakenfist's
   pin-indirect-dependencies run 41000029882 (created 03:55:31 UTC,
   job started 03:57:09 on 2026-10-30), so `timeout-minutes: 30`
   stands with about two minutes of boot inside it (decision 7).
6. **Four documents the master plan's brief does not name say the
   old thing.** `docs/code-review-tracking.md` says at adoption
   step 7 (line 311) that a ruleset repository "needs a
   `DEPENDENCIES_TOKEN` secret", and in "Steady state" that ryll
   pushes with it (line 771) and that the job runs on static
   runners (line 776). The template script's own comments justify
   its isolation in static-runner terms at lines 37, 80 and 133. The
   README's "Prerequisites" (line 218) name the `static` label. The
   adoption skill says nothing about tokens, and its "Source of
   truth" section sends the reader to the doc's numbered list, so
   the operator step belongs in that list and the skill gets a
   pointer (decision 3).
7. **The workflow test strips comments before it counts.**
   `workflow_steps` in `scripts/tests/test_ci_prune_reviews.py`
   (line 578) drops every comment line before splitting on step
   names, so a comment may name a secret without moving
   `text.count('secrets.')`; the brief's restatement of that
   assertion stands. `test_audit_workflow.py` pins only the audit's
   own jobs to their runners; nothing pins `prune-reviews` to
   `static`.
8. **The rollout tool exists.** `$HOME/bin/template-resync`
   (`status`, `apply`, `check`), with the `template-resync` skill,
   does exactly 2b's job: compares each adopter's copies with the
   template on `origin/main`, cuts one worktree per stale
   repository and copies byte for byte. It reads the template from
   `origin/main`, so the rollout cannot start before 2a has merged,
   which is the order the plan wants anyway. The master plan named
   the adoption skill instead; that skill covers a fresh adoption
   and the CI-skip check, not a re-sync.
9. **This repository is the first live test of the no-key path.**
   development has a `review-marks` environment with the
   default-branch policy and no key (phase 1 record), so 2a's own
   merge to `main` runs the new template with the token step
   skipped and the push made with `github.token`. That is the
   `github.token` half of the design proven before any adopter
   changes (decision 5).
10. **What the rule suites will call the App is not yet known.**
    Phase 1 read every push's `actor_name` from the rule-suite
    history, including in the four repositories whose only ruleset
    is "Protect default branch history", so the same read serves
    all eight. The name an App push carries there is first seen on
    andris; 2b records it and the definition of done uses it.
11. **Corrected at source.** The master plan's phase 2 section was
    the two-row table and one paragraph that this section replaces,
    so its stale claims (one file per rollout pull request, the
    adoption skill as the tool, the conditional on `deployment:
    false`) are gone with it rather than annotated. The
    `docs/plans/index.md` row's intent now says what phase 2 does.
    Nothing in Situation or the open questions was found wrong.

#### Decisions

1. **`deployment: false` is used.** Eight repositories run the job
   on every push to their default branch and once a day; without
   it, every run would record a deployment in each one, and the
   Deployments view would be noise. The documented failure mode is
   fail-closed (the job fails at once if the environment grows a
   custom protection rule), and the documented behaviour is what
   the plan needs (secrets still resolve). This is the decision
   most likely to be argued with, because it leans on a key that
   `actionlint` learned this year and that nothing in the fleet has
   used: if GitHub refuses it on andris, the fix is to drop the key
   and say in the README that every run appears in the Deployments
   view, which is what the master plan offered as the alternative.
   2b's first run on andris is the test, in both directions: the
   token step ran, and `repos/shakenfist/andris/deployments`
   filtered to the environment stays empty.
2. **The script's design is kept; its comments change in 2a.** The
   no-checkout, fresh-clone, config-ignoring, token-scoping design
   was built for the static pool, and the job leaves that pool. The
   design stays, as defence in depth and because a repository can
   move the job back to `static` by editing one line, and the three
   comments that justify it in static-runner terms (survey item 6)
   say so instead. The script is copied byte for byte into every
   adopter, so this stales every copy again; they are already stale
   (survey item 1), and 2b carries the script either way, so the
   cost is one re-sync rather than two.
3. **The operator setup is documented once, in the adoption
   list.** `docs/code-review-tracking.md`'s step 7 gains the
   environment, its branch policy, the key and the variable, in
   the order an operator must create them, with both warnings
   (every adopter gets the environment with its policy before its
   first run, key or no key; the key is only ever an environment
   secret). The template README carries the same in its "What the
   adopting repository needs" list, since it is what a reader of
   the template sees first. The skill points at the step rather
   than repeating it (`llm-doc-discipline`: a runbook belongs in
   docs/, a skill is an index into it).
4. **2b and 2c use `template-resync`, carry both files, and close
   the audit issues.** One pull request per repository, made with
   `template-resync apply` and verified with `template-resync
   check`, carrying `.github/workflows/prune-reviews.yml` and
   `tools/ci-prune-reviews.sh` and nothing else. Each pull request
   body closes that repository's `Consistency: Review tracking
   templates` issue with a closing keyword, as the consistency-fix
   convention does, since the copy it lands is the fix. Pushing
   and opening the pull requests need Mikal's ask, once per batch.
5. **andris proves the App path alone before anything else
   changes.** 2b is andris only. Its merge is followed by a read of
   the run log (the `app-token` step ran, not skipped), the
   rule-suite history (a `bypass` push with the App as actor) and
   the deployments list (empty). 2c does not start until all three
   are recorded. The order after andris is hunkydory, ryll,
   kerbside, then actions, sfui and kerbside-client; development's
   copies land in 2a (survey item 9) and are recorded as the no-key
   proof.
6. **The guard fails closed where it matters.** In a repository
   with a pull-request ruleset, a guard that is always false falls
   back to `github.token`, whose push the ruleset refuses: the run
   fails and the rule suite records the refusal. In a repository
   without one, the fallback is the intended path. So a wrong guard
   cannot land anything silently; it can only stop andris landing,
   which 2b reads. No second fallback is added anywhere.
7. **The runner is `[self-hosted, vm, debian-13, s]` and the
   timeout stays at 30 minutes.** Phase 1 decision 6 chose the pool
   and the size; survey item 5 puts the boot at about two minutes,
   which the Rekor arithmetic in the timeout comment absorbs. The
   comment gains the boot time and loses nothing.
8. **The security manager role is accepted for this phase.** Mikal
   ruled on 2026-10-31 (plan-blockers b5) that #352 does not hold
   phases 2 and 3. It stays Future work, third item.

#### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | worktree | In this repository, change `templates/review-tracking/prune-reviews.yml` and copy it over `.github/workflows/prune-reviews.yml` (keep them byte-identical; `cmp` proves it). The template is the post-#254 shape in Situation: no checkout, a token-free `Fetch the prune script` step, then `Prune and import review marks` with `PUSH_TOKEN: ${{ secrets.DEPENDENCIES_TOKEN \|\| github.token }}`. (1) The job: `runs-on: [self-hosted, vm, debian-13, s]`; `environment:` with `name: review-marks` and `deployment: false` (survey item 2); a job-level `env:` entry `HAS_REVIEW_MARKS_KEY: ${{ secrets.REVIEW_MARKS_APP_KEY != '' }}` beside `DEFAULT_BRANCH`, with a comment saying the `secrets` context is not available in a step's `if:`, which is why presence is exposed this way; keep `permissions: contents: write` and `timeout-minutes: 30`, and add to the timeout comment that a vm runner boots in about two minutes (98 seconds measured, survey item 5). (2) A new step between the two, `name: Mint the push token`, `id: app-token`, `if: env.HAS_REVIEW_MARKS_KEY == 'true'`, `uses: actions/create-github-app-token@64ab729a6294000f5aa4a4bc0b73d1f32bc45510 # v3.3.0`, `with:` `client-id: ${{ vars.REVIEW_MARKS_APP_CLIENT_ID }}`, `private-key: ${{ secrets.REVIEW_MARKS_APP_KEY }}`, `permission-contents: write`, and no `owner:` or `repositories:` input, with a comment saying why: the App is installed on several repositories, and naming the owner would widen every token to all of them, whereas unset they limit the token to the current repository. The sha is pinned, unlike the fleet's other action references, because this step handles the bypass identity's key; say so in the comment. (3) The script step's `PUSH_TOKEN` becomes `${{ steps.app-token.outputs.token \|\| github.token }}`; the fetch step still has no token, and the push token still reaches only the script. Note `&&`/`\|\|` value semantics (`templates/pin-indirect-dependencies/pin-indirect-dependencies.yml:154-159`): a skipped step's output is empty, so the `\|\|` arm fires. (4) Rewrite the comment above `permissions:` (it begins "Repositories whose default branch ruleset requires a pull request") to say: the App is the ruleset's bypass actor; its key lives in the `review-marks` environment, which only the default branch can use; a repository with no pull-request ruleset holds no key, mints nothing and pushes with `github.token`, which is what `contents: write` is for; and an App push, like the PAT push before it, retriggers this workflow once into a run that finds nothing to do. Rewrite the comment above `Fetch the prune script` so that it no longer says the static runners reuse the workspace: the job now runs on an ephemeral vm runner, the no-checkout design is kept as defence in depth and because a repository can move the job back to `static` by editing `runs-on`. Fix the header comment's "as shakenfist-bot" to say who pushes (the App where there is a ruleset, `github.token` otherwise; the commit identity is still the bot's, set by the script). (5) In `templates/review-tracking/ci-prune-reviews.sh`, and byte-identically in `tools/ci-prune-reviews.sh`, rewrite the three comments at lines 37, 80 and 133 that justify the isolation in static-runner terms the same way: the design stays, the runner moved, the threats described remain the reason the design stays. Change no code in the script, and leave `git config user.name 'shakenfist-bot'` alone. `scripts/tests/test_ci_prune_reviews.py` runs the template copy, and `ReviewTrackingDeploymentTest` pins `tools/` to it. (6) The tests. `workflow_steps` (line 571) asserts the exact step-name set; it gains `Mint the push token`. `test_the_workflow_never_checks_out_the_workspace` (line 585): the `PUSH_TOKEN` line assertion becomes the new expression; `text.count('secrets.') == 1` becomes: `secrets.REVIEW_MARKS_APP_KEY` appears exactly twice in the comment-stripped text, in the job-level `HAS_REVIEW_MARKS_KEY` line and the token step's `private-key` line, and no other `secrets.` reference exists; neither the fetch step nor the script step contains `secrets.` or `token` other than the `PUSH_TOKEN` line; and the `working-directory: ${{ runner.temp }}` assertion must skip the token step, which has none (a `uses:` step runs no shell). Add assertions that the job carries `environment:` with `name: review-marks` and `deployment: false`, that `runs-on` is the vm label list, that the token step is guarded by `env.HAS_REVIEW_MARKS_KEY == 'true'`, that it has no `owner:` or `repositories:` line, and that its `uses:` is a 40-hex sha with a `# v` comment. `test_the_workflow_steps_land_the_review_state` (line 596) runs the fetch and script steps by name and must not try to run the token step; it already indexes `steps` by name, so confirm it still passes rather than changing it. (7) `templates/review-tracking/README.md`: replace the "Optionally, a `DEPENDENCIES_TOKEN` secret" bullet (line 49) and its three following paragraphs with the environment, its branch policy (open question 4's definition, exactly), the secret and the variable, in the order an operator creates them, with the two warnings: every adopter gets the environment with its policy before its first run, key or no key, since an environment GitHub creates on first reference has no policy; and the key is only ever an environment secret, never a repository or organisation one, because `secrets.REVIEW_MARKS_APP_KEY` resolves at all three levels and the guard would mint just as quietly from any of them. Keep a paragraph on the silent fallback in its new form: a repository with a ruleset and no key fails its push, which is the signal. Say that the App's token is minted per run, scoped to the repository, revoked when the job ends, and carries `contents: write` alone, so the `permissions:` block is for `github.token` only. Say `deployment: false` keeps runs out of the Deployments view. Change "Runner isolation" (line 123) to say the job runs on the ephemeral vm pool and why the design stays; change "Prerequisites" (line 218) to the vm labels, `x86_64`, `curl`, `git`, `python3` and egress to github.com; change the projects table's `Token` column (line 231) to `Pushes as`, with `App` for andris, hunkydory, kerbside and ryll and `GITHUB_TOKEN` for the rest; and fix line 7, "commits both back as shakenfist-bot", to say the commit is the bot's and the push is the App's or `GITHUB_TOKEN`'s. (8) `docs/code-review-tracking.md`: step 7 (line 299) replaces its `DEPENDENCIES_TOKEN` sentence with the operator steps, as a numbered sub-list that can be followed from a terminal (`gh api -X PUT repos/shakenfist/<r>/environments/review-marks --input -` with the policy body, `gh api -X POST .../deployment-branch-policies -f name=<default> -f type=branch`, and for a ruleset repository the App installation, `gh secret set REVIEW_MARKS_APP_KEY --repo shakenfist/<r> --env review-marks`, and the App added as a bypass actor by the GET-then-PUT shape in `docs/audits/merge-queue-config.md`; the client id is already an organisation variable); "Steady state" lines 768-776 say the App pushes where a ruleset requires a pull request and retriggers once, and line 776's "shared, long-lived static runners" paragraph says the job runs on an ephemeral vm runner and keeps the isolation anyway, linking the README as it does now. (9) `.claude/skills/review-tracking-adoption/SKILL.md`: one short paragraph after the byte-for-byte check saying that step 7 of the doc now has operator steps (environment, policy, key, bypass actor) that must be done before the first run, with the two warnings in one sentence, and that the skill does not repeat them. (10) Run `pre-commit run --all-files` and `python3 scripts/audit-check.py --repo-path . --repo-name development`; the verdicts must match `41a4c92`. Commit subject: "Mint the review-marks push token from the App." |
| 2b | medium | sonnet | none | After 2a has merged, and after its first `prune-reviews` run on `main` here is recorded under *Record* (the `Mint the push token` step skipped, the push, if any, by `github-actions[bot]` in the rule-suite history, `repos/shakenfist/development/deployments?environment=review-marks` empty). andris only. `$HOME/bin/template-resync status review-tracking` must list andris as stale on both `.github/workflows/prune-reviews.yml` and `tools/ci-prune-reviews.sh`; then `template-resync apply review-tracking andris --apply`, `template-resync check review-tracking <worktree>`, and one commit carrying those two files and nothing else, subject "Re-sync the review tracking templates.", body saying what changed (the App token, the vm runner) and `Closes #59`. Before the pull request is opened, re-read andris's `review-marks` environment and its branch policy with the definition-of-done script from phase 1, and its ruleset 24700229's `bypass_actors` (the App, 5538020, must still be there). Ask Mikal once to push and open the pull request; do not open it unasked. After the merge, read the next `prune-reviews` run on `develop`: from its log, that `Mint the push token` ran (not skipped) and `Prune and import review marks` pushed or found nothing to do; from `repos/shakenfist/andris/rulesets/rule-suites?time_period=day&rule_suite_result=bypass`, the push's `actor_name` and `actor_id` (record the name: it is what the definition of done matches); and that `repos/shakenfist/andris/deployments?environment=review-marks` is empty. If the run found nothing to do, dispatch it again after the next merge to `develop`, or wait for one; the push is the proof. A run whose token step was skipped means the guard is wrong (decision 6); a run whose token step failed means 1b's key or the variable is wrong; a run that fails at the environment means `deployment: false` was refused (decision 1); a run that fails installing gitsign means the image lacks curl (risk 4). In every one of those, stop and report rather than adding a fallback or editing andris's copy. Record the pull request, the merge commit, the run URL, the actor name and the three readings under *Record*. |
| 2c | medium | sonnet | none | After 2b's record is complete. The same procedure as 2b, one pull request per repository, in this order: hunkydory (closes #132), ryll (closes #636), kerbside (closes #651), then actions (closes #215), sfui (closes #61), kerbside-client (closes #14). For each of the first three, the pre-merge re-read is the environment, its policy, the environment's secret list (`REVIEW_MARKS_APP_KEY` present) and the ruleset's `bypass_actors`; for the last three, the environment and its policy only, and the expectation flips: the token step must be skipped and the push made by `github-actions[bot]`, as before. Ask Mikal once for the batch of three before opening any, and once again for the batch of three without a ruleset. After each merge, record the same four things 2b recorded. A repository whose first run fails is reported, not patched. When all six are recorded, run `template-resync status review-tracking`: nothing stale. The next scheduled audit's compliance page is the fleet-wide check; cite its run. |

#### Record

Filled in as the steps run. Every cell cites the run, pull request
or command it came from and the date; a cell that could not be
read says so. Dates are Australian Eastern Daylight Time (UTC+11).

**2a landed.** #354 merged on 2026-10-31 at 16:15 AEDT as
`9f080cd`. The first `prune-reviews` run on `main` here, run
41171895436, queued at 16:15:59 and started at 16:29:14 on the
ephemeral runner `sfcbr-35REmDBR8R1taZnI`. That is a wait of about
13 minutes for a vm runner, not the 98 seconds the survey measured:
the queue time is the pool's load, not the boot, and it sits outside
`timeout-minutes`, which counts from the job's start. The job then
took 16 seconds. `Mint the push token` was skipped, `Prune and import
review marks` succeeded and pushed `0bd8d7c` ("Prune and import
review marks.", the marks #354's merge staled), rule suite
4829478319 records the push by `github-actions[bot]` (actor id
41898282), and `repos/shakenfist/development/deployments?environment=review-marks`
lists nothing, so GitHub accepted `deployment: false`. The no-key
path works as designed.

**Rollout.**

| Repository | Pull request | Merged | First run | Token step | Push actor (`actor_name`, `actor_id`) | Deployments |
|------------|--------------|--------|-----------|------------|----------------------------------------|-------------|
| development | #354 | `9f080cd`, 2026-10-31 | 41171895436 | skipped | `github-actions[bot]`, 41898282 (rule suite 4829478319) | none |
| andris | andris#65 (eb5278f, then 003665c) | `dcdee41`, 2026-10-31 | 41183486988 | failed (proxy; see notes) | none: nothing pushed | none |
| andris (re-sync) | andris#66 | `d7f6d42d`, 2026-11-01 | 41639665324 | ran | `shakenfist-review-marks[bot]`, 350161744 | none |
| hunkydory | #146 | `a901d7a9`, 2026-11-04 | 41706060196 | ran | `shakenfist-review-marks[bot]`, 350161744 | none |
| ryll | ryll#677 | `c3253fa5`, 2026-11-01 | 41341301984 | ran | `shakenfist-review-marks[bot]`, 350161744 | none |
| kerbside | #693 | `d96b2a25`, 2026-11-04 | 41707481322 | ran | `shakenfist-review-marks[bot]`, 350161744 | none |
| actions | actions#233 | `ff0edf18`, 2026-11-03 | 41704975509 | skipped | `github-actions[bot]` (github.token) | none |
| sfui | sfui#66 | `e902e7aa`, 2026-11-03 | 41705006995 | skipped | `github-actions[bot]` (github.token) | none |
| kerbside-client | #15 | `3837549f`, 2026-11-04 | 41725064670 | skipped | `github-actions[bot]` (github.token) | none |

The `Token step` column is the expectation; the record replaces it
with what the log showed.

#### Execution notes

- 2026-10-31 14:00 AEDT: phase planned. Mikal ruled that phase 1 is
  closed out with its two operator cells pending (b2, b4), and that
  #352 does not hold this phase (b5).
- 2026-10-31 14:40 AEDT: back brief answered. Decisions 1, 2 and 3
  stand; 2a runs as one sub-agent in a worktree; 2b and 2c wait for
  2a to merge, since `template-resync` reads the template from
  `origin/main`. Phase 1's close-out is pull request #353, on which
  this branch sits; once it merges, this session rebases onto `main`,
  pushes and opens the phase 2 pull request without asking again.
- 2026-10-31 15:20 AEDT: 2a done by one opus sub-agent at high
  effort in its own worktree, reviewed and committed here. It
  added eleven workflow mutants (the old template, the static
  runner, no environment, an unguarded mint, an `owner` input, a tag
  pin, and others) and the shape tests caught every one. The review
  changed one thing of substance: the agent's adoption step 7 told
  an operator to generate a new App key for each new repository,
  which would leave the App with one key per repository and break
  phase 1's one-key property, so the step now makes adding a
  repository a rotation (a new key into every keyed environment,
  then the old one deleted). It also renamed the README's "silent
  fallback" paragraph, which went on to explain why the fallback
  fails loudly, and kept the agent's one extra, the README gitsign
  section no longer claiming the static runners lack gitsign.
- 2026-10-31 17:30 AEDT: the first automated review of andris#65
  (1 fix, 2 document, 1 consider) was answered there: the fix item
  asked for the environment, key, variable and bypass entry that
  phase 1 had already set up and 2b had re-read, and the two
  document items were andris's own AGENTS.md and its phase 11 plan.
  Its consider item found "On such a runner" in the script's
  isolation comment reading as the vm runner just mentioned, which is
  wording #354's review round introduced. It is fixed in the template
  here; andris#65 carries the earlier wording, so andris needs a
  comment-only re-sync once this lands, and 2c's pull requests carry
  the fixed text.
- 2026-10-31 19:30 AEDT: andris#65 merged as `dcdee41` (with
  003665c, andris's own AGENTS.md and phase 11 note, from its
  review). Its first `prune-reviews` run on `develop`, 41183486988,
  queued at 19:10 and started at 19:19 on a vm runner, failed in
  `Mint the push token` before minting: "A proxy environment
  variable is set, but Node.js native proxy support is not enabled.
  Set NODE_USE_ENV_PROXY=1 for this action step." The vm runners set
  a proxy, and `create-github-app-token` v3 refuses to start behind
  one unless Node.js is told to honour it (its `lib/request.js`, and
  its README's "Proxy support"). Nothing was pushed and the prune
  step was skipped, so the failure was closed, as decision 6 meant;
  the step ran rather than being skipped, so the presence guard
  reads the environment secret, and there is no deployment, so
  `deployment: false` holds. The rollout stopped there, as 2b says.
  The 2b brief reads a failed token step as a wrong key or client id
  (risk 2), and it was neither: the survey checked the image for what
  the script needs, not for what a Node action needs (now risk 9).
  Mikal chose to fix
  it in the template, not to revert andris: the mint step now sets
  `NODE_USE_ENV_PROXY: '1'`, pinned by the shape test and a twelfth
  mutant. Until the fix is re-synced into andris, every push to its
  `develop` fails its prune run and its stale marks stay. 2b is
  re-run for andris with the fixed template, and its three readings
  taken again, before 2c starts; the re-run gets a row of its own in
  the rollout table, so the table still shows this one failed.
- 2026-11-01 AEDT: andris#66 (the proxy re-sync) merged as
  `d7f6d42d`. Its first `prune-reviews` run on `develop`, 41639665324,
  minted the App token (`Mint the push token` ran) and pushed as
  `shakenfist-review-marks[bot]` (350161744); deployments stayed
  empty. andris is on the App path, and 2b's three readings hold.
  ryll was migrated the same day by ryll#677 (a bundled
  consistency-fix pull request, `c3253fa5`), not by a dedicated
  template-resync pull request; its run 41341301984 pushed as the App
  too. So two of the four key-holders were done before 2c resumed.
- 2026-11-04 AEDT: 2c completed. hunkydory (#146) and kerbside (#693)
  were re-synced this session with `template-resync` (one pull request
  each, closing #142 and #651), merged, and their first runs
  (41706060196, 41707481322) minted the App token and pushed as
  `shakenfist-review-marks[bot]` (350161744) with empty deployments.
  The two automated reviews on them were consider/info only -- the
  recurring "is `deployment: false` a real key" question, already
  settled by the development and andris runs -- and were acked
  nothing-to-do. actions (actions#233) and sfui (sfui#66) had been
  re-synced in parallel by consistency-fix pull requests from other
  sessions, closing #228 and #61; their latest runs (41704975509 on
  `main`, 41705006995) skip the token step, as a no-key repository
  should. kerbside-client (#15) was re-synced this session, closing
  #14; its run 41725064670 skipped the token step and pushed with
  `github.token`. All eight adopters now carry the template byte for
  byte (`template-resync status review-tracking` reports review
  tracking in sync everywhere); development's own
  `tools/review-tracking.sh` differs on a separate template matter
  unrelated to this phase. The original seven `review-tracking.yml`
  issue numbers in the step briefs (2b/2c) are superseded by the
  numbers the audit re-filed as the drift persisted (#142 for
  hunkydory, #228 for actions); all are now closed.

#### Risks and mitigations

1. **The guard is always false, so every repository pushes with
   `github.token`.** In andris the ruleset refuses that push, the
   run fails, and 2b reads the log before anything else changes
   (decision 6). The failure is loud where it matters and harmless
   where it does not.
2. **The guard is true but the mint fails.** A wrong client id or a
   key that does not match the App fails the token step and the
   run. 2b stops: the fault is in phase 1's setup, and the record
   there says what to re-read.
3. **GitHub refuses `deployment: false` on the day.** The job fails
   at the environment before any step runs. 2a's own merge here is
   the first test (survey item 9), on a repository with no ruleset
   to refuse anything else; the fix is to drop the key and change
   the README sentence, not to change the environment.
4. **The vm image lacks curl.** `install_gitsign` fails before any
   push, the run fails, and nothing lands. The fix is in the image
   (33fl), not in the template; 2b stops and says so. The audit's
   own vm jobs install `gh` with apt, so `sudo` works there, but
   adding an apt step to this template is not the answer: the
   README's prerequisites name curl, and an image that lacks it is
   wrong for every job that lists it.
5. **A pull request's push to a branch runs the workflow on the
   branch.** The job's guard skips it, as today; if the guard were
   edited out on the branch, the environment's policy refuses the
   branch, and the secret is never resolved (`docs/consistency-audits.md`
   describes the same property for `audit-write`). That is the
   point of the environment, and nothing in this phase weakens it.
6. **An App push retriggers the workflow.** Once, into a run that
   finds nothing to do, exactly as the PAT push did (Situation);
   the concurrency group serialises them. The record's "first run"
   column notes where the run read is the retrigger rather than the
   push.
7. **The script change stales every adopter's copy of it.** They
   are stale already (survey item 1), the same pull request carries
   both files, and the `review-tracking-templates` issues close
   from the pull requests. Until each merges, that repository's
   audit verdict stays non-compliant, as it is today.
8. **The rollout stalls between andris and the rest.** The bot is
   still in the bypass team until phase 3, so a repository on the
   old copy keeps landing marks with `DEPENDENCIES_TOKEN`. A stall
   costs nothing but time.
9. **The vm runner's environment breaks the token action.** A proxy
   the action does not honour, or a Node.js too old for it, fails
   the token step before anything is pushed, as andris's first run
   did (execution notes, 19:30). The fix belongs in the template,
   never in one repository's copy, and 2b or 2c stops until it has
   been re-synced.

#### Definition of done

Every item is checked by the management session from the tree, the
record and the API, not from a sub-agent's summary.

* `cmp templates/review-tracking/prune-reviews.yml
  .github/workflows/prune-reviews.yml` and `cmp
  templates/review-tracking/ci-prune-reviews.sh
  tools/ci-prune-reviews.sh` print nothing.
* `grep -rn 'secrets.DEPENDENCIES_TOKEN' --include='*.yml'
  --include='*.py' --include='*.md' .` matches only in
  `templates/pin-indirect-dependencies/` and `docs/plans/`.
* `grep -rln 'DEPENDENCIES_TOKEN' docs/code-review-tracking.md
  templates/review-tracking/ .claude/skills/review-tracking-adoption/`
  prints nothing.
* `grep -n 'static' templates/review-tracking/prune-reviews.yml
  templates/review-tracking/ci-prune-reviews.sh` matches only
  lines that describe the shared runner the design assumes, not
  lines that put the job on one. (Reworded after the first review
  of #354, which asked for the threat model in the present tense
  rather than as the story of the move.)
* For each of the eight repositories, the blob of
  `.github/workflows/prune-reviews.yml` and of
  `tools/ci-prune-reviews.sh` on the default branch (`gh api
  repos/shakenfist/<r>/contents/<path> --jq .sha`) equals `git
  hash-object` of the template file; and `$HOME/bin/template-resync
  status review-tracking` reports nothing stale.
* The rollout table is full. andris, hunkydory, kerbside and ryll
  each have a `prune-reviews` push to `develop` in their rule-suite
  history with the App as actor, by the name 2b recorded; actions,
  development, sfui and kerbside-client each have a run after their
  merge whose log shows `Mint the push token` skipped.
* `gh api 'repos/shakenfist/<r>/deployments?environment=review-marks'`
  prints `[]` for all eight.
* The seven `Consistency: Review tracking templates` issues are
  closed, and the first scheduled audit after the last merge
  reports `review-tracking-templates` compliant for all eight.
* `pre-commit run --all-files` passes, and `python3
  scripts/audit-check.py --repo-path . --repo-name development`
  reports the same verdicts as on `41a4c92`.

#### Back brief

Before 2a, back brief Mikal on decisions 1 (`deployment: false`), 2
(the script's comments change, its design does not) and 3 (where
the operator steps are documented): a template that lands in eight
repositories is cheap to write and tedious to re-sync. Before 2c,
show him 2b's record: the three readings from andris are the
evidence that the App path works, and the six pull requests that
follow are opened on that evidence alone.

### Phase 3: move the bypass and enforce it

Planning effort: high, as the master plan set it. Review effort:
high: steps 3a and 3b change who can push to seven default branches,
and a mistake either locks out review marks or leaves the old path
open without anything saying so. Planned on 2026-11-04 against
`9d1301b`, on the branch `bot-bypass-identity-phase-03-enforce`. This
section replaces the three-row sketch the master plan carried for
phase 3; the step briefs below are unchanged in substance.

#### Scope

In: removing `shakenfist-bot` from `sf-can-skip-merge-queue` and
proving both halves of the enforcement (3a); the edits to
`PLAN-workflow-ref-trust.md` that point its open question 1 at this
plan's App and strike #211 from it (3b); the `bypass-actor-identity`
criterion, its spec, its audit page and its tests (3c); closing
#211.

Out: anything about `sfconductor`'s own bypass beyond what open
question 3 settled (the team rule waits on it, decision 3); widening
`AUDIT_READ_TOKEN` so the audit can read `bypass_actors` (#352,
decision 2); narrowing the `shakenfist-k3s-ci-arc` App's
`administration: write` on hunkydory (33fl's k3s CI plan, its phase
5); the push audit (phase 4).

#### What the survey found

Read on 2026-11-04 (Australian Eastern Daylight Time) against the
tree at `9d1301b` and the GitHub API. Every factual premise the
master plan's phase 3 sketch rests on still holds, so nothing in the
sketch was corrected at source. Seven things are worth knowing
before the step briefs are read.

1. **The bypass is exactly two actors on all four rulesets.** andris
   (ruleset 24700229), hunkydory (23805020), kerbside (20252051) and
   ryll (18708684) each bypass `Integration:5538020` (the
   `shakenfist-review-marks` App) and `Team:11722172`
   (`sf-can-skip-merge-queue`), both `always`, and nothing else. So
   3a takes the bot out of the team and the App keeps the only
   automation bypass; 3c's team rule would flag `Team:11722172` on
   all seven (decision 3).
2. **`shakenfist-bot` is already demoted.** It is an organisation
   *member*, not an owner (only `mikalstill` owns the org), and
   carries `write`, not admin, on hunkydory, development and andris
   (spot-checked; 3a re-records all eleven). Open question 5 is
   settled as its default, so 3a's role check confirms nothing
   restored the bot rather than changing anything.
3. **The bot is still in the bypass team.** Membership of
   `sf-can-skip-merge-queue` is `mikalstill`, `shakenfist-bot`,
   `sfconductor`. Removing the bot leaves the two accounts open
   question 3 is about, and the team itself stays a bypass actor.
4. **Phase 2's App path is live on all four key-holders.** andris,
   hunkydory, kerbside and ryll each push `prune-reviews` as
   `shakenfist-review-marks[bot]` (phase 2 record), so phase 2's
   "Order matters" precondition -- phase 3 must not start until those
   four have merged and pushed as the App -- is met.
5. **3c's targets all exist and the check does not.**
   `scripts/audit/checks/github_config.py` carries
   `DeleteBranchOnMerge`; `scripts/audit/registry.py` has `CHECKS`;
   `scripts/tests/test_metadata.py` has `FROZEN_METADATA` and
   `FROZEN_ISSUE_TITLES`; `scripts/tests/test_github_config.py` has
   `CheckTestCase`; `docs/audits/README.md` and
   `docs/audits/merge-queue-config.md` exist. Nothing named
   `bypass-actor-identity` is in `scripts/` or `docs/audits/` yet,
   so 3c adds, never edits.
6. **#352 and #211 are both open.** #352 (a read-only App identity
   for the audit) being open is what keeps 3c on the fallback shape:
   `AUDIT_READ_TOKEN` cannot read `bypass_actors`, so the actor-type
   rules live in the spec's reviewer-confirmed half, not in code
   (decision 2). #211, reopened in step 1a, is still open and 3c
   closes it.
7. **No live ruleset names the admin `RepositoryRole`.** The four
   rulesets bypass only the App and the team, so 3c's instruction to
   "confirm its `actor_id` against a real ruleset GET" cannot be met
   from the fleet. The implementer sources the id another way -- a
   scratch ruleset GET, or GitHub's documented repository-role ids --
   and says which in the commit and the test (decision 4).

**One hazard, not a false premise.** 3b edits
`PLAN-workflow-ref-trust.md`, and an active worktree
(`development-wt-wrt-p3`, branch
`workflow-ref-trust-phase-03-third-party-pinning`) is rewriting that
same file by +315/-32 lines. The four passages 3b edits exist today
-- open question 1's default (~line 225), the #211 residual (~241),
step 2a's `actions` brief (~518) and step 2b's "documented set"
(~504) -- but that branch may move or reword them. 3b re-verifies its
targets at implementation time and lands after that branch has
merged or is confirmed not to touch them (risk 5, decision 5).

#### Decisions

1. **3a is one operator action, not a sub-agent.** Removing a team
   member needs `admin:org`, which no sub-agent carries (as in phase
   1 and the 3a brief). The management session does it with the
   operator and records the result; only the probe half (the
   throwaway rejection workflow) could be a sub-agent, and it is
   cheaper run inline with the operator watching the ruleset.
2. **3c lands on the fallback shape.** #352 is open (survey item 6),
   so `AUDIT_READ_TOKEN` cannot see `bypass_actors`. The criterion
   measures only the `review-marks` environment and its branch
   policy in code; the actor-type rules and the repository-level key
   check are the spec's reviewer-confirmed half, as
   `PLAN-workflow-ref-trust.md` step 2b does it. Phase 1 and Mikal
   (phase 2 decision 8) already settled that #352 does not hold this
   work; it is restated because it shapes every test 3c writes.
3. **3c lands without the team rule.** Open question 3 (sfconductor)
   is unresolved and `Team:11722172` is still a bypass actor on all
   seven, so a team rule would file seven issues this plan cannot
   close. The criterion reports team bypass actors in the spec's
   reviewer-confirmed half without failing on them, and the commit
   message states that and how many repositories it newly fails (the
   prediction: none, if phases 1 and 2 did their job). The team rule
   is a later follow-up, when open question 3 has an outcome, not
   part of this phase.
4. **The admin role's `actor_id` is sourced off the fleet.** No live
   ruleset bypasses the admin role (survey item 7), so the
   implementer confirms the id from a scratch ruleset GET or
   GitHub's documented role ids, not from a fleet ruleset, and
   records which in the commit and the test.
5. **3b runs last and lands after the workflow-ref-trust phase-3
   branch settles.** That branch rewrites the file 3b edits (survey
   hazard). 3b is the cheapest step and the one whose targets most
   need to be stable, so it runs after 3a and 3c, re-reads its four
   target passages against the then-current file, and is held while
   the other branch is still open and touching them. If that branch
   has already repointed open question 1 at the App, 3b confirms it
   and only strikes #211.

#### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Operator step. The App has been a bypass actor since step 1c, and phase 2's definition of done shows it landing. Remove `shakenfist-bot` from `sf-can-skip-merge-queue`, which takes its bypass away on all seven. Its role was already changed in 1b; re-record `repos/shakenfist/<r>/collaborators/shakenfist-bot/permission` for all eleven repositories (Situation's ten and andris) to confirm nothing restored it. Prove both halves. First, a push to `develop` in hunkydory is rejected by the ruleset, once authenticated with `DEPENDENCIES_TOKEN` and once with `RENOVATE_TOKEN`, from a throwaway workflow on a branch, deleted afterwards, built as phase 1's probe ran: on a `push` trigger for its own branch, since `workflow_dispatch` refuses a workflow that is not on the default branch, and on `[self-hosted, vm, debian-13, s]`, whose image has no `gh`, so with `git` and `curl` rather than `gh`. It runs on a branch of hunkydory itself, not of this repository: `DEPENDENCIES_TOKEN` is a repository secret of hunkydory and resolves to nothing here (phase 1's probe found it unset), while `RENOVATE_TOKEN` reaches hunkydory as an organisation secret. Each probe step fails the run if its secret resolves to an empty string, so an unset secret can never pass as a rejection. Each probe pushes an empty commit (`git commit --allow-empty`) on the current tip of `develop`, so an accepted push changes no file. If one is accepted, the bypass is still there: stop, record it from the rule-suite history, open a revert pull request at once, and do not go on to the second half until it is understood. A bypass belongs to an identity, no ruleset names the admin role or `OrganizationAdmin`, and 1b left the bot an admin nowhere, so one repository proves it for all seven. Second, the next `prune-reviews` run in andris, hunkydory, kerbside and ryll lands or finds nothing to do. Record the ruleset JSON's `bypass_actors` for each repository here. |
| 3b | medium | sonnet | none | In this repository, amend `docs/plans/PLAN-workflow-ref-trust.md`: open question 1's default becomes the App from this plan rather than a team of one, with a sentence saying the residual it described is closed; step 2a's brief installs the App on `actions`, adds the key to the `review-marks` environment that phase 1 step 1b already created in `actions` (as an environment secret, never a repository one), and names the App as the only bypass actor; the "documented set" that step 2b's criterion compares `bypass_actors` against is that App. Step 2a's question of whether the audit token sees `bypass_actors` cites this plan's step 1a record (and 1b's, if it re-ran the probe) rather than measuring again. Remove the #211 entry from that plan's Future work and its related-issues list, citing this plan. Touch nothing else in that plan. |
| 3c | high | opus | worktree | **Phase 1 measured the shape (record, 1a and 1b): `AUDIT_READ_TOKEN` sees neither `bypass_actors` nor a repository's secret list, under the security manager role too, so build the fallback shape described at the end of this brief: the check measures the `review-marks` environment and its branch policies only, and the bypass-actor rules and the repository-level key check live in the spec's reviewer-confirmed half, with the actor-type cases below as rows of the spec's table rather than tests of code, until a read identity that sees `bypass_actors` exists (#352).** Add a criterion `bypass-actor-identity` in `scripts/audit/checks/github_config.py`, following `DeleteBranchOnMerge` for the API-call shape, with id `bypass-actor-identity`, its `spec` and its `issue_title` (`Bypass actor identity`). For each ruleset that applies to the default branch and carries a `pull_request` rule, it judges every bypass actor by its `actor_type`, and reports each one that fails. `Team` fails. `RepositoryRole` passes only for the admin role (confirm its `actor_id` against a real ruleset GET rather than assuming it) and fails for any other. `OrganizationAdmin` passes. `Integration` passes only if it is the review-marks App (a module constant holding its id). `DeployKey` fails: a deploy key with write access is an automation credential, like the PATs this plan removes. Any other `actor_type` is an error, never a pass. The admin-role and `OrganizationAdmin` passes rest on 1b having left no automation identity as an owner or an admin, and in particular as an admin of any repository the App is installed on, where it could widen the environment's policy. The check cannot see that, so the spec puts it in its "Required, but confirmed by a reviewer" half. That half also records the residual phase 1 accepted on hunkydory (execution notes, 2026-10-30 18:15): the runner-controller App `shakenfist-k3s-ci-arc` holds `administration: write` there until 33fl's k3s CI plan narrows it at its phase 5, and whoever holds its key could widen hunkydory's `review-marks` policy, read the review-marks key from a branch workflow, and mint push tokens for all four repositories the App is installed on. Separately, in every repository whether or not it has a pull-request ruleset, the check reads `repos/{org}/{repo}/environments/review-marks`. Where the environment exists, it fails unless the policy is exactly open question 4's default-branch policy: `protected_branches` false, `custom_branch_policies` true, and one policy, `type: branch`, named for the default branch with no glob characters. It also fails if `REVIEW_MARKS_APP_KEY` appears in `repos/{org}/{repo}/actions/secrets` (names only), since a repository-level copy is readable from any branch. `AUDIT_READ_TOKEN` cannot list secrets (phase 1's record), so that half moves to the spec's reviewer-confirmed half, beside the organisation-level check, which the audit cannot make either way. A ruleset response without `bypass_actors` is an error, never a pass, as in `PLAN-workflow-ref-trust.md`'s phase 2. A repository with no pull-request ruleset and no `review-marks` environment reports `not_applicable` with that reason. **Step 1b recorded that `AUDIT_READ_TOKEN` cannot see `bypass_actors`, under the security manager role too**, so do not widen the token. Instead, the check measures only the environment and secret half above. The spec moves the bypass list to its reviewer-confirmed half, as `PLAN-workflow-ref-trust.md` step 2b does, and the actor-type tests below become tests of the spec's table rather than of code. Register it in `CHECKS` in `scripts/audit/registry.py`, write `docs/audits/bypass-actor-identity.md` following `docs/audits/README.md`, add its row there, add its lines to `FROZEN_METADATA` and `FROZEN_ISSUE_TITLES` in `scripts/tests/test_metadata.py`, and add pass, fail and not-applicable tests to `scripts/tests/test_github_config.py` using `CheckTestCase` and a stubbed GitHub client, including a team bypass, a non-admin repository role, an `OrganizationAdmin` actor (a pass), a `DeployKey` actor, an unrecognised `actor_type` (an error), a missing `bypass_actors` key, an unknown App, an environment with no branch policy in a repository with no pull-request ruleset, an environment whose policies add a tag policy beside the default branch, one whose branch policy is a wildcard, one with `protected_branches: true` (each a fail), a repository-level `REVIEW_MARKS_APP_KEY`, and a repository with neither a pull-request ruleset nor the environment (`not_applicable`). Before writing the team rule, decide with the operator what `sfconductor`'s bypass becomes (open question 3). If it stays a team, the spec says the check is expected to fail there and why, rather than exempting it in code. But then 3c's first weekly run files seven issues that nothing in this plan can close. So 3c does not land with the team rule until open question 3 has an outcome. Until then, land the criterion without the team rule, reporting team bypass actors in the spec's reviewer-confirmed half, and say so in the commit message. State in the commit message how many repositories it newly fails, including this one, against this prediction. If open question 3 leaves `sf-can-skip-merge-queue` in place for `mikalstill` and `sfconductor`, all seven repositories in Situation fail on the team rule. This repository, actions (until `PLAN-workflow-ref-trust.md` step 2a), sfui and kerbside-client carry only the "Protect default branch history" ruleset, with no `pull_request` rule. They pass on the environment half, because 1b gave each one its policy. So seven newly fail, none of them this one. On the fallback shape, the team rule is not measured, and if 1b and 2b did their job nothing newly fails. |

#### Record

Filled in as the steps run; every cell cites the run, pull request,
command or ruleset GET it came from and the date, and a cell that
could not be read says so. Dates are Australian Eastern Daylight
Time (UTC+11). To capture:

- 3a: the eleven
  `repos/shakenfist/<r>/collaborators/shakenfist-bot/permission`
  reads (write, not admin); `sf-can-skip-merge-queue` membership
  after the removal; both rejection probes on hunkydory's `develop`
  (the `DEPENDENCIES_TOKEN` push and the `RENOVATE_TOKEN` push, each
  refused by hunkydory's ruleset) with their rule-suite ids and the
  deletion of the probe workflow and branch; and each of
  andris/hunkydory/kerbside/ryll's `bypass_actors` after the removal
  (the App, plus the team for the human accounts).
- 3c: how many repositories the criterion newly fails on its first
  weekly run, against the prediction of none; the source of the
  admin-role `actor_id` (decision 4); the audit run that reports the
  new criterion.
- 3b: the workflow-ref-trust pull request or commit this rides
  behind, and which of its four target passages the phase-3 branch
  had already changed.

**3a ran on 2026-11-08 between 13:20 and 14:15 AEDT.**

*Pre-flight, before the removal.* The rule-suite history of all seven
pull-request rulesets over the previous month, which is 1a item 7
re-run on the day the bypass was taken away: in each of the four
repositories the App pushes in, `shakenfist-bot`'s last bypass
predates the App's first, and the three repositories without the App
show no bot bypass at all. Nothing live still depended on the bot's
bypass.

| Repository | Ruleset | Bypasses | By the bot | Last bot bypass | First App bypass |
|------------|---------|----------|------------|-----------------|------------------|
| shakenfist | 2681531 | 66 | 0 | none | none (no App) |
| kerbside | 20252051 | 48 | 37 | 2026-11-03 19:39 | 2026-11-04 06:07 |
| ryll | 18708684 | 74 | 61 | 2026-11-01 08:55 | 2026-11-02 06:21 |
| instar | 20783686 | 4 | 0 | none | none (no App) |
| hunkydory | 23805020 | 42 | 28 | 2026-11-03 10:47 | 2026-11-04 06:46 |
| client-python-k3s | 20595671 | 5 | 0 | none | none (no App) |
| andris | 24700229 | 12 | 2 | 2026-10-30 07:14 | 2026-11-01 11:39 |

The three repositories with no App are bypassed through the team by
`sfconductor` (shakenfist, all 66; client-python-k3s, 3 of 5) and
`mikalstill` (instar, all 4), which is what the team's remaining
membership is for.

*The removal.* `gh api -X DELETE
orgs/shakenfist/teams/sf-can-skip-merge-queue/memberships/shakenfist-bot`.
That endpoint now answers 404 for the bot, and the team's members are
`mikalstill` and `sfconductor`.

*Nothing else moved.* The same set of readings, taken before and after
the removal, differ in exactly one line: the bot's team membership.
`orgs/shakenfist/memberships/shakenfist-bot` is `member`, and
`repos/shakenfist/<r>/collaborators/shakenfist-bot/permission` is
`write`, not `admin`, in all eleven of shakenfist, kerbside, ryll,
instar, hunkydory, client-python-k3s, actions, development, sfui,
kerbside-client and andris. Each of the seven rulesets' `bypass_actors`
is unchanged by the removal: `Team:11722172` on all seven, with
`Integration:5538020` (the App) beside it on andris, hunkydory,
kerbside and ryll. Taking an account out of the team changes who the
team's bypass admits, not the ruleset.

*The rejection probes.* Run 42438929941 in hunkydory, from a throwaway
`bypass-probe.yml` on the branch `bbi-phase3-bypass-probe`: one job on
`[self-hosted, vm, debian-13, s]`, queued 13:31 and run at 13:58 AEDT
(a 27-minute wait for a vm runner, the pool's queue rather than its
boot, as in phase 2's record; then 5 seconds of work). Each step read
its secret, failed the run if it resolved empty, recorded which account
the credential authenticates as, and pushed an empty commit on the tip
of `develop`.

| Secret | Authenticates as | Result | Rule suite |
|--------|------------------|--------|------------|
| `DEPENDENCIES_TOKEN` | `shakenfist-bot` | rejected, `GH013` | 4975726839 |
| `RENOVATE_TOKEN` | `shakenfist-bot` | rejected, `GH013` | 4975727110 |

Both rejections read "Changes must be made through a pull request",
"6 of 6 required status checks are expected" and "Changes must be made
through the merge queue". The probe tells a ruleset rejection from an
authentication failure and would have failed the run on the latter, so
these are the ruleset refusing the bot rather than a token that no
longer works. `develop` is still at `22cd841`, the commit the probe
cloned, so neither push changed a thing. The probe run, the skipped
`prune-reviews` run the branch push also started, and the branch itself
are deleted: `gh run list --branch bbi-phase3-bypass-probe` and
`git ls-remote refs/heads/bbi-phase3-bypass-probe` are both empty.

*The App still lands.* The four key-holders' `prune-reviews` runs
after the removal, dispatched rather than waited for: a dispatch runs
on the default branch, so the job's guard passes and the run is a real
one, and waiting for each repository's own cron would have spread the
proof across a day.

| Repository | Run | Mint step | Outcome |
|------------|-----|-----------|---------|
| andris | 42439145838 | ran | nothing to do |
| hunkydory | 42439148648 | ran | nothing to do |
| kerbside | 42439151631 | ran | pushed `17a31eb..69b378d` as `shakenfist-review-marks[bot]` (350161744), rule suite 4975585417 |
| ryll | 42439154250 | ran | nothing to do |

`Mint the push token` ran in all four, so each read the key from its
`review-marks` environment and minted a token. kerbside had marks to
prune and its push landed on a `develop` that refuses a pull request's
own token, at 13:37 AEDT, after the bot's bypass was gone: that single
push is the proof that the removal took the bot's bypass and not the
App's. The other three had nothing to push, which is the weaker but
still correct outcome the step allows.

**3c, measured locally and then fleet-wide.** Before the merge there
was no scheduled run to cite, so the criterion was measured here.
`python3 scripts/audit-check.py --repo-path . --repo-name development`
on this branch reports `bypass-actor-identity` as a pass, with the
message `The "review-marks" environment admits only the default branch
"main"`, and with the rest of the suite unchanged: 68 criteria, 38
pass, 29 not applicable, 0 error and the one pre-existing
`review-coverage` failure (#247, 227 of 236 files reviewed at HEAD).
So the prediction held locally: nothing newly fails. Fleet-wide, the
first scheduled run after the merge, 42525240642 (queued 2026-11-09
08:26 AEDT, 2026-11-08 21:26 UTC, on `ea741dd`, all 27 jobs
successful), reports `bypass-actor-identity` compliant in 19
repositories and `not_applicable` in five (cloudgood, images,
private-ci, uncalibrated-sextant, visual-digest-rust), nothing
non-compliant, and no `Bypass actor identity` issue filed in any
repository. The compliance page it regenerated is `a0f5319`. The
prediction therefore holds fleet-wide too. The admin role's `actor_id`
is `5`, from GitHub's documented predefined repository base-role ids
(read 1, triage 2, write 3, maintain 4, admin 5), not from a live
ruleset: no ruleset in the organisation bypasses the admin role, so
there was none to read (decision 4). #211 closed with that merge, on
2026-11-08 at 15:06 AEDT: commit `a939aca` carried `Fixes #211`, and
#377's body cites this plan.

**3b ran on 2026-11-09 AEDT**, on the branch
`bot-bypass-identity-phase-03-ref-trust`. It rides behind no
workflow-ref-trust pull request or commit. Decision 5's first
condition was not met -- that plan's phase-3 branch is still unpushed,
at `333ef57` in the worktree `development-wt-wrt-p3` -- so 3b landed
on the second, that the branch is confirmed not to touch its target
passages. `git diff --stat 41a4c92..333ef57` is one file,
`docs/plans/PLAN-workflow-ref-trust.md`, +315/-32, and on that base
the file is byte-identical to `main`. The six hunks cover pre-image
lines 283-295, 445-459, 463-469, 476-481, 524-556 and 1158-1163. None
of 3b's four passages falls inside one, and each is present verbatim
in that branch's copy of the file: open question 1's default (~225),
step 2b's documented set (~505), step 2a's brief (~518) and the two
#211 entries (~1147 and ~1167). The survey hazard counts them slightly
differently -- it names the #211 residual at ~241, which is the
sentence inside open question 1's default paragraph, where this record
names the Future work and related-issues entries instead. All of them
were rewritten, and none of them is in a hunk. The base `41a4c92` is
on `main`, but `333ef57` has never been pushed, so this is the
management session's reading of a local-only branch rather than a
check a later reader can reproduce; the branch has to be pushed before
anyone else can repeat it. The two changes do not overlap at passage
level, but git conflicts on adjacency rather than on passages: that
branch's hunks at 524 and 1158 sit beside passages 3b rewrites, so it
rebases over this change rather than merging cleanly. The edit went
one step past the letter of 3b's brief: as well as making 2b's
documented set this plan's App, it resolved 2b's shape to the
fallback, dropping the `bypass_actors` comparison and the two test
cases that would have exercised it. That follows from decision 2 and
phase 1's measurement rather than from a new judgement -- 2a's own
brief already carried the fallback instruction -- but it settles
another plan's phase 2 shape from here, so it is recorded rather than
left to a diff of the two plans.

#### Execution notes

- 2026-11-04 AEDT: back brief answered. Mikal chose to implement 3c
  this session and to prepare 3a for him to run (it needs `admin:org`
  and the bot PATs, which no sub-agent holds), holding 3b until the
  workflow-ref-trust phase-3 branch lands (decision 5). He confirmed
  3c ships without the team rule while open question 3 is open
  (decision 3). Steps therefore ran out of the table's order: 3c
  first, 3a and 3b to follow.
- 2026-11-04 AEDT: 3c built by one opus sub-agent at high effort. It
  ran in the phase worktree rather than a separate one -- the plan's
  "worktree" isolation guards against contention between steps, and
  3c was the only code step this session, so there was none; the
  agent also had to read this phase section, which lives only on the
  phase branch. It left its work uncommitted and the management
  session reviewed the diff, reproduced the tests (157 pass) and the
  live verdict (`bypass-actor-identity` -> pass on development:
  "admits only the default branch main"), and committed. Two edits
  beyond the deliverable list were kept because a network check must
  appear in both derived sets or their tests fail:
  `audit_snapshot.NETWORK_CHECKS`, and the contract test's expected
  tool-failure set for an empty directory. One interpretive choice
  the brief left open: a repository with a pull-request ruleset but
  no `review-marks` environment is a pass (failing closed, open
  question 4), not a fail. not_applicable is returned from `run()`
  via `skip()`, as the other API checks do, not from `applies()`,
  since the decision needs API data.
- 2026-11-04 AEDT: 3a materials prepared for Mikal (a throwaway
  hunkydory probe workflow and the operator readings); the team
  removal and the two authenticated pushes are his to run. 3b held:
  the workflow-ref-trust phase-3 branch still rewrites the file 3b
  edits.
- 2026-11-08 AEDT: 3a ran, in this session rather than Mikal's own.
  He was back briefed on decisions 1, 3 and 5 and chose to have the
  session run both halves with its own `gh` (which carries
  `admin:org`) rather than run them himself, so decision 1's "the
  management session does it with the operator" became the session
  doing it on his explicit yes. The 2026-11-04 materials were gone
  with that session's scratchpad, so the probe workflow was rebuilt.
  Before the removal, 1a item 7 was re-run as a pre-flight across all
  seven rulesets (record): nothing live still depended on the bot's
  bypass. Afterwards the before and after readings differed in exactly
  one line.
- 2026-11-08 AEDT: two things the probe needed that the 3a brief did
  not say. First, `prune-reviews` in hunkydory triggers on
  `push: branches: ['**']`, so pushing the probe branch started a run
  of it; its job guard (`github.ref == default branch`) skipped it, and
  no other hunkydory workflow fires on an arbitrary branch push, which
  was checked before the branch was pushed. Second, the probe
  distinguishes a ruleset rejection from an authentication failure: a
  revoked or expired PAT is refused too, and would have read as a
  rejection and proved nothing. Both probe steps therefore grep the
  push output and fail the run on an authentication failure or an
  unrecognised reason.
- 2026-11-08 AEDT: 3b still held. The workflow-ref-trust phase-3
  branch is unpushed and unmerged (`origin/main` does not carry its
  two commits), so decision 5's condition has not been met and the
  four passages 3b edits may still move. Phase 3 therefore lands
  without 3b and stays `In progress`; 3b is the whole of what is left.
- 2026-11-08 AEDT: #377's first automated review, on the current head:
  1 fix, 3 document, 4 consider, 2 none. Seven taken. The fix (two
  untested branches of `policy_problems`) was swept rather than
  patched: every branch of the criterion now has a test, and a
  mutation script covering all of them was run once, from the session
  scratchpad rather than the tree: there is no precedent here for
  committing a per-criterion mutation script, and the run is
  reproducible without the file because the mutants are simply each
  guard in `run`, `read_environment`, `confirm_absence` and
  `policy_problems` inverted in turn. Three of the four `consider` items
  were defects in code this phase added and were taken too. The one
  that mattered: a 404 on the environment read meant "absent"
  unconditionally, and GitHub answers 404 both for an environment that
  does not exist and for one the token may not read, so a future
  permission lapse would have reported the whole fleet compliant at
  once -- the exact failure this criterion exists to prevent. The check
  now resolves the 404 against `GET /repos/{org}/{repo}/environments`
  and errors if the listing names the environment or cannot be read.
  Declined: extracting the ~30 lines shared with
  `ReleaseEnvironmentProtection` into common helpers, because the two
  callers deliberately disagree about what a 404 means and the
  extraction would edit a criterion that passes fleet-wide today. The
  duplication did bite once, in the mutation script, where two patterns
  matched both copies; the script now mutates inside the class body.
- 2026-11-08 AEDT: #377's second review: 2 fix, 2 document, 4 consider,
  4 none. Six taken, two declined, one needed nothing. Both fix items
  were fair hits on the previous round's own work: the non-404 branch of
  `read_environment` had no test, which is the branch whose regression
  would re-open the fleet-wide blind spot that round closed, and the
  specification still described the old call order after the calls were
  reordered. The round also caught a false claim in the note above --
  it said the mutation script lived with the round when it lived in a
  session scratchpad -- which is now reworded to say what was mutated,
  so the run is reproducible without the file. Declined twice:
  measuring environment drift from the checkout's `prune-reviews.yml`
  (a behaviour change, not a correction, as in round 1), and turning
  `policy_problems` into a single-value return (a signature change that
  would stop it mirroring `environment_problems`, for no behavioural
  gain). Eighteen tests, sixteen mutants, all killed. Stopping here:
  no fix item is open, and both rounds' items have been about the code
  the previous round added, which is where this reviewer stops being
  informative.
- 2026-11-08 AEDT: two additions beyond 3c, made by the management
  session when it reviewed 3c for landing. The audit page's
  reviewer-confirmed half gained a paragraph recording the team bypass
  as a known exception: the table says a `Team` actor fails, and
  without that paragraph a reviewer reads seven fresh findings rather
  than one known state whose end condition is written down. And two
  branches of the check had no test -- a repository with a
  pull-request ruleset but no environment (the pass the 2026-11-04
  note calls an interpretive choice), and an environment whose
  `deployment_branch_policy` is null -- so they gained one each. Both
  were mutation-checked: inverting each branch fails exactly its own
  test.
- 2026-11-09 AEDT: 3b ran, which was the whole of what phase 3 had
  left. `/next-phase` resolved phase 3 as incomplete for the second
  time; Mikal was offered the fork and chose to run 3b before phase 4
  is planned. Decision 5's hold was released on its "or is confirmed
  not to touch them" clause rather than by the other branch merging
  (record above). One sonnet sub-agent at medium effort made the edit,
  as the row specifies, and the management session corrected two things
  in it: the `review-marks` environment admits the repository's default
  branch, which is `develop` in the four repositories that hold the
  key rather than `main`, and one line ran over the file's wrap width.
  The plan-blockers note `n27` said that branch rewrites the same four
  passages. It does not. The correction was recorded in the tool the
  same day as note `n29`, which carries the hunk evidence and #380;
  `n27` is left standing as the record of what was believed on
  2026-11-08, because it is a note rather than a blocker and holds
  nothing.

#### Risks and mitigations

1. **Removing the bot from the team restores a grant it needed.**
   Open question 5 demoted the bot to write-only, and survey item 2
   confirms it stayed there; its credentials push branches and open
   pull requests, which `write` and the org's `write` base
   permission already allow. 3a re-records all eleven permissions to
   prove no grant was restored. If one was, stop and report.
2. **The bypass is removed but the App's is not proven.** 3a's
   second half reads the next `prune-reviews` run in all four
   key-holders: each must land or find nothing to do, pushing as the
   App. A run that now fails means the removal took the App's bypass
   too, not just the bot's -- stop and restore from the rule-suite
   history.
3. **The rejection probe pushes to a real branch.** It pushes an
   empty commit on the tip of hunkydory's `develop` from a throwaway
   workflow on its own branch, deleted afterwards, and each probe
   step fails the run if its secret resolves empty, so an unset
   secret can never read as a rejection. An accepted push means the
   bypass is still there: stop, open a revert at once, do not go on.
4. **3c's first weekly run files issues this plan cannot close.**
   Only if the team rule lands -- decision 3 keeps it out -- or if a
   repository's environment has drifted. The commit states the
   prediction (none newly fail); a run that files more is a real
   finding about an environment, triaged then, not suppressed.
5. **3b conflicts with the workflow-ref-trust phase-3 branch.** Both
   edit `PLAN-workflow-ref-trust.md` (survey hazard). Decision 5
   sequences 3b last and re-verifies its targets; the check is that
   the four target passages still read as the brief expects before
   3b edits them, and the mitigation is to land after that branch.

#### Definition of done

Every item is checked by the management session from the API, the
tree and the record, not from a sub-agent's summary.

* `gh api
  orgs/shakenfist/teams/sf-can-skip-merge-queue/memberships/shakenfist-bot`
  returns 404 (not a member), and
  `repos/shakenfist/<r>/collaborators/shakenfist-bot/permission` is
  `write` for all eleven repositories.
* A push to a protected default branch authenticated with
  `DEPENDENCIES_TOKEN`, and again with `RENOVATE_TOKEN`, is rejected
  by the ruleset; the rejection is in the rule-suite history, and
  the probe workflow and branch are gone.
* The next `prune-reviews` run in andris, hunkydory, kerbside and
  ryll lands or finds nothing to do, pushing as
  `shakenfist-review-marks[bot]`, and each ruleset's `bypass_actors`
  is the App plus the team.
* `grep -rn 'bypass-actor-identity' scripts/ docs/audits/` shows the
  criterion registered in `CHECKS`, its page in `docs/audits/`, its
  row in `docs/audits/README.md`, and its lines in `FROZEN_METADATA`
  and `FROZEN_ISSUE_TITLES`.
* `python3 -m unittest discover -s scripts/tests -t scripts` passes,
  including every case the fallback shape can test: the compliant
  policy; the fails for no policy, two policies, a tag-only policy, a
  wildcard name, the wrong branch name, `protected_branches` true and a
  null `deployment_branch_policy`; the errors for a policy with no name
  or no type, an unreadable policy list, a cut policy page, a
  non-404 failure reading the environment, an unreadable environment
  listing, a cut environment listing page and a 404 on an environment
  the listing names; the pull-request-ruleset-without-environment pass;
  and the `not_applicable` case. Each is mutation-checked: inverting its
  branch in `BypassActorIdentity` fails a test.
* The actor-type rules the 3c brief enumerates (team, non-admin role,
  `OrganizationAdmin`, `DeployKey`, unknown `actor_type`, a ruleset
  with no `bypass_actors`, an unknown App) and the
  repository-level-`REVIEW_MARKS_APP_KEY` rule are rows of the audit
  page's reviewer-confirmed table rather than tests, because decision
  2's fallback shape keeps them out of code. They become code, with
  tests, when #352 gives the audit a read identity that can see
  `bypass_actors` and a repository's secret names.
* The first scheduled weekly audit after 3c lands reports
  `bypass-actor-identity` with the verdicts step 3a recorded, and
  the count of newly-failing repositories matches the commit's
  prediction.
* #211 is closed from the pull request that lands 3c, with a link to
  this plan.
* In `PLAN-workflow-ref-trust.md`, open question 1's default names
  this plan's App rather than a team of one, and #211 appears
  nowhere in its Future work or related-issues list.
* `pre-commit run --all-files` passes, and `python3
  scripts/audit-check.py --repo-path . --repo-name development`
  reports the same verdicts as on `9d1301b` for the existing checks,
  plus the new `bypass-actor-identity` row.

#### Back brief

Before 3a, back brief Mikal on decision 1 (3a is his operator
action, with the probe run inline), decision 3 (3c lands without the
team rule and open question 3 stays open), and decision 5 (3b
sequenced behind the workflow-ref-trust phase-3 branch). 3a is cheap
to propose and expensive to undo: removing the team membership and
proving the rejection is the gate, so show him each ruleset's
`bypass_actors` before and after. 3c is the large step, and its
shape -- the fallback, no team rule -- is fixed by #352 and open
question 3, so the back brief confirms those have not changed rather
than reopening them.

### Phase 4: push audit

Planning effort: medium, as the master plan set it. Review effort:
medium: the phase changes no code, and its one real risk is an audit
that reads the wrong range and so reports a clean result over an
empty diff. Planned on 2026-11-09 (Australian Eastern Daylight Time)
against `e6e5b31`, on the branch
`bot-bypass-identity-phase-04-push-audit`. This section replaces the
sketch the master plan carried for phase 4, whose central premise the
survey found false.

#### Scope

In: running `PUSH-AUDIT.md` over the seven landings this plan
recorded in this repository; auditing the eight rollout landings in
other repositories against the floor the `plan-push-audit-phase`
block defines, because no per-repository audit exists to cite; the
record of what the audit found; and this phase's own close-out.

Out: re-running six other repositories' runbooks, which the block
forbids ("a runbook is written for one repository's blast radius");
fixing what the audit finds, which lands as its own pull request
after this one merges; the deferrals already in Future work (#352,
the team rule behind open question 3, narrowing
`DEPENDENCIES_TOKEN` and `RENOVATE_TOKEN`), which are recorded
deferrals rather than findings; and `tools/review-tracking.sh`'s
drift from its template, which predates the plan (survey item 7).

#### What the survey found

Read on 2026-11-09 AEDT against the tree at `e6e5b31` and the GitHub
API. The sketch for this phase was three paragraphs, and one of them
was wrong; it is corrected at source rather than only here.

1. **No rollout pull request was push-audited, so there is nothing
   to cite.** The sketch said the step 2b and 2c pull requests are
   "audited there as part of landing it" and that "this phase cites
   those audits rather than re-running them". For each of andris#65,
   andris#66, hunkydory#146, ryll#677, kerbside#693, actions#233,
   sfui#66 and kerbside-client#15, `gh pr view <n> --repo
   shakenfist/<r> --json body,comments` mentions no push audit at
   all. The convention in `plan-push-audit-phase` was not followed
   when those pull requests landed, and nothing can now be cited for
   them. Decision 2 says what this phase does instead.
2. **kerbside-client has no runbook.** A read of
   `repos/shakenfist/<r>/contents/PUSH-AUDIT.md` answers 404 for
   kerbside-client and returns a file for andris, hunkydory, ryll,
   kerbside, actions and sfui. So even in principle
   seven of the eight could have been audited and the eighth could
   not.
3. **Every rollout copy is byte-identical to the template this
   repository audits.** `template-resync status review-tracking`
   against `origin/main` reports actions, andris, hunkydory,
   kerbside, kerbside-client, ryll and sfui all `in sync` on
   `.github/workflows/prune-reviews.yml` and
   `tools/ci-prune-reviews.sh`, which are the two files every
   rollout pull request carried. The content of those eight landings
   is therefore the template, which phases 2a and 2b of this plan
   landed here and which wave 1 and wave 2 read directly.
4. **All seven landings recorded in this repository are merge
   commits**, so each reads as `<sha>^1..<sha>` with no caret
   ambiguity:

   | Phase | Range | Files | Diff |
   |-------|-------|-------|------|
   | 1 | `2a24d00^1..2a24d00` (#348) | 3 | +804 -65 |
   | 2a | `9f080cd^1..9f080cd` (#354) | 10 | +852 -187 |
   | 2 (rollout) | `b3ff906^1..b3ff906` (#356) | 3 | +45 -23 |
   | 2 (proxy) | `55f554e^1..55f554e` (#357) | 5 | +59 -6 |
   | 2 (record) | `9d1301b^1..9d1301b` (#368) | 1 | +38 -6 |
   | 3a and 3c | `e460a2b^1..e460a2b` (#377) | 9 | +1090 -24 |
   | 3b | `38f15f1^1..38f15f1` (#380) | 2 | +122 -47 |

   Nineteen distinct paths across the seven, which decision 1 uses
   to build the net-effect diff. The count read seventeen when this
   phase was planned; 4a measured it again and it is nineteen.
5. **Phase 1 landed documentation only**, as the sketch said:
   `2a24d00` touches `docs/consistency-audits.md`,
   `docs/plans/PLAN-bot-bypass-identity.md` and
   `docs/plans/index.md`, and nothing else. 3a landed no code
   either, but it shares `e460a2b` with 3c, which landed the
   criterion, so the two are audited as one range rather than
   separately.
6. **`PUSH-AUDIT.md` is as the sketch assumes.** It carries "How to
   use this runbook" with the `AUDIT_RANGE` rules the sketch cites,
   a mechanical wave 1, and a wave 2 of four independent sub-agents:
   2a code quality and 2b test review and 2c documentation review at
   sonnet and medium effort, 2d security review at opus and high
   (the runbook's own `Model` and `Effort` rows). It also warns, at
   length, that a brief handed to a sub-agent with
   `${AUDIT_RANGE:-origin/main...HEAD}` left in it expands to the
   default in that agent's shell, which against landed work is an
   empty diff that reads as a clean review.
7. **One `template-resync` report is not a finding.** That same
   status run says this repository is "1 of 3 off:
   tools/review-tracking.sh differs" from its own template. Both
   copies last changed in `3d50a6b` (2026-10-24), before phase 1
   landed; no range in item 4 touches the file; the difference is
   comment prose only; and the `review-tracking-templates` criterion
   reports development compliant on the current compliance page. It
   is outside this plan and no issue is filed for it.

#### Decisions

1. **Wave 1 runs once per range; wave 2 reads all seven ranges and a
   net-effect diff.** The `plan-push-audit-phase` block requires the
   accumulated diff of every phase, "not the diff of the last phase
   alone", because the interesting defects are what the phases did to
   each other. After merging there is no single range that spans the
   plan without also spanning unrelated work, so wave 2 is given both
   halves: the seven per-range diffs, which keep each change
   attributable, and one net-effect diff restricted to the nineteen
   paths the plan touched,
   `git diff 2a24d00^1..e6e5b31 -- <the nineteen paths>`, which shows
   the state those files ended in. A defect that only exists once two
   phases have landed appears in the second.
2. **The eight out-of-repository landings are audited here against
   the block's floor, not by running six runbooks.** Survey items 1
   to 3: there is no audit to cite, the convention was missed at
   landing time, and borrowing another repository's runbook is
   forbidden. Re-running six runbooks now would audit six
   repositories' own histories rather than this plan's change, and
   the change itself is two files that `template-resync` proves
   byte-identical to the template audited here. So this phase applies
   the five-item checklist in `plan-push-audit-phase` to those eight
   landings, cites the byte-identity check and each repository's
   first `prune-reviews` run from phase 2's record as the behavioural
   proof, and records the deviation plainly. This is the decision a
   reviewer is most likely to disagree with, and the counter-argument
   is real: the block says those pull requests are audited in their
   own repositories, and this phase is choosing a floor instead of
   the thing the convention asked for.
3. **The missed audits are recorded as a deviation, not filed as an
   issue.** They are this plan's own omission rather than a problem
   that predates it, so the record names them; filing an issue to
   audit eight already-merged template copies would create work
   nobody will do against a change `template-resync` already
   verifies continuously, through the `review-tracking-templates`
   criterion.
4. **Findings land in a follow-up pull request.** The block and the
   `plan-phase-landing` block agree: this phase closes itself out,
   and where it finds something, the fix lands afterwards in a pull
   request that records this phase's merge commit and marks the plan
   `Complete`. Where it finds nothing, this phase's own pull request
   sets `Status` to `Complete` with no `Merged` cell, which is the
   one row permitted to omit one.
5. **Wave 2's briefs carry concrete ranges, substituted by the
   management session.** Survey item 6: the runbook's own warning.
   Each brief names its ranges literally, and every agent is required
   to report the insertion and deletion totals it measured. A report
   whose totals do not match the ranges is re-run rather than
   triaged.

#### Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | opus | none | Management session, inline, no sub-agent: wave 1 of `PUSH-AUDIT.md`. `git fetch origin` first, then run every wave 1 command once per range in survey item 4's table, with `AUDIT_RANGE` exported to that range for each pass, plus `pre-commit run --all-files` and `python3 -m unittest discover -s scripts/tests -t scripts` once on the branch. Record each command's result per range in a table, not as a summary: a grep that matched nothing is a result. Wave 2 is only worth running if wave 1 passes, so stop and report if it does not. |
| 4b | medium | sonnet | none | Section 2a of `PUSH-AUDIT.md`, code quality, read-only. Substitute the seven concrete ranges from survey item 4 and the net-effect diff from decision 1 into the brief; do not leave `${AUDIT_RANGE:-origin/main...HEAD}` in it. Report the insertion and deletion totals measured per range. |
| 4c | medium | sonnet | none | Section 2b of `PUSH-AUDIT.md`, test review, read-only, with the same range substitution and the same totals requirement. The tests this plan added are `scripts/tests/test_github_config.py`'s `BypassActorIdentityTest` (eighteen cases) and `scripts/tests/test_ci_prune_reviews.py`'s changes; the question is which properties would survive a regression, not whether the suite passes. |
| 4d | medium | sonnet | none | Section 2c of `PUSH-AUDIT.md`, documentation review, read-only, same substitution and totals. In scope: `docs/audits/bypass-actor-identity.md`, `docs/audits/README.md`, `docs/code-review-tracking.md`, `docs/consistency-audits.md`, `templates/review-tracking/README.md`, this plan and `PLAN-workflow-ref-trust.md`. The specific question this plan raises is whether any fact about the App, the environment, the key or who pushes is stated differently on two pages. |
| 4e | high | opus | none | Section 2d of `PUSH-AUDIT.md`, security review, read-only, same substitution and totals. This plan moved a bypass identity, so the brief adds: whether anything the diff landed lets a non-default-branch workflow read `REVIEW_MARKS_APP_KEY` or mint a token, whether any token value, key or private hostname entered the repository, and whether the criterion added in 3c can report compliant when it cannot actually read what it claims to measure. |
| 4f | medium | opus | none | Management session, inline: the five-item checklist in the `plan-push-audit-phase` block applied to the eight out-of-repository landings in phase 2's rollout table (decision 2). For each: the form of the recorded landing, whether anything it added runs unattended and reports its own failure, that no secret or private hostname entered it, that nothing it removed has a consumer left, and whether a broken change fails closed. Cite `template-resync status review-tracking` for byte-identity and each repository's first `prune-reviews` run from phase 2's record for behaviour. One verdict per item per repository, or one sentence saying why an item does not apply. |
| 4g | medium | opus | none | Management session, inline: the record and the close-out. Write what each wave found into the Record below, including "nothing" where that is the result, which the block says is worth one sentence. Then set this phase's `Status` to `Complete` in the Execution table and the plan's row in `docs/plans/index.md`, with no `Merged` cell (decision 4), and record the deviation in decision 2 and the open deferrals so the next reader finds them. |

#### Record

Read on 2026-11-09 (planning) and 2026-11-11 (execution) AEDT against
this branch, whose base `e6e5b31` is the endpoint every range below is
measured to. Nothing that landed on `main` between `e6e5b31` and the
audit touches any of the plan's nineteen paths -- `git log
e6e5b31..origin/main` restricted to them is empty -- so the pinned
endpoint is still the state the plan left behind, and the audit is not
reading a stale tree.

**Wave 1 (4a).** `git fetch origin` ran first. Each of the runbook's
fourteen grep checks then ran once per range, with the range written
into the command rather than left to a variable, from one generated
script holding the seven ranges as a literal list. The matrix below
holds one cell per range per check -- the same coverage as a row per
range per command, in a form a reader can scan -- and each cell is the
number of output lines that check produced. A zero is a result: the
check ran and matched nothing.

| Range | >120 | >800 | imp | compl | spec | froz | title | retd | blk | blkv | todo | supp | plan | docs |
|-------|------|------|-----|-------|------|------|-------|------|-----|------|------|------|------|------|
| `2a24d00^1..2a24d00` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| `9f080cd^1..9f080cd` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 |
| `b3ff906^1..b3ff906` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `55f554e^1..55f554e` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| `9d1301b^1..9d1301b` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `e460a2b^1..e460a2b` | 0 | 2 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| `38f15f1^1..38f15f1` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |

The columns, in the runbook's order: added Python lines over 120
characters; touched source files over 800 lines; added `import` or
`from` lines; added lines in the generated compliance page; a
generated block or status table in a criterion spec; the frozen
issue-title list; `issue_title` in a check; the retired-title list;
shared-block files touched; shared-block version headers added; TODO,
FIXME, HACK or XXX; new `noqa` or `type: ignore`; plan references
added outside markdown; and documentation touched at all, which warns
when it is zero and never was.

`pre-commit run --all-files` passes on the branch: actionlint over the
workflows and over the shipped templates, the template lint,
shellcheck, flake8, skillsaw, the audit package and script tests, and
the review tracking tests, every hook `Passed`. `python3 -m unittest
discover -s scripts/tests -t scripts` runs 2545 tests in 65s, `OK`.

Two cells are not zero, and both were looked at rather than accepted.
In `e460a2b^1..e460a2b`, the file-length check names
`scripts/tests/test_github_config.py` at 1386 lines and
`scripts/audit/checks/github_config.py` at 964 -- both past the
`source-file-size` block's 800-line "ask the question" threshold and
well short of the 1500 that wants a stated reason, which is what the
check exists to surface; 4b's judgement on them is below. The same
range adds one `issue_title`, `'Bypass actor identity'`, which is a
new criterion's title rather than a rename, so it orphans nothing. The
frozen-list check reports zero there because its pattern catches a
renamed or removed entry and not an added one, so the pairing was read
by hand instead: the check's `issue_title` and
`scripts/tests/test_metadata.py`'s `'bypass-actor-identity': 'Bypass
actor identity'` are the same string, and the fleet-wide idempotency
key is therefore intact.

One zero is worth a sentence too, because it is the surprising one.
The added-import check reports nothing in `e460a2b^1..e460a2b`, the
range that added a criterion, its registration and eighteen test cases
across nine files. It is a true zero rather than a grep that matched
the wrong thing: the check and its tests went into
`scripts/audit/checks/github_config.py` and
`scripts/tests/test_github_config.py`, which both already existed, and
that module already imports everything the new check uses -- `json`,
`re`, `subprocess`, `urllib.parse`, `audit.scope`, and `Check` with
`ToolFailure`. The criterion adds no dependency, which is what the
check is there to notice.

**Wave 2 (4b to 4e).** Four read-only agents, run in parallel because
none of them writes to the tree. Every brief named its seven ranges
literally and carried the net-effect diff as a written-out command; no
brief, as sent, contained the name of the range variable, which is the
failure the runbook warns about at most length. Each agent was
required to report the insertion and deletion totals it measured. All
four matched survey item 4 range for range; 4b and 4e matched the
nineteen-path net-effect total as well, and 4c matched the narrower
test-and-script net effect it was given. None was re-run.

| Step | Section | Model | Effort | Totals | Findings |
|------|---------|-------|--------|--------|----------|
| 4b | 2a code quality | sonnet | medium | all 7 ranges and the net effect matched | 0 blocking, 3 advisory |
| 4c | 2b test review | sonnet | medium | all 7 ranges matched; net effect over the 6 test and script paths, 6 files +521 -53 | 0 blocking, 3 advisory (one per surviving mutation) |
| 4d | 2c documentation | sonnet | medium | all 7 ranges matched | 0 blocking, 1 advisory |
| 4e | 2d security | opus | high | all 7 ranges and the net effect matched | none at any severity |

The net-effect diff is `git diff 2a24d00^1..e6e5b31` restricted to the
nineteen paths: 19 files, +2977 -300. 4d's documentation scope gained
`.claude/skills/review-tracking-adoption/SKILL.md`, which step 4d's
brief in the step table omits and which phase 2a changed; the step's
own list was otherwise followed.

**What the audit found.** Six findings, none blocking, all in work
this plan added. They are listed in the order a reader should care
about them, each verified in this session against the tree rather than
taken from an agent's report, and all six land in the follow-up pull
request under decision 4.

1. **The specification states a fact the plan's own measurement
   contradicts.** `docs/audits/bypass-actor-identity.md` says, of the
   `sf-can-skip-merge-queue` team bypass, that `sfconductor` "pushes
   to the default branches of shakenfist, ryll and client-python-k3s
   through it". Two things are wrong with that sentence. The
   repository list does not match either measurement in this plan:
   phase 1's bypass table has seven rows and five non-zero
   `sfconductor` cells (shakenfist 52, kerbside 7, ryll 1, instar 1
   and client-python-k3s 2, with andris and hunkydory at zero), so it
   names two repositories the specification leaves out, and phase
   3a's pre-flight names two for the no-App set, "shakenfist, all 66;
   client-python-k3s, 3 of 5", with ryll listed among the repositories
   that hold the App. And the verb is wrong: phase 1 records that
   "`sfconductor`'s bypasses are pull request merges that skip the
   queue", not pushes to a default branch. The fix is to drop the list
   and the verb in favour of what was measured, or to quote the table.
   Introduced by `e460a2b`; the file is new in that range. It leads
   because it is a published specification stating a measured fact
   wrongly, which is the kind of defect this audit exists to find. It
   carries no human review mark yet -- the page is in scope for
   whole-file review and has no `REVIEWS.md` row, having been added on
   2026-11-08 -- so the follow-up's edit stales nothing, and fixing it
   before anyone reads it for a mark is strictly cheaper than fixing
   it after.

2. **Three properties of the new criterion are not pinned by its
   tests.** `BypassActorIdentityTest` has eighteen cases and the suite
   passes, but three single-edit mutations of
   `scripts/audit/checks/github_config.py` leave all 133 tests in
   `test_github_config.py` passing. Each was reproduced independently
   in this session on a `git archive` copy, never in the worktree.
   Each consequence below is what the mutated code would do rather
   than what the audit does today: the shipped `GLOB_CHARACTERS` is
   `*?[]` and the shipped rule test admits only `pull_request`, so
   none of this is a live mis-report on the compliance page. Narrowing
   `GLOB_CHARACTERS` from `*?[]` to `*` survives, and under that
   mutation a policy named `develop?` or `dev[a-z]` would pass
   unnoticed, because the only wildcard case is a policy named
   `develop*`.
   Dropping the `protected_branches is not False` half of the policy
   condition survives, because `test_protected_branches_true_fails`
   also sets `custom_branch_policies` to False and the other half
   catches it, leaving True with True unexercised. And widening the
   rule-type test from `pull_request` to also admit `merge_queue`
   survives, because no fixture reaches the rules read with a
   merge-queue rule and no pull-request rule: the two
   environment-absent cases answer `[]` and `[{"type":
   "pull_request"}]`, built by hand, and the `answers()` helper that
   does default to both rule types is only used by tests that take the
   environment-present path, which never reads the rules at all. A
   default branch with a merge-queue rule and no pull-request rule,
   with no environment, is therefore untested, and would be reported
   as protected rather than skipped. The three are
   one class of gap -- each fixture carries the whole happy-path
   shape, so a predicate weakened to accept a superset is not caught
   -- and the fix is three cases, not three rewrites.

3. **The criterion decides not-applicable in `run()` rather than in
   `applies(repo)`.** `docs/consistency-audits.md` line 471 asks for
   the applicability test in `applies(repo)`, and the sibling checks
   in the same module do that. Here the verdict needs the branch-rules
   API call, so moving it would mean calling that endpoint twice or
   caching it; the reasonable resolution is to leave it where it is
   and say why in a line of comment. Advisory.

4. **Two touched files are past the length threshold.**
   `scripts/audit/checks/github_config.py` is 964 lines, up 200 from
   764 on 211 added and 11 removed in `e460a2b`, and
   `scripts/tests/test_github_config.py` is 1386, up 195 from 1191.
   Both are over 800 and under 1500, so the block asks the
   question rather than wanting an answer. A seam exists and is the
   obvious one: one check and its tests per module. Advisory, and a
   question rather than a defect.

5. **The mint-step tests assert on exact YAML text.** The
   `test_the_push_token_is_minted_*` cases in
   `scripts/tests/test_ci_prune_reviews.py` match literal strings
   including indentation rather than parsing the workflow, so
   reflowing the YAML breaks them without any behaviour changing. They
   do cover the properties that matter -- no `owner` or `repositories`
   input, no `app-id` left in the clear, the secret named exactly
   twice -- so this is about their durability, not their reach.
   Advisory.

6. **Security found nothing.** 2d looked for a privileged trigger, a
   widened `permissions:`, a token in a command line or a file,
   attacker-controlled text reaching a shell or `gh`, a template
   weakness propagating fleet-wide, a change to the issue-filing path,
   and a path built from external data; none of those classes is
   touched by any range. `review-marks` is named by exactly one
   workflow in the fleet and its byte-identical template; the triggers
   are `push`, `schedule` and `workflow_dispatch`, with no
   `pull_request`, `pull_request_target` or `workflow_run` anywhere,
   so the fork and privileged-trigger classes do not arise. The token
   is minted per run, repository-scoped with no `owner` or
   `repositories` input, `contents: write` only, from an action pinned
   to a commit sha, and reaches `git` solely through a config value
   rather than a command line. Every ambiguity in the criterion is an
   error rather than a verdict, including the one that matters most: a
   404 on the environment is resolved against the environment listing,
   and a listing that names the environment, or that does not answer,
   raises rather than reporting absence -- which is the "token
   regressed, whole fleet green" failure this criterion exists to
   prevent. Every added and removed line was scanned for key, token,
   JWT and cloud-credential shapes, for added e-mail addresses, and
   for RFC1918 addresses and private hostnames, with no hits: 3368
   lines across the seven ranges and 3277 in the net-effect diff, both
   reconciling with survey item 4's table and with the net-effect
   total above.

**Declined in writing.** Five things were raised and are not findings
against this change. The criterion does not measure a ruleset's
`bypass_actors` at all, which 2b and 2d both noticed and the
specification states twice as a deliberate limit: the audit's read
token cannot see that field, so actor types are confirmed by a
reviewer instead. The runner-controller App `shakenfist-k3s-ci-arc`
holding `administration: write` on hunkydory, which could widen that
environment's policy, is already recorded as an accepted residual in
the specification (closed 2026-11-29; the specification now carries
the check that it has not come back); the plan raised what it is worth
without creating it. `GET /rules/branches/<branch>` omits rules the caller can bypass,
so the pass-versus-not-applicable split on one path depends on the
read token holding no bypass -- both outcomes there are non-failing,
so it cannot produce a false compliant on the dangerous side.
`tools/review-tracking.sh`'s drift from its template predates the
plan, as survey item 7 recorded. And `ci_workflows.py` and
`packaging.py` being over 1500 lines is backlog that no range in this
plan touches.

**The out-of-repository floor (4f).** Decision 2's floor, the
five-item checklist in the `plan-push-audit-phase` block, applied to
the eight landings in phase 2's rollout table that are in other
repositories. The columns are the block's items in order.

| Landing | 1 form | 2 unattended | 3 secrets | 4 consumers | 5 fails closed |
|---------|--------|--------------|-----------|-------------|----------------|
| andris#65, `dcdee41` | merge, 2 parents | pass | pass | pass | pass, demonstrated |
| andris#66, `d7f6d42d` | merge, 2 parents | pass | pass | pass | pass |
| hunkydory#146, `a901d7a9` | merge, 2 parents | pass | pass | pass | pass |
| ryll#677, `c3253fa5` | merge, 2 parents, bundled | pass | pass | pass | pass |
| kerbside#693, `d96b2a25` | merge, 2 parents | pass | pass | pass | pass |
| actions#233, `ff0edf18` | merge, 2 parents, bundled | pass | pass | pass | pass |
| sfui#66, `e902e7aa` | merge, 2 parents, bundled | pass | pass | pass | pass |
| kerbside-client#15, `3837549f` | merge, 2 parents | pass | pass | pass | n/a |

**Item 1, the form of the landing.** All eight `Merged` cells hold a
commit that `gh api repos/shakenfist/<r>/commits/<sha>` reports with
two parents, so each reads as `<sha>^1..<sha>` with no caret
ambiguity, and none of them records a branch commit where a merge
belongs -- the mistake the block warns about and an earlier plan's
audit found. andris#65's cell carries two extra shas, `eb5278f` and
`003665c`; both are single-parent commits on the branch, and the
`Merged` sha `dcdee41` is the merge, so the record is right and the
parenthetical is context. Three landings bundled unrelated work:
ryll#677 came in with consistency fixes touching seven files,
actions#233 and sfui#66 each with a Renovate workflow change. Their
recorded range is therefore wider than this plan's change, which is
worth knowing before anyone audits those ranges as if they were this
plan's. kerbside#693's merge commit returns no file list from the
commits endpoint, so its two files were read from
`repos/shakenfist/kerbside/pulls/693/files` instead.

**Item 2, unattended work reporting its own failure.** The workflow
each landing installs runs on a push to the default branch, on a daily
`schedule` at 04:23, and on `workflow_dispatch`. It carries no
`continue-on-error`, so a failure is a red run against the commit that
caused it and on the repository's Actions tab, and nothing pages
anyone. That it is enough is not an assumption here: andris's first
run, 41183486988, answers `failure` from the API today, and the plan's
own phase 2 record shows that failure being found and fixed by
andris#66 within a day. The daily consistency audit is the backstop,
since marks going stale unnoticed is what its review-coverage
criterion measures.

**Item 3, no secret or private hostname.** The two files are
byte-identical to the template audited in wave 1 and wave 2, where
every added and removed line was scanned for credential shapes with no
hits.
Neither file contains an RFC1918 address, a `.home`, `.local` or
`.internal` name, or any hostname: the only identifiers in them are
secret and variable names, which is what a workflow is supposed to
hold. The runner is selected by the labels `self-hosted, vm,
debian-13, s`, which name a pool rather than a host.

**Item 4, nothing removed has a consumer left.** Six of the eight
landings remove the same line, `PUSH_TOKEN: ${{
secrets.DEPENDENCIES_TOKEN || github.token }}`, replacing the bot's
personal access token with the App token and a `github.token`
fallback; andris#66 is the small re-sync that followed andris#65, and
kerbside#693's patch was read through the pull request's file list.
The grep the block asks for, rather than the assumption: `gh search
code --owner shakenfist "DEPENDENCIES_TOKEN"` returns no
`prune-reviews.yml` in any repository, so no copy of the workflow
still asks for the secret. The secret itself keeps six live consumers
in three repositories -- `code-formatting.yml` in shakenfist and
client-python, `pin-indirect-dependencies.yml` in shakenfist and
kerbside, and `functional-tests.yml` and `sync-external-docs.yml` in
shakenfist -- which is the narrowing this plan deferred rather than a
loose end it left. The search indexes default branches and can lag,
which is the limit of that evidence.

**Item 5, a broken change fails closed.** None of the eight landings
touches a release, package or image path; what the change publishes is
a commit of review marks to the default branch. A broken one pushes
nothing rather than pushing something wrong: the mint step is guarded
on the key being present, the fallback is `github.token`, and a
refused push leaves the branch as it was. That is demonstrated rather
than argued -- andris#65's first run failed at the token step and the
plan's record reads "none: nothing pushed". kerbside-client#15 is
marked not applicable because that repository keeps the `github.token`
path and mints nothing, so there is no failure mode of this change to
fail closed on.

**The deviation, recorded as decision 2 requires.** The
`plan-push-audit-phase` block says a phase landing in another
repository is audited there and cited here. That did not happen for
any of the eight: `gh pr view` on each of andris#65, andris#66,
hunkydory#146, ryll#677, kerbside#693, actions#233, sfui#66 and
kerbside-client#15 mentions no push audit in its body or comments, and
kerbside-client has no `PUSH-AUDIT.md` to have run, so even in
principle seven of the eight could have been audited and the eighth
could not. The convention was missed when those pull requests landed,
and nothing can now be cited for them. What was done instead is the
floor above, plus the byte-identity proof: `template-resync status
review-tracking`, run on 2026-11-11 against `origin/main` at
`bcd768d`, reports actions, andris, hunkydory, kerbside,
kerbside-client, ryll and sfui all `in sync` on
`.github/workflows/prune-reviews.yml` and `tools/ci-prune-reviews.sh`,
so the content of those eight landings is the template that wave 1 and
wave 2 read directly here; and each repository's first `prune-reviews`
run, recorded in phase 2's rollout table with the push actor it
produced, is the behavioural proof. The counter-argument stands as
decision 2 stated it: a floor was chosen where the convention asked
for a runbook. Mikal was back briefed on exactly that on 2026-11-11
and confirmed the floor, the byte-identity proof, and recording this
as a deviation rather than filing an issue for it.

**Still open after this phase.** Four things this plan deferred rather
than finished, none of them a finding of this audit: #352, a read-only
App identity for the audit's own reads; the team rule behind open
question 3, which is what `sfconductor` should push with; narrowing
`DEPENDENCIES_TOKEN` and `RENOVATE_TOKEN`, whose six remaining
workflow consumers item 4 above names; and reading the bot's token
list. All four were Future work entries, and the first three still
are; the token list widened the third to two more non-expiring
classic tokens, ryll's `HOMEBREW_TAP_TOKEN` and kerbside-patches'
`DAILY_REBASE_TOKEN`. The token list was also phase 1's one record
cell pending an operator paste, and a plan blocker; it was in
Future work as well because that is what retirement reads, and a
deferral recorded only in the body of a plan goes with the plan's
files when they are deleted. That cell was filled on 2026-11-15
AEDT and plan-blocker b9 cleared with it. The one thing the list
turned up that needed action at once, an unmatched classic
`audit_token`, was revoked at 09:22 AEDT the same day (#404), so
nothing of that deferral remains open.

This phase closes itself out, so it sets its own `Status` to
`Complete`. Its `Merged` cell is empty in this pull request for the
ordinary reason rather than the special one: a phase cannot record its
own merge commit. The `plan-phase-landing` block's permission to leave
that cell empty for good belongs to an audit that finds nothing, where
there is no carrier; this one found six things, so the follow-up pull
request that fixes them is the carrier, and it fills the cell and
marks the plan `Complete`.

**What the follow-up fixed.** This pull request is that carrier.
Finding 1: the specification now states what was measured, and
attributes it where it was measured -- `sfconductor`'s bypasses are
pull request merges that skip the queue rather than pushes to a
default branch, in five of the seven repositories, with `mikalstill`'s
counted but not classified -- and it gives the date the rule-suite
history was read, 2026-10-29, which is before the team's automation
member was removed. Finding 2: three cases in
`BypassActorIdentityTest`, one per surviving mutation, each mutation
re-run on a copy of the tree and now failing the case written for it;
the wildcard case covers `?`, `[`, `]` and a bracket expression beside
the asterisk the shipped case already covered. Finding 3: a paragraph
in `run()`'s docstring saying why the applicability test is there
rather than in `applies(repo)`, which is that answering it needs the
same two reads the verdict needs, and a sentence naming that exception
in `docs/consistency-audits.md`, where the convention is stated and
where the next author will otherwise read the check as breaking it.
Finding 5: the mint-step assertions now match a key and its value at
any indentation, with parent and child matched together where the
nesting is the claim; the exact allowed `PUSH_TOKEN` line is struck
out before the sweep for a token in the wrong step, and only from the
step entitled to carry it. Finding 6 asked for nothing, being the
security pass's nil return.

This pull request's own review then found four things in those fixes,
all of them taken: the strike-out ran on both steps, so the allowed
line copied into the fetch step would have passed; the specification
generalised `sfconductor`'s verb to `mikalstill` as well; the
indentation class was `\s`, which matches a newline and so would have
admitted a key at column zero; and the mirror of finding 2's policy
case was still unpinned, so one half of that condition held the other
up. Six mutations of the template and four of the criterion are now
killed between them, and a test re-runs the mint-step assertions
against a copy of the template with every line's indentation doubled,
so the durability those assertions claim is checked rather than
promised.

A second round raised nine advisory items and no blocking one, and
they were taken too: the strongest were that two assertions claimed a
whole block where the pattern matched only its first child, so a
second entry under the job's `permissions` would have passed unread,
and that an input matched anywhere in the mint step would have passed
had it moved from `with:` to the step's `env:`, where it does nothing
-- which for `permission-contents` means a token carrying everything
the App can do. Twelve mutations are killed after that round, the
wildcard cases are derived from `GLOB_CHARACTERS` rather than listed
beside it, and the applicability exception in
`docs/consistency-audits.md` is stated as a line about cost rather
than as the one criterion that may take it.

Finding 4 is answered rather than fixed, which is what a question
gets: neither file is split. Both are over the 800 lines that ask the
question and well short of the 1500 that wants a reason, and the seam
-- one check and its tests per module -- would scatter checks that
share this module's GitHub helpers across files. The two files past
1500 lines are backlog no range in this plan touches, as the declined
list above says.

#### Execution notes

- 2026-11-09 AEDT: planned, and phase 3 closed out in the same
  branch's first commit.

- 2026-11-11 AEDT: back brief answered. Decision 2 stands -- the floor
  plus the byte-identity proof, not six runbooks after the fact -- and
  so do decisions 3 and 4. This session was given permission to push
  the branch and open the pull request without asking again, so it
  did.

- Wave 1's record is a matrix of range against check rather than one
  row per range per command. It holds the same cell for every pair; a
  ninety-eight-row list would hold no more and be read by nobody.

- Survey item 4 undercounted the paths the plan touches. It said
  seventeen; `git diff --name-only` over the seven ranges, sorted
  unique, is nineteen. Corrected at the source, with the old count
  named so a reader who saw it is not left wondering. The net-effect
  diff was built from the measured nineteen, so nothing downstream
  read the wrong number.

- Step 4d's brief in the step table omits
  `.claude/skills/review-tracking-adoption/SKILL.md`, which phase 2a
  changed and which is documentation. It was added to that step's
  scope rather than left out.

- Four claims reached the record before being derived, and the two
  review rounds on this phase's own pull request caught three of them.
  2d gave the size of its credential scan as 4160 diff lines, which
  reconciles with nothing here: the seven ranges hold 3368 added and
  removed lines and the net-effect diff 3277. 2a gave the growth of
  `scripts/audit/checks/github_config.py` as 222 lines, where `git
  diff --numstat` says 211 added and 11 removed, so 200 net from 764.
  The record then explained one surviving mutation by saying the
  environment-absent fixture carries both rule types, which it does
  not: that default belongs to a helper only the environment-present
  tests use. And finding 1 said the specification carries a human
  review mark, where `REVIEWS.md` has no row for a page added on
  2026-11-08. Two came from sub-agent reports and two were the
  management session's own, so the pattern is not that agents are
  unreliable: it is that a figure or a mechanism is cheap to restate
  and costly to check, and this record restated several before
  checking them. All four now say what was measured, and the first
  instance in this plan was a review's claim about which commits were
  reachable from this repository.

- 4b, 4c, 4d and 4e ran in parallel, which the step table allows
  because all four are read-only. 4c was the only one to write
  anything at all, a `git archive` copy in its own scratch directory,
  and the worktree was confirmed clean after each.

- The three surviving mutations 4c reported were reproduced in the
  management session before being recorded, on a separate copy of the
  tree, because a mutation result is the one part of a test review
  that is cheap to get wrong and expensive to believe. All three
  survived again. 4d's one contradiction and 4b's convention finding
  were likewise checked against the files and the lines they name.

#### Risks and mitigations

1. **An empty diff reads as a clean audit.** The failure this
   runbook warns about at most length: a sub-agent inherits nothing,
   so an unsubstituted `${AUDIT_RANGE:-origin/main...HEAD}` expands
   to the default in its own shell, which against landed work is
   empty. Mitigation, checked by the management session before each
   brief is sent and again on each report: the brief names its
   ranges literally, and the report states measured insertion and
   deletion totals that must match (decision 5). A mismatch is
   re-run, not triaged.
2. **The wrong range form silently narrows the audit.** Every
   landing here is a merge commit, so all seven use
   `<sha>^1..<sha>`; a bare `A..B` would drop `A`. Mitigation:
   survey item 4's table is the only source of ranges, and 4a reads
   it rather than deriving ranges again.
3. **The out-of-repository floor misses something a runbook would
   have caught.** Decision 2 accepts this. Mitigation: the floor is
   applied explicitly rather than skipped, byte-identity is proven
   by a tool rather than asserted, and the deviation is recorded
   where the next reader will find it, so the choice can be
   revisited rather than discovered.
4. **The audit becomes a rewrite.** A judgement agent reading a
   plan this size will find prose it would have written differently.
   Mitigation: 4g records findings; fixes land in a follow-up pull
   request (decision 4), and a finding that is only a preference is
   declined in writing rather than actioned.
5. **The follow-up pull request never lands.** Six findings, this
   phase's `Merged` cell and the plan's path to `Complete` all depend
   on a pull request that does not exist when this one merges.
   Mitigation, and it is deliberately outside the plan file, because a
   plan cannot remind anyone to read it: the plan's index row stays
   `In progress` while the findings are unresolved, which keeps it out
   of the retirement candidates, since those are the plans whose
   status is terminal; and the next action is recorded with
   `plan-blockers` against this plan, which is what surfaces at
   session start in this repository. The `plan-index` criterion is not
   a guard here -- it polices the status vocabulary rather than
   whether the status is true, and would accept this row flipped to
   `Complete` with every finding still open. Neither mitigation
   depends on someone reopening this section.

#### Definition of done

Every item is checked by the management session from the commands
and the record, not from a sub-agent's summary.

* Wave 1 has run once per range for all seven ranges in survey item
  4, and the Record holds a count for every range and command pair,
  including the pairs that matched nothing, as rows or as a matrix.
* `pre-commit run --all-files` passes on the branch, and `python3 -m
  unittest discover -s scripts/tests -t scripts` passes.
* Each of 4b, 4c, 4d and 4e has reported, and each report's measured
  insertion and deletion totals match the ranges it was given. Any
  report that did not match was re-run, and the Record says so.
* No wave 2 brief, as sent, contains the string `AUDIT_RANGE`.
* The Record holds five checklist verdicts for each of the eight
  out-of-repository landings, or a sentence saying why an item does
  not apply.
* `template-resync status review-tracking` reports every adopter in
  sync on `.github/workflows/prune-reviews.yml` and
  `tools/ci-prune-reviews.sh`, and the Record cites that run.
* The Record says what the audit found, or in one sentence that it
  found nothing.
* This phase's `Status` is `Complete` in the Execution table, the
  plan's index row describes phase 4 as complete, and this phase's
  `Merged` cell is empty in this pull request because a phase cannot
  record its own merge commit. The follow-up pull request fills it.
* Every finding is either fixed in a follow-up pull request, which
  records this phase's merge commit and marks the plan `Complete`,
  or declined in writing in this section.
* The deviation in decision 2 is recorded in this section, and the
  three deferrals still open (#352, the team rule behind open
  question 3, and narrowing `DEPENDENCIES_TOKEN`, `RENOVATE_TOKEN`
  and the two other classic tokens the bot's token list turned up)
  are each a Future work entry, which is what retirement reads. The
  fourth, the bot's token list, was read on 2026-11-15 AEDT and its
  entry removed; see phase 1's record.

#### Back brief

Before 4a, back brief Mikal on decision 2, which is the one with a
real counter-argument: the `plan-push-audit-phase` block says the
rollout pull requests are audited in their own repositories as part
of landing, that did not happen for any of the eight, and this phase
proposes the block's floor plus a byte-identity proof rather than
running six repositories' runbooks after the fact. The alternative is
to run them, which is six runbooks against six histories for a
two-file template copy. Also confirm decision 3, that the missed
audits are a recorded deviation rather than a new issue, and that
findings land in a follow-up pull request rather than growing this
one (decision 4).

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

**In this plan.** Steps 1a, 1b, 1c and 3a are the exception: they
change organisation and repository settings with `admin:org`, so
the management session does them with the operator rather than
delegating them. They are also the only steps whose effect no
test here covers, which is why each has its own proof in its
brief.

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
  `FROZEN_METADATA` and `FROZEN_ISSUE_TITLES` in
  `scripts/tests/test_metadata.py` -- plus a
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

Specific to this plan:

* No user or team bypass actor on any default-branch ruleset
  belongs to an automation identity, other than `sfconductor`
  pending open question 3. The only other automation bypass is the
  review-marks App, and `bypass-actor-identity` reports compliant
  everywhere except where the plan says why not.
* A push to a protected default branch authenticated with
  `DEPENDENCIES_TOKEN` or `RENOVATE_TOKEN` is rejected.
* `shakenfist-bot` is not an organisation owner and holds no admin
  role on any repository. No exception is possible here: open
  question 5 makes it a gate on the key, not a recorded blocker.
* The App's key exists only as an environment secret, in
  environments with the default-branch policy (open question 4),
  and every `review-marks` environment has that policy, key or no
  key.
* `prune-and-import` runs where open question 6 settled, and the
  plan says what residual remains if that is still the static pool.
* `prune-reviews` keeps landing review marks in every adopted
  repository.
* #211 is closed, and `PLAN-workflow-ref-trust.md` step 2a names
  the App rather than a team of one.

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

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

- #389: the App holds two private keys, and phase 1's one-key
  property is false. `PLAN-workflow-ref-trust.md` step 2a added
  `actions` by generating a key for it alone rather than rotating
  all five environments, which is the failure this plan's own
  review round rewrote adoption step 7 to prevent. Completing the
  rotation is one pass over five repositories; the property can
  only be confirmed by eye on the App's settings page, which is
  also why nothing caught it.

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

**In this repository.** Future work, as of writing:

- Narrow `DEPENDENCIES_TOKEN` and `RENOVATE_TOKEN`, and the two
  other classic tokens the bot's token list turned up. After this
  plan neither of the first two can bypass a ruleset, but both still
  push branches and open pull requests in every repository the bot
  can write to, and `DEPENDENCIES_TOKEN` is in scope of pull-request
  jobs. The token list read on 2026-11-15 measures the scopes rather
  than inferring them; which token each secret holds is still
  matched by name and, for `pin-dependencies`, by elimination, since
  no value was read. Both secrets are classic tokens, the four
  behind `DEPENDENCIES_TOKEN` carrying `public_repo` and
  `RENOVATE_TOKEN` carrying `repo` and `workflow`, and a classic
  token cannot be scoped to a repository, so the per-repository
  names on those four mean nothing. The same holds for two secrets
  this plan did not otherwise touch: ryll's `HOMEBREW_TAP_TOKEN`
  (`Homebrew taps CI token`, `repo`), read only by the tag-triggered
  `release.yml`, and kerbside-patches' `DAILY_REBASE_TOKEN`
  (`kerbside daily rebase`, `public_repo`), read by six workflows on
  `develop`, two of them on `pull_request`. Each is a non-expiring
  classic token whose scope exceeds the one repository it serves,
  and the Homebrew one is the sharper, since `repo` reaches private
  repositories too. A fine-grained token per use, or a second App for
  branch pushes, is the next step. Fine-grained tokens owned by a
  user expire within a year, so that is a rotation commitment, not a
  one-off change -- against no expiry at all today, which is the
  trade being made.
- `sfconductor` merges pull requests past the merge queue and
  required checks in four repositories (open question 3). Phase 1
  records where its credential lives; whatever follows from that is
  its own issue.
- If step 1a finds `AUDIT_TOKEN` is the bot's, 1b's demotion may
  stop it listing repository secrets or reading `bypass_actors`,
  and 3c then moves those halves to its reviewer-confirmed half. The
  way back to measuring them is a separate read-only identity for
  the audit, for example a second App with `secrets: read` and
  `administration: read`, rather than making the bot an admin
  again.
- **Done, 2026-11-29.** `shakenfist-k3s-ci-arc`, the
  runner-controller App installed on 2026-10-16, had
  `administration: write` on the repositories it was installed on
  (phase 1, survey item 5), which edits rulesets and environments
  there. It needed that only to register repository-level runners,
  and that is exactly what changed: 33fl's `PLAN-k3s-ci-runners.md`
  phase 5 widened the runner scale set from hunkydory to the whole
  organisation on 2026-11-28, so registration goes through
  `organization_self_hosted_runners: write` and the repository
  permission became unnecessary. It was dropped the next day,
  taking repository-admin reach away from an automation identity
  whose key lives outside GitHub.
  `docs/audits/bypass-actor-identity.md` now carries the check that
  it has not come back, in place of the acceptance it carried.
- `PLAN-renovate-cadence.md` (registered 2026-10-03, not started)
  replaces the seventeen copies of `renovate.yml` with one central
  runner in this repository, and its open question 1 asks where
  `RENOVATE_TOKEN` lives and what it can reach. Once that lands,
  `RENOVATE_TOKEN` is in scope of one workflow rather than
  seventeen, which makes narrowing it (the first item above) a
  one-repository change. Neither plan waits on the other: this one
  removes the bot's bypass whichever repositories Renovate runs
  from.

Related issues, as of writing:

- #211 is the issue this plan closes. #255, which added this plan,
  closed it on merge by referencing it; phase 1 step 1a reopens it.
- #153, through `PLAN-workflow-ref-trust.md`, whose step 2a this
  plan unblocks.
- #88 (standardise renovate groupings) and #58 (Dependency
  Dashboard) are about the same Renovate runs, but neither changes
  which identity they run as.
