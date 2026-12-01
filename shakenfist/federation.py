# Copyright 2019 Michael Still and contributors
#
# Validating identity tokens from trusted issuers.
#
# This module is the part of the federated exchange that decides whether
# to believe a token at all. It is deliberately Flask-free and has no
# endpoint of its own: the exchange composes these functions in a
# specific order, and that order is a security property rather than an
# implementation detail.
#
# The cheap, local rejections come first. Reading the issuer out of an
# unverified token costs a base64 decode; fetching a JWKS costs an
# outbound HTTP request inside a request-handling worker. Anything that
# can be refused without the network must be refused without it, or an
# unauthenticated caller with a made-up issuer can tie up workers.

import hashlib
import http.client
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from typing import Any
from typing import Optional
from typing import TYPE_CHECKING
from typing import TypeAlias

import jwt
from jwt import PyJWKClient
from shakenfist_utilities import logs  # noreorder

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.config import config
from shakenfist.schema.mapping_rule_attributes import MappingRuleAttributesData
from shakenfist.trusted_issuer import TrustedIssuer
from shakenfist.trusted_issuer import TrustedIssuers


if TYPE_CHECKING:
    # Typing only, so that deciding which rules an identity satisfies
    # does not make this module import the object layer. Nothing here
    # reads a rule from the database: the caller has already done that,
    # which is what keeps the expensive reads in one place.
    from shakenfist.mapping_rule import MappingRule


LOG, _ = logs.setup(__name__)


# Asymmetric signatures only, pinned rather than taken from the token.
#
# This is the classic JWT failure. PyJWT will not honour "alg": "none",
# but if HS* were in this list an attacker could sign a token using the
# issuer's *public* key as the HMAC secret -- the public key being, by
# definition, public -- and we would verify it happily. A federated
# issuer signs asymmetrically, so there is no reason for a symmetric
# algorithm to ever appear here.
ALLOWED_ALGORITHMS = [
    'RS256', 'RS384', 'RS512',
    'PS256', 'PS384', 'PS512',
    'ES256', 'ES384', 'ES512',
]

# Clock skew tolerance when checking exp and nbf, in seconds.
#
# Zero, deliberately. Every second of leeway is a second in which an
# expired token still works, and federated tokens are short lived by
# design. If a deployment turns out to need tolerance here it should
# arrive as configuration with that trade-off written down, not as a
# default nobody chose.
#
# The skew that matters is between the identity provider's clock, which
# stamps these claims, and the clock of whichever API node verifies
# them. The presenting client stamps nothing, so its clock is
# irrelevant. Skew *between* API nodes does not cause failures of its
# own, but it does make these failures intermittent -- the same token
# accepted by one node and refused by another, which behind a load
# balancer is far harder to diagnose than a consistent refusal.
LEEWAY_SECONDS = 0

# How much of a key set to read at a time, which is what
# oidc_discovery.py reads a discovery document with. Small enough that a
# body well over the cap is refused after a few reads rather than after
# the provider has finished sending it.
READ_CHUNK_BYTES = 8192


