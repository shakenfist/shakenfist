# Documentation state:
#   - Has metadata calls: yes
#   - OpenAPI complete: yes
#   - Covered in user or operator docs: both
#   - API reference docs exist: yes
#        - and link to OpenAPI docs: yes
#        - and include examples: yes
#   - Has complete CI coverage: yes
import json
import re
import time
from functools import partial
from typing import Any

import flask
from flasgger import swag_from
from shakenfist_utilities import api as sf_api  # noreorder
from shakenfist_utilities import logs  # noreorder
from shakenfist_utilities import random as sf_random  # noreorder

from shakenfist import artifact
from shakenfist import baseobject
from shakenfist import constants
from shakenfist import exceptions
from shakenfist import federation
from shakenfist import instance
from shakenfist import locks
from shakenfist import mariadb
from shakenfist import namespace_key
from shakenfist import oidc_discovery
from shakenfist.network import network
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.daemons import daemon
from shakenfist.external_api import base as api_base
from shakenfist.external_api import scopes as api_scopes
from shakenfist.external_api import validation
from shakenfist.mapping_rule import MappingRule
from shakenfist.mapping_rule import MappingRules
from shakenfist.mapping_rule import MAX_KEY_TTL_SECONDS
from shakenfist.mapping_rule import RuleValidationError
from shakenfist.mapping_rule import rules_with_attributes
from shakenfist.namespace import Namespace
from shakenfist.namespace import namespace_is_trusted
from shakenfist.namespace import revoke_inbound_trust
from shakenfist.namespace import Namespaces
from shakenfist.namespace_claim import ClaimRefused
from shakenfist.namespace_claim import NamespaceClaim
from shakenfist.namespace_claim import NamespaceClaims
from shakenfist.namespace_key import NamespaceKey
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.sqlalchemy import stored_max_length
from shakenfist.schema.trusted_issuer_attributes import \
    TrustedIssuerAttributesData
from shakenfist.trusted_issuer import TrustedIssuer
from shakenfist.trusted_issuer import TrustedIssuers
from shakenfist.util import access_tokens
from shakenfist.util import credentials
from shakenfist.util import general as util_general
from shakenfist.util.access_tokens import parse_jwt_identity
from shakenfist.util.access_tokens import request_namespace


LOG, HANDLER = logs.setup(__name__)
daemon.set_log_level(LOG, 'api')


# What a namespace name may look like, published in the OpenAPI
# specification and enforced by a handler guard on create (issue
# #4250). The name is rendered verbatim into dnsmasq's conf-file on
# network nodes (domain=<namespace>.<zone> and local=/<namespace>.<zone>/
# in deploy/collection/roles/network/files/dhcp.tmpl), so the character
# set has to keep it inert there: a newline injects arbitrary dnsmasq
# directives, and comma, slash, hash and whitespace all carry meaning
# in that file. 63 is the DNS label length limit, the same ceiling
# instance names carry for the same reason. Underscore is permitted
# because existing deployments (and this repository's own CI) already
# use it; dot is not, because it would silently add DNS domain levels,
# and widening later is compatible where narrowing is not. This is
# deliberately checked only on create: every other namespace route
# resolves the name against the database and answers 404, which is a
# stronger check than a format one (see validation.py's module
# docstring), but on create there is nothing to resolve.
NAMESPACE_NAME_PATTERN = '^[a-zA-Z0-9_-]{1,%d}$' % (
    constants.NAMESPACE_NAME_MAX_LENGTH)

# The two refusals a namespace delete can answer, each defined once and
# read by both the handler which returns it and the declaration which
# publishes it. They stay two messages because they are answered by
# deleting two different things, and one definition each because the
# published wording was a third sentence naming both causes at once,
# which no caller could ever match (issue 5331).
NAMESPACE_DELETE_HAS_INSTANCES = \
    'you cannot delete a namespace with instances'
NAMESPACE_DELETE_HAS_NETWORKS = \
    'you cannot delete a namespace with networks'


def _live_namespace(name):
    """Return the named namespace if it exists and is not deleted.

    Factored out of arg_is_namespace so a handler which names a second
    namespace in its body -- the trust grant -- tests it with the same
    predicate as the one in the path, rather than restating it.
    """
    ns = Namespace.from_db(name, suppress_failure_audit=True)
    if not ns:
        return None
    if ns.state.value == dbo.STATE_DELETED:
        return None
    return ns


def arg_is_namespace(func):
    def wrapper(*args, **kwargs):
        if 'namespace' not in kwargs:
            return sf_api.error(400, 'missing namespace in request')

        ns = _live_namespace(kwargs.get('namespace'))
        if not ns:
            LOG.with_fields({'namespace': kwargs.get('namespace')}).info(
                'Namespace not found, missing or deleted')
            return sf_api.error(404, 'namespace not found')

        kwargs['namespace_from_db'] = ns
        return func(*args, **kwargs)
    return wrapper


def requires_namespace_ownership(func):
    def wrapper(*args, **kwargs):
        ns = kwargs.get('namespace')
        if not ns:
            # The sibling decorator above answers 400 for this, but
            # this one has always answered 404 and a caller may be
            # relying on that, so the guard only moves the answer
            # earlier. namespace_is_trusted() reached the same 404 by
            # way of from_db()'s falsy check.
            LOG.info('Namespace not found, ownership test in decorator')
            return sf_api.error(404, 'namespace not found')

        if not namespace_is_trusted(ns, request_namespace()):
            LOG.info('Namespace not found, ownership test in decorator')
            return sf_api.error(404, 'namespace not found')

        return func(*args, **kwargs)
    return wrapper


auth_token_example = """{
    "namespace": "system",
    "key": "oisoSe7T",
    "apiurl": "https://shakenfist/api"
}
"""


def _validate_key_name(key_name):
    """Reject key names reserved for internally minted service keys.

    Namespace creation used to reject only the exact name
    'service_key' while key creation rejected only the '_service_key'
    prefix, which meant each path let through what the other blocked.
    Both patterns are now rejected on both paths, which changes
    behaviour only for names nobody can have legitimately wanted.
    Returns an error response, or None if the name is acceptable.

    The patterns themselves live in util.credentials, because a mapping
    rule's key_name_prefix has to be held to the same standard and
    mapping_rule.py cannot import a module that returns Flask
    responses.
    """
    if credentials.is_reserved_key_name(key_name):
        return sf_api.error(403, 'illegal key name')
    return None


def _validate_key_expiry(expiry):
    """Validate the optional expiry body parameter.

    Absent means the key never expires, which is what every client
    sent before this parameter existed. Anything else must be a number
    of epoch seconds in the future: an expiry in the past would create
    a key which was unusable the instant it existed, which is far more
    likely to be a units mistake than an intent.

    Returns (expiry, error_response), exactly one of which is None.
    """
    if expiry is None:
        return None, None

    # bool is a subclass of int, and "expiry": true is not a time.
    if isinstance(expiry, bool) or not isinstance(expiry, (int, float)):
        return None, sf_api.error(400, 'expiry is not a number')
    if expiry <= time.time():
        return None, sf_api.error(400, 'expiry must be in the future')
    return float(expiry), None


class AuthEndpoint(api_base.Resource):
    # Unauthenticated by definition: this is where a caller trades a
    # namespace key for a token, so it cannot require a token.
    @api_base.public
    @swag_from(api_base.swagger_helper(
        'auth', 'Authenticate and create access token.',
        [
            ('namespace', 'body', 'string',
             'The namespace to authenticate against.', True),
            ('key', 'body', 'string',
             'The secret for the key you wish to use.', True)
        ],
        [(200, 'An access token.', auth_token_example),
         (400, 'Missing namepsace or key in request or key is not a string.', None),
         (404, 'Namespace not found.', None),
         (429, 'Too many authentication attempts from this source.', None),
         (503, 'The database is unavailable, so the attempt could not be '
               'counted.', None)]))
    @arg_is_namespace
    def post(self, namespace=None, key=None, namespace_from_db=None):
        if not key:
            return sf_api.error(400, 'missing key in request')
        if not isinstance(key, str):
            # Must be a string to encode()
            return sf_api.error(400, 'key is not a string')

        # Meter it. This route is public and was the only one of the
        # four public auth routes with no limit at all, while being the
        # most expensive of them per request: the loop below compares
        # the presented secret against every live key in the namespace
        # named, because it cannot know which of them the secret is
        # meant to match, and nothing caps how many live keys a
        # namespace has.
        #
        # Its own budget, on its own prefixed key, and far larger than
        # the federation one: this is the ordinary path every client
        # takes, so a budget sized for an occasional exchange would
        # refuse honest traffic. Counted after the argument checks and
        # before the comparison loop, which is where the exchange puts
        # its own counter and for the same reasons.
        #
        # Note what this does and does not bound. It bounds how often
        # one source may ask; it does not bound what one ask costs.
        # What keeps that cost affordable is the hash each key is
        # stored under, which is a separate concern -- see the loop
        # below and namespace_key.hash_secret().
        source = flask.request.remote_addr or 'unknown'
        try:
            federation.enforce_rate_limit(
                'auth:%s' % source, limit=config.AUTH_RATE_LIMIT_PER_MINUTE,
                what='key authentication')
        except exceptions.RateLimited as e:
            LOG.with_fields({
                'namespace': namespace, 'source': source
            }).info(f'Key authentication rate limited: {e}')
            return sf_api.error(429, 'too many authentication attempts',
                                suppress_traceback=True)

        # A secret carrying the reserved prefix but failing its
        # checksum cannot match any stored key, because operator
        # supplied secrets may not carry that prefix. Reject it before
        # spending a comparison per key on it. Note this is a cost
        # optimisation and a corruption check, not a security
        # boundary: a well formed but wrong secret still goes through
        # the full comparison below.
        #
        # This deliberately writes no event of its own. /auth is public,
        # so anyone who knows a namespace name can reach this line, and
        # an event here would let them drive writes into that
        # namespace's audit log at network speed for less work than the
        # comparison path costs. The failure is still recorded, by the
        # ordinary "incorrect namespace key" event at the bottom of this
        # handler, so the event count per attempt is unchanged from
        # before the checksum check existed. A checksum failure tells
        # the namespace owner nothing they could act on that the
        # ordinary event does not.
        malformed = (credentials.has_prefix(key)
                     and not credentials.looks_valid(key))
        if malformed:
            LOG.with_fields({'namespace': namespace}).info(
                'Malformed cluster generated key presented')

        # The accessor is an indexed listing of the namespace's keys
        # with the expiry filter pushed into SQL, so expired keys are
        # never compared here -- they simply are not returned.
        #
        # This loop is linear in the namespace's live key count, and
        # nothing caps that count: both minting routes a caller can
        # drive append a key per success rather than rotating one. What
        # keeps that affordable is the hash each key is stored under --
        # see namespace_key.hash_secret(), which puts the cluster
        # minted secrets that accumulate this way under a fast hash and
        # leaves bcrypt to the operator chosen ones, which do not.
        keys = {} if malformed else namespace_from_db.keys.get(
            'nonced_keys', {})
        for keyname in keys:
            # The accessor hands out the hash as a SecretStr; the
            # comparison needs the real value, so this is one of the two
            # places which unwraps. The nonce below stays wrapped -- it
            # is passed straight to create_token(), which unwraps it
            # into the JWT claim itself.
            try:
                if namespace_key.secret_matches(
                        key, keys[keyname]['key'].get_secret_value()):
                    # One extra point read, and only on the successful
                    # match rather than per candidate key. The legacy
                    # accessor shape above is pinned by the namespace key
                    # behaviour preservation tests, so scopes are
                    # fetched here rather than widening it.
                    matched = namespace_from_db.lookup_key(keyname)
                    return access_tokens.create_token(
                        namespace_from_db, keyname, keys[keyname]['nonce'],
                        scopes=matched.scopes if matched else None)
            except ValueError as e:
                # The key body held the stored hash and the nonce, so it
                # cannot go in the event. The error and the key name are
                # enough to find the malformed key and look at it
                # directly.
                namespace_from_db.add_event(
                    EVENT_TYPE_AUDIT, 'namespace key is invalid',
                    extra={
                        'error': str(e),
                        'key_name': keyname
                    })

        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'attempt to use incorrect namespace key')
        return sf_api.error(401, 'unauthorized')


namespace_get_example = """{
    "name": "system",
    "keys": [
        "deploy"
    ],
    "metadata": {}
}"""


namespace_list_example = """[
    ...,
    {
        "name": "system",
        "keys": [
            "deploy"
        ],
        "metadata": {}
    }
]"""


class AuthNamespacesEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Create a namespace.',
        [
            ('namespace', 'body', 'string', 'The namespace to create.', True,
             {'pattern': NAMESPACE_NAME_PATTERN}),
            ('key_name', 'body', 'string',
             'Name of an optional first key created at the same time.', False),
            ('key', 'body', 'string',
             'Secret for an optional first key created at the same time.', False)
        ],
        [(200, 'The namespace as created.', namespace_get_example),
         (400, 'No or invalid namespace specified, no key specified, or key is not a string.', None),
         (403, 'Illegal key name.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    def post(self, namespace=None, key_name=None, key=None):
        if not namespace:
            return sf_api.error(400, 'no namespace specified')

        # The declaration publishes NAMESPACE_NAME_PATTERN, but a
        # schema check is rolled back by API_VALIDATION_MODE=warn/off,
        # and what this refuses is dnsmasq configuration injection on
        # the network node (issue #4250) -- so the guard lives here and
        # holds in every mode. The isinstance arm is unreachable while
        # the mode is 'enforce', where a non-string is refused as a
        # type mismatch before the handler is entered.
        if not isinstance(namespace, str):
            return sf_api.error(400, 'namespace name must be a string')
        if not re.fullmatch(NAMESPACE_NAME_PATTERN, namespace):
            return sf_api.error(
                400, ('namespace name %s is invalid. Names are at most 63 '
                      'characters from the set: a-z, A-Z, 0-9, hyphen (-), '
                      'or underscore (_).' % namespace))

        if Namespace.from_db(namespace, suppress_failure_audit=True):
            return sf_api.error(403, 'namespace exists')

        if key_name:
            if not key:
                return sf_api.error(400, 'no key specified')
            err = _validate_key_name(key_name)
            if err:
                return err
            key, err = _validate_key_secret(key)
            if err:
                return err

        ns = Namespace.new(namespace)
        ns.add_event(EVENT_TYPE_AUDIT, 'creation request from REST API')

        # Log this special case of a token being used. As everywhere
        # else, the token itself is deliberately absent from the event:
        # the key name says which credential was used, without leaving
        # a replayable credential in the event log.
        invoking_namespace, keyname = parse_jwt_identity()
        parent_ns = Namespace.from_db(invoking_namespace)
        if parent_ns:
            parent_ns.add_event(
                EVENT_TYPE_AUDIT, 'token used to create namespace %s' % namespace,
                extra={
                    'keyname': keyname,
                    'method': flask.request.environ['REQUEST_METHOD'],
                    'path': flask.request.environ['PATH_INFO'],
                    'remote-address': flask.request.remote_addr,
                    'created-namespace': namespace
                })
        ns.add_event(
            EVENT_TYPE_AUDIT, 'token used to create namespace',
            extra={
                'keyname': keyname,
                'method': flask.request.environ['REQUEST_METHOD'],
                'path': flask.request.environ['PATH_INFO'],
                'remote-address': flask.request.remote_addr
            })

        # Allow shortcut of creating key at same time as the namespace
        if key_name:
            ns.add_key(key_name, key)

        return ns.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'List all namespaces visible to this namespace.', [],
        [(200, 'The namespace as created.', namespace_list_example)]))
    @api_base.log_token_use
    def get(self):
        retval = []
        for ns in Namespaces(filters=[], prefilter='active'):
            if namespace_is_trusted(ns.uuid, request_namespace()):
                retval.append(ns.external_view())
        return retval


class AuthNamespaceEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Delete a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to delete.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'The namespace still holds an instance which is not deleted, '
               'and the call answers "%s".' % NAMESPACE_DELETE_HAS_INSTANCES,
          None),
         (400, 'The namespace still holds a network which is not deleted, '
               'and the call answers "%s".' % NAMESPACE_DELETE_HAS_NETWORKS,
          None),
         (403, 'You cannot delete the system namespace.', None),
         (404, 'Namespace not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @arg_is_namespace
    @api_base.log_token_use
    def delete(self, namespace=None, namespace_from_db=None):
        if namespace == 'system':
            return sf_api.error(403, 'you cannot delete the system namespace')

        # The namespace must be empty. Only a deleted instance counts as
        # gone: it has released everything it held, and the deleted
        # object sweep hard deletes its row on its own schedule whether
        # its namespace still exists or not. Every other state, error
        # included, is a live row, and an instance is reachable only
        # through its namespace -- so a namespace deleted over the top
        # of one leaves a row with no owner and nothing which will ever
        # sweep it (issue 4847).
        #
        # Counting error as gone also made this refusal expire into
        # permission. An instance whose delete fails goes delete-wait ->
        # delete-wait-error -> error, and only the middle state blocked,
        # so a caller who retried the namespace delete a moment later
        # succeeded over the top of exactly the instance the first
        # refusal had protected.
        instances = []
        for i in instance.instances_in_namespace(namespace):
            if i.state.value == dbo.STATE_DELETED:
                continue
            LOG.with_fields({'instance': i.uuid,
                             'state': i.state.value}).info('Blocks namespace delete')
            instances.append(i.uuid)
        if len(instances) > 0:
            return sf_api.error(400, NAMESPACE_DELETE_HAS_INSTANCES)

        # Only a deleted network counts as gone, and this handler asks
        # that question itself rather than through Network.is_dead(),
        # which is true for delete_wait and error as well. is_dead()
        # means "do not act on this network" to its other callers and is
        # right for them, but it is the wrong question here: a network in
        # error still holds its vxlan, its dnsmasq, its NAT rules and its
        # IPAM reservations, and a network in delete_wait is one whose
        # delete has not finished yet. Neither state is in
        # FINAL_OBJECT_STATES, so the deleted object sweep will never
        # reap either, and a network's only owner is its namespace -- so
        # a namespace deleted over the top of one left a network with no
        # namespace, no owner and nothing which would ever remove it
        # (issue 4863).
        #
        # Counting error as gone also made this refusal expire into
        # permission, exactly as it did for instances: a delete which
        # fails walks delete_wait -> error, and the delete_wait refusal
        # was already gone, so a caller who retried a moment later
        # succeeded over the top of the network the first refusal had
        # protected.
        #
        # Unlike the instances above, this test is doing real work rather
        # than being defensive: Networks overrides the iterator's state
        # prefilter to "no filter at all" when none is given, so a
        # deleted network is yielded here and has to be skipped.
        networks = []
        for n in network.networks_in_namespace(namespace):
            if n.state.value != dbo.STATE_DELETED:
                LOG.with_fields({'network': n.uuid,
                                 'state': n.state.value}).info('Blocks namespace delete')
                networks.append(n.uuid)
        if len(networks) > 0:
            return sf_api.error(400, NAMESPACE_DELETE_HAS_NETWORKS)

        for a in artifact.artifacts_in_namespace(namespace):
            a.add_event(
                EVENT_TYPE_AUDIT, 'deletion request via namespace deletion from REST API')
            a.delete()

        # Revoke every trust naming this namespace before it goes. A
        # trust names a namespace by name and namespace names can be
        # reused once the cluster maintainer hard deletes the static
        # row, so a trust left behind is inherited by whoever creates
        # the name next. Namespace.hard_delete() sweeps again as a
        # backstop, but waiting for it would leave the trust standing
        # for the length of the hard delete delay, and there is no
        # reason for a deleted namespace to be trusted for a moment
        # longer than it exists. See namespace.revoke_inbound_trust().
        revoked = revoke_inbound_trust(namespace, 'namespace deleted')
        if revoked:
            namespace_from_db.add_event(
                EVENT_TYPE_AUDIT, 'revoked trusts naming this namespace',
                extra={'revoked-from': revoked})

        namespace_from_db.state = dbo.STATE_DELETED
        namespace_from_db.add_event(EVENT_TYPE_AUDIT, 'deletion request from REST API')

    @swag_from(api_base.swagger_helper(
        'auth', 'Get namespace information.',
        [
            ('namespace', 'path', 'string', 'The namespace to get.', True)
        ],
        [(200, 'Information about a single namespace.', namespace_get_example),
         (404, 'Namespace not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, namespace_from_db=None):
        return namespace_from_db.external_view()


def _validate_key_secret(key):
    """Check an operator-supplied key secret.

    Returns (key, error_response), exactly one of which is None.

    The sfk_ prefix is reserved for secrets the cluster generates. That
    reservation is load bearing rather than cosmetic: /auth rejects a
    presented secret which carries the prefix but fails its checksum,
    without comparing it against anything, and that is only sound if
    no legitimate operator secret can be shaped that way. It is also
    what lets namespace_key.hash_secret() read a secret's shape as
    proof the cluster minted it.
    """
    if not isinstance(key, str):
        # Must be a string to encode()
        return None, sf_api.error(400, 'key is not a string')
    if len(key) > 72:
        return None, sf_api.error(
            422, 'keys cannot be longer than 72 characters')
    if credentials.has_prefix(key):
        return None, sf_api.error(
            400, 'the %s prefix is reserved for cluster generated keys; '
                 'omit the key entirely to have one generated for you'
                 % credentials.PREFIX)
    return key, None


def _namespace_keys_putpost(ns=None, key_name=None, key=None, expiry=None,
                            allow_generation=False):
    """Create or rotate a namespace key. ``ns`` is a Namespace object.

    Returns the key name, or a dict carrying the generated secret when
    the caller asked the cluster to pick one.

    ``allow_generation`` is set only by the create path. Rotation must
    not treat a missing secret as "pick one for me": a PUT which
    forgot its body would silently replace a live credential with one
    the caller then has to notice in the response, which is a
    destructive outcome for a typo.
    """
    if not key_name:
        return sf_api.error(400, 'no key name specified')
    err = _validate_key_name(key_name)
    if err:
        return err

    # A caller who supplies no secret is asking the cluster to generate
    # one. The generated form is the only way to get a secret carrying
    # the sfk_ prefix, and it is returned exactly once -- only the
    # hash of it is stored, so it cannot be recovered afterwards.
    generated = False
    if not key:
        if not allow_generation:
            return sf_api.error(400, 'no key specified')
        key = credentials.generate()
        generated = True
    else:
        key, err = _validate_key_secret(key)
        if err:
            return err

    expiry, err = _validate_key_expiry(expiry)
    if err:
        return err

    # A key may not be created with more privilege than the caller
    # creating it. Key creation is gated by namespace ownership rather
    # than by caller_is_admin, and a namespace always owns itself, so
    # without this a token scoped auth.write (or auth.*, which the
    # family wildcard actively encourages) could mint an unscoped key
    # in its own namespace and re-authenticate carrying the wildcard.
    # In the system namespace that reaches cluster-admin, which would
    # route straight around the rule that admin endpoints require the
    # cluster-admin scope.
    #
    # None from caller_scopes() means the caller is unrestricted, which
    # is every operator holding a legacy key, so their keys keep being
    # created unscoped exactly as before.
    inherited = api_base.caller_scopes()

    ns.add_key(key_name, key, expiry=expiry, scopes=inherited)
    if generated:
        return {'key_name': key_name, 'key': key}
    return key_name


namespace_events_example = """[
    ...,
    {
        "duration": null,
        "extra": {
            "claim": "0b2b4f76-0a1b-4d0f-8b3f-6f1a2c4d5e6f",
            "clamped": false,
            "returned_cpus": 40,
            "returned_disk_gb": 2000,
            "returned_memory_mb": 81920
        },
        "fqdn": "sf-1",
        "message": "namespace claim deleted, capacity returned",
        "timestamp": 1755300000.0,
        "type": "audit"
    },
    ...
]"""


class AuthNamespaceEventsEndpoint(api_base.Resource):
    # Cluster administrators only, and deliberately not the namespace's
    # own owner. A namespace's event trail names the instances, nodes
    # and other namespaces its capacity accounting involved, so serving
    # it to the namespace itself would widen what a tenant can learn
    # about the cluster. Whether an owner may read their own
    # namespace's events is a real request to argue on its own merits,
    # and is recorded as future work by G2 of
    # docs/plans/PLAN-scheduler-reservations-phase-07-diagnostics.md.
    @swag_from(api_base.swagger_helper(
        'auth', 'Get namespace event information.',
        [
            ('namespace', 'path', 'string', 'The namespace.', True),
            ('event_type', 'body', 'string', 'The type of event to return.', False),
            ('limit', 'body', 'integer',
             'The number of events to return, defaults to 100 and is '
             'capped at 1000.', False, {'minimum': 1, 'maximum': 1000})
        ],
        [(200, 'Event information about a single namespace.',
          namespace_events_example),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, event_type=None, limit=100,
            namespace_from_db=None):
        # A namespace is keyed by its name rather than a uuid, and
        # Namespace.uuid returns that name, so this is the identifier
        # every writer of a namespace event already passes.
        return api_base.object_events_response(
            'namespace', namespace_from_db.uuid, limit, event_type)


namespace_key_detail_example = """{
    "expiry": 1792000000.0,
    "key_name": "deploy",
    "namespace": "banana",
    "provenance": {
        "claims": {"groups": ["platform"]},
        "issuer": "keycloak",
        "jti": "a4e0...",
        "rule": "0b2b4f76-0a1b-4d0f-8b3f-6f1a2c4d5e6f",
        "rule_name": "platform-team",
        "source": "login",
        "sub": "person@example.com"
    },
    "scopes": ["blob.read"],
    "uuid": "f0a1b2c3-d4e5-4f60-8a9b-0c1d2e3f4a5b"
}"""


def _key_detail(key, attrs, caller_is_system):
    """The caller sensitive view of one namespace key.

    Deliberately not NamespaceKey.external_view(), for two reasons.

    The first is that what a caller may see depends on who is asking.
    A key's provenance records the person a login minted it for: their
    subject identifier, the identifier of the token they presented and
    the claims it satisfied. The audience for a namespace's key listing
    is the namespace itself, the system namespace, and every namespace
    the target has granted full trust to -- so serving provenance to
    everyone who can read the listing would publish who logged in, and
    when, to each of them, and binding a claim such as an email address
    in a mapping rule would publish that too. A disclosure cannot be
    withdrawn once a client has read it, so provenance goes to the
    system namespace alone. That is also the rule the minting path
    already states where it chooses what to put in a key's name: who
    logged in is recorded in provenance, which an administrator reads,
    rather than in the name, which everyone who can list the
    namespace's keys can see.

    The second is that the secret material travels beside the metadata.
    The listing accessor returns each key joined to its attributes row,
    so the hash and the nonce are in ``attrs`` -- and neither may ever
    appear here, under any spelling.

    The name is spelled ``key_name``, which is how the key create
    response, the login mint response and the route parameter all spell
    it.

    Object state is deliberately absent. The listing accessor does not
    join the state table, so rendering a state would cost a point read
    per key on a listing a namespace owner may call as often as they
    like. Nothing but the expiry sweep moves a key's state anyway, and
    the expiry this view does carry is the thing an operator was
    reading the state to infer.
    """
    out = {
        'namespace': key.namespace,
        'key_name': key.name,
        'uuid': str(key.uuid),
        'expiry': attrs.expiry,
        'scopes': attrs.scopes
    }
    if caller_is_system:
        out['provenance'] = attrs.provenance
    return out


def _caller_is_system():
    """Is this request authenticated into the system namespace?

    Deliberately not api_base.caller_has_admin_rights(), which also
    requires the cluster-admin scope: this decides what a response
    says, not whether an administrative route may be called, and a
    correctly scoped operator credential would otherwise find the
    field silently missing.
    """
    return request_namespace() == 'system'


# Declared once and read twice: swagger_helper() publishes these and
# use_declared_args() builds the webargs schema which is how `detail`
# reaches the handler (issue 4098).
#
# Arguments which come from the mounted route -- the namespace here --
# are deliberately absent from the webargs schema, because webargs does
# not read them; use_declared_args() takes the query-located
# declarations for the same reason.
AUTH_NAMESPACE_KEYS_PARAMETERS = [
    ('namespace', 'path', 'string',
     'The namespace to fetch authentication keys for.', True),
    ('detail', 'query', 'boolean',
     'Optional. When set, the response is one object per key '
     'carrying that key\'s metadata instead of a list of key '
     'names, and keys which have already expired are included. '
     'Defaults to false, which is the historical response.', False)
]


class AuthNamespaceKeysEndpoint(api_base.Resource):
    # The schema is bound where both a query string and a JSON body are
    # read, since the shipped client serialises even a GET's parameters
    # into a body.
    @swag_from(api_base.swagger_helper(
        'auth', 'Get the authentication keys for a namespace.',
        AUTH_NAMESPACE_KEYS_PARAMETERS,
        [(200, 'A list of keynames for the namespace, or one metadata '
               'object per key when detail is set, in the shape the '
               'single key route documents. Both are ordered by key '
               'name. A detailed entry carries provenance only for a '
               'caller in the system namespace, so its absence does not '
               'mean the key has none, and a null scopes list means the '
               'key is unrestricted rather than unprivileged.',
          '["deploy", ...]'),
         (404, 'Namespace not found.', None)]))
    @api_base.use_declared_args(
        AUTH_NAMESPACE_KEYS_PARAMETERS, {'detail': False},
        location='json_or_query')
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, detail=False, namespace_from_db=None):
        # Both arms read the keys of one namespace as static rows
        # joined to their attributes rows, in a single indexed query.
        # The listing object would instead cost a point read per key
        # whenever a state filter was applied, on a route a namespace
        # owner may call freely.
        #
        # The accessor does not order its rows, so both arms sort by key
        # name. A listing rendered as a table should not reshuffle
        # between two identical requests.
        if not detail:
            return sorted(key.name for key, _ in
                          namespace_key.keys_with_attributes(
                              namespace_from_db.uuid))

        # An expired key is the thing an audit most needs to see, and
        # the bare listing hides it: a key which has lapsed simply
        # stops being mentioned. Each detailed entry carries its own
        # expiry, so an expired key here describes itself.
        #
        # include_expired=True also admits a key the expiry sweep has
        # already soft deleted, which stays readable until the reaper
        # hard deletes it -- NAMESPACE_KEY_REAP_GRACE plus
        # CLEANER_DELAY after it lapsed. An audit wants that window.
        caller_is_system = _caller_is_system()
        return sorted(
            (_key_detail(key, attrs, caller_is_system)
             for key, attrs in namespace_key.keys_with_attributes(
                 namespace_from_db.uuid, include_expired=True)),
            key=lambda entry: entry['key_name'])

    @swag_from(api_base.swagger_helper(
        'auth', 'Add an authentication key for the namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to add a key to.', True),
            ('key_name', 'body', 'string', 'The name of the key.', True),
            ('key', 'body', 'string',
             'Optional. The authentication key. If omitted the cluster '
             'generates one and returns it in the response, which is the '
             'only time it can be read.', False),
            ('expiry', 'body', 'number',
             'Optional. The time, in seconds since the unix epoch, at which '
             'this key stops working. Must be in the future. If omitted the '
             'key never expires.', False)
        ],
        [(200, 'The name of the created key, or an object carrying the '
               'generated secret when no key was supplied.',
          '{"key_name": "newkey", "key": "sfk_..."}'),
         (400, 'Expiry is not a number, or is not in the future.', None),
         (403, 'Illegal key name.', None),
         (404, 'Namespace not found.', None),
         (422, 'Keys cannot be longer than 72 characters.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.requires_namespace_exist_if_specified
    @api_base.log_token_use
    def post(self, namespace=None, key_name=None, key=None, expiry=None,
             namespace_from_db=None):
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'create auth key request from REST API',
            extra={'key': key_name})
        return _namespace_keys_putpost(
            namespace_from_db, key_name, key, expiry=expiry,
            allow_generation=True)


class AuthNamespaceKeyEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Get the metadata of one of a namespace\'s keys.',
        [
            ('namespace', 'path', 'string',
             'The namespace the key belongs to.', True),
            ('key_name', 'path', 'string', 'The name of the key.', True)
        ],
        [(200, 'The metadata of a single key. provenance is present only '
               'for a caller in the system namespace, so its absence does '
               'not mean the key has none. A null expiry means the key '
               'never expires, and a null scopes list means it is '
               'unrestricted rather than unprivileged.',
          namespace_key_detail_example),
         (404, 'Namespace or key not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, key_name=None, namespace_from_db=None):
        # One indexed read of the unique (namespace, name) pair, which
        # is the same accessor token validation uses. It is scoped to
        # this namespace, so a key of the same name elsewhere is a 404
        # like any other name this namespace does not have, and it
        # returns expired keys -- including ones the sweep has already
        # soft deleted -- so a key the detailed listing showed can
        # still be read on its own route.
        found = namespace_key.key_with_attributes(
            namespace_from_db.uuid, key_name)
        if not found:
            return sf_api.error(404, 'key name not found in namespace')

        key, attrs = found
        return _key_detail(key, attrs, _caller_is_system())

    @swag_from(api_base.swagger_helper(
        'auth', 'Update an authentication key for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to add a key to.', True),
            ('key_name', 'path', 'string', 'The name of the key.', True),
            ('key', 'body', 'string', 'The authentication key.', True),
            ('expiry', 'body', 'number',
             'Optional. The time, in seconds since the unix epoch, at which '
             'this key stops working. Must be in the future. If omitted the '
             'key never expires, and any expiry it previously had is '
             'cleared.', False)
        ],
        [(200, 'The name of the updated key.', 'newkey'),
         (400, 'Expiry is not a number, or is not in the future.', None),
         (403, 'Illegal key name.', None),
         (404, 'Namespace or key not found.', None),
         (422, 'Keys cannot be longer than 72 characters.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def put(self, namespace=None, key_name=None, key=None, expiry=None,
            namespace_from_db=None):
        # NOTE(mikal): this endpoint used to test membership against the
        # namespace's keys dict itself rather than its 'nonced_keys'
        # entry, and then passed the namespace name where a Namespace
        # object was expected. It also lacked the @arg_is_namespace
        # decorator which populates that object at all, so it has never
        # worked. It was fixed rather than preserved because there is no
        # client which could depend on the old behaviour.
        if key_name not in namespace_from_db.keys.get('nonced_keys', {}):
            return sf_api.error(404, 'key does not exist')
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'update auth key request from REST API',
            extra={'key': key_name})
        return _namespace_keys_putpost(
            namespace_from_db, key_name, key, expiry=expiry)

    @swag_from(api_base.swagger_helper(
        'auth', 'Delete an authentication key for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to remove a key from.', True),
            ('key_name', 'path', 'string', 'The name of the key.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'No key name specified.', None),
         (404, 'Namespace or key not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def delete(self, namespace=None, key_name=None, namespace_from_db=None):
        if not key_name:
            return sf_api.error(400, 'no key name specified')

        if key_name in namespace_from_db.keys.get('nonced_keys', {}):
            namespace_from_db.add_event(
                EVENT_TYPE_AUDIT, 'remove auth key request from REST API',
                extra={'key': key_name})
            namespace_from_db.remove_key(key_name)
        else:
            return sf_api.error(404, 'key name not found in namespace')


class AuthMetadatasEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Fetch metadata for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to fetch metadata for.', True)
        ],
        [(200, 'Namespace metadata, if any.', None),
         (404, 'Namespace not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, namespace_from_db=None):
        return namespace_from_db.metadata

    @swag_from(api_base.swagger_helper(
        'auth', 'Add metadata for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to add a key to.', True),
            ('key', 'body', 'string', 'The metadata key to set', True),
            ('value', 'body', 'any',
             'The value of the key. Stored verbatim as any JSON value and never '
             'interpreted by the API.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Namespace not found.', None)]))
    @requires_namespace_ownership
    @api_base.requires_namespace_exist_if_specified
    @arg_is_namespace
    @api_base.log_token_use
    def post(self, namespace=None, key=None, value=None, namespace_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        if not value:
            return sf_api.error(400, 'no value specified')
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'set metadata key request from REST API',
            extra={'key': key, 'value': value, 'method': 'post'})
        namespace_from_db.add_metadata_key(key, value)


class AuthMetadataEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Update a metadata key for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to add a key to.', True),
            ('key', 'path', 'string', 'The metadata key to set', True),
            ('value', 'body', 'any',
             'The value of the key. Stored verbatim as any JSON value and never '
             'interpreted by the API.', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Namespace not found.', None)]))
    @requires_namespace_ownership
    @api_base.requires_namespace_exist_if_specified
    @arg_is_namespace
    @api_base.log_token_use
    def put(self, namespace=None, key=None, value=None, namespace_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        if not value:
            return sf_api.error(400, 'no value specified')
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'set metadata key request from REST API',
            extra={'key': key, 'value': value, 'method': 'put'})
        namespace_from_db.add_metadata_key(key, value)

    @swag_from(api_base.swagger_helper(
        'auth', 'Delete a metadata key for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to remove a key from.', True),
            ('key', 'path', 'string', 'The metadata key to set', True)
        ],
        [(200, 'Nothing.', None),
         (400, 'One of key or value are missing.', None),
         (404, 'Namespace not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def delete(self, namespace=None, key=None, namespace_from_db=None):
        if not key:
            return sf_api.error(400, 'no key specified')
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'delete metadata key request from REST API',
            extra={'key': key})
        namespace_from_db.remove_metadata_key(key)


class AuthNamespaceTrustsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Trust an external namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace to trust.', True),
            ('external_namespace', 'body', 'namespace',
             'The namespace being granted trust.', True)
        ],
        [(200, 'The current state of the namespace.', namespace_get_example),
         (400, 'No external namespace specified.', None),
         (404, 'Namespace or external namespace not found.', None)]))
    @arg_is_namespace
    @api_base.log_token_use
    def post(self, namespace=None, external_namespace=None, namespace_from_db=None):
        if not external_namespace:
            return sf_api.error(400, 'no external namespace specified')

        if not namespace_is_trusted(namespace, request_namespace()):
            LOG.with_fields({'namespace': namespace}).info(
                'Namespace not found, trust test failed')
            return sf_api.error(404, 'namespace not found')

        # A trust names a namespace by name, and a name with no
        # namespace behind it is free for anyone to create -- so
        # granting one is granting a trust to whoever takes the name
        # next. That is the hazard revoke_inbound_trust() exists to
        # prevent on the delete side; refuse to create it here.
        if not _live_namespace(external_namespace):
            LOG.with_fields({
                'namespace': namespace,
                'external_namespace': external_namespace
            }).info('Refusing trust naming a namespace which does not exist')
            return sf_api.error(404, 'external namespace not found')

        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'add trust request from REST API')
        namespace_from_db.add_trust(external_namespace)
        return namespace_from_db.external_view()


class AuthNamespaceTrustEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Remove trust from an external namespace.',
        [
            ('namespace', 'path', 'string',
             'The namespace to alter.', True),
            ('external_namespace', 'path', 'namespace',
             'The namespace to no longer trust.', True)
        ],
        [(200, 'The current state of the namespace.', namespace_get_example),
         (400, 'No external namespace specified.', None),
         (404, 'Namespace not found.', None)]))
    @arg_is_namespace
    @api_base.log_token_use
    def delete(self, namespace=None, external_namespace=None, namespace_from_db=None):
        if not external_namespace:
            return sf_api.error(400, 'no external namespace specified')

        if not namespace_is_trusted(namespace, request_namespace()):
            LOG.with_fields({'namespace': namespace}).info(
                'Namespace not found, trust test failed')
            return sf_api.error(404, 'namespace not found')

        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'remove trust request from REST API')
        namespace_from_db.remove_trust(external_namespace)
        return namespace_from_db.external_view()


trusted_issuer_example = """{
    "audience": "https://shakenfist.example.com",
    "authorization_endpoint": null,
    "client_id": null,
    "device_authorization_endpoint": null,
    "discovered_at": null,
    "issuer_url": "https://token.actions.githubusercontent.com",
    "jwks_uri": "https://token.actions.githubusercontent.com/.well-known/jwks",
    "name": "github",
    "oidc_scopes": null,
    "state": "created",
    "token_endpoint": null,
    "uuid": "b2b3a04e-8f22-4a1e-8f8e-2f3b1f7a41ab",
    "version": 1
}"""


def _stored_limit(name):
    """The character limit the column behind this issuer field really has.

    One lookup so that the validator here, the discovery fetcher's
    _require_fits() and the documented limits all answer from the schema
    rather than from three hand-copied numbers.
    """
    return stored_max_length(TrustedIssuerAttributesData, name)


def _validate_issuer_arguments(issuer_url, jwks_uri, audience,
                               client_id=None, oidc_scopes=None,
                               discover=True):
    """Check the configuration of a trusted issuer.

    Returns an error response, or None.

    issuer_url and audience are required and there is no sensible
    default for either: an issuer missing its audience would accept
    workload tokens minted for someone else. That reasoning is about
    the exchange alone -- a human login verifies client_id against the
    aud claim and never reads audience -- so a login-only issuer must
    still supply an audience nothing will read. That is the price of
    one unconditionally required field rather than two whose
    requiredness depends on which flows the operator intends.
    issuer_url must be https, and so must jwks_uri whether it is
    supplied or discovered.

    jwks_uri is optional, because an issuer which publishes a discovery
    document says where its keys are in it, and making an operator find
    and paste the value anyway is the thing discovery exists to stop.
    What is not optional is that the issuer ends up with one from
    somewhere, so omitting it means the discovery fetch has to succeed
    -- and asking for no discovery while supplying no JWKS URI asks for
    an issuer which can never verify a token, which is refused here
    rather than created and left broken.

    client_id and oidc_scopes are optional and are only read by a human
    login flow. An issuer configured to verify a workload's tokens --
    GitHub Actions, say -- has no client registration at the provider
    and never will, so requiring one would break every issuer in
    existence to serve a flow that issuer will never run.

    Every length limit below is stored_max_length() of the field's
    column, not the max_length its model declares. The two agree for
    these three fields now that the column builder reads the
    declaration (issue 4901), so issuer_url, jwks_uri and audience
    declare 1024 and hold 1024; they did not when this check was
    written, when a str mapped to VARCHAR(255) whatever it declared and
    a value between the two was accepted here and then refused by
    MariaDB, or silently truncated where strict mode is off -- and a
    truncated issuer_url or jwks_uri is a token checked against the
    wrong issuer or a key set fetched from the wrong place.

    Still stored_max_length() rather than the declaration, for two
    reasons that survive the fix: a field declaring *less* than its
    column still legitimately differs, and the helper reads the column
    the model builds, so a validator written against it cannot drift
    from the schema the way a number copied into this file would.
    """
    for name, value in (('issuer_url', issuer_url),
                        ('audience', audience)):
        if not value:
            return sf_api.error(400, f'no {name} specified')
        if not isinstance(value, str):
            return sf_api.error(400, f'{name} is not a string')
        limit = _stored_limit(name)
        if len(value) > limit:
            return sf_api.error(
                422, f'{name} cannot be longer than {limit} characters')

    # issuer_url must be https, for a reason one step further away than
    # jwks_uri's below. It is compared against a token's iss claim rather
    # than fetched, so a plaintext value is not attackable by itself -- it
    # describes an issuer no real provider can satisfy. But it is the
    # identity of the thing whose keys we are about to trust, and anything
    # which does fetch it (OIDC discovery builds its request from this
    # field) then has to remember to check the scheme again. Refusing it
    # once, here, is why that is not a standing obligation (issue 4890).
    # It is checked before the jwks_uri branch, because an issuer whose
    # keys are to be discovered returns early from there.
    #
    # The scheme is matched in lower case only, although RFC 3986 makes
    # it case-insensitive. issuer_url is compared to iss exactly, and no
    # real provider puts HTTPS:// in a token, so accepting one would
    # register an issuer that can never match. The message says so.
    if not issuer_url.startswith('https://'):
        return sf_api.error(
            400, 'issuer_url must begin with https:// (in lower case)')

    for name, value in (('client_id', client_id),
                        ('oidc_scopes', oidc_scopes)):
        if value is None:
            continue
        if not isinstance(value, str):
            return sf_api.error(400, f'{name} is not a string')
        limit = _stored_limit(name)
        if len(value) > limit:
            return sf_api.error(
                422, f'{name} cannot be longer than {limit} characters')

    if jwks_uri is None:
        if not discover:
            return sf_api.error(
                400, 'jwks_uri is required when discovery is not requested, '
                     'because an issuer with no JWKS URI cannot verify a '
                     'signature at all')
        return None

    if not isinstance(jwks_uri, str):
        return sf_api.error(400, 'jwks_uri is not a string')
    # An empty string is a malformed value rather than an omission. A
    # caller who means "discover it" leaves the key out or sends null,
    # both of which arrive here as None above.
    if not jwks_uri:
        return sf_api.error(400, 'no jwks_uri specified')
    limit = _stored_limit('jwks_uri')
    if len(jwks_uri) > limit:
        return sf_api.error(
            422, f'jwks_uri cannot be longer than {limit} characters')

    # Signing keys must come from somewhere we control the choice of.
    # Refusing plaintext here is not paranoia: a JWKS fetched over HTTP
    # can be substituted by anyone on the path, which turns signature
    # verification into theatre.
    if not jwks_uri.startswith('https://'):
        return sf_api.error(
            400, 'jwks_uri must begin with https:// (in lower case)')
    return None


#: The one scope every OpenID Connect flow is required to request, and
#: so the only sensible value for a login capable issuer which has none.
DEFAULT_OIDC_SCOPES = 'openid'


def _oidc_scopes_default(client_id, oidc_scopes, stored_client_id=None,
                         stored_oidc_scopes=None):
    """Hold one invariant: a login capable issuer has a scope list.

    An issuer which ends a write with a client identifier set and no
    OIDC scopes is given `openid`. That scope is mandatory in every
    OpenID Connect flow, so a registration without it is one no client
    can use, and leaving the column null would make every client hard
    code the same value for itself.

    Expressed as an invariant over what the write leaves behind, rather
    than as a default on each of the two write paths, because the paths
    do not mean the same thing by an absent field. A create writes both
    columns, while an update leaves a field it was not sent alone -- so
    a per-path default would either write a scope list an operator did
    not ask for, or miss the issuer whose client identifier arrives in
    a later request than the one that set its scopes. Both paths pass
    what the row will say afterwards, which also makes the invariant
    idempotent: a second identical request finds it already true and
    writes nothing.

    The exception is an explicit empty string. That is the instruction
    to clear the column, and an operator who sends it is saying they
    will manage the scope list themselves, so the default is not
    re-applied over a clear in the same request -- otherwise the
    instruction could not be expressed at all.

    Returns the value the write must add, or None when the invariant
    needs nothing from this write.
    """
    if oidc_scopes == '':
        return None

    if client_id is None:
        client_id = stored_client_id
    if oidc_scopes is None:
        oidc_scopes = stored_oidc_scopes

    if client_id and not oidc_scopes:
        return DEFAULT_OIDC_SCOPES
    return None


def _issuer_url_lock():
    """Serialise the check-then-write on issuer_url.

    issuer_url lives in trusted_issuer_attributes and has no unique
    index to enforce it -- and could not easily have one, because a
    soft-deleted issuer keeps its row and its URL is deliberately
    available for reuse. So uniqueness here is a read followed by a
    write, and without a lock two administrators configuring the same
    provider at the same moment can both read "free" and both write.

    That is the same shape as the vsock CID allocator in instance.py,
    and it takes the same remedy: one cluster wide lock held across
    both halves. Cheap, because these are admin-only endpoints that
    run about as often as a cluster gains an identity provider.
    """
    return locks.ClusterLock(
        'trusted_issuer_urls', None, 'global',
        op='Claim trusted issuer URL', timeout=30)


def _issuer_url_taken(issuer_url, by_someone_other_than=None):
    """Refuse a second issuer record for one iss value.

    Token validation resolves an issuer by its URL, so two live records
    claiming the same URL make which provider's keys we trust depend on
    listing order. An operator repointing an issuer would believe they
    had, while some requests kept verifying against the old JWKS.

    Callers must hold _issuer_url_lock() across this check and the
    write it guards, or the check is advisory only.
    """
    existing = federation.issuer_claiming_url(issuer_url)
    if not existing or existing.name == by_someone_other_than:
        return None
    return sf_api.error(
        409, f'issuer {existing.name} is already configured for '
             f'{issuer_url}')


def _run_discovery(issuer_url, jwks_uri, mandatory):
    """Fetch an issuer's discovery document and say what it changes.

    Returns a four-tuple of the endpoint columns a successful run
    writes, the JWKS URI to store, the audit events the caller owes the
    issuer, and an error response. Only one of the last two is ever
    interesting: an error means nothing was decided, and otherwise the
    caller writes what it was handed and records the events once it has
    an object to record them against.

    `mandatory` is the whole design of this function, and the asymmetry
    is deliberate.

    An operator who supplied no JWKS URI is relying on the document for
    it, so a failed fetch leaves nothing to verify a token with and the
    request fails with the provider's own symptom in the response. An
    operator who supplied one is relying on discovery for the login
    endpoints only, and those matter to a flow that issuer may never
    run -- so a failure is logged and audited and the request succeeds.
    Every issuer configured before discovery existed supplies a JWKS
    URI, so the second half is what keeps a cluster which has never
    heard of human login working against a provider which publishes no
    document at all, or none we can reach.

    `mandatory` is therefore "a failure fails the request" rather than
    "the JWKS URI is missing", which is why it is an argument and not
    derived from jwks_uri here. The refresh endpoint passes it true
    whatever the issuer holds, because a fetch is the only thing that
    request asked for.

    Where both the operator and the document name a JWKS URI and they
    differ, the operator's value is written and the difference is
    audited rather than refused. The operator guide describes a
    deployment where the right value is deliberately not the published
    one -- a provider whose published JWKS path answers with a redirect
    to a CDN, which the fetch refuses to follow -- so refusing a
    disagreement would break a configuration the documentation tells
    operators to build.
    """
    audits: list[tuple[str, dict[str, Any]]] = []
    try:
        document = oidc_discovery.fetch(issuer_url)
    except exceptions.JWKSTrustAnchorUnusable as e:
        # Ours, not theirs: FEDERATION_JWKS_CA_BUNDLE points at a file
        # this process cannot load, so no provider was contacted and
        # naming one in the refusal would send an administrator to
        # debug a system which is not at fault.
        LOG.with_fields({'issuer_url': issuer_url}).error(
            f'OIDC discovery cannot build a TLS trust store: {e}')
        if mandatory:
            # suppress_traceback because the line above is the
            # deliberate log of this failure: an unloadable bundle is
            # an ordinary refusal here, and a traceback at INFO would
            # make it look like a bug to anything mining for them.
            return None, None, audits, sf_api.error(
                503, f'OIDC discovery is unavailable on this cluster: {e}',
                suppress_traceback=True)
        audits.append((
            'OIDC discovery skipped, this cluster cannot build a TLS '
            'trust store',
            {'issuer_url': issuer_url, 'error': str(e)}))
        return None, jwks_uri, audits, None
    except exceptions.OIDCDiscoveryFailed as e:
        LOG.with_fields({'issuer_url': issuer_url}).warning(
            f'OIDC discovery failed: {e}')
        if mandatory:
            # 502 rather than 400: the request was well formed and it
            # is the provider, or the path to it, which did not answer
            # as it should have. The traceback is suppressed for the
            # same reason as above -- a provider which does not publish
            # a document is a thing an operator has done, not a bug --
            # and the warning above is this failure's deliberate log.
            return None, None, audits, sf_api.error(
                502, f'OIDC discovery failed: {e}', suppress_traceback=True)
        audits.append((
            'OIDC discovery failed, keeping the configured jwks_uri',
            {'issuer_url': issuer_url, 'error': str(e)}))
        return None, jwks_uri, audits, None

    # The four columns a run owns, written as a set. An endpoint the
    # document does not name is stored as null, because a provider
    # which has withdrawn a flow should stop advertising it here.
    discovered = {
        'authorization_endpoint': document.get('authorization_endpoint'),
        'token_endpoint': document.get('token_endpoint'),
        'device_authorization_endpoint': document.get(
            'device_authorization_endpoint'),
        'discovered_at': time.time(),
    }

    # The document's issuer member is ignored on purpose. There is no
    # column for it, and the fetch refuses any document whose issuer is
    # not byte for byte the issuer_url passed in, so it is the
    # configured value by construction.
    if jwks_uri is None:
        return discovered, document['jwks_uri'], audits, None

    if document['jwks_uri'] != jwks_uri:
        audits.append((
            'kept the configured jwks_uri, which differs from the one this '
            'issuer publishes',
            {'issuer_url': issuer_url, 'configured_jwks_uri': jwks_uri,
             'published_jwks_uri': document['jwks_uri']}))
    return discovered, jwks_uri, audits, None


def _record_discovery_audits(issuer, audits):
    """Add the events _run_discovery() decided were owed.

    Audit rather than mutate: nothing here changed the issuer, and what
    is being recorded is that this cluster asked a provider a question
    and did or did not like the answer. "Which administrator configured
    this issuer while its provider was unreachable" is exactly the
    question asked after a login flow stops working.
    """
    for message, extra in audits:
        issuer.add_event(EVENT_TYPE_AUDIT, message, extra=extra)


class AuthIssuersEndpoint(api_base.Resource):
    scope_family = 'issuer'

    @swag_from(api_base.swagger_helper(
        'auth', 'List the trusted identity issuers.',
        [],
        [(200, 'The configured trusted issuers.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @api_base.log_token_use
    def get(self):
        # Soft-deleted issuers are gone as far as an operator is
        # concerned: they no longer resolve by name and no longer vouch
        # for anyone, so listing them would misrepresent who this
        # cluster trusts.
        return [i.external_view() for i in TrustedIssuers(
            [partial(baseobject.state_filter, TrustedIssuer.ACTIVE_STATES)])]

    @swag_from(api_base.swagger_helper(
        'auth', 'Configure a trusted identity issuer.',
        [
            ('name', 'body', 'string',
             'A unique name for this issuer.', True),
            ('issuer_url', 'body', 'string',
             'The exact value expected in a token\'s iss claim. Must be '
             'https.', True),
            ('jwks_uri', 'body', 'url',
             'Where the issuer publishes its signing keys. Must be https. '
             'Optional: discovery fills it in from the issuer\'s published '
             'configuration when it is not supplied.', False),
            ('audience', 'body', 'string',
             'The value a workload\'s token must carry in its aud claim. A '
             'human login checks client_id against that claim instead, so an '
             'issuer used only for login still needs an audience nothing '
             'reads.', True),
            ('client_id', 'body', 'string',
             'The OAuth client identifier registered at this issuer for '
             'human login. Only needed for human login.', False),
            ('oidc_scopes', 'body', 'string',
             'The OpenID Connect scopes to request at login, as a single '
             'space separated string. Only needed for human login.', False),
            ('discover', 'body', 'boolean',
             'Whether to fetch the issuer\'s OpenID Connect discovery '
             'document. Defaults to true.', False)
        ],
        [(200, 'The issuer as created.', trusted_issuer_example),
         (400, 'A required field is missing or malformed.', None),
         (409, 'An issuer of that name already exists, or another '
               'issuer is already configured for that issuer_url.', None),
         (422, 'A field is longer than its limit.', None),
         (502, 'Discovery was required and the issuer did not answer.', None),
         (503, 'Discovery is unavailable on this cluster.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @api_base.log_token_use
    def post(self, name=None, issuer_url=None, jwks_uri=None, audience=None,
             client_id=None, oidc_scopes=None, discover=None):
        if not name:
            return sf_api.error(400, 'no name specified')
        if not isinstance(name, str) or len(name) > 255:
            return sf_api.error(400, 'name is not a valid string')

        # An omitted discover is not the same as an explicit false --
        # the default is to discover, and a caller who says
        # {"discover": false} has asked for the opposite -- so the None
        # test comes first and declared_boolean() reads what is left.
        # The raw body reaches a handler unconverted, and the string
        # 'false' is true to Python while the published schema says it
        # is false.
        if discover is None:
            discover = True
        else:
            discover = validation.declared_boolean(discover)

        err = _validate_issuer_arguments(
            issuer_url, jwks_uri, audience, client_id=client_id,
            oidc_scopes=oidc_scopes, discover=discover)
        if err:
            return err

        # Before the lock, because discovery is an outbound fetch with
        # a timeout on it and the lock is a cluster wide one held
        # across a read and a write. Nothing here writes, so there is
        # nothing for the lock to protect yet.
        discovered = None
        audits = []
        if discover:
            discovered, jwks_uri, audits, err = _run_discovery(
                issuer_url, jwks_uri, mandatory=jwks_uri is None)
            if err:
                return err

        # The URL check and the create are one decision, so they are
        # taken together. See _issuer_url_lock.
        with _issuer_url_lock():
            err = _issuer_url_taken(issuer_url)
            if err:
                return err

            found = discovered or {}
            issuer = TrustedIssuer.new(
                name, issuer_url, jwks_uri, audience,
                # An empty string stores as NULL here as well, so that
                # a create and an update which were sent the same body
                # leave the same row behind, and so that a column which
                # is not set has one spelling.
                client_id=client_id or None,
                # A client identifier with no scopes gets the one every
                # flow must request: see _oidc_scopes_default().
                oidc_scopes=(_oidc_scopes_default(client_id, oidc_scopes)
                             or oidc_scopes or None),
                authorization_endpoint=found.get('authorization_endpoint'),
                token_endpoint=found.get('token_endpoint'),
                device_authorization_endpoint=found.get(
                    'device_authorization_endpoint'),
                discovered_at=found.get('discovered_at'))

        if not issuer:
            return sf_api.error(409, 'issuer already exists')

        _record_discovery_audits(issuer, audits)
        return issuer.external_view()


class AuthIssuerEndpoint(api_base.Resource):
    scope_family = 'issuer'

    @swag_from(api_base.swagger_helper(
        'auth', 'Fetch a trusted identity issuer.',
        [('issuer_name', 'path', 'string', 'The issuer name.', True)],
        [(200, 'The issuer.', trusted_issuer_example),
         (404, 'Issuer not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @api_base.log_token_use
    def get(self, issuer_name=None):
        issuer = TrustedIssuer.from_db_by_name(issuer_name)
        if not issuer:
            return sf_api.error(404, 'issuer not found')
        return issuer.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'Update a trusted identity issuer.',
        [
            ('issuer_name', 'path', 'string', 'The issuer name.', True),
            ('issuer_url', 'body', 'string',
             'The exact value expected in a token\'s iss claim. Must be '
             'https.', True),
            ('jwks_uri', 'body', 'url',
             'Where the issuer publishes its signing keys. Must be https. '
             'Optional: discovery fills it in from the issuer\'s published '
             'configuration when it is not supplied.', False),
            ('audience', 'body', 'string',
             'The value a workload\'s token must carry in its aud claim. A '
             'human login checks client_id against that claim instead, so an '
             'issuer used only for login still needs an audience nothing '
             'reads.', True),
            ('client_id', 'body', 'string',
             'The OAuth client identifier registered at this issuer for '
             'human login. Only needed for human login. Omitted or null '
             'leaves the stored value unchanged; send an empty string to '
             'clear it.', False),
            ('oidc_scopes', 'body', 'string',
             'The OpenID Connect scopes to request at login, as a single '
             'space separated string. Only needed for human login. Omitted '
             'or null leaves the stored value unchanged; send an empty '
             'string to clear it.', False),
            ('discover', 'body', 'boolean',
             'Whether to fetch the issuer\'s OpenID Connect discovery '
             'document. Defaults to true.', False)
        ],
        [(200, 'The updated issuer.', trusted_issuer_example),
         (400, 'A required field is missing or malformed.', None),
         (404, 'Issuer not found.', None),
         (409, 'Another issuer is already configured for that '
               'issuer_url.', None),
         (422, 'A field is longer than its limit.', None),
         (502, 'Discovery was required and the issuer did not answer.', None),
         (503, 'Discovery is unavailable on this cluster.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @api_base.log_token_use
    def put(self, issuer_name=None, issuer_url=None, jwks_uri=None,
            audience=None, client_id=None, oidc_scopes=None, discover=None):
        issuer = TrustedIssuer.from_db_by_name(issuer_name)
        if not issuer:
            return sf_api.error(404, 'issuer not found')

        # See the create path for why an omitted discover is read
        # before declared_boolean() rather than through it.
        if discover is None:
            discover = True
        else:
            discover = validation.declared_boolean(discover)

        err = _validate_issuer_arguments(
            issuer_url, jwks_uri, audience, client_id=client_id,
            oidc_scopes=oidc_scopes, discover=discover)
        if err:
            return err

        # Outside the lock, as on the create path: the fetch writes
        # nothing and holding a cluster wide lock across somebody
        # else's network timeout is a cost with no benefit.
        discovered = None
        audits = []
        if discover:
            discovered, jwks_uri, audits, err = _run_discovery(
                issuer_url, jwks_uri, mandatory=jwks_uri is None)
            if err:
                return err

        # Excluding this issuer, or repointing anything else about an
        # issuer while leaving its URL alone would conflict with itself.
        # Held under the same lock as the create path, for the same
        # reason: two concurrent repoints onto one URL would otherwise
        # both see it free.
        with _issuer_url_lock():
            err = _issuer_url_taken(
                issuer_url, by_someone_other_than=issuer_name)
            if err:
                return err

            # What the invariant decides depends on what this write
            # leaves behind, which on this path is partly what the row
            # already says -- an update which only adds a client
            # identifier must still end with a scope list. Read under
            # the lock, immediately before the write it feeds, so
            # nothing can land between the two. One read, see
            # TrustedIssuer.configuration().
            stored = issuer.configuration()
            scopes = _oidc_scopes_default(
                client_id, oidc_scopes,
                stored_client_id=stored.client_id if stored else None,
                stored_oidc_scopes=(
                    stored.oidc_scopes if stored else None)) or oidc_scopes

            issuer.update(issuer_url, jwks_uri, audience,
                          client_id=client_id, oidc_scopes=scopes,
                          discovered=discovered)

        # Belt and braces, and cheap. JWKSCache._client_and_lock()
        # already replaces a cached client whose uri no longer matches
        # the issuer's, so a repointed JWKS URI is picked up without
        # this -- but a cache which keeps serving the old provider's
        # keys after an operator has disowned it is the kind of failure
        # nobody would find quickly, and the write above is exactly the
        # moment we know the value may have moved.
        federation.JWKS_CACHE.forget(str(issuer.uuid))

        _record_discovery_audits(issuer, audits)
        return issuer.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'Delete a trusted identity issuer.',
        [('issuer_name', 'path', 'string', 'The issuer name.', True)],
        [(200, 'The issuer was deleted.', None),
         (404, 'Issuer not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @api_base.log_token_use
    def delete(self, issuer_name=None):
        issuer = TrustedIssuer.from_db_by_name(issuer_name)
        if not issuer:
            return sf_api.error(404, 'issuer not found')

        issuer.add_event(
            EVENT_TYPE_AUDIT, 'delete issuer request from REST API')
        issuer.delete()
        return issuer.external_view()


class AuthIssuerDiscoverEndpoint(api_base.Resource):
    # Named for the issuer family rather than the auth one, because the
    # leading word of the class name would otherwise derive 'auth' and
    # a token scoped for issuer administration would not reach it.
    scope_family = 'issuer'

    @swag_from(api_base.swagger_helper(
        'auth', 'Re-run OIDC discovery against a trusted issuer.',
        [('issuer_name', 'path', 'string', 'The issuer name.', True)],
        [(200, 'The issuer, with what discovery found.',
          trusted_issuer_example),
         (404, 'Issuer not found.', None),
         (409, 'The issuer was repointed while discovery was running.', None),
         (502, 'The issuer did not answer with a usable document.', None),
         (503, 'Discovery is unavailable on this cluster.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @api_base.log_token_use
    def post(self, issuer_name=None):
        """Ask the provider where its endpoints are now.

        Discovery otherwise runs only when an issuer is configured,
        which is deliberate -- putting an identity provider on a path
        that cluster operation depends on is a reliability regression
        sold as a security improvement -- and the cost of that choice is
        that an endpoint which moves at the provider stays stale until
        somebody asks. This is how an administrator asks.

        A failure here is a refusal rather than an audited warning,
        which is the opposite of what a create or an update does with
        the same failure. The difference is what was requested: a create
        wants an issuer and discovery is a convenience on the way, while
        this request *is* the discovery, so answering 200 to a fetch
        that did not happen would be a lie about the only thing the
        caller asked for.
        """
        issuer = TrustedIssuer.from_db_by_name(issuer_name)
        if not issuer:
            return sf_api.error(404, 'issuer not found')

        # One read rather than two properties, see
        # TrustedIssuer.configuration().
        attrs = issuer.configuration()
        if not attrs:
            return sf_api.error(404, 'issuer not found')

        # Kept, because every value the fetch returns was validated
        # against this exact string and means nothing without it.
        fetched_for = attrs.issuer_url

        discovered, jwks_uri, audits, err = _run_discovery(
            fetched_for, attrs.jwks_uri, mandatory=True)
        if err:
            return err

        # The fetch happens outside the lock, as it does on the create
        # and update paths, because holding a cluster wide lock across
        # somebody else's network timeout is the worse trade. The write
        # goes inside it, because record_discovery() names jwks_uri in
        # its field mask and the value it would write was resolved from
        # a read taken before the fetch. Interleave this with a PUT
        # repointing the issuer and that pre-fetch value lands on top of
        # the one the PUT just committed -- a new issuer_url paired with
        # the previous provider's key set, which is the exact breakage
        # _issuer_url_lock() exists to prevent, reached by two
        # administrators rather than one.
        with _issuer_url_lock():
            attrs = issuer.configuration()
            if not attrs:
                # Deleted while the provider was being asked.
                return sf_api.error(404, 'issuer not found')

            # A stored jwks_uri is never replaced by a discovered one,
            # even though a refresh is as good a moment as any to notice
            # that the two differ. The reason is that we cannot tell a
            # value an operator typed from one a previous discovery run
            # wrote, and overwriting the first kind is documented as
            # breaking a real deployment: a provider whose published
            # JWKS path answers with a redirect to a CDN needs the CDN
            # path configured by hand. An operator who wants the
            # published value can update the issuer without one and have
            # discovery fill it in.
            #
            # Which is why the value read under this lock decides, not
            # the one _run_discovery() was given. Where the issuer still
            # has none, what came back is the published value and fills
            # it in; where it has one, that one is rewritten unchanged
            # and nothing a concurrent writer committed is lost.
            #
            # The endpoints need more than that. They were read out of a
            # document which was accepted only because it advertised
            # fetched_for as its own issuer, so they describe that
            # provider and no other. If a PUT repointed this issuer
            # while the provider was being asked, writing them would put
            # the previous provider's authorisation endpoint against the
            # new issuer_url -- and GET /auth/login publishes that to
            # anyone, so a person following it would be sent to the old
            # provider to log in. There is nothing to merge in that
            # case: the document is simply about a different issuer now.
            if attrs.issuer_url != fetched_for:
                return sf_api.error(
                    409, 'this issuer was repointed from %s to %s while '
                         'its provider was being asked, so what came back '
                         'describes an issuer this one no longer is. Run '
                         'discovery again.'
                         % (fetched_for, attrs.issuer_url))

            to_write = jwks_uri if attrs.jwks_uri is None else attrs.jwks_uri
            issuer.record_discovery(attrs, to_write, discovered)

        # The write above may have filled in a jwks_uri this issuer did
        # not have. See the update path for why forgetting the cached
        # client is belt and braces rather than the mechanism.
        federation.JWKS_CACHE.forget(str(issuer.uuid))

        issuer.add_event(
            EVENT_TYPE_AUDIT, 'discovery request from REST API',
            extra={'issuer_url': attrs.issuer_url})
        _record_discovery_audits(issuer, audits)
        return issuer.external_view()


mapping_rule_example = """{
    "namespace": "ci",
    "name": "ryll-develop",
    "issuer": "github",
    "bound_claims": {
        "repository": "shakenfist/ryll",
        "ref": ["refs/heads/develop", "refs/heads/main"]
    },
    "scopes": ["blob.read", "artifact.*"],
    "key_ttl": 3600,
    "key_name_prefix": "ryll-ci"
}
"""


def _rule_arguments(issuer, bound_claims, scopes, key_ttl, key_name_prefix):
    """Normalise the rule body, or return an error response.

    Returns (kwargs, error_response), exactly one of which is None.
    Only presence is checked here; the meaning of each value is the
    MappingRule's business, so that a rule created through the API and
    a rule created any other way cannot diverge on what is safe.
    """
    missing = [
        field for field, value in [
            ('issuer', issuer), ('bound_claims', bound_claims),
            ('scopes', scopes), ('key_ttl', key_ttl),
            ('key_name_prefix', key_name_prefix)]
        if value is None
    ]
    if missing:
        return None, sf_api.error(
            400, 'missing required field(s): %s' % ', '.join(missing))

    # A rule may not grant scopes its author does not itself hold.
    #
    # This is the cap `_namespace_keys_putpost` applies when minting a
    # key directly, and it belongs here for the same reason with one
    # extra hop in between. A rule is a standing instruction to mint a
    # key, so without this a token scoped `rule.write` could write a
    # rule granting `*`, satisfy that rule's own bound claims with an
    # identity token from a trusted issuer, and exchange it for a
    # wildcard key. In the system namespace the wildcard reaches
    # cluster-admin, routing straight around the rule that admin
    # endpoints require the cluster-admin scope. The exchange
    # endpoint cannot catch it either, because by that point the rule
    # is indistinguishable from a legitimately authored one.
    #
    # None from caller_scopes() means unrestricted, which is every
    # operator holding a legacy key, so their rules are unaffected.
    held = api_base.caller_scopes()
    if held is not None and isinstance(scopes, list):
        ungranted = sorted({
            s for s in scopes
            if isinstance(s, str) and not api_scopes.satisfies(held, s)
        })
        if ungranted:
            return None, sf_api.error(
                403, 'a rule cannot grant scopes you do not hold: %s'
                     % ', '.join(ungranted))

    return {
        'issuer': issuer,
        'bound_claims': bound_claims,
        'scopes': scopes,
        'key_ttl': key_ttl,
        'key_name_prefix': key_name_prefix
    }, None


class AuthNamespaceRulesEndpoint(api_base.Resource):
    scope_family = 'rule'

    @swag_from(api_base.swagger_helper(
        'auth', 'List the identity mapping rules for a namespace.',
        [('namespace', 'path', 'string', 'The namespace.', True)],
        [(200, 'The namespace\'s mapping rules.', None),
         (404, 'Namespace not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, namespace_from_db=None):
        # Soft-deleted rules are gone as far as an operator is
        # concerned: they no longer resolve by name and no longer mint
        # anything, so listing them would misrepresent who this
        # namespace federates with.
        return [
            r.external_view() for r in MappingRules(
                [partial(baseobject.state_filter, MappingRule.ACTIVE_STATES)],
                namespace=namespace)
        ]

    @swag_from(api_base.swagger_helper(
        'auth', 'Create an identity mapping rule for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace.', True),
            ('name', 'body', 'string',
             'A name for this rule, unique within the namespace.', True),
            ('issuer', 'body', 'string',
             'The name of the trusted issuer whose tokens this rule '
             'accepts.', True),
            # Deliberately a bare 'dict', with no element schema (D47).
            # The claim names are the issuer's, and the matchers are
            # already completely guarded by hand below, better than a
            # schema could manage: federation.claim_matches() returns
            # False *silently* for a matcher which is not a string or a
            # list of strings, so a rule stored with any other shape
            # would look like a grant and would never match an
            # identity. This endpoint refusing it at write time is the
            # only place that failure is ever visible, and the messages
            # it writes name the claim and the type it was given.
            ('bound_claims', 'body', 'dict',
             'Claim name to matcher. A matcher is an exact string, or a '
             'list of acceptable strings. Matching is exact: no globbing, '
             'no regular expressions, no prefix matching. A claim whose '
             'value in the token is a list matches when one of its '
             'elements is exactly the matcher, which is how a group claim '
             'binds. At least one claim must be bound.', True),
            ('scopes', 'body', 'arrayofstring',
             'The scopes granted to keys minted through this rule. Must be '
             'non-empty.', True),
            # Not unsignedinteger: validate_key_ttl() refuses zero and
            # negatives outright, so a published minimum of 0 would
            # document a value the server answers 400 to. Its upper
            # bound was enforced and invisible, which is the same
            # defect as the events limit cap this phase exists to
            # publish.
            ('key_ttl', 'body', 'integer',
             'Seconds of life for keys minted through this rule. Must be '
             f'positive, and no greater than {MAX_KEY_TTL_SECONDS}.', True,
             {'minimum': 1, 'maximum': MAX_KEY_TTL_SECONDS}),
            ('key_name_prefix', 'body', 'string',
             'Prefix for minted key names. The cluster appends a random '
             'discriminator, so minted names never collide.', True)
        ],
        [(200, 'The rule as created.', mapping_rule_example),
         (400, 'A required field is missing or malformed.', None),
         (404, 'Namespace not found.', None),
         (409, 'A rule of that name already exists in this namespace.',
          None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def post(self, namespace=None, name=None, issuer=None, bound_claims=None,
             scopes=None, key_ttl=None, key_name_prefix=None,
             namespace_from_db=None):
        if not name:
            return sf_api.error(400, 'no name specified')
        if not isinstance(name, str) or len(name) > 255:
            return sf_api.error(400, 'name is not a valid string')

        kwargs, err = _rule_arguments(
            issuer, bound_claims, scopes, key_ttl, key_name_prefix)
        if err:
            return err

        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'create mapping rule request from REST API',
            extra={'rule': name})

        try:
            rule = MappingRule.new(namespace, name, **kwargs)
        except RuleValidationError as e:
            return sf_api.error(400, str(e), suppress_traceback=True)

        if not rule:
            return sf_api.error(409, 'rule already exists')
        return rule.external_view()


class AuthNamespaceRuleEndpoint(api_base.Resource):
    scope_family = 'rule'

    @swag_from(api_base.swagger_helper(
        'auth', 'Fetch an identity mapping rule.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('rule_name', 'path', 'string', 'The rule name.', True)],
        [(200, 'The rule.', mapping_rule_example),
         (404, 'Namespace or rule not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, rule_name=None, namespace_from_db=None):
        rule = MappingRule.from_db_by_name(namespace, rule_name)
        if not rule:
            return sf_api.error(404, 'rule not found')
        return rule.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'Update an identity mapping rule.',
        [
            ('namespace', 'path', 'string', 'The namespace.', True),
            ('rule_name', 'path', 'string', 'The rule name.', True),
            ('issuer', 'body', 'string',
             'The name of the trusted issuer whose tokens this rule '
             'accepts.', True),
            # Unstructured for the same reason as the create endpoint
            # above: the hand written matcher guards are both wider and
            # more precise than a properties block, and they are the
            # only thing standing between a malformed matcher and a
            # rule which silently matches nobody (D47).
            ('bound_claims', 'body', 'dict',
             'Claim name to matcher, as for creation.', True),
            ('scopes', 'body', 'arrayofstring',
             'The scopes granted to keys minted through this rule.', True),
            # Bounded for the same reason as the create endpoint's
            # declaration above; both reach validate_key_ttl().
            ('key_ttl', 'body', 'integer',
             'Seconds of life for keys minted through this rule. Must be '
             f'positive, and no greater than {MAX_KEY_TTL_SECONDS}.', True,
             {'minimum': 1, 'maximum': MAX_KEY_TTL_SECONDS}),
            ('key_name_prefix', 'body', 'string',
             'Prefix for minted key names.', True)
        ],
        [(200, 'The updated rule.', mapping_rule_example),
         (400, 'A required field is missing or malformed.', None),
         (404, 'Namespace or rule not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def put(self, namespace=None, rule_name=None, issuer=None,
            bound_claims=None, scopes=None, key_ttl=None,
            key_name_prefix=None, namespace_from_db=None):
        rule = MappingRule.from_db_by_name(namespace, rule_name)
        if not rule:
            return sf_api.error(404, 'rule not found')

        kwargs, err = _rule_arguments(
            issuer, bound_claims, scopes, key_ttl, key_name_prefix)
        if err:
            return err

        # Updating a rule does not touch keys already minted from it.
        # A minted key stands alone and its provenance records the
        # claims it actually satisfied, so narrowing a rule does not
        # retroactively narrow a live key -- delete the key for that.
        try:
            rule.update(**kwargs)
        except RuleValidationError as e:
            return sf_api.error(400, str(e), suppress_traceback=True)

        return rule.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'Delete an identity mapping rule.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('rule_name', 'path', 'string', 'The rule name.', True)],
        [(200, 'The rule was deleted.', None),
         (404, 'Namespace or rule not found.', None)]))
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def delete(self, namespace=None, rule_name=None, namespace_from_db=None):
        rule = MappingRule.from_db_by_name(namespace, rule_name)
        if not rule:
            return sf_api.error(404, 'rule not found')

        rule.add_event(
            EVENT_TYPE_AUDIT, 'delete mapping rule request from REST API')
        rule.delete()
        return rule.external_view()


# Namespace capacity claims.
#
# A claim is a namespace's promise of aggregate cluster capacity, so
# every verb here is a cluster administration operation even though the
# resource hangs off a namespace: capacity promised to one namespace is
# capacity refused to every other one. That is why these carry
# caller_is_admin, where the sibling key and rule endpoints are gated on
# namespace ownership alone -- a namespace administering its own
# credentials or its own federation affects nobody else. Delegated
# (non-admin) claim creation is named as future work in
# docs/plans/PLAN-scheduler-reservations-phase-00-decisions.md.
#
# The scope family is the derived 'auth', deliberately not an override.
# A new family is an addition to the vocabulary operators write in
# mapping rules, and cluster-admin is the gate that actually matters
# here: a token needs both that and the derived scope.

claim_example = """{
    "uuid": "0b2b4f76-0a1b-4d0f-8b3f-6f1a2c4d5e6f",
    "namespace": "ci",
    "state": "created",
    "version": 1,
    "metadata": {},
    "coverage_state": "active",
    "limit_cpus": 40,
    "limit_memory_mb": 81920,
    "limit_disk_gb": 2000,
    "used_cpus": 12,
    "used_memory_mb": 24576,
    "used_disk_gb": 600,
    "peak_used_cpus": 28,
    "peak_used_memory_mb": 57344,
    "peak_used_disk_gb": 1400,
    "expires_at": 1755300000.0,
    "updated_at": 1755213600.0
}
"""


# How a claim refusal becomes an HTTP status.
#
# A refusal is not a failure: the guarded transaction ran and decided
# no, so the response has to say which kind of no it was.
#
# * 'capacity' is 507, which is what this API already answers for every
#   other capacity exhaustion -- instance scheduling, network address
#   exhaustion, floating address exhaustion. The cluster is full and no
#   change to the request will help until something is released.
# * 'no_cluster_capacity' and 'conflict' are 503, the code api_base
#   already answers when the database tier is unreachable, because both
#   are transient and the correct client behaviour is to retry. The
#   first means the reconciler has not built the cluster capacity
#   singleton yet; the second means the claim row kept moving under a
#   concurrent writer until the optimistic retry budget ran out.
#   Deliberately not 409: nothing about the request is wrong, and a
#   caller that read it as a durable conflict would abandon a claim it
#   could have had a second later.
# * 'exists', 'below_usage' and 'not_active' are 409, which is what
#   this API already answers when a request conflicts with the durable
#   state of a resource (a duplicate mapping rule name). The caller has
#   to change something -- delete the claim it already has, ask for a
#   smaller shrink, replace the expired claim -- before it can succeed.
# * 'not_found' is 404, and is only reachable as a race: the claim
#   resolved through arg_is_claim_ref and was deleted before the
#   mutation reached it.
# * 'claim_capacity' and 'node_capacity' are the two refusals a shape
#   hold booking adds, and both are 507 for the reason 'capacity' is:
#   the booking is a promise of room, the guard found the room is not
#   there, and nothing about the request can be corrected to make it
#   appear. They are told apart rather than merged because the room is
#   missing in two different places and an operator acts on each
#   differently -- the claim's own limits are too small for what it has
#   already booked plus this, or the claim has the room but no node has
#   the space left to book it on. The per-dimension detail says which
#   dimension bound in either case.
CLAIM_REFUSAL_STATUS = {
    'capacity': 507,
    'claim_capacity': 507,
    'node_capacity': 507,
    'no_cluster_capacity': 503,
    'conflict': 503,
    'exists': 409,
    'below_usage': 409,
    'not_active': 409,
    'not_found': 404
}


# Which refusal stage a claim refusal publishes, and so -- because the
# stage is the sole discriminator everywhere in this API -- whether it
# is transient and whether it carries a Retry-After.
#
# Membership is what makes a reason a capacity refusal. A reason in this
# mapping publishes its per-dimension detail as a machine-readable
# array as well as in its sentence; one absent from it publishes
# neither, and nothing else about the response changes. No status code
# moves either way: the status is the one part of this contract an
# existing caller already switches on, and the field that fixes a
# caller's actual problem is the transience the stage decides.
#
# * 'capacity' is the aggregate cluster guard on claim creation and
#   growth: the cluster does not have the room to promise this claim
#   right now, and a sibling namespace's delete returns it. That is
#   what CAPACITY_GUARD_STAGE already means on the instance create
#   path, and it is already classified transient there.
# * 'claim_capacity' is the claim's own ceiling refusing a booking,
#   which is the booking-path counterpart of the 403 the create path
#   answers for a namespace that has used what it claimed. It keeps its
#   507 rather than becoming a 403 to match: the reasoning for the 403
#   holds here too, but the asymmetry is cheaper than moving a status
#   an ansible module already reads, and a non-transient 507 is not a
#   novelty -- a refusal against room another claim has booked is
#   published as exactly that.
# * 'no_cluster_capacity' and 'conflict' are deliberately absent. They
#   are not capacity refusals: the first says the accounting is not up
#   yet and the second says a concurrent update gave up, and a stage
#   would put them in a vocabulary that describes where a capacity walk
#   refused when neither refused anywhere. The 409s and the 404 are
#   absent for the same kind of reason -- no walk, no stage.
#
# 'node_capacity' is the one entry whose stage is not a constant, which
# is what its None records. "No node had room to book a shape" is
# published as a refusal against room other claims have booked when
# held room alone refused the node the shape was charged to, and as the
# ordinary cluster guard otherwise, so the answer comes from the refused
# booking's per-dimension detail and not from the reason.
# _claim_refusal_stage() below makes that call -- which is why it is
# handed the whole refusal and not its reason -- and the None is read by
# nothing: membership in this mapping is what makes a reason a capacity
# refusal, and a member's stage is whatever that function answers.
CLAIM_REFUSAL_STAGE = {
    'capacity': api_base.CAPACITY_GUARD_STAGE,
    'claim_capacity': api_base.CAPACITY_CLAIM_STAGE,
    'node_capacity': None
}

# The reasons whose refusal says "please retry" and so carries a
# Retry-After, without being a capacity refusal and so without a stage.
CLAIM_REFUSAL_RETRYABLE = frozenset(['no_cluster_capacity', 'conflict'])

CLAIM_REFUSAL_MESSAGE = {
    'capacity': 'the cluster does not have the capacity to promise this claim',
    'claim_capacity': (
        'this claim does not have the room to book these shapes'),
    'node_capacity': (
        'no node has the room left to book one of these shapes'),
    'no_cluster_capacity': (
        'the cluster capacity accounting is not available yet, please retry'),
    'conflict': (
        'this claim was being changed concurrently and the update gave up, '
        'please retry'),
    'exists': 'this namespace already holds an active claim',
    'below_usage': (
        'a claim cannot be shrunk below what it is already using'),
    'not_active': (
        'this claim is no longer active and cannot be changed, delete it and '
        'create a new one'),
    'not_found': 'namespace claim not found'
}


def _claim_number(value):
    """Render one dimension number.

    The per-dimension detail is float on the wire, because it shares a
    shape with the scheduler's node denials where a decayed demand
    figure really is fractional. Claim limits are whole cpus, megabytes
    and gigabytes, so print them as such rather than as "40.0".
    """
    if float(value).is_integer():
        return '%d' % int(value)
    return '%s' % value


def _claim_dimension_detail(dimensions):
    """The dimensions a guard refused on, rendered for an operator.

    The point of a capacity guard that reports per-dimension detail is
    that the caller finds out which dimension did not fit, so it
    reaches the response body rather than only the logs.

    ``dimensions`` is the published array, not the reply the refusal
    arrived with: which dimensions are reportable is decided once, for
    every capacity refusal in this API, by
    api_base.published_capacity_dimensions(). So this sentence cannot
    name a dimension the body omits, nor omit one the body names.

    The triple is what an operator asking the cluster for a promise
    acts on: the ceiling, what is already spoken for, and what this
    request wanted on top. The claim's own ceiling refusing an instance
    reports a shortfall instead, because a tenant over its declared
    limit acts on the number it is over by. Two readers, two sentences,
    one array underneath both.
    """
    return ', '.join(
        '%s (limit %s, used %s, requested %s)'
        % (d['dimension'], _claim_number(d['limit']),
           _claim_number(d['used']), _claim_number(d['requested']))
        for d in dimensions)


def _claim_refusal_stage(refusal):
    """Where a claim refusal's capacity walk refused, or None.

    Not a mapping lookup, and it takes the whole refusal rather than its
    reason, because one reason's stage is not a property of the reason.
    'node_capacity' means no node had room to book a shape, and the
    booking's node guard counts room other claims have already booked
    alongside room instances occupy, so such a refusal is published
    against held room where held room alone refused -- non-transient,
    because nothing is using that room for a delete to free and a
    booking stands until its holder spends or releases it -- and as the
    ordinary cluster guard otherwise, which a sibling's teardown can
    clear.

    That verdict is ``api_base.held_only_walk()``'s, which is the same
    function the instance create path's walk is classified by, and the
    normalisation into its ``(stage, dimensions)`` pairs is this path's
    edge. A booking is refused by the first node whose guarded UPDATE
    matched no row, and the reply describes that one node, so the walk
    this path presents is one pair long -- and the reason itself is what
    says the stage was the node guard's, since the database tier reports
    anything but a claim-stage denial as 'node_capacity'.

    The figures handed over are the reply's own, not the published
    array: the question is asked of ``held`` and ``exceeded``, which a
    published entry deliberately omits.

    None is the honest answer for every reason outside
    CLAIM_REFUSAL_STAGE, and the mapping's comment says which kind of
    absence each one is.
    """
    if refusal.reason == 'node_capacity':
        if api_base.held_only_walk(
                [(api_base.NODE_DENIAL_STAGE, refusal.dimensions)]):
            return api_base.CAPACITY_HELD_STAGE
        return api_base.CAPACITY_GUARD_STAGE

    return CLAIM_REFUSAL_STAGE.get(refusal.reason)


def _claim_refusal(refusal):
    """Turn a ClaimRefused into the response a caller can act on.

    A capacity refusal publishes the same machine-readable contract an
    instance create's 507 has carried since the transient
    classification arrived: the ``stage`` the walk refused at, the
    ``transient`` that stage decides, the per-dimension figures as an
    array rather than only as prose, and -- for a transient refusal
    only -- a ``Retry-After``.

    The body is assembled by mutating the response ``sf_api.error()``
    returns, for the reason api_base.capacity_error() sets out at
    length: that function is third party and pinned, so fields cannot
    be passed into it, and adding them there would give its 300-odd
    other call sites keys that only ever mean something for a capacity
    refusal. What is published is a superset of the same shape --
    ``error`` and ``status``, plus the contract.

    ``transient`` is read through
    constants.capacity_refusal_is_transient() rather than written at
    this call site, so the stage stays the sole discriminator and this
    module does not become a second place where transience is decided.
    A refusal with no stage is left exactly as it was, bar the header the
    two retryable 503s gain: they and the 409s are not capacity refusals,
    and a body saying ``transient: false`` would answer a question they
    were never asked.
    """
    status = CLAIM_REFUSAL_STATUS.get(refusal.reason)
    if status is None:
        # The database layer grew a refusal reason this module has not
        # been taught. That is a server side gap, so it must not be
        # reported as the caller's fault.
        LOG.with_fields({'reason': refusal.reason}).error(
            'Unrecognised namespace claim refusal reason')
        return sf_api.error(
            500, 'namespace claim refused for an unrecognised reason: %s'
                 % refusal.reason, suppress_traceback=True)

    dimensions = api_base.published_capacity_dimensions(refusal.dimensions)
    message = CLAIM_REFUSAL_MESSAGE[refusal.reason]
    detail = _claim_dimension_detail(dimensions)
    if detail:
        message = '%s: %s' % (message, detail)

    if refusal.reason not in CLAIM_REFUSAL_STAGE:
        # The two 503s say "please retry" in their own prose, so they
        # carry the header the prose promises. They carry no stage: they
        # did not refuse anywhere in a capacity walk.
        if refusal.reason in CLAIM_REFUSAL_RETRYABLE:
            return api_base.retryable_error(status, message)
        return sf_api.error(status, message, suppress_traceback=True)

    # Every reason in the mapping has a stage: the two whose stage is a
    # constant, and the one classified from the refused booking's own
    # figures. There is no third case to answer here -- a capacity
    # refusal with no stage would be a capacity refusal nothing could
    # say the transience of.
    stage = _claim_refusal_stage(refusal)
    transient = constants.capacity_refusal_is_transient(stage)
    if transient:
        resp = api_base.retryable_error(status, message)
    else:
        resp = sf_api.error(status, message, suppress_traceback=True)

    resp.set_data(json.dumps({
        'error': message, 'status': status, 'stage': stage,
        'transient': transient, 'dimensions': dimensions}))
    return resp


def _claim_limit(name, value):
    """One claim limit from the request body, or an error response.

    Returns (value, error), exactly one of which is None. bool is
    rejected explicitly because it is an int in Python, and a body
    saying `"limit_cpus": true` would otherwise quietly claim one cpu.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None, sf_api.error(400, '%s is not an integer' % name)
    if value < 0:
        return None, sf_api.error(400, '%s cannot be negative' % name)
    return value, None


def _claim_expiry(value):
    """The claim duration from the request body, or an error response.

    A duration in seconds, not an absolute time, for the same reason
    the database layer takes one: the expiry sweep only ever compares
    against the cluster's own clock, so a client computed timestamp
    would be evaluated against a clock the client never saw. Accepting
    one would mean documenting a skew the API cannot measure.

    Zero and negatives are refused rather than clamped. A claim which
    is already expired the moment it is created holds no capacity for
    anybody and cannot be grown (an inactive claim is refused), so it
    is a trap rather than a shorthand.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None, sf_api.error(400, 'expires_in_seconds is not an integer')
    if value < 1:
        return None, sf_api.error(400, 'expires_in_seconds must be positive')
    return value, None


def arg_is_claim_ref(func):
    """Resolve a claim, scoped to the namespace in the route.

    A claim has no name, so the reference is always a uuid. A uuid on
    its own would let a caller address a claim through any namespace's
    URL, which would make the namespace segment decorative -- and the
    day D15's delegated claim creation lands, decorative is a
    cross-tenant read. The namespace in the path is therefore checked
    against the claim's own, and a mismatch answers the same 404 a
    missing claim does, so the URL does not disclose which claims exist
    in namespaces the caller was not asking about.
    """
    def wrapper(*args, **kwargs):
        claim_ref = kwargs.get('claim_ref')
        if not claim_ref:
            return sf_api.error(400, 'missing claim in request')

        if not util_general.valid_uuid4(claim_ref):
            # There is no name to fall back to, so this cannot name a
            # claim at all.
            return sf_api.error(404, 'namespace claim not found')

        c = NamespaceClaim.from_db(claim_ref, suppress_failure_audit=True)
        if not c or c.state.value == dbo.STATE_DELETED:
            return sf_api.error(404, 'namespace claim not found')

        if c.namespace != kwargs.get('namespace'):
            LOG.with_fields({
                'namespace': kwargs.get('namespace'),
                'claim': claim_ref,
                'claim_namespace': c.namespace
            }).info('Namespace claim not found, it belongs to another '
                    'namespace')
            return sf_api.error(404, 'namespace claim not found')

        kwargs['claim_from_db'] = c
        return func(*args, **kwargs)
    return wrapper


class AuthNamespaceClaimsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'List the capacity claims held by a namespace.',
        [('namespace', 'path', 'string', 'The namespace.', True)],
        [(200, 'The namespace\'s capacity claims.', '[%s]' % claim_example),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def get(self, namespace=None, namespace_from_db=None):
        # Every claim the namespace holds, whatever its coverage state.
        # An expired claim still has a row, still has to be deleted by
        # hand, and is the only claim whose existence explains why a
        # namespace's placements stopped being charged to it -- so
        # hiding it would hide the one thing an operator can act on.
        return [c.external_view(row=row)
                for c, row in NamespaceClaims(namespace=namespace).with_rows()]

    @swag_from(api_base.swagger_helper(
        'auth', 'Claim aggregate cluster capacity for a namespace.',
        [
            ('namespace', 'path', 'string', 'The namespace.', True),
            ('limit_cpus', 'body', 'unsignedinteger',
             'The number of vCPUs this namespace may hold at once.', True),
            ('limit_memory_mb', 'body', 'unsignedinteger',
             'The instance memory, in megabytes, this namespace may hold '
             'at once.', True),
            ('limit_disk_gb', 'body', 'unsignedinteger',
             'The instance disk, in gigabytes, this namespace may hold at '
             'once.', True),
            # A duration, not a timestamp, and positive: see
            # _claim_expiry(), which is what backs both halves of that.
            ('expires_in_seconds', 'body', 'integer',
             'How long this claim covers placements for, in seconds from '
             'now. A duration rather than a timestamp: the expiry is '
             'computed from the cluster\'s clock, which is the only clock '
             'the expiry sweep ever compares against. Must be positive.',
             True, {'minimum': 1})
        ],
        [(200, 'The claim as created.', claim_example),
         (400, 'A required field is missing or malformed.', None),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace not found.', None),
         (409, 'This namespace already holds an active claim.', None),
         (503, 'The cluster capacity accounting is not available yet. '
               'Retry.', None, {'headers': [api_base.RETRY_AFTER_HEADER]}),
         (507, 'The cluster does not have the capacity to promise this '
               'claim. Carries a `Retry-After` when the body says '
               '`transient` is true.', None,
          {'headers': [api_base.TRANSIENT_RETRY_AFTER_HEADER]})],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @api_base.log_token_use
    def post(self, namespace=None, limit_cpus=None, limit_memory_mb=None,
             limit_disk_gb=None, expires_in_seconds=None,
             namespace_from_db=None):
        limits = {}
        for name, value in [('limit_cpus', limit_cpus),
                            ('limit_memory_mb', limit_memory_mb),
                            ('limit_disk_gb', limit_disk_gb)]:
            if value is None:
                return sf_api.error(400, 'no %s specified' % name)
            limits[name], err = _claim_limit(name, value)
            if err:
                return err

        if expires_in_seconds is None:
            return sf_api.error(400, 'no expires_in_seconds specified')
        expiry, err = _claim_expiry(expires_in_seconds)
        if err:
            return err

        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'create namespace claim request from REST API',
            extra=dict(limits, expires_in_seconds=expiry))

        try:
            c = NamespaceClaim.new(
                namespace, limits['limit_cpus'], limits['limit_memory_mb'],
                limits['limit_disk_gb'], expiry)
        except ClaimRefused as e:
            return _claim_refusal(e)

        return c.external_view()


class AuthNamespaceClaimEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Fetch a capacity claim.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('claim_ref', 'path', 'uuid', 'The claim UUID.', True)],
        [(200, 'The claim.', claim_example),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace or claim not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def get(self, namespace=None, claim_ref=None, namespace_from_db=None,
            claim_from_db=None):
        return claim_from_db.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'Grow, shrink or re-date a capacity claim.',
        [
            ('namespace', 'path', 'string', 'The namespace.', True),
            ('claim_ref', 'path', 'uuid', 'The claim UUID.', True),
            ('limit_cpus', 'body', 'unsignedinteger',
             'Optional. The new vCPU limit. Growing is an admission '
             'decision against the cluster; shrinking is permitted down to '
             'what the claim is already using and no further.', False),
            ('limit_memory_mb', 'body', 'unsignedinteger',
             'Optional. The new memory limit, in megabytes.', False),
            ('limit_disk_gb', 'body', 'unsignedinteger',
             'Optional. The new disk limit, in gigabytes.', False),
            ('expires_in_seconds', 'body', 'integer',
             'Optional. A new expiry, in seconds from now. A duration '
             'rather than a timestamp, computed from the cluster\'s clock. '
             'Must be positive.', False, {'minimum': 1})
        ],
        [(200, 'The updated claim.', claim_example),
         (400, 'A field is malformed, or nothing was asked for.', None),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace or claim not found.', None),
         (409, 'The claim is not active, or the requested limit is below '
               'what the claim is already using.', None),
         (503, 'The cluster capacity accounting is not available yet, or '
               'the claim was contended. Retry.', None,
          {'headers': [api_base.RETRY_AFTER_HEADER]}),
         (507, 'The cluster does not have the capacity to grow this '
               'claim. Carries a `Retry-After` when the body says '
               '`transient` is true.', None,
          {'headers': [api_base.TRANSIENT_RETRY_AFTER_HEADER]})],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def put(self, namespace=None, claim_ref=None, limit_cpus=None,
            limit_memory_mb=None, limit_disk_gb=None, expires_in_seconds=None,
            namespace_from_db=None, claim_from_db=None):
        # A field mask, exactly as the database layer requires: without
        # one there is no way to tell a deliberate zero from an argument
        # the caller never sent, and an unmasked write would shrink
        # every dimension the caller did not mention to nothing
        # (see "Attribute updates use field masks" in
        # docs/developer_guide/standards.md).
        fields = []
        values = {'limit_cpus': 0, 'limit_memory_mb': 0, 'limit_disk_gb': 0,
                  'expires_in_seconds': 0}

        for name, value in [('limit_cpus', limit_cpus),
                            ('limit_memory_mb', limit_memory_mb),
                            ('limit_disk_gb', limit_disk_gb)]:
            if value is None:
                continue
            values[name], err = _claim_limit(name, value)
            if err:
                return err
            fields.append(name)

        if expires_in_seconds is not None:
            values['expires_in_seconds'], err = _claim_expiry(
                expires_in_seconds)
            if err:
                return err
            fields.append('expires_in_seconds')

        if not fields:
            return sf_api.error(400, 'no claim fields to update specified')

        try:
            claim_from_db.update(fields=fields, **values)
        except ClaimRefused as e:
            return _claim_refusal(e)

        return claim_from_db.external_view()

    @swag_from(api_base.swagger_helper(
        'auth', 'Delete a capacity claim, returning its capacity to the '
                'cluster.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('claim_ref', 'path', 'uuid', 'The claim UUID.', True)],
        [(200, 'The claim as it was immediately before deletion.',
          claim_example),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace or claim not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def delete(self, namespace=None, claim_ref=None, namespace_from_db=None,
               claim_from_db=None):
        # Recorded against the namespace rather than the claim.
        # hard_delete() removes the claim's own events along with the
        # claim, so an event written here would be destroyed by the call
        # it exists to explain -- and "who asked for my namespace's
        # claim to go" is exactly the question that outlives it. The
        # claim's own hard_delete() records the outcome the same way.
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'delete namespace claim request from REST API',
            extra={'claim': str(claim_from_db.uuid)})

        # Read the view before deleting rather than after. A claim has
        # no soft delete -- hard_delete() removes the row inside the
        # transaction which gives its capacity back -- so afterwards
        # there is nothing left to describe, and the sibling rule
        # endpoint's return-the-view-after-delete shape would answer
        # with a body full of nulls.
        view = claim_from_db.external_view()
        claim_from_db.hard_delete()
        return view


claim_events_example = """[
    ...,
    {
        "duration": null,
        "extra": {
            "limit_cpus": 40,
            "limit_disk_gb": 2000,
            "limit_memory_mb": 81920
        },
        "fqdn": "sf-1",
        "message": "db record created",
        "timestamp": 1755213600.0,
        "type": "audit"
    },
    ...
]"""


class AuthNamespaceClaimEventsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Get capacity claim event information.',
        [
            ('namespace', 'path', 'string', 'The namespace.', True),
            ('claim_ref', 'path', 'uuid', 'The claim UUID.', True),
            ('event_type', 'body', 'string', 'The type of event to return.', False),
            ('limit', 'body', 'integer',
             'The number of events to return, defaults to 100 and is '
             'capped at 1000.', False, {'minimum': 1, 'maximum': 1000})
        ],
        [(200, 'Event information about a single capacity claim.',
          claim_events_example),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace or claim not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def get(self, namespace=None, claim_ref=None, event_type=None, limit=100,
            namespace_from_db=None, claim_from_db=None):
        # Only the events the claim itself still holds. A claim has no
        # soft delete, and hard_delete() removes its events inside the
        # transaction which returns its capacity -- which is why the
        # deletion event is recorded against the namespace instead, and
        # read through AuthNamespaceEventsEndpoint.
        return api_base.object_events_response(
            'namespace_claim', claim_from_db.uuid, limit, event_type)


# Shape holds, a sub-resource of a claim.
#
# A claim is aggregate room: so many vCPUs, so much memory and so much
# disk, somewhere in the cluster. A hold is a slot for one shape on one
# named node, booked inside that room, so that a later create of that
# shape has somewhere to go which no other placement can take first.
# The two are different promises and the second is not expressible as a
# field on the first.
#
# Holds hang off the claim rather than riding on claim create and
# update because a booking is its own guarded transaction below this
# layer: the holds table is written last in the canonical write order,
# and the booking carries an invariant of its own. A claim create which
# also booked shapes would therefore either leave a claim with no holds
# when the second transaction failed, or have to fold the booking into
# the claim's transaction, which the write order deliberately does not
# allow. Nothing about a hold's *lifetime* changes by hanging it off
# the claim: a hold still ends when its claim does.
#
# Admin-scoped and namespace-owned for the reason the claim verbs are,
# and carrying the same decorator stack: room booked for one namespace
# on a particular node is room refused to every other one, so booking
# is a cluster administration operation even though the resource hangs
# off a namespace.

# ``displaced_from`` is published here and not only on the admin
# resources summary because the two reads answer different questions,
# not because they have different audiences: both are admin-only, as
# the paragraph above says, so there is no holder who can read one and
# not the other. The summary is cluster-wide and is what an operator
# triaging a node departure reads -- how much was displaced, and from
# where. This listing is one claim's, and re-booking is decided one
# claim at a time: the server never re-books a displaced hold, so
# whoever acts on it has to know which node owed the room before they
# can judge where to ask for it again. It is empty on a booking which
# is on a node.
hold_example = """{
    "uuid": "9c4b6e51-7a3e-4a52-9b2a-2d1f4c7e8a90",
    "claim_uuid": "0b2b4f76-0a1b-4d0f-8b3f-6f1a2c4d5e6f",
    "namespace": "ci",
    "cpus": 4,
    "memory_mb": 8192,
    "disk_gb": 50,
    "node_uuid": "3f6b1c22-5d44-4a9e-8c1b-7e2a9f0d4b61",
    "displaced_from": "",
    "instance_uuid": "",
    "created_at": 1755213600.0,
    "updated_at": 1755213600.0
}
"""


def _hold_shape_disk_gb(label, shape):
    """How much disk one booked shape asks for, in gigabytes.

    The two denominations an instance create takes: ``disk``, already
    summed, or ``disk_spec``, the list a create body carries. Both at
    once is refused rather than reconciled, because either choice
    silently discards half of what the caller asked for.

    The list form is summed by ``mariadb.disk_spec_virtual_gb()``,
    which is the one implementation of "how large is this disk claim",
    and the same helper ``PlacementShape.from_instance()`` delegates
    to. Its docstring is the reason: a second sum written here would be
    a second chance to disagree about how large a request is, and a
    hold booked for one size while the create that consumes it is
    measured as another is a booking which cannot be drawn down.

    It is summed strictly, as that factory sums it and for the same
    reason: a booking is a request rather than a stored row, so a size
    nothing can read fails here instead of being counted as a claim of
    zero gigabytes and booking the wrong amount of room.

    Both denominations end at the same bound, because the handler must
    not rest on the published schema: validation is check-only, and
    ``warn`` and ``off`` are the operator's rollback. A negative sum
    handed past here is placed, then refused deep in the object layer
    by an exception this handler does not catch, which answers a
    caller's mistake with a 500.
    """
    disk = shape.get('disk')
    disk_spec = shape.get('disk_spec')

    if disk is not None and disk_spec is not None:
        return None, sf_api.error(
            400, '%s: disk and disk_spec are alternatives, not both' % label)

    if disk_spec is not None:
        if not isinstance(disk_spec, list):
            return None, sf_api.error(
                400, '%s: disk_spec is not a list of disks' % label)
        try:
            total = mariadb.disk_spec_virtual_gb(disk_spec, strict=True)
        except ValueError as e:
            return None, sf_api.error(
                400, '%s: disk_spec cannot be sized: %s' % (label, e),
                suppress_traceback=True)
        return _claim_limit('%s: disk_spec' % label, total)

    if disk is None:
        # A shape which asks for no disk is a legitimate booking, and
        # the ledger charges a disk of zero without complaint.
        return 0, None
    return _claim_limit('%s: disk' % label, disk)


def _hold_shapes(shapes):
    """The request body as the shapes a claim books, or an error response.

    Returns (shapes, error), exactly one of which is None. Each shape
    comes back in the vocabulary the object layer books in -- ``cpus``,
    ``memory_mb`` and ``disk_gb`` -- whichever of the two disk
    denominations the caller sent.

    ``count`` is expanded here into that many identical shapes, because
    a hold is one slot for one shape: three of a shape is three holds,
    each booked on the node the scheduler would have placed it on with
    the ones before it already sitting on theirs. The expanded total
    carries the same bound a placement query does, because a short body
    can otherwise ask for a very long walk.

    An empty list is refused here rather than passed down, where it
    raises rather than booking nothing: a list which went missing on the
    way here is a caller defect and must be answered as one.

    ``affinity`` is refused. The shape vocabulary is shared with the
    placement query, which does evaluate one, but a booking has nowhere
    to keep it: the hold records a node and three figures, and the
    affinity a create is actually filtered against is the create's own,
    evaluated when the hold is consumed. Accepting a document which
    then bound nothing would promise a placement rule the booking
    cannot keep.
    """
    # Type before falsiness, so a body sending 0 or "" for shapes is
    # told what is wrong with it rather than that it supplied nothing.
    # None is the one falsy value which really does mean "not
    # supplied", and it is the handler's own default.
    if shapes is None:
        return None, sf_api.error(400, 'no shapes specified')
    if not isinstance(shapes, list):
        return None, sf_api.error(400, 'shapes is not a list of shapes')
    if not shapes:
        return None, sf_api.error(400, 'no shapes specified')

    booked: list[dict[str, int]] = []
    total = 0
    for index, shape in enumerate(shapes):
        label = 'shape %d' % index
        if not isinstance(shape, dict):
            return None, sf_api.error(400, '%s is not an object' % label)

        # The published vocabulary, read off the schema rather than
        # retyped, so a key added to one is refused or accepted by the
        # other without anybody remembering to look here.
        unknown = set(shape) - set(api_base.SHAPESPEC_SCHEMA['properties'])
        if unknown:
            return None, sf_api.error(
                400, '%s has unknown keys %s'
                % (label, ', '.join(sorted(unknown))))

        if shape.get('affinity') is not None:
            return None, sf_api.error(
                400, '%s: a hold is booked on a node rather than against '
                'an affinity rule, so affinity cannot be booked. The '
                'affinity a create is filtered against is its own, '
                'evaluated when it consumes the hold.' % label)

        for name in api_base.SHAPESPEC_SCHEMA['required']:
            # A null and an omission are one fact from here: the shape
            # did not say how large it is.
            if shape.get(name) is None:
                return None, sf_api.error(
                    400, '%s: no %s specified' % (label, name))

        cpus, err = _claim_limit('%s: cpus' % label, shape['cpus'])
        if err:
            return None, err
        memory_mb, err = _claim_limit('%s: memory' % label, shape['memory'])
        if err:
            return None, err
        disk_gb, err = _hold_shape_disk_gb(label, shape)
        if err:
            return None, err

        count = shape.get('count')
        if count is None:
            count = 1
        else:
            count, err = _claim_limit('%s: count' % label, count)
            if err:
                return None, err
            if count < 1:
                return None, sf_api.error(
                    400, '%s: count must be at least 1' % label)

        total += count
        if total > api_base.MAX_PLACEMENT_SHAPES:
            return None, sf_api.error(
                400, 'a booking may ask for at most %d holds, counting '
                'each shape\'s count' % api_base.MAX_PLACEMENT_SHAPES)

        # A fresh dict per hold rather than one repeated reference: a
        # hold is its own row, and nothing downstream should be able to
        # change all of them by writing to one.
        booked.extend({'cpus': cpus, 'memory_mb': memory_mb,
                       'disk_gb': disk_gb} for _ in range(count))

    return booked, None


def _hold_placement_refusal(error):
    """A booking the cluster could not place, as a response.

    All or nothing: nothing was booked, and the refusal carries the
    pipeline stage which emptied a shape's candidate list plus that
    shape's index in the expanded request. Both travel, because a stage
    on its own says that something did not fit and not what, which a
    caller booking several shapes cannot act on.

    Published through ``capacity_error()``, which is what every other
    507 raised by the scheduling pipeline goes through, so whether this
    refusal is worth retrying is decided from the stage in the one place
    that decision lives rather than here. A missing or empty stage falls
    back to 'unknown' for the reason the create path's does: a 507 which
    fails to be produced is worse than one with a vague stage.
    """
    message = str(error)
    shape = getattr(error, 'shape', None)
    if shape is not None:
        message = '%s (shape %s)' % (message, shape)
    return api_base.capacity_error(
        message, getattr(error, 'stage', '') or 'unknown')


class AuthNamespaceClaimHoldsEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'List the shape holds booked against a capacity claim.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('claim_ref', 'path', 'uuid', 'The claim UUID.', True)],
        [(200, 'The claim\'s shape holds, oldest first. A hold with an '
               'empty <code>node_uuid</code> is booked on no node and '
               'defends nothing; a hold with an empty '
               '<code>instance_uuid</code> has not been consumed.',
          '[%s]' % hold_example),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace or claim not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def get(self, namespace=None, claim_ref=None, namespace_from_db=None,
            claim_from_db=None):
        # A claim which has booked nothing is an empty list, not a 404.
        # The claim exists and holds nothing, which is a different fact
        # from a claim which is not there, and a caller polling its
        # bookings has to be able to tell the two apart.
        return claim_from_db.holds()

    @swag_from(api_base.swagger_helper(
        'auth', 'Book room inside a capacity claim for a set of shapes, '
                'one hold each. Each shape is placed on the node the '
                'scheduler would have chosen for it had it been a create, '
                'and the room is booked there, so that a later create of '
                'that shape has somewhere to go which no other placement '
                'can take first. Booking is all or nothing: a set the '
                'cluster or the claim cannot take books nothing at all.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('claim_ref', 'path', 'uuid', 'The claim UUID.', True),
         ('shapes', 'body', 'arrayofshapespec',
          'The shapes to book, one hold each. A shape says how many '
          'vCPUs and how much memory it needs, and its disk either as '
          '<code>disk</code> already summed in gigabytes or as '
          '<code>disk_spec</code> in the form an instance create takes '
          'it, which the server sums. <code>count</code> books that many '
          'identical holds. <code>affinity</code> is refused: a hold is '
          'booked on a node, and the affinity a create is filtered '
          'against is its own, evaluated when it consumes the hold. At '
          'most %d holds once each shape\'s count has been expanded.'
          % api_base.MAX_PLACEMENT_SHAPES, True)],
        [(200, 'The holds as booked, in the order the shapes were given.',
          '[%s]' % hold_example),
         (400, 'The request does not describe a set of shapes: no shapes '
               'at all, a shape without a vCPU or memory figure, a shape '
               'giving both disk and disk_spec, a shape carrying an '
               'affinity document, or more holds than the published bound '
               'allows.', None),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace or claim not found.', None),
         (409, 'The claim is no longer active and cannot be booked '
               'against.', None),
         # No 503 of this operation's own. The two retryable claim
         # refusals -- the accounting not being up yet, and a concurrent
         # update giving up -- are produced by creating and growing a
         # claim and not by booking inside one: a booking is refused
         # with claim_capacity, node_capacity, not_found or not_active
         # and nothing else (mariadb._hold_refusal_reason()). Declaring
         # them here would publish causes this endpoint cannot produce,
         # ahead of the generic 503 which covers the one it can -- the
         # database tier or the lock service being unreachable -- and
         # which carries the same Retry-After.
         (507, 'The claim does not have the room to book these shapes, or '
               'no node in the cluster can host one of them. Carries a '
               '`Retry-After` when the body says `transient` is true.', None,
          {'headers': [api_base.TRANSIENT_RETRY_AFTER_HEADER]})],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def post(self, namespace=None, claim_ref=None, shapes=None,
             namespace_from_db=None, claim_from_db=None):
        requested, err = _hold_shapes(shapes)
        if err:
            return err

        # Recorded against the claim rather than the namespace, which is
        # the opposite of what claim create and delete do, and for their
        # own reason: those two destroy or have not yet made the claim's
        # own event history, and a booking leaves it standing. "Who
        # asked for this room to be booked" therefore belongs beside the
        # booking it explains.
        claim_from_db.add_event(
            EVENT_TYPE_AUDIT, 'book shape holds request from REST API',
            extra={'shapes': requested})

        try:
            return claim_from_db.book_holds(requested)
        except ClaimRefused as e:
            return _claim_refusal(e)
        except exceptions.LowResourceException as e:
            return _hold_placement_refusal(e)


class AuthNamespaceClaimHoldEndpoint(api_base.Resource):
    @swag_from(api_base.swagger_helper(
        'auth', 'Release one shape hold, returning its booked room to the '
                'node it was booked on and to the claim.',
        [('namespace', 'path', 'string', 'The namespace.', True),
         ('claim_ref', 'path', 'uuid', 'The claim UUID.', True),
         ('hold_ref', 'path', 'uuid', 'The hold UUID.', True)],
        [(200, 'The hold as it was immediately before release.',
          hold_example),
         (400, 'No hold was named.', None),
         (401, 'The caller is not a cluster administrator.', None),
         (404, 'Namespace, claim or hold not found.', None)],
        requires_admin=True))
    @api_base.caller_is_admin
    @requires_namespace_ownership
    @arg_is_namespace
    @arg_is_claim_ref
    @api_base.log_token_use
    def delete(self, namespace=None, claim_ref=None, hold_ref=None,
               namespace_from_db=None, claim_from_db=None):
        if not hold_ref:
            return sf_api.error(400, 'missing hold in request')
        if not util_general.valid_uuid4(hold_ref):
            # A hold has no name, so this cannot name a hold at all.
            # Answered as a missing hold rather than as a malformed
            # request for the reason arg_is_claim_ref() answers a
            # malformed claim reference that way.
            return sf_api.error(404, 'namespace claim hold not found')

        claim_from_db.add_event(
            EVENT_TYPE_AUDIT, 'release shape hold request from REST API',
            extra={'hold': hold_ref})

        try:
            released = claim_from_db.release_holds(hold_uuids=[hold_ref])
        except exceptions.NoHoldsNamed as e:
            # Unreachable through this route, which cannot match without
            # a hold segment, and answered rather than left to become a
            # 500 because the guard below the API is what releasing
            # everything a caller did not ask for is prevented by, and a
            # caller which reached it asked for nothing.
            return sf_api.error(400, str(e), suppress_traceback=True)

        if not released:
            # Scoped to this claim in SQL, so a hold of another claim
            # releases nothing and is reported as absent -- the URL does
            # not disclose which holds exist elsewhere, which is the
            # reasoning arg_is_claim_ref() records for a claim. A hold
            # already released reads the same way, as a repeat delete
            # does everywhere else in this API.
            return sf_api.error(404, 'namespace claim hold not found')
        return released[0]


federated_example = """{
    "namespace": "ci",
    "key_name": "ryll-ci-8fJ2mQ",
    "key": "sfk_..."
}
"""


# A credential set, as a human login answers with: one entry per
# mapping rule the person's identity satisfied. The expiry and the
# scopes travel with each secret because nothing else serves them -- a
# client caching the set has to know when each member lapses and what
# it is good for, and it cannot infer the expiry from the rule's
# key_ttl because reading a rule takes a credential.
login_mint_example = """[
    {
        "namespace": "ci",
        "key_name": "corporate-3fJ2mQ8x",
        "key": "sfk_...",
        "expiry": 1763000000.0,
        "scopes": ["blob.read", "artifact.*"]
    },
    {
        "namespace": "ops",
        "key_name": "corporate-9kLm2Pq1",
        "key": "sfk_...",
        "expiry": 1763000000.0,
        "scopes": ["instance.*"]
    }
]
"""


def _federated_refusal(rule, reason, detail, namespace=None):
    """Refuse an exchange, auditing it to the rule's owner if we can.

    A stream of near-miss claim failures is what probing looks like,
    and the namespace owner is the person who needs to see it. So a
    failure against a rule we resolved is evented against that rule.

    A failure where no owner can be identified -- an unknown namespace,
    an unknown rule, a token from nobody we trust -- is logged and not
    evented. /auth/federated is unauthenticated, so eventing those
    would hand an anonymous caller a way to write unbounded rows into
    a namespace's audit log, or into no namespace at all.

    That restraint is about the *namespace* audit log, and it should
    not be read as a claim that an anonymous request writes nothing.
    app.py's log_request_info hook events every request to
    API_REQUESTS before routing, this endpoint included, and it runs
    ahead of the rate limit inside the method. So a flood does still
    write a row per request, just against the API's own log rather
    than a tenant's. That is pre-existing and shared with POST /auth,
    which is the other public route -- worth knowing, and not
    something this function fixes.

    The caller is told less than the log records. "federated exchange
    refused" plus a category is enough for an operator debugging their
    own workflow, and withholding which claim missed avoids turning
    the endpoint into an oracle for guessing a rule's contents.
    """
    if rule:
        rule.add_event(
            EVENT_TYPE_AUDIT, 'federated exchange refused',
            extra={'reason': reason, 'detail': detail})
    else:
        LOG.with_fields({
            'namespace': namespace, 'reason': reason
        }).info(f'Federated exchange refused: {detail}')

    return sf_api.error(401, f'federated exchange refused: {reason}')


class AuthFederatedEndpoint(api_base.Resource):
    # Unauthenticated by nature: the whole point is that the caller has
    # no Shaken Fist credential yet, only an identity from somewhere we
    # have been told to believe.
    @api_base.public
    @swag_from(api_base.swagger_helper(
        'auth', 'Exchange an identity token for a namespace key.',
        [
            ('token', 'body', 'string',
             'A signed identity token from a trusted issuer.', True),
            ('namespace', 'body', 'string',
             'The namespace to mint a key in.', True),
            ('rule', 'body', 'string',
             'The name of the mapping rule to exchange through.', True)
        ],
        [(200, 'The minted key. The secret is returned once and never '
               'again.', federated_example),
         (400, 'A required field is missing.', None),
         (401, 'The exchange was refused.', None),
         (413, 'The request body is too large.', None),
         (429, 'Too many exchange attempts from this source.', None),
         (503, 'The database is unavailable, so the exchange could not '
               'be checked for replay, or the JWKS CA bundle this '
               'deployment is configured with could not be loaded.',
          None)],
        requires_auth=False))
    def post(self, token=None, namespace=None, rule=None):
        # The order below is a security property rather than a style.
        # Each step is cheaper than the one after it, and the expensive
        # ones -- a JWKS fetch, then a key written -- sit behind
        # checks that an anonymous caller cannot pass by guessing.

        # 1. Size. The refusal that actually protects us is
        #    app.py's limit_federated_body_size hook, because by the
        #    time this method runs log_request has already parsed the
        #    body -- a check here cannot stop work that has happened.
        #    This copy stays as a backstop for callers that reach the
        #    method without going through the app's request hooks, and
        #    it is deliberately the same limit.
        if (flask.request.content_length or 0) > \
                config.FEDERATION_MAX_TOKEN_BYTES:
            return sf_api.error(413, 'request body too large')

        if not token or not isinstance(token, str):
            return sf_api.error(400, 'no token specified')
        if not namespace or not isinstance(namespace, str):
            return sf_api.error(400, 'no namespace specified')
        if not rule or not isinstance(rule, str):
            return sf_api.error(400, 'no rule specified')

        # 2. Rate limit per source address. Here, rather than earlier,
        #    because the argument checks above touch nothing but the
        #    request; and here, rather than after the issuer lookup,
        #    because that lookup is not free.
        #
        #    The design section had this the other way around, on the
        #    grounds that resolving an issuer was free and writing a
        #    counter row was not. That was wrong about the first half:
        #    issuer_claiming_url scans every configured issuer and
        #    reads state and attributes per row, so an anonymous caller
        #    who can produce a syntactically valid JWT with any iss at
        #    all could drive that scan as fast as they could send. It
        #    was the one unmetered database amplification path in the
        #    exchange, and it sat above the meter.
        #
        #    Counting the request costs one row per source per window,
        #    which is the same row that source would get by naming a
        #    real issuer, so nothing about the table's growth changes.
        source = flask.request.remote_addr or 'unknown'
        try:
            federation.enforce_rate_limit(source)
        except exceptions.RateLimited as e:
            LOG.with_fields({
                'namespace': namespace, 'source': source
            }).info(f'Federated exchange rate limited: {e}')
            return sf_api.error(429, 'too many federated exchange attempts',
                                suppress_traceback=True)

        # 3. Resolve the issuer from the unverified iss. No network yet:
        #    a made-up issuer must not be able to make us dial out.
        try:
            issuer = federation.issuer_for_token(token)
        except exceptions.UntrustedIssuer as e:
            return _federated_refusal(
                None, 'untrusted issuer', str(e), namespace=namespace)

        # 4 and 5. Signature, then audience, issuer and lifetime.
        try:
            claims = federation.validate_token(token, issuer)
        except exceptions.JWKSTrustAnchorUnusable as e:
            # Ours, not theirs. This is FEDERATION_JWKS_CA_BUNDLE
            # pointing at a file sf-api cannot load, so the token was
            # never examined and calling it rejected would be a lie
            # that sends the caller to their identity provider. The
            # detail goes to our log and not to the response, for the
            # same reason every other refusal here is terse.
            LOG.with_fields({'namespace': namespace}).error(
                f'Federated exchange misconfigured: {e}')
            return sf_api.error(
                503, 'federated exchange is unavailable, please retry',
                suppress_traceback=True)
        except exceptions.TokenValidationFailed as e:
            return _federated_refusal(
                None, 'token rejected', str(e), namespace=namespace)

        # 6. Only now look up the rule. Doing it after verification
        #    means an anonymous caller holding no valid token cannot
        #    use this endpoint to discover which rules exist.
        rule_from_db = MappingRule.from_db_by_name(namespace, rule)
        if not rule_from_db:
            return _federated_refusal(
                None, 'no such rule', f'no rule {namespace}/{rule}',
                namespace=namespace)

        #    Read the whole policy in one go, and refuse a damaged row
        #    rather than let it escape as an exception. Decision D31
        #    stopped the generic 500 handler putting repr(e) in the
        #    body, so CorruptMappingRule's rule UUID no longer reaches
        #    a caller that way either -- but going through this guard
        #    still turns an internal fault into a categorised refusal
        #    evented against the rule's owner via _federated_refusal,
        #    rather than an unevented 500 nobody but the log sees.
        #
        #    The guard belongs here and not around the lookup above.
        #    from_db_by_name reads the static row and the object state,
        #    neither of which decodes bound_claims or scopes, so it
        #    cannot raise this. Wrapping it looked like protection and
        #    was none: the first read that can actually fail was the
        #    issuer comparison below.
        #
        #    The refusal is evented against the rule, as the "rule has
        #    no scopes" one below is. The owner has been identified by
        #    this point, and a damaged rule is precisely the thing they
        #    need told. What the *caller* gets back is still the bare
        #    category, which is what keeps the UUID out of the answer.
        try:
            policy = rule_from_db.policy()
        except exceptions.CorruptMappingRule as e:
            LOG.with_fields({
                'namespace': namespace, 'rule': rule
            }).error(f'Federated exchange hit a damaged rule: {e}')
            return _federated_refusal(
                rule_from_db, 'rule is unusable', 'rule could not be read')

        if not policy:
            # The static row outlived its attributes row. Same refusal
            # as a rule that cannot be decoded: there is no policy to
            # apply, so there is nothing to mint against.
            LOG.with_fields({
                'namespace': namespace, 'rule': rule
            }).error('Federated exchange found a rule with no attributes')
            return _federated_refusal(
                rule_from_db, 'rule is unusable', 'rule has no attributes')

        if policy.issuer != issuer.name:
            return _federated_refusal(
                rule_from_db, 'wrong issuer',
                f'rule accepts {policy.issuer}, token is from '
                f'{issuer.name}')

        try:
            satisfied = federation.match_claims(
                claims, policy.bound_claims or {})
        except exceptions.ClaimMismatch as e:
            return _federated_refusal(
                rule_from_db, 'claims do not match', str(e))

        namespace_from_db = Namespace.from_db(
            namespace, suppress_failure_audit=True)
        if not namespace_from_db or \
                namespace_from_db.state.value == dbo.STATE_DELETED:
            # The rule outlived its namespace, which Namespace
            # hard delete is supposed to prevent. Refuse rather than
            # mint into a namespace that is on its way out.
            return _federated_refusal(
                rule_from_db, 'no such namespace',
                f'rule {namespace}/{rule} names a namespace which is gone')

        scopes = policy.scopes
        key_ttl = policy.key_ttl
        if not scopes or not key_ttl:
            return _federated_refusal(
                rule_from_db, 'rule is unusable',
                'rule has no scopes or no key_ttl')

        # 7. Refuse a replay of this token through this rule.
        #
        # An early draft of the design section numbered this ahead of the
        # rule lookup, which is not implementable: the pair being claimed
        # is (token, rule uuid), and there is no rule uuid until the rule
        # has been read. It sits after claim matching rather than
        # immediately after the lookup so that
        # a refusal for any *other* reason -- claims that do not match, a
        # namespace that has gone, a rule with no scopes -- does not
        # consume the token's single use. A caller who fixes their rule
        # and retries with the same still-valid token should succeed.
        #
        # It is the last gate before minting, which is what makes it
        # effective: two concurrent presentations of the same token
        # cannot both get past this line, because the second one's
        # insert collides with the first one's.
        #
        # If minting then fails, the token's use is spent with no key to
        # show for it. That is the right way round to be wrong -- the
        # caller asks their identity provider for another token, which
        # costs them a second, whereas the alternative is a window in
        # which a token mints twice.
        try:
            federation.refuse_replay(token, claims, rule_from_db)
        except exceptions.TokenReplayed as e:
            return _federated_refusal(
                rule_from_db, 'token already used', str(e))
        except exceptions.TokenValidationFailed as e:
            return _federated_refusal(
                rule_from_db, 'token rejected', str(e))

        # 8. Mint. The name carries a random discriminator so a
        #    workflow re-run gets its own key rather than silently
        #    rotating the secret out from under a still-running job.
        key_name = '%s-%s' % (
            policy.key_name_prefix, sf_random.random_id()[:8])
        secret = credentials.generate()

        minted = NamespaceKey.new(
            namespace, key_name, secret,
            expiry=time.time() + key_ttl,
            scopes=list(scopes),
            provenance={
                'source': 'federated',
                'rule': str(rule_from_db.uuid),
                'rule_name': rule_from_db.name,
                'issuer': issuer.name,
                # The claims that were actually satisfied, not the
                # rule's matchers. An audit should describe the grant
                # as it was made, not as the rule reads today.
                'claims': satisfied,
                'jti': claims.get('jti'),
                'sub': claims.get('sub')
            })

        minted.add_event(
            EVENT_TYPE_AUDIT, 'key minted by federated exchange',
            extra={'rule': str(rule_from_db.uuid), 'issuer': issuer.name,
                   'claims': satisfied, 'scopes': list(scopes)})
        namespace_from_db.add_event(
            EVENT_TYPE_AUDIT, 'federated exchange minted a key',
            extra={'key_name': key_name, 'rule': rule_from_db.name,
                   'issuer': issuer.name, 'claims': satisfied})

        # The secret is returned here and never again: nothing stores
        # it, only its hash.
        return {
            'namespace': namespace,
            'key_name': key_name,
            'key': secret
        }


login_example = """[
    {
        "authorization_endpoint": "https://idp.example.com/application/o/authorize/",
        "client_id": "shakenfist",
        "device_authorization_endpoint": "https://idp.example.com/application/o/device/",
        "issuer_url": "https://idp.example.com/application/o/sf/",
        "name": "corporate",
        "oidc_scopes": "openid profile groups",
        "token_endpoint": "https://idp.example.com/application/o/token/"
    }
]
"""


def login_audience(attrs):
    """The audience a human identity token from this issuer must carry.

    None means a person cannot be logged in through this issuer at
    all, which is what "login capable" means and which is narrower
    than "trusted". A flow posts a client identifier to one of two
    endpoints, so an issuer missing either half cannot be logged in
    through, and an issuer configured to verify a workload's tokens
    has no client registration at the provider -- which is every
    issuer in existence today.

    One function answers two questions on purpose, and that is the
    point of it. The issuer listing has to decide whether to offer an
    issuer; the mint has to decide whether to accept a token from one,
    and then which audience to verify. Two copies of the predicate
    would differ eventually, and the direction they would differ in is
    a token from an issuer the listing never advertised being accepted
    anyway -- issuer_claiming_url() resolves any issuer which is not
    deleted, because that is the right answer for the workload
    exchange.

    Returning the value rather than a boolean is what stops the mint
    reaching validate_token() with an unchecked column. client_id is
    optional with no minimum length, so an issuer can hold NULL or an
    empty string; passing None as the audience override means "use the
    issuer's audience", which would verify a person's identity token
    against the audience a *workload's* token is stamped with. An
    empty string is refused by validation rather than falling back,
    but that is a backstop and not the check: an issuer with no client
    identifier is not configured for human login at all, and saying
    that is more useful than a validation failure.

    Object state is deliberately not considered. The listing resolves
    it with one filter on its iterator and the mint resolves it on the
    one issuer it holds, and reading it again here would cost the
    listing a second state read per issuer on a path an anonymous
    caller can reach.
    """
    if not attrs:
        return None
    if not (attrs.authorization_endpoint or
            attrs.device_authorization_endpoint):
        return None
    return attrs.client_id or None


def _login_refusal(detail, fields=None):
    """Refuse a login: logged rather than evented, and terse in answer.

    The rule _federated_refusal() applies -- event a refusal where
    there is an owner to tell, log it where there is not -- lands on
    the logging side for every refusal a login can reach. /auth/login
    is unauthenticated and a login names no rule, so there is nobody
    to charge: an untrusted issuer, a rejected token and a replayed
    token all belong to nobody in particular, and eventing them into a
    namespace's audit log would hand an anonymous caller a way to
    write unbounded rows there.

    A claim mismatch is not evented either, and that is a deliberate
    loss of signal worth being explicit about. A login evaluates every
    rule the cluster holds, so a person entitled to one namespace
    misses in every other one, and eventing those near misses would
    write a row into every namespace on the cluster on every login.
    The probing a namespace owner would want to see is visible on the
    targeted exchange instead, which is where a caller naming one rule
    is doing something a stranger would not.

    Every refusal here answers with the same string. The exchange can
    afford a category because its caller named a namespace and a rule
    and is debugging their own workflow; this caller is anonymous, and
    telling one holder of a valid token "no rule matches you" where
    another is told "your token is rejected" makes the endpoint an
    oracle for whether a given identity matches any rule on the
    cluster. The detail goes to the log, where the operator who can
    act on it is the only reader.
    """
    LOG.with_fields(fields or {}).info(f'Login refused: {detail}')
    return sf_api.error(401, 'login refused')


class AuthLoginEndpoint(api_base.Resource):
    # Unauthenticated by nature, for the same reason /auth/federated
    # is: a person who is about to log in holds no Shaken Fist
    # credential, and the endpoint which lists issuers for an
    # administrator is behind caller_is_admin, so there is nowhere
    # else a client could learn this from. Placed beside that endpoint
    # because the two public auth routes are easier to review as a
    # pair than scattered through the file.
    @api_base.public
    @swag_from(api_base.swagger_helper(
        'auth', 'List the identity providers offered for human login.',
        [],
        [(200, 'The issuers a human may log in through. An empty list '
               'means this cluster offers no human login.', login_example),
         (429, 'Too many login metadata requests from this source.', None),
         (503, 'The database is unavailable, so the request could not be '
               'counted against the rate limit.', None)],
        requires_auth=False))
    def get(self):
        """What a client needs to start a login, and nothing more.

        An issuer appears here only when it is login capable: it has a
        client identifier registered at the provider, and at least one
        endpoint a flow can begin at. An issuer configured to verify a
        workload's tokens has no client registration at the provider --
        which is every issuer in existence today -- and would be
        disclosed here for no purpose at all if membership were simply
        "trusted". Its provider may publish endpoints anyway, and
        discovery stores them, so the client identifier is the half
        that decides this.

        What this does disclose is which identity provider a cluster
        trusts for human login. That is mild -- the endpoints are
        public at the provider, and a client visible login
        configuration is what every OIDC relying party publishes -- but
        it is not nothing, because it tells somebody where to aim a
        phishing page. So the field list is deliberately the shortest
        one a client can start a flow with, and the response is built
        field by field below rather than from the issuer's own view of
        itself.
        """
        # Counted before the listing, not after. The listing below
        # reads the attributes row of every configured issuer, so an
        # anonymous caller who could reach it unmetered could multiply
        # one request into a database read per issuer -- which is the
        # amplification enforce_rate_limit's docstring describes for
        # the exchange's issuer resolution, in the same shape.
        #
        # The key is prefixed so this endpoint has a budget of its own
        # rather than sharing the exchange's. A CI cluster behind one
        # NAT can spend a whole address's allowance on exchanges in a
        # minute, and a shared counter would then answer 429 to every
        # person trying to log in from that office -- and the reverse,
        # a burst of logins throttling CI. The two also cost very
        # different amounts: an exchange fetches a JWKS and mints a
        # key, this reads one scan. The cost of the separation is at
        # most one extra row per source per window, which is the order
        # of growth enforce_rate_limit's docstring already accounts
        # for, and the prefixed key still fits the column's 64
        # characters alongside the longest IPv6 address.
        source = flask.request.remote_addr or 'unknown'
        try:
            federation.enforce_rate_limit(f'login:{source}')
        except exceptions.RateLimited as e:
            LOG.with_fields({'source': source}).info(
                f'Login metadata request rate limited: {e}')
            return sf_api.error(429, 'too many login metadata requests',
                                suppress_traceback=True)

        out = []
        for issuer in TrustedIssuers(
                [partial(baseobject.state_filter,
                         TrustedIssuer.ACTIVE_STATES)]):
            # One read rather than a property per field, see
            # TrustedIssuer.configuration().
            attrs = issuer.configuration()
            if not attrs:
                # The static row outlived its attributes row. There is
                # no configuration to publish, so there is nothing a
                # client could do with this issuer.
                continue

            # Login capable, which is narrower than trusted: an issuer
            # missing a client registration or an endpoint a flow can
            # begin at cannot be logged in through, and offering it
            # would only produce a failure a person cannot act on. The
            # predicate is shared with the mint below rather than
            # written here, so that what this advertises and what that
            # accepts cannot drift apart.
            if not login_audience(attrs):
                continue

            # Built explicitly rather than from external_view(), and
            # that is the point rather than a verbosity to tidy up
            # later. external_view() serves the issuer's whole
            # configuration, so returning it here would publish
            # whatever field the object grows next without anybody
            # deciding to publish it -- an unauthenticated disclosure
            # arriving as a side effect of an unrelated change. Each
            # key below is here because a client cannot start a flow
            # without it.
            #
            # Withheld on purpose: jwks_uri, which is ours to validate
            # signatures with and which no client ever fetches;
            # audience, which is how this cluster names itself to the
            # provider; and the uuid, state and version, which are
            # operational detail belonging to an administrator.
            entry = {
                'name': issuer.name,
                'issuer_url': attrs.issuer_url,
                'client_id': attrs.client_id,
                'oidc_scopes': attrs.oidc_scopes
            }

            # The endpoints appear only when they are set, because
            # their absence is information: a client reads the lack of
            # a device authorization endpoint as "this provider cannot
            # do the device flow here" and falls back, where a null
            # would have to be interpreted the same way with an extra
            # step.
            for field in ('authorization_endpoint', 'token_endpoint',
                          'device_authorization_endpoint'):
                value = getattr(attrs, field)
                if value:
                    entry[field] = value

            out.append(entry)

        return out

    # Unauthenticated for the same reason the GET above is, and for
    # the same reason /auth/federated is: the caller holds no Shaken
    # Fist credential, only an identity from somewhere this cluster has
    # been told to believe. What stands in place of authentication is a
    # signature check against the issuer's published keys plus the
    # mapping rules whose claims the identity satisfies.
    @api_base.public
    @swag_from(api_base.swagger_helper(
        'auth', 'Exchange an identity token for every credential it '
                'entitles its holder to.',
        [
            ('token', 'body', 'string',
             'A signed identity token from a trusted issuer.', True)
        ],
        [(200, 'One minted key per mapping rule the identity satisfies. '
               'Each secret is returned once and never again.',
          login_mint_example),
         (400, 'A required field is missing.', None),
         (401, 'The login was refused.', None),
         (413, 'The request body is too large.', None),
         (429, 'Too many login attempts from this source.', None),
         (503, 'The database is unavailable, so the login could not be '
               'checked for replay or the cluster\'s mapping rules '
               'could not be read, or the JWKS CA bundle this '
               'deployment is configured with could not be loaded.',
          None),
         (507, 'The identity satisfies more mapping rules than one '
               'login is allowed to mint credentials for.', None)],
        requires_auth=False))
    def post(self, token=None):
        """Mint every credential this identity is entitled to.

        A person's entitlements are the mapping rules their claims
        satisfy, and a credential is one namespace deep, so what this
        answers with is a *set* of single-namespace keys rather than
        one key naming several namespaces. The client holds the set and
        presents whichever member the namespace it is addressing needs.

        Each key in the set is an ordinary namespace key, and at use it
        is no different from one an operator created by hand except for
        its provenance. So nothing downstream of here learns that a
        person logged in: authorisation stays exactly where it was, in
        the namespace a token names and the scopes the key carries.
        """
        # The order below is a security property rather than a style,
        # and it is the exchange's order with set-wide steps where that
        # has targeted ones. Each step is cheaper than the one after
        # it, and the expensive ones -- a JWKS fetch, up to
        # FEDERATION_MAX_LOGIN_CREDENTIALS keys written -- sit behind
        # checks an anonymous caller cannot pass by guessing.

        # 1. Size. As on the exchange, the refusal which actually
        #    protects us is app.py's limit_federated_body_size hook,
        #    because by the time this method runs log_request has
        #    already parsed the body. This copy is a backstop for
        #    callers which reach the method without the app's request
        #    hooks, and is deliberately the same limit.
        if (flask.request.content_length or 0) > \
                config.FEDERATION_MAX_TOKEN_BYTES:
            return sf_api.error(413, 'request body too large')

        if not token or not isinstance(token, str):
            return sf_api.error(400, 'no token specified')

        # 2. Rate limit per source address, on a budget of this
        #    endpoint's own. A login is the most expensive of the three
        #    public auth routes -- a JWKS fetch and then a key written
        #    per credential -- so a counter shared with the exchange or
        #    with the issuer listing would mean a burst of one
        #    throttling the others, in both directions. The prefix is
        #    eleven characters, which leaves the 64 character column
        #    room for the longest IPv6 address.
        source = flask.request.remote_addr or 'unknown'
        try:
            federation.enforce_rate_limit('login-mint:%s' % source)
        except exceptions.RateLimited as e:
            LOG.with_fields({'source': source}).info(
                f'Login rate limited: {e}')
            return sf_api.error(429, 'too many login attempts',
                                suppress_traceback=True)

        # 3. Resolve the issuer from the unverified iss. No network
        #    yet: a made-up issuer must not be able to make us dial
        #    out.
        try:
            issuer = federation.issuer_for_token(token)
        except exceptions.UntrustedIssuer as e:
            return _login_refusal(str(e))

        # 4. Login capable, which is narrower than what step 3
        #    resolved. issuer_claiming_url() accepts any issuer whose
        #    state is not deleted, which is the right answer for the
        #    workload exchange and not the question here.
        #
        #    The state test catches the one issuer that difference
        #    actually admits. Configuring an issuer is atomic, so its
        #    state machine has no error state and nothing between
        #    created and deleted -- but a static row whose state write
        #    failed reads as a state of None, which is not deleted, so
        #    it resolves. Such an issuer was never finished being
        #    configured, and the listing does not offer it either.
        #
        #    The read is here rather than inside the shared predicate
        #    because the listing resolves state with one filter on its
        #    iterator, and asking twice would cost it a round trip per
        #    issuer on a path an anonymous caller can reach. What the
        #    predicate decides is the half the two endpoints would
        #    otherwise disagree on in a way nobody would notice: an
        #    issuer configured for workloads only has no client
        #    registration at the provider, is not advertised for login,
        #    and without this would be logged in through regardless.
        if issuer.state.value not in TrustedIssuer.ACTIVE_STATES:
            return _login_refusal(
                f'issuer {issuer.name} is in state {issuer.state.value}',
                fields={'issuer': issuer.name})

        audience = login_audience(issuer.configuration())
        if not audience:
            return _login_refusal(
                f'issuer {issuer.name} is not configured for human login',
                fields={'issuer': issuer.name})

        # 5 and 6. Signature, then audience, issuer and lifetime, in
        #    the one copy of token validation this repository has. The
        #    audience is the issuer's client identifier rather than its
        #    audience column, because an OpenID Connect identity
        #    token's aud is the relying party it was issued for and a
        #    workload's is whatever the workload was told to ask for.
        #    One column cannot hold both, so there are two doors: a
        #    workload's token is refused here and a person's is refused
        #    at the exchange, unless an operator has deliberately made
        #    the two columns equal, which is their business.
        try:
            claims = federation.validate_token(
                token, issuer, audience=audience)
        except exceptions.JWKSTrustAnchorUnusable as e:
            # Ours, not theirs. FEDERATION_JWKS_CA_BUNDLE points at a
            # file sf-api cannot load, so the token was never examined
            # and calling it rejected would be a lie which sends the
            # person to their identity provider over our
            # misconfiguration.
            LOG.with_fields({'issuer': issuer.name}).error(
                f'Login is misconfigured: {e}')
            return sf_api.error(503, 'login is unavailable, please retry',
                                suppress_traceback=True)
        except exceptions.TokenValidationFailed as e:
            return _login_refusal(str(e), fields={'issuer': issuer.name})

        # 7. Every rule this issuer's tokens can satisfy, read in two
        #    queries rather than two per rule. The accessor joins each
        #    rule's policy and pushes the issuer filter into SQL; the
        #    state filter is one bulk question for the whole set. The
        #    per-rule shape of both was measured and removed elsewhere,
        #    and it would be worse here: this is an unauthenticated
        #    path, so a per-rule read is work an anonymous caller
        #    multiplies by however many rules the cluster holds.
        #
        #    Deliberately after validation. A caller holding no valid
        #    token cannot use this endpoint to make the cluster read
        #    its rule set.
        rules = rules_with_attributes(issuer=issuer.name)

        actionable = mariadb.get_objects_by_state(
            ObjectType.MAPPING_RULE, sorted(MappingRule.ACTIVE_STATES))
        if actionable is None:
            # None means the query failed and [] means no rule is in an
            # actionable state, and nothing here may confuse the two.
            # Reading a failure as an empty answer mints nothing, which
            # is safe; reading it as "do not filter by state" would
            # mint from soft deleted rules, and a mapping rule's only
            # delete is a soft one -- so that is an authorisation
            # bypass rather than a stale answer. Refused outright,
            # because this cannot be decided without the answer and
            # both of the available guesses authorise something.
            LOG.with_fields({'issuer': issuer.name}).error(
                'Could not read mapping rule states, refusing login')
            return sf_api.error(503, 'login is unavailable, please retry',
                                suppress_traceback=True)
        actionable_uuids = set(actionable)

        rules = [(rule, policy) for rule, policy in rules
                 if str(rule.uuid) in actionable_uuids]

        # 8. Which of them does this identity satisfy? Claim matching
        #    is federation's, exact and ungloblike, and a rule which
        #    cannot grant anything is skipped and counted there rather
        #    than refusing a login the cluster's other rules would have
        #    granted.
        #
        #    Each skip is already logged where it is decided, with the
        #    uuid of the rule that caused it, which is what an operator
        #    needs to go and fix one. Logging the count again here
        #    would write a second line about the same rules on every
        #    login for as long as one stays damaged, and say less. The
        #    count is still carried into a refusal below, where it
        #    explains an answer rather than repeating a warning.
        matches, skipped = federation.matching_rules(
            claims, issuer.name, rules)

        # 9. No match is a refusal, not a 200 carrying an empty list. A
        #    client receiving an empty set would have to treat "you are
        #    authenticated and entitled to nothing" as a state of its
        #    own, and it cannot tell that from "this cluster has not
        #    finished being configured".
        if not matches:
            return _login_refusal(
                f'no rule for issuer {issuer.name} matches this identity',
                fields={'issuer': issuer.name, 'skipped': skipped})

        # 10. The cap, which refuses the whole login rather than
        #     truncating the set. A person cannot tell a short set from
        #     a complete one, and would discover the difference as a
        #     permission denied in whichever namespace fell off the end.
        #
        #     507 rather than 409, by this API's own taxonomy above
        #     CLAIM_REFUSAL_STATUS: 409 is for a request conflicting
        #     with durable state, where the caller has to change
        #     something before it can succeed, and 507 is for
        #     exhaustion, where no change to the request will help
        #     until something is released. A person who satisfies more
        #     rules than the cap allows can change nothing at all; what
        #     has to change is the cluster's rules or its cap. It is not
        #     transient either, so 503 would be a lie.
        #
        #     The counts and the setting name go to the log, which is
        #     where the operator who can act on them reads. The answer
        #     names neither.
        cap = config.FEDERATION_MAX_LOGIN_CREDENTIALS
        if len(matches) > cap:
            LOG.with_fields({
                'issuer': issuer.name, 'matched': len(matches), 'cap': cap,
                'setting': 'FEDERATION_MAX_LOGIN_CREDENTIALS'
            }).warning('Login refused: more entitlements than the cap allows')
            return sf_api.error(
                507, 'this identity is entitled to more credentials than one '
                     'login may mint')

        # 11. Refuse a replay of this token, once for the whole login
        #     and keyed on the issuer rather than on a rule. Reaching
        #     several namespaces with one identity is the legitimate
        #     pattern the replay table's grain exists for, and a login
        #     is that pattern performed in a single request -- so
        #     claiming the pairs one at a time would make a retry after
        #     a partial failure answer with whichever credentials the
        #     first attempt had not taken, with nothing in the answer
        #     to say it was short. One claim makes the retry a clean
        #     refusal.
        #
        #     Last gate before minting, which is what makes it
        #     effective: two concurrent presentations of one token
        #     cannot both get past this line. Minting is not
        #     transactional, so a failure part way through leaves a
        #     partial set and a spent token -- the same trade the
        #     exchange makes, and the right way round to be wrong,
        #     because the alternative is a window in which one token
        #     mints twice. The person asks their provider for another
        #     token.
        try:
            federation.refuse_replay_for_login(token, claims, issuer)
        except exceptions.TokenReplayed as e:
            return _login_refusal(str(e), fields={'issuer': issuer.name})
        except exceptions.TokenValidationFailed as e:
            return _login_refusal(str(e), fields={'issuer': issuer.name})

        # 12. Mint. One key per matching rule, each with the scopes and
        #     lifetime that rule grants.
        out = []
        for rule, policy, satisfied in matches:
            namespace_from_db = Namespace.from_db(
                rule.namespace, suppress_failure_audit=True)
            if not namespace_from_db or \
                    namespace_from_db.state.value == dbo.STATE_DELETED:
                # The rule outlived its namespace, which Namespace hard
                # delete is supposed to prevent. Skipped rather than
                # refusing the login, for the reason a rule which can
                # grant nothing is skipped: one broken rule must not
                # cost a person the credentials the cluster's other
                # rules would have granted them.
                LOG.with_fields({
                    'rule': str(rule.uuid), 'namespace': rule.namespace
                }).error('Login skipped a rule whose namespace is gone')
                continue

            # The name carries a random discriminator, exactly as the
            # exchange's does, and never the person's identity.
            # NamespaceKey.new() rotates an existing key of the same
            # name -- new hash, new nonce, same uuid -- so a name
            # derived from the subject would mean that logging in on a
            # laptop invalidated the credential a session on a
            # workstation was still using. The discriminator is what
            # makes a second login additive. Who logged in is recorded
            # in provenance, which an administrator reads, rather than
            # in the name, which everyone who can list the namespace's
            # keys can see.
            key_name = '%s-%s' % (
                policy.key_name_prefix, sf_random.random_id()[:8])
            secret = credentials.generate()
            expiry = time.time() + policy.key_ttl

            minted = NamespaceKey.new(
                rule.namespace, key_name, secret,
                expiry=expiry,
                scopes=list(policy.scopes),
                provenance={
                    # 'login' rather than 'federated', so that an
                    # operator can tell a person's credential from a
                    # workload's without reading the rest of it.
                    'source': 'login',
                    'rule': str(rule.uuid),
                    'rule_name': rule.name,
                    'issuer': issuer.name,
                    # The claims which were actually satisfied, not the
                    # rule's matchers: an audit should describe the
                    # grant as it was made, not as the rule reads today.
                    'claims': satisfied,
                    'jti': claims.get('jti'),
                    'sub': claims.get('sub')
                })

            # A key in system gets its own wording, because the audit
            # log is where an administrative credential has to be
            # legible as one. A mapping rule in system is a standing
            # offer of administrative credentials to whoever satisfies
            # its claims, which turns a group membership at an identity
            # provider into cluster administration. That is a thing an
            # administrator deliberately wrote and this endpoint does
            # not second guess it -- there is no allow list of
            # namespaces here and no special case keyed on a name,
            # because the authorisation decision belongs entirely to
            # the rules. So it is made loud rather than forbidden.
            if rule.namespace == 'system':
                key_event = 'administrative key minted by human login'
                namespace_event = 'human login minted an administrative key'
            else:
                key_event = 'key minted by human login'
                namespace_event = 'human login minted a key'

            minted.add_event(
                EVENT_TYPE_AUDIT, key_event,
                extra={'rule': str(rule.uuid), 'issuer': issuer.name,
                       'claims': satisfied, 'scopes': list(policy.scopes)})
            namespace_from_db.add_event(
                EVENT_TYPE_AUDIT, namespace_event,
                extra={'key_name': key_name, 'rule': rule.name,
                       'issuer': issuer.name, 'claims': satisfied})

            # Each secret is returned here and never again: nothing
            # stores it, only its hash. The expiry and the
            # scopes travel with it because a client cannot cache a
            # credential set without them and there is no read which
            # serves them; disclosing them costs nothing, since the
            # caller has just been handed the secret they describe.
            out.append({
                'namespace': rule.namespace,
                'key_name': key_name,
                'key': secret,
                'expiry': expiry,
                'scopes': list(policy.scopes)
            })

        if not out:
            # Every match named a namespace which has gone. An empty
            # set is not an answer a client can use, for the reason a
            # login which matched nothing is refused rather than
            # answered with one.
            return _login_refusal(
                f'every rule matching this identity from issuer '
                f'{issuer.name} names a namespace which is gone',
                fields={'issuer': issuer.name})

        LOG.with_fields({
            'issuer': issuer.name, 'minted': len(out), 'skipped': skipped
        }).info('Human login minted a credential set')

        return out
