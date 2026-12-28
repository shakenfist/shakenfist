# Copyright 2026 Michael Still and contributors

"""Every restatement of the supported host operating systems, checked.

Issue #5242: at v0.8.0 four places said which host operating systems
Shaken Fist supports, and no two of them agreed. The installation guide
said Ubuntu 24.04 and Debian 12, the v0.8 release notes said Debian 12
and Ubuntu 22.04, `python_versions.md` said Ubuntu 24.04, Debian 11 and
Debian 12 -- and from that derived a python floor of 3.9 against a
`requires-python` of 3.11 -- while the functional CI lanes deployed onto
Debian 13 and Ubuntu 24.04.

Two of those pages carried a comment asking whoever changed the list to
update the other one. That is the mechanism which failed, and it failed
twice over: a comment cannot fail a build, and neither the release notes
nor CI were mentioned by either comment.

So the matrix is declared once, in
`shakenfist/data/supported_platforms.yaml`, and every page which
restates it brackets its claim with `[//]: # (<kind>: begin)` and
`[//]: # (<kind>: end)` markers. This test reads the matrix, finds each
marked region, and fails when a region no longer says what the matrix
says. A missing marker is a failure too: a consistency check which
silently stops finding its subject is worse than no check at all.

What it cannot judge is whether the matrix itself is right. What it can
do is insist that the matrix, the python floor the package declares, and
the platforms CI actually deploys onto are the same answer -- a platform
nothing deploys onto is a claim rather than a promise, and a floor newer
than a supported platform's python means the package will not install
there.
"""

# The matrix is shipped package data, and the pages below promise it to
# an operator, so this is a product test which reads a CI workflow only
# to ask whether the promise is tested -- the exception the
# test-tooling-separation audit's spec names. Filing it under the
# repository's own machinery would say the support claim is ours rather
# than the product's.
# audit-ok: test-tooling-separation -- holds shipped data and its docs

import fnmatch
import os
import re
import tomllib

import yaml

from shakenfist.tests import base


def _repository_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


MATRIX_RELATIVE = os.path.join(
    'shakenfist', 'data', 'supported_platforms.yaml')
LANES_RELATIVE = os.path.join('.github', 'workflows', 'functional-lanes.yml')

#: The marker which opens and closes a region, as the pages write it.
_MARKER = r'^\[//\]: # \(%s: %s\)$'

#: An under-cloud image request in the functional lanes workflow.
_BASE_IMAGE = re.compile(
    r"^\s*base_image:\s*'sf://label/ci-images/(?P<label>[a-z0-9-]+)'\s*$",
    re.MULTILINE)

#: A python version, as either a page or the matrix writes it.
_PYTHON = re.compile(r'\b(3\.\d+)\b')

#: One platform's python version, in `python_versions.md`'s bullet list.
_TABLE_ROW = re.compile(r'^\* (?P<name>[^:]+): (?P<python>3\.\d+)$')


def _version(text):
    return tuple(int(p) for p in text.split('.'))


def _and_join(names):
    """Join names as "a, b and c", the way every page writes them."""
    if len(names) == 1:
        return names[0]
    return '%s and %s' % (', '.join(names[:-1]), names[-1])


class SupportedPlatformsTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        self.root = _repository_root()
        with open(os.path.join(self.root, MATRIX_RELATIVE)) as f:
            self.matrix = yaml.safe_load(f)

        self.supported = [p['name'] for p in self.matrix['platforms']]
        self.retired = [p['name'] for p in self.matrix['retired']]
        self.floor = self.matrix['python_floor']

    def _region(self, relative, kind):
        """The text of one marked region, with its whitespace normalised."""
        path = os.path.join(self.root, relative)
        self.assertTrue(
            os.path.exists(path),
            f'{relative} has moved; this test no longer reads it')

        with open(path) as f:
            lines = f.read().split('\n')

        begins = [i for i, line in enumerate(lines)
                  if re.match(_MARKER % (kind, 'begin'), line)]
        ends = [i for i, line in enumerate(lines)
                if re.match(_MARKER % (kind, 'end'), line)]
        self.assertEqual(
            (1, 1), (len(begins), len(ends)),
            f'{relative} should carry exactly one "{kind}" region, found '
            f'{len(begins)} begin and {len(ends)} end markers. Without them '
            'nothing checks what this page claims.')
        self.assertLess(
            begins[0], ends[0],
            f'{relative}\'s "{kind}" end marker precedes its begin marker')

        return '\n'.join(lines[begins[0] + 1:ends[0]])

    def _flat(self, relative, kind):
        return ' '.join(self._region(relative, kind).split())

    def test_the_matrix_is_well_formed(self):
        # Everything below is derived from this file, so a malformed
        # matrix would make the rest of the suite assert against nonsense
        # rather than fail.
        self.assertTrue(self.matrix['platforms'],
                        'The support matrix lists no supported platform')
        self.assertEqual(sorted(set(self.supported)), sorted(self.supported),
                         'A platform is listed twice in the matrix')
        self.assertEqual(
            [], sorted(set(self.supported) & set(self.retired)),
            'A platform is both supported and retired in the matrix')

        labels = [p['ci_image_label'] for p in self.matrix['platforms']]
        self.assertEqual(sorted(set(labels)), sorted(labels),
                         'Two platforms share a CI image label')
        for platform in self.matrix['platforms']:
            self.assertRegex(platform['python'], r'^3\.\d+$')
        for platform in self.matrix['retired']:
            self.assertRegex(platform['dropped_in'], r'^v\d+\.\d+$')

    def test_the_floor_is_what_pyproject_declares(self):
        with open(os.path.join(self.root, 'pyproject.toml'), 'rb') as f:
            pyproject = tomllib.load(f)

        declared = pyproject['project']['requires-python']
        self.assertEqual(
            f'>={self.floor}', declared,
            f'pyproject.toml requires-python is {declared}, but the support '
            f'matrix declares a floor of {self.floor}. PUSH-AUDIT.md\'s '
            'python-version-discipline block requires the matrix and the '
            'floor to move together.')

        # mypy is the other place the floor is written down, and a stale
        # value there accepts syntax the floor does not have.
        self.assertEqual(
            self.floor, pyproject['tool']['mypy']['python_version'],
            '[tool.mypy] python_version disagrees with the declared floor')

    def test_the_floor_installs_on_every_supported_platform(self):
        for platform in self.matrix['platforms']:
            self.assertLessEqual(
                _version(self.floor), _version(platform['python']),
                f'{platform["name"]} packages python {platform["python"]}, '
                f'which is older than the declared floor of {self.floor}, so '
                'the package will not install there')

    def test_the_matrix_is_declared_as_package_data(self):
        # The matrix ships with the package so an operator reading an
        # installed Shaken Fist has it to hand, and tools/check-wheel-data.py
        # requires every shakenfist/data/*.yaml to reach the wheel. Neither
        # is true if the pattern which puts it there is narrowed.
        with open(os.path.join(self.root, 'pyproject.toml'), 'rb') as f:
            declared = tomllib.load(f)['tool']['setuptools'][
                'package-data']['shakenfist']

        relative = MATRIX_RELATIVE.split(os.sep, 1)[1]
        self.assertTrue(
            any(fnmatch.fnmatch(relative, pattern) for pattern in declared),
            'No [tool.setuptools.package-data] pattern for shakenfist '
            f'matches {relative}, so nothing puts it in the wheel. '
            f'Patterns: {declared}')

    def test_the_installation_guide_states_the_matrix(self):
        relative = os.path.join('docs', 'operator_guide', 'installation.md')

        claim = self._flat(relative, 'supported-platforms')
        self.assertIn(
            f'supports {_and_join(self.supported)} as host operating systems',
            claim,
            f'{relative} does not name the supported platforms the matrix '
            'lists, in the matrix\'s order')
        for name in self.retired:
            self.assertNotIn(
                name, claim,
                f'{relative} names the retired platform {name} as supported')

        note = self._flat(relative, 'retired-platforms')
        for name in self.retired:
            self.assertIn(
                name, note,
                f'{relative}\'s note does not mention that {name} was dropped')

    def test_the_python_versions_page_states_the_matrix(self):
        relative = os.path.join('docs', 'operator_guide', 'python_versions.md')

        rows = []
        for line in self._region(relative, 'supported-platforms-table').split(
                '\n'):
            if not line.strip():
                continue
            match = _TABLE_ROW.match(line)
            self.assertIsNotNone(
                match,
                f'{relative} has a line in its supported platforms list this '
                f'test cannot read as "* <platform>: <python>": {line!r}')
            rows.append((match.group('name'), match.group('python')))

        self.assertEqual(
            [(p['name'], p['python']) for p in self.matrix['platforms']], rows,
            f'{relative} lists different host platforms, or different python '
            'versions for them, than the support matrix does')

    def test_the_v08_release_notes_state_the_matrix(self):
        # The release notes are history and are not rewritten as the matrix
        # moves on. v0.8 is the release which changed the matrix, though, so
        # what it says about it has to be true -- and at v0.8.0 it was not,
        # naming Ubuntu 22.04, which v0.8 dropped. A later release which
        # changes the matrix again gets its own notes and its own region.
        relative = os.path.join('docs', 'release_notes', 'v07-v08.md')

        claim = self._flat(relative, 'host-platforms')
        self.assertIn(
            '**%s** are the supported host operating systems; %s are not.'
            % (_and_join(self.supported), _and_join(sorted(self.retired))),
            claim,
            f'{relative} does not state the matrix: it should name '
            f'{_and_join(self.supported)} as supported and '
            f'{_and_join(sorted(self.retired))} as not')

    def test_the_documented_floor_is_the_declared_floor(self):
        # Both pages state the floor in prose. A page which states a
        # different one is the original defect: python_versions.md said 3.9
        # while the package declared 3.11.
        for relative in (
                os.path.join('docs', 'operator_guide', 'installation.md'),
                os.path.join('docs', 'operator_guide', 'python_versions.md')):
            stated = sorted(set(_PYTHON.findall(
                self._region(relative, 'python-floor'))))
            self.assertEqual(
                [self.floor], stated,
                f'{relative} should state the declared floor of {self.floor} '
                f'and no other python version where it discusses the floor, '
                f'found {stated}')

    def test_the_functional_lanes_deploy_the_matrix(self):
        with open(os.path.join(self.root, LANES_RELATIVE)) as f:
            workflow = f.read()

        requested = set(_BASE_IMAGE.findall(workflow))
        self.assertTrue(
            requested,
            f'{LANES_RELATIVE} requests no under-cloud image this test can '
            'read; the base_image syntax has changed')

        labels = {p['ci_image_label'] for p in self.matrix['platforms']}
        self.assertEqual(
            set(), requested - labels,
            f'{LANES_RELATIVE} deploys onto an image the support matrix does '
            f'not list: {sorted(requested - labels)}. Either the platform is '
            'supported and belongs in the matrix, or the lane should not be '
            'testing it.')
        self.assertEqual(
            set(), labels - requested,
            f'The support matrix claims a platform no lane in '
            f'{LANES_RELATIVE} deploys onto: {sorted(labels - requested)}. An '
            'untested platform is a claim rather than a promise.')
