# Copyright 2026 Michael Still and contributors
#
# A blob container entry names its namespace by name, and a namespace
# name becomes available for reuse once the static row goes, so an entry
# left behind is inherited by whoever creates that name next: they would
# see names in a container which nobody in their namespace extracted.
#
# Namespace.hard_delete() is the only place that removes them, and the
# second test here is why that is enough. The REST delete handler does
# not hard delete anything: it moves the namespace to deleted and the
# deleted object sweep hard deletes the row later, through this same
# method. So the REST path needs no removal of its own, and a second one
# there would be a second thing to keep correct.

import json
import logging
from unittest import mock

from shakenfist import exceptions
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.external_api import app as external_api
from shakenfist.namespace import Namespace
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class NamespaceEntryTeardownTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        for name in ('kept', 'doomed'):
            self.mock_mariadb.create_namespace(name, 'key1', 'secret')

        patcher = mock.patch(
            'shakenfist.mariadb.delete_blob_entries_for_namespace')
        self.delete_entries = patcher.start()
        self.delete_entries.return_value = 0
        self.addCleanup(patcher.stop)

    def test_hard_delete_removes_this_namespaces_entries(self):
        Namespace.from_db('doomed').hard_delete()

        self.delete_entries.assert_called_once_with('doomed')

    def test_another_namespaces_hard_delete_names_only_itself(self):
        # The name is the whole predicate, so a removal which named
        # anything else would take entries belonging to a namespace which
        # is still there.
        Namespace.from_db('kept').hard_delete()

        self.delete_entries.assert_called_once_with('kept')


class NamespaceRestDeleteTestCase(base.ShakenFistTestCase):
    """The REST delete soft deletes, and leaves the entries where they are."""

    def setUp(self):
        super().setUp()

        external_api.TESTING = True
        external_api.app.testing = True
        external_api.app.debug = False
        external_api.app.logger.setLevel(logging.DEBUG)
        logging.root.setLevel(logging.DEBUG)

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('foo', 'key1', 'banana')

        # The client must be created after all the mocks, or the mocks
        # are not correctly applied.
        self.client = external_api.app.test_client()

        self.mock_mariadb.create_namespace('system', 'key1', 'bar')
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'system', 'key': 'bar'}))
        self.assertEqual(200, resp.status_code)
        self.auth_token = 'Bearer %s' % resp.get_json()['access_token']

        patcher = mock.patch(
            'shakenfist.mariadb.delete_blob_entries_for_namespace')
        self.delete_entries = patcher.start()
        self.delete_entries.return_value = 0
        self.addCleanup(patcher.stop)

    def test_the_rest_delete_leaves_the_entries_to_the_hard_delete(self):
        resp = self.client.delete(
            '/auth/namespaces/foo',
            headers={'Authorization': self.auth_token})

        self.assertEqual(200, resp.status_code)
        self.assertEqual(dbo.STATE_DELETED,
                         Namespace.from_db('foo').state.value)
        self.delete_entries.assert_not_called()

        # And the hard delete the sweep performs later does remove them.
        Namespace.from_db('foo').hard_delete()
        self.delete_entries.assert_called_once_with('foo')

    def test_a_failed_entry_delete_does_not_release_the_name(self):
        # The namespace name becomes reusable when its row goes, so
        # releasing it on top of a delete which failed hands the next
        # holder of that name entries nobody in their namespace made.
        # An older gateway answering UNIMPLEMENTED mid-upgrade gets here.
        self.delete_entries.return_value = -1

        with mock.patch('shakenfist.mariadb.delete_namespace') as deleted:
            self.assertRaises(exceptions.DatabaseUnavailable,
                              Namespace.from_db('foo').hard_delete)
            deleted.assert_not_called()
