# Copyright 2019 Michael Still and contributors
import re
import secrets
import string
import time
from collections.abc import Iterator
from typing import Any
from typing import Optional
from typing import Union

from pydantic import SecretStr

from shakenfist_utilities import logs  # noreorder

from shakenfist import constants
from shakenfist import exceptions
from shakenfist import mapping_rule
from shakenfist import mariadb
from shakenfist import namespace_claim
from shakenfist import namespace_key
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.baseobject import DatabaseBackedObjectIterator as dbo_iter
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.eventlog import add_event
from shakenfist.schema.namespace_attributes import NamespaceAttributesData
from shakenfist.schema.namespace_data import NamespaceData
from shakenfist.schema.namespace_key_attributes import \
    NamespaceKeyAttributesData
from shakenfist.schema.object_filter import ObjectFilterCriteria
from shakenfist.schema.object_types import ObjectType
from shakenfist.util import access_tokens
from shakenfist.util import callstack as util_callstack
from shakenfist.util import credentials


LOG, _ = logs.setup(__name__)

# The historical wire shape of the `keys` property, named because it is
# three dicts deep and the nesting is load bearing. A key's entry holds
# `key` and `nonce` as SecretStr -- deliberately still wrapped, see the
# property's docstring -- and an optional `expiry` as epoch seconds.
KeyEntry = dict[str, Union[SecretStr, float]]
NoncedKeys = dict[str, dict[str, KeyEntry]]


