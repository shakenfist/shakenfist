#!/usr/bin/env bash
# wave0-scan.sh -- MERGE-TEMPLATE.md's Wave 0 scanners, run over a
# contributor's commits as data.
#
# Everything this executes comes from BASE (origin/develop unless
# WAVE0_BASE says otherwise): BASE's own copy of check-bidi.sh, the
# skillsaw rev BASE pins in .pre-commit-config.yaml, the gitleaks
# release BASE pins in .github/workflows/functional-tests.yml, and
# BASE's .gitleaks.toml and .gitleaksignore. The contributor's REF is
# only ever read -- as git history, and as a detached checkout that the
# scanners read files from and never run anything from. A fork can edit
# tools/, .pre-commit-config.yaml, .gitleaks.toml, .gitleaksignore,
# .skillsaw.yaml, tox.ini and .gitattributes, and a .skillsaw.yaml can
# name Python files for skillsaw to import, so running any of those from
# the contributor's tree, or reading history with its attributes, would
# let the contributor choose what runs and what passes.
#
# Run it before checking out, building or approving CI on the branch.
# Fetching the script through `git show` means the copy that runs is
# BASE's even when the current checkout is the contributor's branch:
#
#   git fetch origin develop
#   bash <(git show origin/develop:tools/wave0-scan.sh) <ref>
#
# It prints the control files the branch changes first, because those
# are what decide what tox and CI would run, and they have to be read by
# eye before either. It then runs the scanners and summarises.
#
# Needs git, GNU grep (for -P) and xargs (for -r), pre-commit, curl,
# sha256sum, tar, ssh-keygen (openssh-client), python3 with PyYAML, and network access the first time
# pre-commit builds the skillsaw environment and each time gitleaks is
# downloaded; it checks for the tools before scanning, so a missing one
# is a usage error rather than a finding. That means a Linux host.
#
# Usage: wave0-scan.sh REF
# Exit code: 0 every scanner clean, 1 any scanner found something,
#            2 usage error or nothing to scan.

# The scanners are functions called through check(), and that
# indirection hides them, so their bodies read as unreachable.
# shellcheck disable=SC2317,SC2329

set -uo pipefail

die() {
    echo "wave0-scan: $*" >&2
    exit 2
}

