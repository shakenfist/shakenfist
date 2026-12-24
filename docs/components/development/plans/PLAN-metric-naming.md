# Metric naming: a contract, and a criterion that enforces it

## Prompt

Before responding to questions or discussion points in this
document, explore this repository thoroughly. Read the relevant
files and ground your answers in what they actually say. Do not
speculate about the repository when you could read it instead.
Flag any uncertainty explicitly rather than guessing.

There is no application code here. The artifacts are the audit
specifications in `docs/audits/`, the tooling in `scripts/` that
measures them, the templates in `templates/` that the rest of the
fleet copies, and the workflows that run all of it every week
against every Shaken Fist repository.

Consult `AGENTS.md` for the conventions and the invariants that
are not visible in the code, and `ARCHITECTURE.md` for the shape
of the system. `docs/consistency-audits.md` is the reference for
what a run does, how to add a criterion, how to bring a
repository into scope, and how to test a change before it reaches
the fleet -- read it before changing anything under `scripts/` or
`docs/audits/`. `docs/code-review-tracking.md` covers the review
tooling, and `PUSH-AUDIT.md` is the pre-push review runbook that
every plan's final phase runs.

Two things make planning here different from planning in a
repository that holds a product, and both should shape any plan
written from this template:

* **The blast radius is other people's repositories.** The weekly
  workflow files and closes GitHub issues fleet-wide. A change
  that is merely wrong does not produce a red build; it produces
  issues in ten repositories, or silently closes ones that should
  have stayed open. Always pass `--dry-run` when running
  `audit-manage-issues.py` by hand.
* **This repository is in its own audit matrix.** A standard we
  exempt ourselves from is a standard we stop noticing the cost
  of. A change to a criterion is a change we are measured against
  on the next run, so a plan should say how many repositories --
  including this one -- it newly fails.

