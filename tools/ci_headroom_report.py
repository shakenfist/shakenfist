# Copyright 2019 Michael Still and contributors
"""Summarise a CI headroom series and refusal census for one cluster job.

Sizing the CI cloud used to rest on three hand-collected data points,
because nothing in CI recorded how close a functional test run gets to the
scheduler's admission limits. tools/ci_headroom_probe.py now samples
/admin/resources and the node roster through the test step of every cluster
job; this tool turns one of those series -- optionally beside a refusal
census pulled from Loki -- into a printed summary, so that a reader of the
job log, and anyone later sizing the cloud from banked runs, has a
distribution instead of an anecdote.

Two constraints shape this file, and both are worth stating because they
look like arbitrary austerity otherwise.

It runs on the *runner*, under whatever python3 the runner image ships,
against a file fetched out of a log bundle. So: standard library only, no
shakenfist import, no third-party import. The percentile() helper below is
copied verbatim from tools/queue-wait-report.py for that reason rather than
imported.

It exits zero whatever it finds about itself: an instrument which can
fail the job changes the thing it is measuring. An unreadable series, an
absent census, a usage error and even an internal error here are printed
and shrugged off, never raised. Exactly one thing returns non-zero, and it
is a statement about the cloud rather than the instrument: a cluster-wide
OVERSUBSCRIBED band on a series the report could read returns
BAND_VIOLATION_EXIT. That constant's comment below is where the
contract, and why it is the only exception, is stated.

Two instruments, reported separately. A fifteen second poll cannot see
a refusal, which begins and ends between samples; a census cannot see a
cloud sitting half empty for an hour. Folding them into one number would
hide which of the two produced it, so the series section and the census
section stand apart and the band verdict names both inputs.

The same reasoning adds a third section rather than widening the second.
The stage census reads the scheduler's stage events and stops above the
capacity guard, so a run in which every stage passed and the guard then
refused every candidate reads here as a clean run with no refusals --
which is precisely the shape of issue 3772. The guard census counts
'instance placement denied' (instance.py) by failing_stage and by which
dimension was exceeded, under its own heading, because a stage drop and a
guard denial are events about different things: a stage drop removed one
candidate node from a list which may still have had others, a denial is
the ledger refusing the write. A number made by adding them answers
neither question.

For the same reason 'placement admitted over namespace capacity claim' is
counted third and never as a refusal. That event says a placement was
*admitted* over a claim, which is not something a scheduled create can
do any more -- a claim ceiling refuses one -- so what reaches it is an
unguarded ground-truth write, recording where a libvirt domain already
is. A guard cannot refuse reality, so the write lands, charges the claim
and says so. It is reported because a claim which has come to sit over
its limits with nothing refused is a signal about the claim's size, not
because anything was denied. Counting it as a refusal would manufacture
refusals on a healthy cluster.

Like the stage census, both new tallies count every string they observe
rather than a list held here: a failing_stage or a dimension name this
tool has never been told about is counted, printed and flagged as
unrecognised, never dropped.

What the numbers mean:

* **Committed vCPU** is max(cpu_measured, cpu_committed), because that is
  the charge admission applies -- summarize_resources() publishes
  cpu_available as cpu_hard_max minus exactly that maximum. Reporting only
  the measurement would read a node whose ledger is full but whose
  instances are still fetching images as idle.
* **The ledger** is the capacity row's cpu_limit where the row exists and
  cpu_hard_max where it does not. Those two figures have never been
  reconciled -- a discrepancy of 12 against 10 which has never been
  explained -- so the count of node-samples which fell back to cpu_hard_max
  is a deliverable of this report, not a diagnostic aside. A run which is
  entirely fallback says something about that question by itself.
* **Committed memory** is max(ram_measured, ram_committed), the same
  charge and for the same reason as committed vCPU, against a ledger which
  is the capacity row's ram_limit_mb where the row exists and ram_max
  where it does not. A series banked before the server published those
  fields falls back to deriving commitment as ram_max minus ram_available,
  which is what this tool did for every sample until issue 5473: that
  derivation is only correct while no capacity row bounds ram_available,
  and once one does it recovers the node's memory reservation plus its
  bookings as though they were instance memory. A node publishing no
  ledger at all is counted, not divided by.
* **Ledger unreadable is not idle.** A failed capacity read makes every
  cpu_committed zero and every cpu_committed_row_present false at once, which
  from the payload alone looks exactly like a cluster doing nothing. The
  server now tells the two apart -- mariadb.get_scheduler_node_capacity()
  returns rows and a separate degraded flag, the database daemon forwards its
  own read failure on that flag, and the scheduler events "schedule could not
  read the capacity counters" when it is set -- but the sampled series this
  report reads carries no such flag, so from here an unreadable table and one
  the reconciler has never populated are still indistinguishable. A sample in
  that state is therefore excluded from the committed CPU figures and
  reported rather than averaged in; the scheduler event is where the
  difference is visible, and both states are worth knowing whichever it was.
* **A node missing from per_node has four possible meanings**, which is why
  the probe records the roster beside every sample: not a hypervisor,
  metrics older than 120s, a queue over UNREASONABLE_QUEUE_LENGTH, or gone.
  Only the first is answerable from the roster. The rest are reported as
  unexplained rather than dropped, so that "the cluster had three
  hypervisors" is never inferred from a sample which merely could not see
  the other two.

The census tallies whatever stage strings it observes and never a hardcoded
list: the stage names are bare literals at their call sites in
scheduler.py with no enumeration anywhere, so a copy of them in a parser
would drift silently the first time one was added or renamed -- and one
hand-written copy had already drifted, naming three capacity stages when
there are four. The four capacity stages are named here only to annotate
rows and to decide what counts as a capacity warning; a stage this file has
never heard of still appears in the table with its own count.

The memory stage's three reasons are reported separately and never summed,
because one of them -- 'no memory_max in node metrics' -- is missing data
rather than a shortage. A census which counted it as a memory refusal would
read a stale metrics row as evidence the cloud is too small, which is the
precise error this report exists to avoid.

One record, two consumers. Everything printed below is computed once,
into the plain dict summary_record() returns, and the prose is rendered from
that dict rather than from the parsed objects beside it. The harvest in
tools/ci_headroom_harvest.py runs summary_record() over several hundred
banked bundles and the headroom gate reads the --json file, so the
alternative -- both of them parsing the printed tables -- would make every
future change to a heading or a column width a silent break of the dataset.
Rendering the prose from the record instead means the number in the job log
and the number in the dataset cannot disagree, which matters because
resizing the cloud turns on people trusting these figures. It also means
this file has exactly one place where each figure is computed, so a reader
checking the arithmetic checks it once.

The record carries a second committed-CPU statistic beside the cluster-wide
one: the per-node maximum committed fraction. For each sample it is the
largest committed-over-ledger ratio any single node stood at, percentiled
across the run beside the cluster-wide figure the band verdict uses. It
exists because a cluster-wide fraction averages a full node against an empty
one: a real merge run sat at a cluster-wide p90 of 0.407 while one node was
pinned at 1.000 for its whole duration and the scheduler refused twelve
candidates at sufficient_idle_cpu. The scheduler does not admit against an
average, so the average is the wrong number to size a cloud against. It is
printed beside the cluster-wide verdict, raised as an annotation and carried
in the step summary, and read against its own bound -- which never fails a
job, because the statistic saturates at its ceiling in a large fraction of
runs that pass.

The record is a plain dict of standard-library types for the same reason the
rest of this file is: it has to serialise under stock python3 on a runner.
And writing it may not fail the job either -- a --json path which cannot
be written is a warning on stdout and an exit code of zero, never an
exception, because a report tool which fails a build over its own output
file is precisely the instrument changing what it measures.

Why this is one file, at three thousand lines: the renderer layer
(plural() to print_report()) is a clean cut, and what stops it being made is
packaging rather than the code. tools/ is not a package, so this file is
loaded by path, and shakenfist/actions greps its source by path as well (see
BAND_VIOLATION_EXIT below). The full account, including why the tests are
the same length, is in docs/developer_guide/ci_cloud_sizing.md under "Why
the report is one three-thousand-line file". The layer comments below are
what make the length readable, and they are not to be traded for a smaller
line count.

Usage:

    python3 tools/ci_headroom_report.py --series /srv/ci/traces/headroom.jsonl \\
        --census /srv/ci/traces/headroom-census.json --label slim-primary \\
        --json /srv/ci/traces/headroom-summary.json
"""

import argparse
import collections
import datetime
import json
import os
import sys
import traceback


# The headroom band, as ratios of committed vCPU to ledger. Both bounds were
# defended against a 204 job-run distribution -- see
# docs/developer_guide/ci_cloud_sizing.md. The cluster-wide upper bound of
# 0.70 is never reached by slim-primary (max 0.519 over 154 job-runs) and is
# exceeded by 37 of 50 slim-tier job-runs, with no false positives in the
# window; the lower bound of 0.35 is numerically right and operationally
# awkward (104 of 154 slim-primary job-runs fall below it), and is kept
# unchanged for that reason rather than re-derived.
BAND_LOWER = 0.35
BAND_UPPER = 0.70

# The exit status this tool returns when, and only when, the cluster-wide
# fraction sits above BAND_UPPER. It was armed against a window of 40
# cluster job-runs over 10 merge runs in which nothing came within 0.28 of
# that bound (max 0.417), so gating on it would have failed nothing that was
# fine, which is the only test worth arming a gate against. That window is
# the merge matrix's four jobs, and the gate is armed on those shapes alone;
# see shakenfist/tests/tools/test_headroom_gate_workflow_seams.py.
#
# The *name* of this constant is load-bearing, not only its value.
# shakenfist/actions's tools/ci_headroom_verdict.sh believes a status of 3
# only when BAND_VIOLATION_EXIT appears in this file's source, exactly as
# ci_headroom_collect.sh already greps this file before passing it a flag an
# older build would not know. That is what makes the two repositories safe to
# merge in either order, which matters because functional-tests.yml reaches
# that workflow at @main with no pin to bump: the gate landed there first and
# sat inert, because a report which cannot name the contract does not
# implement it. Renaming this constant switches the gate off rather than
# breaking it.
#
# Only this one direction gates. The per-node bound saturates on runs which
# are fine. The refusal count is a calibration signal for the demand
# estimator rather than a size signal: the guard admits until demand fills
# whatever bound it is given, so the count is close to invariant under node
# size. The lower bound is ruled out too -- which matters more than it
# reads, because 30 of those same 40 job-runs are OVERSIZED, so a
# lower-bound violation returning a status would redden three quarters of
# cluster CI on its first run. Everything else this tool can meet -- an
# unreadable series, an absent census, a bug in the report itself -- still
# returns 0 and is still only printed. The rule that an instrument may not
# fail the job it measures holds everywhere except here, and this is not an
# exception to it: a band violation is a statement about the cloud the suite
# ran on, not about the instrument.
#
# That argument only holds for a verdict the instrument could actually read,
# so an OVERSUBSCRIBED band is not enough on its own: gate_withheld_reasons()
# below also has to come back empty. A p90 which rests on a handful of
# samples, or on a series whose capacity read was failing, is the instrument
# talking about itself, and it is printed with the reason it did not gate.
BAND_VIOLATION_EXIT = 3

# The fewest samples which produced a cluster CPU fraction that a band
# violation may rest on -- counted from the fractions the p90 is taken over
# (the committed_cpu block's n_fraction), not from the usable samples, since
# a usable sample whose ledgered nodes sum to no ledger at all produces no
# fraction. At the probe's 15 second interval this is five minutes of a
# cluster which was actually readable; the smallest of the 204 job-runs in
# the committed baseline dataset had 41, and a complete cluster job runs for
# around 29 minutes, so this withholds only a series which stopped early or
# could barely be read. Below it the p90 is close to the maximum of a few samples, which
# is a single busy moment rather than a statement about the cloud.
BAND_GATE_MIN_SAMPLES = 20

# The per-node maximum's upper bound, also from
# docs/developer_guide/ci_cloud_sizing.md. It is the cleanest separation in
# the baseline dataset -- of job-runs recording no capacity refusal at all
# (n=44) only 1 exceeds it, while of those recording at least one (n=160),
# 123 do -- but it is also saturated at its ceiling in 48% of slim-primary
# and 100% of slim-tier job-runs, including plenty that passed, so it cannot
# discriminate a bad run from a good one at the top of its range. It is
# therefore judged and published, in verdict_record() below, and never
# gates.
PER_NODE_BAND_UPPER = 0.85

# The shape of the dict summary_record() returns. The harvest and the
# headroom gate both read it from files written by builds older than
# themselves, so it is versioned: a consumer which cannot read version 2 can
# say so rather than silently misreading a renamed field as an absent one.
#
# Version 2 added series.capacity_degraded_samples,
# series.capacity_degraded_absent_samples,
# series.ledger_unreadable_prefix_samples and
# series.ledger_unreadable_prefix_seconds. Confirming the baseline meant
# reading those four facts out of the raw series inside the bundles,
# which expire; a dataset harvested from version 2 records carries them.
# The committed baseline (records.jsonl) is version 1 and does not.
#
# Version 3 dropped the verdict flag that used to mark the cluster-wide
# band as unchecked. The band was defended against a 204 job-run
# distribution, so that flag would only ever read False from here on, and
# nothing reads it -- a consumer wanting to know whether a record's band is
# defended checks record_version >= 3 instead. It also added
# verdict.per_node_band_upper and gave verdict.per_node_band an actual
# verdict ('WITHIN BAND' / 'ABOVE BAND' / None) rather than the constant
# None every version 2 record carried, judging the per-node maximum
# against PER_NODE_BAND_UPPER. A consumer reading a version 2 record
# already tolerates per_node_band being None, so that half is additive;
# the dropped flag is the one non-additive change and is why the version
# bumped rather than the record growing a field in place. Additive is not
# the same as unchanged, though: None no longer means one thing. Below
# version 3 it means "not judged"; from version 3 it means "no sample
# produced a per-node fraction". A harvest over a window which mixes
# versions must read per_node_band together with record_version, or it
# pools the two.
#
# verdict.gates and verdict.gate_withheld were added to version 3 in place,
# because they are purely additive: nothing already in the record changed
# meaning. Early version 3 records lack both, so a consumer reads them with
# .get() and treats absence as "written before the gate". n_fraction joined
# every metric block in place for the same reason: the gate's sample floor
# is counted from it.
#
# Version 4 changed what verdict.refusal_warning says about a
# census which was read and matched no scheduler stage event: False before,
# null now. See verdict_record(). That is the non-additive kind of change --
# a version 3 record and a version 4 record carry different values for the
# same observation, and the earlier one is wrong in the direction that
# matters, reading an instrument which did not look as a cluster which
# refused nothing. A consumer pooling across the boundary must re-derive the
# warning from census.records and census.stage_events, which every version
# carries, rather than trusting the stored flag; below version 4 a False
# there means "no capacity-stage drops were tallied", which is not the same
# claim.
RECORD_VERSION = 4

# Loki's own max_entries_limit_per_query, and the value
# tools/ci_headroom_collect.sh in shakenfist/actions issues its query with. A
# response holding exactly this many entries may have been cut short, which
# is the one truncation Loki gives no signal for.
DEFAULT_CENSUS_LIMIT = 5000

# The two audit messages Scheduler._log_and_raise_on_error() emits, one per
# stage, on every schedule rather than only on failures. Matching is on the
# event's message because pylogrus merges the caller's fields over the log
# record last and one of those fields is 'message': the echo's own message,
# 'Added event', does not survive into the shipped JSON. See the docstring
# of tools/queue-wait-report.py, which learned this the hard way.
STAGE_SURVIVED_PREFIX = 'schedule at stage '
STAGE_ABORTED_PREFIX = 'schedule has no candidates at stage '
STAGE_ABORTED_SUFFIX = ', aborting'

