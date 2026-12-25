# Copyright 2026 Michael Still and contributors
#
# The composed transaction which records one named member of a blob
# container, run against sqlite so that the real statements match real
# rows. What only a real server can show -- that two concurrent commits
# for one container cannot both pass the guard, that the statement order
# which makes that true is the order shipped, and whether this connection
# reports matched or changed rows -- is in
# test_mariadb_blob_entries_commit_live.

import collections
import inspect
from unittest import mock
from uuid import uuid4

import grpc
import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from shakenfist import mariadb
from shakenfist.daemons.database import main as daemons_database_main
from shakenfist import exceptions
from shakenfist.protos import database_pb2
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base
from shakenfist.tests import dbfixture


CONTAINER_SIZE = 4096
MEMBER_LENGTH = 1024


def _operational_error(errno):
    """A SQLAlchemy OperationalError carrying a MariaDB errno."""
    return OperationalError('stmt', {}, Exception(errno, 'boom'))


class BlobEntryCommitTestBase(dbfixture.MariaDBTableFixture,
                              base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = self.build_engine([
            mariadb._get_blob_entries_table,
            mariadb._get_object_states_table,
            mariadb._get_blob_attributes_table])
        self.addCleanup(self.engine.dispose)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        mariadb.config.MARIADB_GATEWAY_HOSTS = None

        self.container = uuid4()
        self.member = uuid4()
        self._set_state(self.container, 'created')
        self._set_state(self.member, 'initial')
        self._set_size(self.container, CONTAINER_SIZE)

    def _set_state(self, blob_uuid, state_value):
        states = mariadb._get_object_states_table()
        with self.engine.begin() as conn:
            conn.execute(sa.delete(states).where(sa.and_(
                states.c.object_type == ObjectType.BLOB,
                states.c.object_uuid == str(blob_uuid))))
            if state_value is not None:
                conn.execute(states.insert().values(
                    object_uuid=str(blob_uuid), object_type=ObjectType.BLOB,
                    state_value=state_value, update_time=1000.0))

    def _state_of(self, blob_uuid):
        states = mariadb._get_object_states_table()
        with self.engine.connect() as conn:
            return conn.execute(sa.select(states.c.state_value).where(sa.and_(
                states.c.object_type == ObjectType.BLOB,
                states.c.object_uuid == str(blob_uuid)))).scalar_one_or_none()

    def _set_size(self, blob_uuid, size):
        attributes = mariadb._get_blob_attributes_table()
        with self.engine.begin() as conn:
            conn.execute(attributes.insert().values(
                uuid=blob_uuid, size=size, expires_at=0.0))

    def _rows(self):
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(mariadb._get_blob_entries_table())).fetchall()

    def _commit(self, name, member=None, offset=0, length=MEMBER_LENGTH,
                namespace='ns', container=None, bytes_multiple=2,
                max_entries=500):
        return mariadb._direct_complete_blob_extraction(
            str(container or self.container), namespace, name,
            str(member or self.member), offset, length, bytes_multiple,
            max_entries)