**In this plan.** This plan is phases 1 and 4 of
[shakenfist/andris](https://github.com/shakenfist/andris)'s
`docs/plans/PLAN-telemetry.md`, both of which land here rather than
there, so they are planned as one piece of work in this repository.
Read that plan before this one; where the two disagree, this one is
later and says so explicitly.

The contract is not this repository's to decide alone. Development
hosts the vocabulary and measures conformance to it; andris and
kerbside decide what the names mean, because a rule written here
without them produces a criterion whose issue nobody can close, and
the fleet then carries it indefinitely.

Every count in Situation was taken from the three trees on 2026-12-23
and is the kind of claim that goes stale. Re-read before trusting one,
and in particular before repeating the correction Situation makes to
`PLAN-telemetry`: if a component acquires a Python exporter, the
argument against matching name literals fleet-wide weakens with it.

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

**In this repository.** Plans here keep their phases as sections
inside the master plan rather than as separate phase files, and
the Execution table's `Plan` column is dropped accordingly;
`docs/plans/index.md` says so. The shared convention above is the
fleet default, and a plan large enough to want phase files should
use them rather than argue with the block.

## Situation

Thirty metrics exist in the three repositories read (andris,
kerbside and ryll), counted from their trees on 2026-12-23. Every
one is Rust and they live in exactly two files. The other
in-scope repositories were not searched for this plan; phase 3
states the fleet-wide count from a real run.

* `andris/andris/src/server/metrics.rs` -- eighteen, all `andris_*`,
  registered through four local helpers (`counter`,
  `seconds_counter`, `gauge`, `register`) and a labelled-vector
  helper over `IntCounterVec::new(Opts::new(name, help), &[label])`.
* `kerbside/rust/kerbside-proxy/src/metrics.rs` -- twelve in
  source and eleven in a default build, all
  `kerbside_proxy_*`, registered through `IntCounter::new`,
  `IntCounterVec::new(Opts::new(...))` and a local
  `int_counter_vec(...)`, into a process-wide `Registry` held in a
  `LazyLock`.

Two things that `PLAN-telemetry` assumed are false.

**Ryll has no metrics at all.** No `ryll_*` literal, no `prometheus`
dependency, nothing in its documentation. Its instrumentation is
cadence probes, the flight recorder and the control socket's `stats`,
none of which is a Prometheus exposition. Ryll is out of scope, and
the criterion has to report that rather than fail it.

**Kerbside's Python control plane has no metrics either.** A prefix
regex over its Python finds fifteen `kerbside_*` literals and every
one is a false positive: `kerbside_admin` is a JWT claim
(`kerbside/api.py:395`), and `kerbside_ready`, `kerbside_sources` and
the rest are Ansible variables. Zero true positives.

So `PLAN-telemetry`'s phase 4 is wrong where it says the criterion
must span Rust and Python and must therefore match name literals
against a grammar. There is no Python to span, and over that tree a
prefix regex is not merely weak but actively harmful. Correcting it
makes the check stronger than the plan promised, which is the rare
direction for a correction to run in.

Three concepts are measured twice under different names, and these
are the whole of the overlap:

* Bytes on the wire: `andris_channel_bytes_total{channel}` against
  `kerbside_proxy_bytes_relayed_total`.
* Live sessions: `andris_sessions_live` against
  `kerbside_proxy_active_connections`.
* Ack-window stalling. Kerbside has five `ack_window_*` metrics,
  labelled by channel, among them `stalled_seconds_total` and
  `stalls_total`. Andris measures `window_wait` and `budget_wait`
  separately, each as a count and a millisecond total, and that split
  is deliberate: it is how a reader tells which gate paced the link.
  Andris exports neither -- they reach a log line only.

One trap is already in the tree. `kerbside/rust/kerbside-proxy/`
`src/transcode/mod.rs:337` names `kerbside_proxy_bytes_relayed_total`
inside a doc comment, so a scanner that reads comments counts it as a
definition. The existing text helpers mask the wrong thing for this
job: `scripts/audit/text/python_source.py` is parameterised
(`mask_source(content, comments=True, strings=True)`, with the
wrappers `mask_comments_and_strings` and `mask_strings`), and the
Python checks mostly match code, so they mask both. This check
matches string literals and so needs comments masked and strings
kept, and reads its exemption marker from the opposite view. There
is no Rust masker in `scripts/audit/text/` at all -- the
directory holds markdown, patterns, pre-commit, Python source,
release jobs, shared blocks and workflows.

This repository has nothing about metrics today: no criterion in
`scripts/audit/registry.py`, no page in `docs/audits/`, no helper
anywhere under `scripts/`. Grep for `metric` across `scripts/audit/`
returns nothing.

Andris has already reasoned out one rule the contract would otherwise
have to invent. `andris/docs/running.md` records that no metric is
labelled by session, because a session id is random and a desktop sees
many, so a label of one would grow the series set without bound; and
that the endpoint names no secret -- no ticket, no clipboard text, no
pixels, not even a session id. The contract records that reasoning
rather than re-deriving it.

## Mission and problem statement

Give the fleet's Prometheus metric names a written contract, and a
criterion that measures conformance to it, so that a reader holding
andris's exposition beside kerbside's can tell which numbers are the
same number. The contract is the deliverable; the criterion exists to
stop it decaying into a page nobody reads.

It covers metric names and their labels: the prefix a component's
names sit under, the unit suffix a name carries, the label names and
their value sets, which concepts are named once rather than twice, and
that process cost uses the standard `process_*` namespace. It records,
rather than re-derives, andris's rule that session identity is never a
label.

It does not cover what is measured, where the exposition is served or
who is allowed to scrape it; those are each component's to decide.
It does not cover ryll, which has no metrics. It does not cover
client-side quality of experience, which nothing measures today and
which `PLAN-telemetry` leaves to the client. Whether it covers the
field names of the per-session record that `PLAN-telemetry`'s phase 2
adds is open question 3, and the default is no.

**Blast radius.** The criterion is `not_applicable` to every audited
repository that defines no metric, which on the three trees read is all
of them but two, and phase 3 confirms for the rest. It applies to
andris and kerbside, and it fails both on
the day it lands unless the renames land first -- open question 1.
This repository defines no metric and is not failed by its own
criterion, which is the uncomfortable case the template warns about:
a standard we are not measured against is one we stop noticing the
cost of. Phase 3 says so on the specification page rather than
leaving it to be discovered.

## Open questions

1. **Does the criterion land failing, or after the renames?**
   Landing it first files issues against repositories that have not
   yet agreed to the rule; landing it last leaves the contract
   unenforced for however long the renames take. *Default: land it
   failing.* That is what the fleet does, the audit's own issues are
   how a sweep gets driven, and `consistency-fix` is the tool that
   closes them. Phase 4 then exists to be driven rather than to be
   remembered.
   *Decided (2026-12-23): the default, confirmed in the phase 1 back brief.*

2. **Is renaming a metric a breaking change we accept?** No consumer
   of either exposition has been found: no dashboard, no recording
   rule, no scrape config in any repository in the fleet. If that is
   right, this is the cheapest moment a rename will ever have.
   *Default: accept the break, state the grep that looked, and
   rename freely.* If a dashboard does exist somewhere, the contract
   needs a deprecation path and this plan is substantially bigger.
   *Decided (2026-12-23): the default, taken without being asked.*

3. **Does the contract govern the structured session record's field
   names too?** `PLAN-telemetry`'s phase 2 adds a per-session record
   whose fields are the same vocabulary in a different namespace.
   *Default: no -- the contract governs the exposition only, and
   requires the record to draw its field names from the same stems
   without being audited for it.* Decide before andris's phase 2 is
   planned, not after: a record built against no rule is a second
   vocabulary, and the point of this plan is that there is one.
   *Decided (2026-12-23): the default, confirmed in the back brief.*

4. **Is a weekly fleet criterion proportionate to thirty metrics in
   two files?** Honestly, not yet. *Default: build it anyway*, on
   two grounds: it holds as ryll and later components gain exports,
   and the audit is where the fleet's conventions are already kept,
   so a convention kept anywhere else is one with no home. Phase 3
   makes that argument on the specification page explicitly rather
   than leaving it implied, because a criterion whose
   proportionality is never argued is one that gets deleted in a
   year by somebody who cannot see why it was added.
   *Decided (2026-12-23): the default, taken without being asked.*

5. **Where is the contract canonical, and who requires the copy?**
   *Default: a shared block, `templates/shared-blocks/`*
   *`metric-naming.md`, embedded in each component's metrics
   documentation, with the `metric-naming` criterion itself
   requiring the block rather than extending `push-audit`'s or
   `plan-template`'s list.* A block is only kept fresh if some check
   requires it in a named file (`templates/shared-blocks/README.md`
   lists which check requires which block, file by file), and a
   criterion that already reads the component's metrics
   documentation is the natural place to ask. The host file has to
   be named per component: andris's is `docs/running.md`, which
   already carries the reasoning; kerbside's is not yet identified
   and phase 1 picks it. The alternative -- a page here that the
   components link to -- is less work and leaves each component's
   own operator documentation silent about the rule it is held to.
   *Decided (2026-12-23): the default, confirmed in the back brief.*

## Execution

Phases are sections of this file rather than separate phase files,
per the convention above. Phase 1 is a review point and produces
prose; phases 2 and 3 are the code; phase 4 lands in two other
repositories and is driven by the issues phase 3's first run files.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. The naming contract | Complete | `52866eb` |
| 2. A Rust comment masker | In progress | |
| 3. The `metric-naming` criterion | Not started | |
| 4. Adoption in andris and kerbside | Not started | |
| 5. Push audit | Not started | |

### 1. The naming contract

Planned at high effort. This phase is argument, and it produces
documentation rather than code. No metric is renamed here: the
renames the contract implies are counted in phase 4's list.

**What it produces.**

* `templates/shared-blocks/metric-naming.md` at v1, the normative
  rule. The mechanical constraints on a block file are asserted by
  `CanonicalSharedBlocksTest` in
  `scripts/tests/test_plan_documents.py` for every block file: a
  block whose name matches the filename, prose wrapped at 70
  columns with table rows exempt, and ` -- ` rather than an em
  dash. That the file holds exactly one block and that the
  do-not-edit notice names its own path and is followed by a blank
  line are conventions held by review for a block outside the
  `merge-process-` family. Nothing requires a
  block to have a consumer, so the block lands here and phase 3 is
  what requires it anywhere.
* A recorded decision, with its reasoning, for each of the three
  collisions, in this section.
* The host file in each component, named here and edited in phase 4:
  andris's `docs/running.md`, whose Prometheus metrics section
  already carries the table and the no-session-label reasoning, and
  kerbside's `docs/configuration.md`, whose logging and monitoring
  section lists every `kerbside_proxy_*` name in prose.
* The reserved-stem list. Phase 3's check asserts that a name is not
  a differently-spelled variant of a reserved stem, and reads this
  list to do it; left implicit here, phase 3 invents it. Phase 3
  parses the table out of the canonical block rather than
  re-spelling it, so there is one copy of the 29 stems; the parse
  uses a named constant for the table's heading and a guard that
  raises where the table is missing, as `ScopeParseError` and
  `UNMEASURED_ANCHOR` do, not a bare `split()`.

Agreeing the contract with andris and kerbside has no third party in
it -- all three repositories are ours. It means a decision recorded
here and the matching rename accepted in those repositories, which is
phase 4 rather than a consultation.

**Ack-window stalling.** The two sides do not share a vantage point,
a server, a threshold or an error direction, and the contract
declares them different measurements rather than aligning them.

Kerbside reconstructs spice-server's message window from the
`SET_ACK`, `ACK_SYNC` and `ACK` messages it relays unchanged
(`rust/kerbside-proxy/src/ackwindow.rs:1-39`). It observes one gate,
the message ceiling of a server it does not run, and what it cannot
separate is that gate's stall from its own read-side backpressure:
the relay counts a message once it has read the whole of it, where
spice-server counted it on handing it to the socket, so the figures
are a lower bound by construction. Andris is itself the server being
gated, and its two waits are its own sender's
(`andris/src/server/channel.rs:726-729` and `:777-779`). Their
predicates differ as well: spice-server blocks above `2W`, where `W`
is 20 or 40, while andris blocks at a fixed
`MAX_UNACKED_MESSAGES = 41` whatever window it asked for
(`channel.rs:43-47`), and its display channel asks for 4
(`display.rs:181`). The split between `window_wait` and
`budget_wait` is deliberate and the reason is in the source: "a
frame can be held by either gate, and one figure covering both would
not say which of them paces a link" (`stats.rs:322-326`). The byte
budget is andris's own invention, and spice-server flow-controls in
messages rather than bytes, so kerbside has no second gate to
confuse. The contract therefore reserves stems for both waits,
records that a reader must not add either to kerbside's stall
figures, and records in the same breath that a per-channel seconds
total sums across channels and can exceed the interval it covers
(`stats.rs:302-306`), which is true of kerbside's labelled seconds
once a reader adds the labels.

One thing the plan believed, from `andris/docs/running.md:1221-1226`,
is false: the waits are not means over a session. That paragraph
lists them with `capture`, `encode`, `ack lag` and `ping` as means
that do not add across sessions and would want histograms, but the
summary prints the waits as a count and a whole-millisecond total
(`stats.rs:673-676`) and uses `mean()` only for the others. So the
waits do add across sessions, and they are exportable as the same
`_total` plus `_seconds_total` pair kerbside already uses. The
consequences are the contract's: the unit is seconds, not the
milliseconds the log prints; exporting them is new code in andris
rather than a rename, because `Stats` is one session's and the waits
have no process-wide mirror the way `bytes_sent` does; and
`running.md`'s sentence is wrong and is in phase 4's list.

**Live sessions.** A semantic collision rather than a naming one,
and the measurement is misdescribed in kerbside today.
`kerbside_proxy_active_connections` is incremented once per accepted
TLS stream, before the link message is read
(`rust/kerbside-proxy/src/listen.rs:184-207` into
`session.rs:159-166`), and one stream is one channel:
`handle_connection` reads one link message and maps one channel type
(`session.rs:168-193`), and the session registry's own doc comment
says "A SPICE session is several channels, each its own
connection/task" (`session.rs:49-66`). Andris's `andris_sessions_live`
is `SessionRegistry::len()` read at scrape time
(`andris/src/server/metrics.rs:414-418`), where a session is one
client holding the desktop and its channels link to the existing
session rather than making one (`session.rs:604-614`). A
four-channel client is therefore one `andris_sessions_live` and four
of kerbside's, and not reliably four at that: a load balancer may
place other channels of the same session on another node
(`session.rs:60-64`), so one node's gauge is not a whole number of
sessions even in principle.

The help string, "Secure SPICE sessions currently being relayed", is
wrong twice: it counts channel connections rather than sessions, and
it counts them from TLS accept through teardown, including
connections that fail the handshake, are refused for missing
capabilities or have their ticket denied, none of which relays a
byte. The module's own doc comment already says the accurate thing.
The contract reserves `sessions` and `sessions_live` for sessions,
leaves a gauge of connections named for connections, and phase 4
carries a help-string fix -- but no rename, and **not** a change to
what is incremented, because the shutdown drain waits on this gauge
reaching zero (`metrics.rs:329-333`) and needs a count of
connections.

**Bytes on the wire.** `andris_channel_bytes_total{channel}` and
`kerbside_proxy_bytes_relayed_total{direction}` count the same
thing, and count it the same way: framed SPICE messages including
the 6-byte mini header, from the same protocol crate, with no TLS or
TCP framing (`andris/src/server/channel.rs:405-409`,
`kerbside/rust/kerbside-proxy/src/relay.rs:388-391`). Andris counts
every framed message it writes; kerbside counts only frames it
forwards, so a firewalled drop is bytes on no wire and is absent
from both. One stem, with `channel` and `direction` as labels a
component carries where it has the dimension: andris writes in one
direction, kerbside relays in two, and kerbside's relay already
takes its channel type (`relay.rs:110-118`) so the label is
reachable there without new plumbing. The stem is the one andris
already spells, `channel`, and kerbside's name becomes
`kerbside_proxy_channel_bytes_total`. Writing it as
`kerbside_proxy_bytes_total` instead would leave no stem at all
once `_bytes_total` is stripped. Taking
andris's spelling is also the more honest name under the
`transcode` feature, where the server-to-client bytes on a
transcoded display channel are messages the transcoder generated
rather than bytes relayed from the backend.

**What else the block settles.**

* The per-component prefix and the registry of prefixes: `andris_`
  and `kerbside_proxy_` today.
* The unit suffixes. The legal set is `_total`, `_seconds_total`,
  `_bytes`, `_bytes_total`, and no suffix on a gauge of a count.
  `_bytes_total` has to be in the set: four of the fleet's thirty
  names already end that way, and it is the Prometheus convention
  for a counter of bytes. Without it the bytes decision above would
  be unspellable.
* The stem-boundary rule, because phase 3's variant check needs one:
  a name is prefix, stem and the longest trailing match from the
  suffix set, with the stem kept whole and neither singularised nor
  reordered. The suffix carries the unit, so the stem of
  `andris_channel_bytes_total` is `channel`. Under that rule the
  thirty metrics reserve twenty-seven stems: two reserve nothing
  under a component prefix, being the ones that move to the
  standard `process_*` namespace, and one predates the rule and is
  renamed onto a stem already reserved. No stem is spelled by both
  components today, so every overlap in this section is conceptual
  rather than literal.
* The reserved-stem list, which is those twenty-seven plus the two
  andris waits, reserved though nothing defines them yet: twenty-nine
  rows. Several pairs in it are near-variants by construction and the
  contract has to say they are deliberate, or a later reader will
  tidy one away: `ack_window_stalls` against `ack_window_stalled`,
  which are a count and a duration of one thing, andris's plural
  counts against the singulars that carry their size (`draws`
  against `draw`, `streams_created` against `stream`), and the
  total-and-gauge pairs `sessions`/`sessions_live` and
  `connections`/`active_connections`.
* Label names and their value sets. A `channel` label takes the
  lowercase SPICE channel names as `ChannelType::name()` spells
  them, and each metric documents its own subset rather than the
  contract enumerating one set that is right for neither component:
  andris's five are fixed, kerbside's firewall label takes any of
  the eleven, and its ack-window label takes `display` and `cursor`.
  No label value set in either component is unbounded today, and the
  contract forbids one that is.
* That process cost uses the standard `process_*` namespace, which
  andris violates twice.
* That session identity is never a label in any component, which
  `andris/docs/running.md` has already reasoned out and the contract
  records rather than re-derives.
* That containment is not addition: `andris_draw_bytes_total` and
  `andris_stream_bytes_total` are subsets of
  `andris_channel_bytes_total`, so a reader summing them with it
  double counts.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | Write the ack-window and live-sessions reasoning of this section against the sources: `kerbside/docs/performance/ack-window.md`, `kerbside/rust/kerbside-proxy/src/metrics.rs:175-200` and `session.rs:166`, andris's `StatsSnapshot` waits in `andris/src/server/stats.rs`, and the "Three of the summary's figures are deliberately absent" paragraph in `andris/docs/running.md`. The decisions are taken; the step is to ground them or report that a source says otherwise |
| 1b | medium | sonnet | none | The reserved-stem list and the bytes decision: enumerate every stem the contract reserves, each with the component that defines it today, from the two metrics modules |
| 1c | medium | sonnet | none | Write `templates/shared-blocks/metric-naming.md`, mirroring `comment-proportion.md`'s shape, to the three mechanical constraints and two review conventions above and the decisions this section records |
| 1d | low | haiku | none | Add the block to the inventory in `templates/shared-blocks/README.md` as one no check requires yet, naming phase 3 as what will require it |

**Definition of done.** `pre-commit run --all-files` passes, which
is what runs `CanonicalSharedBlocksTest`. The block states what
phase 3 implements without phase 3 having to decide anything. Every
rename the contract implies is listed in phase 4 and counted.

**The risk.** The way this phase fails is by producing a style
guide: a page that sounds normative, implies both components mean
the same thing by the same name, and is never held to a case where
they do not. Ack-window stalling is the case, which is why it is the
first step rather than the last.

**Execution notes** (2026-12-23, AEDT).

- Back brief answered: the contract declares ack-window stalling two
  different measurements and renames neither; the criterion lands
  failing, so phase 3 runs before phase 4; the contract governs the
  exposition only, not the structured record's field names; and it is
  canonical as a shared block embedded in each component's own
  documentation. Open questions 2 and 4 were taken at their defaults
  without being asked: renaming is an accepted break, and the weekly
  criterion is worth building.
- Steps 1a and 1b ran in parallel. Neither writes to the worktree --
  each reported into its own scratch file and the management session
  wrote the prose -- so the rule that two steps sharing one tree run
  in sequence did not bind them. 1c and 1d write to the tree and ran
  after both, in sequence.
- 1a disproved one of this section's own claims and one of
  `running.md`'s. The waits are a count and a total rather than
  means, so they are exportable as counters; and this section's
  reason for kerbside's blindness was wrong, since the server it
  watches has no byte gate to be blind to.
- 1b disproved the first draft's bytes decision: `_bytes_total` was
  not in the suffix set the same paragraph relied on. The set now
  carries it.
- The twelve kerbside metrics are twelve in source and eleven in a
  default build: `kerbside_proxy_transcode_unsupported_total` is
  behind the `transcode` feature. Phase 3 has to decide whether the
  criterion reads a feature-gated definition, which it will, since it
  reads source rather than a live exposition.
- The phase leaves one thing to phase 3 that the definition of done
  reads as settled, and it is not: the contract states the rule that
  a stem must not be a differently-spelled variant of a reserved one,
  and names the two near-variants that are deliberate, but what
  counts as a variant -- case, plural, word order, or an edit
  distance -- is the check's algorithm rather than the contract's
  rule. Phase 3 chooses it. The contract states the sanctioned
  constructions (`_live`, `active_`, `s`/`ed`, plural against
  singular) as rules and says a table row records a stem rather than
  exempting it, so phase 3's job is to implement those rules and
  the `(deliberate variant of <stem>)` marker, and assert over the
  real table that every near-variant pair is one of them;
  enumerating the pairs it flags is a test fixture, not a decision.

### 2. A Rust comment masker

Planned at high effort, which the master plan already calls the only
real code risk in it. The phase is one module and its tests, and it
moves no criterion's verdict.

**What the survey found, and it changes the phase's shape.** The
scanner this section was written to create already exists, inside a
check. `scripts/audit/checks/source_size.py:344-509` holds
`CHAR_LITERAL_RE`, `RAW_STRING_RE`, `is_raw_string_start`,
`skip_raw_string`, `skip_block_comment`, `skip_string`,
`mask_string`, `mask_attribute` and `rust_attributes`, and
`rust_attributes` is a single-pass scan over arbitrary Rust that
already understands line comments, nested block comments counted by
depth, strings, raw and byte strings with any number of hashes, and
a char literal against a lifetime. It was written for
`rust-function-length-lint` (`source_size.py:580`), which reads
`#[...]` attributes. So this phase is an extraction rather than a new
scanner, and `docs/consistency-audits.md:612` settles where it goes:
parsing used by more than one family lives in `audit/text/`. Rust
parsing had one family until now, which is why it sits in a check;
`metrics` is the second.

What the existing scanner does not do, and this phase adds: it does
not preserve offsets, it masks only within an attribute, and it
rewrites a string's body to `x` characters rather than blanking it,
so a finding cannot cite the line a name sits on. It also has no
direct tests. `scripts/tests/test_source_size_checks.py` exercises it
only through `RustFunctionLengthLint`, and none of that file's
ninety-one tests names a raw string or a nested comment outside an
attribute.

Three claims this section made are wrong, and are corrected here
rather than carried:

* `python_source.py` has **two** wrappers, not three:
  `mask_comments_and_strings` (`:77`) and `mask_strings` (`:82`).
  The new module has three, and `mask_comments` is the view Python
  has no equivalent of -- which this section already said, while
  miscounting the model it cites.
* The audit does **not** run without a timeout. The `audit` job
  carries `timeout-minutes: 30`
  (`.github/workflows/consistency-audit.yml:46`), and so do
  `lint-and-test` and `audit-smoke` (`ci.yml:146`, `ci.yml:195`).
  The claim was copied from the comment at
  `scripts/audit/checks/plans.py:322-330`, which describes an older
  state. The case for a linear scanner survives it and is stronger:
  a pathological file does not fail one repository, it kills the
  matrix leg, and the cap is there precisely so a poisoned input
  cannot hold the matrix open.
* `PLAN_LINK_MAX_CHARS` (`plans.py:330`) caps a regex quantifier at
  512 characters. It is a precedent for bounding untrusted input,
  not for scanner design: a single-pass scanner has no quantifier to
  bound. Cite it for the former only.

**One bug the extraction inherits.** `CHAR_LITERAL_RE` (`:348`) does
not match `'\''`, because its escape branch is `\\[^']+` and cannot
contain the quote being escaped. In `rust_attributes` that is
harmless: an unmatched quote is stepped over as a lifetime is, and
the attribute after it is still found, confirmed both ways against
the module itself. In a masker that keeps char literals it is not
harmless, because the literal's closing quote then reads as an
opening one. The fix is an escape branch that accepts any escaped
character, and `'\''` is a fixture.

**What it produces.**

* `scripts/audit/text/rust_source.py`: the six scanning primitives
  above -- `CHAR_LITERAL_RE`, `RAW_STRING_RE`, `is_raw_string_start`,
  `skip_raw_string`, `skip_block_comment` and `skip_string` -- moved
  rather than copied, plus
  `mask_source(content, comments=True, strings=True)` and three
  wrappers -- `mask_comments_and_strings`, `mask_strings` and
  `mask_comments`. Masking blanks per character and never blanks a
  newline, as `python_source.mask_source` does
  (`python_source.py:20-75`), so an offset and a line number still
  address the original.
* `scripts/audit/checks/source_size.py` importing them from there,
  with no behaviour change. That file's criteria keep their tests,
  and those tests passing with no edit to them is the extraction's
  own regression test.
* `scripts/tests/test_rust_source.py` to `test_python_source.py`'s
  shape: inline sources in a class-level `SOURCES` tuple, `subTest`
  over them, and assertions on preserved length and newline offsets
  beside the content ones.
* No documentation change. No page enumerates `audit/text/`'s
  modules, and `docs/consistency-audits.md:601-612` names
  `mask_source()` as an example of the package's most testable code,
  which a second one does not falsify.

**Decisions.**

1. **Extract rather than duplicate.** Two scanners over one language
   would each have to decide `'"'`, a raw string containing `*/`,
   and a lifetime before a char literal, and nothing would hold them
   to the same answer. The cost is that this phase edits a shipped
   criterion's module, which is why those tests passing untouched is
   a definition-of-done item rather than an expectation.
2. **The attribute reader stays where it is.** `rust_attributes`
   returns the offset of each `#` with the attribute's masked text,
   which is not a masker's interface and is used by one family, and
   `mask_attribute` and `mask_string` are its policy: they rewrite a
   string's body to `x` characters rather than blanking it, which is
   the opposite of what an offset-preserving masker wants. All three
   stay in `source_size.py` and import the primitives.
3. **Three wrappers, each named for what it masks.** `mask_comments`
   blanks comments and keeps strings, so phase 3 reads name literals;
   `mask_strings` blanks strings and keeps comments, so it reads the
   `audit-ok: metric-naming` marker.
   Confusing the two views is phase 3's worst failure, and the names
   are the guard against it.
4. **Linearity is held by review and by fixtures that terminate, not
   by a timing assertion.** A wall-clock assertion in a unit test is
   flaky on a shared runner. The pathological fixtures -- 64 KiB of
   `r#` openers with no close, and 64 KiB of nested `/*` with no
   close -- assert that the call returns and that length is
   preserved; a quadratic scanner would not finish inside the job's
   thirty minutes, so the suite's own runtime is the real guard.
   `skip_raw_string` and `skip_block_comment` already return
   `len(text)` on an unterminated opener, which is what makes the
   first of those linear today.
5. **Char literals are kept, not masked.** A char literal is code: it
   cannot carry a metric name, and masking it would lose `'"'`, which
   is the case that makes a naive masker read the rest of a file as
   one string.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | Move the six scanning primitives from `scripts/audit/checks/source_size.py:344-399` into a new `scripts/audit/text/rust_source.py`, add the offset-preserving `mask_source` and its three wrappers, fix `CHAR_LITERAL_RE` so `'\''` matches, and import the helpers back into `source_size.py`. `scripts/tests/test_source_size_checks.py` must pass with no edit to it |
| 2b | medium | sonnet | none | Write `scripts/tests/test_rust_source.py` to `test_python_source.py`'s shape, covering every fixture this section names. The doc comment at `kerbside/rust/kerbside-proxy/src/transcode/mod.rs:337` goes in as copied text, not as a line citation that rots |
| 2c | medium | sonnet | none | Mutation-check the new module with the `mutation-check` helper: break each branch of the scanner in turn under `timeout`, confirm a named test fails, and fix the tests rather than the code. Report every survivor with why it survived |

2a and 2b both write to the worktree, so they run in sequence; 2c
reads both and runs last.

**Execution notes** (2026-12-23, AEDT).

- Back brief answered: extract, as decision 1 takes it, rather than
  writing a second scanner beside the live criterion.
- This section first said nine helpers move while decision 2 said the
  attribute reader stays, which cannot both be true. Six primitives
  move; `mask_string`, `mask_attribute` and `rust_attributes` stay
  with the criterion whose policy they are. Corrected before 2a ran,
  so no step was briefed against it.
- 2a had to change a third file, which the step did not plan:
  `scripts/tests/test_audit_snapshot.py`. Its network-reachability
  scan keyed symbol bodies by bare name across every module under
  `scripts/audit/`, so the new module's `mask_source` and its
  wrappers collided with `python_source.py`'s and the last module
  walked won. The test carried an assertion against exactly that
  collision, with its own docstring calling the bare-name table the
  weakness. The table was fixed rather than the names: a name now
  maps to every definition of it, and any one of them reaching the
  network is enough. Renaming the new wrappers was the alternative
  and was declined, because the parallel names are what tell a reader
  the two modules answer one question of two languages, and phase 3
  reads both.
- The widened `CHAR_LITERAL_RE` leaves `rust_attributes` returning
  identical results over 614 tracked `.rs` files in andris, kerbside,
  ryll and instar, checked by running both patterns over each file.
  `'\''` now matches; `&'a str` still does not.
- 2c found what it was put in the plan to find. Its first run of 36
  mutants left thirteen survivors, every one of them in a branch the
  attribute reader's ninety-one tests had never reached: the masking
  of an unterminated comment or string, and the guard that stops an
  identifier ending in `r` opening a raw string. Eight tests closed
  them, and the re-run killed all thirty-four -- thirty-one outright
  and three by timing out, which counts as killed. The management
  session re-ran the same mutants file and got the same result, with
  no mutant killed by the wrong tests.
- Two mutants are equivalent rather than uncaught, and are recorded
  as such: stepping over the newline after a line comment changes
  nothing, because a newline is never blanked and opens nothing; and
  narrowing the char literal's second branch differs only on input
  that is not Rust.
- An unterminated block comment whose last two characters are an
  inner `*/` keeps those two characters unmasked, because the closer
  is recognised by its text rather than by the depth count. Nothing
  reads it, and `*/` carries no name, so it is left as it is and
  stated here.

**Back brief gate.** One question is cheap to ask and expensive to
undo, so it is asked before 2a runs: whether to extract at all.
Decision 1 says yes, and the alternative is a second scanner in
`audit/text/` with `source_size.py` left untouched, which is a
smaller diff, a lower risk to a shipped criterion, and two scanners
to keep in agreement from then on.

**Definition of done.**

* `python3 -m unittest discover -s scripts/tests -t scripts` passes,
  and `test_source_size_checks.py` still reports ninety-one tests
  with no edit to that file.
* `mask_source` over every fixture returns a string of the same
  length, with newlines at the same offsets.
* Each of the six moved primitives is defined once in `scripts/`,
  and `rust_attributes` reaches them by import.
* `'\''`, `'"'`, `&'a str`, `b"..."`, a raw string containing `*/`,
  a hashed raw string, a nested block comment and a doc comment
  naming a metric are each a fixture with an assertion on it.
* Every mutant of the scanner's branches is killed by a named test,
  or the survivor is recorded with the reason.
* `pre-commit run --all-files` passes, the source-size ratchet
  included: `rust_source.py` stays under 1500 lines and its `#`
  comment runs under sixteen
  (`tools/source-size-ratchet.py:134-139`).
* `python3 scripts/audit-check.py --repo-path . --repo-name
  development` reports the same verdicts as it does on `main`.

**The risk.** The way this phase fails is by changing
`rust-function-length-lint` while claiming to move code. The move
touches a criterion that is live in the fleet, and its tests are
indirect: they drive it through findings rather than over the
scanner. A mutation run over the new module is how the phase learns
whether those ninety-one tests ever covered the branches it now
depends on, which is why 2c is a step rather than a nicety.

### 3. The `metric-naming` criterion

A new family, `scripts/audit/checks/metrics.py`, and all six of a
criterion's files, the sixth being its lines in `FROZEN_METADATA`,
`FROZEN_ISSUE_TITLES` and `FROZEN_CHECK_ORDER` in
`scripts/tests/test_metadata.py`. `ConsoleLogging` in
`scripts/audit/checks/packaging.py` is the model to copy, and
not only for structure: it distinguishes "no entry points declared"
from "declared, none found in this checkout" and skips with the
accurate one. The equivalent here is "no metrics module" against "a
metrics module that could not be read", and reporting the second as
the first is a clean bill of health for a file nobody opened.

Four decisions the phase plan takes:

* **How the metrics module is found.** By the index rather than by a
  declaration: `require_tracked_paths(repo.path, '*metrics.rs')`
  and `'*/metrics/mod.rs'`, filtered to a basename of `metrics.rs`
  or a path ending `metrics/mod.rs`, so `no_metrics.rs` and
  fixtures do not match. The listing raises `ToolFailure` -- and so
  reports `error` -- where git
  cannot answer, rather than reporting a pass for a repository
  nobody listed. A repository with no match and no constructor use
  anywhere is `not_applicable`, which is how ryll is skipped rather
  than failed. One with constructors and no module is a finding
  naming those files, never `not_applicable`.
* **What a name is matched in.** String literals, in the metrics
  module, at the `prometheus` constructors: `IntCounter::new`,
  `IntCounterVec::new`, `IntGauge::new`, `Counter::new` and
  `Opts::new`, plus each repository's local wrappers (andris's
  `counter`, `seconds_counter`, `gauge`; kerbside's
  `int_counter_vec`). Not by a prefix regex over the tree, for the
  reason Situation gives.
