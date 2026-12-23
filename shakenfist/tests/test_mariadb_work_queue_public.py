# Copyright 2026 Michael Still and contributors
#
# Tests for the public mariadb.enqueue_work_item /
# dequeue_work_items / resolve_work_item / get_work_queue_length /
# restart_work_queue wrappers, which replaced the etcd-backed work
# queues.
#
# These cover the three-layer dispatch (direct vs. gRPC branches)
# and the defaulting behaviour of the public wrappers. The
# underlying _direct_work_queue_* and _grpc_work_queue_* helpers
# are tested separately.

from unittest import mock

import grpc

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.config import config
from shakenfist.tests import base


class FakeRpcError(grpc.RpcError):
    def __init__(self, code: grpc.StatusCode) -> None:
        self._code = code

    def code(self) -> grpc.StatusCode:
        return self._code


class PublicWorkQueueDispatchTestCase(base.ShakenFistTestCase):
    """Verify the three-layer dispatch for the queue public API."""

    @mock.patch('shakenfist.mariadb._grpc_work_queue_enqueue')
    @mock.patch('shakenfist.mariadb._direct_work_queue_enqueue')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_enqueue_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        mariadb.enqueue_work_item('q', {'a': 1}, delay=2.5)
        grpc.assert_called_once_with('q', {'a': 1}, 2.5)
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_enqueue')
    @mock.patch('shakenfist.mariadb._direct_work_queue_enqueue')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_enqueue_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        mariadb.enqueue_work_item('q', {'a': 1})
        direct.assert_called_once_with('q', {'a': 1}, 0.0)
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb.config')
    @mock.patch('shakenfist.mariadb._grpc_work_queue_dequeue_batch')
    @mock.patch('shakenfist.mariadb._direct_work_queue_dequeue_batch')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_dequeue_service_mode_goes_to_grpc(
            self, _svc, direct, grpc, mock_config):
        # Issue 4652: the gRPC path carries this node's identity too, so
        # claimed_by names the worker rather than the database node.
        mock_config.NODE_NAME = 'node-alpha'
        mock_config.NODE_UUID = 'uuid-alpha'
        grpc.return_value = [('q', '42', {'payload': True}, 1)]
        result = mariadb.dequeue_work_items(['q'], limit=5)
        self.assertEqual([('q', '42', {'payload': True}, 1)], result)
        grpc.assert_called_once_with(['q'], 'uuid-alpha', 5)
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb.config')
    @mock.patch('shakenfist.mariadb._grpc_work_queue_dequeue_batch')
    @mock.patch('shakenfist.mariadb._direct_work_queue_dequeue_batch')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_dequeue_direct_mode_defaults_worker_to_node_name(
            self, _svc, direct, grpc, mock_config):
        # A process which has not resolved its uuid records its name,
        # which never matches the uuid a startup reset clears.
        mock_config.NODE_NAME = 'node-alpha'
        mock_config.NODE_UUID = None
        direct.return_value = [('q', '7', {'op': 'x'}, 1)]

        result = mariadb.dequeue_work_items(['q'])

        self.assertEqual([('q', '7', {'op': 'x'}, 1)], result)
        # Default limit is 10 -- see dequeue_work_items signature.
        direct.assert_called_once_with(['q'], 'node-alpha', 10)
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._direct_work_queue_dequeue_batch')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_dequeue_returns_empty_when_no_items(self, _svc, direct):
        direct.return_value = []
        self.assertEqual([], mariadb.dequeue_work_items(['q']))

    @mock.patch('shakenfist.mariadb._grpc_work_queue_resolve')
    @mock.patch('shakenfist.mariadb._direct_work_queue_resolve')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_resolve_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        mariadb.resolve_work_item('q', '42')
        grpc.assert_called_once_with('q', '42')
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_resolve')
    @mock.patch('shakenfist.mariadb._direct_work_queue_resolve')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_resolve_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        mariadb.resolve_work_item('q', '42')
        direct.assert_called_once_with('q', '42')
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_length')
    @mock.patch('shakenfist.mariadb._direct_work_queue_length')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_length_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        grpc.return_value = (1, 2, 3)
        self.assertEqual(
            (1, 2, 3), mariadb.get_work_queue_length('q'))
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_length')
    @mock.patch('shakenfist.mariadb._direct_work_queue_length')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_length_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        direct.return_value = (4, 5, 6)
        self.assertEqual(
            (4, 5, 6), mariadb.get_work_queue_length('q'))
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_length')
    @mock.patch('shakenfist.mariadb._direct_work_queue_length')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_length_direct_mode_raises_on_a_failed_read(
            self, _svc, direct, grpc):
        # An unreadable depth is not an empty queue. The direct helper
        # answers None for it, and the public wrapper turns that into
        # the same DatabaseUnavailable the gRPC path raises, so a caller
        # has one failure to tolerate rather than a lie on one transport
        # (issue 5215).
        direct.return_value = None
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_work_queue_length, 'q')
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_restart')
    @mock.patch('shakenfist.mariadb._direct_work_queue_restart')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_restart_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        mariadb.restart_work_queue('q')
        grpc.assert_called_once_with('q')
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_restart_claims_by',
                return_value=True)
    @mock.patch('shakenfist.mariadb._direct_work_queue_restart')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_restart_claims_by_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        self.assertTrue(mariadb.restart_work_queue_claims_by(
            'any-clusteroperation-background', 'uuid-3'))
        grpc.assert_called_once_with(
            'any-clusteroperation-background', 'uuid-3')
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_restart_claims_by')
    @mock.patch('shakenfist.mariadb._direct_work_queue_restart')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_restart_claims_by_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        self.assertTrue(mariadb.restart_work_queue_claims_by(
            'any-clusteroperation-background', 'uuid-3'))
        direct.assert_called_once_with(
            'any-clusteroperation-background', 'uuid-3')
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_restart_claims_by')
    @mock.patch('shakenfist.mariadb._direct_work_queue_restart')
    def test_restart_claims_by_refuses_an_empty_worker(self, direct, grpc):
        # Read as "every claim", it would be the reset it exists to avoid.
        self.assertRaises(
            ValueError, mariadb.restart_work_queue_claims_by,
            'any-clusteroperation-background', '')
        direct.assert_not_called()
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb.LOG')
    def test_restart_claims_by_an_older_database_clears_nothing(
            self, mock_log):
        # An sf-database from before RestartQueueClaimsBy answers
        # UNIMPLEMENTED. Falling back to RestartQueue would clear every
        # claim on the shared queue, a live peer's included (#4652), so
        # there is exactly one call and the claims go to the reaper.
        with mock.patch('shakenfist.mariadb._get_database_stub') as stub, \
                mock.patch('shakenfist.mariadb._grpc_call',
                           side_effect=exceptions.DatabaseCallFailed(
                               'unimplemented',
                               grpc.StatusCode.UNIMPLEMENTED)) as call:
            self.assertFalse(mariadb._grpc_work_queue_restart_claims_by(
                'any-clusteroperation-background', 'uuid-3'))

        call.assert_called_once()
        self.assertIs(
            stub.return_value.RestartQueueClaimsBy, call.call_args.args[0])
        bound = mock_log.with_fields.return_value
        bound.with_fields.return_value.warning.assert_called_once()

    @mock.patch('shakenfist.mariadb.LOG')
    def test_restart_claims_by_other_failures_reach_the_caller(
            self, mock_log):
        # Any other failure is no reason to fall back either, and no
        # reason to answer False: False says the claims were not
        # cleared and have been left to the reaper, which is a claim
        # about the queue rather than about the call. This used to
        # assert False for a raw UNAVAILABLE RpcError injected into a
        # mocked _grpc_call -- a shape the real one has not raised
        # since #4981, because UNAVAILABLE is retried and then raised
        # (issue 5019).
        with mock.patch('shakenfist.mariadb._get_database_stub') as stub, \
                mock.patch(
                    'shakenfist.mariadb._grpc_call',
                    side_effect=exceptions.DatabaseCallFailed(
                        'refused', grpc.StatusCode.INTERNAL)) as call:
            self.assertRaises(
                exceptions.DatabaseCallFailed,
                mariadb._grpc_work_queue_restart_claims_by,
                'any-clusteroperation-background', 'uuid-3')

        call.assert_called_once()
        self.assertIs(
            stub.return_value.RestartQueueClaimsBy, call.call_args.args[0])
        mock_log.warning.assert_not_called()

    @mock.patch('shakenfist.mariadb.LOG')
    def test_restart_claims_by_refused_by_the_server_clears_nothing(
            self, mock_log):
        reply = mock.Mock(success=False, error='claimed_by is required')
        with mock.patch('shakenfist.mariadb._get_database_stub') as stub, \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply) as call:
            self.assertFalse(mariadb._grpc_work_queue_restart_claims_by(
                'any-clusteroperation-background', 'uuid-3'))

        call.assert_called_once()
        self.assertIs(
            stub.return_value.RestartQueueClaimsBy, call.call_args.args[0])
        mock_log.with_fields.return_value.error.assert_called_once()

    def test_grpc_dequeue_carries_deliveries_and_zero_from_an_old_server(
            self):
        # The reply is serialised and parsed, as it is on the wire. The
        # second item is what an sf-database from before the field sends:
        # nothing, which must arrive as zero so the execution duration
        # event reports the count as unknown rather than as a first
        # delivery during a mixed-version window (issue 3974).
        from shakenfist.protos import database_pb2

        reply = database_pb2.DequeueReply(items=[
            database_pb2.DequeuedItem(
                queue_name='q', job_name='7', work_item='{"op": "a"}',
                deliveries=2),
            database_pb2.DequeuedItem(
                queue_name='q', job_name='8', work_item='{"op": "b"}'),
        ])
        wire = database_pb2.DequeueReply.FromString(
            reply.SerializeToString())

        with mock.patch('shakenfist.mariadb._get_database_stub'), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=wire):
            items = mariadb._grpc_work_queue_dequeue_batch(
                ['q'], 'uuid-alpha', 5)

        self.assertEqual(
            [('q', '7', {'op': 'a'}, 2), ('q', '8', {'op': 'b'}, 0)],
            items)

    @mock.patch('shakenfist.mariadb._grpc_work_queue_restart')
    @mock.patch('shakenfist.mariadb._direct_work_queue_restart')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_restart_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        mariadb.restart_work_queue('q')
        direct.assert_called_once_with('q')
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_list_stuck')
    @mock.patch('shakenfist.mariadb._direct_work_queue_list_stuck')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_list_stuck_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        grpc.return_value = [{'id': 1}]
        self.assertEqual(
            [{'id': 1}], mariadb.list_stuck_work_queue_rows(60.0))
        grpc.assert_called_once_with(60.0, strict=False)
        direct.assert_not_called()

        grpc.reset_mock()
        mariadb.list_stuck_work_queue_rows(0, strict=True)
        grpc.assert_called_once_with(0, strict=True)

    @mock.patch('shakenfist.mariadb._grpc_work_queue_list_stuck')
    @mock.patch('shakenfist.mariadb._direct_work_queue_list_stuck')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_list_stuck_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        direct.return_value = []
        self.assertEqual([], mariadb.list_stuck_work_queue_rows(30.0))
        direct.assert_called_once_with(30.0)
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'refused', grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_list_stuck_grpc_failure_is_raised_only_when_strict(self, _stub, _call):
        # The reaper reads a failure as nothing to do this minute. sf-queues'
        # startup clears what it listed, so for it a failure must not read as
        # "no claims".
        self.assertEqual([], mariadb._grpc_work_queue_list_stuck(0))
        self.assertRaises(exceptions.DatabaseUnavailable,
                          mariadb._grpc_work_queue_list_stuck, 0, strict=True)

    @mock.patch(
        'shakenfist.mariadb._grpc_list_orphaned_cluster_operations')
    @mock.patch(
        'shakenfist.mariadb._direct_list_orphaned_cluster_operations')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_list_orphaned_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        grpc.return_value = [{'uuid': 'a'}]
        self.assertEqual(
            [{'uuid': 'a'}],
            mariadb.list_orphaned_cluster_operations(1800.0))
        grpc.assert_called_once_with(1800.0)
        direct.assert_not_called()

    @mock.patch(
        'shakenfist.mariadb._grpc_list_orphaned_cluster_operations')
    @mock.patch(
        'shakenfist.mariadb._direct_list_orphaned_cluster_operations')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_list_orphaned_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        direct.return_value = []
        self.assertEqual(
            [], mariadb.list_orphaned_cluster_operations(1800.0))
        direct.assert_called_once_with(1800.0)
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_clear_claim')
    @mock.patch('shakenfist.mariadb._direct_work_queue_clear_claim')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_clear_claim_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        grpc.return_value = True
        self.assertTrue(mariadb.clear_work_queue_claim(42))
        grpc.assert_called_once_with(42)
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_clear_claim')
    @mock.patch('shakenfist.mariadb._direct_work_queue_clear_claim')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_clear_claim_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        direct.return_value = False
        self.assertFalse(mariadb.clear_work_queue_claim(42))
        direct.assert_called_once_with(42)
        grpc.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_delete_row')
    @mock.patch('shakenfist.mariadb._direct_work_queue_delete_row')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=True)
    def test_delete_row_service_mode_goes_to_grpc(
            self, _svc, direct, grpc):
        grpc.return_value = True
        self.assertTrue(mariadb.delete_work_queue_row(42))
        grpc.assert_called_once_with(42)
        direct.assert_not_called()

    @mock.patch('shakenfist.mariadb._grpc_work_queue_delete_row')
    @mock.patch('shakenfist.mariadb._direct_work_queue_delete_row')
    @mock.patch(
        'shakenfist.mariadb._use_database_service',
        return_value=False)
    def test_delete_row_direct_mode_goes_to_direct(
            self, _svc, direct, grpc):
        direct.return_value = True
        self.assertTrue(mariadb.delete_work_queue_row(42))
        direct.assert_called_once_with(42)
        grpc.assert_not_called()


