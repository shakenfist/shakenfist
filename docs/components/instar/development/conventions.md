# Development: code conventions and checks

The pre-commit hooks and the conventions they and CI enforce: source
file size, function length, diagrams and the CI tooling guards. Part of
[development](/components/instar/development/).

## Pre-commit hooks

This project uses pre-commit hooks for Rust code quality:

```bash
# Install pre-commit (if not already installed)
pip install pre-commit

# Install the hooks
pre-commit install

# Run manually on all files
pre-commit run --all-files
```

The hooks run rustfmt (formatting) and clippy (linting) on all Rust code via
Docker, ensuring consistent tooling regardless of local Rust installation.

Beyond the Rust hooks, `pre-commit run --all-files` also runs:

- `skillsaw`, which lints the agent context — `AGENTS.md`, `CLAUDE.md`
  and the skills and settings under `.claude/` — for malformed
  frontmatter, instructions smuggled into a file an agent is handed,
  embedded credentials, and dangerous hook or settings configuration.
  The hook is pinned by `rev` in `.pre-commit-config.yaml` and fetches
  its own environment on first run, so the first invocation after a
  fresh checkout is slower than the rest. The same hook runs in CI as
  the `Agent context` check.
- `actionlint` over `.github/workflows/`, and `shellcheck` over
  `scripts/` and `tools/`.
