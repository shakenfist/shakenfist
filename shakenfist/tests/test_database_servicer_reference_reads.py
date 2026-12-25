# Copyright 2026 Michael Still and contributors

"""A failed object_references read must not read as "no references".

``GetReferencesReply`` carries a single repeated field, so a handler
which answers it with an OK status has nowhere to say the read did not
happen -- the client sees an empty list and cannot tell it from an
authoritative "nothing references this object" (#5186).

That emptiness is acted on. ``Blob.locations`` *is*
``get_references_to(BLOB, uuid, BLOB_LOCATION)``, and the cluster
daemon marks a created blob errored, permanently, when it has no
remaining locations and therefore no possible replication source. So
one ``OperationalError`` inside sf-database, answered as an OK empty
list, condemns every blob the pass examines. ``CountReferencesTo``
(#5181) was the same defect on the count; this is the list.
"""

import threading
import time
from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.daemons.cluster import main as cluster_main
from shakenfist.daemons.database import main as daemons_database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.operations import node_blob_op
from shakenfist.protos import database_pb2
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


BLOB_UUID_1 = '11111111-1111-4111-8111-111111111111'
TARGET_UUID = '22222222-2222-4222-8222-222222222222'


class FakeRpcError(grpc.RpcError):
    def __init__(self, code, details=None):
        self._code = code
        self._details = details

    def code(self):
        return self._code

    def details(self):
        return self._details


class DirectReferenceReadTestCase(base.ShakenFistTestCase):
    """The direct accessors feed the servicer, so they raise first.

    Fixing the handler alone would not help: the exception never
    reaches it while the accessor below flattens the failure into an
    empty list on its way out.
    """

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_get_references_to_raises_on_operational_error(self, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._direct_get_references_to, ObjectType.BLOB, TARGET_UUID)

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_get_stale_references_raises_on_operational_error(
            self, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._direct_get_stale_references, 1234567890.0)

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_genuinely_empty_read_still_returns_a_list(self, mock_engine):
        # The negative control. Without it the two tests above pass
        # just as well against an accessor which raises unconditionally.
        conn = mock_engine.return_value.connect.return_value.__enter__
        conn.return_value.execute.return_value = []
        self.assertEqual(
            [],
            mariadb._direct_get_references_to(ObjectType.BLOB, TARGET_UUID))


class GrpcReferenceReadTestCase(base.ShakenFistTestCase):
    """The client wrapper keeps the contract on the gRPC transport too.

    The stub raises a real ``RpcError`` and ``_grpc_call`` converts it:
    UNIMPLEMENTED (a gateway too old to serve the read) arrives as
    ``DatabaseCallFailed`` and must not become an empty list.
    """

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_references_to_unimplemented_raises(self, mock_use, mock_stub):
        mock_stub.return_value.GetReferencesTo.side_effect = FakeRpcError(
            grpc.StatusCode.UNIMPLEMENTED)
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_references_to, ObjectType.BLOB, TARGET_UUID)

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_stale_references_unimplemented_raises(self, mock_use, mock_stub):
        mock_stub.return_value.GetStaleReferences.side_effect = FakeRpcError(
            grpc.StatusCode.UNIMPLEMENTED)
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_stale_references, 1234567890.0)


class GetReferencesToServicerTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetReferencesToRequest(
            target_type=ObjectType.BLOB.proto_id,
            target_uuid=TARGET_UUID)

    @mock.patch('shakenfist.mariadb._direct_get_references_to',
                side_effect=exceptions.DatabaseUnavailable('gone away'))
    def test_failed_read_is_unavailable_not_an_empty_reply(self, mock_get):
        # UNAVAILABLE specifically: _grpc_call retries it and raises
        # DatabaseUnavailable once the budget is spent, which is the
        # shape Blob.locations' callers now handle.
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesTo(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.references))

    @mock.patch('shakenfist.mariadb._direct_get_references_to',
                return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesTo(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.references))

    @mock.patch('shakenfist.mariadb._direct_get_references_to',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal(self, mock_get):
        # INTERNAL rather than UNAVAILABLE: a bug in the handler is not
        # a transient outage, so retrying it wastes the caller's
        # budget. Non-retryable, so the wrapper raises DatabaseCallFailed.
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesTo(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.references))

    def test_unknown_object_type_is_a_bad_request(self):
        # Proto id 0 is UNSPECIFIED. "Nothing references an object of a
        # type I cannot name" is the same silent empty answer by
        # another route.
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesTo(
            database_pb2.GetReferencesToRequest(
                target_type=0, target_uuid=TARGET_UUID),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        self.assertEqual([], list(reply.references))


class RemoveAllReferencesToServicerTestCase(base.ShakenFistTestCase):
    """The write side of the same conflation.

    ``CountReply`` has nowhere to say a delete did not happen, so a
    handler which answered count=0 on a failure would tell the blob hard
    delete it had collected every reference naming the blob. The hard
    delete would then remove the blob's own row, and every location left
    behind would name an object nothing can look up -- which is exactly
    the population issue 5431 found. Written converted for that reason,
    unlike its RemoveAllReferencesFrom sibling.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.RemoveAllReferencesToRequest(
            target_type=ObjectType.BLOB.proto_id,
            target_uuid=TARGET_UUID)

    @mock.patch('shakenfist.mariadb._direct_remove_all_references_to',
                side_effect=exceptions.DatabaseUnavailable('gone away'))
    def test_a_failed_delete_is_unavailable(self, mock_remove):
        context = mock.MagicMock()

        reply = self.servicer.RemoveAllReferencesTo(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.UNAVAILABLE)
        self.assertEqual(0, reply.count)

    @mock.patch('shakenfist.mariadb._direct_remove_all_references_to',
                return_value=0)
    def test_a_delete_which_found_nothing_is_not_an_error(self, mock_remove):
        context = mock.MagicMock()

        reply = self.servicer.RemoveAllReferencesTo(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(0, reply.count)

    @mock.patch('shakenfist.mariadb._direct_remove_all_references_to',
                return_value=4)
    def test_the_count_is_answered(self, mock_remove):
        context = mock.MagicMock()

        reply = self.servicer.RemoveAllReferencesTo(self.request, context)

        mock_remove.assert_called_once_with(ObjectType.BLOB, TARGET_UUID)
        self.assertEqual(4, reply.count)

    @mock.patch('shakenfist.mariadb._direct_remove_all_references_to',
                side_effect=ValueError('boom'))
    def test_an_unexpected_exception_is_internal(self, mock_remove):
        context = mock.MagicMock()

        reply = self.servicer.RemoveAllReferencesTo(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual(0, reply.count)

    @mock.patch('shakenfist.mariadb._direct_remove_all_references_to')
    def test_an_unknown_object_type_is_a_bad_request(self, mock_remove):
        # Proto id 0 is UNSPECIFIED. Deleting nothing and saying so
        # quietly is the same lie by another route.
        context = mock.MagicMock()

        reply = self.servicer.RemoveAllReferencesTo(
            database_pb2.RemoveAllReferencesToRequest(
                target_type=0, target_uuid=TARGET_UUID),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        mock_remove.assert_not_called()
        self.assertEqual(0, reply.count)


class RemoveAllReferencesToClientTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_the_count_crosses_the_wire(self, mock_use, mock_stub):
        mock_stub.return_value.RemoveAllReferencesTo.return_value = (
            database_pb2.CountReply(count=2))

        self.assertEqual(
            2,
            mariadb.remove_all_references_to(ObjectType.BLOB, TARGET_UUID))

        request = mock_stub.return_value.RemoveAllReferencesTo.call_args[0][0]
        self.assertEqual(ObjectType.BLOB.proto_id, request.target_type)
        self.assertEqual(TARGET_UUID, request.target_uuid)

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_unimplemented_raises(self, mock_use, mock_stub):
        # A gateway too old to serve the delete has not served it, and
        # the hard delete must not continue as though it had.
        mock_stub.return_value.RemoveAllReferencesTo.side_effect = (
            FakeRpcError(grpc.StatusCode.UNIMPLEMENTED))

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.remove_all_references_to, ObjectType.BLOB, TARGET_UUID)


class GetStaleReferencesServicerTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetStaleReferencesRequest(
            older_than=1234567890.0)

    @mock.patch('shakenfist.mariadb._direct_get_stale_references',
                side_effect=exceptions.DatabaseUnavailable('gone away'))
    def test_failed_read_is_unavailable_not_an_empty_reply(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetStaleReferences(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.references))

    @mock.patch('shakenfist.mariadb._direct_get_stale_references',
                return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetStaleReferences(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.references))

    @mock.patch('shakenfist.mariadb._direct_get_stale_references',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetStaleReferences(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.references))


class ClusterBlobLocationsTestCase(base.ShakenFistTestCase):
    """The caller which turned an empty list into permanent damage.

    ``_cluster_wide_cleanup()`` errors a created blob which has no
    locations and no healthy transfers in flight. That decision must
    only ever be made on a read which happened.
    """

    def _make_monitor(self):
        m = cluster_main.Monitor.__new__(cluster_main.Monitor)
        m.abort_path = '/nonexistent/sf-test-cluster-abort-path'
        m.lock = mock.MagicMock()
        m.lock.lost_event = threading.Event()
        m.is_elected = True
        m.pet_watchdog = mock.MagicMock()
        m._cascaded_error_nodes = set()
        return m

    def _run_pass(self, mock_mariadb, mock_ipam, mock_network, mock_artifact,
                  mock_instance, mock_blob, mock_low_disk, mock_nodes,
                  the_blob):
        mock_mariadb.get_all_namespace_names.return_value = ['system']
        mock_mariadb.delete_stale_transfers.return_value = 0
        mock_mariadb.delete_stale_cluster_operation_targets.return_value = 0
        mock_ipam.IPAMs.return_value = []
        mock_network.floating_network.return_value = None
        mock_artifact.Artifacts.return_value = []
        mock_instance.instance_blob_usage.return_value = {}
        mock_low_disk.return_value = []
        mock_nodes.return_value = []

        mock_mariadb.get_active_blob_uuids.return_value = [BLOB_UUID_1]
        mock_mariadb.get_expired_blob_uuids.return_value = []
        mock_mariadb.get_stale_transcoded_blob_uuids.return_value = []
        mock_blob.from_db.return_value = the_blob

        m = self._make_monitor()
        m._cluster_wide_cleanup(last_loop_run=0)
        return mock_mariadb

    def _make_blob(self):
        # A referenced blob, so the reaping branch above the locations
        # read is not entered and the pass reaches the replication
        # arithmetic.
        b = mock.MagicMock()
        b.uuid = BLOB_UUID_1
        b.ref_count = 1
        b.last_used = time.time()
        b.fetched_at = time.time()
        b.state.value = dbo.STATE_CREATED
        b.incomplete_healthy_locations = []
        return b

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_unreadable_locations_does_not_error_the_blob(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        b = self._make_blob()
        type(b).locations = mock.PropertyMock(
            side_effect=exceptions.DatabaseUnavailable('gone away'))

        db = self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)

        b.enter_error_state.assert_not_called()
        # The blob is skipped, not the pass: the sections after the
        # blob loop still run, so one unreadable blob does not stop the
        # expired-blob sweep behind it.
        db.get_expired_blob_uuids.assert_called_once_with()

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_a_genuinely_locationless_blob_is_still_errored(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # The negative control, and the behaviour which must not
        # change: a blob whose data really has gone is still recorded
        # as lost rather than retried forever (issue 4226).
        b = self._make_blob()
        b.locations = []

        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)

        b.enter_error_state.assert_called_once()


class NodeBlobOpDatabaseUnavailableTestCase(base.ShakenFistTestCase):
    """A tier outage must not error a node blob operation.

    ``dispatch_task()`` turns an exception from a task into
    ``STATE_ERROR``, which is permanent. Now that an unreadable
    ``Blob.locations`` raises rather than answering an empty list, that
    arm would convert every outage into a cluster full of errored
    operations. ``WorkItem.execute()`` already has the right answer for
    a ``DatabaseUnavailable``: leave the work item claimed for the
    stuck-row reaper.
    """

    def _make_op(self, error):
        op = node_blob_op.NodeBlobOp.__new__(node_blob_op.NodeBlobOp)
        op.log = mock.MagicMock()
        op.enter_error_state = mock.MagicMock()
        # blob_uuid is a read-only property, so it is patched on the
        # class rather than assigned here.
        op._verify_size_and_checksum = mock.MagicMock(side_effect=error)
        return op

    @mock.patch('shakenfist.operations.node_blob_op.NodeBlobOp.blob_uuid',
                BLOB_UUID_1)
    @mock.patch('shakenfist.operations.node_blob_op.Blob')
    def test_database_unavailable_propagates(self, mock_blob):
        op = self._make_op(exceptions.DatabaseUnavailable('gone away'))
        mock_blob.from_db.return_value = mock.MagicMock()

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            op.dispatch_task,
            node_blob_op.schema.model_tasks.verify_size_and_checksum)
        op.enter_error_state.assert_not_called()

    @mock.patch('shakenfist.operations.node_blob_op.NodeBlobOp.blob_uuid',
                BLOB_UUID_1)
    @mock.patch('shakenfist.operations.node_blob_op.Blob')
    def test_other_exceptions_still_error_the_operation(self, mock_blob):
        # The negative control: the error state arm is still reached by
        # everything which is actually the operation's own problem.
        op = self._make_op(ValueError('boom'))
        mock_blob.from_db.return_value = mock.MagicMock()

        op.dispatch_task(
            node_blob_op.schema.model_tasks.verify_size_and_checksum)
        op.enter_error_state.assert_called_once()
