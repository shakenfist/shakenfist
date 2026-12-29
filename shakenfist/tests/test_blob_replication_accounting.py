# Copyright 2026 Michael Still and contributors
#
# How a blob's in-flight transfers are counted when the cluster decides
# whether the blob has enough copies.
#
# Issue 5360: both filters which were supposed to drop a transfer to a node
# which had gone away compared a node name with a collection of Node
# objects, which never matches, so neither had ever dropped anything. A
# transfer row whose node had since been deleted therefore went on counting
# as a pending replica, and the blob was never copied again. The tests here
# use the real shapes on each side of that comparison -- a mesh IP on the
# transfer row, an FQDN on the location -- because a test which gives a node
# only one spelling of its name passes whether or not the code under test
# compares like with like.

from unittest import mock

import fixtures

from shakenfist.config import BaseSettings
from shakenfist.schema.blob_data import BlobData
from shakenfist.schema.object_state import State
from shakenfist.tests import base
from shakenfist import blob


BLOB_UUID = '12345678-1234-4321-8234-123456789012'


class FakeConfig(BaseSettings):
    STORAGE_PATH: str = '/srv/shakenfist'
    NODE_NAME: str = 'sf-1'
    BLOB_REPLICATION_FACTOR: int = 2


def _fake_roster_node(fqdn, ip, in_service=True):
    """A node as the roster iterators yield one.

    The mesh IP matters as much as the FQDN here: a node names itself one
    way in blob locations and another in blob_transfers, and a test which
    gives a node only one of those spellings passes whether or not the code
    under test compares like with like (issue 5360).
    """
    n = mock.MagicMock()
    n.fqdn = fqdn
    n.ip = ip
    n.in_service = in_service
    n.uuid = f'aaaaaaaa-aaaa-4aaa-8aaa-{fqdn[-1] * 12}'
    return n


def _fake_transfer(requesting_node_ip, percentage=50.0):
    t = mock.MagicMock()
    t.requesting_node = requesting_node_ip
    t.percentage = percentage
    return t


class BlobIncompleteHealthyLocationsTestCase(base.ShakenFistTestCase):
    """A transfer only counts while the node receiving it is in service.

    blob_transfers names its client by mesh IP, so the filter has to ask
    about IPs. The original compared an IP with Node objects, which never
    matched, so every transfer -- including one to a node which had been
    deleted -- counted as a pending replica and the blob stayed under
    replicated.
    """

    def setUp(self):
        super().setUp()
        self.useFixture(fixtures.MockPatch(
            'shakenfist.baseobject.get_minimum_object_version',
            return_value=blob.Blob.current_version))
        self.useFixture(fixtures.MockPatch(
            'shakenfist.mariadb.get_state',
            return_value=State(value='created', update_time=1234567890.0)))
        self.blob = blob.Blob(BlobData(
            uuid=BLOB_UUID, modified=1234567890.0,
            fetched_at=1234567890.0, version=blob.Blob.current_version))

    def _healthy(self, transfers, in_service_nodes):
        def _nodes(filters, prefilter=None):
            # Asking for the inactive nodes answers the complement of this
            # question, and stopping and stopped are in neither set.
            self.assertEqual('active', prefilter)
            return [_fake_roster_node(fqdn, ip)
                    for fqdn, ip in in_service_nodes]

        with mock.patch('shakenfist.mariadb.get_blob_transfers_for_blob',
                        return_value=transfers), \
                mock.patch('shakenfist.node.Nodes', side_effect=_nodes):
            return self.blob.incomplete_healthy_locations

    def test_a_transfer_to_a_departed_node_does_not_count(self):
        self.assertEqual(
            [], self._healthy([_fake_transfer('10.0.0.9')],
                              [('sf-1', '10.0.0.1')]))

    def test_a_transfer_to_a_node_in_service_counts(self):
        # Resolved to the node's FQDN as well, which is the spelling the
        # cluster daemon's caller compares against blob locations.
        self.assertEqual(
            [{'node': 'sf-1', 'node_ip': '10.0.0.1', 'percentage': 50.0}],
            self._healthy([_fake_transfer('10.0.0.1')],
                          [('sf-1', '10.0.0.1')]))

    def test_every_transfer_is_examined(self):
        # The roster was previously consumed by the first membership test,
        # so even a working comparison would only have filtered the first
        # transfer in the list.
        self.assertEqual(
            [{'node': 'sf-2', 'node_ip': '10.0.0.2', 'percentage': 50.0}],
            self._healthy(
                [_fake_transfer('10.0.0.9'), _fake_transfer('10.0.0.2'),
                 _fake_transfer('10.0.0.8')],
                [('sf-1', '10.0.0.1'), ('sf-2', '10.0.0.2')]))


