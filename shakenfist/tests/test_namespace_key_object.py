# Copyright 2019 Michael Still and contributors
#
# Unit tests for the NamespaceKey DatabaseBackedObject. The
# behaviour-preservation tests for the old JSON column implementation
# live in test_namespace_keys.py and are deliberately left alone.
import base64
import contextlib
import json
import random
from unittest import mock

import bcrypt
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

from shakenfist import exceptions
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import get_object_class
from shakenfist.constants import OBJECT_NAMES_TO_CLASSES
from shakenfist.namespace_key import NamespaceKey
from shakenfist.namespace_key import NamespaceKeys
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class NamespaceKeyTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('banana', 'key1', 'bacon')

    def _attributes(self, key):
        return self.mock_mariadb.namespace_key_attributes[str(key.uuid)]

    def _keys_named(self, name, namespace=None):
        """The stored key objects with a given name.

        Every namespace created by the fixture owns a 'key1', so a
        global count of namespace_key_objects would conflate the
        fixture's key with the one under test.
        """
        return [d for d in self.mock_mariadb.namespace_key_objects.values()
                if d.name == name
                and (namespace is None or d.namespace == namespace)]

    def _assert_no_secret_material(self, mock_add_event, attrs):
        """Assert no event carries the stored hash or the nonce.

        The needles are unwrapped with get_secret_value() deliberately,
        and this helper exists so the reason is written down once rather
        than re-derived at each call site.

        Both of the obvious spellings are broken now that these fields
        are SecretStr, and neither breaks loudly.
        ``assertNotIn(attrs.key, haystack)`` cannot fail: SecretStr
        implements no __contains__, so the containment raises
        TypeError, and testtools' Contains matcher catches TypeError
        and reports "does not contain". That is not hypothetical --
        these two tests silently stopped testing anything the moment
        the field type changed, and only a deliberate check caught it.
        ``assertNotIn(str(attrs.key), haystack)`` is worse, because it
        asserts the literal '**********' is absent, which is true of an
        event which leaked the real secret.

        ShakenFistTestCase now refuses a SecretStr operand outright, so
        the first spelling raises rather than passing. This helper
        stays because unwrapping in one place beats unwrapping at every
        call site.

        test_the_secret_guard_detects_a_real_leak() proves this helper
        still fails when a secret genuinely escapes.
        """
        for call in mock_add_event.call_args_list:
            self.assertNotIn(attrs.key.get_secret_value(), str(call))
            self.assertNotIn(attrs.nonce.get_secret_value(), str(call))


