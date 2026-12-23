# Copyright 2019 Michael Still and contributors
"""Size a request beyond what any node in a cluster could ever serve.

Every function here is a pure function of a ``per_node`` entry from
``/admin/resources`` (``scheduler.summarize_cluster_resources()``), or of a
single number read from one. The distinction the whole file turns on is
*ceiling* versus *headroom*: a ceiling (``cpu_limit``, ``cpu_hard_max``,
``ram_max``) does not move when ambient load changes, while headroom
(``cpu_available``, ``ram_available``, ``disk_available``) *grows* when
a sibling stestr worker deletes an instance -- so a request sized one
unit beyond headroom can become servable between the read and the
create. Sizing an "impossible" request from a ceiling is therefore the
difference between a saturation test which proves a refusal and one which
flakes.

``cluster_ci_tests/test_saturation.py`` is the caller. The arithmetic
is kept here rather than in that test for the reason ``retries.py``
gives for itself: this module imports nothing from the rest of the
suite and nothing from ``shakenfist_client``, so
``shakenfist/tests/tools/test_ci_saturation.py`` can load it by path and
exercise its boundaries directly. The functional suite is a client of a
deployed cluster and cluster CI only runs in the merge queue, so logic
which lives in a test module there cannot be checked before merging.

A second, smaller thing lives here for the same reason: the structural
minimums a cluster CI topology has to meet (``MINIMUM_NODES`` and the
three constants beside it) and the function which says which of them a
deployed cluster misses. That one reads the whole ``per_node`` mapping
and the ``GET /nodes`` list rather than a single entry, but it is the
same kind of thing -- arithmetic over a published reading, with no cluster
needed to check it -- so ``shakenfist/tests/tools/test_ci_structural_minimum.py``
exercises those boundaries in ``pre-commit`` instead of in a merge-queue
cluster job.

A third thing is here for a sharper version of that reason.
``provider_is_expected()`` decides whether a deployment is one an
identity provider was stood up on, which is what makes a missing
provider a failure on one topology and a skip everywhere else. That
verdict is only ever reached on the weekly lane which carries a
provider, so a mistake in it cannot be found on a pull request at all --
and the two ways of getting it wrong are a merge gate which fails on
every cluster and a skip indistinguishable from coverage which has never
worked. ``shakenfist/tests/tools/test_ci_oidc_login_guard.py`` exercises it
over every roster shape the fleet can present.

A fourth thing is here for the sharpest version of it again.
``affinity_reading()`` decides whether one affinity scoring event can be
asserted on at all, which is what separates a run the cluster was too
busy to say anything about -- a skip -- from a scheduler which dropped
the affinity target for no reason a filter owns, which is a failure.
Both used to skip (issue 5110), so a regression in the admission
filters arrived as a green run and nothing counted how often it
happened. The verdict is reached from the scheduler's own per-stage
``dropped`` payloads rather than from the topology, and
``shakenfist/tests/tools/test_ci_affinity_reading.py`` exercises it over every
shape those payloads can take.

A fifth thing joins it, because it is the step before it and has the
same two ways of being wrong. ``unforced_affinity_event()`` picks
*which* of an instance's events that verdict is reached from. Picking a
forced pass skips every affinity run in the suite forever, and -- since
issue 5128 split each decision into a tenant half and a deciding-node
half -- picking the instance's copy instead of the node's fails every
one of them as a scheduler regression, because the breakdown is only on
the node's. ``truncation_note()`` is the other half of saying so: a read
which came back at the API's cap cannot be told from a complete one, and
a caller which found no event has to be able to report which it was.
Both were in ``cluster_ci_tests/test_scheduler.py`` and so unreachable
from a pull request.
"""

import math


def one_unit_beyond(value, minimum=1):
    """The smallest int that is both >= ``minimum`` and > ``value``.

    The contract is exactly those two properties, and
    ``shakenfist/tests/tools/test_ci_saturation.py`` asserts them directly
    rather than asserting particular return values: a request sized from
    this must exceed ``value`` (or the refusal under test never arrives)
    and must stay a request a cluster would entertain at all.

    ``value`` is a published headroom or ceiling figure, which can be
    fractional (``cpu_hard_max`` is ``cpu_schedulable *
    CPU_OVERCOMMIT_RATIO``, unfloored) and can be negative -- a node
    already over its own ledger, for example after a capacity row's limit
    was lowered, reports negative ``cpu_available``, ``ram_available`` or
    ``disk_available``.

    ``math.floor`` rather than a truncating ``int()`` cast because
    ``floor(value) + 1`` is the *smallest* integer strictly greater than
    ``value``, which is what "one unit beyond" means. Truncation would not
    be unsafe -- it rounds a negative value towards zero, so it returns a
    larger figure which still exceeds ``value`` -- and with ``minimum`` at
    1 the two cannot even be told apart, since every negative ``value``
    floors to at most 0 and is then clamped. (An earlier draft of this
    docstring claimed truncation could land the result back inside what
    the node can serve. It cannot; the flooring is about saying precisely
    what is meant, not about correcting a defect.)

    ``minimum`` keeps the result a sane positive request (a 1 vCPU, 1 MB
    or 1 GB ask, at the smallest) when every node is already saturated on
    the dimension being sized, which is when ``value`` goes negative.
    """
    return max(minimum, int(math.floor(value)) + 1)


