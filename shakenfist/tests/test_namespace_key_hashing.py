# Copyright 2019 Michael Still and contributors
#
# Unit tests for how a key secret is hashed for storage, and for the
# single comparison site /auth uses to check one.
#
# The subject is issue 5146: /auth is public and compares a presented
# secret against every live key in the named namespace, so the route's
# cost is linear in that namespace's live key count. The two minting
# routes a caller can drive append a cluster minted key per success
# rather than rotating one, so the set which grows without a ceiling is
# exactly the set bcrypt protects for nothing -- a cluster minted secret
# is roughly 190 bits of uniform randomness. These tests pin that a
# cluster minted secret is stored under a fast hash, that an operator
# chosen one is still bcrypt, and that a key written before any of this
# existed still authenticates.
import base64
import hashlib
from unittest import mock

import bcrypt

from shakenfist import namespace_key
from shakenfist.schema.namespace_key_attributes import NamespaceKeyAttributesData
from shakenfist.tests import base
from shakenfist.util import credentials


def _bcrypt_hash(secret):
    """The hash exactly as hash_secret() produced for every secret."""
    return str(base64.b64encode(
        bcrypt.hashpw(secret.encode('utf-8'), bcrypt.gensalt())), 'utf-8')


class HashSecretTestCase(base.ShakenFistTestCase):
    def test_operator_secret_is_still_bcrypt(self):
        # The hash operator chosen secrets are stored under has not
        # changed, and must not: a work factor is exactly right for a
        # secret a person picked.
        stored = namespace_key.hash_secret('a perfectly ordinary secret')
        blob = base64.b64decode(stored)

        self.assertTrue(blob.startswith(b'$2'))
        self.assertTrue(bcrypt.checkpw(
            'a perfectly ordinary secret'.encode('utf-8'), blob))

    def test_cluster_minted_secret_is_a_fast_hash(self):
        secret = credentials.generate()
        stored = namespace_key.hash_secret(secret)
        blob = base64.b64decode(stored)

        self.assertTrue(blob.startswith(namespace_key.SHA256_MARKER))
        self.assertEqual(
            namespace_key.SHA256_MARKER + hashlib.sha256(
                secret.encode('utf-8')).hexdigest().encode('utf-8'),
            blob)

    def test_cluster_minted_secret_does_not_call_bcrypt(self):
        # The point of the whole change is the work bcrypt does, so
        # assert the library is not reached rather than only that the
        # stored shape differs.
        with mock.patch('bcrypt.hashpw') as mock_hashpw:
            namespace_key.hash_secret(credentials.generate())
        mock_hashpw.assert_not_called()

    def test_a_lookalike_prefix_is_still_bcrypt(self):
        # has_prefix() is not enough -- only a secret which passes the
        # checksum was minted by credentials.generate(), and the
        # reservation makes everything else somebody's own choosing.
        stored = namespace_key.hash_secret('sfk_i-made-this-up')
        self.assertTrue(base64.b64decode(stored).startswith(b'$2'))

    def test_both_forms_fit_the_column(self):
        # The schema holds this in a VARCHAR(255). A form which did not
        # fit would fail only against real MariaDB, which unit tests do
        # not see.
        limit = NamespaceKeyAttributesData.model_fields[
            'key'].metadata[0].max_length
        for secret in (credentials.generate(), 'an operator secret'):
            self.assertLessEqual(
                len(namespace_key.hash_secret(secret)), limit, secret)

    def test_a_fresh_salt_per_operator_key_survives(self):
        first = namespace_key.hash_secret('same secret')
        second = namespace_key.hash_secret('same secret')
        self.assertNotEqual(first, second)


class SecretMatchesTestCase(base.ShakenFistTestCase):
    def test_round_trips_a_cluster_minted_secret(self):
        secret = credentials.generate()
        stored = namespace_key.hash_secret(secret)

        self.assertTrue(namespace_key.secret_matches(secret, stored))
        self.assertFalse(namespace_key.secret_matches(
            credentials.generate(), stored))
        self.assertFalse(namespace_key.secret_matches('plaintext', stored))

    def test_round_trips_an_operator_secret(self):
        stored = namespace_key.hash_secret('original')

        self.assertTrue(namespace_key.secret_matches('original', stored))
        self.assertFalse(namespace_key.secret_matches('replacement', stored))

    def test_a_legacy_bcrypt_hash_of_a_minted_secret_still_matches(self):
        # The no-backfill guarantee. Every cluster minted key which
        # existed before the fast hash did is stored as bcrypt, and
        # dispatching on the presented secret's shape rather than the
        # stored blob's would have stopped all of them authenticating.
        secret = credentials.generate()
        legacy = _bcrypt_hash(secret)

        self.assertTrue(base64.b64decode(legacy).startswith(b'$2'))
        self.assertTrue(namespace_key.secret_matches(secret, legacy))
        self.assertFalse(namespace_key.secret_matches(
            credentials.generate(), legacy))

    def test_an_operator_secret_is_never_checked_with_the_fast_hash(self):
        # Dispatch is on the stored blob, so a secret stored under
        # bcrypt is compared with bcrypt even when the presented secret
        # looks cluster minted.
        stored = namespace_key.hash_secret('chosen by a person')

        with mock.patch('bcrypt.checkpw', return_value=False) as mock_checkpw:
            namespace_key.secret_matches(credentials.generate(), stored)
        mock_checkpw.assert_called_once()

    def test_a_fast_hash_is_never_checked_with_bcrypt(self):
        secret = credentials.generate()
        stored = namespace_key.hash_secret(secret)

        with mock.patch('bcrypt.checkpw') as mock_checkpw:
            self.assertTrue(namespace_key.secret_matches(secret, stored))
        mock_checkpw.assert_not_called()

    def test_a_stored_value_which_is_not_a_hash_raises(self):
        # /auth catches ValueError and records an invalid key event, so
        # the exception type is part of this function's contract.
        self.assertRaises(
            ValueError, namespace_key.secret_matches,
            'anything', str(base64.b64encode(b'not-a-hash'), 'utf-8'))

    def test_a_truncated_fast_hash_does_not_match(self):
        secret = credentials.generate()
        blob = namespace_key.SHA256_MARKER + hashlib.sha256(
            secret.encode('utf-8')).hexdigest()[:10].encode('utf-8')
        stored = str(base64.b64encode(blob), 'utf-8')

        self.assertFalse(namespace_key.secret_matches(secret, stored))
