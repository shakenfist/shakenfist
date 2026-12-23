# Copyright 2026 Michael Still and contributors
# audit-ok: phase-reference-file -- this suite tests the plan tooling, so its fixtures are made of plan phase
# numbers and must be written that way.

"""Tests for tools/check-plan-status.py.

The plan index publishes two derived quantities -- a whole-plan status, and
how many of that plan's phases are complete -- whose truth lives in each
master plan's own Execution table. Both drift the moment one is edited and
the other is not, and that drift is invisible: a wrong count still renders.
The checker recomputes them. It also enforces the invariant the plan
template now rests on, that a phase plan is reachable, since phase plans are
absent from `order.yml` and so from the site navigation, leaving the
master plan's Execution table as the only path to them. Thirty-eight of the
ninety-two phase plans had no inbound link at all when that check was
written.

It also enforces the other half of that invariant, which the link checks
cannot see: a phase of a cross-repository plan is planned in the repository
whose code it changes, and naming that file rather than linking it leaves a
pointer nothing resolves and nothing checks for reachability -- so when the
other repository retires the plan, the name reads as a file here which was
never here. Eight such lines were in the Kerbside VDI console tokens
plan.

The final test is the regression guard for `docs/plans/` itself. No workflow
runs pre-commit, so the hook alone would not catch a contributor who has not
installed it. The guard only closes that gap because `functional-tests.yml`
gates its unit test job on a `plans` paths-filter output as well as `code`: a
plan-only edit is docs-only, so it does not match the `code` filter, and
without that second output the job -- and this guard -- would skip on exactly
the changes it exists to police.

The coverage that buys is entry to the merge queue, not the merge itself.
This runs in `sanity_checks`, which `can_enqueue` waits on and `can_merge`
does not; that split is the workflow's deliberate design -- cheap checks gate
the pull request, expensive integration jobs gate the merge -- and moving a
lint-and-unit-test job onto the merge gate is a change to make on its own
terms, not as a side effect of adding a checker.

The fixture plan names in this suite are deliberately absent from the tree:
what the checker reports is a name which resolves to no file, so a fixture
which resolved would test nothing. Each line naming one carries
`audit-ok: plan-reference`, which is what the plan-source-references audit
reads. The per-line marker is used rather than the file-wide one because
this file also cites a real plan, in the comment above the vocabulary
fixture, and that pointer should still be checked for rot.
"""

import importlib.util
import os
import shutil
import tempfile

from shakenfist.tests import base


