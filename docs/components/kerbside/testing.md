# Testing

How Kerbside is tested: running the suite locally, the CI lanes, the
Ryll-based harnesses, the oVirt console probe, the Tempest plugin, and
the load-test container images. Performance measurement that carries no
SPICE is not here: the transport bench in `tools/quic-bench/` is
documented with its results in
[performance/quic-transport-bench.md](/components/kerbside/performance/quic-transport-bench/).

## Running the test suite

```bash
tox -e py3      # unit tests
tox -e flake8   # style checks on changes since HEAD~
tox -e cover    # coverage report into cover/
tox -e bindep   # OS dependency check
```

`py3`, `flake8` and `cover` are the default `envlist`, so a bare `tox`
runs all three.

The `.vv` escaping is checked against a model of GKeyFile, the parser
virt-viewer reads it with, everywhere. One test also checks it against
GKeyFile itself, and skips unless the GLib introspection bindings
(PyGObject) are importable. They are not a test dependency and the CI
unit lane does not have them, so CI skips it. The `py3` tox environment
uses system site packages, so installing the distribution's `python3-gi`
is enough to run it locally.

Test locations:

- Unit tests, split by what they test:
  - `kerbside/tests/unit/kerbside/` — what an operator runs: the
    `kerbside` package, and the Ansible role, systemd units and example
    configuration it is deployed with.
  - `kerbside/tests/unit/tools/` — what only this repository runs: the
    scripts in `tools/`, the CI workflows, the lint and scanner
    configuration, the documentation checks and the demo stack.

  A test of the first kind never imports from the second. Helpers both
  need, such as `checkout.py`, sit in `kerbside/tests/unit/` itself.
  A test whose subject is product behaviour stays in `unit/kerbside/` even
  when it reads repository configuration to hold the two in step:
  `test_consoletoken.py` checks `.gitleaks.toml` against
  `consoletoken.generate_token()` and is a product test for that reason.
  `tox -e py3` runs both; `tox -e py3 -- tests.unit.tools` runs one (the
  argument is a regex matched against test ids, not a path).
- `tools/audit/test-audit-range.sh` — the script that decides which
  commits a push audit reads. It is a shell script copied from
  shakenfist/development with its subject, so `tox` does not run it:
  `sanity_checks` does, and it runs by hand with no arguments.
