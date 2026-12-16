from unittest import mock

from shakenfist.daemons.cleaner import main as cleaner_main
from shakenfist.tests import base


class ObserveLocalBlobsGateTestCase(base.ShakenFistTestCase):
    """A node out of service must not re-record the blobs on its disk."""

    def _run(self, from_db_result):
        with mock.patch.object(
                cleaner_main.node.Node, 'from_db',
                return_value=from_db_result) as mock_from_db, \
                mock.patch.object(
                    cleaner_main, 'observe_local_blobs',
                    return_value=3) as mock_observe:
            result = cleaner_main._observe_local_blobs_if_in_service()
            mock_from_db.assert_called_once_with(
                cleaner_main.config.NODE_NAME, suppress_failure_audit=True)
            return result, mock_observe

    def test_inactive_states_do_not_observe(self):
        for state in cleaner_main.node.Node.INACTIVE_STATES:
            result, mock_observe = self._run(
                mock.Mock(state=mock.Mock(value=state)))
            self.assertEqual(0, result, state)
            mock_observe.assert_not_called()

    def test_in_service_node_observes(self):
        result, mock_observe = self._run(mock.Mock(state=mock.Mock(
            value=cleaner_main.node.Node.STATE_CREATED)))
        self.assertEqual(3, result)
        mock_observe.assert_called_once()

    def test_unregistered_node_still_observes(self):
        # A node not registered yet must still record the blobs on its disk.
        result, mock_observe = self._run(None)
        self.assertEqual(3, result)
        mock_observe.assert_called_once()
