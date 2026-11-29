# Copyright 2026 Michael Still and contributors
#
# AgentOperation.TERMINAL_STATES is copied by hand into three places
# outside this class, because each of them runs somewhere that cannot
# import the server: the functional suite, client-python and
# client-python-k3s. Only one of those three is in this repository, and
# nothing was holding it to the original -- the comment above it asks
# whoever adds a terminal state to update all three and that was the
# whole of the enforcement.
#
# The failure mode is expensive and silent. A wait which does not know
# a state is terminal does not fail; it burns its whole window on an
# operation that will never change again and then reports a timeout,
# which is exactly what adding abort to that copy was meant to stop
# (shakenfist#4982). The suite tier that notices takes an hour and a
# half.
#
# AST parsed rather than imported, because shakenfist_ci imports
# shakenfist_client, which is not installed in the unit test
# environment. test_cluster_operation_state_lists.py reads the cluster
# side's copy the same way and for the same reason.

import ast
import os

import shakenfist
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.operations.baseoperation import BaseOperation
from shakenfist.tests import base


def _assigned_tuple(path, name):
    """The literal assigned to name in path, wherever it is assigned.

    ast.walk rather than a scan of tree.body, because this one is a
    class attribute where the cluster side's is a module global.
    """
    with open(path) as f:
        tree = ast.parse(f.read())
    found = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == name:
                found = ast.literal_eval(node.value)
    return found


class AgentOperationStateListCopiesTestCase(base.ShakenFistTestCase):
    def test_the_functional_suite_copy_matches_the_server(self):
        path = os.path.join(
            os.path.dirname(shakenfist.__file__), 'deploy', 'shakenfist_ci',
            'base.py')
        found = _assigned_tuple(path, 'AGENT_OPERATION_FAILED_STATES')

        self.assertIsNotNone(
            found,
            'AGENT_OPERATION_FAILED_STATES is not assigned a literal in '
            'the suite base class any more; this test reads it without '
            'importing the module, so it has to stay one')
        self.assertEqual(
            set(AgentOperation.TERMINAL_STATES)
            - {BaseOperation.STATE_COMPLETE},
            set(found),
            'the functional suite waits on a different set of terminal '
            'states from the one the server can reach, so a wait will '
            'burn its whole window on a finished operation')

    def test_the_server_set_is_what_this_test_thinks_it_is(self):
        # Spelled out, so that a terminal state added to the server
        # fails here as well as in the comparison above. Without this
        # the two sides could be changed together and agree on
        # something wrong.
        self.assertEqual(
            {BaseOperation.STATE_COMPLETE, dbo.STATE_ERROR,
             AgentOperation.STATE_EXPIRED, BaseOperation.STATE_ABORT,
             dbo.STATE_DELETED},
            set(AgentOperation.TERMINAL_STATES))
