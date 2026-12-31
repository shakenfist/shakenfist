# Audit: Pre-push audit file

## What we check

Repositories that carry a pre-push audit runbook must:

* name it **`PUSH-AUDIT.md`** -- the historical `PUSH-TEMPLATE.md` is
  flagged as legacy, because the file is a runbook the operator follows
  before pushing rather than a template that gets copied, and
  `-TEMPLATE` is reserved for true templates like `PLAN-TEMPLATE.md`;
* embed the current **`readme-discipline`**, **`llm-doc-discipline`**,
  **`diagram-discipline`**, **`reading-guide-discipline`** and
  **`plan-phase-references`** shared blocks in its
  documentation-review section (see the `readme-structure`,
  `llm-doc-structure`, `diagram-format`, `reading-guide` and
  `plan-phase-references` audits for the policies they enforce);
* embed the current **`comment-proportion`** shared block in its
  code-quality review section;
* embed the current **`source-file-size`** shared block alongside it
  -- the guidance on how long a source file gets before its size is
  itself worth raising in review, framed as the cost of re-reading a
  whole file rather than as taste, because where review is tracked
  per file every change discards the review of all of it, and the
  ratchet rule that a file over 1,500 lines may not grow past its
  entry plus 5%, nor any file cross 1,500, without a reviewed edit
  to the repository's baseline;
* embed the current **`plan-references-in-code`** shared block
  alongside those -- code, comments and configuration describe the
  software as it is, so they cite no plan phase, step or decision
  number, and carry the reasoning a plan pointer would otherwise
  stand in for; a plan link survives only for work not yet built
  (see the [plan-source-references](/components/development/audits/plan-source-references/) audit,
  which checks that such links resolve);
* embed the current **`log-context`** shared block in the same section
  -- a warning or error about a request, connection or object says
  which one it was and who asked, as structured fields bound once
  where the request arrives;
* embed the current **`embedded-languages`** shared block in the same
  section -- a program in one language does not live inside a file of
  another, where no linter reads it, unless a marker at the site says
  why a separate file cannot work;
* embed the current **`path-traversal-review`**,
  **`python-version-discipline`** and **`functional-test-coverage`**
  shared blocks, which carry the three criteria delegated to the
  reviewer because no grep can judge them (see the
  [security-sanitization](/components/development/audits/security-sanitization/),
  [python-version](/components/development/audits/python-version/) and
  [test-coverage](/components/development/audits/test-coverage/) audits for the policies they
  enforce);
* embed the current **`test-tooling-separation`** shared block beside
  `functional-test-coverage` -- tests of a repository's own machinery
  are kept apart from tests of what it ships (see the
  [test-tooling-separation](/components/development/audits/test-tooling-separation/) audit, which
  measures the cases a parse can see);
* embed the current **`evidence-controls`** shared block in the
  same test-review section, beside `test-tooling-separation` -- a
  negative result asserted without a positive control through the
  same code path is a finding, a claim says what was
  compared rather than what kind of check it was, and a count drawn
  from a file is reconciled against it by a recorded command. It
  also points at [`swarm.md`](/components/development/swarm/) for sessions
  coordinating with other agents;
* embed the current **`audit-range-rule`** shared block where the
  runbook says how it is used -- which commits an audit reads, how a
  command and a sub-agent are given that range, and that an empty diff
  means nothing was audited rather than that the audit passed;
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