* **What a definition outside the module costs.** A constructor
  called from any other tracked `*.rs` is a finding in its own
  right, because the whole check rests on the module being the one
  place names are defined. This is the check's weakest assumption
  and the one worth measuring directly.
* **Which text view each match reads.** Names are read from the
  masked-comments view the previous phase provides; the
  `audit-ok: metric-naming` exemption marker is read from the
  comments, so the two views are both needed and must not be
  confused. The Python checks make the same distinction in the
  opposite direction.

The specification page says what the criterion cannot assert. It can
assert that a name sits under the agreed prefix, carries a legal
unit suffix, matches the grammar, is defined in the metrics module,
and is not a differently-spelled variant of a reserved stem. The
suffix check catches a suffix outside the legal set, and a missing
suffix where the constructor names the type (`IntCounter::new`,
`IntGauge::new`); an unsuffixed name reached through `Opts::new`,
which both types use, or a local wrapper is unverifiable and left to
review, alongside the two limits below. Names
matching `process_*` are exempt from the prefix, suffix and stem
checks and reserve no stem. It cannot assert that two repositories mean the
same thing by the same name, nor that a label's value set is a
bounded enumeration, which is a property of the code that sets the
label rather than of a string literal; only review can. The stem
must also be non-empty, and the check compares the table both ways:
every stem found defined must be in it, and every row marked
defined today must be found, the reverse direction scoped to the
rows naming the component under audit. The table is read with
`load_canonical_block('metric-naming')` in
`scripts/audit/text/shared_blocks.py`, the one allowlisted reader of
this repository's own templates, so no allowlist entry is needed. A
stem beginning `process_` under a component prefix is reported as a
breach of the process-namespace rule, naming the fix, rather than as an
absent stem; a suffix outside the legal set is reported as either a
mistake or an amendment to the canonical block, naming its file. The
repository-to-prefix
mapping is a constant in `scripts/audit/checks/metrics.py`, pinned
by a test against the registered prefixes. A page implying coverage it lacks is worse
than no page.

