# Consistency audit compliance -- phase 6: push audit

Phase 6 of [PLAN-consistency-audit.md](/components/kerbside/plans/PLAN-consistency-audit/).
Runs `PUSH-AUDIT.md` over the accumulated work of phases 1 to 5,
and records the result. It is the last phase of the plan.

## Planning effort

Planned at high effort in the management session on
2026-11-04, revised at high effort on 2026-11-25 after
sitting unpushed for three weeks, and refreshed on 2026-12-18
after sitting unpushed for three weeks more. The 2026-11-25
revision is recorded in *What the re-survey found* and
changed two decisions and three step briefs; the plan's
shape, audit range and mechanical-per-merge,
judgment-over-the-union split all survived it unchanged, and
survived the refresh unchanged as well. The refresh is
recorded in *What the refresh found* and changes one decision
and one step brief, both for the same reason: the audit's
failing checks are not the ones they were. The master
plan's *Planning effort* section said "Phase 5 follows
`PUSH-AUDIT.md`", which was written when the plan had five
phases; the push audit is phase 6 and that sentence is
corrected at source by this phase's planning commit (survey
finding 7).

High rather than medium for one reason: the audit range is not
the one the master plan's sketch names, and getting a range
wrong is the failure mode that makes a push audit worthless.
`PUSH-AUDIT.md` says so itself -- a branch whose work has
merged gets an empty diff and a vacuous pass. Deciding the
range, and proving it against the tree, is most of the
planning here.

The execution steps are mostly low and medium effort, because
this plan's blast radius is documentation, CI workflows and
shell tooling rather than shipped Python. Two steps are high:
the security review, which has real material, and the
management triage.

## Scope

**In scope.** Executing `PUSH-AUDIT.md`'s two waves over the
recorded landings of phases 1, 2, 4 and 5 in this repository;
reviewing phase 3's upstream landing under
`shakenfist/development`'s own runbook; giving a verdict on
each item of the `plan-push-audit-phase` floor checklist;
recording the outcome in this plan; and correcting the master
plan where this phase's survey found it wrong.

**Out of scope.**

- **Fixing anything the audit finds.** Findings land as their
  own pull request against `develop`, per the
  `plan-push-audit-phase` block. This phase's pull request
  records; it does not remediate.
