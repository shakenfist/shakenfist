# Copyright 2026 Michael Still and contributors
from unittest import mock

from shakenfist.tests import ansible_module_loader
from shakenfist.tests import base


class FakeAPIException(Exception):
    def __init__(self, message, method, url, status_code, text):
        super().__init__(message)
        self.message = message
        self.method = method
        self.url = url
        self.status_code = status_code
        self.text = text


class FakeResourceNotFoundException(FakeAPIException):
    ...


class FakeInsufficientResourcesException(FakeAPIException):
    ...


class FakeResourceStateConflictException(FakeAPIException):
    ...


class FakeIncapableException(Exception):
    """Deliberately not under FakeAPIException, because the real one is not.

    The client raises it before the request leaves the control node, so
    there is no reply, no status code and no body. Putting it under
    APIException here is the fixture which hid issue 5393: `except
    apiclient.APIException` would catch it in the test and not in
    production.
    """


# The exceptions this file raises carry the attributes _fail_api() reads
# (message, status_code, text), which the shared loader's defaults do not,
# so they replace the whole hierarchy the loader stubs in.
sf_claim = ansible_module_loader.load_collection_module(
    'sf_claim', apiclient_attrs={
        'APIException': FakeAPIException,
        'ResourceNotFoundException': FakeResourceNotFoundException,
        'InsufficientResourcesException': FakeInsufficientResourcesException,
        'ResourceStateConflictException': FakeResourceStateConflictException,
        'IncapableException': FakeIncapableException,
    })


# One definition of the two terminal outcomes, shared with the other
# collection module test files -- see ansible_module_loader.ModuleOutcome.
ModuleExited = ansible_module_loader.ModuleExited
ModuleFailed = ansible_module_loader.ModuleFailed


class FakeModule:
    """Enough of AnsibleModule for the decision logic.

    exit_json() and fail_json() terminate the module in production, so they
    raise here. A mock which simply returned would let the module carry on
    past its own exit and test a code path which cannot run.
    """

    def __init__(self, check_mode=False, **params):
        self.params = {
            'namespace': 'static-runners',
            'limit_cpus': 32,
            'limit_memory_mb': 65536,
            'limit_disk_gb': 1200,
            'expires_in_seconds': 2592000,
            'renew_within_seconds': None,
            # None rather than an empty list, which is the module's whole
            # omitted-versus-empty distinction: the default play does not
            # manage the claim's holds at all.
            'shapes': None,
            'state': 'present'
        }
        self.params.update(params)
        self.check_mode = check_mode

    def exit_json(self, **kwargs):
        raise ModuleExited(kwargs)

    def fail_json(self, **kwargs):
        raise ModuleFailed(kwargs)


def _claim(uuid='11111111-1111-1111-1111-111111111111', coverage_state='active',
           expires_at=1000.0, **kwargs):
    claim = {
        'uuid': uuid,
        'state': 'created',
        'coverage_state': coverage_state,
        'namespace': 'static-runners',
        'limit_cpus': 32,
        'limit_memory_mb': 65536,
        'limit_disk_gb': 1200,
        'expires_at': expires_at
    }
    claim.update(kwargs)
    return claim


def _hold(uuid='h1', cpus=4, memory_mb=8192, disk_gb=200,
          node_uuid='33333333-3333-3333-3333-333333333333',
          instance_uuid='', created_at=1000.0, **kwargs):
    """One hold as the server lists it.

    The wire vocabulary, which is not the vocabulary a booking is written
    in: a hold says memory_mb and disk_gb where a request says memory and
    disk. An empty node_uuid is a displaced hold and an empty
    instance_uuid an unconsumed one.
    """
    hold = {
        'uuid': uuid,
        'claim_uuid': '11111111-1111-1111-1111-111111111111',
        'namespace': 'static-runners',
        'cpus': cpus,
        'memory_mb': memory_mb,
        'disk_gb': disk_gb,
        'node_uuid': node_uuid,
        'displaced_from': '',
        'instance_uuid': instance_uuid,
        'created_at': created_at,
        'updated_at': created_at
    }
    hold.update(kwargs)
    return hold


def _shape(cpus=4, memory=8192, disk=200, count=1):
    """One shape as a play writes it, with ansible's defaults filled in."""
    return {'cpus': cpus, 'memory': memory, 'disk': disk, 'count': count}


class SfClaimPartitionTestCase(base.ShakenFistTestCase):
    def test_deleted_claims_are_not_live(self):
        claims = sf_claim._live_claims([
            _claim(uuid='a', state='deleted'), _claim(uuid='b')])
        self.assertEqual(['b'], [c['uuid'] for c in claims])

    def test_no_claims(self):
        active, extra, inactive = sf_claim._partition_claims([])
        self.assertIsNone(active)
        self.assertEqual([], extra)
        self.assertEqual([], inactive)

    def test_one_active_claim(self):
        claims = [_claim(uuid='a')]
        active, extra, inactive = sf_claim._partition_claims(claims)
        self.assertEqual('a', active['uuid'])
        self.assertEqual([], extra)
        self.assertEqual([], inactive)

    def test_expired_claim_is_not_active(self):
        claims = [_claim(uuid='a', coverage_state='expired')]
        active, extra, inactive = sf_claim._partition_claims(claims)
        self.assertIsNone(active)
        self.assertEqual([], extra)
        self.assertEqual(['a'], [c['uuid'] for c in inactive])

    def test_racing_creates_pick_the_lowest_uuid(self):
        # Two creates racing for one namespace can both commit, and
        # admission then draws down the lowest uuid. That is the claim to
        # re-date; the other is reported and left alone.
        claims = [_claim(uuid='b'), _claim(uuid='a')]
        active, extra, inactive = sf_claim._partition_claims(claims)
        self.assertEqual('a', active['uuid'])
        self.assertEqual(['b'], [c['uuid'] for c in extra])
        self.assertEqual([], inactive)


