# Retiring finished plans

A plan in `docs/plans/` is written to get one piece of work done.
Once that work is finished, the plan is *retired*: what it knew that
is still worth knowing is moved to where it will be maintained, and
its files are deleted. This page defines when a plan is eligible and
what retiring one involves.

## Why

Nothing removes a finished plan, so `docs/plans/` only grows. In
October 2026 shakenfist and ryll each held over 180 plan files --
more than 100,000 lines in shakenfist -- and ryll had 23 plans that
had been finished for more than 90 days. Every agent session that
searches a repository wades through plans describing code that has
since been rewritten, and treats them as current. Worse, what a
finished plan holds that the documentation does not -- why the code
is that shape, which designs were tried and rejected, the work it
deferred -- is never read again, so it is lost while still sitting
in the tree.

## Eligibility

A plan is eligible for retirement when both of these hold:

* its row in `docs/plans/index.md` has the status `Complete`,
  `Superseded` or `Abandoned`; and
* that status was reached more than 90 days ago: the clock starts
  at the commit where the row last changed into a terminal status.

The clock is the status change, read from the history of
`docs/plans/index.md`, rather than the last commit touching the
plan or a date written into it. Finished plans are edited all the
time by changes that are not about them -- a sweep making links
absolute, a template fix, and retirement itself rewriting pointers
in other plans -- so a clock that restarts on every touch never runs
out. A plan that is reopened and finished again starts a new clock.
Only a change into a terminal status from one that is not starts
the clock: a move from one terminal status to another, such as
`Complete` to `Superseded`, and an edit that leaves the status
alone, such as rewriting the row's link, do not.
`Superseded` and `Abandoned` plans retire on the same clock; for an
abandoned plan, the reasoning worth keeping is usually why it was
abandoned.

A plan listed in a table with no `Status` column records no status,
so it is never eligible. The audit reports such plans and never
fails for them, because the alternative is demanding a status that
somebody invents to clear an issue, and an invented status in the
one page people read to decide what wants attention is worse than
none. A repository that keeps such a table should say in its index
why, as `private-ci` does.

**What the subject column is called does not matter, and neither
does the `PLAN-` prefix.** A repository may keep a second table for
documents that are not plans -- point-in-time investigations, a
measurement several plans rest on -- and name its subject column
`Document` rather than `Plan` so that the prefix keeps meaning
"intended work". Such a document still retires: it is in
`docs/plans/`, its row records a terminal status, the clock reads
that status the same way, and what it holds is exactly what
retirement exists to preserve -- a measurement, with what it was
measured on and when. Naming is about what a reader should expect
of a document, not about whether its reasoning is maintained.

So retirement takes the subject column to be the one beside `Date`,
which is where `plan-index` requires it in the plans table and where
every such second table puts it too, rather than matching the
heading text. Retirement only: the `plan-index` and
`plan-shared-blocks` criteria read the index through a second reader
that records only a link whose basename starts with `PLAN-`, so an
investigation headed `Document` retires on this clock but its shared
blocks are not checked. That is deliberate --
[plan-shared-blocks](/components/development/audits/plan-shared-blocks/) says why under
*What we deliberately do not check* -- and it is why this paragraph
says retirement rather than the readers.

A column found that way has to show what it holds, because its
heading does not: a row counts as a subject only where its cell
links a document in `docs/plans/`, either as a local path or as a
permalink into this repository. A table headed `| Date | Release |`
whose second cell links `../releases/2026.1.md` is therefore not
read as a document that retires -- a `Plan` heading asserts its
cells are plans, a column found by its position asserts nothing,
and without that bound such a row would be dated off the index's
own history and named for deletion after ninety days. Nothing else
about the row is reported either, for the reason the paragraph
below gives about rows that carry no link at all.

A table with neither a `Date` column nor a `Plan` column names no
subject retirement can read, so it is skipped here rather than
reported. Where such a table carries a link,
[`plan-index`](/components/development/audits/plan-index/) already fails the repository for
it, under its own title, because it holds every linked table in the
index to the `Date` then `Plan` lead -- and one cause failing two
criteria is what the rest of this tooling avoids. Where it carries no
link at all it is not an index of documents, and a subject column
read out of it positionally would report every one of its rows as a
plan nothing links. Neither case is a plan that retirement should be
naming, and neither is silent: the first is somebody else's finding
and the second is not a finding.

