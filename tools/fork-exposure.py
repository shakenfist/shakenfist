#!/usr/bin/env python3

"""Inventory what approving a fork's CI run would actually execute.

This repository does not protect its runner pool with per-job fork
guards, and that is a decision rather than an oversight.
`docs/developer_guide/ci.md` states it: `fork-pr-contributor-approval`
is `all_external_contributors` rather than first-time contributors only,
and "that is what makes the static runner pool safe to use for jobs that
execute repository content". The approval click is the security
boundary.

A boundary made of a human reading before clicking needs the reading to
be possible. This script is that reading: for every job a
`pull_request` event can reach, it prints the runner class, whether a
fork guard makes the job skip, and -- from the table below rather than
from a guess -- what the job runs out of the checkout. `MERGE-TEMPLATE.md`
Step 7 is where it is used, and `tools/wave0-scan.sh` runs the base
branch's copy of it against the pull request's workflows so that a fork
cannot edit the table that describes its own job.

The scope is what the approval click starts: `pull_request`,
`pull_request_target` and `workflow_call`. The `issue_comment` bot
lanes (pr-fix-tests, pr-re-review, pr-retest) can also be reached from a
comment on a fork's pull request; shakenfist/actions' pr-bot-trigger
gates them, and they are not measured here. Nor are `workflow_run`
publishers such as pr-review-publish.yml, which post fork-produced content
with write scope from the default branch; their guard is the bundle
validation in shakenfist/actions' publish-pr-review.sh.

Known gap: a reusable workflow called from a pull_request_target job is
scanned for its `with:` inputs only; its own steps are not read as
target jobs.

So this is an inventory, not ryll's `check-fork-guards.py`. Asking
"is every self-hosted job guarded?" here would report a finding against
every job the design deliberately leaves unguarded, and a check that
cries wolf that often is one nobody reads. The summary line is where the
counts are computed. What it still enforces is the part that matters: every self-hosted job a fork can reach has to be
*described* in EXPOSURE below. A pull request that adds a job, or moves
one onto a self-hosted runner, has no entry and is reported -- which is
the case a fork would create.

The failure mode this closes is silence. A new self-hosted job reachable
from a fork turns nothing red: it simply runs, and `can_enqueue`'s jq
counts a skipped dependency as success. This script goes red instead,
as a pre-commit hook on any change to the workflows or to this script.

The same inventory is carried as data in `.github/fork-exposure.json`,
which is what the fleet's consistency audit reads -- it executes nothing,
so a Python table is no use to it, and it asks for the guarded jobs too.
`check_json_inventory()` holds that file against this table rather than
leaving a person to keep two copies in step by hand.

`pull_request_target` gets a rule of its own rather than a blanket
refusal. That trigger is how a repository runs a *trusted* workflow
against a fork without waiting for a human: the definition comes from
the base branch, so a fork cannot edit it, which is exactly what the
fork-safe lane in `MERGE-TEMPLATE.md` Step 7 needs. What makes it
dangerous is narrower than the trigger itself -- it is checking out the
head and running something out of it, with this repository's secrets in
reach and no approval gate in front. So a job under it is a finding iff
it puts the fork's commit in the working tree, and its jobs are
inventoried here like any other, because nothing gates them at all.
It is deliberately not itself the boundary -- a fork can edit this file
in the same pull request that adds the job, which is why wave0-scan.sh
substitutes the base branch's copy.

Two limits on the guard match, both deliberate. It is a substring test
on the whitespace-normalised `if:`, in either operand order, so an `if:`
that ORs the guard with something permissive still reads as guarded.
The loose match is needed (two workflows legitimately write
`github.event_name != 'pull_request' || <guard>`), but it is not
enforcement: a pull request runs the workflow definition from its own
merge ref, so a fork can loosen a guard in its own branch. What
compensates is that the guard expression is itself a control file --
wave0-scan.sh lists `.github/` in CONTROL_PATHS for the by-eye read
before approval -- and the matched `if:` is printed beside each guarded
job so the reader sees what it says. And the expression is read
statically, so a guard built by an expression this cannot evaluate
reads as absent, which is the safe direction.

Run with `python3 -I` so that a module planted beside it in tools/
cannot shadow the standard library or PyYAML from inside the check.

Exit code: 0 the inventory was produced and every exposed job is
described, 1 a job has no entry or a shape this cannot read.
"""

import glob
import json
import os
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover - environment, not logic
    sys.exit(
        'fork-exposure: PyYAML is missing (Debian: python3-yaml).\n'
        'Refusing to pass: a check that cannot read the workflows has '
        'found nothing, which is not the same as there being nothing to '
        'find.'
    )

GUARD = 'github.event.pull_request.head.repo.full_name == github.repository'
# The same comparison with the operands swapped; `==` is symmetric.
GUARD_REVERSED = (
    'github.repository == '
    'github.event.pull_request.head.repo.full_name'
)

# A `github.event_name` comparison against a literal, which is the only
# kind of expression arm_cannot_fire() is willing to decide.
EVENT_NAME_TEST = re.compile(r"github\.event_name\s*(==|!=)\s*'([^']*)'")

