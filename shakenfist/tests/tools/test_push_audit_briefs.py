# Copyright 2026 Michael Still and contributors

"""Tests that an audit brief cannot be handed over with an unresolved range.

`PUSH-AUDIT.md`'s wave 1 commands run in the management session's shell,
where `$RANGE` is set once before the audit starts. A sub-agent brief does
not: it is copied into a prompt and run in a shell of the agent's own, where
`RANGE` is unset. `git diff $RANGE` there is a bare `git diff`, which on a
clean checkout succeeds and prints nothing, so the agent reviews nothing and
reports it clean -- the exact failure the range rule exists to prevent, read
back as a passing audit (issue #5467).

The fix is in two halves and this pins both: the range section says the
literal range is written into each brief, and each brief carries its own
empty-diff check, because a brief is the whole of its agent's context and a
rule stated only in the range section does not travel with it.

`MERGE-TEMPLATE.md` reaches the same briefs by reference rather than by copy,
so a brief which defers to one of them has to name the range it is deferring
with.
"""

import io
import os
import re

from shakenfist.tests import base


REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

BRIEF_RE = re.compile(r'^\*\*Brief for sub-agent')
HEADING_RE = re.compile(r'^#{2,6}\s')

# The empty-diff check each brief carries, and the phrase which makes it an
# instruction to stop rather than a note.
EMPTY_DIFF_COMMAND = 'git diff --stat $RANGE'
STOP_PHRASE = 'stop and report that'

# What a brief in MERGE-TEMPLATE.md names when it defers to a PUSH-AUDIT.md
# brief instead of restating it.
MERGE_RANGE = 'develop...HEAD'


def _read(name):
    with io.open(os.path.join(REPO_ROOT, name), encoding='utf-8') as f:
        return f.read()


def _briefs(text):
    """Return each sub-agent brief as (heading, body).

    A brief runs from its `**Brief for sub-agent` marker to the next heading,
    which is where the next audit step starts.
    """

    briefs = []
    heading = None
    collecting = None
    for line in text.splitlines():
        if HEADING_RE.match(line):
            if collecting is not None:
                briefs.append((heading, '\n'.join(collecting)))
                collecting = None
            heading = line.lstrip('# ').strip()
        elif BRIEF_RE.match(line):
            if collecting is not None:
                briefs.append((heading, '\n'.join(collecting)))
            collecting = []
        elif collecting is not None:
            collecting.append(line)
    if collecting is not None:
        briefs.append((heading, '\n'.join(collecting)))
    return briefs


class PushAuditBriefTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.text = _read('PUSH-AUDIT.md')
        self.briefs = _briefs(self.text)

    def test_briefs_are_found(self):
        # An audit which reads nothing passes for the wrong reason, and that
        # is the defect this file is about, so the parser says how much it
        # found before anything is asserted about it.
        self.assertGreaterEqual(
            len(self.briefs), 5,
            'PUSH-AUDIT.md sub-agent briefs are no longer being found, so '
            'the checks below are reading nothing')

    def test_every_brief_using_the_range_checks_the_diff_is_not_empty(self):
        for heading, body in self.briefs:
            if '$RANGE' not in body:
                continue
            self.assertIn(
                EMPTY_DIFF_COMMAND, body,
                'The "%s" brief reads $RANGE but never confirms the diff is '
                'not empty, so an unsubstituted range reviews nothing and '
                'reports it clean' % heading)
            self.assertIn(
                STOP_PHRASE, body,
                'The "%s" brief checks the diff but does not tell the agent '
                'to stop when it is empty' % heading)

    def test_the_range_section_says_the_value_is_written_into_each_brief(self):
        section = self.text.split('### What `$RANGE` means')[1]
        section = section.split('\n## ')[0]
        self.assertIn('brief', section)
        self.assertIn(
            'unset', section,
            'The range section does not say that a sub-agent shell has no '
            'RANGE, which is why the literal range has to be substituted')


class MergeTemplateBriefTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.briefs = _briefs(_read('MERGE-TEMPLATE.md'))

    def test_briefs_are_found(self):
        self.assertGreaterEqual(
            len(self.briefs), 5,
            'MERGE-TEMPLATE.md sub-agent briefs are no longer being found, '
            'so the check below is reading nothing')

    def test_a_deferred_brief_names_the_range_it_defers_with(self):
        deferred = 0
        for heading, body in self.briefs:
            if 'PUSH-AUDIT.md' not in body:
                continue
            deferred += 1
            self.assertIn(
                MERGE_RANGE, body,
                'The "%s" brief follows a PUSH-AUDIT.md brief, which reads '
                '$RANGE, without naming the range to read it as' % heading)
        self.assertGreater(
            deferred, 0,
            'No MERGE-TEMPLATE.md brief defers to PUSH-AUDIT.md any more, so '
            'this check is reading nothing')
