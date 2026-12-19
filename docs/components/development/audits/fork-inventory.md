# Audit: Fork inventory

## What we check

A repository that leans on approval to hold fork pull requests
describes each self-hosted job a fork's pull request can reach: what
the job does with the pull request's code, and why that is the right
reading. The criterion asks that the description exists, is well
formed, and does not contradict the job's own trigger.

Under an approval posture one gate stands in front of every job, and
that gate is a maintainer clicking "approve". What the maintainer is
approving is a fork's code starting on a runner that holds the key to
the CI mesh, and nothing in the approval screen says which of the
repository's jobs will start or what each of them will do with the
checkout. An entry is the thing a maintainer, or whoever adds the next
job, can read to find out.

The check id is `fork-inventory`, and the issue it files is titled
`Consistency: Fork inventory`. That title is the fleet-wide
idempotency key: open issues are matched by exact title to decide
whether one already exists, so renaming it orphans every open issue
for this check across the fleet and files a fresh one beside each. It
is an interface, not a label.

### An entry is read, not evaluated

**This criterion does not judge whether a lane is safe. It checks that
somebody wrote a sentence about the lane.** An entry is read and never
evaluated. The check asserts that an entry exists for each job it asks
about, that its two fields are present and of the right kind, and --
for the one case a trigger decides on its own -- that the entry does
not say something the job's trigger makes impossible. It does not open
the job, and it cannot tell whether `exposure` and `reason` describe
what the job does.

So a green result means that the declaration is complete. It does not
mean that any lane is safe, that the levels are right, or that a
maintainer has ever read the file. A job that checks out a fork's head
and runs its test suite, entered as `NO_CHECKOUT` with the reason
"reads the changed-file list", passes. A lane entered correctly and a
lane entered wrongly are the same to this check, and whether an entry
is true of its job is a person reading the entry against the job, with
the fork-safety rubric in hand: the tool and its entry point come from
the base branch, its configuration comes from the base branch, it
reads the branch as data and never imports or executes it, and it
installs no dependency the branch chose. `tools/fork-lane-survey.py`
applies that rubric to the fleet's jobs and its verdict file records
the answers, which is the worked example of what reading an entry
looks like.

The reading this page exists to prevent is a green check taken as a
safety verdict. Of everything the criterion could get wrong, that is
the expensive one: an inventory that is complete and false is worse
than a gap, because a gap is visible. Nothing on the compliance page
distinguishes the two, so the limit is stated here and not left to be
inferred.

The one place the check does evaluate is the second finding below, and
it does so on the trigger alone: it compares a claim with a fact that
is visible without reading the job's steps.

### Who is asked

The criterion reads `.github/fork-posture.json`, the declaration
`fork-guards` reads, and asks for an inventory only of a repository
whose `posture` is `approval` or `both`. Everything else is
`not_applicable`, with the reason named:

| What the repository has | Verdict | Reason given |
|---|---|---|
| No posture declaration | `not_applicable` | No posture declared, so `fork-guards` is the open finding |
| A declaration that does not parse, or names no valid posture | `not_applicable` | The declaration is unreadable, which `fork-guards` reports |
| `posture` is `guards` | `not_applicable` | A guard on every job is the same assurance by another route |
| `approval` or `both`, and no self-hosted job a fork can reach | `not_applicable` | Nothing to describe |
| `approval` or `both`, and at least one such job | Measured | |

A repository that declares `guards` is not asked because the guard on
each job is the assurance, and `fork-guards` already measures it;
asking for an inventory as well would bill the repository twice for
one assurance. The cost is stated rather than hidden: a `guards`
repository's job that no guard actually covers is invisible to this
criterion, and finding it is `fork-guards`' work. Neither criterion
covers both halves, and neither should be read as if it did.

A repository that has declared nothing already fails `fork-guards`. A
second finding here would add nothing a maintainer can act on
separately, and the remedy is the same first step. That also means the
criterion turns on one repository at a time, as each declares a
posture: a criterion that fires on non-adoption rather than on the
absence of something to adopt would file an issue in every repository
for a convention nobody has yet had the chance to follow. What it asks
of a repository that has declared is real work, and the `## Template`
section below is what there is to copy.

