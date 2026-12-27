# Copyright 2026 Michael Still and contributors

"""A transient MariaDB failure is UNAVAILABLE, not INTERNAL.

``test_database_servicer_silent_failures`` asks whether a handler says
anything at all about a failed call. This asks the next question: having
said something, did it say the right thing? ``_grpc_call`` retries
``UNAVAILABLE`` and ``DEADLINE_EXCEEDED`` and nothing else, so a handler
which answers ``INTERNAL`` for a transient database error has opted its
callers out of the retry machinery -- including the ``round_robin``
load balancing which would have found a gateway whose MariaDB connection
still worked.

Two handlers did exactly that, for two different reasons, and both are
fixed here (#5452):

* ``GetInstance`` reads with ``strict=True`` so that a MariaDB error
  raises rather than answering ``found=False`` -- the cleaner deletes an
  unknown domain's disks on a miss. The guarantee was intact and the
  status was wrong: 423 instance reads failed outright during a two
  minute loss of the database network on a six node cluster, where a
  retry could have been served by one of the five surviving gateways.
* ``GetNetworkFloatingGateways`` never reached an
  ``exceptions.DatabaseUnavailable`` arm at all, because
  ``_direct_get_network_floating_gateways()`` let SQLAlchemy's
  ``OperationalError`` out unwrapped. A handler can only classify an
  exception it can name, which is the "move the accessor in the same
  change" half of the rule in ``coding_rules.md``.

The inventory below is the rest of the audit. It is derived from the
source the same way the silent-failure registry is: the set of
``mariadb.py`` functions which raise ``DatabaseUnavailable`` is read out
of that file, every ``DatabaseService`` handler which calls one is found
in the servicer, and a handler with no ``DatabaseUnavailable`` arm is an
offender. The completeness is computed; the reason on each entry is
written by hand.
"""

import ast
import os
from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist.daemons.database import main as daemons_database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.protos import database_pb2
from shakenfist.tests import base


_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICER_SOURCE = os.path.join(_HERE, 'daemons', 'database', 'main.py')
MARIADB_SOURCE = os.path.join(_HERE, 'mariadb.py')


# Handlers which call a mariadb.py function that raises
# DatabaseUnavailable, and answer a transient failure with something
# other than UNAVAILABLE. Two dispositions:
#
# 'deliberate' -- the handler reports the failure in the reply body on
# purpose, with the reasoning written down where it is made, so that
# raising stays the caller's choice rather than every reader's. These
# are correct as they stand and are expected to remain.
#
# 'unconverted' -- the handler answers INTERNAL, which is honest but
# non-retryable, so a database blip fails the call on its first attempt
# instead of trying another gateway. Converting one is per-RPC work:
# the client wrapper starts raising DatabaseUnavailable where it raised
# DatabaseCallFailed, and any caller with a fallback arm catching the
# narrower exception by name stops seeing it. None of these wrappers
# has such an arm today, but each caller needs checking, and the two
# authentication groups additionally trade login latency for the retry.
TRANSIENT_AS_INTERNAL: dict[str, str] = {
    'GetClusterConfig':
        'deliberate: read_failed in the reply rather than a status, so a '
        'reader which falls back on absence is not forced to raise -- see '
        'the handler docstring and issue 4735',
    'CountFederatedAttempt':
        'deliberate: ok=False in the reply body, because attempts=0 read '
        'as a count means "allow" and the client must decide on ok',
    'RecordFederatedExchange':
        'deliberate: ok=False in the reply body, so the client can tell '
        '"we could not find out" from "already claimed"',
    'GetClusterOperation':
        'unconverted: found=False plus INTERNAL, so a cluster operation '
        'read fails on the first attempt',
    'GetClusterOperationTargetsForObject':
        'unconverted: an empty target list plus INTERNAL, so the caller '
        'raises rather than retries',
    'GetLatestClusterOperationTarget':
        'unconverted: found=False plus INTERNAL, so the caller raises '
        'rather than retries',
    'HasPendingClusterOperationTarget':
        'unconverted: pending=True is fail-closed and stays, but the '
        'INTERNAL beside it means an operation is refused without the '
        'read being tried on another gateway',
    'GetConsumableNamespaceClaimHolds':
        'unconverted: the create path loses its retry while the namespace '
        'claim listing is unreadable',
    'GetDisplacedNamespaceClaimHolds':
        'unconverted: an operator summary loses its retry',
    'GetNamespaceAttributes':
        'unconverted: an authentication path read, where converting also '
        'trades login latency for the retry',
    'GetNamespaceClaim':
        'unconverted: the claim read whose found=False is already a '
        'reported failure, but a non-retryable one',
    'GetNamespaceClaimHolds':
        'unconverted: the per-namespace hold listing loses its retry',
    'GetNamespaceClaims':
        'unconverted: hard_delete() already cannot read this as an empty '
        'claim set, but neither can it retry',
    'GetNamespaceKeyAttributes':
        'unconverted: an authentication path read',
    'GetNamespaceKeyByName':
        'unconverted: an authentication path read',
    'FindNamespaceKeys':
        'unconverted: an authentication path read',
    'GetAllMappingRules':
        'unconverted: a federation mapping read',
    'GetAllTrustedIssuers':
        'unconverted: a federation trust read',
    'FindMappingRules':
        'unconverted: a federated login refuses rather than guesses, but '
        'without retrying',
    'GetMappingRule':
        'unconverted: a federation mapping read',
    'GetMappingRuleAttributes':
        'unconverted: a federation mapping read, and fail-safe on corrupt '
        'in the silent-failure registry for the separate reason recorded '
        'there',
    'GetMappingRuleByName':
        'unconverted: a federation mapping read',
    'GetMappingRulesInNamespace':
        'unconverted: a federation mapping read',
    'GetTrustedIssuer':
        'unconverted: a federation trust read',
    'GetTrustedIssuerAttributes':
        'unconverted: a federation trust read',
    'GetTrustedIssuerByName':
        'unconverted: a federation trust read',
}