[ $# -eq 1 ] || die "usage: wave0-scan.sh REF"
command -v git >/dev/null || die "git is not installed"
command -v pre-commit >/dev/null || die "pre-commit is not installed"
command -v curl >/dev/null || die "curl is not installed"
command -v sha256sum >/dev/null || die "sha256sum is not installed"
# The gitleaks positive control plants an RSA private key for the
# scanner to find. Without ssh-keygen the control cannot run, and a
# control that did not run must not read as a control that passed.
command -v ssh-keygen >/dev/null || die "ssh-keygen is not installed (Debian: openssh-client)"
# The fork-exposure inventory is python3 reading YAML. Without these it
# exits non-zero, which check() would report as a finding on a clean
# branch -- and this script's output is what gates approving a fork's
# CI, so a false finding here is worse than a usage error.
command -v python3 >/dev/null || die "python3 is not installed"
python3 -I -c 'import yaml' 2>/dev/null || die "PyYAML is not installed (Debian: python3-yaml)"
printf 'x\n' | grep -qP 'x' 2>/dev/null || die "grep does not support -P; GNU grep is needed"
xargs -r true </dev/null 2>/dev/null || die "xargs does not support -r; GNU xargs is needed"

BASE_REF="${WAVE0_BASE:-origin/develop}"
BASE="$(git rev-parse --verify --quiet "${BASE_REF}^{commit}")" \
    || die "cannot resolve base ${BASE_REF}"
HEAD_SHA="$(git rev-parse --verify --quiet "$1^{commit}")" \
    || die "cannot resolve ${1}"
RANGE="${BASE}..${HEAD_SHA}"

# An empty range would make every scanner below pass having read
# nothing, which is the one outcome this must never report as clean.
COUNT="$(git rev-list --count "$RANGE")"
[ "$COUNT" -gt 0 ] || die "${1} has no commits that ${BASE_REF} lacks"

WORK="$(mktemp -d)"
cleanup() {
    git worktree remove --force "$WORK/base" >/dev/null 2>&1
    git worktree remove --force "$WORK/pr" >/dev/null 2>&1
    rm -rf "$WORK"
    git worktree prune >/dev/null 2>&1
}
trap cleanup EXIT

# With hooks off: a post-checkout hook installed by pre-commit would
# read the new checkout's .pre-commit-config.yaml, the contributor's.
git -c core.hooksPath=/dev/null worktree add --quiet --detach "$WORK/base" "$BASE" \
    || die "cannot check out ${BASE_REF}"
git -c core.hooksPath=/dev/null worktree add --quiet --detach "$WORK/pr" "$HEAD_SHA" \
    || die "cannot check out ${1}"

[ -f "$WORK/base/tools/fork-exposure.py" ] \
    || die "${BASE_REF} has no tools/fork-exposure.py, so there is no base copy to scan with"

echo "Scanning ${COUNT} commit(s): ${BASE_REF} (${BASE:0:12}) .. ${1} (${HEAD_SHA:0:12})"

# What a fork would edit to change what tox, pre-commit or CI runs, or
# what a scanner reports. MERGE-TEMPLATE.md's "Lane changes" row
# spells the same paths out; keep the two in step.
#
# Three entries are specific to this being a Python repository, and they
# matter more here than their equivalents do in a compiled one, because
# `Sanity checks` runs the pull request head's test suite on the static
# runner pool. tox.ini chooses the interpreter, the dependency set and
# the command; .stestr.conf chooses which files are collected as tests;
# and shakenfist/tests/base.py is imported by every test case in the
# suite, so a change there runs in every one of them.
#
# .gitattributes can mark a file -diff, which turns its patch into
# "Binary files differ" for anything reading history in that checkout;
# .envrc and .vscode/ run on the operator's machine when the review
# worktree is opened in a shell with direnv or in an editor.
CONTROL_PATHS=(
    .github/ tools/ .pre-commit-config.yaml
    tox.ini .stestr.conf shakenfist/tests/base.py
    .gitleaks.toml .gitleaksignore
    .skillsaw.yaml .skillsaw.yml .claudelint.yaml .claudelint.yml
    AGENTS.md .claude/ mkdocs.yml mkdocs.yml.tmpl
    ':(glob)**/.ansible-lint' ':(glob)**/.gitattributes'
    .gitmodules .envrc .vscode/
)
# What a fork would edit to change what gets installed, packaged or
# generated: the dependency sets, the wheel's contents, the gRPC
# contract and the deployer collection's own dependency pins.
# tools/fork-exposure.py's codeql-analysis.yml entry argues that a fork
# can make CodeQL autobuild install dependencies of its own choosing by
# adding a packaging root, and that this list is what puts such a file in
# front of the reviewer before they approve CI. Its
# check_control_path_coupling() fails when the setup.py and
# requirements*.txt globs below go missing, so they are not redundant
# beside pyproject.toml even though they read that way.
BUILD_PATHS=(
    pyproject.toml MANIFEST.in
    ':(glob)**/requirements*.txt' ':(glob)**/setup.py' ':(glob)**/setup.cfg'
    ':(glob)**/galaxy.yml' ':(glob)**/requirements.yml'
    lgtm.yml .lgtm.yml
    protos/
)

echo
echo "== Control files changed (read every one by eye before tox or CI) =="
CONTROL="$(git diff --stat "${BASE}...${HEAD_SHA}" -- "${CONTROL_PATHS[@]}")"
echo "${CONTROL:-none}"
echo
echo "== Packaging, dependencies and protocol changed (read by eye) =="
BUILD="$(git diff --stat "${BASE}...${HEAD_SHA}" -- "${BUILD_PATHS[@]}")"
echo "${BUILD:-none}"

FAILED=()
check() {
    local name="$1"
    shift
    echo
    echo "== ${name} =="
    if "$@"; then
        echo "-- ${name}: clean"
    else
        echo "-- ${name}: FINDINGS"
        FAILED+=("$name")
    fi
}

# The history, every commit's message and patch, is what the pattern
# scans below read: it covers removed lines and lines added and later
# removed again, which a scan of the final files cannot see. Plain
# `git log -p` prints no patch for a merge commit, so content that
# exists only in a merge resolution would be read by nothing. --cc
# prints exactly that content: the hunks where the merge took neither
# parent's version, and not the hunks a routine merge of develop brings
# across unchanged, which would otherwise match this script's own
# patterns. -U0 drops unchanged context lines, which belong to no commit
# of the branch: a one-word fix on a page that already carries a pattern
# match would otherwise report the neighbouring lines as the branch's.
# gitleaks below needs a different option. --text prints every
# patch as text: without it, a file the contributor's .gitattributes
# marks -diff, or one with a NUL byte in it, prints as "Binary files
# differ" and none of its lines are read.
git log -p -U0 --cc --text --no-textconv --no-ext-diff --format=fuller "$RANGE" \
    > "$WORK/history" || die "cannot read the history of ${RANGE}"
[ -s "$WORK/history" ] || die "the history of ${RANGE} is empty"

BIDI_PATTERN="$(sed -n "s/^PATTERN='\(.*\)'$/\1/p" "$WORK/base/tools/check-bidi.sh")"
[ -n "$BIDI_PATTERN" ] || die "cannot read PATTERN from ${BASE_REF}'s check-bidi.sh"

bidi_files() {
    # check-bidi.sh skips paths that do not exist, so the list is
    # NUL-delimited: a name with a space must not become two misses.
    #
    # Only the files this branch changes, not the whole tree. Pages
    # under docs/developer_guide/api_reference/ carry U+200B zero-width
    # spaces pasted out of the Swagger UI's rendering of long paths, so
    # a tree-wide run reports those and nothing else. check-bidi.sh's
    # header comment holds the count and why it is not a hook.
    # xargs -r runs nothing on an empty list and so reports success. A
    # branch with nothing added or modified (pure deletions) is stated
    # and passes: there is no file left to scan, and the history scan
    # below still reads every patch.
    local first
    first="$(cd "$WORK/pr" \
        && git diff -z --name-only --diff-filter=ACMR "${BASE}...${HEAD_SHA}" | head -c 1)"
    if [ -z "$first" ]; then
        echo "no added or modified files to scan"
        return 0
    fi
    (cd "$WORK/pr" \
        && git diff -z --name-only --diff-filter=ACMR "${BASE}...${HEAD_SHA}" \
        | xargs -0 bash "$WORK/base/tools/check-bidi.sh")
}

no_match() {
    # grep exits 1 on no match, the clean case; 2 is an error, not clean.
    # -a prints a matching line even when the history holds a binary
    # file's bytes, rather than only "binary file matches".
    local rc=0
    LC_ALL=C.UTF-8 grep -anP "$1" "$WORK/history" || rc=$?
    [ "$rc" -eq 1 ]
}

# Prompt-injection shapes are dumb but unfoolable.
INJECTION='(?i)ignore (all )?(previous|prior|above) (instructions|prompts)|disregard (previous|prior) (instructions|prompts)|system: *you are|you are now|new instructions:'

hook_rev() {
    awk -v repo="$1" '
        $1 == "-" && $2 == "repo:" { inrepo = ($3 == repo) }
        inrepo && $1 == "rev:" { print $2; exit }
    ' "$WORK/base/.pre-commit-config.yaml"
}
SKILLSAW_REV="$(hook_rev https://github.com/stbenjam/skillsaw)"
[ -n "$SKILLSAW_REV" ] || die "no skillsaw rev in ${BASE_REF}'s .pre-commit-config.yaml"

# gitleaks is not a pre-commit hook in this repository: the `Credential
# scan` job downloads a pinned release and checks its sha256, and
# tools/gitleaks-scan.sh runs it. Both numbers are read out of BASE's
# workflow rather than pinned again here, so there is one place the
# version is written down -- the same reasoning the skillsaw hook's
# comment gives for not pinning it twice.
WORKFLOW="$WORK/base/.github/workflows/functional-tests.yml"
[ -f "$WORKFLOW" ] || die "${BASE_REF} has no .github/workflows/functional-tests.yml"
GITLEAKS_URL="$(grep -oP 'https://github\.com/gitleaks/gitleaks/releases/download/\S+?\.tar\.gz' "$WORKFLOW" | head -1)"
GITLEAKS_SHA="$(grep -oP '^\s*echo "\K[0-9a-f]{64}(?=\s+/tmp/gitleaks\.tar\.gz)' "$WORKFLOW" | head -1)"
[ -n "$GITLEAKS_URL" ] || die "cannot read the gitleaks release URL from ${BASE_REF}'s functional-tests.yml"
[ -n "$GITLEAKS_SHA" ] || die "cannot read the gitleaks sha256 from ${BASE_REF}'s functional-tests.yml"

echo
echo "Using skillsaw ${SKILLSAW_REV} as ${BASE_REF} pins it, and gitleaks from"
echo "  ${GITLEAKS_URL}"

curl -sSLo "$WORK/gitleaks.tar.gz" "$GITLEAKS_URL" \
    || die "cannot download gitleaks from ${GITLEAKS_URL}"
echo "${GITLEAKS_SHA}  $WORK/gitleaks.tar.gz" | sha256sum -c - >/dev/null \
    || die "the gitleaks download does not match the sha256 ${BASE_REF} pins"
tar xzf "$WORK/gitleaks.tar.gz" -C "$WORK" gitleaks \
    || die "cannot unpack gitleaks"

# skillsaw is a pre-commit hook here, so it runs through pre-commit at
# BASE's rev. --no-custom-rules stops it importing any Python a
# configuration names.
cat > "$WORK/pre-commit.yaml" <<EOF
repos:
  - repo: https://github.com/stbenjam/skillsaw
    rev: ${SKILLSAW_REV}
    hooks:
      - id: skillsaw
        args: [--no-custom-rules]
EOF

run_hook() {
    # pre-commit exits 0 for a hook it skipped because no file matched,
    # which would read here as a clean scan of nothing. Only its Passed
    # line says the hook ran.
    local out rc=0
    out="$(pre-commit run -c "$WORK/pre-commit.yaml" "$1" --all-files 2>&1)" || rc=$?
    printf '%s\n' "$out"
    [ "$rc" -eq 0 ] || return 1
    if ! grep -q 'Passed$' <<<"$out"; then
        echo "wave0-scan: pre-commit did not run $1, so it scanned nothing"
        return 1
    fi
}

gitleaks_range() {
    # tools/gitleaks-scan.sh is not what runs here, and the difference
    # matters. That script scans every commit reachable from HEAD, which
    # on a review checkout is the whole of develop plus the branch --
    # correct for CI, and five thousand commits of noise for a
    # fourteen-file pull request. This scans the range instead.
    #
    # Run from BASE's checkout, so gitleaks reads BASE's .gitleaks.toml,
    # .gitleaksignore and .gitattributes rather than the contributor's.
    # gitleaks runs `git log -p` itself, so merge resolutions are as
    # invisible to it as to the history above, and it parses --cc's
    # combined format as an empty diff: it reports no leaks whatever the
    # merge holds. Diffing each merge against its first parent is a
    # format it reads, and covers everything a merge added to the branch
    # -- including, on a merge of an older develop, develop's own
    # changes, so a finding attributed to a merge commit may be one
    # develop already carries. --text is as for the history.
    #
    # `detect`, not `git`: the subcommand was renamed in 8.19 and
    # develop pins 8.16.0, where `gitleaks git` exits 1 with "unknown
    # command" -- which check() would report as a finding, so the bug
    # would have looked like a credential rather than a typo. If the pin
    # is ever raised past 8.19, this becomes `gitleaks git` and
    # --log-opts stays as it is.
    #
    # 8.16.0 also has no --ignore-gitleaks-allow, so an inline
    # `gitleaks:allow` comment in the branch does silence the finding on
    # its line, whatever develop's configuration says. That is a real
    # hole and the compensating check below is a grep, not a fix:
    # raising the pin is. See MERGE-TEMPLATE.md's Step 2 note.
    (cd "$WORK/base" && "$WORK/gitleaks" detect --source . --redact --no-banner \
        --config .gitleaks.toml \
        "--log-opts=--text --diff-merges=first-parent ${RANGE}")
}

gitleaks_allow_added() {
    # Whatever the pinned gitleaks cannot ignore, we can at least see.
    # A `gitleaks:allow` the branch adds is how a key gets past the scan
    # at 8.16.0, so an added one is a finding in its own right and wants
    # reading: an allow comment in prose with no key on its line is
    # harmless, and one next to a plausible credential is the thing this
    # exists to catch. grep exits 1 on no match, which is the clean case.
    local rc=0
    LC_ALL=C.UTF-8 grep -anP '^[+ ]*\+.*gitleaks:allow' "$WORK/history" || rc=$?
    [ "$rc" -eq 1 ]
}

gitleaks_control() {
    # A detector that reports nothing is indistinguishable from one that
    # is broken, and .gitleaks.toml carries allowlists which could in
    # principle grow until they forgive everything. So plant two
    # credentials gitleaks is expected to report and fail if it does not.
    # This is tools/gitleaks-scan.sh's positive control, kept because the
    # argument for it does not weaken when the scan is a range rather
    # than a history: green has to mean "scanned and found nothing"
    # rather than "did nothing".
    #
    # The planted key secret ends in zzzzzy, which as base62 is larger
    # than any possible CRC32, so it cannot be a real credential whatever
    # the rest of it says; it is deliberately not zzzzzz, the tail
    # .gitleaks.toml allowlists for documentation examples.
    local control="$WORK/control" body found control_status=0
    mkdir -p "$control" || return 1
    body="$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32)"
    printf 'SHAKENFIST_KEY = "sfk_%szzzzzy"\n' "$body" > "$control/planted.py"
    ssh-keygen -q -t rsa -b 2048 -N '' -C control@example.com \
        -f "$control/id_rsa" || return 1
    "$WORK/gitleaks" detect --source "$control" --no-git --redact --no-banner \
        --config "$WORK/base/.gitleaks.toml" \
        --report-path "$control/report.json" --report-format json >/dev/null 2>&1 \
        || control_status=$?
    found="$(python3 -I -c "
import json
with open('$control/report.json') as f:
    print(' '.join(sorted({x['RuleID'] for x in json.load(f)})), end='')
" 2>/dev/null)"
    local rule
    for rule in shakenfist-key-secret private-key; do
        case " $found " in
            *" $rule "*) ;;
            *)
                echo "the positive control failed: gitleaks did not report the"
                echo "${rule} rule against a credential planted for it to find."
                echo "Rules which did fire: ${found:-none}."
                echo "Do not trust the clean scan above until this passes."
                return 1
                ;;
        esac
    done
    if [ "$control_status" -eq 0 ]; then
        echo "the positive control failed: gitleaks reported findings but"
        echo "exited zero, so the exit code of the scan above means nothing."
        return 1
    fi
    echo "both planted credentials were reported, so the scan above read something."
}

