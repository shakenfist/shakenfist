# External audit targets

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

**In this plan.** This file is public, and the work it plans is for
repositories that are not. The adopter that motivates it is a second
GitHub organisation the operator owns, Mach33Labs, and the plan
names that organisation and nothing inside it: no private repository
name, no finding the audit makes about one, and no count of their
failures goes into this file, into any document here, or into a
test fixture. A step that needs to refer to a target says "the
small target" or "the large target", or uses a placeholder
organisation in a fixture. The first standing constraint above
applies with a twist: the blast radius of this plan's code is the
fleet's issue trackers *and* another organisation's, so a defect
that mixes the two is the worst outcome available, and the design
below is shaped to make that impossible rather than unlikely.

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

The consistency audit measures repositories in one organisation and
publishes everything it learns. Each leg of
`.github/workflows/consistency-audit.yml` clones
`shakenfist/<repo>` (line 138), runs `scripts/audit-check.py` with
`--github-org shakenfist` (lines 182-189), `cat`s the results JSON
into the Actions log (line 190) and uploads it as a 30-day artifact
(lines 195-200); `docs/audits/compliance.md` is then regenerated from
those results and pushed to `main`. This repository is public, so all
three are public. That is correct for the fleet, whose repositories
are public or already named here, and it is why the operator decided
(decision 1 below) that a private target is never audited from here.

Every count and line number below was taken on 2026-12-07 against
`main` at `a735032`. The organisation moves and so does the tree;
re-derive before relying on one.

### How far the organisation is already a parameter

Further than it looks, and not far enough.

- **The checks take the organisation from the repository.** Every
  GitHub call in `scripts/audit/checks/github_config.py` is written
  `repos/{repo.org}/{repo.name}` -- `default_branch()` at line 41,
  `branch_rules()` at line 55, `GithubSecurity` at line 217 -- and
  `MovingRefSourceProtection` already keys its table `org/name`
  (lines 717-755) for the reason this plan generalises: "an `actions`
  repository in somebody else's organisation is not this one".
- **The defaults hard-code the fleet.** `Repo.__init__` defaults
  `org='shakenfist'` (`scripts/audit/repo.py:273`),
  `scripts/audit-check.py:51-54` defaults `--github-org` the same,
  and the workflow's clone URL is literal.
- **The issue script reads the organisation from the results.**
  `process_results()` takes `results['org']`
  (`scripts/audit-manage-issues.py:420`), so it would file wherever a
  results file says. Its issue body links the criterion's spec on
  `shakenfist/development` (`DEV_REPO_URL`, lines 34-36), which is
  right for any adopter: the specification is public. Its rename
  warning tells the reader to edit this repository's matrix (lines
  429-433), which is wrong for anyone else.
- **Fleet code that would misfire elsewhere is small but real.**
  `AUDITED_CALLEE_PREFIXES` treats any `shakenfist/` reusable
  workflow as audited (`ci_workflows.py:674` when surveyed; now
  `merge_queue.py`),
  and `ScopeCoverage.applies()` gates on the bare name `development`
  (`github_config.py:992-1003`) before listing `repo.org`
  (lines 1046-1049). Both belong to checks this plan classifies as
  fleet-only, so neither runs against an external target.

### Where scope lives

Scoping lives in one place, `REPO_OVERRIDES` in
`scripts/audit/repo.py:49-157`: eight entries, keyed by bare
repository name, read by `detect_repo_properties()` as
`REPO_OVERRIDES.get(repo_name, {})` (line 162). `only_checks` is one
of its keys (line 184), and `registry.run_all()` turns every check
outside it into `not_applicable` with a reason
(`scripts/audit/registry.py:216-229`). A repository in another
organisation that shared a name with a fleet repository --
`development`, `actions`, `images` -- would silently inherit that
repository's overrides, `only_checks` included.

The overrides are held to prose.
`AuditScopeIsStatedOnceTest` (`scripts/tests/test_registry.py:50`)
holds the matrix and both lists in `docs/audits/README.md` to each
other, and `test_the_partial_scope_paragraph_matches_the_overrides`
(line 235) holds every `only_checks` list to its sentence in that
page. So an external target written into `REPO_OVERRIDES` would have
to be named in a public document too, which is exactly what decision
1 rules out.

`audit/scope.py`'s `REPO_NAME` (`scripts/audit/scope.py:134`) is
`^[a-z0-9][a-z0-9.-]*$`: no uppercase, no underscore, no `/`. It
guards the parse of this repository's own lists, and the adopter's
organisation name has capitals, so external scope cannot reuse it.
`scope-coverage` reconciles the matrix against the listing of
`repo.org`, which in practice is `shakenfist` because only
`development` passes its gate.

### What a free-plan private repository answers

Measured on 2026-12-07, read-only, against a private repository in
the adopter's organisation, which `orgs/<org>` reports on the `free`
plan:

| Endpoint | Answer |
|----------|--------|
| `repos/<o>/<r>/rules/branches/<branch>` | HTTP 403, "Upgrade to GitHub Pro or make this repository public to enable this feature." |
| `repos/<o>/<r>/rulesets` | HTTP 403, the same message |
| `repos/<o>/<r>` `.security_and_analysis` | `null`, with `.private` `true` |
| `repos/<o>/<r>/environments` | 200, `total_count` 0 |
| GraphQL `deleteBranchOnMerge` | answered (`true`) |

Five checks reach the branch-rules endpoint: `MergeQueueConfig`
(`github_config.py:302-318`), `ReleaseMergeQueue` (321-349),
`BypassActorIdentity` once its environment is confirmed absent
(588-589) and `MovingRefSourceProtection` (820), all four through
`branch_rules()` (47-65), and a second copy of the same read in
`merge_queue_is_serial()` (`ci_workflows.py:889-926` when surveyed;
now `merge_queue.py`) for `merge-group-cancellation`. Each raises `ToolFailure` on the 403.
`GithubSecurity` raises one for the `null`
(`github_config.py:233-236`). Of those, only `merge-queue-config` and
`github-security` are generic under the classification below; the
other four are fleet-only, so `run_all()` never calls them for an
external target (step 1d) -- and `moving-ref-source-protection`
would not apply even if it did, since its `applies()` keys
`MOVING_REF_REPOS` on the `org/name` slug.

A `ToolFailure` reports `error`. It does **not**, as the survey that
prompted this plan said, fail the leg: all six checks are in
`NETWORK_CHECKS` (`scripts/audit_snapshot.py:42-67`), and
`audit-raised.py` prints a warning and passes for a tool failure from
one of them (`scripts/audit-raised.py:61-74`,
`audit_snapshot.transient_tool_failure()` at lines 88-120). So the
cost is a permanent `error` and a weekly warning about a feature that
does not exist, which reads as an audit that cannot measure rather
than a repository that does not need measuring. What *would* fail the
leg is earlier: `tools/check-audit-read-token.sh:24-49` asserts that
`security_and_analysis` is non-null on `GITHUB_REPOSITORY`, the
repository the workflow runs in. Run from a free-plan private runner,
that probe fails every leg before a check starts.

### Secrets on a free-plan private repository

`docs/consistency-audits.md:214-239` describes the `audit-write`
environment that keeps `AUDIT_TOKEN` away from every job but the two
writing ones on `main`. GitHub's documentation for deployments and
environments says environment secrets are available on GitHub Free
in public repositories only, and deployment branch policies on
private repositories only from Pro or Team upwards. A private runner
repository in a free organisation therefore cannot hold its writing
token the way this repository does, and cannot protect its own
default branch with a ruleset either (the 403 above). The brief this
plan was written from assumed it could; decision 8 is the
correction.

### The containment rule

`scripts/tests/test_containment.py` exists so that audited content
cannot steer the audit. Its `SourceOpenTest` (line 410) parses
`scripts/audit/` and fails on any call that opens a file outside
`OPEN_ALLOWED` (lines 397-403), which today allows two: the guarded
open of an audited repository, `read_within()`, and
`load_canonical_block()`, which reads this repository's own shared
blocks. A scope file read from inside the package would be a third
open, and the test would fail until it is allowlisted with a reason.

### Which checks a repository outside the fleet can meet