A repository writing its first runbook starts from a skeleton in
[`templates/push-audit/`](https://github.com/shakenfist/development/tree/main/templates/push-audit),
whose
[README](https://github.com/shakenfist/development/blob/main/templates/push-audit/README.md)
says which to pick and how to fill it in. Each skeleton holds every
block required above, and a test here keeps those copies current.
This criterion does not read the skeletons, and compares nothing
outside the blocks in an adopted copy.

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

### Why log context is a judgment check

A grep can find a log call with no structured fields, but not whether
it had any context to give: a refused connection which does not name
the client is a defect, and a startup error about a configuration file
is not, and the two calls look alike. `log-context` therefore puts the
question to the code-quality agent, which can see what was in scope.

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

**`audit-range-rule` became a required block on 2026-12-29.** Two
mistakes in an audit's range look like a clean result: a stale local
default branch adds other people's work to the diff, and a range over
work that has already merged is empty, so every check passes having
read nothing. Three push audits here met one or the other before this
repository's runbook stated the rule, and nothing carried the rule to
the other runbooks. Of the fourteen audited on 2026-12-29, eight took
their default range from an unqualified branch or a placeholder for
one, and three named no range at all. The block names no branch,
because the fleet has both `main` and `develop`. Every repository
with a `PUSH-AUDIT.md` is non-compliant from the next run. The fix
is a verbatim copy of
`templates/shared-blocks/audit-range-rule.md`, and then moving the
runbook's own commands and briefs onto the form it gives, which this
criterion does not check.

**`embedded-languages` became a required block on 2026-12-28.** It was
prompted by instar's `scripts/create-vhd-testdata.sh`, a 2,006-line
shell script of which 1,716 lines were Python in a heredoc and two
`python3 -c` strings. No Python linter could see any of it, and one
comment inside it existed to warn that an apostrophe would end the shell
string. More than twenty other scripts there did it on a smaller
scale. It is a judgment check because a heredoc of Python is a finding
when the script runs it and a fixture when a linter under test reads
it. Every repository with a `PUSH-AUDIT.md` is non-compliant from the
next run, and the fix is a verbatim copy of
`templates/shared-blocks/embedded-languages.md`. The block applies to
the change under review; it does not ask for a sweep of existing code.

**`evidence-controls` became a required block on 2026-12-25.** It
was prompted by sessions reporting a negative result (nothing found,
no drift, all counts match) without showing the check could have
found anything, and by claims worded as stronger comparisons than
were made. The block asks for a positive control behind every
negative result and for each claim to say what was compared; see
[the swarm page](/components/development/swarm/) for the multi-session half. Every
repository with a `PUSH-AUDIT.md` is non-compliant from the next
run, and the fix is a verbatim copy of
`templates/shared-blocks/evidence-controls.md`.

**`test-tooling-separation` became a required block on 2026-12-24**,
with the [test-tooling-separation](/components/development/audits/test-tooling-separation/)
criterion that it carries the judgment half of. Every repository with
a `PUSH-AUDIT.md` is non-compliant from the next run, and the fix is a
verbatim copy of
`templates/shared-blocks/test-tooling-separation.md`. A repository the
criterion does not apply to still carries the block, which says when
it does not apply.

**`log-context` became a required block on 2026-12-23.** It was
prompted by kerbside's gRPC servicer, which was handed the client's
address and connection reference with every authorization request and
logged its denials without them, so the log said that somebody had been
refused and not who. Every repository with a `PUSH-AUDIT.md` is
non-compliant from the next run, and the fix is a verbatim copy of
`templates/shared-blocks/log-context.md`. The block applies to the
change under review; it does not ask for a sweep of existing log calls.

**`reading-guide-discipline` became a required block on 2026-12-23**,
with the [reading-guide](/components/development/audits/reading-guide/) criterion that it carries
the judgment half of. That criterion can see whether
`docs/reading-guide.md` exists and whether `README.md` links it; it
cannot see whether the guide still describes the code, and a guide
describing files a branch moved is worse than none. So the block
puts the guide in front of the documentation reviewer on every push,
and carries one rule that is not about documentation at all: if the
guide has to explain something that makes no sense, the finding is in
the code, and the refactor is raised as a finding of its own rather
than written around. A reading guide is the cheapest structural
review a project gets, and that is the point at which the review
happens. The fix for a non-compliant repository is a verbatim copy of
`templates/shared-blocks/reading-guide-discipline.md`, and a
repository too small for the `reading-guide` criterion still carries
the block: the push audit is where it would find out that it has
grown past it.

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

**`source-file-size` v3** changes one clause: a file over 1,500 lines
may grow to 5% past its baseline entry before the ratchet fails,
rather than not at all, because an exact entry is a merge conflict
between any two pull requests that grow the file. Every repository
carrying v2 is non-compliant from the next run, and the fix is a
verbatim copy of the v3 block.

**`plan-references-in-code` moved to v2** under
[PLAN-bare-plan-labels.md](/components/development/plans/PLAN-bare-plan-labels/). v1
forbade the spelled-out citation and said nothing about the
abbreviation a plan's own numbering invites: a bare `D13`, or `P7` where a phase plan renumbers
its decisions to avoid colliding with its master plan's, or `F5` and
`N1` for a survey's findings and its census. v2 names those shapes as
the same defect, for two reasons. The citing file usually does not
name its plan on the same line -- across the fleet's clones, nine
citations in ten -- so the pointer does not resolve even with every
plan still in the tree. And retirement erases the referent silently:
`retire-plans` rewrites `PLAN-*.md` pointers because they are
machine-visible, and nothing machine-visible points at a bare `D5`.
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

A bare plan label gets a second grep rather than another alternative
in that one, because the first folds case, and case-insensitively
`d8`, `d1` and `d10` are hex bytes and ordinary identifiers. The
label command is case-sensitive and matches `D` followed by one or
two digits and no other label letter (two, because a longer run of
digits is a year or a size rather than a decision number): `P`, `F`
and `N` are not viable
on a raw line, and stay with the Python-only `tokenize` and `ast`
pass shakenfist runs over its own source.

What the command reads is
one line, so case and word boundaries are all it has -- `d8`, `0xD8`
and a label soldered into an identifier such as `PHASE_D13_RETRY`
miss, while a capitalised hex byte written as `FF D8` hits. Neither
command honours an exemption marker, so a hit is a candidate the
person pushing judges rather than a verdict, and a line exempted for
a hex byte or a disk cluster name hits again on every push that
touches it.

An adopting repository's runbook should carry the equivalent greps,
adapted to its languages: the comment syntax and file extensions
differ, and so do the paths where a plan may legitimately be cited.

**`source-file-size` became a required block on 2026-09-20**, and the
repositories that do not yet embed it are non-compliant on the
generated compliance page from that date rather than from any change
of their own. The fix is a verbatim copy of
`templates/shared-blocks/source-file-size.md` from
`shakenfist/development`, markers included;
`templates/shared-blocks/README.md` describes the copy discipline, and
says under *Requiring a block in a document* why a block here is
enforced with a backlog open rather than after a sweep.

**Where 800 and 1,500 came from.** Both were read off the fleet's own
distribution in September 2026 rather than taken from a style guide:
across the five repositories cloned locally then -- `actions`,
`development`, `divergulent`, `kerbside` and `ryll` -- 58 source files
were longer than 800 lines, 18 longer than 1,500 and 9 longer than
2,000, the largest being ryll's `src/app.rs` at 6,131. 800 is low
enough to reach the real cases and high enough that a reviewer is not
raising it weekly; 1,500 is where a file is unusual enough to owe a
reason. The cost those figures stand for was measured here over the
six months to 2026-09: the 56 Python files under `scripts/` carried
268,288 line-reads of re-review obligation at length times landings,
and the eight files over 1,000 lines carried 63% of it, from 14% of
the files. A survey of this kind has to exclude vendored and generated
trees, and that is not a detail -- the first pass of that one
surfaced a 114,409-line `encoding_rs/data.rs` out of a `.cargo-cache/`,
which is nobody's review unit.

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