class RequestReplicationMixin:
    """The cluster, the roster and the lock request_replication() reads.

    A mixin rather than a base class with tests in it, because a test case
    which inherits from another runs that one's tests a second time and the
    unit suite has a cpu budget.
    """

    def setUp(self):
        super().setUp()
        self.useFixture(fixtures.MockPatch(
            'shakenfist.baseobject.get_minimum_object_version',
            return_value=blob.Blob.current_version))
        self.useFixture(fixtures.MockPatch(
            'shakenfist.mariadb.get_state',
            return_value=State(value='created', update_time=1234567890.0)))
        self.blob = blob.Blob(BlobData(
            uuid=BLOB_UUID, modified=1234567890.0,
            fetched_at=1234567890.0, version=blob.Blob.current_version))

    def _request_replication(self, transfers, cluster=None,
                             locations=None, free_disk=None, allow_excess=0,
                             factor=2, short_roster=None):
        # short_roster, when given, is what the roster reads return instead
        # of the in service nodes, to model a roster read which disagrees
        # with the locations read.
        # cluster is (fqdn, mesh ip, in service) per node, because the
        # roster reads only see the nodes which are in service while
        # Node.from_db() sees them all -- which is the difference a copy on
        # a node that has left the cluster turns on.
        cluster = cluster or [('sf-1', '10.0.0.1', True),
                              ('sf-2', '10.0.0.2', True)]
        roster = [_fake_roster_node(fqdn, ip, in_service)
                  for fqdn, ip, in_service in cluster]
        by_fqdn = {n.fqdn: n for n in roster}
        in_service = [n for n in roster if n.in_service]
        roster_read = in_service if short_roster is None else short_roster
        self.from_db_audit_flags = []

        def fake_from_db(fqdn, suppress_failure_audit=False):
            self.from_db_audit_flags.append((fqdn, suppress_failure_audit))
            return by_fqdn.get(fqdn)

        with mock.patch('shakenfist.blob.config',
                        FakeConfig(BLOB_REPLICATION_FACTOR=factor)), \
                mock.patch('shakenfist.mariadb.get_blob_transfers_for_blob',
                           return_value=transfers), \
                mock.patch('shakenfist.node.Nodes',
                           return_value=roster_read), \
                mock.patch('shakenfist.blob.Nodes',
                           return_value=roster_read), \
                mock.patch('shakenfist.blob.Node.from_db',
                           side_effect=fake_from_db), \
                mock.patch('shakenfist.blob.nodes_by_free_disk_descending',
                           return_value=free_disk or ['sf-2']), \
                mock.patch('shakenfist.blob.nbo_create_and_enqueue') as nbo, \
                mock.patch.object(blob.Blob, 'get_lock_attr'), \
                mock.patch.object(type(self.blob), 'locations',
                                  new_callable=mock.PropertyMock,
                                  return_value=locations or ['sf-1']), \
                mock.patch.object(type(self.blob), 'size',
                                  new_callable=mock.PropertyMock,
                                  return_value=1024):
            self.blob.request_replication(allow_excess=allow_excess)
        return nbo


