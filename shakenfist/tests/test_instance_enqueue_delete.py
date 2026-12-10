# Copyright 2026 Michael Still and contributors
#
# Instance.enqueue_delete() cancels the outstanding cluster operations which
# target the instance before it enqueues the delete. Snapshots are spared,
# and the delete waits for them as well as for the newest mutating
# operation. An image fetch is spared too, but not waited for. The mocked
# tests pin each case; the last test cases run the walk over sqlite copies
# of the cluster operation tables (see test_observational_current_state for
# the fixture).

from unittest import mock
from uuid import uuid4

from shakenfist.baseobject import TargetedOperation
from shakenfist import exceptions
from shakenfist import instance
from shakenfist.operations.baseoperation import BaseClusterOperation as bco
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations import artifact_fetch_op
from shakenfist.schema.operations import node_aop_op
from shakenfist.schema.operations import node_inst_net_iface_op
from shakenfist.schema.operations import node_inst_op
from shakenfist.schema.operations import node_inst_snap_op
from shakenfist.schema.operations import node_net_op
from shakenfist.tests import base
from shakenfist.tests.test_observational_current_state import ClusterOperationTablesFixture


NODE_UUID = 'aaaa4444-4444-4444-8444-444444444444'
INSTANCE_UUID = 'bbbb4444-4444-4444-8444-444444444444'
NETWORK_UUID = 'cccc4444-4444-4444-8444-444444444444'
INTERFACE_UUID = 'dddd4444-4444-4444-8444-444444444444'

HOT_PLUG_TASKS = [
    node_inst_net_iface_op.model_tasks.hot_plug_instance_interface]
SWEEP_TASKS = [
    node_inst_op.model_tasks.collect_billing_statistics,
    node_inst_op.model_tasks.health_check_kvm_process,
]
SNAPSHOT_TASKS = [node_inst_snap_op.model_tasks.instance_snapshot]
DELETE_TASKS = [node_inst_op.model_tasks.instance_delete]
FETCH_TASKS = [artifact_fetch_op.model_tasks.image_fetch]


def _instance():
    return instance.Instance({
        'uuid': INSTANCE_UUID,
        'version': instance.Instance.current_version,
        'disk_spec': [{'base': 'debian:12', 'size': 8, 'bus': None,
                       'type': 'disk'}],
    })


def _op(object_type, tasks, abort_raises=False):
    op = mock.MagicMock()
    op.object_type = object_type
    op.uuid = uuid4()
    op.tasks = tasks
    op.states = []

    def set_state(value):
        if abort_raises:
            raise exceptions.InvalidStateException('already terminal')
        op.states.append(value)

    type(op).state = mock.PropertyMock(side_effect=set_state)
    return op


def _pointer(op):
    return {'op_type': op.object_type, 'op_uuid': str(op.uuid)}


