# Fork guards across the audited fleet

## Prompt

Before responding to questions or discussion points in this document,
explore this repository thoroughly. Read `scripts/audit/` -- the check
base class, the registry, the repository-reading helpers in
`audit/repo.py` and `audit/files.py` -- and the specifications in
`docs/audits/`, and ground your answers in what the audit actually does
today. Do not speculate about the checker when you could read it
instead. Where a question touches on GitHub Actions semantics (how
`runs-on` labels are matched, what a fork pull request can and cannot
reach, when fork workflow approval is required, what a `workflow_call`
inherits), research as needed to give a confident answer. Flag any
uncertainty explicitly rather than guessing.

Consult `ARCHITECTURE.md` for how the audit is assembled,
`docs/consistency-audits.md` for what a run does and the six files a
new criterion needs, `docs/audits/README.md` for the house format of a
specification, and `templates/` with the `template-resync` skill for
how a template reaches its adopters.

The reference implementation for everything this plan proposes is
`shakenfist/ryll`: `tools/check-fork-guards.py`,
`tools/test-check-fork-guards.sh`, the guard on each self-hosted job in
its workflows, the `ALLOWED` table, and the threat model in its
`docs/ci.md`. Read those before writing anything here.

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

The fleet's `vm` and `static` runners hold `/srv/github/id_ci` -- the
key to every node in the CI mesh -- and the `~/.shakenfist`
credentials the conductor's cloud-init writes onto each fresh runner. A
self-hosted job that runs a pull request's own code therefore hands
whoever opened that pull request the mesh key, unless the job refuses
to run for a fork. `shakenfist/ryll` refuses by carrying

    github.event.pull_request.head.repo.full_name == github.repository

in the `if:` of every such job, and `tools/check-fork-guards.py` is
what goes red when a new job arrives without one or a merge resolution
drops a copy. Its own documentation is explicit that the guard is not
the security boundary -- a fork can edit a workflow in the same pull
request that removes a guard, so what protects the fleet is GitHub's
fork workflow approval plus the reviewer reading `.github/` first.
The guard is what stops an *unreviewed* fork pull request reaching a
runner once somebody has pressed approve, and the checker is what
stops the guard going missing in silence.

ryll has the only checker of its kind, but it is not the only checker:
`shakenfist/actions` asserts the guard from a unit test,
`test_every_vm_lane_carries_the_fork_guard` in
`tests/test_workflow_references.py:1206`, which walks every workflow
with a `pull_request` trigger and requires the comparison on each job
whose `runs-on` contains `vm`. It is narrower than ryll's in four ways
-- `vm` lanes only, one operand order only, no allowlist, no label
drift check -- and this repository's own audit covers only the
`issue_comment` lanes, in `fork_gate_findings` at
`scripts/audit/checks/ci_workflows.py:261-326`. A criterion asserting
that every repository should carry ryll's checker is still the wrong
criterion, which is the correction that reshaped this plan.

`shakenfist/shakenfist` carries fork guards on five jobs *and* a written
decision that the guards are not the boundary.
`docs/developer_guide/ci.md`, under "Fork pull requests and the runner
pool", states that `fork-pr-contributor-approval` on that repository is
`all_external_contributors` rather than first-time contributors only,
and that the setting "is what makes the static runner pool safe to use
for jobs that execute repository content". It then names the sharpest
lane, `agent-context.yml`, says why it is sharp -- it builds its hook
environment from the pull request head's own `.pre-commit-config.yaml`
-- and commits to moving it to an ephemeral runner if the approval
setting is ever relaxed. A guard-presence criterion would file roughly
twenty findings against that repository alone, every one of them against
a decision somebody wrote down on purpose, and a check that cries wolf
twenty times is one nobody reads.

So there are two legitimate postures in the fleet, and both end at a
maintainer reading before clicking approve. ryll's is per-job refusal
with a checker behind it; shakenfist's is repository-level
approval-for-all-external-contributors with an inventory behind it. What
the fleet actually lacks is neither posture but the statement: there are
repositories with jobs that execute a fork's code on a mesh-key runner
and say nothing anywhere about why that is acceptable. That is what this
plan proposes to measure. The count is deliberately not given here: the
first draft of this section said "seventeen", by reading the seventeen
repositories with an unguarded lane and the seventeen whose documentation
says nothing as though they were one set. They are not, and phase 1 is
what establishes the real figure.

