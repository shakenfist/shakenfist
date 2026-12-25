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
is the second occurrence. The master plan was faithful to the
instruction it was given: `AGENTS.md` said the audit runs "over the
accumulated diff of all of that plan's phases", and the canonical
`plan-push-audit-phase` shared block (v5, `PLAN-TEMPLATE.md`, a do-not-edit
copy of shakenfist/development) still says "the accumulated diff of every
phase in the plan against the default branch". `AGENTS.md` is corrected
here to the per-merge rule; the shared block is tracked at
shakenfist/development#611.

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
(3, 4: 21,355 insertions, 70% of the total, and the only two ranges that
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
`plan-push-audit-phase` floor checklist (the `plan-push-audit-phase v5`
block in `PLAN-TEMPLATE.md`, its list for a repository with no
`PUSH-AUDIT.md`). The "audited there and cited here" rule is itself the
defect: `PUSH-AUDIT.md` and the shared block both carried it. `PUSH-AUDIT.md`
is amended here to say a cited audit must exist or the range is audited
from this repository, and the shared block is tracked at
shakenfist/development#611.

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
  audit's own row. **That count is the state this phase's own planning
  commit leaves, not the state it ends in**: the master plan's `Merged`
  column convention says in terms that "the push-audit row's `Merged`
  cell is filled, and its status moved to `Complete`, by the findings
  pull request, since an audit cannot record its own merge", so once
  that pull request has landed the count is 0 and every row names a
  commit. The two statements were read as contradicting each other
  once; they do not, and the convention is the one that governs.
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

## Audit record

Run on 2026-12-22 (AEDT) at `$TIP` `2b12f44db8`, the branch head when the
lenses ran. Every finding below was confirmed at that commit, per `D7`;
findings the lenses raised which no longer read as described at `$TIP`
were dropped and are not listed.

### Wave 1, once at `$TIP`

Per `D4` these answer whether the tree passes now, not what each range
passed at its own merge.

| Command | Result |
|---|---|
| `pre-commit run --all-files` | exit 0, every hook passed |
| `tox` (`py3`, `flake8`, `cover`) | exit 0; 10,512 tests, 10,170 passed, 0 failed, 73% coverage, 299s |
| `tools/mermaid-lint.sh`, status read directly | exit 0 |
| `tox -e genprotos` then `git diff --exit-code shakenfist/protos` | exit 0 and exit 0; regeneration leaves no diff |

The suite ran under `ulimit -v 8000000` and never approached the cap.

### The ten ranges

Each range was read as `git diff <sha>^1 <sha>`; `git log` was not used
on any of them. The greps are `PUSH-AUDIT.md`'s wave-1 style set and its
wave-2 opening mechanical sweep.

| # | Phase | sha | Repo | Mechanical hits | New `def test_` |
|---|-------|-----|------|-----------------|-----------------|
| 1 | 0 | `ab19cf67e7` | shakenfist | `D2` check only: two parents, nothing outside `docs/plans/` | — |
| 2 | 1 | `d20a7d7516` | shakenfist | one TODO, since removed by `f3e0750af6` | 23 |
| 3 | 2 | `e02a35e514` | shakenfist | none | 43 |
| 4 | 2 review | `1d1e5df2aa` | shakenfist | none | 5 |
| 5 | 3 | `1e323b61fc` | shakenfist | one >120 column line, one triple-quote | 241 |
| 6 | 4 | `c9615ab0ad` | shakenfist | one >120 column line | 333 |
| 7 | 5 | `86ff4df1c7` | shakenfist | none | 37 |
| 8 | 6 | `4d2f2c7d0c` | shakenfist | none | 45 |
| 9 | 2 client | `4ff8a7d` (#448) | client-python | none | 6 |
| 10 | 6 client | `5eab5df` (#483) | client-python | 34 `print(`, all `click` CLI output | 60 |

No range anywhere produced a hit for `etcd`, an untagged
`mariadb.get_all_*(`, a new `# noqa` / `# type: ignore` /
`pragma: no cover`, or `subprocess.` / `os.system` / `shell=True`. Both
>120-column hits are the generated `DESCRIPTOR` line in
`shakenfist/protos/database_pb2.py:28`, which is 98,936 characters of
regenerated output.

### The four `D6` targets

| Target | Verdict |
|---|---|
| The phase 4 → 5 refusal contract | **Fails.** One stale paraphrase survives server-side (`B4`) and one client-side (`A19`). Every other surface resynced: the OpenAPI response list, the capability comment, `scheduler.md`, `subsystem_internals.md`, the holds `POST` responses, the client docstring, and both transient readers. |
| `capacity_held` and `TRANSIENT_CAPACITY_STAGES` | **Passes.** The stage is in neither classified set, `constants.py:338-354` says why, `TRANSIENT_CAPACITY_STAGES` names the exclusion in its own `capacity_guard` entry, transience is derived through one classifier, and the literal is pinned by `tests/external_api/test_capacity_error.py:300`. |
| The `claim-shape-holds` capability | **Passes, re-derived rather than assumed.** Advertised at `external_api/app.py:542`, read byte-identically at `client-python apiclient.py:1386`, `:3013`, `:3065`, `:3091`, with whole-token matching rather than substring; a third consumer turns the client's refusal into a named Ansible failure. Phase 3 really did advertise nothing: its range touches no `external_api/app.py`. |
| Held room in the published ledger | **Passes.** Server publishes `cpu_held` (`scheduler.py:1096`), `ram_held_mb` (`:1141`) and `disk_held_gb` (`:1180`) between the committed and available figures; the client still appends the trio last, with the divergence explained at `node.py:205-209` and pinned by a test asserting the first 24 keys and the trio separately. All three render in pretty output. |

### What crosses the repository boundary

Twenty-eight values cross between this repository and client-python on
this surface. Every one matches character for character, including the
`memory` (request) against `memory_mb` (response) asymmetry, and the CLI
shape parser coerces with `int(value)` at `client_python util.py:236`, so
the string-for-integer defect the phase went looking for is absent. What
is true instead is that **no crossing value is read from a real peer
message anywhere**: both sides are pinned by fixtures, and the functional
lane that could cover them does not reach this surface (`A1`).

### Blocking findings

All five are tracked as issues (`B1` #5389, `B2` #5390, `B3` #5391,
`B4` #5392, `B5` #5393) and go to one follow-up pull request, which records this phase's
merge commit and marks the plan `Complete`. None is fixed here: an audit
that edits the code it audits cannot be read as a record of what it
found.

**Disposition, written by that pull request.** `B1` to `B4` are fixed in
it. `B5` is not, and is not refiled: it was fixed independently as
#5406 (merge `07c6b5f284`) the day after this record was written, with
tests in `shakenfist/tests/test_ansible_sf_claim.py` -- checked against
the code and the merge rather than against the issue's state, because
this ecosystem has issues that read closed and measured still broken.
Four fixes, not five.

Two things the fixes settled that this record could not. The first is
that `B1` and `B2` are one defect class seen from two ends: both are a
place where held room is charged twice over, once by the pre-filter
against a create that already owns it and once by the held fold against
an instance the usage fold has stopped counting. The second is that
`B1`'s fix needs a seam this audit did not name -- the pre-filter has to
resolve the namespace's bookings itself, because
`place_on_candidates()` resolves them only over the list the pre-filter
hands it, so the exemption cannot be added where the finding was
written. That resolution is confined to the two stages the guard's own
consuming clause exempts; affinity runs after them and exempts nothing,
so the 409 a booked node failing a hard constraint earns is unchanged.

**`B1`. The scheduler pre-filter never received the consuming
exemption, so a hold does not defend its own node.** Found independently
by the G2 and the G3/G4 lenses, from the ledger arithmetic and from the
`Retry-After` inventory respectively, and re-derived here.

Phase 3 put `committed + held + request <= limit` into the pre-filter so
that it would agree with the node guard (`scheduler.py:1379-1381` for
vCPUs, `:1484` for memory). Phase 4 then removed the request term from
the guard for a *consuming* create and left the pre-filter alone. The
guard's own docstring states what that omission is for
(`mariadb.py:29966-29973`):

> that omission is the whole promise a hold makes: the node its holder
> reserved cannot refuse the create it reserved for. A node booked
> exactly to its limit is the normal state for such a create, so
> charging the request here would report all three dimensions as
> exceeded on every one of them.

The pre-filter charges exactly that. `find_candidates()`
(`scheduler.py:1615`) takes no namespace and no hold, and
`best_fit_holds()` resolves bookings only *over* the candidate list
(`instance.py:467-493`) while `hold_ordered_candidates()` merely
reorders it, so a node the pre-filter dropped is never a candidate and
its booking is never seen. Whenever a node's free room sits between one
and two times the request — the state a hold is *for* — the holder's own
create is refused on the node it reserved.

Phase 5 then made that refusal worse rather than causing it. Before it,
the drop was a non-transient 409. Phase 5 publishes a drop at a
transient stage as a transient 507 with `Retry-After: 15`
(`external_api/instance.py:909-916`), reasoning that such a drop is "a
momentary shortage on one node". For a holder's own create the shortage
is its own unconsumed booking, held deliberately, and no wait clears it
— which is the promise `constants.py:383-394` forbids in terms:

> Keeping the three apart keeps this entry honest: either of the others,
> inheriting it, would promise a retry that can never succeed.

`docs/operator_guide/scheduler.md:1019-1022` states the opposite of the
behaviour. The named agreement test
(`tests/test_mariadb_capacity_admission.py:3687`) proves the two sides
agree, but every one of its cases is an unheld create.

**This is latent rather than live.** It fires only once a namespace
actually books a hold, and holds became bookable with phase 4 on
2026-12-01. Issue #5138 is the same 507 signature on `sfcbr` but is
dated 2026-11-29, when held room was still zero everywhere, so that
occurrence has a different cause and is cited here rather than
reattributed.

**`B2`. `_RECONCILE_HELD_SQL` has no deleted-instance filter.**
`_RECONCILE_USAGE_SQL` excludes instances whose state is `deleted` with
a `LEFT JOIN object_states` and
`AND (s.state_value IS NULL OR s.state_value != 'deleted')`
(`mariadb.py:27910-27938`). The held fold (`:28234-28261`) joins
`instances` with no such term. A hold naming a deleted-but-not-yet-reaped
instance therefore contributes nothing to `used_*` while its request is
still netted out of `held_*`, so the node under-charges the booking and
can admit another namespace into it. `instance.py:2535-2543` relies on
the opposite, which is true of `used_*` and false of `held_*`.

**`B3`. `hard_delete()`'s hold backstop cannot release a hold in the
cases it exists for.** The comment above the call lists them — "node row
gone, placement lost, or a partial earlier delete" — and asserts "A
double release is a no-op: with no reference rows left there is nothing
to release" (`instance.py:2629-2641`). Those are exactly the cases where
`_instance_location_nodes()` is empty, and `_probe_release_rows()` then
returns `_ReleaseProbe(nodes=[], claim_uuid=None, holds=[])`
(`mariadb.py:30763-30767`) having released nothing. The hold keeps
`instance_uuid` set and keeps charging its node, while
`_read_departing_node_holds` filters on `instance_uuid IS NULL`
(`mariadb.py:28441-28442`), so it can be neither consumed nor re-placed.
The comment states a guarantee the code does not provide.

**`B4`. `docs/operator_guide/capacity_refusals.md:314-316` states phase
4's superseded contract, and its own page contradicts it.** The passage
reads:

> A create which names a hold with the `hold` parameter and cannot use
> it is not this refusal. It is a `404` or a `409` with a `reason` key.

`:392-400` gives the current answer, a transient 507 naming the filter
stage, as the first of two. `git blame -L 313,317` dates the stale text
to `45cf7fdebbb`, an ancestor of phase 4's merge, and phase 5 did not
touch it. The sentence contains none of `507`, `stage`, `transient` or
`Retry-After`, so a keyword sweep could not have found it — which is the
precedent's failure mode exactly, and the reason this lens was told to
read pages rather than grep them.

**`B5`. `sf_claim` never catches `IncapableException`.** It is not an
`APIException` subclass (`client-python apiclient.py:52` against `:69`),
and all three hold verbs raise it against a server without
`claim-shape-holds`. `sf_claim.py` catches only `APIException`
descendants, so a current client against an older server exits with a
Python traceback and loses its accumulated `log`.
`sf_network.py:138` and `sf_instance.py:1734` both handle it; `sf_claim`
is the outlier.

### Advisory findings

Each is an issue, a Future work entry, or a recorded decline. None
blocks the phase.

**`A1`. The plan's surface has no functional coverage at all.** Three
lenses found this independently. Nothing in
`shakenfist/deploy/shakenfist_ci/cluster_ci_tests` calls `POST
/placement`, the hold verbs, `hold=` on create, the `capacity_held` 507
or the held ledger figures; the plan's only change to that tree in seven
phases is one docstring in `test_saturation.py`, and
`cluster_ci_tests/test_placement.py` predates the plan and tests
ordinary placement. The master plan's success criteria ask that the work
be reasoned about against a running cluster. Graded advisory on
Michael's decision of 2026-12-22: building that lane is a body of work
closer to a phase than to a push-audit fix, and the unit and
live-MariaDB coverage beneath it is deep. Filed as #5387 and carried in
the master plan's Future work.

**`A2`. The dry run's docstring overclaims.**
`external_api/placement.py:21-26` says "It publishes no events of its
own" and names the token-use audit as "The one event a query does
cause". `Scheduler.__init__` refreshes metrics unconditionally
(`scheduler.py:1219`), and `get_active_node_metrics()` writes a node
audit event per stale, empty or unreadable row (`scheduler.py:608`,
`:623`, `:633`). The substantive promise holds — those events are
addressed to `Node` objects, the create path triggers the same refresh,
and nothing is written against a tenant's instance — so this is a
documentation defect, not a behavioural one. `placement.py:18-20`
("writes nothing. No instance row, no capacity counter, no claim") is
true as written, and the dry run reaches no ledger write on any of the
paths the G1 lens followed.

**`A3`. A second `Scheduler` singleton with its own cache.**
`placement.py:64` duplicates the lazy global at `instance.py:80`, so a
worker holds two independent metrics caches and a query can neither use
nor warm the create path's. With `SCHEDULER_CACHE_TIMEOUT` defaulting to
5 (`config.py:771-772`), a query more than once per five seconds per
worker triggers a full refresh: one active-node scan plus one
`get_node_metrics` per node (`scheduler.py:591-595`), reachable by any
caller with `scope(verb='read')`. A single `get_scheduler()` is the fix;
`node_inst_netdesc_op.py:200` builds a third one per operation.

**`A4`. A vacuous assertion.**
`tests/test_mariadb_capacity_holds.py:402-404` builds `reads_before`
from `router.transactional[:1]` filtered to `SELECT`, three lines after
asserting that same element starts with `UPDATE namespace_claims`, so
the list is always empty. The test's named invariant is still carried by
that earlier assertion; the last three lines are dead weight rather than
a hole, which is why this is advisory and not blocking.

**`A5`. Bare plan-decision citations in code**, forbidden by
`plan-references-in-code` and not even naming their plan: `(D14)` at
`namespace_claim.py:795`, `external_api/validation.py:427`,
`mariadb.py:30982` and `tests/test_external_api.py:2377`; `D9` at
`mariadb.py:29834`; `D6` at `tests/test_scheduler.py:4750`. A sweep of
every range's added lines confirms they entered in exactly two,
`d20a7d7516` and `c9615ab0ad`. Pre-existing citations elsewhere are
backlog, not findings against these ranges. The `PLAN-grpc-bounded-replies.md`
link at `mariadb.py:28621` is permitted: it marks a deliberate gap whose
lifting is planned.

**`A6`. Comments narrating their own review rounds**, against
`comment-proportion`, which asks that history live in the commit
message: "review round two, item 1" at
`external_api/validation.py:426`, `tests/mock_mariadb.py:72`,
`tests/test_external_api.py:2383`, `tests/external_api/test_claims.py:1640`
and `tests/test_mariadb_capacity_holds_live.py:883`; and "used to"
narration at `scheduler.py:132`, `:183`, `:1576`, `:2161` and
`mariadb.py:701`.

**`A7`. Two stale comments describing disclosures that are now
closed.** `scheduler.py:727-731` says a `different namespace` affinity
skip names the foreign namespace on "the caller's own instance"; that
detail now leaves under `figures=` (`scheduler.py:2128-2131`), which
`_publish_decision` routes to the node's admin-only log. Same class as
`B4`, found by a different lens.

**`A8`. `ARCHITECTURE.md` does not reflect the plan's shape changes.**
It describes admission only as "a guarded capacity claim against
`scheduler_node_capacity`" (`:192-228`) and says nothing of shape holds,
the `namespace_claim_holds` table, the five hold RPCs or the dry run.
The detail correctly lives in `scheduler.md` and `database.md`; what is
owed is the pointer.

**`A9`-`A15`, smaller code findings.** The affinity tier narrowing drops
candidates with no stage label (`scheduler.py:2167`), so the commonest
affinity-caused hold refusal reports `error_stage: None`.
`auth.py:2367-2369` hardcodes `NODE_DENIAL_STAGE` rather than reading the
reply's stage — sound today, unasserted. `_integer` at
`placement.py:102-115` is a verbatim copy of `auth.py:2471-2483`.
`placement.py:157` sums `disk_spec` non-strictly where the create path
uses `strict=True`, so a malformed size is a silent 0 GB to a query and a
raise on a create. The negative-size guard `_integer` applies at
`placement.py:113` has no `disk_spec` equivalent. `placement.py` is a new
module with no annotations and no `tox.ini` mypy entry. `_refusal_with_fields`
(`external_api/instance.py:870-899`) argues in its own docstring against a
second copy, and the same commit writes a fourth at `auth.py:2465-2469`.

**`A16`-`A18`, client and collection.** `_apply_hold_plan` reports
`changed=True` when every release 404s as already gone
(`sf_claim.py:768`). `client-python node.py:533` prints `left_node` as a
raw UUID while the overbooked branch nine lines below maps through
`names`. `base.py:288` reads `d.get('exceeded')` where `:351` indexes the
same dicts.

**`A19`-`A21`, documentation.** `client-python
docs/namespace-claims.md:227-234` tells a reader to "wait for capacity to
be released" on a 507, which is wrong advice for the two non-transient
forms. `capacity_refusals.md:308` places `capacity_refusal_is_transient()`
in `external_api/base.py`; it is defined only in `constants.py:414`.
`client-python docs/cluster-capacity.md:280` documents overbooked
dimensions as `cpus, disk` where the server emits `cpus, memory_mb,
disk_gb`, and `:277` shows a node name where the code prints a UUID.
`client-python node.py:205` claims to list "Every per_node key" and omits
`ram_measured`.

**`A22`. Zero-sized holds are bookable without bound.** `_claim_limit`
accepts `0` (`auth.py:2478-2482`) and nothing caps holds per claim, so
rows that charge nothing accumulate 64 at a time. Admin-only, hence low.

**`A23`. The hold refusal vocabulary has no reader.** `consumed`,
`displaced`, `too_small`, `node_not_a_candidate`, `hold`,
`hold_retained`, `stage` and `dimensions` are documented in the client
and parsed by nothing; only `transient` and `Retry-After` have a real
reader. A renamed token breaks no test anywhere.

**`A24`. `mariadb.py` is 35,430 lines**, +3,730 across ranges 5 and 6.
Neither range could have raised `tools/source-size-baseline`, which did
not exist at either merge, so the current entry records the post-growth
figure and the stated reason is owed rather than withheld. #5112 tracks
extracting `mariadb_capacity.py`. `sf_claim.py` went 471 to 1,049 lines;
its pure hold-planning functions are a clean seam.

### Declined

`_RECONCILE_HELD_SQL = sa.text('''` at `mariadb.py:28234` breaks the
no-triple-single-quotes rule, and is declined as a finding against these
ranges: `mariadb.py` has used `'''` for SQL since long before this plan,
with 19 such sites at `$TIP`. One new instance following an established
file convention is not this audit's to re-litigate; changing the
convention is a sweep of its own.

The 34 `print(` calls in range 10 are declined for the same reason: they
are `click` CLI output in files that already hold 174 such calls.

The gRPC hold RPCs carry no authorisation of their own, which is the
sf-database tier's posture for all of its methods rather than anything
these ranges changed. Recorded so the holds surface is not later assumed
to be defended there; the fix belongs to the mTLS work.

### Security: no blocking finding

Stated as verdicts, with the mechanism named, because a clean security
result is worth as much as a defect and is easier to assert than to
check.

- **Authorisation on every hold verb.** All three REST hold verbs carry
  `caller_is_admin`, `requires_namespace_ownership`, `arg_is_namespace`,
  `arg_is_claim_ref` and `log_token_use` (`auth.py:3067-3071`,
  `:3127-3131`, `:3170-3173`). `caller_is_admin` is not "namespace ==
  system": `caller_has_admin_rights()` (`base.py:675-694`) also requires
  the `ADMIN` scope, so an admin-namespace key with a narrow scope
  reaches nothing.
- **The body-override shape**, which the precedent found and found
  closed in three places, is closed here too. Only two surfaces take a
  namespace from a body: `POST /instances` gates it with
  `namespace_is_trusted()` (`external_api/instance.py:1138`), and `POST
  /placement` cannot be overridden at all, because `_expand()` is called
  with `request_namespace()` (`placement.py:329`) and a per-shape
  `namespace` key is refused by the unknown-key check against
  `SHAPESPEC_SCHEMA`. The three hold verbs take namespace from the path.
- **Cross-namespace isolation holds in SQL, not only in decorators.**
  Four independent predicates were read: `arg_is_claim_ref` answers a
  foreign claim with the same 404 as a missing one, so the URL discloses
  nothing; named consumption resolves through namespace-scoped claims;
  automatic consumption predicates on the namespace's active claim; and
  release deletes only uuids its namespace-scoped read returned.
- **Disclosure through refusal is the plan's strongest work.**
  `PUBLISHED_DIMENSION_FIELDS` (`base.py:259`) deliberately omits `held`
  and `exceeded`, so a caller is never told how much is booked. The
  tenant's event log carries only `candidates_refused`, `failing_stages`
  and the caller's own claim; per-candidate figures go to the node's
  admin-only log. `capacity_held` carries no `Retry-After`, and the
  header's value is a fixed constant, so it cannot encode another
  tenant's release horizon. A hostile caller learns that *some* other
  namespace has booked the room and that retrying is pointless, which is
  what it must know in order not to retry, and nothing identifies the
  holder.
- No SQL injection: the two f-string statements the ranges add are DDL
  over module constants, and `_RECONCILE_HELD_SQL` is a static string
  with its one parameter bound as a dict. No `subprocess`, `os.system`,
  `shell=True`, `open()` or archive handling is added anywhere, so
  `path-traversal-review` has no candidates. Lock ordering is documented
  *and* enumerated per function by
  `tests/test_mariadb_transaction_ordering.py`, so a reordering fails a
  test rather than only violating a comment.

### Execution notes

- Run on 2026-12-22 (AEDT). `7a` landed in this phase's planning commit,
  as its row says. `7b` ran alone; `7c` to `7k` then ran in parallel on
  Michael's decision, which is the plan's own wording — they are
  read-only and cannot collide.
- Steps `7c` to `7k` were told not to run `pre-commit`, `tox` or any
  build, because nine agents shared one worktree. `7h` built mkdocs into
  its scratch directory for the same reason. `7b` established wave 1
  alone, beforehand, which is what `D4` asks for anyway.
- `D7` did real work. Several hits the lenses raised were no longer
  present at `$TIP` and were dropped, among them range 2's only TODO,
  removed by `f3e0750af6`.
- One lens cited `instance.py:1773-1783` for the transient hold refusal;
  the code is in `external_api/instance.py`, and the citation in `B1`
  above is to the verified location. Reported because a plausible-looking
  `file:line` that does not resolve is the failure this phase's own `D7`
  exists to catch, and it was caught by checking rather than by reading.
- The risk table asked `7l` to re-derive one of `D6`'s targets
  independently. Target 1 was re-derived here with
  `git blame -L 313,317 docs/operator_guide/capacity_refusals.md` and
  `git merge-base --is-ancestor 45cf7fdebbb c9615ab0ad`, confirming the
  stale passage is phase 4's and untouched by phase 5.
- `B1` was checked against #5138, whose 507 signature matches. It is a
  different cause: that occurrence is dated 2026-11-29, when held room
  was still zero on every node because holds did not become bookable
  until phase 4 merged on 2026-12-01. Cited, not reattributed.
- `A1`'s grading was Michael's, on 2026-12-22, as was the decision to
  carry all five blocking findings into a follow-up pull request rather
  than fixing any of them here.
- One Definition-of-done check was unsatisfiable as written. It greps
  the master plan for `accumulated diff`, which the planning commit's own
  correction had to use in order to name the rule it refuses. The
  correction was reworded to say "a union of every phase's changes"
  instead, so the grep stays a canary rather than being relaxed to
  accommodate the sentence that proves the point.
- The plan's Definition of done says `7l` sets `docs/plans/index.md` to
  `Complete` and `8 of 8`. Here the count moves to `7 of 8`, the only
  value `tools/check-plan-status.py` accepts while phase 7 reads
  `In progress`, and the status stays put, because `D8` holds the phase
  open until the blocking findings are disposed of. The follow-up pull
  request moves the count to `8 of 8` and the status to `Complete`, and
  records this phase's merge commit.

## Future work

Deferred by this phase, each with its disposition recorded in the audit
record above:

- **The functional-coverage gap (`A1`).** Issue #5387, and an entry in
  the master plan's Future work. It is the largest thing the audit found
  that is not a defect: the surface is correct today and nothing would
  notice if it stopped being.
- **The five blocking findings (`B1` to `B5`).** One follow-up pull
  request, which records this phase's merge commit and moves the plan to
  `Complete`. Landed as four fixes: see the disposition under Blocking
  findings for why `B5` is not among them.
- **The advisory code and documentation findings (`A2` to `A24`).**
  Entries in the master plan's Future work, which `D8` allows in place
  of an issue each. Several are one sweep rather than one fix: the
  plan-decision citations (`A5`), the review-round comments (`A6`) and
  the client documentation (`A19` to `A21`) are three sweeps between
  them, and filing twenty-three issues for them would bury the five that
  matter.
- **The triple-quote convention in `mariadb.py`** is declined as a
  finding and left as a question: either SQL literals in that file are
  exempted in writing, or all 19 are swept. Not this phase's to choose.

## Back brief

Before executing any step of this plan, please back brief the operator
as to your understanding of the plan and how the work you intend to do
aligns with that plan.

One gate beyond the usual back brief: **`7l` presents its grading of
blocking versus advisory before any fix is written.** Which findings
block the phase is the decision most expensive to get wrong in either
direction — a fix written for an advisory finding is wasted work, and
an advisory grading on a real defect closes the plan over the top of it.
