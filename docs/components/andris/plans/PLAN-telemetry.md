# Telemetry: an exit for what andris already measures

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository and the ryll crates it
builds on. Read the relevant source and ground your answers in what
the code actually does today. Do not speculate about either
codebase when you could read it instead. Flag uncertainty
explicitly rather than guessing, and where this file already marks
a claim as read from the code, do not weaken it to a guess.

This plan was drafted twice. The first draft described the
Prometheus exporter as an unmerged branch and asserted that andris
measures no quality of experience at all. Both were wrong: the
exporter is on `develop`, and `StatsSnapshot` already holds the
figures. Re-read before trusting any claim here about what exists.

Andris is a SPICE *server*. Consult `ARCHITECTURE.md` for the shape
of the repository and its relationship to ryll and kerbside,
`AGENTS.md` for project conventions, and
`docs/plans/PLAN-x11-desktop.md` for the design commitments. Andris
is built with `make`, which runs cargo inside a Docker devcontainer;
cargo is never run on the host.

Key references for this plan in particular:

- `andris/src/server/stats.rs`: `Stats`, `StatsSnapshot` and
  `TimingSnapshot`, and `Stats::summary`, which renders a snapshot
  to the human line. This is the data the plan gives an exit to.
- `andris/src/server/metrics.rs`: the Prometheus exporter as it
  merged, and the deliberate decision to carry no session label.
- `docs/running.md`, "The session summary" and "Prometheus
  metrics": what is documented today, including the reasoning this
  plan must not contradict.
- `andris/src/server/main_channel.rs` and `mod.rs`: the SPICE
  protocol `session_id`, which is one of the two identities phase 3
  has to join.
- `shakenfist/kerbside` `docs/configuration.md` and
  `docs/proxy-architecture.md`: the `kerbside_proxy_*` names, and
  kerbside's own database `session_id`, which is the other.
- `shakenfist/development` `docs/consistency-audits.md`,
  `docs/audits/console-logging.md`, `scripts/audit/checks/` and
  `templates/shared-blocks/README.md`: the two mechanisms phases 1
  and 4 use, and the precedent for a check that reads source.

Where a question touches Prometheus naming conventions, the
`process_*` namespace, or exposition cardinality at fleet scale,
research it rather than recalling it.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

Andris already measures almost everything a dashboard would want
from a SPICE server. What it does not have is a way to get those
figures out of the process.

The Prometheus exporter merged and is on `develop` as
`andris/src/server/metrics.rs`. It serves `/metrics` only when
`--metrics-address` is given, refuses a non-loopback bind without
`--metrics-allow-remote`, and exposes eighteen process-wide
metrics: frames, refreshes, draws and draw bytes by `{encoding}`,
channel bytes by `{channel}`, the stream and audio families,
sessions total and live, and process CPU and resident memory.

Separately, `StatsSnapshot` in `andris/src/server/stats.rs` is a
complete, documented, `Copy` struct holding every figure the
ten-second session summary prints: `capture` and `encode` as
`TimingSnapshot`, and likewise `ack_lag`, `window_wait`,
`budget_wait` and `ping`; per-channel bytes; per-encoding draws and
bytes; `captured_area`, `changed_area` and `scrub_tiles`; and the
stream and audio counters. `Stats::summary(elapsed, clients)`
renders it to a `String`, which goes to stderr through `tracing`.

So the server-side cost of a session -- how long a capture takes,
how long an encode takes, how long the client made andris wait and
which gate caused the wait -- is measured, computed every ten
seconds, formatted into one good English sentence, and then
discarded. Nothing can scrape it, join it to anything, or aggregate
it across more than one desktop.

The repository has already paid for that once.
`tools/parse-andris-session.py` exists to read those figures back
out of a log: it strips ANSI, matches the session-end line, anchors
every figure on its own label so that `tracing`'s prefix and suffix
fields do not matter, and prints JSON or TSV. It has a fixture test
in `tools/test-parse-andris-session.sh` and a pre-commit hook to
keep it working. It was built because the flow-control plan's
shaped-link rig needed the numbers and there was no other way to
get them.

That tool is the strongest argument in this plan. Andris needed
machine-readable session figures badly enough to write and maintain
a regex parser for its own prose, and to guard that parser with
tests, rather than emit the struct it already had. Phase 2 makes
the parser unnecessary.

Three facts about the surrounding fleet shape what this plan can
do.

