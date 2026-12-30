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
*Generated 2026-12-27T21:43:27.001920+00:00 from `scripts/audit-check.py`; do not edit.*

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
| kerbside-client | non-compliant | shakenfist/kerbside-client#74 |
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

- **kerbside-client** (Status): 1 relative link(s) in docs/ that do not resolve to a file inside docs/ (use absolute https://github.com/... URLs, which survive the docs site import): docs/releasing.md -> ../RELEASE-SETUP.md
- **occystrap** (Status): 2 relative link(s) in docs/ that do not resolve to a file inside docs/ (use absolute https://github.com/... URLs, which survive the docs site import): docs/plans/PLAN-registry-proxy-future-phase-03-push-audit.md -> ../../PUSH-AUDIT.md, docs/plans/PLAN-registry-proxy-future.md -> ../../PUSH-AUDIT.md
- **uncalibrated-sextant** (Status): 1 relative link(s) in docs/ that do not resolve to a file inside docs/ (use absolute https://github.com/... URLs, which survive the docs site import): docs/build-pipeline.md -> ../ARCHITECTURE.md

## docs-line-references

Criterion: [docs-line-references.md](/components/development/audits/docs-line-references/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | compliant | - |
| andris | non-compliant | shakenfist/andris#236 |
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
| shakenfist | non-compliant | shakenfist/shakenfist#5457 |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **andris** (Status): 30 line(s) in the documentation cite code by line number, which goes stale on the next edit to that code (name the function or class instead, or use a GitHub permalink pinned to a commit sha): docs/wayland.md:34, docs/wayland.md:38, docs/wayland.md:40, docs/wayland.md:50, docs/wayland.md:51, docs/wayland.md:52, docs/wayland.md:53, docs/wayland.md:57, docs/wayland.md:61, docs/wayland.md:66 (+20 more)
- **shakenfist** (Status): 63 line(s) in the documentation cite code by line number, which goes stale on the next edit to that code (name the function or class instead, or use a GitHub permalink pinned to a commit sha): docs/developer_guide/database_internals.md:572, docs/developer_guide/database_internals.md:583, docs/developer_guide/database_internals.md:584, docs/developer_guide/database_internals.md:585, docs/developer_guide/database_internals.md:586, docs/developer_guide/database_internals.md:587, docs/developer_guide/database_internals.md:588, docs/developer_guide/database_internals.md:589, docs/developer_guide/database_internals.md:590, docs/developer_guide/database_internals.md:591 (+53 more)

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
| agent-python | non-compliant | shakenfist/agent-python#179 |
| andris | compliant | - |
| client-python | non-compliant | shakenfist/client-python#499 |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#208 |
| client-python-ova | compliant | - |
| clingwrap | non-compliant | shakenfist/clingwrap#178 |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1212 |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2242 |
| library-utilities | non-compliant | shakenfist/library-utilities#118 |
| occystrap | non-compliant | shakenfist/occystrap#252 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | non-compliant | shakenfist/sfui#100 |
| shakenfist | non-compliant | shakenfist/shakenfist#5464 |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#108 |

Details for non-compliant projects:

- **agent-python** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **client-python** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **client-python-k3s** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **clingwrap** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **instar** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **kerbside-patches** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **library-utilities** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **occystrap** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **sfui** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **shakenfist** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte
- **visual-digest-rust** (Status): .github/workflows/export-repo-config.yml differs from templates/export-repo-config/export-repo-config.yml in shakenfist/development. Copy it byte for byte

## fork-guards

Criterion: [fork-guards.md](/components/development/audits/fork-guards/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | shakenfist/actions#327 |
| agent-python | non-compliant | shakenfist/agent-python#178 |
| andris | non-compliant | shakenfist/andris#243 |
| client-python | compliant | - |
| client-python-k3s | compliant | - |
| client-python-ova | non-compliant | shakenfist/client-python-ova#80 |
| clingwrap | non-compliant | shakenfist/clingwrap#177 |
| cloudgood | non-compliant | shakenfist/cloudgood#47 |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | non-compliant | shakenfist/hunkydory#201 |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2220 |
| library-utilities | non-compliant | shakenfist/library-utilities#117 |
| occystrap | non-compliant | shakenfist/occystrap#247 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#956 |
| sfui | non-compliant | shakenfist/sfui#98 |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#42 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#60 |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#103 |

Details for non-compliant projects:

- **actions** (Status): This repository has 9 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **agent-python** (Status): This repository has 8 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **andris** (Status): This repository has 10 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: .github/fork-posture.json declares posture "approval+guards", which is none of guards, approval, both. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **client-python-ova** (Status): This repository has 7 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **clingwrap** (Status): This repository has 8 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **cloudgood** (Status): This repository has 2 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **hunkydory** (Status): This repository has 9 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **kerbside-patches** (Status): This repository has 14 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **library-utilities** (Status): This repository has 5 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **occystrap** (Status): This repository has 12 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **ryll** (Status): This repository has 20 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
- **sfui** (Status): This repository has 4 fork-reachable job(s) this criterion measures and no readable statement of how it handles fork pull requests: there is no .github/fork-posture.json. Declare posture "guards", "approval" or "both" in .github/fork-posture.json, pointing "documented" at the prose that says so for a contributor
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
| client-python | compliant | - |
| client-python-k3s | compliant | - |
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
| kerbside | compliant | - |
| kerbside-client | compliant | - |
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
| divergulent | non-compliant | shakenfist/divergulent#200 |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1208 |
| kerbside | non-compliant | shakenfist/kerbside#905 |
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

- **divergulent** (Status): AGENTS.md is 320 lines / 2510 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link; ARCHITECTURE.md is 547 lines / 4535 words (limits: 500 lines, 4000 words); move detail into docs/ and leave a summary and a link
- **instar** (Status): AGENTS.md is 330 lines / 2571 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link
- **kerbside** (Status): AGENTS.md is 302 lines / 2228 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link; ARCHITECTURE.md is 505 lines / 3485 words (limits: 500 lines, 4000 words); move detail into docs/ and leave a summary and a link
- **occystrap** (Status): AGENTS.md is 302 lines / 1915 words (limits: 300 lines, 2500 words); move detail into docs/ and leave a summary and a link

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
| kerbside-client | non-compliant | compliant | shakenfist/kerbside-client#75 |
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

Details for non-compliant projects:

- **kerbside-client** (GitHub Website): The GitHub Website field is https://mach33labs.com/projects/kerbside/, the sheet for kerbside, not for kerbside-client: use https://mach33labs.com/projects/kerbside-client/

## merge-group-cancellation

Criterion: [merge-group-cancellation.md](/components/development/audits/merge-group-cancellation/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | shakenfist/actions#342 |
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

Details for non-compliant projects:

- **actions** (Status): 1 problem(s) with merge_group cancellation: pr-auto-review.yml:review (a reusable workflow group made only of caller contexts is the same group for every invocation on a ref). A group must be shared with the run that supersedes it -- key it on github.event.merge_group.base_ref rather than anything minted per rebuild -- and not shared with anything running beside it. See docs/audits/merge-group-cancellation.md, or mark a deliberate exception with an "audit-ok: merge-group-cancellation" comment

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
| kerbside | compliant | - |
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
| client-python-k3s | compliant | - |
| client-python-ova | N/A | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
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
| client-python | N/A | - |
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
| client-python-k3s | compliant | - |
| client-python-ova | compliant | - |
| clingwrap | compliant | - |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | non-compliant | shakenfist/divergulent#202 |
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

- **divergulent** (Status): 3 plan history reference(s) in source, in 2 file(s) (write the reason the code is this way instead of citing the plan step that produced it)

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
| actions | non-compliant | shakenfist/actions#341 |
| agent-python | compliant | - |
| andris | non-compliant | shakenfist/andris#238 |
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
| teneral | non-compliant | shakenfist/teneral#50 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **actions** (Status): 1 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): docs/ansible.md:332
- **andris** (Status): 5 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): docs/wayland.md:776, docs/wayland.md:838, docs/wayland.md:858, docs/wayland.md:861, docs/wayland.md:986
- **teneral** (Status): 1 plan phase reference(s) in documentation (describe the current behaviour, or link the master plan in docs/plans/ instead of citing a phase number): docs/binding-store.md:1317

## plan-retirement

Criterion: [plan-retirement.md](/components/development/audits/plan-retirement/)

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
| kerbside | non-compliant | shakenfist/kerbside#908 |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | non-compliant | shakenfist/library-utilities#111 |
| occystrap | non-compliant | shakenfist/occystrap#241 |
| private-ci | compliant | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | compliant | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5461 |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **kerbside** (Status): 1 plan(s) terminal for more than 90 days: PLAN-use-case-docs.md (Complete, at least 90 days); 6 terminal plan(s) not yet eligible; 8 row(s) already retired: PLAN-demo-install.md, PLAN-host-subject.md, PLAN-kerbside-vdi-tokens.md, PLAN-proxy-dev-releases.md, PLAN-rust-proxy.md (+3 more); 1 row(s) naming a plan in another repository: line 35
- **library-utilities** (Status): 1 plan(s) terminal for more than 90 days: PLAN-loki.md (Superseded, at least 115 days)
- **occystrap** (Status): 7 plan(s) terminal for more than 90 days: PLAN-info-check.md (Complete, at least 107 days), PLAN-make-the-speed.md (Complete, at least 107 days), PLAN-post-write-verification.md (Complete, at least 107 days), PLAN-quay-label-search.md (Complete, at least 107 days), PLAN-registry-proxy.md (Complete, at least 107 days) (+2 more); 1 terminal plan(s) not yet eligible
- **shakenfist** (Status): 1 plan(s) terminal for more than 90 days: PLAN-api-input-validation.md (Complete, at least 90 days); 13 terminal plan(s) not yet eligible; 19 row(s) already retired: PLAN-agent-operation-deadlines.md, PLAN-artifact-fetch-retry-with-backoff.md, PLAN-attribute-field-masks.md, PLAN-auth-federation.md, PLAN-byo-mariadb.md (+14 more)

## plan-shared-blocks

Criterion: [plan-shared-blocks.md](/components/development/audits/plan-shared-blocks/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | N/A | - |
| andris | non-compliant | shakenfist/andris#241 |
| client-python | N/A | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#207 |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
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
| ryll | non-compliant | shakenfist/ryll#975 |
| sfui | N/A | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5462 |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#52 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **andris** (Status): PLAN-wayland.md carries subagent-step-guidance v1 (v2 current); PLAN-telemetry.md carries subagent-step-guidance v1 (v2 current). Copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository.
- **client-python-k3s** (Status): PLAN-airgap-install.md carries subagent-step-guidance v1 (v2 current). Copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository.
- **ryll** (Status): PLAN-untrusted-value-sweep.md carries subagent-step-guidance v1 (v2 current); PLAN-crate-boundaries.md carries subagent-step-guidance v1 (v2 current); PLAN-bugreport-split.md carries subagent-step-guidance v1 (v2 current). Copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository.
- **shakenfist** (Status): PLAN-grpc-bounded-replies.md carries subagent-step-guidance v1 (v2 current); PLAN-idle-load-measurement.md carries subagent-step-guidance v1 (v2 current). Copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository.
- **teneral** (Status): PLAN-teneral-implementation.md carries subagent-step-guidance v1 (v2 current). Copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository.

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
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | N/A | - |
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
| andris | non-compliant | shakenfist/andris#240 |
| client-python | N/A | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#206 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#81 |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1210 |
| kerbside | non-compliant | shakenfist/kerbside#907 |
| kerbside-client | N/A | - |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2184 |
| library-utilities | N/A | - |
| occystrap | non-compliant | shakenfist/occystrap#237 |
| private-ci | non-compliant | shakenfist/private-ci#366 |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#974 |
| sfui | N/A | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5460 |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#51 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | non-compliant | shakenfist/uncalibrated-sextant#62 |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **andris** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **client-python-k3s** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **client-python-ova** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **instar** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **kerbside** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **kerbside-patches** (Status): shared block plan-file-conventions is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/plan-file-conventions.md in the development repository); shared block plan-push-audit-phase is stale (v4 embedded, v5 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository); shared block plan-phase-landing is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/plan-phase-landing.md in the development repository); shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **occystrap** (Status): shared block plan-file-conventions is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/plan-file-conventions.md in the development repository); shared block plan-push-audit-phase is stale (v4 embedded, v5 current; copy it verbatim from templates/shared-blocks/plan-push-audit-phase.md in the development repository); shared block plan-phase-landing is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/plan-phase-landing.md in the development repository); shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **private-ci** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **ryll** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **shakenfist** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **teneral** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)
- **uncalibrated-sextant** (Status): shared block subagent-step-guidance is stale (v1 embedded, v2 current; copy it verbatim from templates/shared-blocks/subagent-step-guidance.md in the development repository)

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
| andris | non-compliant | shakenfist/andris#239 |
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
| ryll | non-compliant | shakenfist/ryll#973 |
| sfui | compliant | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5459 |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **andris** (Status): shared block source-file-size is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/source-file-size.md in the development repository); missing shared block log-context (copy it verbatim from templates/shared-blocks/log-context.md in the development repository); missing shared block reading-guide-discipline (copy it verbatim from templates/shared-blocks/reading-guide-discipline.md in the development repository); missing shared block test-tooling-separation (copy it verbatim from templates/shared-blocks/test-tooling-separation.md in the development repository); missing shared block evidence-controls (copy it verbatim from templates/shared-blocks/evidence-controls.md in the development repository)
- **ryll** (Status): shared block source-file-size is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/source-file-size.md in the development repository); missing shared block log-context (copy it verbatim from templates/shared-blocks/log-context.md in the development repository); missing shared block reading-guide-discipline (copy it verbatim from templates/shared-blocks/reading-guide-discipline.md in the development repository); missing shared block test-tooling-separation (copy it verbatim from templates/shared-blocks/test-tooling-separation.md in the development repository); missing shared block evidence-controls (copy it verbatim from templates/shared-blocks/evidence-controls.md in the development repository)
- **shakenfist** (Status): shared block source-file-size is stale (v2 embedded, v3 current; copy it verbatim from templates/shared-blocks/source-file-size.md in the development repository); missing shared block log-context (copy it verbatim from templates/shared-blocks/log-context.md in the development repository); missing shared block reading-guide-discipline (copy it verbatim from templates/shared-blocks/reading-guide-discipline.md in the development repository); missing shared block test-tooling-separation (copy it verbatim from templates/shared-blocks/test-tooling-separation.md in the development repository); missing shared block evidence-controls (copy it verbatim from templates/shared-blocks/evidence-controls.md in the development repository)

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

## reading-guide

Criterion: [reading-guide.md](/components/development/audits/reading-guide/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | N/A | - |
| andris | non-compliant | shakenfist/andris#237 |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | non-compliant | shakenfist/development#656 |
| divergulent | non-compliant | shakenfist/divergulent#201 |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | N/A | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1209 |
| kerbside | non-compliant | shakenfist/kerbside#906 |
| kerbside-client | N/A | - |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2241 |
| library-utilities | N/A | - |
| occystrap | non-compliant | shakenfist/occystrap#251 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#972 |
| sfui | N/A | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5458 |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#49 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **andris** (Status): README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **development** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 50 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **divergulent** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 64 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **instar** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 307 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **kerbside** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 125 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **kerbside-patches** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 62 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **occystrap** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 38 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **ryll** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 212 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **shakenfist** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 259 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads
- **teneral** (Status): there is no docs/reading-guide.md that the audit can read, so a reader of 75 source files has no stated order to read them in; README.md does not link docs/reading-guide.md; a guide nobody is told about is a guide nobody reads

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
| kerbside | non-compliant | shakenfist/kerbside#909 |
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

Details for non-compliant projects:

- **kerbside** (Status): Missing RELEASE-SETUP.md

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
| actions | non-compliant | shakenfist/actions#343 |
| agent-python | N/A | - |
| andris | non-compliant | shakenfist/andris#244 |
| client-python | N/A | - |
| client-python-k3s | N/A | - |
| client-python-ova | N/A | - |
| clingwrap | N/A | - |
| cloudgood | N/A | - |
| development | non-compliant | shakenfist/development#657 |
| divergulent | N/A | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1211 |
| kerbside | non-compliant | shakenfist/kerbside#910 |
| kerbside-client | compliant | - |
| kerbside-patches | N/A | - |
| library-utilities | N/A | - |
| occystrap | N/A | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | compliant | - |
| sfui | non-compliant | shakenfist/sfui#42 |
| shakenfist | N/A | - |
| sonobouy | N/A | - |
| teneral | non-compliant | shakenfist/teneral#12 |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **actions** (Status): 174 of 207 in-scope files reviewed at HEAD (1 imported from shakenfist/development); 33 need review (threshold 5)
- **andris** (Status): 140 of 180 in-scope files reviewed at HEAD (3 imported from shakenfist/development); 40 need review (threshold 5)
- **development** (Status): 243 of 326 in-scope files reviewed at HEAD; 83 need review (threshold 5)
- **instar** (Status): 114 of 680 in-scope files reviewed at HEAD (5 imported from shakenfist/development); 566 need review (threshold 5)
- **kerbside** (Status): 444 of 455 in-scope files reviewed at HEAD; 11 need review (threshold 5)
- **sfui** (Status): 6 of 51 in-scope files reviewed at HEAD (6 imported from shakenfist/development); 45 need review (threshold 5)
- **teneral** (Status): 11 of 262 in-scope files reviewed at HEAD (11 imported from shakenfist/development); 251 need review (threshold 5)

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
| instar | compliant | - |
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
| instar | compliant | - |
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
| andris | non-compliant | shakenfist/andris#242 |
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

Details for non-compliant projects:

- **andris** (Status): scripts/wayland-spike/Cargo.toml neither inherits workspace lints ([lints] workspace = true) nor defines unwrap_used itself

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
| client-python-k3s | compliant | - |
| client-python-ova | non-compliant | shakenfist/client-python-ova#75 |
| clingwrap | compliant | - |
| cloudgood | non-compliant | shakenfist/cloudgood#44 |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | non-compliant | shakenfist/divergulent-reviews#2 |
| homebrew-tap | non-compliant | shakenfist/homebrew-tap#1 |
| hunkydory | non-compliant | shakenfist/hunkydory#202 |
| images | non-compliant | shakenfist/images#81 |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | compliant | - |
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
- **client-python-ova** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **cloudgood** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **divergulent-reviews** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **homebrew-tap** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
- **hunkydory** (Status): SECURITY.md differs from templates/security-policy/SECURITY.md outside its per-repository section
- **images** (Status): No SECURITY.md: copy templates/security-policy/SECURITY.md, with {{REPO}} replaced by the repository name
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
| divergulent | non-compliant | shakenfist/divergulent#203 |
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

Details for non-compliant projects:

- **divergulent** (Status): 1 of 1 HTTP request handler class(es) do not sanitize header values: divergulent/tests/test_classify_fetch.py:170 (Redirect): does not inherit SafeHeaderMixin, so send_header() passes CR and LF straight through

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
| kerbside | non-compliant | shakenfist/kerbside#911 |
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
- **private-ci** (Status): conductor/static/sfui: 24 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout
- **ryll** (Status): ryll/src/web/assets/sfui: 10 commit(s) behind canonical; re-run tools/vendor.sh from an up to date sfui checkout

## source-size-ratchet

Criterion: [source-size-ratchet.md](/components/development/audits/source-size-ratchet/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | compliant | - |
| agent-python | non-compliant | shakenfist/agent-python#180 |
| andris | non-compliant | shakenfist/andris#245 |
| client-python | non-compliant | shakenfist/client-python#500 |
| client-python-k3s | compliant | - |
| client-python-ova | non-compliant | shakenfist/client-python-ova#82 |
| clingwrap | non-compliant | shakenfist/clingwrap#179 |
| cloudgood | non-compliant | shakenfist/cloudgood#49 |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | compliant | - |
| images | N/A | - |
| instar | compliant | - |
| kerbside | compliant | - |
| kerbside-client | non-compliant | shakenfist/kerbside-client#76 |
| kerbside-patches | non-compliant | shakenfist/kerbside-patches#2165 |
| library-utilities | non-compliant | shakenfist/library-utilities#119 |
| occystrap | compliant | - |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#976 |
| sfui | compliant | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5465 |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | non-compliant | shakenfist/visual-digest-rust#109 |

Details for non-compliant projects:

- **agent-python** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **andris** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **client-python** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **client-python-ova** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **clingwrap** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **cloudgood** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **kerbside-client** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **kerbside-patches** (Status): tools/source-size-ratchet.py is missing; tools/comment-block-baseline is missing, so the comment-block pass counts oversize comment blocks and enforces nothing; .pre-commit-config.yaml does not invoke tools/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **library-utilities** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **ryll** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **shakenfist** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`
- **visual-digest-rust** (Status): tools/source-size-ratchet.py differs from templates/source-size-ratchet/source-size-ratchet.py. Adopt the ratchet from templates/source-size-ratchet/ in shakenfist/development: copy the script byte for byte, merge its hook stanza into .pre-commit-config.yaml, give CI a lane that reaches it, and write tools/comment-block-baseline with `python3 -I tools/source-size-ratchet.py --init comments`

## test-tooling-separation

Criterion: [test-tooling-separation.md](/components/development/audits/test-tooling-separation/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | N/A | - |
| agent-python | compliant | - |
| andris | N/A | - |
| client-python | compliant | - |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#210 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#84 |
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
| occystrap | non-compliant | shakenfist/occystrap#254 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | N/A | - |
| sfui | N/A | - |
| shakenfist | non-compliant | shakenfist/shakenfist#5466 |
| sonobouy | N/A | - |
| teneral | N/A | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | N/A | - |
| visual-digest-rust | N/A | - |

Details for non-compliant projects:

- **client-python-k3s** (Status): 3 test module(s) exercise this repository's own tooling but are not in a tools/ directory beneath tests/: shakenfist_client_k3s/tests/test_build_collection.py, shakenfist_client_k3s/tests/test_check_dist.py, shakenfist_client_k3s/tests/test_ci_health_signals.py
- **client-python-ova** (Status): 1 test module(s) exercise this repository's own tooling but are not in a tools/ directory beneath tests/: shakenfist_client_ova/tests/test_trim_tool.py
- **occystrap** (Status): 1 test module(s) exercise this repository's own tooling but are not in a tools/ directory beneath tests/: deploy/occystrap_ci/tests/test_pull_through.py
- **shakenfist** (Status): 2 test module(s) exercise this repository's own tooling but are not in a tools/ directory beneath tests/: shakenfist/tests/test_review_publish_workflow_seams.py, shakenfist/tests/test_supported_platforms.py

## third-party-action-pinning

Criterion: [third-party-action-pinning.md](/components/development/audits/third-party-action-pinning/)

| Project | Status | Issue |
|---------|--------|--------|
| actions | non-compliant | shakenfist/actions#344 |
| agent-python | non-compliant | shakenfist/agent-python#181 |
| andris | non-compliant | shakenfist/andris#246 |
| client-python | non-compliant | shakenfist/client-python#501 |
| client-python-k3s | non-compliant | shakenfist/client-python-k3s#209 |
| client-python-ova | non-compliant | shakenfist/client-python-ova#83 |
| clingwrap | non-compliant | shakenfist/clingwrap#180 |
| cloudgood | compliant | - |
| development | compliant | - |
| divergulent | compliant | - |
| divergulent-reviews | N/A | - |
| homebrew-tap | N/A | - |
| hunkydory | non-compliant | shakenfist/hunkydory#207 |
| images | N/A | - |
| instar | non-compliant | shakenfist/instar#1213 |
| kerbside | non-compliant | shakenfist/kerbside#912 |
| kerbside-client | compliant | - |
| kerbside-patches | compliant | - |
| library-utilities | non-compliant | shakenfist/library-utilities#120 |
| occystrap | non-compliant | shakenfist/occystrap#253 |
| private-ci | N/A | - |
| reproducables | N/A | - |
| ryll | non-compliant | shakenfist/ryll#977 |
| sfui | compliant | - |
| shakenfist | compliant | - |
| sonobouy | N/A | - |
| teneral | compliant | - |
| uefi-latency-guest | N/A | - |
| uncalibrated-sextant | compliant | - |
| visual-digest-rust | compliant | - |

Details for non-compliant projects:

- **actions** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **agent-python** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **andris** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **client-python** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **client-python-k3s** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **client-python-ova** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **clingwrap** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **hunkydory** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **instar** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **kerbside** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **library-utilities** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **occystrap** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>
- **ryll** (Status): 1 third-party "uses:" reference(s) not pinned to a commit sha. A tag or branch can be moved to other code by whoever owns it. Write each as owner/repo@<40 lowercase hex> # <tag>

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
| instar | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| kerbside | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | - |
| kerbside-client | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| kerbside-patches | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| library-utilities | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| occystrap | compliant | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| private-ci | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| reproducables | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| ryll | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | N/A | - |
| sfui | N/A | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | compliant | - |
| shakenfist | compliant | compliant | compliant | compliant | non-compliant | compliant | compliant | compliant | N/A | N/A | shakenfist/shakenfist#5463 |
| sonobouy | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| teneral | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | compliant | compliant | - |
| uefi-latency-guest | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | - |
| uncalibrated-sextant | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |
| visual-digest-rust | N/A | compliant | compliant | compliant | compliant | compliant | N/A | compliant | N/A | N/A | - |

Details for non-compliant projects:

- **shakenfist** (Permissions): 1 workflow(s) missing top-level permissions: pr-review-publish.yml

## Criteria with no automated check

These criteria are written down and judged by a person, so they have no table above. Each says why in its own page:

- [test-coverage.md](/components/development/audits/test-coverage/)
<!-- consistency-audit:end -->
