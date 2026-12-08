# Copyright 2026 Michael Still and contributors

"""Hold the OpenStack comparison matrix to what the tree really does.

Issue #5228: `docs/features.md` listed guest agents against "No plans"
on the same page whose introduction cites guest agents as something
Shaken Fist has and OpenStack does not, and listed distributed etcd as
the current persistence and locking store years after `shakenfist/
etcd.py` was deleted. Nobody noticed because the matrix is prose: no
page links to it for a fact, so neither the link checker nor a review
scoped to a diff has any reason to read it, and the change which
falsified a row is always somewhere else entirely.

That is the same shape as any other number copied into prose, so the
answer is the same one: derive it. A row which claims a feature the
tree does not have, or denies one it does, is a test failure here
rather than something a reader finds for us.

Every name in PROOF_OF_IMPLEMENTATION, RETIRED and CLAIMED must be
found in the matrix. A key which stops matching -- the row renamed,
deleted, or the table restructured -- fails rather than passing
vacuously, which is the worst outcome a consistency check can have.
"""

import os
import re

from shakenfist.tests import base


#: The matrix's header, which identifies the table among the several on
#: the page. Compared after whitespace is collapsed.
_HEADER = ('Feature', 'Implemented', 'Planned', 'Not Planned')

#: A feature the tree demonstrably has, and the file which demonstrates
#: it: a path under `shakenfist/`, and optionally a string that file
#: must contain. Each of these rows must sit in the `Implemented`
#: column, because the proof is right here in the repository.
PROOF_OF_IMPLEMENTATION = {
    # The side channel daemon is the hypervisor half of the in-guest
    # agent protocol; without it an agent operation is never dispatched.
    'Guest agents': (os.path.join('daemons', 'sidechannel', 'main.py'), None),
    # A namespace capacity claim is a quota: a ceiling on the placement
    # capacity one namespace may hold at once, enforced at admission.
    'Quotas': ('namespace_claim.py', None),
    # Affinity is how a caller expresses "together" or "apart", which is
    # what an OpenStack server group is for.
    'Server groups': ('scheduler.py', 'affinity'),
    # Identity tokens from an external OIDC issuer, exchanged for scoped
    # namespace keys.
    'Federated identity from an external OIDC issuer': (
        'federation.py', None),
}

#: A technology the matrix mentions whose module is gone, and the path
#: whose absence says so. While the path is missing, every row naming it
#: must have its feature struck through -- the convention this page
#: already uses for persistence in MySQL -- so a reader cannot take a
#: retired component for a current one.
RETIRED = {
    'etcd': 'etcd.py',
}

#: The reverse direction: a technology the tree does use, which the
#: matrix must name in its `Implemented` column while the path exists.
#: Deleting the etcd row would otherwise have satisfied RETIRED while
#: leaving the page silent about what replaced it.
CLAIMED = {
    'MariaDB': 'mariadb.py',
}

#: An `Implemented` cell opens with the release the feature arrived in.
#: Anything after that is a note, as the server tags row has always had.
_VERSION = re.compile(r'^v\d+\.\d+\b')


def _source_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def _features_path():
    return os.path.join(_source_root(), 'docs', 'features.md')


def _cells(line):
    """The cells of a markdown table row, or None if it is not one."""
    stripped = line.strip()
    if not stripped.startswith('|') or not stripped.endswith('|'):
        return None
    return [c.strip() for c in stripped[1:-1].split('|')]


def _matrix_rows():
    """Every data row of the comparison matrix, as (line number, cells).

    The separator row is dropped, the header is not returned, and the
    table ends at the first line which is not a table row.
    """
    rows = []
    in_table = False
    with open(_features_path()) as f:
        for number, line in enumerate(f, start=1):
            cells = _cells(line)
            if cells is None:
                if in_table:
                    break
                continue

            if not in_table:
                if tuple(cells) == _HEADER:
                    in_table = True
                continue

            if set(''.join(cells)) <= set('-: '):
                continue
            rows.append((number, cells))
    return rows


def _feature(cells):
    """A row's feature name, with any strikethrough markers removed."""
    return cells[0].strip('~').strip()


def _struck_through(cells):
    return cells[0].startswith('~~') and cells[0].endswith('~~')


class FeatureMatrixTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.rows = _matrix_rows()

    def test_the_matrix_is_where_this_test_expects_it(self):
        # Everything below is a statement about rows, so an empty or
        # truncated parse would pass all of it.
        self.assertGreater(
            len(self.rows), 30,
            'the comparison matrix in docs/features.md has moved or been '
            'restructured; this test is no longer reading it')

    def test_every_row_has_four_cells(self):
        # A row short of a cell renders as a row whose later columns
        # silently shift left, which is how "we call them metadata"
        # spent years sitting in a column of its own.
        for number, cells in self.rows:
            self.assertEqual(
                len(_HEADER), len(cells),
                f'docs/features.md:{number} has {len(cells)} cells rather '
                f'than {len(_HEADER)}: {cells}')

    def test_each_row_claims_exactly_one_status(self):
        for number, cells in self.rows:
            filled = [c for c in cells[1:] if c]
            self.assertEqual(
                1, len(filled),
                f'docs/features.md:{number} ({_feature(cells)}) fills '
                f'{len(filled)} of the three status columns; a feature is '
                'implemented, planned, or not planned, and exactly one of '
                'those is true at a time')

    def test_an_unplanned_row_says_only_that(self):
        for number, cells in self.rows:
            if not cells[3]:
                continue
            self.assertEqual(
                'No plans', cells[3],
                f'docs/features.md:{number} ({_feature(cells)}) writes '
                f'{cells[3]!r} in the Not Planned column; the reason a '
                'feature is not planned belongs in prose, not in a cell '
                'nobody can grep')

    def test_an_implemented_row_names_the_release(self):
        for number, cells in self.rows:
            if not cells[1]:
                continue
            self.assertRegex(
                cells[1], _VERSION,
                f'docs/features.md:{number} ({_feature(cells)}) is '
                'implemented but does not open with the release it arrived '
                'in, which is what this matrix is for')

    def test_a_feature_the_tree_has_is_not_denied(self):
        by_feature = {}
        for number, cells in self.rows:
            by_feature.setdefault(_feature(cells), []).append((number, cells))

        for feature, (relative, needle) in PROOF_OF_IMPLEMENTATION.items():
            matches = by_feature.get(feature, [])
            self.assertEqual(
                1, len(matches),
                f'docs/features.md should have exactly one {feature!r} row, '
                f'found {len(matches)}; either the row was renamed or this '
                'test needs to follow it')

            path = os.path.join(_source_root(), 'shakenfist', relative)
            self.assertTrue(
                os.path.exists(path),
                f'shakenfist/{relative} is gone, so it no longer proves '
                f'{feature!r}; find what does, or strike the row through')
            if needle:
                with open(path) as f:
                    self.assertIn(
                        needle, f.read(),
                        f'shakenfist/{relative} no longer mentions '
                        f'{needle!r}, so it no longer proves {feature!r}')

            number, cells = matches[0]
            self.assertTrue(
                cells[1],
                f'docs/features.md:{number} says {feature!r} is not '
                f'implemented, but shakenfist/{relative} implements it')

    def test_a_retired_technology_is_struck_through(self):
        for needle, relative in RETIRED.items():
            path = os.path.join(_source_root(), 'shakenfist', relative)
            self.assertFalse(
                os.path.exists(path),
                f'shakenfist/{relative} is back, so {needle} is not retired '
                'and this entry should move to CLAIMED')

            naming = [(number, cells) for number, cells in self.rows
                      if needle.lower() in _feature(cells).lower()]
            self.assertTrue(
                naming,
                f'no row of the matrix names {needle} any more; drop it from '
                'RETIRED rather than leaving an assertion about nothing')

            for number, cells in naming:
                self.assertTrue(
                    _struck_through(cells),
                    f'docs/features.md:{number} presents {needle} as a '
                    'current feature, but shakenfist/'
                    f'{relative} does not exist; strike the feature through '
                    'and say which release removed it')

    def test_what_replaced_it_is_claimed(self):
        for needle, relative in CLAIMED.items():
            self.assertTrue(
                os.path.exists(
                    os.path.join(_source_root(), 'shakenfist', relative)),
                f'shakenfist/{relative} is gone; {needle} belongs in '
                'RETIRED now, not CLAIMED')

            claiming = [
                number for number, cells in self.rows
                if cells[1] and needle.lower() in _feature(cells).lower()]
            self.assertTrue(
                claiming,
                f'the matrix does not name {needle} as implemented, so a '
                'reader is left with whatever it replaced')
