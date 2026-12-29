from typing import Any
from typing import Optional


class HTTPError(Exception):
    ...


class VersionSpecificationError(Exception):
    ...


# MariaDB
class MariaDBIncompatibleError(Exception):
    """The connected MariaDB server is incompatible with this SF release."""


class SchemaVersionMismatchError(Exception):
    """The MariaDB schema version does not match what this SF release expects."""


# Configuration
class NoNetworkNode(Exception):
    ...


class NotOnNetworkNode(Exception):
    """A network-node-only ``_apply_*`` method was invoked on a host that
    is not the node configured as the network node. The cluster-wide
    effect of these methods (dnsmasq config, NAT/floating-IP rules,
    network-namespace state) only lives on the network node, so calling
    them elsewhere silently does nothing -- which used to manifest as DNS
    lookups missing entries and floating IPs not appearing, with no
    error. Raising at the call site instead surfaces the bug
    immediately.
    """
    ...


# Objects
class ObjectException(Exception):
    ...


class InvalidStateException(ObjectException):
    ...


class NoStateTransitionsDefined(ObjectException):
    ...


class MultipleObjects(ObjectException):
    ...


class UpgradeException(ObjectException):
    ...


class ObjectFromNewerNodeException(UpgradeException):
    """A stored object's version is higher than this node understands.

    There is no downgrade step and never will be, so this is not a
    missing upgrade step: it is the old half of a rolling upgrade
    reading a row an already-upgraded node wrote.
    """


class InvalidObjectPrefilter(ObjectException):
    ...


class UnservableFilterCriteria(ObjectException):
    """Raised when a find asks for a filter its table cannot serve.

    Every ObjectFilterCriteria field is a column on some per-type
    table and not on others -- ``name`` and ``namespace`` do not exist
    on ``network_interfaces``, and ``network_uuid`` does not exist on
    ``artifacts``. Applying only the fields which happen to match
    would answer the query a caller did not ask, with *more* rows than
    they asked for, which is how a scoping mistake becomes a
    disclosure. Refusing is the only safe answer, and it is a caller
    bug rather than a database condition (issue 4947).
    """
    ...


# Instance
class InstanceException(Exception):
    ...


class InstanceNotInDBException(InstanceException):
    ...


class InstanceBadDiskSpecification(InstanceException):
    ...


class NVRAMTemplateMissing(InstanceException):
    ...


class UEFIFirmwareUnavailable(InstanceException):
    ...


class InvalidLifecycleState(InstanceException):
    ...


class InstancePowerOnFailed(InstanceException):
    """Every attempt to start an instance's domain failed.

    The message is the last attempt's error.
    """


class InstancePowerOffFailed(InstanceException):
    """destroy() failed and the instance's domain is still running, or its
    state could not be read afterwards.

    The message is destroy()'s error.
    """


class NoSuchChannel(InstanceException):
    ...


class VsockCIDAllocationFailed(InstanceException):
    """No free vsock CID was found within the allocator's bounds.

    The pool is four billion values wide, so this is not a report of a
    full pool. It means mariadb.is_vsock_cid_in_use() answered "in use"
    to every draw, which in practice is its documented fail-safe answer
    for a read that did not happen. Failing the instance start is the
    point: the allocator holds a cluster-wide lock, and spinning there
    until the database returns blocks every other allocation in the
    cluster (issue 5208).
    """