The phase states, before it lands, how many repositories it newly
fails and which, and -- per open question 4 -- argues on the page
why a weekly fleet criterion is proportionate to two files, and
that a new component's first metric fails until its prefix is
registered in the canonical block, which is intended.

Phase 3 also rewrites the paragraph in
`templates/shared-blocks/README.md` that calls `metric-naming`
required by no criterion and edited in place, into an entry in "How
the audit uses these" naming the host file per component. No test
fails when it goes stale, because this criterion requires the block
itself rather than joining `PUSH_AUDIT_BLOCKS` or
`PLAN_TEMPLATE_BLOCKS`. The variant check's tests run over the real
reserved table, enumerating every pair it flags, the `process_*`
exemption has its own case beside the doc-comment fixture, and the
masker's fixtures include a nested block comment and a raw string
containing
`*/` or `//`.

### 4. Adoption in andris and kerbside

The renames, and the shared block's copy, land in those
repositories as their own pull requests, each recorded here as
`<repo> <sha> (#pr)` and audited against that repository's default
branch as part of the pull request that lands it, per
`plan-push-audit-phase`. The driver is the consistency issue the
first scheduled run after phase 3 files in each, closed through
`consistency-fix`, rather than a sweep somebody has to remember.

Phase 1 counted what the contract costs those two repositories: three
renames and four documentation fixes, plus the block itself in each
component's host file, and the table edit and version bump below.

