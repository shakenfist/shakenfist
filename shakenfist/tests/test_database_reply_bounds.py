# Copyright 2026 Michael Still and contributors

"""Every repeated field a DatabaseService reply can carry is registered.

A ``repeated`` field in a reply message is the only way a
DatabaseService reply grows without limit, and an unbounded reply is
how this tier has crossed the gRPC message limit before: issue 3638
recorded five ``RESOURCE_EXHAUSTED`` failures on
``GetObjectsByState(node_inst_op)``, the last three of them 4.4MB,
7.0MB and 7.2MB inside twelve days. Raising the client's receive cap
to 32MiB bought time; it did not make any reply smaller.

So this registry is the inventory of that exposure. Each entry says
which of four things is true of one field:

* ``bounded`` -- a request field caps it *and* the reply carries a
  more-available signal, so a caller can tell a page from the end.
* ``capped`` -- a request field caps it and the reply carries no
  more-available signal, so a full page and an exhausted one are
  indistinguishable. That is a defect, not a bound.
* ``inherent`` -- the size is fixed by something the code owns: an
  enumeration, a message's own field list, a request's own repeated
  field, or a row key which admits one row per member of a fixed set.
  Never "it is small in practice": a set whose size is however many
  rows the cluster happens to hold is ``unbounded`` however short it
  is today, because nothing stops it growing.
* ``unbounded`` -- known exposure, not yet addressed, with the issue
  that tracks it named.

The *completeness* of the registry is computed from the generated
descriptors rather than from the text of ``protos/database.proto``.
The descriptors say authoritatively which messages are reply types,
they resolve submessages so the walk reaches a repeated field nested
inside a submessage, repeated or not, and they cannot drift from the code the
server runs because ``tox -e genprotos`` regenerates both together. A
text parse of the proto has none of those three properties, and the
transitive walk is what finds ``OverbookedNode.dimensions``.

The derivation follows ``SILENT_FAILURE_ARMS`` in
``test_database_servicer_silent_failures.py``: the same service, keyed
the same way, with a per-entry disposition read from source and a
reason written by hand.
"""

from shakenfist.protos import database_pb2
from shakenfist.tests import base


# The dispositions a reason may claim, in the order the docstring
# above defines them.
DISPOSITIONS = ('bounded:', 'capped:', 'inherent:', 'unbounded:')


