import importlib
import os
import time
import uuid
from unittest import mock

import pydantic
import testtools
from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist.artifact import Artifact
from shakenfist.baseobject import DatabaseBackedObject
from shakenfist.baseobject import State
from shakenfist.blob import Blob
from shakenfist.managed_executables.dnsmasq import DnsMasq
from shakenfist.namespace import Namespace
from shakenfist.node import Node
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.schema.blob_data import BlobData
from shakenfist.schema.node_data import NodeData
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB
from shakenfist.upload import Upload


class MaintainVersionCacheTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.mariadb.get_node')
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value=DatabaseBackedObject.STATE_CREATED,
                                   update_time=10))
    @mock.patch('shakenfist.mariadb.get_all_node_metrics')
    def test_refresh_does_not_fetch_node_objects(
            self, mock_all_metrics, mock_state, mock_get_node):
        # The version cache is fed from node metrics (which already carry
        # fqdn); it must not fan out a per-node get_node any more.
        mock_all_metrics.return_value = [{
            'node_uuid': '12345678-1234-4321-8234-123456789012',
            'fqdn': 'sf-1',
            'timestamp': time.time(),
            'metrics': {'object_version_node': 3},
        }]
        # Force a refresh rather than relying on the TTL.
        baseobject.VERSION_CACHE_MINIMUM = None
        baseobject.VERSION_CACHE_MAXIMUM = None
        baseobject.VERSION_CACHE_AGE = 0

        baseobject._maintain_version_cache(0)

        mock_get_node.assert_not_called()
        mock_all_metrics.assert_called_once()


class DatabaseBackedObjectTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.mariadb.get_state',
                side_effect=[
                    State(value=None, update_time=2),
                    State(value=DatabaseBackedObject.STATE_INITIAL, update_time=4),
                    State(value=DatabaseBackedObject.STATE_CREATED, update_time=10),
                ])
    def test_state(self, mock_mariadb_get_state):
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        self.assertEqual(d.state, State(value=None, update_time=2))
        self.assertEqual(d.state,
                         State(value=DatabaseBackedObject.STATE_INITIAL,
                               update_time=4))
        self.assertEqual(d.state,
                         State(value=DatabaseBackedObject.STATE_CREATED,
                               update_time=10))

    def test_unique_label_uuid_is_str(self):
        """unique_label() must return a str uuid, not a uuid.UUID.

        The tuple is logged as event 'extra' (baseoperation.defer's
        waiting_on list) and compared against str uuids (the unroute
        API); a raw uuid.UUID is not JSON serialisable and never
        compares equal to its string form (issue 3573).
        """
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        object_type, object_uuid = d.unique_label()
        self.assertIsInstance(object_uuid, str)
        self.assertEqual('12345678-1234-4321-8234-123456789012', object_uuid)

    def test_property_state_object_full(self):
        s = State(value='state1', update_time=3.0)

        self.assertEqual(s.value, 'state1')
        self.assertEqual(s.update_time, 3.0)

        self.assertEqual(s.obj_dict(), {
            'value': 'state1',
            'update_time': 3.0,
        })

        self.assertEqual(s, State(value='state1', update_time=3.0))
        self.assertEqual(str(s),
                         "State({'value': 'state1', 'update_time': 3.0})")

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.get_state',
                side_effect=[
                    State(value=DatabaseBackedObject.STATE_INITIAL, update_time=4,
                          message='stale message'),
                    State(value=DatabaseBackedObject.STATE_ERROR, update_time=4,
                          message='bad error'),
                    State(value=DatabaseBackedObject.STATE_INITIAL, update_time=4),
                    State(value=DatabaseBackedObject.STATE_ERROR, update_time=4),
                ])
    def test_property_error_msg(self, mock_mariadb_get_state,
                                mock_mariadb_set_state, mock_add_event):
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')

        # No message outside an error state, even if the state row has one
        self.assertEqual(d.error, None)

        # The message is read from the state row while in an error state
        self.assertEqual(d.error, 'bad error')

        # Setting a message is refused outside an error state...
        with testtools.ExpectedException(exceptions.InvalidStateException):
            d.error = 'real bad'
        mock_mariadb_set_state.assert_not_called()

        # ... and is persisted onto the state row inside one (issue 3899:
        # the previous attribute write was silently discarded for every
        # object type except Instance)
        d.error = 'real bad'
        mock_mariadb_set_state.assert_called_once()
        written = mock_mariadb_set_state.call_args.args[2]
        self.assertEqual(DatabaseBackedObject.STATE_ERROR, written.value)
        self.assertEqual('real bad', written.message)

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value=DatabaseBackedObject.STATE_ERROR,
                                   update_time=4, message='bad error'))
    def test_property_error_msg_unchanged_message_not_rewritten(
            self, mock_mariadb_get_state, mock_mariadb_set_state,
            mock_add_event):
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        d.error = 'bad error'
        mock_mariadb_set_state.assert_not_called()

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='preflight-error', update_time=4,
                                   message='Unable to find suitable node'))
    def test_error_to_error_transition_keeps_message(
            self, mock_mariadb_get_state, mock_mariadb_set_state,
            mock_add_event):
        # The delete of an instance in an -error state ends in state
        # error. The message is the only record of why it failed, so the
        # transition must not clear it (issue 4776).
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        d._state_update(DatabaseBackedObject.STATE_ERROR,
                        skip_transition_validation=True)
        written = mock_mariadb_set_state.call_args.args[2]
        self.assertEqual(DatabaseBackedObject.STATE_ERROR, written.value)
        self.assertEqual('Unable to find suitable node', written.message)

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value='preflight-error', update_time=4,
                                   message='Unable to find suitable node'))
    def test_error_to_error_transition_takes_a_new_message(
            self, mock_mariadb_get_state, mock_mariadb_set_state,
            mock_add_event):
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        d._state_update(DatabaseBackedObject.STATE_ERROR,
                        skip_transition_validation=True,
                        message='a different reason')
        written = mock_mariadb_set_state.call_args.args[2]
        self.assertEqual('a different reason', written.message)

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value=DatabaseBackedObject.STATE_ERROR,
                                   update_time=4, message='bad error'))
    def test_transition_out_of_error_clears_message(
            self, mock_mariadb_get_state, mock_mariadb_set_state,
            mock_add_event):
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        d._state_update(DatabaseBackedObject.STATE_DELETED,
                        skip_transition_validation=True)
        written = mock_mariadb_set_state.call_args.args[2]
        self.assertEqual(DatabaseBackedObject.STATE_DELETED, written.value)
        self.assertIsNone(written.message)

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=False)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value=DatabaseBackedObject.STATE_INITIAL,
                                   update_time=4))
    def test_failed_state_write_raises_typed_exception(
            self, mock_mariadb_get_state, mock_mariadb_set_state,
            mock_add_event):
        """A failed state write raises StateWriteFailed, not RuntimeError.

        Issue 4273: the dispatchers key their leave-it-for-the-reaper
        recovery on the exception type, so an untyped RuntimeError here
        meant a transiently failed write resolved the work item and
        orphaned the operation in 'queued'.
        """
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        with testtools.ExpectedException(exceptions.StateWriteFailed):
            d._state_update(DatabaseBackedObject.STATE_ERROR,
                            skip_transition_validation=True)
        # The dispatchers catch it alongside DatabaseUnavailable, so it
        # must stay within the DatabaseException hierarchy.
        self.assertTrue(issubclass(exceptions.StateWriteFailed,
                                   exceptions.DatabaseException))

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.set_state', return_value=False)
    @mock.patch('shakenfist.mariadb.get_state',
                return_value=State(value=DatabaseBackedObject.STATE_ERROR,
                                   update_time=4, message='bad error'))
    def test_failed_error_message_write_raises_typed_exception(
            self, mock_mariadb_get_state, mock_mariadb_set_state,
            mock_add_event):
        d = DatabaseBackedObject('12345678-1234-4321-8234-123456789012')
        with testtools.ExpectedException(exceptions.StateWriteFailed):
            d.error = 'a new error message'


