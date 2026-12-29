# Merging and releasing

How a change reaches `develop`, and how a release decides that a commit
on `develop` is fit to ship. [Testing](/components/hunkydory/testing/) covers what the checks
themselves run.

## The CI workflows

| Workflow | Runs on | What it does |
|----------|---------|--------------|
| `ci.yml` | Pull requests, merge queue entries, dispatch | The build, unit tests and Biome; the pre-commit hooks; the editor tests; the automated reviewer on pull requests; and the "Can enqueue" and "Can merge" checks the merge queue requires. |
| `secret-scan.yml` | Pull requests, merge queue entries, pushes to `develop`, dispatch | gitleaks over the history. |
| `codeql-analysis.yml` | Pull requests, merge queue entries, pushes, weekly | CodeQL. |
| `mermaid-lint.yml` | Pull requests and pushes to `develop` touching markdown, dispatch | Renders every mermaid diagram with the shared `shakenfist/actions/mermaid-lint` action. Advisory; see below. |
| `release.yml` | A `v*` tag, dispatch | The release, as below. |

On a pull request, `ci.yml`'s jobs skip a change that touches only review
marks, and skip a pull request from a fork altogether. The editor tests,
which run on an ephemeral VM rather than the static pool, also skip a change
that touches only review marks and `docs/`; the other jobs still run for
one, so that it gets its automated review. A merge queue entry skips
nothing.

## Merging

Pull requests merge through a merge queue on `develop`, not with the
merge button directly. A pull request can be queued once its "Can
enqueue" check passes. The queue then runs `ci.yml` again on the commit
it is about to merge, and merges only when "Can merge" passes, which
requires every job to have run and succeeded. That second run is the one
a release counts (see below), so a change merged around the queue, by an
administrator bypassing it, cannot be released until a later commit has
gone through the queue.

One thing does go around the queue routinely: `prune-reviews.yml` pushes
its daily "Prune and import review marks." commit straight to `develop` as
`shakenfist-bot`, which is why that bot stays on the ruleset's bypass list.
Those commits change only `REVIEWS.md` and the weAudit files under
`.vscode/`, and `ci.yml` does not run on them. The release gate steps
across exactly such a commit to its first parent, so a tag on one that sits
on top of a queue merge is judged by that merge's queue run.

A security fix goes through the queue like every other change, with no
bypass. Develop and review it in the security advisory's temporary private
fork, then copy the patch onto a branch of this repository and open an
ordinary pull request. A temporary private fork cannot open a pull request
here, and the advisory's own merge button pushes straight to `develop`,
around the queue: do not use it. Keep the advisory drafted and ready, enqueue
the pull request at the moment of disclosure, tag the resulting merge
commit, and publish the advisory as soon as the release is out. The fix is
public from the queue merge until then, so keep that window short. The gate
above is why a tag on a commit that did not come through the queue is
rejected.

The queue builds one entry at a time (`max_entries_to_build: 1` in the
`develop` ruleset). The concurrency groups in `ci.yml`,
`secret-scan.yml` and `codeql-analysis.yml` depend on that: a queue run
shares a group with whatever the queue builds next, so that a superseded
run is cancelled. Raising the setting would make each entry cancel the
one ahead of it, so revisit those groups first.

A new job in `ci.yml` goes in the `needs:` of both "Can enqueue" and
"Can merge", or the queue will merge without it.

Every required check in the `develop` ruleset is pinned to the GitHub
Actions app (`integration_id: 15368` in
`.github/exported-config/ruleset-develop-branch.json`), so a check run
with the same name from any other GitHub App installed on the repository
cannot satisfy it. A check made required later must be pinned the same
way.

`mermaid-lint.yml` is the deliberate exception, and is neither in those
`needs:` lists nor a required check. It runs only when markdown changes,
and a path-filtered workflow made required never reports on the pull
requests it filters out, so it would hold them in the queue forever. A red
"Mermaid lint" on a pull request blocks nothing automatically; fix it
before enqueueing anyway. The checker lives in shakenfist/actions and the
workflow calls it at `@main`; `tools/mermaid-lint.sh` runs the same checker
by hand from a `shakenfist/actions` clone beside this one. Both files are
byte-identical copies of shakenfist/development's `templates/mermaid-lint/`,
so change them there rather than here. Like `ci.yml`, the workflow skips a
pull request from a fork, and its checkout keeps no token.

