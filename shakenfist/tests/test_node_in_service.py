# Copyright 2026 Michael Still and contributors
#
# One definition of "this node is in service", and the map which answers
# that question for a caller holding a node's mesh IP rather than its name.
#
# Issue 5360: the blob replicator, the fetch path and the transfer
# accounting each spelled "a node whose copy counts" differently -- a
# denylist of the inactive states in one, an equality test against created
# in another -- and one of them compared a mesh IP against Node objects, so
# it excluded nothing at all.

from unittest import mock

from shakenfist.node import Node
from shakenfist import node as node_module
from shakenfist.schema.node_data import NodeData
from shakenfist.schema.object_state import State
from shakenfist.tests import base


TEST_UUID_STR = '12345678-1234-4321-8234-123456789012'
TEST_FQDN = 'node1.example.com'
TEST_IP = '10.0.0.1'


class NodeInServiceTestCase(base.ShakenFistTestCase):
    """One definition of "this node is in service".

    The blob replicator, the fetch path and the transfer accounting all ask
    this question, and each used to spell it differently -- a denylist of
    the inactive states in one place and an equality test against created in
    another. The states which are in neither ACTIVE_STATES nor
    INACTIVE_STATES are what makes the two spellings differ, so they are
    what these tests are about.
    """

    def _node(self, state):
        with mock.patch(
                'shakenfist.baseobject.get_minimum_object_version',
                return_value=Node.current_version), \
                mock.patch(
                    'shakenfist.mariadb.get_state',
                    return_value=State(value=state,
                                       update_time=1234567890.0)):
            n = Node(NodeData(
                uuid=TEST_UUID_STR, fqdn=TEST_FQDN, ip=TEST_IP,
                version=Node.current_version))
            return n.in_service

    def test_the_active_states_are_in_service(self):
        for state in sorted(Node.ACTIVE_STATES):
            self.assertIs(True, self._node(state), state)

    def test_the_inactive_states_are_not_in_service(self):
        for state in sorted(Node.INACTIVE_STATES):
            self.assertIs(False, self._node(state), state)

    def test_a_node_going_down_is_not_in_service(self):
        # In neither set, which is why asking for "not inactive" is not the
        # same question: a node whose daemons are stopping cannot serve a
        # transfer or hold a copy worth counting.
        for state in (Node.STATE_STOPPING, Node.STATE_STOPPED):
            self.assertIs(False, self._node(state), state)


class InServiceFqdnByMeshIpTestCase(base.ShakenFistTestCase):
    """blob_transfers names its client by mesh IP, so the IP is the key.

    The value is the node's FQDN because that is how a blob location names
    a node, and the caller is about to compare the two.
    """

    def _roster(self, nodes):
        out = []
        for fqdn, ip in nodes:
            n = mock.MagicMock()
            n.fqdn = fqdn
            n.ip = ip
            out.append(n)
        return out

    @mock.patch('shakenfist.node.Nodes')
    def test_the_active_roster_is_asked_for_its_names_by_ip(self, mock_nodes):
        mock_nodes.return_value = self._roster(
            [('sf-1', '10.0.0.1'), ('sf-2', '10.0.0.2')])

        self.assertEqual(
            {'10.0.0.1': 'sf-1', '10.0.0.2': 'sf-2'},
            node_module.in_service_fqdn_by_mesh_ip())
        mock_nodes.assert_called_once_with([], prefilter='active')

    @mock.patch('shakenfist.node.Nodes')
    def test_an_empty_cluster_answers_nothing(self, mock_nodes):
        # A map, not an iterator: the caller asks once per transfer, and an
        # iterator answers only the first of them.
        mock_nodes.return_value = []
        self.assertEqual({}, node_module.in_service_fqdn_by_mesh_ip())
