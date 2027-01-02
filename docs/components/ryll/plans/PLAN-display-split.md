# Splitting the display.rs files

## Prompt

Before responding to questions or discussion points in this
document, explore the ryll codebase thoroughly. Read relevant
source files, understand existing patterns (SPICE protocol
handling, channel architecture, async task model, image
decompression, egui rendering), and ground your answers in
what the code actually does today. Do not speculate about
the codebase when you could read it instead. Where a question
touches on external concepts (SPICE protocol, QEMU, QXL,
TLS/RSA, LZ/GLZ compression), research as needed to give a
confident answer. Flag any uncertainty explicitly rather than
guessing.

Consult `ARCHITECTURE.md` for the system architecture
overview, channel types, data flow, and code organisation.
Consult `docs/development.md` for build commands, and
`AGENTS.md` for project conventions and a table of protocol
reference sources. Key references
include `shakenfist/kerbside` (Python SPICE proxy with
protocol docs and a reference client),
`/srv/src-reference/spice/spice-protocol/` (canonical SPICE
definitions), `/srv/src-reference/spice/spice-gtk/`
(reference C client), and `/srv/src-reference/qemu/qemu/`
(server-side SPICE in `ui/spice-*`).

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

Two files called `display.rs` are too long for a human to review in
one sitting. Measured on `develop` at `1de3acd5`:

| File | Total | Code | Tests |
|---|---:|---:|---:|
| `shakenfist-spice-renderer/src/channels/display.rs` | 6,787 | 3,694 | 3,093 |
| `shakenfist-spice-protocol/src/messages/display.rs` | 3,153 | 1,692 | 1,461 |

