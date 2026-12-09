#!/bin/bash

# Run the shared mermaid diagram linter by hand:
#
#   tools/mermaid-lint.sh            # every tracked markdown file
#   tools/mermaid-lint.sh a.md b.md  # just these
#
# Mermaid fails at render time, not at commit time, so a diagram with
# a syntax error commits cleanly, passes every linter in the fleet,
# and then shows an error box on GitHub and nothing at all on the
# mkdocs sites. Nothing else in CI reads a diagram. Run this after
# editing one.
#
# This file is only a wrapper. The checker itself is
# tools/mermaid-lint.sh in shakenfist/actions, which is also what the
# mermaid-lint composite action runs in CI, so a local run and a CI
# run are the same code. It needs docker, which is why it is not a
# pre-commit hook. See
# https://github.com/shakenfist/actions/blob/main/docs/actions.md
#
# It is a wrapper rather than a copy because a copy is a second
# version of the checker: nine repositories carried four versions of
# it, and the audit that measured them could only ask whether the file
# was there. What stays in this repository is the repository's own
# choices -- tools/mermaid-lint-exclude, and the workflow's path
# filter -- which the checker reads from the checkout it is pointed
# at.
#
# This file is copied byte-for-byte from templates/mermaid-lint/ in
# shakenfist/development into every adopted repository, including that
# one. Change the template, not a copy.

set -e

repo_root="$(git rev-parse --show-toplevel)"

candidates=(
    "${SHAKENFIST_ACTIONS:-}"
    "${repo_root}/../actions"
    "${HOME}/src/shakenfist/actions"
)

# Discovery tests for the file, not for the executable bit. A clone
# sitting exactly where expected but with the bit dropped -- a zip
# export, a copy across filesystems, a restrictive umask -- would
# otherwise fall through to "cannot find a clone", sending somebody
# who has already done both of the things that message asks for
# looking in the wrong place entirely.
searched=()
for candidate in "${candidates[@]}"; do
    if [ -z "${candidate}" ]; then
        continue
    fi
    script="${candidate}/tools/mermaid-lint.sh"
    searched+=("${script}")
    if [ -f "${script}" ]; then
        if [ ! -x "${script}" ]; then
            echo "Found ${script} but it is not executable." >&2
            echo "Run: chmod +x ${script}" >&2
            exit 1
        fi
        # Deliberately no cd to the repository root, which is where
        # this diverges from tools/review-tracking.sh beside it. The
        # checker takes its own root from git rev-parse, and resolves
        # a named file against the directory it was invoked from on
        # purpose, so that the per-file form works from anywhere in
        # the tree. A cd here would silently resolve such a path
        # against the root instead -- a different file, or a "no such
        # file" for one that is right there.
        exec "${script}" "$@"
    fi
done

echo 'Cannot find a shakenfist/actions clone providing' >&2
echo 'tools/mermaid-lint.sh. Clone it next to this repository or set' >&2
echo 'SHAKENFIST_ACTIONS to the path of an existing clone.' >&2
echo 'Searched:' >&2
for path in "${searched[@]}"; do
    echo "  ${path}" >&2
done
exit 1
