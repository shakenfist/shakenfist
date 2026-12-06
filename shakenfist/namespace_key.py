# Copyright 2019 Michael Still and contributors
#
# NamespaceKey is an authentication key owned by a namespace. It is the
# thing an operator names when creating an API key, and the thing a
# JWT's "<namespace>:<keyname>" identity string refers to.
#
# Keys used to be anonymous entries in the namespace_attributes "keys"
# JSON column, which no longer exists: they are first-class objects
# with their own tables, lifecycle, events, expiry and reaping. See
# docs/developer_guide/authentication.md.
#
# The secret material (the base64 encoded secret hash and the nonce)
# lives in the attributes row because rotation mutates it. It is never
# returned by external_view(), and never written into an event.

import base64
import hashlib
import secrets
import time
from collections.abc import Iterator
from typing import Any
from typing import Optional
from uuid import uuid4

import bcrypt
from pydantic import SecretStr
from shakenfist_utilities import logs  # noreorder
from shakenfist_utilities import random as sfrandom  # noreorder

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.baseobject import as_uuid
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.baseobject import DatabaseBackedObjectIterator as dbo_iter
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_MUTATE
from shakenfist.schema.namespace_key_attributes import NamespaceKeyAttributesData
from shakenfist.schema.namespace_key_data import NamespaceKeyData
from shakenfist.schema.object_filter import ObjectFilterCriteria
from shakenfist.schema.object_types import ObjectType
from shakenfist.util import credentials
from shakenfist.util import exceptions as util_exceptions


LOG, _ = logs.setup(__name__)


# A stored hash is base64 of a self describing ASCII blob. bcrypt's own
# blobs begin "$2b$"; a cluster minted secret's blob begins with this
# marker instead. Both live in the same VARCHAR(255), so telling them
# apart costs no column, no migration and no backfill -- a key written
# before this marker existed still verifies the way it was written.
SHA256_MARKER = b'$sha256$'


def _sha256_blob(plaintext_secret: str) -> bytes:
    return SHA256_MARKER + hashlib.sha256(
        plaintext_secret.encode('utf-8')).hexdigest().encode('utf-8')


def hash_secret(plaintext_secret: str) -> str:
    """Hash a key secret for storage.

    An operator chosen secret is hashed exactly as Namespace.add_key()
    always has: bcrypt with a freshly generated salt at the library
    default cost, then base64 encoded and stored as a string. The
    encoding is load bearing: tokens minted before keys became objects
    were checked against hashes produced by precisely that expression,
    so it must not change.

    A cluster minted secret is hashed under a single unsalted SHA-256
    instead. bcrypt's salt and work factor exist to make an offline
    guess of a *low entropy* secret expensive and to defeat a
    precomputed table; credentials.generate() emits roughly 190 bits of
    uniform randomness, which has nothing to precompute against and
    which no work factor makes meaningfully harder to guess, so neither
    buys anything here. It is the reasoning behind high entropy API
    tokens of the GitHub and Stripe shape being stored under a single
    fast hash.

    What the work factor does buy is the defect this exists to remove.
    /auth compares a presented secret against every live key in the
    named namespace, so the cost of that public, anonymous route is
    linear in the namespace's live key count -- about 247ms per bcrypt
    comparison on 2026 hardware. Both minting routes which a caller can
    drive, the federated token exchange and the human login, *append* a
    cluster minted key per success with a lifetime of up to
    MAX_KEY_TTL_SECONDS, so a busy namespace legitimately accumulates
    thousands of live keys and one anonymous request then pays for all
    of them. Under SHA-256 that same scan costs microseconds per key,
    which bounds the fan-out without refusing a mint anybody earned.

    The choice is made from the secret's own shape rather than from who
    is calling, because the sfk_ prefix is reserved -- an operator
    supplied secret cannot be shaped this way, which is enforced by
    _validate_key_secret() in external_api/auth.py. So the fast hash is
    reachable only for a secret the cluster generated itself.
    """
    if credentials.looks_valid(plaintext_secret):
        return str(base64.b64encode(_sha256_blob(plaintext_secret)), 'utf-8')
    return str(base64.b64encode(
        bcrypt.hashpw(plaintext_secret.encode('utf-8'), bcrypt.gensalt())),
        'utf-8')


