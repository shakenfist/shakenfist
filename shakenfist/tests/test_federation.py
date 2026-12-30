"""Identity token validation.

This is the module that decides whether to believe a token, so the
tests are mostly about refusals. Everything runs against locally
generated RSA keys and a mocked JWKS fetch -- no network, and no
dependency on a real identity provider being reachable or unchanged.
"""

import base64
import datetime
import hashlib
import hmac
import json
import os
import ssl
import string
import tempfile
import threading
import time
import urllib.request
from unittest import mock

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from shakenfist import exceptions
from shakenfist import federation
from shakenfist.mapping_rule import MappingRule
from shakenfist.mapping_rule import rules_with_attributes
from shakenfist.tests import base
from shakenfist.tests import fake_jwks
from shakenfist.tests.mock_mariadb import MockMariaDB
from shakenfist.trusted_issuer import TrustedIssuer


GITHUB = 'https://token.actions.githubusercontent.com'
GITHUB_JWKS = GITHUB + '/.well-known/jwks'
AUTHENTIK = 'https://auth.example.com'
AUTHENTIK_JWKS = AUTHENTIK + '/jwks'
AUDIENCE = 'https://sf.example.com'
# What a provider stamps in a person's identity token, as opposed to
# the audience above which is what a workload is told to ask for.
CLIENT_ID = 'shakenfist'


def _keypair():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _captured_claims(name):
    """A claim set captured from a real identity provider.

    These are the decoded identity tokens of real logins against real
    providers, with the members which identify a person replaced by
    placeholders. They are read here so that what the matching code is
    asked to accept is what a provider actually emits, rather than
    what this repository remembers of it.
    """
    with open(os.path.join(os.path.dirname(__file__), 'files', 'idp',
                           name)) as f:
        return json.load(f)


class FederationTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

        self.key = _keypair()
        self.keys = {'key-1': self.key}
        self.fetches = []
        self.fetch_delay = 0
        # Per jwks_uri overrides of fetch_delay, for the tests which
        # need one issuer slow and another healthy at the same time.
        self.fetch_delays = {}
        # Set as a fetch begins, so a test can wait for a slow fetch to
        # actually be in progress rather than sleeping and hoping.
        self.fetch_started = threading.Event()

        # Every test starts with an empty client cache, or a client
        # built by an earlier test would answer with its stale keys.
        federation.JWKS_CACHE = federation.JWKSCache()

        self.issuer = TrustedIssuer.new(
            'github', GITHUB, GITHUB_JWKS, AUDIENCE)

        # These tests are about how often the JWKS is fetched, so most
        # of them want an unknown key id to force a fetch there and
        # then. The cooldown which would otherwise suppress that has a
        # test class of its own below.
        cooldown = mock.patch.object(
            federation.config,
            'FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS', 0)
        cooldown.start()
        self.addCleanup(cooldown.stop)

        fake_jwks.patch_transport(self, self._respond)

    def _respond(self, url):
        # Only this suite's issuers. Anything else is either code under
        # test dialling out unexpectedly or a URL somebody forgot to
        # add here, and both are worth a loud failure rather than a
        # key set. GITHUB covers the repointed jwks_uri the client
        # replacement test uses.
        if not url.startswith((GITHUB, AUTHENTIK)):
            return None

        self.fetches.append(url)
        self.fetch_started.set()
        # A real JWKS fetch is a network round trip. Without some
        # duration here the threads in a concurrency test finish one at
        # a time before the next is scheduled, so they never actually
        # overlap and the test passes whatever the locking does --
        # which makes it worse than no test.
        time.sleep(self.fetch_delays.get(url, self.fetch_delay))
        return json.dumps(
            fake_jwks.jwks_document(self.keys)).encode('utf-8')

    def _token(self, kid='key-1', key=None, claims=None, audience=AUDIENCE,
               issuer=GITHUB, exp_delta=300, nbf_delta=None, iat_delta=0):
        now = int(time.time())
        body = {
            'iss': issuer,
            'aud': audience,
            # iat_delta models an identity provider whose clock is
            # ahead of ours, which is the common direction for skew.
            'iat': now + iat_delta,
            'exp': now + exp_delta,
            'sub': 'repo:shakenfist/ryll:ref:refs/heads/develop',
            'repository': 'shakenfist/ryll',
            'ref': 'refs/heads/develop'
        }
        if nbf_delta is not None:
            body['nbf'] = now + nbf_delta
        if claims:
            body.update(claims)
        return jwt.encode(
            body, key or self.key, algorithm='RS256',
            headers={'kid': kid})


class IssuerResolutionTestCase(FederationTestCase):
    def test_the_issuer_is_read_from_an_unverified_token(self):
        self.assertEqual(GITHUB, federation.unverified_issuer(self._token()))

    def test_garbage_has_no_readable_issuer(self):
        self.assertIsNone(federation.unverified_issuer('not-a-token'))
        self.assertIsNone(federation.unverified_issuer(''))

    def test_resolution_finds_the_configured_issuer(self):
        found = federation.issuer_for_token(self._token())
        self.assertEqual(self.issuer.uuid, found.uuid)

    def test_an_unknown_issuer_is_refused_without_a_fetch(self):
        # The cheap rejection. If this ever reaches the network, an
        # unauthenticated caller with a made-up iss can tie up a worker
        # on an outbound request.
        self.assertRaises(
            exceptions.UntrustedIssuer, federation.issuer_for_token,
            self._token(issuer='https://evil.example.com'))
        self.assertEqual([], self.fetches)

    def test_issuer_matching_is_exact(self):
        # No trailing slash tolerance: a loose comparison here is a way
        # to accept tokens from somewhere else entirely.
        self.assertRaises(
            exceptions.UntrustedIssuer, federation.issuer_for_token,
            self._token(issuer=GITHUB + '/'))

    def test_a_deleted_issuer_is_no_longer_trusted(self):
        self.issuer.delete()
        self.assertRaises(
            exceptions.UntrustedIssuer, federation.issuer_for_token,
            self._token())


