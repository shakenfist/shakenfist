# Audit: mermaid diagrams linted in CI

## What we check

A repository whose markdown contains any `mermaid` fence runs the
shared mermaid lint action from a CI workflow, as
`uses: shakenfist/actions/mermaid-lint@main`.

"Its markdown" is every `*.md` file in the index, which is the set the
checker lints: a diagram in a plan or under `vendor/` counts, and one
in an ignored or untracked tree, such as a Rust registry cache, does
not. A repository whose index git cannot list reports `error` rather
than being called diagram-free.

That is the whole of what CI must run. The container pin, the fence
rules, the exclusion handling and the exit-status handling all live in
the action; the one thing a repository still carries a copy of is the
by-hand wrapper at `tools/mermaid-lint.sh`, which is compared with the
template, below. Two failures get their own message rather than being reported as "no
lint": a repository still running its own `tools/mermaid-lint.sh` from
a workflow -- the shape every adopter had before the checker moved,
and the reason nine of them carried four versions of it -- is told
which workflow holds the step and what to replace it with; and one
calling the action at a ref other than `@main` is told about the ref,
because the fleet consumes `shakenfist/actions` at `@main` and a lane
pinned elsewhere looks green forever while taking no fixes.

### The action's own repository

One repository is judged differently, and it is the one the action
lives in. `shakenfist/actions` calls `./mermaid-lint` -- a relative
`uses:`, which resolves the action and the script it wraps at the pull
request's own version. A `@main` step there would run the shipped
checker against the pull request that changes the checker, so the one
lane in the fleet that exercises its container half before everybody
else receives it would be testing the version it had already shipped.
That lane is the whole reason the half downstream of `docker run` has
any pre-merge test at all: the unit tests stub docker, so the
entrypoint override, the puppeteer config, chromium under a uid with
no passwd entry, `--network none`, the per-file timeout and the stack
trace trim were first exercised by a deploy to the entire fleet.

So the criterion accepts `./mermaid-lint` in that repository and
nowhere else, and for the same reason it stops reporting
`tools/mermaid-lint.sh` run from a workflow there as a stale copy:
that file is not a copy of the checker, it is the checker, and the
repository's lane runs it twice deliberately -- once through the
action, and once by name on a fixture broken on purpose, because a
green render proves the renderer rendered rather than that it would
have reported a failure had there been one.

The exemption keys on the repository's org and name rather than on
anything readable in the step, because the step cannot distinguish
the two cases: in an adopter a relative call is a vendored copy of the
action, which is one checker per repository and the state this
criterion exists to end. A fork, or anybody else's repository that
happens to be called `actions`, is therefore judged as an adopter.
That is the safe direction -- it is told to call the action at `@main`,
which is right for everyone not shipping the checker.

Until this was modelled the criterion could not be satisfied by
`shakenfist/actions` at all, and the remedy it named would have broken
the lane it was complaining about.

The file at `tools/mermaid-lint.sh` is deliberately *not* required.
Every adopter keeps one, as a wrapper that finds a
`shakenfist/actions` clone and runs the checker out of it, which is
how a developer lints a diagram by hand. But it is not what CI runs,
so requiring it would report a repository whose diagrams are linted on
every pull request as one whose diagrams are not, and the remedy it
named would change nothing.

A wrapper that *is* there is compared with
`templates/mermaid-lint/mermaid-lint.sh` byte for byte, which is a
different requirement rather than the same one restated: nothing in
the wrapper is a per-repository choice -- it finds a clone and execs
the checker, and what varies between repositories is
`tools/mermaid-lint-exclude` and the workflow's path filter, which it
does not read -- so a copy that differs is a second version of the
by-hand command rather than an adaptation. The comparison runs only
where the lane itself passes. Everywhere else the remedy is already
to copy the template directory, which brings the wrapper with it, and
naming both faults at once would have a reader replace a workflow that
is right.

The template is read from the audit's own checkout, and one it cannot
read reports `error`: reading it as "no template" would pass every
adopter.

Two cases are exempt. The action's own repository holds the checker
itself at that path, so comparing there would tell the one repository
that ships it to overwrite it with the stub that looks for it; the
exemption is on the repository's identity, for the reason given above.
And a repository with no wrapper is not compared with one, because
absence is not drift: "no wrapper" means no file the audit may read,
so a link out of the clone or an oversize file is absence too, since
the containment rule decides what a check may read.

Mermaid fails at *render* time, not at commit time. A diagram with a
syntax error commits cleanly, passes actionlint, shellcheck, flake8
and skillsaw alike, and then shows an error box on GitHub and nothing
at all on the mkdocs sites. Nothing else in CI reads a diagram, so
until this check existed a broken diagram was found by whoever next
looked at the page.