class InstanceEnqueueDeleteTestCase(base.ShakenFistTestCase):

    def _delete(self, targeted, pointer=None):
        """Run enqueue_delete() over a mocked target listing.

        Returns the runs_after the delete was enqueued with.
        """
        inst = _instance()
        with mock.patch.object(
                instance.Instance, 'placement',
                new_callable=mock.PropertyMock,
                return_value={'node': NODE_UUID}), \
                mock.patch.object(
                    instance.Instance, 'latest_cluster_operation',
                    return_value=pointer) as self.latest, \
                mock.patch.object(
                    instance.Instance, 'get_cluster_operations',
                    return_value=targeted) as self.get_ops, \
                mock.patch('shakenfist.instance.add_event_multi') as self.events, \
                mock.patch('shakenfist.instance.nio_create_and_enqueue') as enqueue:
            inst.enqueue_delete()

        enqueue.assert_called_once()
        args, kwargs = enqueue.call_args
        self.assertEqual(NODE_UUID, args[0])
        self.assertEqual(
            [node_inst_op.model_tasks.instance_delete], args[2])
        return kwargs['runs_after']

    def _aborted_ops(self):
        return [c.args[1][1] for c in self.events.call_args_list
                if c.args[2] == 'task aborted due to enqueued delete request']

    def _event_messages(self):
        return [c.args[2] for c in self.events.call_args_list]

    def test_queued_hot_plug_and_sweep_are_aborted(self):
        hot_plug = _op(ObjectType.NODE_INST_NET_IFACE_OP, HOT_PLUG_TASKS)
        sweep = _op(ObjectType.NODE_INST_OP, SWEEP_TASKS)

        runs_after = self._delete(
            [TargetedOperation(sweep, True),
             TargetedOperation(hot_plug, False)],
            pointer=_pointer(hot_plug))

        self.assertEqual([bco.STATE_ABORT], hot_plug.states)
        self.assertEqual([bco.STATE_ABORT], sweep.states)
        self.assertEqual([sweep, hot_plug], self._aborted_ops())
        self.assertEqual([_pointer(hot_plug)], runs_after)

    def test_snapshot_is_spared_and_waited_for(self):
        snap = _op(ObjectType.NODE_INST_SNAP_OP, SNAPSHOT_TASKS)

        runs_after = self._delete(
            [TargetedOperation(snap, False)], pointer=_pointer(snap))

        self.assertEqual([], snap.states)
        self.assertEqual([], self._aborted_ops())
        # The snapshot is both a survivor and the pointer, so it is listed
        # once.
        self.assertEqual([_pointer(snap)], runs_after)

    def test_snapshot_behind_newer_hot_plug_is_waited_for(self):
        # The pointer is the hot-plug, so waiting only for the pointer would
        # let the delete run under the snapshot.
        snap = _op(ObjectType.NODE_INST_SNAP_OP, SNAPSHOT_TASKS)
        hot_plug = _op(ObjectType.NODE_INST_NET_IFACE_OP, HOT_PLUG_TASKS)

        runs_after = self._delete(
            [TargetedOperation(hot_plug, False),
             TargetedOperation(snap, False)],
            pointer=_pointer(hot_plug))

        self.assertEqual([bco.STATE_ABORT], hot_plug.states)
        self.assertEqual([], snap.states)
        self.assertEqual([_pointer(snap), _pointer(hot_plug)], runs_after)

    def test_outstanding_delete_is_spared_and_waited_for(self):
        # A delete is already doing what this request asks for, so aborting
        # it stopped nothing and only left its own completion write to be
        # refused (issue 4722).
        delete = _op(ObjectType.NODE_INST_OP, DELETE_TASKS)

        runs_after = self._delete(
            [TargetedOperation(delete, False)], pointer=_pointer(delete))

        self.assertEqual([], delete.states)
        self.assertEqual([], self._aborted_ops())
        self.assertEqual([_pointer(delete)], runs_after)

    def test_outstanding_delete_behind_a_newer_hot_plug_is_waited_for(self):
        delete = _op(ObjectType.NODE_INST_OP, DELETE_TASKS)
        hot_plug = _op(ObjectType.NODE_INST_NET_IFACE_OP, HOT_PLUG_TASKS)

        runs_after = self._delete(
            [TargetedOperation(hot_plug, False),
             TargetedOperation(delete, False)],
            pointer=_pointer(hot_plug))

        self.assertEqual([bco.STATE_ABORT], hot_plug.states)
        self.assertEqual([], delete.states)
        self.assertEqual([_pointer(delete), _pointer(hot_plug)], runs_after)

    def test_image_fetch_is_spared_and_not_waited_for(self):
        # Aborting a fetch stops no transfer -- the abort is only read
        # between tasks -- and the hard delete which follows the abort
        # takes the state row the transfer's own completion write needs
        # with it (issue 5253). It is not waited for either: it touches
        # none of this instance's disks.
        fetch = _op(ObjectType.ARTIFACT_FETCH_OP, FETCH_TASKS)

        runs_after = self._delete(
            [TargetedOperation(fetch, False)], pointer=_pointer(fetch))

        self.assertEqual([], fetch.states)
        self.assertEqual([], self._aborted_ops())
        self.assertEqual(
            ['image fetch left running by enqueued delete request'],
            self._event_messages())
        # The fetch is the newest mutating operation, so waiting for the
        # pointer would be waiting for the fetch.
        self.assertEqual([None], runs_after)

    def test_image_fetch_is_spared_while_its_siblings_are_aborted(self):
        fetch = _op(ObjectType.ARTIFACT_FETCH_OP, FETCH_TASKS)
        hot_plug = _op(ObjectType.NODE_INST_NET_IFACE_OP, HOT_PLUG_TASKS)

        runs_after = self._delete(
            [TargetedOperation(hot_plug, False),
             TargetedOperation(fetch, False)],
            pointer=_pointer(hot_plug))

        self.assertEqual([], fetch.states)
        self.assertEqual([bco.STATE_ABORT], hot_plug.states)
        self.assertEqual([hot_plug], self._aborted_ops())
        # The pointer is not the spared fetch, so it is waited for as
        # usual.
        self.assertEqual([_pointer(hot_plug)], runs_after)

    def test_snapshot_is_still_waited_for_beside_a_spared_fetch(self):
        # Sparing a fetch must not spare the snapshot's wait with it: the
        # delete which overtakes a snapshot deletes the disks it is
        # reading.
        fetch = _op(ObjectType.ARTIFACT_FETCH_OP, FETCH_TASKS)
        snap = _op(ObjectType.NODE_INST_SNAP_OP, SNAPSHOT_TASKS)

        runs_after = self._delete(
            [TargetedOperation(fetch, False),
             TargetedOperation(snap, False)],
            pointer=_pointer(fetch))

        self.assertEqual([], fetch.states)
        self.assertEqual([], snap.states)
        # The suppressed pointer lands as the None a null pointer does,
        # which _convert_deps() drops.
        self.assertEqual([_pointer(snap), None], runs_after)

    def test_op_which_cannot_be_aborted_is_not_waited_for(self):
        finished = _op(ObjectType.NODE_INST_OP, SWEEP_TASKS,
                       abort_raises=True)

        runs_after = self._delete([TargetedOperation(finished, True)])

        finished.add_event.assert_called_once()
        self.assertEqual([None], runs_after)

    def test_nothing_outstanding_waits_for_the_pointer(self):
        pointer = {'op_type': ObjectType.NODE_INST_OP,
                   'op_uuid': str(uuid4())}
        self.assertEqual([pointer], self._delete([], pointer=pointer))
        self.assertEqual([None], self._delete([]))

    def test_only_outstanding_ops_are_listed(self):
        self._delete([])
        self.get_ops.assert_called_once_with(
            outstanding_only=True, raise_on_error=True)
        self.latest.assert_called_once_with(raise_on_error=True)

    def _delete_with_failing_read(self, listing_fails=False,
                                  pointer_fails=False):
        """Run enqueue_delete() over mariadb readers which honour the
        raise_on_error contract: quiet by default, raising on request.

        Patched at the mariadb layer, not on the Instance methods, so a
        delete which forgot to ask for the exception gets the quiet
        answer and carries on, which is the failure under test.
        """
        def listing(*args, raise_on_error=False, **kwargs):
            if listing_fails and raise_on_error:
                raise exceptions.DatabaseUnavailable('boom')
            return []

        def latest(*args, raise_on_error=False, **kwargs):
            if pointer_fails and raise_on_error:
                raise exceptions.DatabaseUnavailable('boom')
            return None

        inst = _instance()
        with mock.patch.object(
                instance.Instance, 'placement',
                new_callable=mock.PropertyMock,
                return_value={'node': NODE_UUID}), \
                mock.patch('shakenfist.mariadb.get_cluster_operation_targets_for_object',
                           side_effect=listing), \
                mock.patch('shakenfist.mariadb.get_latest_cluster_operation_target',
                           side_effect=latest), \
                mock.patch('shakenfist.instance.add_event_multi') as events, \
                mock.patch('shakenfist.instance.nio_create_and_enqueue') as enqueue:
            with self.assertRaises(exceptions.DatabaseUnavailable):
                inst.enqueue_delete()
        enqueue.assert_not_called()
        events.assert_not_called()

    def test_unreadable_listing_refuses_the_delete(self):
        # A listing which cannot be read used to come back empty, so the
        # delete aborted nothing and waited for no snapshot (issue 4671).
        # It now raises, and nothing is enqueued.
        self._delete_with_failing_read(listing_fails=True)

    def test_unreadable_pointer_refuses_the_delete(self):
        self._delete_with_failing_read(pointer_fails=True)


