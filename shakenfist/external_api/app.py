#################################################################################
# DEAR FUTURE ME... The order of decorators on these API methods deeply deeply  #
# matters. We need to verify auth before anything, and we need to fetch things  #
# from the database before we make decisions based on those things. So remember #
# the outer decorator is executed first!                                        #
#                                                                               #
# Additionally, you should use suppress_traceback=True in calls to error()      #
# which exist inside an expected exception block, otherwise we'll log a stray   #
# traceback.                                                                    #
#################################################################################
# To run a local test API, use this command line:
#     SHAKENFIST_MARIADB_HOST=localhost flask \
#         --app shakenfist.external_api.app:app --debug run
import base64
import json
import sys
import time

import flasgger
import flask
import flask_restful
from flask import got_request_exception
from flask_jwt_extended import JWTManager
from flask_request_id import RequestID
from shakenfist_utilities import api as sf_api  # noreorder
from shakenfist_utilities import logs  # noreorder

from shakenfist import constants
from shakenfist import eventlog
from shakenfist.schema.object_types import ObjectType
from shakenfist.config import config
from shakenfist.daemons import daemon
from shakenfist.node import Node
from shakenfist.external_api import admin as api_admin
from shakenfist.external_api import agentoperation as api_agentoperation
from shakenfist.external_api import artifact as api_artifact
from shakenfist.external_api import auth as api_auth
from shakenfist.external_api import blob as api_blob
from shakenfist.external_api import clusteroperation as api_clusteroperation
from shakenfist.external_api import health
from shakenfist.external_api import instance as api_instance
from shakenfist.external_api import interface as api_interface
from shakenfist.external_api import label as api_label
from shakenfist.external_api import network as api_network
from shakenfist.external_api import node as api_node
from shakenfist.external_api import placement as api_placement
from shakenfist.external_api import snapshot as api_snapshot
from shakenfist.external_api import base as api_base
from shakenfist.external_api import upload as api_upload
from shakenfist.external_api import validation
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general


LOG, HANDLER = logs.setup(__name__)
daemon.set_log_level(LOG, 'api')
# The api runs under gunicorn rather than via write_pid_file(), so
# the package-wide level (which quiets the modules the per-module
# set_log_level calls cannot reach, like util.concurrency) is
# applied here at worker import time instead.
daemon.apply_log_level('api')


app = flask.Flask(__name__)
RequestID(app)
api = flask_restful.Api(app, catch_all_404s=False)

# Unwrapped because flask_jwt_extended signs with this value directly.
# Note that this puts the seed into app.config, which several Flask
# debugging surfaces will happily render -- the SecretStr stops at this
# boundary, so nothing here may be logged.
app.config['JWT_SECRET_KEY'] = config.AUTH_SECRET_SEED.get_secret_value()
jwt = JWTManager(app)

swagger = flasgger.Swagger(app, template={
    'swagger': '2.0',
    'info': {
        'title': 'Shaken Fist REST API',
        'description': 'Shaken Fist cluster control via REST API',
        'version': util_general.get_version(),
    },
    'host': config.API_ADVERTISED_HOST,
    'basePath': config.API_ADVERTISED_BASE_PATH,
    # The config field is a space separated list by its own documented
    # contract, but OpenAPI 2.0 requires schemes to be an array of
    # strings, so a default deployment used to publish the invalid
    # schemes: 'http'. Split here rather than retyping the field:
    # changing it to a list would change the environment variable
    # format for every deployment to fix a rendering bug.
    'schemes': config.API_ADVERTISED_HTTP_SCHEMES.split(),
    # Swagger 2.0 has no first class bearer scheme (that arrived in
    # OpenAPI 3); apiKey in the Authorization header is the standard
    # 2.0 idiom for a JWT bearer token. Without this definition the
    # security requirement swagger_helper() attaches to authenticated
    # operations references a scheme the document never defines, so a
    # generated client cannot learn how to authenticate.
    'securityDefinitions': {
        'bearerAuth': {
            'type': 'apiKey',
            'name': 'Authorization',
            'in': 'header',
            'description': 'A JWT token, presented as "Bearer <token>".'
        }
    }
})

# Use our handler to get SF log format (instead of gunicorn's handlers)
app.logger.handlers = [HANDLER]


# Record exceptions that occur during request handling. The method decorators
# in base.Resource catch exceptions raised during method execution, but
# exceptions during Flask-RESTful's JSON response serialization happen after
# the method returns. Flask-RESTful has its own error handling that bypasses
# Flask's @app.errorhandler decorator, so we use the got_request_exception
# signal instead, which fires for all unhandled exceptions.
#
# We only record non-HTTP exceptions (actual errors), not expected HTTP
# responses like 404 Not Found or 401 Unauthorized.
#
# This deliberately does not pass already_logged=True, unlike the
# record_exception decorator in base.py. Flask logs this path itself,
# via app.log_exception() after the signal fires, and we have no way to
# attach the exception_hash to a line we do not emit -- so suppressing
# our WARNING here would take the only correlation fields with it
# (issue 3590). The duplicate is accepted because this signal only sees
# response-serialisation failures, which are rare, rather than the
# per-task volume that motivated the change.
def _record_exception(sender, exception, **extra):
    from werkzeug.exceptions import HTTPException
    if isinstance(exception, HTTPException):
        return
    util_exceptions.record_exception(*sys.exc_info())


got_request_exception.connect(_record_exception, app)