class TokenValidationTestCase(FederationTestCase):
    def test_a_good_token_validates(self):
        claims = federation.validate_token(self._token(), self.issuer)

        self.assertEqual(GITHUB, claims['iss'])
        self.assertEqual('shakenfist/ryll', claims['repository'])

    def test_validation_reads_the_issuer_row_once(self):
        # It used to read three times -- jwks_uri to find the signing
        # key, then audience and issuer_url to check the claims -- on the
        # one endpoint anybody may call, on top of the scan that resolved
        # the issuer in the first place. Asserted rather than described,
        # because nothing else would notice the third read coming back.
        with mock.patch.object(
                TrustedIssuer, '_attributes',
                wraps=self.issuer._attributes) as attributes:
            federation.validate_token(self._token(), self.issuer)

        self.assertEqual(1, attributes.call_count)

    def test_a_token_signed_by_the_wrong_key_is_refused(self):
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(key=_keypair()), self.issuer)

    def test_a_token_for_another_audience_is_refused(self):
        # Otherwise a token minted for some other relying party can be
        # replayed at us.
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(audience='https://someone-else.example.com'),
            self.issuer)

    def test_an_expired_token_is_refused(self):
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(exp_delta=-1), self.issuer)

    def test_a_token_not_yet_valid_is_refused(self):
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(nbf_delta=300), self.issuer)

    def test_an_issuer_whose_clock_runs_fast_still_works(self):
        # The skew that matters is between the identity provider, which
        # stamps iat, and the API node checking it. PyJWT treats iat as
        # "not valid before", so with zero leeway a provider running a
        # few seconds fast would have every token it issues refused the
        # moment it is issued -- which is why iat is not verified.
        claims = federation.validate_token(
            self._token(iat_delta=30), self.issuer)
        self.assertEqual(GITHUB, claims['iss'])

    def test_expiry_is_still_strict_for_a_fast_issuer(self):
        # Not verifying iat must not soften exp, which is the claim
        # that actually bounds the token.
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(iat_delta=30, exp_delta=-1), self.issuer)

    def test_a_deliberately_postdated_token_is_still_refused(self):
        # nbf is how an issuer says "not before", and it stays enforced
        # even though iat no longer is.
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(iat_delta=30, nbf_delta=300), self.issuer)

    def test_a_token_with_no_expiry_is_refused(self):
        # A token that never expires is a permanent grant wearing a
        # credential's clothes.
        now = int(time.time())
        token = jwt.encode(
            {'iss': GITHUB, 'aud': AUDIENCE, 'iat': now,
             'repository': 'shakenfist/ryll'},
            self.key, algorithm='RS256', headers={'kid': 'key-1'})
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            token, self.issuer)

    def test_an_unsigned_token_is_refused(self):
        now = int(time.time())
        token = jwt.encode(
            {'iss': GITHUB, 'aud': AUDIENCE, 'exp': now + 300},
            key='', algorithm='none')
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            token, self.issuer)

    def test_an_hmac_token_signed_with_the_public_key_is_refused(self):
        # The classic JWT attack. The issuer's public key is, by
        # definition, public; if HS256 were accepted then anybody could
        # take that key, use it as an HMAC secret, and mint a token we
        # would verify happily. ALLOWED_ALGORITHMS being asymmetric only
        # is what stops it.
        #
        # Hand-rolled because PyJWT refuses to *encode* this -- which is
        # a good protection, but it protects the signer, and the signer
        # here is the attacker. Only the verify side matters.
        pub_pem = self.key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo)

        def _segment(obj):
            return base64.urlsafe_b64encode(
                json.dumps(obj).encode('utf-8')).rstrip(b'=')

        now = int(time.time())
        signing_input = b'.'.join([
            _segment({'alg': 'HS256', 'typ': 'JWT', 'kid': 'key-1'}),
            _segment({'iss': GITHUB, 'aud': AUDIENCE, 'exp': now + 300,
                      'repository': 'shakenfist/evil'})
        ])
        signature = base64.urlsafe_b64encode(
            hmac.new(pub_pem, signing_input, hashlib.sha256).digest()
        ).rstrip(b'=')
        token = (signing_input + b'.' + signature).decode('utf-8')

        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            token, self.issuer)

    def test_hmac_is_not_an_allowed_algorithm(self):
        for algorithm in federation.ALLOWED_ALGORITHMS:
            self.assertFalse(
                algorithm.startswith('HS'),
                'a symmetric algorithm would let the public key sign')
        self.assertNotIn('none', federation.ALLOWED_ALGORITHMS)


class AudienceOverrideTestCase(FederationTestCase):
    """Two kinds of token, two audiences, one validator.

    A workload asks its identity provider for a token stamped with
    whatever the operator put in the issuer's audience, usually the
    cluster's API URL. A person cannot: an OpenID Connect identity
    token's aud carries the client identifier of the relying party it
    was issued for. One column cannot hold both values, so the human
    login path passes the client identifier here instead.

    Every test below runs against the one issuer this suite
    configures, whose audience is AUDIENCE and which has nothing to do
    with CLIENT_ID, so the accepting and refusing halves of each pair
    cannot both pass by accident.
    """

    def test_a_token_stamped_with_the_override_validates(self):
        claims = federation.validate_token(
            self._token(audience=CLIENT_ID), self.issuer,
            audience=CLIENT_ID)

        self.assertEqual(CLIENT_ID, claims['aud'])

    def test_the_issuers_audience_is_refused_when_overridden(self):
        # The override replaces the issuer's audience rather than
        # being accepted alongside it. Accepting both would let a
        # workload's token in at the human door, which is a widening
        # no test would otherwise notice.
        with self.assertRaises(exceptions.TokenValidationFailed):
            federation.validate_token(
                self._token(audience=AUDIENCE), self.issuer,
                audience=CLIENT_ID)

    def test_without_an_override_the_issuers_audience_is_what_counts(self):
        claims = federation.validate_token(
            self._token(audience=AUDIENCE), self.issuer)

        self.assertEqual(AUDIENCE, claims['aud'])

    def test_a_client_identifier_is_refused_without_the_override(self):
        with self.assertRaises(exceptions.TokenValidationFailed):
            federation.validate_token(
                self._token(audience=CLIENT_ID), self.issuer)

    def test_an_empty_override_refuses_rather_than_falling_back(self):
        # The client identifier column has no minimum length, so an
        # issuer can hold an empty one. Treating that as "use the
        # issuer's audience" would verify a human token against the
        # workload audience, which is exactly the widening the
        # override exists to prevent.
        with self.assertRaises(exceptions.TokenValidationFailed):
            federation.validate_token(
                self._token(audience=AUDIENCE), self.issuer, audience='')

    def test_an_override_changes_nothing_else_about_the_decode(self):
        # The security properties of validation are not per audience.
        # An expired token, or one signed by the wrong key, is refused
        # on the human path exactly as it is on the workload one.
        with self.assertRaises(exceptions.TokenValidationFailed):
            federation.validate_token(
                self._token(audience=CLIENT_ID, exp_delta=-1), self.issuer,
                audience=CLIENT_ID)

        with self.assertRaises(exceptions.TokenValidationFailed):
            federation.validate_token(
                self._token(audience=CLIENT_ID, key=_keypair()), self.issuer,
                audience=CLIENT_ID)


class JWKSCachingTestCase(FederationTestCase):
    def test_the_fetch_timeout_is_short_enough_to_free_a_worker(self):
        # The fetch happens while holding the issuer's refetch lock, so
        # PyJWT's thirty second default would let an unreachable
        # provider pin an API worker for thirty seconds per queued
        # request. That is a denial of service arranged by anyone able
        # to interfere with the provider's network path.
        federation.validate_token(self._token(), self.issuer)
        client, _ = federation.JWKS_CACHE._client_and_lock(
            str(self.issuer.uuid), self.issuer.jwks_uri)

        self.assertEqual(
            federation.config.FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS,
            client.timeout)
        self.assertLessEqual(client.timeout, 10)

    def test_the_key_set_is_fetched_once_and_then_cached(self):
        for _ in range(5):
            federation.validate_token(self._token(), self.issuer)
        self.assertEqual(1, len(self.fetches))

    def test_an_unknown_kid_triggers_exactly_one_refetch(self):
        federation.validate_token(self._token(), self.issuer)
        self.assertEqual(1, len(self.fetches))

        # The issuer rotates: a new key, and a token signed with it.
        rotated = _keypair()
        self.keys['key-2'] = rotated

        claims = federation.validate_token(
            self._token(kid='key-2', key=rotated), self.issuer)
        self.assertEqual(GITHUB, claims['iss'])
        self.assertEqual(2, len(self.fetches))

    def test_a_kid_that_never_appears_does_not_fetch_forever(self):
        federation.validate_token(self._token(), self.issuer)
        before = len(self.fetches)

        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(kid='nope', key=_keypair()), self.issuer)

        # One refetch to check whether the key is newly published, and
        # then it gives up rather than retrying per request.
        self.assertEqual(before + 1, len(self.fetches))

    def test_concurrent_unknown_kids_collapse_into_one_fetch(self):
        # The stampede this cache exists to prevent: fifty CI jobs
        # presenting tokens signed with a freshly rotated key must not
        # become fifty requests to the identity provider.
        #
        # Read this as a behavioural guarantee rather than as evidence
        # for our lock. PyJWT 2.14 takes a per-client RLock across
        # get_signing_key, so it now collapses these threads by itself
        # and this passes with JWKSCache's lock removed entirely
        # (measured). It is still worth having -- the guarantee is what
        # the identity provider cares about, whoever provides it -- but
        # the property only our code provides is cross-issuer
        # isolation, which
        # test_a_slow_issuer_does_not_delay_a_healthy_one covers.
        federation.validate_token(self._token(), self.issuer)
        self.fetches.clear()

        rotated = _keypair()
        self.keys['key-2'] = rotated
        tokens = [self._token(kid='key-2', key=rotated) for _ in range(20)]
        # Wide enough that every thread is inside the refetch window at
        # once, so the threads genuinely overlap rather than completing
        # one at a time.
        self.fetch_delay = 0.1

        barrier = threading.Barrier(len(tokens))
        errors = []

        def _validate(token):
            try:
                barrier.wait(timeout=10)
                federation.validate_token(token, self.issuer)
            except Exception as e:      # reported below
                errors.append(e)

        threads = [threading.Thread(target=_validate, args=(t,))
                   for t in tokens]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        self.assertEqual([], errors)
        self.assertEqual(
            1, len(self.fetches),
            'concurrent unknown-kid lookups stampeded the issuer')

    def test_a_slow_issuer_does_not_delay_a_healthy_one(self):
        # What the per-issuer lock uniquely buys, and the reason it is
        # keyed on the issuer rather than being one lock for the cache.
        # A provider which has gone dark holds its own lock for the
        # whole fetch timeout; a token from a different provider must
        # not queue behind it.
        #
        # Deliberately not asserting on PyJWT's behaviour: its lock is
        # per client, and one client per issuer means it would isolate
        # these too. This pins the composite guarantee, and fails if
        # JWKSCache is ever collapsed onto a single shared lock.
        slow = TrustedIssuer.new(
            'authentik', AUTHENTIK, AUTHENTIK_JWKS, AUDIENCE)
        # A second is plenty: a shared lock would make the healthy
        # exchange wait out the whole of it, so the half second
        # threshold below still has a 2x margin, and the suite does not
        # pay three seconds a run for it.
        self.fetch_delays[AUTHENTIK_JWKS] = 1

        errors = []

        def _slow_exchange():
            try:
                federation.validate_token(
                    self._token(issuer=AUTHENTIK), slow)
            except Exception as e:      # reported below
                errors.append(e)

        thread = threading.Thread(target=_slow_exchange)
        thread.start()
        try:
            # Wait for the slow fetch to actually be in progress, so
            # the healthy issuer is contending with a held lock rather
            # than racing the thread's startup.
            self.assertTrue(self.fetch_started.wait(timeout=10))

            started = time.monotonic()
            federation.validate_token(self._token(), self.issuer)
            elapsed = time.monotonic() - started
        finally:
            thread.join(timeout=30)

        # Joined with a timeout, so say whether it actually finished.
        # Otherwise a wedged fetch leaks a thread into the rest of the
        # suite instead of failing here.
        self.assertFalse(
            thread.is_alive(), 'the slow issuer\'s exchange never finished')
        self.assertEqual([], errors)
        self.assertLess(
            elapsed, 0.5,
            'a healthy issuer waited on a slow one\'s JWKS fetch')

    def test_repointing_an_issuers_jwks_uri_replaces_the_client(self):
        federation.validate_token(self._token(), self.issuer)
        self.assertEqual(1, len(self.fetches))

        # The operator repoints the issuer. The old client's cached
        # keys are no longer the right answer.
        self.issuer.update(GITHUB, GITHUB_JWKS + '2', AUDIENCE)
        federation.validate_token(self._token(), self.issuer)
        self.assertEqual(2, len(self.fetches))


