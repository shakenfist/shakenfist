# Reading the development repository

An order to read this repository's code in, and what to look at in
each file. It is for someone who knows Python and has worked on a CI
pipeline before, and who has not read this repository. There is no
application code here: everything is automation that measures other
Shaken Fist repositories and keeps their infrastructure in step. So
the reading starts with what is being measured and why, then follows
one audit run from its entry point to the issue it files, and ends
with the fleet tools, the templates and the tests.

Each entry says what a file is for, its main classes and functions,
what to look at closely, and what to read beside it. "Look at" is the
part worth slowing down for: the invariants a file keeps, and the
places where a mistake would be subtle rather than loud. A quiet
failure is this repository's characteristic bug -- it runs unattended
once a week against two dozen repositories, and a check that stops
measuring looks exactly like a check that passes.

**Using it with the review tooling.** This repository is adopted into
whole-codebase review tracking, but `tools/review-tracking.sh next`
offers files at random here rather than in the order below:
`.vscode/review-scope.toml` has no `order` key, and its include list
is extension globs rather than an ordered list of files. Use this
guide for reading and `next` for reviewing; they are not the same
queue.

## Conventions that hold everywhere

Worth knowing before the first file, because most of them are
load-bearing rather than stylistic:

- **Standard library only.** The audit scripts import nothing that is
  not in the Python standard library. There is no PyYAML, so every
  workflow, pre-commit config and `pyproject.toml` is read line by
  line. That is partly a dependency decision -- a bare `pip install`
  meeting PEP 668 stopped the fleet's audits for a day in August 2026
  -- and partly a correctness one: several criteria are about what a
  file *says* rather than what it means, such as whether a marker
  comment sits on the right line, and a parse would throw that away.
  The runtime dependencies are the `git` and `gh` CLIs, a pinned
  `skillsaw`, and HTTPS egress to mach33labs.com for one criterion.
- **Nothing is type annotated**, and new code here does not start.
  `PUSH-AUDIT.md` says why under *2a. Code quality*.
- **Python wraps at 120 characters**, configured in `.flake8`, with
  single quotes everywhere but docstrings.
- **A check never guesses.** The result vocabulary is four words and
  they are not interchangeable: `pass`, `fail`, `not_applicable` and
  `error`. `fail` files an issue on the audited repository, and
  `not_applicable` closes one, so a check whose own tooling broke
  must report `error` -- never `fail`, which files an issue about our
  outage, and never `not_applicable`, which closes a real one.
- **Issue titles are an interface.** Filing and closing are
  idempotent on the title, so renaming one orphans every open issue
  for that criterion across the fleet. `scripts/tests/test_metadata.py`
  freezes them all for that reason.
- **Generated content is fenced.** `docs/audits/compliance.md` is the
  one generated file in `docs/`, written between
  `consistency-audit` markers. Criteria that judge prose blank the
  marked region first, so the audit never judges a table the audit
  itself produced.
- **A criterion spans six files**: its `Check` subclass, its line in
  the registry, its tests, its specification under `docs/audits/`, a
  line in that directory's index, and its frozen metadata in
  `test_metadata.py`. *Adding a criterion* in
  [`consistency-audits.md`](/components/development/consistency-audits/) lists them with
  the test that catches each omission.

## How a run travels

One scheduled audit, end to end, is the shape most of the code below
hangs off.

`.github/workflows/consistency-audit.yml` starts a matrix job per
target repository. Each clones its repository filtered of blobs --
filtered rather than shallow, so that the history of the plan index
is readable for the retirement criterion -- and runs
`scripts/audit-check.py` against the clone. That entry point builds a
`Repo` for the checkout, walks `CHECKS` from `audit/registry.py`,
asks each criterion whether it `applies()` before asking it to
`run()`, and prints one JSON document: a status and a details string
per criterion, in registry order. The job uploads it as an artifact.

Then three things read those artifacts, and nothing reads back.
`scripts/audit-manage-issues.py` files a `consistency`-labelled issue
on each target repository for every failing check and closes the
issues for checks that now pass or no longer apply.
`scripts/audit-update-docs.py` regenerates the compliance tables, and
a separate job pushes them to `main` as a GitHub App, because the
pull-request ruleset on `main` admits that App as a bypass and
`GITHUB_TOKEN` cannot be. `scripts/audit-raised.py` fails the run if
any check reported `error`, except a tool failure the raise site marked
transient. On failure a reporting job files an
`audit-failure` issue here, because while the pipeline is down the
tables keep showing the previous run's verdicts -- a broken audit
looks like a healthy one.