# Scheduler
class SchedulerException(Exception):
    """A scheduling attempt which did not produce a placement.

    ``stage`` names the point in the scheduling decision which refused,
    so a caller can tell one refusal from another without parsing the
    message. For the filter path it is the scheduler filter's name
    (``sufficient_idle_cpu``, ``sufficient_free_disk`` and friends, set
    by Scheduler._log_and_raise_on_error()); for a refusal by the
    capacity guard it is ``capacity_guard``. It defaults to the empty
    string so it is never absent -- a handler which finds it empty
    should say ``unknown`` rather than fail, because failing to produce
    a refusal is worse than producing a vague one.

    The stage is an attribute and not a substring of the message
    because the REST API publishes it as a machine-readable field.
    Nothing may re-derive it by parsing str(exception): that would make
    the message prose load-bearing, which the structured field exists
    to prevent.

    ``shape`` names *which* member of a requested set of shapes the
    refusal was walking, as its index in the list the caller handed
    over. A set is placed all or nothing, so a caller told only the
    stage knows that something did not fit but not what, and a request
    carrying several shapes cannot act on that. It is None where the
    refusal was not walking a set member at all, which is every
    refusal raised outside the set placement walk.

    The index rides on the exception rather than being worked out
    afterwards by asking the pipeline smaller questions, because every
    caller which reports a refusal needs it -- a booking which cannot
    be made has to name the shape as well as the stage -- and because
    re-deriving it means walking the pipeline again on the path which
    has just failed.
    """

    def __init__(self, *args: Any, stage: str = '',
                 shape: Optional[int] = None) -> None:
        super().__init__(*args)
        self.stage: str = stage
        self.shape: Optional[int] = shape


class CandidateNodeNotFoundException(SchedulerException):
    ...


class LowResourceException(SchedulerException):
    ...


class AffinityConstraintUnsatisfiable(LowResourceException):
    """No candidate node satisfies a hard affinity constraint.

    A subclass of LowResourceException rather than a sibling, because
    preflight catches LowResourceException to redirect an instance to
    another node, and that is exactly the right behaviour for a
    constraint some other node may satisfy. A sibling would escape that
    handler as a traceback.

    The create path distinguishes them, because the two mean different
    things to a caller: LowResourceException is 507, the cluster is
    full, while this is 409, the request conflicts with the current
    state of the cluster. Answering 507 here would tell an operator to
    add capacity for a tag nothing carries.
    """


class CapacityAdmissionDenied(SchedulerException):
    """The atomic placement admission refused to place an instance.

    Raised by ``Instance.place_instance()`` when
    ``mariadb.admit_instance_placement()`` reports a guarded capacity
    UPDATE which matched no row: the instance was not placed and no
    counter moved. ``failing_stage`` names the guard which refused
    ('cluster', 'claim' or 'node') and ``dimensions`` carries the
    per-dimension limit/used/requested numbers read back after the
    rollback, so a caller walking the scheduler's candidate list can
    say why each candidate was refused.

    ``claim_uuid`` is the namespace capacity claim which refused, and is
    the thing an operator has to grow, so a refusal which cannot name it
    cannot be acted on. It is empty on every other stage, and empty is a
    real answer rather than a missing one: a node or cluster denial has
    no claim to name, and a claim denial whose claim was deleted between
    the guarded UPDATE and the read-back has none left to name either.
    Callers test for the name rather than for a value, the convention
    the admission reply's own ``claim_uuid`` field already follows,
    which is also why it is defaulted here: a node or cluster denial
    would otherwise have to pass an empty string to say nothing.

    A denial is not a failure: it means the cluster is full, not that
    the database was unreachable. Those are told apart by the RPC's
    separate ``success`` and ``admitted`` fields, and the unreachable
    case raises WriteException instead."""

    def __init__(self, failing_stage: str,
                 dimensions: list[dict[str, Any]],
                 claim_uuid: str = '') -> None:
        super().__init__(failing_stage)
        self.failing_stage = failing_stage
        self.dimensions = dimensions
        self.claim_uuid = claim_uuid

    def __str__(self) -> str:
        exceeded = [d['dimension'] for d in self.dimensions
                    if d.get('exceeded')]
        if not exceeded:
            exceeded = [d['dimension'] for d in self.dimensions]
        if not exceeded:
            return f'{self.failing_stage} capacity guard refused placement'
        return (f'{self.failing_stage} capacity guard refused placement: '
                f'{", ".join(exceeded)}')

    @property
    def demand_only(self) -> bool:
        """True when only the D13 demand feedforward refused this node.

        The demand term exists to spread correlated placement bursts
        across nodes, not to bound capacity, so a walker whose every
        candidate was refused on demand alone may retry the walk with
        the demand clause waived: real capacity was free everywhere,
        and there is no quieter node to spread to. A denial with any
        real dimension exceeded (or from the cluster or claim stage,
        which have no demand term) must never be waived."""
        if self.failing_stage != 'node':
            return False
        exceeded = {d['dimension'] for d in self.dimensions
                    if d.get('exceeded')}
        return exceeded == {'demand'}


