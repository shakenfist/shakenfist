# Copyright 2026 Michael Still and contributors
#
# The cluster maintainer reaps blobs with no references which have not
# been used for 300 seconds. A blob under fetch has no references, so
# only a fresh last_used protects it: http_fetch() persists one as a
# heartbeat (issue 4000, and see test_blob_http_fetch.py). These tests
# pin the reaper side -- a fresh last_used survives, a stale one is
# reaped, and a never-used blob gets its grace period from fetched_at.
#
# The heartbeat only covers a running writer, so the reaper also refuses
# a blob targeted by a pending mutating cluster operation (issue 5182)
# or one a healthy instance is booted from (issue 5326).

import threading
import time
from unittest import mock

from shakenfist import exceptions
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.daemons.cluster import main as cluster_main
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


BLOB_UUID_1 = '11111111-1111-4111-8111-111111111111'
BLOB_UUID_2 = '22222222-2222-4222-8222-222222222222'
INSTANCE_UUID_1 = '44444444-4444-4444-8444-444444444444'
INSTANCE_UUID_2 = '55555555-5555-4555-8555-555555555555'


class ClusterBlobReaperTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        # Each fake blob's ref_count PropertyMock, by uuid. See
        # _assert_count_was_read().
        self._ref_count_mocks = {}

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
                  the_blob, pending_operation=False, blob_usage=None):
        """Run one cleanup pass over one blob, or over a list of them."""
        blobs = the_blob if isinstance(the_blob, list) else [the_blob]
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
        # Which instances are using which blobs. An empty map is "no
        # instance is using anything", which every reaping test below
        # needs; a test which wants the guard says so.
        mock_instance.instance_blob_usage.return_value = blob_usage or {}
        mock_low_disk.return_value = []
        mock_nodes.return_value = []

        # Whether a cluster operation is in flight against the blob.
        # Left unset this is a MagicMock, which is truthy, and every
        # reaping test below would pass vacuously.
        mock_mariadb.has_pending_cluster_operation_target.return_value = (
            pending_operation)

        mock_mariadb.get_active_blob_uuids.return_value = [
            str(b.uuid) for b in blobs]
        mock_mariadb.get_expired_blob_uuids.return_value = []
        mock_mariadb.get_stale_transcoded_blob_uuids.return_value = []
        # Keyed by uuid rather than ordered, because the loop reads each
        # uuid from the list above and a side_effect list would couple
        # the test to how many times the pass happens to call from_db().
        by_uuid = {str(b.uuid): b for b in blobs}
        # Keyword arguments are swallowed because the later phases of the
        # pass -- the in-use heartbeat in particular -- read the same
        # blobs back with suppress_failure_audit set.
        mock_blob.from_db.side_effect = (
            lambda u, **kwargs: by_uuid.get(str(u)))

        m = self._make_monitor()
        m._cluster_wide_cleanup(last_loop_run=0)

    def _make_blob(self, last_used, fetched_at, ref_count=0,
                   ref_count_error=None, uuid=BLOB_UUID_1):
        b = mock.MagicMock()
        b.uuid = uuid
        # mock builds a fresh subclass per instance, so a PropertyMock
        # on type(b) affects this blob alone. A readable count is a
        # PropertyMock too, rather than a plain attribute, so that
        # _assert_count_was_read() below works for every blob and not
        # only for the ones whose count fails.
        if ref_count_error is None:
            counter = mock.PropertyMock(return_value=ref_count)
        else:
            counter = mock.PropertyMock(side_effect=ref_count_error)
        type(b).ref_count = counter
        # Kept here rather than read back off the class: PropertyMock is
        # a descriptor, so type(b).ref_count invokes it instead of
        # handing back the mock, and for the failing blobs that means
        # raising the very exception the assertion wants to ask about.
        self._ref_count_mocks[str(uuid)] = counter
        b.last_used = last_used
        b.fetched_at = fetched_at
        return b

    def _assert_count_was_read(self, b):
        """The blob was actually examined, not skipped before the guard.

        Every negative assertion in this file is ``assertNotEqual(
        STATE_DELETED, b.state)``, which on a MagicMock is true before
        the pass runs at all. So each one would also pass if the loop
        never reached the blob -- a changed grace period, a from_db()
        which answered None, an exception in an earlier phase. Reading
        the count is the first thing the loop does with a blob, so
        asserting it happened is what tells "guarded" from "never
        examined".
        """
        self.assertTrue(
            self._ref_count_mocks[str(b.uuid)].called,
            'the pass never read this blob\'s reference count, so the '
            'assertion that it survived proves nothing')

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
        self._assert_count_was_read(b)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_a_transient_count_failure_is_also_not_reaped(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # The canonical issue 5181 case: a lock wait timeout on this
        # blob's count. It is reported as UNAVAILABLE and so arrives as
        # plain DatabaseUnavailable, not DatabaseCallFailed -- a guard
        # which caught only the subclass would miss the very failure the
        # issue was filed about.
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600,
            ref_count_error=exceptions.DatabaseUnavailable('lock wait'))
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        self.assertNotEqual(dbo.STATE_DELETED, b.state)
        self._assert_count_was_read(b)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_one_blobs_count_failure_does_not_stop_the_pass(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # The promise the per-blob arm makes. A contended row on one
        # blob must not abandon every later cleanup phase, which is what
        # letting the exception out of the loop does -- and would do on
        # every pass for as long as the contention lasts.
        failed = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600,
            ref_count_error=exceptions.DatabaseUnavailable('lock wait'),
            uuid=BLOB_UUID_1)
        reapable = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600,
            uuid=BLOB_UUID_2)

        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes,
            [failed, reapable])

        self.assertNotEqual(dbo.STATE_DELETED, failed.state)
        self._assert_count_was_read(failed)
        # Reached at all only because the first blob did not end the
        # pass, which is the thing under test.
        self.assertEqual(dbo.STATE_DELETED, reapable.state)

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_a_tier_which_dies_mid_loop_ends_the_pass(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # The other side of the budget: a client cannot tell one
        # contended row from a dead tier, so enough failures in a row
        # end the pass rather than spend a full _grpc_call retry budget
        # per blob for every blob on the cluster.
        blobs = [
            self._make_blob(
                last_used=time.time() - 400, fetched_at=time.time() - 600,
                ref_count_error=exceptions.DatabaseUnavailable('tier down'),
                uuid=f'1111111{n}-1111-4111-8111-111111111111')
            for n in range(
                cluster_main.MAX_CONSECUTIVE_BLOB_COUNT_FAILURES + 1)]

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            self._run_pass,
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, blobs)

        for b in blobs:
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
    def test_a_recovered_count_resets_the_budget(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # Consecutive, not cumulative. A cluster with scattered
        # contention must not accumulate its way to an abandoned pass
        # over thousands of blobs, so a count which succeeded clears the
        # streak. One more failure than the budget, every other blob
        # readable, and the pass still finishes.
        blobs = []
        for n in range(cluster_main.MAX_CONSECUTIVE_BLOB_COUNT_FAILURES + 1):
            blobs.append(self._make_blob(
                last_used=time.time() - 400, fetched_at=time.time() - 600,
                ref_count_error=exceptions.DatabaseUnavailable('lock wait'),
                uuid=f'2222222{n}-2222-4222-8222-222222222222'))
            blobs.append(self._make_blob(
                last_used=time.time() - 400, fetched_at=time.time() - 600,
                uuid=f'3333333{n}-3333-4333-8333-333333333333'))

        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, blobs)

        self.assertEqual(dbo.STATE_DELETED, blobs[-1].state)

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
        self._assert_count_was_read(b)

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
        self._assert_count_was_read(b)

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
            last_used=time.time() - 400, fetched_at=time.time() - 600,
            ref_count=1)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b)
        mock_mariadb.has_pending_cluster_operation_target.assert_not_called()

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_zero_ref_blob_an_instance_is_using_survives(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # Issue 5326. This is what a running instance's backing image
        # looked like on sfcbr: an instance created from an image URL
        # never referenced the blob it boots from, and the artifact which
        # supplied it dropped its own reference when a newer version of
        # the image landed. Everything the reaper looked at said reap it,
        # and two healthy instances were booted from it.
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b,
            blob_usage={BLOB_UUID_1: [INSTANCE_UUID_1, INSTANCE_UUID_2]})
        self.assertNotEqual(dbo.STATE_DELETED, b.state)
        self._assert_count_was_read(b)
        b.add_event.assert_not_called()

    @mock.patch('shakenfist.daemons.cluster.main.Nodes')
    @mock.patch('shakenfist.daemons.cluster.main.nodes_by_free_disk_descending')
    @mock.patch('shakenfist.daemons.cluster.main.Blob')
    @mock.patch('shakenfist.daemons.cluster.main.instance')
    @mock.patch('shakenfist.daemons.cluster.main.artifact')
    @mock.patch('shakenfist.daemons.cluster.main.remove_abandoned_uploads')
    @mock.patch('shakenfist.daemons.cluster.main.network')
    @mock.patch('shakenfist.daemons.cluster.main.ipam')
    @mock.patch('shakenfist.daemons.cluster.main.mariadb')
    def test_an_instance_using_another_blob_does_not_protect_this_one(
            self, mock_mariadb, mock_ipam, mock_network,
            mock_remove_uploads, mock_artifact, mock_instance, mock_blob,
            mock_low_disk, mock_nodes):
        # The guard is per blob, not "are there instances at all". A
        # cluster with running instances must still reclaim the blobs
        # none of them are using, or the reaper stops working the moment
        # anything is running.
        b = self._make_blob(
            last_used=time.time() - 400, fetched_at=time.time() - 600)
        self._run_pass(
            mock_mariadb, mock_ipam, mock_network, mock_artifact,
            mock_instance, mock_blob, mock_low_disk, mock_nodes, b,
            blob_usage={BLOB_UUID_2: [INSTANCE_UUID_1]})
        self.assertEqual(dbo.STATE_DELETED, b.state)
