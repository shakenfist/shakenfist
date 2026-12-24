import os
import time
import uuid
from collections import defaultdict
from typing import Any, Optional, Union

import semver
from cryptography import x509
from cryptography.x509.oid import NameOID
from shakenfist_utilities import logs  # noreorder

from shakenfist import mariadb
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.baseobject import DatabaseBackedObjectIterator as dbo_iter
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import GiB
from shakenfist.constants import NODE_ACTIVE_STATES
from shakenfist.eventlog import add_event
from shakenfist.exceptions import DatabaseUnavailable
from shakenfist.exceptions import NoSuchDaemon
from shakenfist.exceptions import NoSuchDaemonState
from shakenfist.schema.node_attributes import NodeAttributesData
from shakenfist.schema.node_data import NodeData
from shakenfist.schema.object_reference import references_to_grouped_dict
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.util import callstack as util_callstack
from shakenfist.util import general as util_general


LOG, _ = logs.setup(__name__)


# The SPICE server certificate a hypervisor presents on its TLS console
# port. Provisioned by the deploy's internal_ca role; absent on nodes
# that do not run SPICE instances.
SPICE_SERVER_CERT_PATH = '/etc/pki/libvirt-spice/server-cert.pem'

# OpenSSL short names for the subject attributes the SPICE host-subject
# verifier accepts, per shakenfist-spice-protocol's host_subject module
# (which replicates spice-common). Any other attribute type cannot be
# expressed in a matchable host-subject string.
_SPICE_SUBJECT_SHORT_NAMES = {
    NameOID.COUNTRY_NAME: 'C',
    NameOID.STATE_OR_PROVINCE_NAME: 'ST',
    NameOID.LOCALITY_NAME: 'L',
    NameOID.ORGANIZATION_NAME: 'O',
    NameOID.ORGANIZATIONAL_UNIT_NAME: 'OU',
    NameOID.COMMON_NAME: 'CN',
    NameOID.DOMAIN_COMPONENT: 'DC',
    NameOID.EMAIL_ADDRESS: 'emailAddress',
}


# Distinct reasons we have already warned about while reading this
# node's SPICE certificate subject, so a permanent condition is not
# re-reported forever.
#
# observe_this_node() calls read_spice_server_cert_subject() every 15
# seconds and both sentinel daemons run it, so an unthrottled warning
# here is eight identical lines a minute for the life of the node --
# and every one of them is shipped to Loki. The causes below are all
# permanent until an operator intervenes (a certificate is reissued, a
# file is repaired), so the first occurrence is the whole signal and
# the repeats are noise which buries it.
#
# Keyed by reason rather than being a single flag, so a second,
# different problem still gets its own line. Process-local: a daemon
# restart deliberately re-reports, which is when an operator is most
# likely to be looking.
#
# Cleared whenever a read succeeds, so the throttle covers one episode
# rather than the life of the process. Without that, an operator who
# reissues a certificate and later regresses to the same cause gets no
# second warning until a restart -- and "host-subject pinning has just
# been disabled for this node again" is exactly the event that must not
# be swallowed.
_SPICE_SUBJECT_WARNED: set[str] = set()


# ObjectIdentifier._name is private API in cryptography, and it is used
# deliberately: it yields the human name an operator needs to recognise
# the offending attribute ("serialNumber"). The public alternative,
# NameAttribute.rfc4514_attribute_name, returns the dotted string for
# anything outside its own short-name table -- '2.5.4.5' for
# serialNumber on cryptography 50.0.1 -- which is exactly the value we
# already log as the oid field, so it would cost the diagnosis and buy
# nothing. The read is getattr-guarded and
# test_unnameable_attribute_warns_once_and_names_the_oid asserts the
# name reaches the message, so an upstream removal surfaces in CI
# rather than in production.
def _spice_subject_attribute_name(oid: x509.ObjectIdentifier) -> Optional[str]:
    """The human name cryptography has for an OID, or None if it has none.

    For an OID outside its own table cryptography does not return None:
    _name is a property yielding the literal string 'Unknown OID'. That
    is truthy, so a naive `or` fallback never fires and the placeholder
    reaches the structured 'attribute' field -- the field an operator
    groups a Loki query on, where a constant string is worse than a
    null because it looks like a name. Map it back to None so callers
    can omit the field or substitute the dotted string.
    """
    name = getattr(oid, '_name', None)
    if name == 'Unknown OID':
        return None
    return name


def _warn_spice_subject_once(reason: str, fields: dict[str, Optional[str]],
                             message: str) -> None:
    """Log a SPICE subject warning the first time each reason occurs."""
    if reason in _SPICE_SUBJECT_WARNED:
        return
    _SPICE_SUBJECT_WARNED.add(reason)
    LOG.with_fields(fields).warning(message)