def _load_checker():
    # The checker is a standalone script rather than an importable module,
    # because it is also a pre-commit hook entry point.
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(root, 'tools', 'check-plan-status.py')
    spec = importlib.util.spec_from_file_location('check_plan_status', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.REPO_ROOT = root
    return module, root


checker, REPO_ROOT = _load_checker()


VOCABULARY_BLOCK = """<!-- shared-block: plan-status-vocabulary v1 -->
- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something changes.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan.
<!-- shared-block-end -->
"""

# The same block a version on. Which block it is does not matter to the
# version comparison -- the vocabulary one is reused because the fixture
# template has to carry it anyway, so one write sets both the yardstick and
# the terms the status checks need.
NEWER_VOCABULARY_BLOCK = VOCABULARY_BLOCK.replace(
    'plan-status-vocabulary v1', 'plan-status-vocabulary v2')

MASTER = """# A plan

The last phase runs `PUSH-AUDIT.md` over the accumulated diff.

## Execution

| Phase | Plan | Status |
|-------|------|--------|
| 1. One | [FIXTURE-plan-phase-01-one.md](FIXTURE-plan-phase-01-one.md) | Complete |
| 2. Two | [FIXTURE-plan-phase-02-two.md](FIXTURE-plan-phase-02-two.md) | Not started |
"""

# A plan which shows the convention rather than following it. Both forms
# occur in the tree: PLAN-qemu-futures.md fences its example, and the
# `plan-file-conventions` shared block indents one two spaces inside a
# bullet. Three rows, so it beats the real two-row table if it is parsed.
FENCED_EXAMPLE = """Track phases in a table like this:

```
| Phase | Plan | Status |
|-------|------|--------|
| 1. Schema | FIXTURE-thing-phase-01-schema.md | Landed |
| 2. gRPC | FIXTURE-thing-phase-02-grpc.md | Landed |
| 3. Docs | FIXTURE-thing-phase-03-docs.md | Landed |
```

"""

INDENTED_EXAMPLE = """Track phases in a table like this:

  | Phase | Plan | Status |
  |-------|------|--------|
  | 1. Schema | FIXTURE-thing-phase-01-schema.md | Landed |
  | 2. gRPC | FIXTURE-thing-phase-02-grpc.md | Landed |
  | 3. Docs | FIXTURE-thing-phase-03-docs.md | Landed |

"""

INDEX = """# Plans

| Date | Plan | Intent | Status | Phases |
|------|------|--------|--------|--------|
| 2026-01-01 | [A plan](FIXTURE-plan.md) | Does a thing | In progress | 1 of 2 |
"""


class PlanStatusHelperTestCase(base.ShakenFistTestCase):
    def test_cells_splits_a_row(self):
        self.assertEqual(['a', 'b', 'c'],
                         checker.cells('| a | b | c |'))

    def test_cells_keeps_an_escaped_pipe_in_its_own_cell(self):
        # Splitting on every pipe would shift the status a column left, and
        # the checker would then blame the index for arithmetic that is
        # correct. Ten phase plans already quote LogQL this way.
        self.assertEqual(
            ['1. One', '`grep -E a|b`', 'Complete'],
            checker.cells(r'| 1. One | `grep -E a\|b` | Complete |'))

    def test_vocabulary_is_read_from_the_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'PLAN-TEMPLATE.md')
            with open(path, 'w') as f:
                f.write('preamble\n' + VOCABULARY_BLOCK + 'trailer\n')
            self.assertEqual(
                ['Proposed', 'Not started', 'In progress', 'Blocked',
                 'Complete', 'Abandoned', 'Superseded'],
                checker.vocabulary(path))

    def test_vocabulary_is_empty_without_the_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'PLAN-TEMPLATE.md')
            with open(path, 'w') as f:
                f.write('no block here\n')
            self.assertEqual([], checker.vocabulary(path))

    def test_shared_block_versions_reads_the_markers(self):
        # A marker is read where it is a line of its own outside a fence.
        # A sentence about one is prose, a fenced one is a quotation, and
        # the first copy of a block wins -- a document with two is a
        # duplicate, which this reports nothing about.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'FIXTURE-plan.md')
            with open(path, 'w') as f:
                f.write('see <!-- shared-block: prose-block v9 --> above\n'
                        + VOCABULARY_BLOCK
                        + '```\n'
                        + VOCABULARY_BLOCK.replace('v1', 'v9')
                        + '```\n'
                        + VOCABULARY_BLOCK.replace('v1', 'v9'))
            self.assertEqual({'plan-status-vocabulary': (2, 1)},
                             checker.shared_block_versions(path))

    def test_execution_table_finds_the_status_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'FIXTURE-plan.md')
            with open(path, 'w') as f:
                f.write(MASTER)
            table = checker.execution_table(path)
            self.assertEqual(['Complete', 'Not started'],
                             [value for _, value in table['rows']])

    def test_execution_table_ignores_a_table_without_phases(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'FIXTURE-plan.md')
            with open(path, 'w') as f:
                f.write('| Repo | Status |\n|------|--------|\n'
                        '| a | Complete |\n')
            self.assertIsNone(checker.execution_table(path))

    def test_execution_table_picks_the_longest(self):
        # A cross-repo plan tracks phases in a sibling repository too; the
        # plan's own table is the longer one.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'FIXTURE-plan.md')
            with open(path, 'w') as f:
                f.write('| Phase | Status |\n|-------|--------|\n'
                        '| 1 | Complete |\n\nprose\n\n'
                        + MASTER)
            self.assertEqual(2, len(checker.execution_table(path)['rows']))

    def test_index_rows_are_keyed_by_plan_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'index.md')
            with open(path, 'w') as f:
                f.write(INDEX)
            rows = checker.index_rows(path)
            self.assertEqual({'FIXTURE-plan.md'}, set(rows))
            self.assertEqual(1, len(rows['FIXTURE-plan.md']))
            _, status, phases = rows['FIXTURE-plan.md'][0]
            self.assertEqual('In progress', status)
            self.assertEqual('1 of 2', phases)

    def test_unlinked_plan_names_finds_a_bare_name(self):
        self.assertEqual(
            ['PLAN-elsewhere-phase-01-one.md'],  # audit-ok: plan-reference
            checker.unlinked_plan_names(
                ['1. One', 'PLAN-elsewhere-phase-01-one.md (in elsewhere)',  # audit-ok: plan-reference
                 'Complete']))

    def test_unlinked_plan_names_finds_a_backticked_name(self):
        # Backticks are how two of this repository's cross-repository rows
        # wrote it. A name in a code span is no more followable than one in
        # prose.
        self.assertEqual(
            ['PLAN-elsewhere-phase-01-one.md'],  # audit-ok: plan-reference
            checker.unlinked_plan_names(
                ['1. One', '`PLAN-elsewhere-phase-01-one.md`', 'Complete']))  # audit-ok: plan-reference

    def test_unlinked_plan_names_ignores_a_link(self):
        self.assertEqual([], checker.unlinked_plan_names(
            ['1. One',
             '[PLAN-elsewhere-phase-01-one.md]'  # audit-ok: plan-reference
             '(https://example.com/docs/plans/'
             'PLAN-elsewhere-phase-01-one.md)',  # audit-ok: plan-reference
             'Complete']))

    def test_unlinked_plan_names_ignores_a_bare_url(self):
        # A URL written without link syntax still renders as a link, and
        # the name inside it is part of an address rather than prose.
        self.assertEqual([], checker.unlinked_plan_names(
            ['1. One',
             'see https://example.com/docs/plans/'
             'PLAN-elsewhere-phase-01-one.md',  # audit-ok: plan-reference
             'Complete']))

    def test_unlinked_plan_names_reads_the_rest_of_a_linked_row(self):
        # Removing the link must not hide a second citation beside it.
        self.assertEqual(
            ['PLAN-elsewhere-phase-02-two.md'],  # audit-ok: plan-reference
            checker.unlinked_plan_names(
                ['1. One',
                 '[PLAN-elsewhere-phase-01-one.md](https://example.com/a.md)'  # audit-ok: plan-reference
                 ', following PLAN-elsewhere-phase-02-two.md',  # audit-ok: plan-reference
                 'Complete']))

    def test_index_rows_keeps_every_row_for_a_plan(self):
        # A dict keyed on the filename would drop the stale row, which is
        # the one worth complaining about.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'index.md')
            with open(path, 'w') as f:
                f.write(INDEX + (
                    '| 2026-01-02 | [A plan](FIXTURE-plan.md) | Again | '
                    'Complete | 99 of 99 |\n'))
            self.assertEqual(2, len(checker.index_rows(path)['FIXTURE-plan.md']))