def effective_cpu_ceiling(per_node_entry):
    """The real per-node vCPU ceiling ``_has_sufficient_cpu()`` enforces.

    ``summarize_cluster_resources()`` (``shakenfist/scheduler.py``) publishes
    ``cpu_limit`` as ``None`` for a node the capacity reconciler has not
    written a ``scheduler_node_capacity`` row for yet, or ever (an
    "unguarded" node). The scheduler does not then treat that node as
    limitless: ``_has_sufficient_cpu()`` falls back to the node's own
    live ``cpu_hard_max`` (``limit_cpus = row['limit_cpus'] if row else
    hard_max_cpus``), and ``cpu_hard_max`` is computed and published for
    every hypervisor unconditionally, independent of whether it has a
    capacity row. Treating a ``None`` ``cpu_limit`` as zero, or excluding
    the node from the ``max()`` entirely, would understate an unguarded
    node's real ceiling: if that node's live ``cpu_hard_max`` happens to
    be the largest ceiling in the cluster, a request sized only from the
    guarded nodes' ``cpu_limit`` values would still be admitted there,
    and this test would wrongly assert a 507 that never arrives.
    """
    cpu_limit = per_node_entry.get('cpu_limit')
    if cpu_limit is not None:
        return cpu_limit
    return per_node_entry.get('cpu_hard_max', 0)


def effective_ram_ceiling(per_node_entry):
    """The real per-node memory ceiling, immune to ambient headroom moving.

    Unlike ``cpu_available`` or ``disk_available``, ``ram_max``
    (``summarize_cluster_resources()``, ``memory_max * config.RAM_OVERCOMMIT_RATIO``)
    is a published *ceiling*: it is derived from the node's physical memory
    and the overcommit ratio, published unconditionally for every
    hypervisor, and does not move when a sibling stestr worker frees RAM by
    deleting an instance. Sizing this test from ``ram_available`` instead
    would be sizing from headroom, which another worker can *increase* at
    any moment -- if a sibling frees more than one unit on the node that
    held the maximum at read time, an "impossible" request sized from
    headroom becomes possible between the read and the create, and the
    test flakes. The memory and disk sizing here originally named
    headroom fields rather than ceilings, and was corrected for exactly
    that reason; the CPU sizing was always right.

    A guarded node's real ceiling can additionally be bounded *below*
    ``ram_max`` by its capacity row's own ``limit_memory_mb`` -- not
    published directly, but recoverable as ``ram_available +
    ram_committed`` for exactly the node where that ledger bound is the
    one binding ``ram_available`` (``summarize_cluster_resources()``: when the
    ledger bound wins the ``min()``, ``ram_available == limit_memory_mb -
    ram_committed``, so adding ``ram_committed`` back recovers
    ``limit_memory_mb`` exactly; when the measurement bound wins instead,
    or the node is unguarded and ``ram_committed`` is 0, the
    reconstruction falls at or below ``ram_max`` and contributes nothing
    to the ``max()``). Taking ``max(ram_max, ram_available +
    ram_committed)`` per node is therefore defensive rather than a
    normal-case correction: it costs nothing when the two agree, and it
    stops a node whose ledger limit has drifted above its measured
    ``ram_max`` (a reconcile overdue, or a manually raised claim) from
    silently capping what this test believes the cluster's true ceiling
    is.

    A missing or zero ``ram_max`` -- like a ``None`` ``cpu_limit`` -- must
    not drop the node out of the surrounding ``max()`` or read as a zero
    ceiling: ``.get('ram_max') or 0`` only supplies the identity element
    for the ``max()`` against the reconstructed ledger figure below, it
    never substitutes for a missing ceiling the way a bare, uncompared
    ``0`` would.
    """
    ram_max = per_node_entry.get('ram_max') or 0
    ram_available = per_node_entry.get('ram_available', 0)
    ram_committed = per_node_entry.get('ram_committed', 0)
    return max(ram_max, ram_available + ram_committed)


# The structural minimum a cluster CI topology has to meet before the
# cluster suite's results mean anything. The first three are preconditions
# tests in ``cluster_ci_tests`` already read and *skip* on,
# which is why they are gathered here rather than left implicit: a
# topology shrunk below one of them does not fail, it quietly stops
# proving the thing the test was written to prove.
#
# Database-node count is deliberately not among them. ``slim-primary``
# deploys exactly one (its primary carries ``database_node`` without
# ``hypervisors``), so ``test_database_tier.py:37`` skips there by
# design and asserting two would fail both of that topology's jobs.

