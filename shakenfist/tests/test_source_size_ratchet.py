# Copyright 2026 Michael Still and contributors

"""Tests for tools/source-size-ratchet.py, the source size ratchet.

The script is a byte for byte copy of the one in shakenfist/development's
templates/source-size-ratchet/, so it is not ours to change: a defect is
fixed there and the copies are resynced. What these tests pin is the
behaviour this copy must have after a resync, because a resync lands as a
diff nobody can read line by line and the detector decides what the hook
measures.

The comment pass is the half that moves. Its detector matches bytes at the
start of a line, so widening what counts as a comment line joins blocks
across a line it used to read as code, and narrowing it splits a block in
two. Both change the numbers a baseline holds for files nobody touched, so
each case here fixes one of its rules: a `////` ruler continues a block, a
`///` or `//!` doc comment does not, and a shebang is not a comment. The
length pass is pinned at its edges, where a file at its entry passes and one
line more fails.
"""

import os
import subprocess
import tempfile

from shakenfist.tests import base


def _script_path():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    return os.path.join(root, 'tools', 'source-size-ratchet.py')


SCRIPT = _script_path()

#: The script's own constants. Restated here rather than imported: tools/
#: is not a package, and a test which read the constant out of the script
#: would agree with it however it changed.
THRESHOLD = 1500
BLOCK_THRESHOLD = 15

GIT_ENV = {
    'GIT_AUTHOR_NAME': 'test',
    'GIT_AUTHOR_EMAIL': 'test@example.com',
    'GIT_COMMITTER_NAME': 'test',
    'GIT_COMMITTER_EMAIL': 'test@example.com',
    'GIT_CONFIG_GLOBAL': os.devnull,
    'GIT_CONFIG_NOSYSTEM': '1',
}


class SourceSizeRatchetTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self._tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tempdir.cleanup)
        self.repo = self._tempdir.name
        self.git('init', '-q', '-b', 'main')

    def git(self, *args):
        env = dict(os.environ)
        env.update(GIT_ENV)
        return subprocess.run(
            ['git', *args], cwd=self.repo, env=env, check=True,
            capture_output=True, text=True).stdout.strip()

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)
        self.git('add', '-A')

    def run_ratchet(self, *args):
        """Run the ratchet over the temporary tree; returns (stdout, stderr, status)."""
        env = dict(os.environ)
        env.update(GIT_ENV)
        proc = subprocess.run(
            ['python3', '-I', SCRIPT, *args], cwd=self.repo, env=env,
            capture_output=True, text=True, timeout=120)
        return proc.stdout, proc.stderr, proc.returncode

    def blocks(self):
        """The oversize comment blocks --report lists, as [(path, line, length)]."""
        out, err, status = self.run_ratchet('--report')
        self.assertEqual(0, status, f'--report failed: {err}')
        found = []
        for line in out.splitlines():
            where, length = line.rsplit(' ', 1)
            path, number = where.rsplit(':', 1)
            found.append((path, int(number), int(length)))
        return found

    def test_ruler_continues_a_comment_block(self):
        """A `////` ruler is a comment line, so it does not split the block around it."""
        self.write('src/lib.rs', ''.join(
            ['// above %d\n' % i for i in range(10)]
            + ['////////////////\n']
            + ['// below %d\n' % i for i in range(10)]))
        self.assertEqual([('src/lib.rs', 1, 21)], self.blocks())

    def test_doc_comments_split_a_comment_block(self):
        """`///` and `//!` are doc comments, so they are not comment lines here."""
        for marker in ('/// api documentation\n', '//! module documentation\n'):
            self.write('src/lib.rs', ''.join(
                ['// above %d\n' % i for i in range(20)]
                + [marker]
                + ['// below %d\n' % i for i in range(20)]))
            self.assertEqual(
                [('src/lib.rs', 1, 20), ('src/lib.rs', 22, 20)],
                sorted(self.blocks(), key=lambda block: block[1]),
                f'{marker.strip()} did not split the block')

    def test_shebang_is_not_a_comment(self):
        """A first line beginning `#!` is a shebang, so the block starts below it."""
        self.write('tools/thing.sh', '#!/bin/bash\n' + ''.join(
            '# step %d\n' % i for i in range(BLOCK_THRESHOLD + 1)))
        self.assertEqual(
            [('tools/thing.sh', 2, BLOCK_THRESHOLD + 1)], self.blocks())

    def test_a_block_at_the_threshold_is_not_oversize(self):
        """BLOCK_THRESHOLD lines is the longest a block may be without an entry."""
        self.write('src/lib.rs', ''.join(
            '// note %d\n' % i for i in range(BLOCK_THRESHOLD)))
        self.assertEqual([], self.blocks())

    def test_a_file_at_its_entry_passes_and_one_line_more_fails(self):
        """The length pass fails a file longer than its baseline entry, and only then."""
        length = THRESHOLD + 10
        self.write('src/long.py', ''.join('x = %d\n' % i for i in range(length)))
        self.write('tools/source-size-baseline', '%d src/long.py\n' % length)
        out, err, status = self.run_ratchet()
        self.assertEqual(0, status, f'a file at its entry failed: {out} {err}')

        self.write('src/long.py', ''.join('x = %d\n' % i for i in range(length + 1)))
        out, err, status = self.run_ratchet()
        self.assertEqual(1, status, f'a file past its entry passed: {out} {err}')
        self.assertIn('src/long.py', out)

    def test_a_new_file_over_the_threshold_fails(self):
        """A file crossing the threshold with no entry fails, baseline or no baseline."""
        self.write('src/new.py', ''.join('x = %d\n' % i for i in range(THRESHOLD + 1)))
        out, err, status = self.run_ratchet()
        self.assertEqual(1, status, f'an unlisted long file passed: {out} {err}')
        self.assertIn('src/new.py', out)

    def test_a_tool_failure_is_not_a_size_violation(self):
        """Outside a git repository the tool failed, which is exit 2 and never exit 1."""
        with tempfile.TemporaryDirectory() as outside:
            env = dict(os.environ)
            env.update(GIT_ENV)
            env['GIT_CEILING_DIRECTORIES'] = outside
            proc = subprocess.run(
                ['python3', '-I', SCRIPT], cwd=outside, env=env,
                capture_output=True, text=True, timeout=120)
        self.assertEqual(2, proc.returncode, f'{proc.stdout} {proc.stderr}')
