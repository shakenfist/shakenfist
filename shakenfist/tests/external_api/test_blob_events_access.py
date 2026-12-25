# Copyright 2026 Michael Still and contributors

"""GET /blobs/<uuid>/events is administrators only.

The endpoint shipped with @log_token_use and nothing else, so any
authenticated namespace could read any blob's events (#5417). That
channel carries the "created transfer request" events, which name the
source and destination node fqdns, the requesting node's mesh IP and
the transfer port, so the disclosure was the cluster's private network
rather than one tenant's data.

A blob has no owning namespace to test a caller against -- and because
blobs are deduplicated, one event trail describes every namespace whose
artifacts share the blob -- so the guard is caller_is_admin, as it is on
the node events endpoint. These tests pin both arms of that decorator
and that the refusal happens before the events read, so a refused
caller cannot use the endpoint as an existence oracle either.
"""

import json
import logging
from unittest import mock
from uuid import uuid4

from shakenfist import mariadb
from shakenfist.external_api import app as external_api
from shakenfist.external_api import base as api_base
from shakenfist.namespace import Namespace
from shakenfist.namespace_key import NamespaceKey
from shakenfist.schema.namespace_key_attributes import (
    NamespaceKeyAttributesData)
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class BlobEventsAccessTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        external_api.TESTING = True
        external_api.app.testing = True
        external_api.app.debug = False

        external_api.app.logger.setLevel(logging.DEBUG)
        logging.root.setLevel(logging.DEBUG)

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('system', 'key1', 'bar')
        self.mock_mariadb.create_namespace('banana', 'key1', 'bacon')

        # MockMariaDB has no blob storage, so the lookup the endpoint now
        # does is stubbed the way test_required_sweep.py stubs it: keyed on
        # the uuid, because a stub which resolves anything also resolves the
        # missing-blob case this file asserts.
        self.blob_uuid = str(uuid4())
        blob = mock.MagicMock()
        blob.uuid = self.blob_uuid
        blob_patch = mock.patch(
            'shakenfist.blob.Blob.from_db',
            side_effect=lambda u, *a, **kw: (
                blob if u and str(u) == self.blob_uuid else None))
        blob_patch.start()
        self.addCleanup(blob_patch.stop)

        # The client must be created after all the mocks, or the mocks are
        # not correctly applied.
        self.client = external_api.app.test_client()

    def _token(self, namespace, secret):
        resp = self.client.post(
            '/auth',
            data=json.dumps({'namespace': namespace, 'key': secret}))
        self.assertEqual(200, resp.status_code)
        return 'Bearer %s' % resp.get_json()['access_token']

    def _scoped_token(self, namespace, name, secret, scopes_granted):
        """A token from a key carrying scopes, as test_scopes.py mints one."""
        ns = Namespace.from_db(namespace)
        ns.add_key(name, secret)
        key = ns.lookup_key(name)
        obj = NamespaceKey.from_db_by_name(namespace, name)
        mariadb.update_namespace_key_attributes(
            NamespaceKeyAttributesData(
                uuid=obj.uuid, key=key.key, nonce=key.nonce,
                expiry=key.expiry, scopes=scopes_granted, provenance=None))
        return self._token(namespace, secret)

    def _get_events(self, token, blob_uuid=None):
        """Request a blob's events, returning (status, the read's calls)."""
        with mock.patch.object(api_base.mariadb, 'get_object_events',
                               return_value=[]) as read:
            resp = self.client.get(
                '/blobs/%s/events' % (blob_uuid or self.blob_uuid),
                headers={'Authorization': token})
        return resp, read

    def test_an_ordinary_namespace_is_refused(self):
        resp, read = self._get_events(self._token('banana', 'bacon'))

        self.assertEqual(401, resp.status_code, resp.get_data(as_text=True))
        self.assertEqual('unauthorized', resp.get_json()['error'])

        # Refused before the read, so the endpoint is not an oracle for
        # which blob uuids exist either.
        read.assert_not_called()

    def test_a_system_token_without_the_admin_scope_is_refused(self):
        token = self._scoped_token(
            'system', 'readonly', 'sekrit', ['blob.read'])
        resp, read = self._get_events(token)

        self.assertEqual(403, resp.status_code, resp.get_data(as_text=True))
        self.assertEqual('token is not scoped for administrative operations',
                         resp.get_json()['error'])
        read.assert_not_called()

    def test_an_administrator_reads_the_events(self):
        resp, read = self._get_events(self._token('system', 'bar'))

        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))
        self.assertEqual([], resp.get_json())
        read.assert_called_once()
        self.assertEqual(('blob', self.blob_uuid), read.call_args.args)

    def test_a_blob_which_does_not_exist_is_a_404(self):
        # The endpoint has always declared a 404 and never answered one:
        # without a lookup, a typo returned an empty event list, which
        # reads as "this blob has no events".
        resp, read = self._get_events(
            self._token('system', 'bar'), blob_uuid=str(uuid4()))

        self.assertEqual(404, resp.status_code, resp.get_data(as_text=True))
        self.assertEqual('blob not found', resp.get_json()['error'])
        read.assert_not_called()