class SfClaimLimitDifferenceTestCase(base.ShakenFistTestCase):
    def test_matching_limits_do_not_differ(self):
        self.assertEqual(
            {}, sf_claim._limit_differences(_claim(), FakeModule()))

    def test_only_the_changed_dimension_is_reported(self):
        self.assertEqual(
            {'limit_cpus': 40},
            sf_claim._limit_differences(_claim(), FakeModule(limit_cpus=40)))

    def test_every_dimension_can_change(self):
        self.assertEqual(
            {'limit_cpus': 1, 'limit_memory_mb': 2, 'limit_disk_gb': 3},
            sf_claim._limit_differences(
                _claim(),
                FakeModule(limit_cpus=1, limit_memory_mb=2, limit_disk_gb=3)))


class SfClaimHoldPlanTestCase(base.ShakenFistTestCase):
    """The shape comparison, which is a multiset and not a list.

    A module which compares ordered lists reports changed on every run and
    re-books every hold on every run, and the churn reads as cluster
    instability rather than as a module bug. These are the cases which tell
    the two comparisons apart.
    """

    def test_the_same_shape_twice_is_not_one_of_it(self):
        # A count of two against two matching holds. An implementation
        # which compared sets, or which forgot to expand count, books a
        # second pair here on every run.
        plan = sf_claim._plan_holds(
            [_shape(count=2)],
            [_hold(uuid='a'), _hold(uuid='b')])
        self.assertEqual([], plan['release'])
        self.assertEqual([], plan['book'])

    def test_two_identical_entries_are_two_holds(self):
        # The same request written as two shapes rather than a count.
        plan = sf_claim._plan_holds(
            [_shape(), _shape()], [_hold(uuid='a'), _hold(uuid='b')])
        self.assertEqual([], plan['release'])
        self.assertEqual([], plan['book'])

    def test_one_hold_against_a_count_of_two_books_the_missing_one(self):
        plan = sf_claim._plan_holds([_shape(count=2)], [_hold(uuid='a')])
        self.assertEqual([], plan['release'])
        self.assertEqual(
            [{'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 1}],
            plan['book'])

    def test_a_reordered_response_is_not_a_difference(self):
        # The server is under no obligation to list holds in the order they
        # were booked, and an ordered comparison would report a difference
        # the cluster does not have.
        shapes = [_shape(cpus=4, memory=8192, disk=200),
                  _shape(cpus=2, memory=4096, disk=50),
                  _shape(cpus=8, memory=16384, disk=10)]
        holds = [_hold(uuid='c', cpus=8, memory_mb=16384, disk_gb=10),
                 _hold(uuid='a', cpus=2, memory_mb=4096, disk_gb=50),
                 _hold(uuid='b', cpus=4, memory_mb=8192, disk_gb=200)]
        plan = sf_claim._plan_holds(shapes, holds)
        self.assertEqual([], plan['release'])
        self.assertEqual([], plan['book'])

    def test_an_omitted_disk_matches_a_hold_of_zero(self):
        # A request which leaves disk out asks for a disk of zero, and the
        # hold it books reads back as zero. Both sides are canonicalised,
        # so the two match.
        plan = sf_claim._plan_holds(
            [{'cpus': 4, 'memory': 8192, 'count': 1}],
            [_hold(disk_gb=0)])
        self.assertEqual([], plan['release'])
        self.assertEqual([], plan['book'])

    def test_the_request_and_the_hold_spell_the_figures_differently(self):
        # memory against memory_mb, disk against disk_gb. Comparing either
        # spelling to the other directly is the quiet version of this bug.
        plan = sf_claim._plan_holds([_shape(memory=8192, disk=200)],
                                    [_hold(memory_mb=8192, disk_gb=200)])
        self.assertEqual([], plan['book'])

    def test_a_genuine_difference_books_only_the_deficit(self):
        plan = sf_claim._plan_holds(
            [_shape(count=2), _shape(cpus=2, memory=4096, disk=50)],
            [_hold(uuid='a')])
        self.assertEqual([], plan['release'])
        self.assertEqual(
            [{'cpus': 2, 'memory': 4096, 'disk': 50, 'count': 1},
             {'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 1}],
            plan['book'])

    def test_a_surplus_hold_is_released(self):
        plan = sf_claim._plan_holds(
            [_shape()], [_hold(uuid='a'), _hold(uuid='b')])
        self.assertEqual(1, len(plan['release']))
        self.assertEqual([], plan['book'])

    def test_a_surplus_releases_the_unconsumed_newest_first(self):
        # Unconsumed before consumed, because releasing a consumed hold
        # takes away the booking which holds that room again once its
        # instance is retired. Newest first within that, which is the rule
        # the server's own claim shrink follows.
        plan = sf_claim._plan_holds([_shape()], [
            _hold(uuid='old', created_at=1.0),
            _hold(uuid='busy', created_at=9.0, instance_uuid='i-1'),
            _hold(uuid='new', created_at=5.0)])
        self.assertEqual(['new', 'old'],
                         [h['uuid'] for h in plan['release']])
        self.assertEqual([], plan['book'])

    def test_a_consumed_hold_fills_its_slot(self):
        # The server keeps listing a hold an instance has taken, and hands
        # it back as unconsumed when that instance is released, so the room
        # stays booked across a retire and rebuild. Treating it as absent
        # books a second hold after every create which used one.
        plan = sf_claim._plan_holds(
            [_shape()], [_hold(instance_uuid='22222222-2222-2222-2222-'
                                             '222222222222')])
        self.assertEqual([], plan['release'])
        self.assertEqual([], plan['book'])

    def test_a_displaced_hold_is_released_and_rebooked(self):
        # Booked on no node, so it defends nothing, and the server never
        # re-books it. It still counts against the claim's limits, so it
        # has to go back before its replacement can be booked.
        plan = sf_claim._plan_holds(
            [_shape()],
            [_hold(uuid='gone', node_uuid='',
                   displaced_from='44444444-4444-4444-4444-444444444444')])
        self.assertEqual(['gone'], [h['uuid'] for h in plan['release']])
        self.assertEqual(
            [{'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 1}],
            plan['book'])

    def test_a_displaced_hold_beside_a_standing_one_books_only_its_slot(self):
        plan = sf_claim._plan_holds(
            [_shape(count=2)],
            [_hold(uuid='here'), _hold(uuid='gone', node_uuid='')])
        self.assertEqual(['gone'], [h['uuid'] for h in plan['release']])
        self.assertEqual(
            [{'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 1}],
            plan['book'])

    def test_an_empty_list_releases_everything(self):
        plan = sf_claim._plan_holds([], [_hold(uuid='a'), _hold(uuid='b')])
        self.assertEqual(['a', 'b'],
                         sorted(h['uuid'] for h in plan['release']))
        self.assertEqual([], plan['book'])

    def test_an_empty_list_against_no_holds_is_no_change(self):
        plan = sf_claim._plan_holds([], [])
        self.assertEqual([], plan['release'])
        self.assertEqual([], plan['book'])


class SfClaimPresentTestCase(base.ShakenFistTestCase):
    def _present(self, client, module):
        try:
            sf_claim._ensure_present(client, module, [])
        except ModuleExited as e:
            return e.result
        self.fail('the module did not exit')

    def _present_failure(self, client, module):
        try:
            sf_claim._ensure_present(client, module, [])
        except ModuleFailed as e:
            return e.result
        self.fail('the module did not fail')

    def test_creates_when_the_namespace_holds_nothing(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = []
        client.create_namespace_claim.return_value = _claim()

        result = self._present(client, FakeModule())
        self.assertTrue(result['changed'])
        # By keyword, because the SDK is in another repository and these
        # are four mutually type-compatible integers.
        client.create_namespace_claim.assert_called_once_with(
            'static-runners', limit_cpus=32, limit_memory_mb=65536,
            limit_disk_gb=1200, expires_in_seconds=2592000)
        client.delete_namespace_claim.assert_not_called()

    def test_a_lapsed_claim_is_replaced_and_reaped_afterwards(self):
        # The server refuses to re-date an inactive claim, so the module
        # replaces it. The create must happen before the delete: a capacity
        # refusal then leaves the namespace exactly as it was found.
        client = mock.MagicMock()
        calls = []
        client.get_namespace_claims.return_value = [
            _claim(uuid='old', coverage_state='expired')]
        client.create_namespace_claim.side_effect = (
            lambda *a, **kw: calls.append('create') or _claim())
        client.delete_namespace_claim.side_effect = (
            lambda *a, **kw: calls.append('delete'))

        result = self._present(client, FakeModule())
        self.assertTrue(result['changed'])
        self.assertEqual(['create', 'delete'], calls)
        client.delete_namespace_claim.assert_called_once_with(
            'static-runners', 'old')

    def test_a_lapsed_claim_is_not_reaped_when_the_create_is_refused(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='old', coverage_state='expired')]
        client.create_namespace_claim.side_effect = (
            FakeInsufficientResourcesException(
                'no capacity', 'POST', '/claims', 507, 'detail'))

        result = self._present_failure(client, FakeModule())
        self.assertEqual(507, result['refusal']['status_code'])
        self.assertEqual('detail', result['refusal']['text'])
        client.delete_namespace_claim.assert_not_called()

    def test_a_redate_which_moves_the_expiry_is_a_change(self):
        # The idempotence contract: a re-date alone reports changed, because
        # the claim now holds cluster capacity for longer than it did. The
        # test is made against the server's own before and after expiry, so
        # the control node's clock is never compared to the cluster's.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.update_namespace_claim.return_value = _claim(expires_at=2000.0)

        result = self._present(client, FakeModule())
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            expires_in_seconds=2592000)

    def test_a_redate_which_moves_nothing_is_not_a_change(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.update_namespace_claim.return_value = _claim(expires_at=1000.0)

        result = self._present(client, FakeModule())
        self.assertFalse(result['changed'])

    def test_a_differing_limit_is_a_change_and_is_the_only_field_sent(self):
        # Only the dimensions which actually differ are named in the field
        # mask, so an unchanged dimension cannot race a resize somebody else
        # is making. The expiry is always named.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.update_namespace_claim.return_value = _claim(
            expires_at=1000.0, limit_cpus=40)

        result = self._present(client, FakeModule(limit_cpus=40))
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            expires_in_seconds=2592000, limit_cpus=40)

    def test_check_mode_writes_nothing(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim()]

        result = self._present(client, FakeModule(check_mode=True))
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_not_called()
        client.create_namespace_claim.assert_not_called()

    def test_check_mode_creates_nothing(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = []

        result = self._present(client, FakeModule(check_mode=True))
        self.assertTrue(result['changed'])
        client.create_namespace_claim.assert_not_called()

    def test_a_capacity_refusal_on_a_grow_is_reported_as_a_refusal(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim()]
        client.update_namespace_claim.side_effect = (
            FakeInsufficientResourcesException(
                'no capacity', 'PUT', '/claims/x', 507, 'detail'))

        result = self._present_failure(client, FakeModule(limit_cpus=40))
        self.assertEqual(507, result['refusal']['status_code'])

    def test_a_missing_namespace_fails_clearly(self):
        client = mock.MagicMock()
        client.get_namespace_claims.side_effect = (
            FakeResourceNotFoundException(
                'not found', 'GET', '/claims', 404, ''))

        result = self._present_failure(client, FakeModule())
        self.assertIn('does not exist', result['msg'])

    def test_a_transient_listing_failure_is_reported_as_a_refusal(self):
        # A 503 means the cluster capacity accounting is not ready yet, or
        # the row was contended. The play needs the status code to know it
        # is worth retrying, so it does not arrive as a bare traceback.
        client = mock.MagicMock()
        client.get_namespace_claims.side_effect = FakeAPIException(
            'not ready', 'GET', '/claims', 503, 'retry')

        result = self._present_failure(client, FakeModule())
        self.assertEqual(503, result['refusal']['status_code'])


class SfClaimAbsentTestCase(base.ShakenFistTestCase):
    def _absent(self, client, module):
        try:
            sf_claim._ensure_absent(client, module, [])
        except ModuleExited as e:
            return e.result
        self.fail('the module did not exit')

    def test_no_claims_is_no_change(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = []

        result = self._absent(client, FakeModule(state='absent'))
        self.assertFalse(result['changed'])
        client.delete_namespace_claim.assert_not_called()

    def test_a_missing_namespace_is_no_change(self):
        client = mock.MagicMock()
        client.get_namespace_claims.side_effect = (
            FakeResourceNotFoundException(
                'not found', 'GET', '/claims', 404, ''))

        result = self._absent(client, FakeModule(state='absent'))
        self.assertFalse(result['changed'])

    def test_every_claim_is_deleted(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='a'), _claim(uuid='b', coverage_state='expired')]

        result = self._absent(client, FakeModule(state='absent'))
        self.assertTrue(result['changed'])
        self.assertEqual(
            [mock.call('static-runners', 'a'),
             mock.call('static-runners', 'b')],
            client.delete_namespace_claim.call_args_list)

    def test_check_mode_deletes_nothing(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim()]

        result = self._absent(client, FakeModule(state='absent', check_mode=True))
        self.assertTrue(result['changed'])
        client.delete_namespace_claim.assert_not_called()

    def test_a_transient_listing_failure_is_reported_as_a_refusal(self):
        client = mock.MagicMock()
        client.get_namespace_claims.side_effect = FakeAPIException(
            'not ready', 'GET', '/claims', 503, 'retry')

        try:
            sf_claim._ensure_absent(client, FakeModule(state='absent'), [])
        except ModuleFailed as e:
            self.assertEqual(503, e.result['refusal']['status_code'])
        else:
            self.fail('the module did not fail')

    def test_a_claim_which_vanished_is_not_an_error(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(uuid='a')]
        client.delete_namespace_claim.side_effect = (
            FakeResourceNotFoundException(
                'not found', 'DELETE', '/claims/a', 404, ''))

        result = self._absent(client, FakeModule(state='absent'))
        self.assertTrue(result['changed'])


class SfClaimReapingTestCase(base.ShakenFistTestCase):
    """Lapsed rows are reaped on both paths, and reaping is not a change."""

    def _present(self, client, module):
        try:
            sf_claim._ensure_present(client, module, [])
        except ModuleExited as e:
            return e.result
        self.fail('the module did not exit')

    def _present_failure(self, client, module):
        try:
            sf_claim._ensure_present(client, module, [])
        except ModuleFailed as e:
            return e.result
        self.fail('the module did not fail')

    def test_lapsed_rows_beside_an_active_claim_are_reaped(self):
        # Without this the rows accumulate forever: the server has no soft
        # delete and no sweep which removes them.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='a'), _claim(uuid='old', coverage_state='expired')]
        client.update_namespace_claim.return_value = _claim(
            uuid='a', expires_at=2000.0)

        result = self._present(client, FakeModule())
        self.assertTrue(result['changed'])
        client.delete_namespace_claim.assert_called_once_with(
            'static-runners', 'old')

    def test_reaping_alone_is_not_a_change(self):
        # An expired claim holds no cluster capacity and no admission
        # decision depends on it, so removing the row alters nothing an
        # operator can observe about the namespace's coverage.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='a', expires_at=1000.0),
            _claim(uuid='old', coverage_state='expired')]
        client.update_namespace_claim.return_value = _claim(
            uuid='a', expires_at=1000.0)

        result = self._present(client, FakeModule())
        self.assertFalse(result['changed'])
        client.delete_namespace_claim.assert_called_once_with(
            'static-runners', 'old')

    def test_check_mode_reaps_nothing(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='a'), _claim(uuid='old', coverage_state='expired')]

        self._present(client, FakeModule(check_mode=True))
        client.delete_namespace_claim.assert_not_called()

    def test_a_failed_reap_after_a_create_still_reports_the_new_claim(self):
        # The create half succeeded, and a failure which hides it leaves the
        # play with no claim details for a claim which now exists.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='old', coverage_state='expired')]
        client.create_namespace_claim.return_value = _claim(uuid='new')
        client.delete_namespace_claim.side_effect = FakeAPIException(
            'boom', 'DELETE', '/claims/old', 500, 'detail')

        result = self._present_failure(client, FakeModule())
        self.assertEqual('new', result['meta']['uuid'])
        self.assertEqual(500, result['refusal']['status_code'])

    def test_a_failed_reap_after_a_redate_still_reports_the_claim(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='a'), _claim(uuid='old', coverage_state='expired')]
        client.update_namespace_claim.return_value = _claim(
            uuid='a', expires_at=2000.0)
        client.delete_namespace_claim.side_effect = FakeAPIException(
            'boom', 'DELETE', '/claims/old', 500, 'detail')

        result = self._present_failure(client, FakeModule())
        self.assertEqual('a', result['meta']['uuid'])
        self.assertEqual(2000.0, result['meta']['expires_at'])

    def test_a_reap_failure_on_absent_reports_no_claim(self):
        # state: absent wrote no claim, so there is nothing to hand back.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(uuid='a')]
        client.delete_namespace_claim.side_effect = FakeAPIException(
            'boom', 'DELETE', '/claims/a', 500, 'detail')

        try:
            sf_claim._ensure_absent(client, FakeModule(state='absent'), [])
        except ModuleFailed as e:
            self.assertIsNone(e.result['meta'])
        else:
            self.fail('the module did not fail')


class SfClaimRenewalWindowTestCase(base.ShakenFistTestCase):
    """renew_within_seconds, the opt in which makes repeat runs converge."""

    def _present(self, client, module, now=0.0):
        with mock.patch.object(sf_claim.time, 'time', return_value=now):
            try:
                sf_claim._ensure_present(client, module, [])
            except ModuleExited as e:
                return e.result
        self.fail('the module did not exit')

    def test_without_a_window_every_run_redates(self):
        # The default, and D10's "four chances to re-date before a lapse".
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.update_namespace_claim.return_value = _claim(expires_at=2000.0)

        result = self._present(client, FakeModule(), now=100.0)
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_called_once()

    def test_a_claim_outside_the_window_is_left_alone(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]

        result = self._present(
            client, FakeModule(renew_within_seconds=100), now=100.0)
        self.assertFalse(result['changed'])
        self.assertEqual('11111111-1111-1111-1111-111111111111',
                         result['meta']['uuid'])
        client.update_namespace_claim.assert_not_called()

    def test_a_claim_inside_the_window_is_redated(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.update_namespace_claim.return_value = _claim(expires_at=3592000.0)

        result = self._present(
            client, FakeModule(renew_within_seconds=100), now=950.0)
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            expires_in_seconds=2592000)

    def test_check_mode_converges_when_a_window_is_set(self):
        # The point of the option: --check on an already correct claim
        # reports no change rather than a change it cannot know about.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]

        result = self._present(
            client, FakeModule(renew_within_seconds=100, check_mode=True),
            now=100.0)
        self.assertFalse(result['changed'])
        client.update_namespace_claim.assert_not_called()

    def test_a_resize_is_made_even_outside_the_window(self):
        # The window governs the re-date, not the limits. A resize is an
        # instruction and is carried out whenever it differs.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.update_namespace_claim.return_value = _claim(
            expires_at=1000.0, limit_cpus=40)

        result = self._present(
            client, FakeModule(renew_within_seconds=100, limit_cpus=40),
            now=100.0)
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            expires_in_seconds=2592000, limit_cpus=40)

    def test_a_claim_with_no_expiry_is_redated(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=None)]
        client.update_namespace_claim.return_value = _claim(expires_at=2000.0)

        result = self._present(
            client, FakeModule(renew_within_seconds=100), now=100.0)
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_called_once()

    def test_lapsed_rows_are_still_reaped_when_nothing_is_written(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [
            _claim(uuid='a', expires_at=1000.0),
            _claim(uuid='old', coverage_state='expired')]

        result = self._present(
            client, FakeModule(renew_within_seconds=100), now=100.0)
        self.assertFalse(result['changed'])
        client.update_namespace_claim.assert_not_called()
        client.delete_namespace_claim.assert_called_once_with(
            'static-runners', 'old')


class SfClaimConflictTestCase(base.ShakenFistTestCase):
    def test_a_409_names_the_two_things_it_can_mean(self):
        # The server answers 409 for a shrink below current usage and for a
        # claim which is no longer active. Both are the caller's to fix, so
        # the message says which they are rather than reporting a bare
        # failure with the body attached.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim()]
        client.update_namespace_claim.side_effect = (
            FakeResourceStateConflictException(
                'a claim cannot be shrunk below what it is already using',
                'PUT', '/claims/x', 409, 'detail'))

        try:
            sf_claim._ensure_present(client, FakeModule(limit_cpus=1), [])
        except ModuleFailed as e:
            self.assertIn('shrunk below what it is already using', e.result['msg'])
            self.assertIn('no longer active', e.result['msg'])
            self.assertEqual(409, e.result['refusal']['status_code'])
        else:
            self.fail('the module did not fail')


class SfClaimHoldsTestCase(base.ShakenFistTestCase):
    """shapes:, end to end through _ensure_present().

    The idempotent cases set renew_within_seconds and hold the clock still,
    because a run which re-dates reports changed whatever the holds did, and
    what is being asserted here is that the holds alone report nothing.
    """

    def _present(self, client, module, now=100.0):
        with mock.patch.object(sf_claim.time, 'time', return_value=now):
            try:
                sf_claim._ensure_present(client, module, [])
            except ModuleExited as e:
                return e.result
        self.fail('the module did not exit')

    def _present_failure(self, client, module, now=100.0):
        with mock.patch.object(sf_claim.time, 'time', return_value=now):
            try:
                sf_claim._ensure_present(client, module, [])
            except ModuleFailed as e:
                return e.result
        self.fail('the module did not fail')

    @staticmethod
    def _converging_client(holds):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = [_claim(expires_at=1000.0)]
        client.get_namespace_claim_holds.return_value = holds
        return client

    def test_absent_shapes_leave_the_holds_alone(self):
        # The omitted-versus-empty distinction, and the asymmetry it is
        # there for: a play which never mentioned shapes must not destroy
        # booked capacity. The holds are not even read.
        client = self._converging_client([_hold(uuid='a')])

        result = self._present(
            client, FakeModule(renew_within_seconds=100))
        self.assertFalse(result['changed'])
        client.get_namespace_claim_holds.assert_not_called()
        client.book_namespace_claim_holds.assert_not_called()
        client.release_namespace_claim_hold.assert_not_called()

    def test_the_same_shape_twice_reports_unchanged(self):
        client = self._converging_client([_hold(uuid='a'), _hold(uuid='b')])

        result = self._present(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape(count=2)]))
        self.assertFalse(result['changed'])
        client.book_namespace_claim_holds.assert_not_called()
        client.release_namespace_claim_hold.assert_not_called()

    def test_a_reordered_response_reports_unchanged(self):
        client = self._converging_client([
            _hold(uuid='b', cpus=2, memory_mb=4096, disk_gb=50),
            _hold(uuid='a', cpus=4, memory_mb=8192, disk_gb=200)])

        result = self._present(client, FakeModule(
            renew_within_seconds=100,
            shapes=[_shape(cpus=4, memory=8192, disk=200),
                    _shape(cpus=2, memory=4096, disk=50)]))
        self.assertFalse(result['changed'])
        client.book_namespace_claim_holds.assert_not_called()
        client.release_namespace_claim_hold.assert_not_called()

    def test_an_empty_list_releases_every_hold(self):
        client = self._converging_client([_hold(uuid='a'), _hold(uuid='b')])

        result = self._present(client, FakeModule(
            renew_within_seconds=100, shapes=[]))
        self.assertTrue(result['changed'])
        self.assertEqual(
            [mock.call('static-runners',
                       '11111111-1111-1111-1111-111111111111', 'a'),
             mock.call('static-runners',
                       '11111111-1111-1111-1111-111111111111', 'b')],
            client.release_namespace_claim_hold.call_args_list)
        client.book_namespace_claim_holds.assert_not_called()

    def test_a_difference_books_exactly_the_deficit(self):
        client = self._converging_client([_hold(uuid='a')])

        result = self._present(client, FakeModule(
            renew_within_seconds=100,
            shapes=[_shape(count=3), _shape(cpus=1, memory=512, disk=0)]))
        self.assertTrue(result['changed'])
        client.book_namespace_claim_holds.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            [{'cpus': 1, 'memory': 512, 'disk': 0, 'count': 1},
             {'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 2}])
        client.release_namespace_claim_hold.assert_not_called()

    def test_a_displaced_hold_is_given_back_before_its_replacement(self):
        # The order is load bearing: a displaced hold still counts against
        # the claim's limits, so booking its replacement first asks the
        # claim for room it is already owed.
        calls = []
        client = self._converging_client([_hold(uuid='gone', node_uuid='')])
        client.release_namespace_claim_hold.side_effect = (
            lambda *a, **kw: calls.append('release'))
        client.book_namespace_claim_holds.side_effect = (
            lambda *a, **kw: calls.append('book') or [_hold()])

        result = self._present(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape()]))
        self.assertTrue(result['changed'])
        self.assertEqual(['release', 'book'], calls)

    def test_check_mode_writes_no_holds(self):
        client = self._converging_client([])

        result = self._present(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape()], check_mode=True))
        self.assertTrue(result['changed'])
        client.book_namespace_claim_holds.assert_not_called()
        client.release_namespace_claim_hold.assert_not_called()
        client.update_namespace_claim.assert_not_called()

    def test_holds_are_reconciled_without_redating_the_claim(self):
        # A hold difference is a change the module makes, and it does not
        # drag a re-date along with it: the play asked for a renewal window
        # and the claim is still outside it.
        client = self._converging_client([])

        result = self._present(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape()]))
        self.assertTrue(result['changed'])
        client.update_namespace_claim.assert_not_called()
        client.book_namespace_claim_holds.assert_called_once()

    def test_the_claim_is_written_before_the_holds_are_booked(self):
        # A booking draws on the limits a grow may have just raised.
        calls = []
        client = self._converging_client([])
        client.update_namespace_claim.side_effect = (
            lambda *a, **kw: calls.append('update') or _claim(limit_cpus=40))
        client.book_namespace_claim_holds.side_effect = (
            lambda *a, **kw: calls.append('book') or [_hold()])

        result = self._present(client, FakeModule(
            limit_cpus=40, shapes=[_shape()]))
        self.assertTrue(result['changed'])
        self.assertEqual(['update', 'book'], calls)

    def test_a_shrink_replans_against_the_holds_it_left(self):
        # The server answers a shrink below the claim's holds by releasing
        # the newest of them, here 'c' and 'b'. A plan read before the
        # write would release 'b' (already gone) and book nothing, finishing
        # without the two vCPU hold shapes asks for.
        client = self._converging_client(None)
        client.get_namespace_claim_holds.side_effect = [
            [_hold(uuid='a', created_at=1000.0),
             _hold(uuid='b', created_at=1001.0),
             _hold(uuid='c', cpus=2, memory_mb=4096, created_at=1002.0)],
            [_hold(uuid='a', created_at=1000.0)],
        ]
        client.update_namespace_claim.return_value = _claim(
            limit_cpus=6, expires_at=2000.0)
        client.book_namespace_claim_holds.return_value = [
            _hold(cpus=2, memory_mb=4096)]

        result = self._present(client, FakeModule(
            limit_cpus=6, shapes=[_shape(), _shape(cpus=2, memory=4096)]))
        self.assertTrue(result['changed'])
        self.assertEqual(2, client.get_namespace_claim_holds.call_count)
        client.release_namespace_claim_hold.assert_not_called()
        client.book_namespace_claim_holds.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            [{'cpus': 2, 'memory': 4096, 'disk': 200, 'count': 1}])

    def test_a_grow_does_not_read_the_holds_twice(self):
        client = self._converging_client([_hold(uuid='a')])
        client.update_namespace_claim.return_value = _claim(
            limit_cpus=40, expires_at=2000.0)

        result = self._present(client, FakeModule(
            limit_cpus=40, shapes=[_shape()]))
        self.assertTrue(result['changed'])
        self.assertEqual(1, client.get_namespace_claim_holds.call_count)

    def test_a_created_claim_has_its_shapes_booked(self):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = []
        client.create_namespace_claim.return_value = _claim()
        client.get_namespace_claim_holds.return_value = []

        result = self._present(client, FakeModule(shapes=[_shape(count=2)]))
        self.assertTrue(result['changed'])
        client.book_namespace_claim_holds.assert_called_once_with(
            'static-runners', '11111111-1111-1111-1111-111111111111',
            [{'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 2}])

    def test_a_refused_booking_still_reports_the_claim_it_wrote(self):
        # The claim exists now, and a failure which hides it leaves the
        # play with no details for a claim it has to clean up or retry.
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = []
        client.create_namespace_claim.return_value = _claim(uuid='new')
        client.get_namespace_claim_holds.return_value = []
        client.book_namespace_claim_holds.side_effect = (
            FakeInsufficientResourcesException(
                'no room', 'POST', '/holds', 507, 'detail'))

        result = self._present_failure(client, FakeModule(shapes=[_shape()]))
        self.assertEqual(507, result['refusal']['status_code'])
        self.assertEqual('new', result['meta']['uuid'])
        self.assertIn('refused to book room', result['msg'])

    def test_a_booking_against_a_lapsed_claim_says_which_it_is(self):
        client = self._converging_client([])
        client.book_namespace_claim_holds.side_effect = (
            FakeResourceStateConflictException(
                'not active', 'POST', '/holds', 409, 'detail'))

        result = self._present_failure(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape()]))
        self.assertEqual(409, result['refusal']['status_code'])
        self.assertIn('no longer active', result['msg'])

    def test_a_hold_which_vanished_is_not_an_error(self):
        # A repeat release reads as a missing hold, as a repeat delete does
        # everywhere in this API, and the room is back either way.
        client = self._converging_client([_hold(uuid='a')])
        client.release_namespace_claim_hold.side_effect = (
            FakeResourceNotFoundException(
                'not found', 'DELETE', '/holds/a', 404, ''))

        result = self._present(client, FakeModule(
            renew_within_seconds=100, shapes=[]))
        self.assertTrue(result['changed'])

    def test_a_transient_hold_listing_failure_is_reported_as_a_refusal(self):
        client = self._converging_client([])
        client.get_namespace_claim_holds.side_effect = FakeAPIException(
            'not ready', 'GET', '/holds', 503, 'retry')

        result = self._present_failure(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape()]))
        self.assertEqual(503, result['refusal']['status_code'])


