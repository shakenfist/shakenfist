#!/bin/bash

# Fill a directory with the collections examples/_shared/requirements.yml
# pins, as tarballs that install without touching the network, so a Galaxy
# outage cannot fail every pull request. Why, and what it deliberately does
# not cover: docs/developer_guide/ci.md, "The Kerbside wiring test and
# Ansible Galaxy".
#
#     tools/ci-galaxy-cache.sh <directory>
#
# Idempotent, and that is the point: a directory already holding a usable
# set is left alone and Galaxy is not contacted, which is what a restored
# cache looks like. Pass the same directory to
# ci-test-kerbside-wiring.sh in SF_GALAXY_COLLECTIONS_CACHE.
#
# Needs ansible-galaxy on PATH; the sanity job gets it with ansible-lint.

set -euo pipefail

# fail, need and REPO_ROOT.
# shellcheck source=tools/ci-test-ansible-lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/ci-test-ansible-lib.sh"

CURRENT_CASE='galaxy cache'

REQUIREMENTS="${REPO_ROOT}/examples/_shared/requirements.yml"

[ $# -eq 1 ] || fail "usage: ${0##*/} <directory>"
CACHE="$1"

need ansible-galaxy 'install ansible-core (the sanity job gets it with ansible-lint)'
[ -f "${REQUIREMENTS}" ] || fail "no requirements file at ${REQUIREMENTS}"

# What `collection download` writes, and what an offline install reads.
CACHED_REQUIREMENTS="${CACHE}/requirements.yml"

# A directory holding a generated requirements.yml AND at least one tarball
# is usable. Either alone is not: a requirements.yml with no tarballs
# beside it installs nothing, and tarballs with no requirements.yml cannot
# be named. A download interrupted part way leaves the first and not the
# second, so this is a real case rather than a defensive one.
if [ -f "${CACHED_REQUIREMENTS}" ] && compgen -G "${CACHE}/*.tar.gz" > /dev/null; then
    echo "Galaxy cache hit: ${CACHE} already holds a downloaded set, not contacting Galaxy."
    exit 0
fi

echo "Galaxy cache miss: downloading what ${REQUIREMENTS##*/} pins into ${CACHE}."

# Start from empty on a miss. A partial set is worse than none, because the
# hit test above would accept it next time.
rm -rf "${CACHE}"
mkdir -p "${CACHE}"

mkdir -p "${CACHE}/.logs"
LAST_LOG="${CACHE}/.logs/download.log"
ansible-galaxy collection download -r "${REQUIREMENTS}" -p "${CACHE}" \
    < /dev/null > "${LAST_LOG}" 2>&1 \
    || fail 'ansible-galaxy could not download examples/_shared/requirements.yml; Ansible Galaxy is unreachable or a pin names nothing'

[ -f "${CACHED_REQUIREMENTS}" ] \
    || fail "the download left no requirements.yml in ${CACHE}"
compgen -G "${CACHE}/*.tar.gz" > /dev/null \
    || fail "the download left no collection tarball in ${CACHE}"

echo "Downloaded $(find "${CACHE}" -maxdepth 1 -name '*.tar.gz' | wc -l) collection tarball(s):"
find "${CACHE}" -maxdepth 1 -name '*.tar.gz' -printf '    %f\n' | sort
