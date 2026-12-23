# Copyright 2026 Michael Still and contributors
"""The functional suite's Kerbside scrape list is the modelled one.

``cluster_ci_tests/test_vdi_kerbside_scrape.py`` mints a key with the
deploy's four scopes and makes a real scrape with it. That assertion is
only worth what its request list is worth: a scrape which asked for three
of the four endpoints, or for an endpoint nobody derived a scope for,
would pass while proving less than it claims.

So the two halves are held together here. ``test_kerbside_scopes.py``
names the endpoint *classes* Kerbside reads, and derives the scope
requirement from them; the suite names the *paths* it will request.
``app.py``'s mounts turn one into the other, so the comparison is
derivable rather than a third copy of the list, and adding an endpoint to
either side without the other fails this.

The suite's reader for the deploy's scopes is covered here too. It and
``test_kerbside_scopes.py`` read the same ansible task, so they cannot
disagree about its contents -- but they are two parsers of it, and a
parser which silently found nothing would leave the functional test
minting a key with no scopes, which is a wildcard cluster administrator
and passes everything.

``vdi.py`` imports ``shakenfist_ci.base``, which imports
``shakenfist_client`` and ``prettytable``, neither of which is installed
in the unit test environment. ``test_ci_vdi_redact.py`` already loads it
behind stubs for exactly that reason and leaves the module object behind,
so it is borrowed from there rather than stubbed a second time.
"""

import os
import tempfile

from shakenfist.external_api import scopes as api_scopes
from shakenfist.tests import base
from shakenfist.tests import test_kerbside_scopes
from shakenfist.tests.tools.test_ci_request_bodies import mounted_routes
from shakenfist.tests.tools.test_ci_vdi_redact import vdi


class KerbsideScrapeRequestsTestCase(base.ShakenFistTestCase):
    def test_the_scrape_requests_are_the_scraped_endpoints(self):
        routes = mounted_routes()
        requested = {}
        for method, path, _ in vdi.KERBSIDE_SCRAPE_REQUESTS:
            self.assertIn(
                path, routes,
                'The functional suite scrapes %s %s, which app.py mounts no '
                'endpoint on. shakenfist_ci/vdi.py names a path which does '
                'not exist, so that request can only ever be a 404.'
                % (method, path))
            requested[routes[path]] = path

        modelled = {cls.__name__ for cls in test_kerbside_scopes.SCRAPED}
        self.assertEqual(
            modelled, set(requested),
            'test_kerbside_scopes.py derives the Kerbside scrape credential\'s '
            'scopes from %s, but shakenfist_ci/vdi.py scrapes %s. One of them '
            'has gained or lost an endpoint: the scopes are derived from the '
            'first list and proved against the second, so they have to name '
            'the same endpoints.'
            % (sorted(modelled), sorted(requested)))

    def test_every_scrape_request_only_reads(self):
        # The credential holds three read scopes and the administrative
        # axis, so a write in this list could not be satisfied by it -- and
        # a suite which sent one would be changing the cluster it shares
        # with every other test.
        for method, path, _ in vdi.KERBSIDE_SCRAPE_REQUESTS:
            self.assertEqual(
                'read', api_scopes.verb_for_method(method),
                '%s %s is not a read, and a Kerbside scrape only ever reads.'
                % (method, path))


class DeployKerbsideScopesTestCase(base.ShakenFistTestCase):
    def test_the_deploy_scopes_satisfy_the_scrape(self):
        """The suite's reader finds scopes the real scrape is allowed by.

        Deliberately asserted against what the endpoints require rather
        than against a written-down list: that comparison is
        test_kerbside_scopes.py's job, and repeating its expected value
        here would be the copy both files exist to avoid.
        """
        found = vdi.deploy_kerbside_scopes()
        self.assertIsNotNone(
            found,
            'deploy_kerbside_scopes() cannot find '
            '%s, so the functional test would skip on every lane.'
            % vdi.KERBSIDE_CREDENTIALS_TASKS)
        self.assertNotEqual(
            [], found,
            'deploy_kerbside_scopes() read no --scope options out of the '
            'ansible task which mints the Kerbside credential. The '
            'functional test would then mint a key with no scopes -- a '
            'wildcard cluster administrator -- and its scrape would pass '
            'without testing anything.')

        self.assertTrue(
            api_scopes.satisfies(found, api_scopes.ADMIN),
            '%s does not satisfy %s' % (found, api_scopes.ADMIN))
        for resource_class in test_kerbside_scopes.SCRAPED:
            required = test_kerbside_scopes.required_for(resource_class, 'get')
            self.assertTrue(
                api_scopes.satisfies(found, required),
                'the scopes deploy_kerbside_scopes() read (%s) do not '
                'satisfy %s, which GET %s requires'
                % (found, required, resource_class.__name__))

    def test_an_absent_role_reads_as_none(self):
        # Which is the signal the functional test skips on, as opposed to
        # an empty list, which it fails on.
        self.assertIsNone(
            vdi.deploy_kerbside_scopes(
                tasks_path=os.path.join(
                    tempfile.gettempdir(), 'sf-no-such-kerbside-tasks.yml')))

    def test_a_task_without_scopes_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'tasks.yml')
            with open(path, 'w') as f:
                f.write(
                    '---\n'
                    '- name: Mint the Kerbside key in the system namespace\n'
                    '  ansible.builtin.command: >-\n'
                    '    sf-ctl bootstrap-system-key --key-from-stdin '
                    'kerbside\n')
            self.assertEqual([], vdi.deploy_kerbside_scopes(tasks_path=path))

    def test_a_task_which_is_not_the_mint_is_not_read(self):
        # The role mints the signing key in the same file, and an operator
        # may well add tasks of their own. Only the bootstrap-system-key
        # task for the "kerbside" key is the scope list.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'tasks.yml')
            with open(path, 'w') as f:
                f.write(
                    '---\n'
                    '- name: Ensure the signing key\n'
                    '  ansible.builtin.command: sf-ctl '
                    'ensure-kerbside-signing-key\n'
                    '- name: Something with scopes which is not the mint\n'
                    '  ansible.builtin.command: sf-ctl other --scope wrong\n'
                    '- name: Mint the Kerbside key\n'
                    '  ansible.builtin.command: >-\n'
                    '    sf-ctl bootstrap-system-key --key-from-stdin\n'
                    '    --scope cluster-admin --scope node.read kerbside\n')
            self.assertEqual(
                ['cluster-admin', 'node.read'],
                vdi.deploy_kerbside_scopes(tasks_path=path))
