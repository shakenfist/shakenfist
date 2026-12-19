import json
import uuid
from unittest import mock

from shakenfist_utilities import logs  # noreorder

from shakenfist import eventlog
from shakenfist import eventlog_spool
from shakenfist.tests import base


LOG, _ = logs.setup(__name__)


class _SpoolRootMixin(base.SpoolRootMixin):
    """Redirect ``SPOOL_ROOT`` to a tempdir and initialise a fresh spool."""

    spool_module = eventlog_spool
    spool_prefix = 'sf-eventlog-test-'


class AddEventMultiSpoolPayloadTestCase(
        _SpoolRootMixin, base.ShakenFistTestCase):
    """``add_event_multi`` produces the correct spool payload shape.

    The drainer and the events table rely on:
    - ``event_uuid`` is always present at the top level.
    - ``request_id`` is a top-level key (not buried in ``extra``).
    - ``extra`` no longer contains a ``request-id`` key.
    """

    def setUp(self):
        super().setUp()
        # Stop the base-class mock so the real add_event_multi runs.
        self.mock_add_event_multi.stop()
        # Initialise the spool so the fast path is taken.
        eventlog_spool.initialise('test-daemon')
        # Patch config to avoid real node-name lookups.
        config_patcher = mock.patch('shakenfist.eventlog.config')
        self.mock_config = config_patcher.start()
        self.mock_config.NODE_NAME = 'test-node'
        self.addCleanup(config_patcher.stop)

    def _dequeue_one(self):
        """Drain and return the first (and only) spool payload."""
        spool = eventlog_spool.get_spool()
        batch = spool.dequeue_batch(1)
        self.assertEqual(1, len(batch), 'Expected exactly one spool row')
        return batch[0][1]

    def test_event_uuid_is_always_present(self):
        """A fresh UUID is generated for every call to add_event_multi."""
        eventlog.add_event_multi(
            'audit', [('instance', 'inst-uuid-1')], 'test event')

        payload = self._dequeue_one()
        self.assertIn('event_uuid', payload)
        self.assertIsNotNone(payload['event_uuid'])
        self.assertGreater(len(payload['event_uuid']), 0)

    def test_request_id_is_top_level_key(self):
        """When a Flask request id is present it surfaces as a top-level key."""
        fake_request_id = 'req-abcdef-0001'
        with mock.patch('shakenfist.eventlog.flask') as mock_flask:
            mock_flask.request.environ.get.return_value = fake_request_id
            eventlog.add_event_multi(
                'audit', [('instance', 'inst-uuid-2')], 'request id test')

        payload = self._dequeue_one()
        self.assertEqual(fake_request_id, payload.get('request_id'))

    def test_request_id_absent_outside_flask_context(self):
        """Outside a Flask request context request_id is None."""
        with mock.patch('shakenfist.eventlog.flask') as mock_flask:
            mock_flask.request.environ.get.side_effect = RuntimeError(
                'outside app context')
            eventlog.add_event_multi(
                'audit', [('instance', 'inst-uuid-3')], 'no request id')

        payload = self._dequeue_one()
        self.assertIsNone(payload.get('request_id'))

    def test_extra_does_not_contain_request_id_key(self):
        """``extra`` does not carry a ``request-id`` key; it is top level."""
        fake_request_id = 'req-top-level-check'
        with mock.patch('shakenfist.eventlog.flask') as mock_flask:
            mock_flask.request.environ.get.return_value = fake_request_id
            eventlog.add_event_multi(
                'audit', [('instance', 'inst-uuid-4')], 'extra key check',
                extra={'some_key': 'some_value'})

        payload = self._dequeue_one()
        # extra is JSON-encoded in the spool payload.
        extra_raw = payload.get('extra')
        if extra_raw:
            extra_decoded = json.loads(extra_raw)
            self.assertNotIn('request-id', extra_decoded)
        # Top-level request_id should have the value.
        self.assertEqual(fake_request_id, payload.get('request_id'))

    def test_objects_are_serialised_as_dicts(self):
        """objects list uses the dict format expected by the drainer."""
        eventlog.add_event_multi(
            'audit',
            [('instance', 'inst-uuid-5'), ('network', 'net-uuid-5')],
            'objects test')

        payload = self._dequeue_one()
        objects = payload.get('objects', [])
        self.assertEqual(2, len(objects))
        # Each element is a dict with object_type and object_uuid.
        self.assertEqual('instance', objects[0]['object_type'])
        self.assertEqual('inst-uuid-5', objects[0]['object_uuid'])
        self.assertEqual('network', objects[1]['object_type'])
        self.assertEqual('net-uuid-5', objects[1]['object_uuid'])

    def test_suppressed_event_still_reaches_spool(self):
        """suppress_event_logging mutes the log echo, not the store.

        Billing statistics (and other high-volume callers) add their
        events with suppress_event_logging=True. The flag must only
        skip the 'Added event' Loki echo; the event itself still has
        to reach the spool, and from there the events table. A
        regression here silently discards all instance usage data.
        """
        self.mock_config.LOG_EVENTS_TO_LOKI = True
        with mock.patch.object(eventlog, 'LOG') as mock_log:
            eventlog.add_event_multi(
                'usage', [('instance', 'inst-uuid-6')], 'usage',
                extra={'cpu usage': {'cpu time ns': 12345}},
                suppress_event_logging=True)
            mock_log.with_fields.assert_not_called()

        payload = self._dequeue_one()
        self.assertEqual('usage', payload['event_type'])
        self.assertEqual(
            'inst-uuid-6', payload['objects'][0]['object_uuid'])
        self.assertEqual(
            {'cpu usage': {'cpu time ns': 12345}},
            json.loads(payload['extra']))

    def test_unsuppressed_event_is_echoed_to_log(self):
        """Without the flag the 'Added event' echo is emitted."""
        self.mock_config.LOG_EVENTS_TO_LOKI = True
        with mock.patch.object(eventlog, 'LOG') as mock_log:
            eventlog.add_event_multi(
                'audit', [('instance', 'inst-uuid-7')], 'echoed event')
            mock_log.with_fields.assert_called()

        payload = self._dequeue_one()
        self.assertEqual('audit', payload['event_type'])

    def test_two_objects_of_one_type_both_reach_the_log(self):
        """The first object of a type keeps its field (issue 5346).

        An event recorded against several objects of the same type used
        to collapse into one field, because each one overwrote the last
        and the subject is passed first. 'add floating IP' names the
        network and then the floating network, so every float add
        reached Loki saying network=<the floating network sentinel> and
        nothing said which network the float was on -- which is what the
        report of this issue was diagnosed from.
        """
        self.mock_config.LOG_EVENTS_TO_LOKI = True
        with mock.patch.object(eventlog, 'LOG') as mock_log:
            eventlog.add_event_multi(
                'audit',
                [('network', 'real-network-uuid'),
                 ('network', 'floating-network-uuid')],
                'add floating IP')
            # with_fields chains, so the fields added after the first
            # call are on the mocks it returned rather than on this one.
            fields = [c.args[0] for c in mock_log.mock_calls
                      if c.args and isinstance(c.args[0], dict)]

        self.assertIn({'network': 'real-network-uuid'}, fields)
        self.assertIn(
            {'also_recorded_against': ['network:floating-network-uuid']},
            fields)

        # The authoritative record was never the problem, and still
        # carries both.
        payload = self._dequeue_one()
        self.assertEqual(
            ['real-network-uuid', 'floating-network-uuid'],
            [o['object_uuid'] for o in payload['objects']])

    def test_log_as_debug_echoes_at_debug_and_still_spools(self):
        """log_as_debug moves the echo off the shipped stream only.

        Issue 4602: the per-request API lifecycle events are worth
        auditing and not worth shipping, and only INFO and above
        reaches Loki. The echo must therefore be emitted at DEBUG --
        not suppressed, because journald still wants it -- and the
        event itself must reach the spool unchanged.
        """
        self.mock_config.LOG_EVENTS_TO_LOKI = True
        with mock.patch.object(eventlog, 'LOG') as mock_log:
            eventlog.add_event_multi(
                'audit', [('api-requests', 'req-uuid-8')],
                'GET api response sent', log_as_debug=True)
            emitter = mock_log.with_fields.return_value.with_fields.return_value
            emitter.debug.assert_called_once_with('Added event')
            emitter.info.assert_not_called()
            emitter.error.assert_not_called()

        payload = self._dequeue_one()
        self.assertEqual('audit', payload['event_type'])
        self.assertEqual('GET api response sent', payload['message'])
        self.assertEqual(
            'req-uuid-8', payload['objects'][0]['object_uuid'])

    def test_log_as_error_wins_over_log_as_debug(self):
        """An error echo is not quietened by a debug request.

        Nothing passes both today, but the two flags are independent
        booleans on a public signature, and an error which arrived as a
        DEBUG line would be invisible to the log store.
        """
        self.mock_config.LOG_EVENTS_TO_LOKI = True
        with mock.patch.object(eventlog, 'LOG') as mock_log:
            eventlog.add_event_multi(
                'audit', [('instance', 'inst-uuid-9')], 'both flags',
                log_as_error=True, log_as_debug=True)
            emitter = mock_log.with_fields.return_value.with_fields.return_value
            emitter.error.assert_called_once_with('Added event')
            emitter.debug.assert_not_called()

        self._dequeue_one()

    def test_uuid_object_uuid_is_logged_as_str(self):
        """A uuid.UUID object uuid must be stringified before it is logged.

        add_event is typed to accept a uuid.UUID and obj.uuid is one. The
        'Added event' fields are JSON-encoded by the log shipper, and a raw
        UUID is not JSON serializable -- it made the handler raise mid-emit
        and silently drop the record. The value logged for the object must
        be a JSON-serializable str.
        """
        emitted = []

        class _RecordingLogger:
            # The object field is attached via a chained with_fields() call,
            # so record the fully-merged fields the emit finally sees.
            def __init__(self, fields=None):
                self._fields = dict(fields or {})

            def with_fields(self, fields):
                merged = dict(self._fields)
                merged.update(fields)
                return _RecordingLogger(merged)

            def info(self, _message):
                emitted.append(self._fields)

            def error(self, _message):
                emitted.append(self._fields)

        obj_uuid = uuid.UUID('12345678-1234-5678-1234-567812345678')
        with mock.patch.object(eventlog, 'LOG', _RecordingLogger()):
            eventlog.add_event_multi(
                'audit', [('instance', obj_uuid)], 'uuid coercion test')

        self.assertEqual(1, len(emitted))
        fields = emitted[0]
        self.assertIsInstance(fields.get('instance'), str)
        self.assertEqual(str(obj_uuid), fields['instance'])
        # The log shipper JSON-encodes these fields; this must not raise.
        json.dumps(fields)

        # The spool payload agrees.
        payload = self._dequeue_one()
        self.assertEqual(str(obj_uuid), payload['objects'][0]['object_uuid'])

    def test_uuid_values_in_extra_are_sanitised(self):
        """Raw uuid.UUID values in extra must be stringified before logging.

        Issue 3573: the instance-create path logs a netdesc with a raw
        uuid.UUID network_uuid, and baseoperation.defer() logs unique_label
        tuples containing one. Unsanitised, they made the log shipper's
        JSON formatter raise mid-emit, dumping a ~60 line raw traceback to
        syslog for every affected event and dropping the structured record.
        """
        emitted = []

        class _RecordingLogger:
            def __init__(self, fields=None):
                self._fields = dict(fields or {})

            def with_fields(self, fields):
                merged = dict(self._fields)
                merged.update(fields)
                return _RecordingLogger(merged)

            def info(self, _message):
                emitted.append(self._fields)

            def error(self, _message):
                emitted.append(self._fields)

        net_uuid = uuid.UUID('87654321-4321-8765-4321-876543218765')
        extra = {
            'network_uuid': net_uuid,
            'waiting_on': [('network', net_uuid)],
        }
        with mock.patch.object(eventlog, 'LOG', _RecordingLogger()):
            eventlog.add_event_multi(
                'audit', [('instance', 'inst-uuid-8')], 'extra sanitise',
                extra=extra)

        self.assertEqual(1, len(emitted))
        logged_extra = emitted[0]['extra']
        self.assertEqual(str(net_uuid), logged_extra['network_uuid'])
        self.assertEqual(
            ['network', str(net_uuid)], logged_extra['waiting_on'][0])
        # The log shipper JSON-encodes these fields; this must not raise.
        json.dumps(emitted[0])

        # The caller's dict was not mutated.
        self.assertIs(net_uuid, extra['network_uuid'])

        # The spool payload agrees.
        payload = self._dequeue_one()
        self.assertEqual(
            str(net_uuid), json.loads(payload['extra'])['network_uuid'])