class TransitionPermittedTestCase(base.ShakenFistTestCase):
    """state_targets is read in exactly one place.

    Issue 5302: a caller which needs to know whether a write would be refused
    -- a daemon start path, an ExecStop -- must be able to ask the question
    _state_update() asks, rather than attempting the write and crash looping
    on the exception.
    """

    def test_a_single_target_is_not_a_substring_test(self):
        # A state with one target is written as a parenthesised string rather
        # than a one element tuple, so a bare `in` against it accepts any
        # substring of that state's name.
        self.assertEqual(Node.STATE_CREATED,
                         Node.state_targets[Node.STATE_DELETED])
        self.assertTrue(
            Node.transition_permitted(Node.STATE_DELETED, Node.STATE_CREATED))
        self.assertFalse(
            Node.transition_permitted(Node.STATE_DELETED, 'reate'))

    def test_an_undeclared_source_state_permits_nothing(self):
        self.assertFalse(
            Node.transition_permitted('no-such-state', Node.STATE_CREATED))

    def test_an_object_type_with_no_table_permits_nothing(self):
        self.assertIsNone(DatabaseBackedObject.state_targets)
        self.assertFalse(
            DatabaseBackedObject.transition_permitted(
                DatabaseBackedObject.STATE_INITIAL,
                DatabaseBackedObject.STATE_CREATED))

    def test_the_validator_refuses_an_undeclared_transition(self):
        # The substring normalisation must not have loosened the check.
        self.assertFalse(
            Node.transition_permitted(Node.STATE_DELETED, Node.STATE_DEGRADED))

    def test_a_state_with_no_targets_permits_nothing(self):
        # A terminal state's entry is written as None rather than as an empty
        # collection, and dict.get() returns a present None instead of its
        # default, so the raw value is not iterable at all (issue 5313).
        #
        # The key here is deliberately not deleted: _state_update()'s undelete
        # guard refuses a transition out of deleted before the table is read,
        # so a test written on that key would answer False without this
        # predicate ever seeing the None.
        class TerminalWhenCreated(DatabaseBackedObject):
            state_targets = {
                None: (DatabaseBackedObject.STATE_CREATED,),
                DatabaseBackedObject.STATE_CREATED: None,
            }

        self.assertFalse(
            TerminalWhenCreated.transition_permitted(
                DatabaseBackedObject.STATE_CREATED,
                DatabaseBackedObject.STATE_DELETED))
        # ... and the rest of the table still answers.
        self.assertTrue(
            TerminalWhenCreated.transition_permitted(
                None, DatabaseBackedObject.STATE_CREATED))


class StateRefusalMessageTestCase(base.ShakenFistTestCase):
    """A refused transition says, in words, what it refused.

    Issue 5317: both raises in _state_update() handed the format string and
    its arguments to the exception as separate arguments, so str() rendered
    the argument tuple with the format string unexpanded. The sentence an
    operator greps -- 'Invalid state change from deleted to degraded' --
    appeared nowhere in the log stream or in the recorded exception, and the
    signature of ten crash looping daemons could only be found by searching
    for the format string itself. One caller also matched on the text, and
    therefore never matched.
    """

    def _refuse(self, from_state, to_state):
        data = NodeData(
            uuid='12345678-1234-4321-8234-123456789012',
            fqdn='node1.example.com', ip='10.0.0.1',
            version=Node.current_version)
        n = Node(data)
        with mock.patch('shakenfist.mariadb.get_state',
                        return_value=State(value=from_state, update_time=1)):
            try:
                n.state = to_state
            except exceptions.InvalidStateException as e:
                return str(e)
        self.fail('%s -> %s was not refused' % (from_state, to_state))

    def test_the_node_refusal_reads_as_a_sentence(self):
        # The signature from sf-1, verbatim: this is the string the runbook
        # and the Loki query now match on.
        self.assertEqual(
            'Invalid state change from deleted to degraded for '
            'object=node uuid=12345678-1234-4321-8234-123456789012',
            self._refuse(Node.STATE_DELETED, Node.STATE_DEGRADED))

    def test_the_undelete_refusal_reads_as_a_sentence(self):
        # The other raise, which every type but a node reaches first.
        b = Blob(BlobData(
            uuid='12345678-1234-4321-8234-123456789012', modified=1,
            fetched_at=1, version=Blob.current_version))
        with mock.patch('shakenfist.eventlog.add_event'), \
                mock.patch('shakenfist.mariadb.get_state',
                           return_value=State(
                               value=DatabaseBackedObject.STATE_DELETED,
                               update_time=1)):
            try:
                b.state = DatabaseBackedObject.STATE_CREATED
            except exceptions.InvalidStateException as e:
                message = str(e)
            else:
                self.fail('deleted -> created was not refused')
        self.assertEqual(
            'Invalid state change from deleted to created for '
            'object=blob uuid=12345678-1234-4321-8234-123456789012',
            message)