class Namespace(dbo):
    object_type = ObjectType.NAMESPACE
    initial_version = 6
    current_version = 7

    # docs/developer_guide/state_machine.md has a description of these states.
    ACTIVE_STATES = {dbo.STATE_CREATED}

    state_targets: dict[Optional[str], tuple[str, ...]] = {  # type: ignore[assignment]
        None: (dbo.STATE_CREATED,),
        dbo.STATE_CREATED: (dbo.STATE_DELETED,),
        # Declared with no targets rather than left out. A missing key and an
        # empty tuple answer transition_permitted() identically, so only the
        # declared entry says this is the end of the line -- which is what the
        # published diagram draws as the edge to the end pseudo-state.
        dbo.STATE_DELETED: (),
    }

    def __init__(self, data: Union[NamespaceData, dict[str, Any]]) -> None:
        if isinstance(data, dict):
            # Legacy dict format from etcd — convert to Pydantic.
            # A legacy dict always carried one of the two name keys, so
            # the Optional mypy sees here is not reachable; if it ever
            # is, pydantic refuses the None rather than storing it.
            data = NamespaceData(
                name=data.get('uuid', data.get('name')),  # type: ignore[arg-type]
                version=data.get('version', self.current_version)
            )

        data = self.upgrade_pydantic_data(data, NamespaceData)

        # Namespace uses name as identifier, not a UUID.
        self._DatabaseBackedObject__uuid = data.name
        self._DatabaseBackedObject__version = data.version
        self._DatabaseBackedObject__in_memory_only = False
        self.log = LOG.with_fields({self.object_type: data.name})

        # Lazy-load attributes from MariaDB
        self.__attributes: Optional[NamespaceAttributesData] = None
        self.__attributes_loaded: bool = False

    @property
    def uuid(self) -> str:  # type: ignore[override]
        """Return the Namespace's identifier (name).

        This overrides the base class to return a string instead of uuid.UUID because
        namespaces use their name as their identifier for historical reasons.
        """
        return self._DatabaseBackedObject__uuid

    def _load_attributes(self) -> Optional[NamespaceAttributesData]:
        """Load attributes from MariaDB."""
        if not self.__attributes_loaded:
            self.__attributes = mariadb.get_namespace_attributes(self.uuid)
            self.__attributes_loaded = True
        return self.__attributes

    def _ensure_attributes(self) -> NamespaceAttributesData:
        """Ensure attributes record exists, creating if needed."""
        attrs = self._load_attributes()
        if attrs is None:
            attrs = NamespaceAttributesData(name=self.uuid)
            if not mariadb.create_namespace_attributes(attrs):
                # Another thread/process created first; reload
                reloaded = mariadb.get_namespace_attributes(self.uuid)
                if reloaded is None:
                    # The create lost its race and the row is gone
                    # again, so a concurrent hard delete ran between
                    # the two statements. Raised rather than returned,
                    # because every caller dereferences the result
                    # immediately and would otherwise fail on None far
                    # from the cause.
                    raise exceptions.WriteException(
                        f'namespace {self.uuid} attributes row vanished '
                        'during creation')
                attrs = reloaded
            self.__attributes = attrs
        return attrs

    def _save_attributes(self, fields: Optional[list[str]]) -> None:
        """Persist the named attribute fields to MariaDB.

        fields is deliberately required: callers must name exactly the
        fields they changed so concurrent writers of other attributes
        on the same row cannot lose their committed columns to this
        writer's read-modify-write. None writes every column and is
        reserved for row creation and upgrade persistence. See
        mariadb._namespace_attributes_column_values for why the mask
        stays now that trust is the only attribute left on the row.
        """
        if self.__attributes is not None:
            mariadb.update_namespace_attributes(self.__attributes, fields=fields)

    def _invalidate_attributes(self) -> None:
        """Force reload of attributes on next access."""
        self.__attributes_loaded = False
        self.__attributes = None

    @classmethod
    def _upgrade_step_6_to_7(cls, static_values: dict[str, Any]) -> None:
        ...

    @classmethod
    def _persist_pydantic_upgrade(cls, data: NamespaceData) -> None:  # type: ignore[override]
        """Persist an upgraded NamespaceData to MariaDB."""
        # Delete and recreate since we can't update the primary key or version in-place easily.
        mariadb.delete_namespace(data.name)
        mariadb.create_namespace(data.name, data.version)

    @classmethod
    def _db_create(cls, object_uuid: str, metadata: dict[str, Any]) -> None:
        """Create a namespace record in MariaDB."""
        name = metadata.get('uuid', object_uuid)
        version = metadata.get('version', cls.current_version)
        mariadb.create_namespace(name, version)
        add_event(EVENT_TYPE_AUDIT, cls.object_type, name, 'db record created',
                  extra={'version': version})

    @classmethod
    def _db_get(cls, object_uuid: str) -> Optional[NamespaceData]:
        """Get namespace static values from MariaDB."""
        data = mariadb.get_namespace(object_uuid)
        if data is None:
            return None

        if data.version != cls.current_version:
            if not cls.upgrade_supported:
                from shakenfist import exceptions
                raise exceptions.BadObjectVersion(
                    f'Unsupported object version - {cls.object_type}: {data}')
        return data

    @classmethod
    def from_db(cls, identifier: Optional[str],
                suppress_failure_audit: bool = False) -> Optional['Namespace']:
        """Load a Namespace from the database."""
        if not identifier:
            return None

        data = cls._db_get(identifier)
        if not data:
            if not suppress_failure_audit:
                add_event(EVENT_TYPE_AUDIT, cls.object_type, str(identifier),
                          'attempt to lookup non-existent object',
                          extra={'caller': util_callstack.get_caller(offset=-3)})
            return None

        return cls(data)

    @classmethod
    def new(cls, name: str) -> 'Namespace':
        n = Namespace.from_db(name, suppress_failure_audit=True)
        if n:
            return n

        # Checked here as well as in the create handler because a name
        # is rendered into dnsmasq's configuration on a network node and
        # the character set is what keeps it inert there (issue #4250).
        # The handler guards the one route which creates a namespace
        # today; this guards the writer, so a second route, a bootstrap
        # path or a test cannot put a name in the database which the
        # renderer then has to substitute (issue 5481). Deliberately
        # after the lookup above: a namespace which already has such a
        # name must still load, or it could never be deleted.
        if not isinstance(name, str) or not re.fullmatch(
                constants.NAMESPACE_NAME_PATTERN, name):
            raise exceptions.InvalidNamespaceName(
                'namespace names are at most %d characters from the set '
                '[%s]' % (constants.NAMESPACE_NAME_MAX_LENGTH,
                          constants.NAMESPACE_NAME_CHARACTERS))

        cls._db_create(name, {'uuid': name, 'version': cls.current_version})
        n = Namespace.from_db(name)
        if n is None:
            # The row this call just created cannot be read back, so a
            # concurrent hard delete ran in between. Raised rather than
            # returned, because the caller is creating a namespace and
            # has nothing useful to do with a None.
            raise exceptions.WriteException(
                f'namespace {name} could not be read back after creation')
        n.state = cls.STATE_CREATED  # type: ignore[misc]

        # Initialize attributes in MariaDB
        attrs = n._ensure_attributes()
        attrs.trust = ['system']
        n._save_attributes(fields=['trust'])
        return n

    @property
    def keys(self) -> NoncedKeys:
        """This namespace's usable keys, in the historical wire shape.

        Keys are now NamespaceKey objects, but the shape returned here is
        unchanged: a dict of key name to {'key': hash, 'nonce': ...,
        'expiry': ...}, with expired keys omitted and 'expiry' absent
        entirely for keys which never expire.

        Two things did change. The read is a single indexed listing of
        the (namespace, name) index instead of a whole
        namespace_attributes row load, and the expiry filter is pushed
        into SQL rather than applied in Python -- so /auth no longer
        compares keys it was always going to reject. The legacy
        namespace_attributes.keys JSON column was neither read nor
        written after that, and the table's version 3 migration has
        dropped it (issue 5016).

        This accessor hands out hashes and nonces because /auth and
        verify_token need them. Nothing which does not authenticate a
        request should use it -- external_view() is the operator
        visible shape.

        The 'key' and 'nonce' values are SecretStr, deliberately left
        wrapped rather than unwrapped into this dict. An untyped dict is
        exactly the shape which stringifies into a log line without
        anything objecting, and this is the highest traffic secret path
        in the system, so the protection is kept all the way to the two
        consumers -- the secret comparison and token minting, both in
        /auth -- which unwrap at the point of use. Callers reading only
        key names (there are several) are unaffected.
        """
        nonced_keys: dict[str, KeyEntry] = {}
        for key, attrs in namespace_key.keys_with_attributes(
                self.uuid, now=time.time()):
            entry: KeyEntry = {'key': attrs.key, 'nonce': attrs.nonce}
            if attrs.expiry is not None:
                entry['expiry'] = attrs.expiry
            nonced_keys[key.name] = entry

        return {'nonced_keys': nonced_keys}

    def lookup_key(
            self, name: str) -> Optional[NamespaceKeyAttributesData]:
        """Point read one of this namespace's keys, honouring expiry.

        Token validation names exactly one key per request via the
        JWT's "<namespace>:<keyname>" identity string, so it gets a
        single indexed read of the unique (namespace, name) index with
        the attributes row joined in, rather than a listing.

        Returns the key's attributes, or None if there is no such key
        or the key has expired. Those two cases are deliberately
        indistinguishable to the caller, exactly as they were when the
        whole-blob accessor filtered expired entries out of the dict it
        returned.

        The expiry comparison happens here rather than in SQL because
        the point read deliberately returns expired keys so that other
        callers can tell the two cases apart. It uses this module's
        clock so that it agrees with the `keys` accessor.

        This does not filter on object state, which is safe only
        because nothing but the expiry sweep soft deletes a key and
        the orphan reconciler repairs a live stateless key forward
        rather than deleting it (issue 3836). Any new soft delete
        path must revisit that.
        """
        row = mariadb.get_namespace_key_by_name(self.uuid, name)
        if not row:
            return None

        _, attrs = row
        if attrs.expiry is not None and attrs.expiry <= time.time():
            return None
        return attrs

    def add_key(self, name: str, value: str,
                expiry: Optional[float] = None,
                scopes: Optional[list[str]] = None) -> SecretStr:
        """Create one of this namespace's keys, or rotate it if it exists.

        Adding a key whose name is already in use has always silently
        overwritten it, which is a rotation: a new hash, a new nonce
        (so outstanding tokens for the old secret stop validating) and
        the expiry replaced by whatever this call passes, including no
        expiry at all. NamespaceKey.new() implements exactly that.

        The whole-blob read-modify-write under a per-namespace cluster
        lock is gone. Concurrent adds of the same name are now
        arbitrated by the unique (namespace, name) index, with the
        loser of the race falling back to the rotation it would have
        performed anyway.

        ``scopes`` of None records no scopes, which mints wildcard
        tokens. That is the right default for an operator creating a
        key by hand, and the wrong one when the caller is itself
        scoped -- see the REST layer, which passes its own scopes down
        so a key cannot be minted with more privilege than the caller
        creating it.

        Returns the new nonce, as it always has, wrapped as a SecretStr
        to match NamespaceKey.rotate(). Only one caller uses the return
        value -- get_api_token() below, which hands it straight to
        create_token() and so never needs it unwrapped.

        That nonce comes from the mint rather than from the key's nonce
        property. The property re-reads the attributes row and is
        Optional because a concurrent hard delete can empty it, so
        returning it would make this Optional too, and create_token()
        declares a SecretStr and unwraps immediately. Reading the value
        the mint already produced is both honestly typed and one fewer
        database read on the key creation path.
        """
        key = namespace_key.NamespaceKey.new(
            self.uuid, name, value, expiry=expiry, scopes=scopes)
        if key.minted_nonce is None:
            # Unreachable: new() sets this on all three of its paths.
            # Asserted rather than assumed because the alternative is
            # create_token() raising AttributeError deep inside JWT
            # minting, where the cause is far from obvious.
            raise exceptions.WriteException(
                f'namespace key {self.uuid}:{name} minted no nonce')
        return key.minted_nonce

    def remove_key(self, name: str) -> None:
        """Remove one of this namespace's keys.

        Key removal has always been immediate and complete: the name
        becomes available for reuse and outstanding tokens for the key
        stop validating on their next request. That is a hard delete
        rather than the soft delete the expiry sweep performs, because
        a soft deleted key would keep its (namespace, name) row and
        re-adding the same name would then have to resurrect a deleted
        object, which objects are not permitted to do.

        Removing a key which does not exist is not an error, matching
        the previous behaviour.
        """
        key = namespace_key.NamespaceKey.from_db_by_name(self.uuid, name)
        if not key:
            return
        key.hard_delete()

    @property
    def trust(self) -> list[str]:
        attrs = self._load_attributes()
        if not attrs:
            return []
        return list(attrs.trust)

    def add_trust(self, namespace: str) -> None:
        with self.get_lock_attr('trust', 'Add trust'):
            self._invalidate_attributes()
            attrs = self._ensure_attributes()
            if namespace not in attrs.trust:
                attrs.trust = list(attrs.trust) + [namespace]
                self._save_attributes(fields=['trust'])

    def remove_trust(self, namespace: str) -> None:
        with self.get_lock_attr('trust', 'Remove trust'):
            # You cannot remove the trust of the system namespace, because if you could
            # then the cluster admin wouldn't see your resources.
            if namespace == 'system':
                return

            self._invalidate_attributes()
            attrs = self._ensure_attributes()
            if namespace in attrs.trust:
                new_trust = [n for n in attrs.trust if n != namespace]
                attrs.trust = new_trust
                self._save_attributes(fields=['trust'])

    def hard_delete(self) -> None:
        # Keys are owned by the namespace and are meaningless without
        # it, so they go too. This used to happen for free, because the
        # keys lived in the namespace attributes row.
        # Every key, whatever its state or expiry -- this is the last
        # chance to remove them.
        for key, _ in namespace_key.keys_with_attributes(
                self.uuid, include_expired=True):
            key.hard_delete()

        # Mapping rules are owned the same way and go for the same
        # reason. Leaving one behind would be worse than leaving a key
        # behind: a rule names its namespace by name, so if the name
        # were ever recreated the new owner would inherit a federation
        # trust they never asked for.
        for rule in mapping_rule.rules_in_namespace(self.uuid):
            rule.hard_delete()

        # Trusts naming this namespace are *not* owned by it -- they
        # live on whichever other namespaces granted them -- but they
        # have to go for the same reason the mapping rules do, and the
        # consequence of missing one is the same. See
        # revoke_inbound_trust() for why a stale trust is dangerous
        # rather than merely untidy. This is the backstop: the REST
        # delete handler revokes at soft delete, so by the time we get
        # here there is usually nothing left to do.
        revoke_inbound_trust(self.uuid, 'namespace hard deleted')

        # Capacity claims are owned the same way, and leaving one behind
        # is worse than leaving a key or a rule behind: a claim holds
        # cluster capacity in cluster_capacity.claimed_*, and with its
        # namespace gone nothing would ever release it. The cluster would
        # simply have less capacity than it has, permanently, with no
        # object left to explain why. Deleting through the claim object
        # rather than the row is what returns the capacity -- see
        # NamespaceClaim.hard_delete().
        for claim in namespace_claim.claims_in_namespace(self.uuid):
            claim.hard_delete()

        # Instances and networks are not cascade deleted by their
        # namespace the way a key or a rule is -- deleting one is real
        # work on a hypervisor or the network node, which is why the
        # REST delete handler refuses a namespace still holding either
        # rather than deleting it on the caller's behalf. But both are
        # reachable only through their namespace, so one which gets this
        # far has no owner and nothing which will ever sweep it: no
        # namespace, and no state the deleted object sweep looks at
        # (issues 4847 and 4863). An outlived network is worse than an
        # orphaned row, too: it still holds a vxlan id, a netns, dnsmasq,
        # NAT rules and IPAM reservations. This is the backstop for
        # whatever arrives here anyway -- a create which raced the
        # namespace delete, or an object left behind by a release which
        # counted an errored instance or network as already gone.
        #
        # The delete is enqueued rather than the row being hard deleted
        # here, because the host state is the point: hard deleting the
        # row would release the capacity but leave the disks, interfaces,
        # vxlan or dnsmasq with nothing left to explain them. A deleted
        # object is left alone, because the deleted object sweep already
        # owns it and does not need this namespace to find it.
        #
        # This is one attempt, not a retry loop. The namespace rows go
        # below in the same pass, so if the enqueued delete later fails
        # the object lands in error with no namespace, and nothing will
        # run this again for it. Holding the namespace back until its
        # instances and networks are gone was the alternative, and it is
        # worse: one which can never be deleted (its hypervisor is gone
        # for good, say) would wedge the namespace in the sweep for ever,
        # re-enqueueing a doomed delete on every pass. The refusal in the
        # REST handler is the real guard; this only catches what got
        # past it, and the audit event below says so on the object where
        # an operator will find it. The event is worded as an attempt
        # and written first: enqueue_delete() can return without
        # enqueueing (and events that itself) or raise, and in either
        # case the event should still be true.
        #
        # Instances go first, because a network's delete cannot finish
        # while an instance still holds an interface on it.
        #
        # It runs after the key, rule, trust and claim removals rather
        # than first, because enqueueing can raise -- enqueue_delete()
        # raises DatabaseUnavailable when it cannot read the instance's
        # outstanding operations, and a network's delete raises when its
        # operation cannot be written. Raising here aborts the pass and
        # leaves the namespace rows for the sweep's next one, which is
        # the right outcome -- but it should not also defer the trust
        # revocation, which is the step that matters for security.
        #
        # Never for the system namespace: the object iterator reads a
        # namespace of 'system' as "every namespace" (see
        # DatabaseBackedObjectIterator.get_iterator()), so these loops
        # would enqueue a delete for every instance and network on the
        # cluster. The REST handler refuses to delete system and nothing
        # else reaches here for it, but the guard costs one line.
        #
        # Imported here rather than at the top of the file:
        # shakenfist.instance reaches shakenfist.namespace through
        # shakenfist.artifact, and shakenfist.network.network reaches it
        # through shakenfist.instance, so a module level import of
        # either is a cycle.
        if self.uuid != 'system':
            from shakenfist import instance as instance_module
            for i in instance_module.instances_in_namespace(self.uuid):
                if i.state.value == dbo.STATE_DELETED:
                    continue
                i.add_event(
                    EVENT_TYPE_AUDIT,
                    'attempting deletion from namespace hard delete, '
                    'instance outlived its namespace', log_as_error=True)
                i.enqueue_delete()

            from shakenfist.network import network as network_module
            for n in network_module.networks_in_namespace(self.uuid):
                if n.state.value == dbo.STATE_DELETED:
                    continue
                n.add_event(
                    EVENT_TYPE_AUDIT,
                    'deletion request from namespace hard delete, network '
                    'outlived its namespace', log_as_error=True)
                n.delete_on_network_node()

        # Blob container entries name their namespace by name, and the
        # name becomes available for reuse once the row below goes, so
        # an entry left behind would be inherited by whoever creates the
        # name next -- they would see names in a container which nobody
        # in their namespace ever extracted. This is the only path which
        # removes them: the entries belong to the namespace rather than
        # to any object the loops above delete.
        # A failed delete reports -1, and freeing the name on top of one
        # is what the paragraph above describes. Raise instead: the
        # deleted object sweep which calls this retries, and a namespace
        # which stays deleted-but-present costs nothing meanwhile. An
        # older gateway answering UNIMPLEMENTED mid-upgrade reaches here
        # too, which is the window the schema migration note describes.
        if mariadb.delete_blob_entries_for_namespace(self.uuid) < 0:
            raise exceptions.DatabaseUnavailable(
                'could not delete blob entries for namespace %s, so its '
                'name is not safe to release' % self.uuid)

        mariadb.delete_namespace_attributes(self.uuid)
        mariadb.delete_namespace(self.uuid)
        super().hard_delete()

    def external_view(self) -> dict[str, Any]:
        # If this is an external view, then mix back in attributes that users expect
        retval: dict[str, Any] = self._external_view()
        del retval['uuid']
        retval.update({
            'name': self.uuid,
            'keys': [],
            'trust': {
                'full': self.trust
            }
        })

        # Mix in key names, read through the joined accessor rather than
        # through the keys property. This view wants nothing but the
        # names, and that property belongs to the authentication path:
        # it hands out a hash and a nonce per key, which nothing here
        # looks at and which an operator visible shape should not be
        # carrying around at all. The names, their order and the
        # exclusion of expired keys are all unchanged.
        for key, _ in namespace_key.keys_with_attributes(
                self.uuid, now=time.time()):
            retval['keys'].append(key.name)

        return retval