First, andris deliberately carries no session label on any metric.
`docs/running.md` gives the reason: a session id is random and a
desktop sees many, so a label of one would grow the series set
without bound. That decision is correct and this plan does not
revisit it. It does mean that per-session figures can never live in
the exposition, so they need a different exit.

Second, there are two unrelated session identities. Andris has a
SPICE protocol `session_id`, a `u32` sent in `MAIN_INIT`, which
says nothing about who is connected. Kerbside has a database
`session_id` tied to the ticket, which is the only one that knows
the user. Joining a display cost to a person requires both.

Third, andris and kerbside already measure the same thing under
different names, and sometimes in different kinds of output
altogether. Both count bytes on the wire:
`andris_channel_bytes_total` against
`kerbside_proxy_bytes_relayed_total`. Both count live sessions:
`andris_sessions_live` against `kerbside_proxy_active_connections`.
Most sharply, both watch SPICE ack-window stalling -- kerbside as
the metrics `kerbside_proxy_ack_window_stalled_seconds_total` and
`ack_window_stalls_total`, andris as `window_wait`, a count and a
millisecond total that exist only inside a log line, and which
andris splits from `budget_wait` so that the two say which gate
paced the link. Nothing can join any of these pairs, and the
ack-window pair does not even agree on what kind of signal it is.

This plan implements open question 1 of `mach33labs/www`
`docs/plans/PLAN-vdi-ecosystem.md`, which is the ecosystem-level
survey these gaps were found in.


## Mission and problem statement

Give the figures andris already computes a machine-readable exit,
and make the names it exports mean the same thing as kerbside's.

The problem is not instrumentation. It is that per-session cost is
trapped in prose, that nothing can join a display cost to a user,
and that two components measure one phenomenon under two names with
no authority to settle which is right.

The deliverable is in three parts: a structured session record from
andris, a join between the two session identities that needs no
wire change, and a naming contract hosted and enforced in
`shakenfist/development` but decided by the components.

What this plan is not. It does not build a dashboard. It does not
measure input-to-photon, which only the client can see and which
belongs to a ryll plan. It does not patch spice-server so that VM
consoles have any server-side cost at all; that is
`kerbside-patches`, and the ecosystem plan already points at a
phase aimed at it. It does not revisit andris's decision to carry
no session label.


## Open questions

1. **Does the record go out through `tracing` as JSON, or to a
   sink of its own?** The `tracing` route is less code and inherits
   `RUST_LOG` filtering; a sink is easier to point at a collector
   and does not interleave with human log lines. Phase 2 decides,
   and the survey should price both rather than assume the first.

2. **Who consumes the records, and at what fleet volume?** One
   consumer exists already: the shaped-link rig, through
   `tools/parse-andris-session.py`. So the question is not whether
   anything reads these figures but whether the rig should move to
   the record and the parser be retired, which phase 2 should
   decide rather than leave both in place. Beyond the rig, one
   record per session per ten seconds is nothing for one desktop
   and is not obviously nothing for a thousand; if nothing else
   consumes them yet, say so and ship the exit anyway, rather than
   implying a consumer exists.

3. **Should `window_wait` and `budget_wait` become metrics as well
   as record fields?** This is the ack-window alignment question
   and phase 1 has to settle it, because kerbside already exports
   its equivalent as a metric. Settling it means deciding whether
   kerbside's single stall concept needs andris's split into two
   gates, or whether andris's split is detail that belongs only in
   the record.

4. **Does the audit criterion land before or after the renames it
   will demand?** Landing it first files issues on repositories
   that have not yet agreed; landing it last leaves the contract
   unenforced for a while. The fleet usually does the former, and
   phase 4 should say which it is doing and why.

5. **Does andris ever need a correlation id supplied from outside?**
   Phase 3 proposes that kerbside records the mapping itself, which
   needs no wire change. The alternative -- andris accepting an id
   from kerbside -- concedes a protocol change and makes andris
   depend on a proxy that is optional today. Prefer the mapping
   unless phase 3 finds a case it cannot serve.


## Execution

Phases 1 and 4 land in `shakenfist/development`, phase 3 opens in
`shakenfist/kerbside` before it closes in andris, and phase 2 is
andris alone. Phase plans are written with `/next-phase` as each
phase comes up.

