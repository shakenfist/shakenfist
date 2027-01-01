# Copyright 2026 Michael Still and contributors
from shakenfist_ci import base
from shakenfist_ci import node_locks


class TestNodeLockHolders(node_locks.NodeLockHolderTestsMixin,
                          base.BaseTestCase):
    """The abandoned node lock assertion, on a multi-node cluster.

    The smoke suite runs the same body on one node. Here the chosen node
    is usually not the one the suite is running on, so the probe reaches
    sf-nodelock over the management mesh.
    """
