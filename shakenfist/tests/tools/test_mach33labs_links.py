# Copyright 2026 Michael Still and contributors

"""Tests for the links to mach33labs.com.

The mach33labs-links audit requires a URL on mach33labs.com to be this
repository's project sheet wherever the site publishes one. It reads
the sitemap to learn which sheets exist, which a unit test cannot, so
SHEET_URL is pinned here instead.

Both links fail silently, so they are pinned at commit time rather
than left to the audit a day later. pyproject.toml's entry reads as a
support link whichever page it names, and the docs sync regenerates
mkdocs.yml from mkdocs.yml.tmpl, copying the preamble verbatim, so a
footer edit made only to the generated file works until the next sync
drops it. The audit never reads the footer at all.
"""

import os
import re
import tomllib

import yaml

from shakenfist.tests import base


# Retiring the sheet is a decision to take deliberately, in the
# company of these tests, and not a URL to quietly replace.
SHEET_URL = 'https://mach33labs.com/projects/shakenfist/'

MKDOCS_FILES = ['mkdocs.yml', 'mkdocs.yml.tmpl']


def _root():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(os.path.dirname(here))


def _copyright_block(filename):
    """Return the mkdocs copyright footer as one whitespace-collapsed line.

    Returns None when the block is absent, which the callers treat as a
    failure: neither file parses as YAML -- mkdocs.yml carries
    python/name: tags and the template's nav holds %%component%%
    placeholders -- so the block is matched textually, and a regex that
    stops matching must not read as an empty footer.
    """
    with open(os.path.join(_root(), filename), encoding='utf-8') as f:
        text = f.read()

    return _extract_copyright(text)


def _extract_copyright(text):
    # The block runs to the next line starting at column zero, so an
    # internal blank line (a paragraph break) does not end it.
    match = re.search(
        r'^copyright: >-[ \t]*\n((?:(?:[ \t]+\S.*|[ \t]*)\n)*)(?=\S|\Z)',
        text, re.MULTILINE)
    if not match or not match.group(1).strip():
        return None
    return ' '.join(match.group(1).split())


class CopyrightBlockHelperTestCase(base.ShakenFistTestCase):
    def test_block_with_internal_blank_line_is_read_whole(self):
        text = 'site: x\ncopyright: >-\n  one\n\n  two\nnav:\n  - a\n'
        self.assertEqual('one two', _extract_copyright(text))

    def test_block_at_end_of_file(self):
        self.assertEqual(
            'one', _extract_copyright('copyright: >-\n  one\n'))

    def test_different_scalar_marker_is_absent(self):
        self.assertIsNone(_extract_copyright('copyright: |\n  one\n'))

    def test_absent_block(self):
        self.assertIsNone(_extract_copyright('site_name: x\n'))

    def test_empty_block(self):
        self.assertIsNone(_extract_copyright('copyright: >-\nnav: []\n'))


class Mach33labsLinksTestCase(base.ShakenFistTestCase):
    def test_pyproject_support_url_is_the_sheet(self):
        with open(os.path.join(_root(), 'pyproject.toml'), 'rb') as f:
            urls = tomllib.load(f)['project']['urls']

        self.assertIn(
            SHEET_URL, list(urls.values()),
            'No pyproject.toml [project.urls] entry points at %s. The '
            'mach33labs-package-urls audit requires this repository\'s '
            'sheet there while the site publishes one, so a more '
            'inviting page such as /work-with-us/ fails it. Found: %s'
            % (SHEET_URL, sorted(urls.values())))

    def test_site_footer_links_to_the_sheet(self):
        for filename in MKDOCS_FILES:
            block = _copyright_block(filename)
            self.assertIsNotNone(
                block,
                '%s has no copyright block, or its shape changed so that '
                'the footer is no longer read. Either way the sheet link '
                'below is unguarded.' % filename)
            self.assertIn(
                SHEET_URL, block,
                'The %s copyright footer no longer links to %s. That link '
                'is what makes shakenfist.com a project site which links '
                'back to mach33labs.com, which other repositories rely on '
                'to satisfy the mach33labs-links rule with a '
                'shakenfist.com URL.' % (filename, SHEET_URL))

    def test_site_footer_matches_its_template(self):
        blocks = {f: _copyright_block(f) for f in MKDOCS_FILES}
        for filename, block in blocks.items():
            self.assertIsNotNone(
                block, '%s has no copyright block to compare.' % filename)

        self.assertEqual(
            blocks['mkdocs.yml.tmpl'], blocks['mkdocs.yml'],
            'The copyright footer in mkdocs.yml has drifted from '
            'mkdocs.yml.tmpl. The docs sync regenerates mkdocs.yml from '
            'the template and copies the preamble verbatim, so an edit '
            'made only to mkdocs.yml is lost at the next sync. Change the '
            'template, and mirror it here.')