# The failure to resolve is logged at most once per worker. Resolution
# itself is still retried on every request, because a node which is
# missing from the database now may be present later -- but the log
# line is not news a second time, and repeating it per request is how a
# genuinely unresolvable worker buries every other line in its journal.
# It buried the unit tests too: a single test module emitted six
# thousand copies of this warning, none of which said anything the
# first one did not.
_node_uuid_warning_emitted = False


# Registered before every other before_request hook so that the
# per-request summary line below can report a duration even for a
# request one of the body size hooks refuses -- an after_request hook
# still runs for a response a before_request hook returned. monotonic
# rather than wall clock because a duration must not change sign when
# ntp steps the node's clock.
@app.before_request
def record_request_start():
    flask.g.sf_request_start = time.monotonic()


@app.before_request
def resolve_node_uuid():
    """Resolve config.NODE_UUID if not already set.

    Gunicorn workers don't go through Daemon.run(), so NODE_UUID won't be
    populated by _resolve_node_uuid(). We resolve it lazily on the first
    request instead.
    """
    global _node_uuid_warning_emitted

    # Health probes must never touch the database. On a configured node
    # NODE_UUID is already set so this is a no-op anyway, but short-circuit
    # explicitly so the "a /readyz burst makes zero DB calls" guarantee holds
    # unconditionally -- even on a worker whose NODE_UUID is not yet resolved.
    if _is_health_probe():
        return
    if config.NODE_UUID:
        return
    node_uuid = Node._load_persisted_uuid()
    if not node_uuid:
        n = Node.from_db(config.NODE_NAME)
        if n:
            node_uuid = str(n.uuid)
    if node_uuid:
        config.NODE_UUID = node_uuid
        LOG.with_fields({'node_uuid': node_uuid}).info(
            'Resolved node UUID in API worker')
    elif not _node_uuid_warning_emitted:
        _node_uuid_warning_emitted = True
        LOG.warning('Failed to resolve node UUID in API worker')


# The Root endpoint at '/' is hit on every health probe from
# sf-queues (see daemons/daemon.py:health_check_api). Each probe
# would otherwise produce two audit events per worker per cluster
# every few seconds. When this suppression was added that load
# saturated the then-separate sf-eventlog server and pushed every
# event onto the since-removed event_dlq MariaDB path -- see GH
# actions run 26612233454 for the full cascade.
def _is_health_probe():
    return flask.request.path in api_base.HEALTH_PROBE_PATHS


# Which routes carry credentials, and why their bodies are dropped
# instead of redacted, is documented on api_base.handles_credentials.
# It lives in base.py because base.py's log_request needs the same
# answer, and two copies of this predicate would eventually disagree.
#
# Two redactions hang off this one predicate, and now that validation
# refuses bad requests rather than only logging them, they hold each
# other up. A validation refusal puts the offending parameter's *name* -- which a buggy
# caller can put secret-bearing material into, which is why
# log_validation_findings redacts it on these routes -- verbatim into
# the response body. The name stays out of the log stream only because
# log_response_info below drops the whole body on the same predicate.
# Narrowing either redaction without the other reopens the leak.
_handles_credentials = api_base.handles_credentials
REDACTED_BODY = api_base.REDACTED_BODY


# The unauthenticated routes which take a body, each of which carries
# exactly one identity token, so one limit sized for a token covers
# both. /auth/federated trades a workload's token for the one key its
# mapping rule names; /auth/login trades a person's for every key their
# identity is entitled to. GET /auth/login is the same path with no
# body, which the content-length branch below handles.
#
# A set rather than a prefix test on '/auth/'. POST /auth sends a
# namespace key, and the rest of the family is behind authentication
# with bodies this limit is not sized for -- a mapping rule's bound
# claims, for instance. Naming the two routes means a route added to
# the family later does not silently inherit a cap chosen for a JWT.
FEDERATED_BODY_PATHS = frozenset({'/auth/federated', '/auth/login'})


# Registered before log_request_info on purpose. These endpoints' own
# size checks cannot protect them: by the time a flask_restful method
# runs, log_request has already called get_json(force=True) and parsed
# the whole thing. The refusal has to happen here, ahead of every
# reader of the body, or it is not a refusal at all.
#
# A body with no declared length is refused rather than measured.
# content_length is None for chunked transfer encoding, so treating
# "unknown" as "small enough" would let anyone opt out of the limit by
# setting a header. 411 is the honest answer: send a Content-Length.
@app.before_request
def limit_federated_body_size():
    if flask.request.path not in FEDERATED_BODY_PATHS:
        return

    if flask.request.content_length is None:
        if flask.request.method in ('GET', 'HEAD', 'OPTIONS'):
            return
        return sf_api.error(411, 'a content-length is required')

    if flask.request.content_length > config.FEDERATION_MAX_TOKEN_BYTES:
        return sf_api.error(413, 'request body too large')


# The url rules whose endpoints declare the raw request body
# (api_base.RAW_BODY_PARAMETER with type 'binary') and so legitimately
# receive bodies far larger than any JSON request -- an upload arrives
# as a sequence of multi-megabyte binary chunks streamed to disk, never
# parsed. Keyed by matched url rule rather than by path prefix so an
# exemption cannot cover a route it never meant to.
# test_body_size_limit.py derives the raw-body routes from the
# published specification and fails if this set drifts from them.
RAW_BODY_URL_RULES = frozenset({'/upload/<upload_uuid>'})


