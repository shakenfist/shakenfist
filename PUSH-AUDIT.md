Thanks for your work on this. I appreciate it. Some final
checks before I push.

## How to use this template

The pre-push audit splits into two waves:

**Wave 1 — mechanical.** Build verification, lint, unit and
functional test suites, and the parts of style conformance
that grep can answer. Always run wave 1 first; wave 2 is
only worth spending on if wave 1 passes.

**Wave 2 — judgment.** Code-quality, test-coverage,
documentation, and security review. Some of this is
mechanical (TODO/FIXME grep, dead-code detection, new
dependencies) and the rest needs sub-agents to read code
and apply judgment. The four judgment agents are
independent and can be spawned in parallel.

The management session reviews all findings, fixes any
issues, and confirms the push.

### Which range to audit

<!-- shared-block: audit-range-rule v1 -->
Audit range (shared block; do not edit -- the canonical copy lives
in shakenfist/development at
`templates/shared-blocks/audit-range-rule.md`):

- Fetch first. The default range runs from the remote-tracking
  default branch to `HEAD`, with three dots. Never diff against a
  local branch: a stale one silently adds other people's work to the
  audit.
- Write each command's range as
  `"${AUDIT_RANGE:-origin/<default-branch>...HEAD}"`, with this
  repository's default branch spelled out. A bare `$AUDIT_RANGE`
  that is unset leaves `git diff` comparing the working tree with
  the index, which is empty on a clean checkout, so every check
  passes over nothing.
- Work that has already landed is outside the default range. Audit
  it from its recorded landings: `<sha>^1..<sha>` for a merge
  commit, `<first>^..<last>` for commits that landed directly. Read
  several landings one at a time and pool the findings, or read the
  union of their diffs. Never use one span from the first landing to
  the last: it also holds unrelated work.
- A sub-agent's shell inherits nothing. Give every reviewer the
  resolved range, or a patch file made from it, including when
  another document sends a reviewer to a brief in this file.
- Every review reports the insertions and deletions it read. An
  empty diff, or totals that do not match the range, means the work
  was not audited, not that it passed.
<!-- shared-block-end -->

In this repository:

- The ordinary pre-push case leaves `AUDIT_RANGE` unset, so every
  command below reads `origin/develop...HEAD`.
- Running as a plan's push-audit phase, that default is empty because
  the phases have merged, and the ranges come from the plan's
  `Merged` column. Of the two forms the audit-range block allows, this
  repository takes one pass per range, pooling the findings, and
  not the union of the diffs: a pass per range keeps each finding
  attributable to the landing that caused it. A
  phase which names several merges has a range for each, and a plan
  with four merges gets four passes.
- `<first>^..<last>` is a first-to-last span, so use it only for
  commits that landed directly as one contiguous run from a single
  push. Direct landings spread over time get one pass each, as
  `<sha>^..<sha>`. A root commit has no parent, so audit it with
  `git show`.
- `AUDIT_RANGE` does not survive from one shell invocation to the
  next, and an unset one quietly falls back to the empty default.
  For a landed-work pass, write the resolved range into each
  command, for example `git diff --shortstat 3797716023^1..3797716023`,
  or set it as a separate statement in the same invocation, for
  example `AUDIT_RANGE='3797716023^1..3797716023'; git diff
  --shortstat "$AUDIT_RANGE"`. A prefix assignment does not work:
  the shell expands the command's own words before applying it, so
  the empty default is still read. Do not rely on an earlier
  `export`.
- Wave 1's first command is
  `git fetch origin develop:refs/remotes/origin/develop`, so the
  remote-tracking ref the default range names is current even in a
  single-branch checkout. A shallow clone must be unshallowed first,
  or the three-dot merge base is wrong.
- A phase whose cell names another repository is audited there, as
  part of the pull request that lands it, and this audit cites that
  one rather than re-running it -- provided that audit exists. If
  that repository's pull request records none, audit the range from
  here. A phase whose cell records paths rather than a range is
  scoped to those paths.
- If a plan's `Merged` column is missing or a cell is blank, stop and
  say so -- that is an unauditable plan. The one legitimate blank (or
  `—`) is the push-audit phase's own row, which stays empty until the
  follow-up pull request records it: the findings pull request where
  there are findings, otherwise the commit which closes the phase.
- Every brief below is handed over with the resolved range written
  into it. A reviewer sent here from another runbook, or to a brief
  which names no command, is given the range the same way.

## Wave 1: Mechanical checks

Run the following, stopping on the first failure:

```
git fetch origin develop:refs/remotes/origin/develop
pre-commit run --all-files
tox
```

`pre-commit` runs flake8, stestr unit tests, and mypy. `tox`
runs the full test matrix including any additional envs
configured (e.g. `genprotos`).

If the diff touches markdown, also render the diagrams:

```
tools/mermaid-lint.sh
```

It is not a pre-commit hook because it needs a docker
daemon, which not every developer machine has, so it is run
here instead. It is the mechanical half of the
`diagram-discipline` rule in wave 2 -- that rule asks a
reviewer whether a diagram should be mermaid, and this asks
mermaid whether the diagram parses. Nothing else in CI reads
a diagram, and a broken one commits cleanly and then renders
as an error box on GitHub and as nothing at all on the
mkdocs site. Check the exit status directly: piping it
through `tail` or `grep` reports the filter's status and
turns every failure green.

