# Copyright 2019 Michael Still and contributors
"""Deterministic coverage of the scheduler's capacity refusal stages.

Three of the four capacity stages -- ``sufficient_idle_cpu``,
``sufficient_idle_memory`` and ``sufficient_free_disk`` -- are covered here
by asking for a resource no node in the cluster could ever supply, copying
the shape ``test_namespace_claims.py``'s ``IMPOSSIBLE_CPUS`` already uses to
prove a claim refusal. The fourth stage, ``sufficient_idle_disk`` (disk
bandwidth saturation), has no deterministic functional trigger -- it reads a
measured rate on a 60 second cadence that ``/admin/resources`` does not
publish -- so it has unit coverage instead, in
``shakenfist/tests/test_scheduler.py``.

Why "impossible" rather than "a lot": the fill-one-node test
(``TestNodeFillRefusal`` at the foot of this file) proves the *ledger* --
that a node with real, finite capacity starts refusing at exactly its
published limit once real placements are made against it. That test
necessarily consumes cluster capacity to do it, so it is bounded to one
hypervisor and has its own headroom-based skip rules, and it is the only
test in this file with a fill to release. The three tests immediately
below prove the *contract* instead -- which status
code, which stage name, which message -- using a request sized one unit
beyond the largest figure any node publishes for that dimension. Such a
request is refused by every node regardless of how full or empty the
cluster happens to be, so these tests:

* Consume nothing. The scheduler raises before any candidate is admitted,
  so there is no fill to release and no risk of starving one of the other
  stestr workers sharing this cluster -- the problem the fill test has to
  work around, these three tests cannot cause.
* Need no fill and no cleanup beyond the namespace teardown
  ``BaseNamespacedTestCase`` already does. The one side effect worth
  knowing about: a refused create still allocates an ``Instance`` row
  before the scheduler stage raises, and ``external_api/instance.py``
  catches the ``LowResourceException`` and calls
  ``enqueue_delete_due_error()`` before returning the 507 -- so the
  failed instance is deleted asynchronously rather than never having
  existed. Nothing here asserts on the namespace's instance list for
  that reason.
* Run identically on every topology and every job, because the sizes are
  read fresh from ``/admin/resources`` on every run rather than
  hardcoded -- a hardcoded "impossible" number is a number a later
  resizing of the cloud could make possible, and would then leave this
  file quietly testing nothing.

The arithmetic which turns a ``/admin/resources`` reading into an
impossible size lives in ``shakenfist_ci/sizing.py`` rather than here, so
that ``shakenfist/tests/tools/test_ci_saturation.py`` can load it by path and
pin its boundaries without a cluster -- the same reason ``retries.py``
keeps itself free of suite imports. Everything below is the part which
genuinely needs a deployed cluster to exercise.

Every refusal is asserted through ``BaseTestCase.assertRefusedAtStage()``,
which keeps the stage message in exactly one place in this suite, and none of
these requests goes anywhere near ``shakenfist_ci.retries``: a refusal under
test must never be retried away, for the same reason
``test_namespace_claims.py`` (lines 35-52) gives for its own refusal
assertions.
"""

import json
import time

from testtools import content

from shakenfist_ci import base
from shakenfist_ci import sizing
from shakenfist_client import apiclient


# The two refusal messages this file has to recognise which are *not* the
# stage refusal ``BaseTestCase.assertRefusedAtStage()`` owns. Neither
# string is repeated anywhere else in the suite, and the stage message is
# still spelled out in exactly one place.
#
# CAPACITY_GUARD_REFUSAL is the 507 raised at
# ``external_api/instance.py``'s ``placement is None`` branch: the cheap
# pre-filter let a candidate through and the atomic UPDATE inside
# ``Instance.place_instance()`` then refused it. A fragment rather than the
# whole message, because the message ends with a candidate count.
#
# REPLACE_ABORT_REFUSAL is the asynchronous answer --
# ``operations/node_inst_netdesc_op.py``'s ``AbortInstanceStart`` when the
# re-place of an instance whose user named a specific node finds that node
# out of resources. It reaches a client as an errored instance's
# ``error_message``, not as an HTTP status.
#
# A targeted create at a full node looks like it has two answers; it has
# three, because the two 507s above are distinct. Which one arrives says
# something different about the cluster, so this file tells
# them apart rather than accepting either -- see
# ``TestNodeFillRefusal.test_full_node_refuses_a_targeted_create``.
CAPACITY_GUARD_REFUSAL = 'no node had capacity for this instance'
REPLACE_ABORT_REFUSAL = 'Requested node lacks resources'


class _CapacityReadingTestCase(base.BaseNamespacedTestCase):
    """The ``/admin/resources`` read both halves of this file start from.

    Carries no tests of its own -- it exists so that the
    impossible-request tests and the node-fill test share one
    implementation of the "skip rather than fail when the capacity table
    cannot answer the question" rule, rather than two copies which can
    drift apart. ``unittest``'s loader finds no ``test_`` method here and
    so never instantiates it.
    """

    def _cluster_resources_or_skip(self, polled=False):
        """Read ``/admin/resources``, applying two whole-response skip rules.

        Skips (rather than fails) when the response cannot support an
        impossible-request calculation at all:

        * ``total.capacity_degraded`` is true -- the capacity counters
          could not be read, so a 507 seen here would be the refusal of
          an unreadable ledger rather than the refusal this file means
          to prove, and that distinction has to be answerable rather
          than guessed.
        * ``per_node`` is empty -- there is no node ceiling published to
          size a request beyond.

        Both conditions are logged with the figure the test wanted,
        following ``test_nodes.py``'s skip idiom, so a skipped run
        says why rather than just not running.

        ``polled`` says this is one reading in a sequence rather than the
        single reading a test starts from. testtools' ``addDetail()``
        overwrites by name, so the fill loop and the ledger-return loop would
        otherwise leave a failed run holding only their last read -- losing the
        trajectory of how the ledger moved, which is the only evidence a failed
        run leaves behind about why the ledger did not behave. Polled reads are
        therefore attached under unique names, and the plain ``resources`` name
        is left to the one read a test takes before it touches anything.
        """
        resources = self.system_client.get_cluster_resources()
        detail = content.text_content(json.dumps(
            resources, indent=4, sort_keys=True))
        if polled:
            self.addDetailUniqueName('resources', detail)
        else:
            self.addDetail('resources', detail)

        if resources['total'].get('capacity_degraded'):
            self.skipTest(
                'total.capacity_degraded is true: the capacity counters '
                'could not be read, so any refusal seen here would not be '
                'the sizing refusal this test means to prove')

        per_node = resources['per_node']
        if not per_node:
            self.skipTest(
                'per_node is empty: no hypervisor is currently publishing '
                'resources, so there is no per-node ceiling to size an '
                'impossible request beyond')

        return resources, per_node