def _classes_with_state_targets():
    """Every object class in the package which declares a transition table.

    Found by import rather than by a list, because a list is a thing to
    forget: the audit below is only a floor if an object type added later is
    in it without anyone remembering. The package sources are read for the
    same reason test_error_state_reasons.py reads them -- tox installs a
    wheel, and discovery is what puts this checkout first.
    """
    package_root = os.path.dirname(os.path.abspath(baseobject.__file__))
    for dirpath, dirnames, filenames in os.walk(package_root):
        dirnames[:] = [d for d in dirnames
                       if d not in ('tests', 'deploy', '__pycache__')]
        for filename in sorted(filenames):
            if not filename.endswith('.py'):
                continue
            path = os.path.join(dirpath, filename)
            with open(path) as f:
                if 'state_targets' not in f.read():
                    continue
            relative = os.path.relpath(path, package_root)[:-3]
            module = 'shakenfist'
            if relative != '__init__':
                module += '.' + relative.replace(os.sep, '.')
            importlib.import_module(module)

    def descendants(cls):
        for subclass in cls.__subclasses__():
            yield subclass
            yield from descendants(subclass)

    classes = {}
    for cls in descendants(DatabaseBackedObject):
        # Synthetic classes declared by the tests are excluded: several of
        # them hold a deliberately odd table.
        if cls.state_targets and '.tests.' not in cls.__module__:
            classes[f'{cls.__module__}.{cls.__name__}'] = cls
    return classes


class StateTargetsTotalityTestCase(base.ShakenFistTestCase):
    """transition_permitted() answers for every table in the tree.

    The predicate exists so a caller which must not raise can ask whether a
    write would be refused, so a table entry it cannot read is not a latent
    formatting problem but a TypeError at that caller (issue 5313). The
    tables hold three shapes -- a tuple, a parenthesised bare string and
    None -- and this asserts the predicate is total over all of them as they
    actually are, rather than requiring the tables to pick one.
    """

    def setUp(self):
        super().setUp()
        self.classes = _classes_with_state_targets()
        # The walk finding nothing would pass every assertion below.
        self.assertGreater(len(self.classes), 10)

    def test_no_table_entry_raises(self):
        for name, cls in sorted(self.classes.items()):
            for from_state in cls.state_targets:
                self.assertFalse(
                    cls.transition_permitted(from_state, 'no-such-state'),
                    f'{name} permits a transition from {from_state} to a '
                    'state which does not exist')

    def test_every_declared_target_is_permitted(self):
        for name, cls in sorted(self.classes.items()):
            for from_state, targets in cls.state_targets.items():
                if targets is None:
                    continue
                if isinstance(targets, str):
                    targets = (targets,)
                for target in targets:
                    self.assertTrue(
                        cls.transition_permitted(from_state, target),
                        f'{name} refuses the transition from {from_state} to '
                        f'{target} which its own table declares')