# Database
class DatabaseException(Exception):
    ...


class DatabaseUnavailable(DatabaseException):
    """Raised when a database request produced no usable answer.

    The direct use is an unreachable database service: retries on
    UNAVAILABLE, DEADLINE_EXCEEDED or CANCELLED exhausted.
    DatabaseCallFailed below is the narrower case where the tier did
    answer and the answer was a failure; it subclasses this one so
    that every caller which already tolerates "the database did not
    answer me" tolerates that too.

    Deliberately not a grpc.RpcError subclass. It was introduced so the
    mariadb.py client wrappers, which then mapped an RpcError to
    "object not found" return values, let it propagate to callers
    instead -- a database which could not answer must not be
    indistinguishable from a missing object (issue 3373). Since issue
    5019 no wrapper catches a raw RpcError at all, so the separation is
    no longer what carries the property; the wrappers which still
    report a failed read distinguishably catch DatabaseCallFailed by
    name, and see "silence is not success" in
    docs/developer_guide/coding_rules.md for the full list."""
    ...


class DatabaseCallFailed(DatabaseUnavailable):
    """Raised when a database call failed for a non-retryable reason.

    The tier was reachable and answered with a status code which no
    retry can improve: INTERNAL (a servicer raised), INVALID_ARGUMENT
    (our request was malformed), RESOURCE_EXHAUSTED (the reply did not
    fit inside the message limit), UNKNOWN, and the rest. None of those
    mean the object is absent, which is what the wrappers would
    otherwise have reported, so this is raised in their place
    (issue 3373).

    UNIMPLEMENTED is included (issue 5019). It is how an sf-database
    older than an RPC answers, so for the wrappers with a mixed-version
    fallback it is a condition to handle rather than a fault -- but it
    is still a call which did not happen, and the wrappers without a
    fallback must not report it as a missing object either. Those which
    have one test ``code()`` below for it.

    ``code()`` is a method rather than an attribute deliberately: it
    mirrors ``grpc.RpcError.code()``, which is what let the
    mixed-version handlers move onto this exception without changing
    how they read the status code.
    """

    def __init__(self, message: str, code: Any = None) -> None:
        super().__init__(message)
        self._code = code

    def code(self) -> Any:
        """The gRPC status code the call failed with, or None."""
        return self._code


class LockException(DatabaseException):
    ...


class LockWaitAbandoned(LockException):
    """Raised when a wait for a cluster lock is given up on because the
    reason the caller wanted it has gone away -- an image fetch whose
    instance has been deleted while it queued behind another fetch of
    the same artifact, say (issue 5286). Distinct from the timeout
    ``LockException`` because nothing failed: the work is no longer
    wanted, so a caller which treats a failed acquisition as a failure
    of the work must not treat this one that way."""
    ...


class LockNotHeld(LockException):
    """Raised when a caller tries to release or refresh a cluster lock
    that the database does not record them as holding -- typically
    because the lease expired and another node stole it."""
    ...


class NodeLockTimeout(LockException):
    """Raised only when a caller asked for a bounded wait on a node
    lock (NodeLock(..., timeout=...), or get_lock(node_timeout=...))
    and the lock was not granted before that timeout elapsed. The
    default, unbounded wait, never raises this."""
    ...


class WriteException(DatabaseException):
    ...