class BoundedJWKSFetchTestCase(FederationTestCase):
    """The byte cap and the body deadline on the JWKS fetch.

    PyJWT is handed a timeout and that timeout is per socket
    operation: it bounds the connect and each read, never the
    transfer, and its own fetch then hands the response to json.load.
    So without these two guards a trusted issuer whose jwks_uri starts
    answering with an HTML login page, a tarball, or one byte just
    inside each read timeout holds an API worker for as long as it
    likes while the body accumulates in memory -- on
    POST /auth/federated and POST /auth/login, neither of which takes
    a credential.

    The administrator-only discovery fetch has had both guards since
    it was written, with the reasoning in
    FEDERATION_DISCOVERY_MAX_BYTES' own description. This is the same
    pair on the anonymous half of it (issue 5141).

    The clock is driven rather than waited on, so these are fast and
    cannot flake on a loaded runner. It is patched as federation's own
    name for the time module rather than through it, because
    time.monotonic is the process clock: patching that would move
    PyJWT's cooldown window too, which is the hazard
    JWKSRotationCooldownTestCase documents.
    """

    def _driven_clock(self, readings):
        """Patch federation's monotonic clock with a callable."""
        clock = mock.patch.object(
            federation, 'time', mock.Mock(monotonic=readings))
        clock.start()
        self.addCleanup(clock.stop)

    def test_the_bounded_client_is_what_the_cache_builds(self):
        # The wiring. The guards can be perfect and never be reached,
        # which is how the fetch timeout was once wrong.
        federation.validate_token(self._token(), self.issuer)
        client, _ = federation.JWKS_CACHE._client_and_lock(
            str(self.issuer.uuid), self.issuer.jwks_uri)

        self.assertIsInstance(client, federation.BoundedPyJWKClient)

    def test_an_oversized_key_set_is_refused(self):
        cap = mock.patch.object(
            federation.config, 'FEDERATION_JWKS_MAX_BYTES', 64)
        cap.start()
        self.addCleanup(cap.stop)

        e = self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)
        self.assertIn('FEDERATION_JWKS_MAX_BYTES', str(e))

        # The provider was asked, so this is the cap refusing a body
        # rather than something refusing the fetch before it happened.
        self.assertEqual([GITHUB_JWKS], self.fetches)

    def test_a_key_set_inside_the_cap_is_accepted(self):
        # So the refusal above cannot pass by refusing every key set.
        # Run on the same issuer straight after a refusal, which also
        # shows a failed fetch leaves nothing cached to get in the way.
        cap = mock.patch.object(
            federation.config, 'FEDERATION_JWKS_MAX_BYTES', 64)
        cap.start()
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)
        cap.stop()

        claims = federation.validate_token(self._token(), self.issuer)
        self.assertEqual(GITHUB, claims['iss'])

    def test_a_dripped_key_set_is_refused_on_the_transfer_deadline(self):
        # One reading to set the deadline, then a clock far past it.
        # What this proves is that the read loop consults a deadline at
        # all, which is the thing that was missing.
        readings = []

        def clock():
            readings.append(None)
            return 0.0 if len(readings) == 1 else 100.0

        self._driven_clock(clock)

        e = self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)
        self.assertIn('FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS', str(e))
        self.assertIn('dripping a response', str(e))

    def test_the_body_deadline_starts_after_the_response_arrives(self):
        # The distinction worth pinning: the deadline has to begin once
        # the response has started, because the connect carries this
        # same value as its own timeout and a legitimately slow TLS
        # handshake would otherwise eat the body's allowance -- and be
        # reported as a provider dripping a response, which is a
        # misdiagnosis an operator cannot see through. Asserted as an
        # ordering, because that is the property.
        fetched_when_read = []

        def clock():
            fetched_when_read.append(len(self.fetches))
            return 0.0

        self._driven_clock(clock)
        federation.validate_token(self._token(), self.issuer)

        self.assertTrue(fetched_when_read)
        self.assertEqual(
            1, fetched_when_read[0],
            'the deadline was set before the response arrived')

    def test_a_prompt_key_set_does_not_hit_the_transfer_deadline(self):
        # The same driven clock, never advanced, so the refusal above
        # is the deadline rather than the patching.
        self._driven_clock(lambda: 0.0)

        claims = federation.validate_token(self._token(), self.issuer)
        self.assertEqual(GITHUB, claims['iss'])

    def test_a_body_which_is_not_json_is_refused_as_a_token_failure(self):
        # The likeliest operator mistake is a jwks_uri pointing at the
        # discovery document or at a login page. json.JSONDecodeError is
        # not a PyJWT exception, so left alone it escapes validation and
        # becomes an opaque 500 on an unauthenticated route.
        self._respond = lambda url: b'<html><body>Sign in</body></html>'
        fake_jwks.patch_transport(self, self._respond)

        e = self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)
        self.assertIn('did not return a JSON key set', str(e))

    def test_a_body_which_is_not_a_json_object_is_refused(self):
        self._respond = lambda url: b'[]'
        fake_jwks.patch_transport(self, self._respond)

        e = self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)
        self.assertIn('did not return a JSON object', str(e))

    def test_a_refused_fetch_does_not_wipe_a_cached_key_set(self):
        # A provider which starts answering with something oversized
        # must not cost us the key set we already hold: that would turn
        # one bad response into a refusal of every token until the
        # provider recovered.
        federation.validate_token(self._token(), self.issuer)

        cap = mock.patch.object(
            federation.config, 'FEDERATION_JWKS_MAX_BYTES', 64)
        cap.start()
        self.addCleanup(cap.stop)

        # An unrecognised key id forces a refetch, which the cap now
        # refuses.
        rotated = _keypair()
        self.keys['key-2'] = rotated
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(kid='key-2', key=rotated), self.issuer)

        # The key we already had still verifies, from the cache.
        claims = federation.validate_token(self._token(), self.issuer)
        self.assertEqual(GITHUB, claims['iss'])

    def test_redirects_are_still_refused_rather_than_followed(self):
        # PyJWT refuses a redirect by building its opener without a
        # handler which follows one, and the operator guide tells
        # operators that a jwks_uri must be the URL which answers.
        # Overriding fetch_data() builds that opener ourselves, so this
        # pins that we did not quietly get redirect following back.
        captured = []
        real_build_opener = urllib.request.build_opener

        def recording_build_opener(*handlers):
            captured.extend(handlers)
            return real_build_opener(*handlers)

        with mock.patch.object(urllib.request, 'build_opener',
                               recording_build_opener):
            federation.validate_token(self._token(), self.issuer)

        refusers = [h for h in captured
                    if isinstance(h, urllib.request.HTTPRedirectHandler)]
        self.assertEqual(1, len(refusers))
        self.assertIsNone(
            refusers[0].redirect_request(
                None, None, 302, 'Found', {},
                'https://elsewhere.example.com/jwks'),
            'a 302 from a jwks_uri would be followed')


