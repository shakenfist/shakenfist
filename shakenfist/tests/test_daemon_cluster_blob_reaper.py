# Copyright 2026 Michael Still and contributors
#
# The cluster maintainer reaps blobs with no references which have not
# been used for 300 seconds. A blob under fetch has no references (the
# artifact index reference is only created once the fetch succeeds),
# so the only thing standing between an in-flight fetch and the reaper
# is a fresh last_used: http_fetch() persists one as a heartbeat while
# data is flowing (issue 4000, and see test_blob_http_fetch.py). These
# tests pin the reaper side of that contract -- a fresh last_used
# survives the pass, a stale one is reaped, and a never-used blob gets
# its grace period from fetched_at.
#
# The heartbeat is not the whole protection, because it only covers a
# writer which is already running: a blob whose operation is still
# queued has nothing ticking for it. So the reaper also refuses to
# delete a blob which is the target of a pending mutating cluster
# operation, however long that operation takes (issue 5182).

import threading
import time
from unittest import mock

from shakenfist import exceptions
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.daemons.cluster import main as cluster_main
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


BLOB_UUID_1 = '11111111-1111-4111-8111-111111111111'


class ClusterBlobReaperTestCase(base.ShakenFistTestCase):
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
                  the_blob, pending_operation=False):
        # The orphan artifact sweep lists namespaces once per pass and
        # treats an empty list as an unreadable one, skipping the rest
        # of the cleanup. A bare MagicMock iterates empty, so this has
        # to be set for the blob section below to be reached at all.
        mock_mariadb.get_all_namespace_names.return_value = ['system']
        mock_mariadb.delete_stale_transfers.return_value = 0
        mock_mariadb.delete_stale_cluster_operation_targets.return_value = 0
        mock_ipam.IPAMs.return_value = []
        mock_network.floating_network.return_value = None
        mock_artifact.Artifacts.return_value = []
        mock_instance.instance_blob_usage.return_value = {}
        mock_low_disk.return_value = []
        mock_nodes.return_value = []

        # Whether a cluster operation is in flight against the blob.
        # Left unset this is a MagicMock, which is truthy, and every
        # reaping test below would pass vacuously.
        mock_mariadb.has_pending_cluster_operation_target.return_value = (
            pending_operation)

        mock_mariadb.get_active_blob_uuids.return_value = [BLOB_UUID_1]
        mock_mariadb.get_expired_blob_uuids.return_value = []
        mock_mariadb.get_stale_transcoded_blob_uuids.return_value = []
        mock_blob.from_db.return_value = the_blob

        m = self._make_monitor()
        m._cluster_wide_cleanup(last_loop_run=0)

    def _make_blob(self, last_used, fetched_at, ref_count_error=None):
        b = mock.MagicMock()
        b.uuid = BLOB_UUID_1
        if ref_count_error is None:
            b.ref_count = 0
        else:
            # mock builds a fresh subclass per instance, so a
            # PropertyMock on type(b) affects this blob alone.
            type(b).ref_count = mock.PropertyMock(
                side_effect=ref_count_error)
        b.last_used = last_used
        b.fetched_at = fetched_at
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
    def test_a_blob_whose_count_cannot_be_read_is_not_reaped(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # Everything else about this blob says reap it: no fresh
        # heartbeat, fetched long ago. The count is the only thing
        # standing between it and deletion, and it did not happen, so
        # zero is not an answer the reaper may act on (issue 5181).
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600,
            ref_count_error=exceptions.DatabaseCallFailed('refused'))
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        self.assertNotEqual(dbo.STATE_DELETED, b.state)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_a_tier_wide_failure_ends_the_pass(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # DatabaseUnavailable is not per-blob: every remaining blob would
        # spend a full _grpc_call retry budget learning the same thing, so
        # it propagates to the maintenance pass rather than being caught
        # per item. The blob is still not deleted.
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600,
            ref_count_error=exceptions.DatabaseUnavailable('tier down'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            self._run_pass,
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        self.assertNotEqual(dbo.STATE_DELETED, b.state)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_zero_ref_blob_with_fresh_last_used_survives(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # This is what a healthy in-flight fetch looks like: no
        # references yet, a fetched_at outside the grace period, but a
        # heartbeat within the last 30 seconds.
        b = self._make_blob(
            last_used=time.time() - 10, fetched_at=time.time() - 600)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        self.assertNotEqual(dbo.STATE_DELETED, b.state)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_zero_ref_blob_with_stale_last_used_is_reaped(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # This is what a dead or stalled fetch looks like: the
        # heartbeat stopped more than 300 seconds ago.
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        self.assertEqual(dbo.STATE_DELETED, b.state)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_zero_ref_blob_never_used_gets_grace_from_fetched_at(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # A brand new blob whose fetch has not yet reported progress has
        # no last_used at all, and gets its grace period from fetched_at.
        b = self._make_blob(last_used=None, fetched_at=time.time() - 10)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        self.assertNotEqual(dbo.STATE_DELETED, b.state)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_zero_ref_blob_with_pending_operation_survives(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # This is what a blob waiting on the queue looks like: the
        # operation which will attach its reference has been enqueued but
        # has not started, so no heartbeat has ever run and last_used is
        # as stale as the dead fetch above. The pending operation is the
        # only thing which tells the two apart (issue 5182).
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b,
            pending_operation=True)
        self.assertNotEqual(dbo.STATE_DELETED, b.state)
        b.add_event.assert_not_called()

        # The question asked is the one whose contract excludes
        # observational operations, so a checksum verification of a
        # replica does not hold an unreferenced blob alive.
        mock_mariadb.has_pending_cluster_operation_target.assert_called_once_with(
            ObjectType.BLOB, BLOB_UUID_1)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_referenced_blob_is_not_asked_about_operations(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # The guard costs a query, and the pass walks every active blob
        # on the cluster. It is therefore asked only of a blob which
        # would otherwise be deleted this pass, which keeps it off the
        # database load budget for a cluster of referenced blobs.
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600)
        b.ref_count = 1
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        mock_mariadb.has_pending_cluster_operation_target.assert_not_called()
