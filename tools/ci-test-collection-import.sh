#!/bin/bash
# Copyright 2026 Michael Still and contributors
#
# ci-test-collection-import.sh -- build the shakenfist.shakenfist
# collection and run Ansible Galaxy's own importer over the tarball, so a
# collection Galaxy would reject fails here instead of mid-release.
#
# This exists because the v0.8.0 release failed at the last step. The
# collection built, the tag was signed, and ansible-galaxy uploaded the
# tarball -- and then Galaxy's import of it failed with "No role readme
# found.", because none of the five roles had a README.md. ansible-lint
# does not check for one and neither did anything else here, so the first
# thing to run Galaxy's checks was Galaxy, on a tag that had already been
# signed and pushed (issue #4613 had already noted that the publish job
# itself had never run). Nothing was published, but recovering still meant
# a code change to a released tag.
#
# galaxy-importer is the same package the Galaxy service runs, so what it
# accepts is what Galaxy accepts. It loads every module, module_utils and
# role, requires a README.md in each role directory, renders each one as
# markdown, and runs ansible-lint over the collection.
#
# It is pinned, as ansible-core and ansible-lint are in the sanity job, so
# that a new release arrives as its own Renovate pull request rather than
# failing whichever pull request runs next. The pin is picked up by the
# customManager in renovate.json, which names this file. The pin matters
# more than it looks: galaxy-importer caps ansible-lint (0.4.45 requires
# <=26.11.1), so a galaxy-importer release and an ansible-lint release can
# disagree, and a conflict is worth seeing in one pull request.
#
# The venv is this script's own rather than the sanity job's, for two
# reasons. galaxy-importer constrains dependencies the job's venv also
# holds (attrs<24, flake8<7), so installing it there could quietly change
# what the other steps run. And an isolated resolution is the faithful one:
# the point is to reproduce the importer's environment, not ours.
#
# Warnings are reported and do not fail: a missing changelog and the
# collection's known ansible-lint warnings are both expected, and Galaxy
# imports successfully with them. Only an importer error fails the build,
# which is the importer's own default. --fail-on-error, which would also
# fail on an error the importer logged without raising, is deliberately
# not passed: Galaxy rejected v0.8.0 on the raised kind, and being
# stricter here than the service is would fail pull requests over
# collections Galaxy would have accepted.
#
# Run from anywhere, with python3 and git on PATH:
#
#     tools/ci-test-collection-import.sh

set -euo pipefail

GALAXY_IMPORTER_VERSION=0.4.45

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ci-test-collection-import.XXXXXX")"
# shellcheck disable=SC2064  # WORK is expanded now, deliberately.
trap "[ -n \"\${KEEP_WORK:-}\" ] || rm -rf \"${WORK}\"" EXIT

echo "Installing galaxy-importer ${GALAXY_IMPORTER_VERSION}"
python3 -m venv "${WORK}/venv"
"${WORK}/venv/bin/pip3" install --quiet --upgrade pip
# setuptools_scm is for build-collection.py below; galaxy-importer brings
# ansible-core and packaging, which it also needs.
"${WORK}/venv/bin/pip3" install --quiet \
    "galaxy-importer==${GALAXY_IMPORTER_VERSION}" setuptools_scm

# Built the same way the release does it, from the same script, so this
# checks the artifact the release would publish and not a hand-rolled
# approximation of it. It writes to dist-collection/ in the repository,
# which is gitignored and which the release job's own build overwrites.
echo "Building the collection"
cd "${REPO_ROOT}"
"${WORK}/venv/bin/python3" tools/build-collection.py

shopt -s nullglob
tarballs=(dist-collection/*.tar.gz)
shopt -u nullglob
if [ "${#tarballs[@]}" -ne 1 ]; then
    echo "FAIL: expected exactly one collection tarball in dist-collection/," \
         "found ${#tarballs[@]}" >&2
    exit 1
fi

tarball="${REPO_ROOT}/${tarballs[0]}"

echo "Importing ${tarballs[0]} as Galaxy would"
# Run from the working directory, not the repository: the importer writes
# its result to importer_result.json in the process's current directory,
# with no way to redirect it, and nothing here reads it. Built from
# dist-collection/ either way, so the tarball is named absolutely.
#
# Both streams are captured together because the importer logs everything
# -- progress, warnings and the error it exits on -- to stdout, through a
# logging StreamHandler it points there itself; only the ansible-lint and
# ansible-doc subprocesses it runs can reach stderr. Capturing stderr
# alone would report a failure with an empty log. The log is kept whole so
# a failure can be quoted in full rather than just its last line.
if ! ( cd "${WORK}" &&
       "${WORK}/venv/bin/python3" -m galaxy_importer.main "${tarball}" \
           > "${WORK}/import.log" 2>&1 ); then
    echo "FAIL: Galaxy's importer rejected the collection." >&2
    echo "This is what the publish-collection job would hit at release" \
         "time, after the tag has been signed and pushed." >&2
    echo "---- galaxy-importer output ----" >&2
    cat "${WORK}/import.log" >&2
    exit 1
fi

if grep -q '^WARNING:' "${WORK}/import.log"; then
    echo "The importer accepted the collection, with warnings:"
    grep '^WARNING:' "${WORK}/import.log" | cut -c1-200
fi

echo "PASS: Galaxy's importer accepted the collection"