class JWKSRotationCooldownTestCase(FederationTestCase):
    """The floor under refetches forced by an unrecognised key id.

    PyJWT 2.14 added this, and it changes what our exchange endpoint
    does. Before it, a token carrying a key id we had not seen bought
    its sender a JWKS fetch, every time -- and /auth/federated takes no
    credential, so the sender is anyone at all, and the fetch happens
    under the issuer's lock. The floor costs us a rotation landing
    inside the window not being recognised until it elapses, which is
    the trade the setting documents.

    JWKSCachingTestCase above is the other half of this: it runs with
    the cooldown at zero, which is what proves zero still means fetch
    on every unrecognised key id.
    """

    def setUp(self):
        super().setUp()
        # FederationTestCase turns the cooldown off so that fetch
        # counting means what it says. This class is about the
        # cooldown, so it puts it back.
        cooldown = mock.patch.object(
            federation.config,
            'FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS', 30)
        cooldown.start()
        self.addCleanup(cooldown.stop)
        federation.JWKS_CACHE = federation.JWKSCache()

    def test_the_window_is_ours_rather_than_pyjwts_default(self):
        # The wiring. The setting can be perfect and never reach the
        # client, which is how the timeout above was once wrong.
        federation.validate_token(self._token(), self.issuer)
        client, _ = federation.JWKS_CACHE._client_and_lock(
            str(self.issuer.uuid), self.issuer.jwks_uri)

        self.assertEqual(
            federation.config.FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS,
            client.cooldown_duration)

    def test_a_rotation_inside_the_window_waits_for_it(self):
        federation.validate_token(self._token(), self.issuer)
        self.assertEqual(1, len(self.fetches))

        # The issuer rotates immediately after we fetched, so the new
        # key is real and we are still inside the cooldown.
        rotated = _keypair()
        self.keys['key-2'] = rotated

        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(kid='key-2', key=rotated), self.issuer)
        self.assertEqual(
            1, len(self.fetches),
            'an unrecognised key id fetched inside the cooldown window')

    def test_a_rotation_after_the_window_is_recognised(self):
        # The other half of the promise, and the half the operator
        # documentation actually rests on: the delay is a delay, not a
        # refusal that lasts until the cache expires. Without this, a
        # cooldown wired from the wrong setting or a clock that never
        # advanced would leave every test in this file passing while
        # federated exchanges failed for the whole cache lifespan.
        #
        # The window is moved by rewinding the client's own record of
        # its last fetch, rather than by sleeping through it: a real 30
        # second sleep in the unit suite is not worth the fidelity, and
        # a short real cooldown would be a wall-clock race on a loaded
        # runner. Patching time.monotonic is the obvious alternative
        # and is not used -- jwt.jwks_client.time is the time module
        # itself, so patching through it moves the clock for the whole
        # process. Reaching for a private attribute is deliberate: if
        # PyJWT renames it this raises AttributeError here, which is a
        # loud failure in the one test that would otherwise quietly
        # stop exercising the window.
        federation.validate_token(self._token(), self.issuer)
        self.assertEqual(1, len(self.fetches))

        rotated = _keypair()
        self.keys['key-2'] = rotated

        # Inside the window, the rotation is not yet visible. Asserted
        # here as well as in its own test so that this test proves the
        # window is what moved, rather than that it was never applied.
        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(kid='key-2', key=rotated), self.issuer)
        self.assertEqual(1, len(self.fetches))

        cooldown = federation.config.FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS
        client, _ = federation.JWKS_CACHE._client_and_lock(
            str(self.issuer.uuid), self.issuer.jwks_uri)
        client._last_successful_fetch -= (cooldown + 1)

        claims = federation.validate_token(
            self._token(kid='key-2', key=rotated), self.issuer)

        self.assertEqual(GITHUB, claims['iss'])
        self.assertEqual(
            2, len(self.fetches),
            'the rotated key was still not fetched after the window '
            'elapsed')

    def test_a_flood_of_invented_key_ids_costs_one_fetch(self):
        # The reason the window is worth its cost. Twenty tokens, each
        # naming a key id that has never existed, from a caller who
        # presented no credential to send them.
        federation.validate_token(self._token(), self.issuer)
        self.fetches.clear()

        for i in range(20):
            self.assertRaises(
                exceptions.TokenValidationFailed, federation.validate_token,
                self._token(kid='invented-%d' % i, key=_keypair()),
                self.issuer)

        self.assertEqual([], self.fetches)


class JWKSKeySetRefusalTestCase(FederationTestCase):
    """What a body which is not a key set is answered with.

    BoundedJWKSFetchTestCase above covers the two bounds on the fetch
    itself. These cover the refusals a jwks_uri pointed somewhere
    plausible but wrong produces once a body has arrived within them,
    and the premise the bounds rest on: that a fetch which fails does
    not arm PyJWT's rotation cooldown, so an anonymous caller gets an
    attempt per request rather than one per window.
    """

    def _serve(self, body):
        """Answer every fetch with these bytes, counting the fetches."""
        def _respond(url):
            if not url.startswith((GITHUB, AUTHENTIK)):
                return None
            self.fetches.append(url)
            return body
        fake_jwks.patch_transport(self, _respond)

    def test_a_key_set_with_no_usable_keys_is_a_refusal_not_a_500(self):
        # PyJWKSetError is a sibling of PyJWKClientError rather than a
        # subclass, so this used to escape validate_token entirely and
        # reach the generic handler as an opaque server error, once per
        # attempt. The likeliest way to produce it is a jwks_uri
        # pointed at the provider's discovery document.
        self._serve(b'{"keys": []}')

        e = self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)
        self.assertIn('no usable signing keys', str(e))

    def test_a_document_with_no_keys_member_is_a_refusal(self):
        self._serve(b'{"issuer": "https://example.com"}')

        self.assertRaises(
            exceptions.TokenValidationFailed, federation.validate_token,
            self._token(), self.issuer)

    def test_a_failed_fetch_does_not_arm_the_rotation_cooldown(self):
        """The premise of bounding the fetch, pinned rather than assumed.

        FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS reads like a backstop
        on how often an anonymous caller can force a fetch, and during
        a provider outage it is not one: PyJWT records the cooldown's
        timestamp after a successful fetch, so a fetch which raises
        never starts one. An anonymous caller inventing a novel kid per
        request therefore gets one attempt per request, which is why
        what one attempt can cost has to be bounded instead. The
        sibling assertion in BoundedJWKSFetchTestCase is the healthy
        case, where a successful fetch has armed the window.
        """
        cooldown = mock.patch.object(
            federation.config,
            'FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS', 300)
        cooldown.start()
        self.addCleanup(cooldown.stop)
        federation.JWKS_CACHE = federation.JWKSCache()
        self._serve(b'<html>provider is down</html>')

        for _ in range(3):
            self.assertRaises(
                exceptions.TokenValidationFailed, federation.validate_token,
                self._token(), self.issuer)

        # Three requests, three attempts. A cooldown which had been
        # armed by the first failure would have suppressed the others.
        self.assertEqual(3, len(self.fetches))


