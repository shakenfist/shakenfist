# Copyright 2026 Michael Still and contributors
"""The database load budget, and the model it expresses, for the CI suite.

This is the CI side of shakenfist/data/database_load_budget.yaml. It lives
apart from database_tier.py so that it imports nothing from the test base
class, which means the unit test suite can load it and assert it agrees
with the server side implementation in
shakenfist/schema/database_load_budget.py. Two implementations of the same
arithmetic is how a check and the thing it checks stop agreeing about what
normal is, so that parity assertion is the point.

The suite is otherwise standalone -- it imports the client and nothing from
the server -- and keeping it that way matters, because it runs wherever the
harness puts it. What must not be duplicated is the data.
"""

import os
import re
import time

import requests
import yaml


METRICS_PORT = 13006
METRICS_TIMEOUT = 5

# Where sf-resources publishes its own metrics, on every node rather than
# only on the database tier. The budget's per-instance coefficient is a
# regression against sum(instances_active), and that gauge is here: the
# number of libvirt domains this node is running. Duplicated from
# config.RESOURCES_METRICS_PORT rather than imported, like every other
# constant in this file, and asserted against the real default by
# test_database_tier_harness.py.
#
# Reading the cluster's shape from this rather than from the API's
# power_state field is not a preference. _doc.method in the budget says
# every consumer must count standing instances the way the coefficients
# were fitted, or it evaluates the model against a quantity it was never
# fitted against; sf-ctl database-load and the generated Prometheus rules
# both read instances_active, and this is the third consumer.
RESOURCES_METRICS_PORT = 13001

# The load check watches several consecutive windows rather than one long
# one, because the cluster it runs on is not idle: stestr runs the suite in
# parallel, so other tests are creating and deleting things throughout. A
# single window cannot tell a new polling loop from the test in the next
# worker, and a check which cannot tell them apart is a flaky check, which
# gets disabled, which is worse than no check at all because a disabled
# check still reads as coverage.
#
# Two windows were the first attempt, and two windows are not enough. In
# the merge queue run which first exercised this check on a multi node
# cluster it reported a different set of "fixed rate" pairs in each of the
# three jobs, with no pair common to all three: twelve pairs of blob and
# transfer traffic in one, a different five in another. Nothing there was
# polling. A blob heavy test simply ran at a level rate for the two minutes
# being measured, and two minutes is well inside the length of one test --
# two of those pairs reported rates equal to fifteen decimal places because
# they are written once each per blob fetched.
#
# Four windows is four minutes, which crosses test boundaries in the
# parallel suite, and gives the spread comparisons below more than two
# points to work from. It is a compromise rather than a maximum: each
# window costs its own sixty seconds in three merge queue jobs, and the
# more windows a pair must appear in the likelier a slow loop is to miss
# one and be dropped by fixed_rate()'s "absent from any window" rule.
LOAD_WINDOW_SECONDS = 60
LOAD_WINDOW_COUNT = 4

# How alike two windows must be before a pair counts as fixed-rate,
# expressed as the largest ratio allowed between the highest and lowest
# observation. A poll is far steadier than this; the slack is for a slow
# loop whose period straddles a window boundary, which can legitimately
# land one sample in one window and two in the next. That is a factor of
# two on its own, so anything much under 2 would make this check blind to
# exactly the slow polls which are hardest to spot by reading code -- see
# test_a_slow_loop_straddling_a_window_survives.
#
# One constant, because two were only ever used as a quotient: the code
# read "high / low > MAX / MIN", so the pair 0.6 and 1.7 was really 2.83
# and halving either one moved the threshold somewhere nobody predicted.
FIXED_RATE_MAX_SPREAD = 2.83

# Steadiness on its own does not separate a poll from workload, because
# workload on this cluster is frequently steady too -- see the note on
# LOAD_WINDOW_COUNT for what that cost. What does separate them is how each
# behaves when the rest of the suite gets busier around it. A poll runs at
# a rate set by configuration, so its rate holds and its share of the
# tier's traffic falls. Work the suite drives rises and falls with
# everything else, so its share is the steadier of its two measurements.
# independent_of_activity() is that comparison and this is what it means
# by "clearly steadier".
#
# The margin is also which way the comparison errs. A pair is kept only
# when its absolute rate beats its share by this factor, so a pair the
# data cannot decide about is dropped rather than reported. That is the
# right way round here: this check exists to catch a polling loop nobody
# meant to add, and missing one until the next release costs an afternoon,
# while failing merge queue runs on somebody else's blob test costs the
# check its life.
ACTIVITY_INDEPENDENCE_MARGIN = 1.25