Data flows one way: a clone produces JSON, JSON produces issues and
tables. That is why the tables can be regenerated wholesale, and why
the JSON's exact bytes matter enough to have a regression net of
their own.

## Orientation

Read these before any code. They are short, and the code assumes
them.

### `README.md`

The pitch and the curated index into `docs/`. Note what it claims the
repository is: documentation, audit specifications and the automation
that enforces them, with no application code. Its template list is
the inventory of what the fleet copies from here.

### `ARCHITECTURE.md`

The map. Its layout section says where each piece lives, and its
"consistency audit pipeline" section is the long form of the
walk-through above. Read its account of `scripts/audit/` closely --
it names each module's job, and the entries below assume you have
seen it.

### `AGENTS.md`

The conventions an agent cannot infer by reading the code: the six
files a criterion spans, the status vocabulary, why the compliance
tables are never hand-edited, and the `--dry-run` that
`audit-manage-issues.py` needs when run by hand. Without it, it files
and closes real issues fleet-wide.

### `docs/consistency-audits.md`

The reference, and the one document to keep open for everything that
follows. The two-layer table at its head -- specification for people,
check for the runner -- is the distinction the whole of `scripts/`
rests on, including the deliberate permission for a check to be
narrower than its specification. *Adding a criterion*, *Testing a
change* and *What each status means* are the three sections you will
come back to.

### `docs/audits/README.md`

The index of criteria, and the authoritative statement of which
repositories are in scope, excluded, or measured for part of the set.
`audit/scope.py` parses this file, so its prose is structure as well
as documentation.

### `docs/audits/<criterion>.md`

Not to be read in order, and not to be read all at once: there are
dozens. Read one when you reach the check that implements it. The
shape is always the same -- *What we check*, why the rule exists,
what it does not cover, the template that implements it. The
specification is where a rule explains itself; it is also, often, the
only place a judgment call is recorded.

## The checker's frame

Four files carry the structure every criterion is written against.
Read them in this order, and the checks afterwards become variations
on one theme.

### `scripts/audit-check.py`

The entry point, and deliberately thin: `run_all_checks()` and
`main()` over the package beside it. Look at how little is here. It
used to hold a `check_calls()` table of functions, and the comment
trail in `registry.py` is about the migration off it.

### `scripts/audit/check.py`

The `Check` base class and the vocabulary of a result. A criterion
declares what it *is* -- `id`, `spec`, `template` and
`issue_title` -- as class attributes, then tests applicability in
`applies()` and measures in `run()`. Results come
back through `ok()`, `fail()`, `skip()` and `unreadable()` rather
than hand-built dicts, so the id cannot drift from the class that
produced it; before that, the id was a string literal repeated up to
nine times per check.

Look at `ToolFailure` and `run_tool()`. `ToolFailure` is the reason
the status vocabulary has four words instead of three: it is how a
check says "my own tooling broke, so I have no verdict", and
`registry.run_check()` turns it into `error`. A GitHub API error, a
`git ls-files` that could not answer, a failed clone and a subprocess
timeout all arrive here.

### `scripts/audit/registry.py`

`CHECKS`: what runs, and the order it runs in. A check absent from
this list does not run, and a check present in it needs nothing
registered anywhere else -- `audit_common` derives its tables from
here rather than repeating them.

Look at why entries are appended rather than reshuffled: the order of
`CHECKS` is the order of the results JSON, which is a published
artifact whose ordering is part of its bytes. Then read
`run_check()`, which is the boundary that makes one raising check
cost one criterion rather than the whole repository, and `run_all()`,
which reports a check outside a repository's `only_checks` scope as
`not_applicable` instead of omitting it -- an omitted check renders
as `unknown`, and out of scope is a decision rather than a
measurement we failed to take.

### `scripts/audit/repo.py`

`Repo`, the checkout under audit: its path, its identity, its
detected properties, with the workflow listing cached. It replaced a
`(repo_path, props, repo_name, org)` tuple threaded through every
check signature.

Look hardest at `read()`, and at `path_is_within()` and
`read_within()` beside it. Every read of an audited checkout goes
through one guarded open that refuses a symlink out of the clone, a
directory, and an oversize file -- so a criterion cannot be pointed
outside the repository it is auditing by a repository that wants to
be. `scripts/tests/test_containment.py` fails on any other way of
opening a file in the package, which is what keeps the guarantee
true as checks are added. The caching is not premature: `workflows()`
had fourteen callers and there were forty-one separate `open()`
sites, so one audit re-read every workflow a dozen times.