def revoke_inbound_trust(namespace: str, reason: str) -> list[str]:
    """Remove `namespace` from the trust list of every other namespace.

    A trust names a namespace by name, not by uuid, and namespace names
    become available for reuse: the REST create handler refuses a name
    whose static row still exists, but the cluster maintainer hard
    deletes deleted namespaces after a delay and that removes the row.
    So a trust which outlives the namespace it names is a latent
    privilege escalation -- whoever next creates that name inherits
    every trust still pointing at it, without the granting namespace
    doing anything or being told.

    Namespace.hard_delete() already removes this namespace's mapping
    rules with exactly this reasoning. Trust was the other half of it.

    Returns the names of the namespaces which were changed.

    Only active namespaces are swept. A deleted namespace cannot be
    the victim of an inherited trust: deleting one requires it to hold
    no instances or networks and cascade deletes its artifacts, so
    there is nothing left for a trust to expose.

    This walks the active namespaces rather than querying for the ones
    which trust `namespace`. Trust is a JSON list in
    namespace_attributes, so a pushdown would need JSON_CONTAINS and a
    new RPC; namespaces number in the tens and deleting one is rare and
    already expensive, so the scan is not worth that. Revisit if either
    changes.
    """
    revoked: list[str] = []

    for ns in Namespaces([], prefilter='active'):
        if ns.uuid == namespace:
            continue
        if namespace not in ns.trust:
            continue

        ns.remove_trust(namespace)
        ns.add_event(
            EVENT_TYPE_AUDIT, 'trust revoked, trusted namespace is gone',
            extra={'untrusted-namespace': namespace, 'reason': reason})
        revoked.append(ns.uuid)

    if revoked:
        LOG.with_fields({
            'namespace': namespace,
            'revoked-from': revoked,
            'reason': reason
        }).info('Revoked trusts naming a deleted namespace')

    return revoked