The ordering is deliberate and is the one thing in this plan worth
arguing about before any code is written. The naming contract comes
first, because phase 2 adds a structured record whose field names
are exactly the names the contract governs. Build the record first
and we ship names the contract then has to break, in a format we
have told operators to parse.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. The metric naming contract (development) | PLAN-telemetry-phase-01-contract.md | Not started | |
| 2. A structured session record | PLAN-telemetry-phase-02-record.md | Not started | |
| 3. The session join (kerbside, then andris) | PLAN-telemetry-phase-03-join.md | Not started | |
| 4. The metric-naming audit criterion (development) | PLAN-telemetry-phase-04-audit.md | Not started | |
| 5. Push audit | PLAN-telemetry-phase-05-push-audit.md | Not started | |

### Phase 1: The metric naming contract (development)

Lands in `shakenfist/development` as a shared block in
`templates/shared-blocks/`, so that each repository's documentation
carries the same canonical wording rather than its own paraphrase.
No check yet; that is phase 4.

The contract hosts in development and is decided by the components.
A naming rule written by the audit repository without andris,
kerbside and ryll agreeing produces a criterion nobody can satisfy,
and the fleet then carries an issue it cannot close. Plan this
phase at high effort and expect it to be mostly argument.

What it has to fix:

- Name stems for every concept more than one component measures:
  bytes on the wire, live sessions, ack-window stalling.
- Unit suffixes: `_total`, `_seconds_total`, `_bytes`.
- Label names and their permitted value sets, starting from
  andris's `channel` and `encoding`.
- That process cost uses the standard `process_*` namespace rather
  than a reinvented `andris_process_cpu_seconds_total`.
- That session identity never appears as a label in any component.
  Andris has already ruled this way, with its reasoning in
  `docs/running.md`; the contract records that rule rather than
  inventing it.
- Which figures belong in the exposition and which belong only in a
  per-session record, since that boundary is what keeps the first
  rule affordable.

Settle ack-window stalling first. Both components already measure
it and neither agrees with the other, so it is the case that
proves the contract is real rather than a style guide, and open
question 3 is its decision. Everything else in the contract follows
from how it is settled.

### Phase 2: A structured session record

Derive `Serialize` on `StatsSnapshot` and `TimingSnapshot` and emit
the snapshot as a record beside the existing human line, once per
interval and once at session end, under the names phase 1 agreed.
`serde_json` is already in `Cargo.toml` but gated behind the `qemu`
feature, so this either ungates it or adds `serde` properly;
`tracing-subscriber` is present with only `env-filter`, so JSON
formatting through `tracing` needs its `json` feature.

The human line stays the default. Operators read journals, the
summary is good prose, and `docs/running.md` documents it in
detail. This phase adds a format, it does not replace one.

Open question 1 is this phase's to answer, and the survey should
price both routes before the plan picks one.

The phase's best test of success is that
`tools/parse-andris-session.py` can be retired, or reduced to
reading the record instead of parsing prose. If the record cannot
carry everything that parser digs out of the log, the record is
incomplete and the phase is not done. Check that against the
parser's own fixtures rather than against this plan's description
of them.

The record carries andris's SPICE `session_id`, which phase 3
needs. It carries no ticket, no clipboard text and no pixels: the
exposition's documented promise that it names no secret has to go
on being true of the record, and `docs/running.md` says why that
matters at scrape resolution.

### Phase 3: The session join (kerbside, then andris)

Kerbside drives the SPICE link handshake, so it already sees
`MAIN_INIT` and can record the mapping between the SPICE
`session_id` it observed and its own database `session_id` tied to
the ticket. That is one field in kerbside, and no new channel, no
capability bit and no wire change in andris.

Andris's half is only that its record names its own session id,
which phase 2 already did. So this phase is mostly a kerbside pull
request plus the documentation that says how the two records join,
and it is the phase most likely to turn out smaller than its row
suggests.

Open question 5 is this phase's to close.

### Phase 4: The metric-naming audit criterion (development)

A criterion in `shakenfist/development`: a specification page at
`docs/audits/metric-naming.md`, a `Check` subclass in a new
`scripts/audit/checks/metrics.py`, and its registration in `CHECKS`
in `scripts/audit/registry.py`.

Source-inspecting criteria are established -- `console-logging`
does AST-level matching on Python entry points -- but that
precedent is Python-specific, and our metrics are defined in Rust
(andris, kerbside's proxy, ryll) and Python (kerbside's control
plane). So this check matches metric-name string literals against
the contract's grammar rather than parsing two languages.
`docs/consistency-audits.md` explicitly allows a check to be
narrower than its specification, and this one is.