# Presentation only. This maps the four stages whose refusals mean "the
# cluster ran out of something" to the something, so rows can be annotated
# and so a capacity warning can be distinguished from, say, a queue_state
# drop. It is deliberately NOT a filter over what gets tallied: the census
# counts every stage string it observes, and a stage absent from this
# map is still counted, still printed, and flagged as one this tool has not
# been told about.
CAPACITY_STAGE_NOTES = collections.OrderedDict([
    ('sufficient_idle_cpu', 'cpu'),
    ('sufficient_idle_memory', 'memory'),
    ('sufficient_free_disk', 'disk space'),
    ('sufficient_idle_disk',
     'disk BANDWIDTH -- a rate predicate, which sizing cannot address'),
])

# The one refusal reason which is missing data rather than a shortage
# (_has_sufficient_ram() in scheduler.py returns it when a node's metrics
# carry no memory_max at all). Classified by reason string rather than by
# stage, so no stage name is needed to keep it out of the shortage count.
MISSING_DATA_REASON = 'no memory_max in node metrics'

NO_REASON = '(no reason recorded)'

# The capacity guard's own three audit messages, below the stage layer the
# constants above match. Matched on the message for the same reason the
# stage events are: the shipped JSON's 'message' is the event's message,
# because pylogrus merges the caller's fields over the record last.
#
# The three are read in one pass over the census file and tallied in three
# separate places, which is the whole point: 'instance placement denied' is
# the ledger refusing a write, 'placement admitted over namespace capacity
# claim' is a placement which was ADMITTED over a claim the operator set,
# and 'placement recorded despite exceeding capacity guard' is the forced
# ground-truth write -- a placement recorded even though the guard
# refused it. None of the three is ever added to another. The forced
# write is the one event which tells the forced-write mechanism apart from
# the never-reconciled window (issue 4087), and the bundles it could be read
# from raw expire, so dropping it here would leave the durable record
# unable to make that distinction.
GUARD_DENIED_MESSAGE = 'instance placement denied'
CLAIM_OVER_LIMIT_MESSAGE = 'placement admitted over namespace capacity claim'
FORCED_WRITE_MESSAGE = 'placement recorded despite exceeding capacity guard'

# The stages _direct_admit_instance_placement() can fail at, used only to
# annotate rows -- never to filter what is tallied. An unrecognised stage
# is counted and flagged, exactly as an unrecognised scheduler stage is.
GUARD_STAGE_NOTES = collections.OrderedDict([
    ('node', "the node's own capacity counters"),
    ('cluster', 'the cluster-wide capacity singleton'),
    ('claim', "the namespace's capacity claim"),
])

# Likewise for dimensions. 'demand' is called out because it is the one
# dimension which is not a count of anything allocated: it is the
# feedforward demand estimate added to measured CPU load, so a refusal on
# demand alone is a rate prediction and not a cloud which ran out of room.
GUARD_DIMENSION_NOTES = collections.OrderedDict([
    ('cpus', 'allocated vCPU'),
    ('memory_mb', 'allocated memory'),
    ('disk_gb', 'allocated disk'),
    ('demand', "measured CPU load plus the scheduler's feedforward "
               'demand estimate -- NOT an allocation'),
])

UNKNOWN_STAGE = '(no failing_stage recorded)'
UNKNOWN_DIMENSION = '(unnamed dimension)'
NO_DIMENSIONS = '(no dimensions recorded)'
UNKNOWN_NAMESPACE = '(no namespace recorded)'

# How a node in the roster but missing from a sample's per_node is
# classified. summarize_resources() omits non-hypervisors, nodes whose
# metrics are older than 120 seconds, and nodes whose queue is over
# UNREASONABLE_QUEUE_LENGTH, and says which it did for none of them.
ABSENCE_NOT_HYPERVISOR = 'not a hypervisor (the roster says so)'
ABSENCE_UNEXPLAINED_HYPERVISOR = (
    'UNEXPLAINED: roster says hypervisor (stale metrics, long queue, or down)')
ABSENCE_UNEXPLAINED_UNKNOWN = (
    'UNEXPLAINED: roster does not say whether it is a hypervisor')
ABSENCE_NO_ROSTER = 'UNEXPLAINED: the sample recorded no roster'
ABSENCE_NOT_IN_ROSTER = 'UNEXPLAINED: in per_node but not in that sample roster'


def percentile(values, fraction):
    """Percentile over an unsorted list, without interpolating.

    Returns None for an empty list, and otherwise the value at the nearest
    index to ``fraction * (n - 1)``. Every value printed is therefore a
    value which was actually observed -- which matters when reading a tail
    made of a handful of samples, where an interpolated p99 is a number
    nothing measured.
    """
    if not values:
        return None
    ordered = sorted(values)
    rank = int(round(fraction * (len(ordered) - 1)))
    return ordered[rank]


def numeric(value):
    """Return value as a float, or None if it is not a number.

    Booleans are numbers in Python and are rejected here, because a payload
    field which arrived as True should read as absent rather than as 1.0.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


class NodeSample:
    """One node's headroom in one sample."""

    def __init__(self, node, payload):
        self.node = node

        measured = numeric(payload.get('cpu_measured'))
        committed = numeric(payload.get('cpu_committed'))
        self.committed_cpu = max(measured or 0.0, committed or 0.0)

        # The row's own limit where there is a row, the live derivation
        # where there is not. No fallback in the other direction: seeing the
        # two disagree is the point, since the two have never been
        # reconciled.
        limit = numeric(payload.get('cpu_limit'))
        hard_max = numeric(payload.get('cpu_hard_max'))
        if limit is not None:
            self.cpu_ledger = limit
            self.cpu_ledger_from_fallback = False
        else:
            self.cpu_ledger = hard_max
            self.cpu_ledger_from_fallback = hard_max is not None

        # Tri-state on purpose. An explicit False from every node in a
        # sample means the capacity read failed; a key which is not there at
        # all means a payload shape this tool does not understand, and
        # should not be read as the same thing.
        row_present = payload.get('cpu_committed_row_present')
        self.row_present = row_present if isinstance(row_present, bool) else None

        # The memory ledger reads exactly as the cpu one above: the
        # capacity row's own ram_limit_mb where the row exists, the live
        # ram_max derivation where it does not. The two are different
        # quantities -- ram_limit_mb is ram_max less the node's memory
        # reservation -- so the fallback is flagged rather than equated.
        ram_limit = numeric(payload.get('ram_limit_mb'))
        ram_max = numeric(payload.get('ram_max'))
        if ram_limit is not None:
            self.memory_ledger_mb = ram_limit
            self.memory_ledger_from_fallback = False
        elif ram_max and ram_max > 0:
            self.memory_ledger_mb = ram_max
            self.memory_ledger_from_fallback = True
        else:
            self.memory_ledger_mb = None
            self.memory_ledger_from_fallback = False

        # Committed memory is max(measurement, ledger), the charge
        # admission applies, for the same reason committed vCPU is. A
        # series banked before those fields existed has neither, and falls
        # back to deriving commitment from the headroom -- which is wrong
        # by the node's reservation plus its bookings whenever the ledger
        # is the binding term in ram_available, so it is used only when
        # there is nothing better to read.
        ram_measured = numeric(payload.get('ram_measured'))
        ram_committed = numeric(payload.get('ram_committed'))
        if ram_measured is not None or ram_committed is not None:
            self.committed_memory_mb = max(
                ram_measured or 0.0, ram_committed or 0.0)
        else:
            ram_available = numeric(payload.get('ram_available'))
            if ram_max and ram_max > 0 and ram_available is not None:
                self.committed_memory_mb = ram_max - ram_available
            else:
                self.committed_memory_mb = None
        # Paired or absent, never one of the two: cluster_cpu_fraction
        # explains what an unpaired node does to a fraction.
        if self.memory_ledger_mb is None:
            self.committed_memory_mb = None
        elif self.committed_memory_mb is None:
            self.memory_ledger_mb = None
            self.memory_ledger_from_fallback = False

    @property
    def cpu_fraction(self):
        if not self.cpu_ledger:
            return None
        return self.committed_cpu / self.cpu_ledger

    @property
    def memory_fraction(self):
        if not self.memory_ledger_mb:
            return None
        return self.committed_memory_mb / self.memory_ledger_mb


class Sample:
    """One line of the series: a resources payload and the roster beside it."""

    def __init__(self, sampled_at, resources, roster):
        self.sampled_at = sampled_at
        self.roster = roster if isinstance(roster, list) else None

        per_node = resources.get('per_node')
        if not isinstance(per_node, dict):
            per_node = {}
        self.nodes = collections.OrderedDict()
        for node in sorted(per_node):
            payload = per_node[node]
            if isinstance(payload, dict):
                self.nodes[node] = NodeSample(node, payload)

        # An empty capacity map makes every row-present flag false at once,
        # which is a read failure wearing an idle cluster's clothes. The
        # inference needs more than one node to carry that meaning: on a
        # single-hypervisor topology one node which simply has no capacity
        # row yet satisfies "all false" while being an ordinary per-node
        # fact, and reading it as a failed read discards the entire CPU
        # series -- on slim-primary, one of the two topologies cluster CI
        # runs on.
        flags = [n.row_present for n in self.nodes.values()]
        all_absent = bool(flags) and all(f is False for f in flags)
        self.ledger_unreadable = all_absent and len(flags) > 1
        self.sole_node_without_row = all_absent and len(flags) == 1

        # total.capacity_degraded, the only thing which separates the two
        # readings of an all-absent capacity map: a table which could not
        # be read publishes True here, a table which is merely still empty
        # publishes False. Tri-state on purpose -- None is a bundle from a
        # build older than the flag, which is a different fact from a
        # healthy read and must not be counted as one.
        total = resources.get('total')
        if isinstance(total, dict) and 'capacity_degraded' in total:
            self.capacity_degraded = bool(total['capacity_degraded'])
        else:
            self.capacity_degraded = None

    def absences(self):
        """Classify every node the roster names but per_node does not.

        Returns a list of (node label, classification) pairs. Nothing is
        dropped: what the roster cannot explain is returned as unexplained,
        because the alternative is inferring a cluster size from a sample
        which merely could not see the rest of it.
        """
        found = []
        if self.roster is None:
            # One entry for the sample, not one per node: without a roster
            # there is nothing to say about which nodes are missing, and
            # saying it per node would imply the nodes we can see are the
            # problem when it is the sample which is unusable.
            found.append(('(this sample)', ABSENCE_NO_ROSTER))
            return found

        rostered = set()
        for entry in self.roster:
            if not isinstance(entry, dict):
                continue
            node = entry.get('uuid')
            label = node or entry.get('fqdn') or '(unnamed roster entry)'
            if node:
                rostered.add(node)
            if node in self.nodes:
                continue
            is_hypervisor = entry.get('is_hypervisor')
            if is_hypervisor is False:
                found.append((label, ABSENCE_NOT_HYPERVISOR))
            elif is_hypervisor is True:
                found.append((label, ABSENCE_UNEXPLAINED_HYPERVISOR))
            else:
                found.append((label, ABSENCE_UNEXPLAINED_UNKNOWN))

        for node in self.nodes:
            if node not in rostered:
                found.append((node, ABSENCE_NOT_IN_ROSTER))
        return found

    @property
    def cluster_committed_cpu(self):
        """Committed vCPU over every node, ledgered or not.

        The honest cluster total, and what the committed-vCPU column
        reports. Deliberately not the fraction's numerator: see
        cluster_cpu_fraction.
        """
        return sum(n.committed_cpu for n in self.nodes.values())

    @property
    def cluster_cpu_ledger(self):
        ledgers = [n.cpu_ledger for n in self.nodes.values()
                   if n.cpu_ledger is not None]
        return sum(ledgers) if ledgers else None

    @property
    def unledgered_nodes(self):
        return [n for n in self.nodes.values() if n.cpu_ledger is None]

    @property
    def cluster_cpu_fraction(self):
        """Committed vCPU over ledger, both summed over the same nodes.

        A node publishing neither cpu_limit nor cpu_hard_max has committed
        vCPU but no ledger. Counting it in the numerator while the
        denominator skips it yields ratios above 1.0 -- an arithmetically
        impossible number which prints as OVERSUBSCRIBED, that is, as a
        recommendation to grow the cloud on the strength of one absent
        field. Both sides are therefore summed over the ledgered nodes,
        and the rest are reported by print_cluster_table rather than
        folded in. Memory never had this problem: NodeSample sets
        memory_ledger_mb and committed_memory_mb together or not at all.
        """
        paired = [n for n in self.nodes.values() if n.cpu_ledger is not None]
        ledger = sum(n.cpu_ledger for n in paired)
        if not ledger:
            return None
        return sum(n.committed_cpu for n in paired) / ledger

    @property
    def cluster_committed_memory_mb(self):
        values = [n.committed_memory_mb for n in self.nodes.values()
                  if n.committed_memory_mb is not None]
        return sum(values) if values else None

    @property
    def cluster_memory_ledger_mb(self):
        values = [n.memory_ledger_mb for n in self.nodes.values()
                  if n.memory_ledger_mb is not None]
        return sum(values) if values else None


class Series:
    """Everything read out of one series file, including what did not parse."""

    def __init__(self):
        self.path = None
        self.read_error = None
        self.samples = []
        self.failed_samples = []
        self.unparseable_lines = 0
        self.unrecognised_lines = 0
        self.total_lines = 0

    @property
    def usable_cpu_samples(self):
        """Samples whose committed CPU figures mean what they say.

        A sample whose ledger was unreadable is excluded rather than
        averaged in: every node's cpu_committed is zero in that state
        whatever the cluster was doing.
        """
        return [s for s in self.samples
                if s.nodes and not s.ledger_unreadable]

    @property
    def ledger_unreadable_samples(self):
        return [s for s in self.samples if s.ledger_unreadable]

    @property
    def ledger_unreadable_prefix(self):
        """The unbroken run of unreadable samples the series opens with.

        A cluster whose capacity table is simply not populated yet reads as
        unreadable from the first sample until the reconciler's first pass,
        and then never again. A cluster whose capacity read is actually
        failing has no reason to confine itself to the start of the series.
        The distinction is the whole of issue 4087's evidence, so it is a
        counted field rather than something a reader has to eyeball off a
        raw series which expires with its artifact.
        """
        prefix = []
        for sample in self.samples:
            if not sample.ledger_unreadable:
                break
            prefix.append(sample)
        return prefix


def read_series(path):
    """Read a JSONL series, tolerating everything a killed poller leaves.

    A poller which is killed mid-write leaves a truncated final line; a
    sample which failed writes a record carrying 'error' and no 'resources'.
    Neither is an error here, but both are counted, because a series which
    is half error records should not read as a quiet cluster.
    """
    series = Series()
    series.path = path
    try:
        with open(path) as f:
            lines = f.readlines()
    except OSError as e:
        series.read_error = str(e)
        return series

    for line in lines:
        line = line.strip()
        if not line:
            continue
        series.total_lines += 1

        try:
            record = json.loads(line)
        except ValueError:
            series.unparseable_lines += 1
            continue
        if not isinstance(record, dict):
            series.unparseable_lines += 1
            continue

        if 'resources' not in record:
            if 'error' in record:
                series.failed_samples.append(str(record.get('error')))
            else:
                series.unrecognised_lines += 1
            continue

        resources = record.get('resources')
        if not isinstance(resources, dict):
            series.unrecognised_lines += 1
            continue

        series.samples.append(Sample(
            numeric(record.get('sampled_at')), resources, record.get('nodes')))

    return series


class StageTally:
    """What one observed stage string did, across the whole census."""

    def __init__(self, stage):
        self.stage = stage
        self.events = 0
        self.aborts = 0
        self.dropped = 0
        self.reasons = collections.Counter()

    @property
    def shortage_drops(self):
        """Drops at this stage which are a shortage rather than missing data."""
        return self.dropped - self.reasons.get(MISSING_DATA_REASON, 0)


