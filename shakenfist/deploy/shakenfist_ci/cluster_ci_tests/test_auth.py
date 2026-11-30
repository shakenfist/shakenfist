import json
import time

import requests
from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


class TestAuth(base.BaseTestCase):
    def test_namespaces(self):
        name = 'ci-auth-%s' % self._uniquifier()
        key = self._uniquifier()

        namespaces = self.system_client.get_namespaces()
        self.addDetail('namespaces_initial', content.text_content(json.dumps(
            namespaces, indent=4, sort_keys=True)))
        self.assertNotIn(name, base.namespace_names(namespaces))
        self.system_client.create_namespace(name)
        self.system_client.add_namespace_key(name, 'test', key)
        namespaces = self.system_client.get_namespaces()
        self.addDetail('namespaces_after_create', content.text_content(
            json.dumps(namespaces, indent=4, sort_keys=True)))
        self.assertIn(name, base.namespace_names(namespaces))

        self.assertRaises(apiclient.ResourceNotFoundException,
                          self.system_client.delete_namespace_key, name, 'banana')
        namespaces = self.system_client.get_namespaces()
        self.addDetail('namespaces_after_bad_delete', content.text_content(
            json.dumps(namespaces, indent=4, sort_keys=True)))
        self.assertIn(name, base.namespace_names(namespaces))

        self.system_client.delete_namespace_key(name, 'test')
        namespaces = self.system_client.get_namespaces()
        self.addDetail('namespaces_after_key_delete', content.text_content(
            json.dumps(namespaces, indent=4, sort_keys=True)))
        self.assertIn(name, base.namespace_names(namespaces))

        self.system_client.delete_namespace(name)
        namespaces = self.system_client.get_namespaces()
        self.addDetail('namespaces_after_ns_delete', content.text_content(
            json.dumps(namespaces, indent=4, sort_keys=True)))
        self.assertNotIn(name, base.namespace_names(namespaces))


class TestRevokedTokens(base.BaseTestCase):
    """Revoking a key must reject its outstanding tokens with a clean 401.

    Issue 3606: the API logs and audits these rejections now, and doing
    that on the failure path is only safe if it cannot itself fail. A
    500 here would mean the rejection path is broken -- which the unit
    tests cannot show, because they do not talk to a real eventlog. The
    raw token is held rather than an apiclient, because the client
    transparently re-authenticates on a 401 and so can never present a
    stale token twice.
    """

    def setUp(self):
        super().setUp()

        self.base_url = self.system_client.base_url
        self.namespace = 'ci-revoke-%s' % self._uniquifier()
        self.key = self._uniquifier()

        self.system_client.create_namespace(self.namespace)
        self.addCleanup(self.system_client.delete_namespace, self.namespace)
        self.system_client.add_namespace_key(self.namespace, 'test', self.key)

    def _bearer(self, key):
        resp = requests.post(
            self.base_url + '/auth',
            json={'namespace': self.namespace, 'key': key}, timeout=30)
        self.assertEqual(200, resp.status_code, resp.text)
        return resp.json()['access_token']

    def _get_instances(self, token):
        return requests.get(
            self.base_url + '/instances',
            headers={'Authorization': 'Bearer %s' % token}, timeout=30)

    def test_rotated_key_rejects_outstanding_token(self):
        token = self._bearer(self.key)
        resp = self._get_instances(token)
        self.assertEqual(200, resp.status_code, resp.text)

        # Re-adding a key of the same name rotates it, which mints a new
        # nonce and so revokes every token minted from the old one.
        self.system_client.add_namespace_key(
            self.namespace, 'test', self._uniquifier())

        resp = self._get_instances(token)
        self.addDetail('replay_response', content.text_content(resp.text))
        self.assertEqual(401, resp.status_code, resp.text)

    def test_deleted_key_rejects_outstanding_token(self):
        token = self._bearer(self.key)
        self.assertEqual(200, self._get_instances(token).status_code)

        self.system_client.delete_namespace_key(self.namespace, 'test')

        resp = self._get_instances(token)
        self.addDetail('replay_response', content.text_content(resp.text))
        self.assertEqual(401, resp.status_code, resp.text)