If proto files are in the diff, also confirm the generated
stubs are up to date:

```
tox -e genprotos
git diff --exit-code shakenfist/protos
```

Then a few grep-level style checks on the diff. Each pipes `git diff`
into a filter, so an unresolvable range prints nothing and looks
clean. Run this first, unpiped, and read its totals; an error or a
zero is a failed audit, not a pass (a landing which is empty by
construction is the exception; see the exit condition):

```
git diff --shortstat "${AUDIT_RANGE:-origin/develop...HEAD}"
```

Then the checks:

```
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+[^+].{120,}'  # lines > 120 chars
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+[^+].*\bprint\('  # stray print()s in new code
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+[^+].*\betcd\b'  # new etcd references
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+[^+].*\bmariadb\.get_all_[a-z_]+\(' | grep -v '# nopushdown:'  # new bulk-scan pushdown violations
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' ':(exclude)shakenfist/deploy/collection/plugins/modules/*' | grep -nE "^\+[^+].*'''"  # triple single quotes, which the standards forbid outside Ansible modules
```

Exit condition: wave 1 passes when pre-commit, tox, the
mermaid render and proto regeneration (each if applicable),
and the style greps all come back clean, and
`git diff --shortstat` reported a non-zero total, which is
recorded and becomes the figure every wave-2 report is checked
against. A landing which is empty by construction
(an empty `ci: trigger checks` commit, say) is recorded as empty,
with its sha, rather than as a pass or a failure. A pass scoped to
paths takes its shortstat with the same pathspec:
`git diff --shortstat <range> -- <paths>`. If anything fails, fix the cause and
re-run before spending on wave 2.

### Style conformance — judgment portion

The commands above cover what grep can prove. The remaining
style questions need a sub-agent to read code:

| Setting | Value |
|---------|-------|
| Model | sonnet |
| Effort | low |

**Brief for sub-agent (only if wave 1 passes):**

Report the insertions and deletions you read; an empty diff is
reported as such, never passed.

Check `git diff "${AUDIT_RANGE:-origin/develop...HEAD}"` for
adherence to project conventions in `AGENTS.md` and
`docs/developer_guide/standards.md`:

- Python conventions: import ordering, logging via the
  `shakenfist_utilities.logs` pattern, single quotes for
  strings and double quotes for docstrings, 120-char lines.
- Object lifecycle conventions: state machine transitions
  via `state_targets`, `hard_delete()` cleanup, event
  logging via `shakenfist.eventlog.add_event` with the
  correct `EVENT_TYPE_*` constant.
- Database access conventions: every new MariaDB function
  should follow the three-layer pattern — `_direct_*`,
  `_grpc_*`, and a public wrapper that chooses between
  them via `_use_database_service()`. Direct access from
  non-database-daemon code paths is a bug.
- SQL-pushdown discipline (blocking): does any new code
  materialise a full object list with `get_all_*()` and then
  filter in Python where a `WHERE` clause on an indexed
  column could have done the work at the database? New
  `mariadb.get_all_*(` call sites must either route through
  a `find_*` primitive or carry a `# nopushdown: <reason>`
  trailing comment. See
  [docs/operator_guide/database.md](docs/operator_guide/database.md).
- gRPC conventions: proto edits in
  `shakenfist/protos/database.proto`; counter registered
  in the Monitor operations list in
  `shakenfist/daemons/database/main.py`; stubs regenerated
  with `tox -e genprotos`.
- Field rename / unit-change discipline: did any field
  silently change units (e.g. seconds → ms, bytes → KiB)
  without a rename or doc comment?

Report a short list of any violations found. If none, say
"Style checks passed."

## Wave 2: Deeper review

Only run wave 2 after wave 1 passes.

Start with the mechanical sweep on the diff:

