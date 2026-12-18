# Audit: Fork guards

## What we check

A repository a fork's pull request can reach on a self-hosted runner
declares how it handles fork pull requests, and the jobs it runs match
what it declares.

What this measures is the posture, not the guard. Two repositories can
be equally careful by opposite means: one refuses forks job by job,
the other lets GitHub hold every external contributor's run for a
maintainer's approval. Neither is wrong, and a criterion requiring one
of them would fail a repository that had chosen the other. What is
wrong is a repository that has not decided, or has decided and not
written it down, or has written one thing down and does another. A
contributor then cannot tell whether opening a pull request will run
anything, a maintainer cannot tell what approving one costs, and the
next job added is added with nobody holding a rule it has to meet.

The criterion applies to a repository with at least one self-hosted
job a fork's `pull_request` or `pull_request_target` can reach. That is the population where
the question has teeth: this fleet's self-hosted runners hold the key
that reaches every node in the CI mesh, so a fork's code executing in
one of those jobs reaches the cluster estate, while a GitHub-hosted
runner carries none of the fleet's credentials and is destroyed after
the job. A repository with no such job is `not_applicable`, with the
reason named -- no self-hosted job, or none a fork event reaches
-- rather than a bare skip, because "nothing to guard here" and "not
measured" read the same on a compliance page otherwise.

Two trigger spellings read as no trigger at all, so a repository
written that way is `not_applicable` and closes any open issue: a
flow mapping (`on: {pull_request: {}}`) and a quoted `"on":` key.
`tools/fork-lane-survey.py` shares both blind spots. The corpus entry
for the flow mapping asserts nothing for that reason: both readers
return unreachable and the parity test only compares them.

An unresolvable `runs-on:` (an expression, or a `group:`/`labels:`
mapping) is kept in scope deliberately, and its finding says the
runner could not be resolved rather than naming one. A head fetched
in one step and checked out in a later one, or checked out by an
action other than `actions/checkout`, reads as data-only.

A job calling a reusable workflow in another repository has no
`runs-on:` this check can see, so it is not measured unless it hands
the callee a head reference; a repository whose only fork-reachable
jobs are such calls reads as having no self-hosted job.

A job excluded with `github.event_name != 'pull_request'` still reads
as fork-reachable and needs a guard or an `audit-ok: fork-guards`
marker. A condition naming `pull_request` at all is never read as an
event pin, because the same text appears in disjunctions that do run
for a fork, and a wrong pin hides a lane where a wrong finding only
costs a marker.

The `#anchor` in `documented` is a comparison key, not a link: it is
matched with hyphens folded to spaces, so a heading carrying
punctuation (`## Fork pull requests: the runner pool`) needs the
anchor written with that punctuation, which is not the slug GitHub
mints. The failure direction is safe: a dangling pointer is never
read as resolved.

Self-hosted is read as the complement of the GitHub-hosted labels,
matched whole rather than by substring: a label is GitHub's if it
matches one of them exactly, and anything else is this fleet's. The
direction matters. Guessing from a list of known self-hosted labels
makes a new pool silently invisible, and a new pool is exactly the
thing nobody remembers to tell an audit about; guessing by substring
makes `ubuntu-latest-8-cores` read as `ubuntu-latest`.

The check id is `fork-guards`, and the issue it files is titled
`Consistency: Fork guards`. That title is the fleet-wide idempotency
key: open issues are matched by exact title to decide whether one
already exists, so renaming it orphans every open issue for this check
across the fleet and files a fresh one beside each. It is an
interface, not a label.

### The declaration

The posture is declared in `.github/fork-posture.json`, with two keys:

```json
{
  "posture": "guards",
  "documented": "docs/ci.md#the-two-tiers"
}
```

`posture` is one of `guards`, `approval` or `both`, and nothing else.
`documented` is a repository-relative path to the prose that states
the posture for a human, with an optional `#anchor` naming a heading
in it.

