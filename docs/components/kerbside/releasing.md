# Releasing Kerbside

A Kerbside release is one `v*` tag that publishes three things:

- **`kerbside`** — the pure-Python daemon, API and CLI (setuptools +
  setuptools_scm), to PyPI.
- **`kerbside-proxy`** — the Rust SPICE proxy, a maturin
  `bindings = "bin"` binary wheel (manylinux x86_64 and aarch64), to
  PyPI.
- **`shakenfist.kerbside`** — the Ansible collection under `ansible/`,
  to Ansible Galaxy.

The two PyPI packages are released in lockstep from that single tag, by
the same `release.yml` workflow; see
[Two-package lockstep release](#two-package-lockstep-release).

The release uses no long-lived publishing credentials:

- **PyPI Trusted Publishers (OIDC)**: no API tokens; PyPI trusts the
  GitHub Actions workflow directly.
- **Sigstore/gitsign**: keyless signing for git tags, so there is no GPG
  private key to manage.
- **GitHub Environments**: a required reviewer approves before anything
  is signed or published.
- **Protected tags**: only maintainers can create a release tag.

Ansible Galaxy is the one exception, because it has no trusted publisher
scheme: see [The Ansible Galaxy token](#7-the-ansible-galaxy-token).

## Before you tag

Tag a commit that is on `develop` and went through the merge queue, and
wait for its `functional-tests.yml` run to finish first. `release.yml`'s
`ci-gate` job checks that run and has no override.

**Check the nightly lanes.** The gate does not cover the oVirt,
OpenStack and Proxmox lanes, which run nightly rather than in the merge
queue (see "CI tiers" in [testing.md](/components/kerbside/testing/#ci-tiers)). Before
tagging, check that no `Nightly oVirt lane failing`, `Nightly OpenStack
lane failing` or `Nightly proxmox lane failing` issue is open and that
the last nightly ran on or after the commit you are tagging.

The second half of that check used to rest entirely on you noticing.
`nightly-watchdog.yml` now files the same issue when a lane's newest
run of `develop` is more than 48 hours old (see "The nightly watchdog"
in [testing.md](/components/kerbside/testing/#the-nightly-watchdog)), so a lane that has
stopped running reaches the first half of the check too. It does not
replace the second half: the watchdog's threshold is an age, not a
commit, so a lane whose last run predates the commit you are tagging
by less than two days is still yours to notice.

The same watchdog closes one of these issues when the lane's newest run
of `develop` is both recent and green, which is what the issue bodies
have always asked a reader to do. Until it did, nothing did: the
OpenStack lane ran green for a month while its issue stayed open saying
coverage of `develop` had stopped, so this gate was held by a claim that
was no longer true. An issue you find open here is therefore about a
lane that was red or missing at the last watchdog run, not one that
might have recovered weeks ago.

**Not every `Nightly <lane> lane failing` issue blocks a tag.** Three
do, and they are the three named above: oVirt, OpenStack and proxmox.
Two others share the title's shape and do not:

* `Nightly demo-compose lane failing` means the demo
  [installation.md](/components/kerbside/installation/) documents is broken *today*
  against the current release. One of its two honest fixes is to
  release, so gating a tag on it could deadlock -- the reasoning is in
  "The compose demo lane's two modes" in
  [testing.md](/components/kerbside/testing/#the-compose-demo-lanes-two-modes). Worth
  reading before you tag, and not a blocker.
* `Nightly watchdog broken` is the watchdog reporting itself, filed
  under a title that deliberately does not match the pattern above.
  The watchdog gates nothing, so neither does its breakage. It does
  mean the staleness half of this check told you nothing on that run.

So grep the titles, and then check which lane each one names rather
than treating the pattern as the gate.

**Identifying the nightly run itself takes a little care.** Since the
crons were retired, no `schedule` badge marks the nightly run of these
lanes, and the conductor dispatches with the same account a person does,
so its runs are not distinguishable by actor either. That does not
matter here: any `workflow_dispatch` run of `develop` at or after the
commit covers it, whoever asked for it. What to confirm instead is that
the run exercised the lanes you need -- for `functional-tests.yml` both
cloud lanes rather than one, since a hand dispatch may have selected a
single target. If not, dispatch `functional-tests.yml` on `develop` with
both cloud targets selected, and `proxmox-functional.yml` on `develop`
when its last nightly predates the commit, and tag once they pass. A
dispatch of `develop` reports on `develop` exactly as the conductor's
nightly dispatch does, so one of these checks failing files the same
`Nightly ... lane failing` issue a nightly would have -- which then
blocks the release until you close it, once the lane is green again.
That is the intended behaviour: `develop` really is red. Expect to close
the issue you caused.

**A merge that bypassed the queue cannot be released.** It has no merge
queue run, so no tag can name it, until a later non-docs queue entry has
gone through the queue: one that changes something outside `docs/`, so
the code lanes run. A docs-only entry skips those lanes yet still
concludes successfully, so it would pass the gate without the queue ever
having tested the bypassed code.

**A flaky queue run is not recovered by re-running it.** The queue
merges an entry only once `Can merge` passes, so a failed queue run gets
its entry ejected and the commit it built never reaches `develop`: no
tag can name it. Re-queue the pull request instead, and tag the commit
that merges. Re-running a queue run helps only when the tagged commit's
own run was re-run after it merged and that later attempt failed,
because the gate judges each run at its latest attempt. Then use "Re-run
failed jobs" on that run, and re-run the `ci-gate` job.

A gate failure means nothing was signed or published, so every failure
is recoverable: the release template's
[recovery table](https://github.com/shakenfist/development/blob/main/templates/release-automation/README.md#recovering-from-a-gate-failure)
says what to do for each cause, which is usually moving the tag.

## The release process

Pushing a `v*` tag triggers `release.yml`. Its jobs, in order:

1. `ci-gate` checks that `functional-tests.yml` succeeded on the tagged
   commit, in its merge queue run. How the gate decides is documented
   with the action, as
   [`require-ci-success`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#require-ci-success).
   It has no override. A run started some other way, such as a
   `workflow_dispatch`, does not count.
2. `build`, `build-collection` and `build-proxy-wheels` build the
   packages, the Ansible collection and the proxy wheels, and the wheel
   builds run `check-dist`. They run only if the gate passed.
3. The publishing jobs wait for approval in the `release` environment,
   re-sign the tag with gitsign, and publish the proxy wheels, then
   kerbside, to PyPI, the collection to Ansible Galaxy, and a GitHub
   release.

A required reviewer approves the release in GitHub's UI. The reviewer is
approving a release whose CI the gate has already checked, so the
approval is a decision about the release, not a substitute for looking
at CI. The deployment review page does not show CI status, which is why
the gate has no override.

After approval the workflow creates a signed git tag using gitsign
(Sigstore), generates Sigstore attestations for the built artifacts,
publishes to PyPI using OIDC, publishes the Ansible collection to Galaxy
with its token, and creates a GitHub Release with the artifacts
attached.

Running `release.yml` by hand with `workflow_dispatch` skips the gate
and the publishing jobs, and only builds and checks the packages.

### Two-package lockstep release

Both PyPI packages are built and published from one `v*` tag:

- `setuptools_scm` derives the `kerbside` version from the tag.
- The committed `pyproject.toml` carries a dev-inclusive FLOOR
  (`kerbside-proxy>=0.4.0.dev0`), not a pin — see
  [Dev releases](#dev-releases).
  `tools/release/stamp-proxy-version.sh` stamps that same tag version
  into the crate's `Cargo.toml` (which maturin reads for the wheel) and
  REPLACES the floor line in `kerbside`'s dependency list with the exact
  `kerbside-proxy==<version>` pin, so `pip install kerbside==X.Y.Z`
  transitively installs `kerbside-proxy==X.Y.Z`.
- `kerbside-proxy` is published **before** `kerbside` (the `publish-pypi`
  job depends on `publish-proxy-pypi`), so `kerbside` is never published
  referencing a proxy version that failed to publish.
- No sdist is published for `kerbside-proxy` (wheels only); an
  unsupported platform gets a clean "no matching distribution" from pip.

What the wheels contain, and the guard that stops a packaging change
shipping the tests, is in "What ships in the Python wheel" in
[development.md](/components/kerbside/development/#what-ships-in-the-python-wheel).

## Prerequisites

The one-time configuration of PyPI, GitHub and Ansible Galaxy. None of
it needs repeating per release. The same seven steps are a tick-box
checklist in
[RELEASE-SETUP.md](https://github.com/shakenfist/kerbside/blob/develop/RELEASE-SETUP.md),
which links back to each section here rather than restating it.

### 1. PyPI trusted publisher for `kerbside`

This lets the workflow publish to PyPI without storing any API tokens.

1. Log in to [pypi.org](https://pypi.org) with your account
2. Navigate to your project: `kerbside` (or create it if it doesn't
   exist)
3. Go to **Settings** (or **Your projects** > **Manage**)
4. Click **Publishing** in the left sidebar
5. Under **Trusted Publishers**, click **Add a new publisher**
6. Fill in the form:
   - **Owner**: `shakenfist`
   - **Repository name**: `kerbside`
   - **Workflow name**: `release.yml`
   - **Environment name**: `release` (must match the workflow)
7. Click **Add**

**Note**: if the `kerbside` package doesn't exist on PyPI yet, you can
add a "pending" trusted publisher before the first release. Go to your
PyPI account settings and look for "Add a new pending publisher".

### 2. PyPI trusted publisher for `kerbside-proxy`

Repeat the setup above for a **second** PyPI project named
`kerbside-proxy`, with the identical configuration (Owner
`shakenfist`, Repository `kerbside`, Workflow `release.yml`,
Environment `release`). Because it is the same workflow and
environment, no new secrets are involved. Add it as a **pending**
publisher before the first release if the project does not exist on
PyPI yet.

### 3. The `release` GitHub environment

This ensures releases only happen after explicit approval.

1. Go to the repository on GitHub: `shakenfist/kerbside`
2. Click **Settings** > **Environments**
3. Click **New environment**
4. Name it: `release`
5. Click **Configure environment**
6. Under **Environment protection rules**:
   - Check **Required reviewers**
   - Add yourself (and any other trusted maintainers)
   - Optionally add a **Wait timer** (e.g., 5 minutes) for additional
     safety
7. Under **Deployment branches and tags**:
   - Select **Selected branches and tags**
   - Add a rule: `v*` (to only allow release tags)
8. Click **Save protection rules**

The consistency audit's `release-environment-protection` criterion
checks this: the environment must exist, have a required reviewer, and
deploy only from tags. It is described in
`docs/audits/release-environment-protection.md` in
shakenfist/development.

### 4. Protected release tags (recommended)

This prevents unauthorized users from creating release tags.

1. Go to **Settings** > **Rules** > **Rulesets**
2. Click **New ruleset** > **New tag ruleset**
3. Configure:
   - **Ruleset name**: `Release tags`
   - **Enforcement status**: `Active`
   - **Target tags**: Add pattern `v*`
   - **Rules**: Check **Restrict creations** and **Restrict deletions**
   - **Bypass list**: Add repository admins or specific maintainers
4. Click **Create**

### 5. Sigstore/Rekor access

No configuration needed. Sigstore is a public service that signs
artifacts using OIDC identity (the GitHub Actions workflow identity),
records signatures in a public transparency log (Rekor), and requires no
key management. Verification can be done by anyone using `cosign` or
`gitsign verify`.

### 6. Dev release publishing

Dev releases publish unattended on qualifying pushes to `develop` (see
[Dev releases](#dev-releases)), so they need their own GitHub
environment and their own PyPI trusted publisher, separate from the
approval-gated `release` environment used for tagged releases.

#### 6a. Create the `dev-release` GitHub environment

1. Go to the repository on GitHub: `shakenfist/kerbside`
2. Click **Settings** > **Environments**
3. Click **New environment**
4. Name it: `dev-release`
5. Click **Configure environment**
6. Under **Environment protection rules**:
   - Leave **Required reviewers** unchecked. This is deliberate: the
     whole point of a dev release is that consumers installing
     unreleased kerbside from git (notably upstream Kolla image builds)
     resolve a working proxy wheel from PyPI without anyone in the loop.
     Gating it on approval would just recreate the tagged-release
     workflow under a different name.
7. Under **Deployment branches and tags**:
   - Select **Selected branches and tags**
   - Add a rule: `develop`. This is the only thing stopping a feature
     branch (or a `workflow_dispatch` run against one) from publishing a
     dev wheel through this environment.
8. Click **Save protection rules**

#### 6b. Register the second trusted publisher for dev releases

`kerbside-proxy` already has a PyPI project from step 2; add a
**second** trusted publisher to it (a PyPI project can have multiple
trusted publishers, one per workflow/environment pair):

1. Log in to [pypi.org](https://pypi.org), navigate to the
   `kerbside-proxy` project, **Publishing**, **Add a new publisher**
2. Fill in the form:
   - **Owner**: `shakenfist`
   - **Repository name**: `kerbside`
   - **Workflow name**: `dev-proxy-wheel.yml`
   - **Environment name**: `dev-release` (must match the workflow)
3. Click **Add**

This is deliberately a separate publisher entry from the `release.yml` /
`release` one added in step 2 — the two workflows publish through
different environments with different trust postures (see
[Dev releases](#dev-releases)), and PyPI trusted publishers are scoped
per workflow+environment, not per project.

### 7. The Ansible Galaxy token

The `shakenfist.kerbside` ansible collection under `ansible/` is built
from the same `v*` tag as the Python packages and published to Ansible
Galaxy by the `publish-collection` job, after `publish-pypi`. Galaxy has
no trusted publisher scheme, so this job uses a token.

1. Sign in to <https://galaxy.ansible.com> as a member of the
   `shakenfist` namespace (owned by `mikalstill` and `shakenfist-bot`)
   and copy the API token from the Preferences page.
2. In the repository settings, add a secret named
   `ANSIBLE_GALAXY_TOKEN` with that value. The `publish-collection` job
   runs in the `release` environment, so the secret may be scoped to it.

The workflow passes the token to `ansible-galaxy collection publish`
through `env:`, never interpolated into the script. A Galaxy version
cannot be republished, so if a publish fails after the upload, tag the
next release rather than the same version again. The collection tarball
is also attached to the GitHub release.

## Dev releases

In addition to tagged releases, `.github/workflows/dev-proxy-wheel.yml`
publishes unreleased `kerbside-proxy` dev wheels to PyPI:

- **Trigger**: pushes to `develop` that change the proxy binary's inputs
  (path-filtered on `rust/**`, `kerbside/rpc/kerbside.proto`,
  `tools/release/build-proxy-wheel.sh`,
  `tools/release/stamp-dev-proxy-version.sh`, `tools/dev/gen-protos.sh`,
  and the workflow file itself) — an unrelated change on `develop` does
  not trigger a new dev release. `rust/kerbside-proxy/Cargo.lock` is
  excluded from the `rust/**` filter, so a merge that only bumps the
  lockfile does not publish; a merge that also touches `Cargo.toml` or
  any other matching path still does. The accepted cost: Renovate lands
  transitive Rust dependency updates as lockfile-only changes, including
  advisory-driven ones, so a security fix that arrives that way will not
  reach dev wheels until the next substantive `rust/**` change. Use the
  manual dispatch below (with `dry_run: false`) to force one out
  immediately.
- **Versioning**: the version comes from `setuptools_scm`
  (`MAJOR.MINOR.PATCH.devN`, e.g. `0.4.1.dev159`, monotonically
  increasing with commits since the last tag) and is stamped as a static
  `[project] version` into `rust/kerbside-proxy/pyproject.toml` by
  `tools/release/stamp-dev-proxy-version.sh`. `Cargo.toml` is left
  untouched — dev versions are not valid Cargo semver.
- **Manual dispatch**: the workflow also accepts `workflow_dispatch`,
  with a `dry_run` input that defaults to `true`. `dry_run: true` builds
  the wheel without publishing; `dry_run: false` publishes
  unconditionally, which is how the PyPI project gets bootstrapped (or a
  dev release force-published outside the normal path-filtered trigger).
- **Trust posture**: dev wheels get build provenance attestations, the
  same as tagged releases, but they are **not** covered by the Sigstore
  tag-signing tagged releases get — there is no `v*` tag for a dev build
  to sign. Publishing runs through the `dev-release` environment, which
  has no required reviewers (see
  [Dev release publishing](#6-dev-release-publishing)), so consumers of
  dev wheels are trusting CI provenance, not a human-approved,
  tag-signed release.
- **Nothing in this repository verifies those attestations.** They are
  produced at publish time and consumed by no install path: neither
  `pip install kerbside`, nor the instructions in
  [installation.md](/components/kerbside/installation/), nor the Kolla patch passes
  `--require-hashes`, a lockfile, or PEP 740 attestation verification.
  The commands under [Verifying a release](#verifying-a-release) are
  there for an operator who chooses to run them by hand, and nothing
  runs them automatically. The attestations are an audit trail after the
  fact, not a gate on the way in.
- **Incident response is a manual yank.** If a published
  `kerbside-proxy` wheel is ever suspected of being compromised,
  removing it is the same hand-driven PyPI web-UI action as pruning, for
  the same reason: PyPI offers no API to delete or yank a release (see
  [Pruning dev releases](#pruning-dev-releases)).
- The approval-gated `release` environment and the exact lockstep
  version pins it produces (see
  [Two-package lockstep release](#two-package-lockstep-release)) are
  unaffected — dev releases only ever publish `kerbside-proxy`, never
  `kerbside` itself, so there is no cross-pinning to worry about.

## Pruning dev releases

The rolling dev releases described above accumulate on PyPI forever
unless someone prunes them. This section is the runbook for that, and
the most important thing in it is the warning in the next paragraph.

**Deletion is irreversible — read this before deleting anything.**
Per [PyPI's file name reuse policy](https://pypi.org/help/#file-name-reuse),
a filename can never be reused, "even once a project has been deleted
and recreated," and deleting a release does not free its version number
either. Because `kerbside-proxy` dev versions are `setuptools_scm`
commit counts (`0.4.1.devN`), a pruned `0.4.1.devN` can **never** be
republished from that commit — a later `workflow_dispatch` re-run
against that same old commit (see "Manual dispatch" above) would fail
permanently, not just resolve to a different wheel. **Never delete a
dev version that a running CI job might still be resolving.**

**PyPI has no API for this.** Index, JSON, Upload, Integrity, Stats,
BigQuery, RSS and Secret-Reporting are the documented PyPI APIs
(`docs.pypi.org/api/`), and none of them has a delete or yank verb, for
any credential — trusted publishing included, since the OIDC exchange
just mints a normal project-scoped API token and no delete endpoint
exists for any token to call. Warehouse issue
[#12810, "Warehouse API to delete old .dev wheels (nightly builds)"](https://github.com/pypi/warehouse/issues/12810)
asks for exactly this use case and is open and labelled "Blocked", so
this is a known platform gap, not something a different credential
would work around. Pruning is therefore a manual action in the web UI,
at `https://pypi.org/manage/project/kerbside-proxy/releases/`.

**Yanking is not used.** PEP 592 yanking makes resolvers skip a
release, but it frees no storage, so it does not address the
constraint that actually binds here (the project's storage budget); it
is also a UI-only action, same as deletion, so it buys no automation
either.

**What tells you pruning is due.** The weekly
`.github/workflows/pypi-storage-check.yml` workflow runs
`tools/release/check-pypi-storage.py` against the public PyPI JSON API
(no credential needed) and files or updates a tracking GitHub issue when
the `kerbside-proxy` project reaches 50% of its 10 GB storage limit, or
300 dev releases, whichever comes first. The same script can be run by
hand at any time, with no credentials, to check current usage:

```bash
tools/release/check-pypi-storage.py
```

**Procedure.**

1. Run `tools/release/check-pypi-storage.py` (or read the report attached
   to the tracking issue) to see current totals and the oldest/newest dev
   versions.
2. Go to `https://pypi.org/manage/project/kerbside-proxy/releases/`.
3. Keep every final (non-`.dev`) release — never delete one of those.
4. Keep the newest ~20 dev releases.
5. Delete older dev releases one at a time, **oldest first**, checking
   as you go that you are not touching anything a running or scheduled
   CI job might still need.
6. Re-run `tools/release/check-pypi-storage.py` and confirm the project
   is back under both thresholds.

**Why this is not automated.** The only maintained tool that can
delete PyPI releases at all, `pypi-cleanup`, works by driving PyPI's
web login form, and its own README leads with a warning that it is
destructive. Because there is no delete API, it needs the account
**password** and, for 2FA, the **TOTP seed itself** — not a token
derived from it — as environment variables, which in this repo would
mean storing both as secrets on **self-hosted** runners. That trades
this project's current zero-credential OIDC publishing posture for a
single account-wide credential capable of deleting the final releases
too, in order to automate reclaiming storage that, at the measured
growth rate, is years away from being needed. That trade was declined
deliberately, not overlooked. Deleting is also the only lever that
needs a credential. Inflow is the other lever, and excluding
`Cargo.lock` from the publish filter (see
[Dev releases](#dev-releases)) cost nothing. Revisit this if Warehouse
issue #12810 ever ships: a real delete API would remove the
password/TOTP requirement and change the calculus.

**The measurement behind "years away".** It was taken on 2026-08-17,
over the 42 days since the Rust tree was created. In that time, 42 of
217 first-parent `develop` merges matched the publish filter as it was
then, which is about 30 a month. A publish is two wheels, and the pair
weighed 5.80 MB at the time. That is roughly 2.1 GB a year against the
10 GB limit, or about 4.7 years of runway. 18 of those 42 merges touched
only `Cargo.lock`, so excluding it stretched the runway to about 8.3
years. Excluding `Cargo.toml` as well would have removed 32 and bought
about 20 years. That was declined for the reason the workflow's header
gives: direct dependency versions and crate features can change
behaviour in ways the contract hash does not catch. At the reduced rate
the 300-release threshold fires first, after roughly 17 months, with
storage still around a sixth of the limit. The 50% storage threshold is
about four years out. That ordering is intended: the release count
measures tidiness, and bytes are the constraint that binds. To
re-measure, diff each merge against its first parent only
(`git diff --name-only M^1 M`). `git diff-tree -m --first-parent` also
diffs each merge against its second parent, and over-counted 77
publishes where there were 42.

## Verifying a release

### Verify the git tag signature

```bash
# Install gitsign
go install github.com/sigstore/gitsign@latest

# Verify a tag
gitsign verify --certificate-identity-regexp='.*' \
    --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
    v0.1.0
```

### Verify the PyPI package attestation

```bash
# Install pip-audit or use the PyPI web interface
pip install pip-audit

# PyPI shows attestation status on the package page
# Look for the "Provenance" section
```

### Verify with cosign

```bash
# Install cosign
go install github.com/sigstore/cosign/v2/cmd/cosign@latest

# Verify artifact attestation
cosign verify-attestation \
    --certificate-identity-regexp='.*' \
    --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
    kerbside-0.1.0.tar.gz
```

## Troubleshooting

### "Environment not found" error

Ensure the environment name in the workflow (`release`) exactly matches
the environment created in GitHub Settings.

### "Publisher not found" error on PyPI

- Verify the workflow filename matches exactly (case-sensitive)
- Verify the environment name matches exactly
- Ensure you're using the correct PyPI account (not TestPyPI)

### Tag signature verification fails

- Ensure you're checking against the correct OIDC issuer
- The certificate identity will be the workflow's identity, not a
  personal email

### Approval not requested

- Ensure the tag matches the deployment branch/tag rules (e.g., `v*`)
- Check that required reviewers are configured on the environment

## Security considerations

- **No long-lived secrets**: neither GPG keys nor PyPI tokens are
  stored. The Ansible Galaxy token is the one exception, and it is
  scoped to the `release` environment.
- **Audit trail**: all releases are logged in GitHub Actions and
  Sigstore's Rekor transparency log.
- **Multi-party approval**: required reviewers prevent unilateral
  releases.
- **Immutable provenance**: Sigstore attestations cryptographically link
  artifacts to the exact source commit.
