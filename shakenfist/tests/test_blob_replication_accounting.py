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


class RequestReplicationAccountingTestCase(base.ShakenFistTestCase):
    """request_replication() counts the copies which are going to exist.

    A blob with a copy on one node of a two node cluster and a transfer in
    flight to the other has nowhere left to put a copy, and the method
    gives up. That is the right answer only while the transfer is real: a
    transfer to a node which has gone away leaves the blob one copy short
    with nothing on the way, which is exactly when replication must run.
    The same goes for a completed copy on a node which has left.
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
                             locations=None, free_disk=None):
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
        self.from_db_audit_flags = []

        def fake_from_db(fqdn, suppress_failure_audit=False):
            self.from_db_audit_flags.append((fqdn, suppress_failure_audit))
            return by_fqdn.get(fqdn)

        with mock.patch('shakenfist.blob.config',
                        FakeConfig(BLOB_REPLICATION_FACTOR=2)), \
                mock.patch('shakenfist.mariadb.get_blob_transfers_for_blob',
                           return_value=transfers), \
                mock.patch('shakenfist.node.Nodes',
                           return_value=in_service), \
                mock.patch('shakenfist.blob.Nodes',
                           return_value=in_service), \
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
            self.blob.request_replication()
        return nbo

    def test_a_transfer_to_a_departed_node_does_not_stop_replication(self):
        nbo = self._request_replication([_fake_transfer('10.0.0.9')])
        nbo.assert_called_once()

    def test_a_live_transfer_still_stops_replication(self):
        # The floor the fix must not break: a transfer which is going to
        # arrive still accounts for the node it is going to, so the blob is
        # not copied to a node which is already receiving it.
        nbo = self._request_replication([_fake_transfer('10.0.0.2')])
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
