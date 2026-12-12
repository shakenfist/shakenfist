# Copyright 2026 Michael Still and contributors
"""The dependency-wait silence budget, and the progress which resets it.

Issue 4748. Before this, both dispatchers gave up on a dependency at a
flat ``current_defer_count >= DEPENDENCY_DEFER_BUDGET``, which spends
355.5 seconds of wall clock and asks nothing about whether the
dependency is doing anything. A 443 MB blob transfer moving at
0.46 MB/s and a transfer which had died were given up on at exactly the
same moment, and five scheduled image rebuilds died of the first while
being indistinguishable from the second.
"""
from unittest import mock

from shakenfist.daemons.queues.workitem import dependency_defer_delay
from shakenfist import exceptions
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import DEPENDENCY_DEFER_BUDGET
from shakenfist.operations.baseoperation import \
    DEPENDENCY_DEFER_BUDGET_SECONDS
from shakenfist.operations.baseoperation import DEPENDENCY_WAIT_CEILING
from shakenfist.operations.baseoperation import dependency_wait_exhausted
from shakenfist.operations.baseoperation import dependency_wait_record
from shakenfist.operations.baseoperation import restore_dependency_wait
from shakenfist.operations.artifact_fetch_op import ArtifactFetchOp
from shakenfist.operations.net_op import NetOp
from shakenfist.schema.object_state import State
from shakenfist.schema.operations import net_op as net_op_schema
from shakenfist.tests import base


OP_UUID = '11111111-1111-4111-8111-111111111111'
NETWORK_UUID = '22222222-2222-4222-8222-222222222222'
DEP_UUID = '77777777-7777-4777-8777-777777777777'
OTHER_DEP_UUID = '99999999-9999-4999-8999-999999999999'


def _make_net_op():
    return NetOp({
        'uuid': OP_UUID,
        'network_uuid': NETWORK_UUID,
        'node_uuid': None,
        'priority': 'user_facing_high_io',
        'request_id': None,
        'depends_on': None,
        'runs_after': None,
        'tasks': ['network_ensure_mesh'],
        'version': net_op_schema.current_version,
    })


def _dependency(uuid=DEP_UUID, token=None):
    dep = mock.MagicMock()
    dep.uuid = uuid
    dep.progress_token.return_value = token
    return dep


class DeferBudgetSecondsTestCase(base.ShakenFistTestCase):
    """The budget is stated in defers; this is what that costs.

    DEPENDENCY_DEFER_BUDGET_SECONDS exists because the comment above the
    budget claimed "roughly six minutes" for years while the ladder
    actually sums to 355.5s, and every triage of this issue family had
    to re-derive the real figure by hand. A constant nobody checks is
    the same comment with a different syntax, so it is checked.
    """

    def test_the_stated_seconds_are_the_ladder_it_actually_walks(self):
        spent = sum(dependency_defer_delay(n)
                    for n in range(DEPENDENCY_DEFER_BUDGET))
        self.assertAlmostEqual(DEPENDENCY_DEFER_BUDGET_SECONDS, spent,
                               places=4)

    def test_the_ceiling_is_longer_than_the_measured_worst_transfer(self):
        """Issue 4748's slower measured transfer took 961 seconds from
        set up to complete. A ceiling under that would make the progress
        term decorative."""
        spent = sum(dependency_defer_delay(n)
                    for n in range(DEPENDENCY_WAIT_CEILING))
        self.assertGreater(spent, 961)
        # The figure the constant's comment and the dispatcher guide give.
        self.assertAlmostEqual(3505.5, spent, places=4)


class ProgressTokenDefaultTestCase(base.ShakenFistTestCase):
    """The seam's default, which is what made it a no-op on landing."""

    def test_a_cluster_operation_shows_no_progress_by_default(self):
        self.assertIsNone(_make_net_op().progress_token())


