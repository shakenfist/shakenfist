# Copyright 2026 Michael Still and contributors
"""Live-MariaDB tests for the blob entry commit transaction.

Four things sqlite cannot show, and the reason this module exists:

* that two concurrent commits for one container cannot both pass the
  capacity guard, which is the whole reason the guard is taken inside
  the guarded write rather than before it;
* the statement order which makes that true, because sqlite renders no
  FOR UPDATE at all and so cannot tell a locking read from a plain one;
* whether this connection reports matched or changed rows, which a
  self-assigning commit against an already-created member depends on;
* that the CHAR(32) hex uuid binds match real rows.

DESTRUCTIVE: tables in the target database are dropped during cleanup.
Never point SF_MARIADB_TEST_DSN at a real deployment. The
test_mariadb_*_live modules share one database, so they must be run
serially -- ``stestr run --serial``, as CI does.
"""

import os
import sys
import threading
import time
import unittest
from unittest import mock
from uuid import uuid4

import sqlalchemy as sa
from testtools import content

from shakenfist import mariadb
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


DSN_ENV = 'SF_MARIADB_TEST_DSN'

TEST_TABLES = [
    'blob_entries',
    'blob_attributes',
    'object_states',
    'schema_versions',
]

CONTAINER_SIZE = 4096
MEMBER_LENGTH = 1024

# The burst the unsynchronised race runs. Wide enough that the window
# between the container lock and the insert is crossed by somebody.
BURST_THREADS = 12


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class BlobEntryCommitLiveTestBase(base.ShakenFistTestCase):
    # A pool smaller than the thread count serialises the commits at the
    # pool rather than at the container's row lock, so the race under
    # test never actually races.
    ENGINE_KWARGS: dict = {'pool_size': BURST_THREADS + 4,
                           'max_overflow': 4, 'pool_timeout': 120}

    def setUp(self):
        super().setUp()
        self.engine = sa.create_engine(os.environ[DSN_ENV],
                                       **self.ENGINE_KWARGS)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)
        self._drop_tables()

        mariadb._ensure_schema_versions_table(self.engine)
        for ensure in (mariadb._ensure_object_states_schema,
                       mariadb._ensure_blob_attributes_schema,
                       mariadb._ensure_blob_entries_schema):
            ensure(self.engine)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.container = uuid4()
        self._set_state(self.container, 'created')
        self._set_size(self.container, CONTAINER_SIZE)
        self._report_server_regime()

    def _drop_tables(self):
        with self.engine.connect() as conn:
            for table in TEST_TABLES:
                conn.execute(sa.text(f'DROP TABLE IF EXISTS {table}'))
            conn.commit()

    def _report(self, label, text):
        self.addDetail(label, content.text_content(text))
        sys.stderr.write(f'\n{label}: {text}\n')

    def _report_server_regime(self):
        """Record the settings this module's results are only true for.

        A concurrency result which does not say which isolation regime
        produced it is not a result. ``innodb_snapshot_isolation`` is ON
        by default from MariaDB 11.6.2 and OFF in the 10.11 series,
        which changes what a guarded write does when it collides: block
        and re-evaluate, or abort with ER_CHECKREAD for the caller to
        retry. The guard's exactness has to hold either way.
        """
        with self.engine.connect() as conn:
            version = conn.execute(sa.text('SELECT VERSION()')).scalar()
            isolation = conn.execute(sa.text(
                'SELECT @@transaction_isolation')).scalar()
            try:
                snapshot = conn.execute(sa.text(
                    'SELECT @@innodb_snapshot_isolation')).scalar()
            except sa.exc.OperationalError:
                snapshot = 'absent (server predates it)'
        self.isolation = isolation
        self._report('server-regime', (
            f'MariaDB {version}, transaction_isolation {isolation}, '
            f'innodb_snapshot_isolation {snapshot}'))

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

    def _new_member(self, state='initial'):
        member = uuid4()
        self._set_state(member, state)
        return member

    def _rows(self, namespace=None):
        entries = mariadb._get_blob_entries_table()
        where = [entries.c.container_blob_uuid == self.container]
        if namespace is not None:
            where.append(entries.c.namespace == namespace)
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(entries).where(sa.and_(*where))).fetchall()

    def _commit(self, name, member=None, offset=0, length=MEMBER_LENGTH,
                namespace='ns', bytes_multiple=2, max_entries=500):
        return mariadb._direct_complete_blob_extraction(
            str(self.container), namespace, name,
            str(member or self._new_member()), offset, length,
            bytes_multiple, max_entries)


