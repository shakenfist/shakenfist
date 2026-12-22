# Placeable capacity phase 7: push audit

## Prompt

Plan the push audit for `PLAN-placeable-capacity.md`, the last of its
eight phases, after phase 6 landed as `4d2f2c7d0c` (#5252). Survey the
master plan's own phase 7 section against `PUSH-AUDIT.md` before
writing steps, because the section was written in early November and
the range rule it describes may not be the one in force.

Planning effort: **high**. Not because any single range is hard to
read, but because the phase's value is concentrated in one judgement —
which ranges are grouped together under which lens — and a group drawn
wrongly hides exactly the class of defect the phase exists to find. The
per-range mechanics are medium at most; the grouping is not.

## Situation

Phases 0 to 6 of placeable capacity have landed: a placement dry run
(`C`), shape holds on a claim (`A`), the refusal contract that makes a
held create's refusal legible, and the client, ansible modules and
documentation that let anything outside this repository use them. Eight
merge commits in this repository and two in client-python carry roughly
30,700 insertions outside `docs/plans/`.

No phase audited its own range. `PUSH-AUDIT` appears nowhere in
`PLAN-placeable-capacity-phase-0[0-6]*.md`, so there is no overlap to
avoid and nothing already done that this phase would repeat.

### What the survey found

The survey verified every factual claim the master plan's phase 7
section makes (`PLAN-placeable-capacity.md:789-795`). Two are wrong,
both corrected at source in this phase's first commit; the rest hold.

| Claim | Verdict | Where |
|---|---|---|
| Run `PUSH-AUDIT.md` over "the accumulated diff of every phase against `develop`" | **false** | `:791` |
| "reading each phase's `Merged` cell for its range" | true | `:791-792` |
| "Phases that landed in client-python are audited in their own pull requests and cited here" | **unfollowable** | `:792-793` |
| "Findings land as their own pull request" | true | `:793-794` |
| "the plan is not complete until they are resolved or declined in writing" | true | `:794-795` |
| Execution table row 7 reads `Not started` | true | `:452` |
| "Phase 7 runs `PUSH-AUDIT.md` over the whole plan's diff" | **false**, same fault as `:791` | `:564` |

**The accumulated diff is the wrong range, and `PUSH-AUDIT.md` says so
in terms.** Its range section requires `<sha>^1..<sha>` per recorded
merge, each its own range, the commands run once per range and the
findings pooled — "a plan with four merges gets four passes, not one
pass over a union that git cannot express" (`PUSH-AUDIT.md:45-47`). It
also states that a blank `Merged` cell makes a plan unauditable and the
audit must stop and say so (`:47-50`). The scheduler-reservations audit
hit the same contradiction and recorded the correction as its D1 and F1
(`PLAN-scheduler-reservations-phase-09-push-audit.md:223-226`), so this
is the second occurrence of a master plan written before the range rule
and never resynced against it.

**The client-python claim cannot be followed.** There is no audit in
either client pull request to cite: client-python has no
`PUSH-AUDIT.md`, its `AGENTS.md` does not mention one, and the bodies of
#448 and #483 record none — #483's only use of the word "audit" is about
claim audit *events*, which is a different thing. Those two ranges are
therefore audited from here, which is what the precedent did for its own
client half (its D5, F9 and F10).

**One table defect outside the section.** Phase 6's row still reads
`In progress` with `Merged` as `—` (`:451`), and the client-python
landing phase 6 promised to record in the `client-python <sha> (#pr)`
form (`PLAN-placeable-capacity-phase-06-client-docs.md:355-357`) was
never recorded at all. Both are filled by this phase's first commit.
Note that the sha the phase 6 plan mentions, `633ad73`, is the commit
the client branch was cut *from*, not its landing; the landing is
`5eab5df` (#483).

Everything else the section says is correct as written.

## Mission and problem statement

Read the whole plan's work once more, as one body of change rather than
as seven pull requests that each passed review on their own, and find
what no per-phase review could have seen: a promise one phase made that
a later phase quietly falsified.

That is not a hypothetical risk in this plan. Phase 5 deliberately broke
a contract phase 4 had shipped one day earlier — phase 4's held-create
refusal was a 409 saying only that the booked node is not a candidate,
and phase 5 replaced it with a stage-carrying 507 where a wait would
clear it. The phase plan argues that trade and takes it knowingly. What
no reviewer of phase 5 could check is whether every page, docstring,
comment, test and OpenAPI response that described the *old* contract was
found. The precedent's equivalent sweep was "thorough where it ran,
blind to two paraphrases that do not contain the word", which left one
page calling a claim exceedance "a warning, not a refusal" four hundred
lines from its own heading "The ceiling is enforced".

## Execution

### Decisions

**D1. Ranges are per recorded merge, pooled; the accumulated diff is
refused.** `PUSH-AUDIT.md:32-50` rules it out and gives the reason:
by the time a push-audit phase runs, `develop...HEAD` is empty, so a
union-shaped range reports a clean run against an empty diff. Ten
ranges, each `<sha>^1..<sha>`:

| # | Phase | sha (PR) | Repo | Non-plan files | Non-plan insertions | Lens group |
|---|---|---|---|---|---|---|
| 1 | 0 | `ab19cf67e7` (#4822) | shakenfist | 0 | 0 | — (plan-only) |
| 2 | 1 | `d20a7d7516` (#4835) | shakenfist | 7 | 1,529 | G1 |
| 3 | 2 | `e02a35e514` (#4850) | shakenfist | 16 | 1,943 | G1 |
| 4 | 2 review | `1d1e5df2aa` (#4860) | shakenfist | 8 | 284 | G1 |
| 5 | 3 | `1e323b61fc` (#5026) | shakenfist | 28 | 8,401 | G2 |
| 6 | 4 | `c9615ab0ad` (#5154) | shakenfist | 48 | 12,954 | G2 |
| 7 | 5 | `86ff4df1c7` (#5175) | shakenfist | 24 | 2,233 | G3 |
| 8 | 6 | `4d2f2c7d0c` (#5252) | shakenfist | 17 | 1,442 | G4 |
| 9 | 2 client | `4ff8a7d` (client-python #448) | client-python | 3 | 184 | G5 |
| 10 | 6 client | `5eab5df` (client-python #483) | client-python | 21 | 1,681 | G5 |

Never `git log` a range; use `git diff <sha>^1 <sha>`, as the precedent
requires.

**D2. Phase 0 gets a one-line check, not a pass.** It is a decisions
document: two files, nothing outside `docs/plans/`. Confirm it is a
two-parent merge (`git rev-list --parents -n1`) and that the diff names
nothing outside `docs/plans/`, then record it as audited and move on.
One of ten ranges is plan-only here, against ten of thirty-one in the
precedent, so no plan-only grouping is needed beyond this.

**D3. Phase 6's `Merged` cell is a prerequisite, not bookkeeping.**
`PUSH-AUDIT.md:47-50` makes a blank cell an unauditable plan. Step `7a`
fills it with `4d2f2c7d0c` (#5252) and `client-python 5eab5df (#483)`,
sets the row to `Complete`, and corrects `:791-793` and `:564`. Until
that commit exists there is nothing for the rest of the phase to read.

**D4. Per-merge `pre-commit` and `tox` are declined — and the reason is
this window's, not the precedent's.** The precedent declined the same
thing because four months had passed and the answer was dominated by
hooks that did not exist when the early ranges landed. This window is
five weeks, 2026-11-06 to 2026-12-10, so that argument looks like it
should not transfer. It does, and the check says why: between phase 0's
merge and `develop`, `.pre-commit-config.yaml` changed in 16 commits and
gained four hooks that did not exist at phase 0 — `test-cross-node-reductions`,
`fork-exposure`, `source-size-ratchet` and `bidi-check`. Running
`pre-commit` at phase 0's merge commit therefore tests a different hook
set from the one the tree has now, five weeks or not. The
`source-size-ratchet` case is the sharpest: it was adopted mid-window
(`08aa7f513d`), so a per-range ratchet reading is meaningless for ranges
that predate it and is already enforced at the tip for the tree that
matters. What these commands answer is whether the tree passes *now*,
which step `7b` establishes once at `$TIP`.

**D5. Lens groups follow the plan's own seams, and phases 3 and 4 share
one.** G1 is the placement core and the dry run with its review round
(1, 2, 2-review: 3,756 insertions); G2 is the holds schema and lifecycle
(3, 4: 21,355 insertions, 74% of the total, and the only two ranges that
touch `protos/database.proto`); G3 is the refusal contract (5); G4 is
the client, modules and documentation (6); G5 is the client-python pair.
Phases 3 and 4 are grouped rather than split despite their size because
the holds arithmetic invariant — a hold charges its node its full size
for its whole life, so consumption moves room between the used and held
counters without changing their sum — is stated in phase 4 and
implemented across both. A reader given only one of them cannot check
it.

**D6. The cross-phase lens gets named targets, not a general
instruction.** It enumerates every capability token, refusal stage,
metric and config option the plan introduced and asks, for each, which
phase promised it and which phase changed it. Four concrete targets,
from the plan's own record:

- the phase 4 → phase 5 refusal contract change (409 → stage-carrying
  507), including the OpenAPI response list and
  `docs/operator_guide/capacity_refusals.md`;
- `capacity_held`, minted by phase 4 and split out of
  `TRANSIENT_CAPACITY_STAGES` — check both halves agree;
- the `claim-shape-holds` capability: phase 3 advertised none, phase 4
  advertised it, phase 6 built the client that reads it. The
  precedent's motivating defect was a capability shipped with no
  consumer and its mirror a capability advertised and never read, so
  confirm this one is genuinely closed rather than assuming phase 6
  closed it;
- held room in the published ledger: `cpu_held`, `ram_held_mb` and
  `disk_held_gb` are appended to the client's `CAPACITY_SIMPLE_KEYS`
  but published by the server between `cpu_committed` and
  `cpu_available`. That divergence is deliberate (phase 6's `D7`);
  check nothing has since re-sorted either side.

**D7. A fixed `$TIP`, and no finding survives without being confirmed
at it.** Quote the line with its `file:line` at `$TIP` or record the
finding as already fixed. Without this an audit of five-week-old ranges
reports defects that later phases repaired.

**D8. Findings are graded blocking or advisory before anything is
fixed.** Blocking findings land in a second pull request before the
phase closes; advisory ones become issues or Future work entries; a
declined finding is explained in writing. The phase is not complete
until every finding has a disposition.

**D9. Findings already recorded are read, not rediscovered.** The
master plan's Future work (`:906-956`) already carries the
`book_claim_holds` deadlock (#5139, open), the preflight redirect stage
asymmetry, lame-duck and evacuate (#1364), `G2` holders adopting holds,
gang create, the `ucs-lab-*` owner, the disk ledger in the pre-filter
and affinity across a set's own members. "Bugs fixed during this work"
(`:957-982`) records the JSON-string vCPU/memory 500, which still 500s
on create. Open issues #5251 (client version table), #5139 and #5112
(extract `mariadb_capacity.py`) are live. Each is a finding this audit
would otherwise refile; cite them instead.

**D10. No client-python `PUSH-AUDIT.md` is written.** The precedent
declined it (its D5, F10) and that holds: writing one is a change to
another repository's conventions, which is not this phase's to make.
G5 audits the two client ranges from here against the
`plan-push-audit-phase` floor checklist (`PLAN-TEMPLATE.md:126`).

### Steps

Steps `7c` to `7k` are independent of each other and all depend on
`7b`; run them in parallel once `7b` is in.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 7a | low | sonnet | none | **The close-out and the two corrections.** Done in the planning commit, not by a sub-agent. In `PLAN-placeable-capacity.md`: set phase 6's row (`:451`) to `Complete` and its `Merged` cell to `` `4d2f2c7d0c` (#5252); client-python `5eab5df` (#483) ``; rewrite `:791-793` to the per-merge range rule and strike the "audited in their own pull requests and cited here" sentence, replacing it with the fact that there is no such audit and these ranges are audited here; fix `:564`'s "whole plan's diff". Update `docs/plans/index.md:129`'s status and `6 of 8` count. Do not touch `order.yml`. |
| 7b | medium | sonnet | none | **Wave 1 at `$TIP`, and the mechanical sweep per range.** Set `$TIP` to the branch head and record it. Run once at `$TIP`, each under `timeout 2400`: `pre-commit run --all-files`; `tox`; `tools/mermaid-lint.sh` reading its exit status directly rather than through a pipe; and `tox -e genprotos && git diff --exit-code shakenfist/protos`, which matters because ranges 5 and 6 change `protos/database.proto`. Then run `PUSH-AUDIT.md`'s wave 1 greps and wave 2 mechanical sweep once per range, using `git diff <sha>^1 <sha>` and never `git log`. Range 1 gets D2's one-line check only. Report per range, pooled. |
| 7c | medium | sonnet | none | **Style lens, all ranges.** `PUSH-AUDIT.md`'s style questions over G1–G5. Single quotes except docstrings, no triple single quotes, 120-column wrap, no trailing whitespace; and the `comment-proportion` rule — comments state what the code cannot, history only as a lesson. Report `file:line` at `$TIP`, confirmed per D7. |
| 7d | high | opus | none | **Code quality, G1** (ranges 2, 3, 4: `d20a7d7516`, `e02a35e514`, `1d1e5df2aa`). The set-placement core extracted in phase 1 and the dry run built on it in phase 2, plus phase 2's review round. The question this group answers: phase 1 generalised the single-instance pipeline to a multiset of requested shapes, and phase 2 made it answerable without placing anything — check the dry run cannot mutate ledger state on any path, and that the review round's fixes did not reintroduce what phase 1 removed. |
| 7e | high | opus | none | **Code quality, G2** (ranges 5, 6: `1e323b61fc`, `c9615ab0ad`). The heavy group: 21,355 insertions, both proto-changing. Read `D5` above for why they are one group. Check the holds arithmetic invariant holds on every path — consumption, a held instance's delete, release, displacement, and the reconciler — and that the node guard for a consuming create really does lose its request term because the room is already booked. Read phase 4's `F1` and the master plan's `S1`. #5139 (`book_claim_holds` giving up after four InnoDB deadlocks) is a known open issue: confirm it, do not refile it. |
| 7f | high | opus | none | **Code quality, G3 and G4** (ranges 7, 8: `86ff4df1c7`, `4d2f2c7d0c`). The refusal contract and the client/modules/docs phase. The specific question: phase 5 plumbed the per-node dropping reason out of `find_candidates()` so a refusal can name the stage that dropped the node. Check every filter stage sets it, that none reports a stage it cannot know, and that the `Retry-After` is only present where a wait would in fact clear the refusal. |
| 7g | medium | sonnet | none | **Tests lens, all ranges.** Per `PUSH-AUDIT.md`'s 2b questions. Pay attention to tests that assert a mock rather than behaviour, and to the live-MariaDB tests — these run `--serial` locally against docker `mariadb:10.11` or they stomp each other. Where a test claims to prove a guard, say whether it would actually fail if the guard were removed; do not run a mutation sweep here, just flag the candidates for `7l`. |
| 7h | medium | sonnet | none | **Documentation lens, all ranges.** 2c questions. The plan touched `docs/operator_guide/capacity_refusals.md`, `docs/operator_guide/scheduler.md`, `docs/operator_guide/database.md`, `docs/user_guide/placement.md`, `docs/user_guide/affinity.md`, `docs/user_guide/ansible.md` and `docs/developer_guide/api_reference/admin.md`. Check `mkdocs` emits no new warnings and that every page the plan added is in both `mkdocs.yml` and `mkdocs.yml.tmpl`. Do not re-review plan files as documentation. |
| 7i | high | opus | none | **Security lens, all ranges.** 2d questions. Concretely: a hold is booked against a namespace's claim, so check the authorisation on every hold verb, including against a body-override attack — the precedent found that class and found it closed in three places, so check the same shape here. Check that a hold cannot be booked, read or released across namespaces, and that a refusal caused by another namespace's hold discloses nothing about that namespace. |
| 7j | high | opus | none | **The cross-phase lens.** The reason this phase exists. Work D6's four named targets, then enumerate every capability token, refusal stage, metric and config option the plan introduced and ask of each which phase promised it and which changed it. The phase 4 → 5 contract change is the one most likely to have left stale prose behind, and a keyword sweep is known to be the wrong instrument — search for paraphrases, not for the word. |
| 7k | high | opus | none | **The client-python seam lens** (ranges 9, 10: `4ff8a7d` #448, `5eab5df` #483, in `/home/mikal/src/shakenfist/client-python`). Audit these from here per D10. The seam question from `PUSH-AUDIT.md:184`: each repository's tests mock the other, so a contract can be wrong in both and green in both. Check the hold verbs' URLs, bodies and field names against the server's handlers, the capability probe against what the server advertises, and the integer coercion in the CLI shape parser against the server's types — a CLI string `'4'` where the server types an integer is a 400 no test on either side would catch. |
| 7l | high | — | none | **Triage and disposition.** The management session, not a sub-agent. Pool every finding, confirm each at `$TIP` per D7, grade it blocking or advisory per D8, and dispose of it: blocking findings into a second pull request, advisory ones into issues or Future work, declined ones explained in writing. Then close the phase and the plan. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| A lens reports a defect a later phase already fixed | D7's fixed `$TIP` and the quoted-line requirement. `7l` rejects any finding without a confirmed `$TIP` quote. |
| G2's 21,355 insertions exceed what one sub-agent reads carefully, and it skims | The brief names the one invariant to check rather than asking for a general review. If `7e` comes back without specific `file:line` evidence on every path named, it is re-run rather than accepted — a general reassurance about a 21k-insertion range is the shape of a skim. |
| The cross-phase lens repeats the precedent's failure and sweeps for a keyword | D6 names four targets and says explicitly to search for paraphrases. `7l` spot-checks `7j` by picking one target and re-deriving it independently. |
| Findings are refiled that are already tracked | D9 lists them with their issue numbers. `7l` checks each finding against that list before filing. |
| The client ranges are audited shallowly because they are in another repository | `7k` is high effort on opus and has the seam question as its subject rather than as an afterthought. |

## Definition of done

Each item is falsifiable.

- `PLAN-placeable-capacity.md:451` reads `Complete` and its `Merged`
  cell names both `4d2f2c7d0c` (#5252) and `client-python 5eab5df`
  (#483). `grep -c '—' ` over the `Merged` column returns 1, the push
  audit's own row.
- No sentence in `PLAN-placeable-capacity.md` describes the audit range
  as accumulated, cumulative, or the whole plan's diff:
  `grep -n 'accumulated diff\|whole plan.s diff' docs/plans/PLAN-placeable-capacity.md`
  returns nothing.
- `docs/plans/index.md:129` reads `Complete` and `8 of 8` once `7l`
  closes the phase.
- Ten ranges are recorded as audited, each with the commands run
  against it and its findings, including range 1's D2 one-line check
  and the two client-python ranges.
- `pre-commit run --all-files` exits 0 at `$TIP`; `tox` passes;
  `tools/mermaid-lint.sh` exits 0; `tox -e genprotos` leaves
  `git diff --exit-code shakenfist/protos` clean.
- Every finding has a written disposition: a commit in the findings
  pull request, an issue number, a Future work entry, or a recorded
  decline with its reason.
- No finding in the final record lacks a `file:line` confirmed at
  `$TIP`.
- The four D6 targets each have an explicit verdict, including the
  negative ones.

## Future work

Nothing is deferred by this phase at planning time. Anything the audit
finds and grades advisory lands in the master plan's Future work or as
an issue, per D8, and is listed here by `7l` before the phase closes.

## Back brief

Before executing any step of this plan, please back brief the operator
as to your understanding of the plan and how the work you intend to do
aligns with that plan.

One gate beyond the usual back brief: **`7l` presents its grading of
blocking versus advisory before any fix is written.** Which findings
block the phase is the decision most expensive to get wrong in either
direction — a fix written for an advisory finding is wasted work, and
an advisory grading on a real defect closes the plan over the top of it.