Nothing records it. Of the 74 registered checks, a reading of each
one's code and specification puts 31 as depending on something only
the fleet has -- its runner pool, `shakenfist/actions`, this
repository's review tooling, sfui, the fleet Renovate preset, its
branch and release shapes -- or as measuring the organisation itself.
The other 43 are rules any repository can meet by itself. The
classification is in *Appendix: the generic classification*.

## Mission and problem statement

Let the consistency audit measure repositories outside the Shaken
Fist organisation -- a new class of target, the *external target* --
with its results going nowhere this repository publishes. Concretely:

1. **Classify every check** as generic, meaning any repository can
   meet it on its own, or fleet-only, and make that a property of the
   check in the registry, frozen like an issue title.
2. **Accept scope from outside.** `audit-check.py` and
   `audit-manage-issues.py` take a scope file the runner supplies at
   run time. An external target is audited on the generic checks,
   less any its scope file skips with a stated reason, and never sees
   `REPO_OVERRIDES`.
3. **Report a feature the target's GitHub plan does not offer as
   `not_applicable`, with the reason**, rather than as `error` --
   only where the scope file declares the plan *and* GitHub's answer
   agrees.
4. **Guarantee by construction** that nothing external reaches this
   repository's workflow, results, compliance page or issues, and
   nothing of the fleet's reaches an external run.
5. **Ship the runner** as a template other organisations copy into a
   private repository of their own: a thin workflow over scripts that
   live here, at a pinned commit.
6. **Onboard the first adopter**: the runner repository, its tokens,
   the scope file naming the two first targets, a dry run, and the
   first live filing -- each the operator's to do or approve.

**Out of scope.** Fixing what the first runs find in the targets --
that is the targets' own work, driven by the issues filed in them.
Auditing GitLab or any other forge. Letting an external target opt
*into* a fleet-only check (see *Future work*). Any compliance page
for external targets: issues in the target repositories are the
whole of the output, as they are the work tracking for the fleet.
Changing what any check decides about a fleet repository: every
fleet verdict, details string and issue is byte-identical before and
after this plan, and phase 1 proves it with a snapshot.

### Decisions

Decisions 1 and 2 are the operator's and are recorded, not reopened.
The rest are this plan's, with their reasons.

**D1. The external audit runs from a private repository in the
adopting organisation, not from here.** This repository is public,
and its audit legs `cat` each results JSON into the Actions log and
upload it as an artifact (the *Situation*), so a private target
audited here would publish its findings. The runner repository checks
out this repository at a pinned commit, runs `audit-check.py` with
`--github-org <its org>`, and files issues in the target repositories
with a token its organisation owns. It holds the scope: which
repositories, and anything any one of them skips.

**D2. Every external target is audited on every generic check, not a
short allowlist.** The large target will file many issues at first,
and that is accepted. An allowlist would have to be maintained per
adopter and would quietly fall behind every new generic criterion;
the classification in D3 moves with the registry instead.

**D3. "Generic" is a per-check class attribute, defaulting to
fleet-only, and frozen.** `Check` gains `generic = False`; the 43
generic checks set it to `True`; `FROZEN_GENERIC_CHECKS` in
`scripts/tests/test_metadata.py` holds the set as a literal.

*The principle.* A check is fleet-only if passing it needs something
only the Shaken Fist organisation operates or publishes -- its runner
labels and pool (`static`, `vm`, the cloud sizes, devpi), a
`shakenfist/actions` workflow or action, this repository's review
tracking, sfui, the fleet Renovate preset or its generated pin block
-- or a structural choice the fleet made rather than a quality rule
(a `develop` default branch, the `release.yml` release shape,
`flake8wrap.sh`, the `shakenfist_utilities` logging helper), or if it
measures the organisation rather than the repository
(`scope-coverage`, `moving-ref-source-protection`, `eol-producers`).
Everything else is generic -- including conventions written down
here that a repository adopts by copying text, such as the shared
blocks and the plan conventions, because copied text creates no
dependency on anything the fleet runs.

*Why on the check.* The classification is a fact about the
criterion, not about the adopter, so it belongs beside the id and the
issue title, is reviewed with the check, and moves with it; an
adopter needs to change nothing when a criterion is added. A list in
the adopter's private scope file would be per adopter, invisible
here, and stale the day a criterion lands.

*Why fleet-only by default.* The two ways to be wrong are not
symmetric. A new criterion that defaults to generic and is not
generic files issues in another organisation's repositories for a
convention they never adopted. One that defaults to fleet-only and
is generic is simply not measured there until somebody notices.
Frozen, because a reclassification files or closes issues in every
external target at once, which makes it an interface the way an
issue title is.

**D4. External scope arrives only as a `--scope-file`, never as
org-qualified keys in `REPO_OVERRIDES`.** Any key in
`REPO_OVERRIDES` is public, and the tests rightly tie it to public
prose. A scope file is TOML, read with `tomllib` (standard library,
inside the 3.11 floor the audit already has), because it carries
comments and every entry carries a reason. Its presence *is*
external mode:

- with `--scope-file`, the organisation must equal the file's
  `org`, must not be `shakenfist`, and the repository must be listed
  in it; properties come from the file and `REPO_OVERRIDES` is never
  consulted;
- without it, `--github-org` must be `shakenfist`, which is what it
  defaults to.

So the bare-name collision in the *Situation* cannot happen, and a
half-configured run against another organisation stops before it
measures anything rather than filing fleet-only findings. The file's
schema is small on purpose: `org`, an optional `github_plan`, and per
repository a `reason`, optional properties (`not_python`,
`is_docs_only`, `doc_content_excludes`), and an optional `skip` map
from check id to reason. Every property carries a reason rather than
`true`: the two flags take the reason as their value, and the
`doc_content_excludes` list has a `doc_content_excludes_reason`
beside it. A `skip` naming a fleet-only or unregistered id is
refused: a fleet-only check is already not applicable, and an
unknown id is a typo silently skipping nothing. There is no
`only_checks`: D2 makes the generic set the scope, and narrowing it
is per check with a reason.

**D5. A plan-limited feature is `not_applicable` only when the scope
file declares the plan and GitHub's answer agrees.** With
`github_plan = "free"` declared:

- `branch_rules()` raises `PlanUnavailable`, a `ToolFailure`
  subclass, for an HTTP 403 whose message carries
  `PLAN_UPGRADE_PHRASE` ("Upgrade to GitHub Pro"), and
  `MergeQueueConfig` turns it into a skip saying that the plan offers
  no merge queue on a private repository. Any other caller lets it
  propagate as the `ToolFailure` it is.
- `GithubSecurity` reports a skip for a private repository whose
  `security_and_analysis` is `null`, saying the plan offers neither
  secret scanning nor push protection there. A public repository in
  the same organisation still raises on `null`, because GitHub Free
  offers both on public repositories, so `null` there is a token
  problem.

Neither the declaration alone nor the answer alone is enough. A
declaration alone would go on reporting not applicable after the
organisation upgraded, hiding exactly the findings the upgrade made
possible; with the answer required too, an upgrade makes the check
measure on the next run. An answer alone cannot tell a free plan's
`null` from a token without admin access, which is the failure
`GithubSecurity`'s docstring exists to refuse. That is also why the
`github-security` skip is sound only while each leg probes the target
itself (`AUDIT_PROBE_REPOSITORY`, step 2a) and still requires the
GraphQL `deleteBranchOnMerge` answer, which proves Administration
read: on a declared free plan a private repository's `null` is what a
token without that permission returns too, so dropping either turns
the skip into an unmeasured criterion. And the phrase-match
fails safe: if GitHub rewords the message, the 403 falls back to
`error`, never to a verdict. The fleet never declares a plan, so no
fleet path changes.