```
# TODO / FIXME / HACK / XXX in changed files
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+.*\b(TODO|FIXME|HACK|XXX)\b'

# New `# noqa`, `# type: ignore`, or `pragma: no cover`
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+.*(# noqa|# type: ignore|pragma: no cover)'

# New test functions vs files changed (sanity ratio)
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" --stat | tail -1
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -cE '^\+\s*def test_'

# Documentation files touched (warns if none — the diff may have merited doc updates)
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" --name-only -- 'docs/*' '*.md'

# New direct subprocess / shell calls — might need sanitisation review
git diff "${AUDIT_RANGE:-origin/develop...HEAD}" -- '*.py' | grep -nE '^\+.*\b(subprocess\.|os\.system|shell=True)\b'
```

These report only — they do not block. Treat the output as
input to the judgment agents below.

Then spawn the judgment agents. They are independent and
can run in parallel.

**For a plan which spans repositories, add a fifth agent for the
seams.** The four headings below each read one body of code and ask
whether it is correct, which is the wrong question for a defect that is
correct on both sides of a repository boundary and wrong across it.
That shape keeps recurring for a structural reason: each repository's
tests mock the other, and a mock is written from the same understanding
that wrote the code, so it agrees with the code rather than with the
peer. Two such defects shipped in one feature a month apart, each
hidden by a fixture.

The brief is mechanical. Enumerate every value that crosses a
repository boundary -- each claim of a token, each field of a scraped
or polled record, each document shape, each capability string, each
file format, each URL parameter -- and for each name which repository
writes it, which reads it, which side's tests fix its shape, and what a
change on the writing side would do to the reading side's tests. A
value whose shape is asserted only by fixtures on both sides, with
nothing that reads a real message from the peer, is a finding whether
or not it is currently wrong; so is a value the writer sends and no
reader validates. Expect the answer to be that one end-to-end lane
carries almost all the real coverage, which makes that lane the thing
to protect.

### 2a. Code quality

| Setting | Value |
|---------|-------|
| Model | sonnet |
| Effort | medium |

**Brief for sub-agent:**

Report the insertions and deletions you read; an empty diff is
reported as such, never passed.

The mechanical sweep has already extracted TODO/FIXME
comments, new `# noqa` / `# type: ignore`, and subprocess
calls. Take that report as input.

Add the judgment-level review on the diff (`git diff "${AUDIT_RANGE:-origin/develop...HEAD}"`):

- **Duplicated code:** Are there significant blocks of
  duplicated logic that the mechanical scan can't see?
  Look for copy-paste patterns across MariaDB accessors,
  REST handlers, or daemon run loops.
- **Missed abstractions:** Should any new code be extracted
  into a shared module? Look for logic a second object type
  or daemon would likely need.
- **SQL pushdown (blocking):** Any new `mariadb.get_all_*(`
  call that is not on an existing line and not tagged with
  a `# nopushdown: <reason>` trailing comment must be
  rewritten as a `find_*` call (or as a scoped helper with
  explicit justification). The SQL-pushdown rule is
  blocking, not advisory — the wave-1 mechanical grep
  flags the diff-level occurrences; this brief covers the
  judgment-level cases the grep misses (for example,
  callers that reach through a helper function that itself
  scans). See
  [docs/operator_guide/database.md](docs/operator_guide/database.md)
  for when each entry point applies.
- **Cached FK list pattern (blocking):** Any new
  `list[str]` / `list[UUID4]` field on a
  `shakenfist/schema/*_attributes.py` model — and any new
  `add_*` / `remove_*` mutator pair on the owning object
  that appends to or removes from it — should prompt the
  reviewer to ask: *is this a list of child-object UUIDs
  that a `WHERE <fk> = ?` query against the child table
  could provide live?* If yes, the property must be
  query-backed and the cache column must not exist. Two
  such caches (`network_attributes.networkinterfaces`,
  `instance_attributes.interfaces`) have already been
  replaced by one indexed query against the child table,
  which also removed an N+1 hydration loop from every
  caller, and a third (`node_attributes.daemons`) by a
  query against `node_daemon_states`; legitimate non-FK
  list fields (e.g. `namespace_attributes.trust`) are not
  flagged. See
  [docs/operator_guide/database.md](docs/operator_guide/database.md),
  "Cached Child-UUID Lists Are Not Stored".
- **Three-layer pattern:** Does every new MariaDB function
  have the direct/gRPC/public trio, with the corresponding
  counter registered and proto definition (if needed)?
- **Triage the mechanical findings:** for each
  TODO / noqa / type:ignore the sweep flagged, say
  blocking or advisory and why. Skip ones inside test
  modules unless they disable coverage on production code.

<!-- shared-block: python-version-discipline v1 -->
Python version and typing (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/python-version-discipline.md`):

- No syntax or standard library API newer than the floor in
  `requires-python`. Structural pattern matching, `X | Y` unions in
  annotations evaluated at runtime, `tomllib`, and
  `datetime.UTC` each raise on an interpreter the package still
  claims to support, and none of them fail in CI when CI runs only
  the newest version. This is the finding to look for first: it is
  a real break on a real user's machine, not a style point.
- New and modified code carries type hints, and mypy is expected to
  be clean over it. A project part way through a staged rollout is
  held to the new code, not to the whole tree.
- Prefer the walrus operator and f-strings where they make the code
  read better, subject to the floor above.
- Raising the floor in `requires-python` is a supported-platforms
  decision, not a convenience: it drops users. If it is genuinely
  right, the platforms table, `requires-python` and
  `constraints.python` in `renovate.json` all move together.
<!-- shared-block-end -->

<!-- shared-block: log-context v1 -->
Log context (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/log-context.md`):

- A warning or error about a request, connection or object says
  which one it was, and who asked, using what is in scope at that
  point. "Token is invalid, denying connection" with no client
  address is a finding: nobody can act on it.
- Attach the context once, where the request arrives, and log
  through that logger from then on, adding to it as more becomes
  known. Fields repeated at each call are the ones a new call
  forgets.
- Use the logger's structured fields rather than message text
  where it has them, and the names other components already use
  for the same thing, so that one query follows a request across
  all of them.
- Choose fields by name. Never log a whole request or object: it
  may carry a token, ticket or password.
- A message with no requester or object behind it, such as one
  about startup or configuration, needs none of this.
<!-- shared-block-end -->

<!-- shared-block: embedded-languages v1 -->
Embedded languages (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/embedded-languages.md`):

- A program in one language does not live inside a file of another:
  no Python in a shell heredoc or a `python3 -c` string, no shell
  script in a Python string. Linters, type checkers and reviewers
  read a file as the language its name says, so nothing checks the
  embedded program, and the container's quoting rules become traps
  inside it.
- The fix is to do the job in the container's own language, or to
  move the program to a file of its own that takes arguments. Length
  is not a defence: a short program is a short file.
- These are not findings:
  - Shell in a workflow `run:` step, a Makefile recipe or a
    Dockerfile, where the format requires it. More than about five
    lines is a candidate to move into a script, not a finding that
    needs a marker.
  - A short filter in awk, sed or jq, a regular expression or a
    database query: languages made to be written inside another.
  - Inline assembly through a language's own facility for it.
  - Text that is data where it sits: a fixture fed to the tool under
    test, or a template for a file being generated. A program the
    container writes out only in order to run it is not data.
- Anything else needs an exception at the site, in a comment reading
  `audit-ok: embedded-languages -- <reason>`. The reason says why a
  separate file cannot work, such as a script that must reach a host
  as one self-contained file. An embedded program with no marker, or
  a marker whose reason is only brevity or convenience, is a finding.
<!-- shared-block-end -->

<!-- shared-block: comment-proportion v2 -->
Comment proportion (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/comment-proportion.md`):

- A comment or docstring earns its length by saying what the code
  cannot: the contract, the units, the failure modes, the reason a
  surprising choice is correct. Restating the code in prose is not
  documentation.
- A comment describes the code as it is now. What a block replaced,
  what was removed and which fix came when belong in the commit
  message, not the comment.
- The one exception is a previous mistake that must not be made
  again and that the implementation does not make obvious. It is
  written as the lesson ("do not X: Y happens"), not as the story
  of learning it.
- Measurements, figures, comparisons of alternatives and prose
  about user-visible behaviour go stale in a comment: they belong
  in `docs/`, the comment keeping the conclusion and a pointer.
- When the code a comment describes changes, rewrite the comment to
  fit. A paragraph appended to an existing comment is a finding.
- Treat as candidates any added comment or docstring that is longer
  than the code it documents, and any comment block over roughly
  fifteen lines attached to a body under ten. These are candidates,
  not verdicts -- a subtle algorithm, a public API contract, or a
  hard-won bug explanation can justify the length. In configuration
  (a workflow, an action, an Ansible task) the commented code is
  often one line, so the test is whether each sentence is still a
  constraint on that line.
- Where the length is not justified the finding is advisory, and
  the fix is to cut the restatement rather than delete the comment:
  keep the why, drop the line-by-line narration of the what.
- Where a repository's `source-size-ratchet` baselines comment
  blocks, it ratchets their length alone, so a block the length
  rule accepts can still fail the hook. That asks for a baseline
  entry with a reason in the pull request, not a shorter comment.
<!-- shared-block-end -->

<!-- shared-block: source-file-size v3 -->
Source file size (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/source-file-size.md`):

- Where a repository tracks whole-file human review, a file's cost
  is its length times how often it is touched: every change
  discards the review of the whole file, and the next session
  re-reads all of it. That, rather than taste, is why length is
  worth raising in review at all.
- Treat a source file over roughly 800 lines as a candidate to
  split, and one over roughly 1,500 as wanting a stated reason to
  stay whole. These hold whether or not a repository tracks review
  per file: tracking is what makes the cost repeat and become
  measurable, not what makes a long file expensive to read.
- There is no cap, and no file is ever forced to split: a file
  already over 1,500 lines may stay exactly that long. What it may
  not do is grow more than 5% past its baseline entry, and no file
  may cross 1,500, without a reviewed edit to the repository's
  baseline of oversize files -- the ratchet in
  shakenfist/development's `templates/source-size-ratchet/`
  checks that on every commit.
  Raising an entry is allowed: it is the stated reason, asked for
  where a reviewer cannot scroll past it. Where a repository has
  not adopted the ratchet, the push auditor applies the same rule
  by hand.
- The push auditor reads the files the diff touches, not only the
  diff. A branch that grows a file already over 800 lines is a
  finding to raise even when its own addition is small, because
  per-diff review is how slow growth gets past: every step looks
  reasonable on its own. Under 1,500 the finding opens a question
  rather than recording a defect. A raised baseline entry is
  reviewed as the decision it is, and its reason belongs in the
  pull request description.
- Generated files, vendored trees and protocol or data tables are
  exempt: they are not read the way source is, and a tool that
  counts them -- the ratchet included -- is measuring the wrong
  thing, so they belong in its exclusion list, not its baseline.
- Split along a seam that already exists -- one module's public
  entry point, one check, one subcommand, one endpoint -- so that
  a later change touches one of the pieces rather than all of
  them. A file split at a line number rather than at a seam is
  worse than the long file it replaced.
- Length is never reduced by deleting the comments and docstrings
  that explain why the code is the way it is. Those are what make
  a long file reviewable, and trading them for a line count makes
  the review worse while making the number better. A diff that
  shrinks a baselined file by deleting rationale comments or
  docstrings is a finding, not a win: the ratchet counts lines and
  cannot tell the difference, so the reviewer has to. Cut
  duplicated scaffolding first; see `comment-proportion` for what
  earns its length.
<!-- shared-block-end -->

- In this project the size ratchet is adopted: the
  `source-size-ratchet` hook and CI job fail a file over 1,500 lines
  that has grown more than 5% past its entry, or has none, in
  `tools/source-size-baseline`, and a comment block over fifteen lines
  that has grown past its file's entry, or whose file has none, in
  `tools/comment-block-baseline`. The push auditor checks that the
  pull request description gives the reason for each raised entry.

<!-- shared-block: plan-references-in-code v2 -->
Plan references in code (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-references-in-code.md`):

- Code, comments, docstrings, test names, fixture descriptions and
  configuration describe the software as it is now. Which plan,
  phase, step or decision produced a line is history, and the plan
  and the commit log already keep it. Do not write "added in phase
  5", "per decision 3", "pending step 5f" or "the phase-4 leaks
  pass": a reader of the code has not read the plan, and the
  number tells them nothing.
- A bare plan label is the same defect as the spelled-out citation:
  `D13`, `P7` (where a phase plan renumbers its decisions to avoid
  colliding with its master plan's), `F5` and `N1` (a survey's
  findings and its census). The citing file usually does not name its
  plan on the same line, so the pointer does not resolve even with
  every plan still in the tree. Retirement erases the referent
  silently: plan retirement rewrites `PLAN-*.md` pointers because
  they are machine-visible, but nothing machine-visible points at a
  bare `D5`.
- Where a comment cites a plan to explain why the code is the way
  it is, the explanation belongs in the comment. Write the reason
  -- the constraint, the measurement, the failure it prevents --
  and drop the citation. A pointer standing in for the reasoning
  costs every reader a detour, and rots when the plan is archived
  or renumbered.
- A plan link is acceptable only for work that is not built yet: a
  deliberate gap or refusal whose lifting is planned, where
  "deferred; see `PLAN-foo.md`" tells the reader the gap is known.
  The link comes out when the work lands. Prefer an issue link
  where one exists, and write a plan in another repository as an
  absolute URL; the `plan-source-references` audit checks that
  these links resolve.
- Plan documents and commit messages may cite phases and decisions
  freely; recording that history is their job.
- "Phase" in its ordinary sense -- a two-phase commit, a compiler's
  link phase -- is not a plan reference.
- A plan reference a diff adds to code is a finding to fix before
  pushing. References on lines the diff does not touch are backlog,
  not findings against the change.
<!-- shared-block-end -->

Report findings as a bullet list. For each finding, state
the file, line, and whether it's blocking (must fix before
push) or advisory (can address later).

