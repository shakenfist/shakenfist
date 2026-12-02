"""The namespace capacity claim CRUD API.

A claim is a promise of cluster capacity, so these tests care about
three things beyond "does the verb work": that only a cluster
administrator can make the promise, that a refusal reaches the caller as
a status code they can act on rather than a generic failure, and that
the namespace in the URL is load bearing rather than decorative.

The response shape gets its own attention because a claim publishes two
states which are two different facts (D2): ``state`` is the object's
existence and ``coverage_state`` is whether the claim still covers
placements. A view which collapsed them would be the first step towards
the code doing the same.
"""

import json
import logging
from unittest import mock

from shakenfist import constants
from shakenfist import mariadb
from shakenfist.config import SFConfig
from shakenfist.constants import GiB
from shakenfist.external_api import admin as api_admin
from shakenfist.external_api import app as external_api
from shakenfist.external_api import auth as api_auth
from shakenfist.external_api import base as api_base
from shakenfist.namespace import Namespace
from shakenfist.namespace_claim import NamespaceClaim
from shakenfist.schema.event import EventReadRow
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class ClaimEndpointTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        external_api.TESTING = True
        external_api.app.testing = True
        external_api.app.debug = False
        external_api.app.logger.setLevel(logging.DEBUG)
        logging.root.setLevel(logging.DEBUG)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('system', 'key1', 'bar')
        self.mock_mariadb.create_namespace('ci', 'key1', 'bacon')
        self.mock_mariadb.create_namespace('other', 'key1', 'sausage')

        self.client = external_api.app.test_client()
        self.admin = self._token('system', 'bar')
        self.owner = self._token('ci', 'bacon')
        self.stranger = self._token('other', 'sausage')

    def _token(self, namespace, key):
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': namespace, 'key': key}))
        self.assertEqual(200, resp.status_code)
        return 'Bearer %s' % resp.get_json()['access_token']

    def _create(self, token=None, namespace='ci', **overrides):
        body = {
            'limit_cpus': 40,
            'limit_memory_mb': 81920,
            'limit_disk_gb': 2000,
            'expires_in_seconds': 86400
        }
        body.update(overrides)
        return self.client.post(
            '/auth/namespaces/%s/claims' % namespace,
            headers={'Authorization': token or self.admin},
            data=json.dumps(body))

    def _created(self, **kwargs):
        """Create a claim and return its uuid, asserting it worked."""
        resp = self._create(**kwargs)
        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))
        return resp.get_json()['uuid']

    def _row(self, claim_uuid):
        """The stored claim row, reached around the object deliberately.

        A test which moves a used_* counter is standing in for the
        admission path, which does not go through the object either.
        """
        return self.mock_mariadb.namespace_claims[str(claim_uuid)]

    def _detail(self, dimension, limit, used, requested):
        """One denial-detail entry, built the way the guard builds it.

        Through the database tier's own helper rather than by hand: it
        is what decides ``exceeded`` and ``shortfall``, and a fixture
        which computed either itself would be a second implementation
        of the thing the response contract is derived from.
        """
        return mariadb._capacity_dimension(dimension, limit, used, requested)

    def _refused_create(self, reason, dimensions):
        """A create refusal with per-dimension figures of our choosing.

        The mock deliberately does not model the cluster capacity
        singleton's arithmetic, so the reply is forced -- which is also
        the only way to seed a dimension set with nothing exceeded, the
        case where the read-back after the rollback could not say which
        dimension it was.
        """
        with mock.patch('shakenfist.mariadb.create_namespace_claim',
                        return_value={
                            'success': True, 'error': '', 'created': False,
                            'refused_reason': reason,
                            'dimensions': dimensions,
                            'claim': None}):
            return self._create()


class ClaimCreateTestCase(ClaimEndpointTestCase):
    def test_an_admin_can_claim_capacity(self):
        resp = self._create()
        self.assertEqual(200, resp.status_code)

        body = resp.get_json()
        self.assertEqual('ci', body['namespace'])
        self.assertEqual(40, body['limit_cpus'])
        self.assertEqual(81920, body['limit_memory_mb'])
        self.assertEqual(2000, body['limit_disk_gb'])

        # Two states, two facts. The object exists, and the claim is
        # covering placements; neither field says the other's business.
        self.assertEqual('created', body['state'])
        self.assertEqual('active', body['coverage_state'])

        # A fresh claim reports its drawdown, which the mock seeds at
        # zero because it has no cluster singleton to migrate from.
        self.assertEqual(0, body['used_cpus'])
        self.assertEqual(0, body['used_memory_mb'])
        self.assertEqual(0, body['used_disk_gb'])

        self.assertIsNotNone(body['expires_at'])

    def test_expiry_is_a_duration_measured_from_the_server(self):
        # The body carries seconds from now, not an absolute time, and
        # the expiry that lands is computed from the cluster's clock.
        # Asserted through the stored row rather than the response so a
        # rendering change cannot hide it.
        claim_uuid = self._created(expires_in_seconds=3600)
        row = self._row(claim_uuid)
        self.assertAlmostEqual(3600, row['expires_at'] - row['updated_at'],
                               delta=5)

    def test_a_missing_field_is_refused(self):
        for field in ['limit_cpus', 'limit_memory_mb', 'limit_disk_gb',
                      'expires_in_seconds']:
            body = {
                'limit_cpus': 4, 'limit_memory_mb': 1024,
                'limit_disk_gb': 20, 'expires_in_seconds': 60
            }
            del body[field]
            resp = self.client.post(
                '/auth/namespaces/ci/claims',
                headers={'Authorization': self.admin},
                data=json.dumps(body))
            self.assertEqual(400, resp.status_code, field)
            self.assertIn(field, resp.get_json()['error'])

    # The three refusals below are now made by the published parameter
    # declarations rather than by the handler's own guards, because
    # enforced request validation runs ahead of every per-method
    # decorator. The guards remain and still answer
    # when API_VALIDATION_MODE is not 'enforce', so what is asserted
    # here is the bound rather than either wording.

    def test_a_negative_limit_is_refused(self):
        resp = self._create(limit_cpus=-1)
        self.assertEqual(400, resp.status_code)
        self.assertIn('limit_cpus: Must be greater than or equal to 0',
                      resp.get_json()['error'])

    def test_a_boolean_limit_is_refused(self):
        # bool is an int in Python, so "limit_cpus": true would
        # otherwise quietly claim one cpu.
        resp = self._create(limit_cpus=True)
        self.assertEqual(400, resp.status_code)
        self.assertIn('limit_cpus: Not a valid integer',
                      resp.get_json()['error'])

    def test_a_non_positive_expiry_is_refused(self):
        # A claim that is expired the moment it exists holds capacity
        # for nobody and cannot be grown, so it is a trap rather than a
        # shorthand.
        for value in [0, -60]:
            resp = self._create(expires_in_seconds=value)
            self.assertEqual(400, resp.status_code, value)
            self.assertIn(
                'expires_in_seconds: Must be greater than or equal to 1',
                resp.get_json()['error'])

    def test_the_handlers_own_guards_answer_in_warn_mode(self):
        """The rollback path for the three refusals above.

        Enforcement answers ahead of these guards, so in the default
        configuration their messages are unreachable and nothing else
        in the tree asserts them (the 'cannot be negative' hits in
        test_mariadb_capacity_claims.py are the database layer's own
        guard, not this one). An operator who sets 'warn' gets these
        answers back, so they are pinned at that mode.
        """
        self.set_validation_mode('warn')

        resp = self._create(limit_cpus=-1)
        self.assertEqual(400, resp.status_code)
        self.assertIn('cannot be negative', resp.get_json()['error'])

        resp = self._create(limit_cpus=True)
        self.assertEqual(400, resp.status_code)
        self.assertIn('not an integer', resp.get_json()['error'])

        resp = self._create(expires_in_seconds=0)
        self.assertEqual(400, resp.status_code)
        self.assertIn('must be positive', resp.get_json()['error'])

    def test_an_unknown_namespace_is_not_found(self):
        resp = self._create(namespace='nosuchnamespace')
        self.assertEqual(404, resp.status_code)


