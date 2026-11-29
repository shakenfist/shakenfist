# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""The admission double's node stage against the SQL that really runs.

``mock_mariadb._mariadb_admit_instance_placement()`` is a Python
reimplementation of the admission path, and every caller-side test in
this repository -- the API endpoints, the placement walk, the conductor
-- decides what it believes about a refusal from that double rather than
from ``mariadb.py``. Two of its clauses are re-derivations rather than
re-exports: the node guard charges room booked by a claim alongside room
instances occupy, and the demand clause is check-then-charge, comparing
the node's existing load against its budget without adding the incoming
placement. Its docstring asks for both to be kept in step with
``mariadb._demand_guard_clause()`` and the guarded UPDATE around it, and
asking was all that held them there: a double which refuses where
production admits sends every caller-side test down a walk the real code
never takes, and nothing failed when it did.

This is the pairing that comment asked for. The guard under test is not
retyped here, which would be a third copy of the same arithmetic: the
real ``_direct_admit_instance_placement()`` is run against a routed mock
engine, its node-stage UPDATE is taken off the wire exactly as compiled,
and *that statement* is then executed against a real (sqlite) database
built from mariadb.py's own table definitions. Rowcount 1 is the
admission the production guard would make and rowcount 0 the refusal, so
the comparison is against shipped SQL rather than against a description
of it.

What the double does not model is out of scope here and stated in its
own docstring: the cluster singleton, and the claim stage's
``CLAIM_ENFORCEMENT_HARD`` gate. The claim stage's own comparison is the
real ``_capacity_dimension()``, imported rather than re-derived, and the
real claim UPDATE has its own tests in test_mariadb_capacity_claims.py.

