# Audit: Pre-push audit file

## What we check

Repositories that carry a pre-push audit runbook must:

* name it **`PUSH-AUDIT.md`** -- the historical `PUSH-TEMPLATE.md` is
  flagged as legacy, because the file is a runbook the operator follows
  before pushing rather than a template that gets copied, and
  `-TEMPLATE` is reserved for true templates like `PLAN-TEMPLATE.md`;
* embed the current **`readme-discipline`**, **`llm-doc-discipline`**,
  **`diagram-discipline`** and **`plan-phase-references`** shared
  blocks in its documentation-review section (see the
  `readme-structure`, `llm-doc-structure`, `diagram-format` and
  `plan-phase-references` audits for the policies they enforce);
* embed the current **`comment-proportion`** shared block in its
  code-quality review section;
* embed the current **`source-file-size`** shared block alongside it
  -- the guidance on how long a source file gets before its size is
  itself worth raising in review, framed as the cost of re-reading a
  whole file rather than as taste, because where review is tracked
  per file every change discards the review of all of it, and the
  ratchet rule that a file over 1,500 lines may not grow, nor any
  file cross 1,500, without a reviewed edit to the repository's
  baseline;
* embed the current **`plan-references-in-code`** shared block
  alongside those -- code, comments and configuration describe the
  software as it is, so they cite no plan phase, step or decision
  number, and carry the reasoning a plan pointer would otherwise
  stand in for; a plan link survives only for work not yet built
  (see the [plan-source-references](/components/development/audits/plan-source-references/) audit,
  which checks that such links resolve);
* embed the current **`path-traversal-review`**,
  **`python-version-discipline`** and **`functional-test-coverage`**
  shared blocks, which carry the three criteria delegated to the
  reviewer because no grep can judge them (see the
  [security-sanitization](/components/development/audits/security-sanitization/),
  [python-version](/components/development/audits/python-version/) and
  [test-coverage](/components/development/audits/test-coverage/) audits for the policies they
  enforce);
* keep every embedded block verbatim and at the current version; and
* be **referenced from `AGENTS.md`**, so a session can discover it.

Repositories with no pre-push audit file are N/A: whether every project
should have one is a separate decision, not smuggled in here. A file
that is there but cannot be read -- over the 2 MB read limit, or a
symlink out of the repository -- fails rather than being treated as
absent, because standing down would close an open issue about a file
nobody could check. Only the file that would be audited counts: a
readable `PUSH-AUDIT.md` is audited even beside an unreadable legacy
`PUSH-TEMPLATE.md`, which is still flagged as a legacy name.

### Why the reference is checked

Checking only the file's contents is how the runbook went untriggered.
In August 2026 the audit was current and correct in eight repositories
while three `AGENTS.md` files mentioned it at all, and exactly one of
those said *when* to run it. No `CLAUDE.md`, `PLAN-TEMPLATE.md`, git
hook or CI job pointed at it either, so it ran when the operator
remembered it and not otherwise.

`AGENTS.md` is the surface checked because it is loaded into every
session. The check is deliberately shallow -- it looks for the
filename, not for particular wording -- because the reference that
matters is the one a repository writes for itself. A repository still
on the legacy name is checked against that name, so it is told to
rename the file once rather than told twice about a file it does not
have.

The reference is necessary but not sufficient: discoverable is not run.
What makes it run is the `plan-push-audit-phase` shared block, which
puts a push-audit phase at the end of every master plan. That block
lives in `PLAN-TEMPLATE.md` and is enforced by the `plan-template`
audit, not this one.

### Why comment proportion is a judgment check

Comment volume has no honest mechanical threshold: the same twenty-line
docstring is right on a lock-ordering contract and wrong on a
three-line accessor. What can be mechanised is finding the
*candidates* -- runs of added comment lines, and comment blocks larger
than the body they precede -- which a repository may add to its wave-1
sweep as a report-only grep. The proportionality call belongs to the
code-quality judgment agent, which is why `comment-proportion` is
shared wording for a sub-agent brief rather than a check in
`audit-check.py`.

### Shared blocks

Shared blocks are canonical wording embedded verbatim across
repositories between `<!-- shared-block: <name> v<N> -->` and
`<!-- shared-block-end -->` markers; the canonical copies live in
`templates/shared-blocks/`, whose `README.md` describes the
mechanism. The check fails when a required block is missing, and
when any embedded block is stale, has drifted from the canonical
wording, is unknown, is embedded more than once, or has no end marker
of its own. Each begin marker pairs with the first end marker after
it, so a block left open when the next one begins -- never closed, or
with another block nested inside it -- is reported as having no end
marker rather than being measured against the next block's. Each
problem names the one block it is about, and a stale, drifted or
missing block's names the canonical file to copy. A version of more
than six digits is not read as a marker, so a block carrying one is
reported missing.