- **The human review backlog (#227).** Master plan decision 5
  draws that boundary and this phase does not reopen it. The
  `review-coverage` check fails today at 132 of 378 in-scope
  files reviewed, 246 outstanding against a threshold of 5,
  and is expected to keep failing. See decision 4.
- **Re-vendoring sfui.** The `sfui-vendor` check passes today
  and the stamp needs nothing done to it. The master plan's
  success criterion is still reworded, for reasons that no
  longer include a failing check. See decision 4.
- **The audit failure that is not this plan's.**
  `fork-guards` began failing after phases 1 to 5 landed and
  does not appear in this plan's diff. See decision 7.
- **Re-fixing the mermaid lane's fork-pull-request exposure.**
  It was a genuine defect in what phase 5 landed, and it has
  already been remediated on `develop`. The audit confirms the
  remediation and records the finding. See decision 5.
- **Anything in the four mermaid-lane commits that landed
  after phase 5.** `45af922`, `63920cf`, `c053cc3` and
  `3db6242` are not this plan's work; they are template
  re-syncs and a re-vendor. They matter only as evidence that
  a finding is already closed.

## Audit range

Phases landed between 2026-08-29 and 2026-09-04, and
unrelated work landed on `develop` between them, so there is
no single `first..last` range that covers the plan without
sweeping in other people's commits. Each phase landed as a
merge commit, so each is read against its first parent
(decision 1).

### kerbside

| Merge | PR | Date | Phase | What landed |
|-------|----|------|-------|-------------|
| `cbca9b1` | #376 | 2026-08-29 | 1. Shared blocks, vendor stamp, settings | 975 insertions over 6 files: four shared blocks into `PLAN-TEMPLATE.md` and `PUSH-AUDIT.md`, the one-line `kerbside/api/static/sfui/.sfui-commit` stamp, plan files and `docs/plans/index.md` |
| `5f3c80c` | #380 | 2026-08-30 | 2. Retire the comment addresser | 278 insertions, 1,470 deletions over 15 files: deletes `.github/workflows/pr-address-comments.yml`, `tools/address-comments-with-claude.sh`, `tools/render-review.py`, `tools/review-schema.json` and `kerbside/tests/unit/test_render_review.py`; edits `.github/workflows/pr-re-review.yml`, `tools/shellcheck-wrap.sh`, `tools/flake8wrap.sh`, `.claude/CLAUDE.md`, `REVIEWS.md` and the two `.vscode/` weAudit sidecars |
| `16e6173` | #382 | 2026-08-31 | 3. Skillsaw detection (plan only here) | 239 insertions over 3 files, all `docs/plans/`. No shipped file changed. The code landed upstream; see below |
| `ade2788` | #388 | 2026-09-01 | 4. Review scope and session scaffolding | 607 insertions over 5 files: `.vscode/review-scope.toml` (new), `docs/development.md`, plan files and the index |
| `54e8d08` | #398 | 2026-09-04 | 5. Diagram discipline and mermaid linting | 608 insertions over 9 files: `tools/mermaid-lint.sh` (new, 124 lines), `.github/workflows/mermaid-lint.yml` (new), the `diagram-discipline` block in `PUSH-AUDIT.md`, `.github/actionlint.yaml`, `docs/testing.md`, `.claude/CLAUDE.md`, plan files and the index |

Read each with `git diff <merge>^1..<merge>`. Across the five,
the shipped surface is: no Python added (one Python test file
deleted), one new shell script, one new and one edited
workflow, one deleted workflow, two edited shell wrappers, one
new TOML configuration, and documentation.

### Other repositories

Phase 3's code landed in `shakenfist/development` as
`223373f9d61e838242a17a447c08003c5ff5879a`, PR #73, merged
2026-08-31: a third route in `check_llm_context_lint_ci()`
matching a `skillsaw` invocation, plus tests in
`scripts/test_audit_check.py`.

The `plan-push-audit-phase` block says a phase that landed in
another repository "is audited against that repository's
default branch, as part of the pull request that lands it; the
plan's own push-audit phase cites that audit rather than
re-running it." There is no such audit to cite:
`shakenfist/development` does carry a `PUSH-AUDIT.md`, but PR
#73's body has no audit section -- it has *Why*, *What
changed*, *Regression evidence* and *Known narrowness*. Step
6g closes that gap rather than citing an audit that does not
exist (decision 3).

## What the survey found

Surveyed 2026-11-04 against `develop` at `014b60d`. The
master plan's phase 6 sketch was written before phase 5
existed and three of its claims no longer hold.

**1. The range is four phases in this repository, not three.**
The sketch says "the accumulated diff of phases 1, 2 and 4".
Phase 5 landed on 2026-09-04 as `54e8d08` and is squarely in
scope -- it is the phase with the largest shipped surface and
the only security finding. Corrected at source.

**2. Phase 3 did land something here, and the `Merged` cell
records the wrong thing.** The sketch and the index row both
say nothing in kerbside moved. In fact `16e6173` is a kerbside
merge commit carrying 239 insertions across three
`docs/plans/` files. Nothing *shipped* moved, which is what
the sketch meant, but the Execution table's `Merged` cell for
phase 3 reads `16e6173` -- the local plan-only merge -- where
the `plan-push-audit-phase` block asks a cross-repository
landing to record `<repo> <sha> (#pr)`. The cell names a
commit whose diff contains none of phase 3's code. Corrected
at source to record both.

**3. The ordering hazard the sketch names is now backwards.**
The sketch says the audit "must be run from the version of
[`PUSH-AUDIT.md`] that phase 1 produced", because phase 1 adds
three criteria to it. That was sound when phase 1 was the only
phase to touch the file. Since then phase 5 added
`diagram-discipline` to the same file (`a7b54a7`), and
`PLAN-TEMPLATE.md`'s `plan-push-audit-phase` block has moved
from the version phase 1 adopted to v4 (`fc0f277`, `a259022`).
Today's copy on `develop` is a strict superset of phase 1's
and is the version the repository is actually held to. Run
from today's copy (decision 2). Corrected at source.

**4. Two audit checks fail today, neither of them a defect in
this plan's diff.** `python3 scripts/audit-check.py
--repo-path <kerbside> --repo-name kerbside` from a
`shakenfist/development` checkout reports 67 checks: 54 pass,
11 not applicable, 2 fail, 0 error.

- `review-coverage`: 89 of 356 in-scope files reviewed, 267
  needing review against a threshold of 5. This is #227,
  which master plan decision 5 deliberately leaves to the
  label.
- `sfui-vendor`: the vendored copy is 10 commits behind
  canonical. This is decay rather than regression, and the
  measurement is unusually clean: phase 1 set the stamp to
  `c3f65ae`, it has been re-vendored five times since, most
  recently *yesterday* (`3db6242`, 2026-11-03, at `d8b1c7d`),
  and sfui's `develop` moved 10 commits in the one day since
  (`d8b1c7d..ab93e07`). The audit has filed and closed this
  same issue four times -- #507, #516, #560 and #606, the
  last closed 2026-11-03.

**5. Phase 5 shipped a real security defect, found outside the
audit and already fixed.** `54e8d08` added
`.github/workflows/mermaid-lint.yml`, which ran the
checkout's own `tools/mermaid-lint.sh` on a self-hosted VM
runner. The script is bash on the runner, outside the
container that `--network none` and the read-only mount
constrain, so a fork pull request that edited the script
started the lane; the checkout also persisted `GITHUB_TOKEN`
into a third-party container that never used it. That was
filed upstream as `shakenfist/development`#323 and fixed here
by `c053cc3` (2026-10-25), which adds a
`head.repo.full_name` guard and stops persisting the token.
This is the finding the push audit's 2d review exists to
catch, and the plan's own audit phase did not catch it
because it runs seven weeks after the code landed. Worth one
sentence in the outcome (decision 5).

**6. The audit tooling is present and already handles a
merged range.** `tools/audit/wave1.sh`,
`wave2-mechanical.sh` and `plan-range.sh` all exist and read
`AUDIT_RANGE` and `AUDIT_PATHS` from the environment.
`tox -eshellcheck` exists, which matters here because the
shell is the largest body of new executable material.

**7. The master plan's *Planning effort* section is off by
one.** It says "Phase 5 follows `PUSH-AUDIT.md`", written
when the plan had five phases. Corrected at source.

**Where the sketch was right.** Phase 1 did add exactly three
criteria to `PUSH-AUDIT.md` -- `python-version-discipline`,
`functional-test-coverage` and `path-traversal-review`, at
lines 218, 370 and 596 of today's copy -- and the ordering
hazard it worried about is real, just resolved in the other
direction. Phase 3's code genuinely does belong to another
repository's audit.

All four corrections (findings 1, 2, 3 and 7) are made in the
master plan and `docs/plans/index.md` by this phase's planning
commit, so a later step does not redo them.

### What the re-survey found

The plan sat unpushed for three weeks. Re-surveyed 2026-11-25
against `develop` at `8943c4a`, 151 commits on from the
original survey base. The audit range is unaffected -- all
five phase merges and the four later mermaid-lane commits are
still ancestors of `develop` -- but five of the plan's own
claims have been overtaken, two of them load-bearing enough
to change a decision.

**8. The audit tooling now does what decision 1 prescribes,
so the decision's instruction is inverted.** On 2026-11-07,
three days after this plan was written, `6fa22b0` rewrote
`tools/audit/plan-range.sh` to emit one range per merge,
`"$sha^1..$sha"`, and taught both wave scripts to accept
several whitespace-separated ranges in `AUDIT_RANGE` and
cover their union. Its commit message argues the same case
decision 1 argues, from the same evidence -- the audit of
[`PLAN-use-case-docs.md`](https://github.com/shakenfist/kerbside/blob/e68f403aefa0aa0d4a8ce714f806db7d77fb7442/docs/plans/PLAN-use-case-docs.md) crediting the plan with 991
added
Python lines against the 758 its merges landed, 233 of them
issue #132's secret-redaction tests. The conclusion was
right and is now the default; what is wrong is the
instruction built on it, which tells step 6a not to use
`plan-range.sh`. Using it is now strictly better than a hand
rolled loop: it validates every range rather than the first,
treats a whitespace-only `AUDIT_RANGE` as fatal, and derives
a checked `AUDIT_PATHS`. Decision 1 is rewritten accordingly,
and keeps its reasoning.

**9. Wave 1's lint gate is range-aware, so step 6a's
workaround for it is obsolete.** `3d1acd4` found that
`wave1.sh` ran `tox -eflake8` with no arguments, which
selected files with `git diff --name-only HEAD~1` and so
inspected the last commit of whatever was checked out rather
than the range -- in a worktree auditing an already-merged
plan, the previous unrelated merge. `flake8wrap.sh` gained a
`-RANGE a..b [c..d ...]` mode and `wave1.sh` now passes the
ranges it is auditing. Step 6a's instruction to state
per-merge whether the Python gates had any material was
compensating for exactly this defect; it is kept as a
reporting requirement, because "no material" is still the
answer a reader can check, but it is no longer a workaround.
`0565650` separately tightened wave 1's raw-`print()` check
and its `audit-allow-print` marker handling, which is worth
knowing when reading an exit code 3.

**10. `sfui-vendor` passes, and the review-coverage numbers
moved.** `python3 scripts/audit-check.py --repo-path
<kerbside> --repo-name kerbside` now reports 70 checks: 55
pass, 12 not applicable, 3 fail, 0 error, against the 67 and
two failures the first survey measured. `sfui-vendor` reports
"1 vendored sfui copy verbatim at canonical HEAD": the stamp
is `590e4ef`, set by `557d12a` on 2026-11-24, which closed
`Consistency: sfui vendored copy` #732 the same day. The
check is green because someone re-vendored by hand yesterday,
one turn of a cycle that has run every six to nine days since
the design system was first vendored. That is the premise of
decision 4, which the first survey built on the check
failing. The decision stands, for a different reason, and is
rewritten in place.

Two of the first survey's figures for this were also low, and
are corrected in decision 4: there have been **nine**
re-vendors since phase 1 rather than five (commits touching
`kerbside/api/static/sfui/.sfui-commit` in
`cbca9b1..origin/develop`; seven of them had already landed
by the first survey), and the audit has filed and closed
**nine** `Consistency: sfui vendored copy` issues since phase
1 rather than four -- #395, #404, #445, #507, #516, #560,
#606, #709 and #732. More usefully, the decay now has an
owner that did not exist when the first survey ran: **#715**,
*Automate the sfui re-vendor instead of waiting for the audit
to notice*, filed 2026-11-11 and open, which documents eleven
turns of the file-and-fix loop and sixteen re-vendors since
2026-08-09. That is where this obligation belongs, and
decision 4 now says so rather than gesturing at the recurring
check.

`review-coverage` now reads 132 of 378 in-scope files
reviewed, 246 needing review, against 89 of 356 and 267.

**11. Two checks fail that no phase of this plan touched.**
`plan-retirement` reports three plans terminal for more than
90 days (`PLAN-demo-install.md`, `PLAN-sfui-conversion.md`,
`PLAN-two-tier-ci.md`), which is #730.
`review-tracking-templates` reports
`.github/workflows/prune-reviews.yml` drifted from
`templates/review-tracking/prune-reviews.yml` in
`shakenfist/development`, and has **no open issue**. Neither
is in this plan's diff. See decision 7.

**12. `.claude/CLAUDE.md` does not exist, and two step briefs
read it.** This one is a miss by the first survey rather than
drift under it: `4fb6439` merged the file into `AGENTS.md` on
2026-09-27, five weeks before that survey, carrying across
the database-coordination rule, the gate-job list and the
mypy convention, dropping its review-signing advice as
contradicted by `AGENTS.md`, and deleting the CI and
pre-commit comments that pointed at it (#475). Phases 2 and 5
did both edit `.claude/CLAUDE.md`, so it is correctly named in
the *Audit range* table as what those merges touched; what is
wrong is steps 6c and 6e asking whether the file is
internally consistent today. The question survives in a
changed form -- did what those two merges put there survive
the consolidation -- and both briefs are rewritten to ask it
of `AGENTS.md`.

**13. `PUSH-AUDIT.md` has grown and one of its blocks moved
version.** It now carries ten shared blocks rather than the
four the plan's cross-phase question assumes, and
`source-file-size` went to v2 yesterday (`1c475a7`, #729),
which turns the 1,500-line threshold from advice into a rule
and adds an "In this project" note saying the auditor applies
it by hand. Phase 1's three criteria are now at lines 246,
425 and 651 rather than 218, 370 and 596. Decision 2 is
unaffected in substance -- today's copy is still the superset
to run from -- but steps 6c and 6e are corrected on the count
and told to record versions rather than assume them.

Also confirmed still true, and worth one sentence each: the
audit tooling reads `AUDIT_RANGE` and `AUDIT_PATHS` from the
environment as before, `tox -eshellcheck` still exists, every
other path the step briefs name is present, `c053cc3` is
still an ancestor of `develop` so the mermaid remediation is
intact, and `6f`'s `contents: write` grep has real material
(`release.yml` twice, `prune-reviews.yml`, and
`export-repo-config.yml`). The `shakenfist/development`
`shakenfist/development` checkout has been fetched, so step
6e's byte-for-byte comparisons read a current canonical copy.

### What the refresh found

The plan sat unpushed for three weeks again. Refreshed
2026-12-18 against `develop` at `b170eeb`, 159 commits on
from the re-survey base, with `shakenfist/development` at
`af609ba`. The plan's own risk table predicted this and named
the probe to run: re-read the re-survey before executing, and
re-run `audit-check.py`, whose summary line is the cheapest
staleness probe the plan has. Both were run. The audit range
is again unaffected -- all five phase merges are still
ancestors of `develop` -- and so is every path the step
briefs name. One finding, and it moves decision 7 and step
6h.

**14. The audit's failing checks are not the ones decision 7
was written about.** `audit-check.py` now reports **78
checks: 63 pass, 13 not applicable, 2 fail, 0 error**, where
the re-survey measured 70 and three failures. Both of the
checks finding 11 recorded have gone green. `plan-retirement`
passes -- no plan has been terminal for more than 90 days,
and the three it named were retired, closing #730 on
2026-11-25, the day after the re-survey.
`review-tracking-templates` passes -- all three review
tracking files now match `templates/review-tracking/`, so the
`prune-reviews.yml` drift was repaired and there is nothing
left to file. `review-coverage` still fails and still reads
worse as scope grows: 135 of 390 in-scope files reviewed, 255
needing review, against 132 of 378 and 246 at the re-survey.

In their place is one new failure, **`fork-guards`**, which
reports 20 fork-reachable jobs and no
`.github/fork-posture.json` declaring how the repository
handles fork pull requests. It is new in the strongest sense:
the posture half
of the criterion landed in `shakenfist/development` on
**2026-12-18**, hours before this refresh, as `8fd5e1b` (PR
#595, `fork-guards-phase-03-posture`). It has no open issue,
and the only open `consistency` issue on kerbside is #227.
Nothing in phases 1 to 5 caused it and nothing in their diff
can fix it. Decision 7 keeps its reasoning and is rewritten
onto this failure, with one change of instruction that the
timing forces: see there.

`sfui-vendor` still passes -- "1 vendored sfui copy verbatim
at canonical HEAD", stamp now `10f61a6`, so the cycle has
turned again since the re-survey's `590e4ef` -- and #715 is
still open, so decision 4 stands unchanged in both its
premise and its transfer of the obligation.

## Decisions

**Decision 1 -- audit each phase against its merge commit's
first parent, not a single span, and derive those ranges with
`plan-range.sh`.** Phases 1 to 5 landed over seven days with
unrelated work between them, and they share paths with other
plans: `docs/plans/index.md`, `.claude/CLAUDE.md` and
`PUSH-AUDIT.md` were all touched by other work in that
window. A single `first..last` range would therefore audit
commits this plan did not make -- and would do so silently,
which is the expensive kind of wrong.

When this plan was written, `plan-range.sh` derived exactly
that single span, so the decision was to bypass it and set
`AUDIT_RANGE="$M^1..$M"` by hand, once per merge. Three days
later, `6fa22b0` rewrote the script to emit one range per
merge and taught both wave scripts to cover the union of
several -- on the same argument, from the same evidence
(re-survey finding 8). The conclusion is now the tool's
default, so this decision keeps its reasoning and drops its
workaround. Step 6a derives the ranges with

    eval "$(tools/audit/plan-range.sh cbca9b1 5f3c80c ade2788 54e8d08)"

and runs each wave once over their union. That is better than
the hand-rolled loop it replaces rather than merely
equivalent: the script validates every range instead of only
the first, so one unresolvable range cannot silently drop a
merge's work from the audit; it treats a whitespace-only
`AUDIT_RANGE` as fatal; it checks that every SHA is a commit,
has a first parent, and is an ancestor of the base branch,
and that they were given oldest-first; it prefers whichever
of `develop` and `origin/develop` is newer, so a stale local
ref cannot reject a merge that landed; and it screens the
derived `AUDIT_PATHS` for the whitespace and glob characters
that would break the word-splitting the wave scripts depend
on. The precedent cited by the original decision,
`PLAN-spice-performance-phase-06-push-audit.md`, made the
same call when the same workaround was still necessary.

The `plan-push-audit-phase` block warns that auditing one
phase at a time misses what the phases did to each other, and
that warning is respected rather than sidestepped: the
*judgment* steps (6b, 6c, 6d, 6e, 6f) read all five diffs
together as one body of work, and each carries named
cross-phase questions. So the ranges are per-merge throughout
-- each is exactly what one merge landed, and nothing else --
while both the mechanical waves and the judgment briefs are
read over their union.

**Decision 2 -- execute today's `PUSH-AUDIT.md`, not phase
1's.** Survey finding 3. The alternative -- checking out
`cbca9b1`'s copy and working from that -- would run a
checklist that is missing `diagram-discipline`, which is the
block most relevant to phase 5, and would use a superseded
version of the floor checklist. Today's copy is a superset of
phase 1's in every criterion that matters here. The sketch's
hazard was that phase 1 *changed* the checklist, and the
answer is to use the newest version rather than the oldest.

**Decision 3 -- phase 3's upstream landing gets a scoped
review here, because there is no upstream audit to cite.**
Survey finding in *Other repositories*. The block's intent is
that a cross-repository landing is not audited twice; it
assumes the landing pull request audited itself, and #73 did
not. Two options: record "no audit was run upstream" and
leave floor-checklist item 1 unsatisfiable, or review the one
small diff under `development`'s own runbook. The diff is a
regex, a helper call and a test file, so the second costs one
sonnet step and makes item 1 answerable. Step 6g does it, and
reports findings against `development` rather than fixing
them here.

**Decision 4 -- `review-coverage` is recorded as out of
scope, and the sfui success criterion is reworded even though
`sfui-vendor` now passes.** This is the decision most likely
to be argued with, so the reasoning is set out in full. It
was put to Mikal on 2026-11-25, with the premise change
below, and he chose to keep the rewording.

`review-coverage` is easy: master plan decision 5 already
decided it, in writing, and #227 owns it. Nothing changes.

`sfui-vendor` is the awkward one, because the master plan's
*Success criteria* contain this line:

> `kerbside/api/static/sfui/.sfui-commit` names the commit at
> sfui's `develop` HEAD, and `tools/vendor.sh --check` from a
> checkout at that commit reports no difference.

As written, that criterion can never be durably true. It was
true at `cbca9b1`, and false again as soon as sfui took its
next commit. The first survey caught it mid-cycle, 10 commits
behind canonical, and reasoned from a failing check. The
re-survey caught it at the other end of the same cycle: it
**passes** today, "1 vendored sfui copy verbatim at canonical
HEAD", stamp `590e4ef` set by `557d12a` (re-survey finding
10).

That inverts the premise and leaves the conclusion standing,
which is worth being explicit about rather than glossing. The
criterion is not satisfied in any durable sense; it is
satisfied for as long as it takes sfui to take its next
commit. Nine re-vendors have landed since phase 1, the audit
has filed and closed nine `Consistency: sfui vendored copy`
issues over the same period, and the one that made the check
green -- `557d12a`, closing #732 -- was done by hand the day
before this re-survey. A criterion whose truth value depends
on which day the auditor runs is not one a plan can be held
to, and the fact that this run caught it green is the timing
of the run rather than evidence that the plan closed it.

Nor is re-vendoring available as a way to close it honestly,
even now that nothing needs re-vendoring: were the stamp
stale again by the time this phase lands, a re-vendor here
would make the audit's own commit part of the diff the audit
is auditing, and the check would fail again within days
regardless.

So this phase does not re-vendor. It reworks the criterion to
say what is actually checkable -- that the stamp was verified
against canonical at a named commit during phase 1, and that
the standing decay is owned elsewhere rather than by this
plan -- and records the current measurement. "Elsewhere" is
now a specific place, which it was not when this decision was
first written: **#715**, open since 2026-11-11, proposes
automating the re-vendor instead of waiting for the audit to
notice, and sets out eleven turns of the file-and-fix loop as
its evidence. The reworded criterion cites it, so the
obligation is transferred to the issue that exists to
discharge it rather than merely dropped. The parallel with the master plan's own
*Future work* note on review coverage ("review coverage decays
with every merge ... Neither this plan nor the reading
sessions that follow it stop the backlog regrowing") is
exact, and the honest conclusion is the same one.

The counter-argument is that a plan should not edit its own
success criteria at the end to match what it achieved, and in
general that is right. What makes it acceptable here is that
the criterion is not being weakened on the thing it was
written to guarantee: phase 1 did re-vendor, that was
verified by byte-for-byte comparison at the time, and the
fact is preserved. What is being removed is a standing
obligation on a moving target that the plan never had the
means to meet.

The alternative, now that the check is green, is simply to
leave the criterion alone and record it satisfied at this
phase's commit. That is cheaper and reads better, and it is
the option Mikal declined on 2026-11-25. It would mean the
master plan completes against a criterion that is false again
the next time sfui takes a commit, which is a worse outcome
than an honest rewording even though it costs less to write.
If that judgement is revisited, the whole of this decision is
one paragraph of the master plan and step 6h is the place it
is applied, so reversing it is cheap right up to the point
the phase lands.

**Decision 5 -- the mermaid lane's fork exposure is recorded
as confirmed-and-remediated, not reopened.** Survey finding 5.
Step 6f confirms three things rather than one: that the
exposure was genuinely present in what `54e8d08` landed, that
`c053cc3` and `63920cf` fully close it on `develop` today,
and that nothing else in the five diffs has the same shape.
Re-fixing is not available -- the fix is already merged -- and
pretending the audit found it first would be false. The
outcome records it as a finding against phase 5 that a
timelier audit would have caught, which is the only durable
value left in it.

**Decision 6 -- if the audit finds nothing further, phase 6
closes itself out in its own pull request, with no `Merged`
cell.** The `plan-phase-landing` and `plan-push-audit-phase`
blocks both require this: a push-audit phase has no later
phase to record its merge commit, so it marks itself
`Complete` in the master plan and the index as part of its own
pull request. If the audit does find something that needs
fixing, the findings pull request lands first and the plan
stays `In progress` until every finding is fixed or declined
in writing here.

Whether the *plan* reaches `Complete` is a separate question
from whether the *phase* does, because of decision 4:
`review-coverage` will still be failing. Master plan decision
5 anticipated exactly this and says the plan can complete with
it failing. Step 6h sets the plan's status to `Complete` on
that basis, and says so in the row.

**Decision 7 -- the audit failure that postdates the plan is
recorded and not fixed, and filed only if the daily audit has
not already filed it.** Refresh finding 14. `fork-guards`
began failing after phases 1 to 5 landed and does not appear
in this plan's diff, so fixing it here would be scope creep
of the exact kind `PUSH-AUDIT.md` exists to prevent -- and
would also put the fix inside the range being audited. The
two failures this decision was originally written about,
`plan-retirement` and `review-tracking-templates`, have both
gone green and need only a sentence in *Outcome* recording
that they were failing at the re-survey and are not now.

The reasoning that decided the original is unchanged: an
audit that observes a failing check and files nothing has
converted a tracked failure into an untracked one, which is
worse than not having looked. What changes is the
instruction, because `fork-guards` has been failing for hours
rather than weeks -- the posture half of the criterion landed
upstream on the morning of the refresh. The daily audit in
`shakenfist/development` files these itself, and has not yet
had a run in which to file this one. So step 6h does not file
on sight. It checks for an open issue naming the `fork-guards`
audit at the time of the run, and files only if there is none
*and* at least one daily audit run has elapsed since the
criterion began failing. Filing by hand inside that window
would race the audit to a duplicate, which is its own small
mess; letting it pass unfiled after the window has closed is
the failure this decision exists to prevent. Where it does
file, the wording goes to Mikal first, and the issue cites
`docs/audits/fork-guards.md` for what the declaration has to
contain.

One coupling is worth naming because a reader will look for
it. Step 6f gives a verdict on the mermaid lane's
fork-pull-request exposure, which is the same subject matter
this criterion measures. That verdict is evidence for the
issue rather than a reason to widen the phase: `fork-guards`
wants a repository-wide declaration of posture covering 20
fork-reachable jobs, and 6f is reading one workflow inside
this plan's range. Step 6h may quote 6f's finding in the
issue it files. It must not let 6f fix the criterion.

## Step plan

All implementation is done by sub-agents, per the master
plan's execution model; the management session reviews,
triages and commits. Steps 6a to 6g are independent and can
be spawned in parallel. Every step reports in the stated word
budget, and none of them fixes anything.

`$M` below means each of `cbca9b1`, `5f3c80c`, `ade2788` and
`54e8d08`, oldest first. `16e6173` is excluded from the
mechanical runs because its diff is three `docs/plans/` files
and wave 1 has nothing to say about it; it is read by 6e.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | low | sonnet | none | Wave 1, mechanical, over the union of the four merge ranges. Derive them with `eval "$(tools/audit/plan-range.sh cbca9b1 5f3c80c ade2788 54e8d08)"` from the repository root, then run `tools/audit/wave1.sh` once (decision 1: the script emits one range per merge and both wave scripts cover the union, so this is the supported path as of `6fa22b0` and no longer needs a hand-written loop). Echo the derived `AUDIT_RANGE` and `AUDIT_PATHS` before running, so the audited set is on the record. Report the exit code and the advisory output; the code table is in `PUSH-AUDIT.md` under *Wave 1*. Exit 6 means a range did not resolve: stop and report. **Never widen or alter a range, and never edit `AUDIT_PATHS`, to make a run pass.** `16e6173` is excluded from the mechanical runs because its diff is three `docs/plans/` files that wave 1 has nothing to say about; 6e reads it instead. Two things changed under this plan while it sat unpushed, and both bear on how you read the output. Wave 1a's lint gate is now range-aware (`3d1acd4`): `flake8wrap.sh` has a `-RANGE a..b [c..d ...]` mode and `wave1.sh` passes it the ranges, where before it ran `tox -eflake8` bare and so inspected `HEAD~1..HEAD` regardless of the range. State per merge whether `tox -eflake8` and `tox -epy3` had any material at all -- this plan added no Python and deleted one test file (`kerbside/tests/unit/test_render_review.py`, in `5f3c80c`) -- because "no material" is the one answer a reader can check against a vacuous pass. And wave 1's raw-`print()` check and its `audit-allow-print` marker handling were tightened by `0565650`; if a run exits 3, read that commit before interpreting it. The shell is the real material in this range and `wave1.sh` does not cover it: also run `tox -eshellcheck` over the current tree and, separately, report whether `tools/mermaid-lint.sh` as `54e8d08` landed it (`git show 54e8d08:tools/mermaid-lint.sh`) passes `shellcheck` -- write it to a file in your scratch directory, do not check it out over the tree. Do the same for `tools/shellcheck-wrap.sh` and `tools/flake8wrap.sh` as `5f3c80c` left them. Report in under 400 words. |
| 6b | low | sonnet | none | Style conformance, the judgment portion. Execute the brief under *Style conformance — judgment portion* in `PUSH-AUDIT.md` over the five diffs (`git diff $M^1..$M` for the four merges above, plus `16e6173^1..16e6173`), in place of its `git diff develop...HEAD`. The conventions are in `AGENTS.md`. Note before you start that there is **no new Python and no new Rust** in this range, so most bullets will have no material -- say "no material" for each such bullet rather than inventing one. What there is: shell (`tools/mermaid-lint.sh` new in `54e8d08`; `tools/shellcheck-wrap.sh` and `tools/flake8wrap.sh` edited in `5f3c80c`), YAML (`.github/workflows/mermaid-lint.yml` new, `.github/workflows/pr-re-review.yml` edited, `.github/actionlint.yaml`), TOML (`.vscode/review-scope.toml` new in `ade2788`) and markdown. Judge the shell against the repository's existing scripts in `tools/`, and the workflows against the other files in `.github/workflows/`. One specific question: `5f3c80c` edited two wrapper scripts while deleting the tool one of them referenced -- is what remains coherent, or does either script still carry a vestige of the deleted automation? Report in under 300 words. |
| 6c | medium | sonnet | none | Wave 2 mechanical, plus 2a code quality. Derive the ranges as 6a does (`eval "$(tools/audit/plan-range.sh cbca9b1 5f3c80c ade2788 54e8d08)"`) and run `tools/audit/wave2-mechanical.sh` once over their union; report its output, and note it never exits non-zero on findings. Then execute the *2a. Code quality* brief in `PUSH-AUDIT.md` over the five diffs, with that output as input. Be honest about which of 2a's blocks bind. `python-version-discipline` has no material: this range adds no Python. `source-file-size` went to **v2** on 2026-11-24 (`1c475a7`), which turns the 1,500-line threshold from advice into a rule and makes growth of a file already over 800 lines a finding even when the branch's own addition is small; kerbside HAS adopted the ratchet (`tools/source-size-ratchet.py`, run from `.pre-commit-config.yaml` and reached by CI; the `source-size-ratchet` audit check passes), contrary to what this row said before step 6c corrected it. Say what you find -- the largest file this range added is `tools/mermaid-lint.sh` at 124 lines as landed, so the expected answer is still no material, but say so against v2's rule rather than against the version the plan was written under. `comment-proportion` does bind, and `tools/mermaid-lint.sh` is the file to apply it to: it is heavily commented by design, being a copy of a template, so judge whether the comments explain *why* rather than *what*, and say whether the proportion is defensible. `plan-references-in-code` binds and has real material: grep the five diffs for "phase <number>" and for plan filenames in anything not under `docs/plans/`, and check `AGENTS.md`, `docs/development.md`, `docs/testing.md` and the two workflows in particular. Two cross-phase questions (decision 1). First, `.claude/CLAUDE.md` was edited by both `5f3c80c` (removing an addresser row) and `54e8d08` (adding a mermaid row), and **the file no longer exists**: `4fb6439` merged it into `AGENTS.md` on 2026-09-27 (re-survey finding 12). So do not ask whether that file is consistent; ask whether what those two merges put into it survived the consolidation correctly, and whether `AGENTS.md` is internally consistent on both points today. Second, `PUSH-AUDIT.md` was edited by both `cbca9b1` and `54e8d08` and now carries **ten** shared blocks rather than the four this plan originally assumed: are they correctly ordered and separated, with no duplicated or orphaned marker? Report blocking or advisory per finding, with file and line, in under 450 words. |
| 6d | medium | sonnet | none | 2b test review over the five diffs. Execute the *2b. Test review* brief in `PUSH-AUDIT.md`; its `functional-test-coverage` shared block binds. This range is unusual and the brief should be read with that in mind: it adds no tests, and it **deletes** one (`kerbside/tests/unit/test_render_review.py`, 5f3c80c). Answer three questions directly. (1) Was that deletion correct -- did `test_render_review.py` test anything other than `tools/render-review.py`, which the same merge deleted? Read it with `git show 5f3c80c^1:kerbside/tests/unit/test_render_review.py`. Confirm `tox -epy3` passes on the current tree and report the test count. (2) `54e8d08` added executable shell (`tools/mermaid-lint.sh`) and a workflow, with no test of either. Apply the `functional-test-coverage` block: is that a gap, or is the lane its own test because it runs over the whole corpus on every markdown change? State which, and why. Check specifically whether the lane as `54e8d08` landed it would have run on a change to the script itself -- read the `paths:` filters in `git show 54e8d08:.github/workflows/mermaid-lint.yml` -- and compare with the filters on `develop` today. (3) `ade2788` added `.vscode/review-scope.toml`, which `./tools/review-tracking.sh scope-orphans` reads. Does anything fail if that file becomes malformed or drifts from the tree? Run `./tools/review-tracking.sh scope-orphans` and report its exit status. Do not mutate the tree; if you need to test a malformed copy, work on a copy in your scratch directory. Report in under 400 words. |
| 6e | medium | opus | none | 2c documentation review over all five diffs, including the plan-only `16e6173`. Execute the *2c. Documentation review* brief in `PUSH-AUDIT.md`. Four shared blocks bind: `readme-discipline`, `llm-doc-discipline`, `diagram-discipline` and `plan-phase-references`. This is the largest body of material in the range. Hold these together: `docs/development.md` (the review session recipe, `ade2788`), `docs/testing.md` (the mermaid lane, `54e8d08`), `PUSH-AUDIT.md` and `PLAN-TEMPLATE.md` (the shared blocks), `AGENTS.md`, `ARCHITECTURE.md` and `README.md`. Note that `.claude/CLAUDE.md`, which `5f3c80c` and `54e8d08` both edited, was merged into `AGENTS.md` by `4fb6439` on 2026-09-27 and no longer exists (re-survey finding 12); read `AGENTS.md` where the range's diffs point at it, and check that what those two merges contributed survived the consolidation. The first question is cross-phase: does any page still state something a later phase overturned? Check at least these -- does anything still describe the comment addresser, `pr-address-comments.yml`, `render-review.py` or `review-schema.json` as live (`5f3c80c` deleted them)? Does `docs/development.md`'s review recipe still match what `./tools/review-tracking.sh` actually offers, and do the commands in it run and produce file paths? Does `docs/testing.md`'s description of the mermaid lane match the workflow on `develop` today, given that `c053cc3` later added a fork guard and `45af922` moved the runner label from `debian-12-docker` to `debian-13-docker`? Second, verify every shared block in `PUSH-AUDIT.md` and `PLAN-TEMPLATE.md` is byte-identical to its canonical copy in `shakenfist/development` at `origin/main` under `templates/shared-blocks/`, including the version number in the opening marker, using `diff` and not by eye -- the master plan's review checklist requires this. `PUSH-AUDIT.md` carries ten such blocks today, not the four this plan was written against, and `source-file-size` is at v2 as of `1c475a7` (re-survey finding 13), so enumerate what is actually in the file rather than working from a count, and record the version found on each side for every block. Read canonical from a `shakenfist/development` checkout's `origin/main` after fetching, rather than from its working tree -- that repository takes commits most days. Third, apply `plan-phase-references`: grep `README.md`, `AGENTS.md`, `ARCHITECTURE.md` and `docs/` outside `docs/plans/` for "phase <number>" and for named people. Fourth, check every *Future work* entry in the five phase plans and in the master plan for an issue or somewhere live that still tracks it, reading GitHub only with `gh issue view`, `gh issue list` and `gh pr view`; note that the master plan's *Future work* names two `check_github_security()` defects and one `review-coverage` signing gap that were to be filed against `shakenfist/development` -- say for each whether an issue now exists. Report blocking or advisory per finding, with file and line, in under 550 words. |
| 6f | high | opus | none | 2d security review over the five diffs. Execute the *2d. Security review* brief in `PUSH-AUDIT.md`; its `path-traversal-review` block binds. There are two large, opposite changes to CI privilege here and both need a verdict. (1) `5f3c80c` **deleted** `.github/workflows/pr-address-comments.yml`, which held `contents: write` on the pull request branch. Confirm from `git show 5f3c80c^1:.github/workflows/pr-address-comments.yml` what it could do, and confirm nothing else in the tree still grants that: grep every file in `.github/workflows/` on `develop` for `contents: write` and report each hit with a judgement on whether it is justified. Also confirm the deletion left no dangling caller -- `git show 5f3c80c` edited `pr-re-review.yml` and `tools/shellcheck-wrap.sh`; does any workflow, script or doc still invoke a deleted path? (2) `54e8d08` **added** `.github/workflows/mermaid-lint.yml`, which runs the checkout's own `tools/mermaid-lint.sh` on a self-hosted VM runner, outside the container that `--network none` and the read-only mount constrain. Survey finding 5 says this was a real fork-pull-request exposure, filed as `shakenfist/development`#323 and fixed here by `c053cc3` on 2026-10-25. Do not re-fix it (decision 5); confirm three things instead. Was the exposure genuinely present as `54e8d08` landed it -- read `git show 54e8d08:.github/workflows/mermaid-lint.yml` and say what a fork pull request editing the script could have reached. Does the workflow on `develop` today fully close it -- check the `head.repo.full_name` guard, whether `persist-credentials` is now false, and whether `workflow_dispatch` or `push` leaves another route in. And does anything else in the five diffs have the same shape, i.e. runs repository-controlled content on a self-hosted runner with credentials? Then the floor checklist's item 3: did any of the five diffs put a secret, a token, a private hostname, an address outside loopback and the documentation ranges, a username or a home or scratchpad path into this public repository? The weAudit sidecars (`.vscode/mikal.weaudit`, `.vscode/mikal.weaudit-shas.json`, edited by `5f3c80c`), `REVIEWS.md` and `.vscode/review-scope.toml` are prose and paths written by a human and are the likeliest place for one -- read them in the diff. Item 2: the mermaid lane runs unattended on `push` to `develop`; does its failure reach a human, or is it only visible on the Actions tab? Say which, and whether that is acceptable for an advisory lane. Item 5: does anything in the range publish an artefact? Report severity, file, line, class and fix per finding, in under 550 words. |
| 6g | medium | sonnet | none | Review phase 3's upstream landing under its own repository's runbook (decision 3). The commit is `223373f9d61e838242a17a447c08003c5ff5879a` in `shakenfist/development`, PR #73, merged 2026-08-31; read it from a current `shakenfist/development` checkout. First confirm the premise: search that repository's `docs/plans/` and the bodies of its merged pull requests around that date with `gh pr view` for any push audit whose range includes `223373f`. If one exists, report it and stop -- the block says cite rather than re-run. Otherwise read `git -C ../development show 223373f` and execute that repository's own `PUSH-AUDIT.md` judgment briefs -- style, 2a, 2b, 2c, 2d -- over that one diff. Do not run its wave 1 scripts against a worktree unless they are cheap and self-contained; if you do, use `git -C ../development worktree add --detach` under your scratch directory and remove it afterwards. Weight 2b heaviest: the change widens an audit check, and a widened check that passes a repository running no linter at all is worse than the false negative it fixed. The new route is `SKILLSAW_RUN_RE` in `scripts/audit-check.py`; read the pattern rather than assuming it, because PR #73 is a four-commit merge and the landed regex is not the single-anchor form this plan originally recorded. Answer directly: does it match an install line such as `uv pip install skillsaw==0.18.0`, or a wrapped continuation of one, or a mention inside a comment? Does `scripts/test_audit_check.py` contain a test asserting that an install with no invocation still fails, and does that test actually fail if the anchor is removed -- mutate a copy in your scratch directory and run that repository's test suite to find out. Report severity, file and fix per finding, say for each whether it is still present at `development`'s `origin/main` today, and state plainly that findings here are to be filed against `shakenfist/development` rather than fixed in kerbside. Report in under 450 words. |
| 6h | high | (management session) | n/a | Triage and record. Take 6a to 6g's reports. Reproduce every finding against the tree before accepting it -- a sub-agent's summary describes what it intended, not necessarily what it found. Classify each as blocking or advisory, and decide for each: fix in the follow-up pull request, decline with the reason in writing, or file as an issue (showing Mikal the wording before filing). Give a verdict on each of the five floor-checklist items in `PLAN-TEMPLATE.md`'s `plan-push-audit-phase` block, for kerbside and for the upstream landing. Record the audit's own state at the time of the run, re-measuring it rather than repeating this brief's figures: at the 2026-12-18 refresh `audit-check.py` reported 78 checks with two failures, and per decisions 4 and 7 neither is a defect in this plan's diff -- `review-coverage` (#227, left to the label by master plan decision 5) and `fork-guards` (no `.github/fork-posture.json`, criterion landed upstream `8fd5e1b` on 2026-12-18, unfiled at the refresh). Note in *Outcome* that `plan-retirement` and `review-tracking-templates`, the two failures decision 7 was originally written about, were failing at the 2026-11-25 re-survey and pass now. For `fork-guards`, apply decision 7's filing test rather than filing on sight: check for an open issue naming the `fork-guards` audit, and file only if there is none and at least one daily audit run has elapsed since the criterion began failing, showing Mikal the wording first and citing `docs/audits/fork-guards.md`. Step 6f's verdict on the mermaid lane may be quoted in that issue and must not be turned into a fix for the criterion. Write it all into this plan's *Outcome* section. Then close the plan out per decision 6: mark phase 6 `Complete` in the master plan's Execution table with no `Merged` cell, update `docs/plans/index.md`, and apply decision 4's rewording to the master plan's `.sfui-commit` success criterion. Note when you do that `sfui-vendor` passes on the day -- the rewording is being applied to a criterion that is green, deliberately, because it is green by the timing of the run rather than by anything this plan did; decision 4 sets out why, and Mikal confirmed it on 2026-11-25. The reworded criterion must cite #715 (*Automate the sfui re-vendor instead of waiting for the audit to notice*, open), which is where the standing obligation goes; check it is still open when you write the wording, and if it has been closed say what closed it, because an automated re-vendor would make the original criterion durably checkable and the rewording unnecessary. Re-measure the stamp against canonical as part of the step and record what you measured, rather than repeating the figure from the re-survey. Set the plan's own status to `Complete` only if every finding is resolved or declined, noting in the index row that `review-coverage` is still failing by master plan decision 5. Commit subject: "Record the consistency audit push audit." |

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| The audit passes vacuously because a range resolved to nothing. `PUSH-AUDIT.md` names this as the failure mode of a merged branch. | Three independent guards. `plan-range.sh` fails loudly if any SHA is not a commit, has no first parent, or is not an ancestor of the base branch, and the wave scripts validate *every* range rather than the first and treat a whitespace-only `AUDIT_RANGE` as fatal (`6fa22b0`), so a range that resolves to nothing cannot pass silently. 6a echoes the derived `AUDIT_RANGE` and `AUDIT_PATHS` before running, so the audited set is on the record. And 6a must still state, per merge, whether the Python gates had any material -- which turns a silent vacuous pass into an explicit "no material", the one answer a reader can check. The four ranges are each provably non-empty: the diffstats are in *Audit range*. |
| A step widens a range, edits `AUDIT_PATHS`, or re-vendors sfui to make a check green. | All three are named as prohibited in the briefs that could do them (6a, and decision 4 for sfui -- which needs no re-vendor anyway, since the check passes). 6h reproduces every finding against the tree before accepting it. |
| The security review spends its effort re-deriving the mermaid finding the survey already found, and misses the rest of the range. | 6f's brief gives it the finding, its upstream issue number and its fix commit, and asks three narrow confirmation questions instead. Its remaining budget is directed at the `contents: write` deletion and the floor items. |
| Phase 5's defect being already fixed makes the whole audit look like a formality. | It is the opposite, and 6h records it as such: the audit phase runs seven weeks after the code landed, and an exposure on a self-hosted runner was caught by an unrelated template re-sync rather than by this plan. That is a finding about the plan's own shape, and it belongs in *Outcome* where the next master plan's author will read it. |
| 6e's byte-for-byte block comparison drifts because the canonical copies moved after this plan adopted them. | Expected, and the point: `plan-push-audit-phase` is already at v4 where phase 1 adopted an earlier version, and `source-file-size` reached v2 the day before this plan was revised. 6e enumerates the blocks actually present -- ten, not the four originally assumed -- and reports the version found on both sides, so a stale block is a recorded finding rather than a surprise. Updating blocks is follow-up work, not this phase's. |
| The follow-up pull request never happens and the findings sit in the plan. | Decision 6 keeps the plan `In progress` until every finding is fixed or declined in writing. A declined finding must say why, in *Outcome*. |
| The plan sits unpushed again and its survey goes stale a third time. This has now happened twice: three weeks and 151 commits, which inverted decision 1's instruction and decision 4's premise and left two step briefs reading a file deleted five weeks before the first survey; then three weeks and 159 commits more, which retired both of the audit failures decision 7 was written about and replaced them with one that had existed for hours. The pattern is specific rather than general -- what decays is the audit's own state, not the plan's shape, which has now survived two refreshes unchanged. | Not fixable inside the plan, but cheap to detect, and the detection worked: the probe this row prescribed is what found refresh finding 14. The first thing 6a does is echo the ranges it derived, and `plan-range.sh` refuses SHAs that are not ancestors of the base branch, so a range invalidated by history rewriting fails rather than passing. Re-read *What the re-survey found* and *What the refresh found* before executing if more than a week has passed, and re-run `audit-check.py` -- its summary line is the cheapest staleness probe this plan has, and decision 7 is the part of the plan it most reliably invalidates. |

## Definition of done

Every item is checkable against the branch or against a named
command's output.

- [ ] `PUSH-AUDIT.md`'s wave 1 has been run over the union of
      the four merge ranges for `cbca9b1`, `5f3c80c`,
      `ade2788` and `54e8d08`, derived with `plan-range.sh`
      per decision 1. *Outcome* records the derived
      `AUDIT_RANGE` and `AUDIT_PATHS` verbatim and the exit
      code. No run exited 6.
- [ ] For each of those four merges, *Outcome* states whether
      `tox -eflake8` and `tox -epy3` had any material from it.
- [ ] `tox -eshellcheck` passes on the current tree, and
      *Outcome* records whether `tools/mermaid-lint.sh` as
      `54e8d08` landed it passes `shellcheck`.
- [ ] `tools/audit/wave2-mechanical.sh` has been run over the
      same union and its output recorded.
- [ ] All five judgment briefs in `PUSH-AUDIT.md` -- style,
      2a, 2b, 2c, 2d -- have been executed over the union of
      the five diffs, and each shared block that binds is
      named in *Outcome* with its verdict. A block with no
      material says "no material" rather than being omitted.
- [ ] Every shared block present in `PUSH-AUDIT.md` and
      `PLAN-TEMPLATE.md` has been diffed against its canonical
      copy in `shakenfist/development` at `origin/main`, and
      *Outcome* records the version number found on each side.
      The blocks are enumerated from the files, not from a
      count stated in this plan.
- [ ] Each of the five floor-checklist items in
      `plan-push-audit-phase` has a verdict, or a sentence
      saying why it does not apply, for kerbside and for the
      upstream landing.
- [ ] Phase 3's upstream landing has either a cited audit or
      the review from step 6g, and *Outcome* says which.
- [ ] *Outcome* records the phase 5 fork-pull-request exposure
      as a confirmed finding, with the commit that introduced
      it (`54e8d08`), the commit that fixed it (`c053cc3`),
      and a statement of whether it is closed on `develop`
      today.
- [ ] Every finding is classified blocking or advisory and
      has a disposition: fixed in the follow-up pull request,
      declined with a written reason, or filed as an issue
      with its number.
- [ ] The master plan's Execution table marks phase 6
      `Complete` with an empty `Merged` cell, and
      `docs/plans/index.md` agrees with it.
- [ ] The master plan's `.sfui-commit` success criterion
      reads as decision 4 describes, and the index row says
      `review-coverage` is still failing by master plan
      decision 5.
- [ ] *Outcome* records `audit-check.py`'s summary at the time
      of the run, and gives each failing check a disposition.
      At the refresh there were two: `review-coverage` and
      `fork-guards`.
- [ ] `fork-guards` is either tracked by an open issue whose
      number *Outcome* names, or *Outcome* records that
      decision 7's filing test was applied and why it came out
      against filing -- an issue already open, or the
      criterion too new for a daily audit run to have had its
      chance. Per decision 7, this is the one audit failure
      the phase must not silently leave untracked.
- [ ] *Outcome* records the sfui stamp measured against
      canonical on the day of the run, rather than citing the
      re-survey's figure.
- [ ] The reworded `.sfui-commit` criterion cites #715 as the
      owner of the standing decay, and *Outcome* states
      whether #715 was still open at the time of the run.
- [ ] The four master-plan corrections from the first survey
      (findings 1, 2, 3 and 7) are present in
      `PLAN-consistency-audit.md` and `docs/plans/index.md`.
- [ ] No step brief in this plan asks for `.claude/CLAUDE.md`
      to be read on the current tree; `4fb6439` deleted it.
      Every surviving mention is historical -- the *Audit
      range* table, decision 1's list of paths the phases
      shared with other work, re-survey finding 12, and the
      6c and 6e notes saying the file is gone and to read
      `AGENTS.md` instead.
- [ ] `pre-commit run --all-files` is clean.

## Outcome

Run on 2026-12-18 (AEDT) against `develop` at `b170eeb`, with
`shakenfist/development` at `2306a1d`. Nothing blocking. One
high-severity finding, historical and already remediated; the
rest advisory. Five issues filed.

### Derived ranges

`eval "$(tools/audit/plan-range.sh cbca9b1 5f3c80c ade2788
54e8d08)"` exited 0. Recorded verbatim:

```
AUDIT_RANGE=cbca9b1^1..cbca9b1 5f3c80c^1..5f3c80c ade2788^1..ade2788 54e8d08^1..54e8d08
```

```
AUDIT_PATHS=.claude/CLAUDE.md .github/actionlint.yaml
.github/workflows/mermaid-lint.yml
.github/workflows/pr-address-comments.yml
.github/workflows/pr-re-review.yml .vscode/mikal.weaudit
.vscode/mikal.weaudit-shas.json .vscode/review-scope.toml
PLAN-TEMPLATE.md PUSH-AUDIT.md REVIEWS.md docs/development.md
docs/plans/PLAN-consistency-audit-phase-01-blocks-and-stamp.md
docs/plans/PLAN-consistency-audit-phase-02-retire-addresser.md
docs/plans/PLAN-consistency-audit-phase-04-review-coverage.md
docs/plans/PLAN-consistency-audit-phase-05-diagram-discipline.md
docs/plans/PLAN-consistency-audit.md docs/plans/index.md
docs/testing.md kerbside/api/static/sfui/.sfui-commit
kerbside/tests/unit/test_render_review.py
tools/address-comments-with-claude.sh tools/flake8wrap.sh
tools/mermaid-lint.sh tools/render-review.py
tools/review-schema.json tools/shellcheck-wrap.sh
```