# Handlers which map a transient failure to UNAVAILABLE, and must keep
# doing so. Deliberately absent from the registry above.
CONVERTED_HANDLERS = (
    'CountReferencesTo', 'CreateNetworkInterface', 'GetInstance',
    'GetNetworkFloatingGateways', 'GetNodeDaemonState', 'GetReferencesTo',
    'GetStaleReferences', 'RemoveAllReferencesTo',
)


def _transient_raisers() -> set[str]:
    """Every mariadb.py function which raises DatabaseUnavailable itself.

    One hop only. A function which raises because something it calls
    does is not in the set, so the inventory understates rather than
    invents -- an understated entry is a handler nobody is told about,
    which is why the two fixed handlers also have behavioural tests
    below.
    """
    with open(MARIADB_SOURCE) as f:
        tree = ast.parse(f.read())

    raisers = set()
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for child in ast.walk(fn):
            if not isinstance(child, ast.Raise) or child.exc is None:
                continue
            exc = child.exc
            if isinstance(exc, ast.Call):
                exc = exc.func
            if (isinstance(exc, ast.Attribute)
                    and exc.attr == 'DatabaseUnavailable'):
                raisers.add(fn.name)
                break
    return raisers


def _handles_transient(fn: ast.AST) -> bool:
    for child in ast.walk(fn):
        if not isinstance(child, ast.ExceptHandler) or child.type is None:
            continue
        for named in ast.walk(child.type):
            if (isinstance(named, ast.Attribute)
                    and named.attr == 'DatabaseUnavailable'):
                return True
    return False


def _unclassified_handlers() -> dict[str, list[str]]:
    """Handlers which can see a DatabaseUnavailable and do not name it.

    Returns a map of handler name to the mariadb.py functions it calls
    which raise, so a failure names what to look at.
    """
    raisers = _transient_raisers()
    with open(SERVICER_SOURCE) as f:
        tree = ast.parse(f.read())

    offenders: dict[str, list[str]] = {}
    for cls in ast.walk(tree):
        if not isinstance(cls, ast.ClassDef) or cls.name != 'DatabaseService':
            continue
        for fn in cls.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            called = set()
            for child in ast.walk(fn):
                if (isinstance(child, ast.Attribute)
                        and isinstance(child.value, ast.Name)
                        and child.value.id == 'mariadb'
                        and child.attr in raisers):
                    called.add(child.attr)
            if called and not _handles_transient(fn):
                offenders[fn.name] = sorted(called)
    return offenders


class ServicerTransientStatusInventoryTestCase(base.ShakenFistTestCase):
    def test_no_unregistered_handler_answers_a_transient_failure_wrongly(self):
        unregistered = {
            name: calls for name, calls in _unclassified_handlers().items()
            if name not in TRANSIENT_AS_INTERNAL
        }
        self.assertEqual(
            {}, unregistered,
            'These DatabaseService handlers call a mariadb.py function '
            'which raises DatabaseUnavailable, but have no arm naming it, '
            'so a transient MariaDB failure falls through to INTERNAL -- '
            'which _grpc_call refuses to retry, so the caller never gets '
            'to ask a surviving gateway. Add an '
            '"except exceptions.DatabaseUnavailable" arm setting '
            'UNAVAILABLE, following GetInstance and GetReferencesTo. If '
            'the failure is deliberately reported in the reply body '
            'instead, register it with that reasoning. See #5452.')

    def test_no_registered_handler_has_been_converted(self):
        offenders = _unclassified_handlers()
        stale = sorted(
            name for name in TRANSIENT_AS_INTERNAL if name not in offenders)
        self.assertEqual(
            [], stale,
            'These handlers are registered in TRANSIENT_AS_INTERNAL but '
            'now name DatabaseUnavailable. Delete their entries: the '
            'registry is the remaining work for #5452, and an entry which '
            'outlives its defect makes that work look larger than it is.')

    def test_every_registered_entry_gives_a_reason(self):
        for name, reason in TRANSIENT_AS_INTERNAL.items():
            self.assertTrue(
                reason.startswith(('deliberate', 'unconverted')),
                f'{name} needs a reason beginning "deliberate:" or '
                f'"unconverted:"')

    def test_the_converted_handlers_stay_converted(self):
        # The positive half of the ratchet. Without it, reverting a
        # handler's UNAVAILABLE arm would only need a registry entry.
        offenders = _unclassified_handlers()
        for name in CONVERTED_HANDLERS:
            self.assertNotIn(
                name, offenders,
                f'{name} no longer maps a transient MariaDB failure to '
                f'UNAVAILABLE (#5452)')
            self.assertNotIn(name, TRANSIENT_AS_INTERNAL)

    def test_the_readers_find_something(self):
        # The negative controls for the AST readers themselves. Readers
        # which silently matched nothing would make every assertion
        # above pass.
        raisers = _transient_raisers()
        self.assertIn('_direct_get_instance', raisers)
        self.assertIn('_direct_get_network_floating_gateways', raisers)
        self.assertNotEqual({}, _unclassified_handlers())