class BlobEntryCommitTestCase(BlobEntryCommitTestBase):
    def test_a_fresh_member_commits_and_becomes_created(self):
        result = self._commit('disk1.vmdk')

        self.assertTrue(result['success'])
        self.assertTrue(result['committed'])
        self.assertFalse(result['reused'])
        self.assertEqual('', result['failing_stage'])
        self.assertEqual(str(self.member), result['member_blob_uuid'])
        self.assertEqual('created', self._state_of(self.member))

        rows = self._rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(self.container, rows[0].container_blob_uuid)
        self.assertEqual('ns', rows[0].namespace)
        self.assertEqual('disk1.vmdk', rows[0].name)
        self.assertEqual(self.member, rows[0].member_blob_uuid)
        self.assertEqual(0, rows[0].offset)
        self.assertEqual(MEMBER_LENGTH, rows[0].length)

    def test_a_member_which_is_already_created_commits(self):
        # The reuse regression. A member adopted under a second name is
        # already 'created', so a guard which accepted only 'initial'
        # would refuse every reuse there is and the reuse path would
        # ship as dead code.
        self._set_state(self.member, 'created')

        result = self._commit('second-name')

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertEqual('', result['failing_stage'])
        self.assertEqual(1, len(self._rows()))

    def test_a_commit_against_a_created_member_bumps_its_state_row(self):
        # The widened guard still writes update_time, so the statement is
        # a real change whatever a connection reports for a row it
        # matched without changing.
        self._set_state(self.member, 'created')

        self.assertTrue(self._commit('named')['committed'])

        states = mariadb._get_object_states_table()
        with self.engine.connect() as conn:
            update_time = conn.execute(
                sa.select(states.c.update_time).where(sa.and_(
                    states.c.object_type == ObjectType.BLOB,
                    states.c.object_uuid == str(self.member)))).scalar_one()
        self.assertGreater(update_time, 1000.0)

    def test_a_reaped_member_refuses_and_writes_nothing(self):
        for state in ['deleted', 'error', None]:
            self._set_state(self.member, state)

            result = self._commit(f'name-{state}')

            self.assertTrue(result['success'])
            self.assertFalse(result['committed'])
            self.assertEqual('member', result['failing_stage'])
            self.assertEqual([], self._rows())

    def test_a_deleted_container_refuses_and_writes_nothing(self):
        self._set_state(self.container, 'deleted')

        result = self._commit('disk1.vmdk')

        self.assertEqual('container', result['failing_stage'])
        self.assertEqual([], self._rows())
        # The member's transition rolled back with the rest, so a
        # container which went away mid-copy does not leave a member
        # claiming to be complete.
        self.assertEqual('initial', self._state_of(self.member))

    def test_a_hard_deleted_container_refuses(self):
        self._set_state(self.container, None)

        self.assertEqual('container', self._commit('x')['failing_stage'])
        self.assertEqual([], self._rows())

    def test_a_container_with_no_recorded_size_refuses(self):
        # No attributes row is no size, and the byte budget has nothing
        # to be a multiple of. Refused at the container stage, which is
        # where "this is not a blob anything can be extracted out of"
        # belongs.
        other = uuid4()
        self._set_state(other, 'created')

        result = self._commit('x', container=other)

        self.assertEqual('container', result['failing_stage'])
        self.assertEqual([], self._rows())

    def test_an_empty_name_is_refused_before_anything_is_written(self):
        # The entries cursor reads an empty after_name as "start from the
        # beginning", so an entry named '' could never be paged past.
        result = self._commit('')

        self.assertTrue(result['success'])
        self.assertFalse(result['committed'])
        self.assertEqual('name', result['failing_stage'])
        self.assertEqual([], self._rows())
        self.assertEqual('initial', self._state_of(self.member))

    def test_malformed_requests_are_refused_before_anything_is_written(self):
        cases = {
            'self': dict(member=self.container),
            'long name': dict(name='x' * 513),
            'zero length': dict(length=0),
            'negative offset': dict(offset=-1),
            'malformed container': dict(container='not-a-uuid'),
            'long namespace': dict(namespace='n' * 64),
        }
        for label, kwargs in cases.items():
            kwargs.setdefault('name', 'disk1.vmdk')
            result = self._commit(**kwargs)
            self.assertFalse(result['committed'], label)
            self.assertEqual('name', result['failing_stage'], label)
            self.assertEqual([], self._rows(), label)

    def test_a_blob_as_its_own_member_is_caught_in_any_spelling(self):
        result = mariadb._direct_complete_blob_extraction(
            str(self.container), 'ns', 'disk1.vmdk', self.container.hex,
            0, MEMBER_LENGTH, 2, 500)

        self.assertFalse(result['committed'])
        self.assertEqual('name', result['failing_stage'])
        self.assertEqual([], self._rows())

    def test_a_range_past_the_end_of_the_container_is_refused(self):
        size = CONTAINER_SIZE
        result = self._commit('disk1.vmdk', offset=size - 1, length=2,
                              bytes_multiple=0)

        self.assertTrue(result['success'])
        self.assertFalse(result['committed'])
        self.assertEqual('range', result['failing_stage'])
        self.assertEqual([], self._rows())

        edge = self._commit('disk1.vmdk', offset=size - 1, length=1,
                            bytes_multiple=0)
        self.assertTrue(edge['committed'])