class GuardCensus:
    """What the capacity guard refused, counted apart from the stage census.

    Read out of the same file in the same pass, and kept in its own object
    so that no count here can be added to a stage count by accident. The
    two measure different events: a stage drop removed one candidate node
    from a list which may still have had others and is often a healthy
    run's normal noise, while a denial is the ledger refusing the write
    for a node the scheduler had already chosen.

    The claim tally is a third thing again, and the one most easily
    misread: a claim exceedance is an ADMITTED placement. A scheduled
    create which would take a namespace past its claim is refused, so an
    exceedance can only be an unguarded ground-truth write, which lands
    because a guard cannot refuse a domain that already exists. It is
    never a refusal and never enters ``denials``.

    The forced-write tally is a fourth: a ground-truth writer (the
    cleaner, or startup reconciliation) recording where a libvirt domain
    already is, after the guard refused the write. It is the only path
    which can push a node past its own ledger outside the
    never-reconciled window (issue 4087), so it is counted apart from
    everything above rather than read as either a refusal or a claim.
    """

    def __init__(self):
        self.denials = 0
        self.malformed = 0

        # Every tally below is keyed by the string observed in the event,
        # never by a list held in this file, so a stage or a dimension
        # added to the guard after this tool was written is counted and
        # printed rather than dropped.
        self.stages = collections.Counter()
        self.exceeded = collections.Counter()
        self.sole_exceedance = collections.Counter()
        self.stage_dimensions = collections.defaultdict(collections.Counter)
        self.unenforced = 0
        self.empty_dimensions = 0
        self.nothing_exceeded = 0

        # The demand dimension carries the two terms whose sum is `used`
        # (issue 3913), which is the difference between a node that was
        # genuinely busy and an estimator that thought it would be.
        self.demand_measured_alone = 0
        self.demand_estimate_tipped = 0
        self.demand_unsplit = 0

        # Populated only where the event carries a shortfall. The value is
        # deliberately not computed here when it is absent: G3 puts the
        # definition of shortfall in one place, server side, so that two
        # consumers cannot disagree about its sign convention.
        #
        # Two dicts, for the same reason the rest of this class keeps the
        # claim tallies apart from the refusal ones: a claim exceedance is
        # an admitted placement, so its shortfall says how far past a
        # declared footprint a namespace went, not how far short of the
        # ledger a refused create fell. One dict would print the second
        # number under the first heading.
        self.shortfalls = {}
        self.claim_shortfalls = {}

        self.claims = 0
        self.claim_malformed = 0
        self.claim_namespaces = collections.Counter()
        self.claim_exceeded = collections.Counter()

        self.forced_writes = 0
        self.forced_write_malformed = 0
        self.forced_write_stages = collections.Counter()
        self.forced_write_exceeded = collections.Counter()

    @property
    def observed(self):
        """Whether this census carried any guard event at all.

        Zero guard events in a census which did carry stage events is a
        statement about the query, not about the cluster: the collector's
        LogQL filter selects the stage messages only. The report says so
        rather than printing a zero which reads as "nothing was refused".
        """
        return bool(self.denials or self.claims or self.forced_writes
                    or self.malformed or self.claim_malformed)

    @property
    def unrecognised_stages(self):
        # The placeholders this file writes for a missing value are not
        # unrecognised stages: they are this tool saying the event did not
        # carry one, and they are already flagged in the table.
        return sorted(s for s in set(self.stages) | set(self.forced_write_stages)
                      if s not in GUARD_STAGE_NOTES and s != UNKNOWN_STAGE)

    @property
    def unrecognised_dimensions(self):
        names = (set(self.exceeded) | set(self.claim_exceeded)
                 | set(self.forced_write_exceeded))
        return sorted(n for n in names
                      if n not in GUARD_DIMENSION_NOTES and n != UNKNOWN_DIMENSION)

    def _dimensions_of(self, extra, key):
        """The exceeded dimension names in one event, and their details.

        Returns (names, details, well_formed). Anything which is not the
        shape this tool expects makes well_formed False and is counted as
        malformed by the caller, rather than being silently read as an
        event with no exceeded dimensions -- which would look exactly like
        a denial nobody can explain.
        """
        if not isinstance(extra, dict):
            return [], [], False
        dimensions = extra.get(key)
        if dimensions is None:
            return [], [], False
        if not isinstance(dimensions, list):
            return [], [], False

        names = []
        details = []
        for entry in dimensions:
            if not isinstance(entry, dict):
                continue
            details.append(entry)
            if entry.get('exceeded') is not True:
                continue
            name = entry.get('dimension')
            names.append(name if isinstance(name, str) and name
                         else UNKNOWN_DIMENSION)
        return names, details, True

    def _note_shortfall(self, into, entry, name):
        shortfall = numeric(entry.get('shortfall'))
        if shortfall is None:
            return
        if name not in into or shortfall > into[name]:
            into[name] = shortfall

    def _note_demand_split(self, entry):
        """Which term of the demand dimension carried it past the limit.

        The demand clause is the one dimension which does not charge the
        incoming placement: it compares cpu_load_1 plus expected_demand against
        the limit and leaves `requested` out of the comparison entirely, which
        is what makes it satisfiable at every node size. So the split is read
        the same way the guard made it -- measured load alone already exceeds
        the limit, or the feedforward demand estimate is what carried the sum
        over it. The second is an estimator finding rather than a cluster which
        ran out of CPU, and issue 3913 added the two terms to the event for
        exactly this reading. `requested` is deliberately not used here,
        because using it would report a comparison the guard never made.
        """
        load = numeric(entry.get('cpu_load_1'))
        estimate = numeric(entry.get('expected_demand'))
        limit = numeric(entry.get('limit'))
        if load is None or estimate is None or limit is None:
            self.demand_unsplit += 1
            return
        if load > limit:
            self.demand_measured_alone += 1
        else:
            self.demand_estimate_tipped += 1

    def observe_denial(self, extra):
        self.denials += 1
        stage = extra.get('failing_stage') if isinstance(extra, dict) else None
        stage_label = stage if isinstance(stage, str) and stage else UNKNOWN_STAGE
        self.stages[stage_label] += 1

        if isinstance(extra, dict) and extra.get('enforce') is False:
            # A ground-truth writer's denial, which does not refuse a
            # create: the cleaner and the startup reconciliation record
            # where a domain already is. Counted apart so it cannot be
            # read as a user-visible refusal.
            self.unenforced += 1

        names, details, well_formed = self._dimensions_of(extra, 'dimensions')
        if not well_formed:
            self.malformed += 1
            return

        for entry in details:
            if entry.get('exceeded') is not True:
                continue
            name = entry.get('dimension')
            name = name if isinstance(name, str) and name else UNKNOWN_DIMENSION
            self._note_shortfall(self.shortfalls, entry, name)
            if name == 'demand':
                self._note_demand_split(entry)

        if not details:
            # A dimensions list this tool could read, which was empty. A
            # different fact from the one below -- there was nothing to
            # mark exceeded, rather than something which was not marked --
            # and a different fact again from malformed, which is a shape
            # this tool did not recognise at all.
            self.empty_dimensions += 1
        if not names:
            # The guard refused and marked nothing exceeded. Worth seeing:
            # it is either a guard this tool does not understand or an
            # event shape which has moved.
            self.nothing_exceeded += 1
            self.stage_dimensions[stage_label][NO_DIMENSIONS] += 1
            return

        for name in set(names):
            self.exceeded[name] += 1
            self.stage_dimensions[stage_label][name] += 1
        if len(set(names)) == 1:
            self.sole_exceedance[names[0]] += 1

    def observe_claim(self, extra):
        self.claims += 1
        namespace = extra.get('namespace') if isinstance(extra, dict) else None
        self.claim_namespaces[
            namespace if isinstance(namespace, str) and namespace
            else UNKNOWN_NAMESPACE] += 1

        names, details, well_formed = self._dimensions_of(
            extra, 'claim_dimensions')
        if not well_formed:
            self.claim_malformed += 1
            return
        for entry in details:
            if entry.get('exceeded') is not True:
                continue
            name = entry.get('dimension')
            self._note_shortfall(
                self.claim_shortfalls, entry,
                name if isinstance(name, str) and name
                else UNKNOWN_DIMENSION)
        for name in set(names):
            self.claim_exceeded[name] += 1

    def observe_forced_write(self, extra):
        """A ground-truth write recorded past the guard.

        Never added to ``denials``: the write succeeded, recording where
        a libvirt domain already is. Tallied by the stage and dimensions
        of the refusal it overrode, so the durable record says what was
        exceeded without a trip back to journals which expire.
        """
        self.forced_writes += 1
        stage = extra.get('failing_stage') if isinstance(extra, dict) else None
        self.forced_write_stages[
            stage if isinstance(stage, str) and stage else UNKNOWN_STAGE] += 1
        names, _, well_formed = self._dimensions_of(extra, 'dimensions')
        if not well_formed:
            self.forced_write_malformed += 1
            return
        for name in set(names):
            self.forced_write_exceeded[name] += 1

    def observe(self, message, extra):
        """Tally one record if it is a guard event. Returns whether it was."""
        if message == GUARD_DENIED_MESSAGE:
            self.observe_denial(extra)
            return True
        if message == CLAIM_OVER_LIMIT_MESSAGE:
            self.observe_claim(extra)
            return True
        if message == FORCED_WRITE_MESSAGE:
            self.observe_forced_write(extra)
            return True
        return False


class Census:
    """A refusal census, or an honest account of why there isn't one."""

    def __init__(self):
        self.path = None
        self.status = 'not requested'
        self.detail = None
        self.stages = collections.OrderedDict()
        self.records = 0
        self.matched = 0
        self.guard_matched = 0
        self.guard = GuardCensus()
        self.unparseable_lines = 0
        self.limit = None

    @property
    def available(self):
        return self.status == 'read'

    @property
    def truncated(self):
        """True when the query returned every entry it was allowed to.

        Loki caps a query_range at max_entries_limit_per_query (5000 by
        default) and a response holding exactly the limit is
        indistinguishable from a complete one. The scheduler emits an
        event per stage per schedule, so a run creating a few hundred
        instances can reach it -- and a census cut short reads as "the
        cloud had room", which is the one misreading this tool exists to
        prevent.
        """
        return self.limit is not None and self.records >= self.limit

    def tally(self, stage, aborted, dropped):
        if stage not in self.stages:
            self.stages[stage] = StageTally(stage)
        entry = self.stages[stage]
        entry.events += 1
        if aborted:
            entry.aborts += 1
        if isinstance(dropped, dict):
            for reason in dropped.values():
                entry.dropped += 1
                if isinstance(reason, dict):
                    text = reason.get('reason')
                    entry.reasons[text if isinstance(text, str) else NO_REASON] += 1
                else:
                    entry.reasons[NO_REASON] += 1

    @property
    def capacity_shortage_drops(self):
        return sum(t.shortage_drops for stage, t in self.stages.items()
                   if stage in CAPACITY_STAGE_NOTES)

    @property
    def unclassified_shortage_drops(self):
        """Shortage drops at stages CAPACITY_STAGE_NOTES does not name.

        The census tallies every stage string it sees, so a stage
        added to the scheduler after this tool was written is counted and
        printed. It cannot be counted into the capacity warning, though,
        because nothing here knows whether it is a capacity stage. The
        verdict names the total rather than staying silent, so a reader
        is not told "no capacity-stage drops" while the table above shows
        drops.
        """
        return sum(t.shortage_drops for stage, t in self.stages.items()
                   if stage not in CAPACITY_STAGE_NOTES)

    @property
    def disk_bandwidth_drops(self):
        tally = self.stages.get('sufficient_idle_disk')
        return tally.shortage_drops if tally else 0

    @property
    def missing_data_drops(self):
        return sum(t.reasons.get(MISSING_DATA_REASON, 0)
                   for t in self.stages.values())


class Waits:
    """The capacity-wait trace the CI suite's create_instance() writes.

    ``create_instance()`` on ``BaseTestCase`` (shakenfist_ci/base.py) appends
    one JSON object per waited-out 507 to /srv/ci/traces/instance-waits.jsonl,
    and this is that file read back. Absent and empty are kept apart from a
    file which was read and simply holds no records, for the same reason a
    census which was never collected is kept apart from one which found
    nothing: a wrapper which never ran here and a wrapper which ran and
    never waited are different findings, and only the second is genuinely
    zero.
    """

    def __init__(self):
        self.path = None
        self.status = 'not requested'
        self.detail = None
        self.records = []
        self.total_lines = 0
        self.malformed_lines = 0

    @property
    def available(self):
        return self.status == 'read'


def read_waits(path):
    """Read the capacity-wait JSONL trace, tolerating a killed writer.

    Mirrors read_census()'s honesty about absence: ``path`` of None (--waits
    not given) is 'not requested', a file which does not exist is
    'unreadable', and a file which exists but is empty is 'empty'. Only a
    file which was actually opened and read is 'read', and even then a
    malformed line -- one worker's write clipped by a crash -- is
    skipped and counted rather than treated as fatal, exactly as
    read_series() treats a truncated final line.
    """
    waits = Waits()
    if path is None:
        return waits
    waits.path = path

    try:
        with open(path) as f:
            lines = f.readlines()
    except OSError as e:
        waits.status = 'unreadable'
        waits.detail = str(e)
        return waits

    if not any(line.strip() for line in lines):
        waits.status = 'empty'
        waits.detail = 'the file exists but is empty'
        return waits

    waits.status = 'read'
    for line in lines:
        line = line.strip()
        if not line:
            continue
        waits.total_lines += 1
        try:
            record = json.loads(line)
        except ValueError:
            waits.malformed_lines += 1
            continue
        if not isinstance(record, dict):
            waits.malformed_lines += 1
            continue
        waits.records.append(record)

    return waits


def stage_of(message):
    """The stage a schedule audit message names, or None if it names none.

    Both forms carry the stage as a bare substring of the message, so it is
    read back out rather than matched against a list of known stages.
    """
    if not isinstance(message, str):
        return None, False
    if message.startswith(STAGE_SURVIVED_PREFIX):
        return message[len(STAGE_SURVIVED_PREFIX):].strip(), False
    if (message.startswith(STAGE_ABORTED_PREFIX)
            and message.endswith(STAGE_ABORTED_SUFFIX)):
        stage = message[len(STAGE_ABORTED_PREFIX):-len(STAGE_ABORTED_SUFFIX)]
        return stage.strip(), True
    return None, False


def read_census(path, limit=None):
    """Read a Loki query_range response and tally the refusals in it.

    Says explicitly when there is no census. Printing "0 refusals" for a
    census which was never collected, or which failed to parse, is the
    dangerous reading: it looks exactly like a run in which nothing was
    ever refused, which is the finding this whole report exists to make.
    """
    census = Census()
    census.limit = limit
    if path is None:
        return census
    census.path = path

    try:
        with open(path) as f:
            body = f.read()
    except OSError as e:
        census.status = 'unreadable'
        census.detail = str(e)
        return census

    if not body.strip():
        census.status = 'empty'
        census.detail = 'the file exists but is empty'
        return census

    try:
        payload = json.loads(body)
    except ValueError as e:
        census.status = 'unparseable'
        census.detail = 'not valid JSON: %s' % e
        return census

    if not isinstance(payload, dict):
        census.status = 'unexpected shape'
        census.detail = 'the top level is %s, not a JSON object' % type(payload).__name__
        return census

    data = payload.get('data')
    result = data.get('result') if isinstance(data, dict) else None
    if not isinstance(result, list):
        census.status = 'unexpected shape'
        census.detail = 'no data.result list -- this is not a Loki query_range response'
        return census

    census.status = 'read'
    for stream in result:
        if not isinstance(stream, dict):
            continue
        for value in stream.get('values') or []:
            if not isinstance(value, (list, tuple)) or len(value) < 2:
                census.unparseable_lines += 1
                continue
            try:
                record = json.loads(value[1])
            except (ValueError, TypeError):
                census.unparseable_lines += 1
                continue
            if not isinstance(record, dict):
                census.unparseable_lines += 1
                continue

            census.records += 1
            message = record.get('message')
            stage, aborted = stage_of(message)
            if stage is None:
                # Below the stage layer: the guard's own events, tallied
                # into their own object so nothing here can end up added
                # to a stage count.
                if census.guard.observe(message, record.get('extra')):
                    census.guard_matched += 1
                continue
            census.matched += 1
            extra = record.get('extra')
            dropped = extra.get('dropped') if isinstance(extra, dict) else None
            census.tally(stage, aborted, dropped)

    return census