def secret_matches(presented_secret: str, stored_hash: str) -> bool:
    """Does a presented secret match a stored hash?

    The only comparison site. Dispatch is on the stored blob's own
    marker and never on the shape of the presented secret: a cluster
    minted key hashed under bcrypt before SHA-256 storage existed must
    keep authenticating, and an operator secret must never be checked
    with the fast hash even if it somehow looked cluster minted.

    Raises ValueError for a stored value which is not a hash at all,
    which /auth records as an invalid key.
    """
    blob = base64.b64decode(stored_hash)
    if blob.startswith(SHA256_MARKER):
        # Constant time, for the same reason bcrypt.checkpw is: the
        # stored value is a hash, but a comparison which returns early
        # leaks how much of it a guess matched.
        return secrets.compare_digest(blob, _sha256_blob(presented_secret))
    return bcrypt.checkpw(presented_secret.encode('utf-8'), blob)


class NamespaceKey(dbo):
    object_type = ObjectType.NAMESPACE_KEY
    initial_version = 1
    current_version = 1

    # A key is usable while it exists and has not been deleted. Expiry is
    # enforced check-at-use by callers, not by the state machine.
    ACTIVE_STATES = {dbo.STATE_INITIAL, dbo.STATE_CREATED}
    HEALTHY_STATES = {dbo.STATE_INITIAL, dbo.STATE_CREATED}

    # docs/developer_guide/state_machine.md has a description of these
    # states. Key operations are atomic, so there is no error state. The
    # standard reaper hard deletes soft deleted keys once they have been
    # in the deleted state for config.CLEANER_DELAY.
    state_targets: dict[
            Optional[str],
            Optional[tuple[str, ...]]] = {  # type: ignore[assignment]
        None: (dbo.STATE_INITIAL,),
        dbo.STATE_INITIAL: (dbo.STATE_CREATED, dbo.STATE_DELETED),
        dbo.STATE_CREATED: (dbo.STATE_DELETED,),
        dbo.STATE_DELETED: None,
    }

    def __init__(self, static_values: dict[str, Any]) -> None:
        self.upgrade(static_values)

        super().__init__(static_values['uuid'], static_values.get('version'))

        self.__namespace: str = static_values['namespace']
        self.__name: str = static_values['name']

        # The nonce this call minted, when this object came from new()
        # or rotate(). It is None on an object read from the database,
        # which is every other way of getting one.
        #
        # This exists so a caller which has just minted a key can use
        # the nonce without re-reading it. The nonce property does a
        # fresh point read and is therefore Optional -- correctly, since
        # a concurrent hard delete can empty it -- but a caller minting
        # a token from the key it just created needs a value, not a
        # maybe. See Namespace.add_key().
        self.minted_nonce: Optional[SecretStr] = None

    @classmethod
    def _static_values_to_dict(cls, data: NamespaceKeyData) -> dict[str, Any]:
        return {
            'uuid': str(data.uuid),
            'namespace': data.namespace,
            'name': data.name,
            'version': data.version
        }

    @classmethod
    def _db_create(cls, object_uuid: str,
                   metadata: dict[str, Any]) -> None:
        """Create the static and attributes rows for a new key.

        Note that the base class writes the metadata dict verbatim into
        an audit event, so the hash and the nonce are stripped from the
        copy it is given -- no secret material in the event log.
        """
        _uuid = as_uuid(object_uuid)

        loggable = {k: v for k, v in metadata.items()
                    if k not in ('key', 'nonce')}
        super()._db_create(str(_uuid), loggable)

        mariadb.create_namespace_key(NamespaceKeyData(
            uuid=_uuid,
            namespace=metadata['namespace'],
            name=metadata['name'],
            version=metadata['version']
        ))

        mariadb.create_namespace_key_attributes(NamespaceKeyAttributesData(
            uuid=_uuid,
            key=metadata['key'],
            nonce=metadata['nonce'],
            expiry=metadata.get('expiry'),
            scopes=metadata.get('scopes'),
            provenance=metadata.get('provenance')
        ))

    @classmethod
    def _db_get(cls, object_uuid: str) -> Optional[dict[str, Any]]:
        """Get NamespaceKey static values from MariaDB."""
        data = mariadb.get_namespace_key(as_uuid(object_uuid))
        if not data:
            return None
        return cls._static_values_to_dict(data)

    @classmethod
    def from_static_data(cls, data: NamespaceKeyData) -> 'NamespaceKey':
        """Build a key object from a static row already read from the DB.

        For callers which have used one of the joined accessors and so
        already hold the row -- rehydrating via from_db() would be a
        second read of something we are looking at.
        """
        return cls(cls._static_values_to_dict(data))

    @classmethod
    def from_db_by_name(cls, namespace: str,
                        name: str) -> Optional['NamespaceKey']:
        """Look up a key by its unique (namespace, name) pair.

        This is a single indexed point read, which is what token
        validation does once per request. A miss is an entirely normal
        outcome for an authentication attempt, so unlike from_db() it
        does not write a "non-existent object" audit event.
        """
        row = mariadb.get_namespace_key_by_name(namespace, name)
        if not row:
            return None
        static_data, _ = row
        return cls.from_static_data(static_data)

    @classmethod
    def zombie_repair_state(cls, object_uuid: str) -> str:
        """Repair a stateless key forward if it can still authenticate.

        Neither Namespace.lookup_key() nor keys_with_attributes() looks
        at object state: each joins the static row to its attributes row
        and checks expiry. So a key with no state row but with its
        attributes authenticates, and marking it deleted would lock out
        whoever holds it (issue 3836). Such a key is repaired to
        created, after which the expiry sweep governs it normally.

        A key with no attributes row has no secret to compare against,
        so nothing can authenticate with it and it is garbage. Expiry
        is deliberately not consulted here: an expired key repaired to
        created is soft deleted by the expiry sweep, which is the path
        that is meant to do that.

        A failed attributes read raises DatabaseUnavailable rather than
        reading as "absent", so the reconciler leaves the key alone.
        """
        if mariadb.get_namespace_key_attributes(as_uuid(object_uuid)):
            return cls.STATE_CREATED
        return cls.STATE_DELETED

    @classmethod
    def new(cls, namespace: str, name: str, plaintext_secret: str,
            expiry: Optional[float] = None,
            scopes: Optional[list[str]] = None,
            provenance: Optional[dict[str, Any]] = None) -> 'NamespaceKey':
        """Create a key, or rotate the existing key of that name.

        Namespace.add_key() has always overwritten an existing entry of
        the same name with a new hash, a new nonce, and whatever expiry
        the caller passed (including no expiry at all). That
        overwrite-as-rotation semantic is preserved here: outstanding
        tokens for the old secret stop validating because the nonce
        changed, but the key object, its uuid, and its event history
        survive.

        The returned object carries the nonce this call minted in
        ``minted_nonce``, on every one of the three paths out. Callers
        which need it must read that rather than the nonce property,
        which re-reads from the database and so can legitimately come
        back empty.

        A rotation also repairs a key which has no state row (issue
        3836): a create whose state write failed leaves exactly that,
        and the caller's retry arrives here as a rotation.
        """
        existing = cls.from_db_by_name(namespace, name)
        if existing:
            existing.rotate(plaintext_secret, expiry=expiry, scopes=scopes,
                            provenance=provenance)
            existing._heal_missing_state()
            return existing

        key_uuid = str(uuid4())
        nonce = SecretStr(sfrandom.random_id())
        cls._db_create(key_uuid, {
            'uuid': key_uuid,
            'namespace': namespace,
            'name': name,
            'version': cls.current_version,
            # Wrapped here rather than left for the model to coerce, so
            # that the strip in _db_create() is belt and this is braces:
            # if that filter were ever removed, the audit event would
            # carry asterisks rather than the hash and the nonce.
            'key': SecretStr(hash_secret(plaintext_secret)),
            'nonce': nonce,
            'expiry': expiry,
            'scopes': scopes,
            'provenance': provenance
        })

        k: Optional['NamespaceKey'] = cls.from_db(
            key_uuid, suppress_failure_audit=True)
        if not k:
            # Another writer inserted a key of this name between the
            # lookup above and our insert, and the unique (namespace,
            # name) index rejected ours. Clean up the attributes row
            # orphaned by the rejected insert, then treat the call as
            # the rotation it would have been.
            mariadb.delete_namespace_key_attributes(as_uuid(key_uuid))
            existing = cls.from_db_by_name(namespace, name)
            if not existing:
                raise exceptions.WriteException(
                    f'namespace key {namespace}:{name} was not persisted')
            existing.rotate(plaintext_secret, expiry=expiry, scopes=scopes,
                            provenance=provenance)
            existing._heal_missing_state()
            return existing

        k.minted_nonce = nonce
        k.state = cls.STATE_INITIAL  # type: ignore[misc]
        k.state = cls.STATE_CREATED  # type: ignore[misc]
        return k

    def _heal_missing_state(self) -> None:
        """Give a key which has no state row the states a create writes.

        Issue 3836: a create which failed between the row inserts and
        the state writes leaves a live key with no state row, and the
        retry reaches new() as a rotation, which writes no state. Does
        nothing for a key which already has a state, except one left in
        initial by a heal which could not finish -- see below.

        The read is get_state_checked() rather than the state property.
        That property is get_state(), which returns None both for a key
        with no state row and for a read which failed, and this caller
        acts on absence. from_db_by_name() applies no state filter, so a
        soft deleted key reaches here: were a read failure to read as
        absence, the heal would write initial over deleted and undelete
        a key an operator had revoked. The "objects do not undelete"
        guard cannot catch that, because it re-reads the same way and
        so misreads it the same way.

        Nothing is allowed to escape, the read included. rotate() has
        already replaced the secret by the time we are called, so
        raising here would lose the caller a secret which is live in the
        database -- the key would authenticate with a value nobody
        holds. A key left in initial is in ACTIVE_STATES and is no
        longer stateless, so expiry governs it normally and the next
        rotation finishes the job. The expected failures -- the tier
        going away (DatabaseUnavailable is what _grpc_call raises on an
        exhausted retry budget, and since issue 5019 no wrapper catches
        it) and a write the store or
        the state machine refused -- are logged here; anything else is
        recorded by the catch-all, which is what makes "nothing escapes"
        a property of this method rather than of today's callees.
        """
        try:
            self._repair_missing_state()
        except Exception as e:
            util_exceptions.ignore_exception(
                f'state repair of rotated key {self.uuid}', e)

    def _repair_missing_state(self) -> None:
        """The body of _heal_missing_state(), which contains its raises."""
        try:
            readable, state = mariadb.get_state_checked(
                self.object_type, str(self.uuid))
        except exceptions.DatabaseUnavailable:
            readable, state = False, None
        if not readable:
            LOG.with_fields({
                'namespace': self.namespace,
                'key': self.name,
                'uuid': str(self.uuid)
            }).warning('Could not tell whether a rotated key has a state '
                       'row, so its state was left alone')
            return

        value = state.value if state else None
        if value not in (None, self.STATE_INITIAL):
            return

        try:
            if value is None:
                self.state = self.STATE_INITIAL  # type: ignore[misc]
            self.state = self.STATE_CREATED  # type: ignore[misc]
        except (exceptions.InvalidStateException,
                exceptions.StateWriteFailed,
                exceptions.DatabaseUnavailable) as e:
            LOG.with_fields({
                'namespace': self.namespace,
                'key': self.name,
                'uuid': str(self.uuid),
                'error': str(e)
            }).warning('Failed to repair the state of a rotated key')
            return

        if value is None:
            audit = 'rotation repaired a key which had no state row'
        else:
            audit = ('rotation finished repairing a key which an earlier '
                     'repair left in initial')
        self.add_event(EVENT_TYPE_AUDIT, audit)

    def rotate(self, plaintext_secret: str, expiry: Optional[float] = None,
               scopes: Optional[list[str]] = None,
               provenance: Optional[dict[str, Any]] = None) -> SecretStr:
        """Replace the key's secret with a new hash and a new nonce.

        The whole mutable attribute set is replaced, not just the
        secret, because that is what overwriting a key of the same name
        has always done: passing no expiry clears any expiry the key
        used to have.

        Returns the new nonce, as Namespace.add_key() does today, and
        wrapped for the same reason the stored value is: a nonce tells a
        holder of captured tokens which of them are still live. It is
        also recorded on the object as ``minted_nonce``, which is how
        new() surfaces it when the caller cannot see which of create or
        rotate it performed.
        """
        _uuid = as_uuid(self.uuid)
        nonce = SecretStr(sfrandom.random_id())

        with self.get_lock_attr('key', 'Rotate key'):
            attrs = NamespaceKeyAttributesData(
                uuid=_uuid,
                key=SecretStr(hash_secret(plaintext_secret)),
                nonce=nonce,
                expiry=expiry,
                scopes=scopes,
                provenance=provenance
            )
            if not mariadb.update_namespace_key_attributes(attrs):
                # The attributes row is written with the static row and
                # should always exist. If it somehow does not we create
                # it, because the alternative is silently leaving the
                # previous secret working.
                mariadb.create_namespace_key_attributes(attrs)

        # Note that neither the hash nor the nonce may appear here.
        self.add_event(EVENT_TYPE_MUTATE, 'rotated key',
                       extra={'expiry': expiry})
        self.minted_nonce = nonce
        return nonce

    # Static values
    @property
    def namespace(self) -> str:
        return self.__namespace

    @property
    def name(self) -> str:
        return self.__name

    # Mutable attributes
    def _attributes(self) -> Optional[NamespaceKeyAttributesData]:
        return mariadb.get_namespace_key_attributes(as_uuid(self.uuid))

    @property
    def key(self) -> Optional[SecretStr]:
        """The base64 encoded secret hash. Secret -- never externalise.

        Returned wrapped, so a caller which logs it gets asterisks. The
        only consumer needing the real value is secret_matches(), which
        /auth calls after unwrapping explicitly.
        """
        attrs = self._attributes()
        if not attrs:
            return None
        return attrs.key

    @property
    def nonce(self) -> Optional[SecretStr]:
        """The nonce embedded in tokens minted from this key.

        Secret in the sense that it must never leave the cluster: it is
        the revocation handle, and rotation changes it. Returned wrapped
        for the same reason as key(); the token minting path unwraps it
        into the JWT claim.
        """
        attrs = self._attributes()
        if not attrs:
            return None
        return attrs.nonce

    @property
    def expiry(self) -> Optional[float]:
        attrs = self._attributes()
        if not attrs:
            return None
        return attrs.expiry

    @property
    def scopes(self) -> Optional[list[str]]:
        attrs = self._attributes()
        if not attrs:
            return None
        return attrs.scopes

    @property
    def provenance(self) -> Optional[dict[str, Any]]:
        attrs = self._attributes()
        if not attrs:
            return None
        return attrs.provenance

    def expired(self, now: Optional[float] = None) -> bool:
        """Has this key passed its expiry?

        Enforcement is check-at-use: callers ask this question, they do
        not rely on the reaper having removed the key yet.
        """
        expiry = self.expiry
        if expiry is None:
            return False
        if now is None:
            now = time.time()
        return now > expiry

    def external_view(self) -> dict[str, Any]:
        """The operator visible view of a key.

        Deliberately without the hash and the nonce. That does not make
        it publishable to everyone who can see the namespace, though,
        because ``provenance`` names the person a login minted the key
        for -- their subject identifier, the identifier of the token
        they presented, and the claims it satisfied. The audience which
        can read a namespace's keys is the namespace itself, the system
        namespace, and every namespace the target has granted full
        trust to, and the minting path states the rule this view cannot
        enforce: who logged in is recorded in provenance, which an
        administrator reads, rather than in the key's name, which
        everyone who can list the namespace's keys can see (see
        ``external_api/auth.py``).

        So an API response is built from a caller sensitive projection
        rather than from this. This is the whole view, for a reader
        entitled to the whole of it.
        """
        retval: dict[str, Any] = self._external_view()
        retval.update({
            'namespace': self.namespace,
            'name': self.name,
            'expiry': self.expiry,
            'scopes': self.scopes,
            'provenance': self.provenance
        })
        return retval

    def delete(self) -> None:
        """Soft delete. The reaper hard deletes later."""
        self.state = self.STATE_DELETED  # type: ignore[misc]