class ClaimMatchingTestCase(base.ShakenFistTestCase):
    def test_an_exact_matcher_compares_exactly(self):
        self.assertTrue(federation.claim_matches('a', 'a'))
        self.assertFalse(federation.claim_matches('a', 'b'))
        self.assertFalse(federation.claim_matches('ab', 'a'))
        self.assertFalse(federation.claim_matches('a', 'ab'))

    def test_an_enumerated_matcher_accepts_any_alternative(self):
        self.assertTrue(federation.claim_matches('b', ['a', 'b']))
        self.assertFalse(federation.claim_matches('c', ['a', 'b']))

    def test_there_is_no_globbing(self):
        # The property the whole design rests on. shakenfist/* must not
        # match, or registering shakenfist-evil becomes an attack.
        self.assertFalse(
            federation.claim_matches('shakenfist/evil', 'shakenfist/*'))
        self.assertFalse(
            federation.claim_matches('shakenfist/ryll', 'shakenfist/'))

    def test_non_string_claim_values_never_match(self):
        # A claim of 1 must not satisfy a matcher of "1": a federation
        # that coerces is one that eventually accepts the wrong thing.
        self.assertFalse(federation.claim_matches(1, '1'))
        self.assertFalse(federation.claim_matches(True, 'true'))
        self.assertFalse(federation.claim_matches(None, 'None'))

    def test_a_list_claim_matches_by_membership(self):
        # Which is what makes a group claim able to grant anything:
        # providers write a person's groups as an array of strings.
        self.assertTrue(federation.claim_matches(['a'], 'a'))
        self.assertTrue(federation.claim_matches(['a', 'b', 'c'], 'b'))
        self.assertFalse(federation.claim_matches(['a', 'b'], 'c'))

    def test_a_list_claim_against_an_enumerated_matcher(self):
        self.assertTrue(federation.claim_matches(['a', 'b'], ['b', 'c']))
        self.assertFalse(federation.claim_matches(['a', 'b'], ['c', 'd']))

    def test_a_non_string_element_is_skipped_not_stringified(self):
        # The coercion argument applies element by element too.
        self.assertFalse(federation.claim_matches([1, 'a'], '1'))
        self.assertFalse(federation.claim_matches([True, 'a'], 'true'))
        self.assertFalse(federation.claim_matches([None, 'a'], 'None'))
        self.assertTrue(federation.claim_matches([1, 'a'], 'a'))

    def test_a_non_string_alternative_is_skipped_not_stringified(self):
        # The matcher side of the same argument, which rule creation
        # refuses to write -- so reaching here means a damaged row, and
        # the safe reading of one is that it grants nothing rather than
        # that it grants a coerced match.
        self.assertFalse(federation.claim_matches('1', [1]))
        self.assertFalse(federation.claim_matches(['1'], [1]))
        self.assertFalse(federation.claim_matches('true', [True]))
        self.assertTrue(federation.claim_matches(['a', '1'], [1, 'a']))

    def test_a_list_inside_a_list_is_not_descended_into(self):
        # Membership is one level deep. A claim shaped like this is a
        # provider doing something unexpected, and the safe reading of
        # an unexpected shape is that it grants nothing.
        self.assertFalse(federation.claim_matches([['a']], 'a'))
        self.assertFalse(federation.claim_matches([['a']], ['a']))

    def test_an_empty_list_claim_matches_nothing(self):
        # A person in no groups is entitled to nothing, the same way an
        # empty matcher list already accepts nothing.
        self.assertFalse(federation.claim_matches([], 'a'))
        self.assertFalse(federation.claim_matches([], ['a']))

    def test_there_is_no_globbing_in_a_list_claim(self):
        # The same property as the scalar case, which widening the
        # claim side must not have quietly dropped.
        self.assertFalse(
            federation.claim_matches(['shakenfist/evil'], 'shakenfist/*'))
        self.assertFalse(
            federation.claim_matches(['shakenfist/ryll'], 'shakenfist/'))

    def test_the_matched_values_are_the_ones_that_matched(self):
        self.assertEqual(
            ['a'], federation.matched_claim_values('a', 'a'))
        self.assertEqual(
            [], federation.matched_claim_values('a', 'b'))
        # In the order the claim listed them, not the matcher's order.
        self.assertEqual(
            ['b', 'c'],
            federation.matched_claim_values(['a', 'b', 'c'], ['c', 'b']))
        # And not in sorted order, which the assertion above cannot
        # tell apart from the claim's order because the claim lists
        # them sorted. The order is the token's, whatever it is.
        self.assertEqual(
            ['c', 'b'],
            federation.matched_claim_values(['c', 'b'], ['a', 'b', 'c']))

    def test_every_bound_claim_must_be_present(self):
        self.assertRaises(
            exceptions.ClaimMismatch, federation.match_claims,
            {'repository': 'shakenfist/ryll'},
            {'repository': 'shakenfist/ryll', 'ref': 'refs/heads/develop'})

    def test_matching_returns_the_satisfied_claims(self):
        satisfied = federation.match_claims(
            {'repository': 'shakenfist/ryll', 'ref': 'refs/heads/develop',
             'sub': 'ignored'},
            {'repository': 'shakenfist/ryll',
             'ref': ['refs/heads/develop', 'refs/heads/main']})

        self.assertEqual(
            {'repository': 'shakenfist/ryll', 'ref': 'refs/heads/develop'},
            satisfied)

    def test_only_the_matched_elements_reach_provenance(self):
        # What the minted key records is the grant as it was actually
        # made. A person's complete group membership is not that, and
        # recording it would write every group of every person onto
        # every key they are ever issued.
        satisfied = federation.match_claims(
            {'groups': ['sf-admins', 'everyone', 'accounts-payable']},
            {'groups': 'sf-admins'})

        self.assertEqual({'groups': ['sf-admins']}, satisfied)

    def test_a_real_keycloak_identity_matches_a_group_rule(self):
        # Keycloak's group membership mapper writes full paths, so the
        # group this provider emits carries a leading slash. That is a
        # fact about the provider, not something to normalise away.
        claims = _captured_claims('keycloak-id-token-claims.json')
        self.assertEqual(['/sf-admins'], claims['groups'])

        self.assertEqual(
            {'groups': ['/sf-admins']},
            federation.match_claims(claims, {'groups': '/sf-admins'}))
        self.assertRaises(
            exceptions.ClaimMismatch, federation.match_claims,
            claims, {'groups': '/sf-operators'})

    def test_a_real_authentik_identity_matches_a_group_rule(self):
        # Authentik names the same group without a leading slash,
        # which is why each walkthrough states its own binding.
        claims = _captured_claims('authentik-id-token-claims.json')
        self.assertEqual(['sf-admins'], claims['groups'])

        self.assertEqual(
            {'groups': ['sf-admins']},
            federation.match_claims(claims, {'groups': 'sf-admins'}))
        self.assertRaises(
            exceptions.ClaimMismatch, federation.match_claims,
            claims, {'groups': 'sf-operators'})

    def test_an_empty_matcher_set_refuses_rather_than_matching(self):
        # Rule creation refuses to write one, so reaching here means a
        # damaged row -- and the safe reading of a damaged rule is that
        # it grants nothing.
        self.assertRaises(
            exceptions.ClaimMismatch, federation.match_claims,
            {'repository': 'shakenfist/ryll'}, {})