This audit exists because the pre-push audit files drifted
independently in each repository -- several still told the
documentation reviewer that "`README.md` reflects any new features",
which is the exact feedback loop that bloats READMEs.

### Recently enforced

**`comment-proportion` moved to v2** under
[PLAN-comment-discipline.md](/components/development/plans/PLAN-comment-discipline/).
v2 keeps v1's test that a comment earns its length by saying what
the code cannot, its candidate thresholds, and its advisory
framing for length. It adds that a comment describes the code as
it is now, keeping history only as a lesson not to repeat; that
measurements, comparisons of alternatives and prose about
user-visible behaviour belong in `docs/` with a pointer left
behind, where v1 said such prose usually did; that a comment is
rewritten when its code changes rather than appended to; how the
length test applies to one-line configuration; and that where a
repository's `source-size-ratchet` baselines comment blocks, a
block the judgment accepts can still need a baseline entry. Every
repository carrying v1 is non-compliant from the next run, and the
fix is a verbatim copy of the v2 block.

**`source-file-size` moved to v2** under
[PLAN-size-ratchet.md](/components/development/plans/PLAN-size-ratchet/). v1 said
neither of its thresholds was a gate. v2 keeps the 800 and 1,500
figures, the exemptions, splitting at seams and never trading
comments for length, and still has no cap and forces no split,
but a file over 1,500 lines may no longer grow, and no file may
cross 1,500, without a reviewed edit to the repository's baseline
of oversize files. `templates/source-size-ratchet/` checks that on
every commit where a repository has adopted it, and the push
auditor applies it by hand where one has not. Adopting the ratchet
is not something the `push-audit` criterion checks; the
[`source-size-ratchet`](/components/development/audits/source-size-ratchet/) criterion, added
later under the same plan, is what measures adoption.
v2 also has the auditor read the files a diff touches rather than only
the diff, raise growth of any file already over 800 lines however
small the branch's own addition, review a raised baseline entry as a
decision whose reason belongs in the pull request description, and
treat a diff that shrinks a baselined file by deleting rationale
comments as a finding. v1 was advisory for argued reasons, and the
plan's mission section says why a ratchet does not fall foul of them.
Every repository carrying v1 is non-compliant from the next run, and
the fix is a verbatim copy of the v2 block.

**`plan-references-in-code` became a required block on 2026-09-24.**
It extends to code the rule `plan-phase-references` already applies
to documentation: a reader of the code has not read the plan, so
`added in phase 5` or `per decision 3` tells them nothing, and a
comment that points at a plan for its reasoning should carry the
reasoning instead. It is a judgement check in the reviewer's brief
rather than a grep, for now: a raw scan of the fleet's code on the
day it was written found roughly 3,400 phase, step, decision and plan
references across thirteen repositories, and "phase" has enough
ordinary meanings that a mechanical check wants the first repository
sweep to show what its false positives look like before it files
issues. The fix for a non-compliant repository is a verbatim copy of
`templates/shared-blocks/plan-references-in-code.md`. The backlog
the block describes -- references already in the code -- is
measured by the [plan-history-in-source](/components/development/audits/plan-history-in-source/)
audit, which reports the numbered shapes the block forbids wherever
they sit in a repository's source.

Judgement alone reliably misses some, so this repository's wave-1
sweep also carries a report-only grep for added lines that look like
plan references (`phase 5`, `decision 3`, `step 2a`, `PLAN-foo.md`),
excluding markdown and `docs/**/plans/**`, and hands its hits to the
reviewer.
An adopting repository's runbook should carry the equivalent grep,
adapted to its languages: the comment syntax and file extensions
differ, and so do the paths where a plan may legitimately be cited.

**`source-file-size` became a required block on 2026-09-20**, and the
repositories that do not yet embed it are non-compliant on the
generated compliance page from that date rather than from any change
of their own. The fix is a verbatim copy of
`templates/shared-blocks/source-file-size.md` from
`shakenfist/development`, markers included;
`templates/shared-blocks/README.md` describes the copy
discipline, and the reasoning for enforcing it with a backlog
open rather than after the sweep is D1 and D2 of
[PLAN-review-unit-size.md](/components/development/plans/PLAN-review-unit-size/).

## Template

Template: `templates/shared-blocks/`
See: `templates/shared-blocks/README.md`

To fix a non-compliant repository, copy each named block verbatim from
`templates/shared-blocks/` into `PUSH-AUDIT.md` and reference the file
from `AGENTS.md`; `templates/shared-blocks/README.md` describes the
markers and the version bump procedure.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#push-audit).
