# Copyright 2026 Michael Still and contributors
"""The systemd watchdog, as far as a shared cluster can be asked about it.

The watchdog is what kills a daemon which is still running but has
stopped making progress, and for the elected ``sf-cluster`` it is also
the first link of the cluster-lock failover chain: the kill takes the
lease refresher with it, the lease lapses, and a standby steals the
lock. See "Watchdog-assisted lock failover" in
docs/operator_guide/locks.md.

This module asserts the cheap, read-only half of that on every node:
that the units which are supposed to arm a watchdog really do in the
*deployed* unit, that the four which must not are still unarmed, and
that exactly one node holds the cluster lock with both views of the
elected role agreeing. None of that is visible to a unit test -- the
unit text is a Jinja template until ansible renders it, and whether
systemd honoured the arm is a property of the running system.

The other half, that the chain actually completes, cannot be asserted
here (issue 4964). It needs a daemon stalled rather than stopped and
then the better part of ten minutes of waiting, during which the
cluster has no elected maintainer -- and this suite runs many tests
concurrently against one shared cluster. That lives in
``shakenfist/deploy/watchdogfailovertests.py``, run from
``nodelifecycletests.sh``, which disturbs its own cluster by design and
runs nothing else while it does; the same placement
``noderesourcehealthtests.py`` was given for the same reason.
"""

import json

from testtools import content

from shakenfist_ci import base


# The eight daemons sf.service arms, and the four it deliberately does
# not: the sentinels, privexec and nodelock are short-lived or
# event-driven and never run the idle()-based keepalive loop, so arming
# them would kill a healthy process which is simply waiting for its
# trigger. sf-api is in neither list -- it is a different unit template
# and relies on gunicorn's own worker timeout.
#
# Written down here so that a daemon which quietly stops arming, or one
# which is armed without a keepalive to feed it, fails by name. Both
# lists are checked against sf.service's own branches by
# shakenfist/tests/test_watchdogfailover_script.py.
ARMED_UNITS = ('sf-database.service', 'sf-net.service', 'sf-cleaner.service',
               'sf-cluster.service', 'sf-queues.service',
               'sf-resources.service', 'sf-transfers.service',
               'sf-sidechannel.service')
UNARMED_UNITS = ('sf-sentinel-first.service', 'sf-sentinel-last.service',
                 'sf-privexec.service', 'sf-nodelock.service')

# The elected daemon, which every node runs, and the key its election
# lock is stored under. The nodes API computes is_cluster_maintainer
# from that one row.
ELECTED_UNIT = 'sf-cluster.service'
CLUSTER_LOCK_KEY = 'cluster/'

# systemctl reports a disarmed watchdog as a zero or infinite timespan.
# Anything else -- '1min', '5min', a raw microsecond count -- is armed.
# Only "armed or not" is asked, so no timespan parsing is needed: the
# numbers themselves are sf.service's, and the unit suite holds them.
WATCHDOG_DISARMED = frozenset({'', '0', '0s', '0us', 'infinity'})

# shakenfist.constants.NODE_ACTIVE_STATES. A node which is not active
# is not asserted about: a stopped or missing node's units are stopped
# too, and this module has nothing to say about why.
NODE_ACTIVE_STATES = frozenset({'initial', 'created', 'degraded'})