**D6. The scope file is operator configuration, not audited content,
and the loader enforces the difference.** The containment rule exists
so that a repository under audit cannot steer the audit. The scope
file comes from the runner repository's own checkout, which is
trusted and is not the checkout under audit. It is read by
`audit/external_scope.py:load()`, the third entry in
`OPEN_ALLOWED`, with its reason; and that function refuses a path
that resolves inside `--repo-path` (through `path_is_within()`, the
package's one realpath comparison) and a file over `READ_MAX_BYTES`.
So even a misconfigured runner cannot hand the audit a scope file the
target wrote. The CLI that lists the scope for the runner's matrix
reads the same way.

**D7. "Not in this repository's documents" holds by construction.**
Six guards. The first four are code, each with a test that fails when
it is removed; the last two are conventions checked by step 2e's
review. A test cannot assert that an adopter's name is absent without
writing that name into a file here, which is what guard 6 forbids;
the testable form would be an allowlist of the organisation names
fixtures may use, recorded under *Future work*.

1. `consistency-audit.yml` never passes `--scope-file`, and every
   `audit-check.py` invocation in it passes `--github-org shakenfist`
   (`test_audit_workflow.py`).
2. `audit-check.py` refuses a non-fleet organisation without a scope
   file, and a scope file naming the fleet (D4).
3. `audit-manage-issues.py` refuses, before any write, a results file
   whose `org` is not `shakenfist` unless it is given a `--scope-file`,
   and with one refuses any results file whose `org` and `repo` are
   not in it, under the name it carries and under the canonical name
   GitHub resolves it to, since issue creation follows a rename or
   transfer redirect -- so neither workflow's writing job can act on
   the other's results, nor on a repository that has moved out of the
   scope.
4. `audit-update-docs.py` refuses a results file whose `org` is not
   `shakenfist`, so nothing external can reach `compliance.md` even
   from a hand run.
5. Test fixtures for external mode use the placeholder organisation
   `example-external`, never a real one.
6. Documentation here describes the class generically and names no
   adopter's repository.

**D8. The runner's tokens are repository secrets, and its trust
boundary is push access to the runner repository.** The brief asked
for an environment, as this repository has; GitHub Free does not
offer environment secrets or deployment branch policies on a private
repository (*Situation*). The template therefore holds
`AUDIT_READ_TOKEN` and `AUDIT_TOKEN` as repository secrets, splits
them across jobs exactly as `consistency-audit.yml` does (legs read,
only `manage-issues` writes), gates the writing job on the default
branch so a dispatch of the wrong ref writes nothing, and says
plainly in its README that anyone who can push a branch to the runner
repository can read the writing token. For a single-writer private
repository that is the same boundary this repository's read token
already has ("for reading, the trust boundary is push access to this
repository"). The writing token is fine-grained, owned by the
adopting organisation, and limited to the target repositories with
Issues read-write and Contents read. Upgrading the organisation
removes the limitation, and the template says which lines change if
it does (*Open questions*, 1).

**D9. The runner is a copied template over scripts that live here.**
`templates/external-audit-runner/` holds a workflow, an example scope
file and a README. The workflow holds only what is the adopter's own
-- schedule, runner label, secret names, the pinned commit of this
repository, the path of its scope file -- and every step runs a
script from the pinned checkout (`tools/external-audit-leg.sh`,
`scripts/external-scope.py`, `tools/external-audit-issues.sh`). It is
not a caller stub, of `shakenfist/actions` or of a reusable workflow
here. A stub at `@main` would change what files issues in another
organisation's repositories whenever this repository merged, with no
pull request on that side; a stub pinned to a sha saves nothing over
a workflow whose every step is already one script from a pinned
checkout, and it would need the runner label, the secrets and the
scope path threaded through as inputs. `docs/templates.md` requires a copied template's README
to say how drift is caught. The logic travels with the pin, and the
pin is the adopter's to move. What does live in the copy is what D8
relies on: the token split across jobs and the default-branch gate on
the writing job, which on GitHub Free has no environment behind it.
Nothing here can see the adopter's copy, so the README names those two
lines, and the backstop that remains is in the pinned scripts: guard
3 confines even a drifted copy to the scope file's repositories. With
one adopter, the population argument in `docs/templates.md` applies
too.

**D10. Phases that land in the adopter's private repository are not
named in this plan.** `plan-push-audit-phase` asks a phase landing in
another repository to record `<repo> <sha> (#pr)`. Here that would
publish the private repository's name, which this plan exists to
keep out of public files. Those `Merged` cells say `private runner
repository`, the commits are recorded in that repository's own plan
file, and that repository's own review covers them; the push-audit
phase here audits only what landed here and says so.

## Open questions

1. **Repository secrets, or upgrade the organisation?** D8 accepts
   repository secrets because the free plan offers nothing else on a
   private repository. Moving the adopting organisation to Team would
   restore the `audit-write` shape -- an environment admitting only
   the default branch -- and a ruleset on the runner's default
   branch, at a per-seat cost. **Answered 2026-12-08: repository
   secrets.** Mikal is the only person with push access to the
   adopting organisation, so the boundary is effectively his account;
   the README says which two lines become `environment:` if the plan
   changes.
2. **Where the runner runs.** Default: GitHub-hosted
   `ubuntu-24.04`. It is ephemeral per job, which gives the writing
   job the property `consistency-audit.yml` buys with its `vm`
   runners, and two targets a week is well inside the free plan's
   private-repository minutes. A self-hosted runner would need its
   own reason.
3. **Cadence.** Default: weekly, on the same Sunday 18:00 UTC cron as
   the fleet, so that a change here reaches both on the same run and
   the operator triages both on the same Monday. The issue job is a
   dry run until the runner's `AUDIT_LIVE` repository variable is
   `true`, so the schedule cannot make the first live filing; a
   `dry_run` `workflow_dispatch` input forces one after that.
4. **Moving the pin.** Default: by hand, in a pull request on the
   runner repository, after a change here that an adopter wants.
   Renovate's `git-refs` manager could propose it, but whether and
   how the adopting organisation runs Renovate is its own decision,
   not this plan's.
5. **Where the large target's initial backlog is triaged.** Default:
   in its own repository, from the issues the first live run files,
   by whatever process that repository already has. Nothing about the
   backlog is written here (*Prompt*).
6. **The boundary cases in the classification.** The appendix marks
   the calls a reader is most likely to dispute. Default: as listed.
   Step 1a's reviewer reads each against the principle in D3 rather
   than against the operator's survey, which listed the Python
   packaging checks and the Rust lints as fleet-specific; this plan
   classifies the ones with no fleet dependency as generic.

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

Phases are sections of this plan, as `docs/plans/index.md` says plans
here are written. Phases 1 and 2 land here. Phases 3 and 4 land in
the adopting organisation's private runner repository, and their
`Merged` cells say so without naming it (D10). A landing here records
`<sha> (#pr)`, as `plan-push-audit-phase` requires.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Classification, external scope and plan-limited verdicts | Not started | |
| 2. Runner tooling, template and documentation | Not started | |
| 3. Runner repository and dry run | Not started | |
| 4. First live run | Not started | |
| 5. Push audit | Not started | |

Ordering: 1 before 2, because the runner's scripts call the
`--scope-file` interface phase 1 adds. 2 before 3, because the runner
pins a commit of this repository that has to contain both. 3 before
4, because the first live filing is approved on the evidence of a dry
run. 5 last. Phases 1 and 2 could ship as one pull request; they are
separate because phase 1 changes code every fleet run executes and
reaches `audit-manage-issues.py`, so it is reviewed against a fleet
snapshot on its own, while phase 2 adds only things no fleet run
executes.

Phases 3 and 4 contain **operator steps**, marked *Operator* in the
`Effort` column: creating a repository, minting tokens and approving
the first live filing are Mikal's to do or approve, and no sub-agent
does them.

### Phase 1: classification, external scope and plan-limited verdicts

Effort: high to plan and to execute. It touches the scheduler in
`registry.run_all()`, the entry point, and `audit-manage-issues.py`,
which are the three things `PLAN-TEMPLATE.md` names as high effort
here. Every step in it must leave every fleet verdict, details string
and issue body byte-identical, and step 1h proves it.

All external-mode tests use the placeholder organisation
`example-external` and invented repository names. No test, fixture,
docstring or commit message in this phase names the adopting
organisation or any repository in it.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | low | haiku | none | Before anything else changes, capture the fleet baseline: `tools/audit-snapshot.sh ~/src/shakenfist <scratchpad>/snap/before`, run from this worktree (the management session names the scratchpad path). It audits every non-worktree checkout under `~/src/shakenfist`; report the number of results files it wrote and any checkout it skipped. Write nothing in the repository. |
| 1b | medium | sonnet | none | Add the generic classification (D3). In `scripts/audit/check.py`, add a class attribute `generic = False` to `Check`, after `column`, with a `#:` comment: True means any repository can meet the criterion without anything only the Shaken Fist organisation operates or publishes, and the default is False so that a new criterion is not applied outside the fleet until somebody decides it should be. Set `generic = True` on exactly the 43 classes the plan's *Appendix: the generic classification* lists as generic, and on no other; each class's module is in the appendix table. In `scripts/tests/test_metadata.py`, add `FROZEN_GENERIC_CHECKS`, a frozenset literal of those 43 ids in registry order one per line, beside `FROZEN_ISSUE_TITLES`, with a comment saying that a change files or closes issues in every external target at once; and a test beside `test_issue_titles_match_the_frozen_table` asserting `{c.id for c in registry.CHECKS if c.generic} == FROZEN_GENERIC_CHECKS`, plus one asserting every value of `generic` on a registered check is a `bool` (so `generic = 'yes'` fails). In `docs/consistency-audits.md`, *Adding a criterion*, item 1: one paragraph saying a check declares `generic = True` only if it meets the principle in `docs/external-audit-targets.md` (phase 2 writes that page, so name it as a backticked path, not a markdown link: `docs-external-links` reports a relative link to a file that does not exist, and this repository is in its own weekly audit; step 2d makes it a link), and that `generic` is deliberately not restated on the specification pages -- the class attribute and `FROZEN_GENERIC_CHECKS` state it, and a line on 74 pages would be a third statement needing its own test; and item 6: name `FROZEN_GENERIC_CHECKS` beside the other frozen tables. Do not change any check's behaviour. Run `pre-commit run --all-files`. Commit subject: "Classify each criterion as generic or fleet-only." |
| 1c | high | opus | none | Add `scripts/audit/external_scope.py` and `scripts/external-scope.py` (D4, D6). Add `FLEET_ORG = 'shakenfist'` to `scripts/audit/repo.py` beside `DEVELOPMENT_ROOT`, with a `#:` comment saying it is the one organisation whose scope is stated in this repository. The module imports it, and `audit.registry` for the generic check below (no cycle: nothing the registry imports imports this module). It defines `ExternalScopeError(Exception)`; `GITHUB_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')` (do **not** reuse `scope.REPO_NAME`, which rejects capitals and underscores, both legal on GitHub; reject `.` and `..` explicitly); `load(path, audited_checkout=None)` returning a `Scope` (a frozen dataclass: `org`, `github_plan` -- `None` or `'free'`, nothing else accepted yet -- and `repos`, a dict of repository name to `RepoScope(reason, properties, skip)`). `load()` is the only function in the module that opens a file: it refuses (raising `ExternalScopeError`) a path that resolves inside `audited_checkout` using `audit.repo.path_is_within()`, a path that is not a regular file, and a file over `audit.repo.READ_MAX_BYTES` (read `READ_MAX_BYTES + 1` bytes in binary and compare, as `read_within()` does at `scripts/audit/repo.py:254-263`), then parses with `tomllib.loads()`. Validation, each failure an `ExternalScopeError` naming the key: unknown top-level keys (the accepted set is `org`, `github_plan` and `repos`) or per-repository keys (the accepted set is `reason`, `not_python`, `is_docs_only`, `doc_content_excludes`, `doc_content_excludes_reason` and `skip`, and 2d's page lists the same set); `org` missing, not matching `GITHUB_NAME`, or equal to `FLEET_ORG` case-insensitively; `github_plan`, when present, anything but exactly the string `free` (case-sensitive, so `Free` and `team` are refused with a message naming the accepted value, rather than loading and never matching 1e's `== 'free'`); no `[repos.*]` tables; a repository name not matching `GITHUB_NAME`; a missing or empty `reason`; properties limited to `not_python`, `is_docs_only` (each a non-empty reason string, which becomes `True` in the properties) and `doc_content_excludes` (a list of strings, with a `doc_content_excludes_reason` string required beside it); `skip` a table of check id to non-empty reason, where every id must be registered in `audit.registry.CHECKS` **and** have `generic = True` -- say which, because a fleet-only id is already not applicable and an unknown one is a typo skipping nothing. Add `('external_scope.py', 'load')` to `OPEN_ALLOWED` in `scripts/tests/test_containment.py`, with a comment: it reads the scope file the runner supplies from its own trusted checkout, never the repository under audit, and refuses a path inside the audited checkout. The CLI `scripts/external-scope.py --scope-file F (validate | org | repos | plan)`: `validate` exits 0 or prints the error and exits 1; `org` prints the organisation, so the runner never restates it; `repos` prints the repository names as a compact JSON array for a workflow's `fromJSON`; `plan` prints `github_plan` or an empty line. New test module `scripts/tests/test_external_scope.py` (do not grow `test_registry.py`, which is at its size-ratchet baseline): every refusal above (`github_plan = "Free"` and `"team"` among them), a valid file round-trip, a scope file symlinked into the audited checkout refused, an oversize file refused, the CLI's four subcommands through `subprocess` with `python3 -I`. Fixtures use `org = "example-external"`. Commit subject: "Read an external audit scope from a file." |
| 1d | high | opus | none | Wire external mode into the entry point and the scheduler (D4). In `scripts/audit/repo.py`: make `Repo.__init__`'s default `org` `FLEET_ORG` (step 1c added it to this module); give `detect_repo_properties()` an `overrides=None` parameter and use `REPO_OVERRIDES.get(repo_name, {})` only when it is None; add `external` (bool), `skip_checks` (dict, default empty) and `github_plan` (default None) to the returned properties. `Repo` gains an optional `scope` argument (a `RepoScope` plus the plan); when given, its properties are `detect_repo_properties(path, name, overrides=<a dict built from the RepoScope>)`, not a dict built from the scope alone, so every key the checks subscript (`is_docs_only`, `has_workflows_dir` and the rest) is still detected and `only_checks`, absent from the scope schema, keeps its `[]` default; `REPO_OVERRIDES` is never read -- test that an external repository named `private-ci` or `development` gets no `only_checks` and no `default_branch_exception`. In `scripts/audit/registry.py` `run_all()`, before the `only_checks` branch, reading `repo.props.get('external')` and `repo.props.get('skip_checks', {})` -- never a subscript, because `fixture_repo()` in `scripts/tests/test_audit_seams.py` hands `Repo` a partial props dict and drives `run_all()` with it, and an absent key must read as the fleet default (the existing `repo.props['only_checks']` subscript stays: every props builder supplies that key, and none supplies the new ones): when the repository is external and the check is not `generic`, append `not_applicable` with details `f'{check_id} measures a convention of the Shaken Fist fleet, and is not applied to repositories outside it (see docs/external-audit-targets.md)'`; when the id is in `skip_checks`, `not_applicable` with `f'{repo.name} skips {check_id}: {reason}'`. Neither path calls `applies()` or `run()`. In `scripts/audit-check.py`: add `--scope-file`; with it, load the scope with `audited_checkout=args.repo_path`, require `--github-org` to equal the file's `org` and `--repo-name` to be listed, and pass the scope through; without it, refuse any `--github-org` other than `FLEET_ORG` with a message naming `--scope-file`. Take `--github-org`'s default and its help text (lines 51-54) from `FLEET_ORG` too, so the literal is written once. Each refusal exits 2 before any check runs and prints to stderr. Keep `run_all_checks()`'s signature working for its existing callers (add a keyword argument). Tests in `scripts/tests/test_external_scope.py`: the four refusals; an external run of an empty `git init` fixture reports every fleet-only check `not_applicable` with the fleet sentence and makes no GitHub call for them (use `FakeGitHub` and assert on `calls`); a `skip` entry renders its reason; `summary.total` still equals the number of registered checks. Confirm `python3 scripts/audit-check.py --repo-path . --repo-name development` output is unchanged against a copy taken before the edit, timestamp aside. Commit subject: "Audit a repository outside the fleet from a scope file." |
| 1e | high | opus | none | Report plan-limited features as not applicable (D5). In `scripts/audit/checks/github_config.py`: add `PLAN_UPGRADE_PHRASE = 'Upgrade to GitHub Pro'` with a comment quoting GitHub's full 403 message as measured on 2026-12-07 ("Upgrade to GitHub Pro or make this repository public to enable this feature.") and saying that a rewording falls back to `error`, never to a verdict; add `class PlanUnavailable(ToolFailure)` carrying a `reason`. In `branch_rules()` (lines 47-65), keep the `api_answer()` call and wrap it: catch `ToolFailure`, and raise `PlanUnavailable` chained from it only when `repo.props.get('github_plan') == 'free'`, `http_status(str(e)) == 403` and the phrase is in `str(e)` -- `GitHub.answer()` (`scripts/audit/github.py:93-108`) already folds gh's whitespace-collapsed stderr into the message, so both survive; otherwise re-raise the original unchanged. No fleet failure text is rewritten, which is why this shape and not a move to `api()`. `MergeQueueConfig.run()` catches `PlanUnavailable` and returns `self.skip(...)` saying the GitHub Free plan offers no merge queue on a private repository; no other caller catches it. `GithubSecurity.run()`: when `security` is not a dict, `is_private` is True and `github_plan == 'free'`, return `self.skip(...)` saying GitHub Free offers neither secret scanning nor push protection on a private repository; otherwise raise as today. Rewrite the docstring's paragraph on `null` to say the skip is sound only because the external leg probes the target and requires the GraphQL `deleteBranchOnMerge` answer (D5, step 2a), so removing either leaves the criterion unmeasured. Do not touch `merge_queue_is_serial()` in `ci_workflows.py`: its check is fleet-only and never reaches an external target (recorded under *Future work*). Tests in a new `scripts/tests/test_github_config_plan.py` on `FakeGitHub` with a `CheckTestCase`: the 403-with-phrase skip under a declared free plan; the same 403 without the declaration is `assert_tool_failure`; a 403 without the phrase under the declaration is `assert_tool_failure`; a 200 under the declaration measures normally (an upgraded organisation); `github-security` skip on private + null + free; public + null + free still a tool failure; private + null without declaration still a tool failure. Commit subject: "Report features the GitHub plan does not offer as not applicable." |
| 1f | high | opus | none | Close the write side (D7, guards 3 and 4). `scripts/audit-manage-issues.py`: add `--scope-file`. Before processing *any* results file, validate all of them: without `--scope-file`, every results file's `org` must be `FLEET_ORG`; with it, every `(org, repo)` must be the scope's `org` and a listed repository, and so must the `(org, repo)` that `gh_canonical_repo()` resolves it to -- resolve every file's canonical name in this same validation pass, because `process_results()` (lines 427-436) otherwise overwrites both with the canonical pair after the check and before its first write, and a renamed or transferred target would be written to under a name the scope file does not list. `gh_canonical_repo()` (`scripts/audit_common.py:86-109`) falls back to the name it was given when the lookup fails, which here would read as "has not moved": in external mode a failed lookup refuses the file too, so resolve through a variant that reports the failure rather than through the fallback: its own `api()` call, not a wrapper around `gh_canonical_repo()`, whose module-level `_CANONICAL_CACHE` (`scripts/audit_common.py:83-109`) stores a fallback under the same key as a success, so a cached answer cannot say whether its lookup worked; and the variant writes a failed lookup into nothing `process_results()` reads. A violation exits 1 naming the file, having written nothing -- test with `FakeIssueTracker` that no call was made. The rename warning at lines 429-433 says to update `.github/workflows/consistency-audit.yml`; with a scope file it must say to update the scope file instead (a rename that stays inside the scope still warns and fails the run, as in the fleet). `scripts/audit-update-docs.py`: refuse, before writing the page, any results file whose `org` is not `FLEET_ORG`, exiting 1 and naming it. Tests in `scripts/tests/test_manage_issues.py` and `scripts/tests/test_audit_update_docs.py` (both under the 1,500-line limit; if either would cross it, put the new class in `scripts/tests/test_external_scope.py` instead): fleet results with no scope file are processed exactly as before; an `example-external` result without a scope file is refused with zero writes; a fleet result with a scope file is refused with zero writes; with a scope file, a result for an unlisted repository is refused with zero writes; with a scope file, a result for a listed repository whose canonical name is unlisted, or in another organisation, or cannot be resolved, is refused with zero writes (`FakeIssueTracker` answers every `api` lookup with the name it was asked, at `scripts/tests/fake_issues.py:72-74`; give it an optional rename map and a failing lookup); a mixed directory (one fleet, one external) is refused under either mode; update-docs refuses an external result and leaves `--page` untouched. Run every manual exercise with `--dry-run`. Commit subject: "Refuse to file or publish results from the wrong scope." |
| 1g | medium | sonnet | none | Pin the fleet workflow's half of the separation (D7, guard 1) in `scripts/tests/test_audit_workflow.py`: a test that no step in `.github/workflows/consistency-audit.yml` contains `--scope-file`; that every `audit-check.py` invocation in it carries `--github-org shakenfist`; and that the `manage-issues` and `update-docs` invocations carry no `--scope-file`. Read the file's existing helpers (around lines 64-131) and reuse them rather than parsing the YAML anew. Commit subject: "Pin the fleet audit to the fleet's own scope." |
| 1h | high | opus | none | Management-session verification; no commit unless a fix is needed, which goes back to the step that owns it. (1) `tools/audit-snapshot.sh ~/src/shakenfist <scratchpad>/snap/after` and `--diff` against 1a's: the expected diff is empty. A difference in a network check is re-run once before it is believed; any difference in a non-network check is a defect. (2) `pre-commit run --all-files`. (3) `python3 scripts/audit-check.py --repo-path . --repo-name development` reports what it did before. (4) External mode end to end, locally, against clones the operator names in the session and never in a file here: write a scope file in the scratchpad (outside every checkout), run `audit-check.py --scope-file` against each clone, confirm no `error` result, `merge-queue-config` and `github-security` report the plan sentence, every fleet-only check reports the fleet sentence; then `audit-manage-issues.py --results-dir <scratch> --scope-file <scratch file> --dry-run`. The results and the dry run stay in the scratchpad: nothing about them goes into this repository, its plan, or a commit message. Record here only "external dry run: no errors, plan-limited checks not applicable", or what failed. |

**Definition of done.** The snapshot diff is empty. A non-fleet
`--github-org` without a scope file, a scope file naming
`shakenfist`, a scope file inside the audited checkout, and a results
file from the other scope are each refused by a test. The two
plan-limited checks report `not_applicable` only under a declared
plan and a corroborating answer, by test. `FROZEN_GENERIC_CHECKS`
holds 43 ids. `pre-commit run --all-files` passes.

**Risks.** The largest is 1d reordering the results JSON, which is a
published artifact: the fleet-only and skip branches append in
registry order like everything else, and the snapshot would show a
reorder. 1e could have changed a fleet details string, since a
`ToolFailure` message that differs by a word moves every errored cell
on the compliance page; it is shaped to wrap `api_answer()` and
re-raise its failure untouched so that it cannot, and 1h's snapshot
checks that too.

### Phase 2: runner tooling, template and documentation

Effort: medium to plan, high for 2c, whose workflow holds another
organisation's writing token. Nothing in this phase runs in a fleet
audit; every file it adds is executed only by an external runner.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | sonnet | none | Add `tools/external-audit-leg.sh`, one audit leg of an external runner, so that the runner's workflow holds no logic. Inputs from the environment: `DEVELOPMENT_DIR` (the pinned checkout of this repository), `SCOPE_FILE`, `AUDIT_ORG` (the `scope` job's output of `external-scope.py org`), `AUDIT_REPO`, `AUDIT_GITHUB_PLAN` (its output of `plan`, possibly empty), `GH_TOKEN` (the read token), `RUNNER_TEMP`; fail with a message naming any that is unset, except `AUDIT_GITHUB_PLAN`, which may be empty. Steps, mirroring `consistency-audit.yml`'s audit job (lines 86-220) and reading it first: the Python floor check; the read-token probe (below); `gh repo clone "${AUDIT_ORG}/${AUDIT_REPO}" "${RUNNER_TEMP}/audit-target" -- --filter=blob:none`; skillsaw into its own `--clear` venv under `RUNNER_TEMP`, at the version in a `SKILLSAW_VERSION` variable at the top of the script, asserted with `--version`; `audit-check.py --scope-file "${SCOPE_FILE}" --github-org "${AUDIT_ORG}" --repo-name "${AUDIT_REPO}"` with `AUDIT_SKILLSAW` set, writing `${RUNNER_TEMP}/audit-result-${AUDIT_REPO}.json`; then `audit-raised.py` on it. The upload stays in the workflow. Quote every expansion; `set -euo pipefail`; shellcheck clean. Change `tools/check-audit-read-token.sh` to probe `AUDIT_PROBE_REPOSITORY` when set (default `GITHUB_REPOSITORY`), and, when `AUDIT_GITHUB_PLAN` is `free` and the probed repository is private, not require `security_and_analysis` (say so on stdout) while still requiring the GraphQL `deleteBranchOnMerge` answer, which proves Administration read. The leg sets `AUDIT_PROBE_REPOSITORY` to the target, because the read token is scoped to the targets and need not see the runner repository. Say in the script's comment that the GraphQL requirement is what makes 1e's free-plan `github-security` skip sound (D5). Extend `scripts/tests/test_check_audit_read_token.py` for both new variables, and confirm with it that the fleet's invocation (neither variable set) behaves exactly as before. Add `tools/external-audit-issues.sh`, the writing job's one step, so that the decisions which file issues are tested here rather than written into the adopter's copy. Inputs: `DEVELOPMENT_DIR`, `SCOPE_FILE`, `RESULTS_DIR`, `GH_TOKEN`, and `AUDIT_LIVE` and `DRY_RUN`, both possibly empty. It runs `audit-manage-issues.py --scope-file "${SCOPE_FILE}" --results-dir "${RESULTS_DIR}"`, adding `--dry-run` unless `AUDIT_LIVE` is exactly `true` and `DRY_RUN` is not exactly `true`; empty `DRY_RUN` is not `true`, because a scheduled run has no input, so the weekly run files once the operator sets `AUDIT_LIVE` and a dispatch files only with `dry_run: false` (open question 3). It reads the repository list from `external-scope.py repos` and expects `audit-result-<repo>.json` for each: with none present it exits 1 without running, because `audit-manage-issues.py` prints "No JSON result files found." and exits 0 on an empty directory; with some missing it runs on those present, so the other targets' issues are still filed and closed, then exits 1 naming each missing repository, so a lost leg reaches `report-failure` instead of a green run. Tests in a new `scripts/tests/test_external_audit_tools.py`, through `subprocess` with a fake `DEVELOPMENT_DIR` whose stub `audit-manage-issues.py` records its arguments: the four `AUDIT_LIVE` / `DRY_RUN` cases (`true`/empty is live; `true`/`true`, empty/empty and empty/`false` are dry runs); an empty results directory fails without running; a partial one runs and then fails naming the missing repository; and both scripts exit non-zero naming each unset required variable, while an empty `AUDIT_GITHUB_PLAN`, `AUDIT_LIVE` or `DRY_RUN` is accepted. Add to `scripts/tests/test_audit_workflow.py` a test that `SKILLSAW_VERSION` in the leg script equals the `skillsaw==` pin in `consistency-audit.yml`. Commit subject: "Add the external audit runner's scripts." |
| 2b | medium | sonnet | none | Give `tools/report-audit-failure.sh` an external variant: when `AUDIT_FAILURE_SCOPE=external`, the body drops the two sentences about the compliance page and `docs/audits/` and says instead that no consistency issues are being filed or closed in the repositories the runner's scope file names, keeping the run link and the hand-dispatch instruction, whose `gh workflow run consistency-audit.yml` names `external-consistency-audit.yml` instead (the template's file name, 2c). Default behaviour byte-identical; test both in the existing suite for that script (find it with `grep -rln report-audit-failure scripts/tests`, or add one beside `test_check_audit_read_token.py` if there is none). Commit subject: "Let the failure report describe an external runner." |
| 2c | high | opus | worktree | Write `templates/external-audit-runner/` (D8, D9): `external-consistency-audit.yml`, `audit-scope.example.toml` and `README.md`. The workflow: `on` the weekly cron `'0 18 * * 0'` and `workflow_dispatch` with a boolean `dry_run` input; `permissions: {}`; `concurrency` per ref, `cancel-in-progress: false`, as `consistency-audit.yml` lines 33-35 and the reasons above them. Jobs, all on `ubuntu-24.04` with `timeout-minutes`. Jobs share no filesystem, so every job checks out this repository at `DEVELOPMENT_SHA` into `development/`, and `scope`, `audit` and `manage-issues` also check out the runner repository for its scope file, each checkout with `persist-credentials: false`. `scope` runs `external-scope.py validate`, then `org`, `repos` and `plan`, and outputs all three; `audit` (matrix `fromJSON` over that list, `fail-fast: false`, `GH_TOKEN: secrets.AUDIT_READ_TOKEN` and nothing else, `AUDIT_ORG` and `AUDIT_GITHUB_PLAN` from the `scope` job's outputs, runs `development/tools/external-audit-leg.sh`, uploads `audit-<repo>` for 30 days); `manage-issues` (`needs: audit`, `if: ${{ !cancelled() && github.ref == format('refs/heads/{0}', github.event.repository.default_branch) }}` -- wrapped in `${{ }}` as `consistency-audit.yml` line 251 is, because a bare leading `!` is a YAML tag and does not parse -- `GH_TOKEN: secrets.AUDIT_TOKEN`, downloads with `pattern: audit-*` and `merge-multiple: true` into `audit-results/`, as `consistency-audit.yml` lines 278-283 do -- without `merge-multiple` each artifact lands in its own subdirectory, `audit-manage-issues.py` lists only the top level, and the job goes green having filed nothing -- then runs `development/tools/external-audit-issues.sh` (2a) with `AUDIT_LIVE: ${{ vars.AUDIT_LIVE }}` and `DRY_RUN: ${{ inputs.dry_run }}` in its `env:`, as `consistency-audit.yml` reads `vars.REVIEW_MARKS_APP_CLIENT_ID`; the script makes the dry-run decision, so the template fails closed: a scheduled run in a newly installed runner, where nobody has set the variable, is a dry run, and the cron cannot do the first live filing before the operator has decided to allow it; the `dry_run` input defaults to `true`); `report-failure` (`needs` every other job, as `consistency-audit.yml` line 515 does, so that a failed `manage-issues` reports; `if: failure()` on the default branch, `GH_TOKEN: github.token`, `permissions: issues: write`, runs `report-audit-failure.sh` with `AUDIT_FAILURE_SCOPE=external`). `DEVELOPMENT_SHA` is a top-level `env:` placeholder `<pinned commit of shakenfist/development>`; the checkout of this repository uses no token, since it is public. Every third-party action pinned to the sha `consistency-audit.yml` uses, with its version comment. The example scope uses `org = "example-external"`, the one placeholder D7 names, and two invented repositories, one showing a `skip` with a reason and a property with a reason. The README: what the runner is and why it must be private (results are logged and uploaded); creating the private repository; the two tokens -- fine-grained, resource owner the adopting organisation, selected repositories = the targets, `AUDIT_READ_TOKEN` with Metadata, Contents, Actions and Administration read, `AUDIT_TOKEN` with Issues read-write and Contents read -- and their 366-day lifetime limit; why they are repository secrets on GitHub Free and that anyone who can push a branch to the runner can read `AUDIT_TOKEN` (D8); the two `environment:` lines to add on a paid plan; choosing and moving the pin; the first run as a `dry_run` dispatch, and that no run, scheduled or dispatched, files anything until `AUDIT_LIVE` is set to `true`; and, per `docs/templates.md`, how drift is caught (D9), naming the token split across jobs and the default-branch gate on `manage-issues` as the two lines whose drift matters, saying that nothing in this repository can see the adopter's copy, and that the backstop left is the pinned `audit-manage-issues.py --scope-file` refusal, which confines even a drifted copy to the scope file's repositories. Add a test class to `scripts/tests/test_templates.py`: the example scope loads with `external_scope.load()`; in the template workflow `AUDIT_TOKEN` appears only in `manage-issues`, `AUDIT_READ_TOKEN` only in `audit`, the writing job is gated on the default branch, its download sets `merge-multiple: true`, its issue step runs `external-audit-issues.sh` with `vars.AUDIT_LIVE` and the `dry_run` input in its `env:` and no other step calls `audit-manage-issues.py`, `report-failure` needs `manage-issues`, the `dry_run` input defaults to `true`, and no checkout persists credentials. Run actionlint on the template by hand (`actionlint templates/external-audit-runner/external-consistency-audit.yml`) as well as pre-commit. Commit subject: "Add a template for an external audit runner." |
| 2d | medium | sonnet | none | Document the class generically, naming no adopter (D7, guard 6). New `docs/external-audit-targets.md`: what an external target is; the principle that makes a check generic (copy D3's paragraph, adapted) and where the classification lives (`generic` on each check, frozen in `FROZEN_GENERIC_CHECKS`), with the current list generated by nothing -- tell the reader to read the registry, e.g. `python3 -c` one-liner from `scripts/`; the scope file schema (D4) with the example from the template; plan-limited features (D5), including that the `github-security` skip is sound only while the leg probes the target and requires the GraphQL answer; the separation guarantees (D7) as a list with the test that holds each code guard and the review that holds each convention; the trust boundary of a free-plan runner (D8); and one mermaid flowchart showing the fleet pipeline and an external pipeline side by side with no edge between their results, issues or page. Link it from `docs/consistency-audits.md` (a short *External targets* section after *Bringing a repository into scope*, and in *Related*; and make 1b's backticked mention in *Adding a criterion* a link), from `docs/audits/README.md` (one sentence: repositories outside the organisation are audited from their own organisation and are not listed here; it goes after the paragraph beginning "The `actions` repository", not between the excluded bullets and it, and must contain neither that phrase nor "are **excluded**", because `scripts/audit/scope.py` splits the page on both (`EXCLUDED_START`, `EXCLUDED_END`) and a second occurrence makes `scope-coverage` file an issue against this repository; nor may it say "<name> is audited for the ... checks, and nothing else", which `PARTIAL_SCOPE` (`scope.py:89-91`) collects from anywhere on the page and refuses a second time for the same name; re-run `python3 -m unittest scripts.tests.test_registry`, whose `AuditScopeIsStatedOnceTest` reads those parses), and from `README.md`'s documentation links only if that list links the other audit pages. In `docs/external-audit-targets.md`, also say that the copied-text criteria (`plan-shared-blocks`, `push-audit`, `plan-template`) hold an external target to the canonical blocks of the runner's pinned commit, so moving the pin is what adopts a block version bump. The indexes, each by name: `ARCHITECTURE.md`'s audit-package list gains `audit/external_scope.py` beside `audit/scope.py`, with `scripts/external-scope.py` as its command-line face; its `tools/` bullet gains `external-audit-leg.sh` and `external-audit-issues.sh`; `README.md`'s *Templates* list gains `templates/external-audit-runner/`; and `docs/templates.md`'s *When a template stays a template* gains this template as a case, in D9's terms: a stub at `@main` would change what files issues in another organisation on every merge here, a pinned one saves nothing, and nothing here can read the adopter's copy to compare it. `AGENTS.md`: one bullet under *Working on the consistency audits* -- never write the name of an external target's organisation or repositories into this repository, including fixtures; external scope reaches the audit only through `--scope-file`. Run `tools/mermaid-lint.sh` and `pre-commit run --all-files`. Commit subject: "Document external audit targets." |
| 2e | high | opus | none | Management-session review of the phase as a whole: read 2c's workflow line by line against `consistency-audit.yml` for every guard D7 and D8 name; a case-insensitive `grep -rn` over the whole tree for the adopting organisation's name and each private repository name, which the operator gives in the session, expecting the organisation's name only in this plan's prose and in its row of `docs/plans/index.md`, and no private repository name anywhere (D7's documents must have neither); confirm every organisation in a test fixture is `shakenfist` or `example-external` (guard 5); `pre-commit run --all-files`. |

**Definition of done.** The template's workflow passes actionlint and
the new template test, and `external-audit-issues.sh` is tested on
all four dry-run cases and on a missing result. The example scope loads. The fleet's probe and
failure report behave byte-identically with their new variables
unset. `docs/external-audit-targets.md` is linked from the three
places 2d names and names no adopter.

### Phase 3: runner repository and dry run

Effort: medium to plan; mostly operator work. Planned in detail by
`next-phase` once phase 2 has merged, in this section. Nothing in
this phase writes to this repository except the close-out of phase 2.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | Operator | - | - | Create the private runner repository in the adopting organisation; copy the template in; set `DEVELOPMENT_SHA` to phase 2's merge commit; write the scope file naming the two targets with a reason each and `github_plan = "free"`. Before adding the secrets, try to create an `audit-write` environment with a default-branch deployment policy: if GitHub offers it, take that shape and the README's two `environment:` lines; if it refuses, record the refusal in the runner's plan as D8's evidence. Leave the `AUDIT_LIVE` repository variable unset: until phase 4 sets it, every run, the weekly cron's included, is a dry run. |
| 3b | Operator | - | - | Mint `AUDIT_READ_TOKEN` and `AUDIT_TOKEN` as the template README says, confirm the organisation allows fine-grained tokens and record their expiry dates in the runner repository, and add both as repository secrets. |
| 3c | medium | sonnet | none | In the runner repository only, dispatch the workflow with `dry_run: true` and read the run: every leg passed its probe; no result is `error`; `merge-queue-config` and `github-security` carry the plan sentence and every fleet-only check the fleet sentence; the `manage-issues` log lists what it would file. Report to the management session, not to any file in this repository. |
| 3d | Operator | - | - | Review the dry run and decide any `skip` or property, each with its reason, in the scope file. Approve, or not, the live filing in phase 4. |

`Merged` for this phase is `private runner repository` (D10). Record
here only whether the dry run met 3c's criteria.

### Phase 4: first live run

Effort: medium. The live filing is the one irreversible event in the
plan: it puts issues in the targets under the adopting organisation's
token.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | Operator | - | - | Only after 3d approved it: set the runner's `AUDIT_LIVE` repository variable to `true`, then dispatch the first live run with `dry_run: false`, or let the schedule run it. |
| 4b | medium | sonnet | none | Confirm from the runner's log and from `gh issue list --label consistency` on the two targets that issues were filed only there, all titled `Consistency: <issue_title>` from the registry; and that the next scheduled run of `consistency-audit.yml` here changed nothing it would not have changed anyway -- no new row, no new repository on `compliance.md`, no issue filed outside `shakenfist`. Report counts to the session only. |
| 4c | low | sonnet | none | After the second scheduled run, confirm it filed no duplicates and edited only bodies whose results changed. |

`Merged` for this phase is `private runner repository` (D10).

### Phase 5: push audit

Effort: medium to plan. Runs `PUSH-AUDIT.md` over the recorded
`Merged` commits of phases 1 and 2, with `AUDIT_RANGE` set as the
runbook says for a merged landing. Phases 3 and 4 are audited, if at
all, by the runner repository's own review (D10); this phase says so
rather than auditing nothing silently.

On top of the runbook, three questions this plan's blast radius
raises:

1. Does anything in the range, or anything added to this repository
   since phase 1, name the adopting organisation's repositories or
   quote a finding about them? Grep with the names the operator gives
   in the session, which are never written to a file here.
2. Can any path take a result from one scope into the other's writing
   job? Read `audit-manage-issues.py` and `audit-update-docs.py`'s
   refusals and their tests as an attacker holding one results
   directory would.
3. Can a repository under audit influence which checks it is held to?
   Read `external_scope.load()`'s refusal of a path inside the
   checkout, and `run_all()`'s gating, against D6.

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

For this plan in particular:

* A fleet snapshot taken before phase 1 and after it compares equal:
  no fleet verdict, details string or issue body moved.
* `FROZEN_GENERIC_CHECKS` holds the 43 ids in the appendix, and a
  new criterion is fleet-only until somebody decides otherwise.
* Each of D7's four code guards has a test that fails when the guard
  is removed, and step 2e's review found the two conventions held.
* An external dry run reports no `error` on either target, and the
  two plan-limited checks report `not_applicable` with the plan as
  the reason.
* The first live run filed issues in the two targets and nowhere
  else, and the fleet's next run was unchanged by it.
* No file in this repository names a repository of the adopting
  organisation or quotes a finding about one.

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

This plan changes both of the files that usually stay put. `AGENTS.md`
gains one convention (external scope arrives only through
`--scope-file`, and no adopter's names are written here), and
`ARCHITECTURE.md` one component (`audit/external_scope.py`), both in
step 2d. `docs/external-audit-targets.md` is new and holds the rest;
`docs/consistency-audits.md` gains the `generic` decision in
*Adding a criterion* (1b) and a short *External targets* section
(2d). `README.md` changes only if its documentation links already
list the audit pages.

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

* Opting an external target *into* a fleet-only check, for an
  adopter that has taken up the fleet's Renovate preset or review
  tracking. The scope file refuses it today (D4).
* A test for D7's guard 5 as an allowlist: every organisation a
  fixture under `scripts/tests/` names is `shakenfist` or matches
  `example-*`. It needs a reliable way to find the organisation in a
  fixture, which today is spelt several ways.
* A private compliance view for external targets, rendered in the
  runner repository from the same results. Issues are enough to start.
* An external counterpart of `scope-coverage`: reconcile the scope
  file against the adopting organisation's listing, in the runner
  repository, so a new repository there is decided rather than
  invisible.
* `merge_queue_is_serial()` (`scripts/audit/checks/merge_queue.py`)
  reads the branch rules a second way rather than through
  `branch_rules()`. Harmless while `merge-group-cancellation` is
  fleet-only; route it through the one helper if that ever changes.
* `AUDITED_CALLEE_PREFIXES` and `ScopeCoverage.applies()` both assume
  the fleet's organisation. Both checks are fleet-only, so neither is
  reached externally; make them organisation-aware before either
  becomes generic.
* One source for the skillsaw pin. It is written in
  `consistency-audit.yml`, `ci.yml` and, after phase 2, the external
  leg script; a test holds the last to the first.
* An issue filed by an external runner links the specification at
  `main`, while the check that filed it is the runner's pinned
  commit, so the two can disagree. Linking the pinned commit needs the
  commit to reach `audit-manage-issues.py`.
* A GitHub App identity for the runner's tokens instead of
  fine-grained personal access tokens, as #352 proposes for the
  fleet's read token.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

None yet.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->

**In this plan.** Before phase 1 starts, confirm two things with the
operator, because neither can be derived from the repository and
every later step assumes both: the classification in the appendix,
its **boundary** rows in particular; and D8, that the runner's tokens
are repository secrets because the adopting organisation is on GitHub
Free, rather than a reason to upgrade it.

## Appendix: the generic classification

All 74 registered checks as of `a735032`, in registry order, by the
principle in D3. Forty-three are generic and thirty-one fleet-only.
A generic check can still be `not_applicable` to a given repository
for its own reasons -- the Rust lints where there is no
`Cargo.toml`, the npm checks where there is no `package.json` -- and
that is its own `applies()` speaking, not this classification.

Rows marked **boundary** are the calls most worth arguing about; the
reasoning for each is in the row.

| Module | Check | Class | Why |
|--------|-------|-------|-----|
| llm_docs | llm-tooling | generic | |
| llm_docs | llm-doc-structure | generic | |
| llm_docs | llm-context-lint | generic | skillsaw is a public tool the leg installs |
| llm_docs | llm-context-lint-ci | generic | |
| llm_docs | llm-doc-naming | generic | |
| docs_content | readme-structure | generic | |
| docs_content | readme-absolute-links | generic | |
| docs_content | docs-external-links | generic | |
| docs_content | diagram-format | generic | |
| docs_content | docs-line-references | generic | |
| mermaid_lint | mermaid-lint-ci | fleet-only | requires a caller of `shakenfist/actions/mermaid-lint` |
| plans | plan-phase-references | generic | |
| plans | plan-source-references | generic | |
| plans | plan-history-in-source | generic | |
| plans | plan-index | generic | |
| plans | plan-audit-phase | generic | **boundary**: a convention written here, adopted by copying text |
| plans | push-audit | generic | **boundary**: compares shared blocks against this repository's canonical copies, which the pinned checkout carries |
| plans | plan-template | generic | **boundary**: as `push-audit` |
| plans | plan-retirement | generic | |
| plan_blocks | plan-shared-blocks | generic | **boundary**: as `push-audit` |
| release | release-process | fleet-only | the fleet's one release shape (`release.yml`, `RELEASE-SETUP.md`, the shared release gate) |
| packaging | renovate | fleet-only | requires the fleet Renovate preset |
| packaging | pin-indirect-dependencies | fleet-only | the fleet's generated indirect-dependency block |
| packaging | dependency-name-normalization | generic | |
| packaging | pyproject-usage | generic | **boundary**: the survey listed Python packaging as fleet-specific; a `not_python` property with a reason covers incidental Python |
| packaging | version-file-gitignore | generic | |
| packaging | release-artifacts-exclude-plans | generic | applies only where something is packaged from the root |
| packaging | console-logging | fleet-only | a rule about the `shakenfist_utilities` logging helper |
| packaging | header-sanitization | generic | |
| packaging | python-version-targeting | generic | **boundary**: as `pyproject-usage` |
| packaging | rust-unwrap-lint | generic | **boundary**: the survey listed `rust-*` as fleet-specific; it is clippy configuration with no fleet dependency |
| packaging | flake8wrap | fleet-only | measures the fleet's `tools/flake8wrap.sh` |
| packaging | unused-declared-dependency | generic | |
| packaging | undeclared-direct-dependency | fleet-only | measured against the fleet's generated pin block |
| packaging | renovate-lockstep-groups | fleet-only | part of the fleet Renovate policy |
| npm_dependencies | npm-pin-indirect-dependencies | generic | |
| npm_dependencies | npm-unused-declared-dependency | generic | |
| npm_dependencies | npm-undeclared-direct-dependency | generic | |
| runners | self-hosted-runners | fleet-only | the fleet's runner pool |
| runners | static-runner-tags | fleet-only | the fleet's runner labels |
| runners | vm-runner-size | fleet-only | the fleet's runner labels |
| runners | cloud-runner-size | fleet-only | the fleet's runner labels |
| distros | eol-distro | generic | the end-of-life table is about distributions, not the fleet |
| distros | eol-producers | fleet-only | measures the fleet's runner-label producers |
| ci_review_automation | ci-review-automation | fleet-only | requires `shakenfist/actions` review workflows |
| ci_workflows | workflow-permissions | generic | |
| ci_workflows | pre-commit-config | generic | |
| ci_workflows | devpi-fallback | fleet-only | the fleet's devpi cache |
| ci_workflows | devpi-stale-ip | fleet-only | the fleet's devpi cache |
| ci_lane_filters | expensive-lane-path-filter | fleet-only | "expensive" is the fleet's `vm` runner pool |
| ci_lane_filters | review-scope-ci | fleet-only | this repository's review tracking |
| merge_queue | merge-group-cancellation | fleet-only | **boundary**: its cost model is the fleet's shared runner pool, and it treats any `shakenfist/` callee as audited |
| ci_workflows | secret-scanning-ci | generic | |
| fuzz_nightly | fuzz-nightly-reporting | generic | |
| ci_workflows | scheduled-workflow-health | generic | |
| ci_workflows | reusable-workflow-secrets | generic | |
| ci_workflows | pre-commit-node-version | generic | |
| review | review-marks-pre-commit | fleet-only | this repository's review tracking |
| review | review-coverage | fleet-only | this repository's review tracking |
| review | review-scope-completeness | fleet-only | this repository's review tracking |
| review | review-tracking-templates | fleet-only | this repository's review tracking |
| review | sfui-vendor | fleet-only | sfui |
| github_config | export-repo-config | fleet-only | requires the `shakenfist/actions` reusable workflow |
| github_config | default-branch-naming | fleet-only | the fleet's `develop` branching |
| github_config | github-security | generic | plan-limited on a private repository (D5) |
| github_config | delete-branch-on-merge | generic | |
| github_config | merge-queue-config | generic | plan-limited on a private repository (D5) |
| github_config | release-merge-queue | fleet-only | **boundary**: keyed to the fleet's `release.yml` and its CI gate |
| github_config | release-environment-protection | fleet-only | **boundary**: as `release-merge-queue` |
| github_config | bypass-actor-identity | fleet-only | the fleet's review-marks App and environment |
| github_config | moving-ref-source-protection | fleet-only | measures the fleet's moving-ref sources |
| github_config | scope-coverage | fleet-only | measures the organisation |
| source_size | source-size-ratchet | generic | **boundary**: requires the template copied verbatim; copied text, no runtime dependency |
| source_size | rust-function-length-lint | generic | **boundary**: as `rust-unwrap-lint` |
