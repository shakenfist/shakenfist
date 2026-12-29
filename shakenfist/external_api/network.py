# Documentation state:
#   - Has metadata calls: yes
#   - OpenAPI complete: yes
#   - Covered in user or operator docs: yes
#   - API reference docs exist: yes
#        - and link to OpenAPI docs: yes
#        - and include examples: yes
#   - Has complete CI coverage:
import ipaddress
from functools import partial

import flask
import validators
from flasgger import swag_from
from shakenfist_utilities import api as sf_api  # noreorder
from shakenfist_utilities import logs  # noreorder

from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist.network import network
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import FLOATING_NETWORK_UUID
from shakenfist.daemons import daemon
from shakenfist.external_api import base as api_base
from shakenfist.external_api import util as api_util
from shakenfist.external_api import validation
from shakenfist.schema.ipam_reservation import ReservationType
from shakenfist.schema.operations.baseclusteroperation \
    import PRIORITY
from shakenfist.schema.operations.net_op \
    import create_and_enqueue as net_create_and_enqueue
from shakenfist.schema.operations.net_op \
    import model_tasks as net_tasks
from shakenfist.schema.operations.net_ip_op \
    import create_and_enqueue as nip_create_and_enqueue
from shakenfist.schema.operations.net_ip_op \
    import model_tasks as nip_tasks
from shakenfist.util.access_tokens import request_namespace
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import general as util_general
from shakenfist.util import network as util_network


LOG, HANDLER = logs.setup(__name__)
daemon.set_log_level(LOG, 'api')


def _delete_network(network_from_db, wait_interfaces=None):
    """Initiate deletion of a network.

    Returns a ``(result, op_type, op_uuid)`` tuple:

    * On success, the network deletion has been enqueued and
      ``op_type`` / ``op_uuid`` identify the cluster operation that
      will perform the work.
    * If ``wait_interfaces`` is truthy the network is also moved to
      ``STATE_DELETE_WAIT`` to stop new interfaces being attached;
      the enqueued op defers itself in the worker until the existing
      interfaces drain, then performs the delete. The REST contract
      guarantees the caller always receives an op handle to poll, even
      on this slow path.
    * On failure (network missing or already deleted), ``result`` is the
      Flask error response to return; ``op_type`` / ``op_uuid`` are
      ``None``.
    """
    # Load network from DB to ensure obtaining correct lock.
    n = network.Network.from_db(network_from_db.uuid)
    log = LOG.with_fields({'network_uuid': network_from_db.uuid})
    if not n:
        log.warning(
            'delete_network: network does not exist')
        return sf_api.error(404, 'network does not exist'), None, None

    if n.state.value == network.Network.STATE_DELETED:
        # Only a deleted network has nothing left to do. This used to ask
        # is_dead(), which is also true of delete_wait (explicitly
        # excepted, because a delete may be retried) and of error -- and
        # an errored network has not released its vxlan, its dnsmasq, its
        # NAT rules or its IPAM reservations, so answering 404 "network is
        # deleted" for one was both untrue and the only delete path it
        # had. That mattered once namespace delete stopped counting an
        # errored network as gone (issue 4863): without this, an errored
        # network could neither be deleted nor have its namespace
        # deleted. error -> deleted is a permitted transition and the
        # teardown checks for each thing before removing it, so running
        # it against a partly built network is exactly what is wanted.
        log.with_fields({'state': n.state.value}).warning('delete_network: network is deleted')
        return sf_api.error(404, 'network is deleted'), None, None

    network_from_db.add_event(EVENT_TYPE_AUDIT, 'delete request from REST API')
    if wait_interfaces:
        # The interfaces still attached belong to instances that are
        # being deleted concurrently. Block new interfaces from being
        # attached by entering DELETE_WAIT; the enqueued op below
        # checks for interfaces at execution time and defers itself
        # until they drain.
        n.state = network.Network.STATE_DELETE_WAIT

    # `network_apply_delete_network_node` is the direct behavioural
    # equivalent of the retired `network_destroy` composite.
    op_type, op_uuid = net_create_and_enqueue(
        n.uuid,
        [net_tasks.network_apply_delete_network_node],
        PRIORITY.user_facing,
        request_id=util_general.get_request_id())
    return None, str(op_type), str(op_uuid)


network_get_example = """{
    "floating_gateway": "192.168.10.16",
    "has_pending_operations": false,
    "last_cluster_operation": {
        "op_type": "net_iface_op",
        "op_uuid": "48a40459-a813-491f-81d6-a68536122e07"
    },
    "metadata": {},
    "name": "example",
    "namespace": "system",
    "netblock": "10.0.0.0/24",
    "provide_dhcp": true,
    "provide_nat": true,
    "provide_dns": false,
    "state": "created",
    "uuid": "1e9222c5-2d11-4ada-b258-ed1838bd774b",
    "version": 4,
    "vxid": 4882442
}"""

