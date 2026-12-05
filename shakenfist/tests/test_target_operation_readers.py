# Copyright 2026 Michael Still and contributors
#
# A declared cluster operation target can be asked about its targets.
#
# enqueue_cluster_operation() writes a cluster_operation_targets row for
# every target a schema declares, but every by-target reader --
# has_pending_cluster_operation(), latest_cluster_operation(),
# get_cluster_operations(), cluster_operation_views(),
# pending_cluster_operation_dependencies() -- lives on
# DatabaseBackedObjectWithOperations. A declared target type whose class
# derives from the plain DatabaseBackedObject therefore has rows written
# about it which it cannot be asked about, and the first caller to ask
# gets AttributeError rather than an answer (issue 5190, and issue 5182
# where the blob reapers' guard hit exactly that).
#
# interface and agentoperation were the two remaining such types.
# NetworkInterface is declared a target by net_iface_op, net_iface_ip_op
# and node_inst_net_iface_op; AgentOperation by node_aop_op. These tests
# enqueue a real operation through the production schema model into
# sqlite copies of the cluster operation tables, build the real target
# object, and ask it every reader -- so a rebase back onto the plain base
# fails here rather than at some future caller.
#
# shakenfist/tests/schema/operations/test_target_fields.py pins the
# invariant for every declared target type; this file is the behaviour
# behind it for these two classes.

from uuid import uuid4

from shakenfist.baseobject import DatabaseBackedObjectWithOperations
from shakenfist.network.interface import NetworkInterface
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.operations.baseoperation import BaseOperation
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations import net_iface_ip_op
from shakenfist.schema.operations import node_aop_op
from shakenfist.tests import base
from shakenfist.tests.test_observational_current_state import (
    ClusterOperationTablesFixture)


NODE_UUID = 'aaaa5190-5190-4190-8190-519051905190'
INSTANCE_UUID = 'bbbb5190-5190-4190-8190-519051905190'
NETWORK_UUID = 'cccc5190-5190-4190-8190-519051905190'
INTERFACE_UUID = 'dddd5190-5190-4190-8190-519051905190'
AGENTOP_UUID = 'eeee5190-5190-4190-8190-519051905190'


def _interface(interface_uuid):
    """A real NetworkInterface, built from static values.

    Its constructor reads no database, so nothing here is mocked: the
    readers under test are the only database users.
    """
    return NetworkInterface({
        'uuid': interface_uuid,
        'network_uuid': NETWORK_UUID,
        'instance_uuid': INSTANCE_UUID,
        'macaddr': '02:00:00:00:51:90',
        'ipv4': '10.0.0.2',
        'order': 0,
        'model': 'virtio',
        'version': NetworkInterface.current_version,
    })


def _agent_operation(agentoperation_uuid):
    """A real AgentOperation, built from static values."""
    return AgentOperation({
        'uuid': agentoperation_uuid,
        'namespace': 'test',
        'instance_uuid': INSTANCE_UUID,
        'commands': [],
        'version': AgentOperation.current_version,
    })