class BlobEntryCommitLiveTestCase(BlobEntryCommitLiveTestBase):
    def test_a_commit_writes_a_row_the_uuid_binds_find_again(self):
        # These columns are CHAR(32) hex whose bind processor wants a
        # UUID. A bind which reached them in any other spelling would
        # write a row nothing could read back.
        member = self._new_member()

        result = self._commit('disk1.vmdk', member=member)

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertEqual('created', self._state_of(member))

        rows = self._rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(self.container, rows[0].container_blob_uuid)
        self.assertEqual(member, rows[0].member_blob_uuid)

        page = mariadb._direct_get_blob_entries_page(
            self.container, 'ns', 10)
        self.assertEqual(['disk1.vmdk'], [e.name for e in page.entries])
        self.assertEqual(member, page.entries[0].member_blob_uuid)

    def test_a_member_which_is_already_created_commits(self):
        # The reuse regression, against the server where the guard
        # actually binds: a member adopted under a second name is
        # already 'created', so a guard narrowed to 'initial' refuses
        # every reuse there is.
        member = self._new_member(state='created')

        result = self._commit('second-name', member=member)

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertEqual(1, len(self._rows()))

    def test_this_connection_reports_matched_rows_not_changed_rows(self):
        """Pin which row count this connection's driver reports.

        The commit's abort test reads a row count, and a commit against
        an already-created member writes a state value the row already
        holds. Writing update_time as well is what makes the statement a
        real change, so correctness does not rest on this answer -- but
        a later reader will assume one or the other, so it is measured
        here rather than assumed. Running the statement twice with the
        *same* timestamp makes the second write change no column value
        at all: a connection reporting changed rows answers 0, and this
        one answers 1.
        """
        member = self._new_member()
        states = mariadb._get_object_states_table()
        statement = sa.update(states).where(sa.and_(
            states.c.object_type == ObjectType.BLOB,
            states.c.object_uuid == str(member),
            states.c.state_value.in_(mariadb.COMMITTABLE_MEMBER_STATES),
        )).values(state_value='created', update_time=2000.0)

        with self.engine.begin() as conn:
            transition = conn.execute(statement).rowcount
            self_assignment = conn.execute(statement).rowcount
            missing = conn.execute(statement.where(
                states.c.object_uuid == str(uuid4()))).rowcount

        self._report('rowcount-semantics', (
            f'initial->created {transition}, self-assignment '
            f'{self_assignment}, no matching row {missing}'))
        self.assertEqual(1, transition)
        self.assertEqual(
            1, self_assignment,
            'this connection reports MATCHED rows: a write which changes '
            'no column value still counts 1. A connection reporting '
            'CHANGED rows would answer 0 here, and a commit which read '
            'that as its abort test would refuse every reuse')
        self.assertEqual(0, missing)

    def test_a_member_under_five_names_costs_bytes_once(self):
        # The DISTINCT is the point, and MariaDB's own arithmetic is
        # what is being asserted: the budget is one member's length
        # whatever the name count, while the rows are five.
        member = self._new_member()
        for index in range(5):
            result = self._commit(
                f'name-{index}', member=member, length=CONTAINER_SIZE,
                bytes_multiple=1, max_entries=5)
            self.assertTrue(result['committed'],
                            f'name-{index}: {result["failing_stage"]}')
            self.assertEqual(0 if index == 0 else CONTAINER_SIZE,
                             result['bytes_used'])

        self.assertEqual(5, len(self._rows()))

        sixth = self._commit('name-5', member=member,
                             length=CONTAINER_SIZE, bytes_multiple=1,
                             max_entries=5)
        self.assertEqual('entries', sixth['failing_stage'])

    def test_an_empty_container_passes_its_own_guard(self):
        # SUM over no rows is NULL on MariaDB too, so the first entry of
        # every container rests on the COALESCE.
        result = self._commit('first')

        self.assertTrue(result['committed'], result['failing_stage'])
        self.assertEqual(0, result['bytes_used'])