class BlobEntryCommitCapsTestCase(BlobEntryCommitTestBase):
    def test_a_member_under_five_names_costs_bytes_once_and_five_rows(self):
        # Reuse is what the byte budget exists to make free and what the
        # entry cap exists to bound, so the two halves are asserted
        # together: a budget which charged per name would refuse the
        # second name here, and a cap which counted members rather than
        # rows would never refuse anything.
        #
        # The budget is deliberately tight: one member's length is the
        # whole of it. A guard which charged the new name's bytes on top
        # of a sum it is already counted in would refuse at the second
        # name even though the stored bytes have not moved.
        self._set_size(uuid4(), 0)  # an unrelated row, to catch a loose key
        multiple = 1
        self.assertEqual(MEMBER_LENGTH * 4,
                         CONTAINER_SIZE * multiple - MEMBER_LENGTH * 0)

        for index in range(5):
            result = self._commit(
                f'name-{index}', length=CONTAINER_SIZE,
                bytes_multiple=multiple, max_entries=5)
            self.assertTrue(result['committed'],
                            f'name-{index}: {result["failing_stage"]}')
            # The sum never moves past one member's length, however many
            # names point at it.
            self.assertEqual(0 if index == 0 else CONTAINER_SIZE,
                             result['bytes_used'])
            self.assertEqual(index, result['entries_used'])

        self.assertEqual(5, len(self._rows()))

        # The sixth name is refused by the entry cap and not by the
        # budget, which is the other half: five names cost five rows.
        sixth = self._commit('name-5', length=CONTAINER_SIZE,
                             bytes_multiple=multiple, max_entries=5)
        self.assertEqual('entries', sixth['failing_stage'])
        self.assertEqual(5, sixth['entries_used'])
        self.assertEqual(5, sixth['entries_limit'])
        self.assertEqual(5, len(self._rows()))

    def test_an_empty_container_passes_its_own_guard(self):
        # SUM over no rows is NULL, so the first entry in a container
        # depends on the COALESCE. Without it the guard cannot be
        # evaluated at all and the first commit of every container
        # fails.
        result = self._commit('first', bytes_multiple=2, max_entries=500)

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertEqual(0, result['bytes_used'])
        self.assertEqual(CONTAINER_SIZE * 2, result['bytes_limit'])

    def test_a_commit_past_the_byte_budget_is_refused_whole(self):
        self.assertTrue(self._commit(
            'one', length=CONTAINER_SIZE, bytes_multiple=1)['committed'])

        second = uuid4()
        self._set_state(second, 'initial')
        result = self._commit('two', member=second, length=1,
                              bytes_multiple=1)

        self.assertTrue(result['success'])
        self.assertFalse(result['committed'])
        self.assertEqual('bytes', result['failing_stage'])
        self.assertEqual(CONTAINER_SIZE, result['bytes_used'])
        self.assertEqual(CONTAINER_SIZE, result['bytes_limit'])
        # Refused whole: no entry row, and the member it would have
        # completed is still waiting.
        self.assertEqual(1, len(self._rows()))
        self.assertEqual('initial', self._state_of(second))

    def test_a_commit_past_the_entry_cap_is_refused_whole(self):
        self.assertTrue(self._commit('one', max_entries=1)['committed'])

        second = uuid4()
        self._set_state(second, 'initial')
        result = self._commit('two', member=second, offset=MEMBER_LENGTH,
                              max_entries=1)

        self.assertEqual('entries', result['failing_stage'])
        self.assertEqual(1, result['entries_used'])
        self.assertEqual(1, result['entries_limit'])
        self.assertEqual(1, len(self._rows()))
        self.assertEqual('initial', self._state_of(second))

    def test_the_two_caps_refuse_under_names_a_caller_can_tell_apart(self):
        # The stage is published to the caller as the reason a request
        # was refused, so the two must not collapse into one "over
        # quota": raising a byte budget does nothing for a namespace
        # which has run out of rows, and the reverse.
        # Each refusal needs a member of its own: a second name over the
        # member already charged to this pair adds no bytes at all, so it
        # could not reach the byte budget to be refused by it.
        second, third = uuid4(), uuid4()
        self._set_state(second, 'initial')
        self._set_state(third, 'initial')

        self.assertTrue(self._commit(
            'one', max_entries=2, bytes_multiple=1)['committed'])
        over_entries = self._commit(
            'two', member=second, offset=MEMBER_LENGTH, max_entries=1)
        over_bytes = self._commit(
            'three', member=third, length=CONTAINER_SIZE, max_entries=500,
            bytes_multiple=1)

        self.assertEqual('entries', over_entries['failing_stage'])
        self.assertEqual('bytes', over_bytes['failing_stage'])

    def test_a_zero_multiple_disables_the_byte_budget(self):
        # Overlapping ranges are what let distinct members sum past the
        # container's size.
        for index in range(4):
            member = uuid4()
            self._set_state(member, 'initial')
            result = self._commit(
                f'n{index}', member=member, length=CONTAINER_SIZE - index,
                bytes_multiple=0)

            self.assertTrue(result['committed'], result['failing_stage'])
            self.assertEqual(0, result['bytes_limit'])

    def test_a_zero_cap_disables_the_entry_cap(self):
        for index in range(3):
            self.assertTrue(self._commit(
                f'n{index}', offset=index * MEMBER_LENGTH,
                max_entries=0)['committed'])

        self.assertEqual(3, len(self._rows()))
        self.assertEqual(0, self._commit(
            'n3', offset=MEMBER_LENGTH * 3, max_entries=0)['entries_limit'])

    def test_a_container_of_no_size_admits_nothing_while_enforced(self):
        # No range fits inside a container of size 0.
        sizeless = uuid4()
        self._set_state(sizeless, 'created')
        self._set_size(sizeless, 0)

        result = self._commit('x', container=sizeless, bytes_multiple=2)

        self.assertEqual('range', result['failing_stage'])

    def test_a_container_of_no_size_refuses_with_the_budget_disabled(self):
        sizeless = uuid4()
        self._set_state(sizeless, 'created')
        self._set_size(sizeless, 0)

        result = self._commit('x', container=sizeless, bytes_multiple=0)

        self.assertFalse(result['committed'])
        self.assertEqual('range', result['failing_stage'])

    def test_one_member_named_at_two_lengths_is_charged_for_both(self):
        # The sum keys on (member, length), so the already-charged test
        # must too: a second length is a second charge, not a free one.
        self.assertTrue(self._commit(
            'a', length=MEMBER_LENGTH, bytes_multiple=1)['committed'])

        # 1024 used of 4096; a different length of the same member adds.
        second = self._commit('b', length=CONTAINER_SIZE - MEMBER_LENGTH + 1,
                              offset=0, bytes_multiple=1)

        self.assertFalse(second['committed'])
        self.assertEqual('bytes', second['failing_stage'])

    def test_the_budget_counts_one_namespace_at_a_time(self):
        # The caps are per (container, namespace), so one namespace
        # filling its budget does not refuse another's first entry.
        self.assertTrue(self._commit(
            'one', length=CONTAINER_SIZE, bytes_multiple=1)['committed'])

        other = self._commit('one', namespace='other', length=1,
                             bytes_multiple=1)

        self.assertTrue(other['committed'], other['failing_stage'])
        self.assertEqual(0, other['bytes_used'])
        self.assertEqual(0, other['entries_used'])


