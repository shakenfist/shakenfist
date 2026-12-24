# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Tests for the scheduler capacity reconciler.

Covers the pure limit-derivation and demand-decay helpers (including
scheduler-parity cases mirroring the arithmetic in scheduler.py's
_has_sufficient_cpu/_ram/_disk), the disk_spec reference aggregation,
and the SQL layer of _direct_reconcile_scheduler_capacity() against
mocked engines in the style of test_mariadb_node_metrics_schema.py:
statement shapes are verified by compiling what was executed, not by
running it (test_mariadb_capacity_reconcile_live.py validates execution
against a real MariaDB).
"""

import json
import math
from types import SimpleNamespace
from unittest import mock
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from shakenfist.constants import GiB
from shakenfist.daemons.database import main as database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.protos import database_pb2
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.tests import base


MYSQL_DIALECT = sa.dialects.mysql.dialect()


def _compiled(stmt):
    """Compile an executed statement for shape assertions."""
    compiled = stmt.compile(dialect=MYSQL_DIALECT)
    return str(compiled), compiled.params


def _operational_error(errno):
    """A SQLAlchemy OperationalError carrying a MariaDB errno."""
    return OperationalError('stmt', {}, Exception(errno, 'boom'))


class LimitDerivationTestCase(base.ShakenFistTestCase):
    """_derive_cpu_memory_limits() mirrors scheduler.py arithmetic."""

    def test_cpu_limit_matches_scheduler_bound(self):
        # scheduler.py _has_sufficient_cpu admits while
        # current_cpu + cpus <= cpu_schedulable * CPU_OVERCOMMIT_RATIO.
        cpu_schedulable = 14
        ratio = 3.0
        limit_cpus, _ = mariadb._derive_cpu_memory_limits(
            cpu_schedulable, None, None, ratio, 3.0)
        self.assertEqual(42, limit_cpus)

        # Guard parity at the boundary: the capacity admission guard's
        # used + requested <= limit admits exactly what the scheduler's
        # current + requested > hard_max rejects.
        hard_max = cpu_schedulable * ratio
        for current, requested in ((40, 2), (40, 3), (0, 42), (0, 43)):
            scheduler_admits = not (current + requested > hard_max)
            guard_admits = current + requested <= limit_cpus
            self.assertEqual(scheduler_admits, guard_admits,
                             f'divergence at {current}+{requested}')

    def test_cpu_limit_floors_fractional_ratio(self):
        limit_cpus, _ = mariadb._derive_cpu_memory_limits(
            5, None, None, 2.5, 3.0)
        self.assertEqual(12, limit_cpus)

    def test_memory_limit_matches_scheduler_overcommit_bound(self):
        # scheduler.py _has_sufficient_ram rejects when
        # instance_memory / memory_max > RAM_OVERCOMMIT_RATIO. The
        # ledger form floors the product and subtracts the node's
        # published reservation (the documented deviation: allocated
        # MB, not KSM-aware actuals).
        _, limit_memory_mb = mariadb._derive_cpu_memory_limits(
            None, 64243, 4096, 3.0, 3.0)
        self.assertEqual(math.floor(64243 * 3.0) - 4096, limit_memory_mb)
        self.assertEqual(188633, limit_memory_mb)

    def test_memory_limit_floors_fractional_ratio(self):
        _, limit_memory_mb = mariadb._derive_cpu_memory_limits(
            None, 3, 1, 3.0, 1.5)
        self.assertEqual(3, limit_memory_mb)

    def test_memory_limit_clamps_at_zero(self):
        # A published reservation exceeding the overcommit ceiling
        # (RAM_OVERCOMMIT_RATIO at or below 1.0 with a large
        # NODE_MEMORY_RESERVATION_MB) means the node admits nothing.
        # Zero says that without silently dragging
        # cluster_capacity.total_memory_mb below the sum of the other
        # nodes the way a negative limit would.
        _, limit_memory_mb = mariadb._derive_cpu_memory_limits(
            None, 1024, 4096, 3.0, 1.0)
        self.assertEqual(0, limit_memory_mb)

    def test_null_cpu_input_derives_none(self):
        limit_cpus, limit_memory_mb = mariadb._derive_cpu_memory_limits(
            None, 64243, 4096, 3.0, 3.0)
        self.assertIsNone(limit_cpus)
        self.assertIsNotNone(limit_memory_mb)

    def test_null_memory_inputs_derive_none(self):
        for memory_max, reserved in ((None, 4096), (64243, None),
                                     (None, None)):
            limit_cpus, limit_memory_mb = mariadb._derive_cpu_memory_limits(
                14, memory_max, reserved, 3.0, 3.0)
            self.assertEqual(42, limit_cpus)
            self.assertIsNone(limit_memory_mb)


class DiskLimitTestCase(base.ShakenFistTestCase):
    """_derive_disk_limit_gb() mirrors _has_sufficient_disk.

    disk_overcommit=1.0 is passed throughout unless the case is
    specifically about the ratio, which multiplies the free-headroom
    term rather than a physical total, so these cases reproduce the
    pre-ratio arithmetic they were written against.
    """

    def test_matches_scheduler_free_space_check(self):
        # scheduler.py _has_sufficient_disk admits while
        # requested <= disk_free_instances/GiB - disk_reservation_gb.
        # The guard form used + requested <= limit reduces to
        # requested <= floor(free/GiB) - reservation: identical for
        # whole-GB requests, up to a sub-GB conservative rounding.
        disk_free = 803469852672  # bytes; 748.28... GiB
        reservation = 20
        used = 100
        limit = mariadb._derive_disk_limit_gb(
            used, disk_free, reservation, 1.0)
        self.assertEqual(used + 728, limit)

        scheduler_headroom = disk_free / GiB - reservation
        for requested in (727, 728, 729):
            scheduler_admits = not (requested > scheduler_headroom)
            guard_admits = used + requested <= limit
            self.assertEqual(scheduler_admits, guard_admits,
                             f'divergence at {requested}')

    def test_exact_gib_conversion(self):
        self.assertEqual(
            1, mariadb._derive_disk_limit_gb(0, GiB, 0, 1.0))

    def test_clamps_negative_headroom(self):
        # Free space below the reservation must clamp to zero headroom,
        # not shrink the limit below current drawdown.
        self.assertEqual(
            100, mariadb._derive_disk_limit_gb(100, 10 * GiB, 20, 1.0))

    def test_null_inputs_derive_none(self):
        self.assertIsNone(mariadb._derive_disk_limit_gb(100, None, 20, 1.0))
        self.assertIsNone(mariadb._derive_disk_limit_gb(100, GiB, None, 1.0))

    def test_overcommit_scales_headroom_only(self):
        # used stays untouched; only the free-space headroom term is
        # multiplied by the ratio.
        used = 100
        disk_free = 10 * GiB
        reservation = 2
        headroom = math.floor(disk_free / GiB) - reservation
        limit = mariadb._derive_disk_limit_gb(
            used, disk_free, reservation, 4.0)
        self.assertEqual(used + math.floor(headroom * 4.0), limit)
        self.assertEqual(used + 32, limit)

    def test_overcommit_one_reproduces_previous_arithmetic(self):
        disk_free = 803469852672  # bytes; 748.28... GiB
        reservation = 20
        used = 100
        self.assertEqual(
            mariadb._derive_disk_limit_gb(used, disk_free, reservation, 1.0),
            used + max(0, math.floor(disk_free / GiB) - reservation))

    def test_non_positive_overcommit_falls_back_to_one(self):
        # An unset proto3 double field reads as 0.0; a negative value
        # should never reach here, but both must not silently zero
        # every node's headroom.
        used = 100
        disk_free = 10 * GiB
        reservation = 2
        expected = mariadb._derive_disk_limit_gb(
            used, disk_free, reservation, 1.0)
        for overcommit in (0.0, -1.0):
            self.assertEqual(
                expected,
                mariadb._derive_disk_limit_gb(
                    used, disk_free, reservation, overcommit))

    def test_zero_free_space_yields_used_regardless_of_ratio(self):
        used = 100
        for overcommit in (1.0, 5.0, 0.0):
            self.assertEqual(
                used,
                mariadb._derive_disk_limit_gb(used, 0, 0, overcommit))

    def test_reservation_exceeds_free_space_regardless_of_ratio(self):
        # Negative headroom clamps to zero before the ratio is
        # applied, so the ratio cannot rescue a genuinely full disk.
        used = 100
        for overcommit in (1.0, 5.0, 100.0):
            self.assertEqual(
                used,
                mariadb._derive_disk_limit_gb(used, 10 * GiB, 20, overcommit))


class DemandDecayTestCase(base.ShakenFistTestCase):
    """_decayed_demand_contribution() implements the D13 linear decay."""

    def test_age_zero_is_full_contribution(self):
        self.assertEqual(
            10.0, mariadb._decayed_demand_contribution(4, 0.0, 2.5, 600))

    def test_half_window_is_half_contribution(self):
        self.assertEqual(
            5.0, mariadb._decayed_demand_contribution(4, 300.0, 2.5, 600))

    def test_full_window_is_zero(self):
        self.assertEqual(
            0.0, mariadb._decayed_demand_contribution(4, 600.0, 2.5, 600))

    def test_beyond_window_is_zero(self):
        self.assertEqual(
            0.0, mariadb._decayed_demand_contribution(4, 601.0, 2.5, 600))

    def test_negative_age_clamps_to_full_contribution(self):
        # Clock skew between the placement writer and the database can
        # make a placement look like it is from the future.
        self.assertEqual(
            10.0, mariadb._decayed_demand_contribution(4, -5.0, 2.5, 600))

    def test_zero_window_is_zero_not_division_error(self):
        self.assertEqual(
            0.0, mariadb._decayed_demand_contribution(4, 0.0, 2.5, 0))

    def test_negative_window_is_zero(self):
        self.assertEqual(
            0.0, mariadb._decayed_demand_contribution(4, 0.0, 2.5, -600))


class DiskSpecReferenceTestCase(base.ShakenFistTestCase):
    """disk_spec_virtual_gb() is the JSON_TABLE reference semantics."""

    def test_sums_sizes(self):
        self.assertEqual(
            30, mariadb.disk_spec_virtual_gb(
                [{'size': 10}, {'size': 20}]))

    def test_sizeless_and_null_elements_contribute_zero(self):
        # CD ROM style disks have no size; explicit nulls also occur.
        self.assertEqual(
            10, mariadb.disk_spec_virtual_gb(
                [{'size': 10}, {'base': 'cd'}, {'size': None}]))

    def test_string_size_coerces(self):
        self.assertEqual(
            8, mariadb.disk_spec_virtual_gb([{'size': '8'}]))

    def test_fractional_sizes_round_half_away_from_zero(self):
        # MariaDB's JSON-number-to-BIGINT cast rounds half away from
        # zero, probed on a real server rather than assumed: 10.5 -> 11,
        # 10.4 -> 10, -2.5 -> -3, and numeric strings round too
        # ('8.7' -> 9). Python's round() would give banker's rounding
        # (10.5 -> 10) and int() would truncate; either silently
        # diverges from the SQL this helper is the oracle for.
        self.assertEqual(
            11, mariadb.disk_spec_virtual_gb([{'size': 10.5}]))
        self.assertEqual(
            10, mariadb.disk_spec_virtual_gb([{'size': 10.4}]))
        self.assertEqual(
            -3, mariadb.disk_spec_virtual_gb([{'size': -2.5}]))
        self.assertEqual(
            9, mariadb.disk_spec_virtual_gb([{'size': '8.7'}]))

    def test_boolean_size_casts_like_sql(self):
        # JSON true/false cast to 1/0 in the BIGINT column.
        self.assertEqual(
            1, mariadb.disk_spec_virtual_gb([{'size': True}]))
        self.assertEqual(
            0, mariadb.disk_spec_virtual_gb([{'size': False}]))

    def test_garbage_size_contributes_zero(self):
        self.assertEqual(
            10, mariadb.disk_spec_virtual_gb(
                [{'size': 10}, {'size': 'banana'}]))

    def test_non_dict_element_contributes_zero(self):
        self.assertEqual(
            10, mariadb.disk_spec_virtual_gb([{'size': 10}, 'garbage']))

    def test_non_list_spec_is_zero(self):
        self.assertEqual(0, mariadb.disk_spec_virtual_gb({'size': 10}))
        self.assertEqual(0, mariadb.disk_spec_virtual_gb(None))

    def test_strict_changes_no_readable_sum(self):
        # strict is about what an unreadable value costs, not about how
        # large a readable spec is, so every sum above is unchanged by
        # it. A sizeless disk and a null size are readable: they claim
        # the size of their base image, which is not a malformed spec.
        for spec, expected in (
                ([{'size': 10}, {'size': 20}], 30),
                ([{'size': 10}, {'base': 'cd'}, {'size': None}], 10),
                ([{'size': 10.5}], 11),
                ([{'size': '8.7'}], 9),
                ([{'size': True}], 1)):
            self.assertEqual(
                expected, mariadb.disk_spec_virtual_gb(spec, strict=True),
                f'{spec!r} summed differently in strict mode')

    def test_strict_refuses_what_the_default_counts_as_zero(self):
        # The scheduler sums a request which has not been admitted yet,
        # where a size nothing can read is not a claim of zero
        # gigabytes. The three places the default warns raise instead.
        for spec in ([{'size': 'banana'}],
                     [{'size': {'gb': 8}}],
                     [{'size': 10}, 'garbage'],
                     {'size': 10},
                     None):
            self.assertRaises(
                ValueError, mariadb.disk_spec_virtual_gb, spec, strict=True)


class ClaimUsageStatementTestCase(base.ShakenFistTestCase):
    """_RECONCILE_CLAIM_USAGE_SQL's shape.

    The behaviour these assertions stand in for is proven against a real
    server in test_mariadb_capacity_reconcile_live.py -- a mock can not
    show that a duplicated placement row counts once. What they do catch
    is somebody editing the statement into a shape that quietly loses
    one of its two load-bearing properties.
    """

    def test_placements_are_deduplicated_by_instance(self):
        text = str(mariadb._RECONCILE_CLAIM_USAGE_SQL)
        # A namespace quota must charge an instance once however many
        # placement rows point at it, and a stale INSTANCE_LOCATION row
        # left behind by a lost node is how it gets two.
        self.assertIn('SELECT DISTINCT r.target_uuid', text)

    def test_claims_without_instances_are_zeroed_not_skipped(self):
        text = str(mariadb._RECONCILE_CLAIM_USAGE_SQL)
        # An inner join would leave a claim whose namespace has no
        # instances at whatever its counters last were, forever.
        self.assertIn('UPDATE namespace_claims c\n      LEFT JOIN', text)
        self.assertIn('c.used_cpus = COALESCE(u.used_cpus, 0)', text)
        self.assertIn('c.used_memory_mb = COALESCE(u.used_memory_mb, 0)',
                      text)
        self.assertIn('c.used_disk_gb = COALESCE(u.used_disk_gb, 0)', text)

    def test_the_peak_is_raised_and_never_written_flat(self):
        text = str(mariadb._RECONCILE_CLAIM_USAGE_SQL)
        # The reconcile statement's one dangerous line. Written as
        # ``c.peak_used_cpus = COALESCE(u.used_cpus, 0)`` this statement
        # would pass every single-pass test and discard the peak of
        # every real workload within five minutes of it being reached,
        # because this pass runs every five minutes and a CI job deletes
        # its instances before anybody asks what it used.
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                'GREATEST(\n'
                f'               c.peak_used_{dimension}, '
                f'COALESCE(u.used_{dimension}, 0))', text)
        # And it is raised towards the recomputed ground truth, not
        # towards whatever this statement is about to write into
        # used_*: the only column of the target the mark reads is
        # itself, which is what makes the SET order here immaterial.
        self.assertNotIn('GREATEST(\n               c.peak_used_cpus, '
                         'c.used_cpus)', text)

    def test_every_coverage_state_has_its_usage_recomputed(self):
        text = str(mariadb._RECONCILE_CLAIM_USAGE_SQL)
        # used_* is published as what the claim's namespace holds right
        # now, so an expired claim left out of this statement keeps
        # whatever it last held while active -- a number an operator
        # reads on claim show, and one which is not even the figure at
        # the moment the claim lapsed, because the expiry sweep runs in
        # step (1) of the very pass which then skipped it.
        self.assertIn("WHERE c.state IN ('active', 'expired')", text)
        for state in mariadb.CLAIM_COVERAGE_STATES:
            self.assertIn(f"'{state}'", text.split('WHERE c.state IN')[1],
                          f'coverage state {state} is not recomputed')

    def test_the_peak_only_rises_while_the_claim_is_active(self):
        text = str(mariadb._RECONCILE_CLAIM_USAGE_SQL)
        # The counterpart to recomputing an expired claim's used_*: a
        # lapsed claim's namespace draws on the cluster's unclaimed
        # side, so raising the mark towards that usage would credit the
        # claim with room it never covered -- and the mark is what the
        # claim's replacement is sized from.
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f"c.peak_used_{dimension} = IF(c.state = 'active', "
                f'GREATEST(\n               c.peak_used_{dimension}, '
                f'COALESCE(u.used_{dimension}, 0)),\n'
                f'               c.peak_used_{dimension})', text)

    def test_same_ground_truth_conventions_as_the_node_query(self):
        text = str(mariadb._RECONCILE_CLAIM_USAGE_SQL)
        # Pitfall 6 again: the dashed reference-side uuid is transformed
        # so the join lands on the undashed instances primary key, while
        # object_states.object_uuid is dashed and compares directly.
        self.assertIn("REPLACE(p.target_uuid, '-', '')", text)
        self.assertIn('s.object_uuid = p.target_uuid', text)
        self.assertIn('JSON_TABLE', text)
        self.assertIn("JSON_TYPE(i2.disk_spec) = 'ARRAY'", text)
        self.assertIn('s.state_value IS NULL', text)
        self.assertIn("s.state_value != 'deleted'", text)

    def test_reference_params_spell_each_convention(self):
        # Shared with _reconcile_fetch_usage(), so both aggregations
        # agree on which column holds a member name and which a value.
        self.assertEqual({
            'instance_object_type': 'INSTANCE',
            'instance_ref_type': 'instance',
            'node_object_type': 'node',
            'instance_location': 'instance_location',
        }, mariadb._reconcile_reference_params())


class FetchUsageTestCase(base.ShakenFistTestCase):
    """_reconcile_fetch_usage() statement shape and row folding."""

    def test_query_uses_dashed_undashed_transform_and_json_table(self):
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = []
        mariadb._reconcile_fetch_usage(conn)

        stmt, params = conn.execute.call_args.args
        text = str(stmt)
        # Pitfall 6: the reference-side dashed uuid is transformed so
        # the join lands on the instances primary key.
        self.assertIn("REPLACE(r.target_uuid, '-', '')", text)
        self.assertIn('JSON_TABLE', text)
        self.assertIn("JSON_TYPE(i2.disk_spec) = 'ARRAY'", text)
        # Only 'deleted' is excluded; stateless rows count.
        self.assertIn('s.state_value IS NULL', text)
        self.assertIn("s.state_value != 'deleted'", text)
        # Two storage conventions, and each binding must match its
        # column's exactly rather than leaning on a case-insensitive
        # collation: object_states.object_type is a native sa.Enum,
        # which persists member *names*; the object_references type and
        # relationship columns are plain strings written by
        # _direct_record_relationship() as str(member), which for these
        # str-subclass enums is the member *value*. Binding the name
        # against object_references matches under utf8mb4_general_ci
        # and silently returns zero rows under utf8mb4_bin (the live
        # suite runs under utf8mb4_bin to catch exactly that).
        self.assertEqual('INSTANCE', params['instance_object_type'])
        self.assertEqual('instance', params['instance_ref_type'])
        self.assertEqual('node', params['node_object_type'])
        self.assertEqual('instance_location', params['instance_location'])

    def test_bindings_match_what_the_write_path_stores(self):
        # _direct_record_relationship() writes str(member) into the
        # object_references columns. These str-subclass enums override
        # __str__ to return the member value, so the value is what the
        # columns contain -- pin that here, because if the enums ever
        # stopped overriding __str__ (Python's default str() for a
        # str-mixin enum is 'ObjectType.NODE') the write path and the
        # reconcile bindings would both change character silently.
        self.assertEqual(ObjectType.NODE.value, str(ObjectType.NODE))
        self.assertEqual(ObjectType.INSTANCE.value,
                         str(ObjectType.INSTANCE))
        self.assertEqual(RelationshipType.INSTANCE_LOCATION.value,
                         str(RelationshipType.INSTANCE_LOCATION))

    def test_folds_rows_and_skips_malformed_node_uuid(self):
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = [
            SimpleNamespace(
                node_uuid='11111111-1111-1111-1111-111111111111',
                namespace='ns1', used_cpus=3, used_memory_mb=2560,
                used_disk_gb=30),
            SimpleNamespace(
                node_uuid='not-a-uuid', namespace='ns1', used_cpus=1,
                used_memory_mb=1, used_disk_gb=1),
        ]
        usage = mariadb._reconcile_fetch_usage(conn)
        self.assertEqual(
            {(UUID('11111111-1111-1111-1111-111111111111'), 'ns1'):
             (3, 2560, 30)}, usage)


class FetchHeldTestCase(base.ShakenFistTestCase):
    """_reconcile_fetch_held() statement shape and row folding.

    The arithmetic these assertions stand in for is proven against a
    real server in test_mariadb_capacity_reconcile_live.py, which is
    the only place a join that matches nothing can be told from one
    that matches: a mocked connection returns the rows the test handed
    it whatever the join says. What they catch is somebody editing the
    statement into a shape that quietly loses one of its properties.
    """

    def _statement(self):
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = []
        mariadb._reconcile_fetch_held(conn)
        stmt, params = conn.execute.call_args.args
        return str(stmt), params

    def test_the_residue_is_the_hold_less_the_consuming_request(self):
        text, _ = self._statement()
        # A consumption charges the instance's request to used_*, so
        # what a hold still contributes is the difference. Summing the
        # hold's whole size instead would count a consumed booking
        # twice over, once in each counter.
        self.assertIn('SUM(GREATEST(0, h.cpus - COALESCE(i.cpus, 0)))', text)
        self.assertIn(
            'SUM(GREATEST(0, h.memory_mb - COALESCE(i.memory, 0)))', text)
        self.assertIn(
            'SUM(GREATEST(0, h.disk_gb - COALESCE(d.disk_gb, 0)))', text)
        # LEFT, so an unconsumed hold's residue is its whole size out
        # of that same expression rather than a second case.
        self.assertIn('LEFT JOIN instances i\n        ON i.uuid = '
                      'h.instance_uuid', text)

    def test_an_over_consuming_hold_can_not_cancel_another_booking(self):
        text, _ = self._statement()
        # The clamp is per hold rather than per node. Clamping the
        # total would let one instance that consumed more than was
        # booked for it eat a different claim's booking on the same
        # node, and a negative residue would also subtract back out
        # room used_* has already counted in full.
        self.assertEqual(3, text.count('GREATEST(0, '))

    def test_the_uuid_comparisons_use_the_form_both_tables_store(self):
        text, _ = self._statement()
        # Every uuid joined here is an undashed CHAR(32), unlike the
        # dashed object_references columns the usage query has to
        # transform, so these comparisons are direct. A REPLACE() here
        # would be that pitfall in reverse and exactly as silent: the
        # join would match nothing, and nothing matching is how the
        # fold is told that no node holds anything.
        self.assertNotIn('REPLACE(', text)
        self.assertIn('ON c.uuid = h.claim_uuid', text)
        self.assertIn('ON i.uuid = h.instance_uuid', text)
        self.assertIn('ON d.instance_uuid = h.instance_uuid', text)

    def test_a_deleted_instance_stops_netting_out_of_the_residue(self):
        text, params = self._statement()
        # Issue 5390. The usage fold counts an instance only while its
        # state is not 'deleted', so the residue must stop subtracting
        # it at the same moment or ``used + held`` understates the node
        # by one instance for the whole of the delete backlog -- long
        # enough to admit another namespace into room this claim is
        # still owed. Spelt identically on both joins it guards so the
        # pair is found together.
        condition = "AND (s.state_value IS NULL OR s.state_value != 'deleted')"
        self.assertEqual(2, text.count(condition))
        self.assertIn(
            'LEFT JOIN instances i\n        ON i.uuid = h.instance_uuid\n'
            '       ' + condition, text)
        self.assertIn(
            'ON d.instance_uuid = h.instance_uuid\n       ' + condition, text)
        # On the joins and not in the WHERE clause: a hold whose
        # instance is deleted contributes its whole size here, not
        # nothing at all.
        self.assertNotIn(condition.replace('AND ', 'WHERE '), text)
        # Bound from the helper the usage fold binds from, because the
        # two statements must agree about which instances count and the
        # enum has two spellings that differ only in case.
        self.assertEqual(
            mariadb._reconcile_reference_params()['instance_object_type'],
            params['instance_object_type'])

    def test_the_state_join_reassembles_the_dashed_uuid(self):
        text, _ = self._statement()
        # object_states is the one table joined here whose object_uuid
        # is the dashed 36-character form, so this is pitfall 6 run
        # backwards: the hold's undashed uuid is reassembled rather than
        # object_uuid being stripped. REPLACE() on object_uuid would
        # read the same and scan, where a per-row constant leaves
        # (object_type, object_uuid) usable as the primary key it is.
        self.assertIn("CONCAT_WS('-',", text)
        self.assertIn('SUBSTRING(h.instance_uuid, 1, 8)', text)
        self.assertIn('SUBSTRING(h.instance_uuid, 21, 12)', text)
        self.assertIn('AND s.object_type = :instance_object_type', text)
        self.assertNotIn('REPLACE(s.object_uuid', text)
        # And the state join has to come before the two joins whose
        # conditions read s.state_value, or the name does not resolve.
        self.assertLess(text.index('LEFT JOIN object_states s'),
                        text.index('LEFT JOIN instances i'))

    def test_disk_is_aggregated_exactly_as_recomputed_usage_is(self):
        text, _ = self._statement()
        usage = str(mariadb._RECONCILE_USAGE_SQL)
        # The two halves of ``used + held`` are only consistent while
        # both derive one instance's disk the same way, down to the
        # malformed-document handling and the rounding.
        for fragment in ("JSON_TABLE(i2.disk_spec, '$[*]'",
                         "DEFAULT '0' ON EMPTY",
                         "DEFAULT '0' ON ERROR",
                         "JSON_TYPE(i2.disk_spec) = 'ARRAY'",
                         'COALESCE(SUM(jt.size_gb), 0) AS disk_gb'):
            self.assertIn(fragment, text)
            self.assertIn(fragment, usage)

    def test_only_an_active_claims_holds_are_counted(self):
        text, params = self._statement()
        # An inner join, so a hold whose claim row has gone counts
        # towards nothing, and the state filter excludes a claim that
        # lapsed since the last pass. An expired claim's limits are not
        # in claimed_*, so there is no aggregate left for its bookings
        # to sit inside.
        self.assertIn('JOIN namespace_claims c\n        ON c.uuid = '
                      'h.claim_uuid', text)
        self.assertIn('WHERE c.state = :claim_state', text)
        self.assertEqual('active', params['claim_state'])

    def test_grouped_by_node_and_displaced_holds_excluded(self):
        text, _ = self._statement()
        self.assertIn('AND h.node_uuid IS NOT NULL', text)
        self.assertIn('GROUP BY h.node_uuid', text)

    def test_folds_rows_and_skips_malformed_node_uuid(self):
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = [
            SimpleNamespace(
                node_uuid='11111111-1111-1111-1111-111111111111',
                held_cpus=3, held_memory_mb=2560, held_disk_gb=30),
            SimpleNamespace(node_uuid='not-a-uuid', held_cpus=1,
                            held_memory_mb=1, held_disk_gb=1),
        ]
        self.assertEqual(
            {UUID('11111111-1111-1111-1111-111111111111'): (3, 2560, 30)},
            mariadb._reconcile_fetch_held(conn))


class FetchDemandTestCase(base.ShakenFistTestCase):
    """_reconcile_fetch_demand() statement shape and decay folding."""

    def test_zero_window_skips_query(self):
        conn = mock.MagicMock()
        self.assertEqual({}, mariadb._reconcile_fetch_demand(
            conn, 1000.0, 2.5, 0))
        conn.execute.assert_not_called()

    def test_query_uses_dashed_undashed_transform_and_window(self):
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = []
        mariadb._reconcile_fetch_demand(conn, 1000.0, 2.5, 600)

        text, params = _compiled(conn.execute.call_args.args[0])
        self.assertIn(
            'replace(object_references.target_uuid', text.lower())
        self.assertIn('object_references.created >', text)
        # The window cutoff is now - decay = 1000 - 600.
        self.assertIn(400.0, params.values())

    def test_folds_decayed_contributions(self):
        node = '11111111-1111-1111-1111-111111111111'
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = [
            SimpleNamespace(source_uuid=node, created=1000.0, cpus=4),
            SimpleNamespace(source_uuid=node, created=700.0, cpus=4),
            SimpleNamespace(source_uuid='not-a-uuid', created=1000.0,
                            cpus=4),
        ]
        demand = mariadb._reconcile_fetch_demand(conn, 1000.0, 2.5, 600)
        # age 0 contributes 4 x 2.5 = 10; age 300 contributes 5.
        self.assertEqual({UUID(node): 15.0}, demand)


class ReconcileEmptyClusterTestCase(base.ShakenFistTestCase):
    """An empty cluster completes and returns zero counts."""

    ZERO_CLUSTER = {
        'total_cpus': 0, 'total_memory_mb': 0, 'total_disk_gb': 0,
        'claimed_cpus': 0, 'claimed_memory_mb': 0, 'claimed_disk_gb': 0,
        'unclaimed_used_cpus': 0, 'unclaimed_used_memory_mb': 0,
        'unclaimed_used_disk_gb': 0,
    }

    def _run_empty(self):
        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.return_value.fetchall.return_value = []
        conn.execute.return_value.rowcount = 0
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        return result, conn

    def test_empty_cluster_returns_zero_counts(self):
        result, conn = self._run_empty()
        self.assertEqual({
            'success': True,
            'nodes_added': 0,
            'nodes_removed': 0,
            'claims_expired': 0,
            'nodes': [],
            'cluster': self.ZERO_CLUSTER,
            # No node lost a capacity row, because there were none to
            # lose, so no booking moved.
            'replaced_holds': [],
            'displaced_holds': [],
            # And no node has counters to stand over a limit.
            'overbooked_nodes': [],
        }, result)
        conn.commit.assert_called_once()

    def test_claim_expiry_update_shape(self):
        _, conn = self._run_empty()
        # The expiry sweep is the first statement of the pass.
        text, params = _compiled(conn.execute.call_args_list[0].args[0])
        self.assertIn('UPDATE namespace_claims', text)
        self.assertIn('expires_at < now()', text)
        self.assertEqual('active', params['state_1'])
        self.assertEqual('expired', params['state'])

    def test_cluster_singleton_upsert_shape(self):
        _, conn = self._run_empty()
        upserts = []
        for call in conn.execute.call_args_list:
            stmt = call.args[0]
            if isinstance(stmt, sa.sql.expression.Insert):
                upserts.append(_compiled(stmt))
        self.assertEqual(1, len(upserts))
        text, params = upserts[0]
        self.assertIn('INSERT INTO cluster_capacity', text)
        self.assertIn('ON DUPLICATE KEY UPDATE', text)
        self.assertEqual(1, params['id'])
        self.assertEqual(0, params['total_cpus'])
        self.assertEqual(0, params['unclaimed_used_disk_gb'])

    def test_operational_error_returns_none(self):
        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = OperationalError(
            'stmt', {}, Exception('boom'))
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine):
            self.assertIsNone(
                mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0))

    def test_integrity_error_returns_none(self):
        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = IntegrityError('stmt', {}, Exception('x'))
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine):
            self.assertIsNone(
                mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0))


class ReconcileTransientRetryTestCase(base.ShakenFistTestCase):
    """The pass is retried whole, like every sibling transaction.

    The pass opens its read view at the expiry UPDATE and then rewrites
    capacity rows a concurrent admission may have moved, which is the
    shape that aborts with ER_CHECKREAD (1020) under
    innodb_snapshot_isolation rather than blocking. Nothing partial is
    left behind by the rollback, so re-running it is cheap and correct.
    """

    def _run_with_errors(self, errors):
        """Run the pass, failing attempt N with errors[N].

        A fresh connection per attempt, because that is what the pass
        takes: the retry wrapper re-runs the whole function, engine
        connect included.
        """
        attempts = []
        mock_engine = mock.MagicMock()

        def _connect():
            attempt = len(attempts)
            attempts.append(attempt)
            conn = mock.MagicMock()
            conn.execute.return_value.fetchall.return_value = []
            conn.execute.return_value.rowcount = 0
            if attempt < len(errors):
                conn.execute.side_effect = errors[attempt]
            ctx = mock.MagicMock()
            ctx.__enter__.return_value = conn
            return ctx

        mock_engine.connect.side_effect = _connect
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine):
            with mock.patch('shakenfist.mariadb.time.sleep'):
                result = mariadb._direct_reconcile_scheduler_capacity(
                    2.5, 600, 1.0)
        return result, len(attempts)

    def test_a_transient_abort_is_retried_and_the_pass_completes(self):
        result, attempts = self._run_with_errors([_operational_error(1020)])
        self.assertIsNotNone(result)
        self.assertTrue(result['success'])
        self.assertEqual(2, attempts)

    def test_every_transient_errno_is_retried(self):
        for errno in (1213, 1205, 1020):
            result, attempts = self._run_with_errors(
                [_operational_error(errno)])
            self.assertIsNotNone(
                result, f'{errno} should have been retried')
            self.assertEqual(2, attempts)

    def test_retries_are_bounded_and_then_the_pass_is_skipped(self):
        result, attempts = self._run_with_errors(
            [_operational_error(1213)] * 10)
        # A skipped pass, not an exception: the next pass recomputes
        # every counter from ground truth.
        self.assertIsNone(result)
        self.assertEqual(mariadb._TRANSACTION_MAX_ATTEMPTS, attempts)

    def test_a_real_error_is_not_retried(self):
        result, attempts = self._run_with_errors([_operational_error(1146)])
        self.assertIsNone(result)
        self.assertEqual(1, attempts)


NODE1 = UUID('11111111-1111-1111-1111-111111111111')
NODE2 = UUID('22222222-2222-2222-2222-222222222222')
NODE3 = UUID('33333333-3333-3333-3333-333333333333')
NODE4 = UUID('44444444-4444-4444-4444-444444444444')
NODE5 = UUID('55555555-5555-5555-5555-555555555555')
CLAIM1 = UUID('cccccccc-cccc-cccc-cccc-cccccccccccc')
CLAIM2 = UUID('dddddddd-dddd-dddd-dddd-dddddddddddd')
HOLD1 = UUID('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa1')
HOLD2 = UUID('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa2')
HOLD3 = UUID('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa3')


def _metrics_row(node_uuid, cpu_schedulable=None, memory_max=None,
                 memory_reserved_mb=None, disk_free_instances=None,
                 disk_reservation_gb=None):
    return SimpleNamespace(
        node_uuid=node_uuid, cpu_schedulable=cpu_schedulable,
        memory_max=memory_max, memory_reserved_mb=memory_reserved_mb,
        disk_free_instances=disk_free_instances,
        disk_reservation_gb=disk_reservation_gb)


def _is_non_hypervisor_query(text):
    """Is this the node_metrics query for confirmed non-hypervisors?

    The reconciler issues three node_metrics selects: the capacity
    columns for hypervisors with fresh metrics, the uuids of nodes known
    not to be hypervisors, and the uuids of nodes with any fresh row at
    all. The first two are told apart by the polarity of the
    is_hypervisor predicate.
    """
    return 'is_hypervisor IS false' in text


def _is_fresh_metrics_query(text):
    """Is this the node_metrics query for the fresh-row set?

    Distinguished from the capacity-columns query (which also filters
    on freshness) by having no is_hypervisor predicate: the fresh set
    deliberately includes rows whose is_hypervisor is still NULL so the
    mid-upgrade retention behaviour is preserved.
    """
    return 'node_metrics.timestamp >' in text and 'is_hypervisor' not in text


def _deleted_row_count(stmt):
    """How many node uuids does a capacity DELETE actually name?

    The IN list binds as one expanding parameter, so this is the length
    of that list -- what a real database would report as the rowcount
    given the fixture's rows all exist.
    """
    params = stmt.compile(dialect=MYSQL_DIALECT).params
    for value in params.values():
        if isinstance(value, (list, tuple)):
            return len(value)
    return len(params)


def _capacity_row(node_uuid, limit_cpus, limit_memory_mb, limit_disk_gb,
                  used_cpus=0, used_memory_mb=0, used_disk_gb=0,
                  held_cpus=0, held_memory_mb=0, held_disk_gb=0):
    return SimpleNamespace(
        node_uuid=node_uuid, limit_cpus=limit_cpus,
        limit_memory_mb=limit_memory_mb, limit_disk_gb=limit_disk_gb,
        used_cpus=used_cpus, used_memory_mb=used_memory_mb,
        used_disk_gb=used_disk_gb, held_cpus=held_cpus,
        held_memory_mb=held_memory_mb, held_disk_gb=held_disk_gb,
        expected_demand=0.0, updated_at=None)


def _hold_row(uuid, claim_uuid, node_uuid, cpus=2, memory_mb=2048,
              disk_gb=20, instance_uuid=None, created_at=1799000000.0,
              displaced_from=None):
    """A hold row in the shape _hold_select() projects."""
    return SimpleNamespace(
        uuid=uuid, claim_uuid=claim_uuid, namespace='ns1', cpus=cpus,
        memory_mb=memory_mb, disk_gb=disk_gb, node_uuid=node_uuid,
        displaced_from=displaced_from, instance_uuid=instance_uuid,
        created_at=created_at, updated_at=created_at)


def _hold_row_dict(uuid, claim_uuid=CLAIM1, node_uuid=NODE3, cpus=2,
                   memory_mb=2048, disk_gb=20, instance_uuid=None,
                   created_at=1799000000.0, displaced_from=None):
    """A hold in the dict form every reader of a hold row sees.

    Built by handing a projected row to the real converter rather than
    by writing the dict out, so a change to either stays one change.
    """
    return mariadb._hold_row_to_dict(_hold_row(
        uuid, claim_uuid, node_uuid, cpus=cpus, memory_mb=memory_mb,
        disk_gb=disk_gb, instance_uuid=instance_uuid,
        created_at=created_at, displaced_from=displaced_from))


def _consuming_instance_row(uuid, cpus=2, memory_mb=2048, disk_gb=20):
    """A row in the shape the consuming-allocation read projects.

    ``disk_spec`` is the JSON text its LONGTEXT column really hands
    back, which the sum has to decode before it can add anything up.
    """
    return SimpleNamespace(uuid=uuid, cpus=cpus, memory=memory_mb,
                           disk_spec=json.dumps([{'size': disk_gb}]))


def _held_row(node_uuid, cpus=0, memory_mb=0, disk_gb=0):
    """A row in the shape the booked-counter fold projects.

    One row per node, already summed and already net of whatever the
    consuming instances asked for: the residue arithmetic is the
    statement's, and is proven against a real server in the live
    suite. What a mocked fixture can show is what the pass does with
    the answer.
    """
    return SimpleNamespace(
        node_uuid=node_uuid, held_cpus=cpus, held_memory_mb=memory_mb,
        held_disk_gb=disk_gb)


class _ReconcileRouterMixin:
    """Routes a mocked connection's execute() calls to canned rows.

    A reconcile pass issues a fixed sequence of reads; each test sets the
    rows it wants each of them to return and this dispatches on the
    compiled statement text.
    """

    def _fake_result(self, rows=None, rowcount=0):
        result = mock.MagicMock()
        result.fetchall.return_value = rows or []
        result.rowcount = rowcount
        return result

    def _route(self, stmt, *args, **kwargs):
        try:
            text = str(stmt.compile(dialect=MYSQL_DIALECT))
        except AttributeError:
            text = str(stmt)

        # Every statement, in order, so a test can assert that a pass
        # issued one and what shape it had. self.executed below is the
        # narrower record of the ones no branch here answers.
        if not hasattr(self, 'all_statements'):
            self.all_statements = []
        self.all_statements.append((text, stmt))

        if 'UPDATE namespace_claims' in text and 'expires_at' in text:
            return self._fake_result(rowcount=3)
        # The allocations of the instances consuming the bookings a
        # lapsed claim leaves behind, told apart by the one column
        # nothing else here projects.
        if 'instances.disk_spec' in text:
            return self._fake_result(
                rows=getattr(self, 'instance_rows', []))
        # The hold branches come before the claims one, because a hold
        # read filters on the claims table in a subquery and would
        # otherwise be answered with claim rows.
        if 'DELETE FROM namespace_claim_holds' in text:
            return self._fake_result(
                rowcount=len(getattr(self, 'hold_rows', [])))
        # The guarded move of one booking off a node which is losing
        # its capacity row. A real server answers 1 when the row is
        # still where the read found it and unconsumed, which is what a
        # fixture that has not asked for a lost race wants.
        if 'UPDATE namespace_claim_holds' in text:
            return self._fake_result(
                rowcount=getattr(self, 'hold_move_rowcount', 1))
        # The read of those bookings, told apart from the lapsed-claim
        # read by the predicate only it carries: a consumed booking is
        # never moved, so this is the one hold read that asks for
        # unconsumed rows.
        if 'namespace_claim_holds.instance_uuid IS NULL' in text:
            return self._fake_result(
                rows=getattr(self, 'departing_hold_rows', []))
        # The booked-counter fold reads the same table as the
        # lapsed-hold read, so it has to be told apart from it before
        # that branch answers with whole hold rows -- which the fold
        # would then try to read held_cpus off. The projection is what
        # distinguishes them.
        if 'held_cpus' in text and 'namespace_claim_holds' in text:
            return self._fake_result(rows=getattr(self, 'held_rows', []))
        if 'FROM namespace_claim_holds' in text:
            return self._fake_result(rows=getattr(self, 'hold_rows', []))
        if 'UPDATE scheduler_node_capacity' in text:
            # The held_* decrement a lapsed claim's release makes. A
            # match, so the clamp form never runs in these fixtures.
            return self._fake_result(rowcount=1)
        if 'DELETE FROM scheduler_node_capacity' in text:
            # Report the number of uuids the statement actually names, so
            # nodes_removed assertions test the reconciler's removal set
            # rather than a hardcoded number the fixture cannot produce.
            return self._fake_result(rowcount=_deleted_row_count(stmt))
        if 'FROM scheduler_node_capacity' in text:
            return self._fake_result(rows=self.previous_rows)
        if 'FROM node_metrics' in text:
            if _is_non_hypervisor_query(text):
                return self._fake_result(rows=self.non_hypervisor_rows)
            if _is_fresh_metrics_query(text):
                return self._fake_result(rows=self.fresh_metrics_rows)
            return self._fake_result(rows=self.metrics_rows)
        if 'FROM nodes' in text:
            return self._fake_result(rows=self.node_rows)
        if 'FROM object_states' in text:
            return self._fake_result(rows=self.active_rows)
        if 'FROM namespace_claims' in text:
            return self._fake_result(rows=self.claim_rows)
        self.executed.append((text, stmt))
        return self._fake_result()


class ReconcileScenarioTestCase(_ReconcileRouterMixin, base.ShakenFistTestCase):
    """A populated pass: add, keep-on-NULL-metrics, remove, claims."""

    def _run_scenario(self):
        # node1: fresh metrics, active, no previous row -> added.
        # node2: previous row, metrics row with NULL capacity columns
        #        -> limits kept, usage refreshed.
        # node3: previous row, no metrics row, not in nodes -> removed.
        # node4: previous row, has metrics, but not in the active state
        #        set (deleted) -> removed.
        # node5: metrics row but not active -> never inserted.
        self.previous_rows = [
            _capacity_row(NODE2, 10, 1000, 50, used_cpus=5,
                          used_memory_mb=500, used_disk_gb=10),
            _capacity_row(NODE3, 1, 1, 1),
            _capacity_row(NODE4, 1, 1, 1),
        ]
        self.metrics_rows = [
            _metrics_row(NODE1, cpu_schedulable=14, memory_max=64243,
                         memory_reserved_mb=4096,
                         disk_free_instances=803469852672,
                         disk_reservation_gb=20),
            _metrics_row(NODE2),
            _metrics_row(NODE4, cpu_schedulable=1, memory_max=1,
                         memory_reserved_mb=0, disk_free_instances=GiB,
                         disk_reservation_gb=0),
            _metrics_row(NODE5, cpu_schedulable=1, memory_max=1,
                         memory_reserved_mb=0, disk_free_instances=GiB,
                         disk_reservation_gb=0),
        ]
        self.node_rows = [
            SimpleNamespace(uuid=NODE1), SimpleNamespace(uuid=NODE2),
            SimpleNamespace(uuid=NODE4), SimpleNamespace(uuid=NODE5)]
        self.active_rows = [
            SimpleNamespace(object_uuid=str(NODE1)),
            SimpleNamespace(object_uuid=str(NODE2))]
        self.claim_rows = [
            SimpleNamespace(uuid=CLAIM1, namespace='ns1', limit_cpus=8,
                            limit_memory_mb=8192, limit_disk_gb=100,
                            state='active')]
        self.non_hypervisor_rows = []
        # Every node that has a metrics row in this scenario has a
        # fresh one; NODE3 has no metrics row at all, so it is absent
        # here and the freshness rule removes its previous row (as does
        # its absence from nodes).
        self.fresh_metrics_rows = [
            SimpleNamespace(node_uuid=NODE1),
            SimpleNamespace(node_uuid=NODE2),
            SimpleNamespace(node_uuid=NODE4),
            SimpleNamespace(node_uuid=NODE5)]
        self.executed = []

        usage = {
            (NODE1, 'ns1'): (2, 2048, 30),
            (NODE1, 'ns2'): (4, 4096, 8),
            (NODE2, 'ns2'): (1, 1024, 5),
            # Stranded on a node that ends the pass without a capacity
            # row (node3 is removed): counts toward nothing at cluster
            # scope, so the singleton stays a closed accounting over the
            # schedulable cluster.
            (NODE3, 'ns2'): (7, 7168, 70),
        }
        demand = {NODE1: 10.0}

        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = self._route
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_usage',
                           return_value=usage), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_demand',
                           return_value=demand), \
                mock.patch.object(mariadb.config,
                                  'CPU_OVERCOMMIT_RATIO', 3.0), \
                mock.patch.object(mariadb.config,
                                  'RAM_OVERCOMMIT_RATIO', 3.0):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        return result, conn

    def test_counts_and_reply_rows(self):
        result, _ = self._run_scenario()
        self.assertEqual(1, result['nodes_added'])
        self.assertEqual(2, result['nodes_removed'])
        self.assertEqual(3, result['claims_expired'])

        self.assertEqual(2, len(result['nodes']))
        node1, node2 = result['nodes']

        # node1: fresh limits from metrics. used_disk 38 (30 + 8), so
        # limit_disk = 38 + (floor(748.28) - 20) = 766.
        self.assertEqual({
            'node_uuid': str(NODE1), 'limit_cpus': 42,
            'limit_memory_mb': 188633, 'limit_disk_gb': 766,
            'used_cpus': 6, 'used_memory_mb': 6144, 'used_disk_gb': 38,
            'expected_demand': 10.0, 'delta_used_cpus': 6,
            'delta_used_memory_mb': 6144, 'delta_used_disk_gb': 38,
        }, node1)

        # node2: NULL metrics columns keep the previous limits; usage
        # is refreshed from ground truth and deltas reflect it.
        self.assertEqual({
            'node_uuid': str(NODE2), 'limit_cpus': 10,
            'limit_memory_mb': 1000, 'limit_disk_gb': 50,
            'used_cpus': 1, 'used_memory_mb': 1024, 'used_disk_gb': 5,
            'expected_demand': 0.0, 'delta_used_cpus': -4,
            'delta_used_memory_mb': 524, 'delta_used_disk_gb': -5,
        }, node2)

    def test_cluster_row_sums(self):
        result, _ = self._run_scenario()
        self.assertEqual({
            'total_cpus': 52, 'total_memory_mb': 189633,
            'total_disk_gb': 816,
            # The active ns1 claim's limits.
            'claimed_cpus': 8, 'claimed_memory_mb': 8192,
            'claimed_disk_gb': 100,
            # ns2 has no active claim: (4 + 1, 4096 + 1024, 8 + 5).
            # The (NODE3, ns2) usage is absent because node3 holds no
            # capacity row -- that exclusion is a decision, not an
            # accident (a stranded instance may not inflate the used
            # side of a total its node contributes nothing to).
            'unclaimed_used_cpus': 5, 'unclaimed_used_memory_mb': 5120,
            'unclaimed_used_disk_gb': 13,
        }, result['cluster'])

    def test_removals_and_claim_update_statements(self):
        _, conn = self._run_scenario()

        deletes = [str(call.args[0].compile(dialect=MYSQL_DIALECT))
                   for call in conn.execute.call_args_list
                   if isinstance(call.args[0], sa.sql.expression.Delete)]
        self.assertEqual(1, len(deletes))
        self.assertIn('DELETE FROM scheduler_node_capacity', deletes[0])

        # The per-claim usage recompute is one set-based statement, so
        # the only constructed UPDATE against namespace_claims in the
        # whole pass is the expiry sweep. A regression to one UPDATE per
        # claim -- N round trips holding write locks inside the pass's
        # transaction -- shows up here as a second entry.
        claim_updates = []
        for call in conn.execute.call_args_list:
            stmt = call.args[0]
            if not isinstance(stmt, sa.sql.expression.Update):
                continue
            compiled = stmt.compile(dialect=MYSQL_DIALECT)
            if 'namespace_claims' in str(compiled):
                claim_updates.append(compiled.params)
        self.assertEqual(1, len(claim_updates))
        self.assertEqual('expired', claim_updates[0]['state'])

    def test_claim_usage_recompute_runs_once_with_both_conventions(self):
        _, conn = self._run_scenario()

        recomputes = [
            call for call in conn.execute.call_args_list
            if isinstance(call.args[0], sa.sql.elements.TextClause)
            and 'UPDATE namespace_claims' in str(call.args[0])]
        self.assertEqual(1, len(recomputes),
                         'the per-claim recompute is one statement')

        # The bindings span the same two enum storage conventions as
        # _RECONCILE_USAGE_SQL, and getting one wrong silently matches
        # nothing under a case-sensitive collation rather than erroring.
        params = recomputes[0].args[1]
        self.assertEqual('INSTANCE', params['instance_object_type'])
        self.assertEqual('instance', params['instance_ref_type'])
        self.assertEqual('node', params['node_object_type'])
        self.assertEqual('instance_location', params['instance_location'])

    def test_node_upserts_have_on_duplicate_key_update(self):
        _, conn = self._run_scenario()
        upserts = []
        for call in conn.execute.call_args_list:
            stmt = call.args[0]
            if not isinstance(stmt, sa.sql.expression.Insert):
                continue
            text = str(stmt.compile(dialect=MYSQL_DIALECT))
            if 'scheduler_node_capacity' in text:
                upserts.append(text)
        self.assertEqual(2, len(upserts))
        for text in upserts:
            self.assertIn('ON DUPLICATE KEY UPDATE', text)


class ReconcileHypervisorFilterTestCase(
        _ReconcileRouterMixin, base.ShakenFistTestCase):
    """Only hypervisors get capacity rows (the scheduler's own rule).

    sf-resources publishes metrics from every node whatever its roles, so
    without an is_hypervisor filter a network-only or database-only node
    would get a capacity row and its unschedulable capacity would be
    summed into the cluster totals.
    """

    def _run_roles(self, previous_rows, metrics_rows, non_hypervisor_rows,
                   node_rows, active_rows=None, fresh_metrics_rows=None):
        # Nodes named in node_rows default to active, and nodes with a
        # metrics row default to fresh: these tests are each about one
        # filter, and the state and freshness filters would otherwise
        # mask the one under test (a node with no active state row or
        # no fresh metrics row never qualifies). Tests about the
        # freshness rule itself pass fresh_metrics_rows explicitly.
        self.previous_rows = previous_rows
        self.metrics_rows = metrics_rows
        self.non_hypervisor_rows = non_hypervisor_rows
        self.node_rows = node_rows
        if active_rows is None:
            active_rows = [SimpleNamespace(object_uuid=str(row.uuid))
                           for row in node_rows]
        self.active_rows = active_rows
        if fresh_metrics_rows is None:
            fresh_metrics_rows = [SimpleNamespace(node_uuid=row.node_uuid)
                                  for row in metrics_rows]
        self.fresh_metrics_rows = fresh_metrics_rows
        self.claim_rows = []
        self.executed = []

        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = self._route
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_usage',
                           return_value={}), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_demand',
                           return_value={}), \
                mock.patch.object(mariadb.config,
                                  'CPU_OVERCOMMIT_RATIO', 3.0), \
                mock.patch.object(mariadb.config,
                                  'RAM_OVERCOMMIT_RATIO', 3.0):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        return result, conn

    def test_metrics_select_filters_on_is_hypervisor(self):
        # Both polarities are queried, and the capacity columns only ever
        # come from the hypervisor side.
        _, conn = self._run_roles(
            previous_rows=[], metrics_rows=[], non_hypervisor_rows=[],
            node_rows=[])
        metrics_queries = []
        for call in conn.execute.call_args_list:
            try:
                text = str(call.args[0].compile(dialect=MYSQL_DIALECT))
            except AttributeError:
                continue
            if 'FROM node_metrics' in text:
                metrics_queries.append(text)
        self.assertEqual(3, len(metrics_queries))
        hypervisor = [t for t in metrics_queries
                      if not _is_non_hypervisor_query(t)
                      and not _is_fresh_metrics_query(t)]
        self.assertEqual(1, len(hypervisor))
        self.assertIn('is_hypervisor IS true', hypervisor[0])
        self.assertIn('cpu_schedulable', hypervisor[0])
        # The capacity columns are also gated on metrics freshness, so a
        # node whose resources daemon died stops contributing.
        self.assertIn('node_metrics.timestamp >', hypervisor[0])
        # The fresh set is expressed positively (membership, not a
        # stale-set subtraction, so a node with no metrics row at all
        # is excluded) and deliberately has no is_hypervisor predicate,
        # so a fresh row whose is_hypervisor is still NULL mid-upgrade
        # keeps qualifying for the no-evidence retention.
        fresh = [t for t in metrics_queries if _is_fresh_metrics_query(t)]
        self.assertEqual(1, len(fresh))

    def test_non_hypervisor_gets_no_capacity_row(self):
        # NODE1 is a hypervisor, NODE2 is a network-only node: it has a
        # metrics row with perfectly good capacity columns, but the
        # hypervisor query never returns it.
        result, _ = self._run_roles(
            previous_rows=[],
            metrics_rows=[
                _metrics_row(NODE1, cpu_schedulable=10, memory_max=1024,
                             memory_reserved_mb=0,
                             disk_free_instances=100 * GiB,
                             disk_reservation_gb=0)],
            non_hypervisor_rows=[SimpleNamespace(node_uuid=NODE2)],
            node_rows=[SimpleNamespace(uuid=NODE1),
                       SimpleNamespace(uuid=NODE2)])

        self.assertEqual([str(NODE1)],
                         [n['node_uuid'] for n in result['nodes']])
        self.assertEqual(1, result['nodes_added'])
        # The cluster totals see only the hypervisor's capacity.
        self.assertEqual(30, result['cluster']['total_cpus'])
        self.assertEqual(3072, result['cluster']['total_memory_mb'])
        self.assertEqual(100, result['cluster']['total_disk_gb'])

    def test_demoted_hypervisor_loses_its_row(self):
        # NODE2 has a capacity row from when it was a hypervisor. It is
        # still a live node, so the not-in-nodes removal rule does not
        # catch it -- the is_hypervisor=False rule must. This is also how
        # rows written before the filter existed are cleaned up.
        result, conn = self._run_roles(
            previous_rows=[_capacity_row(NODE2, 10, 1000, 50)],
            metrics_rows=[],
            non_hypervisor_rows=[SimpleNamespace(node_uuid=NODE2)],
            node_rows=[SimpleNamespace(uuid=NODE2)],
            fresh_metrics_rows=[SimpleNamespace(node_uuid=NODE2)])

        self.assertEqual([], result['nodes'])
        self.assertEqual(1, result['nodes_removed'])
        deletes = [str(call.args[0].compile(dialect=MYSQL_DIALECT))
                   for call in conn.execute.call_args_list
                   if isinstance(call.args[0], sa.sql.expression.Delete)]
        self.assertEqual(1, len(deletes))
        self.assertIn('DELETE FROM scheduler_node_capacity', deletes[0])
        self.assertEqual(0, result['cluster']['total_cpus'])

    def test_null_is_hypervisor_keeps_an_existing_row(self):
        # A metrics row written by a pre-upgrade resources daemon has
        # is_hypervisor NULL, so the node appears in neither polarity of
        # the role query -- but its row is fresh, so it is in the fresh
        # set. That is not evidence of anything, so an existing row
        # keeps its limits rather than being deleted on the strength of
        # a value that has simply not been written yet.
        result, _ = self._run_roles(
            previous_rows=[_capacity_row(NODE2, 10, 1000, 50)],
            metrics_rows=[],
            non_hypervisor_rows=[],
            node_rows=[SimpleNamespace(uuid=NODE2)],
            fresh_metrics_rows=[SimpleNamespace(node_uuid=NODE2)])

        self.assertEqual(1, len(result['nodes']))
        self.assertEqual(str(NODE2), result['nodes'][0]['node_uuid'])
        self.assertEqual(10, result['nodes'][0]['limit_cpus'])
        self.assertEqual(0, result['nodes_removed'])


class ReconcileLapsedHoldReleaseTestCase(
        _ReconcileRouterMixin, base.ShakenFistTestCase):
    """A lapsed claim's shape holds are released by the pass that lapses it.

    A hold is room inside a claim's limits, and the cluster rebuild in
    this same pass sums claimed_* over *active* claims only -- so once a
    claim has expired there is no aggregate left for its bookings to sit
    inside, and the only honest outcome is to give them back. Displacing
    them instead would move a booking into a total that does not count
    the claim it belongs to.
    """

    def _run(self, hold_rows, instance_rows=None):
        self.previous_rows = []
        self.metrics_rows = []
        self.non_hypervisor_rows = []
        self.fresh_metrics_rows = []
        self.node_rows = []
        self.active_rows = []
        self.claim_rows = []
        self.hold_rows = hold_rows
        self.instance_rows = instance_rows or []
        self.executed = []
        self.all_statements = []

        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = self._route
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_usage',
                           return_value={}), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_demand',
                           return_value={}), \
                mock.patch.object(mariadb.config,
                                  'CPU_OVERCOMMIT_RATIO', 3.0), \
                mock.patch.object(mariadb.config,
                                  'RAM_OVERCOMMIT_RATIO', 3.0):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        return result

    def _texts(self, prefix):
        return [text for text, _ in self.all_statements
                if text.startswith(prefix)]

    def test_the_expired_holds_read_follows_the_expiry_update(self):
        # Order matters twice over: the UPDATE is the pass's first
        # statement, which is what the ER_CHECKREAD invariant requires,
        # and it holds the claim rows' locks, so nothing can book
        # against a claim this read is about to find the holds of.
        self.assertEqual(
            [], self._run([_hold_row(UUID(int=1), CLAIM1, NODE1)]).get(
                'nodes'))
        texts = [text for text, _ in self.all_statements]
        expiry = next(index for index, text in enumerate(texts)
                      if text.startswith('UPDATE namespace_claims'))
        read = next(index for index, text in enumerate(texts)
                    if 'FROM namespace_claim_holds' in text
                    and text.startswith('SELECT'))
        self.assertEqual(0, expiry)
        self.assertLess(expiry, read)

    def test_the_read_is_restricted_to_expired_claims(self):
        self._run([])
        # A pass reads this table twice: here, for the rows a lapsed
        # claim left behind, and again for the booked counters. The
        # second one projects held_*, which is what tells them apart.
        [read] = [text for text in self._texts('SELECT')
                  if 'FROM namespace_claim_holds' in text
                  and 'held_cpus' not in text]
        self.assertIn('FROM namespace_claims', read)
        self.assertIn('namespace_claims.state = ', read)

    def test_a_lapsed_holds_node_is_credited_and_its_row_deleted(self):
        self._run([_hold_row(UUID(int=1), CLAIM1, NODE1, cpus=2,
                             memory_mb=2048, disk_gb=20)])

        [decrement] = self._texts('UPDATE scheduler_node_capacity')
        self.assertIn('held_cpus=(scheduler_node_capacity.held_cpus - ',
                      decrement)
        self.assertIn('scheduler_node_capacity.held_cpus >= ', decrement)
        # used_* belongs to the placements the node is hosting and is
        # not what a booking charged.
        self.assertNotIn('used_cpus=', decrement)
        self.assertEqual(1, len(self._texts('DELETE FROM '
                                            'namespace_claim_holds')))

    def test_two_lapsed_holds_on_one_node_are_credited_together(self):
        self._run([_hold_row(UUID(int=1), CLAIM1, NODE1, cpus=2),
                   _hold_row(UUID(int=2), CLAIM1, NODE1, cpus=3)])

        statements = [stmt for text, stmt in self.all_statements
                      if text.startswith('UPDATE scheduler_node_capacity')]
        self.assertEqual(1, len(statements))
        params = statements[0].compile(dialect=MYSQL_DIALECT).params
        self.assertIn(5, params.values())

    def test_a_pass_with_no_lapsed_holds_touches_no_hold_row(self):
        self._run([])
        self.assertEqual([], self._texts('UPDATE scheduler_node_capacity'))
        self.assertEqual(
            [], self._texts('DELETE FROM namespace_claim_holds'))

    def test_a_lapsed_consumed_bookings_credit_is_its_residue(self):
        # Only part of a consumed booking is in held_*: the consuming
        # instance's request moved into used_* when it was admitted and
        # the sweep does not touch that, so crediting the whole size
        # would take room off the node the booking is not charging it
        # for. This pass restates held_* from the fold a few statements
        # later, which is why the amount rather than the resulting
        # counter is what there is to assert.
        instance = UUID(int=9)
        self._run([_hold_row(UUID(int=1), CLAIM1, NODE1, cpus=8,
                             memory_mb=8192, disk_gb=80,
                             instance_uuid=instance)],
                  instance_rows=[_consuming_instance_row(
                      instance, cpus=2, memory_mb=2048, disk_gb=20)])

        [decrement] = [stmt for text, stmt in self.all_statements
                       if text.startswith('UPDATE scheduler_node_capacity')]
        params = decrement.compile(dialect=MYSQL_DIALECT).params
        self.assertEqual(
            [6, 6144, 60], [params['held_cpus_1'], params['held_memory_mb_1'],
                            params['held_disk_gb_1']])

    def test_the_allocation_read_follows_the_expiry_update(self):
        # The pass has no probe connection outside a write transaction
        # to read on, so this read rides on its own -- legal only
        # because the pass has already written by then.
        instance = UUID(int=9)
        self._run([_hold_row(UUID(int=1), CLAIM1, NODE1,
                             instance_uuid=instance)],
                  instance_rows=[_consuming_instance_row(instance)])
        texts = [text for text, _ in self.all_statements]
        read = next(index for index, text in enumerate(texts)
                    if 'instances.disk_spec' in text)
        self.assertEqual(0, next(
            index for index, text in enumerate(texts)
            if text.startswith('UPDATE namespace_claims')))
        self.assertLess(0, read)

    def test_a_pass_with_nothing_consumed_reads_no_allocation(self):
        self._run([_hold_row(UUID(int=1), CLAIM1, NODE1)])
        self.assertEqual(
            [], [text for text, _ in self.all_statements
                 if 'instances.disk_spec' in text])


class ReconcileHeldCounterTestCase(
        _ReconcileRouterMixin, base.ShakenFistTestCase):
    """What the pass does with the booked-room fold's answer.

    The counters are a materialisation of the hold rows, so a pass
    states them outright from the fold rather than adjusting whatever
    it found there. That is what makes them trustworthy: a counter that
    drifted, was double counted, or was left behind by a crash between
    two writes is corrected by the next pass instead of persisting
    until an admission is refused room that nothing holds.
    """

    def _run(self, held_rows, previous_rows=None):
        # One schedulable node, NODE1, with fresh metrics: cpu 14 x 3
        # -> 42, memory floor(64243 x 3) - 4096 -> 188633, and
        # limit_disk from the recomputed used_disk of 30 plus
        # floor(803469852672 / GiB) - 20 -> 758.
        self.previous_rows = previous_rows or []
        self.metrics_rows = [
            _metrics_row(NODE1, cpu_schedulable=14, memory_max=64243,
                         memory_reserved_mb=4096,
                         disk_free_instances=803469852672,
                         disk_reservation_gb=20)]
        self.non_hypervisor_rows = []
        self.fresh_metrics_rows = [SimpleNamespace(node_uuid=NODE1)]
        self.node_rows = [SimpleNamespace(uuid=NODE1)]
        self.active_rows = [SimpleNamespace(object_uuid=str(NODE1))]
        self.claim_rows = []
        self.hold_rows = []
        self.held_rows = held_rows
        self.executed = []
        self.all_statements = []

        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = self._route
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_usage',
                           return_value={(NODE1, 'ns1'): (2, 2048, 30)}), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_demand',
                           return_value={}), \
                mock.patch.object(mariadb.config,
                                  'CPU_OVERCOMMIT_RATIO', 3.0), \
                mock.patch.object(mariadb.config,
                                  'RAM_OVERCOMMIT_RATIO', 3.0):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        return result, conn

    def _capacity_upserts(self, conn):
        """The capacity-row upserts a pass issued, keyed by node uuid."""
        upserts = {}
        for call in conn.execute.call_args_list:
            stmt = call.args[0]
            if not isinstance(stmt, sa.sql.expression.Insert):
                continue
            text, params = _compiled(stmt)
            if 'scheduler_node_capacity' in text:
                upserts[params['node_uuid']] = params
        return upserts

    def test_the_recomputed_counters_are_written_beside_used(self):
        _, conn = self._run([_held_row(NODE1, 6, 6144, 60)])
        params = self._capacity_upserts(conn)[NODE1]
        self.assertEqual(6, params['held_cpus'])
        self.assertEqual(6144, params['held_memory_mb'])
        self.assertEqual(60, params['held_disk_gb'])
        # The same statement, from the same pass, writes both counters.
        self.assertEqual(2, params['used_cpus'])
        self.assertEqual(2048, params['used_memory_mb'])
        self.assertEqual(30, params['used_disk_gb'])

    def test_wrong_counters_are_recomputed_and_not_adjusted(self):
        # The row claims room nobody holds. A pass that adjusted the
        # counter would carry the error forever (and 99 + 6 would be
        # the arithmetic of a pass that added the fold to what it
        # found); a pass that recomputes it states the truth.
        _, conn = self._run(
            [_held_row(NODE1, 6, 6144, 60)],
            previous_rows=[_capacity_row(
                NODE1, 42, 188633, 758, held_cpus=99,
                held_memory_mb=9999, held_disk_gb=999)])
        params = self._capacity_upserts(conn)[NODE1]
        self.assertEqual(6, params['held_cpus'])
        self.assertEqual(6144, params['held_memory_mb'])
        self.assertEqual(60, params['held_disk_gb'])

    def test_a_node_the_fold_says_nothing_about_is_written_as_zero(self):
        # Absent from the fold means nothing is booked there any more,
        # which has to be written rather than skipped: a released or
        # consumed booking disappears from the counters because a pass
        # states them, not because anything decremented them.
        _, conn = self._run([], previous_rows=[_capacity_row(
            NODE1, 42, 188633, 758, held_cpus=99, held_memory_mb=9999,
            held_disk_gb=999)])
        params = self._capacity_upserts(conn)[NODE1]
        self.assertEqual(0, params['held_cpus'])
        self.assertEqual(0, params['held_memory_mb'])
        self.assertEqual(0, params['held_disk_gb'])

    def test_limit_disk_gb_is_unchanged_by_booked_disk(self):
        # The trap this whole arrangement has to avoid. limit_disk_gb
        # is the recomputed drawdown plus the headroom the filesystem
        # reports; if booked disk entered that drawdown the limit would
        # rise by exactly the bookings, and the guard
        # ``used + held + request <= limit`` would collapse into
        # ``request <= headroom`` -- handing every booked gigabyte out a
        # second time to the next create along.
        booked, _ = self._run([_held_row(NODE1, 6, 6144, 500)])
        unbooked, _ = self._run([])

        self.assertEqual(758, booked['nodes'][0]['limit_disk_gb'])
        self.assertEqual(unbooked['nodes'][0]['limit_disk_gb'],
                         booked['nodes'][0]['limit_disk_gb'])
        self.assertEqual(unbooked['cluster']['total_disk_gb'],
                         booked['cluster']['total_disk_gb'])

    def test_a_hold_on_a_node_without_a_capacity_row_is_left_alone(self):
        # NODE3 has no metrics, no nodes row and no state row, so it
        # ends the pass without a capacity row. Its booking contributes
        # to nothing -- the room is still owed to the claim, so the
        # fold neither counts it against a node that has left service
        # nor touches the hold row to say so.
        #
        # This fixture has no previous capacity rows at all, so NODE3
        # is not in the pass's removal set: it is not a node that *lost*
        # a row, which is the only trigger for moving a booking. What
        # the pass does when a row does go is
        # ReconcileHoldReplacementTestCase.
        result, conn = self._run([_held_row(NODE1, 6, 6144, 60),
                                  _held_row(NODE3, 4, 4096, 40)])

        self.assertEqual([str(NODE1)],
                         [node['node_uuid'] for node in result['nodes']])
        self.assertEqual({NODE1}, set(self._capacity_upserts(conn)))
        writes = [text for text, _ in self.all_statements
                  if 'namespace_claim_holds' in text
                  and not text.lstrip().startswith('SELECT')]
        self.assertEqual([], writes)


class ReconcileOverbookingTestCase(
        _ReconcileRouterMixin, base.ShakenFistTestCase):
    """A pass reports a node whose counters stand over one of its limits.

    A ground-truth writer -- the cleaner recording a libvirt domain
    which already exists -- is admitted with the guards off, so it can
    book past whatever a holder had reserved. The guard cannot refuse a
    domain which is already running, and refusing to record it would
    leave the ledger wrong, so the pass records the condition and
    corrects nothing. Nothing is displaced for it.

    The fixture is ReconcileHeldCounterTestCase's, borrowed rather than
    copied because the condition is read off exactly the figures that
    class is about: NODE1's recomputed limits are 42 vCPUs, 188633 MB
    and 758 GB, against a usage of 2 / 2048 / 30.
    """

    _run = ReconcileHeldCounterTestCase._run
    _capacity_upserts = ReconcileHeldCounterTestCase._capacity_upserts

    def test_a_node_inside_its_limits_is_not_reported(self):
        result, _ = self._run([_held_row(NODE1, 6, 6144, 60)])
        self.assertEqual([], result['overbooked_nodes'])

    def test_a_node_exactly_at_its_limit_is_not_overbooked(self):
        # The boundary, and it is the whole of this test: the guard
        # admits used + held + request <= limit, so a node with nothing
        # free refuses the next create without anything having been
        # committed twice. 2 + 40 is exactly 42.
        result, _ = self._run([_held_row(NODE1, 40, 0, 0)])
        self.assertEqual([], result['overbooked_nodes'])

    def test_one_vcpu_past_the_limit_is_reported(self):
        # One more than the case above, which is what makes that case
        # an assertion about the boundary rather than about the fixture.
        result, _ = self._run([_held_row(NODE1, 41, 0, 0)])
        self.assertEqual(
            [{'node_uuid': str(NODE1), 'dimensions': ['cpus']}],
            result['overbooked_nodes'])

    def test_a_node_over_on_every_dimension_is_one_entry(self):
        # One entry per node however many dimensions are over: the news
        # is that this node has been committed past what it has, and
        # the caller events and counts from this list. Three entries
        # would read as three overbooked nodes.
        result, _ = self._run([_held_row(NODE1, 100, 200000, 800)])
        self.assertEqual(
            [{'node_uuid': str(NODE1),
              'dimensions': ['cpus', 'memory_mb', 'disk_gb']}],
            result['overbooked_nodes'])

    def test_the_reported_dimensions_are_the_ones_over(self):
        result, _ = self._run([_held_row(NODE1, 0, 200000, 0)])
        self.assertEqual(['memory_mb'],
                         result['overbooked_nodes'][0]['dimensions'])

    def test_nothing_is_displaced_for_an_overbooking(self):
        # Displacing a holder's booking because somebody else's domain
        # was recorded would punish the holder for it, and the
        # overbooking clears itself as the instances which caused it
        # are deleted. So the pass touches no hold row.
        result, _ = self._run([_held_row(NODE1, 100, 200000, 800)])
        self.assertEqual([], result['displaced_holds'])
        self.assertEqual([], result['replaced_holds'])
        writes = [text for text, _ in self.all_statements
                  if 'namespace_claim_holds' in text
                  and not text.lstrip().startswith('SELECT')]
        self.assertEqual([], writes)

    def test_the_counters_are_still_written_as_the_fold_computed_them(self):
        # Recorded, not corrected: the row says what the fold says, so
        # the next read sees the overbooking rather than a figure
        # clamped to make the ledger look consistent.
        result, conn = self._run([_held_row(NODE1, 41, 0, 0)])
        params = self._capacity_upserts(conn)[NODE1]
        self.assertEqual(41, params['held_cpus'])
        self.assertEqual(2, params['used_cpus'])
        self.assertEqual(42, params['limit_cpus'])
        self.assertEqual(1, len(result['overbooked_nodes']))


class HoldReplacementOrderTestCase(base.ShakenFistTestCase):
    """The order re-placed bookings are tried in, as a sort key.

    Asserted on the comparator rather than only through a pass, because
    the order is the decision: a first-fit-decreasing walk loses the
    fewest bookings, and any other order hands the best remaining room
    to the booking that needs it least.
    """

    def _order(self, rows):
        return [row['uuid'] for row in
                sorted(rows, key=mariadb._hold_replacement_order)]

    def test_largest_first_by_disk_then_memory_then_cpus(self):
        small = _hold_row_dict(HOLD1, cpus=16, memory_mb=16384, disk_gb=10)
        middle = _hold_row_dict(HOLD2, cpus=1, memory_mb=32768, disk_gb=80)
        large = _hold_row_dict(HOLD3, cpus=1, memory_mb=1024, disk_gb=100)
        self.assertEqual(
            [str(HOLD3), str(HOLD2), str(HOLD1)],
            self._order([small, middle, large]))

    def test_disk_outranks_the_other_two_dimensions(self):
        # Disk descends first because it is what runs out first on a
        # hypervisor, so a booking huge in vCPUs and memory is still
        # tried after one with more disk.
        wide = _hold_row_dict(HOLD1, cpus=64, memory_mb=65536, disk_gb=10)
        deep = _hold_row_dict(HOLD2, cpus=1, memory_mb=1024, disk_gb=11)
        self.assertEqual([str(HOLD2), str(HOLD1)], self._order([wide, deep]))

    def test_equal_bookings_go_oldest_first(self):
        # The mirror of the shrink's newest-first release: the bookings
        # a holder has had longest are the ones it is most likely
        # relying on, so a shrink gives back the newest and a
        # re-placement saves the oldest. Taking the newest here is the
        # plausible inversion of the rule, so it has to fail a test
        # that says which end it is.
        newer = _hold_row_dict(HOLD1, created_at=1799000500.0)
        older = _hold_row_dict(HOLD2, created_at=1799000000.0)
        self.assertEqual([str(HOLD2), str(HOLD1)],
                         self._order([newer, older]))

    def test_the_uuid_breaks_a_microsecond_tie(self):
        first = _hold_row_dict(HOLD1, created_at=1799000000.000001)
        second = _hold_row_dict(HOLD2, created_at=1799000000.000001)
        self.assertEqual([str(HOLD1), str(HOLD2)],
                         self._order([second, first]))


class HoldReplacementDestinationTestCase(base.ShakenFistTestCase):
    """Which surviving node a booking is re-placed onto.

    A ledger fit and nothing else: no live check, no affinity and no
    ranking, because the reconciler runs inside sf-database and cannot
    reach the scheduler.
    """

    def _destination(self, free_room, cpus=4, memory_mb=4096, disk_gb=40):
        return mariadb._hold_replacement_destination(
            free_room, {'cpus': cpus, 'memory_mb': memory_mb,
                        'disk_gb': disk_gb})

    def test_nothing_fits_is_nowhere(self):
        self.assertIsNone(self._destination({NODE1: [2, 2048, 20]}))
        self.assertIsNone(self._destination({}))

    def test_a_node_short_on_one_dimension_alone_does_not_fit(self):
        # Every dimension has to fit. A node with room for the vCPUs
        # and the memory but not the disk cannot keep the promise.
        self.assertIsNone(self._destination({NODE1: [40, 40960, 39]}))
        self.assertEqual(NODE1, self._destination({NODE1: [40, 40960, 40]}))

    def test_the_most_free_node_is_chosen_so_a_batch_spreads(self):
        self.assertEqual(NODE2, self._destination({
            NODE1: [40, 40960, 100], NODE2: [8, 8192, 400]}))

    def test_an_overbooked_node_fits_nothing(self):
        # A ground-truth write can leave used + held above a limit, so
        # a free figure can be negative. Such a node is already
        # promising room twice and must not be handed a third promise.
        self.assertIsNone(self._destination({NODE1: [-1, -1, -1]}))

    def test_identical_room_answers_the_same_way_every_time(self):
        # Determinism matters: a destination that followed dictionary
        # order would make a pass's outcome depend on the order the
        # rows were read in.
        room = [40, 40960, 400]
        self.assertEqual(
            NODE1, self._destination({NODE1: list(room), NODE2: list(room)}))
        self.assertEqual(
            NODE1, self._destination({NODE2: list(room), NODE1: list(room)}))


class ReconcileHoldReplacementTestCase(
        _ReconcileRouterMixin, base.ShakenFistTestCase):
    """A node losing its capacity row re-places or displaces its bookings.

    NODE1 and NODE2 are active hypervisors with fresh metrics; NODE3 has
    a previous capacity row and nothing else, so this pass removes it.
    A booking left on NODE3 would be charged to no counter at all, which
    is the condition this pass closes.
    """

    def _run(self, departing_hold_rows, survivors=(NODE1, NODE2),
             usage=None, hold_move_rowcount=1):
        self.previous_rows = [_capacity_row(NODE3, 1, 1, 1)]
        self.metrics_rows = [
            _metrics_row(node, cpu_schedulable=14, memory_max=64243,
                         memory_reserved_mb=4096,
                         disk_free_instances=803469852672,
                         disk_reservation_gb=20) for node in survivors]
        self.non_hypervisor_rows = []
        self.fresh_metrics_rows = [SimpleNamespace(node_uuid=node)
                                   for node in survivors]
        self.node_rows = [SimpleNamespace(uuid=node) for node in survivors]
        self.active_rows = [SimpleNamespace(object_uuid=str(node))
                            for node in survivors]
        self.claim_rows = []
        self.hold_rows = []
        self.held_rows = []
        self.departing_hold_rows = departing_hold_rows
        self.hold_move_rowcount = hold_move_rowcount
        self.executed = []
        self.all_statements = []

        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = self._route
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_usage',
                           return_value=usage or {}), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_demand',
                           return_value={}), \
                mock.patch.object(mariadb.config,
                                  'CPU_OVERCOMMIT_RATIO', 3.0), \
                mock.patch.object(mariadb.config,
                                  'RAM_OVERCOMMIT_RATIO', 3.0):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        return result, conn

    def _hold_moves(self):
        """The guarded moves, in the order the pass issued them."""
        return [stmt.compile(dialect=MYSQL_DIALECT)
                for text, stmt in self.all_statements
                if text.startswith('UPDATE namespace_claim_holds')]

    def _credits(self):
        """The held_* increments, keyed by the node credited."""
        found = {}
        for text, stmt in self.all_statements:
            if not text.startswith('UPDATE scheduler_node_capacity'):
                continue
            if 'held_cpus=(scheduler_node_capacity.held_cpus + ' not in text:
                continue
            params = stmt.compile(dialect=MYSQL_DIALECT).params
            found[params['node_uuid_1']] = params
        return found

    def test_a_booking_is_re_placed_and_its_new_node_credited(self):
        result, _ = self._run(
            [_hold_row(HOLD1, CLAIM1, NODE3, cpus=4, memory_mb=4096,
                       disk_gb=40)])

        self.assertEqual([], result['displaced_holds'])
        self.assertEqual([{
            'hold': str(HOLD1), 'claim': str(CLAIM1), 'namespace': 'ns1',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': str(NODE3), 'node': str(NODE1),
        }], result['replaced_holds'])

        [move] = self._hold_moves()
        self.assertEqual(NODE1, move.params['node_uuid'])
        # The destination's booked counters rise by exactly the
        # booking's size: an unconsumed booking charges its node the
        # whole of it.
        credit = self._credits()[NODE1]
        self.assertEqual([4, 4096, 40],
                         [credit['held_cpus_1'], credit['held_memory_mb_1'],
                          credit['held_disk_gb_1']])

    def test_a_re_placement_clears_the_node_it_had_left(self):
        # One statement sets node_uuid and clears displaced_from, so a
        # booking displaced, re-booked onto a returning node and
        # displaced again names the node it left most recently rather
        # than the first node it ever left.
        self._run([_hold_row(HOLD1, CLAIM1, NODE3)])
        [move] = self._hold_moves()
        self.assertEqual(NODE1, move.params['node_uuid'])
        self.assertIsNone(move.params['displaced_from'])

    def test_a_displacement_records_the_node_it_left(self):
        self._run([_hold_row(HOLD1, CLAIM1, NODE3, cpus=4096,
                             memory_mb=4, disk_gb=4)])
        [move] = self._hold_moves()
        self.assertIsNone(move.params['node_uuid'])
        self.assertEqual(NODE3, move.params['displaced_from'])

    def test_the_move_is_guarded_on_the_node_and_on_being_unconsumed(self):
        # The read says these rows are unconsumed and on the departing
        # node; by the time the move runs a create could have taken one.
        # The guard is what makes "a consumed booking is never moved"
        # true against that race rather than only against the read.
        self._run([_hold_row(HOLD1, CLAIM1, NODE3)])
        [move] = self._hold_moves()
        self.assertIn('namespace_claim_holds.uuid = ', str(move))
        self.assertIn('namespace_claim_holds.node_uuid = ', str(move))
        self.assertIn('namespace_claim_holds.instance_uuid IS NULL',
                      str(move))
        self.assertIn('updated_at=now(6)', str(move))

    def test_the_read_asks_only_for_unconsumed_bookings(self):
        # A consumed booking's room is in used_* and its instance is on
        # the departing node; moving the booking would decouple the
        # two. The predicate is in the statement so a consumption that
        # landed after the pass started cannot read as unconsumed.
        self._run([])
        # A pass reads this table three times: the rows a lapsed claim
        # left behind, the booked-room fold, and this. Only this one
        # asks for unconsumed rows, which is what tells it apart.
        [read] = [text for text, _ in self.all_statements
                  if text.startswith('SELECT')
                  and 'namespace_claim_holds.instance_uuid IS NULL' in text]
        self.assertIn('namespace_claim_holds.node_uuid IN ', read)
        self.assertNotIn('FROM namespace_claims', read)

    def test_a_booking_that_fits_nowhere_is_displaced(self):
        result, _ = self._run(
            [_hold_row(HOLD1, CLAIM1, NODE3, cpus=4096,
                       memory_mb=4, disk_gb=4)])

        self.assertEqual([], result['replaced_holds'])
        self.assertEqual('', result['displaced_holds'][0]['node'])
        self.assertEqual(str(NODE3),
                         result['displaced_holds'][0]['left_node'])
        # No per-dimension shortfall: the closest candidate's figure is
        # near meaningless when no node fits at all.
        self.assertEqual(
            {'hold', 'claim', 'namespace', 'cpus', 'memory_mb', 'disk_gb',
             'left_node', 'node'}, set(result['displaced_holds'][0]))

        [move] = self._hold_moves()
        self.assertIsNone(move.params['node_uuid'])
        self.assertEqual({}, self._credits())

    def test_the_largest_booking_is_moved_first(self):
        # First-fit-decreasing: the hardest booking to fit is tried
        # while the surviving room is least fragmented. The read hands
        # them over oldest first, so this is the pass's own ordering and
        # not the read's.
        self._run([
            _hold_row(HOLD1, CLAIM1, NODE3, cpus=1, memory_mb=1024,
                      disk_gb=10, created_at=1799000000.0),
            _hold_row(HOLD2, CLAIM1, NODE3, cpus=2, memory_mb=2048,
                      disk_gb=100, created_at=1799000100.0),
            _hold_row(HOLD3, CLAIM1, NODE3, cpus=2, memory_mb=2048,
                      disk_gb=50, created_at=1799000200.0)])
        self.assertEqual(
            [HOLD2, HOLD3, HOLD1],
            [move.params['uuid_1'] for move in self._hold_moves()])

    def test_two_equal_bookings_are_moved_oldest_first(self):
        self._run([
            _hold_row(HOLD1, CLAIM1, NODE3, created_at=1799000500.0),
            _hold_row(HOLD2, CLAIM1, NODE3, created_at=1799000000.0)])
        self.assertEqual(
            [HOLD2, HOLD1],
            [move.params['uuid_1'] for move in self._hold_moves()])

    def test_the_free_figures_advance_as_each_booking_lands(self):
        # The defect this test exists to catch. NODE1 and NODE2 each
        # have room for one of these bookings and no more, so a pass
        # that decided both from one initial snapshot would send both to
        # NODE1 -- which has room for one -- and the node would be
        # booked at twice its limit with nothing having looked wrong.
        # The tally has to be decremented as each booking lands.
        result, _ = self._run([
            _hold_row(HOLD1, CLAIM1, NODE3, cpus=40, memory_mb=100000,
                      disk_gb=700, created_at=1799000000.0),
            _hold_row(HOLD2, CLAIM1, NODE3, cpus=40, memory_mb=100000,
                      disk_gb=700, created_at=1799000100.0)])

        self.assertEqual([], result['displaced_holds'])
        self.assertEqual(
            {str(NODE1): 1, str(NODE2): 1},
            {node: sum(1 for hold in result['replaced_holds']
                       if hold['node'] == node)
             for node in (str(NODE1), str(NODE2))})
        # Two destinations, credited in node uuid order: the
        # intra-table discipline every other writer of this table
        # keeps.
        self.assertEqual([NODE1, NODE2], list(self._credits()))

    def test_a_third_booking_with_nowhere_left_is_displaced(self):
        # The same arithmetic one booking further on: the tally is what
        # tells the pass the cluster has run out, so a snapshot
        # decision would re-place all three.
        result, _ = self._run([
            _hold_row(HOLD1, CLAIM1, NODE3, cpus=40, memory_mb=100000,
                      disk_gb=700, created_at=1799000000.0),
            _hold_row(HOLD2, CLAIM1, NODE3, cpus=40, memory_mb=100000,
                      disk_gb=700, created_at=1799000100.0),
            _hold_row(HOLD3, CLAIM1, NODE3, cpus=40, memory_mb=100000,
                      disk_gb=700, created_at=1799000200.0)])

        self.assertEqual(2, len(result['replaced_holds']))
        self.assertEqual([str(HOLD3)],
                         [hold['hold'] for hold in result['displaced_holds']])

    def test_two_bookings_onto_one_node_are_credited_once(self):
        # One statement per destination, not per booking. With a single
        # surviving node both bookings land there, so the whole credit
        # is one round trip carrying their sum.
        self._run([_hold_row(HOLD1, CLAIM1, NODE3, cpus=2, disk_gb=10),
                   _hold_row(HOLD2, CLAIM1, NODE3, cpus=3, disk_gb=10)],
                  survivors=(NODE1,))
        credited = self._credits()
        self.assertEqual([NODE1], list(credited))
        self.assertEqual(5, credited[NODE1]['held_cpus_1'])

    def test_a_booking_that_moved_underneath_the_pass_credits_nothing(self):
        # A zero rowcount means the row was consumed, released or moved
        # between the read and the write. Nothing landed, so nothing is
        # credited and nothing is reported: the next pass sees whatever
        # the row has become.
        result, _ = self._run([_hold_row(HOLD1, CLAIM1, NODE3)],
                              hold_move_rowcount=0)
        self.assertEqual([], result['replaced_holds'])
        self.assertEqual([], result['displaced_holds'])
        self.assertEqual({}, self._credits())

    def test_the_bookings_move_before_the_capacity_rows_are_deleted(self):
        # The departing rows have to still be there for the guarded
        # move to match against, and the destination rows have to have
        # been written already so the credit takes no new lock.
        self._run([_hold_row(HOLD1, CLAIM1, NODE3)])
        texts = [text for text, _ in self.all_statements]
        move = next(index for index, text in enumerate(texts)
                    if text.startswith('UPDATE namespace_claim_holds'))
        upsert = max(index for index, text in enumerate(texts)
                     if text.startswith('INSERT INTO '
                                        'scheduler_node_capacity'))
        delete = next(index for index, text in enumerate(texts)
                      if text.startswith('DELETE FROM '
                                         'scheduler_node_capacity'))
        self.assertLess(upsert, move)
        self.assertLess(move, delete)

    def test_a_pass_with_no_removals_reads_no_bookings(self):
        # A pass where no node lost a row asks nothing about holds, so
        # the ordinary pass costs no extra round trip.
        self.previous_rows = []
        self.metrics_rows = []
        self.non_hypervisor_rows = []
        self.fresh_metrics_rows = []
        self.node_rows = []
        self.active_rows = []
        self.claim_rows = []
        self.hold_rows = []
        self.held_rows = []
        self.departing_hold_rows = [_hold_row(HOLD1, CLAIM1, NODE3)]
        self.executed = []
        self.all_statements = []

        mock_engine = mock.MagicMock()
        conn = mock_engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = self._route
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=mock_engine), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_usage',
                           return_value={}), \
                mock.patch('shakenfist.mariadb._reconcile_fetch_demand',
                           return_value={}):
            result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)

        self.assertEqual([], result['replaced_holds'])
        self.assertEqual([], result['displaced_holds'])
        self.assertEqual([], [
            text for text, _ in self.all_statements
            if 'namespace_claim_holds.instance_uuid IS NULL' in text])

    def test_the_destination_is_chosen_from_this_passs_own_figures(self):
        # NODE1's room is spent by the usage this pass has just
        # recomputed from ground truth, so the booking goes to NODE2. A
        # destination chosen from figures the pass had already
        # superseded would promise room an instance is in.
        result, _ = self._run(
            [_hold_row(HOLD1, CLAIM1, NODE3, cpus=40, memory_mb=4096,
                       disk_gb=40)],
            usage={(NODE1, 'ns1'): (40, 4096, 40)})
        self.assertEqual([str(NODE2)],
                         [hold['node'] for hold in result['replaced_holds']])


class ReconcileNodeStateFilterTestCase(
        _ReconcileRouterMixin, base.ShakenFistTestCase):
    """Only active nodes get capacity rows.

    The scheduler builds its candidate set from
    Nodes([], prefilter='active'), so an errored, missing, stopping or
    stopped node is not a scheduling candidate. A hypervisor taken out of
    service by the node-health cascade must stop contributing its limits
    to the cluster totals rather than advertising capacity nothing can be
    placed on.
    """

    _run_roles = ReconcileHypervisorFilterTestCase._run_roles

    def test_state_query_selects_the_active_set(self):
        _, conn = self._run_roles(
            previous_rows=[], metrics_rows=[], non_hypervisor_rows=[],
            node_rows=[])
        state_queries = []
        for call in conn.execute.call_args_list:
            try:
                compiled = call.args[0].compile(dialect=MYSQL_DIALECT)
            except AttributeError:
                continue
            if 'FROM object_states' in str(compiled):
                state_queries.append(compiled)
        self.assertEqual(1, len(state_queries))
        text = str(state_queries[0])
        # Expressed as IN the active set (with candidates intersected
        # against the result), so both a state added to the state
        # machine later and a node with no state row at all are excluded
        # by default rather than silently counting as schedulable. An
        # earlier NOT-IN-the-inactive-set form let stateless nodes
        # through.
        self.assertIn('state_value IN', text)
        self.assertNotIn('NOT IN', text)
        bound = set()
        for value in state_queries[0].params.values():
            # The IN list binds as a single expanding parameter.
            if isinstance(value, (list, tuple)):
                bound.update(value)
            else:
                bound.add(value)
        for state in mariadb.NODE_ACTIVE_STATES:
            self.assertIn(state, bound)

    def test_errored_node_gets_no_capacity_row(self):
        # A hypervisor with good, fresh metrics that the node-health
        # cascade has moved to error.
        result, _ = self._run_roles(
            previous_rows=[],
            metrics_rows=[
                _metrics_row(NODE1, cpu_schedulable=10, memory_max=1024,
                             memory_reserved_mb=0,
                             disk_free_instances=100 * GiB,
                             disk_reservation_gb=0),
                _metrics_row(NODE2, cpu_schedulable=64, memory_max=65536,
                             memory_reserved_mb=0,
                             disk_free_instances=500 * GiB,
                             disk_reservation_gb=0)],
            non_hypervisor_rows=[],
            node_rows=[SimpleNamespace(uuid=NODE1),
                       SimpleNamespace(uuid=NODE2)],
            active_rows=[SimpleNamespace(object_uuid=str(NODE1))])

        self.assertEqual([str(NODE1)],
                         [n['node_uuid'] for n in result['nodes']])
        # NODE2's 64 schedulable threads are nowhere in the totals.
        self.assertEqual(30, result['cluster']['total_cpus'])

    def test_stateless_node_gets_no_capacity_row(self):
        # A node with a nodes row and fresh hypervisor metrics but no
        # object_states row at all. The scheduler cannot see it --
        # Nodes([], prefilter='active') resolves through
        # get_objects_by_state, which only returns objects that have a
        # state row -- so it must not get a capacity row either.
        # Stateless zombies are a real condition (the orphan reconciler
        # exists for them), and a subtractive inactive-set filter let
        # them through: absent from the inactive set is not the same as
        # present in the active one.
        result, _ = self._run_roles(
            previous_rows=[],
            metrics_rows=[
                _metrics_row(NODE1, cpu_schedulable=10, memory_max=1024,
                             memory_reserved_mb=0,
                             disk_free_instances=100 * GiB,
                             disk_reservation_gb=0),
                _metrics_row(NODE2, cpu_schedulable=64, memory_max=65536,
                             memory_reserved_mb=0,
                             disk_free_instances=500 * GiB,
                             disk_reservation_gb=0)],
            non_hypervisor_rows=[],
            node_rows=[SimpleNamespace(uuid=NODE1),
                       SimpleNamespace(uuid=NODE2)],
            active_rows=[SimpleNamespace(object_uuid=str(NODE1))])

        self.assertEqual([str(NODE1)],
                         [n['node_uuid'] for n in result['nodes']])
        self.assertEqual(30, result['cluster']['total_cpus'])

    def test_node_entering_error_loses_its_row(self):
        result, conn = self._run_roles(
            previous_rows=[_capacity_row(NODE2, 192, 196608, 500)],
            metrics_rows=[],
            non_hypervisor_rows=[],
            node_rows=[SimpleNamespace(uuid=NODE2)],
            active_rows=[],
            fresh_metrics_rows=[SimpleNamespace(node_uuid=NODE2)])

        self.assertEqual([], result['nodes'])
        self.assertEqual(1, result['nodes_removed'])
        deletes = [str(call.args[0].compile(dialect=MYSQL_DIALECT))
                   for call in conn.execute.call_args_list
                   if isinstance(call.args[0], sa.sql.expression.Delete)]
        self.assertEqual(1, len(deletes))
        self.assertEqual(0, result['cluster']['total_cpus'])

    def test_stale_metrics_node_loses_its_row(self):
        # node_metrics rows are only deleted when the node is, so a live
        # node whose resources daemon has died would otherwise contribute
        # its last known limits forever. A stale row means absence from
        # the fresh set.
        result, _ = self._run_roles(
            previous_rows=[_capacity_row(NODE2, 192, 196608, 500)],
            metrics_rows=[],
            non_hypervisor_rows=[],
            node_rows=[SimpleNamespace(uuid=NODE2)],
            fresh_metrics_rows=[])

        self.assertEqual([], result['nodes'])
        self.assertEqual(1, result['nodes_removed'])
        self.assertEqual(0, result['cluster']['total_cpus'])

    def test_no_metrics_row_at_all_loses_its_row(self):
        # sf-resources deletes its own node's metrics rows at daemon
        # startup before the first upsert, so a resources daemon that
        # dies in that window leaves a live, active node with no
        # node_metrics row at all. To the positive fresh set that is
        # indistinguishable from a stale row and the capacity row is
        # removed; a stale-set subtraction would have found the node in
        # neither set and rewritten its last-known limits forever --
        # the freshness twin of the state filter's polarity bug.
        result, _ = self._run_roles(
            previous_rows=[_capacity_row(NODE2, 192, 196608, 500)],
            metrics_rows=[],
            non_hypervisor_rows=[],
            node_rows=[SimpleNamespace(uuid=NODE2)],
            fresh_metrics_rows=[])

        self.assertEqual([], result['nodes'])
        self.assertEqual(1, result['nodes_removed'])
        self.assertEqual(0, result['cluster']['total_cpus'])

    def test_staleness_window_is_above_the_reconcile_cadence(self):
        # A window at or below the five minute pass cadence would make
        # rows flap in and out between passes and make the reply's
        # nodes_added/nodes_removed counts meaningless.
        self.assertGreater(mariadb.RECONCILE_METRICS_MAX_AGE_SECONDS, 300)


class ReconcileReplyRoundTripTestCase(base.ShakenFistTestCase):
    """The summary dict survives the trip through the proto and back.

    The keys _direct_ produces, the proto field names, and the keys the
    cluster daemon reads are kept in sync by nothing but care: the
    servicer splats the dict into the message (raising on an unknown
    field name) and the client hand-copies every field back out. A
    rename on either side would pass every other test and fail only on a
    live cluster, so exercise both layers against each other.

    The two relocated-hold lists carry a populated entry each rather
    than being left empty, because an empty repeated field round trips
    whatever its element type says and would prove nothing about the
    eight fields inside it. The displaced entry's empty ``node`` is the
    case that has to survive: a proto3 string field has no presence, so
    "booked on no node" and "a field nobody set" are the same bytes, and
    the reading side has to mean the former.
    """

    SUMMARY = {
        'success': True,
        'nodes_added': 2,
        'nodes_removed': 1,
        'claims_expired': 3,
        'nodes': [{
            'node_uuid': str(NODE1),
            'limit_cpus': 42, 'limit_memory_mb': 188633,
            'limit_disk_gb': 766,
            'used_cpus': 6, 'used_memory_mb': 6144, 'used_disk_gb': 38,
            'expected_demand': 10.0,
            'delta_used_cpus': 6, 'delta_used_memory_mb': 6144,
            'delta_used_disk_gb': 38,
        }],
        'cluster': {
            'total_cpus': 52, 'total_memory_mb': 189633,
            'total_disk_gb': 816,
            'claimed_cpus': 8, 'claimed_memory_mb': 8192,
            'claimed_disk_gb': 100,
            'unclaimed_used_cpus': 5, 'unclaimed_used_memory_mb': 5120,
            'unclaimed_used_disk_gb': 13,
        },
        'replaced_holds': [{
            'hold': str(HOLD1), 'claim': str(CLAIM1), 'namespace': 'ns1',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': str(NODE3), 'node': str(NODE1),
        }],
        'displaced_holds': [{
            'hold': str(HOLD2), 'claim': str(CLAIM1), 'namespace': 'ns1',
            'cpus': 8, 'memory_mb': 8192, 'disk_gb': 80,
            'left_node': str(NODE3), 'node': '',
        }],
        'overbooked_nodes': [{
            'node_uuid': str(NODE1),
            'dimensions': ['cpus', 'memory_mb', 'disk_gb'],
        }],
    }

    def _servicer_reply(self, direct_result):
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        request = database_pb2.ReconcileSchedulerCapacityRequest(
            demand_per_vcpu=2.5, demand_decay_seconds=600,
            disk_overcommit=5.0)
        with mock.patch(
                'shakenfist.mariadb._direct_reconcile_scheduler_capacity',
                return_value=direct_result):
            return servicer.ReconcileSchedulerCapacity(
                request, mock.MagicMock())

    def test_round_trip_preserves_every_field(self):
        reply = self._servicer_reply(self.SUMMARY)
        self.assertTrue(reply.success)

        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            unpacked = mariadb._grpc_reconcile_scheduler_capacity(
                2.5, 600, 5.0)

        self.assertEqual(self.SUMMARY, unpacked)

    def test_grpc_call_uses_the_bounded_budget(self):
        # This runs inside the cluster daemon's watchdog-petting elected
        # loop, so it must not be able to block for the default
        # GRPC_RETRIES * GRPC_TIMEOUT worst case (issue 3586).
        reply = self._servicer_reply(self.SUMMARY)
        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply) as mock_call:
            mariadb._grpc_reconcile_scheduler_capacity(2.5, 600, 5.0)
        self.assertEqual(mariadb.BOUNDED_QUERY_TIMEOUT,
                         mock_call.call_args.kwargs['timeout'])
        self.assertEqual(1, mock_call.call_args.kwargs['max_slow_failures'])

    def test_database_unavailable_is_a_quiet_skip(self):
        # The bounded budget makes an exhausted-retries DatabaseUnavailable
        # the expected result of a loaded or restarting database tier. It
        # must be converted to None here rather than escaping to the
        # scheduled task's ignore_exception(), which logs at ERROR with a
        # traceback and writes a recorded-exception file -- every five
        # minutes, for a condition the design calls harmless, and against
        # cluster CI's log-error checks.
        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           side_effect=exceptions.DatabaseUnavailable(
                               'no gateways')), \
                mock.patch.object(mariadb, 'LOG') as mock_log:
            self.assertIsNone(
                mariadb._grpc_reconcile_scheduler_capacity(2.5, 600, 5.0))

        mock_log.warning.assert_called_once()
        mock_log.error.assert_not_called()

    def test_direct_failure_becomes_an_unsuccessful_reply(self):
        reply = self._servicer_reply(None)
        self.assertFalse(reply.success)

        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            self.assertIsNone(
                mariadb._grpc_reconcile_scheduler_capacity(2.5, 600, 5.0))

    def test_servicer_swallows_an_unexpected_exception(self):
        # _direct_ only converts OperationalError and IntegrityError to
        # None; anything else propagates and is caught here.
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        request = database_pb2.ReconcileSchedulerCapacityRequest(
            demand_per_vcpu=2.5, demand_decay_seconds=600,
            disk_overcommit=5.0)
        with mock.patch(
                'shakenfist.mariadb._direct_reconcile_scheduler_capacity',
                side_effect=ValueError('boom')):
            reply = servicer.ReconcileSchedulerCapacity(
                request, mock.MagicMock())
        self.assertFalse(reply.success)


class ReconcilePublicRoutingTestCase(base.ShakenFistTestCase):
    """reconcile_scheduler_capacity() routes and passes config values."""

    @mock.patch('shakenfist.mariadb._grpc_reconcile_scheduler_capacity')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_routes_to_grpc(self, mock_use, mock_grpc):
        with mock.patch.object(mariadb.config,
                               'SCHEDULER_DEMAND_PER_VCPU', 2.5), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_DEMAND_DECAY_SECONDS', 600), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_DISK_OVERCOMMIT', 5.0):
            mariadb.reconcile_scheduler_capacity()
        mock_grpc.assert_called_once_with(2.5, 600, 5.0)

    @mock.patch('shakenfist.mariadb._direct_reconcile_scheduler_capacity')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_routes_to_direct(self, mock_use, mock_direct):
        with mock.patch.object(mariadb.config,
                               'SCHEDULER_DEMAND_PER_VCPU', 2.5), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_DEMAND_DECAY_SECONDS', 600), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_DISK_OVERCOMMIT', 5.0):
            mariadb.reconcile_scheduler_capacity()
        mock_direct.assert_called_once_with(2.5, 600, 5.0)
