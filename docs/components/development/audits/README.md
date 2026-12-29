# Consistency Audit Specifications

Every Shaken Fist project is expected to be packaged, documented,
tested and automated the same way. This directory is the statement of
what that means: one file per criterion, each defining what we check
and why, and linking the template that implements it.

Who currently passes what is on [compliance.md](/components/development/audits/compliance/),
regenerated weekly by the consistency audit and committed by
it. It is the only generated file here; every criterion page beside it
is hand-written, and each links its own section of the compliance
page.

It sits under `docs/` so that it publishes to shakenfist.com with
everything else. What we hold a project to is documentation, and a
criterion nobody outside the fleet can read is a criterion nobody
outside the fleet can meet.

## How audits work

Each file here is independently checkable, so an agent can be spawned
per criterion to check every project against it in parallel.

`docs/consistency-audits.md` is the working reference for the system as
a whole: what a run does, how issues are filed and closed, how
the compliance tables are regenerated, how to add a criterion, and how
to bring a repository into scope. Read it before adding a file here --
a new criterion is a check class and this specification, and a
specification on its own does not measure anything.

Every criterion reads an audited repository the same way, so the
specifications do not repeat it. A path that is not a regular file
inside the repository once symlinks are followed -- a dangling link, a
directory, a link pointing out of the clone -- is absent, and so is a
file over 2 MiB, which is declined rather than judged on a prefix. A
repository can therefore neither point the audit at a file it does not
contain nor make it read without end.

One criterion departs from that, and says so on its own page:
[merge-process.md](/components/development/audits/merge-process/) asks whether a path the audited
document names is *present in the clone* rather than whether the audit
would read it, so a file over the cap is present and a directory
occupying the name is too. It reads none of them; it only asks whether
the name is occupied, and a path resolving out of the clone is still
refused. The reason is that the paths in question are a scanner's
configuration files, which can be larger than the cap, and reporting
one missing would be a false finding. Where that criterion needs a
regular file -- a path its document invokes as a command -- it asks for
one separately.

## File structure

Each audit file follows this structure:

```markdown
# Audit: <name>

## What we check
<concise description of the audit criterion>

## Template
Template: `templates/<name>/`
See: `templates/<name>/README.md`

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#<name>).
```

The whole file is hand-written, including that link -- the anchor is
the file's own basename, and the section it points at appears on
[compliance.md](/components/development/audits/compliance/) at the next run after the check is
registered. Never put a `consistency-audit` marker block in a
criterion page: the generated block carries a timestamp that moves
every run, and a file carrying it can never hold a human review mark,
which is why the tables were moved to one page in the first place.

## In-scope projects

The following projects are subject to consistency audits:

- actions
- agent-python
- andris
- client-python
- client-python-k3s
- client-python-ova
- clingwrap
- cloudgood
- development
- divergulent
- hunkydory
- instar
- kerbside
- kerbside-client
- kerbside-patches
- library-utilities
- occystrap
- ryll
- shakenfist
- sfui
- teneral
- uncalibrated-sextant
- visual-digest-rust

Seven projects are in scope for part of the audit only:

- private-ci is audited for the `plan-phase-references`,
  `plan-source-references`, `plan-index`, `plan-template`,
  `plan-retirement`, `eol-producers` and `sfui-vendor` checks, and
  nothing else. It is internal tooling and excluded from the
  conventions, but it vendors sfui and a vendored copy drifts
  silently: nothing in the consumer fails when the copy falls behind,
  or when someone edits it in place and the next sync discards the
  edit. It also owns the runner-label producer definitions
  `eol-producers` checks against the end-of-life table, so that
  applies too. It plans like the rest of the fleet too, so the four
  criteria that report a defect in a plan as written apply, and
  `plan-retirement` with them: a plan index is maintained here like
  anywhere else, and retirement maintains that page rather than
  changing how a plan is written. Its table records no status, so
  nothing in it is eligible and the criterion reports those plans on a
  passing result instead -- which is the only place the fleet's
  largest statusless table is visible at all. The three that do not
  are `plan-audit-phase`, because the plans written there before it
  adopted the template track progress as checkpoint sections rather
  than as a phase table and enabling it would file an issue for a
  retrofit nobody has decided to do; `push-audit`, which has no
  `PUSH-AUDIT.md` to read until that changes; and
  `plan-history-in-source`, which comes in with `push-audit`, since
  that runbook carries the rule it measures. It is not expected to
  grow a `pyproject.toml`, a renovate config, release workflows, or a
  `develop` branch.

