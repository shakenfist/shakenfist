# Updating These Docs

Built using MkDocs: https://www.mkdocs.org/  
Theme: https://squidfunk.github.io/mkdocs-material/customization/  

## Setup

Install mkdocs and the material theme 
```bash
pip install mkdocs-material
```

## Viewing Locally

Start the live web-server with
```bash
mkdocs serve
```
View at http://localhost:8000

## Deploying to GitHub Pages

Build and deploy with
```bash
mkdocs gh-deploy
```
This will push to the `gh-pages` branch of the current git remote.

## Navigation Bar

The navigation bar is configured via the `mkdocs.yml` file in the repository root. `mkdocs.yml` is regenerated from
`mkdocs.yml.tmpl` by the docs sync, so a page added to the navigation must be added to both files or the next
sync drops it.

## Link Checking

`tools/check-doc-anchors.py` resolves every markdown link in `docs/` and in
the root markdown files (`AGENTS.md`, `ARCHITECTURE.md`,
`README.md`), reporting links whose target file is missing and anchored links
whose target heading does not exist. Neither mkdocs nor the docs-tests
workflow notices either failure — the link still renders and drops the reader
at the top of the page — and the root files are not part of the mkdocs site
at all, so nothing else looks at their links.

It runs as a pre-commit hook and, because no workflow runs pre-commit, as
`shakenfist/tests/tools/test_doc_anchors.py` in CI.

`docs/plans/` and `docs/components/` are excluded as link *sources*: plans are
point-in-time records which are not maintained after they land, and components
are synchronised in from the sibling repositories. Both remain valid targets.

## Shared Blocks in Root Documents

`MERGE-TEMPLATE.md` and `PUSH-AUDIT.md` also embed shared blocks, between
`shared-block` begin and end markers. Do not hand-edit inside a block: fix it
by copying the whole marked region from `templates/shared-blocks/` in
shakenfist/development. Body comparison happens in that repository's
consistency audit, not in local CI.

## Plan Status Checking

`tools/check-plan-status.py` covers `docs/plans/` and the plan template, which
the link checker deliberately does not read. It recomputes what
`docs/plans/index.md` publishes about each master plan from the plan itself:

* **Statuses** come from the `plan-status-vocabulary` shared block in
  `PLAN-TEMPLATE.md` rather than a constant here, so a term renamed upstream
  cannot leave the checker rejecting a status the template tells authors to
  write. Every status cell in a master plan's Execution table, and every
  status in the index, must be one of those terms and nothing else.
* **The `Phases` column** is arithmetic over the plan's own Execution table,
  recomputed rather than trusted. The index status and that table also have
  to agree: a plan cannot be `Complete` with an unfinished phase, or
  `Proposed`/`Not started` with every phase resolved.
* **Registration** — every master plan appears in both `index.md` and
  `order.yml`, and neither names a plan which is not there or lists one
  twice.
* **Shared block versions** — a plan embeds verbatim copies of the shared
  blocks in `templates/shared-blocks/` in shakenfist/development, and a copy
  goes stale the moment the canonical block is bumped. That repository is not
  readable from here, but `PLAN-TEMPLATE.md` is the local copy the
  consistency audit keeps current, so no plan whose index status is live may
  carry a block *behind* the template's. A plan ahead of it is how a bump
  arrives, and the template's own staleness is the audit's `plan-template`
  finding rather than this one reported twice. Plans whose status is
  `Complete`, `Abandoned` or `Superseded` are exempt, because nobody plans a
  phase from a finished plan; a phase file is read against its master plan's
  status. Fix a finding by copying the whole marked region, begin marker to
  end marker, from the canonical file.
* **Reachability** — every plan-to-plan link resolves, and every phase plan
  has an inbound link. This one matters because phase plans are deliberately
  absent from `order.yml` and the index lists master plans only, which leaves
  the master plan's Execution table as the only route to a phase document. A
  phase filename written as bare text rather than a link is a page nothing
  leads to; thirty-eight of ninety-two were in that state before the check
  existed. It checks that a link exists, not that the linking document is
  itself reachable, so a phase plan linked only from an orphaned phase plan
  passes.

Example tables and links in prose do not count: fenced code blocks are
skipped, and a table row must begin in column zero, which is what separates a
plan's own table from the indented one in the `plan-file-conventions` shared
block.

Like the link checker, it runs as a pre-commit hook and as
`shakenfist/tests/tools/test_plan_status.py` in CI. The unit test job skips
docs-only changes, so `functional-tests.yml` carries a `plans` paths filter
alongside `code` — without it the guard would skip on precisely the changes
it polices.

## State Diagram Checking

`shakenfist/tests/test_state_machine_doc.py` compares every `stateDiagram-v2`
block in [the state machine page](state_machine.md) with the `state_targets`
map of the object its section names, so the published diagram and the
transitions the runtime enforces cannot drift apart. A section which grows a
diagram the test does not map to an object fails too: a diagram nothing
compares is the state the page was in while only Agent Operations was checked,
which is how four object types came to permit an `error` self-loop no diagram
drew (issue 5330).

Editing a diagram means editing `state_targets` in the same change, or the
other way around. It is a unit test rather than a pre-commit hook because it
imports the object classes to read their maps, which also means it does not
run on a documentation-only pull request — the `code` paths filter in
`functional-tests.yml` excludes `docs/**`, and unlike `plans` there is no
second filter for the pages a unit test guards (issue 5324).