# What a name's last character looks like, so a bracket following one
# can be read as a function call's rather than as grouping.
IDENTIFIER_TAIL = re.compile(r'[A-Za-z0-9_.\]]$')

# Expressions and refs that name the fork's own commit rather than the
# base branch, and so turn a pull_request_target job from a reader into
# a runner.
HEAD_TOKENS = (
    'github.event.pull_request.head.',
    'github.event.pull_request.merge_commit_sha',
    'github.event.pull_request.number',
    'github.event.number',
    'github.head_ref',
    'refs/pull/',
    'FETCH_HEAD',
)

# Commands that make a fetched commit the working tree. `git fetch` is
# deliberately absent: fetching the head and reading it with `git diff`,
# `git log` or `gitleaks detect --log-opts` is the data-only shape this
# check exists to permit, and it is the shape the fork-safe lane uses.
# What turns reading into execution is the checkout, so that is what is
# matched.
CHECKOUT_COMMANDS = re.compile(
    r'\bgh\s+pr\s+checkout\b'
    r'|\bgit\s+(?:checkout|switch|merge|rebase|cherry-pick|reset)\b'
    r'|\bgit\s+stash\s+pop\b'
    r'|\bgit\s+worktree\s+add\b'
    r'|\bgit\s+read-tree\b'
    r'|\bgit\s+restore\b'
    r'|\bgit\s+(?:am|apply)\b'
)

# Paths the codeql-analysis.yml entry's reasoning depends on
# wave0-scan.sh continuing to report. See
# check_control_path_coupling().
COUPLED_BUILD_PATHS = ('**/setup.py', '**/requirements*.txt')

# Every runner label the fleet's self-hosted pool answers to. GitHub does
# not require the `self-hosted` label in `runs-on`: a runner is matched by
# any subset of its labels, so `runs-on: [vm, debian-13, s]` reaches a
# self-hosted runner perfectly well and must not read as GitHub-hosted.
# .github/actionlint.yaml carries the same list for actionlint, and
# check_label_drift() below fails when the two disagree rather than
# reading actionlint's copy -- a pull request can edit actionlint.yaml,
# and wave0-scan.sh runs the base branch's copy of this script against
# the pull request's tree, so a label list taken from that tree would let
# a fork exempt its own job by deleting a line.
SELF_HOSTED_LABELS = frozenset({
    'self-hosted',
    'vm',
    'static',
    'persistent',
    'claude-code',
    'debian-13',
    'debian-13-docker',
    'ubuntu-22-04',
    'ubuntu-24-04',
    'xs',
    's',
    's-cloud',
    's-cluster',
    'm',
    # The bound-job labels. A bound lane carries no plain vm, image or
    # size label on purpose, so these are the only labels standing
    # between such a job and reading as GitHub-hosted.
    'bound-debian-13',
    'bound-s',
})

# Levels of exposure, worst first. These are what the entries below
# assert, and the ordering is what the summary sorts by.
RUNS_PR_CODE = 'runs the branch\'s own code'
READS_PR_CODE = 'reads the branch as data, runs none of it'
NO_CHECKOUT = 'checks out nothing'
ELSEWHERE = 'runs code from another repository, not from this branch'
UNREACHABLE = 'not reachable from a pull_request event'

ORDER = [RUNS_PR_CODE, READS_PR_CODE, ELSEWHERE, NO_CHECKOUT, UNREACHABLE]

# The same five levels under the names .github/fork-exposure.json uses.
# That file is this inventory in a form the consistency audit can read
# without executing anything, and the audit's fork-inventory criterion
# asks for an entry per self-hosted job a fork reaches -- including the
# guarded ones, which EXPOSURE below deliberately omits. Two inventories
# of one subject drift unless something holds them together, so
# check_json_inventory() is that something. It holds the levels together
# and not the reason prose, which stays two independent sentences whose
# truth is a reviewer's job. The two sides also decide 'self-hosted' by
# opposite rules (an allowlist here, the complement of the GitHub-hosted
# labels in the audit); check_label_drift() keeps them close.
JSON_INVENTORY = os.path.join('.github', 'fork-exposure.json')
JSON_LEVELS = {
    'RUNS_PR_CODE': RUNS_PR_CODE,
    'READS_PR_CODE': READS_PR_CODE,
    'NO_CHECKOUT': NO_CHECKOUT,
    'ELSEWHERE': ELSEWHERE,
    'UNREACHABLE': UNREACHABLE,
}

