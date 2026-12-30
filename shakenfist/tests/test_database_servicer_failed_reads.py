# Copyright 2026 Michael Still and contributors

"""The database servicer must not answer a failed read with an empty list.

Both of these RPCs return a bare `repeated string`, so the reply has no
room to say "the read failed" -- an empty list is the only thing the
client can see, and it reads as an authoritative "there are none".

That is load bearing rather than tidy. `get_active_blob_uuids()` hands
its result to the cleaner as a *complement* set: every blob file on disk
whose uuid is absent from the list is unlinked. Answering a failed read
with [] is therefore an instruction to delete the node's entire blob
store (#3638).

The client-side half of that fix (raising DatabaseUnavailable rather
than flattening None) cannot help here, because this path never produces
a None for it to see: `_direct_get_objects_by_state()` returns None on
OperationalError -- MariaDB down, connection dropped, lock wait timeout,
deadlock -- and the servicer used to turn that into an OK reply with
zero uuids. That is the failure an operator is most likely to hit, since
it happens while sf-database itself is healthy and answering.
"""

from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist.daemons.database import main as daemons_database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.protos import database_pb2
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


class GetObjectsByStateFailedReadTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetObjectsByStateRequest(
            object_type=ObjectType.BLOB.proto_id,
            state_values=['initial', 'created'])

    @mock.patch('shakenfist.mariadb.get_objects_by_state', return_value=None)
    def test_failed_read_is_an_error_status_not_an_empty_reply(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        # UNAVAILABLE specifically: _grpc_call retries it and raises
        # DatabaseUnavailable once the budget is spent, which is the
        # shape get_active_blob_uuids() and the cluster sweeps handle.
        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.object_uuids))

    @mock.patch('shakenfist.mariadb.get_objects_by_state', return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        # The negative control. Without this the test above passes just
        # as well against a servicer that fails every read.
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.object_uuids))

    @mock.patch('shakenfist.mariadb.get_objects_by_state',
                return_value=['uuid-1', 'uuid-2'])
    def test_results_are_returned_unchanged(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(['uuid-1', 'uuid-2'], list(reply.object_uuids))

    @mock.patch('shakenfist.mariadb.get_objects_by_state',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal_not_empty(self, mock_get):
        # INTERNAL rather than UNAVAILABLE: a bug in the handler is not a
        # transient outage, so there is nothing to gain from retrying it.
        # It is non-retryable, so the client wrapper maps it to None --
        # still a failed read, which is the point.
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.object_uuids))

    def test_unknown_object_type_is_a_bad_request(self):
        # Proto id 0 is UNSPECIFIED. "No objects of a type I do not
        # recognise" is the same silent empty answer by another route.
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(
            database_pb2.GetObjectsByStateRequest(
                object_type=0, state_values=['created']),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        self.assertEqual([], list(reply.object_uuids))


class GetObjectsByStatePagedTestCase(base.ShakenFistTestCase):
    """The paged branch keeps the same failed-read contract.

    A page is never a complete answer, so the complement-set hazard
    above cannot arise from it directly. But the sweep that pages still
    has to tell "this type has nothing to do" from "the read failed",
    and page_size 0 must keep reaching the unpaged read untouched,
    because that is what get_active_blob_uuids() sends.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetObjectsByStateRequest(
            object_type=ObjectType.BLOB.proto_id,
            state_values=['deleted'], updated_before=1000.0,
            page_size=2, after_uuid='uuid-0')

    @mock.patch('shakenfist.mariadb.get_objects_by_state')
    @mock.patch('shakenfist.mariadb.get_objects_by_state_page',
                return_value=mariadb.ObjectsByStatePage(
                    uuids=['uuid-1', 'uuid-2'], more_available=True))
    def test_page_passes_more_available_through(self, mock_page,
                                                mock_unpaged):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(['uuid-1', 'uuid-2'], list(reply.object_uuids))
        self.assertTrue(reply.more_available)
        mock_page.assert_called_once_with(
            ObjectType.BLOB, ['deleted'], 2, after_uuid='uuid-0',
            updated_before=1000.0)
        mock_unpaged.assert_not_called()

    @mock.patch('shakenfist.mariadb.get_objects_by_state_page',
                return_value=mariadb.ObjectsByStatePage(
                    uuids=['uuid-1'], more_available=False))
    def test_last_page_is_not_more_available(self, mock_page):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(['uuid-1'], list(reply.object_uuids))
        self.assertFalse(reply.more_available)

    @mock.patch('shakenfist.mariadb.get_objects_by_state_page',
                return_value=None)
    def test_failed_page_is_unavailable(self, mock_page):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.object_uuids))
        self.assertFalse(reply.more_available)

    @mock.patch('shakenfist.mariadb.get_objects_by_state_page',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal(self, mock_page):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.object_uuids))

    @mock.patch('shakenfist.mariadb.get_objects_by_state_page')
    def test_unknown_object_type_is_a_bad_request(self, mock_page):
        context = mock.MagicMock()

        self.servicer.GetObjectsByState(
            database_pb2.GetObjectsByStateRequest(
                object_type=0, state_values=['deleted'], page_size=2),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        mock_page.assert_not_called()

    @mock.patch('shakenfist.mariadb.get_objects_by_state_page')
    @mock.patch('shakenfist.mariadb.get_objects_by_state',
                return_value=['uuid-1', 'uuid-2', 'uuid-3'])
    def test_page_size_zero_takes_the_unpaged_path(self, mock_unpaged,
                                                   mock_page):
        context = mock.MagicMock()

        reply = self.servicer.GetObjectsByState(
            database_pb2.GetObjectsByStateRequest(
                object_type=ObjectType.BLOB.proto_id,
                state_values=['created'], page_size=0,
                after_uuid='ignored'),
            context)

        context.set_code.assert_not_called()
        self.assertEqual(['uuid-1', 'uuid-2', 'uuid-3'],
                         list(reply.object_uuids))
        self.assertFalse(reply.more_available)
        mock_unpaged.assert_called_once_with(
            ObjectType.BLOB, ['created'], updated_before=None)
        mock_page.assert_not_called()

    @mock.patch('shakenfist.mariadb.get_objects_by_state', return_value=[])
    @mock.patch('shakenfist.mariadb.get_objects_by_state_page',
                return_value=mariadb.ObjectsByStatePage(
                    uuids=[], more_available=False))
    def test_both_branches_are_counted(self, mock_page, mock_unpaged):
        monitor = mock.MagicMock()
        servicer = daemons_database_main.DatabaseService(monitor)
        counter = monitor.counters['get_objects_by_state']
        counter.reset_mock()

        servicer.GetObjectsByState(self.request, mock.MagicMock())
        servicer.GetObjectsByState(
            database_pb2.GetObjectsByStateRequest(
                object_type=ObjectType.BLOB.proto_id,
                state_values=['created']),
            mock.MagicMock())

        self.assertEqual(2, counter.inc.call_count)


class GetStatelessObjectUuidsFailedReadTestCase(base.ShakenFistTestCase):
    """Same contract, milder consequence.

    A failed read here makes orphan reconciliation silently repair
    nothing rather than delete anything, but the caller still cannot
    tell it apart from "this type has no zombies", and a reconcile sweep
    that quietly stops running is how orphans stay invisible to every
    state-driven iterator.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetStatelessObjectUuidsRequest(
            object_type=ObjectType.NETWORK.proto_id)

    @mock.patch('shakenfist.mariadb.get_stateless_object_uuids',
                return_value=None)
    def test_failed_read_is_an_error_status_not_an_empty_reply(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetStatelessObjectUuids(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.object_uuids))

    @mock.patch('shakenfist.mariadb.get_stateless_object_uuids',
                return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetStatelessObjectUuids(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.object_uuids))

    @mock.patch('shakenfist.mariadb.get_stateless_object_uuids',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal_not_empty(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetStatelessObjectUuids(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.object_uuids))


class GetReferencesFromFailedReadTestCase(base.ShakenFistTestCase):
    """The same defect, on the reply that feeds the *other* operand.

    _maintain_blobs unlinks a file when it is missing from the active
    blob list OR from the node's own blob locations. This RPC backs the
    second list, and returned an OK reply with zero references whenever
    _direct_get_references_from() hit an OperationalError -- so the
    complement-set hazard survived the first round of this fix intact.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetReferencesFromRequest(
            source_type=ObjectType.NODE.proto_id,
            source_uuid='sf-1')

    @mock.patch('shakenfist.mariadb._direct_get_references_from',
                return_value=None)
    def test_failed_read_is_an_error_status_not_an_empty_reply(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesFrom(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.references))

    @mock.patch('shakenfist.mariadb._direct_get_references_from',
                return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        # The negative control: a node holding no blobs is a real answer.
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesFrom(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.references))

    @mock.patch('shakenfist.mariadb._direct_get_references_from',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal_not_empty(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetReferencesFrom(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.references))

    def test_unknown_object_type_is_invalid_argument(self):
        context = mock.MagicMock()
        request = database_pb2.GetReferencesFromRequest(
            source_type=0, source_uuid='sf-1')

        reply = self.servicer.GetReferencesFrom(request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        self.assertEqual([], list(reply.references))


class CountObjectsByStateTestCase(base.ShakenFistTestCase):
    """A failed count must never be answered with a count of zero.

    The count feeds a backlog gauge, where 0 reads as an empty backlog.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.CountObjectsByStateRequest(
            object_type=ObjectType.BLOB.proto_id,
            state_values=['deleted', 'error'])

    @mock.patch('shakenfist.mariadb.count_objects_by_state',
                return_value=42)
    def test_count_is_returned(self, mock_count):
        context = mock.MagicMock()

        reply = self.servicer.CountObjectsByState(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(42, reply.count)
        mock_count.assert_called_once_with(
            ObjectType.BLOB, ['deleted', 'error'])

    @mock.patch('shakenfist.mariadb.count_objects_by_state',
                return_value=0)
    def test_zero_is_a_successful_answer(self, mock_count):
        context = mock.MagicMock()

        reply = self.servicer.CountObjectsByState(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(0, reply.count)

    @mock.patch('shakenfist.mariadb.count_objects_by_state',
                return_value=None)
    def test_failed_count_is_unavailable(self, mock_count):
        context = mock.MagicMock()

        self.servicer.CountObjectsByState(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)

    @mock.patch('shakenfist.mariadb.count_objects_by_state',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal(self, mock_count):
        context = mock.MagicMock()

        self.servicer.CountObjectsByState(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)

    @mock.patch('shakenfist.mariadb.count_objects_by_state')
    def test_unknown_object_type_is_a_bad_request(self, mock_count):
        context = mock.MagicMock()

        self.servicer.CountObjectsByState(
            database_pb2.CountObjectsByStateRequest(
                object_type=0, state_values=['deleted']),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        mock_count.assert_not_called()

    @mock.patch('shakenfist.mariadb.count_objects_by_state')
    def test_empty_states_is_a_bad_request(self, mock_count):
        context = mock.MagicMock()

        self.servicer.CountObjectsByState(
            database_pb2.CountObjectsByStateRequest(
                object_type=ObjectType.BLOB.proto_id),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        mock_count.assert_not_called()


class FindObjectsFailedReadTestCase(base.ShakenFistTestCase):
    """A failed find must not be answered with an empty result set.

    All four `Find*` handlers return a `repeated` message with no room
    to say "the read failed", so an empty list is indistinguishable from
    an authoritative "nothing matched". That matters most for artifacts,
    where `Artifact.from_db_by_ref()` reads an empty find as "no
    artifact by that name" -- the same reasoning `_direct_find_namespace_keys`
    and `_direct_find_mapping_rules` carry for #3522.

    `FindArtifacts` was the one handler which left the gRPC status alone
    on failure (#4944); these tests hold all four to the same contract so
    the next handler added here cannot quietly drop it again.

    That was necessary and not sufficient. Until #5471 all four accessors
    ended `except OperationalError: return []`, so the one failure these
    arms exist to report -- MariaDB failing while sf-database stays
    healthy and answering -- never reached them, and the handler returned
    an empty listing with an OK status. The accessors raise
    `DatabaseUnavailable` now, and
    `test_a_transient_mariadb_failure_is_unavailable` is the arm that
    receives it.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())

    # (handler name, mariadb helper patched, reply field)
    HANDLERS = [
        ('FindArtifacts', '_direct_find_artifacts', 'artifacts'),
        ('FindInstances', '_direct_find_instances', 'instances'),
        ('FindNetworks', '_direct_find_networks', 'networks'),
        ('FindNetworkInterfaces', '_direct_find_network_interfaces',
         'network_interfaces'),
    ]

    def _request(self, handler):
        return getattr(database_pb2, f'{handler}Request')(
            criteria=database_pb2.ObjectFilterCriteria(states=['created']))

    def test_failure_is_internal_not_an_empty_reply(self):
        for handler, helper, field in self.HANDLERS:
            context = mock.MagicMock()
            with mock.patch(f'shakenfist.mariadb.{helper}',
                            side_effect=ValueError('boom')):
                reply = getattr(self.servicer, handler)(
                    self._request(handler), context)

            context.set_code.assert_called_once_with(
                grpc.StatusCode.INTERNAL)
            # The detail names the RPC and nothing else: str(e) on a
            # database error carries the statement and its parameters
            # back to the client (issue 5027). What is pinned here is
            # that a detail is set at all, so the client has something
            # to log beside the code.
            context.set_details.assert_called_once_with(
                f'database {handler} failed')
            self.assertEqual([], list(getattr(reply, field)))

    def test_a_transient_mariadb_failure_is_unavailable(self):
        # The arm that #4944 could not reach. UNAVAILABLE rather than
        # INTERNAL because _grpc_call retries it and then raises
        # DatabaseUnavailable, which is what a MariaDB blip deserves;
        # INTERNAL is kept for a handler bug no retry improves.
        for handler, helper, field in self.HANDLERS:
            context = mock.MagicMock()
            with mock.patch(
                    f'shakenfist.mariadb.{helper}',
                    side_effect=exceptions.DatabaseUnavailable('db gone')):
                reply = getattr(self.servicer, handler)(
                    self._request(handler), context)

            context.set_code.assert_called_once_with(
                grpc.StatusCode.UNAVAILABLE)
            context.set_details.assert_called_once_with(
                f'{handler} read failed')
            self.assertEqual([], list(getattr(reply, field)))

    def test_an_operational_error_reaches_the_status(self):
        # End to end over the real accessor rather than a mocked raise,
        # because the defect in #5471 was precisely that the accessor
        # never let the exception out. A mocked side effect would pass
        # just as well against the broken code.
        for handler, _helper, field in self.HANDLERS:
            context = mock.MagicMock()
            engine = mock.MagicMock()
            conn = mock.MagicMock()
            conn.execute.side_effect = OperationalError(
                'statement', {}, Exception('DB gone'))
            engine.connect.return_value.__enter__ = mock.Mock(
                return_value=conn)
            engine.connect.return_value.__exit__ = mock.Mock(
                return_value=False)
            with mock.patch('shakenfist.mariadb._get_engine',
                            return_value=engine):
                reply = getattr(self.servicer, handler)(
                    self._request(handler), context)

            context.set_code.assert_called_once_with(
                grpc.StatusCode.UNAVAILABLE)
            self.assertEqual([], list(getattr(reply, field)))

    def test_genuinely_empty_is_not_an_error(self):
        # The negative control. Without this the test above passes just
        # as well against a servicer which fails every find.
        for handler, helper, field in self.HANDLERS:
            context = mock.MagicMock()
            with mock.patch(f'shakenfist.mariadb.{helper}', return_value=[]):
                reply = getattr(self.servicer, handler)(
                    self._request(handler), context)

            context.set_code.assert_not_called()
            context.set_details.assert_not_called()
            self.assertEqual([], list(getattr(reply, field)))

    def test_a_refused_filter_is_invalid_argument_not_internal(self):
        # A criteria field the table cannot serve is a caller bug, and
        # no retry can fix it. INTERNAL would reach an API caller as a
        # 503 asking them to retry (issue 4947).
        for handler, helper, field in self.HANDLERS:
            context = mock.MagicMock()
            with mock.patch(
                    f'shakenfist.mariadb.{helper}',
                    side_effect=exceptions.UnservableFilterCriteria(
                        'no such column')):
                reply = getattr(self.servicer, handler)(
                    self._request(handler), context)

            context.set_code.assert_called_once_with(
                grpc.StatusCode.INVALID_ARGUMENT)
            # A written message naming the RPC; which field it was is
            # logged on the servicer rather than handed back (#5027).
            context.set_details.assert_called_once_with(
                f'{handler} was asked to filter on a field its table '
                f'cannot serve')
            self.assertEqual([], list(getattr(reply, field)))

    def test_a_namespace_sent_to_find_network_interfaces_is_refused(self):
        # The real path rather than a mocked refusal: an sf-api from
        # before issue 4947 still sends a namespace here, and used to be
        # answered with every namespace's interfaces.
        context = mock.MagicMock()
        request = database_pb2.FindNetworkInterfacesRequest(
            criteria=database_pb2.ObjectFilterCriteria(
                states=['created'], namespace='tenant-a'))
        with mock.patch('shakenfist.mariadb._get_engine') as mock_engine:
            reply = self.servicer.FindNetworkInterfaces(request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)
        self.assertEqual([], list(reply.network_interfaces))
        mock_engine.return_value.connect.assert_not_called()

    def test_a_foreign_key_sent_to_the_other_finders_is_refused(self):
        # The real path for the other three handlers. Each used to read
        # only states, namespace and name off the wire, so a client
        # sending network_uuid or instance_uuid had the filter dropped at
        # the tier boundary and got every row the rest admitted. The
        # refusal never saw the field, so it could not refuse it.
        for handler, _helper, field in self.HANDLERS[:3]:
            for fk in ('network_uuid', 'instance_uuid'):
                with self.subTest(handler=handler, field=fk):
                    context = mock.MagicMock()
                    request = getattr(database_pb2, f'{handler}Request')(
                        criteria=database_pb2.ObjectFilterCriteria(
                            states=['created'],
                            **{fk: '6f1c1e4a-35f8-4d4b-9a3c-1d1c4b9f5e10'}))
                    with mock.patch(
                            'shakenfist.mariadb._get_engine') as mock_engine:
                        reply = getattr(self.servicer, handler)(
                            request, context)

                    context.set_code.assert_called_once_with(
                        grpc.StatusCode.INVALID_ARGUMENT)
                    self.assertEqual([], list(getattr(reply, field)))
                    mock_engine.return_value.connect.assert_not_called()


class GetBlobUuidsWithInfoFailedReadTestCase(base.ShakenFistTestCase):
    """The blobs-with-info read is the same contract (issue #4965).

    observe_local_blobs() uses the reply as the set of blobs it may skip
    hydrating. An empty list is a real answer -- "no blob has image
    info", which skips nothing -- so a failed read answered as an empty
    list is not a hazard the way the complement sets above are. It is
    still wrong: it silently restores one hydration per local blob per
    pass, which is the cost this read exists to remove, and leaves
    nothing in the logs saying why the rate went back up.
    """

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetBlobUuidsWithInfoRequest()

    @mock.patch('shakenfist.mariadb._direct_get_blob_uuids_with_info',
                return_value=None)
    def test_failed_read_is_an_error_status_not_an_empty_reply(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetBlobUuidsWithInfo(self.request, context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.uuids))

    @mock.patch('shakenfist.mariadb._direct_get_blob_uuids_with_info',
                return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        # The negative control: a cluster where no blob has been
        # identified yet is not a broken database.
        context = mock.MagicMock()

        reply = self.servicer.GetBlobUuidsWithInfo(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.uuids))

    @mock.patch('shakenfist.mariadb._direct_get_blob_uuids_with_info',
                return_value=['uuid-1', 'uuid-2'])
    def test_results_are_returned_unchanged(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetBlobUuidsWithInfo(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual(['uuid-1', 'uuid-2'], list(reply.uuids))

    @mock.patch('shakenfist.mariadb._direct_get_blob_uuids_with_info',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal_not_empty(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetBlobUuidsWithInfo(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.uuids))