Enqueueing a fork's pull request is the point at which its code first
runs here. On the pull request itself `ci.yml` skips a fork, but a merge
queue entry is not a pull request event: the queue builds the commit on a
branch of this repository, from the workflow files in that commit. So the
queued commit runs all of its own code -- workflows, `package-lock.json`,
the pre-commit config and the tests -- on the persistent static runners,
and it runs with this repository's secrets. Among them is
`DEPENDENCIES_TOKEN`, which `prune-reviews.yml` uses to push to `develop`
as `shakenfist-bot`, around the queue. A workflow the fork edits can also
ask for any `GITHUB_TOKEN` permission the repository allows. Treat a
fork's change under `.github/workflows/` as a request for those
credentials, and review the whole diff with that in mind before
enqueueing it; changes under `.github/` and `tools/` deserve the closest
reading.

## The source size ratchet

No tracked source file may grow past 1,500 lines unless the pull request
that grows it says so. `tools/source-size-ratchet.py`, a pre-commit hook and
so part of `ci.yml`'s pre-commit job, compares every source file with
`tools/source-size-baseline`, which lists each file over the threshold and
the length it started at. An entry is a floor, not a hard limit: a file may
grow up to 5% past it (truncated to whole lines) without an edit, and the
hook prints a note when it does. Nothing here is over the threshold yet, so
the baseline holds only its header.

A pull request that has a good reason to take a file past the line, or past
the headroom of one already listed, adds or raises its entry by hand and
says in its description why the file should grow rather than split.
Shrinking needs no edit; `python3 -I tools/source-size-ratchet.py --update` tightens the
baseline when you want it tidied.

The same script runs a second ratchet over comment blocks: a run of
line-comment lines with no code between them, longer than 15 lines. Its
baseline has no headroom and stays exact. It is `tools/comment-block-baseline`, which lists every file holding
such a block with the total length of its oversize blocks and the length of
its longest. Either number rising past its entry fails the hook, so
lengthening one of those comments, or adding a new one, is a hand edit to
the baseline with the reason in the pull request description. The baseline
is a starting point rather than an endorsement: rewriting a block to the
`comment-proportion` rule is welcome, and `--update` then tightens its
entry. `--report` lists the oversize blocks without judging them. Both
halves read an optional exclude file (`tools/source-size-exclude` and its
comment counterpart); this repository has neither. The script is a
byte-identical copy of shakenfist/development's
`templates/source-size-ratchet/`, whose README says what it counts and why,
so change it there rather than here.

## Dependency updates

Renovate proposes dependency updates, but no workflow in this repository
runs it. The fleet runner, `.github/workflows/renovate-fleet.yml` in
shakenfist/development, runs Renovate over every managed repository and is
dispatched about hourly by the conductor; the schedule, the automerge and
release-age policy, and the pre-commit manager all come from the
`renovate-fleet` preset that `renovate.json` extends. `renovate.json` itself
holds only what is particular to this repository: the note on `@vscode/vsce`
bumps and the custom manager for the node image digest in
`tools/container-image.sh`. The dependency dashboard issue is where a failed
preset lookup or an unresolvable dependency shows up, since there is no
longer a run in this repository's Actions tab to go red.

To run Renovate by hand, dispatch the fleet runner from shakenfist/development
with `autodiscover_filter` set to `shakenfist/hunkydory`, which limits the run
to this repository; its `dry_run` input previews without writing.

## Releasing

Pushing a `v*` tag triggers `release.yml`. Its first job, `ci-gate`,
checks that `ci.yml` succeeded on the tagged commit in its merge queue
run, and nothing is built or published unless it did. How the gate
decides is documented with the action, as
[`require-ci-success`](https://github.com/shakenfist/actions/blob/main/docs/actions.md#require-ci-success).
It has no override.

So tag the merge commit the queue made, after its `ci.yml` run has
finished. A run started by hand, as `pr-retest.yml` does with
`workflow_dispatch`, does not count. A queue run that fails, flaky or
not, ejects its entry, so the commit it built never reaches `develop`
and re-running that run cannot make any tag pass: re-queue the pull
request and tag the commit that merges. Re-running a queue run helps
only when the tagged commit's run was re-run after it merged and that
later attempt failed, because the gate judges each run at its latest
attempt; then use "Re-run jobs" on it, then re-run `ci-gate`. A gate
failure means nothing was published, so every failure is recoverable;
the template's
[recovery table](https://github.com/shakenfist/development/blob/main/templates/release-automation/README.md#recovering-from-a-gate-failure)
says what to do for each cause.

Running `release.yml` by hand with `workflow_dispatch` skips the gate
and the publishing jobs, and only builds the `.vsix`.

The one-time setup, the jobs after the gate, and how to cut a release
step by step are in
[RELEASE-SETUP.md](https://github.com/shakenfist/hunkydory/blob/develop/RELEASE-SETUP.md).