# What ``test_scheduler.py``'s ``test_affinity`` and
# ``test_binary_affinity_prefers_the_tagged_node`` each skip
# below. Both count every node ``GET /nodes`` lists, whatever its roles,
# so this counts the same way.
MINIMUM_NODES = 3

# No single test reads this one, which is why it is worth asserting: the
# node count above is satisfied by infrastructure nodes which schedule
# nothing (``slim-primary``'s primary is a database node and not a
# hypervisor), so a topology could hold three nodes while offering the
# scheduler fewer places to put an instance than the affinity tests
# reason about. Both cluster topologies deploy at least three
# hypervisors today.
MINIMUM_HYPERVISORS = 3

# What ``test_network_lifecycle.py:53`` skips below, and one more than
# ``test_stray_vxlan.py:298`` skips below. The network node carries a
# device for every active network whether or not it hosts an instance,
# so both tests need hypervisors which are *not* it to tell a
# teardown apart from a no-op.
MINIMUM_NON_NETWORK_HYPERVISORS = 2

# The total schedulable vCPU ledger, summed across hypervisors. Nothing
# skips on this; it is the figure which decides whether the cloud is
# big enough and no existing test reads, and node count alone would not
# have caught ``slim-tier`` at a total of 12 -- that cloud had three
# nodes and was the undersized cloud which prompted these minimums.
#
# 24 is exactly ``slim-tier``'s present total, so the floor sits on the
# smaller of the two deployed topologies -- which has no slack -- and any
# reduction to it fails immediately and by name. ``slim-primary`` clears
# it at 27. The deliberate cost is that a future, smaller-on-purpose
# topology cannot be deployed without editing this constant in the same
# change.
MINIMUM_HYPERVISOR_LEDGER = 24


def hypervisor_ledger(per_node):
    """The cluster's total schedulable vCPU ledger, read as admission reads it.

    ``summarize_cluster_resources()`` publishes a ``per_node`` entry only for a
    node whose metrics say ``is_hypervisor`` and whose queue is not over
    ``UNREASONABLE_QUEUE_LENGTH`` (``shakenfist/scheduler.py:1052-1057``),
    so every entry in the mapping is already a hypervisor and no
    filtering is done here.

    Each node contributes ``effective_cpu_ceiling()`` rather than its raw
    ``cpu_limit``, and that matters most at exactly the moment this
    figure is first read. Measurement found a contiguous prefix of 9 to
    14 samples -- 135 to 210 seconds -- at the start of every one of 204
    job-runs in which *every* node's capacity row reads absent at once,
    publishing ``cpu_limit: None`` while ``total.capacity_degraded``
    stayed false: an unpopulated table during warm-up, not a failed read.
    The scheduler does not treat those nodes as having no ledger, it
    falls back to their live ``cpu_hard_max``, and so does this. Summing
    ``cpu_limit or 0`` instead would read a healthy cluster as a zero
    ledger for the first three minutes of its life.

    A hypervisor which has published no fresh metrics at all is absent
    from the mapping and contributes nothing. That is a genuine
    under-count and is deliberately not corrected here, because from
    this mapping it is indistinguishable from a node which has been
    removed from the cluster. It is the caller's business to wait it out
    (``retries.retry_while_transient()``), not this function's to guess.
    """
    return sum(effective_cpu_ceiling(entry) for entry in per_node.values())


def is_single_machine(nodes):
    """Whether a reading is a single-machine deployment, not a shrunken cluster.

    ``cluster-ci.conf`` is not only run against cluster topologies.
    The weekly ``debian-13-localhost`` lane in ``functional-lanes.yml``
    runs it against the ``localhost`` topology,
    deliberately, to find anything in the cluster suite which breaks on
    one node. Every structural minimum here is unmeetable there, so an
    assertion which fails on an unmet minimum has to know the difference
    between a cluster that shrank and a deployment that was never a
    cluster.

    The count is the load-bearing half, and it means more than it looks
    like it does. ``nodes`` is the roster ``GET /nodes`` publishes, and a
    roster does not shrink when a node goes quiet -- that is what
    ``per_node``'s liveness filtering is for, and why the ledger is read
    from ``per_node`` and the counts from here. A node record survives
    its node going away. So a roster of one is not "one node survived",
    it is "one node ever joined", which is a deploy that never built a
    cluster rather than a cluster that lost its members.

    The role check on top is belt and braces, and it is deliberately not
    justified by the topologies: ``slim-tier``'s primary carries
    ``database_node``, ``network_node`` and ``hypervisors`` all at once
    (``ansible/ci-topology-slim-tier.yml`` in shakenfist/actions, which
    this repository consumes at ``@main`` with no pin), so "no cluster node holds
    every role" would be false if anyone said it. What the check buys is
    narrower and still worth having -- a one-node reading which is *not*
    the single-machine shape is something nobody deployed on purpose, and
    is reported rather than excused.
    """
    nodes = nodes or []
    if len(nodes) != 1:
        return False

    node = nodes[0]
    return bool(node.get('is_hypervisor')
                and node.get('is_network_node')
                and node.get('is_database_node'))