Then `REPO_OVERRIDES`: the handful of properties that cannot be
detected from a clone, and the place a repository is narrowed to a
subset of criteria. Scope is otherwise all-or-nothing -- in the
matrix means every criterion applies.

## The seams

Two modules stand between the criteria and the world outside the
clone. Read them together; they are the same idea twice.

### `scripts/audit/github.py`

The seam in front of `gh`, for the criteria that read what a clone
cannot hold: the default branch, security features, merge queue
rules, run history, organisation membership. `GitHubClient` is the
interface, `GhCli` the real thing, `FakeGitHub` the scripted client
the tests substitute, and `RecordingGitHubClient` the one that
captures a real run's answers and replays them. That recorder is what
lets a snapshot taken before a change and one taken after it be
compared without the network moving underneath them.

Look at `environment_without_credentials()` and
`pull_request_provenance_args()`: what is deliberately kept out of
the subprocess environment, and how a pull request's head repository
is established.

### `scripts/audit/web.py`

The same shape for plain HTTP, for the one criterion that reads
mach33labs.com. `WebResponse`, `WebClient`, `HttpWeb`, `FakeWeb`, and
an `answer()` that is either a 200 or a transient `ToolFailure`. Note
that `FakeWeb` answers 404 for an unscripted URL -- that is what a
test sees when it forgot to script one. There is no recorder yet.

## Reading the checkout

The primitives the criteria are built from, under
`scripts/audit/`. Skim these; come back when a check you are reading
calls one.

- **`files.py`** -- the file-reading vocabulary:
  `check_file_contains()`, `file_mentions()`, `file_matches()`,
  `iter_docs_markdown_files()`, `tracked_paths()` and
  `outside_marked_section()`. Everything that reads goes through
  `Repo.read`; `tracked_paths()` asks `git` rather than the
  filesystem, which is why it takes a path.
- **`plan_files.py`** -- finding the plans an index names, with
  `plan_path_is_contained()` proving each path is inside the clone
  first. A repository can commit a link pointing anywhere on the
  runner.
- **`markers.py`** -- eleven lines, and worth reading for the reason
  in its docstring. The generated-content markers are defined here
  rather than beside their writer or their readers, because a writer
  and a reader that disagreed about a marker once silently exempted
  half of two plan files from review.
- **`scope.py`** -- the single parse of the three places that state
  audit scope: the workflow matrix, and the in-scope and excluded
  lists in `docs/audits/README.md`. Look at `ScopeParseError`, raised
  rather than returned so that a parse which overran its list cannot
  be mistaken for a list. Read by the `scope-coverage` criterion and
  by the test that holds all three statements to each other.

## Parsing text

`scripts/audit/text/` is the most testable code in the repository and
stays plain functions for that reason. Read `workflows.py` and
`markdown.py` properly; the rest on demand.

### `text/workflows.py`

Workflow YAML read line by line: `workflow_job_blocks()`,
`steps_region()`, `step_uses()`, `job_needs()`, `job_level_keys()`,
`concurrency_block()`, the runner-label family
(`split_runner_labels()`, `literal_runner_labels()`,
`is_bound_runner_value()`) and the trigger patterns. The largest file
in `scripts/audit/text/`, and the one most criteria reach through.

Look at `split_outside_expressions()` and `strip_trailing_comment()`:
splitting YAML without splitting inside a `${{ }}` expression is
where a line-based reader earns or loses its correctness. Read
`scripts/tests/test_workflows.py` beside it.

### `text/markdown.py`

Headings, links, fences and generated regions. `iter_fence_roles()`
and `iter_lines_outside_fences()` are the reason a documented command
containing `[x](y)` is not treated as a link;
`blank_generated_blocks()` is how a prose criterion avoids judging
the compliance tables. `link_target()` and
`link_target_is_relative()` are what the two link criteria share.

### The rest of `text/`

- **`shared_blocks.py`** -- `normalize_block()`,
  `extract_shared_blocks()`, `load_canonical_block()` and
  `validate_shared_blocks()`: the canonical passages this repository
  ships to the fleet, matched verbatim against the copies in each
  repository's `PUSH-AUDIT.md`, `PLAN-TEMPLATE.md` and live plans.
  Read `templates/shared-blocks/README.md` beside it. The comparison
  is exact, which is why a block is copied by script and never
  retyped.
