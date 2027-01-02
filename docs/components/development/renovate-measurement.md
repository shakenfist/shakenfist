# Measuring what Renovate costs

`scripts/renovate-measure.py` answers four questions about Renovate
over a window of dates: how many pull requests it opened and of what
kind, how much of the fleet's CI time those pull requests used, how
regularly the central runner fired, and how long a security fix took
to arrive after its advisory was published. It exists so that a figure
quoted about Renovate can be produced again by anyone, with the same
method, rather than remembered. Every figure below that can be
reproduced comes with the invocation that reproduces it.

It reads and never writes. It needs `RENOVATE_TOKEN` in the
environment, as `scripts/renovate-check-push.py` does, and uses only
the standard library plus the shared API layer in
`scripts/github_api.py`. The runner and the preset it measures are
described in [the Renovate
audit](/components/development/audits/renovate/#the-central-runner).

```
RENOVATE_TOKEN=$(gh auth token) python3 scripts/renovate-measure.py --from 2027-01-01 --to 2027-01-31
```

The repositories measured are derived, not listed: the unarchived
repositories in the organisation whose default branch carries a
`renovate.json`, the rule the runner's push probe uses. The derived
set and its size are printed at the top of every run, so a run that
quietly saw a smaller fleet shows it.

## The window

The window is read in `Australia/Sydney`, the timezone the update
schedule is written in, and not in UTC. This matters more than it
looks. The monthly CI tooling group and the majors fire on the first
day of the month, which means at a Sydney midnight, which in January
is eleven hours before the UTC date changes. A window bounded on UTC
dates for January starts eleven hours into the day the batch fired,
after most of the batch it was chosen to contain, and reports a
fraction of it. A bare date is therefore midnight in the window
timezone, and `--to` covers the whole day it names.

Either edge can instead be an instant, for a window that has to begin
when something changed rather than at the midnight before it. An
instant with an offset (`2026-11-23T09:28:00Z`) is taken as written.
An instant with no offset is read in the window timezone. For an
instant, `--to` is the first moment left out, so the window is half
open.

`--window-timezone utc` reads bare dates as UTC midnights. It exists
to reconcile against a figure that someone counted on UTC dates, and
for nothing else. Day buckets in the output are always
`Australia/Sydney` days whichever way the window is read, because that
is where the batches fall. The first lines of the output say which
instants the window resolved to and how each edge was read, so no
figure is quoted without its span.

GitHub's `created=` filter takes whole UTC dates, so each listing is
requested for the UTC days the window touches and then filtered to the
window's instants in the script. Every measurement filters against the
same pair of instants, so two sections cannot disagree about what the
window was.

## Which pull requests are Renovate's

A pull request is Renovate's when its head branch starts with
`renovate/`, and for no other reason. The two obvious alternatives are
both wrong:

* **The author.** `shakenfist-bot` opens more than Renovate's pull
  requests: documentation syncs, daily rebase branches and generated
  data updates. Across the fleet since 2026-10-15, 968 pull requests
  carried that author and 281 of them were not Renovate's, so the
  author count runs 41% above the branch count. The margin is a
  property of the window and not a constant: over the shorter window
  below it is 102 against 63, which is 62% above.
* **The title.** Titles that look like updates also catch hand-written
  ones. Of 712 title matches in the same period, 25 were false
  positives, including a pull request titled "Pin the publish job to a
  persistent runner." on a branch named `vm-label-for-publish-jobs`.

The branch prefix returned 687, which was exactly what Renovate
opened. The author-filtered count is printed beside the
branch-filtered one on every run, so a Renovate pull request on some
other branch name would show as a widening difference and not as a
silent omission.

Once selected, each pull request is classified into one stream by its
branch, and the streams are exclusive and sum to the total:

| Stream | Branch | Row |
|---|---|---|
| `renovate-pin` | `renovate/renovate-*`, the runner's own pinned Renovate version | A |
| `ci-tooling` | `renovate/ci-tooling`, the monthly group of GitHub Actions and pre-commit hooks | B |
| `runtime` | everything else: what a project depends on | C |
| `lock-file` | `renovate/lock-file-maintenance`, or the title `Lock file maintenance` | none |

The rows are the three streams the cadence was originally estimated
from. Lock file maintenance is a fourth stream no estimate covered, so
it is counted and left unlettered.

Security is an attribute and not a stream. Renovate ends the title of
a security update with `[SECURITY]` -- a suffix, not a prefix, so a
title that merely begins with the word does not count. A security bump
of a runtime dependency is a runtime update that jumped the queue;
moving it out of its stream would leave the streams no longer
accounting for what was opened.

The output reports the total, the per-repository and per-stream
breakdowns, and a table by Sydney day with the number of repositories
each day touched. The pull request listing has no date filter, so it
is read newest first and abandoned at the first pull request older
than the window; a repository that hit the 1,000-result cap before
reaching the window's start is named in the warnings, because its
count would otherwise be short without looking it.

## CI time

CI time is the sum of wall-clock run durations, from `run_started_at`
to `updated_at`, over the repository's workflow runs created in the
window. A run is Renovate's when its `head_branch` starts with
`renovate/`. A merge-queue run (`event: merge_group`) is named for the
queue and not for the branch that entered it, so it is attributed
through the pull request number in the queue branch name, which costs
one extra read per queued pull request. Those runs are counted, and
shown separately.

The figure is a share: Renovate's runs and minutes over all runs and
minutes in the same repositories and the same window, taken from the
same listing, so numerator and denominator cannot disagree about what
was counted. It is wall clock on a mixed pool of self-hosted runners
and is not cost. Per-job minutes for Renovate's runs are summed and
reported beside it, because the two differ whenever a run queued for a
runner.

Billable minutes are not used because they do not exist for this
fleet. The fleet runs on self-hosted runners and a run's `/timing`
endpoint reports `"billable":{}` for those. The organisation billing
usage endpoint answers, but covers only GitHub-hosted minutes, which
here is almost entirely Windows and macOS builds of one repository,
and the older `/settings/billing/actions` endpoint returns 410.

A window holding more runs than the result cap is read a day at a
time. The total is read first with one result per page, since
`total_count` stays accurate above the cap, and only a window that
exceeds the cap is sliced. A single day that itself exceeds the cap is
reported as counted short.

## Fleet run cadence

The runner is dispatched about hourly by the conductor, and the
question is whether it was. The script reads every run of
`renovate-fleet.yml` in `shakenfist/development` over the window and
reports the gaps between them: count, runs per day, median, mean,
longest, and the number over 90 minutes, which is what an hourly
dispatch should not produce. This is the dispatch series. It reads the
same workflow whatever `--repo` says, because the fleet pass is one
workflow.

There is a second thing worth knowing and the dispatch series cannot
see it: a pass that was dispatched on time and then waited for a
runner. That wait is read from the jobs endpoint, and it is the job's
`started_at` minus the **job's** `created_at`, taking the
longest-waiting job of each run, since one job left queued is the pass
left queued. It costs one extra request per run and is reported as its
own distribution with its longest case named by run and job.

The tempting shortcut is the run's own `run_started_at`, and it is
wrong. For a `workflow_dispatch` run, `run_started_at` equals
`created_at`: the field records when the run began, not when a runner
took it, and the wait happens inside the run. A measurement built on
it produces two identical series and a queue delay of zero. The script
still reports the start series, and says in the output when it is
identical to the dispatch series, which on this workflow it has been
in every window measured.

The case that shows why the job-level figure matters is run
47437882592 in December 2026. The conductor dispatched it on time, so
a dispatch-gap measure saw nothing unusual. Its job was created at
22:24:43 and started at 23:45:47, 81.1 minutes later, and no pass ran
in that hour. Over the surrounding window the median wait was 2.3
minutes and the mean 5.1, so the fleet normally starts within minutes
and the long wait is an outlier.

The oldest run of the fleet workflow the API holds was created on
2026-11-14, which is the first it ever ran. A window that starts
before it is not refused: it produces a warning saying the cadence
covers the listed part only. The warning needs the listing to be under
the 1,000-result cap and says nothing once it is over. The count the
warning reports is how many runs there have been, not a ceiling on how
many are kept; the first run was still listed 48 days on, so retention
does not bite on a window read a few weeks later.

## Security latency

For each `[SECURITY]` pull request the script finds the publication
date of the advisory it fixes, and reports the time from publication
to the pull request's creation. The advisory comes from one of three
sources, and which one answered is recorded for every pull request:

* **Dependabot.** The repository's alerts
  (`dependabot/alerts?state=all`) are matched on the package named in
  the title, preferring an alert whose first patched version is the
  version the title moves to. A match answers on its own.
* **GitHub advisories.** Otherwise each identifier in the pull request
  body is dated, and a `GHSA-` identifier is read from `GET
  /advisories/{id}`.
* **OSV.** A `RUSTSEC-` identifier is read from `api.osv.dev`. This is
  the only read that does not go to GitHub, and the only
  unauthenticated one. It is needed because a Rust advisory reaches
  OSV days before it reaches GitHub's database: RUSTSEC-2026-0649 and
  -0650 were on OSV on 2026-12-06 and had no GitHub advisory on
  2026-12-08.

The sources publish on different pipelines, so the results are
reported per source and never pooled. Latency is reported as a
**median with its sample size**, plus the shortest and longest, and
never as a mean. The reason is in the data. A pull request body can
carry several advisories, and an advisory can be years older than the
fix: the `rsa` crate's RUSTSEC-2023-0071 has been open since November
2023, so when `shakenfist/ryll`#890 fixed it the correct latency was
26531 hours. Averaged with a fix that arrived 4.3 hours after its
advisory, that gives 13267 hours, which describes neither.

Such a pull request is a real fix, but what it measures is how long
the advisory had been waiting, not how fast the fleet reacted. So an
advisory published before the window opened is listed separately, as a
pre-existing advisory newly fixed, and kept out of the reaction-time
figure. Where a pull request names several advisories the output says
which one the date came from: the newest published inside the window,
since that is the one the update is a reaction to, and failing that
the newest found. A pull request whose advisory cannot be dated at all
is listed as unresolved with the identifiers it carried, never
dropped, so a gap shows in the output and not as a flattering sample.

## Held updates

The preset allows at most two new pull requests an hour per
repository. A held update is not visible afterwards: the dependency
dashboard is an issue body that Renovate rewrites in place, and GitHub
does not serve the history of an issue body. What survives is the
shape the cap leaves in the creation timestamps.

The script groups the selected pull requests by repository and by UTC
hour and flags a repository that opened exactly two in one hour and
then opened more in a later one. That is evidence an update was held;
it is not a count of how many, and it cannot see an update that was
held and never opened. The table lists only hours in which a
repository opened two or more, so an empty table means no repository
reached the cap in a single pass, not that nothing was held. A lower
volume is not a saving if the update was only held, which is why the
inference is reported rather than left out.

To see held updates directly, run the script during the window with
`--snapshot-dashboards`. It measures nothing over a window: it reads
each managed repository's open `Dependency Dashboard` issue and prints
the sections whose heading names rate limiting or pending updates,
verbatim and stamped with the time it was taken. It is a point in time
and says so, and a dashboard cannot be read as it stood on an earlier
day, so this is only worth doing while the window is open.

## Options

* `--from` and `--to` set the window, each an ISO date or an ISO
  instant. Both are required except with `--snapshot-dashboards`.
* `--window-timezone` is `sydney` (the default) or `utc`, and sets how
  bare dates and offset-less instants are read.
* `--org` names the organisation to measure, `shakenfist` by default.
* `--repo` measures only the named repositories instead of the derived
  set, for a narrow run. It is repeatable, and a bare name is read as
  being in `--org`. The output says that the figures cover part of the
  fleet. The cadence is the exception: it still reads the fleet
  workflow, because that is one workflow whatever is being measured.
* `--delay` is the number of seconds to wait between pages of a
  listing and between the author-count searches, to stay clear of the
  rate limit.
* `--json` writes the measurement as one JSON document on stdout.
* `--snapshot-dashboards` records each dependency dashboard as it
  stands now, instead of measuring a window.

In `--json` mode stdout holds the JSON document and nothing else, so
it can be piped into something that parses it. All progress, the
derived repository list, and warnings go to stderr, in both modes, so
a run's diagnostics never end up in the figures.

## Reproducing known figures

These windows have been counted by hand, and are how the script was
checked. Each sets `RENOVATE_TOKEN` as above.

* **63 Renovate pull requests**, 27 on the Sydney day of 2026-12-01, 1
  on 12-02, 27 on 12-05, 2 on 12-07 and 6 on 12-08: `--from 2026-11-30
  --to 2026-12-10 --window-timezone utc`. The same window by author
  alone gives 102. The `rsa` pre-existing advisory,
  `shakenfist/ryll`#890, is listed apart from reaction time here.
* **The dispatch cadence**, 274 runs with a median gap of 60.1
  minutes, mean 60.9, longest 208.9 and one gap over 90: `--repo
  development --from 2026-11-23T09:28:00Z --to 2026-12-04T23:59:59Z`.
  The same invocation reports the 81.1 minute wait on run 47437882592.

* **The before baseline**, 433 Renovate pull requests in the 30 days
  to 2026-11-11, against 611 for the same window by author alone, with
  Renovate taking 11.8% of workflow runs and 10.2% of run-minutes:
  `--from 2026-10-13 --to 2026-11-11 --window-timezone utc`. The
  window predates the central runner, so the script warned, when the
  figure was taken, that the runs listed for `renovate-fleet.yml` do
  not cover it. A re-run after the listing passed the result cap
  reports the boundary as unknown instead.

The first and last use `--window-timezone utc` because the hand counts
they reconcile against were taken on UTC dates. The default is the
right reading for a window whose purpose is to contain a monthly
batch, and gives a different number for the same dates.

## What bounds a re-run

* **Fleet runs.** Every run of `renovate-fleet.yml` since its first,
  on 2026-11-14, is still listed: 405 of them on 2026-12-10 and 920
  on 2027-01-01. The script warns when a window starts before the
  oldest run listed, which for this workflow means before it existed.
  That needs the listing to be under the 1,000-result cap: above it
  the oldest run cannot be asked for, the boundary is reported as
  unknown and no warning is given. This workflow passes the cap in
  early January 2027, so from then on the boundary is unreadable
  although every run is still held.
* **Repository runs.** Runs of ordinary repositories reach back much
  further; the oldest `occystrap` run held was created on 2026-02-19.
  Retention is not the obstacle for a window read a few weeks later.
* **The result cap.** Every listing stops at 1,000 results however it
  is paged, and the search API caps at 1,000 too. That is why runs are
  sliced by `created=` date rather than paged past the cap, and why
  the repositories with the most runs are the ones that need slicing.
* **`total_count`.** It stays accurate above the cap, so a slice read
  with `per_page=1` yields its count in one request. The script uses
  it wherever a count is all that is wanted.
* **The request budget.** One pass over the 24 repositories for a
  30-day window costs close to the 5,000 requests an hour a personal
  token is allowed, so two such passes do not fit in one hour. A
  Sydney-window pass of the 30 days to 2026-11-11, run on 2026-12-10,
  reached the last of the 24 repositories and was then refused with
  HTTP 403 at 4,997 requests used. Most of that is CI time: one job
  listing is read per Renovate run, and that window held 2,522 of
  them. Plan a long window as one pass per rate-limit hour, and give
  `--delay` a small value rather than relying on the retry.
* **Dashboards.** Not recoverable after the fact, as above.