class BlobEntryCommitReuseTestCase(BlobEntryCommitTestBase):
    def test_an_existing_member_for_the_range_is_adopted(self):
        self.assertTrue(self._commit('first')['committed'])

        surplus = uuid4()
        self._set_state(surplus, 'initial')
        result = self._commit('second', member=surplus, namespace='other')

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertTrue(result['reused'])
        self.assertEqual(str(self.member), result['member_blob_uuid'])

        rows = [r for r in self._rows() if r.namespace == 'other']
        self.assertEqual(1, len(rows))
        self.assertEqual(self.member, rows[0].member_blob_uuid)

    def test_a_member_whose_own_extraction_failed_is_not_adopted(self):
        # A matched entry whose member is not usable falls through to the
        # copy the caller made, which is the only one with bytes in it.
        self.assertTrue(self._commit('first')['committed'])
        self._set_state(self.member, 'error')

        replacement = uuid4()
        self._set_state(replacement, 'initial')
        result = self._commit('second', member=replacement,
                              namespace='other')

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertFalse(result['reused'])
        self.assertEqual(str(replacement), result['member_blob_uuid'])

    def test_a_reuse_in_a_new_namespace_is_charged_to_that_namespace(self):
        # Reuse makes a member free to the namespace already holding it
        # and not to every namespace: the second namespace stores
        # nothing new, but the bytes are in its view and count against
        # the budget it is measured by.
        self.assertTrue(self._commit('first')['committed'])

        result = self._commit('first', namespace='other')

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertEqual(0, result['bytes_used'])
        self.assertEqual(0, result['entries_used'])

    def test_a_repeat_of_the_same_commit_writes_nothing_and_succeeds(self):
        self.assertTrue(self._commit('disk1.vmdk')['committed'])

        repeat = self._commit('disk1.vmdk')

        self.assertTrue(repeat['success'])
        self.assertTrue(repeat['committed'])
        self.assertEqual('', repeat['failing_stage'])
        self.assertEqual(str(self.member), repeat['member_blob_uuid'])
        self.assertEqual(1, len(self._rows()))

    def test_the_same_name_over_a_different_range_is_a_conflict(self):
        self.assertTrue(self._commit('disk1.vmdk')['committed'])

        other = uuid4()
        self._set_state(other, 'initial')
        result = self._commit('disk1.vmdk', member=other,
                              offset=MEMBER_LENGTH)

        self.assertTrue(result['success'])
        self.assertFalse(result['committed'])
        self.assertEqual('conflict', result['failing_stage'])
        self.assertEqual(1, len(self._rows()))
        self.assertEqual('initial', self._state_of(other))

    def test_a_repeat_does_not_consume_a_place_under_the_entry_cap(self):
        self.assertTrue(self._commit('one', max_entries=1)['committed'])

        repeat = self._commit('one', max_entries=1)

        self.assertTrue(repeat['committed'], repeat['failing_stage'])
        self.assertEqual(1, len(self._rows()))