class ErrorMessageRoundTripTestCase(base.ShakenFistTestCase):
    """The error message must survive a database round trip for object
    types without an attribute persistence override. Before issue 3899
    every type except Instance silently discarded it."""

    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

        add_event = mock.patch('shakenfist.eventlog.add_event')
        add_event.start()
        self.addCleanup(add_event.stop)

    def test_agent_operation_error_message_round_trips(self):
        aop = AgentOperation.new(
            'aaaabbbb-0000-4000-8000-00000000000a', 'ci',
            'aaaabbbb-0000-4000-8000-00000000000b',
            [{'command': 'execute'}])
        aop.state = AgentOperation.STATE_ERROR
        aop.error = 'preflight failure, blob missing'

        refetched = AgentOperation.from_db(
            'aaaabbbb-0000-4000-8000-00000000000a')
        self.assertEqual('preflight failure, blob missing', refetched.error)

        # Grouping references requires a flask request context, which is
        # not what this test is about
        with mock.patch(
                'shakenfist.operations.agentoperation.'
                'references_to_grouped_dict', return_value={}):
            self.assertEqual(
                'preflight failure, blob missing',
                refetched.external_view()['error_message'])

    def test_agent_operation_error_message_cleared_by_transition(self):
        aop = AgentOperation.new(
            'aaaabbbb-0000-4000-8000-00000000000c', 'ci',
            'aaaabbbb-0000-4000-8000-00000000000d',
            [{'command': 'execute'}])
        aop.state = AgentOperation.STATE_ERROR
        aop.error = 'went wrong'
        aop.state = AgentOperation.STATE_DELETED

        refetched = AgentOperation.from_db(
            'aaaabbbb-0000-4000-8000-00000000000c')
        self.assertIsNone(refetched.error)


class MissingObjectTestObject(DatabaseBackedObject):
    @classmethod
    def _db_get(cls, object_uuid):
        return None


class FromDbMissingObjectTestCase(base.ShakenFistTestCase):
    """A missing object is an ordinary outcome of from_db(), so the audit
    event it emits must not be logged as an error. All unsuppressed call
    sites share the one 'attempt to lookup non-existent object' log
    signature, which made it untriageable at ERROR (issue 3906)."""

    @mock.patch('shakenfist.eventlog.add_event')
    def test_missing_object_audit_is_not_an_error(self, mock_add_event):
        self.assertIsNone(MissingObjectTestObject.from_db(
            '12345678-1234-4321-8234-123456789012'))

        mock_add_event.assert_called_once()
        args, kwargs = mock_add_event.call_args
        self.assertEqual('attempt to lookup non-existent object', args[3])
        self.assertIn('caller', kwargs.get('extra', {}))
        self.assertFalse(kwargs.get('log_as_error', False))

    @mock.patch('shakenfist.eventlog.add_event')
    def test_missing_object_audit_can_be_suppressed(self, mock_add_event):
        self.assertIsNone(MissingObjectTestObject.from_db(
            '12345678-1234-4321-8234-123456789012',
            suppress_failure_audit=True))

        mock_add_event.assert_not_called()

    def test_overridden_from_db_audit_is_not_an_error(self):
        """Blob, Artifact, Namespace, Upload, Node and DnsMasq carry their
        own copies of the from_db() missing-object audit, so they must not
        log it as an error either (issue 3906)."""
        for cls, add_event_target in (
                (Blob, 'shakenfist.blob.add_event'),
                (Artifact, 'shakenfist.artifact.add_event'),
                (Namespace, 'shakenfist.namespace.add_event'),
                (Upload, 'shakenfist.eventlog.add_event'),
                (Node, 'shakenfist.node.add_event'),
                (DnsMasq, 'shakenfist.eventlog.add_event')):
            with mock.patch.object(cls, '_db_get', return_value=None), \
                    mock.patch(add_event_target) as mock_add_event:
                self.assertIsNone(cls.from_db(
                    '12345678-1234-4321-8234-123456789012'))

                mock_add_event.assert_called_once()
                args, kwargs = mock_add_event.call_args
                self.assertEqual(
                    'attempt to lookup non-existent object', args[3],
                    cls.__name__)
                self.assertFalse(
                    kwargs.get('log_as_error', False), cls.__name__)