class MatchingRulesTestCase(FederationTestCase):
    """Which of the cluster's rules one verified identity satisfies.

    A human login has no rule named in the request, so this is where
    the set of credentials a person is entitled to is decided. The
    tests are about what must not happen: another provider's rule
    matching, a damaged rule refusing a login the cluster's other
    rules would have granted, and an order that depends on how the
    database returned the rows.
    """

    def setUp(self):
        super().setUp()
        # A second provider, so "this issuer's rules" is a question
        # with a wrong answer available.
        TrustedIssuer.new('authentik', AUTHENTIK, AUTHENTIK_JWKS, AUDIENCE)

        self.claims = {
            'iss': GITHUB,
            'repository': 'shakenfist/ryll',
            'ref': 'refs/heads/develop',
            'sub': 'repo:shakenfist/ryll:ref:refs/heads/develop'
        }

    def _rule(self, namespace='ci', name='ryll', issuer='github',
              bound_claims=None, key_ttl=3600):
        return MappingRule.new(
            namespace, name, issuer,
            bound_claims or {'repository': 'shakenfist/ryll'},
            ['blob.read'], key_ttl, '%s-%s' % (namespace, name))

    def _pair(self, rule, **damage):
        """One rule paired with its policy, optionally damaged.

        Rule creation refuses to write a policy which binds no claims,
        grants no scopes or mints keys with no lifetime, so the only
        way to hold one is to build it here. That is the point: such a
        row means something has gone wrong with the database, and a
        login has to survive one without refusing everybody.
        """
        attrs = self.mock_mariadb.mapping_rule_attributes[str(rule.uuid)]
        if damage:
            attrs = attrs.model_copy(update=damage)
        return (rule, attrs)

    def test_a_rule_for_another_issuer_is_not_matched(self):
        # Deliberately handed every rule on the cluster rather than
        # the accessor's issuer filtered listing. The filter is an
        # argument a caller passes; which issuer a rule accepts is an
        # authorisation question, and the answer must not depend on
        # the caller having asked for the right subset.
        self._rule()
        self._rule(name='elsewhere', issuer='authentik')

        matched, skipped = federation.matching_rules(
            self.claims, 'github', rules_with_attributes())

        self.assertEqual(['ryll'], [rule.name for rule, _, _ in matched])
        self.assertEqual(0, skipped)

    def test_a_non_matching_rule_does_not_hide_a_matching_one(self):
        # Neither a claim whose value differs nor one the token does
        # not carry is a skip: a login evaluates every rule the
        # cluster holds, so most of them not matching is the ordinary
        # case rather than a damaged cluster.
        self._rule(name='another-repo',
                   bound_claims={'repository': 'shakenfist/imago'})
        self._rule(name='absent-claim',
                   bound_claims={'environment': 'production'})
        self._rule()

        matched, skipped = federation.matching_rules(
            self.claims, 'github', rules_with_attributes(issuer='github'))

        self.assertEqual(['ryll'], [rule.name for rule, _, _ in matched])
        self.assertEqual(0, skipped)

    def test_nothing_matching_is_an_empty_answer_rather_than_a_failure(self):
        self._rule(bound_claims={'repository': 'shakenfist/imago'})

        self.assertEqual(
            ([], 0),
            federation.matching_rules(
                self.claims, 'github',
                rules_with_attributes(issuer='github')))

    def test_the_satisfied_claims_are_the_tokens_values(self):
        # Not the rule's matchers, and not every claim the token
        # carried: a minted key's provenance should describe the grant
        # as it was made.
        self._rule(bound_claims={
            'repository': 'shakenfist/ryll',
            'ref': ['refs/heads/develop', 'refs/heads/main']})

        matched, _ = federation.matching_rules(
            self.claims, 'github', rules_with_attributes(issuer='github'))

        self.assertEqual(
            {'repository': 'shakenfist/ryll', 'ref': 'refs/heads/develop'},
            matched[0][2])

    def test_a_rule_which_grants_no_scopes_is_skipped_and_counted(self):
        # A key with no scopes is not a credential this cluster knows
        # how to describe, so the rule grants nothing -- but it must
        # not refuse the rule beside it either.
        good = self._rule()
        damaged = self._rule(name='no-scopes')

        matched, skipped = federation.matching_rules(
            self.claims, 'github',
            [self._pair(damaged, scopes=[]), self._pair(good)])

        self.assertEqual(['ryll'], [rule.name for rule, _, _ in matched])
        self.assertEqual(1, skipped)

    def test_a_rule_which_binds_no_claims_is_skipped_and_counted(self):
        # match_claims() refuses an empty matcher set rather than
        # treating it as matching every identity, which is the
        # behaviour being relied on here.
        self.assertRaises(
            exceptions.ClaimMismatch, federation.match_claims,
            self.claims, {})

        good = self._rule()
        damaged = self._rule(name='no-claims')

        # That refusal must not become a refusal of the whole login,
        # and the rule must be counted rather than disappearing into
        # the population of rules this person simply does not match.
        matched, skipped = federation.matching_rules(
            self.claims, 'github',
            [self._pair(damaged, bound_claims={}), self._pair(good)])

        self.assertEqual(['ryll'], [rule.name for rule, _, _ in matched])
        self.assertEqual(1, skipped)

    def test_a_rule_which_mints_no_lifetime_is_skipped_and_counted(self):
        good = self._rule()
        damaged = self._rule(name='no-ttl')

        matched, skipped = federation.matching_rules(
            self.claims, 'github',
            [self._pair(damaged, key_ttl=0), self._pair(good)])

        self.assertEqual(['ryll'], [rule.name for rule, _, _ in matched])
        self.assertEqual(1, skipped)

    def test_the_order_is_namespace_then_rule_name(self):
        # So that a login which is capped, or which fails part way
        # through minting, mints the same subset every time.
        self._rule(namespace='zebra', name='alpha')
        self._rule(namespace='ci', name='zulu')
        self._rule(namespace='ci', name='alpha')

        matched, _ = federation.matching_rules(
            self.claims, 'github', rules_with_attributes(issuer='github'))

        self.assertEqual(
            [('ci', 'alpha'), ('ci', 'zulu'), ('zebra', 'alpha')],
            [(rule.namespace, rule.name) for rule, _, _ in matched])

    def test_matching_reads_nothing(self):
        # The policy arrives with the rule, and matching must not undo
        # that by reading a rule's attributes back per rule. This is
        # the property which makes a login cost a bounded number of
        # round trips whatever the cluster holds.
        self._rule()
        self._rule(name='another', bound_claims={'repository': 'other'})
        pairs = rules_with_attributes(issuer='github')

        with mock.patch.object(MappingRule, '_attributes') as attributes:
            matched, skipped = federation.matching_rules(
                self.claims, 'github', pairs)

        self.assertEqual(1, len(matched))
        self.assertEqual(0, skipped)
        attributes.assert_not_called()