# The general request body cap: the same shape as
# limit_federated_body_size above, applied to every route rather than
# one, and registered ahead of every reader of the body for the same
# reason -- by the time a flask_restful method runs, log_request has
# already parsed the whole body and the validation pass has walked
# everything the parse produced. The validation layer bounds what it
# emits but nothing bounded what it consumed: a 2MB body of malformed
# nested elements cost about two seconds inside validation.check() per
# gunicorn worker (issue 4249). Authentication has not run yet, which
# is the point -- parsing an oversized body is work done on the
# sender's behalf.
#
# Unlike the federated hook, a missing content-length is only refused
# when the request claims a body to measure (a Transfer-Encoding
# header): a bodyless request with no declared length is fine, and
# refusing it would break every client that POSTs without a body.
@app.before_request
def limit_request_body_size():
    rule = flask.request.url_rule
    if rule is not None and rule.rule in RAW_BODY_URL_RULES:
        return

    if flask.request.content_length is None:
        if flask.request.headers.get('Transfer-Encoding'):
            return sf_api.error(411, 'a content-length is required')
        return

    if flask.request.content_length > config.API_MAX_REQUEST_BODY_BYTES:
        return sf_api.error(413, 'request body too large')


@app.before_request
def log_request_info():
    if _is_health_probe():
        return

    if _handles_credentials():
        body = REDACTED_BODY
    elif not flask.request.content_length:
        body = ''
    elif flask.request.content_length > 1024:
        body = '...body not logged as greater than 1kb...'
    else:
        body = flask.request.get_json(silent=True)
        if not body:
            body = 'base64:%s' % base64.b64encode(flask.request.get_data())

    eventlog.add_event(
        constants.EVENT_TYPE_AUDIT, ObjectType.API_REQUESTS,
        flask.request.environ.get('FLASK_REQUEST_ID', 'none'),
        '%s api request received' % flask.request.method, extra={
            'url': str(flask.request.url),
            'body': str(body)
        }, log_as_debug=True)


@app.after_request
def log_response_info(response):
    if _is_health_probe():
        return response

    if _handles_credentials():
        body = REDACTED_BODY
    elif response.is_streamed:
        body = '...body not logged as it is streamed...'
    elif response.direct_passthrough:
        body = '...body not logged as response is streaming...'
    elif response.content_length > 1024:
        body = '...body not logged as greater than 1kb...'
    else:
        body = response.get_data()

        try:
            body = json.loads(body)
        except ValueError:
            ...

        try:
            body = str(body)
        except TypeError:
            body = 'base64:%s' % base64.b64encode(body)

    eventlog.add_event(
        constants.EVENT_TYPE_AUDIT, ObjectType.API_REQUESTS,
        flask.request.environ.get('FLASK_REQUEST_ID', 'none'),
        '%s api response sent' % flask.request.method, extra={
            'status': response.status_code,
            'body': body
        }, log_as_debug=True)

    _log_request_summary(response)
    return response


# The one line an external request leaves in the shipped log stream.
#
# It replaces four INFO lines per request -- the request and response
# audit event echoes above, log_token_use's token use echo, and
# log_request's 'API request parsed' -- which together were about a
# third of sfcbr's log stream, 1,247MB a day against an 800MB budget,
# while saying nothing the events table did not already hold (issue
# 4602). Those four are all still recorded: the events are written to
# MariaDB unchanged, and their echoes plus the parsed line are emitted
# at DEBUG, which journald keeps and the Loki shipper drops.
#
# Deliberately short. Headers, bodies and arguments are what made the
# displaced lines large, and they are the part an operator wants only
# when debugging a specific request -- which is what the DEBUG lines and
# the events are for. The route template travels alongside the concrete
# path so that traffic aggregates by endpoint rather than by uuid, the
# same field contract log_validation_findings publishes.
#
# Not reached when a request dies in a way Flask does not turn into a
# response, since after_request hooks are skipped then; the exception
# record and its ERROR line are the trail in that case.
def _log_request_summary(response):
    start = flask.g.get('sf_request_start')
    rule = flask.request.url_rule

    LOG.with_fields({
        'request-id': flask.request.environ.get('FLASK_REQUEST_ID', 'none'),
        'identity': flask.g.get(api_base.REQUEST_IDENTITY),
        'method': flask.request.method,
        'path': flask.request.path,
        'route': rule.rule if rule is not None else None,
        'status': response.status_code,
        'duration': (time.monotonic() - start) if start is not None else None
    }).info('API request handled')


# The machine searchable API capability list, as a mapping of family
# to the capability tokens that family advertises.
#
# This is data rather than markup because it is a contract. A client
# feature-detects a server-side capability by looking for its token
# here and nowhere else, so a capability that ships without its token
# is invisible to every client -- which is exactly what happened to
# namespace-claims, whose token shipped later than its endpoints
# because nothing enumerated this list or pinned it in a test. Keeping the tokens in a dict means the
# list can be diffed, iterated and asserted on; test_root.py pins it.
#
# Tokens are append-only in practice: removing one silently changes
# behaviour in released clients, which match on substring presence.
#
# A client's view of this list can be one rolling deploy stale: the
# official client fetches the root page once per Client object, so
# during a rolling sf-api upgrade it can learn a token from an
# already-upgraded worker and then send the gated parameter to a
# worker which does not declare it yet. That is accepted (issue 4076)
# rather than engineered around, because the stale request fails
# safely: the enforce-mode validation layer refuses an undeclared
# body key with a 400 naming the parameter before any handler runs,
# and the same request succeeds once the rollout completes. Two
# consequences for anyone adding a token which gates request
# *validity* rather than a feature the client can decline to use:
# the refusal is the backstop, so do not weaken it by silently
# dropping undeclared keys (PLAN-api-input-validation chose refusal
# deliberately); and a token must only ever gate *new* parameters --
# one which changed the meaning of an already-accepted parameter
# would misfire across that window instead of being refused.
#
# A token whose endpoint only functions under some cluster configuration
# must be declared as a ConditionalCapability rather than a plain string,
# so that it is advertised exactly when the endpoint can honour it.
class ConditionalCapability:
    """A capability token advertised only while its predicate holds.

    The root page is a client's only feature-detection channel, so a
    static token for an endpoint that 404s under the cluster's actual
    configuration sends every probing client down a path the cluster
    cannot honour, with no fallback (issue 4003: vdi-console-proxy was
    advertised on Kerbside-less clusters, so vdiconsole died on the
    endpoint's own 404 instead of degrading to the direct .vv path).
    The predicate must read the same config value the endpoint's guard
    reads, and is evaluated on every render.
    """

    def __init__(self, token, predicate):
        self.token = token
        self.predicate = predicate

    def advertised(self):
        return bool(self.predicate())