# Every self-hosted job a pull_request or pull_request_target event can
# reach without a fork guard, and what it does with the checkout. An
# entry is a statement about the job that a reviewer can check against
# the job, so adding one is a security decision and wants a reviewer who
# reads the job and not only this file. A stale entry is a finding too --
# see check_rot().
EXPOSURE = {
    # The sharpest lane in the repository, and ci.md says so. It builds
    # its hook environment from the pull request head's own
    # .pre-commit-config.yaml -- which is also one of its path triggers
    # -- so the change under test chooses which third-party code gets
    # installed and run, on a long-lived shared host with the fleet
    # proxy and devpi reachable. Path-filtered to AGENTS.md, .claude/**,
    # .pre-commit-config.yaml, tools/ci/pre-commit-requirements.txt and
    # its own workflow, so a branch touching none of those never starts
    # it.
    ('agent-context.yml', 'skillsaw'): RUNS_PR_CODE,
    # Runs tox -e flake8, tox -e mypy, tox -e py3 and five
    # tools/ci-test-*.sh scripts, all out of the checkout. tox.ini
    # chooses the dependency set and the command, .stestr.conf chooses
    # which files are collected, and the test files are themselves
    # arbitrary Python that runs. The broadest execution of branch code
    # on the static pool, and the one a routine pull request starts.
    ('functional-tests.yml', 'sanity_checks'): RUNS_PR_CODE,
    # Runs tools/gitleaks-scan.sh from the checkout. The gitleaks binary
    # is pinned and sha256-checked in the workflow, but the script that
    # drives it is the branch's.
    ('functional-tests.yml', 'credential_scan'): RUNS_PR_CODE,
    # Builds the documentation site with mkdocs, reading the branch's
    # mkdocs.yml and whatever plugins its requirements name.
    ('docs-tests.yml', 'build-docs'): RUNS_PR_CODE,
    # apt-installs a real MariaDB on an ephemeral vm runner and runs the
    # branch's live test modules against it. Narrowly path-filtered on a
    # pull request -- only when the diff touches what the live modules
    # cover -- but that filter is in a file the branch can edit.
    ('functional-tests.yml', 'schema_enum_widening'): RUNS_PR_CODE,
    # Checks out shakenfist, but the formatters it runs come from a
    # shakenfist/actions checkout rather than from the branch. Still
    # path-filtered to its own workflow file, so the only pull request
    # that starts it is one editing that file -- which is a control
    # file, and read by eye for that reason.
    ('code-formatting.yml', 'code-formatters'): READS_PR_CODE,
    # Reads the branch's sources without running them, today. The
    # Autobuild step is live and the job checks out the fork's own head
    # commit, so what it does is done to the fork's tree. The Python
    # extractor's root identifiers are setup.py, requirements.txt and
    # Pipfile -- not pyproject.toml, which this tree has -- so it finds
    # nothing to install. A fork adding one of those files hands it a
    # root to install branch-chosen dependencies from, on a shared static
    # host. That stays inside the approval boundary, which is why those
    # paths are in wave0-scan.sh's BUILD_PATHS (see
    # check_control_path_coupling()).
    ('codeql-analysis.yml', 'analyze'): READS_PR_CODE,
    # A git log read over the checkout.
    ('functional-tests.yml', 'check_bot_commit'): READS_PR_CODE,
    # Checks out, then reads the changed paths with dorny/paths-filter.
    # Nothing from the checkout runs.
    ('functional-tests.yml', 'check_paths'): READS_PR_CODE,
    # The three gates run a jq expression over the needs context.
    ('functional-tests.yml', 'can_see_status'): NO_CHECKOUT,
    ('functional-tests.yml', 'can_enqueue'): NO_CHECKOUT,
    ('functional-tests.yml', 'can_merge'): NO_CHECKOUT,
    # Cross-repository reusable workflow calls. The called workflow
    # runs only that repository's code (issue_link_check may hold a
    # static runner here), so the exemption is recorded rather than
    # resolved: this script cannot read those files. The smoke-cluster
    # lanes are guarded in shakenfist/actions, on the jobs holding the
    # runner, which a pull request to this repository cannot edit.
    #
    # automated_reviewer is the one that is not guarded there, because
    # this caller passes allow_external: a fork's branch is checked out
    # on a claude-code runner and read, never executed, and reaching it
    # needs the external-review-ok label, which a pull request cannot
    # apply to itself. docs/developer_guide/ci.md, "Reviewing a
    # contribution from outside the project".
    ('functional-tests.yml', 'automated_reviewer'): READS_PR_CODE,
    ('functional-tests.yml', 'issue_link_check'): ELSEWHERE,
    ('functional-lanes.yml', 'debian_13_cluster'): UNREACHABLE,
    ('functional-lanes.yml', 'ubuntu_2404_cluster'): UNREACHABLE,
    ('functional-lanes.yml', 'guests'): UNREACHABLE,
    ('functional-lanes.yml', 'debian_13_tier'): UNREACHABLE,
    ('functional-lanes.yml', 'debian_13_single_machine'): UNREACHABLE,
    ('functional-lanes.yml', 'ansible_modules_collection'): UNREACHABLE,
    # Reachable only through a caller that a pull_request event cannot
    # satisfy. functional-lanes.yml is called by functional_lanes, whose
    # if: admits merge_group and workflow_dispatch only; test-drift-fix
    # declares workflow_dispatch and workflow_call and is called from the
    # issue_comment lanes, which shakenfist/actions' pr-bot-trigger gates
    # on its `authorized` and `same-repo` outputs instead. Those gates
    # are the second control in ci.md with no red light behind them, and
    # nothing here checks them.
    ('functional-lanes.yml', 'node_lifecycle_collection'): UNREACHABLE,
    ('test-drift-fix.yml', 'test-and-fix'): UNREACHABLE,
}


