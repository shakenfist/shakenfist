# Copyright 2026 Michael Still and contributors

"""Tests for shakenfist/tests/tools/tracked_files.py.

The guards which use it fail the build on a string in a file, so what
they read is the whole of what they assert. Two mistakes are available:
reading generated output, which is the false alarm issue 5418 reported,
and reading too little, which is a guard that cannot fail at all. Each
case below is one or the other.
"""

import os
import shutil
import tempfile

import fixtures

from shakenfist.tests import base
from shakenfist.tests.tools import tracked_files


class TrackedFilesTestCase(base.ShakenFistTestCase):
    def _tempdir(self, prefix='sf-tracked-'):
        root = tempfile.mkdtemp(prefix=prefix)
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return root

    def test_a_gitignored_file_is_not_listed(self):
        """`.gitignore` is the only authority on what is generated.

        A developer's build output is whatever they last ran, so a
        hand-kept directory list cannot be right for long -- `site/`
        arrived with `tox -edocs` and broke a guard which had never
        heard of it.
        """
        root = tracked_files.make_checkout(self._tempdir(), {
            '.gitignore': 'site/\nbuilt.log\n',
            'daemon.py': 'pass\n',
            os.path.join('site', 'index.html'): '<html>\n',
            'built.log': 'output\n',
        })

        self.assertEqual(['.gitignore', 'daemon.py'],
                         tracked_files.tracked_files(root))

    def test_an_untracked_file_is_listed(self):
        """The phrase a guard must catch is in a file not yet added.

        Were the listing the index alone, a guard would pass on the
        change which introduced a finding and fail on whatever landed
        after it.
        """
        root = tracked_files.make_checkout(self._tempdir(), {'kept.py': 'a\n'})
        with open(os.path.join(root, 'new.py'), 'w') as f:
            f.write('b\n')

        self.assertEqual(['kept.py', 'new.py'],
                         tracked_files.tracked_files(root))

    def test_a_tracked_path_which_is_not_a_file_is_dropped(self):
        """The index names paths the working tree no longer has.

        A deleted file is still cached, and a symlink resolves
        somewhere a guard has no business reading -- either would be an
        open() the caller has to defend against instead.
        """
        root = tracked_files.make_checkout(self._tempdir(), {
            'present.py': 'a\n',
            'deleted.py': 'b\n',
        })
        os.unlink(os.path.join(root, 'deleted.py'))
        os.symlink('present.py', os.path.join(root, 'link.py'))

        self.assertEqual(['present.py'], tracked_files.tracked_files(root))

    def test_an_untracked_directory_can_still_be_skipped(self):
        """`node_modules` is listed file by file and is nobody's source.

        Nothing ignores it, so git offers it; the caller's skip list is
        what declines it, and that list has to apply to the listing and
        not only to the fallback walk.
        """
        root = tracked_files.make_checkout(self._tempdir(), {'own.py': 'a\n'})
        vendored = os.path.join(root, 'node_modules', 'mermaid')
        os.makedirs(vendored)
        with open(os.path.join(vendored, 'index.js'), 'w') as f:
            f.write('module.exports = {}\n')

        self.assertEqual(
            ['own.py'],
            tracked_files.tracked_files(root, {'node_modules'}))

    def test_a_root_which_is_not_a_checkout_is_walked(self):
        """A tempdir built by a test is still a tree to scan.

        The fallback is for a root git has nothing to say about, which
        is every guard's own fixtures. Forced here rather than relied
        on from a tempdir's location, because a tempdir inside a
        checkout is a checkout.
        """
        root = self._tempdir()
        nested = os.path.join(root, 'deploy', 'roles')
        os.makedirs(nested)
        for path in (os.path.join(root, 'top.py'),
                     os.path.join(nested, 'vars.yaml')):
            with open(path, 'w') as f:
                f.write('a\n')
        skipped = os.path.join(root, '.tox', 'py3')
        os.makedirs(skipped)
        with open(os.path.join(skipped, 'vendored.py'), 'w') as f:
            f.write('a\n')

        self.useFixture(fixtures.MonkeyPatch(
            'shakenfist.tests.tools.tracked_files._git_listing',
            lambda root: None))

        self.assertEqual(
            [os.path.join('deploy', 'roles', 'vars.yaml'), 'top.py'],
            tracked_files.tracked_files(root, {'.tox'}))

    def test_the_listing_is_empty_where_git_says_nothing(self):
        """An empty listing is a result, and the callers assert a floor.

        git reports a checkout with nothing in it as one empty string,
        which must not become a finding about the root directory
        itself.
        """
        root = tracked_files.make_checkout(self._tempdir(), {})

        self.assertEqual([], tracked_files.tracked_files(root))