class SfClaimOlderClusterTestCase(base.ShakenFistTestCase):
    """A current client against a cluster without claim-shape-holds.

    Issue 5393. The client carries the hold verbs, so _require_claim_verbs()
    passes, and then every one of them raises IncapableException before any
    request is sent. That exception is not an APIException, so the module's
    refusal handling never saw it and the task ended in a Python traceback,
    throwing away the log of what the run had already done.
    """

    def _present_failure(self, client, module, now=100.0):
        with mock.patch.object(sf_claim.time, 'time', return_value=now):
            try:
                sf_claim._ensure_present(client, module, [])
            except ModuleFailed as e:
                return e.result
        self.fail('the module did not fail')

    @staticmethod
    def _client_without_holds(claims=None, holds=None):
        client = mock.MagicMock()
        client.get_namespace_claims.return_value = (
            [_claim(expires_at=1000.0)] if claims is None else claims)
        client.get_namespace_claim_holds.return_value = holds or []
        incapable = FakeIncapableException(
            'The API server version you are talking to does not support '
            'capacity claim shape holds.')
        for verb in ('get_namespace_claim_holds', 'book_namespace_claim_holds',
                     'release_namespace_claim_hold'):
            getattr(client, verb).side_effect = incapable
        return client

    def test_the_listing_names_the_capability_and_keeps_the_log(self):
        # A limit differs, so the run has something to say before it reads
        # the holds, which is what the log assertion below is for.
        client = self._client_without_holds()

        result = self._present_failure(client, FakeModule(
            renew_within_seconds=100, limit_cpus=64, shapes=[_shape()]))
        self.assertIn('claim-shape-holds', result['msg'])
        self.assertIn('Upgrade the cluster', result['msg'])
        # The client's own sentence, so the operator is told which verb
        # could not be answered and not only that something could not.
        self.assertIn('does not support capacity claim shape holds',
                      result['msg'])
        # The accumulated log is what the traceback used to lose.
        self.assertIn('Claim 11111111-1111-1111-1111-111111111111 limits '
                      'differ', '\n'.join(result['log']))
        # No reply arrived, so there is no status code to invent: a play
        # which rescues on refusal.status_code must not read one here.
        self.assertNotIn('refusal', result)

    def test_nothing_is_written_when_the_claim_is_already_there(self):
        # The holds are read before the claim is touched, so a run against
        # an older cluster leaves the namespace exactly as it found it --
        # even one which had a resize to write.
        client = self._client_without_holds()

        self._present_failure(client, FakeModule(
            renew_within_seconds=100, limit_cpus=64, shapes=[_shape()]))
        client.update_namespace_claim.assert_not_called()
        client.delete_namespace_claim.assert_not_called()

    def test_a_create_hands_back_the_claim_it_wrote(self):
        # The create path books after it creates, so this failure happens
        # with a claim already written. meta carries it, as it does for an
        # API refusal in the same place.
        client = self._client_without_holds(claims=[])
        client.create_namespace_claim.return_value = _claim()

        result = self._present_failure(client, FakeModule(
            shapes=[_shape()]))
        self.assertIn('claim-shape-holds', result['msg'])
        self.assertEqual('11111111-1111-1111-1111-111111111111',
                         result['meta']['uuid'])

    def test_a_release_names_the_capability(self):
        # The guard sits at each verb rather than only at the listing it
        # happens to sit behind today. Reached by letting the listing
        # answer and failing the release.
        client = self._client_without_holds(holds=[_hold(uuid='a')])
        client.get_namespace_claim_holds.side_effect = None

        result = self._present_failure(client, FakeModule(
            renew_within_seconds=100, shapes=[]))
        self.assertIn('claim-shape-holds', result['msg'])
        self.assertIn('shape hold a cannot be released', result['msg'])

    def test_a_booking_names_the_capability(self):
        client = self._client_without_holds()
        client.get_namespace_claim_holds.side_effect = None

        result = self._present_failure(client, FakeModule(
            renew_within_seconds=100, shapes=[_shape()]))
        self.assertIn('claim-shape-holds', result['msg'])
        self.assertIn('no room can be booked inside claim', result['msg'])

    def test_a_play_which_manages_no_holds_still_runs(self):
        # The whole point of the capability being per-verb: a claim is not
        # a hold, so a play which never mentioned shapes converges against
        # a cluster which cannot book one.
        client = self._client_without_holds()

        with mock.patch.object(sf_claim.time, 'time', return_value=100.0):
            try:
                sf_claim._ensure_present(
                    client, FakeModule(renew_within_seconds=100,
                                       limit_cpus=32), [])
            except ModuleExited as e:
                result = e.result
            else:
                self.fail('the module did not exit')

        self.assertFalse(result['changed'])
        client.get_namespace_claim_holds.assert_not_called()


