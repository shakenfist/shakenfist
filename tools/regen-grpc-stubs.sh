#!/bin/bash
# Regenerate the committed protobuf and gRPC stubs without tox.
#
# This exists for Renovate's postUpgradeTasks (see renovate.json and
# docs/developer_guide/grpc-stub-regeneration.md). It does what
# "tox -e genprotos" does -- run protos/_make_stubs.sh with the generator
# versions pinned in pyproject.toml -- but builds a small venv of only the
# generator packages instead of installing Shaken Fist and its test extras,
# which needs system libraries (libvirt headers and so on) the Renovate
# runner does not have. Humans should keep using "tox -e genprotos".
#
# Usage: bash tools/regen-grpc-stubs.sh   (from anywhere; it finds the repo)

set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv="$(mktemp -d)"
trap 'rm -rf "${venv}"' EXIT

# The generator packages and their exact pins, read from pyproject.toml so
# this cannot drift from what the runtime and tox use. protobuf and grpcio
# are included because grpcio-tools bundles a protoc but its python imports
# resolve against these.
mapfile -t requirements < <(python3 -I - "${root}/pyproject.toml" <<'PY'
import re
import sys
import tomllib

with open(sys.argv[1], 'rb') as f:
    project = tomllib.load(f)

wanted = {'grpcio', 'grpcio-tools', 'protobuf', 'mypy-protobuf'}
specs = list(project['project']['dependencies'])
for extra in project['project'].get('optional-dependencies', {}).values():
    specs.extend(extra)

found = {}
for spec in specs:
    match = re.fullmatch(r'([A-Za-z0-9._-]+)==(\S+)', spec.split('#')[0].strip())
    if match and match.group(1) in wanted:
        found[match.group(1)] = match.group(2)

missing = wanted - set(found)
if missing:
    sys.exit('pyproject.toml does not pin: %s' % ', '.join(sorted(missing)))
for name, version in sorted(found.items()):
    print('%s==%s' % (name, version))
PY
)

python3 -m venv "${venv}"
"${venv}/bin/pip" install --quiet --disable-pip-version-check "${requirements[@]}"

# _make_stubs.sh calls python3 -m grpc_tools.protoc, and protoc finds the
# mypy-protobuf plugins on PATH.
export PATH="${venv}/bin:${PATH}"

cd "${root}/shakenfist/protos"
bash ../../protos/_make_stubs.sh
