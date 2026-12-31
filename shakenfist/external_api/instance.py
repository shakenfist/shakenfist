# Documentation state:
#   - Has metadata calls: yes
#   - OpenAPI complete: yes
#   - Covered in user or operator docs: yes
#   - API reference docs exist:
#        - and link to OpenAPI docs: yes
#        - and include examples: yes
#   - Has complete CI coverage:
import ipaddress
import json
import os
import uuid
from functools import partial

import flask
import marshmallow
import validators
from flasgger import swag_from
from shakenfist_utilities import api as sf_api  # noreorder
from shakenfist_utilities import logs  # noreorder

from shakenfist import baseobject
from shakenfist.schema.operations.baseclusteroperation import dependency
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations.net_op \
    import create_and_enqueue as net_create_and_enqueue
from shakenfist.schema.operations.net_op \
    import model_tasks as net_tasks
from shakenfist.schema.operations.node_aop_op \
    import create_and_enqueue as na_create_and_enqueue
from shakenfist.schema.operations.node_aop_op \
    import model_tasks as na_tasks
from shakenfist.schema.operations.node_inst_net_iface_op \
    import create_and_enqueue as niio_create_and_enqueue
from shakenfist.schema.operations.node_inst_net_iface_op \
    import model_tasks as niio_tasks
from shakenfist.schema.operations.node_inst_netdesc_op \
    import create_and_enqueue as nino_create_and_enqueue
from shakenfist.schema.operations.node_inst_netdesc_op \
    import model_tasks as nino_tasks
from shakenfist import constants
from shakenfist import exceptions
from shakenfist import images
from shakenfist import instance
from shakenfist.network import network as sfnet
from shakenfist.schema.ipam_reservation import ReservationType
from shakenfist import scheduler
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.artifact import Artifact
from shakenfist.artifact import ARTIFACT_URL
from shakenfist.artifact import BLOB_URL
from shakenfist.artifact import LABEL_URL
from shakenfist.artifact import SNAPSHOT_URL
from shakenfist.artifact import UPLOAD_URL
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.blob import Blob
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.daemons import daemon
from shakenfist.external_api import agentoperation as api_agentoperation
from shakenfist.external_api import base as api_base
from shakenfist.external_api import util as api_util
from shakenfist.external_api import validation
from shakenfist.namespace import namespace_is_trusted
from shakenfist import namespace_claim
from shakenfist.network.interface import NetworkInterface
from shakenfist.node import Node
from shakenfist.util.access_tokens import request_namespace
from shakenfist.util import filemode as util_filemode
from shakenfist.util import general as util_general
from shakenfist.util import keymap as util_keymap
from shakenfist.util import network as util_network
from shakenfist.util import vdi_tokens


LOG, HANDLER = logs.setup(__name__)
daemon.set_log_level(LOG, 'api')


SCHEDULER = None


# Published verbatim in five parameter declarations across the three
# endpoints which create agent operations. They name an operator
# settable default, so a copy left behind would publish a number the
# server no longer uses.
DEADLINE_SECONDS_DESCRIPTION = (
    'How many seconds after this request is received the operation '
    'may continue to be dispatched or execute. Queue time and any '
    'preflight work count against it. 0 means no wall-clock '
    'deadline at all, although an operation whose progress timeout '
    'is also disabled -- which includes every agent/execute -- is '
    'still expired AGENT_OPERATION_MAX_DEADLINE seconds after it '
    'last changed state. The published maximum is that same '
    'operator ceiling, 86400 seconds unless changed. Omitting this '
    'applies the server default, AGENT_OPERATION_DEFAULT_DEADLINE, '
    'which is 600 seconds unless the operator has changed it.')

PROGRESS_TIMEOUT_SECONDS_DESCRIPTION = (
    'How many seconds without forward progress are fatal to this '
    'operation. 0 disables the progress timeout. The published '
    'maximum is the operator ceiling AGENT_OPERATION_MAX_DEADLINE, '
    '86400 seconds unless changed. Omitting this applies the server '
    'default, AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT, which is 30 '
    'seconds unless the operator has changed it.')

DEPENDS_ON_DESCRIPTION = (
    'Agent operations this one declares a fate-sharing dependency on. Each '
    'edge names an operation which must already exist, in a namespace this '
    'caller can read, and may ask for a settle delay once that operation '
    'finishes. depends_on is the stronger of the two declarations: it says '
    'this operation has no reason to run if the one it names did not '
    'succeed. At most %d edges, because each one is looked up before the '
    'operation is created.' % api_base.MAX_AGENT_DEPENDENCIES)

RUNS_AFTER_DESCRIPTION = (
    'Agent operations this one declares an ordering dependency on. The edges '
    'take the same form as depends_on and differ only in strength: '
    'runs_after says "not before", and says nothing about whether this '
    'operation still makes sense if the one it names failed. The same limit '
    'of %d edges applies.' % api_base.MAX_AGENT_DEPENDENCIES)


instance_get_example = """{
    "agent_start_time": null,
    "agent_state": null,
    "agent_system_boot_time": null,
    "configdrive": "openstack-disk",
    "console_port": null,
    "cpus": 1,
    "disk_spec": [
        {
            "base": "debian:11",
            "bus": null,
            "size": 20,
            "type": "disk"
        }
    ],
    "disks": [],
    "error_message": null,
    "has_pending_operations": false,
    "interfaces": [],
    "last_cluster_operation": {
        "op_type": "node_inst_snap_op",
        "op_uuid": "78d4c3dc-1c1d-4870-bac4-b397cfe79884"
    },
    "machine_type": "pc",
    "memory": 1024,
    "metadata": {},
    "name": "example",
    "namespace": "system",
    "node": "sf-3",
    "nvram_template": null,
    "power_state": "initial",
    "secure_boot": false,
    "side_channels": [
        "sf-agent2"
    ],
    "ssh_key": null,
    "state": "preflight",
    "uefi": false,
    "user_data": null,
    "uuid": "d51aa352-368c-484c-9e4c-4542927b4277",
    "vdi_port": null,
    "vdi_tls_port": null,
    "version": 12,
    "video": {
        "memory": 16384,
        "model": "cirrus",
        "vdi": "spice"
    },
    "references_to": {},
    "references_from": {
        "disk": [
            {
                "source_object_type": "instance",
                "source_uuid": "d51aa352-368c-484c-9e4c-4542927b4277",
                "relationship": "disk",
                "relationship_value": "0",
                "target_object_type": "blob",
                "target_uuid": "5117f778-b214-4184-8358-f2c7376b76db",
                "created": 1683995934.357137,
                "last_active": 1684054381.217045
            }
        ]
    }
}"""


instance_get_example_deleted = """{
    "agent_start_time": null,
    "agent_state": "not ready (instance powered off)",
    "agent_system_boot_time": null,
    "configdrive": "openstack-disk",
    "console_port": null,
    "cpus": 1,
    "disk_spec": [
        {
            "base": "debian:11",
            "bus": null,
            "size": 20,
            "type": "disk"
        }
    ],
    "disks": [
        {
            "blob_uuid": "5117f778-b214-4184-8358-f2c7376b76db",
            "bus": "virtio",
            "device": "vda",
            "size": 20,
            "snapshot_ignores": false
        },
        {
            "blob_uuid": null,
            "bus": "virtio",
            "device": "vdb",
            "size": null,
            "snapshot_ignores": true
        }
    ],
    "error_message": null,
    "interfaces": [],
    "machine_type": "pc",
    "memory": 1024,
    "metadata": {},
    "name": "example",
    "namespace": "system",
    "node": "sf-3",
    "nvram_template": null,
    "power_state": "off",
    "secure_boot": false,
    "side_channels": [
        "sf-agent2"
    ],
    "ssh_key": null,
    "state": "deleted",
    "uefi": false,
    "user_data": null,
    "uuid": "d51aa352-368c-484c-9e4c-4542927b4277",
    "vdi_port": null,
    "vdi_tls_port": null,
    "version": 12,
    "video": {
        "memory": 16384,
        "model": "cirrus",
        "vdi": "spice"
    },
    "references_to": {},
    "references_from": {
        "disk": [
            {
                "source_object_type": "instance",
                "source_uuid": "d51aa352-368c-484c-9e4c-4542927b4277",
                "relationship": "disk",
                "relationship_value": "0",
                "target_object_type": "blob",
                "target_uuid": "5117f778-b214-4184-8358-f2c7376b76db",
                "created": 1683995934.357137,
                "last_active": 1684054381.217045
            }
        ]
    }
}"""


# A scheduling refusal marked transient (D28/D29 of
# PLAN-transient-capacity-refusals-phase-04-retry-after.md). The
# `Retry-After` header the same response carries has no place in this
# tuple format (D32), so it is named in the response description
# instead; this sample publishes the body shape machine-readably.
# `stage` here is a scheduler filter name -- it is `capacity_guard`
# instead when every candidate was refused by the capacity guard
# rather than by a filter. `transient` is true only for a stage a
# retry can actually clear (api_base.TRANSIENT_CAPACITY_STAGES); this
# sample shows one, since that is the case a client acts on.
instance_post_507_example = """{
    "error": "No nodes remaining at scheduling stage sufficient_idle_cpu",
    "status": 507,
    "stage": "sufficient_idle_cpu",
    "transient": true
}"""


# The refusal that is not about the cluster being full: the namespace
# has used the capacity its own claim declared. `claim` names the claim
# to grow and `dimensions` says by how much, and both are what make the
# response actionable by the person who owns the namespace rather than
# the person who owns the cluster. `dimensions` is sometimes empty --
# the claim can be deleted between the refusal and the read-back which
# produces these figures -- so a client reads it as "detail, if any"
# rather than as a required field. There is no `Retry-After` on this
# response at all, which is the point of `transient` being false here:
# no wait returns quota the namespace is itself holding.
#
# Each entry carries the figures api_base.PUBLISHED_DIMENSION_FIELDS
# publishes, in that order, because this example is the published half
# of the contract and a reader generating a client from it has nothing
# else to read. A sample which drifted from the builder would be worse
# than no sample, so test_openapi_spec.py holds the entry's keys to
# that tuple and checks its arithmetic rather than eyeballing it.
#
# The error line is spliced rather than written out whole because a real
# one does not fit in a source line: it names a uuid and then says what
# to do about it.
instance_post_403_example = (
    '{\n'
    '    "error": "namespace capacity claim '
    '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21 cannot admit this instance: it '
    'is over on cpus by 2. Grow the claim or delete instances in this '
    'namespace.",'
    """
    "status": 403,
    "stage": "capacity_claim",
    "transient": false,
    "claim": "9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21",
    "dimensions": [
        {
            "dimension": "cpus",
            "limit": 16.0,
            "used": 15.0,
            "requested": 3.0,
            "shortfall": 2.0
        }
    ]
}""")


class InstanceEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Get instance information.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'Information about a single instance.', instance_get_example),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def get(self, instance_ref=None, instance_from_db=None, namespace=None):
        return instance_from_db.external_view()

    @swag_from(api_base.swagger_helper(
        'instances', 'Delete an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'Information about the instance post delete.',
          instance_get_example_deleted),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def delete(self, instance_ref=None, instance_from_db=None, namespace=None):
        # Check if instance has already been deleted
        if instance_from_db.state.value == dbo.STATE_DELETED:
            return sf_api.error(404, 'instance not found')

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'delete request from REST API')
        instance_from_db.enqueue_delete()

        # Return UUID in case API call was made using object name
        return instance_from_db.external_view()


def _artifact_unusable_reason(a):
    """Why this request may not use this artifact, or None if it may.

    Split out of _artifact_safety_checks so there is a way to ask the
    question without answering it. Most callers here are refusing the
    request when the answer is no, and want the error response and the
    log line that go with a refusal. The disk.base fall-through is not:
    a foreign artifact it cannot use is a reason to fetch its own copy,
    so building a 404 nobody will ever be sent -- and emitting
    'Returning API error' for a request about to succeed -- would put a
    refusal in the log of a request that created an instance.

    Returns a (log message, API message) pair rather than one string,
    because those deliberately differ: an artifact somebody may not see
    is logged as not visible and reported as not found, so the refusal
    is diagnosable by an operator without being an oracle to a caller.
    """
    if not a:
        return ('Artifact not found', 'artifact not found')
    if a.state.value != Artifact.STATE_CREATED:
        return ('Artifact not in ready state',
                'artifact not ready (state=%s)' % a.state.value)

    if namespace_is_trusted(a.namespace, request_namespace()):
        return None
    if a.shared:
        return None

    return ('Artifact not owned or trusted by requestor and not shared',
            'artifact not found')


def _artifact_safety_checks(a, instance_uuid=None):
    reason = _artifact_unusable_reason(a)
    if not reason:
        return

    log = LOG
    if a:
        log = log.with_fields({'artifact': a})
    if instance_uuid:
        log = log.with_fields({'instance': instance_uuid})

    log.info(reason[0])
    return sf_api.error(404, reason[1])


def _label_shorthand_url(label, namespace):
    """The artifact URL a `label:<name>` shorthand names.

    `namespace` here is the namespace the instance is being created in,
    which is not always the caller's own: `system`, or any namespace the
    target trusts, may create an instance somewhere else. This used to
    build the URL from request_namespace() while the resolution it feeds
    was scoped to the target namespace, so the URL named one namespace
    and the visibility predicate was evaluated against another. A
    `system` caller creating an instance in `tenant` looked for
    `sf://label/system/<name>` inside `tenant`, and because
    Artifact.from_url() does not create, that answered 404 rather than
    either namespace's label (issue 4830).

    The shorthand means a label in the namespace the instance will live
    in. That is the half which makes the two agree without narrowing
    anything: every other artifact form this handler resolves is already
    scoped to the target namespace, and the shorthand is the only one
    which had to invent a namespace rather than being told one. A caller
    which means some other namespace's label still says so in full, as
    `sf://label/<namespace>/<name>`, which resolves by visibility and so
    has to be shared with or trusted by the target namespace.
    """
    return f'{LABEL_URL}{namespace}/{label}'


def _diskspec_value_absent(diskspec, key):
    """Is this diskspec key effectively not supplied?

    util_general.noneish() is the idiom for that question -- None, the
    empty string and the literal string 'none' all mean "not supplied"
    here, and the shipped CLI and the ansible collection both send an
    explicit null for size and for base on ordinary requests. It
    lowercases whatever it is handed though, so a truthy non-string
    (a size of 20, or the dict a confused caller sends) is an
    AttributeError there rather than an answer. Anything truthy which
    is not a string is supplied by definition, so it never needs
    asking.
    """
    value = diskspec.get(key)
    if value and not isinstance(value, str):
        return False
    return util_general.noneish(value)


# What a disk base may be, named by the refusal of one which can never
# be fetched. Built from the same prefix constants the dispatch in the
# handler uses, so a renamed prefix cannot leave the message behind
# describing an API we no longer have.
SUPPORTED_DISK_BASE_FORMS = (
    'an http or https URL, an image shortcut such as "debian:12", '
    'label:<name>, %s<uuid>, %s<uuid>, %s<namespace>/<name>, %s<uuid>, or '
    '%s<namespace>/<name>'
    % (ARTIFACT_URL, BLOB_URL, LABEL_URL, SNAPSHOT_URL, UPLOAD_URL))


