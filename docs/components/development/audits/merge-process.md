# Audit: External contribution merge process

## What we check

A repository that has ever had a pull request opened from a fork carries a
`MERGE-TEMPLATE.md`; that document embeds the current version of every
shared block the merge process is written in; and the tools its Wave 0
step names are in the repository and runnable.

The criterion is about the document a maintainer reaches for when
somebody outside the project opens a pull request. Reviewing one is not
the same job as reviewing a colleague's branch: the diff is untrusted
input, the branch's own CI configuration decides what runs, and
approving CI on a fork is an act with consequences on this fleet's
self-hosted runners. The repositories that have faced that wrote the
process down. What this criterion holds is that the ones that wrote it
down did not write thirteen different versions of the reasoning, and
that the first step of the process -- the deterministic scanners, run
before anything of the contributor's is trusted -- names tools that
exist.

### Who it applies to

Provenance, and nothing else: a repository has an external contribution
process to measure if a pull request has ever been opened against it
whose head was somewhere other than itself. A repository where every
pull request came from a branch of the repository itself is
`not_applicable`, with the reason named.

Provenance rather than authorship. An exclusion list of organisation
members drifts the day the organisation gains one, and the question is
about the shape of the contribution rather than about who made it. The
two readings do not select different repositories in this fleet today,
but they do count differently -- members work from personal forks too,
and most fork pull requests in the two largest histories are theirs.

Three readings of provenance are fixed, because getting any of them
wrong closes this criterion's open issue in every repository it is
wrong about:

* **A head repository is compared by its full name, never by its
  owner.** A fork under the base repository's own owner has the same
  owner and a different full name, and it is a fork.
* **A pull request with no head repository at all counts as a fork's.**
  A branch of the base repository always has a head repository, so the
  shape is a contributor who deleted their fork, which is common for a
  contribution that was closed rather than merged.
* **An incomplete read is never a negative.** A query that did not
  answer, and a walk of the history that reached its page cap, both
  report `error`. `not_applicable` is a verdict, and a verdict closes
  an issue.

Nothing in the GitHub API filters pull requests by their head
repository, so provenance is read by walking the history a page at a
time, oldest first, stopping at the first fork pull request. Oldest
first is the cheaper order on this fleet as it stands -- most
repositories that have ever had a fork pull request opened took their first
one early -- and not a property of histories in general: a repository
whose only contribution is recent pays for the whole history either way
round. The walk is capped at twelve pages of a hundred. What has to fit
under that cap is not the longest history in the fleet but the longest
one that cannot stop early, because a repository with no fork pull
request can only answer "none" by reading to the end; the cap is better
than twice that today. Two histories are longer than the cap, and each
has a fork pull request in its oldest hundred, so neither walk reaches
a second page. One that did reach the cap would report `error`, which
is the honest verdict for a read that did not finish, and which is why
the cap is re-measured whenever the fleet's histories are.

Because the criterion reads the network for its verdict, a scheduled
run treats that `error` as the audit failing to ask rather than as the
repository failing: it shows as an `error` cell on the compliance page
and files no audit-failure issue. Growth alone could make that
permanent and quiet, which is the cost the cap's margin buys against.

### The blocks

There is no byte-identical `MERGE-TEMPLATE.md` to compare a copy
against, and none could be kept honest -- the copies differ throughout
rather than in a region a customisation boundary could follow. So the
usual relationship between a template and its copies is inverted: the
canonical wording lives in shared blocks embedded in each repository's
own document, and everything outside a block is that repository's own.
A block is a statement that a passage is shared on purpose.

Thirteen blocks are required:

| Block | Covers |
|-------|--------|
| `fork-safe-check` | The rubric for what a fork-safe lane may and may not do |
| `merge-process-philosophy` | The principles for merging external pull requests |
| `merge-process-teachy-level` | The teaching posture the operator picks before review starts, and how it routes findings |
| `merge-process-state-file-setup` | Copying the review state template into the worktree, and keeping it unstaged |
| `merge-process-wave0-tooling` | Why the deterministic Wave 0 tools run first, and that they come from the base branch |
| `merge-process-scanner-self-match` | Why a branch that edits the scanners' own documentation trips them, and what to do |
| `merge-process-injection-brief` | The brief for the prompt-injection review: where the range comes from, the question asked, and where to look |
| `merge-process-injection-reporting` | How that review reports, and the reviewer's own exposure to the diff |
| `merge-process-triage` | The classes findings are sorted into, and the action for each |
| `merge-process-followup-plan-sections` | The sections a follow-up plan carries |
| `merge-process-fork-ci-approval` | Reading the process before approving CI on a fork's pull request |
| `merge-process-state-file-moments` | When the review state file must be updated |
| `merge-process-state-file-habits` | The habits that keep it useful, and the resume section at its top |