# The roles the node an identity provider is stood up on carries, all
# three at once. It is not a description of a provider's requirements --
# a container needs no role at all -- it is the shape which identifies
# the one topology sized to host one, and it is deliberately the same
# three flags ``is_single_machine()`` reads just above. The two are told
# apart by node count and nothing else, which is why the carve-out below
# comes first.
# Each as (the flag Node.external_view() publishes, what to call it in a
# sentence), because the verdict's reason is read by a person looking at a
# job's output and "carries is_database_node" is not a sentence.
PROVIDER_NODE_ROLES = (('is_hypervisor', 'hypervisor'),
                       ('is_network_node', 'network'),
                       ('is_database_node', 'database'))


def provider_is_expected(nodes, local_addresses):
    """Whether this deployment is one an identity provider was stood up on.

    Returns an ``(expected, because)`` pair, where ``because`` is the
    reading the verdict was reached on, written to be quoted verbatim in
    whatever the caller does with it. ``cluster_ci_tests/test_oidc_login.py``
    quotes it in a passing run's details, in its skip and in its failure,
    so a job's output says which branch was taken and not only what
    happened.

    ``nodes`` is the roster ``GET /nodes`` publishes; ``local_addresses``
    is the set of IPv4 addresses configured on the host running the
    suite, which is how the caller already identifies itself in a roster
    (``base.TestCaseWithCleanup._node_is_local()``, by mesh IP rather
    than by name, because the Shaken Fist node name and the OS fqdn
    differ in CI).

    Here, as a pure function of those two readings, for the reason the
    module docstring gives: the verdict decides whether a missing
    provider is a failure or a skip on a lane that runs neither on
    ``pull_request`` nor in the merge queue, so a mistake in it surfaces
    up to a week later as either a red weekly job on every cluster or a
    skip nobody can tell from a provider which has never worked. Nothing
    checkable only on that lane should decide that.

    The role test is all three of ``PROVIDER_NODE_ROLES`` together, and
    not the hypervisor role alone. The hypervisor flag by itself is
    enough to separate the two topologies deployed today -- the
    merge-gating primary carries the database role and is not a
    hypervisor -- but it is weaker than the invariant
    ``test_ci_oidc_login_guard.py`` proves on this function's behalf,
    which is that the provider's topology has a node carrying all three
    and no merge-gating topology has one. A merge-gating primary which
    gained the hypervisor role alone would satisfy the weaker test on
    every merge-gating lane and fail every test in that file on every
    merge; under the stronger one it reads as "no provider expected" and
    skips. Keeping the runtime check the same shape as the proven
    invariant is the point: the two sides of the reasoning are then one
    fact rather than two which can drift apart.
    """
    nodes = nodes or []
    local_addresses = local_addresses or set()

    if is_single_machine(nodes):
        return False, (
            'this is a single machine deployment -- one node holding every '
            'role -- which the cluster suite is run against deliberately '
            'and on which no provider is stood up')

    local = [n for n in nodes if n.get('ip') in local_addresses]
    if not local:
        return False, (
            'the host running this suite is not one of the cluster\'s %d '
            'nodes, so it is not a deployment anything stood a provider up '
            'on' % len(nodes))

    node = local[0]
    held = [name for flag, name in PROVIDER_NODE_ROLES if node.get(flag)]
    if len(held) != len(PROVIDER_NODE_ROLES):
        return False, (
            'the host running this suite is cluster node %s, which carries '
            '%s -- the topology which carries a provider gives its primary '
            'the hypervisor, network and database roles together'
            % (node.get('name'),
               '%s and not the others' % ', '.join(held) if held
               else 'none of those three roles'))

    return True, (
        'the host running this suite is cluster node %s, which carries the '
        'hypervisor, network and database roles together' % node.get('name'))


def _violation(requirement, observed, minimum, consequence):
    """One unmet minimum, as a record which can be both counted and printed."""
    return {
        'requirement': requirement,
        'observed': observed,
        'minimum': minimum,
        'message': '%s: %s, below the minimum of %s -- %s' % (
            requirement, observed, minimum, consequence),
    }