class SfClaimClientVerbsTestCase(base.ShakenFistTestCase):
    """A client without the verbs fails with advice, not an AttributeError."""

    class OldClient:
        def get_namespace_claims(self, namespace):
            ...

    class ClaimOnlyClient(OldClient):
        """A client with the claim verbs and none of the hold verbs."""

        def create_namespace_claim(self, namespace, **kwargs):
            ...

        def update_namespace_claim(self, namespace, claim_uuid, **kwargs):
            ...

        def delete_namespace_claim(self, namespace, claim_uuid):
            ...

    class NewClient(ClaimOnlyClient):
        def get_namespace_claim_holds(self, namespace, claim_ref):
            ...

        def book_namespace_claim_holds(self, namespace, claim_ref, shapes):
            ...

        def release_namespace_claim_hold(self, namespace, claim_ref,
                                         hold_ref):
            ...

    def test_a_client_without_the_verbs_fails_with_advice(self):
        try:
            sf_claim._require_claim_verbs(self.OldClient(), FakeModule(), [])
        except ModuleFailed as e:
            self.assertIn('create_namespace_claim', e.result['msg'])
            self.assertIn('pip install git+https://github.com/shakenfist/'
                          'client-python@develop', e.result['msg'])
        else:
            self.fail('the module did not fail')

    def test_a_client_without_the_hold_verbs_names_them(self):
        # The hold verbs are newer than the claim verbs, so a client can
        # have one set and not the other. requirements.txt cannot enforce
        # a client version -- ansible-galaxy does not read it -- so this
        # probe is the only thing between the operator and an
        # AttributeError traceback naming an attribute they cannot act on.
        try:
            sf_claim._require_claim_verbs(
                self.ClaimOnlyClient(), FakeModule(shapes=[]), [])
        except ModuleFailed as e:
            self.assertIn('get_namespace_claim_holds', e.result['msg'])
            self.assertIn('book_namespace_claim_holds', e.result['msg'])
            self.assertIn('release_namespace_claim_hold', e.result['msg'])
            self.assertNotIn('create_namespace_claim', e.result['msg'])
        else:
            self.fail('the module did not fail')

    def test_a_claim_only_client_runs_a_play_which_manages_no_holds(self):
        # The released client carries the claim verbs and not the hold
        # verbs, and a play which never mentions shapes must still run on
        # it, as must a delete, which ignores shapes.
        self.assertIsNone(sf_claim._require_claim_verbs(
            self.ClaimOnlyClient(), FakeModule(), []))
        self.assertIsNone(sf_claim._require_claim_verbs(
            self.ClaimOnlyClient(),
            FakeModule(state='absent', shapes=[_shape()]), []))

    def test_a_client_with_the_verbs_is_accepted(self):
        # Returns rather than failing, so this starts passing on its own
        # once a release carries the verbs.
        self.assertIsNone(
            sf_claim._require_claim_verbs(self.NewClient(), FakeModule(), []))


