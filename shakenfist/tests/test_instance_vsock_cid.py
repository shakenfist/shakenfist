# Copyright 2019 Michael Still and contributors

"""vsock CID allocation: the caller's bounds and the reader's fail-safe.

mariadb.is_vsock_cid_in_use() answers "in use" when it could not read
the database. That is the right answer for one draw -- a false positive
costs another draw from a four-billion-wide range, while a false
negative could hand two instances the same CID -- but it makes every
draw during an outage a collision, so the loop which consumes it has to
have a bound of its own. Without one it spun at full speed for the
length of the outage inside the cluster-wide ``vsock_cids`` lock, which
every other allocation on the cluster needs (issue 5208).
"""

import uuid
from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist import exceptions
from shakenfist import instance
from shakenfist import mariadb
from shakenfist.config import SFConfig
from shakenfist.protos import database_pb2
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class FakeRpcError(grpc.RpcError):
    def __init__(self, code):
        self._code = code

    def code(self):
        return self._code


class InstanceVsockCidAllocationTestCase(base.ShakenFistTestCase):
    """The bounds on vsock CID allocation (issue 5208).

    is_vsock_cid_in_use() answers "in use" for a read which did not
    happen, so during a database outage every draw collides. The loop
    runs inside a cluster-wide lock which every other allocation on the
    cluster needs, so it has to give up rather than spin there.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.request_namespace = mock.patch(
            'shakenfist.schema.object_reference.request_namespace',
            return_value='system')
        self.mock_request_namespace = self.request_namespace.start()
        self.addCleanup(self.request_namespace.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'vsock-test', self.instance_uuid,
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        self.in_use = mock.patch('shakenfist.mariadb.is_vsock_cid_in_use',
                                 return_value=False)
        self.mock_in_use = self.in_use.start()
        self.addCleanup(self.in_use.stop)

    def test_first_free_cid_is_allocated(self):
        with mock.patch('shakenfist.instance.random.randint',
                        return_value=1234):
            self.assertEqual(
                1234, self.inst._allocate_vsock_cid('sf-agent2'))

        self.assertEqual(1, self.mock_in_use.call_count)
        self.assertEqual(1234, self.inst.vsock_cid('sf-agent2'))

    def test_a_collision_draws_again(self):
        self.mock_in_use.side_effect = [True, True, False]
        with mock.patch('shakenfist.instance.random.randint',
                        side_effect=[11, 12, 13]):
            self.assertEqual(13, self.inst._allocate_vsock_cid('sf-agent2'))

        self.assertEqual(13, self.inst.vsock_cid('sf-agent2'))

    def test_a_database_outage_stops_drawing(self):
        # Every read answering "in use" is what an outage looks like from
        # here. The draw budget, not the database, is what ends the loop.
        self.mock_in_use.return_value = True
        with mock.patch('shakenfist.instance.random.randint',
                        return_value=99):
            self.assertRaises(
                exceptions.VsockCIDAllocationFailed,
                self.inst._allocate_vsock_cid, 'sf-agent2')

        self.assertEqual(
            instance.VSOCK_CID_ALLOCATION_DRAWS, self.mock_in_use.call_count)
        self.assertIsNone(self.inst.vsock_cid('sf-agent2'))

    def test_a_slow_outage_stops_at_the_deadline(self):
        # On the gRPC transport a failed read spends a whole retry budget,
        # so the draw count on its own could hold the lock past its lease.
        # A timeout which has already elapsed shows the deadline ending
        # the loop with draws still in the budget. The clock itself is not
        # mocked: shakenfist.instance.time is the time module, so patching
        # its time() would reach every other user of it in the process.
        self.mock_in_use.return_value = True
        with mock.patch('shakenfist.instance.VSOCK_CID_ALLOCATION_TIMEOUT',
                        -1), \
                mock.patch('shakenfist.instance.random.randint',
                           return_value=99):
            self.assertRaises(
                exceptions.VsockCIDAllocationFailed,
                self.inst._allocate_vsock_cid, 'sf-agent2')

        self.assertEqual(1, self.mock_in_use.call_count)

    def test_the_cluster_lock_is_released_on_failure(self):
        # The point of the bound: the global allocation lock must not be
        # left held while the database is down.
        self.mock_in_use.return_value = True
        with mock.patch('shakenfist.instance.random.randint',
                        return_value=99), \
                mock.patch('shakenfist.mariadb.release_cluster_lock',
                           return_value=True) as mock_release:
            self.assertRaises(
                exceptions.VsockCIDAllocationFailed,
                self.inst._allocate_vsock_cid, 'sf-agent2')

        self.assertEqual(
            1, len([c for c in mock_release.call_args_list
                    if c[0][0] == 'vsock_cids']))


class VsockCidFailSafeTestCase(base.ShakenFistTestCase):
    """The vsock CID reader fails closed on both transports (issue 5208).

    "In use" is the deliberate answer to a read which did not happen: a
    false positive costs another draw from a four-billion-wide range,
    while a false negative could hand two instances the same CID. The
    gRPC half caught only the narrow DatabaseCallFailed until
    Instance._allocate_vsock_cid() grew a bound, because closing it over
    an unbounded loop would have spun under a cluster-wide lock for the
    length of an outage.
    """

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseUnavailable(
                    'retries exhausted'))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_an_exhausted_retry_budget_reads_as_in_use(
            self, mock_stub, mock_call):
        self.assertTrue(mariadb._grpc_is_vsock_cid_in_use(42))

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'servicer raised', code=grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_refused_call_still_reads_as_in_use(
            self, mock_stub, mock_call):
        self.assertTrue(mariadb._grpc_is_vsock_cid_in_use(42))

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=FakeRpcError(grpc.StatusCode.UNIMPLEMENTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_an_older_database_still_reads_as_in_use(
            self, mock_stub, mock_call):
        self.assertTrue(mariadb._grpc_is_vsock_cid_in_use(42))

    @mock.patch('shakenfist.mariadb._grpc_call',
                return_value=database_pb2.IsVsockCidInUseReply(in_use=False))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_free_cid_is_still_free(self, mock_stub, mock_call):
        # The negative control: the fail-safe must not swallow an answer.
        self.assertFalse(mariadb._grpc_is_vsock_cid_in_use(42))

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_the_direct_reader_answers_the_same_way(self, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'select', {}, Exception('gone'))
        self.assertTrue(mariadb._direct_is_vsock_cid_in_use(42))