def structural_minimum_violations(per_node, nodes):
    """Which of the structural minimums a deployed topology fails to meet.

    ``per_node`` is ``/admin/resources``'s mapping of node uuid to
    published resources; ``nodes`` is the ``GET /nodes`` list. Returns a
    list of violation records -- ``requirement``, ``observed``,
    ``minimum`` and a ``message`` naming what stops being proved -- and
    an empty list when the topology is big enough. What an unmet minimum
    *means* is the caller's decision; this only counts.

    Roles are read from each node record's own ``is_hypervisor`` and
    ``is_network_node`` flags (published by ``Node.external_view()``,
    ``shakenfist/node.py:554``) rather than inferred from presence in
    ``per_node``, because the two say different things. Presence in
    ``per_node`` is a liveness statement -- fresh metrics, and a queue
    under the unreasonable length -- and a hypervisor which is briefly
    missing from the roster has not stopped being a hypervisor. The
    flags are also what ``base._hypervisor_nodes()`` filters on, and so
    what ``test_network_lifecycle.py``'s skip counts, so counting them
    the same way means this assertion and that skip cannot disagree
    about the same cluster. The ledger is the one figure which must come from
    ``per_node``, because that is the only place it is published.
    """
    nodes = nodes or []
    per_node = per_node or {}

    hypervisors = [n for n in nodes if n.get('is_hypervisor')]
    non_network_hypervisors = [
        n for n in hypervisors if not n.get('is_network_node')]

    # The ledger is the one figure summed over per_node rather than over
    # the roster, and per_node is a liveness statement: a hypervisor whose
    # metrics have gone stale, or whose queue is over
    # UNREASONABLE_QUEUE_LENGTH, is simply absent from it
    # (shakenfist/scheduler.py:1052-1057). The sum is then a true reading
    # of what the scheduler can see and a misleading one about the
    # topology, and the two are indistinguishable from the total alone.
    # The cluster suite runs five stestr workers with no group_regex while
    # test_saturation deliberately fills a hypervisor, so long queues and
    # late metrics are a condition this suite creates for itself. Naming
    # the gap in the message is the difference between an operator looking
    # at the topology file and looking for a missing node.
    reporting = [n for n in hypervisors if n.get('uuid') in per_node]
    ledger_consequence = (
        'the cluster publishes less schedulable vCPU than the smaller '
        'of the two cluster CI topologies does today')
    if len(reporting) < len(hypervisors):
        ledger_consequence += (
            ', and it is summed over %d of %d rostered hypervisors -- the '
            'rest published no fresh metrics, so this may be a node '
            'missing rather than a topology shrinking'
            % (len(reporting), len(hypervisors)))

    checks = (
        ('nodes', len(nodes), MINIMUM_NODES,
         "test_scheduler.py's test_affinity and "
         'test_binary_affinity_prefers_the_tagged_node both skip below '
         'this, so both would pass vacuously'),
        ('hypervisors', len(hypervisors), MINIMUM_HYPERVISORS,
         'the scheduler has fewer places to put an instance than the '
         'affinity tests reason about'),
        ('non_network_hypervisors', len(non_network_hypervisors),
         MINIMUM_NON_NETWORK_HYPERVISORS,
         'test_network_lifecycle.py skips below this (and '
         'test_stray_vxlan.py below one), so network teardown stops '
         'being checked'),
        ('hypervisor_ledger', hypervisor_ledger(per_node),
         MINIMUM_HYPERVISOR_LEDGER, ledger_consequence),
    )

    return [_violation(*check) for check in checks if check[1] < check[2]]


# What one poll of the deployed topology reads as. The test in
# cluster_ci_tests/test_nodes.py waits out the transient ones and asserts
# on the rest, so the transient set lives beside the statuses rather than
# as a string tuple at the call site, where a misspelt member would make
# the assertion fire on the first poll of a cold cluster and be found
# only in the merge queue.
READING_MET = 'met'
READING_UNMET = 'unmet'
READING_UNREADABLE = 'unreadable'
READING_SINGLE_MACHINE = 'single machine'
READING_UNCONFIRMED_SINGLE_MACHINE = 'unconfirmed single machine'
TRANSIENT_READINGS = (READING_UNMET, READING_UNREADABLE,
                      READING_UNCONFIRMED_SINGLE_MACHINE)


def classify_reading(per_node, nodes, previous=None):
    """What a poll of the deployed topology says, and why.

    Returns a ``(status, violations)`` pair: one of the ``READING_*``
    statuses above, and the list ``structural_minimum_violations()``
    returned (empty unless the status is ``READING_UNMET``). ``previous``
    is the status the last poll classified as, or None on the first.

    A single-machine reading is the only one which ends the wait without
    the minimums being met, so it is not believed on sight. It is
    reported as ``READING_UNCONFIRMED_SINGLE_MACHINE`` -- transient --
    until a second consecutive poll reads the same way. A roster does not
    shrink, but it does grow: ``slim-tier``'s primary alone carries every
    role, so a first poll which caught only the primary registered would
    otherwise skip the assertion on a real cluster, which is the vacuous
    pass it exists to prevent. The confirmation costs a real single
    machine one poll interval.
    """
    if is_single_machine(nodes):
        if previous in (READING_SINGLE_MACHINE,
                        READING_UNCONFIRMED_SINGLE_MACHINE):
            return READING_SINGLE_MACHINE, []
        return READING_UNCONFIRMED_SINGLE_MACHINE, []

    violations = structural_minimum_violations(per_node, nodes)
    return (READING_UNMET if violations else READING_MET), violations


# A fourth thing, for the same reason: whether one affinity scoring
# event can be asserted on at all. See the module docstring.