No run exited 6; every range resolved. `16e6173` is excluded
from the mechanical runs because its diff is three
`docs/plans/` files, and step 6e read it instead.

### Wave results

| Run | Result |
|-----|--------|
| `tools/audit/wave1.sh` over the union of four ranges | exit 0 |
| Wave 1a flake8, range-aware | passed with **no material**: "No python files remain in the end state" for all four ranges |
| Wave 1a `tox -epy3` | 1189 passed, 0 failed |
| Wave 1b (raw `print()`, bare `except`) | nothing added, no exit 3 |
| `tox -eshellcheck` | clean over 71 scripts |
| `tools/audit/wave2-mechanical.sh` | every report "(none)" |
| Historical shellcheck (`mermaid-lint.sh`, `shellcheck-wrap.sh`, `flake8wrap.sh` as landed) | clean |

Per merge, whether the Python gates had any material at all,
established with `git diff --name-status <sha>^1 <sha> --
'*.py'`:

| Merge | `tox -eflake8` | `tox -epy3` |
|-------|----------------|-------------|
| `cbca9b1` | no material -- no Python in the diff | no material |
| `5f3c80c` | no material -- two Python files **deleted** (`tools/render-review.py`, `kerbside/tests/unit/test_render_review.py`), none added or modified | no material, beyond the suite now running without the deleted file |
| `ade2788` | no material -- no Python in the diff | no material |
| `54e8d08` | no material -- no Python in the diff | no material |