def revoke_trusts_naming_missing_namespaces(
        reason: str) -> dict[str, list[str]]:
    """Remove trust entries which name a namespace that does not exist.

    revoke_inbound_trust() is event driven: it fires when a namespace is
    deleted, and only from the two delete paths which call it. That
    leaves three ways a trust can end up naming a namespace which is
    not there -- it was granted before that revocation existed, it was
    granted for a name which never existed at all (the REST grant
    handler now refuses that, but entries predating the check remain),
    or a future delete path forgets to revoke. This is the standing
    reconciliation behind all three, and it needs to know nothing about
    how an entry came to be wrong.

    "Does not exist" means no namespace static row carries the name,
    which is exactly the condition under which the REST create handler
    will let somebody else take it. A namespace which exists but is
    deleted keeps its inbound trusts: its name is not available for
    reuse yet, and Namespace.hard_delete() revokes them at the moment
    it becomes available.

    Only active namespaces are swept, for the reason
    revoke_inbound_trust() gives.

    Returns a dict of trusting namespace name to the names revoked
    from it.
    """
    existing = set(mariadb.get_all_namespace_names() or [])
    if not existing:
        # A cluster we are running inside has at least the system
        # namespace, so an empty answer is a failed read rather than an
        # empty cluster. Revoking every trust in the cluster is not an
        # acceptable response to a failed read.
        LOG.warning('No namespaces found, skipping stale trust sweep')
        return {}

    revoked: dict[str, list[str]] = {}
    for ns in Namespaces([], prefilter='active'):
        for trusted in ns.trust:
            if trusted in existing:
                continue

            if trusted == 'system':
                # remove_trust() refuses to remove the system trust
                # whatever it is asked, because a namespace the cluster
                # admin cannot see is worse than a stale trust. Asking
                # anyway would report a revocation which did not
                # happen, so this is not an existence question.
                continue

            # Confirm with a second read before acting. The listing is
            # taken once per pass, and _persist_pydantic_upgrade()
            # deletes and recreates a namespace's static row to change
            # its version, so a listing taken inside that window is
            # missing a live namespace. One read per candidate costs
            # nothing because candidates are rare, and revoking a live
            # trust is not a cheap mistake.
            if Namespace.from_db(trusted, suppress_failure_audit=True):
                continue

            ns.remove_trust(trusted)
            ns.add_event(
                EVENT_TYPE_AUDIT, 'trust revoked, trusted namespace is gone',
                extra={'untrusted-namespace': trusted, 'reason': reason})
            revoked.setdefault(ns.uuid, []).append(trusted)

    if revoked:
        LOG.with_fields({
            'revoked': revoked,
            'reason': reason
        }).info('Revoked trusts naming namespaces which do not exist')

    return revoked


