# Copyright 2026 Michael Still and contributors

"""Tests for how this repository asks for an external contribution to be reviewed.

A pull request from a fork is reviewed only because of what this caller
passes, and every part of it fails silently. Without `allow_external` the
shared workflow refuses a fork and says nothing. With it, but with the
reviewer's `if:` left as a bare `needs:`, the job is skipped before the
shared workflow is ever called, because `smoke_collection` carries a fork
guard and a job whose dependency skipped is skipped too -- which is the
bug this `if:` exists to close, and it looks exactly like "the reviewer
did not run this time".

The rule pinned here is therefore not the text of the condition but the
relationship: every job the reviewer depends on is read by result, so a
dependency added later cannot reintroduce the skip without failing a test.
"""

import os

import yaml

from shakenfist.tests import base


WORKFLOW = 'functional-tests.yml'
REVIEWER = 'automated_reviewer'

# The shared workflow's input, and the label a maintainer applies. Both
# are spelled in shakenfist/actions, so a rename there makes this
# repository's half inert; the names are written out here so that the
# pair can be checked against that repository by hand.
EXTERNAL_INPUT = 'allow_external'
EXTERNAL_LABEL = 'external-review-ok'

CI_DOC = os.path.join('docs', 'developer_guide', 'ci.md')


def _repo_root():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(os.path.dirname(here))


class ExternalReviewSeamsTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        path = os.path.join(_repo_root(), '.github', 'workflows', WORKFLOW)
        with open(path) as f:
            self.jobs = yaml.safe_load(f)['jobs']
        self.reviewer = self.jobs[REVIEWER]
        self.condition = ' '.join(str(self.reviewer.get('if', '')).split())

    def test_the_reviewer_asks_for_external_contributions(self):
        self.assertIs((self.reviewer.get('with') or {}).get(EXTERNAL_INPUT),
                      True)

    def test_every_dependency_is_read_by_result(self):
        # A dependency not named in the if: is one that can skip this job
        # on a fork pull request, whatever the label says.
        needs = self.reviewer['needs']
        self.assertTrue(needs, 'the reviewer depends on nothing')
        for job in needs:
            with self.subTest(job=job):
                self.assertIn('needs.%s.result' % job, self.condition)

    def test_the_condition_runs_at_all(self):
        # Without always(), a skipped dependency skips this job before
        # the condition is evaluated, so every result test above would
        # be dead text.
        self.assertIn('always()', self.condition)

    def test_a_failed_dependency_still_stops_the_review(self):
        # The point of the needs: list is "review only once CI passed".
        # Reading results rather than relying on the skip must not turn
        # that into "review whatever happened".
        self.assertIn("needs.sanity_checks.result == 'success'",
                      self.condition)
        self.assertNotIn("needs.smoke_collection.result != 'failure'",
                         self.condition)
        for result in ("'success'", "'skipped'"):
            self.assertIn('needs.smoke_collection.result == %s' % result,
                          self.condition)

    def test_the_fork_exposure_table_records_what_this_reaches(self):
        # tools/fork-exposure.py is the inventory of what approving a
        # fork's run would start. The reviewer used to be exempt because
        # the shared workflow refused a fork outright; it no longer does,
        # so an entry claiming the code is somebody else's is a security
        # statement that has stopped being true.
        with open(os.path.join(_repo_root(), 'tools',
                               'fork-exposure.py')) as f:
            source = f.read()
        entry = "('%s', '%s'): " % (WORKFLOW, REVIEWER)
        self.assertIn(entry, source)
        category = source.split(entry, 1)[1].split(',', 1)[0].strip()
        self.assertEqual(category, 'READS_PR_CODE')

    def test_the_label_and_the_input_are_documented(self):
        # Applying the label is the whole of the decision, so a
        # maintainer has to be able to find out what it means without
        # reading the shared workflow.
        with open(os.path.join(_repo_root(), CI_DOC)) as f:
            doc = f.read()
        self.assertIn(EXTERNAL_LABEL, doc)
        self.assertIn(EXTERNAL_INPUT, doc)