- `flake8` over every tracked Python file, wrapped at 120 columns by
  `.flake8`. The hook is pinned by `rev` in `.pre-commit-config.yaml`,
  and the `ci-tooling` CI job runs the same hook. It reads only `.py`
  files, which is one reason for the rule in
  [Embedded languages](#embedded-languages).
- `workflow-shell-lint`, which runs `tools/ci/check-workflow-shell.sh`
  and fails when the shell inside a workflow's `run:` blocks is not
  really being linted: when `.github/actionlint.yaml` suppresses a
  shellcheck rule for the workflows, or when no working shellcheck is
  on PATH for actionlint to call. Without one actionlint reports
  nothing and exits 0, so install shellcheck before editing a workflow.
  See "Linting the workflows' inline shell" in
  [ci.md](/components/instar/development/ci/#linting-the-workflows-inline-shell).
- `docs-line-references`, which fails when documentation cites a source
  line number, in either the `file.rs:NNN` form or a prose form such as
  "(line NNN)", "lines NNN-NNN" or "at line NNN" -- spelled with
  digits, which this page cannot do without tripping the hook that
  reads it, so the specimens live beside the pattern in
  `.pre-commit-config.yaml`. Both spellings rot on the next edit to the
  code they point into, in a change that never touches the document,
  and then point at something unrelated; name the function, class or
  constant instead, or use a permalink pinned to a commit SHA.
  It covers `docs/` (excluding `docs/plans/`, which records what was
  true when each plan was written), `README.md`, `AGENTS.md`,
  `ARCHITECTURE.md` and the skills under `.claude/`.
- `doc-links`, which runs `tools/ci/check-doc-links.py` and fails on
  any relative link or `#anchor` that does not resolve. It reads every
  markdown file under `docs/` and `.claude/`, plus `README.md`,
  `AGENTS.md`, `ARCHITECTURE.md`, `SECURITY.md`, `PUSH-AUDIT.md` and
  `PLAN-TEMPLATE.md`. Unlike `docs-line-references`, `docs/plans/` is
  included: a plan records what was true when it was planned, but a
  link in it either resolves or does not. A
  `https://github.com/shakenfist/instar/blob/develop/...` (or `tree`)
  URL is checked against the working tree too; other URLs, and anything
  in a code fence or inline code, are left alone. `Check paths` runs it
  on every pull request, docs-only ones included; its tests are
  `tools/ci/test_check_doc_links.py`.

  These pages have two renderers and the two name a heading's anchor
  differently, so the checker accepts an anchor either of them
  produces. GitHub, where `README.md`'s links send the reader, drops
  punctuation and then replaces each whitespace character with a
  hyphen, so `## a / b` is `#a--b`. shakenfist.com imports these pages
  and builds them with mkdocs, whose `toc` extension folds non-ASCII to
  ASCII and collapses each run of hyphens and spaces into one, making
  the same heading `#a-b`. Write the GitHub form, which is what the
  tree does; issue 1077 tracks giving the mkdocs build GitHub's rule,
  after which there is one rule and the checker can demand it. Where
  the two can be made to agree -- a heading separated by ` / ` or an em
  dash, rather than one holding a flag name like `--image-opts` --
  reword it so they do. An explicit `{#id}` resolves on shakenfist.com
  only, because GitHub has no `attr_list` and prints the braces, so do
  not link to one from a page read through a GitHub blob link.

  `README.md` links into this repository absolutely, at `develop`,
  throughout; a `docs/` page links relatively to another published page,
  and absolutely at `develop` to anything the site does not publish --
  `src/`, `tests/`, `.github/` and the root pages. The other root pages
  (`AGENTS.md`, `ARCHITECTURE.md`, `SECURITY.md` and the rest) keep
  relative links. The README is the one
  page rendered away from the repository landing page -- a package index
  and a README mirror -- and a relative target resolves against the
  wrong base in each of those and 404s without anything reporting it.
  So write a README link as `https://github.com/shakenfist/instar/blob/develop/<path>`, or
  `tree` for a directory, and keep the URL on a line of its own: it
  cannot be wrapped, and the `readme-absolute-links` consistency audit
  reads the whole fleet for the relative form. The checker resolves that
  URL shape against the working tree, so the link is still held to
  existing. What it costs is that the README rendered at a tag points at
  `develop` rather than at that tag's pages; `tools/package-readme.py`
  buys that back for the copy a release ships, by pinning each link to
  the tag being packaged.
- `doc-order`, which runs `tools/ci/check-doc-order.py` and fails when a
  `docs/` directory's `order.yml` omits a page beside it, names a file
  that does not exist, lists one twice, or is missing from a directory
  that holds markdown (phase plans are exempt). shakenfist.com publishes
  only what an `order.yml` names, so an omission removes the page from
  the site with every other check green. It is `always_run`, `Check
  paths` runs it in CI, and its tests are `tools/ci/test_check_doc_order.py`.
- `test-module-list`, which runs `tools/ci/check-test-modules.py` and
  fails when the "Test modules" section of
  [the test harness](/components/instar/testing/harness/) and the test modules on
  disk disagree: a module with no bullet, a bullet for a module that
  does not exist, or a module listed twice. It also fails on a badly
  formed test package (see [Scripts](#scripts)). It is `always_run`
  because deleting a module breaks it too. `Check paths` runs it in CI,
  and its tests run in `ci-tooling`.
- `binary-sizes`, which checks the built binaries against the guest
  memory layout, and `devcontainer-pins`, which fails if the two
  devcontainer Dockerfiles disagree about the Rust nightly or about the
  version of any cargo tool they both install, if a `cargo install` line
  has lost its `--locked`, or if a version pin has stopped being visible
  to Renovate. See [Cargo tool pinning](/components/instar/development/building/#cargo-tool-pinning).
- `no-runtime-luks-create`, which fails when a Python or shell file
  under `tests/` mentions `encrypt.format=luks` or `luksFormat`, the
  marks of a test making a LUKS image at runtime. Use the prebuilt
  `qcow2-luks` fixture instead; the flake this prevents, and the one
  exempt file, are explained in [the test harness](/components/instar/testing/harness/). The
  `ci-tooling` job runs the same script.
- `no-changelog`, which fails if the tree carries a `CHANGELOG.md`,
  `CHANGELOG` or a case variant of either, at the root or anywhere
  below it. Release notes go on the GitHub release; see [Releases](/components/instar/development/releases/#releases). The script is `tools/ci/check-no-changelog.sh`, and
  `functional-tests.yml`'s `Check paths` job runs it on every pull
  request, docs-only ones included.
- `no-named-temporary-file`, which fails when a Python file under
  `tests/` names `NamedTemporaryFile`. Use `ScratchFile` from
  `tests/helpers/scratch.py`, which tolerates instar removing a failed
  run's empty output on every Python; the reason is in
  [the test harness](/components/instar/testing/harness/). The `ci-tooling` job runs the same script.
- `mutation-patterns`, which runs
  `tools/mutate-differencing.sh --check-patterns`: every mutation case
  pins its target to a byte-for-byte literal from `src/`, so a refactor
  of the code a case mutates can leave that case with nowhere to land.
  It runs on any `.rs` change and takes a couple of seconds, because it
  counts occurrences without mutating, building or running anything.
  The `ci-tooling` job runs the same check, but a refactor should not
  have to learn this from CI; see [the differencing mutation harness](/components/instar/testing/differencing/).
- `output-integrity-mutation-patterns`,
  `address-policy-mutation-patterns`, `image-lock-mutation-patterns`
  and `descriptor-bound-mutation-patterns`, which run the same
  `--check-patterns` over the four per-change mutation harnesses under
  `tools/mutate/`, for exactly the same reason, on any `.rs` change and
  on the harness itself. Each is a separate hook because each is a
  separate set of cases, kept for one change rather than for the
  differencing writers; see
  [the differencing mutation harness](/components/instar/testing/differencing/). The
  image-lock hook also watches `docs/security.md`, one of whose
  paragraphs a case mutates.
- `ci-guard-steps`, which runs `tools/ci/check-ci-guard-steps.py`:
  every step in the `ci-tooling` job after `id: setup` must carry the
  condition that makes it run even when an earlier guard failed, so one
  failing guard cannot report the other forty as skipped. It runs on a
  change to `functional-tests.yml` or to the check; see "CI tooling
  guards" below.
- `container-limits`, which runs
  `tools/ci/check-container-limits.sh`: `make test-rust` and
  `make test-rust-one` must still render `--memory`, an equal
  `--memory-swap` and `--pids-limit` onto their `docker run`, because a
  container without them has no cgroup limit for the kernel to enforce
  and a runaway test takes the host instead. It runs on a change to the
  `Makefile` or to the check.
- `source-size-ratchet`, which fails when a source file over 1,500
  lines has grown more than 5% past its entry in
  `tools/source-size-baseline`, or has crossed 1,500 without one, or a
  comment block over fifteen lines has grown past its file's entry in
  `tools/comment-block-baseline`.
  See "Source file size" below.

To auto-fix formatting issues:

```bash
./scripts/check-rust.sh fix
```

## Source file size

A file that is already too long rarely gets there in one pull request.
It grows a few dozen lines at a time, each landing reviewed on its own
merits, and none of them is the one that made it large. instar's
`src/vmm/src/main.rs` grew on all nineteen of its landings over the
months before this was measured, at a median of 235 lines each: a
review scoped to one diff cannot see that, which is why the rule is
enforced by a tool rather than by taste.

`PUSH-AUDIT.md`'s `source-file-size` block is the policy -- what to ask
of a long file, and why splitting at a line number rather than at a
seam is worse than not splitting at all. The enforcement is
`tools/source-size-ratchet.py`, copied verbatim from
shakenfist/development's `templates/source-size-ratchet/`. The
`source-size-ratchet` pre-commit hook runs it on every commit, and
`functional-tests.yml`'s `Check paths` job runs it on every pull
request and merge group. Both, because instar does not run
`pre-commit run --all-files` in CI the way the rest of the fleet does,
so the hook on its own would only ever stop a commit by someone who
had run `pre-commit install`.

The same script carries a second pass, over comment blocks, which is
the enforcement half of `PUSH-AUDIT.md`'s `comment-proportion` block in
the way this one is of `source-file-size`. A comment block is a run of
full-line `#` or `//` comments (not `///` or `//!` doc comments, though
a `////` ruler is a comment line and does not split a block) with no
code line between them, and one over fifteen lines is oversize.
Blank lines neither end a block nor count towards its length, so
comment paragraphs separated only by blank lines are one block, and a
file of nothing but comments is a single block. A first-line `#!` is a
shebang, not a comment. The detector matches bytes at the start of a
line and parses nothing else, so a line beginning with the marker
inside a heredoc, a YAML block scalar or a multi-line string counts as
a comment line though it is not one; such a false positive is stable,
because the baseline was written by the same detector. Docstrings,
`/* */` block comments and `.cfg` `;` comments are not counted, and
moving a header comment into a docstring is not a way to clear the
hook. The pass reads the source extensions (less
`.css`) plus shell, YAML, TOML and `.cfg`, which is why workflow YAML
and `.gitleaks.toml` carry entries. It never reads a file with no
extension or a markdown file, so an extensionless script escapes it.

`tools/comment-block-baseline` lists every file holding an oversize
block with two numbers: the total length of its oversize blocks and the
length of its longest. Either rising past its entry fails, so
lengthening a long comment, or adding a new one, is the same hand edit
to the baseline as growing a long file, with the reason in the pull
request description. The baseline was written from the tree as it
stood on adoption (every file outside the exclude file with an
oversize block; `--report` lists every oversize block with its file
and line) and is a starting point rather than an endorsement:
rewriting one of those blocks to the `comment-proportion` rule is
welcome, and `--update` then tightens its entry.

Some changes fail the hook without adding a comment line. Deleting or
moving the code between two comment blocks merges them into one,
measured as a single block. Renaming a file, or splitting one so an
oversize block lands in a new file, needs the entry moved to the new
path by hand: `--update` drops the old entry but never adds the new
one. A block the rule would accept can still fail the hook by
outgrowing its entry; that asks for a raised entry and a reason, not a
shorter comment. A header block that doubles as `--help` text
(`tools/test-package-functional.sh`) is ratcheted like any other, and
extending that help text is a legitimate raised entry.

`tools/comment-block-exclude` is the comment pass's own exclude file,
one glob per line. It holds the byte-identical copies of
shakenfist/development templates, whose comments can only change in the
template. A path belongs there only when a change reviewed here cannot
alter its comments. A merely long comment belongs in the baseline, where
its length is visible. Files only partly synced from a template (`release.yml`,
`propose-release.sh`, `release-version.sh`) stay baselined, and a
re-sync that lengthens their shared comments is a hand edit naming the
re-sync as the reason.

There is no cap and nothing is ever forced to split. Every tracked
source file over 1,500 lines is listed in `tools/source-size-baseline`
with a floor at or under its length. An entry is a floor with 5% of headroom above it: a
listed file may stay that long for ever and may grow up to 5% past its
entry without any edit, which also stops two pull requests that both
grow one file conflicting over that line. Growing further, or a new file
crossing 1,500, needs the same change to edit the baseline -- a one-line
diff a reviewer cannot scroll past -- and say in the pull request
description why the file should grow rather than split. Raising an entry
is allowed: it *is* the stated reason the block asks for.

Four things follow that are easy to get wrong:

- **Shrinking needs nothing.** An entry higher than its file is not a
  failure. `python3 -I tools/source-size-ratchet.py --update` lowers
  entries that have shrunk and drops files that have gone or fallen
  under the threshold. It never raises an entry and never adds a file,
  because that edit is the reviewable decision. `--init` is for
  adoption only: run it later and it silently accepts whatever has
  grown.
- **Headroom is noted, not failed, and `--update` never spends it.**
  Growth inside the 5% band prints a note rather than failing, which is
  why the hook is `verbose`. The note clears when the file is back at or under its
  entry, or the entry is raised to at least the file's length. The comment-block
  baseline has no headroom.
- **Never buy lines back by deleting comments or docstrings.** The
  tool counts lines and cannot tell the difference; the block counts
  that trade as a finding rather than a win.
- **The baseline is not the whole rule.** The ratchet's threshold is
  1,500 and its extension list is fleet-wide, so it says nothing about
  a file growing through the 800-line candidate-to-split band, and
  nothing about workflow YAML. The push audit covers both by hand with
  `tools/audit/source-size.sh`; the "In this project" note under
  `source-file-size` in `PUSH-AUDIT.md` is the full division of labour.

The count skips nothing today. To leave a tree out, create
`tools/source-size-exclude`, which the ratchet reads if it exists: one
glob per line, each with a comment saying why. Generated and vendored
code belongs there; a hand-written file that is merely long belongs in
the baseline, where its length is visible.

## Function length

The same argument as source file size, one level down. A function that
is too long rarely got there in one change either, and a reviewer
scoped to a diff cannot see the sum, so clippy's `too_many_lines` lint
is enabled as a warning in `src/Cargo.toml`'s
`[workspace.lints.clippy]` and the lint run uses `-D warnings`.

The threshold is 320 lines, set in `src/clippy.toml` beside the
measurement it came from. Counting the code lines of every function
body the way clippy counts them -- blank and comment-only lines
excluded -- over everything the clippy run reached on 2026-12-02 gave 2,197
functions, of which 68 were over 100 lines, 37 over 200, 13 over 300
and 11 over 320. Those eleven were the exemptions the lint
opened with: eight in the VMM, the qcow2 chain reader, and two in the
[prototypes](/components/instar/commentary/prototypes/), which were still in the tree
and linted then.
Clippy's default of 100 would have opened with
sixty-eight exemptions, and a lint that opens with sixty-eight
exemptions is switched off in practice. The knee of the distribution
is around 300; 320 is the middle of the widest gap near it, between
the longest function the lint does not flag (310 lines) and the
shortest it does (333), because the lint container is rebuilt from
the stable `rust:` image pinned in `.devcontainer/rust-lint/Dockerfile`
on every CI run and clippy's own counting can shift by a line or two
between releases. A threshold sitting on top of an
existing function would turn that into a red build, or into an
`#[expect]` that no longer holds.

Exempt a function with an `#[expect]` attribute naming the lint and
giving a `reason`, never with `#[allow]`. An `expect` is checked:
once the function is shortened under the threshold, rustc reports the
attribute as unfulfilled and it is removed. An `allow` stays for ever
and silently becomes a licence for the function to grow back. The
reason is read by a reviewer, so write what makes the function long --
a flat arm per input format, one linear VM lifecycle -- rather than
that it is long. `tools/ci/check-function-length-lint.py` refuses an
`#[allow]` of the lint, and an `#[expect]` whose reason is absent or
empty.
The lint is a clippy lint, so an ordinary `cargo build` ignores both
the warning and the expectation; `make lint` is what checks them.

To re-measure the distribution before moving the threshold, do not
write a counter: lower `too-many-lines-threshold` and read the counts
clippy itself reports, `this function has too many lines (N/320)`. A
hand-rolled counter does not necessarily agree with the lint, because
clippy measures the body span and so still counts code inside
`#[cfg]`-ed-out blocks.

Four gaps are worth knowing about, two of them larger than the lint's
own reach suggests.

**Test code is never read.** `scripts/check-rust.sh` runs `cargo clippy
--workspace` without `--all-targets`, so clippy compiles each crate's
library and binaries and nothing else: a `#[cfg(test)]` module is not
built, an integration test under `tests/` is not built, and no test
function is flagged however long it is. This is the biggest of the
four by volume -- `src/crates/create/tests/round_trip.rs` is over 3,300
lines. It is the absence of a flag
rather than an exclusion, so adding `--all-targets` is what closes it,
at the cost of a longer clippy run and a fresh set of exemptions. The
measurement in `src/clippy.toml` was taken on the same footing, over
function bodies outside `#[cfg(test)]` modules, so the distribution
there describes what the lint reaches and not the tree.

**The `no_main` crates are excluded.** The clippy run excludes the guest
operation crates and `core`, because they are bare-metal binaries, so
a long function under `src/operations/` is not flagged by anything.

**`src/fuzz` is outside the workspace.** `src/Cargo.toml` excludes it, so
it inherits no workspace lints, and no clippy invocation names it; the
fuzz harnesses are not covered. (It would find `src/clippy.toml` if
anything did run clippy there -- clippy walks up from the crate
directory looking for one -- so the threshold is not what is missing.)

**The threshold is copied.** Clippy reads the configuration of the
directory it runs in, walking up to the filesystem root, so a
workspace that is not under `src/` cannot share `src/clippy.toml`.
`crates/guest-protocol`, which is standalone until the micropb TODO in
`scripts/check-rust.sh` is resolved, therefore carries its own copy of
`too-many-lines-threshold`. Clippy cannot compare the two, since each
run reads exactly one and is content with whatever it says, so
`tools/ci/check-function-length-lint.py` compares them instead and
refuses a commit where one has drifted. It also runs clippy's own
lookup over every manifest that declares the lint rather than
inheriting it, so the next standalone crate added the way
`guest-protocol` was cannot quietly mean 100 for want of a
`clippy.toml` beside it. That guard also enforces the
`#[expect]`-not-`#[allow]` rule above, which the
`rust-function-length-lint` consistency audit polices only in its
weaker form -- the audit accepts an `allow` that gives a reason, and
does not read `expect` at all, so an exemption with an empty reason is
this repository's to catch. It runs from the pre-commit hooks and from
the `ci-tooling` job, and its own tests are in
`tools/ci/test_check_function_length_lint.py`.

## Diagrams

Diagrams of structure or flow -- components and the arrows between them,
an ordered exchange of messages, a state machine -- are written as fenced
`mermaid` blocks, which GitHub renders natively. Character art that is
*not* a diagram stays in a plain fence: file trees, memory maps, register
and bit-field layouts, wire-format byte layouts and captured terminal
output all carry their meaning in the column alignment, and mermaid would
destroy it. The full policy is the `diagram-discipline` shared block in
`PUSH-AUDIT.md`.

Mermaid fails at render time rather than at commit time, so a syntax error
commits cleanly and then shows an error box on GitHub. Render before you
push:

```bash
tools/mermaid-lint.sh            # every tracked markdown file
tools/mermaid-lint.sh docs/x.md  # just this one
```

`tools/mermaid-lint.sh` is a wrapper, not the checker. The checker is
`tools/mermaid-lint.sh` in `shakenfist/actions`, which the wrapper finds
in `$SHAKENFIST_ACTIONS`, next to this repository, or at
`~/src/shakenfist/actions`, and which `mermaid-lint.yml` runs as the
`shakenfist/actions/mermaid-lint@main` composite action -- so a run here
and a run in CI are the same code, rather than two copies of it that
drift. Without a clone of that repository the wrapper exits 1 and names
the paths it looked in.

Check the exit status directly. Piping the script into `tail` or `grep`
reports the filter's status, not the script's, and turns every failure
green. `tools/audit/wave1.sh` runs it as part of the pre-push audit, and
CI runs the same checker from `mermaid-lint.yml` on any pull request that
touches markdown, on any push to `develop` or `main` that does, and on
demand via `workflow_dispatch`. The lane gates nothing automatically, so
without the push trigger a commit that lands without a pull request would
go unlinted until it failed somebody else's markdown change. (The
template ships both branch names because the fleet's default branch
varies; here only `develop` ever matches.)

`mmdc` reads exactly one fence: three backticks, then `mermaid`, then
nothing. GitHub renders a wider family, and every shape in between is
rejected rather than skipped -- a tilde fence, a space before the
language, four or more backticks, and anything after the language such
as ```` ```mermaid title=x ````. The script names the file, the line and
what to change. Trailing whitespace after the language is fine; `mmdc`
reads that. Quoting one of the rejected forms in a document is also fine
-- a fence nested inside a longer fence is an example, not a diagram, and
this paragraph's own page is the case that rule exists for.

Put a diagram at the top level. A `mermaid` fence inside a blockquote is
the one shape that is neither linted nor rejected: GitHub renders it and
`mmdc` finds nothing in the file, so it passes silently. That is a
deliberate blind spot rather than an oversight -- refusing one means
ruling on a fence nested inside a blockquoted fence -- but it does mean a
blockquoted diagram is unchecked.

If this repository ever grows a `REVIEWS.md`, the script skips it,
matching the workflow's path filter: a review session rewrites the file
and changes no diagram. Name it as an argument to lint it anyway.

The container runs with `--network none`, so a diagram that reaches for a
remote font or icon pack fails here rather than rendering differently
depending on the runner.

## Embedded languages

A program in one language does not live inside a file of another: no
Python in a shell heredoc or a `python3 -c` string. `flake8` reads only
`.py` files and shellcheck sees the embedded program as a string, so
nothing checks it. `PUSH-AUDIT.md`'s `embedded-languages` block is the
policy, including what is not a finding (a short `awk`, `sed` or `jq`
filter, a workflow's `run:` step, a fixture fed to the guard under test)
and the `audit-ok: embedded-languages -- <reason>` comment an exception
needs. There are no exceptions in the tree today.

Before writing a helper, check whether one of these already does the job:

- `tools/replace-once.py` replaces one literal in a file, or counts it
  with `--count`.
- `scripts/write-pattern.py` fills a fixture file with a byte pattern.
- `tools/snapshot-qcow2-helper.py` patches and inspects qcow2 metadata
  for the snapshot harnesses.
- `tools/ci/stestr-repository.py` reads a stestr repository for the
  timing tests.

## CI tooling guards

The `ci-tooling` CI job runs the cheap guards over CI's own tooling:
the test-partition check below, plus
`tools/ci/test-report-fuzz-crash.sh`,
`tools/ci/test-pick-fuzz-artifact.sh` and `tools/ci/test-fuzz-tier.sh`
for the coverage-fuzz helpers
(see "Crash reporting" in [docs/testing/coverage-fuzzing.md](/components/instar/testing/coverage-fuzzing/)) and
`tools/ci/test-check-devcontainer-pins.sh` for the devcontainer pin
guard (see [Cargo tool pinning](/components/instar/development/building/#cargo-tool-pinning)). It is
also the job named in `automated_reviewer`'s `needs` list, which is
required to list every job that can fail a PR.

Every step in the job after the one with `id: setup` is an independent
guard, and GitHub Actions stops a job at its first failing step -- which
is how one drifted mutation literal left forty guards reported as
`skipped`. Each of those steps therefore carries

```yaml
        if: ${{ !cancelled() && steps.setup.conclusion == 'success' }}
```

so it runs whatever its predecessors did, and the job still fails if any
of them does. **A step added to this job needs that line.** Forty copies
of one condition is a rule nothing enforces on its own, so
`tools/ci/check-ci-guard-steps.py` enforces it, in pre-commit and as a
guard step in the job itself; `tools/ci/test_ci_guard_steps.py` holds
the check against its own omissions, including the ones that would make
it scan nothing and report clean.

**A step that is a prerequisite rather than a guard goes above the
`id: setup` step, or into `setup`'s own `run:`.** The check asks for the
condition on everything after `setup`, which is the right question for a
guard and the wrong one for something the guards need: a second package
install or a cached download carrying that condition would run after a
failed predecessor, and every guard that reads what it was meant to
fetch would then fail for a reason that has nothing to do with what it
checks. Putting it before `setup` is what makes "`setup` succeeded" mean
"the prerequisites are there".

The check is a text scan rather than a YAML parse, so it reads each of a
step's keys -- the condition, `id:`, `name:`, `run:` and `uses:` -- only
at the step's own indentation, through one function (`step_key`). That
matters for this page in particular: the block above quotes the
condition verbatim, and a guard step whose script quoted it the same way
would otherwise have reported itself guarded. The same applies to `id:
setup`, which is what decides where the guards begin.

Integration tests are split across several CI jobs by stestr regex
selectors (the `test-container-*` Makefile targets).
`tools/ci/check-test-partition.sh` fails if
any `test_*.py` test is run by **no** pull-request job. When you add a
new integration test module or a new integration job, the guard
validates that the new partition still covers everything; an orphan is
a hard CI failure. Deliberate exclusions live in an allowlist in
`tools/ci/check-test-partition.py` (currently just the malicious
suite). The guard also fails on a job or matrix leg that selects no
tests, a selector naming a missing test, a repeated test id, and a mutation
harness naming a test that does not exist. See
[running the tests](/components/instar/testing/running/).

## Review tracking

Every file in review scope is read end to end by a human periodically,
which is a different thing from reviewing the diffs that changed it:
the inconsistencies in style, architecture and approach that creep in
over years of incremental change are invisible in any single diff.
That state lives in `REVIEWS.md` and `.vscode/*.weaudit*`, and is
maintained with `tools/review-tracking.sh`, a wrapper around the
shared helper in
[shakenfist/development](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md).
Each review is recorded by a signed commit binding the reviewer, the
date and the exact content reviewed, so a review is discarded
automatically once the file changes.

In a clone the wrapper is run by hand, never from a git hook: `prune`
after a pull to discard reviews of files that have since changed,
`stamp` before committing new marks, `regen` to rebuild `REVIEWS.md`,
`next` to pick the next unreviewed file, `status` to report coverage at
HEAD, and `scope-orphans` to list tracked files in neither `include`
nor `exclude`. On `develop` itself, `prune-reviews.yml` runs `prune`
and then `import` after every push and once a day, committing the
result back as shakenfist-bot, and the daily consistency audit in
shakenfist/development files an issue when five or more in-scope files
need review.

`REVIEWS.md` is generated. Never edit it by hand: `stamp`, `prune` and
`regen` all rewrite it from the marks in `.vscode/*.weaudit` and the
stamped blob SHAs beside them, so a hand edit is discarded by the next
run of any of the three -- silently, because what replaces it looks
like an ordinary regeneration. Change the review state and let the
tooling render it.

`.vscode/review-scope.toml` decides what is in scope, and its comments
carry the reasoning for each entry. The shape of it: the Rust, shell,
Python, awk and protobuf sources, the linker scripts that fix the
guest's memory layout, the workflow and `order.yml` YAML, the TOML,
JSON and `.conf` configuration that decides what gets built and what is
allowed into it, the Dockerfiles and requirements manifests, and the
Markdown. Out of scope: `docs/plans/`; the recorded output under
`tests/golden/` and the measured `tests/stestr-timing.txt`; the two ratchet baselines, which
the tool rewrites wholesale; `.github/exported-config/`, a snapshot of
settings configured in the GitHub UI; and `LICENSE`. Every tracked file
must be in one list or the other -- a file that is out of scope only
because no `include` pattern happens to name it fails the
`review-scope-completeness` audit, which is what `scope-orphans`
reports locally.

The three files copied from shakenfist/development --
`tools/review-tracking.sh`, `tools/ci-prune-reviews.sh` and
`.github/workflows/prune-reviews.yml` -- are byte-identical to that
repository's `templates/review-tracking/`, and the
`review-tracking-templates` audit holds them that way. Change them
there and re-copy, never in place: a copy that differs by a character
has to be reviewed again here instead of inheriting the template's own
review through `import`.

## Scripts

- `tools/ci/check-doc-order.py` - Holds each `docs/` directory's `order.yml` to the pages beside it (the `doc-order` hook); its tests, `tools/ci/test_check_doc_order.py`, run in `ci-tooling` via `python3 -m unittest discover -s tools/ci`
- `tools/ci/check-test-modules.py` - Holds the "Test modules" list in `docs/testing/harness.md` to the `tests/test_*.py` and `tests/test_*/test_*.py` modules on disk (the `test-module-list` hook). A package `tests/test_<name>/` needs an `__init__.py` holding no code, no `tests/test_<name>.py` beside it, only `test_*.py` files besides `__init__.py`, and no Python files in subdirectories; its tests, `tools/ci/test_check_test_modules.py`, run in `ci-tooling` via `python3 -m unittest discover -s tools/ci`
- `tools/ci/check-mutation-test-ids.py` - Fails if a mutation harness names an integration test that does not exist; `tools/ci/check-test-partition.sh` runs it (see [the differencing mutation harness](/components/instar/testing/differencing/#mutation-harness-for-the-differencing-tests)); its tests, `tools/ci/test_check_mutation_test_ids.py`, run in `ci-tooling`
- `tools/ci/check-moved-tests.sh [--base REV] [--head REV] [--expect-changed NAME] [--expect-dropped REGEX]` - Compares two committed revisions and fails unless code in `tests/` only moved between files. `--base` defaults to the merge base with `origin/develop` and `--head` to `HEAD`. Run it by hand on a pull request that moves tests, and paste the command and its output into the description. It is not a CI step, because it refuses ordinary changes to tests. `--expect-changed` names a change to allow, `--expect-dropped` matches test ids that may go missing, and each fails if it matches nothing. The docstring of `tools/ci/check-moved-tests.py` lists what it cannot see. The tests of that script, `tools/ci/test_check_moved_tests.py`, run in `ci-tooling`
- `tools/ci/check-container-limits.sh` - Asserts `make -n` renders `--memory`, an equal `--memory-swap` and `--pids-limit` on the containerised Rust test targets (see [running the tests](/components/instar/testing/running/)); `ci-tooling` runs it
- `tools/ci/test-check-container-limits.sh` - Tests that guard against throwaway Makefiles that lose each flag; the `ci-tooling` CI job runs it
- `scripts/differential-fuzz.py` - Differential fuzzing script (instar vs qemu-img + libyal)
- `scripts/extract-fuzz-corpus.py` - Seeds + restores the coverage-fuzz corpus from instar-testdata
- `tools/ci/apt-wrapper.sh` - Sourced by the scripts that need `apt-get`: finds the shared wrapper from `shakenfist/actions/apt-install` through `APT_GET_SH`, and falls back to plain `apt-get` outside CI (see [apt and its locks](/components/instar/development/ci/#apt-and-its-locks))
- `tools/ci/test-apt-wrapper.sh` - Tests that shim's three branches, including the hard failure under Actions without `APT_GET_SH`; the `ci-tooling` CI job runs it
- `tools/ci/check-direct-installs.sh` - Fails on an `apt-get` or `dnf` in `tools/`, the workflows or `.github/actions/` that does not go through the shared wrappers; the `ci-tooling` CI job runs it
- `tools/ci/dnf-wrapper.sh` - Sourced by the scripts that run `dnf` in a container: finds the shared wrapper from `shakenfist/actions/dnf-wrapper` through `DNF_SH`, and falls back to plain `dnf` outside CI (see [Distro mirrors, apt and dnf](/components/instar/development/ci/#distro-mirrors-apt-and-dnf))
- `tools/ci/test-dnf-wrapper.sh` - Tests that shim, including the hard failure under Actions without `DNF_SH`; the `ci-tooling` CI job runs it
- `tools/ci/install-docker.sh` - Installs the Docker client and daemon on a self-hosted runner, plus any extra packages passed as arguments; workflows run it through `.github/actions/install-docker` (see [Self-hosted runners and Docker](/components/instar/development/ci/#self-hosted-runners-and-docker))
- `tools/ci/install-gh-cli.sh` - Installs the GitHub CLI on a self-hosted runner if absent; workflows run it through `.github/actions/install-gh-cli` (see [Self-hosted runners and the GitHub CLI](/components/instar/development/ci/#self-hosted-runners-and-the-github-cli))
- `tools/propose-release.sh`, `tools/tag-release.sh` - The two release steps: open the version-bump pull request, then tag the commit that merged it (see [Releases](/components/instar/development/releases/))
- `tools/release-version.sh` - Reads and checks the release version in `src/vmm/Cargo.toml`; `check-version` in `release.yml` and `make check-version` run it
- `tools/sign-release-tag.sh` - Re-signs the release tag with gitsign and force-pushes it; `sign-tag` in `release.yml` runs it on a throwaway runner
- `tools/ci/fuzz-tier.sh` - Computes tiered nightly per-target fuzz durations, and the fuzzing budget left before the job's deadline
- `tools/ci/test-fuzz-tier.sh` - Tests that a plan never sums to more than its budget and that the budget leaves its reserve; the `ci-tooling` CI job runs it
- `tools/ci/report-fuzz-crash.sh` - Files the `security-audit` issue for a coverage-fuzz crash (bounds the log excerpt, dedups against open issues; see "Crash reporting" in `docs/testing/coverage-fuzzing.md`)
- `tools/ci/pick-fuzz-artifact.sh` - Chooses which libFuzzer artifact to report as the reproducer
- `tools/ci/test-report-fuzz-crash.sh`, `tools/ci/test-pick-fuzz-artifact.sh` - Tests for those two; run them after any change (the `ci-tooling` CI job does)
- `tools/ci/check-fuzz-targets.sh` - Fails if anything written by hand about the fuzz targets disagrees with the tree. It runs in the `check_paths` CI job, which docs-only pull requests do not skip, and as the `fuzz-target-counts` pre-commit hook. It fails if:
  - the `.rs` files under `src/fuzz/fuzz_targets/`, the `[[bin]]` stanzas in `src/fuzz/Cargo.toml` and the `TARGETS=(...)` array in `coverage-fuzz.yml` name different sets; a target absent from that array is never fuzzed in CI at all, silently, while its row in `docs/testing/coverage-fuzzing.md` keeps claiming it is
  - `FAST_TIER` in `fuzz-tier.sh` names a target that does not exist; it is a subset, since an unlisted target legitimately defaults to the deep tier
  - `docs/testing/coverage-fuzzing.md`, `docs/security-audits.md` or `docs/development/ci.md` states a different number of targets
  - `coverage-fuzz.yml`'s `FUZZ_DEADLINE` is computed from a different number of minutes than the job's `timeout-minutes`, which GitHub cannot read back at runtime
- `tools/ci/test-check-fuzz-targets.sh` - Tests for the registration guard, against a synthetic four-target tree with the three docs pages; the `ci-tooling` CI job runs it
- `tools/ci/check-run-guest.py` - Reads every `.rs` file under `src/vmm/src`. Fails if a vCPU is entered other than through `run_guest`, if a function that creates vCPUs does not itself call `run_guest` at least once for each, if `run_guest` is not defined exactly once or no longer consults the I/O thread's recorded failure, or if it finds no vCPU or no run loop. See "A request the host cannot answer" in [guest-architecture.md](/components/instar/guest-architecture/)
- `tools/ci/test_check_run_guest.py`, `tools/ci/test_check_vcpu_cpuid.py` - Mutation tests for that guard and for `check-vcpu-cpuid.py`, sharing `tools/ci/vmm_source_guard.py`; they run in `ci-tooling` via `python3 -m unittest discover -s tools/ci`
- `tools/ci/check-runner-labels.py` - Fails if a job that consumes the testdata disk lacks the `instar` runner label (unless it runs on `claude-code`), if a labelled job does not consume it or lacks `debian-13` and `TESTDATA_REQUIRE_CACHE`, or if a `claude-code` job asks for it; it exits 2 when it finds no consumer or no labelled job, since every rule is vacuous then. Runs in `ci-tooling`. See [the `instar` runner label](/components/instar/testing/test-images/#the-instar-runner-label)
- `tools/ci/test_check_runner_labels.py` - Tests for that guard, one broken fixture per rule; they run in `ci-tooling` via `python3 -m unittest discover -s tools/ci`
- `tools/ci/check-vcpu-cpuid.py` - The sibling guard, over the same files. Fails if a function that creates a vCPU does not itself call `setup_cpuid` and then `set_sregs` on it, if `setup_cpuid` is not defined exactly once or no longer calls `set_cpuid2`, or if it finds no vCPU. See "vCPU setup and what the guest can see" in [guest-architecture.md](/components/instar/guest-architecture/#vcpu-setup-and-what-the-guest-can-see)
- `tools/ci/vmm_source.py` - Reads the VMM crate as text for those two guards and says which function each call is in; it relies on `rustfmt`'s layout. Its tests, `tools/ci/test_vmm_source.py`, run in `ci-tooling`
- `tools/ci/check-moved-items.py` - Compares the VMM crate item by item at two revisions, to show that a change moved code without altering it. Run it by hand on a pull request that moves code in the crate, as `python3 -I tools/ci/check-moved-items.py [--base REV] [--head REV] [--expect-changed NAME]...`; by default it compares the merge base with `origin/develop` against the working tree. CI does not run it. It exits 1 on anything it refuses. A pass still leaves the reviewer to judge what it prints (where items and comments moved, changed visibility and paths, new module docs, deliberate changes) and what its docstring says it cannot see. A new Rust construct in the crate may fail its ci-tooling tests until `moved_items_rust.py` learns it. The tool is deleted when the [main.rs split](/components/instar/plans/PLAN-vmm-main-split/) is finished.
- `tools/ci/moved_items_rust.py`, `tools/ci/test_check_moved_items.py` - The checker's Rust tokeniser and item reader, and its tests, which run in `ci-tooling`
- `tools/ci/check-workflow-shell.sh` - Fails when the shell inside a workflow's `run:` blocks is not really being linted: when `.github/actionlint.yaml` has a `paths:` suppression of any kind, when a workflow file mentions a `shellcheck disable` directive anywhere, when there are no workflow files to read, or when PATH holds no shellcheck that reports SC2086 on a script with an unquoted expansion. actionlint is the only thing that reads those blocks as shell and it reports nothing at all when it cannot find shellcheck, so both halves have to hold for its hook to mean anything. `--config-only` is the half that needs nothing installed and runs in `check_paths`; the full check is the `workflow-shell-lint` pre-commit hook, beside the actionlint that needs it. See "Linting the workflows' inline shell" in [ci.md](/components/instar/development/ci/#linting-the-workflows-inline-shell)
- `tools/ci/test-check-workflow-shell.sh` - Tests for that guard: a re-added suppression with and without `--config-only`, one that names no rule id, an inline directive, an empty workflows directory, an absent shellcheck, a shellcheck of the right name that reports nothing, and `--config-only` needing no shellcheck. It stubs both a working and a silent shellcheck, so it needs neither; the `ci-tooling` CI job runs it
- `tools/ci/check-doc-phrases.sh` - Fails if any tracked file contains a plan filename mangled by a bad automated replace that spliced the word "work" into it; seven of these in `docs/testing.md` were repaired by hand, and a further 17 had spread to other pages before anything checked. It decides by rejoining the text either side of " work" and asking whether that names a file in `docs/plans/`, so it catches a splice at any offset and cannot false-positive on a real English continuation like "PLAN-differencing workflow", which rejoins to nothing. `docs/plans/` and `tools/ci/` are exempt: the plan pages quote corrupted phrases verbatim as examples when describing the bug, and this guard's own tests build fixtures carrying the pattern on purpose
- `tools/ci/test-check-doc-phrases.sh` - Tests for that guard, including that it does not false-positive on legitimate strings like "the PLAN-map work" or "PLAN-differencing workflow"; the `ci-tooling` CI job runs it
- `tools/ci/check-no-runtime-luks-create.sh` - Fails if a Python or shell file under `tests/` mentions `encrypt.format=luks` or `luksFormat`: a test that makes a LUKS image at runtime hits qemu-img's key-derivation timing flake in the merge queue (#905), so tests use the `qcow2-luks` fixture. It matches the option rather than a command shape, which has no bypass but means a file that only mentions it is exempted by name in the script; `tests/test_measure.py` is the one. Runs as the `no-runtime-luks-create` pre-commit hook and in the `ci-tooling` CI job
- `tools/ci/test-check-no-runtime-luks-create.sh` - Tests for that guard: the two argv lists the fixture conversion deleted, a `]` inside the list, `cryptsetup luksFormat`, the exemption holding only for its named file, and a git failure exiting 2 rather than reading as clean; the `ci-tooling` CI job runs it
- `tools/ci/check-no-changelog.sh` - Fails if any tracked path is a `CHANGELOG.md` or `CHANGELOG` in any case, at any depth (see [Releases](/components/instar/development/releases/)). Runs as the `no-changelog` pre-commit hook and in `functional-tests.yml`'s `Check paths` job, which every pull request runs
- `tools/ci/test-check-no-changelog.sh` - Tests for that guard: the root file, a nested one, no extension, another case, and names that only contain the word; the `ci-tooling` CI job runs it
- `tools/ci/check-no-named-temporary-file.sh` - Fails if a Python file under `tests/` names `NamedTemporaryFile`: a failed `convert`, `dd` or `copy` removes the empty output it created (#849), and on Python 3.10 and 3.11 the stdlib's cleanup then raises, which only the merge queue's older-Python legs see (#959). Tests use `ScratchFile` from `tests/helpers/scratch.py`, the one exempt file. Runs as the `no-named-temporary-file` pre-commit hook and in the `ci-tooling` CI job
- `tools/ci/test-check-no-named-temporary-file.sh` - Tests for that guard: the refused-convert shape #959 was about, an import by name, a helper module, every hit counted, the exemption holding only for its named file, code outside `tests/` not read, and a git failure exiting 2 rather than reading as clean; the `ci-tooling` CI job runs it
- `tools/source-size-ratchet.py` - Fails when a tracked source file over 1,500 lines has grown more than 5% past its entry in `tools/source-size-baseline`, or has crossed 1,500 with no entry. Copied verbatim from shakenfist/development's `templates/source-size-ratchet/` and not to be edited here; `tools/source-size-exclude`, which this repository does not have, would leave a tree out of the count. Its comment-block pass fails when a comment block over fifteen lines has grown past its file's entry in `tools/comment-block-baseline`, or a file gains one with no entry; `tools/comment-block-exclude` holds the byte-identical template copies for that pass. Runs as the `source-size-ratchet` pre-commit hook and, because instar does not run `pre-commit run --all-files` in CI, also as a step of `functional-tests.yml`'s `Check paths` job, which every pull request and merge group runs. See "Source file size" above
- `tools/check-no-capability-claims.py` - Fails, naming the line, if anything in the tree claims instar cannot read or compose a differencing image; five operations compose one, so the claim is false wherever it is made. It reads flattened paragraphs across `src/**/*.rs`, `tests/**/*.py`, `docs/**/*.md`, `tools/**/*.py` and `scripts/**/*.py`, so a sentence wrapped mid-phrase and one inside an assertion message are both caught. `docs/plans/` is exempt: it records what was true when each phase was planned. `--self-test` checks the pattern against the nine forms it must and must not catch, plus that the globs still read the tree from any working directory; the `ci-tooling` CI job runs both
- `tools/ci/check-stestr-run.sh` - Decides whether a stestr run is a result at all: a worker lost to the subunit >4MB packet-size limit, a worker reported with `N/A` elapsed, a test left at `inprogress` with no elapsed time (a failing `subTest`, which stestr reports in the subunit stream but not in its totals -- named here so the diagnosis does not cost a second run), a missing totals block, a run shorter than its own discovery count, and a selection in which every test skipped all exit 0 with a totals block that reads like a pass. Takes the output file and the discovery count, the count either as a number or as `in-output` to read the `selection contains N tests` line the run printed; the count is mandatory, because the one caller that could omit it did, and a count of zero is refused in either spelling, because a selection that matched nothing clears every floor there is. It expects one run per file and refuses a file holding two totals blocks, because every number it reads is the last one in the file. The `integration-core` and two `integration-convert-*` CI jobs and `tools/test-package-functional.sh` all call it, so every job that runs a stestr selection shares one implementation
- `tools/ci/test-check-stestr-run.sh` - Tests for that guard against totals blocks in the shape stestr really prints, including that a legitimate run with many skips still passes; the `ci-tooling` CI job runs it
- `tools/verify-block-device-parity.sh` - Puts a qcow2 on a loop device in a privileged container and diffs `info`, `map` and `measure` against qemu-img for it, which is the only check that a block device is read through its real length rather than as zeros past a stat length of zero (#1030). No pull-request job can run it, because CI is unprivileged; run it by hand after `make instar` when a change touches how an input is measured or read.
- `tools/audit/audit-range.sh` - Decides which commits the push audit's scripts read, and reads them; run directly, it turns a plan's merges into an `AUDIT_RANGE`. Byte-identical to shakenfist/development's `templates/audit-range/`, whose README documents it, so change it there and never here
- `tools/audit/test-audit-range.sh` - Its tests, byte-identical to the template as well; the `ci-tooling` CI job runs it
- `tools/audit/parity-scope.sh` - Decides which of the audited files `tools/verify-info-output-parity.sh` is for. A file of its own so that `tools/audit/test-parity-scope.sh`, which the `ci-tooling` CI job runs, can assert that the pattern selects them out of the names git really prints
- `tools/audit/test-parity-scope.sh` - Tests for `parity-scope.sh`: which of the audited files the parity gate is selected for, and which two trees it compares; the `ci-tooling` CI job runs it
- `tools/audit/test-audit-waves.sh` - Tests for `wave1.sh`, `wave2-mechanical.sh` and `scope-patch.sh` in `tools/audit/`: that each reads the commits it was given and nothing else, that every check can find something, and that a range it cannot read is an error rather than a clean result; the `ci-tooling` CI job runs it
- `tools/verify-info-output-parity.sh` - Builds the merge-base's instar as well as this tree's and requires byte-identical `instar info` output over every differencing fixture, which is how a parser change proves it left behaviour alone. The push audit's wave 1 runs it when the audited range touches `src/crates/vhd/`, `src/crates/vhdx/` or the script itself, which `tools/audit/parity-scope.sh` decides. The scope is narrower than the risk by decision: an info-path change can alter the output without matching, and `PUSH-AUDIT.md` says so rather than letting a green wave 1 imply otherwise. A change that means to alter info output will fail it
- `tools/fuzz-coverage.sh` - Per-function coverage for one fuzz target, via `make fuzz-coverage` (see "Coverage-Guided Fuzzing" in `docs/testing/coverage-fuzzing.md`). Calls `llvm-cov` directly because `cargo cov` panics on cargo-fuzz 0.12
- `tools/ci/test_differential_fuzz_issues.py` - Tests that the differential fuzzer files one issue per divergence shape, capped at `--max-issues`, and does not report a failed filing as filed. Run with `python3 -m unittest`; the `ci-tooling` CI job does
- `tools/ci/test_differential_fuzz_oracles.py` - Tests that the differential fuzzer refuses to run with a libyal oracle missing when `INSTAR_REQUIRE_LIBYAL` is set, names the tool, package and affected formats when it does, and still degrades gracefully without the variable. It also holds the reader of the structural comparisons' per-arm outcome counters (the VHDX arms and the split VMDK create arm are keyed apart): an arm that reached its comparison and compared none of it fails the run when `INSTAR_REQUIRE_STRUCTURAL` is set, and is logged otherwise. And it holds the create picker's draw guards: the VHDX draw space, the split VMDK draw space (both `twoGbMaxExtent` subformats at every pinned size under 21 GiB, enumerated from the pin and sampled over seeded draws, so a subformat the picker stops drawing fails there rather than silently thinning the arm's coverage), and that only the targets with a pin carry a structural shape. Run with `python3 -m unittest`; the `ci-tooling` CI job does
- `tools/ci/test_extract_fuzz_corpus.py` - Tests the corpus seed builders in `scripts/extract-fuzz-corpus.py`: that a fixture carrying a hostile locator offset cannot abort the nightly seeding run, that the defect it carries survives the reshape, and that a fixture refused for being over the seed cap is reported rather than counted as an absent file. Run with `python3 -m unittest`; the `ci-tooling` CI job does
- `tools/ci/check-glibc-floor.sh` - Fails if a built binary needs a glibc above the published floor (`GLIBC_2.31`, Debian 11; see `docs/installation.md`). Takes the binary as its first argument and defaults to `instar`, so each shipped binary needs its own invocation: both call sites check `instar` and then `src/target/release/instar-fetch`, which the packages and the release tarball also carry. Runs immediately after `make instar` in both `build-and-test` and the release workflow. Do not raise the ceiling to make it pass: it means the release image's base moved, and `src/.devcontainer/build/Dockerfile` must stay on `debian:bullseye`
- `tools/ci/test-check-glibc-floor.sh` - Tests for that check; the `ci-tooling` CI job runs it
- `tools/ci/resparsify-testdata.sh` - Restores the sparse holes git and git-lfs fill with zeros, over `downloaded/` and the five whole-disk image extensions only. Reached through `resparsify-prepared-testdata.sh` after `prepare-testdata.sh` in every job that runs the Python suite over the tree (not `coverage-fuzz.yml`, which compares no allocated sizes), and is also fetched over HTTPS and run by private-ci's testdata image build, which makes its one-argument-whole-tree call a cross-repository interface (see "Test Data Location" in `docs/testing/test-images.md`). Further optional arguments narrow it to named files or to a `--files-from` list, for a tree that is a copy-on-write overlay of an already-sparse image; `--list-extensions` publishes the extension list so a caller filtering its own list cannot carry a second copy
- `tools/ci/test-resparsify-testdata.sh` - Tests for that script in private-ci's calling convention, measuring allocated blocks rather than trusting the exit status -- on the files a narrow run did *not* name as well as the ones it did; the `ci-tooling` CI job runs it
- `tools/ci/test-prepare-testdata.sh` - Tests for `prepare-testdata.sh`'s branches, the `TESTDATA_SOURCE` and `TESTDATA_CHANGED_FILES` it exports, and all three states of the `TESTDATA_REQUIRE_CACHE` guard -- the refusal with the cache absent, the ordinary job proceeding with the cache present, and an unrecognised value being an error rather than a silent "off". git is stubbed and `TESTDATA_CONTRACT_CACHE` relocates the contractual path, so it needs no token, network, testdata or testdata disk, and no case in it is skippable; the `ci-tooling` CI job runs it
- `tools/ci/test-testdata-changed-files.sh` - The other half of that one, against a real git over local bare repositories: proves the changed-file list names every path the update's `reset --hard` rewrote, including the entries that were already stat-dirty because the disk build resparsified them and that no diff of the two trees reports. The stub cannot show which paths git picks, and that choice is what the narrow resparsify rests on; the `ci-tooling` CI job runs it
- `tools/ci/resparsify-prepared-testdata.sh` - The workflow step between `prepare-testdata.sh` and `resparsify-testdata.sh`: reads `TESTDATA_SOURCE` and `TESTDATA_CHANGED_FILES` and calls `resparsify-testdata.sh` in whichever form the prepared tree needs -- the whole tree for a fresh clone or a cache the job did not vouch for, only the paths the update changed for the fleet's testdata disk updated in place. `test-prepare-testdata.sh` feeds it what each of `prepare-testdata.sh`'s branches exports, so a rename on either side fails there. An unset or unrecognised source is an error, never a fall back to the whole tree, because the fallback is the expensive branch. The decision cannot live in `resparsify-testdata.sh`, which reads no environment variable by cross-repository contract, and seven copies of it in YAML would drift with no symptom.
- `tools/ci/test-resparsify-prepared-testdata.sh` - Tests for that step, measuring allocated blocks on the files a run was *not* supposed to touch as well as the ones it was; the `ci-tooling` CI job runs it
- `tools/ci/seed-stestr-timing.sh` - Loads the committed `tests/stestr-timing.txt` into a fresh stestr repository before `stestr run`, so the scheduler bin-packs its workers by measured duration instead of splitting the suite round-robin. A missing or unusable file is not an error (see "The nightly matrix's timing refresh and failure reporting" in `docs/testing/running.md`)
- `tools/ci/generate-stestr-timing.py` - Derives that file from a stestr repository's recorded durations; it must never be hand-maintained
- `tools/ci/compare-stestr-timing.py` - Decides whether a fresh measurement moved materially, in shares of the suite's weight because bin packing is scale-free; exits 0 material, 10 immaterial, 1 error. Also the publication path's validation: a measured test id outside a conservative charset stops the refresh rather than being dropped, because the ids reach a pull request body and the committed file
- `tools/ci/fetch-previous-stestr-timing.sh` - Downloads the most recent earlier night's `stestr-timing` artifact from the nightly workflow's runs on the same branch, skipping the current run and any night whose `measure` job did not succeed; leaves nothing and exits 0 when there is none or the API fails, so the publisher falls back to one night's evidence rather than the job failing
- `tools/ci/publish-stestr-timing.sh` - Opens or updates the one long-lived timing-refresh pull request when a material move has also persisted: with `--previous`, the measurement must be immaterial against the previous night's, and both must be material against the committed file, which holds back a single contended night (its header records the three-night oscillation that made this necessary). Never pushes to `develop`, assigns nobody unless `TIMING_PR_ASSIGNEE` says so, and the same header records why the pull request it opens needs a maintainer to approve its checks
- `tools/ci/report-nightly-matrix-failure.sh` - Files or updates the `test-failure` issue for a failed nightly leg, naming the distro and the failing tests, with separate deduplication keys for a failed timing refresh and for timings that could not be refreshed at all
- `tools/ci/test-seed-stestr-timing.sh`, `tools/ci/test-generate-stestr-timing.sh`, `tools/ci/test_compare_stestr_timing.py`, `tools/ci/test-fetch-previous-stestr-timing.sh`, `tools/ci/test-publish-stestr-timing.sh`, `tools/ci/test-report-nightly-matrix-failure.sh` - Tests for those six; the `ci-tooling` CI job runs them all
- `tools/review-tracking.sh` - Wrapper that finds a `shakenfist/development` clone and passes its arguments to that repository's `scripts/review-tracking.py` (see "Review tracking" above); byte-identical to the template there
- `tools/ci-prune-reviews.sh` - The CI half: `prune-reviews.yml` runs it on `develop` to prune stale marks, import byte-identical reviews from shakenfist/development and commit the result; byte-identical to the template there, and not run by hand
- `tools/mermaid-lint.sh` - Wrapper that finds a `shakenfist/actions` clone and runs its checker, which renders every tracked markdown file containing a mermaid fence in the upstream mermaid-cli container (see "Diagrams" above); the push audit's wave 1 runs it, and `mermaid-lint.yml` reaches the same checker through the `mermaid-lint` composite action