class DependencyWaitExhaustedTestCase(base.ShakenFistTestCase):

    def setUp(self):
        super().setUp()
        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

    def test_the_first_question_starts_the_waits_clock(self):
        """Nothing else starts it. The duration in the abandon message
        is only true if the clock is running from the first defer, and
        every test which sets it by hand would pass without this."""
        op = _make_net_op()
        self.assertIsNone(op.dependency_wait_started)

        op.current_defer_count = 0
        with mock.patch('shakenfist.operations.baseoperation.time.time',
                        return_value=1000.0):
            dependency_wait_exhausted(op, _dependency())
        self.assertEqual(1000.0, op.dependency_wait_started)

        # And it is the *first* defer's time, not the latest one's.
        op.current_defer_count = 1
        with mock.patch('shakenfist.operations.baseoperation.time.time',
                        return_value=1015.0):
            dependency_wait_exhausted(op, _dependency())
        self.assertEqual(1000.0, op.dependency_wait_started)

    def test_a_dependency_which_cannot_show_progress_gives_up_as_before(self):
        """The behaviour every operation had before this existed, which
        is issue 3992's bound and must stay exactly where it was."""
        op = _make_net_op()
        dep = _dependency(token=None)

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET - 1
        self.assertFalse(dependency_wait_exhausted(op, dep))

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertTrue(dependency_wait_exhausted(op, dep))

    def test_progress_resets_the_silence_budget(self):
        """The fix. A dependency past the old budget but still moving
        keeps its dependants waiting."""
        op = _make_net_op()

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET - 1
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='10%')))

        # One more defer, and the transfer has reached 20%. Under the old
        # rule this is exactly where the wait was abandoned.
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='20%')))
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         op.dependency_progress_seen_at)

    def test_nothing_is_asked_of_a_dependency_below_the_budget(self):
        """The whole of a normal wait costs what the bare comparison it
        replaced cost. progress_token() is two database reads for the
        operations which can answer it, and asking every defer would put
        a new read on the tier every fifteen seconds for every operation
        waiting on anything."""
        op = _make_net_op()
        dep = _dependency(token='10%')

        for n in range(DEPENDENCY_DEFER_BUDGET):
            op.current_defer_count = n
            self.assertFalse(dependency_wait_exhausted(op, dep))

        dep.progress_token.assert_not_called()

    def test_a_dependency_which_stops_moving_still_gives_up(self):
        """Progress buys one further budget, not an exemption."""
        op = _make_net_op()

        # At the point the old rule abandoned, the transfer is at 10% and
        # that is news, so the wait continues.
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='10%')))
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         op.dependency_progress_seen_at)

        # A whole budget later it is still at 10%: wedged, not slow.
        op.current_defer_count = 2 * DEPENDENCY_DEFER_BUDGET - 1
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='10%')))

        op.current_defer_count = 2 * DEPENDENCY_DEFER_BUDGET
        self.assertTrue(
            dependency_wait_exhausted(op, _dependency(token='10%')))

    def test_an_unchanged_token_does_not_move_the_baseline(self):
        op = _make_net_op()

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        dependency_wait_exhausted(op, _dependency(token='10%'))
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         op.dependency_progress_seen_at)

        # Asked again at the next boundary with the same token, the
        # baseline must stay where it was or the wait never ends.
        op.current_defer_count = 2 * DEPENDENCY_DEFER_BUDGET
        dependency_wait_exhausted(op, _dependency(token='10%'))
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         op.dependency_progress_seen_at)

    def test_the_ceiling_bounds_a_dependency_which_progresses_forever(self):
        """Otherwise the fix reintroduces issue 3992 by another road."""
        op = _make_net_op()

        n = DEPENDENCY_DEFER_BUDGET
        while n < DEPENDENCY_WAIT_CEILING:
            op.current_defer_count = n
            self.assertFalse(
                dependency_wait_exhausted(op, _dependency(token=f'{n}%')))
            n += DEPENDENCY_DEFER_BUDGET

        op.current_defer_count = DEPENDENCY_WAIT_CEILING
        self.assertTrue(dependency_wait_exhausted(
            op, _dependency(token=f'{DEPENDENCY_WAIT_CEILING}%')))

    def test_progress_just_below_the_ceiling_buys_nothing_past_it(self):
        """The ceiling is checked before the silence budget, so progress
        seen one defer short of it does not buy a further budget beyond
        it."""
        op = _make_net_op()

        op.current_defer_count = DEPENDENCY_WAIT_CEILING - 1
        self.assertFalse(dependency_wait_exhausted(
            op, _dependency(token='99%')))
        self.assertEqual(DEPENDENCY_WAIT_CEILING - 1,
                         op.dependency_progress_seen_at)

        op.current_defer_count = DEPENDENCY_WAIT_CEILING
        self.assertTrue(dependency_wait_exhausted(
            op, _dependency(token='100%')))

    def test_a_failed_progress_read_is_not_read_as_no_progress(self):
        """A read which did not happen raises, and the dispatchers hand
        DatabaseUnavailable to the stuck-row reaper, so a database blip
        retries the wait. Answering False or True here instead would
        either keep a dead dependency waiting or end a live one's wait.
        The progress record is left as it was, for the retry."""
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        dep = _dependency()
        dep.progress_token.side_effect = exceptions.DatabaseCallFailed(
            'servicer raised')

        self.assertRaises(exceptions.DatabaseUnavailable,
                          dependency_wait_exhausted, op, dep)
        self.assertIsNone(op.dependency_progress_token)
        self.assertEqual(0, op.dependency_progress_seen_at)

    def test_the_token_is_scoped_to_the_dependency_it_came_from(self):
        """An operation may wait on several dependencies, and the
        depends_on walk stops at the first unmet one. One dependency completing and
        handing the wait to the next is progress, and two dependencies
        which happen to report the same token are not one dependency
        standing still."""
        op = _make_net_op()

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(DEP_UUID, '50%')))
        first = op.dependency_progress_token

        # The first dependency finished and the wait moved to the second,
        # which happens to be at the same percentage. That is progress.
        op.current_defer_count = 2 * DEPENDENCY_DEFER_BUDGET
        self.assertFalse(dependency_wait_exhausted(
            op, _dependency(OTHER_DEP_UUID, '50%')))
        self.assertNotEqual(first, op.dependency_progress_token)
        self.assertEqual(2 * DEPENDENCY_DEFER_BUDGET,
                         op.dependency_progress_seen_at)