def keys_with_attributes(
        namespace: str, include_expired: bool = False,
        now: Optional[float] = None
) -> list[tuple[NamespaceKey, NamespaceKeyAttributesData]]:
    """Every key in a namespace, paired with its attributes.

    The find accessor returns each static row joined with its
    attributes row, so callers which need the secret material get it
    for free. The alternative -- iterating NamespaceKeys and then
    reading .key and .nonce -- would cost two extra point reads per
    key on /auth, which is already doing a comparison per key.

    Expired keys are filtered out in SQL unless include_expired is
    set. Pass ``now`` when the caller owns the clock, so that its
    expiry decisions and this one cannot disagree.

    Note that this deliberately does not filter on object state. The
    only thing which soft deletes a key is the expiry sweep, and such
    a key is by construction already excluded by the expiry filter;
    user requested removal is a hard delete. That claim also relies on
    the orphan reconciler repairing a live stateless key forward to
    created via zombie_repair_state() rather than deleting it (issue
    3836). Any future soft delete path must revisit that, here and in
    Namespace.lookup_key().

    That construction holds only while include_expired is false. A
    caller which sets it does see keys the sweep has already soft
    deleted, and stateless zombies, until the reaper hard deletes
    them -- NAMESPACE_KEY_REAP_GRACE plus CLEANER_DELAY after the key
    lapsed, which is the forensic window an audit of lapsed
    credentials wants. Such a caller must not treat presence here as
    proof a key is live.

    The rows are not ordered. A caller which presents them to a person
    should sort them.
    """
    return [
        (NamespaceKey.from_static_data(static_data), attrs)
        for static_data, attrs in mariadb.find_namespace_keys(
            namespace, include_expired=include_expired, now=now)
    ]