One caveat, which is why no audited repository keeps such a table
today. [`plan-index`](/components/development/audits/plan-index/) holds every table in the
index that carries a link to the `Date` then `Plan` lead, so a
second table headed `Date | Document` fails it. `mach33labs/33fl`,
where this was found, is not in the audit matrix, so nothing there
measures it. Retirement and `plan-index` therefore disagree about
such a table, and an audited repository that wants one needs that
settled first. Retirement's answer is written here because it is the
question that was asked, and it is the half that decides whether the
reasoning in those documents is maintained at all; whether
`plan-index` should learn the same rule is a separate judgement about
a criterion whose lead requirement exists to keep the plans table
machine-readable, tracked as
[shakenfist/development#499](https://github.com/shakenfist/development/issues/499).
Until that is settled, a repository that wants such a table should
raise it there rather than adding one and collecting a `plan-index`
finding for it.

## What retiring involves

1. **`docs/` describes what the plan built.** Usually it already
   does; where it does not, the gap is filled.
2. **The plan's reasoning is written down where it will be
   maintained** -- in `docs/`, or in `ARCHITECTURE.md` where it is
   about the shape of the system. That means the constraints it
   verified, the measurements it took, the alternatives it rejected
   and why, and any push-audit findings it declined in writing.
   This is the part most easily lost, and the part whose loss costs
   most: it is how the next change avoids re-proposing a design that
   has already failed.
3. **Each *Future work* item still worth doing becomes a GitHub
   issue**, labelled `from-retired-plan`. The issues are filed while
   the pull request is prepared and listed in its body; if the pull
   request is closed unmerged, they are closed again. Items dropped
   instead are listed in the body too, each with a reason.
4. **Every pointer to the plan is rewritten**, to the new home of
   whatever it was pointing at, or to the permalink below. Search for
   each file's basename (`git grep -n PLAN-example.md`), master and
   phase files alike. Two kinds of pointer are caught if missed:
   relative links inside `docs/` are reported by
   [`docs-external-links`](/components/development/audits/docs-external-links/), and plan
   references in source by
   [`plan-source-references`](/components/development/audits/plan-source-references/).
   Nothing catches the rest, which become silent 404s and stale
   names: absolute `blob/<branch>` links in `README.md`, and plan
   names in backticks in `AGENTS.md`, `ARCHITECTURE.md`, other plans
   and `.claude/`. A build input under `docs/plans/`, such as
   `order.yml`, is the exception: it is keyed by file name, and the
   file is going away, so its entry is deleted rather than pinned
   to a permalink.
5. **The master plan and its phase files are deleted.**
6. **The index row stays.** It keeps its date, intent and status,
   and its link becomes a permalink to the plan's final text:

   ```
   https://github.com/shakenfist/<repo>/blob/<sha>/docs/plans/<file>
   ```

   where `<sha>` is

   ```
   git log -1 --format=%H origin/<default> -- docs/plans/<file>
   ```

   That is the last commit on the default branch that changed the
   file, so it holds the final text and, being on the default branch,
   is never garbage collected. Never link `blob/main`: once the file
   is deleted that is a 404. The index stays the complete history of
   what the repository has planned, and `git` keeps the text. The row
   is marked `(retired)` after its link, in the `Plan` cell, and the
   index says once, in a paragraph before its table, what a pinned
   link means. That paragraph says the pinned copy is frozen history
   rather than a maintained document, so it may state things a later
   phase overturned. A row whose link is an absolute URL registers no
   local plan, so [`plan-index`](/components/development/audits/plan-index/) accepts a
   retired row as it stands.

## What it is not

* **Retired is not a status.** A retired plan's row still reads
  `Complete`, `Superseded` or `Abandoned`. A status says whether a
  plan still wants attention, and a retired plan does not; that its
  text now lives only in history is already shown by the link. The
  `(retired)` marker does not contradict this: it sits in the `Plan`
  cell, beside the link, and the `Status` cell is untouched. It
  labels the link, saying that the text behind it is frozen, and
  does not say anything about the plan's status.
* **A plan whose reasoning cannot be placed is not retired.** If
  there is no sensible home in `docs/` for why the code is the shape
  it is, the plan is left where it is and reported, so that a person
  can decide. Deleting the only copy of a decision's justification
  to meet a 90-day rule is exactly the loss retirement exists to
  prevent.
* **It is never automatic.** Retirement always goes through a
  reviewed pull request: one per repository, one commit per plan,
  merged by a person. It is deliberately not part of the
  `prune-reviews` workflow, which pushes straight to the default
  branch and is safe only because what it does is computable.
  Deciding where a plan's reasoning belongs is not.

## History

ryll's `docs/plans/completed/` was an earlier approach: finished
phase files were moved there by hand and kept in the tree.
Retirement replaces it; the files in it retire like any others.

That is true of any local convention for finished plans: a
`completed/` directory, a prose status, a per-repository rule. A
retirement that contradicts one reconciles it. The retirement wins,
and its commit says so.

The `retire-plans` skill in the private `llm-setup` repository does
this, one pull request per repository. Its `retire-plans` helper does
the parts with one right answer: listing eligible plans, finding
pointers, computing permalinks, rewriting the index row and checking
the result against the audit criteria above.