def jwks_ssl_context() -> Optional[ssl.SSLContext]:
    """How to verify the TLS certificate of a JWKS endpoint.

    None when FEDERATION_JWKS_CA_BUNDLE is unset, which leaves
    PyJWKClient to build its own default context -- the ordinary case,
    and the one every public issuer needs.

    When it is set, the anchors in it are *added* to the system ones.
    That distinction is the whole point and is easy to get backwards:
    ssl.create_default_context(cafile=...) loads that file *instead of*
    the system store, so writing it the short way would mean that
    configuring a private Authentik silently stopped GitHub tokens from
    verifying. Building the default context first and calling
    load_verify_locations on it is what makes the two sets union.

    Nothing else is relaxed. The bundle only says which authorities may
    vouch for a certificate; hostname checking and expiry are still on,
    jwks_uri must still be https, and a certificate chaining to neither
    set is still refused.

    Raises JWKSTrustAnchorUnusable when the file cannot be loaded. This
    is the one setting in the federation group which names a file on
    disk, and the ansible template writes it to every node, so a path
    that exists on the deploy host and not on the nodes is an ordinary
    mistake. Unhandled, load_verify_locations raises FileNotFoundError
    for a typo and ssl.SSLError for a file that is not PEM, neither of
    which the exchange endpoint catches -- so the operator got `server
    error: FileNotFoundError(2, 'No such file or directory')` off an
    unauthenticated endpoint, with no mention of which setting caused
    it, on every exchange attempt from then on.
    """
    bundle = config.FEDERATION_JWKS_CA_BUNDLE
    if not bundle:
        return None

    context = ssl.create_default_context()
    try:
        # OSError alone covers both, because ssl.SSLError subclasses it.
        context.load_verify_locations(cafile=bundle)
    except OSError as e:
        LOG.with_fields({
            'setting': 'FEDERATION_JWKS_CA_BUNDLE', 'path': bundle
        }).error(f'JWKS CA bundle could not be loaded: {e}')
        raise exceptions.JWKSTrustAnchorUnusable(
            f'FEDERATION_JWKS_CA_BUNDLE ({bundle}) could not be loaded: '
            f'{e}') from e
    return context


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Turn a redirect into an error instead of following it.

    PyJWT's own fetch builds its opener this way, so a fetch_data()
    which did not would quietly reintroduce redirect following -- and
    the operator guide tells operators that a jwks_uri must be the URL
    which answers. The reason to refuse is that a redirect moves the
    decision about where we fetch signing keys from out of the
    configuration and into whatever answered.
    """

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        return None


class BoundedPyJWKClient(PyJWKClient):
    """A PyJWKClient whose fetch has a byte cap and a body deadline.

    PyJWT is given a timeout and nothing else, and that timeout is a
    per-socket-operation value: it bounds the connect and each
    individual read, never the transfer. PyJWKClient.fetch_data() then
    hands the response to json.load(), which reads until the far end
    stops sending. So on PyJWT alone a provider which answers with
    something which is not a key set -- an HTML login page, or a
    tarball behind a misconfigured reverse proxy -- is bounded by
    nothing at all, and one which dribbles a byte just inside each read
    timeout is bounded by the body size times the timeout, which is
    days rather than seconds.

    That matters here more than anywhere else in this cluster, because
    this fetch happens inside a request-handling worker while holding
    the issuer's lock, and both of the routes which reach it --
    POST /auth/federated and POST /auth/login -- take no credential.
    One request a second from one source, well inside
    FEDERATION_RATE_LIMIT_PER_MINUTE, is enough to hold every
    synchronous worker on the node.

    FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS is not the backstop it
    looks like while a provider is down. PyJWT records the time of a
    *successful* fetch, so a fetch which raises leaves the window
    unstarted and the next token carrying an unrecognised key id tries
    again; the cooldown throttles forced fetches only while the
    provider is healthy, which is not the case this bound is for.

    So the two guards oidc_discovery.fetch() applies to the discovery
    document are applied here too. Discovery is the fetch an
    administrator asks for; this is the one a stranger can cause, and
    it had the weaker of the two sets of guards (issue 5141).
    Overriding fetch_data() is PyJWT's own extension point for this,
    and everything else about the fetch stays PyJWT's: the TLS
    context, the refusal of redirects, the key set cache it writes, the
    cooldown and the per-client lock.
    """

    def fetch_data(self) -> Any:
        cap = config.FEDERATION_JWKS_MAX_BYTES
        timeout = self.timeout
        body = b''

        try:
            request = urllib.request.Request(
                url=self.uri, headers=self.headers)
            handlers: list[Any] = [_RefuseRedirects()]
            if self.ssl_context is not None:
                handlers.append(
                    urllib.request.HTTPSHandler(context=self.ssl_context))
            with urllib.request.build_opener(*handlers).open(
                    request, timeout=timeout) as response:
                # Started once the response has started, so the budget
                # belongs to the body. A deadline spanning the connect
                # would be eaten by a slow but legitimate TLS
                # handshake, which already has this same value as its
                # own timeout, and the body would then be refused as
                # dripped -- a misdiagnosis an operator cannot see
                # through.
                deadline = time.monotonic() + timeout

                while True:
                    chunk = response.read(READ_CHUNK_BYTES)
                    if not chunk:
                        break
                    body += chunk

                    # Read to a cap rather than trusting Content-Length,
                    # which is what the far end claims rather than what
                    # it sends. urllib asks for no content encoding and
                    # decodes none, so these are the bytes on the wire
                    # and there is no compressed body which inflates
                    # past the cap after being accepted under it.
                    if len(body) > cap:
                        raise jwt.exceptions.PyJWKClientConnectionError(
                            f'{self.uri} returned more than '
                            f'FEDERATION_JWKS_MAX_BYTES ({cap}) bytes. A key '
                            f'set is a few kilobytes, so this is unlikely to '
                            f'be one')
                    if time.monotonic() > deadline:
                        raise jwt.exceptions.PyJWKClientConnectionError(
                            f'{self.uri} spent longer than '
                            f'FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS '
                            f'({timeout}s) sending a body, having delivered '
                            f'{len(body)} bytes. The connect and each read '
                            f'are bounded separately, so this is a provider '
                            f'dripping a response rather than a slow one')
        except (urllib.error.URLError, TimeoutError,
                http.client.HTTPException) as e:
            # The same translation PyJWT makes, so a caller which
            # tolerated an unreachable provider still does. An
            # HTTPError holds a response of its own, which is why PyJWT
            # closes it and so do we.
            if isinstance(e, urllib.error.HTTPError):
                e.close()
            raise jwt.exceptions.PyJWKClientConnectionError(
                f'Fail to fetch data from the url, err: "{e}"') from e

        try:
            document = json.loads(body)
        except ValueError as e:
            # UnicodeDecodeError is a ValueError, so a body which is not
            # even UTF-8 lands here too. Translated rather than left to
            # escape, because json.JSONDecodeError is not a PyJWT
            # exception and would reach an unauthenticated endpoint as
            # an opaque 500 -- which is what the likeliest operator
            # mistake, a jwks_uri pointing at the discovery document,
            # used to produce.
            raise jwt.exceptions.PyJWKClientError(
                f'{self.uri} did not return a JSON key set: {e}') from e

        # A payload which is not an object is refused here rather than
        # left to PyJWKSet.from_dict, which is what PyJWT does and for
        # the same reason: a provider serving a JSON array is a
        # misconfigured endpoint rather than a malformed key set.
        if not isinstance(document, dict):
            raise jwt.exceptions.PyJWKClientError(
                f'{self.uri} did not return a JSON object')

        # The tail of PyJWT's own fetch_data(): write the key set cache,
        # then start the cooldown window. Only a successful fetch writes
        # either, so a transient outage does not wipe a cached key set
        # which still verifies tokens.
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(document)
        self._last_successful_fetch = time.monotonic()
        return document


class JWKSCache:
    """One PyJWKClient per trusted issuer, plus a lock per issuer.

    PyJWKClient already caches the key set and already refetches once
    when it sees an unknown key id, which is what makes issuer key
    rotation work without configuration. Since PyJWT 2.14 that refetch
    has a cooldown, so a rotation landing inside the window waits it
    out rather than being recognised on the next token presented.
    FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS sets the window, and
    says why we keep one.

    Collapsing concurrent refetches used to be ours alone. Before 2.14
    get_signing_key took no lock, so if fifty CI jobs presented tokens
    signed with a freshly rotated key at the same moment, all fifty
    missed the cache and all fifty fetched the JWKS -- a stampede
    against the identity provider, caused by us, at exactly the moment
    the provider was already doing something unusual. 2.14 added a
    per-client RLock which get_signing_key holds across the refetch, so
    one PyJWKClient now serialises those fifty by itself.

    The per-issuer lock is kept for what it still uniquely provides.
    PyJWT's lock is per client and we build one client per issuer, so
    the two are the same grain for a stampede but not for isolation: it
    is our lock being per issuer, and taken before the client is even
    consulted, that keeps one unreachable provider from delaying tokens
    from a healthy one. It also means this does not depend on PyJWT
    keeping an internal lock it did not have two releases ago.

    The fetch happens under that lock, so what bounds the fetch is
    what bounds how long a dead provider holds it. PyJWT's default
    timeout of thirty seconds is far too long for a request path: an
    unreachable issuer would pin a worker for thirty seconds per queued
    request, which is a denial of service anyone able to reach the
    provider's network path can arrange.
    FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS is passed explicitly for that
    reason. It is not sufficient by itself -- it bounds each socket
    operation rather than the transfer -- which is what
    BoundedPyJWKClient above adds a byte cap and a body deadline for.

    One limit of all of this is worth stating, because everything
    above reads as though it were cluster wide and it is not. sf-api
    runs five synchronous gunicorn workers under --preload, so each
    forks its own copy of the module level cache below. PyJWT's per
    client lock and the per issuer lock here both serialise within one
    worker only: a rotation produces up to one fetch per worker rather
    than one per node, the cache lifespan is honoured once per worker
    per window, and under one request per worker the per issuer lock is
    never contended. forget() likewise reaches only the worker which
    served the request, so there is no cluster wide way to force a
    refetch after a key compromise short of restarting sf-api.
    """

    def __init__(self):
        self._clients: dict[str, BoundedPyJWKClient] = {}
        self._locks: dict[str, threading.Lock] = {}
        # Guards the two dicts above, not the fetches themselves.
        self._registry_lock = threading.Lock()

    def _client_and_lock(
            self, issuer_uuid: str,
            jwks_uri: str) -> tuple[BoundedPyJWKClient, threading.Lock]:
        with self._registry_lock:
            client = self._clients.get(issuer_uuid)
            if client is None or client.uri != jwks_uri:
                # A changed jwks_uri means the operator repointed the
                # issuer, so the old client's cached keys are no longer
                # the right answer and the client is replaced.
                # The context is built per client rather than once at
                # import, so an operator who fixes a wrong bundle path
                # gets it picked up by an sf-api restart rather than
                # needing the file to have been right at install time.
                client = BoundedPyJWKClient(
                    jwks_uri,
                    cache_jwk_set=True,
                    lifespan=config.FEDERATION_JWKS_CACHE_SECONDS,
                    timeout=config.FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS,
                    cooldown_duration=(
                        config.FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS),
                    ssl_context=jwks_ssl_context())
                self._clients[issuer_uuid] = client
                self._locks[issuer_uuid] = threading.Lock()
            return client, self._locks[issuer_uuid]

    def signing_key(self, issuer: TrustedIssuer, token: str,
                    jwks_uri: Optional[str]) -> Any:
        """The key that signed this token, fetching the JWKS if needed.

        jwks_uri is passed in rather than read off the issuer, because
        the only caller has already read the issuer's configuration and
        reading it again here would be a second round trip for a column
        it is holding.
        """
        if not jwks_uri:
            raise exceptions.TokenValidationFailed(
                f'trusted issuer {issuer.name} has no jwks_uri')

        client, lock = self._client_and_lock(str(issuer.uuid), jwks_uri)
        with lock:
            try:
                return client.get_signing_key_from_jwt(token)
            except jwt.exceptions.PyJWKClientError as e:
                raise exceptions.TokenValidationFailed(
                    f'no signing key for this token from issuer '
                    f'{issuer.name}: {e}') from e
            except jwt.exceptions.PyJWKSetError as e:
                # A sibling of PyJWKClientError rather than a subclass,
                # and what a key set carrying no usable key raises --
                # {"keys": []}, or a document with no keys member at
                # all. The likeliest way to get one is a jwks_uri
                # pointed at the provider's discovery document instead
                # of its key set, which is an ordinary mistake and
                # should refuse the exchange with a reason rather than
                # escape as an opaque 500 on every attempt.
                raise exceptions.TokenValidationFailed(
                    f'trusted issuer {issuer.name} published no usable '
                    f'signing keys: {e}') from e
            except jwt.exceptions.DecodeError as e:
                raise exceptions.TokenValidationFailed(
                    f'token header could not be read: {e}') from e

    def forget(self, issuer_uuid: str) -> None:
        """Drop a cached client, for tests and issuer reconfiguration."""
        with self._registry_lock:
            self._clients.pop(str(issuer_uuid), None)
            self._locks.pop(str(issuer_uuid), None)


# The one cache object. Module level because the point of it is to be
# shared across requests in a worker.
JWKS_CACHE = JWKSCache()


def unverified_issuer(token: str) -> Optional[str]:
    """The iss claim of a token we have not verified yet.

    Reading claims from an unverified token is normally a mistake, and
    it is safe here only because the value is used for one thing: to
    look up which issuer's key should verify the signature. Nothing is
    believed until that verification succeeds. In particular the token
    is never asked where its own keys live -- the jwks_uri comes from
    the TrustedIssuer we configured, never from the token.
    """
    try:
        claims = jwt.decode(token, options={'verify_signature': False})
    except jwt.exceptions.PyJWTError as e:
        LOG.debug(f'Identity token could not be parsed: {e}')
        return None

    issuer = claims.get('iss')
    if not isinstance(issuer, str) or not issuer:
        return None
    return issuer


def issuer_claiming_url(issuer_url: str) -> TrustedIssuer | None:
    """The live trusted issuer configured for this iss value, if any.

    Issuers are cluster level and there is one per identity provider,
    so the listing is small. It is not free, though: this is a scan,
    and reading each candidate's state and issuer_url is a database
    round trip apiece. On the exchange path that is why the rate limit
    sits above this call rather than below it -- N is small, but an
    anonymous caller must not be able to multiply it without a meter.

    Comparison is exact: no normalisation and no trailing slash
    tolerance, because a loose comparison here is a way to accept
    tokens from somewhere else entirely.

    This is also what the issuer endpoints use to refuse a second
    issuer for the same URL. Two records claiming one iss would make
    the answer below depend on listing order, so the cluster could
    verify against either provider's keys from one request to the next.
    Both callers must ask the question the same way, which is why there
    is only one copy of it.
    """
    for issuer in TrustedIssuers([]):
        if issuer.state.value != TrustedIssuer.STATE_DELETED and (
                issuer.issuer_url == issuer_url):
            return issuer
    return None


def issuer_for_token(token: str) -> TrustedIssuer:
    """The trusted issuer this token claims to come from.

    Raises UntrustedIssuer if the token names an issuer this cluster
    has not been told to believe, which is the cheap rejection that
    keeps a made-up iss from reaching the network.
    """
    claimed = unverified_issuer(token)
    if not claimed:
        raise exceptions.UntrustedIssuer('token carries no readable iss claim')

    issuer = issuer_claiming_url(claimed)
    if issuer:
        return issuer

    raise exceptions.UntrustedIssuer(
        f'no trusted issuer configured for {claimed}')


def validate_token(token: str, issuer: TrustedIssuer,
                   audience: Optional[str] = None) -> dict[str, Any]:
    """Verify a token against an issuer, returning its claims.

    Checks the signature against the issuer's published keys, then the
    audience, the issuer, and the lifetime. Raises
    TokenValidationFailed for every failure of the token, with a
    message intended for the audit log rather than for the caller.

    The one exception it raises which is not about the token is
    JWKSTrustAnchorUnusable, which says our JWKS CA bundle is
    unloadable. It is separate precisely so the endpoint can avoid
    reporting our misconfiguration as the caller's bad token.

    audience overrides the issuer's configured audience, and None --
    the default -- means use the issuer's. The override exists because
    the two kinds of token this cluster accepts are stamped with
    different audiences by different parties, and one column cannot
    hold both. A workload asks its identity provider for a token with
    whatever audience we told the operator to configure, usually the
    cluster's API URL. A person cannot: OpenID Connect requires an
    identity token's aud to contain the client identifier of the
    relying party it was issued for, and that is what the providers
    stamp. So a human login verifies aud against the issuer's client
    identifier, which is a column of its own, and passes it here.

    An override is not an additional accepted audience. Exactly one
    value is in force per call, so a token stamped for one door is
    refused at the other -- which is the point of checking aud at all,
    and is why this is a parameter rather than a list the decode would
    accept any member of.

    A caller which means to override has to pass a value it has
    already checked it holds. None means the issuer's audience rather
    than "no audience will do", so a caller which passes an unchecked
    optional column is asking for the workload audience without
    saying so. An empty string is refused rather than falling back,
    which bounds that mistake to the one case the type cannot express,
    but the check still belongs in the caller: an issuer with no
    client identifier is not configured for human login at all, and
    saying so is more useful than a validation failure.

    Nothing else about the decode changes. The algorithm allowlist, the
    zero leeway, the unverified iat and the require list are the
    security properties of this function, and there is deliberately
    only ever one copy of them.
    """
    # One read of the issuer's row for all three columns this needs.
    # Three separate property reads was three round trips on the one
    # endpoint anybody may call, on top of the scan that resolved the
    # issuer in the first place.
    configuration = issuer.configuration()
    if not configuration:
        raise exceptions.TokenValidationFailed(
            f'trusted issuer {issuer.name} has no configuration')

    signing_key = JWKS_CACHE.signing_key(
        issuer, token, configuration.jwks_uri)

    # The override wins where it is given, and an empty override is
    # not a fallback. The client identifier column has no minimum
    # length, so an issuer can hold an empty one; reading that as
    # "use the issuer's audience" would verify a human token against
    # the workload audience, which is the one widening this parameter
    # exists to prevent. An empty value fails the completeness check
    # below instead. The issuer's column is still what every other
    # caller uses, so a deployment which has only workload issuers is
    # unaffected by the parameter existing.
    expected_audience = (
        configuration.audience if audience is None else audience)
    issuer_url = configuration.issuer_url
    if not expected_audience or not issuer_url:
        raise exceptions.TokenValidationFailed(
            f'trusted issuer {issuer.name} is incompletely configured')

    try:
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=ALLOWED_ALGORITHMS,
            audience=expected_audience,
            issuer=issuer_url,
            leeway=LEEWAY_SECONDS,
            options={
                'verify_signature': True,
                'verify_exp': True,
                'verify_nbf': True,
                # iat is deliberately not verified. PyJWT reads it as
                # "not valid before", refusing any token whose iat is
                # ahead of our clock by more than the leeway -- so with
                # leeway at zero, an identity provider running one
                # second fast would have every token it issues refused
                # the instant it is issued. That is the likeliest
                # direction for skew to bite, and iat buys nothing to
                # pay for it: exp is what bounds the token's life, and
                # nbf is what expresses a deliberately postdated one.
                'verify_iat': False,
                'verify_aud': True,
                'verify_iss': True,
                # An identity token with no expiry is not a credential,
                # it is a permanent grant wearing one's clothes.
                'require': ['exp', 'iss', 'aud'],
            })
    except jwt.exceptions.PyJWTError as e:
        raise exceptions.TokenValidationFailed(
            f'token from {issuer.name} failed verification: '
            f'{type(e).__name__}: {e}') from e


def matched_claim_values(value: Any, matcher: Any) -> list[str]:
    """Which values of one claim satisfy one matcher?

    The one comparison this module makes between a token and a rule.
    A scalar claim contributes itself when it matches; an array claim
    contributes the elements which match, in the order the token
    listed them. Nothing matched is an empty list.

    An array claim matching by membership is how a group claim grants
    a namespace: both Keycloak and Authentik write a person's groups
    as an array of strings, so refusing an array would mean no group
    can ever express an entitlement.

    Exact string comparison throughout. No globbing, no regular
    expressions, no prefix matching, and no coercion: a claim of 1
    does not match a matcher of "1", a non-string element of an array
    is skipped rather than stringified, and an array inside an array
    is not descended into. A federation that compares loosely is a
    federation that eventually accepts the wrong repository.
    """
    if isinstance(value, str):
        candidates = [value]
    elif isinstance(value, list):
        candidates = [element for element in value
                      if isinstance(element, str)]
    else:
        return []

    if isinstance(matcher, str):
        alternatives = [matcher]
    elif isinstance(matcher, list):
        alternatives = [alternative for alternative in matcher
                        if isinstance(alternative, str)]
    else:
        return []

    return [candidate for candidate in candidates
            if candidate in alternatives]


def claim_matches(value: Any, matcher: Any) -> bool:
    """Does one claim value satisfy one matcher?

    The predicate form of matched_claim_values(), so that the
    comparison cannot be loosened for one caller and not the other.
    """
    return bool(matched_claim_values(value, matcher))


def match_claims(claims: dict[str, Any],
                 bound_claims: dict[str, Any]) -> dict[str, Any]:
    """Check a token's claims against a rule's, or raise ClaimMismatch.

    Returns the satisfied claims, which the exchange records in the
    minted key's provenance so an audit describes the grant as it was
    actually made rather than as the rule reads later. For a scalar
    claim that is the token's value; for an array claim it is only the
    elements which matched.

    An empty bound_claims set raises rather than matching everything.
    Rule creation refuses to write one, so reaching here with one means
    a damaged row, and the safe reading of a damaged rule is that it
    grants nothing.
    """
    if not bound_claims:
        raise exceptions.ClaimMismatch(
            'rule binds no claims, refusing to treat that as matching '
            'every identity')

    satisfied = {}
    for claim, matcher in bound_claims.items():
        if claim not in claims:
            raise exceptions.ClaimMismatch(
                f'token does not carry the bound claim "{claim}"')
        matched = matched_claim_values(claims[claim], matcher)
        if not matched:
            raise exceptions.ClaimMismatch(
                f'claim "{claim}" does not match what the rule requires')
        # An array claim records only the elements which matched. A
        # person's complete group membership is not what the grant was
        # made on, it is unbounded in a way a scalar claim is not, and
        # provenance is written onto every key of every login and kept
        # for the life of the key. A scalar claim records the token's
        # value, exactly as it always has.
        satisfied[claim] = (matched if isinstance(claims[claim], list)
                            else claims[claim])

    return satisfied


# A rule paired with the policy it expresses, as the joined accessor
# returns them, and the same pair plus the claims which satisfied it.
RuleWithPolicy: TypeAlias = tuple['MappingRule', MappingRuleAttributesData]
MatchedRule: TypeAlias = tuple['MappingRule', MappingRuleAttributesData,
                               dict[str, Any]]


def matching_rules(claims: dict[str, Any], issuer_name: str,
                   rules: list[RuleWithPolicy]
                   ) -> tuple[list[MatchedRule], int]:
    """Which of these rules does one verified identity satisfy?

    Takes the claims of an already validated token, the name of the
    issuer that validated it, and rules already paired with their
    policy. It reads nothing: the pairs come from the joined accessor,
    which is what makes matching an identity against the whole
    cluster's rules a bounded number of round trips rather than one
    per rule.

    Returns the matches and a count of rules skipped as unusable. Each
    match is the rule, its policy, and the claims which satisfied it --
    the token's values rather than the rule's matchers, and for an
    array claim only the elements of it which matched, because a key's
    provenance should describe the grant as it was made rather than as
    the rule reads later.

    Matching itself is match_claims(), not a comparison written again
    here. Exact string equality against a matcher, or against any
    alternative of a list of them, with no globbing and no coercion,
    is the property the whole federation rests on, and it stays in one
    function so that it cannot be loosened in one place and not the
    other.

    A rule this identity does not satisfy is an ordinary outcome and
    not an error. Evaluating every rule the cluster holds means most of
    them do not match, so ClaimMismatch is a non-match here rather than
    the refusal it is when a caller named one rule.

    A rule which cannot grant anything -- no bound claims, no scopes,
    no usable lifetime -- is skipped rather than raised, because one
    damaged rule must not refuse an identity the cluster's other rules
    would have granted. The count comes back so the caller can say in
    its log that the answer was short, which is the only signal an
    operator gets that a rule they wrote did nothing.

    Binding no claims is counted as damage rather than treated as a
    non-match, which is the one place this function reaches a verdict
    before match_claims() does. match_claims() refuses an empty matcher
    set, for the good reason that matching every identity is the
    opposite of what an empty set should mean, and rule creation
    refuses to write one -- so an empty set is a damaged row. Deciding
    that here keeps the refusal out of the skipped-or-not bookkeeping
    and means a damaged rule is reported as damaged rather than
    disappearing into the much larger population of rules this person
    simply does not match.

    The issuer is checked again even though the accessor filters on it
    in SQL. The filter is an argument the caller passes, and this
    decides an authorisation question: handed every rule on the
    cluster, this must still answer with only the ones which accept
    tokens from the issuer that signed this one.

    Object state is not considered, exactly as the accessor does not
    consider it. A rule's only removal is a soft delete, so the caller
    has to have dropped the rules which are not in an actionable state
    before calling this -- in bulk, which is why it is not done here.

    The order is by namespace and then rule name, so a login which is
    capped or which fails part way through mints the same subset every
    time rather than one that depends on how the database returned the
    rows.
    """
    matched: list[MatchedRule] = []
    skipped = 0

    for rule, policy in rules:
        if policy.issuer != issuer_name:
            continue

        unusable = None
        if not policy.bound_claims:
            unusable = 'rule binds no claims'
        elif not policy.scopes:
            unusable = 'rule grants no scopes'
        elif not policy.key_ttl or policy.key_ttl < 0:
            unusable = 'rule mints keys with no lifetime'

        if unusable:
            skipped += 1
            LOG.with_fields({
                'rule': str(rule.uuid), 'namespace': rule.namespace,
                'name': rule.name, 'issuer': issuer_name
            }).warning(f'Skipping unusable mapping rule: {unusable}')
            continue

        try:
            satisfied = match_claims(claims, policy.bound_claims)
        except exceptions.ClaimMismatch:
            continue

        matched.append((rule, policy, satisfied))

    matched.sort(key=lambda match: (match[0].namespace, match[0].name))
    return matched, skipped


# The rate limiting window, in seconds. Fixed rather than sliding: the
# window boundary lets a determined caller send two full allowances back
# to back, which for an endpoint whose legitimate volume is once per CI
# job is not worth the extra table rows a sliding window costs.
RATE_LIMIT_WINDOW_SECONDS = 60

# The longest jti we will store verbatim. Comfortably longer than the
# UUID real issuers use; anything beyond it falls back to the signature
# hash rather than being truncated, because a truncated identity would
# make two different tokens look like the same one.
MAX_JTI_LENGTH = 128


def token_identity(token: str, claims: dict[str, Any]) -> str:
    """A stable, bounded identity for one token, for replay refusal.

    The jti claim where the issuer provides a usable one, since that is
    what jti is for and it keeps the stored value legible to an
    operator reading the table.

    Otherwise a hash of the token's signed material -- the header and
    payload segments, exactly as they appeared on the wire, including
    the dot between them. Not every identity provider issues a jti, and
    refusing those outright would rule out conforming issuers for a
    claim the spec makes optional, while letting them through
    unprotected would leave exactly the hole this table exists to
    close.

    Those two segments are what the signature is computed over, so no
    two textual forms of one accepted token can differ in them: change
    a byte and the signature stops verifying. That is the property this
    needs, and it is the reason not to hash the signature segment
    instead. Base64url has four don't-care bits in its final character
    and padding is optional, so one signature has many spellings --
    measured at 48 verifying for an RS256 token under PyJWT before
    2.14, which tightened its decoder to the canonical spelling. Keying
    on the signature text would have given each spelling its own row,
    and a single identity token would have been exchangeable once per
    spelling. Hashing the signed material does not rely on that
    tightening staying, or on the next decoder being as strict.

    Hashed rather than stored because the payload carries the subject
    and whatever else the issuer chose to assert, none of which needs
    to sit in a table forever.
    """
    jti = claims.get('jti')
    if isinstance(jti, str) and 0 < len(jti) <= MAX_JTI_LENGTH:
        return jti

    signed = token.rsplit('.', 1)[0]
    return 'sha256:' + hashlib.sha256(signed.encode('utf-8')).hexdigest()


def enforce_rate_limit(source: str, limit: Optional[int] = None,
                       what: str = 'federated exchange') -> None:
    """Count an attempt, raising RateLimited if over the limit.

    Counted before the token is verified, because verification is the
    expensive part and a limit that only applies to well formed
    requests does not limit anything. Counted after the argument
    checks, which touch nothing but the request, so a flood of garbage
    from one source does not fill the table with rows -- and before
    issuer_claiming_url, which reads the database once per configured
    issuer and so must not be reachable by an unmetered caller.

    A database failure propagates as DatabaseUnavailable rather than
    being swallowed. Treating an unreadable counter as "under the
    limit" would turn a database wobble into an open door, and the
    exchange needs the database to complete anyway, so failing here
    costs nothing that was going to work.

    Callers pass a prefixed source so that each route gets its own
    budget rather than throttling the others, and limit where that
    route is not sized by FEDERATION_RATE_LIMIT_PER_MINUTE. POST /auth
    is one such caller and is not a federation route at all: it lives
    here because this is where the counter table's accessor is, and
    splitting the function from its table to satisfy the module name
    would buy nothing. what is only the wording of the refusal, which
    reaches a log rather than a caller.
    """
    if limit is None:
        limit = config.FEDERATION_RATE_LIMIT_PER_MINUTE
    if limit <= 0:
        return

    window = int(time.time() // RATE_LIMIT_WINDOW_SECONDS) * \
        RATE_LIMIT_WINDOW_SECONDS
    attempts = mariadb.count_federated_attempt(source, window)
    if attempts > limit:
        raise exceptions.RateLimited(
            f'{attempts} {what} attempts from {source} in this '
            f'minute, limit is {limit}')


def _claim_token_use(token: str, claims: dict[str, Any],
                     spent_on: Any) -> bool:
    """Record that this token was spent on this thing, once.

    The claim is an unconditional insert against a composite primary
    key, so the duplicate key error *is* the detection. Nothing reads
    first, which means two concurrent replays cannot both find the
    pair absent and both proceed.

    The row expires with the token: past its exp the token is refused
    by validation before this check is reached, so the record has
    nothing left to protect.

    ``spent_on`` is whatever the token bought -- the mapping rule a
    targeted exchange named, or the issuer a login came in through --
    and only its uuid is stored. Returns False when the pair was
    already present, which is a replay; the caller says so in the
    terms its own path uses.
    """
    expires_at = claims.get('exp')
    # bool is a subclass of int, and True would silently become an
    # expiry of 1.0 -- a record the very next sweep deletes.
    if isinstance(expires_at, bool) or \
            not isinstance(expires_at, (int, float)):
        # validate_token requires exp, so reaching here means the
        # caller skipped validation. Refuse rather than invent a
        # lifetime for the replay record.
        raise exceptions.TokenValidationFailed(
            'token has no usable exp claim')

    return mariadb.record_federated_exchange(
        token_identity(token, claims), spent_on.uuid, float(expires_at))


def refuse_replay(token: str, claims: dict[str, Any], rule: Any) -> None:
    """Claim this (token, rule) pair, raising TokenReplayed if taken.

    The grain is per rule because exchanging one identity against two
    rules to reach two namespaces is a legitimate pattern, while
    re-exchanging it against the same rule is not. A login claims the
    whole set at once instead -- see refuse_replay_for_login.
    """
    if not _claim_token_use(token, claims, rule):
        raise exceptions.TokenReplayed(
            f'this token has already been exchanged through rule '
            f'{rule.namespace}/{rule.name}')


def refuse_replay_for_login(token: str, claims: dict[str, Any],
                            issuer: TrustedIssuer) -> None:
    """Claim this (token, issuer) pair, raising TokenReplayed if taken.

    A login is matched against every rule the cluster holds for an
    issuer and mints one key per match, so there is no single rule to
    claim the token against. It is claimed against the issuer instead,
    once for the whole login and before any key is minted.

    Claiming the pairs one at a time would produce the worst
    available outcome, because the client could not tell: a login
    which minted three of five keys and then failed could never be
    retried to completion, since the retry would find three pairs
    taken and two free and would answer with a set of two, with
    nothing in it to say the set was short. One claim makes the retry
    a clean refusal the person can act on by asking their provider for
    another token.
    """
    if not _claim_token_use(token, claims, issuer):
        raise exceptions.TokenReplayed(
            f'this token has already been used to log in through '
            f'{issuer.name}')
