# Consistency audit compliance

Which project currently meets which criterion. This page is
regenerated weekly by the consistency audit workflow and
committed by it, and it is the only generated file in `docs/audits/`
-- every criterion specification beside it is hand-written and
changes only when a person changes it.

Read a table here together with the criterion it belongs to. The
table says who passes and which issue tracks each failure -- `-` in
the Issue column means none is open, and `?` that the lookup failed,
so whether one is open is not known; the
specification says what is checked and why, what the check
deliberately does not cover, and which template implements it, and is
what to read first when picking up an issue. [README.md](/components/development/audits/README/)
indexes them all.

The generation timestamp below is load-bearing. When a run fails it
leaves the previous run's verdicts in place, so this page goes on
looking healthy while being stale -- check the date before trusting a
verdict. The audit runs at 18:00 UTC every Sunday and can be
dispatched by hand in between, so a timestamp older than the most
recent Sunday 18:00 UTC means the last scheduled run failed, however
many manual runs came before it. See
[../consistency-audits.md](/components/development/consistency-audits/) for what a run
does.

<!-- consistency-audit:begin -->
*Generated 2026-11-29T23:31:09.077172+00:00 from `scripts/audit-check.py`; do not edit.*

## bypass-actor-identity

Criterion: [bypass-actor-identity.md](/components/development/audits/bypass-actor-identity/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#19 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **teneral** (Status): the "review-marks" environment can be deployed from any branch or tag

## ci-review-automation

Criterion: [ci-review-automation.md](/components/development/audits/ci-review-automation/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## console-logging

Criterion: [console-logging.md](/components/development/audits/console-logging/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## default-branch-naming

Criterion: [default-branch-naming.md](/components/development/audits/default-branch-naming/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## delete-branch-on-merge

Criterion: [delete-branch-on-merge.md](/components/development/audits/delete-branch-on-merge/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#16 |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **teneral** (Status): Delete branch on merge is not enabled

## dependency-name-normalization

Criterion: [dependency-name-normalization.md](/components/development/audits/dependency-name-normalization/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## diagram-format

Criterion: [diagram-format.md](/components/development/audits/diagram-format/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## docs-external-links

Criterion: [docs-external-links.md](/components/development/audits/docs-external-links/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#8 |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **teneral** (Status): 5 relative link(s) in docs/ that do not resolve to a file inside docs/ (use absolute https://github.com/... URLs, which survive the docs site import): docs/api-design.md -> ../ARCHITECTURE.md, docs/binding-store.md -> ../ARCHITECTURE.md, docs/control-api.md -> ../teneral-api/proto/teneral.v1.proto, docs/dhcpv4.md -> ../ARCHITECTURE.md, docs/dns.md -> ../ARCHITECTURE.md

## docs-line-references

Criterion: [docs-line-references.md](/components/development/audits/docs-line-references/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## eol-distro

Criterion: [eol-distro.md](/components/development/audits/eol-distro/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | compliant | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## eol-producers

Criterion: [eol-producers.md](/components/development/audits/eol-producers/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | compliant | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## expensive-lane-path-filter

Criterion: [expensive-lane-path-filter.md](/components/development/audits/expensive-lane-path-filter/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#10 |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **teneral** (Status): 1 expensive lane(s) triggered by pull_request or merge_group without adequate path filtering: supply-chain.yml (filter does not exclude docs/). Add a check_paths filter job (see kerbside functional-tests.yml) or, only for workflows backing no required status check, trigger-level paths-ignore, excluding docs/** and the review-tracking files; mark deliberate exceptions with an "audit-ok: no-path-filter" comment

## export-repo-config

Criterion: [export-repo-config.md](/components/development/audits/export-repo-config/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## fuzz-nightly-reporting

Criterion: [fuzz-nightly-reporting.md](/components/development/audits/fuzz-nightly-reporting/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## github-security

Criterion: [github-security.md](/components/development/audits/github-security/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#15 |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **teneral** (Status): Secret scanning not enabled; Secret scanning push protection not enabled

## llm-context-lint-ci

Criterion: [llm-context-lint-ci.md](/components/development/audits/llm-context-lint-ci/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## llm-context-lint

Criterion: [llm-context-lint.md](/components/development/audits/llm-context-lint/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## llm-doc-naming

Criterion: [llm-doc-naming.md](/components/development/audits/llm-doc-naming/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## llm-doc-structure

Criterion: [llm-doc-structure.md](/components/development/audits/llm-doc-structure/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | non-compliant | shakenfist/ryll#839 |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#80 |

Details for non-compliant projects:

- **ryll** (Status): AGENTS.md is 303 lines / 2007 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link
- **visual-digest-rust** (Status): AGENTS.md has headings restating a docs/ page: "Design decisions" (docs/design-decisions.md); summarise and link instead

## llm-tooling

Criterion: [llm-tooling.md](/components/development/audits/llm-tooling/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## merge-group-cancellation

Criterion: [merge-group-cancellation.md](/components/development/audits/merge-group-cancellation/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#11 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **teneral** (Status): 1 problem(s) with merge_group cancellation: ci.yml:test (group is keyed on the per-attempt queue ref). A group must be shared with the run that supersedes it -- key it on github.event.merge_group.base_ref rather than anything minted per rebuild -- and not shared with anything running beside it. See docs/audits/merge-group-cancellation.md, or mark a deliberate exception with an "audit-ok: merge-group-cancellation" comment

## merge-queue-config

Criterion: [merge-queue-config.md](/components/development/audits/merge-queue-config/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## mermaid-lint-ci

Criterion: [mermaid-lint-ci.md](/components/development/audits/mermaid-lint-ci/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## moving-ref-source-protection

Criterion: [moving-ref-source-protection.md](/components/development/audits/moving-ref-source-protection/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## npm-pin-indirect-dependencies

Criterion: [npm-pin-indirect-dependencies.md](/components/development/audits/npm-pin-indirect-dependencies/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## npm-undeclared-direct-dependency

Criterion: [npm-undeclared-direct-dependency.md](/components/development/audits/npm-undeclared-direct-dependency/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## npm-unused-declared-dependency

Criterion: [npm-unused-declared-dependency.md](/components/development/audits/npm-unused-declared-dependency/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## pin-indirect-dependencies

Criterion: [pin-indirect-dependencies.md](/components/development/audits/pin-indirect-dependencies/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## plan-audit-phase

Criterion: [plan-audit-phase.md](/components/development/audits/plan-audit-phase/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

## plan-history-in-source

Criterion: [plan-history-in-source.md](/components/development/audits/plan-history-in-source/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#139 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#68 |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#998 |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): 64 plan history reference(s) in source, in 15 file(s) (write the reason the code is this way instead of citing the plan step that produced it)
- **client-python-ova** (Status): 1 plan history reference(s) in source, in 1 file(s) (write the reason the code is this way instead of citing the plan step that produced it)
- **instar** (Status): 1 plan history reference(s) in source, in 1 file(s) (write the reason the code is this way instead of citing the plan step that produced it)

## plan-index

Criterion: [plan-index.md](/components/development/audits/plan-index/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | compliant | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

## plan-phase-references

Criterion: [plan-phase-references.md](/components/development/audits/plan-phase-references/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | non-compliant | shakenfist/development#483 |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | non-compliant | shakenfist/private-ci#304 |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#9 |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **development** (Status): 2 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): docs/audits/bypass-actor-identity.md:173, docs/audits/moving-ref-source-protection.md:206
- **private-ci** (Status): 13 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): ARCHITECTURE.md:1585, docs/capacity-claims.md:250, docs/capacity-claims.md:251, docs/capacity-claims.md:280, docs/capacity-claims.md:1590, docs/capacity-claims.md:1623, docs/capacity-claims.md:2255, docs/k3s-node-scaler.md:6, docs/k3s-node-scaler.md:12, docs/k3s-node-scaler.md:76 (+3 more)
- **teneral** (Status): 1 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): docs/api-design.md:19

## plan-retirement

Criterion: [plan-retirement.md](/components/development/audits/plan-retirement/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | non-compliant | shakenfist/client-python#459 |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#160 |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#999 |
| kerbside | non-compliant | shakenfist/kerbside#789 |
| kerbside-client | N/A | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | compliant | - |
| ryll | non-compliant | shakenfist/ryll#840 |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#29 |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python** (Status): 1 plan(s) terminal for more than 90 days: PLAN-vdi-console-tokens.md (Complete, at least 95 days); 2 terminal plan(s) not yet eligible
- **divergulent** (Status): 2 plan(s) terminal for more than 90 days: PLAN-initial.md (Complete, at least 97 days), PLAN-prompt-injection-screening.md (Complete, at least 97 days); 2 terminal plan(s) not yet eligible; 3 row(s) already retired: PLAN-faster-full-run.md, PLAN-full-machine-run.md, PLAN-generated-marking.md
- **instar** (Status): 14 plan(s) terminal for more than 90 days: PLAN-amend.md (Complete, at least 91 days), PLAN-bench-refcount-growth.md (Complete, at least 91 days), PLAN-coverage-fuzzing.md (Complete, at least 91 days), PLAN-create.md (Complete, at least 91 days), PLAN-distro-matrix-ci.md (Complete, at least 91 days) (+9 more); 6 terminal plan(s) not yet eligible; 11 row(s) already retired: PLAN-375-guest-idt.md, PLAN-audit.md, PLAN-bench.md, PLAN-bitmap.md, PLAN-bug-fixes.md (+6 more)
- **kerbside** (Status): 1 plan(s) terminal for more than 90 days: PLAN-proxy-dev-releases.md (Complete, at least 90 days); 5 terminal plan(s) not yet eligible; 7 row(s) already retired: PLAN-demo-install.md, PLAN-host-subject.md, PLAN-kerbside-vdi-tokens.md, PLAN-rust-proxy.md, PLAN-sfui-conversion.md (+2 more); 1 row(s) naming a plan in another repository: line 35
- **ryll** (Status): 1 plan(s) terminal for more than 90 days: PLAN-idle-cpu-and-latency.md (Complete, at least 91 days); 1 terminal plan(s) not yet eligible; 26 row(s) already retired: PLAN-bug-reports.md, PLAN-bugreport-trigger-snapshot.md, PLAN-capture.md, PLAN-crate-extraction.md, PLAN-cursor-rendering.md (+21 more); 13 plan(s) in 1 table(s) with no Status column, which can never become eligible: OPEN-QUESTIONS.md, PLAN-crate-release.md, PLAN-display-iteration-followups.md, PLAN-macbook-bugreport-fixes.md, PLAN-main-event-drops.md (+8 more)
- **uncalibrated-sextant** (Status): 1 plan(s) terminal for more than 90 days: PLAN-first-playable.md (Complete, at least 125 days); 7 terminal plan(s) not yet eligible

## plan-source-references

Criterion: [plan-source-references.md](/components/development/audits/plan-source-references/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | non-compliant | shakenfist/private-ci#317 |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **private-ci** (Status): 4 of 169 plan reference(s) in source or configuration do not resolve, in 3 file(s) (update the path, or use an absolute https://github.com/... URL for a plan in another repository)

## plan-template

Criterion: [plan-template.md](/components/development/audits/plan-template/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | N/A | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#157 |
| client-python-ova | compliant | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | compliant | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | compliant | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): shared block plan-push-audit-phase is stale (v3 embedded, v4 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository)

## pre-commit-node-version

Criterion: [pre-commit-node-version.md](/components/development/audits/pre-commit-node-version/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## push-audit

Criterion: [push-audit.md](/components/development/audits/push-audit/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | N/A | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#175 |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#157 |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): shared block source-file-size is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/source-file-size.md in the development repository)
- **divergulent** (Status): shared block source-file-size is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/source-file-size.md in the development repository)

## pyproject-usage

Criterion: [pyproject-usage.md](/components/development/audits/pyproject-usage/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## python-version

Criterion: [python-version.md](/components/development/audits/python-version/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## readme-absolute-links

Criterion: [readme-absolute-links.md](/components/development/audits/readme-absolute-links/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## readme-structure

Criterion: [readme-structure.md](/components/development/audits/readme-structure/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## release-artifacts-exclude-plans

Criterion: [release-artifacts-exclude-plans.md](/components/development/audits/release-artifacts-exclude-plans/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## release-environment-protection

Criterion: [release-environment-protection.md](/components/development/audits/release-environment-protection/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#18 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **teneral** (Status): the "release" environment does not exist, so GitHub would create it unprotected the first time a release job ran (see RELEASE-SETUP.md)

## release-merge-queue

Criterion: [release-merge-queue.md](/components/development/audits/release-merge-queue/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | non-compliant | shakenfist/occystrap#182 |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | non-compliant | shakenfist/teneral#17 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **occystrap** (Status): No merge queue on default branch "develop", but release.yml releases from it: add a merge_queue rule to the branch's ruleset
- **teneral** (Status): No merge queue on default branch "develop", but release.yml releases from it: add a merge_queue rule to the branch's ruleset

## release-process

Criterion: [release-process.md](/components/development/audits/release-process/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## renovate-lockstep-groups

Criterion: [renovate-lockstep-groups.md](/components/development/audits/renovate-lockstep-groups/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## renovate

Criterion: [renovate.md](/components/development/audits/renovate/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## reusable-workflow-secrets

Criterion: [reusable-workflow-secrets.md](/components/development/audits/reusable-workflow-secrets/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## review-coverage

Criterion: [review-coverage.md](/components/development/audits/review-coverage/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | shakenfist/actions#275 |
| agent-python | N/A | - |
| andris | non-compliant | shakenfist/andris#58 |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | non-compliant | shakenfist/development#449 |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | non-compliant | shakenfist/kerbside#227 |
| kerbside-client | non-compliant | shakenfist/kerbside-client#12 |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | non-compliant | shakenfist/ryll#841 |
| sfui | non-compliant | shakenfist/sfui#42 |
| shakenfist | N/A | - |
| teneral | non-compliant | shakenfist/teneral#12 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **actions** (Status): 164 of 170 in-scope files reviewed at HEAD (1 imported from shakenfist/development); 6 need review (threshold 5)
- **andris** (Status): 9 of 141 in-scope files reviewed at HEAD (9 imported from shakenfist/development); 132 need review (threshold 5)
- **development** (Status): 247 of 259 in-scope files reviewed at HEAD; 12 need review (threshold 5)
- **kerbside** (Status): 129 of 375 in-scope files reviewed at HEAD (6 imported from shakenfist/development); 246 need review (threshold 5)
- **kerbside-client** (Status): 7 of 29 in-scope files reviewed at HEAD (7 imported from shakenfist/development); 22 need review (threshold 5)
- **ryll** (Status): 255 of 318 in-scope files reviewed at HEAD (1 imported from shakenfist/development); 63 need review (threshold 5)
- **sfui** (Status): 6 of 48 in-scope files reviewed at HEAD (6 imported from shakenfist/development); 42 need review (threshold 5)
- **teneral** (Status): 11 of 200 in-scope files reviewed at HEAD (11 imported from shakenfist/development); 189 need review (threshold 5)

## review-scope-completeness

Criterion: [review-scope-completeness.md](/components/development/audits/review-scope-completeness/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | N/A | - |
| teneral | non-compliant | shakenfist/teneral#13 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **teneral** (Status): 13 tracked file(s) are out of review scope only because no include pattern in .vscode/review-scope.toml names them

## review-tracking-templates

Criterion: [review-tracking-templates.md](/components/development/audits/review-tracking-templates/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | N/A | - |
| teneral | non-compliant | shakenfist/teneral#14 |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **teneral** (Status): .github/workflows/prune-reviews.yml differs from templates/review-tracking/prune-reviews.yml. Copy them byte for byte from templates/review-tracking/ in shakenfist/development

## rust-function-length-lint

Criterion: [rust-function-length-lint.md](/components/development/audits/rust-function-length-lint/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | non-compliant | shakenfist/andris#127 |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1000 |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | non-compliant | shakenfist/teneral#21 |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#44 |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#87 |

Details for non-compliant projects:

- **andris** (Status): clippy too_many_lines lint not set to warn or deny in Cargo.toml; clippy.toml missing too-many-lines-threshold
- **instar** (Status): clippy too_many_lines lint not set to warn or deny in src/Cargo.toml; src/clippy.toml missing too-many-lines-threshold; crates/guest-protocol/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/helloworld/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/helloworld/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/helloworld2/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/helloworld2/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/info/core/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/info/operations/copy/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/info/operations/info/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/info/shared/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/info/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/pluggable/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/pluggable/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/pluggable2/core/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/pluggable2/operations/copy/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/pluggable2/shared/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/pluggable2/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block2/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block2/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block3/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block3/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block4/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block4/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block5/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block5/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block6/guest/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself; prototypes/virtio-block6/vmm/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines too_many_lines itself
- **teneral** (Status): clippy too_many_lines lint not set to warn or deny in Cargo.toml; clippy.toml missing too-many-lines-threshold
- **uncalibrated-sextant** (Status): clippy too_many_lines lint not set to warn or deny in Cargo.toml; clippy.toml missing too-many-lines-threshold
- **visual-digest-rust** (Status): clippy too_many_lines lint not set to warn or deny in Cargo.toml; clippy.toml missing too-many-lines-threshold

## rust-unwrap-lint

Criterion: [rust-unwrap-lint.md](/components/development/audits/rust-unwrap-lint/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## scheduled-workflow-health

Criterion: [scheduled-workflow-health.md](/components/development/audits/scheduled-workflow-health/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## scope-coverage

Criterion: [scope-coverage.md](/components/development/audits/scope-coverage/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## secret-handling

Criterion: [secret-handling.md](/components/development/audits/secret-handling/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| teneral | compliant | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## security-sanitization

Criterion: [security-sanitization.md](/components/development/audits/security-sanitization/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## sfui-vendor

Criterion: [sfui-vendor.md](/components/development/audits/sfui-vendor/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | non-compliant | shakenfist/kerbside#790 |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | non-compliant | shakenfist/private-ci#305 |
| ryll | non-compliant | shakenfist/ryll#842 |
| sfui | N/A | - |
| shakenfist | N/A | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **kerbside** (Status): kerbside/api/static/sfui: 4 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout
- **private-ci** (Status): conductor/static/sfui: 45 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout
- **ryll** (Status): ryll/src/web/assets/sfui: 4 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout

## source-size-ratchet

Criterion: [source-size-ratchet.md](/components/development/audits/source-size-ratchet/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | shakenfist/actions#276 |
| agent-python | non-compliant | shakenfist/agent-python#168 |
| andris | non-compliant | shakenfist/andris#126 |
| client-python | non-compliant | shakenfist/client-python#469 |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#184 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#69 |
| clingwrap | non-compliant | shakenfist/clingwrap#162 |
| cloudgood | non-compliant | shakenfist/cloudgood#38 |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#163 |
| hunkydory | non-compliant | shakenfist/hunkydory#182 |
| images | N/A | - |
| instar | compliant | - |
| kerbside | non-compliant | shakenfist/kerbside#791 |
| kerbside-client | non-compliant | shakenfist/kerbside-client#40 |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2165 |
| library-utilities | non-compliant | shakenfist/library-utilities#107 |
| occystrap | non-compliant | shakenfist/occystrap#210 |
| private-ci | N/A | - |
| ryll | compliant | - |
| sfui | non-compliant | shakenfist/sfui#86 |
| shakenfist | non-compliant | shakenfist/shakenfist#5155 |
| teneral | non-compliant | shakenfist/teneral#20 |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#43 |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#86 |

Details for non-compliant projects:

- **actions** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **agent-python** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py; no workflow runs every pre-commit hook (as `pre-commit run --all-files` does) or invokes tools/source-size-ratchet.py or the hook that runs it, so nothing gates a merge or a branch pushed with --no-verify. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **andris** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **client-python** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py; no workflow runs every pre-commit hook (as `pre-commit run --all-files` does) or invokes tools/source-size-ratchet.py or the hook that runs it, so nothing gates a merge or a branch pushed with --no-verify. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **client-python-k3s** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **client-python-ova** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **clingwrap** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py; no workflow runs every pre-commit hook (as `pre-commit run --all-files` does) or invokes tools/source-size-ratchet.py or the hook that runs it, so nothing gates a merge or a branch pushed with --no-verify. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **cloudgood** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **divergulent** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **hunkydory** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **kerbside** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py; no workflow runs every pre-commit hook (as `pre-commit run --all-files` does) or invokes tools/source-size-ratchet.py or the hook that runs it, so nothing gates a merge or a branch pushed with --no-verify. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **kerbside-client** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **kerbside-patches** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **library-utilities** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **occystrap** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **sfui** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **shakenfist** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **teneral** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **uncalibrated-sextant** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it
- **visual-digest-rust** (Status): tools/source-size-ratchet.py is missing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py; no workflow runs every pre-commit hook (as `pre-commit run --all-files` does) or invokes tools/source-size-ratchet.py or the hook that runs it, so nothing gates a merge or a branch pushed with --no-verify. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, and give CI a lane that reaches it

## undeclared-direct-dependency

Criterion: [undeclared-direct-dependency.md](/components/development/audits/undeclared-direct-dependency/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## unused-declared-dependency

Criterion: [unused-declared-dependency.md](/components/development/audits/unused-declared-dependency/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## version-file-gitignore

Criterion: [version-file-gitignore.md](/components/development/audits/version-file-gitignore/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | compliant | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | compliant | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| teneral | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## workflow-standards

Criterion: [workflow-standards.md](/components/development/audits/workflow-standards/)

| Project | flake8wrap | Runners | Static tags | VM size | Permissions | Linting | devpi fallback | devpi IP | Review scope | Review marks | Issue |
|---------|--------|--------|--------|--------|--------|--------|--------|--------|--------|--------|--------|
| actions | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | compliant | - |
| agent-python | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| andris | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | compliant | - |
| client-python | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| client-python-k3s | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| client-python-ova | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| clingwrap | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| cloudgood | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| development | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| divergulent | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| hunkydory | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| images | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| instar | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| kerbside | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | - |
| kerbside-client | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| kerbside-patches | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| library-utilities | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| occystrap | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| private-ci | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| ryll | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| sfui | N/A | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | - |
| shakenfist | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | N/A | N/A | - |
| teneral | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | compliant | - |
| uncalibrated-sextant | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| visual-digest-rust | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |

## Criteria with no automated check

These criteria are written down and judged by a person, so they have no table above. Each says why in its own page:

- [test-coverage.md](/components/development/audits/test-coverage/)
<!-- consistency-audit:end -->