# Every repeated field reachable from a DatabaseService reply message,
# keyed 'MessageName.field_name', and what bounds it.
REPLY_FIELD_BOUNDS: dict[str, str] = {
    'AdmitInstancePlacementReply.carried_holds':
        'inherent: one per booking the probe found for the moved '
        'instance. A booking records one consuming instance and the '
        'carry loop repairs an instance naming two back toward one, so '
        'the count is held at one rather than excluded from being two',
    'AdmitInstancePlacementReply.claim_dimensions':
        'inherent: one per allocation dimension the claim ceiling '
        'weighs -- cpus, memory_mb, disk_gb -- and only those actually '
        'over the limit',
    'AdmitInstancePlacementReply.clamps':
        'inherent: one per counter a floored decrement clamped, and the '
        'only clamp sites on this reply are a move leaving one node: '
        "that node's used_* and its held_* residue",
    'AdmitInstancePlacementReply.dimensions':
        'inherent: one per capacity dimension the refusing stage weighs '
        '-- cpus, memory_mb, disk_gb and demand',
    'AdmitInstancePlacementReply.unconsumed_holds':
        'inherent: at most one. Exactly one booking may end up consumed '
        'by one instance, so a placement which is both a move and a '
        'consumption returns exactly the one it did not carry',
    'BookNamespaceClaimHoldsReply.dimensions':
        'inherent: one per allocation dimension the claim guard weighs '
        '-- cpus, memory_mb, disk_gb',
    'BookNamespaceClaimHoldsReply.holds':
        'inherent: one per NamespaceClaimHoldShape in the request, '
        'all-or-nothing, so the reply is the size of the request the '
        'caller sent',
    'ClaimCoalescibleSiblingsReply.folded_op_uuids':
        'unbounded: #3638 -- one per sibling operation on the same '
        'coalescing key, and the statement behind it carries no LIMIT. '
        'A backlog of duplicates is exactly when the fold runs, so the '
        'reply is longest when the queue is worst. Needs a cap plus a '
        'more-available signal',
    'ClusterConfigReply.entries':
        'unbounded: #3638 -- one per cluster_config row with no key_name '
        'filter. config_value_rejection() documents the table as a '
        'general cluster-wide key/value store, so nothing restricts the '
        'key space to the options SFConfig declares',
    'ClusterGetExistingLocksReply.locks':
        'unbounded: #3638 -- one per lock row currently held, and the '
        'request carries no filter at all. A cluster wedged on lock '
        'contention is both when this is asked and when it is longest',
    'CreateNamespaceClaimReply.dimensions':
        'inherent: one per allocation dimension the mirror guard weighs '
        '-- cpus, memory_mb, disk_gb',
    'DeleteNamespaceClaimReply.released_holds':
        "unbounded: #3638 -- every hold the claim had booked. A hold "
        "lives inside its claim's limits, but a limit bounds the sum of "
        'the shapes and not their number, so the row count is whatever '
        'the holder booked',
    'DequeueReply.items':
        'capped: DequeueRequest.limit caps the claim, but the reply '
        'carries no more-available signal, so a full claim and an '
        'emptied queue read alike',
    'FindArtifactsReply.artifacts':
        'unbounded: #3638 -- one per artifact matching the criteria, '
        'with no criteria required, so the worst case is every artifact '
        "in the cluster with each one's static row",
    'FindInstancesReply.instances':
        'unbounded: #3638 -- one per instance matching the criteria, '
        "with each one's static row. The instance table is the largest "
        'object inventory a cluster holds',
    'FindMappingRulesReply.rules':
        'unbounded: #3638 -- one per federation mapping rule, joined, '
        'and the issuer filter is optional so the worst case is every '
        'rule on the cluster',
    'FindNamespaceKeysReply.keys':
        'unbounded: #3638 -- one per key in the namespace, joined, and '
        'include_expired drops the expiry filter. Key rows accumulate '
        'rather than being reaped on use',
    'FindNetworkInterfacesReply.network_interfaces':
        'unbounded: #3638 -- one per interface matching the criteria, '
        'with no criteria required, so the worst case is every '
        'interface in the cluster',
    'FindNetworkVxidsReply.claims':
        'inherent: a subset of FindNetworkVxidsRequest.vxids -- the '
        'candidates a networks row claims -- so the reply cannot be '
        'longer than the list the caller asked about',
    'FindNetworksReply.networks':
        'unbounded: #3638 -- one per network matching the criteria, with '
        'no criteria required',
    'GetAddressesInUseReply.addresses':
        "unbounded: #3638 -- one per reservation in the IPAM. The IPAM's "
        'netblock does cap it, but the operator chooses the prefix: a '
        '/24 caps it at 254 addresses and a /8 at sixteen million',
    'GetAllArtifactIndexesReply.indexes':
        'unbounded: #3638 -- one per index row of the artifact, which is '
        'one per version fetched. Versions accumulate for the life of '
        'the artifact',
    'GetAllArtifactsReply.artifacts':
        'unbounded: #3638 -- every artifact in the cluster with its '
        'static row, and the request has no filters at all',
    'GetAllBlobUuidsReply.uuids':
        'unbounded: #3638 -- every blob uuid in the cluster, and the '
        'request has no filters at all. Blobs are the most numerous '
        'object a cluster holds',
    'GetAllInstanceUuidsReply.uuids':
        'unbounded: #3638 -- every instance uuid in the cluster, and the '
        'request has no filters at all',
    'GetAllInstancesReply.instances':
        'unbounded: #3638 -- every instance in the cluster with its '
        'static row, and the request has no filters at all',
    'GetAllNamespaceNamesReply.names':
        'unbounded: #3638 -- every namespace name in the cluster, and '
        'the request has no filters at all',
    'GetAllNetworksReply.networks':
        'unbounded: #3638 -- every network in the cluster with its '
        'static row, and the request has no filters at all',
    'GetAllNodeDaemonStatesReply.data':
        'inherent: one row per daemon of the single node the request '
        "names -- the table is keyed (node_uuid, daemon) and Node's "
        'VALID_DAEMONS is the daemon set. UUID(request.node_uuid) '
        'refuses an empty uuid, so this is never a cluster-wide read',
    'GetAllNodeMetricsReply.items':
        "unbounded: #3638 -- one row per node, carrying that node's "
        'whole metrics payload. The node count is the deployment rather '
        'than the workload, but nothing in the schema caps it and the '
        'per-node payload is the large part',
    'GetAllNodeUuidsReply.uuids':
        'unbounded: #3638 -- every node uuid in the cluster, and the '
        'request has no filters at all. Currently uncalled in tree',
    'GetAllTrustedIssuersReply.issuers':
        'unbounded: #3638 -- every trusted issuer with its static row, '
        'and the request has no filters at all. Issuers are operator '
        'configuration, but no schema or enumeration caps how many an '
        'operator may create',
    'GetBlobContainersReply.container_blob_uuids':
        'bounded: GetBlobContainersRequest.page_size, clamped to '
        'BLOB_ENTRY_PAGE_MAX_ROWS and refused below 1, caps the page and '
        'more_available says whether to ask again with '
        'after_container_blob_uuid as the keyset cursor',
    'GetBlobEntriesReply.entries':
        'bounded: GetBlobEntriesRequest.page_size, clamped to '
        'BLOB_ENTRY_PAGE_MAX_ROWS and refused below 1, caps the page, as '
        'does the BLOB_ENTRY_PAGE_NAME_BYTES budget on names, and '
        'more_available says whether to ask again with after_name as the '
        'keyset cursor',
    'GetBlobHashesReply.hashes':
        'unbounded: #3638 -- GetStaleBlobHashes shares this message and '
        'asks for every hash older than a timestamp cluster-wide, so '
        'the worst case is the whole blob_hashes table. GetBlobHashes '
        "itself is one row per node holding the named blob's hash",
    'GetBlobTransfersReply.transfers':
        'unbounded: #3638 -- one per transfer row of the named blob or '
        'source node. Transfer rows outlive the transfer and are swept '
        'separately, so the count is a function of sweep lag',
    'GetBlobUuidsWithInfoReply.uuids':
        'unbounded: #3638 -- one uuid per blob whose attributes row '
        "carries qemu-img info, which the proto's own comment records "
        'as unbounded in the same way GetObjectsByState is. It is a '
        'positive list deliberately, so a blob with no attributes row '
        'is absent from it and still gets backfilled',
    'GetClusterOperationTargetReply.targets':
        'inherent: one row per target the operation declares, and an '
        "operation's target list is fixed by its operation type in code "
        '-- a hot plug names its instance, its network and its '
        'interface',
    'GetClusterOperationTargetsForObjectReply.targets':
        'unbounded: #3638 -- one row per target row of every operation '
        'that has ever touched the object. pending_only narrows it, but '
        'an older sf-database ignores that field and returns every row, '
        'so the wire size cannot be assumed narrowed',
    'GetClusterOperationsByNodeReply.items':
        'unbounded: #3638 -- one per cluster operation recorded against '
        'the node, with its whole header. Operations accumulate until '
        'the delete sweep reaches them',
    'GetConsumableNamespaceClaimHoldsReply.holds':
        'unbounded: #3638 -- every fitting booking on the shortlisted '
        "nodes crosses the wire -- the proto's own comment says so -- "
        'and the caller keeps the best fit per node and discards the '
        'rest. The count is whatever the claim has booked there',
    'GetConsumedPortsForNodeReply.ports':
        'unbounded: #3638 -- three ports per instance_attributes row '
        'with a placement on this node. The 30000-50000 draw range in '
        'instance.py does not cap the list, because the query filters '
        'on the placement JSON and not on object state, so a row for a '
        'soft-deleted instance still contributes its ports',
    'GetDisplacedNamespaceClaimHoldsReply.holds':
        'unbounded: #3638 -- one per booking left on no node by a '
        'hypervisor leaving service. A node departure displaces every '
        'booking that node held at once, so this is longest exactly '
        'when a node has just gone',
    'GetDnsMasqsReply.dnsmasqs':
        'unbounded: #3638 -- one per dnsmasq record, and both the '
        'namespace and owner filters are optional',
    'GetExpiredBlobUuidsReply.uuids':
        'unbounded: #3638 -- one per blob past its expiry, which is a '
        'function of how far behind the cleaner is rather than of '
        'anything in the schema',
    'GetMappingRulesReply.rules':
        'unbounded: #3638 -- one per mapping rule, and GetAllMappingRules '
        'shares this message with no filter at all',
    'GetNamespaceClaimHoldsReply.holds':
        "unbounded: #3638 -- every hold the claim has booked. The claim's "
        'limits bound the sum of the shapes, not how many rows that sum '
        'is spread across',
    'GetNamespaceClaimsReply.claims':
        'unbounded: #3638 -- one per claim, and an empty namespace in '
        'the request lists every claim on the cluster',
    'GetNetworkFloatingGatewaysReply.gateways':
        'unbounded: #3638 -- one per network with a floating gateway '
        'assigned, and the request has no filters at all. Two short '
        'strings a row, but the row count is the network inventory',
    'GetNetworkInterfacesReply.network_interfaces':
        'unbounded: #3638 -- GetAllNetworkInterfaces shares this message '
        'and has no filters at all, so the worst case is every '
        'interface in the cluster. Asked by instance it would be one '
        'per interface on that instance, and asked by network one per '
        'interface attached to it',
    'GetNodeInstanceVxidsReply.vxids':
        'unbounded: #3638 -- one per distinct network an instance placed '
        'on this node is attached to, so it grows with both the node '
        "instance count and the cluster's network count",
    'GetObjectEventsReply.events':
        'capped: GetObjectEventsRequest.limit caps the reply and the '
        'client wrapper defaults it to 100, but the reply carries no '
        'more-available signal, so a caller cannot tell a full page '
        'from the end of an object history. This is the RPC that failed '
        'most often in #3638',
    'GetObjectsByStateReply.object_uuids':
        'bounded: GetObjectsByStateRequest.page_size caps the reply and '
        'more_available says whether the page stopped early, with '
        'after_uuid as the keyset cursor. page_size 0 keeps the '
        'unbounded reply for callers which need a complement set, so '
        'the bound is opt-in per caller',
    'GetRecentTerminalOpStatesForTargetReply.entries':
        'capped: GetRecentTerminalOpStatesForTargetRequest.limit caps '
        'the reply, but it carries no more-available signal, so a full '
        'page and an exhausted history read alike',
    'GetReferencesReply.references':
        'unbounded: #3638 -- one per reference row. GetStaleReferences '
        'shares this message and asks for every reference older than a '
        'timestamp cluster-wide, so the worst case is the whole '
        'object_references table',
    'GetReservationsForIPAMReply.reservations':
        'unbounded: #3638 -- one per reservation row in the IPAM, each '
        "carrying its whole record. Capped only by the operator's "
        'choice of prefix, exactly as GetAddressesInUse is',
    'GetSchedulerNodeCapacityReply.rows':
        'unbounded: #3638 -- one row per node the reconciler has sized. '
        'Nothing in the schema caps the node count, and the scheduler '
        'reads this on its hot path',
    'GetStaleTranscodedBlobUuidsReply.uuids':
        'unbounded: #3638 -- one per transcoded blob idle longer than '
        'the threshold, which is a function of cleaner lag rather than '
        'of anything in the schema',
    'GetStatelessObjectUuidsReply.object_uuids':
        'unbounded: #3638 -- every object of the type with no '
        'object_states row. The namespace-key leak showed this class of '
        'row reaching four thousand on one cluster',
    'GetUploadsReply.uploads':
        'unbounded: #3638 -- one per upload row, and both the node and '
        'created_before filters are optional. Abandoned uploads '
        'accumulate until the sweep reaches them',
    'HardDeleteObjectsReply.deleted_uuids':
        'inherent: a subset of HardDeleteObjectsRequest.object_uuids, '
        'which the request caps at 1,000, so the reply cannot be longer '
        'than the batch the caller named',
    'ListClusterOperationsForTargetReply.items':
        'unbounded: #3638 -- one per operation that has touched the '
        'target, with its whole header, newest first and with no limit. '
        'An object which is operated on repeatedly accumulates them',
    'ListOrphanedClusterOperationsReply.operations':
        'unbounded: #3638 -- one per operation stranded past the '
        'threshold. A producer failure strands them in bulk, so this is '
        'longest exactly when the sweep matters',
    'ListStuckWorkQueueRowsReply.rows':
        'unbounded: #3638 -- one per work_queue row stuck past the '
        'threshold, with no limit field. The ListUnclaimedWorkQueueRows '
        'sibling in the same proto section is bounded and is the shape '
        'to copy',
    'ListUnclaimedWorkQueueRowsReply.rows':
        'bounded: ListUnclaimedWorkQueueRowsRequest.limit caps the page '
        'and more_available says whether the threshold matched more '
        'than it holds. Added in that shape because a backlog is '
        'exactly when this call is made (#3638)',
    'OverbookedNode.dimensions':
        'inherent: one per capacity dimension over the limit, named as '
        'the counters name them -- cpus, memory_mb, disk_gb -- so at '
        'most three, and never empty. Reached transitively through '
        'ReconcileSchedulerCapacityReply.overbooked_nodes',
    'ReconcileSchedulerCapacityReply.displaced_holds':
        'unbounded: #3638 -- one per booking the pass could not re-book '
        'anywhere. A node leaving service displaces every booking it '
        'held in one pass',
    'ReconcileSchedulerCapacityReply.nodes':
        'unbounded: #3638 -- one scheduler_node_capacity row per node '
        'after the pass, with eleven numbers each. Nothing in the '
        'schema caps the node count',
    'ReconcileSchedulerCapacityReply.overbooked_nodes':
        'unbounded: #3638 -- one per node committed past a limit. Every '
        'node in a cluster can be overbooked at once, and a reconciler '
        'which has fallen behind is when that happens',
    'ReconcileSchedulerCapacityReply.replaced_holds':
        'unbounded: #3638 -- one per booking the pass moved to another '
        'node, which is every unconsumed booking on a node that has '
        'just lost its capacity row',
    'ReleaseInstancePlacementReply.clamps':
        'inherent: one per ledger a floored decrement clamped, and the '
        "ledgers a release touches are named: 'namespace_claim', "
        "'cluster_unclaimed', and a node's used_* and held_* counters",
    'ReleaseInstancePlacementReply.unconsumed_holds':
        'inherent: one per booking the released instance had consumed, '
        'and a booking records exactly one consuming instance, so at '
        'most one per node the release covered',
    'ReleaseNamespaceClaimHoldsReply.clamps':
        'unbounded: #3638 -- one per node whose held_* counters clamped, '
        'and all_holds releases every hold a claim has, so the node set '
        'is every node those holds spread across',
    'ReleaseNamespaceClaimHoldsReply.released':
        'unbounded: #3638 -- one per hold released, and all_holds asks '
        'for every hold the claim has rather than the named ones, which '
        'is what a claim delete or lapse sends',
    'UpdateNamespaceClaimReply.dimensions':
        'inherent: one per allocation dimension the grow guard weighs '
        '-- cpus, memory_mb, disk_gb',
    'UpdateNamespaceClaimReply.released_holds':
        'unbounded: #3638 -- the bookings a shrink gave back, which is '
        'however many rows sat above the new limit. A shrink releases '
        'bookings rather than being refused for them, so one request '
        "can return every hold of the claim",
}