Both have entries in `tools/source-size-baseline`. The ratchet stops
them growing by more than 5% and never asks for them to be split.
[#629](https://github.com/shakenfist/ryll/issues/629) asks for the
renderer half; the protocol file has no issue of its own.

The two are long for different reasons. The protocol file is many
small, independent wire types in one place, so it only needs moving
apart. The renderer file also holds two functions which stay hard to
review wherever they live:

* `handle_message`, about 900 lines. The draw opcodes already
  delegate to `handle_draw_*` methods. The stream opcodes do not, and
  their arms are about 580 of those lines, `STREAM_DATA` alone being
  nearly 290.
* `decode_image_and_emit`, about 640 lines: a match over the image
  types, then the cache insert, the crop and the clipped emit.

Both carry `#[expect(clippy::too_many_lines)]` with a reason.
`handle_message`'s is that splitting it "would scatter the one list of
which opcodes this channel answers". Turning the stream arms into
one-line calls keeps that list, as the draw arms already show.
`decode_image_and_emit`'s is that separating the dispatch from the
tail means passing half-built state out and back. Phase 5 therefore
extracts self-contained pieces and does not cut it in half.

A review mark covers a whole file, so today any change to the display
channel discards the mark for all 6,787 lines. Neither file is marked
in `REVIEWS.md` now, so the split costs no existing review of them.

`PLAN-app-split` and `PLAN-bugreport-split` are the precedents.

## Mission and problem statement

1. **Pure moves first, restructuring second.** Phases 1 to 3 change
   only `use`, `mod`, visibility, module docs and the paths of doc
   links, plus the rehousing of three misplaced tests, two of which
   repeat tests that already exist and are deleted. Phase 1 also
   turns on doc-link checking for the protocol crate. Phases 4 and 5 change function
   boundaries. A reviewer should always know which kind they hold.
2. **Keep each `display.rs` as the parent module**, with children in
   `display/`. A child sees its ancestors' private items, so
   `DisplayChannel`'s fields stay private, and
   `channels/display/tests/stream_compositing.rs` stays where it is.
   Moved methods need `pub(super)`, as do the fields of `StreamState`.
3. **No caller changes.** `messages/mod.rs` re-exports `display::*`,
   so `messages/display.rs` re-exports its children and every
   `messages::X` path survives. In the renderer,
   `channels::display::supported_h264_offer` (used by `session.rs`)
   and `DisplayChannel` keep their paths.
4. **No behaviour changes**, with one exception, made in its own
   commit: see *Bugs fixed during this work*.

No resulting file should exceed about 850 lines, and both entries
should leave `tools/source-size-baseline` with none arriving.

### Target layout

Line counts are estimates for review, not a specification. The
protocol table was measured against #995 by phase 1's survey; the
renderer table is from before it.

`shakenfist-spice-protocol/src/messages/display/`, with each type's
tests moving beside it:

| File | Contents | Code | Tests |
|---|---|---:|---:|
| `geometry.rs` | `Rect`, `Clip`, `DrawBase`, `SpicePoint`, `SpiceQMask` | 190 | 125 |
| `draw_ops.rs` | `SpiceBrush`, `SpiceFill`, `SpiceBlackness` and its aliases, `SpiceOpaque`, `SpiceTransparent`, `SpiceAlphaBlend` | 315 | 325 |
| `image.rs` | `ImageDescriptor`, `Bitmap*`, `BinaryData`, `JpegAlphaHeader` (from #995), `ImagePayload`, `SpiceImage` | 345 | 265 |
| `draw_copy.rs` | `SpiceCopy`, `QMask`, `DrawCopy`, `DrawCopyBuilder`, the pointer helpers | 335 | 405 |
| `surface.rs` | `SurfaceCreate`, `SurfaceDestroy`, `DisplayHead`, `DisplayMonitorsConfig` | 140 | 80 |
| `stream.rs` | `StreamCreate` to `StreamActivateReport` | 275 | 155 |
| `client.rs` | `DisplayInit`, `StreamReport`, `PreferredCompression`, `PreferredVideoCodecType` | 125 | 70 |

`write_sized_bytes` is used by both `image.rs` and `stream.rs`, so it
stays in the parent, as do the test helpers more than one child needs.

`shakenfist-spice-renderer/src/channels/`:

| File | Contents | Code |
|---|---|---:|
| `display.rs` | `DisplayChannel`, `new`, the run loop, the opcode dispatch, `HarnessDispatch` | 770 |
| `display/draw_decode.rs` | the pure `decode_draw_*` / `decode_copy_bits` functions and their outcome types | 310 |
| `display/draw_ops.rs` | `handle_draw_*`, `handle_copy_bits`, resolving an image offset | 455 |
| `display/images.rs` | `decode_image_and_emit`, `build_image_event`, GLZ inflation | 825 |
| `display/streams.rs` | `StreamState`, create, data, clip, destroy, retirement | 690 |
| `display/stream_report.rs` | report thresholds, clamping, `STREAM_ACTIVATE_REPORT`, `send_stream_report` | 300 |
| `display/telemetry.rs` | `record_decode`, snapshot publishing, duration statistics | 250 |
| `display/send.rs` | link-up messages, H.264 offer, ACK, raw send | 150 |

The renderer's tests go to `display/tests/`, along similar lines:
`support.rs` (channel fixture and payload builders), `draw_decode.rs`,
`draw_ops.rs`, `images.rs`, `image_cache.rs`, `glz.rs`, `streams.rs`,
`stream_report.rs`, `telemetry.rs`, `dispatch.rs` and `link_up.rs`,
beside the existing `stream_compositing.rs`. The image tests are about
1,480 lines, so they need three files.

## Open questions

1. **Answered by the operator (2026-12-31): the split waits for
   [#995](https://github.com/shakenfist/ryll/pull/995).** It is an
   external contribution which edits both files and already conflicts
   with `develop`. Moving the code first would make its author redo
   the work across files that no longer exist. The wait is recorded
   with `plan-blockers`. As it stands #995 adds a net 252 lines to the
   renderer file, which takes it to 7,043, past the size
   ratchet's ceiling of 6,865. It will need its baseline entry raised,
   and this plan is the reason to give for that.
2. **Answered by the operator (2026-12-31): the long functions are
   split too**, not only moved.
3. **Does `images.rs` need a further split?** It is the file closest
   to the target. #995 adds a `jpeg_alpha.rs` beside `display.rs` and
   more code to this path. Phase 5 re-measures and either moves the
   pixmap decode to its own file or says why not.

## Execution

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Protocol messages | [PLAN-display-split-phase-01-protocol.md](/components/ryll/plans/PLAN-display-split-phase-01-protocol/) | Complete | 2a92bd29 (#1011) |
| 2. Renderer tests out | [PLAN-display-split-phase-02-tests.md](/components/ryll/plans/PLAN-display-split-phase-02-tests/) | Not started | |
| 3. Renderer modules | PLAN-display-split-phase-03-modules.md | Not started | |
| 4. Stream handlers | PLAN-display-split-phase-04-streams.md | Not started | |
| 5. Long functions | PLAN-display-split-phase-05-long-functions.md | Not started | |
| 6. Push audit | This file, below | Not started | |

Each phase is one pull request. Phase plans are written at the start
of each phase (see the `next-phase` skill). Line numbers and sizes in
this file predate #995, so phase 1 re-measures before moving anything.

### Phase 1: Protocol messages

Pure move, one commit per new file. It is independent of the renderer
phases and the easiest to check, so it settles the conventions first.
Plan at medium effort.

### Phase 2: Renderer tests out

Pure move of `mod tests` into `display/tests/`, which takes about
3,300 lines out of the file before any production code moves. The
fixture and payload builders go to `support.rs` first, because the
groups share them. `cfg(feature)` gates on tests move with them.

The three `jpeg_decoder_rs_*` tests exercise
`shakenfist_spice_compression::JpegDecoderRsDecoder` and nothing in
this crate. `shakenfist-spice-compression/src/jpeg.rs` already covers
two of them, so those are deleted and the truncated-input one moves
there, in a commit of its own. Plan at medium effort.

### Phase 3: Renderer modules

Pure move of everything that is already a function or method:
`draw_decode.rs`, `draw_ops.rs`, `images.rs`, `telemetry.rs`,
`send.rs`, `stream_report.rs`, and `StreamState` with its helpers to
`streams.rs`. `handle_message` is untouched. Update the pointers to
the old path in `snapshots.rs`, `traffic.rs`, `ARCHITECTURE.md` and
`docs/reading-guide.md`. Plan at medium effort.

Phase 2's test files share names with several of these modules. In a
test, `images` then means `tests::images`, and a function that leaves
`display.rs` is no longer found by `use super::*`, so the tests need
explicit imports of what they call.

### Phase 4: Stream handlers

Turn the `STREAM_*` arms of `handle_message` into methods, one commit
per opcode, leaving one-line arms. This is a move plus a dedent, not a
pure move. Nothing follows the match in `handle_message` but `Ok(())`,
so an early `return Ok(())` inside an arm means the same in a method;
re-check that before starting. The `#[expect]` reason is rewritten, or
goes if the function drops below the lint threshold.
Plan at high effort.

### Phase 5: Long functions

* `decode_image_and_emit`: extract the pixmap decode (about 130 lines,
  needing only the descriptor and the bytes) and the crop as free
  functions with their own tests, and the clipped emit as a method.
  The dispatch, timing bracket and history record stay together.
* `STREAM_DATA`: extract the report bookkeeping, the per-codec
  counters, and the painting of a decoded frame. The report must still
  be evaluated before the decode, for the reason its comment gives,
  and the borrow of `self.streams` must not be held across a send.
* Fix the uncounted pixmap refusals, in a commit of its own.

`tests/handler_allocation.rs` pins allocation on these paths and must
pass unchanged. Plan at high effort.

### Phase 6: Push audit

Run `PUSH-AUDIT.md` over the recorded merges, taken together. Beyond
the runbook, confirm that no test was lost by comparing the sorted
test names before phase 1 and after phase 5. Phase 2 deletes two
duplicates on purpose: `jpeg_decoder_rs_valid_jpeg_returns_rgba` and
`jpeg_decoder_rs_empty_input_returns_none`.

### Reviewing a move

`git diff --color-moved=dimmed-zebra
--color-moved-ws=allow-indentation-change` dims moved lines, leaving
only the edits. Move commits stay pure, so `git blame -C -C` follows
the lines and no `.git-blame-ignore-revs` is needed.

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

In this repository the Execution phases are the *Phase order*
table each master plan carries, and `Merged` is its last column,
after `Status` — last because a row that omits it must still
reach `Status`. Every phase here lands as its own pull request,
so the cell holds one merge commit; the block's other shapes are
for repositories where a phase lands directly. See *Two ways this
runbook is invoked* in `PUSH-AUDIT.md` for what the push-audit
phase then does with those commits.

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

    Phases involving deep protocol research, algorithm
    understanding, or architectural decisions should be planned
    at high effort. Phases that are mechanical or follow
    well-established patterns can be planned at medium effort.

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

    A worked brief for this codebase: instead of "add tests for
    the QUIC decoder", write "add tests for `quic_decode()` in
    `shakenfist-spice-compression/src/quic.rs`. Test vectors: a
    2x2 RGBA image encoded with the reference C encoder at
    `/srv/src-reference/spice/spice-common/...`. The function
    takes `(data, width, height)` and returns
    `Option<Vec<u8>>` of RGBA pixels."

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

    - [ ] The code builds (`pre-commit run --all-files` or
          equivalent).
    - [ ] Tests pass (`cargo test --workspace` or equivalent).

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files` (rustfmt,
  clippy with `-D warnings`, shellcheck).
* New code follows existing patterns: channel handler
  structure, message parsing via `byteorder`, async tasks
  via tokio, event communication via mpsc channels.
* There are unit tests for new logic, and the existing tests
  still pass (`make test`), with none lost in a move beyond the two
  duplicates phase 2 names.
* No file produced by the split exceeds about 850 lines, or the
  phase that produced it says why.
* Both `display.rs` entries have gone from
  `tools/source-size-baseline`, and none has replaced them.
* No public path in either crate has changed.
* Lines are wrapped at 120 characters, single quotes for
  Rust strings where applicable.
* Documentation in `docs/` has been updated to describe any
  new features or configuration options — including
  `docs/spice-protocol.md` if the change adds or modifies
  channels, message types, or compression algorithms.
* `ARCHITECTURE.md` has been updated only if the shape of
  the system changed, and `AGENTS.md` only if a convention
  changed. Both are a summary and an index into `docs/`.
* If the changes affect SPICE protocol behaviour, the
  relevant documentation in `shakenfist/kerbside/docs/` has
  also been reviewed and updated if needed.

### Documentation index maintenance

When creating a new master plan from this template, update
the following files in `docs/plans/`:

* **`index.md`** — add a row to the *Master plans* table
  with the creation date, a link to the plan, a one-line
  intent summary, the initial status, and links to each
  phase plan file. Keep the table in chronological order.
* **`order.yml`** — add an entry for the new master plan
  so it appears in the documentation navigation bar. Phase
  files should *not* be added to `order.yml`.

When all phases of a plan are complete — including the
push-audit phase, and every finding it raised — update the
status column in `index.md` to *Complete*.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

* `main_channel.rs` (4,072 lines), `inputs.rs` (3,318) and
  `webdav.rs` (2,903) are the next largest channel handlers.
* [#933](https://github.com/shakenfist/ryll/issues/933) lists
  refactors touching the same files, notably the
  `harness_handle_message` copy in each channel and a shared macro
  for refuse-count-warn guards. They are not part of this plan.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

* **To fix in phase 5: some refused pixmaps are not counted.** In
  `decode_image_and_emit`, a pixmap refused for its format, for its
  dimensions or because stride x height overflows returns before
  `record_decode`. It warns once, but never reaches
  `decode_total_count`, `decode_failed_count` or the recent-decode
  history, unlike a pixmap refused for short data or a short stride.
* #629 is closed by phase 5's pull request.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