class ClaimReadTestCase(ClaimEndpointTestCase):
    def test_claims_are_listed_and_fetched(self):
        claim_uuid = self._created()

        listed = self.client.get(
            '/auth/namespaces/ci/claims',
            headers={'Authorization': self.admin})
        self.assertEqual(200, listed.status_code)
        self.assertEqual([claim_uuid], [c['uuid'] for c in listed.get_json()])
        self.assertEqual(['active'],
                         [c['coverage_state'] for c in listed.get_json()])
        self.assertEqual(['created'], [c['state'] for c in listed.get_json()])

        fetched = self.client.get(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(200, fetched.status_code)
        self.assertEqual(claim_uuid, fetched.get_json()['uuid'])
        self.assertEqual('created', fetched.get_json()['state'])
        self.assertEqual('active', fetched.get_json()['coverage_state'])

    def test_the_high_water_mark_is_published(self):
        # The mark is what a caller sizing the next claim reads, and it
        # is the one field used_* cannot stand in for: it stays where
        # the namespace's busiest moment put it after the instances
        # that got it there are gone.
        claim_uuid = self._created()
        row = self._row(claim_uuid)
        row['used_cpus'] = 0
        row['used_memory_mb'] = 0
        row['used_disk_gb'] = 0
        row['peak_used_cpus'] = 10
        row['peak_used_memory_mb'] = 12288
        row['peak_used_disk_gb'] = 360

        fetched = self.client.get(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin}).get_json()

        self.assertEqual(0, fetched['used_cpus'])
        self.assertEqual(10, fetched['peak_used_cpus'])
        self.assertEqual(12288, fetched['peak_used_memory_mb'])
        self.assertEqual(360, fetched['peak_used_disk_gb'])

        listed = self.client.get(
            '/auth/namespaces/ci/claims',
            headers={'Authorization': self.admin}).get_json()
        self.assertEqual([10], [c['peak_used_cpus'] for c in listed])

    def test_an_expired_claim_is_still_listed_and_still_created(self):
        # The two states pulling apart is the case the API exists to
        # describe: an expired claim is still a created object, still
        # has a row, and is the only thing that explains why a
        # namespace's placements stopped being charged to it.
        claim_uuid = self._created()
        self._row(claim_uuid)['state'] = 'expired'

        fetched = self.client.get(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(200, fetched.status_code)
        self.assertEqual('created', fetched.get_json()['state'])
        self.assertEqual('expired', fetched.get_json()['coverage_state'])

        listed = self.client.get(
            '/auth/namespaces/ci/claims',
            headers={'Authorization': self.admin})
        self.assertEqual([claim_uuid], [c['uuid'] for c in listed.get_json()])

    def test_an_empty_namespace_lists_nothing(self):
        self._created()
        listed = self.client.get(
            '/auth/namespaces/other/claims',
            headers={'Authorization': self.admin})
        self.assertEqual(200, listed.status_code)
        self.assertEqual([], listed.get_json())

    def test_a_claim_reference_which_is_not_a_uuid_is_not_found(self):
        # A claim has no name, so there is nothing to fall back to.
        resp = self.client.get(
            '/auth/namespaces/ci/claims/not-a-uuid',
            headers={'Authorization': self.admin})
        self.assertEqual(404, resp.status_code)


class ClaimNamespaceScopingTestCase(ClaimEndpointTestCase):
    """The namespace segment of the URL has to mean something.

    A claim is addressed by uuid, and a uuid is enough to find the row
    on its own. If the namespace in the path were not checked against
    the claim's own then any namespace's URL would reach any claim,
    which would make the segment decorative -- and decorative is a
    cross-tenant read the day D15's delegated claim creation lands.
    """

    def test_a_claim_cannot_be_read_through_another_namespace(self):
        claim_uuid = self._created(namespace='ci')

        resp = self.client.get(
            '/auth/namespaces/other/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(404, resp.status_code)

    def test_a_claim_cannot_be_updated_through_another_namespace(self):
        claim_uuid = self._created(namespace='ci')

        resp = self.client.put(
            '/auth/namespaces/other/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin},
            data=json.dumps({'limit_cpus': 8}))
        self.assertEqual(404, resp.status_code)
        # And the claim was not touched.
        self.assertEqual(40, self._row(claim_uuid)['limit_cpus'])

    def test_a_claim_cannot_be_deleted_through_another_namespace(self):
        claim_uuid = self._created(namespace='ci')

        resp = self.client.delete(
            '/auth/namespaces/other/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(404, resp.status_code)
        self.assertIn(claim_uuid, self.mock_mariadb.namespace_claims)


class ClaimUpdateTestCase(ClaimEndpointTestCase):
    def _put(self, claim_uuid, token=None, **body):
        return self.client.put(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': token or self.admin},
            data=json.dumps(body))

    def test_a_claim_can_be_grown(self):
        claim_uuid = self._created()
        resp = self._put(claim_uuid, limit_cpus=80)

        self.assertEqual(200, resp.status_code)
        body = resp.get_json()
        self.assertEqual(80, body['limit_cpus'])
        # Unmentioned dimensions are untouched: the field mask is what
        # stops an update shrinking everything the caller did not name.
        self.assertEqual(81920, body['limit_memory_mb'])
        self.assertEqual(2000, body['limit_disk_gb'])
        self.assertEqual('created', body['state'])
        self.assertEqual('active', body['coverage_state'])

    def test_a_claim_can_be_shrunk_to_its_usage(self):
        claim_uuid = self._created()
        self._row(claim_uuid)['used_cpus'] = 12

        resp = self._put(claim_uuid, limit_cpus=12)
        self.assertEqual(200, resp.status_code)
        self.assertEqual(12, resp.get_json()['limit_cpus'])

    def test_a_claim_can_be_re_dated(self):
        claim_uuid = self._created(expires_in_seconds=60)
        resp = self._put(claim_uuid, expires_in_seconds=7200)

        self.assertEqual(200, resp.status_code)
        row = self._row(claim_uuid)
        self.assertAlmostEqual(7200, row['expires_at'] - row['updated_at'],
                               delta=5)

    def test_an_update_which_asks_for_nothing_is_refused(self):
        claim_uuid = self._created()
        resp = self._put(claim_uuid)
        self.assertEqual(400, resp.status_code)
        self.assertIn('no claim fields to update', resp.get_json()['error'])

    def test_a_malformed_update_is_refused(self):
        claim_uuid = self._created()
        self.assertEqual(400, self._put(claim_uuid, limit_cpus=-1).status_code)
        self.assertEqual(
            400, self._put(claim_uuid, expires_in_seconds=0).status_code)

    def test_a_refused_grow_carries_the_whole_contract(self):
        """The third call site of the refusal helper, driven end to end.

        Growing a claim shares the cluster guard's reason with creating
        one, so the classification is the same code answering the same
        question and is tested where it lives. What this adds is the
        wiring at this handler: that a refusal here reaches the helper
        at all rather than being answered with a bare status, and that
        the endpoint declaring a Retry-After really sends one.
        """
        claim_uuid = self._created()

        with mock.patch('shakenfist.mariadb.update_namespace_claim',
                        return_value={
                            'success': True, 'error': '', 'updated': False,
                            'refused_reason': 'capacity',
                            'dimensions': [
                                self._detail('cpus', 100, 80, 40)],
                            'claim': None, 'released_holds': []}):
            resp = self._put(claim_uuid, limit_cpus=100)

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertIs(True, body['transient'])
        self.assertEqual(
            str(api_base.TRANSIENT_RETRY_AFTER_SECONDS),
            resp.headers.get('Retry-After'))
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 100.0, 'used': 80.0,
              'requested': 40.0, 'shortfall': 20.0}],
            body['dimensions'])
        # Read, not written, here as everywhere else.
        self.assertEqual(
            constants.capacity_refusal_is_transient(body['stage']),
            body['transient'])


class ClaimDeleteTestCase(ClaimEndpointTestCase):
    def test_deleting_a_claim_returns_what_it_was(self):
        claim_uuid = self._created()

        resp = self.client.delete(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code)

        # The view is read before the row goes, because there is no
        # soft delete of a claim and afterwards there is nothing left to
        # describe.
        body = resp.get_json()
        self.assertEqual(claim_uuid, body['uuid'])
        self.assertEqual(40, body['limit_cpus'])
        self.assertEqual('active', body['coverage_state'])

        self.assertNotIn(claim_uuid, self.mock_mariadb.namespace_claims)

    def test_the_delete_request_is_audited_against_the_namespace(self):
        # Not against the claim: hard_delete() removes the claim's own
        # events along with the claim, so an event recorded there would
        # be destroyed by the call it exists to explain.
        claim_uuid = self._created()

        with mock.patch.object(Namespace, 'add_event') as add_event:
            self.assertEqual(200, self.client.delete(
                '/auth/namespaces/ci/claims/%s' % claim_uuid,
                headers={'Authorization': self.admin}).status_code)

        requests = [
            call for call in add_event.call_args_list
            if call.args[1] == 'delete namespace claim request from REST API']
        self.assertEqual(1, len(requests))
        self.assertEqual(claim_uuid, requests[0].kwargs['extra']['claim'])

    def test_deleting_twice_is_a_not_found(self):
        claim_uuid = self._created()
        self.assertEqual(200, self.client.delete(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin}).status_code)
        self.assertEqual(404, self.client.delete(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin}).status_code)


