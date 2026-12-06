# Copyright 2026 Michael Still and contributors

"""Which failures the gRPC vsock CID check absorbs, and which it does not.

Unlike the other fail-safe readers, _grpc_is_vsock_cid_in_use() answers
True only for a refused call. Its caller asks it in an unbounded loop
under the global vsock_cids lock, so absorbing an exhausted retry budget
too would spin that loop for the length of the outage; propagating it
ends the allocation instead. Until issue 5208 bounds the loop, that
asymmetry is deliberate, and these tests are what keep it from being
"fixed" into the widening every other fail-safe reader received.
"""

from unittest import mock

import grpc

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.tests import base


class GrpcVsockCidInUseTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_refused_call_answers_in_use(self, mock_stub):
        # The caller then tries another CID rather than risking a
        # duplicate allocation.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'boom', code=grpc.StatusCode.INTERNAL)):
            self.assertTrue(mariadb._grpc_is_vsock_cid_in_use(42))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_an_exhausted_retry_budget_propagates(self, mock_stub):
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseUnavailable('tier')):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._grpc_is_vsock_cid_in_use, 42)

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_an_answer_is_reported_as_given(self, mock_stub):
        # The negative control: without it a wrapper which answered True
        # whatever happened would pass the refused-call case above.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        return_value=mock.MagicMock(in_use=False)):
            self.assertFalse(mariadb._grpc_is_vsock_cid_in_use(42))