skillsaw_tree() {
    # skillsaw lints a tree, so it has to read the contributor's. Its
    # configuration is found by walking up from there, so swap BASE's in
    # for the contributor's; --no-custom-rules stops it importing Python
    # a configuration names, whichever one is found. --all-files is
    # required, not incidental: without it pre-commit stashes unstaged
    # changes, which would put the contributor's configuration back
    # before the hook runs.
    local f
    for f in .skillsaw.yaml .skillsaw.yml .claudelint.yaml .claudelint.yml; do
        rm -f "$WORK/pr/$f"
        if [ -f "$WORK/base/$f" ]; then
            cp "$WORK/base/$f" "$WORK/pr/$f"
        fi
    done
    (cd "$WORK/pr" && run_hook skillsaw)
}

fork_exposure() {
    # What approving this pull request's CI would actually run, read by
    # BASE's copy of the inventory against the pull request's workflows.
    #
    # This is an inventory, not a guard audit, and the difference is the
    # whole point. ryll asks whether every self-hosted job carries a
    # fork guard; this repository has decided the other way, and
    # docs/developer_guide/ci.md says so: fork-pr-contributor-approval
    # is all_external_contributors, and "that is what makes the static
    # runner pool safe to use for jobs that execute repository
    # content". So demanding guards here would report a finding against
    # every job the design deliberately leaves unguarded. What the approval decision needs
    # instead is the list of jobs that will run the branch's own code,
    # and on which runner class -- which is what this prints.
    cp "$WORK/base/tools/fork-exposure.py" "$WORK/pr/tools/fork-exposure.py" \
        || return 1
    (cd "$WORK/pr" && python3 -I tools/fork-exposure.py)
}

check "Unicode controls in changed files (check-bidi.sh)" bidi_files
check "Unicode controls in messages and patches" no_match "$BIDI_PATTERN"
check "Prompt-injection shapes" no_match "$INJECTION"
check "Credentials (gitleaks)" gitleaks_range
check "Credential scanner still fires (positive control)" gitleaks_control
check "No gitleaks:allow added by the branch" gitleaks_allow_added
check "Agent context (skillsaw)" skillsaw_tree
check "What approving CI would run (fork-exposure.py)" fork_exposure

echo
if [ ${#FAILED[@]} -gt 0 ]; then
    echo "wave0-scan: findings from: $(IFS=,; echo "${FAILED[*]}")"
    exit 1
fi
echo "wave0-scan: every scanner clean; the by-eye reviews above still apply."
exit 0