The population within a measured repository is the one `fork-guards`
reads, and its rules are inherited rather than restated: a job counts
if a fork's `pull_request` or `pull_request_target` can reach it and
it runs on a self-hosted runner, where self-hosted is the complement
of the GitHub-hosted labels matched whole, not by substring. An
unresolvable `runs-on:` keeps its job in scope. The blind spots that
page lists -- two trigger spellings that read as no trigger, and a
call to a reusable workflow in another repository -- are this page's
too. A job `fork-guards` cannot see is one this criterion cannot ask
about.

### The declaration

The inventory is `.github/fork-exposure.json`, beside the
`.github/fork-posture.json` it is gated by. It is one JSON object. Each
key names a job as `<workflow file>:<job id>`, and each value is an
object with two required keys:

```json
{
  "ci.yml:unit-tests": {
    "exposure": "RUNS_PR_CODE",
    "reason": "Checks out the merge ref and runs the test suite; an external run waits for approval."
  }
}
```

The workflow file is the name inside `.github/workflows/`, with no
directory, and the job id is the key under `jobs:`. The key is matched
whole against `<workflow file>:<job id>`; it is split at the first colon
only to check that each half is present and the file half has no
directory, so `ci.yml:lane:extra` names no job and `ci.yml:lane` is
reported as having no entry.

`exposure` is one of five levels and nothing else:

| Level | What the job does |
|---|---|
| `RUNS_PR_CODE` | Executes the pull request's own code |
| `READS_PR_CODE` | Reads the branch as data and runs none of it |
| `NO_CHECKOUT` | Checks out nothing |
| `ELSEWHERE` | Runs code from another repository, not from the branch |
| `UNREACHABLE` | Cannot be reached from a pull request event |

`READS_PR_CODE` is the shape of a fork-safe lane, and a lane of that
shape is what lets a fork get a CI signal at all under a `guards`
posture, so the vocabulary has a name for it rather than folding it
into the dangerous level. The five are the vocabulary
`tools/fork-lane-survey.py` uses for the same question, and a test
holds the two sets equal so that a level added on one side fails on the
other and they cannot become two vocabularies for one subject.

`reason` is a non-empty string. A string of whitespace is empty. It is
the part a reader acts on, so it should say what the job does with its
checkout -- what it fetches, what it runs, and where the tool it runs
comes from -- and not restate the level.

Keys beyond `exposure` and `reason` in an entry are ignored rather than
rejected, as with the posture declaration, so that a later field can
live beside these two without a change here first. An entry whose key
names no job in the repository raises no finding of its own: a job
renamed so that its old entry no longer matches is reported as a job
with no entry under its new name, which is the finding that matters,
and an entry left behind describes nothing that can run. The shape
rules below still apply to it, because a malformed entry is a
malformed file whether or not its key resolves, and a typo in a key
and a typo in its level are the same mistake caught twice.

JSON, and not YAML, for the same reason as the posture declaration:
this repository is held to the standard library plus the `git` and `gh`
CLIs, and a line-based parser for a second file would be a second parse
of the same kind of thing. The job list the check measures against
comes from the same reading rules and cached file contents every criterion shares, so a
workflow's shape is read the same way on both sides.

The failure modes are each a verdict with a reason, never a traceback.
The file is in the audited repository, a pull request can edit it, and
a repository can fix every one of these itself, so none of them is a
check error parked in a column nobody sweeps:

| What is wrong | What the finding says |
|---|---|
| No `.github/fork-exposure.json`, in a measured repository | The jobs that need entries, and that no declaration exists |
| It does not parse as JSON, or is not an object | Where the parse stopped |
| A key is not `<workflow file>:<job id>` | The key, as written, and the form |
| An entry is not an object | The key |
| `exposure` missing, or not a string | The key, and the five levels |
| `exposure` outside the five | The key and the value found, quoted, and the five |
| `reason` missing, not a string, or empty | The key, and that a reason is required |
| A self-hosted fork-reachable job has no entry | The job, as `<workflow file>:<job id>` |
| `RUNS_PR_CODE` on a `pull_request_target` job | The key, and why the two cannot both stand |

A level outside the five fails rather than being read as absent,
because `RUNS_PR_CODE ` or `RUN_PR_CODE` is a typo a maintainer expects
to hear about, and reading it as no entry would report a job as
undescribed while the file sits there describing it.

### The two findings