class ClaimAdminGatingTestCase(ClaimEndpointTestCase):
    """Only a cluster administrator may promise cluster capacity.

    Capacity promised to one namespace is capacity refused to every
    other one, so unlike the sibling key and rule endpoints -- which a
    namespace owner may drive for their own namespace -- these are
    admin only on every verb. The caller under test here is the *owner*
    of the namespace in the URL, so nothing but the admin gate can be
    refusing them.
    """

    def setUp(self):
        super().setUp()
        self.claim_uuid = self._created()

    def _assert_refused(self, resp):
        self.assertEqual(401, resp.status_code, resp.get_data(as_text=True))

    def test_the_namespace_owner_cannot_list_claims(self):
        self._assert_refused(self.client.get(
            '/auth/namespaces/ci/claims',
            headers={'Authorization': self.owner}))

    def test_the_namespace_owner_cannot_create_a_claim(self):
        self._assert_refused(self._create(token=self.owner))
        # And nothing was created by the attempt.
        self.assertEqual(1, len(self.mock_mariadb.namespace_claims))

    def test_the_namespace_owner_cannot_fetch_a_claim(self):
        self._assert_refused(self.client.get(
            '/auth/namespaces/ci/claims/%s' % self.claim_uuid,
            headers={'Authorization': self.owner}))

    def test_the_namespace_owner_cannot_update_a_claim(self):
        self._assert_refused(self.client.put(
            '/auth/namespaces/ci/claims/%s' % self.claim_uuid,
            headers={'Authorization': self.owner},
            data=json.dumps({'limit_cpus': 4000})))
        self.assertEqual(40, self._row(self.claim_uuid)['limit_cpus'])

    def test_the_namespace_owner_cannot_delete_a_claim(self):
        self._assert_refused(self.client.delete(
            '/auth/namespaces/ci/claims/%s' % self.claim_uuid,
            headers={'Authorization': self.owner}))
        self.assertIn(self.claim_uuid, self.mock_mariadb.namespace_claims)

    def test_a_stranger_is_refused_on_every_verb(self):
        for resp in [
            self.client.get('/auth/namespaces/ci/claims',
                            headers={'Authorization': self.stranger}),
            self._create(token=self.stranger),
            self.client.get(
                '/auth/namespaces/ci/claims/%s' % self.claim_uuid,
                headers={'Authorization': self.stranger}),
            self.client.put(
                '/auth/namespaces/ci/claims/%s' % self.claim_uuid,
                headers={'Authorization': self.stranger},
                data=json.dumps({'limit_cpus': 4000})),
            self.client.delete(
                '/auth/namespaces/ci/claims/%s' % self.claim_uuid,
                headers={'Authorization': self.stranger})
        ]:
            self._assert_refused(resp)

    def test_an_unauthenticated_caller_is_refused(self):
        self.assertEqual(401, self.client.get(
            '/auth/namespaces/ci/claims').status_code)


class ClaimRefusalStatusTestCase(ClaimEndpointTestCase):
    """Each refusal reason reaches the caller as its own status code.

    A refusal is not a failure -- the guarded transaction ran and
    decided no -- so the response has to say which kind of no it was,
    and in particular has to separate the transient ones a client should
    retry from the durable ones it must resolve first.
    """

    def test_capacity_is_insufficient_storage(self):
        # 507, which is what this API already answers for every other
        # capacity exhaustion.
        self.mock_mariadb.refuse_namespace_claims('capacity')
        resp = self._create()
        self.assertEqual(507, resp.status_code)
        self.assertIn('does not have the capacity', resp.get_json()['error'])

    def test_a_missing_cluster_singleton_is_service_unavailable(self):
        # 503 rather than 507: the cluster is not full, the reconciler
        # simply has not built the capacity singleton yet, and the
        # correct client behaviour is to retry.
        self.mock_mariadb.refuse_namespace_claims('no_cluster_capacity')
        resp = self._create()
        self.assertEqual(503, resp.status_code)
        self.assertIn('please retry', resp.get_json()['error'])

    def test_contention_is_service_unavailable(self):
        # 503 and not 409, which is the distinction that matters most
        # here: 'conflict' means the row kept moving under a concurrent
        # writer until the optimistic retry budget ran out, so a caller
        # which read it as a durable conflict would abandon a claim it
        # could have had a second later.
        self.mock_mariadb.refuse_namespace_claims('conflict')
        resp = self._create()
        self.assertEqual(503, resp.status_code)
        self.assertIn('please retry', resp.get_json()['error'])

    def test_a_second_claim_for_a_namespace_is_a_conflict(self):
        # 409, and deliberately a different code from 'conflict': this
        # is a durable state the caller has to resolve by deleting the
        # claim it already holds.
        self.assertEqual(200, self._create().status_code)
        resp = self._create()
        self.assertEqual(409, resp.status_code)
        self.assertIn('already holds an active claim',
                      resp.get_json()['error'])

    def test_shrinking_below_usage_is_a_conflict(self):
        claim_uuid = self._created()
        self._row(claim_uuid)['used_cpus'] = 12

        resp = self.client.put(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin},
            data=json.dumps({'limit_cpus': 4}))
        self.assertEqual(409, resp.status_code)
        self.assertIn('cannot be shrunk below', resp.get_json()['error'])

    def test_updating_an_inactive_claim_is_a_conflict(self):
        claim_uuid = self._created()
        self._row(claim_uuid)['state'] = 'expired'

        resp = self.client.put(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin},
            data=json.dumps({'limit_cpus': 80}))
        self.assertEqual(409, resp.status_code)
        self.assertIn('no longer active', resp.get_json()['error'])

    def test_a_claim_deleted_mid_request_is_not_found(self):
        # Only reachable as a race: the claim resolved through
        # arg_is_claim_ref and was deleted before the update reached
        # it. Forced here, because a test cannot delete a row between
        # two decorators.
        claim_uuid = self._created()
        with mock.patch('shakenfist.mariadb.update_namespace_claim',
                        return_value={
                            'success': True, 'error': '', 'updated': False,
                            'refused_reason': 'not_found', 'dimensions': [],
                            'claim': None}):
            resp = self.client.put(
                '/auth/namespaces/ci/claims/%s' % claim_uuid,
                headers={'Authorization': self.admin},
                data=json.dumps({'limit_cpus': 80}))
        self.assertEqual(404, resp.status_code)

    def test_an_unrecognised_reason_is_a_server_error(self):
        # A refusal reason the database layer grew and this module has
        # not been taught is a server side gap, and must not be
        # reported as the caller's fault.
        self.mock_mariadb.refuse_namespace_claims('something_new')
        resp = self._create()
        self.assertEqual(500, resp.status_code)
        self.assertIn('unrecognised reason', resp.get_json()['error'])

    def test_a_capacity_refusal_names_the_dimension_that_did_not_fit(self):
        # The whole point of a guard which reports per-dimension detail
        # is that the caller learns which dimension refused it, so the
        # detail has to reach the response body and not only the logs.
        # The mock does not model the cluster singleton's arithmetic,
        # so the reply is forced.
        with mock.patch('shakenfist.mariadb.create_namespace_claim',
                        return_value={
                            'success': True, 'error': '', 'created': False,
                            'refused_reason': 'capacity',
                            'dimensions': [
                                {'dimension': 'cpus', 'limit': 100.0,
                                 'used': 80.0, 'requested': 40.0,
                                 'exceeded': True},
                                {'dimension': 'memory_mb', 'limit': 500000.0,
                                 'used': 1000.0, 'requested': 81920.0,
                                 'exceeded': False}],
                            'claim': None}):
            resp = self._create()

        self.assertEqual(507, resp.status_code)
        error = resp.get_json()['error']
        self.assertIn('cpus (limit 100, used 80, requested 40)', error)
        # Only the dimension which actually failed; naming the ones
        # which fitted would make the message useless.
        self.assertNotIn('memory_mb', error)

    def test_a_cluster_capacity_refusal_is_transient_and_says_so(self):
        # The contract an instance create's 507 has carried since the
        # transient classification arrived, on the claim path too: this
        # is the aggregate cluster guard, the room a sibling namespace
        # releases is the room this claim wanted, so it is the stage
        # that means "ask again" and the body has to say so in a field
        # rather than only in prose a client cannot parse.
        resp = self._refused_create(
            'capacity',
            [self._detail('cpus', 100, 80, 40),
             self._detail('memory_mb', 500000, 1000, 81920)])

        self.assertEqual(507, resp.status_code)
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertTrue(body['transient'])
        self.assertEqual(
            str(api_base.TRANSIENT_RETRY_AFTER_SECONDS),
            resp.headers.get('Retry-After'))

        # The figures reach a client as an array and not only folded
        # into the sentence, which is the whole gap this closes. One
        # entry shape for every capacity refusal in the API.
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 100.0, 'used': 80.0,
              'requested': 40.0, 'shortfall': 20.0}],
            body['dimensions'])

    def test_the_transient_flag_is_never_written_at_this_site(self):
        # The stage is the sole discriminator: the handler publishes
        # where the walk refused and the one classifier decides what
        # that means. Asserted as a property of the published stage
        # rather than as a literal, because a second place deciding
        # transience is the defect, and a hardcoded True here would
        # pass the test above while still being that defect.
        resp = self._refused_create(
            'capacity', [self._detail('cpus', 100, 80, 40)])
        body = resp.get_json()
        self.assertEqual(
            api_auth.CLAIM_REFUSAL_STAGE['capacity'], body['stage'])
        self.assertEqual(
            constants.capacity_refusal_is_transient(body['stage']),
            body['transient'])

    def test_a_capacity_refusal_with_nothing_exceeded_reports_them_all(self):
        # A refusal with no exceeded dimension means the read-back taken
        # after the rollback could not reconstruct which one it was.
        # Reporting nothing would leave an operator with a refusal and
        # no figures, so the whole set is published -- and the sentence
        # is rendered from that set, so it names the same three.
        resp = self._refused_create(
            'capacity',
            [self._detail('cpus', 100, 1, 2),
             self._detail('memory_mb', 500000, 1000, 2048),
             self._detail('disk_gb', 2000, 10, 20)])

        self.assertEqual(507, resp.status_code)
        body = resp.get_json()
        self.assertEqual(
            ['cpus', 'memory_mb', 'disk_gb'],
            [d['dimension'] for d in body['dimensions']])
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(dimension, body['error'])

    def test_the_accounting_not_being_up_yet_carries_no_stage(self):
        # Not a capacity refusal, and so not in the stage vocabulary at
        # all: the cluster is not full, the reconciler simply has not
        # built the capacity singleton yet. A stage would claim a
        # capacity walk refused somewhere, and none did. Publishing
        # transient: false would be worse still -- it would answer a
        # question this refusal was never asked, on a refusal whose own
        # prose tells the caller to come back.
        self.mock_mariadb.refuse_namespace_claims('no_cluster_capacity')
        body = self._create().get_json()
        self.assertNotIn('stage', body)
        self.assertNotIn('transient', body)
        self.assertNotIn('dimensions', body)

    def test_a_concurrent_update_giving_up_carries_no_stage(self):
        # The same reasoning as the refusal above: a row which kept
        # moving under a concurrent writer is not a place a capacity
        # walk refused.
        self.mock_mariadb.refuse_namespace_claims('conflict')
        body = self._create().get_json()
        self.assertNotIn('stage', body)
        self.assertNotIn('transient', body)
        self.assertNotIn('dimensions', body)

    def test_a_durable_conflict_carries_no_stage(self):
        # Nor do the refusals the caller has to resolve before it can
        # succeed. This one is the namespace's existing claim, and the
        # body is left exactly as it was.
        self.assertEqual(200, self._create().status_code)
        body = self._create().get_json()
        self.assertEqual(
            {'error': 'this namespace already holds an active claim',
             'status': 409},
            body)