class TargetReadersTestCase(ClusterOperationTablesFixture,
                            base.ShakenFistTestCase):

    def _assert_every_reader_names(self, obj, op_type, op_uuid):
        self.assertTrue(obj.has_pending_cluster_operation())
        self.assertEqual(
            {'op_type': op_type, 'op_uuid': op_uuid},
            obj.latest_cluster_operation())
        self.assertEqual(
            {'op_type': op_type, 'op_uuid': op_uuid},
            obj.last_cluster_operation)
        self.assertEqual(
            [op_uuid],
            [str(t.op.uuid) for t in obj.get_cluster_operations()])
        self.assertEqual(
            [op_uuid], [v['uuid'] for v in obj.cluster_operation_views()])
        self.assertEqual(
            [{'op_type': op_type, 'op_uuid': op_uuid}],
            obj.pending_cluster_operation_dependencies())

    def _assert_every_reader_is_empty(self, obj):
        self.assertFalse(obj.has_pending_cluster_operation())
        self.assertIsNone(obj.latest_cluster_operation())
        self.assertIsNone(obj.last_cluster_operation)
        self.assertEqual([], obj.get_cluster_operations())
        self.assertEqual([], obj.cluster_operation_views())
        self.assertEqual([], obj.pending_cluster_operation_dependencies())

    def test_an_interface_answers_about_the_op_targeting_it(self):
        op_type, op_uuid = net_iface_ip_op.create_and_enqueue(
            NETWORK_UUID, INTERFACE_UUID, '10.0.0.2',
            [net_iface_ip_op.model_tasks.interface_defloat],
            PRIORITY.background)
        self.assertEqual('net_iface_ip_op', str(op_type))

        self._assert_every_reader_names(
            _interface(INTERFACE_UUID), 'net_iface_ip_op', op_uuid)

        # The control: the row is keyed on the interface, so another
        # interface is told nothing is happening to it.
        self._assert_every_reader_is_empty(_interface(str(uuid4())))

    def test_an_agent_operation_answers_about_the_op_targeting_it(self):
        op_type, op_uuid = node_aop_op.create_and_enqueue(
            NODE_UUID, AGENTOP_UUID, INSTANCE_UUID,
            [node_aop_op.model_tasks.preflight], PRIORITY.background)
        self.assertEqual('node_aop_op', str(op_type))

        self._assert_every_reader_names(
            _agent_operation(AGENTOP_UUID), 'node_aop_op', op_uuid)
        self._assert_every_reader_is_empty(_agent_operation(str(uuid4())))

    def test_a_finished_op_stops_being_pending_for_both(self):
        # The readers are the real ones, not a per-class reimplementation:
        # the state join is what decides, for a target type which only
        # just acquired them.
        _, iface_op = net_iface_ip_op.create_and_enqueue(
            NETWORK_UUID, INTERFACE_UUID, '10.0.0.2',
            [net_iface_ip_op.model_tasks.interface_defloat],
            PRIORITY.background)
        _, aop_op = node_aop_op.create_and_enqueue(
            NODE_UUID, AGENTOP_UUID, INSTANCE_UUID,
            [node_aop_op.model_tasks.preflight], PRIORITY.background)
        self._set_op_state(iface_op, 'complete')
        self._set_op_state(aop_op, 'complete')

        for obj in (_interface(INTERFACE_UUID),
                    _agent_operation(AGENTOP_UUID)):
            self.assertFalse(obj.has_pending_cluster_operation())
            self.assertEqual([], obj.cluster_operation_views())
            self.assertEqual(
                [], obj.pending_cluster_operation_dependencies())
            # The pointer reports the newest operation whatever its
            # state, so it still names the completed one.
            self.assertIsNotNone(obj.last_cluster_operation)
            self.assertEqual(
                1, len(obj.cluster_operation_views(outstanding_only=False)))

    def test_an_agent_operations_own_members_are_unshadowed(self):
        # AgentOperation reaches the readers by multiple inheritance, so
        # the MRO is what has to be right: BaseOperation's members must
        # still resolve to BaseOperation's, and the readers must come
        # from the mixin rather than from the plain base.
        self.assertEqual(
            ['AgentOperation', 'BaseOperation',
             'DatabaseBackedObjectWithOperations', 'DatabaseBackedObject',
             'object'],
            [c.__name__ for c in AgentOperation.__mro__])

        # BaseOperation carries only state vocabulary, and it is still
        # BaseOperation's.
        self.assertIs(
            BaseOperation.ACTIVE_STATES, AgentOperation.ACTIVE_STATES)
        self.assertEqual(
            BaseOperation.STATE_QUEUED, AgentOperation.STATE_QUEUED)

        # The readers and the hard delete resolve to the mixin's, not to
        # the plain base's.
        self.assertIs(
            DatabaseBackedObjectWithOperations.has_pending_cluster_operation,
            AgentOperation.has_pending_cluster_operation)
        self.assertIs(
            DatabaseBackedObjectWithOperations.hard_delete,
            AgentOperation.hard_delete)
        self.assertIs(
            DatabaseBackedObjectWithOperations.hard_delete,
            NetworkInterface.hard_delete)
