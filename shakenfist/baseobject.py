import json
import time
import uuid
from collections import defaultdict
from functools import partial
from math import inf
import re
from typing import Any
from typing import ClassVar
from typing import NamedTuple
from typing import Optional
from typing import TYPE_CHECKING
from typing import TypeVar
from typing import Union

from pydantic import BaseModel

from shakenfist_utilities import logs  # noreorder

from shakenfist.constants import get_object_class
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_MUTATE
from shakenfist.constants import NODE_ACTIVE_STATES
from shakenfist.constants import NoSuchObject
from shakenfist import eventlog
from shakenfist import exceptions
from shakenfist import locks
from shakenfist import mariadb
from shakenfist import mariadb_hard_delete
from shakenfist.schema.object_filter import ObjectFilterCriteria
from shakenfist.schema.object_types import ObjectType
from shakenfist.util import callstack as util_callstack
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import general as util_general
from shakenfist.util import json as util_json

if TYPE_CHECKING:
    from shakenfist.operations.baseoperation import BaseClusterOperation


LOG, _ = logs.setup(__name__)

# Type variable for Pydantic data models used by MariaDB-backed objects
DataT = TypeVar('DataT', bound=BaseModel)


class NoopLock:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        pass

    def __exit__(self, _exception_type, _exception_value, _traceback):
        pass


VERSION_CACHE_MINIMUM = None
VERSION_CACHE_MAXIMUM = None
VERSION_CACHE_AGE = 0

# What an object entering an error state with no reason records as its
# error_message. Where the transition came from is logged alongside it,
# not written here; see _state_update().
NO_REASON_RECORDED = 'no reason recorded, see the node logs'

# The functions a bare ``obj.state = <error>`` passes through before it
# reaches the no-reason backstop in _state_update(). Their number
# varies -- Blob overrides _state_update() and adds a frame -- so the
# caller worth naming is found by skipping them, not by a fixed offset.
STATE_PLUMBING_FUNCTIONS = frozenset({'_state_update', 'state'})

# The same for an enter_error_state() call with an empty reason, which
# passes through each override of it (Network has one) on the way.
ERROR_STATE_ENTRY_FUNCTIONS = frozenset({'enter_error_state'})


def _maintain_version_cache(max_cache_age):
    global VERSION_CACHE_MINIMUM
    global VERSION_CACHE_MAXIMUM
    global VERSION_CACHE_AGE

    if not VERSION_CACHE_MINIMUM or not VERSION_CACHE_MAXIMUM:
        VERSION_CACHE_MINIMUM = {}
        VERSION_CACHE_MAXIMUM = {}
    elif time.time() - VERSION_CACHE_AGE > max_cache_age:
        VERSION_CACHE_MINIMUM = {}
        VERSION_CACHE_MAXIMUM = {}
    else:
        # Cache up to date
        return

    metrics = {}

    # Only gather metrics for nodes in an active state -- deleted, errored
    # and missing nodes are ignored.
    target_states = sorted(NODE_ACTIVE_STATES)
    # One bulk RPC returns {node_uuid, fqdn, timestamp, metrics} per node,
    # replacing the previous per-node get_node (used only for fqdn) plus a
    # per-node get_node_metrics fan-out. Nodes without a metrics row are simply
    # absent here, exactly as the old loop skipped them.
    for d in mariadb.get_all_node_metrics():  # nopushdown: every node wanted
        if not d.get('metrics'):
            continue
        node_uuid_str = str(d['node_uuid'])
        node_fqdn = d['fqdn']

        state = mariadb.get_state(
            ObjectType.NODE, node_uuid_str)
        if not state or state.value not in target_states:
            continue

        d['metrics']['metrics_age'] = \
            round(time.time() - d.get('timestamp', 0), 2)
        log = LOG.with_fields({
            'node_name': node_fqdn,
            'metrics_age': d['metrics']['metrics_age']
        })

        # Discard very old metrics
        if d['metrics']['metrics_age'] > 300:
            log.warning(
                'Ignoring very old metrics entry '
                'for active node')
            continue

        metrics[node_fqdn] = d['metrics']

    for possible_objname in ObjectType:
        nodes_by_version = defaultdict(list, [])
        node_metric_age = {}
        minimum = inf
        maximum = -1

        for node_name in metrics:
            node_metric_age[f'metrics age {node_name}'] = \
                metrics[node_name]['metrics_age']
            ver = metrics[node_name].get('object_version_%s' % possible_objname)
            if ver:
                minimum = min(minimum, ver)
                maximum = max(maximum, ver)
                nodes_by_version[f'version {ver}'].append(node_name)
            else:
                nodes_by_version['no version reported'].append(node_name)

        VERSION_CACHE_MINIMUM[possible_objname] = minimum
        VERSION_CACHE_MAXIMUM[possible_objname] = maximum

    VERSION_CACHE_AGE = time.time()


def get_minimum_object_version(objname, max_cache_age=300):
    _maintain_version_cache(max_cache_age)
    return VERSION_CACHE_MINIMUM.get(objname, inf)


def get_maximum_object_version(objname, max_cache_age=300):
    _maintain_version_cache(max_cache_age)
    return VERSION_CACHE_MAXIMUM.get(objname, -1)


def valid_object_ref(object_ref):
    """Could this value be referencing an object at all?

    An object reference is a UUID or a name, and both are non-empty
    strings. Anything else must answer "not found" before it reaches a
    lookup: the pushed-down from_db_by_ref implementations hand the ref
    to ObjectFilterCriteria as a name, which reads None as *no name
    filter*, so an unguarded null ref resolved to an arbitrary active
    object in the namespace (issue 4223).
    """
    return isinstance(object_ref, str) and object_ref != ''


def as_uuid(value: Any) -> uuid.UUID:
    """A uuid.UUID, whether the caller had one already or had its text.

    Four object modules each carried a private copy of this, identically,
    two of them added by copying a third. The schema layer hands back a
    uuid.UUID while a caller which read one out of a request body or a
    proto has a string, so an accessor which accepts either needs this at
    the boundary. DatabaseBackedObject.__init__ below does the same
    coercion inline, and now does it by calling this.
    """
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