class TestWatchdogArming(base.BaseTestCase):
    def _active_nodes(self):
        nodes = [n for n in self._get_cluster_nodes()
                 if n.get('state') in NODE_ACTIVE_STATES]
        self.addDetail('nodes', content.text_content(
            json.dumps(nodes, indent=4, sort_keys=True, default=str)))
        if not nodes:
            self.fail('No node is in an active state, so there is nothing to '
                      'ask about the watchdog.')
        return nodes

    def _unit_properties(self, node, units):
        """The properties of several units on one node, keyed by unit name.

        One exec per node rather than one per unit: these run over ssh
        and the suite pays a connection for each. The blocks are keyed
        by the Id systemctl reports rather than by their position in the
        argument list, so a unit which is not installed on this node
        cannot shift every later reading onto the wrong unit.
        """
        out, _ = self._node_exec(
            node,
            ['systemctl', 'show', '-p', 'Id', '-p', 'LoadState',
             '-p', 'ActiveState', '-p', 'WatchdogUSec', *units])
        self.addDetailUniqueName(
            'systemctl show on %s' % node['name'], content.text_content(out))

        found = {}
        block = {}
        for line in out.splitlines():
            key, sep, value = line.partition('=')
            if not sep:
                if block.get('Id'):
                    found[block['Id']] = block
                block = {}
                continue
            block[key.strip()] = value.strip()
        if block.get('Id'):
            found[block['Id']] = block
        return found

    @staticmethod
    def _is_armed(properties):
        return properties.get('WatchdogUSec', '').strip().lower() \
            not in WATCHDOG_DISARMED

    @staticmethod
    def _is_running(properties):
        return (properties.get('LoadState') == 'loaded'
                and properties.get('ActiveState') == 'active')

    def test_every_armed_daemon_arms_its_watchdog(self):
        """Each of the eight armed daemons arms a watchdog where it runs.

        Only units which are loaded and active are asserted about: the
        database tier is not deployed to every node, so sf-database is
        absent on some of them, and an absent unit is a topology fact
        rather than a lost arm. A node which runs none of them at all is
        a finding of its own, because then this test would pass having
        read nothing.
        """
        unarmed = {}
        checked = 0
        for node in self._active_nodes():
            self._require_node_exec(node)
            properties = self._unit_properties(node, ARMED_UNITS)
            running = [u for u in ARMED_UNITS
                       if self._is_running(properties.get(u, {}))]
            if not running:
                self.fail(
                    'Node %s runs none of %s, so this test would pass having '
                    'read nothing about it.' % (node['name'], ARMED_UNITS))
            missing = [u for u in running
                       if not self._is_armed(properties[u])]
            checked += len(running)
            if missing:
                unarmed[node['name']] = missing

        self.assertEqual(
            {}, unarmed,
            'These units arm no watchdog, so a wedged main loop in them '
            'would never be killed -- and for sf-cluster that is the first '
            'link of the cluster lock failover chain: %s' % unarmed)
        self.assertNotEqual(
            0, checked,
            'No armed unit was read on any node, so this test asserted '
            'nothing.')

    def test_the_excluded_daemons_arm_no_watchdog(self):
        """The four deliberately excluded units are still unarmed.

        They never run the ``idle()``-based keepalive loop, so arming
        one kills a healthy process which is waiting for its trigger --
        a failure mode which looks like a flapping daemon rather than
        like a configuration mistake, which is why it is pinned here
        and not left to be noticed.
        """
        armed = {}
        for node in self._active_nodes():
            self._require_node_exec(node)
            properties = self._unit_properties(node, UNARMED_UNITS)
            wrong = [u for u in UNARMED_UNITS
                     if self._is_running(properties.get(u, {}))
                     and self._is_armed(properties[u])]
            if wrong:
                armed[node['name']] = wrong

        self.assertEqual(
            {}, armed,
            'These units arm a watchdog but emit no keepalive, so systemd '
            'will kill them while they are perfectly healthy: %s' % armed)

    def test_exactly_one_node_holds_the_cluster_lock(self):
        """The elected role has one holder, and both views agree on it.

        ``is_cluster_maintainer`` is computed from the one ``cluster/``
        row, so two nodes claiming the role would mean two rows claiming
        one lookup key, and nobody claiming it on a cluster whose
        sf-cluster daemons are all running means the election is not
        happening at all. The failover test needs this to be true before
        it stalls anybody, and the merge queue is a cheaper place to
        find out that it is not.
        """
        nodes = self._active_nodes()
        maintainers = sorted(n['name'] for n in nodes
                             if n.get('is_cluster_maintainer'))
        locks = self.system_client.get_existing_locks()
        self.addDetail('locks', content.text_content(
            json.dumps(locks, indent=4, sort_keys=True, default=str)))
        row = (locks or {}).get(CLUSTER_LOCK_KEY) or {}

        self.assertEqual(
            1, len(maintainers),
            'Exactly one node must report is_cluster_maintainer; %s do. '
            'That field is computed from the %s lock row, which reads %s.'
            % (maintainers, CLUSTER_LOCK_KEY, row))
        self.assertEqual(
            maintainers[0], row.get('node'),
            'The nodes API reports %s as the cluster maintainer while the %s '
            'lock row is held by %r.'
            % (maintainers[0], CLUSTER_LOCK_KEY, row.get('node')))
        self.assertIsNotNone(
            row.get('pid'),
            'The %s lock row records no holding pid, so nothing can tell '
            'whether the holder is alive: %s' % (CLUSTER_LOCK_KEY, row))