A declaration rather than a documentation heading, and that way round
because it was measured. The first version of this criterion asked for
a `## Fork pull requests` section at a path recorded per repository,
on the argument that it followed what the fleet already did and that a
declaration file would ask every repository to adopt a convention
before the criterion could pass anywhere. Of the ten repositories
stating a posture when they were read on 2026-12-18, one had such a
heading. It is not `ryll`, which has the fleet's most carefully
documented posture and states it inside `## The two tiers` in
`docs/ci.md`. So the heading rule asked twenty-two repositories for a
new convention as well -- the same adoption cost, for a prose parse
that would have failed the best-documented repository in the fleet.

JSON rather than YAML, for two flat keys. This repository is held to
the standard library plus the `git` and `gh` CLIs, the audit package
imports no YAML parser, and writing a line-based one for this file
would be a second parse of the same kind of thing -- which is the
defect this whole criterion exists to argue against. Keys the file
grows later are ignored rather than rejected, so the per-job
accounting that comes next can live beside these two without a change
here first.

**The pointer is asserted, not described.** A `documented` path that
is not a file in the repository fails, and so does an `#anchor` that
names no heading in that file. The declaration carries a pointer
rather than a copy of the prose, so the dependency between the machine
fact and the human sentence is real; a criterion whose verdict depends
on another file should fail when that file moves rather than carry a
comment saying it matters. This is also what retires the per-repository
path map the heading rule needed: a repository names its own
documentation, rather than this repository naming it on the
repository's behalf and drifting from it.

The failure modes are each a verdict with a reason, never a traceback.
The file is in the audited repository, a pull request can edit it, and
a repository can fix every one of these itself, so none of them is a
check error parked in a column nobody sweeps:

| What is wrong | What the finding says |
|---|---|
| No `.github/fork-posture.json` | There are fork-reachable self-hosted jobs and no declaration |
| It does not parse as JSON, or is not an object | Where the parse stopped |
| `posture` missing, or not a string | The key is required, and its three values |
| `posture` outside the vocabulary | The value found, quoted, and the three allowed |
| `documented` missing, or not a string | The key is required, and what it names |
| `documented` names no file in the repository | The path, as written |
| `#anchor` names no heading in that file | The anchor and the file |

A `posture` outside the vocabulary fails rather than being read as
"none", because `"guard"` for `"guards"` is a typo a maintainer
expects to hear about, and silently reading it as no declaration would
report the repository as having written nothing while the file sits
there saying otherwise. An anchor is compared against the headings
of the named file by folding both to the same key: case, and hyphen
against space, are presentation rather than meaning, so
`#fork-pull-requests-and-the-runner-pool` resolves against
`## Fork pull requests and the runner pool`. This is the comparison
the rest of the audit already uses for headings, not a second one, and
it is deliberately not GitHub's own slug: a heading carrying
punctuation will not match the anchor a browser would use for it. The
failure that produces is a finding telling an author to fix the
anchor, never a silent pass, which is the direction worth being wrong
in.

No repository in the fleet carries this file yet, so on the first run
every in-scope repository with a fork-reachable self-hosted job fails.
That is the intended reading rather than a defect -- a repository that
has not written its posture down has not got one -- but it is a
finding in most of the fleet's trackers at once. Nothing holds the
filing back: `--dry-run` covers a management session run by hand, but
the scheduled `consistency-audit.yml` runs `audit-manage-issues.py`
without it, so the first weekly run after registration files
`Consistency: Fork guards` in each of those trackers. The sweep that
writes the declarations is what answers those issues.

What that sweep starts from is the 2026-12-18 reading of each
repository's own documentation. Nothing reads this table -- it is
evidence, not a map the criterion consults -- and it records where a
posture is stated today, which is what a declaration's `documented`
should point at:

| Repository | Posture | Stated in |
|---|---|---|
| `actions` | guards | `docs/ci.md` |
| `andris` | guards | `docs/development.md` |
| `client-python-k3s` | approval | `docs/testing.md` |
| `clingwrap` | approval | `docs/development.md` |
| `hunkydory` | guards | `docs/development.md` |
| `instar` | approval | `docs/testing/running.md` |
| `kerbside-client` | approval | `AGENTS.md` |
| `occystrap` | approval | `docs/development.md` |
| `ryll` | both | `docs/ci.md` |
| `shakenfist` | approval | `docs/developer_guide/ci.md` |