class DatabaseBackedObject:
    object_type: ClassVar[ObjectType] = ObjectType.UNKNOWN
    initial_version: ClassVar[int] = 1
    current_version: ClassVar[Optional[int]] = None
    upgrade_supported: ClassVar[bool] = True
    state_targets = None

    STATE_INITIAL = 'initial'
    STATE_CREATING = 'creating'
    STATE_CREATED = 'created'
    STATE_DELETED = 'deleted'
    STATE_DELETE_WAIT = 'delete-wait'
    STATE_ERROR = 'error'
    STATE_HARD_DELETED = 'hard-deleted'

    ACTIVE_STATES = {STATE_INITIAL, STATE_CREATING, STATE_CREATED, STATE_ERROR,
                     STATE_DELETE_WAIT}
    HEALTHY_STATES = {STATE_INITIAL, STATE_CREATING, STATE_CREATED}
    INACTIVE_STATES = {}

    VALID_OBJECT_TYPE_RE = re.compile(r'^[a-z_]+$')

    def __init__(self, object_uuid: Union[str, uuid.UUID], version=None,
                 in_memory_only=False):
        # Store UUID as a uuid.UUID object for type safety. Subclasses like
        # Node that use non-UUID identifiers (e.g., hostnames) should override
        # the uuid property to return a string.
        self.__uuid = as_uuid(object_uuid)
        self.__version = version

        self.__in_memory_only = in_memory_only
        if self.__in_memory_only:
            self.__in_memory_values = {}
            # Primary state for in-memory objects lives here, never in
            # MariaDB. An in-memory object that wrote a real object_states
            # row would leak it forever: hard_delete() early-returns for
            # in-memory objects, and state-driven iterators skip objects
            # whose static row is missing, so no cleanup path could ever
            # find the row again (issue 3532).
            self.__in_memory_state = None

        self.log = LOG.with_fields({self.object_type: str(self.__uuid)})

        # Not very good schema rule enforcement for object naming...
        m = self.VALID_OBJECT_TYPE_RE.match(self.object_type)
        if not m:
            self.log.with_fields({
                'object_type': self.object_type
            }).error('Object types must be all lower case with no hyphens!')

        if self.object_type.endswith('s'):
            self.log.with_fields({
                'object_type': self.object_type
            }).error('Object types must be singular!')

    def upgrade(self, static_values):
        if static_values.get('version', self.initial_version) != self.current_version:
            changed = False
            if 'version' not in static_values:
                static_values['version'] = self.initial_version
            starting_version = static_values['version']

            # A version above ours is not something a step can fix, and
            # the loop below would walk upwards forever looking for one.
            # This is the old half of a rolling upgrade reading a row an
            # already-upgraded node wrote: new() writes
            # cls.current_version from the moment a rolled node starts,
            # whatever the cluster minimum is (issue 3857).
            if static_values['version'] > self.current_version:
                raise exceptions.ObjectFromNewerNodeException(
                    'Object %s is version %s, but this node only '
                    'understands version %s of object type %s'
                    % (static_values.get('uuid'), static_values['version'],
                       self.current_version, self.object_type))

            while static_values['version'] != self.current_version:
                step = '_upgrade_step_%d_to_%d' % (static_values['version'],
                                                   static_values['version'] + 1)
                # Without the default this raises AttributeError before
                # the guard below can run, which made the guard and its
                # UpgradeException unreachable.
                step_func = getattr(self, step, None)
                if not step_func:
                    raise exceptions.UpgradeException(
                        'Upgrade step %s is missing for object %s'
                        % (step, self.object_type))
                step_func(static_values)
                static_values['version'] += 1
                changed = True

            if changed:
                cluster_minimum = get_minimum_object_version(self.object_type)
                upgrade_log = LOG.with_fields({
                    self.object_type: static_values['uuid'],
                    'start_version': starting_version,
                    'final_version': static_values['version'],
                    'current_version': self.current_version,
                    'cluster_minimum_version': cluster_minimum
                })

                if cluster_minimum == self.current_version:
                    upgrade_log.debug('Online upgrade committed')
                else:
                    upgrade_log.info(
                        'Not committing online upgrade, as not all nodes are updated')

    @classmethod
    def upgrade_pydantic_data(cls, data: DataT, data_class: type[DataT]) -> DataT:
        """Apply version upgrades to a Pydantic data model from MariaDB.

        This method handles lazy upgrades for objects stored in MariaDB using
        immutable Pydantic models. Unlike the etcd upgrade() method which mutates
        a dict in place, this method works with immutable Pydantic models by:

        1. Converting the model to a mutable dict
        2. Applying upgrade steps sequentially (each step mutates the dict)
        3. Creating a new Pydantic model with the upgraded values
        4. Persisting the upgrade if the cluster is ready

        Upgrade steps are defined as class methods named:
            _upgrade_step_N_to_M(cls, values: dict[str, Any]) -> None

        Each step receives a mutable dict and modifies it in place. The step
        should NOT update the 'version' key - that is done automatically.

        Persistence: When the cluster minimum version equals the current version,
        the upgraded data is persisted to MariaDB via _persist_pydantic_upgrade().
        Subclasses must override _persist_pydantic_upgrade() to enable this.

        Args:
            data: The Pydantic model instance to upgrade.
            data_class: The Pydantic model class to construct the result.

        Returns:
            A new Pydantic model instance with upgraded values, or the original
            if no upgrade was needed.

        Raises:
            UpgradeException: If an upgrade step is missing.
            ObjectFromNewerNodeException: If the stored version is
                higher than this node's current_version.
        """
        # Check if upgrade is needed
        current_version = getattr(data, 'version', cls.initial_version)
        if current_version == cls.current_version:
            return data

        # Convert immutable Pydantic model to mutable dict for upgrade steps
        values: dict[str, Any] = data.model_dump()

        # Track starting version for logging
        starting_version = values.get('version', cls.initial_version)
        if 'version' not in values:
            values['version'] = cls.initial_version

        # Apply upgrade steps sequentially
        # The same refusal as upgrade(), for the same reason: no step
        # walks a version downwards (issue 3857).
        if values['version'] > cls.current_version:
            raise exceptions.ObjectFromNewerNodeException(
                'Object %s is version %s, but this node only understands '
                'version %s of object type %s'
                % (values.get('uuid'), values['version'],
                   cls.current_version, cls.object_type))

        while values['version'] != cls.current_version:
            step_name = '_upgrade_step_%d_to_%d' % (
                values['version'], values['version'] + 1)
            step_func = getattr(cls, step_name, None)
            if step_func is None:
                raise exceptions.UpgradeException(
                    'Upgrade step %s is missing for object %s'
                    % (step_name, cls.object_type))
            step_func(values)
            values['version'] += 1

        # Create the upgraded Pydantic model
        upgraded_data = data_class(**values)

        # Persist the upgrade if the cluster is ready (all nodes at current version)
        cluster_minimum = get_minimum_object_version(cls.object_type)
        upgrade_log = LOG.with_fields({
            cls.object_type: values.get('uuid'),
            'start_version': starting_version,
            'final_version': values['version'],
            'current_version': cls.current_version,
            'cluster_minimum_version': cluster_minimum
        })

        if cluster_minimum == cls.current_version:
            cls._persist_pydantic_upgrade(upgraded_data)
            upgrade_log.debug('Online upgrade committed to MariaDB')
        else:
            upgrade_log.info(
                'Not committing online upgrade, as not all nodes are updated')

        return upgraded_data

    @classmethod
    def _persist_pydantic_upgrade(cls, _data: DataT) -> None:
        """Persist an upgraded Pydantic model to MariaDB.

        Subclasses that use upgrade_pydantic_data() must override this method
        to persist their upgraded data to MariaDB.

        Args:
            _data: The upgraded Pydantic model to persist.
        """
        # Default implementation does nothing. Subclasses override this.
        pass

    @property
    def uuid(self) -> uuid.UUID:
        return self.__uuid

    @property
    def version(self):
        return self.__version

    @property
    def in_memory_only(self):
        return self.__in_memory_only

    def __str__(self):
        return f'{self.object_type}({self.__uuid})'

    def unique_label(self):
        # The uuid is stringified here: several consumers (event 'extra'
        # payloads, tuple comparisons against str uuids, JSON encoding by the
        # log shipper) require a str, and a raw uuid.UUID silently breaks
        # them (issue 3573).
        return (self.object_type, str(self.__uuid))

    def add_event(self, eventtype, message, duration=None, extra=None,
                  suppress_event_logging=False, log_as_error=False,
                  log_as_debug=False):
        if not self.__in_memory_only:
            eventlog.add_event(
                eventtype, self.object_type, self.__uuid, message,
                duration=duration, extra=extra,
                suppress_event_logging=suppress_event_logging,
                log_as_error=log_as_error, log_as_debug=log_as_debug)

    @classmethod
    def from_db(cls, object_uuid, suppress_failure_audit=False):
        if not object_uuid:
            return None

        static_values = cls._db_get(object_uuid)
        if not static_values:
            if not suppress_failure_audit:
                # A missing object is an ordinary outcome of a lookup -- the
                # caller receives None and branches on it -- so this audit
                # event must not be logged as an error. All 170-odd
                # unsuppressed call sites share this one log signature, which
                # made it untriageable at ERROR (issue 3906). A call site for
                # which a miss means something logs its own message, with its
                # own signature and the fields which make an occurrence of it
                # identifiable, and suppresses this event rather than letting
                # it stand in -- see _cluster_operation_execute() in
                # daemons/queues/workitem.py, where the event would in any
                # case land on an object no caller can read it back from.
                eventlog.add_event(
                    EVENT_TYPE_AUDIT, cls.object_type, object_uuid,
                    'attempt to lookup non-existent object',
                    extra={'caller': util_callstack.get_caller(offset=-3)})
            return None

        # Ignore old versions of objects for this check, because namespaces
        # back in the day had neither a version or a uuid.
        if (static_values.get('version') == cls.current_version and
                'uuid' not in static_values):
            LOG.with_fields(static_values).with_fields(
                {
                    'object_type': cls.object_type,
                    'object_uuid': object_uuid,
                    'number_of_static_values': len(static_values)
                }).error('Object with no uuid!')

        return cls(static_values)

    @classmethod
    def from_db_by_ref(cls, object_ref, namespace=None):
        if not valid_object_ref(object_ref):
            return None

        if util_general.valid_uuid4(object_ref):
            # Already a valid UUID
            return cls.from_db(object_ref)

        # Check if valid name of an active object
        filters = [partial(state_filter, cls.ACTIVE_STATES)]
        if namespace:
            filters.append(partial(namespace_filter, namespace))

        found_obj = None
        for o in cls.filter(filters):
            if o.name == object_ref:
                if found_obj:
                    raise exceptions.MultipleObjects(
                        'multiple %ss have the name "%s" in namespace "%s"'
                        % (cls.object_type, object_ref, namespace))
                found_obj = o

        return found_obj

    @classmethod
    def _from_db_by_ref_pushdown(cls, object_ref, namespace, finder, hydrate):
        """The pushed-down implementation of from_db_by_ref.

        A type with a ``find_*`` gRPC query overrides from_db_by_ref to
        call this instead of the scan above. ``finder`` takes an
        ObjectFilterCriteria and returns a list of that type's Pydantic
        rows; ``hydrate`` turns one of those rows into an object of this
        type, which is the only thing the three implementations ever
        differed in.

        This body is deliberately not repeated per type. The namespace
        collapse below is silent when it is wrong -- a copy which drops
        it narrows an administrative lookup to the objects literally
        owned by ``system`` and answers a plausible wrong object rather
        than raising (issue 4948).

        A null or otherwise non-string ref answers "not found" here:
        handed to ObjectFilterCriteria as a name, None would read as *no
        name filter* and resolve to an arbitrary active object in the
        namespace (issue 4223).
        """
        if not valid_object_ref(object_ref):
            return None

        if util_general.valid_uuid4(object_ref):
            # Already a valid UUID
            return cls.from_db(object_ref)

        # namespace='system' or namespace=None means "look across all
        # namespaces" -- preserve that by omitting the namespace filter.
        # Matches namespace_filter semantics.
        criteria_namespace = (
            namespace if namespace and namespace != 'system' else None)

        matches = finder(ObjectFilterCriteria(
            states=list(cls.ACTIVE_STATES),
            namespace=criteria_namespace,
            name=object_ref,
        ))

        if not matches:
            return None
        if len(matches) > 1:
            raise exceptions.MultipleObjects(
                f'multiple {cls.object_type}s have the name "{object_ref}"'
                f' in namespace "{namespace}"')
        return hydrate(matches[0])

    @classmethod
    def zombie_repair_state(cls, object_uuid: str) -> str:
        """The state the orphan reconciler writes for a zombie of this type.

        A zombie is a static-values row with no object_states row. The
        orphan reconciler calls this for one which has been seen on two
        consecutive passes, and writes whatever state it returns.

        The default, deleted, is right for any type whose read paths
        cannot see a stateless object: nothing can observe it, so it is
        garbage, and the deleted-object sweep then collects it through
        the normal path. A type with a read path which honours a
        stateless object must override this and return a live state
        whenever that object would be honoured, so that reconciliation
        never changes what a reader observes (issue 3836).

        An override may raise DatabaseUnavailable when it cannot tell.
        The reconciler then writes nothing for that object on this pass
        and asks again on the next one; guessing either way would risk
        destroying a working object.
        """
        return cls.STATE_DELETED

    @classmethod
    def filter(cls, filters):
        raise NotImplementedError(
            f'{cls.__name__} must override filter() with a MariaDB '
            'implementation')

    @classmethod
    def _db_create(cls, object_uuid, metadata):
        metadata['uuid'] = object_uuid
        eventlog.add_event(EVENT_TYPE_AUDIT, cls.object_type, object_uuid,
                           'db record created', extra=metadata)

        if 'namespace' in metadata and metadata['namespace']:
            eventlog.add_event(
                EVENT_TYPE_AUDIT, 'namespace', metadata['namespace'],
                'object created', extra=metadata, suppress_event_logging=True)

    @classmethod
    def _db_get(cls, object_uuid):
        raise NotImplementedError(
            f'{cls.__name__} must override _db_get() with a MariaDB '
            'implementation')

    # We need to force in memory values through JSON because some values require
    # a serializer to run to work when we read them.
    def _db_get_attribute(self, attribute, default=None):
        if self.__in_memory_only:
            retval = json.loads(self.__in_memory_values.get(attribute, 'null'))
        else:
            retval = None
        if not retval:
            if default is None:
                return {}
            return default
        return retval

    def _db_get_attributes(self, attribute_prefix):
        if self.__in_memory_only:
            for key in self.__in_memory_values.keys():
                if key.startswith(attribute_prefix):
                    yield key, json.loads(self.__in_memory_values[key])
        # Non-in-memory attribute iteration is handled by subclass
        # overrides that read from MariaDB.

    def _log_attribute_mutation(self, attribute, value):
        """Log an EVENT_TYPE_MUTATE event for an attribute change.

        Some attributes are too frequently changed to have much meaning
        as an event and are excluded.
        """
        if (self.object_type, attribute) not in [('node', 'blobs'),
                                                 ('node', 'observed'),
                                                 ('blob', 'last_used')]:
            if isinstance(value, State):
                event_values = value.obj_dict()
            elif isinstance(value, dict):
                event_values = value.copy()
            else:
                event_values = {'value': value}
            event_values['attribute'] = attribute
            self.add_event(EVENT_TYPE_MUTATE, 'set attribute', extra=event_values)

    def _db_set_attribute(self, attribute, value):
        self._log_attribute_mutation(attribute, value)

        if self.__in_memory_only:
            self.__in_memory_values[attribute] = util_json.json_dump(value)
        else:
            LOG.warning(
                f'Base class _db_set_attribute called for '
                f'{self.object_type}/{attribute} — subclass should override')

    def _db_delete_attribute(self, attribute):
        if self.__in_memory_only and attribute in self.__in_memory_values:
            del self.__in_memory_values[attribute]
        else:
            LOG.warning(
                f'Base class _db_delete_attribute called for '
                f'{self.object_type}/{attribute} — subclass should override')

    def _add_item_in_attribute_list(self, listname, item):
        with self.get_lock_attr(listname, 'Add %s' % listname):
            items = self._db_get_attribute(listname).get(listname, [])
            if item not in items:
                items.append(item)
                self._db_set_attribute(listname, {
                    listname: items,
                    'initialized': True
                })

    def _remove_item_in_attribute_list(self, listname, item):
        with self.get_lock_attr(listname, 'Remove %s' % listname):
            items = self._db_get_attribute(listname).get(listname, [])
            if item in items:
                items.remove(item)
                self._db_set_attribute(listname, {
                    listname: items,
                    'initialized': True
                })

    def get_lock(self, subtype=None, op=None, global_scope=True,
                 timeout=60, node_timeout=None, abandon_if=None):
        # abandon_if is a cluster lock's wait-abandonment callback (see
        # ClusterLock.__enter__). It is accepted and ignored on the two
        # scopes which cannot honour it: an in-memory object does not
        # lock at all, and a node lock's wait is not the long one -- the
        # wait a caller needs to be able to abandon is the one which can
        # last MAX_IMAGE_TRANSFER_SECONDS.

        # There is no point locking in-memory objects
        if self.in_memory_only:
            return NoopLock()

        if not global_scope:
            # timeout is for cluster locks only, and is deliberately not
            # applied here: sf-queues restore passes timeout=120 with
            # global_scope=False, and would start timing out, while
            # every other node scope caller would get today's default
            # of 60 without asking for it. node_timeout is the node
            # lock's own, separate, opt-in bound.
            return util_concurrency.NodeLock(
                f'{self.object_type}-{self.uuid}', timeout=node_timeout)

        return locks.ClusterLock(
            self.object_type, subtype, str(self.uuid), log_ctx=self.log, op=op,
            timeout=timeout, abandon_if=abandon_if)

    def get_lock_attr(self, name, op, global_scope=True, timeout=10):
        # There is no point locking in-memory objects
        if self.in_memory_only:
            return NoopLock()

        if not global_scope:
            return util_concurrency.NodeLock(
                f'{self.object_type}-{self.uuid}-{name}')

        return locks.ClusterLock(
            'attribute/%s' % self.object_type, str(self.__uuid), name, op=op,
            timeout=timeout, log_ctx=self.log)

    # Properties common to all objects which are routed to attributes
    @property
    def state(self):
        return self._state_read(state_attribute_name='state')

    def _state_read(self, state_attribute_name='state'):
        # Primary state is stored in MariaDB, except for in-memory only
        # objects, which must never touch the database
        if state_attribute_name == 'state':
            if self.__in_memory_only:
                if self.__in_memory_state is not None:
                    return self.__in_memory_state
                return State(value=None, update_time=0)

            state = mariadb.get_state(self.object_type, str(self.uuid))
            if state is not None:
                return state
            return State(value=None, update_time=0)

        # Secondary state attributes (like 'power_state') are in etcd
        db_data = self._db_get_attribute(state_attribute_name)
        if not db_data:
            return State(value=None, update_time=0)
        return State(**db_data)

    @classmethod
    def transition_permitted(cls, from_state, to_state):
        """Does state_targets declare to_state as a target of from_state?

        This is the one place which reads the table, so a caller which must
        decide whether a write would be refused asks the same question
        _state_update() asks rather than reimplementing it -- a state write
        which raises in a daemon's start path crash loops the daemon
        (issue 5302).

        The tables write a terminal state's entry as None and a state with a
        single target as a parenthesised string rather than a one element
        tuple, so membership against the raw value is either a TypeError or a
        substring test which would accept 'reate' as a transition to
        'created'. Normalise both before testing, and read the entry rather
        than relying on get()'s default, which a present None does not reach:
        a transition table is a fail-closed check and must answer False for
        every shape the tables hold rather than raising at the one caller
        which asks precisely so it does not have to catch (issue 5313).
        """
        targets = (cls.state_targets or {}).get(from_state) or ()
        if isinstance(targets, str):
            targets = (targets,)
        return to_state in targets

    def _state_update(self, new_value, skip_transition_validation=False,
                      state_attribute_name='state', message=None):
        # Is this a change?
        orig = self._state_read(state_attribute_name=state_attribute_name)
        if orig.value == new_value:
            return

        # Only standard states have validation right now
        if state_attribute_name == 'state':
            if orig.value == self.STATE_DELETED and self.object_type != ObjectType.NODE:
                LOG.with_fields(
                    {
                        'uuid': self.uuid,
                        'object_type': self.object_type,
                        'original state': orig,
                        'new state': new_value
                    }).warn('Objects do not undelete')
                raise exceptions.InvalidStateException(
                    'Invalid state change from %s to %s for '
                    'object=%s uuid=%s'
                    % (orig.value, new_value, self.object_type, self.uuid))

            # Ensure state change is valid
            if not skip_transition_validation:
                if not self.state_targets:
                    raise exceptions.NoStateTransitionsDefined(
                        self.object_type)

                if not self.transition_permitted(orig.value, new_value):
                    # Interpolated, not handed to the exception as
                    # arguments. Both raises here used to pass the format
                    # string and its arguments as separate args, so str()
                    # rendered the whole tuple with the format string
                    # unexpanded: the sentence a human greps for never
                    # appeared anywhere, and the signature of a crash
                    # looping node could only be found by searching the log
                    # stream for '%s' (issue 5317).
                    raise exceptions.InvalidStateException(
                        'Invalid state change from %s to %s for '
                        'object=%s uuid=%s'
                        % (orig.value, new_value, self.object_type, self.uuid))

        # Moving from one error state to another keeps the message which
        # says why the object failed. The delete of an object in an -error
        # transition state ends in state error, and the message set when the
        # error was raised is the only machine readable record of its cause:
        # clearing it here left every instance which preflight aborted in
        # state error with no error_message, so a client could no longer
        # tell a capacity abort from any other failure (issue 4776).
        if (message is None and state_attribute_name == 'state' and
                self._is_error_state_value(orig.value) and
                self._is_error_state_value(new_value)):
            message = orig.message

        # Entering an error state with no reason at all is a diagnostic
        # dead end: the object says it failed, and nothing anywhere says
        # what failed. That is how CI found an instance in state error
        # with error_message null and no way to tell what had put it
        # there (issue 3665). Callers enter an error state through
        # enter_error_state(), which takes the reason and writes it with
        # the state in a single write. This is the backstop for a caller
        # which did not: record where the transition came from, so the
        # next occurrence names a line of code rather than nothing.
        # test_error_state_reasons asserts that no production call site
        # relies on it.
        #
        # The calling line goes to the log, not into the message: the
        # message is the object's error_message, which any caller who
        # can read the object sees, and a source path and line number
        # are not theirs to read.
        if (message is None and state_attribute_name == 'state' and
                self._is_error_state_value(new_value)):
            caller = util_callstack.get_caller_outside(
                STATE_PLUMBING_FUNCTIONS)
            LOG.with_fields({
                'uuid': self.uuid,
                'object_type': self.object_type,
                'original state': orig.value,
                'new state': new_value,
                'caller': caller
            }).error('Error state entered with no reason recorded')
            message = NO_REASON_RECORDED

        new_state = State(value=new_value, update_time=time.time(), message=message)

        # Primary state is stored in MariaDB, except for in-memory only
        # objects, which must never touch the database
        if state_attribute_name == 'state':
            if self.__in_memory_only:
                self.__in_memory_state = new_state
                return

            if not mariadb.set_state(self.object_type, str(self.uuid), new_state):
                LOG.with_fields({
                    'object_type': self.object_type,
                    'object_uuid': str(self.uuid),
                    'new_state': new_value,
                }).error('Failed to write state to MariaDB')
                # Typed rather than a RuntimeError so the cluster
                # operation dispatchers can leave the work item claimed
                # for the stuck-row reaper -- the write may have failed
                # for a transient reason (issue 4273).
                raise exceptions.StateWriteFailed(
                    f'Failed to write state {new_value} for '
                    f'{self.object_type}/{self.uuid} to MariaDB'
                )
            self._log_attribute_mutation('state', new_state)
        else:
            # Secondary state attributes (like 'power_state') go to etcd
            self._db_set_attribute(state_attribute_name, new_state)

    @state.setter
    def state(self, new_value):
        self._state_update(new_value)

    @staticmethod
    def _is_error_state_value(value):
        return bool(value) and value.endswith('error')

    @property
    def error(self):
        # The error message is stored as the message on the object's state
        # row, which every object type persists (issue 3899: the previous
        # 'error' attribute write was silently discarded for every type
        # except Instance). It is only meaningful while the object is in an
        # error state; _state_update() clears it on a transition out of the
        # error states, and carries it across one between them.
        s = self.state
        if self._is_error_state_value(s.value):
            return s.message
        return None

    @error.setter
    def error(self, msg):
        s = self.state
        if msg and not self._is_error_state_value(s.value):
            raise exceptions.InvalidStateException(
                'Object not in error state (state=%s, object=%s)'
                % (s, self.object_type))
        if s.message == msg:
            return

        new_state = State(value=s.value, update_time=time.time(), message=msg)
        if self.__in_memory_only:
            self.__in_memory_state = new_state
        elif not mariadb.set_state(self.object_type, str(self.uuid), new_state):
            raise exceptions.StateWriteFailed(
                f'Failed to write error message for '
                f'{self.object_type}/{self.uuid} to MariaDB')
        self._log_attribute_mutation('error', {'message': msg})

    def _reason_for_error_state(self, message, new_value):
        """The reason to record for entering new_value, never empty.

        A missing reason is a defect in the caller, but it is found at
        run time -- most often as the text of an exception which turned
        out to have none -- and on a path which is already handling a
        failure. Refusing the transition there leaves the object in the
        state it was failing out of, and raises out of an error handler,
        which is worse than an error state without a reason. So enter
        it anyway, record that no reason was given, and name the caller
        in the log, as the backstop in _state_update() does for a bare
        assignment. An object already in an error state keeps the reason
        it already has: that one at least says something.
        """
        if message:
            return message

        current = self.state
        LOG.with_fields({
            'uuid': self.uuid,
            'object_type': self.object_type,
            'new state': new_value,
            'caller': util_callstack.get_caller_outside(
                ERROR_STATE_ENTRY_FUNCTIONS)
        }).error('Error state entered with no reason recorded')
        if self._is_error_state_value(current.value) and current.message:
            return current.message
        return NO_REASON_RECORDED

    def enter_error_state(self, new_value, message,
                          skip_transition_validation=False):
        """Move into an error state and record why, in one write.

        The reason an object failed is only useful if it is still there
        when somebody looks. Setting the state and then the message as
        two writes leaves a window in which the object is in error with
        no reason, and loses the reason entirely if the process dies in
        between -- which is how an instance was observed in state error
        with a null error_message (issue 3665).

        ``message`` is what ``error`` and the object's ``error_message``
        view field will read back. Prefer a reason a reader who was not
        here can act on: name the thing that was missing or the
        operation that failed, not just 'failed'.
        """
        if not self._is_error_state_value(new_value):
            raise exceptions.InvalidStateException(
                'enter_error_state() called with non-error state %s for '
                'object=%s uuid=%s'
                % (new_value, self.object_type, self.uuid))

        message = self._reason_for_error_state(message, new_value)

        # Already there, and _state_update() would see no change and
        # write nothing -- not even the reason, so a second failure of
        # an object which had already failed was reported as recorded
        # and silently dropped. Record the newer reason, as the two
        # writes this method replaced did.
        if self.state.value == new_value:
            self.error = message
            return

        self._state_update(
            new_value, message=message,
            skip_transition_validation=skip_transition_validation)

    @property
    def metadata(self):
        if self.in_memory_only:
            return self._db_get_attribute('metadata', {})
        obj_meta = mariadb.get_object_metadata(
            self.object_type, str(self.uuid))
        if obj_meta and obj_meta.metadata is not None:
            return obj_meta.metadata
        return {}

    def add_metadata_key(self, key, value):
        with self.get_lock_attr('metadata', 'Add metadata key'):
            md = self.metadata
            md[key] = value
            if self.in_memory_only:
                self._db_set_attribute('metadata', md)
            else:
                mariadb.set_metadata(
                    self.object_type, str(self.uuid), md)

    def remove_metadata_key(self, key):
        with self.get_lock_attr('metadata', 'Remove metadata key'):
            md = self.metadata
            if key in md:
                del md[key]
                if self.in_memory_only:
                    self._db_set_attribute('metadata', md)
                else:
                    mariadb.set_metadata(
                        self.object_type, str(self.uuid), md)

    def _external_view(self):
        # Import here to avoid circular imports during module loading
        from shakenfist.schema.external_view import BaseExternalView

        # Step 1: Fields handled by Pydantic model (grows over time)
        # The model handles transformations like State -> state value string
        partial = BaseExternalView(
            uuid=self.uuid,
            state=self.state,
            version=self.version,
            metadata=self.metadata
        )
        out = partial.model_dump()

        # Step 2: Fields not yet migrated to Pydantic (shrinks over time)
        # Currently empty for base class - subclasses add their own fields

        return out

    def hard_delete(self):
        object_uuid = str(self.uuid)
        if self.object_type not in mariadb_hard_delete.HARD_DELETE_BATCH_FUNCTIONS:
            mariadb.delete_state(self.object_type, object_uuid)
            mariadb.delete_object_metadata(self.object_type, object_uuid)
            mariadb.delete_object_events(self.object_type, object_uuid)
            # The deleted-object sweep hard deletes tens of thousands of
            # objects a day working through a backlog, so the audit event's
            # log echo is muted here and below (issue 4723). The MariaDB
            # event write is unaffected.
            self.add_event(EVENT_TYPE_AUDIT, 'hard deleted object',
                           suppress_event_logging=True)
            return

        # A type whose hard delete is nothing but row deletes keyed on the
        # object deletes them all in one transaction. The batch names
        # every row this type's hard delete removes, so a subclass adds
        # no deletes of its own.
        try:
            deleted = mariadb_hard_delete.hard_delete_objects(
                self.object_type, [object_uuid], unconditional=True)
        except exceptions.HardDeleteBatchUnavailable:
            # An sf-database which predates the batch: the same deletes,
            # one call at a time.
            mariadb_hard_delete.hard_delete_objects_per_call(self.object_type, object_uuid)
        else:
            # None is a batch which rolled back, leaving the object for a
            # later attempt. An unconditional batch returns every uuid it
            # was given, so one which omits ours has broken that contract
            # and is not trusted to have deleted it either.
            if deleted is None or object_uuid not in deleted:
                self.log.with_fields({'deleted': deleted}).error(
                    'Hard delete failed, not recording it')
                return
        self.add_event(EVENT_TYPE_AUDIT, 'hard deleted object',
                       suppress_event_logging=True)