def _spice_host_subject_from_cert(cert: x509.Certificate) -> Optional[str]:
    """Render a certificate subject as a SPICE host-subject string.

    The verifier compares the certificate subject attribute-by-attribute
    in the order they appear in the certificate, requiring the same
    count, types, and (case- and whitespace-normalised) values. The
    string must therefore list the attributes in that same order, using
    the OpenSSL short names, with backslash and comma escaped in values.
    Returns None if the subject is empty, carries an attribute we cannot
    name, or carries a value we cannot render, since none of those can
    produce an exact, matchable rendering (and a partial one would
    wrongly reject the backend).

    Returning None fails open: spice_server_cert_subject becomes None,
    kerbside's scrape sets host_subject to None, and the proxy will
    accept any node in the cluster as any other hypervisor, because
    every hypervisor's certificate is signed by the same cluster CA.
    That is the documented design choice (see
    docs/operator_guide/vdi_console_tokens.md) -- an unrenderable
    subject must not take consoles away -- but it used to happen with
    no log line at all, so an operator had no way to discover it. On a
    PKI which qualifies subjects with a serialNumber, a dnQualifier or
    a custom OID this fires on every node at once, silently disabling
    pinning cluster-wide. Hence the warning; the behaviour is
    unchanged.
    """
    parts = []
    for attr in cert.subject:
        short = _SPICE_SUBJECT_SHORT_NAMES.get(attr.oid)
        if short is None:
            oid = attr.oid.dotted_string
            name = _spice_subject_attribute_name(attr.oid)
            _warn_spice_subject_once(
                'unnameable:%s' % oid,
                {'path': SPICE_SERVER_CERT_PATH, 'oid': oid,
                 'attribute': name},
                'SPICE certificate subject carries attribute %s (%s), '
                'which has no SPICE host-subject short name. Host-subject '
                'pinning is disabled for this node.' % (name or oid, oid))
            return None
        value = attr.value
        if not isinstance(value, str):
            oid = attr.oid.dotted_string
            _warn_spice_subject_once(
                'unrenderable:%s' % oid,
                {'path': SPICE_SERVER_CERT_PATH, 'oid': oid,
                 'attribute': short},
                'SPICE certificate subject attribute %s (%s) is not a '
                'string and cannot be rendered. Host-subject pinning is '
                'disabled for this node.' % (short, oid))
            return None
        escaped = value.replace('\\', '\\\\').replace(',', '\\,')
        parts.append('%s=%s' % (short, escaped))

    if not parts:
        # An empty subject is legal, and increasingly common: a SAN-only
        # certificate from a modern CA carries no subject attributes at
        # all. Falling through to ','.join([]) would return '' -- which
        # is not None, so the caller would treat it as a successful read,
        # clear the warn-once state, and publish an empty
        # spice_server_cert_subject. Every consumer tests truthiness
        # (external_api/instance.py's `if subject:`, kerbside's
        # `or None`), so pinning would be disabled exactly as it is for
        # an unrenderable subject, but with none of the warning that
        # exists to make that discoverable. Fail to None like the other
        # two paths.
        _warn_spice_subject_once(
            'empty-subject',
            {'path': SPICE_SERVER_CERT_PATH},
            'SPICE certificate has an empty subject, so there is nothing '
            'to pin. Host-subject pinning is disabled for this node.')
        return None

    return ','.join(parts)


def read_spice_server_cert_subject() -> Optional[str]:
    """Read this node's SPICE server certificate subject, or None.

    Never raises: a missing (non-hypervisor node), unreadable, or
    unparseable certificate yields None, which leaves host-subject
    enforcement disabled for this backend rather than failing the
    node's observation loop.

    A missing file is the normal case on a node which runs no SPICE
    instances and stays silent. Anything else warns once per process
    per failure kind -- see _SPICE_SUBJECT_WARNED for why once.
    """
    try:
        with open(SPICE_SERVER_CERT_PATH, 'rb') as f:
            cert = x509.load_pem_x509_certificate(f.read())
    except FileNotFoundError:
        return None
    except Exception as e:
        _warn_spice_subject_once(
            'read:%s' % type(e).__name__,
            {'path': SPICE_SERVER_CERT_PATH},
            'Could not read SPICE server certificate: %s' % e)
        return None

    subject = _spice_host_subject_from_cert(cert)
    if subject is not None:
        # The condition has cleared, so a later recurrence is a new
        # episode and warns again.
        _SPICE_SUBJECT_WARNED.clear()
    return subject