class StateWriteFailed(WriteException):
    """Raised when the database service answered but reported an object
    state write as failed. The common cause is transient (an InnoDB
    deadlock or lock wait timeout whose bounded server-side retries were
    exhausted), so dispatchers treat this like DatabaseUnavailable and
    leave the work item claimed for the stuck-row reaper to re-queue.
    Resolving the item instead orphans the operation in 'queued', where
    the enqueue-side dedup adopts it forever (issue 4273)."""
    ...


class ReadException(DatabaseException):
    ...


class BadObjectVersion(DatabaseException):
    ...


# Database request arguments
#
# A caller's argument mistake, raised before any work is attempted. Each
# is a ValueError subclass, so callers which already catch ValueError
# around these validators are unaffected, and each is a distinct type so
# that a database servicer handler can catch the one fault it reports as
# an argument error rather than every ValueError its body can raise. See
# "an arm which blames the caller catches the caller's own exception
# type" in docs/developer_guide/coding_rules.md (issue 5074).
class DatabaseArgumentError(ValueError):
    """The caller passed an argument the database layer refuses."""
    ...


class RelationshipValueTooLong(DatabaseArgumentError):
    """A relationship_value wider than the column which has to store it.

    Written once and then unreadable, because every read builds an
    ObjectReference from the row (issue 4559), so the write refuses.
    """
    ...


class InvalidClaimState(DatabaseArgumentError):
    """A claim coverage state a claim listing cannot filter on."""
    ...


class NoHoldsNamed(DatabaseArgumentError):
    """A hold release which named no holds and did not ask for all of them.

    Refused rather than widened: releasing everything a caller did not
    ask for cannot be undone.
    """
    ...


class FederationException(Exception):
    """An identity token could not be turned into a grant.

    Subclassed rather than flattened so the exchange endpoint can
    decide what to tell an unauthenticated caller and what to keep to
    the audit log: which claim failed is useful to a namespace owner
    reading their events, and an oracle to somebody probing.
    """


class UntrustedIssuer(FederationException):
    """No configured trusted issuer matches the token's iss claim."""


class TokenValidationFailed(FederationException):
    """Signature, audience, issuer, or lifetime verification failed."""


class ClaimMismatch(FederationException):
    """The token is genuine, but does not satisfy the rule's claims."""


class TokenReplayed(FederationException):
    """This token has already been exchanged through this rule.

    Per (token, rule) rather than per token: exchanging one identity
    against two rules to reach two namespaces is a legitimate pattern
    the CI conductor design depends on, while re-exchanging the same
    identity against the same rule is not.
    """


class RateLimited(FederationException):
    """Too many federated exchange attempts from one source address."""


class JWKSTrustAnchorUnusable(FederationException):
    """FEDERATION_JWKS_CA_BUNDLE names a file which cannot be loaded.

    Deliberately not a TokenValidationFailed. This is our
    misconfiguration and not the caller's token, and answering 401
    would tell somebody holding a perfectly good token that it had been
    rejected, sending them to their identity provider to look for a
    fault which is in our config file. The exchange answers 503.
    """


class OIDCDiscoveryFailed(FederationException):
    """An issuer's OpenID Connect discovery document could not be used.

    Covers both the fetch and the document: an unreachable provider, a
    redirect we will not follow, a body too large or not JSON, a
    document whose issuer member names somebody other than the issuer we
    asked about, or a jwks_uri which is missing or not https.

    A FederationException subclass rather than a flattened one, for the
    reason that family is subclassed in the first place: the endpoint
    decides what to tell which caller. An administrator configuring an
    issuer needs the whole message, because it is how they tell which of
    a dozen plausible mistakes they made, while the exchange endpoint
    answers callers holding no Shaken Fist credential and must not
    become an oracle for how a cluster's identity providers are
    configured.
    """


class CorruptMappingRule(DatabaseException):
    """A mapping rule's policy columns could not be decoded.

    Raised rather than defaulted because the columns are NOT NULL and
    are written only by us, so an absent value means the row is
    damaged. An empty bound_claims dict would be a matcher set that
    matches every token, which is the one thing a rule must never
    silently become.
    """


class PreExistingReadOnlyCache(DatabaseException):
    ...