This plan was
written after a maintainer approved CI on a fork pull request to
`shakenfist/client-python-k3s` (#194) before noticing it came from
outside the organisation. That pull request turned out to be benign,
and nothing in it touched a control file, but its `sanity_checks` job
had already started on `[self-hosted, vm, debian-13, xs]`, where it
would have run the fork's `tox -epy3` and the hooks the fork's own
`.pre-commit-config.yaml` names. A `language: system` hook is arbitrary
code; so is a test file.

**The other half of that story, which this plan did not know when it
was written.** FranprzDev closed #194 themselves at 14:45 on
2026-12-16, over the wait rather than over anything in the review, and
the wait is itself fleet-wide configuration. On a fork pull request to
a repository with `all_external_contributors`, GitHub creates the
workflow runs as `action_required` and **zero check runs** until a
maintainer approves: confirmed on that repository's #196, head
`b00b9c18`, where `check-runs` total_count is 0 while CodeQL,
Functional tests and Supply chain all sit `action_required`. The
checks box is therefore empty rather than saying "waiting", on a
repository where an internal pull request shows its checks within
minutes. Meanwhile `shakenfist/actions`' reusable `pr-auto-review.yml`
refuses forks from the inside, so `automated_reviewer` is skipped and
no bot comments either (callers can opt in once shakenfist/actions#328 lands; see
[Reviewing an external contribution](/components/development/ci-review-automation/#reviewing-an-external-contribution)). A contributor sees nothing from any of the three channels and
cannot distinguish a deliberate gate from being ignored.

That is a different failure from the one this plan measures, and it is
being handled elsewhere -- by the sessions working the external
contributions, who found it -- so it is out of scope here. It belongs
in the situation because it changes what an unstated posture costs. The
near-miss on the mesh key is the expensive-and-unlikely half; a
contributor leaving because the gate is indistinguishable from neglect
is the cheap-and-already-happened half, and a repository that has
written down neither its approval posture nor whether its reviewer runs
on forks is silent in both directions at once. The same read also
supplies the cleanest worked example of the benign exposure class
below: CodeQL is among #196's three gated runs, and `client-python-k3s`
is one of only two repositories whose approval setting is
read-confirmed, so its unguarded `analyze` job demonstrably does sit
behind the click.

**The incident was four gates, not one, and the fleet-wide shape of it
was measured after this section was written.** The counts here are the
neighbouring session's, from `org:shakenfist is:pr` less the six
organisation members and the `renovate`, `dependabot`,
`github-actions` and `claude` apps; they are quoted rather than
re-derived. FranprzDev opened five pull requests across four
repositories in fourteen hours on 2026-12-16 -- `shakenfist#5306` at
06:02, `client-python#488` 06:47, `client-python-k3s#194` 08:55,
`actions#323` 09:50 and `client-python-k3s#196` 19:39 -- and
self-closed four. This plan tells the story through #194 and #196
because those are the two that happened to be read.

Across the organisation's whole history, 43 external pull requests have
ever been opened:

| Outcome | Count |
|---------|-------|
| Merged | 28 |
| Closed by the contributor | 8 |
| Closed by a maintainer | 6 |
| Open | 1 |

All six maintainer closures are the same maintainer's. Eight
fully-scoped repositories have ever received an external pull request
-- `shakenfist` 15, `ryll` 9, `kerbside` 3, `kerbside-patches` 3,
`client-python` 2, `client-python-k3s` 2, `actions` 1 and
`agent-python` 1 -- and fifteen have never received one.

Two findings come out of that and they pull in opposite directions,
which is why both belong here. **A contributor withdrawing their own
work was a once-a-year event in this organisation until 2026-12-16,
when it happened four times before lunch.** The other four self-closures
span four years: `shakenfist#1553` (2022-11-23, closed 1h35m later),
`kerbside#2` (2024-04-05, 25 days), `ryll#14` (2026-04-06, next day)
and `ryll#727` (2026-11-14, 2h20m). That is a rate change of roughly
fiftyfold from a single sample, so it reads as a process gap rather
than a trend, and neither this plan nor `development#574` should claim
more from it than one bad morning plus a mechanism that explains it.

**Pulling the other way, 28 of 43 merged is a 65% merge rate, which
says the fleet engages well once it engages.** The gap is at first
contact, not in the review culture, and a posture criterion written as
though the fleet mishandles contributions would be aimed at the wrong
thing. The fifteen repositories with no external pull request ever are
being asked to write a posture for traffic they have never seen. That
is still worth asking for -- the posture is cheap and the mesh key is
not -- but it is an argument for a paragraph in each repository rather
than for a lane in each.

**The mechanism measurement is the strongest evidence either plan
has.** Three external pull requests in the fleet's history have been
closed without a single comment of any kind: `shakenfist#1553` in 2022,
and `client-python#488` and `actions#323` on 2026-12-16. Every other
closure, self or maintainer, drew at least one comment. Two of the
three silent ones are from that morning, and that is what makes the
empty checks page above a mechanism rather than a theory. The argument
this plan can otherwise make is about exposure -- what a fork's code
could reach -- while this one is about what the contributor saw. Those
two pull requests are flagged to the operator as unexamined
contributions and are not this plan's to read.

One methodological note, because the obvious field is a trap:
`closed_by` comes from the issues endpoint, and the pulls endpoint
returns null for it on every pull request. Reading the obvious one
answers "nobody closed any of them".

**One detail of that read is a trap for this plan, and it is not about
contributors at all.** Those three gated runs report
`status: completed` with `conclusion: action_required`. GitHub marks a
run awaiting approval as *finished*, not as `queued` or `in_progress`.
So anything deriving CI state from `status` alone, or treating
`completed` as terminal, sees three completed workflow runs on a pull
request where nothing has executed, and can classify it as passing.
That is recorded against the conductor on `shakenfist/private-ci#351`
by the session that found it. It matters here because of where phase 2
goes if it stays blocked: the obvious fallback, when
`fork-pr-contributor-approval` cannot be read through the API, is to
infer the posture from observed run state on a past fork pull request
-- and that inference reads `completed` and concludes the gate is not
there. **Phase 2 and phase 3 must not infer the approval setting from
run status.** If the setting cannot be read, it stays a
reviewer-confirmed line; an inference that fails in the direction of
"no gate here" on a repository that has one is worse than no
measurement, because it would mark the safe repositories unsafe and
teach everyone to ignore the criterion.

### The survey

Every repository in the audit matrix with full scope was read on
2026-12-16, at its default branch, intending to apply the rules
`tools/check-fork-guards.py` uses: a job is self-hosted when any label
in its `runs-on` is one the fleet's pool answers to, rather than only
when the literal `self-hosted` appears, and guarded when its `if:`
carries the comparison above in either operand order. A job pinned by
its `if:` to `schedule`, `merge_group`, `push` or `workflow_dispatch`
is not reachable from a fork's pull request and is not counted. What
remains is split by what the job does with the checkout: a **build/test
lane** runs the pull request's build or test tooling, a **scanner lane**
runs a content scanner the repository itself ships.

**The table below does not actually apply those rules, and should be
read as a first sighting rather than as data.** Three of the four
sentences above describe something the surveying script does not do.
`tools/survey-fork-guards.py` carried its own label set, which added
`s-cluster` and `persistent` to ryll's and treated an unresolvable
`runs-on` as self-hosted where ryll fails on it; it did not implement
the event-pinning exclusion at all, and did not retain the `if:` text
that would let the exclusion be checked after the fact; and the
build/scanner split was made by hand, not by the script. The
consequences are measured under phase 1's "What the survey found"
below. Phase 1 replaces this table; nothing should be guarded,
allowlisted or counted from it.

| Repository | Build/test lanes | Scanner lanes | Checker |
|------------|------------------|---------------|---------|
| `actions` | none | none | partial |
| `agent-python` | **2** `functional-tests:sanity_checks`, `supply-chain:agent-context` | **1** `supply-chain:gitleaks` | no |
| `andris` | none | none | no |
| `client-python` | **3** `code-formatting:code-formatters`, `functional-tests:sanity_checks`, `supply-chain:agent-context` | **1** `supply-chain:gitleaks` | no |
| `client-python-k3s` | **2** `functional-tests:sanity_checks`, `supply-chain:agent-context` | none | no |
| `client-python-ova` | **2** `ci:lint-and-build`, `ci:descriptor-corpus` | **1** `secret-scan:gitleaks` | no |
| `clingwrap` | **2** `functional-tests:sanity_checks`, `supply-chain:agent-context` | **1** `supply-chain:gitleaks` | no |
| `cloudgood` | **1** `mermaid-lint:mermaid-lint` | none | no |
| `development` | **1** `ci:audit-smoke` | none | no |
| `divergulent` | **2** `sample-output:sample`, `unit-tests:checks` | **1** `secret-scan:gitleaks` | no |
| `hunkydory` | none | none | no |
| `instar` | **10** `coverage-fuzz:coverage-fuzz`, `functional-tests:check_paths`, `functional-tests:ci-tooling`, `functional-tests:build-and-test`, `functional-tests:package-smoke`, `functional-tests:integration-core`, `functional-tests:integration-convert-qcow2`, `functional-tests:integration-convert-vhd`, `functional-tests:snapshot-harnesses`, `lint:lint` | **1** `agent-context:skillsaw` | no |
| `kerbside` | **6** `demo-compose:demo`, `direct-qemu-functional:direct-qemu-lane`, `functional-tests:docs_checks`, `functional-tests:sanity_checks`, `rust:rust`, `rust:quic-bench` | **1** `functional-tests:credential_scan` | no |
| `kerbside-client` | **1** `ci:check` | **1** `secret-scan:gitleaks` | no |
| `kerbside-patches` | **5** `functional-tests:check_paths`, `functional-tests:lint`, `rebase-tests:lint_check`, `rebase-tests:automated_lint_fixer`, `rebase-tests:patch_tests` | **1** `secret-scanning:credential_scan` | no |
| `library-utilities` | **1** `ci:lint-and-test` | **1** `secret-scan:gitleaks` | no |
| `occystrap` | **3** `functional-tests:functional`, `python-unit-tests:lint`, `supply-chain:agent-context` | **1** `supply-chain:gitleaks` | no |
| `ryll` | none | none | yes |
| `shakenfist` | **4** `functional-lanes:node_lifecycle_collection`, `functional-tests:check_paths`, `functional-tests:sanity_checks`, `functional-tests:schema_enum_widening` | **2** `agent-context:skillsaw`, `functional-tests:credential_scan` | no |
| `sfui` | **2** `functional-tests:sanity_checks`, `functional-tests:unit_tests` | none | no |
| `teneral` | none | none | no |
| `uncalibrated-sextant` | none | none | no |
| `visual-digest-rust` | **1** `ci:check` | **2** `content-scan:skillsaw`, `content-scan:gitleaks` | no |

totals: build 48 scan 15 repos affected 17

**Superseded on 2026-12-17 by phase 1's "What the survey found".**
Those totals are not the figures this plan stands behind. The set they
count is 63 hand-classified jobs; the reproducible reading is 564 job
records over the same 23 repositories, of which 175 are fork-reachable
on a runner of ours or on one the parse cannot resolve, each carrying a
verdict in `tools/fork-lane-verdicts.json` and held to that job set by
`tools/fork-lane-survey.py --check`. The table above is kept as the
first sighting, and as the record of how a first sighting fails;
nothing is guarded, allowlisted or counted from it.

Those totals are arithmetically consistent with the rows, and the rows
agree with the raw run: all 63 jobs named appear in it as unguarded,
non-reusable, `pull_request`-lane jobs. What is wrong with them is what
was counted. The raw run holds 65 further unguarded `pull_request`-lane
jobs with a checkout that the table does not name, the `Checker` column
is wrong for `actions`, and "six carry guards already" -- `actions`,
`andris`, `hunkydory`, `ryll`, `teneral` and `uncalibrated-sextant` --
reads a blank pair of lane cells as a clean bill of health for four
repositories that do not have one. See phase 1's "What the survey
found".

Those counts are exposure, not findings. Read on their own they say
`shakenfist` has a six-lane gap, and it does not: it has a posture, and
the lanes are what the posture knowingly admits. So the same read was
taken of what each repository *says*, searching its own documentation
(imported sibling docs under `docs/components/` excluded) for the
approval setting or the fork-approval mechanic:

| Posture stated in the repository's own docs | Repositories |
|---|---|
| Yes, in its CI documentation | `ryll` (`docs/ci.md`, `MERGE-TEMPLATE.md`), `shakenfist` (`docs/developer_guide/ci.md`) |
| Mentioned, but not as a posture for its own runner pool | `actions` (`docs/actions.md`), `clingwrap` (`docs/development.md`), `instar` (`docs/testing/running.md`), `development` (`templates/mermaid-lint/README.md`) |
| Nothing anywhere | five: `sfui`, `teneral`, `cloudgood`, `library-utilities`, `visual-digest-rust` (the corrected reading below) |

That read was also too coarse, in the same direction: it searched for
the approval setting and the fork-approval mechanic, and so missed
every repository that states per-job refusal instead. Five repositories
are genuinely silent -- `sfui`, `teneral`, `cloudgood`,
`library-utilities` and `visual-digest-rust`. Later phases size
themselves against that figure.
`clingwrap` belongs in the first row rather than the second:
`docs/development.md:311-331` names the setting, states
`all_external_contributors`, gives the `gh api` call to confirm it and
says what to do if it is relaxed. `kerbside-client` states the posture
outright at `AGENTS.md:130-134`, and `andris`, `hunkydory`,
`client-python-ova`, `agent-python`, `client-python`, `occystrap`,
`divergulent`, `instar` and `uncalibrated-sextant` each document fork
behaviour somewhere.

`client-python-k3s` is the one entry that changed while this plan was
being written, and like the corrections above it is stated here rather
than written into the table. The finding this plan started from was
that it stated nothing; it now carries a "Pull requests from forks"
section in `docs/testing.md` that names
`fork-pr-contributor-approval`, states `all_external_contributors`,
says the approval is per run, and says in terms that nothing stands
behind it -- landed as `fbaf39edc` on 2026-12-16 and sharpened by
`baa8cc4e4` the same evening, by the sibling work this finding
prompted. That is a stronger statement than `clingwrap`'s, which this
section has just moved up a row. So the five stands, and every figure
sized on it below is sized on the right number. The original finding
is not retracted: it was true on the day it was made, and what closed
it was a paragraph, which is the remedy this plan argues for.

The approval setting is per repository and cannot be read off the
workflows, so it is part of the inventory rather than something a guard
substitutes for.

Three things about the table are worth stating before anyone works
from it.

**It is a candidate list, not a verdict.** The classification of what
a job does with its checkout is a regular expression over its `run:`
steps, and a conditional checkout defeats it: ryll's own `check_paths`
checks out on `merge_group` only and reads the changed files from the
API on a pull request, which is why it is in ryll's `ALLOWED` table
rather than guarded. `functional-tests:check_paths` in `instar`,
`kerbside-patches` and `shakenfist` was suspected of the same shape;
none of the three has it, which is recorded below. Each job has to be
read before it is guarded or allowlisted.

**The scanner lanes are a different problem from the build lanes.**
A scanner lane is unguarded deliberately: on a fork pull request it is
often the only CI signal the contributor gets, and guarding it would
leave a fork with no check at all. But every one of these lanes reads its
configuration from the pull request's own checkout, so the fork chooses
what the scanner does and what it reports; `visual-digest-rust`'s
`content-scan:gitleaks` additionally runs `tools/gitleaks-scan.sh` from
that checkout, and the rest invoke the packaged binary against the
fork's own `.gitleaks.toml`. ryll solved this inside the job rather than
with a guard -- it installs gitleaks from Debian rather than letting the
pull request choose the scanner, removes `.gitleaks.toml` and
`.gitleaksignore` and restores both from `HEAD^1` on a fork, checks that
`HEAD^2` is the pull request head, neutralises inline `gitleaks:allow`
markers and `-diff` attributes through `.git/info/attributes`, and
re-scans the pull request's commits with
`--diff-merges=first-parent HEAD^1..HEAD`, so the fork cannot silence
it -- and then allowlisted the job as reading the fork's content as
data (`ci.yml:351-480`, `check-fork-guards.py:115`). A guard and that treatment are different fixes for
different jobs, and which one a lane needs is a judgement a reviewer
makes per lane.

**The `claude-code` lanes are not in the same class.** The
`issue_comment` lanes, `pr-re-review.yml` and `pr-retest.yml`, are
gated by `shakenfist/actions`' `pr-bot-trigger` `authorized` and
`same-repo` outputs rather than by this guard, so they are excluded
from the table rather than reported as unguarded. The one exception is
`kerbside-patches`' `rebase-tests:automated_lint_fixer`, which holds a
`[self-hosted, claude-code]` runner from a `pull_request`-triggered
workflow and is gated only on a lint failure; it is in the table
because nothing a fork cannot reach stands in front of it.

### Is shakenfist's posture safe?

Asked by the operator on 2026-12-16, and answered here because the
answer shapes what the criterion may assume. Both halves of the claim
were read live rather than taken from the document:
`repos/shakenfist/shakenfist/actions/permissions/fork-pr-contributor-approval`
returns `{"approval_policy": "all_external_contributors"}`, which is the
strictest policy GitHub offers for a fork pull request, and it applies
per run rather than once per contributor -- so a contributor who pushes
a benign commit, is approved, and then pushes a hostile one does not
inherit the earlier approval. That property is what makes an approval
click a boundary at all, and it holds.

The posture is therefore reasonable, and the plan does not propose
replacing it. It is thin in three specific places.

**The claim is unexported and unaudited.** `shakenfist`'s
`.github/exported-config/repository-settings.json` holds fourteen keys
-- the merge buttons, the wiki, discussions -- and not the one setting
its own CI documentation calls the control. Nothing in the fleet would
notice the policy being relaxed to first-time contributors, or a new
repository being created with GitHub's weaker default. That is the
cheapest and highest-value fix available: export the setting, then
assert it. It is also what makes the criterion in phase 2 able to read
a posture instead of trusting a sentence.

**One lane cannot be approved competently.** `agent-context.yml` runs
on `[self-hosted, static]`, a long-lived shared host with the fleet
proxy and devpi reachable, and `pre-commit run skillsaw` builds the
hook environment from the pull request head's own
`.pre-commit-config.yaml` -- which is also one of the lane's path
triggers, so the change under test selects the third-party code that
gets installed and executed, resolved at run time through
`PIP_INDEX_URL`. Approving that run safely means auditing the hook
config, the pinned rev and every `additional_dependencies` entry
behind it. No reviewer does that read reliably, which makes this the
one place where the boundary is weaker than the document's reasoning
assumes. `ci.md` already promises to move the lane to an ephemeral
runner if the approval policy is relaxed; the better trigger is the
reviewer's read rather than the setting, so the recommendation is to
move it now. It costs one `runs-on` line. `ci.md` calls it the only
lane in that repository with this shape, and that claim does not
survive contact with its sibling `tools/fork-exposure.py`, which marks
`functional-tests:sanity_checks` as running pull request code too,
because `tox.ini` chooses the commands and the dependencies.

**It is written as safety rather than as accepted risk.** The static
pool holds `/srv/github/id_ci` and `~/.shakenfist`, so one bad approval
is fleet-wide and persistent rather than scoped to a job. Saying that
in the document is what lets a future maintainer weigh a click; calling
the arrangement safe invites the click. Two boundary conditions belong
there too: the approval policy covers fork `pull_request` runs only,
not `pull_request_target`, `workflow_run` or the `issue_comment` lanes,
which rest on `pr-bot-trigger` instead.

The evidence for defence in depth is this plan's own origin. A
maintainer approved a fork's run on `client-python-k3s` by accident
while tired, and that repository's policy is also
`all_external_contributors` -- read live, same call. So the boundary
did not fail because it was absent; it failed at the click, with
nothing behind it. The change was benign. The recommendation is
therefore to keep the posture and add a second line only where a
mistaken click is expensive: no fork-reachable job executing pull
request code on a long-lived host.

## Mission and problem statement

Have every repository state its fork posture in its own CI
documentation, and have something measure that its job inventory
matches what it states.

The criterion is deliberately not "every self-hosted job reachable from
a fork carries a guard". A repository relying on
approval-for-all-external-contributors passes by saying so and keeping
its inventory current; a repository with neither guards nor a stated
posture fails. `client-python-k3s` was in the second group when this plan
was written: no guard on any self-hosted job, no `docs/ci.md`, and nothing
written about forks beyond a line in `docs/testing.md` saying the retest
bots refuse them. What it did have, read live, was the same
`all_external_contributors` approval policy as `shakenfist`. So the
accurate finding against it was "an exposure nobody wrote down", not "an
exposure nothing protects"; the distinction matters, because the remedy
for the first is a paragraph and an inventory rather than twenty guards.
That paragraph has since been written -- see the survey section above --
which is the shortest available demonstration that the remedy is the
right size for the finding.

The failure mode this closes is silence. A self-hosted job added to a
pull request lane without a guard turns nothing red, and the collection
gates (`Can enqueue` and friends) count a skipped dependency as
success, so even deleting a job from a tier leaves the gate green.
Nothing in the fleet reports a missing guard on a `pull_request` lane
today except ryll's own check and, for `vm` lanes in that repository
alone, the unit test in `shakenfist/actions`.

## Open questions

1. ~~**Guard or ryll-treatment for the scanner lanes?**~~ Answered: it
   is not one decision, it is one decision per lane, and taking it per
   lane is what phase 1 is. The question was asked as though the
   scanner lanes were a class with a single right answer. They are not:
   `visual-digest-rust`'s `content-scan:gitleaks` runs
   `tools/gitleaks-scan.sh` from the fork's checkout and needs ryll's
   treatment to report anything trustworthy, while the `secret-scan`
   lanes in `andris`, `hunkydory`, `teneral` and `uncalibrated-sextant`
   run the packaged binary against the fork's own `.gitleaks.toml` and
   could take either remedy. The lane count the question quoted -- "13
   lanes across 11 repositories" -- also disagreed with this plan's own
   table, which says 15 across 13, and both numbers are superseded.
   Phase 6 remains a phase because the treatment is per-lane work;
   it is no longer blocked on anything but phase 1's verdicts.

2. Does the per-repository half belong in each repository, resynced by
   `template-resync`, or only in this repository's audit? The audit
   already clones every repository and reads its workflows, so a check
   class here costs nothing per repository and cannot be edited by a
   fork; a per-repo copy runs on every pull request, which is the
   faster feedback and is what a reviewer reads before approving a
   fork's run. Both, probably, with different jobs: the audit asks
   whether the posture is stated, the per-repo copy produces the
   inventory a reviewer reads.

3. `SELF_HOSTED_LABELS` is fleet-wide knowledge kept in several
   places, which disagree. ryll holds it twice -- the script and
   `.github/actionlint.yaml` -- with `check_label_drift()` holding
   those two together in one direction only. `tools/fork-exposure.py`
   in `shakenfist/shakenfist` carries a different set: against ryll's
   13 it adds `bound-debian-13`, `bound-s`, `persistent`, `s-cloud`,
   `s-cluster`, `ubuntu-22-04` and `ubuntu-24-04`, and drops
   `bound-debian-13-docker`, `bound-l`, `l` and `xl`, so it would read
   an `l`-sized or bound ryll-style lane as GitHub-hosted. An earlier
   draft of this question listed six additions; `bound-debian-13` was
   missing from it, and the figure "at least five places, three of
   which disagree" was never measured. This repository's audit has no
   equivalent whole-set notion at all: `STATIC_ALLOWED_LABELS`
   (`scripts/audit/text/workflows.py:34`) is only what may accompany
   `static`, `is_bound_runner_value` (`:136`) is a prefix test, and
   `VM_SIZE_LABELS` (`scripts/audit/checks/runners.py:38`) is a size
   vocabulary. A draft `tools/survey-fork-guards.py` once carried
   another set; it was deleted in `e3f274d` and replaced by
   `tools/fork-lane-survey.py`, which defines none.

   Two measurements from the phase 4 survey bear on the answer.
   `private-ci`'s runner-label producer definitions remain the actual
   source of truth, and they are inside the audit's reach -- it is in
   the matrix (`.github/workflows/consistency-audit.yml:85`), scoped
   by `only_checks` (`scripts/audit/repo.py:128`), and
   `VM_SIZE_LABELS` already equals the `CI_SIZES` keys in
   `conductor/provisioner.py` exactly. And `.github/actionlint.yaml`
   is *not* a usable substitute, though 22 of the 23 fully-scoped
   repositories carry one: it is a curated per-repository subset by
   design, as `teneral`'s own comment in it says, so a reader that
   derived a label set from it would read an undeclared label as
   GitHub-hosted, which is the silent direction. Phase 1 does not
   resolve this -- its decision 1 only forbids adding another set --
   and phase 4 does not either, because it ships no script that
   carries one.

4. Which phase ships the fork-safe lane harness, and under what name?
   `PLAN-merge-process.md:2249-2252` says this plan's phase 6 ships it
   at `templates/fork-safe-lane/`, and blocks that plan's own phase 4
   on it. This plan's Execution table calls phase 6 "Scanner lanes",
   and the answered question 1 above describes it as per-lane
   treatment work. Phase 4's and phase 7's sections both address
   phase 6 as the lane phase. Nothing is wrong in any code and nothing
   is urgent, but phase 6 cannot be planned until it is one thing, and
   the path name is already fixed from the other side of the seam.
   Settling it needs the neighbouring plan's session as well as this
   one.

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

The `Plan` column is absent because every phase here is a section of
this file. `docs/plans/index.md` records that no plan in this
repository uses separate phase files, so phase 5 is a section of this
file like the rest. Phase 5 carries an ordinary step table
because the sweep is six rows of one brief, and phase 6 waits on open
question 4 rather than on a phase. Phase 5's Decision 1 records why it
no longer waits on the template.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Per-lane verdicts | Complete | 1c34745 |
| 2. Export and assert the approval policy | Blocked | |
| 3. The posture criterion | Complete | 8fd5e1b |
| 4. The inventory entry contract | Complete | 2bfe49a |
| 5. The guard sweep | Complete | 2af316e (#605), #651 |
| 6. Scanner lanes | Not started | |
| 7. The inventory template | Not started | |
| 8. Push audit | Not started | |

Phase 2 is `Blocked` on a decision only the operator can take: whether
the fleet gains a standing admin-scoped credential. See that phase.

**No criterion in this plan turns on before there is a worked example
to copy.** This is a sequencing rule rather than a policy, and it is
borrowed from the session writing the neighbouring MERGE-TEMPLATE and
fork-safe-lane audit, whose lane criterion cannot ship when written
because no repository in the fleet has such a lane yet: asserting it
would open a finding against every adopter for work none of them can
do. That is this plan's own cry-wolf argument -- the one that says a
check firing twenty times against written-down decisions is a check
nobody reads -- pointed back at us, and it lands in two places here.

The phase order as written has the second one backwards. Phase 3 ships
the criterion, phase 4 ships `templates/fork-exposure/`; but the half
of phase 3 that compares a repository's jobs against its inventory
cannot fire before the template that produces an inventory exists. So
phase 3's two halves land separately: the posture half when phase 3
does, the inventory half only once phase 4's template has an adopter.
The posture half has the volume problem instead -- it fails every
repository that has written nothing, which is five repositories on the
day it lands. An earlier draft called that milder than the lane case,
because the remedy is a paragraph each repository can write
immediately rather than work it cannot do. That was written before the
lane case had been counted: two of the 23 fully-scoped repositories
have a `MERGE-TEMPLATE.md` today -- `ryll` at 27,586 bytes, and
`client-python-k3s` at 32,176 bytes, which landed as `fbaf39edc` on
2026-12-16 while this plan was being written, the same commit as its
fork-approval paragraph above. That sizes the merge-process half of an
absence-shaped criterion at 21 of 23 failing on the day it lands; the
lane half fails all 23, since no repository has a fork-safe lane yet.
Five is milder than that in volume, but it is the same failure shape,
which is why the sequencing rule above is a rule rather than a
preference. In both cases phase 3 lands after `ryll` and
`shakenfist`'s existing statements have been pointed at as the worked
examples, so a repository opening the issue has something to copy, and
the criterion fires on non-adoption, never on the absence of something
to adopt.

### Phase 1: per-lane verdicts

Planning effort: **high**. The phase turns on three design decisions --
where the lane inventory comes from, what a verdict is, and where the
verdicts live -- and every later phase works from its output.

#### Scope

In: a reproducible inventory of every self-hosted job in the audit
matrix that a fork's `pull_request` can reach, built by a tool in this
repository rather than by hand; a recorded verdict and reason for each
of those jobs; the corrections this plan's own survey section needed,
which the planning commit has already made; and issues for the two
exposures the survey found that are remediable now and are not this
plan's work.

Out: changing anything in any other repository. Phase 1 reads the fleet
and writes only here. In particular the CodeQL guard drift is **not**
fixed in this phase -- it is template resync work, decided separately
and running as its own pull request per repository. Also out: the
criterion (phase 3), the per-repository inventory template (phase 4),
and any guard or treatment (phases 5 and 6). Resolving the five
divergent copies of the runner label set is out; decision 1 only
forbids adding a sixth.

#### What the survey found

`python3 -I tools/fork-lane-survey.py --tally` prints the exposure and
remedy counts in the second table below from the verdict file; the
first table comes from the survey itself.

**The figures this plan stands behind.** These replace the 2026-12-16
table's totals, and they come from `tools/fork-lane-survey.py` over a
checkout of each of the 23 fully-scoped repositories at its default
branch tip, reconciled against `tools/fork-lane-verdicts.json` by step
1f on 2026-12-17. The verdict half is reproducible from this
repository alone (`--check-snapshot`, `--tally`). Re-deriving the survey
figures with `--check` needs the clone set at the shas the snapshot's
`surveyed` block records, and four of those have since moved.

| Measure | Count |
|---|---|
| Job records, over 23 repositories | 564 |
| Pinned to another event | 107 |
| Fork-guarded | 68 |
| Fork-reachable | 175 |
| ... on a runner of ours | 147 |
| ... on a `runs-on` the parse cannot resolve | 28 |
| ... on a GitHub-hosted runner | 0 |
| **In scope, and carrying a verdict** | **175** |

Every job a fork's `pull_request` or `pull_request_target` reaches is
in scope, because none of them is GitHub-hosted. The `issue_comment`
and `workflow_run` lanes are out of this survey on purpose: they run
the base branch's workflow and the control is the commenter's
permission, which `pr-bot-trigger`'s `authorized` and `same-repo`
outputs enforce, so a fork guard is not what measures them. The
2026-12-16 survey counted `issue_comment` lanes and this one does not;
they stay a separate reading. The 28 unresolved are 27 jobs whose whole body
calls another workflow and one whose `runs-on` is an expression; both
forms are classified rather than dropped, which is what the
reconciliation's job-set test enforces.

| Exposure | Lanes | Remedy | Lanes |
|---|---|---|---|
| `RUNS_PR_CODE` | 75 | `allowlist` | 91 |
| `NO_CHECKOUT` | 49 | `guard` | 42 |
| `READS_PR_CODE` | 26 | `treat` | 26 |
| `ELSEWHERE` | 24 | `documented-exposure` | 16 |
| `UNREACHABLE` | 1 | -- | -- |

28 of the 175 record `remedy_in_place: true` -- 16 `documented-exposure`
acceptances, one treatment (`ryll:ci:gitleaks`) and the eleven
`allowlist` lanes ryll's `ALLOWED` and shakenfist's `EXPOSURE` already
enumerate. The other 147 are owed something, and 80 of those owe only
the written record -- the 91 `allowlist` lanes less the eleven already
enumerated.

**What the reconciliation moved, and the five calls it had to make.**
1f re-read all 77 `RUNS_PR_CODE` verdicts against their workflows and
changed thirteen entries. 75 of the 77 do execute branch content, and
none of those was at the wrong level on its own steps; the other two
have no steps at all, which is why they left `RUNS_PR_CODE`. The five
cross-batch disagreements were rules rather than entries, and each is
now stated in the rubric.

| Disagreement | Settled as |
|---|---|
| A gitleaks lane driven by a script from the tree: `["a"]` or `["a","b"]` | `["a","b"]`. The script also passes `--config .gitleaks.toml` from the tree, so the finding selection is the branch's too. `fails` is the complete list of parts, not the shortest route to the remedy; the rubric's worked example was the outlier and was corrected. |
| `remedy_in_place` on an `allowlist` lane: does a workflow comment count | No. An inventory entry is a per-lane record, enumerable and checked for staleness; ryll's `ALLOWED` and shakenfist's `EXPOSURE` are two, a comment is not. Eleven of the 91 `allowlist` lanes are `true`. |
| A caller whose whole body is a `uses:` of a *local* workflow | `NO_CHECKOUT`, `fails` empty, `allowlist`: it has no steps and no runner. `ELSEWHERE` means another repository, and mirroring the callee's verdict describes code the entry does not name. `UNREACHABLE` still wins for `actions:ci:automated_reviewer`. The reason says a guard on the caller closes every callee job at once. |
| `client-python:functional-tests:functional_matrix`, whose callee deploys this branch | Stays `ELSEWHERE`, with the limit recorded: the callee was read in `shakenfist/actions` on 2026-12-17, carries no fork guard and deploys the ref the caller passes, and is pinned to `@main` rather than a commit. A verdict file for one repository cannot assert a lane held one repository away. |
| `kerbside-patches:test_installs` and `aggregate_results`, both flagged by 1d | `test_installs` confirmed: `tools/` on the deploy node comes from `setup-kerbside-environment@main`'s own default-branch checkout, so what the branch supplies is the tarball, and `tests/check-failure.sh` is run out of it. `aggregate_results` is a reader, not `NO_CHECKOUT`: `download-artifact` puts branch-built content in the tree. Its unquoted `GITHUB_OUTPUT` write and `test_installs`' interpolation of it are named in both reasons, because the four-part test is per job. |

One remedy moved outside those five:
`occystrap:supply-chain:agent-context` goes from `documented-exposure`
to `guard`. Its acceptance says both jobs of that workflow "check out
the pull request's tree and run a script from it", and this job runs no
script from the tree -- it installs third-party code the branch's
`.pre-commit-config.yaml` names. An acceptance of the wrong mechanism
has not accepted the lane, which is the rubric's second condition. The
fix is a sentence rather than a guard, and the reason says so.

**CodeQL, measured rather than carried forward.** The "twelve
repositories run CodeQL `analyze` unguarded" below was true when it was
read and is not true now: counted from the survey, 22 of the 23 carry
`codeql-analysis.yml:analyze`, **16 of them guarded and six not** --
`divergulent`, `kerbside`, `kerbside-patches`, `sfui`, `shakenfist` and
`visual-digest-rust`. Six of the twelve (`agent-python`,
`client-python`, `client-python-k3s`, `clingwrap`, `library-utilities`
and `occystrap`) have taken the template's guard since, which is the
resync this phase deliberately left to its own pull requests.
`cloudgood` still has no CodeQL workflow at all, so 22 + 1 = 23 and the
third state is unchanged.

**And of those six, only three run `autobuild`.** `divergulent`,
`kerbside-patches` and `sfui` have no autobuild step, `divergulent`
deliberately: a comment above its `init` says it was removed because
the Python autobuild would run pyproject hooks and a pip resolve the
branch authored, on a persistent runner. So the framing below -- a fork
adds a root `setup.py` and autobuild installs branch-chosen
dependencies -- describes `kerbside`, `visual-digest-rust` and
`shakenfist`, and not the other three. It also does not describe the
two Rust lanes at all. `kerbside` pins `languages` including `rust` and
`visual-digest-rust` autodetects over a root `Cargo.toml`, so in both a
Cargo build runs the branch's `build.rs` and proc-macros with nothing
to add to the tree and no condition to flip: both are `RUNS_PR_CODE`
failing (c) and (d), where `shakenfist`'s lane is `READS_PR_CODE`
failing (d) and its exposure waits on the fork adding a root. That
three-way split, and not the count, is what 1g's issue is about.

Read on 2026-12-16 and 2026-12-17 against each repository's default
branch as `origin` has it, against `shakenfist/ryll` at
`origin/develop`, and against the raw run in
`tools/survey-fork-guards-2026-12-16.json`. That run's records carry no
ref or commit SHA, so the 2026-12-16 reading cannot be reproduced once
the branches move; only `tools/fork-lane-survey.py`'s output, which
records the ref read per job, is anchored. The records also hold `runs`
excerpts truncated to 120 characters and a `checkout` flag that ignores
step-level `if:`, so `runs` is a pointer into the workflow and not
evidence on its own.

The plan's survey table is a first sighting and not data, and this
phase exists partly because of how it failed. The totals are
arithmetically sound and every job it names is really an unguarded
fork-reachable job; what is wrong is the set it drew from.

**The table is not reproducible from anything that would have been
committed with it.** The build/scanner split was a hand classification,
present in neither the script nor its JSON. The script does not
implement the event-pinning exclusion the prose claims, and does not
retain the `if:` text that would let the exclusion be audited
afterwards. Its label set (`tools/survey-fork-guards.py:28-32`) is not
ryll's: it adds `s-cluster` and `persistent`, and treats an
unresolvable `runs-on` as self-hosted where ryll fails on it. **The script is blind to `pull_request_target`.** `triggers()` tests
only the literal keys `pull_request` and `issue_comment`, so a workflow
triggered by `pull_request_target` contributes no record at all, and the
committed run says nothing about the trigger class phase 3's criterion
is written around. The raw
run holds 65 further unguarded `pull_request`-lane jobs with a checkout
that the table does not name, and no committed artefact says why they
were dropped.

The next two paragraphs are the 2026-12-16 and 2026-12-17 readings,
superseded by the measured figures above and kept because the
reasoning that follows them was done against them.

**Twelve repositories run CodeQL `analyze` unguarded on
`[self-hosted, static]`**, the host holding `/srv/github/id_ci` and
`~/.shakenfist`, with `github/codeql-action/autobuild` live and
language selection left to autodetection:
`agent-python`, `client-python`, `client-python-k3s`, `clingwrap`,
`divergulent`, `kerbside`, `kerbside-patches`, `library-utilities`,
`occystrap`, `sfui`, `shakenfist` and `visual-digest-rust`. This
repository's own `templates/codeql/codeql-analysis.yml:100` already
carries the guard, and ten repositories have it (`actions`, `andris`,
`client-python-ova`, `development`, `hunkydory`, `instar`,
`kerbside-client`, `ryll`, `teneral` and `uncalibrated-sextant`), so
these are drifted copies of a template that was fixed -- not a design
gap.

**The script ignores the caller's guard on a `workflow_call` callee.**
It reports every job in a locally-called workflow as `guarded: false`
whatever the calling job's `if:` says, and records nothing about how the
callee was reached. GitHub skips the whole callee when the calling job's
`if:` is false, so a callee reached only through guarded callers is not
fork-reachable. `shakenfist`'s `functional-tests.yml` shows both shapes:
`functional_lanes` calls `functional-lanes.yml` unguarded and
`smoke_collection` calls its callee guarded, yet every job inside
`functional-lanes.yml` is recorded unguarded. Left alone, phase 1 would
classify guarded-away lanes as exposed.

**Ten and eleven are both true, and this plan means ten.** Commit
`584e0b4` said eleven and `f6b8e6f` corrected it to ten; the two count
different sets rather than disagreeing. `images` carries the guard and
is the eleventh, but it is audited for `eol-distro` and
`security-policy` only (`docs/audits/README.md:125`), so no criterion
in this plan will ever read it. Ten is the auditable count and it is
the one that belongs in a plan about criteria. The difference is not
bookkeeping: offering eleven as evidence that the template fix
propagated overstates the template's reach by one adopter the audit
cannot see. Counted directly against each default branch on
2026-12-17, which is what settles it --
`tools/survey-fork-guards-2026-12-16.json` cannot, because it covers
exactly the 23 fully-scoped repositories and omits `images` for that
reason, so a recount from it reaches ten without the scope argument
having been made.

**`cloudgood` is the one fully-scoped repository with no CodeQL
workflow at all**, which is what makes the arithmetic 10 + 12 + 1 = 23.
That is a third state, and neither count names it: no CodeQL exposure,
and no CodeQL coverage either. Phase 1 must not file it as a
fork-exposure finding, and phase 5 must not read its absence as a
drifted copy. It is
the sharpest thing the survey turned up and it is also the cheapest to
fix, which is why it leaves this plan as its own work rather than
waiting for phase 5.

State the finding carefully, because the obvious phrasing is wrong in
both directions. "Autobuild executes the fork's build" is too strong
for most of the twelve: the session working `shakenfist/shakenfist`'s
MERGE-TEMPLATE process checked a real run (49883362089) in which
Autobuild was a no-op -- "None of the languages in this project require
extra build steps" -- and the Python extractor's `autobuild.sh` then
installed nothing, reporting "No directories containing root
identifiers were found" and "Did not find setup.py". "Autobuild
no-ops, so this is only extraction" is too weak, for two reasons.
`visual-digest-rust` has a root `Cargo.toml` and overrides no
language, so autodetection reaches a compiled language and autobuild
runs `cargo build`, which executes `build.rs` and resolves the
dependencies the branch's manifest names. Ten of the twelve carry a root
`pyproject.toml`, and that case is measured rather than assumed: the
tree in run 49883362089 has a root `pyproject.toml` and no `setup.py`,
`requirements.txt`, `setup.cfg` or `Pipfile`, and the extractor logged
"No directories containing root identifiers were found. Returning
working directory as root." So `pyproject.toml` alone gives autobuild
no root to install from, and no pip runs. **Pin that to CodeQL 2.27.7
and Python extractor 7.2.1**, because it is a toolchain-version fact
and not a permanent one: if a later extractor adds `pyproject.toml` to
its root identifiers, ten repositories change class in a single CodeQL
bump with nothing watching. (The "Did not find setup.py" line in the
same log is the Trove-classifier version guess, not root detection; it
is a separate and independent code path, and reading it as the root
test is a mistake this plan made before the log was read properly.)

The framing that survives a log check in either direction is that
**nothing stops a fork making autobuild run its code, and the guard
that would is already in the template.** Adding a root `setup.py` or
`requirements.txt` is one file in the same pull request, and it flips
the lane from extraction to installing branch-chosen dependencies on
the static pool. That is why this is not gated on a per-repository log
check: the exposure is not a property of each tree as it stands, it is
a property of what a fork may do to that tree in the pull request being
scanned.

**Two classes, which must not read as one finding.** Where a
repository's `fork-pr-contributor-approval` is
`all_external_contributors`, the flip sits inside the approval boundary:
a fork adding a root `setup.py` still waits for the click, and
`setup.py` and `requirements*.txt` are already on the control-file list
`wave0-scan.sh` puts in front of a reviewer. That is the posture working
as designed -- the same shape as `sanity_checks`, which runs pull
request code outright and is still not a finding there -- so the
finding reads "a fork can do this and a human must notice".
`visual-digest-rust` is the other class: a root `Cargo.toml` and
autodetection reaching a compiled language mean `cargo build` runs
`build.rs` and resolves branch-named dependencies with no condition to
flip, so the finding reads "a fork can do this unattended". The
criterion must distinguish them, and this plan can only half do so:
the approval setting is per repository and is exactly what phase 2
cannot measure. It is confirmed for `shakenfist` and
`client-python-k3s` and unknown for the other ten, so the class split
rests on the same reviewer-confirmed line as the rest of the posture.
A repository whose CodeQL job is reachable with no approval gate, or
whose documentation claims a posture its inventory contradicts, is in
the second class whatever it says.

**"Six carry guards already" read a blank pair of lane cells as a
clean bill of health.** Four of the six do not have one.
`andris`, `hunkydory`, `teneral` and `uncalibrated-sextant` each carry
an unguarded fork-reachable `secret-scan.yml:gitleaks` on
`[self-hosted, vm, debian-13, s]` with a pull request checkout and none
of ryll's treatment. `uncalibrated-sextant` also has
`pre-commit.yml:pre-commit` on `[self-hosted, static]`, unguarded, with
a checkout, running `pre-commit run --all-files` from the fork's own
hook configuration -- the same shape as the lane `shakenfist`'s
`ci.md` calls its sharpest, and documented as a deliberate exposure in
a comment at `pre-commit.yml:107-128`.

**The `check_paths` doubt is settled, and the answer is not the one the
plan guessed.** None of the three has ryll's shape. `instar` checks out
on `pull_request` as well as `merge_group` and then runs `tools/ci/*.sh`,
`tools/source-size-ratchet.py` and `tools/ci/check-*.py` from that
checkout. `kerbside-patches` checks out unconditionally and runs
`tools/ci-detect-sha-bump.py` and `tools/ci-select-lanes.py` from it.
Both execute pull request code and belong in the guard class.
`shakenfist` is the genuinely borderline one: it checks out on every
event but `workflow_dispatch` and runs only `dorny/paths-filter` on
that path, so the fork's content lands on the static runner and nothing
in it executes. That case has no home in the three-verdict scheme the
draft proposed, which is decision 2.

**`agent-context:skillsaw` is filed as a scanner lane in the table and
called the sharpest build-type lane in the prose.** It executes
pull-request-selected third-party code: `pre-commit run skillsaw`
builds its hook environment from the head's own
`.pre-commit-config.yaml` and `tools/ci/pre-commit-requirements.txt`,
both of which are path triggers for the lane, resolved at run time
through `PIP_INDEX_URL`. The same applies to `instar`'s and
`visual-digest-rust`'s `skillsaw` jobs. A "scanner lane" that runs code
the fork chose is not reading content as data, and the table's two-way
split cannot express the difference.

**Other omissions**, each unguarded, fork-reachable, self-hosted and
with a checkout: `development`'s own `ci:lint-and-test` and
`secret-scan:gitleaks`; `shakenfist`'s `code-formatting:code-formatters`,
`docs-tests:build-docs` and `check_bot_commit`;
`kerbside-patches`' `rebase-tests:check_bot_commit`; and
`client-python-k3s`' `supply-chain:gitleaks`; and `sfui`'s
`gitleaks.yml:gitleaks`, on `[self-hosted, vm, debian-13, s]` with a
checkout and the bare `gitleaks detect` form, which the table's "no
scanner lanes" for `sfui` missed. `kerbside-patches`'
`rebase-tests:automated_lint_fixer` is sharper than the plan recorded:
it checks out with `DAILY_REBASE_TOKEN` and runs
`tools/fix-lint-with-claude.sh --ci` from the pull request's own
checkout. Conversely `shakenfist`'s
`functional-lanes:node_lifecycle_collection` should probably not be in
the table at all -- it is a `workflow_call` callee, the raw run records
`checkout: false` for it, and `fork-exposure.py` marks it
`UNREACHABLE`.

**Things the plan said that check out.** ryll's reference
implementation is as described, in every particular that matters:
`is_guarded()` at `check-fork-guards.py:272-275` accepts both operand
orders, the self-hosted test at `:460` is a label intersection rather
than a literal `self-hosted`, and `check_label_drift()` at `:289-315`
really does hold the script and `.github/actionlint.yaml` together.
The scanner treatment is as described bar two details, both now
corrected above. `client-python-k3s`'s specifics are exactly as
claimed, including pull request #194 and the `sanity_checks` run on
`[self-hosted, vm, debian-13, xs]`. `fork-pr-contributor-approval` is
`all_external_contributors` for both `client-python-k3s` and
`shakenfist`, read live, and is absent from every repository's
`.github/exported-config/`, which is phase 2's premise.

#### Decisions

1. **The inventory comes from a tool built on `audit.text.workflows`,
   not from yaml and not from the table.** The draft script parses
   workflows with `import yaml`; nothing in `scripts/audit/` does.
   `scripts/audit/text/workflows.py` is 913 lines of textual workflow
   parsing and already provides `parse_runner_labels`,
   `workflow_job_blocks`, `job_level_keys`, `job_is_push_guarded`,
   `job_is_tag_guarded`, `has_workflow_dispatch`, `trigger_re` with its
   `flow_trigger_re` and `scalar_trigger_re` companions,
   `EVENT_NAME_EQUALITY_RE`, `step_action` and `strip_yaml_comments` --
   which is the whole of what a fork-lane survey needs, with one
   exception: only `push` and tag pinning have a helper, so pinning to
   `schedule`, `merge_group` or `workflow_dispatch` is built in step 1a
   from `EVENT_NAME_EQUALITY_RE`. Rewriting the draft on that module
   costs more than committing it does, and buys three things: the
   exclusion the draft only claimed, one parse rather than two, and a
   check in phase 3 that can genuinely share the parse because it lives
   in the same package. The tool is `tools/fork-lane-survey.py` --
   named for lanes rather than guards, because the plan's own
   correction is that the guard is not the subject.

   The draft script and its run were committed with this plan, as
   `tools/survey-fork-guards.py` and
   `tools/survey-fork-guards-2026-12-16.json`. They were the 2026-12-16
   sighting, and every correction above is stated against them. Step 1a
   deleted the script when its replacement landed; the run stays as
   dated evidence. The script is a
   frozen artefact, not a working tool: it has no tests, records no ref or
   SHA in its output, carries its own label set, imports `yaml` and
   does not check that its one path argument is a directory of clones.
   It is not to be re-run or hardened.

2. **A verdict is two fields, not one.** The draft's three verdicts
   (guard, allowlist, treat) conflate a fact about the job with a
   decision about it, which is why `shakenfist:check_paths` has nowhere
   to go and why `agent-context:skillsaw` ended up filed as a scanner.
   Phase 1 records an **exposure** -- what the job does with the
   checkout, from `fork-exposure.py`'s five levels (`RUNS_PR_CODE`,
   `READS_PR_CODE`, `NO_CHECKOUT`, `ELSEWHERE`, `UNREACHABLE`) -- and
   separately a **remedy**: `guard`, `treat`, `allowlist`, or
   `documented-exposure` for a lane a repository has deliberately
   accepted in writing. Reusing `fork-exposure.py`'s vocabulary is
   deliberate: phase 4 ships that script fleet-wide, and a phase 1
   verdict file in a different vocabulary would need translating.

3. **The verdicts live in `tools/fork-lane-verdicts.json`, not in this
   plan.** Sixty-odd rows of markdown table in a plan file is not
   reviewable and not machine-readable, and a plan becomes frozen
   history when it retires while these verdicts have to survive as the
   input to phases 4, 5 and 6. JSON rather than YAML for the same
   reason as decision 1, with a `reason` string per entry carrying what
   a YAML comment would. The file is explicitly a dated work product:
   **no criterion reads it**, and once phase 4's per-repository
   `EXPOSURE` tables exist they are authoritative and this file is the
   seed they were grown from. That is what stops it becoming a second
   source of truth. It was in review scope until 2026-12-29, because
   unlike the survey run it carries written reasons; it is excluded
   now, for the reason given beside its entry in
   `.vscode/review-scope.toml`.

4. **The CodeQL drift leaves this plan.** Phase 1 files the issue with
   the twelve-repository evidence; the fix is a `template-resync` of a
   template that already carries the guard, one pull request per
   repository, scheduled ahead of the rest of this plan. Folding it
   into phase 5 would hold the fleet's sharpest fork exposure behind
   this plan's open design questions for no benefit, and the remedy
   needs none of them answered.

5. **Verdicts are assigned by sub-agents against a rubric written
   first.** Sixty to eighty lanes is too many to read in one session
   and too few to be worth a classifier. The risk is interpretation
   drift between batches, so the rubric and two worked repositories are
   step 1b, reviewed in the management session before any batch fans
   out, and every `RUNS_PR_CODE` verdict is re-read in the management
   session at reconciliation.

#### The rubric

A verdict is read off a job's steps. The survey says which jobs a fork
can reach and on what runner; the workflow file says what those jobs
do, and only the second settles a verdict. A job name never does: this
phase exists partly because `agent-context:skillsaw` was filed as a
scanner lane on its name.

**Which jobs get an entry.** Every job the survey marks
`fork_reachable` whose runner is self-hosted *or unresolved*. An
unresolved `runs-on` is not an exemption -- the survey records it as
unresolved precisely because it may be self-hosted -- so the job is
classified rather than dropped, which is the direction this plan takes
everywhere else. The 28 fork-reachable jobs with no runner of their
own are almost all a `uses:` naming a workflow in another repository,
and they are the only jobs `ELSEWHERE` can describe; dropping them
would leave that level with nothing to classify and would hide the
lanes whose runner is held one repository away. The reconciliation
therefore tests the entry set against fork-reachable jobs that are
self-hosted *or* unresolved, rather than against the self-hosted ones
alone.

A job the survey excludes for event pinning gets no entry, even where
a reference script carries one. `ryll:ci:can_merge` is in ryll's
`ALLOWED` and `shakenfist:functional-tests:can_merge` is in
`EXPOSURE`, both pinned to `merge_group`; `EXPOSURE` also carries
eight `UNREACHABLE` entries for the `functional-lanes.yml` and
`test-drift-fix.yml` jobs. Those scripts scope by "self-hosted and
unguarded" and describe what they scope; this file scopes by what a
fork can reach. The difference is scope, not a disagreement, and an
entry for a pinned job would fail the reconciliation's job-set test.

**The four-part test.** A check is safe to run unattended on a fork if
and only if:

a. the tool and its entry point come from the base branch;
b. its configuration comes from the base branch;
c. it reads the branch as data and never imports or executes it;
d. it installs no dependency the branch chose.

Two readings make that test applicable to a `pull_request` lane. The
workflow file counts as base-branch content, although a `pull_request`
run takes the definition from the merge ref and a fork can edit it in
the same pull request: that hole is closed elsewhere rather than here
-- `.github/**` is a control path a reviewer reads before approving,
and `shakenfist`'s `wave0-scan.sh` runs the base branch's copy of its
inventory against the pull request's workflows. What the four parts
measure is what a job pulls out of the *tree*: the scripts, the
configuration files, the test modules and the dependency manifests
that the workflow names but does not pin. Second, the test is applied
to the tree as a fork may leave it and not only as it stands, because
the pull request being scanned is the fork's -- which is what decides
`codeql-analysis.yml:analyze`.

Third, a part a lane fails only in a tree a fork would have to arrange
is recorded as failed, with the arrangement named in the reason, and
does not by itself move the lane to `RUNS_PR_CODE`. The level says what
a job does with the tree it is given; `fails` says which parts the
design does not satisfy. `shakenfist:codeql-analysis.yml:analyze` is
the case: it is `READS_PR_CODE` failing (d), because autobuild installs
nothing against the tree as it stands and would install branch-chosen
dependencies against a tree carrying a root `setup.py`. Where the
failure is unconditional, as in `kerbside` and `visual-digest-rust`
where a Cargo build runs the branch's `build.rs` whatever the fork
does, the lane is `RUNS_PR_CODE`. The distinction is the condition, and
the condition belongs in the reason.

**Deciding the exposure.** Read every step, and read each step's own
`if:` before counting it: a step a condition turns off on
`pull_request` is not part of a `pull_request` verdict. Then, in this
order:

* `ELSEWHERE` -- the job's whole body is a `uses:` naming a workflow
  in another repository, so the code that executes is that
  repository's. The runner the caller names in a `with:` input does
  not change this, and neither does a guard the callee carries: a
  guard in a file a pull request here cannot edit is a stronger
  control than one here, but it is not readable from this repository,
  so the level says where the code comes from and the reason says what
  guards it. **A callee in *this* repository is not `ELSEWHERE`** --
  1f settled that, because the definition says another repository and
  a local callee's code comes out of this tree. See the local-callee
  rule below.
* `UNREACHABLE` -- a `pull_request` cannot start the job, and the
  survey said it could. This is a correction to the survey, not a
  restatement of it: the survey already drops event-pinned jobs and
  callees reached only through guarded callers. Use it when the job's
  `needs:` chain or a step condition the survey does not evaluate
  makes the lane dead on a fork pull request, and say so in the
  reason, because the reconciliation has to decide which of the two
  readings is right.
* `NO_CHECKOUT` -- no step puts branch content in the working tree on
  a `pull_request`. A job whose checkout step is conditioned on
  another event is in this class, and the survey's `checkout` flag is
  not the test: `checkout_if` is. The test is branch content in the
  tree and not the name `actions/checkout`: 1f moved
  `kerbside-patches:aggregate_results` out of this class because
  `actions/download-artifact` extracts what a fork-reachable job built
  from the branch, which is branch-derived content on the runner by
  another route.
* `RUNS_PR_CODE` -- some step executes something whose content or
  identity the branch supplies. A script or program invoked from the
  checkout, a test suite collected from it, a `pip`, `uv` or `tox`
  install that resolves a manifest in it, a hook environment built
  from a configuration in it, or a build an in-tree manifest drives,
  all count. One executing step decides the job.
* `READS_PR_CODE` -- the checkout happens and everything run over it
  comes from the base branch, from a pinned action or from a package
  the workflow installs itself.

**`flake8`, `tox -e flake8`, `mypy`.** This is the distinction the
survey kept losing, and it is not a distinction between tools. A
base-branch `flake8` run over the tree is `READS_PR_CODE`: it parses
and never imports. `tox -e flake8` is `RUNS_PR_CODE`, because the
branch's `tox.ini` chooses both the dependency set installed and the
command run, so the name of the tool in the step says nothing about
what runs -- failing (b) and (d) at once. `mypy` is safe only with
base-branch configuration, because a config-declared plugin is
imported and executed; with the branch's `mypy.ini`,
`pyproject.toml` or `setup.cfg` in reach it fails (b) and runs code.
The general rule the three cases share: classify the *invocation*,
including the file it reads its own configuration from, never the
tool.

**Which part the lane fails.** `fails` names the parts the lane fails
before its remedy, so a lane that already carries a treatment still
records the part the treatment addresses -- `ryll:ci:gitleaks` is
`["b"]` whether or not the configuration swap is read as closing it.
An empty list is legitimate and common: `NO_CHECKOUT`, `ELSEWHERE`,
`UNREACHABLE` and an intrinsically safe reader such as
`shakenfist:functional-tests:check_paths` fail none of the four. The
definition of done's contradiction clause is read as applying to
`RUNS_PR_CODE`: a lane cannot execute branch content and fail none of
the four, so an empty `fails` there is an error to resolve. A
`READS_PR_CODE` lane failing none is not a contradiction -- it is what
a correctly treated or intrinsically safe reader looks like, and it is
the lane shape the fleet wants more of.

**The four parts do not overlap, and the boundary 1f had to settle is
(a) against (c).** Each part names a different thing the job pulls out
of the tree: (a) the entry points the workflow invokes by path, (b) the
configuration files that invocation reads, (c) branch content the tool
then imports, collects or executes *beyond* the entry point -- test
modules, an installed package, a hook environment, an agent acting on
the tree -- and (d) dependency resolution an in-tree manifest drives.
So a driver script run from the checkout is an (a) failure and not
also a (c) one, which is what makes `treat` reachable at all: on the
other reading every in-tree script would fail (c) and the rubric's own
worked example, `ryll:ci:gitleaks`'s shape, could never be treated.

**The test is applied per job.** It asks what one job takes from the
tree, and it does not model data crossing from one job to another.
`kerbside-patches:aggregate_results` is the case: it executes nothing,
but it writes a fork-influenced artifact's bytes into `GITHUB_OUTPUT`
with no heredoc delimiter and `test_installs` interpolates that output
into a shell. Where that happens the execution is recorded against the
job that executes, and the flow is named in both reasons; the parts
are not stretched to cover it.

**Choosing the remedy.** The least intervention that closes the lane,
which is why the part it fails names it:

* `allowlist` -- nothing about the job needs changing. Every
  `NO_CHECKOUT`, `ELSEWHERE` and `UNREACHABLE` lane, and a
  `READS_PR_CODE` lane that fails none of the four. What is still
  owed is the written record, which is what `remedy_in_place`
  distinguishes.
* `treat` -- the lane fails (a) or (b) only. Restoring the base
  branch's copy of the tool, the driver script or the configuration
  closes it with no guard and no loss of coverage, which is what
  `ryll:ci:gitleaks` does and what `shakenfist`'s `credential_scan`
  wants.
* `guard` -- the lane fails (c) or (d). Executing branch content or
  installing branch-chosen dependencies is not closed by restoring a
  file, so the job must skip for forks or move to an ephemeral
  runner. A (d) failure whose manifest can simply be taken from the
  base branch is the one case where `treat` may be argued instead;
  say so in the reason and let the reconciliation decide.
* `documented-exposure` -- the lane would be `guard`, and the
  repository has already accepted it in writing. Three conditions,
  all of them: the acceptance is in the repository's own files, where
  a reader of the lane will meet it (the workflow itself, or a
  document the workflow points to); it describes what the lane
  actually does, because an acceptance resting on a wrong premise has
  not accepted this lane; and it names either the compensating
  control or the condition under which the lane would be closed. It
  is not a finding that the lane is safe -- the exposure level still
  says `RUNS_PR_CODE` -- and it does not close the question. It
  records that the decision was taken by somebody who had read the
  lane, so reopening it is a posture change rather than a drift fix.
  A lane that moved to an ephemeral runner *and* wrote the exposure
  down is recorded as `documented-exposure` with `remedy_in_place`
  true: the move is the compensating control the acceptance names,
  and the exposure level still says `RUNS_PR_CODE`.

`remedy_in_place` says whether the repository already carries that
remedy: the treatment, the guard, the written acceptance, or -- for an
`allowlist` lane -- an inventory entry describing it. A `true` entry
asks phases 5 and 6 for nothing.

**On an `allowlist` lane a workflow comment is not an inventory
entry.** The batches split on this and 1f settled it against the
comment. An inventory entry is a per-lane record that names the job
and says what it does with its checkout, kept where a consumer can
enumerate it and checked for staleness; a comment beside the job is
none of those, and a phase 4 inventory built from `true` entries would
have holes exactly where somebody had already written a sentence.
Two repositories do carry an inventory in all but name --
ryll's `ALLOWED` in `check-fork-guards.py`, with `docs/ci.md` stating
the same list in prose and `check_allowlist_rot()` holding it, and
shakenfist's `EXPOSURE` in `tools/fork-exposure.py` with `check_rot()`
-- so their eleven `allowlist` lanes are `true` and the other eighty
are `false`, `actions`' two and `clingwrap`'s one included. Where the
comment does describe the lane, the reason says so, which is where that
is worth something: it tells phase 4 the sentence is already written.

**The hard cases, by name.**

* `shakenfist:functional-tests:check_paths` -- checks out on every
  event but `workflow_dispatch` and runs two pinned
  `dorny/paths-filter` steps over the diff. The one step that runs a
  script from the tree is conditioned on `merge_group`.
  `READS_PR_CODE`, fails nothing, `allowlist`. The fork's content
  lands on the static runner and nothing in it executes, which is the
  case the three-verdict draft had no home for.
* `ryll:ci:check_paths` and `ryll:codeql-analysis.yml:check_paths` --
  the same job name and a different answer, which is why the name
  cannot decide. The first checks out only on `merge_group` and reads
  the changed files from the API on a pull request; the second has no
  checkout step at all. Both `NO_CHECKOUT`.
* `shakenfist:agent-context:skillsaw` -- installs `pre-commit` from
  the branch's `tools/ci/pre-commit-requirements.txt` and runs
  `pre-commit run skillsaw`, so the branch's
  `.pre-commit-config.yaml` chooses the hook's revision and
  `pre-commit` builds that hook's environment from it.
  `RUNS_PR_CODE`, fails (b) and (d). A lane whose hook configuration
  the pull request chooses is never a scanner lane, whatever the tool
  scans.
* `shakenfist:functional-tests:sanity_checks` through `tox.ini` --
  the broadest of these: `tox -eflake8`, `tox -emypy`,
  `uv pip install -r pyproject.toml`, five `tools/ci-test-*.sh`
  scripts and the unit suite, all out of the checkout.
  `RUNS_PR_CODE`, fails all four.
* `uncalibrated-sextant:pre-commit:pre-commit` -- runs
  `pre-commit run --all-files` from the fork's own hook
  configuration on the static pool, which is `RUNS_PR_CODE` failing
  (b), (c) and (d). The comment above the job accepts it in writing,
  describes accurately what a fork can do with a `repo: local` hook,
  and names the condition that would close it (an ephemeral runner,
  a fleet posture change). That meets all three conditions, so the
  remedy is `documented-exposure` rather than `guard`.
* A scanner reading the fork's own configuration -- `READS_PR_CODE`
  failing (b), remedied by `treat`, because the finding selection is
  the fork's but the code is not. `ryll:ci:gitleaks` is the worked
  example: it deletes `.gitleaks.toml` and `.gitleaksignore`,
  restores the base branch's copies, checks that `HEAD^2` is the head
  it was told to scan, and neutralises inline `gitleaks:allow`
  comments through a textconv in `.git/info/attributes`. A scanner
  whose *driver* also comes from the tree is a different lane:
  `shakenfist`'s `credential_scan` runs `tools/gitleaks-scan.sh` from
  the checkout, so it is `RUNS_PR_CODE`, and it fails **(a) and (b)**
  rather than (a) alone, because the same script passes
  `--config .gitleaks.toml` from the tree, so the finding selection is
  the branch's too. Both parts fall to one treatment, so the remedy is
  unchanged -- but `fails` is a complete list of the parts, not the
  shortest one that reaches the remedy, and the twelve other
  gitleaks-driver lanes in the fleet already recorded both.
* A `workflow_call` callee -- classified on its own steps and its own
  runner labels, never the caller's. A callee reached only through
  guarded or event-pinned callers is not fork-reachable and gets no
  entry; one reached from any unguarded fork-reachable caller is
  classified as if the caller were not there. A callee in another
  repository is `ELSEWHERE`, which is the whole of what this
  repository can say about it.
* **A caller whose whole body is a `uses:` of a *local* workflow** --
  the mirror of the rule above, and 1f's call, because the batches
  read it three ways. Classify it on its own content, which is
  nothing: it has no steps and no runner of its own, so it is
  `NO_CHECKOUT`, `fails` is empty and the remedy is `allowlist`. The
  exposure lives in the callee's jobs, which carry their own entries
  here, and the caller's reason names them. `ELSEWHERE` is wrong by
  the level's own definition, and mirroring the callee's verdict puts
  a level on an entry that describes code the entry does not name.
  `UNREACHABLE` still wins where the `needs:` chain or an `if:` makes
  the caller dead on a fork pull request, which is
  `actions:ci:automated_reviewer`. One thing is lost and is put back
  in the reason: a guard on the caller is usually the cheapest way to
  close every job of the callee at once, so the reason says so, and
  phases 5 and 6 read it there.
* **An `ELSEWHERE` caller that hands the callee this repository's
  ref** -- `client-python:functional-tests:functional_matrix` is the
  case, and what it fixes is how far a verdict may reach. The level
  still says `ELSEWHERE`, because it records where the executing
  workflow is defined and this file's scope is one repository's
  workflows. But `ELSEWHERE` is not a finding of safety: the `with:`
  inputs name this repository and this run's commit, and
  `shakenfist/actions`' `smoke-cluster.yml`, read on 2026-12-17,
  carries no fork guard and deploys that ref into the cluster it
  builds. So the reason records the limit instead of classifying past
  it -- what was read, on what date, that the callee is pinned to
  `@main` rather than a commit, that it can change with no pull
  request here, and that closing the lane is the other repository's
  work. A verdict file for one repository cannot assert a lane held
  one repository away, and saying so is more use to phase 3 than a
  guess either way.

**Where this disagrees with `tools/fork-exposure.py`.** Across the
thirteen `shakenfist` lanes the two agree on every level but one, and
the disagreements worth recording are these.

* `code-formatting.yml:code-formatters`. `EXPOSURE` says
  `READS_PR_CODE`, on the ground that the formatters come from a
  `shakenfist/actions` checkout rather than from the branch. That is
  true of the formatters and not of the job: the step before them runs
  `uv pip install -r pyproject.toml` against the branch's manifest, so
  the branch chooses what is installed on the static runner and the
  build backends that resolve it. `RUNS_PR_CODE` failing (d) is the
  right reading, and `EXPOSURE`'s is wrong. It is also why the lane is
  not `documented-exposure`: the written acceptance describes a
  reader, so what has been accepted is not what the job does.
* `codeql-analysis.yml:analyze`. The two agree on `READS_PR_CODE`;
  what disagrees is the survey, which records `checkout: false` for a
  job whose first step is `actions/checkout` and whose second is
  `git checkout HEAD^2`. The cause was in the audit's step parse:
  `workflow_step_blocks` yielded nothing when a step list is indented
  level with its `steps:` key, which is the shape this one file uses
  and the only job in the fleet it affected. `EXPOSURE` was right and
  the survey record was wrong. The root cause is `indented_block`,
  which collects only lines indented past their key; that function has
  38 readers and keeps its meaning, so the widening is confined to step
  parsing, where a block sequence at its key's own indentation is the
  same YAML. It is `steps_region` in
  `scripts/audit/text/workflows.py`. The fix was measured rather than
  assumed safe: every criterion was run over all 23 repositories before
  and after it, and none of the 1,771 verdicts moved. The survey now
  records the checkout.

**The record schema.** Three batches classify against this file, so
the shape is fixed here rather than discovered per batch.
`tools/fork-lane-verdicts.json` is one object:

```json
{
  "classified": ["ryll"],
  "sources": {
    "ryll": {"ref": "develop", "sha": "71a192ca93", "read": "2026-12-17"}
  },
  "verdicts": [
    {
      "repository": "ryll",
      "workflow": "ci.yml",
      "job": "gitleaks",
      "runs_on": "[self-hosted, vm, debian-13, s]",
      "exposure": "READS_PR_CODE",
      "fails": ["b"],
      "remedy": "treat",
      "remedy_in_place": true,
      "reason": "Checks out with full history, then runs an apt-installed gitleaks over it."
    }
  ]
}
```

`classified` is the repositories a batch has finished, appended to;
`sources` records the ref, the abbreviated commit and the date each
repository was read at, so a verdict can be re-checked against the
tree it was written against (`--check-snapshot` prints a note for
each repository whose snapshot sha differs from its `sources` sha;
four did at phase 1's end, `andris`, `development`, `instar` and
`shakenfist`, the snapshot having been written after the batches read
them and the default branches having moved in between, so their job
sets reconcile but were derived from a later tree than the one the
verdicts were read at); `verdicts` is one object per job, sorted
by repository, then workflow, then job.

Every verdict carries all nine keys, with no optional key and no
key only some batches write -- the same rule the survey's records
follow, so that a consumer never branches on shape.

| Key | Value |
|-----|-------|
| `repository` | The repository name, as the survey records it. |
| `workflow` | The workflow file name, with its extension, as the survey records it. Not a path. |
| `job` | The job id -- the key under `jobs:` -- not the job's `name:`. |
| `runs_on` | The survey record's `runs_on` string, copied verbatim; `null` for a job with no runner of its own. Readability only: the survey is the evidence. |
| `exposure` | One of `RUNS_PR_CODE`, `READS_PR_CODE`, `NO_CHECKOUT`, `ELSEWHERE`, `UNREACHABLE`. The constant's name, not `fork-exposure.py`'s prose value. |
| `fails` | A list of `"a"`, `"b"`, `"c"`, `"d"`, in that order, naming the parts of the four-part test the lane fails before its remedy. `[]` where it fails none. Never `null`. |
| `remedy` | One of `guard`, `treat`, `allowlist`, `documented-exposure`. |
| `remedy_in_place` | `true` when the repository already carries that remedy, `false` when it is owed. |
| `reason` | A non-empty string naming what the job does with its checkout: the step or command, and what in it comes from the branch. One or two sentences, and the place to record a disagreement with a reference script, a doubt, or a remedy the reconciliation should reconsider. |

A reason that names no step is not a reason. "Runs the fork's code" is
the sentence this file exists to replace: the next phase reads these
strings to decide where a guard goes, and it cannot do that from a
restatement of the exposure level.

#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | worktree | Write `tools/fork-lane-survey.py`, replacing `tools/survey-fork-guards.py`, which this plan committed as evidence and which this step deletes (read it for its shape first: its yaml parse and its own label set are what this step removes). Import the parse from `scripts/audit/text/workflows.py` -- `workflow_job_blocks`, `job_level_keys`, `parse_runner_labels`, `is_bound_runner_value`, `has_workflow_dispatch`, `trigger_re`, `flow_trigger_re`, `scalar_trigger_re`, `EVENT_NAME_EQUALITY_RE`, `job_is_push_guarded`, `job_is_tag_guarded`, `step_action`, `strip_yaml_comments` -- and define no runner label set of its own; test every trigger in all three forms, because `trigger_re` matches only the block form and every existing consumer pairs it with the other two (`MERGE_GROUP_TRIGGER_RE`/`_FLOW_RE`/`_SCALAR_RE` at `scripts/audit/text/workflows.py:878-880`, `PUSH_*` at `:888-890`), and call all three separately for `pull_request` and for `pull_request_target`, since `trigger_re('pull_request')` compiles to `pull_request:` and cannot match `pull_request_target:` -- the frozen script got the three forms right through yaml and the `pull_request_target` class wrong, and a tool built on `trigger_re` alone would reverse that trade; resolve the audit package by inserting the repository's `scripts/` directory onto `sys.path` relative to the tool's own file (`-I` stays: it keeps `tools/` off `sys.path`, so a module a pull request plants beside the tool cannot shadow the standard library, which is why `scripts/` is inserted explicitly); classify a job as self-hosted when `parse_runner_labels()` resolved its `runs-on` and no label *fullmatches* `GITHUB_HOSTED_LABEL_RE` (`scripts/audit/text/workflows.py:40`) -- the complement test, which needs no label set (`STATIC_ALLOWED_LABELS` is not one: it lists only what may accompany `static`). It must be `fullmatch` and not `search`: that pattern finds `ubuntu-22` inside `ubuntu-22-04`, and `ubuntu-22-04` and `ubuntu-24-04` are fleet *self-hosted* labels, declared as such in both `shakenfist/actions` and `shakenfist/shakenfist` `.github/actionlint.yaml` and carried in `shakenfist/shakenfist`'s `tools/fork-exposure.py` label set. Under `search` such a job is read as GitHub-hosted and leaves the inventory altogether, which is the "no gate here" direction this plan argues is worse than no measurement. Under `fullmatch` every genuine image name still matches (`ubuntu-latest`, `ubuntu-22.04`, `ubuntu-24.04-arm`, `windows-2022`, `macos-15`, and the `-large`/`-xlarge` forms, all checked) because GitHub spells a minor version with a dot and never a second hyphen, so no third state and no carve-out list is needed and 1a's "defines no label set of its own" test stands unamended -- neither rule yields. Do not widen `GITHUB_HOSTED_LABEL_RE` itself in this phase: other criteria search with it, and changing it would move their verdicts outside this plan's scope -- recording an unresolvable `runs-on` as unresolved rather than assuming either way, and say in a comment that three other copies of a label set exist and disagree (ryll's script and `.github/actionlint.yaml`, `shakenfist/shakenfist`'s `tools/fork-exposure.py`), and that the answer is `private-ci`'s to give -- stating the question without citing its number, because `docs/audits/plan-history-in-source.md:5` forbids source citing a plan's numbered parts and an open question is one. For every repository in the audit matrix with full scope, read its default branch as `origin` has it and emit one record per job, every record carrying the same keys plus an `error` field so a consumer never branches on shape: repository, ref read, workflow, job, `runs-on` labels, whether it is self-hosted by that complement test (or unresolved), whether a `pull_request` reaches it directly or through a local `workflow_call` (for a callee, the caller job's guard state and the `if:` that produced it, treating a callee reachable only through guarded callers as not fork-reachable), whether it is guarded (the `head.repo.full_name == github.repository` comparison in either operand order, per `check-fork-guards.py:272-275`), whether it checks out, and -- this is the part the draft lacks -- when the job is excluded for being pinned to `schedule`, `merge_group`, `push` or `workflow_dispatch`, the verbatim `if:` expression that pinned it, so the exclusion is auditable without re-reading the workflow. Take `--repo-path` arguments or a directory of clones; do not require exported `.github` trees. Read every workflow file through `Repo.read()` in `scripts/audit/repo.py`, constructing a `Repo` per clone rather than reading paths directly, never a bare `open()`, so a symlink, directory or oversize file in a clone under audit is refused as `ARCHITECTURE.md` promises of every other read. Add `scripts/tests/test_fork_lane_survey.py` with fixtures covering: a guarded job in each operand order, a bound runner value, an unresolvable `runs-on`, a job on `[self-hosted, ubuntu-22-04, s]` (self-hosted, and dropped entirely by a `search`-based complement test), a workflow whose trigger is written in flow form (`on: [pull_request]`) and one written as a bare scalar (`on: pull_request`), a `pull_request_target` workflow in each of those three forms, a job pinned by `if:` to each of the four events, a `pull_request_target` job that reads the head as data and one that checks out `github.event.pull_request.head.sha` (the case shapes phase 4 lifts from `fork-exposure.py`), a `workflow_call` callee reached from a `pull_request` caller, a callee reached only from a guarded caller (not fork-reachable) and one reached from both a guarded and an unguarded caller (reachable), an unparseable workflow, a job with no checkout, a symlinked workflow path, and a missing clone. Also add a test asserting the module defines no label set of its own and does not import yaml. Rewrite `ARCHITECTURE.md`'s `tools/` bullet in the same commit: drop `survey-fork-guards.py`, name `fork-lane-survey.py` and `fork-lane-verdicts.json` and say what each is, and say the 2026-12-16 JSON is the superseded sighting. Commit subject: `Survey fork-reachable lanes from the audit's parse.` |
| 1b | high | opus | none | Using 1a's output, write the verdict rubric as a new `#### The rubric` subsection of phase 1 in `docs/plans/PLAN-fork-guards.md`: how to decide each of the five exposure levels from what a job's steps actually do, with the hard cases named and answered -- a job that checks out but executes nothing (`shakenfist:functional-tests:check_paths`), a job whose hook or test configuration is chosen by the pull request (`agent-context:skillsaw`, `sanity_checks` through `tox.ini`, `uncalibrated-sextant:pre-commit`), a scanner reading the fork's own config, and a `workflow_call` callee. Then classify two repositories end to end as worked examples -- `ryll`, whose answers are already known from its `ALLOWED` table, and `shakenfist`, whose answers can be checked against `tools/fork-exposure.py` in `shakenfist/shakenfist`, now on `develop`: shakenfist/shakenfist#5311 merged on 2026-12-17 as `baaa74206f`, so the `merge-template` branch this plan pinned has been deleted and the file is canonical rather than proposed. Read it with `git show origin/develop:tools/fork-exposure.py` in that repository; it is git blob `f0df3c78c7`, 913 lines, with `EXPOSURE` from `:193`, and `shakenfist/tests/test_fork_exposure.py` beside it. The pinned 571-line `dabd7acb59` reading is superseded, and the plan's instruction to stop if the branch had gone does not apply: it was written against the risk of the artefact vanishing, and merging makes it more available, not less. Build the rubric on the four-part test agreed with the session writing shakenfist/shakenfist's MERGE-TEMPLATE process, which is the sharpest statement of it anyone has: a check is safe to run unattended on a fork if and only if (a) the tool and its entry point come from the base branch, (b) its configuration comes from the base branch, (c) it reads the branch as data and never imports or executes it, and (d) it installs no dependency the branch chose. Apply all four and record which one a lane fails, because that is what names the remedy: a lane failing (a) or (b) can often be fixed by restoring the base branch's copy, which is what ryll's gitleaks job does, while a lane failing (c) or (d) needs a guard or an ephemeral runner. The test also splits tools that are usually lumped together, and this is the distinction the survey kept tripping over: `flake8` is safe because it parses and never imports, `tox -e flake8` is not because the branch's `tox.ini` chooses both the dependencies and the command, and `mypy` is safe only with base-branch configuration because config-declared plugins execute. Where your verdict and that script's disagree, say so in the rubric; that disagreement is a finding about one of them. Create `tools/fork-lane-verdicts.json` holding only those two repositories. Do not classify anything else. Commit subject: `Add the fork lane verdict rubric.` |
| 1c | medium | sonnet | worktree | Classify these repositories into `tools/fork-lane-verdicts.json` against the rubric 1b wrote, one entry per self-hosted fork-reachable job from 1a's output, each with an exposure level, a remedy and a reason naming what the job does with the checkout: `agent-python`, `client-python`, `client-python-k3s`, `clingwrap`, `occystrap`, `actions` and `client-python-ova` -- the last two added to this batch because the step table as drafted assigned them to none, and the reconciliation requires an entry for every in-scope job. Read each job's steps in its workflow; do not infer from the job name. `client-python-k3s` is the repository that prompted this plan, so its entries will be read closely: `functional-tests:sanity_checks`, `supply-chain:agent-context`, `supply-chain:gitleaks`, `codeql-analysis:analyze` and `functional-tests:check_paths`. Change nothing in any of those repositories. Commit subject: `Classify the client and agent lanes.` |
| 1d | medium | sonnet | worktree | As 1c, for `instar`, `kerbside`, `kerbside-patches`, `kerbside-client` and `library-utilities`. Three need care. `instar:functional-tests:check_paths` checks out on `pull_request` as well as `merge_group` and runs `tools/ci/*.sh`, `tools/source-size-ratchet.py` and `tools/ci/check-*.py` from that checkout. `kerbside-patches:functional-tests:check_paths` checks out unconditionally and runs `tools/ci-detect-sha-bump.py` and `tools/ci-select-lanes.py`. `kerbside-patches:rebase-tests:automated_lint_fixer` runs on `[self-hosted, claude-code]` from a `workflow_call` workflow reached by `functional-tests.yml`, checks out with `DAILY_REBASE_TOKEN` and runs `tools/fix-lint-with-claude.sh --ci` from the pull request's checkout, gated only on a lint failure; its sibling `rebase-tests:check_bot_commit` is unguarded too. Commit subject: `Classify the kerbside and instar lanes.` |
| 1e | medium | sonnet | worktree | As 1c, for `andris`, `hunkydory`, `teneral`, `uncalibrated-sextant`, `divergulent`, `sfui`, `cloudgood`, `visual-digest-rust` and `development` itself. `sfui`'s scanner is `gitleaks.yml:gitleaks`, unguarded, not `secret-scan.yml`: find lanes by job, not by file name. The first four were recorded as "carry guards already" and each has an unguarded `secret-scan.yml:gitleaks` on `[self-hosted, vm, debian-13, s]`; `uncalibrated-sextant` also has `pre-commit.yml:pre-commit` on `static`, unguarded, whose deliberate-exposure comment at `pre-commit.yml:107-128` is what makes it a `documented-exposure` remedy rather than a `guard` one, if the rubric agrees. `visual-digest-rust:content-scan:gitleaks` runs `tools/gitleaks-scan.sh` from the fork's checkout on `static`, which is the exact lane ryll's treatment was written for. `development`'s own `ci:lint-and-test`, `ci:audit-smoke` and `secret-scan:gitleaks` are in scope: this repository is inside its own audit matrix. Commit subject: `Classify the remaining fleet lanes.` |
| 1f | high | opus | none | Reconcile. Check `tools/fork-lane-verdicts.json` against 1a's output and fail if any self-hosted fork-reachable job lacks an entry or any entry names a job the survey does not find. Resolve every disagreement between batches in how the rubric was applied, and re-read every `RUNS_PR_CODE` verdict against its workflow. Add a `--check` mode to `tools/fork-lane-survey.py` that re-runs the survey against live clones and exits non-zero on either mismatch or a missing clone, and a distinct `--check-snapshot` mode that compares the verdicts to a committed snapshot (`tools/fork-lane-snapshot.json`, which needs its own exclude entry in `.vscode/review-scope.toml` beside the `tools/survey-fork-guards-*.json` one, with its own reason comment, because that pattern cannot match it and `*.json` is in the include list; no `unmatched-by-design` marker, since the file will exist) and wire only that into `.pre-commit-config.yaml`, because it needs no sibling clones, because `ci.yml` runs `pre-commit run --all-files` with only this repository checked out and a hook failing on a missing clone would leave the required check permanently red; the live-clone form stays a manual command, documented with the clone layout it expects. Write the counts and the disputed calls into phase 1's "What the survey found", replacing the 2026-12-16 table's totals as the figures this plan stands behind, and add a line to that table saying it is superseded and by what. Commit subject: `Reconcile the fork lane verdicts.` |
| 1g | medium | sonnet | none | File two issues against `shakenfist/development` from the survey, each quoting the evidence and naming the remedy, and record them in this plan's Future work. One: the CodeQL guard drift, naming the six repositories still unguarded, that `templates/codeql/codeql-analysis.yml:100` already carries the guard, and that the remedy is a `template-resync` scheduled ahead of this plan rather than part of it. State the exposure in the form phase 1's survey settled on and not the obvious one: not "autobuild runs the fork's build" and not "autobuild no-ops", because neither holds across the six. Three run no autobuild at all (`divergulent`, `kerbside-patches`, `sfui`), so no fork reaches a build through them; `kerbside` and `visual-digest-rust` build Rust and are exposed unconditionally; and `shakenfist` is the contingent case, where a fork can add a root `setup.py` or `requirements.txt` in the same pull request and thereby make autobuild install branch-chosen dependencies on the static pool. Quote run 49883362089 as the evidence that the no-op case is real, so the issue cannot be dismissed as alarmism by somebody who checks one Python repository's log. Two: the four repositories recorded as guarded that carry an unguarded `secret-scan.yml:gitleaks`, and `uncalibrated-sextant`'s `pre-commit:pre-commit`. Write the issue bodies to files and attach them with `gh issue create --body-file`; do not inline audit-style finding text in a comment, because the fleet's bot trigger phrases appear in that vocabulary. Commit subject: `Record the fork exposure deferrals.` |

#### Risks and mitigations

* **Interpretation drift across the classification batches.** Three
  sub-agents applying a rubric to sixty lanes will not agree on the
  margins. Mitigated by writing the rubric and two worked repositories
  first (1b) and reviewing them in the management session before 1c
  fans out, and by 1f re-reading every `RUNS_PR_CODE` verdict -- the
  class where a wrong answer is expensive -- rather than sampling.
* **The inventory is stale before phase 5 uses it.** Each record
  carries the ref it was read at, and 1f's `--check` mode re-runs the
  survey, so phase 5 can tell what moved rather than guessing.
  Mitigation owner: whoever opens phase 5 runs `--check` first.
* **A sixth copy of the runner label set.** Decision 1 forbids the tool
  defining one and 1a's test asserts it, which is the only part of open
  question 3 this phase can settle without `private-ci`.
* **The verdict file becomes a second source of truth.** Mitigated by
  decision 3: no criterion reads it, it is dated, and phase 4's
  per-repository tables supersede it. If a later phase wants a check to
  read it, that is a decision to take explicitly rather than by
  accident.
* **Scope pressure to fix what the survey found.** The CodeQL drift and
  the `secret-scan` lanes are real and the temptation to fix them here
  is real. Decision 4 and the Out scope answer it; 1g files them
  instead.
* **The evidence files add to the review backlog.** `review-coverage`
  already fails in this repository -- 11 files needed review at
  `93de975`, against a threshold of 5 -- and committing
  `tools/survey-fork-guards.py` takes that to 12. The 4,967-line run is
  generated and is excluded in `.vscode/review-scope.toml`. Step 1a
  deletes the script, which returns one. Whoever closes the phase
  checks the figure is no worse than it was.

#### Definition of done

* `python3 -I tools/fork-lane-survey.py --check` exits zero: it re-runs
  the survey against the clones and finds exactly the job set
  `tools/fork-lane-verdicts.json` holds -- no job without an entry, no
  entry without a job -- counting every fork-reachable job whose runner
  is self-hosted *or unresolved*, because an unresolved `runs-on` may
  be self-hosted and dropping it would exempt a lane for being harder
  to read. It exits non-zero when a clone it was asked to
  read is missing. A separate `--check-snapshot` runs the same
  comparison against a committed snapshot and needs no clones; it is the
  only form the pre-commit hook may run, and a gate that passes because
  the clones are absent does not count.
* `ARCHITECTURE.md`'s `tools/` bullet describes `fork-lane-survey.py`
  and `fork-lane-verdicts.json` and no longer names the deleted
  `survey-fork-guards.py`.
* Every entry in `tools/fork-lane-verdicts.json` has an exposure level
  from the five, a remedy from the four, and a non-empty reason naming
  what the job does with its checkout. The tool exits non-zero if any
  does not.
* `pull_request_target` jobs appear in the survey output as fork-reachable
  records, so the reconciliation in 1f cannot pass with that class
  missing.
* Every job the survey excludes for event-pinning carries, in its
  record, the verbatim `if:` expression that pinned it.
* `scripts/tests/test_fork_lane_survey.py` asserts the module defines
  no runner label set of its own and that `yaml` is not in its import
  graph.
* These seven jobs each carry a verdict and a reason: the three
  `functional-tests:check_paths`, `shakenfist:agent-context:skillsaw`,
  `uncalibrated-sextant:pre-commit:pre-commit`,
  `kerbside-patches:rebase-tests:automated_lint_fixer` and
  `visual-digest-rust:content-scan:gitleaks`.
* The rubric states all four parts of the fork-safety test, and every
  entry whose exposure is `RUNS_PR_CODE` or `READS_PR_CODE` names which
  of the four the lane fails. A `RUNS_PR_CODE` entry that fails none of
  them is a contradiction the reconciliation step resolves rather than
  records: a lane cannot execute branch content and fail none of the
  four. A `READS_PR_CODE` entry failing none is not a contradiction --
  it is what an intrinsically safe or correctly treated reader looks
  like, and `shakenfist:functional-tests:check_paths` is one.
* The CodeQL repositories named in "What the survey found" each have an
  entry, and 1g's issue names the ones still exposed. Six of the
  twelve took the template's guard between 2026-12-16 and 2026-12-17, so all
  twelve carry an entry -- the guarded ones for their `check_paths`
  job -- and six have an `analyze` entry. 1g's issue names those six,
  and the three of them that run `autobuild`.
* Phase 1's "What the survey found" states the counts this plan now
  stands behind, and the 2026-12-16 table carries a line naming what
  supersedes it.
* `pre-commit run --all-files` passes, and
  `python3 scripts/audit-check.py --repo-path . --repo-name development`
  reports what it reported before the change, with `review-coverage` no
  worse than what main reports at the merge base. The 11 files quoted
  from `93de975` while this phase was planned are not that figure: main
  had already moved past them, which the execution notes record.

#### Back brief

Before 1c fans out, the rubric and the two worked repositories from 1b
are read in the management session. That is the gate: a rubric is cheap
to propose and the three classification batches are expensive to redo,
and a rubric that answers the `check_paths` and `skillsaw` cases
differently from how a reviewer would is the failure that only shows up
after sixty lanes have been classified against it.

Confirm before starting: which repositories count as "the audit matrix
with full scope" -- 1a should take that list from the audit's own
matrix rather than from this plan's table, and say where it read it.

#### Execution notes

Superseded readings, kept as evidence. The gitleaks example once
recorded `["a"]` for `shakenfist`'s `credential_scan`; 1f corrected it
to (a) and (b). The definition of done once called any non-`NO_CHECKOUT`
entry with an empty `fails` a contradiction, which would have made the
safest lane shape in the fleet an error. The CodeQL criterion once said
"twelve" repositories were still exposed; 1f measured six.

Implementation began 2026-12-17 (AEDT, +11) on branch
`fork-guards-phase-01-lanes`.

The classification is larger than the step table was drafted for, and
two repositories were missing from it. Decision 5 sized the work at
"sixty to eighty lanes"; the survey finds 175 in scope -- every
fork-reachable job whose runner is self-hosted or unresolved -- of
which 1b classified 19. `actions` and `client-python-ova` were in no
batch at all, and carry 8 between them, so 1c takes them: the batches
are then 49, 61 and 46. The heaviest is 1d, where `instar`, `kerbside`
and `kerbside-patches` hold 50 of its 61.

The three batches write a fragment each, under this session's
scratch directory, rather than `tools/fork-lane-verdicts.json`
directly, and the management session merges them. The step table
gives them a worktree each, which exists to stop three concurrent
writers colliding on one file; a fragment each achieves that and
avoids the reason 1a could not use one, which is that an isolated
worktree is cut from the default branch and so would not contain the
rubric they classify against.

Back brief answers. The audit matrix with full scope is the 23
repositories left after the seven `REPO_OVERRIDES` reduce
`.github/workflows/consistency-audit.yml:52-100`'s thirty:
`private-ci`, `images`, `divergulent-reviews`, `homebrew-tap`,
`reproducables`, `sonobouy` and `uefi-latency-guest` are out. Step 1g
files its two issues. This session may open the pull request when the
phase is done.

The review's own control is discharged here rather than left implicit.
`review-coverage` reports 32 files needing review against the 27 main
reports at the merge base, which is the five files this branch adds and
keeps in scope deliberately. The plan's risk section quotes 11 from
`93de975`; main itself no longer meets that, so the figure to compare
against is main's, not the plan's.

The `pull_request_target` acceptance bullet was met by fixtures alone,
because the fleet has no such job. Measured on 2026-12-18 across the 23
fully-scoped repositories at their default-branch tips: 0 of 228
workflow files declare `pull_request_target` in any of the three
spellings `fork_triggers()` reads, and none carries the string
anywhere, against a control of 96 of those same 228 declaring
`pull_request`. So the survey detects the class and
`scripts/tests/test_fork_lane_survey.py` exercises it, but no fleet job
does, and 1f's reconciliation was never held to it. Repeating the
measurement means running `fork_triggers()` over a purpose-built
checkout set: neither `tools/fork-lane-verdicts.json` nor
`tools/fork-lane-snapshot.json` records a trigger, so grepping either
for the string returns zero whatever the fleet contains, and two
readings of this plan have already mistaken that zero for the
measurement.

Four repositories -- `andris`, `development`, `instar` and `shakenfist`
-- carry a different sha in the verdict file's `sources` than the
snapshot records, because the fleet checkouts moved while 1f was
working. The verdicts stand: each move was checked to touch no
`.github/workflows` file before the checkout was advanced. The tool
reports the disagreement rather than failing on it, and the comparison
now holds on the prefix the two shas share instead of asking one to
start with the other.

The survey reads a purpose-built checkout set, not the working clones.
`Repo.read()` reads the working tree (`scripts/audit/repo.py:329`), and
on the day the phase started four clones were not on their default
branch: `kerbside` on `dbus-display-verdict-2026-12-16`, `ryll` -- one
of 1b's two worked examples -- on `release-0.4.0`, `client-python-ova`
dirty, and `teneral` with no resolved `origin/HEAD`. Surveying those
would have read the wrong branch silently, which is the failure class
this phase exists to remove. Each repository therefore gets a detached
checkout at its default branch with the sha recorded, and no working
clone is touched or switched.

Three facts this plan stated were overtaken before any step ran, and
are corrected at source above rather than noted here alone.
shakenfist/shakenfist#5311 merged on 2026-12-17 as `baaa74206f`, so:
the `merge-template` branch 1b was told to read is deleted and
`tools/fork-exposure.py` is on `develop` instead, at 913 lines and git
blob `f0df3c78c7` with `EXPOSURE` from `:193` rather than the pinned
571 lines, blob `73de628` and `:119`; 1b's instruction to stop if the
branch had gone does not apply, because it guarded against the
artefact vanishing and a merge makes it more available; phase 3's
`pull_request_target` rule has now genuinely landed rather than being
proposed; and phase 4's pin to the same file is updated. The 571-line
figure is kept beside the new one, because the plan's reasoning was
done against that reading.

### Phase 2: export and assert the approval policy

**Status: `Blocked`.** This was drafted as "the smallest phase and the
one with the best ratio" and it is neither, which the survey settled.
Three things are wrong with the draft. The export logic is not in a
template here: `development/templates/export-repo-config/export-repo-config.yml`
is only a caller, and the work happens in
`shakenfist/actions/.github/workflows/export-repo-config.yml`, so the
change lands in another repository. `GITHUB_TOKEN` cannot read
`fork-pr-contributor-approval` at all -- it cannot be granted the
`administration` scope -- so exporting it needs a stored PAT or a
GitHub App token, which is a decision about a new standing
fleet-wide credential and not a workflow edit. And `ryll#731`,
"Detect a relaxed fork-PR workflow approval policy automatically", is
already open against exactly this, with ryll's `docs/ci.md` (about
`:215-225`) recording the same token limit and the same conclusion;
`actions`' own `bypass_actors` handling hit it before.

So the phase keeps its goal -- the setting that two repositories call
their security boundary should be in a diff rather than in a sentence
-- and is blocked on one question only the operator can answer: does
the fleet gain a standing admin-scoped credential for configuration
export, and if so, held where and rotated how? Until that is answered,
`ryll#731` is the record and this phase duplicates nothing.

Phase 3 is therefore written not to depend on it. If the setting stays
unreadable, the criterion carries it as a reviewer-confirmed line in
the specification -- the shape `moving-ref-source-protection.md`
already uses for `bypass_actors` -- and compares each repository's
stated claim against its workflows alone.

### Phase 3: the posture criterion

**Status: `In progress`.** Planned at high effort, and reviewed at
high effort: this phase decides what the fleet is held to, and the
`plan-planning-effort` block makes anything that changes what a
criterion means a high-effort change.

A check class in `scripts/audit/checks/`, registered and specified per
the six-file list in `docs/consistency-audits.md:613-681`, with
`docs/audits/fork-guards.md` as its specification and `Consistency:
Fork guards` as its issue title. The title is the fleet-wide
idempotency key, so it is fixed here and never renamed: renaming one
orphans every open issue for that check across the fleet.

What it asserts is the posture, not the guard. For a repository with at
least one self-hosted job a `pull_request` event can reach, it requires
that the repository's own CI documentation states how fork pull
requests are handled -- per-job guards, repository-level approval, or
both -- and that the jobs it finds match that statement. A repository
with no such job is `not_applicable`. A repository that states
approval-for-all-external-contributors passes with unguarded jobs; a
repository that states per-job refusal fails on a job that has neither
a guard nor an allowlist entry; a repository that states nothing fails
whatever its workflows look like.

#### Scope

In: the check class, its registration, its specification, its tests,
its frozen lines, and the documentation convention the check reads.
The `pull_request_target` step scan, because the first fork-safe lane
anybody writes must not be refused on sight.

Out: the inventory-entry rules, which need an inventory no repository
has yet -- they move to phase 4 with the template that creates it.
Out: measuring `fork-pr-contributor-approval`, which phase 2 is
blocked on and which this criterion carries as a reviewer-confirmed
line instead. Out: fixing any repository the criterion fails; the
guard sweep is phase 5 and the scanner lanes phase 6.

#### What the survey found

The section as drafted held up better than expected, and the
corrections are made at source here rather than left for the
implementer.

* **The `pull_request_target` population is zero, and now measured.**
  0 of 228 workflow files across the 23 fully-scoped repositories
  declare it in any of the three spellings `fork_triggers()` reads,
  against a control of 96 declaring `pull_request`. The draft did not
  claim otherwise -- "the lane is what the fleet is short of" says
  plainly that the fleet has none -- so the measurement confirms the
  rule's purpose rather than undermining it: the rule exists so that
  the first such lane is not refused, not to police lanes that exist.
  Phase 1's execution notes now carry the figure and the method.
* **"Five repositories today" is withdrawn.** The draft asserted a
  count of repositories stating no posture, carried from the
  2026-12-16 reading that the table at `docs/plans/PLAN-fork-guards.md:351`
  itself marks as too coarse two lines later. Regenerating it is step
  3a's job, not a planning-time guess, and the sentence no longer
  states a number.
* **`tools/fork-exposure.py` is another repository's file.** It is at
  `shakenfist/shakenfist` `tools/fork-exposure.py`, not here. Phase 4
  says "read it there"; phase 3 did not, and now does. Its matcher has
  also moved past this plan's description of it: it scans every `with:`
  and `env:` value of a checkout step and a reusable-workflow call's
  inputs, not only `ref:` and `run:`. The token list below is therefore
  a summary and not the specification.
* **`PR_TRIGGER_RE` cannot be reused.** The regex at
  `PR_TRIGGER_RE` in `scripts/audit/checks/ci_workflows.py` deliberately
  excludes `pull_request_target`, which this criterion must see.
  Use `trigger_re`, `flow_trigger_re` and `scalar_trigger_re` from
  `scripts/audit/text/workflows.py`, called separately for each
  event, as `tools/fork-lane-survey.py` does.
* **Holding:** the 30-entry audit matrix at
  `.github/workflows/consistency-audit.yml:52-100` and the seven
  `only_checks` overrides at `scripts/audit/repo.py:129-158`, leaving
  23 fully scoped; `docs/audits/moving-ref-source-protection.md:166-229`
  as the reviewer-confirmed shape; `not_applicable` at
  `scripts/audit/check.py:25`; and `docs/audits/fork-guards.md` not
  existing yet.

#### Decisions

1. **Each repository declares its posture in
   `.github/fork-posture.json`, and the declaration points at the
   prose.** Two keys: `posture`, one of `guards`, `approval` or
   `both`, and `documented`, a repository-relative path to the
   documentation that states it, with an optional `#anchor`.

   This decision was first taken the other way, and the measurement
   overturned it. The plan proposed a `## Fork pull requests` section
   at a path named per repository in the check, on the grounds that it
   followed what `ryll` and `shakenfist` already do and that a
   declaration file would ask 23 repositories to adopt a convention
   before the criterion could pass anywhere. Step 3a measured that:
   **1 of the 10 repositories that state a posture has such a
   heading**, and it is not `ryll`, whose statement sits inside `## The
   two tiers` in `docs/ci.md`. So the heading rule asked 22
   repositories for a new convention too -- the same adoption cost as
   the declaration, for a prose parse that would have failed the
   repository with the fleet's best-documented posture.

   JSON rather than YAML because `AGENTS.md:191` holds this repository
   to the standard library plus the `git` and `gh` CLIs, the audit
   package imports no YAML parser, and inventing a line-based one for
   two flat keys is the opposite of this plan's own argument about
   sharing a parse. The prose stays where a contributor already reads
   it; the declaration is what a criterion can read exactly.
2. **The pointer is asserted, not described.** A declaration whose
   `documented` path does not exist, or whose `#anchor` names no
   heading in it, fails. That is the `check_label_drift()` shape the
   plan argues for, and it is why the declaration carries a pointer
   rather than a copy of the prose: the dependency between the machine
   fact and the human sentence is real, so the check holds it instead
   of a comment describing it. It also retires the per-repository path
   map the first version of this decision needed, because a repository
   now names its own documentation rather than development naming it
   on the repository's behalf.
3. **One criterion, posture only.** The inventory-entry rules at the
   end of the draft presuppose phase 4's inventory. Shipping them now
   means writing a check against a file no repository has, so they go
   with phase 4 and this phase's text no longer specifies them.
4. **Reachability is re-derived, not read from
   `tools/fork-lane-verdicts.json`.** The audit runs per repository
   with only that repository checked out; development's verdict file
   is neither present nor authoritative for anyone else. The criterion
   shares the readers in `scripts/audit/text/workflows.py` that
   `tools/fork-lane-survey.py` already uses.
5. **The survey and the criterion are held to each other by a shared
   fixture corpus**, committed here, over which both must return the
   same reachability verdict. Two readings of the same question in one
   repository is the drift this plan exists to stop, and a comment
   saying so is not a check.
6. **A stance, not a fact about one job.** The criterion requires two
   things, and step 3a's census showed how easily they collapse into
   one: that the documentation *states* how fork pull requests are
   handled, and that the jobs *match* what it states. What satisfies
   the first is a sentence speaking about the repository's handling as
   such -- `actions`' "fork pull requests do not run any of the
   checking lanes", or `instar` naming its contributor-approval
   setting. A statement of fact about one named job does not, however
   well placed, because it tells a contributor nothing about the other
   jobs; a repository documenting one guarded job while a dozen run
   unguarded on the mesh-key pool is the failure this plan was written
   after. Coverage is the second requirement and is measured against
   the jobs, not read out of the prose.
7. **Parity with `fork-exposure.py` is asserted by fixtures, not by
   copying code.** It is in another repository, on its own release
   cycle, and already ahead of this plan's description. The step brief
   reads the current file; the corpus is what keeps the two verdicts
   together.

**The `pull_request_target` rule, written once, in the form that does
not break the thing we want.** A `pull_request_target` job is a
finding **if and only if** it checks out
`github.event.pull_request.head.*` or otherwise runs head content. The
criterion must not refuse the trigger on sight. A blanket rule has
already bitten twice in `shakenfist/shakenfist` -- the labeller and
the fork-safe lane -- because a fork-safe lane is precisely a
`pull_request_target` job that reads the head as data from
base-branch tooling, which is the arrangement that lets a fork get a
CI signal at all. A criterion that forbids the trigger forbids the
lane, and the lane is what the fleet is short of. The rule was settled
with the session writing that repository's MERGE-TEMPLATE process so
the two criteria cannot disagree about the same job, and it landed
there as `f01a470e46`, in shakenfist/shakenfist#5311, merged on
2026-12-17 as `baaa74206f`.

In summary, and not as the specification: a job checks out the fork's
own commit if an `actions/checkout` step carries
`github.event.pull_request.head.`, `...merge_commit_sha`, `...number`,
`github.head_ref`, `refs/pull/` or `FETCH_HEAD`, or a `run:` step
contains one of those tokens **and** a checkout verb (`gh pr
checkout`, `git checkout|switch|merge|rebase|cherry-pick|reset`, `git
stash pop`). A bare `git fetch` is deliberately excluded:
fetch-then-`git log`, `git diff` or `gitleaks detect --log-opts` is
the data-only shape, and it is what a fork-safe lane is made of.

**Assert the dependency, do not describe it.** Any criterion whose
verdict depends on another file's contents should fail when that file
changes, rather than carry a comment saying it matters. The precedent
is ryll's own checker -- `check_label_drift()` holds
`SELF_HOSTED_LABELS` against `.github/actionlint.yaml` and fails when
the two disagree -- and `fork-exposure.py` has gained a
`check_control_path_coupling()` on the same model.

This criterion has that shape in one place and cannot close it. A
repository that states approval-for-all-external-contributors passes
with unguarded jobs, and that verdict depends entirely on
`fork-pr-contributor-approval` actually being
`all_external_contributors` -- the one fact phase 2 exists to make
readable and currently cannot. So the dependency is real, load-bearing
and unassertable, and the criterion carries it as a
reviewer-confirmed line instead. That is a weaker device than a
coupling check and the specification says so rather than presenting
them as equivalent. It is also the sharpest argument for phase 2: not
that the setting should be exported for tidiness, but that the posture
criterion's central verdict rests on a claim nothing can check.

Both devices have the same honest limit, and the specification says
so. A version pin states that a fact has a version; a coupling check
states that a fact has a dependency. Neither states that the fact is
still true, and nothing cheap does.

#### The census

Step 3a read each repository's own documentation -- `README.md`,
`AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `MERGE-TEMPLATE.md`
and `docs/`, excluding `docs/components/` and `docs/plans/` -- at its
default-branch tip on 2026-12-18. `basis` records why: `stance` where
the sentence speaks for the repository, `single-job` where it states a
fact about one named job and so does not satisfy decision 6, `none`
where there is no fork statement at all.

| Repository | Posture | Basis | Stated in |
|---|---|---|---|
| `actions` | guards | stance | `docs/ci.md` |
| `agent-python` | none | none | - |
| `andris` | guards | stance | `docs/development.md` |
| `client-python` | none | single-job | - |
| `client-python-k3s` | approval | stance | `docs/testing.md` |
| `client-python-ova` | none | single-job | - |
| `clingwrap` | approval | stance | `docs/development.md` |
| `cloudgood` | none | none | - |
| `development` | none | none | - |
| `divergulent` | none | single-job | - |
| `hunkydory` | guards | stance | `docs/development.md` |
| `instar` | approval | stance | `docs/testing/running.md` |
| `kerbside` | none | single-job | - |
| `kerbside-client` | approval | stance | `AGENTS.md` |
| `kerbside-patches` | none | single-job | - |
| `library-utilities` | none | none | - |
| `occystrap` | approval | stance | `docs/development.md` |
| `ryll` | both | stance | `docs/ci.md` |
| `sfui` | none | none | - |
| `shakenfist` | approval | stance | `docs/developer_guide/ci.md` |
| `teneral` | none | none | - |
| `uncalibrated-sextant` | none | single-job | - |
| `visual-digest-rust` | none | none | - |

Ten repositories state a posture and thirteen do not, of which six say
something about forks that is about one job rather than about the
repository. That six is the number decision 6 turns on, and the reason
the specification has to state the distinction rather than leave a
reader to re-derive it: a first reading of this census called four of
those six `guards` and `shakenfist`, `occystrap` and
`client-python-k3s` `both`, on exactly that confusion.

The census also settled decision 1, against the way the plan first
took it. Of the ten repositories that state a posture, **one** --
`shakenfist`, at `docs/developer_guide/ci.md:2158`, "## Fork pull
requests and the runner pool" -- has a heading a criterion could find
it under. `ryll`'s statements sit inside `## The two tiers` in
`docs/ci.md`, and the other eight are likewise in ordinary CI prose.
The `Stated in` column is therefore not a path map for the check to
carry; it is the seed for what each repository's own
`.github/fork-posture.json` will point `documented` at once the sweep
adds one.
#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | medium | sonnet | none | Regenerate the posture census the draft's withdrawn "five repositories" figure came from. For each of the 23 fully-scoped repositories (derive the list with `full_scope_repositories()` in `tools/fork-lane-survey.py`, do not hardcode it), read that repository's own documentation -- excluding imported sibling docs under `docs/components/` -- and record whether it states a fork-pull-request posture, where, and which of the three postures it states. Build the checkout set the way phase 1's execution notes describe; the working clones are not on their default branches. Report a table of repository, file, posture, and the sentence, plus a count. Do not write the check. Commit subject: `Census the fleet's stated fork postures.` |
| 3b | high | opus | none | Write `docs/audits/fork-guards.md`, the specification, following `docs/audits/README.md`'s structure and `docs/audits/moving-ref-source-protection.md:166-229` for the reviewer-confirmed line. State the three postures, what each requires of the jobs, the `pull_request_target` rule as decided above, and the declaration file from decision 1, with 3a's census as the seed for what each adopter's `posture` and `documented` values should say. State decision 6 explicitly -- what counts as stating a posture is a stance about the repository's handling, not a fact about one named job -- with `actions` and `instar` as the worked examples of a stance and one single-job sentence as the counter-example, because that distinction is what decides a third of the fleet's verdicts and a reader of the specification cannot re-derive it. Name the reviewer-confirmed `fork-pr-contributor-approval` line as the weaker device it is, per the "assert the dependency" passage, and do not present it as equivalent to a coupling check. Add no `consistency-audit` marker block by hand. Commit subject: `Specify the fork guards posture criterion.` |
| 3c | high | opus | worktree | Implement the check. Subclass `Check` (`scripts/audit/check.py:103`) in `scripts/audit/checks/ci_workflows.py`, with `id`, `spec`, `issue_title` and `column` class attributes, `applies(repo)` (`:132`, cheap questions only) and `run(repo)` returning `self.ok()`, `self.fail()` or `self.skip()` (`:158-164`). Register it in `CHECKS` in `scripts/audit/registry.py:33`; list order is report order. Read only through `repo.read()` and `repo.workflows()` -- `scripts/tests/test_containment.py` enforces that. Derive reachability with `trigger_re`, `flow_trigger_re` and `scalar_trigger_re` from `scripts/audit/text/workflows.py`, called separately for `pull_request` and `pull_request_target`: `PR_TRIGGER_RE` in `scripts/audit/checks/ci_workflows.py` deliberately excludes the second and must not be reused. Detect self-hosted by the complement of `GITHUB_HOSTED_LABEL_RE` with `fullmatch`, never `search`, for the reason `tools/fork-lane-survey.py` records. Read `.github/fork-posture.json` with the standard library's `json` and implement decision 2: a `documented` path that does not exist, or an `#anchor` that names no heading in it, is a failure naming what was not found -- resolve the anchor with `iter_markdown_headings` and `normalise_heading` from `scripts/audit/text/markdown.py`, which already fold case and hyphen-versus-space, so `#fork-pull-requests-and-the-runner-pool` and `## Fork pull requests and the runner pool` compare equal and no GitHub slug implementation is needed; a heading carrying punctuation will not match its own GitHub anchor under that fold, which is a false failure telling an author to fix the anchor rather than a false pass, and the specification says so; a `posture` outside the vocabulary, a malformed file and an absent file are each a failure with a reason rather than a traceback. Commit subject: `Check each repository's stated fork posture.` |
| 3d | high | opus | none | Write the tests. `scripts/tests/test_ci_workflows.py` using `CheckTestCase` (`scripts/tests/base.py:303`), covering pass, fail and `not_applicable` for each of the three postures, a repository stating nothing, a dangling `documented` path, a `#anchor` naming no heading, a `posture` outside the vocabulary, and a malformed and an absent `.github/fork-posture.json`, and the `pull_request_target` rule with a data-only lane and a head-checkout lane. Add the shared fixture corpus decision 5 requires and a test asserting `tools/fork-lane-survey.py` and the new check return the same reachability verdict over it. The four frozen tables and the `docs/audits/README.md` row are 3c's, not yours: the specification page cannot pass the repository's own tests until the check is registered, so that surface moved to the step that registers it. Confirm they are right rather than adding them again. Commit subject: `Test the fork posture criterion.` |
| 3e | medium | sonnet | none | Read the current `tools/fork-exposure.py` in the `shakenfist/shakenfist` clone -- not this plan's token list, which is a summary and narrower than the file -- and report every shape its matcher accepts that 3d's corpus does not yet cover, with `file:line`. Add the missing fixtures to the corpus and nothing else. Report any divergence you cannot resolve rather than changing the check to match. Commit subject: `Widen the fork lane fixture corpus.` |

#### Risks and mitigations

* **The declaration and the prose drift apart.** A repository can
  change its posture in `.github/fork-posture.json` and leave the
  documentation saying the old thing, or move the documentation and
  leave the pointer dangling. Decision 2's pointer assertion catches
  the second and not the first: nothing cheap reads a sentence and
  decides whether it still means `approval`. The specification says
  so rather than implying the pair is held together.
* **Two readings of reachability diverge.** Decision 5's shared corpus
  is the mitigation; 3d's cross-check is where it bites. If the two
  cannot be made to agree, that is a finding about phase 1's survey
  and is reported, not papered over by relaxing the test.
* **The criterion fails most of the fleet on day one.** That is the
  intended reading and not a defect -- a repository stating nothing
  fails by design -- but it files an issue in 23 trackers at once.
  The management session runs `audit-manage-issues.py --dry-run` only,
  which does not bound the scheduled `consistency-audit.yml` run: the
  first weekly run after registration files those issues, and the sweep
  that answers them is phases 5 and 6.
* **`pull_request_target` has no live instance to test against.**
  Measured zero, so the rule is exercised by fixtures alone. 3e's
  corpus widening against another repository's matcher is the only
  external check available, and the plan says so rather than implying
  the rule has been proven in the field.

#### Definition of done

* `docs/audits/fork-guards.md` exists, is listed in
  `docs/audits/README.md`, and carries no hand-written
  `consistency-audit` marker block.
* The criterion has all six of its files in step, in the order
  `docs/consistency-audits.md:613-681` lists them, including the
  frozen lines in `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
  `FROZEN_CHECK_ORDER`. Not `FROZEN_COLUMN_NAMES`, and no `column`
  attribute: `test_criteria_sharing_a_spec_page_all_declare_a_column`
  asks for one only where several criteria share a specification page,
  and this one is alone on its own. The plan asked for a column before
  3c measured that, and was wrong.
* The filed issue title is exactly `Consistency: Fork guards`, which
  means the `issue_title` attribute is `Fork guards`:
  `audit_common.ISSUE_TITLE_PREFIX` prepends `Consistency: `, so
  spelling the prefix in the attribute would file
  `Consistency: Consistency: Fork guards`. The plan asked for the
  prefixed form before 3c caught that, and was wrong.
* `python3 scripts/audit-check.py --repo-path . --repo-name
  development` reports a verdict for the new id, and every other
  criterion reports what it reported before the change.
* For each of the three postures there is a test that passes and a
  test that fails, and for a repository stating nothing a test that
  fails; a repository with no fork-reachable self-hosted job reports
  `not_applicable` with a reason.
* A test asserts that a declaration whose `documented` path does not
  exist fails, and that one whose `#anchor` names no heading in that
  file fails, each naming what it could not find.
* A test asserts that a declaration with a `posture` outside the
  vocabulary fails as a criterion problem rather than raising, and
  that a malformed or absent `.github/fork-posture.json` fails with a
  reason rather than a traceback.
* The specification states, and `docs/audits/fork-guards.md` is read
  to confirm it states, that the check cannot tell a stance from a
  sentence about one named job and does not try. Decision 6 binds
  whoever writes a declaration, not the check, so there is no test to
  assert it: the criterion reads `posture` and resolves `documented`.
  This criterion replaced one asking for a test in both directions,
  which was written while decision 1 still had the check parsing
  prose.
* A test asserts that `tools/fork-lane-survey.py` and the new check
  return the same reachability verdict over the shared corpus, and
  the corpus contains at least one `pull_request_target` lane of each
  kind: data-only, and head-checkout.
* `pre-commit run --all-files` passes, and `review-coverage` is no
  worse than what main reports at the merge base once the files this
  branch adds are accounted for. Main reports 11 of 292 needing
  review; the branch reports 12 of 293, the one addition being
  `docs/audits/fork-guards.md`, which is in scope deliberately and
  carries no review mark yet. Phase 1 recorded its five additions the
  same way.
* No step quotes a count of repositories stating no posture that 3a
  did not measure.

#### Back brief

Three gates before any code moves.

The first is 3a's census, read in the management session before 3b
writes the declaration format from it: the census is what tells us
what each adopter will have to declare, and a format that cannot
express what a repository actually does is one 22 repositories will
adopt wrongly.

The second is decision 1 itself, which is the one a reviewer is most
likely to argue with. A declaration file parses more cleanly than a
prose section found at a path the check is told about, and the case
for the section is that it follows what two repositories already do
rather than asking 23 to adopt a new file first. If that trade is
wrong, it is cheaper to change before 3b writes the specification
than after 3c reads it.

The third is whether the criterion should fail a repository that
states nothing, given that doing so files an issue in most of the
fleet at once. The plan's position is that it should, because "no
gate here" on a repository that has one is worse than no measurement,
and because phases 5 and 6 are the sweep that answers those issues.

#### Execution notes

`tools/source-size-baseline` rises for
`scripts/audit/checks/ci_workflows.py`, 2613 to 3151. The criterion
went in its family module rather than a new one because that is how
this repository organises checks, and the 507 lines are the cost of
re-deriving reachability per repository instead of reading phase 1's
verdict file -- which the audit cannot do, since it runs with one
repository checked out. The alternative considered and declined was a
separate module for the helpers, which would have split one
criterion's logic across two files to keep a ratchet quiet.
`scripts/tests/test_ci_workflows.py` rises the same way, 3918 to
4781, for the 38 `ForkGuardsTest` methods and the shared corpus.

Step 3e earned its place in the step table. Reading
`tools/fork-exposure.py` at `5235c88323` against the corpus found 36
accepted shapes the corpus did not cover, and two divergences in the
permissive direction that the parity test could not see, because
parity holds two local readers against each other and both were wrong
the same way.

The first was fixed here, as a defect in what this phase shipped: the
head-content verb list stopped at `git checkout` and its siblings, so
`git worktree add`, `git read-tree`, `git restore`, `git am` and
`git apply` all read as the data-only shape, and `gh pr checkout 123`
read that way too because the matcher wanted a head token beside the
verb when the command's own argument is the reference. Each is a
`pull_request_target` job running a fork's code with this
repository's secrets, passing as a fork-safe lane. Four verbs and the
standalone command rule were added, with tests and two mutations.

The second is recorded and not fixed. Both local readers credit a
guard by finding the expression in the `if:`, where
`tools/fork-exposure.py` evaluates the boolean tree, so
`inputs.force || <guard>` and, under `pull_request_target`,
`github.event_name != 'pull_request' || <guard>` are credited with
guards they do not have. Fixing one reader alone would turn a known
over-credit into a corpus failure, so the fix is an expression parser
in both, which is its own change: development#594.

Twelve mutations now stand behind this plan: phase 1's six, and six
here, each breaking one property these tests claim to enforce -- the
self-hosted complement testing `fullmatch` rather than `search`, the
bare-scalar trigger reader, a `posture` outside the vocabulary being
a finding, and a dangling `documented` path being a finding. Two
more came with 3e's fix, removing the four new verbs and the
standalone `gh pr checkout` rule. All six were killed and the file
restored byte-identical each time. The script is carried between
rounds rather than re-improvised.

Back briefed on 2026-12-18 (AEDT) before any step ran, and all three
gates were answered as the plan proposed. Decision 1 stands: the
posture statement would be a `## Fork pull requests` section at a
path the check is told. Step 3b overturned that on measurement -- 1
of the 10 repositories that state a posture has such a heading, and
it is not `ryll` -- and the gate was put again on the corrected
figures, which chose the declaration file the first answer had
rejected. The premise the first answer rested on was mine and it was
wrong; decision 1 records both readings. A repository that states
nothing fails, with the sweep deferred to phases 5 and 6; the
scheduled run files the resulting issues once the criterion is
registered, whatever a by-hand session does with `--dry-run`. This session may push
the branch and open the pull request when the phase is done.

The step table's division between 3c and 3d moved as it ran. 3b's
specification page cannot be committed on its own: with the page
present and the check unregistered, `pre-commit` fails three ways --
the page is not linked from `docs/audits/README.md`, and two metadata
tests hold the documented list against the registry. So the four
frozen tables and the README row went to 3c, which registers the
check. 3c then leaves `test_every_check_is_reachable_from_a_test_module`
failing until a test module instantiates the class, so the smallest
green unit is all three steps: 3b, 3c and 3d land as one commit
naming each, which `implement-phase` allows where steps change the
same hunks.

The phase was planned and implementation began in the same session,
so the plan did not get the review pass the plan-then-review-then-
implement split normally gives it. That was asked for deliberately and
is recorded here rather than left to be inferred from the commit
dates.

### Phase 4: the inventory entry contract

Planning effort: **high**. The phase decides what an inventory entry
is and who is allowed to be asked for one, and both answers bind
every later phase that reads an entry.

Phase 3 shipped the posture half of this plan's criterion: whether a
repository declares how it handles fork pull requests. It handed
forward two rules it could not implement, because neither can be
checked against an inventory no repository has. This phase is those
two rules and the contract they need in order to mean anything.

#### Scope

In: a declared location and shape for a fork-exposure inventory, as a
contract a repository can satisfy; a criterion that reads it and
reports a self-hosted fork-reachable job with no entry, and an entry
recording `RUNS_PR_CODE` under `pull_request_target`; the tests, the
mutations that prove them, and the measurement that shows the
criterion cannot cry wolf on the day it lands; and the corrections
this plan's own phase 4 text and open question 3 needed, which the
planning commit has already made.

Out, and each for a stated reason:

* **`templates/fork-exposure/`.** The extraction is phase 7. The
  reference script has exactly one adopter -- `shakenfist`, which
  wrote it -- and grew from 571 to 913 lines while this plan was
  being written. Extracting a template from a single moving copy is
  the thing note n4 already forbids for `MERGE-TEMPLATE.md`, in the
  same words, and the argument does not change because the artefact
  is a script.
* **Reconciling `SELF_HOSTED_LABELS` across the fleet.** The
  divergence is measured and recorded below so that phase 7 need not
  measure it again, but a label set only has to be right inside a
  script that ships to adopters, and this phase ships no such script.
  Open question 3 stays open.
* **The fork guard disjunction over-credit** (development#594). Both
  readers still credit a guard inside a `||`. Fixing it changes what
  the phase 1 corpus asserts, so it is its own change.
* **The fork-safe lane, and its path.** Phase 6, and see the naming
  disagreement below.
* **Changing anything in another repository.** This phase reads the
  fleet and writes only here.

#### What the survey found

The survey verified every factual claim in this section as it stood,
against `development` at `d748670`, `shakenfist` `develop` at
`34dff2e6`, and `ryll` `develop` at `98741d3b`. Six claims were wrong
or stale. All six are corrected in place above and below; this table
records what they were, so a reader who remembers the old text can
see what moved.

| Claim as it stood | Verdict | What is true |
|---|---|---|
| `wave0-scan.sh:384-388` copies the base branch's script in and runs it | Stale | The behaviour is real, in `fork_exposure()` at `:397`; the copy is `:414-415` and the run `:416`. The file is 434 lines and those line numbers moved once already, so this plan now cites the function |
| Phase 4 lifts four `pull_request_target` case shapes from `test_fork_exposure.py` | Partly false | Three are there. "A data-only lane **without** an entry" is tested only under plain `pull_request` (`:79`). The case this phase most needs is the one case the reference lacks |
| `check_control_path_coupling()` is mutation-tested glob by glob | False | `test_missing_wave0_build_paths_fails` (`:410`) removes both globs at once and asserts one message. No test removes `**/requirements*.txt` alone |
| `fork-exposure.py` adds six labels to ryll's set | Stale | Seven. `bound-debian-13` was omitted. The drops are right |
| A draft `tools/survey-fork-guards.py` carries a third label set | Stale | Deleted in `e3f274d`, replaced by `tools/fork-lane-survey.py`, which defines no label set at all |
| development#574 "defers to this plan in its own text" | False | Its body says both "this criterion owns process and lane" and "anything workflow-shaped is the fork-guards criterion's". A lane is workflow-shaped, so the two sentences contradict each other |

Four things the survey found that this section had not claimed at
all, and which change the work:

**The audit has no inventory concept whatsoever.** `EXPOSURE`,
`RUNS_PR_CODE` and the word "inventory" appear nowhere in
`scripts/audit/`. Phase 3's `ForkGuards`
(`scripts/audit/checks/ci_workflows.py:3062`) reads a posture
declaration and a job list and nothing else. So this phase's scope is
entirely unshipped, exactly as the hand-forward describes, and there
is no half-built thing to finish.

**`.github/actionlint.yaml` is not a label vocabulary, and the
obvious design that uses it is wrong.** 22 of the 23 fully-scoped
repositories carry one (`cloudgood` is the exception). It would be
tempting to have a fork-exposure reader take its self-hosted label
set from the adopter's own copy, since that file has to be right for
`actionlint` to pass, and it would retire the duplication open
question 3 is about. It is wrong: the file is a **curated
per-repository subset** by design, and `teneral`'s own comment says
so -- "Only labels in use are declared". A repository that forgets to
declare a label would then have its job read as GitHub-hosted, which
is the silent direction and the exact failure `check_label_drift()`
exists to catch. Recorded here because the option looks good enough
that the next reader will think of it.

**`private-ci` is inside the audit's reach.** It is in the matrix
(`.github/workflows/consistency-audit.yml:85`), scoped by
`only_checks` to seven criteria including `eol-producers`
(`scripts/audit/repo.py:128`). So the producer definitions this
plan's Future work calls "the right answer" are readable from a check
in this repository: `CI_SIZES` in `conductor/provisioner.py` and
`STATIC_LABELS` in `conductor/staticrunners.py`. `VM_SIZE_LABELS`
(`scripts/audit/checks/runners.py:38`) already equals the `CI_SIZES`
keys exactly. That makes the derivation cheaper than the Future work
entry assumes, and it is still not this phase's, because no script
shipped here carries a label set.

**The two plans disagree about what phase 6 is.**
`PLAN-merge-process.md:2249-2252` says this plan's phase 6 ships a
harness at `templates/fork-safe-lane/`, and blocks its own phase 4 on
it. This plan's Execution table calls phase 6 "Scanner lanes", and
the answered open question 1 describes it as per-lane treatment work.
Both readings are present in this file: the paragraphs below, written
for phase 4, address phase 6 as the lane phase. Nothing is wrong in
the code and nothing is urgent, but phase 6 cannot be planned until
it is one thing, and the neighbouring plan has already fixed the path
name from the other side. Recorded as open question 4 rather than
settled here, because it is the neighbouring session's seam too.

#### Decisions

1. **The inventory is a file at a declared path, not prose.**
   `.github/fork-exposure.json`, beside the `.github/fork-posture.json`
   phase 3 landed. This is not a fresh judgement: phase 3 planned the
   prose-heading rule, measured it, and found 1 of the 10
   repositories that state a posture had a heading a reader could
   find -- and not `ryll`, the worked example. The measurement is in
   phase 3's decisions 1 and 2. Repeating the experiment to get the
   same answer is the only way this decision could be wrong.

2. **The criterion asks only a repository whose declared posture is
   `approval` or `both`.** A `guards`-posture repository answers the
   same question with a guard on every job, which phase 3 already
   measures; asking it for an inventory as well bills it twice for
   one assurance. A repository that has declared nothing fails
   `fork-guards` already, and a second finding adds nothing a
   maintainer can act on separately.

   This is also what keeps the criterion inside the plan's own
   sequencing rule: it fires on non-adoption rather than on the
   absence of something to adopt, and that falls out of the posture
   gate rather than having to be arranged.

   **The day-one count this decision predicted was wrong, and step 4d
   measured it.** The prediction was `not_applicable` everywhere and
   zero failures, on the premise that no repository carried a
   `fork-posture.json`. That premise was true when this phase was
   planned and false by the time it was built: `instar` declared
   `approval` in `a4d9cb6` on 2026-12-18, the day between, and it has
   no inventory, so it fails with 17 jobs listed. The 22 others are
   `not_applicable`. The design is unaffected -- `instar` opted in,
   the finding is true of it, and the specification carries a worked
   example to copy -- but the phase lands filing one issue rather than
   none, which is not what was approved on the understanding that it
   would report nothing. The lesson is narrower than the design: a
   day-one count measured at planning time is a fact about a fleet
   that moves, and this plan has now been overtaken by its own fleet
   twice.

3. **An entry is keyed by workflow file and job id, and carries an
   exposure level and a reason.** The five levels are phase 1's --
   `RUNS_PR_CODE`, `READS_PR_CODE`, `NO_CHECKOUT`, `ELSEWHERE`,
   `UNREACHABLE` -- and a test asserts the accepted set equals the
   one `tools/fork-lane-survey.py` uses, so the two cannot drift into
   separate vocabularies for the same question.

4. **The audit reads an entry; it does not evaluate it.** Whether the
   entry is *true* of the job is a person reading it against the
   rubric. This is phase 3's limit restated -- its spec page says "A
   guard is matched, not evaluated" -- and the spec page here has to
   say the same in as many words, because the failure to avoid is a
   green check read as "this lane is safe" when it means "somebody
   wrote a sentence about this lane".

5. **A separate criterion, `fork-inventory`, not an extension of
   `fork-guards`.** The remedies differ: one is "declare a posture",
   a paragraph and a file; the other is "describe every
   fork-reachable job", which is real work. The issue title is the
   fleet-wide idempotency key, so folding the second rule into the
   first would change what an already-open `Consistency: Fork guards`
   issue means to whoever is reading it. The two cannot double-file:
   a repository that has declared `approval` passes `fork-guards` and
   is the only kind this criterion asks anything of. They do not
   share a spec page, so neither declares a `column`.

6. **No YAML parser, and the job inventory comes from the shared
   parse.** `AGENTS.md:191` holds this repository to the standard
   library plus the `git` and `gh` CLIs; the reference implementation
   uses `yaml.safe_load`, which is available to it and not to us. So
   the declaration is JSON, and "is this job self-hosted, and can a
   fork's `pull_request` reach it" is taken from
   `scripts/audit/text/workflows.py`, as phase 1's decision 1
   requires of both sides of the seam. Note the trap that phase 3
   already hit twice: `GITHUB_HOSTED_LABEL_RE` must be used with
   `fullmatch`, never `search`, because `search` finds `ubuntu-22`
   inside the self-hosted label `ubuntu-22-04`.

#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | high | opus | none | Write `docs/audits/fork-inventory.md` and settle the entry schema. Read this phase's decisions first, and phase 3's `docs/audits/fork-guards.md` as the structural model -- same heading shape, same wrap at 72, same closing `## Projects` section. The schema is JSON at `.github/fork-exposure.json`: a mapping of `"<workflow file>:<job id>"` to an object with `exposure` (one of phase 1's five levels) and `reason` (a non-empty string). Say on the page, in as many words, that an entry is read and not evaluated, and that a pass means somebody wrote a sentence about the lane rather than that the lane is safe -- decision 4 exists because that misreading is the expensive one. Do not cite this plan's phase or decision numbers in the page: `docs/audits/plan-history-in-source.md` forbids it. Change no Python. |
| 4b | high | opus | none | Add the criterion. **It is six files, and naming five is the characteristic defect here.** (1) A `ForkInventory` class in `scripts/audit/checks/ci_workflows.py`, mirroring `ForkGuards` at `:3062`: `id = 'fork-inventory'`, `spec = 'docs/audits/fork-inventory.md'`, `template = None`, `issue_title = 'Fork inventory'` -- **bare**, because `audit_common.ISSUE_TITLE_PREFIX` prepends `'Consistency: '` (`scripts/audit_common.py:63,75`) and a prefixed attribute files `Consistency: Consistency: ...`. Declare **no** `column`: `test_criteria_sharing_a_spec_page_all_declare_a_column` (`scripts/tests/test_metadata.py:697`) requires one only of criteria that share a spec page, and this one does not. (2) Register it in `CHECKS` in `scripts/audit/registry.py` beside `ForkGuards`. (3) Its lines in `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and `FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py`. (4) Its row in `docs/audits/README.md`. (5) Tests in `scripts/tests/test_ci_workflows.py` using `CheckTestCase` (`scripts/tests/base.py:303`), covering pass, fail and `not_applicable`-with-a-reason for each declared posture. (6) `tools/source-size-baseline` if the ratchet refuses -- raise it by hand and say why in the report, never silently. Report a record with `status` one of `pass`, `fail`, `not_applicable`, `error` (`scripts/audit/check.py:23-35`); an omitted check renders as `unknown`, so a criterion that does not apply says so with a reason. |
| 4c | high | opus | none | Write the test case the reference implementation lacks, and the ones phase 3's review rounds show are worth having. The gap: every `pull_request_target` test in `shakenfist/tests/test_fork_exposure.py` supplies an entry, so "a data-only `pull_request_target` lane with **no** entry" is covered only under plain `pull_request` (`:79`). Copy the shape of the reference's `_tree()` and `_run()` helpers rather than citing them. Then widen: a job whose `runs-on` is a flow-style mapping, a matrix-resolved runner, and an entry naming a job that does not exist -- phase 3 found two false passes in exactly this kind of gap at its step 3e. Leave the work uncommitted and report which file each test is in. |
| 4d | high | opus | worktree | Prove the tests would fail, and prove the criterion cannot cry wolf. Write the mutations as a runnable script under this session's scratchpad, carried forward in the same style as phase 3's -- mutate a **copy**, never the checkout, restore from the copy and never with `git checkout <dir>`, run each mutant under `timeout`, and count a timeout as killed. At minimum: drop the posture gate, accept an exposure level outside the five, accept an entry with an empty reason, stop reporting a job with no entry, and stop reporting `RUNS_PR_CODE` under `pull_request_target`. Separately, measure the day-one verdict across the 23 fully-scoped repositories and report the counts of `pass`, `fail` and `not_applicable` with reasons -- decision 2 predicts `not_applicable` everywhere and zero `fail`, and a single `fail` falsifies the sequencing argument, so report the number you get rather than the number predicted. Confirm the file is byte-identical after each mutation. |

Steps run in order. 4a settles the schema that 4b implements and 4c
tests, and 4d needs 4b and 4c in the tree. None of them may run in
parallel, because all four write to one worktree and three of them
run `pre-commit`.

#### Risks and mitigations

* **A criterion that fires nowhere is a criterion nobody tests.**
  Decision 2 means the first fleet run reports `not_applicable`
  across the board, which looks identical to a criterion that is
  broken. Mitigation: 4d measures the day-one verdict and reports the
  reason strings, and 4b's tests carry a fixture for every posture
  including the ones that do not exist in the fleet yet, so the
  firing paths are exercised in tests even though nothing in the
  fleet exercises them.
* **Two inventories, one subject.** An adopter of phase 7's template
  would carry the reference's Python `EXPOSURE` dict *and* this
  phase's JSON file, and nothing holds them together. Mitigation:
  this is recorded as phase 7's inheritance rather than solved here
  -- phase 7 either generates one from the other or picks one -- and
  the risk is stated on the spec page so an early adopter is not
  surprised. It is a real cost of landing the contract before the
  template, and the alternative cost was extracting a template from a
  single moving copy.
* **The exposure vocabulary drifts.** Two files would then describe
  the same lane in different words. Mitigation: the test in decision
  3 asserts set equality against `tools/fork-lane-survey.py`, so a
  level added on one side fails on the other.
* **The posture gate is a permissive default.** A repository that
  declares `guards` is never asked for an inventory, so a job of its
  that no guard actually covers is invisible to this criterion.
  Mitigation: that is `fork-guards`' job and it already does it;
  phase 5's sweep is where an uncovered job is found. The spec page
  says which criterion owns which half, so neither is read as
  covering both.

#### Definition of done

Every item is a command, and the number reported is the number the
command printed:

- [x] `docs/audits/fork-inventory.md` exists, has exactly one row in
      `docs/audits/README.md`, and contains no hand-written
      `consistency-audit` marker block.
- [x] `ForkInventory` is registered: `python3 -c` over
      `scripts/audit/registry.py` prints its position in `CHECKS`.
- [x] `issue_title` is `'Fork inventory'` with no prefix, and the
      filed title is `'Consistency: Fork inventory'`.
- [x] `'column' in ForkInventory.__dict__` is `False`.
- [x] `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
      `FROZEN_CHECK_ORDER` each carry a `fork-inventory` line.
- [x] `python3 -m unittest discover -s scripts/tests -t scripts`
      passes, with a count at or above the 3,518 main reports at
      `d748670` plus this phase's additions. (pytest is not installed
      here; do not reach for it.)
- [x] `pre-commit run --all-files` exits 0 with every hook passing.
- [x] `scripts/audit-check.py --repo-path . --repo-name development`
      reports `fork-inventory` as `not_applicable`, and the reason
      names the absent declaration rather than being empty.
- [x] Across the 23 fully-scoped repositories, every `fork-inventory`
      verdict is one the gate explains: `not_applicable` where no
      posture is declared, and a `fail` only where one is declared and
      no inventory answers it. **Measured 2026-12-19: 22
      `not_applicable`, 1 `fail` (`instar`).** This criterion as first
      written asked for zero failures, which was a prediction rather
      than a property and is recorded in decision 2 as overtaken.
- [x] Every mutation in 4d's script is killed, each run under
      `timeout`, and the mutated file is byte-identical to its
      original afterwards.
- [x] No count anywhere in this phase's text is stated without the
      command that produced it.

#### Back brief

Before any step runs, put these to the operator in one question:

1. **The posture gate.** Decision 2 means this criterion reports
   nothing at all until a repository declares a posture. That is
   deliberate, and it is the sequencing rule working, but it also
   means the phase ships a check with no fleet-wide effect on the day
   it lands. Confirm that is wanted rather than a criterion that asks
   every repository for an inventory and fails the ones with none.
2. **`.github/fork-exposure.json` as the path.** It sits beside
   `.github/fork-posture.json`, and a repository adopting phase 7's
   template later would carry a third artefact in `tools/`. Confirm
   the path before 4a writes it into a specification, because moving
   it afterwards means moving an adopter's file.
3. **Whether this session may open the pull request** for the phase.

#### Execution notes

Phase 4 was re-scoped on 2026-12-18, before any step ran, from "the
inventory template" to "the inventory entry contract". The operator
chose it from three options after the planning run measured that
`tools/fork-exposure.py` has exactly one adopter and had grown 571 to
913 lines during this plan's own writing. The extraction became phase
7; the push audit moved from 7 to 8, which nothing cited. The
sentence in the Execution table's preamble that made phase 5 depend
on phase 4's template now names phase 7.

The planning run also reopened development#594. It had been closed
automatically when #595 merged, by a sentence in `6ebf68d` that
opened with the word `Fixes` immediately followed by the issue's
number and went on to say the issue was *not* resolved there.
GitHub's close-keyword matcher reads the keyword and the number and
ignores the sentence. The defect it tracks is unfixed, so the Future
work entry below stands as written; only the tracker had drifted.

**Execution, 2026-12-19 (AEDT).** The back brief was answered before
any step ran: the posture gate kept, `.github/fork-exposure.json`
confirmed as the path, and this session given leave to open the pull
request.

Steps 4a and 4b landed as one commit. A specification page that links
a compliance section while its check is unregistered fails
`test_unmeasured_specs_link_no_section` and
`test_the_documented_list_is_the_real_one` by design, so the page
cannot land before the code; 4a established that against a brief that
claimed both would pass. The `docs/audits/README.md` row moved from
4b to 4a for the same reason, so the index is never inconsistent
between two commits. Phase 3 combined three steps on the same
argument.

Three corrections the steps made to their own briefs, each verified
here before being accepted. 4a's, above. 4c was told that every
`pull_request_target` test in this repository supplies an entry --
true of the reference implementation, false here. 4c was also told
that the fork lane reader resolves a matrix the way the reference
does; it does not, and `fork_lane_self_hosted` returns `None` for any
expression so the job stays in scope unjudged. The sibling
scarce-runner reader in the same file does resolve one, so the two
answer adjacent questions differently on purpose. The consequence --
a matrix resolving only to GitHub-hosted images is asked for an entry
it does not need -- was measured rather than argued: no lane among
the 148 the verdict file records is affected, because all three with
an expression in `runs-on` carry a literal `self-hosted` label or are
bound runners.

One design change was kept. 4b split `fork_posture_value()` out of
`fork_posture_declaration()` so a criterion gated on the posture can
read it without also requiring the documentation pointer. Every
message and behaviour of the original is unchanged and it now
delegates. Reusing it whole would have made a repository with a valid
posture and a broken pointer `not_applicable` here, suppressing this
question for a defect that belongs to `fork-guards`.

Two corrections were the management session's own. The specification
said an entry naming no job is ignored, flat, while the code
shape-checks every entry; the code is right, because a malformed
entry is a malformed file whether or not its key resolves, so the
page now says so. And a comment on 4c's matrix test claimed the test
shows the matrix is not read, which it cannot, since the assertion
holds either way.

**Mutation testing: eleven mutants, all killed, the file restored
byte-identical after each.** The running total for this plan goes
from twelve to twenty-three. The script is
`scratchpad/step-4d/mutate.py` under this session's scratchpad. The
mutants covered the posture gate, each field rule, both findings,
both halves of the population filter, the `guards` exclusion, the
unresolvable-runner case and the `fullmatch` trap.

**Mutation 6 found a test that could not fail.**
`test_the_hosted_label_pattern_is_matched_whole` asserted that
`GITHUB_HOSTED_LABEL_RE.search` matches `ubuntu-22-04` and
`fullmatch` does not -- both true whatever the reader calls, so
changing the reader from `fullmatch` to `search` left the test green
while other tests caught it. It now goes through
`fork_lane_self_hosted`, where the mutation lives, and was confirmed
to fail against that mutant and to pass once restored. A test named
for a trap that cannot catch it is worse than no test, because the
name is what a later reader trusts.

**The day-one measurement was taken from the gate rather than from a
fleet sweep.** `applies()` reads the posture declaration first and
returns a reason when it is absent, so absence implies
`not_applicable` with nothing else run, and
`test_no_posture_declaration_is_not_applicable_and_names_fork_guards`
asserts that link. Checking the file's presence across the 23 by API
therefore settles the fleet verdict without 23 clones, which is how
phases 1 and 3 answered the same question. One repository was then
cloned shallow and run end to end, because the API check alone cannot
show what a real tree reports.

That measurement falsified this phase's own prediction, and decision
2 and the definition of done both record it rather than being
quietly adjusted: `instar` declared `approval` in `a4d9cb6` on
2026-12-18, between this phase being planned and being built, so the
criterion lands failing one repository with 17 jobs listed, not zero.

`tools/source-size-baseline` rose by hand in two entries, each to
exactly the new line count: `scripts/audit/checks/ci_workflows.py`
3160 to 3312, and `scripts/tests/test_ci_workflows.py` 4805 to 5174.
Both files grow rather than split because the criterion lives beside
its sibling and shares that family's fixtures.

### Phase 5: the guard sweep

Planning effort: **high**. The phase decides what lands in six other
repositories' issue trackers, and this plan puts anything reaching
another repository's tracker at the same effort as a change to what
a criterion means.

#### Scope

In scope:

* This repository's own two fork-reachable lanes that execute pull
  request code on the long-lived pool, remedied here rather than
  asked for by an issue.
* A posture declaration, the contributor-facing prose it points at,
  and an inventory for this repository.
* One issue per repository for the other six, naming each job and
  asking for the move to an ephemeral runner or the written reason it
  stays.
* A record of which job is named in which issue.

Out of scope:

* The moves themselves in the other six repositories. They are the
  owning repositories' work, and the issue is the ask.
* The CodeQL guard drift and the secret-scan ignore rules. Both are
  already filed as `development#585` and `development#586`, and the
  sweep points at them rather than restating a remedy.
* Any new criterion, and any change to an existing one. This phase
  adds nothing to `scripts/audit/`.
* The fork-safe lane and its harness, and `templates/fork-exposure/`.
* The approval setting's export and assertion, which waits on a
  credential decision.

#### What the survey found

The survey ran on 2026-12-19, against this repository at `2bfe49a` and
the fleet's default branches as they stood that morning.

| Claim | Verdict | Where |
|---|---|---|
| Phase 5 depends on the template this plan's later phase extracts | False, and corrected at source | The sweep needs the entry contract, not the script that reads one. `docs/audits/fork-inventory.md` carries the contract, a worked three-entry example and an explicit "No template", so a repository can write an inventory today |
| `tools/fork-exposure.py` exists in one of the 23 fully-scoped repositories | True | `shakenfist` only; `tools/wave0-scan.sh` is in three, and neither of the other two calls `fork_exposure()` |
| `COUPLED_BUILD_PATHS` is at `tools/wave0-scan.sh:143` | False | It is `tools/fork-exposure.py:143`, used at `:677`. `wave0-scan.sh:136` does hold `BUILD_PATHS`, which is what made the wrong file invisible |
| `shakenfist/tests/test_fork_exposure.py` has 33 tests | False | 31 |
| `fork_exposure()` is at `tools/wave0-scan.sh:397` | Stale | `:400`. The copy at `:414` and the `python3 -I` run at `:416` are right, and `:96-97` does die when the base ref carries no copy |
| `SELF_HOSTED_LABELS` adds seven labels to ryll's set and drops four | True | `tools/fork-exposure.py:155-173` against `ryll/tools/check-fork-guards.py:81-95` |
| The neighbouring plan assigns the lane harness here, at `PLAN-merge-process.md:2034-2037` | Stale citation, claim intact | The text is now at `PLAN-merge-process.md:2249-2252`. This file cited the old numbers twice |
| `development#574` still contradicts itself about who owns the lane | True | Untouched since 2026-12-16; both sentences stand |
| This repository fails `fork-guards` | True, and nobody had claimed it | Seven fork-reachable jobs and no `.github/fork-posture.json`, which also makes `fork-inventory` `not_applicable` here |
| The fleet's verdicts are still current | Partly | 11 of the 23 default branches have moved since the verdicts were read on 2026-12-17; two touched workflows, `instar`'s `functional-tests.yml` and this repository's `renovate-fleet.yml` |
| One repository declares a posture | True | `instar`, `approval`, in `a4d9cb6` on 2026-12-18. No repository carries a `.github/fork-exposure.json` |

Two of those are corrected in this file as part of the planning
commit, so a later step does not rediscover them: the wrong file for
`COUPLED_BUILD_PATHS`, the test count, the `fork_exposure()` line and
both dead citations of the neighbouring plan.

**The work list.** Of the 175 records in
`tools/fork-lane-verdicts.json`, 75 are `RUNS_PR_CODE`; 37 of those
sit on a host with no `vm` label, and 8 of the 37 already carry a
documented exposure with the remedy in place. That leaves **29 jobs
in 7 repositories** this phase is about:

| Repository | Jobs | Of which a guard would fix | Of which ryll-treatment would |
|---|---|---|---|
| `instar` | 12 | 11 | 1 |
| `kerbside` | 4 | 2 | 2 |
| `kerbside-patches` | 4 | 2 | 2 |
| `divergulent` | 3 | 2 | 1 |
| `development` | 2 | 2 | 0 |
| `shakenfist` | 2 | 1 | 1 |
| `visual-digest-rust` | 2 | 1 | 1 |

Seven of the 29 belong to the two classes already filed: the CodeQL
`analyze` jobs in `kerbside` and `visual-digest-rust`, and the five
`gitleaks` or `credential_scan` jobs.

#### Decisions

1. **The dependency on the template extraction is dropped.** The
   Execution table's preamble said this phase waited for the template,
   a sentence that was true when the template and the entry contract
   were one phase. Splitting them moved the contract into the phase
   that has now landed and left the sentence pointing at the half this
   phase does not use: the sweep asks a repository to write down why a
   job stays, and `docs/audits/fork-inventory.md` already says how,
   declines to ship a template, and gives a worked example. The
   sentence is corrected rather than honoured, and this is the decision
   most worth arguing with, because it overrides something this plan
   states about itself.

2. **This repository is remedied, not asked.** It is one of the seven,
   it fails `fork-guards` today, and it is where both criteria were
   written. An issue filed against ourselves asking for what we have
   not done, in the same pull request as six issues asking others for
   it, is the weakest possible form of the ask. Its two lanes are
   fixed, its posture is declared and its inventory is written in this
   phase's own pull request, and that inventory becomes the worked
   example the six issues point at. It also pre-empts the audit, which
   will file the same finding against us on its next scheduled run.

3. **One issue per repository, not one per job.** Twenty-nine issues
   would be filed in one morning against seven trackers and would
   be read as spam. Each issue carries a table of that repository's
   jobs with the runner, the verdict and the remedy, so the unit of
   work is per job while the unit of correspondence is per repository.

4. **The sweep asks only what the weekly audit does not.** Since the
   posture criterion landed, the audit asks every repository with a
   fork-reachable job to declare a posture, and asks a repository that
   declares `approval` or `both` for an inventory. Those asks are the
   audit's and recur weekly. What no criterion asks, and what this
   phase exists for, is the per-job decision: move this job to an
   ephemeral runner, or write down why it stays. The issues ask that,
   and refer the declaration half to the audit's own issue rather than
   duplicating it.

5. **The two filed classes are named and pointed at.** An issue that
   names a CodeQL `analyze` job without saying that the remedy is a
   template resync tracked elsewhere invites a second, divergent fix.
   Each of the seven jobs in those classes is listed in its
   repository's table with the filed issue in its remedy cell, and
   nothing else is said about it.

6. **The work list is re-read before anything is filed.** The verdicts
   were read on 2026-12-17 and `instar`'s `functional-tests.yml` has
   moved since, which is where 9 of its 12 jobs live. The re-read is a
   step of its own, it covers every repository whose default branch
   has moved, and a job that has gone is dropped from the list rather
   than filed.

7. **Nothing is filed until the session filing it has been told to.**
   These are public issues in other repositories. The step that writes
   them leaves them as files; the management session files them after
   an explicit yes, and records the numbers.

8. **No issue body cites a phase, a decision or an open question of
   this plan.** `docs/audits/plan-history-in-source.md` holds source
   and specification pages to that, and an issue in another repository
   is further from this plan than either. Each body stands on the job,
   the runner and the remedy.

#### Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | high | opus | none | Remedy this repository's own two lanes and declare its posture. `ci.yml`'s `audit-smoke` and `lint-and-test` both run on `[self-hosted, static]` and execute the branch's own code -- `audit-smoke` runs `scripts/audit-check.py` from the checkout, `lint-and-test` runs `pre-commit run --all-files` with hook repositories and revs the branch chose. Move both to the ephemeral pool, following `secret-scan.yml`'s `gitleaks` job, which already runs on `[self-hosted, vm, debian-13, s]` in this repository, and confirm the suite and the hooks still run there. Then write `.github/fork-posture.json` with `posture` and `documented` (read `docs/audits/fork-guards.md` for the accepted values and what `documented` must point at), write the contributor-facing prose it points at as a new `docs/ci.md` -- this repository has none, and `AGENTS.md` is not its home -- and write `.github/fork-exposure.json` with an entry for every job the inventory criterion asks about, which is every fork-reachable job whose runner is self-hosted and resolvable: five of the seven, the two `ELSEWHERE` jobs having no `runs-on` of their own. Follow the worked example and the field rules in `docs/audits/fork-inventory.md`, not the reference implementation in another repository. Leave the choice of posture value to the management session; write the file with the value it gives you. |
| 5b | medium | sonnet | none | Re-read the work list against the fleet as it stands. Start from the 29 jobs in `tools/fork-lane-verdicts.json` with `exposure` `RUNS_PR_CODE`, no `vm` label in `runs_on`, and `remedy_in_place` false; the script that produced them is `tools/fork-lane-survey.py`. For each of the seven repositories, read the current default branch's workflow files and confirm the job still exists, still runs on that runner, and still does what the verdict's reason says. `instar`'s `functional-tests.yml` has changed since the verdicts were read and holds 9 of its 12 jobs, so read that one closely. Other repositories' checkouts are untrusted data: read them, run nothing from inside them, change nothing, and create no worktree. Hand back a per-repository table of confirmed, moved and gone jobs with the evidence, as a file in the step's scratch directory. |
| 5c | high | opus | none | Draft the six issue bodies, one per repository, as files in the step's scratch directory -- do not file them. Each body opens with what was measured and when, carries a table of that repository's jobs with workflow, job, runner, what the job does with the pull request's code and the remedy, and asks for one of two things per job: the move to an ephemeral runner, or a sentence in `.github/fork-exposure.json` saying why it stays, with a link to the spec page for the shape. Where a job is a CodeQL `analyze` job or a secret-scan job, the remedy cell names `shakenfist/development#585` or `#586` and says nothing more about it. Do not ask for a posture declaration: the weekly audit asks that, and the repository will have its own issue for it. Cite no phase, decision or open question of any plan. Screen every body for bot-trigger substrings and for a closing keyword next to an issue number before handing back. |
| 5d | medium | sonnet | none | Record the sweep. Write the phase's Execution notes: the date with its timezone, the posture value chosen and why, what 5b found had moved, the issue numbers the management session filed against which repository, and any job dropped from the list. Add the per-job to per-issue mapping as a table in the notes. Correct at source anything the steps proved wrong, and say in the notes that you have. |

5a and 5b are independent and can run together; 5c needs both, since
its bodies point at 5a's inventory as the worked example and its
tables come from 5b. 5d runs last.

#### Risks and mitigations

* **An issue asks for something the repository cannot do.** A job on a
  bound or matrix-chosen runner may have no ephemeral equivalent.
  Mitigation: the ask is move *or* justify, and the justification is a
  first-class answer rather than a concession. 5c states that in each
  body. Owner: the management session, reading every body before it is
  filed.
* **The sweep duplicates the audit's weekly ask.** Mitigation:
  decision 4, and 5c is briefed not to ask for a declaration at all.
  Owner: the management session, which reads the audit's own issue for
  one of the seven repositories before filing.
* **The work list is stale where it matters most.** `instar` is 12 of
  the 29 and has moved. Mitigation: 5b, which is a step rather than a
  caveat, and which drops a job that has gone.
* **Moving this repository's lanes to the ephemeral pool breaks its
  own CI.** The audit smoke job installs a pinned skillsaw and the
  lint job installs pre-commit hooks from the network. Mitigation: 5a
  confirms both on the ephemeral pool before the posture files are
  written, and the pull request's own CI is the check. Owner: whoever
  reviews 5a, who should not accept a green local run as evidence.
* **Declaring `approval` asserts a GitHub setting nothing here can
  read.** Mitigation: the posture value is a back-brief gate, not a
  step's choice, and the prose `documented` points at says what the
  repository does rather than what a setting is set to.

#### Definition of done

Every item is a command and the number reported is the number the
command printed.

* [x] `python3 scripts/audit-check.py --repo-path . --repo-name development`
  reports `fork-guards` as `pass`.
* [x] The same run reports `fork-inventory` as `pass`, not
  `not_applicable`.
* [x] `.github/fork-exposure.json` parses and has one entry for every
  job the criterion asks about, with no entry whose key names no job:
  the criterion's own two findings are both absent from the run above.
* [x] `grep -c 'self-hosted' .github/workflows/ci.yml` and a read of
  the file show no job that executes branch code on a runner without
  the `vm` label.
* [x] `docs/ci.md` exists, says how this repository handles fork pull
  requests, and is the file `.github/fork-posture.json`'s `documented`
  key names.
* [x] `python3 -m unittest discover -s scripts/tests -t scripts --buffer`
  reports OK, with a count at least that of the branch point.
* [x] `pre-commit run --all-files` exits 0.
* [x] Six issue bodies exist as filed issues, each naming every job its
  repository owns from the re-read list, and none of them contains a
  bot-trigger phrase or a closing keyword next to an issue number.
* [x] Every one of the 29 jobs is either named in a filed issue,
  remedied in #605, or recorded in the Execution notes as
  dropped with the reason.
* [x] No file under `scripts/audit/` is changed by this phase:
  `git diff --stat main..HEAD -- scripts/audit/` prints nothing.

#### Back brief

Three answers are needed before 5a commits, and one before 5c's work
is filed.

1. **What posture does this repository declare?** `approval` says a
   maintainer approves an external pull request before its lanes run,
   which is what the GitHub setting phase 2 wants to export would
   enforce; `guards` says the lanes skip on a fork pull request
   instead, which costs an external contributor all lint and audit
   feedback; `both` says each lane does one or the other. Only
   `approval` and `both` bring the inventory criterion into play, and
   the inventory is what this phase wants as the worked example.
   Recommended: `approval`.
2. **May the two lanes move to the ephemeral pool?** This changes
   where this repository's own CI runs. Recommended: yes, since the
   alternative is to keep executing contributors' code on the
   long-lived pool and write that down.
3. **Is `docs/ci.md` the right home for the prose?** The alternative
   is a section in an existing page.
4. **May this session file the six issues, and in which repositories?**
   Nothing is filed without this answer. The six are `instar`,
   `kerbside`, `kerbside-patches`, `divergulent`, `shakenfist` and
   `visual-digest-rust`.

#### Execution notes

Implemented 2026-12-19 (AEDT, +11) on branch
`fork-guards-phase-05-sweep`, as shakenfist/development#605, and closed
out on 2026-12-27 by shakenfist/development#651, which recorded the
remaining four filings. The close-out has its own pull request because
phase 6 is unstarted with no date and the filings needed recording
now.

**Back brief answers.** The posture is `approval`. Both gate jobs move
to the ephemeral pool. The prose home is `docs/ci.md`, chosen by the
management session rather than asked, since `docs/` is this
repository's default home for anything a person would also read.
**The sweep was trialled on two repositories before the rest.**
`shakenfist` and `instar` were filed first as a trial of the wording,
overriding decision 7's assumption that all six would be filed at once.
The other four bodies were written and held in a session scratch
directory, which is cleared without notice, and were lost; the
disposition table is the durable record because it records the jobs and
not the wording. The four were re-drafted and filed on 2026-12-27.

**Step order.** 5a and 5b ran in parallel: 5a wrote to the worktree
and 5b only read other repositories, so they could not collide. 5c ran
after both, because its tables come from 5b and its worked example is
5a's. 5d was written in the management session rather than by the
sub-agent the step table names, because it records decisions only that
session held; a brief carrying all of them would have been the record
itself.

**The brief to 5a was wrong, and how it was wrong is worth keeping.**
It said to expect five inventory entries, a number taken from
`tools/fork-lane-verdicts.json`. The criterion asks for seven. The
verdict file also holds seven records for this repository -- and not
the same seven. The survey marks a guarded job as not fork-reachable
(`tools/fork-lane-survey.py:660`), while the criterion asks for an
entry whether or not a guard covers the job, so CodeQL's `analyze` job
and the mermaid lint are asked about here and absent there, and the
two reusable-workflow callers are the other way about. Both counts
being seven is a coincidence that hid the difference. Neither list is
wrong; they answer different questions, and until now nothing said so.

**Kept deliberately, having not been asked for.** The move puts
`ci.yml` into `expensive-lane-path-filter`'s population, which wants a
`docs/` exclusion these gate jobs must not have, since the suites read
the audit specifications and the documents whose prose they parse; the
`audit-ok: no-path-filter` marker is that criterion's own sanctioned
exception for a lane that must run anyway, and stripping it from a
copy of the tree flips the criterion to `fail`. `AGENTS.md` gains four
lines saying a new fork-reachable job needs an entry, which is a
convention that cannot be read off the code. The management session
trimmed the README's review-tracking entry so the new page could join
the documentation index inside the 150-line limit.

**What the re-read found.** All 27 jobs outside this repository are
still present, on the same runners, doing what their verdicts say: 0
moved, 0 gone, 0 reasons falsified. Read at `develop` for all six --
`instar` 742be6005e, `kerbside` 688830de1e, `kerbside-patches`
f925cd2d49, `shakenfist` 4d6ceccd43, `divergulent` 5cc67922f4,
`visual-digest-rust` 146bf69c64. Two of the 27 are not on shared hosts
at all: `kerbside`'s `sf-e2e` and `kerbside-patches`' `test_installs`
run on runners bound per run, and are in scope only because they carry
no `vm` label. Their issues name that and put the written reason as
the likely answer, rather than asking for a move with no label to add.

**What this population inherits.** The sweep's list comes from the
survey, which reads a guard as making a job unreachable. The reader
behind that credits a guard inside a disjunction, which is the defect
`development#594` records and which is still open, so a job whose
guard sits in a disjunction may be missing from the list below. The
sweep does not re-derive reachability, so it cannot see what that
reader missed.

**Disposition of the 29 jobs.**

| Repository | Jobs | Disposition |
|---|---|---|
| `development` | `ci.yml:lint-and-test`, `ci.yml:audit-smoke` | Remedied in #605: both moved to the ephemeral pool |
| `instar` | `coverage-fuzz`, `differential-fuzz`, `build-and-test`, `check_paths`, `ci-tooling`, `integration-convert-qcow2`, `integration-convert-vhd`, `integration-core`, `oslo-crossval-master`, `package-smoke`, `snapshot-harnesses`, `lint` | Filed as `instar#1132` |
| `shakenfist` | `code-formatting.yml:code-formatters` | Filed as `shakenfist/shakenfist#5356`; its `functional-tests.yml:credential_scan` is named there against `development#586` |
| `kerbside` | `codeql-analysis.yml:analyze` (`development#585`), `functional-tests.yml:credential_scan` (`development#586`), `functional-tests.yml:docs_checks`, `sf-e2e-functional.yml:sf-e2e` | Filed as `kerbside#903` |
| `kerbside-patches` | `functional-tests.yml:check_paths`, `functional-tests.yml:test_installs`, `rebase-tests.yml:automated_lint_fixer`, `secret-scanning.yml:credential_scan` (`development#586`) | Filed as `kerbside-patches#2237` |
| `divergulent` | `sample-output.yml:sample`, `unit-tests.yml:checks`, `secret-scan.yml:gitleaks` (`development#586`) | Filed as `divergulent#191` |
| `visual-digest-rust` | `codeql-analysis.yml:analyze` (`development#585`), `content-scan.yml:gitleaks` (`development#586`) | Filed as `visual-digest-rust#106`; see below |

**The remaining four were filed on 2026-12-27 (AEDT, +11), and the
fleet had moved under them.** The held bodies were gone with their
scratch directory, so they were re-drafted from the disposition table
and 5b's re-read was repeated against current heads: `kerbside`
8e49a37b6e, `kerbside-patches` 82cb3c03e0, `divergulent` 771a88f80f,
`visual-digest-rust` 832d967b4d, all four moved since 2026-12-19. All
13 jobs are still present, on the same runners, doing what their
verdicts say: 0 moved, 0 gone. One citation drifted -- `kerbside`'s
`docs_checks` now runs `tools/lint/check-backend-tls-claims.py` rather
than `tools/check-backend-tls-claims.py` -- and one verdict deepened
without changing: `sf-e2e` has gained a `check-unit-sandbox.py` step on
the cluster primary. `kerbside`'s CodeQL verdict was confirmed as
written, its four pinned languages and `autobuild` step included. The drifted citation is
corrected at source in `tools/fork-lane-verdicts.json`, with the
re-read head named in the reason because `sources` still records the
earlier read and only the four swept jobs were re-read; a deepened
verdict is deliberately not corrected at source (as with `instar`'s
`integration-core`), a falsified citation is. The convention is
recorded in `ARCHITECTURE.md`. The reconciliation hook compares job
sets, so no snapshot changed. The four re-drafted bodies were screened
as 5c requires, for bot-trigger phrases and for a closing keyword next
to an issue number; the screening was repeated against the live bodies during
review and found neither, using `gh issue view N --repo OWNER/REPO
--json body --jq .body` piped through the patterns 5c specifies.

**What the eight days changed, and it is the finding of this half.**
`kerbside` (2026-12-19) and `divergulent` (2026-12-25) each declared an
`approval` posture and wrote a complete `.github/fork-exposure.json`,
each to close the weekly audit's own `Consistency: Fork guards` issue
-- `kerbside#836` and `divergulent#170`, both closed. So the audit's
recurring ask produced the inventories without the sweep, which is
decision 4 working as designed from the other end, and the two bodies
were re-drafted to acknowledge the inventories and ask only the runner
half. That half is real but narrow, and it asks past the published
contract: `docs/audits/fork-inventory.md` asks `reason` for what a job
does, not for a judgement about its runner. The ask is therefore
phrased as extending an entry rather than writing one, and the gap
between the two is worth a decision of its own before any criterion is
asked to measure it.

Neither inventory meets the `documented-exposure` rubric's third
condition, a compensating control or a closing condition, which the
contract does not ask for, so the swept remedies stand and `docs_checks`
is still not documented-exposure. The `allowlist` lanes of those two
repositories now do have inventory entries, so their `remedy_in_place`
flags and the tally under Phase 1 are stale until the next full survey;
they are left as read rather than flipped by hand. `kerbside-patches` and `visual-digest-rust` have
declared nothing and carry the audit's open issues, `kerbside-patches#2220`
and `visual-digest-rust#103`; their bodies say so and ask nothing about
the declaration.

**`visual-digest-rust#106` was filed against a recommendation.** Both
of its jobs belong to the classes `development#585` and `#586` already
own, so its body asks nothing per job and is a record. The
recommendation was not to file it; Mikal chose all four, so it is
filed, and what it buys is that the two jobs are visible against their
own repository rather than only in this one's tracker.

**What the two-repository trial taught, which the trial's own issues do
not say.** Filing `shakenfist/shakenfist#5356` tripped that
repository's `Propose issue fix with Claude Code` workflow, which ran,
failed, and left the `automated-fix-attempted` label behind. Neither
trial issue had a human reply eight days later, so the trial measured
that the wording files cleanly and provoked no objection; it did not
measure that the wording persuades.

**Found while writing the issues, and not previously claimed.**
`shakenfist`'s `code-formatting.yml:code-formatters` is read
differently by the two inventories that describe it:
`tools/fork-exposure.py:228` records it as `READS_PR_CODE`, reasoning
that the formatters come from a separate `shakenfist/actions`
checkout, while this plan's own verdicts record it as `RUNS_PR_CODE`.
Neither accounts for `code-formatting.yml:67`, which runs `uv pip
install -r pyproject.toml` against the branch's own manifest on the
shared host before the formatters run. The job's issue says so, and
the disagreement is filed under Future work. `instar`'s
`integration-core` has also gained a step since the verdicts were read,
running `tools/sweep-qemu-create.py` from the checkout, which deepens
its verdict rather than changing it.

**Verification.** `pre-commit run --all-files` exits 0 over eleven
hooks. `python3 -m unittest discover -s scripts/tests -t scripts
--buffer` reports 3620 tests, OK. The audit on this repository reports
`fork-guards` and `fork-inventory` as `pass`; `review-coverage`
continues to fail, at 47 of 313 files, 5 of which #605 adds.
Nothing here shows the two moved lanes passing on a real ephemeral
runner, which only #605's CI can. #651's recording commit changes
documentation and one verdict `reason` only, and `pre-commit run
--all-files` exits 0 over it; its merge commit is owed to the `Merged`
cell by whoever next touches this plan.

### Phase 7: the inventory template

Table row and research only -- not planned. What follows is what the
survey established while phase 4 was being planned, kept because it
is the expensive half of planning this phase and it is already done.

The phase extracts `templates/fork-exposure/` from
`shakenfist/shakenfist`'s `tools/fork-exposure.py`, which landed in
shakenfist/shakenfist#5311 alongside `tools/wave0-scan.sh` and
`MERGE-TEMPLATE.md`. Read it there, and cite the pull request rather
than a local path, which will not survive. An earlier draft
attributed it to shakenfist/shakenfist#5306; that pull request is
"state: make every state_targets value a collection of states" on
branch `state-targets-collections`, and is the withdrawn contributor
change that occasioned the work rather than the work.

**It does not start until there is a second adopter.** On 2026-12-18
`tools/fork-exposure.py` existed in one repository of the 23.
`tools/wave0-scan.sh` existed in three -- `shakenfist`,
`client-python-k3s` and `ryll` -- but neither of the other two calls
`fork_exposure()`, so they carry an earlier harness and are not
adopters of this script. Note n4 sets the bar for the neighbouring
`MERGE-TEMPLATE.md` at "two landed adopters, not one-and-a-draft",
and the same bar applies here.

It is an inventory rather than a guard audit. For every job a
`pull_request` event can reach it prints the runner class, whether a
guard makes the job skip, and what the job does with the checkout --
from a curated `EXPOSURE` table with a reason per entry, not from a
regular expression over `run:` steps, which is exactly the caveat
this plan's survey table records about itself. What it enforces is
the one thing that must not be silent: every self-hosted
fork-reachable job has to have an entry, so a pull request that adds
a job, or moves one onto a self-hosted runner, has none and is
reported -- the case a fork would create. `fork_exposure()` in
`tools/wave0-scan.sh:400` copies the base branch's
`tools/fork-exposure.py` over the pull request tree (`:414-415`) and
runs it with `python3 -I` (`:416`), so a fork cannot edit the entry
that describes its own job; `:96-97` dies if the base ref carries no
copy.

Three things a reader of this plan's earlier draft needs. It has
committed tests, `shakenfist/tests/test_fork_exposure.py` in the same
pull request, 31 of them, which cover the `pull_request_target` rule
for a head checkout (`:185`), a fork `repository:` without a `ref:`
(`:245`), a data-only fetch with an entry (`:260`), a checkout in a
`run:` step (`:273`), head materialised by other verbs (`:286`), a
`RUNS_PR_CODE` entry that disagrees with the job (`:301`) and a head
passed to a reusable workflow (`:314`). Phase 4 writes the one case
the file lacks. Second, the coupling check's own test
(`:410`) removes both of `COUPLED_BUILD_PATHS` at once and asserts a
single message, so "delete each glob in turn and confirm it goes red"
is still to be done rather than already done. Third, its
`SELF_HOSTED_LABELS` (`:155-171`) is not ryll's
(`tools/check-fork-guards.py:81-95`): against ryll's 13 it adds
`bound-debian-13`, `bound-s`, `persistent`, `s-cloud`, `s-cluster`,
`ubuntu-22-04` and `ubuntu-24-04`, and drops `bound-debian-13-docker`,
`bound-l`, `l` and `xl`, so as it stands it would read an `l`-sized
or bound ryll-style lane as GitHub-hosted and report nothing about
it. That has to be reconciled before the script is a template, and it
is open question 3.

**The coupling check travels with the template, and is not
re-derived per adopter.** `check_control_path_coupling()`
(`tools/fork-exposure.py:633`) fails when `wave0-scan.sh`'s
`BUILD_PATHS` (`:136-146`) stops carrying the globs the CodeQL
entry's reasoning depends on, which the script lists for itself as
`COUPLED_BUILD_PATHS` (`tools/fork-exposure.py:143`, read at `:677`).
Both lists sit within ten lines of each other's line numbers in
different files, which is what hid the wrong filename here until
phase 5's survey read them. Every adopter of
`templates/fork-exposure/` inherits that reasoning, so every adopter
needs the check; a template that ships the entry without the check
ships an argument whose premise nothing holds. Ship both or neither, and mutation-test the check glob by
glob rather than asserting it works. Note its limit in the template's
README: it proves the globs are still listed, not that the list is
complete, and nothing in it knows what a later extractor will add to
its root identifiers.

`check_label_drift()` is one-directional in both copies
(`ryll/tools/check-fork-guards.py:289-316` and
`tools/fork-exposure.py:606-630`): it fails when `actionlint.yaml`
names a label the script lacks, and says nothing when the script
carries one `actionlint` does not. That direction is the deliberate
one -- the silent failure is a job read as GitHub-hosted -- but both
copies also read the file with `yaml.safe_load`, which this
repository may not use, so a criterion here that wanted the same
assurance would need its own reader.

That shape is a better fit for the fleet than ryll's
`check-fork-guards.py`, because it works under either posture: the
table describes what a job does whether or not a guard stops it.
`templates/fork-exposure/` would carry it with its test and a README
naming its adopters, for `template-resync` to push. ryll keeps its
own checker as well, since per-job refusal is its stated posture and
the checker is what holds it.

**This phase has a neighbour, and it is filed.** `development#574`,
"Audit that a repository taking external contributions has a merge
process and a fork-safe lane", covers `MERGE-TEMPLATE.md` and the
fork-safe lane, written by the session that wrote `fork-exposure.py`
and naming this plan in its own text. An earlier draft of this
paragraph said the issue "defers to this plan"; it does not, quite.
Its body says both "this criterion owns process and lane: the merge
template, and the unattended lane" and "anything workflow-shaped is
the fork-guards criterion's", and a lane is workflow-shaped, so the
two sentences contradict each other. Amending the issue is the
operator's, and `PLAN-merge-process.md:342-357` says the same from
the other side.

**Settled on 2026-12-17 with that session: the lane is this plan's.**
This plan owns anything workflow-shaped -- whether a posture is
stated, whether the job inventory matches it, and the fork-safe lane
itself, template and all. `development#574` owns `MERGE-TEMPLATE.md`,
the human process, and one coupling assertion that its Step 7 names
the lane this plan's template ships, so that the document cannot send
a reviewer to read a verdict that does not exist. The seam that keeps
them from contradicting each other is the parse rather than the
policy: both take "is this job self-hosted, and can a fork's
`pull_request` reach it" from `scripts/audit/text/workflows.py`, so
two criteria may require different things of a job but cannot
disagree about which jobs exist. That is the same reasoning as phase
1's decision 1, and it is why the label-set reconciliation above is
this phase's problem rather than a tidiness exercise.

**The lane artefact is named as a path, because a criterion in
another plan has to assert it from the base branch alone.** That
session asked for this and offered to drop its Step 7 row if the only
honest assertion were behavioural. It is not, provided the lane is
shaped like `templates/mermaid-lint/mermaid-lint.yml`: a harness file
byte-identical to the template, asserted on bytes the way
`ReviewTrackingTemplates` asserts its three copies
(`scripts/audit/checks/review.py:360`), plus a per-repository hole at
a path the harness names, as that workflow names
`tools/mermaid-lint-exclude`. Both halves are paths, and neither
reads behaviour. The neighbouring plan has already fixed that path as
`templates/fork-safe-lane/` (`PLAN-merge-process.md:2249-2252`), so
whichever phase ships the harness no longer has a free choice of
name.

Byte-identity carries only half of phase 1's four-part safety test,
and no criterion may let a green check stand for the other half. A
matching harness carries (a) and (b) -- tool, entry point and
configuration from the base branch -- because those live in the
harness. It carries neither (c) nor (d): if the per-repository hole
is a script, that script can import the fork's code or install a
dependency the fork chose, and ryll's checker and
`visual-digest-rust`'s `tools/gitleaks-scan.sh` are both code. So
existence is assertable and safety is not. The lane phase asserts
existence; safety stays a person reading an inventory entry against
the rubric, and both criteria's spec pages say so, because the
failure to avoid is a passing check meaning "a file is there" read as
"the lane is trustworthy".

**When the lane phase is planned it pushes as much into the harness
as it can and makes the hole data-shaped wherever possible.** Every
part of the four-part test that lives in the harness is verified
once; every part that lives in an adopter's script is re-read by a
person, per adopter. An allow-list or a configuration file keeps (c)
and (d) in the template. Where a lane genuinely needs per-repository
code, its inventory entry says so and gets a human. This is recorded
while the phase is still a table row because it is the one thing the
neighbouring plan's Execution table depends on.

The worked example for phase 4's second rule belongs here too:
switching `shakenfist`'s `agent-context.yml` skillsaw lane to
`pull_request_target` would pass a step scan *honestly*, since under
that trigger the checkout really is `develop` and the script that
runs really is `develop`'s. Only the stale entry gives away that the
lane's description no longer matches the lane. A step scan is a
parse; the accounting is what catches what a parse cannot see. As of
2026-12-18 that lane is job `skillsaw` on `[self-hosted, static]`
(`agent-context.yml:67-69`) under `push`, `pull_request` and
`workflow_dispatch` (`:29-53`), and `fork-exposure.py:203` records it
as `RUNS_PR_CODE`; the switch is a thought experiment, not a change
anyone has made.

### Phase 8: push audit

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

* Every repository in the audit matrix with full scope that has a
  self-hosted job a fork's pull request can reach states, in its own CI
  documentation, how fork pull requests are handled there -- including
  its `fork-pr-contributor-approval` setting, which no workflow
  reveals.
* Each such repository's job inventory matches what it states: a
  repository claiming per-job refusal has a guard or an allowlist entry
  on every one, and a repository claiming approval-based safety has an
  `EXPOSURE`-style entry describing every one.
* A new self-hosted job added to a pull request lane, or an existing
  one moved onto a self-hosted runner, fails a check for having no
  entry rather than running in silence.
* If phase 2 unblocks (it waits on the operator's decision about an
  admin-scoped credential): `fork-pr-contributor-approval` is exported
  with the rest of each repository's settings and asserted to be
  `all_external_contributors`. If it does not, the reviewer-confirmed
  line in the specification is the stated fallback and this criterion
  does not hold the plan open. The point is that a relaxation of the
  setting two repositories call their security boundary is visible
  rather than silent.
* Each fork-reachable job that executes pull request code on a
  long-lived host is named, with its owning repository, in one of the
  two issues step 1g files against `shakenfist/development`; the
  per-repository issues naming the move to an ephemeral `vm` runner or
  the written reason it stays are opened by phase 5's guard sweep, and
  the moves themselves are the owning repositories' work.
  `shakenfist`'s `agent-context.yml` is the first. It is not the fleet's only instance, which `ci.md` and an
  earlier draft of this plan both claimed: `uncalibrated-sextant`'s
  `pre-commit:pre-commit` has the same shape on `static` and documents
  it as deliberate at `pre-commit.yml:107-128`, twelve repositories run
  CodeQL `autobuild` on `static`, and `shakenfist`'s own
  `functional-tests:sanity_checks` executes a `tox.ini` the pull request
  chose.
* The threat model is written down somewhere a contributor and a
  reviewer can both read -- `docs/ci.md` in each repository that has
  one, this repository's specification page otherwise -- including the
  part both ryll and shakenfist state plainly: the guard is not the
  boundary, fork workflow approval plus a reviewer reading `.github/`
  is, and approving CI on a fork is a privileged act.
* Nothing in this plan is swept across the fleet by hand from a
  session. A change that touches every repository goes through this
  repository's own script-driven process behind its canary, as the
  Renovate rollout did.
* `shakenfist/client-python-k3s` specifically: its `sanity_checks`,
  `supply-chain:agent-context`, `supply-chain:gitleaks` and
  `codeql-analysis:analyze` jobs each carry a guard, a treatment or a
  written reason, which is the gap that prompted this plan.
  `cluster_deploy`, which an earlier draft named here, is pinned to
  `merge_group` and `workflow_dispatch` (`functional-tests.yml:218-220`)
  and was never fork-reachable.

### Documentation index maintenance

`docs/plans/index.md` gains this plan's row on the master plans table.
Phase 3 adds `docs/audits/fork-guards.md` (the name is kept deliberately despite the plan's correction that the guard is not the subject: the plan file already carries it, and a criterion title is the issue-filing idempotency key, so a rename orphans open issues) to the criterion index in
`docs/audits/README.md`, which is one of its six files rather than a
separate step. An earlier draft said phase 2, which is the export
phase and ships no criterion.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

**The sweep asks for a runner judgement the inventory contract does not
define.** `docs/audits/fork-inventory.md` asks `reason` for what a job
does with the pull request's code, not for why it runs where it runs,
and four filed issues now ask repositories for the latter. Before any
criterion measures it, the specification either gains a field or says
in terms that a runner rationale is out of scope. The contract already
ignores keys beyond `exposure` and `reason`, so a repository can carry
one today without failing: the gap is a named field and a criterion,
not permission. Phases 6 and 7 could otherwise be built against the
narrower contract without meeting it.

**Verdict reasons are not checked against the fleet.** Nothing detects a
verdict whose cited path no longer exists, since `--check` reconciles job
sets and not reason citations, and nothing holds `remedy_in_place`
against which repositories now carry a `.github/fork-exposure.json`.
Both were found by hand in the phase 5 re-read. If partial re-reads
become routine, a per-verdict `read_at` key is the structured home for
the head a reason was read at, in place of prose inside `reason`; it
needs `VERDICT_KEYS`, the survey's tests and every reader to change.

**Issue bodies held for a later filing belong on the branch.** Four
screened bodies kept in a step's scratch directory were lost with it
and cost a second read of four repositories; scratch is cleared
without notice.

**Sweep and audit issues trip the issue-fix workflow.** Filing
`shakenfist/shakenfist#5356` ran that repository's `Propose issue fix
with Claude Code` workflow, which failed and left an
`automated-fix-attempted` label. A hand-filed multi-job survey issue is
not something it can fix. Either `templates/issue-fix/` skips issues
carrying the `consistency` or sweep labels, or the behaviour is
accepted in writing.

**What the ephemeral `vm` pool can reach is uncharacterised.** The
move of this repository's gate jobs rests on the machine being
destroyed after one job. Whether the pool shares a network segment, an
image credential or a registry token with the rest of the CI mesh has
not been measured, and `docs/ci.md` says so. Until it is, the move
buys the destruction of the machine and nothing more.

**Two inventories disagree about one job, and neither reads it
whole.** `shakenfist`'s `code-formatting.yml:code-formatters` is
recorded as `READS_PR_CODE` by `tools/fork-exposure.py:228`, on the
reasoning that the formatter scripts come from a separate
`shakenfist/actions` checkout, and as `RUNS_PR_CODE` by this plan's
`tools/fork-lane-verdicts.json`. Neither accounts for
`code-formatting.yml:67`, which runs `uv pip install -r pyproject.toml`
against the branch's own manifest on the shared static pool before any
formatter runs, so the branch chooses what is installed and which
build backend resolves it. The job's own issue in that repository says
so. What is left here is the general problem the inventory
specification already names: two records of the same jobs with nothing
holding them together, so a job can be described twice and
contradicted once, and no check notices.

**A fork guard inside a disjunction is over-credited**
(development#594). Both readers match the guard expression in a job's
`if:` rather than evaluating the condition around it, so
`inputs.force || <guard>` and, under `pull_request_target`,
`github.event_name != 'pull_request' || <guard>` count as guarded.
`tools/fork-exposure.py` evaluates the tree and disagrees. The
direction is the permissive one, so a job that can run a fork's code
on a self-hosted runner reads as guarded. Both readers need the same
change, or one shared implementation, which is why it is not folded
into this phase.

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

* A caller opting in to `allow_external: true` on `pr-auto-review.yml`
  silently invalidates the `automated_reviewer` verdicts in
  `tools/fork-lane-verdicts.json` and its exposure inventory entry.
  Neither `fork-lane-reconciliation` (job sets) nor
  the `ci-review-automation` criterion reads `with:` keys, so the survey or the
  audit should notice the input.
* The reference implementation's own test gaps, found by the phase 4
  survey and not filed, because they are in
  `shakenfist/shakenfist`'s tree rather than this one. Every
  `pull_request_target` test in `shakenfist/tests/test_fork_exposure.py`
  supplies an `EXPOSURE` entry, so a data-only lane under that trigger
  with *no* entry is untested; and
  `test_missing_wave0_build_paths_fails` removes both coupled globs at
  once and asserts a single message, so no test shows that dropping
  `**/requirements*.txt` alone goes red. Phase 4 writes the first case
  on this side of the seam; neither is fixed where it was found.

* `development#574`'s body contradicts itself about who owns the
  fork-safe lane -- it says both that the merge-process criterion owns
  "process and lane" and that "anything workflow-shaped is the
  fork-guards criterion's". The division was settled in this plan's
  favour on 2026-12-17, so the issue text is what is stale. Amending
  it is the operator's, since the issue is theirs and the neighbouring
  plan records the same thing from its own side.

* The `issue_comment` lanes rest on `pr-bot-trigger`'s outputs with
  nothing red behind them -- ryll's checker says so in its own scope
  note. A criterion that measures that gate is a sibling of this one
  and is deliberately out of scope here.
* `private-ci` holds the runner-label producer definitions that
  `SELF_HOSTED_LABELS` duplicates. Reading them rather than copying
  them is the right answer for both this check and ryll's
  `check_label_drift()`, and neither does it today. The phase 4
  survey found this cheaper than it looks: `private-ci` is already
  cloned by the audit, so a criterion here can read `CI_SIZES` in
  `conductor/provisioner.py` and `STATIC_LABELS` in
  `conductor/staticrunners.py` directly. What it cannot do is read
  them from an adopter's own CI, which is why a template still has to
  carry a copy and still needs a drift check.
* The CodeQL guard drift is filed, not carried: development issue
  #585. Six repositories (`divergulent`, `kerbside`,
  `kerbside-patches`, `sfui`, `shakenfist` and `visual-digest-rust`)
  still run `codeql-analysis.yml:analyze` unguarded on the static pool,
  against a template that already carries the guard at line 100. Only
  three run autobuild, and only `kerbside` and `visual-digest-rust` are
  exposed without a condition. The remedy is one `template-resync` pull
  request per repository, scheduled ahead of this plan rather than as
  part of it. That resync cannot be applied blind: the template carries
  an autobuild step at line 128, so copying it over `divergulent` would
  restore the exposure that repository deliberately removed, and over
  `kerbside-patches` would discard its `build-mode: none`. Both keep
  their local difference and take only the guard.
* The scanners recorded as guarded are filed, not carried: development
  issue #586. `andris`, `hunkydory`, `teneral`,
  `uncalibrated-sextant` and `sfui` each run an unguarded gitleaks lane
  that honours the branch's own configuration and allow comments, which
  `ryll:ci:gitleaks` does not; `uncalibrated-sextant:pre-commit:pre-commit`
  is a written acceptance that should itself be reviewed.
* The `kerbside-patches` output injection is filed, not carried:
  kerbside-patches issue #2208. `functional-tests.yml`'s
  `aggregate_results` writes concatenated artifact content into
  `GITHUB_OUTPUT` in the single-line form, and `test_installs`
  interpolates that output into a shell word on a bound runner. The
  survey's per-job model does not reach it -- `aggregate_results` has
  no checkout and the guard `test_installs` is owed does not close it,
  because the path runs for a pull request from this repository just as
  it does for a fork. It is a property of how two jobs pass data, which
  is why no verdict's remedy names it.
* Nothing notices when the snapshot goes stale. `--check-snapshot` is
  the only form that runs unattended and it compares two committed
  files, so a workflow added or a job renamed anywhere in the fleet
  invalidates the snapshot silently until somebody runs `--check`
  against a prepared checkout set by hand. The weekly consistency audit
  already clones every repository in the matrix, so the phase that owns
  steady state should consider running `--check` there and reporting
  the drift weekly.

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