The lint gate passing on no material is the honest reading.
`tox -epy3` ran the whole suite regardless of range, so its
pass says the tree is green, not that the range was tested.
`tools/mermaid-lint.sh` as `54e8d08` landed it passes
`shellcheck` cleanly, checked from a copy written out with
`git show`, as do `tools/shellcheck-wrap.sh` and
`tools/flake8wrap.sh` as `5f3c80c` left them.

### Shared blocks: verdicts and versions

Every block that binds, with its verdict. A block with no
material says so rather than being omitted.

| Block | Binds? | Verdict |
|-------|--------|---------|
| `python-version-discipline` v1 | no material -- range adds no Python | not applicable |
| `comment-proportion` v2 | yes | defensible. `tools/mermaid-lint.sh` as landed is 124 lines, 58 of them comment (~47%), and the comments are why-and-trap notes, none restating the code |
| `source-file-size` v2 | yes | no finding. Largest file the range added is 124 lines, well under the threshold, and nothing in range grew an already-large file |
| `plan-references-in-code` v1 | yes | one in-range advisory: `docs/development.md:209-211` links a phase plan as live procedure. The two instances in `tools/shellcheck-wrap.sh` were pre-existing and are already gone from `develop` |
| `functional-test-coverage` v1 | yes | no finding. The mermaid script has no CLI surface of its own and the lane is its own test; the deletion of `test_render_review.py` was correct |
| `readme-discipline` v2 | no material -- no merge touched `README.md` | not applicable |
| `llm-doc-discipline` v1 | no material -- no merge touched `AGENTS.md` or `ARCHITECTURE.md` | not applicable |
| `diagram-discipline` v1 | no material -- no diagram added in range | not applicable |
| `plan-phase-references` v1 | yes | pass. Zero hits for "phase <number>" or named people across `README.md`, `AGENTS.md`, `ARCHITECTURE.md` and `docs/` outside `docs/plans/` |
| `path-traversal-review` v1 | yes | compliant. `tools/mermaid-lint.sh` resolves each argument with `realpath --relative-to`, rejects a `../` prefix, and says why. Containment proved, not asserted |