def triggers(workflow):
    """The event names a workflow is triggered by.

    PyYAML reads YAML 1.1, where the bare key `on` is the boolean True,
    so the mapping holds it under True rather than under 'on'.
    """
    spec = workflow.get('on', workflow.get(True))
    if isinstance(spec, dict):
        return set(spec)
    if isinstance(spec, str):
        return {spec}
    if isinstance(spec, list):
        return set(spec)
    return set()


def matrix_values(job, key):
    """Every value a matrix key takes, across `include:` and the plain form."""
    matrix = (job.get('strategy') or {}).get('matrix') or {}
    values = []
    plain = matrix.get(key)
    if isinstance(plain, list):
        values.extend(plain)
    elif plain is not None:
        values.append(plain)
    for entry in matrix.get('include') or []:
        if isinstance(entry, dict) and key in entry:
            values.append(entry[key])
    return values


def runner_labels(job):
    """The labels a job's `runs-on` resolves to, or None if it cannot be read.

    None is a failure, not a pass: a `runs-on` this cannot resolve may be
    self-hosted, and guessing in the permissive direction is how a check
    of this kind comes to read nothing.
    """
    spec = job.get('runs-on')
    if spec is None:
        return None
    if isinstance(spec, dict):
        # The group/labels form. A runner group may hold self-hosted
        # runners, and the group's membership is not in this repository,
        # so `group:` with no labels to judge it by is unresolvable
        # rather than GitHub-hosted.
        labels = spec.get('labels') or []
        if isinstance(labels, str):
            labels = [labels]
        if not labels:
            return None
        return list(labels)
    # A work list rather than one pass over `runs-on`, so that a label
    # reached by resolving a matrix reference goes through exactly the
    # same rules as one written literally. A matrix value may itself be a
    # list, and stringifying that list yields "['self-hosted'", "'vm'",
    # ..., none of which match a label, so the job would have read as
    # GitHub-hosted and been exempted in silence.
    pending = list(spec) if isinstance(spec, list) else [spec]
    labels = []
    resolved_keys = set()
    unresolvable = False
    while pending:
        item = pending.pop(0)
        if isinstance(item, list):
            pending.extend(item)
            continue
        if isinstance(item, dict) or item is None:
            # The group/labels form nested inside a matrix value, or an
            # empty list entry. Both are shapes this cannot read as a
            # label, and unresolvable is a failure, not a pass.
            return None
        item = str(item)
        reference = re.fullmatch(
            r'\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}', item.strip())
        if reference:
            key = reference.group(1)
            if key in resolved_keys:
                # A matrix key that resolves back to itself. GitHub does
                # not accept it, and resolving it here would not
                # terminate.
                return None
            resolved_keys.add(key)
            resolved = matrix_values(job, key)
            if not resolved:
                return None
            pending.extend(resolved)
            continue
        if '${{' in item:
            # An expression this cannot evaluate, which is not the matrix
            # reference handled above. A bound lane's per-job binding
            # token is the live example:
            # `bind-${{ github.run_id }}-${{ github.run_attempt }}-x`.
            #
            # GitHub ANDs the labels in `runs-on` -- a runner matches
            # only if it carries all of them -- so an extra label can
            # only narrow the set of runners that match. It can never
            # move a job from a self-hosted runner to a GitHub-hosted
            # one. So an unresolvable label beside a label this script
            # does recognise as self-hosted changes nothing it decides,
            # and bailing on the whole list there would read a
            # self-hosted job as unresolvable.
            #
            # It is only unresolvable when nothing else in the list
            # settles the question, which is what the check below the
            # loop decides. Dropping it here rather than keeping it is
            # deliberate: a label nobody can resolve must not be the
            # thing that makes a job read as self-hosted either.
            unresolvable = True
            continue
        labels.extend(item.split(','))
    labels = [label.strip() for label in labels if label.strip()]
    if unresolvable and not any(label in SELF_HOSTED_LABELS for label in labels):
        # Either nothing resolved, or what resolved is GitHub-hosted as
        # far as this script knows -- and an expression it cannot read
        # may name a self-hosted label. Permissive is the direction this
        # never takes.
        return None
    if not labels:
        # `runs-on: []`, or one that resolves only to empty strings.
        # GitHub matches no runner for it, so the job is broken rather
        # than GitHub-hosted -- and reading it as GitHub-hosted is the
        # permissive direction, which is the one this never takes.
        return None
    return labels


def normalise(expression):
    """Collapse whitespace, so a line break inside an expression still matches."""
    return ' '.join(str(expression).split())


def tokenise(text):
    """Split an `if:` into its operands and the `&&`, `||` and brackets.

    A bracket directly after a name belongs to a function call, as in
    always(), and stays inside the operand; only a bracket that groups
    becomes a token. Getting that wrong desynchronises the parser, which
    then reads a guarded job as exposed.
    """
    tokens = []
    operand = ''
    index = 0

    def flush():
        nonlocal operand
        if operand.strip():
            tokens.append(operand.strip())
        operand = ''

    while index < len(text):
        pair = text[index:index + 2]
        if pair in ('&&', '||'):
            flush()
            tokens.append(pair)
            index += 2
            continue
        char = text[index]
        if char == '(' and not IDENTIFIER_TAIL.search(operand.rstrip()):
            flush()
            tokens.append('(')
            index += 1
            continue
        if char == ')' and operand.count('(') <= operand.count(')'):
            flush()
            tokens.append(')')
            index += 1
            continue
        operand += char
        index += 1

    flush()
    return tokens


