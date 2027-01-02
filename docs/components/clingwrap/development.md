# Development

How changes reach `develop`, and how a release is cut from it.

## Running the tests

The unit tests live in `clingwrap/tests/` and run under stestr, which
`.stestr.conf` points at that directory:

```bash
tox -epy3
tox -eflake8
tox -ecover    # the same tests, with an HTML coverage report in cover/
```

`tox.ini` names `py3` rather than a versioned environment so that a bare
`tox` builds something on whatever interpreter a developer has. The floor
the package actually supports is in `pyproject.toml`'s `requires-python`,
and is 3.9 because clingwrap reads its built-in examples with
`importlib.resources.files()`.

Tests must not execute a gathered configuration: doing so runs shell
commands against the developer's own machine. The `--target` tests stop
`gather()` at the point where it parses the configuration it resolved,
which is far enough to cover resolution without collecting anything.

## Continuous integration

`functional-tests.yml` is the CI workflow. It runs on pull requests to
`develop`, on merge queue entries, and when dispatched by hand (which
is what the retest bot comment listed in `AGENTS.md` does, through
`pr-retest.yml`).
Its `sanity_checks` job lints with flake8, runs the unit tests, checks
the source files against the size baseline described below, and checks
that the dependencies in `pyproject.toml` install. On a pull request the
automated reviewer then runs, and the "Can enqueue" check collects the
result (it also runs on a dispatched run). On a merge queue entry the
"Can merge" check collects it instead.

`sanity_checks` runs on an ephemeral virtual machine, the expensive
runner pool, so a `check_paths` job decides first whether the change
touches anything the lane exercises. A pull request or queue entry
that only edits `docs/` skips `sanity_checks`, and the automated
reviewer with it. Because "Can enqueue" and "Can merge" are required
status checks, the filtering has to be a job rather than a
trigger-level `paths-ignore`: a required check in a filtered-out
workflow never reports at all, and a check that never reports blocks
the merge forever, while a skipped one satisfies it. Both gates
therefore treat a skipped need as satisfied.

That makes each gate's `needs:` list load bearing in a second way. A
job that skipped because something it depended on failed is reported
as `skipped` too, so a gate must directly name every job whose failure
should block it -- `check_paths` included -- rather than reaching it
through `sanity_checks`.

A dispatched run has no diff to filter, so `check_paths` defaults its
verdict to `true` and the lane runs.

### Fork pull requests