- Functional tests: `kerbside/tests/functional/`
- Tempest plugin: `tempest-plugin/kerbside_tempest_plugin/` (a separate
  releasable, driven via `tools/kolla-e2e/run-tempest-tests` and the
  `openstack_matrix` job in `.github/workflows/functional-tests.yml`)
  - `tests/api/test_spice_via_kerbside.py` — OpenStack lane only;
    requires a live cloud.
  - `tests/scenario/test_sextant_scenario.py` — direct-qemu lane; see
    [Sextant scenario test](#sextant-scenario-test-direct-qemu-lane).

## CI tiers

Develop is protected by a GitHub merge queue and the lanes are split
into two tiers.

- **The smoke tier** runs on every pull request push: unit tests and
  lint, the direct-qemu lane, and the Shaken Fist end-to-end lane.
  Between them these deploy the PR's own code and relay real SPICE
  traffic through the real proxy, so a PR still gets end-to-end
  signal in tens of minutes rather than hours.
- **The nightly tier** runs once a day against `develop`, and on
  `workflow_dispatch`: the oVirt and OpenStack cloud matrices, each
  of which builds an entire cloud from scratch. These are the
  expensive lanes, and their failure modes are dominated by
  upstream environment churn rather than by Kerbside regressions,
  so running them per PR bought little for what it cost. The Proxmox
  VE lane (`proxmox-functional.yml`) is in this tier too, but it also
  runs on pull requests that touch the Proxmox source, as an advisory
  check; see [the Proxmox lane](#the-proxmox-end-to-end-lane).

The trade is deliberate, and it has been made twice. The cloud lanes
first moved from pull requests to the merge queue. They then moved
out of the queue as well: in the month before, they ejected about one queue
entry in ten, never once for a Kerbside regression, and
`kerbside-patches` also dispatched the OpenStack lane on every push
to its develop, re-testing code its own merge queue had just
deployed with Kolla. That came to some 200 OpenStack runs a month
and about 80 oVirt runs, each holding a runner and a nested cloud on
sfcbr for most of an hour. A cloud-specific breakage now surfaces
the morning after it merges, as a `Nightly oVirt lane failing`,
`Nightly OpenStack lane failing` or `Nightly proxmox lane failing`
issue filed by the run, rather than on the PR or in the queue.
Nothing else exercises those sources end to end, so treat those
issues as release blockers (see "Releasing" in
[development.md](/components/kerbside/development/)), and dispatch the lane on a pull
request that changes a source driver.

Both tiers also skip entirely when a change touches only files no
lane exercises: the review-tracking state (`REVIEWS.md` and the
`.vscode` weaudit files) and `docs/`. Each gating
workflow carries a `check_paths` filter job whose output the heavy
jobs skip on — a filter job rather than trigger-level
`paths-ignore`, because a required check that never reports blocks
the merge forever while a skipped one satisfies it (see the
comments in `functional-tests.yml`). The filter list is duplicated
in the three `check_paths` jobs and in `codeql-analysis.yml`'s
trigger-level `paths-ignore` (safe there because CodeQL is not a
required check); keep the copies in sync. One difference is
deliberate: only `codeql-analysis.yml` skips
`.vscode/review-scope.toml`. The scope config decides which files are
reviewed at all, so a pull request narrowing it needs the same lint
and automated review as a code change, and both sit behind the
`check_paths` filter. CodeQL does not read the file, so it alone may
skip it. In the merge queue only
`functional-tests.yml` runs its filter, so a review-marks-only or
docs-only queue entry skips `sanity_checks` too — confirmed live
on the queue entry for PR 304. Three jobs are exempt from all of
this. The [credential scan](#the-credential-scan) is, because a
credential pasted into a code sample is still a credential;
`docs_checks` is, because the claims it checks live in the
documentation a path filter would call "no code"; and
`source_size_ratchet` is, because its verdict depends on
`tools/source-size-baseline` and `tools/source-size-exclude` as much
as on the source, so a pull request editing only the baseline is
exactly the one worth measuring. All three are seconds of python on a
static runner, which is what makes running them on every change cost
nothing worth saving.

| Workflow | Runs on | Tier |
|----------|---------|------|
| `functional-tests.yml` (`sanity_checks`) | pull_request, merge_group | smoke |
| `functional-tests.yml` (`credential_scan`) | pull_request, merge_group, never path-filtered | smoke |
| `functional-tests.yml` (`docs_checks`) | pull_request, merge_group, never path-filtered | smoke |
| `functional-tests.yml` (`source_size_ratchet`) | pull_request (same-repo only), merge_group, never path-filtered | smoke |
| `functional-tests.yml` (`ovirt_matrix`, `openstack_matrix`) | workflow_dispatch only: the conductor's nightly dispatch of `develop`, which selects both lanes, or one by hand | nightly |
| `proxmox-functional.yml` | workflow_dispatch (the conductor's nightly dispatch of `develop`, or one by hand), and pull_request path-filtered to the Proxmox path; see "The Proxmox end-to-end lane" below (advisory, never in the merge queue) | nightly |
| `direct-qemu-functional.yml` | pull_request, merge_group, workflow_dispatch (the conductor's nightly dispatch of `develop`, or one by hand) | smoke |
| `sf-e2e-functional.yml` | pull_request, merge_group, workflow_dispatch (the conductor's nightly dispatch of `develop`, or one by hand) | smoke |
| `rust.yml` | push and pull_request, path-filtered to `rust/**` and the proto | neither (advisory) |
| `demo-compose.yml` | push and pull_request, path-filtered to `demo/**`, `tools/demo/**`, the migrations, the proto, `pyproject.toml` and `docs/installation.md`, against the checkout; plus a nightly cron and `workflow_dispatch` against the *released* package, see "The compose demo lane's two modes" below | neither (advisory) |
| `mermaid-lint.yml` | pull_request, and push to `develop` and `main` (the template ships both branch names, and the one a repository does not have never matches), both path-filtered to `**.md`, the workflow itself and `tools/mermaid-lint-exclude`, excluding `REVIEWS.md`; workflow_dispatch | neither (advisory) |
| `dev-proxy-wheel.yml` | push to develop, path-filtered to the proxy binary's inputs; workflow_dispatch (dry-run by default) | neither |
| `codeql-analysis.yml` | push, pull_request, weekly | neither |
| `prune-reviews.yml` | push to develop | neither |
| `pin-indirect-dependencies.yml` | daily, and on PRs touching the pinning script | neither |
| `pypi-storage-check.yml` | weekly (Monday 06:00 UTC), workflow_dispatch | neither |

`rust.yml` is advisory rather than gating. Rust breakage still
blocks merges, because the proxy wheel is built by the direct-qemu
and sf-e2e lanes in the smoke tier; what never runs against the
merged tree is `clippy` and `cargo test`, which is an accepted gap.

The direct-qemu lane also runs nightly, because the merge queue
does not re-run it against the merged tree.

`mermaid-lint.yml` renders every tracked markdown file that
contains a mermaid fence and fails on any diagram that does not
parse. It exists because mermaid fails at render time rather than
at commit time: a syntax error commits cleanly, passes every other
linter here, and then shows an error box on GitHub and nothing at
all on the mkdocs sites. It lints the whole corpus rather than the
changed files, because a mermaid version bump can break a diagram
no diff touches. The checker itself is the shared
`shakenfist/actions/mermaid-lint` composite action, called at
`@main`, which holds the pinned mermaid-cli container and the
fence rules. The workflow is a byte-identical copy of the caller
stub in `templates/mermaid-lint/` in `shakenfist/development`, and
`tools/mermaid-lint.sh` is that template's wrapper, which runs the
same checker from a local `shakenfist/actions` clone for linting a
diagram by hand; sync both from there rather than editing either
in place. Rendering runs through puppeteer and needs a browser,
hence a container, hence a job on `debian-13-docker` — a label
that must also appear in `.github/actionlint.yaml` or actionlint
fails on the workflow.

It is advisory, and **must not be made a required status check**.
It is path-filtered to markdown, and a path-filtered workflow that
the ruleset requires never reports on a pull request that touches
no markdown, blocking that pull request forever — the same trap
the `check_paths` filter jobs exist to avoid, and the one
`tools/ci/check-required-checks.sh` catches after the fact. Adding
`merge_group:` to its triggers is no better: `paths` is not
supported on that event, so every merge would spin a virtual
machine to re-lint diagrams the pull request already linted. If
the lane ever needs to gate, the way to do it is to give a job
the gate already covers a docker-capable runner and add the
`shakenfist/actions/mermaid-lint@main` step there.

`demo-compose.yml` and `mermaid-lint.yml` are the two lanes that
need a container runtime, and they get one in different ways.
`demo-compose.yml` runs on `debian-13`, whose image does not have
one, so it installs Docker Engine itself via
`tools/demo/install-docker.sh` — from Docker's own apt repository,
which is what Docker's own install instructions assume and what the
lane has always used. Trixie would now serve too, packaging Engine
26.1.5 and Compose 2.26.1 as a `docker compose` plugin where bookworm
packaged neither, so the choice is convention rather than necessity.
The script is idempotent, so adding docker to the runner image — or
installing the distribution's packages into it — would make it a
no-op rather than a conflict. It also configures the daemon and
builds for the runner's proxy, which neither inherits on its own.

The demo lane installs the newest dev `kerbside-proxy` wheel
published from develop rather than building the proxy, except when
that wheel speaks a different gRPC contract from the checkout, as it
does for any change to `kerbside/rpc/kerbside.proto` until the change
merges and a new dev wheel is published. `tools/demo/pair-proxy.sh`
compares the published binary's `--contract-hash` with the checkout's
proto and, when they differ, builds the proxy from the checkout and
passes it to the image build as `KERBSIDE_PROXY`. That is a checkout
build's problem only; see below.

### The compose demo lane's two modes

`demo-compose.yml` runs the same lane two ways, and which one depends
on the event:

| Event | `KERBSIDE_SOURCE` | What it tests |
|-------|-------------------|---------------|
| `pull_request`, `push` | `/src` | the change: the image installs this checkout |
| `schedule` (04:10 UTC), `workflow_dispatch` | `kerbside` (dispatch default; `source: checkout` builds the checkout instead) | the demo as an evaluator runs it: this checkout's glue against the *released* package from PyPI |

The second mode is the one worth explaining. `demo/docker-compose.yml`
resolves `${KERBSIDE_SOURCE:-kerbside}`, so an evaluator who sets
nothing installs released kerbside from PyPI and pairs it with
whatever `entrypoint.sh`, `kerbside-demo-env`, `kerbside.ini` and
`sources.yaml` the tree they cloned carries. Every run of the lane
used to override that to `/src`, so nothing exercised the pairing, and
glue that reached for an unreleased CLI surface broke the documented
demo with no symptom in CI. It happened once: the entrypoint called
`kerbside db upgrade` before any release carried the `db` command.

**A red nightly here is a real defect, not a stale fixture.** It means
the demo that `docs/installation.md` documents is broken today for
anyone who clones develop and follows it. There are two honest fixes:
make the glue work against the current release, or release. Which one
is right depends on the change.

For the same reason this lane is deliberately *not* in the release
gate in [releasing.md](/components/kerbside/releasing/#before-you-tag). Releasing is one
of its two fixes, so gating a tag on it could deadlock: the glue needs
a release, and the release waits on the glue.

A released run does not call `tools/demo/pair-proxy.sh`. A released
kerbside pins the matching `kerbside-proxy` itself, so there is no
contract window to pair around, and a wheel built from the checkout
would be refused by the daemon's contract check anyway.
`tools/demo/lane-up.sh` refuses that combination outright rather than
building an image that cannot start.

Unlike the four heavy lanes, whose crons #792 retired in favour of the
Shaken Fist conductor's periodic tier, this nightly is a `schedule:`
in this repository: the tier's target list does not carry the demo
lane. Its own silence is covered by `nightly-watchdog.yml`, which is
what notices a cron GitHub has disabled for repository inactivity.

Both modes publish on moved host ports --
`KERBSIDE_DEMO_HOST_API_PORT=23002`,
`KERBSIDE_DEMO_HOST_SPICE_TLS_PORT=15901` and
`KERBSIDE_DEMO_HOST_SPICE_PLAIN_PORT=15900`, set in the job's `env`.
The defaults are what a developer gets locally and are covered there;
what nothing else covers is a moved port, where a host-side port used
in place of a container-side one stops working. Inside the container
the proxy still binds 5900/5901 and gunicorn 13002 whatever those say,
so the two numbers differ for the whole run and anything that confuses
them fails the lane. `kerbside/tests/unit/tools/test_demo_stack.py` asserts
the same wiring textually; this is what exercises it.

The demo's shell scripts are linted by `tox -e shellcheck` in
`sanity_checks`, not in the demo lane. The lane's path filter would
leave `tools/`, which holds most of the repository's shell, unchecked
while looking like CI shellcheck coverage. Adding a step inside
`sanity_checks` renames no gate job, so the ruleset is unaffected.

A new workflow whose only trigger is `workflow_dispatch` cannot be run
from the pull request that adds it: GitHub offers dispatch only for
workflows already on the default branch. The demo lane's runner probe
was first written that way, and needed a path-filtered `pull_request`
trigger to be run at all before merging.

Two behaviours only matter when driving CI by hand: on a
`workflow_dispatch` run of `functional-tests.yml` an unselected target
skips cleanly via a job-level `if:` (it does not report red), and
instance readiness in the `shakenfist/actions` provisioning playbook
gates on cloud-init completion, not just an open SSH port.

### Bound runners

Three jobs are bound to a runner of their own: `sf-e2e` in
`sf-e2e-functional.yml`, and `ovirt_matrix` and `openstack_matrix` in
`functional-tests.yml`. Each of them builds a nested instance larger
than the smallest capacity claim its runner pool can produce, so a
runner claimed for a smaller lane sharing that pool is not big enough
to hold it.

A bound job names `bound-<image>`, `bound-<size>` and a `bind-` token
unique to its run, attempt and matrix row, and **no plain `vm`, image
or size label**. That omission is the whole mechanism. GitHub gives a
job to any runner whose label set is a *superset* of the job's, so a
bound runner that also carried `vm`, `debian-13` and `l` could still
be taken by an unbound `[self-hosted, vm, debian-13, l]` job — and
three of those exist, in `direct-qemu-functional.yml`,
`proxmox-functional.yml` and `demo-compose.yml`. With the pool labels
dropped, no unbound job's labels are a subset of a bound runner's, so
nothing else can be scheduled onto it.

The `bind-` token is what the provisioner keys the capacity claim off.
It sizes the claim for that one job rather than for the largest job
pending in a shared pool, and it is unique per run and attempt, so a
re-run of failed jobs claims afresh instead of colliding with the dead
attempt's. A runner whose bound job never arrives — cancelled while
the runner was still booting, or superseded by `cancel-in-progress` —
is surplus for its own token and is reaped like any other idle runner.

Binding trades a scheduling delay for a hard dependency on the
provisioner, and that is the operational cost of it. A bound job whose
runner never appears does not fail — it sits in queue, because
`timeout-minutes` bounds execution once a runner picks the job up and
not the wait beforehand, so GitHub holds it pending for about 24 hours
and then cancels it. For the two nightly matrices that is a quiet
non-run. For `sf-e2e` it blocks merges, because `Can enqueue: sf-e2e`
is one of the required checks on the `develop` ruleset and a required
check that never reports blocks the pull request forever — the same
trap the `check_paths` filter jobs exist to avoid. The causes are a
provisioner that has not been deployed, a label spelled differently on
the two sides, a claim that could not be satisfied, or two bound jobs
rendering one token. Diagnose it in that order: check that the run's
`bind-` token appears as a registered runner label on the repository,
then the claim log in private-ci. The provisioning side must be
deployed before a new bound job merges, not after.

The nightly lanes reach this path from one more direction since their
crons were retired. Their staggered cron times used to keep them off
each other in the pool; what replaces that is private-ci's periodic
tier, which dispatches a test lane only when its ledger shows room for
that lane's claim in every dimension (`conductor/periodic.py`). So if
two nightlies run at once, or one never arrives, that admission is
where to look -- and the quiet non-run above is the shape the failure
takes, because a run cancelled after a day pending makes `failure()`
false and files nothing.

Two invariants hold the mechanism up, and both are invisible in a
workflow file: no job's label set may be a subset of a bound runner's,
and no two bound jobs may render the same token in one run — which,
because the token carries the matrix entry name rather than the job id,
means bound matrix entries must be named distinctly across bound jobs.
The job id is not available for this: GitHub job ids conventionally
carry underscores and the provisioner's token grammar admits only
lowercase letters, digits and hyphens, so `${{ github.job }}` yields a
token that is rejected and a job that never gets a runner.
`tools/ci/check-bound-runners.py` asserts both invariants, along with the
token grammar and the actionlint declarations, over every workflow in
the tree; it runs as a unit test, so `tox -epy3` and the `sanity_checks`
gate both enforce it. It compares labels the way GitHub schedules them
— without regard to case, and counting the `self-hosted`, `Linux` and
`X64` labels every self-hosted runner advertises whether or not it was
asked to — because a job naming only those is a subset of every bound
runner in the fleet.

The token grammar in that script is a copy of the provisioner's, in
private-ci's `conductor/binding.py`, and nothing detects drift between
the two: if the provisioner's grammar changes without this one
following, the checker passes tokens the provisioner now rejects and
the symptom is a job queued for a day. A change to either is a change
to both, in the same window.

Adding a bound job means declaring its `bound-` labels in
`.github/actionlint.yaml`, which actionlint requires of any
self-hosted label; the `bind-` token is a `${{ }}` expression, which
actionlint does not check. The provisioning side of the mechanism is
in `shakenfist/private-ci`, in `docs/capacity-claims.md` under
"Binding a job to its runner".

### Gate jobs and required checks

Branch protection cannot require "whatever ran"; it requires named
checks. Since a job that does not run reports nothing, and a
required check that never reports blocks every merge forever, each
tier ends in a small aggregate gate job whose only work is to
assert that everything it depends on succeeded or skipped:

| Check | Asserts |
|-------|---------|
| `Can see status` | nothing; it always succeeds, proving the workflow was evaluated at all |
| `Can enqueue` | the smoke-tier jobs in `functional-tests.yml`, including the credential scan and the source size ratchet, on non-merge_group events |
| `Can enqueue: direct-qemu` | the direct-qemu lane |
| `Can enqueue: sf-e2e` | the Shaken Fist end-to-end lane |
| `Can merge` | `sanity_checks`, the docs checks, the credential scan and the source size ratchet, on merge_group events only |

Those five names are the entire required-check list on the develop
ruleset. Because a skipped required check satisfies the rule, one
list serves both refs: on a pull request `Can merge` skips, and in
the merge queue the three `Can enqueue` checks skip.

The two smoke workflows cancel a whole run when a newer push
supersedes it, and their gates run under `!cancelled()` rather than
`always()`, so a superseded run's gate reports cancelled instead of
red. A gate skipped that way reports cancelled, not skipped, so it
still blocks a head whose run someone cancelled by hand.

The binding between a required check and the job that satisfies it
is the job's display name, matched as a string. **Renaming a gate
job without updating the ruleset blocks every merge in the
repository.** `sanity_checks` runs `tools/ci/check-required-checks.sh`
to catch that as a red smoke check rather than as an outage: it
asserts every required context in the exported ruleset
(`.github/exported-config/ruleset-*.json`, archived daily by
`export-repo-config.yml`) still matches a job name in
`.github/workflows/`.

### Why the gates are shaped this way

Each of these is a constraint the gate design rests on, and each has
a tempting simplification that breaks it.

- **The tiers share one workflow file.** A gate aggregates through
  `needs:`, which cannot reach a job in another workflow file, so the
  cloud lanes stay in `functional-tests.yml` behind an
  `if: github.event_name` condition rather than moving to a workflow
  of their own, and each other gating workflow carries its own
  `Can enqueue: ...` gate. The pattern, and the ruleset's merge-queue
  parameters, are copied from shakenfist/shakenfist rather than
  re-derived; change them across the fleet or not at all. One
  consequence of those parameters (`ALLGREEN`, up to five entries per
  merge, a five-minute wait): pull requests queued together, such as
  a stack of Renovate bumps, share one queue run. Renovate's automerge
  is off, so a person still puts each one in the queue.
- **A gate needs every job whose failure should block it, directly.**
  The jq treats `skipped` as satisfied, which path skips require, and
  a failed job's dependents report `skipped`. A `Can merge` that
  needed only jobs downstream of `sanity_checks` would go green on a
  tree that failed lint. The workflow comment above the gates says
  the same.
- **A lane job is never itself a required check.** If `check_paths`
  failed, GitHub would report the lane as skipped, which satisfies a
  required check, and a filter failure would silently green the smoke
  tier. The gate turns that failure into a red check instead.
- **The smoke workflows skip `check_paths` on
  `github.event_name != 'merge_group'`, not run it only on
  `== 'pull_request'`.** Nothing consumes its output in the queue, but
  a skipped need cascades: the narrower condition would skip the lane
  on `schedule` and `workflow_dispatch` too, and the nightlies would
  never run again.
- **The queue does not re-run the smoke lanes against the merged
  tree.** The cost is accepted: two pull requests that are each green
  can still conflict in the proxy-path coverage only those lanes
  have. Their nightlies bound that risk, so such a conflict surfaces
  within a day.
- **The gate's `[ $ALL_SUCCESS == true ]` leaves the variable
  unquoted**, byte-identical with the shakenfist/shakenfist template.
  It fails closed either way, so review has declined to change one
  copy on its own.
- **A fork-guarded job's verdict is missing from a fork's pull
  request, and the gates do not notice.** A guarded job is skipped
  on a fork's pull request, and the gates count a skipped need as
  satisfied, so such a pull request can enqueue without that
  verdict. Which jobs carry a guard on top of the approval gate is
  described under [Fork pull requests](#fork-pull-requests).

### Fork pull requests

**Every workflow run a fork's pull request starts waits for a
maintainer to approve it.** The repository's Actions
contributor-approval policy is `all_external_contributors`, not the
default that holds only first-time contributors, so one merged
pull request does not clear the gate for later ones. The policy
applies to each run, so approving one push does not approve the
next. A held run appears on the pull request with the conclusion
`action_required`, and none of its jobs has started.

Approving a run means choosing to execute the contributor's code on
this fleet's self-hosted runners. Most of the lanes here run code
from the checkout: `sanity_checks` runs the branch's `tox`, the
Rust lanes build the branch's crates, and the end-to-end lanes run
the branch's scripts on machines holding `/srv/github/id_ci`, the
key to every node in the CI mesh. Read the diff, including every
change under `.github/` and `tools/`, before approving. The
approval screen does not say which jobs will start or what each
one does with the checkout. That is recorded in
`.github/fork-exposure.json`, one entry per self-hosted job a
fork's pull request can reach, and `.github/fork-posture.json`
declares this posture for the consistency audit. A new job that a
pull request can reach needs an entry there.
[`MERGE-TEMPLATE.md`](https://github.com/shakenfist/kerbside/blob/develop/MERGE-TEMPLATE.md)
is the whole process for a fork's pull request: its Wave 0 runs
`tools/wave0-scan.sh` from `develop` over the branch, as data,
before anything is approved.

Four jobs also carry a fork guard
(`head.repo.full_name == github.repository`), so they skip on a
fork's pull request even after approval: `source_size_ratchet`,
`proxmox`, `mermaid-lint` and `indirect-dependencies`. A guard is
defence in depth rather than the boundary, because it lives in a
workflow file the pull request itself can edit; the approval gate
is the boundary. Whether the remaining lanes should carry guards
too, or the existing guards be dropped so a fork gets those
verdicts back, is tracked in
[kerbside#797](https://github.com/shakenfist/kerbside/issues/797).
Until that is settled, copy the neighbouring job in the same tier
and say in a comment which one you copied.

### Bypassing the queue

The develop ruleset has two bypass actors: the
`shakenfist-review-marks` GitHub App, which `prune-reviews.yml` pushes
as (GitHub refuses the built-in Actions app as a bypass actor), and the
organisation team "SF Can Skip Merge Queue". GitHub applies a bypass to
the whole ruleset, not to one rule, so a member of that team sees a
plain "Merge pull request" button that skips the queue with no warning.
That is kept deliberately: forcing a merge is what you need when CI
itself is broken. Use "Merge when ready" to go through the queue, and
see "Releasing" in [releasing.md](/components/kerbside/releasing/#before-you-tag) for why a
bypassed merge cannot be tagged.

A pull request created or pushed with a workflow token starts no
`pull_request` workflows, so it has no check runs and cannot enter the
queue. The nightly "Repository configuration changed" pull request from
`export-repo-config.yml` is one. Close and reopen it to attach the
checks. A `@shakenfist-bot please retest` comment does not help, because
a dispatched run never attaches to the pull request's checks.

### Documentation checks

`docs_checks` runs `tools/lint/check-backend-tls-claims.py`, which fails
when a sentence in `docs/use-cases/` or the Use Cases table in
`docs/index.md` claims the Kerbside-to-hypervisor leg is TLS'd or
certificate-pinned without naming the condition that makes it so.
Five consecutive phases of the use-case documentation work
overstated that leg and three were caught by review rather than by
writing, so the check exists to trip on the sixth.

**It is its own job, and that is the point.** `sanity_checks` is
gated on `check_paths`, whose filter excludes `docs/**`, so a
documentation-only pull request skips it entirely -- which is every
pull request this check exists to police. It lived there for one
review round before that was noticed. `docs_checks` is ungated for
the same class of reason `credential_scan` is.

It is a tripwire and not a proof, and its limit is worth stating
concretely rather than as a caveat. It works on blocks -- a bullet, a
paragraph or a table row -- and any conditional word anywhere in the
block satisfies it. So it catches a bald claim in a block of its own,
which is what the first of those five phases wrote, and it does not
catch a claim mixed into a block that names some *other* condition.
Measured against the real case: the version of
`docs/use-cases/shakenfist.md` that said Kerbside "pins the
certificate subject the node publishes" -- false when the node
publishes none -- passes this check, because the same bullet
correctly conditions the TLS escalation on `NEED_SECURED`.

That makes the conditional vocabulary load-bearing, because a word
in it that does not actually name a condition exempts every block it
appears in. Review found `configured` doing exactly that, on pages
that say "configured cloud" and "configured source" constantly, and
it was dropped along with `should` and `none`. Anything added back
needs a case in
`kerbside/tests/unit/tools/test_check_backend_tls_claims.py` that fails
without it. That file is the reason a regex edit here cannot quietly
neuter the check: it asserts the known-bad sentences still fail and
the current tree still passes. `tools/lint/mutate-backend-tls-claims.py`
is what proves that file -- it breaks the guard once per rule and
asserts the suite notices each one, so a vocabulary change is only
covered once a mutation for it fails without the test. Four of its
mutations exist because a run reported them uncaught.

**Its coverage is deliberately partial, and an audit that raises
that is answered rather than acted on.** Most of the `ASSERTS`
vocabulary, the `PIN` regex, table-row grouping and fenced-block
skipping have no mutation of their own; several are exercised
incidentally by the unit tests' fixture text. The rule above is
disclosed and unenforced on purpose, because the coupling between
the guard and the mutator is what makes drift loud:
`apply_mutation()` exits when its search string is not found
exactly once, so a rule edited without its mutation fails the next
run rather than passing quietly. A standing issue against a tool
working as designed is the only thing filing it would buy.

**It is a manual proof and no CI lane runs it**, which matters
because the point of the section above is that a claim of
enforcement should name where. Run it by hand whenever you change
the guard's vocabulary or its matching, and add a mutation for the
rule you changed. What CI enforces is the unit test; the mutation
tool is how you find out whether that test would have failed.

A green run means nobody wrote a careless sentence, not that the
prose is right. The conditions themselves are in
`rust/kerbside-proxy/src/backend.rs`: TLS happens when the hypervisor
rejects plaintext and a secure port is configured, the subject is
pinned when the source supplied one, and a private CA has to be
supplied or the handshake fails against the public web trust store.

### Merge queue concurrency

Every job in `functional-tests.yml` carries a `concurrency` group so a
superseded run is cancelled rather than left to finish. Keying that
group needs care, because `github.ref` means something different in the
merge queue: it is the per-attempt queue branch,
`gh-readonly-queue/develop/pr-NNN-SHA`, and GitHub mints a fresh SHA
each time it rebuilds the group — which it does on every push to
develop. Keying on it puts each rebuild in a group of its own, so
nothing ever matches and nothing is ever cancelled. The superseded runs
keep building whole clouds against sfcbr, starving the one group that
can still merge.

So on `merge_group` the group is keyed on the base branch instead, and
on every other event on `github.ref` as usual. Keying on the base
branch is only safe because the develop ruleset sets
`max_entries_to_build: 1`: the queue builds one entry at a time, so any
other in-flight `merge_group` run is by definition superseded and
GitHub has already abandoned its queue branch. **Raising
`max_entries_to_build` above 1 would make this wrong** — speculative
groups for different entries would then cancel each other — so that
setting and this concurrency key have to move together.

The two cloud lanes, which no longer run in the queue, key on the event
as well as the ref. That component was added while a nightly cron and a
dispatch were the two unattended runs of `develop`, and with the cron
retired it guards against one returning. What it does not separate is
the conductor's nightly dispatch from a pre-tag dispatch of `develop`:
those share an event as well as a ref, so one cancels the other, and a
cancelled lane files no tracking issue. These are the lanes
[Releasing](/components/kerbside/releasing/#before-you-tag) asks you to dispatch by hand, so
it is the overlap worth knowing about -- a hand dispatch while the
nightly is running replaces it rather than adding to it.

Closing that would mean not cancelling dispatches at all, as
`cancel-in-progress: ${{ github.event_name != 'workflow_dispatch' }}`,
which keeps superseding pull request pushes and merge group entries and
stops two unattended runs of `develop` racing. It is not done here
because cancellation on `merge_group` is load-bearing in its own right,
as the rest of this section describes, and the overlap it would fix
needs someone to dispatch a lane that is already running.

Only a run's first attempt takes the base-branch key. A re-run keeps
its original `merge_group` event, so with that key a "Re-run jobs" on
an old queue run (see [Releasing](/components/kerbside/releasing/#before-you-tag) for when a
release needs one) would cancel the live queue entry or be cancelled
by it. A re-run therefore keeps its own
queue branch's group.

**A shared group cancels by arrival order, not by run age**, and that
is a race the key alone cannot win. `cancel-in-progress` cancels
whichever run is already in the group, so the newest run has to reach
each gated job *last*. It usually does, and when it does not --
`Check paths` waits on runner pickup, so a stale run's upstream jobs
can be minutes slower -- the stale run arrives last and cancels the run
that can actually merge. That is how #634 left the queue with no test
having failed: the live run's `sanity_checks` was cancelled by a run
already superseded by a `prune-reviews.yml` bot commit, and `Can merge`
then failed in both. It is a race, so it recurred (#636).

So a superseded run is kept out of the group. (Like the concurrency key above, this assumes `max_entries_to_build: 1`: with speculative entries every base differs from the branch tip, so every run would be skipped and `Can merge` would go green having tested nothing. A test pins the setting.) The `queue_freshness`
job asks GitHub for the queue's base branch's tip (the event's
`base_ref`, the branch the group is keyed on) and compares it with the base sha in
this run's own event payload; the four gated jobs carry that verdict in
their `if:`, and a job skipped by its `if:` never reaches the group to
displace anything. Their heavy dependents skip with them, so the
starvation the group exists to prevent is prevented by the same
stroke.

The verdict is a point-in-time read taken before the gated jobs start. A
base that moves between the freshness job and the gated jobs still
produces a run in the group, so the window is narrower than the one
being fixed rather than absent. The run most likely to hit it is the
slow one whose freshness job also ran late, which is the one that read
the move.

Two things about that follow, and both are deliberate. The check fails
to "not superseded" on anything it cannot answer, which is what the
repository did before it existed: the run joins the group and takes its
chances, where a wrong "superseded" would skip the verdicts of a run
that can still merge. And "Can merge" goes green on the skips of a
superseded run, because every gate counts a skipped need as satisfied.
That is sound only because the verdict is exactly "develop has moved",
which is what makes GitHub rebuild the entry and abandon this branch --
the run reports mergeable for a queue branch nothing is waiting on. The
alternative, failing the gate on a superseded run, would eject the pull
request whenever the check was wrong, which is the symptom being fixed.
The two gate jobs do `needs` the freshness job, so that a *failure*
there, as opposed to a verdict, fails them rather than skipping them.

The second half of #636 is not fixed here: `prune-reviews.yml` pushes a
bot commit to develop about a minute after each merge, which rebuilds
whichever queue entry is in flight and costs a full merge-group rebuild
per merge. Whether those review marks have to land immediately is a
scheduling decision rather than a race.

The sibling smoke workflows (`direct-qemu-functional.yml`,
`sf-e2e-functional.yml`) key on the event as well, for the same reason
the cloud lanes do. It was added while both a nightly cron and a
periodic-tier dispatch ran them against `develop`, where a ref-only
key let the two cancel one another and a cancelled lane files no
tracking issue. Those crons are retired, so the event component now
guards against that pairing returning; what it does not separate is
two dispatches of `develop`, the conductor's and a pre-tag one by
hand, which share an event as well as a ref. They trigger on
`merge_group` but skip their heavy jobs there, so a piled-up run costs
seconds and no cloud capacity.

Fixing it here was not enough on its own, because sfcbr is shared. A
merge group in this repository has failed to place its oVirt instance
while two superseded `shakenfist/shakenfist` merge groups — the same
defect, in a neighbouring repository — held the capacity. The pattern is
now a fleet consistency audit,
[merge-group-cancellation](https://github.com/shakenfist/development/blob/main/audits/merge-group-cancellation.md),
which checks every repository whose workflows can run on `merge_group`,
and every reusable workflow that inherits such an event.

For the constraints the rest of the gate design rests on, see
[Why the gates are shaped this way](#why-the-gates-are-shaped-this-way).

### The credential scan

The `credential_scan` job runs `gitleaks` over every commit reachable
from `HEAD` — on a pull request that is the branch under test plus all
of develop — and fails the build on any finding. It is one of the
three jobs in either tier which are not gated on `check_paths`, and
the first of them: every lane that can skip a documentation-only
change does, but a credential pasted into a code sample is a
credential, and the review notes under `.vscode/` are
prose the rewriting pre-commit hooks deliberately leave alone so that
a content scanner can read them.

Run it the same way CI does:

```bash
tools/gitleaks-scan.sh                     # gitleaks on $PATH
tools/gitleaks-scan.sh --gitleaks /tmp/gitleaks
```

The script does two things, and the second matters more. It scans, and
before scanning it plants an SSH private key and a JWT in a scratch
directory and fails unless `gitleaks` reports both. A scan that finds
nothing is otherwise indistinguishable from a scan that *cannot* find
anything — a shallow clone, a broken rule, an allowlist that has grown
until it forgives everything. Those two shapes are the ones Kerbside
actually handles: private keys move through the CI lanes and the
deployment tooling, and the API authenticates callers with JWTs.

Two flags in the job are load bearing. `fetch-depth: 0`, because a
secret committed and then reverted is still in the history and still
needs rotating; the script refuses to run against a shallow clone
rather than report a clean history it never looked at. And
`--log-opts="HEAD"`, because the gitleaks default is to scan *every
ref*, which on a repository that publishes a site from a branch turns
seconds into minutes of duplicate findings misattributed to unrelated
merge commits.

`gitleaks` is downloaded with a pinned version and sha256 rather than
installed from apt, because the version has to be ours to choose:
`.gitleaks.toml` is written against 8.16's schema, in which per-rule
allowlists are a single `[rules.allowlist]` table rather than the
repeatable array later releases and the current upstream documentation
describe, so an archive that moves under us breaks the configuration.
The shared static pool granting no passwordless sudo is a second
reason. To move the pin, run `tools/gitleaks-scan.sh` against the new
version locally first and check that the positive control still
passes.

#### Accepting a finding

History cannot be rewritten to unpublish anything from a public
repository — the objects survive in every fork — so accepting a
finding is a claim that the credential has been revoked where it was
trusted, not that it has been tidied out of sight. Never suppress a
finding for a credential that still authorises something.

There are two mechanisms and they are not interchangeable:

- **Content that recurs** — a documentation placeholder, a test
  fixture, an upstream default — goes in an `[allowlist]` `regexes`
  entry in `.gitleaks.toml`, keyed on the text. Editing the paragraph
  around a placeholder produces a new finding in a new commit, so
  anything keyed on a commit would need replacing every time. Prefer a
  regex to a path: blinding a whole file also blinds a real credential
  added to it later.
- **A specific historical event** goes in `.gitleaksignore` as a
  `commit:path:rule-id:line` fingerprint, which forgives that one
  occurrence and nothing else — the same secret in a new commit fails
  the scan again. Comment each entry with what the credential was and
  what was done about it; an undocumented entry is indistinguishable
  from a mistake.

The history is clean as scanned: `.gitleaksignore` does not exist,
because no credential has ever had to be accepted, and the
`.gitleaks.toml` allowlist holds nothing but the invented secrets
`tools/ansible/role-test/harness.sh` plants to prove the ansible role leaks
none of them. Those are listed in full rather than one at a time,
because which of them `generic-api-key` reports turns on its entropy
threshold and gitleaks' stopword list rather than on anything visible
in the value — it caught two of the first nine, and not the two with the
highest entropy. `kerbside/tests/unit/tools/test_gitleaks_config.py` holds
the allowlist equal to the script's fixtures and fails on an entry
that no longer occurs anywhere in the tree, so adding a fixture is
caught by the unit suite rather than by this lane, and a stale entry
cannot sit there quietly blinding the scan.

The SPICE console token `kerbside/consoletoken.py` mints is the one
credential Kerbside invents, and it is shaped to be found: `kbt_`, 32
random base62 characters and a six-character base62 CRC32, the way
GitHub uses `ghp_` and Shaken Fist uses `sfk_`. The
`kerbside-console-token` rule in `.gitleaks.toml` matches the shape,
and the positive control plants one. The rule cannot check the
checksum, so it would fire on a documented example too; examples end
in `zzzzzz`, which exceeds every CRC32 and is allowlisted. The
checksum-aware half is `kerbside/tests/unit/kerbside/test_consoletoken.py`,
which fails if any tracked file holds a token that would pass the
checksum, and holds the rule and the generator to each other.

This is distinct from GitHub's own secret scanning, which detects
known third-party credential formats and needs GitHub Advanced
Security for custom patterns. The fleet audit behind this lane is
[secret-handling](https://github.com/shakenfist/development/blob/main/audits/secret-handling.md).

## The nightly watchdog

A nightly lane reports its own failures, and nothing reported its
silence. `nightly-watchdog.yml` (07:00 UTC, a `static` runner, minutes
of compute) is what closes that: `tools/nightly/check-nightly-staleness.py`
asks for the newest run of each lane against develop and, when there
is not one inside 48 hours, files the lane's own `Nightly <lane> lane
failing` issue with `--stale`. The title is deliberately identical to
the one a red run files, because a lane that has stopped and a lane
that is failing are one problem with that lane -- and because the
release gate in [releasing.md](/components/kerbside/releasing/#before-you-tag) greps for
those exact titles.

Two things about what the check counts as a run are load-bearing, and
both are pinned by `kerbside/tests/unit/tools/test_nightly_watchdog.py`:

* **The event is filtered, by `gh` and not in Python.** `--branch
  develop` alone is not enough for a workflow that also runs on push to
  develop, because a push run is a different mode of the same lane.
  Accepting it would make the watchdog permanently blind for exactly
  those lanes. Each event is asked for with its own `gh run list
  --event`, so push runs are not on the page at all: filtering one
  unfiltered page in Python instead left a window where a burst of
  pushes could hide the nightly behind the page limit and report a lane
  that is running.
* **A dispatch that was never served is not evidence.** A run that
  never gets a runner sits queued for about a day and is then
  cancelled, and a cancelled lane makes `failure()` false, so it files
  nothing either. So a run counts only when it reached `in_progress`,
  or reached `completed` with a conclusion that means its jobs ran --
  the status alone is not enough, because a cancelled run is
  `completed`, and reading only the status made a lane starved of
  runners look fresh from the day GitHub gave up on it onwards.
  `UNRUN_CONCLUSIONS` is a blocklist on purpose: an unrecognised
  conclusion counts as a run, which can only delay a report, where an
  allowlist could invent one -- and an invented `Nightly <lane> lane
  failing` issue blocks a release.

The same run closes what it can. Every one of these issues asks its
reader to close it when the lane is green again, and for as long as
only the filing half existed, nothing did: the OpenStack lane ran green
against develop for a month while [#713][i713] stayed open saying that
coverage had stopped, and since the release gate greps for the title,
the stale claim was holding a tag. The check reports a
`RECOVERED_LANES=` line -- a lane whose newest run of develop is both
inside the window and a success -- and `recovered_issue` runs
`tools/nightly/close-nightly-failure-issues.sh` over it, which closes each
lane's open issue with a comment naming the run that closed it.

Both halves of "recovered" are load-bearing. A green run from outside
the window says the lane used to work rather than that it is covering
develop now, so `RECOVERED_LANES=` is disjoint from `STALE_LANES=` by
construction. Only a wholly successful run counts, which is
conservative where one dispatch carries two lanes: a
`functional-tests.yml` run red for either leaves both issues open.
Nothing reopens an issue -- a lane that goes red again files a new one,
exactly as it does after a human closes one by hand.

[i713]: https://github.com/shakenfist/kerbside/issues/713

The workflow itself holds almost no shell.
`tools/nightly/run-nightly-staleness-check.sh` runs the check, maps its three
exit codes to the step outputs the filing and closing jobs key on, and
extracts the three machine-readable lines; it lives in `tools/` so that
the parsing between a verdict and the issues filed from it can be
tested, which a `run:` block cannot be. A report that stopped carrying
a `STALE_LANES=` or `RECOVERED_LANES=` line takes the broken-watchdog
path rather than reading as "nothing to do": for this workflow in
particular, a quiet default is the bug.

Its lane table is held against reality rather than maintained by hand,
in both directions: a workflow with a `nightly_failure_issue` job that
the table does not carry fails the unit tests, and so does a lane one
of those workflows files issues for that the table neither watches nor
records as deliberately unwatched. Two are deliberately unwatched --
`check-paths` and `sanity-checks`, which are fast jobs of
`functional-tests.yml`'s dispatch rather than nightlies of their own,
so a dead dispatch is one absence and filing all four would put four
issues on it. A new nightly lane is watched, or CI says so.

The irony is deliberate and so is its limit. The fix for a dispatcher
whose silence nothing notices is a cron whose silence nothing notices.
That is survivable only because **this workflow gates nothing** --
losing it loses the watchdog rather than hiding a broken lane behind a
green check. Do not make it a required check or a release gate; a unit
test asserts it is not in `tools/ci/check-required-checks.sh`. Its
`broken_monitor` job covers the other failure, a watchdog that runs and
crashes, which would otherwise be a silence indistinguishable from
"every lane is running".

That job files under a deliberately different title, `Nightly watchdog
broken`, through the filer's `--broken` mode rather than `--stale`. A
crashed run *happened*; no lane has stopped, and
`tools/nightly/check-nightly-staleness.py` exited with neither 0 nor 1, so it
reached no verdict and filed nothing about any lane. Reporting it as
staleness would claim a run had not happened, title the watchdog as one
of the lanes it watches, and send the reader off to re-dispatch a lane
to prove it green -- the wrong fault. The title also stays clear of the
`Nightly <lane> lane failing` pattern the release gate greps for, which
matters precisely because this workflow gates nothing.

The stale issue's triage advice depends on the lane, because the lanes
no longer share a dispatcher. `LANES` carries a `dispatch` per entry,
the check reports the cron-dispatched stale lanes on a
`STALE_CRON_LANES=` line (a subset of `STALE_LANES=`), and
`tools/nightly/file-stale-nightly-issues.sh` passes it through as
`--dispatch cron`. Without it a `Nightly demo-compose lane failing`
issue would tell its reader to check the conductor's target list, which
does not carry that lane. One lane's filing failing does not abandon
the rest: the loop collects failures and goes red at the end naming
them, because two lanes stale from one dead dispatch is the common case
and losing the second report is the failure mode the watchdog exists to
prevent.

## End-to-end CI coverage

The proxy is exercised end to end in CI: the direct-qemu functional
lane boots a real qemu/SPICE guest, drives it with the ryll headless
client through the proxy, and asserts the full Sextant scenario, plus
API-driven in-flight session termination and a non-gating
relay-latency loadtest. See
[proxy-architecture.md](/components/kerbside/proxy-architecture/) and
[ARCHITECTURE.md](https://github.com/shakenfist/kerbside/blob/develop/ARCHITECTURE.md).
The same proxy path can be exercised locally without MariaDB or the
daemon via the standalone mock harness — see
[direct-qemu-harness.md](/components/kerbside/direct-qemu-harness/).

What every lane driver does the same way lives in `tools/lib/e2e.py`:
reading the lane's `kerbside.env`, minting the API JWT, tailing a log
for a diagnostic dump, launching ryll and waiting for its control
socket, and running `smoke-client.py` against it. What makes a lane
that lane stays in its own driver — the verdict logic, the log oracles,
the PVE access-log parsing and the artifact redaction, which the
shared helpers take as a transform rather than knowing about. The
drivers are not importable packages, so they reach the module through
a path shim, as they reach the ryll client.

## Ryll

Ryll is the upstream Rust SPICE client at
[shakenfist/ryll](https://github.com/shakenfist/ryll). The latency
loadtest image installs a pinned Ryll release from PyPI, whose wheel
carries the binary, so the image needs no Rust toolchain and a run
names the client version it measured. Move the pin in
`loadtests/latency/Dockerfile` to adopt a newer release. A Python
orchestrator at `loadtests/latency/orchestrator.py` drives Ryll's
control socket and writes a CSV of latency samples.

The metric measured is keypress-to-screen latency: the time between
the orchestrator sending a `send_key down` and the first
`surface_drawn` event that follows it, paired FIFO. The orchestrator
hard-fails if the client does not advertise and accept a
`surface_drawn` subscription (control socket v1.1 or newer), rather
than silently falling back to a different metric under the same column
name. The CSV is one float per line, seconds, no header.

### Shaped-link latency rig

`tools/shaped-link/` measures the same keypress-to-draw latency on a
deliberately slow link, for performance work rather than CI. It runs
qemu, the proxy (started with `tools/direct-qemu/`'s scripts) and Ryll
in unprivileged network namespaces with `tc netem` shaping between
client and proxy, across a matrix of link profiles, guest activity
levels and proxy settings, and `summarise.py` renders the results as
a table.

Its metric differs from the loadtest's. With screen activity running,
the first draw after a key press is almost always an activity frame,
so `keydraw-latency.py` pairs each press with the first draw that
touches the guest's key box instead. That needs a `rect` field on
`surface_drawn` which the control socket protocol does not have yet;
`build-ryll.sh` patches it in, and builds ryll at a fixed commit
(`RYLL_REF`, default 0d140b3) because the patch no longer applies to ryll
develop. What the rig has measured, and how to rerun it, is in
[performance/proxy-backpressure.md](/components/kerbside/performance/proxy-backpressure/),
[performance/streaming-rebaseline.md](/components/kerbside/performance/streaming-rebaseline/)
and [performance/ack-window.md](/components/kerbside/performance/ack-window/). The header
of `run-matrix.sh` documents every variable.

Beyond latency, the rig can measure the
[transcoding display channel](/components/kerbside/proxy-architecture/#transcoding-the-display-channel-experimental)
against the relay:

- **Proxy flags per config.** A `CONFIGS` entry takes two optional
  fields after its socket settings, `name:lowat:rcvbuf:flags:displays`.
  `flags` are extra proxy flags separated by commas, each `--flag` or
  `--flag=value`; `displays` limits the config to the named `DISPLAYS`
  entries. For example, with `DISPLAYS` naming `off` and `all`
  displays, `tx:0:0:--transcode-display:off` runs the transcoder only
  with streaming off, since it never streams whatever qemu allows. The
  proxy must be built with
  `make -C rust/kerbside-proxy release FEATURES=transcode`.
- **CPU and memory.** Every case samples the proxy's and qemu's CPU
  time and RSS from `/proc` into `proc.txt`, every 0.5 s. `summarise.py`
  reports cores used over the key presses, mean and peak RSS, and a
  transcoded channel's pixmap cache peak from the proxy's log.
- **Repeats that took no samples.** Each is recorded as a marker file in
  its own directory, and `summarise.py` counts them in the Repeats
  column as `good (died, failed, probe)`. `qemu-died` or `andris-died`
  is a server exit; `setup-failed` is the rig, which includes ryll
  having been built without the `rect` patch, since that invalidates
  every repeat in the run; `probe-unanswered` means the probe key press
  drew nothing inside `--timeout`, which on a slow link is usually a
  measurement of the link rather than a fault. The last has a count of
  its own because it cannot be pooled with the good repeats and must
  not be read as a broken rig; `keydraw-latency.py` exits 3 for the rig
  fault and 4 for the unanswered probe so that `run-matrix.sh` can tell
  them apart.
- **Image quality.** `QUALITY=1` adds screenshots, taken through
  Ryll's control socket `screenshot` verb, which returns a lossless PNG
  of what the client holds. Once every latency sample is taken,
  `capture-quality.py` saves `mid.png` while the guest's activity still
  runs, then presses F12. The keydraw guest (`kd.frames`, rebuilt with
  `build-guest.sh`) then draws its final activity frame and stops. Frame
  n is a function of n alone, so that picture is the same in every run.
  After `QUALITY_SETTLE_MIN` seconds (default 2, longer than the
  transcoder's 500 ms lossless delay) it waits for two identical
  screenshots a second apart, with nothing unacknowledged on the
  proxy's client sockets, and saves the last as `frozen.png`. An
  activity that froze on its own before the last key press
  (`QUALITY_FREEZE_FRAME`, default 36000 frames) marks the case
  `froze-early`, and its latency samples are dropped.
- **Scoring.** `quality.sh cases --reference REF.png WORKDIR` scores
  every case's screenshots with `quality.py` and writes `quality.json`
  beside them; `summarise.py` then adds a quality table. The reference
  is the `frozen.png` of an unshaped (`PROFILES=0:0`), relayed case
  with streaming off, where spice-server sends only lossless draws.
  Take it twice and check with `cmp` that the two are byte-identical
  before believing any comparison. `mid.png` is compared over the static
  background only, which should match exactly; `frozen.png` over the
  whole frame, by SSIM and PSNR. The guest's key box is left out,
  because its colour depends on how many presses arrived.
- **The venv.** `quality.py` needs numpy and Pillow, which nothing else
  in Kerbside does, so `quality.sh` keeps them in a venv of their own at
  `QUALITY_VENV` (default
  `${XDG_CACHE_HOME:-$HOME/.cache}/kerbside/shaped-link-venv`),
  made on first use and safe to delete. Because the script executes that
  venv's python, it refuses one whose directory or interpreter this user
  does not own, and creates a new one mode 700 and only under a parent
  directory no other local user can write -- so a `QUALITY_VENV` set by
  hand needs to be a path you own. `quality.sh test` runs
  `test_quality.py`.

The rig can also put a SPICE server other than qemu's own in front of
the guest, and change the guest's display device:

- **A SPICE helper on qemu's D-Bus display.** A `DISPLAYS` entry
  whose streaming field is `helper` runs qemu with
  `-display dbus,p2p=on` and no `-spice`, and puts
  [andris](https://github.com/shakenfist/andris) in front of it with
  its qemu platform (`--platform qemu --qmp <socket>`). andris listens
  on the port and ticket spice-server would have used, so the mock
  control plane and the proxy see an ordinary SPICE server. With
  `RYLL_BIN` and the rest set as for any run:

  ```sh
  tools/shaped-link/build-andris.sh /tmp/sl   # andris at ANDRIS_REF, in Docker
  Q=qemu-system-x86_64 G=/tmp/sl/guest
  ANDRIS_BIN=/tmp/sl/andris/target/release/andris \
      DISPLAYS="off:$Q:off:$G helper:$Q:helper:$G" CONFIGS=relay:0:0 \
      tools/shaped-link/run-matrix.sh
  ```

  `build-andris.sh` builds from a sibling `../andris` checkout when
  there is one (`ANDRIS_SRC` overrides it), at a pinned commit
  (`ANDRIS_REF`), with `make release FEATURES=qemu` in andris's own
  Docker image. `ANDRIS_ARGS` passes extra andris flags. A helper case
  adds andris's CPU time and RSS to `proc.txt` as a line of its own,
  so `summarise.py` reports qemu and andris separately. It also writes
  `andris.log`, and an `andris-died` marker if andris exited mid-case,
  which counts like `qemu-died`. On the backend leg, the `ss` columns
  that name qemu then describe andris's socket.
- **std-vga.** `GUEST_VGA=std` gives every display in the run qemu's
  std-vga in place of virtio-vga. The guest drives it with bochs-drm,
  which `build-guest.sh` includes. std-vga has no `DIRTYFB`, so qemu
  finds what changed by polling its dirty bitmap every 30 ms.

## Testing the SPICE console of an oVirt VM

`tools/ovirt-e2e/test-ovirt-console.py` is Kerbside's oVirt SPICE console probe.
It connects to the oVirt engine API, finds the booted test VM (by
default any VM named `smoke-test-*`), checks that SPICE display is
configured, and performs a SPICE protocol handshake against the
console port. This is the Kerbside-specific check and lives here
because we iterate on it alongside the proxy.

```bash
python tools/ovirt-e2e/test-ovirt-console.py \
    --url https://ovirt-engine.example/ovirt-engine/api \
    --password secret \
    --ca-file /path/to/ca.pem
```

The generic plumbing it builds on lives in the
[shakenfist/actions](https://github.com/shakenfist/actions) repo,
which CI checks out alongside this one:

- `tools/start-test-target.py` — generic oVirt smoke test: sets up a
  datacenter, cluster, hypervisor host, and local storage domain,
  uploads a disk image, and boots a VM (`smoke-test-*`, SPICE display
  by default) to prove the deployment works. `test-ovirt-console.py`
  then probes the VM it creates.
- `tools/ovirt-install-base.sh` — base package installation (EPEL,
  utilities)
- `tools/ovirt-patch-ovn.sh` — patches oVirt 4.5 OVN Ansible role
  bug (#949)
- `tools/ovirt-prepare-host.sh` — engine health check, SSH setup, KVM
  verification
- `tools/ovirt-gather-artifacts.sh` — collects RPM lists and logs for
  CI artifacts

The lane's own `tools/ovirt-e2e/gather-diagnostics.sh` runs on the runner
and drives that last script. It exists because the script is delivered to
the guest several steps into the job, so a run which failed during
provisioning had nothing to run, exited 127, and — under `bash -e` —
uploaded no artifacts at all. When the guest-side bundle is unavailable
the wrapper collects a fallback set over ssh instead: cloud-init state
and logs, the sshd journal, the interpreter and OS versions, disk and
memory. It always leaves a bundle behind, with a `gather.log` recording
every command and its exit code, and it exits zero by design — the runs
where it matters are the ones that have already failed.

## The direct-qemu lane

The direct-qemu lane publishes a `Can enqueue: direct-qemu` gate job,
which is a required status check; see
[Gate jobs and required checks](#gate-jobs-and-required-checks).

### How the lane is put together

The lane runs qemu, Kerbside and ryll as plain processes on the runner
rather than in containers: the self-hosted runner is itself a
throwaway VM, which is already the isolation boundary, and passing
`/dev/kvm` into a container would add privileged-container setup
without adding isolation. The Uncalibrated Sextant guest is committed
as `tests/fixtures/uncalibrated-sextant.qcow2` (it is well under a
megabyte, so plain git rather than LFS), which keeps the lane hermetic
and makes a change of guest visible in a pull request's diff;
`tools/direct-qemu/rebuild-sextant-qcow2.sh` refreshes it. TLS
material is minted fresh by `generate-tls.sh` on every run, so no key
is committed and no certificate can expire under the lane.

Sextant is a bare UEFI application, which constrains the qemu
command line in `start-qemu.sh`. It needs `-vga qxl`, without which
spice-server offers no display channel; its disk must be on the q35
machine's default AHCI controller, since a bare UEFI application has
no virtio block driver, which in turn rules out `-nodefaults`; and
the lane prefers the 4M OVMF build, the one Sextant's own release
check boots.

Ryll is built from its default branch on every run, so the lane's
clients check only the control socket's major protocol version: a
check on the exact minor version failed every run the day ryll's
protocol moved from 1.0 to 1.1. There is one client to change when the
protocol moves: `tempest-plugin/kerbside_tempest_plugin/ryll_client.py`,
which the scripts under `tools/` and `loadtests/` reach through
`tools/lib/ryll_client.py`. The rigs that drive the socket from more
than one thread -- the latency orchestrator and the shaped-link keydraw
probe -- keep their own locking and share the framing rather than the
client object, which holds one unsynchronised receive buffer.
The [Sextant scenario
test](#sextant-scenario-test-direct-qemu-lane) provisions nothing
itself: the lane boots the guest and starts Kerbside and ryll, and the
test only reads the control socket and serial log paths it is given,
so a lane on another platform can run the same test by providing the
same two things.

### The proxy wheel is installed the way a deployment installs it

The direct-qemu Rust leg builds and installs the `kerbside-proxy`
wheel into the kerbside venv (`install-proxy-wheel.sh` →
`build-proxy-wheel.sh --native`), so `find_proxy_bin()` resolves it via
`shutil.which` on `PATH` — the real install path, which is what gives
this lane its coverage value. `start-kerbside.sh` pre-checks the proxy
binary through `find_proxy_bin()` for the same reason.

### One ticket mint per session

`db.session_ticket()` holds `SELECT ... FOR UPDATE` on the session's
token row while it mints, so that the channels of one session mint a
backend ticket once between them. SQLite ignores `FOR UPDATE`, so the
unit tests cannot show it. Straight after the lane's MariaDB is set
up, `run-ticket-lock-test.sh` runs
`kerbside/tests/functional/test_session_ticket_lock.py` against it:
eight threads, released together by a barrier, call
`session_ticket()` for one session with a mint that takes a second,
and exactly one mint must serve all eight, both for an empty row and
for a stored ticket inside the reuse margin. The test drops and
recreates its own database, `kerbside_locktest`, and builds the schema
with the migrations, so the daemon's `kerbside` database is untouched.
It is skipped unless `KERBSIDE_TEST_SQL_URL` is set, and runs locally
against any MariaDB the URL's user may create that database on:

```bash
KERBSIDE_TEST_SQL_URL=mysql://kerbside:kerbside@127.0.0.1/kerbside_locktest \
    python -m unittest -v kerbside.tests.functional.test_session_ticket_lock \
    kerbside.tests.functional.test_column_widths
```

### Values fit their columns

SQLite ignores a `VARCHAR`'s length, so a value too long for its
column passes every unit test and then fails on MariaDB with "Data
too long", or is silently cut short without strict mode. The same
script runs `kerbside/tests/functional/test_column_widths.py`, in the
same database and the same way, which stores a console under the
longest uuid the Proxmox VE driver produces (a nine digit vmid and an
SMBIOS UUID, 46 characters), with a console token and an audit event
for it, and a source with a 100 character username, and reads each
back unchanged. `kerbside/tests/functional/sql_database.py` holds the
setup both modules share.

### Live termination

`verify-terminate-live.sh` (Rust leg only) runs on an isolated lane:
it POSTs the REST terminate endpoint and asserts the in-flight
connection drops, via the proxy log line `session terminated by
control plane`. This exercises the DB→`ProxyControl` bridge end to
end rather than the mock.

### SPICE password rotation

`verify-ticket-rotation.sh` runs on an isolated lane too. A source
that mints a SPICE password per session replaces the password qemu
holds each time it mints, and lets it expire, so the lane checks what
that does to a client already connected through the proxy. Over the
QMP socket `lane-up.sh` gives its qemu (`start-qemu.sh --qmp-socket`,
mode 0600, driven by `qmp-client.py`) it calls `set_password` with a
new password and no `connected` argument, as oVirt and Proxmox do, and
then `expire_password` with `now`. After each, and a ten-second
settle, the first session must still be up: its ryll still running,
its control socket still reporting a surface and a screenshot, and
qemu's `query-spice` listing exactly the channels it listed before,
down to each connection's client port. "Before" is the set once it has
stopped changing, which `qmp-client.py spice-channels --settle-for`
waits for: a client opens its channels one at a time, and ryll's webdav
and inputs arrive after its display can draw, so a baseline taken when
the session first works is a prefix of it and the late arrivals read as
a channel having changed. The comparison stays an equality rather than
a subset, because noticing a channel qemu dropped is the property under
test. A fresh session through the proxy, which the lane's static source
still gives the original ticket, must be refused: the proxy logs `hypervisor connection
failed` with `PermissionDenied` for its backend leg. Last, as a
positive control, a ryll connected straight to qemu with the new
password must get a display once the expiry is lifted. That runs last
because spice-server drops its current client when a new one links.
The new password lives only in an owner-only file in the lane's
working directory; it is never on a command line or in a log.

### Backend host subject checks

`run-host-subject-checks.sh` runs on the Rust leg after the main lane is
torn down, since it reuses the same ports. It drives the standalone
harness `verify-rust-proxy.sh` with `BACKEND_TLS=1`: qemu gets a SPICE TLS
listener with a server certificate minted by `generate-tls.sh` (subject
`C=US,O=Kerbside CI,CN=qemu-hv`, with no subjectAltName, as real SPICE
certificates usually have none) and `tls-channel=default`, which is QEMU's
spelling for TLS required on every channel. The plaintext port therefore
answers `need_secured`, and the proxy reaches the TLS port through its
real retry path. Two modes each run in their own working directory, with
ryll headless as the client:

- `match`: the mock control plane pins the correct `host_subject`. The
  session must be authorized and relay bytes in both directions, and the
  mock's audit log must hold no `Hypervisor connection failed` event. This
  mode is also the gate on the firewall allowlist (`assert-firewall`; see
  the [direct-qemu harness](/components/kerbside/direct-qemu-harness/)).
- `mismatch`: the mock pins `CN=not-the-hypervisor`. The session must be
  authorized, since authorization comes before the backend connect, but
  relay nothing; the mock's audit log must hold a `Hypervisor connection
  failed` event whose reason is `pinned host_subject: certificate subject
  does not match`, and the proxy's log its `pinned host_subject` refusal
  line as a second signal.

The rules being tested are described in
[Backend host subject pinning](/components/kerbside/proxy-architecture/#backend-host-subject-pinning).

### Tunnelled backend connections

`run-tunnel-checks.sh` runs on the Rust leg after the host-subject
checks. A `Target` with a `tunnel` makes the proxy reach qemu's TLS port
only through an HTTP CONNECT proxy, so the lane runs
`connect-proxy.py`, which stands in for Proxmox's `spiceproxy`: it
accepts a CONNECT only when the request line and the `Host:` header both
name the expected connect host and port, relays it to qemu's TLS
listener, answers anything else `401`, and writes counts of tunnels
opened and requests refused to a status file. The mock hands out a
`hypervisor_ip` of `192.0.2.1` (TEST-NET-1, which nothing answers), so a
session that comes up can only have come through the tunnel. Three
modes each run in their own working directory:

- `match`: the correct `host_subject`. The client gets a session, and the
  CONNECT proxy opened at least one tunnel per relayed channel and
  refused none.
- `no-subject`: no `host_subject`. The session fails, the mock's audit
  log holds a `Hypervisor connection failed` event naming
  `host_subject`, and the CONNECT proxy was never asked for anything.
  This proves a tunnel without a pin is refused and that the refusal is
  audited.
- `mismatch`: a wrong `host_subject`. The session fails at the TLS
  handshake through the tunnel.

The connect host is a random sentinel per mode, kept in an owner-only
file so it is never on a command line. Afterwards every collected
artifact is searched for each mode's sentinel, along with a copy of the
script's own output, which is what the public step log shows. A file
holding one is removed and the run fails, because the connect host is a
credential that must not reach a log.

### The latency loadtest

Both legs run `run-loadtest.sh` (non-gating, `continue-on-error`). It
drives `loadtests/latency/orchestrator.py` to sample keypress-to-screen
latency — real `send_key` events timed against the `surface_drawn`
they produce — through the leg's proxy, and records p50/p95 as an
artifact; the Python-versus-Rust comparison is read off the two legs.

It boots the purpose-built `tests/fixtures/uefi-latency-guest.qcow2`,
which repaints on every keypress, rather than the Sextant scenario
fixture, which leaves its Awaiting screen on the first key and freezes
at the bootloader prompt. Like `verify-terminate-live.sh` it brings up
its own isolated lane (separate WORKDIR, `QCOW2` overridden) and tears
it down before the shared scenario lane starts.

This is distinct from the local mock harness
([direct-qemu-harness.md](/components/kerbside/direct-qemu-harness/)), which needs no
daemon and no database.

## The Shaken Fist end-to-end lane (`sf-e2e`)

`.github/workflows/sf-e2e-functional.yml` is the only lane that
exercises the `type: shakenfist` console source against a real
cluster. It stands up a single-node Shaken Fist with
`shakenfist/actions/build-smoke-cluster`, whose deploy also deploys a
co-located Kerbside with a `type: shakenfist` source: the deploy
profile `tools/sf-e2e/deploy-profile.yml.j2` installs this pull
request's `ansible/` collection and hands its `kerbside` role this
pull request's Kerbside and proxy wheels. The cluster is deployed
twice, and the second deploy must restart no `sf-*` or `kerbside-*`
unit. The lane then drives an
SF-minted token through offline verification, exchange, and a
proxied SPICE session against the Sextant guest booted inside the SF
instance — followed by an adversarial matrix covering replay,
expiry, wrong audience, unknown kid, and cross-namespace mint.

The lane also asks systemd what it applied.
`tools/sf-e2e/check-unit-sandbox.py` compares the sandbox directives in each
deployed unit (`systemctl cat`, drop-ins included) with the properties systemd
reports for it (`systemctl show`), and fails the lane on a directive
systemd dropped — a misspelling, or one newer than the host's systemd,
either of which systemd ignores with a journal warning while starting
the unit anyway. `kerbside/tests/unit/kerbside/test_systemd_units.py` can only
see the unit text, so without this the confinement
[deployment/manual.md](/components/kerbside/deployment/manual/) promises could go missing
with every test still passing. It prints
`systemd-analyze security` for both units into the step log as well,
which is a number to read rather than an assertion, since it moves with
the host's systemd version.

Driver scripts live in `tools/sf-e2e/` (see
`tools/sf-e2e/README.md`). It is a smoke-tier PR gate, and also runs
nightly and on dispatch. One thing runs it against develop: the
Shaken Fist conductor's periodic tier, which dispatches it there. The
tier dispatches all four nightly lanes, and each one's failure-issue
job fires on a dispatch of develop -- and still on a cron, which none
of the four carries any more -- so the four guards are deliberately
identical; a unit test holds them so.

Which lanes the tier dispatches is decided in private-ci, by the
target list in its `conductor/periodic.py`, and nothing here detects
drift between the two. This is the one coupling in this file worth
being careful about, because these four lanes have no cron to fall
back on: a lane dropped from that target list, or a conductor that
stops dispatching, leaves the lane running against develop on nothing
at all. A change to either side is a change to both, and a cron was
retired here only once a dispatch of that workflow had been seen to
arrive.

What now notices that is `nightly-watchdog.yml`; see "The nightly
watchdog" below.

A failing run against develop files or updates the "Nightly sf-e2e
lane failing" tracking issue, because nothing else runs the lane
against develop itself and a red entry in the Actions tab alerts
nobody. A dispatch on any other ref is the interactive
debugging case: it says nothing about develop's coverage and files
nothing, and nor does a pull request, whose red is already visible
there.

The lane became a pull request gate on 2026-08-08, after four
consecutive green nightlies (16 to 35 minutes each) rather than the
ten first proposed. A false failure on an experimental project costs a
re-run. Nightly-only signal builds up at one run a day at best on an
underspecced CI cluster. And the lane's failures since bring-up had
been real defects, a `kerbside-proxy` compile break against a
dependency bump, rather than flakes. If the `l` runner pool saturates,
the fallback is to demote the lane back to schedule-only, not to weaken
its assertions.

Every run uploads an artifact bundle with the Kerbside unit journals
and the ryll, SF daemon and libvirt logs, redacted before upload; the
README's Security section lists what is collected.

The exchange needs a real cluster because it cannot be faked in the
cloud-free direct-qemu lane. Only a `type: shakenfist` source's keys
can verify a token, and the exchange then requires the console to
belong to that source; a console seeded into the database by hand is
removed by the daemon's next scrape, which reaps every console the
source did not report; and Shaken Fist reads `KERBSIDE_URL` when its
API starts, so the setting has to be in place at deploy time. Kerbside
runs on the cluster's own node and reaches the API on `localhost`, so the
lane need not expose the cluster's API beyond the node. The offline
verification itself is covered case by case by the unit tests in
`kerbside/tests/unit/kerbside/test_sf_token.py` and `test_api.py`.

## The oVirt end-to-end kerbside lane

The `ovirt_matrix` job in `.github/workflows/functional-tests.yml`
does more than build and
probe the oVirt environment: it also deploys the PR's own kerbside
(package plus the manylinux Rust proxy wheel) on the CI runner,
registers a live `type: ovirt` source against the engine it just
built, and relays a real SPICE session from the oVirt hypervisor
through the Rust proxy — asserting from the proxy log that the
backend leg escalated to TLS with a non-empty certificate-subject
pin on every escalation, then terminating the in-flight session via
the REST API and asserting the proxy dropped it.

### The one lane with a real SPICE agent

This lane is the only one that asserts the SPICE agent channel comes
up. `tools/direct-qemu/smoke-client.py` has always logged
`agent_connected` and deliberately not asserted it, because the
Uncalibrated Sextant fixture the direct-qemu, sf-e2e and Proxmox lanes
boot ships without a guest-side vdagent, so requiring it there would
fail every one of those lanes on every run. This lane's guest is the
fleet's `debian-gnome-agents` snapshot, whose name is the promise that
`qemu-guest-agent` and `spice-vdagent` are installed.

So the smoke client takes an opt-in `--require-agent`, and
`tools/ovirt-e2e/drive-console.py` passes it. Without that, nothing in
the fleet asserted that the agent channel survives the SPICE firewall
end to end against a real agent, and a regression in the firewall's
allowlist for agent messages passed every lane.

Three details:

* The agent has its own, longer deadline: 90 seconds, measured from the
  moment the surfaces appear rather than from the start of polling,
  against the surfaces' own 30 from entry. vdagent is started by the
  guest's desktop session, so it connects after the display does, and
  the question the budget bounds is "how long after the display" --
  measured from entry instead, a guest whose display took 25 seconds
  would leave the agent 65, and the lane's failure mode would be a
  flake blamed on the firewall allowlist. The surfaces deadline is
  *not* extended by the agent's, so a guest whose display never comes
  up still fails at 30 seconds, naming surfaces rather than the agent.
* Only the lane's first session requires the agent. The second call
  runs after a deliberate hold past the backend ticket's expiry, and
  its question is what the session does then; an agent that
  legitimately reconnected across a multi-minute hold would make it
  flaky while proving nothing the first call has not.
* If #442's move of that snapshot to Debian 13 / GNOME 48 ever drops
  `spice-vdagent`, this lane goes red and says so by name. That is the
  intended behaviour: the snapshot's published name is a contract, and
  a snapshot that breaks it should not pass silently.

The engine also holds a second VM, `no-spice-test`: diskless,
network-boot, with a VNC display and therefore no SPICE console
(`tools/ovirt-e2e/create-ovirt-vnc-vm.py`). It exists to be ignored. Discovery
has to skip a VM it cannot broker and carry on scraping, and every
other VM in every lane has a SPICE display, so that branch had never
run in CI — which is how a missing `continue` in
`kerbside/sources/ovirt.py` survived: it errored the whole source,
dropped every VM discovered after the offending one, and reaped
their consoles as no longer available, once a minute.
`drive-console.py` now asserts that VM is absent from the console
list while the SPICE one is present.

Attaching that VM's NIC has one trap worth knowing about. The lane runs
two datacenters — `Default`, from `engine-setup`, and `test`, from
`start-test-target.py` — and each gets its own network named
`ovirtmgmt`, with its own id and its own vNIC profile of the same name.
Selecting a profile by name alone picks whichever the engine lists
first, and attaching the wrong datacenter's profile fails with HTTP 409
`The specified Logical Network doesn't exist in the current Cluster`.
`create-ovirt-vnc-vm.py` therefore resolves the network through the
cluster that will host the VM, which is the constraint the engine
actually enforces; `_resolve_vnic_profile` is covered by
`kerbside/tests/unit/tools/test_create_ovirt_vnc_vm.py`.

That generalises: **anything that looks up an oVirt object by name must
scope the lookup to the `test` cluster or its datacenter** (issue #283).
A bare name match fails only when the engine happens to list the wrong
one first, and this code runs in the nightly tier only — so a smoke-green
PR proves nothing about it. Dispatch the oVirt lane on a pull request
that touches it.

Before it builds the environment, the lane asks the under-cloud to
cache the guest's `rocky:8` base image (`tools/ovirt-e2e/precache-image.py`).
Each run's throwaway namespace fetches the 1.9 GB image afresh, and when
that fetch started only with the instance it raced the six minutes
Shaken Fist gives an instance start to wait for its dependencies: the
instance never left `initial`, which read as an under-cloud capacity
problem (#284) but was a slow download.

Pre-caching does not remove the dependence on the under-cloud: on 2026-12-03
(#773) the cache request itself stayed in `initial` for the full 25 minute
wait, so no fetch was ever started and the later instance start gave up on
it. The script now says so in its warning, and dumps the artifact record,
because "never left `initial`" is an under-cloud queueing problem to chase on
sfcbr, not a download speed one.

The runner-side scripts live in `tools/ovirt-e2e/` and are
documented in `tools/ovirt-e2e/README.md`.
The lane is a worked example of the deployment described in
[use-cases/ovirt.md](/components/kerbside/use-cases/ovirt/), which is the operator-facing
version of what it proves.

### Log-derived oracles

`drive-console.py` asserts against the proxy's log text. It strips
ANSI before matching, and keeps "the field would not parse" separate
from "the field was empty" — the first is a harness fault, the second
is a real unpinned TLS leg. Conflating them (issue #272) reported a
broken parser as a security failure for two days. Any new
log-derived oracle should draw the same distinction. Proxy log
colouring is described in
[proxy-architecture.md](/components/kerbside/proxy-architecture/).

## The Proxmox end-to-end lane

`proxmox-functional.yml` proves the `type: proxmox` source
(`kerbside/sources/proxmox.py`) against a real Proxmox VE node. It
deploys a single-node PVE 9 with `shakenfist/actions`'
`deploy-proxmox-on-shakenfist` action, deploys the PR's own kerbside
(package plus the manylinux Rust proxy wheel) on the CI runner,
registers a `type: proxmox` source against the node, and relays real
SPICE sessions through kerbside's proxy and PVE's `spiceproxy`. The
proxy wheel and ryll are built before the node is booked, so a
compile error never spends a node.

It runs nightly, on `workflow_dispatch`, and on pull requests that
touch any of:

- the Proxmox source: `kerbside/sources/proxmox.py`, `base.py` and
  `minting.py`, and the source-type registry in
  `kerbside/sources/__init__.py`, which maps `type: proxmox` to it;
- `kerbside/config.py`, whose `CONSOLE_TOKEN_DURATION` sets how long
  the lane holds a session;
- `kerbside/rpc/**`, which includes `kerbside.proto`;
- the proxy's backend leg and relay, `rust/kerbside-proxy/src/backend.rs`
  and `relay.rs`, its `Cargo.toml` and `Cargo.lock`, which pin the ryll
  crate whose log lines the lane reads, and `tools/release/build-proxy-wheel.sh`,
  which builds the wheel the lane installs;
- `docs/console-sources.md`, whose account block the lane runs;
- the workflow itself and `tools/proxmox-e2e/**`;
- the direct-qemu scripts the lane reuses:
  `tools/direct-qemu/start-kerbside.sh`, `smoke-client.py`,
  `setup-mariadb.sh` and `generate-tls.sh`.

`kerbside/api.py` and `kerbside/db.py` are exercised by the lane but
left out of the filter: they change on most pull requests, and would
book a PVE node for each. The nightly covers them.

It has no `merge_group` trigger and is not a required check: a
path-filtered required check never reports on other pull requests,
which would block them forever. So a pull request that breaks it can
merge red, and the nightly `Nightly proxmox lane failing` issue is
what catches that. Pull requests from forks skip it, because its
runner holds the CI mesh's SSH key.

What it asserts, in short:

- the account in `docs/console-sources.md` works: the lane runs that
  page's `pveum` block on the node (with the user renamed), and fails
  if the commands are wrong or contain anything but the four commands
  the account needs;
- both of the account's privileges are needed, not only sufficient:
  tokens lacking `VM.Audit` and `VM.Console` are each refused with
  403, and the documented token is refused `status/stop`;
- discovery lists exactly the one SPICE guest, and skips guests with
  a `std` display, no SMBIOS UUID or a stopped state, and a template
  when PVE accepts a diskless one;
- PVE's own access log shows the expected number of `spiceproxy`
  mints at each checkpoint: none after the scrape and the refused
  direct `.vv`, one once the first session's channels have connected
  and still one after it is held, two once a second session's have,
  and three after the lane's own mint and at the end. So a session's
  channels share one ticket, on real PVE;
- the backend leg is tunnelled, TLS, and pinned to the node's
  subject, and a session survives past its 30 second ticket and
  `CONSOLE_TOKEN_DURATION`;
- the second session displaces the first, because qemu's SPICE
  server serves one client at a time: the first session's ryll exits
  and the proxy logs each of its relays ending, while the second
  passes frames. Then the lane mints one ticket itself, as kerbside
  does, and the second session still passes frames, which shows on
  real PVE that a password change keeps a connected client.
  Terminating the second session over REST drops it;
- no token secret, backend ticket, `.vv` password, API JWT, value
  from the lane's own mint or `pvespiceproxy:` reaches an uploaded
  artifact.

Like the oVirt lane, its oracles keep a harness fault apart from a
defect (see "Log-derived oracles" above), and the mint count adds a
third verdict, a timing fault, for a channel that connected too late
to reuse its session's ticket. Reading each session's backend ticket
can give a timing fault too, when the harness was too slow to read it
before it expired.

The runner-side scripts, the topology, a diagram of the path proven,
the mint-counting method, the security rules and what only the lane
exercises are documented in `tools/proxmox-e2e/README.md`. Dispatch
the lane on a pull request that changes the Proxmox driver in ways
the path filter does not cover.

## Tempest tests against a Kolla-Ansible deployment

The `openstack_matrix` job deploys an all-in-one OpenStack on a
single Shaken Fist guest and runs Tempest against it. That guest is
a `debian:13` image, and the distro is load bearing rather than
incidental: Kolla-Ansible master requires `ansible-core>=2.20`,
every `ansible-core` 2.20 release requires Python 3.12 or newer, and
`kerbside-patches`' `tools/bootstrap-kolla-ansible` installs
Kolla-Ansible into a venv built on the guest's system Python. A
guest below 3.12 fails during pip resolution, before anything is
deployed. Debian 12 ships 3.11 and broke the lane this way (#426);
Debian 13 ships 3.13. `kerbside-patches` tests every all-in-one
master topology on `debian:13`, so this matches upstream rather than
diverging from it. The containers Kolla builds are Debian trixie
regardless of the guest, and are unaffected.

The `tempest-plugin/` directory is a separate releasable that
contributes Kerbside-specific Tempest tests; see
`tempest-plugin/README.md` for what it covers.

`tools/kolla-e2e/run-tempest-tests` drives a curated subset of those tests
against a running Kolla-Ansible deployment. It is invoked
automatically by the `openstack_matrix` job in
`.github/workflows/functional-tests.yml` after the `test-console`
smoke check, so the GitHub Actions CI iterates on the plugin's tests
every night (the cloud matrices run in the nightly tier, not per-PR)
rather than relying on upstream Zuul as the first signal.
The script:

1. Creates a Python venv at `/srv/kerbside-tempest/venv`.
2. Pip-installs `tempest`, `python-tempestconf`, and the local
   `tempest-plugin/` checkout into it.
3. Runs `tempest init` plus `discover-tempest-config` against
   `/etc/kolla/clouds.yaml`'s `kolla-admin` cloud with
   `compute-feature-enabled.spice_console True`.
4. Injects the `[kerbside]` group pointing at the Kolla CA bundle.
5. Runs `tempest run` against a regex that selects the kerbside plugin
   tests. The upstream `tempest.api.compute.admin.test_spice`
   (spice-direct) test deliberately bypasses Kerbside by connecting
   straight to the libvirt SPICE port, so it is not in the default
   regex — pass `--regex` to opt back in if you want it.

Run it manually on a deployed all-in-one node with
`sudo bash tools/kolla-e2e/run-tempest-tests`; pass `--help` to see knobs
(regex, workspace location, CA bundle path, etc.).

The job's log bundle comes from `tools/kolla-e2e/gather-kolla-logs.sh`, which
runs `kerbside-patches`' `tools/gather-logs` on the guest and adds the
Tempest logs. Like the oVirt lane's `gather-diagnostics.sh`, it always
leaves a bundle and exits 0: when the under-cloud never created the
guest it says so in `gather.log` and raises a warning, rather than
adding two red steps to a failure that happened earlier.

### Sextant scenario test (direct-qemu lane)

The plugin also contains an end-to-end scenario test at
`tempest-plugin/kerbside_tempest_plugin/tests/scenario/test_sextant_scenario.py`.
It drives an Uncalibrated Sextant UEFI guest through the full
Awaiting → Booting → bootloader-ignore → paste → Parked → shutdown
sequence over Ryll's control socket and asserts two independent
oracles: the live `digest_updated` QR event stream (frame counters
strictly increasing; per-beat record predicates) and the post-mortem
serial drain (canonical ordered event subsequence, monotonic
timestamps). The test requires ryll built with
`--features digest-decode` (enabled automatically by the direct-qemu
workflow).

Four `[kerbside]` tempest options support the scenario test:
`control_socket_path`, `serial_log_path`, `scenario_artifact_dir`, and
`scenario_step_timeout` (default 60 s). When `control_socket_path` is
unset the test skips cleanly, so the plugin remains drop-in safe on
the OpenStack lane. On the direct-qemu lane all four options are
written by `tools/direct-qemu/run-scenario.sh`, which runs the test as
the final (deliberately destructive) lane step — the final keypress
causes Sextant to drain serial and ACPI-shutdown, terminating the
guest and the ryll control socket. Screenshots are saved per beat into
`scenario_artifact_dir` and uploaded as CI artifacts alongside
`tempest.log`.

## Build the load testing OCI container images

There are a series of OCI container images intended for load testing.
These need to be built from the top level directory of the repository
because of the way `docker build` likes to constrain what files you
can copy into a container image.

### Latency load test

This is the first load test that was implemented. It uses a UEFI
binary as a test target and drives Ryll (the upstream Rust SPICE
client, installed from a pinned release) in headless mode against an
OpenStack-provisioned instance. No CI lane builds this image, so a bump
of the ryll, openstacksdk or python-openstackclient pin is validated by
building it and running a latency test by hand. A
Python orchestrator at `loadtests/latency/orchestrator.py` -- run from
the checkout the image carries at `/srv/kerbside`, because it imports
the shared ryll client relative to itself -- connects to
Ryll via its control socket, sends spacebar keypresses every two
seconds, and writes keypress-to-screen latency samples (each keypress
timed against the first `surface_drawn` event after it) to a CSV, one
float per line, in seconds. See the [Ryll section](#ryll) above for the
metric definition.

To build this OCI image, do this:

```
docker build . -f loadtests/latency/Dockerfile -t kerbside-latency:latest
```

For your convenience, there is also a version of this image at
https://images.shakenfist.com/testimages/kerbside-latency.tar.gz, which
predates the pinned-release build: it carries an unpinned ryll, so
`docker build` above is what matches this tree.