def event_name_value(operand, event_name):
    """What a lone `github.event_name` comparison is worth for event_name.

    None when the operand is anything else, including a comparison with
    other text beside it, which this declines to read rather than guess.
    """
    tests = EVENT_NAME_TEST.findall(operand)
    if len(tests) != 1 or EVENT_NAME_TEST.sub('', operand).strip():
        return None
    operator, value = tests[0]
    return value == event_name if operator == '==' else value != event_name


def runs_without_guard(expression, event_name):
    """Whether an `if:` can still be true while the fork guard is false.

    The expression is read as a boolean tree over `&&`, `||` and
    parentheses, then evaluated with the fork guard false, every
    `github.event_name` comparison decided against event_name, and every
    other operand true. That last assignment is the most permissive one,
    so an operand this cannot read can only ever make a job look
    exposed, never guarded.
    """
    tokens = tokenise(expression.replace('${{', ' ').replace('}}', ' '))
    position = 0

    def parse_expression():
        nonlocal position
        value = parse_term()
        while position < len(tokens) and tokens[position] == '||':
            position += 1
            # Both sides are parsed before being combined: `or` would
            # otherwise short-circuit and leave the parser mid-expression.
            value = parse_term() or value
        return value

    def parse_term():
        nonlocal position
        value = parse_factor()
        while position < len(tokens) and tokens[position] == '&&':
            position += 1
            value = parse_factor() and value
        return value

    def parse_factor():
        nonlocal position
        if position < len(tokens) and tokens[position] == '(':
            position += 1
            value = parse_expression()
            if position < len(tokens) and tokens[position] == ')':
                position += 1
            return value
        operand = tokens[position] if position < len(tokens) else ''
        position += 1
        if GUARD in operand or GUARD_REVERSED in operand:
            return False
        decided = event_name_value(operand, event_name)
        return True if decided is None else decided

    if not tokens:
        # No `if:` at all: the job always runs.
        return True
    return parse_expression()


def is_guarded(job, event_name=None):
    """Whether a job's `if:` carries the fork guard, for the event named.

    Carrying the guard somewhere is not enough: `A || <guard>` runs
    whenever A holds, fork or not. Under pull_request_target this
    repository's idiomatic `github.event_name != 'pull_request' ||
    <guard>` is exactly that case, because github.event_name is
    'pull_request_target' there, so that arm is true for a fork and the
    guard never decides. Under pull_request the same expression is a
    real guard, since the arm is then false. The answer depends on the
    event, so a caller passes the most dangerous one its workflow
    declares.
    """
    expression = normalise(job.get('if', ''))
    if GUARD not in expression and GUARD_REVERSED not in expression:
        return False
    return not runs_without_guard(expression, event_name)


def head_content(job):
    """Why a pull_request_target job would put the fork's code in its tree.

    A list of reasons, empty when the job reads the base branch only.
    Read statically, so an expression this cannot evaluate reads as
    absent. That is the permissive direction and the only place this
    script takes it; what compensates is that such a job still needs an
    EXPOSURE entry, which is a human statement about the job rather than
    a parse of it.
    """
    reasons = []

    def tokens(value):
        text = normalise(value)
        return [token for token in HEAD_TOKENS if token in text]

    # A job that calls a reusable workflow has no steps here. Passing it
    # a head ref is the same exposure one step removed, and the callee
    # may well be in another repository where this cannot follow.
    for key, value in (job.get('with') or {}).items():
        for token in tokens(value):
            reasons.append(
                f'passes {token} as its {key} input to the workflow it calls, '
                f'so the callee can check the fork out'
            )

    for index, step in enumerate(job.get('steps') or []):
        if not isinstance(step, dict):
            reasons.append(f'has a step {index} that is not a mapping')
            continue
        where = normalise(step.get('name') or step.get('uses') or f'step {index}')
        if 'actions/checkout' in normalise(step.get('uses') or ''):
            # No ref: at all is the safe default under this trigger:
            # GitHub checks out the base branch.
            # Every with: and env: value is read, not ref: alone:
            # repository: naming the fork puts its content in the tree
            # with no ref at all.
            for section in ('with', 'env'):
                mapping = step.get(section)
                if not isinstance(mapping, dict):
                    continue
                for key, value in mapping.items():
                    if tokens(value):
                        reasons.append(
                            f'checks out with {section}: {key}: {normalise(value)} '
                            f'in "{where}", which is the fork\'s own content '
                            f'rather than the base branch'
                        )
        run = normalise(step.get('run') or '')
        if run and CHECKOUT_COMMANDS.search(run):
            found = tokens(run)
            if found:
                reasons.append(f'checks out {found[0]} in a run step, "{where}"')
            elif 'gh pr checkout' in run:
                reasons.append(f'runs gh pr checkout in "{where}"')
    return reasons


