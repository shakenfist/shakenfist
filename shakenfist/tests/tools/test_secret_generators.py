# Copyright 2026 Michael Still and contributors

"""A secret is minted from the CSPRNG, not from the queue id generator.

`sf_random.random_id()` is `random.choices()` over the `random` module's
global Mersenne Twister, which is not a CSPRNG: its internal state is
recoverable from enough of its output, and every draw after that is
predictable. That is fine for the thing it was written for -- a queue
entry's name, a lock id, an event uuid -- and it is not fine for a
credential.

The blob transfer token was minted from it, one draw after
`transfer_name`, which the `created transfer request` events publish
(issue 5413). So the guard is the tree's, not that one call site's:
`SecretStr` is how this project marks a value as secret-carrying, so a
`SecretStr` wrapped around a draw from the predictable stream is the
whole class of this defect, and `shakenfist.util.credentials` is where
the replacement lives.

The scan is over the abstract syntax tree rather than the text, because
the import alias differs per module -- `sf_random`, `sfrandom`,
`random` -- and a textual rule would have to know them all.
"""

import ast
import os
import shutil
import tempfile
import textwrap

from shakenfist.tests import base
from shakenfist.tests.tools import tracked_files
from shakenfist.util import credentials


# Directories git is not asked about, for the same reasons the
# credential scanner skips them.
SKIP_DIRECTORIES = {'.git', '.tox', '.eggs', '__pycache__', 'node_modules',
                    '.mypy_cache', '.pytest_cache', 'build', 'dist',
                    '.venv', 'venv', 'env', 'cover', '.stestr'}

# The draws which are not a CSPRNG. `random_id()` by name whatever it
# was imported as, and the `random` module's own functions, so that a
# hand-rolled replacement for random_id() is caught too.
PREDICTABLE_CALLS = {'random_id', 'choice', 'choices', 'getrandbits',
                     'randint', 'randrange', 'random', 'sample', 'shuffle',
                     'uniform'}

PREDICTABLE_MODULES = {'random', 'sf_random', 'sfrandom', 'util_random'}


def _called_name(node):
    """The function a Call names, as (module or None, attribute)."""
    func = node.func
    if isinstance(func, ast.Attribute):
        value = func.value
        return (value.id if isinstance(value, ast.Name) else None), func.attr
    if isinstance(func, ast.Name):
        return None, func.id
    return None, None


def _is_predictable(node):
    """Does this expression draw on the non-CSPRNG stream?"""
    if not isinstance(node, ast.Call):
        return False
    module, attr = _called_name(node)
    if attr == 'random_id':
        return True
    return module in PREDICTABLE_MODULES and attr in PREDICTABLE_CALLS


def scan_source(source):
    """Every SecretStr() in source minted from the predictable stream.

    Returns a list of line numbers. A nested call counts: wrapping the
    draw in str() or an f-string does not make it unpredictable.
    """
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        _, attr = _called_name(node)
        if attr != 'SecretStr':
            continue
        for inner in ast.walk(node):
            if inner is not node and _is_predictable(inner):
                found.append(node.lineno)
                break
    return sorted(set(found))


def scan_tree(root):
    """Every such mint under root, as (path, line number)."""
    found = []
    seen = 0
    for relative in tracked_files.tracked_files(root, SKIP_DIRECTORIES):
        if not relative.endswith('.py'):
            continue
        path = os.path.join(root, relative)
        try:
            with open(path, encoding='utf-8') as f:
                source = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        try:
            lines = scan_source(source)
        except SyntaxError:
            # A file which is deliberately not valid python for this
            # interpreter is not a place a credential is minted.
            continue
        seen += 1
        for line in lines:
            found.append((relative, line))
    return found, seen


def repository_root():
    """The top of the working tree, found from this file's location."""
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))


class SecretGeneratorTestCase(base.ShakenFistTestCase):
    def test_the_scanner_finds_a_predictable_mint(self):
        # The positive control. Without it a scanner which matched
        # nothing -- a walk which read no files, a visitor which never
        # fires -- reports a clean tree for ever.
        for source in (
                'token = SecretStr(sf_random.random_id())',
                'nonce = SecretStr(sfrandom.random_id())',
                'token = SecretStr(random_id())',
                "token = SecretStr(''.join(random.choices(ALPHABET, k=16)))",
                'token = SecretStr(str(random.getrandbits(64)))'):
            self.assertEqual(
                [1], scan_source(source),
                f'{source!r} was not reported as a predictable mint')

    def test_the_scanner_accepts_the_csprng(self):
        for source in (
                'token = SecretStr(credentials.generate_internal_secret())',
                'token = SecretStr(credentials.generate())',
                'token = SecretStr(secrets.token_hex(16))',
                "key = SecretStr(hash_secret(plaintext))"):
            self.assertEqual(
                [], scan_source(source),
                f'{source!r} was reported as a predictable mint')

    def test_an_unwrapped_draw_is_not_reported(self):
        # random_id() is the right generator for an identifier, and
        # most of its call sites mint one. Only a secret is in scope.
        self.assertEqual(
            [], scan_source('transfer_name = sf_random.random_id()'))

    def test_the_walk_finds_a_mint_in_a_nested_directory(self):
        # The control for scan_tree() rather than scan_source(): a walk
        # which descended into nothing would leave the whole-tree test
        # below passing over an empty file list.
        root = tempfile.mkdtemp(prefix='sf-secret-mint-')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        tracked_files.make_checkout(root, {
            os.path.join('shakenfist', 'util', 'thing.py'): textwrap.dedent('''
                from pydantic import SecretStr
                from shakenfist_utilities import random as sf_random

                def mint():
                    return SecretStr(sf_random.random_id())
            '''),
            os.path.join('.venv', 'lib', 'vendored.py'):
                'token = SecretStr(random_id())\n',
        })

        found, seen = scan_tree(root)
        self.assertEqual(
            [(os.path.join('shakenfist', 'util', 'thing.py'), 6)], found,
            'The walk did not report exactly the mint planted two '
            'directories down, and nothing else: either it is not '
            'descending, or it is not pruning what it claims to prune.')
        self.assertEqual(1, seen)

    def test_no_secret_in_the_tree_is_minted_predictably(self):
        found, seen = scan_tree(repository_root())
        self.assertEqual(
            [], found,
            'These secrets are minted from the non-CSPRNG global random '
            'stream. Use credentials.generate_internal_secret(), or '
            'credentials.generate() for a key secret: %s' % found)

        # The floor. A guard which silently read nothing is worse than
        # one which reports a false alarm.
        self.assertGreater(
            seen, 500,
            'The scan read %d python files, which is too few to be the '
            'whole tree.' % seen)

    def test_the_replacement_generator_is_what_the_guard_recommends(self):
        # The guard's failure message names a function, so it has to be
        # one which exists and which mints what the call sites need.
        self.assertEqual(
            credentials.INTERNAL_SECRET_LENGTH,
            len(credentials.generate_internal_secret()))