class AdminClaimsTestCase(ClaimEndpointTestCase):
    """The cluster-wide claims listing at /admin/claims.

    It is the per-namespace listing without the namespace: every claim
    in the cluster, whatever its coverage state unless the caller asks
    for one, filtered by the database rather than here.
    """

    def _list(self, token=None, **body):
        return self.client.get(
            '/admin/claims', headers={'Authorization': token or self.admin},
            data=json.dumps(body) if body else None)

    def test_every_namespaces_claims_are_listed(self):
        ci = self._created(namespace='ci')
        other = self._created(namespace='other')

        resp = self._list()
        self.assertEqual(200, resp.status_code)
        listed = {c['uuid']: c['namespace'] for c in resp.get_json()}
        self.assertEqual({ci: 'ci', other: 'other'}, listed)

    def test_coverage_state_filters_the_listing(self):
        active = self._created(namespace='ci')
        expired = self._created(namespace='other')
        self._row(expired)['state'] = 'expired'

        for coverage_state, expected in [
                ('active', active), ('expired', expired)]:
            resp = self._list(coverage_state=coverage_state)
            self.assertEqual(200, resp.status_code)
            body = resp.get_json()
            self.assertEqual([expected], [c['uuid'] for c in body])
            self.assertEqual(
                [coverage_state], [c['coverage_state'] for c in body])
            # The expired claim is still a created object.
            self.assertEqual(['created'], [c['state'] for c in body])

    def test_the_filter_reaches_the_database(self):
        self._created(namespace='ci')
        with mock.patch(
                'shakenfist.mariadb.get_namespace_claims',
                side_effect=self.mock_mariadb._mariadb_get_namespace_claims
        ) as get_claims:
            self.assertEqual(
                200, self._list(coverage_state='expired').status_code)
        get_claims.assert_called_once_with(coverage_state='expired')

    def test_the_filter_may_arrive_in_the_query_string(self):
        self._created(namespace='ci')
        resp = self.client.get(
            '/admin/claims?coverage_state=expired',
            headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code)
        self.assertEqual([], resp.get_json())

    def test_an_unknown_coverage_state_is_refused(self):
        self._created(namespace='ci')
        for value in ['deleted', 'ACTIVE', 'created']:
            resp = self._list(coverage_state=value)
            self.assertEqual(400, resp.status_code, value)
            self.assertIn('coverage_state', resp.get_json()['error'])

    def test_the_handlers_own_guard_answers_in_warn_mode(self):
        # The declared pattern refuses first when validation is
        # enforced; this is the answer an operator who rolled back gets,
        # rather than a 500 from the database layer's ValueError.
        self.set_validation_mode('warn')
        resp = self._list(coverage_state='deleted')
        self.assertEqual(400, resp.status_code)
        self.assertIn('must be "active" or "expired"',
                      resp.get_json()['error'])

    def test_only_an_admin_may_list(self):
        self._created(namespace='ci')
        for token in [self.owner, self.stranger]:
            self.assertEqual(401, self._list(token=token).status_code)

    def test_an_unauthenticated_caller_is_refused(self):
        self.assertEqual(401, self.client.get('/admin/claims').status_code)


class ClaimListingReadsTestCase(ClaimEndpointTestCase):
    """Both listings render each claim from the row they already read.

    Without that, listing N claims costs the listing read plus one read
    per claim.
    """

    def _assert_one_read(self, url, count):
        with mock.patch(
                'shakenfist.mariadb.get_namespace_claims',
                side_effect=self.mock_mariadb._mariadb_get_namespace_claims
        ) as get_claims, mock.patch(
                'shakenfist.mariadb.get_namespace_claim',
                side_effect=self.mock_mariadb._mariadb_get_namespace_claim
        ) as get_claim:
            resp = self.client.get(
                url, headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code)
        self.assertEqual(count, len(resp.get_json()))
        # And the rendered figures are the row's, not placeholders.
        self.assertEqual([40] * count,
                         [c['limit_cpus'] for c in resp.get_json()])
        self.assertEqual(1, get_claims.call_count)
        self.assertEqual(0, get_claim.call_count)

    def test_the_admin_listing_reads_once(self):
        for namespace in ['system', 'ci', 'other']:
            self._created(namespace=namespace)
        self._assert_one_read('/admin/claims', 3)

    def test_the_namespace_listing_reads_once(self):
        # A namespace holds one active claim at a time, so the earlier
        # two are expired to make room, and are still listed.
        for _ in range(3):
            self._row(self._created(namespace='ci'))['state'] = 'expired'
        self._assert_one_read('/auth/namespaces/ci/claims', 3)