The other thirteen audited repositories stated no posture on that
date, and six of them said something about forks that is about one job
rather than about the repository -- the distinction under *What the
documented prose must say* below.

### The three postures

| Posture | Declared | Required of the jobs |
|---|---|---|
| `guards` | Forks run no self-hosted lane | A guard or an allowlist entry on each |
| `approval` | Every external run waits | No per-job guard; one gate stands ahead of all |
| `both` | Both of the above | Both of the above |

A `guards` verdict measures the base branch only. A fork's
`pull_request` run executes the workflow files of the merge ref, which
is the fork's own copy, so a contributor can add an unguarded
self-hosted job in their own branch and no guard on the default branch
constrains it. `guards` without an approval policy therefore still
leans on GitHub's default first-time-contributor gate, which is the
strongest argument for `both`.

Under every posture, a `pull_request_target` lane that runs the pull
request's head content is a finding unless the job carries the fork
guard: no approval gate holds that trigger, so only a guard makes such a
lane skip for a fork. The rule applies whatever the job's runner, since
the base repository's secrets reach fork code on a GitHub-hosted runner
too; only the guard-coverage requirement is scoped to self-hosted jobs.

A repository declaring `approval` passes with unguarded jobs. That is
not leniency: GitHub's `fork-pr-contributor-approval` set to
`all_external_contributors` holds every fork run at `action_required`
until a maintainer releases it, so the gate sits in front of all of
the jobs rather than inside each of them, and a per-job guard adds
nothing a maintainer has not already had to decide. `shakenfist` is
the worked example, and its own documentation says what the setting
buys: it is what makes the static runner pool safe for jobs that
execute repository content.

A repository declaring `guards` fails on any self-hosted
fork-reachable job that has neither a guard nor an allowlist entry. A
guard is a job-level condition that is false when the head repository
is not this repository, so the job skips rather than runs; a skipped
job satisfies a required check, which is why the posture costs a fork
its CI signal rather than wedging the merge button. The coverage
requirement is the whole of the posture: a repository that guards the
lane everyone thinks of and leaves a dozen others running on the mesh
pool has declared the posture and not kept it, and that gap is the one
this criterion exists to find.

That coverage requirement is about the lanes a fork's `pull_request`
reaches. A `pull_request_target` job is never asked for a guard, under
any posture, and is judged only by what it does with the head. A guard
is not what makes such a job safe, and requiring one would forbid the
fork-safe lane the next section is about -- which is the mistake this
criterion is written to avoid rather than repeat.

An allowlist entry is an `audit-ok: fork-guards` comment on the job's
`runs-on:` or the line above it, ideally with a reason. The marker
shape is the fleet's own, carried by 53 files for other criteria; this
is its first use on a workflow's `runs-on:` line, which is the
placement the runner criteria already read. It exists because a
deliberately unguarded self-hosted job is a real shape, not a
loophole: `actions`' `check_paths` job has no checkout step at all,
reads its changed-file list from the pull request API, and never sees
a fork's file content, so guarding it would buy nothing and cost every
fork pull request the one job that still reports on it. A comment is
the weakest form of that argument -- it states the exemption without
stating what the job does -- and the per-job inventory with a reason
per entry, on the model of `shakenfist/shakenfist`'s
`tools/fork-exposure.py`, is the stronger device this criterion will
hand that question to.

A repository declaring `both` is held to both: the guard coverage of
the first and the approval setting of the second. `ryll` is the
fleet's only one today. It is not belt and braces for its own sake --
the approval gate is a maintainer's attention, and a guard is what
keeps an approval granted for one reason from running a lane the
maintainer was not thinking about.

### What the documented prose must say

This section binds whoever writes a declaration, not the check. The
check reads `posture` and confirms that `documented` resolves; it
cannot tell a sentence that speaks for the repository from a sentence
about one job, and it does not try. That limit is stated here rather
than left for a reader to discover, because the prose is the half a
contributor actually reads.

What the `documented` prose has to be is a stance -- a statement about
the repository's handling of fork pull requests as such. `actions`
states one:

> **Fork pull requests do not run any of the checking lanes.**

and `instar` states one by naming the setting that holds them:

> this repository sets the Actions contributor-approval policy to
> `all_external_contributors`, not just first-time ones

Both tell a contributor what will happen to a pull request they have
not opened yet, and both tell whoever adds the next job what it has to
meet.

A statement of fact about one named job is not a stance, however well
placed and however true. `client-python` is the counter-example:

> And a pull request from a fork skips the source size ratchet [...]
> the ratchet runs a script from the checkout, so it is fork-guarded

That sentence is accurate, sits in the repository's development
documentation beside the rest of its CI, and explains its reasoning.
It still tells a contributor nothing about the other jobs in that
workflow, and nothing about whether a job added next week is expected
to be guarded. Read as a posture it is worse than silence, because it
reads like one.

The distinction is worth this much space because six repositories sit
on it -- a size ratchet, an appliance corpus tier, an automated
reviewer -- and because the first careful reading of the fleet's
documentation called four of those six guarded, on exactly this
confusion. A declaration pointing at one of those sentences would
satisfy every check on this page and still leave a contributor
guessing, which is the one failure the criterion cannot catch for you.

### `pull_request_target` and the fork-safe lane

A `pull_request_target` job joins the reachability set, because
nothing gates it: the trigger runs with the base repository's secrets
on a fork's pull request, with no approval prompt and no fork guard
available to make it skip for the reason the other postures rely on.

A `pull_request_target` job is a finding **if and only if** it checks
out `github.event.pull_request.head.*` or otherwise runs head content.
The criterion must not refuse the trigger on sight. A fork-safe lane
is precisely such a job -- one that reads the head as data, running
tooling from the base branch -- and that arrangement is what lets a
fork get a CI signal at all under a guards posture, where every
`pull_request` lane skips. A criterion that forbade the trigger would
forbid the lane, and the lane is what this fleet is short of. The
blanket version of this rule has already been written twice in
`shakenfist/shakenfist`, against the labeller and against the fork-safe
lane itself, and withdrawn both times.

In summary, and not as the specification: a job runs the fork's own
commit if an `actions/checkout` step carries
`github.event.pull_request.head.`, `...merge_commit_sha`,
`...number`, `github.head_ref`, `refs/pull/` or `FETCH_HEAD`, or a
`run:` step contains one of those tokens **and** a verb that moves the
working tree onto a ref: `git checkout`, `switch`, `merge`, `rebase`,
`cherry-pick`, `reset`, `git stash pop`, `git worktree add`,
`git read-tree`, `git restore`, `git am` and `git apply`.
`gh pr checkout` counts on its own, with no token beside it,
because the pull request it names *is* the reference. A
bare `git fetch` is deliberately excluded: fetch-then-`git log`,
`git diff` or `gitleaks detect --log-opts` is the data-only shape, and
it is what a fork-safe lane is made of.

The last five of those verbs were missing when this criterion was
first written, and the fixture corpus is what found them. Each reaches
the working tree without the word "checkout" in it, so a lane using
one read as the data-only shape and passed -- a false pass, in the one
direction this criterion cannot afford, on the one trigger that runs
with the base repository's secrets.

That list is a summary and not the rule. `shakenfist/shakenfist`'s
`tools/fork-exposure.py` holds the matcher this criterion is held to,
it is broader than the tokens above -- it reads every `with:` and
`env:` value of a checkout step and the inputs of a reusable-workflow
call, not only `ref:` and `run:` -- and it is in another repository on
its own release cycle. The two are kept together by a shared fixture
corpus over which both must return the same verdict, rather than by
this page describing the other file's code, which would be a copy that
ages.

The rule is exercised by fixtures alone, and this page says so rather
than implying it has been proven in the field: across the audited
repositories, 0 of 228 workflow files declared `pull_request_target`
in any of its spellings when it was measured on 2026-12-18, against 96
declaring `pull_request`. The rule exists so that the first such lane
anybody writes is not refused, not to police lanes that exist.