- images is audited for the `eol-distro` and `security-policy`
  checks, and nothing else. It is built fresh every night and the
  fleet's CI boots on its output, but it is excluded from the
  conventions because auditing it fully would file findings for
  conventions its own plan has not adopted, as a deliberate decision
  rather than a side effect of this one. `eol-distro` turns the
  compliance already confirmed by hand into a verdict the audit
  reports on a schedule, without manufacturing the rest, and
  `security-policy` applies because it is public.

- divergulent-reviews is audited for the `security-policy` check, and
  nothing else.
- homebrew-tap is audited for the `security-policy` check, and nothing
  else.
- reproducables is audited for the `security-policy` check, and
  nothing else.
- sonobouy is audited for the `security-policy` check, and nothing
  else.
- uefi-latency-guest is audited for the `security-policy` check, and
  nothing else.

  These five are excluded from the conventions for the reasons given
  under Excluded projects below, but each is public, private
  vulnerability reporting is enabled on every public repository, and
  the fleet's `SECURITY.md` is what tells a reporter how a report is
  handled.

### Excluded projects

The following projects are **excluded** from these criteria, because
they are internal only tooling, historical archive repositories, or
not projects in the sense these criteria mean:

* ansible-modules
* client-js
* client-go
* deploy
* divergulent-reviews
* homebrew-tap
* images
* jenkins-private
* loadtest
* ostrich
* performance
* private-ci
* reproducables
* sonobouy
* symbolicmode
* terraform-provider-shakenfist
* uefi-latency-guest
* website

`divergulent-reviews`, `homebrew-tap`, `performance`,
`reproducables`, `sonobouy` and `uefi-latency-guest` were confirmed
on 2026-10-05 to have no `.github/workflows/` directory, no container
build file and no top-level `templates/`, so `eol-distro` would
report `not applicable` for every one of them; that is why they stay
excluded, which is narrower and truer than the reasons the list
gives above. All but `performance` are public, so each is audited for
`security-policy` alone, as the partial-scope paragraph says.

The `actions` repository is audited despite being tooling: the whole
fleet depends on it for its composite actions and reusable workflows,
so it is held to the same standards as anything else. `development`,
this repository, is audited for the same reason turned around -- it is
where these criteria and the tooling that enforces them are written,
so an exemption here is one the authors of the standard write for
themselves.

Some criteria do not apply to either. Neither has Python to package
-- which takes `pyproject-usage` and `python-version` both out of
scope -- and both keep `main` as their default branch: `actions`
because every consumer pins to `@main`, `development` because it
publishes no releases and so has no release branch for `develop` to
integrate against.

All scoping and exemptions live in `REPO_OVERRIDES` in
`scripts/audit/repo.py`, so they are reported as N/A with the reason
attached rather than quietly disappearing from the table.

## Audit index

