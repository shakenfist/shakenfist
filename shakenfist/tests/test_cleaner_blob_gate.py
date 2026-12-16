from unittest import mock

from shakenfist.daemons.cleaner import main as cleaner_main
from shakenfist.tests import base


class ObserveLocalBlobsGateTestCase(base.ShakenFistTestCase):
    """A node out of service must not re-record the blobs on its disk."""

    def _run(self, state):
        with mock.patch.object(
                cleaner_main.node.Node, 'from_db',
                return_value=mock.Mock(state=mock.Mock(value=state))), \
                mock.patch.object(
                    cleaner_main, 'observe_local_blobs',
                    return_value=3) as mock_observe:
            return cleaner_main._observe_local_blobs_if_in_service(), \
                mock_observe

    def test_inactive_states_do_not_observe(self):
        for state in cleaner_main.node.Node.INACTIVE_STATES:
            result, mock_observe = self._run(state)
            self.assertEqual(0, result, state)
            mock_observe.assert_not_called()

    def test_in_service_node_observes(self):
        result, mock_observe = self._run('created')
        self.assertEqual(3, result)
        mock_observe.assert_called_once()