One checker, not one per repository. A workflow step each project
wrote itself would mean each inventing its own invocation of a
container; a script each project copied meant each carrying its own
version of the rules, which is what happened -- and the criterion that
asked only whether the file was present could not see it. A caller
stub is the one shape a presence check measures completely.

A diagram is recognised by a ```` ```mermaid ```` fence: backticks,
with no space before the language. That is deliberately narrower than
markdown allows, because it is what `mmdc` recognises -- a
`~~~mermaid` block renders nothing and exits zero, so counting one
would mark a repository covered for a diagram its linter never sees.

The checker draws the same line, and then goes further than the audit
can: where the audit merely declines to count a fence `mmdc` cannot
read, the checker refuses it. There are four such fences
-- a tilde-fenced block, one written as ```` ``` mermaid ```` with a
space before the language, one opened with four or more backticks, and
one carrying anything after the language, as in
```` ```mermaid title=x ````. GitHub renders all four as diagrams even
though `mmdc` reads nothing in any of them, so failing open would ship
an unlinted diagram through the exact gap the linter exists to close.

The first two failed open as a skip: the run printed "nothing to
lint" and exited zero. The last two were worse and were found by the
automated reviewer on instar#545 rather than by design -- the file was
*selected*, sent to the renderer, found to contain no chart, and
reported `ok` inside the "Linting N file(s)" count. A diagram nobody
rendered, wearing the shape of one that rendered cleanly.

Instead the script names the file, the line and what to change and
exits 1, alongside any parse errors from the same run; a refusal
outranks the renderer's status, so a broken diagram is never reported
under a failed image pull's 125. A fence with more than one fault is
told the target form outright, since naming the first correction only
sends the author round again.

The audit's regex and the script disagree about two of the four, and
in the safe direction both times. `````mermaid` does not match
`MERMAID_FENCE_RE`, so a repository whose only diagram is written that
way is N/A here and red in the lane -- the tilde direction again.
```` ```mermaid title=x ```` does match, so such a repository is
counted as having diagrams, told it needs the lane, and then told by
the lane to fix the fence. Neither outcome calls a repository covered
for a diagram nothing renders, which is the property that matters.
The checker's own tests in `shakenfist/actions` pin that behaviour by
running it; this repository's `MermaidLintCiTest` pins the audit's
narrower answer, case for case, so the pair that disagrees is visible
from either side.

The two therefore give deliberately different answers to the same
input, and a repository whose only diagrams are tilde-fenced sees
both: N/A here, red in the lane. That is the intended direction. The
reason the audit does not count such a block was that counting one
would call the repository covered for a diagram nothing renders;
refusing the block removes the diagram rather than the coverage.

The script classifies fences by tracking fence state rather than by
matching lines, so a fence shown inside a longer fence is an example
rather than a diagram -- otherwise a page documenting this rule would
fail the repository that wrote it. Nesting is the only way to quote a
fence: indented code blocks are deliberately not modelled, because
four spaces before a fence is far more often a diagram inside a list
item, which must still be linted, than a diagram being quoted. Prose
is safe by a separate rule -- a backtick fence's info string may not
contain a backtick, so a line opening with an inline code span is not
a fence -- without which such a line would open one that never closes
and hide every diagram below it.

Blockquotes are the one place the two halves agree and both are
wrong. Neither the regex nor the script looks past a leading `>`, so
a diagram inside a blockquote is N/A here and skipped rather than
refused there, while GitHub renders it and `mmdc` reports "No mermaid
charts found" for the same file -- measured, not assumed. It is
therefore the fail-open shape the tilde and spaced refusals exist to
close, left open deliberately: because the two halves agree, no
repository is called covered for a diagram nothing renders, and
refusing a blockquoted fence means deciding what a fence nested
inside a blockquoted fence is, which is a rule with its own blind
spot. Blockquoted diagrams are vanishingly rare; a repository that
grows one should promote it to the top level rather than wait for
this to be modelled.

