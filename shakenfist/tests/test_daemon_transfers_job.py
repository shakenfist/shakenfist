# Copyright 2026 Michael Still and contributors

import os
import shutil
import socket
import tempfile
from unittest import mock

from shakenfist.daemons import daemon
from shakenfist.daemons.transfers import main as transfers_main
from shakenfist.schema.blob_transfer import BlobTransfer
from shakenfist.tests import base


class TransferJobOrderingTestCase(base.ShakenFistTestCase):
    def test_listen_before_publishing_created(self):
        # The requesting node polls get_blob_transfer and connects the moment
        # it sees the CREATED row, so the server must already be listening
        # when that row is written. A socket which is bound but not yet
        # listening refuses the connection, and the client's four retries all
        # land in the same window. See issue #4515.
        transfer = mock.MagicMock()
        transfer.transfer_name = 't1'
        transfer.source_node = 'sf-2'
        transfer.external_view.return_value = {}

        # Construct a TransferJob without running __init__ (which touches the
        # filesystem via clear_abort_path). execute() only reads the
        # attributes set below.
        job = transfers_main.TransferJob.__new__(transfers_main.TransferJob)
        job.transfer = transfer
        job.abort_path = '/run/sf/_test.abort'

        order = []
        server = mock.MagicMock()
        server.getsockname.return_value = ('192.0.2.1', 12345)
        server.listen.side_effect = lambda *args: order.append('listen')
        # End execute() at accept(): the ordering under test is before it.
        server.accept.side_effect = socket.timeout

        with mock.patch(
                'shakenfist.daemons.transfers.main.socket.socket',
                return_value=server), \
                mock.patch(
                    'shakenfist.daemons.transfers.main.mariadb') as mock_mdb, \
                mock.patch('shakenfist.daemons.transfers.main.config'), \
                mock.patch.object(transfers_main, 'ACCEPT_TIMEOUT_SECONDS', 0):
            mock_mdb.update_blob_transfer.side_effect = \
                lambda *args, **kwargs: order.append('update_blob_transfer')
            job.execute()

        self.assertEqual(['listen', 'update_blob_transfer'], order)
        mock_mdb.delete_blob_transfer.assert_called_once_with('sf-2', 't1')


def _job():
    transfer = mock.MagicMock()
    transfer.transfer_name = 't1'
    transfer.source_node = 'sf-2'
    job = transfers_main.TransferJob.__new__(transfers_main.TransferJob)
    job.transfer = transfer
    job.abort_path = '/run/sf/_test.abort'
    return job


class TransferJobAcceptTestCase(base.ShakenFistTestCase):
    """The wait for the peer must see the abort path.

    It used to be one blocking accept() with a 30 second timeout, so a worker
    waiting for its peer outlived SIGTERM and systemd SIGKILLed sf-transfers
    at its 30 second stop timeout, skipping the transfer row cleanup (#4524).
    """

    def _accept(self, accept_effects, aborted=False, clock=None):
        server = mock.MagicMock()
        server.accept.side_effect = accept_effects
        with mock.patch('shakenfist.daemons.transfers.main.os.path.exists',
                        side_effect=lambda path: aborted and path == '/run/sf/_test.abort'), \
                mock.patch('shakenfist.daemons.transfers.main.time.monotonic',
                           side_effect=clock or (lambda: 0)):
            result = _job()._accept(server, mock.MagicMock())
        return result, server

    def test_an_abort_ends_the_wait_at_the_next_poll(self):
        # The clock never moves, so only the abort path can end this wait.
        result, server = self._accept([socket.timeout] * 3, aborted=True)
        self.assertIsNone(result)
        self.assertEqual(1, server.accept.call_count)

    def test_the_wait_still_ends_at_its_deadline(self):
        clock = iter([0, 10, 20, transfers_main.ACCEPT_TIMEOUT_SECONDS])
        result, server = self._accept([socket.timeout] * 5, clock=lambda: next(clock))
        self.assertIsNone(result)
        self.assertEqual(3, server.accept.call_count)

    def test_a_connection_after_some_polls_is_returned(self):
        conn = (mock.MagicMock(), ('192.0.2.2', 4000))
        result, server = self._accept([socket.timeout, socket.timeout, conn])
        self.assertEqual(conn, result)

    def test_each_poll_is_short_enough_to_fit_the_stop_timeout(self):
        # A waiting transfer only sees the stop between polls, and the pool
        # daemon abandons workers which have not stopped WORKER_STOP_GRACE
        # after it asked, so a poll has to be a small fraction of the grace.
        self.assertLessEqual(transfers_main.ACCEPT_POLL_SECONDS * 4, daemon.WORKER_STOP_GRACE)
        self.assertLess(transfers_main.ACCEPT_POLL_SECONDS, transfers_main.ACCEPT_TIMEOUT_SECONDS)