def local_callee(uses):
    """The workflow file a local `uses:` names, or None if it is not local.

    GitHub accepts a called workflow in this repository only as a path
    from the repository root, written `./.github/workflows/x.yml`.
    """
    if not uses.startswith('./'):
        return None
    return os.path.basename(uses.split('@', 1)[0])


def check_label_drift(root):
    """Findings for runner labels actionlint knows and this script does not.

    The two lists are kept separately on purpose -- see
    SELF_HOSTED_LABELS -- so the thing that stops them drifting apart has
    to be a check. A label actionlint has been taught about but this
    script has not is a job this script would read as GitHub-hosted,
    which is the silent direction.
    """
    path = os.path.join(root, '.github', 'actionlint.yaml')
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as handle:
        config = yaml.safe_load(handle)
    if not isinstance(config, dict):
        return ['.github/actionlint.yaml: not a mapping, so its runner labels cannot be read']
    labels = ((config.get('self-hosted-runner') or {}).get('labels')) or []
    unknown = sorted(set(labels) - SELF_HOSTED_LABELS)
    if not unknown:
        return []
    return [
        f'.github/actionlint.yaml names runner label(s) {unknown} that '
        f'SELF_HOSTED_LABELS in tools/fork-exposure.py does not, so a job '
        f'using one would read as GitHub-hosted; add them there too'
    ]


def check_control_path_coupling(root):
    """Fail when wave0-scan.sh stops reporting the paths an entry rests on.

    The codeql-analysis.yml entry argues that a fork can turn autobuild
    from a reader into a runner by adding one packaging file, and that
    the control-file list is what puts that file in front of the
    reviewer before the click. That argument holds only while
    wave0-scan.sh still reports those paths -- and nothing over there
    says anything depends on them, so beside pyproject.toml they read as
    redundant and invite a tidy-up. Asserted rather than described,
    because an audit whose verdict rests on another file's contents
    should go red when that file changes under it. This proves the
    globs are still listed, not that the list is complete: nothing here
    knows what a later extractor will add to its root identifiers.

    The pre-commit hook reads develop's wave0-scan.sh; a Wave 0 run
    reads the branch's copy, so a finding there means the branch edited
    the control-path list, which is itself worth reading.
    """
    source_path = os.path.join(root, 'tools', 'wave0-scan.sh')
    try:
        with open(source_path, encoding='utf-8') as handle:
            source = handle.read()
    except OSError as error:
        return [
            f'tools/wave0-scan.sh could not be read ({error}), and the '
            f'codeql-analysis.yml entry depends on what it reports'
        ]

    match = re.search(r'^BUILD_PATHS=\((.*?)^\)', source, re.M | re.S)
    if match is None:
        return [
            'tools/wave0-scan.sh has no BUILD_PATHS array this check can '
            'read, so it cannot tell whether a branch adding a packaging '
            'root would be reported at all'
        ]

    listed = match.group(1)
    return [
        f'tools/wave0-scan.sh BUILD_PATHS no longer lists {pattern}. The '
        f'codeql-analysis.yml entry here argues that a fork can make CodeQL '
        f'autobuild install branch-chosen dependencies by adding that path, '
        f'and that the control-file list is what puts it in front of the '
        f'reviewer before approval. Restore it, or rewrite the entry.'
        for pattern in COUPLED_BUILD_PATHS if pattern not in listed
    ]


def check_json_inventory(root, described, guarded):
    """Findings for .github/fork-exposure.json disagreeing with this script.

    The JSON file is what the fleet's consistency audit reads, and
    EXPOSURE is what a Wave 0 run reads. Both describe the same jobs,
    and this check is what stops them drifting, so the person who
    forgets one is told at commit time rather than in next week's audit
    issue.

    Its job is the coupling: which jobs a pull request reaches, and
    what EXPOSURE says each of them does. The level has to be read to be
    compared, a malformed entry cannot be compared at all, and a missing
    reason is cheap to catch here, so those shape failures are reported
    too. The key-form and pull_request_target rules stay with the audit.

    `guarded` is included because a guard is the one reason a job is
    absent from EXPOSURE while the audit still asks for an entry, and
    because a guard in a disjunction is matched rather than evaluated
    here. An entry is the sentence that survives the guard being
    loosened.

    Under a Wave 0 run the file is read from the pull request's tree
    while EXPOSURE comes from the base branch's copy of this script, so
    a fork can write whatever it likes here. That costs nothing: this
    check only adds findings, and a job a fork adds still has no
    EXPOSURE entry, which main() already refuses.
    """
    path = os.path.join(root, JSON_INVENTORY)
    try:
        with open(path, encoding='utf-8') as handle:
            entries = json.load(handle)
    except OSError as error:
        return [
            f'{JSON_INVENTORY} could not be read ({error}). It is what the '
            f'consistency audit reads this inventory from, and without it '
            f'the audit reports every job here as undescribed.'
        ]
    except ValueError as error:
        return [f'{JSON_INVENTORY} is not valid JSON ({error})']
    if not isinstance(entries, dict):
        return [f'{JSON_INVENTORY} is not a JSON object of job entries']

    failures = []
    rows = sorted(described, key=lambda row: row[:2]) + sorted(guarded)
    for name, job_id, level in rows:
        key = f'{name}:{job_id}'
        entry = entries.get(key)
        if entry is None:
            failures.append(
                f'{JSON_INVENTORY} has no entry for {key}, which a pull '
                f'request reaches on a self-hosted runner. Describe it there '
                f'as well, or the consistency audit reports it as a job '
                f'nobody has written a sentence about.'
            )
            continue
        if not isinstance(entry, dict):
            failures.append(f'{JSON_INVENTORY} entry {key} is not an object')
            continue
        value = entry.get('exposure')
        stated = JSON_LEVELS.get(value) if isinstance(value, str) else None
        if stated is None:
            failures.append(
                f'{JSON_INVENTORY} entry {key} states exposure '
                f'{value!r}, which is none of '
                f'{", ".join(JSON_LEVELS)}'
            )
            continue
        if level is not None and stated != level:
            failures.append(
                f'{JSON_INVENTORY} entry {key} states {entry["exposure"]} and '
                f'EXPOSURE in tools/fork-exposure.py says it {level}. One of '
                f'the two was changed without the other; read the job and fix '
                f'whichever is wrong.'
            )
        if not isinstance(entry.get('reason'), str) or not entry['reason'].strip():
            failures.append(
                f'{JSON_INVENTORY} entry {key} has no reason; the audit '
                f'requires a sentence saying why the job is at that level.'
            )
    return failures