class BlobEntryCommitTransactionTestCase(BlobEntryCommitTestBase):
    def _captured(self, call):
        statements = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            statements.append(' '.join(statement.split()))

        try:
            call()
        finally:
            sa.event.remove(
                self.engine, 'before_cursor_execute', _capture)
        return statements

    def test_the_transaction_opens_with_the_guarded_update(self):
        # The invariant the whole file keeps: a plain SELECT ahead of the
        # guarded UPDATE re-introduces ER_CHECKREAD under
        # innodb_snapshot_isolation. The live suite asserts the rest of
        # the order, where FOR UPDATE renders.
        statements = self._captured(lambda: self._commit('disk1.vmdk'))

        self.assertTrue(statements[0].startswith('UPDATE object_states'),
                        statements[0])
        self.assertIn('state_value IN', statements[0])

    def test_the_guard_is_one_statement_over_distinct_members_and_rows(self):
        statements = self._captured(lambda: self._commit('disk1.vmdk'))
        guards = [s for s in statements if 'coalesce(sum(' in s]

        self.assertEqual(1, len(guards), statements)
        guard = guards[0]
        # The byte budget sums over distinct members; the entry cap
        # counts rows. One SUM over entry rows cannot be both.
        self.assertIn(
            'SELECT DISTINCT blob_entries.member_blob_uuid AS '
            'member_blob_uuid, blob_entries.length', guard)
        self.assertEqual(2, guard.count('count(*)'), guard)
        # And the guard runs after the container's row is locked, never
        # before it: the block comment above the function says what a
        # read hoisted above that lock costs.
        self.assertGreater(statements.index(guard), 1)

    def test_a_transient_failure_re_runs_the_whole_transaction(self):
        attempts = []
        real_begin = self.engine.begin

        def _flaky():
            attempts.append(1)
            if len(attempts) == 1:
                raise _operational_error(1213)
            return real_begin()

        with mock.patch.object(self.engine, 'begin', side_effect=_flaky):
            result = self._commit('disk1.vmdk')

        self.assertEqual(2, len(attempts))
        self.assertTrue(result['committed'], result['failing_stage'])

    def test_a_database_failure_is_not_reported_as_a_refusal(self):
        with mock.patch.object(
                self.engine, 'begin', side_effect=_operational_error(1146)):
            result = self._commit('disk1.vmdk')

        self.assertFalse(result['success'])
        self.assertFalse(result['committed'])
        self.assertEqual('', result['failing_stage'])
        self.assertNotEqual('', result['error'])