# The summary record. Everything the report prints is computed here,
# once, into a plain dict; the printers below render prose from that dict and
# compute nothing of their own. The harvest calls summary_record() directly
# over several hundred banked bundles rather than shelling out to this file,
# and the headroom gate reads the --json file it writes.
#
# Two conventions run through all of it, and both exist to stop a reader --
# human or program -- inferring a fact the measurement does not support.
#
# A figure which was not measured is None, never zero. An absent census is the
# case this matters most for: "we did not look" and "nothing was refused" are
# different findings and the second is the one sizing the cloud turns on, so a
# census which was never collected leaves every count under it null. The same
# applies to a ledger which was never visible and to a percentile over an empty
# list.
#
# A ledger is recorded as the range it moved over rather than as an average,
# because the reconciler rewriting a capacity row mid-run is exactly the kind
# of event the unexplained 12-versus-10 ledger discrepancy might turn out
# to be made of, and an average would erase it.


def ledger_bounds(values):
    """The lowest and highest ledger observed, ignoring the ones which were not."""
    present = [v for v in values if v is not None]
    if not present:
        return None, None
    return min(present), max(present)


def metric_block(values, fractions, ledgers):
    """One measured quantity's block of the record.

    The count, p90 and peak of the quantity itself; the ledger it was
    measured against as a range; and the count, p90 and peak of the
    fraction of that ledger. The two counts differ whenever a sample had
    the quantity but no ledger to divide it by, and anything judging the
    fraction must use n_fraction, which is what the p90 rests on. The
    fractions are computed per sample and percentiled afterwards, never
    derived by dividing one percentile by another -- a ratio of two
    percentiles is a number nothing ever stood at, and the printed table
    says as much.
    """
    low, high = ledger_bounds(ledgers)
    return collections.OrderedDict([
        ('n', len(values)),
        ('n_fraction', len(fractions)),
        ('p90', percentile(values, 0.9)),
        ('peak', max(values) if values else None),
        ('ledger_min', low),
        ('ledger_max', high),
        ('p90_fraction', percentile(fractions, 0.9)),
        ('peak_fraction', max(fractions) if fractions else None),
    ])


def cluster_cpu_fractions(series):
    """The per-sample committed-over-ledger ratios the verdict is computed from.

    Named rather than inlined because it is the one load-bearing input to
    the band verdict, and because computing it must not require having
    printed anything first.
    """
    fractions = []
    for sample in series.usable_cpu_samples:
        fraction = sample.cluster_cpu_fraction
        if fraction is not None:
            fractions.append(fraction)
    return fractions


def per_node_max_cpu_fractions(series):
    """Per sample, the highest committed-over-ledger ratio any one node stood at.

    The cluster-wide fraction sums both sides over every ledgered node,
    so it averages a full node against an empty one and reports the mean as
    headroom -- on one real merge run, a cluster-wide p90 of 0.407 while a
    node sat pinned at 1.000 for the whole run and twelve candidates were
    refused at sufficient_idle_cpu. The scheduler admits against one node's
    ledger at a time and never against the average, so this is the series a
    per-node band bound is set from.

    A node with no ledger contributes nothing here, exactly as it
    contributes to neither side of the cluster-wide fraction: it has
    committed vCPU and nothing to divide it by.
    """
    maxima = []
    for sample in series.usable_cpu_samples:
        fractions = [n.cpu_fraction for n in sample.nodes.values()
                     if n.cpu_fraction is not None]
        if fractions:
            maxima.append(max(fractions))
    return maxima


def _fully_covered(sample):
    """Whether every hypervisor in this sample's roster has a capacity row.

    A roster of None -- the sample recorded no roster at all -- cannot
    confirm anything, so it counts as not covered rather than vacuously
    true; that mirrors how absences() treats ABSENCE_NO_ROSTER. A
    hypervisor entirely missing from per_node (stale metrics, an overlong
    queue, or gone) is likewise not covered: it carries no
    cpu_committed_row_present at all, let alone one which is true.

    A roster naming no hypervisor at all is vacuously covered. Every real
    CI topology has at least one, so this edge is not expected to fire; it
    is handled explicitly rather than left to fall out of the loop by
    accident.
    """
    if sample.roster is None:
        return False
    for entry in sample.roster:
        if not isinstance(entry, dict) or entry.get('is_hypervisor') is not True:
            continue
        node = entry.get('uuid')
        node_sample = sample.nodes.get(node) if node else None
        if node_sample is None or node_sample.row_present is not True:
            return False
    return True


def capacity_coverage_record(series):
    """Time to first full scheduler_node_capacity coverage.

    The offset from the first sample in the series to the first sample in
    which every hypervisor named in that sample's roster carries
    cpu_committed_row_present true -- the measurement of how long the
    capacity table's warm-up window actually lasted in this run. Until that
    sample, at least one hypervisor was admitting placements unguarded.

    ``achieved`` is recorded explicitly rather than left to be inferred from
    ``seconds`` being None: a series with no usable samples and a series
    which ran to completion without ever covering every hypervisor both
    have ``seconds`` None, and printing a zero for either would read as
    "the window was instant", which is exactly backwards -- the trap this
    figure exists to avoid.

    ``flag_present`` separates the two ways this can fail to be achieved.
    A bundle from a cluster whose /admin/resources predates
    cpu_committed_row_present carries the key nowhere, so every sample
    reads as not covered and the series would otherwise report as a
    permanent regression rather than as a payload this tool cannot
    measure. Note that the functional assertion in test_nodes.py takes
    the opposite default for a missing key and passes: it runs against a
    live cluster which always publishes the flag, so absence there means
    a payload change worth not failing on, while absence here means an
    old bundle worth not scoring.
    """
    stamped = sorted(
        (s for s in series.samples if s.sampled_at is not None),
        key=lambda s: s.sampled_at)

    record = collections.OrderedDict([
        ('achieved', False),
        ('flag_present', any(
            n.row_present is not None
            for sample in stamped for n in sample.nodes.values())),
        ('window_start', stamped[0].sampled_at if stamped else None),
        ('covered_at', None),
        ('seconds', None),
    ])
    for sample in stamped:
        if _fully_covered(sample):
            record['achieved'] = True
            record['covered_at'] = sample.sampled_at
            record['seconds'] = sample.sampled_at - record['window_start']
            break
    return record


def series_record(series):
    """What was read out of the series file, and what could not be."""
    stamps = [s.sampled_at for s in series.samples if s.sampled_at is not None]
    reasons = collections.Counter(series.failed_samples)
    record = collections.OrderedDict()
    record['path'] = series.path
    record['read_error'] = series.read_error
    record['samples_usable'] = len(series.samples)
    record['samples_failed'] = len(series.failed_samples)
    record['unparseable_lines'] = series.unparseable_lines
    record['unrecognised_lines'] = series.unrecognised_lines
    record['total_lines'] = series.total_lines
    # In most_common() order so a consumer and the printed report list the
    # same errors first without either having to sort.
    record['failed_sample_reasons'] = collections.OrderedDict(
        reasons.most_common())
    record['window_start'] = min(stamps) if stamps else None
    record['window_end'] = max(stamps) if stamps else None
    record['window_seconds'] = (max(stamps) - min(stamps)) if stamps else None
    record['ledger_unreadable_samples'] = len(series.ledger_unreadable_samples)
    record['sole_node_without_row_samples'] = sum(
        1 for s in series.samples if s.sole_node_without_row)

    # The four fields which say what an unreadable ledger actually was.
    # Without them the count above has two readings -- a warm-up window
    # against an empty table, or a capacity read which is failing -- and
    # the only thing that could tell them apart was the raw series inside
    # a bundle which expires ninety days after its run. The committed
    # dataset holds records rather than series, so what separates the
    # readings is counted here instead.
    prefix = series.ledger_unreadable_prefix
    prefix_stamps = [s.sampled_at for s in prefix if s.sampled_at is not None]
    record['ledger_unreadable_prefix_samples'] = len(prefix)
    record['ledger_unreadable_prefix_seconds'] = (
        (max(prefix_stamps) - min(prefix_stamps))
        if len(prefix_stamps) > 1 else None)
    record['capacity_degraded_samples'] = sum(
        1 for s in series.samples if s.capacity_degraded is True)
    record['capacity_degraded_absent_samples'] = sum(
        1 for s in series.samples if s.capacity_degraded is None)
    return record


def ledger_provenance_record(series):
    """Where each node-sample's ledger came from.

    The count which fell back from the capacity row's cpu_limit to the
    derived cpu_hard_max is a deliverable rather than a diagnostic aside:
    the two ledgers have never been reconciled, and a run which is
    entirely fallback answers that question differently from one which is
    not. Fallbacks inside a ledger-unreadable sample are counted apart
    because they are a failed capacity read wearing the fallback's clothes,
    and the reconciliation must read the second figure alone.

    The memory-ledger counts ride along here rather than in the per-node
    block they are printed beside, because they are the same kind of fact
    about the same node-samples: how many of them had no ledger to divide
    by, and how many were divided by the live ram_max derivation instead
    of the capacity row's own ram_limit_mb.
    """
    record = collections.OrderedDict([
        ('node_samples_with_row', 0),
        ('node_samples_fallback', 0),
        ('node_samples_fallback_unreadable', 0),
        ('node_samples_without_ledger', 0),
        ('node_samples_total', 0),
        ('node_samples_without_memory_ledger', 0),
        ('node_samples_memory_fallback', 0),
    ])
    for sample in series.samples:
        unreadable = sample.ledger_unreadable
        for node in sample.nodes.values():
            if node.cpu_ledger is None:
                record['node_samples_without_ledger'] += 1
            elif node.cpu_ledger_from_fallback:
                if unreadable:
                    record['node_samples_fallback_unreadable'] += 1
                else:
                    record['node_samples_fallback'] += 1
            else:
                record['node_samples_with_row'] += 1
            if node.memory_ledger_mb is None:
                record['node_samples_without_memory_ledger'] += 1
            elif node.memory_ledger_from_fallback:
                record['node_samples_memory_fallback'] += 1
    record['node_samples_total'] = (
        record['node_samples_with_row'] + record['node_samples_fallback']
        + record['node_samples_fallback_unreadable']
        + record['node_samples_without_ledger'])
    return record


def cluster_record(series):
    """Committed vCPU and memory summed over the cluster, per sample.

    The CPU figures are computed over the usable samples only: a sample
    whose capacity read failed publishes zero committed vCPU on every node
    at once, which averages in as an idle cluster. Memory is computed over
    every sample because it degrades rather than collapsing: a failed
    capacity read leaves ram_measured standing, so committed memory falls
    back to the measurement and the ledger to ram_max, both of which the
    provenance record counts.
    """
    usable = series.usable_cpu_samples
    cpu = [s.cluster_committed_cpu for s in usable]
    cpu_ledgers = [s.cluster_cpu_ledger for s in usable]

    memory_samples = [s for s in series.samples
                      if s.cluster_committed_memory_mb is not None]
    memory = [s.cluster_committed_memory_mb for s in memory_samples]
    memory_ledgers = [s.cluster_memory_ledger_mb for s in memory_samples]
    memory_fractions = []
    for sample in memory_samples:
        ledger = sample.cluster_memory_ledger_mb
        if ledger:
            memory_fractions.append(sample.cluster_committed_memory_mb / ledger)

    record = collections.OrderedDict()
    record['committed_cpu'] = metric_block(
        cpu, cluster_cpu_fractions(series), cpu_ledgers)
    record['committed_memory_mb'] = metric_block(
        memory, memory_fractions, memory_ledgers)
    # Reported rather than folded in: a node with committed vCPU and no
    # ledger at all is in neither side of the fraction above, and a reader
    # who is not told that would read the fraction as covering the cluster.
    record['nodes_without_cpu_ledger'] = sorted(
        {n.node for s in usable for n in s.unledgered_nodes})
    return record


def per_node_record(series):
    """The same figures again, per node, keyed by node uuid.

    This is the block the per-node statistic exists because of, and the one a
    reader goes to when the cluster-wide fraction looks comfortable. Each node
    carries its own ledger, so "0.5 of what" is answerable without joining
    anything.
    """
    nodes = []
    for sample in series.samples:
        for node in sample.nodes:
            if node not in nodes:
                nodes.append(node)
    nodes.sort()

    usable = series.usable_cpu_samples
    record = collections.OrderedDict()
    for node in nodes:
        cpu = []
        cpu_fractions = []
        cpu_ledgers = []
        for sample in usable:
            entry = sample.nodes.get(node)
            if entry is None:
                continue
            cpu.append(entry.committed_cpu)
            cpu_ledgers.append(entry.cpu_ledger)
            if entry.cpu_fraction is not None:
                cpu_fractions.append(entry.cpu_fraction)

        memory = []
        memory_fractions = []
        memory_ledgers = []
        for sample in series.samples:
            entry = sample.nodes.get(node)
            if entry is None or entry.memory_ledger_mb is None:
                continue
            memory.append(entry.committed_memory_mb)
            memory_ledgers.append(entry.memory_ledger_mb)
            if entry.memory_fraction is not None:
                memory_fractions.append(entry.memory_fraction)

        record[node] = collections.OrderedDict([
            ('committed_cpu', metric_block(cpu, cpu_fractions, cpu_ledgers)),
            ('committed_memory_mb',
             metric_block(memory, memory_fractions, memory_ledgers)),
        ])
    return record


def absence_record(series):
    """Which rostered nodes per_node did not carry, and how far that is explained.

    Nothing is dropped: what the roster cannot explain is recorded as
    unexplained, because the alternative is inferring a cluster's size from
    a sample which merely could not see the rest of it.
    """
    counts = collections.Counter()
    by_class = collections.defaultdict(set)
    for sample in series.samples:
        for label, classification in sample.absences():
            counts[classification] += 1
            by_class[classification].add(label)

    classifications = collections.OrderedDict()
    for classification, count in counts.most_common():
        classifications[classification] = collections.OrderedDict([
            ('node_samples', count),
            ('nodes', sorted(by_class[classification])),
        ])

    seen = [len(s.nodes) for s in series.samples]
    return collections.OrderedDict([
        ('classifications', classifications),
        ('samples', len(seen)),
        ('nodes_visible_min', min(seen) if seen else None),
        ('nodes_visible_max', max(seen) if seen else None),
    ])


def census_record(census):
    """The stage census, or an honest account of why there isn't one.

    Every count is null unless the census was actually read. A census which
    was never collected, or which failed to parse, must not read as a run in
    which nothing was refused -- that is the finding this whole report
    exists to make, and printing or recording a zero for it is how it would
    be made falsely.
    """
    record = collections.OrderedDict()
    record['state'] = census.status
    record['available'] = census.available
    record['detail'] = census.detail
    record['path'] = census.path
    record['limit'] = census.limit
    if not census.available:
        for key in ('records', 'stage_events', 'guard_events',
                    'unparseable_lines', 'truncated', 'stages',
                    'capacity_shortage_drops', 'unclassified_shortage_drops',
                    'disk_bandwidth_drops', 'missing_data_drops'):
            record[key] = None
        return record

    record['records'] = census.records
    record['stage_events'] = census.matched
    record['guard_events'] = census.guard_matched
    record['unparseable_lines'] = census.unparseable_lines
    record['truncated'] = census.truncated

    stages = collections.OrderedDict()
    for stage in sorted(census.stages):
        tally = census.stages[stage]
        stages[stage] = collections.OrderedDict([
            ('events', tally.events),
            ('aborts', tally.aborts),
            ('dropped', tally.dropped),
            ('shortage_drops', tally.shortage_drops),
            ('reasons', collections.OrderedDict(tally.reasons.most_common())),
        ])
    record['stages'] = stages

    record['capacity_shortage_drops'] = census.capacity_shortage_drops
    record['unclassified_shortage_drops'] = census.unclassified_shortage_drops
    record['disk_bandwidth_drops'] = census.disk_bandwidth_drops
    record['missing_data_drops'] = census.missing_data_drops
    return record