Versions found on each side, diffed rather than eyeballed.
All twenty are byte-identical and every version matches:

| File | Blocks (local = canonical) |
|------|----------------------------|
| `PUSH-AUDIT.md` | python-version-discipline v1, comment-proportion v2, source-file-size v2, plan-references-in-code v1, functional-test-coverage v1, readme-discipline v2, llm-doc-discipline v1, diagram-discipline v1, plan-phase-references v1, path-traversal-review v1 |
| `PLAN-TEMPLATE.md` | plan-file-conventions v3, plan-push-audit-phase v5, plan-phase-landing v2, plan-status-vocabulary v1, subagent-execution-model v1, plan-planning-effort v1, subagent-step-guidance v1, subagent-model-roster v1, plan-review-checklist v1, plan-closeout-sections v1 |

The blocks were enumerated from the files themselves. This
plan's risk table names `plan-push-audit-phase` as v4; it is
v5, and the plan's prose is what is stale.

### The audit's own state at the time of the run

`python3 scripts/audit-check.py --repo-path <kerbside>
--repo-name kerbside` reports **78 checks: 63 pass, 13 not
applicable, 2 fail, 0 error**. Dispositions:

- `review-coverage` -- 135 of 390 in-scope files reviewed,
  255 needing review. Left to kerbside#227 by master plan
  decision 5, and the reason this plan can complete while it
  fails.
