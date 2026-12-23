# Audit: Reading guide

## What we check

Every project with a codebase worth the name carries a **reading
guide**: an order to read its code in, and what to look at in each
file. It lives at `docs/reading-guide.md`, and the top-level
`README.md` links it.

Two halves, one criterion. A guide nobody is told about is a guide
nobody reads, which is how andris came to have a thorough one that
its own README has never mentioned.

"Is this a good reading guide" is a judgment call, so the automated
check enforces measurable proxies:

* `docs/reading-guide.md` exists and is at least **40 lines** -- a
  floor under the placeholder committed to close the issue, set well
  below the shortest real guide in the fleet;
* the top-level `README.md` links it. The link may be relative or
  absolute: `readme-absolute-links` is the criterion that insists on
  absolute, and failing one README twice for one link would only have
  it fixed twice.

Both findings are reported in one issue. They are one piece of work.

The criterion applies to a repository with **25 or more tracked
non-test source files** -- `.c`, `.cc`, `.cpp`, `.go`, `.h`, `.js`,
`.py`, `.rs` and `.ts`, less anything under a `tests/` directory or
named as a test. Below that it reports N/A with the count as the
reason: a reader can get their bearings in a four-file project by
opening the four files, and a document about it would be ceremony. A
docs-only repository reports N/A too -- there is no codebase to read
in order.

Vendored trees (`vendor/`, `third_party/`, `node_modules/`) and
byte-identical copies of the fleet's own tooling are not counted
either: they are not the repository's code to read. The extension list
is the languages the in-scope repositories were measured in, not a
judgment about others; add `.tsx`, `.hpp` and the like when a
repository written in them is adopted.

Shell is deliberately not counted. A tree of helper scripts in
`tools/` is not a codebase anybody reads in order, and counting it
would put repositories whose only source is CI glue over the
threshold.

## Why one name, and why the README

The guide exists for somebody who has never opened the repository
before. That is the whole of its audience, and it means both halves of
the rule are about discovery rather than about content.

`docs/reading-guide.md` is one name across the fleet for the same
reason `AGENTS.md` is: a path a newcomer has to search for is a path
they will not find. instar's Lions-style commentary under
`docs/commentary/` was where the idea came from and is richer than one
file -- a reading order beside a record of the architectural decisions
-- but richer is not the same as discoverable, and a repository that
has grown its own shape for the guide can still put the canonical name
at the front door and point from there.

The README is where a newcomer actually arrives. It is a pitch and
stays one: the guide belongs in its curated links into `docs/`, as one
line, not as a summary of what the guide says.

## What a guide contains

The two in the fleet are the worked examples, and they agree on more
than they differ:

* An **order**, not an inventory. Start at the binary's entry point,
  follow what happens next, and end at the tests, the build and the
  tooling. A reader who follows it top to bottom has seen every major
  module and how they connect.
* **What to look at** in each file, which is the part that cannot be
  derived from the code: the invariants it keeps, where a mistake
  would be subtle, and what to open beside it.
* **The conventions that hold everywhere**, stated once at the front,
  so the reader is not deducing them a file at a time.
* **Code named by symbol**, never by line number -- the same rule
  `docs-line-references` holds the rest of the documentation to, and
  the reason a guide can be maintained at all.

Where a repository has review tracking, the guide's order is also the
order `tools/review-tracking.sh next` offers files in, which is worth
saying in the guide itself: it makes the last sections, the ones with
no headings, legibly a map of what remains rather than a sequence.

## When the guide stops making sense

This is the part of the criterion that is not about documentation.

If writing the guide means explaining something that makes no sense --
a seam that has to be apologised for, a flow the reader has to be
walked around rather than through, a file whose contents can only be
explained by how it came to be -- then the finding is not in the
guide. **The code is due a refactor.** Write the explanation down, by
all means, and then treat it as the bug report it is.

A reading guide is the cheapest structural review a project gets.
Nothing else in the fleet forces somebody to state, in order and in
prose, what each part of the system is for; and a design that cannot
survive being stated that way has already told you something. The
audit cannot measure this -- it is exactly the judgment the proxies
above stand in for -- so it is asked of a person instead: the
`reading-guide-discipline` shared block puts it to the documentation
reviewer on every push, as a finding to size and place rather than a
blocker on the branch in hand. `docs/audits/README.md` under "Beyond
the audits" is the standing invitation to act on it with a large
refactor rather than a footnote.

## What this does not cover

Whether the guide is current, whether its order is the useful one, and
whether it covers the code that matters are all unmeasured. A guide
rots the way any document does, and a guide describing files a branch
moved is worse than none -- so keeping it honest is a review question,
delegated to the same push-time review that holds `README.md` to its
pitch. The `reading-guide-discipline` shared block carries it, in the
documentation-review section of each repository's `PUSH-AUDIT.md` (see
the [push-audit](/components/development/audits/push-audit/) audit), and carries the refactor rule
above with it.

## Rollout cost

Measured on 2026-12-23, the threshold puts ten repositories in scope
and leaves thirteen out. This repository is one of the ten: it has
well over 25 tracked non-test source files under `scripts/`, no
`docs/reading-guide.md` and no README link, so it fails the criterion
from the first scheduled run and gets a `Reading guide` issue like any
other. Writing its guide is tracked separately from the change that
adds the criterion. Which of the other nine already comply is not
recorded here: the compliance page below is the count, and it is
regenerated on every run.

## Template

No template -- the content is the project's own. The two guides in the
fleet are the examples to work from: `docs/reading-guide.md` in andris
and `docs/commentary/` in instar.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#reading-guide).