class Node(dbo):
    object_type = ObjectType.NODE
    initial_version = 10
    current_version = 11

    # docs/developer_guide/state_machine.md has a description of these states.
    STATE_MISSING = 'missing'
    STATE_STOPPING = 'stopping'
    STATE_STOPPED = 'stopped'
    STATE_DEGRADED = 'degraded'

    # The active state set is defined in constants so that baseobject's metrics
    # gathering and mariadb's SQL capacity filters can share it without importing
    # this module.
    ACTIVE_STATES = set(NODE_ACTIVE_STATES)
    INACTIVE_STATES = {dbo.STATE_DELETED, dbo.STATE_ERROR, STATE_MISSING}

    # The node states from which "a daemon is not running" is a meaningful
    # thing to say about a node which is supposed to be in service, and
    # therefore the only states set_daemon_state()'s reconcile will move a
    # node out of. This is an allowlist rather than a list of the states to
    # skip, because a state which is not on it defaults to "leave the node
    # alone" instead of to a transition state_targets may not declare --
    # which raises out of every daemon's start path and crash loops the node
    # (deleted, issue 5302; stopping, stopped and degraded, issue 4507).
    #
    # error and deleted are also excluded on their own merits: both are
    # OPERATOR_RETURN_STATES, so reconciling either to degraded -- a
    # schedulable ACTIVE_STATE -- would silently return a node with failed
    # storage, or a decommissioned one whose instances have just been marked
    # gone, to the scheduler the moment a daemon on it reports stopped.
    RECONCILE_FROM_STATES = {
        dbo.STATE_INITIAL, dbo.STATE_CREATED, STATE_MISSING}

    # The node states only an operator returns a node to service from:
    # sf-ctl return-node-to-service. A resource-health error
    # (node_health.apply_result, set when a node's storage fails) never
    # clears automatically, because a marginal disk must not flap the node in
    # and out of scheduling; a deleted node has had its instances marked gone
    # and its blob locations dropped, so only a person can say the hardware
    # has been repaired. set_lifecycle_state() therefore leaves both alone.
    # missing is not here: sf-cluster returns a node which checks in again.
    OPERATOR_RETURN_STATES = {dbo.STATE_ERROR, dbo.STATE_DELETED}

    # Remember that this list must align with the daemon names sf-ctl is called with
    # by the collection's node role (register.yml and the sf.service template).
    VALID_DAEMONS = [
        'database', 'eventlog', 'net', 'resources', 'sidechannel', 'queues',
        'api', 'checksums', 'cleaner', 'cluster', 'transfers', 'privexec',
        'nodelock', 'sentinel-first', 'sentinel-last'
    ]

    DAEMON_STATE_RUNNING = 'daemon-running'
    DAEMON_STATE_STOPPING = 'daemon-stopping'
    DAEMON_STATE_STOPPED = 'daemon-stopped'
    VALID_DAEMON_STATES = [
        DAEMON_STATE_RUNNING, DAEMON_STATE_STOPPING, DAEMON_STATE_STOPPED
    ]

    # A node has no 'creating' state: Node.new() creates one in STATE_INITIAL,
    # nothing writes dbo.STATE_CREATING, and it has no entry here -- so a node
    # which somehow reached it would fail every transition out. sf-cluster's
    # missing-node check used to test for it anyway; the test was removed
    # rather than the state invented (issue 5302).
    state_targets = {
        None: (dbo.STATE_INITIAL),
        dbo.STATE_INITIAL: (
            dbo.STATE_CREATED, dbo.STATE_ERROR, STATE_MISSING, STATE_DEGRADED),
        dbo.STATE_CREATED: (
            dbo.STATE_DELETED, dbo.STATE_ERROR, STATE_MISSING, STATE_STOPPING,
            STATE_DEGRADED),
        STATE_STOPPING: (
            STATE_STOPPED, dbo.STATE_DELETED, dbo.STATE_ERROR, STATE_DEGRADED,
            dbo.STATE_CREATED),
        STATE_STOPPED: (
            dbo.STATE_CREATED, dbo.STATE_DELETED, dbo.STATE_ERROR, STATE_DEGRADED),

        # Some (but not all) components are not running correctly on the node
        STATE_DEGRADED: (
            dbo.STATE_CREATED, dbo.STATE_DELETED, dbo.STATE_ERROR, STATE_MISSING,
            STATE_STOPPING),

        # A node can return from the dead...
        dbo.STATE_ERROR: (dbo.STATE_CREATED, dbo.STATE_DELETED, STATE_DEGRADED),
        STATE_MISSING: (
            dbo.STATE_CREATED, dbo.STATE_DELETED, dbo.STATE_ERROR, STATE_DEGRADED),

        # And even from being deleted. This is because you need to delete the node to
        # get the instances on the node to be marked as gone, but then you might repair
        # the node and return it to service.
        dbo.STATE_DELETED: (dbo.STATE_CREATED),
    }

    def __init__(self, data: NodeData) -> None:
        # Apply lazy upgrades to the immutable Pydantic model
        data = self.upgrade_pydantic_data(data, NodeData)
        super().__init__(data.uuid, data.version)

        self.__fqdn: str = data.fqdn
        self.__ip: str = data.ip

        # Override log field to use fqdn for readability
        self.log = LOG.with_fields({self.object_type: self.__fqdn})

        # Lazy-load attributes from MariaDB
        self.__attributes: Optional[NodeAttributesData] = None
        self.__attributes_loaded: bool = False

    def _load_attributes(self) -> Optional[NodeAttributesData]:
        """Load attributes from MariaDB."""
        if not self.__attributes_loaded:
            self.__attributes = mariadb.get_node_attributes(self.uuid)
            self.__attributes_loaded = True
        return self.__attributes

    def _ensure_attributes(self) -> NodeAttributesData:
        """Ensure attributes record exists, creating defaults if needed."""
        attrs = self._load_attributes()
        if attrs is None:
            attrs = NodeAttributesData(uuid=self.uuid)
            if not mariadb.create_node_attributes(attrs):
                # Another thread/process created the record first;
                # reload the actual data from MariaDB.
                attrs = mariadb.get_node_attributes(self.uuid)
            self.__attributes = attrs
        return attrs

    def _save_attributes(self, fields: Optional[list[str]]) -> None:
        """Persist the named attribute fields to MariaDB.

        fields is deliberately required: callers must name exactly the
        fields they changed so concurrent writers of other attributes
        on the same row cannot lose their committed columns to this
        writer's read-modify-write. None writes every column and is
        reserved for row creation and upgrade persistence.
        """
        if self.__attributes is not None:
            mariadb.update_node_attributes(self.__attributes, fields=fields)

    @classmethod
    def _upgrade_step_10_to_11(cls, static_values):
        ...

    @classmethod
    def _persist_pydantic_upgrade(  # type: ignore[override]
            cls, data: NodeData) -> None:
        """Persist an upgraded NodeData to MariaDB."""
        mariadb.update_node(data)

    @classmethod
    def _db_create(cls, object_uuid: str, metadata: dict[str, Any]) -> None:
        """Create a node record in MariaDB."""
        node_uuid = metadata.get('uuid', object_uuid)
        if isinstance(node_uuid, str):
            node_uuid = uuid.UUID(node_uuid)

        mariadb.create_node(
            node_uuid, metadata['fqdn'], metadata['ip'], metadata['version'])
        add_event(
            EVENT_TYPE_AUDIT, cls.object_type, str(node_uuid), 'db record created',
            extra={
                'fqdn': metadata['fqdn'],
                'ip': metadata['ip'],
                'version': metadata['version']
            })

    @classmethod
    def _db_get(cls, identifier: Union[str, uuid.UUID]) -> Optional[NodeData]:
        """Get node static values from MariaDB.

        Supports lookup by UUID or FQDN for backwards compatibility.
        """
        data = None

        if isinstance(identifier, uuid.UUID):
            data = mariadb.get_node(identifier)
        else:
            # Try parsing as UUID string first
            try:
                parsed = uuid.UUID(str(identifier))
                data = mariadb.get_node(parsed)
            except ValueError:
                pass

            # Fall back to FQDN lookup
            if data is None:
                data = mariadb.get_node_by_fqdn(str(identifier))

        if data is None:
            return None

        if data.version != cls.current_version:
            if not cls.upgrade_supported:
                from shakenfist import exceptions
                raise exceptions.BadObjectVersion(
                    f'Unsupported object version - {cls.object_type}: {data}')
        return data

    @classmethod
    def from_db(cls, identifier: Union[str, uuid.UUID],
                suppress_failure_audit: bool = False) -> Optional['Node']:
        """Load a Node from the database.

        Supports lookup by UUID or FQDN.
        """
        if not identifier:
            return None

        data = cls._db_get(identifier)
        if not data:
            if not suppress_failure_audit:
                add_event(
                    EVENT_TYPE_AUDIT, cls.object_type, str(identifier),
                    'attempt to lookup non-existent object',
                    extra={'caller': util_callstack.get_caller(offset=-3)})
            return None

        return cls(data)

    @classmethod
    def new(cls, name, ip):
        # Try to find existing node by FQDN
        n = Node.from_db(name, suppress_failure_audit=True)
        if n:
            return n

        # Generate a real UUID4 for the new node
        node_uuid = uuid.uuid4()
        Node._db_create(str(node_uuid), {
            'uuid': node_uuid,
            'fqdn': name,
            'ip': ip,
            'version': cls.current_version
        })
        n = Node.from_db(str(node_uuid))
        if not n:
            # mariadb.create_node() reports a failed create by returning
            # False, which _db_create() discards, so a create which did not
            # happen is only visible here as a read which finds nothing.
            # Returning None instead of raising made that an AttributeError
            # in the caller: during a two minute network outage on
            # 2026-11-06 both sentinels died this way on all six nodes,
            # reporting neither the node nor the database (#4819). Callers
            # which can carry on without recording the node already handle
            # DatabaseUnavailable; see daemon.check_in_this_node().
            raise DatabaseUnavailable(
                f'Node {name} could not be read back after its record was '
                'created, so the database did not accept the create')

        n.state = cls.STATE_INITIAL
        n.add_event(EVENT_TYPE_AUDIT, 'node created')
        return n

    @classmethod
    def _node_uuid_path(cls):
        """Return the path to the local node UUID file."""
        return os.path.join(config.STORAGE_PATH, 'node_uuid')

    @classmethod
    def _load_persisted_uuid(cls):
        """Load node UUID from config or local file.

        Returns the UUID string if found and valid, else None.
        """
        # Config / environment variable takes precedence
        if config.NODE_UUID:
            try:
                uuid.UUID(config.NODE_UUID)
                return config.NODE_UUID
            except ValueError:
                LOG.warning('Invalid NODE_UUID in config, ignoring: %s',
                            config.NODE_UUID)

        # Fall back to local file
        path = cls._node_uuid_path()
        if os.path.exists(path):
            try:
                with open(path, 'r') as f:
                    stored = f.read().strip()
                uuid.UUID(stored)
                return stored
            except (ValueError, OSError) as e:
                LOG.warning('Failed to read node UUID from %s: %s',
                            path, e)

        return None

    @classmethod
    def _persist_uuid(cls, node_uuid):
        """Write node UUID to local file for fast startup."""
        path = cls._node_uuid_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as f:
                f.write(str(node_uuid))
            LOG.info('Persisted node UUID to %s', path)
        except OSError as e:
            LOG.warning('Failed to persist node UUID to %s: %s',
                        path, e)

    @classmethod
    def this_node(cls, suppress_failure_audit=False):
        """Look up the current node, using persisted UUID if available.

        This is more efficient than from_db(config.NODE_NAME) as it
        avoids the FQDN-to-UUID indirection when the UUID is persisted
        locally.
        """
        persisted = cls._load_persisted_uuid()
        if persisted:
            n = cls.from_db(
                persisted,
                suppress_failure_audit=suppress_failure_audit)
            if n and n.fqdn == config.NODE_NAME:
                return n

        return cls.from_db(
            config.NODE_NAME,
            suppress_failure_audit=suppress_failure_audit)

    @classmethod
    def observe_this_node(cls):
        """Upsert this node and update its attributes."""
        n = cls.this_node(suppress_failure_audit=True)
        if not n:
            n = cls.new(config.NODE_NAME, config.NODE_MESH_IP)
            cls._persist_uuid(n.uuid)

        attrs = n._ensure_attributes()
        attrs.last_seen = time.time()
        attrs.installed_version = util_general.get_version()
        # is_etcd_master and is_eventlog_node are vestigial (etcd is gone
        # and the eventlog is not a node role); they are pinned False for
        # one release before the columns are removed.
        attrs.is_etcd_master = False
        attrs.is_hypervisor = config.NODE_IS_HYPERVISOR
        attrs.is_network_node = config.NODE_IS_NETWORK_NODE
        attrs.is_eventlog_node = False
        attrs.is_database_node = config.NODE_IS_DATABASE_NODE
        # The SPICE server certificate subject kerbside pins the backend
        # TLS leg against. Re-read each pass so a certificate rotation or
        # a node gaining the hypervisor role is picked up; the read is a
        # small local file and never raises.
        attrs.spice_server_cert_subject = read_spice_server_cert_subject()
        # This runs unlocked every 15 seconds from both sentinel
        # daemons, so it must only ever write the fields it owns: a
        # full-row write here can revert a concurrent write of another
        # attribute made from another node.
        n._save_attributes(fields=[
            'last_seen', 'installed_version', 'is_etcd_master',
            'is_hypervisor', 'is_network_node', 'is_eventlog_node',
            'is_database_node', 'spice_server_cert_subject'])

    def external_view(self):
        """Build a dict of node state for the API."""
        retval = self._external_view()
        retval.update({
            'fqdn': self.fqdn,
            'name': self.fqdn,
            'ip': self.ip,
            'lastseen': self.last_seen,
            'release': self.installed_version
        })

        # Add role flags from attributes
        attrs = self._load_attributes()
        if attrs:
            retval['is_etcd_master'] = attrs.is_etcd_master
            retval['is_hypervisor'] = attrs.is_hypervisor
            retval['is_network_node'] = attrs.is_network_node
            retval['is_eventlog_node'] = attrs.is_eventlog_node
            retval['is_database_node'] = attrs.is_database_node
            retval['spice_server_cert_subject'] = (
                attrs.spice_server_cert_subject)

        # Add daemon states (single round trip rather than one per daemon)
        rows = mariadb.get_all_node_daemon_states(self.uuid) or []  # nopushdown: per-node scope, ~12 rows
        states_by_daemon = {r.daemon: r.value for r in rows}
        for daemon in self.VALID_DAEMONS:
            retval[f'daemon-{daemon}-state'] = states_by_daemon.get(daemon)

        # Object references: legacy BLOB_LOCATION rows key the node by
        # FQDN, while INSTANCE_LOCATION rows key it by UUID, so query
        # under both identifiers and merge.
        refs_to = (mariadb.get_references_to(ObjectType.NODE, self.fqdn) +
                   mariadb.get_references_to(ObjectType.NODE, str(self.uuid)))
        refs_from = (mariadb.get_references_from(ObjectType.NODE, self.fqdn) +
                     mariadb.get_references_from(ObjectType.NODE, str(self.uuid)))
        retval['references_to'] = references_to_grouped_dict(refs_to)
        retval['references_from'] = references_to_grouped_dict(refs_from)

        return retval

    def get_registered_daemons(self):
        """The daemons registered on this node.

        A registration *is* a node_daemon_states row: register_daemon()
        creates one and deregister_daemon() deletes it. There is
        deliberately no second copy of this set -- the legacy JSON list
        under the node_attributes daemons column could disagree with the
        state rows, because the two writes were not in one transaction.

        Rows naming a daemon this release does not know about (one
        retired since the row was written) are ignored, so a stale row
        cannot hold the node degraded forever.

        Returns None when the state rows could not be read, as
        get_degraded_daemons() does: an empty list is the positive claim
        that nothing is registered, which a database error must not get
        to make.
        """
        rows = mariadb.get_all_node_daemon_states(self.uuid)  # nopushdown: per-node scope, ~12 rows
        if rows is None:
            return None
        return [r.daemon for r in rows if r.daemon in self.VALID_DAEMONS]

    def register_daemon(self, daemon):
        if daemon not in self.VALID_DAEMONS:
            raise NoSuchDaemon(
                f'Cannot register daemon "{daemon}" on node {self.fqdn}, '
                f'as that daemon is unknown.')
        registered = self.get_registered_daemons()
        if registered is None:
            # Whether the daemon is registered is unknown, and guessing "no"
            # would write STOPPED over a daemon that may well be running --
            # the very fault the guard below exists to prevent. Fail the
            # registration instead: sf-ctl exits non-zero, the deploy task
            # fails, and a re-run registers against a readable database.
            raise DatabaseUnavailable(
                f'Cannot register daemon "{daemon}" on node {self.fqdn}: '
                f'its daemon state rows could not be read, so whether it is '
                f'already registered is unknown.')
        if daemon in registered:
            # Already registered: re-registering must be a true no-op. In
            # particular it must NOT reset the daemon state. A deploy runs
            # register-daemon on every pass, and with restart-on-change the
            # daemon is not restarted when nothing changed -- so resetting a
            # running daemon's state to STOPPED here would leave it stuck
            # stopped (nothing re-asserts a running daemon's state without a
            # restart) and wrongly report the whole node degraded. The guard
            # now reads the very record it protects, so there is no window in
            # which registration says yes and the state row says nothing.
            return
        # A genuinely new registration: the state row is the registration, so
        # creating it at STOPPED (the daemon has not started yet) is the whole
        # of the work.
        self.set_daemon_state(daemon, self.DAEMON_STATE_STOPPED)
        self.add_event(EVENT_TYPE_AUDIT, f'{daemon} daemon registered')

    def deregister_daemon(self, daemon):
        """Remove a daemon's registration from this node.

        The registration is the daemon's node_daemon_states row, and
        set_daemon_state() upserts that row, so any state write after
        this call registers the daemon again -- at STOPPING or STOPPED
        from a daemon on its way down, which then holds the node degraded
        until someone deregisters it a second time. The daemon must
        therefore be stopped, and incapable of writing its state again,
        before it is deregistered. The deploy's database teardown
        (roles/node/tasks/config.yml) stops the unit first for this
        reason.
        """
        if daemon not in self.VALID_DAEMONS:
            raise NoSuchDaemon(
                f'Cannot deregister daemon "{daemon}" on node {self.fqdn}, '
                f'as that daemon is unknown.')
        mariadb.delete_node_daemon_state(self.uuid, daemon)
        self.add_event(EVENT_TYPE_AUDIT, f'{daemon} daemon deregistered')

    def set_daemon_state(self, daemon, state, message=None):
        if daemon not in self.VALID_DAEMONS:
            raise NoSuchDaemon(
                f'Cannot set daemon state for "{daemon}" on node {self.fqdn}, '
                f'as that daemon is unknown.')
        if state not in self.VALID_DAEMON_STATES:
            raise NoSuchDaemonState(f'The daemon state {state} does not exist')

        # Per-daemon row, atomic upsert at the SQL layer -- no Python lock,
        # no read-modify-write, no inter-daemon contention.
        mariadb.set_node_daemon_state(
            self.uuid, daemon, state, time.time(), message)

        if state == self.DAEMON_STATE_RUNNING:
            self._say_if_out_of_service(daemon)

        # Reconcile node degraded state. The transition guards below mean a
        # spurious call (state didn't actually change) is a cheap no-op, so
        # we no longer need a "changed" check before running this.
        degraded = self.get_degraded_daemons()
        if degraded is None:
            # The daemon state rows could not be read, so whether this node
            # is degraded is simply unknown. Reconciling on that would walk a
            # degraded node back to created on a transient database error,
            # because "no rows" and "could not read" would look the same.
            return
        node_state = self.state.value

        if node_state in self.RECONCILE_FROM_STATES and degraded:
            self.add_event(
                EVENT_TYPE_AUDIT,
                'node is in service, but a daemon is not running so '
                'entering degraded state',
                extra={'degraded': degraded})
            self.state = self.STATE_DEGRADED
        elif node_state == self.STATE_DEGRADED and not degraded:
            self.add_event(EVENT_TYPE_AUDIT, 'node is no longer degraded')
            self.state = self.STATE_CREATED

    def _say_if_out_of_service(self, daemon):
        """Say once that a starting daemon's node is still out of service.

        A node in an OPERATOR_RETURN_STATES state is out of service while its
        daemons run perfectly well: the reconcile above leaves it alone, and
        so does set_lifecycle_state(). Re-adding a repaired node to the deploy
        inventory therefore brings its daemons back without bringing the node
        back, and nothing anywhere said so -- the only signal was the absence
        of scheduling (issue 5317). Said as a daemon reports itself running,
        which is once per start of each unit, and on both channels: the event
        is the durable record on the node, and the log line is what an
        operator watching the unit they just started actually reads.

        This takes its own state read rather than sharing the reconcile's,
        which is deliberate -- the reconcile decides a write from a sample
        taken immediately before it, and a read moved earlier to be shared
        would be staler by a database round trip. A read which fails reports
        no state at all, which is not an operator-return state, so a database
        blip during a start says nothing rather than raising into the start
        path this notice exists because of.
        """
        node_state = self.state.value
        if node_state not in self.OPERATOR_RETURN_STATES:
            return

        message = (
            f'{daemon} daemon is running, but this node is in state '
            f'{node_state} and will not be scheduled to until an operator '
            'runs sf-ctl return-node-to-service')
        self.log.warning(message)
        self.add_event(EVENT_TYPE_AUDIT, message)

    def set_lifecycle_state(self, target):
        """Set a node lifecycle state for the sentinel start/stop handshake,
        unless the node is not eligible to be moved there.

        Two things make a node ineligible. An OPERATOR_RETURN_STATES node
        (errored or deleted) is sticky: it returns to service only via
        sf-ctl return-node-to-service, so a service restart or a graceful
        shutdown must not walk it back to a schedulable state. Without that
        guard the sentinels would set degraded/created on start and
        stopped/stopping on stop, silently re-opening a dead-storage node to
        scheduling on every restart -- the sf-6 failure, where the dead blob
        NVMe also crash-looped sf-queues and triggered restarts -- or
        returning a decommissioned node to the scheduler on the first start
        after its delete (issue 5302).

        And a target which state_targets does not declare from the node's
        current state is not a write this is entitled to make. Recording the
        lifecycle is a courtesy -- the daemon starts or stops either way --
        so an ineligible node is left where it is and said so in an event,
        rather than raising into a daemon's start path or an ExecStop, which
        crash loops the unit or fails the stop (issues 4507 and 5302).

        This reads the live state then sets, so a probe that errors the node in
        the same instant could still be overwritten; that window self-corrects
        within one health-check interval (the health thread re-errors a node it
        finds unhealthy). Returns True if the state was set.
        """
        current = self.state.value
        if current == target:
            # Already there. _state_update() no-ops an unchanged state, but a
            # state is never declared as a target of itself, so the
            # eligibility test below would read this as a refusal and the
            # sentinel handshake would report a failure on every restart of a
            # node which is already where it wants to be.
            return True
        if current in self.OPERATOR_RETURN_STATES:
            self.add_event(
                EVENT_TYPE_AUDIT,
                f'kept node in state {current} rather than setting {target}; '
                'it returns to service only via '
                'sf-ctl return-node-to-service')
            return False
        if not self.transition_permitted(current, target):
            self.add_event(
                EVENT_TYPE_AUDIT,
                f'did not set node state {target}: a node in state {current} '
                'does not transition there')
            return False
        self.state = target
        return True

    def get_daemon_state(self, daemon):
        """The state this node last reported for one of its daemons.

        A State whose value is None means the row is not there: the daemon
        is registered but has never said anything, or is not registered at
        all. Every caller reads that as "not running", which is the safe
        answer for an absent row and the wrong one for a read which did not
        happen, so an unreadable read raises DatabaseUnavailable rather
        than arriving here as the same None (issue 5419). Catching it is a
        decision for the caller: Blob._attempt_transfer() lets it out,
        because dropping a location on a failed read condemns the blob.
        """
        if daemon not in self.VALID_DAEMONS:
            raise NoSuchDaemon(
                f'Cannot get daemon state for "{daemon}" on node {self.fqdn}, '
                f'as that daemon is unknown.')
        row = mariadb.get_node_daemon_state(self.uuid, daemon)
        if row is None:
            return State(value=None, update_time=0)
        return row.to_state()

    def get_degraded_daemons(self):
        """Registered daemons on this node which are not running.

        Returns None when the state rows could not be read. An empty list
        is the positive claim that nothing is degraded, which a database
        error must not get to make -- see the caller in set_daemon_state().

        One round trip: the rows carry both which daemons are registered
        and what state each is in, so this does not also need to ask
        get_registered_daemons().
        """
        rows = mariadb.get_all_node_daemon_states(self.uuid)  # nopushdown: per-node scope, ~12 rows
        if rows is None:
            return None
        degraded = []
        for row in rows:
            if row.daemon not in self.VALID_DAEMONS:
                continue
            if not row.value or row.value in (
                    self.DAEMON_STATE_STOPPING, self.DAEMON_STATE_STOPPED):
                degraded.append(row.daemon)
        return degraded

    # Static values (immutable, from NodeData)
    @property
    def ip(self):
        return self.__ip

    @property
    def fqdn(self):
        return self.__fqdn

    @property
    def in_service(self) -> bool:
        """Whether this node is in service, and so its copy of a blob counts.

        ACTIVE_STATES is the single definition of "in service", and the blob
        replicator, the fetch path and the transfer accounting all ask this
        rather than each listing the states they exclude. The inverse is not
        INACTIVE_STATES: stopping and stopped are in neither set, and a node
        whose daemons are going down cannot serve a transfer.
        """
        return self.state.value in self.ACTIVE_STATES

    # Attribute-backed properties (from NodeAttributesData in MariaDB)
    @property
    def last_seen(self):
        attrs = self._load_attributes()
        if attrs is None:
            return 0
        return attrs.last_seen

    @property
    def installed_version(self):
        attrs = self._load_attributes()
        if attrs is None:
            return None
        return attrs.installed_version

    @property
    def spice_server_cert_subject(self):
        attrs = self._load_attributes()
        if attrs is None:
            return None
        return attrs.spice_server_cert_subject

    @property
    def blobs(self):
        """Return list of blob UUIDs present on this node.

        Queries the object_references table for BLOB_LOCATION relationships
        where this node is the source.
        """
        refs = mariadb.get_references_from(
            ObjectType.NODE, self.fqdn, RelationshipType.BLOB_LOCATION)
        return [str(ref.target_uuid) for ref in refs]

    @property
    def instances(self):
        """Return list of instance UUIDs placed on this node.

        Queries the object_references table for INSTANCE_LOCATION
        relationships where this node is the source. This replaced the
        instances list on node_attributes: that list was maintained by
        read-modify-write of the whole attributes row, so any
        concurrent full-row writer could silently revert a placement
        (observed as the scheduler's affinity pass scoring a node zero
        in CI). References are single-row inserts and deletes, so no
        cross-writer coordination is needed. These reference rows are
        the sole record of placement; the legacy JSON column no longer
        exists.
        """
        refs = mariadb.get_references_from(
            ObjectType.NODE, str(self.uuid),
            RelationshipType.INSTANCE_LOCATION)
        return [str(ref.target_uuid) for ref in refs]

    # NOTE(mikal): there is deliberately no add_instance() or
    # remove_instance() here. Placement rows are written only by the
    # atomic admission and release RPCs, which move the capacity
    # counters in the same transaction --
    # a helper which wrote a reference row on its own would record a
    # placement nothing had paid for.

    @property
    def dependency_versions(self):
        attrs = self._load_attributes()
        if attrs is None:
            return {}
        return dict(attrs.dependency_versions)

    @dependency_versions.setter
    def dependency_versions(self, value):
        attrs = self._ensure_attributes()
        if value != attrs.dependency_versions:
            attrs.dependency_versions = dict(value)
            self._save_attributes(fields=['dependency_versions'])

    def _version_tuple_to_semver(self, t):
        while len(t) < 3:
            t.append(0)
        return semver.Version(major=t[0], minor=t[1], patch=t[2])

    @property
    def qemu_version(self):
        attrs = self._load_attributes()
        if attrs is None or attrs.qemu_version is None:
            return self._version_tuple_to_semver([0, 0, 0])
        return self._version_tuple_to_semver(list(attrs.qemu_version))

    @qemu_version.setter
    def qemu_version(self, value):
        attrs = self._ensure_attributes()
        new_val = list(value)
        if new_val != (attrs.qemu_version or []):
            attrs.qemu_version = new_val
            self._save_attributes(fields=['qemu_version'])

    @property
    def libvirt_version(self):
        attrs = self._load_attributes()
        if attrs is None or attrs.libvirt_version is None:
            return self._version_tuple_to_semver([0, 0, 0])
        return self._version_tuple_to_semver(list(attrs.libvirt_version))

    @libvirt_version.setter
    def libvirt_version(self, value):
        attrs = self._ensure_attributes()
        new_val = list(value)
        if new_val != (attrs.libvirt_version or []):
            attrs.libvirt_version = new_val
            self._save_attributes(fields=['libvirt_version'])

    @property
    def python_version(self):
        attrs = self._load_attributes()
        if attrs is None or attrs.python_version is None:
            return self._version_tuple_to_semver([0, 0, 0])
        return self._version_tuple_to_semver(list(attrs.python_version))

    @python_version.setter
    def python_version(self, value):
        attrs = self._ensure_attributes()
        new_val = list(value)
        if new_val != (attrs.python_version or []):
            attrs.python_version = new_val
            self._save_attributes(fields=['python_version'])

    @property
    def python_implementation(self):
        attrs = self._load_attributes()
        if attrs is None:
            return None
        return attrs.python_implementation

    @python_implementation.setter
    def python_implementation(self, value):
        attrs = self._ensure_attributes()
        if value != attrs.python_implementation:
            attrs.python_implementation = value
            self._save_attributes(fields=['python_implementation'])

    @property
    def process_metrics(self):
        attrs = self._load_attributes()
        if attrs is None:
            return {}
        return dict(attrs.process_metrics)

    @process_metrics.setter
    def process_metrics(self, value):
        attrs = self._ensure_attributes()
        if value != attrs.process_metrics:
            attrs.process_metrics = dict(value)
            self._save_attributes(fields=['process_metrics'])

    def delete(self):
        # NOTE(mikal): the remainder of the cleanup of deleted nodes happens in
        # the cluster maintenance daemon because otherwise we end up in a tangled
        # mess of circular python imports here.
        self.state = self.STATE_DELETED

    def hard_delete(self):
        # We do not hard delete nodes, they're special: a cluster has to
        # remember the node it decommissioned, so the rows stay. This does
        # not call super(), so nothing removes the object_states row, which
        # is why 'node' is in
        # scheduled_tasks.DELETED_OBJECT_SWEEP_EXCLUDED_TYPES -- a sweep of
        # this type would call a no-op on the same nodes every pass and
        # count each one as hard deleted (#4876).
        pass


