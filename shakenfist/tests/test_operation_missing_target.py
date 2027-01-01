# Copyright 2026 Michael Still and contributors
"""A cluster operation whose target no longer exists must end itself.

Every ``dispatch_task()`` loads the object its task acts on, and every
one of them used to raise when that object was gone -- above the ``try``
which records an outcome, so the operation was left ``executing`` with no
final state at all until the stuck-row reaper's orphan pass errored it
about half an hour later. Issue 5493 fixed ``node_inst_op``; issue 5507
is the same shape everywhere else, and one sfcbr node draining a 19 hour
backlog logged 471 ``NoSuchNetwork`` and one ``NoSuchBlob`` traceback for
it.

The contract this pins, for every operation type rather than for the two
the issue observed:

* ``dispatch_task()`` does not raise when a target is missing.
* A task in the class's ``tasks_satisfied_by_missing_target`` records an
  audit event and leaves the operation runnable, so ``execute()``
  completes it.
* Any other task reaches ``error`` inside ``dispatch_task()``, naming
  what was missing.

``test_the_classification_is_pinned`` is the other half: adding a task to
an operation's schema is a decision about this set too, and a teardown
task which a missing target satisfies reads very differently from a
create which it does not.
"""

import ast
from contextlib import ExitStack
import importlib
import inspect
import textwrap
from unittest import mock
from uuid import uuid4

from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.clusteroperationmapping import \
    OPERATION_NAMES_TO_CLASSES
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


def _uuid():
    return str(uuid4())


def _schema(op_name):
    return importlib.import_module(f'shakenfist.schema.operations.{op_name}')


# Every operation type which loads a target in dispatch_task, with the
# arguments its create_and_enqueue takes and the targets it loads, in the
# order it loads them. artifact_fetch_op is absent because its instance
# is optional and it has never had a missing-target branch to get wrong.
OPERATION_SPECS = {
    'imgcache_op': {
        'kwargs': lambda: {
            'node_uuid': _uuid(), 'blob_uuid': _uuid(),
            'cache_path': '/srv/shakenfist/image_cache/cached',
            'transcode_description': 'qcow2'},
        'targets': [('Blob', 'blob')],
    },
    'net_iface_ip_op': {
        'kwargs': lambda: {
            'network_uuid': _uuid(), 'interface_uuid': _uuid(),
            'ip': '192.0.2.10'},
        'targets': [('Network', 'network'),
                    ('NetworkInterface', 'network interface')],
    },
    'net_iface_op': {
        'kwargs': lambda: {
            'network_uuid': _uuid(), 'interface_uuid': _uuid()},
        'targets': [('Network', 'network'),
                    ('NetworkInterface', 'network interface')],
    },
    'net_ip_op': {
        'kwargs': lambda: {'network_uuid': _uuid(), 'ip': '192.0.2.11'},
        'targets': [('Network', 'network')],
    },
    'net_macaddr_ip_op': {
        'kwargs': lambda: {
            'network_uuid': _uuid(), 'mac_address': '02:00:00:00:00:01',
            'ip': '10.0.0.10'},
        'targets': [('Network', 'network')],
    },
    'net_op': {
        'kwargs': lambda: {'network_uuid': _uuid()},
        'targets': [('Network', 'network')],
    },
    'node_aop_op': {
        'kwargs': lambda: {
            'node_uuid': _uuid(), 'agentoperation_uuid': _uuid(),
            'instance_uuid': _uuid()},
        'targets': [('AgentOperation', 'agent operation')],
    },
    'node_blob_op': {
        'kwargs': lambda: {'node_uuid': _uuid(), 'blob_uuid': _uuid()},
        'targets': [('Blob', 'blob')],
    },
    'node_inst_net_iface_op': {
        'kwargs': lambda: {
            'node_uuid': _uuid(), 'instance_uuid': _uuid(),
            'network_uuid': _uuid(), 'interface_uuid': _uuid()},
        'targets': [('Instance', 'instance'), ('Network', 'network'),
                    ('NetworkInterface', 'network interface')],
    },
    'node_inst_netdesc_op': {
        'kwargs': lambda: {
            'node_uuid': _uuid(), 'instance_uuid': _uuid(), 'net_desc': []},
        'targets': [('Instance', 'instance')],
    },
    'node_inst_op': {
        'kwargs': lambda: {'node_uuid': _uuid(), 'instance_uuid': _uuid()},
        'targets': [('Instance', 'instance')],
    },
    'node_inst_snap_op': {
        'kwargs': lambda: {
            'node_uuid': _uuid(), 'instance_uuid': _uuid(), 'snapshots': []},
        'targets': [('Instance', 'instance')],
    },
    'node_net_op': {
        'kwargs': lambda: {'node_uuid': _uuid(), 'network_uuid': _uuid()},
        'targets': [('Network', 'network')],
    },
}


