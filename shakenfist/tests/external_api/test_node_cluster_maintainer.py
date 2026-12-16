# Copyright 2026 Michael Still and contributors
"""`is_cluster_maintainer` is published by every node endpoint, or none.

Issue 5304: the field is not a node attribute -- it is derived from who
holds the `cluster/` lock -- so `Node.external_view()` cannot produce it
and each handler has to add it. `GET /nodes` did, in its own loop, and
`GET /nodes/<node>` did not, although both swagger examples in the same
file advertise it. Every client which read the documented shape raised a
KeyError against the single-node endpoint, which is to say `sf-client
node show` had no working code path at all.

The two endpoints agreeing is the thing under test here, not the one
missing key: the key-set assertion fails for the next field added to one
handler and not the other, whichever way around the omission is.
"""

import ast
import json
import os
from unittest import mock

from shakenfist.external_api import app as external_api
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class NodeClusterMaintainerTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        external_api.TESTING = True
        external_api.app.testing = True
        external_api.app.debug = False

        self.mock_mariadb = MockMariaDB(self, node_count=3)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('system', 'key1', 'bar')

        # The client must be created after all the mocks, or the mocks are
        # not correctly applied.
        self.client = external_api.app.test_client()

        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'system', 'key': 'bar'}))
        self.assertEqual(200, resp.status_code)
        self.auth = {
            'Authorization': 'Bearer %s' % resp.get_json()['access_token']}

    def _hold_cluster_lock(self, node_name):
        """Make node_name the holder of the cluster maintenance lock."""
        patcher = mock.patch(
            'shakenfist.locks.get_existing_locks',
            return_value={'cluster/': {'node': node_name, 'pid': 42}})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_get_node_includes_is_cluster_maintainer(self):
        self._hold_cluster_lock('node2')

        resp = self.client.get('/nodes/node2', headers=self.auth)
        self.assertEqual(200, resp.status_code)
        self.assertTrue(resp.get_json()['is_cluster_maintainer'])

        resp = self.client.get('/nodes/node3', headers=self.auth)
        self.assertEqual(200, resp.status_code)
        self.assertFalse(resp.get_json()['is_cluster_maintainer'])

    def test_get_node_with_no_maintainer(self):
        # The default mock returns no locks at all, which must read as a
        # node which is not the maintainer rather than as a missing key.
        resp = self.client.get('/nodes/node2', headers=self.auth)
        self.assertEqual(200, resp.status_code)
        self.assertIn('is_cluster_maintainer', resp.get_json())
        self.assertFalse(resp.get_json()['is_cluster_maintainer'])

    def test_get_node_and_list_agree_on_keys(self):
        self._hold_cluster_lock('node2')

        listed = self.client.get('/nodes', headers=self.auth)
        self.assertEqual(200, listed.status_code)
        by_name = {n['name']: n for n in listed.get_json()}
        self.assertIn('node2', by_name)

        single = self.client.get('/nodes/node2', headers=self.auth)
        self.assertEqual(200, single.status_code)

        self.assertEqual(
            sorted(by_name['node2'].keys()),
            sorted(single.get_json().keys()))
        self.assertTrue(by_name['node2']['is_cluster_maintainer'])

    def test_list_marks_exactly_one_maintainer(self):
        self._hold_cluster_lock('node2')

        resp = self.client.get('/nodes', headers=self.auth)
        self.assertEqual(200, resp.status_code)
        maintainers = [n['name'] for n in resp.get_json()
                       if n['is_cluster_maintainer']]
        self.assertEqual(['node2'], maintainers)

    def test_delete_node_includes_is_cluster_maintainer(self):
        # DELETE returns the node's external view too, and
        # node_delete_example advertises the field as well.
        self._hold_cluster_lock('node2')

        with mock.patch('shakenfist.node.Node.delete'):
            resp = self.client.delete('/nodes/node2', headers=self.auth)
        self.assertEqual(200, resp.status_code)
        self.assertTrue(resp.get_json()['is_cluster_maintainer'])


class NodeExternalViewCallSiteTestCase(base.ShakenFistTestCase):
    """No node handler calls Node.external_view() directly.

    This is the structural half of issue 5304, in the shape the
    "never restate a visibility predicate" rule uses: the drift was
    possible because one handler derived the field and the others each
    had their own copy of the response-building code. A handler added
    later which reaches for external_view() again publishes a node
    without `is_cluster_maintainer`, which is the same defect, so the
    only permitted caller is the helper which adds it.
    """

    def test_only_the_helper_calls_external_view(self):
        source_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))),
            'external_api', 'node.py')
        with open(source_path) as f:
            tree = ast.parse(f.read(), filename=source_path)

        callers = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for child in ast.walk(node):
                if (isinstance(child, ast.Call)
                        and isinstance(child.func, ast.Attribute)
                        and child.func.attr == 'external_view'):
                    callers.append(node.name)

        self.assertEqual(['node_external_view'], sorted(set(callers)))