def _repeated_reply_fields() -> dict[str, str]:
    """Every repeated field reachable from a DatabaseService reply.

    Returns a map of 'MessageName.field_name' to the declaring
    message's full name, so a failure names where to look. The walk is
    transitive through non-repeated submessages, which is how a
    repeated field declared on a message that is never itself a reply
    type is reached.
    """
    service = database_pb2.DESCRIPTOR.services_by_name['DatabaseService']
    found: dict[str, str] = {}
    visited: set[str] = set()

    def walk(message) -> None:
        if message.full_name in visited:
            return
        visited.add(message.full_name)

        for field in message.fields:
            if field.message_type is not None:
                # protobuf generates a map field as a repeated entry
                # message, so a map reports is_repeated. No reply field
                # is a map today, which makes this exclusion a no-op
                # right now; it is here so that adding one does not
                # silently enter the registry as a list. A map is not
                # one: its size is its key space and it is read by key,
                # so it needs its own reasoning rather than a list's.
                if field.message_type.GetOptions().map_entry:
                    continue

            # FieldDescriptor.label does not exist in the pinned
            # protobuf, so the repeatedness test is is_repeated.
            if field.is_repeated:
                key = f'{message.name}.{field.name}'
                if found.get(key, message.full_name) != message.full_name:
                    raise AssertionError(
                        f'{key} names both {found[key]} and {message.full_name}')
                found[key] = message.full_name

            if field.message_type is not None:
                walk(field.message_type)

    for method in service.methods:
        walk(method.output_type)
    return found