# The filter stages ``find_candidates()`` runs before it scores
# affinity, as of ``shakenfist/scheduler.py:1611-1733``, split by what a
# drop at each one means for an affinity assertion. A candidate the
# cluster momentarily had no room for is a choice the scorer never had,
# so a run which lost its choices there carries no information about
# affinity. A candidate dropped anywhere else did not go away through
# scarcity, and in this test's situation it cannot have gone away
# legitimately: the affine node hosts the instance the scored one is
# affine to, so it is a hypervisor by construction, and these tests set
# no hard affinity constraint for ``affinity_constraints`` to refuse.
#
# ``queue_state`` and ``sufficient_idle_disk`` are deliberately in
# neither tuple. Both run *after* the scorer, so a node they dropped was
# in ``affinity_detail`` and cannot be the reason one is missing from it.
AFFINITY_SCARCITY_STAGES = ('cpu_max_per_instance',
                            'sufficient_idle_cpu',
                            'sufficient_idle_memory',
                            'sufficient_free_disk')

# What one affinity scoring event is worth. ``AFFINITY_SCORED`` is a run
# the assertion can fail on, so it is asserted; ``AFFINITY_SCARCE`` is a
# run which could not have failed, so it skips; ``AFFINITY_UNEXPLAINED``
# is a degeneracy nothing accounts for, which is the shape a regression
# arrives in and so fails.
AFFINITY_SCORED = 'scored'
AFFINITY_SCARCE = 'scarce'
AFFINITY_UNEXPLAINED = 'unexplained'


def stage_drops(events, request_id=None):
    """Which filter stage dropped each candidate of a scheduling pass, and why.

    ``events`` is the instance's ``schedule*`` audit events; the return
    is a mapping of node name to a ``(stage, reason)`` pair, taken from
    the ``dropped`` payload each stage publishes
    (``Scheduler._log_and_raise_on_error()``). A node dropped at more
    than one stage cannot happen in one pass -- the stages filter one
    list in place -- so a later entry only ever overwrites an earlier
    pass's.

    ``request_id`` confines the reading to one pass, and should be the
    one the affinity event carries. ``find_candidates()`` runs again for
    preflight, in the queue daemon with no flask request and so with no
    request id, and those passes force a single candidate: folding their
    drops in would attribute the create pass's missing candidates to a
    filter which never saw them. Passing None reads every pass, which is
    the honest answer when the affinity event carries no id either.
    """
    drops = {}
    for event in events or []:
        message = str(event.get('message') or '')
        if ' at stage ' not in message:
            continue
        if request_id and event.get('request_id') != request_id:
            continue

        # 'schedule at stage <stage>' and 'schedule has no candidates at
        # stage <stage>, aborting' are the two spellings.
        stage = message.split(' at stage ', 1)[1].split(',', 1)[0].strip()
        dropped = (event.get('extra') or {}).get('dropped') or {}
        for node, reason in dropped.items():
            drops[node] = (stage, reason)

    return drops


def affinity_reading(detail, affine_node, drops):
    """Whether an affinity scoring event can be asserted on, and why not.

    Returns a ``(status, because)`` pair, where ``because`` is written to
    be quoted verbatim into an assertion, a skip or a failure.

    ``detail`` is the scorer's ``affinity_detail`` payload -- one entry
    per node it actually considered -- ``affine_node`` the node the test
    asked to be near or away from, and ``drops`` what
    ``stage_drops()`` read for the same pass.

    Two degeneracies make a run say nothing about affinity, and neither
    may pass: the assertion cannot fail, so a pass would not be
    evidence. What this decides is which of them is the cluster being
    small and which is the scheduler misbehaving, and it decides it from
    the drops rather than from the topology. The topology cannot answer
    it -- ``slim-tier`` runs the same suite on three hypervisors and
    ``slim-primary`` on four, so a count-based guard either fails every
    small-cluster run or excuses every large one -- while the drops say,
    per run, whether a resource filter took the choice away.
    """
    detail = detail or {}
    drops = drops or {}

    if not detail:
        return AFFINITY_UNEXPLAINED, (
            'the scorer published no affinity_detail at all, so there is '
            'no scoring to read. A missing payload means the scheduler '
            'stopped publishing it, not that the run was degenerate')

    if affine_node not in detail:
        if affine_node not in drops:
            return AFFINITY_UNEXPLAINED, (
                'affine node %s is not one of the %d candidate(s) the '
                'scorer considered (%s), and no filter stage recorded '
                'dropping it, so nothing accounts for its absence'
                % (affine_node, len(detail), ', '.join(sorted(detail))))

        stage, reason = drops[affine_node]
        if stage not in AFFINITY_SCARCITY_STAGES:
            return AFFINITY_UNEXPLAINED, (
                'affine node %s was dropped at stage %s (%s), which is not '
                'a resource shortage. That node hosts the instance this '
                'one is affine to, so it is a hypervisor and satisfies '
                'every hard constraint these tests set' % (
                    affine_node, stage, reason))

        return AFFINITY_SCARCE, (
            'affine node %s was dropped at stage %s (%s) before affinity '
            'was scored, so this run says nothing about affinity in '
            'either direction' % (affine_node, stage, reason))

    if len(detail) < 2:
        scarce = sorted(
            (node, stage, reason) for node, (stage, reason) in drops.items()
            if stage in AFFINITY_SCARCITY_STAGES)
        if not scarce:
            return AFFINITY_UNEXPLAINED, (
                'the scorer considered one candidate (%s) and no resource '
                'filter dropped any other, so the candidate set did not '
                'collapse through scarcity -- something else narrowed it'
                % ', '.join(sorted(detail)))

        return AFFINITY_SCARCE, (
            'the scorer considered one candidate (%s) because %s, so '
            'affinity was never consulted' % (
                ', '.join(sorted(detail)),
                '; '.join('%s was dropped at stage %s (%s)' % entry
                          for entry in scarce)))

    return AFFINITY_SCORED, (
        'the scorer considered %d candidates (%s), affine node %s among '
        'them' % (len(detail), ', '.join(sorted(detail)), affine_node))