* andris: `andris_process_cpu_seconds_total` and
  `andris_process_resident_memory_bytes` become the standard
  `process_cpu_seconds_total` and `process_resident_memory_bytes`.
  These are the names the `prometheus` crate's `ProcessCollector`
  registers under its `process` feature, so andris hand-rolls both
  and keeps that feature off, or adopts the collector and deletes
  the pair; it never registers both. The pull request says which.
  Adopting the collector brings its other names with it, such as
  `process_start_time_seconds`, which the block exempts from its
  suffix rule.
* kerbside: `kerbside_proxy_bytes_relayed_total` becomes
  `kerbside_proxy_channel_bytes_total`, the stem andris already
  spells, gaining the `channel` label the relay can already supply
  (`relay.rs:110-118`) and keeping its `direction`. `channel` is
  then defined by both components, so the reserved table's
  `channel` row becomes `andris, kerbside_proxy` and the block
  goes to v2 in the canonical copy. That bump marks andris's
  freshly landed copy stale until it re-copies, so the block edit
  lands first and both components embed v2.
* andris: the sentence in `docs/running.md` listing the waits among
  the means. They are a count and a total, so the reason they are
  absent from the exposition is that nothing mirrors them to the
  registry, not that they would want a histogram.
* kerbside: the help string on `kerbside_proxy_active_connections`,
  which says sessions and relayed and means channel connections from
  TLS accept through teardown. The value it counts does not change.