def _nav_targets(filename):
    """Return the page targets named in the nav of one mkdocs file, outside components/."""
    with open(os.path.join(_root(), filename), encoding='utf-8') as f:
        text = f.read()
    candidates = re.findall(r'^\s*-\s.*\.md["\']?\s*$', text, re.MULTILINE)
    targets = re.findall(r'^\s*-\s+(?:"[^"]*"|[^:\n]+):\s+["\']?(\S+?\.md)["\']?\s*$', text, re.MULTILINE)
    if len(candidates) != len(targets):
        raise AssertionError(
            '%s has nav lines the pattern cannot parse, which would hide a page from the comparison: %s'
            % (filename, [c for c in candidates if not any(t in c for t in targets)]))
    return {target for target in targets if not target.startswith('components/')}


class NavMatchesTemplateTestCase(base.ShakenFistTestCase):
    def test_hand_written_nav_agrees_with_the_template(self):
        generated = _nav_targets('mkdocs.yml')
        template = _nav_targets('mkdocs.yml.tmpl')
        self.assertTrue(template, 'No nav targets were read from mkdocs.yml.tmpl; the pattern has stopped matching.')
        self.assertEqual(
            set(), generated - template,
            'These pages are in mkdocs.yml but not mkdocs.yml.tmpl. The docs sync regenerates mkdocs.yml '
            'from the template, so add them to mkdocs.yml.tmpl or they drop out of the site at the next sync.')
        self.assertEqual(
            set(), template - generated,
            'These pages are in mkdocs.yml.tmpl but not mkdocs.yml. Mirror them there.')


class FooterCiGateTestCase(base.ShakenFistTestCase):
    """The footer tests only guard the footer if CI runs them on its edits."""

    def setUp(self):
        super().setUp()
        path = os.path.join(
            _root(), '.github', 'workflows', 'functional-tests.yml')
        with open(path, encoding='utf-8') as f:
            self.workflow = yaml.safe_load(f)
        self.jobs = self.workflow['jobs']

    def test_the_filter_names_both_mkdocs_files(self):
        steps = self.jobs['check_paths']['steps']
        step = [s for s in steps if s.get('id') == 'live_filter']
        self.assertEqual(1, len(step), 'check_paths has no live_filter step')
        filters = yaml.safe_load(step[0]['with']['filters'])
        self.assertEqual(
            ['mkdocs.yml', 'mkdocs.yml.tmpl'],
            sorted(filters.get('site_config', [])),
            'The site_config filter no longer names both mkdocs files, so '
            'a footer-only edit skips the unit suite which pins the footer.')

    def test_check_paths_exports_the_filter(self):
        output = self.jobs['check_paths']['outputs'].get(
            'site_config_changed', '')
        self.assertIn('steps.live_filter.outputs.site_config', output)
        # The filter step does not run on workflow_dispatch, where an unset
        # output must mean "run it".
        self.assertIn("|| 'true'", output)

    def test_sanity_checks_reads_the_output(self):
        self.assertIn(
            'needs.check_paths.outputs.site_config_changed',
            str(self.jobs['sanity_checks'].get('if', '')),
            'sanity_checks no longer runs on a footer-only edit.')