class BlobEntryCommitServicerTestCase(BlobEntryCommitTestBase):
    def setUp(self):
        super().setUp()
        self.monitor = mock.MagicMock()
        # A MagicMock's __getitem__ answers every key with one child, so
        # a per-counter assertion against it cannot tell two counters
        # apart. A defaultdict gives each name its own.
        self.counters = collections.defaultdict(mock.MagicMock)
        self.monitor.counters = self.counters
        self.servicer = daemons_database_main.DatabaseService(self.monitor)
        self.context = mock.MagicMock()

    def _request(self, name='disk1.vmdk', member=None, offset=0,
                 length=MEMBER_LENGTH, bytes_multiple=2, max_entries=500):
        return database_pb2.CompleteBlobExtractionRequest(
            container_blob_uuid=str(self.container),
            namespace='ns', name=name,
            member_blob_uuid=str(member or self.member),
            offset=offset, length=length, bytes_multiple=bytes_multiple,
            max_entries=max_entries)

    def test_a_commit_passes_through_the_servicer(self):
        reply = self.servicer.CompleteBlobExtraction(
            self._request(), self.context)

        self.assertTrue(reply.success)
        self.assertTrue(reply.committed)
        self.assertEqual(str(self.member), reply.member_blob_uuid)
        self.assertEqual('', reply.failing_stage)
        self.assertEqual(CONTAINER_SIZE * 2, reply.bytes_limit)
        self.assertEqual(500, reply.entries_limit)
        self.assertEqual(1, len(self._rows()))

    def test_a_refusal_carries_its_stage_and_its_measurements(self):
        self.servicer.CompleteBlobExtraction(self._request(), self.context)

        other = uuid4()
        self._set_state(other, 'initial')
        reply = self.servicer.CompleteBlobExtraction(
            self._request(name='two', member=other, offset=MEMBER_LENGTH,
                          max_entries=1), self.context)

        self.assertTrue(reply.success)
        self.assertFalse(reply.committed)
        self.assertEqual('entries', reply.failing_stage)
        self.assertEqual(1, reply.entries_used)
        self.assertEqual(1, reply.entries_limit)

    def test_the_rpc_counters_are_registered(self):
        # The registration most easily missed: the servicer reaches its
        # counter by name, so a name the Monitor never created is a
        # KeyError on the first call of the RPC in production and
        # nowhere in a suite which mocks the monitor.
        registered = inspect.getsource(daemons_database_main.Monitor.__init__)

        self.assertIn("'complete_blob_extraction'", registered)
        self.assertIn("'complete_blob_extraction_refused'", registered)

    def test_a_refusal_is_counted_apart_from_the_call(self):
        # A cap refusing everything and a cap never reached look the same
        # in the call count alone.
        self.servicer.CompleteBlobExtraction(
            self._request(name=''), self.context)

        self.counters['complete_blob_extraction'].inc.assert_called_once()
        self.counters[
            'complete_blob_extraction_refused'].inc.assert_called_once()

        self.servicer.CompleteBlobExtraction(self._request(), self.context)

        self.assertEqual(
            2, self.counters['complete_blob_extraction'].inc.call_count)
        self.counters[
            'complete_blob_extraction_refused'].inc.assert_called_once()

    def test_an_unexpected_failure_answers_without_a_stage(self):
        with mock.patch.object(
                mariadb, '_direct_complete_blob_extraction',
                side_effect=ValueError('boom')):
            reply = self.servicer.CompleteBlobExtraction(
                self._request(), self.context)

        self.assertFalse(reply.success)
        self.assertEqual('', reply.failing_stage)
        self.assertNotEqual('', reply.error)


