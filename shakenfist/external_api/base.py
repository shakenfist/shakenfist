import copy
import functools
import json
import math
import re
import sys
import time
import traceback
from typing import Any
from typing import Callable
from typing import NoReturn
from typing import Optional

import flask
import flask_restful
from flask_jwt_extended import get_jwt
from flask_jwt_extended import unset_jwt_cookies
from flask_jwt_extended import verify_jwt_in_request
from flask_jwt_extended.exceptions import CSRFError
from flask_jwt_extended.exceptions import FreshTokenRequired
from flask_jwt_extended.exceptions import InvalidHeaderError
from flask_jwt_extended.exceptions import JWTDecodeError
from flask_jwt_extended.exceptions import NoAuthorizationError
from flask_jwt_extended.exceptions import RevokedTokenError
from flask_jwt_extended.exceptions import WrongTokenError
from jwt.exceptions import PyJWTError
from jwt.exceptions import DecodeError
from jwt.exceptions import ExpiredSignatureError
import marshmallow
import requests
from webargs.flaskparser import parser as webargs_parser
from webargs.flaskparser import use_kwargs
from werkzeug.exceptions import HTTPException
from shakenfist_utilities import api as sf_api  # noreorder
from shakenfist_utilities import logs  # noreorder

from shakenfist import baseobject
from shakenfist import constants
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.network import network
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.daemons import daemon
from shakenfist.external_api import scopes as api_scopes
from shakenfist.external_api import validation
from shakenfist.instance import Instance
from shakenfist.namespace import get_api_token
from shakenfist.node import Node
from shakenfist.namespace import Namespace
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.schema.agentoperation_dependency import agent_dependency
from shakenfist.schema.object_types import ObjectType
from shakenfist.upload import Upload
from shakenfist.util.access_tokens import identity_from_request
from shakenfist.util.access_tokens import parse_jwt_identity
from shakenfist.util.access_tokens import request_namespace
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general
from shakenfist.util import network as util_network


LOG, _ = logs.setup(__name__)
daemon.set_log_level(LOG, 'api')


# Unauthenticated paths hit by load balancer / orchestrator health probes.
# These short-circuit audit logging and the per-request summary line
# entirely, so that frequent probes do not swamp the logs or write a row
# per probe into the events table. Kept here (rather than in app.py)
# because base.py is imported by app.py, avoiding a circular import
# while letting both modules share the single tuple.
HEALTH_PROBE_PATHS = ('/', '/livez', '/readyz', '/healthz')

# Where log_request stashes the identity it decoded from the presented
# JWT, so app.py's per-request summary line can name the caller without
# decoding the token a second time. A request which never reached
# log_request -- a 404, or a refusal from a before_request hook -- has
# no entry, and the summary says so rather than guessing.
REQUEST_IDENTITY = 'sf_request_identity'

REDACTED_BODY = '...body not logged as this route handles credentials...'

# What a validation finding's parameter name is replaced with on a
# credential-carrying route. The name is client supplied, so a buggy
# caller can put secret-bearing material in a key position; the reason
# code is what a reader of either the log or the namespace's events
# actually needs. app.py's log_validation_findings and
# _record_refused_token_use below both use it, so the two records of
# one refusal cannot disagree about what is safe to say.
REDACTED_PARAMETER = '*****'


# Request and response bodies are logged verbatim by app.py, and the
# parsed body is logged again as kwargs by log_request below. That is
# useful for debugging and unacceptable for the routes which carry
# credentials: POST /auth is sent a plaintext namespace key and answers
# with a JWT, the key management routes are sent key secrets, and
# POST /auth/federated is sent a third party identity token which is a
# bearer credential until it expires. Every such route lives under
# /auth, so bodies there are not logged at all. Redacting by field name
# instead was rejected because "key" means a metadata key name on most
# endpoints and a secret on only a few, so the check would have to know
# which route it was on anyway -- and would silently start leaking the
# day somebody adds a route it had not heard of, which is exactly how
# the federated exchange came to log its tokens.
#
# The URL is still logged, so an audit reader keeps the namespace and
# the key name. Only the credential itself is lost. Kept here alongside
# HEALTH_PROBE_PATHS so app.py and base.py cannot disagree about which
# routes are sensitive.
def handles_credentials():
    path = flask.request.path
    return path == '/auth' or path.startswith('/auth/')


# BaseClusterOperation.defer()'s default re-examination delay is 15.0
# seconds (shakenfist/operations/baseoperation.py:674-678), so a client
# told to wait this long is waiting exactly as long as the server
# itself waits before looking at deferred work again -- the two were
# chosen to match. They are two literals, not one definition: nothing imports
# the other, so test_capacity_error.py asserts defer()'s default
# directly and a divergence fails there rather than quietly making
# this comment untrue.
#
# A node's cpu_measured metric was measured falling 5.3-5.6 s after a
# domain is destroyed, so 15 s clears that path with roughly three times
# margin. See
# docs/plans/PLAN-transient-capacity-refusals-phase-04-retry-after.md.
TRANSIENT_RETRY_AFTER_SECONDS = 15


# The ``Retry-After`` header as a response declaration carries it, in
# the form swagger_helper() takes: (name, type token, description).
#
# Here rather than beside each endpoint that declares it, and spelling
# the number from the constant above rather than writing 15 into the
# prose, because this module is also where the header is *set* --
# retryable_error() below is the only site in the API layer that sets
# it. One fact, one place: the published specification cannot say a
# different number from the one the server sends.
#
# Neither header is always present, and OpenAPI 2.0 has no way to say
# "sometimes": a header object is published per status code, so the
# condition is in the description where a reader will see it.
# swagger_helper() publishes the 503 form on every operation, because
# handle_database_unavailable and handle_nodelock_unavailable can
# answer from any of them; but a 503 from an unreachable peer node or from
# a misconfiguration no wait clears carries no Retry-After, and a
# client cannot tell those apart from the others by status code. (A
# claim refusal which says "please retry" does carry it; see
# CLAIM_REFUSAL_RETRYABLE in external_api/auth.py.) The 507 form carries
# it only when the refusal is transient.
RETRY_AFTER_HEADER = (
    'Retry-After', 'unsignedinteger',
    'How many seconds to wait before retrying this request, fixed at '
    '%d. Present when the refusal is one a wait clears: the database '
    'tier or the lock service on the node handling this request could '
    'not be reached, or the endpoint-specific cause described above '
    'says it is retryable. Other 503s -- an unreachable peer node, a '
    'misconfiguration -- carry no Retry-After. A claim refusal carries '
    'one when it is a 503 or a transient 507, and not when it is a 409 '
    'or a 404.'
    % TRANSIENT_RETRY_AFTER_SECONDS)

TRANSIENT_RETRY_AFTER_HEADER = (
    'Retry-After', 'unsignedinteger',
    'How many seconds to wait before retrying this request, fixed at '
    '%d. Present only when the body says `transient` is true; a refusal '
    'no wait can clear carries no Retry-After at all.'
    % TRANSIENT_RETRY_AFTER_SECONDS)

# The 503 swagger_helper() publishes on every operation, as (httpcode,
# description, extras) -- a response declaration without its sample.
#
# Unconditional, because handle_database_unavailable and
# handle_nodelock_unavailable are in Resource.method_decorators and
# answer before any handler runs, whatever the endpoint and whatever its
# authentication. This used to be declared on the handful of endpoints
# which had something endpoint-specific to say about a 503, which left
# every other operation publishing no 503 at all and the header on none
# of them (issue 5030). An endpoint with something of its own to say
# still declares it; its words lead and this follows, so neither has to
# restate the header. A module constant rather than a literal inside
# swagger_helper() so that test_response_headers.py can read the
# declaration that publishes retryable_error()'s header everywhere.
GENERIC_503 = (
    503,
    'The database tier, or the lock service on the node handling this '
    'request, could not be reached. Either is retryable, and the '
    'response says how long to wait in its `Retry-After` header.',
    {'headers': [RETRY_AFTER_HEADER]})


def retryable_error(httpcode: int, message: str) -> flask.Response:
    """An error which tells the client it is worth coming back, and when.

    One header-setting site for the whole API layer. Every refusal a
    wait can clear -- a transient capacity 507, a database outage, a
    nodelock daemon restarting -- answers with the same fixed
    ``Retry-After``, because the server has no release horizon to
    compute a per-response figure from (D31 of
    ``docs/plans/PLAN-transient-capacity-refusals-phase-04-retry-after.md``).
    It is a floor on when a client should ask again, not a promise that
    the condition will have cleared by then.

    Centralised because it was not: the two create-path 503s set the
    header by hand while ``handle_database_unavailable`` -- which
    answers the same condition for every other endpoint in the API --
    did not, so one database outage produced two different contracts
    depending on which handler the request reached (issue 5030).
    """
    resp = sf_api.error(httpcode, message, suppress_traceback=True)
    resp.headers['Retry-After'] = str(TRANSIENT_RETRY_AFTER_SECONDS)
    return resp


# The capacity refusal vocabulary, re-exported from shakenfist.constants
# where it is defined, because this module is where callers (and this
# repository's own handlers, as api_base.<name>) already look for it.
#
# The two stage sets moved there when the preflight abort began
# publishing the same classification on the instance it refuses (issue
# 4568): shakenfist/instance.py cannot import the API layer, and a
# second copy of the classification is how the API and the instance come
# to disagree about one refusal. Anybody adding a stage, or moving one
# between the sets, edits constants.py and not here. The claim and held
# stages are what that looks like in practice: both are in neither set,
# because neither a refusal against the quota a namespace declared for
# itself nor one against room another claim has booked is a refusal a
# wait clears, and that reasoning lives beside their definitions there
# rather than at this re-export.
CAPACITY_GUARD_STAGE = constants.CAPACITY_GUARD_STAGE
CAPACITY_CLAIM_STAGE = constants.CAPACITY_CLAIM_STAGE
CAPACITY_HELD_STAGE = constants.CAPACITY_HELD_STAGE
TRANSIENT_CAPACITY_STAGES = constants.TRANSIENT_CAPACITY_STAGES
PERMANENT_CAPACITY_STAGES = constants.PERMANENT_CAPACITY_STAGES


# The figures a published dimension entry carries, in the order it
# carries them. A superset of what any one refusal sentence needs,
# because the sentences differ and the entry does not: a cluster or
# claim guard tells an operator what was asked for against what the
# ceiling allows, while a namespace's own ceiling tells a tenant how
# far over it is, and those are different readers. A client parsing
# two capacity refusals should still be parsing one shape.
#
# Each figure is copied only where the detail dict has it, rather than
# defaulted. A reply from an sf-database predating the shortfall wire
# field carries none at all, and zero is not an honest stand-in: it is
# a value the field can really take, so a defaulted zero would say a
# dimension is over by nothing where the truth is that nobody said.
#
# Everything else a denial detail carries is left out on purpose.
# Whether the comparison charged the request, how much of a node's
# usage a holder has booked, and the two demand terms all describe how
# the guard decided; a refusal body describes what to do about it.
PUBLISHED_DIMENSION_FIELDS = ('limit', 'used', 'requested', 'shortfall')


