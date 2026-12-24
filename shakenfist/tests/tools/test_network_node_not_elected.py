# Copyright 2019 Michael Still and contributors
"""Nothing in this repository calls the network node elected.

The cluster maintainer and the `sf-database` leader really are elected:
they acquire a cluster lock, and when the holder goes away a candidate
takes the role over. The network node does neither. `node_is_network_node`
in the deployment becomes ``config.NODE_IS_NETWORK_NODE`` at process start
and nothing reassigns it, so with the role unfilled the ``networknode-*``
queues are drained by nobody rather than drained somewhere else -- which is
operator-visible, because a network delete enqueued in the meantime keeps
its namespace refusing its own delete until an operator fills the role and
restarts ``sf-net`` there.

That makes "the elected network node" worse than loose. A reader who has
seen the word used literally a few files away concludes a replacement gets
chosen, and plans for a failover which does not exist. Eighteen non-test
comments said it, against one page which says the opposite, which is the
same fact stated two ways (issue 5332).

The guard is a text scan rather than a review convention because the
phrase spreads by copy: each of the eighteen was written by somebody
reading a sibling comment. It matches on proximity, not on an exact
string, so a reworded "drained by the network node, which is elected per
cluster" is caught too, and it normalises whitespace first so a phrase
wrapped across two comment lines is one phrase to the regex -- nine of the
eighteen were wrapped.

Saying that the role is *not* elected is the point of the exercise, so a
negated match is accepted. That is the only allowlist, and it is a
property of the sentence rather than a list of files, so it cannot go
stale.

``docs/plans/`` is out of scope: a plan is a record of what was planned
and what was found, including the audit which filed issue 5332 and quoted
the wording it was filing. ``docs/components/`` is an automated import of
the sibling repositories' documentation -- a finding there is fixed at the
source.

The files read are the ones git would show, not the ones on disk, which
is why ``tracked_files`` exists -- see that module for what built
documentation did to this guard (issue 5418).
"""

import os
import re
import shutil
import tempfile

from shakenfist.tests import base
from shakenfist.tests.tools import tracked_files


# ``network node``, ``network-node`` and ``networknode`` are the same
# role in prose, and the last is also the literal queue target, which is
# where "one elected worker drains that queue" came from.
_ROLE = r'network[ -]?node'

# Proximity, not an exact phrase. A sentence or clause boundary ends the
# window, because the two roles get named side by side: "... the script
# host or the network node. Election is first-acquire-wins ..." and
# "Maintainer ... is the script host or network node; forcing
# re-election" in nodelifecycletests.sh are both about the maintainer's
# election, and both are correct.
CLAIMS_ELECTION_RES = [
    re.compile(r'\belect\w*[^.;]{0,40}?' + _ROLE, re.IGNORECASE),
    re.compile(_ROLE + r'[^.;]{0,40}?\belect\w*', re.IGNORECASE),
]

# A denial of the election is the fact this guard exists to protect, so
# it is not a finding. Checked against the matched span only -- a denial
# elsewhere in the file says nothing about this sentence.
DENIES_ELECTION_RE = re.compile(
    r'\b(not|never|nothing|no|neither)\b[^.]{0,20}?\belect', re.IGNORECASE)

# Not the source tree, and not something git is asked about: an
# untracked directory nobody ignored, or any directory at all when the
# root is not a checkout. Mirrors test_no_committed_credentials.py,
# which reads the same tree for the same reason.
SKIP_DIRECTORIES = {'.git', '.tox', '.eggs', '__pycache__', 'node_modules',
                    '.mypy_cache', '.pytest_cache', 'build', 'dist',
                    '.venv', 'venv', 'env', 'cover', '.stestr'}

# Relative paths, from the repository root, which are out of scope. See
# the module docstring for why each one is.
SKIP_PATHS = {
    os.path.join('docs', 'plans'),
    os.path.join('docs', 'components'),
    os.path.join('shakenfist', 'tests', 'tools', 'test_network_node_not_elected.py'),
}

# A line's own comment marker, which is noise in the middle of a wrapped
# sentence. ``#:`` is Sphinx's attribute-comment form, used by
# tools/queue_tooling.py.
LEADING_COMMENT_MARKER_RE = re.compile(r'^\s*(#:|#|//)')

