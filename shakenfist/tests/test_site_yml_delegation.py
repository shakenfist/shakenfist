# Copyright 2026 Michael Still and contributors

"""A delegate_to target is derived from the reachable set, not the inventory.

``examples/_shared/site.yml`` quarantines the nodes which did not answer its
preflight probe into a ``reachable`` group and targets every later play with
``'<pattern>:&reachable'``, so one absent machine cannot abort the deploy for
the rest of the cluster.

A host pattern filters a play's hosts, not its delegations: ``delegate_to``
names a host directly and ansible connects to it whether or not that host is
in the play, in ``reachable``, or in the inventory at all. So a delegation
target computed from a raw ``groups[...]`` list walks straight past the
quarantine. That is issue #5280: with the first ``[database_node]`` entry
powered off, ``delegate_to: "{{ database_tier_hosts[0] }}"`` sent the schema
and cluster-configuration tasks to the absent node, and the deploy died
half way through -- after the hypervisors had been reconfigured and before
the database tier was registered, so the network node never took the
floating gateway.

These tests pin the invariant rather than the two sites which broke it: every
``delegate_to`` in the deploy playbooks whose value is derived, directly or
through other variables of the same file, from an inventory group must also be
intersected with ``groups['reachable']`` somewhere in that derivation.
"""

import glob
import os
import re

import yaml

from shakenfist.tests import base


def _repo_root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


SITE_YML = os.path.join(_repo_root(), 'examples', '_shared', 'site.yml')

# Every playbook and role task file the collection ships, for the textual
# sweep. site.yml is the only file which reads inventory groups today, but the
# sweep is what notices when that stops being true.
DEPLOY_YAML_GLOBS = (
    os.path.join(_repo_root(), 'examples', '**', '*.yml'),
    os.path.join(_repo_root(), 'shakenfist', 'deploy', 'collection', '**', '*.yml'),
)

IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
DELEGATE_IN_TEXT = re.compile(r'^\s*delegate_to:\s*(.*)$', re.MULTILINE)

# Reading any of these is reading the inventory, which an absent node is still
# a member of.
GROUP_READS = ('groups[', "groups.get(", 'groups |', 'groups.')


def _reads_inventory_groups(expression):
    return any(read in expression for read in GROUP_READS)


def _filters_on_reachable(expression):
    return 'reachable' in expression


def _tasks(container):
    """Yield every task in a play or block, including nested blocks."""

    for key in ('pre_tasks', 'tasks', 'post_tasks', 'handlers', 'block',
                'rescue', 'always'):
        for task in container.get(key) or []:
            if not isinstance(task, dict):
                continue
            yield task
            yield from _tasks(task)


def _definitions_and_delegations(plays):
    """Collect variable definitions and delegation targets from a playbook.

    Returns (definitions, delegations), where definitions maps a variable name
    to the list of expressions which define it anywhere in the file (play vars,
    task vars and set_fact), and delegations is a list of
    (play name, task name, expression).
    """

    definitions = {}
    delegations = []

    def _record(variables):
        for name, value in (variables or {}).items():
            definitions.setdefault(name, []).append(str(value))

    for play in plays:
        _record(play.get('vars'))
        for task in _tasks(play):
            _record(task.get('vars'))
            for key in ('set_fact', 'ansible.builtin.set_fact'):
                facts = task.get(key)
                if isinstance(facts, dict):
                    _record({k: v for k, v in facts.items()
                             if k != 'cacheable'})
            if 'delegate_to' in task:
                delegations.append((play.get('name'), task.get('name'),
                                    str(task['delegate_to'])))

    return definitions, delegations


def _derivation(expression, definitions):
    """Every expression the given one is derived from, including itself."""

    seen = set()
    expressions = [expression]
    pending = [expression]
    while pending:
        for name in IDENTIFIER.findall(pending.pop()):
            if name in seen or name not in definitions:
                continue
            seen.add(name)
            for defined in definitions[name]:
                expressions.append(defined)
                pending.append(defined)
    return expressions


class SiteYmlDelegationTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        with open(SITE_YML) as f:
            self.plays = yaml.safe_load(f)
        self.assertIsInstance(self.plays, list)
        self.definitions, self.delegations = _definitions_and_delegations(
            self.plays)

    def test_the_playbook_still_delegates(self):
        # The checks below would pass vacuously if the parse found nothing,
        # which is the way a test over a file's shape rots.
        self.assertGreater(len(self.delegations), 5)
        self.assertIn('database_tier_reachable', self.definitions)

    def test_every_delegation_is_filtered_on_reachable(self):
        unfiltered = []
        for play_name, task_name, expression in self.delegations:
            derivation = _derivation(expression, self.definitions)
            if not any(_reads_inventory_groups(e) for e in derivation):
                # delegate_to: localhost, and anything else which does not
                # come from the inventory at all.
                continue
            if not any(_filters_on_reachable(e) for e in derivation):
                unfiltered.append((play_name, task_name, expression))

        self.assertEqual(
            [], unfiltered,
            'a delegate_to is not filtered by its play\'s ":&reachable" host '
            'pattern, so a target derived from a raw inventory group contacts '
            'a node the preflight quarantined and fails the deploy mid-run '
            '(#5280); filter the derivation with '
            'select(\'in\', groups[\'reachable\']): %r' % unfiltered)

    def test_the_database_tier_delegations_use_the_reachable_list(self):
        # The specific defect, named: both the schema command and the cluster
        # configuration play are delegated, and both used to index the
        # unfiltered tier.
        with open(SITE_YML) as f:
            text = f.read()
        self.assertIn('delegate_to: "{{ database_tier_reachable[0] }}"', text)
        self.assertIn('cluster_db_host: "{{ database_tier_reachable[0] }}"', text)
        # Not a blanket search for database_tier_hosts[0]: the comment above
        # the fact names it, as the thing not to delegate to.
        self.assertNotIn('delegate_to: "{{ database_tier_hosts[0] }}"', text)
        self.assertNotIn('cluster_db_host: "{{ database_tier_hosts[0] }}"', text)

    def test_the_tier_selection_is_order_preserving(self):
        # Every variable which picks reachable database-tier hosts has to pick
        # the same one, because the Kerbside plays compare a key hash taken
        # from hostvars[kerbside_db_host] against the key minted on
        # cluster_db_host. intersect is list(set(a) & set(b)), so it answers in
        # set-iteration order and two derivations of the same list can
        # disagree about which host is first; select('in', ...) answers in the
        # order of the group, which is the inventory's.
        selections = {}
        for name, expressions in self.definitions.items():
            for expression in expressions:
                if not _filters_on_reachable(expression):
                    continue
                if ('database_node' not in expression
                        and 'database_tier_hosts' not in expression):
                    continue
                selections[name] = expression

        # database_tier_reachable, and the Kerbside plays' kerbside_db_host
        # and kerbside_sf_ca_host.
        self.assertEqual(
            ['database_tier_reachable', 'kerbside_db_host',
             'kerbside_sf_ca_host'], sorted(selections))
        for name, expression in sorted(selections.items()):
            self.assertIn(
                "select('in'", expression,
                '%s picks a reachable database-tier host with something other '
                'than select(\'in\', ...), so it can disagree with the other '
                'derivations about which host that is: %r' % (name, expression))
            self.assertNotIn('intersect', expression)

    def test_the_membership_test_stays_unfiltered(self):
        # The other half of the fix: a node does not stop being a database
        # node because it is switched off, so node_is_database_node is still
        # computed from the whole tier. Filtering it would make an absent
        # node's capability flags wrong when it returns.
        definitions = self.definitions.get('node_is_database_node')
        self.assertEqual(1, len(definitions or []))
        self.assertIn('database_tier_hosts', definitions[0])
        self.assertNotIn('reachable', definitions[0])

        # And mariadb_gateway_hosts, for the same reason: an absent gateway
        # belongs in MARIADB_GATEWAY_HOSTS so clients find it when it returns.
        definitions = self.definitions.get('mariadb_gateway_hosts')
        self.assertEqual(1, len(definitions or []))
        self.assertIn('database_tier_hosts', definitions[0])
        self.assertNotIn('reachable', definitions[0])


class DeployDelegationSweepTestCase(base.ShakenFistTestCase):
    """No deploy YAML delegates to an inline, unfiltered inventory group.

    The transitive check above covers site.yml, the one file which is allowed
    to read inventory groups. This sweep is cheaper and covers every other
    playbook and role task file, so a new delegation computed from groups[...]
    somewhere else is caught too.
    """

    def test_no_delegation_reads_an_unfiltered_group(self):
        checked = 0
        unfiltered = []
        for pattern in DEPLOY_YAML_GLOBS:
            for path in sorted(glob.glob(pattern, recursive=True)):
                with open(path) as f:
                    text = f.read()
                for expression in DELEGATE_IN_TEXT.findall(text):
                    checked += 1
                    if (_reads_inventory_groups(expression)
                            and not _filters_on_reachable(expression)):
                        unfiltered.append(
                            (os.path.relpath(path, _repo_root()), expression))

        self.assertGreater(checked, 5)
        self.assertEqual(
            [], unfiltered,
            'a delegation target read from an inventory group must be '
            'intersected with groups[\'reachable\'], or it contacts a node '
            'the deploy quarantined (#5280): %r' % unfiltered)
