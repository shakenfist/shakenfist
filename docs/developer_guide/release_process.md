Shaken Fist's release process
=============================

Shaken Fist uses GitHub Actions for automated releases. The process uses
Sigstore for signing (no GPG keys required) and PyPI Trusted Publishers for
authentication (no API tokens required).

## Prerequisites

Before you can trigger a release, the following one-time setup must be
completed (see `RELEASE-SETUP.md` in the repository root for details):

1. PyPI Trusted Publisher configured for the repository
2. GitHub Environment named `release` with required reviewers
3. (Optional) Protected tag rules for `v*` tags

## Testing

We only release things which have passed CI testing, and preferably have had a
period running as the underlying cloud for the CI cluster as well. The first
half of that is enforced: the release workflow's `ci-gate` job refuses a tag
unless `functional-tests.yml` succeeded on the tagged commit (see
[The CI gate](#the-ci-gate) below). A hotfix goes through the merge queue like
any other change.

## Triggering a release

### Step 1: Determine the version number

Check the existing tags to find the previous version:

```bash
git tag | grep "^v" | sort -V | tail -5
```

### Step 2: Create and push the version tag

Tag a commit that is on `develop` and went through the merge queue, and wait
for its `functional-tests.yml` run in the queue to finish first.

```bash
git checkout develop  # or the appropriate branch
git pull
git tag v0.X.Y -m "Release v0.X.Y"
git push origin v0.X.Y
```

This triggers the release workflow but does **not** publish anything yet.

### Step 3: Approve the release

1. Go to the repository on GitHub
2. Navigate to **Actions** > **Release** (the running workflow)
3. The workflow will pause at the `sign-tag` job waiting for approval
4. Click **Review deployments**
5. Select the `release` environment and click **Approve and deploy**

### Step 4: Monitor the release

The workflow will:

1. Check that CI passed on the tagged commit (`ci-gate`)
2. Build the Python package, run `twine check` and the wheel contents check
   on it, and build the Ansible collection
3. Sign the release tag using Sigstore/gitsign
4. Generate attestations for the built artifacts
5. Publish the package to PyPI and the collection to Ansible Galaxy
6. Create a GitHub Release with the package files attached

You can monitor progress in the Actions tab. If any step fails, the workflow
stops and you can investigate the logs.

## The CI gate

`ci-gate` is the first job in `release.yml`, and both build jobs need it. It
uses
[`require-ci-success`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#require-ci-success)
to check that `functional-tests.yml` succeeded on the tagged commit. The run
that counts is the commit's merge queue run: a run started by hand, as
`pr-retest.yml` does with `workflow_dispatch`, does not. So a change merged
around the queue, by an administrator bypassing it, cannot be released until
a later commit has gone through the queue. How the gate decides is documented
with the action, and it has no override.

A gate failure means nothing was built, signed or published, so every failure
is recoverable. The release automation template's
[recovery table](https://github.com/shakenfist/development/blob/main/templates/release-automation/README.md#recovering-from-a-gate-failure)
says what to do for each cause. Usually that is moving the tag to a commit
that went through the queue. A queue run that fails, flaky or not, ejects its
entry, so the commit it built never reaches `develop` and re-running that run
cannot make any tag pass: re-queue the pull request and tag the commit that
merges. Re-running a queue run helps only when the tagged commit's run was
re-run after it merged and that later attempt failed, because the gate judges
each run at its latest attempt; then use "Re-run jobs" on it and re-run the
`ci-gate` job.

The wheel contents check in `build` is
[`check-dist`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#check-dist).
It fails if the wheel holds a test directory, anything under
`shakenfist/deploy/`, or nothing at all. The step after it,
`tools/check-wheel-data.py`, fails if the wheel lacks any
`shakenfist/data/*.yaml` file, which a deployed node reads at runtime. The
wheel ships the `shakenfist` packages and `shakenfist/data/*.yaml`, and
nothing under `shakenfist/tests/` or `shakenfist/deploy/`: the unit tests, the
Ansible collection and the functional CI suites are all used from a checkout.

Running `release.yml` by hand with `workflow_dispatch` skips the gate and the
publishing jobs, and only builds and checks the packages.

## What gets released

- **PyPI**: The `shakenfist` Python package
- **Ansible Galaxy**: The `shakenfist.shakenfist` collection
- **GitHub Releases**: The package files

### What the first Galaxy publish established

`publish-collection` was added on 2026-06-26 and only runs on a `v*` tag
push, so until the v0.8.0 attempt on 2026-12-08 it had never executed
(issue [#4613](https://github.com/shakenfist/shakenfist/issues/4613)).
That attempt got most of the way:

- **The token and the namespace work.** `ansible-galaxy` authenticated
  and uploaded the tarball, and Galaxy accepted both the `shakenfist`
  namespace and the plain `0.8.0` version string `build-collection.py`
  derives. `ANSIBLE_GALAXY_TOKEN` is a secret of the `release`
  environment, not a repository or organisation secret: look under
  Settings > Environments > release. The publish step refuses to run when
  it resolves empty, so a token moved to the wrong level fails with that
  sentence rather than with a 401.
- **Galaxy's *import* then rejected the collection**, with `Galaxy import
  process failed: No role readme found.` Uploading and importing are two
  steps, and `ansible-galaxy collection publish` reports success for the
  upload before polling the import, so the log says the collection "has
  been published" immediately above the error that means it was not. A
  failed import publishes nothing: no version appeared on Galaxy, and the
  same version could be uploaded again.
- **The cause was that no role had a `README.md`.** Galaxy's importer
  requires one in every role directory -- that exact name, and only
  `.md`. Nothing here checked for it: `ansible-galaxy` builds and
  installs such a collection happily, and ansible-lint has no such rule.

`tools/ci-test-collection-import.sh` closes that gap. It builds the
collection and runs `galaxy-importer`, the same package the Galaxy
service runs, over the tarball, so a collection Galaxy would reject now
fails in the `sanity_checks` job on a pull request instead of after a tag
has been signed. Run it by hand the same way:

```bash
tools/ci-test-collection-import.sh
```

Warnings do not fail it. A missing changelog and the collection's known
ansible-lint warnings are both expected, and Galaxy imports successfully
with them.

What is still unexercised is only the import *succeeding* against the
real service: the check reproduces the importer, not Galaxy's own
storage and indexing of an accepted collection.

## Verifying a release

### Verify the signed tag

Anyone can verify the release tag signature using gitsign:

```bash
git fetch --tags
gitsign verify \
    --certificate-identity-regexp='.*' \
    --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
    v0.X.Y
```

### Verify PyPI package attestation

PyPI shows attestation status on the package page under the "Provenance"
section. You can also verify locally:

```bash
pip download shakenfist==0.X.Y --no-deps
cosign verify-attestation \
    --certificate-identity-regexp='.*' \
    --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
    shakenfist-0.X.Y.tar.gz
```

## Troubleshooting

### `ci-gate` fails

- Nothing was published. Follow the recovery table linked from
  [The CI gate](#the-ci-gate) above.

### Workflow doesn't trigger

- Ensure the tag matches the pattern `v*` (e.g., `v0.8.0`, not `0.8.0`)
- Check that you pushed to the correct remote

### Approval not requested

- Verify the `release` environment exists in repository settings
- Check that required reviewers are configured

### PyPI publish fails

- `invalid-publisher: valid token, but no corresponding publisher`
  means PyPI has no trusted publisher matching this workflow. That is
  what the v0.8.0 attempt hit: the `shakenfist` project on PyPI already
  had releases, published by the legacy token-based process, but step 1
  of `RELEASE-SETUP.md` had never been done, so OIDC had nothing to
  match. Add the publisher with owner `shakenfist`, repository
  `shakenfist`, workflow `release.yml` and environment `release`, then
  re-run the failed jobs
- The failure annotation prints the claims the token actually carried.
  Compare them with the publisher's configuration rather than using them
  to create one, since a mismatch is as likely to be in the claims
- Nothing is uploaded when the token exchange fails, so the version is
  still free and a re-run is safe
- Ensure the workflow filename and environment name match exactly

### Ansible Galaxy publish fails

- `ANSIBLE_GALAXY_SERVER_GALAXY_TOKEN: ... is empty` means the secret did
  not resolve. It is an *environment* secret on `release`; check it is
  still there and that the job still declares `environment: release`
- A 401 or 403 from Galaxy means the token resolved but is not accepted:
  regenerate it from the Galaxy profile of an owner of the `shakenfist`
  namespace, and check that owner still owns it
- A rejected version usually means the tag was not a plain `v0.X.Y`.
  `tools/build-collection.py` converts the setuptools_scm version to
  semver, and a local build (`python3 tools/build-collection.py`) prints
  the collection version it would publish
- `Galaxy import process failed: <reason>` is the import, not the upload,
  and nothing was published despite the "has been published" line above
  it. Reproduce it locally with `tools/ci-test-collection-import.sh`,
  which runs the same importer; the fix is a code change, so it needs a
  new tag. See
  [What the first Galaxy publish established](#what-the-first-galaxy-publish-established)

### The GitHub release body

The release notes are written by hand, in `docs/release_notes/`, and
pasted into the release when it is created -- which is also what pushes
the tag and starts the workflow. So `github-release` always finds a
release that already has its body, and its only job is to attach the
built artifacts to it.

It must stay that way. `generate_release_notes` on this action does not
add to an existing body, it replaces it with GitHub's generated commit
list, so the input was removed: a re-run of a failed release would
otherwise have destroyed the curated notes. Do not add it back to attach
notes to a release created without any -- write them instead.

### Tag signing fails

- This usually indicates an issue with the Sigstore service or OIDC token
- Check the workflow logs for specific error messages
- Retry the workflow if it's a transient issue

## Rolling back a release

If a release needs to be rolled back:

1. **PyPI**: You cannot delete releases from PyPI, but you can yank them:
    - Go to pypi.org > Your project > Releases
    - Click the version and select "Yank"
    - Yanked versions won't be installed by default but remain available

2. **GitHub**: Delete the release and tag if needed:
    ```bash
    git push origin :refs/tags/v0.X.Y
    ```
    Then delete the release from the GitHub Releases page.

## Legacy process

The old `release.sh` script required a private VM with GPG keys and PyPI
credentials. This has been replaced by the GitHub Actions workflow which uses
keyless signing and OIDC authentication.