- `fork-guards` -- filed as kerbside#836. See *Filed*.

Neither is a defect in this plan's diff. `sfui-vendor` passes
("1 vendored sfui copy verbatim at canonical HEAD"); the
stamp was re-measured on the day at `10f61a6`, equal to
sfui's `develop` HEAD, and **#715 was open at the time of the
run**. `plan-retirement` and `review-tracking-templates`, the
two failures decision 7 was originally written about, were
failing at the 2026-11-25 re-survey and both pass now.

All twenty shared blocks in `PUSH-AUDIT.md` and
`PLAN-TEMPLATE.md` are byte-identical to canonical at
`origin/main`, versions included, verified by extracting each
and diffing rather than by eye. The risk table predicted
drift here; it did not materialise. `shakenfist/development`
#518 is an open tripwire for exactly this check.

### Floor checklist: kerbside

1. **Audited under the current runbook.** Yes, decision 2:
   today's `PUSH-AUDIT.md`, ten blocks.
2. **Unattended paths reach a human.** As landed, nothing in
   the range ran unattended; the mermaid lane's `push`
   trigger arrived later (`63920cf`). Today's lane reports to
   the Actions tab and commit status only, which is
   acceptable for a lane that gates neither tier, and
   `docs/testing.md` says how to make it gate.
3. **No secret, token, private address or path.** No secret,
   token, key, email or private hostname in any added line.
   One low finding: 11 added lines carry absolute host paths
   embedding a username, in the phase 1, 2 and 3 plan files,
   all inside sub-agent step briefs. The username is already
   public in commit metadata; the directory layout is the new
   information.
4. **Tests prove the behaviour.** The range adds no tests and
   deletes one. The deletion was correct: the deleted test
   imported `tools/render-review.py` by path and exercised
   only its two functions, so it could not outlive it.
5. **Nothing published.** Nothing in the range publishes. The
   range removes one publisher: the deleted workflow's
   14-day artefact upload of its own run log.

### Floor checklist: upstream landing

Step 6g confirmed the premise before reviewing: no push audit
in `shakenfist/development` covers `223373f`, and PR #73's
body carries *Why*, *What changed*, *Regression evidence* and
*Known narrowness* but no audit section. So this is the
review, not a citation (decision 3).

1. **Audited under the current runbook.** Yes, but only
   because step 6g did it here. The block's assumption that a
   cross-repository landing audited itself does not hold for
   #73.
2. **Unattended paths reach a human.** No material: the diff
   is a regex, a helper call and a test file, and adds no
   workflow or scheduled job.
3. **No secret, token, private address or path.** No
   material, and none found.
4. **Tests prove the behaviour.** This is the substance, and
   it found a gap. The suite itself is sound: all 8 mutants
   of the landed state were killed, and the one that removes
   the prefix group fails three tests. Its coverage has the
   hole, not its rigour. The wrapped-install test asserts
   only the pinned `skillsaw==` form, so the unpinned form
   that reads as an invocation goes unnoticed. Filed as
   development#601.
5. **Nothing published.** No material: the diff publishes
   nothing.

### The high finding, confirmed and already remediated

Phase 5 shipped a real fork-pull-request exposure in
`.github/workflows/mermaid-lint.yml`, and it is **worse than
survey finding 5 records**. As `54e8d08` landed it the lane
ran the checkout's own bash on a self-hosted VM with
`actions/checkout@v7` at its default `persist-credentials:
true`, and `tools/mermaid-lint.sh` ran `docker run` with
**no** `--network none`, mounting the repository root --
`.git/config` and its token included -- into a third-party
container. `--network none` arrived five weeks later with
`63920cf`. So exfiltration did not require editing the
script, as the survey assumed; the container was handed the
network and the credential.

Fully closed on `develop`: `head.repo.full_name` guard,
`persist-credentials: false`, SHA-pinned checkout, and the
checker moved out of the checkout into
`shakenfist/actions/mermaid-lint@main` (`078c057`). Decision
5 governs: confirmed, not reopened, and found by a template
re-sync seven weeks before this audit rather than by it.

A second instance of the same pattern turned up. The comment
`54e8d08` added at `mermaid-lint.yml:40` cited "the CI script
rule in AGENTS.md". No such rule has ever been in
`AGENTS.md`, nor in `.claude/CLAUDE.md` before `4fb6439`
consolidated it; it exists only in the author's personal
global configuration, which a contributor cannot read. It too
is gone from `develop`, removed incidentally by `078c057`.