### 2b. Test review

| Setting | Value |
|---------|-------|
| Model | sonnet |
| Effort | medium |

**Brief for sub-agent:**

Report the insertions and deletions you read; an empty diff is
reported as such, never passed.

Review the diff (`git diff "${AUDIT_RANGE:-origin/develop...HEAD}"`) for test coverage:

- Does every new public function or significant code path
  have unit test coverage?
- For anything behavioural (lifecycle transitions, cluster
  operations, REST endpoints), is there functional coverage
  in `shakenfist/deploy/shakenfist_ci/cluster_ci_tests`? Shakenfist prefers
  functional tests to unit tests when we can only have
  one.
- Do the tests include adversarial cases (malformed input,
  empty namespaces, duplicate UUIDs, state transitions from
  terminal states, concurrent deletion)?
- Are there any assertions that test implementation details
  rather than behaviour (fragile tests that will break on
  refactors)?
- Are there any new modules or functions with zero test
  coverage that should have at least basic tests?
- If the change adds a feature with an off switch -- an empty
  config default, a capability token, an optional integration --
  is the **disabled** configuration tested? It is the state most
  deployments are in and the one most easily left untested,
  because the people building the feature are running it turned
  on. The Kerbside VDI console token work shipped three defects
  from that one configuration, found by hand over five weeks:
  a capability advertised while its endpoint 404'd, a malformed
  fallback file nobody parsed, and a key-fetch failure which
  deleted a console inventory. Each was cheap to test and none
  was tested.