- **`plan_index.py`** and **`plan_phases.py`** -- what a plan index
  says, and what a plan's own structure says. `plan_phases()` reads a
  plan written as table rows, as headings, or as both, because plans
  in the fleet are written all three ways.
- **`python_source.py`** and **`rust_source.py`** -- masking comments
  and string literals so a pattern matches code rather than prose
  about code. Neither is a parse: the audit reads checkouts of
  repositories at arbitrary commits, in languages whose toolchain is
  not installed on the runner. Look at how `rust_source.py` tells a
  char literal from a lifetime, and at raw strings with any number of
  hashes.
- **`pre_commit.py`**, **`release_jobs.py`**, **`fork_jobs.py`**,
  **`patterns.py`** -- one shape each: two pre-commit YAML layouts
  read by one scanner; a release workflow's job graph, gates and
  permissions; what a fork's pull request reaches; and
  `bounded_search()`, which runs a regular expression an audited
  repository wrote without letting it run away.

## The criteria

`scripts/audit/checks/` holds the criteria, grouped the way their
specifications are. There is no need to read all of them. Read
`docs_content.py` and `review.py` in full, skim the rest, and read
any one beside its specification in `docs/audits/`.

Each module's docstring states the family's question in a sentence or
two, and those docstrings are the fastest way to find your way
around:

| Module | The question it answers |
|--------|-------------------------|
| `llm_docs.py` | Do `AGENTS.md` and `ARCHITECTURE.md` exist, carry a vendor-neutral name, and say what only they can say? |
| `docs_content.py` | What is `README.md` for, where do its links point, how are diagrams drawn, and is there a guide to reading the code at all? |
| `plans.py`, `plan_audit_phase.py`, `plan_blocks.py`, `plan_references.py`, `plan_retirement.py` | Is the plan index honest, does a master plan end in a push audit, are a live plan's shared blocks current, does documentation cite plans it should not, and are finished plans retired? |
| `required_blocks.py` | Do `PUSH-AUDIT.md` and `PLAN-TEMPLATE.md` carry the shared blocks they must? |
| `release.py`, `release_rust.py`, `packaging.py` | How is a project built, packaged, pinned and published, and which job may publish? |
| `ci_workflows.py`, `ci_lane_filters.py`, `ci_review_automation.py`, `merge_queue.py`, `mermaid_lint.py` | What does CI do, what does it skip, how is a pull request reviewed, and what happens to a superseded merge-queue run? |
| `github_config.py` | What is the repository's state on GitHub, and is it exported where a change can be seen? |
| `runners.py`, `distros.py` | Which runners does a job ask for, and is anything still built on a release that stopped getting security updates? |
| `fork_lanes.py`, `action_pinning.py` | What can a stranger's pull request reach, and whose code runs when a workflow names a tag? |
| `review.py` | Is human review keeping up, does the scope list still cover everything, and is a pre-commit hook quietly rewriting the files a mark attests to? |
| `source_size.py`, `suite_layout.py` | How large may a unit of source grow before somebody says why, and where does a test live? |
| `contribution.py`, `mach33labs_links.py`, `fuzz_nightly.py`, `audit_range.py`, `npm_dependencies.py` | How is outside work merged, can a reader find commercial support, does fuzzing report what it finds, which commits does a push audit read, and the npm answers to the Python dependency questions. |

Two to read closely whatever else you skip. `docs_content.py` holds
`ReadingGuide`, the criterion this file exists to satisfy, and five
siblings that judge prose a person wrote -- the clearest example in
the repository of a measurable proxy standing in for a judgment.
`review.py` is where the audit measures the humans rather than the
machines, and `ReviewCoverage` is the one criterion a commit cannot
close.

## Downstream of the JSON

Back out of the package, to what consumes a results file.

### `scripts/audit_common.py`

The check-to-spec mapping and the issue title conventions that
`audit-manage-issues.py` and `audit-update-docs.py` both read. Look
at the fact that these are now views over `registry.CHECKS` rather
than tables kept in step by hand; the frozen copies in
`test_metadata.py` are the only hand-edited ones, and they exist to
fail when a title moves.

### `scripts/audit-manage-issues.py`

Files and closes the issues. The idempotency key is the title, which
is why the previous section cared about it. Look for the `--dry-run`
handling before running this anywhere: without it, it writes to every
repository in the fleet.