# The comparison means nothing unless the cluster's activity actually
# moved while it was being measured. If the suite happened to run level
# throughout, every pair's share is exactly as steady as its rate -- polls
# and workload alike, because dividing a window by a constant cannot
# change a ratio -- and the run has no way to tell them apart. It says so
# and stops rather than reporting whichever way the tie broke.
#
# Set high enough that a poll whose own rate is not perfectly flat is
# still recognised on a run which only just cleared the gate. The
# arithmetic is not the obvious one, and getting it wrong is easy: a pair
# whose rate rises by p while the traffic around it rises by a has its
# share move by a/p rather than by a, because the pair sits in the
# numerator. The condition in independent_of_activity() therefore works
# out at p squared x ACTIVITY_INDEPENDENCE_MARGIN < a. At 1.8 that allows
# p up to exactly 1.2, so a poll may wobble by a fifth between windows and
# still read as one. That is a floor rather than the real allowance: this
# gate is measured against the whole tier, while the comparison itself is
# measured against the traffic other than the pair, and a flat pair damps
# the total it is excluded from. Below 1.8, a healthy cluster measured on
# an even run reports its own polls as workload, which is the vacuous pass
# the positive control in database_tier.py exists to prevent.
#
# This is also the rate at which the check gives up: the higher it sits,
# the more runs skip for want of a busy enough suite. Four minutes of a
# parallel suite starting and finishing instance heavy tests should clear
# it comfortably, but that is a prediction rather than a measurement, so
# the summary records activity_spread on every run -- the skipped ones
# included -- and that is the number to look at before moving this.
ACTIVITY_DISCRIMINATION_SPREAD = 1.8

# A daemon which runs the Daemon base class' loop polls its own
# node_daemon_states row from Daemon.idle(), rate-limited to
# DAEMON_STATE_POLL_INTERVAL. This is that constant, and it is duplicated
# rather than imported because this suite is standalone and does not import
# the server package. Not every daemon runs that loop -- see
# NON_POLLING_DAEMONS.
DAEMON_STATE_POLL_INTERVAL = 2.0

# The elected cluster daemon is the one exception. Its maintenance loop
# sleeps on lock.lost_event.wait(ELECTED_LOOP_POLL_SECONDS) rather than in
# idle(), so it polls once per loop instead of once per interval. Before
# #3874 it did not poll at all; if these two constants ever disagree with
# shakenfist/daemons/cluster/main.py the positive control below is wrong,
# which is why test_database_tier_harness.py asserts both against the
# daemons they are copied from.
ELECTED_CLUSTER_LOOP_SECONDS = 5.0

# Daemons whose daemon state row is never read over the tier, however
# healthy they are. Predicting a poll rate for one of these makes the
# positive control fail on a perfectly healthy cluster, which is what
# happened when this list held only the first three entries. There are two
# distinct reasons to be here, and
# test_non_polling_daemons_do_not_reach_the_tier derives the whole list
# from both so that a new daemon cannot quietly land in the wrong half:
#
#   It does not reach the tier. sf-database has direct MariaDB access (it
#   is in mariadb.DIRECT_MARIADB_CALLERS) and would otherwise be calling
#   itself, so its reads never pass through the interceptor which
#   increments this counter.
#
#   It never runs Daemon.idle(), so there is no poll to count. The
#   sentinels are one-shot. sf-api is gunicorn over external_api and is
#   not a daemon module at all. sf-nodelock is a bespoke Unix socket
#   accept() loop and sf-privexec a gRPC serve loop; neither subclasses
#   Daemon. eventlog and checksums are names in Node.VALID_DAEMONS with no
#   module behind them, and so can never report themselves running.
NON_POLLING_DAEMONS = [
    'api', 'checksums', 'database', 'eventlog', 'nodelock', 'privexec',
    'sentinel-first', 'sentinel-last'
]

DAEMON_STATE_RUNNING = 'daemon-running'

# The positive control is one-sided. A pair reading below expectation means
# the harness cannot see part of the cluster, which is the vacuous pass this
# exists to prevent; a pair reading above it means a daemon is busier than
# idle, which on shared CI hardware is ordinary.
POLL_UNDERCOUNT_TOLERANCE = 0.75
POLL_OVERCOUNT_TOLERANCE = 1.60

