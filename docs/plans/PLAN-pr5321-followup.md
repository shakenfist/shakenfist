# Follow-up to PR #5321: the namespace delete rule on the state machine page

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly. Read relevant source files,
understand existing patterns (object lifecycle, state machines, MariaDB
storage via the three-layer direct/gRPC/public pattern, Pydantic schemas,
daemon architecture, operation queue system, event logging), and ground
your answers in what the code actually does today. Do not speculate about
the codebase when you could read it instead. Flag any uncertainty
explicitly rather than guessing.

This plan is about documentation, so the files that matter most are
`docs/developer_guide/state_machine.md`, which is the page being changed,
`docs/developer_guide/updating_docs.md` for where a given fact belongs,
and `docs/developer_guide/coding_rules.md`, which is where the reusable
half of the rule should have been recorded and is not. The code the page
describes is `AuthNamespaceEndpoint.delete()` in
`shakenfist/external_api/auth.py`, `Namespace.hard_delete()` in
`shakenfist/namespace.py`, `Network.delete_on_network_node()` in
`shakenfist/network/network.py`, and
`_delete_instances_on_deleted_node()` in
`shakenfist/daemons/cluster/main.py`.

## Situation

[PR #5321](https://github.com/shakenfist/shakenfist/pull/5321), from
external contributor FranprzDev, corrected four lines of stale prose at
the end of the Namespaces section of
`docs/developer_guide/state_machine.md`. The page claimed that networks
were *not yet* held to the namespace delete rule — that the delete
handler still counted an errored or delete-waiting network as gone, and
that the `Namespace.hard_delete()` backstop did not sweep networks. Both
halves had been false since 2026-11-09.

The change was reviewed under `MERGE-TEMPLATE.md` and landed close to
as-proposed. Wave 0's deterministic scanners were clean, the diff touched
no control path and no packaging path, the prompt-injection pass found
nothing, and both halves of the new claim were verified against the code
independently rather than taken from the pull request body. Nothing in it
was merge-blocking, and no pre-merge fix was applied to the
contributor's branch.

What is worth recording is the defect's shape, because it is ours rather
than theirs. Commit `c8163997dd` ("Refuse namespace delete on a live
network.", the issue-fix lane's fix for
[#4863](https://github.com/shakenfist/shakenfist/issues/4863)) rewrote
the **Networks** section of `state_machine.md` to describe the new
behaviour, and left the **Namespaces** paragraph of the same file
asserting the opposite. The page contradicted itself for five weeks, in
one file, and an external contributor found it before we did. The fix
updated the section it was reading and not the cross-reference it had
just falsified.

That history sets this plan's scope. The contributor fixed the sentence;
what remains is the paragraph around it, the fact the page still does not
state, and the two places the rule should have been written down and was
not.

## Mission and problem statement

Leave `state_machine.md` saying one thing about the namespace delete
rule, in the place a reader looks for it, and record the reusable half of
the rule where the next person writing a guard will find it.

Three problems, in the order they cost a reader something:

1. **The page is silent on a question its own paragraph now raises.**
   The sentence the contributor corrected lands immediately after two
   sentences about sf-cluster's deleted-node sweep, which is
   instance-only. A reader who has just been told networks are "held to
   the same rule" will infer networks get a node sweep too. They do not,
   and do not need one — but nothing on the page says so.
2. **The rule is now stated twice.** The Networks section already
   carries both halves of the claim *and* the reasoning for it. The
   Namespaces paragraph restates the conclusion without the reasoning,
   which is the arrangement that produced this defect: two statements of
   one fact, only one of which gets updated.
3. **The reusable half of #4863 is recorded nowhere a rule is looked
   for.** "Do not use `Network.is_dead()` to answer *is this gone?*"
   appears exactly once in all of `docs/`, in `state_machine.md` itself.
   `coding_rules.md`'s "a state an object can leave is not a terminal
   state" records only the instance case and #4847.

## What was found, and what is being done about it

The review's findings, classified per `MERGE-TEMPLATE.md` Step 5. The
severities are the reviewers'; the dispositions are ours.

### Must fix

None. This is recorded as a result rather than an empty heading: nothing
in #5321 was wrong, both of its claims are accurate, and both are already
covered by tests —
`shakenfist/tests/external_api/test_auth.py`'s `AuthWithLingeringNetwork`
for the handler, and `shakenfist/tests/test_namespace_network_teardown.py`
for the `hard_delete()` backstop. There was nothing to fix on the
contributor's branch and nothing urgent left behind on ours.

### Should fix

**1. Say what happens to a network when the network node is deleted.**
In `docs/developer_guide/state_machine.md`, the Namespaces paragraph
(~line 393) and the Nodes `deleted` bullet (~line 479), which mentions
only instances.

The answer is that no sweep covers it and none is needed, and that is
precisely the fact the page does not state. A network has no node
placement at all: there is no `networks_on_node()`, only
`networks_in_namespace()`, and the network node is a configured role
(`config.NODE_IS_NETWORK_NODE`) rather than a per-object placement — so
the orphan shape `_delete_instances_on_deleted_node()` exists for cannot
arise for a network. The replacement network node repairs host state on
its own: the network maintain pass re-enqueues
`network_apply_create_network_node` for any network which is not okay
(`shakenfist/daemons/network/maintain.py`).

One residual edge is worth a half-sentence if anything is said at all: a
network delete enqueued onto the cluster-wide `networknode-*` queue while
no node is configured as network node sits undrained, so the namespace
goes on refusing its own delete until the role is filled again. That is a
real operator-visible consequence of the rule the page now states, and it
is the only one.

This also resolves the overstatement in "held to the same rule", which
overstates by adjacency rather than by assertion. The rule genuinely is
the same; it is the third leg of the instance path, the node sweep, that
networks lack. The fix is the clause above, not a weakening of the
sentence the contributor wrote.

### Should consider

**2. Replace the duplicated statement with a cross-reference.** Have the
Namespaces paragraph point at the Networks section's anchor rather than
restating its conclusion. `tools/check-doc-anchors.py` validates that
anchor, so the link is machine-checked where the duplicated prose is not
— which is the whole of why this defect survived five weeks.

**3. Split the paragraph.** It carries six ideas in about seventeen
lines: the namespace rule for instances, why it matters, the
errored-instance precondition, the `hard_delete()` backstop, the
deleted-node sweep and its double delete, and now the network rule. Two
of those have a better home on the same page — the deleted-node sweep
belongs with the Nodes `deleted` bullet, and the network rule belongs
under Networks. A reader hunting the network rule looks under Networks
and does not find it there.

**4. Document the two 400 refusals.** "You cannot delete a namespace with
instances" and "...with networks" are user-visible API behaviour, and
`docs/developer_guide/api_reference/authentication.md`'s delete-a-namespace
example says only that the caller must be `system`.

**5. Record the rule in `coding_rules.md`.** Extend "a state an object
can leave is not a terminal state" to carry the network case and #4863
beside the instance case and #4847, and state the `is_dead()` half as a
rule rather than leaving it in one sentence of one page.

**6. Editorial, in the same commit as item 1.** The paragraph says
"enqueues *the delete*" of an instance and the new sentence says "the
deletion" of a network: vocabulary drift inside one paragraph. And ", on
the network node" dangles off a clause whose nearest noun is "which
reaches it anyway".

### Declined, in writing

**A check for documentation prose that cites a closed issue.** This is
the obvious systemic answer and it does not survive measurement.
Maintained docs carry 74 `(issue NNNN)` citations, nearly all of which
cite a closed issue deliberately, as provenance — a check on that shape
fires on essentially all of them and would be turned off within a week.

The narrow variant — a sentence containing both a gap phrase (`not yet`,
`still counts`, `does not sweep`) and an issue citation — returns exactly
one hit across all maintained docs today, and that hit is the sentence
#5321 deletes. So it is implementable at near-zero noise, but it polices
a very thin surface, and resolving issue state needs `gh`, so it can live
only in a workflow and not in pre-commit or the unit suite.

It is declined because it treats the symptom. The defect was a fix that
updated one section of a file and not the cross-reference in the same
file, which no cheap deterministic check sees. The higher-yield change is
in the issue-fix lane's own prompt: grep the repository for the issue
number and reconcile every mention of it, rather than only the code.
Recorded as future work below.

### Not tracked

Searched and clean, recorded so that nobody searches again: across
maintained docs — excluding `docs/plans/` and the synced
`docs/components/` — the sentence #5321 replaced was the only prose
asserting the old behaviour, and the only mention of issue 4863 outside
code and tests. `AGENTS.md` and `ARCHITECTURE.md` say nothing about
namespace deletion or networks, so neither needs touching, and
`updating_docs.md` imposes no further obligation on a prose-only edit.

## Open questions

Both were answered with the paragraph open, in phase 1.

1. ~~Items 2 and 3 overlap: a cross-reference may be most of what
   splitting the paragraph amounts to.~~ **One edit.** The split falls out
   of the cross-reference rather than being separate work: once the
   Networks conclusion is replaced by a link to it, what is left divides
   cleanly into the rule and who carries it out, which is the split item 3
   asked for. Done in the same commit as items 1 and 6.
2. ~~Item 4 may belong to
   [PLAN-api-input-validation.md](https://github.com/shakenfist/shakenfist/blob/511568fe802a85018d210351ba7800754310ca2a/docs/plans/PLAN-api-input-validation.md)'s error-contract
   work rather than here.~~ **It belongs here.** That plan is Complete, 9
   of 9, and never touched `docs/developer_guide/api_reference/` at all:
   its error contract is about parameter validation, where a malformed
   value produces `400 <parameter>: <reason>`. These two refusals are
   handler business rules about the state of other objects, not about the
   request, so there is no second description of the same 400 to write.

## Execution

The work is the documentation commits plus the audit, and it is small
enough not to want phases of its own. Both rows below are real work
rather than placeholders. Phase 1 landed as three documentation
commits rather than the one this preamble first predicted.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Documentation fixes | - | Complete | 7cb1e31fff (#5328) |
| 2. Push audit | [PLAN-pr5321-followup-phase-02-push-audit.md](PLAN-pr5321-followup-phase-02-push-audit.md) | Complete | 5deac194a4 (#5329) |

The `Merged` column records what put each phase on `develop`: the merge
commit of its pull request, or an explicit `first..last` range where the
phase landed over several, and `—` where nothing has landed yet.

### Phase 1: documentation fixes

Items 1 and 6 together, then 2 and 3 as one edit or two, then 4 and 5.
Each is a separate logical change and so a separate commit, except 1 and
6, which touch the same sentences.

Definition of done:

- The Namespaces paragraph no longer leaves the network-node-deleted
  question unanswered, and no longer restates the Networks section's
  conclusion without its reasoning.
- `coding_rules.md` carries the network case of the terminal-state rule
  and the `is_dead()` half of it.
- `tools/check-doc-anchors.py` passes, and any new cross-reference is an
  anchor it validates rather than prose naming a section.
- `pre-commit run --all-files` passes, and the unit suite passes — note
  that a docs-only change does not run the unit suite in CI (see Future
  work), so it is run locally here rather than trusted to the lane.

### Phase 2: push audit

Runs `PUSH-AUDIT.md` over phase 1's merge range,
`7cb1e31fff^1..7cb1e31fff`, one pass per recorded merge rather than
over a union of the ranges. The range comes from the `Merged` column
and not from `develop...HEAD`, which is empty once a phase has merged
and would read nothing while reporting clean. Findings land as their own pull request, and this plan is not
complete until each is resolved or declined in writing here. If the audit
finds nothing, that is recorded in one sentence.

The audit is cheap for a documentation-only plan and most of its lenses
will not apply. Each one still gets a verdict or a sentence saying why it
does not, rather than being skipped silently.

#### Audit of phase 1

Ran 2026-12-18 over `7cb1e31fff^1..7cb1e31fff`. Nothing blocking: every
claim phase 1 added to the three guide pages was checked against the code
it describes and none was false, including the one it inferred from
absence -- nothing elects a replacement network node, so a network delete
enqueued with the role unfilled sits undrained and the namespace goes on
refusing its own delete. Six advisory findings, three in range and three
predating it, are graded and disposed of in the phase plan. The three in
range are prose imprecisions rather than wrong claims: a five-resource
sentence now restated on two pages instead of linked, an opening clause
which says a namespace must be "empty" where the handler counts only
instances and networks, and a sentence which assumes a `delete-wait`
network is still draining when an exhausted drain budget leaves it in
that state and waiting for nothing. All three landed in the follow-up
pull request, which is also what records this phase's merge commit, since
a push audit cannot record its own.

The audit also recorded what it did not do. Three of `PUSH-AUDIT.md`'s
four wave 2 lenses were not spawned, because the range holds no code for
them to read, and each carries a verdict with that evidence instead;
wave 1's five style greps are recorded as vacuous rather than clean, for
the same reason. The one mechanical gap worth keeping is that wave 1's
`tox` never builds the documentation, so a documentation-only range is
the one case where wave 1 omits the check which reads what changed.

## Future work

Neither of these is in scope for this plan, and both were found by the
review that produced it.

- **A docs-only change skips the tests that guard the docs.**
  `check_paths`' `code` filter in `.github/workflows/functional-tests.yml`
  excludes `docs/**`, so a docs-only pull request skips `sanity_checks`
  — which is where the unit suite runs, including
  `test_agentoperation_state_doc.py`, the test that compares
  `state_machine.md`'s Agent Operations diagram with
  `AgentOperation.state_targets`. A pull request that edits exactly that
  diagram runs none of the tests that exist to guard it. The precedent
  for the fix is already in the same file: `docs/plans/**` has its own
  `plans` filter output for exactly this reason, and the comment there
  makes the argument. Filed as
  [#5324](https://github.com/shakenfist/shakenfist/issues/5324); it is a
  CI-configuration defect with nothing to do with #5321 beyond having
  been found beside it, which is why it is not a phase here.
- **The issue-fix lane should reconcile every mention of an issue
  number.** See "Declined, in writing" above for why this is preferred
  to a prose checker.
- **Three findings of the phase 2 audit predate this plan**, so they are
  filed rather than fixed here:
  [#5330](https://github.com/shakenfist/shakenfist/issues/5330) (no
  state machine diagram draws the `error` self-loop its `state_targets`
  permits, which the in-range "may be retried" rests on),
  [#5331](https://github.com/shakenfist/shakenfist/issues/5331) (the
  namespace delete declares one combined 400 and returns two distinct
  messages, a third wording again from the link this plan's own page
  offers) and
  [#5332](https://github.com/shakenfist/shakenfist/issues/5332) (twelve
  comments call it "the elected network node" when the role is static
  configuration with no election, which is this plan's defect shape
  between code and a page rather than within one page).

## Administration and logistics

- **Origin**: [PR #5321](https://github.com/shakenfist/shakenfist/pull/5321),
  reviewed under `MERGE-TEMPLATE.md`. Teachy level for that review was
  *light*: one pull request comment, posted because the contributor's
  history shows they iterate.
- **Contributor**: FranprzDev (Francisco Miguel Perez). Six pull requests
  across the fleet, all since 2026-12-16; one merged
  (`client-python-k3s` #196, a resubmission after #194 was closed), and
  they closed `shakenfist` #5306 themselves with a reasoned explanation
  of why it was superseded.
- **The defect this plan cleans up after**: `c8163997dd`, the issue-fix
  lane's fix for
  [#4863](https://github.com/shakenfist/shakenfist/issues/4863).
- **Review state**: `REVIEW-STATE.md` in the review worktree, which is
  local-only and never committed.