class MockMariaDBWorkQueueTestCase(base.ShakenFistTestCase):
    """Verify the MockMariaDB work_queue_store round trip.

    These tests exercise the mock's own implementation of the
    public queue API end to end through mariadb.enqueue_work_item
    / dequeue_work_items / resolve_work_item, so every consumer
    that drives work through MockMariaDB continues to see a working
    queue after the unified batched-dequeue change.
    """

    def setUp(self):
        super().setUp()
        # Import here to avoid a cycle at module load time.
        from shakenfist.tests.mock_mariadb import MockMariaDB
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def test_enqueue_dequeue_resolve_round_trip(self):
        mariadb.enqueue_work_item('q1', {'task': 't1'})
        mariadb.enqueue_work_item('q1', {'task': 't2'})
        mariadb.enqueue_work_item('q2', {'task': 'other'})

        processing, queued, deferred = mariadb.get_work_queue_length(
            'q1')
        self.assertEqual((0, 2, 0), (processing, queued, deferred))

        # limit=1 to exercise the "one at a time" pattern.
        items = mariadb.dequeue_work_items(['q1'], limit=1)
        self.assertEqual(1, len(items))
        qn1, name1, payload1, deliveries1 = items[0]
        self.assertEqual('q1', qn1)
        self.assertEqual({'task': 't1'}, payload1)
        # A first claim is the first delivery (issue 3974).
        self.assertEqual(1, deliveries1)

        processing, queued, deferred = mariadb.get_work_queue_length(
            'q1')
        self.assertEqual((1, 1, 0), (processing, queued, deferred))

        items = mariadb.dequeue_work_items(['q1'], limit=1)
        self.assertEqual(1, len(items))
        _, _, payload2, _ = items[0]
        self.assertEqual({'task': 't2'}, payload2)

        self.assertEqual([], mariadb.dequeue_work_items(['q1']))

        mariadb.resolve_work_item('q1', name1)
        processing, queued, deferred = mariadb.get_work_queue_length(
            'q1')
        self.assertEqual((1, 0, 0), (processing, queued, deferred))

    def test_batched_dequeue_returns_priority_ordered(self):
        # Insert in low-then-high priority order; the dequeue must
        # still return high first because q_high is at index 0 in
        # the caller-supplied queue_names list.
        mariadb.enqueue_work_item('q_low', {'task': 'low_a'})
        mariadb.enqueue_work_item('q_high', {'task': 'high_a'})
        mariadb.enqueue_work_item('q_high', {'task': 'high_b'})
        mariadb.enqueue_work_item('q_low', {'task': 'low_b'})

        items = mariadb.dequeue_work_items(
            ['q_high', 'q_low'], limit=4)
        self.assertEqual(4, len(items))
        # Both q_high rows first (in insertion order), then q_low.
        self.assertEqual(
            ['q_high', 'q_high', 'q_low', 'q_low'],
            [qn for qn, _, _, _ in items])
        self.assertEqual(
            ['high_a', 'high_b', 'low_a', 'low_b'],
            [payload['task'] for _, _, payload, _ in items])

    def test_deferred_job_is_not_dequeued_until_ready(self):
        mariadb.enqueue_work_item('q', {'task': 'later'}, delay=60.0)
        self.assertEqual([], mariadb.dequeue_work_items(['q']))
        processing, queued, deferred = mariadb.get_work_queue_length(
            'q')
        self.assertEqual((0, 0, 1), (processing, queued, deferred))

    def test_a_redelivered_item_reports_a_higher_delivery_count(self):
        """The count is what tells a redelivery after a lost worker
        from a first delivery, which deferrals do not explain and
        ``defer_count`` cannot distinguish (issue 3974).
        """
        mariadb.enqueue_work_item('q', {'task': 't'})

        items = mariadb.dequeue_work_items(['q'], limit=1)
        self.assertEqual(1, items[0][3])

        # Giving the claim back is what the stuck-row reaper does for a
        # worker which died holding the item.
        mariadb.restart_work_queue('q')
        items = mariadb.dequeue_work_items(['q'], limit=1)
        self.assertEqual(2, items[0][3])

    def test_restart_clears_claims(self):
        mariadb.enqueue_work_item('q', {'task': 't'})
        items = mariadb.dequeue_work_items(['q'], limit=1)
        self.assertEqual(1, len(items))

        mariadb.restart_work_queue('q')
        processing, queued, _ = mariadb.get_work_queue_length('q')
        self.assertEqual(0, processing)
        self.assertEqual(1, queued)

        items2 = mariadb.dequeue_work_items(['q'], limit=1)
        self.assertEqual(1, len(items2))

    def test_a_dequeue_records_the_claiming_node(self):
        # Issue 4652: nothing could tell one node's claim from
        # another's, because the database daemon recorded its own name.
        mariadb.enqueue_work_item('q', {'task': 't'})
        mariadb.dequeue_work_items(['q'], limit=1)
        rows = mariadb.list_stuck_work_queue_rows(0)
        self.assertEqual([config.NODE_UUID or config.NODE_NAME],
                         [r['claimed_by'] for r in rows])

    def test_restart_for_another_node_leaves_our_claim(self):
        # A shared any-* queue is drained by every node, so a reset
        # there names the node whose claims it clears. A peer's reset
        # must not hand our running item to a second worker.
        queue = 'any-clusteroperation-background'
        mariadb.enqueue_work_item(queue, {'task': 't'})
        self.assertEqual(
            1, len(mariadb.dequeue_work_items([queue], limit=1)))

        mariadb.restart_work_queue_claims_by(queue, 'some-other-node')
        processing, queued, _ = mariadb.get_work_queue_length(queue)
        self.assertEqual((1, 0), (processing, queued))

        mariadb.restart_work_queue_claims_by(
            queue, config.NODE_UUID or config.NODE_NAME)
        processing, queued, _ = mariadb.get_work_queue_length(queue)
        self.assertEqual((0, 1), (processing, queued))
