# Developer Guide

## Prerequisites

- Python 3.10 or later
- `tox` for running tests and linting

## Project Layout

```
shakenfist_agent/
    main.py              # CLI entry point
    log.py               # Console logging
    commandline/
        daemon.py        # vsock listener and command handlers
    protos/
        agent.proto      # Protobuf definitions
        common.proto     # Shared protobuf definitions
        *_pb2.py         # Generated stubs (do not edit)
    tests/
        test_daemon.py   # Unit tests for the daemon
        test_main.py     # Unit tests for CLI logging setup
```

## Building

The project uses `pyproject.toml` with `setuptools_scm` for
version management. Versions are derived from git tags:

```bash
pip install -e .
```

## Running Tests

```bash
# Unit tests
tox -epy3

# Linting
tox -eflake8

# Coverage report
tox -ecover
```

## Continuous Integration

Pull requests to `develop`, and merge queue entries, run
`.github/workflows/functional-tests.yml`. Its `sanity_checks` job
(the source size ratchet, flake8, a dependency install check, unit
tests and coverage) runs on an ephemeral VM runner, so a `check_paths`
job skips it when a change touches nothing outside `docs/`. The
automated reviewer still runs on those pull requests. Commenting
`@shakenfist-bot please retest` re-runs the workflow by dispatch, which
always runs the full set.

Two bot commands are honoured on pull requests, from collaborators
with write access and on same-repository pull requests only:
`@shakenfist-bot please re-review` asks the automated reviewer for
another pass (`pr-re-review.yml`), and `@shakenfist-bot please retest`
re-runs the functional tests (`pr-retest.yml`). The comment addressing
bot that used to push fixes for review items has been retired fleet
wide, and its workflow removed; address review items by hand.

`.github/workflows/supply-chain.yml` scans the git history for leaked
credentials with gitleaks on every pull request, every push to
`develop` and weekly. It is deliberately not path filtered: a
credential in a documentation sample is still a credential. The scan
lives in `tools/gitleaks-scan.sh`, which also plants two credentials in
a scratch directory and fails unless gitleaks reports both, so a clean
result means "scanned and found nothing" rather than "could not find
anything". Run it locally with `tools/gitleaks-scan.sh`, or
`tools/gitleaks-scan.sh --gitleaks PATH` to use a specific binary; it
needs a full (not shallow) clone.

If the positive control fails while nothing in the repository changed,
the likely cause is a gitleaks upgrade (the job installs Debian's
package, which is not pinned) renaming or splitting one of the two rules
it expects, `github-pat` and `private-key`. The failure message lists
the rules that did fire; update the expected list in the script to
match, after checking that the new rule still catches the planted
credential.

The only required status checks on `develop` are "Can enqueue" and
"Can merge", which collect `functional-tests.yml`'s own jobs (see
Merging below). So a failing gitleaks or agent context job is visible
on the pull request but does not by itself block a merge.