API_CAPABILITIES = {
    'admin': [
        'cluster-cacert', 'cluster-resources', 'vdi-token-pubkey',
        # Three separate reads, advertised separately: cluster-capacity
        # is the cluster_capacity key of /admin/resources,
        # cluster-resources-excluded its excluded key, and cluster-claims
        # the cross-namespace /admin/claims listing. A client meeting a
        # server without one can say so rather than guess.
        'cluster-capacity', 'cluster-resources-excluded', 'cluster-claims'],
    'agent-operations': [
        'agentoperations-crud', 'instance-agentoperations',
        'instance-agentoperations-all', 'agentoperations-put-with-mode',
        # agentoperations-octal-mode says that a digit string in
        # agent/put's mode is read as octal, the way chmod reads one.
        # A server without this token read it as base ten, so '644'
        # asked for 0o1204 there and a client which wants 0o644 has to
        # send the decimal spelling of it instead.
        'agentoperations-octal-mode'],
    'artifacts': [
        'artifact-metadata', 'artifact-upload-types',
        'artifact-clusteroperations',
        # artifact-version-retention says that every entry of an
        # artifact's blobs dict, and every entry of its versions
        # listing, carries a retention value -- and so that an artifact
        # holding more versions than its max_versions says why: whether
        # healthy instances pin the surplus (naming them in retained_by)
        # or the cluster could not tell. A client which does not see
        # this token has only reference_count to reason with, which
        # reads zero for exactly the version retention is protecting.
        'artifact-version-retention'],
    'auth': [
        'trusted-issuers',
        'generated-key-secrets',
        # scope-enforcement lets a client tell whether a 403 means
        # "your token is not scoped for this" on this cluster, or
        # something else entirely.
        'scope-enforcement',
        # mapping-rules and federated-exchange are advertised
        # separately: a client can be told which rules exist without
        # the cluster necessarily accepting exchanges yet.
        'mapping-rules',
        'federated-exchange',
        # issuer-discovery says that this cluster will fetch an
        # issuer's OpenID Connect discovery document: that jwks_uri is
        # optional on issuer create and update, that client_id and
        # oidc_scopes may be set, and that
        # POST /auth/issuers/<name>/discover exists. A client which
        # cannot see this token has to keep demanding a jwks_uri from
        # whoever is configuring an issuer, because against an older
        # server omitting one is a 400 rather than a fetch.
        'issuer-discovery',
        # human-login-metadata says that GET /auth/login exists, which
        # is how a client decides whether this cluster offers human
        # login at all: it is the only unauthenticated read of which
        # issuers are login capable, and an empty list from it is a
        # different answer to a 404 from a server which predates it.
        'human-login-metadata',
        # human-login says that POST /auth/login exists: that this
        # server will take a person's identity token and answer with
        # every namespace key their claims entitle them to, rather than
        # requiring one targeted exchange per namespace against a
        # mapping rule the person has no way to name. Separate from
        # human-login-metadata because the two arrived separately and a
        # client meeting only the metadata half can still run a flow
        # and then fall back to the targeted exchange, where a client
        # which assumed the mint from the issuer list would post a
        # token to a route that 404s.
        'human-login',
        # namespace-claims advertises the claim CRUD surface. A client
        # cannot feature-detect it any other way, so a client that
        # checks this capability can degrade to unclaimed behaviour
        # against a cluster that predates it. Client verbs for claims
        # are client-python issue 364 (see PLAN-scheduler-reservations.md);
        # the server-side advertisement is an obligation regardless of
        # whether a client has caught up yet.
        'namespace-claims',
        # claim-shape-holds advertises shape holds: the holds
        # sub-resource of a claim (POST and GET on
        # .../claims/<claim_ref>/holds, DELETE on .../holds/<hold_ref>),
        # the optional hold parameter on POST /instances and its 404 and
        # 409 refusals, and the capacity_held refusal stage a create can
        # be answered with once held room is what refused it. It also
        # means claim and booking refusals carry the stage contract: a
        # capacity refusal of a claim request publishes stage,
        # transient, a dimensions array and, when transient, a
        # Retry-After, and a create which names a hold whose node the
        # walk dropped is a 507 naming that stage or a 409 with reason
        # node_not_a_candidate. Additive to existing bodies, so no
        # token of its own. One token
        # for all of it, because a client with no holds has no reason to
        # send a hold and a client that checks this before booking has
        # checked everything it needs. A client that does not see it
        # degrades to today's aggregate-claim behaviour: a claim is room
        # somewhere in the cluster, a create is placed wherever the
        # scheduler chooses, and no refusal carries the held stage.
        'claim-shape-holds',
        # namespace-events and namespace-claim-events are the two
        # per-object events endpoints this family serves. They are
        # advertised separately because they are separate reads: a
        # claim's events die with the claim, so what a namespace's
        # capacity did over time is only ever complete on the
        # namespace, and a client calibrating a claim needs to know it
        # can ask for both.
        'namespace-events', 'namespace-claim-events',
        # namespace-key-metadata says that a key's own properties can be
        # read back: that GET on a single key route exists, and that the
        # keys listing takes detail=true and then answers with one object
        # per key instead of a list of names. One token for the pair,
        # because they arrive together and a client has no use for either
        # without the other. It also promises two things about what comes
        # back: the detailed listing includes keys which have already
        # expired, which the bare listing omits, and provenance is served
        # only to a caller in the system namespace -- so a client which
        # does not see that field must not conclude the key has no
        # provenance.
        'namespace-key-metadata'],
    'blobs': [
        'blob-metadata', 'blob-search-by-hash', 'blob-data-limit',
        'blob-hash-sha1', 'blob-hash-sha256', 'blob-hash-xxh128',
        'blob-events', 'blob-checksums', 'blob-single-checksum'],
    'cluster-operations': [
        'get-cluster-operations', 'cluster-operation-chain',
        'cluster-operations-by-target',
        # object-pending-operations advertises both the has_pending_operations
        # field on object views and that the per-object /clusteroperations
        # listings report every op targeting the object, each with an
        # observational key.
        'object-pending-operations'],
    'events': ['events-by-type'],
    'instances': [
        'pure-affinity', 'spice-vdi-console', 'vdi-console-helper',
        # vdi-console-proxy is gated on the same config value the
        # /vdiconsoleproxy endpoint's own guard reads: with KERBSIDE_URL
        # unset the endpoint 404s, and a client that sees the token takes
        # the proxy path instead of falling back to the direct .vv.
        ConditionalCapability(
            'vdi-console-proxy', lambda: config.KERBSIDE_URL),
        'instance-put-blob', 'instance-execute',
        'instance-get', 'instance-screenshot',
        # instance-console-keys names POST /instances/<ref>/console/keys,
        # which types at the guest's console. A client cannot feature
        # detect it any other way, and the type-and-screenshot loop it
        # exists for is only scriptable over the API once both halves
        # are there.
        'instance-console-keys', 'get-instance-namespace',
        'hot-plug-interface', 'include-queued-agent-operations',
        'instance-clusteroperations',
        # agentoperation-deadlines names, as a set, the parameters a
        # client can send once it sees this token: deadline_seconds on
        # instance-put-blob, instance-execute and instance-get, and
        # progress_timeout_seconds on instance-put-blob and
        # instance-get only -- instance-execute deliberately refuses
        # it. Without the token a new client cannot tell these
        # parameters exist and must not send them.
        'agentoperation-deadlines',
        # agentoperation-dependencies names the depends_on and runs_after
        # parameters, which all three of instance-put-blob, instance-get and
        # instance-execute accept: unlike the timing parameters there is no
        # agent operation for which an edge is meaningless. Without the token
        # a new client cannot tell the parameters exist and must not send
        # them. It is also what makes the abort terminal state safe to emit,
        # because an operation can only reach abort if the client which
        # created it declared a dependency, and a client which declared one
        # read this token first. The dispatcher evaluates the edges, so a
        # server which advertises the token also aborts a dependent whose
        # depends_on dependency failed, and a client waiting on such an
        # operation must treat abort as terminal.
        #
        # This node advertises the token, but sf-database is what writes an
        # edge to MariaDB, so during an upgrade the database tier has to go
        # first. A new sf-api against an older sf-database accepts the
        # parameters, answers 200, and stores empty edge lists, because the
        # fields it sends are unknown to the older service and are dropped.
        # See the agent operation section of the database operator guide.
        'agentoperation-dependencies',
        # agentoperation-dependency-require-success names the
        # require_success field on a depends_on edge, which makes the edge
        # satisfied only if the dependency's commands exited zero. A token
        # of its own rather than part of the one above, because the default
        # is the opposite -- a dependency which completed satisfies an edge
        # whatever its commands exited with (issue #5091) -- so a client
        # which could not tell the two apart would believe it had asked for
        # the stronger edge and get the weaker one.
        'agentoperation-dependency-require-success',
        # placement-query tells a client it can ask POST /placement
        # whether a set of instance shapes would fit the cluster now,
        # and therefore that it need not rebuild the scheduler's
        # per-node checks from the cluster resource summary to guess.
        # In this family rather than with the administrative capacity
        # reads because any authenticated caller may ask: what admin
        # buys is the per-node half of the answer, not the question. A
        # client which does not see the token must not send the
        # request, because it has no other way to tell a cluster which
        # predates the endpoint from one which refused it.
        'placement-query'],
    'networks': [
        'list-addresses', 'route-addresses', 'get-network-namespace',
        'provide-dns', 'extra-dns-entries', 'network-clusteroperations',
        'network-delete-async',
        # reserve-addresses advertises that a caller can hold a
        # specific address in a network against something the cluster
        # does not manage. Without the token a client cannot tell a
        # cluster which refuses the reservation from one which never
        # offered it, and would hand the address out from the pool.
        'reserve-addresses'],
    'networkinterfaces': ['interface-metadata'],
    'nodes': ['node-get', 'node-metadata', 'node-process-metrics'],
}