The two inputs the double spells differently are mapped once, in
``_double``: it has no node_metrics table, so measured load is folded
into ``expected_demand`` and the demand bound arrives as a
``demand_limit`` rather than as ``target_load`` x ``cpu_schedulable``.
That mapping is documented in ``set_node_capacity()`` and is the only
translation this file performs.
"""

import datetime
from types import SimpleNamespace
from unittest import mock

import sqlalchemy as sa

from shakenfist.config import config
from shakenfist import mariadb
from shakenfist.tests import base
from shakenfist.tests import dbfixture
from shakenfist.tests import mock_mariadb as mock_mariadb_fixture
from shakenfist.tests.test_mariadb_capacity_admission import INST1
from shakenfist.tests.test_mariadb_capacity_admission import NODE1
from shakenfist.tests.test_mariadb_capacity_admission import PLACEMENT_JSON
from shakenfist.tests.test_mariadb_capacity_admission import _PlacementRouter


# One scenario is a node row, the metrics that bound its demand, and the
# shape asking to land on it. ``load`` is measured cpu_load_1 and
# ``schedulable`` is the thread count the bound is computed from. A None
# ``schedulable`` is the mid-upgrade node the real clause fails open for;
# a None ``load`` is the node whose thread count is known and whose load
# is not, where the load term coalesces to zero instead. Both None
# leaves the node with no node_metrics row at all.
def _scenario(name, limit=(48, 196608, 500), used=(6, 6144, 33),
              held=(0, 0, 0), expected_demand=0.0, load=0.0,
              schedulable=16, target_load=0.75, request=(4, 4096, 20)):
    return SimpleNamespace(
        name=name, limit=limit, used=used, held=held,
        expected_demand=expected_demand, load=load,
        schedulable=schedulable, target_load=target_load, request=request)


SCENARIOS = [
    # Room to spare, and the exact boundary on each dimension in turn:
    # the guard is <=, so a request which fills the node precisely is
    # admitted and one vCPU, MB or GB more is not.
    _scenario('room to spare'),
    _scenario('exactly at the cpu limit', used=(44, 6144, 33)),
    _scenario('one cpu over the limit', used=(45, 6144, 33)),
    _scenario('exactly at the memory limit', used=(6, 192512, 33)),
    _scenario('one mb over the memory limit', used=(6, 192513, 33)),
    _scenario('exactly at the disk limit', used=(6, 6144, 480)),
    _scenario('one gb over the disk limit', used=(6, 6144, 481)),

    # Booked room is charged alongside occupied room, which is the first
    # of the two re-derivations. Each of these fits on used_* alone and
    # is refused once held_* is charged.
    _scenario('booked cpus fill the node', used=(41, 6144, 33),
              held=(4, 0, 0)),
    _scenario('booked memory fills the node', used=(6, 180000, 33),
              held=(0, 12513, 0)),
    _scenario('booked disk fills the node', used=(6, 6144, 465),
              held=(0, 0, 20)),
    _scenario('booked room still leaves room', used=(6, 6144, 33),
              held=(2, 2048, 11)),

    # The demand clause, which is the second. It compares the node's
    # existing load against its budget and never the placement asking,
    # so a node at its target refuses a one-vCPU request and a node
    # below it admits a sixteen-vCPU one.
    _scenario('demand exactly at the budget', expected_demand=8.0,
              load=4.0, schedulable=16),
    _scenario('demand over the budget', expected_demand=8.1, load=4.0,
              schedulable=16),
    _scenario('demand over the budget refuses a one cpu request',
              expected_demand=12.1, load=0.0, request=(1, 1024, 5)),
    _scenario('an idle node admits a large request', expected_demand=0.0,
              load=0.0, request=(16, 16384, 100)),
    # Just under the budget with a request big enough to tip it: a
    # double which charged the incoming placement would refuse here.
    _scenario('an under target node admits whatever size asks',
              expected_demand=11.0, load=0.0, request=(16, 16384, 100)),
    _scenario('measured load alone exceeds the budget', expected_demand=0.0,
              load=12.1, schedulable=16),

    # The clause's fail-open and skip cases.
    _scenario('no published thread count fails open', expected_demand=99.0,
              schedulable=None),
    _scenario('no metrics row at all fails open', expected_demand=99.0,
              load=None, schedulable=None),
    _scenario('a null load coalesces to zero', expected_demand=8.0,
              load=None, schedulable=16),
    _scenario('a non positive target load skips the clause',
              expected_demand=99.0, target_load=0.0),

    # An allocation refusal and a demand refusal at once: both stages
    # have to agree about the verdict even where they disagree about
    # which dimension did it.
    _scenario('full and over target together', used=(45, 6144, 33),
              expected_demand=99.0),
]


class NodeStageParityTestCase(dbfixture.MariaDBTableFixture,
                              base.ShakenFistTestCase):
    """One scenario table, put to the double and to the shipped SQL.

    Every scenario runs through both tests rather than one assertion per
    scenario, so a disagreement names the scenario it came from in the
    failure message.
    """

    def _real(self, scenario):
        """The verdict and charge of the shipped node-stage UPDATE.

        The statement is captured from a real admission against a routed
        mock engine -- which is how the production WHERE clause, rather
        than a copy of it, reaches sqlite -- and then run against a row
        seeded from the scenario. Its binds carry the request and the
        target load, so each scenario captures its own.
        """
        engine = self.build_engine(
            [mariadb._get_scheduler_node_capacity_table,
             mariadb._get_node_metrics_table])
        capacity = mariadb._get_scheduler_node_capacity_table()
        metrics = mariadb._get_node_metrics_table()
        with engine.begin() as conn:
            conn.execute(capacity.insert().values(
                node_uuid=NODE1,
                limit_cpus=scenario.limit[0],
                limit_memory_mb=scenario.limit[1],
                limit_disk_gb=scenario.limit[2],
                used_cpus=scenario.used[0],
                used_memory_mb=scenario.used[1],
                used_disk_gb=scenario.used[2],
                held_cpus=scenario.held[0],
                held_memory_mb=scenario.held[1],
                held_disk_gb=scenario.held[2],
                expected_demand=scenario.expected_demand,
                # A real datetime because sqlite's DateTime type takes
                # nothing else; the column is never read here.
                updated_at=datetime.datetime(2026, 1, 1)))
            if scenario.schedulable is not None or scenario.load is not None:
                conn.execute(metrics.insert().values(
                    node_uuid=NODE1, fqdn='node1.example.com',
                    timestamp=1792886390.0, metrics_json={},
                    cpu_schedulable=scenario.schedulable,
                    cpu_load_1=scenario.load, is_hypervisor=True))

        statement = self._capture_node_update(scenario)
        with engine.begin() as conn:
            admitted = conn.execute(statement).rowcount == 1
            row = conn.execute(sa.select(capacity)).first()
        return admitted, (row.used_cpus, row.used_memory_mb, row.used_disk_gb,
                          row.expected_demand)

    def _capture_node_update(self, scenario):
        cpus, memory_mb, disk_gb = scenario.request
        router = _PlacementRouter(claim=None)
        engine = mock.MagicMock()
        transaction = mock.MagicMock()
        transaction.execute.side_effect = router.on('transaction')
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.begin.return_value.__enter__.return_value = transaction
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            mariadb._direct_admit_instance_placement(
                instance_uuid=str(INST1), namespace='ci-1',
                node_uuid=str(NODE1), old_node_uuid='', cpus=cpus,
                memory_mb=memory_mb, disk_gb=disk_gb,
                demand_add=self._demand_add(scenario),
                target_load=scenario.target_load, enforce=True,
                placement_json=PLACEMENT_JSON)

        # The node stage's claim of room, which is the only
        # scheduler_node_capacity write that touches expected_demand --
        # the move's decrement never does.
        captured = [
            statement for text, statement in router.executed
            if text.startswith('UPDATE scheduler_node_capacity')
            and 'expected_demand=' in text]
        self.assertEqual(1, len(captured), captured)
        return captured[0]

    def _demand_add(self, scenario):
        """What the double will charge, so the charges are comparable.

        The real primitive is told the placement's demand contribution
        and the double derives it, so a parity assertion about the
        charge has to hand the real one what the double will compute.
        """
        return scenario.request[0] * config.SCHEDULER_DEMAND_PER_VCPU

    def _double(self, scenario):
        """The same scenario put to mock_mariadb's reimplementation."""
        db = mock_mariadb_fixture.MockMariaDB(self, node_count=1)
        # The double only tests this row for presence.
        db.instance_attributes[str(INST1)] = SimpleNamespace()

        # The double has no node_metrics table: measured load folds into
        # expected_demand, and the bound arrives already multiplied out.
        # The two cases where the real clause is not part of the guard at
        # all -- no published thread count, and a non-positive target
        # load -- the double spells as no demand_limit.
        if scenario.schedulable is None or scenario.target_load <= 0:
            demand_limit = None
        else:
            demand_limit = scenario.target_load * scenario.schedulable
        db.set_node_capacity(
            NODE1, limit_cpus=scenario.limit[0],
            limit_memory_mb=scenario.limit[1], limit_disk_gb=scenario.limit[2],
            used_cpus=scenario.used[0], used_memory_mb=scenario.used[1],
            used_disk_gb=scenario.used[2], held_cpus=scenario.held[0],
            held_memory_mb=scenario.held[1], held_disk_gb=scenario.held[2],
            expected_demand=scenario.expected_demand + (scenario.load or 0.0),
            demand_limit=demand_limit)

        cpus, memory_mb, disk_gb = scenario.request
        result = db._mariadb_admit_instance_placement(
            instance_uuid=str(INST1), namespace='ci-1',
            node_uuid=str(NODE1), cpus=cpus, memory_mb=memory_mb,
            disk_gb=disk_gb, placement_json=PLACEMENT_JSON)
        row = db.node_capacity[str(NODE1)]
        # The load the real clause reads from node_metrics is folded into
        # this counter, so it comes back out for the comparison.
        return result, (row['used_cpus'], row['used_memory_mb'],
                        row['used_disk_gb'],
                        row['expected_demand'] - (scenario.load or 0.0))

    def test_the_double_and_the_real_guard_agree_on_every_scenario(self):
        for scenario in SCENARIOS:
            admitted, _ = self._real(scenario)
            result, _ = self._double(scenario)

            self.assertEqual(
                admitted, result['admitted'],
                '%s: the SQL guard %s and the double %s'
                % (scenario.name, 'admitted' if admitted else 'refused',
                   'admitted' if result['admitted'] else 'refused'))
            self.assertEqual(
                '' if admitted else 'node', result['failing_stage'],
                scenario.name)

    def test_the_double_and_the_real_guard_charge_the_same(self):
        # A guard which agrees about the verdict and disagrees about the
        # drawdown would still leave every caller-side test reading
        # figures production does not produce.
        for scenario in SCENARIOS:
            _, real_counters = self._real(scenario)
            _, double_counters = self._double(scenario)

            for index, name in enumerate(
                    ['used_cpus', 'used_memory_mb', 'used_disk_gb']):
                self.assertEqual(real_counters[index], double_counters[index],
                                 '%s: %s' % (scenario.name, name))
            self.assertAlmostEqual(
                real_counters[3], double_counters[3], places=6,
                msg='%s: expected_demand' % scenario.name)