class TransferJobTokenTestCase(base.ShakenFistTestCase):
    """The inbound connection is authenticated against the row's token.

    The token is a SecretStr (issue 4961), and a SecretStr never
    compares equal to a str, so the comparison in execute() has to
    unwrap. These tests drive a real BlobTransfer rather than a
    MagicMock so a missing unwrap fails here: without it the matching
    token is refused as well as the wrong one, and transfers stop
    working cluster wide.
    """

    TOKEN = 'the-real-transfer-token'

    def _transfer(self):
        return BlobTransfer(
            source_node='sf-2',
            transfer_name='t1',
            requesting_node='192.0.2.2',
            blob_uuid='blob-uuid-456',
            token=self.TOKEN,
            server_state='initial',
            port=None,
            percentage=0.0,
            created_at=1234567890.0,
            updated_at=1234567890.0
        )

    def _execute(self, presented):
        """Run execute() with a peer presenting this token, return the bytes."""
        blob_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, blob_dir)
        blob_path = os.path.join(blob_dir, 'blob-uuid-456')
        with open(blob_path, 'wb') as f:
            f.write(b'x' * 100)

        job = transfers_main.TransferJob.__new__(transfers_main.TransferJob)
        job.transfer = self._transfer()
        job.abort_path = os.path.join(blob_dir, '_absent.abort')

        conn = mock.MagicMock()
        conn.recv.return_value = presented.encode('utf-8')
        server = mock.MagicMock()
        server.getsockname.return_value = ('192.0.2.1', 12345)
        server.accept.return_value = (conn, ('192.0.2.2', 4000))

        with mock.patch(
                'shakenfist.daemons.transfers.main.socket.socket',
                return_value=server), \
                mock.patch('shakenfist.daemons.transfers.main.mariadb'), \
                mock.patch('shakenfist.daemons.transfers.main.config'), \
                mock.patch(
                    'shakenfist.blob.Blob.filepath', return_value=blob_path):
            job.execute()

        # sendall, not send: execute() must not count a short write as a
        # whole chunk, and a test which read send() would pass either way.
        conn.send.assert_not_called()
        return b''.join(call.args[0] for call in conn.sendall.call_args_list)

    def test_the_matching_token_is_accepted(self):
        self.assertEqual(b'x' * 100, self._execute(self.TOKEN))

    def test_a_wrong_token_sends_nothing(self):
        self.assertEqual(b'', self._execute('not-the-token'))

    def test_the_redacted_rendering_is_not_accepted(self):
        # str() of a SecretStr is '**********'. A peer presenting that
        # must not be let in, which is what an unwrap on the wrong side
        # of the comparison would do.
        self.assertEqual(b'', self._execute(str(self._transfer().token)))