class TokenIdentityTestCase(FederationTestCase):
    """The value replay refusal is keyed on."""

    def test_the_jti_is_used_when_the_issuer_provides_one(self):
        token = self._token(claims={'jti': 'abc-123'})
        self.assertEqual(
            'abc-123',
            federation.token_identity(token, {'jti': 'abc-123'}))

    def test_a_token_with_no_jti_falls_back_to_a_hash(self):
        token = self._token()
        identity = federation.token_identity(token, {})

        self.assertTrue(identity.startswith('sha256:'))
        self.assertEqual(71, len(identity))

    def test_re_encoding_the_signature_does_not_change_the_identity(self):
        # base64url leaves four don't-care bits in the final character
        # of a 256 byte signature, and the padding is optional, so one
        # signature has many spellings. If the identity were derived
        # from the signature text an attacker could replay a token once
        # per spelling, so it is derived from the signed material
        # instead.
        #
        # This used to be written as "spellings PyJWT will verify",
        # measured at 48 for an RS256 token. PyJWT 2.14 tightened its
        # decoder to the canonical spelling alone, which takes that
        # count to one and would have quietly turned this into a test
        # of nothing. The property we need does not depend on how
        # strict the decoder of the day is, so it is asserted over the
        # spellings themselves.
        token = self._token()
        head, signature = token.rsplit('.', 1)
        identities = set()

        for char in string.ascii_letters + string.digits + '-_':
            for padding in ('', '=', '=='):
                candidate = head + '.' + signature[:-1] + char + padding
                identities.add(federation.token_identity(candidate, {}))

        # Every candidate is a re-spelling of one token, so they must
        # all share that token's identity. Asserting the value rather
        # than just the count: a token_identity which started keying on
        # the signature text would still produce a single identity here
        # if it produced one per call, and a set of size one proves
        # nothing about which value it holds.
        self.assertEqual({federation.token_identity(token, {})}, identities)

    def test_the_fallback_is_stable_for_one_token(self):
        token = self._token()
        self.assertEqual(federation.token_identity(token, {}),
                         federation.token_identity(token, {}))

    def test_the_fallback_differs_between_tokens(self):
        first = self._token(claims={'ref': 'refs/heads/develop'})
        second = self._token(claims={'ref': 'refs/heads/main'})

        self.assertNotEqual(federation.token_identity(first, {}),
                            federation.token_identity(second, {}))

    def test_the_fallback_does_not_contain_the_signature(self):
        # The signature is the secret half of the credential and has no
        # business sitting in a table, which is why it is hashed.
        token = self._token()
        signature = token.rsplit('.', 1)[-1]

        self.assertNotIn(signature, federation.token_identity(token, {}))

    def test_an_absurdly_long_jti_falls_back_rather_than_truncating(self):
        # A truncated identity would make two different tokens look
        # like the same one, which is a false replay refusal.
        token = self._token()
        identity = federation.token_identity(token, {'jti': 'x' * 4096})

        self.assertTrue(identity.startswith('sha256:'))

    def test_a_non_string_jti_falls_back(self):
        token = self._token()
        for junk in (12345, ['a'], {'a': 1}, None, ''):
            self.assertTrue(
                federation.token_identity(token, {'jti': junk}).startswith(
                    'sha256:'),
                f'{junk!r} was not rejected as a jti')


class RateLimitTestCase(FederationTestCase):
    def setUp(self):
        super().setUp()

        # Pin the clock the rate limiter sees to the middle of a
        # window, so every call in a test lands in the same window by
        # construction rather than by luck: on the real clock, two
        # calls straddling a minute boundary get separate counters and
        # the limit never trips (issue 3769). The federation module's
        # time reference is replaced rather than time.time itself, so
        # nothing else sees the frozen clock.
        # monotonic is the real one: the stand-in has to answer
        # everything federation asks of the time module, and the JWKS
        # fetch's body deadline asks for monotonic.
        self.frozen_time = 1700000010.0  # a window boundary plus 30s
        self.mock_time = mock.Mock(
            time=mock.Mock(return_value=self.frozen_time),
            monotonic=time.monotonic)
        patcher = mock.patch.object(federation, 'time', self.mock_time)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_under_the_limit_is_allowed(self):
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', 5):
            for _ in range(5):
                federation.enforce_rate_limit('10.0.0.1')

    def test_over_the_limit_raises(self):
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', 2):
            federation.enforce_rate_limit('10.0.0.1')
            federation.enforce_rate_limit('10.0.0.1')
            self.assertRaises(
                exceptions.RateLimited,
                federation.enforce_rate_limit, '10.0.0.1')

    def test_sources_are_counted_separately(self):
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', 1):
            federation.enforce_rate_limit('10.0.0.1')
            federation.enforce_rate_limit('10.0.0.2')

            self.assertRaises(
                exceptions.RateLimited,
                federation.enforce_rate_limit, '10.0.0.1')

    def test_zero_writes_no_rows_at_all(self):
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', 0):
            for _ in range(100):
                federation.enforce_rate_limit('10.0.0.1')

        self.assertEqual({}, self.mock_mariadb.federation_rate_limits)

    def test_a_negative_limit_disables_rather_than_refusing_everything(self):
        # An operator who types -1 meaning "off" gets off, not a
        # cluster where federation refuses every request.
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', -1):
            federation.enforce_rate_limit('10.0.0.1')

    def test_the_window_is_a_whole_number_of_windows_from_the_epoch(self):
        # Every node must agree on where the window starts, or the
        # limit is per node rather than cluster wide.
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', 10):
            federation.enforce_rate_limit('10.0.0.1')

        [(_, window)] = self.mock_mariadb.federation_rate_limits
        self.assertEqual(0, window % federation.RATE_LIMIT_WINDOW_SECONDS)
        self.assertLessEqual(window, self.frozen_time)
        self.assertGreater(
            window + federation.RATE_LIMIT_WINDOW_SECONDS, self.frozen_time)

    def test_a_new_window_is_a_clean_slate(self):
        # The rollover the fixed window promises: the counter does not
        # follow the caller into the next window.
        with mock.patch.object(
                federation.config, 'FEDERATION_RATE_LIMIT_PER_MINUTE', 1):
            federation.enforce_rate_limit('10.0.0.1')
            self.assertRaises(
                exceptions.RateLimited,
                federation.enforce_rate_limit, '10.0.0.1')

            self.mock_time.time.return_value = (
                self.frozen_time + federation.RATE_LIMIT_WINDOW_SECONDS)
            federation.enforce_rate_limit('10.0.0.1')

    def test_a_database_failure_propagates_rather_than_allowing(self):
        with mock.patch.object(
                federation.config,
                'FEDERATION_RATE_LIMIT_PER_MINUTE', 10), \
                mock.patch('shakenfist.mariadb.count_federated_attempt',
                           side_effect=exceptions.DatabaseUnavailable('x')):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                federation.enforce_rate_limit, '10.0.0.1')


class ReplayRefusalTestCase(FederationTestCase):
    def setUp(self):
        super().setUp()
        self.rule = MappingRule.new(
            'ci', 'ryll', 'github', {'repository': 'shakenfist/ryll'},
            ['blob.read'], 3600, 'ryll-ci')

    def test_the_first_presentation_is_allowed(self):
        federation.refuse_replay(
            self._token(), {'jti': 'a', 'exp': time.time() + 300},
            self.rule)

    def test_the_second_presentation_raises(self):
        claims = {'jti': 'a', 'exp': time.time() + 300}
        federation.refuse_replay(self._token(), claims, self.rule)

        self.assertRaises(
            exceptions.TokenReplayed, federation.refuse_replay,
            self._token(), claims, self.rule)

    def test_the_same_token_against_a_second_rule_is_allowed(self):
        other = MappingRule.new(
            'ci', 'ryll-two', 'github', {'repository': 'shakenfist/ryll'},
            ['blob.read'], 3600, 'ryll-ci')
        claims = {'jti': 'a', 'exp': time.time() + 300}

        federation.refuse_replay(self._token(), claims, self.rule)
        federation.refuse_replay(self._token(), claims, other)

    def test_the_record_carries_the_tokens_own_expiry(self):
        expiry = time.time() + 1234
        federation.refuse_replay(
            self._token(), {'jti': 'a', 'exp': expiry}, self.rule)

        self.assertEqual(
            [expiry], list(self.mock_mariadb.federation_replay.values()))

    def test_a_token_with_no_exp_is_refused_rather_than_given_one(self):
        # validate_token requires exp, so reaching here without one
        # means validation was skipped. Inventing a lifetime for the
        # replay record would be inventing how long the protection
        # lasts.
        for junk in (None, 'soon', True):
            self.assertRaises(
                exceptions.TokenValidationFailed, federation.refuse_replay,
                self._token(), {'jti': 'a', 'exp': junk}, self.rule)

    def test_a_database_failure_propagates_rather_than_allowing(self):
        with mock.patch('shakenfist.mariadb.record_federated_exchange',
                        side_effect=exceptions.DatabaseUnavailable('x')):
            self.assertRaises(
                exceptions.DatabaseUnavailable, federation.refuse_replay,
                self._token(), {'jti': 'a', 'exp': time.time() + 300},
                self.rule)


