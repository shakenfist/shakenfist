# LLM planning documents

I am playing with a more formal style of planning for LLM assisted
coding sessions. This directory contains plans negotiated by myself and
a LLM before implementation starts. New plans start from
`PLAN-TEMPLATE.md` at the repository root, and a plan that is not listed
here is invisible: registering it is part of writing it rather than a
tidy-up afterwards.

Master plans decompose their work into numbered phases. Where the
phases are large enough to want their own documents they are named for
their master plan with `-phase-NN-descriptive` appended, and they are
tracked in the master plan's Execution table rather than listed here.
This repository also tracks phases as prose sections inside the master
plan, with no phase files or table, where a phase needs no document of
its own (for example `PLAN-static-registry.md`); both forms are in use.

The `Status` column holds exactly one term from the shared vocabulary in
`PLAN-TEMPLATE.md`: `Proposed`, `Not started`, `In progress`, `Blocked`,
`Complete`, `Abandoned` or `Superseded`. Anything a reader needs beyond
that term belongs in the plan file, with a one line summary in `Intent`.

## Master plans

A plan linked by a pinned `blob/<sha>/` URL has been retired, and its
row is marked `(retired)`. Its reasoning now lives in the `docs/` page
that owns the topic; the pinned copy is frozen history rather than a
maintained document, so it may state things a later phase overturned.

| Date | Plan | Intent | Status | Phases |
|------|------|--------|--------|--------|
| 2026-02-07 | [Refactor developer automation workflows to shared actions](https://github.com/shakenfist/occystrap/blob/7600cc6db9d93c3335f12a01048710f6ac58aa91/docs/plans/PLAN-workflow-refactor.md) (retired) | Take the PR bot workflows from imago's copies to shakenfist/actions, with occystrap as the first consumer | Complete | Phases in the plan; the comment addresser it added has since been retired fleet-wide |
| 2026-02-14 | [Implementing `info` and `check` subcommands](https://github.com/shakenfist/occystrap/blob/e3aefd9eb6e590a97b7758fe6291d6cc34bd9883/docs/plans/PLAN-info-check.md) (retired) | Report what an image contains, and verify that a copy of one is complete and intact, with text and JSON output | Complete | Steps 1-8 in the plan |
| 2026-02-17 | [A more structured and less verbose approach to logging](https://github.com/shakenfist/occystrap/blob/e9df6703005d75cd33c814c140504bf8eb1b5fd6/docs/plans/PLAN-structured-logging.md) (retired) | Make INFO mean milestones, adopt `with_fields()` summaries, and keep it that way with a pre-commit log level check | Complete | Six commits, summarised in the plan |
| 2026-02-26 | [Registry proxy mode](https://github.com/shakenfist/occystrap/blob/f1157cfab66d9fb22b4ba8847304788c9b7b1b2f/docs/plans/PLAN-registry-proxy.md) (retired) | Run occystrap as a long-lived filtering registry so a batch build can push through it | Complete | 1. Persistent proxy, 2. Concurrent images, 3. Pull-through |
| 2026-03-23 | [Quay.io tag-based bulk image discovery and download](https://github.com/shakenfist/occystrap/blob/5db39734f0038e359437f604c328822326abd640/docs/plans/PLAN-quay-label-search.md) (retired) | Expand a `quay://` URI into every matching repository in an organization and process them all | Complete | 1. API client, 2. URI and input, 3. Commands, 4. Tests and docs, 5. Since filter |
| 2026-03-24 | [Make the speed: occystrap performance overhaul](https://github.com/shakenfist/occystrap/blob/d80016f004b83fc59168ba6395bee32483fad302/docs/plans/PLAN-make-the-speed.md) (retired) | Replace requests with httpx and make resolution, image processing and output I/O concurrent | Complete | 1. httpx, 2. Parallel resolution, 3. Multi-image concurrency, 4. Parallel output I/O, 5. Benchmarking, 6. Processing summary |
| 2026-03-25 | [Post-write verification for output integrity](https://github.com/shakenfist/occystrap/blob/6f65194925d47447abeb44b1888e4389365fb6d7/docs/plans/PLAN-post-write-verification.md) (retired) | Read back what each output writer produced and confirm it matches the image that was fetched | Complete | 1. Framework and DirWriter, 2. Tar and Docker writers, 3. Registry writer, 4. Docs and functional tests |
| 2026-06-20 | [Compatibility enhancements](/components/occystrap/plans/PLAN-compatibility/) | Close the gaps between what occystrap handles and what the registries serve, in priority order | Proposed | No phases; priorities 1-6 in the plan, 1 and 4 already shipped |
| 2026-06-20 | [Registry proxy: future work and known issues](/components/occystrap/plans/PLAN-registry-proxy-future/) | The follow-up list left over from the registry proxy plan: upstream freshness checking, layer cache tests, functional tests | Complete | 1. Freshness and layer cache tests (complete), 2. [Pull-through functional tests](/components/occystrap/plans/PLAN-registry-proxy-future-phase-02-functional-tests/) (complete), 3. [Push audit](/components/occystrap/plans/PLAN-registry-proxy-future-phase-03-push-audit/) (complete), 4. Findings resolution (complete; #224, #221, #220 and #215 left open with reasons) |
| 2026-06-20 | [Static registry output](/components/occystrap/plans/PLAN-static-registry/) | Write a directory tree that nginx plus njs can serve as a read-only Docker registry | Proposed | 1. Writer, 2. njs and config, 3. URI, 4. CLI, 5. Multi-arch, 6. Push audit (none started) |
| 2026-12-30 | [Follow-up to PR #274: progress.py test coverage](/components/occystrap/plans/PLAN-pr274-followup/) | Close the three gaps a mutation run found in the external progress.py tests, and fix the reading guide line that merge falsifies | Complete | No phases; one pull request, items 1, 2, 4 and 5 done in the plan |