def _unfetchable_base_message(disk_base):
    """Tell a caller why this base is not a base, and what one looks like.

    The hint is worth the three lines because a bare artifact uuid is
    the mistake which prompted this guard: it is what every artifact
    listing shows, so pasting one into a disk base is the obvious thing
    to try, and the artifact it names is sitting right there in the
    cluster (issue 4557).
    """
    hint = ''
    if util_general.valid_uuid4(disk_base):
        hint = ' Did you mean %s%s?' % (ARTIFACT_URL, disk_base)
    return ('disk base %s cannot be fetched. A disk base must be %s.%s'
            % (disk_base, SUPPORTED_DISK_BASE_FORMS, hint))


def _netdesc_safety_checks(netdesc, namespace):
    if not isinstance(netdesc, dict):
        return sf_api.error(
            400, 'network specification should contain JSON objects')

    # Absent and null are one fact here, and a presence test was not
    # enough. Network.from_db_by_ref(None, namespace) builds an
    # ObjectFilterCriteria with name=None, which the pushed down SQL
    # reads as *no name filter* rather than as a name of None, so
    # {"network_uuid": null} walked through this guard and came back
    # with an arbitrary active network in the namespace as though the
    # caller had named it (issue #4223, which stays open because the
    # lookup is still wrong for the next caller who reaches it another
    # way). The networkspec schema refuses the null too, but
    # API_VALIDATION_MODE=warn and off are the operator's rollback and
    # must not hand back a newly unguarded API, so the guard stays.
    if netdesc.get('network_uuid') is None:
        return sf_api.error(
            400, 'network specification is missing network_uuid')

    # Check the caller supplied MAC before we go anywhere near the
    # database. A malformed one used to be accepted here, stored on the
    # network interface, and only rejected much later by libvirt when
    # the domain XML was defined -- by which point the instance is
    # mid-create and the error is a long way from the request that
    # caused it. NetworkInterface.new() generates a MAC when the caller
    # does not supply one, and those are always well formed.
    if netdesc.get('macaddress'):
        if not util_network.valid_macaddr(netdesc['macaddress']):
            return sf_api.error(
                400,
                'network specification requests a malformed MAC address')

    # Allow network to be specified by name or UUID (and error early
    # if not found). Scope to the *instance's* namespace, not the
    # caller's — a system admin creating an instance in tenant 'ns1'
    # must resolve 'ns1's network, not whatever same-named network
    # happens to be visible cluster-wide.
    try:
        n = sfnet.Network.from_db_by_ref(netdesc['network_uuid'], namespace)
    except exceptions.MultipleObjects as e:
        return sf_api.error(400, str(e), suppress_traceback=True)

    if not n:
        return sf_api.error(
            404, 'network %s not found' % netdesc['network_uuid'])
    # Stringified because the netdesc is later logged as event 'extra',
    # which must be JSON serialisable (issue 3573).
    netdesc['network_uuid'] = str(n.uuid)

    if netdesc.get('address') and not util_general.noneish(netdesc.get('address')):
        # The requested address must be within the ip range specified
        # for that virtual network, unless it is equivalent to "none".
        if not n.ipam.is_in_range(netdesc['address']):
            return sf_api.error(
                400,
                'network specification requests an address outside the '
                'range of the network')

    if n.state.value != sfnet.Network.STATE_CREATED:
        return sf_api.error(
            406, f'network {n.uuid} is not ready ({n.state.value})')
    if n.namespace != namespace:
        return sf_api.error(404, 'network %s does not exist' % n.uuid)

    return


def _netdesc_allocate_address(inst, netdesc, order, hot_plug=False):
    # ``order`` is the interface's device index, or None to have
    # NetworkInterface.new() allocate one under the UNIQUE constraint
    # which guards it. Create passes an index because the position is
    # the caller's listed order; hot plug passes None.
    #
    # On the create path inst is the half-built instance this request is
    # assembling, so error-deleting it is the cleanup for a refused
    # netdesc. On the hot plug path inst existed before the request and
    # may be running a workload, so a refused plug must leave it exactly
    # as it found it: an address collision error-deleted the target
    # instance (issue 4366). Each refusal below therefore cleans up only
    # what this call itself created when hot_plug is set.
    n = sfnet.Network.from_db(netdesc['network_uuid'])
    if not n:
        if not hot_plug:
            inst.enqueue_delete_due_error(
                'missing network  during IP allocation phase')
        return (
            None,
            sf_api.error(404, f'network {netdesc["network_uuid"]} not found')
        )

    # NOTE(mikal): we now support interfaces with no address on them
    # (thanks OpenStack Kolla), which are special cased here. To not
    # have an address, you use a detailed netdesc and specify
    # address=none.
    #
    # The literal string 'none' (or an empty string), not a JSON null:
    # noneish() reads a null truthily too, so without the is-not-None
    # arm an explicit null walked into this special case and produced
    # an addressless interface, where the published schema and the API
    # reference both promise a null "means not supplied" and allocates
    # a random address exactly as omitting the key does (issue 4252's
    # null-equals-absent differential is what caught it).
    try:
        if (netdesc.get('address') is not None
                and util_general.noneish(netdesc['address'])):
            netdesc['address'] = None
        else:
            if 'address' not in netdesc or not netdesc['address']:
                netdesc['address'] = n.ipam.reserve_random_free_address(
                    inst.unique_label(), ReservationType.INSTANCE, '')
                inst.add_event(
                    EVENT_TYPE_AUDIT, 'allocated ip address', extra=netdesc)
            else:
                # An explicit address may take over a deletion-halo
                # reservation: the halo protects against surprising random
                # reallocation, which is not what a caller asking for this
                # exact address is exposed to. Without this, deleting and
                # immediately recreating an instance at a static address
                # 409s for the whole halo period (issue 4059).
                if not n.ipam.reserve(netdesc['address'], inst.unique_label(),
                                      ReservationType.INSTANCE, '',
                                      evict_halo=True):
                    if not hot_plug:
                        inst.enqueue_delete_due_error(
                            'failed to reserve an IP on network %s'
                            % netdesc['network_uuid'])
                    return None, sf_api.error(
                        409, 'address %s in use' % netdesc['address'])

    except exceptions.CongestedNetwork as e:
        if not hot_plug:
            inst.enqueue_delete_due_error('cannot allocate address: %s' % e)
        return None, sf_api.error(507, str(e), suppress_traceback=True)

    if 'model' not in netdesc or not netdesc['model']:
        netdesc['model'] = 'virtio'

    iface_uuid = str(uuid.uuid4())
    LOG.with_fields({
        'interface': iface_uuid,
        'instance': inst,
        'network': n
    }).with_fields(netdesc).info('Interface allocated')
    try:
        ni = NetworkInterface.new(iface_uuid, netdesc, inst.uuid, order)
    except exceptions.NetworkInterfaceCollision as e:
        # Every attempt lost a UNIQUE constraint: a caller-supplied MAC
        # already in use, or more overlapping plugs racing for this
        # instance's next device index than the retry budget covers. No
        # interface row exists to release the address on its delete, so
        # release it here, on either path. Keyed to this exception
        # rather than to anything new() might raise, because only a
        # refused insert proves there is no row still holding the
        # address; releasing one a row holds hands it to a second guest.
        if netdesc.get('address'):
            n.ipam.release(netdesc['address'],
                           expected_type=ReservationType.INSTANCE)
        if not hot_plug:
            inst.enqueue_delete_due_error(
                'failed to create network interface: %s' % e)
        return None, sf_api.error(
            409, 'network interface could not be created, either its MAC '
                 'address is in use or too many concurrent requests '
                 'competed for its device index: %s' % e,
            suppress_traceback=True)
    except exceptions.DatabaseUnavailable as e:
        # Not a collision, and worth retrying, so not a 409. Whether the
        # row was written is unknown -- a lost reply looks the same as a
        # refused write -- so the address is deliberately not released:
        # a reservation left behind is a leak (issue 4986), but one
        # released under a committed row is a duplicate guest address.
        # The create path's cleanup is itself a database write, so as
        # with a failed placement write it is best-effort on the outage
        # that got us here, and the response names the instance so the
        # caller can delete it once the database returns.
        if not hot_plug:
            try:
                inst.enqueue_delete_due_error(
                    'failed to create network interface: %s' % e)
            except exceptions.DatabaseException as cleanup_error:
                LOG.with_fields({'instance_uuid': inst.uuid}).error(
                    'Could not clean up instance after failed network '
                    f'interface create: {cleanup_error}')
        return None, api_base.retryable_error(
            503, f'network interface for instance {inst.uuid} could not be '
                 f'created, the database could not be reached: {e}')

    try:
        # Not a bare truthiness test on the raw body. The netdesc
        # schema publishes `float` as a boolean, and marshmallow reads
        # 'false', 'no', 'off' and '0' as False -- all non-empty
        # strings, all truthy to Python. So a caller sending
        # {"float": "false"} was told by the specification that the
        # value was a valid boolean meaning False, and had the
        # interface floated anyway. declared_boolean() is the one
        # reading, keyed on marshmallow's own sets so the check and the
        # read cannot drift.
        if validation.declared_boolean(netdesc.get('float')):
            err = api_util.assign_floating_ip(ni)
            if err:
                if hot_plug:
                    # The interface exists and holds its address; deleting
                    # it releases both without touching the instance.
                    ni.delete()
                else:
                    inst.enqueue_delete_due_error(
                        'interface float failed: %s' % err)
                return None, err

    except exceptions.CongestedNetwork as e:
        if hot_plug:
            ni.delete()
        else:
            inst.enqueue_delete_due_error('cannot allocate address: %s' % e)
        return None, sf_api.error(507, str(e), suppress_traceback=True)

    # Include the interface uuid in the network description we
    # pass through to the instance start task.
    netdesc['iface_uuid'] = iface_uuid

    return netdesc, None


instances_get_example = """[
    {
        ...
        "name": "sfcbr-33WgX7tS4nqGtBTO",
        "namespace": "sfcbr-33WgX7tS4nqGtBTO",
        "node": "sf-1",
        ...
        "uuid": "3de4e98a-c234-48eb-8105-cc501ff6f22c",
        ...
    },
    {
        ...
        "name": "foo",
        "namespace": "system",
        "node": "sf-2",
        ...
        "uuid": "5c346d09-1562-4cbf-9800-c1c43192d93c",
        ...
    }
]"""


VALID_SIDE_CHANNELS = ['sf-agent', 'sf-agent2']


def _held_only_denial(denials):
    """The one denial to publish when booked room refused the whole walk.

    The verdict itself -- booked room alone refused every candidate, and
    nothing was genuinely short -- is ``api_base.held_only_walk()``'s,
    and the reasoning behind it is recorded there. This is the placement
    walk's edge: it normalises a refusal per candidate node, keyed by
    node and carrying the stage it failed at along with that node's
    per-dimension figures, into the ``(stage, dimensions)`` pairs the
    verdict is asked of. A booking refusal normalises its own differently
    shaped reply at its own edge, and both reach the one classifier,
    because two copies of this reasoning is how two publishers come to
    disagree about one refusal.

    The fields are read with ``get()`` because an entry here need not be
    a capacity denial at all: a create which named a booking that had
    gone is denied at the database tier's own 'hold' stage and reports
    no figures, and the stage test answers it without reaching for
    dimensions it may not carry.

    Returns the denial to publish, or None if the walk was anything
    else. The denial is returned rather than True, mirroring
    ``instance.claim_only_denial()`` so that a caller which needs the
    figures has them. The 507 published today names only how many
    candidates refused: each node denial's dimensions describe a
    different node, so one candidate's numbers are not a statement about
    the walk.

    The preflight redirect in ``operations/node_inst_netdesc_op.py``
    walks the same candidates and could ask the same question of its own
    denials, but it publishes the guard stage for a booked-only walk,
    exactly as it does for a claim-only one.
    """
    if not denials:
        return None
    walk = list(denials.values())
    if not api_base.held_only_walk(
            [(denial.get('failing_stage'), denial.get('dimensions') or [])
             for denial in walk]):
        return None
    return walk[0]


# The reasons a booking a create named cannot be the booking it
# consumes. Each is a token a client matches on, published in its own
# 'reason' key beside the message rather than folded into the prose --
# the claim refusal's per-dimension detail is prose and a later reader
# now has to unpick it to get at the facts, which is the cost of
# folding paid once already.
#
# Only four, and that is deliberate. There is no 'affinity' token,
# because a refusal which can name the stage the walk dropped the
# booked node at does not need one -- it publishes that stage, and a
# stage a wait clears is published as a capacity refusal rather than as
# a token here at all. What is left for this token is the node gone for
# a reason with no stage to name: the affinity tier narrowing is not a
# filter stage and records nothing against the nodes it sets aside, so
# a token saying 'affinity' would be a guess, and it would be wrong
# every time the node left on queue depth or on its way out of service.
# There is no 'expired' token because the holds of an expired claim are
# released by the reconciler's sweep, so there is no row left to refuse
# and the honest answer is that the booking is not found.
HOLD_CONSUMED = 'consumed'
HOLD_DISPLACED = 'displaced'
HOLD_TOO_SMALL = 'too_small'
HOLD_NODE_NOT_A_CANDIDATE = 'node_not_a_candidate'

HOLD_REFUSAL_MESSAGE = {
    HOLD_CONSUMED: (
        'that capacity hold has already been consumed by an instance'),
    HOLD_DISPLACED: (
        'that capacity hold is booked on no node and defends nothing, so '
        'there is nowhere for it to place this instance'),
    HOLD_TOO_SMALL: (
        'this instance does not fit inside that capacity hold'),
    HOLD_NODE_NOT_A_CANDIDATE: (
        'the node that capacity hold is booked on is not a candidate for '
        'this instance'),
}

# What a booking which cannot be found is answered with, wherever that
# is answered: a hold has no name, so a reference which is not a uuid
# cannot name one either and reads the same way. The message says
# neither whose booking it is nor whether the uuid exists at all, which
# is arg_is_claim_ref()'s reasoning for a claim and the same wording the
# hold release route already answers with.
HOLD_NOT_FOUND_MESSAGE = 'namespace claim hold not found'


def _hold_reference_refusal(hold, shape):
    """Why this booking cannot be consumed by this request, or None.

    Every question here is asked of the booking's own row and the
    request's shape, which is what lets them be asked before anything is
    created. Whether the booked node is a candidate cannot be: candidacy
    is evaluated against the instance's own placement and affinity
    attributes, so it is asked once there is an instance to ask it of.
    """
    cpus, memory_mb, disk_gb = shape
    if hold['instance_uuid']:
        return HOLD_CONSUMED
    if not hold['node_uuid']:
        return HOLD_DISPLACED
    if (cpus > hold['cpus'] or memory_mb > hold['memory_mb']
            or disk_gb > hold['disk_gb']):
        return HOLD_TOO_SMALL
    return None