# A fifth thing, and the same reason once more: which of an instance's
# events an affinity assertion is entitled to read, and whether the read
# which produced them could have seen it at all.

AFFINITY_EVENT = 'schedule have highest affinity'
SCHEDULE_INPUTS_EVENT = 'schedule inputs'

# The events endpoint's hard cap. Both arguments of the reads below
# matter: the rows come back newest first and an instance's scheduling
# events are its oldest -- behind all of its networking, image, boot
# and agent events -- so the endpoint's default of 100 returns the
# newest hundred and drops exactly the ones an affinity assertion
# needs. The audit filter is what keeps a busy create inside the cap
# rather than being tidiness.
EVENT_READ_LIMIT = 1000


def scheduler_events(client, instance_uuid, limit=EVENT_READ_LIMIT):
    """One instance's scheduler audit trail, both halves.

    Returns an ``(events, incomplete)`` pair, where ``incomplete`` is
    the reads which cannot be relied upon -- ``truncation_note()`` turns
    it into a sentence.

    The arithmetic behind each stage -- the dropped maps, the affinity
    breakdown, the load detail and the selection weights -- is not on
    the instance at all. It is recorded against the node which *made*
    the decision, because per-node capacity and load figures are
    administrator-only and an instance's events are readable by the
    namespace which owns it (issue 5128). Which node that was is not
    knowable from a test, so every node's audit trail is read and the
    copies belonging to this instance are selected by the instance uuid
    each one carries in its extra. Both halves come back as one list: a
    reader which wants the arithmetic asks for the half carrying
    ``extra.instance``.

    Two things put a read on ``incomplete``, and they have the same
    consequence for a caller. One is a read which came back at the cap,
    which the rows themselves do not distinguish from a complete one --
    and that matters for a node in a way it does not for an instance,
    because a node's event log is shared by the whole cluster and the
    newest thousand audit rows of a busy cluster-CI node can begin
    after this instance was placed.

    The other is a read which raised. Every read here is contained,
    because no read here is an assertion: the client is a separately
    versioned package, and these reads walk a cluster the suite is
    actively creating and deleting instances on, so a node which goes
    away between the node list and its own read answers 404 and a client
    whose signature has moved raises a TypeError. Propagating either
    fails an affinity test as a scheduler regression, which is the
    reading ``truncation_note()`` exists to prevent -- the same
    containment, and for the same reason, as the diagnostic read in
    ``cluster_ci_tests/test_stray_vxlan.py``.

    This lives here rather than in the cluster test which calls it for
    the reason ``unforced_affinity_event()`` does: that file runs only
    in the merge queue, so a skip which swallows something it should not
    is otherwise found nowhere. A failed read that returns no events and
    says nothing about why is indistinguishable from a scheduler which
    stopped publishing, which is the failure this function is written to
    avoid, so the branch which produces it needs a test.
    """
    incomplete = []
    events = []

    try:
        read = client.get_instance_events(
            instance_uuid, event_type='audit', limit=limit)
        if len(read) >= limit:
            incomplete.append('instance %s' % instance_uuid)
        events.extend(e for e in read
                      if str(e.get('message', '')).startswith('schedule'))
    except Exception as exc:
        incomplete.append('instance %s unreadable (%s: %s)'
                          % (instance_uuid, type(exc).__name__, exc))

    try:
        nodes = client.get_nodes()
    except Exception as exc:
        incomplete.append('the node list is unreadable (%s: %s), so no '
                          'deciding node was read at all'
                          % (type(exc).__name__, exc))
        nodes = []

    for node in nodes:
        try:
            read = client.get_node_events(
                node['name'], event_type='audit', limit=limit)
        except Exception as exc:
            incomplete.append('node %s unreadable (%s: %s)'
                              % (node['name'], type(exc).__name__, exc))
            continue
        if len(read) >= limit:
            incomplete.append('node %s' % node['name'])
        events.extend(
            e for e in read
            if str(e.get('message', '')).startswith('schedule')
            and (e.get('extra') or {}).get('instance') == instance_uuid)

    return events, incomplete