def published_capacity_dimensions(
        dimensions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The per-dimension entries a capacity refusal publishes.

    One builder for every capacity refusal in the API. Two reasons, and
    the second is the load-bearing one.

    The shape, first: a client reading the claim ceiling's refusal and
    the cluster guard's refusal is reading the same entry, so it needs
    one parser rather than one per status code.

    Then the rule about which dimensions are reportable, which has one
    home here instead of one per response. Only the dimensions which
    actually failed, when the reply says which; the whole set
    otherwise, because a refusal with no exceeded dimension means the
    read-back taken after the rollback could not reconstruct which one
    it was, and reporting nothing at all would be worse. An empty list
    in gives an empty list out, which is its own answer -- "no detail
    reported", never "nothing was over".

    Each response's sentence is then rendered from what this returns
    rather than from the reply it came from. That is the point of
    building it in one place: a sentence cannot name a dimension the
    body omits, nor omit one the body names, so a human and a client
    cannot come to read the same refusal differently.
    """
    reported = [d for d in dimensions if d.get('exceeded')] or list(dimensions)

    entries: list[dict[str, Any]] = []
    for detail in reported:
        entry: dict[str, Any] = {'dimension': detail['dimension']}
        for field in PUBLISHED_DIMENSION_FIELDS:
            if field in detail:
                entry[field] = detail[field]
        entries.append(entry)
    return entries


# The stage a node's own capacity guard refuses at, spelled once because
# two tiers produce it and one classifier reads both: a placement walk
# reports it per candidate as a denial's ``failing_stage``, and a shape
# hold booking's per-node UPDATE raises it as the stage it was denied
# at. The other stages a walk can carry -- the cluster's unclaimed room,
# a claim's own ceiling, a booking which had gone -- are named where
# they are produced, because only this one has to mean the same thing
# in both places.
NODE_DENIAL_STAGE = 'node'


def _held_only_dimensions(dimensions: list[dict[str, Any]]) -> bool:
    """Whether booked room alone is what made one node refuse.

    The node guard charges room a claim has booked on the node
    alongside room an instance is occupying, and the denial detail
    reports the sum as ``used`` with the booked part again as ``held``,
    so the question can be asked of the numbers rather than guessed at.
    Two things have to be true of the same denial:

    * nothing was genuinely short. With the booked part taken back out,
      every dimension would have been inside its limit:
      ``used - held + requested <= limit``.
    * something was nevertheless refused. At least one dimension is over
      with the booked part left in: ``limit < used + requested``.

    A dimension carrying no ``held`` figure at all cannot be explained
    by booked room, so one of those flagged ``exceeded`` is enough to
    answer no. The demand clause is the everyday case -- a node refused
    on demand was refused by its own measured load and a feedforward
    estimate, which a booking has nothing to do with -- and a reply from
    an sf-database predating the held wire field is the other, where
    absent means "not reported" and never "nothing booked". Reading an
    absent field as zero there would turn every ordinary full node into
    a booked one.

    A denial reporting no dimensions answers no as well, by the second
    test finding nothing over. That detail is read back after the
    guard's transaction has rolled back and the read is allowed to fail,
    because the denial itself is already decided -- so an empty list
    means the numbers are unknown, and unknown is not evidence that a
    booking refused anything.

    These are the figures as the guard reported them, not the figures a
    refusal publishes: ``held`` and ``exceeded`` are both deliberately
    absent from the published entry, so a caller handing this function
    published_capacity_dimensions()'s output would be asking the
    question of numbers which cannot answer it.
    """
    for dimension in dimensions:
        if 'held' not in dimension:
            if dimension['exceeded']:
                return False
            continue
        if (dimension['used'] - dimension['held'] + dimension['requested']
                > dimension['limit']):
            return False

    return any(
        dimension['limit'] < dimension['used'] + dimension['requested']
        for dimension in dimensions if 'held' in dimension)


def held_only_walk(
        walk: list[tuple[Optional[str], list[dict[str, Any]]]]) -> bool:
    """Whether booked room alone refused every candidate in a walk.

    A node can refuse while standing well inside the room its instances
    are using, because the guard charges room a capacity claim has
    booked on it too. That is a different fact from a full cluster and a
    client acts on it differently: no delete anywhere returns the room,
    because nothing is using it, and no wait returns it either, because
    a booking stands until its holder spends or releases it. So the
    refusal is published against booked room and is not a transient one.

    ``walk`` is one ``(stage, dimensions)`` pair per candidate the
    refused walk visited, which is the set of fields the question needs
    and nothing else. Two tiers produce such a walk in two different
    record shapes -- a placement denial keyed by node, and a booking's
    reply describing the single node whose UPDATE matched no row -- and
    each normalises to these pairs at its own edge. The decision itself
    has one home, here, because the alternative is two publishers of one
    verdict and a disagreement between them is invisible until a client
    retries something it should not.

    "Every candidate, or none", and the mixtures are why. One genuinely
    full node in the walk means the cluster had no room for this
    request, which a delete elsewhere can clear, and reporting that as
    merely booked would send an operator hunting for a holder who is not
    the problem while telling the client not to retry something a
    teardown would have fixed in seconds. Being wrong in that direction
    is worse than being wrong in the other, so a mixture stays at the
    guard stage.

    A stage which is not the node guard's answers no, and that is how a
    booking which had gone is answered as well as a cluster or claim
    refusal. A request which named a booking that was released before
    the admission ran is denied at the database tier's own hold stage:
    nothing was measured, no dimension is reported, and the next thing
    to try is the same node with no booking. A retry really can clear
    that, so a walk carrying one is not a walk booked room refused.

    An empty walk answers no: nothing refused anywhere, so nothing was
    refused by booked room.

    The home is this module, which every endpoint module imports and
    nothing below the API layer does -- the same reason the published
    dimension builder above lives here. A classifier the database tier
    could reach would be a classifier the database tier could be asked
    to apply, and a verdict decided in two tiers is the drift this one
    function exists to prevent. What each caller does with the answer
    stays with the caller: both publish the held stage for a yes and the
    guard stage for a no, and the transience follows from the stage, but
    only the create has an instance to record the same stage against.
    """
    if not walk:
        return False
    for stage, dimensions in walk:
        if stage != NODE_DENIAL_STAGE:
            return False
        if not _held_only_dimensions(dimensions):
            return False
    return True


def capacity_error(
        message: str, stage: str,
        extra: Optional[dict[str, Any]] = None) -> flask.Response:
    """A 507 which says whether it is worth trying again, and when.

    ``sf_api.error()`` (``shakenfist_utilities.api.error``) is a
    third-party function pinned at ``pyproject.toml:38``
    (``shakenfist-utilities==0.8.8``): it builds and returns a bare
    ``flask.Response`` carrying ``{'error': ..., 'status': ...}``.
    Adding fields there would mean lifting that pin so every one of the
    305 other ``sf_api.error()`` call sites in this repository gained a
    field that only ever means something for a capacity refusal. Per
    D28 of
    ``docs/plans/PLAN-transient-capacity-refusals-phase-04-retry-after.md``
    this helper instead mutates the response object it gets back: it
    replaces the body wholesale with a superset of the same shape
    (``error``, ``status``) plus ``stage`` and ``transient``, and, for a
    transient refusal only, sets the ``Retry-After`` header fixed at
    ``TRANSIENT_RETRY_AFTER_SECONDS`` (D31 -- the server has no
    pending-release horizon to compute one from).

    The stage is the sole discriminator. A caller hands in where the
    refusal happened and ``constants.capacity_refusal_is_transient()``
    decides what that means, because the alternative -- a
    ``transient=`` argument at each call site -- puts the
    classification somewhere it can be got wrong once per caller. That
    helper is also what a preflight abort publishes on the instance
    (issue 4568), so the API and the instance record cannot disagree
    about whether a refusal is worth waiting out.

    The cost of re-serialising is that the body is now assembled in two
    places -- here, and inside ``shakenfist_utilities`` -- so an upgrade
    that renames or restructures ``error``/``status`` would leave this
    507 the only error response in the API with the old shape. This
    module's unit test asserts ``sf_api.error()``'s own body by
    equality for exactly that reason.

    This does not contradict ``PLAN-api-input-validation``'s D4
    (``PLAN-api-input-validation-phase-00-decisions.md``), which keeps
    the ``{'error': ..., 'status': ...}`` shape and rejects "a
    structured field-keyed body" for *validation* failures -- one keyed
    by request *field name*. D4 says nothing about a status-specific
    field on a ``507``, and ``stage``/``transient`` are not keyed by
    request field; like ``status``, they describe the refusal itself,
    not which request parameter caused it.

    ``extra`` carries fields only the refusing endpoint can know about,
    for the one case where a refusal is about more than where the walk
    stopped: a create which named a capacity hold says so and says the
    hold still stands, which no stage can express. They are merged
    under the four fields this function owns rather than over them, so a
    caller cannot shadow the body's shape or contradict the
    classification with a key of its own -- the stage stays the sole
    discriminator even for a caller handing in a ``transient`` of its
    own by mistake.
    """
    transient = constants.capacity_refusal_is_transient(stage)

    if transient:
        resp = retryable_error(507, message)
    else:
        resp = sf_api.error(507, message, suppress_traceback=True)
    body: dict[str, Any] = dict(extra or {})
    body.update({
        'error': message,
        'status': 507,
        'stage': stage,
        'transient': transient,
    })
    resp.set_data(json.dumps(body))
    return resp


def claim_capacity_error(
        claim_uuid: str,
        dimensions: list[dict[str, Any]]) -> flask.Response:
    """A 403 for a namespace which has used the capacity it claimed.

    Every other capacity refusal is a 507 -- the cluster cannot serve
    the request. This one is a 403, because the cluster could: the
    ceiling the namespace declared for itself is what refused, so the
    remedy belongs to whoever owns the claim rather than to whoever runs
    the cluster, and a client which read a 507 here would wait for
    capacity that is already free.

    The body is assembled by mutating ``sf_api.error()``'s response for
    the reason ``capacity_error()`` above sets out at length: that
    function is third-party and pinned, fields cannot be passed into it,
    and adding them there would give its 300-odd other call sites keys
    that only ever mean something for a capacity refusal. So this body
    is a superset of the same shape -- ``error`` and ``status``, plus the
    ``stage`` and ``transient`` the 507 publishes, plus ``claim`` and
    ``dimensions``.

    ``transient`` is read through ``capacity_refusal_is_transient()``
    rather than written as False here, for the reason the stage is the
    sole discriminator everywhere else: one classification with one
    home, which the instance's own refusal record reads too. The claim
    stage is in neither classified set, so the answer is False, and
    there is no ``Retry-After`` to go with it -- the whole point of the
    classification is that this refusal has no wait to recommend.

    ``dimensions`` may be empty, and empty is meaningful rather than
    missing. The uuid comes from the row the guarded UPDATE named, while
    the per-dimension numbers come from a read taken after that
    transaction rolled back: a claim deleted or replaced in between
    leaves a uuid with no figures behind it. So the figures are
    optional, and where they are absent the message says which claim
    refused and recommends nothing -- telling an operator to grow a
    claim by four vCPUs is worse than saying nothing at all when the
    claim is already gone. A read-back which returned figures but no
    dimension over its limit -- a sibling delete between the refusal
    and the read is enough -- is the same situation one step along:
    the dimensions are named, because the figures are worth having,
    and no shortfall is quoted for them.

    The message is composed here rather than passed in, unlike
    ``capacity_error()``'s: it is derived from the same two inputs as
    the body, so the sentence a human reads and the fields a client
    parses cannot come to disagree about what was over, and the rule
    about recommending nothing has one place to be enforced.
    """
    # Which dimensions reach a caller, and in what shape, is
    # published_capacity_dimensions()'s decision rather than this
    # function's -- one rule for every capacity refusal in the API, so
    # that two of them cannot come to disagree about what is reportable.
    reported = published_capacity_dimensions(dimensions)

    # The sentence is rendered from the published entries, so it names
    # exactly the dimensions the body does.
    #
    # A shortfall is quoted per dimension where there is an honest
    # number to quote. There may not be, in two ways: a reply from an
    # sf-database predating the field carries no shortfall at all, and
    # the read-back after the rollback may show a dimension inside its
    # limit -- a sibling delete in between is enough -- which is a
    # dimension the builder reports because something refused and
    # nothing says what, not one to recommend growing by zero. The
    # dimension name alone is still worth saying in both cases.
    over = ', '.join(
        '%s by %g' % (d['dimension'], d['shortfall'])
        if d.get('shortfall') else str(d['dimension'])
        for d in reported)

    # The uuid is the thing an operator grows, so it leads the sentence
    # when there is one. There may not be: a claim-stage denial whose
    # uuid did not survive the rollback is still a claim refusal, and
    # still must not be published as a 507 a client would retry.
    named = ('namespace capacity claim %s' % claim_uuid if claim_uuid
             else 'the capacity claim for this namespace')

    if over:
        message = (
            '%s cannot admit this instance: it is over on %s. Grow the '
            'claim or delete instances in this namespace.' % (named, over))
    else:
        message = (
            '%s refused this instance. The claim could not be read back '
            'after the refusal, so what it is over by is not reported.'
            % named)

    transient = constants.capacity_refusal_is_transient(CAPACITY_CLAIM_STAGE)
    resp = sf_api.error(403, message, suppress_traceback=True)
    resp.set_data(json.dumps({
        'error': message,
        'status': 403,
        'stage': CAPACITY_CLAIM_STAGE,
        'transient': transient,
        'claim': claim_uuid,
        'dimensions': reported,
    }))
    return resp


# The parameter locations OpenAPI 2.0 defines. swagger_helper()
# rejects anything else, so a mistyped location is an import-time
# failure rather than a declaration silently ignored by the docs
# generator and wrong in the published API.
SWAGGER_PARAMETER_LOCATIONS = frozenset(
    ['query', 'header', 'path', 'formData', 'body'])


# The name an endpoint uses to declare that it consumes the raw
# request body rather than a named parameter, as
# ``(RAW_BODY_PARAMETER, 'body', 'binary', ...)``. It never appears
# in a handler signature -- the handler reads flask.request directly
# -- so schema compilation and the declaration audit both skip it.
# OpenAPI 2.0 permits at most one body parameter and conventionally
# names it 'body'.
RAW_BODY_PARAMETER = 'body'


# The shipped client serialises every request -- including GETs -- to a
# JSON body and never builds a query string, but webargs binds each
# schema to a single request location, so a schema bound to 'query'
# silently discards body-supplied values (issue 3629: the schema's
# load_default overwrote the body value log_request had merged into
# kwargs). This loader accepts a parameter from either place, named
# after webargs' built-in 'json_or_form'. Per decision D6 of
# docs/plans/PLAN-api-input-validation.md the JSON body is authoritative
# when a key arrives in both. Keys the schema does not name are dropped
# to match the unknown=EXCLUDE default webargs applies to the query
# location; without that, a stray query key would 422 the request. Not
# registered under a ('query', 'json') tuple even though webargs permits
# one: validation failures report as {location: messages} and a tuple
# key turns the 422 into a 500 when flask_restful JSON-serialises it.
# declarations.py derives a schema bound here as query parameters, so
# the published declarations stay 'query'.
@webargs_parser.location_loader('json_or_query')
def _load_json_or_query(req, schema):
    data = req.args.to_dict()
    json_body = req.get_json(force=True, silent=True)
    if isinstance(json_body, dict):
        data.update(json_body)
    return {key: value for key, value in data.items() if key in schema.fields}


@webargs_parser.error_handler
def _webargs_error(error, req, schema, *, error_status_code, error_headers):
    """Answer a webargs parse failure in this API's error shape.

    webargs' default handler aborts 422 carrying its own
    {"json": {"field": ["message"]}} body -- but no client ever saw
    that. Nothing registered a handler before this one, and the abort's
    HTTPException was swallowed by suppress_exceptions_to_client's bare
    except Exception, so the four @use_kwargs sites answered a bad
    query parameter with a 500, a 'Server error' log line and an
    exception record on disk. This handler and the HTTPException
    carve-out in suppress_exceptions_to_client are the two halves of
    the fix: the abort below only reaches a client because that
    carve-out returns the response it carries.

    Decision D4 fixes the status and the shape without changing what
    is rejected -- every request webargs refused before is still
    refused, and one it accepted is still accepted.
    """
    # error.messages is keyed by location, then by field. The location
    # is not useful to a caller, and for the custom json_or_query
    # loader it would name a location no caller can address.
    parameters = []
    for by_field in error.messages.values():
        if isinstance(by_field, dict):
            for field, messages in by_field.items():
                detail = ('; '.join(messages)
                          if isinstance(messages, list) else str(messages))
                parameters.append('%s: %s' % (field, detail))
    flask.abort(sf_api.error(
        400, parameters[0] if parameters else 'invalid request parameter'))


def caller_has_admin_rights():
    """May this request's token administer the cluster?

    The one definition of that question. caller_is_admin below guards a
    whole method with it, and an endpoint which answers every caller
    but *says more* to an administrator reads it here rather than
    restating the two tests (coding_rules.md, "Never restate a
    visibility predicate") -- a second copy is how a disclosure
    boundary and the decorator which enforces it come to disagree.

    Being in the system namespace is necessary but not sufficient.
    Without the scope test a key scoped to, say, blob.read but minted
    into system would reach every administrative endpoint -- a scoped
    credential escalating to cluster administration. Legacy unscoped
    keys carry the wildcard and are unaffected, so existing admin
    automation keeps working.
    """
    if request_namespace() != 'system':
        return False
    return api_scopes.satisfies(get_jwt().get('scopes'), api_scopes.ADMIN)


def caller_is_admin(func):
    # Ensure only users in the 'system' namespace can call this method
    def wrapper(*args, **kwargs):
        if not caller_has_admin_rights():
            # Which of the predicate's two tests failed decides what to
            # answer, so it is asked again here. The predicate decides
            # *whether* to refuse; this decides only how to say so.
            if request_namespace() != 'system':
                return sf_api.error(401, 'unauthorized')

            LOG.with_fields({'held': get_jwt().get('scopes')}).info(
                'Administrative request denied: token lacks the admin scope')
            return sf_api.error(
                403, 'token is not scoped for administrative operations')

        return func(*args, **kwargs)
    return wrapper


def caller_scopes():
    """The scopes the requesting token holds, or None for wildcard.

    None means "unrestricted" here, covering both a legacy token with
    no scopes claim and one explicitly carrying the wildcard. Callers
    deriving a new credential's scopes from the caller's should treat
    None as "no restriction to inherit".
    """
    held = get_jwt().get('scopes')
    if held is None or api_scopes.WILDCARD in held:
        return None
    return list(held)


def validate_affinity_document(value):
    """Check an affinity document, or answer 400 saying what is wrong.

    Returns the error response, or None when the document is
    acceptable. The one implementation: the instance create and
    metadata paths validate the affinity they are about to store with
    it, and the placement query validates the affinity it is about to
    ask a question about with it. A second copy is how a query comes to
    answer "that would fit" for a document a create answers 400 to,
    which is worse than either answer on its own -- and a mistyped
    constraint silently dropped is worse again, because the scheduler
    reads a stored document leniently and would place the shape with no
    constraint at all.

    An empty document is accepted here. It means "no affinity", which
    is a legitimate thing for a request to say; the metadata paths
    refuse an empty *value* for any key before they reach this, which
    is a different rule and stays theirs.
    """
    if not isinstance(value, dict):
        return sf_api.error(
            400, 'value for "affinity" key should be a valid JSON dictionary')

    # The binary model is a second value shape under the same key,
    # not a second key, so the two are told apart here by type. A
    # dict whose keys are the four reserved names is the binary
    # form; anything else is read as the weighted form and has to
    # coerce to integers below. A spec mixing the two is refused
    # rather than guessed at, because either guess silently
    # discards half of what the caller asked for.
    binary_keys = set(Instance.AFFINITY_BINARY_KEYS)
    present = set(value.keys())
    if present & binary_keys:
        unknown = present - binary_keys
        if unknown:
            return sf_api.error(
                400,
                'affinity keys %s are not valid alongside the binary '
                'affinity constraints; the weighted and binary forms '
                'cannot be mixed' % sorted(unknown))

        for constraint, tags in value.items():
            if not isinstance(tags, list):
                return sf_api.error(
                    400,
                    'value for affinity constraint "%s" should be a JSON '
                    'list of tags' % constraint)
            for tag in tags:
                # isinstance(True, str) is false, so booleans are
                # already excluded here, unlike in the weighted form.
                if not isinstance(tag, str) or not tag:
                    return sf_api.error(
                        400,
                        'affinity constraint "%s" should contain only '
                        'non-empty tag names' % constraint)
        return None

    for key_type, dv in value.items():
        # isinstance(True, int) is true in Python, so int(True) is 1 and a
        # JSON true would be accepted as a weight of one. Nobody writing
        # true means "weight 1", and the binary affinity model gives it a
        # meaning nobody asked for, so refuse it explicitly.
        if isinstance(dv, bool):
            return sf_api.error(
                400,
                'affinity dictionary values should be integers, not booleans')

        # int() raises TypeError -- not ValueError -- for a list, a dict or
        # None, and OverflowError for infinity. json.loads() accepts the
        # bare Infinity and NaN literals by default, so flask hands them
        # straight through and a bare ValueError handler returns a 500 to
        # the caller. NaN is already covered: int(float('nan')) is a
        # ValueError.
        try:
            int(dv)
        except (TypeError, ValueError, OverflowError):
            return sf_api.error(
                400, 'affinity dictionary values should be integers',
                suppress_traceback=True)

    return None


def resolve_lookup_namespace(body_namespace, kind):
    # Decide which namespace a `*_ref` lookup should be scoped to.
    #
    # Why: `from_db_by_ref(name, namespace='system')` is a documented
    # "search everywhere" mode used for unqualified system lookups. The
    # decorators historically passed `request_namespace()` straight in,
    # which meant a system caller asking for a specific namespace via
    # the request body silently got cross-namespace resolution and
    # could find a same-named object in an unrelated namespace.
    #
    # Returns (lookup_namespace, error_response_or_None). A non-system
    # caller may not query a namespace other than their own — match
    # the 404 posture used by the requires_*_ownership decorators
    # rather than 403 to avoid leaking which namespaces exist.
    caller_ns = request_namespace()
    if body_namespace:
        if caller_ns != 'system' and body_namespace != caller_ns:
            return None, sf_api.error(404, f'{kind} not found')
        return body_namespace, None
    return caller_ns, None


def agent_operation_timing(deadline_seconds, progress_timeout_seconds,
                           progress_capable):
    """Turn an agent operation request's timing parameters into stored values.

    Returns ``((deadline, progress_timeout), None)``, or
    ``(None, <400 response>)`` if the caller sent something which
    cannot be honoured -- the same convention as
    ``resolve_lookup_namespace()`` above.

    Three values are possible for each parameter, and they are not the
    same three:

    * Omitted (``None``, never merely falsy) means the caller expressed
      no intent, so the server default applies. It is applied *here*
      rather than left as SQL NULL, because a deadline runs from the
      moment this request was received and only this node knows when
      that was. A NULL in the database means the row was written by an
      API server which predates deadlines, and the enforcement phase
      anchors those at dispatch time instead.
    * An explicit ``0`` means the caller asked for none. Streaming a
      very large file with no wall-clock deadline but a live progress
      timeout is a first-class use case, so this has to survive the
      API layer as ``0.0`` rather than being folded into "omitted".
    * Anything else is a count of seconds.

    ``progress_capable`` says whether any command in the operation can
    report progress. When it cannot -- the execute endpoint -- an
    omitted progress timeout stores ``0.0``, which is true of the
    operation, rather than a default which could never fire.
    """
    # Both parameters share one operator ceiling. It is what stops a
    # caller parking an instance's single executor slot with an
    # enormous budget, so the 0 sentinels are deliberately not folded
    # into it here: an operation with no budget at all is instead
    # bounded by the same ceiling at enforcement time (see
    # AgentOperation.effective_deadline() and issue #4074), while the
    # sentinel with a live progress timeout keeps meaning what it says.
    deadline, error = _timing_seconds(
        'deadline_seconds', deadline_seconds,
        maximum=config.AGENT_OPERATION_MAX_DEADLINE)
    if error:
        return None, error

    progress_timeout, error = _timing_seconds(
        'progress_timeout_seconds', progress_timeout_seconds,
        maximum=config.AGENT_OPERATION_MAX_DEADLINE)
    if error:
        return None, error

    if deadline is None:
        deadline = time.time() + config.AGENT_OPERATION_DEFAULT_DEADLINE
    elif deadline > 0:
        # A request deadline is relative to now; the stored one is
        # absolute. The explicit zero sentinel is not a duration and
        # must not be shifted onto the clock.
        deadline = time.time() + deadline

    if progress_timeout is None:
        if progress_capable:
            progress_timeout = float(
                config.AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT)
        else:
            progress_timeout = 0.0

    return (deadline, progress_timeout), None


def _timing_seconds(name, value, maximum=None):
    """Validate one timing parameter, returning (seconds_or_None, error).

    None comes back for an omitted parameter and is the caller's
    signal to apply a default. Every rejection is a 400: these are
    durations, and silently reinterpreting one a caller got wrong is
    how a timeout ends up meaning something nobody asked for.

    maximum is the operator ceiling published as the parameter's
    maximum in the API specification, which the rejection here is what
    backs. The 0 sentinel trivially passes it, which is intended --
    what it asks for is decided at enforcement time, not here.
    """
    if value is None:
        return None, None

    # isinstance(True, int) is true in Python, so a bool reaches
    # float() happily and arrives as 1.0. JSON true is not a number of
    # seconds, and accepting it as one second would be worse than
    # refusing it.
    if isinstance(value, bool):
        return None, sf_api.error(
            400, '%s must be a number of seconds, not a boolean' % name)

    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None, sf_api.error(
            400, '%s must be a number of seconds' % name,
            suppress_traceback=True)

    # Neither infinity nor NaN is a duration, and both arrive easily:
    # the JSON string "inf" converts, and json.loads() accepts the
    # bare Infinity and NaN literals by default, so flask hands them
    # straight through. Refuse both here rather than downstream. NaN
    # in particular would slip past a bare "< 0" test, because it
    # fails every comparison including that one, and infinity would
    # produce an infinite absolute deadline -- which has the same
    # effect as the 0 sentinel but does not look like it, and which
    # the DOUBLE column cannot store anyway.
    if not math.isfinite(seconds):
        return None, sf_api.error(
            400, '%s must be a finite number of seconds' % name)

    if seconds < 0:
        return None, sf_api.error(
            400, '%s must not be negative' % name)

    if maximum is not None and seconds > maximum:
        return None, sf_api.error(
            400,
            '%s must not exceed this deployment\'s '
            'AGENT_OPERATION_MAX_DEADLINE of %d seconds' % (name, maximum))

    return seconds, None


# What a caller is told when an edge names an operation they may not
# depend on. One message for all three reasons -- it does not exist, it is
# not an agent operation, or it is in a namespace this caller cannot read --
# because any wording which told those apart would answer "that one exists,
# but not for you", and a caller who cannot read a namespace must not be
# able to enumerate it by submitting edges. The repository's instinct
# elsewhere is a 404 for the same reason; a 400 is right here because the
# caller sent a bad parameter rather than addressed a missing resource, and
# the shared message is what buys back the non-disclosure the 404 would have.
#
# The index is in the message and discloses nothing: it is a position in the
# caller's own request.
DEPENDENCY_REFUSAL = '%s[%d]: no such agent operation'


def _edge_defect(error):
    """One readable line saying why a dependency edge would not build.

    pydantic renders a multi-line report with a documentation URL per
    defect, and a caller reading a JSON error string is served by none of
    it. Only the first defect is reported, because that is how a caller
    fixes them, and only its location and message, which are the parts
    that say something about the request they sent.
    """
    # A TypeError here is the keyword expansion refusing a non-mapping, and
    # its message names this module's constructor
    # ("agent_dependency() argument after ** must be a mapping, not str").
    # That is an internal detail and no help to a caller, so the one thing
    # they need to know is said instead.
    if isinstance(error, TypeError):
        return 'not an object'

    errors = getattr(error, 'errors', None)
    if not callable(errors):
        return str(error)

    try:
        first = errors()[0]
    except (IndexError, KeyError, TypeError):
        return str(error)

    location = '.'.join(str(part) for part in first.get('loc', ()))
    message = first.get('msg', 'invalid')
    if location:
        return '%s: %s' % (location, message)
    return message


# The most dependency edges one list may carry. Each edge costs a
# synchronous object read in the API worker before anything is created, so
# without a bound a four line request body buys ten thousand database reads
# -- the same asymmetry MAX_PLACEMENT_SHAPES exists for, with a round trip
# per entry rather than an in-memory walk. The value matches that constant
# because the trade is the same and a second number would invite a reader to
# look for a reason there isn't one. It bounds each list separately, which is
# what the published maxItems says and what this helper refuses on; the
# refusal is what enforces it, because the compiler does not build a
# validator from maxItems.
MAX_AGENT_DEPENDENCIES = 64


def agent_operation_dependencies(depends_on, runs_after, caller_namespace):
    """Turn an agent operation request's dependency edges into stored values.

    Returns ``((depends_on, runs_after), None)``, or
    ``(None, <400 response>)`` if the caller named an operation they may
    not depend on -- the same convention as ``agent_operation_timing()``
    above, and called in the same place for the same reason: a refused
    request must leave nothing behind but the request log.

    Each returned edge is an ``agent_dependency`` dumped to a dict, so the
    handler stores the shape the schema defines rather than the object the
    caller sent. In particular the stored edge carries ``op_type``, which
    the published parameter does not, so a persisted agent edge reads like
    a persisted cluster one.

    ``caller_namespace`` is the requesting namespace, and an edge may name
    an operation in that namespace or -- for a system caller -- in any
    namespace at all. This is the only moment that is checked: re-checking
    at evaluation time would let a later namespace change break a chain
    already in flight.
    """
    validated = []

    for (name, edges) in (('depends_on', depends_on),
                          ('runs_after', runs_after)):
        # Refused before the loop rather than inside it. The declaration says
        # array, but that is only enforced while request validation is
        # enforcing, and enumerate() of a non-iterable raises TypeError --
        # which, uncaught here, is a 500 for what is a caller's mistake.
        if edges is not None and not isinstance(edges, list):
            return None, sf_api.error(
                400, '%s must be a list of dependencies' % name)

        if edges is not None and len(edges) > MAX_AGENT_DEPENDENCIES:
            return None, sf_api.error(
                400, '%s may not name more than %d dependencies'
                % (name, MAX_AGENT_DEPENDENCIES))

        normalised = []

        for (index, edge) in enumerate(edges or []):
            # A JSON null inside a structured parameter means "not
            # supplied" everywhere else in this API, so an explicit null
            # and an omitted key build the same edge here -- and, for the
            # required op_uuid, earn the same refusal in the same words.
            # Without this the two differ only in pydantic's wording,
            # which is a distinction no caller asked for.
            if isinstance(edge, dict):
                edge = {key: value for (key, value) in edge.items()
                        if value is not None}

            # The published schema already refuses a malformed edge when
            # API validation is enforcing, but that is an operator setting
            # with warn and off positions, so the model is constructed
            # inside a guard rather than trusted. pydantic's
            # ValidationError is a ValueError; a non-mapping edge is the
            # TypeError from the keyword expansion.
            try:
                dependency = agent_dependency(**edge)
            except (TypeError, ValueError) as e:
                return None, sf_api.error(
                    400, '%s[%d] is not a valid dependency: %s'
                    % (name, index, _edge_defect(e)),
                    suppress_traceback=True)

            # The operator ceiling is checked here rather than on the model,
            # because it is a deployment policy value and nothing in
            # shakenfist/schema/ imports config. Every stored edge passes
            # through this helper, and it runs whatever mode request
            # validation is in, so this is the bound's one reliable home. The
            # model refuses a non-finite or negative settle, which are
            # properties of the value rather than of the deployment.
            #
            # The ceiling is the dependency wait budget rather than the
            # timing parameters' one, because a settle delay extends how long
            # an operation may hold the head of its instance's queue. The
            # budget bounds the wait, and the dispatcher adds the declared
            # settle to it once the dependency has been seen to finish, so
            # the hold is at most the budget plus the settle. Capping the
            # settle at the budget is what keeps that at twice the budget
            # instead of at whatever a caller asked for -- and the cost of
            # one caller's settle is paid by every operation queued behind it
            # on that instance, which is why it is refused here, where the
            # caller is still listening, rather than charged to somebody else
            # minutes later.
            if (dependency.settle_seconds is not None
                    and dependency.settle_seconds
                    > config.AGENT_OPERATION_DEPENDENCY_WAIT):
                return None, sf_api.error(
                    400,
                    '%s[%d]: settle_seconds must not exceed this '
                    'deployment\'s AGENT_OPERATION_DEPENDENCY_WAIT of '
                    '%d seconds'
                    % (name, index, config.AGENT_OPERATION_DEPENDENCY_WAIT))

            # Refused on an ordering edge rather than ignored there. A
            # runs_after edge is satisfied by any finished dependency and
            # says nothing about the outcome, so there is no answer this
            # field could have on one -- and a parameter which is quietly
            # dropped is how the gap this field closes went unnoticed for a
            # release (issue #5091). The published object is shared by both
            # lists, so the model cannot make this refusal; this helper
            # knows which list it is walking.
            #
            # A truthiness test, deliberately: an explicit false is what
            # an omitted field already means, so an ordering edge which
            # sends it is not asking about an outcome and is not refused
            # as though it were. The published description used to say
            # any runs_after edge "which carries this" was refused,
            # which was the contract being wrong rather than this test
            # -- see test_an_explicit_false_require_success_is_accepted_
            # anywhere, which pins the accepting half on purpose.
            if name == 'runs_after' and dependency.require_success:
                return None, sf_api.error(
                    400,
                    '%s[%d]: require_success is only meaningful on a '
                    'depends_on edge' % (name, index))

            # suppress_failure_audit because this lookup must not write an
            # event: a refused request creates nothing, and an audit event
            # naming the operation would be written against an object in a
            # namespace the caller may not be able to read, which is the
            # disclosure the shared message below exists to prevent.
            dep = AgentOperation.from_db(
                str(dependency.op_uuid), suppress_failure_audit=True)

            # Three reasons, one answer. The namespace test is
            # namespace_owns(), which is what the instance ownership
            # decorator uses, so the two cannot drift: open-coding it here
            # would be the restatement coding_rules.md forbids, and
            # inverted it would either let any caller name any operation or
            # lock system out of both.
            #
            # One consequence of letting system past this, worth saying
            # out loud because the recipient of it is an ordinary
            # tenant: a system caller may name an operation in any
            # namespace, while the operation being created takes its
            # *instance's* namespace. So a system-created edge can put a
            # foreign namespace's operation uuid, and the coarse outcome
            # in its dependency_failure state, into a view a tenant can
            # read. That is deliberate -- an operator building a chain
            # across tenants has to be able to -- but it is a disclosure
            # a system caller makes on purpose rather than one this
            # check overlooks. The published surface says so too, in
            # the agentdependency section of
            # docs/developer_guide/api_reference/instances.md, because
            # a tenant who can read the field cannot read this comment.
            #
            # The object type test cannot fire today, because from_db() on
            # this class reads the agent operation table and so builds
            # nothing else; it is here so that all three reasons share one
            # refusal if that lookup is ever widened.
            if (not dep
                    or dep.object_type != ObjectType.AGENTOPERATION
                    or not namespace_owns(dep.namespace, caller_namespace)):
                return None, sf_api.error(
                    400, DEPENDENCY_REFUSAL % (name, index))

            normalised.append(dependency.model_dump(mode='json'))

        validated.append(normalised)

    return (validated[0], validated[1]), None


# The keys a declaration's optional sixth element may carry. All three
# are valid Swagger 2.0 parameter keywords and valid JSON Schema, so a
# constraint renders into the published OpenAPI rather than living only
# in code -- which is the property that made the events limit cap
# invisible to callers for years.
CONSTRAINT_KEYS = frozenset(['minimum', 'maximum', 'pattern'])

# The letters ECMA-262 recognises after a backslash in a pattern: the
# assertions and classes (b, B, d, D, s, S, w, W), the control escapes
# (f, n, r, t, v), the numeric and unicode forms (x, u, c) and the
# named-group and unicode-property forms (k, p, P). A digit is a
# backreference and any punctuation character is an identity escape,
# both of which mean the same thing in CPython, so neither is checked.
# Used by _validated_constraints() -- see the comment there for why
# this is a vocabulary rather than a list of Python-only spellings.
ECMA_262_ESCAPE_LETTERS = frozenset('bBdDsSwWfnrtvxuckpP')


# The three structured specs the instance API publishes: a diskspec, a
# networkspec and a videospec (see
# PLAN-api-input-validation-phase-07-structured.md). Each is a complete
# JSON Schema object fragment. swagger_helper() renders one inline into
# the operation's generated body schema and validation._field()
# compiles that *rendered* fragment back into a nested marshmallow
# schema, so the published document and the enforced check are the same
# structure by construction -- the rule ANY_VALUE_FORMAT and _FORMATS
# already impose on the scalar half of this vocabulary.
#
# Module level constants rather than five independent literals because
# a networkspec is declared twice, as a list on POST /instances and as
# a single object on the interface hotplug endpoint, and two copies of
# a shape drift. The array tokens below nest the very same object
# their single form names, so the two cannot say different things.
# There is no `definitions` section and no $ref: a reference would have
# to be taught to the renderer and to the compiler both, for two
# operations which share a shape. Nesting a module level mutable here
# is safe because swagger_helper() deep copies ARGTYPES[token] before
# it renders one -- see the comment at that copy, which is about
# exactly this.
#
# Four rules these fragments follow, each read off a census of the keys
# and values real callers send rather than off the documentation:
#
#  * An enum appears only where the server already refuses a value
#    outside it, or where the narrowing is taken deliberately and
#    written down; each one below names the code it was read off. The
#    two `model` keys deliberately carry none, because both are
#    rendered raw into the libvirt domain XML and so the set which
#    works is the hypervisor's qemu build, not anything this API knows.
#  * Nothing is required except a netdesc's network_uuid, which
#    _netdesc_safety_checks already refuses a netdesc without.
#  * Nothing declares a default. This layer is check only:
#    validate_request() discards the deserialised result and the
#    handler sees the body the caller sent, so a load_default here
#    would look like it filled in a bus or a vdi and would fill in
#    nothing at all. instance.py's defaulting stays the only
#    defaulting.
#  * A property carries a `format` only where the format says something
#    a reader cannot get from the property's description -- 'int64',
#    and the MAC address format which pairs with its pattern. The
#    prose formats the scalar tokens carry ('string', 'boolean') exist
#    because a scalar parameter has nowhere else to put description
#    like text; a property has a description of its own.
#
# Every property is nullable, and that is load bearing rather than
# incidental: the shipped CLI and the shipped ansible collection send
# five of these keys as an explicit JSON null on a normal, working
# request (the census found it) -- a disk's size, bus and type, and a
# netdesc's macaddress and address. validation._field() sets
# allow_none=True on every field it builds at every depth, and
# marshmallow runs no validator on a null, so a pattern or an enum
# below does not fire on one. What this vocabulary has to do about
# nullability is therefore nothing, which is the point of saying so.
DISKSPEC_SCHEMA: dict[str, Any] = {
    'type': 'object',
    # D41. The census read the client, the collection, the CI suites,
    # the documentation and the handler and found no caller sending an
    # undocumented disk key: the two undocumented keys the handler
    # reads, blob_uuid and disk_base, are written by the handler itself
    # and never arrive from outside. What this refuses is the human who
    # typed `-D siz=20`, got a default sized disk, and was told
    # nothing -- the original complaint of issue #936.
    'additionalProperties': False,
    'properties': {
        'size': {
            'type': 'integer',
            'format': 'int64',
            # Zero, not one. A disk with no size, or a null one, means
            # "the size of the base image", and scheduler.py:471,
            # scheduler.py:577, mariadb.disk_spec_virtual_gb and
            # util_image.create_cow each skip it explicitly; a size of
            # 0 is behaviourally identical to that null, so a floor of
            # 1 would refuse something the documentation already shows
            # working (test_ci_capacity_wait.py's sizeless cdrom). A
            # *negative* size is the one which corrupts the capacity
            # ledger, at scheduler.py:473, and is what this bound is
            # for (D45).
            'minimum': 0,
            'description': (
                'The size of the disk in GB. Omit it, or send null, for a '
                'disk the size of its base image.')
        },
        'base': {
            'type': 'string',
            # Typed only, never formatted: the value is prefix
            # dispatched at external_api/instance.py:690 and may be a
            # plain URL, an sf:// blob, upload or snapshot reference, a
            # label: reference or the bare name of an artifact, so no
            # one format describes it. `string` is still the type the
            # value needs: a non-string base reaches
            # util_general.noneish and is an AttributeError, a recorded
            # 500 for a caller's mistake.
            'description': (
                'The base image for this disk: a URL, an sf:// blob, upload '
                'or snapshot reference, a label: reference, or the name of '
                'an artifact. Omit it, or send null, for a blank disk.')
        },
        'bus': {
            'type': 'string',
            # Read off the `bases` dictionary inside
            # instance._get_disk_device (instance.py:92), which raises
            # InstanceBadDiskSpecification for anything else and which
            # external_api/instance.py:686 turns into a 400. So this
            # enum publishes a refusal the server already makes, which
            # is D43's test for publishing one at all. `ide` is absent
            # deliberately: support was removed in v0.7 and
            # external_api/instance.py:825 answers 400 to it, even
            # though usage.md and DISK_BUS's own description still list
            # it -- a documentation bug of its own, and not this
            # fragment's to reconcile.
            'enum': ['sata', 'scsi', 'usb', 'virtio', 'nvme'],
            'description': (
                'The hardware bus to attach this disk to. Omit it, or send '
                'null, for the cluster default (DISK_BUS, normally virtio).')
        },
        'type': {
            'type': 'string',
            # A narrowing, taken deliberately and recorded as one
            # (D50). Only 'cdrom' is special cased -- instance.py:1790
            # for the raw, un-COWed image and instance.py:1869 for the
            # virtio to usb bus swap -- and any other value is handed
            # to libvirt as a device name through libvirt.tmpl's
            # device='...'. So libvirt's `floppy` and `lun` are
            # accepted today and behave as plain disks in every code
            # path we own, which is a silently wrong result rather than
            # a working one. No first party caller sends either: the
            # collection and the CLI send 'disk', and the CI suite
            # sends 'disk' or 'cdrom'.
            'enum': ['disk', 'cdrom'],
            'description': (
                'The type of device. Omit it, or send null, for a disk.')
        },
    },
}

# The character class both `model` properties publish (issue #4242).
# Not an enum -- D43's reasoning stands: the working vocabulary is the
# hypervisor's qemu build, which this API cannot know -- but not "no
# constraint at all" either, which is what D43 had been implemented
# as. Both values are interpolated into quoted attributes in the
# libvirt domain XML, so an unconstrained one could close the
# attribute and write further device elements into the domain
# definition. This class covers every real qemu NIC and video model
# name (virtio, e1000e, ne2k_isa, vmxnet3, qxl, ...) so it is no
# narrower than any value that could ever work, while refusing every
# XML metacharacter. The {1,32} bound also refuses an explicit empty
# string, which the netdesc handler would have defaulted to virtio --
# a deliberate D50-style narrowing: no censused caller sends one (they
# omit the key or send null, and a null runs no validator), and an
# empty string that means "the default" is a silent surprise rather
# than a working request. Like any schema pattern this is rolled back
# by API_VALIDATION_MODE=warn/off; the guard which holds at every mode
# is the render-time escaping in instance.py's _xml_attribute_escape().
DEVICE_MODEL_PATTERN = '^[A-Za-z0-9._-]{1,32}$'

NETWORKSPEC_SCHEMA: dict[str, Any] = {
    'type': 'object',
    # D41, and the census found here what it found for a diskspec: the
    # one undocumented key the handler reads, iface_uuid, is written by
    # _netdesc_allocate_address after every caller check has run and
    # never appears in a response body a caller could echo back --
    # Instance.external_view publishes interfaces, not netdescs.
    'additionalProperties': False,
    # _netdesc_safety_checks (external_api/instance.py:334) already
    # refuses a netdesc with no network_uuid, so this publishes a
    # refusal the server makes rather than inventing one.
    'required': ['network_uuid'],
    'properties': {
        'network_uuid': {
            'type': 'string',
            # Deliberately no 'uuid' format, despite the name: a
            # network *name* is legal here. usage.md:255 documents
            # naming one and cluster_ci_tests/test_networking.py sends
            # 'barry_net', because the value goes to
            # Network.from_db_by_ref, which resolves either. A
            # validator may be no narrower than its handler, and that is
            # what keeps the format off.
            #
            # `string` because a non-string reaches
            # util_network.valid_uuid4 and is an AttributeError, a
            # recorded 500.
            'description': (
                'The UUID or the unique name of the network this interface '
                'is attached to.')
        },
        'macaddress': {
            'type': 'string',
            'format': 'a MAC address',
            # The same anchored pattern ARGTYPES['macaddr'] publishes,
            # from the same constant rather than retyped: util_network
            # holds the one definition of what a MAC address looks like
            # on the wire and valid_macaddr() enforces it, so the
            # published contract and the check cannot drift (PR #4183).
            'pattern': util_network.MACADDR_PATTERN,
            'description': (
                'The MAC address for this interface, colon separated, in '
                'either case. Omit it, or send null, to be allocated one -- '
                'the shipped CLI sends null here on every call.')
        },
        'address': {
            'type': 'string',
            # Deliberately not typed 'ipv4', whose format compiles to a
            # real ipaddress check (validation._FORMATS): the literal
            # string 'none' is a documented value here
            # (usage.md:281), meaning "this interface has no address",
            # and external_api/instance.py:401 reads it through
            # util_general.noneish. A format would answer 400 to a
            # request the user guide documents.
            'description': (
                'The IPv4 address for this interface, or the literal string '
                '"none" for an interface with no address. Omit it, or send '
                'null, to be allocated a random free address.')
        },
        'model': {
            'type': 'string',
            # No enum, and this is the key D43 exists for. The value is
            # stored on the NetworkInterface and rendered into the
            # domain XML at libvirt.tmpl:139, so the set which works is
            # the hypervisor's qemu build, which varies by node and by
            # release. Our own two documentation pages already disagree
            # about it -- usage.md:288 recommends ne2k_isa and
            # api_reference/instances.md:105 omits it -- which is proof
            # enough that neither is a specification, and publishing
            # either list would answer 400 to a value the user guide
            # tells people to use. If this is ever to be enforced it
            # belongs in a hypervisor capability check, not in a
            # request schema. The pattern is not that check: it is the
            # character class which keeps the value inert in the XML
            # (issue #4242), and every model name matches it.
            'pattern': DEVICE_MODEL_PATTERN,
            'description': (
                'The model of the network card. virtio is the default and is '
                'almost always the right answer; e1000, rtl8139, pcnet and '
                'the i825xx family are the usual choices for a guest without '
                'virtio drivers. The set which works is the hypervisor\'s, '
                'not this API\'s.')
        },
        'float': {
            'type': 'boolean',
            'description': (
                'Whether to attach a floating IP to this interface, making '
                'the instance reachable from outside the cluster.')
        },
    },
}

VIDEOSPEC_SCHEMA: dict[str, Any] = {
    'type': 'object',
    # D41. The handler reads only model, memory and vdi
    # (external_api/instance.py:833), and the whole dict is stored
    # verbatim on the instance and echoed back by external_view, so an
    # unknown key today is stored, returned, and acted on nowhere.
    'additionalProperties': False,
    'properties': {
        'model': {
            'type': 'string',
            # No enum, for the reason the netdesc's model carries none:
            # instance.py:2153 passes the value through to
            # libvirt.tmpl:206, where it is rendered as the video model
            # type. The vocabulary is the hypervisor's (D43); the
            # pattern is the netdesc model's, and exists for the same
            # reason (issue #4242).
            'pattern': DEVICE_MODEL_PATTERN,
            'description': (
                'The model of the video card. cirrus is the default; vga and '
                'qxl are the other usual choices, and qxl is the one to pair '
                'with SPICE. The set which works is the hypervisor\'s, not '
                'this API\'s.')
        },
        'memory': {
            'type': 'integer',
            'format': 'int64',
            # Typed, which it was not before. No bound with it:
            # nothing in the handler refuses a zero or a negative, and
            # a published bound must be one the server backs.
            #
            # The typing looks like it ought to break a documented
            # invocation and does not, which is worth saying because
            # it was originally believed to.
            # docs/user_guide/consoles.md:94 documents
            # `--videospec model=qxl,memory=65536,vdi=spiceconcurrent`,
            # and the CLI's parser does `video[s[0]] = s[1]` with no
            # coercion (commandline/instance.py:499), so that
            # documented command puts the *string* "65536" on the wire.
            # _ExactInteger refuses a *fractional number* rather than a
            # non-int -- D46 was rewritten away from marshmallow's
            # strict=True for exactly this class of caller -- so a
            # numeric string is accepted at every depth and that
            # command keeps working. client-python#398 coerces it in
            # apiclient.py so that a stored videospec carries a number
            # rather than a string, but it is a tidy-up and not a
            # release gate.
            'description': (
                'The video card\'s memory, in KiB.')
        },
        'vdi': {
            'type': 'string',
            # Shaken Fist's own enum, and the one key in this
            # vocabulary where publishing the enum genuinely *is* the
            # enforcement -- nothing else refuses a value outside it
            # (D43). Read off its three consumers: instance.py:1715
            # asks whether it startswith('spice') to decide whether to
            # allocate a TLS port, instance.py:2161 compares it against
            # 'spiceconcurrent' and 'spicedebug', and libvirt.tmpl:156
            # branches on it being 'vnc'. external_api/instance.py:1802
            # calls it "Shaken Fist's internal enum" in as many words.
            # A value outside the set is accepted today and surfaces
            # much later and somewhere else: instance.py:1715 is an
            # AttributeError on a non-string, in a console request
            # rather than in the create which accepted it.
            'enum': ['vnc', 'spice', 'spiceconcurrent', 'spicedebug'],
            'description': (
                'The VDI protocol to offer. spice is the default; '
                'spiceconcurrent allows limited multi-user sessions, and '
                'spicedebug behaves like spice but makes the SPICE server '
                'log verbosely.')
        },
    },
}


# What one dependency edge on an agent operation looks like on the wire.
#
# `op_type` is deliberately absent. The stored edge carries one, so that a
# persisted agent edge has the same shape as a persisted cluster one and an
# evaluator can walk either, but only a single value is legal for it, and a
# published field a caller may not vary is noise which earns a 400 for a
# constant. Widening the edge to name something other than an agent
# operation is therefore a change to this published shape rather than a new
# value of a published field, which is the trade taken knowingly.
#
# additionalProperties: False for the reason a diskspec publishes it: this
# is a new vocabulary with no deployed callers sending keys it has not heard
# of, so refusing an unknown key costs nothing today and answers the human
# who typed `settle` rather than silently ignoring them.
AGENTDEPENDENCYSPEC_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    # op_uuid only. An edge which names nothing is not an edge, while
    # settle_seconds has a meaning when omitted -- satisfied as soon as the
    # named operation finishes.
    'required': ['op_uuid'],
    'properties': {
        'op_uuid': {
            'type': 'string',
            # The format token ARGTYPES['uuid'] publishes, which
            # validation._FORMATS compiles into a real uuid.UUID parse. A
            # name is not accepted here and there is nothing to accept: an
            # agent operation has no name.
            'format': 'uuid',
            'description': (
                'The UUID of the agent operation this one waits for. It '
                'must already exist, and must be in a namespace the caller '
                'can read.')
        },
        'settle_seconds': {
            'type': 'number',
            # A duration, so no negative, and the operator ceiling is the
            # dependency wait budget, because a settle extends how long an
            # operation may hold its instance's queue head to the budget plus
            # the settle, so capping the settle at the budget caps that hold
            # at twice the budget. This has to be the same bound
            # agent_operation_dependencies() refuses against, because this
            # is what the published specification says and that is what
            # actually answers 400.
            'minimum': 0,
            'maximum': config.AGENT_OPERATION_DEPENDENCY_WAIT,
            'description': (
                'Wait this many seconds after the named operation finished '
                'before treating this edge as satisfied, for a caller whose '
                'next step needs the guest to settle after whatever the '
                'dependency changed. Omit it to be satisfied immediately.')
        },
        'require_success': {
            'type': 'boolean',
            # No default published, because an omitted boolean and an
            # explicit false mean the same thing here and a published
            # default would invite a caller to send one.
            'description': (
                'Satisfy this edge only if the named operation\'s commands '
                'succeeded, as well as it having finished. A command which '
                'exits non-zero completes its operation normally -- the exit '
                'code is a result, not a failure -- so without this a '
                'depends_on edge runs its dependent after a dependency whose '
                'command failed. Only meaningful on a depends_on edge: a '
                'runs_after edge decides nothing about an outcome, so one '
                'which asks for success is refused with a 400. An explicit '
                'false is accepted on either list, because that is what an '
                'omitted field already means.')
        },
    },
}


# How many shapes one placement query may ask about, after a shape's
# `count` has been expanded into that many identical shapes.
#
# A published constant rather than an operator setting, and that is the
# decision rather than the number: a caller has to know the bound to
# respect it, so it is declared as the `maximum` on `count` below and
# named in the refusal, and nothing yet justifies a cluster asking for
# a different one. The number itself is a long way above every real
# request -- the largest set any first party caller assembles is eight
# -- and a long way below a walk worth worrying about, which is the
# only property it needs: a query is a cheap request which buys a walk
# costing O(shapes x candidates), so something has to stop a four line
# body asking for ten thousand of them.
MAX_PLACEMENT_SHAPES = 64


# What one requested shape looks like on the wire: the figures
# placement reads about a thing which does not exist yet.
#
# The keys are POST /instances' own words -- `cpus`, `memory` in
# megabytes, a disk -- because a shape has to mean one thing across the
# API, the CLI and the Ansible collection, and the claim verbs will
# publish the same vocabulary. What is deliberately *not* here is
# anything a create takes which placement never reads: no name, no
# networks, no user data, no video. The filter, affinity and ranking
# stages are denominated in vCPUs, memory, disk and affinity, and a
# query which accepted more would be describing a create rather than
# asking a question about capacity.
#
# additionalProperties: False for the reason a diskspec publishes it.
# A shape is a new vocabulary with no deployed callers sending keys it
# has not heard of, so refusing an unknown key costs nothing today and
# buys the human who typed `memory_mb` an error rather than a silently
# sized-at-nothing shape.
SHAPESPEC_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    # cpus and memory only. A shape with no disk at all is a legitimate
    # question -- "would these fit if they brought no disk" -- and
    # placement charges a disk of zero without complaint, so requiring
    # one would refuse a request the pipeline answers. count defaults
    # to one and affinity to none.
    'required': ['cpus', 'memory'],
    'properties': {
        'cpus': {
            'type': 'integer',
            # The floor POST /instances publishes for the same figure,
            # and for the same reason: a negative request deflates the
            # capacity counters it is measured against.
            'minimum': 0,
            'description': 'The number of vCPUs this shape asks for.'
        },
        'memory': {
            'type': 'integer',
            'minimum': 0,
            'description': (
                'The memory this shape asks for, in megabytes. The same '
                'unit POST /instances takes it in.')
        },
        'disk': {
            'type': 'integer',
            'minimum': 0,
            'description': (
                'The disk this shape asks for, in gigabytes, already '
                'summed. Mutually exclusive with disk_spec. Omit both for '
                'a shape which asks for no disk.')
        },
        'disk_spec': {
            'type': 'array',
            'items': DISKSPEC_SCHEMA,
            'description': (
                'The disks this shape asks for, in the form POST '
                '/instances takes them, summed by the server. Mutually '
                'exclusive with disk, and offered so that a caller '
                'holding an instance create body can ask about it '
                'without summing the disks itself.')
        },
        'count': {
            'type': 'integer',
            # One, not zero: a shape asked for zero times is not a
            # shape, and silently dropping it would answer a question
            # about a smaller set than the caller described.
            'minimum': 1,
            'maximum': MAX_PLACEMENT_SHAPES,
            'description': (
                'How many of this shape to ask about. Each is placed in '
                'its own right and sees the ones before it already '
                'sitting on their nodes, so a count of three asks for '
                'room for three. The bound here is also the bound on the '
                'whole request: the counts of every shape sent together '
                'may not sum above it.')
        },
        # A bare object, like POST /instances' metadata and for a
        # related reason: the affinity document's keys are the four
        # binary constraint names or an arbitrary tag name in the
        # deprecated weighted form, and the two shapes are told apart
        # by the handler rather than by a properties block.
        'affinity': {
            'type': 'object',
            'description': (
                'An affinity document for this shape, in the same '
                'prefer_with_tag / require_without_tag form an '
                'instance\'s affinity metadata takes.')
        },
    },
}


# Type MUST be one of "string", "number", "integer", "boolean", "array" or "file".
ARGTYPES: dict[str, dict[str, Any]] = {
    # An agent operation dependency edge. The single form is here for the
    # documentation consistency test, which resolves a documented section
    # through ARGTYPES[token]['properties'] and so keys on the object rather
    # than on the array; no endpoint declares it on its own. The array form
    # below nests this very object rather than a copy of it, so the two
    # cannot drift.
    'agentdependency': AGENTDEPENDENCYSPEC_SCHEMA,
    # The metadata family's "the API stores this and never interprets
    # it" case: add_metadata_key() (baseobject.py:669) serialises
    # whatever it is given, and sfcbr's k3s orchestration traffic
    # stored both a dict and a list under the same parameter, so
    # neither 'dict' nor an 'arrayof*' token is wide enough -- callers
    # store both shapes under one declaration. Deliberately no 'type'
    # key, so the published schema constrains nothing while still
    # telling a reader what the parameter is; this is the one token
    # that deliberately validates nothing. Body-only, like 'dict' and
    # the array tokens, for the same reason: outside a body there is
    # no schema object to hold an unconstrained value.
    'any': {'format': validation.ANY_VALUE_FORMAT},
    # Real array types rather than prose-formatted strings: body
    # parameters render through schema objects, where array is
    # legal JSON Schema. Every use in the tree is body-located, and
    # swagger_helper() refuses these outside a body at import time.
    'arrayofagentdependency': {
        'type': 'array', 'items': AGENTDEPENDENCYSPEC_SCHEMA,
        'maxItems': MAX_AGENT_DEPENDENCIES},
    'arrayofdict': {'type': 'array', 'items': {'type': 'object'}},
    # The array forms of two of the three structured specs, nesting the
    # very same object their single form names so that the two cannot
    # drift (D40). A diskspec has no single form because no endpoint
    # takes one: POST /instances takes a list of them and nothing else
    # takes one at all.
    'arrayofdiskspec': {'type': 'array', 'items': DISKSPEC_SCHEMA},
    'arrayofnetworkspec': {'type': 'array', 'items': NETWORKSPEC_SCHEMA},
    # A shape has no single form for the reason a diskspec has none:
    # the only endpoint which takes one takes a list of them, because
    # the question worth asking is whether a whole set fits at once.
    'arrayofshapespec': {'type': 'array', 'items': SHAPESPEC_SCHEMA},
    'arrayofstring': {'type': 'array', 'items': {'type': 'string'}},
    # byte is Swagger 2.0's standard format token for base64
    # encoded content.
    'base64': {'type': 'string', 'format': 'byte'},
    'bearer': {'type': 'string', 'format': 'Bearer ...JWT...'},
    'binary': {'type': 'string', 'format': 'Binary data'},
    'boolean': {'type': 'boolean', 'format': 'boolean'},
    # Object valued parameters render as real objects for the
    # same reason the array tokens do: a body parameter's
    # schema is JSON Schema, where object is legal. As prose
    # formatted strings these described video, bound_claims
    # and instance metadata as strings while their neighbours
    # in the same request body were structures.
    'dict': {'type': 'object'},
    # The structured specs (D39). Each renders its properties inline
    # into the operation which declares it; see the constants above for
    # what each key says and which code it was read off.
    'diskspec': DISKSPEC_SCHEMA,
    # The prose formats on the string types carry description-like
    # information a generator passes through; integer has standard
    # formats, and these are byte offsets and blob sizes, so int64.
    #
    # Five of the format strings below are no longer prose alone:
    # 'byte', 'a CIDR netblock', 'an IPv4 address as a string', 'url'
    # and 'uuid' are the keys of validation._FORMATS, which compiles
    # each into a semantic validator (decision D33 of
    # PLAN-api-input-validation-phase-06-required.md). Retyping one of
    # those strings here silently turns its validation off, which is
    # why test_format_validation.py checks the table's keys against
    # this dictionary.
    'integer': {'type': 'integer', 'format': 'int64'},
    'ipv4': {'type': 'string', 'format': 'an IPv4 address as a string'},
    'macaddr': {
        'type': 'string', 'format': 'a MAC address',
        'pattern': util_network.MACADDR_PATTERN},
    'namespace': {'type': 'string', 'format': 'the name of a namespace'},
    # Deliberately format-only, with no pattern. An IPv4 CIDR
    # pattern would describe the API as narrower than it is:
    # NetworksEndpoint.post() validates with ipaddress.ip_network(),
    # which parses IPv6 too. It would also be loose enough to admit
    # 999.999.999.999/99, so it earns nothing as validation while
    # letting enforcement turn a documentation commit into a 400 for
    # input the API accepts. ip_network() stays the single source of
    # truth for what parses -- literally: validation._FORMATS maps
    # this format string onto a validator which calls it.
    'netblock': {'type': 'string', 'format': 'a CIDR netblock'},
    'networkspec': NETWORKSPEC_SCHEMA,
    'node': {'type': 'string', 'format': 'the name of a node'},
    'number': {'type': 'number', 'format': 'a floating point number'},
    # Named here as well as inside 'arrayofshapespec' above, exactly as
    # a diskspec is: the single form is the vocabulary's statement of
    # what the shape is, and the array form nests this very object
    # rather than a copy of it, so the two cannot drift. No endpoint
    # declares it on its own.
    'shapespec': SHAPESPEC_SCHEMA,
    'string': {'type': 'string', 'format': 'string'},
    # Negative values here are at best meaningless and at worst
    # silently destructive: a negative artifact max_versions
    # deletes the oldest version on every index add, because
    # delete_old_versions() slices [:-max].
    'unsignedinteger': {
        'type': 'integer', 'format': 'int64', 'minimum': 0},
    'url': {'type': 'string', 'format': 'url'},
    'uuid': {'type': 'string', 'format': 'uuid'},
    'uuidorname': {
        'type': 'string',
        'format': 'either a valid UUID or the unique name of an object'
        },
    'videospec': VIDEOSPEC_SCHEMA
}


def _validated_constraints(section: str, name: str,
                           rendered: dict[str, Any],
                           constraints: Any) -> dict[str, Any]:
    """Check a declaration's constraints element, InvalidAPIDeclaration
    on any defect, so every malformed declaration is one exception type."""
    if not isinstance(constraints, dict):
        raise exceptions.InvalidAPIDeclaration(
            '%s parameter %s declares constraints which are not a '
            'dictionary: %r' % (section, name, constraints))

    unknown = set(constraints) - CONSTRAINT_KEYS
    if unknown:
        raise exceptions.InvalidAPIDeclaration(
            '%s parameter %s declares unknown constraint keys %s; the '
            'known keys are %s'
            % (section, name, ', '.join(sorted(unknown)),
               ', '.join(sorted(CONSTRAINT_KEYS))))

    # A constraint restating a key the type token already renders (a
    # second minimum on unsignedinteger) is a contradiction waiting for
    # the two values to disagree, so it is rejected rather than merged
    # silently.
    overlap = set(constraints) & set(rendered)
    if overlap:
        raise exceptions.InvalidAPIDeclaration(
            '%s parameter %s constrains %s, which its type already '
            'defines' % (section, name, ', '.join(sorted(overlap))))

    for key in ('minimum', 'maximum'):
        if key not in constraints:
            continue
        value = constraints[key]
        # bool is excluded explicitly because it subclasses int, and
        # minimum=True is a typo rather than a bound.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares %s=%r, which is not a number'
                % (section, name, key, value))
        if rendered.get('type') not in ('integer', 'number'):
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares %s on type %r, which is not '
                'numeric' % (section, name, key, rendered.get('type')))
        # JSON Schema would read minimum=1.5 on an integer as "at least
        # 2", but nobody means that on purpose. Refused for the same
        # reason as minimum=True above: the typo-shaped input is worth
        # more as an import-time error than as a valid-but-surprising
        # bound.
        if rendered['type'] == 'integer' and not isinstance(value, int):
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares %s=%r on an integer type; a '
                'fractional bound on an integer is a typo'
                % (section, name, key, value))

    if ('minimum' in constraints and 'maximum' in constraints
            and constraints['minimum'] > constraints['maximum']):
        raise exceptions.InvalidAPIDeclaration(
            '%s parameter %s declares minimum %r greater than maximum %r'
            % (section, name, constraints['minimum'],
               constraints['maximum']))

    if 'pattern' in constraints:
        pattern = constraints['pattern']
        if rendered.get('type') != 'string':
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares a pattern on type %r, which '
                'is not a string' % (section, name, rendered.get('type')))
        if not isinstance(pattern, str):
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares a pattern which is not a '
                'string: %r' % (section, name, pattern))
        try:
            re.compile(pattern)
        except re.error as e:
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares a pattern which does not '
                'compile: %r (%s)' % (section, name, pattern, e))
        # re.compile() answers "valid for CPython", but the consumers
        # of this pattern are JSON Schema validators and client
        # generators, where pattern is ECMA-262. The Python-only
        # constructs are refused explicitly rather than left to fail
        # in somebody else's toolchain. Note also that JSON Schema
        # pattern is an unanchored partial match, so a pattern which
        # means to match the whole value needs ^...$ as macaddr does.
        # Which constructs those are is decided by the scan below,
        # which knows where in the pattern it is: every attempt to
        # answer it with a list of substrings has been wrong, in both
        # directions. The list missed '(?>', the conditional
        # '(?(1)...)' and the scoped flags '(?i:a)', and it refused
        # '^\\\\Administrator$' -- a literal backslash followed by
        # 'Administrator' -- because the two characters '\\A' appear in
        # it without being the Python-only anchor.
        # Anchoring is where the consumers genuinely disagree: JSON
        # Schema pattern is an unanchored search, while the compiled
        # validator requires the pattern to consume the whole value
        # (re.fullmatch -- see validation._field(), which uses it
        # precisely because Python's $ also matches before a trailing
        # newline and ECMA-262's does not). A declared ^...$ pattern is
        # the one form both read identically, so it is required rather
        # than documented -- an unanchored pattern would pass here and
        # then wrongly reject (or wrongly admit) requests under
        # enforcement.
        if not (pattern.startswith('^') and pattern.endswith('$')):
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares a pattern which is not '
                'anchored with ^...$: %r. JSON Schema searches and the '
                'compiled validator matches, and full anchoring is the '
                'only form they read identically'
                % (section, name, pattern))
        # One pass, three refusals, because each of them needs to know
        # where in the pattern it is -- unescaped, and inside or
        # outside a character class.
        #
        # A top-level alternation defeats the anchors the check above
        # just required: '^a|b$' means (^a)|(b$) and is anchored on
        # neither branch, so the string test alone would bless a
        # pattern the two consumers still read differently. Wrap the
        # alternation in a group instead.
        #
        # Character classes are tracked as well as groups, because a
        # '|' inside one is a literal pipe and not an alternation at
        # all. Without that, '^[a|b]$' -- a perfectly ordinary pattern
        # -- is refused at import time and sf-api does not start. Found
        # by an audit which exercised these branches after the coverage
        # report said no test ever had; nothing in tree declares such a
        # pattern yet, so the defect was latent.
        #
        # The remaining three are dialect divergences -- an escape, a
        # ']' in a class's first position, and a group extension --
        # each refused by naming the divergence rather than blessed or
        # mis-blamed on the alternation.
        depth, escaped, in_class, class_start = 0, False, False, False
        for index, character in enumerate(pattern):
            was_class_start, class_start = class_start, False
            if escaped:
                # An escaped letter ECMA-262 does not recognise. It has
                # no error for one: outside unicode mode an unknown
                # escape is an *identity* escape, so ECMA-262 reads
                # '\\A' as the letter 'A' where CPython reads the start
                # of the string, and '\\a' as 'a' where CPython reads a
                # bell. Checked as ECMA-262's vocabulary rather than as
                # a list of Python spellings, for the same reason the
                # group check below is: of the letters CPython accepts
                # here (abdfnrstvwABDSWZ) exactly 'a', 'A' and 'Z'
                # diverge today, and '\\N{NAME}' and '\\U0001F600'
                # diverge on their first letter too. A digit is a
                # backreference and a punctuation character an identity
                # escape in both dialects, so only letters are checked.
                if (character.isalpha()
                        and character not in ECMA_262_ESCAPE_LETTERS):
                    raise exceptions.InvalidAPIDeclaration(
                        '%s parameter %s declares a pattern using the '
                        'escape %r, which ECMA-262 does not recognise: %r. '
                        'An unrecognised escape is not an error there, it '
                        'is the letter itself, so the two consumers read '
                        'this pattern differently rather than one of them '
                        'refusing it'
                        % (section, name, '\\' + character, pattern))
                escaped = False
            elif character == '\\':
                escaped = True
            elif in_class:
                if was_class_start and character == '^':
                    # A negation does not move the class off its first
                    # position: '[^]' diverges exactly as '[]' does.
                    class_start = True
                elif was_class_start and character == ']':
                    # CPython reads this ']' as a literal member of the
                    # class, so '^[]|]$' is one character from the set
                    # {']', '|'}. ECMA-262 reads '[]' as an empty class
                    # (and '[^]' as any character), which makes the same
                    # pattern an alternation of '^[]' and ']$'. The two
                    # consumers genuinely disagree, so this is refused
                    # rather than accepted -- and refused here, naming
                    # the divergence, rather than falling through to the
                    # alternation message below, which used to blame the
                    # wrong construct.
                    raise exceptions.InvalidAPIDeclaration(
                        '%s parameter %s declares a pattern with a "]" in '
                        'the first position of a character class: %r. '
                        'CPython reads it as a literal class member while '
                        'ECMA-262 reads "[]" as an empty class and "[^]" as '
                        'any character, so the consumers do not agree on '
                        'what the pattern matches. Escape it as "\\]"'
                        % (section, name, pattern))
                elif character == ']':
                    in_class = False
            elif character == '[':
                in_class, class_start = True, True
            elif character == '(':
                depth += 1
                if pattern[index + 1:index + 2] == '?':
                    # ECMA-262's whole group vocabulary. Everything else
                    # CPython accepts after '(?' -- '(?P<x>', '(?P=x',
                    # '(?#comment', the atomic '(?>', the conditional
                    # '(?(1)a|b)' and the scoped flags '(?i:a)' -- is
                    # meaningless to a JSON Schema validator or a client
                    # generator. Checked as a vocabulary rather than as a
                    # list of Python spellings so a new CPython extension
                    # is refused by default.
                    #
                    # '<' is accepted for the two lookbehinds, which also
                    # lets ECMA-262's '(?<name>' past this check. That
                    # spelling is refused a few lines above instead, by
                    # the re.compile() CPython cannot do it with -- an
                    # ordering this check depends on, pinned by
                    # test_a_refused_pattern_names_the_right_construct.
                    # Moving the compile step after this scan means
                    # narrowing '<' to '<=' and '<!' here.
                    if pattern[index + 2:index + 3] not in (':', '=', '!',
                                                            '<'):
                        raise exceptions.InvalidAPIDeclaration(
                            '%s parameter %s declares a pattern using the '
                            'group extension %r, which ECMA-262 does not '
                            'have: %r. ECMA-262 has only (?:, (?=, (?!, '
                            '(?<= and (?<!. A named group is available in '
                            'neither, because ECMA-262 spells it (?<name> '
                            'and CPython spells it (?P<name>, so no '
                            'spelling compiles for both consumers'
                            % (section, name, pattern[index:index + 3],
                               pattern))
            elif character == ')':
                depth -= 1
            elif character == '|' and depth == 0:
                raise exceptions.InvalidAPIDeclaration(
                    '%s parameter %s declares a pattern with a top '
                    'level alternation, which escapes the ^...$ '
                    'anchors: %r. Wrap the alternation in a group'
                    % (section, name, pattern))

    return constraints


def declared_args_schema(parameters: list[Any],
                         defaults: dict[str, Any]) -> dict[str, Any]:
    """The webargs schema for the query parameters a declaration names.

    Separate from the decorator below so that what it builds can be
    read back and asserted; the decorator is the only caller.
    """
    schema = {}
    for parameter in parameters:
        # Shape, location and type are all checked by swagger_helper()
        # against this same list, which every endpoint using this
        # decorator also calls. Reading a malformed declaration here
        # would report it from the wrong place, so this checks only
        # what it needs: that a query parameter has a default and a
        # type a query string can carry.
        if not (isinstance(parameter, (tuple, list)) and len(parameter) >= 3):
            continue
        (name, declared_location, argtype) = parameter[:3]
        if declared_location != 'query':
            continue

        what = 'the declared query parameter %r' % name
        if name not in defaults:
            raise exceptions.InvalidAPIDeclaration(
                '%s is parsed by webargs and has no default; pass the '
                'one its handler signature gives it' % what)
        schema[name] = validation.coercing_field(
            ARGTYPES.get(argtype, {}), defaults[name], what)

    unknown = set(defaults) - set(schema)
    if unknown:
        raise exceptions.InvalidAPIDeclaration(
            'defaults are given for %s, which this endpoint does not '
            'declare in the query string'
            % ', '.join(sorted(repr(name) for name in unknown)))

    if not schema:
        raise exceptions.InvalidAPIDeclaration(
            'an endpoint parses declared query parameters and declares '
            'none')

    return schema


# The webargs locations a declared query parameter may be parsed from:
# the query string, or the json_or_query loader above for the shipped
# client which sends it in the body. Anything else would read the value
# from somewhere the published declaration, and the audit which derives
# it, do not say -- the parameters are declared 'query' either way.
DECLARED_ARGS_LOCATIONS = ('query', 'json_or_query')


def use_declared_args(parameters: list[Any], defaults: dict[str, Any],
                      location: str = 'query') -> Callable[..., Any]:
    """``@use_kwargs`` built from the endpoint's own declaration list.

    ``@use_kwargs`` is the only mechanism by which a query-string
    parameter reaches a handler at all: the compiled validation path is
    check-only, and ``log_request`` merges the JSON body into kwargs
    but never ``flask.request.args``. So six endpoints carried a
    webargs schema *and* a ``swagger_helper()`` declaration describing
    the same parameters -- two statements of one fact, and decision D2
    of the API input validation work noted at the time that the
    endpoints which hand-authored a schema were exactly the ones whose
    documentation had drifted (issue 4098).

    This builds the schema from the declaration list the endpoint
    already passes to ``swagger_helper()``, taking every parameter it
    declares at ``'query'``. The field's type comes from the same
    ARGTYPES rendering the published specification uses. The declared
    *bounds* deliberately do not come along -- see
    ``validation.coercing_field()`` for why they already have an
    enforcement and a webargs validator would be another copy.

    ``defaults`` is what each field answers when the caller sends
    nothing, and has to be passed rather than read off the handler's
    signature, which is where it is also written. The 24 of 25
    per-method decorators in this module which do not use
    ``functools.wraps`` sit between this decorator and the handler, so
    by the time this runs ``inspect.signature()`` sees a wrapper's
    ``(*args, **kwargs)`` and the real defaults are unreachable.
    ``test_declared_args.py`` reads both out of the source and fails if
    they disagree, which is the same guarantee one call site away.

    ``location`` is where the value may arrive on the wire, which is a
    different question from where the parameter is declared:
    ``'json_or_query'`` is the custom loader (issue 3629, decision D6)
    for a query parameter the shipped client sends in the JSON body
    instead. Its parameters are still declared ``'query'``, because
    that is what the audit in declarations.py derives and what the
    published specification says.
    """
    if location not in DECLARED_ARGS_LOCATIONS:
        raise exceptions.InvalidAPIDeclaration(
            'declared query parameters are parsed from location %r, '
            'which is not one of %s; they would arrive somewhere the '
            'published declaration does not say'
            % (location, ', '.join(DECLARED_ARGS_LOCATIONS)))
    schema = declared_args_schema(parameters, defaults)

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        return use_kwargs(schema, location=location)(fn)

    return decorator


# The keys a response declaration's optional fourth element may carry.
# One for now. It is a dictionary rather than a fifth positional
# element so that the next thing a response needs to say -- a body
# schema, which issue 4240 raised alongside headers -- is an added key
# rather than another arity change.
RESPONSE_EXTRA_KEYS = frozenset(['headers'])


def _validated_response_headers(section: str, httpcode: Any,
                                extras: Any) -> dict[str, Any]:
    """Render a response declaration's headers, or refuse it.

    A response used to be a (httpcode, description, sample) three-tuple
    and nothing else, so a header a response really carries could only
    be described in the English of its description string: POST
    /instances answers a transient capacity refusal with
    ``Retry-After: 15``, and that -- the part a client is meant to read
    and act on -- was invisible to a generated client (issue 4240).

    A header is declared as (name, type token, description), reusing
    ARGTYPES rather than growing a second type vocabulary beside it,
    because two vocabularies for one thing is how a published
    specification and the code behind it stop agreeing. OpenAPI 2.0
    header objects take the same type and format keys a primitive
    parameter does, which is why the tokens transfer; what they do not
    take is a schema, so the object-valued tokens are refused here for
    the same reason they are refused outside a body.

    InvalidAPIDeclaration on every defect, like every other malformed
    declaration, so sf-api does not start rather than serving a
    specification nobody checked.
    """
    if not isinstance(extras, dict):
        raise exceptions.InvalidAPIDeclaration(
            '%s response %r declares extras which are not a dictionary: '
            '%r' % (section, httpcode, extras))

    unknown = set(extras) - RESPONSE_EXTRA_KEYS
    if unknown:
        raise exceptions.InvalidAPIDeclaration(
            '%s response %r declares unknown response keys %s; the known '
            'keys are %s'
            % (section, httpcode, ', '.join(sorted(unknown)),
               ', '.join(sorted(RESPONSE_EXTRA_KEYS))))

    headers = extras.get('headers', [])
    if not isinstance(headers, (tuple, list)):
        raise exceptions.InvalidAPIDeclaration(
            '%s response %r declares headers which are not a list of '
            '(name, type, description) tuples: %r'
            % (section, httpcode, headers))

    declarable = set(ARGTYPES) - {'bearer'}
    out: dict[str, Any] = {}
    for header in headers:
        # Checked before destructuring, for the reason the parameter
        # loop checks its own arity: a wrong-shaped declaration has to
        # arrive as an InvalidAPIDeclaration rather than as a ValueError
        # from unpacking.
        if not isinstance(header, (tuple, list)) or len(header) != 3:
            raise exceptions.InvalidAPIDeclaration(
                '%s response %r declares a header which is not a (name, '
                'type, description) tuple of three elements: %r'
                % (section, httpcode, header))
        (name, argtype, headerdescription) = header

        if not isinstance(name, str) or not name:
            raise exceptions.InvalidAPIDeclaration(
                '%s response %r declares a header with no name: %r'
                % (section, httpcode, header))
        if name in out:
            raise exceptions.InvalidAPIDeclaration(
                '%s response %r declares the header %s twice'
                % (section, httpcode, name))
        if argtype not in declarable:
            raise exceptions.InvalidAPIDeclaration(
                '%s response %r header %s declares type %r, which is not '
                'one of %s'
                % (section, httpcode, name, argtype,
                   ', '.join(sorted(declarable))))

        rendered = copy.deepcopy(ARGTYPES[argtype])
        # A header carries a primitive, exactly like a parameter outside
        # a body: there is no schema object to nest a structure in, so
        # an object, an array of objects or an unconstrained value
        # renders an invalid specification. 'any' is named rather than
        # inspected because it is the one token with no 'type' key at
        # all, so it would pass both tests below.
        if (rendered.get('type') == 'object'
                or rendered.get('items', {}).get('type') == 'object'
                or argtype == 'any'):
            raise exceptions.InvalidAPIDeclaration(
                '%s response %r header %s declares type %r, but a '
                'header can only carry a primitive value'
                % (section, httpcode, name, argtype))

        rendered['description'] = headerdescription
        out[name] = rendered

    return out


# https://swagger.io/specification/v2/ defines the schema for this dictionary
def swagger_helper(section, description, parameters, responses,
                   requires_admin=False, requires_auth=True):
    # requires_admin means exactly "guarded by caller_is_admin" -- a
    # test enforces the pairing -- and caller_is_admin reads the
    # verified token, so an admin endpoint that does not demand
    # authentication is a contradiction in the declaration.
    if requires_admin and not requires_auth:
        raise exceptions.InvalidAPIDeclaration(
            '%s declares requires_admin without requires_auth, but '
            'caller_is_admin reads the verified token' % section)

    # The two lists are iterated below, and a value which is not one --
    # None, say -- would escape as a TypeError naming neither the
    # endpoint nor the argument, rather than as the one exception type
    # every other malformed declaration raises.
    for argument, value in (('parameters', parameters),
                            ('responses', responses)):
        if not isinstance(value, (tuple, list)):
            raise exceptions.InvalidAPIDeclaration(
                '%s declares %s which are not a list: %r'
                % (section, argument, value))

    out = {
        'tags': [section],
        'parameters': [],
        'consumes': [
            'application/json'
        ],
        'produces': [
            'application/json'
        ],
        'deprecated': False,
        'description': description,
        'responses': {}
    }

    if requires_auth:
        out['parameters'].append({
            'name': 'Authorization',
            'in': 'header',
            'required': True,
            'description': 'JWT authorization header'
        })
        out['parameters'][-1].update(ARGTYPES['bearer'])
        # The security requirement and the Authorization parameter
        # travel together: an operation which does not demand the
        # header must not publish the requirement either. This used to
        # be emitted unconditionally, which described /auth/federated
        # -- the one deliberately unauthenticated endpoint, where the
        # identity token is the credential -- as requiring a bearer
        # token. A list, not a bare object: OpenAPI 2.0 defines
        # security as an array of requirement objects, and the object
        # form was the largest single class of specification-validity
        # errors.
        out['security'] = [{
            'bearerAuth': []
        }]

    declarable = set(ARGTYPES) - {'bearer'}

    # Swagger 2.0 permits at most one in: body parameter per operation,
    # and it must carry a schema rather than type/format. Declarations
    # stay one tuple per parameter -- that is the shape the audit reads
    # and request validation compiles -- but body-located declarations
    # render as properties of a single generated schema instead of as
    # parameters of their own, which used to be the largest class of
    # specification-validity errors (128 at its peak).
    body_properties = {}
    body_required = []
    raw_body = None

    for parameter in parameters:
        # Checked explicitly, and first, because every malformed
        # declaration has to arrive as an InvalidAPIDeclaration, so
        # there is one exception type to catch. Destructuring
        # raises ValueError on a wrong-arity tuple and len() raises
        # TypeError on anything unsized, so neither is left to happen
        # by itself.
        if not isinstance(parameter, (tuple, list)) or len(parameter) not in (5, 6):
            raise exceptions.InvalidAPIDeclaration(
                '%s declares a parameter which is not a (name, location, '
                'type, description, required[, constraints]) tuple of five '
                'or six elements: %r' % (section, parameter))
        (name, location, argtype, argdescription, argrequired) = parameter[:5]

        # The location was never validated, so 'post' and 'qeury' both
        # survived in the tree until they were found by audit. Fail at
        # import time instead: these declarations are the input to
        # request validation, not just documentation.
        if location not in SWAGGER_PARAMETER_LOCATIONS:
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares location %r, which is not one of %s'
                % (section, name, location,
                   ', '.join(sorted(SWAGGER_PARAMETER_LOCATIONS))))

        # OpenAPI 2.0 requires that a path parameter be required, because
        # the route cannot match without it. A specification saying
        # otherwise fails validation in linters and client generators,
        # which are the readers this exists for.
        if location == 'path' and argrequired is not True:
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s is in the path, so it must be required'
                % (section, name))

        # An unknown type token used to surface as a bare KeyError from
        # the argtypes lookup below, naming the token but neither the
        # endpoint nor the parameter it came from. Report it the way a
        # bad location is reported, so every malformed declaration
        # raises one exception type that can be caught uniformly.
        # 'bearer' describes the Authorization header this function
        # injects itself, so it is not a token an endpoint may declare.
        if argtype not in declarable:
            raise exceptions.InvalidAPIDeclaration(
                '%s parameter %s declares type %r, which is not one of %s'
                % (section, name, argtype, ', '.join(sorted(declarable))))

        # What this parameter renders as: the type token's keys, plus
        # any constraints from the optional sixth tuple element.
        # Validated whatever the location, and merged here rather than
        # in each branch below, so a constraint cannot be silently
        # dropped by the path it happens to render through.
        # Deep, because the array tokens nest an items dict: a
        # shallow copy would alias one module-level mutable into every
        # declaration in the tree and into the specification flasgger
        # re-reads on every request, where a single in-place write
        # anywhere downstream would poison the vocabulary
        # process-wide.
        rendered = copy.deepcopy(ARGTYPES[argtype])
        if len(parameter) == 6:
            rendered.update(_validated_constraints(
                section, name, rendered, parameter[5]))

        if location != 'body':
            # Outside a body a parameter must be primitive: there is
            # no schema object to nest a structure in, so an object, an
            # array of objects, or 'any's unconstrained value on a
            # query or path parameter renders an invalid specification.
            # test_openapi_spec.py would catch it, but every other
            # declaration defect is refused at import time so sf-api
            # does not start at all, and a tree which fails CI should
            # not be able to serve an invalid specification in the
            # meantime. 'any' is checked by name rather than by
            # inspecting `rendered`: it is the one token that renders
            # with no 'type' key at all, so it would otherwise slip
            # past both checks below.
            if (rendered.get('type') == 'object'
                    or rendered.get('items', {}).get('type') == 'object'
                    or argtype == 'any'):
                raise exceptions.InvalidAPIDeclaration(
                    '%s parameter %s declares type %r in the %s, but an '
                    'object, an array of objects, or an unconstrained '
                    'value can only be declared in the body'
                    % (section, name, argtype, location))

            out['parameters'].append({
                'name': name,
                'in': location,
                'required': argrequired,
                'description': argdescription
            })
            out['parameters'][-1].update(rendered)
            continue

        # The raw request body marker: the handler reads bytes from
        # flask.request rather than receiving named JSON keys. A
        # parameter which merely happens to be called 'body' but has a
        # non-binary type is not the marker; it becomes a schema
        # property like any other named parameter, and there is no
        # collision because the generated wrapper's name lives at
        # parameter level while properties live inside the schema.
        if name == RAW_BODY_PARAMETER and argtype == 'binary':
            raw_body = (argdescription, argrequired, rendered)
            continue

        # No second copy: rendered is already a fresh deep copy made
        # once per iteration and nothing else holds it, so handing it
        # on directly is what the non-body and raw-body branches above
        # both do.
        rendered['description'] = argdescription
        body_properties[name] = rendered
        if argrequired:
            body_required.append(name)

    if raw_body is not None and body_properties:
        raise exceptions.InvalidAPIDeclaration(
            '%s declares both the raw request body and named body '
            'parameters (%s); raw bytes and JSON keys cannot share a '
            'request body' % (section, ', '.join(sorted(body_properties))))

    if raw_body is not None:
        (argdescription, argrequired, rendered) = raw_body
        out['parameters'].append({
            'name': RAW_BODY_PARAMETER,
            'in': 'body',
            'required': argrequired,
            'description': argdescription,
            'schema': rendered
        })
    elif body_properties:
        schema = {
            'type': 'object',
            'properties': body_properties
        }
        # In a schema object 'required' is a JSON Schema array of
        # property names -- a different thing from the parameter-level
        # boolean -- and an empty array is itself invalid, so it is
        # only present when something is required.
        if body_required:
            schema['required'] = body_required
        out['parameters'].append({
            'name': RAW_BODY_PARAMETER,
            'in': 'body',
            'required': bool(body_required),
            'description': 'The JSON request body.',
            'schema': schema
        })

    for response in responses:
        # Explicitly, and first, for the reason the parameter loop
        # checks its own arity: destructuring raises ValueError on a
        # wrong-arity tuple, which names neither the endpoint nor the
        # response it came from, and every malformed declaration has to
        # arrive as an InvalidAPIDeclaration so there is one exception
        # type to catch.
        if not isinstance(response, (tuple, list)) or len(
                response) not in (3, 4):
            raise exceptions.InvalidAPIDeclaration(
                '%s declares a response which is not a (httpcode, '
                'description, sample[, extras]) tuple of three or four '
                'elements: %r' % (section, response))
        (httpcode, respdescription, sample) = response[:3]

        # One status code, more than one cause: one response per cause,
        # descriptions joined in declaration order. OpenAPI keys the
        # responses object by status code, so a handler which refuses
        # two things with two messages -- namespace delete, where each
        # message names the object the caller has to delete -- has one
        # response object to publish both in. Appending rather than
        # replacing, for the reason the generic causes below append: an
        # overwrite published the last cause and silently lost every
        # earlier one (issue 5331).
        if httpcode in out['responses']:
            if sample:
                raise exceptions.InvalidAPIDeclaration(
                    '%s declares response %s more than once and a later '
                    'declaration carries an example; one status code '
                    'renders as one response object, which has one '
                    'example' % (section, httpcode))
            out['responses'][httpcode]['description'] += \
                ' ' + respdescription
        else:
            out['responses'][httpcode] = {
                'description': respdescription
            }
            if sample:
                out['responses'][httpcode]['examples'] = {
                    'application/json': sample
                }

        if len(response) == 4:
            # The first declaration of a header name wins, as the
            # merged description's first cause does.
            for name, rendered in _validated_response_headers(
                    section, httpcode, response[3]).items():
                out['responses'][httpcode].setdefault(
                    'headers', {}).setdefault(name, rendered)

    # The responses the decorators answer before any handler runs.
    # These used to be appended to the endpoint's own list, so an
    # endpoint with something specific to say about a code had it
    # silently overwritten; now the endpoint's words lead and the
    # generic cause follows.
    generic_responses: list[tuple[int, str, dict[str, Any]]] = []
    if requires_auth:
        generic_responses.append((
            401,
            'You must authenticate. See '
            'https://shakenfist.com/developer_guide/authentication/ for '
            'details.', {}))
    if requires_admin:
        generic_responses.append((
            403,
            'The token is not scoped for administrative operations.', {}))
    generic_responses.append(GENERIC_503)
    for (httpcode, respdescription, extras) in generic_responses:
        if httpcode in out['responses']:
            out['responses'][httpcode]['description'] += \
                ' ' + respdescription
        else:
            out['responses'][httpcode] = {'description': respdescription}

        # The endpoint's own header declaration wins, as its words lead:
        # a generic header only fills in a name the endpoint did not
        # declare itself.
        for name, rendered in _validated_response_headers(
                section, httpcode, extras).items():
            out['responses'][httpcode].setdefault(
                'headers', {}).setdefault(name, rendered)

    access_notes = []
    if requires_admin:
        access_notes.append(
            'Requires authentication as a member of the system namespace, '
            'with a token carrying the administrative scope.')

    if access_notes:
        out['description'] += \
            '<br/><br/><i>%s</i>' % '<br/>'.join(access_notes)

    return out


def _token_request_fields(ns_name: Optional[str] = None,
                          key_name: Optional[str] = None) -> dict[str, Any]:
    """The attribution a rejected token needs.

    The keyname, method, path and remote address log_token_use()
    records on the success path, plus the namespace, so that a
    rejection can be read the same way an acceptance is. The presented
    token and the key's nonce are never included: both are replayable
    by anyone who can read the log.
    """
    return {
        'namespace': ns_name,
        'keyname': key_name,
        'method': flask.request.environ.get('REQUEST_METHOD'),
        'path': flask.request.environ.get('PATH_INFO'),
        'remote-address': flask.request.remote_addr
    }


def _reject_token(message: str, ns_name: Optional[str] = None,
                  key_name: Optional[str] = None,
                  ns: Optional[Namespace] = None) -> NoReturn:
    """Record a rejected token and raise the 401.

    NOTE(mikal): these are logged at INFO, not ERROR. Every rejection
    reachable from here is caused by the credential the client
    presented -- most commonly a token minted before its key was
    rotated or deleted, which is an entirely expected client condition
    and is exactly what the nonce exists to cause. None of them are
    cluster faults, so none of them should be paging anyone (issue
    3606). The message alone was also unattributable, so the request
    context travels with it and, where the namespace still exists, is
    recorded as an audit event as well. Getting here requires a token
    signed by this cluster, so an unauthenticated caller cannot use
    that event write as an amplifier.
    """
    fields = _token_request_fields(ns_name, key_name)
    LOG.with_fields(fields).info(message)
    if ns:
        ns.add_event(EVENT_TYPE_AUDIT, message, extra=fields)
    raise NoAuthorizationError()


def verify_token(func):
    def wrapper(*args, **kwargs):
        # Ensure there is a valid JWT with a correct signature
        _, jwt_data = verify_jwt_in_request(
            False, False, False, ['headers'], True)

        # Perform SF specific safety checks
        try:
            ns_name, key_name = parse_jwt_identity()
        except (TypeError, ValueError):
            # Unlike the rejections below this one is ours, not the
            # client's: only this cluster can sign a token, so a valid
            # signature over an unparseable subject means we minted it
            # that way. That is worth an ERROR.
            LOG.with_fields(_token_request_fields()).error(
                'JWT token does not contain a namespace and key name in '
                'the subject field')
            raise NoAuthorizationError()

        ns = Namespace.from_db(ns_name)
        if not ns:
            _reject_token('JWT token is for non-existent namespace',
                          ns_name=ns_name, key_name=key_name)
        if ns.state.value == dbo.STATE_DELETED:
            _reject_token('JWT token is for deleted namespace',
                          ns_name=ns_name, key_name=key_name, ns=ns)

        # Every key name is checked here, with no exceptions. The exact
        # name '_service_key' used to skip this block entirely, which
        # meant a token naming it could not be revoked by rotating a
        # nonce.
        #
        # One indexed point read of the named key, honouring expiry.
        # This must never be cached: the nonce is the revocation handle
        # for every token minted from the key, so a stale cache would
        # delay revocation, which is the entire point of the mechanism.
        key = ns.lookup_key(key_name)
        if not key:
            _reject_token('JWT token uses non-existent key',
                          ns_name=ns_name, key_name=key_name, ns=ns)

        # lookup_key() returns the attributes model, so the nonce is a
        # SecretStr. It is unwrapped for the comparison because the
        # claim side is a plain string out of the token, and SecretStr
        # never compares equal to a str -- leaving it wrapped would
        # reject every request rather than fail open, but it would still
        # be wrong.
        nonce = key.nonce.get_secret_value()
        if 'nonce' not in jwt_data:
            _reject_token('JWT token lacks nonce', ns_name=ns_name,
                          key_name=key_name, ns=ns)
        if jwt_data['nonce'] != nonce:
            _reject_token('JWT token has incorrect nonce',
                          ns_name=ns_name, key_name=key_name, ns=ns)

        return func(*args, **kwargs)
    return wrapper


def _token_use_event(ns, keyname: str, message: str,
                     extra: Optional[dict[str, Any]] = None,
                     log_as_debug: bool = False) -> None:
    """Record a use of a token against the namespace which owns it.

    NOTE(mikal): the presented token must never appear in the event.
    The key name identifies which credential was used, which is what
    an audit reader actually needs; the token itself would be
    replayable by anyone who can read the namespace's events.

    log_as_debug drops the event's log stream echo to DEBUG without
    touching the event itself. The ordinary use of a token happens once
    per authenticated request, so its echo is log volume in proportion
    to traffic; a refusal is not, and keeps its INFO line.
    """
    fields = {
        'keyname': keyname,
        'method': flask.request.environ['REQUEST_METHOD'],
        'path': flask.request.environ['PATH_INFO'],
        'remote-address': flask.request.remote_addr
    }
    fields.update(extra or {})
    ns.add_event(EVENT_TYPE_AUDIT, message, extra=fields,
                 log_as_debug=log_as_debug)


def log_token_use(func):
    def wrapper(*args, **kwargs):
        namespace, keyname = parse_jwt_identity()

        ns = Namespace.from_db(namespace)
        if not ns:
            return sf_api.error(401, 'authenticated namespace not known')

        _token_use_event(ns, keyname, 'token used to authenticate request',
                         log_as_debug=True)
        return func(*args, **kwargs)
    return wrapper


def _record_refused_token_use(finding) -> None:
    """Audit a request validation refused, since no handler will.

    log_token_use is the innermost per-method decorator, so a refusal
    returned from validate_request -- which sits outside all of them --
    means the namespace never sees the 'token used to authenticate
    request' event it would have seen had the request been well formed.
    Without this an authenticated caller could send malformed requests
    indefinitely and leave no trace in the namespace's own audit trail,
    only in sf-api's log stream, which carries neither the key name nor
    the remote address. Preserving event coverage is a standing goal of
    this project, and enforcement is not a licence to lose it.

    The event names the refusal rather than borrowing log_token_use's
    message, because the two are different facts: this request did not
    reach a handler. It is recorded on every refusal, including for the
    handlers which carry no log_token_use of their own -- what the
    reader needs is that the credential was used, and a decorator the
    request never reached cannot tell them.

    The parameter name is redacted on a credential-carrying route, for
    the reason handles_credentials() gives and app.py's
    log_validation_findings already acts on: the name is client
    supplied, a buggy caller can put secret-bearing material in a key
    position, and a namespace event is readable by anyone who can read
    the namespace. The reason code carries what an audit reader needs.

    Nothing here may turn a 400 into anything else, so every failure is
    swallowed. An unauthenticated caller (a @public endpoint has no JWT
    to parse) is the ordinary case rather than an error, and the
    database being unavailable must not upgrade a malformed request
    into a 503.
    """
    try:
        namespace, keyname = parse_jwt_identity()
    except Exception:
        # No JWT to attribute this to: a @public endpoint, which
        # _authenticate_unless_public let through without one.
        return

    try:
        ns = Namespace.from_db(namespace)
        if not ns:
            return
        _token_use_event(
            ns, keyname, 'request refused by input validation',
            extra={
                'validation-reason': finding.reason,
                'validation-parameter': (
                    REDACTED_PARAMETER if handles_credentials()
                    else finding.parameter)
            })
    except Exception:
        # Logged rather than swallowed silently: an audit event which
        # cannot be written is worth knowing about, and this is the
        # only remaining record that the request happened at all.
        LOG.with_fields({
            'namespace': namespace
        }).exception('Failed to record audit event for a refused request')


# The four descriptions of the `namespace` body parameter which the ref
# resolving decorators consume (issue 3739). One constant each rather
# than the paragraph pasted at all 55 declaration sites: a wording
# correction was 55 edits, and drift between copies was invisible to
# every test. They live here, next to two of the four decorators, and
# are reachable from the artifact ones too because every endpoint
# module already imports this one as `api_base`.
#
# Which constant belongs with which decorator is not left to the eye:
# test_namespace_descriptions_match_their_decorator asserts the pairing
# for every one of the 55 handlers, because using the widened text on a
# narrow route would publish a false statement about how a name
# resolves.
INSTANCE_REF_NAMESPACE_DESCRIPTION = (
    'The namespace to resolve the instance reference in. A name is only '
    'looked up in this namespace; a UUID is resolved without it, but the '
    'instance found must live here or the request answers 404. Defaults '
    'to the namespace of the caller, and only the system namespace may '
    'name another.')

NETWORK_REF_NAMESPACE_DESCRIPTION = (
    'The namespace to resolve the network reference in. A name is only '
    'looked up in this namespace; a UUID is resolved without it, but the '
    'network found must live here or the request answers 404. Defaults '
    'to the namespace of the caller, and only the system namespace may '
    'name another. The floating network belongs to no namespace, so it '
    'is reachable only when this is omitted.')

# The narrow artifact variant, for `arg_is_artifact_ref`: a name means
# "mine", and no amount of sharing or trust widens it.
ARTIFACT_REF_NAMESPACE_DESCRIPTION = (
    'The namespace to resolve the artifact reference in. A name is only '
    'looked up in this namespace, and is never widened to shared or '
    'trusted artifacts the way it is on the read routes; a UUID is '
    'resolved without it, but the artifact found must live here or the '
    'request answers 404. Defaults to the namespace of the caller, and '
    'only the system namespace may name another.')

# The widened variant, for `arg_is_visible_artifact_ref`. The
# precedence clause is not decoration: Artifact.from_db_by_ref_visible_to
# is two phase, and phase one is exactly from_db_by_ref against the
# caller's own namespace. On a cluster where several namespaces have
# picked the same name -- everybody has a `debian-11` -- that ordering
# is what decides which artifact a caller gets.
VISIBLE_ARTIFACT_REF_NAMESPACE_DESCRIPTION = (
    'The namespace to resolve the artifact reference in. Omit it and a '
    'name is resolved across everything the caller can see, which '
    'includes shared artifacts and those owned by namespaces which '
    'trust the caller; your own namespace is searched first and wins, '
    'and the search widens only when your own namespace has no match at '
    'all -- an ambiguous name there answers 400 rather than widening. '
    'Naming a namespace narrows the search to that one alone. A UUID is '
    'resolved without it, but the artifact found must live in the named '
    'namespace or the request answers 404. Defaults to the namespace of '
    'the caller, and only the system namespace may name another.')

# The `all` parameter of the per-object /clusteroperations listings, which
# is the same for instances, networks and artifacts.
CLUSTER_OPERATIONS_ALL_DESCRIPTION = (
    'Also include finished operations which have not yet been removed. '
    'Finished operations become eligible for removal '
    'CLUSTER_OPERATION_RETENTION seconds after they finish (15 minutes '
    'by default), so this is not a history. The newest %d operations '
    'are listed and older ones are not reported.'
    % baseobject.MAX_TARGETED_OPERATIONS)


def arg_is_instance_ref(func):
    def wrapper(*args, **kwargs):
        body_namespace = kwargs.pop('namespace', None)
        lookup_namespace, err = resolve_lookup_namespace(
            body_namespace, 'instance')
        if err:
            return err

        try:
            inst = Instance.from_db_by_ref(
                kwargs.get('instance_ref'), lookup_namespace)
        except exceptions.MultipleObjects as e:
            return sf_api.error(400, str(e), suppress_traceback=True)

        if not inst:
            LOG.with_fields({'instance': kwargs.get('instance_ref')}).info(
                'Instance not found, missing or deleted')
            return sf_api.error(404, 'instance not found')

        # UUID lookups bypass from_db_by_ref's namespace filter; if the
        # caller explicitly named a namespace, the resolved object must
        # live there or we reject it.
        if body_namespace and inst.namespace != body_namespace:
            LOG.with_fields({
                'instance': inst,
                'requested_namespace': body_namespace,
            }).info('Instance not in requested namespace')
            return sf_api.error(404, 'instance not found')

        kwargs['instance_from_db'] = inst
        return func(*args, **kwargs)
    return wrapper


# (connect, read) seconds for a request to a peer node's API. Without
# one, a peer which accepts the connection and then never answers -- a
# hung node, the condition node_health exists to notice -- held this
# worker until gunicorn killed it for its silence, with no 503 and
# nothing logged. The read bound sits below sf-api's gunicorn --timeout
# (300, in sf-api.service) so a stalled peer is answered as one before
# that happens, and is long enough not to cut short a peer which is slow
# but working. For a streamed blob it bounds the wait for each chunk,
# not the whole transfer.
PEER_REQUEST_TIMEOUT = (10, 240)


def proxy_request_to_node(url, api_token, data, peer):
    """Proxy the current request to a peer node's API and relay its reply.

    A refused, reset, or otherwise failed connection to the peer is an
    infrastructure condition, not a fault in the API server which received
    the request, so it must not escape as an unqualified 500 (issue 3743,
    the node-to-node variant of issues 3373 and 3522). It surfaces as a
    503 naming the peer, with the peer and proxied URL as structured log
    fields so the failure is attributable without parsing a traceback.
    The commonest cause is a peer's API restarting during a rolling
    redeploy -- a handled, retryable condition -- so it is logged at
    WARNING, not ERROR (issue 3850).
    """
    method = flask.request.environ['REQUEST_METHOD']

    try:
        r = requests.request(
            method, url,
            data=data,
            timeout=PEER_REQUEST_TIMEOUT,
            headers={
                'Authorization': api_token,
                'User-Agent': util_general.get_user_agent(),
                'X-Request-ID': flask.request.headers.get('X-Request-ID')
            })
    except requests.exceptions.RequestException as e:
        LOG.with_fields({
            'method': method,
            'url': url,
            'peer': peer,
            'error': str(e)
        }).warning('Peer node API unreachable while proxying request')
        return sf_api.error(
            503, f'peer node {peer} did not answer the proxied request, please retry',
            suppress_traceback=True)

    LOG.with_fields({
        'method': method,
        'url': url,
        'peer': peer,
        'status_code': r.status_code,
        'body_bytes': len(r.content)
    }).info('Returning proxied request')
    resp = flask.Response(
        r.content,
        mimetype=r.headers.get('Content-Type', 'application/json'))
    resp.status_code = r.status_code
    return resp


def redirect_instance_request(func):
    # Redirect method to the hypervisor hosting the instance
    def wrapper(*args, **kwargs):
        i = kwargs.get('instance_from_db')
        if not i:
            return

        placement = i.placement
        if not placement:
            return
        if not placement.get('node'):
            return

        if not config.NODE_UUID:
            LOG.warning(
                'NODE_UUID is not set, cannot determine if '
                'request should be proxied')
            return sf_api.error(
                503, 'node UUID not resolved, cannot route request')

        if placement.get('node') != config.NODE_UUID:
            target_node = Node.from_db(placement['node'])
            if not target_node:
                return sf_api.error(404, 'placement node not found')
            target_ip = target_node.ip
            path = flask.request.environ['PATH_INFO']
            url = f'http://{target_ip}:13000{path}'
            api_token = get_api_token(
                f'http://{target_ip}:13000',
                namespace=request_namespace())
            return proxy_request_to_node(
                url, api_token, json.dumps(sf_api.flask_get_post_body()),
                target_node.fqdn)

        return func(*args, **kwargs)
    return wrapper


def namespace_owns(obj_namespace, caller_namespace):
    """Whether a caller may mutate an object in obj_namespace.

    The ownership test: the caller's own namespace, or system. It consults
    neither a shared flag nor a trust list, because sharing publishes an
    object for reading and a trust is a visibility grant, and neither hands
    out a delete button -- see
    docs/developer_guide/coding_rules.md, whose first rule is that a
    visibility predicate is called rather than restated, because restating
    this one inverted it and made every namespace's artifacts readable by
    uuid.

    This exists because that rule had no function to call for the ownership
    half: the test was open-coded at twelve sites across this package, and
    every one of them now calls here. The unit test
    test_namespace_ownership_predicate.py fails the build if the literal
    predicate reappears anywhere under shakenfist/, which is what stops a
    thirteenth site arriving; the body below is the one place it is spelled
    out, and that test exempts this function by name rather than by line.

    Note that this is the ownership half only. The artifact read routes
    ask a wider question and call `namespace_or_shared_filter` instead --
    do not collapse the two, because that is the inversion the rule
    records.
    """
    return caller_namespace in (obj_namespace, 'system')


def requires_instance_ownership(func):
    # Requires that @arg_is_instance_ref has already run
    def wrapper(*args, **kwargs):
        if not kwargs.get('instance_from_db'):
            LOG.with_fields({'instance': kwargs['instance_ref']}).info(
                'Instance not found, kwarg missing')
            return sf_api.error(404, 'instance not found')

        i = kwargs['instance_from_db']
        if not namespace_owns(i.namespace, request_namespace()):
            LOG.with_fields({'instance': i}).info(
                'Instance not found, ownership test in decorator')
            return sf_api.error(404, 'instance not found')

        return func(*args, **kwargs)
    return wrapper


def requires_instance_active(func):
    # Requires that @arg_is_instance_ref has already run
    def wrapper(*args, **kwargs):
        if not kwargs.get('instance_from_db'):
            LOG.with_fields({'instance': kwargs['instance_ref']}).info(
                'Instance not found, kwarg missing')
            return sf_api.error(404, 'instance not found')

        i = kwargs['instance_from_db']
        if i.state.value != Instance.STATE_CREATED:
            LOG.with_fields({'instance': i}).info(
                'Instance not ready (%s)' % i.state.value)
            return sf_api.error(406, f'instance {i.uuid} is not ready ({i.state.value})')

        return func(*args, **kwargs)
    return wrapper


def arg_is_network_ref(func):
    # Method uses the network from the db
    def wrapper(*args, **kwargs):
        body_namespace = kwargs.pop('namespace', None)
        lookup_namespace, err = resolve_lookup_namespace(
            body_namespace, 'network')
        if err:
            return err

        try:
            n = network.Network.from_db_by_ref(
                kwargs.get('network_ref'), lookup_namespace)
        except exceptions.MultipleObjects as e:
            return sf_api.error(400, str(e), suppress_traceback=True)

        if not n:
            LOG.with_fields({'network': kwargs.get('network_ref')}).info(
                'Network not found, missing or deleted')
            return sf_api.error(404, 'network not found')

        # UUID lookups bypass from_db_by_ref's namespace filter; if the
        # caller explicitly named a namespace, the resolved object must
        # live there or we reject it. The floating network has
        # namespace=None and is therefore never "in" any namespace from
        # this check's perspective — admins must omit `namespace` to
        # reach it.
        if body_namespace and n.namespace != body_namespace:
            LOG.with_fields({
                'network': n,
                'requested_namespace': body_namespace,
            }).info('Network not in requested namespace')
            return sf_api.error(404, 'network not found')

        kwargs['network_from_db'] = n
        return func(*args, **kwargs)
    return wrapper


def redirect_to_network_node(func):
    # Redirect method to the network node
    def wrapper(*args, **kwargs):
        if not config.NODE_IS_NETWORK_NODE:
            path = flask.request.environ['PATH_INFO']
            admin_token = get_api_token(
                f'http://{config.NETWORK_NODE_IP}:13000', namespace='system')
            return proxy_request_to_node(
                f'http://{config.NETWORK_NODE_IP}:13000{path}', admin_token,
                flask.request.data, config.NETWORK_NODE_IP)

        return func(*args, **kwargs)
    return wrapper


def requires_network_ownership(func):
    # Requires that @arg_is_network_ref has already run
    def wrapper(*args, **kwargs):
        log = LOG.with_fields({'network': kwargs['network_ref']})

        if not kwargs.get('network_from_db'):
            log.info('Network not found, kwarg missing')
            return sf_api.error(404, 'network not found')

        if not namespace_owns(kwargs['network_from_db'].namespace,
                              request_namespace()):
            log.info('Network not found, ownership test in decorator')
            return sf_api.error(404, 'network not found')

        return func(*args, **kwargs)
    return wrapper


def requires_network_active(func):
    # Requires that @arg_is_network_ref has already run
    def wrapper(*args, **kwargs):
        log = LOG.with_fields({'network': kwargs['network_ref']})

        if not kwargs.get('network_from_db'):
            log.info('Network not found, kwarg missing')
            return sf_api.error(404, 'network not found')

        state = kwargs['network_from_db'].state
        if state.value != dbo.STATE_CREATED:
            log.info('Network not ready (%s)' % state.value)
            return sf_api.error(406,
                                'network %s is not ready (%s)'
                                % (kwargs['network_from_db'].uuid, state.value))

        return func(*args, **kwargs)
    return wrapper


def requires_network_not_dead(func):
    """Refuse the request if the network is deleted, deleting or in error.

    This is the weaker sibling of ``requires_network_active``, for
    endpoints which only touch a network's IPAM and need nothing plumbed
    on the network node. Two kinds of network are live but not
    ``created``: an ordinary network between ``Network.new()`` and the
    net worker applying the create, and the floating network, which is
    never ``created`` at all -- ``_apply_create_on_network_node()``
    early-returns for it before the transition, so it sits in ``initial``
    for the life of the cluster. ``requires_network_active`` refuses both
    with a 406, which for an IPAM-only operation is a gate on something
    the operation does not need.

    Dead is still refused, and not only because writing to a network on
    its way out is pointless: ``Network.__init__`` builds a *deleted*
    network's IPAM with ``in_memory_only=True``, so a write against one
    is accepted, kept in process memory, and lost (see "In-memory only
    objects never touch the database" in docs/developer_guide/standards.md).

    Requires that @arg_is_network_ref has already run.
    """
    def wrapper(*args, **kwargs):
        log = LOG.with_fields({'network': kwargs['network_ref']})

        if not kwargs.get('network_from_db'):
            log.info('Network not found, kwarg missing')
            return sf_api.error(404, 'network not found')

        if kwargs['network_from_db'].is_dead():
            state = kwargs['network_from_db'].state
            log.info('Network is dead (%s)' % state.value)
            return sf_api.error(406,
                                'network %s is not ready (%s)'
                                % (kwargs['network_from_db'].uuid, state.value))

        return func(*args, **kwargs)
    return wrapper


def requires_namespace_exist_if_specified(func):
    # Apply this above any ref-resolving decorator (`arg_is_instance_ref`,
    # `arg_is_network_ref`, and friends), never below one. Those decorators
    # each open with `kwargs.pop('namespace', None)` so they can resolve and
    # authorise the namespace themselves before calling inward; applied below
    # one, this decorator's `kwargs.get('namespace')` always sees `None` and
    # the check is silently dead code. That happened, on
    # `InstanceEndpoint.delete` and `NetworkEndpoint.delete` (see
    # PLAN-api-input-validation-phase-05-narrow.md), and both uses were
    # removed rather than reordered, because the ref decorator already
    # resolves the namespace and answers its own 404 -- reordering instead
    # would have changed those routes' 404 message text for no benefit. If
    # you are adding a new use of this decorator next to a ref decorator,
    # put it above.
    def wrapper(*args, **kwargs):
        if kwargs.get('namespace'):
            if not Namespace.from_db(kwargs['namespace']):
                LOG.with_fields({'namespace': kwargs['namespace']}).warning(
                    'Attempt to use non-existent namespace')
                return sf_api.error(404, 'namespace not found')

        return func(*args, **kwargs)
    return wrapper


def arg_is_upload_uuid(func):
    # Method uses the upload from the db
    def wrapper(*args, **kwargs):
        if 'upload_uuid' in kwargs:
            kwargs['upload_from_db'] = Upload.from_db(
                kwargs['upload_uuid'])
        if not kwargs.get('upload_from_db'):
            LOG.with_fields({'upload': kwargs['upload_uuid']}).info(
                'Upload not found, genuinely missing')
            return sf_api.error(404, 'upload not found')

        return func(*args, **kwargs)
    return wrapper


def redirect_upload_request(func):
    # Redirect method to the hypervisor hosting the upload
    def wrapper(*args, **kwargs):
        u = kwargs.get('upload_from_db')
        if not u:
            return

        if not u.node:
            return

        if u.node != config.NODE_NAME:
            path = flask.request.environ['PATH_INFO']
            url = f'http://{u.node}:13000{path}'
            api_token = get_api_token(
                f'http://{u.node}:13000', namespace=request_namespace())
            return proxy_request_to_node(
                url, api_token,
                flask.request.get_data(cache=False, as_text=False,
                                       parse_form_data=False),
                u.node)

        return func(*args, **kwargs)
    return wrapper


def log_request(func):
    def wrapper(*args, **kwargs):
        j = sf_api.flask_get_post_body()

        # Stashed for the validator, which runs two decorators later:
        # reading it back means validation reports on exactly the body
        # merged into the handler's kwargs below, and a body which
        # failed to parse as JSON is not re-parsed to find that out a
        # second time. Stashed unconditionally -- check() already
        # normalises a non-dict body -- so the fallback fetch in
        # validate_request only runs when log_request never ran. The
        # one body it cannot distinguish is a JSON null, which stashes
        # the same None as "unset"; the fallback re-fetch is answered
        # from flask's parse cache in that case.
        try:
            setattr(flask.g, validation.PARSED_BODY, j)
        except RuntimeError:
            pass

        if j:
            # Only a JSON object can merge into kwargs. Any other JSON
            # document -- a list, a string, a number -- has always been
            # refused as a 400 and still is, but it is refused here
            # directly rather than by raising a TypeError and depending
            # on a catch two decorators further out. That catch is gone,
            # and this guard had to stop leaning on it first: dict.update
            # would raise ValueError for most of them, which nothing in
            # the decorator chain catches, and would silently merge a
            # list of two-character strings as key value pairs.
            if not isinstance(j, dict):
                # This used to be a raised TypeError, caught by
                # handle_authorization_exceptions and logged through
                # _authorization_failure_log(e) -- the attributed line
                # issue 4069 added so a rejection can be joined to the
                # 'API request parsed' and audit records by request-id.
                # Answering directly (decision D23) dropped that unless
                # it is emitted here instead; suppress_traceback=True
                # because there is no exception in flight to log a
                # traceback for.
                _request_rejection_log().info('API request rejected as malformed')
                return sf_api.error(
                    400, 'the request body must be a JSON object',
                    suppress_traceback=True)

            # A body key with the same name as a URL path parameter
            # overwrites it. Recorded here rather than in the validator
            # because this decorator is applied outside it and so runs
            # first: by the time the validator sees kwargs the overwrite
            # has happened and is indistinguishable from a path
            # parameter which simply had that value (decision D12).
            #
            # The 'uuid' -> 'passed_uuid' remap which used to live here
            # was not the dodge decision D8 cites it as. 'passed_uuid'
            # occurred nowhere else in the tree, so no handler accepted
            # it and a body 'uuid' was a guaranteed 400 carrying
            # interpreter text on every endpoint in the API. Dropped, so
            # a body 'uuid' is now an undeclared parameter like any
            # other and is reported as one (decision D11).
            collisions = set(j) & set(kwargs)
            if collisions:
                try:
                    setattr(flask.g, validation.BODY_PATH_COLLISIONS,
                            collisions)
                except RuntimeError:
                    # No application context. Losing the record is
                    # survivable; replacing the request is not.
                    pass
            kwargs.update(j)

        formatted_headers = []
        for header in flask.request.headers:
            formatted_headers.append(str(header))

        # The body has just been merged into kwargs, so on a credential
        # carrying route kwargs now holds the credential. Drop the lot
        # rather than naming fields, for the reasons on
        # handles_credentials.
        if handles_credentials():
            kwargs_log = {'body': REDACTED_BODY}
        else:
            # Ensure key does not appear in logs
            kwargs_log = kwargs.copy()
            if 'key' in kwargs_log:
                kwargs_log['key'] = '*****'

            # Redact a password if any
            if 'password' in kwargs_log:
                kwargs_log['password'] = '*****'

        # Redact the JWT auth token in headers as well
        headers_log = dict(flask.request.headers)
        if 'Authorization' in headers_log:
            headers_log['Authorization'] = 'Bearer *****'

        # The identity on the presented token, which this wrapper reads
        # for the log rather than for authorisation. It is legitimately
        # absent on an unprotected path, and the reader says why when it
        # is absent for any other reason.
        identity = identity_from_request()

        try:
            setattr(flask.g, REQUEST_IDENTITY, identity)
        except RuntimeError:
            pass

        log = LOG.with_fields({
            'request-id': flask.request.environ.get('FLASK_REQUEST_ID', 'none'),
            'identity': identity,
            'method': flask.request.method,
            'url': flask.request.url,
            'path': flask.request.path,
            'args': args,
            'kwargs': kwargs_log,
            'headers': headers_log
        })
        # Emitted at DEBUG, so it stays in the node's journal and off
        # the shipped log stream. This line carries the full headers,
        # arguments and body of every request, and at one per request it
        # was a quarter of sfcbr's whole log stream (issue 4602) -- the
        # reasoning which already demoted it for HEALTH_PROBE_PATHS
        # applies to every high-rate caller, and most API traffic is
        # machine-to-machine polling. What survives at INFO is the one
        # line summary app.py's log_response_info emits per request, and
        # the audit events, which are unchanged.
        log.debug('API request parsed')

        return func(*args, **kwargs)

    return wrapper


def redirect_to_root_clearing_jwt() -> flask.Response:
    # Send a browser back to the root URL with its now useless JWT
    # cookies cleared. flask.redirect() is declared as returning
    # werkzeug's Response, but unset_jwt_cookies() requires flask's
    # subclass of it. make_response() coerces the redirect to the
    # application's response class -- which is what a redirect built
    # inside a request context already is at runtime -- so the object
    # genuinely is the type the callee asks for rather than being cast
    # into shape.
    resp = flask.make_response(flask.redirect('/', code=302))
    unset_jwt_cookies(resp)
    return resp


def _request_rejection_log(fields=None):
    """A logger carrying the attribution a rejected request needs.

    The record emitted here is the only one saying *why* a request was
    rejected, and without the request-id it cannot be joined to the
    'API request parsed' and audit records which say *which* request it
    was (issue 4069). This is the common attribution every rejection
    site needs; _authorization_failure_log below layers an exception's
    class and message on top of it, and a site with no exception in
    flight -- log_request's non-object-body 400 -- calls this directly.
    """
    base_fields = {
        'request-id': flask.request.environ.get('FLASK_REQUEST_ID', 'none'),
        'method': flask.request.method,
        'path': flask.request.path,
        'remote-address': flask.request.remote_addr,
    }
    if fields:
        base_fields.update(fields)
    return LOG.with_fields(base_fields)


def _authorization_failure_log(e: Exception):
    """A logger carrying the attribution a rejected request needs.

    The exception class travels as its own field so an expired token,
    an unparseable one and a revoked one are distinguishable in a query
    rather than only by message text.
    """
    return _request_rejection_log(
        {'error-class': type(e).__name__, 'error': str(e)})


def handle_authorization_exceptions(func):
    # NOTE(mikal): this wrapper catches authorization conditions and
    # nothing else -- the ten JWT exception classes below, covering a
    # token which cannot be decoded, one which has expired, and the
    # assorted ways flask_jwt_extended reports a token which is
    # structurally fine but not acceptable. Like _reject_token, they
    # are all logged at INFO: every rejection here is caused by the
    # credential the client presented, which is an expected client
    # condition and not a cluster fault, so none of them should be
    # paging anyone (issue 3606).
    #
    # TypeError used to be caught here too, and answered as a 400
    # carrying str(e). It is not an authorization condition, and
    # nothing in flask_jwt_extended or PyJWT signals one with it: the
    # arm existed because a handler called with a body key it does not
    # accept raises TypeError, and a 400 was a better answer than a
    # 500 in the absence of a validation layer. That layer now exists
    # (validate_request), so an undeclared body key is refused by name
    # before the handler is reached, and the workaround has been
    # deleted. What is left behind it is a genuine handler-internal
    # TypeError, which is a server fault and is now recorded and
    # answered as one.
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)

        except DecodeError as e:
            # Send a more informative message than 'Not enough segments'. If this
            # is a web browser, redirect them back to the root URL. Otherwise just
            # return a 401.
            log = _authorization_failure_log(e)
            if flask.request.headers.get('Accept', 'text/html').find('text/html') != -1:
                log.info('Undecodable JWT, redirecting browser to root')
                return redirect_to_root_clearing_jwt()
            log.info('API request rejected, undecodable JWT')
            return sf_api.error(401, 'invalid JWT in Authorization header',
                                suppress_traceback=True)

        except ExpiredSignatureError as e:
            # The JWT looked valid, except it has expired. If this is a web
            # browser, redirect them back to the root URL. Otherwise just return
            # a 401.
            log = _authorization_failure_log(e)
            if flask.request.headers.get('Accept', 'text/html').find('text/html') != -1:
                log.info('Expired JWT, redirecting browser to root')
                return redirect_to_root_clearing_jwt()
            log.info('API request rejected, expired JWT')
            return sf_api.error(401, str(e), suppress_traceback=True)

        except (JWTDecodeError,
                NoAuthorizationError,
                InvalidHeaderError,
                WrongTokenError,
                RevokedTokenError,
                FreshTokenRequired,
                CSRFError,
                PyJWTError,
                ) as e:
            _authorization_failure_log(e).info('API request rejected, JWT authorization failed')
            return sf_api.error(401, str(e), suppress_traceback=True)

    return wrapper


def handle_database_unavailable(func):
    # An unreachable or failing database must surface to clients as a
    # 503, never as an authentication or "object not found" failure:
    # the auth path treating an unreadable namespace key set as a 401
    # 'JWT token uses non-existent key' sent clients into
    # re-authentication loops and misdirected diagnosis towards key
    # rotation (issue 3522, the auth-path variant of issue 3373). This
    # sits below record_exception in the decorator stack so a database
    # outage answers each request with a clean 503 rather than
    # recording a server exception per request for the duration.
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except exceptions.UnservableFilterCriteria as e:
            # A find asked for a filter its table cannot serve. That is
            # a caller bug which no retry fixes, so it is a 400 rather
            # than a 503 or an unqualified 500, matching the database
            # servicer's INVALID_ARGUMENT for the same refusal. No
            # handler can produce it today; this is where one would.
            LOG.with_fields({
                'method': flask.request.method,
                'path': flask.request.path,
                'error': str(e)}).warning(
                'Refused a filter its table cannot serve')
            return sf_api.error(400, str(e), suppress_traceback=True)
        except exceptions.DatabaseUnavailable as e:
            # The status code is only present on the DatabaseCallFailed
            # subclass, where the tier answered and refused. Logging it
            # is what separates "retry, the tier is restarting" from a
            # 503 for an INVALID_ARGUMENT which will never succeed.
            code = e.code() if isinstance(
                e, exceptions.DatabaseCallFailed) else None
            LOG.with_fields({
                'method': flask.request.method,
                'path': flask.request.path,
                'grpc_status_code': (
                    getattr(code, 'name', str(code)) if code else None),
                'error': str(e)}).error(
                'Database unavailable while handling API request')
            # Retry-After, because 'please retry' with no figure on it
            # leaves every client to invent one, and the two create-path
            # 503s already sent one for the same condition (issue 5030).
            return retryable_error(503, 'database unavailable, please retry')

    return wrapper


def handle_nodelock_unavailable(func):
    # The node's own privileged lock daemon not answering is an
    # infrastructure condition on this node, not a fault in the handler,
    # so it must not escape as an unqualified 500 (issue 4161, the
    # local-socket variant of issue 3743). It is deliberately worded
    # differently from the peer-node case in proxy_request_to_node: no
    # peer is involved, and saying one was would send diagnosis to the
    # wrong machine. Logged at WARNING because the commonest cause is
    # sf-nodelock restarting during a deploy, which is handled and
    # retryable.
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except exceptions.NodeLockUnavailable as e:
            LOG.with_fields({
                'method': flask.request.method,
                'path': flask.request.path,
                'error': str(e)}).warning(
                'Nodelock daemon unavailable while handling API request')
            # Retryable on the same terms as the database outage above,
            # and for a better reason: the commonest cause is this
            # node's own sf-nodelock restarting, which finishes in
            # seconds.
            return retryable_error(
                503,
                'the lock service on the node handling this request is '
                'unavailable, please retry')

    return wrapper


# The flask.g key carrying the correlation fields for a recorded
# exception from the record_exception decorator out to
# suppress_exceptions_to_client, which sits immediately outside it in
# Resource.method_decorators and emits the single log line for the
# event. flask.g is request scoped, so there is no cross-request leak.
_RECORDED_EXCEPTION_FIELDS = 'sf_recorded_exception_fields'


def record_exception(func):
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            # An HTTPException carrying a crafted response is a
            # deliberate abort -- _webargs_error is the one source in
            # this tree -- not a server fault. Recording it would write
            # an exception record for every malformed query parameter.
            # Mirrors the carve-out on the got_request_exception
            # handler in app.py.
            if isinstance(e, HTTPException) and e.response is not None:
                raise

            # suppress_exceptions_to_client wraps this decorator -- it
            # is last in Resource.method_decorators and therefore
            # outermost -- and is guaranteed to log the full detail of
            # anything we re-raise. Recording must therefore not log a
            # second entry for the same event: that pair is exactly the
            # duplicate signature issue 3590 describes, and fixing only
            # ignore_exception would have left the API tier emitting it.
            #
            # Stash the correlation fields so that single 'Server error'
            # line can carry them. Without this the only link from a log
            # line to /srv/shakenfist/exceptions/<hash>.json would be on
            # a DEBUG record, which centralised logging does not ship.
            fields = util_exceptions.record_exception(
                *sys.exc_info(), already_logged=True)
            if fields:
                try:
                    setattr(flask.g, _RECORDED_EXCEPTION_FIELDS, fields)
                except RuntimeError:
                    # No application context. This decorator is only
                    # reached through flask_restful dispatch, so it
                    # should not happen -- but losing the correlation
                    # fields is survivable and replacing the exception
                    # we are about to re-raise is not. That is the
                    # misattribution issue 3433 was about, and it is
                    # why record_exception itself never raises either.
                    pass
            raise e

    return wrapper


def suppress_exceptions_to_client(func):
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            # A deliberate abort carrying a crafted response is returned
            # as that response rather than suppressed into a 500.
            # HTTPException is an Exception subclass, so without this
            # the 400 _webargs_error aborts with would never reach a
            # client -- which is exactly what happened to webargs' own
            # 422 abort for as long as the @use_kwargs sites have
            # existed. Restricted to response-carrying exceptions so a
            # bare abort() somewhere cannot start answering werkzeug's
            # HTML error pages: every response in this API is
            # {"error": ..., "status": ...}, and an abort which wants
            # through this gate has to build one.
            if isinstance(e, HTTPException) and e.response is not None:
                return e.response

            # Attach the exception class, traceback and request context as
            # explicit structured fields. The .exception() call also carries
            # exc_info for the formatter's exception_class / stack_trace
            # enrichment, but 'Server error' records have reached centralised
            # logging without that enrichment (issue 3433), leaving the events
            # unattributable. Explicit fields ride in extra_fields and so
            # survive independently of exc_info handling.
            fields = {
                'exception_class': type(e).__name__,
                'traceback': traceback.format_exc(),
                'method': flask.request.method,
                'path': flask.request.path,
            }

            # Correlation fields for the on-disk record, stashed by the
            # record_exception decorator immediately inside this one.
            # This is the only line shipped for the event, so it is the
            # only place they can ride out (issue 3590).
            fields.update(getattr(flask.g, _RECORDED_EXCEPTION_FIELDS, {}))

            LOG.with_fields(fields).exception('Server error')

            # The body is deliberately opaque. A repr(e) here -- exception
            # class, message, both -- is the same defect as the interpreter
            # text this phase deleted from handle_authorization_exceptions
            # (issue 3612, decision D31): it answers a caller in the
            # implementation's words instead of the API's. The caller is
            # not who the detail is for, and loses nothing that mattered --
            # the log line above and the on-disk record under
            # /srv/shakenfist/exceptions/ both already carry exception_class,
            # the full traceback and the correlation fields, which is more
            # than repr(e) ever put in the response.
            return sf_api.error(500, 'server error', suppress_traceback=True)

    return wrapper


def object_events_response(object_type, object_uuid, limit, event_type):
    """Build the per-object events REST response.

    Shared by the /{instance,artifact,network,node,blob}/<u>/events
    endpoints: each handler does authn / authz / object lookup, then
    delegates the read-and-shape step here so the wire-format change
    only happens in one place.

    limit is read here, for every one of them, because the validation
    layer checks it without converting it: a caller may send "500".
    """
    try:
        limit = validation.declared_integer(limit)
    except marshmallow.ValidationError:
        # Only reachable with API_VALIDATION_MODE at warn or off.
        return sf_api.error(400, 'limit is not an integer', suppress_traceback=True)
    if limit is None:
        limit = 100

    return [
        row.model_dump(mode='json')
        for row in mariadb.get_object_events(
            object_type, object_uuid,
            limit=limit, event_type=event_type)
    ]


def public(func):
    """Mark an endpoint method as deliberately unauthenticated.

    Authentication is applied to every resource method by
    Resource.method_decorators below, so this marker is the only way
    out of it, and every use of it needs justifying in review. There
    should only ever be a handful.

    Apply it as the outermost (topmost) decorator on the method. The
    marker is an attribute read off the bound method at dispatch time,
    and several decorators in this file predate functools.wraps and so
    do not propagate attributes -- being outermost means the marker
    cannot be swallowed by whatever is applied beneath it. The
    structural test in shakenfist/tests/external_api/test_auth_universal.py
    enumerates the routes and will fail if this is ever not true.
    """
    func._sf_public = True
    return func


def scope(family=None, verb=None, name=None):
    """Override the scope derived for an endpoint method.

    Scopes are normally derived from the resource class and the HTTP
    method, so most endpoints need nothing. This annotates the cases
    where that derivation misleads -- a POSTed power action is not
    really a write of the instance -- and it exists so those cases are
    visible at the decoration site and greppable in review.

    Apply it as the outermost decorator, for the same reason
    @public must be: the marker is read off the bound method at
    dispatch and several decorators in this file predate
    functools.wraps. tools/check-endpoint-authentication.sh enforces
    that placement.
    """
    def decorator(func):
        func._sf_scope = {'family': family, 'verb': verb, 'scope': name}
        return func
    return decorator


def _enforce_scope(func, resource_class, override):
    def wrapper(*args, **kwargs):
        required = api_scopes.required_scope(
            resource_class, flask.request.method, override)
        held = get_jwt().get('scopes')

        if not api_scopes.satisfies(held, required):
            resource_name = (resource_class.__name__
                             if resource_class else None)
            LOG.with_fields({
                'required': required,
                'held': held,
                'resource': resource_name
            }).info('Request denied by scope')
            return sf_api.error(
                403, 'token is not scoped for this operation')

        return func(*args, **kwargs)
    return wrapper


def validate_request(func):
    """Check a request against its published parameter declarations.

    PLAN-api-input-validation. While API_VALIDATION_MODE is 'enforce'
    -- the default -- any finding answers 400 in the API error shape,
    naming the parameter. That includes a missing-required finding,
    which used to be recorded and never acted on, because several
    parameters were declared required while omitting them had always
    worked; every declaration which was actually optional has since
    been corrected, so missing-required is refused like any other
    reason now. 'warn' is the operator's rollback and changes
    nothing about any request: it records what it would have refused
    and calls through. app.py emits those records once the response
    status is known in both modes, because whether a finding
    represents a rejection enforcement *introduced* or a status code
    it merely *changed* depends on what the request returned anyway.

    A refusal names the **first** finding only, so a request with
    several problems is fixed one round trip at a time. Every finding
    is emitted to the log either way, so an operator sees the whole
    picture even when the caller does not. Answering with all of them
    would mean deciding on a wire format for a list of errors, which is
    a change to the API's error shape rather than to this layer; no
    caller has asked for it.

    A refused request never reaches a per-method decorator, and
    log_token_use is one of those, so the namespace audit event that a
    well formed request would have written is recorded here instead --
    see _record_refused_token_use.

    First in Resource.method_decorators and so innermost, which puts it
    after authentication (an unauthenticated caller cannot probe the
    schema) and before every per-method decorator. That ordering is
    also why enforcement is a contract change beyond the obvious: a
    request which is both malformed and refers to a missing object is
    answered here rather than by the 404 an arg_is_* decorator would
    have returned.

    Being innermost is also what makes func a bound method, so the
    endpoint class is readable from it without depending on attribute
    propagation through the decorators in this file which predate
    functools.wraps.
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        # The operator's safety valve: if the layer itself is the
        # problem -- log volume from a chatty caller being the
        # foreseeable case -- it can be turned off without a downgrade.
        if config.API_VALIDATION_MODE == 'off':
            return func(*args, **kwargs)

        resource = getattr(func, '__self__', None)
        if resource is None:
            return func(*args, **kwargs)

        compiled = validation.REGISTRY.get(
            (type(resource).__name__, flask.request.method.lower()))
        if compiled is None:
            # Undocumented by design: Root, Livez and Readyz. The list is
            # held closed by test_parameter_declarations.py, so this is
            # not a way for a new endpoint to opt out silently.
            return func(*args, **kwargs)

        # A raw body is bytes of arbitrary size which check() would
        # ignore anyway, so it is never fetched: flask_get_post_body()
        # attempts two full JSON parses of a body that is not JSON
        # before returning nothing, and the upload data path is the
        # API's bulk transfer route. Everything else reads the body
        # log_request already parsed and merged, so validation reports
        # on exactly what the handler receives; the fallback fetch only
        # runs if log_request somehow did not stash one.
        body: dict[str, Any] = {}
        if not compiled.raw_body:
            stashed = getattr(flask.g, validation.PARSED_BODY, None)
            body = (stashed if stashed is not None
                    else sf_api.flask_get_post_body() or {})
        findings = validation.check(
            compiled, body, flask.request.args.to_dict(),
            getattr(flask.g, validation.BODY_PATH_COLLISIONS, set()))
        if not findings:
            return func(*args, **kwargs)

        # Stashed before the enforce decision, so a rejected request
        # still emits its finding lines from the after_request hook --
        # carrying mode=enforce and the 400. Rejecting silently would
        # turn the measurement apparatus off at the exact moment
        # enforcement is switched on, which is when an operator most
        # needs to see which parameter a refused request was refused for.
        try:
            setattr(flask.g, validation.VALIDATION_FINDINGS, findings)
        except RuntimeError:
            pass

        if config.API_VALIDATION_MODE == 'enforce':
            # Every reason code is enforceable, missing-required
            # included (the reason code itself stays, in the log and in
            # findings, so an operator on 'warn' can still tell a
            # required failure from a type one -- only the exemption
            # from rejection is gone).
            if findings:
                first = findings[0]
                _record_refused_token_use(first)
                return sf_api.error(
                    400, '%s: %s' % (first.parameter, first.detail))

        return func(*args, **kwargs)

    # Being first in method_decorators means every entry after this one
    # sees this wrapper rather than the bound method.
    # _authenticate_unless_public reads __self__ for the resource class
    # and _sf_public / _sf_scope for the policy markers, and this file
    # already documents that several of its decorators predate
    # functools.wraps and swallow attributes. functools.wraps above
    # carries the function __dict__, which is where _sf_public,
    # _sf_scope and flasgger's specs_dict live; __self__ is a bound
    # method attribute rather than a dict entry, so it is copied here.
    # Without both, every @public endpoint would start demanding a token
    # and every scope check would lose the class it is scoped to.
    wrapper.__self__ = getattr(func, '__self__', None)  # type: ignore[attr-defined]  # noqa: E501
    return wrapper


def _authenticate_unless_public(func):
    # The method_decorators entry which makes authentication the
    # default. flask_restful applies these to the bound method at
    # dispatch, so this wraps outside every per-method decorator --
    # which is what lets authentication precede the ownership checks
    # that assume an authenticated caller.
    if getattr(func, '_sf_public', False):
        return func

    # The resource instance is available because func is bound. The
    # HTTP method is read from the request rather than from
    # func.__name__, which is unreliable: the per-method decorators in
    # this file predate functools.wraps, so by the time we see it the
    # name is often 'wrapper'.
    instance = getattr(func, '__self__', None)
    resource_class = type(instance) if instance is not None else None
    override = getattr(func, '_sf_scope', None)

    # verify_token wraps the scope check, so the token is proven valid
    # before its claims are trusted to say what it may do.
    return verify_token(_enforce_scope(func, resource_class, override))


class Resource(flask_restful.Resource):
    # Remember that order here matters, the record_exception
    # wrapper deliberately reraises the exception so that
    # generic_wrapper can handle the response after logging.
    #
    # flask_restful applies these in list order with each wrapping the
    # previous, so the LAST entry ends up outermost and therefore runs
    # FIRST. Reading bottom to top gives execution order: exceptions
    # are suppressed and recorded, authorization errors are turned into
    # responses, the request is logged, and only then is the caller
    # authenticated. Authentication is last in that sequence but still
    # ahead of every per-method decorator, so an unauthenticated
    # request never reaches an ownership check.
    method_decorators = [
        validate_request,
        _authenticate_unless_public,
        log_request,
        handle_authorization_exceptions,
        handle_database_unavailable,
        handle_nodelock_unavailable,
        record_exception,
        suppress_exceptions_to_client
        ]