class TransferJobRequesterGoneTestCase(base.ShakenFistTestCase):
    """A requester which goes away is a log line, not a recorded exception.

    sf-queues abandons its workers when it restarts, so the node which
    asked for a blob can disappear mid-transfer. The send then raised
    out of the worker thread, and the process recorded an exception for
    an event which needs nothing from an operator -- the transfer row is
    removed either way, and the requester asks again when it wants the
    blob (issue #5508).
    """

    TOKEN = 'the-real-transfer-token'
    BLOB_UUID = 'blob-uuid-456'
    REQUESTING_NODE = '192.0.2.2'

    def _transfer(self):
        return BlobTransfer(
            source_node='sf-2',
            transfer_name='t1',
            requesting_node=self.REQUESTING_NODE,
            blob_uuid=self.BLOB_UUID,
            token=self.TOKEN,
            server_state='initial',
            port=None,
            percentage=0.0,
            created_at=1234567890.0,
            updated_at=1234567890.0
        )

    def _execute(self, sendall_effects=None, recv_effects=None, blob_size=24000):
        """Run execute() against a peer which behaves as described.

        Returns the connection, the mocked mariadb module and the
        mocked logger, so a test can say what was sent, what was
        cleaned up and what was said about it.
        """
        blob_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, blob_dir)
        blob_path = os.path.join(blob_dir, self.BLOB_UUID)
        with open(blob_path, 'wb') as f:
            f.write(b'x' * blob_size)

        job = transfers_main.TransferJob.__new__(transfers_main.TransferJob)
        job.transfer = self._transfer()
        job.abort_path = os.path.join(blob_dir, '_absent.abort')

        conn = mock.MagicMock()
        if recv_effects:
            conn.recv.side_effect = recv_effects
        else:
            conn.recv.return_value = self.TOKEN.encode('utf-8')
        if sendall_effects:
            conn.sendall.side_effect = sendall_effects

        server = mock.MagicMock()
        server.getsockname.return_value = ('192.0.2.1', 12345)
        server.accept.return_value = (conn, (self.REQUESTING_NODE, 4000))

        with mock.patch(
                'shakenfist.daemons.transfers.main.socket.socket',
                return_value=server), \
                mock.patch(
                    'shakenfist.daemons.transfers.main.mariadb') as mock_mdb, \
                mock.patch('shakenfist.daemons.transfers.main.config'), \
                mock.patch.object(transfers_main, 'LOG') as log, \
                mock.patch(
                    'shakenfist.blob.Blob.filepath', return_value=blob_path):
            job.execute()

        return conn, mock_mdb, log

    def _messages(self, log):
        """The messages logged through the mocked module logger."""
        return [call.args[0] for call in log.mock_calls
                if call.args and isinstance(call.args[0], str)]

    def _assert_named_the_transfer(self, log, *fragments):
        matching = [m for m in self._messages(log)
                    if self.BLOB_UUID in m and self.REQUESTING_NODE in m]
        self.assertEqual(
            1, len(matching),
            'expected exactly one line naming the blob and the requester, '
            f'got {self._messages(log)}')
        for fragment in fragments:
            self.assertIn(fragment, matching[0])

    def test_a_reset_mid_transfer_is_logged_not_raised(self):
        # The traceback in issue #5508 ends at this send. execute() must
        # return normally, so nothing reaches the thread excepthook and
        # nothing is recorded to /srv/shakenfist/exceptions.
        conn, mock_mdb, log = self._execute(
            sendall_effects=[None,
                             ConnectionResetError(104, 'Connection reset by peer')])
        self.assertEqual(2, conn.sendall.call_count)
        self._assert_named_the_transfer(log, '8000 of 24000 bytes')
        mock_mdb.delete_blob_transfer.assert_called_once_with('sf-2', 't1')

    def test_a_broken_pipe_mid_transfer_is_logged_not_raised(self):
        # The same disconnect, reported as EPIPE because the kernel has
        # already seen the peer's RST.
        conn, mock_mdb, log = self._execute(
            sendall_effects=[BrokenPipeError(32, 'Broken pipe')])
        self._assert_named_the_transfer(log, '0 of 24000 bytes')
        mock_mdb.delete_blob_transfer.assert_called_once_with('sf-2', 't1')

    def test_the_connection_is_closed_when_the_requester_goes_away(self):
        conn, _, _ = self._execute(
            sendall_effects=[ConnectionResetError(104, 'Connection reset by peer')])
        conn.close.assert_called_once_with()

    def test_a_reset_before_the_token_is_logged_not_raised(self):
        # A requester which dies between connect() and its greeting is
        # the same event one step earlier, and the recv is its raise
        # site.
        conn, mock_mdb, log = self._execute(
            recv_effects=[ConnectionResetError(104, 'Connection reset by peer')])
        conn.sendall.assert_not_called()
        self._assert_named_the_transfer(log, 'before presenting a token')
        mock_mdb.delete_blob_transfer.assert_called_once_with('sf-2', 't1')

    def test_an_undisturbed_transfer_still_completes(self):
        # The floor the guards above must not move: every byte is sent,
        # the progress updates happen, and the row is removed.
        conn, mock_mdb, log = self._execute()
        self.assertEqual(
            b'x' * 24000,
            b''.join(call.args[0] for call in conn.sendall.call_args_list))
        self.assertIn('Transfer complete or aborted, sent 24000 bytes',
                      self._messages(log))
        mock_mdb.delete_blob_transfer.assert_called_once_with('sf-2', 't1')
