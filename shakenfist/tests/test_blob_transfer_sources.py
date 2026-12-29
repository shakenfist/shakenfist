# Copyright 2026 Michael Still and contributors
#
# Which of a blob's locations can actually serve a transfer.
#
# Split from test_blob.py, which these tests took past the source size
# threshold, and kept beside test_blob_replication_accounting.py: the fetch
# path and the replicator ask the same question of a node and are tested
# apart from the rest of Blob.

import os
import random
import tempfile
from unittest import mock

from shakenfist.schema.blob_data import BlobData
from shakenfist.tests import base
from shakenfist import blob
from shakenfist import exceptions
from shakenfist.util import credentials


class _TransferAttempted(Exception):
    """Raised where a transfer row would be written, to stop the test."""


class AttemptTransferSourceTestCase(base.ShakenFistTestCase):
    """A blob is fetched only from a node which can actually serve it.

    That takes two questions, because each covers a failure the other
    cannot. Node.in_service excludes a node the cluster has given up on,
    including one which died without saying so; the transfers daemon state
    excludes a node which is in service but cannot serve. A stopped node
    keeps its BLOB_LOCATION rows either way, and 'stopping' and 'stopped'
    are in neither Node.ACTIVE_STATES nor Node.INACTIVE_STATES, so no
    single set of states says which locations are usable.
    """

    BLOB_UUID = '3f1c8b7e-5a2d-4c9e-8b61-2d7e4f9a0c33'

    def setUp(self):
        super().setUp()
        self.shuffle_saw = []

    def _blob(self):
        return blob.Blob(BlobData(
            uuid=self.BLOB_UUID,
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version))

    def _node(self, fqdn, node_state, transfers_state):
        n = mock.MagicMock()
        n.fqdn = fqdn
        n.state = mock.MagicMock(value=node_state)
        n.get_daemon_state.return_value = mock.MagicMock(
            value=transfers_state)
        # Derived rather than set, so this fake cannot disagree with
        # Node.in_service about a state: a MagicMock answers every
        # attribute it was not given with a truthy mock, which would make
        # the filter below it look like it was passing.
        n.in_service = node_state in blob.Node.ACTIVE_STATES
        return n

    def _run(self, locations, nodes):
        """nodes maps an fqdn to the node the database would return.

        Each list handed to random.shuffle() is appended to self.shuffle_saw.
        """
        b = self._blob()
        written = []

        def record_shuffle(candidates):
            # A copy, because shuffle() works in place; the order is left
            # alone so each test stays deterministic.
            self.shuffle_saw.append(list(candidates))

        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        partial = os.path.join(tempdir.name, 'blob.partial')

        def record_transfer(transfer):
            written.append(transfer)
            raise _TransferAttempted()

        def fake_from_db(node_name, suppress_failure_audit=False):
            return nodes.get(node_name)

        with mock.patch.object(
                blob.Blob, 'locations', new_callable=mock.PropertyMock,
                return_value=list(locations)), \
                mock.patch.object(blob.Node, 'from_db',
                                  side_effect=fake_from_db), \
                mock.patch.object(blob.Blob, 'ensure_filedir'), \
                mock.patch('shakenfist.blob.random.shuffle',
                           side_effect=record_shuffle), \
                mock.patch('shakenfist.blob.add_event_multi') as events, \
                mock.patch('shakenfist.blob.mariadb.create_blob_transfer',
                           side_effect=record_transfer):
            try:
                b._attempt_transfer([], partial, partial + '.full')
            except Exception as e:
                return e, events, written, partial
            return None, events, written, partial

    def test_a_stopped_source_is_not_a_source(self):
        raised, events, written, partial = self._run(
            ['sf-4'], {'sf-4': self._node('sf-4', 'stopped', None)})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertIn('no online sources', str(raised))
        self.assertEqual([], written)
        self.assertIn(
            'there are no online sources for this blob',
            [c[0][2] for c in events.call_args_list])

        # The refusal happens before the file is created, so it does not
        # leave a zero byte .partial behind for ensure_local() to read as
        # a download in progress.
        self.assertFalse(os.path.exists(partial))

    def test_a_stopping_node_is_not_a_source_even_with_its_daemon_running(self):
        # A stopping node is in neither ACTIVE_STATES nor INACTIVE_STATES
        # and its transfers daemon may still say daemon-running, so only
        # the node state can refuse it.
        raised, events, written, partial = self._run(
            ['sf-10'],
            {'sf-10': self._node('sf-10', 'stopping', 'daemon-running')})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertIn('no online sources', str(raised))
        self.assertEqual([], written)
        self.assertIn(
            'there are no online sources for this blob',
            [c[0][2] for c in events.call_args_list])
        self.assertFalse(os.path.exists(partial))

    def test_a_stopped_transfers_daemon_is_not_a_source(self):
        # What Daemon.record_exit() writes on a graceful stop.
        raised, events, written, partial = self._run(
            ['sf-11'],
            {'sf-11': self._node('sf-11', 'created', 'daemon-stopped')})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertIn('no online sources', str(raised))
        self.assertEqual([], written)
        self.assertIn(
            'there are no online sources for this blob',
            [c[0][2] for c in events.call_args_list])
        self.assertFalse(os.path.exists(partial))

    def test_a_degraded_node_whose_transfers_daemon_runs_is_used(self):
        raised, events, written, partial = self._run(
            ['sf-7'], {'sf-7': self._node('sf-7', 'degraded', 'daemon-running')})
        self.assertIsInstance(raised, _TransferAttempted)
        self.assertEqual('sf-7', written[0].source_node)

    def test_an_online_source_beside_a_stopped_one_is_used(self):
        raised, events, written, partial = self._run(
            ['sf-4', 'sf-6'], {
                'sf-4': self._node('sf-4', 'stopped', None),
                'sf-6': self._node('sf-6', 'created', 'daemon-running')})
        self.assertIsInstance(raised, _TransferAttempted)
        self.assertEqual('sf-6', written[0].source_node)

    def test_a_node_which_has_not_checked_in_is_not_a_source(self):
        raised, events, written, partial = self._run(
            ['sf-9'], {'sf-9': self._node('sf-9', 'initial', None)})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertEqual([], written)

    def test_a_location_naming_a_node_which_is_gone_is_not_a_source(self):
        raised, events, written, partial = self._run(['sf-2'], {})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertEqual([], written)

    def test_a_missing_node_with_a_stale_running_row_is_not_a_source(self):
        # A node which lost power left its transfers row saying
        # daemon-running, because the only writer of that row is the node
        # itself. The cluster daemon's missing branch writes node state and
        # leaves the blob locations alone, so this is what the commonest
        # node failure there is looks like from here.
        raised, events, written, partial = self._run(
            ['sf-5'], {'sf-5': self._node('sf-5', 'missing', 'daemon-running')})
        self.assertIsInstance(raised, exceptions.BlobMissing)
        self.assertEqual([], written)

    def test_the_transfer_token_is_not_drawn_from_the_seeded_stream(self):
        """The token outlives a reader of the same stream's other draws.

        transfer_name is drawn from random_id() -- the `random`
        module's global Mersenne Twister -- and is published in the
        'created transfer request' event, which any authenticated
        namespace can read. The token was the next draw from that same
        stream, so observing one gave a reader with mesh access to the
        source's transfer port a path to the other (issue 5413).
        Seeding is how that is demonstrated: with the stream pinned the
        name repeats and the token does not.
        """
        nodes = {'sf-8': self._node('sf-8', 'created', 'daemon-running')}

        random.seed(5413)
        _, _, first, _ = self._run(['sf-8'], nodes)
        random.seed(5413)
        _, _, second, _ = self._run(['sf-8'], nodes)

        self.assertEqual(
            first[0].transfer_name, second[0].transfer_name,
            'The seed did not reproduce the transfer name, so this test '
            'is not comparing against the stream it claims to.')
        self.assertNotEqual(first[0].token.get_secret_value(),
                            second[0].token.get_secret_value())

    def test_the_transfer_token_is_the_minted_credential(self):
        # The row carries what the handshake will present, and it is
        # the shape credentials.generate_internal_secret() mints: a
        # token the transfers daemon could not compare, or one longer
        # than its single recv(64), refuses every transfer.
        raised, events, written, partial = self._run(
            ['sf-8'], {'sf-8': self._node('sf-8', 'created',
                                          'daemon-running')})
        token = written[0].token.get_secret_value()
        self.assertEqual(credentials.INTERNAL_SECRET_LENGTH, len(token))
        self.assertTrue(all(c in credentials.ALPHABET for c in token))

    def test_an_unreadable_daemon_state_raises_rather_than_dropping_a_source(
            self):
        # The read which did not happen. Dropping the location on it would
        # condemn the blob: BlobMissing is not in ensure_local()'s retry
        # tuple, and the audit event is a durable claim that the blob has no
        # sources anywhere (issue 5419). The transfer is attempted again by
        # the operation-level retry instead.
        n = self._node('sf-12', 'created', None)
        n.get_daemon_state.side_effect = exceptions.DatabaseUnavailable(
            'MariaDB read failed for node_daemon_states transfers')
        raised, events, written, partial = self._run(['sf-12'], {'sf-12': n})

        self.assertIsInstance(raised, exceptions.DatabaseUnavailable)
        self.assertEqual([], written)
        self.assertNotIn(
            'there are no online sources for this blob',
            [c[0][2] for c in events.call_args_list])
        self.assertFalse(os.path.exists(partial))

    def test_two_online_sources_beside_an_offline_one_are_both_candidates(self):
        # shuffle() is replaced by a recorder which leaves the order alone,
        # so locations[0] is whatever survived the filter first, and the
        # list handed to shuffle() shows exactly what the filter kept.
        raised, events, written, partial = self._run(
            ['sf-3', 'sf-4', 'sf-8'], {
                'sf-3': self._node('sf-3', 'created', 'daemon-running'),
                'sf-4': self._node('sf-4', 'stopped', None),
                'sf-8': self._node('sf-8', 'created', 'daemon-running')})
        self.assertIsInstance(raised, _TransferAttempted)
        self.assertIn(written[0].source_node, ['sf-3', 'sf-8'])
        self.assertEqual(['sf-3', 'sf-8'], self.shuffle_saw[-1])