class Nodes(dbo_iter):
    base_object = Node

    def _resolve_prefilter_to_states(self) -> set[str]:
        """Preserve what this iterator did before it moved onto the SQL
        pushdown base class: when no prefilter is set, do not filter on
        state (return every node). The base-class default of ACTIVE_STATES
        is used when a prefilter is explicitly given.
        """
        if self.prefilter is None:
            return set()
        return super()._resolve_prefilter_to_states()

    def __iter__(self):
        for _, data in self.get_iterator():
            n = Node(data)
            if not n:
                continue
            out = self.apply_filters(n)
            if out:
                yield out


def in_service_fqdn_by_mesh_ip() -> dict[str, str]:
    """Map the mesh IP of every node which is in service to its FQDN.

    A node names itself differently depending on which table recorded it, and
    blob_transfers records its client by mesh IP -- the address the transfers
    daemon checks the incoming connection against. There is no lookup from an
    IP to a node, so a caller holding that spelling asks for this map: a
    missing key is a node which is not in service, and the value is the node
    named the way blob locations name it, so a caller comparing against those
    compares like with like.
    """
    return {n.ip: n.fqdn for n in Nodes([], prefilter='active')}


def _sort_by_key(d):
    for k in sorted(d, reverse=True):
        yield from d[k]