def unforced_affinity_event(events):
    """The deciding node's affinity event for the create-path pass.

    Returns an ``(event, problem)`` pair. ``problem`` is empty when an
    event was identified, and otherwise is written to be quoted verbatim
    into a failure.

    Two filters, and both of them decide a verdict rather than tidy a
    list. ``find_candidates()`` runs more than once per instance --
    unforced from the create path, forced when the instance is already
    placed, and forced again by preflight against the node it landed on
    -- and each forced call publishes its own affinity event carrying a
    single candidate, so an event picked by message alone can be a pass
    that had no choice to make and reads as a degenerate run. And since
    issue 5128 each pass publishes the message twice: the winning score
    and tier to the instance, the per-candidate ``affinity_detail`` to
    the node the decision was made on. Only the second carries the
    breakdown ``affinity_reading()`` reads, and the first's absent
    detail is indistinguishable from a scorer which stopped publishing
    one -- which fails the run as a scheduler regression. The node's
    half is the one carrying ``extra.instance``, because the object it
    is addressed to is a node.

    The unforced pass is identified by its ``schedule inputs`` event,
    which publishes ``forced_candidates=False``, and then paired to the
    affinity event by ``request_id``. That id is set for every API
    request by the RequestID WSGI middleware and is absent for the
    preflight calls, which run in the queue daemon with no flask
    request at all -- which is what makes it a discriminator rather
    than merely an identifier.
    """
    events = list(events or [])

    # Oldest first, because there can be more than one unforced pass.
    # forced_candidates is bool(candidates) and not "was an argument
    # supplied", so the preflight redirect -- which builds its list by
    # excluding the current node -- publishes a second unforced event
    # whenever that exclusion empties the list, as it does on a single
    # node cluster. The create path's pass is always the oldest of them,
    # and the API returns newest first, so sort rather than index.
    inputs = sorted(
        [e for e in events
         if str(e.get('message', '')) == SCHEDULE_INPUTS_EVENT
         and not (e.get('extra') or {}).get('forced_candidates')],
        key=lambda e: e.get('timestamp') or 0)
    deciding = [
        e for e in events
        if str(e.get('message', '')) == AFFINITY_EVENT
        and (e.get('extra') or {}).get('instance')]

    if not inputs or not deciding:
        return None, (
            'no unforced scheduling pass in its events (%d inputs, %d '
            'affinity). A missing event means the read is wrong, not that '
            'the run was degenerate' % (len(inputs), len(deciding)))

    # Pair on request_id where there is one to pair on. A null id on
    # both sides would match every candidate event, and taking the first
    # or last could select a forced pass -- whose single-entry
    # affinity_detail then reads as a degenerate run and skips forever.
    request_id = inputs[0].get('request_id')
    if request_id:
        matched = [e for e in deciding
                   if e.get('request_id') == request_id]
        if matched:
            return matched[0], ''
        return None, (
            'no deciding-node affinity event shares request_id %s with '
            'the unforced schedule inputs event' % request_id)

    # Fall back to adjacency only when there is no id, and over the
    # filtered list rather than over every event: the preflight passes
    # are exactly the ones with no request_id, so this branch is
    # reachable, and the first copy of the message after the inputs
    # event is as likely to be the instance's half as the node's.
    identified = {id(e) for e in deciding}
    ordered = sorted(events, key=lambda e: e.get('timestamp') or 0)
    try:
        index = ordered.index(inputs[0])
    except ValueError:
        index = -1
    for candidate in ordered[index + 1:]:
        if id(candidate) in identified:
            return candidate, ''

    return None, (
        'the unforced schedule inputs event carries no request_id and no '
        'deciding-node affinity event follows it')


def truncation_note(truncated):
    """A sentence naming the reads which did not return a whole log.

    Empty when every read was complete. Each entry describes one read
    which cannot be relied upon: one which came back at the API's cap,
    or one which raised. A read which returns exactly the limit is
    indistinguishable from a complete one -- the same reasoning
    ``Census.truncated`` uses in ``tools/ci_headroom_report.py`` -- and
    it matters more for a node than for an instance: a node's event log
    is shared by the whole cluster, with the resources daemon writing to
    it continuously and every scheduling decision the node made for
    anybody else on it, so the newest thousand audit rows of a busy
    cluster-CI node can begin after this instance was placed.

    Saying so is the whole point. A caller which cannot find an event
    has to be able to distinguish "the read was cut short" from "the
    scheduler stopped publishing", because the second reads as a
    product regression and gets chased as one. A read which raised
    needs the same treatment and gets it here rather than by
    propagating: the client is a separately versioned package against a
    cluster being torn down around the test, so a 404 for a node which
    has just gone away is a harness limit of exactly the kind this
    sentence exists to report.
    """
    if not truncated:
        return ''
    return (' The event read was incomplete for %s, so this is an '
            'incomplete read rather than a missing event.'
            % ', '.join(truncated))