class BlobEntryCommitStatementOrderLiveTestCase(BlobEntryCommitLiveTestBase):
    def _captured(self, call):
        statements = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            statements.append(' '.join(statement.split()))

        try:
            call()
        finally:
            sa.event.remove(self.engine, 'before_cursor_execute', _capture)
        return statements

    def test_the_shipped_order_keeps_both_invariants(self):
        """The order is the correctness argument, so it is asserted.

        Two invariants ride on it. The guarded UPDATE opens the
        transaction, or a transaction which loses a race dies of
        ER_CHECKREAD instead of blocking and re-evaluating its guard.
        And every plain read comes after the container's locking read,
        because InnoDB pins the consistent-read snapshot at the first
        plain SELECT: one hoisted above that lock pins a snapshot from
        before the point commits for one container serialise at, and the
        guard then counts a world the transaction it queued behind had
        not yet committed into.
        """
        member = self._new_member()
        statements = self._captured(
            lambda: self._commit('disk1.vmdk', member=member))

        self.assertTrue(statements[0].startswith('UPDATE object_states'),
                        statements[0])

        locks = [index for index, statement in enumerate(statements)
                 if 'FOR UPDATE' in statement]
        self.assertEqual([1], locks, statements)
        self.assertIn('object_states', statements[1])

        plain_reads = [index for index, statement in enumerate(statements)
                       if statement.startswith('SELECT')
                       and 'FOR UPDATE' not in statement]
        self.assertTrue(plain_reads, statements)
        self.assertGreater(min(plain_reads), locks[0], statements)

        self.assertTrue(statements[-1].startswith('INSERT INTO blob_entries'),
                        statements[-1])

    def test_a_hoisted_plain_read_is_what_the_order_is_defending(self):
        """Show the stale snapshot the order exists to prevent.

        Run the transaction's statements by hand twice: once in the
        shipped order, once with one plain read hoisted above the
        container's lock. Both times the second transaction waits for
        the first to commit an entry. In the shipped order its guard
        counts that entry; hoisted, it counts nothing -- which is two
        commits passing a cap of one, and is why the reuse lookup must
        stay below the lock however cheap it would be to hoist.
        """
        entries = mariadb._get_blob_entries_table()
        states = mariadb._get_object_states_table()

        def _counted(hoist):
            with self.engine.begin() as conn:
                conn.execute(sa.delete(entries))
            first, second = self._new_member(), self._new_member()
            guard = sa.select(sa.func.count()).where(sa.and_(
                entries.c.container_blob_uuid == self.container,
                entries.c.namespace == 'ns'))

            def _open(conn, member):
                conn.execute(sa.update(states).where(sa.and_(
                    states.c.object_type == ObjectType.BLOB,
                    states.c.object_uuid == str(member),
                    states.c.state_value.in_(
                        mariadb.COMMITTABLE_MEMBER_STATES),
                )).values(state_value='created', update_time=time.time()))

            def _lock(conn):
                conn.execute(sa.select(states.c.state_value).where(sa.and_(
                    states.c.object_type == ObjectType.BLOB,
                    states.c.object_uuid == str(self.container),
                )).with_for_update()).scalar_one_or_none()

            one = self.engine.connect()
            two = self.engine.connect()
            try:
                _open(one, first)
                _open(two, second)
                if hoist:
                    # The read a tidier implementation would move up.
                    two.execute(guard).scalar_one()

                _lock(one)
                one.execute(entries.insert().values(
                    container_blob_uuid=self.container, namespace='ns',
                    name='one', member_blob_uuid=first, offset=0,
                    length=MEMBER_LENGTH, created_at=time.time()))
                one.commit()

                _lock(two)
                return two.execute(guard).scalar_one()
            finally:
                for conn in (one, two):
                    conn.rollback()
                    conn.close()

        shipped = _counted(hoist=False)
        hoisted = _counted(hoist=True)

        self._report('snapshot-pinning', (
            f'guard after the lock counts {shipped}; with one plain read '
            f'hoisted above the lock it counts {hoisted}'))
        self.assertEqual(1, shipped)
        self.assertEqual(0, hoisted)


