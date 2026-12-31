# Audit: Plan history in source

## What we check

Source code and configuration must not cite the numbered parts of an
implementation plan. A comment saying a branch was `added in phase 5`,
that a limit is the way it is `per decision 3`, or that a function is
`pending step 5f` records how the code came to be rather than why it is
the way it is. A reader of the code has not read the plan, the plan is
often finished, archived or not named at all, and the reasoning the
citation stands in for is exactly what the comment should have said.

The rule is the `plan-references-in-code` shared block, required in
every `PUSH-AUDIT.md` since 2026-09-24 (see the
[push-audit](/components/development/audits/push-audit/) audit). That block makes an added
reference a finding before pushing, and calls the references already
in the code backlog. This audit measures the backlog, so that it is
visible and shrinks instead of being rediscovered by each push audit.

The check reads the same files as `plan-source-references`: every file
`git ls-files` lists, less markdown (audited as documentation), files
under a plans directory in `docs/` at any depth (the record of how the
software was built, where citing plans is the point), anything that is
not a regular file inside the repository once symlinks are followed,
and files over 2 MB. On each line, case-insensitively, it looks for
four shapes:

| Shape | Example |
|-------|---------|
| A phase and its number | `phase 3`, `phases 2 and 3`, `phase 3a` |
| A hyphenated phase | `the phase-4 leaks pass` |
| A decision and its number | `decision 3`, `decision 6.4` |
| A step with a lettered number | `step 5f`, `steps 2a`, `step-3d` |

The phase shape is `plan-phase-references`' pattern, shared rather
than copied. A step is written either way round, `step 5f` or
`step-3d`, as a phase is. A step with a bare number, such as `step 3`
or `step-3`, is not matched: procedural comments write `step 1: open
the file` in the ordinary sense, and only the lettered form is a
plan's. A phase with no number (`two-phase commit`) is not matched
either, and neither is the joined `phase1` or `phase_1` form.

Where the boundary sits was measured rather than argued. A dry run
over the fleet's clones found the lettered hyphenated form twice, both
genuine citations in instar (`the step-4a bar`, `Step-3d simulation
harness`); the bare hyphenated form twice, both false, one of them an
HTTP status code in `step-429 false positives`; and the joined phase
form ten times, all false, every one a git branch named `phase1` or
`phase2` in one test fixture. So the hyphen is accepted only with a
letter after the number.

Before a line is matched, three things are removed from it:

* **Inline code spans**, as `plan-phase-references` removes them, so a
  comment can quote the shape it is talking about in backticks.
* **URLs**, which are addresses rather than prose.
* **Plan filenames** (`PLAN-*.md`). A plan whose phases are separate
  files carries the phase number in its name, as in
  `PLAN-test-harness-phase-05-direct-qemu.md`, and a pointer to one is
  not history written as prose. Whether it resolves is
  `plan-source-references`' business, and whether it should be there
  at all is the push audit's.

String literals are not removed. A log line announcing
`entering phase 3` is as much history as a comment saying it, and
more people read it. The exception is a literal the language writes
in backticks -- a JavaScript or TypeScript template literal, a shell
command substitution, a Go raw string. The code span removal cannot
tell those from a quoted shape in a comment, so they are removed
too, and a plan citation inside one passes. That errs towards
reporting too little, which is the safe direction for a check that
files issues.

### Exemptions

* **A line carrying `audit-ok: phase-reference`**, in whatever comment
  syntax the file uses (`# audit-ok: phase-reference`,
  `// audit-ok: phase-reference`). It is the same token
  `plan-phase-references` accepts as an HTML comment in
  documentation, for the rare line where the shape is genuinely not a
  plan reference -- a three-phase power supply, a regular expression
  describing the shape.
* **A file carrying `audit-ok: phase-reference-file`** once, near the
  top, with a sentence saying why. This is for a file made of the
  shapes rather than one that merely contains some: a test suite for
  this criterion has to write them as fixtures. It exempts the whole
  file, prose included, so prefer the line marker. A file carrying
  only the line marker is not exempted by it.
* **`mkdocs.yml`** (or `mkdocs.yaml`) at any depth. A plan with a page
  per phase puts a navigation entry per phase into it, titled with
  the phase number. That is documentation structure rather than a
  claim about code, and the pages it names are audited as
  documentation where they live.
* **Plans directories and markdown**, through the file walk this
  audit shares with `plan-source-references`.