### `scripts/audit-update-docs.py`

Regenerates the compliance page between its markers: one table per
specification with an automated check, then a closing list of the
criteria that have none. Look at the rendering failure path. A run in
August 2026 rewrote every table, discovered it could not render one,
and published none of them; rendering now warns and falls back rather
than raising, and `scripts/tests/test_audit_update_docs.py` catches
the omission first.

### `scripts/audit-raised.py` and `scripts/check-audit-smoke.py`

The two guards against a quiet run. `audit-raised.py` fails the
workflow when any check reported `error` -- the boundary in
`run_check()` that keeps one broken criterion cheap would otherwise
also keep it silent. The judgment call in the file is the exception:
a tool failure the raise site marked transient
(`audit_snapshot.transient_tool_failure()`, one 502 or rate limit) is
printed as a warning and does not fail the run, because a failed leg
would hold back the compliance page for the whole fleet. `check-audit-smoke.py` asserts that a run
actually measured something, which is the louder version of the same
worry: a missing `skillsaw` reports `error` for one criterion and
fails nothing until a scheduled run fails every leg at once.

### `scripts/audit_snapshot.py`

The audit's own regression net, and the most interesting file in this
section. Because the details strings are published -- into the
compliance page and into issue bodies fleet-wide -- the test that a
change to the checker is safe is not that the tests pass, but that
the checker says exactly what it said before except where it was
meant to change. Read it with `tools/audit-snapshot.sh` and
`scripts/tests/test_audit_snapshot.py`.

### `scripts/commit-audit-docs.sh` and `tools/report-audit-failure.sh`

The push back to `main` as the App identity, and the failure issue.
Short, and the place the pipeline's credentials are separated:
generating the tables needs a read token, pushing them needs the
App's key, and the two jobs deliberately do not hold both.

## Review tracking

### `scripts/review-tracking.py`

The largest script under `scripts/`, and a self-contained system: stamp reviews
with blob SHAs, prune stale marks when files change, import reviews
of byte-identical files, regenerate `REVIEWS.md`, pick the next file
to review, report coverage against HEAD, and list files the scope
config silently omits. It runs in the repository under review.

Look at why it is invoked by hand rather than from git hooks -- the
docstring says, and the answer is about when a hook fires, not about
what it does. Then look at `load_next_order()` and `cmd_next()` for
the `random` and `listed` orders, which is where this guide's first
section comes from. Read `docs/code-review-tracking.md` beside it;
the conventions are there, not here.

### `tools/review-tracking.sh` and `tools/ci-prune-reviews.sh`

The by-hand wrapper, and this repository's deployed copy of
`templates/review-tracking/`, which `prune-reviews.yml` runs on every
push to `main` and once a day. The second is a template copy: change
it in the template, not here.

## The fleet tools

Read these last; each stands alone.

- **`scripts/github_api.py`** -- the read-only GitHub API layer shared
  by the scripts that sweep the organisation. One retry policy, one
  way of listing the organisation's repositories including the
  App-token fallback, one rule for which of them Renovate manages.
- **`scripts/renovate-check-push.py`** -- runs before Renovate on
  every run and fails naming any repository its token cannot write
  to. The failure it prevents is the quiet kind: Renovate reads a
  repository, plans updates, and fails to act on them, once an hour,
  with a log line.
- **`scripts/renovate-measure.py`** -- four measurements over a date
  window, built so a figure quoted later can be re-derived rather
  than remembered. Read `docs/renovate-measurement.md` beside it.
- **`tools/fork-lane-survey.py`** -- one record per workflow job
  across every fully-measured repository: the ref it was read at, how
  a fork reaches the job, whether it is guarded, and whose runner it
  lands on. It is evidence, not a verdict: `fork-lane-verdicts.json`
  carries the judgments, `fork-lane-snapshot.json` the committed
  in-scope job set, and the `fork-lane-reconciliation` pre-commit
  hook holds the two together using `--check-snapshot`, because the
  hook also runs in CI where there is no sibling clone.
  `survey-fork-guards-2026-12-16.json` is the superseded first
  sighting, kept as dated evidence.
- **`tools/source-size-ratchet.py`** -- the deployed copy of
  `templates/source-size-ratchet/`, and a good file to read for the
  rule it encodes: a long file may stay exactly as long as it is for
  ever, but growing one is a baseline edit a reviewer cannot miss.
  The baselines beside it, `source-size-baseline` and
  `comment-block-baseline`, are the tool's own output.
