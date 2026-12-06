# Copyright 2026 Michael Still and contributors
"""The scoped Kerbside scrape credential, used for real.

shakenfist/tests/test_kerbside_scopes.py pins the scopes the deploy mints
the "kerbside" system key with against the scopes the endpoints Kerbside
scrapes derive. That is a model of the request path: it asks
scopes.satisfies() the question the API asks, with the inputs the API
would have, and believes the answer. No request was ever made.

This makes them. It mints a key in the system namespace with exactly the
scopes the deploy's own ansible task passes -- read out of that task
rather than copied from it -- and then makes the four requests a Kerbside
scrape makes: the cluster CA, the public half of the console token
signing key, the node list, and the cluster-wide instance list. Each must
answer 200. A 403 there is the production failure this closes (#4818): a
Kerbside release which reads a fifth endpoint, or a rename which moves a
derived scope, would otherwise ship and the first sign of it would be a
customer's console proxy going quiet.

Two things keep a pass from being vacuous, which matters more here than
usual because the vacuous state is also the insecure one. The scopes
recorded on the minted key are read back, and must be exactly the ones
the deploy passes: a key minted with no --scope options records no scopes
at all, which is a wildcard cluster-administrator credential and
satisfies every request below. And a read outside those scopes must still
be refused with a 403, which no wildcard key would be.

Like the other VDI tests this skips on a cluster which does not advertise
the vdi-console-proxy capability, and fails instead when the deploy
profile says Kerbside was expected
(SF_CI_EXPECT_VDI_CONSOLE_PROXY=1, see base.kerbside_expected()).
"""

import json

import requests
from testtools import content

from shakenfist_ci import base
from shakenfist_ci import process
from shakenfist_ci import vdi
from shakenfist_client import apiclient


# sf-ctl is a venv entry point, on neither PATH nor sudo's secure_path, so
# it has to be named by its absolute path -- the same way
# cluster_ci_tests/test_nodes.py names it.
SF_CTL = '/srv/shakenfist/venv/bin/sf-ctl'

# Each request here is one round trip to the cluster's own API.
REQUEST_TIMEOUT = 30

# A read the scrape credential must not be able to make. GET /artifacts
# derives artifact.read, which none of the four scrape scopes satisfies, so
# a 200 here means the key carries no scopes at all. Deliberately a read:
# a write probe which was wrongly allowed would change the cluster the rest
# of the suite is sharing, and the vacuity this guards against is equally
# visible on a read.
OUT_OF_SCOPE_PATH = '/artifacts'