network_delete_example = """
{
    "floating_gateway": null,
    "metadata": {},
    "name": "example",
    "namespace": "system",
    "netblock": "10.0.0.0/24",
    "provide_dhcp": true,
    "provide_dns": false,
    "provide_nat": true,
    "state": "deleted",
    "uuid": "d56ae6e4-2592-43cd-b614-2dc7ca04970a",
    "version": 4,
    "vxid": 15408371
}
"""


class NetworkEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Get network information.',
        [('network_ref', 'path', 'uuidorname',
          'The UUID or name of the network.', True),
         ('namespace', 'body', 'namespace',
          api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'Information about a single network.', network_get_example),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def get(self, network_ref=None, network_from_db=None, namespace=None):
        return network_from_db.external_view()

    @swag_from(api_base.swagger_helper(
        'networks', 'Delete a network.',
        [('network_ref', 'path', 'uuidorname',
          'The UUID or name of the network.', True),
         ('namespace', 'body', 'namespace',
          api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)],
        [(202,
          'Deletion has been queued. The response body identifies the cluster '
          'operation that will perform the work; clients should poll the '
          'cluster-operations endpoints to observe completion.', None),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def delete(self, network_ref=None, network_from_db=None, namespace=None):
        if network_ref == str(FLOATING_NETWORK_UUID):
            return sf_api.error(403, 'you cannot delete the floating network')

        # An already-deleted network has nothing left to enqueue, but the
        # client contract is "DELETE returns 202+op-handle and the client
        # polls"; returning a bare ``return`` here produced a
        # 200 ``null`` body that crashed the client on
        # ``handle['op_type']``. ``_delete_network`` itself emits a clean
        # 404 for dead networks (other than DELETE_WAIT, which it lets
        # through), so just delegate.
        err, op_type, op_uuid = _delete_network(
            network_from_db, wait_interfaces=network_from_db.networkinterfaces)
        if err is not None:
            return err

        # This endpoint uses the 202+poll contract: the delete work runs
        # asynchronously via the cluster operation queue, so the response
        # acknowledges receipt and returns the op handle the client can
        # poll.
        resp = flask.jsonify({'op_type': op_type, 'op_uuid': op_uuid})
        resp.status_code = 202
        return resp


networks_get_example = """[
    {
        "name": "sfcbr-7YWeQo4BoqLjASDd",
        "namespace": "sfcbr-7YWeQo4BoqLjASDd",
        "netblock": "10.0.0.0/24",
        "provide_dhcp": true,
        "provide_nat": true,
        "provide_dns": false,
        "state": "created",
        "uuid": "759b742d-6140-475e-9553-ac120b56c1ef",
        "vxlan_id": 0
    },
    ...
]"""


class NetworksEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Get a list of all networks visible to the authenticated namespace.',
        [('all', 'body', 'boolean', 'Include deleted networks.', False)],
        [(200, 'A list of information about visible networks.', networks_get_example)]))
    @api_base.log_token_use
    def get(self, all=False):
        # declared_boolean rather than `if not all:` on the raw body:
        # see test_boolean_sweep.py. A falsy string spelling would
        # otherwise widen the listing to include deleted networks.
        all = validation.declared_boolean(all)

        filters = [partial(baseobject.namespace_filter,
                           request_namespace())]
        prefilter = None
        if not all:
            prefilter = 'active'

        retval = []
        for n in network.Networks(filters, prefilter=prefilter):
            # This forces the network through the external view rehydration
            retval.append(n.external_view())
        return retval

    @swag_from(api_base.swagger_helper(
        'networks', 'Create a network.',
        [
            ('netblock', 'body', 'netblock',
             'A CIDR netblock to use for address allocation on the network.', True),
            ('provide_dhcp', 'body', 'boolean',
             'Whether or not to provide DHCP services on the network. Defaults '
             'to enabled.', False),
            ('provide_nat', 'body', 'boolean',
             'Whether or not to NAT for egress traffic on the network. Defaults '
             'to enabled.', False),
            ('provide_dns', 'body', 'boolean',
             'Whether or not to provide a DNS server with hosts from this '
             'virtual network configured as a domain. Defaults to disabled.',
             False),
            ('name', 'body', 'string', 'The name of the network.', True),
            ('namespace', 'body', 'namespace', 'The namespace to contain the network.', False)
        ],
        [(200, 'Information about a single network.', network_get_example),
         (400, 'The netblock is invalid.', None)]))
    @api_base.requires_namespace_exist_if_specified
    @api_base.log_token_use
    def post(self, netblock=None, provide_dhcp=None, provide_nat=None, name=None,
             namespace=None, provide_dns=None):
        # NOTE(mikal): these defaults must distinguish "the caller omitted
        # the field" (None) from "the caller explicitly asked for False".
        # Using `if not provide_nat` collapses both cases and silently
        # re-enables NAT (and DHCP) when --no-nat / --no-dhcp was requested.
        #
        # These three are the one place in the API where a declared
        # boolean is deliberately *not* read with
        # validation.declared_boolean(), and the reason is the None test
        # immediately below: `declared_boolean(None)` is False, which
        # would turn "the caller omitted the field" into "the caller
        # asked for False" and take DHCP and NAT away from every caller
        # who did not mention them. A string spelling agrees with the
        # published schema anyway, one layer down --
        # `shakenfist/schema/network_data.py` types provide_dhcp,
        # provide_nat and provide_dns as pydantic `bool`, whose lax
        # coercion reads 'off' as False before the value is stored. That
        # is a cross-layer dependency, so it is written here rather than
        # left to be discovered: if those fields are ever retyped, or if
        # a declared_boolean() call is ever added *before* the None
        # tests, test_boolean_sweep.py's three NetworksEndpoint.post
        # rows are what fails.
        if provide_dhcp is None:
            provide_dhcp = True
        if provide_nat is None:
            provide_nat = True
        if provide_dns is None:
            provide_dns = False

        try:
            n = ipaddress.ip_network(netblock)
            if n.num_addresses < 8:
                return sf_api.error(400, 'network is below minimum size of /29')
        except ValueError as e:
            return sf_api.error(
                400, 'cannot parse netblock: %s' % e, suppress_traceback=True)

        if not namespace:
            namespace = request_namespace()

        # If accessing a foreign name namespace, we need to be an admin.
        # This is the ownership predicate asked of a namespace the request
        # named rather than of an object's namespace, but it is the same
        # question -- may the caller act as this namespace -- so it calls
        # the same helper rather than spelling it out again.
        if not api_base.namespace_owns(namespace, request_namespace()):
            return sf_api.error(
                401, 'only admins can create resources in a different namespace')

        # Refuse a netblock which overlaps the floating network. This is a
        # handler guard rather than a schema check (issue 323): whether a
        # netblock overlaps depends on the deployed floating network, which
        # is cluster configuration the compiled schema cannot see. D34 keeps
        # it working under warn/off for the same reason.
        #
        # Below the authorisation check on purpose, unlike the netblock
        # parse above it. The parse is a pure input check and can answer
        # anyone; this reads cluster state and names the floating netblock
        # in its refusal, which a caller with no rights in this namespace
        # has no other way to learn -- the floating network has
        # namespace=None. An unauthorised request must get its 401.
        #
        # network.floating_network() creates the object on first use, so a
        # cluster which has not needed a floating IP yet has the netblock in
        # its configuration but no row to read. Look the object up the way
        # that function does, minus the create -- a guard which brought a
        # network into being as a side effect of validating a request would
        # be a poor trade -- and fall back to the configuration when the row
        # is absent *or* carries no netblock, so the guard also holds before
        # the network node bootstraps. The row wins where both exist:
        # FLOATING_NETWORK can be edited after the network is created, and
        # the row is what floating IPs are actually allocated from.
        fn = network.Network.from_db(FLOATING_NETWORK_UUID, suppress_failure_audit=True)
        floating_netblock = fn.netblock if fn and fn.netblock else config.FLOATING_NETWORK
        if floating_netblock:
            try:
                floating_block = ipaddress.ip_network(floating_netblock)
            except ValueError:
                # A floating netblock we cannot parse is a deployment
                # problem, and refusing every network create until it is
                # fixed would be a worse one. Let the create through -- but
                # say so, because a safety check which turns itself off
                # silently leaves the deployment problem invisible until a
                # real collision finds it.
                LOG.with_fields({'floating_netblock': floating_netblock}).warning(
                    'Cannot parse the floating network netblock; the overlap '
                    'guard is disabled')
                floating_block = None
            if floating_block and n.overlaps(floating_block):
                return sf_api.error(
                    400,
                    'netblock %s overlaps the floating network (%s)'
                    % (n, floating_block),
                    suppress_traceback=True)

        n = network.Network.new(name, namespace, netblock, provide_dhcp,
                                provide_nat, provide_dns=provide_dns)
        n.add_event(EVENT_TYPE_AUDIT, 'create request from REST API')
        return n.external_view()

    @swag_from(api_base.swagger_helper(
        'networks', 'Delete all networks in a namespace.',
        [('confirm', 'body', 'boolean', 'I really mean it.', True),
         ('namespace', 'body', 'namespace',
          'The namespace to delete networks from.', False),
         ('clean_wait', 'body', 'boolean',  'Block until complete.', False)],
        [(202, 'A list of {network_uuid, op_type, op_uuid} entries identifying '
               'the cluster operations that will perform the per-network deletes. '
               'Clients should poll the cluster-operations endpoints to observe '
               'completion.', None),
         (400, 'The confirm parameter is not True or a administrative user has '
               'not specified a namespace.', None)]))
    @api_base.requires_namespace_exist_if_specified
    @api_base.log_token_use
    def delete(self, confirm=False, namespace=None, clean_wait=False):
        """Delete all networks in the namespace.

        Set clean_wait to True to have the system wait until all interfaces are
        deleted from the network. New instances will not be permitted to be
        added to the network.
        """

        if confirm is not True:
            return sf_api.error(400, 'parameter confirm is not set true')

        # declared_boolean rather than the raw body: see
        # test_boolean_sweep.py. `clean_wait` decides whether a network
        # which still has interfaces is deleted anyway, so a falsy
        # string spelling meant deleting a network in use for a caller
        # who had asked not to. `confirm` above is deliberately not
        # read this way -- an identity test on a destructive route
        # refuses every string spelling, which is the safe direction,
        # and the sweep pins that as a decision.
        clean_wait = validation.declared_boolean(clean_wait)

        if request_namespace() == 'system':
            if not isinstance(namespace, str):
                # A client using a system key must specify the namespace. This
                # ensures that deleting all networks in the cluster (by
                # specifying namespace='system') is a deliberate act.
                return sf_api.error(400, 'system user must specify parameter namespace')

        else:
            if namespace and namespace != request_namespace():
                return sf_api.error(401, 'you cannot delete other namespaces')
            namespace = request_namespace()

        networks_del = []
        networks_unable = []
        for n in network.Networks(namespace=namespace, prefilter='active'):
            if not n.networkinterfaces:
                _, op_type, op_uuid = _delete_network(n)
            else:
                if clean_wait:
                    _, op_type, op_uuid = _delete_network(n, n.networkinterfaces)
                else:
                    LOG.with_fields({'network': n}).warning(
                        'Network in use, cannot be deleted by delete-all')
                    networks_unable.append(str(n.uuid))
                    continue

            networks_del.append({
                'network_uuid': str(n.uuid),
                'op_type': op_type,
                'op_uuid': op_uuid,
            })

        if networks_unable:
            return sf_api.error(403, {'deleted': networks_del,
                                      'unable': networks_unable})

        # This endpoint uses the 202+poll contract: each network's delete
        # work runs asynchronously via the cluster operation queue, so the response acknowledges
        # receipt and returns one op handle per network for the client to
        # poll.
        resp = flask.jsonify(networks_del)
        resp.status_code = 202
        return resp


network_events_example = """    [
    ...
    {
        "duration": null,
        "extra": {
            "rx": {
                "bytes": 2146364,
                "dropped": 0,
                "errors": 0,
                "multicast": 0,
                "over_errors": 0,
                "packets": 13127
            },
            "tx": {
                "bytes": 152367092,
                "carrier_errors": 0,
                "collisions": 0,
                "dropped": 0,
                "errors": 0,
                "packets": 96644
            }
        },
        "fqdn": "sf-1",
        "message": "usage",
        "timestamp": 1685229103.9690208,
        "type": "usage"
    },
    ...
]"""


class NetworkEventsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Get network event information.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The UUID or name of the network.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False),
            ('event_type', 'body', 'string', 'The type of event to return.', False),
            ('limit', 'body', 'integer',
             'The number of events to return, defaults to 100 and is '
             'capped at 1000.', False, {'minimum': 1, 'maximum': 1000})
        ],
        [(200, 'Event information about a single network.', network_events_example),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def get(self, network_ref=None, event_type=None, limit=100, network_from_db=None):
        return api_base.object_events_response(
            'network', network_from_db.uuid, limit, event_type)


network_interfaces_example = """{
    "floating": "192.168.10.84",
    "instance_uuid": "fffaa23b-c38b-484b-b58e-22eedc6ba94f",
    "ipv4": "10.0.0.20",
    "macaddr": "02:00:00:19:e4:b4",
    "metadata": {},
    "model": "virtio",
    "network_uuid": "91b88200-ab4c-4ac4-9709-459504d1da0a",
    "order": 0,
    "state": "created",
    "uuid": "24e636b4-b60c-4fcc-89d3-e717667a8c83",
    "version": 3
},
{
    "floating": null,
    "instance_uuid": "1762820a-1e44-41b3-9174-44412481d873",
    "ipv4": "10.0.0.57",
    "macaddr": "02:00:00:4b:dc:5f",
    "metadata": {},
    "model": "virtio",
    "network_uuid": "91b88200-ab4c-4ac4-9709-459504d1da0a",
    "order": 0,
    "state": "created",
    "uuid": "0c790a6e-a4de-4518-84e7-11d1421cd4df",
    "version": 3
}"""


class NetworkInterfacesEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Get network interface information.',
        [('network_ref', 'path', 'uuidorname',
          'The UUID or name of the network.', True),
         ('namespace', 'body', 'namespace',
          api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'The network interfaces on a single network.',
          network_interfaces_example),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def get(self, network_ref=None, network_from_db=None):
        out = []
        for ni in network_from_db.networkinterfaces:
            if not ni:
                continue
            out.append(ni.external_view())
        return out


class NetworkMetadatasEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Fetch metadata for a network.',
        [('network_ref', 'path', 'uuidorname',
          'The network fetch metadata for.', True),
         ('namespace', 'body', 'namespace',
          api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'Artifact metadata, if any.', None),
         (404, 'Artifact not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def get(self, network_ref=None, network_from_db=None):
        return network_from_db.metadata

    @swag_from(api_base.swagger_helper(
        'networks', 'Add metadata for a network.',
        [
            ('network_ref', 'path', 'uuidorname', 'The network to add a key to.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False),
            ('key', 'body', 'string', 'The metadata key to set', True),
            ('value', 'body', 'any',
             'The value of the key. Stored verbatim as any JSON value and never '
             'interpreted by the API.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def post(self, network_ref=None, key=None, value=None, network_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        if not value:
            return sf_api.error(400, 'no value specified')
        network_from_db.add_event(
            EVENT_TYPE_AUDIT, 'set metadata key request from REST API',
            extra={'key': key, 'value': value, 'method': 'post'})
        network_from_db.add_metadata_key(key, value)


class NetworkMetadataEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Update a metadata key for a network.',
        [
            ('network_ref', 'path', 'uuidorname', 'The network to add a key to.', True),
            ('key', 'path', 'string', 'The metadata key to set', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False),
            ('value', 'body', 'any',
             'The value of the key. Stored verbatim as any JSON value and never '
             'interpreted by the API.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def put(self, network_ref=None, key=None, value=None, network_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        if not value:
            return sf_api.error(400, 'no value specified')
        network_from_db.add_event(
            EVENT_TYPE_AUDIT, 'set metadata key request from REST API',
            extra={'key': key, 'value': value, 'method': 'put'})
        network_from_db.add_metadata_key(key, value)

    @swag_from(api_base.swagger_helper(
        'networks', 'Delete a metadata key for a network.',
        [
            ('network_ref', 'path', 'uuidorname', 'The network to remove a key from.', True),
            ('key', 'path', 'string', 'The metadata key to set', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def delete(self, network_ref=None, key=None, network_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        network_from_db.add_event(
            EVENT_TYPE_AUDIT, 'delete metadata key request from REST API',
            extra={'key': key})
        network_from_db.remove_metadata_key(key)


network_ping_example = """{
    "stderr": [
        ""
    ],
    "stdout": [
        "PING 10.0.0.187 (10.0.0.187) 56(84) bytes of data.",
        "64 bytes from 10.0.0.187: icmp_seq=1 ttl=64 time=0.393 ms",
        "64 bytes from 10.0.0.187: icmp_seq=2 ttl=64 time=0.273 ms",
        "64 bytes from 10.0.0.187: icmp_seq=3 ttl=64 time=0.227 ms",
        "64 bytes from 10.0.0.187: icmp_seq=4 ttl=64 time=0.252 ms",
        "64 bytes from 10.0.0.187: icmp_seq=5 ttl=64 time=0.269 ms",
        "64 bytes from 10.0.0.187: icmp_seq=6 ttl=64 time=0.252 ms",
        "64 bytes from 10.0.0.187: icmp_seq=7 ttl=64 time=0.228 ms",
        "64 bytes from 10.0.0.187: icmp_seq=8 ttl=64 time=0.265 ms",
        "64 bytes from 10.0.0.187: icmp_seq=9 ttl=64 time=0.246 ms",
        "64 bytes from 10.0.0.187: icmp_seq=10 ttl=64 time=0.257 ms",
        "",
        "--- 10.0.0.187 ping statistics ---",
        "10 packets transmitted, 10 received, 0% packet loss, time 9213ms",
        "rtt min/avg/max/mdev = 0.227/0.266/0.393/0.044 ms",
        ""
    ]
}"""


class NetworkPingEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Send ICMP ping traffic to an address on a network.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network to send traffic on.', True),
            ('address', 'path', 'string', 'The IPv4 address to ping.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'The stdout and stderr of the ping request.', None),
         (400, 'The IPv4 address is not in the network\'s netblock or is invalid.',
          None),
         (404, 'Network not found.', None),
         (503, 'The network node handling this request has no namespace for '
               'the network, so the ping could not be sent. The network node '
               'plumbs it asynchronously, so this clears without any action '
               'by the caller.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    # NOTE: this is the sole remaining `redirect_to_network_node`
    # site. The ping handler executes `ping` inside the network's
    # namespace, so it genuinely needs to execute on the
    # network node where the network namespace exists. Migrating
    # to a queue-based ping requires op-output infrastructure that does
    # not yet exist -- today the operation queue carries error reports
    # only, not arbitrary command stdout/stderr. See
    # `docs/developer_guide/network_dispatcher.md` for the dispatcher
    # contract this would have to join; the redirect is kept here as a
    # deliberate tactical exception,
    # having been removed from the other three sites.
    @api_base.redirect_to_network_node
    @api_base.requires_network_active
    @api_base.log_token_use
    def get(self, network_ref=None, address=None, network_from_db=None):
        try:
            ipaddress.ip_address(address)
        except ValueError:
            return sf_api.error(400, 'invalid address',
                                suppress_traceback=True)

        if not network_from_db.ipam.is_in_range(address):
            return sf_api.error(400, 'ping request for address outside network block')

        network_from_db.add_event(
            EVENT_TYPE_AUDIT, 'ping request from REST API')

        # The namespace is plumbed by the network node's own worker, and
        # `requires_network_active` above only asks the database whether the
        # network is created. A node which has just taken the network node
        # role over, or whose namespace was torn down under it, therefore
        # answers for a network which is active in the database with nothing
        # to exec into, and exits 0 and 1 -- ping's own "replies" and "no
        # replies" -- are the only exits that tolerance covers (#5472).
        #
        # The guard sits where the exception is raised rather than on an
        # os.path.exists() pre-check, because the namespace can also go away
        # between such a check and the exec; this is DnsMasq.remove_lease's
        # reasoning (#4921). A ping which failed for any other reason still
        # raises, and still becomes a 500, because that is a fault rather
        # than a node which cannot answer yet.
        try:
            out, err = util_concurrency.execute(
                'ping -c 10 %s' % address, netns=network_from_db.uuid,
                check_exit_code=[0, 1])
        except exceptions.ProcessExecutionError as e:
            if e.exit_code != util_network.NETNS_MISSING_EXIT_CODE:
                raise

            network_from_db.add_event(
                EVENT_TYPE_AUDIT,
                'ping request abandoned, the network node has no namespace '
                'for this network')
            LOG.with_fields({
                'network': network_from_db.uuid,
                'node': config.NODE_NAME
            }).info('Ping refused, the network namespace is absent here')
            return api_base.retryable_error(
                503, 'the network is not plumbed on the network node which '
                'handled this request, please retry')

        return {
            'stdout': out.split('\n'),
            'stderr': err.split('\n')
        }


network_allocations_example = ''


class NetworkAddressesEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Return information about the address reservations in a network.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network to return address allocation information about.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'Address allocations', network_allocations_example),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def get(self, network_ref=None, network_from_db=None):
        out = []
        for addr in network_from_db.ipam.in_use:
            reservation = network_from_db.ipam.get_reservation(addr)
            if reservation:
                out.append(reservation.model_dump(mode='json'))
        return out


# The longest comment a manual reservation may carry. See the bound's
# enforcement in NetworkAddressEndpoint.post for why it is not on the
# IPAMReservation model.
MAX_RESERVATION_COMMENT = 255


class NetworkAddressEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Reserve a specific address in a network.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network to reserve the address in.', True),
            ('address', 'path', 'string', 'The IPv4 address to reserve.', True),
            ('comment', 'body', 'string',
             'A note describing what the address is reserved for. At most '
             '%d characters.' % MAX_RESERVATION_COMMENT, False),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'The reservation which was created.', None),
         (400, 'The IPv4 address is not in the network\'s netblock or is '
          'invalid, or the comment is too long.',
          None),
         (409, 'That address is already in use.', None),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.requires_network_not_dead
    @api_base.log_token_use
    def post(self, network_ref=None, address=None, network_from_db=None,
             comment=None):
        try:
            ipaddress.ip_address(address)
        except ValueError:
            return sf_api.error(400, 'invalid address',
                                suppress_traceback=True)

        if not network_from_db.ipam.is_in_range(address):
            return sf_api.error(
                400, 'reservation request for address outside network block')

        # The comment is stored in a TEXT column and copied into two
        # events, so an unbounded one is an unbounded write to the event
        # log as well as to the reservation row -- once per address in
        # the caller's netblock. Bounded here rather than on
        # IPAMReservation, because that model is also how reservations
        # already in the database are read back and a bound there would
        # turn an old long comment into a read failure. 255 characters
        # matches the namespace metadata key bound in auth.py.
        if comment and len(comment) > MAX_RESERVATION_COMMENT:
            return sf_api.error(
                400, 'comment is longer than %d characters'
                % MAX_RESERVATION_COMMENT)

        # Emitted before the reservation is attempted, the way the route
        # and unroute handlers do it, so a refused attempt to take over an
        # address which is already in use still leaves a trace on the
        # network's event log. That is one of the more interesting things
        # to find in an audit trail, and an event emitted only on success
        # cannot record it.
        network_from_db.add_event(
            EVENT_TYPE_AUDIT, 'address reservation request from REST API',
            extra={'address': address, 'comment': comment})

        # A manual reservation is owned by the network, not by anything the
        # cluster runs. Nothing releases it implicitly, which is the point:
        # the address is being held for something Shaken Fist does not
        # manage, such as a keepalived VIP inside a guest.
        #
        # evict_halo is set because the caller named this address rather
        # than asking for any free one, which is the case the deletion halo
        # exists to be overridden for.
        if not network_from_db.ipam.reserve(
                address, network_from_db.unique_label(),
                ReservationType.MANUAL, comment or '', evict_halo=True):
            return sf_api.error(409, 'address is already in use')

        # The reservation is read back rather than built here so the
        # response is what the database actually holds. A concurrent
        # release between the two calls leaves nothing to return, which is
        # a 409 rather than an AttributeError dressed up as a 500.
        reservation = network_from_db.ipam.get_reservation(address)
        if not reservation:
            return sf_api.error(409, 'address is already in use')
        return reservation.model_dump(mode='json')

    @swag_from(api_base.swagger_helper(
        'networks', 'Release a manually reserved address in a network.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network to release the address in.', True),
            ('address', 'path', 'string', 'The IPv4 address to release.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'The address was released.', None),
         (400, 'The IPv4 address is not in the network\'s netblock or is invalid.',
          None),
         (403, 'That address is not a manual reservation.', None),
         (404, 'Network or reservation not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.requires_network_not_dead
    @api_base.log_token_use
    def delete(self, network_ref=None, address=None, network_from_db=None):
        try:
            ipaddress.ip_address(address)
        except ValueError:
            return sf_api.error(400, 'invalid address',
                                suppress_traceback=True)

        if not network_from_db.ipam.is_in_range(address):
            return sf_api.error(
                400, 'release request for address outside network block')

        # Emitted before anything is looked up or changed, the way the
        # route and unroute handlers do it, so a release refused with a 403
        # (a gateway or an instance's address) or a 404 is recorded too. An
        # event emitted only on success cannot show an attempt to release
        # an address which is still in use, which is the attempt most worth
        # seeing in an audit trail.
        network_from_db.add_event(
            EVENT_TYPE_AUDIT, 'address release request from REST API',
            extra={'address': address})

        reservation = network_from_db.ipam.get_reservation(address)
        if not reservation:
            return sf_api.error(404, 'address is not reserved')

        # Only manual reservations are the caller's to release. Releasing a
        # gateway or an instance's address here would hand it out again
        # while the thing using it was still using it. This read gives the
        # clean 403 below for the common case of an address that is simply
        # not a manual reservation.
        if reservation.reservation_type != ReservationType.MANUAL:
            return sf_api.error(403, 'address is not a manual reservation')

        # The release passes expected_type=MANUAL so the type check and the
        # release are one atomic UPDATE (issue #4261). Without it the read
        # above and the release were two statements: two concurrent DELETEs
        # could both see MANUAL, the first release to the deletion halo, an
        # instance create naming that address evict the halo and take it,
        # and the second release complete against an address an instance now
        # holds. A release that now finds the address no longer manual (gone,
        # or taken by something else) matches zero rows and returns False,
        # which is the 404 below.
        if not network_from_db.ipam.release(
                address, expected_type=ReservationType.MANUAL):
            return sf_api.error(404, 'address is not reserved')


class NetworkRouteAddressEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Route a floating address to this network, with no DNAT.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network route the address to.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'The address that was routed', None),
         (507, 'No floating addresses are available', None),
         (404, 'Network not found.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.requires_network_active
    @api_base.log_token_use
    def post(self, network_ref=None, network_from_db=None):
        try:
            address = api_util.assign_routed_ip(network_from_db)
        except exceptions.CongestedNetwork as e:
            return sf_api.error(507, str(e), suppress_traceback=True)

        network_from_db.add_event(EVENT_TYPE_AUDIT, 'route request from REST API')
        nip_create_and_enqueue(
            network_from_db.uuid,
            address,
            [nip_tasks.route_address],
            priority=PRIORITY.user_facing,
            request_id=util_general.get_request_id()
        )
        return address


class NetworkUnrouteAddressEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Remove routing for a floating address to this network.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network route the address to.', True),
            ('address', 'path', 'string', 'The address to remove routing for', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'The address that was routed', None),
         (403, 'That address is not routed by this network.', None),
         (404, 'That address is not routed.', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.requires_network_active
    @api_base.log_token_use
    def delete(self, network_ref=None, network_from_db=None, address=None):
        fn = network.floating_network()
        reservation = fn.ipam.get_reservation(address)
        if not reservation:
            return sf_api.error(404, 'address not routed')
        # Compare with str(user_uuid) since unique_label() returns a string UUID
        res_label = (reservation.user_type, str(reservation.user_uuid) if reservation.user_uuid else None)
        if res_label != network_from_db.unique_label():
            return sf_api.error(403, 'address not routed by this network')

        network_from_db.add_event(EVENT_TYPE_AUDIT, 'unroute request from REST API')
        nip_create_and_enqueue(
            network_from_db.uuid,
            address,
            [nip_tasks.unroute_address],
            priority=PRIORITY.user_facing,
            request_id=util_general.get_request_id()
        )

        # The job above only tears down the host side route. Release the
        # IPAM reservation here, mirroring the defloat path; otherwise the
        # address never returns to the floating pool until the network is
        # deleted (issue 4114).
        api_util.release_routed_ip(address)


class NetworkDNSAddressEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Add a custom DNS entry for this network.',
        [
            ('network_ref', 'path', 'uuidorname',
             ('The network to add a DNS record for, which must have provide_dns '
              'enabled.'),
             True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False),
            ('name', 'body', 'string', 'The DNS entry', True),
            ('value', 'body', 'ipv4',
             'The IP address the DNS entry resolves to', True)
        ],
        [(200, 'DNS entry created', None),
         (400, 'Network does not have provide_dns enabled', None),
         (404, 'Network not found.', None),
         (406, 'The provided DNS entry is invalid', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.requires_network_active
    @api_base.log_token_use
    def post(self, network_ref=None, network_from_db=None, name=None, value=None):
        if not network_from_db.provide_dns:
            return sf_api.error(406, 'network does not provide DNS')

        valid_hostname = validators.hostname(
            name, skip_ipv4_addr=True, skip_ipv6_addr=True, may_have_port=False)
        if not valid_hostname:
            return sf_api.error(406, 'invalid DNS name')

        # The value is stored on the network's hosteddns attribute and
        # rendered raw into the addn-hosts file this network's dnsmasq
        # serves, through a template with autoescape off, so a value
        # carrying whitespace injects extra host entries into that file
        # (issue 4248). The schema's ipv4 declaration refuses it at
        # enforce, but API_VALIDATION_MODE=warn and off are the
        # operator's rollback (decision D42) and must not hand back the
        # injection, so this guard holds at every mode. ip_address()
        # rather than IPv4Address, mirroring the declaration's
        # validator: a hosts file takes an IPv6 address perfectly well.
        # The isinstance arm matters because ip_address() also accepts
        # an integer, and only a string was ever a hosts file entry.
        if not isinstance(value, str):
            return sf_api.error(406, 'invalid DNS value')
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return sf_api.error(406, 'invalid DNS value',
                                suppress_traceback=True)

        op = network_from_db.update_dns_entry(name, value)
        if op is not None:
            op.raise_for_error()

    @swag_from(api_base.swagger_helper(
        'networks', 'Remove a custom DNS entry for this network.',
        [
            ('network_ref', 'path', 'uuidorname',
             'The network route the address to.', True),
            ('namespace', 'body', 'namespace',
             api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False),
            ('name', 'body', 'string', 'The DNS entry', True)
        ],
        [(200, 'DNS entry removed', None),
         (400, 'Network does not have provide_dns enabled or name not found', None),
         (404, 'Network not found.', None),
         (406, 'The provided DNS entry is invalid', None)]))
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.requires_network_active
    @api_base.log_token_use
    def delete(self, network_ref=None, network_from_db=None, name=None):
        if not network_from_db.provide_dns:
            return sf_api.error(406, 'network does not provide DNS')

        valid_hostname = validators.hostname(
            name, skip_ipv4_addr=True, skip_ipv6_addr=True, may_have_port=False)
        if not valid_hostname:
            return sf_api.error(406, 'invalid DNS name')

        op = network_from_db.remove_dns_entry(name)
        if op is not None:
            op.raise_for_error()


network_outstanding_operations_example = """[
    {
        "network_uuid": "7c822e61-a5cc-45ed-9ffa-086568aa7ade",
        "observational": false,
        "operation_type": "net_op",
        "state": "complete",
        "tasks": [
            "network_deploy"
        ],
        "uuid": "22b757ae-41d1-456b-84a4-edca694ceb6d"
    }
]"""


# Declared once and read twice, as InstanceOutstandingOperationsEndpoint's
# are (issue 4098).
#
# NOTE(mikal): note that arguments from URL routes (object uuid for
# example) are not included in the webargs schema because webargs
# doesn't appear to know how to find them. use_declared_args() takes
# the query-located declarations for the same reason.
NETWORK_OUTSTANDING_OPERATIONS_PARAMETERS = [
    ('network_ref', 'path', 'uuidorname',
     'The UUID or name of the network.', True),
    ('namespace', 'body', 'namespace',
     api_base.NETWORK_REF_NAMESPACE_DESCRIPTION, False),
    ('all', 'query', 'boolean',
     api_base.CLUSTER_OPERATIONS_ALL_DESCRIPTION, False)
]


class NetworkOutstandingOperationsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'networks', 'Get the outstanding cluster operations for a network.',
        NETWORK_OUTSTANDING_OPERATIONS_PARAMETERS,
        [(
            200,
            'The cluster operations targeting this network, newest first.',
            network_outstanding_operations_example),
         (404, 'Network not found.', None)]))
    @api_base.use_declared_args(
        NETWORK_OUTSTANDING_OPERATIONS_PARAMETERS, {'all': False},
        location='json_or_query')
    @api_base.arg_is_network_ref
    @api_base.requires_network_ownership
    @api_base.log_token_use
    def get(self, network_ref=None, all=False, network_from_db=None):
        return network_from_db.cluster_operation_views(outstanding_only=(not all))