class TargetedOperation(NamedTuple):
    """A cluster operation which targets an object.

    ``observational`` is the flag stored on the operation's target row:
    true when every task of the operation only observes the target.
    """
    op: 'BaseClusterOperation'
    observational: bool


# The most operations a cluster operation listing reports. A target row
# outlives its operation's completion by CLUSTER_OPERATION_RETENTION, so
# "every operation which has ever targeted this object" is a reply whose
# size, and the number of database reads which build it, are decided by
# how much history the object accumulated. The newest
# MAX_TARGETED_OPERATIONS are listed and older ones are not reported,
# which is the ceiling MAX_CHAIN_NODES puts on the depends_on walk
# applied to the other listing.
#
# Only the listings cap. A caller which acts on every outstanding
# operation, as the instance delete does when it aborts what targets the
# instance, asks for no limit: dropping a row there would leave an
# operation running against an object being torn down.
MAX_TARGETED_OPERATIONS = 256


def targeted_cluster_operations(
        target_object_type: ObjectType, target_uuid: str,
        outstanding_only: bool = True, raise_on_error: bool = False,
        limit: Optional[int] = None) -> list[TargetedOperation]:
    """Every cluster operation which targets an object, newest first.

    Newest first is by the target rows' sequence number, which is the
    same order ``get_latest_cluster_operation_target()`` picks a winner
    in, and unlike ``created_at`` cannot tie.

    Each operation is paired with the observational flag stored on its
    target row. Only operations which target this object are returned:
    what they depend on or run after is not followed, so an op on a
    network that an instance op waits for is in the network's list and
    not the instance's.

    With ``limit``, only that many of the newest target rows are read
    at all, so the cap bounds the operation reads and not merely the
    reply. Without one every row is hydrated.

    A listing that cannot be read is empty, which a reader cannot tell
    from an object with nothing outstanding. A caller which acts on
    that emptiness, as the instance delete does, passes raise_on_error
    and gets DatabaseUnavailable instead.
    """
    rows = mariadb.get_cluster_operation_targets_for_object(
        target_object_type, target_uuid, pending_only=outstanding_only,
        raise_on_error=raise_on_error)

    rows = sorted(rows, key=lambda r: r.sequence_number or 0, reverse=True)
    if limit is not None:
        rows = rows[:limit]

    # All ``from_db`` lookups here are best-effort: an op can be
    # hard-deleted between when we read its target row and when we
    # try to load it. The "non-existent object" audit event is
    # therefore suppressed for these lookups -- treating the absent op
    # as not-outstanding is the correct behaviour. The state filter in
    # the query is repeated here because an op can finish between the
    # two reads, and because a database service which predates the
    # filter ignores it.
    targeted = []
    for row in rows:
        try:
            op_class = get_object_class(row.operation_type)
        except NoSuchObject:
            continue
        op = op_class.from_db(
            row.operation_uuid, suppress_failure_audit=True)
        if not op:
            continue
        if outstanding_only and not op.is_outstanding():
            continue
        targeted.append(TargetedOperation(op, row.observational))
    return targeted


