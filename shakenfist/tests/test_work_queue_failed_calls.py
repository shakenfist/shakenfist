# Copyright 2026 Michael Still and contributors

"""The work queue's two transports must agree about a failed call.

Two defects, one shape. The Enqueue servicer catches every exception --
including the CannotEnqueueWork that _direct_work_queue_enqueue() raises
on OperationalError -- and answers StatusReply(success=False) on an OK
status, and the client logged that and returned None. So a work item
sf-database tried and failed to insert was lost without the caller
hearing of it, while the direct path raised. The GetQueueLength servicer
answered QueueLengthReply(0, 0, 0) for the same class of failure, and
three counts have nowhere to say "the read failed", so the network
maintain pass's quiesce guard read it as an idle queue (issue 5215).
"""

from unittest import mock

import grpc

from shakenfist.daemons.database import main as daemons_database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.protos import database_pb2
from shakenfist.tests import base


class EnqueueFailureTestCase(base.ShakenFistTestCase):
    """success=False on an OK status is a work item which was not written."""

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._grpc_call')
    def test_an_unsuccessful_enqueue_raises(self, mock_call, _mock_stub):
        mock_call.return_value = database_pb2.StatusReply(
            success=False, error='database Enqueue failed')

        self.assertRaises(
            exceptions.CannotEnqueueWork,
            mariadb._grpc_work_queue_enqueue, 'q', {'task': 't'})

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._grpc_call')
    def test_a_successful_enqueue_does_not_raise(self, mock_call, _mock_stub):
        # The negative control. Without it the test above would pass
        # against a wrapper which refused every enqueue.
        mock_call.return_value = database_pb2.StatusReply(
            success=True, error='')

        self.assertIsNone(
            mariadb._grpc_work_queue_enqueue('q', {'task': 't'}))

    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._grpc_call')
    def test_the_public_wrapper_raises_on_both_transports(
            self, mock_call, _mock_stub, _mock_svc):
        # The contract a caller of enqueue_work_item() codes against:
        # one exception, whichever transport it is on. The direct half
        # is pinned in test_mariadb_work_queue.py.
        mock_call.return_value = database_pb2.StatusReply(
            success=False, error='database Enqueue failed')

        self.assertRaises(
            exceptions.CannotEnqueueWork,
            mariadb.enqueue_work_item, 'q', {'task': 't'})

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._grpc_call')
    def test_the_raised_message_carries_no_statement_text(
            self, mock_call, _mock_stub):
        # The servicer's error field is the RPC name and nothing else
        # (issue 5027), and this exception message is read back into
        # logs and events, so it must not become a channel for one.
        mock_call.return_value = database_pb2.StatusReply(
            success=False, error='database Enqueue failed')

        try:
            mariadb._grpc_work_queue_enqueue('q', {'task': 't'})
        except exceptions.CannotEnqueueWork as e:
            self.assertEqual(
                'work_queue insert failed for q: database Enqueue failed',
                str(e))
        else:
            self.fail('CannotEnqueueWork was not raised')


class GetQueueLengthFailedReadTestCase(base.ShakenFistTestCase):
    """A reply of zeros means an empty queue, never a failed read."""

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.QueueLengthRequest(queue_name='q')

    @mock.patch('shakenfist.mariadb._direct_work_queue_length',
                return_value=None)
    def test_a_transient_failure_is_unavailable(self, _mock_length):
        # UNAVAILABLE specifically: _grpc_call retries it and raises
        # DatabaseUnavailable once the budget is spent, which is the
        # shape the quiesce guard handles.
        context = mock.MagicMock()

        reply = self.servicer.GetQueueLength(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual(0, reply.processing)
        self.assertEqual(0, reply.queued)
        self.assertEqual(0, reply.deferred)

    @mock.patch('shakenfist.mariadb._direct_work_queue_length',
                side_effect=ValueError('boom'))
    def test_an_unexpected_exception_is_internal(self, _mock_length):
        # Not UNAVAILABLE: a bug in the handler is not improved by
        # spending the caller's whole retry budget on it.
        context = mock.MagicMock()

        self.servicer.GetQueueLength(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INTERNAL)

    @mock.patch('shakenfist.mariadb._direct_work_queue_length',
                return_value=(0, 0, 0))
    def test_a_genuinely_empty_queue_is_not_an_error(self, _mock_length):
        # The negative control. Without this the tests above pass just
        # as well against a servicer which failed every read.
        context = mock.MagicMock()

        reply = self.servicer.GetQueueLength(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(0, reply.queued)

    @mock.patch('shakenfist.mariadb._direct_work_queue_length',
                return_value=(1, 2, 3))
    def test_counts_are_returned_unchanged(self, _mock_length):
        context = mock.MagicMock()

        reply = self.servicer.GetQueueLength(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(
            (1, 2, 3), (reply.processing, reply.queued, reply.deferred))