def guard_record(census):
    """What the capacity guard did, in its own block and never added to the above.

    ``state`` is the field a consumer must read first, and it has four
    values because there are four different things to know. ``no_census``
    and ``census_unavailable`` mean nothing was looked at.
    ``not_collected`` means the census was read and carried no guard event
    at all, which -- until the collector's LogQL filter is widened -- is a
    statement about the query rather than about the cluster, since the
    filter selects only the scheduler's stage messages. Only ``collected``
    carries counts, and in every other state they are null: a guard census
    nobody collected must never be reported as zero refusals.
    """
    guard = census.guard
    if census.status == 'not requested':
        state = 'no_census'
    elif not census.available:
        state = 'census_unavailable'
    elif not guard.observed:
        state = 'not_collected'
    else:
        state = 'collected'

    record = collections.OrderedDict()
    record['state'] = state
    if state != 'collected':
        record['denials'] = None
        record['claims'] = None
        record['forced_writes'] = None
        return record

    record['denials'] = guard.denials
    record['unenforced'] = guard.unenforced
    record['malformed'] = guard.malformed
    record['empty_dimensions'] = guard.empty_dimensions
    record['nothing_exceeded'] = guard.nothing_exceeded
    record['stages'] = collections.OrderedDict(sorted(guard.stages.items()))
    record['exceeded'] = collections.OrderedDict(sorted(guard.exceeded.items()))
    record['sole_exceedance'] = collections.OrderedDict(
        sorted(guard.sole_exceedance.items()))
    record['stage_dimensions'] = collections.OrderedDict(
        (stage, collections.OrderedDict(sorted(names.items())))
        for stage, names in sorted(guard.stage_dimensions.items()))
    record['demand_measured_alone'] = guard.demand_measured_alone
    record['demand_estimate_tipped'] = guard.demand_estimate_tipped
    record['demand_unsplit'] = guard.demand_unsplit
    # Recorded where the event reported one and absent where it did not. A
    # dimension with no shortfall field is a build predating it, not a
    # shortfall of zero, and G3 keeps the definition server side so that two
    # consumers cannot disagree about its sign.
    record['shortfalls'] = collections.OrderedDict(sorted(guard.shortfalls.items()))
    record['unrecognised_stages'] = guard.unrecognised_stages
    record['unrecognised_dimensions'] = guard.unrecognised_dimensions

    # An admitted placement, never a refusal: a claim ceiling refuses a
    # scheduled create, so an exceedance is an unguarded ground-truth write.
    record['claims'] = guard.claims
    record['claim_malformed'] = guard.claim_malformed
    record['claim_namespaces'] = collections.OrderedDict(
        guard.claim_namespaces.most_common())
    record['claim_exceeded'] = collections.OrderedDict(
        sorted(guard.claim_exceeded.items()))
    record['claim_shortfalls'] = collections.OrderedDict(
        sorted(guard.claim_shortfalls.items()))

    # A recorded write, never a refusal: the ground-truth writers
    # force a denied placement through because a guard cannot refuse
    # where a domain already is.
    record['forced_writes'] = guard.forced_writes
    record['forced_write_malformed'] = guard.forced_write_malformed
    record['forced_write_stages'] = collections.OrderedDict(
        sorted(guard.forced_write_stages.items()))
    record['forced_write_exceeded'] = collections.OrderedDict(
        sorted(guard.forced_write_exceeded.items()))
    return record


def waits_record(waits):
    """What the capacity-wait trace says, or an honest account of why not.

    Every count is null unless the trace was actually read, for the
    same reason census_record() nulls everything for a census which was
    never collected: --waits not given, and a --waits file which is absent
    or empty, must never print as "0 seconds waited". That reading would
    say the wrapper found nothing to wait out, when in fact nothing was
    looked at.

    A file which was read and holds no records because the run genuinely never
    waited is a real zero and is reported as one. A file whose every line was
    malformed is not: nothing can be said about whether the suite waited.
    print_waits() has always said so in prose, but the record is what the
    headroom gate reads, and 'available: true, count: 0' is indistinguishable
    from a clean run to a reader which cannot read prose. So that case gets its
    own state, and its counts are nulled exactly as an unread file's are.
    """
    record = collections.OrderedDict()
    record['state'] = waits.status
    if waits.available and waits.malformed_lines and not waits.records:
        record['state'] = 'unparseable'
        record['available'] = False
        record['detail'] = (
            'every one of the %d %s in the file was malformed'
            % (waits.malformed_lines,
               plural(waits.malformed_lines, 'line')))
        record['path'] = waits.path
        record['malformed_lines'] = waits.malformed_lines
        for key in ('count', 'seconds_waited_total', 'informed_waits',
                    'degraded_waits', 'other_mode_waits',
                    'longest_wait_seconds', 'longest_wait_test'):
            record[key] = None
        return record
    record['available'] = waits.available
    record['detail'] = waits.detail
    record['path'] = waits.path
    if not waits.available:
        for key in ('count', 'malformed_lines', 'seconds_waited_total',
                    'informed_waits', 'degraded_waits', 'other_mode_waits',
                    'longest_wait_seconds', 'longest_wait_test'):
            record[key] = None
        return record

    record['malformed_lines'] = waits.malformed_lines
    record['count'] = len(waits.records)

    total_seconds = 0.0
    informed = 0
    degraded = 0
    other_mode = 0
    longest_seconds = None
    longest_test = None
    for wait in waits.records:
        seconds = numeric(wait.get('seconds_waited')) or 0.0
        total_seconds += seconds

        mode = wait.get('mode')
        if mode == 'informed':
            informed += 1
        elif mode == 'degraded':
            degraded += 1
        else:
            other_mode += 1

        if longest_seconds is None or seconds > longest_seconds:
            longest_seconds = seconds
            longest_test = wait.get('test_id')

    record['seconds_waited_total'] = total_seconds if waits.records else None
    record['informed_waits'] = informed
    record['degraded_waits'] = degraded
    record['other_mode_waits'] = other_mode
    record['longest_wait_seconds'] = longest_seconds
    record['longest_wait_test'] = longest_test
    return record


def verdict_record(record):
    """The band verdict, and the numbers it was reached from.

    Every figure here is taken from the blocks already built above rather
    than recomputed, so the verdict cannot disagree with the table a reader
    checks it against.

    ``refusal_warning`` is deliberately tri-state. Any capacity-stage refusal
    is a warning on its own, independent of the ratio -- but a census which
    could not say there were none reads null rather than False. There are two
    ways it cannot say. The obvious one is a census that was never read. The
    other is a census read successfully which found not one scheduler stage
    event, which looks like a quiet cluster and is not: every job this runs
    in deploys a cluster and schedules instances, so the scheduler cannot
    have been silent.

    The test is ``stage_events`` rather than ``records`` because the two
    instrument failures it catches part company there. A shipping path which
    stopped leaves no lines at all. Message forms the LogQL filter no longer
    names leave whatever else the query selects -- the capacity guard's own
    events, say -- counted in ``records`` while no stage is tallied, and
    ``capacity_shortage_drops`` is computed from the stage tallies alone, so
    keying on ``records`` would read that second failure as a clean run.
    ``print_census`` already calls the same state suspicious, and the two
    must not disagree.

    Records banked before RECORD_VERSION 4 carry False here for a census
    which was read and matched no stage event, because this read
    ``records`` instead. Nothing re-derives those, so an analysis pooling
    across that boundary must compute the warning from ``census.records``
    and ``census.stage_events`` -- both present in every version -- rather
    than from the stored flag.

    The per-node maximum is judged against PER_NODE_BAND_UPPER. 0.85 is the
    cleanest separation in the baseline dataset, but the statistic is also
    saturated at its ceiling in a large fraction of passing job-runs -- see
    PER_NODE_BAND_UPPER's own comment -- so ``per_node_band`` is published
    information, read against the lower tail rather than as a per-run
    alarm, and it never gates.
    """
    ratio = record['cluster']['committed_cpu']['p90_fraction']
    withheld = gate_withheld_reasons(record)
    if ratio is None:
        band = None
    elif ratio < BAND_LOWER:
        band = 'OVERSIZED'
    elif ratio > BAND_UPPER:
        band = 'OVERSUBSCRIBED'
    else:
        band = 'WITHIN BAND'

    census = record['census']
    shortage = census['capacity_shortage_drops']
    if census['state'] == 'read' and not census['stage_events']:
        shortage = None
    per_node_max = record['per_node_max_cpu_fraction']
    per_node_p90 = per_node_max['p90']
    if per_node_p90 is None:
        per_node_band = None
    elif per_node_p90 > PER_NODE_BAND_UPPER:
        per_node_band = 'ABOVE BAND'
    else:
        per_node_band = 'WITHIN BAND'
    return collections.OrderedDict([
        ('p90_cpu_fraction', ratio),
        ('band', band),
        ('band_lower', BAND_LOWER),
        ('band_upper', BAND_UPPER),
        ('refusal_warning', None if shortage is None else bool(shortage)),
        ('per_node_max_p90_fraction', per_node_max['p90']),
        ('per_node_max_peak_fraction', per_node_max['peak']),
        ('per_node_band', per_node_band),
        ('per_node_band_upper', PER_NODE_BAND_UPPER),
        ('gates', band == 'OVERSUBSCRIBED' and not withheld),
        ('gate_withheld', withheld),
    ])


def gate_withheld_reasons(record):
    """Why this series cannot support a band violation, or [] if it can.

    Computed for every record rather than only an OVERSUBSCRIBED one, so a
    harvest can see how often the gate would have been withheld without
    waiting for a violation to find out. Each reason is a fact the report
    already prints elsewhere; this only decides that it disqualifies the
    series from gating. The warm-up prefix does not: a capacity table which
    is merely not populated yet is issue 4087's healthy reading, and every
    cluster job opens with one.
    """
    series = record['series']
    reasons = []
    counted = record['cluster']['committed_cpu']['n_fraction']
    if counted < BAND_GATE_MIN_SAMPLES:
        reasons.append(
            'only %d %s produced a cluster CPU fraction, fewer than the %d '
            'a band violation may rest on'
            % (counted, plural(counted, 'sample'), BAND_GATE_MIN_SAMPLES))
    degraded = series['capacity_degraded_samples']
    if degraded:
        reasons.append(
            'the capacity read reported failing on %d %s'
            % (degraded, plural(degraded, 'sample')))
    # Sample.capacity_degraded is tri-state, and None -- a probe built before
    # the flag existed -- cannot say whether its read was failing. The only
    # route to one here is a partial rollback of shakenfist/actions, which is
    # reached at @main, and a series which cannot say is not one to fail a job
    # on.
    absent = series['capacity_degraded_absent_samples']
    if absent:
        reasons.append(
            '%d %s no capacity_degraded flag, so could not say whether '
            'the capacity read was failing'
            % (absent, 'sample carried' if absent == 1
               else 'samples carried'))
    late = (series['ledger_unreadable_samples']
            - series['ledger_unreadable_prefix_samples'])
    if late:
        reasons.append(
            '%d %s unreadable after the warm-up prefix'
            % (late, 'sample was' if late == 1 else 'samples were'))
    return reasons


def build_summary_record(series, census, label=None):
    """Assemble the record from an already-parsed series and census.

    Separate from summary_record() below so that a caller which already
    holds the parsed objects -- a test, or a consumer reading a series from
    somewhere other than a file -- does not have to write them back out to
    disk to summarise them.
    """
    record = collections.OrderedDict()
    record['record_version'] = RECORD_VERSION
    record['label'] = label
    record['series'] = series_record(series)
    record['capacity_coverage'] = capacity_coverage_record(series)
    record['ledger_provenance'] = ledger_provenance_record(series)
    record['cluster'] = cluster_record(series)
    record['per_node'] = per_node_record(series)
    maxima = per_node_max_cpu_fractions(series)
    record['per_node_max_cpu_fraction'] = collections.OrderedDict([
        ('n', len(maxima)),
        ('p90', percentile(maxima, 0.9)),
        ('peak', max(maxima) if maxima else None),
    ])
    record['absences'] = absence_record(series)
    record['census'] = census_record(census)
    record['guard'] = guard_record(census)
    record['verdict'] = verdict_record(record)
    return record


def summary_record(series, census=None, label=None,
                   census_limit=DEFAULT_CENSUS_LIMIT):
    """Summarise one job's headroom series and refusal census as a plain dict.

    ``series`` and ``census`` are paths, exactly as the four command line
    arguments of the same names are, so that the harvest can point
    this at two files it has just unpacked from a bundle and get back the
    same record --json would have written. ``census`` may be None, which is
    recorded as a census nobody collected rather than as one which found
    nothing.

    Everything is read once. The printed report is rendered from the record
    this returns, so nothing downstream re-reads either file.
    """
    return build_summary_record(
        read_series(series), read_census(census, limit=census_limit), label)


def write_record(record, path):
    """Write the record as one JSON object, or say why it could not be.

    Never raises. Nothing this instrument does may fail the job it
    is measuring, and that has to hold for the output file as much as for
    the input: a full disk, a directory which does not exist, or a value
    which will not serialise is a warning on stdout and an exit code of
    zero. The printed report has already been rendered by the time this
    runs, so a failure here costs the reader nothing they can see.
    """
    try:
        with open(path, 'w') as f:
            json.dump(record, f, indent=2)
            f.write('\n')
    except (OSError, TypeError, ValueError) as e:
        print('WARNING: the summary record could not be written to %s: %s'
              % (path, e))
        print('The report above is unaffected, and this is not an error: an')
        print('instrument which can fail the job it measures changes what it')
        print('is measuring.')


def plural(count, singular, plural_form=None):
    return singular if count == 1 else (plural_form or singular + 's')


def fmt(value, places=1):
    if value is None:
        return '-'
    return '%.*f' % (places, value)


def fmt_fraction(value):
    if value is None:
        return '-'
    return '%.3f' % value


def fmt_ledger_range(low, high):
    """Render a ledger which may have moved during the run.

    A ledger which changed mid-run is worth seeing rather than averaging: the
    reconciler rewriting a capacity row is exactly the kind of event the
    unexplained 12-versus-10 ledger discrepancy might turn out to be made of.
    The record carries the two bounds; this renders them as one figure when
    they agree and as a range when they do not.
    """
    if low is None:
        return '-'
    if low == high:
        return fmt(low)
    return '%s-%s' % (fmt(low), fmt(high))


def fmt_time(value):
    if value is None:
        return 'unknown'
    try:
        stamp = datetime.datetime.fromtimestamp(value, datetime.timezone.utc)
    except (ValueError, OSError, OverflowError):
        return 'unreadable (%r)' % value
    return stamp.strftime('%Y-%m-%d %H:%M:%SZ')


def print_heading(title):
    print()
    print(title)
    print('-' * len(title))


