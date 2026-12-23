# Copyright 2026 Michael Still and contributors

"""Tests for the shape of AGENTS.md and ARCHITECTURE.md.

Both files are loaded into every agent session, so every line in them costs
context on every task whether or not the task touches the subject. They are
therefore a summary and an index into `docs/`, and the `llm-doc-structure`
consistency audit enforces that with measurable proxies -- a line and a word
ceiling for each file, and no subject documented twice.

That audit runs daily against the published repository and reports up to a
day later, by which time the change which went over has merged. AGENTS.md
reached 307 lines that way: twenty-five gotchas had each arrived as a
paragraph of detail rather than as a headline plus a link, which is what the
file's own closing section asks for. These tests are the local half, so the
change which goes over fails in the pull request that makes it.

Only the proxies which depend on the root files themselves are checked here.
The audit's remaining proxy -- that no heading restates the filename of a
page under `docs/` -- is left to the audit, because `docs/components/` is an
automated import of the sibling repositories and a page appearing there can
make a long-standing heading a finding without anything in this repository
changing.
"""

import os
import re

from shakenfist.tests import base


REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# (lines, words), from docs/components/development/audits/llm-doc-structure.md.
# Lines and words are counted as wc(1) counts them, which is what the audit
# reports.
BUDGETS = {
    'AGENTS.md': (300, 2500),
    'ARCHITECTURE.md': (500, 4000),
}

# The audit lets a heading which genuinely covers different ground in each
# file opt out.
AUDIT_OK = '<!-- audit-ok: llm-doc-structure -->'

HEADING_RE = re.compile(r'^(#{2,6})\s+(.*?)\s*$')

# The page AGENTS.md delegates the gotcha detail to. Its section headings and
# the headline list in AGENTS.md are the same list written twice, so they are
# compared rather than trusted.
GOTCHAS_PAGE = os.path.join('docs', 'developer_guide', 'gotchas.md')
GOTCHAS_SECTION = '## Things that will bite you'


def _read(relative_path):
    with open(os.path.join(REPO_ROOT, relative_path)) as f:
        return f.read()


def _headings(text, levels=(2,)):
    """The headings of the given levels, in order, audit-ok lines skipped."""
    found = []
    for line in text.splitlines():
        if AUDIT_OK in line:
            continue
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) in levels:
            found.append(match.group(2))
    return found


def _normalised(heading):
    """Compare headings the way the audit does: case and hyphens folded."""
    return ' '.join(heading.replace('-', ' ').lower().split())


def _bullets(text, section):
    """The bullet list immediately below a heading, continuations joined."""
    found = []
    in_section = False
    for line in text.splitlines():
        if line.startswith('## '):
            in_section = line.rstrip() == section
            continue
        if not in_section:
            continue
        if line.startswith('- '):
            found.append(line[2:].strip())
        elif line.startswith('  ') and found:
            found[-1] = '%s %s' % (found[-1], line.strip())
    return found


class LLMDocStructureTestCase(base.ShakenFistTestCase):
    def test_the_root_files_are_within_budget(self):
        for name, (max_lines, max_words) in BUDGETS.items():
            text = _read(name)
            lines = len(text.splitlines())
            words = len(text.split())
            self.assertLessEqual(
                lines, max_lines,
                '%s is %d lines (limit %d): move detail into docs/ and '
                'leave a summary and a link' % (name, lines, max_lines))
            self.assertLessEqual(
                words, max_words,
                '%s is %d words (limit %d): move detail into docs/ and '
                'leave a summary and a link' % (name, words, max_words))

    def test_no_section_heading_appears_in_both_files(self):
        # The cheapest reliable signal that a subject is documented twice.
        # AGENTS.md is the conventions an agent cannot infer from the code;
        # ARCHITECTURE.md is the component map.
        agents = {_normalised(h) for h in _headings(_read('AGENTS.md'))}
        architecture = {
            _normalised(h) for h in _headings(_read('ARCHITECTURE.md'))}
        self.assertEqual(
            set(), agents & architecture,
            'the same ## heading is in both root files; one of them should '
            'link to the other, or to docs/')

    def test_the_gotcha_headlines_are_the_pages_sections(self):
        # A gotcha added to one list and not the other is how the headline
        # list stops being a usable index, and how the detail starts coming
        # back into AGENTS.md.
        headlines = _bullets(_read('AGENTS.md'), GOTCHAS_SECTION)
        sections = _headings(_read(GOTCHAS_PAGE))
        self.assertNotEqual([], headlines)
        self.assertEqual([_normalised(h) for h in sections],
                         [_normalised(h) for h in headlines])

    def test_the_gotcha_page_is_linked_and_carries_the_detail(self):
        agents = _read('AGENTS.md')
        self.assertIn(GOTCHAS_PAGE.replace(os.sep, '/'), agents)
        # Every section of the page sends the reader on to the page which
        # owns the subject, which is what keeps one canonical home per fact.
        page = _read(GOTCHAS_PAGE)
        self.assertGreater(len(page.split()), len(agents.split()))


class LLMDocStructureHelperTestCase(base.ShakenFistTestCase):
    def test_headings_skip_audit_ok_lines(self):
        text = '# Title\n\n## Kept\n\n## Exempt %s\n\n### Deeper\n' % AUDIT_OK
        self.assertEqual(['Kept'], _headings(text))
        self.assertEqual(['Kept', 'Deeper'], _headings(text, levels=(2, 3)))

    def test_normalisation_folds_case_and_hyphens(self):
        self.assertEqual('a well known trap',
                         _normalised('A Well-Known  Trap'))

    def test_bullets_join_wrapped_lines(self):
        text = ('## Other\n\n- not this one\n\n## Wanted\n\n'
                '- first\n- second which was\n  wrapped\n\n## After\n\n'
                '- nor this\n')
        self.assertEqual(['first', 'second which was wrapped'],
                         _bullets(text, '## Wanted'))