* kerbside: the `rule` label's values in the doc comment above
  `FIREWALL_VERDICTS_TOTAL`, which lists two where `Rule` has four
  (`size_cap` and `rate_cap` arrived later), and the same metric in
  `docs/configuration.md`, which documents no label values at all.

The two waits are not in this list. Exporting them is new code in
andris, since `Stats` is per-session and they have no process-wide
mirror, and that belongs to `PLAN-telemetry` rather than here; what
this plan does is reserve their stems so that the export, when it
comes, has one spelling to use.

Andris's `docs/plans/PLAN-telemetry.md` is amended in the same work:
its phase 4 states the Rust-and-Python premise this plan disproves,
and a merged plan carrying a premise we have since measured as false
is how the next reader gets it wrong.

### 5. Push audit

`PUSH-AUDIT.md` over the accumulated diff of every phase, with
`AUDIT_RANGE` set from the `Merged` column, as the shared block
above requires. Phase 4's landings in andris and kerbside cite those
repositories' own audits rather than being re-audited here.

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

**In this repository.** The same term is written twice: once in
this plan's own phase table, and once in the row the plan carries
in `docs/plans/index.md`. The index row is the whole-plan status,
so it only reaches `Complete` once every phase has been
completed, abandoned or superseded. The `plan-index` criterion
reads that table, and this repository is inside its own audit
matrix, so a status that drifts out of the vocabulary fails our
own tooling before it fails anybody else's.