class FloatingGatewayAccessorTestCase(base.ShakenFistTestCase):
    """The accessor has to raise before the handler can classify it.

    Fixing the handler alone would not help: SQLAlchemy's
    OperationalError does not match an arm naming DatabaseUnavailable,
    so the generic arm below it would still answer INTERNAL.
    """

    @mock.patch('shakenfist.mariadb._get_network_attributes_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_operational_error_raises_database_unavailable(
            self, mock_engine, mock_table):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception("Can't connect to server (101)"))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._direct_get_network_floating_gateways)

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_genuinely_empty_table_still_returns_a_mapping(
            self, mock_engine):
        # The negative control. Without it the test above passes just as
        # well against an accessor which raises unconditionally. The real
        # table definition is used here because sa.select() needs real
        # columns; building it touches no database.
        conn = mock_engine.return_value.connect.return_value.__enter__
        conn.return_value.execute.return_value = []
        self.assertEqual(
            {}, mariadb._direct_get_network_floating_gateways())


class TransientStatusHandlerTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())

    @mock.patch('shakenfist.mariadb._direct_get_instance')
    def test_get_instance_transient_failure_is_unavailable(self, mock_get):
        mock_get.side_effect = exceptions.DatabaseUnavailable('db is gone')
        context = mock.MagicMock()

        reply = self.servicer.GetInstance(
            database_pb2.GetInstanceRequest(
                uuid='11111111-1111-4111-8111-111111111111'),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        # Still not a miss: found=False with a failure status is what the
        # strict read exists to produce, and the cleaner never sees it as
        # an absent instance.
        self.assertFalse(reply.found)

    @mock.patch('shakenfist.mariadb._direct_get_instance')
    def test_get_instance_unexpected_exception_stays_internal(self, mock_get):
        # The floor the fix must not lower. A handler bug is not retried,
        # because no retry improves it.
        mock_get.side_effect = ValueError('that is not a uuid shaped thing')
        context = mock.MagicMock()

        self.servicer.GetInstance(
            database_pb2.GetInstanceRequest(
                uuid='11111111-1111-4111-8111-111111111111'),
            context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)

    @mock.patch('shakenfist.mariadb._direct_get_instance', return_value=None)
    def test_get_instance_genuine_miss_sets_no_status(self, mock_get):
        # The other negative control: a real miss must stay an OK
        # found=False, or every absent instance becomes a retry storm.
        context = mock.MagicMock()

        reply = self.servicer.GetInstance(
            database_pb2.GetInstanceRequest(
                uuid='11111111-1111-4111-8111-111111111111'),
            context)

        context.set_code.assert_not_called()
        self.assertFalse(reply.found)

    @mock.patch('shakenfist.mariadb._direct_get_network_floating_gateways')
    def test_floating_gateways_transient_failure_is_unavailable(
            self, mock_get):
        mock_get.side_effect = exceptions.DatabaseUnavailable('db is gone')
        context = mock.MagicMock()

        reply = self.servicer.GetNetworkFloatingGateways(
            database_pb2.GetNetworkFloatingGatewaysRequest(), context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.gateways))

    @mock.patch('shakenfist.mariadb._direct_get_network_floating_gateways')
    def test_floating_gateways_unexpected_exception_stays_internal(
            self, mock_get):
        mock_get.side_effect = ValueError('a handler bug')
        context = mock.MagicMock()

        self.servicer.GetNetworkFloatingGateways(
            database_pb2.GetNetworkFloatingGatewaysRequest(), context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)

    @mock.patch('shakenfist.mariadb._direct_get_network_floating_gateways',
                return_value={})
    def test_floating_gateways_genuinely_empty_sets_no_status(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetNetworkFloatingGateways(
            database_pb2.GetNetworkFloatingGatewaysRequest(), context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.gateways))