class BlobEntryCommitConcurrencyLiveTestCase(BlobEntryCommitLiveTestBase):
    def test_two_concurrent_commits_cannot_both_pass_the_guard(self):
        """The reason the guard lives inside the guarded write.

        Both transactions are held between their first statement and the
        container's lock, so each has opened before the other commits --
        the arrangement in which a guard read from a stale snapshot, or
        read before the transaction at all, would let both through. The
        cap is one entry and the two names differ, so the primary key
        cannot refuse either: only the guard can.
        """
        members = [self._new_member(), self._new_member()]
        opened = threading.Barrier(2)
        tripped = threading.local()

        @sa.event.listens_for(self.engine, 'after_cursor_execute')
        def _hold(conn, cursor, statement, parameters, context, many):
            if (statement.lstrip().startswith('UPDATE object_states')
                    and not getattr(tripped, 'done', False)):
                tripped.done = True
                try:
                    opened.wait(timeout=30)
                except threading.BrokenBarrierError:
                    pass

        self.addCleanup(
            sa.event.remove, self.engine, 'after_cursor_execute', _hold)

        results = {}

        def _run(index):
            results[index] = mariadb._direct_complete_blob_extraction(
                str(self.container), 'ns', f'name-{index}',
                str(members[index]), index * MEMBER_LENGTH, MEMBER_LENGTH,
                2, 1)

        threads = [threading.Thread(target=_run, args=(index,))
                   for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)
            self.assertFalse(thread.is_alive())

        self.assertEqual(2, len(results))
        committed = [r for r in results.values() if r['committed']]
        refused = [r for r in results.values() if not r['committed']]

        self._report('two-way-race', (
            f'isolation {self.isolation}: {len(committed)} committed, '
            f'{len(refused)} refused '
            f'{[r["failing_stage"] for r in refused]}'))

        self.assertEqual(1, len(committed), results)
        self.assertEqual(['entries'], [r['failing_stage'] for r in refused])
        self.assertEqual(1, len(self._rows()))
        # Refused whole: the loser's member is not left claiming to be
        # a complete copy of something nothing points at.
        loser = [members[index] for index, result in results.items()
                 if not result['committed']][0]
        self.assertEqual('initial', self._state_of(loser))

    def test_a_burst_of_commits_cannot_overshoot_the_entry_cap(self):
        # The same property without the choreography: nothing here makes
        # the threads collide at the window, so this is the one which
        # would catch a guard that is exact only under the barrier.
        #
        # Offsets here and in the byte burst differ by one: an identical
        # range would reuse the earlier member and cost no bytes, and a
        # stride of a whole member would run off the container.
        members = [self._new_member() for _ in range(BURST_THREADS)]
        results = {}
        start = threading.Barrier(BURST_THREADS)

        def _run(index):
            start.wait(timeout=60)
            results[index] = mariadb._direct_complete_blob_extraction(
                str(self.container), 'ns', f'name-{index}',
                str(members[index]), index, MEMBER_LENGTH, 2, 3)

        threads = [threading.Thread(target=_run, args=(index,))
                   for index in range(BURST_THREADS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)
            self.assertFalse(thread.is_alive())

        self.assertEqual(BURST_THREADS, len(results))
        committed = [r for r in results.values() if r['committed']]
        stages = sorted({r['failing_stage'] for r in results.values()
                         if not r['committed']})

        self._report('burst', (
            f'{BURST_THREADS} concurrent commits against a cap of 3: '
            f'{len(committed)} committed, refusals {stages}'))

        self.assertEqual(3, len(committed), results)
        self.assertEqual(['entries'], stages)
        self.assertEqual(3, len(self._rows()))

    def test_a_burst_cannot_overshoot_the_byte_budget(self):
        # The other cap, raced the same way. Each member is a quarter of
        # the budget, so at most eight of the twelve may be stored and
        # the ninth has to be refused by arithmetic nobody serialised by
        # hand.
        members = [self._new_member() for _ in range(BURST_THREADS)]
        results = {}
        start = threading.Barrier(BURST_THREADS)
        length = CONTAINER_SIZE // 4

        def _run(index):
            start.wait(timeout=60)
            results[index] = mariadb._direct_complete_blob_extraction(
                str(self.container), 'ns', f'name-{index}',
                str(members[index]), index, length, 2, 0)

        threads = [threading.Thread(target=_run, args=(index,))
                   for index in range(BURST_THREADS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=180)
            self.assertFalse(thread.is_alive())

        committed = [r for r in results.values() if r['committed']]
        stages = sorted({r['failing_stage'] for r in results.values()
                         if not r['committed']})
        stored = sum(row.length for row in self._rows())

        self._report('burst-bytes', (
            f'{BURST_THREADS} concurrent commits against a budget of '
            f'{CONTAINER_SIZE * 2} bytes: {len(committed)} committed, '
            f'{stored} bytes stored, refusals {stages}'))

        self.assertEqual(8, len(committed), results)
        self.assertEqual(CONTAINER_SIZE * 2, stored)
        self.assertEqual(['bytes'], stages)