**A guard is matched, not evaluated.** The criterion looks for the
guard expression in a job's `if:`; it does not parse the condition
around it. A job whose `if:` reads `inputs.force || <guard>` is
credited with a guard, and it has one -- except when `force` is set,
which is the case worth knowing about. The same goes for
`github.event_name != 'pull_request' || <guard>` on a job reached by
`pull_request_target`. `tools/fork-exposure.py` evaluates the boolean
tree and calls both of these unguarded, so the two readings differ
here, and the honest summary is that this criterion over-credits
guards in a disjunction. It is recorded rather than fixed because the
survey this criterion is held in step with matches the same way:
changing one reader alone would trade a known over-credit for a
disagreement the corpus would then fail on. The fix is an expression
parser in both, which is its own change.

### Required, but confirmed by a reviewer

**The approval setting is what the declaration says it is.** A
repository passing on an `approval` posture passes on one fact: that
`fork-pr-contributor-approval` on it is `all_external_contributors`
rather than the default, which covers first-time contributors only, so
that one merged trivial pull request clears the gate for good. The
audit's read-only token cannot read that setting -- it is not on the
repository's public representation, and the endpoint that carries it
is refused -- so the criterion reads the declaration, and a reviewer
confirms the setting itself. It is read at
`repos/<org>/<repo>/actions/permissions/fork-pr-contributor-approval`,
which answers `{"approval_policy": "all_external_contributors"}` for a
repository holding the strictest policy GitHub offers, and that policy
applies per run rather than once per contributor: a contributor
approved on a benign commit does not inherit the approval for a
hostile one pushed afterwards. Reading it needs a credential with the
`administration` scope, which `GITHUB_TOKEN` cannot be granted at
all.

This is the weaker device, and naming it as the stronger one would be
worse than the gap. Where a verdict depends on something outside the
check, the fleet's pattern is to assert the dependency rather than
describe it: `ryll`'s own checker holds its self-hosted label list
against `.github/actionlint.yaml` and fails when the two disagree,
`tools/fork-exposure.py` has gained an assertion of the same shape over
its control paths, and the pointer assertion above is that shape
applied to this criterion's own declaration. None of them reaches this
fact, because the fact is not in a file the audit can read. So the
dependency is real, load-bearing and unassertable, and a sentence on
this page is all that stands in for it.

Both devices have the same honest limit, and it is worth stating
plainly because a reader looking for reassurance will find more here
than is on offer. A version pin states that a fact has a version. A
coupling check states that a fact has a dependency. Neither states
that the fact is still true. What would close this one is the setting
becoming readable -- exported with the rest of a repository's
configuration, where a check can compare it against the declared
posture -- and the central verdict of this criterion resting on a
claim nothing can check is the sharpest argument for doing that work.

**The setting is never inferred from what a run did.** The obvious
fallback for an unreadable setting is to look at a past fork pull
request and see whether its runs waited, and it is forbidden here. A
run held for approval is created within seconds and reports a
`completed` status with a conclusion of `action_required`, so anything
reading status alone sees finished runs on a pull request where
nothing executed and concludes there is no gate. An inference that
fails in the direction of "no gate here" on a repository that has one
is worse than no measurement, since it is the reading a maintainer
will act on. If the setting cannot be read, it stays a line a reviewer
confirms.

## Template

No template. The declaration is two lines and the posture behind it is
a decision; what a template could ship is the guard, and the guard is
only one of the three postures.

Write the declaration first, pointing at prose that already exists or
at prose written in the same change:

```json
{
  "posture": "guards",
  "documented": "docs/ci.md#fork-pull-requests"
}
```

Then make it true. For `guards`, every self-hosted job a
`pull_request` can reach takes a job-level condition that is false for
a fork, or an `audit-ok: fork-guards` comment with its reason. To find
the jobs, and to read the setting this criterion cannot:

```bash
grep -rn -A4 'runs-on' .github/workflows/
gh api repos/<org>/<repo>/actions/permissions/fork-pr-contributor-approval
```

The second needs a credential with administrative access to the
repository, which is why the audit's own token is refused.

For `approval`, set the policy to `all_external_contributors` and
write what it covers and what it does not -- that a run exists and
waits rather than never being created, and that releasing it is a
maintainer deciding to execute a contributor's code on the fleet's
runners. For either, the prose the declaration points at should read
as a stance about the repository, as above: the check confirms that
the pointer resolves, and nothing confirms that what it resolves to
says anything useful.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#fork-guards).