def advertised_capabilities():
    """API_CAPABILITIES resolved to the plain tokens currently advertised.

    Conditional tokens whose predicate does not hold are omitted; the
    rest are flattened to their token strings.
    """
    return {
        family: [
            token.token if isinstance(token, ConditionalCapability)
            else token
            for token in tokens
            if not isinstance(token, ConditionalCapability)
            or token.advertised()]
        for family, tokens in API_CAPABILITIES.items()}


def render_capabilities():
    """Render the advertised capabilities as the root page's list items."""
    return ''.join(
        '<li>%s: %s</li>' % (family, ', '.join(tokens))
        for family, tokens in advertised_capabilities().items())


class Root(api_base.Resource):
    @api_base.public
    def get(self):
        resp = flask.Response(
            ('<html><head><title>Shaken Fist REST API service</title></head>'
             '<body><h1>Shaken Fist REST API service</h1>'
             '<p>You might be interested in the <a href="/apidocs">apidocs</a>.</p>'
             '<p>Machine searchable API capabilities:</p><ul>'
             + render_capabilities() +
             '</ul></p></body></html>'),
            mimetype='text/html')
        resp.status_code = 200
        return resp


class Livez(api_base.Resource):
    # Unauthenticated: liveness means "this worker process is serving HTTP".
    # It deliberately does not check any downstream dependency, so a healthy
    # but not-yet-ready worker is not killed by an orchestrator liveness probe.
    @api_base.public
    def get(self):
        resp = flask.Response('ok', mimetype='text/plain')
        resp.status_code = 200
        return resp