class NamespaceKeyCreationTestCase(NamespaceKeyTestCase):
    def test_new_writes_both_rows_and_is_created(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')

        self.assertEqual('banana', k.namespace)
        self.assertEqual('deploy', k.name)
        self.assertEqual(NamespaceKey.STATE_CREATED, k.state.value)

        # Both the static and the attributes row exist.
        self.assertIn(str(k.uuid), self.mock_mariadb.namespace_key_objects)
        self.assertIn(str(k.uuid), self.mock_mariadb.namespace_key_attributes)

    def test_new_hashes_exactly_as_add_key_did(self):
        # The stored value must be a base64 encoded bcrypt hash which
        # validates against the plaintext, because tokens minted before
        # this phase were checked against hashes built this way.
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')

        stored = self._attributes(k).key.get_secret_value()
        self.assertTrue(bcrypt.checkpw(
            'sekrit'.encode('utf-8'), base64.b64decode(stored)))
        self.assertFalse(bcrypt.checkpw(
            'wrong'.encode('utf-8'), base64.b64decode(stored)))

    def test_new_generates_a_nonce(self):
        with mock.patch(
                'shakenfist.namespace_key.credentials.'
                'generate_internal_secret',
                return_value='noncenonce') as mock_generate:
            k = NamespaceKey.new('banana', 'deploy', 'sekrit')

        mock_generate.assert_called_once_with()
        self.assertEqual('noncenonce', k.nonce.get_secret_value())

    def test_a_nonce_is_not_drawn_from_the_global_random_stream(self):
        """A nonce is a secret, so a seeded Mersenne Twister cannot say it.

        The nonce is what revokes an outstanding token, and publishing
        one tells a holder of captured tokens which are still live, so
        it is secret material minted from the CSPRNG rather than from
        random_id() (issue 5413). Two keys minted either side of the
        same seed must differ.
        """
        random.seed(5413)
        first = NamespaceKey.new('banana', 'deploy', 'sekrit')
        random.seed(5413)
        second = NamespaceKey.new('banana', 'release', 'sekrit')

        self.assertNotEqual(first.nonce.get_secret_value(),
                            second.nonce.get_secret_value())

    def test_new_stores_expiry_scopes_and_provenance(self):
        k = NamespaceKey.new(
            'banana', 'deploy', 'sekrit', expiry=2000.0,
            scopes=['read'], provenance={'rule': 'r1'})

        self.assertEqual(2000.0, k.expiry)
        self.assertEqual(['read'], k.scopes)
        self.assertEqual({'rule': 'r1'}, k.provenance)

    def test_new_defaults_to_no_expiry_scopes_or_provenance(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self.assertIsNone(k.expiry)
        self.assertIsNone(k.scopes)
        self.assertIsNone(k.provenance)
        self.assertFalse(k.expired())

    def test_new_with_an_existing_name_rotates_in_place(self):
        # Namespace.add_key() has always overwritten a key of the same
        # name rather than erroring, and that must keep working.
        first = NamespaceKey.new('banana', 'deploy', 'sekrit', expiry=2000.0)
        original_hash = self._attributes(first).key.get_secret_value()
        original_nonce = self._attributes(first).nonce.get_secret_value()

        second = NamespaceKey.new('banana', 'deploy', 'different')

        # Same object, new secret material...
        self.assertEqual(first.uuid, second.uuid)
        self.assertEqual(1, len(self._keys_named('deploy', 'banana')))
        self.assertNotEqual(
            original_hash, self._attributes(second).key.get_secret_value())
        self.assertNotEqual(
            original_nonce,
            self._attributes(second).nonce.get_secret_value())
        self.assertTrue(bcrypt.checkpw(
            'different'.encode('utf-8'),
            base64.b64decode(
                self._attributes(second).key.get_secret_value())))

        # ...and the whole attribute set is replaced, so the expiry the
        # first call set is gone, exactly as add_key() behaved.
        self.assertIsNone(second.expiry)

    def test_losing_the_unique_index_race_becomes_a_rotation(self):
        # Two writers can insert the same (namespace, name) at once now
        # that there is no whole-blob lock; the unique index is the
        # arbiter. The loser must not leave an orphaned attributes row
        # behind, and must still end up having rotated the key.
        winner = NamespaceKey.new('banana', 'deploy', 'sekrit')
        attributes_rows = len(self.mock_mariadb.namespace_key_attributes)

        with mock.patch.object(NamespaceKey, 'from_db_by_name',
                               side_effect=[None, winner]):
            loser = NamespaceKey.new('banana', 'deploy', 'different')

        self.assertEqual(winner.uuid, loser.uuid)
        self.assertEqual(1, len(self._keys_named('deploy', 'banana')))
        self.assertEqual(
            attributes_rows, len(self.mock_mariadb.namespace_key_attributes))
        self.assertTrue(bcrypt.checkpw(
            'different'.encode('utf-8'),
            base64.b64decode(
                self._attributes(loser).key.get_secret_value())))

    def _stored_state(self, key):
        """The state value in the store, not through a patched reader.

        The read failure tests patch the state readers, so the object's
        own state property cannot be used to assert what was written.
        """
        row = self.mock_mariadb.mariadb_states.get(
            f'{key.object_type}/{key.uuid}')
        return row['state_value'] if row else None

    def _drop_state(self, key):
        self.mock_mariadb.mariadb_states.pop(
            f'{key.object_type}/{key.uuid}', None)

    def test_rotating_a_stateless_key_heals_it(self):
        # Issue 3836: a create whose state write failed leaves a key with
        # no state row, and the retry is a rotation.
        first = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self._drop_state(first)
        self.assertIsNone(first.state.value)

        with mock.patch.object(NamespaceKey, 'add_event') as mock_add_event, \
                mock.patch('shakenfist.mariadb.set_state',
                           wraps=self.mock_mariadb._mariadb_set_state) as spy:
            second = NamespaceKey.new('banana', 'deploy', 'different')

        self.assertEqual(
            [NamespaceKey.STATE_INITIAL, NamespaceKey.STATE_CREATED],
            [c.args[2].value for c in spy.call_args_list])
        self.assertEqual(NamespaceKey.STATE_CREATED, second.state.value)
        audits = [c for c in mock_add_event.call_args_list
                  if c.args[0] == EVENT_TYPE_AUDIT]
        self.assertEqual(1, len(audits))
        self.assertIn('no state row', audits[0].args[1])

    def test_rotating_a_created_key_writes_no_state(self):
        NamespaceKey.new('banana', 'deploy', 'sekrit')
        with mock.patch.object(NamespaceKey, 'add_event') as mock_add_event, \
                mock.patch('shakenfist.mariadb.set_state') as spy:
            NamespaceKey.new('banana', 'deploy', 'different')

        spy.assert_not_called()
        self.assertEqual(
            [], [c for c in mock_add_event.call_args_list
                 if c.args[0] == EVENT_TYPE_AUDIT])

    def test_an_unreadable_state_does_not_heal_a_deleted_key(self):
        """A read failure must not read as "this key has no state row".

        from_db_by_name() applies no state filter, so a revoked key
        reaches the heal. If a failed read were taken for absence the
        heal would write initial over deleted, and the key an operator
        revoked would authenticate again with a secret this very call
        has just minted.
        """
        first = NamespaceKey.new('banana', 'deploy', 'sekrit')
        first.state = NamespaceKey.STATE_DELETED

        # What a read failure looks like from here: get_state() cannot
        # say why it has no state to offer, and get_state_checked() can.
        # The row itself is untouched and still says deleted.
        with mock.patch('shakenfist.mariadb.get_state', return_value=None), \
                mock.patch('shakenfist.mariadb.get_state_checked',
                           return_value=(False, None)), \
                mock.patch.object(NamespaceKey, 'add_event') as mock_add_event, \
                mock.patch('shakenfist.mariadb.set_state',
                           wraps=self.mock_mariadb._mariadb_set_state) as spy:
            NamespaceKey.new('banana', 'deploy', 'different')

        spy.assert_not_called()
        self.assertEqual(NamespaceKey.STATE_DELETED, self._stored_state(first))
        self.assertEqual(
            [], [c for c in mock_add_event.call_args_list
                 if c.args[0] == EVENT_TYPE_AUDIT])

    def test_a_failed_heal_write_does_not_escape_the_rotation(self):
        """The secret is already replaced, so the heal may not raise.

        rotate() runs before the heal. A heal which threw would leave
        the stored hash and nonce rotated with the caller never told
        the new secret, so the key would authenticate with a value
        nobody holds.
        """
        first = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self._drop_state(first)

        with mock.patch('shakenfist.mariadb.set_state', return_value=False):
            second = NamespaceKey.new('banana', 'deploy', 'different')

        self.assertIsNotNone(second.minted_nonce)
        self.assertEqual(self._attributes(second).nonce.get_secret_value(),
                         second.minted_nonce.get_secret_value())

    def test_a_key_left_in_initial_is_healed_the_rest_of_the_way(self):
        """A heal which wrote initial and then failed is finished later.

        Containing the writes makes this state reachable, so the heal
        has to treat initial as unfinished rather than as a state which
        means "leave this key alone".
        """
        first = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self._drop_state(first)
        first.state = NamespaceKey.STATE_INITIAL

        with mock.patch.object(NamespaceKey, 'add_event') as mock_add_event:
            second = NamespaceKey.new('banana', 'deploy', 'different')

        self.assertEqual(NamespaceKey.STATE_CREATED, second.state.value)
        # The key did have a state row, so the audit record must not
        # say it had none.
        audits = [c.args[1] for c in mock_add_event.call_args_list
                  if c.args[0] == EVENT_TYPE_AUDIT]
        self.assertEqual(
            ['rotation finished repairing a key which an earlier repair '
             'left in initial'], audits)

    def _assert_heal_failure_is_contained(self, expected, **patches):
        """Rotate a stateless key with the given mariadb calls patched.

        Asserts that the rotation still hands back the nonce it minted,
        which is the whole of what the caller cannot afford to lose,
        and whether the failure reached the catch-all. A tier outage is
        expected and gets a warning; only something nobody anticipated
        should be recorded as an exception.
        """
        first = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self._drop_state(first)

        with contextlib.ExitStack() as stack:
            for name, side_effect in patches.items():
                stack.enter_context(mock.patch(
                    f'shakenfist.mariadb.{name}', side_effect=side_effect))
            mock_ignore = stack.enter_context(mock.patch(
                'shakenfist.util.exceptions.ignore_exception'))
            second = NamespaceKey.new('banana', 'deploy', 'different')

        self.assertIsNotNone(second.minted_nonce)
        self.assertEqual(self._attributes(second).nonce.get_secret_value(),
                         second.minted_nonce.get_secret_value())
        self.assertEqual(not expected, mock_ignore.called)
        return second

    def test_an_unavailable_tier_on_the_heal_read_does_not_escape(self):
        """DatabaseUnavailable is not an RpcError, so nothing below catches it.

        The gRPC wrappers map RpcError to a return value and let
        DatabaseUnavailable through on purpose (issue 3373), which is
        the shape a tier outage takes on every sf-api worker.
        """
        self._assert_heal_failure_is_contained(
            True, get_state_checked=exceptions.DatabaseUnavailable('tier gone'))

    def test_an_unavailable_tier_on_the_heal_write_does_not_escape(self):
        second = self._assert_heal_failure_is_contained(
            True, set_state=exceptions.DatabaseUnavailable('tier gone'))
        self.assertIsNone(self._stored_state(second))

    def test_an_unexpected_heal_failure_does_not_escape(self):
        """The catch-all, not the list of expected exceptions, is the guard."""
        self._assert_heal_failure_is_contained(
            False, get_state_checked=RuntimeError('something nobody expected'))

    def test_the_race_fallback_heals_a_stateless_key(self):
        winner = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self._drop_state(winner)

        with mock.patch.object(NamespaceKey, 'from_db_by_name',
                               side_effect=[None, winner]):
            loser = NamespaceKey.new('banana', 'deploy', 'different')

        self.assertEqual(NamespaceKey.STATE_CREATED, loser.state.value)

    def test_new_records_the_nonce_it_minted(self):
        """All three paths out of new() must set minted_nonce.

        Namespace.add_key() returns this rather than re-reading the
        nonce property, so that it can promise a SecretStr rather than
        an Optional one. If it ever disagreed with what was stored, the
        token minted from a freshly created key would carry a nonce
        which does not match the key, and every request made with that
        token would 401 -- loud, but a long way from the cause.
        """
        # Path one: a genuine creation.
        created = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self.assertIsNotNone(created.minted_nonce)
        self.assertEqual(self._attributes(created).nonce.get_secret_value(),
                         created.minted_nonce.get_secret_value())

        # Path two: an existing name, so a rotation.
        rotated = NamespaceKey.new('banana', 'deploy', 'different')
        self.assertIsNotNone(rotated.minted_nonce)
        self.assertEqual(self._attributes(rotated).nonce.get_secret_value(),
                         rotated.minted_nonce.get_secret_value())
        self.assertNotEqual(created.minted_nonce.get_secret_value(),
                            rotated.minted_nonce.get_secret_value())

        # Path three: losing the unique index race, which falls back to
        # rotating the winner's key.
        with mock.patch.object(NamespaceKey, 'from_db_by_name',
                               side_effect=[None, rotated]):
            loser = NamespaceKey.new('banana', 'deploy', 'third')
        self.assertIsNotNone(loser.minted_nonce)
        self.assertEqual(self._attributes(loser).nonce.get_secret_value(),
                         loser.minted_nonce.get_secret_value())

    def test_a_key_read_from_the_database_minted_nothing(self):
        # minted_nonce is about this call, not about the key. A caller
        # which reads a key back and finds a nonce there would be
        # reading a stale value from whichever process last minted one.
        created = NamespaceKey.new('banana', 'deploy', 'sekrit')
        fetched = NamespaceKey.from_db_by_name('banana', 'deploy')

        self.assertEqual(created.uuid, fetched.uuid)
        self.assertIsNone(fetched.minted_nonce)

    def test_the_same_name_in_another_namespace_is_a_different_key(self):
        self.mock_mariadb.create_namespace('apple', 'key1', 'bacon')
        one = NamespaceKey.new('banana', 'deploy', 'sekrit')
        two = NamespaceKey.new('apple', 'deploy', 'sekrit')

        self.assertNotEqual(one.uuid, two.uuid)
        self.assertEqual(2, len(self._keys_named('deploy')))
        self.assertEqual(1, len(self._keys_named('deploy', 'banana')))
        self.assertEqual(1, len(self._keys_named('deploy', 'apple')))

    def test_creation_events_carry_no_secret_material(self):
        with mock.patch('shakenfist.eventlog.add_event') as mock_add_event:
            k = NamespaceKey.new('banana', 'deploy', 'sekrit')

        attrs = self._attributes(k)
        self.assertNotEqual(0, len(mock_add_event.call_args_list))
        self._assert_no_secret_material(mock_add_event, attrs)

    def test_the_secret_guard_detects_a_real_leak(self):
        """Prove the guard above is capable of failing.

        A test which cannot fail is not a test, and the two guards in
        this file were exactly that for the length of one edit -- see
        _assert_no_secret_material(). This deliberately leaks the hash
        and then the nonce into an event and asserts the helper objects
        to each, so that any future repair which makes the guards
        vacuous fails here instead of passing quietly.

        The expected exception is self.failureException (testtools'
        MismatchError) rather than a bare Exception, because Exception
        is satisfied by the guard *breaking* as well as by the guard
        firing: an AttributeError from a renamed field, or a typo in the
        helper, would otherwise read as proof that the guard still
        works. A test which proves another test can fail should not
        itself be able to pass for the wrong reason.
        """
        with mock.patch('shakenfist.eventlog.add_event'):
            k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        attrs = self._attributes(k)

        for leaked in [attrs.key.get_secret_value(),
                       attrs.nonce.get_secret_value()]:
            leaky = mock.MagicMock()
            leaky.call_args_list = [
                mock.call('objtype', 'uuid', 'audit', 'leaked',
                          extra={'oops': leaked})]
            self.assertRaises(
                self.failureException, self._assert_no_secret_material,
                leaky, attrs)

    def test_a_masked_secret_is_not_mistaken_for_absence(self):
        """The other half of proving the guard: the mask is not a leak.

        An event carrying the rendered form of a SecretStr contains
        '**********' and not the secret, so the guard must pass on it.
        This pins that the guard tests the real value rather than the
        mask -- if it were rewritten to compare str(attrs.key), this
        event would look like a leak and the test would fail.
        """
        with mock.patch('shakenfist.eventlog.add_event'):
            k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        attrs = self._attributes(k)

        masked = mock.MagicMock()
        masked.call_args_list = [
            mock.call('objtype', 'uuid', 'audit', 'masked',
                      extra={'key': str(attrs.key),
                             'nonce': str(attrs.nonce)})]
        self._assert_no_secret_material(masked, attrs)


class NamespaceKeyLookupTestCase(NamespaceKeyTestCase):
    def test_from_db_by_name(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        found = NamespaceKey.from_db_by_name('banana', 'deploy')

        self.assertIsNotNone(found)
        self.assertEqual(k.uuid, found.uuid)
        self.assertEqual('deploy', found.name)

    def test_from_db_by_name_is_namespace_scoped(self):
        NamespaceKey.new('banana', 'deploy', 'sekrit')
        self.assertIsNone(NamespaceKey.from_db_by_name('apple', 'deploy'))
        self.assertIsNone(NamespaceKey.from_db_by_name('banana', 'nosuch'))

    def test_from_db_by_name_uses_a_single_point_read(self):
        # Token validation does this once per request, so it must not
        # degrade into a listing plus a filter.
        NamespaceKey.new('banana', 'deploy', 'sekrit')

        with mock.patch(
                'shakenfist.mariadb.get_namespace_key_by_name',
                side_effect=self.mock_mariadb._mariadb_get_namespace_key_by_name
        ) as mock_get:
            with mock.patch('shakenfist.mariadb.find_namespace_keys') as find:
                NamespaceKey.from_db_by_name('banana', 'deploy')

        mock_get.assert_called_once_with('banana', 'deploy')
        find.assert_not_called()


class NamespaceKeyRotationTestCase(NamespaceKeyTestCase):
    def test_rotate_changes_both_hash_and_nonce(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        original_hash = self._attributes(k).key.get_secret_value()
        original_nonce = self._attributes(k).nonce.get_secret_value()

        returned_nonce = k.rotate('newsekrit')

        self.assertNotEqual(
            original_hash, self._attributes(k).key.get_secret_value())
        self.assertNotEqual(
            original_nonce, self._attributes(k).nonce.get_secret_value())
        # rotate() returns a SecretStr, matching what it stored. Compared
        # unwrapped so a mismatch reports the values rather than two
        # identical rows of asterisks.
        self.assertIsInstance(returned_nonce, SecretStr)
        self.assertEqual(
            self._attributes(k).nonce.get_secret_value(),
            returned_nonce.get_secret_value())
        self.assertTrue(bcrypt.checkpw(
            'newsekrit'.encode('utf-8'),
            base64.b64decode(
                self._attributes(k).key.get_secret_value())))

    def test_rotate_keeps_the_object_identity_and_state(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        original_uuid = k.uuid
        k.rotate('newsekrit')

        self.assertEqual(original_uuid, k.uuid)
        self.assertEqual(NamespaceKey.STATE_CREATED, k.state.value)

    def test_rotate_events_carry_no_secret_material(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')

        with mock.patch('shakenfist.eventlog.add_event') as mock_add_event:
            k.rotate('newsekrit')

        attrs = self._attributes(k)
        self.assertNotEqual(0, len(mock_add_event.call_args_list))
        self._assert_no_secret_material(mock_add_event, attrs)


class NamespaceKeyExpiryTestCase(NamespaceKeyTestCase):
    def test_expired_is_check_at_use(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit', expiry=2000.0)

        self.assertFalse(k.expired(now=1000.0))
        self.assertTrue(k.expired(now=3000.0))

        # The key is still there -- nothing removed it at expiry time.
        self.assertIn(str(k.uuid), self.mock_mariadb.namespace_key_objects)

    def test_a_key_without_an_expiry_never_expires(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self.assertFalse(k.expired(now=1e12))


class NamespaceKeyExternalViewTestCase(NamespaceKeyTestCase):
    def test_external_view_never_exposes_secrets(self):
        k = NamespaceKey.new(
            'banana', 'deploy', 'sekrit', expiry=2000.0, scopes=['read'])
        attrs = self._attributes(k)

        view = k.external_view()

        self.assertNotIn('key', view)
        self.assertNotIn('nonce', view)
        serialised = json.dumps(view, default=str)
        # Unwrapped needles, for the reasons on
        # _assert_no_secret_material(): a SecretStr needle would make
        # both of these pass whatever the view contained.
        self.assertNotIn(attrs.key.get_secret_value(), serialised)
        self.assertNotIn(attrs.nonce.get_secret_value(), serialised)

    def test_external_view_exposes_the_operator_visible_fields(self):
        k = NamespaceKey.new(
            'banana', 'deploy', 'sekrit', expiry=2000.0, scopes=['read'],
            provenance={'rule': 'r1'})

        view = k.external_view()

        self.assertEqual('banana', view['namespace'])
        self.assertEqual('deploy', view['name'])
        self.assertEqual(2000.0, view['expiry'])
        self.assertEqual(['read'], view['scopes'])
        self.assertEqual({'rule': 'r1'}, view['provenance'])
        self.assertEqual(str(k.uuid), str(view['uuid']))
        self.assertEqual(NamespaceKey.STATE_CREATED, view['state'])


class NamespaceKeyStateTestCase(NamespaceKeyTestCase):
    def test_delete_is_a_soft_delete(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        k.delete()

        self.assertEqual(NamespaceKey.STATE_DELETED, k.state.value)

        # Soft delete leaves both rows behind for the reaper.
        self.assertIn(str(k.uuid), self.mock_mariadb.namespace_key_objects)
        self.assertIn(str(k.uuid), self.mock_mariadb.namespace_key_attributes)

    def test_deleted_keys_do_not_undelete(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        k.delete()

        self.assertRaises(
            exceptions.InvalidStateException,
            setattr, k, 'state', NamespaceKey.STATE_CREATED)

    def test_illegal_transition_is_rejected(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')

        # created -> initial is not in state_targets.
        self.assertRaises(
            exceptions.InvalidStateException,
            setattr, k, 'state', NamespaceKey.STATE_INITIAL)

        # ... and neither is an error state; key operations are atomic.
        self.assertRaises(
            exceptions.InvalidStateException,
            setattr, k, 'state', NamespaceKey.STATE_ERROR)

    @mock.patch('shakenfist.mariadb.delete_object_events', return_value=None)
    def test_hard_delete_removes_both_rows(self, mock_delete_events):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        k.delete()
        k.hard_delete()

        self.assertNotIn(str(k.uuid), self.mock_mariadb.namespace_key_objects)
        self.assertNotIn(str(k.uuid), self.mock_mariadb.namespace_key_attributes)
        self.assertIsNone(NamespaceKey.from_db_by_name('banana', 'deploy'))

        # And the state row went with them, so the reaper does not keep
        # rediscovering the key.
        self.assertIsNone(
            self.mock_mariadb.mariadb_states.get(
                f'{ObjectType.NAMESPACE_KEY}/{k.uuid}'))


class NamespaceKeyZombieRepairTestCase(NamespaceKeyTestCase):
    """What the orphan reconciler writes for a key with no state row.

    Namespace.lookup_key() and keys_with_attributes() authenticate a
    key without looking at its state, so a stateless key with its
    attributes is live and must be repaired forward (issue 3836).
    """

    def test_a_key_with_attributes_is_repaired_to_created(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        self.assertEqual(NamespaceKey.STATE_CREATED,
                         NamespaceKey.zombie_repair_state(str(k.uuid)))

    def test_an_expired_key_with_attributes_is_still_created(self):
        # Expiry is the expiry sweep's job, not the reconciler's: a key
        # repaired to created is soft deleted by that sweep as normal.
        k = NamespaceKey.new('banana', 'deploy', 'sekrit', expiry=1.0)
        self.assertEqual(NamespaceKey.STATE_CREATED,
                         NamespaceKey.zombie_repair_state(str(k.uuid)))

    def test_a_key_without_attributes_is_repaired_to_deleted(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        del self.mock_mariadb.namespace_key_attributes[str(k.uuid)]
        self.assertEqual(NamespaceKey.STATE_DELETED,
                         NamespaceKey.zombie_repair_state(str(k.uuid)))

    def test_an_unreadable_key_raises_rather_than_guessing(self):
        k = NamespaceKey.new('banana', 'deploy', 'sekrit')
        with mock.patch(
                'shakenfist.mariadb.get_namespace_key_attributes',
                side_effect=exceptions.DatabaseUnavailable('tier blip')):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                NamespaceKey.zombie_repair_state, str(k.uuid))


class NamespaceKeyZombieRepairDirectReadTestCase(base.ShakenFistTestCase):
    """The same decision, through the real direct attributes reader.

    The reader used to return None on an OperationalError, which reads
    as "no attributes" and so would have repaired a live key to deleted
    on any MariaDB blip (issue 3836). A test that mocks the public
    reader cannot see that, so this one goes through the engine.
    """

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_a_mariadb_error_raises_rather_than_reading_as_absent(
            self, mock_use, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            NamespaceKey.zombie_repair_state,
            'dddd4444-dddd-4ddd-8ddd-dddddddddddd')


class NamespaceKeysIteratorTestCase(NamespaceKeyTestCase):
    def test_find_pushes_the_namespace_down_to_sql(self):
        NamespaceKey.new('banana', 'deploy', 'sekrit')

        with mock.patch(
                'shakenfist.mariadb.find_namespace_keys',
                side_effect=self.mock_mariadb._mariadb_find_namespace_keys
        ) as mock_find:
            with mock.patch(
                    'shakenfist.mariadb.get_objects_by_state') as by_state:
                names = sorted(
                    k.name for k in NamespaceKeys(namespace='banana'))

        # 'key1' is the fixture's key; the point is that no other
        # namespace's keys appear.
        self.assertEqual(['deploy', 'key1'], names)
        mock_find.assert_called_once_with('banana', include_expired=True)
        by_state.assert_not_called()

    def test_the_system_namespace_is_not_a_wildcard(self):
        # Most iterators treat namespace='system' as "everything", but
        # the system namespace owns keys of its own.
        self.mock_mariadb.create_namespace('system', 'key1', 'bacon')
        NamespaceKey.new('banana', 'deploy', 'sekrit')
        NamespaceKey.new('system', '_service_key_abcde', 'sekrit')

        names = sorted(k.name for k in NamespaceKeys(namespace='system'))

        # Only system's own keys -- banana's 'deploy' must not appear,
        # which it would if 'system' were treated as a wildcard.
        self.assertEqual(['_service_key_abcde', 'key1'], names)

    def test_expired_keys_can_be_filtered_in_sql(self):
        # An expiry of 1000.0 is comfortably in the past, so the key is
        # expired without having to fake the clock in two places.
        NamespaceKey.new('banana', 'forever', 'sekrit')
        NamespaceKey.new('banana', 'expired', 'sekrit', expiry=1000.0)

        everything = sorted(
            k.name for k in NamespaceKeys(namespace='banana'))
        current = sorted(
            k.name for k in NamespaceKeys(
                namespace='banana', include_expired=False))

        # 'key1' is the fixture's key and never expires, so it survives
        # both listings; 'expired' only survives the unfiltered one.
        self.assertEqual(['expired', 'forever', 'key1'], everything)
        self.assertEqual(['forever', 'key1'], current)

    def test_deleted_keys_are_filtered_by_state(self):
        NamespaceKey.new('banana', 'live', 'sekrit')
        doomed = NamespaceKey.new('banana', 'doomed', 'sekrit')
        doomed.delete()

        active = sorted(k.name for k in NamespaceKeys(namespace='banana'))
        self.assertEqual(['key1', 'live'], active)

        deleted = sorted(k.name for k in NamespaceKeys(
            namespace='banana', prefilter='deleted'))
        self.assertEqual(['doomed'], deleted)


class NamespaceKeyRegistrationTestCase(base.ShakenFistTestCase):
    def test_registered_for_the_standard_reaper(self):
        # per_deleted_object_checks() walks OBJECT_NAMES_TO_CLASSES to
        # find soft deleted objects to hard delete.
        self.assertIn(ObjectType.NAMESPACE_KEY, OBJECT_NAMES_TO_CLASSES)
        self.assertEqual(
            NamespaceKey, get_object_class(ObjectType.NAMESPACE_KEY))

    def test_object_type_proto_id_is_stable(self):
        self.assertEqual(29, ObjectType.NAMESPACE_KEY.proto_id)
        self.assertEqual(
            ObjectType.NAMESPACE_KEY, ObjectType.from_proto_id(29))