class ClaimObjectStateTestCase(ClaimEndpointTestCase):
    def test_a_claim_whose_object_was_deleted_is_not_found(self):
        # The zombie repair path writes a deleted object state directly
        # while the claim row survives. Such a claim is gone as far as
        # the API is concerned; serving it would resurrect an object the
        # reaper is on its way to collect.
        claim_uuid = self._created()
        c = NamespaceClaim.from_db(claim_uuid)
        c.state = NamespaceClaim.STATE_DELETED

        resp = self.client.get(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(404, resp.status_code)


class CapacityEventsTestCase(ClaimEndpointTestCase):
    """The namespace and claim events endpoints.

    A claim's accounting is only completely legible across two reads.
    The claim's own events explain what it did while it existed, and
    the namespace's outlive it -- which matters because growing a claim
    by deleting and recreating it is a thing operators do, and
    hard_delete() takes the claim's events with it.

    The reads themselves are mocked at the database layer: MockMariaDB
    does not store events, and what is under test here is routing,
    gating and which object each endpoint asks about, not the query.
    """

    def setUp(self):
        super().setUp()
        self.claim_uuid = self._created()

        self.events = mock.patch(
            'shakenfist.mariadb.get_object_events',
            return_value=[EventReadRow(
                event_uuid='2b1e1b1a-1c1d-4e1f-8a1b-1c1d1e1f2a3b',
                event_type='audit', timestamp=1755300000.0, fqdn='sf-1',
                message='namespace claim deleted, capacity returned',
                extra={'claim': self.claim_uuid})])
        self.mock_events = self.events.start()
        self.addCleanup(self.events.stop)

    def test_a_namespaces_events_are_readable(self):
        # The end to end case this endpoint exists for: the claim
        # deletion event namespace_claim.py records against the
        # namespace had no reader until now.
        resp = self.client.get(
            '/auth/namespaces/ci/events',
            headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))

        body = resp.get_json()
        self.assertEqual(1, len(body))
        self.assertEqual('namespace claim deleted, capacity returned',
                         body[0]['message'])

        # A namespace is keyed by its name, not a uuid.
        self.mock_events.assert_called_once_with(
            'namespace', 'ci', limit=100, event_type=None)

    def test_a_claims_events_are_readable(self):
        resp = self.client.get(
            '/auth/namespaces/ci/claims/%s/events' % self.claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))
        self.assertEqual(1, len(resp.get_json()))

        object_type, object_uuid = self.mock_events.call_args.args
        self.assertEqual('namespace_claim', object_type)
        self.assertEqual(self.claim_uuid, str(object_uuid))

    def test_the_query_parameters_reach_the_read(self):
        # events-by-type behaviour, the same as the five endpoints that
        # predate these two.
        for path in ['/auth/namespaces/ci/events',
                     '/auth/namespaces/ci/claims/%s/events' % self.claim_uuid]:
            self.mock_events.reset_mock()
            resp = self.client.get(
                path, headers={'Authorization': self.admin},
                data=json.dumps({'event_type': 'audit', 'limit': 5}))
            self.assertEqual(200, resp.status_code, path)
            self.assertEqual(
                {'limit': 5, 'event_type': 'audit'},
                self.mock_events.call_args.kwargs)

    def test_an_unknown_namespace_or_claim_is_not_found(self):
        self.assertEqual(404, self.client.get(
            '/auth/namespaces/nosuch/events',
            headers={'Authorization': self.admin}).status_code)
        self.assertEqual(404, self.client.get(
            '/auth/namespaces/ci/claims/%s/events'
            % '1e1a4c4a-0f0e-4c4b-9a9b-0d0c0b0a0908',
            headers={'Authorization': self.admin}).status_code)

    def test_a_claim_is_not_readable_through_another_namespace(self):
        # The namespace segment is load bearing here exactly as it is
        # on the CRUD verbs; a claim addressed through a namespace it
        # does not belong to is a 404, not somebody else's events.
        self.assertEqual(404, self.client.get(
            '/auth/namespaces/other/claims/%s/events' % self.claim_uuid,
            headers={'Authorization': self.admin}).status_code)

    def test_events_are_admin_only(self):
        # Both endpoints are gated like the claim verbs they sit
        # beside, including against the owner of the namespace in the
        # URL: a namespace's event trail names the instances, nodes and
        # other namespaces its capacity accounting involved.
        for token in [self.owner, self.stranger]:
            for path in ['/auth/namespaces/ci/events',
                         '/auth/namespaces/ci/claims/%s/events'
                         % self.claim_uuid]:
                resp = self.client.get(
                    path, headers={'Authorization': token})
                self.assertEqual(401, resp.status_code, path)
        self.mock_events.assert_not_called()

    def test_an_unauthenticated_caller_is_refused(self):
        self.assertEqual(401, self.client.get(
            '/auth/namespaces/ci/events').status_code)
        self.assertEqual(401, self.client.get(
            '/auth/namespaces/ci/claims/%s/events'
            % self.claim_uuid).status_code)


class ClaimExampleTestCase(ClaimEndpointTestCase):
    """The published examples have to be the shapes the endpoints return.

    Client scripts are written against the OpenAPI examples, so a field
    a claim gains or loses without the example following is a contract
    quietly broken. ``admin_resources_get_example`` has had this test
    since it was written (``test_admin.py``); the two claim examples
    shipped without one, which is the asymmetry this closes -- one of
    them is the response body of five routes and the other of a sixth,
    and between them they were referenced only by the ``swag_from``
    calls that publish them.

    Both examples are rendered by one ``NamespaceClaim.external_view()``,
    so they are also checked against each other: an example updated
    alone is the same defect one step removed.
    """

    def _rendered(self):
        """A real claim, as the per-namespace GET renders it."""
        claim_uuid = self._created(namespace='ci')
        resp = self.client.get(
            '/auth/namespaces/ci/claims/%s' % claim_uuid,
            headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))
        return resp.get_json()

    def test_the_claim_example_has_every_key_the_response_has(self):
        example = json.loads(api_auth.claim_example)
        self.assertEqual(set(example), set(self._rendered()))

    def test_the_admin_example_has_every_key_the_response_has(self):
        example = json.loads(api_admin.admin_claims_get_example)
        self._created(namespace='ci')
        expired = self._created(namespace='other')
        self._row(expired)['state'] = 'expired'

        resp = self.client.get(
            '/admin/claims', headers={'Authorization': self.admin})
        self.assertEqual(200, resp.status_code)
        body = resp.get_json()

        # Two claims in the example and two in the response, because the
        # example exists to show that the listing crosses namespaces and
        # carries both coverage states.
        self.assertEqual(2, len(example))
        self.assertEqual(2, len(body))
        self.assertEqual({'active', 'expired'},
                         {c['coverage_state'] for c in example})
        for claim in example:
            for listed in body:
                self.assertEqual(set(claim), set(listed))

    def test_the_two_examples_render_the_same_object(self):
        # One external_view() builds both, so a key in one and not the
        # other means one of them was updated on its own.
        self.assertEqual(
            set(json.loads(api_auth.claim_example)),
            set(json.loads(api_admin.admin_claims_get_example)[0]))


# The scheduler's own test fixture configuration, as the placement
# query's tests use it: four schedulable threads and an overcommit ratio
# of 16 cap each node at 64 vCPUs, so a booking can ask for real room
# without a vCPU ceiling refusing it first.
scheduler_config = SFConfig(
    NODE_NAME='node01',
    SCHEDULER_CACHE_TIMEOUT=30,
    CPU_OVERCOMMIT_RATIO=16.0,
    RAM_OVERCOMMIT_RATIO=1.5,
    NODE_RAM_RESERVATION_GB=5.0,
    NODE_CPU_RESERVATION_THREADS=2,
    NETWORK_NODE_IP='10.0.0.1',
)