class Readyz(api_base.Resource):
    # Unauthenticated: readiness reflects whether this worker should receive
    # traffic. health.is_ready() already returns False when the worker is
    # draining or its cached readiness state is stale.
    @api_base.public
    def get(self):
        if health.is_ready():
            return flask.Response('ready', mimetype='text/plain', status=200)
        return flask.Response('not ready', mimetype='text/plain', status=503)


# TODO(mikal): we are inconsistent in this interface. Elsewhere the object type
# is always singular, here its a mix. We should move all of these to the
# singular form for consistency.
api.add_resource(Root, '/')
api.add_resource(Livez, '/livez')
api.add_resource(Readyz, '/readyz')
# Same Resource on a second path; flask-restful derives the endpoint name from
# the class, so an explicit endpoint avoids a duplicate-endpoint collision.
api.add_resource(Readyz, '/healthz', endpoint='healthz')

api.add_resource(api_admin.AdminLocksEndpoint, '/admin/locks')
api.add_resource(api_admin.AdminClusterCaCertificateEndpoint, '/admin/cacert')
api.add_resource(api_admin.AdminVDITokenPublicKeyEndpoint,
                 '/admin/vditokenpubkey')
api.add_resource(api_admin.AdminResourcesEndpoint, '/admin/resources')
api.add_resource(api_admin.AdminClaimsEndpoint, '/admin/claims')

api.add_resource(api_artifact.ArtifactEndpoint, '/artifacts/<artifact_ref>')
api.add_resource(api_artifact.ArtifactsEndpoint, '/artifacts')
api.add_resource(api_artifact.ArtifactUploadEndpoint,
                 '/artifacts/upload/<artifact_name>')
api.add_resource(api_artifact.ArtifactEventsEndpoint,
                 '/artifacts/<artifact_ref>/events')
api.add_resource(api_artifact.ArtifactMetadatasEndpoint,
                 '/artifacts/<artifact_ref>/metadata')
api.add_resource(api_artifact.ArtifactMetadataEndpoint,
                 '/artifacts/<artifact_ref>/metadata/<key>')
api.add_resource(api_artifact.ArtifactShareEndpoint,
                 '/artifacts/<artifact_ref>/share')
api.add_resource(api_artifact.ArtifactUnshareEndpoint,
                 '/artifacts/<artifact_ref>/unshare')
api.add_resource(api_artifact.ArtifactVersionsEndpoint,
                 '/artifacts/<artifact_ref>/versions')
api.add_resource(api_artifact.ArtifactVersionEndpoint,
                 '/artifacts/<artifact_ref>/versions/<version_id>')
api.add_resource(api_artifact.ArtifactOutstandingOperationsEndpoint,
                 '/artifacts/<artifact_ref>/clusteroperations')

api.add_resource(api_agentoperation.AgentOperationEndpoint,
                 '/agentoperations/<operation_uuid>')

api.add_resource(api_auth.AuthEndpoint, '/auth')
api.add_resource(api_auth.AuthNamespacesEndpoint, '/auth/namespaces')
api.add_resource(api_auth.AuthNamespaceEndpoint,
                 '/auth/namespaces/<namespace>')
api.add_resource(api_auth.AuthNamespaceEventsEndpoint,
                 '/auth/namespaces/<namespace>/events')
api.add_resource(api_auth.AuthIssuersEndpoint, '/auth/issuers')
api.add_resource(api_auth.AuthIssuerEndpoint,
                 '/auth/issuers/<issuer_name>')
api.add_resource(api_auth.AuthIssuerDiscoverEndpoint,
                 '/auth/issuers/<issuer_name>/discover')
api.add_resource(api_auth.AuthLoginEndpoint, '/auth/login')
api.add_resource(api_auth.AuthNamespaceKeysEndpoint,
                 '/auth/namespaces/<namespace>/keys')
api.add_resource(api_auth.AuthNamespaceKeyEndpoint,
                 '/auth/namespaces/<namespace>/keys/<key_name>')
api.add_resource(api_auth.AuthFederatedEndpoint, '/auth/federated')
api.add_resource(api_auth.AuthNamespaceRulesEndpoint,
                 '/auth/namespaces/<namespace>/rules')
api.add_resource(api_auth.AuthNamespaceRuleEndpoint,
                 '/auth/namespaces/<namespace>/rules/<rule_name>')
api.add_resource(api_auth.AuthNamespaceClaimsEndpoint,
                 '/auth/namespaces/<namespace>/claims')