Also verify:
- All existing tests still pass (wave 1 already confirmed
  this, so just check the wave 1 result).
- If the change touches instance lifecycle, networking, or
  the database daemon, note which `cluster_ci` tests in
  particular would exercise the new behaviour and whether
  they should be run before push.

<!-- shared-block: functional-test-coverage v1 -->
Functional test coverage (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/functional-test-coverage.md`):

- The standard is "do we run the code to do the real thing, and
  does it work as intended". Every subcommand exposed on the command
  line, and every endpoint exposed by an API, should have a test
  that exercises it for real rather than against a mock of itself.
- For a change that adds or alters user-visible behaviour, the
  question to answer is which functional test would have failed
  before it and passes after. If there is none, that is the finding,
  and it is a finding about this change rather than a note for
  later.
- Unit tests are held to no coverage percentage, but a branch that
  is reachable from outside the process and has no test is worth
  naming. Error paths and argument validation are where this bites:
  they are the code most often written once and never run again.
- Mocking the system under test proves nothing. Mock the boundary --
  the network, the clock, the hypervisor -- and let the code being
  tested actually run.
- Where a gap is real but out of scope for the change in hand, say
  so plainly and record it, rather than silently widening the
  change or silently leaving it unsaid.
<!-- shared-block-end -->

<!-- shared-block: test-tooling-separation v1 -->
Test and tooling separation (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/test-tooling-separation.md`):