| File | Criterion |
|------|-----------|
| [llm-tooling.md](/components/development/audits/llm-tooling/) | AGENTS.md, ARCHITECTURE.md, Claude skills |
| [llm-doc-structure.md](/components/development/audits/llm-doc-structure/) | AGENTS.md and ARCHITECTURE.md are a summary and an index, detail lives in docs/ |
| [llm-context-lint.md](/components/development/audits/llm-context-lint/) | Agent context passes skillsaw at error severity, and every skill actually loads |
| [llm-context-lint-ci.md](/components/development/audits/llm-context-lint-ci/) | skillsaw runs in pre-commit and CI, not just in the weekly audit |
| [llm-doc-naming.md](/components/development/audits/llm-doc-naming/) | Agent instructions live in AGENTS.md, not in a file named for one vendor |
| [release-process.md](/components/development/audits/release-process/) | pyproject.toml, release.yml, RELEASE-SETUP.md |
| [ci-review-automation.md](/components/development/audits/ci-review-automation/) | Automated review, developer automation workflows |
| [renovate.md](/components/development/audits/renovate/) | Renovate for dependency bumps |
| [renovate-lockstep-groups.md](/components/development/audits/renovate-lockstep-groups/) | Dependency families released in lockstep bump as one pull request |
| [pin-indirect-dependencies.md](/components/development/audits/pin-indirect-dependencies/) | Pinning transitive dependencies |
| [dependency-name-normalization.md](/components/development/audits/dependency-name-normalization/) | One spelling per pinned distribution |
| [unused-declared-dependency.md](/components/development/audits/unused-declared-dependency/) | Declared dependencies are imported, or carry a recorded reason they are not |
| [undeclared-direct-dependency.md](/components/development/audits/undeclared-direct-dependency/) | Nothing imported is left resting on a generated transitive pin |
| [npm-pin-indirect-dependencies.md](/components/development/audits/npm-pin-indirect-dependencies/) | package-lock.json is committed, lockfileVersion 2 or later, and honoured by CI |
| [npm-unused-declared-dependency.md](/components/development/audits/npm-unused-declared-dependency/) | Declared npm dependencies are imported, run, or named where they are used |
| [npm-undeclared-direct-dependency.md](/components/development/audits/npm-undeclared-direct-dependency/) | Nothing imported is left resting on a transitive npm resolution |
| [export-repo-config.md](/components/development/audits/export-repo-config/) | Repo configuration export |
| [default-branch-naming.md](/components/development/audits/default-branch-naming/) | Default branch conventions |
| [github-security.md](/components/development/audits/github-security/) | Dependabot, secret scanning, CodeQL |
| [mach33labs-links.md](/components/development/audits/mach33labs-links/) | The GitHub Website field and the package manifest link to mach33labs.com, directly or through a project site that does |
| [security-policy.md](/components/development/audits/security-policy/) | SECURITY.md is the template's, and private vulnerability reporting is enabled |
| [delete-branch-on-merge.md](/components/development/audits/delete-branch-on-merge/) | Branches are deleted automatically when a PR merges |
| [merge-queue-config.md](/components/development/audits/merge-queue-config/) | Merge queues process entries serially, without speculative stacking or merge batching |
| [release-merge-queue.md](/components/development/audits/release-merge-queue/) | A repository that releases from its default branch merges to it through a merge queue |
| [release-environment-protection.md](/components/development/audits/release-environment-protection/) | Every environment a release job names exists, has a required reviewer, and deploys only from tags |
| [bypass-actor-identity.md](/components/development/audits/bypass-actor-identity/) | The review-marks environment admits only the default branch (measured), and every default-branch bypass actor is an identity only reviewed code can use (confirmed by a reviewer) |
| [moving-ref-source-protection.md](/components/development/audits/moving-ref-source-protection/) | A repository the fleet consumes at a moving ref requires a pull request and reported status checks to reach its default branch |
| [merge-group-cancellation.md](/components/development/audits/merge-group-cancellation/) | Superseded merge group runs are cancelled, not left building clouds |
| [security-sanitization.md](/components/development/audits/security-sanitization/) | HTTP header and file path sanitization |
| [workflow-standards.md](/components/development/audits/workflow-standards/) | Permissions, naming, self-hosted runners, static runner tags, vm runner size, devpi cache fallback, devpi cache address, linting, review marks, review scope, PIPESTATUS, flake8wrap |
| [cloud-runner-size.md](/components/development/audits/cloud-runner-size/) | Jobs that build a nested test cloud ask for a cloud runner size, not the plain size beside it |
| [expensive-lane-path-filter.md](/components/development/audits/expensive-lane-path-filter/) | Expensive PR lanes skip docs-only and review-marks-only changes |
| [fuzz-nightly-reporting.md](/components/development/audits/fuzz-nightly-reporting/) | Fuzz targets run nightly and file issues for crashes, rather than gating the merge queue |
| [scheduled-workflow-health.md](/components/development/audits/scheduled-workflow-health/) | No workflow that fires unattended has failed without ever succeeding |
| [reusable-workflow-secrets.md](/components/development/audits/reusable-workflow-secrets/) | Reusable workflows are passed named secrets, never `secrets: inherit` |
| [pre-commit-node-version.md](/components/development/audits/pre-commit-node-version/) | Pre-commit hooks built with Node pin a Node line rather than fetching the newest release |
| [fork-guards.md](/components/development/audits/fork-guards/) | A repository a fork's pull request can reach on a self-hosted runner declares how it handles fork pull requests, and its jobs match |
| [fork-inventory.md](/components/development/audits/fork-inventory/) | A repository that relies on approval for fork pull requests describes each self-hosted job a fork can reach, with an exposure level and a reason |
| [console-logging.md](/components/development/audits/console-logging/) | Console script logging setup |
| [python-version.md](/components/development/audits/python-version/) | Python version targeting and type hints |
| [pyproject-usage.md](/components/development/audits/pyproject-usage/) | Python projects use pyproject.toml |
| [version-file-gitignore.md](/components/development/audits/version-file-gitignore/) | Generated version files are gitignored |
| [release-artifacts-exclude-plans.md](/components/development/audits/release-artifacts-exclude-plans/) | Release artifacts built from the repository root do not ship docs/plans |
| [rust-unwrap-lint.md](/components/development/audits/rust-unwrap-lint/) | Rust projects lint against production unwrap() |
| [readme-absolute-links.md](/components/development/audits/readme-absolute-links/) | Top-level README.md links are absolute |
| [docs-external-links.md](/components/development/audits/docs-external-links/) | Links out of docs/ resolve inside docs/, or else are absolute |
| [readme-structure.md](/components/development/audits/readme-structure/) | Top-level README.md is a pitch, detail lives in docs/ |
| [plan-phase-references.md](/components/development/audits/plan-phase-references/) | Docs describe current behaviour, not plan phase history |
| [diagram-format.md](/components/development/audits/diagram-format/) | Diagrams of structure and flow are mermaid, not drawn in ASCII |
| [docs-line-references.md](/components/development/audits/docs-line-references/) | Documentation names code by symbol, not by line number |
| [reading-guide.md](/components/development/audits/reading-guide/) | A codebase carries a reading guide, and the README says so |
| [mermaid-lint-ci.md](/components/development/audits/mermaid-lint-ci/) | Repositories with mermaid diagrams render them in CI, so a broken one fails the build |
| [plan-source-references.md](/components/development/audits/plan-source-references/) | Plan references in source and configuration still resolve |
| [plan-history-in-source.md](/components/development/audits/plan-history-in-source/) | Source and configuration give the reason for the code, not the plan phase, decision or step that produced it |
| [plan-index.md](/components/development/audits/plan-index/) | docs/plans/index.md layout, date ordering, plan coverage and the status vocabulary |
| [plan-audit-phase.md](/components/development/audits/plan-audit-phase/) | Master plans end with a phase that runs PUSH-AUDIT.md over the whole plan's work |
| [push-audit.md](/components/development/audits/push-audit/) | PUSH-AUDIT.md naming, versioned shared blocks, and an AGENTS.md reference to it |
| [plan-template.md](/components/development/audits/plan-template/) | PLAN-TEMPLATE.md shared blocks, including the sub-agent model roster and the push-audit phase |
| [plan-retirement.md](/components/development/audits/plan-retirement/) | Plans whose index row went terminal more than 90 days ago have been retired |
| [plan-shared-blocks.md](/components/development/audits/plan-shared-blocks/) | Plans still being executed carry the current version of every shared block they embed |
| [test-coverage.md](/components/development/audits/test-coverage/) | Unit and functional test coverage |
| [secret-handling.md](/components/development/audits/secret-handling/) | Secret scanner in CI, credentials kept out of logs |
| [review-coverage.md](/components/development/audits/review-coverage/) | Human review backlog stays under threshold in repos with review tracking |
| [review-scope-completeness.md](/components/development/audits/review-scope-completeness/) | Nothing leaves the human review queue by omission from the scope config |
| [review-tracking-templates.md](/components/development/audits/review-tracking-templates/) | The review tracking CI files are byte-identical to their templates |
| [sfui-vendor.md](/components/development/audits/sfui-vendor/) | Vendored sfui copies are verbatim and current |
| [scope-coverage.md](/components/development/audits/scope-coverage/) | Every repository in the organisation is audited or documented as excluded |
| [eol-distro.md](/components/development/audits/eol-distro/) | Nothing runs on, or is built from, a distribution release that has reached end of life |
| [eol-producers.md](/components/development/audits/eol-producers/) | No runner label is offered for a distribution release that has reached end of life |
| [source-size-ratchet.md](/components/development/audits/source-size-ratchet/) | The source size ratchet is adopted verbatim, hooked into pre-commit, and reached by CI |
| [rust-function-length-lint.md](/components/development/audits/rust-function-length-lint/) | Rust projects lint against over-long functions, and explain each exemption |
| [merge-process.md](/components/development/audits/merge-process/) | A repository that has ever had a pull request opened from a fork carries MERGE-TEMPLATE.md, with the current shared blocks and a Wave 0 step naming tools it has |
| [third-party-action-pinning.md](/components/development/audits/third-party-action-pinning/) | Every third-party `uses:` in a workflow or composite action names a full commit sha |
| [test-tooling-separation.md](/components/development/audits/test-tooling-separation/) | Tests of a repository's own tooling are kept apart from tests of what it ships |
| [audit-range-template.md](/components/development/audits/audit-range-template/) | A push audit's range script is the shared one, byte for byte, with its tests named in a workflow |

## Beyond the audits

Everything here is a criterion because it can be stated plainly and,
mostly, measured. That is not the whole of what we want from a
project. We should be proud of our shared work: a regular holistic
review of each project should ask what could be improved or tightened
up with a refactor, and we should not be scared of a large refactor
that delivers a large benefit -- while equally avoiding change for
change's sake.