class BlobEntryCommitPublicTestCase(BlobEntryCommitTestBase):
    def test_the_public_call_passes_this_process_s_caps(self):
        mariadb.config.BLOB_EXTRACT_BYTES_MULTIPLE = 3
        mariadb.config.BLOB_EXTRACT_MAX_ENTRIES = 7

        with mock.patch.object(
                mariadb, '_direct_complete_blob_extraction') as direct:
            mariadb.complete_blob_extraction(
                str(self.container), 'ns', 'disk1.vmdk', str(self.member),
                0, MEMBER_LENGTH)

        direct.assert_called_once_with(
            str(self.container), 'ns', 'disk1.vmdk', str(self.member), 0,
            MEMBER_LENGTH, 3, 7)

    def test_the_public_call_routes_to_the_tier_when_there_is_one(self):
        mariadb.config.MARIADB_GATEWAY_HOSTS = ['db1']
        mariadb.config.MARIADB_HOST = None
        mariadb.config.BLOB_EXTRACT_BYTES_MULTIPLE = 2
        mariadb.config.BLOB_EXTRACT_MAX_ENTRIES = 500

        with mock.patch.object(
                mariadb, '_grpc_complete_blob_extraction') as rpc:
            mariadb.complete_blob_extraction(
                str(self.container), 'ns', 'disk1.vmdk', str(self.member),
                0, MEMBER_LENGTH)

        rpc.assert_called_once()

    def test_an_sf_database_without_the_rpc_names_the_cause(self):
        # There is no Python composition to fall back to, so an old
        # gateway refuses every extraction until it is upgraded and the
        # error has to say that rather than reading as a database blip.
        failure = exceptions.DatabaseCallFailed(
            'nope', grpc.StatusCode.UNIMPLEMENTED)
        with mock.patch.object(mariadb, '_get_database_stub',
                               side_effect=failure):
            result = mariadb._grpc_complete_blob_extraction(
                str(self.container), 'ns', 'disk1.vmdk', str(self.member),
                0, MEMBER_LENGTH, 2, 500)

        self.assertFalse(result['success'])
        self.assertIn('predates CompleteBlobExtraction', result['error'])
        self.assertEqual('', result['failing_stage'])