def _retained_hold_fields(hold):
    """What a refusal says about the booking the request named.

    A caller whose create was refused has a second question after why:
    whether the room it had booked is still booked. It always is --
    nothing on the refusal paths releases or consumes a booking, and the
    tests assert the row is untouched -- so saying so costs a field and
    saves a round trip to find out.

    Only a caller which named a booking is told, and the empty mapping
    for one which did not is the whole of that decision. A create may
    also consume a booking it never named: the placement walk resolves
    whichever of the namespace's bookings fits best, inside
    Instance.place_on_candidates(), and this handler is never told that
    one was involved. Plumbing the identity back up to make the two
    paths look alike would put a second consumer on the walk's return
    value to serve a field a caller who asked about no booking has no
    use for -- what both paths need in order to decide whether to come
    back is the stage and the transience, and both carry those.
    """
    if not hold:
        return {}
    return {'hold': hold, 'hold_retained': True}


def _refusal_with_fields(httpcode, message, extra):
    """sf_api.error(), plus fields of this API's own in the body.

    One place doing the mutation, because two refusals on the create
    path need it and a second copy is how the two bodies come to
    disagree about the shape they share. The body is a superset of
    sf_api.error()'s own -- 'error' and 'status', plus whatever the
    caller adds -- assembled by replacing the response's data for the
    reason capacity_error() records at length: sf_api.error() is
    third-party and pinned, so fields cannot be passed into it, and
    adding them there would give its several hundred other call sites
    keys which only mean something here.

    An empty ``extra`` returns the library's own response untouched
    rather than rebuilding the same two keys from it. That is what a
    refusal of a create which named no booking gets, and it is why this
    function can be put in front of a refusal which only sometimes has
    something to add.
    """
    resp = sf_api.error(httpcode, message, suppress_traceback=True)
    if not extra:
        return resp

    body = dict(extra)
    body.update({
        'error': message,
        'status': httpcode,
    })
    resp.set_data(json.dumps(body))
    return resp


def _hold_read_failure(inst, log, e):
    """The 503 a create answers when it cannot read its namespace's holds.

    A booking is a promise the cluster made to a holder, so neither the
    scheduler's capacity pre-filter nor the placement walk will proceed
    as though there were none -- both raise, and both land here. Written
    once because the two sites must answer identically: they are the
    same outage asked about by two stages of one create, and a caller
    which saw a 503 from one and a 507 from the other would conclude
    something about the cluster that is not true.

    The cleanup is best-effort and the 503 is returned either way, for
    the reason a failed placement write's is: on the outage that got us
    here the cleanup write may fail too, and an instance abandoned in
    'initial' is recoverable where a response that never names its uuid
    is not. Caught at all, rather than left to the 503 decorator every
    handler carries, because that one would abandon this half-built
    instance with no response naming it (issue 4246).
    """
    try:
        inst.enqueue_delete_due_error('placement capacity read failed')
    except exceptions.DatabaseException as cleanup_error:
        log.error(
            'Could not clean up instance after failed capacity '
            f'hold read: {cleanup_error}')
    return api_base.retryable_error(
        503, f'could not read capacity state for instance {inst.uuid}: {e}')


def _hold_refusal(reason, hold=None):
    """A 409 naming why a booking a create asked for cannot be used.

    A 409 because the request conflicts with durable state: for every
    refusal answered here no wait makes that booking usable, so none of
    them is a 507, none is transient and none carries a Retry-After.

    That is now true of a subset of the ways a named booking can fail
    rather than of all of them. The booking which was taken, the one
    booked on no node, the one too small for the request and a node no
    wait will make a candidate are durable conflicts and answered here.
    A booking whose node the placement walk dropped at a stage a wait
    does clear is not: that is a momentary shortage on one node, and the
    create path publishes it as the capacity refusal it is so that a
    client which retries only transient refusals retries it.

    ``hold`` names the booking the request asked for, where the refusal
    is one the caller can tie back to it, and a refusal which names it
    also says it was retained -- see _retained_hold_fields(). A consumed
    refusal cannot honestly claim retention, so it omits the pair. So does
    every refusal answered without a ``hold`` argument, wherever on the
    path that is: today that is every token but node_not_a_candidate,
    including displaced and too_small, whose booking is untouched.

    The body is a superset of sf_api.error()'s own shape -- 'error' and
    'status', plus the token in 'reason' -- for the reason
    _refusal_with_fields() above records.
    """
    message = HOLD_REFUSAL_MESSAGE[reason]
    extra = _retained_hold_fields(hold)
    extra['reason'] = reason
    return _refusal_with_fields(409, message, extra)


class InstancesEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Get all instances visible to the currently '
                     'authenticated namespace.',
        [('all', 'body', 'boolean',
          'If unset or False, only active instances are shown.', False)],
        [(200, 'Information about a single instance.', instances_get_example),
         (404, 'Instance not found.', None)]))
    @api_base.log_token_use
    def get(self, all=False):
        # declared_boolean rather than `if not all:` on the raw body:
        # see test_boolean_sweep.py. A falsy string spelling would
        # otherwise widen the listing to include deleted instances.
        all = validation.declared_boolean(all)

        prefilter = None
        filters = [partial(baseobject.namespace_filter,
                           request_namespace())]
        if not all:
            prefilter = 'active'

        retval = []
        for i in instance.Instances(filters, prefilter=prefilter):
            retval.append(i.external_view())
        return retval

    @swag_from(api_base.swagger_helper(
        'instances', 'Create an instance.',
        [
            ('name', 'body', 'string',
             'The name of the instance, must meet the requirements of DNS RFCs.', True),
            ('cpus', 'body', 'unsignedinteger', 'The number of vCPUs', True),
            ('memory', 'body', 'unsignedinteger',
             'The amount of RAM in MB.', True),
            ('network', 'body', 'arrayofnetworkspec',
             'The networking for this instance, one networkspec per interface. See '
             'https://shakenfist.com/developer_guide/api_reference/instances/#networkspec '
             'for what each key means.', False),
            ('disk', 'body', 'arrayofdiskspec',
             'The disk devices for this instance, one diskspec per disk. See '
             'https://shakenfist.com/developer_guide/api_reference/instances/#diskspec '
             'for what each key means.', True),
            ('ssh_key', 'body', 'string',
             'A ssh public key to add to the default users authorized_keys file '
             'via cloud-init. Requires that both configdrive be enabled, and that '
             'cloud-init be installed on the instance before boot.', False),
            ('user_data', 'body', 'base64',
             'Other user-data to be provided to cloud-init, base64 encoded. '
             'Requires that both configdrive be enabled, and that cloud-init '
             'be installed on the instance before boot.', False),
            ('placed_on', 'body', 'node',
             'The name of a Node to place this instance on.', False),
            ('namespace', 'body', 'namespace',
             'The namespace this instance should be created in, if other than '
             'the currently authenticated namespace.', False),
            ('video', 'body', 'videospec',
             'The video configuration of this instance. See '
             'https://shakenfist.com/developer_guide/api_reference/instances/#videospec '
             'for what each key means.', False),
            ('uefi', 'body', 'boolean',
             'True if you want to boot an instance with UEFI instead of BIOS boot.',
             False),
            ('configdrive', 'body', 'string',
             'A config drive type. Currently "none" and "openstack-disk" are '
             'supported.', False),
            # Deliberately still a bare 'dict' while its neighbours in
            # this body carry element schemas. The keys here are
            # the caller's and the values are uninterpreted:
            # _validate_instance_metadata() below is key dependent --
            # 'tags' must be a list and 'affinity' a dict in one of two
            # recognised shapes -- and every other key may hold any
            # non-empty JSON value at all, which is not a shape a
            # properties block can describe. The survey of the
            # structured declarations left it out for that reason.
            ('metadata', 'body', 'dict',
             'Any metadata to be set for the instance at creation time. See '
             'https://shakenfist.com/developer_guide/api_reference/instances/ for '
             'a discussion of instance metadata.', False),
            ('nvram_template', 'body', 'url',
             'A pointer to a template for the NVRAM image to be used for UEFI boot '
             'configuration. This can either be of the form "label:...label...", '
             'or "sf://blob/...blob.uuid...". A "label:" name means a label in the '
             'namespace the instance is being created in, which is not the '
             'caller\'s own namespace when the request names another. URLs from '
             'the Internet are not currently supported unless fetched separately '
             'with an artifact cache operation.', False),
            ('secure_boot', 'body', 'boolean',
             'True if you would like to boot this instance with secure boot. '
             'Note that secure boot requires that UEFI also be True.', False),
            ('hold', 'body', 'uuid',
             'A capacity hold this namespace has booked, which this '
             'instance consumes: it is placed on the node that hold is '
             'booked on, taking the room the hold reserved there rather '
             'than competing for room with every other placement. The '
             'hold must belong to the active capacity claim of the '
             'namespace the instance is created in, must not already have '
             'been consumed, must still be booked on a node, and must be '
             'at least as large as this instance on every dimension. '
             'Naming a hold places on its node or not at all -- there is '
             'no fallback to another hold or another node. Omitting this '
             'leaves a create to consume whichever of the namespace\'s '
             'holds fits it best, if any.', False),
            ('side_channels', 'body', 'arrayofstring',
             'Either None, or an array of strings listing side channels to '
             'connect to the instance. The only currently supported side channel '
             'is sf-agent, which is required for the Shaken Fist in-guest agent '
             'to function. None will result in you receiving the default set of '
             'side channels (currently just sf-agent, whereas an empty list will'
             'result in no side channels at all).', False)
          ],
        [
            (200, 'Information about a single instance.', instance_get_example),
            (400, 'Instance configuration error such as invalid name of boot '
                'configuration.', None),
            (403, 'The namespace has used the capacity its own claim '
                'declared, and every candidate node refused the instance '
                'for that reason -- the cluster is not full. The body '
                'carries `stage` (`capacity_claim`), `transient` (always '
                'false: no wait returns capacity a namespace is itself '
                'holding, so there is no `Retry-After` on this response), '
                '`claim` (the claim to grow) and `dimensions` (what it is '
                'short by, per dimension). `dimensions` is empty when the '
                'claim could not be read back after refusing, so a client '
                'treats it as detail rather than as a required field. Grow '
                'the claim, or delete instances in the namespace.',
                instance_post_403_example),
            (404, 'Namespace, network, node, blob, snapshot, or label not '
                'found. A `hold` which is not a hold of this namespace\'s '
                'active capacity claim is also not found, and the body '
                'says neither whose hold it is nor whether that UUID '
                'exists at all.', None),
            (406, 'Network not ready.', None),
            (409, 'Network address or MAC address in use, or no node '
                'satisfies a hard affinity constraint. A `hold` which '
                'exists but cannot be used also answers here, and that '
                'body carries a `reason` key naming which: `consumed`, '
                '`displaced` (the hold is booked on no node), '
                '`too_small`, or `node_not_a_candidate`. No wait makes a '
                'hold refused for one of these reasons usable, so none '
                'of them is transient and none carries a `Retry-After`. '
                '`node_not_a_candidate` means the node the hold is '
                'booked on was dropped from this instance\'s candidates '
                'for a reason no wait clears, or for one the scheduler '
                'records no stage against -- the affinity tier narrowing '
                'is the latter. A node dropped by a momentary shortage '
                'is a `507` instead, naming the stage. A '
                '`node_not_a_candidate` body also carries `hold` and '
                '`hold_retained`, because the hold still stands and is '
                'available to another create.', None),
            (503, 'The database could not be reached while recording the '
                'placement or a network interface. The half-built '
                'instance is torn down and the error body names its '
                'uuid.', None),
            (507, 'Unable to allocate resources for the instance. A refusal '
                'from scheduling carries `stage` (the scheduler filter that '
                'refused, `capacity_guard`, `capacity_claim` or '
                '`capacity_held`) and a boolean `transient` in the body. '
                'When `transient` is true the response also carries a '
                '`Retry-After` header naming the number of seconds to wait '
                'before trying again. A refusal no wait can clear -- a '
                'structural filter stage such as `cpu_max_per_instance`, or '
                'a congested network -- is not transient and carries no '
                '`Retry-After`. `capacity_held` is also not transient: every '
                'candidate node had the room, but it is booked by a capacity '
                'claim and no teardown elsewhere returns it. `capacity_claim` '
                'is published as the `403` above, not as a `507`. A request '
                'which named a `hold` and was refused by the scheduling walk '
                'also carries `hold` and `hold_retained`: nothing on this '
                'path releases or consumes a hold, so the room stays '
                'booked for a retry. The `capacity_guard` and '
                '`capacity_held` refusals the admission guard answers '
                'carry neither. '
                'That includes the case where the node the hold is booked on '
                'was dropped from the candidates by a momentary shortage, '
                'which publishes that filter stage and is transient.',
                instance_post_507_example,
                {'headers': [api_base.TRANSIENT_RETRY_AFTER_HEADER]})
         ]))
    @api_base.requires_namespace_exist_if_specified
    @api_base.log_token_use
    def post(self, name=None, cpus=None, memory=None, network=None, disk=None,
             ssh_key=None, user_data=None, placed_on=None, namespace=None,
             video=None, uefi=False, configdrive=None, metadata=None,
             nvram_template=None, secure_boot=False, side_channels=None,
             hold=None):
        # NOTE(mikal): if we cleaned this up to have less business logic in it,
        # then that would also mean that we could reduce the amount of duplicated
        # logic in mock_mariadb.create_instance().
        global SCHEDULER

        instance_uuid = str(uuid.uuid4())

        # There is a wart in the qemu machine type naming. 'pc' is shorthand for
        # "the most recent version of pc-i440fx", whereas 'q35' is shorthand for
        # "the most recent version of pc-q35" you have. We default to i440fx
        # unless you specify secure boot. We could infer the machine type from
        # the use of secure boot in the libvirt template later, but I want to be
        # more explicit in case we want to add other machine types later (microvm
        # for example).
        machine_type = 'pc'

        if not namespace:
            namespace = request_namespace()

        # If accessing a foreign namespace, we need to be an admin
        if not namespace_is_trusted(namespace, request_namespace()):
            return sf_api.error(404, 'namespace not found')

        # What follows is a chain of handler guards, one block per body
        # parameter, run in the order the handler consumes the parameters
        # rather than in the declaration order of the swag_from list above
        # (network is declared before disk; disks are processed first
        # because resolving their artifacts can refuse the request on its
        # own). Every block answers before Instance.new(), so a refused
        # request creates nothing. A guard for a new body key belongs in
        # or beside the block for its parameter, not appended to the end
        # of the chain -- see "Handler guards" in
        # docs/developer_guide/writing_an_endpoint.md.

        # A name has to be a string before anything can ask whether it is a
        # good one. Required-ness is enforced, so at 'enforce' an omitted or
        # null name is refused before the handler runs -- but 'warn' and
        # 'off' are the operator's rollback and hand the handler whatever the
        # caller sent, and both an omitted name and an explicit JSON null
        # arrive here as None. validators.hostname() *returns* a falsy
        # ValidationError for None rather than raising, so without this guard
        # execution reaches `'.' in name` and the interpreter raises
        # TypeError -- which was once answered as a 400 by an `except
        # TypeError` arm handle_authorization_exceptions no longer carries,
        # and is otherwise a recorded 500 for a plain caller mistake.
        #
        # Two messages rather than one, because these are two different
        # mistakes. The refusal below explains the permitted character set,
        # which is the right answer for a name that is a string and a bad
        # one, and says nothing a caller who sent no name at all can act on.
        # The isinstance arm is unreachable while API_VALIDATION_MODE is
        # 'enforce' -- a non-string name is refused as a type mismatch before
        # the handler is entered -- but 'warn' and 'off' are the operator's
        # rollback and hand the handler whatever the caller sent.
        if name is None:
            return sf_api.error(400, 'instance name must be specified')
        if not isinstance(name, str):
            return sf_api.error(400, 'instance name must be a string')

        # Check that the instance name is safe for use as a DNS host name
        valid_hostname = validators.hostname(
            name, skip_ipv4_addr=True, skip_ipv6_addr=True, may_have_port=False)
        contains_domain = '.' in name
        if not valid_hostname or contains_domain or len(name) > 63:
            return sf_api.error(
                400, ('instance name %s is not useable as a DNS and Linux host name. '
                      'That is, less than 63 characters and in the character set: '
                      'a-z, A-Z, 0-9, or hyphen (-).' % name))

        # Not a bare truthiness test on the raw body, for the reason
        # _netdesc_allocate_address gives for `float`: these two are
        # published as booleans, marshmallow reads 'false', 'no', 'off'
        # and '0' as False, and every one of those spellings is a
        # non-empty string Python reads as True. The stored value
        # happened to survive that -- InstanceData's lax pydantic bool
        # coerces the same spellings -- but the guard below did not:
        # {"secure_boot": "false"} was refused for not enabling UEFI,
        # and {"secure_boot": "true", "uefi": "false"} sailed past it
        # to store the exact combination it exists to refuse.
        # declared_boolean() is the one reading, keyed on marshmallow's
        # own sets so the check and the read cannot drift.
        # test_boolean_sweep.py measures every declared boolean this
        # way, so a new one cannot join the class quietly.
        uefi = validation.declared_boolean(uefi)
        secure_boot = validation.declared_boolean(secure_boot)

        # Secure boot requires UEFI
        if secure_boot and not uefi:
            return sf_api.error(400, 'secure boot requires UEFI be enabled')

        if secure_boot:
            machine_type = 'q35'

        # If we are placed, make sure that node exists
        if placed_on:
            n = Node.from_db(placed_on, suppress_failure_audit=True)
            if not n:
                return sf_api.error(
                    404, f'Specified node {placed_on} does not exist')
            # Normalize to UUID so the scheduler can match against its
            # UUID-keyed metrics dict.
            placed_on = str(n.uuid)
            node_state = n.state.value
            if node_state != Node.STATE_CREATED:
                # None means the daemon state rows could not be read, which
                # a null in the event would make look like "none degraded".
                degraded = n.get_degraded_daemons()
                n.add_event(
                    EVENT_TYPE_AUDIT, 'API query for node told node not ready',
                    extra={
                        'node_state': node_state,
                        'degraded_daemons': (
                            degraded if degraded is not None
                            else 'unreadable'),
                    })
                return sf_api.error(404, f'Specified node {placed_on} not ready')

        # Make sure we've been given a valid configdrive option
        if not configdrive:
            configdrive = 'openstack-disk'
        elif configdrive not in ['openstack-disk', 'none']:
            return sf_api.error(400, 'invalid config drive type: "%s"' % configdrive)

        # Sanity check and lookup blobs for disks where relevant
        if not disk:
            return sf_api.error(400, 'instance must specify at least one disk')

        transformed_disk = []
        for d in disk:
            if not isinstance(d, dict):
                return sf_api.error(400, 'disk specification should contain JSON objects')

            # A diskspec with neither a size nor a base asks for
            # nothing: no stated size, and no image to take a size
            # from. It is accepted today and produces a disk that
            # nobody asked for. The schema cannot say "at least one of
            # these two" -- Swagger 2.0 has no anyOf -- so this is a
            # handler guard, and like every other guard
            # here it holds at every API_VALIDATION_MODE.
            if (_diskspec_value_absent(d, 'size')
                    and _diskspec_value_absent(d, 'base')):
                return sf_api.error(
                    400, 'disk specification must specify at least one of '
                    'size or base')

            # A negative size is never a disk. The schema's minimum
            # refuses it at enforce, but API_VALIDATION_MODE=warn and
            # off are the operator's rollback, and this
            # is the one value in that rollback's inventory with a
            # cross-namespace blast radius: the scheduler sums it into
            # the requested capacity, and admit_instance_placement's
            # guarded UPDATE (used + requested <= limit) always admits
            # a negative request and deflates the node's used_disk_gb
            # -- inflating the capacity every other namespace's claims
            # are admitted against (issue 4248). Values float() cannot
            # read fall through on purpose: what a 'banana' size
            # answers is the validation mode's business, and this guard
            # asks one question only.
            try:
                size_is_negative = float(d.get('size')) < 0
            except (TypeError, ValueError):
                size_is_negative = False
            if size_is_negative:
                return sf_api.error(400, 'disk size must not be negative')

            # Ensure we're using a known disk bus. This is also what
            # refuses 'ide', which left _get_disk_device's table when
            # support was removed in v0.7 -- a later IDE-specific guard
            # was dead code on that account and was deleted, so do not
            # add one back.
            disk_bus = instance._get_defaulted_disk_bus(d)
            try:
                instance._get_disk_device(disk_bus, 0)
            except exceptions.InstanceBadDiskSpecification:
                return sf_api.error(400, 'invalid disk bus %s' % disk_bus,
                                    suppress_traceback=True)

            # Convert internal shorthand forms into specific blobs
            disk_base = d.get('base')
            if util_general.noneish(disk_base):
                d['disk_base'] = None

            elif disk_base.startswith('label:'):
                label = disk_base[len('label:'):]
                a = Artifact.from_url(
                    Artifact.TYPE_LABEL,
                    _label_shorthand_url(label, namespace),
                    name=label, namespace=namespace)
                err = _artifact_safety_checks(a, instance_uuid=instance_uuid)
                if err:
                    return err

                blob_uuid = a.resolve_to_blob()
                if not blob_uuid:
                    return sf_api.error(404, 'Could not resolve label %s to a blob' % label)
                d['blob_uuid'] = blob_uuid

            elif disk_base.startswith(SNAPSHOT_URL):
                a = Artifact.from_db(disk_base[len(SNAPSHOT_URL):])
                err = _artifact_safety_checks(a, instance_uuid=instance_uuid)
                if err:
                    return err

                blob_uuid = a.resolve_to_blob()
                if not blob_uuid:
                    return sf_api.error(404, 'Could not resolve snapshot to a blob')
                d['blob_uuid'] = blob_uuid

            elif (disk_base.startswith(UPLOAD_URL) or
                  disk_base.startswith(LABEL_URL) or
                  disk_base.startswith(ARTIFACT_URL)):
                if disk_base.startswith(UPLOAD_URL):
                    a = Artifact.from_url(Artifact.TYPE_IMAGE, disk_base,
                                          namespace=namespace)
                elif disk_base.startswith(LABEL_URL):
                    a = Artifact.from_url(Artifact.TYPE_LABEL, disk_base,
                                          namespace=namespace)
                else:
                    a_uuid = disk_base[len(ARTIFACT_URL):]
                    a = Artifact.from_db(a_uuid, suppress_failure_audit=True)

                err = _artifact_safety_checks(a, instance_uuid=instance_uuid)
                if err:
                    return err

                blob_uuid = a.resolve_to_blob()
                if not blob_uuid:
                    return sf_api.error(404, 'Could not resolve artifact to a blob')
                d['blob_uuid'] = blob_uuid

            elif disk_base.startswith(BLOB_URL):
                d['blob_uuid'] = disk_base[len(BLOB_URL):]

            else:
                # A plain URL or image shortcut, to be fetched from the
                # internet. Everything the cluster resolves itself has been
                # dispatched above, so a base which arrives here and is not
                # something requests can fetch is not a base at all: the
                # fetch raises MissingSchema or InvalidSchema on a
                # hypervisor, the operation is retried, and the instance
                # ends in error long after the caller who could have fixed
                # it went away (issue 4557). A bare artifact uuid and an
                # sf://instance/<uuid>/<device> snapshot source url are
                # both this, and both are strings the cluster itself hands
                # out. Refused here, where there is still somebody to tell.
                #
                # A handler guard rather than a format on the declaration:
                # `base` is prefix dispatched, so the set of strings it
                # accepts is this handler's business and the published
                # `url` format cannot narrow to it (see
                # validation._format_url).
                if not images.is_fetchable(disk_base):
                    return sf_api.error(
                        400, _unfetchable_base_message(disk_base))

                # A bare well-known shorthand (centos:7) is genuinely
                # ambiguous when a label of that same name also exists: it
                # could mean the auto-fetched upstream image or that local
                # label, and preferring the auto-fetch silently shadows the
                # label the caller uploaded. That shadowing surfaces much
                # later as a boot failure rather than at create time -- an
                # upstream UEFI build that will not boot under the default
                # BIOS, in the case that prompted this (issue #3271). Refuse
                # it so the caller disambiguates. The label is resolved
                # exactly as the "label:" shorthand above resolves a bare
                # name, so "ambiguous" means precisely that label: and the
                # well-known fetch are both valid readings of this base; a
                # label that is absent, unusable, or unresolvable is not a
                # competing reading and does not trigger the refusal.
                if images.is_image_shortcut(disk_base):
                    label_url = (f'{LABEL_URL}{request_namespace()}'
                                 f'/{disk_base}')
                    shadowed = Artifact.from_url(
                        Artifact.TYPE_LABEL, label_url, name=disk_base,
                        namespace=namespace)
                    if (shadowed
                            and not _artifact_unusable_reason(shadowed)
                            and shadowed.resolve_to_blob()):
                        return sf_api.error(
                            400,
                            'disk base "%s" is ambiguous: it names both a '
                            'well-known image and the label %s. Use %s for '
                            'the label, or an explicit image URL for the '
                            'upstream image.'
                            % (disk_base, label_url, label_url))

                # We ensure that the image exists in the database in an
                # initial state here so that it will show up in image list
                # requests. The image is fetched by the queued job later.
                #
                # Resolution is by ownership, because that queued job ends in
                # add_index and add_index ends in delete_old_versions.
                # Resolving by visibility is how booting from the URL of a
                # shared image rolled the system namespace's artifact forward
                # and dropped the versions underneath it -- the operator guide
                # says outright that a non-system namespace should not be able
                # to update a shared artifact.
                #
                # Reuse is the whole point of sharing one, though, so a
                # visible artifact somebody else already fetched is still
                # worth having: we boot from its blob, which costs no download
                # and writes nothing. Reading theirs and writing only our own
                # is the distinction, not ours-or-nothing.
                if not Artifact.owned_from_url(Artifact.TYPE_IMAGE, disk_base,
                                               namespace=namespace):
                    theirs = Artifact.from_url(Artifact.TYPE_IMAGE, disk_base,
                                               namespace=namespace)

                    # The safety check is a usability test here rather than an
                    # authorisation one, so a failure falls through to our own
                    # fetch instead of refusing the request. Somebody else's
                    # half-built artifact is a reason to fetch our own copy,
                    # not a reason the instance cannot boot. Hence the
                    # predicate rather than _artifact_safety_checks: there is
                    # no refusal here to log or to return.
                    blob_uuid = None
                    if theirs and not _artifact_unusable_reason(theirs):
                        blob_uuid = theirs.resolve_to_blob()

                    if blob_uuid:
                        d['blob_uuid'] = blob_uuid
                    else:
                        Artifact.new(Artifact.TYPE_IMAGE, disk_base,
                                     namespace=namespace)

            transformed_disk.append(d)

        disk = transformed_disk

        # Perform a similar translation for NVRAM templates, turning them into
        # blob UUIDs.
        if nvram_template:
            original_template = nvram_template
            if nvram_template.startswith('label:'):
                label = nvram_template[len('label:'):]
                url = _label_shorthand_url(label, namespace)
                a = Artifact.from_url(Artifact.TYPE_LABEL, url, name=label,
                                      namespace=namespace)
                err = _artifact_safety_checks(a, instance_uuid=instance_uuid)
                if err:
                    return err

                blob_uuid = a.resolve_to_blob()
                if not blob_uuid:
                    return sf_api.error(404, 'Could not resolve label %s to a blob' % label)
                LOG.with_fields({'instance': instance_uuid}).with_fields({
                    'original_template': original_template,
                    'label': label,
                    'source_url': url,
                    'artifact': a.uuid,
                    'blob': blob_uuid
                }).info('NVRAM template label resolved')
                nvram_template = blob_uuid

            elif nvram_template.startswith(BLOB_URL):
                nvram_template = nvram_template[len(BLOB_URL):]
                LOG.with_fields({'instance': instance_uuid}).with_fields({
                    'original_template': original_template,
                    'blob': nvram_template
                }).info('NVRAM template URL converted')

        if network:
            for netdesc in network:
                err = _netdesc_safety_checks(netdesc, namespace)
                if err:
                    return err

        if not video:
            video = {'model': 'cirrus', 'memory': 16384, 'vdi': 'spice'}
        else:
            # Absent and null are one fact here, for the reason they are
            # one fact in _netdesc_safety_checks: a videospec property
            # is nullable by construction (only a key declared required is
            # null-hostile, and this schema declares none,
            # because an empty videospec is legal and gets the whole
            # default). A presence test therefore let an explicit null
            # through to be stored verbatim on the instance, and the
            # api_reference promise that a null "means not supplied"
            # was true of a diskspec and a netdesc -- whose guards read
            # truthily -- and false of all three of these.
            #
            # What a stored null costs is paid a long way from the
            # request that caused it: instance.py:1715 does
            # self.video['vdi'].startswith('spice') in a console
            # request, and video_model and video_memory are rendered
            # raw into the domain XML at libvirt.tmpl:206 as
            # type='None' and vram='None'. A videospec value of any
            # type at all was accepted in silence before this guard,
            # so a guard which does not see a null does not close it.
            #
            # `is None` rather than a truthiness test: null is what the
            # reference promises about, and refusing '' or 0 as well
            # would be a fourth narrowing which nothing has asked for
            # and which nothing has listed.
            # A non-mapping videospec reached the value tests below and
            # was an AttributeError, where the presence tests it
            # replaced answered 400 by accident -- `'model' not in
            # ['vga']` is a membership test which happens to be True.
            # At enforce the schema refuses this first, so the guard is
            # what warn and off rely on, and the message is now about
            # the shape rather than about a key the caller could not
            # have supplied anyway.
            if not isinstance(video, dict):
                return sf_api.error(
                    400, 'video specification should be a JSON object')
            if video.get('model') is None:
                return sf_api.error(400, 'video specification requires "model"')
            if video.get('memory') is None:
                return sf_api.error(400, 'video specification requires "memory"')
            if video.get('vdi') is None:
                video['vdi'] = 'spice'

        # Validate metadata before instance creation
        if metadata:
            if not isinstance(metadata, dict):
                return sf_api.error(400, 'metadata must be a dictionary')
            for k, v in metadata.items():
                err = _validate_instance_metadata(k, v)
                if err:
                    return err

        # If no preference for side channels is expressed, then use the default
        if side_channels is None:
            side_channels = ['sf-agent', 'sf-agent2']

        for sc in side_channels:
            if sc not in VALID_SIDE_CHANNELS:
                return sf_api.error(400, f'{sc} is not a known side channel type')

        # cpus and memory are read here, where the request becomes an
        # instance, for the same reason uefi and secure_boot are read
        # above: validation is check-only, so the handler is handed the
        # raw body. The integer field the schema compiles accepts a JSON
        # string -- {"cpus": "2"} is a valid integer to the published
        # specification, and deliberately so, because refusing it would
        # make the validator narrower than its handler -- and
        # Instance.__init__ stores static values as handed. The typed
        # column means a *later* load of the instance returns integers,
        # so the string survives exactly as long as the in-memory object
        # the create's own scheduling decision and capacity claim run
        # against. That was long enough to be a 500:
        # admit_instance_placement() computes cpus *
        # config.SCHEDULER_DEMAND_PER_VCPU, a float, so '2' * 0.6 raised
        # TypeError -- after the whole placement walk had run and
        # published its audit events for a placement which then did not
        # happen (issue 4842).
        #
        # Here rather than at either reader. A cast in
        # Instance._capacity_claim() or in the scheduler's shape factory
        # -- which already has one, which is why the walk completes --
        # closes one reader and leaves the next one to be found. The
        # others on this request are the audit events the placement
        # publishes and the create's own response, both of which read
        # the same in-memory object.
        try:
            cpus = validation.declared_integer(cpus)
        except marshmallow.ValidationError:
            # Only reachable with API_VALIDATION_MODE at warn or off,
            # where the layer stands aside; at enforce a value int()
            # cannot read is already a 400 from the schema.
            return sf_api.error(400, 'cpus must be an integer',
                                suppress_traceback=True)
        try:
            memory = validation.declared_integer(memory)
        except marshmallow.ValidationError:
            return sf_api.error(400, 'memory must be an integer',
                                suppress_traceback=True)

        # A named capacity hold, answered here beside the three
        # parameters its answer is made of rather than at the end of the
        # chain: the questions a booking can be asked without an
        # instance are all asked of the requested shape, which is cpus
        # and memory as just read plus the disk spec transformed above.
        # Four of the five refusals are therefore answered before
        # anything is created. The fifth -- whether the booked node is a
        # candidate -- is not answerable here at all: candidacy is
        # evaluated against the instance's own placement and affinity
        # attributes, and the scheduler addresses its audit events to
        # the instance, so it is asked below once there is one.
        #
        # A database the resolution cannot reach is left to
        # handle_database_unavailable, which answers 503 for every
        # endpoint: nothing is created yet, so there is nothing for this
        # handler to clean up and nothing it could say that the generic
        # answer does not.
        hold_node = ''
        if hold:
            held = namespace_claim.active_claim_hold(namespace, hold)
            if held is None:
                return sf_api.error(404, HOLD_NOT_FOUND_MESSAGE)
            refusal = _hold_reference_refusal(
                held, instance.requested_capacity(cpus, memory, disk))
            if refusal:
                return _hold_refusal(refusal)
            hold_node = held['node_uuid']

        # Create instance object
        inst = instance.Instance.new(
            instance_uuid=instance_uuid,
            name=name,
            disk_spec=disk,
            memory=memory,
            cpus=cpus,
            ssh_key=ssh_key,
            user_data=user_data,
            namespace=namespace,
            video=video,
            uefi=uefi,
            configdrive=configdrive,
            requested_placement=placed_on,
            nvram_template=nvram_template,
            secure_boot=secure_boot,
            machine_type=machine_type,
            side_channels=side_channels
        )
        inst.add_event(EVENT_TYPE_AUDIT, 'create request from REST API')
        inst.add_event(
            EVENT_TYPE_AUDIT, 'requested networking configuration',
            extra={
                'networks': network
            })

        # Initialise metadata
        if metadata:
            for k, v in metadata.items():
                inst.add_metadata_key(k, v)
                # Emitted here rather than in the validator: that runs
                # before Instance.new(), so there is no object to hang
                # an event on, and the create path is the one a caller
                # of the weighted form is most likely to be using.
                _warn_if_weighted_affinity(inst, k, v)

        # Allocate IP addresses
        order = 0
        updated_networks = []
        if network:
            for netdesc in network:
                netdesc, err = _netdesc_allocate_address(inst, netdesc, order)
                if err:
                    return err
                updated_networks.append(netdesc)
                order += 1

        inst.add_event(
            EVENT_TYPE_AUDIT,
            'post address allocation networking configuration',
            extra={
                'networks': updated_networks
            })

        # The NetworkInterface rows allocated above carry instance_uuid
        # already; the query-backed ``interfaces`` property finds them.

        if not SCHEDULER:
            SCHEDULER = scheduler.Scheduler()

        log = LOG.with_fields({'instance_uuid': inst.uuid})
        try:
            # Have we been placed?
            if not placed_on:
                placement_candidates = SCHEDULER.find_candidates(
                    inst, consuming_holds=True)
            else:
                placement_candidates = SCHEDULER.find_candidates(
                    inst, candidates=[placed_on], consuming_holds=True)
            candidates = placement_candidates.candidates

        # This clause must stay *above* the LowResourceException one:
        # AffinityConstraintUnsatisfiable is a subclass of it, and
        # except clauses match in order, so reversing these two silently
        # turns every 409 back into a 507.
        except exceptions.AffinityConstraintUnsatisfiable as e:
            inst.add_event(
                EVENT_TYPE_AUDIT, 'schedule failed, affinity unsatisfiable',
                extra={'message': str(e)})
            inst.enqueue_delete_due_error(
                'scheduling failed', stage=getattr(e, 'stage', '') or None)
            # A caller which named a booking is told it still has it
            # here as well. The hold is incidental to this refusal --
            # what refused is the instance's own affinity, against every
            # candidate rather than against the booked node -- but it is
            # retained exactly as it is on the refusals below, and the
            # rule a client is given is that every refusal of a create
            # which named a booking says so. An exception to that rule
            # would have to be read somewhere, and nothing here is worth
            # a caller reading it.
            return _refusal_with_fields(
                409, str(e), _retained_hold_fields(hold))

        except exceptions.LowResourceException as e:
            inst.add_event(
                EVENT_TYPE_AUDIT, 'schedule failed, insufficient resources',
                extra={'message': str(e)})
            # The refused instance is left behind in state error until
            # somebody deletes it, so it carries the same stage the 507
            # below publishes rather than only the prose (issue 4568).
            inst.enqueue_delete_due_error(
                'scheduling failed', stage=getattr(e, 'stage', '') or None)
            # A 507 that fails to be produced is worse than one with a
            # vague stage (D30), so a missing or empty stage falls back
            # to 'unknown' rather than raising. Whether the stage is
            # worth retrying is capacity_error()'s decision, not this
            # handler's -- not every filter stage is a momentary
            # shortage, and 'unknown' is deliberately not one.
            #
            # A walk which emptied took the booked node with it, so a
            # caller which named a booking is told it still has it: the
            # refusal is about the cluster, not about the booking, and
            # the room this caller reserved is waiting for the retry the
            # stage may be recommending.
            return api_base.capacity_error(
                str(e), getattr(e, 'stage', '') or 'unknown',
                extra=_retained_hold_fields(hold))

        except exceptions.CandidateNodeNotFoundException as e:
            inst.add_event(EVENT_TYPE_AUDIT, 'schedule failed, node not found',
                           extra={'message': str(e)})
            inst.enqueue_delete_due_error('scheduling failed')
            return sf_api.error(404, 'node not found: %s' % e, suppress_traceback=True)

        except exceptions.DatabaseUnavailable as e:
            # Any DatabaseUnavailable out of the pre-filter is answered
            # here; the booking read is why one can happen at all. Treated
            # exactly as the walk's own failed read -- see
            # _hold_read_failure().
            return _hold_read_failure(inst, log, e)

        # The fifth refusal a named hold can get, and the only one which
        # needs the candidate list. A booking promises a shape on a
        # node, so a booking whose node this instance cannot be placed
        # on cannot be honoured -- and the walk below must not quietly
        # place the instance somewhere else instead. The instance is
        # torn down either way, exactly as the refusals above it on this
        # path are.
        #
        # Two refusals, not one, and which it is turns on *why* the node
        # is gone. The walk records the stage each node it dropped left
        # at, so there is no longer any guessing to do here:
        #
        # * dropped at a stage a wait clears -- idle CPU, idle memory,
        #   free or idle disk, queue depth -- and this is the same
        #   momentary shortage any other create would be refused with on
        #   that node. It is published as the capacity refusal it is, so
        #   the stage, the transience and the Retry-After all come from
        #   the one classification every other capacity refusal reads,
        #   and a client which retries transient refusals retries this.
        # * dropped at a stage no wait clears, or absent from the map
        #   altogether, and the 409 stands. The absence is an answer
        #   rather than a gap: the affinity tier narrowing is not a
        #   filter stage and records nothing against the nodes it sets
        #   aside, so for those there is no stage which could honestly
        #   be named -- and the whole reason this token is as wide as it
        #   is was to avoid naming one that could be wrong.
        #
        # Transience is read through the one classifier rather than
        # decided here, so a stage moving between the two sets moves
        # this refusal with it.
        if hold and hold_node not in candidates:
            dropped_at = placement_candidates.dropped_at.get(hold_node, '')
            inst.add_event(
                EVENT_TYPE_AUDIT,
                'schedule failed, held node is not a candidate',
                extra={'hold': hold, 'node': hold_node,
                       'candidates': candidates, 'dropped_at': dropped_at})
            if constants.capacity_refusal_is_transient(dropped_at):
                # The record left behind carries the stage the client is
                # told, so the refusal the instance remembers and the
                # refusal the caller read are the same fact (issue 4568).
                inst.enqueue_delete_due_error(
                    'scheduling failed', stage=dropped_at)
                return api_base.capacity_error(
                    '%s, dropped at %s' % (
                        HOLD_REFUSAL_MESSAGE[HOLD_NODE_NOT_A_CANDIDATE],
                        dropped_at),
                    dropped_at, extra=_retained_hold_fields(hold))
            # The record carries the stage on this side of the split
            # too, where there is one to carry. The response cannot: a
            # stage no wait clears is still the durable conflict the 409
            # describes, and the token is what a client switches on. But
            # the instance left behind in error is what an operator
            # reads afterwards, and the walk now knows which stage
            # dropped the booked node, so discarding it here would leave
            # error_stage empty on a refusal which could name it (issue
            # 4568). Empty becomes None rather than being passed
            # through, because absent is what "no stage can honestly be
            # named" means everywhere else on this path.
            inst.enqueue_delete_due_error(
                'scheduling failed', stage=dropped_at or None)
            return _hold_refusal(HOLD_NODE_NOT_A_CANDIDATE, hold=hold)

        # Record placement, by claiming the capacity to do so. The
        # scheduler's filters run against a metrics snapshot up to a
        # minute stale, so its ordered candidate list is a preference,
        # not a decision: the guarded capacity claim inside
        # place_instance() is what actually admits the instance, and a
        # refusal means some other create took the slot between the two.
        # place_on_candidates() walks the list (and re-walks it once with
        # the demand clause waived if nothing admitted and a candidate
        # was refused on demand alone). A WriteException is deliberately
        # not caught by that walk -- an unreachable database is not a
        # full cluster, and trying the next node would only ask it the
        # same question -- but it is caught around the walk below, where
        # it becomes a 503 with cleanup rather than unwinding into the
        # catch-all 500 with the half-built instance abandoned in
        # 'initial' (issue 4246).
        #
        # The namespace and the request's size are passed in rather than
        # read off the instance inside the walk, which is what lets the
        # walk resolve this namespace's shape bookings against the
        # candidate list. The triple is the one the admission itself
        # charges, so a booking cannot be matched against one size and
        # drawn down against another.
        #
        # A named hold pins the walk to the node that booking sits on
        # and to that booking alone: one candidate, no resolution of the
        # namespace's other bookings, and no fallback. A capacity
        # refusal there is the ordinary refusal that node would give,
        # which is why this goes through the same walk rather than
        # placing by hand.
        try:
            placement, denials = inst.place_on_candidates(
                [hold_node] if hold else candidates,
                'schedule candidate refused by capacity guard',
                namespace=inst.namespace, shape=inst._capacity_claim,
                hold=hold or '')

        except exceptions.DatabaseUnavailable as e:
            return _hold_read_failure(inst, log, e)

        except exceptions.WriteException as e:
            # The placement write could not reach the database. This is
            # the one create-path failure whose cleanup is itself a
            # database write, so it is best-effort: on the exact outage
            # that got us here it may fail too, leaving the instance in
            # 'initial' for the caller to delete once the database
            # returns -- the response names the uuid so it can. The 503
            # is honest either way: the instance did not come up, and
            # unlike a capacity 507 no cluster state argues against an
            # immediate retry.
            try:
                inst.enqueue_delete_due_error('placement write failed')
            except exceptions.DatabaseException as cleanup_error:
                log.error(
                    'Could not clean up instance after failed placement '
                    f'write: {cleanup_error}')
            return api_base.retryable_error(
                503, f'could not record placement for instance {inst.uuid}: '
                f'{e}')

        if placement is None:
            # A named booking which was taken, moved or released between
            # the guard above and the guarded take inside the admission.
            # The node said nothing about its room, so this is not a
            # capacity refusal and must not be published as one -- and
            # the pinned walk does not retry it unheld, because an
            # unheld placement is not what naming a booking asked for.
            # Answered by resolving the reference a second time, so the
            # token published is what is true of the booking now rather
            # than a guess about which way the race went.
            if (hold and denials.get(hold_node, {}).get('failing_stage')
                    == instance.HOLD_DENIAL_STAGE):
                inst.add_event(
                    EVENT_TYPE_AUDIT,
                    'schedule failed, held shape was gone by admission',
                    extra={'hold': hold, 'node': hold_node})
                inst.enqueue_delete_due_error('scheduling failed')
                held = namespace_claim.active_claim_hold(namespace, hold)
                if held is None:
                    # Released, or its claim expired and the sweep
                    # released it: there is no row left to refuse
                    # against, which is the same answer as a reference
                    # that never resolved at all.
                    return sf_api.error(404, HOLD_NOT_FOUND_MESSAGE)
                # A booking which reads as consumable again did not
                # refuse the take for any reason this handler can name
                # from its row, which leaves what the take itself saw:
                # something else held the booking at the moment the
                # transaction ran.
                return _hold_refusal(
                    _hold_reference_refusal(held, inst._capacity_claim)
                    or HOLD_CONSUMED)

            # Set level. The denials dict carries each candidate's
            # capacity figures and the cluster's own totals, and this
            # event lands on the instance, whose event log its namespace
            # reads -- so it publishes the verdict and not the guard's
            # working, exactly as placement.py's query does. The detail
            # is evented against each refusing node by
            # place_on_candidates() (issue 5111).
            inst.add_event(
                EVENT_TYPE_AUDIT,
                'schedule failed, every candidate refused by capacity guard',
                extra=instance.tenant_denial_extra(denials))

            # A walk refused at the claim stage everywhere is the
            # namespace's own ceiling, not a full cluster, so it is
            # answered 403 and recorded under its own stage -- the
            # refusal the instance carries and the refusal the client
            # reads have to be the same fact (issue 4568).
            claim_denial = instance.claim_only_denial(denials)
            if claim_denial is not None:
                inst.enqueue_delete_due_error(
                    'scheduling failed',
                    stage=api_base.CAPACITY_CLAIM_STAGE)
                return api_base.claim_capacity_error(
                    claim_denial['claim'], claim_denial['dimensions'])

            # A walk in which every candidate was refused by room some
            # claim has booked, and none of them was genuinely short, is
            # a cluster with the room but not for this caller. Still a
            # 507 -- there is nowhere to put the instance -- but not a
            # transient one, because a booking is room nothing is using,
            # so no teardown returns it and no wait shortens it. Its own
            # stage is the only way to say that: transient is derived
            # from the stage alone, deliberately, so a guard refusal
            # cannot be made conditionally non-transient. Recorded under
            # the same stage the client is told (issue 4568), and
            # capacity_error() reads transient off it, so there is
            # nothing further to pass.
            if _held_only_denial(denials) is not None:
                inst.enqueue_delete_due_error(
                    'scheduling failed',
                    stage=api_base.CAPACITY_HELD_STAGE)
                return api_base.capacity_error(
                    'no node had capacity for this instance, %d candidates '
                    'refused it because the room they have left is booked '
                    'by a capacity claim' % len(denials),
                    api_base.CAPACITY_HELD_STAGE)

            inst.enqueue_delete_due_error(
                'scheduling failed', stage=api_base.CAPACITY_GUARD_STAGE)
            # There is no single stage left here -- the surviving
            # denials may span 'cluster', 'claim' and 'node' across
            # different candidates -- so the guard branch publishes the
            # constant rather than inventing a per-candidate summary.
            return api_base.capacity_error(
                'no node had capacity for this instance, %d candidates '
                'refused it' % len(denials),
                api_base.CAPACITY_GUARD_STAGE)

        # Request the artifact fetches immediately, then the instance start
        instance_start_dependencies = inst.enqueue_disk_fetches(
            placement, PRIORITY.user_waiting,
            request_id=util_general.get_request_id(),
            artifact_event='creation request from REST API') or None

        # No runs_after. The instance was minted earlier in this request
        # with a server-generated uuid, so the only operations which can
        # target it are the disk fetches just enqueued -- and depends_on
        # already names all of them, which is the stronger edge. The
        # pointer read this replaces always answered with one of those
        # fetches or with None, so it added no ordering (issue 4673).
        nino_create_and_enqueue(
            placement,
            inst.uuid,
            updated_networks,
            [nino_tasks.instance_preflight,
             nino_tasks.instance_start],
            PRIORITY.user_waiting,
            request_id=util_general.get_request_id(),
            depends_on=instance_start_dependencies)

        return inst.external_view()

    @swag_from(api_base.swagger_helper(
        'instances', 'Delete all instances in a namespace.',
        [('confirm', 'body', 'boolean', 'I really mean it.', True),
         ('namespace', 'body', 'namespace',
          'The namespace to delete instances from', False)],
        [(200, 'A list of the UUIDs of instances awaiting deletion.', None),
         (400, 'The confirm parameter is not True or a administrative user has '
               'not specified a namespace.', None),
         (503, 'The outstanding operations of an instance could not be read, '
               'so its delete was not enqueued. Deletes enqueued before it '
               'stand. Retry the request.', None)]))
    @api_base.requires_namespace_exist_if_specified
    @api_base.log_token_use
    def delete(self, confirm=False, namespace=None):
        """Delete all instances in the namespace.

        Each instance is deleted in turn, so a 503 from one of them
        leaves the deletes already enqueued standing and the rest not
        done. A retry enqueues every delete again: an instance already
        deleting gets a fresh delete, which supersedes the earlier one.
        """

        if confirm is not True:
            return sf_api.error(400, 'parameter confirm is not set true')

        if request_namespace() == 'system':
            if not isinstance(namespace, str):
                # A client using a system key must specify the namespace. This
                # ensures that deleting all instances in the cluster (by
                # specifying namespace='system') is a deliberate act.
                return sf_api.error(400, 'system user must specify parameter namespace')

        else:
            if namespace and namespace != request_namespace():
                return sf_api.error(401, 'you cannot delete other namespaces')
            namespace = request_namespace()

        waiting_for = []
        for inst in instance.Instances(namespace=namespace):
            inst.add_event(
                EVENT_TYPE_AUDIT, 'delete request via delete all from REST API')
            inst.enqueue_delete()
            waiting_for.append(str(inst.uuid))

        return waiting_for