SKIP_SUFFIXES = ('.tgz', '.gz', '.qcow2', '.img', '.png', '.jpg', '.gif',
                 '.ico', '.pyc', '.so', '.woff', '.woff2', '.ttf', '.svg')

# The tree held about 1500 text files when this was written. The floor is
# a long way below that: its job is to catch a walk which found nothing,
# not to track the file count.
MINIMUM_FILES_SCANNED = 400


def repository_root():
    """The top of the working tree, found from this file's location."""
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))


def normalise(text):
    """Collapse whitespace, and say which line each character came from.

    Returns (normalised text, line number per character). A comment
    wrapped across two lines is one sentence to a reader and has to be
    one string to the regex, but the finding still has to name a line.

    A continuation line's own comment marker is dropped, because
    otherwise "the elected network" / "# node" is not the phrase
    "elected network node" to any regex -- which is how four sites
    survived the grep that found the other fourteen. A phrase wrapped
    across two adjacent string literals still is not matched; nothing in
    the tree does that today, and inventing a Python-aware scan to catch
    a case which does not exist is not worth the false positives it would
    bring.
    """
    out = []
    lines = []
    for number, raw in enumerate(text.split('\n'), start=1):
        for char in LEADING_COMMENT_MARKER_RE.sub('', raw):
            if char.isspace():
                if out and out[-1] != ' ':
                    out.append(' ')
                    lines.append(number)
                continue
            out.append(char)
            lines.append(number)
        if out and out[-1] != ' ':
            out.append(' ')
            lines.append(number)
    while out and out[-1] == ' ':
        out.pop()
        lines.pop()
    return ''.join(out), lines


def scan_text(text):
    """Every claim of an election in one string, as (line, phrase)."""
    normalised, lines = normalise(text)
    found = []
    for pattern in CLAIMS_ELECTION_RES:
        for match in pattern.finditer(normalised):
            if DENIES_ELECTION_RE.search(match.group(0)):
                continue
            found.append((lines[match.start()], match.group(0)))
    return sorted(set(found))


def scan_file(path):
    """Every claim of an election in one file, as (line, phrase)."""
    if path.endswith(SKIP_SUFFIXES):
        return []

    try:
        with open(path, encoding='utf-8') as f:
            return scan_text(f.read())
    except (UnicodeDecodeError, OSError):
        # Binary, or unreadable. Neither is somewhere a comment hides.
        return []


def scan_tree(root):
    """Every claim of an election under root, and how many files were read.

    Returns (findings, files scanned), where a finding is
    (relative path, line number, phrase). The count is returned so the
    caller can prove the scan read something.
    """
    found = []
    scanned = 0
    for relative in tracked_files.tracked_files(root, SKIP_DIRECTORIES):
        if any(relative == skip or relative.startswith(skip + os.sep)
               for skip in SKIP_PATHS):
            continue
        if relative.endswith(SKIP_SUFFIXES):
            continue
        scanned += 1
        for number, phrase in scan_file(os.path.join(root, relative)):
            found.append((relative, number, phrase))
    return found, scanned