class ProgressRecordSurvivesADeferTestCase(base.ShakenFistTestCase):
    """The record lives in the work item, for the reason
    current_defer_count does: a dispatcher restart must not hand a
    progressing dependency a fresh silence budget, nor a wedged one."""

    def setUp(self):
        super().setUp()
        self.state_patcher = mock.patch.object(
            BaseClusterOperation, '_state_update')
        self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

        self.enqueue_patcher = mock.patch('shakenfist.mariadb.enqueue_work_item')
        self.mock_enqueue = self.enqueue_patcher.start()
        self.addCleanup(self.enqueue_patcher.stop)

    def _defer_and_read_work_item(self, op):
        op.queue_name = 'a-queue'
        op.defer(delay=1.0)
        return self.mock_enqueue.call_args.args[1]

    def test_the_record_is_carried_into_the_next_work_item(self):
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        dependency_wait_exhausted(op, _dependency(token='30%'))

        work_item = self._defer_and_read_work_item(op)

        self.assertEqual(f'{DEP_UUID}:30%',
                         work_item['dep_progress_token'])
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         work_item['dep_progress_seen_at'])

    def test_a_defer_which_never_waited_carries_no_wait_fields(self):
        """An operation deferring for its own reasons -- a transient
        failure, a backoff -- has no dependency wait, and its work item
        is what it always was."""
        work_item = self._defer_and_read_work_item(_make_net_op())

        self.assertEqual(
            {'operation_type', 'operation_uuid', 'defer_count'},
            set(work_item))

    def test_a_restored_record_is_the_record_which_was_deferred(self):
        """The dispatchers' read is the other half of this, and a key
        the two halves disagree on would hand every restarted wait a
        fresh silence budget with nothing else failing."""
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        with mock.patch('shakenfist.operations.baseoperation.time.time',
                        return_value=1000.0):
            dependency_wait_exhausted(op, _dependency(token='30%'))

        restored = _make_net_op()
        restore_dependency_wait(
            restored, self._defer_and_read_work_item(op))

        self.assertEqual(f'{DEP_UUID}:30%',
                         restored.dependency_progress_token)
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         restored.dependency_progress_seen_at)
        self.assertEqual(1000.0, restored.dependency_wait_started)

    def test_a_work_item_with_no_record_restores_a_fresh_wait(self):
        op = _make_net_op()
        restore_dependency_wait(op, {'defer_count': 3})

        self.assertIsNone(op.dependency_progress_token)
        self.assertEqual(0, op.dependency_progress_seen_at)
        self.assertIsNone(op.dependency_wait_started)
        self.assertEqual({}, dependency_wait_record(op))

    def test_a_dependency_with_no_progress_carries_no_progress(self):
        """The wait's clock is carried -- the question which asks about
        progress is what starts it -- but an operation whose dependency
        cannot show any carries no progress record to go with it."""
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        dependency_wait_exhausted(op, _dependency(token=None))

        work_item = self._defer_and_read_work_item(op)

        self.assertNotIn('dep_progress_token', work_item)
        self.assertNotIn('dep_progress_seen_at', work_item)