class InMemoryStateTestObject(DatabaseBackedObject):
    state_targets = {
        None: (DatabaseBackedObject.STATE_CREATED, ),
        DatabaseBackedObject.STATE_CREATED: (
            DatabaseBackedObject.STATE_DELETED,
            DatabaseBackedObject.STATE_ERROR),
        DatabaseBackedObject.STATE_ERROR: (),
        DatabaseBackedObject.STATE_DELETED: (),
    }


class InMemoryOnlyStateTestCase(base.ShakenFistTestCase):
    """In-memory only objects must never read or write primary state in
    MariaDB. A state row written by an in-memory object leaks forever:
    hard_delete() early-returns for in-memory objects and state-driven
    iterators skip objects with no static row, so nothing can remove it
    (issue 3532)."""

    @mock.patch('shakenfist.mariadb.set_state')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_in_memory_state_never_touches_mariadb(
            self, mock_get_state, mock_set_state):
        d = InMemoryStateTestObject(
            '12345678-1234-4321-8234-123456789012', in_memory_only=True)
        self.assertIsNone(d.state.value)

        d.state = DatabaseBackedObject.STATE_CREATED
        self.assertEqual(DatabaseBackedObject.STATE_CREATED, d.state.value)

        d.state = DatabaseBackedObject.STATE_DELETED
        self.assertEqual(DatabaseBackedObject.STATE_DELETED, d.state.value)

        mock_get_state.assert_not_called()
        mock_set_state.assert_not_called()

    @mock.patch('shakenfist.mariadb.set_state')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_in_memory_state_still_validates_transitions(
            self, mock_get_state, mock_set_state):
        d = InMemoryStateTestObject(
            '12345678-1234-4321-8234-123456789012', in_memory_only=True)

        with testtools.ExpectedException(exceptions.InvalidStateException):
            d.state = DatabaseBackedObject.STATE_DELETED

        mock_get_state.assert_not_called()
        mock_set_state.assert_not_called()

    @mock.patch('shakenfist.mariadb.set_state')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_in_memory_error_never_touches_mariadb(
            self, mock_get_state, mock_set_state):
        d = InMemoryStateTestObject(
            '12345678-1234-4321-8234-123456789012', in_memory_only=True)
        d.state = DatabaseBackedObject.STATE_CREATED
        d.state = DatabaseBackedObject.STATE_ERROR

        d.error = 'in memory error'
        self.assertEqual('in memory error', d.error)

        mock_get_state.assert_not_called()
        mock_set_state.assert_not_called()


class NewerVersionTestObject(DatabaseBackedObject):
    object_type = 'newerversiontest'
    initial_version = 1
    current_version = 3

    def _upgrade_step_1_to_2(self, static_values):
        static_values['stepped'] = True


class NewerVersionTestData(pydantic.BaseModel):
    uuid: str
    version: int


class NewerVersionPydanticTestObject(DatabaseBackedObject):
    object_type = 'newerversionpydantictest'
    initial_version = 1
    current_version = 3

    @classmethod
    def _upgrade_step_1_to_2(cls, values):
        values['stepped'] = True