class NetworkNodeIsNotElectedTestCase(base.ShakenFistTestCase):
    def _tempfile(self, name, content):
        tmp = tempfile.mkdtemp(prefix='sf-elected-scan-')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = os.path.join(tmp, name)
        with open(path, 'w') as f:
            f.write(content)
        return path

    def test_the_scanner_finds_the_phrase(self):
        """The positive control.

        Without it a scanner which matched nothing -- a broken regex, a
        walk which skipped everything -- would report a clean tree
        forever.
        """
        path = self._tempfile(
            'plausible.py',
            '# The queue is drained on the elected network node.\n')

        self.assertEqual([(1, 'elected network node')], scan_file(path))

    def test_the_scanner_finds_a_wrapped_phrase(self):
        """Nine of the eighteen were wrapped across two comment lines.

        A line-at-a-time scan saw none of those while reporting on the
        other nine, which is the shape of a guard that looks like it
        passes.
        """
        path = self._tempfile(
            'wrapped.py',
            '        # Drained only by the elected network\n'
            '        # node, so emit the metrics there.\n')

        found = scan_file(path)
        self.assertEqual(1, len(found))
        self.assertEqual(1, found[0][0])

    def test_the_scanner_finds_the_queue_wording(self):
        """"One elected worker drains that queue" is the same claim.

        It names the queue rather than the role, which is how two of the
        eighteen escaped a search for the exact phrase.
        """
        path = self._tempfile(
            'queue.py',
            '# A networknode enqueue qualifies because one elected\n'
            '# worker drains that queue.\n')

        self.assertEqual(1, len(scan_file(path)))

    def test_the_scanner_accepts_a_denial(self):
        """Saying the role is not elected has to stay writable.

        This file, `gotchas.md`, `state_machine.md` and the dispatcher
        page all say it, and a guard which failed on them would be
        self-defeating.
        """
        path = self._tempfile(
            'denial.md',
            'Unlike the cluster maintainer, the network node is not\n'
            'elected: nothing elects a replacement for it.\n')

        self.assertEqual([], scan_file(path))

    def test_the_scanner_accepts_an_election_in_another_clause(self):
        """A sentence or clause boundary ends the window.

        `nodelifecycletests.sh` names the network node as an ineligible
        maintainer candidate and then, in the next clause, forces the
        maintainer's election. Both halves are correct, in both of the
        places it does this.
        """
        sentence = self._tempfile(
            'lifecycle.sh',
            '# host or the network node. Election is first-acquire-wins\n'
            '# on a cluster lock.\n')
        clause = self._tempfile(
            'lifecycle-log.sh',
            'log "Maintainer is the script host or network node; '
            'forcing re-election"\n')

        self.assertEqual([], scan_file(sentence))
        self.assertEqual([], scan_file(clause))

    def _checkout(self, files):
        """A git checkout holding files, as {relative path: content}."""
        root = tempfile.mkdtemp(prefix='sf-elected-tree-')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return tracked_files.make_checkout(root, files)

    def test_the_scan_passes_over_built_documentation(self):
        """`tox -edocs` writes 223 MB of rendered HTML to `site/`.

        mkdocs wraps a heading anchor around the prose, so the page
        which *denies* the election renders as `elected">The network
        node` -- and the guard failed on it, which made the suite pass
        only while nobody had built the documentation (issue 5418).
        """
        root = self._checkout({
            '.gitignore': '/site\n',
            'docs/gotchas.md': 'The network node is not elected.\n',
            os.path.join('site', 'gotchas', 'index.html'):
                '<h2 id="the-network-node-is-configured-not-'
                'elected">The network node is configured</h2>\n',
        })

        findings, scanned = scan_tree(root)

        self.assertEqual([], findings)
        self.assertEqual(2, scanned)

    def test_the_scan_reads_a_file_which_is_not_committed_yet(self):
        """An unstaged new file is where the phrase is about to be written.

        `git ls-files --others --exclude-standard` is asked for rather
        than the index alone for this: a guard which only saw tracked
        files would pass on the change introducing the phrase and fail
        on the one after it.
        """
        root = self._checkout({'.gitignore': '/site\n'})
        with open(os.path.join(root, 'new_daemon.py'), 'w') as f:
            f.write('# Drained on the elected network node.\n')

        findings, _ = scan_tree(root)

        self.assertEqual([('new_daemon.py', 1, 'elected network node')],
                         findings)

    def test_nothing_in_the_tree_claims_an_election(self):
        findings, scanned = scan_tree(repository_root())

        self.assertGreater(
            scanned, MINIMUM_FILES_SCANNED,
            'The scan read %d files, which is too few to have covered the '
            'source tree, so a clean result means nothing.' % scanned)

        self.assertEqual(
            [], findings,
            'The network node is configured, not elected -- '
            'config.NODE_IS_NETWORK_NODE is read at process start and '
            'nothing reassigns it. Say "the network node", or "the node '
            'configured as the network node". See '
            'docs/developer_guide/gotchas.md. Found: %s'
            % '; '.join('%s:%d: %s' % f for f in findings))