api.add_resource(api_auth.AuthNamespaceClaimEndpoint,
                 '/auth/namespaces/<namespace>/claims/<claim_ref>')
api.add_resource(api_auth.AuthNamespaceClaimEventsEndpoint,
                 '/auth/namespaces/<namespace>/claims/<claim_ref>/events')
api.add_resource(api_auth.AuthNamespaceClaimHoldsEndpoint,
                 '/auth/namespaces/<namespace>/claims/<claim_ref>/holds')
api.add_resource(api_auth.AuthNamespaceClaimHoldEndpoint,
                 '/auth/namespaces/<namespace>/claims/<claim_ref>/holds/'
                 '<hold_ref>')
api.add_resource(api_auth.AuthMetadatasEndpoint,
                 '/auth/namespaces/<namespace>/metadata')
api.add_resource(api_auth.AuthMetadataEndpoint,
                 '/auth/namespaces/<namespace>/metadata/<key>')
api.add_resource(api_auth.AuthNamespaceTrustsEndpoint,
                 '/auth/namespaces/<namespace>/trust')
api.add_resource(api_auth.AuthNamespaceTrustEndpoint,
                 '/auth/namespaces/<namespace>/trust/<external_namespace>')

api.add_resource(api_blob.BlobsEndpoint, '/blobs')
api.add_resource(api_blob.BlobEndpoint, '/blobs/<blob_uuid>')
api.add_resource(api_blob.BlobDataEndpoint, '/blobs/<blob_uuid>/data')
api.add_resource(api_blob.BlobEventsEndpoint, '/blobs/<blob_uuid>/events')
api.add_resource(api_blob.BlobChecksumEndpoint,
                 '/blobs/<blob_uuid>/checksum/<algorithm>')
api.add_resource(api_blob.BlobChecksumsEndpoint, '/blob_checksums/<algorithm>/<hash>')
api.add_resource(api_blob.BlobMetadatasEndpoint, '/blobs/<blob_uuid>/metadata')
api.add_resource(api_blob.BlobMetadataEndpoint, '/blobs/<blob_uuid>/metadata/<key>')

api.add_resource(api_clusteroperation.ClusterOperationEndpoint,
                 '/clusteroperations/<operation_type>/<operation_uuid>')
api.add_resource(api_clusteroperation.ClusterOperationChainEndpoint,
                 '/clusteroperations/<op_uuid>/chain')
api.add_resource(api_clusteroperation.ClusterOperationsEndpoint,
                 '/clusteroperations')

api.add_resource(api_instance.InstancesEndpoint, '/instances')
api.add_resource(api_instance.InstanceEndpoint, '/instances/<instance_ref>')
api.add_resource(api_instance.InstanceEventsEndpoint,
                 '/instances/<instance_ref>/events')
api.add_resource(api_instance.InstanceInterfacesEndpoint,
                 '/instances/<instance_ref>/interfaces')
api.add_resource(api_snapshot.InstanceSnapshotEndpoint,
                 '/instances/<instance_ref>/snapshot')
api.add_resource(api_agentoperation.InstanceAgentOperationsEndpoint,
                 '/instances/<instance_ref>/agentoperations')
api.add_resource(api_instance.InstanceRebootSoftEndpoint,
                 '/instances/<instance_ref>/rebootsoft')
api.add_resource(api_instance.InstanceRebootHardEndpoint,
                 '/instances/<instance_ref>/reboothard')
api.add_resource(api_instance.InstancePowerOffEndpoint,
                 '/instances/<instance_ref>/poweroff')
api.add_resource(api_instance.InstancePowerOnEndpoint,
                 '/instances/<instance_ref>/poweron')
api.add_resource(api_instance.InstancePauseEndpoint,
                 '/instances/<instance_ref>/pause')
api.add_resource(api_instance.InstanceUnpauseEndpoint,
                 '/instances/<instance_ref>/unpause')
api.add_resource(api_instance.InstanceMetadatasEndpoint,
                 '/instances/<instance_ref>/metadata')
api.add_resource(api_instance.InstanceMetadataEndpoint,
                 '/instances/<instance_ref>/metadata/<key>')
api.add_resource(api_instance.InstanceConsoleDataEndpoint,
                 '/instances/<instance_ref>/consoledata')
api.add_resource(api_instance.InstanceVDIConsoleHelperEndpoint,
                 '/instances/<instance_ref>/vdiconsolehelper')
api.add_resource(api_instance.InstanceVDIProxyConsoleHelperEndpoint,
                 '/instances/<instance_ref>/vdiconsoleproxy')
api.add_resource(api_instance.InstanceAgentPutEndpoint,
                 '/instances/<instance_ref>/agent/put')
api.add_resource(api_instance.InstanceAgentGetEndpoint,
                 '/instances/<instance_ref>/agent/get')
api.add_resource(api_instance.InstanceAgentExecuteEndpoint,
                 '/instances/<instance_ref>/agent/execute')
api.add_resource(api_instance.InstanceScreenshotEndpoint,
                 '/instances/<instance_ref>/screenshot')
api.add_resource(api_instance.InstanceConsoleKeysEndpoint,
                 '/instances/<instance_ref>/console/keys')
api.add_resource(api_instance.InstanceOutstandingOperationsEndpoint,
                 '/instances/<instance_ref>/clusteroperations')

api.add_resource(api_interface.InterfaceEndpoint,
                 '/interfaces/<interface_uuid>')
api.add_resource(api_interface.InterfaceFloatEndpoint,
                 '/interfaces/<interface_uuid>/float')
api.add_resource(api_interface.InterfaceDefloatEndpoint,
                 '/interfaces/<interface_uuid>/defloat')
