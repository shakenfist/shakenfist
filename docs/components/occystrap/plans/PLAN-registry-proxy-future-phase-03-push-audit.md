# Phase 3: Push audit

The last phase of
[PLAN-registry-proxy-future.md](/components/occystrap/plans/PLAN-registry-proxy-future/). It runs
this repository's [PUSH-AUDIT.md](https://github.com/shakenfist/occystrap/blob/develop/PUSH-AUDIT.md) over the
accumulated work of phases 1 and 2, and closes the plan out.

## Planning effort

**High.** Not because the audit is intricate to describe, but because
scoping it is the whole job: the range has to be right, the runbook's
sixteen blocks have to be split across sub-agents without leaving a
gap between them, and the one finding the survey has already half-found
-- `occystrap/proxy.py` crossing the 1500-line threshold -- has a fix
that could swallow the phase. The master plan sets no review effort for
this phase.

## Scope

In:

* A read of the accumulated diff of phases 1 and 2 against `develop`,
  across five dimensions (decision 2), covering all sixteen blocks of
  `PUSH-AUDIT.md`. The whole plan's work is audited, not phase 2 alone.
* The mechanical half of the runbook -- the greps, `flake8`,
  `pre-commit`, `pip install -e .` and `tox` -- run once and handed to
  the dimensions as evidence (step 3a).
* Independent re-verification of every finding in the management
  session, then triage with the operator.
* Filing the findings taken as issues, and narrowing issue #220, which
  the survey found half-stale (decision 9).
* The record in the master plan's new "Push audit" section: the scope,
  the exact re-runnable diff command, a verdict for each of the sixteen
  blocks, and a disposition for every finding.
* Closing the plan out, if and only if the audit finds nothing to fix
  (decision 8).

Out:

* **Code outside this plan's two landings**, except where a finding
  shows this plan's code relies on it wrongly. The diff is the subject;
  `develop` is the reference.
* **The two phase plan files as audit subjects.** They record what was
  decided and measured at a moment, and retro-editing them destroys the
  only account of why a choice was made. Factual bookkeeping is
  different and was already done in this phase's close-out commit: the
  phase 2 plan's Definition of done was ticked where the tree supports
  it and its stale "one-line change" wording corrected. No further
  edits (decision 3).
* **Issues #215, #218 and #221.** All three are already tracked and
  none is in this plan's diff. The audit cites them where a block asks
  whether deferred work is written down, and does not fix them.
* **The `/stats` endpoint.** The master plan's Deferred Work explains
  why phase 2 did not build it and names the decision it still needs.
  An audit is not where that decision gets taken.
* **Adding mypy, and raising `requires-python`.** The runbook expects
  mypy to be clean and this repository has none. Both are stated, not
  satisfied (decision 5).
* **Fixing anything.** Findings land as their own pull request after
  this one merges, per `PLAN-TEMPLATE.md`'s `plan-phase-landing` block
  (decision 7). This pull request is the audit and its record, and
  changes no code.
* **Moving anything out of `occystrap/proxy.py`.** Decided at the back
  brief: the audit records the size finding and files an issue, and
  moves nothing (decision 4).
* **Writing a runbook.** Unlike the fleet's other push-audit phases,
  occystrap has `PUSH-AUDIT.md`, so the shared block's "no runbook"
  escape does not apply and the audit follows the runbook it has.

## What the survey found

Surveyed against `develop` at `dc4aa1c` on 2026-12-04, before this plan
was written. The master plan's description of phase 3 is a single
sentence, so there was little in it to be stale; the survey's value was
in the range, the runbook and the diff. **No defect was found in the
code diff itself**: no plan references in code, no TODO or FIXME in
added lines, nothing over 120 columns, no syntax newer than the `>=3.7`
floor, and no cross-phase duplication. That is a real result and it
lowers what the audit should expect to find.

Eight corrections were made at their source as part of this phase's two
planning commits, so a later step does not redo them:

1. **The phase 2 row was open.** `PLAN-registry-proxy-future.md`'s
   Execution table read `In progress` with an empty `Merged` cell;
   `dc4aa1c` (#219) had merged. Closed out.
2. **The master plan's status paragraph** said the functional tests
   "are phase 2 and are the only work item still open". Corrected: both
   landed, and the audit is the open phase.
3. **`docs/plans/index.md:32`** listed phase 2 without `(complete)`.
4. **`occystrap/proxy_paths.py` and `occystrap/tests/test_proxy_paths.py`
   are absent from the master plan entirely** -- not in Files Modified,
   not in the prose. They arrived in phase 1's review round as
   `f6e7a76` ("Answer rejected V2 paths instead of renaming them"), 118
   and 293 lines, and are cited only in the phase 1 plan at
   `PLAN-registry-proxy-future-phase-01-freshness.md:622`,
   `ARCHITECTURE.md:23` and `docs/internals.md:466`. Added to Files
   Modified. This is the survey's most consequential find and
   decision 3a turns on it.
5. **`PLAN-registry-proxy-future.md:162`** heads the layer cache tests
   "Test class: `TestLayerCacheProxy` (in `test_proxy.py`)". They landed
   in `occystrap/tests/test_proxy_layer_cache.py`, as
   `TestBuildOutputLayerCache` and `TestPushSharesLayerCache` -- which
   the plan's own text eighteen lines earlier says had to happen,
   because the size ratchet pins `test_proxy.py`. Corrected.
6. **`PLAN-registry-proxy-future.md:129-132`** says `occystrap/proxy.py`
   "is 1400 lines against the 1500-line threshold". True when written,
   before phase 1. It is now 1520. Qualified as historical rather than
   rewritten, since the constraint is why `proxy_freshness.py` exists.
7. **Issue #220 is half-stale.** Its first defect, a 404 after a
   started 200, was fixed by `6dc4146` before #219 merged. Its second,
   a decoded body behind a verbatim `Content-Length`, is still real.
   Decision 9.
8. **The master plan named no issue numbers** for the work phase 2
   deferred. #218, #220 and #221 are now cross-referenced from the
   phase 2 plan's Definition of done.

One class of staleness was found and deliberately **not** corrected:
every `occystrap/proxy.py:NNN` citation in the master plan was written
against an earlier version of that file, which has since grown by 120
lines, so most have drifted. Chasing them is churn against a document
whose line references are already dated by the surveys above it, and
the audit's own findings cite `develop`, not the plan.

### What the two phases did to each other: nothing

This is the question the shared block says the accumulated diff exists
to answer, and the honest answer here is that it found nothing. No
helper or constant is defined twice across the two phases' additions
(`_FakeHandler` appears in `test_proxy_layer_cache.py:24` and
`test_proxy_paths.py:26`, but both are phase 1 and they wrap different
methods). No test module duplicates another's coverage; phase 2's only
edit to a phase 1 test file is two lines in `test_proxy_freshness.py`.
No documentation page that phase 1 wrote was made wrong by phase 2.
`--upstream-check-interval` is documented in `main.py:1116`,
`docs/command-reference.md:172` and `docs/internals.md`, and correctly
absent from `README.md`.

The dimensions still run. A survey looking for cross-phase damage with
a grep is not the same as five readers with the runbook in hand, and
this is the evidence a clean audit is built from rather than a reason
to skip it.

### The range

`git log --first-parent --oneline b91b43e^1..dc4aa1c` is exactly two
commits: the two phase merges. No commit of this plan landed directly,
and no unrelated work landed between them -- #204 to #214 all fall
before `b91b43e^1` (which is `3a2ef85`, PR #214). The range is clean,
which is unusual and worth saying: there is nothing to exclude.

| Phase | Merge | Files | Lines |
|---|---|---|---|
| 1 | `b91b43e` (#216) | 18 | +3622 / -270 |
| 2 | `dc4aa1c` (#219) | 13 | +1801 / -95 |

Production code added or changed, with the plan files and the phase 1
and 2 doc changes excluded: `occystrap/proxy_freshness.py` (+560, new),
`occystrap/proxy_paths.py` (+118, new), `occystrap/proxy.py` (353
changed in phase 1, a further 99 in phase 2), `occystrap/inputs/registry.py`
(+28) and `occystrap/main.py` (10 changed). Tests added:
`test_proxy_freshness.py` (+1039), `test_proxy_paths.py` (+293),
`test_proxy_streaming.py` (+318), `test_proxy_layer_cache.py` (+178),
`test_registry_input_digest.py` (+139) and
`deploy/occystrap_ci/tests/test_pull_through.py` (+513). So roughly 1,160
lines of new production code against 2,480 lines of new tests.

`occystrap/proxy.py` went 1400 lines (`b91b43e^1`) to 1459
(`b91b43e`) to 1520 (`dc4aa1c`), crossing the ratchet's 1500-line
threshold in phase 2's review round, with `1520 occystrap/proxy.py`
hand-added to `tools/source-size-baseline:13`. Decision 4.

### What the runbook asks

`PUSH-AUDIT.md` is 348 lines: six `##` sections and ten embedded
shared blocks, sixteen audit blocks in all. **Corrected during
execution, 2026-12-04:** the survey counted nine shared blocks and so
reported thirteen in all, and this plan repeated the figure.
`grep -c 'shared-block: '` is 10 and `grep -c '^## '` is 6. The verdict
table below always had sixteen rows, so only the prose and the count in
the definition of done were wrong. It defines no output
format and no findings-recording convention -- those come from
`PLAN-TEMPLATE.md:65-135` -- so this plan supplies the format.

| Block | Lines | Needs |
|---|---|---|
| Code quality | 4-14 | Judgement; 13-14 greppable |
| comment-proportion v1 | 16-36 | Judgement, advisory findings only |
| source-file-size v2 | 38-89 | Judgement plus `tools/source-size-ratchet.py` |
| plan-references-in-code v1 | 91-123 | Grep |
| Style conformance | 125-135 | Judgement against `AGENTS.md` |
| python-version-discipline v1 | 137-158 | Grep plus judgement |
| Tests | 160-169 | Three commands plus judgement |
| functional-test-coverage v1 | 171-195 | Judgement |
| Documentation | 197-286 | Judgement, some grep |
| readme-discipline v1 | 211-227 | Judgement |
| llm-doc-discipline v1 | 229-251 | Judgement |
| diagram-discipline v1 | 253-281 | Read the doc diffs |
| plan-phase-references v1 | 287-308 | Grep |
| Security review | 310-316 | Judgement |
| path-traversal-review v1 | 318-343 | Judgement |
| Build verification | 345-348 | Two commands |

Four of its asks do not apply, and the audit says so rather than
returning a silent pass:

* **`docs/pipeline.md` (203-204).** The diff adds no pipeline
  component and touches no pipeline module.
* **CLI and pipeline conventions (128-133).** Only
  `--upstream-check-interval` is in scope; the pipeline ABCs and
  `ImageElement` are untouched.
* **Registry auth (134-135).** Phase 1's 28 lines in
  `inputs/registry.py` expose `manifest_digest`, not auth. The
  freshness probe's credentials are described at
  `docs/internals.md:464` and are in scope for dimension E, but the
  `inputs/registry.py` auth *pattern* is not changed.
* **readme-discipline (211-227).** `README.md` is not in the diff.

And two it asks for that this repository cannot satisfy:

* **mypy (149-151).** There is no mypy config in `pyproject.toml`,
  `tox.ini` or `.github`. Decision 5.
* **`flake8 --max-line-length=120 occystrap/` (167-168).** `tox -eflake8`
  runs `tools/flake8wrap.sh -HEAD`, which checks only the files in the
  HEAD patch. The literal command must be run by hand; step 3a does.

## Decisions

1. **What the audit reads.** The union of the two merges' diffs against
   their first parents:

   ```bash
   git diff b91b43e^1 b91b43e
   git diff dc4aa1c^1 dc4aa1c
   ```

   The command goes in the plan and in the record so a reader can
   re-run it and get the same files. Three rules on top of it:

   * **Findings are judged against the code at `develop`, not against
     the diff.** A later phase may have fixed an earlier one's defect,
     and phase 2 did exactly that to an eight-month-old bug.
   * **Whole files are read where the diff touches them**, as
     source-file-size (63-70) requires. The diff of `proxy.py` is 452
     lines across two phases; the file is 1520 and the question the
     block asks is about the file.
   * **Tests are read as evidence of what is guarded**, not audited for
     style. With 2,480 new test lines against 1,160 of production, a
     dimension that spends itself on test style will return nothing
     useful.

2. **Five dimensions, one read-only sub-agent each, run in parallel
   after one mechanical step.** The sixteen blocks are grouped so that
   each dimension has a single question and no block falls between two.

   * **A. Code quality, reuse and conventions.** Code quality (4-14),
     comment-proportion (16-36), style conformance (125-135),
     python-version-discipline (137-158). Target: the 678 new
     production lines in `proxy_freshness.py` and `proxy_paths.py`, and
     the 452 changed lines of `proxy.py`. Specifically whether
     `proxy_freshness.py` reimplements anything `proxy.py` or
     `inputs/registry.py` already does, since it was extracted *from*
     `proxy.py` under size pressure, which is how a near-duplicate
     gets made.
   * **B. Source file size.** source-file-size (38-89), alone. It has
     its own agent because it has a live finding waiting for it
     (decision 4) and because it is the one block that requires reading
     whole files rather than a diff. Also in its remit:
     `test_proxy_freshness.py` at 1039 lines, over the block's 800-line
     "candidate to split" mark; and whether any hunk in the diff
     shrinks a baselined file by deleting rationale comments, which the
     block names as a finding in itself (80-88).
   * **C. Tests and coverage.** Tests (160-169),
     functional-test-coverage (171-195). The central question is the
     block's own: which functional test fails before the change and
     passes after. This plan has an unusually good answer and an
     unusually bad history -- phase 2's functional tests found a
     production bug on their first real run that eight months of unit
     tests had missed, *because* those unit tests mocked
     `iter_content` and a `MagicMock` answers any attribute. The
     dimension looks for the same shape elsewhere in the diff: a test
     whose subject is mocked. #221 is the known gap it should cite.
   * **D. Documentation.** Documentation (197-286), readme-discipline,
     llm-doc-discipline, diagram-discipline (253-281),
     plan-phase-references (287-308). Target: `docs/internals.md`
     (+143 in phase 1) and `docs/development.md` (63 changed in phase
     2) as the two pages that grew; whether `proxy_paths.py` is
     described anywhere a user or an agent would find it; whether
     `AGENTS.md`'s and `ARCHITECTURE.md`'s growth is justified against
     llm-doc-discipline; and the "is all deferred work listed in a plan
     file" check (284-285), which #218, #220 and #221 now answer.
   * **E. Security and paths.** Security review (310-316),
     path-traversal-review (318-343). Target, in order:
     `occystrap/proxy_paths.py`, which parses client-supplied registry
     V2 paths, was added in a review round, and is described in no
     plan; then the freshness probe's URL construction in
     `proxy_freshness.py`, which builds an upstream URL from a
     client-supplied repository and tag; then whether any new
     filesystem path is built from outside data. `safe_path_join` is
     referenced nowhere in `proxy*.py`, and whether that is correct or
     a gap is this dimension's call.

   The grep-only blocks (plan-references-in-code,
   plan-phase-references) and the commands (flake8, pre-commit, tox,
   `pip install -e .`) are deterministic and are run once in step 3a,
   not five times in parallel. Their output is handed to B, C and D as
   evidence.

3. **`occystrap/proxy_paths.py` and its tests are first-class audit
   subjects, and dimension E reads them hardest.** A 118-line module
   that parses untrusted input, arrived in a review round, and appears
   in no plan is precisely what a push audit exists to catch -- and it
   got past two phases' reviews into `develop`. The planning commit
   adds it to the master plan's Files Modified so the next reader finds
   it; the audit treats its absence from the plan as already-found and
   spends its effort on the code.

4. **`proxy.py` at 1520 lines is the audit's one pre-identified
   finding. It is recorded and filed as an issue, and nothing is
   moved.** The facts are settled: the file crossed the 1500-line
   threshold in phase 2's review round and
   `tools/source-size-baseline:13` was hand-raised to
   `1520 occystrap/proxy.py`, with the reason given in PR #219's body,
   which is what source-file-size (68-70) requires. So the *process*
   was followed and the audit does not re-litigate phase 2.

   **Revised at the back brief, 2026-12-04.** This decision originally
   scoped a fix into this pull request: moving one cohesive block out
   of `proxy.py` with no behaviour change, the freshness call sites or
   the path handling, with the operator choosing the block at the 3c
   gate. The operator chose to record the finding, file an issue and
   move nothing, which decision 7's correction makes the only coherent
   answer anyway -- this pull request changes no code at all.

   The reasoning that argued for the move still stands as the issue's
   justification, and dimension B should write it into the finding so
   the issue carries it: the ratchet pins the file at exactly 1520, so
   the next person to add a line must either raise the baseline again
   or do the split under time pressure inside someone else's review
   round, which is how it reached 1520. An issue is where that bill
   gets owned rather than handed to a stranger silently. Splitting a
   1500-line request handler deserves its own plan, and the issue is
   how it gets one.

5. **mypy and the `>=3.7` floor are stated, not satisfied.** The
   runbook expects mypy clean on new code and there is no mypy in this
   repository; adding a type checker to satisfy an audit is a feature,
   not a fix. `pyproject.toml:17` declares `requires-python = ">=3.7"`,
   and the survey confirmed the diff introduces no newer syntax, so the
   diff complies with a floor that is itself questionable in 2026.
   Both go in the record as stated gaps. Whether either deserves an
   issue is the operator's call at 3c; neither is this phase's work.

6. **Every finding is re-verified in the management session before it
   is recorded.** A sub-agent's finding is evidence, not a verdict. The
   management session re-reads the cited code and either reproduces the
   finding or rejects it with the reason, merges duplicates across
   dimensions, and grades each on the fleet's scale: Severe, High,
   Moderate, Minor. A dimension that returns findings without naming
   the files it read is re-run, not recorded -- an audit that read
   nothing and found nothing is indistinguishable from a clean one.

7. **No fix lands in this phase's pull request. Findings land as
   their own pull request after this one merges.** This is
   `PLAN-TEMPLATE.md`'s `plan-phase-landing` block: that follow-up
   pull request is the carrier which records *this* phase's merge
   commit and marks the plan `Complete`, which an audit cannot do for
   itself.

   **Corrected at the back brief, 2026-12-04.** This decision
   originally read "Fixes land in this phase's pull request, with two
   exceptions", copied from a precedent audit plan in another
   repository that deviates from the shared block. It was wrong, and
   wrong in a way that would have cost the plan its own record: an
   audit carrying its own fixes cannot cite the merge commit of the
   pull request that carried them, which is the entire reason the
   `Merged` column exists.

   Two consequences for the steps. There is no fix step, so the step
   table is four rows rather than five. And a finding whose fix needs
   the functional suite against two real registries is no longer this
   phase's problem to verify -- the follow-up pull request verifies
   it, and this host can, with two `docker run` commands and
   `tools/push-pull-through-tags.sh` as `docs/development.md:102-143`
   describes.

8. **Whether this phase closes the plan out depends on what the audit
   finds, and the step 3d brief carries both branches.** It is the
   last row, so no next phase will carry its close-out. Per
   `plan-phase-landing`:

   * **Audit finds nothing to fix.** There is no carrier pull request
     and none is opened for the sake of one cell. This phase sets its
     own `Status` and the plan's `index.md` row to `Complete` in this
     pull request, and leaves `Merged` empty. It is the only row in
     any plan permitted to omit one.
   * **Audit finds something.** This phase sets its own row to
     `Complete` -- the audit *is* done -- but the plan's `index.md`
     row stays `In progress`, because the plan is not complete until
     every finding is resolved or declined in writing. The follow-up
     pull request records this phase's merge commit, resolves or
     declines each finding, and marks the plan `Complete`.

   Either way, every finding is written into the master plan's record
   with its disposition, and a declined finding says why and names its
   issue, where the next reader will find it.

9. **Issue #220 is narrowed before the audit cites it.** It currently
   describes two defects, and `6dc4146` fixed the first one before #219
   merged. An audit that cites a stale issue as evidence of coverage is
   citing nothing. Step 3c edits it to the `Content-Length` half and
   notes the commit that resolved the other. This is a one-line issue
   edit, not scope creep into the fix.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | low | haiku | none | The mechanical half. See brief 3a. No commit. |
| 3b | high | opus (x5, parallel) | none, read-only | One sub-agent per dimension, A to E. See brief 3b. No commit. |
| 3c | high | management session | n/a | Re-verify, dedupe, grade, triage with the operator. **The gate.** File the findings as issues and narrow #220 per decision 9. No commit. |
| 3d | low | sonnet | none | Record the audit. See brief 3d. Commit: "Record the registry proxy push audit." |

Four rows, not five: decision 7's correction removes the fix step. Run
`pre-commit run --all-files` from the worktree root after 3d.

### Brief 3a: the mechanical half

Read-only except for a scratch venv. Run each of these from the
worktree root and capture the full output to
`$SCRATCHPAD/audit-3a-<name>.txt`, then report each with its exit
status. Do not fix anything; a failure is a finding for 3c.

```bash
# plan-references-in-code (PUSH-AUDIT.md:91-123)
grep -rniE 'phase [0-9]|PLAN-[a-z-]+\.md' occystrap/ deploy/ tools/ .github/
# plan-phase-references (PUSH-AUDIT.md:287-308)
grep -rniE 'phase [0-9]' README.md docs/ --include='*.md' | grep -v '^docs/plans/'
# TODO markers and long lines in the added lines only
git diff b91b43e^1 dc4aa1c -- occystrap/ deploy/ tools/ | grep -nE '^\+.*(TODO|FIXME|XXX)'
# the literal flake8 the runbook asks for, not tox -eflake8
tox -e flake8 --notest 2>/dev/null; .tox/flake8/bin/flake8 --max-line-length=120 occystrap/
# the full suite and the hooks
tox -epy3
pre-commit run --all-files
# build verification (PUSH-AUDIT.md:345-348), in a throwaway venv
python3 -m venv "$SCRATCHPAD/audit-venv" && "$SCRATCHPAD/audit-venv/bin/pip" install -e .
# sizes, for dimension B
python3 -I tools/source-size-ratchet.py; wc -l occystrap/*.py occystrap/tests/*.py
```

Non-obvious constraints. `tox -eflake8` runs
`tools/flake8wrap.sh -HEAD`, which checks only files in the HEAD patch,
so the literal `flake8 --max-line-length=120 occystrap/` must be run
separately -- that is why the brief builds the env and calls the binary
directly. `tox -epy3` is a full `stestr` run and takes minutes. Do not
run the functional suite; it needs two registries and is step 3d's
business if a fix touches it.

### Brief 3b: the audit, one sub-agent per dimension

Five read-only sub-agents, launched in one message. Each gets: the
repository path; the two diff commands from decision 1; its dimension's
blocks from decision 2 **with the `PUSH-AUDIT.md` line numbers**, so it
reads the runbook rather than inventing the criteria; step 3a's captured
output; and the two paragraphs of *What the survey found* that bear on
it. Each brief must say:

* **Read and change nothing.** No edits, no commits, no `gh` writes, no
  worktree. Findings only.
* **What the survey already established, and that it is not a finding.**
  Repeating "`proxy_paths.py` is missing from the master plan" or
  "`proxy.py` is 1520 lines" back at the management session is wasted
  effort; both are in this plan. The dimension's job is what a grep
  could not see.
* **Judge against `develop`, not the diff** (decision 1).
* **Name the files you read, with line counts.** A dimension that
  returns no evidence of reading is re-run (decision 6).
* **Every finding carries a `file:line` that exists at `dc4aa1c`, a
  concrete failure scenario, and a proposed fix with its blast
  radius.** A finding without a scenario in which something goes wrong
  is an opinion.
* **Return "nothing found" explicitly** where that is the answer. The
  survey already found the diff unusually clean, so a clean dimension
  is a plausible result and must be distinguishable from a lazy one --
  which is what the file list is for.

### Brief 3d: the record

Add a `## Push audit` section to
`PLAN-registry-proxy-future.md`, before `## Verification`, carrying:

* the scope and the two diff commands from decision 1, verbatim and
  re-runnable;
* a verdict for each of the sixteen blocks in the *What the runbook
  asks* table -- a finding, a clean pass, or a sentence saying why the
  block does not apply;
* every finding, graded, with its disposition: fixed in this pull
  request and the commit that did it, or declined with its issue number
  and the reason;
* the stated gaps from decision 5;
* where the audit found nothing, one sentence saying so. That is a real
  result, and a run of them is the evidence the shared block wants for
  making the phase conditional.

Then set the phase 3 row's `Status` to `Complete` and leave its
`Merged` cell empty -- the only row permitted to omit one. Whether the
plan itself reaches `Complete` depends on the audit, and decision 8
carries both branches: `Complete` in `docs/plans/index.md` and in the
master plan's opening `Status:` line if the audit found nothing to fix,
or `In progress` with the follow-up pull request named as the carrier
if it did.

This step changes no file outside `docs/plans/`. If it wants to, that
is a finding for the record, not an edit.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The `proxy.py` size finding turns into a refactor and swallows the phase. | Settled at the back brief: it is recorded and filed as an issue, and nothing moves. This pull request changes no code, so the risk is closed rather than mitigated. |
| A clean audit is indistinguishable from an audit that read nothing. The survey already found the diff clean, so this is the likeliest failure here. | Every dimension names the files it read with line counts (decision 6, brief 3b). The management session rejects and re-runs a dimension that cannot show its reading. |
| Five sub-agents report the same finding, or report what this plan already says. | Briefs state what the survey established and that it is not a finding; 3c dedupes across dimensions before anything is recorded. |
| A fix breaks the pull-through path, which unit tests mocked for eight months without noticing. | Not this phase's risk: no fix lands here (decision 7). Carried forward to the follow-up pull request, which must run the functional suite against two real registries for any change to `_proxy_downstream_response` or the manifest handlers. This is the one repository where that excuse has already failed once. |
| The audit record quotes private data, a host name or a token out of the diff or a log. | The record holds verdicts, paths, commands and counts only. The private-data probe set runs over the text this phase adds before it is committed. |
| The audit cites #220 as its coverage of a bug that is half-fixed. | Decision 9: #220 is narrowed at 3c, before the record is written. |

## Definition of done

Falsifiable items:

* [ ] The master plan has a `## Push audit` section whose diff commands
      are `git diff b91b43e^1 b91b43e` and `git diff dc4aa1c^1 dc4aa1c`,
      and re-running both produces the file lists in *The range* above
      (18 and 13 files).
* [ ] That section carries sixteen verdicts, one per block in the *What
      the runbook asks* table. A block that does not apply has a
      sentence saying why, not a silent pass.
* [ ] Every finding recorded names a `file:line` that exists at
      `dc4aa1c`, and every one has a disposition: an issue number, or
      a sentence declining it with a reason. No finding is marked
      fixed, because this pull request changes no code (decision 7).
* [ ] `git diff develop --stat` lists files under `docs/plans/` only.
* [ ] Five dimension reports exist and each names the files it read.
      No dimension recorded a finding without one.
* [ ] `flake8 --max-line-length=120 occystrap/` was run literally -- not
      via `tox -eflake8` -- and its output is in the record.
* [ ] `pip install -e .` succeeded in a fresh venv, and `tox` passed.
      Both outputs are in the record.
* [ ] `pre-commit run --all-files` passes in the worktree at the tip of
      this branch.
* [ ] `occystrap/proxy_paths.py` and
      `occystrap/tests/test_proxy_paths.py` appear in the master plan's
      Files Modified table.
* [ ] `occystrap/proxy.py` is still 1520 lines and its
      `tools/source-size-baseline` entry still reads
      `1520 occystrap/proxy.py`: nothing was moved (decision 4). An
      issue exists for the split, and the record names it.
* [ ] Issue #220 no longer presents the 404-after-a-started-200 defect
      as open, and names `6dc4146` as what fixed it.
* [ ] `git diff develop -- README.md docs/` adds no new ASCII diagram
      (diagram-discipline, `PUSH-AUDIT.md:253-281`).
* [ ] The master plan's phase 3 row reads `Complete` with an empty
      `Merged` cell, the only row permitted to omit one. The plan's own
      status in `docs/plans/index.md` and in the master plan's opening
      `Status:` line matches decision 8's branch for what the audit
      found, and the two agree with each other.
* [ ] The private-data probe set was run over the text this phase adds
      and found nothing.
* [ ] No fact about the audit's scope is stated differently in the
      master plan and in this file.

The first four are the load-bearing ones. The specific failure this
phase is exposed to is a record that reads as a clean audit over work
nobody read -- which is a likelier outcome here than anywhere, because
the survey has already reported that a grep over the diff finds
nothing. The sixteen verdicts and the per-dimension file lists are
what make that failure visible.

This check is worth running over the finished record rather than
promising:

```bash
# Thirteen verdicts, and no finding without a location.
sed -n '/^## Push audit/,/^## Verification/p' \
    docs/plans/PLAN-registry-proxy-future.md > /tmp/audit-section.txt
grep -c '^| ' /tmp/audit-section.txt       # the verdict table's rows
grep -nE '^\* \*\*Finding' /tmp/audit-section.txt
# Every cited file:line must resolve at dc4aa1c.
grep -oE '[a-zA-Z0-9_/.-]+\.(py|md|sh|yml):[0-9]+' /tmp/audit-section.txt \
  | sort -u | while IFS=: read -r f l; do
      git show "dc4aa1c:$f" 2>/dev/null | sed -n "${l}p" | grep -q . \
        || echo "UNRESOLVED $f:$l"
    done
```

## Back brief

Before executing any step of this plan, back brief the operator on the
understanding of the plan and how the intended work aligns with it.

**Gate at step 3c.** 3c is the triage gate, and after decision 7's
correction it is the only one: nothing is edited in this phase, so
there is no restructure to agree. What 3c still needs from the operator
is which findings become issues and which are declined in writing, and
the wording of the issue decision 4 calls for. Bring the dimension B
report and the current line counts to that conversation.

**Answered 2026-12-04**, before step 3a ran. See *Execution notes*.

## Execution notes

**Back brief, 2026-12-04 (AEDT).** Four questions were put to the
operator before any step ran, and all four were answered. Three of them
changed this plan, and the changes were made at their source in the
commit that recorded them rather than left as notes:

1. **Findings do not land in this phase's pull request.** Decision 7 as
   first written said they did, copied from a precedent audit plan in
   another repository that deviates from `PLAN-TEMPLATE.md`'s
   `plan-phase-landing` block. The operator chose the convention. The
   step table lost its fix step and is four rows; decision 8 gained the
   two branches for whether the plan reaches `Complete` here; and the
   definition of done now requires that `git diff develop --stat` lists
   nothing outside `docs/plans/`.
2. **Nothing moves out of `occystrap/proxy.py`.** Decision 4 originally
   scoped one cohesive move into this pull request. The operator chose
   to record the finding and file an issue. Decision 4 keeps the
   reasoning, as the issue's justification rather than a fix's.
3. **Issue #220 is edited, not just commented on.** Decision 9 stands
   as written: its body is rewritten to the `Content-Length` half,
   naming `6dc4146` as what fixed the other.
4. **This session may push the branch and open the pull request** once
   the record is committed and the definition of done has been run.

**Executed 2026-12-04 (AEDT).** Step 3a ran as one haiku sub-agent at
low effort; steps 3b's five dimensions ran as opus sub-agents at high
effort, launched together, read-only, with no worktree. Step 3c and the
record were done in the management session.

Three departures from the step table, all deliberate:

1. **The record was written by the management session, not by a sonnet
   sub-agent as row 3d specifies.** The `implement-phase` skill's
   push-audit section says the management session writes the record,
   because the record is the audit's judgement rather than a
   transcription. The skill wins over the row.
2. **Every dimension's load-bearing claims were re-verified here before
   being recorded**, as decision 6 requires, and two did not survive
   unchanged. Dimension D's own worst finding claimed an operator "reads
   the opposite of the behaviour" about upstream outages; that overstated
   it, because `docs/command-reference.md:234-237` does document the
   post-restart re-fetch, so it was recorded as the narrower defect it
   is. Dimension B's prerequisite -- a duplicated `served_manifests`
   responder -- was checked against `b91b43e^1` and predates phase 1, so
   it is an issue and not a finding; on the report alone it would have
   been mis-filed.
3. **The audit's headline finding was reproduced in the management
   session rather than taken on report.** Dimension C claimed
   `UpstreamManifestProbe` could be wholly dead with the suite green. A
   mutant was built in a copy of the tree under `timeout`, never in the
   checkout, and run against a control: both reported 446 passed, 0
   failed, so the mutant survives. That is finding 1 and #222.

The block count in *What the runbook asks* was wrong and is corrected
above: sixteen, not thirteen.

A note on the skill's requirement to run "the private-data probe set"
over the text this phase adds. No tool, skill or supporting file of that
name exists on this host, so the intent was made concrete as eight greps
over the phase's added lines -- key material, vendor tokens, assigned
secrets, private hostnames, non-loopback IPv4, email addresses, user home
paths and scratchpad paths. All eight are clean. Fleet-wide this probably
wants to be a script in shakenfist/development rather than reinvented per
session.

One rule from the `implement-phase` skill is worth repeating here
because it bears on what the dimensions may report: **a problem that
predates this plan's two landings is filed as an issue, not recorded as
a finding.** The `>=3.7` floor in `pyproject.toml:17` and the
`_make_cli_runner` duplication between `test_check.py:21` and
`test_quay.py:481` are both older than phase 1 and fall under that
rule.