class TestKeyComparisonCost(base.BaseTestCase):
    """What one POST /auth costs per live key in the namespace.

    Issue 5146. /auth is public and cannot know which stored key a
    presented secret is meant to match, so it compares against every
    live key in the named namespace. Both minting routes a caller can
    drive -- the federated token exchange and human login -- append a
    cluster minted key per success rather than rotating one, so that
    set grows without a ceiling, and under bcrypt at the library
    default cost each one added about a quarter of a second to every
    anonymous request.

    Cluster minted secrets are now stored under a single fast hash,
    because roughly 190 bits of uniform randomness gains nothing from a
    work factor. Only latency makes that visible from outside, so this
    test calibrates against the deployment's own bcrypt cost rather
    than asserting a wall clock figure: operator chosen keys are
    deliberately still bcrypt, so adding a few of them measures what
    one comparison costs on this hardware, and the whole set of
    cluster minted keys must then cost less than two of those.
    """

    # Large enough that the pre-fix cost would be about ten seconds a
    # request, and small enough to create in a few seconds.
    GENERATED_KEYS = 40

    # Enough operator keys to average out the noise in one request.
    BCRYPT_PROBE_KEYS = 4

    def setUp(self):
        super().setUp()
        self.base_url = self.system_client.base_url

    def _namespace_with_one_key(self, label):
        """A namespace holding exactly one operator chosen key.

        Returns (namespace, bearer token). The token is the namespace's
        own, because a namespace always owns itself and so may create
        its own keys -- no system credential is needed, and nothing
        here can touch another namespace.
        """
        namespace = 'ci-fanout-%s-%s' % (label, self._uniquifier())
        secret = self._uniquifier()

        self.system_client.create_namespace(namespace)
        self.addCleanup(self.system_client.delete_namespace, namespace)
        self.system_client.add_namespace_key(namespace, 'operator', secret)

        resp = requests.post(
            self.base_url + '/auth',
            json={'namespace': namespace, 'key': secret}, timeout=60)
        self.assertEqual(200, resp.status_code, resp.text)
        return namespace, 'Bearer %s' % resp.json()['access_token']

    def _add_minted_key(self, namespace, token, key_name):
        """Create a key with a cluster minted secret.

        Omitting the secret from the body is the only way to get one,
        and the response is the only time it can be read.
        """
        resp = requests.post(
            self.base_url + '/auth/namespaces/%s/keys' % namespace,
            headers={'Authorization': token},
            json={'key_name': key_name}, timeout=60)
        self.assertEqual(200, resp.status_code, resp.text)
        return resp.json()['key']

    def _add_operator_key(self, namespace, token, key_name, secret):
        """Create a key with a secret of our own choosing, so bcrypt."""
        resp = requests.post(
            self.base_url + '/auth/namespaces/%s/keys' % namespace,
            headers={'Authorization': token},
            json={'key_name': key_name, 'key': secret}, timeout=60)
        self.assertEqual(200, resp.status_code, resp.text)

    def _auth_seconds(self, namespace):
        """The median of three failed authentications, in seconds.

        The presented secret carries no sfk_ prefix, so the checksum
        shortcut cannot skip the scan and every stored key is compared
        -- which is both the full cost and the cheapest request an
        anonymous caller can make.
        """
        samples = []
        for _ in range(3):
            started = time.time()
            resp = requests.post(
                self.base_url + '/auth',
                json={'namespace': namespace,
                      'key': 'definitely-not-any-of-these-keys'},
                timeout=300)
            samples.append(time.time() - started)
            self.assertEqual(401, resp.status_code, resp.text)
        return sorted(samples)[1]

    def test_minted_keys_cost_less_than_one_bcrypt_comparison(self):
        probe_namespace, probe_token = self._namespace_with_one_key('probe')
        minted_namespace, minted_token = self._namespace_with_one_key('minted')

        one_key = self._auth_seconds(probe_namespace)

        secrets = [
            self._add_minted_key(
                minted_namespace, minted_token, 'minted-%d' % i)
            for i in range(self.GENERATED_KEYS)]
        for secret in secrets:
            self.assertTrue(secret.startswith('sfk_'), secret)
        many_minted_keys = self._auth_seconds(minted_namespace)

        for i in range(self.BCRYPT_PROBE_KEYS):
            self._add_operator_key(
                probe_namespace, probe_token, 'operator-%d' % i,
                self._uniquifier())
        several_keys = self._auth_seconds(probe_namespace)

        per_bcrypt = (several_keys - one_key) / self.BCRYPT_PROBE_KEYS
        self.addDetail('timings', content.text_content(json.dumps({
            'one_operator_key': one_key,
            'five_operator_keys': several_keys,
            'one_operator_key_plus_%d_minted' % self.GENERATED_KEYS:
                many_minted_keys,
            'derived_seconds_per_bcrypt_comparison': per_bcrypt,
        }, indent=4, sort_keys=True)))

        # If this fails the calibration is noise rather than a
        # measurement, so the assertion below would pass vacuously.
        # bcrypt at the library default cost is tens of milliseconds at
        # the very least on any machine which can run a hypervisor.
        self.assertGreater(
            per_bcrypt, 0.02,
            'could not measure a bcrypt comparison, so this test proves '
            'nothing: %.4fs for one key and %.4fs for %d'
            % (one_key, several_keys, 1 + self.BCRYPT_PROBE_KEYS))

        self.assertLess(
            many_minted_keys - one_key, 2 * per_bcrypt,
            '%d cluster minted keys added %.4fs to a request, which is more '
            'than two bcrypt comparisons at the measured %.4fs each -- they '
            'are not being stored under the fast hash'
            % (self.GENERATED_KEYS, many_minted_keys - one_key, per_bcrypt))

    def test_a_cluster_minted_key_authenticates(self):
        # The correctness floor beside the cost property above: the
        # fast hash is only worth anything if a secret stored under it
        # still mints a token.
        namespace, token = self._namespace_with_one_key('mint-works')
        secret = self._add_minted_key(namespace, token, 'minted')

        resp = requests.post(
            self.base_url + '/auth',
            json={'namespace': namespace, 'key': secret}, timeout=60)
        self.assertEqual(200, resp.status_code, resp.text)
        self.assertIn('access_token', resp.json())