A block is a finding when it is absent, when it carries a version older
than the canonical one, when its wording has drifted from the canonical
copy, when it is embedded twice, and when its begin marker has no end
marker of its own. Every shared block embedded in the document is
compared, not only the thirteen required ones, so a block with no
canonical copy in `templates/shared-blocks/` -- a fourteenth block, or
one whose canonical file has been deleted -- is a finding too ("unknown
shared block"). Each finding names the canonical file to copy from,
which is always `templates/shared-blocks/<block name>.md` in the
development repository.

Nothing outside the blocks is compared. That is the weakest of the
three shapes `templates.md` ranks and the strongest this document's
shape allows: it says nothing about text no block covers, and in
particular it asserts no `##` heading skeleton. The three copies do not
share one -- one of them has no first-pass-read step at all, and one
punctuates its wave headings differently throughout -- so any skeleton
assertable today would fail at least one copy on typography rather than
on the merge process, and an intersection-shaped one would assert too
little to be worth a criterion.

### The Wave 0 step

The first step of the process runs deterministic scanners over the
contributor's branch before anything of theirs is trusted, from the
base branch rather than from the branch under review. A document that
embeds the reasoning and then names no scanners has adopted the
wording and not the step, so the step itself is read.

The step is found by its `##` heading, which names Wave 0; the copies
punctuate the rest of that heading differently, so only those two words
and the heading level are matched. It runs to the next heading of the
same level or higher, so the notes a copy hangs below it are part of
it. The scanner table is recognised by a header of exactly
`Check | Tool | Looks for`, in that order; a renamed, reordered or
extra column is the "no longer introduces the scanner table" verdict
below. Three states have three verdicts:

| State of the step | Verdict |
|---|---|
| No heading names Wave 0 | `fail`, naming the heading and the block to copy the wording from |
| More than one does | `fail`, because which one is the step cannot be read |
| The heading is there and no longer introduces the scanner table | `fail`, naming the heading and the file |

None of those is an `error`. A malformed document belongs to the
audited repository, so the finding is about that repository -- and an
`error` touches no issue, so an `error` here would let an adopter
silence the criterion by breaking its own heading.

Two kinds of path are read out of the step, and which kind a path is
depends on where it is written rather than on what it looks like:

* **A path invoked as a command** is the command word of a line in a
  fenced `sh`, `bash` or `shell` block of the step (not `console`), or the script argument to `bash`,
  `sh` or `python3` there, including through the
  `bash <(git show <ref>:<path>)` form the copies use to run a scanner
  out of the base branch. The ref is not part of the path. Such a path
  must be present, must be a regular file, and must carry the
  executable bit. A bare word with no directory separator is a program
  on the operator's PATH rather than a path in the repository, and is
  not looked for. A token in one of those positions that is neither --
  a substitution of some other shape, a quoted fragment -- is a
  `fail` saying the criterion cannot classify it, because a token it
  cannot read is a tool it did not check.
* **A path the step reads** is one named in the Tool column of the
  scanner table: the scanners themselves and the configuration they are
  pinned to. Only its presence is asked about. The other two columns of
  that table, and the prose around it, are not read, and that is
  deliberate rather than an omission -- all three copies discuss the
  *contributor's* scanner configuration there, the files a reviewer
  should watch for being added, and scanner rule names that are not
  paths at all, none of which the repository is expected to contain.

**Presence here means present in the clone, not readable.** Elsewhere
in this directory a path that is not a regular file once symlinks are
followed, and a file over the 2 MiB read cap, are both absent; see the
reading paragraph in this directory's README, which this criterion is
the one exception to. The exception is deliberate. A scanner's
configuration file can be larger than the read cap, and reporting it
missing would be a false finding about the repository, so existence is
asked of the name rather than of the audit's ability to read it. The
cost is that a directory occupying the name reads as present, which is
why a path invoked as a command is separately required to be a regular
file. A path resolving out of the clone -- an absolute path, a `..`, a
symlink pointing outside -- is refused rather than followed, and is
reported as not being in the repository.

### The issue it files

The check id is `merge-process`, and the issue it files is titled
`Consistency: External contribution merge process`. That title is the
fleet-wide idempotency key: open issues are matched by exact title to
decide whether one already exists, so renaming it orphans every open
issue for this check across the fleet and files a fresh one beside
each. It is an interface, not a label.

Every repository the criterion selects fails it today. The three that
carry a `MERGE-TEMPLATE.md` predate the shared blocks, so they fail the
block checks much as the ones carrying no such document do, and the fix
is one sweep across the fleet rather than work that each repository can
pick up on its own. So the filing is withheld for the time being --
`ISSUES_WITHHELD` in `scripts/audit-manage-issues.py` names the
criterion, the verdict is reported on the compliance page and in the
results, and no issue is created until the sweep has landed and the
entry is deleted.

## Template

Template: `templates/merge-process/`
See: `templates/merge-process/README.md`

That directory ships no document, because there is none to copy. What
it holds is the list of blocks and the reasoning for the inversion.
The blocks themselves are in `templates/shared-blocks/`, one file per
block, each delimited by the markers an adopter copies verbatim --
begin marker, body and end marker together.

## How to fix it

Copy each block in the table above out of
`templates/shared-blocks/<block name>.md` in the development
repository, markers included, into the place in `MERGE-TEMPLATE.md`
where that part of the process is described, and delete the local
wording it replaces. Three of them interrupt a bulleted list, so a copy
of one arrives as an end marker, a begin marker and a header paragraph
mid-list; the shared-blocks README says why that is the lesser evil.

A finding about a stale block is a version bump and a re-copy, never a
hand edit of the embedded text: the version in the marker is what the
audit compares, so editing the body without the marker leaves the copy
reading as current and drifted.

For the Wave 0 step, the fix is in the repository rather than in a
block. A scanner the step names and the repository does not have is
either a script to write or a line to correct, and a script that is
there without its executable bit is one `chmod +x` and a commit.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#merge-process).