<!-- shared-block: plan-push-audit-phase v5 -->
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
- That phase audits the accumulated diff of every phase in the plan
  against the default branch, not the diff of the last phase alone.
  Auditing one phase at a time would miss what the phases did to
  each other -- the duplicated helper that only exists once phases
  three and six have both landed, the doc page that phase two made
  wrong and phase five never revisited.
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

**In this repository.** `PUSH-AUDIT.md` exists at the repository
root and is referenced from `AGENTS.md`, so the final phase runs
it rather than explaining its absence. Every diff command in it
takes its range from `AUDIT_RANGE`, written
`"${AUDIT_RANGE:-origin/main...HEAD}"` so that an unset variable
diffs `origin/main...HEAD` rather than the working tree, which on
a clean checkout is empty and passes every check over nothing.
Work that has already landed sets `AUDIT_RANGE` explicitly; the
runbook says what to set it to for each shape of landing, and
requires a `git fetch origin` first, because `origin/main` is
itself a cached ref.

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

**In this repository.** The plan index is `docs/plans/index.md`.
`review-tracking-tests` deliberately does not assert the `REVIEWS.md`
header count, so a phase that adds or removes an in-scope file needs
no regeneration commit; `prune-reviews` corrects the count on the
next push to main.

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

**In this repository.** High effort is anything that changes what
a criterion means, anything that touches the scheduler in
`audit-check.py`, and anything that reaches
`audit-manage-issues.py` -- those decide what the fleet is held
to and what lands in other people's issue trackers. Medium effort
covers adding a criterion that follows the shape of an existing
one, a documentation sweep, or a template change with a worked
example already in the tree.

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