class PrefixNotInCache(DatabaseException):
    ...


class CannotEnqueueWork(DatabaseException):
    ...


# Virt
class VirtException(Exception):
    ...


class NoDomainException(VirtException):
    ...


class InvalidDomainXML(VirtException):
    ...


class InvalidKeyName(VirtException):
    """A console keystroke request named a key Shaken Fist cannot send.

    Raised by shakenfist.util.keymap while translating names and text
    into the Linux keycodes libvirt's send-key takes. The API turns it
    into a 400 naming the offending key, because the alternative is
    libvirt refusing a keycode list and saying nothing about which
    element of the caller's request produced it.
    """


# Config
class FlagException(Exception):
    ...


# Images
class ImagesCannotShrinkException(Exception):
    ...


class ImageMissingFromCache(Exception):
    ...


# Tasks
class TaskException(Exception):
    ...


class UnknownTaskException(TaskException):
    ...


class NoURLImageFetchTaskException(TaskException):
    ...


class NoInstanceTaskException(TaskException):
    ...


class NoNetworkTaskException(TaskException):
    ...


class NoNetworkInterfaceTaskException(TaskException):
    ...


class NetworkNotListTaskException(TaskException):
    ...


# Networks
class NetworkException(Exception):
    ...


class DeadNetwork(NetworkException):
    ...


class CongestedNetwork(NetworkException):
    ...


class NoInterfaceStatistics(NetworkException):
    ...


class NetworkMissing(NetworkException):
    ...


class InvalidAddress(NetworkException):
    ...


class NatOnlyNetworksShouldNotHaveDnsMasq(NetworkException):
    ...


class CannotAssignFloatingGateway(NetworkException):
    ...


# NetworkInterface
class NetworkInterfaceException(Exception):
    ...


class NetworkInterfaceAlreadyFloating(NetworkInterfaceException):
    ...


class NetworkInterfaceCollision(NetworkInterfaceException):
    """The interface row was refused by a UNIQUE constraint: its MAC on
    that network, or its device index on that instance, is already held
    by a live interface. Raised only when the insert was refused, so a
    caller catching it knows no row exists for the interface -- which
    is what makes it safe to release the address reserved for it. A
    database which could not be reached raises DatabaseUnavailable
    instead, where nothing is known about the row."""
    ...


# Artifacts
class ArtifactException(Exception):
    ...


class TooManyMatches(ArtifactException):
    ...


class ArtifactHasNoBlobs(ArtifactException):
    ...


class ArtifactHasNoNamespace(ArtifactException):
    ...


class LabelHierarchyTooDeep(ArtifactException):
    ...


class InvalidMaxVersions(ArtifactException):
    """A max_versions which is not a whole number of versions to keep.

    Carries a message suitable for returning to an API caller: every
    raising site is reached from a request body.
    """
    ...


# Blobs
class BlobException(Exception):
    ...


class BlobMissing(BlobException):
    ...


class BlobDeleted(BlobException):
    ...


class BlobFetchFailed(BlobException):
    ...


class BlobDependencyMissing(BlobException):
    ...


class BlobsMustHaveContent(BlobException):
    ...


class BlobAlreadyBeingTransferred(BlobException):
    ...


class BlobTransferSetupFailed(BlobException):
    ...


class BadCheckSum(BlobException):
    ...


class NoPublishedCheckSum(BlobException):
    """A fetch was refused because nothing could verify it.

    Distinct from BadCheckSum, which means a digest was read and the
    download did not match it. This means no digest could be read at
    all, and config.REQUIRE_IMAGE_CHECKSUM says that is a refusal
    rather than an unverified fetch.
    """


class BlobSizeCannotChange(BlobException):
    ...


# Events
class EventException(Exception):
    ...


class InvalidEventType(EventException):
    ...


class CorruptEventChunk(EventException):
    ...


# IPAM
class IPAMException(Exception):
    ...


class InvalidIPAMAddress(IPAMException):
    ...