class ReplyFieldBoundsInventoryTestCase(base.ShakenFistTestCase):
    def test_no_unregistered_field(self):
        fields = _repeated_reply_fields()
        unregistered = {
            name: declared_in for name, declared_in in fields.items()
            if name not in REPLY_FIELD_BOUNDS
        }
        self.assertEqual(
            {}, unregistered,
            'These repeated fields are reachable from a DatabaseService '
            'reply and are not registered in REPLY_FIELD_BOUNDS. A '
            'repeated reply field is the only way a reply grows without '
            'limit, so each one needs a disposition from DISPOSITIONS '
            'and a written reason. Bounded when a request field caps it '
            'and the reply says whether more is available, capped when '
            'it is capped with no such signal, inherent when something '
            'the code owns fixes the size -- name that structure -- and '
            'otherwise unbounded, naming the issue which tracks it. See '
            '#3638.')

    def test_no_registered_field_has_been_removed(self):
        fields = _repeated_reply_fields()
        stale = sorted(
            name for name in REPLY_FIELD_BOUNDS if name not in fields)
        self.assertEqual(
            [], stale,
            'These fields are registered in REPLY_FIELD_BOUNDS but the '
            'descriptor walk no longer finds them. Delete their '
            'entries: the registry is the inventory of what this tier '
            'can send, and an entry which outlives its field makes the '
            'remaining work look larger than it is.')

    def test_every_entry_carries_a_disposition(self):
        for name, reason in REPLY_FIELD_BOUNDS.items():
            self.assertTrue(
                reason.startswith(DISPOSITIONS),
                f'{name} needs a reason beginning with one of '
                f'{", ".join(DISPOSITIONS)}')

    def test_the_walker_finds_the_reply_surface(self):
        # The negative control for the descriptor reader itself. A
        # reader which silently matched nothing -- a renamed service, a
        # repeatedness test which stopped being true of any field --
        # would make every assertion above pass with an empty set on
        # both sides.
        fields = _repeated_reply_fields()
        self.assertGreater(
            len(fields), 60,
            'the descriptor walk found almost nothing of the reply surface')

        # One top-level field and one reached only transitively, so a
        # walk which stopped recursing is caught as well as one which
        # stopped walking.
        self.assertIn('GetObjectsByStateReply.object_uuids', fields)
        self.assertIn('OverbookedNode.dimensions', fields)
        self.assertEqual(
            'shakenfist.protos.OverbookedNode',
            fields['OverbookedNode.dimensions'])
