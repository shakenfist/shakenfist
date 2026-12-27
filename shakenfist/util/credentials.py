# The format of key secrets Shaken Fist generates for itself.
#
# The cluster mints key secrets for itself -- the federated token
# exchange, for example -- rather than only accepting operator-chosen
# ones, so the generated form has a recognisable shape:
#
#     sfk_<32 chars base62 random><6 chars base62 CRC32 checksum>
#
# following the pattern GitHub (ghp_), GitLab (glpat-), Stripe
# (sk_live_) and Slack (xoxb-) use. The prefix makes a leaked
# credential greppable in logs and repositories; the checksum lets a
# scanner reject lookalikes without calling an API, which is what makes
# scanning at volume tolerable rather than alert spam.
#
# This costs nothing cryptographically. A bearer credential is a random
# identifier, not ciphertext, so a fixed prefix is a label beside the
# random part rather than a revealed piece of it -- the entropy of the
# random body is unchanged at roughly 190 bits.
#
# The prefix is reserved: operator-supplied secrets may not start with
# it. The reservation carries two things. It makes rejecting a bad
# checksum at /auth sound rather than a guess, because /auth cannot
# know which stored key a presented secret is meant to match until it
# compares against each one. And it is what lets a secret this module
# generated be stored under a single fast hash while an operator chosen
# one keeps bcrypt, because the shape of the secret is then proof of
# where it came from. See external_api/auth.py and
# namespace_key.hash_secret().

import secrets
import zlib


PREFIX = 'sfk_'
BODY_LENGTH = 32
CHECKSUM_LENGTH = 6

# Deliberately the same alphabet GitHub uses, so that off-the-shelf
# scanner rules need only the prefix and length changed.
ALPHABET = ('ABCDEFGHIJKLMNOPQRSTUVWXYZ'
            'abcdefghijklmnopqrstuvwxyz'
            '0123456789')

TOTAL_LENGTH = len(PREFIX) + BODY_LENGTH + CHECKSUM_LENGTH


def _base62(value, width):
    """Encode an integer as fixed-width base62, most significant first."""
    out = []
    for _ in range(width):
        value, remainder = divmod(value, len(ALPHABET))
        out.append(ALPHABET[remainder])
    return ''.join(reversed(out))


def _checksum(payload):
    """The base62 CRC32 of everything preceding the checksum."""
    return _base62(zlib.crc32(payload.encode('utf-8')), CHECKSUM_LENGTH)


def generate():
    """A new cluster-minted key secret."""
    body = ''.join(secrets.choice(ALPHABET) for _ in range(BODY_LENGTH))
    payload = PREFIX + body
    return payload + _checksum(payload)


# Internal secrets: the credentials the cluster mints for its own
# machinery rather than for a caller. A blob transfer's bearer token
# and a namespace key's nonce are the two. They carry neither the
# prefix nor the checksum, because both exist so that a key secret
# which escaped into a log can be recognised, and these are never shown
# to anybody who could paste one anywhere.
#
# What they do share with generate() is where the randomness comes
# from. `secrets` draws on the operating system's CSPRNG; the `random`
# module is a Mersenne Twister whose state is recoverable from its
# output, and anything minted from it is predictable to a reader of
# enough of its other draws (issue 5413).
INTERNAL_SECRET_LENGTH = 16


def generate_internal_secret(length=INTERNAL_SECRET_LENGTH):
    """A new secret for the cluster's own machinery.

    The default length is 16 base62 characters, about 95 bits, which is
    what the transfer token and the key nonce have always been: this is
    a change of generator and not of shape.
    """
    return ''.join(secrets.choice(ALPHABET) for _ in range(length))


def has_prefix(secret):
    """Does this secret claim to be cluster-minted?

    Used to enforce the reservation at key creation, and to decide
    whether a presented secret is a candidate for early rejection.
    """
    return isinstance(secret, str) and secret.startswith(PREFIX)


def looks_valid(secret):
    """Is this a well-formed cluster-minted secret?

    False for anything that carries the prefix but does not check out
    -- wrong length, or a checksum that does not match the body. It
    says nothing about whether the secret is *current*, only that it
    was shaped by us and has not been corrupted in transit.
    """
    if not has_prefix(secret):
        return False
    if len(secret) != TOTAL_LENGTH:
        return False

    payload = secret[:-CHECKSUM_LENGTH]
    presented = secret[-CHECKSUM_LENGTH:]
    if any(c not in ALPHABET for c in secret[len(PREFIX):]):
        return False
    return secrets.compare_digest(presented, _checksum(payload))


# Key names the cluster mints for itself, which an operator may not
# claim. Shaken Fist stores a namespace's own service credential under
# 'service_key' and the per-node ones under '_service_key...', so a
# caller who could create a key by either name would be writing over
# machinery rather than adding a credential of their own.
#
# Kept here rather than in external_api/auth.py because two entry
# points need the same answer: the key endpoints, which are handed a
# name directly, and a mapping rule's key_name_prefix, which becomes
# the front of every key that rule ever mints. The rule path used to
# not ask at all, which made a rule a way around the check the key
# endpoints perform.
RESERVED_KEY_NAME = 'service_key'
RESERVED_KEY_NAME_PREFIX = '_service_key'


def is_reserved_key_name(key_name):
    """Is this a key name reserved for internally minted service keys?"""
    if not isinstance(key_name, str):
        return False
    return (key_name == RESERVED_KEY_NAME
            or key_name.startswith(RESERVED_KEY_NAME_PREFIX))