# Traffic this suite produces itself, which nothing below can tell apart
# from a new polling loop in the server.
#
# The await helpers in shakenfist_ci/base.py -- _await_agent_state,
# _await_instance_create, _await_instance_event, _await_objects_ready --
# read an object's events endpoint on a time.sleep(5) timer for as long as
# any worker is waiting on an object, and every one of those requests
# becomes one GetObjectEvents from api. sf-api runs no loop of its own (it
# is gunicorn over external_api, which is why it is in NON_POLLING_DAEMONS
# above), so that rate is set by a constant in the harness rather than by
# what the cluster is doing: it holds steady across windows, which is
# fixed_rate(), and it does not move with the tier's activity, which is
# independent_of_activity(). That is precisely the signature the check
# calls a new poll, and in the merge queue job which found this it read
# 0.37/s against a 0.30/s ceiling -- about two workers waiting, at a fifth
# of a request each per second.
#
# Excluded here rather than written into the budget on purpose. The budget
# in shakenfist/data/database_load_budget.yaml models a deployed cluster,
# and no deployed cluster polls the events API on a timer -- the pair does
# not even clear that file's 0.10/s inclusion cut on sfcbr. Adding it
# would raise a real deployment's ceiling to cover load only CI produces,
# and every consumer of that file -- sf-ctl database-load, the generated
# Prometheus rules, the nightly report -- would inherit the fiction. The
# yaml header says not to hand-edit levels to make a check pass, and that
# is the same instruction.
#
# What it costs, said plainly because a silent exemption reads as
# coverage: this check can no longer see a regression which raises the
# number of event reads the API makes per request, since the pair is
# skipped whatever its rate. That blind spot is CI's alone.
# ShakenFistUnbudgetedDatabasePolling takes its exclusions from the budget
# file and not from here, so the same pair is still watched at the same
# ceiling on every real cluster.
#
# The CI headroom probe is the same shape of thing, one layer further out.
# tools/ci_headroom_probe.py samples GET /nodes and GET /admin/resources on
# an --interval timer for the whole of the functional test step, started by
# ci_headroom_launch.sh in shakenfist/actions rather than by this suite (see
# docs/developer_guide/ci_cloud_sizing.md). The producers
# are named rather than left as "reading the roster", because the step from
# two endpoints to exactly these four pairs is the load bearing part:
# GET /nodes iterates Nodes([]), whose default _find hydrates each uuid
# with Node._db_get() -- one GetNode per node -- before Node.external_view()
# runs per node and makes one GetNodeAttributes (via _load_attributes()) and
# one GetAllNodeDaemonStates each, and scheduler.get_active_node_metrics()
# reads per node behind GET /admin/resources and makes one GetNodeMetrics
# each. The remaining per-node reads external_view() makes -- GetObjectState,
# GetObjectMetadata, and GetReferencesTo/GetReferencesFrom twice each -- are
# not listed below because they already carry api entries in the budget, so
# they reach the budgeted branch and never ask this set anything. If either
# producer grows a per-node read of an operation with no api budget entry,
# issue 3975 comes back wearing a different operation name, and this set is
# what to extend -- which is exactly how it grew from three pairs to four:
# the #3975 fix was written from the three RPCs named in that issue's body
# and left out the GetNode the iterator's hydration issues, which came back
# as issue 4028 at the same N/15 rate.
#
# On a cluster of N nodes at the default 15s interval that is N/15 per
# second for all four, which clears the unbudgeted ceiling -- max(0.25,
# 0.05N) -- from four nodes upwards. On the six node merge queue cluster
# which found this the three pairs then exempted read 0.3997/s against a
# 0.30/s ceiling, flat across windows and indifferent to what the suite was
# doing, because a poller started by the workflow and paced by a constant is
# precisely what the check is built to notice (issue 3975). Which of the
# probe's pairs clears the activity_spread bar varies run to run -- the
# issue 4028 recurrences saw GetNode alone -- so a run failing on one of
# these does not mean the others stopped.
#
# The iterator has one read of its own above all of that per-node
# hydration, and it is the fifth pair (issue 4359): Nodes has no _find
# override, so both endpoints take baseobject.py's default, whose first act
# is one get_objects_by_state() to fetch the uuid list the per-node reads
# then hydrate. GET /nodes iterates Nodes([]) directly, and
# GET /admin/resources constructs a Scheduler whose
# get_active_node_metrics() iterates Nodes([], prefilter='active'), so each
# sample is two GetObjectsByState from api -- per call, not per node. That
# is the second omission of the same kind: the #3975 fix was written from
# the RPCs named in that issue's body and missed the hydration's GetNode
# (#4028), and the #4028 fix enumerated the reads downstream of the
# iterator and missed the iterator's own. Because this pair does not scale
# with node count it clears only the 0.25/s floor of the ceiling, which
# only the one-node smoke topology meets: there the probe's flat
# 2/15 = 0.13/s, with wait_for_capacity()'s GET /admin/resources polls and
# the suite's own roster reads riding on top, gave fixed_rate() a
# minimum-window rate of 0.27/s. On the six node merge cluster the same
# traffic sits under the 0.30/s ceiling, which is why every earlier member
# of this family was found there and this one could not be. If Nodes ever
# gains a _find override (a FindNodes RPC), the probe stops producing this
# pair and starts producing that RPC's -- re-derive this set rather than
# leaving both entries behind;
# test_the_roster_iterator_still_reads_a_uuid_list watches for that.
#
# The budget is the wrong home for these for the reason above and one more:
# no deployed cluster runs the headroom probe at all, so an entry would
# model load which exists nowhere outside a CI job. It would also have to be
# a per_node term, since the traffic scales with node count, and that raises
# every real cluster's ceiling in proportion to its size.
# GetObjectsByState is the exception to the per-node clause -- it is per
# call -- but the model has no term for once-per-request traffic either: a
# flat cluster_base_qps would just encode the rate CI's harness happens to
# sample at, which is the hand-fitting the yaml header forbids.
#
# What it costs, again said plainly: this check can no longer see a new
# fixed-rate poll of node state made through sf-api, whatever its rate, nor
# one which lists objects through an iterator with no _find override --
# GetObjectsByState reaches sf-api through every such listing, not only the
# node roster. That is a wider blind spot than the events one. It is still
# CI's alone -- none of these five pairs is budgeted for the api caller, so
# ShakenFistUnbudgetedDatabasePolling goes on watching all five at the
# unbudgeted ceiling on every real cluster.
#
# The exemption is load bearing only while the probe is: the headroom
# instrumentation comes out once the sizing question it answers is closed.
# test_the_suite_still_probes_cluster_headroom watches for part of that -- it
# fails if tools/ci_headroom_probe.py is deleted, stops sampling on a timer, or
# stops reading one of the two endpoints -- but it cannot watch for all of it,
# and the comment should not claim otherwise. The launcher and the workflow
# steps live in shakenfist/actions, so a decommission done there, which is the
# likely way it happens because that is where the wiring is, stops the probe
# running while leaving this file, that test and this exemption exactly as they
# are. The obligation to trim these five is therefore written where whoever
# retires the tool will actually be reading: in ci_headroom_probe.py's own
# docstring and in the CI headroom section of
# docs/developer_guide/ci_cloud_sizing.md.
#
# GetNodeMetrics/api has a second producer, the suite's capacity-wait
# wrapper: create_instance() on BaseTestCase (shakenfist_ci/base.py)
# calls retries.wait_for_capacity() after a 507, which
# polls the same GET /admin/resources endpoint the probe above samples,
# via self.system_client.get_cluster_resources(). It is not the same
# shape of poll, though, and is named here rather than folded into the
# probe's paragraph for that reason: the probe reads on a fixed --interval
# timer for the whole test step regardless of what the suite is doing,
# which is the independent_of_activity() signature the check is built to
# catch, while the wrapper polls only while a create is being retried
# after a 507 -- it adds nothing to an idle cluster and adds load in
# proportion to how full the cluster already is, which tracks activity
# rather than ignoring it. This does not widen the trim obligation above:
# GetAllNodeDaemonStates/api, GetNode/api and GetNodeAttributes/api still
# have only the probe behind them, and dropping the probe still means
# dropping those three: GetNodeMetrics/api and GetObjectsByState/api are
# the two pairs of the five that outlive the probe's retirement, because
# the wrapper keeps calling GET /admin/resources on its own, and every one
# of those calls costs the node iterator's uuid-list read as well as the
# per-node metric reads.
#
# Sizing note for whoever reads this while working out why a full cluster
# is busy: one poll is not one read. GET /admin/resources constructs a
# Scheduler, which refreshes through get_active_node_metrics() -- an
# iteration over active nodes plus one GetNodeMetrics per node -- so a
# cluster of N nodes costs N node-metric reads per poll, every
# CAPACITY_POLL_INTERVAL seconds, per stestr worker currently blocked on
# a refusal. That arrives precisely when the cluster is fullest, which is
# the same moment the workers are most likely to be waiting together. It
# is bounded by CLUSTER_HEADROOM_WAIT and by how many workers can be
# blocked at once, and GetNodeMetrics/api is exempt above, so this is
# recorded as a thing to know rather than as a budget entry.
#
# The agent operation await helper is the same shape a third time, and it
# brings the cluster's side of the conversation in with it. _await_command()
# in shakenfist_ci/base.py submits an agent operation and then reads it back
# on a time.sleep(1) timer until it reaches a terminal state; every read is
# one GetAgentOperationAttributes from api, because the operation's external
# view reads its attributes row for results, last_progress and attempts.
# The agent-heavy tests call it back to back, so for as long as any of them
# is running the suite works through agent operations at a rate set by its
# own timers -- and every per-operation cost the cluster pays to serve that
# stream arrives at the same harness-paced rate. On the sidechannel daemon
# that is a handful of GetObjectState reads per operation (the dispatch and
# retirement reads in Instance.agent_operation_next(), and the state
# machine's read-before-write validation on each transition the executor
# makes) plus the RecordEventBatch calls carrying the operation's lifecycle
# audit events. In the smoke run which found this (issue 4014) all three
# pairs held their rate across every window while the suite's activity
# nearly tripled around them, which is the signature this check calls a
# poll -- held for the usual reason: the pacemaker is a harness constant,
# not the cluster. (The issue read the sidechannel pairs as a new 1/s
# executor poll, but that read only exists for a NULL-deadline row, which a
# current API server never writes -- and the executor now anchors it once
# per executor regardless, see expire_if_out_of_budget() in
# shakenfist/daemons/sidechannel/main.py.)
#
# GetObjectState/sidechannel has a second producer, paced the same way.
# The dependency evaluator in the dispatcher pass of
# shakenfist/daemons/sidechannel/main.py, _dependencies_met(), reads a
# dependency's state by uuid once per declared edge on every pass for
# which the dependent is still blocked. The harness sets that rate too,
# since it is the suite which decides how many operations declare edges
# and how long their dependencies take to finish, so this arrives at a
# harness-paced rate for the same reason the stream above does. What it
# is not is a poll: it scales with how many in-flight operations declare
# edges rather than with instances, nodes, or a timer, which is exactly
# the term the model below does not have. An operation which declares no
# edges reads nothing here -- that is the first branch of the method --
# so this pair's floor is unchanged by the evaluator.
#
# The budget is the wrong home for all three pairs, and not only because no
# deployed cluster runs agent operations on a one second timer. The model
# has no term for load which scales with in-flight operations: an instance
# doing no agent work costs nothing here and one streaming a large put-blob
# costs the operation's whole lifecycle, so a per_instance_qps coefficient
# would just encode the rate CI's tests happen to run at, which is the
# hand-fitting the yaml header forbids. On the cluster the budget derives
# from, none of the three cleared the 0.10/s inclusion cut.
#
# What it costs, said plainly: this check can no longer see a new
# fixed-rate poll which reads object states or records event batches from
# the sidechannel daemon, or one which reads agent operation attributes
# through sf-api. Real clusters keep watching all three pairs at the
# unbudgeted ceiling, because ShakenFistUnbudgetedDatabasePolling takes its
# exclusions from the budget file and not from here.
#
# Anything added here needs the same two things: a named loop which produces
# it, and a reason the budget is the wrong home for it.
# test_harness_driven_pairs_are_not_budgeted,
# test_the_suite_still_polls_an_events_endpoint,
# test_the_suite_still_awaits_agent_operations and
# test_the_suite_still_probes_cluster_headroom hold both ends of that up.
HARNESS_DRIVEN_PAIRS = frozenset([
    # shakenfist_ci/base.py's await helpers, on a time.sleep(5) timer.
    ('GetObjectEvents', 'api'),
    # tools/ci_headroom_probe.py, on its --interval timer.
    ('GetAllNodeDaemonStates', 'api'),
    ('GetNode', 'api'),
    ('GetNodeAttributes', 'api'),
    ('GetNodeMetrics', 'api'),
    # The node iterator's own uuid-list read, once per sampled endpoint
    # before any per-node hydration -- not a per-node read like the four
    # above, and the second omission of the same kind (issue 4359).
    ('GetObjectsByState', 'api'),
    # shakenfist_ci/base.py's _await_command(), on a time.sleep(1)
    # timer, and the sidechannel daemon serving the agent operation
    # stream that timer paces.
    ('GetAgentOperationAttributes', 'api'),
    ('GetObjectState', 'sidechannel'),
    ('RecordEventBatch', 'sidechannel'),
])

