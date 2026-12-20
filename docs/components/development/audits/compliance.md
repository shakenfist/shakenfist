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
*Generated 2026-12-20T20:57:36.563075+00:00 from `scripts/audit-check.py`; do not edit.*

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## cloud-runner-size

Criterion: [cloud-runner-size.md](/components/development/audits/cloud-runner-size/)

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
| development | N/A | - |
| divergulent | N/A | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | non-compliant | shakenfist/occystrap#233 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#56 |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **occystrap** (Status): 2 relative link(s) in docs/ that do not resolve to a file inside docs/ (use absolute https://github.com/... URLs, which survive the docs site import): docs/plans/PLAN-registry-proxy-future-phase-03-push-audit.md -> ../../PUSH-AUDIT.md, docs/plans/PLAN-registry-proxy-future.md -> ../../PUSH-AUDIT.md
- **uncalibrated-sextant** (Status): 1 relative link(s) in docs/ that do not resolve to a file inside docs/ (use absolute https://github.com/... URLs, which survive the docs site import): docs/build-pipeline.md -> ../ARCHITECTURE.md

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | compliant | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## fork-guards

Criterion: [fork-guards.md](/components/development/audits/fork-guards/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | shakenfist/actions#327 |
| agent-python | non-compliant | shakenfist/agent-python#178 |
| andris | non-compliant | shakenfist/andris#211 |
| client-python | non-compliant | shakenfist/client-python#494 |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#202 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#80 |
| clingwrap | non-compliant | shakenfist/clingwrap#177 |
| cloudgood | non-compliant | shakenfist/cloudgood#47 |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#170 |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | non-compliant | shakenfist/hunkydory#201 |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | non-compliant | shakenfist/kerbside-client#65 |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2220 |
| library-utilities | non-compliant | shakenfist/library-utilities#117 |
| occystrap | non-compliant | shakenfist/occystrap#247 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#956 |
| sfui | non-compliant | shakenfist/sfui#98 |
| shakenfist | non-compliant | shakenfist/shakenfist#5369 |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#42 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#60 |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#103 |

Details for non-compliant projects:

- **actions** (Status): This repository has 8 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **agent-python** (Status): This repository has 8 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **andris** (Status): This repository has 10 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **client-python** (Status): This repository has 9 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **client-python-k3s** (Status): This repository has 7 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **client-python-ova** (Status): This repository has 7 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **clingwrap** (Status): This repository has 8 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **cloudgood** (Status): This repository has 2 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **divergulent** (Status): This repository has 5 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **hunkydory** (Status): This repository has 9 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **kerbside-client** (Status): This repository has 6 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **kerbside-patches** (Status): This repository has 14 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **library-utilities** (Status): This repository has 5 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **occystrap** (Status): This repository has 12 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **ryll** (Status): This repository has 20 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **sfui** (Status): This repository has 4 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **shakenfist** (Status): This repository has 15 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **teneral** (Status): This repository has 10 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **uncalibrated-sextant** (Status): This repository has 6 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **visual-digest-rust** (Status): This repository has 6 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor

## fork-inventory

Criterion: [fork-inventory.md](/components/development/audits/fork-inventory/)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1154 |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **instar** (Status): Posture "approval" needs an entry for each of 17 self-hosted job(s) a fork pull request reaches, and there is no .github/fork-exposure.json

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1153 |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | non-compliant | shakenfist/occystrap#232 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **instar** (Status): AGENTS.md is 306 lines / 2319 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link
- **occystrap** (Status): AGENTS.md is 305 lines / 1945 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## mach33labs-links

Criterion: [mach33labs-links.md](/components/development/audits/mach33labs-links/)

| Project | GitHub Website | Package URLs | Issue |
|---------|--------|--------|--------|
| actions | compliant | N/A | - |
| agent-python | compliant | compliant | - |
| andris | compliant | compliant | - |
| client-python | compliant | compliant | - |
| client-python-k3s | compliant | compliant | - |
| client-python-ova | compliant | compliant | - |
| clingwrap | compliant | compliant | - |
| cloudgood | compliant | N/A | - |
| development | compliant | N/A | - |
| divergulent | compliant | compliant | - |
| divergulent-reviews | N/A | N/A | - |
| homebrew-tap | N/A | N/A | - |
| hunkydory | compliant | N/A | - |
| images | N/A | N/A | - |
| instar | compliant | compliant | - |
| kerbside | compliant | compliant | - |
| kerbside-client | compliant | compliant | - |
| kerbside-patches | compliant | N/A | - |
| library-utilities | compliant | compliant | - |
| occystrap | compliant | compliant | - |
| private-ci | N/A | N/A | - |
| reproducables | N/A | N/A | - |
| ryll | compliant | compliant | - |
| sfui | compliant | N/A | - |
| shakenfist | compliant | compliant | - |
| sonobouy | N/A | N/A | - |
| teneral | compliant | compliant | - |
| uefi-latency-guest | N/A | N/A | - |
| uncalibrated-sextant | compliant | N/A | - |
| visual-digest-rust | compliant | compliant | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## merge-process

Criterion: [merge-process.md](/components/development/audits/merge-process/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | - |
| agent-python | non-compliant | - |
| andris | N/A | - |
| client-python | non-compliant | - |
| client-python-k3s | non-compliant | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | N/A | - |
| divergulent | N/A | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | non-compliant | shakenfist/kerbside#852 |
| kerbside-client | N/A | - |
| kerbside-patches | non-compliant | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | - |
| sfui | N/A | - |
| shakenfist | non-compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **actions** (Status): no MERGE-TEMPLATE.md, and pull request #323 came from a fork that has since been deleted, so nothing says how work from outside this repository is reviewed and merged (see templates/merge-process/README.md in the development repository)
- **agent-python** (Status): no MERGE-TEMPLATE.md, and pull request #38 came from linsomniac/agent-python, so nothing says how work from outside this repository is reviewed and merged (see templates/merge-process/README.md in the development repository)
- **client-python** (Status): no MERGE-TEMPLATE.md, and pull request #9 came from mandoonandy/client-python, so nothing says how work from outside this repository is reviewed and merged (see templates/merge-process/README.md in the development repository)
- **client-python-k3s** (Status): missing shared block fork-safe-check (copy it verbatim from templates/shared-blocks/fork-safe-check.md in the development repository); missing shared block merge-process-philosophy (copy it verbatim from templates/shared-blocks/merge-process-philosophy.md in the development repository); missing shared block merge-process-teachy-level (copy it verbatim from templates/shared-blocks/merge-process-teachy-level.md in the development repository); missing shared block merge-process-state-file-setup (copy it verbatim from templates/shared-blocks/merge-process-state-file-setup.md in the development repository); missing shared block merge-process-wave0-tooling (copy it verbatim from templates/shared-blocks/merge-process-wave0-tooling.md in the development repository); missing shared block merge-process-scanner-self-match (copy it verbatim from templates/shared-blocks/merge-process-scanner-self-match.md in the development repository); missing shared block merge-process-injection-brief (copy it verbatim from templates/shared-blocks/merge-process-injection-brief.md in the development repository); missing shared block merge-process-injection-reporting (copy it verbatim from templates/shared-blocks/merge-process-injection-reporting.md in the development repository); missing shared block merge-process-triage (copy it verbatim from templates/shared-blocks/merge-process-triage.md in the development repository); missing shared block merge-process-followup-plan-sections (copy it verbatim from templates/shared-blocks/merge-process-followup-plan-sections.md in the development repository); missing shared block merge-process-fork-ci-approval (copy it verbatim from templates/shared-blocks/merge-process-fork-ci-approval.md in the development repository); missing shared block merge-process-state-file-moments (copy it verbatim from templates/shared-blocks/merge-process-state-file-moments.md in the development repository); missing shared block merge-process-state-file-habits (copy it verbatim from templates/shared-blocks/merge-process-state-file-habits.md in the development repository)
- **kerbside** (Status): no MERGE-TEMPLATE.md, and pull request #1 came from fifieldt/kerbside, so nothing says how work from outside this repository is reviewed and merged (see templates/merge-process/README.md in the development repository)
- **kerbside-patches** (Status): no MERGE-TEMPLATE.md, and pull request #1 came from fifieldt/kerbside-patches, so nothing says how work from outside this repository is reviewed and merged (see templates/merge-process/README.md in the development repository)
- **ryll** (Status): missing shared block fork-safe-check (copy it verbatim from templates/shared-blocks/fork-safe-check.md in the development repository); missing shared block merge-process-philosophy (copy it verbatim from templates/shared-blocks/merge-process-philosophy.md in the development repository); missing shared block merge-process-teachy-level (copy it verbatim from templates/shared-blocks/merge-process-teachy-level.md in the development repository); missing shared block merge-process-state-file-setup (copy it verbatim from templates/shared-blocks/merge-process-state-file-setup.md in the development repository); missing shared block merge-process-wave0-tooling (copy it verbatim from templates/shared-blocks/merge-process-wave0-tooling.md in the development repository); missing shared block merge-process-scanner-self-match (copy it verbatim from templates/shared-blocks/merge-process-scanner-self-match.md in the development repository); missing shared block merge-process-injection-brief (copy it verbatim from templates/shared-blocks/merge-process-injection-brief.md in the development repository); missing shared block merge-process-injection-reporting (copy it verbatim from templates/shared-blocks/merge-process-injection-reporting.md in the development repository); missing shared block merge-process-triage (copy it verbatim from templates/shared-blocks/merge-process-triage.md in the development repository); missing shared block merge-process-followup-plan-sections (copy it verbatim from templates/shared-blocks/merge-process-followup-plan-sections.md in the development repository); missing shared block merge-process-fork-ci-approval (copy it verbatim from templates/shared-blocks/merge-process-fork-ci-approval.md in the development repository); missing shared block merge-process-state-file-moments (copy it verbatim from templates/shared-blocks/merge-process-state-file-moments.md in the development repository); missing shared block merge-process-state-file-habits (copy it verbatim from templates/shared-blocks/merge-process-state-file-habits.md in the development repository)
- **shakenfist** (Status): missing shared block fork-safe-check (copy it verbatim from templates/shared-blocks/fork-safe-check.md in the development repository); missing shared block merge-process-philosophy (copy it verbatim from templates/shared-blocks/merge-process-philosophy.md in the development repository); missing shared block merge-process-teachy-level (copy it verbatim from templates/shared-blocks/merge-process-teachy-level.md in the development repository); missing shared block merge-process-state-file-setup (copy it verbatim from templates/shared-blocks/merge-process-state-file-setup.md in the development repository); missing shared block merge-process-wave0-tooling (copy it verbatim from templates/shared-blocks/merge-process-wave0-tooling.md in the development repository); missing shared block merge-process-scanner-self-match (copy it verbatim from templates/shared-blocks/merge-process-scanner-self-match.md in the development repository); missing shared block merge-process-injection-brief (copy it verbatim from templates/shared-blocks/merge-process-injection-brief.md in the development repository); missing shared block merge-process-injection-reporting (copy it verbatim from templates/shared-blocks/merge-process-injection-reporting.md in the development repository); missing shared block merge-process-triage (copy it verbatim from templates/shared-blocks/merge-process-triage.md in the development repository); missing shared block merge-process-followup-plan-sections (copy it verbatim from templates/shared-blocks/merge-process-followup-plan-sections.md in the development repository); missing shared block merge-process-fork-ci-approval (copy it verbatim from templates/shared-blocks/merge-process-fork-ci-approval.md in the development repository); missing shared block merge-process-state-file-moments (copy it verbatim from templates/shared-blocks/merge-process-state-file-moments.md in the development repository); missing shared block merge-process-state-file-habits (copy it verbatim from templates/shared-blocks/merge-process-state-file-habits.md in the development repository)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## mermaid-lint-ci

Criterion: [mermaid-lint-ci.md](/components/development/audits/mermaid-lint-ci/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | N/A | - |
| client-python | N/A | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#201 |
| client-python-ova | N/A | - |
| clingwrap | compliant | - |
| cloudgood | non-compliant | shakenfist/cloudgood#42 |
| development | compliant | - |
| divergulent | N/A | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | non-compliant | shakenfist/occystrap#234 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): mermaid diagrams are not linted: no CI workflow calls shakenfist/actions/mermaid-lint@main (copy templates/mermaid-lint/ from the development repository)
- **cloudgood** (Status): mermaid diagrams are linted by a local copy of tools/mermaid-lint.sh, in mermaid-lint.yml, rather than by the shared checker: replace that step with "uses: shakenfist/actions/mermaid-lint@main" (copy templates/mermaid-lint/ from the development repository)
- **occystrap** (Status): mermaid diagrams are linted by a local copy of tools/mermaid-lint.sh, in mermaid-lint.yml, rather than by the shared checker: replace that step with "uses: shakenfist/actions/mermaid-lint@main" (copy templates/mermaid-lint/ from the development repository)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | non-compliant | shakenfist/occystrap#235 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **occystrap** (Status): 1 of 1 incomplete master plan(s) do not end with a phase running PUSH-AUDIT.md, which the plan-push-audit-phase shared block requires; each is named with the fix it needs: PLAN-static-registry.md (no push audit phase; phase 5 is "Multi-Architecture Support"); 1 plan(s) with no phases this check can read, not judged: PLAN-compatibility.md

## plan-history-in-source

Criterion: [plan-history-in-source.md](/components/development/audits/plan-history-in-source/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#139 |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): 64 plan history reference(s) in source, in 15 file(s) (write the reason the code is this way instead of citing the plan step that produced it)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

## plan-phase-references

Criterion: [plan-phase-references.md](/components/development/audits/plan-phase-references/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | non-compliant | shakenfist/andris#210 |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **andris** (Status): 1 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): docs/performance/flow-control-baseline.md:95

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
| development | non-compliant | shakenfist/development#608 |
| divergulent | non-compliant | shakenfist/divergulent#160 |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | non-compliant | shakenfist/library-utilities#111 |
| occystrap | non-compliant | shakenfist/occystrap#241 |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python** (Status): 2 plan(s) terminal for more than 90 days: PLAN-agent-operation-deadlines-phase-06-client.md (Complete, at least 109 days), PLAN-vdi-console-tokens.md (Complete, at least 109 days); 1 terminal plan(s) not yet eligible
- **development** (Status): 3 plan(s) terminal for more than 90 days: PLAN-push-audit-phase.md (Complete, at least 90 days), PLAN-review-coverage.md (Complete, at least 90 days), PLAN-review-unit-size.md (Complete, at least 90 days); 13 terminal plan(s) not yet eligible; 4 row(s) already retired: PLAN-audit-scripts-restructure.md, PLAN-consistency.md, PLAN-llm-doc-structure.md, PLAN-scope-coverage.md
- **divergulent** (Status): 4 plan(s) terminal for more than 90 days: PLAN-initial.md (Complete, at least 102 days), PLAN-patch-classification.md (Complete, at least 102 days), PLAN-prompt-injection-screening.md (Complete, at least 102 days), PLAN-published-cache.md (Complete, at least 102 days); 3 row(s) already retired: PLAN-faster-full-run.md, PLAN-full-machine-run.md, PLAN-generated-marking.md
- **library-utilities** (Status): 1 plan(s) terminal for more than 90 days: PLAN-loki.md (Superseded, at least 108 days)
- **occystrap** (Status): 7 plan(s) terminal for more than 90 days: PLAN-info-check.md (Complete, at least 100 days), PLAN-make-the-speed.md (Complete, at least 100 days), PLAN-post-write-verification.md (Complete, at least 100 days), PLAN-quay-label-search.md (Complete, at least 100 days), PLAN-registry-proxy.md (Complete, at least 100 days) (+2 more); 1 terminal plan(s) not yet eligible

## plan-shared-blocks

Criterion: [plan-shared-blocks.md](/components/development/audits/plan-shared-blocks/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | compliant | - |
| client-python | N/A | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#187 |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): PLAN-airgap-install.md carries plan-file-conventions v2 (v3 current); PLAN-airgap-install.md carries plan-push-audit-phase v3 (v5 current); PLAN-airgap-install.md carries plan-phase-landing v1 (v2 current). Copy each verbatim from templates/shared-blocks/ in the development repository.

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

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
| divergulent | non-compliant | shakenfist/divergulent#166 |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2184 |
| library-utilities | N/A | - |
| occystrap | non-compliant | shakenfist/occystrap#237 |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): shared block plan-file-conventions is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/plan-file-conventions.md in the development repository); shared block plan-push-audit-phase is stale (v3 embedded, v5 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository); shared block plan-phase-landing is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/plan-phase-landing.md in the development repository)
- **divergulent** (Status): shared block plan-file-conventions is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/plan-file-conventions.md in the development repository); shared block plan-push-audit-phase is stale (v4 embedded, v5 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository); shared block plan-phase-landing is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/plan-phase-landing.md in the development repository)
- **kerbside-patches** (Status): shared block plan-file-conventions is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/plan-file-conventions.md in the development repository); shared block plan-push-audit-phase is stale (v4 embedded, v5 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository); shared block plan-phase-landing is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/plan-phase-landing.md in the development repository)
- **occystrap** (Status): shared block plan-file-conventions is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/plan-file-conventions.md in the development repository); shared block plan-push-audit-phase is stale (v4 embedded, v5 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository); shared block plan-phase-landing is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/plan-phase-landing.md in the development repository)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| client-python-k3s | compliant | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#29 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **teneral** (Status): shared block comment-proportion is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/comment-proportion.md in the development repository); shared block readme-discipline is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/readme-discipline.md in the development repository)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | non-compliant | shakenfist/occystrap#182 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#17 |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## review-coverage

Criterion: [review-coverage.md](/components/development/audits/review-coverage/)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | non-compliant | shakenfist/kerbside#227 |
| kerbside-client | non-compliant | shakenfist/kerbside-client#12 |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#841 |
| sfui | non-compliant | shakenfist/sfui#42 |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#12 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **kerbside** (Status): 135 of 393 in-scope files reviewed at HEAD (5 imported from shakenfist/development); 258 need review (threshold 5)
- **kerbside-client** (Status): 8 of 40 in-scope files reviewed at HEAD (8 imported from shakenfist/development); 32 need review (threshold 5)
- **ryll** (Status): 306 of 361 in-scope files reviewed at HEAD (2 imported from shakenfist/development); 55 need review (threshold 5)
- **sfui** (Status): 7 of 51 in-scope files reviewed at HEAD (7 imported from shakenfist/development); 44 need review (threshold 5)
- **teneral** (Status): 12 of 258 in-scope files reviewed at HEAD (12 imported from shakenfist/development); 246 need review (threshold 5)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

## rust-function-length-lint

Criterion: [rust-function-length-lint.md](/components/development/audits/rust-function-length-lint/)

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

## security-policy

Criterion: [security-policy.md](/components/development/audits/security-policy/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | non-compliant | shakenfist/agent-python#173 |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#188 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#75 |
| clingwrap | compliant | - |
| cloudgood | non-compliant | shakenfist/cloudgood#44 |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#167 |
| divergulent-reviews | non-compliant | shakenfist/divergulent-reviews#2 |
| homebrew-tap | non-compliant | shakenfist/homebrew-tap#1 |
| hunkydory | non-compliant | shakenfist/hunkydory#202 |
| images | non-compliant | shakenfist/images#81 |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | non-compliant | shakenfist/kerbside-client#66 |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2188 |
| library-utilities | non-compliant | shakenfist/library-utilities#113 |
| occystrap | non-compliant | shakenfist/occystrap#239 |
| private-ci | N/A | - |
| reproducables | non-compliant | shakenfist/reproducables#1 |
| ryll | compliant | - |
| sfui | non-compliant | shakenfist/sfui#93 |
| shakenfist | compliant | - |
| sonobouy | non-compliant | shakenfist/sonobouy#1 |
| teneral | non-compliant | shakenfist/teneral#32 |
| uefi-latency-guest | non-compliant | shakenfist/uefi-latency-guest#1 |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#54 |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **agent-python** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **client-python-k3s** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **client-python-ova** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **cloudgood** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **divergulent** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **divergulent-reviews** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **homebrew-tap** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **hunkydory** (Status): SECURITY.md differs from templates/security-policy/SECURITY.md outside its per-repository section
- **images** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **kerbside-client** (Status): SECURITY.md differs from templates/security-policy/SECURITY.md outside its per-repository section
- **kerbside-patches** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **library-utilities** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **occystrap** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **reproducables** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **sfui** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **sonobouy** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **teneral** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **uefi-latency-guest** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **uncalibrated-sextant** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | N/A | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | non-compliant | shakenfist/kerbside#864 |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | non-compliant | shakenfist/private-ci#343 |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#957 |
| sfui | N/A | - |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **kerbside** (Status): kerbside/api/static/sfui: 5 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout
- **private-ci** (Status): conductor/static/sfui: 19 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout
- **ryll** (Status): ryll/src/web/assets/sfui: 5 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout

## source-size-ratchet

Criterion: [source-size-ratchet.md](/components/development/audits/source-size-ratchet/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | compliant | - |
| client-python | compliant | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#184 |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#163 |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1155 |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2165 |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): tools/source-size-ratchet.py is missing; tools/comment-block-baseline is missing or not a regular file, so the comment-block pass counts oversize comment blocks and enforces nothing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **divergulent** (Status): tools/source-size-ratchet.py is missing; tools/comment-block-baseline is missing or not a regular file, so the comment-block pass counts oversize comment blocks and enforces nothing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **instar** (Status): tools/comment-block-baseline is missing or not a regular file, so the comment-block pass counts oversize comment blocks and enforces nothing. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **kerbside-patches** (Status): tools/source-size-ratchet.py is missing; tools/comment-block-baseline is missing or not a regular file, so the comment-block pass counts oversize comment blocks and enforces nothing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`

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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | N/A | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | compliant | - |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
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
| divergulent-reviews | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| homebrew-tap | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| hunkydory | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| images | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| instar | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| kerbside | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | - |
| kerbside-client | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| kerbside-patches | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| library-utilities | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| occystrap | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| private-ci | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| reproducables | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| ryll | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| sfui | N/A | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | - |
| shakenfist | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | N/A | N/A | - |
| sonobouy | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| teneral | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | compliant | - |
| uefi-latency-guest | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| uncalibrated-sextant | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| visual-digest-rust | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |

## Criteria with no automated check

These criteria are written down and judged by a person, so they have no table above. Each says why in its own page:

- [test-coverage.md](/components/development/audits/test-coverage/)
<!-- consistency-audit:end -->
