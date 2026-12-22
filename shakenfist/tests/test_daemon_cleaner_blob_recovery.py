# Copyright 2019 Michael Still and contributors
"""The cleaner re-fetches a blob its own instances still need.

``_find_missing_blobs`` asked one question -- is a blob the database says
is on this node actually here? -- and answered a "no" by dropping the
location. That is honest and it is also the end of the matter: with the
location gone the blob leaves ``Node.blobs``, so nothing ever asks about
it again, and when the last location goes there is nothing left to
replicate from. ``docs/operator_guide/artifacts.md``, under "When a blob
goes missing from a node", is the single account of how that gap opens on
a running cluster (issue 5273).

These tests pin the second question: which blobs do the instances on this
node need, and what happens when one of them is not here.
"""

import os
from unittest import mock

from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.daemons.cleaner import main as cleaner_main
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations import baseclusteroperation as bco_schema
from shakenfist.tests import base


# Captured before anything patches os.path.exists, so that the fake below
# can answer for the blob store and defer every other path -- a blanket
# "nothing exists" would answer for testtools and logging too.
_REAL_EXISTS = os.path.exists

BLOB_STORE = '/srv/shakenfist/blobs/'

THIS_NODE = 'sf-3'
NODE_UUID = 'cc8b5f32-6f5a-4a1e-9e37-6c3a4a1b2c3d'
BLOB_UUID = 'ac3fb7a5-3d7a-40c7-a692-161aed39b46e'
INSTANCE_UUID = '1e5f0f4e-37ac-4a2e-9f0c-4a2b1c3d4e5f'


class FakeBlob:
    def __init__(self, locations, state='created', locations_error=None):
        self.uuid = BLOB_UUID
        self.state = mock.MagicMock()
        self.state.value = state
        self.events = []
        self._locations = locations
        self._locations_error = locations_error

    @property
    def locations(self):
        # The real property raises rather than answering an empty list
        # when the read fails, so a fake which could only answer a list
        # could not express the case which matters most here.
        if self._locations_error:
            raise self._locations_error
        return self._locations

    def add_event(self, event_type, message, extra=None):
        self.events.append((event_type, message, extra))