api.add_resource(api_interface.InterfaceMetadatasEndpoint,
                 '/interfaces/<interface_uuid>/metadata')
api.add_resource(api_interface.InterfaceMetadataEndpoint,
                 '/interfaces/<interface_uuid>/metadata/<key>')

api.add_resource(api_label.LabelEndpoint, '/label/<path:label_name>')

api.add_resource(api_network.NetworksEndpoint, '/networks')
api.add_resource(api_network.NetworkEndpoint, '/networks/<network_ref>')
api.add_resource(api_network.NetworkAddressesEndpoint,
                 '/networks/<network_ref>/addresses')
api.add_resource(api_network.NetworkAddressEndpoint,
                 '/networks/<network_ref>/addresses/<address>')
api.add_resource(api_network.NetworkEventsEndpoint,
                 '/networks/<network_ref>/events')
api.add_resource(api_network.NetworkInterfacesEndpoint,
                 '/networks/<network_ref>/interfaces')
api.add_resource(api_network.NetworkMetadatasEndpoint,
                 '/networks/<network_ref>/metadata')
api.add_resource(api_network.NetworkMetadataEndpoint,
                 '/networks/<network_ref>/metadata/<key>')
api.add_resource(api_network.NetworkPingEndpoint,
                 '/networks/<network_ref>/ping/<address>')
api.add_resource(api_network.NetworkRouteAddressEndpoint,
                 '/networks/<network_ref>/route')
api.add_resource(api_network.NetworkUnrouteAddressEndpoint,
                 '/networks/<network_ref>/route/<address>')
api.add_resource(api_network.NetworkDNSAddressEndpoint,
                 '/networks/<network_ref>/dns')
api.add_resource(api_network.NetworkOutstandingOperationsEndpoint,
                 '/networks/<network_ref>/clusteroperations')

api.add_resource(api_node.NodesEndpoint, '/nodes')
api.add_resource(api_node.NodeEndpoint, '/nodes/<node>')
api.add_resource(api_node.NodeEventsEndpoint, '/nodes/<node>/events')
api.add_resource(api_node.NodeProcessMetricsEndpoint, '/nodes/<node>/processmetrics')
api.add_resource(api_node.NodeMetadatasEndpoint, '/nodes/<node>/metadata')
api.add_resource(api_node.NodeMetadataEndpoint, '/nodes/<node>/metadata/<key>')

# A question about the cluster rather than about an instance which
# exists, so it is not under /instances/<instance_ref>, where the ref
# converter would shadow it. A POST because the question is a multiset
# and a GET has no body to carry one.
api.add_resource(api_placement.PlacementEndpoint, '/placement')

api.add_resource(api_upload.UploadCreateEndpoint, '/upload')
api.add_resource(api_upload.UploadDataEndpoint, '/upload/<upload_uuid>')
# The int converter makes the declared `integer` true at runtime:
# Werkzeug rejects a non-numeric segment with a 404 before the handler
# runs, where a bare <offset> arrived as a string and int() raised out
# of the handler as a 500. The API's other path integer,
# /artifacts/<artifact_ref>/versions/<version_id>, deliberately keeps
# a bare segment: its handler already returns a clean 400 for a
# non-numeric segment, so a converter there would swap one correct
# response for a different one with nothing wrong to fix.
api.add_resource(api_upload.UploadTruncateEndpoint,
                 '/upload/<upload_uuid>/truncate/<int:offset>')


# Compile every mounted handler's parameter declarations. Last, because
# it reads the finished route table: a call placed above any
# add_resource() would compile a registry missing whatever followed it,
# and a handler missing from the registry is simply not validated.
# test_validation_compiler.py asserts the count rather than trusting
# placement.
validation.install(app)


@app.after_request
def log_validation_findings(response):
    """Emit what validation would have refused, once the outcome is known.

    Deliberately after the fact rather than at validation time. A
    finding on a request which went on to return 200 is a rejection
    enforcement would introduce; one on a request which returned 404 is
    a status code enforcement would change, because validation sits
    ahead of the per-method decorators which produce those. Telling
    those two populations apart is what decides whether an undeclared
    body key is dropped or refused (webargs' EXCLUDE or RAISE), and
    neither is knowable from inside the validator.

    Values are never logged, only their types: a value may be user
    data, and some of these routes carry credentials.
    """
    findings = getattr(flask.g, validation.VALIDATION_FINDINGS, None)
    if not findings:
        return response

    # The route template as well as the concrete path, because the
    # measurement groups findings by endpoint and re-templating
    # /instances/<some uuid> back out of every path is the wrong place
    # to do that work.
    url_rule = flask.request.url_rule

    # On a credential-carrying route the parameter name is dropped like
    # everything else body-derived: both other body loggers consult
    # this same predicate and drop the lot, for the reasons on
    # handles_credentials() -- a buggy caller can put secret-bearing
    # material in a key position, and /auth is the one place that
    # would matter. The reason code is what the measurement needs; the
    # key name is not, there.
    redact = _handles_credentials()
    for finding in findings:
        fields = finding.fields()
        if redact:
            fields['validation-parameter'] = api_base.REDACTED_PARAMETER
        fields.update({
            'request-id': flask.request.environ.get(
                'FLASK_REQUEST_ID', 'none'),
            'method': flask.request.method,
            'path': flask.request.path,
            'route': url_rule.rule if url_rule is not None else None,
            'validation-mode': config.API_VALIDATION_MODE,
            'validation-response-status': response.status_code,
        })
        LOG.with_fields(fields).info('API request validation finding')

    return response