The specification page must say plainly what the check does not
cover: it can assert that a name matches the grammar, carries a
legal unit suffix, sits under an agreed prefix and is not a
differently-spelled variant of a reserved stem, but it cannot
assert that two repositories mean the same thing by the same name.
That stays a review matter, and a page that implies otherwise is
worse than no page.

Open question 4 is this phase's to answer.

### Phase 5: Push audit

The audit covers andris's own landings. Phases 1 and 4 land in
`shakenfist/development` and phase 3 opens in
`shakenfist/kerbside`, so each of those carries its own review in
its own repository; this phase does not reach across and audit
them. It should pay particular attention to whether
`docs/running.md` still describes the session summary correctly
once a second format exists beside it, because a stale description
of the thing this plan exists to export is exactly the failure a
push audit catches.

<!-- shared-block: plan-push-audit-phase v6 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

!!! note "In this project"

    The Execution phases are the phase table each master plan
    carries, and `Merged` is its last column, after `Status`. A
    phase normally lands as its own pull request, so the cell holds
    one merge commit. A phase that lands directly on `develop`
    records every commit of the phase, and a phase that lands in
    ryll records `ryll <sha> (#pr)`. See *Two ways this runbook is
    invoked* in `PUSH-AUDIT.md` for what the push-audit phase then
    does with those commits.

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

### Planning effort

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

!!! note "In this project"

    Phases that turn on SPICE protocol semantics, concurrency, flow
    control or encoding heuristics, or that change ryll's shared
    crates, should be planned at high effort. Phases that follow an
    established pattern -- packaging, CI, a further implementation
    of an existing platform trait -- can be planned at medium
    effort.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

!!! note "In this project"

    A worked brief for this codebase: instead of "handle keyboard
    input", write "in andris's inputs channel handler, read
    `KEY_DOWN` and `KEY_UP` with the readers in ryll's
    `shakenfist-spice-protocol`, map the PC scancode to an X
    keycode, and inject it through the XTEST extension using
    `x11rb`. For how a server treats key repeat and modifier
    state, read `server/inputs-channel.cpp` in
    `/srv/src-reference/spice/spice/` -- for behaviour only; do
    not translate its code."

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

!!! note "In this project"

    The project-specific checks referred to above are:

    - [ ] `pre-commit run --all-files` passes.
    - [ ] `make lint` and `make test` pass (cargo runs in Docker,
          never on the host).
    - [ ] Andris emits no SPICE message type absent from ryll's
          `logging::message_names` tables.
    - [ ] No code was translated from x11spice or spice-server.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files`.
* `make lint` (rustfmt, and clippy with `-D warnings`) and
  `make test` pass. Cargo runs inside Docker, never on the host.
* New code follows existing patterns: platform concerns behind
  traits, wire types read and written through ryll's
  `shakenfist-spice-protocol`, and async tasks on tokio.
* There are unit tests for new logic, and the existing tests still
  pass. The structured record is round-trip tested: a snapshot
  serialised and parsed back yields the figures the human summary
  prints for the same snapshot, so the two formats cannot drift.
* This plan changes nothing andris writes to the SPICE wire, so if
  a phase finds itself adding a message type, that is a signal the
  phase has exceeded its scope rather than a step to take.
* The record names no ticket, no clipboard text and no pixels, and
  a test asserts it: `docs/running.md` promises the exposition
  names no secret, and the record has to keep that promise.
* Documentation in `docs/` has been updated to describe any new
  features or configuration options.
* `docs/running.md` describes both formats, and its existing
  reasoning about scrape resolution and about why no metric carries
  a session label is still accurate rather than merely still
  present.
* Every metric or record field name this plan introduces or renames
  matches the contract phase 1 agreed, and the contract's shared
  block is carried verbatim in this repository.
* `ARCHITECTURE.md` has been updated only if the shape of the
  system changed, and `AGENTS.md` only if a convention changed.
  Both are a summary and an index into `docs/`.
* If the change affects how andris speaks SPICE, ryll's
  `docs/spice-protocol.md` and the relevant documentation in
  `shakenfist/kerbside/docs/` have been reviewed and updated if
  needed.

### Documentation index maintenance

When creating a new master plan from this template, add a row to
the *Master plans* table in `docs/plans/index.md` with the creation
date, a link to the plan, a one-line intent summary, the initial
status, and links to each phase plan file. Keep the table in
chronological order.

When all phases of a plan are complete -- including the push-audit
phase, and every finding it raised -- update the status column in
`index.md` to *Complete*.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

...

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

...

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