- For each test the change adds or moves, ask what it guards: does
  an operator or user run it, or does only this repository? Tests of
  our own scripts, CI workflows, functional suite helpers, lint
  configuration and documentation checks are of the second kind.
- In a Python package those live in a `tools/` directory beneath the
  package's `tests/`, so that a reader can tell which tests cover
  production code. One among the product tests is a finding.
- What a test guards decides it, not what it imports. A tooling test
  may import product code, and the `test-tooling-separation` audit
  cannot see that it is misplaced, so look for that case.
- Shipped templates, example configuration and deployment roles are
  product. So is a test holding product code and its documentation
  together.
- No product test imports from the tooling tests. A helper both need
  sits above the two.
- This does not apply to a repository whose product is its tooling,
  or to tests which sit outside a Python package.
<!-- shared-block-end -->

<!-- shared-block: evidence-controls v1 -->
Evidence discipline (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/evidence-controls.md`). This applies both to
the change under review and to the findings you report about it:

- A negative result asserted without a positive control is a
  finding. "Not found" and "the query never ran" are
  indistinguishable from the result alone, so a change that reports
  nothing found must also show something being found through the
  same code path. For a pattern-based check, show the pattern
  matching a line you know is present; a judgment review satisfies
  this by naming the files it read.
- A claim says what was compared, not what kind of check was run.
  "Matches HEAD plus the one staged file" is the claim; "verified
  against HEAD" implies more than was done, and the gap between the
  two is where overclaiming lives.
- Where a document asserts a count drawn from a file, the
  reconciliation is an explicit step and the command that did it is
  recorded. A figure and its evidence in separate files drift
  silently, and a reader cannot repeat a check nobody wrote down.
- A checksum proves the bytes are the ones stored. It cannot prove
  the right bytes were stored, so treat integrity and correctness
  as separate questions with separate evidence.
- Coordinating with other agents or sessions follows `docs/swarm.md`
  in shakenfist/development.
<!-- shared-block-end -->

Report findings as a bullet list grouped by file.

### 2c. Documentation review

| Setting | Value |
|---------|-------|
| Model | sonnet |
| Effort | medium |

**Brief for sub-agent:**

Report the insertions and deletions you read; an empty diff is
reported as such, never passed.

Check that documentation matches the current code state. Read
the diff (`git diff "${AUDIT_RANGE:-origin/develop...HEAD}"`)
and verify:

<!-- shared-block: readme-discipline v2 -->
README discipline (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/readme-discipline.md`):

- New user-visible features are documented in `docs/` (and
  `ARCHITECTURE.md` / `AGENTS.md` where appropriate), not by
  adding bullets to `README.md`.
- `README.md` is a pitch: what the project is, who it is for,
  minimal installation instructions, a small number of usage
  examples, and curated absolute links into `docs/`. It only
  changes when the pitch, the install story, or the
  documentation links change.
- README growth is itself a finding: if the diff adds README
  content that belongs in `docs/`, flag it as blocking and
  move it.
- A short section near the end that says where to arrange
  paid support, commercial development or sponsorship is part
  of the pitch, not growth. Keep it to a few lines and link to
  the page that holds the details, rather than copying them.
<!-- shared-block-end -->

<!-- shared-block: llm-doc-discipline v1 -->
AGENTS.md and ARCHITECTURE.md discipline (shared block; do not
edit -- the canonical copy lives in shakenfist/development at
`templates/shared-blocks/llm-doc-discipline.md`):

- `AGENTS.md` is a working guide: the conventions, invariants and
  gotchas an agent cannot infer by reading the code, plus curated
  links into `docs/`. It is loaded into every session, so every
  line costs context on every task.
- `ARCHITECTURE.md` is a map: the component inventory, how data
  moves between components, and why the shape is the way it is.
  A deep dive on one subsystem belongs in `docs/`, where humans
  benefit from it too.
- One canonical home per fact. If `docs/` covers it, link to it
  instead of restating it -- and the same rule applies between
  `AGENTS.md` and `ARCHITECTURE.md`.
- Neither file is a reference manual, a runbook, or a changelog.
  CLI flags, configuration keys, wire protocols, step-by-step
  procedures and plan history go to `docs/`.
- Growth in either file is itself a finding: if the diff adds
  content that belongs in `docs/`, flag it as blocking and move
  it.
<!-- shared-block-end -->