class ClaimHoldsTestCase(ClaimEndpointTestCase):
    """Booking, listing and releasing a claim's shape holds.

    A hold is a slot for one shape on one node, booked inside a claim's
    aggregate room, so these tests care about the things which make that
    a different resource from the claim: that booking is all or nothing
    and charges the node it chose, that a refusal says which dimension
    was short, that a claim holding nothing is not a claim which is
    missing, and that one booking can be given back without disturbing
    the others.

    The scheduler runs for real here rather than being faked. Which node
    a shape lands on is its decision, and a booking which chose its own
    node would be a second, disagreeing scheduler -- so what the tests
    assert about placement is that the hold landed on a node the
    scheduler could have chosen, never on a particular one.
    """

    def setUp(self):
        super().setUp()

        self.mock_config = mock.patch(
            'shakenfist.scheduler.config', scheduler_config)
        self.mock_config.start()
        self.addCleanup(self.mock_config.stop)

        # Every node measuring plenty of room, and a capacity row on
        # each: a booking is a promise, so the database tier refuses to
        # book one against a node the reconciler has not sized.
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 4,
            'cpu_total_instance_vcpus': 0,
            'cpu_load_1': 0,
            'memory_available': 32768,
            'memory_reserved_mb': 0,
            'memory_max': 65536,
            'memory_total_instance_actual': 0,
            'disk_free_instances': 1000 * GiB,
            'disk_reservation_gb': 0,
        })
        for node_uuid in self._hypervisors():
            self.mock_mariadb.set_node_capacity(
                node_uuid, limit_cpus=64, limit_memory_mb=49152,
                limit_disk_gb=1000)

        self.claim_uuid = self._created()

    def _hypervisors(self):
        return [self.mock_mariadb.node_uuids[name]
                for name in self.mock_mariadb.node_names
                if name != 'node1_net']

    def _url(self, claim_uuid=None, namespace='ci', hold_uuid=None):
        url = '/auth/namespaces/%s/claims/%s/holds' % (
            namespace, claim_uuid or self.claim_uuid)
        if hold_uuid:
            url = '%s/%s' % (url, hold_uuid)
        return url

    def _book(self, shapes, token=None, claim_uuid=None, namespace='ci'):
        return self.client.post(
            self._url(claim_uuid=claim_uuid, namespace=namespace),
            headers={'Authorization': token or self.admin},
            content_type='application/json',
            data=json.dumps({'shapes': shapes}))

    def _booked(self, shapes, **kwargs):
        resp = self._book(shapes, **kwargs)
        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))
        return resp.get_json()

    def _list(self, token=None, claim_uuid=None, namespace='ci'):
        return self.client.get(
            self._url(claim_uuid=claim_uuid, namespace=namespace),
            headers={'Authorization': token or self.admin})

    def _release(self, hold_uuid, token=None, claim_uuid=None,
                 namespace='ci'):
        return self.client.delete(
            self._url(claim_uuid=claim_uuid, namespace=namespace,
                      hold_uuid=hold_uuid),
            headers={'Authorization': token or self.admin})

    def _held(self, node_uuid):
        """What a node's capacity row says is booked on it."""
        row = self.mock_mariadb.node_capacity[str(node_uuid)]
        return (row['held_cpus'], row['held_memory_mb'], row['held_disk_gb'])


class ClaimHoldRoutesTestCase(ClaimHoldsTestCase):
    def test_the_three_hold_routes_are_registered(self):
        # The sub-resource is three verbs on two paths, and a client
        # cannot feature-detect a route which is not mounted.
        rules = {}
        for rule in external_api.app.url_map.iter_rules():
            rules.setdefault(str(rule), set()).update(rule.methods)

        holds = '/auth/namespaces/<namespace>/claims/<claim_ref>/holds'
        self.assertIn(holds, rules)
        self.assertIn('POST', rules[holds])
        self.assertIn('GET', rules[holds])

        hold = holds + '/<hold_ref>'
        self.assertIn(hold, rules)
        self.assertIn('DELETE', rules[hold])