# Nodes
class NodeException(Exception):
    ...


class NodeShouldExist(NodeException):
    ...


class NoSuchDaemon(NodeException):
    ...


class NoSuchDaemonState(NodeException):
    ...


# Lockless update failures
class LocklessUpdateFailed(Exception):
    ...


# gRPC call failures
class gRPCException(Exception):
    ...


# Authentication exceptions
class AuthException(Exception):
    ...


class CannotParseJWTIdentity(AuthException):
    ...


class NamespaceMissing(AuthException):
    ...


class InvalidNamespaceName(AuthException):
    ...


# Utility exceptions
class MissingNodeLockSocket(Exception):
    ...


class TruncatedNodeLockResponse(Exception):
    ...


class UnknownNodeLockReplyException(Exception):
    ...


class NodeLockUnavailable(LockException):
    """This node's nodelock daemon could not be reached.

    Deliberately distinct from a peer node being unreachable: this is
    the node's own privileged lock daemon, on a local Unix socket, so
    the caller's request cannot be served here and saying anything
    about peers would be the wrong sentence (issue 4161).

    A LockException, as NodeLockTimeout is: either way the caller did
    not get the lock, and a handler which skips an item it cannot lock
    should skip this one too rather than abort its whole pass.
    """
    ...


class DHCPProbeFailed(Exception):
    """The DHCP readiness probe could not be run.

    Not the same fact as dnsmasq not answering, which is the probe
    running and hearing nothing. Only that one is a reason to rebuild
    a network; a probe which cannot run says nothing about dnsmasq.
    """
    ...


class DHCPProbeLoopbackDown(DHCPProbeFailed):
    """The probe could not be run because the namespace's lo is down.

    The one reason a probe cannot run which the caller can repair, and
    must: a namespace built before networks were created with lo up
    keeps it down, and nothing else brings it up without a rebuild.
    """
    ...


class MissingPrivExecSocket(Exception):
    ...


class TruncatedPrivExecResponse(Exception):
    ...


class UnknownPrivExecReplyException(Exception):
    ...


class EnableNATFailed(Exception):
    """A network's namespace NAT rules could not be installed.

    Carries the EnableNATReply error details, which name the rule
    iptables refused and repeat its own complaint about it. Without
    them the ErrorReport an operator eventually reads records
    ``network.nat.enable_failed`` and nothing else, which does not
    distinguish a missing conntrack match from a namespace which has
    gone away (issue 3662).
    """

    def __init__(self, error: str, error_text: str,
                 network_uuid: str) -> None:
        super().__init__(
            f'{error}: {error_text} (network={network_uuid})')
        self.error = error
        self.error_text = error_text
        self.network_uuid = network_uuid


class EnsureMeshFailed(Exception):
    ...


class AddFloatingIPFailed(Exception):
    ...


class RemoveFloatingIPFailed(Exception):
    ...


class CreateVXLANInterfaceFailed(Exception):
    ...


class CreateNetworkNamespaceFailed(Exception):
    ...


class HashFailed(Exception):
    """The privexec hash file helper failed to hash a file.

    Carries the HashFileReply error details so that callers can tell a
    missing file apart from a failing hasher or dying disk (issue 3744).
    """

    def __init__(self, error: str, error_text: str, path: str,
                 algorithm: str) -> None:
        super().__init__(
            f'{error}: {error_text} (path={path}, algorithm={algorithm})')
        self.error = error
        self.error_text = error_text
        self.path = path
        self.algorithm = algorithm


class ListingInterfaceAddressesFailed(Exception):
    ...


class OperationTimeout(Exception):
    """Raised when a cluster operation does not reach a terminal state
    within the requested timeout."""
    ...


class ClusterOperationEnqueueFailed(Exception):
    """Raised when a cluster operation could not be written to the
    database, so the work it describes will never happen.

    This must never be swallowed. The create_and_enqueue() wrappers
    return an operation uuid to their caller, and an API request which
    returns a uuid for an operation that was never written hands the
    client a phantom to poll while the work is silently dropped
    (issue 3631)."""
    ...


