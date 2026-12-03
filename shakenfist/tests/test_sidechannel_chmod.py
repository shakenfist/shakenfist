# Copyright 2026 Michael Still and contributors
"""What ChmodCommand sends the agent for a mode, and when it sends nothing.

The dispatcher is the last place a mode is read before it becomes an
int32 on the wire, and the agent applies that number as it stands. It
used to read a digit string base ten while the API published it as
numeric, so '644' reached the guest as 0o1204. It now reads the mode
through the same function the API validates one with, which is what
stops the two from drifting apart again.

A separate file from test_daemon_sidechannel_executor.py because that
one is at its source size ratchet entry.
"""

from unittest import mock

from shakenfist.daemons.sidechannel import main as sidechannel
from shakenfist.tests import base


class ChmodDispatchTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.events = []
        event = mock.patch.object(
            sidechannel, 'add_event_multi',
            side_effect=lambda *args, **kwargs: self.events.append(
                (args, kwargs)))
        event.start()
        self.addCleanup(event.stop)

        self.job = mock.MagicMock()
        self.job.outstanding_message_count = 0
        self.job.affected_objects = []
        self.handler = sidechannel.ChmodCommand(self.job)

    def _dispatch(self, mode):
        return self.handler.dispatch(
            'command-id', {'command': 'chmod', 'path': '/tmp/f',
                           'mode': mode})

    def _mode(self, mode):
        requests = self._dispatch(mode)
        self.assertEqual(1, len(requests), requests)
        self.assertEqual('/tmp/f', requests[0].chmod_request.path)
        return requests[0].chmod_request.mode

    def test_a_resolved_mode_passes_through(self):
        # What the API stores now, so this is the production path.
        self.assertEqual(0o644, self._mode(0o644))

    def test_a_digit_string_is_octal(self):
        # An operation queued by an API server which stored the caller's
        # spelling, which is every one before this change.
        self.assertEqual(0o644, self._mode('644'))

    def test_a_symbolic_string_still_resolves(self):
        self.assertEqual(0o444, self._mode('ugo+r'))

    def test_a_mode_of_zero_is_sent_rather_than_dropped(self):
        # Zero is a mode. Both parses used to read a resolved zero as a
        # failure to decode, so a caller who asked for no permissions
        # got no chmod and an event claiming their mode was undecodable.
        self.assertEqual(0, self._mode(0))
        self.assertEqual(0, self._mode('000'))

    def test_an_undecodable_mode_sends_nothing_and_says_so(self):
        # A falsy return means "nothing to send" to the dispatcher, and
        # the event is the only record the operation's owner gets.
        self.assertFalse(self._dispatch('nonsense'))
        self.assertEqual(1, len(self.events))
        self.assertIn(
            'failed to decode chmod mode argument', self.events[0][0])
        self.job.log.with_fields.return_value.error.assert_called()

    def test_a_mode_too_large_for_the_wire_sends_nothing(self):
        # ChmodRequest.mode is an int32, and a protobuf which refuses
        # the value raises inside dispatch() rather than failing the
        # operation. A mode is twelve bits, so this is refused before
        # the message is built.
        self.assertFalse(self._dispatch(99999999999999))
        self.assertEqual(1, len(self.events))

    def test_a_missing_mode_sends_nothing(self):
        # cmd['mode'] used to raise KeyError straight out of dispatch.
        requests = self.handler.dispatch(
            'command-id', {'command': 'chmod', 'path': '/tmp/f'})
        self.assertFalse(requests)
        self.assertEqual(1, len(self.events))