Generated files are deliberately not exempt. A generated stub that
repeats a plan citation copied it from the comment in the source it
was generated from -- a `.proto`, an OpenAPI description -- so the fix
is at that source, and the generated file follows on the next
regeneration. Exempting generated files would leave the source
uncorrected and the citation shipping.

A repository with no source or configuration files outside markdown
and plans directories is N/A.

### Why bare labels are not measured here

A plan numbers its decisions, and code cites one as a bare label --
`D13` -- which is the spelled-out citation with the noun deleted. The
`plan-references-in-code` block forbids it, and this repository's
pre-push grep, with the equivalent an adopting repository's runbook
is asked to carry, reports one on a line a change adds. This audit does not
measure it, and the absence is a decision rather than an oversight.

The reason is the standard this page holds itself to: a boundary
arrives with its measurement. A dry run over the fleet's clones says
which letters a line-based pattern can carry. `D` can: outside
markdown and plans directories the clones carry 788 hits, 772 of them
a genuine label (shakenfist 137, private-ci 608, instar 24, actions 3)
and 16 false, and the false ones are recognisable -- ryll's
2 JPEG framing markers (`FF D8` start of image, `FF D9` end of image)
and instar's 14 qcow2 data-cluster names (`D0`, `D1`). `F` cannot: all 111 of ryll's
`F` hits are function keys (F8, F10, F11, F12), and not one is a
citation. `N` and `P` are thin in the clones and ambiguous outside
them. So the pre-push grep is case-sensitive and matches `D` followed
by one or two digits and no other label letter (two, because a longer
run of digits is a year or a size rather than a decision number);
`F`, `N` and `P` stay with the Python-only `tokenize` and `ast` pass shakenfist runs over
its own source, which reads comments, docstrings and identifiers and
can afford a letter a raw line cannot.

A grep read before a push can live with those false ones: the person
pushing is reading the tree the hit is in, and can see that the line
is about a JPEG header. A criterion cannot, because it files and
closes issues in repositories whose code its reader has not read, so
a shape that needs the subject of the line to judge does not belong
in one. What a criterion would add beyond the grep is the labels
whose plan has already gone, which is a smaller set, and measuring
that can wait until the backlog is being worked off.

### How it composes

Three criteria and two greps divide the rule between them:

* `plan-phase-references` holds documentation to the same rule, for
  the phase shape only, in `README.md`, `AGENTS.md`,
  `ARCHITECTURE.md` and `docs/`. Its scope is documentation and it is
  deliberately unchanged, so its open issues keep meaning what they
  meant.
* `plan-source-references` reads the same files as this audit and asks
  a different question of them: whether each `PLAN-*.md` pointer
  resolves. A bare plan link may legitimately survive for work that
  is not built yet (`deferred; see PLAN-foo.md`), and telling that
  apart from `per PLAN-foo.md` is a reading of intent no regular
  expression makes, so plan filenames are that audit's and the push
  audit's, not this one's.
* This audit flags the numbered shapes, which are history by
  construction.
* This repository's wave 1 grep in `PUSH-AUDIT.md`, and the
  equivalent an adopting repository carries, catches the same shapes,
  plus plan filenames, on the lines a change adds, so that the backlog
  this audit reports stops growing while it is worked off. It matches
  `decision 6.4` by its first number, strips nothing, and honours
  neither the markers nor the mkdocs exemption, so a hit is a
  candidate for the reviewer rather than a finding.
* The same runbook's label grep (which an adopting repository's
  runbook is likewise asked to carry), a case-sensitive command of its own
  because the one above folds case, reports a bare `D` label on an
  added line. That shape is not this audit's, for the reasons the
  section above measures.

## Template

No template. Fix each reference at its source, by writing the reason
rather than deleting the citation: read the plan step it cites, and
replace the pointer with the constraint, measurement or failure it
stands for, in a sentence or two. Where the surrounding comment
already says why, drop the citation. Where a line uses the shape in
its ordinary sense, mark it `audit-ok: phase-reference`.

The one ordinary use the first fleet run found was a comment
labelling the stages of a procedure -- the release steps in a
`Makefile`, the log-collection stages of a workflow -- as `Phase 1:`,
`Phase 2:`. The pattern cannot exempt that shape, because real plan
history is written the same way about as often. Rename the labels
`Step 1:`, `Step 2:` instead, which the pattern deliberately does not
match, rather than marking each line.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#plan-history-in-source).