- **`tools/mermaid-lint.sh`**, **`tools/audit-snapshot.sh`**,
  **`tools/check-audit-read-token.sh`**,
  **`tools/check-reference-trust-consistency.sh`** -- wrappers. The
  first finds a `shakenfist/actions` clone and runs the checker from
  there, so a by-hand run and the CI lane are the same code.

## Templates

`templates/` is the inventory of what the fleet copies from here, and
it is the part of the repository where a mistake is most expensive: a
template is copied into ten repositories, so a mistake in one is a
mistake ten times over, and nothing in CI reads a template as the
file it will become.

Read [`templates.md`](/components/development/templates/) first. It draws the distinction
that matters -- which templates are files to copy and which are
caller stubs that delegate to a composite action in
`shakenfist/actions` -- and explains why first-party references are
taken at a moving `@main` while third-party actions are pinned to a
sha. Then read `templates/shared-blocks/README.md`, because the
shared blocks are the strictest thing here: byte-identical copies in
every adopting repository, checked by four criteria.

Most of the rest are YAML you can read on demand.
`scripts/tests/test_templates.py` is what holds their shape.

## Tests

The suites all live in `scripts/tests/` and run as `local` pre-commit
hooks; `ci.yml` runs `pre-commit run --all-files` on every pull
request. `pre-commit run --all-files` is the one command that covers
everything, including actionlint, shellcheck and flake8.

Read these four first, in this order. They are the tests that are
about the repository rather than about one criterion:

### `scripts/tests/base.py`

`CheckTestCase`, `FixtureRepo`, `run_check()` and the helpers for
building a fixture repository, a `uses:` clause or a file outside the
clone. Look at the reason in its docstring: the forty near-identical
helpers it replaced were not the problem -- the variation between
them was. Two classes testing one criterion could disagree about what
a fixture repository looks like, and neither would fail.

### `scripts/tests/test_containment.py`

The test that makes `Repo.read` the only way into an audited
checkout. It fails on any other `open()` in the package, which is
what keeps the containment guarantee true as criteria are added by
people who have not read `repo.py`.

### `scripts/tests/test_metadata.py`

The frozen issue titles and specification paths. This is the test
that fails when a rename would orphan open issues fleet-wide, and the
only place in the metadata chain that is edited by hand.

### `scripts/tests/test_registry.py` and `scripts/tests/test_audit_snapshot.py`

That the schedule is complete and ordered, and that the checker still
says what it said. Between them they are why a change to a shared
parsing helper is safe to make.

The rest are one or more per criterion, named for what they test;
`.pre-commit-config.yaml` says which suites actually run.
The suite concentrates on invariants that span files, because those
are the failures a single-file review does not catch and the audit
runs unattended.

## CI and the rest

Last, and quickly. `.github/workflows/ci.yml` is this repository's
own gate: the pre-commit run, a smoke run of the audit against this
repository, and the automated reviewer gated on both. The smoke run
is the part linting cannot do -- the scheduled workflow's runtime
assumptions are only exercised by running it.

`.github/workflows/consistency-audit.yml` is the scheduled audit, and
worth re-reading now that the code under it is familiar.
`renovate-fleet.yml` with `renovate-runner.json` is the central
Renovate runner for the whole organisation, dispatched by the
private-ci conductor rather than on a schedule of its own -- so it
stops if the conductor does. `mermaid-lint.yml` is a caller stub
needing a docker daemon, which is why it is a workflow rather than a
step in `ci.yml`. `issue-link-check.yml` reports rather than gates,
because there is no merge queue here.

The remaining workflows (`check-responder-environment.yml`,
`pr-re-review.yml`, `secret-scan.yml`, `codeql-analysis.yml`,
`export-repo-config.yml`) are fleet-standard copies of templates and
need no separate reading.

`.github/fork-posture.json` and `.github/fork-exposure.json` declare
this repository's posture toward fork pull requests and the per-job
inventory the `fork-guards` and `fork-inventory` criteria read. Both
are described in [`ci.md`](/components/development/ci/).

`PUSH-AUDIT.md` is the runbook a push is checked against, and the
place the shared blocks this repository ships are read in the shape
they are copied in. `PLAN-TEMPLATE.md` is where a plan starts.
`docs/plans/` holds the plans themselves -- point-in-time records of
intended work, out of review scope, and not part of this reading
order.
