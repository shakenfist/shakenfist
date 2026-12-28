# Copyright 2026 Michael Still and contributors

"""Tests for the seams of pr-review-publish.yml and export-repo-config.yml.

pr-review-publish.yml is the stub which posts a fork's review; export-repo-config.yml is the caller of a shared
workflow which authenticates with its own token.

`workflow_run` matches the CI workflow by *name* and takes no expression, so
renaming that workflow stops the publisher firing with nothing going red. The
permissions block is the other quiet one: naming any scope sets every unnamed
one to none, and the called workflow fails without the scopes it asks for.
"""

import os

import yaml

from shakenfist.tests import base


def _repo_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))


def _load(name):
    with open(os.path.join(_repo_root(), '.github', 'workflows', name)) as f:
        return yaml.safe_load(f)


class ReviewPublishWorkflowSeamsTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.workflow = _load('pr-review-publish.yml')
        # YAML 1.1 reads a bare "on" as the boolean true.
        self.triggers = self.workflow.get('on', self.workflow.get(True))
        self.job = self.workflow['jobs']['publish']

    def test_the_trigger_names_the_functional_test_workflow(self):
        ci_name = _load('functional-tests.yml')['name']
        self.assertIn(ci_name, self.triggers['workflow_run']['workflows'])
        self.assertEqual(['completed'], self.triggers['workflow_run']['types'])

    def test_there_is_no_branch_filter(self):
        # A fork's branch is named by its contributor, so a filter (as
        # merge-failure-triage.yml has) would silently drop fork reviews.
        self.assertNotIn('branches', self.triggers['workflow_run'])

    def test_the_stub_is_one_call_and_runs_no_step_of_its_own(self):
        self.assertEqual(['publish'], list(self.workflow['jobs']))
        self.assertIn('uses', self.job)
        self.assertNotIn('steps', self.job)

    def test_run_id_is_passed_as_a_string(self):
        self.assertIn("format('{0}'", self.job['with']['run_id'])

    def test_the_run_is_serialised_here_too(self):
        self.assertFalse(self.job['concurrency']['cancel-in-progress'])
        self.assertIn('run_id', self.job['concurrency']['group'])

        # A caller job holds its group for the whole call, so sharing the
        # callee's string queues the callee behind the job waiting for it.
        # The callee's own group is pr-review-publish-<run id>.
        self.assertFalse(
            self.job['concurrency']['group'].startswith('pr-review-publish-'),
            'The caller shares the callee\'s concurrency group prefix, which '
            'makes the called workflow wait for the job which called it')

    def test_dispatch_declares_the_run_id_it_passes_on(self):
        run_id = self.triggers['workflow_dispatch']['inputs']['run_id']
        self.assertTrue(run_id['required'])
        self.assertEqual('string', run_id['type'])

    def test_the_permissions_name_every_scope_the_callee_needs(self):
        self.assertEqual(
            {'actions': 'read', 'contents': 'read',
             'pull-requests': 'write', 'issues': 'write'},
            self.job['permissions'])

        # Empty at the top rather than absent: naming no scope would leave a
        # job added later with the repository's default token scope, and the
        # workflow-permissions criterion fails a workflow with no top-level
        # block at all.
        self.assertEqual({}, self.workflow['permissions'])

    def test_only_a_pull_request_run_or_a_dispatch_publishes(self):
        condition = ' '.join(str(self.job['if']).split())
        self.assertIn("github.event_name == 'workflow_dispatch'", condition)
        self.assertIn(
            "github.event.workflow_run.event == 'pull_request'", condition)

    def test_the_job_calls_the_shared_publisher(self):
        self.assertEqual(
            'shakenfist/actions/.github/workflows/pr-review-publish.yml@main',
            self.job['uses'])
        self.assertIn('github.event.workflow_run.id', self.job['with']['run_id'])
        self.assertIn('inputs.run_id', self.job['with']['run_id'])
        self.assertIn('github.event.workflow_run.head_sha',
                      self.job['with']['event_head_sha'])


class ExportRepoConfigCallerTestCase(base.ShakenFistTestCase):
    def test_the_caller_does_not_inherit_secrets(self):
        workflow = _load('export-repo-config.yml')
        self.assertNotIn(
            'secrets', workflow['jobs']['export-config'],
            'The export-repo-config consistency audit fails a caller which passes secrets to the shared '
            'workflow, which authenticates with its own token.')
