# PR #5321 follow-up, phase 2: push audit

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly. Read relevant source files,
understand existing patterns (object lifecycle, state machines, MariaDB
storage via the three-layer direct/gRPC/public pattern, Pydantic schemas,
daemon architecture, operation queue system, event logging), and ground
your answers in what the code actually does today. Do not speculate about
the codebase when you could read it instead. Flag any uncertainty
explicitly rather than guessing.

This phase audits prose about code rather than code, so the asymmetry
matters: every finding is of the form "the page says X, the code does Y".
The pages in range are `docs/developer_guide/state_machine.md`,
`docs/developer_guide/coding_rules.md` and
`docs/developer_guide/api_reference/authentication.md`. The code they
describe is `AuthNamespaceEndpoint.delete()` in
`shakenfist/external_api/auth.py`, `Namespace.hard_delete()` in
`shakenfist/namespace.py`, `Network.is_dead()` and
`Network.delete_on_network_node()` in `shakenfist/network/network.py`,
`_delete_instances_on_deleted_node()` in
`shakenfist/daemons/cluster/main.py`, the network maintain pass in
`shakenfist/daemons/network/maintain.py`, and `NODE_IS_NETWORK_NODE` in
`shakenfist/config.py`.

## Planning effort

Medium. This phase follows a pattern already established in this
repository -- `PLAN-zombie-repair-live-credentials-phase-02-push-audit.md`
is the closest analogue, and thirteen other push-audit phase plans exist
-- and the range is 52 added lines of prose with no code in it. The
judgement this plan does carry is about which of `PUSH-AUDIT.md`'s lenses
have any surface at all, which is decision 3 below and the one part of
this plan worth arguing with.

## Why this phase exists

`PUSH-AUDIT.md` run over phase 1's merge range, which is the last thing
this plan owes. Phase 1 corrected prose which had been contradicting
itself for five weeks; an audit of that correction is the step which asks
whether the replacement is true, by a reader who did not write it.

That is a better fit here than it sounds for a documentation phase. The
defect this whole plan cleans up after was a true statement in one
section and a false one in another, in a single file, and the thing that
let it survive was that nobody re-read the page against the code. This
phase is that re-read.

## Scope

In:

- `PUSH-AUDIT.md` over `7cb1e31fff^1..7cb1e31fff`, one pass, every wave
  and lens given a verdict or a recorded reason for having none.
- Verifying each claim phase 1 added against the code it describes.
- The close-out of phase 1 the planning commit carries: its `Merged`
  cell, and the two stale statements in the master plan corrected at
  source.
- A disposition for every finding, written into this file.

Out:

- Fixing what the audit finds. Findings land as their own pull request
  (decision 8), so this phase's pull request carries the close-out, this
  plan and the audit record, and no fix.
