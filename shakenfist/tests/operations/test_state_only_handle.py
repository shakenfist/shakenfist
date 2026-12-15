# Copyright 2026 Michael Still and contributors
"""The operator repair handle for an operation whose header has gone.

Issue 5281 left a ``cluster_operations`` row deleted while the
``object_states`` row still said "queued", which gated the target
network for ever: nothing would run the operation, no reaper could see
it -- the orphan pass drives from ``cluster_operations`` -- and
``from_db()``, which reads the same table, could not hydrate it to abort
it either. Issue 5282 is the operator CLI which follows, and these tests
pin the one thing it needs from the object layer: that the handle can
still make the transition, with the state machine's validation.
"""

import time

from shakenfist.exceptions import InvalidStateException
from shakenfist import mariadb
from shakenfist.operations.net_op import NetOp
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


OP_UUID = 'aabbccdd-1234-5678-abcd-000000000001'


class StateOnlyHandleTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def _seed_state(self, state_value='queued'):
        self.mock_mariadb.mariadb_states[f'net_op/{OP_UUID}'] = {
            'object_type': 'net_op',
            'object_uuid': OP_UUID,
            'state_value': state_value,
            'update_time': time.time() - 600.0,
            'message': None,
        }

    def test_from_db_cannot_reach_a_headerless_operation(self):
        self._seed_state()
        self.assertIsNone(
            NetOp.from_db(OP_UUID, suppress_failure_audit=True))

    def test_the_handle_carries_the_type_and_uuid(self):
        op = NetOp.state_only_handle(OP_UUID)
        self.assertEqual(ObjectType.NET_OP, op.object_type)
        self.assertEqual(OP_UUID, str(op.uuid))

    def test_abort_records_the_reason_on_the_state_row(self):
        self._seed_state()

        NetOp.state_only_handle(OP_UUID).abort('operator cleared this')

        state = mariadb.get_state(ObjectType.NET_OP, OP_UUID)
        self.assertEqual('abort', state.value)
        self.assertEqual('operator cleared this', state.message)

    def test_abort_works_on_an_executing_operation(self):
        self._seed_state(state_value='executing')

        NetOp.state_only_handle(OP_UUID).abort('operator cleared this')

        state = mariadb.get_state(ObjectType.NET_OP, OP_UUID)
        self.assertEqual('abort', state.value)

    def test_abort_is_refused_from_a_terminal_state(self):
        self._seed_state(state_value='complete')

        op = NetOp.state_only_handle(OP_UUID)
        self.assertRaises(InvalidStateException, op.abort, 'too late')

        state = mariadb.get_state(ObjectType.NET_OP, OP_UUID)
        self.assertEqual('complete', state.value)