class ClaimHoldBookingTestCase(ClaimHoldsTestCase):
    def test_booking_writes_the_holds_and_returns_them(self):
        booked = self._booked([{'cpus': 2, 'memory': 4096,
                                'disk': 20}])

        self.assertEqual(1, len(booked))
        hold = booked[0]
        self.assertEqual(str(self.claim_uuid), hold['claim_uuid'])
        self.assertEqual('ci', hold['namespace'])
        self.assertEqual(2, hold['cpus'])
        self.assertEqual(4096, hold['memory_mb'])
        self.assertEqual(20, hold['disk_gb'])

        # A hold is a slot on a node, so it names one, and it is a node
        # the scheduler could have chosen rather than a node this test
        # picked. Nothing has consumed it yet.
        self.assertIn(hold['node_uuid'], self._hypervisors())
        self.assertEqual('', hold['instance_uuid'])

        # The booking is in the table, not merely in the response, and
        # the room it promised is charged to the node it chose.
        self.assertEqual(booked, self._list().get_json())
        self.assertEqual((2, 4096, 20), self._held(hold['node_uuid']))

    def test_a_disk_spec_is_summed_by_the_one_summing_helper(self):
        # The two denominations an instance create takes. A caller
        # holding a create body books with the disks it already has
        # rather than summing them itself, and the server sums them with
        # the helper the create path's own ledger claim uses.
        booked = self._booked([
            {'cpus': 1, 'memory': 1024,
             'disk_spec': [{'size': 8}, {'size': 12}]}])
        self.assertEqual(20, booked[0]['disk_gb'])

    def test_a_count_books_that_many_holds(self):
        booked = self._booked([{'cpus': 1, 'memory': 1024,
                                'disk': 5, 'count': 3}])
        self.assertEqual(3, len(booked))
        self.assertEqual(3, len({hold['uuid'] for hold in booked}))

    def test_booking_past_the_claims_limits_is_insufficient_storage(self):
        # The claim is the ceiling on what a namespace may book, and a
        # booking which would cross it is refused with nothing written:
        # 507 because the room is not there, naming the dimension that
        # did not fit so a holder knows what to grow.
        #
        # Three shapes rather than one oversized shape: a shape larger
        # than cpu_max_per_instance is refused by the scheduler before
        # the claim is ever asked, and what is under test here is the
        # claim's own ceiling on the sum of its bookings.
        resp = self._book([{'cpus': 16, 'memory': 4096, 'disk': 20,
                            'count': 3}])

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        error = resp.get_json()['error']
        self.assertIn('cpus', error)
        self.assertIn('limit 40', error)
        self.assertIn('requested 48', error)
        # Memory and disk had room, so they are not reported as the
        # dimension to grow.
        self.assertNotIn('memory_mb', error)

        # All or nothing: nothing was written and no node was charged.
        self.assertEqual([], self._list().get_json())
        for node_uuid in self._hypervisors():
            self.assertEqual((0, 0, 0), self._held(node_uuid))

    def test_a_booking_no_node_can_host_is_insufficient_storage(self):
        # The other half of the refusal: the claim has the room but no
        # node measures enough of it. The stage the pipeline refused at
        # travels, as it does on a create refused the same way.
        resp = self._book([{'cpus': 2, 'memory': 40960, 'disk': 20}])

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertEqual('sufficient_idle_memory', body['stage'])
        self.assertEqual([], self._list().get_json())

    def test_the_claims_own_ceiling_is_not_a_refusal_to_wait_out(self):
        # The same refusal as the claim-limit test above, read as a
        # machine rather than as prose. It is a 507 because there is no
        # room to book, and it is not transient because no wait returns
        # quota the namespace itself is holding: growing the claim or
        # releasing its own bookings is what clears it, so there is
        # nothing to sleep on and no Retry-After to sleep for.
        #
        # It keeps its 507 and is not moved to the 403 the create path
        # answers for the analogous refusal. The status is the one part
        # of this contract an existing caller already switches on, and
        # the field that fixes the caller's actual problem is the
        # transience, which it now has.
        resp = self._book([{'cpus': 16, 'memory': 4096, 'disk': 20,
                            'count': 3}])

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        self.assertNotIn('Retry-After', resp.headers)
        body = resp.get_json()
        self.assertEqual('capacity_claim', body['stage'])
        self.assertFalse(body['transient'])

        # The ceiling, what is already booked and what this booking
        # wanted, for the one dimension that did not fit.
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 40.0, 'used': 0.0,
              'requested': 48.0, 'shortfall': 8.0}],
            body['dimensions'])

    def _node_refused_booking(self, dimensions):
        """A booking the node guard refused, with the detail it reported.

        The reply is forced because a node the ledger would refuse is a
        node the scheduler drops first -- its own cpu filter reads the
        same capacity row -- so reaching this refusal for real needs the
        two to disagree, which is a race between a schedule and a
        concurrent booking rather than something a test can arrange.
        What is under test is the contract the API publishes from the
        reply, so the reply is what is supplied.
        """
        with mock.patch('shakenfist.mariadb.book_claim_holds',
                        return_value={
                            'success': True, 'error': '', 'booked': False,
                            'refused_reason': 'node_capacity',
                            'dimensions': dimensions, 'holds': []}):
            return self._book([{'cpus': 8, 'memory': 4096, 'disk': 20}])

    def test_a_node_refusing_to_book_publishes_its_dimensions(self):
        # The node side of the booking guard, which counts room other
        # claims have already booked as well as room instances occupy.
        # Here the booked room is the whole of the refusal: with the 56
        # booked vCPUs taken back out the node had room for these eight,
        # and nothing else was short.
        resp = self._node_refused_booking([
            mariadb._capacity_dimension('cpus', 64, 60, 8, held=56),
            mariadb._capacity_dimension(
                'memory_mb', 49152, 4096, 4096, held=4096)])

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        body = resp.get_json()
        # The dimension which refused, and only the figures a caller
        # acts on. Not the held breakdown: how much of a node's usage a
        # holder has booked describes how the guard decided, which is
        # what the instance's own events are for.
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 64.0, 'used': 60.0,
              'requested': 8.0, 'shortfall': 4.0}],
            body['dimensions'])
        self.assertIn('cpus (limit 64, used 60, requested 8)', body['error'])

        # Published against room other claims have booked, and not
        # transient: nothing is using that room for a delete to return,
        # and a booking stands until its holder spends or releases it.
        # So there is nothing to sleep on and no Retry-After to sleep
        # for. The same stage, from the same classifier, as a create
        # every candidate refused for the same reason.
        self.assertEqual('capacity_held', body['stage'])
        self.assertFalse(body['transient'])
        self.assertNotIn('Retry-After', resp.headers)
        self.assertEqual([], self._list().get_json())

    def test_a_node_genuinely_short_of_room_is_the_cluster_guard(self):
        # The other half of the same reason. Three of the node's four
        # vCPUs are in use and one is booked, so releasing the booking
        # still leaves it short of these eight: a real shortage, which a
        # delete elsewhere in the cluster can clear. So it is the
        # ordinary guard stage and it is worth trying again.
        resp = self._node_refused_booking([
            mariadb._capacity_dimension('cpus', 4, 4, 8, held=1)])

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertTrue(body['transient'])
        self.assertEqual('15', resp.headers['Retry-After'])

    def test_a_booking_refusal_with_no_detail_is_the_cluster_guard(self):
        # The per-dimension figures are read back after the booking
        # transaction has rolled back and that read is allowed to fail,
        # so an empty list means the numbers are unknown. Unknown is not
        # evidence that a booking refused anything, and being wrong
        # towards "try again" is the cheaper direction: the guard stage
        # tells a client to retry a refusal a teardown may clear, where
        # the held stage would tell it to give up on one.
        resp = self._node_refused_booking([])

        self.assertEqual(507, resp.status_code, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertTrue(body['transient'])
        self.assertEqual([], body['dimensions'])

    def test_no_shapes_at_all_is_refused_before_the_booking(self):
        # An empty list is a caller defect rather than a request to book
        # nothing, and it is answered here rather than below the API,
        # where it raises instead.
        resp = self.client.post(
            self._url(), headers={'Authorization': self.admin},
            content_type='application/json',
            data=json.dumps({'shapes': []}))
        self.assertEqual(400, resp.status_code)
        self.assertIn('no shapes specified', resp.get_json()['error'])

        # A body which does not say what to book at all is refused by
        # the published declaration before the handler, an explicit null
        # included: the same 400 with a different message. The handler's
        # own guard against both still answers when request validation
        # is not enforced, exactly as the claim handlers' guards do.
        for body in [{}, {'shapes': None}]:
            resp = self.client.post(
                self._url(), headers={'Authorization': self.admin},
                content_type='application/json', data=json.dumps(body))
            self.assertEqual(400, resp.status_code, body)
            self.assertIn('shapes', resp.get_json()['error'])

    def test_a_shape_which_does_not_say_how_large_it_is_refused(self):
        for shape in [{'memory': 1024}, {'cpus': 1},
                      {'cpus': 1, 'memory': None}]:
            resp = self._book([shape])
            self.assertEqual(400, resp.status_code, shape)

    def test_a_negative_disk_spec_size_is_refused_by_the_handler(self):
        """Both disk denominations are bounded at the handler.

        The published declaration refuses a negative size ahead of the
        handler at ``enforce``, but validation is check-only and warn
        and off are the operator's rollback -- so the bound is pinned at
        the mode where the handler is the only thing left. Without it
        the negative shape is placed and then refused deep in the object
        layer by an exception this handler does not catch, which is a
        500 for a caller's mistake that the ``disk`` denomination
        answers as a 400.
        """
        self.set_validation_mode('warn')

        for shape in [{'cpus': 1, 'memory': 1024,
                       'disk_spec': [{'size': -100}]},
                      {'cpus': 1, 'memory': 1024,
                       'disk_spec': [{'size': 8}, {'size': -100}]}]:
            resp = self._book([shape])
            self.assertEqual(400, resp.status_code,
                             resp.get_data(as_text=True))
            self.assertIn('cannot be negative', resp.get_json()['error'])

        # Nothing was booked on the way to either refusal.
        self.assertEqual([], self._list().get_json())

    def test_both_disk_denominations_at_once_are_refused(self):
        resp = self._book([{'cpus': 1, 'memory': 1024, 'disk': 8,
                            'disk_spec': [{'size': 8}]}])
        self.assertEqual(400, resp.status_code)
        self.assertIn('alternatives', resp.get_json()['error'])

    def test_an_affinity_document_is_refused(self):
        # A hold is booked on a node. The affinity a create is filtered
        # against is the create's own, evaluated when it consumes the
        # hold, so a booking which accepted a document would be
        # promising a placement rule it cannot keep.
        resp = self._book([{'cpus': 1, 'memory': 1024,
                            'affinity': {'require_with_tag': ['db']}}])
        self.assertEqual(400, resp.status_code)
        self.assertIn('affinity', resp.get_json()['error'])

    def test_an_unknown_shape_key_is_refused(self):
        resp = self._book([{'cpus': 1, 'memory': 1024, 'siz': 8}])
        self.assertEqual(400, resp.status_code)
        self.assertIn('siz', resp.get_json()['error'])

    def test_booking_against_an_inactive_claim_is_a_conflict(self):
        self._row(self.claim_uuid)['state'] = 'expired'
        resp = self._book([{'cpus': 1, 'memory': 1024}])
        self.assertEqual(409, resp.status_code, resp.get_data(as_text=True))

    def test_the_claim_records_who_asked_for_the_booking(self):
        with mock.patch.object(NamespaceClaim, 'add_event') as events:
            self._booked([{'cpus': 1, 'memory': 1024}])
        messages = [call.args[1] for call in events.call_args_list]
        self.assertIn('book shape holds request from REST API', messages)


class CapacityRefusalDimensionTestCase(ClaimHoldsTestCase):
    """The sentence and the body name the same dimensions, everywhere.

    A capacity refusal is read twice: by an operator, who reads the
    sentence, and by a client, which parses the array. The sentences
    differ on purpose, because they answer different people -- the
    cluster would not promise what you asked for, against you are over
    the ceiling you declared -- but if the two could disagree about
    *which dimension* refused, then the human and the machine would be
    acting on different refusals and neither would know it.

    They cannot disagree because every sentence here is rendered from
    the published array rather than from the reply the refusal arrived
    with. This is the test of that, and it is a test over the set of
    refusals rather than over one: the invariant is only worth anything
    if it holds for the refusal nobody thought about.
    """

    # Every dimension a capacity guard can report. The invariant is
    # two-directional over this vocabulary -- a name in the sentence
    # which the array omits fails, and so does one in the array which
    # the sentence does not name -- so the list has to be the whole
    # vocabulary rather than the names a fixture happens to use.
    DIMENSION_NAMES = ('cpus', 'memory_mb', 'disk_gb', 'demand')

    CLAIM_UUID = '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21'

    def _refusals(self):
        """Every capacity refusal body the API publishes, labelled.

        Three claim refusals and three instance refusals, chosen to
        cover each way the published set is arrived at: one dimension
        over of several, nothing over at all (where the read-back after
        the rollback could not reconstruct which it was, so the whole
        set is reported), and no figures at all.
        """
        over_one = [self._detail('cpus', 100, 80, 40),
                    self._detail('memory_mb', 500000, 1000, 81920)]
        over_none = [self._detail('cpus', 100, 1, 2),
                     self._detail('memory_mb', 500000, 1000, 2048),
                     self._detail('disk_gb', 2000, 10, 20)]

        fixtures = [
            ('claim create, one dimension over',
             self._refused_create('capacity', over_one).get_json()),
            ('claim create, nothing over',
             self._refused_create('capacity', over_none).get_json()),
            ('claim create, no figures at all',
             self._refused_create('capacity', []).get_json()),
            ('booking past the claim ceiling',
             self._book([{'cpus': 16, 'memory': 4096, 'disk': 20,
                          'count': 3}]).get_json()),
        ]

        for label, dimensions in (
                ('instance create, one dimension over', over_one),
                ('instance create, nothing over', over_none),
                ('instance create, no figures at all', [])):
            resp = api_base.claim_capacity_error(self.CLAIM_UUID, dimensions)
            fixtures.append((label, json.loads(resp.get_data(as_text=True))))

        return fixtures

    def test_the_message_names_exactly_the_published_dimensions(self):
        for label, body in self._refusals():
            published = {entry['dimension'] for entry in body['dimensions']}
            named = {name for name in self.DIMENSION_NAMES
                     if name in body['error']}
            self.assertEqual(
                published, named,
                '%s: the sentence names %s and the body publishes %s'
                % (label, sorted(named), sorted(published)))

    def test_the_fixtures_exercise_the_invariant_rather_than_pass_it(self):
        """An invariant every fixture satisfies trivially proves nothing.

        Three things have to be true of the set for the test above to
        be worth running: it reports a strict subset somewhere (so that
        filtering is exercised), the whole set somewhere (so that the
        fallback is), and nothing somewhere (so that the empty case is).
        """
        published = {label: {entry['dimension']
                             for entry in body['dimensions']}
                     for label, body in self._refusals()}

        self.assertEqual(7, len(published))
        self.assertIn({'cpus'}, published.values())
        self.assertIn({'cpus', 'memory_mb', 'disk_gb'}, published.values())
        self.assertIn(set(), published.values())


class ClaimHoldListingTestCase(ClaimHoldsTestCase):
    def test_a_claim_with_no_holds_is_an_empty_list(self):
        # Not a 404: the claim exists and holds nothing, which is a
        # different fact from a claim which is not there, and a caller
        # polling its bookings has to be able to tell them apart.
        resp = self._list()
        self.assertEqual(200, resp.status_code)
        self.assertEqual([], resp.get_json())

    def test_the_listing_is_scoped_to_the_claim_in_the_url(self):
        # A second namespace with a claim and a booking of its own. The
        # listing is the claim's holds and nobody else's.
        self.mock_mariadb.create_namespace('two', 'key1', 'eggs')
        other_claim = self._created(namespace='two')
        mine = self._booked([{'cpus': 1, 'memory': 1024}])
        theirs = self._booked([{'cpus': 2, 'memory': 2048}],
                              claim_uuid=other_claim, namespace='two')

        self.assertEqual(
            [hold['uuid'] for hold in mine],
            [hold['uuid'] for hold in self._list().get_json()])
        self.assertEqual(
            [hold['uuid'] for hold in theirs],
            [hold['uuid'] for hold in self._list(
                claim_uuid=other_claim, namespace='two').get_json()])

    def test_a_claim_is_not_readable_through_another_namespace(self):
        # The namespace segment is load bearing here exactly as it is on
        # the claim verbs themselves.
        self._booked([{'cpus': 1, 'memory': 1024}])
        self.assertEqual(404, self._list(namespace='other').status_code)

    def test_an_unknown_claim_is_not_found(self):
        self.assertEqual(404, self._list(
            claim_uuid='1e1a4c4a-0f0e-4c4b-9a9b-0d0c0b0a0908').status_code)


class ClaimHoldReleaseTestCase(ClaimHoldsTestCase):
    def test_releasing_one_hold_leaves_the_others(self):
        booked = self._booked([{'cpus': 1, 'memory': 1024, 'disk': 5},
                               {'cpus': 2, 'memory': 2048, 'disk': 10}])
        going, staying = booked

        resp = self._release(going['uuid'])
        self.assertEqual(200, resp.status_code, resp.get_data(as_text=True))
        # The hold as it was immediately before release, so a caller can
        # report what it gave back.
        self.assertEqual(going, resp.get_json())

        self.assertEqual([staying], self._list().get_json())

    def test_releasing_a_hold_gives_its_room_back_to_its_node(self):
        hold = self._booked([{'cpus': 3, 'memory': 3072,
                              'disk': 30}])[0]
        self.assertEqual((3, 3072, 30), self._held(hold['node_uuid']))

        self.assertEqual(200, self._release(hold['uuid']).status_code)
        self.assertEqual((0, 0, 0), self._held(hold['node_uuid']))

    def test_a_hold_is_released_however_its_reference_is_spelled(self):
        # This surface has always taken a reference in any spelling
        # uuid.UUID() accepts: the route checks it with valid_uuid4()
        # and the database layer normalises below that. It is asserted
        # now because POST /instances did not -- it compared the
        # caller's spelling against the row as a string, so the two
        # surfaces disagreed about one reference (review round two,
        # item 1) -- and because the double has to normalise wherever
        # the real layer does, or a caller-side test cannot tell a
        # reference the server would take from one it would refuse.
        booked = self._booked([{'cpus': 1, 'memory': 1024, 'disk': 5}] * 4)
        spellings = (
            ('uppercase', str.upper),
            ('undashed', lambda u: u.replace('-', '')),
            ('braced', lambda u: '{%s}' % u),
            ('urn', lambda u: 'urn:uuid:%s' % u),
        )

        for hold, (label, spell) in zip(booked, spellings):
            with self.subTest(spelling=label):
                named = spell(hold['uuid'])
                self.assertNotEqual(hold['uuid'], named)

                resp = self._release(named)

                self.assertEqual(200, resp.status_code,
                                 resp.get_data(as_text=True))
                # The row that came back is the row named, canonically
                # spelled: the reference was resolved, not echoed.
                self.assertEqual(hold, resp.get_json())

        # All four gone, and the room they held given back.
        self.assertEqual([], self._list().get_json())
        self.assertEqual(
            (0, 0, 0), self._held(booked[0]['node_uuid']))

    def test_releasing_the_same_hold_twice_is_a_not_found(self):
        hold = self._booked([{'cpus': 1, 'memory': 1024}])[0]
        self.assertEqual(200, self._release(hold['uuid']).status_code)
        self.assertEqual(404, self._release(hold['uuid']).status_code)

    def test_a_hold_of_another_claim_is_not_found(self):
        # Scoped to the claim in the URL, and answered as absent rather
        # than as forbidden: the URL must not disclose which holds exist
        # in claims the caller was not asking about.
        self.mock_mariadb.create_namespace('two', 'key1', 'eggs')
        other_claim = self._created(namespace='two')
        theirs = self._booked([{'cpus': 1, 'memory': 1024}],
                              claim_uuid=other_claim, namespace='two')[0]

        resp = self._release(theirs['uuid'])
        self.assertEqual(404, resp.status_code)
        self.assertNotIn('two', resp.get_json()['error'])

        # And it is still there, booked and charged to its node.
        self.assertEqual(
            [theirs['uuid']],
            [hold['uuid'] for hold in self._list(
                claim_uuid=other_claim, namespace='two').get_json()])

    def test_a_reference_which_cannot_name_a_hold_is_not_found(self):
        self.assertEqual(404, self._release('not-a-uuid').status_code)

    def test_the_claim_records_who_asked_for_the_release(self):
        hold = self._booked([{'cpus': 1, 'memory': 1024}])[0]
        with mock.patch.object(NamespaceClaim, 'add_event') as events:
            self._release(hold['uuid'])
        messages = [call.args[1] for call in events.call_args_list]
        self.assertIn('release shape hold request from REST API', messages)


class ClaimHoldAdminGatingTestCase(ClaimHoldsTestCase):
    def test_holds_are_admin_only(self):
        # Room booked for one namespace on a particular node is room
        # refused to every other one, so booking is a cluster
        # administration operation even though the resource hangs off a
        # namespace -- including against the owner of that namespace.
        hold = self._booked([{'cpus': 1, 'memory': 1024}])[0]
        for token in [self.owner, self.stranger]:
            self.assertEqual(401, self._list(token=token).status_code)
            self.assertEqual(
                401, self._book([{'cpus': 1, 'memory': 1024}],
                                token=token).status_code)
            self.assertEqual(
                401, self._release(hold['uuid'], token=token).status_code)

    def test_an_unauthenticated_caller_is_refused(self):
        self.assertEqual(401, self.client.get(self._url()).status_code)
        self.assertEqual(401, self.client.post(
            self._url(), content_type='application/json',
            data=json.dumps({'shapes': [{'cpus': 1, 'memory': 1024}]})
        ).status_code)