class CleanerBlobRecoveryTestCase(base.ShakenFistTestCase):
    def _fake_cache(self, path, extensions):
        if self.cache_present:
            return '%s.%s' % (path, extensions[0])
        return None

    def _fake_exists(self, path):
        if path.endswith('.partial'):
            return self.partial_present
        if path.startswith(BLOB_STORE):
            return self.blob_present
        return _REAL_EXISTS(path)

    def setUp(self):
        super().setUp()

        self.blob_present = False
        self.partial_present = False
        # Whether this node holds the blob's image cache transcode. The
        # default keeps the scenarios below about the blob store copy; the
        # tests which are about the transcode set it False.
        self.cache_present = True
        self.node = mock.MagicMock()
        self.node.uuid = NODE_UUID
        self.node.fqdn = THIS_NODE
        self.node.blobs = []
        self.node.events = []
        self.node.add_event.side_effect = (
            lambda event_type, message, extra=None:
            self.node.events.append((event_type, message, extra)))

        self.instance_obj = mock.MagicMock()
        self.instance_obj.events = []
        self.instance_obj.add_event.side_effect = (
            lambda event_type, message, extra=None:
            self.instance_obj.events.append((event_type, message, extra)))

        patches = [
            mock.patch.object(cleaner_main, 'node'),
            mock.patch.object(cleaner_main, 'instance'),
            mock.patch.object(cleaner_main, 'Blob'),
            mock.patch.object(cleaner_main, 'nbo_schema'),
            mock.patch.object(cleaner_main, 'mariadb'),
            mock.patch.object(cleaner_main.os.path, 'exists',
                              side_effect=self._fake_exists),
            mock.patch.object(
                cleaner_main.util_general, 'file_permutation_exists',
                side_effect=self._fake_cache),
        ]
        (self.mock_node, self.mock_instance, self.mock_blob,
         self.mock_nbo, self.mock_mariadb, _, _) = [
             p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

        self.mock_node.Node.from_db.return_value = self.node
        self.mock_blob.STATE_INITIAL = 'initial'
        self.mock_blob.STATE_CREATING = 'creating'
        self.mock_blob.STATE_CREATED = 'created'
        self.mock_blob.filepath.side_effect = (
            lambda blob_uuid: '%sac/%s' % (BLOB_STORE, blob_uuid))
        self.mock_instance.Instance.from_db.return_value = self.instance_obj
        self.mock_mariadb.get_cluster_operation_targets_for_object\
            .return_value = []

    def _monitor(self):
        """A monitor without running Daemon.__init__().

        That constructor renames the process and installs signal
        handlers, neither of which a unit test wants, so the memos
        __init__() would have made are made here instead.
        """
        m = cleaner_main.Monitor.__new__(cleaner_main.Monitor)
        m.pet_watchdog = mock.MagicMock()
        m._reported_unfetchable_blobs = {}
        m._requested_refetch_blobs = set()
        m._refetch_backoff = {}
        m._requested_cache_repairs = set()
        m._cache_repair_backoff = {}
        m._cache_repair_attempts = {}
        m._reported_unrepaired_cache = set()
        return m

    def _expire_backoff(self, m, blob_uuid=BLOB_UUID):
        """Pretend the re-fetch backoff for this blob has elapsed.

        Cheaper and more honest than patching time.time(), which is
        process wide: the memo is what the backoff is, so moving its
        deadline into the past is exactly what waiting would do.
        """
        _, interval = m._refetch_backoff[blob_uuid]
        m._refetch_backoff[blob_uuid] = (0, interval)

    def _expire_cache_backoff(self, m, blob_uuid=BLOB_UUID):
        """The same trick for the repair backoff."""
        _, interval = m._cache_repair_backoff[blob_uuid]
        m._cache_repair_backoff[blob_uuid] = (0, interval)

    def _run(self, usage, blob):
        self.mock_instance.instance_blob_usage.return_value = usage
        self.mock_blob.from_db.return_value = blob

        m = self._monitor()
        m._find_missing_blobs()
        return m

    def test_a_blob_with_a_peer_copy_is_refetched(self):
        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        # Both halves of what the instance needs, in this order: the blob
        # store copy, then the image cache transcode its disks chain to
        # (issue 5279).
        self.mock_nbo.create_and_enqueue.assert_called_once_with(
            NODE_UUID, BLOB_UUID,
            [self.mock_nbo.model_tasks.ensure_local,
             self.mock_nbo.model_tasks.ensure_image_cache],
            bco_schema.PRIORITY.background_high_io)

    def test_a_blob_with_no_copy_left_is_reported_everywhere(self):
        b = FakeBlob([])

        self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        # Nothing to fetch from, so nothing is asked for.
        self.mock_nbo.create_and_enqueue.assert_not_called()

        # The node's events are admin only, so they carry the detail. The
        # blob's are readable by any authenticated caller and the
        # instance's by its own namespace, so neither names a node or
        # another tenant's instance.
        self.assertEqual(
            [(EVENT_TYPE_AUDIT, 'blob lost, no copy remains in the cluster',
              {'blob': BLOB_UUID, 'instances': [INSTANCE_UUID]})],
            self.node.events)
        self.assertEqual(
            [(EVENT_TYPE_AUDIT, 'blob lost, no copy remains in the cluster',
              None)], b.events)
        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'instance cannot start until its backing blob is restored',
              {'blob': BLOB_UUID})], self.instance_obj.events)

    def test_a_hard_deleted_blob_is_still_reported(self):
        """The incident's end state: the blob row is gone too.

        ``instance_blob_usage()`` reads the uuid off the instance's own
        disk, so it answers for a blob whose row no longer exists. That
        is the one case where the only record which can be written is the
        node's and the instance's.
        """
        self._run({BLOB_UUID: [INSTANCE_UUID]}, None)

        self.assertEqual(1, len(self.node.events))
        self.assertEqual(1, len(self.instance_obj.events))
        self.mock_nbo.create_and_enqueue.assert_not_called()

    def test_a_blob_which_is_not_created_is_not_refetched(self):
        """ensure_local() refuses a blob which is not created.

        Enqueueing for one would be an operation per pass which cannot do
        anything, so a blob with locations but the wrong state is not
        asked for.
        """
        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6'], 'deleted'))

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual(1, len(self.node.events))

    def test_a_blob_which_is_not_created_is_not_reported_lost(self):
        """A copy which will not replicate is not a copy which is gone.

        Issue 5273 is a blob being reaped while an instance still needs
        it, so a soft deleted blob with surviving locations is the
        realistic case rather than a theoretical one. Un-deleting it
        restores the instance; telling an operator "no copy remains in
        the cluster" would send them to backups they do not need, and
        would say in a durable record that data is lost when it is not.
        """
        b = FakeBlob(['sf-6', 'sf-7'], 'deleted')

        self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'blob needed by an instance here is not in a replicable state',
              {'blob': BLOB_UUID, 'instances': [INSTANCE_UUID],
               'state': 'deleted', 'locations': 2})],
            self.node.events)
        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'blob needed by an instance here is not in a replicable state',
              None)], b.events)

        # The tenant facing message is the same either way, because the
        # instance cannot start either way, and the blob's state is not
        # something a tenant can act on.
        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'instance cannot start until its backing blob is restored',
              {'blob': BLOB_UUID})], self.instance_obj.events)

    def test_a_blob_which_loses_its_last_peer_is_reported_again(self):
        """The two conclusions are memoised separately.

        A deleted blob with copies elsewhere whose last copy then goes is
        a second discovery and a worse one, so the memo records which
        conclusion was reported rather than merely that one was.
        """
        b = FakeBlob(['sf-6'], 'deleted')
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)
        self.assertEqual(1, len(self.node.events))

        b._locations = []
        m._find_missing_blobs()

        self.assertEqual(
            ['blob needed by an instance here is not in a replicable state',
             'blob lost, no copy remains in the cluster'],
            [e[1] for e in self.node.events])

    def test_a_stale_location_on_this_node_is_not_a_copy(self):
        """This node's own location is not somewhere to fetch from.

        The drop loop above normally removes it, but that loop reads
        n.blobs through the tolerant get_references_from(), which answers
        an empty list for a read which did not happen. Acting on a
        surviving self location would enqueue an operation whose
        _attempt_transfer() filters its sources for nodes which cannot
        serve rather than for the local one, so it would pick this node as
        the source and fail.
        """
        b = FakeBlob([THIS_NODE])

        self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual(
            [(EVENT_TYPE_AUDIT, 'blob lost, no copy remains in the cluster',
              {'blob': BLOB_UUID, 'instances': [INSTANCE_UUID]})],
            self.node.events)

    def test_a_peer_beside_a_stale_location_is_still_fetched_from(self):
        """Filtering this node out must not filter the branch out.

        A node whose location survived is still a node with peers, so the
        self location has to come out of the list rather than out of the
        decision.
        """
        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob([THIS_NODE, 'sf-6']))

        self.mock_nbo.create_and_enqueue.assert_called_once()

    def test_the_peer_count_an_operator_reads_excludes_this_node(self):
        """The count is of copies which exist, not of rows which exist.

        An operator deciding whether a blob is recoverable is reading the
        number of other places it still is. Counting this node's own
        stale row names a copy which is exactly the one that has gone.
        """
        b = FakeBlob([THIS_NODE, 'sf-6'], 'deleted')

        self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'blob needed by an instance here is not in a replicable state',
              {'blob': BLOB_UUID, 'instances': [INSTANCE_UUID],
               'state': 'deleted', 'locations': 1})],
            self.node.events)

    def test_a_blob_which_is_not_created_yet_is_not_reported_lost(self):
        """Arriving is not lost.

        ``instance_blob_usage()`` reads the uuid off an instance's disk
        specification, which can name a blob -- a snapshot still in
        flight, say -- before any copy of it exists. Concluding data loss
        from that would put a durable and false "your instance cannot
        start" in a tenant's eventlog, which is the one thing here that
        must never be said wrongly.
        """
        for state in ('initial', 'creating'):
            b = FakeBlob([], state)
            self.node.events = []
            self.instance_obj.events = []

            self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

            self.assertEqual([], self.node.events, state)
            self.assertEqual([], b.events, state)
            self.assertEqual([], self.instance_obj.events, state)
            self.mock_nbo.create_and_enqueue.assert_not_called()

    def test_a_partial_file_means_the_blob_is_arriving(self):
        """A partial file is a blob arriving, not a blob missing.

        Not every transfer is a cluster operation this node can see: an
        image fetch during instance creation is inline, so the pending
        operation lookup cannot cover it. Without the partial check such
        an instance would produce one redundant operation and one event
        per pass for as long as the transfer took.
        """
        self.partial_present = True

        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual([], self.node.events)
        self.assertEqual([], self.instance_obj.events)

    def test_the_refetch_is_requested_again_but_evented_once(self):
        """The request has to repeat; the event must not.

        An operation which terminates without fetching anything -- too
        little disk space on the node, say -- leaves the gap open, so a
        later pass has to ask again. Writing the audit event again each
        time would fill the blob's eventlog with one fact for as long as
        the gap lasts, which is exactly what the memo one branch below
        exists to prevent.
        """
        b = FakeBlob(['sf-6'])
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self._expire_backoff(m)
        m._find_missing_blobs()
        self._expire_backoff(m)
        m._find_missing_blobs()

        self.assertEqual(3, self.mock_nbo.create_and_enqueue.call_count)
        self.assertEqual(1, len(b.events))

    def test_the_refetch_backs_off_rather_than_asking_every_pass(self):
        """A blob which cannot be fetched must not be asked for 288 times a day.

        Every attempt runs ensure_local(), which writes several events on
        the blob before failing, so a blob whose only remaining copies are
        on nodes which are down costs an operation and a handful of
        durable events every pass, indefinitely -- the same flooding the
        event memo prevents, arriving by another route.
        """
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        # The first request is immediate; the next pass is too soon.
        m._find_missing_blobs()
        m._find_missing_blobs()
        self.assertEqual(1, self.mock_nbo.create_and_enqueue.call_count)

        # Each repeat doubles the wait, up to the cap.
        intervals = []
        for _ in range(6):
            self._expire_backoff(m)
            m._find_missing_blobs()
            intervals.append(m._refetch_backoff[BLOB_UUID][1])

        self.assertEqual(
            [600, 1200, 2400, 3600, 3600, 3600], intervals)
        self.assertEqual(7, self.mock_nbo.create_and_enqueue.call_count)

    def test_a_blob_which_arrives_starts_the_backoff_over(self):
        """A new gap is not charged for the previous gap's wait."""
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))
        self._expire_backoff(m)
        m._find_missing_blobs()
        self.assertEqual(
            cleaner_main.REFETCH_RETRY_INITIAL * 2,
            m._refetch_backoff[BLOB_UUID][1])

        self.blob_present = True
        m._find_missing_blobs()
        self.assertEqual({}, m._refetch_backoff)

        self.blob_present = False
        m._find_missing_blobs()

        self.assertEqual(3, self.mock_nbo.create_and_enqueue.call_count)
        self.assertEqual(
            cleaner_main.REFETCH_RETRY_INITIAL,
            m._refetch_backoff[BLOB_UUID][1])

    def test_a_restored_blob_can_ask_again_later(self):
        """The re-fetch memo covers one gap, not the daemon's lifetime."""
        b = FakeBlob(['sf-6'])
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.blob_present = True
        m._find_missing_blobs()

        self.blob_present = False
        m._find_missing_blobs()

        self.assertEqual(2, len(b.events))

    def test_the_memos_only_hold_blobs_still_in_use(self):
        """Otherwise they grow for the life of a months-long process.

        A blob which is lost and then hard deleted, or whose last local
        instance goes away, never comes back through the branch which
        discards it.
        """
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob([]))
        self.assertEqual({BLOB_UUID: 'lost'}, m._reported_unfetchable_blobs)

        self.mock_instance.instance_blob_usage.return_value = {}
        m._find_missing_blobs()

        self.assertEqual({}, m._reported_unfetchable_blobs)
        self.assertEqual(set(), m._requested_refetch_blobs)

    def test_the_backoff_memo_only_holds_blobs_still_in_use(self):
        """The same, for the memo a fetchable blob populates.

        The loss memos are only ever written for a blob with nothing to
        fetch from, so they cannot show that the pruning covers the
        backoff as well.
        """
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))
        self.assertEqual([BLOB_UUID], list(m._refetch_backoff))

        self.mock_instance.instance_blob_usage.return_value = {}
        m._find_missing_blobs()

        self.assertEqual({}, m._refetch_backoff)

    def test_an_unexpected_failure_does_not_stop_the_pass(self):
        """One blob's problem is not the pass's, and not the daemon's.

        ``_run_inner()``'s caller does not catch, so an exception from
        here -- a blob uuid the operation schema rejects, an eventlog
        write which fails -- would abandon the remaining blobs and then
        exit the cleaner.
        """
        other = '2f0d1b3c-4a5e-4f6a-8b9c-0d1e2f3a4b5c'
        self.mock_nbo.create_and_enqueue.side_effect = [
            ValueError('not a uuid4'), None]

        self._run({BLOB_UUID: [INSTANCE_UUID], other: [INSTANCE_UUID]},
                  FakeBlob(['sf-6']))

        self.assertEqual(2, self.mock_nbo.create_and_enqueue.call_count)

    def test_a_present_blob_with_its_transcode_is_left_alone(self):
        self.blob_present = True

        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob([]))

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual([], self.node.events)
        self.assertEqual([], self.instance_obj.events)

    def test_a_present_blob_without_its_transcode_is_repaired(self):
        """The other half of issue 5279.

        A node can lose only the transcode: the blob store copy is there,
        the instance still cannot start, and nothing else rebuilds it. The
        pass which sees the blob present must ask for the transcode.
        """
        self.blob_present = True
        self.cache_present = False
        b = FakeBlob([])

        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.mock_nbo.create_and_enqueue.assert_called_once_with(
            NODE_UUID, BLOB_UUID,
            [self.mock_nbo.model_tasks.ensure_image_cache],
            bco_schema.PRIORITY.background_high_io)
        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'image cache transcode missing for a blob instances on this '
              'node boot from, rebuild requested')],
            [(e[0], e[1]) for e in b.events])

        # A transcode takes long enough that asking every pass would start
        # a second conversion of the same blob, so the request backs off
        # and the event does not repeat.
        m._find_missing_blobs()
        self.assertEqual(1, self.mock_nbo.create_and_enqueue.call_count)
        self.assertEqual(1, len(b.events))

    def test_a_repair_already_running_is_not_asked_for_again(self):
        """The guard the re-fetch branch uses, on the repair branch too.

        Two of ensure_image_cache()'s branches leave nothing at the
        entry's name for longer than the first backoff interval, so a pass
        after the backoff expires can meet an operation which is still
        running and ask for a second one at the same path.
        """
        self.blob_present = True
        self.cache_present = False
        b = FakeBlob([])

        with mock.patch.object(
                cleaner_main, '_blob_op_pending_on_node', return_value=True):
            m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual([], b.events)
        # Nor does the skipped pass spend the backoff, which would push the
        # next attempt out as though one had been made.
        self.assertNotIn(BLOB_UUID, m._cache_repair_backoff)

    def test_a_blob_which_is_not_created_is_not_repaired(self):
        """The state check the re-fetch branch makes, on the repair branch.

        instance_blob_usage() reads uuids off disk specifications, which can
        name a blob that has since been deleted, so without this a deleted
        blob whose file is still on disk buys a conversion of several
        gigabytes whose output the next sweep unlinks as an orphan.
        """
        self.blob_present = True
        self.cache_present = False
        b = FakeBlob([], state='deleted')

        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual([], b.events)
        self.assertNotIn(BLOB_UUID, m._cache_repair_backoff)

    def test_a_repair_which_keeps_failing_is_escalated_once(self):
        """A repair which cannot succeed has to stop sounding like a request.

        The re-fetch branch reports at error once per gap when it cannot
        proceed; the repair branch retried for ever having written only
        that a rebuild was requested, which is the opposite of the signal
        an operator needs for the case the manual recipe exists for.
        """
        self.blob_present = True
        self.cache_present = False
        b = FakeBlob([])

        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)
        self.assertEqual(
            1, self.mock_nbo.create_and_enqueue.call_count)

        for _ in range(cleaner_main.CACHE_REPAIR_ESCALATE_AFTER - 1):
            self._expire_cache_backoff(m)
            m._find_missing_blobs()

        messages = [e[1] for e in b.events]
        escalated = [m for m in messages if 'could not be rebuilt' in m]
        self.assertEqual(1, len(escalated))
        self.assertIn('an operator is needed', escalated[0])
        self.assertEqual(
            cleaner_main.CACHE_REPAIR_ESCALATE_AFTER,
            self.mock_nbo.create_and_enqueue.call_count)

        # Once reported, the escalation does not repeat.
        self._expire_cache_backoff(m)
        m._find_missing_blobs()
        self.assertEqual(
            1, len([e for e in b.events if 'could not be rebuilt' in e[1]]))

    def test_the_loss_is_evented_and_logged_once(self):
        """One discovery, one report, on both channels.

        A lost blob is rediscovered every pass for as long as it stays
        lost, which at a five minute cadence is 288 discoveries a day, and
        a gap only an operator can close lasts as long as they take: issue
        5326 ran 36 hours and about 860 ERRORs. So the log line goes with
        the events rather than ahead of the memo. "Events and logs are
        different channels": the eventlogs are where the still-open gap
        lives, and the ERROR is the notice that it opened.
        """
        b = FakeBlob([])
        with self.assertLogs(
                'shakenfist.daemons.cleaner.main', level='ERROR') as logs:
            m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

            m._find_missing_blobs()
            m._find_missing_blobs()

        self.assertEqual(1, len(self.node.events))
        self.assertEqual(1, len(b.events))
        self.assertEqual(1, len(self.instance_obj.events))
        self.assertEqual(
            1, len([r for r in logs.records
                    if r.funcName == '_recover_one_needed_blob']),
            'the loss was logged more than once')

    def test_a_restored_blob_is_logged_again_when_it_is_lost_again(self):
        """The log follows the memo, so a second gap is a second ERROR.

        Quietening the repeat must not quieten a rediscovery: a blob
        lost, restored and lost again is two discoveries, and an operator
        who fixed it needs telling that it broke a second time.
        """
        b = FakeBlob([])
        with self.assertLogs(
                'shakenfist.daemons.cleaner.main', level='ERROR') as logs:
            m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

            self.blob_present = True
            m._find_missing_blobs()

            self.blob_present = False
            m._find_missing_blobs()

        self.assertEqual(
            2, len([r for r in logs.records
                    if r.funcName == '_recover_one_needed_blob']))

    def test_a_restored_blob_can_be_reported_lost_again(self):
        """The memo is cleared when the blob comes back.

        Otherwise a blob lost, restored by an operator and lost a second
        time would be reported once in the life of the daemon.
        """
        b = FakeBlob([])
        m = self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.blob_present = True
        m._find_missing_blobs()

        self.blob_present = False
        m._find_missing_blobs()

        self.assertEqual(2, len(self.node.events))

    def test_an_inflight_transfer_is_not_requested_again(self):
        """A transfer in flight is not re-requested every pass.

        A multi-gigabyte blob takes longer to arrive than the pass
        interval, so without this each pass would enqueue another
        operation for work already under way.
        """
        op = mock.MagicMock()
        op.is_outstanding.return_value = True
        op.node_uuid = NODE_UUID
        target = mock.MagicMock()
        target.operation_type = 'node_blob_op'
        self.mock_mariadb.get_cluster_operation_targets_for_object\
            .return_value = [target]

        with mock.patch.object(cleaner_main, 'get_object_class',
                               return_value=mock.MagicMock(
                                   from_db=mock.MagicMock(return_value=op))):
            self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        self.mock_nbo.create_and_enqueue.assert_not_called()

    def test_an_outstanding_operation_on_another_node_does_not_count(self):
        op = mock.MagicMock()
        op.is_outstanding.return_value = True
        op.node_uuid = 'some-other-node-uuid'
        target = mock.MagicMock()
        target.operation_type = 'node_blob_op'
        self.mock_mariadb.get_cluster_operation_targets_for_object\
            .return_value = [target]

        with mock.patch.object(cleaner_main, 'get_object_class',
                               return_value=mock.MagicMock(
                                   from_db=mock.MagicMock(return_value=op))):
            self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        self.mock_nbo.create_and_enqueue.assert_called_once()

    def test_an_operation_type_this_version_does_not_know_is_not_pending(self):
        """A retired operation type must not stall the blob forever.

        get_object_class() raises NoSuchObject for a type which is no
        longer in OBJECT_NAMES_TO_CLASSES. Letting that out would reach
        the per-blob catch and defer the blob -- this pass and every pass
        after it, for as long as that target row existed -- with no
        re-fetch and no loss report, visible only as an ignored
        exception.
        """
        target = mock.MagicMock()
        target.operation_type = 'node_blob_op_v1'
        self.mock_mariadb.get_cluster_operation_targets_for_object\
            .return_value = [target]

        with mock.patch.object(
                cleaner_main, 'get_object_class',
                side_effect=cleaner_main.NoSuchObject('node_blob_op_v1')):
            self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        self.mock_nbo.create_and_enqueue.assert_called_once()

    def test_an_unreadable_operation_list_defers_rather_than_duplicates(self):
        """An unreadable list is not an empty one.

        ``get_cluster_operation_targets_for_object()`` answers a failed
        read with no rows unless asked to raise, which a caller acting on
        the absence cannot tell from "nothing outstanding". Being wrong
        the way this code is wrong costs one pass of delay; being wrong
        the other way transfers the same blob twice.
        """
        self.mock_mariadb.get_cluster_operation_targets_for_object\
            .side_effect = cleaner_main.exceptions.DatabaseUnavailable('nope')

        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        self.mock_nbo.create_and_enqueue.assert_not_called()
        _, kwargs = self.mock_mariadb\
            .get_cluster_operation_targets_for_object.call_args
        self.assertTrue(kwargs['raise_on_error'])
        self.assertTrue(kwargs['pending_only'])

    def test_the_pending_lookup_names_the_blob(self):
        self._run({BLOB_UUID: [INSTANCE_UUID]}, FakeBlob(['sf-6']))

        args, _ = self.mock_mariadb\
            .get_cluster_operation_targets_for_object.call_args
        self.assertEqual((ObjectType.BLOB, BLOB_UUID), args)

    def test_one_instance_walk_per_pass(self):
        """Not one per blob.

        ``instance_blob_usage()`` reads every healthy instance on the node
        and each disk's dependency chain, which is why calling the
        per-blob form in a loop is a documented defect (issues 3502 and
        3876).
        """
        usage = {BLOB_UUID: [INSTANCE_UUID],
                 '2f0d1b3c-4a5e-4f6a-8b9c-0d1e2f3a4b5c': [INSTANCE_UUID]}

        self._run(usage, FakeBlob(['sf-6']))

        self.assertEqual(
            1, self.mock_instance.instance_blob_usage.call_count)
        self.mock_instance.instance_blob_usage.assert_called_once_with(
            node=NODE_UUID)

    def test_an_unreadable_usage_map_skips_the_pass(self):
        """An unreadable answer is not a node with no instances."""
        self.mock_instance.instance_blob_usage.side_effect = (
            cleaner_main.exceptions.DatabaseUnavailable('nope'))

        m = self._monitor()
        m._find_missing_blobs()

        self.mock_nbo.create_and_enqueue.assert_not_called()
        self.assertEqual([], self.node.events)

    def test_an_unreadable_blob_is_never_reported_lost(self):
        """"No copy remains" must not be drawn from a read that did not happen.

        ``Blob.locations`` raises rather than answering an empty list for
        a failed read, so this cannot happen by way of the empty answer.
        It is pinned anyway, because the consequence of getting it wrong
        is a durable record telling a tenant their data is gone when it
        is not -- and because one unreadable blob must not abandon the
        rest of the pass.
        """
        b = FakeBlob(
            [],
            locations_error=cleaner_main.exceptions.DatabaseUnavailable(
                'nope'))

        self._run({BLOB_UUID: [INSTANCE_UUID]}, b)

        self.assertEqual([], self.node.events)
        self.assertEqual([], self.instance_obj.events)
        self.mock_nbo.create_and_enqueue.assert_not_called()

    def test_an_absent_node_record_asks_nothing(self):
        self.mock_node.Node.from_db.return_value = None
        self.mock_instance.instance_blob_usage.return_value = {
            BLOB_UUID: [INSTANCE_UUID]}

        m = self._monitor()
        m._find_missing_blobs()

        self.mock_instance.instance_blob_usage.assert_not_called()
        self.mock_nbo.create_and_enqueue.assert_not_called()
