# Copyright 2026 Michael Still and contributors
"""A node lock whose holder has exited is released, on a real node.

This needs host access to a node running sf-nodelock, which every
topology has -- on the single machine topology the one node is that node
-- so it lives here rather than in a suite directory, and both suites
subclass it. stestr discovers tests per directory and the two suites are
disjoint, so a test defined only in ``cluster_ci_tests/`` runs for the
first time in the merge queue.
"""

from shakenfist_utilities import random as sf_random
from testtools import content


# The interpreter Shaken Fist is installed into on a node. The system
# python3 has no shakenfist to import.
SF_VENV_PYTHON = '/srv/shakenfist/venv/bin/python3'

# A probe which abandons a node lock exactly as sf-queues does: the
# worker holding it is a daemon thread, the process exits, and no unlock
# is ever sent. Before it goes it proves the lock really is exclusive, by
# asking for the same key again with a second handle and a short bound --
# otherwise the acquire which follows the abandonment could pass on a key
# that was never held.
#
# The body is a function rather than module level because NodeLock reads
# its caller three frames up, and a bare ``-c`` script has no such frame.
ABANDON_PROBE = """
import os
import sys

from shakenfist.exceptions import NodeLockTimeout
from shakenfist.util.concurrency import NodeLock


def main():
    key = sys.argv[1]
    NodeLock(key).__enter__()
    print('held=yes')

    try:
        NodeLock(key, timeout=2).__enter__()
        print('contend=granted')
    except NodeLockTimeout:
        print('contend=denied')

    sys.stdout.flush()
    os._exit(0)


main()
"""

# A probe which takes the same key and releases it properly. Before the
# fix for issue 5491 this waited forever on the abandoned lock above; the
# bound here is what turns that into a failing assertion rather than a
# hung job.
ACQUIRE_PROBE = """
import sys

from shakenfist.exceptions import NodeLockTimeout
from shakenfist.util.concurrency import NodeLock


def main():
    key = sys.argv[1]
    try:
        with NodeLock(key, timeout=30):
            print('acquire=granted')
    except NodeLockTimeout:
        print('acquire=timeout')


main()
"""


class NodeLockHolderTestsMixin:
    """sf-nodelock releases a lock whose holder has exited.

    A node lock has no lease, so nothing but its holder's own unlock used
    to end one -- and an sf-queues worker abandoned at shutdown never
    sends it. One such worker left ``blob-<uuid>-transfer`` held on sfcbr
    and every later fetch of that blob on that node waited on it forever,
    a worker slot each, until the pool filled and the node stopped
    dequeuing anything at all (issue 5491). Restarting sf-queues did not
    help, because the replacement blocked on the same key.

    Mix into a ``base.BaseTestCase`` subclass in a suite directory.
    """

    def _nodelock_probe(self, node, script, key):
        out, err = self._node_exec(
            node, [SF_VENV_PYTHON, '-c', script, key], sudo=True)
        self.addDetail('probe stdout', content.text_content(out))
        self.addDetail('probe stderr', content.text_content(err))
        return out

    def test_abandoned_lock_is_released_to_the_next_requester(self):
        nodes = self._get_cluster_nodes()
        if not nodes:
            self.skipTest('No nodes reported by the API')
        node = nodes[0]
        self._require_node_exec(node)
        self._require_node_sudo(node)

        # A key of this test's own. Reaping is per-lock and only ever
        # happens on a request for the key, so nothing a real caller
        # holds is touched by this.
        key = 'ci-abandoned-holder-%s' % sf_random.random_id()

        out = self._nodelock_probe(node, ABANDON_PROBE, key)
        self.assertIn(
            'held=yes', out,
            'The probe did not acquire %s on %s' % (key, node.get('name')))
        self.assertIn(
            'contend=denied', out,
            'sf-nodelock on %s granted %s to a second requester while the '
            'first still held it, so the acquire below proves nothing'
            % (node.get('name'), key))

        out = self._nodelock_probe(node, ACQUIRE_PROBE, key)
        self.assertIn(
            'acquire=granted', out,
            'sf-nodelock on %s would not grant %s after its holder exited '
            'without unlocking. That is the wedge in issue 5491: every '
            'later requester for the key waits forever.'
            % (node.get('name'), key))