class UpgradeFromNewerNodeTestCase(base.ShakenFistTestCase):
    """Reading a row written by an already-upgraded node (issue 3857).

    Half of a rolling upgrade is a node reading rows a newer node
    wrote: new() writes cls.current_version from the moment a rolled
    node starts, whatever the cluster minimum is. There is no step
    which walks a version downwards, so this has to be refused, and
    said clearly -- it used to raise AttributeError from inside a loop
    hunting for an upgrade step that cannot exist.
    """

    def _object(self):
        return NewerVersionTestObject.__new__(NewerVersionTestObject)

    def test_a_newer_version_is_refused_by_name(self):
        with testtools.ExpectedException(
                exceptions.ObjectFromNewerNodeException):
            self._object().upgrade(
                {'uuid': 'cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1',
                 'version': 4})

    def test_the_refusal_names_both_versions(self):
        try:
            self._object().upgrade(
                {'uuid': 'cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1',
                 'version': 4})
        except exceptions.ObjectFromNewerNodeException as e:
            self.assertIn('version 4', str(e))
            self.assertIn('version 3', str(e))
            self.assertIn('cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1', str(e))
            self.assertIn('of object type newerversiontest', str(e))
        else:
            self.fail('a newer object version was not refused')

    def test_a_missing_intermediate_step_is_an_upgrade_exception(self):
        # The guard this fix made reachable: version 2 is below ours, so
        # it is a genuinely missing step rather than a newer row. It
        # used to raise AttributeError before the guard could run. The
        # message is matched because ObjectFromNewerNodeException is an
        # UpgradeException too, and the type alone cannot tell them apart.
        with testtools.ExpectedException(
                exceptions.UpgradeException,
                'Upgrade step _upgrade_step_2_to_3 is missing'):
            self._object().upgrade(
                {'uuid': 'cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1',
                 'version': 2})

    def test_an_older_version_with_a_step_still_upgrades(self):
        static_values = {'uuid': 'cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1',
                         'version': 1}
        with testtools.ExpectedException(exceptions.UpgradeException):
            # Walks 1 -> 2 with the step this class defines, and only
            # then runs out of steps at 2 -> 3.
            self._object().upgrade(static_values)
        self.assertTrue(static_values['stepped'])

    def test_the_current_version_is_a_no_op(self):
        # Why the comparison is > rather than >=: a row already at our
        # version never reaches it, because upgrade() returns early.
        # The two spellings are therefore indistinguishable, which a
        # mutation check confirmed.
        static_values = {'uuid': 'cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1',
                         'version': 3}
        self._object().upgrade(static_values)
        self.assertEqual(3, static_values['version'])
        self.assertNotIn('stepped', static_values)

    def test_the_pydantic_path_refuses_a_newer_version(self):
        data = NewerVersionTestData(
            uuid='cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1', version=4)
        with testtools.ExpectedException(
                exceptions.ObjectFromNewerNodeException,
                '.*version 3 of object type newerversionpydantictest'):
            NewerVersionPydanticTestObject.upgrade_pydantic_data(
                data, NewerVersionTestData)

    def test_the_pydantic_path_still_reports_a_missing_step(self):
        data = NewerVersionTestData(
            uuid='cf3f8aa6-9e1d-4a23-9f6c-2a0a2f43c0a1', version=2)
        with testtools.ExpectedException(
                exceptions.UpgradeException,
                'Upgrade step _upgrade_step_2_to_3 is missing'):
            NewerVersionPydanticTestObject.upgrade_pydantic_data(
                data, NewerVersionTestData)


class ValidObjectRefTestCase(base.ShakenFistTestCase):
    """A null or non-string ref answers "not found" everywhere (issue 4223).

    The pushed-down from_db_by_ref implementations hand the ref to
    ObjectFilterCriteria as a name, which reads None as *no name filter*,
    so an unguarded null ref resolved to an arbitrary active object in
    the namespace. valid_object_ref() is the shared guard."""

    def test_valid_object_ref(self):
        self.assertTrue(baseobject.valid_object_ref('a-name'))
        self.assertTrue(baseobject.valid_object_ref(
            '12345678-1234-4321-8234-123456789012'))

        for object_ref in (None, '', False, 0, 42, uuid.uuid4(), {}, []):
            self.assertFalse(
                baseobject.valid_object_ref(object_ref), repr(object_ref))

    def test_generic_from_db_by_ref_null_ref_returns_none(self):
        """The generic lookup answers None without reaching filter(),
        which would raise NotImplementedError on this bare test class."""
        for object_ref in (None, '', False, 0):
            self.assertIsNone(MissingObjectTestObject.from_db_by_ref(
                object_ref, namespace='tenant-a'))