def key_with_attributes(
        namespace: str, name: str
) -> Optional[tuple[NamespaceKey, NamespaceKeyAttributesData]]:
    """One key of a namespace by name, paired with its attributes.

    The singular form of keys_with_attributes(), reading the unique
    and indexed (namespace, name) pair instead of scanning the
    namespace. It is the accessor token validation uses, so a caller
    which wants one key by name need not pay for every key in the
    namespace.

    Expired keys are returned, as are keys the expiry sweep has
    already soft deleted, until the reaper hard deletes them --
    NAMESPACE_KEY_REAP_GRACE plus CLEANER_DELAY after the key lapsed.
    A caller must therefore not treat a result here as proof that the
    key is live.

    Returns None when the namespace has no key of that name.
    """
    row = mariadb.get_namespace_key_by_name(namespace, name)
    if not row:
        return None

    static_data, attrs = row
    return (NamespaceKey.from_static_data(static_data), attrs)


class NamespaceKeys(dbo_iter):
    base_object = NamespaceKey

    def __init__(self, filters: Optional[list[Any]] = None,
                 prefilter: Optional[str] = None,
                 namespace: Optional[str] = None,
                 suppress_failure_audit: bool = False,
                 include_expired: bool = True) -> None:
        super().__init__(filters=filters, prefilter=prefilter,
                         namespace=namespace,
                         suppress_failure_audit=suppress_failure_audit)
        self.include_expired = include_expired

    def _find(self, criteria: ObjectFilterCriteria) -> Iterator[Any]:
        # Listing one namespace's keys is served by the leading column
        # of the (namespace, name) unique index, with the expiry filter
        # pushed into SQL as well. The find accessor does not join
        # object_states though, so the state filter is applied here with
        # a point read per key.
        if criteria.namespace is None:
            # Nothing to push down -- fall back to the state indexed
            # default, which enumerates by state and hydrates.
            yield from super()._find(criteria)
            return

        states = set(criteria.states or [])
        for static_data, _ in mariadb.find_namespace_keys(
                criteria.namespace, include_expired=self.include_expired):
            if states:
                state = mariadb.get_state(
                    self.base_object.object_type, str(static_data.uuid))
                if state is None or state.value not in states:
                    continue
            yield static_data

    def _to_static_values(self, data: Any) -> dict[str, Any]:
        if isinstance(data, dict):
            return data
        return NamespaceKey._static_values_to_dict(data)

    def get_iterator(self) -> Iterator[tuple[str, dict[str, Any]]]:
        # The base class treats namespace='system' as "no namespace
        # filter", because for most objects the system namespace is the
        # administrator's view of everything. That is wrong for keys:
        # the system namespace owns keys of its own, and asking for them
        # must not return every other namespace's keys as well.
        target_states = self._resolve_prefilter_to_states()
        criteria = ObjectFilterCriteria(
            states=list(target_states), namespace=self.namespace)
        for data in self._find(criteria):
            if isinstance(data, dict):
                objuuid = data.get('uuid')
            else:
                objuuid = data.uuid
            yield str(objuuid), self._to_static_values(data)

    def __iter__(self) -> Iterator[Any]:
        for _, static_values in self.get_iterator():
            k = NamespaceKey(static_values)
            if not k:
                continue

            out = self.apply_filters(k)
            if out:
                yield out