def check_rot(matched, present):
    """Findings for EXPOSURE entries that no longer name a real job.

    A dead entry describes nothing, so this is hygiene rather than a
    hole -- but a table nobody is forced to prune stops reading like the
    security decision it is, which is the same silence one level out.
    Only enforced when at least one of the workflow files EXPOSURE names
    is in the tree, so that a fixture tree this is pointed at is not
    judged against a table that does not describe it.
    """
    if not {name for name, _ in EXPOSURE} & present:
        return []
    failures = []
    for name, job_id in sorted(EXPOSURE):
        if (name, job_id) in matched:
            continue
        if name not in present:
            failures.append(
                f'EXPOSURE entry ({name}, {job_id}) names a workflow file that '
                f'is not in .github/workflows; remove it from '
                f'tools/fork-exposure.py'
            )
        else:
            failures.append(
                f'EXPOSURE entry ({name}, {job_id}) matches no self-hosted job '
                f'this check examined; the job was renamed, removed, guarded '
                f'or is no longer self-hosted, so remove it from '
                f'tools/fork-exposure.py'
            )
    return failures


def main(root=None):
    if root is None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    paths = sorted(glob.glob(os.path.join(root, '.github', 'workflows', '*.yml')))
    paths += sorted(glob.glob(os.path.join(root, '.github', 'workflows', '*.yaml')))
    if not paths:
        sys.exit('fork-exposure: no workflow files found; refusing to pass')

    # Parsed up front rather than file by file, because a job's local
    # `uses:` is only in scope if the file it names declares
    # workflow_call, and that is read from the callee rather than from
    # the caller.
    parsed = {}
    for path in paths:
        with open(path, encoding='utf-8') as handle:
            parsed[os.path.basename(path)] = yaml.safe_load(handle)

    present = set(parsed)
    callable_locally = {
        callee for callee, workflow in parsed.items()
        if isinstance(workflow, dict) and 'workflow_call' in triggers(workflow)
    }
    failures = check_label_drift(root)
    failures += check_control_path_coupling(root)
    matched = set()
    target_jobs = set()
    guarded = []
    inventory = []

    for name in sorted(parsed):
        workflow = parsed[name]
        if not isinstance(workflow, dict):
            failures.append(f'{name}: not a mapping, so its jobs cannot be read')
            continue

        events = triggers(workflow)
        target = 'pull_request_target' in events
        # Judge every guard in this workflow under the most dangerous
        # trigger it declares. pull_request_target runs with this
        # repository's secrets and no approval gate, so a guard that
        # only holds under pull_request is no guard at all there.
        judged_event = 'pull_request_target' if target else 'pull_request'
        # workflow_call as well as pull_request: a pull_request workflow
        # may call a local reusable workflow, and the called workflow's
        # own jobs are where its runs-on lives. Reading every
        # workflow_call workflow in the tree means a self-hosted job
        # moved into one is still examined, without this script having to
        # work out which callers reach it.
        if not events & {'pull_request', 'pull_request_target', 'workflow_call'}:
            continue

        for job_id, job in (workflow.get('jobs') or {}).items():
            if not isinstance(job, dict):
                failures.append(f'{name}: job {job_id} is not a mapping')
                continue

            if target:
                target_jobs.add((name, job_id))
                # A guarded job under this trigger runs for same-repository
                # pull requests only, so its checkout is trusted content
                # and the scan below would report a shape that is fine.
                if not is_guarded(job, judged_event):
                    for reason in head_content(job):
                        failures.append(
                            f'{name}: job {job_id} is triggered by '
                            f'pull_request_target and {reason}. That trigger '
                            f'runs with this repository\'s secrets and the '
                            f'fork-approval setting does not gate it, so a '
                            f'job under it must read the fork as data and '
                            f'never make it the working tree. Drop the '
                            f'checkout, or move the job to pull_request and '
                            f'let the approval click cover it.'
                        )

            uses = job.get('uses')
            if uses is not None:
                callee = local_callee(str(uses))
                if callee is not None:
                    if callee in callable_locally:
                        # Checked directly: it is in this tree and
                        # workflow_call is in scope above.
                        continue
                    if callee in present:
                        failures.append(
                            f'{name}: job {job_id} calls {uses}, which is in '
                            f'.github/workflows but does not declare '
                            f'workflow_call, so this check does not examine '
                            f'its jobs (GitHub refuses the call too)'
                        )
                        continue
                    failures.append(
                        f'{name}: job {job_id} calls {uses}, which is not in '
                        f'.github/workflows, so this check cannot tell what '
                        f'runners it uses'
                    )
                    continue
                # A cross-repository call. The runner is in the other
                # repository, so the only honest readings are "guarded
                # here" or "described in EXPOSURE".
                if is_guarded(job, judged_event):
                    guarded.append((name, job_id, ['elsewhere'], normalise(job.get('if', ''))))
                    continue
                if (name, job_id) in EXPOSURE:
                    matched.add((name, job_id))
                    inventory.append((EXPOSURE[(name, job_id)], name, job_id, ['elsewhere']))
                    continue
                failures.append(
                    f'{name}: job {job_id} calls the reusable workflow {uses} '
                    f'in another repository on a pull request, and this check '
                    f'cannot read its runs-on. Either carry the fork guard in '
                    f'this job\'s if:, or describe it in EXPOSURE in '
                    f'tools/fork-exposure.py naming where its guard is.'
                )
                continue

            labels = runner_labels(job)
            if labels is None:
                failures.append(
                    f'{name}: job {job_id} has a runs-on this check cannot '
                    f'resolve ({job.get("runs-on")!r}), so it cannot tell '
                    f'whether the job is self-hosted'
                )
                continue
            if not SELF_HOSTED_LABELS.intersection(labels):
                continue
            if is_guarded(job, judged_event):
                guarded.append((name, job_id, labels, normalise(job.get('if', ''))))
                continue
            if (name, job_id) in EXPOSURE:
                matched.add((name, job_id))
                inventory.append((EXPOSURE[(name, job_id)], name, job_id, labels))
                continue
            failures.append(
                f'{name}: job {job_id} runs on {labels} and a pull request can '
                f'reach it, with no fork guard and no entry in EXPOSURE. '
                f'Approving a fork\'s CI would start it, and nothing here says '
                f'what it does with the checkout. Read the job, then either '
                f'add the fork guard to its if: or describe it in EXPOSURE in '
                f'tools/fork-exposure.py.'
            )

    for level, name, job_id, _ in inventory:
        if (name, job_id) in target_jobs and level == RUNS_PR_CODE:
            failures.append(
                f'{name}: job {job_id} is triggered by pull_request_target, '
                f'and EXPOSURE records it as "{level}". Those cannot both be '
                f'true safely -- that trigger has no approval gate in front '
                f'of it -- so either the entry is wrong or the job is. This '
                f'fires even when the step scan found nothing, because the '
                f'entry is a reader\'s judgement and the scan is only a parse.'
            )

    failures += check_rot(matched, present)
    failures += check_json_inventory(
        root,
        [(name, job_id, level) for level, name, job_id, _ in inventory],
        [(name, job_id, None) for name, job_id, _, _ in guarded])

    if not inventory and not failures:
        # Every job gone, or every one guarded, reads exactly like a tree
        # whose exposure has been reviewed. It is not one.
        failures.append(
            'no self-hosted job reachable from a pull request was found at '
            'all, so this check verified nothing'
        )

    print('What approving a fork\'s CI run would start, worst first.')
    print('A fork\'s run waits for approval because '
          'fork-pr-contributor-approval is all_external_contributors;')
    print('that approval, not a per-job guard, is this repository\'s '
          'boundary. See docs/developer_guide/ci.md.')
    print()
    for level in ORDER:
        rows = sorted((n, j, lab) for lv, n, j, lab in inventory if lv == level)
        if not rows:
            continue
        print(f'  {level}:')
        for name, job_id, labels in rows:
            print(f'    {name:28} {job_id:26} {",".join(labels)}')
        print()
    if guarded:
        print('  fork-guarded, so a fork\'s pull request skips these:')
        for name, job_id, labels, expression in sorted(guarded):
            print(f'    {name:28} {job_id:26} {",".join(labels)}')
            print(f'        if: {expression}')
        print()

    if failures:
        print('fork-exposure: findings', file=sys.stderr)
        for failure in failures:
            print(f'  - {failure}', file=sys.stderr)
        return 1

    reachable = [row for row in inventory if row[0] != UNREACHABLE]
    runs_code = sum(1 for lv, _, _, _ in reachable if lv == RUNS_PR_CODE)
    print(f'fork-exposure: {len(reachable)} self-hosted job(s) a pull request '
          f'can reach, {runs_code} of them running the branch\'s own code; '
          f'{len(guarded)} fork-guarded; '
          f'{len(inventory) - len(reachable)} recorded as unreachable; '
          f'every one described.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