def print_table(headings, rows, indent='  '):
    """Print a table, first column left aligned and the rest right aligned."""
    if not rows:
        print(indent + '(nothing to report)')
        return
    widths = [len(h) for h in headings]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    header = [headings[0].ljust(widths[0])]
    header.extend(h.rjust(widths[i]) for i, h in enumerate(headings) if i > 0)
    print(indent + ' '.join(header).rstrip())
    for row in rows:
        line = [row[0].ljust(widths[0])]
        line.extend(cell.rjust(widths[i]) for i, cell in enumerate(row) if i > 0)
        print(indent + ' '.join(line).rstrip())


def print_series_summary(record):
    series = record['series']
    print_heading('Series')
    if series['read_error']:
        print('  The series file could not be read: %s' % series['read_error'])
        print('  There is no headroom data for this run. This is not the same')
        print('  as a run which used no resources.')
        return

    print('  File:              %s' % series['path'])
    print('  Samples:           %d usable, %d failed (an "error" record), '
          '%d unparseable %s'
          % (series['samples_usable'], series['samples_failed'],
             series['unparseable_lines'],
             plural(series['unparseable_lines'], 'line')))
    if series['unrecognised_lines']:
        print('  Unrecognised:      %d JSON objects carrying neither '
              '"resources" nor "error"' % series['unrecognised_lines'])
    if series['window_start'] is not None:
        print('  Window:            %s to %s (%.0f seconds)'
              % (fmt_time(series['window_start']),
                 fmt_time(series['window_end']), series['window_seconds']))
    else:
        print('  Window:            unknown (no usable timestamps)')

    if series['unparseable_lines']:
        print('  A line which does not parse is normally the last one: the')
        print('  poller is killed mid-write when a job is cancelled.')

    if series['samples_failed']:
        print('  Failed samples, by error text:')
        for text, count in list(series['failed_sample_reasons'].items())[:5]:
            print('    %4d  %s' % (count, text[:90]))

    unreadable = series['ledger_unreadable_samples']
    if unreadable:
        print('  LEDGER UNREADABLE: %d of %d samples had '
              'cpu_committed_row_present false'
              % (unreadable, series['samples_usable']))
        print('    for every node at once. The capacity read returns an empty')
        print('    map for an unreadable table and for an empty one alike, so')
        print('    it means no counter was visible at all.')
        print('    That is NOT that the cluster was idle.')
        print('    Those samples are excluded from the committed CPU figures')
        print('    below. Memory is unaffected: it comes from node metrics.')

        # Which of the two readings it was. Absent on a bundle built
        # before the capacity_degraded flag existed, and said so rather
        # than guessed.
        degraded = series.get('capacity_degraded_samples')
        absent = series.get('capacity_degraded_absent_samples')
        prefix = series.get('ledger_unreadable_prefix_samples')
        span = series.get('ledger_unreadable_prefix_seconds')
        if absent:
            print('    %d %s predate the capacity_degraded flag, so which of'
                  % (absent, plural(absent, 'sample')))
            print('    the two this was cannot be said from this bundle.')
        elif degraded:
            print('    THE CAPACITY READ WAS FAILING: %d %s reported'
                  % (degraded, plural(degraded, 'sample')))
            print('    capacity_degraded. That is a fault, not a warm-up.')
        elif degraded == 0:
            print('    The capacity read reported healthy throughout, so this')
            print('    was an empty table rather than a failed read.')
        if prefix:
            print('    The prefix the series opens with is %d %s long%s'
                  % (prefix, plural(prefix, 'sample'),
                     '' if span is None else ', spanning %.0f seconds' % span))
            if prefix == unreadable:
                print('    and nothing after it was unreadable (issue 4087).')
            else:
                later = unreadable - prefix
                print('    but that is not all of them: %d more %s unreadable,'
                      % (later, 'is' if later == 1 else 'are'))
                print('    which a warm-up would not be (issue 4087).')


def print_capacity_coverage(record):
    """Time-to-first-capacity-row.

    The offset from the first sample to the first sample in which every
    hypervisor in its roster carries a scheduler_node_capacity row -- the
    window during which at least one hypervisor was admitting placements
    unguarded. Printed only; nothing in this tool gates on it,
    because an instrument may not fail the job it measures.
    """
    coverage = record['capacity_coverage']
    print_heading('Time to first full capacity-row coverage')
    if coverage['window_start'] is None:
        print('  No usable samples, so there is nothing to measure.')
        return
    if not coverage['achieved']:
        if not coverage['flag_present']:
            print('  NOT MEASURABLE: no sample in this series carried')
            print('  cpu_committed_row_present at all, so this bundle')
            print('  predates the flag. Coverage here is unknown, not never')
            print('  achieved -- do not read it as a regression.')
            return
        print('  NEVER OBSERVED: no sample in this series had every')
        print('  hypervisor in its roster carrying a scheduler_node_capacity')
        print('  row. Reported as absent rather than as zero -- a zero here')
        print('  would read as an instant window, which is exactly backwards.')
        return
    print('  %s seconds after the first sample (at %s): every hypervisor in'
          % (fmt(coverage['seconds'], 0), fmt_time(coverage['window_start'])))
    print('  the roster had a scheduler_node_capacity row by %s.'
          % fmt_time(coverage['covered_at']))
    print('  Until then at least one hypervisor was admitting placements')
    print('  unguarded: every placement onto it failed open because the')
    print('  capacity reconciler had not sized it yet.')


def print_ledger_provenance(record):
    provenance = record['ledger_provenance']
    from_row = provenance['node_samples_with_row']
    fallback = provenance['node_samples_fallback']
    fallback_unreadable = provenance['node_samples_fallback_unreadable']
    missing = provenance['node_samples_without_ledger']
    total = provenance['node_samples_total']
    sole = record['series']['sole_node_without_row_samples']

    print_heading('Ledger provenance')
    print('  Node-samples with a capacity row (cpu_limit):     %d' % from_row)
    print('  Node-samples which fell back to cpu_hard_max:     %d' % fallback)
    print('  Fallbacks inside ledger-unreadable samples:       %d'
          % fallback_unreadable)
    print('  Node-samples with no CPU ledger at all:           %d' % missing)
    if fallback_unreadable:
        print('  The third figure is a failed capacity read, not evidence about')
        print('  the two ledgers. Those samples are already excluded from the')
        print('  headroom figures, so a ledger comparison should read the')
        print('  second line alone.')
    if sole:
        print('  %d %s had one visible node and no capacity row for it. That is'
              % (sole, plural(sole, 'sample')))
        print('  a per-node fact on a single-hypervisor topology, not a failed')
        print('  read, so those samples are kept.')
    if not total:
        print('  No node-samples at all, so nothing to say about the ledger.')
        return
    if fallback == total:
        print('  EVERY node-sample fell back. No capacity row was ever visible,')
        print('  so this run cannot speak to the difference between the two')
        print('  ledgers at all -- but that it saw no row is itself a finding')
        print('  to carry forward.')
    elif fallback:
        print('  A mixed run: some node-samples saw a capacity row and some did')
        print('  not, so the two ledgers can be compared directly here.')


def print_cluster_table(record):
    cluster = record['cluster']
    print_heading('Cluster-wide headroom')
    rows = []
    for heading, key in (('committed vCPU', 'committed_cpu'),
                         ('committed memory (MB)', 'committed_memory_mb')):
        block = cluster[key]
        rows.append([
            heading,
            str(block['n']),
            fmt(block['p90']),
            fmt(block['peak']),
            fmt_ledger_range(block['ledger_min'], block['ledger_max']),
            fmt_fraction(block['p90_fraction']),
            fmt_fraction(block['peak_fraction']),
        ])
    print_table(
        ['', 'n', 'p90', 'peak', 'ledger', 'p90 frac', 'peak frac'], rows)
    print('  Fractions are computed per sample and then percentiled, so each')
    print('  one is a ratio something actually stood at. Both sides of the CPU')
    print('  fraction are summed over the nodes which have a ledger, so it')
    print('  cannot exceed 1.0 because a node was missing one.')
    unledgered = cluster['nodes_without_cpu_ledger']
    if unledgered:
        print('  %d %s committed vCPU but no ledger, so %s excluded from the'
              % (len(unledgered),
                 plural(len(unledgered), 'node has', 'nodes have'),
                 plural(len(unledgered), 'it is', 'they are')))
        print('  CPU fraction while still counting in the committed column:')
        for node in unledgered:
            print('    %s' % node)


def print_per_node_tables(record):
    """The per-node tables, in the node order the record carries.

    This is the section the per-node bound was argued from: a cluster-wide
    fraction inside the band, above one node's row reading 1.000 for the
    whole run.
    """
    cpu_rows = []
    memory_rows = []
    for node, blocks in record['per_node'].items():
        for key, rows in (('committed_cpu', cpu_rows),
                          ('committed_memory_mb', memory_rows)):
            block = blocks[key]
            if not block['n']:
                continue
            rows.append([
                node,
                str(block['n']),
                fmt(block['p90']),
                fmt(block['peak']),
                fmt_ledger_range(block['ledger_min'], block['ledger_max']),
                fmt_fraction(block['p90_fraction']),
                fmt_fraction(block['peak_fraction']),
            ])

    headings = ['node', 'n', 'p90', 'peak', 'ledger', 'p90 frac', 'peak frac']
    print_heading('Committed vCPU, per node')
    print_table(headings, cpu_rows)
    print_heading('Committed memory (MB), per node')
    print_table(headings, memory_rows)
    no_memory_ledger = record['ledger_provenance'][
        'node_samples_without_memory_ledger']
    if no_memory_ledger:
        print('  %d node-%s published neither ram_limit_mb nor ram_max and so'
              % (no_memory_ledger, plural(no_memory_ledger, 'sample')))
        print('  have no memory ledger. They are counted here and divided by')
        print('  nowhere.')
    memory_fallback = record['ledger_provenance']['node_samples_memory_fallback']
    if memory_fallback:
        print('  %d node-%s had no ram_limit_mb and %s divided by ram_max,'
              % (memory_fallback, plural(memory_fallback, 'sample'),
                 'was' if memory_fallback == 1 else 'were'))
        print('  which is the same ceiling without the node reservation taken')
        print('  off, so those fractions read slightly low.')


def print_absences(record):
    absences = record['absences']
    print_heading('Nodes absent from per_node')
    classifications = absences['classifications']
    if not classifications:
        print('  Every node in every roster appeared in that sample per_node.')
    else:
        rows = []
        for classification, entry in classifications.items():
            nodes = entry['nodes']
            shown = ', '.join(nodes[:3])
            if len(nodes) > 3:
                shown += ', ... (%d nodes)' % len(nodes)
            rows.append([classification, str(entry['node_samples']), shown])
        print_table(['classification', 'node-samples', 'nodes'], rows)
        print('  summarize_resources() omits a node which is not a hypervisor,')
        print('  whose metrics are over 120s old, or whose queue is over')
        print('  UNREASONABLE_QUEUE_LENGTH, and never says which. Only the')
        print('  first is answerable from the roster, so the rest are reported')
        print('  as unexplained rather than dropped.')

    if absences['samples']:
        print('  Nodes visible in per_node: %d at fewest, %d at most, across '
              '%d samples.' % (absences['nodes_visible_min'],
                               absences['nodes_visible_max'],
                               absences['samples']))
        print('  That is what the samples could see, which is not the same as')
        print('  how many hypervisors the cluster had.')


def print_census(record):
    census = record['census']
    print_heading('Refusal census')
    if census['state'] == 'not requested':
        print('  NO CENSUS WAS SUPPLIED (--census was not given).')
        print('  This is not "no refusals": nothing was looked at. A run whose')
        print('  refusals were never collected and a run which refused nothing')
        print('  are different findings, and this is the first.')
        return
    if not census['available']:
        print('  NO CENSUS IS AVAILABLE: %s (%s)'
              % (census['state'], census['detail']))
        print('  File: %s' % census['path'])
        print('  Read this as "unknown", never as zero refusals. The census')
        print('  depends on the log shipping path being healthy, so a')
        print('  broken shipper looks exactly like a cluster with room to')
        print('  spare unless the difference is said out loud.')
        return

    print('  File:              %s' % census['path'])
    print('  Log records read:  %d (%d were schedule stage events, '
          '%d were capacity guard events, %d %s unparseable)'
          % (census['records'], census['stage_events'], census['guard_events'],
             census['unparseable_lines'],
             plural(census['unparseable_lines'], 'line')))
    if census['truncated']:
        print('  CENSUS MAY BE TRUNCATED: the query returned %d entries and was'
              % census['records'])
        print('  allowed %d. Loki gives no signal that it cut a response short,'
              % census['limit'])
        print('  so treat every count below as a LOWER BOUND. An undercounted')
        print('  census reads as a cluster with room, which is backwards.')

    stages = census['stages']
    if not stages:
        print('  No schedule stage events at all. Either nothing was scheduled')
        print('  in the census window, or the query did not match. Both are')
        print('  worth checking before reading this as an idle cluster.')
        return

    rows = []
    for stage, tally in sorted(stages.items(),
                               key=lambda kv: (-kv[1]['dropped'], kv[0])):
        note = CAPACITY_STAGE_NOTES.get(stage)
        if note is None:
            note = 'not a stage this report knows; counted anyway'
        rows.append([
            stage, str(tally['events']), str(tally['aborts']),
            str(tally['dropped']), note])
    print_table(['stage', 'events', 'aborts', 'dropped', 'kind'], rows)
    print('  Tallied by the stage string observed in the events, never by a')
    print('  list held here, so a stage added or renamed in the')
    print('  scheduler still appears above.')

    missing = [name for name in CAPACITY_STAGE_NOTES if name not in stages]
    if missing:
        print('  Capacity stages not observed at all in this census: %s'
              % ', '.join(missing))

    print()
    print('  Drop reasons, by stage:')
    for stage, tally in sorted(stages.items(), key=lambda kv: kv[0]):
        if not tally['reasons']:
            continue
        print('    %s:' % stage)
        for reason, count in tally['reasons'].items():
            flag = ''
            if reason == MISSING_DATA_REASON:
                flag = '   <-- MISSING DATA, not a shortage'
            print('      %5d  %s%s' % (count, reason, flag))

    missing_data = census['missing_data_drops']
    if missing_data:
        print()
        print('  %d %s carried the reason %r.'
              % (missing_data, plural(missing_data, 'drop'), MISSING_DATA_REASON))
        print('  That is a node whose metrics row had no memory_max, which is')
        print('  missing data rather than a shortage of memory, and it is')
        print('  excluded from every shortage count in this report. Counting it')
        print('  would read a stale metrics row as evidence the cloud is small.')