- In this project, the structural changes that reach
  `ARCHITECTURE.md` are new or modified modules, daemons,
  object types and gRPC services; the conventions that reach
  `AGENTS.md` are new dependencies, build commands and
  invariants.
- `docs/` content is in sync — in particular,
  `docs/operator_guide/database.md` for schema changes,
  `docs/operator_guide/` for new operator-visible
  behaviour, and `docs/developer_guide/` for new internal
  patterns.
- State machine docs match the code: if the diff changes any
  object's `state_targets` map (a state added or removed, or a
  transition added or removed), verify
  `docs/developer_guide/state_machine.md` still matches. Each
  object's state list and its mermaid diagram must reflect
  exactly the states and transitions in the corresponding
  `state_targets` dict — including the creation transition
  (the `None` key) and any recovery edges. This audit is
  worth a quick pass even when the diff does not touch
  `state_targets`, as the diagrams have drifted from the maps
  before.

<!-- shared-block: diagram-discipline v1 -->
Diagram discipline (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/diagram-discipline.md`):

- A diagram of *structure or flow* -- components and the arrows
  between them, an ordered exchange of messages, a state machine
  -- is written as a fenced `mermaid` block, not drawn in ASCII.
  GitHub renders those natively and the mkdocs sites render them
  through `pymdownx.superfences`, so the same source is a picture
  in both places.
- Not every box of characters is a diagram. These stay as plain
  code fences, because mermaid cannot express them and would lose
  what they show: directory and file trees; memory maps, address
  space layouts and register or bit-field diagrams, where column
  alignment carries the meaning; wire-format and on-disk byte
  layouts; captured terminal output; and tables. The test is
  whether the picture is nodes and edges. Something that is a
  table with lines drawn on it is a table.
- Pick the diagram type that matches the claim: `flowchart` for
  components and data flow, `sequenceDiagram` for an ordered
  exchange between parties, `stateDiagram-v2` for a state
  machine, `erDiagram` for data relationships. A sequence drawn
  as a flowchart has thrown away the ordering it existed to show.
- A new ASCII box-and-arrow diagram in the diff is a finding.
  Converting one the diff already touches is in scope; converting
  every other diagram in the file is not, because a sweep is its
  own change and its own review.
<!-- shared-block-end -->

<!-- shared-block: reading-guide-discipline v1 -->
Reading guide discipline (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/reading-guide-discipline.md`):

- Where the project carries a reading guide,
  `docs/reading-guide.md` is an order to read its code in and
  what to look at in each file: the invariants a file keeps,
  where a mistake would be subtle, and what to read beside it.
  The top-level `README.md` links it, so somebody who was never
  told finds it anyway. The `reading-guide` consistency
  criterion decides which projects need one; this is what review
  asks of it once it is there.
- A diff that adds, moves, splits or renames a file the guide
  names leaves the guide wrong, and a guide describing code that
  is not there is worse than none. Fixing it belongs in the same
  branch; leaving it is a finding.
- The guide names code by symbol rather than by line number, and
  states the conventions that hold everywhere once, at the
  front, rather than a file at a time.
- **If the guide has to explain something that makes no sense,
  the finding is in the code and not in the guide.** A seam that
  has to be apologised for, a flow the reader is walked around
  rather than through, a file whose contents can only be
  explained by how it came to be: write the explanation down,
  and then raise the refactor it is asking for. A reading guide
  is the cheapest structural review a project gets -- nothing
  else makes somebody state, in order and in prose, what each
  part of the system is for -- and a design that cannot survive
  being stated that way has already told you something.
- That refactor is a finding, not a blocker on the branch under
  review. Say how large it looks and where it should land --
  here, or as a plan of its own -- and leave the decision with
  the operator.
<!-- shared-block-end -->