- [#5324](https://github.com/shakenfist/shakenfist/issues/5324). It is a
  CI-configuration defect found beside this work, not part of the range,
  and the master plan's Future work already says why it is not a phase.
- Any further prose about namespace deletion beyond checking what phase 1
  wrote. If the audit wants new prose, that is a finding, not this
  phase's edit.

## What the survey found

Nine findings, each verified against the tree. Findings 1, 2 and 3 are
corrected at source in the planning commit, so a later step does not
redo them.

1. **The `Merged` cell is blank, which makes the plan unauditable as it
   stands.** `docs/plans/PLAN-pr5321-followup.md:223` reads `—` while its
   `Status` reads `Complete`. `PUSH-AUDIT.md:47-50` is explicit that this
   is a stop condition: "If a plan's `Merged` column is missing or a cell
   is blank, stop and say so -- that is an unauditable plan, and
   reporting a clean run against an empty diff is the failure this range
   rule exists to prevent." Phase 1 could not have filled it; the merge
   commit postdates its own pull request. **Fixed in the planning
   commit**, per decision 1.

2. **The section's own description of the range is wrong.** The master
   plan says the audit runs "over the accumulated diff of phase 1 against
   `develop`". It does not and must not: `PUSH-AUDIT.md:31-35` says that
   by the time a push-audit phase runs, "the plan's phases have merged,
   `develop...HEAD` is empty, and every command here would come back
   clean while reading nothing". The range is the merge's first-parent
   range, `7cb1e31fff^1..7cb1e31fff` (`PUSH-AUDIT.md:36-38`).
   **Corrected at source.**

3. **The Execution preamble is stale.** `PLAN-pr5321-followup.md:217`
   says the work is "one documentation commit plus the audit". It landed
   as three documentation commits (`b985cb2ada`, `c09aa27fd5`,
   `4ef86f0552`) plus the plan and the close-out. **Corrected at
   source.**

4. **"Documentation-only" is true of the diff as landed.**
   `git diff 7cb1e31fff^1 7cb1e31fff --numstat` gives 353 added and 20
   removed lines, and `git diff --name-only ... -- '*.py'` returns
   nothing. The substance is 52 added and 20 removed lines across the
   three guide pages; the remaining 301 lines are the plan file, its
   index row and its `order.yml` entry.

5. **Only the documentation lens has real surface.** Wave 1's five style
   greps (`PUSH-AUDIT.md:93-99`) are every one of them scoped
   `-- '*.py'`, so they run over zero files and return clean over
   nothing, which is not the same result as clean. 2a code quality
   (`:207`), 2b test review (`:425`) and 2d security (`:678`) are each
   written against code this range does not contain. 2c
   (`:500-676`) is the audit.

6. **Wave 1's `tox` does not render the documentation.** `tox.ini:2` is
   `envlist = py3,flake8,cover`, and `docs` is a separate env at
   `tox.ini:66-71` which bare `tox` therefore never runs. So wave 1 as
   written runs the Python matrix and never builds the pages this range
   changes -- for a documentation-only range, the one mechanical check
   which exercises the change is absent from the wave that is supposed to
   be mechanical. Addressed for this range by decision 4, and recorded as
   future work against `PUSH-AUDIT.md` itself.

7. **The mermaid trigger fires, though no diagram changed.**
   `PUSH-AUDIT.md:64-65` triggers `tools/mermaid-lint.sh` "if the diff
   touches markdown", which this diff does. `state_machine.md` carries
   fences at lines 378-383, 440-458 and 470-484 and the changed hunks
   fall outside all three, so no diagram's content moved. Decision 5
   runs it anyway.

8. **Precedent says a push-audit phase does not record its own merge.**
   `PLAN-oidc-authentication.md:1449` states the reasoning: "A push audit
   cannot record its own merge, so this cell was filled by the follow-up
   pull request which fixed what it found -- that follow-up is not a
   phase and has no row of its own."
   `PLAN-scheduler-reservations.md:369` leaves `—` outright. Decision 9
   follows the latter unless there are findings to fix.

9. **The Future-work item this phase does not own was verified anyway,
   and its evidence is cleaner than the master plan records.** The
   `Sanity checks` job is gated
   `needs.check_paths.outputs.code_changed != 'false' || needs.check_paths.outputs.plans_changed == 'true'`
   (`.github/workflows/functional-tests.yml:315-317`). PR #5321 touched
   only `docs/developer_guide/state_machine.md` and its `Sanity checks`
   is `SKIPPED`; #5328 touched `docs/plans/` and so ran it. The gap
   [#5324](https://github.com/shakenfist/shakenfist/issues/5324) records
   is therefore narrower than "a docs-only pull request skips
   `sanity_checks`" -- it is a docs-only pull request which touches no
   plan file. Not corrected in the master plan, because the plan's
   sentence is true of #5321, which is the pull request it is describing;
   recorded here so the audit does not re-derive it.

## Decisions

1. **The planning commit fills phase 1's `Merged` cell**, with
   `7cb1e31fff`, rather than the audit stopping on finding 1. This is
   what `PLAN-zombie-repair-live-credentials-phase-02-push-audit.md`'s
   step 2a does, and the reasoning it gives -- the `Merged` cell is what
   makes the range auditable at all -- applies unchanged. The cell cannot
   be self-recorded by the phase it describes, so the next phase's
   planning commit is the first moment it is knowable.

2. **One range, one pass: `7cb1e31fff^1..7cb1e31fff`.** Exactly one merge
   is recorded, so there is nothing to pool and no union to avoid.

3. **A lens with no surface gets a recorded verdict, not a sub-agent.**
   2a, 2b and 2d are not spawned. This is the decision most likely to be
   argued with, so the reasoning is worth stating: the master plan
   promises each lens "a verdict or a sentence saying why it does not
   [apply], rather than being skipped silently", and that promise is
   about the *record*, not about the spend. Spawning an opus agent to
   read a 52-line prose diff for SQL injection and missed abstractions
   buys a report which can only say "no code in range", at the cost of
   three agents and the risk that one of them invents a finding to
   justify itself. The honest form of that result is a verdict with its
   evidence, written by the management step, which is step 2e.

   What would change my mind: if the audit of the prose (2c) turns up a
   claim about authorisation or about what a refusal leaks, 2d acquires
   a real question and should then be spawned on that question alone.
   Step 2e is told to check for exactly that before writing the verdicts.

4. **Wave 1 gains `tox -edocs` for this range**, on finding 6. Running
   the Python matrix and not the docs build over a documentation-only
   range would be the audit performing its own version of the defect
   this plan exists to clean up: running the check that was convenient
   rather than the one that reads what changed. Note that the docs env
   is `envdir = {toxworkdir}/shared` (`tox.ini:69`), so its mkdocs lives
   at `.tox/shared/bin/mkdocs` and not under `.tox/py3`.

5. **`tools/mermaid-lint.sh` runs, despite no diagram changing**, on
   finding 7. The trigger in `PUSH-AUDIT.md` is literal and the check
   takes seconds; deciding it is unnecessary requires exactly the
   judgement ("the fences did not really change") that a mechanical wave
   exists to avoid. Its exit status is read directly and not through a
   pipe, as `PUSH-AUDIT.md:78-81` warns.

6. **The documentation lens is the audit, and the claim flagged to
   #5328's reviewers gets its own step.** Phase 1 wrote one sentence
   which is an inference from absence rather than a restatement of code:
   that nothing elects a replacement network node, so an enqueued
   network delete is drained by nobody and the namespace goes on refusing
   its own delete. #5328's pull request body flagged it as the claim most
   worth a reviewer's attention. It gets step 2d of its own, read by an
   agent which is not also grading seven other questions, because a
   claim about what does *not* exist is only ever as good as the search
   behind it.

7. **The plan file is context, not a target.** The 299 lines of
   `PLAN-pr5321-followup.md` in range are the instrument being executed.
   Auditing them as prose would grade this plan's own writing, which the
   phase 2 pull request's review does anyway.

8. **Findings land as their own pull request.** This phase's pull request
   carries the close-out, this plan and the audit record; no fix. The
   master plan already says the plan is not complete until each finding
   is resolved or declined in writing.

9. **Phase 2 records no `Merged` cell of its own**, on finding 8, unless
   a fixes pull request follows -- in which case that pull request fills
   it, as #5018 did for zombie repair.

## Step plan

Step 2b runs alone and first: it invokes `pre-commit`, whose stash is
repository-wide, and a concurrent agent in the same worktree can
silently revert it. Steps 2c and 2d are read-only and independent of
each other, so they can be spawned in parallel once 2b is done.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | opus | none | **Done in the planning commit.** Write this plan. Close out phase 1 first, in its own commit: in `docs/plans/PLAN-pr5321-followup.md` set the phase 1 `Merged` cell (line 223) to `7cb1e31fff (#5328)`, correct survey findings 2 and 3 at source (the Execution preamble at line 217, and the Phase 2 section's "accumulated diff of phase 1 against `develop`"), and extend the `docs/plans/index.md` row 131 to describe phase 2 and link this file. Leave the row `In progress` / `1 of 2`: phase 2 is planned, not run. Do not touch `docs/plans/order.yml`, which registers master plans only. Run `tools/check-plan-status.py` and `pre-commit run --all-files`. Commit subjects: "Close out phase 1 of the PR #5321 follow-up." and "Plan the PR #5321 follow-up push audit." |
| 2b | low | sonnet | none | Wave 1 plus the wave 2 mechanical sweep, **running alone in this worktree before any other step**. Run `pre-commit run --all-files`, then `tox`, then `tox -edocs` (decision 4 -- bare `tox` is `envlist = py3,flake8,cover` and never builds the docs; the docs env is `envdir = {toxworkdir}/shared`, so its mkdocs is `.tox/shared/bin/mkdocs`), then `tools/mermaid-lint.sh` reading its exit status directly and not through a pipe (decision 5). Do **not** run `tox -e genprotos`: no proto file is in range (survey finding 5); say in the report that it was skipped and why. Then run `PUSH-AUDIT.md`'s five wave 1 style greps and the wave 2 mechanical sweep commands, substituting `7cb1e31fff^1 7cb1e31fff` for `$RANGE`. Every one of the five style greps is scoped `-- '*.py'` and the range has no Python file, so each returns empty: report that as "no Python in range" rather than as "clean", because a vacuous check reported as clean reads later as a check that passed (survey finding 5). For the mkdocs build, compare its warnings against the known pre-existing set -- synced `components/kerbside/**` missing images, the `components/development/index.md` nav reference, and one `PLAN-api-input-validation-phase-00-decisions.md#d4-...` anchor -- and report only warnings outside that set as new. Report every command with its literal output, or "no output". Edit nothing; if a hook rewrites a file, restore it from a copy taken beforehand, never with `git checkout`, which would discard uncommitted work in the worktree. Commit subject: "Record wave 1 of the PR #5321 follow-up audit." |
| 2c | high | opus | none | 2c documentation lens, read-only, and for this range it is the audit rather than one lens of it. Apply `PUSH-AUDIT.md`'s 2c brief (lines 500-676) to the three guide pages in range. **The falsifiable question is whether each claim phase 1 added is true of the code**, so read the code rather than the pull request. Give a verdict on each of: (1) The Namespaces section's claim that only an object in state `deleted` counts as gone and that an errored object must be deleted in its own right first -- check against both refusal arms of `AuthNamespaceEndpoint.delete()` in `shakenfist/external_api/auth.py` (the strings are at lines 476 and 510) and confirm each really tests `state.value != dbo.STATE_DELETED`. (2) Its claim that `Namespace.hard_delete()` enqueues the delete of any instance or network which reaches it anyway, "alongside the keys, mapping rules, trusts and capacity claims it sweeps" -- read `shakenfist/namespace.py` around line 431 and confirm the list is complete and nothing else is swept that the sentence omits. (3) The new `coding_rules.md` paragraph's claim that `Network.is_dead()` answers yes for `deleted`, `delete-wait` and `error` and that a network in `error` "still holds its vxlan, its network namespace, its dnsmasq, its NAT rules and its IPAM reservations" -- verify the first against `Network.is_dead()` in `shakenfist/network/network.py:731` and the second against what the delete path actually tears down. A list of five resources is five claims. (4) `authentication.md`'s two quoted 400 strings, character for character against `auth.py`. (5) The three cross-references phase 1 added (`authentication.md` to `state_machine.md#namespaces`, Namespaces to `#networks`, the Nodes bullet to `#namespaces`) -- confirm each anchor resolves and that the target section actually carries the reasoning the link promises. Then apply the lens's own shared blocks: `plan-phase-references` (no document in range may cite this plan or a phase of it), the plans-index rule (`PUSH-AUDIT.md:638-642`), and whether any fact is now stated differently on two pages, which is the defect class this plan exists to clean up. Return findings with file, line and grade, or "no documentation gaps found" plus the pages and source files read. Commit subject: "Record the PR #5321 follow-up documentation review." |
| 2d | high | opus | none | One claim, read-only, at high effort because it is an inference from absence and those are the ones a documentation audit is worst at (decision 6). Phase 1's second Namespaces paragraph asserts: a network's delete is enqueued to the network node's queue rather than to any particular node's, so the orphan `_delete_instances_on_deleted_node()` exists for cannot arise; and that no node may be configured as the network node, in which case "the role is static configuration and nothing elects a replacement, so the enqueued delete is drained by nobody and the namespace goes on refusing its own delete until the role is filled again". Establish independently whether each half is true. Start from `net_op.create_and_enqueue()` in `shakenfist/schema/operations/net_op.py:234`, whose default `target='networknode'` sets `node_uuid = None if target == 'networknode' else target`, and from `NODE_IS_NETWORK_NODE` in `shakenfist/config.py:1486`, which is a static `Field(...)`. **The load-bearing negative is that nothing elects a replacement**: search for it rather than confirming it, including the cluster daemon's scheduled tasks, the node lifecycle code, any startup or restore path, and the network maintain pass in `shakenfist/daemons/network/maintain.py` (which the master plan says re-enqueues `network_apply_create_network_node` for any network which is not okay -- establish whether that is a repair of host state only, or whether it could also drain a pending delete). Say plainly whether a path exists which fills the role automatically. If one does, the sentence is wrong and should come out, and that is a finding graded blocking, because the page would then be asserting an operator-visible failure mode which does not exist. Also check the narrower half: with no network node configured, is the enqueued delete merely undrained, or is it never enqueued at all? Those are different sentences. Return a verdict on each half with the files and line numbers read, and name what you searched that came back empty. Commit subject: "Record the PR #5321 follow-up network node review." |
| 2e | high | opus | none | Management session, not a sub-agent: grading and disposition are decisions. Pool 2b, 2c and 2d's findings and grade each blocking, advisory or predating. Before writing the lens verdicts, check 2c's findings for any claim about authorisation or about what a refusal discloses: if one exists, decision 3's condition is met and the 2d security lens is spawned on that question alone rather than recorded as having no surface. Then write a `### Findings` section and a `### Disposition` table into this file, and the verdicts for the lenses which were not spawned -- 2a code quality, 2b test review and 2d security -- each with the evidence for having no surface (survey finding 5), not merely the assertion. Add an "Audit of phase 1" subsection to the master plan's Phase 2 section recording the outcome, in one sentence if the audit is empty. Work the `PUSH-AUDIT.md` management checklist (lines 756-772) item by item and say which items a documentation-only range makes vacuous. If nothing is blocking, set phase 2 to `Complete` in the master plan and the index row to `Complete` / `2 of 2`, with no `Merged` cell for this phase (decision 9). Otherwise leave both `In progress`, say what is outstanding, and let the fixes pull request fill phase 2's cell. Run `tools/check-plan-status.py` and `pre-commit run --all-files`. Commit subject: "Record the PR #5321 follow-up audit disposition." |

## Risks and mitigations

- **The audit reports clean over nothing.** This is the failure
  `PUSH-AUDIT.md`'s range rule exists to prevent, and a documentation-only
  range is where it is most likely: most greps are Python-scoped and
  return empty whatever the state of the tree. Mitigated by decision 3's
  requirement that a vacuous check be reported as vacuous, by step 2b
  being told the distinction explicitly, and by step 2e having to write
  evidence rather than an assertion for each unspawned lens. The operator
  checks this by reading 2b's report for the phrase "no Python in range"
  against the five greps.

- **A sub-agent confirms the prose instead of checking it.** Steps 2c and
  2d are auditing text which reads as authoritative and which this
  session wrote, and an agent handed a claim tends to return it
  confirmed. Mitigated by briefing both with the *code* locations rather
  than the conclusions, by asking 2d to name what it searched that came
  back empty, and by neither brief quoting phase 1's reasoning as
  justification. The operator checks this by looking for named negative
  searches in 2d's report; a verdict with no search behind it is not a
  verdict.

- **The network-node claim is wrong.** It is an inference from absence,
  and this session both wrote it and chose the search which supports it.
  Mitigated by step 2d existing at all, and by its brief saying what to
  do if a path is found: grade it blocking and take the sentence out.
  The cost if it is wrong and unfound is a page asserting a failure mode
  that cannot happen, which is the same class of defect as the one
  phase 1 fixed.

- **`pre-commit` racing a test run in one worktree.** The stash is
  repository-wide. Mitigated by step 2b running alone and first, and by
  2c, 2d and 2e being read-only. No step of this phase mutates source,
  so no step needs worktree isolation -- which is why every row says
  `none`, where zombie repair's test-review step needed one.

## Definition of done

- Phase 1's `Merged` cell reads `7cb1e31fff (#5328)`, and
  `tools/check-plan-status.py` exits 0.
- Neither of the two statements corrected at source survives anywhere in
  the master plan: `grep -n 'one documentation commit' docs/plans/PLAN-pr5321-followup.md`
  and `grep -n 'against .develop.' docs/plans/PLAN-pr5321-followup.md`
  each return nothing.
- `PUSH-AUDIT.md`'s wave 1, its wave 2 mechanical sweep, and the 2c
  documentation lens have each been run over `7cb1e31fff^1..7cb1e31fff`
  and reported with literal output.
- Each of the five wave 1 style greps is recorded as vacuous with the
  reason, not as clean.
- `tox -edocs` builds with no warning outside the known pre-existing set.
- Every claim phase 1 added to the three guide pages has a verdict naming
  the file and line of the code it was checked against. A claim with a
  verdict but no code reference is not done.
- Both halves of the network-node assertion have a verdict, and the
  negative half names the paths searched.
- 2a, 2b and 2d each have a recorded verdict with its evidence, or were
  spawned.
- Every finding has a disposition written into this file, including "no
  findings", which is recorded as one sentence rather than an omission.
- The master plan's Phase 2 section records the audit's outcome.

## Back brief

Before executing any step of this plan, please back brief the operator as
to your understanding of the plan and how the work you intend to do aligns
with that plan.

In particular, back brief decision 3 before step 2e: it declines to spawn
three of `PUSH-AUDIT.md`'s lenses, and if you think that is wrong, say so
before writing the verdicts rather than after.