Two defects phase 5 landed, both fixed by unrelated later
work rather than by this plan. That is this audit's most
durable result: a push audit at the end of a plan runs too
late to be the thing that catches what the plan shipped.

### Filed

| Issue | What |
|-------|------|
| kerbside#836 | `fork-guards`: 20 fork-reachable jobs, no `.github/fork-posture.json` |
| development#598 | `check_github_security()` does not check Dependabot |
| development#599 | `check_github_security()` returns pass when its API call fails |
| development#600 | `review-coverage` counts a mark without checking it was signed |
| development#601 | `SKILLSAW_RUN_RE` matches an unpinned wrapped install as an invocation |

The middle three are the master plan's *Future work* items.
Step 6e established that none had ever been filed, across all
of `shakenfist/development`'s issues open and closed, so
closing this plan would have dropped all three.

development#601 is a live defect in what phase 3 shipped: an
unpinned `skillsaw` continuation line reads as an invocation,
so a repository that installs the linter and never runs it
passes the CI half of its own audit. The landed regex is not
the single-anchor form this plan recorded; that claim is
corrected at source. Mutation testing killed all 8 mutants,
so the suite is sound and this is a coverage gap rather than
a broken guard.

kerbside#836 was filed rather than left to the audit. Decision
7's test says to wait for "at least one daily audit run", and
there is no daily run: `consistency-audit.yml` is weekly by
deliberate choice, its own comment recording that a daily run
"filed and closed issues faster than the fleet could absorb
them". The test existed to avoid racing the audit to a
same-day duplicate. With the next run days away there is no
duplicate to race, so the condition it guarded cannot arise
and waiting would only leave a failing check untracked --
which is what decision 7 exists to prevent. Filed on that
reading, with the duplicate risk noted in the issue.

### To fix in the follow-up pull request

None blocking; all advisory, and none is a defect in this
plan's diff except where marked.

- `docs/testing.md:122` describes the mermaid lane as
  "pull_request and push to `develop`", path-filtered to
  `**.md` excluding `REVIEWS.md`. The workflow also pushes on
  `main` and filters on `.github/workflows/mermaid-lint.yml`
  and `tools/mermaid-lint-exclude`.
- `docs/development.md:188` calls the consistency audit
  daily. It is weekly. This is the only instance outside a
  plan archive, and the one worth fixing.
- `docs/development.md`'s subcommand list omits `import`,
  which `tools/review-tracking.sh` offers and
  `prune-reviews.yml` runs.
- `docs/development.md:209-211` links a *phase* plan as live
  procedure for tranche ordering. `plan-phase-references`
  prefers the master plan, and a phase-plan link breaks at
  retirement.
- `PUSH-AUDIT.md:555-559` and `ARCHITECTURE.md:220` cite six
  protocol documents at paths that predate their move under
  `docs/spice/`. Pre-existing, not in range.
- The 11 absolute host paths of floor item 3. Note that a
  sibling checkout has no repository-relative path, so the
  fix is to name the repository and let the reader locate
  their own clone, not to rewrite the paths. This plan's own
  three instances were removed when the record was written,
  so the advisory covers the phase 1, 2 and 3 files only.
- `tools/mermaid-lint-exclude` is absent though the template
  mandates it.

### What the follow-up pull request did

Written 2026-12-19, after this phase merged as 4382a5b7a4
(#837), which is the commit the master plan's `Merged` cell
now carries.

Six of the seven advisories were fixed. The seventh was
wrong: `tools/mermaid-lint-exclude` is **optional**, not
mandated. The template's own table calls it "Optional,
written by the adopting repository", and the
`mermaid-lint-ci` specification says that an exclusion
dropping no tracked markdown file fails the run, so the
empty file this advisory asked for would have broken the
lane it was meant to satisfy. The absence is correct, and
the workflow's path-filter entry naming the file is correct
too: it is there so that adding an exclusion later runs the
lane that acts on it.

Three of the six were undercounted, each in the direction of
there being more to fix than the advisory said:

- the audit is called daily in **two** places in
  `docs/development.md`, not one -- the review-coverage
  paragraph and the `sfui-vendor` paragraph. A third
  instance, in `kerbside/api/static/sfui/README.md`, is
  sfui's own prose inside the vendored tree: correcting it
  here would read as drift to `tools/vendor.sh --check` and
  to the `sfui-vendor` audit, so it is filed upstream as
  shakenfist/sfui#96. The audit went weekly on 2026-10-02
  (shakenfist/development 33def50), so every one of these
  was true when it was written and went stale on that date.
- the pre-`docs/spice/` protocol citations are in **three**
  files, not two: `PLAN-TEMPLATE.md` carries a pair the
  advisory missed. All three now name the directory rather
  than enumerating pages, which cannot go stale again as
  pages are added. The two remaining hits are in a Complete
  plan and a phase plan, which are historical records.
- the absolute host paths number **thirteen**, not eleven.

That pattern is the follow-up's own finding about the audit:
a count that comes from a reader's report is a sample rather
than an inventory, and a follow-up that trusts the number
instead of re-running the grep leaves work behind. Every
one of these was found by re-deriving the count before
fixing anything.

Two further items were swept in as the same defect class,
rather than filed. The by-hand subcommand list in
`docs/development.md` had drifted from
`tools/review-tracking.sh` by two subcommands, not the one
the advisory named -- `scope-orphans` was missing as well as
`import` -- and the same paragraph credited the
`prune-reviews` workflow with running `prune` alone, when it
runs `prune` and `import`, after every push and daily.

The tranche ordering was moved into `docs/development.md`
rather than relinked. The advisory asked for the master plan
in place of the phase-plan link, but the ordering is not in
the master plan, and the audit specification requires a
rewording to preserve the information rather than delete it.
Its counts were deliberately dropped: scope has grown from
227 files to 390 since phase 4 measured them, so reproducing
them would have shipped numbers already wrong by a factor of
three. The page now says why no counts are given and keeps
the one-liner that derives the current list.

Found and not fixed here, because it predates this plan and
filed instead: `tools/direct-qemu/rebuild-sextant-qcow2.sh`
hard-codes an absolute host path as the default
`SEXTANT_REPO`, which is the same defect as floor item 3 but
in a committed tool rather than in prose, and four more
instances sit in the proxmox-source phase plans (#853).

One check failed against the follow-up branch that did not
exist when the audit ran: `merge-process`, whose criterion
landed in shakenfist/development as 1bae80e on 2026-12-18,
taking the audit from 78 checks to 79. It is filed as #852
rather than left for the weekly run, on the same reasoning
decision 7 settled on. It is not a defect in this plan's
diff.

The line between what was rewritten and what was left: a host
path is wrong for every reader, so it was removed from completed
plans too; a path that was correct when written and has since
moved is part of the record, so those citations stay.

### Declined, and why

- **Re-fixing the mermaid exposure.** Decision 5. The fix is
  merged; claiming the audit found it would be false.
- **The `.vscode/review-scope.toml` exclusion of
  `.github/exported-config/*`.** That archive records the
  repository's own branch protection, so excluding it puts
  the artefact that would show a posture regression outside
  the review queue. The stated reason -- the settings are
  reviewed on GitHub -- is defensible, and the archive is
  machine-written, so a human attestation is weak evidence.
  Recorded rather than changed.
- **`scope-orphans` has no gate.** Nothing in
  `.pre-commit-config.yaml`, `tox.ini` or `.github/` runs it;
  enforcement is the weekly `review-scope-completeness`
  audit. It fails loudly on malformed input rather than
  reporting a false clean, which is the property that
  matters.
- **The `@main` reference in the mermaid action.** Mutable
  tag on a self-hosted runner: supply-chain, outside this
  range, and the template's own decision.

### Corrections made to this plan at source

Four, found by the steps themselves and applied as the audit
ran: the skillsaw regex is not the single-anchor form
(step 6g); kerbside *has* adopted the source-size ratchet,
where the 6c row said it had not (step 6c); `plan-push-audit-
phase` is at v5, not the v4 the risk table names (step 6e);
and the plan's "daily" audit is weekly. Step 6c also
corrected two corrections the management session had put into
its brief -- the mermaid script *was* already a template copy
when phase 5 landed it, and the stale plan references in
`tools/shellcheck-wrap.sh` are already gone from `develop`,
so there was nothing to file.

## Future work

Nothing beyond the five issues in *Filed* and the advisories
in *To fix in the follow-up pull request*. The master plan's
three upstream *Future work* items are now
`shakenfist/development` #598, #599 and #600, and its
`review-coverage` entry remains kerbside#227 by master plan
decision 5.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the
work you intend to do aligns with that plan.

There is one gate in this phase. Steps 6a to 6g only read and
report, so they need no approval beyond the plan. Step 6h
both records the outcome and closes the plan out, and three
of its actions are expensive to undo: rewording the master
plan's sfui success criterion (decision 4), filing the
`fork-guards` issue (decision 7), and setting the plan's
status to `Complete`.

Decision 4's direction has been settled -- it was put to
Mikal on 2026-11-25, with the premise inverted by the
re-survey, and he chose to keep the rewording -- so the gate
is now on the *wording* rather than on the choice. Bring the
proposed text of the reworded criterion, the proposed issue
body, and the index row to the management session and to
Mikal before committing them. The alternative decision 4
names, leaving the criterion alone and recording it green,
remains reversible up to the moment the phase lands.