<!-- shared-block: plan-phase-references v1 -->
Plan phase references (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-phase-references.md`):

- Documentation outside plans directories describes the current
  state of the software, not the history of how it was built. Do
  not write "implemented in phase 5" or "since phase 3 of the
  two-tier CI plan": a reader wants to know whether a feature
  exists, not which phase of which plan delivered it.
- If a documented behaviour is implemented, describe it plainly.
  If it is planned but not yet implemented, link to the master
  plan in `docs/plans/` instead of citing a phase number.
- Reserve the word "phase" for plan documents. A procedural
  document describing a live multi-stage process (a release
  runbook, say) should call its stages "steps" or "stages", so
  that a phase reference in `docs/` is always a plan smell.
- The consistency audit greps `README.md` and `docs/` (excluding
  plans directories) for "phase <number>". Append
  `<!-- audit-ok: phase-reference -->` to a line only when the
  reference is genuinely not about an implementation plan.
<!-- shared-block-end -->

- That audit runs out-of-band, from the daily consistency audit in
  `shakenfist/development`, not from anything in this repository's
  `tools/` or pre-commit configuration. Its current findings against
  this tree are tracked as issue #3732.

- Plan files in `docs/plans/` are up to date — completed
  phases marked complete, deferred items listed, and the
  *Master plans* table in `docs/plans/index.md` reflects
  reality (one row per master plan: status and phase
  arithmetic, not a row per phase).
- If database schema changed, verify there is migration
  guidance (either in-tree migration code or a documented
  upgrade path).
- Release notes carry only what a reader upgrading between
  those two versions has to know: the highlights, the
  breaking changes, and what an operator must do. They are
  not a merge log. A new entry states what changed and what
  to do about it, and links the operator or developer guide
  for the detail -- it does not restate the design
  rationale, the measurements, or the per-metric and
  per-setting reference that guide already carries, and it
  does not narrate the path development took within the
  release ("earlier in the cycle X, then Y"), which nobody
  upgrading from the previous version ever saw. An entry
  that reads as a design note, or that repeats a required
  action a sibling entry already states, is a finding.
- **Release notes have a maximum size.** A GitHub release
  body is capped at 125,000 characters and is silently
  truncated mid-word above it, so a file that is pasted into
  a release and is near that cap ships incomplete. The
  v0.7-to-v0.8 notes reached 163,000 characters and the
  published release lost its last 800 lines that way.
  Check the size of any release-notes file the diff grows:

```
wc -c docs/release_notes/*.md
```

  Over about 100,000 characters, cutting low-value entries
  is the fix, not raising the ceiling -- and a file that
  long is evidence the entries are at the wrong altitude.

Report findings as a bullet list. "No documentation gaps
found" is a valid answer.

### 2d. Security review

| Setting | Value |
|---------|-------|
| Model | opus |
| Effort | high |

**Brief for sub-agent:**

Report the insertions and deletions you read; an empty diff is
reported as such, never passed.

Security review of the diff (`git diff "${AUDIT_RANGE:-origin/develop...HEAD}"`). This requires
careful judgment — read the actual code, not just the diff
summary.

Check for:

- **Authentication and authorisation:** Does every new
  REST endpoint and gRPC method enforce JWT validation
  and namespace authorisation? Is the
  `@external_api.base.requires_namespace*` decorator (or
  equivalent) applied? Can a caller in namespace A read or
  mutate objects owned by namespace B?
- **Input validation:** Are API inputs (namespace names,
  instance metadata, source URLs, artifact names) validated
  before use? Could malformed input cause unhandled
  exceptions or bypass checks? Watch for `.get()` with
  implicit default where a required field is expected.
- **SQL injection:** All MariaDB access should go through
  SQLAlchemy parameterised queries. Any f-string or
  string-concatenated SQL is a finding. Any use of
  `text()` with interpolated user input is a finding.
- **Shell and subprocess safety:** Are user-controlled
  values passed to subprocess calls, `os.system`, or shell
  templates without sanitisation? Any new `shell=True` is
  a finding unless the command string is a constant.
- **Credential and secret handling:** Are passwords, JWT
  secrets, or database credentials logged, persisted to
  events, or returned in API responses? The event log is
  particularly dangerous because it is broadly readable.
- **Resource exhaustion:** Could a malicious caller cause
  unbounded memory growth (e.g. via a very large artifact
  list), file descriptor leaks, or daemon CPU spin? Look
  for unpaginated `get_all_*` calls in hot paths and
  missing timeouts on external operations.
- **Concurrency:** Are there new shared-state patterns or
  lock acquisitions? Could they deadlock with existing
  locks? Is lock ordering documented or obvious?

<!-- shared-block: path-traversal-review v1 -->
Path construction from outside data (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/path-traversal-review.md`):

- Treat as a candidate any filesystem path built from a value the
  process did not choose: a request parameter, an image name, tag or
  digest, a layer path, an archive member name, a filename out of a
  configuration file or a database row.
- The question is not whether the value looks dangerous but whether
  the resulting path is *proved* to stay inside its intended base
  directory. Resolve the joined path with `os.path.realpath()` and
  verify it still starts with the base; a check on the untrusted
  component alone is defeated by symlinks and by encodings the
  check did not anticipate.
- Prefer a helper that cannot be forgotten at a call site --
  `safe_path_join()` in occystrap, or the framework's own
  (`send_from_directory` in Flask) -- over an inline guard repeated
  at each join.
- Archive extraction is the case most often missed: a member name
  inside a tarball or zip is attacker-controlled in exactly the same
  way as a request parameter.
- Where a bare join is correct because every component is
  process-chosen, say so in a comment rather than leaving the
  reader to re-derive it.
<!-- shared-block-end -->

Report findings with severity (critical / high / medium /
low / informational). For each finding, state the file,
line, the vulnerability class, and a recommended fix.

## Management session checklist

After all agents complete, the management session should:

- [ ] Wave 1 passed (pre-commit, tox, proto stubs fresh,
      style greps clean).
- [ ] Every reviewer reported insertions and deletions, and
      the totals match the audited range(s).
- [ ] Wave 2 findings reviewed.
- [ ] Any blocking findings from 2a/2b/2c have been fixed
      and re-verified.
- [ ] Any security findings from 2d have been assessed —
      critical and high must be fixed before push.
- [ ] The commit history is clean (no fixup commits that
      should be squashed, no accidental files, no WIP
      messages).
- [ ] The branch is up to date with the target branch
      (rebase if needed).
- [ ] Ready to push.