The audit's regex is a line match and has no notion of nesting at
all, which is a divergence with no consequence: a repository whose
only ```` ```mermaid ```` fence is a nested example is asked for a
linter that then finds nothing to lint, and passes.

Repositories with no mermaid diagrams are N/A. This is a check on
diagrams that exist, not a requirement that every project have some;
`diagram-format` is what moves a repository from hand-drawn diagrams
into this check's scope.

### Why a container

`mmdc` renders through puppeteer and so needs a browser. Running it
from the upstream image keeps chromium off the runners, and renders
exactly what the sites will render. It kept node off them too, until
the fleet took `nodejs` and `npm` as base packages; that half of the
argument has lapsed.

A DOM-free checker is still ruled out: mermaid's own `parse()` under
plain node throws `DOMPurify.addHook is not a function` for
`flowchart` and `stateDiagram-v2`, the two most common types in this
fleet, so it reports false failures on exactly the diagrams that
matter -- a question of needing a DOM at all rather than of which
node supplies one. Supplying one with jsdom was excluded because
jsdom pulls in an undici newer than the runners' node, and the static
runners now carry node 20, so that parse-only path is untested rather
than closed. Nobody has measured it, and the decision does not change
today.

The cost is smaller than it looks. The image is cached after its first
pull, and rendering is about 1.4 seconds per file amortised inside a
single container -- ryll's seven diagram-bearing files in ten seconds,
ryll and kerbside together in twenty-two. Nearly all of the real cost
is the virtual machine the job needs, which is why the shipped
workflow is path-filtered to markdown.

The container runs with `--network none`: rendering is local, and
this is third-party code driving a browser over repository content on
a runner with a docker daemon. Loopback survives, which is all
chromium and `mmdc` need; a diagram reaching for a remote font fails
loudly instead of rendering differently on a runner with a different
egress path.

### What the lane runs on

`pull_request` and `push` to `main` or `develop`, both filtered to
markdown plus the workflow and the exclusion list themselves. The push
trigger is there because the lane is advisory: a commit that reaches
the default branch without a pull request would otherwise never be
linted, and would surface later as a failure on somebody else's
markdown change.

What the filter cannot name is the checker, which lives in
`shakenfist/actions` and is called at `@main`. A change to it reaches
an adopter's lane on the next run that some other change triggers, and
never triggers one of its own. That is inherent to sharing at a moving
ref and is accepted rather than worked around: the checker's own
repository runs it against a suite of fixtures on every pull request
there, which is a better test than any one adopter's lane, and a bad
one surfaces in every adopter on its next markdown change. The copied
script this replaced could be named in the filter, and the fleet held
four versions of it instead.

`REVIEWS.md` is excluded from that filter, and the checker excludes
the same file from its own tree walk. The two have to move together.
The checker lints the whole tree rather than the changed files, so a
file the workflow never triggers on but the checker still reads is the
worst of both: a broken diagram merges green on the pull request that
introduced it, then fails whichever unrelated markdown pull request
comes next -- and every developer's pre-push audit -- naming a file
that author never touched.

It is the only pair that is hard-coded on both sides, and the two
sides are now in different repositories, so each holds half of the
guard: `MermaidLintDeploymentTest` here requires that the template's
filter adds no second hard-coded negation and that the two triggers
filter on the same paths, and the checker's own tests require that it
skips the file. Every other exclusion goes through the file below,
which both sides read from the same checkout and so cannot disagree
about.

A repository with a tree of its own to leave alone -- a machine-synced
import of somebody else's documentation is the case this exists for --
names it in `tools/mermaid-lint-exclude`, one path per line, each
turned into an `:(exclude,literal)` pathspec so that a line is the
path it reads as rather than a glob or pathspec magic. The checker
reads that file out of the caller's own checkout and the workflow
cannot read it at all, so the same move-together rule applies: a line
added there is added to both of the workflow's `paths` lists as
`!path/**`. A line that drops no tracked markdown file fails the run,
and so does an exclude file that is present but not committed, because
an exclusion that silently drops nothing leaves the tree linted while
the file says it is not.

### The runner

`[self-hosted, vm, debian-13-docker, s]`, not `static`. Static runners
have no docker daemon. The label must also appear in
`.github/actionlint.yaml`, or actionlint fails on the workflow.

The runner is the caller's rather than the action's, and so are the
timeout, the concurrency group and the `permissions:` block: a
composite-action step cannot carry `timeout-minutes`, and a composite
action cannot set a job-level runner or environment. That is what the
shipped workflow is for -- it is a stub, but not an empty one.

This is the retired step-level shape, kept until the lane is re-wrapped in
a reusable workflow; see [`docs/templates.md`](/components/development/templates/).

## Template

Template: `templates/mermaid-lint/`
See: `templates/mermaid-lint/README.md`

Both files copy directly with no per-project substitution: a caller
stub for `.github/workflows/mermaid-lint.yml`, and a wrapper for
`tools/mermaid-lint.sh` that finds a `shakenfist/actions` clone so
that a by-hand run is the same code as the lane. A project that
already has a CI gate job may prefer to put the action's step into a
job that gate covers instead of taking the shipped workflow; the
template's README covers that, why a path-filtered workflow must not
simply be made a required status check, and why a host job for the
step wants `contents: read` and an uncredentialed checkout -- a
composite action runs with the calling job's token, and the shipped
workflow gives it less than a gate job usually holds.

As counted on 2026-11-30, no repository carrying this lane required
its job as a status check: read across the fleet's effective branch
rules, every required context was either an aggregate gate job or
another workflow's. Nothing re-measures that, so treat it as the
reading it was. The conversion is safe either way, because it changes
neither the workflow's `name:` nor its job id, so no status-check
context moved.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#mermaid-lint-ci).