# Callers whose database traffic is always somebody else's request, so that
# an unbudgeted pair from one of them cannot be the new server side poll the
# unbudgeted assertion exists to catch, however metronomic it looks.
#
# sf-api is gunicorn over external_api, and it runs no timer loop which
# reaches the counter. Its one long lived thread is the readiness checker in
# external_api/health.py, which calls the gRPC health service, and the
# tier's interceptor skips /grpc.health.v1.Health/ (see
# _CallerMetricsInterceptor in shakenfist/daemons/database/main.py), so that
# poll is never counted. Every other api row is an inbound HTTP request
# being served. A fixed rate in one of them therefore means some client is
# calling the API at a fixed rate, and in CI the only client is this suite.
#
# HARNESS_DRIVEN_PAIRS above already made that argument one pair at a time,
# each after a merge queue failure. Issue 4021 is why it is now made for the
# caller: the share of the tier's traffic that independent_of_activity()
# compares against is set by whichever test spiked in one window, so a
# workload pair driven by any other test reads as independent of it. That
# certified (SetObjectState, api) -- object creates and deletes, counted
# from the sf-api logs of one failing run -- as a poll in most of that
# issue's twenty failures, and (FindNetworks, api) or (FindArtifacts, api)
# in most of the rest. Exempting each pair as it came up would have gone on
# until every api operation was listed.
#
# The api entries in HARNESS_DRIVEN_PAIRS are subsumed by this and kept
# deliberately. They are checked first and name the harness loop which
# produced the traffic, which is worth more in a run's detail than "a
# client", and the tests which hold them up still say when that loop has
# gone.
#
# What it costs, said plainly: this check can no longer see an api pair at
# all, so a background thread added to sf-api which polled the database
# would pass it. test_sf_api_starts_only_the_threads_it_is_known_to_start
# watches external_api for exactly that, though not the shared modules
# sf-api imports; the one of those which starts a thread is the lock
# refresher in shakenfist/locks.py, which lives as long as a lock held by
# a request does. Real clusters keep watching every api pair at the
# unbudgeted ceiling, because ShakenFistUnbudgetedDatabasePolling takes its
# exclusions from the budget file and not from here. Pairs from these
# callers are still reported, under request_driven in the run's detail.
REQUEST_DRIVEN_CALLERS = frozenset(['api'])