The same workflow runs [skillsaw](https://skillsaw.org/) over the agent
context (`AGENTS.md` and anything else an agent is handed) by running
its pre-commit hook. `.pre-commit-config.yaml` carries that hook
alongside actionlint, shellcheck and the source size ratchet, so run
`pre-commit install` once per clone and `pre-commit run --all-files`
before proposing a change.

### Source size ratchet

A file that is already too long rarely got there in one pull request.
It grows a few dozen lines at a time, each landing reviewed on its own
merits, and none of them is the one that made it large. A review
scoped to a diff cannot see growth that only shows up across fifty
diffs, so `tools/source-size-ratchet.py` watches the totals instead.

Every tracked source file longer than 1,500 lines is listed in
`tools/source-size-baseline` with its current length. A listed file
may stay that long for ever. It may not grow, and no new file may
cross the line, unless the pull request that does it also raises or
adds that file's entry by hand -- a one-line diff a reviewer cannot
scroll past -- and says in its description why the file should grow
rather than split. Nothing here forces a split: a ratchet that pushed
files under a deadline would push them into splits at line numbers
rather than seams, which is worse than the long file.

Shrinking needs no edit. An entry higher than its file, or for a file
that is gone or back under the threshold, is noted and passes, so a
shrink is never a two-step dance. Run `python3 -I
tools/source-size-ratchet.py --update` when you want the baseline
tightened; it lowers entries and drops files, and never raises or adds
one. `--init length` is for adoption only -- run later it silently
accepts whatever has grown since, which is the drift the tool exists
to stop. A bare `--init` writes both baselines, so use the named form.

Not every long file is a review unit. The tool itself skips the
generated shapes that are nobody's review unit anywhere -- protobuf
stubs and minified bundles -- so this repository's `*_pb2.py` and
`*_pb2_grpc.py` need no help from us. Anything else generated or
vendored goes in an optional `tools/source-size-exclude`, one glob per
line, matched against the repository-relative path and anchored at the
repository root unlike `.gitignore`: `vendor/` excludes `vendor/x.py`
but not `sub/vendor/x.py`, for which write `*/vendor/`. A pattern
naming a directory excludes the whole tree beneath it. Give every line
a comment saying why that tree is not reviewed here. That file does
not exist in this repository yet. Reach for it rather than a baseline
entry when a file is machine output: the baseline is the conspicuous
escape hatch for hand-written source that is genuinely too long.

The baseline here is currently empty: no source file in this
repository is over the threshold, and the file is kept with its header
so the first one to cross the line finds the mechanism documented
where it will be edited.

The tool also ratchets line-comment blocks longer than 15 lines, as a
total and a longest block per file, against `tools/comment-block-baseline`
with exclusions in `tools/comment-block-exclude`, which holds the
`codeql-analysis.yml` and `source-size-ratchet.py` copies of
shakenfist/development templates, whose comments can only change in the
template. That half is enforced: lengthening a block, or adding one,
fails the run until the file's baseline entry is raised by hand, with
the reason in the pull request description. The baseline was written
from the tree as it stood on adoption and is a starting point rather
than an endorsement; `--update` lowers an entry after a block is
shortened. `--report` lists every oversize block, longest first, and
reads no baseline.

The script comes from `templates/source-size-ratchet/` in
shakenfist/development and is byte-identical to the copy there, which
is checked by that repository's daily consistency audit. Its threshold
is a constant rather than a flag so that one review of the template is
a review of every copy in the fleet: change it there and re-sync,
never in this copy. It runs both as a pre-commit hook and as a step of
`sanity_checks`, because the hook alone gates only commits made by
somebody who has hooks installed -- a branch pushed with `--no-verify`
would otherwise never be measured.

### Merging

Pull requests merge through a merge queue on `develop`, not with the
merge button directly. A pull request can be queued once its "Can
enqueue" check passes. The queue then runs `functional-tests.yml`
again on the commit it is about to merge, and merges only when "Can
merge" passes. That second run is the one a release counts (see
below), so a change merged around the queue, by an administrator
bypassing it, cannot be released until a later queue entry that
changes something outside `docs/` has gone through the queue. The gate
reads only the tagged commit's own runs, and a docs-only entry skips
`sanity_checks`, so its successful run would vouch for the bypassed
change without testing it. Both checks fail if any job failed, or was skipped for any
reason other than `check_paths` finding a docs-only change. A new job
in `functional-tests.yml` goes in the `needs:` of both.

The queue builds one entry at a time (`max_entries_to_build: 1` in the
`develop` ruleset). `functional-tests.yml`'s concurrency groups depend
on that: a queue run shares a group with whatever the queue builds
next, so that a superseded run is cancelled. Raising the setting would
make each entry cancel the one ahead of it, so revisit those groups
first.

Enqueueing a fork's pull request runs its version of the workflow on
the merge queue without the approval GitHub asks for on a fork's pull
request, so review the whole diff, and changes under `.github/` most
closely, before enqueueing it.

## Releasing

Pushing a `v*` tag triggers `release.yml`. Its jobs, in order:

1. `ci-gate` checks that `functional-tests.yml` succeeded on the tagged
   commit, in its merge queue run. A run started by hand, as
   `pr-retest.yml` does with `workflow_dispatch`, does not count. A
   queue run that fails, flaky or not, ejects its entry, so the commit
   it built never reaches `develop` and re-running that run cannot make
   any tag pass: re-queue the pull request and tag the commit that
   merges. Re-running a queue run helps only when the tagged commit's
   run was re-run after it merged and that later attempt failed,
   because the gate judges each run at its latest attempt; then use
   "Re-run jobs" on it. How the gate decides is documented with the
   action, as
   [`require-ci-success`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#require-ci-success).
   It has no override.
2. `build` builds the sdist and wheel, then runs `twine check` and
   [`check-dist`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#check-dist),
   which fails if the wheel holds a test directory. It runs only if the
   gate passed.
3. The publishing jobs wait for approval in the `release` environment,
   re-sign the tag with gitsign, and publish to PyPI with attestations.

So tag a commit that is on `develop` and went through the merge queue,
and wait for its `functional-tests.yml` run to finish first. A gate
failure means nothing was signed or published, so every failure is
recoverable: the template's
[recovery table](https://github.com/shakenfist/development/blob/main/templates/release-automation/README.md#recovering-from-a-gate-failure)
says what to do for each cause, which is usually moving the tag or
re-running CI and then the `ci-gate` job.

Running `release.yml` by hand with `workflow_dispatch` skips the gate
and the publishing jobs, and only builds and checks the packages.

The wheel ships the `shakenfist_agent` package and nothing else: the
tests, the `.proto` sources and `_copy_stubs.sh` stay in the checkout.
The version comes from the tag through setuptools_scm. The one-time
setup, and how to verify a release, are in `RELEASE-SETUP.md`.

## Adding a New Command

1. **Define the protobuf messages.** Add request and reply
   message types to `shakenfist_agent/protos/agent.proto`. Add
   the request to the `HypervisorToAgentCommand.request` oneof
   and the reply to `AgentToHypervisorCommand.reply`.

2. **Regenerate stubs.** The proto files and generated stubs are
   maintained in the main
   [shakenfist](https://github.com/shakenfist/shakenfist)
   repository. Use `_copy_stubs.sh` to sync them.

3. **Implement the handler.** Add a `_handle_<command>` method
   to `VSockAgentJob` in `commandline/daemon.py`. Use
   `self._send_responses()` to send the reply.

4. **Register the dispatch.** Add a `HasField` check for your
   new request type in `_attempt_decode()`.

5. **Write tests.** Add a test method to `DaemonAgentV2TestCase`
   in `tests/test_daemon.py`. Tests construct protobuf messages,
   serialize them into the job's buffer, call `_attempt_decode()`,
   and verify the mocked `_send_responses()` calls.

### Dependency updates

Renovate does not run from a workflow in this repository. It runs
centrally, from `shakenfist/development`'s fleet runner, over every
repository in the organisation, and `renovate.json` extends that
repository's `renovate-fleet` preset, which holds the shared policy: the
schedule, the 3-day `minimumReleaseAge`, automerge off, the pre-commit
manager and SHA pins for third-party actions. [The Renovate
audit](https://github.com/shakenfist/development/blob/main/docs/audits/renovate.md)
describes the runner, its cadence and the preset. What stays in this
repository's `renovate.json` is specific to it: the Python version
constraint, and a group which moves the gRPC packages together with a
widened version range. Do not add a per-repository Renovate workflow
back: two Renovate instances over one repository race on branch
creation.

## Dependencies

The agent runs inside guest VMs with minimal environments, so
the dependency list is kept deliberately small:

| Package | Purpose |
|---------|---------|
| click | CLI framework |
| distro | OS distribution detection |
| psutil | Boot time, I/O priority |
| symbolicmode | Symbolic chmod (e.g. `ugo+rw`) |
| setproctitle | Set process name in `ps` output |
| protobuf / grpcio | Protocol buffer serialization |

Several dependencies that were previously used (`linux-utils`,
`oslo.concurrency`, `shakenfist-utilities`) have been replaced
with lightweight inline implementations to reduce install size
and improve compatibility with newer Python versions.
