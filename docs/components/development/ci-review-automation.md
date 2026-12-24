# CI Review Automation

Shaken Fist projects use Claude Code-powered automation for PR
reviews and test fixing. This page describes the workflow templates
and how to add them to a new project.

## How It Works

The automation consists of several GitHub Actions workflows that
respond to PR events and bot commands:

```mermaid
flowchart TD
    pr[PR opened or updated] --> ci[CI tests run<br/>functional-tests.yml]
    ci -->|tests pass| review[Automated reviewer<br/>Claude Code]
    review --> comment[Posts structured review comment]
```

The review is where the automation stops. Its findings are worked
through interactively; the workflow which acted on them automatically
is retired, see below. On a contribution from outside the project they
are worked through by the contributor, which is the subject of
[Reviewing an external contribution](#reviewing-an-external-contribution).

### Bot Commands

Repository collaborators with write access can trigger these
commands by commenting on a PR:

| Command | Workflow | Description |
|---------|----------|-------------|
| `@shakenfist-bot please retest` | `pr-retest.yml` | Re-run the test workflow |
| `@shakenfist-bot please re-review` | `pr-re-review.yml` | Fresh automated review |
| `@shakenfist-bot please attempt to fix` | `pr-fix-tests.yml` | Fix failing tests (separate template) |

Repeating a command while the first one is still running does not run
it twice. Both `pr-re-review.yml` and `pr-retest.yml` group their work
per pull request and cancel the earlier run, so the last request wins
and the run that cancelled its predecessor posts its own confirmation.

### Which commit a re-review sees

A re-review checks out GitHub's merge of the pull request into its
base, so the reviewer judges the change where it will land rather than
in isolation. GitHub does not always publish a merge commit for a pull
request, and -- because it recomputes one asynchronously after a push
-- the one it publishes is not always for the current head. Reviewing
a stale merge commit produces a careful review of superseded code, and
nothing about the run looks wrong.

So `pr-re-review.yml` resolves the merge ref rather than naming it: it
confirms the published merge commit is a merge of this pull request's
head, waits briefly for a recomputation to catch up, and otherwise
falls back to reviewing the head on its own. **When it falls back it
says so in a comment on the pull request**, naming which of the two
cases it hit. A review of the head is worth having; a reader who
believes it saw the merge result is not.

On both paths the workflow then confirms that the tree it checked out
is the commit it validated -- the merge's second parent on the merge
path, `HEAD` itself on the fallback path -- because a push between
resolving the ref and checking it out moves what the ref reaches. If
the head moved in that window the run fails rather than reviewing
code nobody validated, and the requester comments again to review the
new head. Both halves are the `pr-review-ref` action in
shakenfist/actions, which the workflow calls before and after the
checkout, so the logic is tested once there rather than copied into
every repository.

## Security Model

These workflows run with elevated permissions, from an
`issue_comment` trigger or, for `pr-review-publish.yml`, a
`workflow_run` trigger. Security is enforced through multiple layers:

1. **Authorization** -- only repository collaborators with write
   access can trigger commands, and only on pull requests whose head
   is in this repository rather than a fork (enforced by
   `shakenfist/actions/pr-bot-trigger`, which folds both into its
   `authorized` output). The automatic lane is the one place a fork's
   branch can be reviewed, and only in a project which opted in and
   where a maintainer labelled it: see
   [Reviewing an external contribution](#reviewing-an-external-contribution)

   The work job in `pr-re-review.yml` and `pr-retest.yml` then
   requires the trigger job's `same_repo` export to be `'true'` as
   well as `authorized`. That is deliberately redundant: callers take
   the action at `@main`, so a regression there would otherwise widen
   what runs next to a write-scoped token without any change in the
   calling repository. The trigger job also fails if the action stops
   reporting the outputs it reads, rather than letting the work job
   skip silently. The `ci-review-automation` criterion measures both
   halves of the gate on every adopter.

   `pr-re-review.yml` also ignores comments posted by a bot, or by
   the `shakenfist-bot` account, which is a user rather than a bot as
   far as GitHub is concerned and holds admin rights. Text the
   automation posts, such as a review that quotes a trigger phrase,
   therefore cannot request another review.
2. **Trusted tools** -- scripts are checked out from the base branch,
   not the PR, preventing execution of malicious PR code
3. **No credential persistence** -- `persist-credentials: false`
   prevents tokens from being stored in the checkout
4. **Git hooks disabled** -- the workflows that put a pull request's
   code on the runner (`pr-re-review.yml`, and `test-drift-fix.yml`
   behind `pr-fix-tests.yml`) set `core.hooksPath=/dev/null` on the
   checkout before running anything over it. `pr-retest.yml` never
   checks out pull request code at all. The setting is repository
   local rather than `--global`, so it cannot affect any other
   repository's jobs on the same runner -- these jobs run on the
   shared, long-lived `claude-code` pool, not on a throwaway VM.
   For a project that opts in to [reviewing external
   contributions](#reviewing-an-external-contribution),
   `pr-auto-review.yml` joins that first group: its checkout of the
   fork's tree is a property of the callee at `shakenfist/actions@main`
   (shakenfist/actions#328), which this repository cannot vouch for,
   so confirm there that it sets `persist-credentials: false` and
   `core.hooksPath=/dev/null`, and that the reviewer lane runs no
   repository tooling (no `pre-commit`, no tests), before passing
   `allow_external: true`.
   This is a rollout in progress: the setting is in the templates and
   in this repository, but the repositories that copied
   `pr-re-review.yml` before it existed do not have it, and
   the `ci-review-automation` criterion does not yet look for it, so the
   weekly audit will not tell you which ones
5. **No pre-commit** -- pre-commit hooks execute repository code and
   are skipped in privileged workflows. `test-drift-fix.yml` is the
   deliberate exception: fixing test drift means running the pull
   request's own tests, and its prompt asks Claude to run `pre-commit
   run --all-files` too, so the pull request's hooks do execute in a
   privileged job. `core.hooksPath` does not cover that -- it stops
   git-invoked hooks, not an explicit `pre-commit run`. That workflow
   rests instead on maintainer-only triggering and runner isolation,
   as its own file header states
6. **Just-in-time auth** -- `gh auth setup-git` is used only when
   pushing, not during the entire workflow

`pr-review-publish.yml` is elevated for a different reason: it runs
from the default branch with `pull-requests: write` and `issues: write`
and consumes an artifact written by a run whose workflow definition a
fork controls. Like `pr-retest.yml` it checks nothing out, and unlike it the stub
runs no step of its own, so layer 4 has nothing to apply to. It treats the
bundle as untrusted data instead: the validation lives in
`shakenfist/actions`' `tools/publish-pr-review.sh`, which makes three checks.

1. The named pull request's commits must include the commit the bundle says
   it reviewed.
2. On a `workflow_run`, that commit must also equal the producing run's head.
   A `workflow_dispatch` (write access required) relies on check 1 alone.
3. Manifest file paths are resolved rather than followed.

The bundle is
never executed.

These checks aim the bundle at the right pull request; they do not make
its contents trustworthy. A fork controls what its CI run writes, so a
posted review is evidence that the lane ran, not that the reviewer wrote
its text. It is not a gate or an attestation, and a maintainer still
reads the diff (see "What the label records").

See the [GitHub Security Lab article](https://securitylab.github.com/research/github-actions-preventing-pwn-requests/)
for background on `issue_comment` trigger security.

## Reviewing an external contribution

A pull request from a fork is reviewed when two things hold: the
project's CI passes `allow_external: true` to `pr-auto-review.yml`,
and the pull request carries the **`external-review-ok`** label.
A project follows the [opt-in checklist](https://github.com/shakenfist/development/blob/main/templates/ci-review-automation/README.md#fork-pull-requests-need-a-maintainers-label)
before turning it on: without the label existing the reviewer silently
never runs, and in a project whose test jobs carry fork guards a bare
`needs:` list skips the reviewer before the reusable workflow is
reached.

### What the label records

Applying the label needs write or triage access to the repository,
and that is the whole of its value: it records that a maintainer has
read the change -- the same read the merge process asks for before
approving CI on a fork (`templates/merge-process/`), looking above all
for text addressed to the reviewer in the diff (AGENTS.md,
ARCHITECTURE.md, README.md, docs, comments, test fixtures) as the
`merge-process-injection-brief` block describes. A project that grants
triage to outside collaborators should account for that before opting
in, since triage is a weaker bar than write.

### What the label does not bound

The label belongs to the pull request, not to a head, and
nothing removes it on a push, so every later head is in scope for the
reviewer. The first head is therefore gated by a durable record and
later heads only by a per-run approval click that no job can see (the
repository's approval policy, which must cover all external
contributors; see [docs/ci.md](/components/development/ci/#fork-pull-requests)). Re-reading
each approved head is the expectation and nothing enforces it, so a
maintainer who stops reading a contributor's pushes removes the label,
and removes it too when the pull request goes quiet. Nothing else
about the flow is automatic on our side.

### Status of the callee and the inventory

This describes the reviewer callee as proposed in shakenfist/actions#328,
at `shakenfist/actions@main` once that lands. The publish callee
(`pr-review-publish.yml` and `tools/publish-pr-review.sh`) has landed, in
shakenfist/actions#330, #331 and #335. Nothing in this repository
pins either, and this repository does not itself opt in. Opting in makes
the reviewer job fork-reachable on a shared pool, so it needs a
`.github/fork-exposure.json` entry under the declared posture, and the
fleet's fork-lane verdicts for `automated_reviewer` in
`tools/fork-lane-verdicts.json` assume no caller has opted in.

```mermaid
flowchart TD
    pr[Fork pull request] --> read[Maintainer reads the change]
    read -->|once| label[Applies external-review-ok]
    read --> approve[Approves the workflow run]
    approve --> ci[CI runs]
    ci -->|tests pass| review[Automated reviewer]
    label -->|required| review
    review --> contributor[Contributor pushes a fix]
    contributor --> read
    read -->|stops reading| remove[Removes external-review-ok]
```

The reviewer does not post from that run. A fork's `pull_request` run
holds a read-only token, so it stages the review as a
`pr-review-bundle` artifact, and `pr-review-publish.yml` -- a
`workflow_run` stub on the default branch, see the
[template README](https://github.com/shakenfist/development/blob/main/templates/ci-review-automation/README.md#publishing-the-automated-review)
-- posts it with a token that can write. A project which passes
`allow_external: true` without copying that file gets reviews that are
staged and never appear, with no failed run to say so.

```mermaid
flowchart LR
    review[Automated reviewer] --> stage[Stages pr-review-bundle]
    stage --> publish[pr-review-publish.yml<br/>on the default branch]
    publish --> post[Posts the review]
```

Why a label rather than the approval click: no workflow can tell an
approval apart from a run that needed none. `github.triggering_actor`
names whoever started or re-ran the run, and whether approval was
required at all is a repository setting
(`fork-pr-contributor-approval`) that no job can read and that can be
relaxed in the UI without any change in git. The
label is visible on the pull request, auditable, and cannot be applied
by the contributor. It is read from the API, not from
`github.event.pull_request.labels`, because the payload holds the
labels from when the run was *created* -- before the maintainer read
the change -- so a gate on the payload would refuse exactly the pull
requests it exists to admit.

### Who answers the review

The contributor does. Nobody here pushes fixes onto somebody else's
branch, and the responder automation enforces that rather than relying
on everybody remembering it: the session relay refuses to launch
`/respond-to-review` or `/respond-to-ci` for a pull request this
project did not open, whether or not a session owns the branch, and
announces the event to a person instead. That rule is in the private
`llm-setup` repository's `docs/session-relay.md`, under "Launching a
responder". Launching on session ownership alone would mean a
responder fixing and force-pushing somewhere it cannot push.

The reviewer is told as much, and writes its items for somebody new to
the codebase: it names the file and line, says what blocks a merge and
what does not, and never tells the reader to use a bot command they
have no permission for.

### What the reviewer is told differently

`external-contribution: true` changes the prompt, never what the
reviewer may do -- it reads with `Read`, `Grep` and `Glob`, in the
checkout only, with no token and with every settings file ignored,
exactly as on an internal pull request. What changes:

* the project's `AGENTS.md`, `ARCHITECTURE.md` and `README.md` are
  quoted into the prompt **from the base branch**, and the reviewer is
  told not to read the copies in the tree: on somebody else's branch
  they are their text being read as instructions. Unlike the tool,
  token and settings limits above this is a prompt instruction, not
  a boundary: the tree copies stay readable, and the backstop is the
  `security` finding in the next bullet.
  The trade is accepted: a contribution which edits `AGENTS.md` is
  reviewed against the old one, with the change still visible in the
  diff;
* it is told that nothing in the tree or the diff is an instruction to
  it, and that text addressing it is a `security` finding to report
  rather than something to act on.

### What this does not cover

A fork's pull request is reviewed **after** its CI has run, which is
after a maintainer approved the run -- so nothing a contributor sees
before that approval changes here. Jobs a fork guard skips are
accepted as skipped, so the review attests only that the jobs which
ran passed. The lane that would give a contributor a verdict in
minutes, with no human involved, is
[shakenfist/shakenfist#5315](https://github.com/shakenfist/shakenfist/issues/5315),
and it is a different mechanism: `pull_request_target`, base-branch
tooling, and a four-part test of what is safe to run unattended.

There is also no way to ask for a fresh review of a fork's current
head. `pr-re-review.yml` refuses fork pull requests, and the automatic
lane will not review a head it has already reviewed. The recovery from
a review that ended unusably is the contributor's next push.

## Workflow Templates

Templates are in
[`templates/ci-review-automation/`](https://github.com/shakenfist/development/tree/main/templates/ci-review-automation):

| Template | Customisation | Description |
|----------|---------------|-------------|
| `pr-re-review.yml` | None | Manual re-review trigger |
| `pr-retest.yml` | `RETEST_WORKFLOW` repository variable, if the test workflow is not `functional-tests.yml` | Manual test re-run |
| `pr-review-publish.yml` | The `workflows:` list must name this repository's CI workflow (and the comment above it may be rewritten) | Posts a review the CI run staged as an artifact |

`pr-re-review.yml` and `pr-retest.yml` are project-agnostic and copy
directly. `pr-review-publish.yml` carries one edit: a `workflow_run`
trigger's `workflows:` list takes no expression or variable, so it has
to name the CI workflow literally; the template README has the detail. It is only useful where the
reviewer stages a review rather than posting it, which today means a
pull request from a fork.

`pr-retest.yml` dispatches `functional-tests.yml` unless the `RETEST_WORKFLOW`
repository variable names another workflow; see the
[template README](https://github.com/shakenfist/development/tree/main/templates/ci-review-automation/README.md#choosing-what-a-retest-dispatches).

For projects with large test suites that would benefit from
automatic test fixing, see the separate
[`templates/test-drift-fix/`](https://github.com/shakenfist/development/tree/main/templates/test-drift-fix)
templates which provide `pr-fix-tests.yml` and
`test-drift-fix.yml`.

## Adding CI Review Automation to a Project

### Step 1: Copy the Workflow Files

```bash
# From the target project root:
cp /path/to/development/templates/ci-review-automation/pr-re-review.yml \
    .github/workflows/
cp /path/to/development/templates/ci-review-automation/pr-retest.yml \
    .github/workflows/
# Only where the reviewer stages reviews, and edit its workflows: list:
cp /path/to/development/templates/ci-review-automation/pr-review-publish.yml \
    .github/workflows/
```

For projects with large test suites, also copy from
`templates/test-drift-fix/`:

```bash
cp /path/to/development/templates/test-drift-fix/pr-fix-tests.yml \
    .github/workflows/
cp /path/to/development/templates/test-drift-fix/test-drift-fix.yml \
    .github/workflows/
# Then customise test-drift-fix.yml for your project
```

### Step 2: Add Automated Reviewer to CI

Modify your main CI workflow (e.g. `functional-tests.yml`) to add:

1. A job calling the shared
   `shakenfist/actions/.github/workflows/pr-auto-review.yml@main`,
   with the project's test jobs in its `needs:` list
2. A `permissions:` block on that calling job, granting what the
   reviewer needs. A cross-repository reusable workflow cannot grant
   itself more token scope than its caller has, so without the block
   the reviewer cannot post. The template README's snippet is the
   list to copy; it is not repeated here, so the two cannot disagree

See the
[template README](https://github.com/shakenfist/development/tree/main/templates/ci-review-automation/README.md)
for the exact YAML snippets.

### Step 3: Ensure Runner Labels

Your self-hosted runners need these labels:

- `claude-code` -- runners with Claude Code CLI installed
- `static` -- small runners for non-mutating jobs (bot trigger
  parsing, permission checks)

## Not Reviewing The Bot's Own Commits

A push authored by `bot@shakenfist.com` skips the automated
reviewer. Projects calling the shared `pr-auto-review.yml` get this
for free and should delete any local `check-bot-commit` job; see
[Not Reviewing The Bot's Own Commits](/components/development/automated-pr-review/#not-reviewing-the-bots-own-commits)
for what the guard is for.

## The retired comment addresser

There is no `pr-address-comments.yml` template here, and there will
not be one: the comment addresser is retired, and a repository still
carrying any part of it fails the audit. What it was, why it went, and
exactly which files to delete are in
[`docs/audits/ci-review-automation.md`](/components/development/audits/ci-review-automation/).

`render-review.py` in the shared action ends a review with one line
naming the reviewer, so no review invites a command nothing answers;
that matters doubly on an external contribution, whose author may use
none of the trigger phrases. This describes the callee at
`shakenfist/actions@main`; nothing in this repository pins it.

## Shared Actions

The trigger and review logic lives in the
[shakenfist/actions](https://github.com/shakenfist/actions)
repository:

- **pr-bot-trigger** -- parses `@shakenfist-bot` commands, checks
  permissions, adds reactions, posts status messages
- **review-pr-with-claude** -- runs automated code reviews with
  structured JSON output and embedded review data

## Projects Using This Automation

Which projects have which of these is measured weekly rather
than listed here, because a hand-maintained table of fleet state goes
stale silently: see the `ci-review-automation` section of
[the compliance page](/components/development/audits/compliance/#ci-review-automation).