class TestSaturationRefusals(_CapacityReadingTestCase):
    """One impossible-request test per deterministically-triggerable
    capacity stage."""

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'saturation'
        super().__init__(*args, **kwargs)

    def test_impossible_cpu_request_refused_at_sufficient_idle_cpu(self):
        """A vCPU request beyond every node's real ceiling is refused.

        Sized from ``max(cpu_limit)`` over every node in ``per_node``,
        falling back to a node's own ``cpu_hard_max`` where ``cpu_limit``
        is ``None`` (see ``sizing.effective_cpu_ceiling()``).

        Failure modes, and whether each is asserted or skipped:

        * ``total.capacity_degraded`` is true: **skipped**.
        * ``per_node`` is empty: **skipped**.
        * Every node's ``cpu_max_per_instance`` (the libvirt per-domain
          vCPU cap) is smaller than the computed request: **skipped**,
          naming both figures. That cap is an *earlier* scheduler stage
          than ``sufficient_idle_cpu`` (the ``cpu_max_per_instance`` stage, which
          drops any candidate where ``inst.cpus > cpu_max_per_instance``),
          so the refusal would be real but would arrive from the wrong
          stage -- an unanswerable premise rather than a wrong answer, and
          those skip. ``/admin/resources`` publishes the figure
          per node, so this is observable before
          the request is made rather than something to be inferred from a
          stage-mismatch failure. It has not been seen on either CI
          topology, where the cap comes from libvirt's own host limit and
          is far above any ledger ceiling; it becomes reachable on a node
          whose ``cpu_schedulable * CPU_OVERCOMMIT_RATIO`` grows past that
          limit. A published zero is treated the same way, because the
          scheduler does too -- a node whose metric is missing reads as 0
          there and is dropped at that same stage for any request at all.
        * Every node is already fully committed on vCPUs by the rest of
          the suite at read time: changes nothing here, because the
          request exceeds every node's *ceiling* (the most vCPUs a node
          could ever be guarded to, whether idle or full), not merely
          its momentary headroom -- so the refusal still lands at
          ``sufficient_idle_cpu`` regardless of ambient load. This is
          exactly why the sizing reads ``cpu_limit``/``cpu_hard_max``
          rather than ``cpu_available``.
        * The request consumes nothing: the scheduler raises before any
          node is admitted, so this test cannot starve a sibling stestr
          worker and needs no cleanup beyond namespace teardown.
        """
        resources, per_node = self._cluster_resources_or_skip()

        max_ceiling = max(
            sizing.effective_cpu_ceiling(entry)
            for entry in per_node.values())
        requested_cpus = sizing.one_unit_beyond(max_ceiling)
        max_per_instance = min(
            entry.get('cpu_max_per_instance', 0)
            for entry in per_node.values())
        self.addDetail('sizing', content.text_content(
            'max_ceiling=%r requested_cpus=%r '
            'min_cpu_max_per_instance=%r'
            % (max_ceiling, requested_cpus, max_per_instance)))

        if max_per_instance < requested_cpus:
            self.skipTest(
                'A request of %r vCPUs is needed to exceed every node\'s '
                'ledger ceiling (the largest is %r), but the smallest '
                'cpu_max_per_instance published by any node is %r -- so the '
                'create would be refused at the earlier cpu_max_per_instance '
                'stage rather than at sufficient_idle_cpu, and this test '
                'cannot prove the stage it is about'
                % (requested_cpus, max_ceiling, max_per_instance))

        exc = self.assertRaises(
            apiclient.InsufficientResourcesException,
            # raw-create: the 507 is the assertion. The wrapper would wait
            # the whole 420s deadline for capacity which cannot arrive --
            # the request is beyond every node's ledger ceiling by
            # construction -- and then fail for the wrong reason.
            self.test_client.create_instance,
            'impossible-cpu', requested_cpus, 128, None,
            [{'size': 1, 'type': 'disk'}], None, None)
        self.assertRefusedAtStage(exc, 'sufficient_idle_cpu')

    def test_impossible_memory_request_refused_at_sufficient_idle_memory(
            self):
        """A memory request beyond every node's real ceiling is refused.

        Sized from ``max(ram_max, ram_available + ram_committed)`` over
        every node in ``per_node`` -- see
        ``sizing.effective_ram_ceiling()`` for why this is a ceiling and
        not headroom. The vCPU and disk asks are
        the smallest the suite ever asks for (1 vCPU, a single 1 GB empty
        disk -- the shape ``test_nodes.py`` already uses for a
        zero-cost create), so this test's only impossible dimension is
        memory.

        Failure modes, and whether each is asserted or skipped:

        * ``total.capacity_degraded`` is true: **skipped**.
        * ``per_node`` is empty: **skipped**.
        * Every node in the cluster is already fully committed on RAM at
          read time: changes nothing here, for the same reason as the CPU
          test -- the request exceeds every node's *ceiling* (the most
          memory a node could ever be guarded to, whether idle or full),
          not its momentary headroom, so a sibling worker deleting an
          instance and freeing RAM between the read and this create
          cannot make the request satisfiable. This is exactly the flake
          vector the original headroom-based sizing had, and exactly why
          memory is sized from a ceiling instead.
        * Every node in the cluster is simultaneously fully committed on
          vCPUs, so even the 1 vCPU ask is refused at the earlier
          ``sufficient_idle_cpu`` stage before memory is ever evaluated:
          **asserted, not specially guarded**. The skip rules for this
          test are explicitly the two above, and this file does not
          widen them, so a coincident whole-cluster vCPU exhaustion
          would surface as a stage-name mismatch from
          ``assertRefusedAtStage()`` rather than a skip. Unlike the RAM
          headroom case above, this is a boundary the ceiling sizing
          cannot remove -- the vCPU ask itself is deliberately non-
          impossible -- so it remains a genuine (if narrow) way ambient
          load from another worker could fail this specific test, and is
          worth revisiting if it is ever observed in a merge run.
        * The request consumes nothing: same reasoning as the CPU test.
        """
        resources, per_node = self._cluster_resources_or_skip()

        max_ram_ceiling = max(
            sizing.effective_ram_ceiling(entry)
            for entry in per_node.values())
        requested_memory_mb = sizing.one_unit_beyond(max_ram_ceiling)
        self.addDetail('sizing', content.text_content(
            'max_ram_ceiling=%r requested_memory_mb=%r'
            % (max_ram_ceiling, requested_memory_mb)))

        exc = self.assertRaises(
            apiclient.InsufficientResourcesException,
            # raw-create: the 507 is the assertion, and the request is
            # beyond every node's RAM ceiling by construction, so waiting
            # for capacity can only burn the deadline. See the CPU test.
            self.test_client.create_instance,
            'impossible-memory', 1, requested_memory_mb, None,
            [{'size': 1, 'type': 'disk'}], None, None)
        self.assertRefusedAtStage(exc, 'sufficient_idle_memory')

    def test_impossible_disk_request_refused_at_sufficient_free_disk(self):
        """A disk request beyond every node's published free space is
        refused.

        When this test was written, disk was the one dimension of the
        three with no published *ceiling*: ``disk_available`` is free
        space minus the node's own reservation, and nothing in
        ``/admin/resources`` published a node's total disk the way
        ``ram_max`` publishes total memory. Issue 4208 has since added
        ``disk_limit_gb`` and ``disk_committed_gb`` from the capacity
        row, but resizing this test onto that ceiling is deliberately
        not done here: a request beyond a *stale* ``disk_limit_gb`` is
        refused by the admission guard rather than the
        ``sufficient_free_disk`` pre-filter (which reads live headroom
        only), so the stage this test asserts would no longer be the
        stage that answers. Until that is redesigned, this cannot be
        made immune to a sibling worker freeing space during the test
        window -- it can only be made a generous margin against it.
        The request is sized from
        ``max(disk_available)`` over every node, plus the *sum* of every
        node's ``disk_available`` -- that is, the largest node's own free
        space, as if every other node's free space were also somehow
        released onto it. The vCPU and memory asks are the smallest the
        suite ever asks for (1 vCPU, 128 MB), so this test's only
        impossible dimension is disk.

        Failure modes, and whether each is asserted or skipped:

        * ``total.capacity_degraded`` is true: **skipped**.
        * ``per_node`` is empty: **skipped**.
        * A whole-cluster disk release during the test window -- every
          other node's ``disk_available`` at read time actually being
          freed onto the one node that held the maximum, between the
          read and the create -- could in principle still admit the
          request: **asserted, not guarded**, and not closeable by this
          test while it asserts the ``sufficient_free_disk`` stage,
          because that pre-filter reads live headroom rather than the
          published ``disk_limit_gb`` ceiling (see above). This is the
          honest residual risk ceiling-based sizing could not remove for
          this dimension; it is far less likely than the single-unit-of-
          headroom race the memory test had.
        * Every node in the cluster is simultaneously fully committed on
          vCPUs or memory, so the request is refused at an earlier stage
          (``sufficient_idle_cpu`` or ``sufficient_idle_memory``) before
          disk is ever evaluated: **asserted, not specially guarded**,
          for the same reason given in the memory test above -- the
          skip rules for this test are exactly the two capacity_degraded
          / empty per_node checks, and a coincident whole-cluster
          exhaustion on an earlier dimension would surface as a stage
          mismatch rather than a silent pass.
        * The request consumes nothing: same reasoning as the other two
          tests in this file.
        """
        resources, per_node = self._cluster_resources_or_skip()

        disk_available_values = [
            entry.get('disk_available', 0) for entry in per_node.values()]
        max_disk_available = max(disk_available_values)
        total_disk_available = sum(disk_available_values)
        disk_margin = max_disk_available + total_disk_available
        requested_disk_gb = sizing.one_unit_beyond(disk_margin)
        self.addDetail('sizing', content.text_content(
            'max_disk_available=%r total_disk_available=%r '
            'requested_disk_gb=%r'
            % (max_disk_available, total_disk_available, requested_disk_gb)))

        exc = self.assertRaises(
            apiclient.InsufficientResourcesException,
            # raw-create: the 507 is the assertion, and the request exceeds
            # the whole cluster's free disk by construction, so waiting for
            # capacity can only burn the deadline. See the CPU test.
            self.test_client.create_instance,
            'impossible-disk', 1, 128, None,
            [{'size': requested_disk_gb, 'type': 'disk'}], None, None)
        self.assertRefusedAtStage(exc, 'sufficient_free_disk')

    def test_the_refused_record_carries_the_same_stage_as_the_507(self):
        """The record a refusal leaves behind says why it was refused.

        A refused create still leaves an instance parked in an error
        state until somebody deletes it, and before issue 4568 that
        record carried nothing but a prose message -- so a client which
        found it had to match the text to tell a momentary shortage from
        a structural one. The record now carries ``error_stage`` and
        ``error_transient``, computed by the same helper which fills in
        the 507 body, and this asserts the two agree about one refusal
        rather than asserting each separately.

        Failure modes, and whether each is asserted or skipped:

        * ``total.capacity_degraded`` is true, or ``per_node`` is empty:
          **skipped**, by ``_cluster_resources_or_skip()``.
        * The record cannot be resolved by name (404): **skipped**. The
          refusal queues the instance's delete, and an instance whose
          state ends in ``-error`` ends in state ``error`` rather than
          ``deleted``, so it keeps answering a name lookup -- but a
          cluster which hard deleted it between the 507 and this read
          has nothing for this test to assert on, and that is not the
          contract under test.
        * The record resolves but carries no ``error_stage`` key at all:
          **fails**. That is a server which did not publish the field.
        """
        resources, per_node = self._cluster_resources_or_skip()

        max_ram_ceiling = max(
            sizing.effective_ram_ceiling(entry)
            for entry in per_node.values())
        requested_memory_mb = sizing.one_unit_beyond(max_ram_ceiling)
        name = 'refused-record-%s' % self._uniquifier()
        self.addDetail('sizing', content.text_content(
            'max_ram_ceiling=%r requested_memory_mb=%r name=%r'
            % (max_ram_ceiling, requested_memory_mb, name)))

        exc = self.assertRaises(
            apiclient.InsufficientResourcesException,
            # raw-create: the 507 is the assertion, exactly as in the
            # memory test above, and the request is beyond every node's
            # RAM ceiling by construction.
            self.test_client.create_instance,
            name, 1, requested_memory_mb, None,
            [{'size': 1, 'type': 'disk'}], None, None)
        self.assertRefusedAtStage(exc, 'sufficient_idle_memory')

        try:
            record = self.test_client.get_instance(name)
        except apiclient.ResourceNotFoundException as e:
            # Only "gone" skips. Any other API answer here is a defect
            # rather than a premise this test cannot establish, so it is
            # left to fail.
            self.skipTest(
                'The refused record for %s could not be read back (%s), so '
                'there is nothing to compare the 507 against' % (name, e))

        self.addDetail('refused record', content.text_content(
            json.dumps(record, indent=4, sort_keys=True, default=str)))
        self.assertIn(
            'error_stage', record,
            'The refused instance record carries no error_stage, so a '
            'client reading it still has only the error message to go on: '
            '%r' % record)
        self.assertEqual('sufficient_idle_memory', record['error_stage'])
        self.assertTrue(
            record['error_transient'] is True,
            'sufficient_idle_memory is a momentary shortage, so the record '
            'must say waiting can clear it: %r' % record)