def cluster_operation_views_of(
        targeted: list[TargetedOperation]) -> list[dict[str, Any]]:
    """The REST view of a targeted_cluster_operations() result.

    ``observational`` is always reported. An sf-database too old to
    store the flag leaves it false, which is the same reading of that
    silence as ``last_cluster_operation`` and ``has_pending_operations``
    make: the operation is treated as mutating.
    """
    return [
        {**t.op.external_view(), 'observational': t.observational}
        for t in targeted
    ]


def targeted_cluster_operation_views(
        target_object_type: ObjectType, target_uuid: str,
        outstanding_only: bool = True,
        limit: Optional[int] = MAX_TARGETED_OPERATIONS
) -> list[dict[str, Any]]:
    """The REST listing of the operations targeting an object.

    Both ``/{instances,networks,artifacts}/<ref>/clusteroperations`` and
    ``/clusteroperations?target_object_type=&target_uuid=`` are this one
    listing, so the two cannot drift apart in ordering, in what they say
    about an operation, or in how much they return (issue 4667). The
    per-object routes reach it through
    ``DatabaseBackedObjectWithOperations.cluster_operation_views()``,
    which has an object in hand; this entry point takes a type and a
    uuid so that the by-target route can list a target whose type has no
    per-object route of its own. More types can answer a by-target
    question than have a route to ask it through: an interface and an
    agent operation are declared targets and carry the readers below,
    with no listing endpoint between them.
    """
    return cluster_operation_views_of(targeted_cluster_operations(
        target_object_type, target_uuid,
        outstanding_only=outstanding_only, limit=limit))