def load_budget():
    """The shipped database load budget, as plain dicts.

    Read from the checkout this suite is running out of, falling back to
    the installed server package for the case where it is not running from
    one. Never a copy: a second copy of the numbers is the failure this
    module exists to avoid.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    checkout = os.path.join(
        os.path.dirname(os.path.dirname(here)), 'data',
        'database_load_budget.yaml')
    if os.path.exists(checkout):
        with open(checkout, encoding='utf-8') as f:
            return yaml.safe_load(f)

    from shakenfist.schema import database_load_budget
    return yaml.safe_load(database_load_budget.budget_text())


def daemon_node_counts(nodes):
    """How many nodes run each daemon, from the daemon state rows.

    The node external view carries a ``daemon-<name>-state`` key per
    daemon in Node.VALID_DAEMONS. Counting the running ones is how the
    positive control in database_tier.py knows what the poll rate ought to
    be without assuming every daemon runs on every node -- which is true
    on the clusters we build and is not something a check should depend
    on.

    Here rather than in database_tier.py because that module needs a
    cluster to import and this needs nothing, so the key parsing and the
    NON_POLLING_DAEMONS filter can be asserted on every commit rather
    than only when a cluster gets built.
    """
    counts = {}
    for node in nodes:
        for key, value in node.items():
            if not key.startswith('daemon-') or not key.endswith('-state'):
                continue
            daemon = key[len('daemon-'):-len('-state')]
            if daemon in NON_POLLING_DAEMONS:
                continue
            if value == DAEMON_STATE_RUNNING:
                counts[daemon] = counts.get(daemon, 0) + 1
    return counts


def unbudgeted_ceiling_qps(defaults, nodes):
    """The rate at which a pair with no budget entry looks like a new poll.

    Kept in step with BudgetDefaults.unbudgeted_ceiling_qps() in
    shakenfist/schema/database_load_budget.py, and asserted to be so by
    shakenfist/tests/tools/test_database_tier_harness.py.
    """
    return max(defaults['unbudgeted_fixed_rate_qps'],
               defaults['unbudgeted_fixed_rate_per_node_qps'] * nodes)


def expected_qps(entry, nodes, standing_instances):
    """The budget's model, evaluated for a cluster of this shape.

    Kept in step with BudgetEntry.expected_qps() in
    shakenfist/schema/database_load_budget.py, and asserted to be so by
    shakenfist/tests/tools/test_database_tier_harness.py. Clamped at zero because
    GetNodeDaemonState/cluster carries a negative cluster term.
    """
    qps = 0.0
    qps += entry.get('per_node_base_qps', 0.0) * nodes
    qps += entry.get('cluster_base_qps', 0.0)
    qps += entry.get('per_instance_qps', 0.0) * standing_instances
    return max(0.0, qps)


def harness_driven(key):
    """Whether a pair is traffic this test suite produces itself.

    Separate from enforced() because the two answer different questions
    about different things: that one asks whether a budgeted pair running
    high is worth failing on, this asks whether an unbudgeted pair is the
    measuring instrument rather than the thing measured. See
    HARNESS_DRIVEN_PAIRS for why the answer is not simply a budget entry.
    """
    return tuple(key) in HARNESS_DRIVEN_PAIRS


def request_driven(key):
    """Whether a pair's caller only ever serves somebody else's requests.

    Asked after harness_driven(), whose answer names the loop responsible
    and so is the more useful of the two when both are true. See
    REQUEST_DRIVEN_CALLERS for why the caller alone settles it.
    """
    return tuple(key)[1] in REQUEST_DRIVEN_CALLERS


def enforced(entry):
    """Whether exceeding this entry should fail the build.

    A provisional entry records a known defect and an activity coupled one
    records somebody else's workload. Both are worth printing and neither
    is worth failing on.
    """
    return 'provisional' not in entry and not entry.get('activity_coupled')


# The deliberate copy of the sample parser in
# shakenfist/util/metrics_scrape.py, kept here because this suite imports
# nothing from the server package. Every comment justifying the shape of
# these three is on that copy; test_parser_matches_the_server_side_parser
# asserts the two agree, which is only worth anything while the fixture it
# runs on carries the awkward cases.
_SAMPLE_RE = re.compile(
    r'^database_requests_total\{(?P<labels>.*)\}\s+(?P<value>\S+)')
_LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')
_ESCAPES = {'n': '\n', '"': '"', '\\': '\\'}


def _unescape(value):
    """Undo label value escaping, per the exposition format."""
    if '\\' not in value:
        return value

    out = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != '\\' or index + 1 >= len(value):
            out.append(char)
            index += 1
            continue
        following = value[index + 1]
        if following in _ESCAPES:
            out.append(_ESCAPES[following])
            index += 2
        else:
            out.append(char)
            index += 1
    return ''.join(out)


def parse_request_samples(text):
    """Every database_requests_total sample, as (labels, value)."""
    for line in text.splitlines():
        match = _SAMPLE_RE.match(line)
        if not match:
            continue
        try:
            value = float(match.group('value'))
        except ValueError:
            continue
        yield ({name: _unescape(raw)
                for name, raw in _LABEL_RE.findall(match.group('labels'))},
               value)


def scrape_request_pairs(mesh_ip):
    """Every (operation, caller_daemon) counter on one tier node.

    scrape_operation_requests() answers "how much of this one thing", which
    is what a before-and-after assertion about a known call site needs. This
    answers "what is this node serving at all", which is what a check for
    traffic nobody budgeted for needs -- it cannot ask about a pair whose
    name it does not know yet.
    """
    url = 'http://%s:%d/metrics' % (mesh_ip, METRICS_PORT)
    resp = requests.get(url, timeout=METRICS_TIMEOUT)
    resp.raise_for_status()

    pairs = {}
    for labels, value in parse_request_samples(resp.text):
        operation = labels.get('operation')
        caller = labels.get('caller_daemon')
        if operation is None or caller is None:
            continue
        pairs[(operation, caller)] = pairs.get((operation, caller), 0.0) + value
    return pairs


# What standing_instances() records for a node which answered but did not
# publish the gauge. There is no exception to describe that case, and it
# is the one which says sf-resources is up but not what the check expects.
UNPUBLISHED_GAUGE = 'instances_active not published'


def parse_gauge(text, name):
    """The value of one unlabelled Prometheus gauge, or None.

    Deliberately narrow. The gauges sf-resources publishes carry no
    labels, so a sample line is the metric name, whitespace and a value,
    and anything else with this name as a prefix -- instances_total when
    asked for instances_active, say -- is a different metric and must not
    match. Returns None rather than zero when the gauge is absent,
    because "this node is running nothing" and "this node does not
    publish that" are different answers and only one of them can be
    summed.
    """
    for line in text.splitlines():
        # A '# HELP' or '# TYPE' line splits to '#' first, so the name
        # check below rejects it without a comment guard of its own.
        # A third field is the optional sample timestamp the exposition
        # format allows; the value is the second either way.
        fields = line.split()
        if len(fields) not in (2, 3) or fields[0] != name:
            continue
        try:
            return float(fields[1])
        except ValueError:
            continue
    return None


def scrape_instances_active(ip):
    """How many libvirt domains one node is running, or None.

    The regressor the budget's per_instance_qps terms were fitted
    against, read from the node itself. See RESOURCES_METRICS_PORT.
    """
    url = 'http://%s:%d/metrics' % (ip, RESOURCES_METRICS_PORT)
    resp = requests.get(url, timeout=METRICS_TIMEOUT)
    resp.raise_for_status()
    return parse_gauge(resp.text, 'instances_active')


def shape_nodes(nodes):
    """The nodes whose instances_active the cluster's shape is summed over.

    Hypervisors in the created state. A node which is not a hypervisor
    runs no libvirt domains by definition, so leaving it out cannot change
    the sum, and GET /nodes is a roster which does not shrink when a node
    goes away (see shakenfist_ci/sizing.py) -- a deleted node's record
    would otherwise be a node which never answers, and standing_instances()
    is all or nothing.
    """
    return [n for n in nodes
            if n.get('is_hypervisor') and n.get('state') == 'created']


def standing_instances(nodes, attempts, retry_seconds,
                       scrape=scrape_instances_active, sleep=time.sleep):
    """How many libvirt domains the cluster is running, and who did not say.

    Returns (count, unread), where count is None unless every node in
    shape_nodes(nodes) answered. All or nothing, because a partial sum is
    a smaller cluster than the real one and every per-instance ceiling is
    a multiple of it -- under-reporting the shape fails the build for load
    sitting exactly where the model says it should, which is issue #4039.
    unread maps each node which did not answer to why its last attempt
    failed, so that a run which fell back to reporting says why: a
    refused connection, a timeout and a gauge nobody published call for
    three different responses.

    An absent gauge is retried like a failed request: sf-resources creates
    its gauges on its first metrics update, up to a minute after it
    starts, so "not published yet" is as transient as a refused
    connection. Each node is still read at most attempts times.
    """
    total = 0.0
    unread = {}
    for node in shape_nodes(nodes):
        active = None
        reason = None
        for attempt in range(attempts):
            try:
                active = scrape(node['ip'])
                reason = UNPUBLISHED_GAUGE
            except Exception as e:
                active = None
                reason = repr(e)
            if active is not None:
                break
            if attempt < attempts - 1:
                sleep(retry_seconds)
        if active is None:
            unread[node.get('name', node['ip'])] = reason
        else:
            total += active
    if unread:
        return None, unread
    return int(total), unread


class ShapeSampler:
    """The cluster's shape, sampled at each window boundary of a load check.

    Keeps what the load check needs from its samples: every count which
    survived, and for each node which did not answer, how many samples it
    missed and why the last one failed. The roster is passed to every
    sample rather than fixed when the sampler is made, because a node
    deleted part way through the measurement stops being a hypervisor in
    the created state from then on, and a snapshot would carry it as a
    node which never answers.

    Each unread node also carries how long before its last miss the
    cluster had last heard from it (lastseen_age_seconds, None where the
    roster did not say). A node which went down during the measurement
    stays a hypervisor in the created state and misses every sample just
    as a closed port does, and only its age tells the two apart: a node
    that is still checking in has a port problem, one that stopped
    minutes ago has a node problem.
    """

    def __init__(self, attempts, retry_seconds,
                 scrape=scrape_instances_active, sleep=time.sleep,
                 clock=time.time):
        self._attempts = attempts
        self._retry_seconds = retry_seconds
        self._scrape = scrape
        self._sleep = sleep
        self._clock = clock
        self.samples = []
        self.attempted = 0
        self.unread = {}

    def sample(self, nodes):
        self.attempted += 1
        count, unread = standing_instances(
            nodes, self._attempts, self._retry_seconds,
            scrape=self._scrape, sleep=self._sleep)
        if count is not None:
            self.samples.append(count)
        now = self._clock()
        lastseen = {n.get('name', n['ip']): n.get('lastseen')
                    for n in shape_nodes(nodes)}
        for name, reason in unread.items():
            seen = self.unread.setdefault(name, {'samples': 0})
            seen['samples'] += 1
            seen['last_error'] = reason
            last = lastseen.get(name)
            seen['lastseen_age_seconds'] = (
                None if last is None else round(now - last))

    def busiest(self):
        return busiest_shape(self.samples)

    def never_read(self):
        """The nodes which answered none of the samples, sorted.

        The line between a transient failure and a configuration one. A
        node which missed some samples and answered others has a metrics
        port which works; one which missed every sample across the whole
        measurement, each with its own retries, has a port which is never
        open -- a firewall, a daemon which is not running, a port constant
        which has drifted -- and that disables the per-instance half of
        the check on every run rather than on this one.
        """
        if not self.attempted:
            return []
        return sorted(name for name, seen in self.unread.items()
                      if seen['samples'] == self.attempted)


def busiest_shape(samples):
    """The largest standing instance count sampled, or None if none was.

    The largest, not the mean and not the last, because of which way the
    load check's comparisons err: each pair is judged at its lowest
    observed rate (see fixed_rate()), and the matching choice for the
    shape the model is evaluated against is the largest, so that a
    failure means a pair ran high against every reasonable reading of the
    cluster rather than against the least generous one. The last sample
    is the least generous of all -- it is taken after the suite has
    tidied up, which is issue #4039.
    """
    return max(samples) if samples else None


def enforceable(entry, shape_known):
    """Whether exceeding this budget entry fails the build on this run.

    enforced(), and additionally not when the entry has a per-instance
    term and no shape sample survived: the shape term of the model is then
    unknown rather than zero, and zero is the answer which fails a build
    for load the model accounts for. An entry with no per-instance term
    needs no shape and is enforced regardless.
    """
    return enforced(entry) and (
        shape_known or not entry.get('per_instance_qps'))


def activity_levels(rates_per_window):
    """How busy the tier was in each window, as total requests per second.

    The sum over every pair, which stands in for what the rest of the
    suite is doing, because the pairs large enough to move it are the ones
    the tests drive. Used only as a covariate: nothing asserts a level,
    since on shared CI hardware no level assertion would stick.
    """
    return [sum(window.values()) for window in rates_per_window]


def activity_spread(rates_per_window):
    """The ratio between the busiest window and the quietest.

    One -- no variation at all -- when there is nothing to compare or the
    tier was idle, which are both cases where the caller must not go on to
    draw a conclusion. See ACTIVITY_DISCRIMINATION_SPREAD.
    """
    levels = activity_levels(rates_per_window)
    if not levels:
        return 1.0
    low, high = min(levels), max(levels)
    if low <= 0.0:
        return 1.0
    return high / low


def independent_of_activity(rates_per_window):
    """The pairs whose rate did not follow the cluster's activity level.

    A poll holds its rate while the suite gets busier around it, so its
    share of the tier's traffic moves and its rate does not. Work the suite
    drives does the opposite. Comparing how steady each of those two
    measurements is asks which of them a pair looks like, without needing
    to know what any operation means -- which matters, because the pairs
    this has to judge are by definition ones nobody has written down.

    A pair's share is measured against the traffic other than its own.
    Including it would let a large pair damp its own denominator: at a
    quarter of the tier's traffic, doubling lifts the total it is divided
    by too, and the share would hold still for a pair that plainly did
    not. That is the direction which hides a big new poll, so it is worth
    the subtraction.

    Returns a set, not a dict: the rate a caller wants is the one
    fixed_rate() already chose.
    """
    if len(rates_per_window) < 2:
        return set()

    levels = activity_levels(rates_per_window)

    keys = set(rates_per_window[0])
    for window in rates_per_window[1:]:
        keys &= set(window)

    independent = set()
    for key in keys:
        rates = [window[key] for window in rates_per_window]
        if min(rates) <= 0.0:
            continue

        others = [level - rate for level, rate in zip(levels, rates)]
        if min(others) <= 0.0:
            # This pair is the only traffic there is, so there is no
            # activity to be independent of.
            continue

        shares = [rate / other for rate, other in zip(rates, others)]
        rate_spread = max(rates) / min(rates)
        share_spread = max(shares) / min(shares)
        if rate_spread * ACTIVITY_INDEPENDENCE_MARGIN < share_spread:
            independent.add(key)
    return independent


def fixed_rate(rates_per_window):
    """The pairs whose rate is the same in every window, and that rate.

    A polling loop runs at a rate set by configuration, so it looks the
    same in every window it is measured over. Work driven by what the tests
    are doing does not. Given one rate dict per window, this returns the
    pairs which look metronomic, keyed to their lowest observed rate --
    lowest rather than mean, because everything this feeds is an assertion
    that a rate is too high, and the conservative choice there is the one
    least likely to fail a build over someone else's test.

    A pair absent from any window is not fixed-rate: it cannot be polling
    if it stopped.
    """
    if not rates_per_window:
        return {}

    keys = set(rates_per_window[0])
    for window in rates_per_window[1:]:
        keys &= set(window)

    steady = {}
    for key in keys:
        observed = [window[key] for window in rates_per_window]
        low, high = min(observed), max(observed)
        if low <= 0.0:
            continue
        if high / low > FIXED_RATE_MAX_SPREAD:
            continue
        steady[key] = low
    return steady