class RequestReplicationAccountingTestCase(
        RequestReplicationMixin, base.ShakenFistTestCase):
    """request_replication() counts the copies which are going to exist.

    A blob with a copy on one node of a two node cluster and a transfer in
    flight to the other has nowhere left to put a copy, and the method
    gives up. That is the right answer only while the transfer is real: a
    transfer to a node which has gone away leaves the blob one copy short
    with nothing on the way, which is exactly when replication must run.
    The same goes for a completed copy on a node which has left.
    """

    def test_a_transfer_to_a_departed_node_does_not_stop_replication(self):
        nbo = self._request_replication([_fake_transfer('10.0.0.9')])
        nbo.assert_called_once()

    def test_a_live_transfer_still_stops_replication(self):
        # The floor the fix must not break: a transfer which is going to
        # arrive still accounts for the node it is going to, so the blob is
        # not copied to a node which is already receiving it.
        nbo = self._request_replication([_fake_transfer('10.0.0.2')])
        nbo.assert_not_called()

    def test_a_roster_shorter_than_the_copies_gives_up(self):
        # Two in-service copies against a roster read of one node, with a
        # candidate available: == would fall through and enqueue a copy.
        nodes = [('sf-1', '10.0.0.1', True), ('sf-2', '10.0.0.2', True),
                 ('sf-3', '10.0.0.3', True)]
        nbo = self._request_replication(
            [], cluster=nodes, locations=['sf-1', 'sf-2'], factor=3,
            free_disk=['sf-3'],
            short_roster=[_fake_roster_node('sf-1', '10.0.0.1', True)])
        nbo.assert_not_called()

    def test_a_copy_on_a_node_which_has_left_is_not_a_replica(self):
        # Two copies, but one of them is on a node which is no longer in
        # service, so the blob is one real copy short and the third node is
        # where the replacement goes.
        nbo = self._request_replication(
            [],
            cluster=[('sf-1', '10.0.0.1', True), ('sf-2', '10.0.0.2', False),
                     ('sf-3', '10.0.0.3', True)],
            locations=['sf-1', 'sf-2'], free_disk=['sf-3'])
        nbo.assert_called_once()

    def test_a_location_naming_a_node_which_is_gone_is_not_a_replica(self):
        # A node which has been deleted outright, rather than one which is
        # merely out of service: from_db() answers None for it, and the
        # guard has to read that as "no copy here" rather than tripping.
        nbo = self._request_replication(
            [],
            cluster=[('sf-1', '10.0.0.1', True), ('sf-3', '10.0.0.3', True)],
            locations=['sf-1', 'sf-9'], free_disk=['sf-3'])
        nbo.assert_called_once()

        # Looking a gone node up must not file an audit event against it on
        # every maintenance pass, which is what the flag is for. The fetch
        # path passes it for the same reason.
        self.assertEqual(
            [('sf-1', True), ('sf-9', True)],
            [f for f in self.from_db_audit_flags if f[0] in ('sf-1', 'sf-9')])

    def test_a_copy_on_a_node_in_service_is_a_replica(self):
        # The same shape with the second node still in service: two copies
        # is the replication factor, so nothing is asked for. Node.in_service
        # is what decides this, so a state which is in service but not
        # created -- degraded, here -- counts, which is the answer the fetch
        # path and present_nodes already gave.
        nbo = self._request_replication(
            [],
            cluster=[('sf-1', '10.0.0.1', True), ('sf-2', '10.0.0.2', True),
                     ('sf-3', '10.0.0.3', True)],
            locations=['sf-1', 'sf-2'], free_disk=['sf-3'])
        nbo.assert_not_called()