class ArtifactFetchProgressTokenTestCase(base.ShakenFistTestCase):
    """What a fetch can show for progress, and when it can show nothing.

    Issue 4748: a 443 MB blob crossing sfcbr at 0.46 MB/s took 961
    seconds against its dependant's 355.5 second budget, so the
    dependants of a fetch have to be able to tell a slow transfer from
    a dead one. The transfers daemon already writes the answer into
    ``blob_transfers.percentage``.
    """

    ARTIFACT_UUID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
    BLOB_UUID = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'

    def _op(self, url, artifact_uuid=None):
        return ArtifactFetchOp({
            'uuid': OP_UUID,
            'namespace': 'system',
            'url': url,
            'artifact_uuid': artifact_uuid,
            'instance_uuid': None,
            'priority': 'user_facing',
            'request_id': None,
            'tasks': ['image_fetch'],
            'depends_on': None,
            'runs_after': None,
            'version': 1,
        })

    def _transfer(self, node, percentage):
        t = mock.MagicMock()
        t.requesting_node = node
        t.percentage = percentage
        return t

    def _artifact(self, most_recent_index=None, fetch_progress=0):
        a = mock.MagicMock()
        a.most_recent_index = most_recent_index or {'index': 0}
        a.fetch_progress = fetch_progress
        return a

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob')
    def test_a_blob_url_names_the_blob_without_reading_an_artifact(
            self, mock_transfers):
        """A disk which named a blob outright carries it in the URL, so
        the artifact read is skipped entirely."""
        mock_transfers.return_value = [self._transfer('10.0.0.5', 40.0)]

        op = self._op(f'sf://blob/{self.BLOB_UUID}')
        self.assertEqual('10.0.0.5:40.0', op.progress_token())
        mock_transfers.assert_called_once_with(self.BLOB_UUID)

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob')
    def test_a_url_resolves_through_the_artifacts_latest_version(
            self, mock_transfers, mock_from_db):
        """The intra-cluster replication case issue 4748 measured: the
        blob exists on another node and is the artifact's most recent
        version."""
        mock_from_db.return_value = self._artifact(
            most_recent_index={'index': 3, 'blob_uuid': self.BLOB_UUID})
        mock_transfers.return_value = [self._transfer('10.0.0.5', 20.0)]

        op = self._op('debian:13', artifact_uuid=self.ARTIFACT_UUID)
        self.assertEqual('10.0.0.5:20.0', op.progress_token())
        mock_transfers.assert_called_once_with(self.BLOB_UUID)

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob')
    def test_the_token_changes_as_the_transfer_advances(self, mock_transfers):
        """The one property dependency_wait_exhausted() relies on."""
        op = self._op(f'sf://blob/{self.BLOB_UUID}')

        mock_transfers.return_value = [self._transfer('10.0.0.5', 20.0)]
        at_twenty = op.progress_token()
        mock_transfers.return_value = [self._transfer('10.0.0.5', 30.0)]
        at_thirty = op.progress_token()

        self.assertNotEqual(at_twenty, at_thirty)

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob')
    def test_several_transfers_of_one_blob_read_in_a_stable_order(
            self, mock_transfers):
        """Otherwise the order the rows came back in reads as progress
        on its own, and a wedged transfer keeps its dependants waiting
        by being listed differently."""
        mock_transfers.return_value = [self._transfer('10.0.0.9', 10.0),
                                       self._transfer('10.0.0.5', 70.0)]
        first = self._op(f'sf://blob/{self.BLOB_UUID}').progress_token()

        mock_transfers.return_value = [self._transfer('10.0.0.5', 70.0),
                                       self._transfer('10.0.0.9', 10.0)]
        second = self._op(f'sf://blob/{self.BLOB_UUID}').progress_token()

        self.assertEqual(first, second)
        self.assertEqual('10.0.0.5:70.0;10.0.0.9:10.0', first)

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob')
    def test_no_transfer_shows_no_progress(self, mock_transfers):
        """A fetch from outside the cluster writes no blob_transfers
        row, so there is nothing to show and the dependant's budget
        behaves as it did before any of this existed."""
        mock_transfers.return_value = []
        self.assertIsNone(
            self._op(f'sf://blob/{self.BLOB_UUID}').progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_an_artifact_with_nothing_in_flight_shows_no_progress(
            self, mock_from_db):
        """No version in the cluster, so no transfer, and no fetch has
        reported a byte either."""
        mock_from_db.return_value = self._artifact(
            most_recent_index={'index': 0}, fetch_progress=0)

        self.assertIsNone(
            self._op('debian:13',
                     artifact_uuid=self.ARTIFACT_UUID).progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob',
                side_effect=exceptions.DatabaseUnavailable('tier is down'))
    def test_a_failed_transfer_read_raises(self, _mock_transfers):
        """Not None: None would end the wait on a database blip."""
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            self._op(f'sf://blob/{self.BLOB_UUID}').progress_token)

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db',
                side_effect=exceptions.DatabaseUnavailable('tier is down'))
    def test_a_failed_artifact_read_raises(self, _mock_from_db):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            self._op('debian:13',
                     artifact_uuid=self.ARTIFACT_UUID).progress_token)

    def test_a_url_with_no_artifact_shows_no_progress(self):
        self.assertIsNone(self._op('debian:13').progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db',
                return_value=None)
    def test_a_missing_artifact_shows_no_progress(self, _mock_from_db):
        self.assertIsNone(
            self._op('debian:13',
                     artifact_uuid=self.ARTIFACT_UUID).progress_token())