class TestVDIKerbsideScrapeCredential(vdi.BaseVDIConsoleTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'vdiscrape'
        super().__init__(*args, **kwargs)

    def _fail_or_skip(self, message):
        """Skip, unless the deploy profile said Kerbside was expected.

        The same rule the other VDI tests follow: on a lane which deployed
        Kerbside there is no legitimate reason this cannot run, so a skip
        would be the assertion quietly going away on the one lane it
        exists for.
        """
        if base.kerbside_expected():
            self.fail(message)
        self.skipTest(message)

    def _mint_host(self):
        """A node which can mint a key in the system namespace.

        bootstrap-system-key writes to the database, so it runs where the
        deploy runs it: a database tier node. Discovered from the API, so
        this carries no knowledge of the CI IP plan or of node names.
        """
        nodes = [n for n in self._get_cluster_nodes()
                 if n.get('is_database_node') and n.get('state') == 'created']
        if not nodes:
            self._fail_or_skip(
                'No created node reports is_database_node, so there is '
                'nowhere to mint a system namespace key.')
        node = nodes[0]
        try:
            self._node_exec(node, ['true'], sudo=True)
        except process.ProcessExecutionError as e:
            self._fail_or_skip(
                'Cannot exec as root on database node %s (%s): %s'
                % (node.get('name'), node.get('ip'), e))
        return node

    def _delete_system_key(self, key_name):
        try:
            self.system_client.delete_namespace_key('system', key_name)
        except apiclient.ResourceNotFoundException:
            # The mint never got far enough to create it, which is the
            # outcome this cleanup wanted.
            pass

    def _mint_scoped_key(self, node, key_name, key, scopes):
        """Mint key_name in the system namespace with exactly scopes.

        The secret is passed as an argument rather than on stdin, which is
        where the deploy puts it: _node_exec() has no stdin, and this is a
        throwaway credential which this test creates, holds for four reads
        and deletes. The process table of a CI node is not somewhere a
        production credential would be put, and nothing here logs it.
        """
        args = [SF_CTL, 'bootstrap-system-key']
        for scope in scopes:
            args += ['--scope', scope]
        args += [key_name, key]

        # Registered before the mint, so a command which created the key
        # and then failed still has it cleaned up.
        self.addCleanup(self._delete_system_key, key_name)
        self._node_exec(node, args, sudo=True)

    def _assert_recorded_scopes(self, key_name, scopes):
        """The minted key carries those scopes, and no others.

        add_key records whatever it is handed and nothing downstream
        validates it, so a --scope option sf-ctl dropped would leave a key
        with no scopes recorded -- the historical wildcard -- and every
        assertion below would pass for the wrong reason.
        """
        recorded = [k for k in self.system_client.get_namespace_keys('system')
                    if k.get('key_name') == key_name]
        self.assertEqual(
            1, len(recorded),
            'sf-ctl bootstrap-system-key reported success but %s is not in '
            'the system namespace\'s key listing' % key_name)
        self.assertEqual(
            sorted(scopes), sorted(recorded[0].get('scopes') or []),
            'the key sf-ctl minted records %s, but the deploy passes %s. A '
            'key with no scopes recorded is a wildcard cluster-administrator '
            'credential, which satisfies every request a scrape makes '
            'whatever the deploy\'s --scope options say.'
            % (recorded[0].get('scopes'), scopes))

    def _bearer(self, namespace, key):
        resp = requests.post(
            self.system_client.base_url + '/auth',
            json={'namespace': namespace, 'key': key},
            timeout=REQUEST_TIMEOUT)
        self.assertEqual(
            200, resp.status_code,
            'the scoped Kerbside scrape credential could not authenticate '
            'into %s: %s' % (namespace, resp.text))
        return resp.json()['access_token']

    def test_the_scoped_scrape_credential_completes_a_scrape(self):
        self._require_vdi_console_proxy()

        scopes = vdi.deploy_kerbside_scopes()
        if scopes is None:
            self._fail_or_skip(
                'The collection role which mints the Kerbside credential is '
                'not beside this suite, so the scopes the deploy passes '
                'cannot be read; this suite is not running from a checkout.')
        self.addDetail(
            'deploy_scopes', content.text_content(json.dumps(scopes)))
        self.assertNotEqual(
            [], scopes,
            'kerbside_credentials.yml passes no --scope options, so the '
            'deploy mints a wildcard cluster-administrator key rather than '
            'the scoped scrape credential this test exists to exercise.')

        node = self._mint_host()
        key_name = 'ci-kerbside-scrape-%s' % self._uniquifier()
        # Longer than the sixteen characters the role asks an operator for,
        # and never logged.
        key = ''.join(self._uniquifier() for _ in range(3))
        self._mint_scoped_key(node, key_name, key, scopes)
        self._assert_recorded_scopes(key_name, scopes)

        token = self._bearer('system', key)
        headers = {'Authorization': 'Bearer %s' % token}
        base_url = self.system_client.base_url

        for method, path, body in vdi.KERBSIDE_SCRAPE_REQUESTS:
            resp = requests.request(
                method, base_url + path, json=body, headers=headers,
                timeout=REQUEST_TIMEOUT)
            self.addDetail(
                'scrape_%s' % path.strip('/').replace('/', '_'),
                content.text_content(str(resp.status_code)))
            self.assertEqual(
                200, resp.status_code,
                'A Kerbside scrape makes %s %s, and the credential the '
                'deploy mints -- scoped %s -- was answered %d: %s. A 403 '
                'means those scopes no longer cover the scrape: either an '
                'endpoint\'s derived scope moved, or Kerbside now reads an '
                'endpoint they were never chosen for. Fix the --scope '
                'options in shakenfist/deploy/collection/roles/node/tasks/'
                'kerbside_credentials.yml, the hand-mint command in '
                'docs/operator_guide/vdi_console_tokens.md, and the scraped '
                'endpoint list in shakenfist/tests/test_kerbside_scopes.py '
                'together.'
                % (method, path, scopes, resp.status_code, resp.text[:512]))

        refused = requests.get(
            base_url + OUT_OF_SCOPE_PATH, headers=headers,
            timeout=REQUEST_TIMEOUT)
        self.assertEqual(
            403, refused.status_code,
            'the scrape credential reached %s, which needs a scope it does '
            'not hold, so it is not scoped at all and the four 200s above '
            'prove nothing about least privilege: %s'
            % (OUT_OF_SCOPE_PATH, refused.text[:512]))