class Namespaces(dbo_iter):
    base_object = Namespace

    def _resolve_prefilter_to_states(self) -> set[str]:
        """Preserve the behaviour from before namespaces were listed via SQL
        pushdown: when no prefilter is set, do not filter on state (return
        every namespace). The base-class default of ACTIVE_STATES is used
        when a prefilter is explicitly given.
        """
        if self.prefilter is None:
            return set()
        return super()._resolve_prefilter_to_states()

    def __iter__(self) -> Iterator[Any]:
        # NamespaceData has no .uuid attribute (namespace uses name as
        # primary key), so we iterate _find directly rather than going
        # through get_iterator() which assumes a .uuid field on the data.
        # Sort by name for stable output — the pre-pushdown path used
        # mariadb.get_all_namespace_names() which returned names in
        # alphabetical order, and at least one REST test asserts that.
        target_states = self._resolve_prefilter_to_states()
        criteria = ObjectFilterCriteria(states=list(target_states), namespace=None)
        for data in sorted(self._find(criteria), key=lambda d: d.name):
            n = Namespace(data)
            if not n:
                continue
            out = self.apply_filters(n)
            if out:
                yield out


def usable_key_counts(
        now: Optional[float] = None) -> Optional[dict[str, int]]:
    """How many keys could authenticate right now, in each namespace.

    A namespace with none of these cannot be authenticated to at all,
    and for the system namespace that locks every deploy, every sf-ctl
    call and the private CI conductor out at once (issue 3836). Nothing
    in the write path can prevent it -- an operator can delete the last
    key by hand, and the expiry sweep soft deletes the last key if
    nothing replaced it -- so this is the question a health signal asks
    rather than a guard.

    The three terms are the ones the authentication read path itself
    joins on, asked as a count: an attributes row (the join inside
    keys_with_attributes()), an unlapsed expiry (filtered in SQL
    against ``now``), and an object state the cluster considers active
    (one bulk query rather than a point read per key, as in issue
    3814 -- a stateless zombie key authenticates today but is not a key
    an operator should be relying on, and the orphan reconciler repairs
    it).

    Returns a dict of namespace name to count, or None when the state
    listing could not be read. None is deliberately distinct from a
    count of zero: "we cannot tell" must not be published as "nobody
    can authenticate". An unreachable database tier raises
    DatabaseUnavailable instead, which is not the same thing either --
    a caller which has no answer to give must say so rather than
    answering zero.
    """
    if now is None:
        now = time.time()

    active = mariadb.get_objects_by_state(
        ObjectType.NAMESPACE_KEY,
        sorted(namespace_key.NamespaceKey.ACTIVE_STATES))
    if active is None:
        return None
    active_uuids = set(active)

    counts: dict[str, int] = {}
    for ns in Namespaces(filters=[], prefilter='active'):
        counts[ns.uuid] = sum(
            1 for key, _ in namespace_key.keys_with_attributes(
                ns.uuid, now=now)
            if str(key.uuid) in active_uuids)
    return counts