class DatabaseBackedObjectWithOperations(DatabaseBackedObject):
    @property
    def last_cluster_operation(self):
        return self.latest_cluster_operation()

    def latest_cluster_operation(self, raise_on_error: bool = False):
        """The newest mutating operation targeting this object, as a
        ``{'op_type': ..., 'op_uuid': ...}`` pointer, or None.

        ``last_cluster_operation`` is this with the default. A read that
        fails answers None, which a caller cannot tell from "nothing has
        ever targeted this object"; a caller which acts on None passes
        raise_on_error and gets DatabaseUnavailable instead.
        """
        if self.in_memory_only:
            return None
        latest = mariadb.get_latest_cluster_operation_target(
            self.object_type, str(self.uuid), raise_on_error=raise_on_error)
        if latest is not None:
            return {
                'op_type': latest.operation_type,
                'op_uuid': latest.operation_uuid
            }
        return None

    def has_pending_cluster_operation(
            self, raise_on_error: bool = False) -> bool:
        """True if any in-flight cluster operation targets this object.

        Replaces the legacy pattern of reading ``last_cluster_operation``
        and inspecting the embedded operation's state. That pattern was
        racy: a later terminal op against the same object would mask an
        earlier in-flight op. This query inspects every target row.

        A read that fails answers True, which a caller which defers on
        True wants and a caller which only reports the answer does not;
        the latter passes raise_on_error and gets DatabaseUnavailable
        instead, as latest_cluster_operation() does.
        """
        if self.in_memory_only:
            return False
        return mariadb.has_pending_cluster_operation_target(
            self.object_type, str(self.uuid), raise_on_error=raise_on_error)

    def get_cluster_operations(
            self, outstanding_only: bool = True,
            raise_on_error: bool = False,
            limit: Optional[int] = None) -> list[TargetedOperation]:
        """This object's targeted_cluster_operations().

        Uncapped by default, because the callers which ask for operation
        objects rather than views act on all of them.
        """
        if self.in_memory_only:
            return []
        return targeted_cluster_operations(
            self.object_type, str(self.uuid),
            outstanding_only=outstanding_only,
            raise_on_error=raise_on_error, limit=limit)

    def pending_cluster_operation_dependencies(
            self) -> list[dict[str, Any]]:
        """Every outstanding mutating operation targeting this object,
        as a ``runs_after`` list.

        A caller which serialises its own work behind "whatever is
        already happening to this object" wants all of them.
        ``last_cluster_operation`` names only the newest, which is the
        right answer only when that operation was itself chained behind
        the older ones -- and several enqueue sites carry no
        ``runs_after`` at all (the disk fetches of instance create, the
        redirected start in node_inst_netdesc_op, instance_create
        itself), so it is not. Chaining behind the newest therefore
        skipped an older pending operation and the two ran together
        (issue 4673).

        Observational operations are excluded, for the same reason the
        pointer excludes them: a background checksum or health sweep
        does not change the object, so parking user-facing work behind
        one would let background housekeeping hold up a caller's
        request, which is the shadowing the ``observational`` flag
        exists to prevent.

        Raises DatabaseUnavailable when the outstanding operations
        cannot be read, as the instance delete walk does. An empty
        answer from a failed read cannot be told apart from "nothing is
        in flight", and would enqueue work with no ordering at all --
        which is the race this method exists to close. The REST routes
        which call it answer 503.
        """
        return [
            {'op_type': t.op.object_type, 'op_uuid': str(t.op.uuid)}
            for t in self.get_cluster_operations(
                outstanding_only=True, raise_on_error=True)
            if not t.observational
        ]

    def cluster_operation_views(
            self, outstanding_only: bool = True,
            limit: Optional[int] = MAX_TARGETED_OPERATIONS
    ) -> list[dict[str, Any]]:
        """This object's targeted_cluster_operation_views()."""
        return cluster_operation_views_of(self.get_cluster_operations(
            outstanding_only=outstanding_only, limit=limit))

    def hard_delete(self):
        # The batch deletes a batchable type's targets itself.
        if self.object_type not in mariadb_hard_delete.HARD_DELETE_BATCH_FUNCTIONS:
            mariadb.delete_cluster_operation_targets_for_object(
                self.object_type, str(self.uuid))
        super().hard_delete()


