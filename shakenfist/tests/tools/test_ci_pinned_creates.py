# Copyright 2019 Michael Still and contributors
"""A pin names a node chosen for the instances it will hold.

``force_placement`` takes the choice away from the scheduler. A pinned
create cannot fall through to a node with room, so cluster-wide slack is
irrelevant to it and the only ledger which matters is the pinned node's.

The shape that breaks is a test which lets the scheduler place its first
instance and then pins a second onto ``inst['node']``. That hands the
choice to a decision which was made for one instance and knew nothing of
the second, and the wrapper's wait cannot rescue it: the test's own first
instance is part of what fills the node, and it is not going anywhere
until the test ends. On `slim-primary` the node so chosen is often the
network node, whose entire ledger is three vCPU, and the create waits the
full ``CLUSTER_HEADROOM_WAIT`` and then fails for capacity while the rest
of the cluster sits idle (issue 5385).

``BaseTestCase._hypervisor_with_room()`` is how a test asks the question
it actually means -- a hypervisor with room for *all* of the instances it
is about to put there, chosen before the first of them exists. This guard
fails the build on the shape that helper replaces, because nothing else
in a test run distinguishes the two: the pin resolves, the first create
is admitted, and the failure arrives seven minutes later in whichever
lane happened to be busy.

The check parses source with ``ast`` rather than importing the suite,
which depends on ``shakenfist_client`` -- not a test dependency of this
repository. It follows ``test_ci_raw_creates.py``'s walk for finding the
files and calls.
"""

import ast
import os

from shakenfist.tests import base


CI_SUITE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'deploy', 'shakenfist_ci')

# The same floor test_ci_raw_creates.py uses, and for the same reason: a
# walk which found no files yields no offences and raises nothing, so a
# clean result has to be shown to be a result.
MINIMUM_SUITE_FILES = 20

# The subscript key which makes a pin a read of somebody else's
# placement. Instance.placement['node'] is what the create response
# publishes as 'node', and reading it back is the whole defect.
PLACEMENT_KEY = 'node'


def _subscript_key(value):
    """The constant string a subscript indexes with, or None."""
    if not isinstance(value, ast.Subscript):
        return None
    index = value.slice
    if isinstance(index, ast.Constant) and isinstance(index.value, str):
        return index.value
    return None


def find_placement_reads(source):
    """Line numbers of create calls pinned to a read-back placement.

    A call is anything named ``create_instance``, whatever it is called
    on: the wrapper and a raw client are equally wrong here, because the
    defect is in the choice of node rather than in the waiting.
    """
    offences = []
    for statement in ast.walk(ast.parse(source)):
        if not isinstance(statement, ast.Call):
            continue

        function = statement.func
        if isinstance(function, ast.Attribute):
            name = function.attr
        elif isinstance(function, ast.Name):
            name = function.id
        else:
            continue
        if name != 'create_instance':
            continue

        for keyword in statement.keywords:
            if keyword.arg != 'force_placement':
                continue
            if _subscript_key(keyword.value) == PLACEMENT_KEY:
                offences.append(keyword.value.lineno)

    return sorted(offences)


class PinnedCreatePlacementTestCase(base.ShakenFistTestCase):
    def test_the_check_recognises_a_pin_to_another_instances_node(self):
        offences = find_placement_reads(
            "inst2 = self.create_instance(\n"
            "    'second', 1, 1024, None, disk, None, None,\n"
            "    force_placement=inst1['node'])\n")
        self.assertEqual([3], offences)

    def test_a_raw_client_call_is_caught_too(self):
        """The defect is the node, not the waiting.

        A raw create carries a ``# raw-create:`` marker for a different
        reason entirely, and that marker says nothing about where the
        pin came from.
        """
        offences = find_placement_reads(
            "self.test_client.create_instance(\n"
            "    'second', 1, 1024, None, None, None, None,\n"
            "    force_placement=inst1['node'])\n")
        self.assertEqual([3], offences)

    def test_a_pin_to_a_chosen_nodes_name_is_accepted(self):
        """What the fix looks like, so the guard cannot forbid it.

        ``node['name']`` and ``node['uuid']`` come from the node roster,
        which is the thing a test is entitled to choose from.
        """
        offences = find_placement_reads(
            "node = self._hypervisor_with_room(2, 1, 1024, disk)\n"
            "self.create_instance(\n"
            "    'first', 1, 1024, None, disk, None, None,\n"
            "    force_placement=node['name'])\n"
            "self.create_instance(\n"
            "    'second', 1, 1024, None, disk, None, None,\n"
            "    force_placement=node['uuid'])\n")
        self.assertEqual([], offences)

    def test_an_unpinned_create_is_accepted(self):
        offences = find_placement_reads(
            "self.create_instance('solo', 1, 1024, None, None, None, None)\n")
        self.assertEqual([], offences)

    def test_a_pin_held_in_a_variable_is_accepted(self):
        """The guard sees the call site and not the data flow.

        A name says nothing about where it came from, so this check is a
        floor rather than a proof -- it catches the spelling the defect
        has actually taken in this suite, four times.
        """
        offences = find_placement_reads(
            "self.create_instance(\n"
            "    'solo', 1, 1024, None, disk, None, None,\n"
            "    force_placement=placement)\n")
        self.assertEqual([], offences)

    def test_no_create_in_the_suite_pins_to_a_read_back_placement(self):
        found = []
        scanned = 0
        for dirpath, _, filenames in os.walk(CI_SUITE):
            for filename in filenames:
                if not filename.endswith('.py'):
                    continue
                path = os.path.join(dirpath, filename)
                with open(path) as f:
                    source = f.read()
                scanned += 1
                for lineno in find_placement_reads(source):
                    found.append(
                        '%s:%d' % (os.path.relpath(path, CI_SUITE), lineno))

        self.assertGreater(
            scanned, MINIMUM_SUITE_FILES,
            'The CI suite scan found %d Python files under %s, so an '
            'empty offence list below would mean nothing.'
            % (scanned, CI_SUITE))

        self.assertEqual(
            [], found,
            'A create is pinned to a node read back off another '
            'instance\'s placement, so it asks a node the scheduler '
            'chose for one instance to take another -- which no wait '
            'can clear while the first instance is still on it. Choose '
            'the node with BaseTestCase._hypervisor_with_room() before '
            'the first create, for the number of instances the test '
            'will put there, and pin them all to it. Sites: %s'
            % ', '.join(found))