class ExternalFetchProgressTokenTestCase(base.ShakenFistTestCase):
    """What a fetch from outside the cluster can show for progress.

    Issue 5272. An HTTP GET from a mirror writes no ``blob_transfers``
    row, so until the byte count below was recorded on the artifact
    every external fetch answered None -- which spends the dependant's
    whole silence budget whatever the mirror is doing. A throughput
    collapse made six ordinary fetches take 20 to 115 minutes instead
    of 3 to 4, and all six instances waiting on them were abandoned at
    around 362 seconds with the fetch still ``executing``. Every one of
    those fetches went on to complete normally.
    """

    ARTIFACT_UUID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
    BLOB_UUID = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'

    def _op(self, url='debian:13', artifact_uuid=None):
        return ArtifactFetchOp({
            'uuid': OP_UUID,
            'namespace': 'system',
            'url': url,
            'artifact_uuid': artifact_uuid or self.ARTIFACT_UUID,
            'instance_uuid': None,
            'priority': 'user_facing',
            'request_id': None,
            'tasks': ['image_fetch'],
            'depends_on': None,
            'runs_after': None,
            'version': 1,
        })

    def _artifact(self, fetch_progress, most_recent_index=None):
        a = mock.MagicMock()
        a.most_recent_index = most_recent_index or {'index': 0}
        a.fetch_progress = fetch_progress
        return a

    def _transfer(self, node, percentage):
        t = mock.MagicMock()
        t.requesting_node = node
        t.percentage = percentage
        return t

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_bytes_received_from_the_mirror_are_progress(self, mock_from_db):
        mock_from_db.return_value = self._artifact(282 * 1024)
        self.assertEqual('fetched:288768', self._op().progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_the_token_changes_as_the_download_advances(self, mock_from_db):
        """The one property dependency_wait_exhausted() relies on."""
        mock_from_db.return_value = self._artifact(1000)
        early = self._op().progress_token()
        mock_from_db.return_value = self._artifact(2000)

        self.assertNotEqual(early, self._op().progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_a_fetch_which_has_reported_nothing_shows_no_progress(
            self, mock_from_db):
        """Zero is "nothing recorded", not "no bytes yet", and must read
        as silence rather than as a token which never changes."""
        mock_from_db.return_value = self._artifact(0)
        self.assertIsNone(self._op().progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob', return_value=[])
    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_a_refetch_of_a_held_version_reads_the_mirror_fetch(
            self, mock_from_db, _mock_transfers):
        """The artifact already has a version, so there is a blob to ask
        about -- but the fetch in flight is an HTTP GET to the mirror
        for a newer one, and that blob has no transfer row."""
        mock_from_db.return_value = self._artifact(
            4096, most_recent_index={'index': 2,
                                     'blob_uuid': self.BLOB_UUID})

        self.assertEqual('fetched:4096', self._op().progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                '.get_blob_transfers_for_blob')
    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_a_live_transfer_is_preferred_to_a_stale_byte_count(
            self, mock_from_db, mock_transfers):
        """The byte count is not cleared when a fetch ends, so an
        artifact being replicated within the cluster may carry one from
        the fetch which first brought it in. The transfer is the thing
        actually moving."""
        mock_from_db.return_value = self._artifact(
            4096, most_recent_index={'index': 2,
                                     'blob_uuid': self.BLOB_UUID})
        mock_transfers.return_value = [self._transfer('10.0.0.5', 20.0)]

        self.assertEqual('10.0.0.5:20.0', self._op().progress_token())

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_a_blob_url_never_asks_about_a_mirror_fetch(self, mock_from_db):
        """A fetch which names a blob outright is a replication from
        within the cluster, so it has no mirror fetch to read and does
        not pay for the artifact read to find that out."""
        with mock.patch('shakenfist.operations.artifact_fetch_op.mariadb'
                        '.get_blob_transfers_for_blob', return_value=[]):
            self.assertIsNone(
                self._op(url=f'sf://blob/{self.BLOB_UUID}').progress_token())
        mock_from_db.assert_not_called()

    @mock.patch('shakenfist.operations.artifact_fetch_op.Artifact.from_db')
    def test_a_slow_mirror_fetch_is_not_abandoned(self, mock_from_db):
        """The episode, end to end: a dependant past its silence budget
        waiting on a fetch which is slow rather than wedged. Before
        this, every one of these abandoned the instance at the budget.
        """
        dependant = _make_net_op()
        fetch = self._op()

        mock_from_db.return_value = self._artifact(282 * 1024)
        dependant.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertFalse(dependency_wait_exhausted(dependant, fetch))

        # A whole budget later the mirror has delivered more bytes, so
        # the wait continues rather than being given up on.
        mock_from_db.return_value = self._artifact(1024 * 1024)
        dependant.current_defer_count = 2 * DEPENDENCY_DEFER_BUDGET
        self.assertFalse(dependency_wait_exhausted(dependant, fetch))

        # And a fetch which has stopped delivering bytes is still given
        # up on: this buys a working fetch time, not an exemption.
        dependant.current_defer_count = 3 * DEPENDENCY_DEFER_BUDGET
        self.assertTrue(dependency_wait_exhausted(dependant, fetch))


class AbandonMessageTestCase(base.ShakenFistTestCase):
    """What the abandon says, which is all a client is given.

    Issue 4748's five scheduled image rebuilds each reported "gave up
    waiting for dependency artifact_fetch_op X, which was still
    executing" and nothing else, so no triage of them could tell how
    long the wait had been or whether the fetch had moved during it.
    Both are known at the point the message is written.
    """

    def setUp(self):
        super().setUp()
        for target, attr in (('_state_update', None), ('add_event', None)):
            patcher = mock.patch.object(BaseClusterOperation, target)
            setattr(self, f'mock_{target}', patcher.start())
            self.addCleanup(patcher.stop)

        self.event_multi_patcher = mock.patch(
            'shakenfist.operations.baseoperation.eventlog.add_event_multi')
        self.mock_event_multi = self.event_multi_patcher.start()
        self.addCleanup(self.event_multi_patcher.stop)

        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

    def _abandon(self, op, dep):
        with mock.patch('shakenfist.operations.baseoperation.time.time',
                        return_value=1355.5):
            with mock.patch.object(NetOp, '_dependency_failed') as failed:
                op.abandon_dependency_wait(dep)
        return failed.call_args.args[0], self.mock_event_multi.call_args

    def test_the_wait_is_reported_in_seconds_it_actually_spent(self):
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        op.dependency_wait_started = 1000.0

        reason, event = self._abandon(op, _dependency())

        self.assertIn('after 355.5s', reason)
        self.assertEqual(355.5, event.kwargs['extra']['waited_seconds'])

    def test_a_dependency_which_never_moved_is_named_as_such(self):
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        op.dependency_wait_started = 1000.0

        reason, event = self._abandon(op, _dependency())

        self.assertIn('having never reported progress', reason)
        self.assertIsNone(event.kwargs['extra']['dep_last_progress'])
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         event.kwargs['extra']['silent_defers'])

    def test_a_dependency_which_moved_and_then_stopped_says_when(self):
        """The case the fix creates, and the one a reader most needs: it
        was moving, and then it was not."""
        op = _make_net_op()
        op.dependency_wait_started = 1000.0
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        dependency_wait_exhausted(op, _dependency(token='40%'))
        op.current_defer_count = 2 * DEPENDENCY_DEFER_BUDGET

        reason, event = self._abandon(op, _dependency(token='40%'))

        self.assertIn(
            f'having last reported progress {DEPENDENCY_DEFER_BUDGET} '
            'defers ago', reason)
        self.assertEqual(f'{DEP_UUID}:40%',
                         event.kwargs['extra']['dep_last_progress'])
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         event.kwargs['extra']['dep_progress_seen_at'])

    def test_the_silence_budget_is_named_as_the_bound(self):
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET

        reason, event = self._abandon(op, _dependency())

        self.assertNotIn('ceiling', reason)
        self.assertEqual('silence', event.kwargs['extra']['bound'])

    def test_the_ceiling_is_named_as_the_bound(self):
        """A dependency stopped by the ceiling one defer after it last
        moved would otherwise read as having given up on something which
        had just reported progress."""
        op = _make_net_op()
        op.dependency_wait_started = 1000.0
        op.dependency_progress_seen_at = DEPENDENCY_WAIT_CEILING - 1
        op.dependency_progress_token = f'{DEP_UUID}:90%'
        op.current_defer_count = DEPENDENCY_WAIT_CEILING
        dep = _dependency()
        dep.state.value = 'executing'
        self.assertTrue(dependency_wait_exhausted(op, dep))

        reason, event = self._abandon(op, dep)

        self.assertIn(
            'which was still executing at the dependency wait ceiling, after '
            '355.5s and having last reported progress 1 defers ago', reason)
        self.assertEqual('ceiling', event.kwargs['extra']['bound'])

    def test_a_wait_with_no_clock_still_reports_the_rest(self):
        """A work item enqueued before the clock existed carries none,
        so the message must not claim a duration it does not have."""
        op = _make_net_op()
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET

        reason, event = self._abandon(op, _dependency())

        self.assertNotIn('after', reason)
        self.assertIn('having never reported progress', reason)
        self.assertIsNone(event.kwargs['extra']['waited_seconds'])