class DatabaseBackedObjectIterator:
    def __init__(self, filters=None, prefilter=None, namespace=None,
                 suppress_failure_audit=False):
        self.filters = filters or []
        self.prefilter = prefilter
        self.namespace = namespace
        self.suppress_failure_audit = suppress_failure_audit

    def _resolve_prefilter_to_states(self) -> set[str]:
        if self.prefilter == 'active':
            target_states = self.base_object.ACTIVE_STATES
        elif self.prefilter == 'deleted':
            target_states = [DatabaseBackedObject.STATE_DELETED]
        elif self.prefilter == 'healthy':
            target_states = self.base_object.HEALTHY_STATES
        elif self.prefilter == 'inactive':
            target_states = self.base_object.INACTIVE_STATES
        elif self.prefilter is None:
            # No prefilter — return all non-deleted objects
            target_states = self.base_object.ACTIVE_STATES
        else:
            raise exceptions.InvalidObjectPrefilter(self.prefilter)
        return set(target_states)

    def _find(self, criteria):
        """Default: two-step get_objects_by_state + _db_get hydration.

        Subclasses SHOULD override with a single mariadb.find_* call
        when the object has a Find* RPC available. The default exists
        to keep subclasses that inherit the iterator (IPAMs,
        AgentOperations) working until they get their own overrides.

        A tier-wide failure -- DatabaseUnavailable, raised once
        _grpc_call has spent its retry budget -- deliberately
        propagates to the caller rather than being caught here.
        Catching it would turn a read that did not happen into an
        iteration that found nothing, which is the #3638 hazard rebuilt
        one layer up and in the widest consumer of the database in the
        tree. A caller that genuinely tolerates an unreadable database
        catches it explicitly, the way the cluster daemon's cleanup
        does.
        """
        uuids = mariadb.get_objects_by_state(
            self.base_object.object_type, criteria.states or [])
        if uuids is None:
            # The per-reply failure shape (RESOURCE_EXHAUSTED, and
            # anything else that is not worth a retry) still truncates
            # to an empty iteration here, so a caller which reads
            # absence from the result reads a query which did not happen
            # as a fact. node.in_service_fqdn_by_mesh_ip() is the one
            # which does: the missing keys of its map are the nodes it
            # calls out of service. That undercounts a blob's in-flight
            # transfers rather than refusing to count them, so it costs
            # replication arithmetic and not data, and it is recorded
            # with the rest of the family in the caller audit in
            # PLAN-grpc-bounded-replies.md -- where the bounding
            # mechanism answers it once -- rather than left here as an
            # inherited default.
            LOG.warning(
                'get_objects_by_state returned None for '
                f'{self.base_object.object_type}')
            return
        for objuuid in uuids:
            data = self.base_object._db_get(objuuid)
            if data is None:
                continue
            # Default doesn't know how to push namespace to SQL,
            # so filter in Python. Subclasses that override _find
            # for fast SQL paths handle namespace there.
            if criteria.namespace is not None:
                if isinstance(data, dict):
                    ns = data.get('namespace')
                else:
                    ns = getattr(data, 'namespace', None)
                if ns != criteria.namespace:
                    continue
            yield data

    def _to_static_values(self, data):
        return data

    def get_iterator(self):
        target_states = self._resolve_prefilter_to_states()
        criteria_namespace = (
            self.namespace
            if self.namespace and self.namespace != 'system'
            else None)
        criteria = ObjectFilterCriteria(
            states=list(target_states),
            namespace=criteria_namespace,
        )
        for data in self._find(criteria):
            if isinstance(data, dict):
                objuuid = data.get('uuid')
            else:
                objuuid = data.uuid
            yield str(objuuid), self._to_static_values(data)

    def apply_filters(self, o):
        for f in self.filters:
            if not f(o):
                return None

        return o


def state_filter(states, o):
    return o.state.value in states


def state_age_filter(delay, o):
    return (time.time() - o.state.update_time) > delay


def namespace_filter(namespace, o):
    if namespace == 'system':
        return True
    return o.namespace == namespace


# Import Pydantic State from schema - this replaces the old class below.
# Placed here to avoid circular imports during module loading.
from shakenfist.schema.object_state import State  # noqa: E402