def print_guard_census(record):
    """The capacity guard's refusals, under their own heading.

    Deliberately a separate section from the stage census above rather
    than more rows in it. The stage census is about candidate nodes being
    dropped from a list; this is about the ledger refusing the write for
    the node which survived that list. A run can have none of the first
    and a hundred of the second, and that run is exactly the one this
    section exists to make visible.
    """
    census = record['census']
    guard = record['guard']
    print_heading('Capacity guard census')
    if guard['state'] == 'no_census':
        print('  NO CENSUS WAS SUPPLIED (--census was not given), so nothing is')
        print('  known about what the capacity guard did. Not zero refusals.')
        return
    if guard['state'] == 'census_unavailable':
        print('  NO CENSUS IS AVAILABLE: %s (%s)'
              % (census['state'], census['detail']))
        print('  Read as "unknown", never as zero guard refusals.')
        return

    if guard['state'] == 'not_collected':
        print('  NO CAPACITY GUARD EVENTS IN THIS CENSUS.')
        print('  Read that as a fact about the query before reading it as a')
        print('  fact about the cluster: the census is collected with a LogQL')
        print('  filter, and if that filter selects only the scheduler stage')
        print('  messages then a guard which refused every candidate leaves')
        print('  nothing here to count. The filter must also match')
        print('  %r,' % GUARD_DENIED_MESSAGE)
        print('  %r' % CLAIM_OVER_LIMIT_MESSAGE)
        print('  and %r' % FORCED_WRITE_MESSAGE)
        print('  for this section to mean anything at all.')
        if census['stage_events']:
            print('  This census DID carry %d schedule stage %s, so the log'
                  % (census['stage_events'],
                     plural(census['stage_events'], 'event')))
            print('  shipping path was healthy and the filter is the difference.')
        return

    print('  Placements refused by the guard: %d' % guard['denials'])
    if guard['unenforced']:
        print('  %d of those had enforce=false: a ground-truth writer (the'
              % guard['unenforced'])
        print('  cleaner, or startup reconciliation) recording where a domain')
        print('  already is. Those refuse nothing a user asked for.')
    if guard['malformed']:
        print('  %d %s carried no usable dimensions list and %s counted here'
              % (guard['malformed'], plural(guard['malformed'], 'event'),
                 plural(guard['malformed'], 'is', 'are')))
        print('  but explain nothing. That is an event shape this tool does')
        print('  not understand, not a cluster fact.')
    if guard['empty_dimensions']:
        print('  %d %s carried a readable but EMPTY dimensions list, which is'
              % (guard['empty_dimensions'],
                 plural(guard['empty_dimensions'], 'event')))
        print('  a guard which refused without saying against what. Counted')
        print('  apart from the malformed events above, whose shape this tool')
        print('  could not read at all.')

    if guard['stages']:
        rows = []
        for stage, count in sorted(guard['stages'].items(),
                                   key=lambda kv: (-kv[1], kv[0])):
            if stage == UNKNOWN_STAGE:
                note = 'the event carried no failing_stage'
            else:
                note = GUARD_STAGE_NOTES.get(
                    stage, 'not a stage this report knows; counted anyway')
            rows.append([stage, str(count), note])
        print()
        print('  Refusals by failing stage:')
        print_table(['stage', 'refusals', 'what it guards'], rows, indent='    ')

    if guard['exceeded'] or guard['nothing_exceeded']:
        rows = []
        for dimension, count in sorted(guard['exceeded'].items(),
                                       key=lambda kv: (-kv[1], kv[0])):
            if dimension == UNKNOWN_DIMENSION:
                note = 'the event named no dimension'
            else:
                note = GUARD_DIMENSION_NOTES.get(
                    dimension,
                    'not a dimension this report knows; counted anyway')
            rows.append([dimension, str(count),
                         str(guard['sole_exceedance'].get(dimension, 0)), note])
        if guard['nothing_exceeded']:
            rows.append([NO_DIMENSIONS, str(guard['nothing_exceeded']), '0',
                         'the guard refused and marked nothing exceeded'])
        print()
        print('  Refusals by exceeded dimension. A refusal exceeding two')
        print('  dimensions is counted once under each, so the column sums to')
        print('  more than the refusal count; "alone" is the subset where that')
        print('  dimension was the only one exceeded.')
        print_table(['dimension', 'refusals', 'alone', 'what it is'], rows,
                    indent='    ')

    if len(guard['stages']) > 1:
        print()
        print('  Exceeded dimensions by stage:')
        for stage in sorted(guard['stage_dimensions']):
            names = guard['stage_dimensions'][stage]
            print('    %s: %s' % (stage, ', '.join(
                '%s x%d' % (name, count)
                for name, count in sorted(names.items(),
                                          key=lambda kv: (-kv[1], kv[0])))))

    demand_total = (guard['demand_measured_alone']
                    + guard['demand_estimate_tipped'] + guard['demand_unsplit'])
    if demand_total:
        print()
        print('  Of the %d %s exceeding the demand dimension:'
              % (demand_total, plural(demand_total, 'refusal')))
        print('    %5d  measured CPU load alone was already over the limit'
              % guard['demand_measured_alone'])
        print('    %5d  the feedforward demand estimate carried it over'
              % guard['demand_estimate_tipped'])
        if guard['demand_unsplit']:
            print('    %5d  no cpu_load_1 / expected_demand split recorded'
                  % guard['demand_unsplit'])
        print('  Demand is not an allocation, so a refusal here is a rate')
        print('  prediction rather than a cloud which ran out of room, and the')
        print('  second line is an estimator finding rather than a sizing one.')

    if guard['shortfalls']:
        print()
        print('  Worst shortfall seen per dimension among these REFUSALS, as')
        print('  the event reported it. The server computes it where the guard')
        print('  made the comparison, floored at zero, so nothing here')
        print('  recomputes it and no two readers can disagree about its sign:')
        for dimension in sorted(guard['shortfalls']):
            print('    %-12s %s'
                  % (dimension, fmt(guard['shortfalls'][dimension], 3)))
    elif guard['denials']:
        print()
        print('  No refused dimension carried a shortfall field. That is a')
        print('  series written by a build predating it, not a shortfall of')
        print('  zero; the three numbers it is derived from are in the events.')

    for unrecognised, what in ((guard['unrecognised_stages'], 'stage'),
                               (guard['unrecognised_dimensions'], 'dimension')):
        if unrecognised:
            print()
            print('  Counted but unrecognised %s: %s'
                  % (plural(len(unrecognised), what),
                     ', '.join(unrecognised)))

    print()
    print('  Forced ground-truth writes past the guard: %d'
          % guard['forced_writes'])
    if guard['forced_writes']:
        print('    These placements were RECORDED after the guard refused')
        print('    them: a cleaner or startup-reconciliation write saying')
        print('    where a libvirt domain already is, which a guard cannot')
        print('    refuse. This is the one event which tells the forced')
        print('    write apart from the never-reconciled window (issue 4087),')
        print('    and it can push a node past its own ledger.')
        if guard['forced_write_stages']:
            print('    Overridden stages: %s' % ', '.join(
                '%s x%d' % (stage, count)
                for stage, count in sorted(
                    guard['forced_write_stages'].items(),
                    key=lambda kv: (-kv[1], kv[0]))))
        if guard['forced_write_exceeded']:
            print('    Exceeded dimensions: %s' % ', '.join(
                '%s x%d' % (name, count)
                for name, count in sorted(
                    guard['forced_write_exceeded'].items(),
                    key=lambda kv: (-kv[1], kv[0]))))
        if guard['forced_write_malformed']:
            print('    %d carried no usable dimensions list.'
                  % guard['forced_write_malformed'])

    print()
    print('  Claim exceedances (ADMITTED, never refused): %d' % guard['claims'])
    if not guard['claims']:
        print('    No placement drew a namespace past a capacity claim, or no')
        print('    namespace in this cluster has one.')
        return
    print('    These placements SUCCEEDED. A claim ceiling refuses a')
    print('    scheduled create, so what landed here is an unguarded')
    print('    ground-truth write -- a guard cannot refuse a domain which')
    print('    already exists. It is the signal a declared footprint needs')
    print('    revising, and it is never added to the refusal count above.')
    if guard['claim_malformed']:
        print('    %d carried no usable claim_dimensions list.'
              % guard['claim_malformed'])
    rows = [[namespace, str(count)]
            for namespace, count in guard['claim_namespaces'].items()]
    print_table(['namespace', 'admitted over claim'], rows, indent='    ')
    if guard['claim_exceeded']:
        print('    Claim dimensions exceeded: %s' % ', '.join(
            '%s x%d' % (name, count)
            for name, count in sorted(guard['claim_exceeded'].items(),
                                      key=lambda kv: (-kv[1], kv[0]))))
    if guard['claim_shortfalls']:
        print('    Worst amount over the claim, per dimension, as the event')
        print('    reported it. This is how far past a declared footprint a')
        print('    namespace went on an ADMITTED placement, and it is not the')
        print('    refusal shortfall above:')
        for dimension in sorted(guard['claim_shortfalls']):
            print('      %-12s %s'
                  % (dimension, fmt(guard['claim_shortfalls'][dimension], 3)))


def print_waits(waits):
    """The capacity-wait trace, under its own heading.

    The CI suite's create_instance() wrapper waits out a transient 507 rather
    than failing the test on it, and records each wait to
    /srv/ci/traces/instance-waits.jsonl. This is a summary of that file
    (``waits_record()``'s output), read the same way the series and census are:
    an absent or empty file says so and prints no figures, never a zero,
    because "the wrapper never ran here" and "the wrapper ran and never had to
    wait" are different findings.

    Deliberately not folded into the main summary record: the
    two files are unrelated inputs on unrelated schedules -- the series and
    census cover one job's headroom, the waits file accumulates across
    every stestr worker of the same job -- and this section is optional in
    a way the rest of the report is not.
    """
    print_heading('Capacity waits')
    if waits['state'] == 'not requested':
        print('  NO WAITS FILE WAS SUPPLIED (--waits was not given).')
        print('  This is not "no waits": nothing was looked at. A run whose')
        print('  capacity waits were never collected and a run which never')
        print('  waited are different findings, and this is the first.')
        return
    if not waits['available']:
        print('  NO CAPACITY WAIT DATA IS AVAILABLE: %s (%s)'
              % (waits['state'], waits['detail']))
        print('  File: %s' % waits['path'])
        print('  Read this as "unknown", never as zero waits. An unwritten')
        print('  or empty file -- or one nothing could be parsed out of --')
        print('  looks exactly like a run with perfect headroom unless the')
        print('  difference is said out loud.')
        return

    print('  File:              %s' % waits['path'])
    # Conditional, like the other_mode_waits note below: a healthy run
    # printing "(0 malformed lines skipped)" invites the reader to wonder
    # what went wrong, and every other caveat in this report appears only
    # when it has something to say.
    if waits['malformed_lines']:
        print('  Waits:             %d (%d malformed %s skipped)'
              % (waits['count'], waits['malformed_lines'],
                 plural(waits['malformed_lines'], 'line')))
    else:
        print('  Waits:             %d' % waits['count'])
    print('  Total time waited: %.1fs' % waits['seconds_waited_total'])
    print('  Longest wait:      %.1fs (%s)'
          % (waits['longest_wait_seconds'], waits['longest_wait_test'] or
             '(no test id recorded)'))
    print('  Mode split:        %d informed, %d degraded'
          % (waits['informed_waits'], waits['degraded_waits']))
    if waits['other_mode_waits']:
        print('  %d %s carried a mode this report does not recognise, and '
              'are counted in neither split above.'
              % (waits['other_mode_waits'],
                 plural(waits['other_mode_waits'], 'wait')))


def print_verdict(record):
    census = record['census']
    guard = record['guard']
    verdict = record['verdict']
    print_heading('Band verdict (bounds %.2f / %.2f)'
                  % (BAND_LOWER, BAND_UPPER))
    ratio = verdict['p90_cpu_fraction']
    if ratio is None:
        print('  NO VERDICT: no sample produced a committed-vCPU-over-ledger')
        print('  ratio. With %d samples read and %d of them ledger-unreadable,'
              % (record['series']['samples_usable'],
                 record['series']['ledger_unreadable_samples']))
        print('  there is nothing to compare against the band.')
    else:
        print('  p90 committed vCPU / ledger, cluster wide: %s'
              % fmt_fraction(ratio))
        if verdict['band'] == 'OVERSIZED':
            text = 'OVERSIZED -- below the lower bound of %.2f' % BAND_LOWER
        elif verdict['band'] == 'OVERSUBSCRIBED':
            text = ('OVERSUBSCRIBED -- above the upper bound of %.2f'
                    % BAND_UPPER)
        else:
            text = 'WITHIN BAND'
        print('  Verdict: %s' % text)

    if verdict['gates']:
        print('  This verdict gates: the report returns exit status %d.'
              % BAND_VIOLATION_EXIT)
        print('  Whether that fails this job is decided by the caller\'s')
        print('  headroom_gate input and the CI_HEADROOM_GATE switch.')
    elif verdict['band'] == 'OVERSUBSCRIBED':
        print('  This verdict would gate, but the series cannot support')
        print('  it, so the report returns 0:')
        for reason in verdict['gate_withheld']:
            print('    - %s' % reason)
        print('  An unreadable instrument is not a statement about the cloud.')
    else:
        print('  Only the cluster-wide upper bound gates. Nothing else')
        print('  here can fail a job: the lower bound is information rather')
        print('  than an alarm, and the per-node bound never gates.')

    per_node_p90 = verdict['per_node_max_p90_fraction']
    per_node_upper = verdict['per_node_band_upper']
    print()
    print('  Per-node maximum p90, bound %.2f: %s'
          % (per_node_upper, fmt_fraction(per_node_p90)))
    if verdict['per_node_band'] is None:
        print('  NO VERDICT: no sample produced a per-node committed-vCPU-')
        print('  over-ledger fraction.')
    else:
        print('  Verdict: %s' % verdict['per_node_band'])
    print('  This statistic is saturated: it was measured sitting at its')
    print('  ceiling in a large fraction of passing job-runs, so it is read')
    print('  as what a topology should achieve, not as a per-run alarm the')
    print('  current clouds could pass -- and it never gates.')

    print()
    if verdict['refusal_warning'] is None:
        print('  Refusal warning: UNKNOWN. Any capacity-stage refusal is a')
        print('  warning on its own, independent of the ratio above -- but')
        if census['state'] != 'read':
            print('  no census was read, so that half of the verdict is')
            print('  missing.')
        elif not census['records']:
            print('  this census read not one log line, and a run which')
            print('  deployed a cluster cannot have logged nothing, so the')
            print('  census did not observe rather than observing no refusal.')
        else:
            print('  this census read %d %s and found no scheduler stage'
                  % (census['records'], plural(census['records'], 'line')))
            print('  event among them. A run which deployed a cluster cannot')
            print('  have scheduled nothing, and the lines prove the shipping')
            print('  path is healthy, so the query is what stopped matching:')
            print('  the census did not observe rather than observing no')
            print('  refusal.')
        # Falls through rather than returning. The stage half being
        # unreadable says nothing about the guard half below, and the guard
        # half is the stronger evidence of the two -- a collected guard
        # census with denials in it must not be silenced by a stage filter
        # which stopped matching.
    elif verdict['refusal_warning']:
        shortage = census['capacity_shortage_drops']
        print('  Refusal warning: YES. %d candidate %s at a capacity stage.'
              % (shortage, plural(shortage, 'drop')))
        print('  That is a warning in its own right, whatever the ratio')
        print('  says: a poll every fifteen seconds cannot see a refusal, which')
        print('  begins and ends between samples.')
        print('  That count is close to invariant under node size, so it')
        print('  is not evidence this cloud is too small: expected_demand')
        print('  accumulates cpus x SCHEDULER_DEMAND_PER_VCPU per placement, and')
        print('  the guard admits until whatever bound it is given fills up and')
        print('  then refuses. Doubling a cluster\'s ledger left refusals')
        print('  held at essentially the same rate. Read the count as the')
        print('  earliest sign the demand estimator has drifted, nothing more.')
        if census['disk_bandwidth_drops']:
            print('  %d of them are at sufficient_idle_disk, which is disk'
                  % census['disk_bandwidth_drops'])
            print('  BANDWIDTH -- a rate predicate no amount of extra hardware')
            print('  in the same shape would fix. Do not read those as a case')
            print('  for a bigger cloud.')
    else:
        print('  Refusal warning: no capacity-stage drops in the census window.')
    if census['unclassified_shortage_drops']:
        print('  %d further %s at stages this report does not classify (see the'
              % (census['unclassified_shortage_drops'],
                 plural(census['unclassified_shortage_drops'], 'drop')))
        print('  census table above). They are not counted in the warning')
        print('  either way, because nothing here knows whether they are')
        print('  capacity stages -- a scheduler stage added since this tool')
        print('  was written lands here.')
    # Stated as its own line rather than folded into the warning above,
    # because the two are different evidence: a stage drop is a candidate
    # node removed from a list, a guard refusal is a create which did not
    # happen. A run with zero of the first and many of the second is the
    # #3772 shape, and it is the reading this line exists to prevent.
    if guard['state'] != 'collected':
        print('  Guard refusals: NOT COLLECTED in this census (see the capacity')
        print('  guard section). Unknown, not zero.')
    elif guard['denials']:
        print('  Guard refusals: YES. The ledger refused %d %s, of which %d'
              % (guard['denials'], plural(guard['denials'], 'placement'),
                 guard['denials'] - guard['unenforced']))
        print('  refused something a caller asked for. Whatever the ratio above')
        print('  says, a refused placement is a create which did not happen.')
        sole_demand = guard['sole_exceedance'].get('demand', 0)
        if sole_demand:
            print('  %d of them %s refused on the demand dimension ALONE, with'
                  % (sole_demand, plural(sole_demand, 'was', 'were')))
            print('  every allocated dimension inside its limit. That is not a')
            print('  cloud which ran out of room; see the split above.')
    else:
        print('  Guard refusals: none in the census window.')
    if guard['state'] == 'collected' and guard['claims']:
        print('  %d %s admitted OVER a namespace capacity claim, which only'
              % (guard['claims'], plural(guard['claims'], 'placement was',
                                         'placements were')))
        print('  an unguarded ground-truth write can now be; this is data')
        print('  about the claim\'s size, not a failure, and it is no part')
        print('  of the refusal counts above.')

    if census['truncated']:
        print('  The census may have been truncated, so every count above is a')
        print('  lower bound. Absence of a warning is not evidence of absence.')