class PlanStatusFixtureTestCase(base.ShakenFistTestCase):
    """The checker's verdicts, over a small tree we can break on purpose."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans = os.path.join(self.tmp, 'docs', 'plans')
        os.makedirs(self.plans)

        self._write('PLAN-TEMPLATE.md', VOCABULARY_BLOCK, root=True)
        self._write('FIXTURE-plan.md', MASTER)
        self._write('FIXTURE-plan-phase-01-one.md', '# One\n')
        self._write('FIXTURE-plan-phase-02-two.md', '# Two\n')
        self._write('index.md', INDEX)
        self._write('order.yml', '- index.md: Plans index\n'
                                 '- FIXTURE-plan.md: A plan\n')

        self.original_root = checker.REPO_ROOT
        checker.REPO_ROOT = self.tmp
        self.addCleanup(setattr, checker, 'REPO_ROOT', self.original_root)

        # The exemption sets name real plans, which this tree does not have,
        # and the checker now reports an exemption whose plan is absent. So
        # they start empty here and each test which wants one substitutes it
        # with _exempt(), which is the same split the rest of this class
        # already uses: the fixture tests the mechanism, and the whole-tree
        # regression test at the end tests the membership.
        self._exempt('HAND_COUNTED', set())
        self._exempt('PROVISIONAL', set())

    def _write(self, name, content, root=False):
        path = os.path.join(self.tmp if root else self.plans, name)
        with open(path, 'w') as f:
            f.write(content)

    def test_a_consistent_tree_passes(self):
        self.assertEqual([], checker.problems())

    def assertProblem(self, fragment):
        """Exactly one problem, and it is the one the test is about.

        Asserting on the exit code alone lets a test pass because some
        *other* rule fired: breaking a status usually moves the arithmetic
        too, so a vocabulary test written that way survives the vocabulary
        check being deleted.
        """
        found = checker.problems()
        matched = [p for p in found if fragment in p]
        self.assertEqual(
            1, len(matched),
            'expected one problem containing %r, got %r' % (fragment, found))

    def test_a_status_outside_the_vocabulary_fails(self):
        # Mutating the *unfinished* phase, so the completed count does not
        # move and only the vocabulary rule can fire.
        self._write('FIXTURE-plan.md',
                    MASTER.replace('| Not started |', '| Done |'))
        self.assertProblem("phase status 'Done' is not one of")

    def test_wrong_arithmetic_fails(self):
        self._write('index.md', INDEX.replace('1 of 2', '2 of 2'))
        self.assertProblem("says '2 of 2', but")

    def test_complete_with_an_unfinished_phase_fails(self):
        self._write('index.md', INDEX.replace('| In progress |', '| Complete |'))
        self.assertProblem('is Complete, but')

    def test_not_started_with_every_phase_resolved_fails(self):
        self._write('FIXTURE-plan.md',
                    MASTER.replace('| Not started |', '| Complete |'))
        self._write('index.md', INDEX.replace('| In progress | 1 of 2 |',
                                              '| Not started | 2 of 2 |'))
        self.assertProblem('every phase in')

    def test_an_open_plan_never_naming_push_audit_fails(self):
        # The plan-push-audit-phase shared block requires every open plan
        # to end with a push audit phase. Two plans have now been written
        # without one -- the drift the fleet-wide consistency audit only
        # reports the morning after it lands, and this catches at commit.
        self._write('FIXTURE-plan.md', MASTER.replace(
            'The last phase runs `PUSH-AUDIT.md` over the accumulated '
            'diff.\n\n', ''))
        self.assertProblem('never names PUSH-AUDIT.md')

    def test_a_terminal_plan_without_a_push_audit_passes(self):
        # The shared block's carve-out: a closed plan is not reopened to
        # acquire a phase auditing a diff nobody is going to write.
        self._write('FIXTURE-plan.md', MASTER.replace(
            'The last phase runs `PUSH-AUDIT.md` over the accumulated '
            'diff.\n\n', '').replace('| Not started |', '| Complete |'))
        self._write('index.md', INDEX.replace('| In progress | 1 of 2 |',
                                              '| Complete | 2 of 2 |'))
        self.assertEqual([], checker.problems())

    def test_an_unregistered_master_plan_fails(self):
        # A plan missing from the index is normally missing from order.yml
        # too, so both rules fire; this asserts the index one specifically.
        self._write('FIXTURE-other.md', '# Other\n')
        self.assertProblem('is not registered in %s'
                           % os.path.join(self.plans, 'index.md'))

    def test_a_master_plan_missing_from_order_fails(self):
        self._write('order.yml', '- index.md: Plans index\n')
        self.assertProblem('order.yml')

    def test_an_unlinked_phase_plan_fails(self):
        # The regression this check exists for: a bare filename in the
        # Execution table is a page with no way in.
        self._write('FIXTURE-plan.md', MASTER.replace(
            '[FIXTURE-plan-phase-02-two.md](FIXTURE-plan-phase-02-two.md)',
            'FIXTURE-plan-phase-02-two.md'))
        self.assertProblem('has no inbound link')

    def test_a_link_to_a_missing_file_fails(self):
        self._write('FIXTURE-plan.md', MASTER.replace(
            '(FIXTURE-plan-phase-02-two.md)', '(FIXTURE-plan-phase-99-gone.md)'))
        self.assertProblem('which does not exist')

    def test_a_missing_vocabulary_block_fails(self):
        self._write('PLAN-TEMPLATE.md', 'nothing here\n', root=True)
        self.assertProblem('carries no plan-status-vocabulary shared block')

    def _exempt(self, attribute, names):
        """Point one of the checker's exemption sets at the fixture plan.

        Substituting the set tests the mechanism rather than the membership.
        Whether the five real names are still the right five is what the
        whole-tree regression test below answers.
        """
        original = getattr(checker, attribute)
        setattr(checker, attribute, names)
        self.addCleanup(setattr, checker, attribute, original)

    def test_a_hand_counted_plan_skips_the_arithmetic(self):
        # A plan which keeps its phases as headings has no table to count,
        # so the index number is maintained by hand and must not be
        # second-guessed.
        self._write('index.md', INDEX.replace('1 of 2', '99 of 99'))
        self.assertProblem('says \'99 of 99\', but')
        self._exempt('HAND_COUNTED', {'FIXTURE-plan.md'})
        self.assertEqual([], checker.problems())

    def test_a_provisional_plan_expects_an_em_dash(self):
        # A placeholder table has rows but not phases, so the index
        # publishes no arithmetic. This also pins the em-dash itself: a
        # hyphen here would otherwise only surface as a whole-tree failure.
        self._exempt('PROVISIONAL', {'FIXTURE-plan.md'})
        self.assertProblem('counts \'\u2014\'')
        self._write('index.md', INDEX.replace('| 1 of 2 |', '| \u2014 |'))
        self.assertEqual([], checker.problems())

    def test_an_ellipsis_row_is_not_counted(self):
        # How a plan writes "and so on" in a table it has not finished
        # decomposing. It is neither a phase nor a status claim, so it
        # changes neither number.
        self._write('FIXTURE-plan.md', MASTER + '| ... | ... | ... |\n')
        self.assertEqual([], checker.problems())

    def test_a_stale_exemption_fails(self):
        # Retirement deletes a plan's files and leaves its index row as a
        # permalink, which registers no local plan. A name left behind in
        # HAND_COUNTED or PROVISIONAL then exempts nothing, silently, and
        # would re-arm against a later plan which reused the name.
        self._exempt('HAND_COUNTED', {'FIXTURE-retired.md'})
        self.assertProblem(
            "HAND_COUNTED exempts 'FIXTURE-retired.md', which is not a "
            'master plan')

    def test_a_stale_provisional_exemption_fails(self):
        # Both sets are checked. PROVISIONAL is the easier one to leave
        # behind: its members are plans whose tables are placeholders, so
        # they are the plans most likely to be abandoned rather than
        # finished, and an abandoned plan retires on the same clock.
        self._exempt('PROVISIONAL', {'FIXTURE-retired.md'})
        self.assertProblem(
            "PROVISIONAL exempts 'FIXTURE-retired.md', which is not a "
            'master plan')

    def test_a_live_exemption_passes(self):
        # The check is staleness, not membership: a name which is a master
        # plan in the tree is exactly what an exemption is for.
        self._exempt('HAND_COUNTED', {'FIXTURE-plan.md'})
        self._write('index.md', INDEX.replace('1 of 2', '99 of 99'))
        self.assertEqual([], checker.problems())

    def test_a_stale_index_row_fails(self):
        self._write('index.md', INDEX + (
            '| 2026-01-02 | [Gone](FIXTURE-gone.md) | Went | Complete | 1 of 1 |\n'))
        self.assertProblem('is listed but is not a master plan')

    def test_a_retired_row_registers_no_plan(self):
        # Retirement deletes a plan's files and pins the row's link to a
        # permalink of their final text. The plan name is still in that URL,
        # as its last path segment, so a parser that takes the basename of
        # any link reads the row as naming a plan which is not here -- and
        # reports the retirement it was asked to do as a defect. There is
        # also nothing left in the tree to recompute the row's arithmetic
        # against, which is why the row is skipped rather than merely
        # exempted from the stale check.
        self._write('index.md', INDEX + (
            '| 2026-01-02 | [Retired](https://github.com/shakenfist/'
            'shakenfist/blob/deadbeef/docs/plans/FIXTURE-retired.md)'
            ' (retired) | Retired | Complete | 3 of 3 |\n'))
        self.assertEqual([], checker.problems())

    def test_a_relative_row_is_still_checked(self):
        # The guard above keys on the link being absolute, so a row that
        # merely *looks* retired -- the marker, a terminal status, numbers
        # nothing can check -- is still read when its link is relative.
        # Without this, "(retired)" in the cell would be enough to switch
        # the checks off.
        self._write('index.md', INDEX + (
            '| 2026-01-02 | [Retired](FIXTURE-retired.md) (retired)'
            ' | Retired | Complete | 3 of 3 |\n'))
        self.assertProblem('is listed but is not a master plan')

    def test_a_fenced_example_table_is_not_a_phase_table(self):
        # Otherwise the example wins on length, its placeholder statuses are
        # validated against the vocabulary, and the plan's arithmetic is
        # computed from rows which describe no work at all.
        self._write('FIXTURE-plan.md', FENCED_EXAMPLE + MASTER)
        self.assertEqual([], checker.problems())

    def test_an_indented_example_table_is_not_a_phase_table(self):
        self._write('FIXTURE-plan.md', INDENTED_EXAMPLE + MASTER)
        self.assertEqual([], checker.problems())

    def test_a_link_inside_a_fence_is_not_an_inbound_link(self):
        # A link displayed as an example is not a way to reach anything.
        self._write('FIXTURE-plan.md', MASTER.replace(
            '| 2. Two | [FIXTURE-plan-phase-02-two.md]'
            '(FIXTURE-plan-phase-02-two.md) | Not started |\n',
            '| 2. Two | FIXTURE-plan-phase-02-two.md | Not started |\n'
            '\n```\n[FIXTURE-plan-phase-02-two.md]'
            '(FIXTURE-plan-phase-02-two.md)\n```\n'))
        self.assertProblem('has no inbound link')

    def test_a_short_execution_row_is_reported(self):
        # A row too narrow to reach the status column used to vanish from
        # the count, which is the drift this checker exists to catch.
        self._write('FIXTURE-plan.md', MASTER + '| 3. Three |\n')
        self.assertProblem('too few to reach the status column')

    def test_a_hard_wrapped_execution_row_is_reported(self):
        # The one drift recomputing cannot see: a wrap ends the table where
        # it happens, so the rows beneath it are absent from the count
        # rather than wrong in it, and `N of M` still agrees with what is
        # left. Here the last row wraps, so the arithmetic is untouched and
        # the wrap is the only thing to report.
        self._write('FIXTURE-plan.md', MASTER.replace(
            '| 2. Two | [FIXTURE-plan-phase-02-two.md]'
            '(FIXTURE-plan-phase-02-two.md) | Not started |',
            '| 2. Two | [FIXTURE-plan-phase-02-two.md]'
            '(FIXTURE-plan-phase-02-two.md) | Not started\n'
            'and a sentence which wrapped |'))
        self.assertProblem('does not end in a pipe')

    def test_a_commented_out_order_entry_fails(self):
        # Commenting an entry out is how a page is kept out of a synced
        # navigation, so it is a different mistake from forgetting one.
        self._write('order.yml', '- index.md: Plans index\n'
                                 '#- FIXTURE-plan.md: A plan\n')
        self.assertProblem('is commented out of')

    def test_a_duplicated_index_row_fails(self):
        # Only one row is ever read, so a second one can say anything at
        # all -- including the stale arithmetic this checker exists to
        # catch. Plausible in a 38-row table ordered by date, where a
        # corrected date invites an insert rather than a move.
        self._write('index.md', (
            '# Plans\n\n'
            '| Date | Plan | Intent | Status | Phases |\n'
            '|------|------|--------|--------|--------|\n'
            '| 2026-01-01 | [A plan](FIXTURE-plan.md) | Does a thing | '
            'In progress | 1 of 2 |\n'
            '| 2026-01-02 | [A plan](FIXTURE-plan.md) | Does a thing | '
            'In progress | 1 of 2 |\n'))
        self.assertProblem('has 2 rows, at lines')

    def test_an_index_row_inside_a_fence_is_not_a_row(self):
        # index.md has no fenced blocks today, but the preamble is prose
        # which could grow an example, and the checker claims everywhere
        # else that examples do not count.
        self._write('index.md', INDEX + (
            '\n```\n'
            '| 2026-01-01 | [Ghost](FIXTURE-ghost.md) | x | Complete | 1 of 1 |\n'
            '```\n'))
        self.assertEqual([], checker.problems())

    def test_a_dangling_order_entry_fails(self):
        self._write('order.yml', '- index.md: Plans index\n'
                                 '- FIXTURE-plan.md: A plan\n'
                                 '- FIXTURE-gone.md: Gone\n')
        self.assertProblem('which is not a file in')

    def test_a_finished_row_naming_a_missing_plan_file_fails(self):
        # The regression this check exists for: the plan file of a phase
        # which landed in another repository, named rather than linked, and
        # then retired there. The name is read wherever in the row it sits,
        # because the real ones are spread across a Phase, Repo and Plan
        # cell.
        self._write('FIXTURE-plan.md', MASTER.replace(
            '| 1. One |', '| 1. One, planned as PLAN-gone-phase-01-one.md |'))  # audit-ok: plan-reference
        self.assertProblem('as text, and there is no such file')

    def test_a_finished_row_may_link_a_plan_in_another_repository(self):
        self._write('FIXTURE-plan.md', MASTER.replace(
            '| 1. One |',
            '| 1. One, planned as [PLAN-gone-phase-01-one.md]'  # audit-ok: plan-reference
            '(https://example.com/x/blob/abc123/docs/plans/'
            'PLAN-gone-phase-01-one.md) |'))  # audit-ok: plan-reference
        self.assertEqual([], checker.problems())

    def test_an_unfinished_row_may_name_a_file_it_will_write(self):
        # Most of the bare names in docs/plans/ are this: an Execution
        # table saying what the file a future phase writes will be called.
        self._write('FIXTURE-plan.md', MASTER.replace(
            '| 2. Two |', '| 2. Two, to be PLAN-later-phase-02-two.md |'))  # audit-ok: plan-reference
        self.assertEqual([], checker.problems())

    def test_the_template_is_not_a_missing_plan_file(self):
        # It is a real file, at the repository root rather than in
        # docs/plans/, and plans cite it when they describe the convention.
        self._write('FIXTURE-plan.md', MASTER.replace(
            '| 1. One |', '| 1. One, per PLAN-TEMPLATE.md |'))
        self.assertEqual([], checker.problems())

    def _bump_template(self):
        """Put the template a version ahead of the fixture plan's copy."""
        self._write('PLAN-TEMPLATE.md', NEWER_VOCABULARY_BLOCK, root=True)

    def test_a_live_plan_behind_the_template_fails(self):
        # The regression this exists for: three blocks were bumped at once
        # and five copies across three live plans were left behind, which
        # the fleet-wide audit reported the morning after (#5221). A
        # planner reading one of them is working from replaced wording.
        self._bump_template()
        self._write('FIXTURE-plan.md', MASTER + VOCABULARY_BLOCK)
        self.assertProblem('shared block is v1, but')
        self.assertProblem('PLAN-TEMPLATE.md carries v2')

    def test_a_live_plan_ahead_of_the_template_passes(self):
        # Which is what a bump looks like on the way in: a plan re-synced
        # from the canonical block lands before or after the template's own
        # re-sync rather than with it, and the template's staleness is the
        # consistency audit's plan-template finding rather than this one
        # reported twice.
        self._write('FIXTURE-plan.md', MASTER + NEWER_VOCABULARY_BLOCK)
        self.assertEqual([], checker.problems())

    def test_a_terminal_plan_behind_the_template_passes(self):
        # The criterion's own carve-out: nobody plans a phase from a
        # finished plan, so binding them would turn every version bump into
        # a sweep across every plan ever closed.
        self._bump_template()
        self._write('FIXTURE-plan.md',
                    MASTER.replace('| Not started |', '| Complete |')
                    + VOCABULARY_BLOCK)
        self._write('index.md', INDEX.replace('| In progress | 1 of 2 |',
                                              '| Complete | 2 of 2 |'))
        self.assertEqual([], checker.problems())

    def test_a_phase_file_is_read_against_its_master_plans_status(self):
        # A phase file has no index row of its own, and it is read by
        # whoever is planning that phase, so it is governed by the master
        # plan's status rather than skipped.
        self._bump_template()
        self._write('FIXTURE-plan-phase-01-one.md', '# One\n'
                    + VOCABULARY_BLOCK)
        self.assertProblem('FIXTURE-plan-phase-01-one.md:2: the '
                           'plan-status-vocabulary shared block is v1')

    def test_a_marker_inside_a_fence_is_not_a_copy(self):
        # A plan quoting an older block to reason about what changed is
        # talking about the block rather than carrying it, and the only fix
        # a version check could offer there is to overwrite the quotation.
        self._bump_template()
        self._write('FIXTURE-plan.md',
                    MASTER + '```\n' + VOCABULARY_BLOCK + '```\n')
        self.assertEqual([], checker.problems())

    def test_a_block_the_template_does_not_carry_is_not_compared(self):
        # The template carries ten of the blocks, not all of them, and a
        # plan naming one this repository has never shipped is a different
        # complaint from a stale one.
        self._write('FIXTURE-plan.md', MASTER
                    + '<!-- shared-block: fixture-only-block v1 -->\n'
                    + 'words\n<!-- shared-block-end -->\n')
        self.assertEqual([], checker.problems())


class PlanStatusRegressionTestCase(base.ShakenFistTestCase):
    def test_the_real_plans_directory_is_consistent(self):
        # The guard for docs/plans/ itself, and the reason this file exists:
        # no workflow runs pre-commit, so the hook alone does not cover a
        # contributor who has not installed it, nor the merge queue.
        original = checker.REPO_ROOT
        checker.REPO_ROOT = REPO_ROOT
        try:
            self.assertEqual([], checker.problems())
        finally:
            checker.REPO_ROOT = original