def nodes_by_free_disk_descending(minimum=None, maximum=-1, intention=None):
    """Rank active nodes by reservation-aware free-disk headroom, descending.

    Each node publishes its own disk reservation as the ``disk_reservation_gb``
    metric, so this helper subtracts that node's per-host reservation from its
    raw free disk to compute headroom (falling back to the config default only
    for a stale metrics row mid-upgrade). ``minimum`` and ``maximum`` are
    compared against that headroom, so callers pass headroom-relative bounds and
    must not fold a reservation into them.

    Headroom is negative on a node whose free disk has fallen below its own
    reservation. ``minimum=None`` (the default) imposes no lower bound, so
    callers hunting low-disk nodes -- the blob rebalancer -- still see those
    critically-full nodes; a caller placing data passes ``minimum`` >= the size
    it needs so those nodes are skipped.
    """
    by_disk = defaultdict(list)
    if not intention:
        intention = ''
    else:
        intention = '_%s' % intention

    for n in Nodes([], prefilter='active'):
        metrics_data = mariadb.get_node_metrics(str(n.uuid))
        if metrics_data:
            metrics = metrics_data.get('metrics', {})
        else:
            metrics = {}

        reservation = metrics.get(
            'disk_reservation_gb', config.NODE_DISK_RESERVATION_GB)
        headroom_gb = int(
            int(metrics.get('disk_free%s' % intention, '0')) / GiB) - reservation

        if minimum is not None and headroom_gb < minimum:
            continue
        if maximum != -1 and headroom_gb > maximum:
            continue

        by_disk[headroom_gb].append(n.fqdn)

    return list(_sort_by_key(by_disk))