[MERGE-TEMPLATE.md](https://github.com/shakenfist/clingwrap/blob/develop/MERGE-TEMPLATE.md)
is the process for reviewing and merging one, and its Step 7 is what
this section is read for. The posture below says what approving a
fork's run releases; that step says what to read first.

Every lane this repository runs on a pull request runs on the
project's self-hosted runners; there is no GitHub-hosted pool here to
fall back on. What holds a fork's pull request is therefore not
anything in the workflow files but a repository setting: the Actions
contributor-approval policy is `all_external_contributors`, not the
default of first-time contributors only. Every run from somebody
without write access to this repository is created and then held at
`action_required` until a maintainer releases it, on every push rather
than once per contributor, so a contributor whose first pull request
was merged does not thereby clear the gate for the next one.

Read that as the cost it is. Releasing a held run is a maintainer
deciding to execute that contributor's code -- `tox.ini`, the
pre-commit configuration, anything under `tools/` -- on runners that
hold the key reaching the rest of the CI estate. Review the diff
before releasing it, and read changes under `.github/` and `tools/`
most closely.

Three jobs run a fork's own code once released: `sanity_checks` runs
its `tox.ini`, `supply-chain.yml`'s `agent-context` job runs its
`.pre-commit-config.yaml`, which chooses the repository, rev and entry
that execute, and that workflow's `gitleaks` job runs
`tools/gitleaks-scan.sh` from the checkout, which is where the refusal
to run against a branch-supplied `.gitleaksignore` also lives. None of
them carries a same-repository guard, and under this posture none
needs one: the gate stands in front of all of the jobs rather than
inside each of them. Two jobs do carry a guard anyway. `mermaid-lint.yml`'s `mermaid-lint`
has it as defence in depth behind the approval gate. `codeql-analysis.yml`'s
`analyze` has it for a firmer reason: autobuild would run a fork's build on
the shared static pool, which is not ephemeral like the virtual machines the
other jobs use. Each says so in the workflow. A guard is
not what a new job here has to meet; what it must not do is assume one
and rely on it.

Confirm the setting rather than assuming it:

```bash
gh api repos/shakenfist/clingwrap/actions/permissions/fork-pr-contributor-approval
```

It must report `all_external_contributors`; it was set to that on both
the repository and the `shakenfist` organization as of November 2026.
Reading it needs a credential with administrative access, which is why
no CI job can check it. If it is ever relaxed to
`first_time_contributors`, those three jobs need a same-repository
guard before anything else here is trusted. The
approval gate also stops at the merge queue, which is a separate
exposure described under [Merging](#merging).

`.github/fork-posture.json` records this posture as `approval` for the
fleet consistency audit, and points at this section; the
[audit spec](https://github.com/shakenfist/development/blob/main/docs/audits/fork-guards.md)
is the full statement of what each posture requires. Beside it,
`.github/fork-exposure.json` says of each of those jobs what it does
with the pull request's code -- whether it executes it, reads it as
data, or never checks it out -- which is what the approval screen
itself does not tell a maintainer. It covers every job in a workflow triggered by
`pull_request`; the merge-queue-only `can-merge` gate and the
`pr-re-review.yml` reviewer, which `pr-bot-trigger` refuses to run for a fork,
are outside it. A new job on a runner a pull request can reach needs an entry
there, and the entry is a sentence
about what the job does rather than a verdict on whether it is safe.

#### The Wave 0 scanners

`tools/wave0-scan.sh` is what a maintainer runs over a fork's branch
before deciding anything, and `tools/check-bidi.sh` is one of the
scanners it drives. Neither runs in CI, and that is the point: they
exist to be run *before* the approval click, over commits nothing has
yet trusted. MERGE-TEMPLATE.md's Step 2 is their documentation --
which scanners run, what each looks for, and why the unpinned gitleaks
binary makes the positive control rather than a version number the
thing that says the credential scan read anything.

Everything the scanner executes comes from the base branch and the
contributor's commits are only ever read, so it is invoked out of
`develop` rather than from whatever is checked out:

```bash
git fetch origin develop +pull/<NN>/head:pr<NN>-review
bash <(git show origin/develop:tools/wave0-scan.sh) pr<NN>-review
```

It needs GNU `grep`, `pre-commit`, `gitleaks`, `ssh-keygen` and
`python3`, and stops with an error rather than a finding when one is
missing -- a scanner that could not run must not read as a clean
branch.

`tools/check-bidi.sh` is also useful on its own, over the whole tree
or named files, and is a byte-for-byte copy of the version
shakenfist/occystrap, shakenfist/kerbside and shakenfist/client-python
carry. `tools/wave0-scan.sh` is not shared: each repository's copy
names its own control files and its own lanes, and the reasoning they
have in common lives in the shared blocks MERGE-TEMPLATE.md embeds.

### Source file size

Every tracked source file longer than 1,500 lines is listed in
`tools/source-size-baseline` with its current length, and
`tools/source-size-ratchet.py` fails when a listed file grows past its
entry plus 5% headroom, or when a file crosses the threshold with no
entry at all. The
script is a byte-for-byte copy of
`templates/source-size-ratchet/source-size-ratchet.py` in
shakenfist/development, so that one review of the template is a review
of every copy in the fleet: change it there and re-sync, never here.
Its threshold is a constant rather than a flag for the same reason.

What it is for is growth no single diff shows. A file that is already
too long rarely got there in one pull request -- it grows a few dozen
lines at a time, each landing reviewed on its own merits, and none of
them is the one that made it large -- so a review scoped to a diff
cannot see it. The baseline turns that drift into a decision. A listed
file may stay exactly as long as it is for ever. An entry is a floor
with 5% of headroom above it, so that two pull requests growing the same
file do not conflict over the baseline line. Growth inside the band is
reported as a note and does not fail, which means a reviewer will not
see it in the diff: it appears only in the `sanity_checks` log and in
verbose pre-commit output. Taking the file past its ceiling means
editing the baseline in the same pull request, which is a one-line diff
a reviewer cannot scroll past. The comment-block pass below takes no
headroom and is still exact.

So when a change takes an oversize file past its ceiling and has a good
reason to, raise that file's entry by hand to the new length and say in
the pull request description why the file should grow rather than split. A file newly
crossing the threshold is the same: add its line, sorted by path.
Shrinking needs no edit at all -- an entry higher than its file is not
a failure -- and `python3 -I tools/source-size-ratchet.py --update`
tightens the baseline when you want it tightened. It lowers entries and
drops files that fell under the threshold, and never raises an entry,
because that edit is the reviewable decision. Comments in the baseline
are not preserved when the tool rewrites it, which is why the reason
lives in the pull request description.

Nothing here forces a split: the ratchet only stops the numbers getting
worse. It was adopted while nothing in this repository was near the
threshold, so the baseline starts empty and the first file to approach
the line arrives with the mechanism already in place.

The hook in `.pre-commit-config.yaml` only gates commits made by
somebody who has pre-commit installed, which is not a merge, so
`sanity_checks` runs the script itself as well: a branch pushed with
`--no-verify` is still measured. The policy half of this -- what to ask
of a long file, and why splitting at a line number rather than a seam
is worse than not splitting -- is the `source-file-size` block in
shakenfist/development's `templates/shared-blocks/`.

### Comment blocks

The same script, in the same read, ratchets comment blocks. A comment
block is a run of full-line comments with no code line between them;
blank lines neither end a block nor count towards it. A line is a
comment line when, after its indent, it begins with its file's marker
-- `#` for shell, Python, YAML, TOML and `.cfg`, `//` but not a `///` or
`//!` doc comment, though a `////` ruler is a comment, for the C family, Go, Rust and the JavaScript family -- and a
first line beginning `#!` is a shebang rather than a comment. A block
over 15 lines is oversize.

So the comment pass reads configuration and workflows that the length
pass does not, and in this repository that is nearly all of what it
finds: the eight entries in `tools/comment-block-baseline` are six of
the workflows under `.github/` and two of the shell scripts in
`tools/`, whose comments carry the reasoning for CI decisions that a
diff cannot explain. The other files have no block over the threshold,
so they have no entry. Each entry is two numbers, the total length of the file's
oversize blocks and the length of its longest, and either rising past
its entry fails, so one block cannot grow by another paying for it.

Growing a block is the same hand edit as growing a long file: raise
the number in the baseline in the same pull request and say in the
description why the block should stay that long. Shrinking needs no
edit, and `--update` tightens this baseline alongside the other one.
`python3 -I tools/source-size-ratchet.py --report` lists every
oversize block as `<path>:<line> <length>`, longest first, reading
neither baseline.

The detector matches bytes at the start of a line and parses nothing
else, so a `#` line inside a heredoc or a YAML block scalar counts
though it may not be a comment. Inside a workflow's `run: |` those
lines are shell comments and the count is right; a heredoc writing a
configuration file is the case where it is not. A false positive is
stable rather than surprising, because the baseline was written by the
same detector and already holds the block. The policy half -- when a
long comment block wants a reason, and when its measurements belong in
`docs/` behind a pointer instead -- is the `comment-proportion` block
in shakenfist/development's `templates/shared-blocks/`.

### Mermaid diagrams

Mermaid fails at render time, not at commit time: a diagram with a
syntax error commits cleanly, passes every other linter, and then
shows an error box on GitHub and nothing at all on a mkdocs site.
`mermaid-lint.yml` closes that gap by rendering every tracked markdown
file that contains a `mermaid` fence, through
`shakenfist/actions/mermaid-lint@main`. Run the same check locally:

```bash
tools/mermaid-lint.sh                 # every tracked markdown file
tools/mermaid-lint.sh ARCHITECTURE.md # just this one
```

`tools/mermaid-lint.sh` is a wrapper rather than the checker. It looks
for a `shakenfist/actions` clone -- wherever `SHAKENFIST_ACTIONS`
points, then beside this repository, then `~/src/shakenfist/actions`
-- and runs `tools/mermaid-lint.sh` from there, which is the same code
the composite action runs in CI, so a local pass and a green lane mean
the same thing. With no clone to be found it exits non-zero and prints
the paths it searched. There is therefore no copy of the checker here
to keep in step: the repository carries its own choices only, which
are the workflow's path filter and, if it ever needs one,
`tools/mermaid-lint-exclude`.

The checker wants bash 4.4 or newer, for `mapfile -d`, and GNU
coreutils, for `realpath --relative-to`: the Debian 13 runner CI uses,
in other words. On macOS the stock bash is 3.2 and `realpath` is BSD's,
so it fails partway through with an error from the shell rather than
one of its own explanatory refusals. Use a container or a Linux host
there. It also needs docker, which is why it is not a pre-commit hook.

Both files are copies of `templates/mermaid-lint/` in
shakenfist/development and are synced from there rather than edited
here. The job needs a docker daemon, so it runs on a
`debian-13-docker` runner rather than a static one, and that label is
listed in `.github/actionlint.yaml`.

The lane is path-filtered to markdown and so is deliberately not a
required status check: a required check in a path-filtered workflow
never reports on the pull requests it filters out, and a check that
never reports blocks the merge forever. It is the one job that can
show red on a pull request without appearing in "Can enqueue" or "Can
merge". Check it by eye before merging a diagram change.

### Content scanning

`supply-chain.yml` scans the repository's own content rather than
testing it, and so is a workflow of its own. Its `gitleaks` job runs
`tools/gitleaks-scan.sh`, which scans every commit reachable from
`HEAD` -- on a pull request that is the branch under test plus all of
`develop` -- and fails if gitleaks reports anything. A secret committed
and then reverted is still in the history and still needs rotating, so
the checkout is a full one and the script refuses a shallow clone
rather than reporting a clean history it never read.

The script commits a GitHub token and an SSH private key to a scratch
git repository first and fails unless gitleaks reports both. A scanner
that finds nothing is otherwise indistinguishable from a scanner that
cannot find anything: a rule set that changed shape between releases,
or an allowlist grown wide enough to forgive everything. Green means
"scanned and found nothing", not "did nothing".

The control is a git repository, scanned with the same
`--log-opts="HEAD"` invocation as the real scan, rather than a
`--no-git` directory walk. Directory and history scanning are separate
code paths in gitleaks, so a directory-mode control would stay green
while the history scan read nothing -- and history is the mode this job
exists for. Run it locally the same way CI does:

```bash
tools/gitleaks-scan.sh
```

Its `agent-context` job lints `AGENTS.md` and anything under
`.claude/` with [skillsaw](https://skillsaw.org/), looking for
malformed structure, smuggled unicode and pasted credentials. It runs
the `skillsaw` pre-commit hook rather than invoking skillsaw directly,
so `.pre-commit-config.yaml`'s `rev` is the only place the version is
written down -- skillsaw's rule set moves between releases, and
renovate's pre-commit manager bumps the hook on its own, so a second
pin in the workflow would drift without anyone choosing it. It runs in
CI as well as in pre-commit because a hook can be skipped with
`--no-verify`, or by a clone that never ran `pre-commit install`.

The workflow is deliberately not path-filtered, unlike
`functional-tests.yml`. A credential pasted into a code sample is a
credential, and the one real secret this fleet's scanning has found was
published in a user guide; a document is also exactly where an
instruction aimed at an agent would be hidden, which is why the agent
context lint lives here rather than in `sanity_checks`. The workflow
backs no required status check, which is why it also runs on pushes to
`develop`: a commit that reached the branch without a pull request
would otherwise never be scanned. The weekly cron catches a rule set
that drifted under an unchanging tree.

### Dependency updates

Renovate runs this repository, but not from this repository. There is
no `renovate.yml` here: a single fleet runner in
[shakenfist/development](https://github.com/shakenfist/development)
works over every managed repository in one pass, and discovers this one
because `renovate.json` exists at the root. A copy of the workflow here
would race it -- two Renovate instances over one repository produce
duplicate or half-written pull requests -- so the copy this repository
used to carry was deleted rather than disabled.

`renovate.json` is almost empty, and deliberately so. It extends
`local>shakenfist/development:renovate-fleet`, the preset that carries
the whole fleet policy: the author and assignee, the dependency
dashboard, the three day `minimumReleaseAge`, rollback pull requests,
the `pre-commit` manager that bumps the hook revisions above, action
digest pinning and the custom manager that keeps a `# renovate:`
version comment in step with the pin beside it, the Saturday cadence
for ordinary updates and the monthly one for majors and CI tooling, and
the rule that merges nothing automatically. A policy copied into every
repository only reaches the ones somebody re-syncs; extended, a change
to it reaches the fleet at once.

What stays here is what only this repository needs. `constraints.python`
matches `requires-python` in `pyproject.toml`, so no update is proposed
that the oldest supported Python cannot install. The `packageRules`
entry widening grpc ranges matches nothing today -- the dependencies are
`oslo.concurrency`, `click` and `pyyaml` -- and is kept against
clingwrap taking a grpc dependency again rather than as a live example:
a client installed across many distributions wants the floor of a `>=`
constraint left alone, because a raised floor or an exact pin sends pip
to a source build on the Pythons that have no wheels for older releases.

Nothing else belongs at the top level of that file. Renovate resolves a
repository's own keys after the presets it extends, so a top-level key
the preset also sets replaces the preset's value outright -- the
configuration still validates, Renovate still runs, and the fleet
policy simply stops applying here with nothing to show it. A difference
this repository genuinely needs goes in a `packageRules` entry scoped
to what it is about, which Renovate appends to the preset's rules
instead of replacing them. The
[audit spec](https://github.com/shakenfist/development/blob/main/docs/audits/renovate.md)
is the full statement of both the runner and the preset.

## Review tracking

Every source file here is also subject to periodic whole-file human
review -- somebody reading it start to finish, looking for the
inconsistencies that accumulate over years of incremental change.
Pull request review only ever sees a delta, and the consistency
audits only ever see mechanical drift, so neither catches a function
that no longer matches the documentation beside it.

`REVIEWS.md` reports how many in-scope files currently carry a review.
It is generated: run `./tools/review-tracking.sh regen` rather than
editing it, and the same wrapper's `status` and `next` subcommands say
what is stale and what to read next. The wrapper needs a local clone of
shakenfist/development, which it finds through
`$SHAKENFIST_DEVELOPMENT`, a sibling `../development`, or
`~/src/shakenfist/development`.

What is in scope is `.vscode/review-scope.toml`, and that file is the
one piece of this machinery that is a decision rather than a copy: it
says which files a reviewer is expected to read and gives a reason for
every exclusion. A pull request that narrows it therefore gets the full
CI treatment, unlike one that only moves review marks around --
`functional-tests.yml`'s `check_paths` filter drops `REVIEWS.md` and
the two weAudit state files (`.vscode/*.weaudit` and
`.vscode/*.weaudit-shas.json`), and deliberately not the scope config.

A review mark is a signed commit binding the reviewer, the date and the
reviewed file's blob SHA, so a file that changes afterwards loses its
mark automatically. `prune-reviews.yml` does that pruning on every push
to `develop` and once a day, and in the same run imports
shakenfist/development's own reviews of the template files copied from
there -- `tools/source-size-ratchet.py` and the workflows taken
verbatim from that repository are read once there rather than again in
each of the dozen repositories carrying an identical copy. That is why
those copies must stay byte-identical: a copy that drifts is this
repository's own file again, and nobody has read it.

The workflow and the two scripts under `tools/` are byte-for-byte
copies of
[`templates/review-tracking`](https://github.com/shakenfist/development/tree/main/templates/review-tracking);
change them there and re-sync. The design, the adoption steps and the
GitHub-side configuration the workflow needs -- the `review-marks`
environment and, because `develop`'s ruleset requires a pull request,
the `shakenfist-review-marks` App and its bypass -- are in
shakenfist/development's
[code review tracking](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md).

## Merging

Pull requests merge through a merge queue on `develop`, not with the
merge button directly. A pull request can be queued once its "Can
enqueue" check passes. The queue then runs `functional-tests.yml`
again on the commit it is about to merge, and merges only when "Can
merge" passes. That second run is the one a release counts (see
below), so a change merged around the queue, by an administrator
bypassing it, cannot be released until a later commit has gone
through the queue.

The queue builds one entry at a time (`max_entries_to_build: 1` in the
`develop` ruleset). `functional-tests.yml`'s concurrency groups depend
on that: a queue run shares a group with whatever the queue builds
next, so that a superseded run is cancelled. Raising the setting would
make each entry cancel the one ahead of it, so revisit those groups
first.

A new job in `functional-tests.yml` goes in the `needs:` of both "Can
enqueue" and "Can merge", or the queue will merge without it. The
automated reviewer stays out of both, because it is advisory. A new
job on a `vm` runner also belongs behind `check_paths`; one that reads
the repository's prose -- a content scanner, a documentation check --
belongs in `supply-chain.yml` instead, where nothing filters it.

Enqueueing a fork's pull request is the point at which its code runs
unreviewed by GitHub's approval setting, which does not apply to merge
queue runs: the gate described under
[Fork pull requests](#fork-pull-requests) covers the pull request's
own runs and nothing the queue starts. A queued commit runs all of its
own code -- workflows, `tools/` scripts, `tox.ini` and packaging -- on
the project's self-hosted runners. Review the whole diff with that in
mind before enqueueing it, and read changes under `.github/` and
`tools/` most closely. Step 8 of
[MERGE-TEMPLATE.md](https://github.com/shakenfist/clingwrap/blob/develop/MERGE-TEMPLATE.md)
treats enqueueing a fork's pull request as a decision of its own for
that reason, separate from the approval given in its Step 7.

## Releasing

Pushing a `v*` tag triggers `release.yml`. Its jobs, in order:

1. `ci-gate` checks that `functional-tests.yml` succeeded on the
   tagged commit, in its merge queue run. A run started by hand, as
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
   which fails if the wheel holds a test directory or nothing at all.
   It runs only if the gate passed.
3. The publishing jobs wait for approval in the `release`
   environment, re-sign the tag with gitsign, publish to PyPI with
   attestations, and create a GitHub release.

So tag a commit that is on `develop` and went through the merge
queue, and wait for its `functional-tests.yml` run to finish first. A
gate failure means nothing was signed or published, so every failure
is recoverable: the template's
[recovery table](https://github.com/shakenfist/development/blob/main/templates/release-automation/README.md#recovering-from-a-gate-failure)
says what to do for each cause, which is usually moving the tag or
re-running CI and then the `ci-gate` job.

Running `release.yml` by hand with `workflow_dispatch` skips the gate
and the publishing jobs, and only builds and checks the packages.

The version comes from the tag through setuptools_scm. The one-time
setup, and how to verify a release, are in
[RELEASE-SETUP.md](https://github.com/shakenfist/clingwrap/blob/develop/RELEASE-SETUP.md).

## Packaging

The wheel ships the `clingwrap` package and the example configurations
in `clingwrap/examples/*.cwd`, which `clingwrap gather --target <name>`
loads by name. `include-package-data` is off in `pyproject.toml`, so
any other data file the code needs at runtime has to be listed under
`[tool.setuptools.package-data]`, or it will be missing from the wheel.

## Documentation link conventions

`README.md`'s links to other files in this repository are absolute
`https://github.com/shakenfist/clingwrap/blob/develop/...` URLs.
Everything else -- `AGENTS.md`, `ARCHITECTURE.md`, the pages under
`docs/` -- uses relative links.

The split is not an oversight. `pyproject.toml` sets `readme =
"README.md"`, so README is the PyPI long description, and PyPI renders
it on a page where a relative link resolves against `pypi.org` and
404s. No other file in the repository is published anywhere but GitHub,
where relative links are the ones that survive a fork, a rename and a
tag.

`develop` rather than a tag because it is this repository's default
branch, so those links show the current documentation. A reader of a
released sdist therefore follows them to documentation newer than their
copy, which is the right trade for a link in a PyPI description: the
alternative is a link into a tag that will eventually describe
behaviour nobody runs any more.
