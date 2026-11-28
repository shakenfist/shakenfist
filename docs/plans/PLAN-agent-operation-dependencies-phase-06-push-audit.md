# Agent operation dependencies, phase 6: push audit

## Prompt

Plan the next phase of `PLAN-agent-operation-dependencies.md`, which
is phase 6, the push audit. Phase 5 merged on 2026-11-28 as
[#5109](https://github.com/shakenfist/shakenfist/pull/5109) and this
phase closes it out. The master plan's phase 6 row asks for
`PUSH-AUDIT.md` over "the accumulated diff of every phase in this plan
against `develop`"; the survey below finds that diff cannot be taken
and replaces it with an explicit merge list, in the manner of the
deadlines plan's phase 8.

This phase produces findings, not features. It is the last phase of
the plan, so it closes itself out in its own pull request and records
no `Merged` cell of its own.

## Planning effort

High, with the survey run before the plan was written rather than
assigned to a step. The master plan specifies no review effort for
this phase; the audit's own wave 2 effort levels are in the step
table.

## Scope

**In scope.** `PUSH-AUDIT.md` run once per merge in the baseline of
decision 1, with findings pooled and recorded in this file; a written
disposition for every finding; the close-out of phase 5; and the
master plan corrections the survey found, applied at source.

**In scope, and the decision the master plan left open.** Whether
[#5099](https://github.com/shakenfist/shakenfist/pull/5099)'s diff is
audited. Phase 5's row (h) says "phase 6 must decide"; decision 2
decides it is.

**Out of scope.**

- Fixing what the audit finds, beyond what a reviewer would fix in
  passing. Findings are graded and dispositioned here; anything
  substantial becomes an issue, in the manner of every previous audit
  in this family.
- Adopting `require_success`. It is unreachable from the published
  client ([client-python#462](https://github.com/shakenfist/client-python/issues/462)),
  Michael's decision of 2026-11-28 was to record rather than build it,
  and the master plan's Future work carries it unassigned. Auditing
  the server half (decision 2) is not adopting it.
- Editing anything in `client-python` or `client-python-k3s`.
  Decision 3 reads both and files issues; it changes neither.
- Retuning the dependency wait budget, the settle ceiling, or the
  per-link budget question in Future work. The audit grades what
  shipped.
- Phase 5's live proof. Decision 7 records why it cannot be met by
  this phase and must not be read as met.

## What the survey found

Six findings. Four change what this phase does; two exist so the
audit does not spend an agent re-deriving them.

### F1. Phase 5 was complete in substance but its `Merged` cell is empty, which makes the plan unauditable

Both halves are merged: `client-python-k3s` as
[#177](https://github.com/shakenfist/client-python-k3s/pull/177)
(merge `b233e21`) and `shakenfist` as #5109 (merge `09becc1186`,
confirmed by `git log --merges --first-parent` against `develop`).
The master plan and `docs/plans/index.md` agree with each other -- both
read `In progress`, `5 of 7` -- so no earlier close-out half-finished.

This is not merely bookkeeping to tidy before the real work.
`PUSH-AUDIT.md`'s range section says: "If a plan's `Merged` column is
missing or a cell is blank, stop and say so -- that is an unauditable
plan". Phase 5's cell is blank. So closing phase 5 out is a
**precondition** of the audit rather than a courtesy, and it is why
that close-out is this planning run's own first commit -- the
`next-phase` skill puts it there -- rather than a step of the audit it
unblocks.

Spot-checked against the trees rather than trusting the ticks:
`pyproject.toml:61` floors `shakenfist_client >= 0.8.5`;
`cluster.py:138` still reads
`AGENT_OP_FAILED_STATES = ('error', 'expired', 'abort')`, unchanged as
its done-criterion requires; and step 5d's own greppable criterion,
`tr '\n' ' ' < docs/developer_guide/agent_operations.md | grep -c
'does not declare *dependency edges'`, now reports `0` where it
reported `1` before #5109. Deferred work is recorded and its states
are consistent: #4824 and #4825 open and in Future work, #4826 closed
and recorded as fixed, #5091 closed by #5099 and recorded in row (h).

### F2. The phase 6 row describes a diff that cannot be taken

The row asks for "the accumulated diff of every phase in this plan
against `develop`, not the last phase's diff alone". Every phase is
merged, so `git diff develop...HEAD` -- which is what every command in
`PUSH-AUDIT.md` is written against -- is empty, and each check would
report success against nothing read.

The row is not merely loose, it is older than the rule it conflicts
with. It was written on 2026-08-24 by `fcffffb020`, "Add a push audit
phase to incomplete master plans", a bulk commit which gave the same
sentence to several plans. `PUSH-AUDIT.md` learned the per-merge rule
three weeks later, on 2026-09-13, in `f445a9d31e`, "Teach the audit
runbook to read the Merged column", and that rule explicitly forbids
what the row asks for: "Run the whole audit once per range and pool
the findings; a plan with four merges gets four passes, not one pass
over a union that git cannot express."

The deadlines plan's phase 8 hit this same finding as its own F2.
Decision 1 replaces the row with an explicit merge list. Corrected at
source.

### F3. The footprint is six merges here, and no phase landed an extra pull request in this repository

| Phase | PR | Merge | `*.py` | `*.md` |
|-------|----|-------|--------|--------|
| 0 | [#4827](https://github.com/shakenfist/shakenfist/pull/4827) | `4c14523a7b` | none | 3 files, +1340 -76 |
| 1 | [#4885](https://github.com/shakenfist/shakenfist/pull/4885) | `e6b0ba95a5` | 28 files, +2429 -292 | 7 files, +842 -12 |
| 2 | [#4909](https://github.com/shakenfist/shakenfist/pull/4909) | `e5354766a4` | 21 files, +3315 -295 | 8 files, +1259 -26 |
| 3 | [#4982](https://github.com/shakenfist/shakenfist/pull/4982) | `6cde443468` | 4 files, +586 -47 | 2 files, +3 -3 |
| 4 | [#5009](https://github.com/shakenfist/shakenfist/pull/5009) | `fa6b8e1515` | none | 9 files, +992 -44 |
| 5 | [#5109](https://github.com/shakenfist/shakenfist/pull/5109) | `09becc1186` | none | 3 files, +70 -15 |

All six are two-parent merges and all six are ancestors of `develop`,
checked with `git rev-list --parents -n1` and
`git merge-base --is-ancestor`.

This differs from the deadlines plan, whose equivalent finding was
that its footprint was **nine** merges for seven phases, because phase
6 needed a capability-token pull request and a CI-adoption pull request
nobody had counted. Nothing of that shape happened here: this plan's
capability token landed inside phase 1, and phase 3's CI-suite fix
landed inside phase 3's own shakenfist half. Verified rather than
assumed -- see F4's method, which would have caught such a merge.

Three of the six ranges carry **no Python at all** (phases 0, 4, 5).
That is load-bearing for the step table: wave 1's style greps, 2a code
quality, 2b test review and 2d security have no candidate in those
three, and decision 5 says so rather than sending four agents to
discover it.

### F4. #5099 is the only merge outside the phase branches in this plan's subject matter

Method, because the answer depends on it. Every merge on
`develop`'s first-parent line from `4c14523a7b` to `develop` was
diffed against its first parent and grepped for
`depends_on|runs_after|require_success|dependency_failure|agentoperation-dependenc`
in `*.py` and `*.md`. Thirteen non-phase merges matched. Ten are
**cluster** operation dependency changes: `depends_on` and
`runs_after` are shared vocabulary between cluster operations and the
agent operations this plan gave them to, so the grep cannot
distinguish them and the file list decides. None of the ten touches an
agent-operation file.

Two matched on an agent-operation file and are still not in the
footprint, which is worth recording because a reviewer repeating the
sweep will land on both:

- `2b551a5986` ([#4956](https://github.com/shakenfist/shakenfist/pull/4956))
  changed `AgentOperation.fail()` in
  `shakenfist/operations/agentoperation.py` to route through
  `enter_error_state()` rather than `_state_update()`. The method sits
  immediately above `cascade_abort_for_dependency()`, which is why it
  matched, but `fail()` was introduced by the **deadlines** plan
  (`9272ee8c63`, 2026-08-25, "Add the expired agent operation state"),
  and the cascade does not route through it: it assigns
  `self.state = BaseOperation.STATE_ABORT` directly.
- `a57e5b06a6` ([#4900](https://github.com/shakenfist/shakenfist/pull/4900))
  reflowed comments in the sidechannel monitor's reply-gap handling.
  It matched on the word `abort` in a comment about abort *files*,
  which is the deadlines plan's mechanism, not an edge.

So the outside footprint is exactly one merge: `1e4cad5665`
([#5099](https://github.com/shakenfist/shakenfist/pull/5099)), 15
`*.py` files `+617 -27` and 5 `*.md` files `+70 -13`. Decision 2 puts
it in the baseline.

### F5. There is nothing to cite for either cross-repository half, because `client-python` has no audit template

`PUSH-AUDIT.md` says "A phase whose cell names another repository is
audited there, as part of the pull request that lands it, and this
audit cites that one rather than re-running it." For this plan that
rule has nothing to point at:

- `client-python` has **no `PUSH-AUDIT.md`**. Phase 3's client half
  (`a2c9d0d1f4`, [#453](https://github.com/shakenfist/client-python/pull/453))
  was never push-audited and could not have been.
- `client-python-k3s` does have the template, but phase 5 never ran
  it. The phase plan's single mention of a push audit is execution note
  10 saying a result is "reported in the phase's close-out rather than
  left for the parent plan's push audit to rediscover" -- which is the
  opposite of having run one.

Citing an audit that does not exist would make this phase's report
false in exactly the way the range rule exists to prevent. Decision 3
adopts the deadlines plan's answer instead: read both diffs against
this repository's published contract, change nothing in either
repository, and file findings as issues there.

### F6. Phase 5's execution note 10 is wrong about when the k3s cluster tier runs, and the live proof is still unmet

Phase 5's live-proof item needs a cluster-deploy run that passes on a
`client-python-k3s` `develop` containing `b233e21`. Execution note 10
says that "costs nothing to wait for: the tier runs on every merge
into this repository". It does not. The tier is path-gated by the
`Check paths` job, and #179 -- the merge which brought phase 5's own
execution notes -- was documentation only, so merge-queue run
`46123979721` on `b93a7be9` reported overall **success** with
`Cluster deployment: skipped` and `sanity_checks: skipped`. The
post-merge push runs on that repository's `develop` are CodeQL, Supply
chain, Dependency Graph and the configuration export; none deploys a
cluster.

So the proof arrives only when the next pull request that touches
**code** in that repository goes through its merge queue, and no
amount of waiting produces it. Two consequences, both in decision 7:
the audit must not read #179's green run as the proof, and phase 5's
`Merged` cell is written by this phase's close-out commit with a
known-unmet done-criterion, stated rather than glossed.

### What is not a finding

Stated so wave 1 confirms rather than re-derives, and so a reviewer
who repeats the greps knows the hits are accounted for:

- **All four `PUSH-AUDIT.md` style greps come back clean across all
  seven ranges, once two hits are attributed.** Over-120-character
  added lines: one in phase 1's range and one in phase 2's, both the
  `DESCRIPTOR` line of the generated
  `shakenfist/protos/database_pb2.py`, which wave 1 checks for
  freshness rather than reads. Added `print(`: five in phase 1 and one
  in phase 2, all in `tools/mutate-agent-dependencies.py`, a
  mutation-testing helper whose interface is stdout. New `etcd`
  references: none anywhere. Untagged `mariadb.get_all_*`: none
  anywhere, so the blocking pushdown rule has no candidate in this
  plan at all.
- **No new `# noqa`, `# type: ignore` or `pragma: no cover`, and no
  new `TODO`/`FIXME`/`HACK`/`XXX`, in any of the seven ranges.**
- **No open defect caused by this plan is missing from it.** The
  deadlines audit's F5 found two such issues; this plan has none. Open
  issues matching dependency vocabulary are #4824 and #4825, both in
  Future work by design; #4748, #4150, #3661, #5107 and #2114 are
  unrelated. #4910, the cluster-side walk, is closed and is recorded
  in Future work -- the audit must not re-derive it.

## Decisions

1. **The audit baseline is this plan's merge list, not
   `develop...HEAD`.** For each merge `M` the diff is
   `git diff M^1..M`. The list is F3's table plus decision 2's merge:
   `4c14523a7b`, `e6b0ba95a5`, `e5354766a4`, `6cde443468`,
   `fa6b8e1515`, `09becc1186`, `1e4cad5665`. Seven ranges, run once
   each, findings pooled. No file-level restriction is needed: every
   range is wholly this plan's work or, for `1e4cad5665`, wholly its
   subject matter.

2. **#5099 is in the baseline.** This is the question phase 5's row
   (h) left to this phase. It is in, for three reasons. The audit asks
   whether the dependency mechanism on `develop` is correct, and the
   mechanism on `develop` includes `require_success`. No other phase
   or plan owns it -- its own commit message says so -- so excluding
   it means no audit ever reads it. And this plan's own documentation
   now describes it: #5099 wrote the "finishing is not the same as
   succeeding" paragraph into `docs/developer_guide/agent_operations.md`
   and phase 5's step 5d wrote the rest of that page around it, so the
   plan already owns the claims whether or not it owns the code.

   This is the decision most likely to be argued with, and the
   counter-argument is real: #5099 is somebody else's pull request,
   produced by the automated issue-fix workflow, and a plan's audit
   that reaches into changes the plan did not write has no natural
   boundary. Three answers. The boundary is not authorship but the
   mechanism: #5099 changed the evaluator phase 2 built, in the files
   phase 2 wrote, to implement the opt-in phase 5 specified and filed.
   The deadlines plan's decision 2 set this precedent for three
   out-of-branch defect fixes on exactly this argument. And the
   asymmetry matters -- a false clean audit is worse than a wasted
   one, and #5099 is the single highest-risk range in the baseline,
   being 617 lines of evaluator change that no plan has reviewed.

3. **Both cross-repository halves are read, not changed, and not
   cited.** F5 established there is no audit to cite. Step 6f reads
   `git diff a2c9d0d1f4^1..a2c9d0d1f4` in `client-python` and
   `git diff b233e21^1..b233e21` in `client-python-k3s` against this
   repository's published contract. Nothing in either repository is
   edited from this phase; findings become issues there.

   The questions are the contract ones, which no single-repository
   reviewer sits on both sides of: does the client send only edge keys
   the server accepts, and does the server's 400 vocabulary match what
   the client raises on; does the client treat every terminal state
   the server can now produce, `abort` included, as terminal; does the
   plugin's degrade-without-the-capability path send genuinely no
   `depends_on`, rather than an empty list the server may read
   differently; and is `require_success` refused by the client in a way
   a caller can act on, which is client-python#462 and is expected to
   be confirmed rather than discovered.

4. **Wave 2's judgment work runs as four parallel sub-agents**, as
   `PUSH-AUDIT.md` specifies and as the deadlines plan's decision 4
   did. `CLAUDE.md`'s *Following plan files* section authorises a plan
   step to fan work out. The Python footprint across the baseline is
   roughly 6,900 non-generated insertions, which is more than one
   session reads serially without losing resolution.

5. **The three documentation-only ranges get the documentation wave
   only.** Phases 0, 4 and 5 contain no `*.py` (F3). Sending 2a, 2b
   and 2d over them produces four confident reports that nothing is
   wrong with code that is not there, which is indistinguishable in a
   report from having looked. The code waves read `e6b0ba95a5`,
   `e5354766a4`, `6cde443468` and `1e4cad5665`; 2c reads all seven.

6. **Wave 1's exit condition is relaxed exactly as the deadlines
   plan's decision 5 relaxed it.** `pre-commit` and `tox` run against
   the working tree, which is `develop` plus this plan file, so a
   failure is pre-existing on `develop` rather than something this
   plan introduced. Record it, check it against the baseline's file
   list before dismissing it, and continue to wave 2.

7. **Phase 5's live proof is recorded as unmet and is not this
   phase's to meet.** Per F6, it needs a code-bearing pull request
   through the k3s merge queue, which this phase cannot manufacture
   and should not fake with a `workflow_dispatch` run invented for the
   purpose -- that would prove the tier passes on `develop`, which is
   a weaker claim than the done-criterion makes, and phase 5 already
   declined to tick it on a weaker claim. The close-out commit writes
   the `Merged` cell with the item stated as unmet, and step 6g's
   disposition says what would settle it.

8. **The plan reaches Complete in this phase's own pull request,
   with no `Merged` cell.** The skill and `PUSH-AUDIT.md` agree that a
   push-audit phase closes itself out, because there is no later
   phase to record its merge. `docs/plans/index.md` reaches
   `Complete` and `7 of 7` in step 6g, after every finding has a
   written disposition.

9. **A clean heading is a result.** If a wave 2 heading finds
   nothing, it says so in one sentence alongside what it actually
   examined. An audit which reports nothing under every heading is
   recorded as such rather than padded -- and given F4's one
   unreviewed range, a wholly clean result would itself be worth a
   second look.

## Step plan

Steps 6b to 6e are independent and are launched together. Every step
writes its results into this plan file under its own heading.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | medium | sonnet | none | **Wave 1, mechanical.** Run `pre-commit run --all-files` and `tox`, recording output rather than asserting a result; per decision 6 a failure is presumed pre-existing on `develop` and does not stop the phase, but must be checked against decision 1's file list before it is dismissed. `shakenfist/protos/database_pb2.py` is in phases 1 and 2's ranges, so also run `tox -e genprotos` and `git diff --exit-code shakenfist/protos`. The baseline touches markdown in all seven ranges, so run `tools/mermaid-lint.sh` and **check its exit status directly** -- piping it through `tail` or `grep` reports the filter's status and turns every failure green. Then run `PUSH-AUDIT.md`'s four style greps against each of decision 1's seven ranges. The survey predicts every grep is clean once two hits are attributed -- the generated `database_pb2.py` `DESCRIPTOR` line, and five plus one `print(` in `tools/mutate-agent-dependencies.py` -- so confirm that attribution rather than re-reporting the hits as findings. Write results under a *Wave 1* heading. Commit subject: "Run the dependency plan wave 1 audit." |
| 6b | high | opus | none | **Wave 2a, code quality.** Read `PUSH-AUDIT.md`'s 2a brief and apply it to the four code-bearing ranges only, per decision 5: `e6b0ba95a5` (phase 1, schema, API parameters, capability token), `e5354766a4` (phase 2, the dispatcher evaluator, cascade, settle, wait budget), `6cde443468` (phase 3, the CI suite's `AGENT_OPERATION_FAILED_STATES` and the functional test) and `1e4cad5665` (#5099, `require_success`). Spend your attention unevenly and deliberately: `1e4cad5665` is 617 lines of evaluator change that **no phase of any plan has reviewed**, which decision 2 argues is the highest-risk range in the baseline. Specific questions the survey raises for it: does `require_success` read a return code off every result that reports one, including results written after the dependency reached `complete`; is a dependency with no return-code-bearing result treated as success or failure, and is that the documented answer; does the `nonzero-exit` sentinel reach `external_view()` the way `missing` and `unreadable` do; and is the `runs_after` 400 refusal enforced at the same layer as phase 1's other edge validation rather than beside it. For phase 2, the known-adjacent defect class is #4910's -- a failed read conflated with a missing dependency, and failing open on an unknown state -- which was fixed on the agent side in phase 2's own review round; confirm it has not regressed and do not re-derive the cluster-side half, which is closed and in Future work. Findings go under *2a. Code quality* with severity and file:line. Commit subject: "Audit the dependency code quality." |
| 6c | high | opus | none | **Wave 2b, test review.** Read `PUSH-AUDIT.md`'s 2b brief, same four ranges as 6b. The plan ships a mutation-testing helper of its own, `tools/mutate-agent-dependencies.py`, added in phase 1 and extended in phase 2 -- read it first, then say whether the assertions it mutates are the ones that matter and whether anything phase 2 added is outside its reach. The specific question for #5099: `require_success` arrived through the automated issue-fix workflow, so ask whether its tests prove the behaviour or merely exercise it, and whether a mutant that inverts its zero-exit predicate would be caught. For phase 3, the functional tests live in `shakenfist/deploy/shakenfist_ci/smoke_ci_tests/` and phase 3's plan records that an ordering test needs **two** instances or it asserts nothing, because one executor per instance serialises the queue regardless of edges -- confirm the landed test has two. Findings under *2b. Test review*. Commit subject: "Audit the dependency test coverage." |
| 6d | high | opus | none | **Wave 2c, documentation review.** Read `PUSH-AUDIT.md`'s 2c brief and apply it to all seven ranges, per decision 5; three of them are documentation only. The design question phase 4 set itself was which page owns each fact, across `docs/developer_guide/agent_operations.md`, `docs/developer_guide/api_reference/instances.md`, `api_reference/agentoperations.md`, `docs/operator_guide/agent_operations.md` and `docs/operator_guide/database.md`. Grade that: is any fact about `settle_seconds`, the wait budget, the cascade, the `dependency_failure` sentinels or `require_success` stated differently on two pages. Two known hazards from the survey. #5099 added its paragraph to the model page and left phase 4's fleet worked example asserting the opposite, which phase 5's step 5d repaired -- check nothing else in the page or the API reference still asserts the pre-#5099 reading. And the published client cannot send `require_success` (client-python#462), so any page instructing a reader to set it must say so; phase 5's step 5d added that caveat in one place, and the API reference is the place to check next. Findings under *2c. Documentation review*. Commit subject: "Audit the dependency documentation." |
| 6e | high | opus | none | **Wave 2d, security review.** Read `PUSH-AUDIT.md`'s 2d brief, same four code-bearing ranges as 6b. The surface this plan added is an edge naming another operation by UUID, which is an authorisation question: can a caller declare an edge on an operation in a namespace it cannot see, and does the refusal leak the difference between "does not exist" and "exists but is not yours". Phase 1 introduced `namespace_owns()` for exactly this and converted two of eleven open-coded sites; the other nine are #4887 and are **out of scope** -- confirm the two converted sites are the ones on the edge path rather than re-auditing the nine. Also: `VALID_DEPENDENCY_OPERATIONS` and the capability tokens, including #5099's, are a published-shape surface, so check a 400 is returned rather than a 500 for every malformed edge shape, and that the cascade to `abort` cannot be triggered across a namespace boundary by naming a foreign operation. Findings under *2d. Security review*. Commit subject: "Audit the dependency security surface." |
| 6f | high | opus | none | **The cross-repository contract.** Per decision 3, and **change nothing in either repository**. Read `git diff a2c9d0d1f4^1..a2c9d0d1f4` in `/srv/kasm_profiles/mikal/vscode/src/shakenfist/client-python` (PR #453) and `git diff b233e21^1..b233e21` in `/srv/kasm_profiles/mikal/vscode/src/shakenfist/client-python-k3s` (PR #177) against this repository's published contract. Note F5: neither was push-audited and `client-python` has no `PUSH-AUDIT.md`, so there is no prior audit to defer to. The questions are in decision 3. Two specifics worth stating: `AGENT_DEPENDENCY_KEYS` in `client-python`'s `apiclient.py:246` is `op_uuid` and `settle_seconds`, and the normaliser raises on any other key around `:361-366`, which is client-python#462 -- confirm the shape of that refusal rather than rediscovering the gap; and the plugin's degrade path when a cluster does not advertise `agentoperation-dependencies` must send no `depends_on` at all, not an empty list, because the server's validation may read the two differently. File findings as issues in the repository they belong to and list them here under *Cross-repository contract*. Commit subject: "Audit the dependency client contract." |
| 6g | high | opus | none | **Disposition, and close the plan.** Management-session step, not a sub-agent delegation: pool every finding from 6a to 6f, grade each as blocking, advisory or not-a-finding, and write a disposition for each under a *Disposition* heading -- resolved here, filed as an issue, or declined with a reason. Per decision 9 a clean heading is a result and is recorded as one sentence naming what was examined. Then: record phase 5's live proof as unmet with what would settle it (decision 7); set phase 6 `Complete` in the master plan Execution table with no `Merged` cell and the plan's own status `Complete`; set `docs/plans/index.md` to `Complete` and `7 of 7`; and run `python3 tools/check-plan-status.py`. If the audit found nothing anywhere, say so in one sentence and say that F4's unreviewed range is the reason that result deserves a second look. Commit subject: "Disposition the dependency plan audit." |

## Risks and mitigations

- **The audit reports clean because it read nothing.** This is the
  failure the range rule exists to prevent and it has a specific
  trigger here: phase 5's blank `Merged` cell. Mitigation: the
  close-out commit lands first, and step 6a's first act is to confirm
  each of
  decision 1's seven ranges produces a non-empty
  `git diff --shortstat` before any check runs. The management session
  checks that before launching 6b to 6e.
- **#5099's range is audited as though a phase had specified it.**
  Nobody wrote a plan for `require_success`; it was produced from an
  issue body. Mitigation: 6b and 6c are told explicitly that it is
  unreviewed and that the usual assumption -- that a reviewer has
  already read it once -- does not hold. The management session treats
  a blocking finding there as expected rather than surprising.
- **A sub-agent edits another repository.** Decision 3 forbids it and
  step 6f repeats the prohibition, but the agent will have both trees
  on disk and a natural fix in hand. Mitigation: the management
  session runs `git -C ../client-python status --short` and
  `git -C ../client-python-k3s status --short` after 6f and before
  committing, and expects both empty.
- **An issue filed from this phase is stolen by the automated
  issue-fix workflow before it is read.** The established failure mode
  in this repository, and this plan has already been bitten by it
  once: #5091 was filed by phase 5 and implemented by the autofixer
  within hours, which is why decision 2 exists at all. Mitigation:
  every issue this phase files carries `automated-fix-attempted` at
  filing time where the finding wants a design decision rather than a
  patch, and 6g records which issues were labelled and why.
- **Wave 1 fails for a reason unrelated to this plan and the phase
  stops.** Mitigation: decision 6, with the file-list check before
  dismissal so a genuine regression is not waved through as
  pre-existing.

## Definition of done

Each item is checkable, and the command is given where there is one.
An item which cannot be checked is reported as such, not ticked.

- Phase 5 reads `Complete` in the master plan with a `Merged` cell
  naming both repositories. Check: `grep -c '| 5 |.*Complete.*b233e21.*09becc1186'`
  against `docs/plans/PLAN-agent-operation-dependencies.md` reports
  `1`.
- The phase 6 row no longer asks for an accumulated diff. Check:
  `grep -c 'over the accumulated diff' docs/plans/PLAN-agent-operation-dependencies.md`
  reports `0`. The looser grep on `accumulated diff of every phase`
  reports `1` and always will, because the corrected row quotes the
  demand it replaced.
- Phase 5's row no longer claims the k3s cluster tier runs on every
  merge. Check: the row names run `46123979721` and the word
  `skipped`.
- Every one of decision 1's seven ranges has a non-empty diff. Check:
  `for s in 4c14523a7b e6b0ba95a5 e5354766a4 6cde443468 fa6b8e1515 09becc1186 1e4cad5665; do git diff --shortstat $s^1..$s; done`
  prints seven non-empty lines.
- Wave 1's four style greps are recorded for all seven ranges, with
  the generated-file and `tools/` attributions stated rather than
  reported as findings.
- `tools/mermaid-lint.sh` was run and its **exit status** recorded,
  not a filtered tail of its output.
- Each of 2a, 2b, 2c, 2d and the cross-repository contract has a
  heading in this file which either lists findings or states in one
  sentence that it found nothing and what it examined.
- Every finding has a disposition: resolved, filed with an issue
  number, or declined with a reason. Check: no finding row has an
  empty disposition cell.
- Neither other repository was modified. Check:
  `git -C ../client-python status --short` and
  `git -C ../client-python-k3s status --short` are both empty.
- Phase 5's live proof is recorded as unmet with what would settle it,
  and nothing in this file claims #179's merge run proved it.
- The master plan and `docs/plans/index.md` both read `Complete`, and
  the index reads `7 of 7`. Check: `python3 tools/check-plan-status.py`
  reports statuses, index arithmetic and phase links agree.
- `pre-commit run --all-files` passes, and `tox -e docs` ends in
  `congratulations` with no warning naming a file this phase changed.

## Back brief

Gates, in the order they arise.

1. **Decision 2 is the gate worth agreeing before any agent runs.**
   Including #5099 is the judgement call this phase exists to make and
   it is the one that costs: it is the largest unreviewed range in the
   baseline, and a blocking finding in it lands on a plan that is
   otherwise finished, in code the plan did not write. If Michael
   would rather the audit stop at the plan's own phases and
   `require_success` be audited by whatever eventually adopts it, say
   so before step 6a -- the baseline shrinks to six ranges, decision 5
   leaves only three code-bearing ones, and 6b, 6c and 6e get
   materially cheaper.
2. **Decision 3's scope, before step 6f.** Reading two other
   repositories and filing issues in them is a bigger reach than
   "audit this repository" implies, and F5 means it cannot be
   discharged by citation. The deadlines plan did exactly this at its
   step 8g, so the precedent is established rather than novel -- but
   it is still the second-most arguable decision here.
3. **The report from 6g, before the plan is set Complete.** A plan
   reaching `Complete` is the point after which nobody reads it again,
   so the disposition of every finding should be agreed rather than
   assumed.