def _encode_workflow_command_value(text):
    """Escape a string for use as a GitHub workflow command's value.

    Per the documented encoding: '%' becomes '%25', carriage return
    becomes '%0D' and newline becomes '%0A'. '%' must be encoded first,
    or the '%25'/'%0D'/'%0A' this function writes would themselves be
    re-escaped.
    """
    text = text.replace('%', '%25')
    text = text.replace('\r', '%0D')
    text = text.replace('\n', '%0A')
    return text


def _encode_workflow_command_property(text):
    """Escape a string for use as a workflow command's *property* value.

    A property value sits inside the command's parameter list, where ':'
    ends the properties and ',' separates them, so the documented
    encoding adds '%3A' and '%2C' on top of what an ordinary value needs.
    Every title this tool emits contains a colon ("CI headroom: cluster
    OVERSUBSCRIBED"), which is the case that made this worth having: a
    single colon happens to parse today, but the escaping is the
    contract rather than the observed behaviour.
    """
    text = _encode_workflow_command_value(text)
    text = text.replace(':', '%3A')
    text = text.replace(',', '%2C')
    return text


def band_annotations(record):
    """Return a (title, message) pair for each band violation in record.

    There are four kinds: the cluster-wide p90 fraction above BAND_UPPER
    (OVERSUBSCRIBED) or below BAND_LOWER (OVERSIZED); the per-node
    maximum p90 above PER_NODE_BAND_UPPER; and any capacity-stage
    refusal. Shared by emit_github_annotations() and
    write_github_step_summary() so the annotation stream and the job
    summary cannot say different things about the same run.

    The refusal message is worded as an observation about the demand
    estimator's calibration, never as evidence the cloud is undersized:
    doubling a cluster's ledger left the guard refusing at essentially the same
    rate, because expected_demand accumulates per admitted placement and the
    guard admits until whatever bound it is given fills up, which makes the
    refusal count close to invariant under node size. The per-node message says
    explicitly that the bound never gates: it is saturated at its ceiling on
    plenty of runs that otherwise pass, so it cannot discriminate a bad run
    from a good one at the top of its range.
    """
    verdict = record['verdict']
    label = record['label']
    where = ' (%s)' % label if label else ''
    annotations = []

    if verdict['band'] == 'OVERSUBSCRIBED':
        annotations.append((
            'CI headroom: cluster OVERSUBSCRIBED',
            'Cluster-wide p90 committed-vCPU/ledger fraction is %s, above '
            'the upper bound of %.2f%s.'
            % (fmt_fraction(verdict['p90_cpu_fraction']), BAND_UPPER, where)))
    elif verdict['band'] == 'OVERSIZED':
        annotations.append((
            'CI headroom: cluster OVERSIZED',
            'Cluster-wide p90 committed-vCPU/ledger fraction is %s, below '
            'the lower bound of %.2f%s. Informational for a single run: '
            'the oversized question is read from a window of runs '
            'with tools/ci_headroom_harvest.py, not from one job.'
            % (fmt_fraction(verdict['p90_cpu_fraction']), BAND_LOWER, where)))

    if verdict['per_node_band'] == 'ABOVE BAND':
        annotations.append((
            'CI headroom: per-node maximum above band',
            'Per-node maximum p90 committed-vCPU/ledger fraction is %s, '
            'above the bound of %.2f%s. This bound never gates: it is '
            'saturated at its ceiling on plenty of runs that otherwise '
            'pass, and is read as a statement about what the topology '
            'should achieve, not as a per-run alarm.'
            % (fmt_fraction(verdict['per_node_max_p90_fraction']),
               verdict['per_node_band_upper'], where)))

    if verdict['refusal_warning']:
        shortage = record['census']['capacity_shortage_drops']
        annotations.append((
            'CI headroom: capacity-stage refusals observed',
            '%d capacity-stage %s in this run%s. This is a signal about '
            'the demand estimator\'s calibration, not evidence the cloud '
            'is too small: doubling a cluster\'s ledger left the guard '
            'refusing at essentially the same rate afterwards, '
            'because expected_demand accumulates and the guard admits '
            'until whatever bound it is given fills up.'
            % (shortage, plural(shortage, 'drop'), where)))

    return annotations


def emit_github_annotations(record):
    """Print a '::warning::' workflow command for each band violation.

    GitHub Actions reads annotations from the step's stdout regardless of
    the step's exit code or continue-on-error, which is why this exists:
    the report's own exit code is discarded twice between here and a human
    reading the job. Unconditional and flagless by design:
    shakenfist/actions's collect script feature-detects new *flags* by
    grepping this file's source at a possibly-stale ref, and an annotation
    this tool always tries to print needs no such detection, so it works
    the same on every ref.
    """
    # Warnings even for the one verdict which can fail the job. Whether it
    # does is decided downstream -- the caller's headroom_gate input and
    # the CI_HEADROOM_GATE switch can each leave it green --
    # and ci_headroom_verdict.sh emits the ::error when it really fails the
    # job, so an ::error here would sit on green runs the gate let through.
    for title, message in band_annotations(record):
        print('::warning title=%s::%s'
              % (_encode_workflow_command_property(title),
                 _encode_workflow_command_value(message)))


def step_summary_lines(record):
    """Render a short markdown verdict block for $GITHUB_STEP_SUMMARY.

    Built from the same verdict fields print_verdict() prints and the
    same band_annotations() emit_github_annotations() uses, so the three
    surfaces (job log, annotations, step summary) never disagree.
    """
    verdict = record['verdict']
    label = record['label']
    suffix = ' -- %s' % label if label else ''
    heading = '### CI headroom band verdict%s' % suffix
    lines = [heading, '']
    if verdict['p90_cpu_fraction'] is None:
        lines.append('* Cluster-wide p90: NO VERDICT (no usable samples)')
    else:
        lines.append(
            '* Cluster-wide p90: %s -- %s (bounds %.2f-%.2f)'
            % (fmt_fraction(verdict['p90_cpu_fraction']), verdict['band'],
               BAND_LOWER, BAND_UPPER))
    if verdict['per_node_band'] is None:
        lines.append('* Per-node maximum p90: NO VERDICT (no usable samples)')
    else:
        lines.append(
            '* Per-node maximum p90: %s -- %s (bound %.2f, never gates)'
            % (fmt_fraction(verdict['per_node_max_p90_fraction']),
               verdict['per_node_band'], verdict['per_node_band_upper']))
    if verdict['refusal_warning'] is None:
        census = record['census']
        if census['state'] != 'read':
            why = 'no census read'
        elif not census['records']:
            why = 'the census read no log lines at all'
        else:
            why = ('the census read %d %s and no scheduler stage events'
                   % (census['records'], plural(census['records'], 'line')))
        lines.append('* Refusal warning: UNKNOWN (%s)' % why)
    elif verdict['refusal_warning']:
        lines.append(
            '* Refusal warning: YES -- a demand-estimator calibration '
            'signal, not evidence the cloud is undersized')
    else:
        lines.append('* Refusal warning: no capacity-stage drops in the '
                     'census window')
    # The one line which says whether the band decided the job's exit
    # status, so a red job's summary names its cause and a withheld
    # verdict -- the gate going quiet -- is visible without the log.
    if verdict['gates']:
        lines.append(
            '* Gate: this verdict returns exit status %d; whether that '
            'fails this job is decided by the caller\'s headroom_gate input '
            'and the CI_HEADROOM_GATE switch'
            % BAND_VIOLATION_EXIT)
    elif verdict['band'] == 'OVERSUBSCRIBED':
        lines.append(
            '* Gate: WITHHELD, exit status 0 -- the series cannot support '
            'the verdict: %s' % '; '.join(verdict['gate_withheld']))
    annotations = band_annotations(record)
    if annotations:
        count = len(annotations)
        lines.append('')
        lines.append('%d GitHub %s raised on this run.'
                     % (count, plural(count, 'annotation')))
    lines.append('')
    return lines


def write_github_step_summary(record):
    """Append a short markdown verdict block to $GITHUB_STEP_SUMMARY.

    Opened in append mode, because other steps in the same job write
    their own sections to the same file. Does nothing at all if the
    variable is unset -- which is the case every time this tool is run
    by hand over a downloaded bundle, not just in CI -- and swallows any
    error opening or writing the path it names. The rule holds here as it
    does everywhere else in this tool: nothing it does may fail the job it
    is measuring, and that has to include a summary path which is
    unwritable or does not exist.
    """
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not path:
        return
    try:
        with open(path, 'a') as f:
            # Led by a blank line: an earlier writer may have left its
            # last line unterminated, and a heading appended onto it
            # does not render as one.
            f.write('\n' + '\n'.join(step_summary_lines(record)) + '\n')
    except OSError:
        pass


def print_report(record, waits=None):
    """Render the whole report from the record, and nothing but the record.

    Every figure printed here is read out of the dict rather than computed,
    so the job log and the --json file cannot disagree. The sections
    which are not printed for an empty series are skipped on the record's
    own sample count for the same reason.

    ``waits``, if given, is a waits_record() dict and is printed in its own
    section. It is a separate argument rather than a key folded into
    ``record`` because it is not part of the versioned summary record --
    see write_record() and the note on RECORD_VERSION.
    """
    title = 'Shaken Fist CI headroom report'
    print(title)
    print('=' * len(title))
    if record['label']:
        print('Label:  %s' % record['label'])

    print_series_summary(record)
    print_capacity_coverage(record)
    if record['series']['samples_usable']:
        print_ledger_provenance(record)
        print_cluster_table(record)
        print_per_node_tables(record)
        print_absences(record)
    else:
        print()
        print('  No usable samples, so there is no headroom to report. That is')
        print('  a fact about the instrument, not about the cluster.')

    print_census(record)
    print_guard_census(record)
    if waits is not None:
        print_waits(waits)
    print_verdict(record)
    print()


def report(args):
    record = summary_record(args.series, census=args.census, label=args.label,
                            census_limit=args.census_limit)
    waits = waits_record(read_waits(args.waits))
    print_report(record, waits=waits)
    if args.json:
        # Deliberately silent on success. The printed report must read
        # identically whether or not a summary record was also written, so
        # that a reader comparing a job log from before --json was wired up
        # against one from after sees no difference at all. The waits
        # summary is not written here (see print_report()'s docstring): it
        # is not part of the versioned record.
        write_record(record, args.json)

    # Written before these two, and the order is the point. Neither call
    # below is guarded locally, so a raise in either is caught by main()'s
    # global handler -- which would have cost this run its record while the
    # report still exited 0 and said nothing was wrong. The record is the
    # dataset ci_headroom_harvest.py reads; the annotation is a convenience
    # for whoever is looking at this one job.
    #
    # Additional output, not a replacement: the stdout prose above is
    # unchanged by their presence, and the annotations below are read
    # by GitHub from the same stdout stream regardless of this step's exit
    # code. No new flag gates either call.
    emit_github_annotations(record)
    write_github_step_summary(record)

    # Returned so that main() can read the band verdict without recomputing
    # it. Nothing in here decides the exit status: a raise between here and
    # the return means main() never sees a record, which is exactly the case
    # that must not gate.
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=('Summarise a CI headroom series, and optionally a refusal '
                     'census, for one cluster job.'))
    parser.add_argument(
        '--series', required=True,
        help='Path to the JSONL series written by tools/ci_headroom_probe.py.')
    parser.add_argument(
        '--census', default=None,
        help=('Path to a Loki query_range response holding the run scheduler '
              'stage events, and ideally the capacity guard events beside '
              'them -- a filter which selects only the stage messages leaves '
              'the guard census with nothing to count, which the report says '
              'out loud. Optional: the report says so explicitly when it is '
              'absent, rather than printing zero refusals.'))
    parser.add_argument(
        '--label', default=None,
        help='A label for the run, printed at the top (typically the topology).')
    parser.add_argument(
        '--json', default=None,
        help=('Write the machine-readable summary record to this path, as one '
              'JSON object. The printed report above is rendered from '
              'the same record, so the two cannot disagree; the harvest and '
              'the band gate read this rather than parsing '
              'the prose. A path which cannot be written is a warning, never '
              'an error: nothing this instrument does may fail the job it is '
              'measuring.'))
    parser.add_argument(
        '--census-limit', type=int, default=DEFAULT_CENSUS_LIMIT,
        help=('The entry limit the census query was issued with. A response '
              'holding exactly this many entries is reported as possibly '
              'truncated, because Loki gives no other signal that it cut one '
              'short. Defaults to 5000, which is both Loki\'s default '
              'max_entries_limit_per_query and the value used by '
              'tools/ci_headroom_collect.sh in shakenfist/actions.'))
    parser.add_argument(
        '--waits', default=None,
        help=('Path to the capacity-wait JSONL trace written by '
              'create_instance() on BaseTestCase '
              '(/srv/ci/traces/instance-waits.jsonl in the bundle) -- one '
              'line per transient 507 the suite waited out. Optional: '
              'the report says so explicitly when it is absent or empty, '
              'rather than printing zero seconds waited.'))

    try:
        args = parser.parse_args(argv)
    except SystemExit:
        # argparse exits 2 on a usage error and 0 on --help. Neither may
        # fail the job. The one status which can is BAND_VIOLATION_EXIT,
        # and it is a statement about the cloud; a report tool which failed
        # a build over its own arguments would be the instrument changing
        # what it measures, which is the one thing it may never do.
        return 0

    record = None
    try:
        record = report(args)
    except Exception:
        print('The headroom report failed to render:')
        traceback.print_exc(file=sys.stdout)
        print('Reported rather than raised: an instrument which can fail a job')
        print('over its own defects changes what it measures. Only a')
        print('band verdict gates, and there is no verdict to read here.')

    # The only non-zero status this tool returns, and it is deliberately
    # narrow: the record has to exist, its cluster-wide band has to read
    # OVERSUBSCRIBED, and the series has to be one the instrument could read
    # (verdict_record() folds both into 'gates'). A record which failed to
    # render, a series too thin or too unreadable to trust, and a band of
    # OVERSIZED or WITHIN BAND all leave this at 0. See BAND_VIOLATION_EXIT.
    if (record or {}).get('verdict', {}).get('gates'):
        print()
        print('Returning %d: the cluster-wide committed-vCPU fraction is above'
              % BAND_VIOLATION_EXIT)
        print('the upper bound of %.2f. Whether that fails this job is decided'
              % BAND_UPPER)
        print('by the caller\'s headroom_gate input and the CI_HEADROOM_GATE')
        print('switch -- see ci_headroom_verdict.sh in shakenfist/actions.')
        return BAND_VIOLATION_EXIT

    return 0


if __name__ == '__main__':
    sys.exit(main())
