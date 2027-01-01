# Copyright 2026 Michael Still and contributors
from shakenfist_ci import base
from shakenfist_ci import node_locks


class TestNodeLockHolders(node_locks.NodeLockHolderTestsMixin,
                          base.BaseTestCase):
    """The abandoned node lock assertion, on one node.

    This is in the smoke suite because it needs only host access to a
    node running sf-nodelock, which the single machine topology has, and
    because the cluster suite runs for the first time in the merge queue.

    The test body lives in NodeLockHolderTestsMixin; the cluster suite
    subclasses it too.
    """