class InstanceEnqueueDeleteSqlTestCase(
        ClusterOperationTablesFixture, base.ShakenFistTestCase):

    def test_delete_walk(self):
        _, snap = node_inst_snap_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID,
            [node_inst_snap_op.snapshot(
                disk={'device': 'vda'}, artifact_uuid=str(uuid4()),
                blob_uuid=str(uuid4()), thin=False)],
            SNAPSHOT_TASKS, PRIORITY.user_facing_high_io)
        _, net = node_net_op.create_and_enqueue(
            NODE_UUID, NETWORK_UUID,
            [node_net_op.model_tasks.network_apply_create_hypervisor],
            PRIORITY.user_facing)
        _, preflight = node_aop_op.create_and_enqueue(
            NODE_UUID, str(uuid4()), INSTANCE_UUID,
            [node_aop_op.model_tasks.preflight], PRIORITY.user_facing)
        # The hot plug is enqueued last, so it stays the newest mutating
        # operation the delete also waits for.
        _, hot_plug = node_inst_net_iface_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, NETWORK_UUID, INTERFACE_UUID,
            HOT_PLUG_TASKS, PRIORITY.user_facing,
            depends_on=[{'op_type': ObjectType.NODE_NET_OP, 'op_uuid': net}])
        _, sweep = node_inst_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, SWEEP_TASKS, PRIORITY.background)

        inst = _instance()
        with mock.patch.object(
                instance.Instance, 'placement',
                new_callable=mock.PropertyMock,
                return_value={'node': NODE_UUID}), \
                mock.patch('shakenfist.instance.add_event_multi'), \
                mock.patch('shakenfist.eventlog.add_event'):
            inst.enqueue_delete()

            # The delete is now the newest mutating operation.
            delete = inst.get_cluster_operations()[0].op

        self.assertEqual('queued', self._op_state(snap))
        self.assertEqual('abort', self._op_state(hot_plug))
        self.assertEqual('abort', self._op_state(sweep))
        # The agent operation preflight targets the instance since issue
        # 4672, so it is found by the walk and cancelled.
        self.assertEqual('abort', self._op_state(preflight))
        self.assertEqual('queued', self._op_state(net))

        self.assertEqual(
            [node_inst_op.model_tasks.instance_delete], delete.tasks)
        self.assertEqual(
            [(ObjectType.NODE_INST_SNAP_OP, snap),
             (ObjectType.NODE_INST_NET_IFACE_OP, hot_plug)],
            [(d['op_type'], d['op_uuid']) for d in delete.runs_after])

    def test_delete_walk_spares_an_executing_delete(self):
        # A second DELETE while the first instance_delete is executing used
        # to abort it, which stopped nothing -- the abort is only read
        # between tasks -- and then had the executor's own completion write
        # refused, because abort has no transition to complete (issue 4722).
        # The second delete waits for the first instead.
        _, first = node_inst_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, DELETE_TASKS, PRIORITY.user_facing)
        _, sweep = node_inst_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, SWEEP_TASKS, PRIORITY.background)
        self._set_op_state(first, 'executing')

        inst = _instance()
        with mock.patch.object(
                instance.Instance, 'placement',
                new_callable=mock.PropertyMock,
                return_value={'node': NODE_UUID}), \
                mock.patch('shakenfist.instance.add_event_multi'), \
                mock.patch('shakenfist.eventlog.add_event'):
            inst.enqueue_delete()
            second = inst.get_cluster_operations()[0].op

        self.assertEqual('executing', self._op_state(first))
        self.assertEqual('abort', self._op_state(sweep))
        self.assertEqual(DELETE_TASKS, second.tasks)
        self.assertEqual(
            [(ObjectType.NODE_INST_OP, first)],
            [(d['op_type'], d['op_uuid']) for d in second.runs_after])

    def test_delete_walk_spares_an_executing_image_fetch(self):
        # A fetch whose transfer is still running used to be aborted,
        # which stopped no transfer and made the operation eligible for
        # hard delete while the bytes were still moving -- so the
        # transfer's own completion write had no state row left to write
        # to (issue 5253). It is spared, and the delete does not wait for
        # it: the blob it is fetching is cluster wide and none of this
        # instance's disks are involved.
        _, fetch = artifact_fetch_op.create_and_enqueue(
            'testspace', 'http://example.com/image', INSTANCE_UUID,
            FETCH_TASKS, PRIORITY.user_facing_high_io,
            artifact_uuid=str(uuid4()), target_node=NODE_UUID)
        _, sweep = node_inst_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, SWEEP_TASKS, PRIORITY.background)
        self._set_op_state(fetch, 'executing')

        inst = _instance()
        with mock.patch.object(
                instance.Instance, 'placement',
                new_callable=mock.PropertyMock,
                return_value={'node': NODE_UUID}), \
                mock.patch('shakenfist.instance.add_event_multi'), \
                mock.patch('shakenfist.eventlog.add_event'):
            inst.enqueue_delete()
            delete = inst.get_cluster_operations()[0].op

        self.assertEqual('executing', self._op_state(fetch))
        self.assertEqual('abort', self._op_state(sweep))
        self.assertEqual(DELETE_TASKS, delete.tasks)
        self.assertEqual([], delete.runs_after)

    def test_delete_walk_aborts_an_executing_operation(self):
        # The walk reads every outstanding target, and an operation which
        # a worker has already picked up is outstanding too: it is aborted
        # like a queued one, so that it does not run on against an
        # instance being deleted. The test above only ever aborts queued
        # operations, so a walk which quietly skipped the executing ones
        # passed it (issue 4669).
        _, hot_plug = node_inst_net_iface_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, NETWORK_UUID, INTERFACE_UUID,
            HOT_PLUG_TASKS, PRIORITY.user_facing)
        _, sweep = node_inst_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, SWEEP_TASKS, PRIORITY.background)
        self._set_op_state(hot_plug, 'executing')
        self._set_op_state(sweep, 'executing')

        inst = _instance()
        with mock.patch.object(
                instance.Instance, 'placement',
                new_callable=mock.PropertyMock,
                return_value={'node': NODE_UUID}), \
                mock.patch('shakenfist.instance.add_event_multi'), \
                mock.patch('shakenfist.eventlog.add_event'):
            inst.enqueue_delete()
            delete = inst.get_cluster_operations()[0].op

        self.assertEqual('abort', self._op_state(hot_plug))
        self.assertEqual('abort', self._op_state(sweep))
        self.assertEqual(
            [node_inst_op.model_tasks.instance_delete], delete.tasks)
        # The newest mutating operation is still waited for, aborted or
        # not: a terminal dependency is satisfied, so this costs nothing,
        # and the pointer is re-read rather than trusted.
        self.assertEqual(
            [(ObjectType.NODE_INST_NET_IFACE_OP, hot_plug)],
            [(d['op_type'], d['op_uuid']) for d in delete.runs_after])