class RequestReplicationTargetArithmeticTestCase(
        RequestReplicationMixin, base.ShakenFistTestCase):
    """How many new copies request_replication() asks for.

    The target is the replication factor, plus whatever excess the caller
    asked for, less the copies which exist and the copies which are on their
    way -- which is what docs/user_guide/artifacts.md promises a user. The
    original added the transfers in flight instead of subtracting them
    (issue 5416), asking for two extra copies of a large blob per transfer
    already running, and the give-up guard hid that on any cluster with no
    more nodes than the replication factor, which is every CI lane. The
    cluster here is therefore three nodes wide so the guard cannot answer
    for the arithmetic.
    """

    THREE_NODES = [('sf-1', '10.0.0.1', True), ('sf-2', '10.0.0.2', True),
                   ('sf-3', '10.0.0.3', True)]

    def _enqueued_nodes(self, nbo):
        # nbo_create_and_enqueue() is called with a node uuid, and the
        # roster fixture derives each from the fqdn's last character.
        return sorted(call.args[0][-1] for call in nbo.call_args_list)

    def test_a_transfer_in_flight_is_not_a_reason_for_another_copy(self):
        # One copy, one copy arriving, and a factor of two: the blob is
        # already going to have what it needs, so nothing is asked for even
        # though there is a node free to take a copy.
        nbo = self._request_replication(
            [_fake_transfer('10.0.0.2')], cluster=self.THREE_NODES,
            locations=['sf-1'], free_disk=['sf-2', 'sf-3'])
        nbo.assert_not_called()

    def test_a_blob_short_of_the_factor_asks_for_the_difference(self):
        # Factor of three with one copy and one arriving leaves exactly one
        # copy to ask for, and it goes to the node which is not already
        # receiving one -- subtracting a transfer from the target and then
        # sending that node the request anyway would leave the blob short.
        nbo = self._request_replication(
            [_fake_transfer('10.0.0.2')], cluster=self.THREE_NODES,
            locations=['sf-1'], free_disk=['sf-2', 'sf-3'], factor=3)
        self.assertEqual(['3'], self._enqueued_nodes(nbo))

    def test_a_transfer_to_a_node_which_has_a_copy_is_not_a_second_copy(self):
        # A transfer whose destination already holds a completed copy, which
        # a stale location row and a refetch can produce. Counting it as a
        # pending replica would leave the blob on one node.
        nbo = self._request_replication(
            [_fake_transfer('10.0.0.1')], cluster=self.THREE_NODES,
            locations=['sf-1'], free_disk=['sf-2', 'sf-3'])
        self.assertEqual(['2'], self._enqueued_nodes(nbo))

    def test_two_transfers_to_one_node_are_one_pending_copy(self):
        # Two rows naming the same destination are one copy on its way, so
        # the blob is still short of a factor of three by one.
        nbo = self._request_replication(
            [_fake_transfer('10.0.0.2'), _fake_transfer('10.0.0.2')],
            cluster=self.THREE_NODES, locations=['sf-1'],
            free_disk=['sf-2', 'sf-3'], factor=3)
        self.assertEqual(['3'], self._enqueued_nodes(nbo))

    def test_excess_asks_for_exactly_the_excess(self):
        # The cluster daemon asks for one extra copy when a blob at the
        # factor sits on a node which is low on disk, so that it has
        # somewhere to move the copy to. One extra means one.
        nbo = self._request_replication(
            [], cluster=self.THREE_NODES, locations=['sf-1', 'sf-2'],
            free_disk=['sf-3'], allow_excess=1)
        self.assertEqual(['3'], self._enqueued_nodes(nbo))

    def test_excess_is_also_reduced_by_a_transfer_in_flight(self):
        # The same request while the second copy is still arriving: the
        # excess copy is the only one outstanding, and the node receiving
        # the second copy is not where it goes.
        nbo = self._request_replication(
            [_fake_transfer('10.0.0.2')], cluster=self.THREE_NODES,
            locations=['sf-1'], free_disk=['sf-2', 'sf-3'], allow_excess=1)
        self.assertEqual(['3'], self._enqueued_nodes(nbo))