class JWKSTrustAnchorTestCase(base.ShakenFistTestCase):
    """Which certificate authorities may vouch for a JWKS endpoint.

    An identity provider run inside an organisation is usually behind
    that organisation's own CA, so there has to be a way to tell the
    cluster about it. The hazard is in how: the short spelling,
    ssl.create_default_context(cafile=...), loads the named file
    *instead of* the system store rather than as well as it, so
    configuring a private Authentik would silently stop GitHub tokens
    from verifying -- and it would do so at the moment somebody adds a
    second issuer, weeks after the change that caused it.

    So the union is the property under test, and both halves of it are
    asserted separately. It is also worth pinning that widening who may
    vouch did not weaken what is checked: hostname verification and
    expiry are still on.
    """

    def setUp(self):
        super().setUp()

        # A CA nobody has heard of, which is the point: if it turns up
        # in a context's anchors it can only have come from the bundle.
        key = _keypair()
        now = datetime.datetime.now(datetime.timezone.utc)
        name = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, 'sf-test-private-ca')])
        self.certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(
                x509.BasicConstraints(ca=True, path_length=None),
                critical=True)
            .sign(key, hashes.SHA256()))

        handle, self.bundle = tempfile.mkstemp(suffix='.pem')
        with open(handle, 'wb') as f:
            f.write(self.certificate.public_bytes(serialization.Encoding.PEM))
        self.addCleanup(os.unlink, self.bundle)

    def _subjects(self, context):
        return [
            dict(pair for part in cert['subject'] for pair in part).get(
                'commonName')
            for cert in context.get_ca_certs()
        ]

    def test_no_bundle_configured_means_no_context(self):
        # The ordinary case. None leaves PyJWKClient to build its own
        # default context, which is exactly what a public issuer needs.
        with mock.patch.object(
                federation.config, 'FEDERATION_JWKS_CA_BUNDLE', ''):
            self.assertIsNone(federation.jwks_ssl_context())

    def test_a_configured_bundle_is_trusted(self):
        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE', self.bundle):
            context = federation.jwks_ssl_context()

        self.assertIsNotNone(context)
        self.assertIn('sf-test-private-ca', self._subjects(context))

    def test_the_bundle_is_added_to_the_system_anchors(self):
        # The regression for the cafile= spelling. Asserted by count
        # rather than by naming a well known root, because which roots
        # a distribution ships is not ours to depend on: one more than
        # the default context has is the union, and exactly one is the
        # substitution.
        default = len(ssl.create_default_context().get_ca_certs())
        self.assertGreater(
            default, 1, 'no system trust store, so this proves nothing')

        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE', self.bundle):
            context = federation.jwks_ssl_context()

        self.assertEqual(default + 1, len(context.get_ca_certs()))

    def test_widening_the_anchors_does_not_relax_verification(self):
        # A bundle says who may vouch for a certificate. It must not
        # become a way to stop checking that the certificate is for the
        # host we asked for, or that it is still valid.
        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE', self.bundle):
            context = federation.jwks_ssl_context()

        self.assertTrue(context.check_hostname)
        self.assertEqual(ssl.CERT_REQUIRED, context.verify_mode)

    def test_the_client_is_built_with_the_context(self):
        # The wiring. jwks_ssl_context can be perfect and still never
        # reach the fetch.
        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE', self.bundle):
            cache = federation.JWKSCache()
            client, _ = cache._client_and_lock('an-issuer', 'https://x/jwks')

        self.assertIsNotNone(client.ssl_context)
        self.assertIn('sf-test-private-ca', self._subjects(client.ssl_context))

    def test_a_bundle_path_that_does_not_exist_is_our_fault(self):
        # Unhandled, load_verify_locations raises FileNotFoundError from
        # PyJWKClient construction, which sits on the request path of an
        # unauthenticated endpoint. Neither TokenValidationFailed nor
        # anything else auth.py catches, so it escaped as `server error:
        # FileNotFoundError(2, 'No such file or directory')` on every
        # exchange from then on, naming no setting. A 500 no longer
        # names the exception either -- every 500 answers a bare
        # 'server error' -- which makes the unhandled version of this
        # strictly less diagnosable and this test more load bearing
        # than when it was written.
        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE',
                               '/no/such/jwks-ca.pem'):
            self.assertRaises(exceptions.JWKSTrustAnchorUnusable,
                              federation.jwks_ssl_context)

    def test_a_bundle_that_is_not_a_certificate_is_our_fault(self):
        # The other half: a file which exists and is not PEM raises
        # ssl.SSLError, which is a subclass of OSError and so is caught
        # by the same arm.
        handle, path = tempfile.mkstemp(suffix='.pem')
        with open(handle, 'wb') as f:
            f.write(b'this is not a certificate\n')
        self.addCleanup(os.unlink, path)

        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE', path):
            self.assertRaises(exceptions.JWKSTrustAnchorUnusable,
                              federation.jwks_ssl_context)

    def test_the_refusal_names_the_setting_and_the_path(self):
        # An errno with no mention of which setting caused it is the
        # part of the old behaviour that cost the debugging round, not
        # the 500 itself.
        with mock.patch.object(federation.config,
                               'FEDERATION_JWKS_CA_BUNDLE',
                               '/no/such/jwks-ca.pem'):
            try:
                federation.jwks_ssl_context()
                self.fail('expected JWKSTrustAnchorUnusable')
            except exceptions.JWKSTrustAnchorUnusable as e:
                self.assertIn('FEDERATION_JWKS_CA_BUNDLE', str(e))
                self.assertIn('/no/such/jwks-ca.pem', str(e))

    def test_a_bad_bundle_is_not_reported_as_a_bad_token(self):
        # The distinction the separate exception exists for.
        # TokenValidationFailed becomes a 401, which would tell somebody
        # holding a perfectly good token that it had been rejected and
        # send them to their identity provider to look for a fault which
        # is in our config file.
        self.assertFalse(
            issubclass(exceptions.JWKSTrustAnchorUnusable,
                       exceptions.TokenValidationFailed))


class FakeJWKSTransportTestCase(base.ShakenFistTestCase):
    """That the JWKS fake is intercepting at all.

    Every other test in this file and in the two exchange modules
    assumes locally generated keys are being served. When that
    assumption broke -- PyJWT 2.14 stopped calling urlopen, so the
    patches those modules carried stopped matching -- nothing said so.
    The tests made real HTTPS requests to GitHub, got GitHub's genuine
    key set, and failed as though the exchange endpoint were refusing
    valid tokens. Diagnosing that cost an afternoon.

    So this asserts the interception itself, and is the one test that
    should be read first when a PyJWT upgrade makes the federation
    tests fail confusingly. If it fails, the fake is not in the path
    and no other failure in these modules means what it says.
    """

    def setUp(self):
        super().setUp()
        self.key = _keypair()
        self.fetches = []
        fake_jwks.patch_transport(self, self._respond)

    def _respond(self, url):
        if not url.startswith(GITHUB):
            return None

        self.fetches.append(url)
        return json.dumps(
            fake_jwks.jwks_document({'key-1': self.key})).encode('utf-8')

    def test_the_fake_answers_a_real_pyjwkclient(self):
        # Built the way JWKSCache builds one, so this follows PyJWT's
        # actual fetch path rather than a convenient stand-in.
        client = jwt.PyJWKClient(
            GITHUB_JWKS, cache_jwk_set=True, lifespan=300, timeout=5)

        document = client.fetch_data()

        self.assertEqual(
            [GITHUB_JWKS], self.fetches,
            'the JWKS fake did not intercept: PyJWT has moved its fetch '
            'again and shakenfist/tests/fake_jwks.py needs a new patch '
            'target, or these tests are dialling the real internet')
        self.assertEqual(
            ['key-1'], [k['kid'] for k in document['keys']])

    def test_a_signing_key_lookup_reaches_the_fake(self):
        # The path the federation code actually takes. fetch_data
        # alone could keep working while the lookup around it did not.
        client = jwt.PyJWKClient(
            GITHUB_JWKS, cache_jwk_set=True, lifespan=300, timeout=5)
        token = jwt.encode(
            {'iss': GITHUB}, self.key, algorithm='RS256',
            headers={'kid': 'key-1'})

        signing_key = client.get_signing_key_from_jwt(token)

        self.assertEqual([GITHUB_JWKS], self.fetches)
        self.assertEqual(
            self.key.public_key().public_numbers(),
            signing_key.key.public_numbers())
