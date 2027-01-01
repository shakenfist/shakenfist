# Copyright 2026 Michael Still and contributors
"""An instance operation whose instance no longer exists must end.

``NodeInstOp.dispatch_task()`` used to raise ``NoSuchInstance`` when
``Instance.from_db()`` answered None, and it did so above the ``try``
which moves the operation to a final state. The operation was therefore
left ``executing`` with no outcome recorded until the stuck-row reaper
errored it, which on sfcbr took 31 minutes (issue 5493).

A missing instance row means the deleted-object sweep has re-read the
instance in a final state and removed it, so an ``instance_delete`` has
the end state it asked for and an observational task has nothing left to
measure. Those tasks complete the operation. A task which is neither --
a future mutating task -- errors it, because that work did not happen,
but it errors it here rather than leaving it for the reaper.
"""

from unittest import mock
from uuid import uuid4

from shakenfist.operations.node_inst_op import NodeInstOp
from shakenfist.schema.operations import node_inst_op as nio_schema
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations.node_inst_op import create_and_enqueue
from shakenfist.schema.operations.node_inst_op import model_tasks
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class MissingInstanceTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def _execute_with_missing_instance(self, tasks):
        """Run an operation whose instance has been hard deleted."""
        _, op_uuid = create_and_enqueue(
            node_uuid=str(uuid4()), instance_uuid=str(uuid4()),
            tasks=tasks, priority=PRIORITY.user_facing)
        op = NodeInstOp.from_db(op_uuid)
        self.assertIsNotNone(op)

        ran = []
        with mock.patch(
                'shakenfist.operations.node_inst_op.Instance.from_db',
                return_value=None), \
                mock.patch.object(
                    NodeInstOp, '_instance_delete',
                    side_effect=lambda inst: ran.append('instance_delete')), \
                mock.patch.object(
                    NodeInstOp, '_collect_billing_statistics',
                    side_effect=lambda inst: ran.append('billing')), \
                mock.patch.object(
                    NodeInstOp, '_health_check_kvm_process',
                    side_effect=lambda inst: ran.append('health')):
            op.execute()

        return op, ran

    def test_delete_of_a_missing_instance_completes(self):
        op, ran = self._execute_with_missing_instance(
            [model_tasks.instance_delete])

        self.assertEqual(NodeInstOp.STATE_COMPLETE, op.state.value)
        self.assertEqual([], ran)

    def test_each_satisfied_task_completes_on_its_own(self):
        for task in sorted(NodeInstOp.tasks_satisfied_by_missing_instance,
                           key=lambda t: t.name):
            with self.subTest(task=task.name):
                op, ran = self._execute_with_missing_instance([task])

                self.assertEqual(NodeInstOp.STATE_COMPLETE, op.state.value)
                self.assertEqual([], ran)

    def test_the_sweep_pair_completes(self):
        # The cluster daemon's instance check enqueues these two together
        # for every created instance, so this is the pairing which
        # actually runs against an instance a delete removed meanwhile.
        op, ran = self._execute_with_missing_instance(
            [model_tasks.collect_billing_statistics,
             model_tasks.health_check_kvm_process])

        self.assertEqual(NodeInstOp.STATE_COMPLETE, op.state.value)
        self.assertEqual([], ran)

    def test_the_outcome_is_recorded_on_the_operation(self):
        _, op_uuid = create_and_enqueue(
            node_uuid=str(uuid4()), instance_uuid=str(uuid4()),
            tasks=[model_tasks.instance_delete], priority=PRIORITY.user_facing)
        op = NodeInstOp.from_db(op_uuid)

        with mock.patch(
                'shakenfist.operations.node_inst_op.Instance.from_db',
                return_value=None), \
                mock.patch.object(NodeInstOp, 'add_event') as ae:
            op.execute()

        self.assertIn(
            'instance_delete task has no instance, it is already gone',
            [c.args[1] for c in ae.call_args_list])

    def test_an_unclassified_task_errors_rather_than_raising(self):
        # There is no such task today -- every member of model_tasks is
        # satisfied by a missing instance -- so the guard for a future
        # mutating task is exercised by emptying the classification. The
        # operation must reach a final state here, not be abandoned in
        # executing for the reaper, which is the defect this fixes.
        with mock.patch.object(NodeInstOp,
                               'tasks_satisfied_by_missing_instance',
                               frozenset()):
            op, ran = self._execute_with_missing_instance(
                [model_tasks.instance_delete])

        self.assertEqual(NodeInstOp.STATE_ERROR, op.state.value)
        self.assertEqual([], ran)
        self.assertIn('is missing', op.error)

    def test_the_classification_is_pinned(self):
        # Adding a task to the model is a decision about this set as well:
        # a mutating task which a missing instance does not satisfy must
        # stay out of it. The observational half is read from the schema
        # rather than relisted, so a task classified there is classified
        # here too.
        self.assertEqual(
            {model_tasks.instance_delete,
             model_tasks.collect_billing_statistics,
             model_tasks.health_check_kvm_process},
            set(NodeInstOp.tasks_satisfied_by_missing_instance))
        self.assertTrue(
            nio_schema.model.observational_tasks.issubset(
                NodeInstOp.tasks_satisfied_by_missing_instance))