instance_interfaces_example = """[
    {
        "floating": "192.168.10.73",
        "instance_uuid": "c0d52a77-0f8a-4f19-bec7-0c05efb03cb4",
        "ipv4": "10.0.0.47",
        "macaddr": "02:00:00:6d:e5:e0",
        "metadata": {},
        "model": "virtio",
        "network_uuid": "1bed1aa5-10f0-45cc-ae58-4a94761bef59",
        "order": 0,
        "state": "created",
        "uuid": "8e7b2f39-c652-4ec2-88ff-2791b503fc65",
        "version": 3
    }
]"""


instance_interface_create_example = """{
    "floating": "192.168.10.73",
    "instance_uuid": "c0d52a77-0f8a-4f19-bec7-0c05efb03cb4",
    "ipv4": "10.0.0.47",
    "macaddr": "02:00:00:6d:e5:e0",
    "metadata": {},
    "model": "virtio",
    "network_uuid": "1bed1aa5-10f0-45cc-ae58-4a94761bef59",
    "order": 1,
    "state": "created",
    "uuid": "8e7b2f39-c652-4ec2-88ff-2791b503fc65",
    "version": 3
}"""


class InstanceInterfacesEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'List network interfaces for an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'A list of network interfaces for an instance.',
          instance_interfaces_example),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def get(self, instance_ref=None, instance_from_db=None):
        return [ni.external_view() for ni in instance_from_db.interfaces]

    @swag_from(api_base.swagger_helper(
        'instances', 'Create a new network interface on an instance',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            ('network', 'body', 'networkspec',
             'The networkspec for the new interface. See '
             'https://shakenfist.com/developer_guide/api_reference/instances/#networkspec '
             'for what each key means.', True)
        ],
        [
            (200, 'The new interface details.', instance_interface_create_example),
            (400, 'Network description invalid.', None),
            (404, 'Instance or network not found.', None),
            (406, 'Instance or network not ready.', None),
            (409, 'Address or MAC address in use, or too many concurrent '
                  'plugs competed for a device index.', None),
            (503, 'The database could not be reached while recording the '
                  'interface.', None)
        ]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def post(self, instance_ref=None, network=None, instance_from_db=None):
        if instance_from_db.state.value in instance.Instance.TERMINAL_STATES:
            return sf_api.error(406, 'instance in invalid state for hot plug')

        err = _netdesc_safety_checks(network, instance_from_db.namespace)
        if err:
            return err

        # The device index is not chosen here. Reading the highest one
        # in use and then creating the interface is two steps with
        # nothing serialising them, so two overlapping hot plugs both
        # took the same next index, which interfaces_for_instance()
        # keys a dict on and drops one of (issue 4946).
        # NetworkInterface.new() picks it inside the insert's own retry
        # loop instead, under the UNIQUE constraint which guards it.
        netdesc, err = _netdesc_allocate_address(
            instance_from_db, network, None, hot_plug=True)
        if err:
            return err

        # We ensure the new interface is in the DHCP service for the network
        # before we plug the interface into the instance.
        #
        # The hot-plug op runs ``n.create_on_hypervisor()`` on the target
        # node as a side effect, so for the duration of the chain the
        # network is being modified on that node. The cluster_operation_targets
        # rows written automatically by enqueue_cluster_operation() mark both
        # the network and the instance as "operation in flight" so the network
        # maintainer's Network.is_okay() check defers its own recreate path.
        #
        # The explicit task list is the broader reconciliation (create on
        # network node, then ensure mesh) that this caller has always
        # wanted. The composite task which used to do this was misleadingly
        # named `network_update_dnsmasq`, and has been retired.
        reconcile_op_type, reconcile_op_uuid = net_create_and_enqueue(
            netdesc['network_uuid'],
            [net_tasks.network_apply_create_network_node,
             net_tasks.network_ensure_mesh],
            priority=PRIORITY.user_waiting
        )

        niio_create_and_enqueue(
            instance_from_db.placement['node'],
            instance_from_db.uuid,
            netdesc['network_uuid'],
            netdesc['iface_uuid'],
            [niio_tasks.hot_plug_instance_interface],
            PRIORITY.user_waiting,
            request_id=util_general.get_request_id(),
            depends_on=[
                dependency(op_type=reconcile_op_type,
                           op_uuid=reconcile_op_uuid)
            ],
            # Every outstanding mutating operation on the instance, not
            # just the newest: a hot plug rewrites the domain a start, a
            # delete, a snapshot or another hot plug is working on, and
            # the newest operation is only a sufficient wait when it was
            # itself chained behind the older ones (issue 4673). The
            # reconcile op above targets the network, not the instance,
            # so it is not in this list and is named in depends_on.
            runs_after=(
                instance_from_db.pending_cluster_operation_dependencies()))
        # The NetworkInterface row created above is the source of truth
        # for the instance->NI association; no further bookkeeping needed.

        return NetworkInterface.from_db(netdesc['iface_uuid']).external_view()


instance_events_example = """[
    ...
    {
        "duration": null,
        "extra": {
            "cpu usage": {
                "cpu time ns": 357485828000,
                "system time ns": 66297716000,
                "user time ns": 291188112000
            },
            "disk usage": {
                "vda": {
                    "actual bytes on disk": 956301312,
                    "errors": -1,
                    "read bytes": 406776320,
                    "read requests": 12225,
                    "write bytes": 2105954304,
                    "write requests": 3657
                },
                "vdb": {
                    "actual bytes on disk": 102400,
                    "errors": -1,
                    "read bytes": 279552,
                    "read requests": 74,
                    "write bytes": 0,
                    "write requests": 0
                }
            },
            "network usage": {
                "02:00:00:1d:24:ae": {
                    "read bytes": 147084732,
                    "read drops": 0,
                    "read errors": 0,
                    "read packets": 16484,
                    "write bytes": 2166754,
                    "write drops": 0,
                    "write errors": 0,
                    "write packets": 13144
                }
            }
        },
        "fqdn": "sf-2",
        "message": "usage",
        "timestamp": 1685229509.9592097,
        "type": "usage"
    },
    ...
]"""


class InstanceEventsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Get instance event information.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            ('event_type', 'body', 'string', 'The type of event to return.', False),
            ('limit', 'body', 'integer',
             'The number of events to return, defaults to 100 and is '
             'capped at 1000.', False, {'minimum': 1, 'maximum': 1000})
        ],
        [(200, 'Event information about a single instance.', instance_events_example),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def get(self, instance_ref=None, event_type=None, limit=100, instance_from_db=None):
        return api_base.object_events_response(
            'instance', instance_from_db.uuid, limit, event_type)


class InstanceRebootSoftEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Soft (ACPI) reboot an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance cannot be rebooted.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, instance_from_db=None):
        try:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'soft reboot request from REST API')
            with instance_from_db.get_lock(op='Instance reboot soft',
                                           global_scope=False):
                return instance_from_db.reboot(hard=False)
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)


class InstanceRebootHardEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Hard (reset switch) reboot an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance cannot be rebooted.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, instance_from_db=None):
        try:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'hard reboot request from REST API')
            with instance_from_db.get_lock(op='Instance reboot hard',
                                           global_scope=False):
                return instance_from_db.reboot(hard=True)
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)


class InstancePowerOffEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Power off an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance cannot be powered off.', None),
         (500, 'Power off failed on the hypervisor.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, instance_from_db=None):
        try:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'power off request from REST API')
            with instance_from_db.get_lock(op='Instance power off',
                                           global_scope=False):
                return instance_from_db.power_off()
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)
        except exceptions.InstancePowerOffFailed as e:
            # libvirt's error can name host paths, so it goes in the event
            # and not the response. This event carries destroy()'s error
            # even when reading the domain back also failed, in which case
            # power_off()'s own event carries only that second error.
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'power off failed', extra={'error': str(e)})
            return sf_api.error(
                500,
                'instance failed to power off, see the instance events for '
                'details',
                suppress_traceback=True)


class InstancePowerOnEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Power on an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance cannot be powered on: it is paused, or UEFI '
          'boot is unavailable.', None),
         (500, 'Power on failed on the hypervisor.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, instance_from_db=None):
        try:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'power on request from REST API')
            with instance_from_db.get_lock(op='Instance power on',
                                           global_scope=False):
                return instance_from_db.power_on()
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)
        except (exceptions.NVRAMTemplateMissing,
                exceptions.UEFIFirmwareUnavailable) as e:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'power on failed: UEFI boot unavailable',
                extra={'error': str(e)})
            return sf_api.error(409, f'UEFI boot unavailable: {e}',
                                suppress_traceback=True)
        except exceptions.InstancePowerOnFailed as e:
            # libvirt's error can name host paths (disks, nvram, the qemu
            # binary), so it goes in the event and not the response.
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'power on failed', extra={'error': str(e)})
            return sf_api.error(
                500,
                'instance failed to power on, see the instance events for '
                'details',
                suppress_traceback=True)


class InstancePauseEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Pause an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance cannot be paused.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, instance_from_db=None):
        try:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'pause request from REST API')
            with instance_from_db.get_lock(op='Instance pause',
                                           global_scope=False):
                return instance_from_db.pause()
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)


class InstanceUnpauseEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Unpause an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The UUID or name of the instance.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance cannot be unpaused.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, instance_from_db=None):
        try:
            instance_from_db.add_event(
                EVENT_TYPE_AUDIT, 'unpause request from REST API')
            with instance_from_db.get_lock(op='Instance unpause',
                                           global_scope=False):
                return instance_from_db.unpause()
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)


class InstanceMetadatasEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Fetch metadata for an instance.',
        [('instance_ref', 'path', 'uuidorname',
          'The instance to fetch metadata for.', True),
         ('namespace', 'body', 'namespace',
          api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)],
        [(200, 'Instance metadata, if any.', None),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def get(self, instance_ref=None, instance_from_db=None):
        return instance_from_db.metadata

    @swag_from(api_base.swagger_helper(
        'instances', 'Add metadata for an instance.',
        [
            ('instance_ref', 'path', 'uuidorname', 'The instance to add a key to.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            ('key', 'body', 'string', 'The metadata key to set', True),
            ('value', 'body', 'any',
             'The value of the key. Stored verbatim as any JSON value and never '
             'interpreted by the API.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def post(self, instance_ref=None, key=None, value=None, instance_from_db=None):
        err = _validate_instance_metadata(key, value)
        if err:
            return err
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'set metadata key request from REST API',
            extra={'key': key, 'value': value, 'method': 'post'})
        _warn_if_weighted_affinity(instance_from_db, key, value)
        instance_from_db.add_metadata_key(key, value)


AFFINITY_DEPRECATION_MESSAGE = (
    'deprecated weighted affinity specification accepted')


def _affinity_spec_is_weighted(value):
    """Is this affinity value the deprecated weighted form?

    The shape test lives here so that the validator and the deprecation
    warning cannot disagree about which form a caller sent.
    """
    if not isinstance(value, dict) or not value:
        return False
    return not (set(value) & set(instance.Instance.AFFINITY_BINARY_KEYS))


def _warn_if_weighted_affinity(inst, key, value):
    """Warn, once per acceptance, that the weighted form is deprecated.

    Emitted where the specification is *accepted* rather than where it
    is consumed. Per-schedule would fire on every create and every
    reschedule, and would need either an attribute write or a read of
    the instance's own event history on the scheduling hot path; both
    are the kind of addition the database load budget exists to catch.
    Per-process would reset on every daemon restart.

    Accept time also puts the warning where the caller can act on it,
    at the moment they submit the deprecated form.

    The limit this accepts, deliberately: it covers new acceptances
    only. Every instance already carrying a weighted specification when
    this shipped warns nobody, ever. The discovery recipe in the
    operator guide is what covers those, and it is what the eventual
    removal release will need.
    """
    if key != instance.Instance.METADATA_KEY_AFFINITY:
        return
    if not _affinity_spec_is_weighted(value):
        return

    inst.add_event(
        EVENT_TYPE_AUDIT, AFFINITY_DEPRECATION_MESSAGE,
        extra={
            'affinity': value,
            'mapped_to': instance.map_weighted_affinity(value),
            'note': ('weighted affinity values are deprecated and will be '
                     'removed in a future release; the magnitude is already '
                     'ignored by the scheduler'),
        })


def _validate_instance_metadata(key, value):
    if not key:
        return sf_api.error(400, 'no key specified')
    if not value:
        return sf_api.error(400, 'no value specified')

    # Reserved key "tags" should be validated to avoid unexpected failures
    if key == instance.Instance.METADATA_KEY_TAGS:
        if not isinstance(value, list):
            return sf_api.error(400, 'value for "tags" key should be a JSON list')

    # Reserved key "affinity" should be validated to avoid unexpected
    # failures during instance creation.
    elif key == instance.Instance.METADATA_KEY_AFFINITY:
        # The rules an affinity document has to satisfy live in
        # api_base, because the placement query checks the same
        # document before it answers a question about it. Two
        # readings of what an affinity document may say is how a
        # query comes to answer "that would fit" about a document
        # this path answers 400 to -- or worse, about a mistyped
        # constraint read as no constraint at all.
        return api_base.validate_affinity_document(value)


class InstanceMetadataEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Update a metadata key for an instance.',
        [
            ('instance_ref', 'path', 'uuidorname', 'The instance to add a key to.', True),
            ('key', 'path', 'string', 'The metadata key to set', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            ('value', 'body', 'any',
             'The value of the key. Stored verbatim as any JSON value and never '
             'interpreted by the API.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def put(self, instance_ref=None, key=None, value=None, instance_from_db=None):
        err = _validate_instance_metadata(key, value)
        if err:
            return err
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'set metadata key request from REST API',
            extra={'key': key, 'value': value, 'method': 'put'})
        _warn_if_weighted_affinity(instance_from_db, key, value)
        instance_from_db.add_metadata_key(key, value)

    @swag_from(api_base.swagger_helper(
        'instances', 'Delete a metadata key for an instance.',
        [
            ('instance_ref', 'path', 'uuidorname', 'The instance to remove a key from.', True),
            ('key', 'path', 'string', 'The metadata key to set', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def delete(self, instance_ref=None, key=None, instance_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'delete metadata key request from REST API',
            extra={'key': key})
        instance_from_db.remove_metadata_key(key)


class InstanceConsoleDataEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Fetch console data from an instance.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The instance fetch console data for.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            # Not unsignedinteger: -1 is a supported sentinel meaning
            # "the whole log", which get_console_data() special-cases
            # and the functional suite relies on. Publishing minimum 0
            # would describe the API as narrower than it is, and the
            # validation layer would reject a value which works.
            ('length', 'body', 'integer',
             'The amount of data to fetch, defaults to 10240 bytes. Use -1 '
             'to fetch the entire console log.', False)
        ],
        [(200, 'The console data as an application/octet-stream.', None),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.log_token_use
    def get(self, instance_ref=None, length=None, instance_from_db=None):
        parsed_length = None

        if not length:
            parsed_length = 10240
        else:
            try:
                parsed_length = int(length)
            except ValueError:
                pass

            # This is done this way so that there is no active traceback for
            # the sf_api.error call, otherwise it would be logged.
            if parsed_length is None:
                return sf_api.error(400, 'length is not an integer')

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'get console data request from REST API')
        resp = flask.Response(
            instance_from_db.get_console_data(parsed_length),
            mimetype='application/octet-stream')
        resp.status_code = 200
        return resp

    @swag_from(api_base.swagger_helper(
        'instances', 'Delete console data for an instance.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The instance fetch console data for.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'Nothing.', None),
         (404, 'Instance not found.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.log_token_use
    def delete(self, instance_ref=None, instance_from_db=None):
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'delete console data request from REST API')
        instance_from_db.delete_console_data()


# The best documentation I can find for the format of this file and the various
# fields is this source code:
# https://gitlab.com/virt-viewer/virt-viewer/-/blob/master/src/virt-viewer-file.c
# Note that virt-viewer accepts only 'spice' and 'vnc' as the type.
VIRTVIEWER_TEMPLATE = """[virt-viewer]
type=%(vdi_type)s
host=%(node)s
port=%(vdi_port)s%(vdi_tls_port)s%(host_subject)s
delete-this-file=1%(ca_cert)s
"""


instance_vv_file_example = """[virt-viewer]
type=spice
host=192.168.1.53
port=42281
tls-port=43197
host-subject=CN=sf-3
delete-this-file=1
ca=-----BEGIN CERTIFICATE-----\nMIIEF...16br/Fw==\n-----END CERTIFICATE-----\n"""


def _vdi_console_address(node):
    """Return the address a viewer outside the cluster should dial.

    This runs on the hypervisor hosting the instance, because the endpoint
    is behind redirect_instance_request. That makes the local
    NODE_EGRESS_IP the hosting node's north/south address. node.ip is the
    mesh (east/west) address the node registered with, which is often on
    a network that clients cannot route to. SPICE and VNC listen on every
    IPv4 interface (listen='0.0.0.0' in libvirt.tmpl), so either address
    reaches the console when it is routable.

    Fall back to the mesh address when no usable egress address is
    configured. NODE_EGRESS_IP defaults to empty, and the deployer's
    default is 127.0.0.1, which would point the viewer at its own host.
    An IPv6 address has nothing listening on it; an unspecified,
    link-local or multicast address cannot be dialled from a client; and
    a value which is not an IP literal at all is a typo in a field
    documented as an IP. Those are operator mistakes rather than the
    default, so they are logged.
    """
    egress = config.NODE_EGRESS_IP.strip()
    if not egress:
        return node.ip

    try:
        addr = ipaddress.ip_address(egress)
    except ValueError:
        addr = None

    if addr is not None and addr.is_loopback:
        return node.ip
    if (addr is None or addr.version != 4 or addr.is_unspecified
            or addr.is_link_local or addr.is_multicast):
        LOG.with_fields({'node_egress_ip': egress, 'fallback': node.ip}).warning(
            'NODE_EGRESS_IP is not a usable IPv4 address for console clients, '
            'falling back to the mesh IP')
        return node.ip
    return egress


class InstanceVDIConsoleHelperEndpoint(api_base.Resource):
    # A .vv file carries the SPICE connection credentials for the
    # guest, so this hands out interactive keyboard and mouse control
    # rather than an observation. Deriving instance.read would let a
    # credential granted only to watch instances take one over.
    @api_base.scope(verb='console')
    @swag_from(api_base.swagger_helper(
        'instances',
        ('Fetch a virt-viewer .vv file describing how to connect to the VDI console '
         'for this instance.'),
        [
            ('instance_ref', 'path', 'uuidorname',
             'The instance fetch console data for.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'A .vv file to open in virt-viewer as a application/x-virt-viewer stream.',
          instance_vv_file_example),
         (404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    # The state gate sits outside the redirect, unlike the reboot and
    # snapshot endpoints: redirect_instance_request answers with an empty
    # response rather than an error for an instance with no placement, so
    # an inner gate would never run for pre-placement states. Gating here
    # also refuses a not-ready instance without a proxy hop, the same
    # answer the vdiconsoleproxy sibling below gives.
    @api_base.requires_instance_active
    @api_base.redirect_instance_request
    @api_base.log_token_use
    def get(self, instance_ref=None, instance_from_db=None):
        # Both attributes live in one instance_attributes row, so they are
        # read together inside the memo rather than a row fetch each
        # (issue #3695).
        with instance_from_db.attribute_memo():
            p = instance_from_db.ports
            placement_node = instance_from_db.placement.get('node')

        # placement['node'] holds a node UUID, which is not a connectable
        # address. Emit the node's egress IP (see _vdi_console_address): a
        # node name is not resolvable from outside the cluster either, and
        # the TLS identity check travels in host-subject below rather than
        # in the hostname.
        n = Node.from_db(placement_node)
        if not n:
            return sf_api.error(404, 'placement node not found')

        cacert = ''
        if os.path.exists('/etc/pki/libvirt-spice/ca-cert.pem'):
            with open('/etc/pki/libvirt-spice/ca-cert.pem') as f:
                cacert = f.read()
            cacert = '\nca=%s' % cacert.replace('\n', '\\n')

        tls_port = ''
        host_subject = ''
        if p.get('vdi_tls_port'):
            tls_port = '\ntls-port=%s' % p['vdi_tls_port']
            # Every hypervisor's SPICE certificate is signed by the same
            # cluster CA, so without a pinned subject a viewer would accept
            # any node in the cluster as this endpoint.
            subject = n.spice_server_cert_subject
            if subject:
                host_subject = '\nhost-subject=%s' % subject

        # video['vdi'] is Shaken Fist's internal enum. The SPICE variants
        # (spiceconcurrent, spicedebug) are server-side policy invisible to
        # the viewer, which accepts only 'spice' and 'vnc'.
        vdi_type = instance_from_db.video['vdi']
        if vdi_type.startswith('spice'):
            vdi_type = 'spice'

        vvconfig = VIRTVIEWER_TEMPLATE % {
            'vdi_type': vdi_type,
            'node': _vdi_console_address(n),
            'vdi_port': p.get('vdi_port'),
            'vdi_tls_port': tls_port,
            'host_subject': host_subject,
            'ca_cert': cacert
        }

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'vdiconsole request from REST API')
        resp = flask.Response(
            vvconfig, mimetype='application/x-virt-viewer')
        resp.status_code = 200
        return resp


instance_vdiconsoleproxy_get_example = """{
    "url": "https://kerbside.example.com/sf-console.vv?token=eyJhbGciOiJFZERTQSIs...",
    "expires_at": 1789000300
}"""


class InstanceVDIProxyConsoleHelperEndpoint(api_base.Resource):
    # Mints an Ed25519 console token, which is a credential for full
    # interactive control of the guest. Same reasoning as the .vv file
    # helper above: this is not a read.
    @api_base.scope(verb='console')
    @swag_from(api_base.swagger_helper(
        'instances',
        ('Mint a short lived Kerbside VDI console token and return a '
         'proxy URL for the SPICE console of this instance.'),
        [
            ('instance_ref', 'path', 'uuidorname',
             'The instance to mint a VDI console proxy token for.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'A Kerbside proxy URL and the token expiry time.',
          instance_vdiconsoleproxy_get_example),
         (404, 'Instance not found, or kerbside integration is not '
          'configured.', None),
         (406, 'Instance is not ready.', None),
         (409, 'Instance does not have a SPICE console.', None),
         (500, 'Kerbside signing key is not configured or is unusable.',
          None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.requires_instance_active
    @api_base.log_token_use
    def get(self, instance_ref=None, instance_from_db=None):
        if not config.KERBSIDE_URL:
            return sf_api.error(
                404, 'kerbside integration is not configured')

        video = instance_from_db.video
        if not video or not video.get('vdi', '').startswith('spice'):
            return sf_api.error(
                409, 'instance does not have a SPICE console')

        namespace = instance_from_db.namespace

        # The proxy URL base and the token audience must be byte-identical:
        # Kerbside compares the audience by exact string match, so normalise a
        # possibly trailing-slashed KERBSIDE_URL once and use it for both.
        base = config.KERBSIDE_URL.rstrip('/')

        try:
            minted = vdi_tokens.mint_console_token(
                str(instance_from_db.uuid), namespace,
                audience=base, issuer=config.ZONE,
                duration=config.KERBSIDE_TOKEN_DURATION)
        except vdi_tokens.SigningKeyError as e:
            return sf_api.error(
                500,
                f'kerbside signing key is not usable ({e}), run sf-ctl '
                'ensure-kerbside-signing-key',
                suppress_traceback=True)

        url = f'{base}/sf-console.vv?token={minted["token"]}'

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'vdi console proxy token minted',
            extra={
                'jti': minted['jti'],
                'kid': minted['kid'],
                'namespace': namespace,
                'expires_at': minted['expires_at']
            })

        return {'url': url, 'expires_at': minted['expires_at']}


class InstanceAgentPutEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Upload a file to an instance via the Shaken Fist agent.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            ('blob_uuid', 'body', 'uuid',
             'The UUID of the blob to put onto the instance.', True),
            # Required, although the handler does not refuse the omission today:
            # it queues put-blob and chmod with a null path (test_required_sweep.py).
            ('path', 'body', 'string',
             'The path to write the file at inside the instance.', True),
            ('mode', 'body', 'string',
             'The mode of the file once written, either as octal digits '
             '("644") or in symbolic form ("ugo+r"). A digit string is '
             'octal, the way chmod spells a mode.', True),
            ('deadline_seconds', 'body', 'number',
             DEADLINE_SECONDS_DESCRIPTION, False,
             {'minimum': 0, 'maximum': config.AGENT_OPERATION_MAX_DEADLINE}),
            ('progress_timeout_seconds', 'body', 'number',
             PROGRESS_TIMEOUT_SECONDS_DESCRIPTION, False,
             {'minimum': 0, 'maximum': config.AGENT_OPERATION_MAX_DEADLINE}),
            ('depends_on', 'body', 'arrayofagentdependency',
             DEPENDS_ON_DESCRIPTION, False),
            ('runs_after', 'body', 'arrayofagentdependency',
             RUNS_AFTER_DESCRIPTION, False)
        ],
        [(200, 'An agent operation.', api_agentoperation.agentoperation_get_example),
         (400, 'No agent connection to instance, an invalid timing parameter, '
          'or an invalid dependency.', None),
         (404, 'Instance or blob not found.', None),
         (406, 'Invalid mode specified', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, blob_uuid=None, path=None, mode=None,
             deadline_seconds=None, progress_timeout_seconds=None,
             depends_on=None, runs_after=None, instance_from_db=None):
        if not instance_from_db.agent_state.value.startswith('ready'):
            return sf_api.error(400, 'instance agent not ready')

        # Before any event or object is created: a refused request must
        # leave nothing behind but the request log. put-blob reports
        # progress, so this operation is progress capable.
        timing, error = api_base.agent_operation_timing(
            deadline_seconds, progress_timeout_seconds, True)
        if error:
            return error
        deadline, progress_timeout = timing

        # Here for the reason the timing check is: an edge naming an
        # operation this caller may not depend on must be refused before
        # anything exists to have an edge.
        edges, error = api_base.agent_operation_dependencies(
            depends_on, runs_after, request_namespace())
        if error:
            return error
        depends_on, runs_after = edges

        # Resolve the mode here and queue the number, not the spelling.
        # util_filemode.parse_mode() is also what the sidechannel
        # dispatcher reads a mode with, so the two cannot disagree about
        # one; resolving it now means the caller is told about a mode
        # which cannot be applied, rather than the dispatcher dropping
        # the chmod with nothing but an event to say so. A non-string is
        # refused rather than faulted because warn and off are rollbacks
        # and must not turn a caller mistake into a server fault (issue
        # 4195); a number is accepted as the numeric mode it already is,
        # as it always has been here.
        try:
            mode = util_filemode.parse_mode(mode)
        except ValueError as e:
            return sf_api.error(406, 'invalid mode: %s' % e,
                                suppress_traceback=True)

        b = Blob.from_db(blob_uuid)
        if not b:
            return sf_api.error(404, 'blob not found')

        commands = [
            {
                'command': 'put-blob',
                'blob_uuid': blob_uuid,
                'path': path
            },
            {
                'command': 'chmod',
                'path': path,
                'mode': mode
            }
        ]

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'agent operation put-blob request from REST API')
        o = AgentOperation.new(str(uuid.uuid4()), instance_from_db.namespace,
                               str(instance_from_db.uuid), commands,
                               deadline=deadline,
                               progress_timeout=progress_timeout,
                               depends_on=depends_on,
                               runs_after=runs_after)
        instance_from_db.agent_operation_enqueue(o.uuid)
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'queued agent command requiring preflight',
            extra={'agentoperation': o.uuid, 'commands': commands})
        o.state = AgentOperation.STATE_PREFLIGHT
        na_create_and_enqueue(
            instance_from_db.placement['node'], o.uuid,
            str(instance_from_db.uuid),
            [na_tasks.preflight],
            PRIORITY.user_facing,
            request_id=util_general.get_request_id())
        return o.external_view()


class InstanceAgentGetEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Download a file from an instance via the Shaken Fist agent.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            # Required, although the handler does not refuse the omission today:
            # it queues a get-file with a null path (test_required_sweep.py).
            ('path', 'body', 'string',
             'The path to fetch the file from inside the instance.', True),
            ('deadline_seconds', 'body', 'number',
             DEADLINE_SECONDS_DESCRIPTION, False,
             {'minimum': 0, 'maximum': config.AGENT_OPERATION_MAX_DEADLINE}),
            ('progress_timeout_seconds', 'body', 'number',
             PROGRESS_TIMEOUT_SECONDS_DESCRIPTION, False,
             {'minimum': 0, 'maximum': config.AGENT_OPERATION_MAX_DEADLINE}),
            ('depends_on', 'body', 'arrayofagentdependency',
             DEPENDS_ON_DESCRIPTION, False),
            ('runs_after', 'body', 'arrayofagentdependency',
             RUNS_AFTER_DESCRIPTION, False)
        ],
        [(200, 'An agent operation.', api_agentoperation.agentoperation_get_example),
         (400, 'No agent connection to instance, an invalid timing parameter, '
          'or an invalid dependency.', None),
         (404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, path=None, deadline_seconds=None,
             progress_timeout_seconds=None, depends_on=None, runs_after=None,
             instance_from_db=None):
        if not instance_from_db.agent_state.value.startswith('ready'):
            return sf_api.error(400, 'instance agent not ready')

        # get-file reports progress, so this operation is progress
        # capable.
        timing, error = api_base.agent_operation_timing(
            deadline_seconds, progress_timeout_seconds, True)
        if error:
            return error
        deadline, progress_timeout = timing

        edges, error = api_base.agent_operation_dependencies(
            depends_on, runs_after, request_namespace())
        if error:
            return error
        depends_on, runs_after = edges

        commands = [
            {
                'command': 'get-file',
                'path': path
            }
        ]

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'agent operation get-file request from REST API')
        o = AgentOperation.new(str(uuid.uuid4()), instance_from_db.namespace,
                               str(instance_from_db.uuid), commands,
                               deadline=deadline,
                               progress_timeout=progress_timeout,
                               depends_on=depends_on,
                               runs_after=runs_after)
        instance_from_db.agent_operation_enqueue(o.uuid)
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'queued agent command not requiring preflight',
            extra={'agentoperation': o.uuid, 'commands': commands})
        o.state = AgentOperation.STATE_QUEUED
        return o.external_view()


class InstanceAgentExecuteEndpoint(api_base.Resource):
    # Arbitrary command execution inside the guest is a different kind
    # of privilege from creating an instance, and an operator writing a
    # mapping rule would sensibly grant one without the other, so it
    # gets its own verb rather than riding on instance.write.
    @api_base.scope(verb='execute')
    @swag_from(api_base.swagger_helper(
        'instances', 'Execute a command within an instance via the Shaken Fist agent.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            # Required, although the handler does not refuse the omission today:
            # it queues an execute with a null commandline (test_required_sweep.py).
            ('command_line', 'body', 'string', 'The command to execute.', True),
            ('deadline_seconds', 'body', 'number',
             DEADLINE_SECONDS_DESCRIPTION, False,
             {'minimum': 0, 'maximum': config.AGENT_OPERATION_MAX_DEADLINE}),
            ('depends_on', 'body', 'arrayofagentdependency',
             DEPENDS_ON_DESCRIPTION, False),
            ('runs_after', 'body', 'arrayofagentdependency',
             RUNS_AFTER_DESCRIPTION, False)
        ],
        [(200, 'An agent operation.', api_agentoperation.agentoperation_get_example),
         (400, 'No agent connection to instance, an invalid timing parameter, an '
          'invalid dependency, or a progress_timeout_seconds, which this call '
          'does not accept.', None),
         (404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, command_line=None,
             deadline_seconds=None, depends_on=None, runs_after=None,
             instance_from_db=None):
        if not instance_from_db.agent_state.value.startswith('ready'):
            return sf_api.error(400, 'instance agent not ready')

        # No command this endpoint builds reports progress, so it
        # publishes no progress_timeout_seconds and records an explicit
        # 0.0 -- which is true of the operation, and keeps NULL meaning
        # only "written by an API node which predates deadlines".
        timing, error = api_base.agent_operation_timing(
            deadline_seconds, None, False)
        if error:
            return error
        deadline, progress_timeout = timing

        edges, error = api_base.agent_operation_dependencies(
            depends_on, runs_after, request_namespace())
        if error:
            return error
        depends_on, runs_after = edges

        commands = [
            {
                'command': 'execute',
                'commandline': command_line,
                'block-for-result': True
            }
        ]

        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'agent operation execute request from REST API')
        o = AgentOperation.new(str(uuid.uuid4()), instance_from_db.namespace,
                               str(instance_from_db.uuid), commands,
                               deadline=deadline,
                               progress_timeout=progress_timeout,
                               depends_on=depends_on,
                               runs_after=runs_after)
        instance_from_db.agent_operation_enqueue(o.uuid)
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'queued agent command not requiring preflight',
            extra={'agentoperation': o.uuid, 'commands': commands})
        o.state = AgentOperation.STATE_QUEUED
        return o.external_view()


class InstanceScreenshotEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Collect a screenshot of an instance.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False)
        ],
        [(200, 'The UUID of a blob containing the screenshot.', None),
         (404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def get(self, instance_ref=None, instance_from_db=None):
        instance_from_db.add_event(
            EVENT_TYPE_AUDIT, 'screenshot request from REST API')
        return instance_from_db.get_screenshot()


# What a console keystroke request may ask for. The thing worth bounding
# is how long the request blocks an API worker: libvirt's holdtime paces
# the keystrokes, so the product of these two is the wait one call can
# buy. Both are enforced in the handler -- the keystroke count because
# maxItems and maxLength are not constraint keys a declaration may
# carry, and the hold by clamping on top of its declared bound, because
# a declaration rolls back with API_VALIDATION_MODE and the worst case
# here must not.
MAX_CONSOLE_KEYSTROKES = 256
MAX_CONSOLE_HOLD_MS = 100


class InstanceConsoleKeysEndpoint(api_base.Resource):
    # Typing at the console is interactive control of the guest, which is
    # exactly what the .vv file and the Kerbside token hand out, so it
    # takes the same verb as those rather than instance.write. Deriving
    # it from the POST would let a credential granted only to create
    # instances drive somebody else's first boot wizard.
    @api_base.scope(verb='console')
    @swag_from(api_base.swagger_helper(
        'instances', 'Send keystrokes to the console of an instance.',
        [
            ('instance_ref', 'path', 'uuidorname',
             'The UUID or name of the instance.', True),
            ('namespace', 'body', 'namespace',
             api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
            ('text', 'body', 'string',
             'Literal text to type, one keystroke per character. A newline '
             'is the enter key and a tab is the tab key. At most %d '
             'characters, and exactly one of text or keys must be sent.'
             % MAX_CONSOLE_KEYSTROKES, False),
            ('keys', 'body', 'arrayofstring',
             'Key names to send, such as "enter", "f2" or "down". A name '
             'may also be a chord of names joined with "+", such as '
             '"ctrl+alt+delete". At most %d of them, and exactly one of '
             'text or keys must be sent.' % MAX_CONSOLE_KEYSTROKES, False),
            ('hold_ms', 'body', 'integer',
             'How long each keystroke is held down, in milliseconds. qemu '
             'also delays the following keystroke by it, so this is how a '
             'console too slow to keep up is paced. Defaults to 0, and a '
             'value outside the bounds is clamped into them.', False,
             {'minimum': 0, 'maximum': MAX_CONSOLE_HOLD_MS})
        ],
        [(200, 'The number of keystrokes sent.', '{"keystrokes": 5}'),
         (400, 'Neither or both of text and keys were sent, too many '
          'keystrokes were requested, or a key name is not one Shaken Fist '
          'can send.', None),
         (404, 'Instance not found.', None),
         (406, 'Instance is not ready.', None),
         (409, 'The instance is not running.', None)]))
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.redirect_instance_request
    @api_base.requires_instance_active
    @api_base.log_token_use
    def post(self, instance_ref=None, text=None, keys=None, hold_ms=None,
             instance_from_db=None):
        if (text is None) == (keys is None):
            return sf_api.error(400, 'exactly one of text or keys is required')
        # Only reachable with API_VALIDATION_MODE at warn or off, where the
        # schema stands aside; at enforce the wrong type is already a 400.
        if text is not None and not isinstance(text, str):
            return sf_api.error(400, 'text must be a string')
        if keys is not None and not isinstance(keys, list):
            return sf_api.error(400, 'keys must be a list of key names')

        if len(text if text is not None else keys) > MAX_CONSOLE_KEYSTROKES:
            return sf_api.error(
                400, 'at most %d keystrokes may be sent in one request'
                % MAX_CONSOLE_KEYSTROKES)

        try:
            hold_ms = validation.declared_integer(hold_ms) or 0
        except marshmallow.ValidationError:
            return sf_api.error(400, 'hold_ms must be an integer',
                                suppress_traceback=True)
        hold_ms = min(max(hold_ms, 0), MAX_CONSOLE_HOLD_MS)

        try:
            if text is not None:
                chords = util_keymap.chords_for_text(text)
            else:
                chords = util_keymap.chords_for_keys(keys)
        except exceptions.InvalidKeyName as e:
            return sf_api.error(400, str(e), suppress_traceback=True)

        try:
            instance_from_db.send_console_keys(chords, hold_ms)
        except exceptions.InvalidLifecycleState as e:
            return sf_api.error(409, f'Invalid lifecycle state: {e}',
                                suppress_traceback=True)
        return {'keystrokes': len(chords)}


instance_outstanding_operations_example = """[
    {
        "instance_uuid": "5d6810b9-cef5-4c88-9406-b4c11e830de1",
        "node_uuid": "localhost",
        "observational": true,
        "operation_type": "node_inst_op",
        "state": "queued",
        "tasks": [
            "collect_billing_statistics",
            "health_check_kvm_process"
        ],
        "uuid": "9a0b3c1e-6f2d-4b8a-9e71-3d5c2f4a8b06"
    },
    {
        "instance_uuid": "5d6810b9-cef5-4c88-9406-b4c11e830de1",
        "net_desc": [
            {
                "address": "10.0.13.109",
                "float": true,
                "iface_uuid": "2e5fa696-2cee-40b1-9f6b-61c45e5a9027",
                "macaddress": "02:00:00:9a:4d:5e",
                "model": "virtio",
                "network_uuid": "7c822e61-a5cc-45ed-9ffa-086568aa7ade"
            }
        ],
        "node_uuid": "localhost",
        "observational": false,
        "operation_type": "node_inst_netdesc_op",
        "state": "complete",
        "tasks": [
            "instance_preflight",
            "instance_start"
        ],
        "uuid": "5dd7a116-37e3-474e-aeaa-fb003e5f5c60"
    },
    {
        "instance_uuid": "5d6810b9-cef5-4c88-9406-b4c11e830de1",
        "namespace": "system",
        "observational": false,
        "operation_type": "artifact_fetch_op",
        "state": "complete",
        "tasks": [
            "image_fetch"
        ],
        "url": "debian:12",
        "uuid": "c3615ff7-228b-44e5-ab32-0fe668389528"
    }
]"""


# Declared once and read twice: swagger_helper() publishes these and
# use_declared_args() builds the webargs schema which is how `all`
# reaches the handler (issue 4098).
#
# NOTE(mikal): note that arguments from URL routes (object uuid for
# example) are not included in the webargs schema because webargs
# doesn't appear to know how to find them. use_declared_args() takes
# the query-located declarations for the same reason.
INSTANCE_OUTSTANDING_OPERATIONS_PARAMETERS = [
    ('instance_ref', 'path', 'uuidorname',
     'The UUID or name of the instance.', True),
    ('namespace', 'body', 'namespace',
     api_base.INSTANCE_REF_NAMESPACE_DESCRIPTION, False),
    ('all', 'query', 'boolean',
     api_base.CLUSTER_OPERATIONS_ALL_DESCRIPTION, False)
]


class InstanceOutstandingOperationsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'instances', 'Get the outstanding cluster operations for an instance.',
        INSTANCE_OUTSTANDING_OPERATIONS_PARAMETERS,
        [(
            200,
            'The cluster operations targeting this instance, newest first.',
            instance_outstanding_operations_example),
         (404, 'Instance not found.', None)]))
    @api_base.use_declared_args(
        INSTANCE_OUTSTANDING_OPERATIONS_PARAMETERS, {'all': False},
        location='json_or_query')
    @api_base.arg_is_instance_ref
    @api_base.requires_instance_ownership
    @api_base.log_token_use
    def get(self, instance_ref=None, all=False, instance_from_db=None):
        return instance_from_db.cluster_operation_views(outstanding_only=(not all))
