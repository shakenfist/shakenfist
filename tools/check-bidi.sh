#!/bin/bash
# Scan for Unicode bidi and zero-width control characters.
#
# Trojan Source (CVE-2021-42574) and related attacks embed
# bidi or zero-width codepoints in source files to make
# malicious code read as benign. This script refuses to let
# any of those codepoints land in the tree.
#
# Usage:
#   check-bidi.sh                   Scan the whole tree (git ls-files).
#   check-bidi.sh FILE [FILE ...]   Scan explicitly listed files
#                                   (as wave0-scan.sh does, and as the
#                                   pre-commit hook does in sibling repos).
#
# Exits 0 on clean, 1 if any suspicious codepoints are found, 2 if a
# file could not be scanned.

set -euo pipefail

# Bidi override / isolate controls (CVE-2021-42574):
#   U+202A .. U+202E LRE RLE PDF LRO RLO
#   U+2066 .. U+2069 LRI RLI FSI PDI
# Zero-width and related spoofing chars:
#   U+200B .. U+200F ZWSP ZWNJ ZWJ LRM RLM
#   U+FEFF           BOM / ZWNBSP
#
# We combine both into a single PCRE character class. The files are
# read as bytes; grep -P with LC_ALL=C.UTF-8 interprets the pattern as
# Unicode codepoints in the input.
#
# tools/wave0-scan.sh reads this line, as written, to scan commit
# messages and patches for the same class; keep it a single
# single-quoted assignment, or that scan dies.
#
# Deliberately NOT wired into .pre-commit-config.yaml here, unlike the
# copies in ryll and client-python-k3s. Seven pages under
# docs/developer_guide/api_reference/ carry U+200B zero-width spaces
# pasted out of the Swagger UI's rendering of long paths, so a tree-wide
# hook would fail every commit until those are cleaned up. wave0-scan.sh
# passes this script only a branch's changed files instead. The
# divergence from the sibling repositories is intentional -- see the
# note in MERGE-TEMPLATE.md's Step 2 -- so do not "fix" it by adding the
# hook; clean the codepoints first, then add it.
PATTERN='[\x{202a}-\x{202e}\x{2066}-\x{2069}\x{200b}-\x{200f}\x{feff}]'

if [ $# -eq 0 ]; then
    # A process substitution would hide a git failure from set -e and
    # read as an empty tree, so list into a file and check the status.
    LISTING=$(mktemp)
    trap 'rm -f "$LISTING"' EXIT
    if ! git ls-files -z > "$LISTING"; then
        echo 'check-bidi: git ls-files failed' >&2
        exit 2
    fi
    mapfile -d '' FILES < "$LISTING"
    if [ ${#FILES[@]} -eq 0 ]; then
        echo 'check-bidi: git ls-files listed nothing' >&2
        exit 2
    fi
else
    FILES=("$@")
fi

if [ ${#FILES[@]} -eq 0 ]; then
    echo "check-bidi: no files to scan."
    exit 0
fi

# Scan regular files. A path that is neither a regular file nor a
# directory (a submodule or the like) is reported and counted as
# unscanned rather than dropped, because a path that cannot be opened has
# not been shown to be clean.
EXISTING=()
UNSCANNED=0
for f in "${FILES[@]}"; do
    if [ -f "$f" ]; then
        EXISTING+=("$f")
    elif [ ! -d "$f" ]; then
        echo "check-bidi: could not scan $f (not a regular file)" >&2
        UNSCANNED=1
    fi
done

if [ ${#EXISTING[@]} -eq 0 ]; then
    if [ "$UNSCANNED" -ne 0 ]; then exit 2; fi
    exit 0
fi

FOUND=0
# We run grep once per file so the error output names the file and
# line. grep exits 1 on no match, 0 on match, 2 on error — we treat
# match as a failure, no-match as success, and an error as neither: a
# file grep could not read, or a pattern it could not compile, has not
# been shown to be clean. -a reads binary files as text, so a fixture
# asset whose bytes happen to encode a bidi codepoint is reported: read
# such a hit, it is expected noise rather than an attack.
for f in "${EXISTING[@]}"; do
    rc=0
    LC_ALL=C.UTF-8 grep -nPa "$PATTERN" -- "$f" || rc=$?
    case $rc in
        0)
            echo "check-bidi: suspicious Unicode codepoint in $f" >&2
            FOUND=1
            ;;
        1) ;;
        *)
            echo "check-bidi: could not scan $f (grep exited $rc)" >&2
            UNSCANNED=1
            ;;
    esac
done

if [ $FOUND -ne 0 ]; then
    echo "" >&2
    echo "check-bidi: one or more files contain bidi or zero-width" >&2
    echo "control characters. These are associated with Trojan Source" >&2
    echo "attacks (CVE-2021-42574). Review carefully and remove, or" >&2
    echo "contact a maintainer if the codepoint is intentional." >&2
    exit 1
fi

if [ $UNSCANNED -ne 0 ]; then
    exit 2
fi

exit 0