class MissingTargetTestCase(base.ShakenFistTestCase):
    """Each operation type ends itself when a target is gone."""

    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def _build(self, op_name, tasks):
        spec = OPERATION_SPECS[op_name]
        schema = _schema(op_name)
        _, op_uuid = schema.create_and_enqueue(
            tasks=tasks, priority=PRIORITY.user_facing, **spec['kwargs']())
        op = OPERATION_NAMES_TO_CLASSES[op_name].from_db(op_uuid)
        self.assertIsNotNone(op)
        return op

    def _dispatch_with_missing(self, op_name, op, task, missing_index):
        """Dispatch with the missing_index'th target gone, the rest present.

        The targets before the missing one answer a mock, because
        dispatch_task loads them in order and returns at the first one it
        cannot find.
        """
        spec = OPERATION_SPECS[op_name]
        module = f'shakenfist.operations.{op_name}'
        with ExitStack() as stack:
            for index, (attr, _) in enumerate(spec['targets']):
                if index > missing_index:
                    break
                stack.enter_context(mock.patch(
                    f'{module}.{attr}.from_db',
                    return_value=(None if index == missing_index
                                  else mock.MagicMock())))
            op.dispatch_task(task)

    def test_a_missing_target_reaches_a_final_state(self):
        for op_name, spec in sorted(OPERATION_SPECS.items()):
            cls = OPERATION_NAMES_TO_CLASSES[op_name]
            for task in _schema(op_name).model_tasks:
                satisfied = task in cls.tasks_satisfied_by_missing_target
                for index, (_, label) in enumerate(spec['targets']):
                    with self.subTest(operation=op_name, task=task.name,
                                      target=label):
                        op = self._build(op_name, [task])
                        op.state = BaseClusterOperation.STATE_EXECUTING

                        # The defect is a raise, so this call not raising
                        # is half of what is being asserted.
                        self._dispatch_with_missing(op_name, op, task, index)

                        if satisfied:
                            # Still runnable, so execute() completes it.
                            self.assertEqual(
                                BaseClusterOperation.STATE_EXECUTING,
                                op.state.value)
                        else:
                            self.assertEqual(
                                BaseClusterOperation.STATE_ERROR,
                                op.state.value)
                            self.assertIn(label, op.error)
                            self.assertIn('is missing', op.error)

    def test_a_satisfied_task_records_why_it_did_nothing(self):
        # The audit event is the only record that the operation completed
        # without doing its work, and it is read from the operation by
        # whoever is asking why a destroy completed in no time at all.
        schema = _schema('node_net_op')
        op = self._build(
            'node_net_op', [schema.model_tasks.network_destroy])
        op.state = BaseClusterOperation.STATE_EXECUTING

        with mock.patch('shakenfist.operations.node_net_op.Network.from_db',
                        return_value=None), \
                mock.patch.object(type(op), 'add_event') as ae:
            op.dispatch_task(schema.model_tasks.network_destroy)

        self.assertIn(
            'network_destroy task has no network, it is already gone',
            [c.args[1] for c in ae.call_args_list])

    def test_an_operation_which_already_ended_is_not_reported_as_a_failure(
            self):
        # enter_error_state() refuses a transition out of a terminal
        # state, and raising that refusal out of dispatch_task would be
        # the defect this fixes wearing a different exception.
        schema = _schema('node_net_op')
        op = self._build(
            'node_net_op',
            [schema.model_tasks.network_apply_create_hypervisor])
        op.state = BaseClusterOperation.STATE_EXECUTING
        op.state = BaseClusterOperation.STATE_ABORT

        with mock.patch('shakenfist.operations.node_net_op.Network.from_db',
                        return_value=None):
            op.dispatch_task(
                schema.model_tasks.network_apply_create_hypervisor)

        self.assertEqual(BaseClusterOperation.STATE_ABORT, op.state.value)


