# Copyright 2026 Michael Still and contributors

"""Tests for tools/fork-exposure.py.

The script inventories what approving a fork's CI run would execute, and
fails when a self-hosted job a pull request can reach has no entry in its
EXPOSURE table. It reads YAML and decides by exit code, so these tests build
fixture workflow trees and assert the exit status as well as the text. The
failure directions matter most: a runs-on that cannot be resolved, or a
pull_request_target job that checks out the fork, must fail rather than
read as safe.
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import textwrap
from unittest import mock

from shakenfist.tests import base


def _load_checker():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(root, 'tools', 'fork-exposure.py')
    spec = importlib.util.spec_from_file_location('fork_exposure', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = _load_checker()

GUARD = 'github.event.pull_request.head.repo.full_name == github.repository'

# The globs check_control_path_coupling() requires wave0-scan.sh to list.
WAVE0 = 'BUILD_PATHS=(\n    "**/setup.py" "**/requirements*.txt"\n)\n'


class ForkExposureTestCase(base.ShakenFistTestCase):
    def _tree(self, workflows, wave0=WAVE0):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        wf_dir = os.path.join(tmp.name, '.github', 'workflows')
        os.makedirs(wf_dir)
        for name, content in workflows.items():
            with open(os.path.join(wf_dir, name), 'w') as f:
                f.write(textwrap.dedent(content))
        if wave0 is not None:
            os.makedirs(os.path.join(tmp.name, 'tools'))
            with open(os.path.join(tmp.name, 'tools', 'wave0-scan.sh'), 'w') as f:
                f.write(wave0)
        return tmp.name

    def _inventory(self, root, exposure):
        """Derive .github/fork-exposure.json from the fixture's EXPOSURE mapping.

        The real file is written by hand and held against EXPOSURE by
        check_json_inventory(). A fixture's copy is derived from the same
        mapping the fixture mocks EXPOSURE with, so a test about
        something else is not also a test of that file being complete.
        Jobs the mapping does not name are guarded or unreachable ones,
        whose level the coupling check does not compare, so any level
        will do for them.
        """
        names = {value: name for name, value in checker.JSON_LEVELS.items()}
        wf_dir = os.path.join(root, '.github', 'workflows')
        entries = {}
        for name in sorted(os.listdir(wf_dir)):
            with open(os.path.join(wf_dir, name)) as f:
                workflow = checker.yaml.safe_load(f)
            if not isinstance(workflow, dict):
                continue
            for job_id in (workflow.get('jobs') or {}):
                level = exposure.get((name, job_id))
                entries[f'{name}:{job_id}'] = {
                    'exposure': names.get(level, 'READS_PR_CODE'),
                    'reason': 'A fixture job.',
                }
        return entries

    def _write_inventory(self, root, entries):
        with open(os.path.join(root, checker.JSON_INVENTORY), 'w') as f:
            json.dump(entries, f)

    def _run(self, root, exposure=None, inventory=None):
        exposure = exposure or {}
        if inventory is None:
            inventory = self._inventory(root, exposure)
        if inventory is not False:
            self._write_inventory(root, inventory)
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.dict(checker.EXPOSURE, exposure, clear=True):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = checker.main(root)
        return rc, out.getvalue(), err.getvalue()

    def test_described_unguarded_job_passes(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted, vm]
                steps: []
        """})
        rc, out, _ = self._run(root, {('a.yml', 'build'): checker.RUNS_PR_CODE})
        self.assertEqual(0, rc)
        self.assertIn('1 self-hosted job(s)', out)
        self.assertIn('1 of them running the branch', out)

    def test_undescribed_self_hosted_job_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted, vm]
                steps: []
        """})
        rc, _, err = self._run(root)
        self.assertEqual(1, rc)
        self.assertIn('no fork guard and no entry in EXPOSURE', err)

    def test_guarded_job_needs_no_entry_and_prints_its_if(self):
        root = self._tree({
            'a.yml': f"""
                on: pull_request
                jobs:
                  guarded:
                    if: github.event_name != 'pull_request' || {GUARD}
                    runs-on: [self-hosted, vm]
                  described:
                    runs-on: [self-hosted, vm]
            """})
        rc, out, _ = self._run(root, {('a.yml', 'described'): checker.NO_CHECKOUT})
        self.assertEqual(0, rc)
        self.assertIn('1 fork-guarded', out)
        self.assertIn(f'if: github.event_name != \'pull_request\' || {GUARD}', out)

    def test_github_hosted_job_is_ignored_and_all_guarded_is_not_a_pass(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              lint:
                runs-on: ubuntu-latest
        """})
        rc, _, err = self._run(root)
        # Nothing self-hosted was found at all, which verifies nothing.
        self.assertEqual(1, rc)
        self.assertIn('verified nothing', err)

    def test_runs_on_via_matrix_include_is_resolved(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                strategy:
                  matrix:
                    include:
                      - runner: [self-hosted, static]
                runs-on: ${{ matrix.runner }}
        """})
        rc, _, err = self._run(root)
        self.assertEqual(1, rc)
        self.assertIn('no fork guard and no entry', err)

    def test_matrix_reference_to_missing_key_is_unresolvable(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                strategy:
                  matrix:
                    os: [a]
                runs-on: ${{ matrix.runner }}
        """})
        rc, _, err = self._run(root)
        self.assertEqual(1, rc)
        self.assertIn('cannot resolve', err)

    def test_unresolvable_expression_alone_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: ${{ inputs.runner }}
        """})
        rc, _, err = self._run(root)
        self.assertEqual(1, rc)
        self.assertIn('cannot resolve', err)

    def test_unresolvable_expression_beside_self_hosted_label_is_self_hosted(self):
        job = {'runs-on': ['self-hosted', 'bind-${{ github.run_id }}']}
        self.assertEqual(['self-hosted'], checker.runner_labels(job))

    def test_unresolvable_expression_beside_github_hosted_label_is_none(self):
        # The expression may name a self-hosted label, so this must not
        # read as GitHub-hosted.
        job = {'runs-on': ['ubuntu-latest', '${{ inputs.runner }}']}
        self.assertIsNone(checker.runner_labels(job))

    def test_runner_labels_unreadable_shapes_are_none(self):
        for spec in ([], {'group': 'g'}, [None], '${{ matrix.x }}'):
            self.assertIsNone(
                checker.runner_labels({'runs-on': spec}), repr(spec))

    def test_self_referential_matrix_does_not_loop(self):
        job = {'runs-on': '${{ matrix.a }}',
               'strategy': {'matrix': {'a': ['${{ matrix.a }}']}}}
        self.assertIsNone(checker.runner_labels(job))

    def test_label_without_self_hosted_still_counts(self):
        # GitHub matches a runner on any subset of its labels.
        self.assertTrue(
            checker.SELF_HOSTED_LABELS.intersection(
                checker.runner_labels({'runs-on': ['vm', 'debian-13', 's']})))

    def test_target_job_checking_out_head_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request_target
            jobs:
              scan:
                runs-on: [self-hosted, vm]
                steps:
                  - uses: actions/checkout@v4
                    with:
                      ref: ${{ github.event.pull_request.head.sha }}
        """})
        rc, _, err = self._run(root, {('a.yml', 'scan'): checker.READS_PR_CODE})
        self.assertEqual(1, rc)
        self.assertIn('pull_request_target', err)
        self.assertIn('fork\'s', err)

    def test_target_job_with_or_form_guard_and_head_checkout_fails(self):
        # The guard is real under pull_request and useless here: on a
        # pull_request_target event github.event_name is
        # 'pull_request_target', so the first arm is true for a fork and
        # the job runs. Reading it as guarded skipped the step scan, the
        # RUNS_PR_CODE cross-check and the EXPOSURE requirement at once,
        # on the one trigger with no approval gate in front of it.
        root = self._tree({'a.yml': f"""
            on: pull_request_target
            jobs:
              scan:
                if: github.event_name != 'pull_request' || {GUARD}
                runs-on: [self-hosted, vm]
                steps:
                  - uses: actions/checkout@v4
                    with:
                      ref: ${{{{ github.event.pull_request.head.sha }}}}
        """})
        rc, _, err = self._run(root, {('a.yml', 'scan'): checker.READS_PR_CODE})
        self.assertEqual(1, rc)
        self.assertIn('pull_request_target', err)

    def test_or_form_guard_holds_under_pull_request_only(self):
        job = {'if': f"github.event_name != 'pull_request' || {GUARD}"}
        self.assertTrue(checker.is_guarded(job, 'pull_request'))
        self.assertFalse(checker.is_guarded(job, 'pull_request_target'))
        # A guard standing on its own works under either trigger, because
        # github.event.pull_request is populated for both.
        bare = {'if': GUARD}
        self.assertTrue(checker.is_guarded(bare, 'pull_request'))
        self.assertTrue(checker.is_guarded(bare, 'pull_request_target'))
        # An operand this cannot decide is read as able to fire.
        opaque = {'if': f'inputs.force || {GUARD}'}
        self.assertFalse(checker.is_guarded(opaque, 'pull_request_target'))
        # The shape this repository actually writes: the disjunction is
        # parenthesised and ANDed into a larger expression, so reading it
        # by splitting on || cuts through the bracket and sees neither
        # arm whole.
        real = {'if': (
            "${{ always() && needs.a.outputs.b == 'true' && "
            f"(github.event_name != 'pull_request' || {GUARD}) }}}}")}
        self.assertTrue(checker.is_guarded(real, 'pull_request'))
        self.assertFalse(checker.is_guarded(real, 'pull_request_target'))

    def test_target_job_checking_out_fork_repository_without_ref_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request_target
            jobs:
              scan:
                runs-on: [self-hosted, vm]
                steps:
                  - uses: actions/checkout@v4
                    with:
                      repository: ${{ github.event.pull_request.head.repo.full_name }}
        """})
        rc, _, err = self._run(root, {('a.yml', 'scan'): checker.READS_PR_CODE})
        self.assertEqual(1, rc)
        self.assertIn('repository', err)

    def test_target_job_only_fetching_head_passes(self):
        root = self._tree({'a.yml': """
            on: pull_request_target
            jobs:
              scan:
                runs-on: [self-hosted, vm]
                steps:
                  - uses: actions/checkout@v4
                  - run: git fetch origin ${{ github.event.pull_request.head.sha }} && git diff FETCH_HEAD
        """})
        rc, _, err = self._run(root, {('a.yml', 'scan'): checker.READS_PR_CODE})
        self.assertEqual(0, rc, err)

    def test_target_job_checking_out_in_run_step_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request_target
            jobs:
              scan:
                runs-on: [self-hosted, vm]
                steps:
                  - run: git checkout FETCH_HEAD
        """})
        rc, _, err = self._run(root, {('a.yml', 'scan'): checker.READS_PR_CODE})
        self.assertEqual(1, rc)
        self.assertIn('in a run step', err)

    def test_target_job_materialising_head_by_other_means_fails(self):
        for cmd in ('git worktree add ../x FETCH_HEAD', 'git read-tree -u FETCH_HEAD',
                    'git restore --source=FETCH_HEAD .', 'git diff HEAD FETCH_HEAD | git apply'):
            root = self._tree({'a.yml': """
                on: pull_request_target
                jobs:
                  scan:
                    runs-on: [self-hosted, vm]
                    steps:
                      - run: %s
            """ % cmd})
            rc, _, err = self._run(root, {('a.yml', 'scan'): checker.READS_PR_CODE})
            self.assertEqual(1, rc, cmd)
            self.assertIn('in a run step', err, cmd)

    def test_target_job_recorded_as_running_pr_code_fails_even_when_clean(self):
        root = self._tree({'a.yml': """
            on: pull_request_target
            jobs:
              scan:
                runs-on: [self-hosted, vm]
                steps:
                  - uses: actions/checkout@v4
        """})
        rc, _, err = self._run(root, {('a.yml', 'scan'): checker.RUNS_PR_CODE})
        self.assertEqual(1, rc)
        self.assertIn('Those cannot both be true safely', err)

    def test_target_job_passing_head_to_reusable_workflow_fails(self):
        job = {'uses': 'org/repo/.github/workflows/x.yml@v1',
               'with': {'ref': '${{ github.head_ref }}'}}
        self.assertEqual(1, len(checker.head_content(job)))

    def test_on_key_parsed_as_boolean_is_still_read(self):
        # YAML 1.1 reads a bare `on` as True.
        self.assertEqual(
            {'pull_request'},
            checker.triggers({True: {'pull_request': None}}))
        self.assertEqual({'push'}, checker.triggers({'on': 'push'}))
        self.assertEqual({'a', 'b'}, checker.triggers({'on': ['a', 'b']}))

    def test_local_call_without_workflow_call_fails(self):
        root = self._tree({
            'a.yml': """
                on: pull_request
                jobs:
                  call:
                    uses: ./.github/workflows/b.yml
            """,
            'b.yml': """
                on: push
                jobs:
                  x:
                    runs-on: [self-hosted]
            """})
        rc, _, err = self._run(root)
        self.assertEqual(1, rc)
        self.assertIn('does not declare workflow_call', err)

    def test_local_call_to_workflow_call_file_examines_callee_jobs(self):
        root = self._tree({
            'a.yml': """
                on: pull_request
                jobs:
                  call:
                    uses: ./.github/workflows/b.yml
            """,
            'b.yml': """
                on: workflow_call
                jobs:
                  x:
                    runs-on: [self-hosted]
            """})
        rc, _, err = self._run(root)
        self.assertEqual(1, rc)
        self.assertIn('b.yml: job x', err)

    def test_cross_repository_call_needs_guard_or_entry(self):
        workflow = {'a.yml': """
            on: pull_request
            jobs:
              review:
                uses: other/repo/.github/workflows/x.yml@v1
        """}
        rc, _, err = self._run(self._tree(workflow))
        self.assertEqual(1, rc)
        self.assertIn('another repository', err)
        rc, _, err = self._run(
            self._tree(workflow), {('a.yml', 'review'): checker.ELSEWHERE})
        self.assertEqual(0, rc, err)

    def test_stale_exposure_entry_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(root, {
            ('a.yml', 'build'): checker.NO_CHECKOUT,
            ('a.yml', 'renamed'): checker.NO_CHECKOUT,
            ('gone.yml', 'job'): checker.NO_CHECKOUT,
        })
        self.assertEqual(1, rc)
        self.assertIn('(a.yml, renamed) matches no self-hosted job', err)
        self.assertIn('(gone.yml, job) names a workflow file that is not', err)

    def test_unreachable_entries_are_not_counted_as_reachable(self):
        root = self._tree({'a.yml': """
            on: workflow_call
            jobs:
              one:
                runs-on: [self-hosted]
              two:
                runs-on: [self-hosted]
        """})
        rc, out, err = self._run(root, {
            ('a.yml', 'one'): checker.NO_CHECKOUT,
            ('a.yml', 'two'): checker.UNREACHABLE,
        })
        self.assertEqual(0, rc, err)
        self.assertIn('1 self-hosted job(s)', out)
        self.assertIn('1 recorded as unreachable', out)

    def test_missing_wave0_build_paths_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """}, wave0='BUILD_PATHS=(\n    pyproject.toml\n)\n')
        rc, _, err = self._run(root, {('a.yml', 'build'): checker.NO_CHECKOUT})
        self.assertEqual(1, rc)
        self.assertIn('no longer lists **/setup.py', err)

    def test_actionlint_label_unknown_here_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        with open(os.path.join(root, '.github', 'actionlint.yaml'), 'w') as f:
            f.write('self-hosted-runner:\n  labels: [self-hosted, brand-new]\n')
        rc, _, err = self._run(root, {('a.yml', 'build'): checker.NO_CHECKOUT})
        self.assertEqual(1, rc)
        self.assertIn('brand-new', err)

    def test_absent_json_inventory_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT}, inventory=False)
        self.assertEqual(1, rc)
        self.assertIn('fork-exposure.json could not be read', err)

    def test_unparseable_json_inventory_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        with open(os.path.join(root, checker.JSON_INVENTORY), 'w') as f:
            f.write('{"a.yml:build": }')
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT}, inventory=False)
        self.assertEqual(1, rc)
        self.assertIn('is not valid JSON', err)

    def test_json_inventory_that_is_not_an_object_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT}, inventory=[])
        self.assertEqual(1, rc)
        self.assertIn('not a JSON object of job entries', err)

    def test_described_job_missing_from_json_inventory_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT}, inventory={})
        self.assertEqual(1, rc)
        self.assertIn('has no entry for a.yml:build', err)

    def test_guarded_job_missing_from_json_inventory_fails(self):
        """EXPOSURE exempts a guarded job; the audit's inventory does not."""
        root = self._tree({'a.yml': f"""
            on: pull_request
            jobs:
              guarded:
                if: {GUARD}
                runs-on: [self-hosted]
              described:
                runs-on: [self-hosted]
        """})
        exposure = {('a.yml', 'described'): checker.NO_CHECKOUT}
        inventory = self._inventory(root, exposure)
        del inventory['a.yml:guarded']
        rc, _, err = self._run(root, exposure, inventory=inventory)
        self.assertEqual(1, rc)
        self.assertIn('has no entry for a.yml:guarded', err)

    def test_json_inventory_level_disagreeing_with_exposure_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.RUNS_PR_CODE},
            inventory={'a.yml:build': {'exposure': 'NO_CHECKOUT',
                                       'reason': 'A fixture job.'}})
        self.assertEqual(1, rc)
        self.assertIn('states NO_CHECKOUT and EXPOSURE', err)
        self.assertIn(checker.RUNS_PR_CODE, err)

    def test_json_inventory_level_outside_the_vocabulary_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT},
            inventory={'a.yml:build': {'exposure': 'RUN_PR_CODE',
                                       'reason': 'A fixture job.'}})
        self.assertEqual(1, rc)
        self.assertIn("states exposure 'RUN_PR_CODE'", err)

    def test_json_inventory_level_that_is_not_a_string_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT},
            inventory={'a.yml:build': {'exposure': ['NO_CHECKOUT'],
                                       'reason': 'A fixture job.'}})
        self.assertEqual(1, rc)
        self.assertIn("states exposure ['NO_CHECKOUT']", err)

    def test_json_inventory_entry_without_a_reason_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT},
            inventory={'a.yml:build': {'exposure': 'NO_CHECKOUT',
                                       'reason': '  '}})
        self.assertEqual(1, rc)
        self.assertIn('entry a.yml:build has no reason', err)

    def test_json_inventory_entry_that_is_not_an_object_fails(self):
        root = self._tree({'a.yml': """
            on: pull_request
            jobs:
              build:
                runs-on: [self-hosted]
        """})
        rc, _, err = self._run(
            root, {('a.yml', 'build'): checker.NO_CHECKOUT},
            inventory={'a.yml:build': 'NO_CHECKOUT'})
        self.assertEqual(1, rc)
        self.assertIn('entry a.yml:build is not an object', err)

    def test_guard_matches_either_operand_order(self):
        for expression in (
                GUARD, 'github.repository == '
                       'github.event.pull_request.head.repo.full_name'):
            self.assertTrue(checker.is_guarded({'if': expression}))
        self.assertFalse(checker.is_guarded({'if': 'always()'}))
        self.assertFalse(checker.is_guarded({}))

    def test_real_tree_matches_exposure_table(self):
        """The pre-commit hook gates only a commit made with hooks installed, so CI checks the real tree too."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        root = os.path.dirname(os.path.dirname(here))
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = checker.main(root)
        self.assertEqual(0, rc, err.getvalue())
