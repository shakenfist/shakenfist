# Copyright 2026 Michael Still and contributors
"""Every state_targets value must be a collection of states.

``baseobject._state_update()`` validates a transition with
``new_value not in (self.state_targets.get(orig.value) or ())``. A value
written as a parenthesised single state with no trailing comma is a bare
``str``, so that check silently degrades to a substring test -- admitting
any state whose name is part of another -- and a value written as
``None`` raises ``TypeError`` instead of ``InvalidStateException``.

Issue 5303 found fifteen such entries, one of them on the node recovery
path where a repaired node returns from deleted to created. This module
reads the working tree, so a sixteenth fails here rather than in a
daemon: a test is what keeps this from being found a third time.
"""

import ast
import os
from unittest import mock

import testtools

from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist.baseobject import DatabaseBackedObject
from shakenfist.tests import base


# The audit reads the sources next to baseobject.py rather than the
# installed wheel, for the reasons set out in
# tests/test_error_state_reasons.py.
PACKAGE_ROOT = os.path.dirname(os.path.abspath(baseobject.__file__))

# Tests define state_targets deliberately, and the deploy tree is the CI
# harness rather than the daemons.
SKIPPED_DIRECTORIES = ['tests', 'deploy']

COLLECTION_NODES = (ast.Tuple, ast.List, ast.Set)


def _state_targets_tables(source, relative):
    """Yield (relative, line, value node, key node) for each table entry."""
    tree = ast.parse(source, filename=relative)
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for statement in node.body:
            target = None
            if isinstance(statement, ast.Assign) and statement.targets:
                target = statement.targets[0]
            elif isinstance(statement, ast.AnnAssign):
                target = statement.target
            if getattr(target, 'id', None) != 'state_targets':
                continue
            if not isinstance(statement.value, ast.Dict):
                continue
            for key, value in zip(statement.value.keys,
                                  statement.value.values):
                yield relative, value.lineno, value, key


def find_bare_state_targets(source, relative):
    """Report every state_targets value which is not a collection.

    An entry is reported as (relative path, line, key, value type), so a
    failure names the line to fix rather than just the class.
    """
    found = []
    for table_relative, line, value, key in _state_targets_tables(
            source, relative):
        if isinstance(value, COLLECTION_NODES):
            continue
        found.append((table_relative, line,
                      ast.unparse(key) if key is not None else 'None',
                      type(value).__name__))
    return found


def _python_sources():
    for dirpath, dirnames, filenames in os.walk(PACKAGE_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIPPED_DIRECTORIES]
        for filename in sorted(filenames):
            if filename.endswith('.py'):
                yield os.path.join(dirpath, filename)


def count_state_targets_tables():
    """How many state_targets entries the walk can see at all."""
    seen = 0
    for path in _python_sources():
        relative = os.path.relpath(path, PACKAGE_ROOT)
        with open(path) as f:
            seen += sum(1 for _ in _state_targets_tables(f.read(), relative))
    return seen


def find_bare_state_targets_in_tree():
    found = []
    for path in _python_sources():
        relative = os.path.relpath(path, PACKAGE_ROOT)
        with open(path) as f:
            found.extend(find_bare_state_targets(f.read(), relative))
    return found


class StateTargetsAuditTestCase(base.ShakenFistTestCase):
    def test_the_audit_reads_this_checkout(self):
        # An audit which reads nothing passes for the wrong reason.
        self.assertGreater(count_state_targets_tables(), 10)

    def test_the_audit_reports_a_bare_state(self):
        found = find_bare_state_targets(
            'class Thing:\n'
            '    state_targets = {\n'
            '        None: (STATE_INITIAL),\n'
            '        STATE_INITIAL: (STATE_CREATED,),\n'
            '    }\n',
            'thing.py')
        self.assertEqual([('thing.py', 3, 'None', 'Name')], found)

    def test_the_audit_reports_a_none_value(self):
        found = find_bare_state_targets(
            'class Thing:\n'
            '    state_targets = {\n'
            '        STATE_DELETED: None,\n'
            '    }\n',
            'thing.py')
        self.assertEqual([('thing.py', 3, 'STATE_DELETED', 'Constant')], found)

    def test_the_audit_accepts_collections(self):
        found = find_bare_state_targets(
            'class Thing:\n'
            '    state_targets = {\n'
            '        None: (STATE_INITIAL,),\n'
            '        STATE_INITIAL: [STATE_CREATED],\n'
            '        STATE_CREATED: {STATE_DELETED},\n'
            '        STATE_DELETED: (),\n'
            '    }\n',
            'thing.py')
        self.assertEqual([], found)

    def test_no_state_targets_value_is_a_bare_state(self):
        self.assertEqual([], find_bare_state_targets_in_tree())


class TerminalStateTestObject(DatabaseBackedObject):
    state_targets = {
        None: (DatabaseBackedObject.STATE_CREATED,),
        DatabaseBackedObject.STATE_CREATED: None,
    }


class MissingStateTargetsEntryTestCase(base.ShakenFistTestCase):
    """A state with no entry in the table refuses the transition.

    The table is read with ``.get(...) or ()``, so an entry which is
    missing or None is a refused transition rather than the TypeError a
    membership test against None raises.
    """

    @mock.patch('shakenfist.mariadb.set_state')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_a_none_entry_is_a_refused_transition(
            self, mock_get_state, mock_set_state):
        d = TerminalStateTestObject(
            '12345678-1234-4321-8234-123456789012', in_memory_only=True)
        d.state = DatabaseBackedObject.STATE_CREATED

        with testtools.ExpectedException(exceptions.InvalidStateException):
            d.state = DatabaseBackedObject.STATE_DELETED

        mock_get_state.assert_not_called()
        mock_set_state.assert_not_called()
