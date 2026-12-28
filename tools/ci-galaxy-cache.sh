#!/bin/bash

# Fill a directory with what examples/_shared/requirements.yml pins, BUILT
# from each collection's own tagged source, so no third party has to be
# reachable for a pull request to pass. Why a cache alone did not achieve
# that, the two silent traps in resolving and building a pin, and what this
# deliberately does not cover: docs/developer_guide/ci.md, "The Kerbside
# wiring test and Ansible Galaxy".
#
#     tools/ci-galaxy-cache.sh <directory>
#
# Idempotent, and that is the point: a directory already holding a usable set
# is left alone and nothing is fetched, which is what a restored cache looks
# like. Pass it to ci-test-kerbside-wiring.sh in SF_GALAXY_COLLECTIONS_CACHE.
#
# Needs ansible-galaxy and git on PATH; the sanity job gets the first with
# ansible-lint.

set -euo pipefail

# fail, need and REPO_ROOT.
# shellcheck source=tools/ci-test-ansible-lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/ci-test-ansible-lib.sh"

CURRENT_CASE='galaxy cache'

REQUIREMENTS="${REPO_ROOT}/examples/_shared/requirements.yml"
KERBSIDE_REPO="${SF_KERBSIDE_REPO:-https://github.com/shakenfist/kerbside}"

[ $# -eq 1 ] || fail "usage: ${0##*/} <directory>"
CACHE="$1"

need ansible-galaxy 'install ansible-core (the sanity job gets it with ansible-lint)'
need git 'install git'
[ -f "${REQUIREMENTS}" ] || fail "no requirements file at ${REQUIREMENTS}"

CACHED_REQUIREMENTS="${CACHE}/requirements.yml"

# A directory holding a generated requirements.yml AND at least one tarball
# is usable. Either alone is not: a requirements.yml with no tarballs beside
# it installs nothing, and tarballs with no requirements.yml cannot be named.
# A fill interrupted part way leaves the first and not the second, so this is
# a real case rather than a defensive one.
if [ -f "${CACHED_REQUIREMENTS}" ] && compgen -G "${CACHE}/*.tar.gz" > /dev/null; then
    echo "Galaxy cache hit: ${CACHE} already holds a built set, not fetching anything."
    exit 0
fi

echo "Galaxy cache miss: building what ${REQUIREMENTS##*/} pins into ${CACHE}."

# Start from empty on a miss. A partial set is worse than none, because the
# hit test above would accept it next time.
rm -rf "${CACHE}"
mkdir -p "${CACHE}/.logs"
LAST_LOG="${CACHE}/.logs/build.log"

# The newest tag the pin accepts, which is what Galaxy would have resolved to.
# Sorting matters and is the trap here: lexically v0.10.0 sorts BEFORE v0.4.0,
# so a plain sort picks a version the pin forbids and site.yml then refuses the
# install on every host. The range comes from requirements.yml because site.yml
# reads its range from there too, so there is one source of truth.
PIN="$(python3 - "${REQUIREMENTS}" <<'PY'
import sys, yaml
doc = yaml.safe_load(open(sys.argv[1])) or {}
for entry in doc.get('collections') or []:
    if isinstance(entry, dict) and entry.get('name') == 'shakenfist.kerbside':
        print(entry.get('version') or '*')
        break
else:
    sys.exit('requirements.yml does not pin shakenfist.kerbside')
PY
)" || fail 'could not read the shakenfist.kerbside pin from requirements.yml'

TAGS="$(git ls-remote --tags "${KERBSIDE_REPO}" 2>> "${LAST_LOG}" \
        | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+$' | sort -uV)" \
    || fail "could not list tags of ${KERBSIDE_REPO}"
[ -n "${TAGS}" ] || fail "${KERBSIDE_REPO} published no vX.Y.Z tags"

# The tag list goes in argv and not on stdin: `python3 -` reads the SCRIPT
# from stdin, so a heredoc and piped data cannot both be used.
VERSION="$(python3 - "${PIN}" "${TAGS}" <<'PY'
import sys
# Galaxy's range syntax: comma-separated clauses over a semantic version.
spec = sys.argv[1].strip()
def parts(v):
    return tuple(int(n) for n in v.lstrip('v').split('.'))
def ok(v):
    if spec in ('', '*'):
        return True
    for clause in spec.split(','):
        clause = clause.strip()
        for op in ('>=', '<=', '!=', '==', '>', '<'):
            if clause.startswith(op):
                bound = parts(clause[len(op):].strip())
                got = parts(v)
                if op == '>=' and not got >= bound: return False
                if op == '<=' and not got <= bound: return False
                if op == '>' and not got > bound: return False
                if op == '<' and not got < bound: return False
                if op == '==' and not got == bound: return False
                if op == '!=' and not got != bound: return False
                break
        else:
            if parts(clause) != parts(v):
                return False
    return True
usable = [v for v in (line.strip() for line in sys.argv[2].splitlines()) if v and ok(v)]
if not usable:
    sys.exit(f'no published tag satisfies {spec!r}')
print(max(usable, key=parts))
PY
)" || fail "no shakenfist.kerbside tag satisfies the pin ${PIN}"

echo "Pin ${PIN} resolves to kerbside ${VERSION}."

WORK="$(mktemp -d "${TMPDIR:-/tmp}/ci-galaxy-cache.XXXXXX")"
trap 'rm -rf "${WORK}"' EXIT

git clone --depth 1 --branch "${VERSION}" "${KERBSIDE_REPO}" "${WORK}/kerbside" \
    >> "${LAST_LOG}" 2>&1 \
    || fail "could not clone ${KERBSIDE_REPO} at ${VERSION}"

# Kerbside's own release build, not a copy of it. It stamps FOUR values, not
# just galaxy.yml's version -- the committed galaxy.yml deliberately carries
# 0.0.0, and a plain `collection build` therefore produces 0.0.0, which the pin
# refuses. Reimplementing the stamping here would be a second copy of it, free
# to drift from the one that makes the releases.
#
# Two paths because the script moved: it is tools/ansible/build-collection.sh
# from kerbside 3c673fb on, and tools/build-collection.sh at v0.9.0 and before.
# The interface is the same either way, VERSION [OUTPUT_DIR].
BUILD=''
for candidate in tools/ansible/build-collection.sh tools/build-collection.sh; do
    if [ -x "${WORK}/kerbside/${candidate}" ]; then
        BUILD="${WORK}/kerbside/${candidate}"
        break
    fi
done
[ -n "${BUILD}" ] \
    || fail "kerbside ${VERSION} has neither tools/ansible/build-collection.sh nor tools/build-collection.sh; it cannot be built from source at that tag"
"${BUILD}" "${VERSION#v}" "${CACHE}" >> "${LAST_LOG}" 2>&1 \
    || fail "kerbside's build-collection.sh failed for ${VERSION}"

TARBALL="$(find "${CACHE}" -maxdepth 1 -name 'shakenfist-kerbside-*.tar.gz' -printf '%f\n' | head -1)"
[ -n "${TARBALL}" ] || fail "the build left no collection tarball in ${CACHE}"

# What `collection download` used to write, and what an offline install reads:
# the tarball named by a path relative to the directory itself.
cat > "${CACHED_REQUIREMENTS}" <<EOF
collections:
- name: ${TARBALL}
  version: ${VERSION#v}
EOF

echo "Built 1 collection tarball:"
echo "    ${TARBALL}"
