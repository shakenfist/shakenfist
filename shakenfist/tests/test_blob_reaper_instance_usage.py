# Copyright 2026 Michael Still and contributors
#
# A blob a running instance is booted from is not reapable, whatever
# its reference count says.
#
# An instance created from an image URL carries no blob uuid in its disk
# specification, so until Instance._record_disk_blob_references() landed
# nothing referenced the image it boots from; the only thing keeping it
# alive was a 300 second last_used window, and a timer is not a guard
# (issue 5326). The cluster daemon's sweep takes the same guard and is
# covered in test_daemon_cluster_blob_reaper.

import time
from unittest import mock

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.daemons.cluster import scheduled_tasks as st
from shakenfist.exceptions import DatabaseUnavailable
from shakenfist.tests import base
from shakenfist.tests.test_daemon_cluster_scheduled_tasks import FakeBlob


BLOB_UUID_1 = '11111111-1111-4111-8111-111111111111'
BLOB_UUID_2 = '22222222-2222-4222-8222-222222222222'
INSTANCE_UUID_1 = '44444444-4444-4444-8444-444444444444'
INSTANCE_UUID_2 = '55555555-5555-4555-8555-555555555555'


class BlobSweepInstanceUsageTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        while not st.BLOB_CHECKS_QUEUE.empty():
            st.BLOB_CHECKS_QUEUE.get(block=False)

        # Nothing is in flight against the blob unless a test says so.
        # Unpatched this reaches a real database engine, where the read
        # failure fails closed to True and would stop every deletion here
        # vacuously.
        mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks.mariadb'
            '.has_pending_cluster_operation_target',
            return_value=False).start()
        mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks.mariadb'
            '.get_blob_hashes', return_value=[]).start()
        mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks.mariadb'
            '.get_cluster_operation_targets_for_object',
            return_value=[]).start()
        mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks.nbo_schema'
            '.create_and_enqueue').start()
        self.mock_usage = mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks'
            '.instance_blob_usage', return_value={}).start()
        self.addCleanup(mock.patch.stopall)

    def _sweep(self, *blobs):
        """One sweep over blobs well outside the grace period."""
        for b in blobs:
            st.BLOB_CHECKS_QUEUE.put(b)
        st._process_per_blob_queue(execution_limit=5)

    def _reapable_blob(self, uuid=BLOB_UUID_1):
        return FakeBlob(
            uuid, ref_count=0,
            last_used=time.time() - 400, fetched_at=time.time() - 600)

    def test_a_blob_an_instance_is_using_is_not_deleted(self):
        self.mock_usage.return_value = {
            BLOB_UUID_1: [INSTANCE_UUID_1, INSTANCE_UUID_2]}

        b = self._reapable_blob()
        self._sweep(b)

        self.assertEqual(dbo.STATE_CREATED, b._state_value)
        # No audit event either: the blob was never a deletion candidate
        # the operator needs told about.
        self.assertEqual([], b.events)

    def test_a_blob_no_instance_is_using_is_still_deleted(self):
        # The guard is per blob, not "are there instances at all". A
        # cluster with running instances must still reclaim what none of
        # them is using, or the sweep stops reclaiming anything.
        self.mock_usage.return_value = {BLOB_UUID_2: [INSTANCE_UUID_1]}

        b = self._reapable_blob()
        self._sweep(b)

        self.assertEqual(dbo.STATE_DELETED, b._state_value)

    def test_an_unreadable_usage_map_does_not_delete_the_blob(self):
        # The question is whether anything still needs the blob, and an
        # answer which did not arrive is not "nothing does". Deleting on
        # one would turn a database wobble into data loss, which is the
        # same mistake as issue 5181's count of zero.
        self.mock_usage.side_effect = DatabaseUnavailable('tier down')

        b = self._reapable_blob()
        self._sweep(b)

        self.assertEqual(dbo.STATE_CREATED, b._state_value)

    def test_the_instance_walk_happens_once_for_the_whole_sweep(self):
        # The walk reads every healthy instance and every disk's
        # dependency chain (issues 3502 and 3876), so a sweep which asked
        # per blob would put the cluster's instance count times its
        # reapable blob count on the database load budget.
        self._sweep(*[self._reapable_blob(uuid=f'3333333{n}-3333-4333-'
                                               '8333-333333333333')
                      for n in range(4)])

        self.mock_usage.assert_called_once_with()

    def test_a_referenced_blob_does_not_trigger_the_instance_walk(self):
        # Asked only of a blob the sweep would otherwise delete, so a
        # cluster of properly referenced blobs never pays for it.
        b = FakeBlob(BLOB_UUID_1, ref_count=1, locations=[])
        self._sweep(b)

        self.mock_usage.assert_not_called()

    def test_a_blob_inside_the_grace_period_does_not_trigger_the_walk(self):
        b = FakeBlob(
            BLOB_UUID_1, ref_count=0,
            last_used=time.time(), fetched_at=time.time())
        self._sweep(b)

        self.mock_usage.assert_not_called()