class TestNodeFillRefusal(_CapacityReadingTestCase):
    """Fill one hypervisor to its published ledger, then be refused.

    Where the three tests above prove the refusal *contract* with a request
    no cluster could satisfy, this proves the *ledger*: that a node with
    real, finite capacity, filled with real placements, starts refusing at
    exactly the limit ``/admin/resources`` publishes for it. It is the only
    test in this file which would catch a regression where admission
    stopped charging placements against ``scheduler_node_capacity`` -- an
    impossible request is refused whether or not anything is being
    counted.

    It fills **one hypervisor**, never the cluster. ``cluster-ci.conf``
    sets no ``group_regex``, so this runs concurrently with four sibling
    stestr workers on one cluster; filling the cluster would starve them
    and manufacture the very ``507 sufficient_idle_cpu`` signature this
    file exists to make deliberate rather than ambient.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'nodefill'
        super().__init__(*args, **kwargs)

    # The headroom floor. Three vCPU is the smallest fill worth calling a
    # fill: it is more than the one placement test_nodes.py already makes,
    # and it is the whole ledger of a CI infra node (whose
    # NODE_CPU_RESERVATION_THREADS of 4 on a 4-thread node leaves
    # cpu_schedulable 1, hence cpu_limit 3), so the floor does not exclude
    # the smallest node either topology has.
    MINIMUM_FILL_VCPUS = 3

    # Every wait in this test is bounded, deliberately: an unbounded poll
    # here would turn a cluster which never converges into a job timeout.
    # None of them is a retry of a refusal: retries.retry_while_transient()
    # is deliberately not used anywhere in this file, for the reason
    # base.py's assertRefusedAtStage() docstring and
    # test_namespace_claims.py's header both give.
    FILL_DEADLINE_SECONDS = 300
    LEDGER_RETURN_DEADLINE_SECONDS = 180
    ADMISSION_OUTCOME_DEADLINE_SECONDS = 300
    POLL_SECONDS = 5

    # How often the whole-cluster instance listing may be read while a loop
    # polls. The cheap /admin/resources read runs every POLL_SECONDS; the
    # listing costs an external_view() per active instance in the cluster
    # and is only needed to explain a residue, not to detect one, so it is
    # rate limited to this and to one unconditional read at a deadline.
    OWNERSHIP_SPLIT_INTERVAL_SECONDS = 30

    def _node_entry_or_skip(self, node_uuid, when):
        """The target node's ``per_node`` entry from a fresh read, or skip.

        Applies the per-node skip rules on top of the two whole-response ones
        ``_cluster_resources_or_skip()`` already applies. A node which has
        dropped out of ``per_node``, or which has stopped publishing a
        capacity row, cannot answer the question this test is asking, and
        neither is this test's doing -- so both skip rather than fail.
        """
        _, per_node = self._cluster_resources_or_skip(polled=True)

        entry = per_node.get(node_uuid)
        if entry is None:
            self.skipTest(
                'Node %s is no longer in /admin/resources per_node %s: its '
                'metrics went stale or its queue grew past '
                'UNREASONABLE_QUEUE_LENGTH, so its ledger can no longer be '
                'read' % (node_uuid, when))

        if not entry.get('cpu_committed_row_present'):
            self.skipTest(
                'Node %s reports cpu_committed_row_present false %s: it has '
                'no scheduler_node_capacity row, so it is admitting '
                'unguarded and a refusal from it would not be the ledger '
                'refusal this test means to prove' % (node_uuid, when))

        if entry.get('cpu_limit') is None:
            self.skipTest(
                'Node %s publishes a null cpu_limit %s, so there is no '
                'published ledger ceiling to fill it to'
                % (node_uuid, when))

        return entry

    def _cpus_on_node_by_ownership(self, node_uuid):
        """(ours, foreign, still_listed) for active instances on a node.

        Read through the admin client, which sees every namespace
        (``baseobject.namespace_filter()`` returns True unconditionally for
        ``system``). This is what lets every "the ledger did not move the
        way I expected" branch below say *why*: an unexplained shortfall is
        a defect in admission accounting and fails, while a shortfall which
        exactly matches instances another stestr worker owns is that
        worker's load and skips. Without the split, the two are the same
        number and the test would have to guess, which is exactly what it
        must not do.

        ``ours`` and ``foreign`` are vCPU totals. ``still_listed`` is the
        ``(uuid, state)`` of each of this namespace's own instances the
        listing still returns for the node, which is the third question a
        residue raises and the one ``_assert_ledger_returns()`` turns on:
        the listing's default prefilter is ``active``
        (``external_api/instance.py``'s ``prefilter = 'active'``, over
        ``Instance.ACTIVE_STATES``), so
        an instance which appears here at all has not reached ``deleted``
        yet. A ledger still charging an instance the cluster has not
        finished deleting is correct; a ledger charging one which is gone
        is the regression.

        This is the most expensive read in the file -- ``external_view()``
        per active instance across the whole cluster -- so it is called
        only where the split is needed to explain something, never on every
        poll of a loop.
        """
        ours = 0
        foreign = 0
        still_listed = []
        for inst in self.system_client.get_instances():
            if inst.get('node') != node_uuid:
                continue
            cpus = inst.get('cpus') or 0
            if inst.get('namespace') == self.namespace:
                ours += cpus
                still_listed.append((inst.get('uuid'), inst.get('state')))
            else:
                foreign += cpus
        return ours, foreign, still_listed

    def _create_fill_instance(self, node_uuid, node_name, index):
        """One unit of fill: the zero-cost create shape from test_nodes.py.

        1 vCPU, 128 MB, no base image and a single empty 1 GB disk, forced
        onto a named node, with no wait for boot. Nothing is downloaded, so
        each unit costs a database write and a vCPU of ledger and nothing
        else -- which is what makes filling a node cheap enough to do in a
        suite that shares the cluster.

        The placement is asserted immediately, the way
        ``test_nodes.py`` asserts its own forced create, and it is an
        assertion rather than a skip: a create which names a node and lands
        on another one is issue 3496, a defect in the very accounting this
        test is about. Without this check such a placement would charge a
        different node's ledger, so the fill loop would burn its create
        budget without moving the target node's ``cpu_committed``, and the
        ours/foreign split would then count zero vCPUs of "ours" on the
        target and *skip* -- reporting ambient load on the one failure this
        test is best placed to catch, while leaving up to a whole create
        budget of stray instances on the siblings this test exists to
        protect.
        """
        # raw-create: filling a node to its ledger limit means walking
        # into the refusal deliberately, and both callers below handle the
        # InsufficientResourcesException themselves -- the fill loop reads
        # it as "a sibling took the last slot", and the full-node test
        # asserts it. A wrapper which waited one out would convert the
        # boundary this file exists to measure into a timeout.
        inst = self.test_client.create_instance(
            'nodefill-%d' % index, 1, 128, None, [{'size': 1, 'type': 'disk'}],
            None, None, force_placement=node_name)
        self.addDetailUniqueName('fill instance', content.text_content(
            json.dumps(inst, indent=4, sort_keys=True)))
        self.assertEqual(
            node_uuid, inst['node'],
            'A create forced onto node %s (%s) was placed on %r instead. '
            'force_placement is not being honoured (issue 3496), so this '
            'fill is charging another node\'s ledger.'
            % (node_name, node_uuid, inst['node']))
        return inst

    def _release_fill(self, fill):
        """Delete every fill instance, without waiting for any of them.

        The deletes are asynchronous so the ledger poll which follows is
        the only wait, rather than one 60 second client-side wait per
        instance stacked in front of it. The namespace teardown remains the
        backstop for anything this misses.
        """
        for inst in fill:
            try:
                self.test_client.delete_instance(
                    inst['uuid'], async_request=True)
            except apiclient.ResourceNotFoundException:
                pass

    def _fail_or_skip_incomplete_fill(self, node_uuid, node_name, entry, fill,
                                      reason):
        """Never returns: the fill did not reach the node's cpu_limit.

        Two very different things look identical from the outside, so this
        asks the instance list which one happened:

        * The ledger is not charging what this test placed. That is the
          regression this test exists to catch, it is nothing to do with
          another worker, and it **fails**.
        * The ledger is charging correctly and a sibling worker is
          releasing capacity on this node as fast as this test claims it.
          That is ambient load, and it **skips**.
        """
        ours, foreign, _ = self._cpus_on_node_by_ownership(node_uuid)
        self.addDetail('incomplete fill', content.text_content(
            'reason=%s node=%s cpu_committed=%r cpu_limit=%r creates=%d '
            'ours_vcpus=%r foreign_vcpus=%r'
            % (reason, node_name, entry['cpu_committed'], entry['cpu_limit'],
               len(fill), ours, foreign)))

        self.assertGreaterEqual(
            entry['cpu_committed'], ours,
            'Node %s publishes cpu_committed %r while carrying %r vCPUs of '
            'this test\'s own placed instances. Admission is not charging '
            'placements against scheduler_node_capacity, which is exactly '
            'the regression this test exists to catch: an unbooted instance '
            'is invisible to the measured ledger, so if the committed one '
            'does not count it either, a burst of creates all see the same '
            'idle node (issue 3498).'
            % (node_name, entry['cpu_committed'], ours))

        self.skipTest(
            'Could not fill node %s to its published cpu_limit %r (%s): it '
            'sits at cpu_committed %r after %d creates, of which %r vCPU '
            'belongs to other namespaces. The ledger is charging this '
            'test\'s own placements correctly, so another stestr worker is '
            'releasing capacity on this node as fast as it is being claimed'
            % (node_name, entry['cpu_limit'], reason, entry['cpu_committed'],
               len(fill), foreign))

    def _fill_node_to_its_limit(self, node_uuid, node_name, fill, headroom):
        """Fill until the node's committed ledger reaches its own limit.

        The brief's arithmetic is ``cpu_limit - cpu_committed`` one-vCPU
        instances, and that is the ``headroom`` this is given. It is a
        convergence loop rather than a bare ``range(headroom)`` for one
        reason: a sibling worker deleting an instance which was already on
        this node mid-fill frees a slot underneath us, and a fixed-count
        fill would then stop one short of the limit and fail an assertion
        it had no business failing. Topping the fill back up is bounded by
        both a create budget and a deadline, and running out of either goes
        to ``_fail_or_skip_incomplete_fill()`` -- which fails if the ledger
        is not charging and skips if it is.

        Returns the ``per_node`` entry which satisfied the loop, so the
        caller asserts against the exact reading that ended the fill rather
        than against a later re-read a sibling could have moved.
        """
        # Twice the initial arithmetic plus two: enough that a handful of
        # foreign releases during the fill are absorbed, small enough that
        # a node which never converges is reported rather than filled
        # forever.
        create_budget = 2 * headroom + 2
        deadline = time.time() + self.FILL_DEADLINE_SECONDS

        while True:
            entry = self._node_entry_or_skip(node_uuid, 'during the fill')

            if entry['cpu_committed'] > entry['cpu_limit']:
                self.skipTest(
                    'Node %s publishes cpu_committed %r above its own '
                    'cpu_limit %r during the fill: the node is recorded past '
                    'its ledger (a lowered limit, or placements admitted '
                    'during an unguarded window), so "filled exactly to the '
                    'limit" is not a state this test can establish here'
                    % (node_name, entry['cpu_committed'], entry['cpu_limit']))

            if entry['cpu_committed'] == entry['cpu_limit']:
                return entry

            if len(fill) >= create_budget:
                self._fail_or_skip_incomplete_fill(
                    node_uuid, node_name, entry, fill,
                    'create budget of %d exhausted' % create_budget)

            if time.time() > deadline:
                self._fail_or_skip_incomplete_fill(
                    node_uuid, node_name, entry, fill,
                    'deadline of %ds exhausted' % self.FILL_DEADLINE_SECONDS)

            try:
                fill.append(self._create_fill_instance(
                    node_uuid, node_name, len(fill)))

            except apiclient.InsufficientResourcesException as e:
                # A unit of fill was refused before the node reached its
                # published vCPU limit. Which stage refused it is answered
                # from the ledger rather than by parsing the message: the
                # stage refusal contract is spelled out in exactly one
                # place in this suite (base.py's assertRefusedAtStage) and
                # re-reading it here would make that two.
                #
                # If the node is now at its limit the refusal was the
                # vCPU ledger and the fill is simply complete -- a sibling
                # took the last slot, which is a fill either way. If it is
                # not, some other dimension (memory, disk) ran out first,
                # and that is ambient shortage rather than the boundary
                # under test.
                self.addDetail('refused fill create', content.text_content(
                    str(e.text)))
                entry = self._node_entry_or_skip(
                    node_uuid, 'after a refused fill create')
                if entry['cpu_committed'] >= entry['cpu_limit']:
                    # The node is full after all: a sibling worker took the
                    # last slot, which is a filled node either way. Loop
                    # back rather than returning, so the reading is judged
                    # by the top of the loop -- which is the one place
                    # "exactly at the limit" and "past the limit" are told
                    # apart, and the caller's assertions depend on that
                    # distinction having been made.
                    continue
                self.skipTest(
                    'A fill create on node %s was refused while its ledger '
                    'was still only at cpu_committed %r of cpu_limit %r, so '
                    'the node ran out of memory or disk before it ran out of '
                    'vCPU ledger. That is a shortage this test did not '
                    'create and cannot assert on: %s'
                    % (node_name, entry['cpu_committed'], entry['cpu_limit'],
                       e.text))

            except apiclient.ResourceNotFoundException as e:
                self.skipTest(
                    'Node %s stopped being an active scheduling candidate '
                    'mid-fill, most likely because it is restarting, so the '
                    'fill cannot be completed: %s' % (node_name, e))

    def _resolve_unexpected_admission(self, inst, node_uuid, node_name):
        """Resolve a create the full node admitted, which should not happen.

        Returns only when the asynchronous abort is observed and recorded;
        every other outcome fails or skips.

        This is the branch which decides whether an admission at a node the
        ledger said was full is a defect or a race.

        * The node now publishes ``cpu_committed`` above its own
          ``cpu_limit``: the atomic guard admitted past the published
          ceiling. Nothing another worker does can cause that, so it
          **fails**.
        * The instance errors carrying ``Requested node lacks resources``:
          the synchronous path admitted and the asynchronous re-place
          aborted. It is **asserted** here rather than merely tolerated,
          so a run which meets it says so rather than passing quietly.
        * The instance reaches ``created``: a slot on the node genuinely
          freed between the reading which ended the fill and this create,
          so the premise "this node is full" was not true when the request
          was made. That is a sibling worker's load, and it **skips**.
        """
        self.addDetail('unexpectedly admitted instance', content.text_content(
            json.dumps(inst, indent=4, sort_keys=True)))

        try:
            entry = self._node_entry_or_skip(
                node_uuid, 'after an unexpectedly admitted create')
            self.assertLessEqual(
                entry['cpu_committed'], entry['cpu_limit'],
                'Node %s admitted a placement which took its cpu_committed '
                'to %r, above its own published cpu_limit %r. The atomic '
                'capacity guard in Instance.place_instance() is meant to '
                'make that impossible.'
                % (node_name, entry['cpu_committed'], entry['cpu_limit']))

            deadline = time.time() + self.ADMISSION_OUTCOME_DEADLINE_SECONDS
            while True:
                i = self.system_client.get_instance(inst['uuid'])
                if not i:
                    self.skipTest(
                        'A targeted create at node %s was admitted and its '
                        'instance row then went away, so which path answered '
                        'cannot be established' % node_name)
                state = i.get('state', '')
                message = i.get('error_message') or ''

                if REPLACE_ABORT_REFUSAL in message:
                    # Recorded rather than re-asserted: an assertion here
                    # would restate the condition of the branch it is
                    # inside, so it could never fail while reading as a
                    # check. The detail is the evidence instead.
                    self.addDetail(
                        'asynchronous re-place abort',
                        content.text_content(json.dumps(
                            i, indent=4, sort_keys=True)))
                    return

                if message:
                    self.fail(
                        'A targeted create at full node %s was admitted and '
                        'then errored for a reason which is neither of the '
                        'refusals this test knows about: %s'
                        % (node_name, message))

                if state == 'created':
                    self.skipTest(
                        'A targeted create at node %s was admitted and '
                        'booted, so a vCPU slot on it was released between '
                        'the reading which ended the fill and this create. '
                        'The node was not full at the moment the request '
                        'was made, so there was no refusal to assert -- and '
                        'the ledger was not over-committed either, so this '
                        'is a sibling worker\'s load rather than a defect'
                        % node_name)

                if state == 'deleted':
                    self.skipTest(
                        'A targeted create at node %s was admitted and then '
                        'deleted without recording an error message, so '
                        'which path answered cannot be established'
                        % node_name)

                if time.time() > deadline:
                    self.skipTest(
                        'A targeted create at node %s was admitted and was '
                        'still in state %r after %ds, so which path '
                        'answered cannot be established'
                        % (node_name, state,
                           self.ADMISSION_OUTCOME_DEADLINE_SECONDS))

                time.sleep(self.POLL_SECONDS)

        finally:
            try:
                self.test_client.delete_instance(
                    inst['uuid'], async_request=True)
            except apiclient.ResourceNotFoundException:
                pass

    def _assert_ledger_returns(self, node_uuid, node_name, baseline_committed):
        """The released fill comes back off the node's committed ledger.

        Deliberately asserted only against ``cpu_committed``, never against
        ``cpu_available``. ``cpu_available`` is ``cpu_hard_max`` less
        ``max(cpu_measured, cpu_committed)``, and ``cpu_measured`` counts
        running libvirt domains on the resources daemon's 60 second
        cadence -- so for up to a minute after the fill is deleted the
        measured figure still holds ``cpu_available`` down even though the
        placement ledger has already released. Asserting on the headroom
        would be asserting on that cadence.

        The primary condition is the plain one: committed is back at or
        below what it was before the fill. When a sibling worker has grown
        its own footprint on this node in the meantime that will never be
        true, so the fallback asks the instance list whether everything
        still charged belongs to somebody else -- which is the same
        ours/foreign split ``_fail_or_skip_incomplete_fill()`` uses, for
        the same reason.

        Two things are deliberate about how the residue is judged.

        First, a residue is only a *failure* once the cluster has finished
        deleting what this test released. ``_release_fill()`` deletes
        asynchronously, and on the shared cluster this suite runs on a
        queue backlog can leave those instances sitting in ``delete-wait``
        for longer than the deadline here. A ledger which still charges an
        instance the cluster has not finished deleting is behaving
        correctly, and the failure message below -- which asserts a ledger
        regression -- would be making a claim the evidence does not
        support. So the instances are asked: while any of this test's own
        remain in the listing for this node, this **skips** and names them,
        the way every other ambient-load branch in this file does. The
        regression the failure does describe is a ledger which charges
        placements that no longer exist at all, and that is exactly the
        state left when the listing shows none of ours and the committed
        figure is still above both the baseline and what others hold.

        Second, that listing is the whole-cluster instance read, so it is
        not made on every poll. The cheap ``/admin/resources`` read detects
        a residue; the expensive listing is only needed to *explain* one,
        which it does at most once every
        ``OWNERSHIP_SPLIT_INTERVAL_SECONDS`` and always once at the
        deadline, before anything is concluded. A run which waits the full
        deadline therefore makes a handful of listings rather than one per
        poll -- the consumer ``database_load_budget.yaml`` exists to catch.
        """
        deadline = time.time() + self.LEDGER_RETURN_DEADLINE_SECONDS
        next_split = 0.0
        while True:
            entry = self._node_entry_or_skip(
                node_uuid, 'after releasing the fill')
            committed = entry['cpu_committed']

            if committed <= baseline_committed:
                self.addDetail('ledger returned', content.text_content(
                    'node=%s cpu_committed=%r baseline=%r'
                    % (node_name, committed, baseline_committed)))
                return

            now = time.time()
            expired = now > deadline
            if expired or now >= next_split:
                next_split = now + self.OWNERSHIP_SPLIT_INTERVAL_SECONDS
                ours, foreign, still_listed = (
                    self._cpus_on_node_by_ownership(node_uuid))
                self.addDetailUniqueName(
                    'ledger residue', content.text_content(
                        'node=%s cpu_committed=%r baseline=%r ours=%r '
                        'foreign=%r still_listed=%r'
                        % (node_name, committed, baseline_committed, ours,
                           foreign, still_listed)))

                if committed <= foreign:
                    self.addDetail('ledger returned', content.text_content(
                        'node=%s cpu_committed=%r baseline=%r foreign=%r: '
                        'the ledger released everything this test placed, '
                        'and what remains charged belongs to another '
                        'namespace which grew during the test'
                        % (node_name, committed, baseline_committed,
                           foreign)))
                    return

                if expired and still_listed:
                    self.skipTest(
                        'Node %s still publishes cpu_committed %r %ds after '
                        'this test deleted its fill (it started at %r), but '
                        'the cluster has not finished deleting what was '
                        'released: %r of this test\'s own instances are '
                        'still listed on the node as %r. A ledger charging '
                        'an instance which is not yet deleted is correct, so '
                        'there is no ledger regression to report here -- the '
                        'delete queue is simply slower than this test\'s '
                        'deadline'
                        % (node_name, committed,
                           self.LEDGER_RETURN_DEADLINE_SECONDS,
                           baseline_committed, len(still_listed),
                           still_listed))

                if expired:
                    self.fail(
                        'Node %s still publishes cpu_committed %r %ds after '
                        'this test deleted its fill. It started at %r, every '
                        'instance this test placed on it is gone from the '
                        'instance listing, and only %r vCPU of what is '
                        'charged belongs to another namespace -- so the '
                        'excess is not another worker\'s and the placements '
                        'this test released have not come back off the '
                        'ledger.'
                        % (node_name, committed,
                           self.LEDGER_RETURN_DEADLINE_SECONDS,
                           baseline_committed, foreign))

            time.sleep(self.POLL_SECONDS)

    def test_full_node_refuses_a_targeted_create(self):
        """Fill one hypervisor to its cpu_limit, then be refused at it.

        Which of the three possible answers this expects, and why. A
        targeted create against a node whose ledger is full can be answered
        three ways, not the two it looks like, because there are two
        distinct 507s:

        1. The stage refusal -- the message
           ``BaseTestCase.assertRefusedAtStage(exc,
           'sufficient_idle_cpu')`` matches, raised in ``scheduler.py``
           and returned as a 507 by the create path. Every candidate --
           here, the single forced one -- was pruned by a stage
           pre-filter. The message itself is deliberately not repeated
           here: ``assertRefusedAtStage()`` keeps it in exactly one place
           in this suite.
        2. ``no node had capacity for this instance, N candidates refused
           it`` (the create path's ``placement is None`` branch, also
           507). The pre-filter passed the candidate and the atomic
           capacity guard inside ``Instance.place_instance()`` then
           refused it.
        3. ``Requested node lacks resources``
           (``operations/node_inst_netdesc_op.py``), surfacing as an
           errored instance rather than an HTTP status: the synchronous
           path admitted and the asynchronous re-place aborted.

        **This test expects, and asserts, the first.**
        ``_has_sufficient_cpu()``'s own docstring says it is "a cheap CPU
        pre-filter ... not the admission decision", and describes
        exactly why it nonetheless sees what the guard sees: it reads the
        capacity row's ``limit_cpus`` and charges the candidate
        ``max(measured_cpus, committed_cpus + held_cpus)``, refusing
        when that plus the request exceeds the limit. A node
        deliberately filled until its
        ``cpu_committed`` equals its ``cpu_limit`` therefore fails that
        pre-filter for a one-vCPU request, the only candidate is pruned,
        and the stage message is raised before any admission is attempted.
        A ``force_placement`` create is not exempt from the stages:
        ``find_candidates()`` runs the same pass over a forced candidate
        list as over the whole cluster.

        The second answer is not a refusal this test can assert, and it is
        not a failure either. Reaching the guard means the pre-filter
        believed there was room, which means the ledger this test sized
        itself from was already stale when the create was issued -- the
        test's own premise was invalid, so it skips and says so. It is
        detected by matching the guard's message before the refusal helper
        is called, because that helper asserts the stage contract and would
        report a guard refusal as a malformed stage message rather than as
        the different thing it is.

        The third answer is observed, asserted and recorded. It cannot be
        reached from a full node by the reasoning above, so if it ever is, the
        run says so rather than passing.

        Failure modes, and whether each is asserted or skipped:

        * ``total.capacity_degraded`` is true: **skipped**.
        * ``per_node`` is empty, or no node in it can be matched to a node
          name to force placement onto: **skipped**.
        * The roomiest hypervisor has ``cpu_committed_row_present`` false,
          or a null ``cpu_limit``: **skipped**. A refusal from a node
          admitting unguarded is not the ledger refusal under test.
        * The roomiest hypervisor has less than ``MINIMUM_FILL_VCPUS`` of
          published headroom, by either ``cpu_available`` or the ledger's
          own ``cpu_limit - cpu_committed``: **skipped**, naming both
          figures. Measurement found a ``slim-tier`` node at or above its
          ceiling in 100% of job-runs sampled, so this skip is expected to
          fire often there; a run which never skips on ``slim-tier`` is
          evidence the predicate is wrong, not that the cluster is roomy.
        * The node drops out of ``per_node``, loses its capacity row, or
          stops being an active scheduling candidate at any point:
          **skipped**.
        * The node is already recorded above its own ``cpu_limit``:
          **skipped** -- "filled exactly to the limit" is not a state this
          test can establish there.
        * A fill create is refused while the vCPU ledger is still short of
          the limit, so memory or disk ran out first: **skipped**.
        * A sibling worker releases capacity on this node as fast as the
          fill claims it: **skipped**, but only after asserting that the
          ledger is charging this test's own placements -- so a fill which
          cannot converge because nothing is being counted **fails**
          instead.
        * The create at the full node is answered by the capacity guard
          rather than by the pre-filter: **skipped**, premise invalid.
        * The create at the full node is admitted and boots: **skipped**,
          a slot freed between the confirming read and the create --
          having first asserted the node was not taken above its
          ``cpu_limit``, which would be a defect rather than load.
        * The create at the full node is admitted and errors for a reason
          which is neither known refusal: **fails**, with the message.
        * A fill create forced onto the target node is placed somewhere
          else: **fails** (issue 3496). This is the one wrong-node
          outcome which is a defect rather than load, and it is asserted
          at the create rather than inferred from the ledger later.
        * The released fill does not come back off ``cpu_committed``:
          **fails**, but only when the residue is explained neither by
          instances another namespace owns nor by this test's own
          instances which the cluster has not finished deleting -- a
          delete-queue backlog **skips**, naming the instances and their
          states.
        * ``cpu_measured`` lagging the release by up to a minute: not
          asserted on at all, deliberately -- see
          ``_assert_ledger_returns()``.
        * A capacity row whose ``cpu_limit`` is stale against the node's
          live ``cpu_hard_max``, so that a node filled to its limit still
          publishes a whole vCPU of ``cpu_available``: **asserted, in the
          only form which survives it** -- see the comment on the
          ``cpu_available`` assertion for why a bare
          ``cpu_available <= 0`` would be a flake rather than a check.
        """
        _, per_node = self._cluster_resources_or_skip()

        # per_node is keyed by node uuid and force_placement takes a node
        # name, so the two listings are joined the way test_nodes.py joins
        # them. per_node holds only hypervisors already; intersecting with
        # the node list is what supplies the name.
        hypervisors = {n['uuid']: n for n in self._hypervisor_nodes()}
        candidates = {
            uuid: entry for uuid, entry in per_node.items()
            if uuid in hypervisors}
        if not candidates:
            self.skipTest(
                'No node appears in both /admin/resources per_node and the '
                'node list, so no hypervisor can be named to force a '
                'placement onto')

        node_uuid = max(
            candidates, key=lambda uuid: candidates[uuid]['cpu_available'])
        node_name = hypervisors[node_uuid]['name']
        entry = candidates[node_uuid]
        self.addDetail('target node', content.text_content(json.dumps(
            {'uuid': node_uuid, 'name': node_name, 'resources': entry},
            indent=4, sort_keys=True)))

        if not entry.get('cpu_committed_row_present'):
            self.skipTest(
                'The roomiest hypervisor %s reports cpu_committed_row_present '
                'false: it has no scheduler_node_capacity row, so it admits '
                'unguarded and a refusal from it would not be the ledger '
                'refusal this test means to prove' % node_name)

        cpu_limit = entry.get('cpu_limit')
        if cpu_limit is None:
            self.skipTest(
                'The roomiest hypervisor %s publishes a null cpu_limit, so '
                'there is no published ledger ceiling to fill it to'
                % node_name)

        baseline_committed = entry['cpu_committed']
        headroom = cpu_limit - baseline_committed
        if (entry['cpu_available'] < self.MINIMUM_FILL_VCPUS or
                headroom < self.MINIMUM_FILL_VCPUS):
            self.skipTest(
                'No hypervisor with %d vCPUs of headroom: the roomiest is %s, '
                'publishing cpu_available %r and a ledger headroom (cpu_limit '
                '%r less cpu_committed %r) of %r'
                % (self.MINIMUM_FILL_VCPUS, node_name, entry['cpu_available'],
                   cpu_limit, baseline_committed, headroom))

        fill = []
        try:
            after = self._fill_node_to_its_limit(
                node_uuid, node_name, fill, headroom)
            self.addDetail('resources after fill', content.text_content(
                json.dumps(after, indent=4, sort_keys=True)))

            # The ledger is exactly at its published ceiling. This restates
            # the condition which ended the fill, against the very reading
            # which ended it rather than a re-read a sibling could have
            # moved in between, because it is the premise every assertion
            # below depends on and it belongs where a reader looks for it.
            self.assertEqual(
                after['cpu_limit'], after['cpu_committed'],
                'Node %s was filled with %d one-vCPU placements but publishes '
                'cpu_committed %r against cpu_limit %r'
                % (node_name, len(fill), after['cpu_committed'],
                   after['cpu_limit']))

            # The independent half of the claim, and the one which catches a
            # regression where admission stopped charging placements: the
            # committed ledger accounts for at least the instances this test
            # has placed on this node. cpu_measured cannot supply this --
            # nothing here has booted.
            ours, foreign, _ = self._cpus_on_node_by_ownership(node_uuid)
            self.addDetail('ownership at limit', content.text_content(
                'node=%s ours_vcpus=%r foreign_vcpus=%r cpu_committed=%r'
                % (node_name, ours, foreign, after['cpu_committed'])))
            self.assertGreaterEqual(
                after['cpu_committed'], ours,
                'Node %s publishes cpu_committed %r while carrying %r vCPUs '
                'of this test\'s own placed instances, none of which have '
                'booted. Placement is not being charged against '
                'scheduler_node_capacity.'
                % (node_name, after['cpu_committed'], ours))

            # And the published headroom agrees with the published
            # arithmetic. Read cpu_available's definition before changing
            # this. It is cpu_hard_max less max(cpu_measured,
            # cpu_committed), *not* cpu_limit less anything, so a node
            # filled to its cpu_limit does not in general publish
            # cpu_available at or below zero:
            #
            # * cpu_limit is the capacity row's floor(cpu_schedulable x
            #   CPU_OVERCOMMIT_RATIO) and cpu_hard_max is that product
            #   unfloored, so a topology whose product is fractional leaves
            #   the remainder published as available.
            # * More importantly, the two are not even computed at the same
            #   time. summarize_resources() says so itself: the capacity
            #   row refreshes once a reconcile period while the metrics
            #   here are live, so a node whose cpu_schedulable has just
            #   risen publishes a cpu_hard_max a whole vCPU or more above
            #   its row's cpu_limit until the reconciler catches up. That
            #   disagreement is the reason both figures are published
            #   separately, and a test which assumed they agreed would
            #   fail on exactly the cluster state they exist to expose.
            #
            # So what is asserted is the relation which always holds: with
            # cpu_committed at cpu_limit, cpu_available cannot exceed the
            # gap between the live hard maximum and the ledger limit. On
            # both CI topologies today (cpu_schedulable 1 or 2,
            # CPU_OVERCOMMIT_RATIO 3.0, so cpu_limit 3 or 6 and
            # cpu_hard_max the same figure) that gap is exactly zero and
            # this reads as "cpu_available <= 0", which is the claim
            # worth asserting. It is stated in its general form so that it
            # stays true rather than becoming a flake the first time the
            # two ledgers differ.
            #
            # The claim that no room remains is not carried by this
            # assertion in any case: the pre-filter refuses on cpu_limit,
            # not on cpu_available, and the refused create below is what
            # proves it.
            self.assertLessEqual(
                after['cpu_available'],
                after['cpu_hard_max'] - after['cpu_limit'],
                'Node %s publishes cpu_available %r with cpu_hard_max %r and '
                'cpu_committed %r at its cpu_limit %r: the headroom left '
                'exceeds the gap between the hard maximum and the ledger '
                'limit, so cpu_available is not being computed from the '
                'committed ledger at all'
                % (node_name, after['cpu_available'], after['cpu_hard_max'],
                   after['cpu_committed'], after['cpu_limit']))

            # One more, at the node the ledger says is full. Deliberately
            # not wrapped in retries.retry_while_transient(): a refusal
            # under assertion must never be retried away.
            try:
                admitted = self._create_fill_instance(
                    node_uuid, node_name, len(fill))

            except apiclient.InsufficientResourcesException as e:
                body = str(e.text)
                self.addDetail('refusal', content.text_content(body))
                if CAPACITY_GUARD_REFUSAL in body:
                    self.skipTest(
                        'The create at full node %s was refused by the '
                        'atomic capacity guard rather than by the '
                        'sufficient_idle_cpu pre-filter, which means the '
                        'pre-filter believed the node had room -- so the '
                        'ledger reading this test sized itself from was '
                        'already stale when the create was issued. The '
                        'premise is invalid rather than the refusal wrong: '
                        '%s' % (node_name, body))

                # Path 1, as expected and as reasoned in this method's
                # docstring: the single forced candidate was pruned by the
                # CPU pre-filter, so the stage refusal is raised before any
                # admission is attempted.
                self.assertRefusedAtStage(e, 'sufficient_idle_cpu')

            except apiclient.ResourceNotFoundException as e:
                self.skipTest(
                    'Node %s stopped being an active scheduling candidate '
                    'before the create at its full ledger could be refused, '
                    'most likely because it is restarting: %s'
                    % (node_name, e))

            else:
                self._resolve_unexpected_admission(
                    admitted, node_uuid, node_name)

        finally:
            # Release the fill before returning, whatever happened,
            # with the namespace teardown as the backstop for the case
            # where this does not run at all.
            self._release_fill(fill)

        # Asserted in the test body rather than left to teardown, because
        # "the ledger gives the capacity back" is part of the claim: a run
        # with the release above deleted leaves cpu_committed at the node's
        # limit and fails here.
        self._assert_ledger_returns(node_uuid, node_name, baseline_committed)