**In this repository.** A worked brief: instead of "add a check
that plans are indexed", write "add a `PlanIndex` class to
`scripts/audit/checks/plans.py` declaring the id `plan-index`, its
`spec` and its `issue_title` as class attributes and implementing
`run(repo)`, register the instance in `CHECKS` in
`scripts/audit/registry.py` beside the other plan checks, write
`docs/audits/plan-index.md` following the structure in
`docs/audits/README.md` and linking to `compliance.md#plan-index`,
add the file to `docs/audits/README.md`, add its lines to
`FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
`FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py`, and
add tests to `scripts/tests/test_plans.py` covering pass, fail and
not-applicable." A brief that names five of the criterion's six
files is the characteristic defect here, and the frozen tables are
the one most often left out.

A check that does not apply reports
`not_applicable` with a reason rather than being omitted, because
an omitted check renders as `unknown`.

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

**In this repository.** The project-specific checks referred to
above are:

- [ ] `pre-commit run --all-files` passes. It runs actionlint,
      shellcheck, flake8, skillsaw and all five test suites, and
      `ci.yml` runs the same command on every pull request.
- [ ] `python3 scripts/audit-check.py --repo-path . --repo-name
      development` still reports what it reported before the
      change, or the plan says why the verdict moved.
- [ ] If the change touches issue filing, it was exercised with
      `--dry-run` only.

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

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* A reader holding andris's exposition beside kerbside's can tell
  from the contract which numbers are the same number, and where two
  names cover concepts that are not the same the contract says so
  rather than leaving the reader to assume.
* Each of the three collisions -- bytes on the wire, live sessions,
  ack-window stalling -- has a decision recorded in this plan, with
  its reasoning.
* The contract is embedded in each component's metrics
  documentation as a shared block, and its freshness is audited
  rather than trusted.
* The criterion reports `not_applicable`, not `fail`, for ryll and
  for every other audited repository that defines no metric, and no
  run has filed an issue against one.
* No name is matched by a prefix regex over a tree that defines no
  metrics: the fifteen `kerbside_*` false positives in kerbside's
  Python are not reported, and a test asserts it.
* A metric named in a doc comment is not counted as a definition,
  asserted with the shape at
  `kerbside/rust/kerbside-proxy/src/transcode/mod.rs:337` as a
  fixture rather than with a synthetic one.
* The criterion reports `error`, not a pass, where git cannot list
  the index, and distinguishes a repository with no metrics module
  from one whose metrics module could not be read.
* Andris's `PLAN-telemetry.md` no longer states the Rust-and-Python
  premise that this plan measured as false.
* `pre-commit run --all-files` passes.
* `scripts/audit-check.py` run against this repository reports no
  new failures, or the plan states which verdicts moved and why.
* Any new or changed criterion has all six of its files in step,
  in the order *Adding a criterion* in
  `docs/consistency-audits.md` lists them -- that page is the one
  list, and this is a restatement of it: the `Check` subclass in
  `scripts/audit/checks/<family>.py`, its registration in `CHECKS`
  in `scripts/audit/registry.py`, its tests in
  `scripts/tests/test_<family>.py`, the specification
  `docs/audits/<check-id>.md`, its row in
  `docs/audits/README.md`, and its frozen lines in
  `FROZEN_METADATA`, `FROZEN_ISSUE_TITLES` and
  `FROZEN_CHECK_ORDER` in `scripts/tests/test_metadata.py` --
  plus a `FROZEN_COLUMN_NAMES` line where a spec page carries
  more than one check. `AUDIT_METADATA`, `ISSUE_TITLES` and
  `COLUMN_NAMES` are derived from the registry rather than tables
  anybody edits;
  the issue title is the fleet-wide idempotency key, so renaming
  one orphans every open issue for that check across the fleet.
* No `consistency-audit` marker block has been added to a
  criterion specification by hand, and the compliance tables in
  `docs/audits/compliance.md` have not been hand-edited.
* Any entry added to `REPO_OVERRIDES` carries a stated reason.
* Anything under `templates/` is judged as the code it will
  become in ten other repositories: placeholders consistent, no
  reference to paths that only exist here, and the README beside
  it saying what to substitute.
* Python is wrapped at 120 characters, single quotes for strings
  and double quotes for docstrings, and no script has grown a
  dependency outside the standard library.
* Documentation in `docs/` describes any user-visible change.
  `AGENTS.md` changes only if a convention changed;
  `ARCHITECTURE.md` only if the shape of the system changed;
  `README.md` only if the pitch, the install story or the
  documentation links changed.

### Documentation index maintenance

When creating a new master plan from this template, add one row to
the table in `docs/plans/index.md`: the date the plan was written,
a link to it, a one-line intent, and its status from the
vocabulary above. Rows run oldest first. One row per master plan,
never one per phase -- the phases are tracked in the plan's own
Execution table, and duplicating them in the index is how the two
drift apart.

There is no phase-arithmetic column and no `order.yml` here; both
belong to repositories whose documentation is published through a
generated navigation. The `plan-index` criterion checks the
columns this index actually has.

The index row carries the whole-plan status, so it only reaches
`Complete` once every phase has been completed, abandoned or
superseded. Update it as the plan progresses, not only at the end.

Once a plan has been finished for 90 days it is retired as
`docs/plan-retirement.md` describes: its reasoning is moved into
docs/ and its *Future work* is filed as issues. Write both so they
survive being read by someone who was not here.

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

**In this repository.** Future work, as of writing. Each of these was
declined in a review round of phase 1 and recorded only in a commit
message, which is not a place anybody reads:

- Split the reserved-stem registry out of the canonical block into a
  file the check parses. Declined three times in phase 1's review as
  a design change best taken with phase 3, which writes the parser.
  Phase 3 either makes the split or records that the table stays in
  the block, and does not leave it unstated a fourth time.
- Pin the reserved table's grammar with a test: its column count and
  the shape of a cell. Declined for the same reason, and the test
  belongs beside phase 3's parser.
- A guard that fails when `templates/shared-blocks/README.md` stops
  describing a block accurately. Nothing fails today when that
  paragraph goes stale, which phase 3's own text admits of the
  paragraph it rewrites.
- Reshape the reserved table's "Defined by" column, and take the
  table cross-check further than the one sentence phase 3 carries.
- Move phase 1's drafting history out of this plan's normative prose,
  so that a reader of the contract is not reading a diary.
- Four tests in `scripts/tests/test_audit_update_docs.py` pass when
  the suite is run from the repository root, as the pre-commit hook
  runs it, and fail when it is run from `scripts/`. They read
  repository files by a path relative to the working directory. The
  failure looks like a regression to whoever runs the suite the other
  way, which is how it cost a review round here.

**Bugs found, not yet fixed.** `CHAR_LITERAL_RE`
(`scripts/audit/checks/source_size.py:348`) does not match `'\''`,
because its escape branch cannot contain the quote being escaped.
`rust-function-length-lint` has never been wrong because of it -- an
unmatched quote is stepped over as a lifetime is -- so this is phase
2's to fix as it extracts the scanner, not a bug to fix first.