class SfClaimArgumentSpecTestCase(base.ShakenFistTestCase):
    """run_module()'s validation, which the decision functions do not see.

    AnsibleModule itself is not importable here, so the spec it is handed
    is asserted rather than exercised. That is the whole of what the module
    controls for required_if, which ansible enforces. The connection rule
    is checked by run_module() itself and so is exercised here.
    """

    def _run_module(self, **params):
        module = FakeModule(**params)
        client = mock.MagicMock()
        with mock.patch.object(sf_claim, 'AnsibleModule') as ansible_module, \
                mock.patch.object(sf_claim, 'make_client') as make_client, \
                mock.patch.object(sf_claim, '_ensure_present') as present, \
                mock.patch.object(sf_claim, '_ensure_absent') as absent:
            ansible_module.return_value = module
            make_client.return_value = client
            try:
                sf_claim.run_module()
                failure = None
            except ModuleFailed as e:
                failure = e.result
            return ansible_module.call_args, failure, present, absent

    def test_the_connection_triple_is_all_or_nothing(self):
        # Otherwise a partial triple is silently ignored in favour of the
        # ambient credentials, which may be a different cluster -- and this
        # module's namespace parameter names the claim target rather than
        # the identity, so a playbook written against the rest of the
        # collection lands exactly there.
        #
        # run_module() checks this itself rather than declaring it to
        # ansible as required_together. make_client() is mocked out here,
        # so a rule that only lived there would not be reached at all --
        # which is the shape of the hole that check mode used to fall
        # through. See test_ansible_make_client.py for the whole table.
        _call, failure, present, _absent = self._run_module(
            api_url='https://api.example.com')
        self.assertIn('must be supplied together', failure['msg'])
        present.assert_not_called()

        _call, failure, present, _absent = self._run_module()
        self.assertIsNone(failure)
        self.assertEqual(1, present.call_count)

    def test_a_non_positive_expiry_is_rejected(self):
        _call, failure, present, _absent = self._run_module(
            expires_in_seconds=0)
        self.assertIn('expires_in_seconds must be positive', failure['msg'])
        present.assert_not_called()

    def test_a_non_positive_renewal_window_is_rejected(self):
        # A negative window would silently mean "never renew", which is the
        # opposite of what somebody setting it wants.
        _call, failure, present, _absent = self._run_module(
            renew_within_seconds=-1)
        self.assertIn('renew_within_seconds must be positive', failure['msg'])
        present.assert_not_called()

    def test_a_shape_asked_for_zero_times_is_rejected(self):
        # The module does this arithmetic itself: a count of zero
        # contributes nothing to the comparison while reading in the play
        # like a shape somebody wanted.
        _call, failure, present, _absent = self._run_module(
            shapes=[{'cpus': 4, 'memory': 8192, 'disk': 200, 'count': 0}])
        self.assertIn('count must be at least 1', failure['msg'])
        present.assert_not_called()

    def test_shapes_are_declared_as_a_list_of_the_four_keys(self):
        call, failure, _present, _absent = self._run_module()
        self.assertIsNone(failure)
        shapes = call.kwargs['argument_spec']['shapes']
        self.assertEqual('list', shapes['type'])
        self.assertEqual('dict', shapes['elements'])
        self.assertEqual(['count', 'cpus', 'disk', 'memory'],
                         sorted(shapes['options']))
        # Not required_if for state=present, unlike the three limits: an
        # omitted shapes leaves the claim's holds alone.
        self.assertNotIn(
            'shapes',
            [name for rule in call.kwargs['required_if']
             for name in rule[2]])

    def test_the_claim_verbs_are_checked_before_anything_is_done(self):
        with mock.patch.object(sf_claim, '_require_claim_verbs') as require:
            call, _failure, present, _absent = self._run_module()
        self.assertEqual(1, require.call_count)
        self.assertEqual(1, present.call_count)
        self.assertIn('renew_within_seconds', call.kwargs['argument_spec'])