**A job with no entry.** Every self-hosted job a fork can reach needs
an entry in a measured repository, whether or not it carries a guard.
A guard is matched and not evaluated -- `fork-guards` credits one
inside a disjunction that a fork can still satisfy -- so a guard is not
a reason to leave a job undescribed, and the point of the inventory is
that each job has had one sentence written about it. A job a fork
cannot reach, a GitHub-hosted job and a job calling a workflow in
another repository are not asked for. An entry for any of them is
accepted and read like any other.

One GitHub-hosted shape is among those not asked for: a
`pull_request_target` job that checks out the head, which `fork-guards`
keeps in its population because the base repository's secrets reach
fork code whatever the runner. Only `fork-guards`' step scan covers it.

An `UNREACHABLE` entry on a job the check found reachable is accepted
too. The reachability parse is deliberately over-inclusive, so a
maintainer may be describing a job the parse over-includes.

**`RUNS_PR_CODE` on a job reached by `pull_request_target`.** The
trigger runs with the base repository's secrets on a fork's pull
request and has no approval gate in front of it, so a job that
executes the fork's code under it has nothing between the fork and the
secrets. An entry saying exactly that is a finding whatever the job's
runner, and whether or not the job carries a guard, because the entry
is somebody's own statement that the arrangement is the one that
trigger cannot afford. Either the entry is wrong or the job is, and
the finding says both are worth reading. It fires even when nothing in
the job's steps looks like a checkout of the head, because the entry
is a reader's judgement and the check is only a parse.

This is the one rule here that is not about the file's shape, and it is
narrow on purpose. It does not forbid the trigger, and it does not
forbid the fork-safe lane that uses it: a `pull_request_target` job
entered as `READS_PR_CODE`, `NO_CHECKOUT` or `ELSEWHERE` passes.
Whether the head is really only read is, as above, a person's call;
`fork-guards` holds the matching rule on the job's steps.

### Two inventories for one subject

`shakenfist/shakenfist` holds a fork-exposure inventory of its own, a
Python `EXPOSURE` dictionary in `tools/fork-exposure.py` that its CI
runs against its workflows. This declaration is a second inventory of
the same jobs in a form the audit can read without executing anything,
and nothing holds the two together: a repository carrying both can
change one and not the other. That is a real cost of fixing the
contract before the script that would generate it from one source, and
it is stated so that an early adopter is not surprised by it. Until the
two are reconciled, the JSON file is what this criterion reads and the
dictionary is what that script reads, and a person adding a job writes
both.

The self-hosted label set is a related seam and is not settled here.
This criterion takes it from the shared workflow parse, as
`fork-guards` does, and not from a repository's
`.github/actionlint.yaml`: that file is a curated per-repository
subset by design, so a repository that forgot to declare a label would
read its job as GitHub-hosted, which is the silent direction.

## Template

No template. The declaration is a file of sentences, and the only
script that reads such an inventory today has a single adopter and is
still changing; a template extracted from one moving copy would
freeze whatever that copy happened to get wrong.

Write the file once the posture is declared as `approval` or `both`.
To find the jobs it must cover:

```bash
grep -rn -B2 -A6 'runs-on' .github/workflows/
```

Then write one entry per self-hosted job a pull request can reach,
reading the job and not its name:

```json
{
  "ci.yml:unit-tests": {
    "exposure": "RUNS_PR_CODE",
    "reason": "Checks out the merge ref and runs pytest from it; nothing runs until a maintainer approves an external pull request."
  },
  "lint.yml:lint": {
    "exposure": "READS_PR_CODE",
    "reason": "Fetches the head and diffs it against base with a linter installed from the base branch; runs none of the head."
  },
  "labeller.yml:label": {
    "exposure": "NO_CHECKOUT",
    "reason": "Applies labels from the pull request API's file list and never checks out."
  }
}
```

An entry that says `RUNS_PR_CODE` is not an admission of a fault under
an approval posture: approval is what makes that arrangement
acceptable, and the entry is what tells the next maintainer that
approving the run executes the contributor's code on the runner. It is
only on a job a `pull_request_target` can reach that the same entry is
a finding.

Writing the sentence is the criterion's half. Reading it against the
job, and keeping it true when the job changes, is a reviewer's, and no
check will notice when they stop.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#fork-inventory).
