# Copyright 2026 Michael Still and contributors

"""The database daemon's shutdown record swallows nothing by message text.

Issue 5302 removed a workaround from ``daemon.record_exit()`` which caught an
``InvalidStateException`` and re-raised it unless its message began with
'Invalid state change from stopping to degraded'. The database daemon
overrides ``record_exit()`` and carried its own copy, which issue 5302 did not
reach.

That copy had never swallowed anything. The exception was raised with its
format arguments unexpanded, so ``str()`` rendered the argument tuple and
began with '(' -- the prefix never matched, and every refusal was re-raised
out of the ExecStop of a node the reconcile could not leave. sf-1 recorded 590
sf-database exits that way in 95 minutes (issue 5317).

Both halves are pinned here: the refusal propagates, because
``set_daemon_state()`` now attempts only transitions ``state_targets``
declares and there is nothing left to swallow, and the shutdown event is not
written when the state write failed.
"""

from unittest import mock

import testtools

from shakenfist.daemons.database import main as database_main
from shakenfist.exceptions import InvalidStateException
from shakenfist.tests import base


class DatabaseDaemonRecordExitTestCase(base.ShakenFistTestCase):
    def _record_exit(self, node):
        """Call Monitor.record_exit() without building a Monitor.

        A Monitor binds a metrics server and a gRPC server in __init__, and
        record_exit() reads nothing off self but the daemon name.
        """
        monitor = mock.MagicMock()
        monitor.daemon_name = 'database'
        with mock.patch.object(
                database_main.Node, 'from_db', return_value=node), \
                mock.patch.object(database_main, 'send_systemd_status'):
            database_main.Monitor.record_exit(monitor)

    def test_a_refused_state_write_is_not_swallowed(self):
        node = mock.MagicMock()
        node.set_daemon_state.side_effect = InvalidStateException(
            'Invalid state change from stopping to degraded for '
            'object=node uuid=12345678-1234-4321-8234-123456789012')

        with testtools.ExpectedException(InvalidStateException):
            self._record_exit(node)

        # And in particular it is not swallowed now that the message reads as
        # a sentence, which is what the prefix this replaced was written for.
        node.add_event.assert_not_called()

    def test_an_ordinary_exit_records_the_event(self):
        node = mock.MagicMock()
        self._record_exit(node)
        node.set_daemon_state.assert_called_once_with(
            'database', database_main.Node.DAEMON_STATE_STOPPED)
        node.add_event.assert_called_once()

    def test_a_node_with_no_record_records_nothing(self):
        self._record_exit(None)