class InvalidCoalescibleEnqueue(Exception):
    """Raised when a task declared coalescible is enqueued somewhere the
    coalescing key cannot distinguish it from a sibling doing different
    work.

    Neither dedup path keys on the queue -- ``cluster_operations`` has no
    queue column -- so the coalescing key has to do that job instead. It
    does on the cluster-wide network-node queue, where a single worker
    drains everything, and on a per-node queue when the key names
    ``node_uuid``, the operation carries one and the family is
    ``network`` (the queue family decides which dispatcher drains it).
    A coalescible task enqueued anywhere else is folded across nodes and
    one host's work is silently never applied. This is a programming
    error in the declaration or the call site, not a runtime condition,
    and it is raised rather than logged because the damage it prevents
    (a stale FDB on one hypervisor) is invisible until something else
    fails much later."""
    ...


class CoalescingUnavailable(Exception):
    """Raised when the database service cannot answer a coalescing query.

    Today that means only one thing: a rolling upgrade in which the
    ``sf-database`` on the other end predates the V2 coalescing RPCs
    and answers ``UNIMPLEMENTED``. It is a distinct exception rather
    than a ``None``/``[]`` return so the fold can record
    ``coalescing_unavailable`` instead of ``ran`` with nothing folded.
    Those two are indistinguishable in ``queue-wait-report.py``
    otherwise, and "a fold that ran and matched nothing" reading the
    same as "coalescing is switched off" is exactly the ambiguity
    #3878 hid behind for three months.

    Callers catch it. It never propagates to a user: the enqueue side
    treats it as "no existing op" and inserts one, the fold side skips
    and runs the task. Losing the optimisation for the length of an
    upgrade is the intended outcome. A fallback to the V1 RPCs is not:
    an old server ignores the wider key and folds on the network alone,
    which is exactly the silent cross-node fold the V2 RPC names exist
    to turn into a loud ``UNIMPLEMENTED``."""
    ...


class HardDeleteBatchUnavailable(Exception):
    """Raised when the database service cannot hard delete in batches.

    As with ``CoalescingUnavailable``, that means a rolling upgrade in
    which the ``sf-database`` on the other end predates the
    ``HardDeleteObjects`` RPC and answers ``UNIMPLEMENTED``. It is a
    distinct exception rather than the ``None`` every other failure
    returns because it calls for a different response: a failed batch
    deleted nothing and is tried again later, while an unavailable one
    can be done now, one object at a time, with
    ``mariadb_hard_delete.hard_delete_objects_per_call()`` against the same server.

    Callers catch it. It never propagates to a user."""
    ...


class NetworkOperationFailed(Exception):
    """Raised by ``op.raise_for_error()`` when a cluster operation
    reached ``STATE_ERROR``. Carries the persisted ``ErrorReport`` as
    an attribute so callers can branch on its stable ``code`` field."""

    def __init__(self, error_report: Any) -> None:
        super().__init__()
        self.error_report = error_report

    def __str__(self) -> str:
        return f'{self.error_report.code}: {self.error_report.message}'


class ProcessExecutionError(Exception):
    def __init__(self, stdout: Any = None, stderr: Any = None,
                 exit_code: Any = None, cmd: Any = None) -> None:
        super().__init__(stdout, stderr, exit_code, cmd)
        self.exit_code = exit_code
        self.stderr = stderr
        self.stdout = stdout
        self.cmd = cmd


class InvalidAPIDeclaration(Exception):
    """An endpoint's swagger_helper() parameter declaration is malformed.

    Raised at import time. These declarations describe the published
    API and are the input to request validation, so a malformed one
    must stop the process rather than produce a wrong specification.
    """


class InvalidSchemaDeclaration(Exception):
    """A Pydantic schema field cannot be turned into a column.

    Raised while a table definition is being built, which happens on
    first use of that table, so a malformed declaration stops the
    process rather than producing a column that cannot hold what the
    model accepts.
    """