CACHED_TOKENS: dict[str, tuple[float, str]] = {}


def get_api_token(base_url: str, namespace: str = 'system') -> str:
    if namespace in CACHED_TOKENS:
        expiry, access_token = CACHED_TOKENS[namespace]
        if expiry - time.time() > 15:
            return 'Bearer %s' % access_token

    auth_url = base_url + '/auth'
    LOG.info('Fetching %s auth token from %s', namespace, auth_url)

    ns = Namespace.from_db(namespace)
    if ns is None:
        # Nothing can mint a token for a namespace which is not there.
        # Raised rather than returned, because every caller puts the
        # result straight into an Authorization header.
        raise exceptions.NamespaceMissing(
            f'cannot mint an API token for missing namespace {namespace}')

    # Service keys are cluster generated, so they carry the recognisable
    # sfk_ format like any other secret we mint ourselves.
    key = credentials.generate()
    unique = ''.join(secrets.choice(string.ascii_letters) for i in range(5))
    keyname = '_service_key_%s' % unique
    expiry = time.time() + 300
    nonce = ns.add_key(keyname, key, expiry=expiry)

    # Cheat and don't actually call the auth API to create a token, just call its
    # underlying code, thus saving a network round trip.
    token = access_tokens.create_token(ns, keyname, nonce, duration=5)

    access_token = str(token['access_token'])
    CACHED_TOKENS[namespace] = (expiry, access_token)
    return 'Bearer %s' % access_token


def namespace_is_trusted(namespace: str, requestor: str) -> bool:
    if namespace == requestor:
        return True

    ns = Namespace.from_db(namespace, suppress_failure_audit=True)
    if not ns:
        return False

    if requestor not in ns.trust:
        return False

    return True