class ClassificationTestCase(base.ShakenFistTestCase):
    """What each operation type says a missing target has satisfied."""

    # Written out rather than derived, because the whole point is that
    # the declaration is a decision. A task added to one of these schemas
    # fails here until somebody has decided which side it is on.
    EXPECTED = {
        'artifact_fetch_op': set(),
        'imgcache_op': set(),
        'net_iface_ip_op': {'interface_defloat'},
        'net_iface_op': set(),
        'net_ip_op': {'unroute_address'},
        'net_macaddr_ip_op': {'remove_dhcp_lease'},
        'net_op': {'network_remove_dnsmasq', 'network_remove_nat',
                   'network_apply_remove_dnsmasq',
                   'network_apply_delete_network_node',
                   'network_remove_floating_ip'},
        'node_aop_op': set(),
        'node_blob_op': {'verify_size_and_checksum'},
        'node_inst_net_iface_op': set(),
        'node_inst_netdesc_op': set(),
        'node_inst_op': {'instance_delete', 'collect_billing_statistics',
                         'health_check_kvm_process'},
        'node_inst_snap_op': set(),
        'node_net_op': {'network_destroy'},
    }

    def test_the_classification_is_pinned(self):
        self.assertEqual(
            set(OPERATION_NAMES_TO_CLASSES), set(self.EXPECTED),
            'every cluster operation type classifies its tasks against a '
            'missing target')

        for op_name, cls in sorted(OPERATION_NAMES_TO_CLASSES.items()):
            with self.subTest(operation=op_name):
                self.assertEqual(
                    self.EXPECTED[op_name],
                    {t.name for t in cls.tasks_satisfied_by_missing_target})

    def test_the_classification_names_the_schema_s_own_tasks(self):
        # A name from another schema, or a bare string, would silently
        # classify nothing: the membership test in
        # end_for_missing_target() compares enum members.
        for op_name, cls in sorted(OPERATION_NAMES_TO_CLASSES.items()):
            with self.subTest(operation=op_name):
                self.assertTrue(
                    set(cls.tasks_satisfied_by_missing_target).issubset(
                        set(_schema(op_name).model_tasks)))

    def test_an_observational_task_is_classified_as_satisfied(self):
        # An observational task reads its target, so a target which is
        # gone leaves it nothing to measure. Deciding otherwise for one
        # model and not another would be a difference with no reason.
        for op_name, cls in sorted(OPERATION_NAMES_TO_CLASSES.items()):
            observational = getattr(
                _schema(op_name).model, 'observational_tasks', frozenset())
            with self.subTest(operation=op_name):
                self.assertTrue(
                    set(observational).issubset(
                        set(cls.tasks_satisfied_by_missing_target)))


class NoDispatchRaiseTestCase(base.ShakenFistTestCase):
    """No dispatch_task raises for a missing target, in any operation.

    A guard rather than a review convention because this shape spreads by
    copy: nine operation types had it, and every one of them was written
    by somebody reading a sibling. It reads the statements before the
    ``try`` which records an outcome -- a raise from inside a task is how
    a task reports failure and is not in scope -- and allows only
    ``NoSuchTask``, which is a programming error in the caller rather
    than a state of the cluster.
    """

    ALLOWED = {'NoSuchTask'}

    def test_nothing_raises_above_the_try(self):
        seen = 0
        for op_name, cls in sorted(OPERATION_NAMES_TO_CLASSES.items()):
            source = inspect.getsource(cls.dispatch_task)
            tree = ast.parse(textwrap.dedent(source))
            body = tree.body[0].body
            for statement in body:
                if isinstance(statement, ast.Try):
                    break
                for node in ast.walk(statement):
                    if not isinstance(node, ast.Raise):
                        continue
                    name = getattr(
                        getattr(node.exc, 'func', node.exc), 'id', None)
                    self.assertIn(
                        name, self.ALLOWED,
                        f'{op_name}.dispatch_task raises {name} before it '
                        'can record an outcome; call '
                        'end_for_missing_target() instead (issue 5507)')
            seen += 1

        # A floor, so a mapping which stopped resolving cannot pass this
        # by reading nothing.
        self.assertEqual(len(OPERATION_NAMES_TO_CLASSES), seen)
