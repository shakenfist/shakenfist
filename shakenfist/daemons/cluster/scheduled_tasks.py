import collections
import queue
import time
from typing import Any
from typing import Callable
from typing import NamedTuple
from typing import Optional
from typing import Union

from prometheus_client import Counter
from prometheus_client import Gauge
from prometheus_client import Histogram
from shakenfist_utilities import logs                 # noreorder

from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import final_object_states
from shakenfist.constants import get_object_class
from shakenfist.constants import NoSuchObject
from shakenfist.constants import OBJECT_NAMES_TO_CLASSES
from shakenfist.exceptions import DatabaseUnavailable
from shakenfist.exceptions import HardDeleteBatchUnavailable
from shakenfist.exceptions import InvalidStateException
from shakenfist.schema.ipam_reservation import ReservationType
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.blob import Blob
from shakenfist import eventlog
from shakenfist import mariadb
from shakenfist import mariadb_hard_delete
from shakenfist.schema.operations import baseclusteroperation as bco_schema
from shakenfist.schema.operations import node_blob_op as nbo_schema
from shakenfist.schema.operations import node_inst_op as nio_schema
from shakenfist.instance import Instance
from shakenfist.instance import instance_blob_usage
from shakenfist.ipam import IPAMs
from shakenfist.namespace import Namespaces
from shakenfist.namespace import revoke_trusts_naming_missing_namespaces
from shakenfist.namespace import usable_key_counts
from shakenfist.namespace_claim import NamespaceClaim
from shakenfist.namespace_key import keys_with_attributes
from shakenfist.namespace_key import NamespaceKey
from shakenfist.network.network import Network
from shakenfist.node import Node
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import get_general_background_node_queues
from shakenfist.operations.baseoperation import get_general_user_facing_node_queues
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general


LOG, _ = logs.setup(__name__)


class NamedQueue(queue.Queue):
    """A sweep work queue which carries the name we log it under.

    The refill and processing log lines are the only thing in the log
    stream which says which sweep a queue depth belongs to, and a label
    written out by hand at each emitter drifts from the queue it reports
    on: the per-instance refill spent its entire life announcing itself
    as the per-blob queue, so a search for one returned both (#4864).
    Taking the label from the queue makes the two impossible to
    confuse, and gives a new sweep nowhere to get it wrong.
    """

    def __init__(self, name):
        super().__init__()
        self.name = name


BLOB_CHECKS_QUEUE = NamedQueue('per-blob')
INSTANCE_CHECKS_QUEUE = NamedQueue('per-instance')

# How long an errored blob is left in 'error' before the per-blob sweep
# moves it to 'deleted'. An errored blob is dead -- 'error' leads only to
# 'deleted' in Blob.state_targets, ensure_local() refuses anything which
# is not 'created', and resolve_to_blob() will not hand one out -- so this
# window is for a human reading the failure, not for the blob. It is
# shorter than it looks: sf-cleaner already unlinks the blob's files
# within two CLEANER_DELAYs of the error, because they are absent from
# get_active_blob_uuids(), and the hard-delete sweep then keeps the row
# itself for its own retention once the state is 'deleted'.
BLOB_ERROR_RETENTION = 3600

# The deleted-object sweep's work, held per object type. A single queue
# filled type by type let one large backlog take every pass's whole budget,
# so the types behind it were never reached at all. Instead the drain takes
# a turn of up to DELETED_OBJECT_BATCH_SIZE entries from each type that has
# work in turn, in the order of DELETED_OBJECT_SWEEP_TYPES, so a type with
# thirty objects gets the same share of the pass as one with hundreds of
# thousands. The share is counted in entries rather than time: a type whose
# turn is one cheap batch delete must not crowd out one whose objects are
# hard deleted one at a time.
#
# A pass stops at DELETED_OBJECT_SWEEP_MAX_OBJECTS entries or at its time
# budget, whichever comes first. With batches the time budget alone would
# let a pass hard delete thousands of objects, which is a write load on the
# database tier that should be chosen rather than fallen into, so the entry
# cap is what sets the drain rate and the time budget is a ceiling.
#
# Each type holds at most one page of uuids, read in primary key order: an
# ORDER BY on anything else would sort the type's whole final-state range
# for every page, which is the unbounded read paging exists to avoid. The
# keyset cursor is where the next page of that type's walk starts, and ''
# starts a new walk, which is how objects that arrived behind the cursor are
# reached. A type is read again only when its own work has run out, and a
# type whose walk has completed -- including one whose read came back empty
# -- is not walked again until its recheck time. That keeps an idle cluster
# to a handful of small reads every few minutes, and means an object whose
# hard delete fails every time is retried once per recheck rather than
# once per pass.
#
# _DELETED_OBJECT_NEXT_TYPE is the drain's position in the rotation, an
# index into DELETED_OBJECT_SWEEP_TYPES. It persists across passes: if
# every pass started from the top, a budget that ran out part way through a
# round would favour the types at the head of the order every time, which
# is the same starvation in a milder form.
#
# None of this is cleared on demotion, for the same reason as
# _SWEEP_RESUME_AFTER below: it is work and a position, not a published
# value. A demoted node keeps its entries and would carry on with them if it
# were re-elected, and each one is re-read and re-checked before it is acted
# on, so a stale entry costs a read rather than a wrong delete.
DELETED_OBJECT_PAGE_SIZE = 500
DELETED_OBJECT_WALK_RECHECK = 300
_DELETED_OBJECT_WORK: dict[str, collections.deque[str]] = {}
_DELETED_OBJECT_CURSOR: dict[str, str] = {}
_DELETED_OBJECT_RECHECK_AT: dict[str, float] = {}
_DELETED_OBJECT_NEXT_TYPE: int = 0
# 'skipped' is an entry of a batch which the batch's own eligibility check
# left alone: it was gone, no longer in a final state, or too young, and a
# batch cannot say which. 'gone', 'not_final' and 'too_young' are counted
# only for an object hard deleted on its own; 'hard_deleted' and 'failed'
# either way.
DELETED_OBJECT_OUTCOMES = (
    'gone', 'not_final', 'too_young', 'skipped', 'hard_deleted', 'failed')

# Object types the sweep must not take, the same declaration as
# ZOMBIE_REPAIR_EXCLUDED_TYPES below. Node.hard_delete() is deliberately a
# no-op -- a deleted node keeps its rows, because the cluster still has to
# remember the node it decommissioned -- so there is nothing here for the
# sweep to do, and nothing it can report truthfully: the per-object path
# counts an object it called hard_delete() on as hard deleted, without a
# second read to confirm it, which is right for every type whose
# hard_delete() ends at the base implementation and wrong for this one. A
# swept node was therefore re-read every pass, had a no-op called on it, and
# was counted as hard deleted again, forever (#4876). That inflated the
# hard-delete counter the nightly days-behind guard derives arrivals from,
# which is how the defect hid from the check built to catch it.
#
# The backlog gauge excludes the same types: a count that nothing will ever
# drain is not a measure of how far behind the sweep is, and published it
# would read as a type permanently behind.
#
# A type belongs here when its hard_delete() cannot remove its object_states
# row. DeletedObjectSweepExcludedTypesTestCase pins that: it walks each
# swept type's hard_delete() chain and fails if one does not reach the base
# implementation.
DELETED_OBJECT_SWEEP_EXCLUDED_TYPES = {'node'}
DELETED_OBJECT_SWEEP_TYPES = [
    objtype for objtype in OBJECT_NAMES_TO_CLASSES
    if objtype not in DELETED_OBJECT_SWEEP_EXCLUDED_TYPES]

# What the deleted-object sweep costs and how far behind it is (#4473).
# The entry histogram is per dequeued entry, and an entry of a batch is
# observed with an equal share of the batch's wall time, so its counts and
# sums mean the same whichever way a type is hard deleted. The batch
# histogram observes each batch call, which with the entry counts gives a
# batch's latency against its size. The RPCs are timed separately by
# mariadb.rpc_timing_scope(), so the difference between those and these is
# time spent outside the database. All are leader-only, like the streak
# gauge below.
CLUSTER_DELETED_OBJECT_SECONDS = Histogram(
    'cluster_deleted_object_seconds',
    'Wall time spent on one entry of the per-deleted-object queue, by '
    'object type and how the entry ended. An entry hard deleted in a batch '
    'is observed with an equal share of the batch\'s wall time.',
    ['object_type', 'outcome'],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
CLUSTER_DELETED_OBJECT_BATCH_SECONDS = Histogram(
    'cluster_deleted_object_batch_seconds',
    'Wall time of one batch hard delete call by the deleted-object sweep, '
    'by object type.', ['object_type'],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
CLUSTER_DELETED_OBJECT_BACKLOG = Gauge(
    'cluster_deleted_object_backlog',
    'Objects in a final state, by object type. This is a count with no age '
    'filter, so it includes objects still inside their grace period.',
    ['object_type'])

REAPER_REQUEUED = Counter(
    'cluster_op_reaper_requeued_total',
    'Stuck cluster operation work items that were re-queued.')
REAPER_REJECTED = Counter(
    'cluster_op_reaper_rejected_total',
    'Stuck cluster operation work items that exceeded '
    'max_attempts and were rejected.')
REAPER_ORPHANED = Counter(
    'cluster_op_reaper_orphaned_total',
    'Cluster operations errored because no work_queue row '
    'referenced them.')
# A floor rather than a census, and the help string says so because
# the difference matters to whoever writes the alert. A row is counted
# on the pass which first sees it cross the threshold, and the page the
# pass reads is bounded and oldest-first, so once the page is full of
# rows already older than the threshold plus the gap since the previous
# pass no newly crossed row is visible to count. The counter therefore goes
# quiet during precisely the deep backlog it exists to report, which
# makes rate(cluster_op_unclaimed_total[5m]) == 0 ambiguous between
# "nothing is waiting" and "everything is". UNCLAIMED_OLDEST is the
# unambiguous one and is what to alert on.
UNCLAIMED_SEEN = Counter(
    'cluster_op_unclaimed_total',
    'Cluster operation work items first seen eligible and unclaimed '
    'for longer than CLUSTER_OP_UNCLAIMED_THRESHOLD. A floor, not a '
    'census: it goes quiet under a backlog deeper than the pass reads '
    'in one page, so alert on '
    'cluster_op_unclaimed_oldest_age_seconds instead.')
UNCLAIMED_OLDEST = Gauge(
    'cluster_op_unclaimed_oldest_age_seconds',
    'How long the oldest eligible, unclaimed cluster operation work '
    'item has been waiting, or zero when none is past the threshold.')

# How often report_unclaimed_cluster_operation_jobs() runs. The
# registration in daemons/cluster/main.py reads this rather than
# repeating the number, because the pass needs its nominal period as
# the width of the event window on the first pass, before it has two
# passes to measure a real gap between.
UNCLAIMED_REPORT_INTERVAL = 60

# When the previous pass read its page, on the monotonic clock, or None
# on a node which has not run one since it was last demoted. The event
# window is measured from this rather than assumed to be
# UNCLAIMED_REPORT_INTERVAL: schedule.every(60).seconds fires at or
# after 60 seconds and the maintenance batch adds its own latency, so
# the real gap between passes is always a little more than the nominal
# period, and a window of exactly the period drops every row whose age
# lands in that drift. That is a systematic under-report on every pass
# rather than a degradation under load, which is what review round
# three called it.
_UNCLAIMED_LAST_PASS: Optional[float] = None

# At most this many rows are read, and so at most this many events are
# written, per pass. A queue which nothing is draining is exactly where
# an unbounded read and a per-row event would hurt, and the aggregate
# is in the log line and the gauge whatever the page holds.
UNCLAIMED_REPORT_LIMIT = 20

# Every sweep in this module shares a failure mode: silence. A pass
# that cannot read its work list does nothing, and nothing else ever
# retries on its behalf (#3638). Track consecutive failed passes per
# sweep and object type so operators can alert on the streak.
SWEEP_WORK_LIST_FAILURE_STREAK = Gauge(
    'cluster_sweep_work_list_failure_streak',
    'Consecutive scheduled-task passes unable to read their work list, '
    'by sweep and object type.', ['sweep', 'object_type'])
_SWEEP_FAILURE_STREAK: dict[tuple[str, str], int] = {}

# Where each per-object-type sweep should begin its next pass. The
# sweeps that read one work list per object type stop the pass on a
# tier-wide failure, which bounds the pass to a single _grpc_call retry
# budget (see _fill_deleted_object_work). Stopping at the same
# place every pass would starve every type after it, though:
# DatabaseUnavailable is raised for an exhausted DEADLINE_EXCEEDED
# budget too, which one large, slow or lock-contended query can produce
# for a single object type on an otherwise healthy tier -- and the
# backlog that then accumulates makes that type's query slower still.
# That is the self-sustaining ratchet which made #3638 unrecoverable,
# one level up. Resuming after the type that stopped the last pass
# bounds the pass and still reaches every type within a bounded number
# of passes, whichever shape the failure takes.
#
# This is deliberately not cleared on demotion the way the streak
# metrics are: it is a starting offset, not a published value, and a
# re-elected node is better off carrying on than starting from the top
# again.
_SWEEP_RESUME_AFTER: dict[str, str] = {}


def _resume_from(items: list[str], resume: Optional[str]) -> list[str]:
    """Rotate a pass's work so that it begins at the remembered item.

    Shared by the two resume markers in this module -- the one that
    orders a sweep's object types and the one that orders a type's
    zombies -- because they are the same mechanism at two scales and a
    second copy of it would be a second thing to keep right. A marker
    naming something no longer in the work (a type removed from the
    list, a zombie repaired by another route) falls back to the natural
    order rather than losing the pass.
    """
    if resume not in items:
        return list(items)
    start = items.index(resume)
    return items[start:] + items[:start]


def _sweep_object_types(sweep: str, object_types: list[str]) -> list[str]:
    """Order a pass's object types, resuming after the last early stop."""
    return _resume_from(object_types, _SWEEP_RESUME_AFTER.get(sweep))


def _record_sweep_stopped(sweep: str, object_types: list[str],
                          stopped_on: str) -> None:
    """Remember to begin the next pass after the type that stopped this one."""
    nxt = (object_types.index(stopped_on) + 1) % len(object_types)
    _SWEEP_RESUME_AFTER[sweep] = object_types[nxt]


def _record_sweep_completed(sweep: str) -> None:
    """A pass that reached every type has no backlog to resume from."""
    _SWEEP_RESUME_AFTER.pop(sweep, None)


class WorkList(NamedTuple):
    """The outcome of a sweep's work-list read.

    ``uuids`` is None when the read failed, never [] -- a sweep must be
    able to tell "the read failed" from "there was nothing to do".

    ``tier_unavailable`` says which of the two shapes of failed read
    happened, because a caller reading one work list per object type
    must treat them differently. A None return from the gRPC wrapper is
    per-reply (the RESOURCE_EXHAUSTED oversized-reply case of #3638
    applies to one type's reply, and the other types are still
    readable), so that caller should move on to the next type. A
    ``DatabaseUnavailable`` is tier-wide, and asking the same dead tier
    27 more times buys nothing while costing a full ``_grpc_call``
    retry budget each time -- see ``_fill_deleted_object_work``.
    """
    uuids: Optional[list[str]]
    tier_unavailable: bool


def _record_sweep_read(sweep: str, object_type: Union[ObjectType, str],
                       uuids: Optional[list[Any]],
                       error: Optional[str]) -> None:
    """Account one work-list read against the failure streak gauge.

    Every sweep in this module shares a failure mode: silence. A pass
    that cannot read its work list does nothing, and nothing else ever
    retries on its behalf (#3638), so the streak is the only signal an
    operator gets. A successful read clears the streak for that label
    set; a failed one increments it and says so in the log.

    ``object_type`` is the second half of the label set, which names
    *which* work list rather than necessarily an SF object type: the
    unclaimed-work-item pass reads work_queue rows, which no object
    type describes. A plain string is accepted for those, and
    ObjectType is a str enum, so both stringify to the label.
    """
    key = (sweep, str(object_type))

    if uuids is None:
        streak = _SWEEP_FAILURE_STREAK.get(key, 0) + 1
        _SWEEP_FAILURE_STREAK[key] = streak
        SWEEP_WORK_LIST_FAILURE_STREAK.labels(
            sweep=sweep, object_type=str(object_type)).set(streak)
        LOG.with_fields({
            'sweep': sweep,
            'object_type': str(object_type),
            'consecutive_failures': streak,
            'error': error}).warning(
            'Scheduled sweep could not read its work list; this pass is '
            'skipped and its backlog is not being drained')
        return

    if _SWEEP_FAILURE_STREAK.pop(key, None):
        SWEEP_WORK_LIST_FAILURE_STREAK.labels(
            sweep=sweep, object_type=str(object_type)).set(0)


def _sweep_read(sweep: str, object_type: Union[ObjectType, str],
                read: Callable[[], Any],
                uuids_of: Callable[[Any], Optional[list[Any]]]
                ) -> tuple[Any, bool]:
    """Run one sweep's work-list read, with its failures accounted for.

    Every work-list read in this module fails in the same two shapes and
    accounts for them the same way, so they share this rather than a
    fourth copy of it. ``read`` returns None when one reply could not be
    read and raises DatabaseUnavailable when the tier is gone; either way
    the read goes against the failure streak, which is the only signal an
    operator gets for a sweep that has quietly stopped draining.
    ``uuids_of`` takes the uuids out of what ``read`` returned, because a
    paged read answers with a page rather than a list.

    Returns what ``read`` returned -- None after either failure -- and
    whether the failure was tier-wide. The callers' own docstrings say
    why that distinction matters to each of them.
    """
    try:
        result = read()
        error = None
        tier_unavailable = False
    except DatabaseUnavailable as e:
        result = None
        error = str(e)
        tier_unavailable = True

    _record_sweep_read(
        sweep, object_type,
        uuids_of(result) if result is not None else None, error)
    return result, tier_unavailable


def _sweep_work_list(sweep: str, object_type: ObjectType,
                     state_values: list[str],
                     updated_before: Optional[float] = None
                     ) -> WorkList:
    """Read a sweep's work list, treating a failed read as visible.

    ``mariadb.get_objects_by_state`` returns None when the read failed,
    which is distinct from [] for "no matches". Collapsing the two with
    ``or []`` turns the sweep off silently: it reports a successful pass
    over an empty queue while the backlog it exists to drain keeps
    growing, and grows the very reply that could not be read (#3638).

    A failed read arrives in two shapes. The gRPC wrapper returns None
    when the call itself failed -- the RESOURCE_EXHAUSTED
    oversized-reply case of #3638 -- but a database tier that is down or
    mid rolling-restart exhausts the retry budget in ``_grpc_call``
    instead, which raises ``DatabaseUnavailable``. The wrapper catches
    the narrow ``DatabaseCallFailed`` by name (issue 3373, and since
    issue 5019 it catches nothing else), so that one propagates straight
    through; catching it here is what keeps the
    streak gauge truthful during precisely the outage it exists to make
    visible, and what keeps one object type's failure from unwinding the
    deleted-object sweep for every type after it. The two shapes are
    reported separately in the return value -- see ``WorkList``.
    """
    obj_uuids, tier_unavailable = _sweep_read(
        sweep, object_type,
        lambda: mariadb.get_objects_by_state(
            object_type, state_values, updated_before=updated_before),
        lambda read: read)
    return WorkList(uuids=obj_uuids, tier_unavailable=tier_unavailable)


class WorkPage(NamedTuple):
    """The outcome of reading one page of a sweep's work list.

    ``uuids`` and ``tier_unavailable`` mean exactly what they do in
    ``WorkList``. ``more_available`` is True only when the walk stopped
    early, so the next read should start after the last uuid; it is False
    for a failed read.
    """
    uuids: Optional[list[str]]
    more_available: bool
    tier_unavailable: bool


def _sweep_work_page(sweep: str, object_type: ObjectType,
                     state_values: list[str], page_size: int,
                     after_uuid: str,
                     updated_before: Optional[float] = None
                     ) -> WorkPage:
    """Read one page of a sweep's work list, treating a failed read as visible.

    This is ``_sweep_work_list()`` for a keyset walk, and handles the two
    shapes of failed read in the same way for the same reasons: a None
    from the gRPC wrapper is per-reply, a raised ``DatabaseUnavailable``
    is tier-wide, and both are accounted against the failure streak.
    """
    page, tier_unavailable = _sweep_read(
        sweep, object_type,
        lambda: mariadb.get_objects_by_state_page(
            object_type, state_values, page_size, after_uuid=after_uuid,
            updated_before=updated_before),
        lambda read: read.uuids)
    return WorkPage(
        uuids=page.uuids if page is not None else None,
        more_available=page.more_available if page is not None else False,
        tier_unavailable=tier_unavailable)


def _stateless_work_list(sweep: str, object_type: ObjectType) -> WorkList:
    """Read the zombie-repair work list, with the same visibility.

    ``mariadb.get_stateless_object_uuids`` has exactly the shape of
    ``get_objects_by_state``: None for a failed read, [] for no
    orphans, and a raised ``DatabaseUnavailable`` when the tier is gone.
    Routing it through the same accounting means a reconcile pass that
    silently repairs nothing is as visible as a sweep that silently
    collects nothing.
    """
    obj_uuids, tier_unavailable = _sweep_read(
        sweep, object_type,
        lambda: mariadb.get_stateless_object_uuids(object_type),
        lambda read: read)
    return WorkList(uuids=obj_uuids, tier_unavailable=tier_unavailable)


def clear_sweep_failure_metrics() -> None:
    """Drop the sweep failure streaks when this node stops being the leader.

    Only the elected cluster maintainer runs these sweeps, so a node
    that failed a read and then lost the lock would otherwise keep
    exporting a non-zero streak forever -- nothing on that node will
    ever run the reset branch again, and any "streak > 0 for N minutes"
    alert would fire indefinitely against a node that is not sweeping.
    The newly elected node repopulates on its first failing pass. This
    is the same reasoning as ``clear_scheduler_capacity_metrics()``.

    Every label set on these gauges describes leader-only work, so the
    whole metric goes rather than just the label sets currently at a
    non-zero streak -- a demoted node should stop answering for these
    sweeps entirely, not answer zero for them.

    ZOMBIE_LIVENESS_ERRORS is deliberately left alone: it is a counter,
    so it is monotonic and aggregates correctly across nodes, and the
    reason a gauge has to stop answering does not apply to it.
    """
    SWEEP_WORK_LIST_FAILURE_STREAK.clear()
    _SWEEP_FAILURE_STREAK.clear()
    ZOMBIE_LIVENESS_FAILURE_STREAK.clear()
    _ZOMBIE_LIVENESS_STREAK.clear()


def clear_unclaimed_metrics() -> None:
    """Drop the unclaimed-work-item gauge when this node is demoted.

    Only the elected cluster maintainer runs
    ``report_unclaimed_cluster_operation_jobs()``, so a node which saw
    a two hour backlog and then lost the lock would otherwise keep
    exporting that age forever -- nothing on that node will ever run
    the publishing code again, and the "the value keeps climbing"
    alert the operator guide recommends would fire indefinitely
    against work it is no longer doing. The newly elected node
    repopulates on its first pass. This is the same reasoning as
    ``clear_deleted_object_metrics()``.

    Set to zero rather than cleared, which is the opposite of what the
    four gauges beside it do, because this one carries no labels.
    ``clear()`` drops a labelled gauge's child series, so a demoted
    node stops answering for them entirely; an unlabelled gauge has no
    children and prometheus_client creates it at zero on import, so
    there is nothing to drop and ``clear()`` is a no-op. Zero is
    therefore not a claim this node invents: it is what every node
    which has never held the lock has been exporting all along, which
    is why an alert on this gauge has to be a ``max()`` across nodes
    whatever we do here. Joining them is the most a demoted node can
    honestly say.

    UNCLAIMED_SEEN is deliberately left alone: it is a counter, so it
    is monotonic and aggregates correctly across nodes.

    The event window's stamp is dropped with the gauge. The window is
    the gap since this node's own previous pass, and across a demotion
    that gap is not a window in which this node could have missed
    anything -- the elected node was reporting. Carrying the stamp
    would make the first pass after a re-election event every row the
    other node already evented.
    """
    global _UNCLAIMED_LAST_PASS

    UNCLAIMED_OLDEST.set(0)
    _UNCLAIMED_LAST_PASS = None


def clear_deleted_object_metrics() -> None:
    """Drop the deleted-object backlog gauge when this node is demoted.

    Only the elected cluster maintainer publishes the backlog, so a node
    that held the lock and then lost it would otherwise keep exporting the
    counts it last saw forever -- nothing on that node will ever run the
    publishing code again. The newly elected node repopulates on its first
    pass. This is the same reasoning as ``clear_sweep_failure_metrics()``.

    The sweep's work is not touched: it is not a published value, and a
    re-elected node carries on with it.
    """
    CLUSTER_DELETED_OBJECT_BACKLOG.clear()


# Scheduler capacity reconciler metrics. Per-node gauges are labelled by node
# uuid and resource dimension; the resource label values are
# mariadb.CAPACITY_DIMENSIONS, which is the allocation dimensions as the
# guards and the denial detail name them. This exporter labels by that
# tuple rather than restating it, so a dimension added there is published
# here without a second edit.
SCHEDULER_CAPACITY_NODE_LIMIT = Gauge(
    'scheduler_capacity_node_limit',
    'Per-node scheduler capacity limit, by resource dimension.',
    ['node', 'resource'])
SCHEDULER_CAPACITY_NODE_USED = Gauge(
    'scheduler_capacity_node_used',
    'Per-node scheduler capacity usage, by resource dimension.',
    ['node', 'resource'])
SCHEDULER_CAPACITY_NODE_EXPECTED_DEMAND = Gauge(
    'scheduler_capacity_node_expected_demand',
    'Per-node decayed expected demand from recent placements.',
    ['node'])
SCHEDULER_CAPACITY_CLUSTER_TOTAL = Gauge(
    'scheduler_capacity_cluster_total',
    'Cluster-wide scheduler capacity (sum of node limits), by resource '
    'dimension.',
    ['resource'])
SCHEDULER_CAPACITY_CLUSTER_CLAIMED = Gauge(
    'scheduler_capacity_cluster_claimed',
    'Cluster-wide capacity reserved by active namespace claims, by '
    'resource dimension.',
    ['resource'])
SCHEDULER_CAPACITY_CLUSTER_UNCLAIMED_USED = Gauge(
    'scheduler_capacity_cluster_unclaimed_used',
    'Cluster-wide usage by namespaces without an active claim, by '
    'resource dimension.',
    ['resource'])
SCHEDULER_CAPACITY_PASSES = Counter(
    'scheduler_capacity_reconcile_passes_total',
    'Scheduler capacity reconcile passes attempted.')
SCHEDULER_CAPACITY_FAILURES = Counter(
    'scheduler_capacity_reconcile_failures_total',
    'Scheduler capacity reconcile passes that failed.')
# Incremented by the elected cluster daemon, not by the pass itself: it
# counts how often the maintenance loop found placement unguarded and
# pulled the reconcile forward off its cadence. A cluster which keeps
# forcing is one where this check and the reconciler disagree about
# which nodes should have a row, which is otherwise only visible by
# grepping logs.
SCHEDULER_CAPACITY_FORCED = Counter(
    'scheduler_capacity_reconcile_forced_total',
    'Scheduler capacity reconcile passes forced because one or more nodes '
    'were admitting placements unguarded.')
# The two outcomes for a shape hold which was booked on a node that has
# left service. Counters rather than gauges because each is an event in
# a booking's life and not a level: a displaced booking stays displaced
# until its holder re-books, so what an operator needs is that it
# happened and how often, which a gauge the next pass resets cannot
# say. Displacement is counted apart from re-placement because it is
# the one a holder has to act on -- a re-placement costs nobody
# anything.
SCHEDULER_CAPACITY_HOLDS_REPLACED = Counter(
    'scheduler_capacity_holds_replaced_total',
    'Shape holds re-booked onto another node because the node they were '
    'booked on lost its capacity row.')
SCHEDULER_CAPACITY_HOLDS_DISPLACED = Counter(
    'scheduler_capacity_holds_displaced_total',
    'Shape holds left booked on no node because the node they were booked '
    'on lost its capacity row and no surviving node had room for them.')
# Nodes the pass found committed past a limit on at least one
# dimension. A counter and not a gauge, deliberately: it counts the
# times a pass found a node overbooked rather than how many nodes are
# overbooked now, which is what GET /admin/resources publishes. One
# increment per node per pass, however many dimensions are over, so a
# node overbooked on all three does not read as three nodes.
SCHEDULER_CAPACITY_NODES_OVERBOOKED = Counter(
    'scheduler_capacity_nodes_overbooked_total',
    'Times a reconcile pass found a node whose used plus held counters '
    'exceed one of its limits, which a ground-truth write can do because '
    'it is admitted without the guards.')
SCHEDULER_CAPACITY_LAST_SUCCESS = Gauge(
    'scheduler_capacity_reconcile_last_success_timestamp',
    'Unix timestamp of the last successful scheduler capacity reconcile '
    'pass.')
SCHEDULER_CAPACITY_LAST_DURATION = Gauge(
    'scheduler_capacity_reconcile_last_duration_seconds',
    'Duration of the last scheduler capacity reconcile pass in seconds.')

# The node label sets we most recently exported, so a node deleted from
# the cluster has its per-node gauges removed rather than lingering at
# their final values forever.
_CAPACITY_EXPORTED_NODES: set[str] = set()


@util_general.recorded_method
def per_blob_checks():
    start_time = time.time()
    if BLOB_CHECKS_QUEUE.empty():
        _fill_per_blob_queue()
        LOG.info(
            f'Refreshed {BLOB_CHECKS_QUEUE.name} queue with '
            f'{BLOB_CHECKS_QUEUE.qsize()} items')

    queue_fill_cost = time.time() - start_time
    if queue_fill_cost > 10:
        return

    processed = _process_per_blob_queue(execution_limit=(10 - queue_fill_cost))
    LOG.info(
        f'Processed {processed} items from {BLOB_CHECKS_QUEUE.name} queue')


def _fill_per_blob_queue():
    # Errored blobs are swept alongside created ones because nothing else
    # ever moves one on, and a blob which stays in 'error' forever holds
    # the references it was created with forever too -- a thin snapshot's
    # depends_on pins the blob it was taken from above a reference count
    # of zero, so that blob's data is never reclaimed either (issue 5001,
    # the same leak as issue 4558 reached through 'error' instead). The
    # references are removed on the transition to 'deleted', in
    # Blob._state_update, which is why this sweep moves the state rather
    # than removing the references itself.
    work = _sweep_work_list(
        'per_blob', ObjectType.BLOB, [Blob.STATE_CREATED, Blob.STATE_ERROR])
    if work.uuids is None:
        return
    for blob_uuid in work.uuids:
        b = Blob.from_db(blob_uuid)
        if not b:
            continue
        BLOB_CHECKS_QUEUE.put(b)


def _pending_operation_defers_reaping(b):
    """True if a pending cluster operation makes this blob unreapable.

    A blob which is the target of a pending, mutating cluster operation
    must not be deleted, however long that operation takes: the operation
    is what will attach the reference the count is missing, and deleting
    the blob under it loses the data mid-write (issue 5182, and "A grace
    period is not a guard" in coding_rules.md). The heartbeat
    http_fetch() keeps on last_used covers a writer which is running and
    remembers to tick; it does not cover an operation still sitting in
    the queue, where queue latency alone can outlast the grace period.
    Observational operations are excluded by the primitive, so a checksum
    verification -- which only measures a replica -- does not hold a blob
    alive.

    Asked only of a blob this sweep would otherwise delete, so the sweep
    does not pay an extra query per blob on the cluster. Blob has the
    mixin's has_pending_cluster_operation() reader, but the primitive is
    called directly as the network maintain pass does: the reader
    answers False for an in_memory_only object, which is a fail-open
    this guard must not have.
    """
    if not mariadb.has_pending_cluster_operation_target(
            ObjectType.BLOB, str(b.uuid)):
        return False
    LOG.with_fields({'blob': b.uuid}).info(
        'Not reaping blob, it has a pending cluster operation')
    return True


def _instance_usage_defers_reaping(b, usage_cache):
    """True if a healthy instance is using this blob, so it must not be reaped.

    The reference count is not the whole of "is this blob in use". A disk
    named by image URL has no blob uuid until create() resolves it, so an
    instance created before _record_disk_blob_references() landed never
    referenced the image it boots from, and delete_old_versions() drops the
    artifact's own reference the moment a newer version of that image
    lands. The blob then reaches this sweep unreferenced while instances
    run on it, protected by nothing but the cluster pass refreshing
    last_used inside the 300 second window (issue 5326, and "A grace period
    is not a guard" in coding_rules.md).

    The instance walk is expensive -- every healthy instance, and every
    disk's dependency chain (issues 3502 and 3876) -- so it is done at most
    once per call to the sweep, and only for a blob the sweep would
    otherwise delete. It is asked last for the same reason: the cheaper
    gates above it settle most candidates with a single indexed query. A
    read which fails answers "in use": the question is whether anything
    still needs the blob, and an unreadable answer is not the same as
    nothing needing it.
    """
    if 'usage' not in usage_cache:
        try:
            usage_cache['usage'] = instance_blob_usage()
        except DatabaseUnavailable as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read which instances use the cluster\'s blobs, '
                'leaving reap candidates alone this pass')
            usage_cache['usage'] = None

    if usage_cache['usage'] is None:
        return True

    users = usage_cache['usage'].get(str(b.uuid), [])
    if not users:
        return False

    LOG.with_fields({'blob': b.uuid, 'instances': users}).info(
        'Not reaping unreferenced blob, instances are using it')
    return True


def _process_per_blob_queue(execution_limit=10):
    processed = 0
    start_time = time.time()

    # Lazily filled by _instance_usage_defers_reaping(), at most once per
    # call, and only if something is a candidate for reaping.
    usage_cache = {}
    while True:
        # Limit how long we spend in this loop
        if time.time() - start_time > execution_limit:
            return processed

        try:
            b = BLOB_CHECKS_QUEUE.get(block=False)
        except queue.Empty:
            return processed

        processed += 1

        # Read once and reuse: every access to .state is a database read,
        # and this sweep sees every created blob on the cluster. It is read
        # here rather than at fill time because the state can have moved on
        # since, which is what the created check below is for.
        state = b.state

        if state.value == Blob.STATE_ERROR:
            # Checked before the reference count, because the decision does
            # not depend on it: an errored blob is never usable again, and
            # the references which remain -- an artifact index pointing at
            # the failed snapshot, say -- are references to a blob which
            # already has no data behind it.
            age = time.time() - state.update_time
            if age > BLOB_ERROR_RETENTION:
                if _pending_operation_defers_reaping(b):
                    continue
                b.add_event(
                    EVENT_TYPE_AUDIT,
                    'deleting blob which has been in state error for '
                    f'more than {BLOB_ERROR_RETENTION}s',
                    extra={'age': age})
                b.state = Blob.STATE_DELETED
            continue

        # A count which could not be read is not a count of zero
        # (issue 5181): deleting on it destroys the blob and every
        # replica of it. Skip the blob for this pass instead, as the
        # cluster-wide sweep does, and for every way the read can fail
        # rather than only the non-retryable ones -- a transient MariaDB
        # error reaches here as plain DatabaseUnavailable, and that is
        # the case the issue was filed about.
        #
        # This loop needs no equivalent of the cluster-wide sweep's
        # consecutive-failure budget: the execution_limit above bounds
        # the whole loop by wall clock, so a tier which died mid-sweep
        # costs one limit's worth of retries rather than one per blob
        # for every blob on the cluster.
        try:
            reference_count = b.ref_count
        except DatabaseUnavailable as e:
            LOG.with_fields({'blob': b.uuid, 'error': str(e)}).warning(
                'Could not count references to blob, leaving it alone '
                'this pass')
            continue

        if reference_count == 0:
            # Grace period prevents racing freshly-registered blobs whose
            # owning reference (e.g. an artifact_index) has not yet been
            # written. snapshot_disk() registers the blob before the
            # snapshot operation calls Artifact.add_index, so the per-blob
            # queue can pick the blob up in that window. Mirror the
            # cluster_wide_cleanup grace period in main.py.
            last_used = b.last_used or b.fetched_at
            age = time.time() - last_used
            if age <= 300:
                continue
            if _pending_operation_defers_reaping(b):
                continue
            if _instance_usage_defers_reaping(b, usage_cache):
                continue
            b.add_event(
                EVENT_TYPE_AUDIT,
                'deleting blob with reference count of 0',
                extra={'last_used': last_used, 'age': age})
            b.state = Blob.STATE_DELETED
            continue

        if state.value != Blob.STATE_CREATED:
            continue

        # Every blob location should have a checksum performed at least every
        # config.CHECKSUM_VERIFICATION_FREQUENCY seconds.
        node_fqdns = b.locations

        # Get existing hash verification timestamps from MariaDB
        # We check sha512 since it's always computed
        blob_hashes = mariadb.get_blob_hashes(str(b.uuid))
        last_verified_by_node: dict[str, float] = {}
        for h in blob_hashes:
            if h.algorithm == 'sha512' and h.verification_status == 'valid':
                if (h.node not in last_verified_by_node or
                        h.last_verified_at > last_verified_by_node[h.node]):
                    last_verified_by_node[h.node] = h.last_verified_at

        # Find nodes that already have pending blob operations for this
        # blob, so we don't schedule duplicate checksum requests. The
        # lookup is best-effort: an op can be hard-deleted between when
        # we read the target row and when we read the op row, so the
        # caller suppresses the "non-existent object" audit event —
        # treating the absent op as a non-pending one is the correct
        # behaviour.
        nodes_with_pending_ops = set()
        pending_ops = mariadb.get_cluster_operation_targets_for_object(
            ObjectType.BLOB, str(b.uuid))
        for target in pending_ops:
            op = get_object_class(target.operation_type).from_db(
                target.operation_uuid, suppress_failure_audit=True)
            if op and op.is_outstanding():
                # Resolve node UUID to FQDN for comparison with locations
                n = Node.from_db(op.node_uuid)
                if n:
                    nodes_with_pending_ops.add(n.fqdn)

        for node_fqdn in node_fqdns:
            # Check when this specific node last verified the blob
            last_checksum = last_verified_by_node.get(node_fqdn, 0)
            age = time.time() - last_checksum

            if age < config.CHECKSUM_VERIFICATION_FREQUENCY:
                continue

            if node_fqdn not in nodes_with_pending_ops:
                # Blob locations are FQDNs (from BLOB_LOCATION refs),
                # but create_and_enqueue requires a node UUID.
                node_obj = Node.from_db(node_fqdn)
                if not node_obj:
                    continue
                nbo_schema.create_and_enqueue(
                    str(node_obj.uuid), b.uuid,
                    [nbo_schema.model_tasks.verify_size_and_checksum],
                    bco_schema.PRIORITY.background_high_io)


@util_general.recorded_method
def per_instance_checks_and_usage():
    start_time = time.time()
    if INSTANCE_CHECKS_QUEUE.empty():
        _fill_per_instance_queue()
        LOG.info(
            f'Refreshed {INSTANCE_CHECKS_QUEUE.name} queue with '
            f'{INSTANCE_CHECKS_QUEUE.qsize()} items')

    queue_fill_cost = time.time() - start_time
    if queue_fill_cost > 10:
        return

    processed = _process_per_instance_queue(
        execution_limit=(10 - queue_fill_cost))
    LOG.info(
        f'Processed {processed} items from {INSTANCE_CHECKS_QUEUE.name} queue')


def _fill_per_instance_queue():
    work = _sweep_work_list(
        'per_instance', ObjectType.INSTANCE, [Instance.STATE_CREATED])
    if work.uuids is None:
        return
    for instance_uuid in work.uuids:
        inst = Instance.from_db(instance_uuid, suppress_failure_audit=True)
        if not inst:
            continue
        INSTANCE_CHECKS_QUEUE.put(inst)


def _process_per_instance_queue(execution_limit=10):
    processed = 0
    start_time = time.time()
    while True:
        # Limit how long we spend in this loop
        if time.time() - start_time > execution_limit:
            return processed

        try:
            inst = INSTANCE_CHECKS_QUEUE.get(block=False)
        except queue.Empty:
            return processed

        processed += 1

        if inst.state.value != Instance.STATE_CREATED:
            continue

        placement = inst.placement
        node = None
        if placement and placement.get('node'):
            node = Node.from_db(placement['node'])

        if not node:
            inst.add_event(
                EVENT_TYPE_AUDIT,
                ('instance in created state with no node placement, '
                 'transitioning to error state'))
            inst.enter_error_state(
                Instance.STATE_ERROR,
                'instance is in state created with no node placement')
            continue

        nio_schema.create_and_enqueue(
            str(node.uuid),
            inst.uuid,
            [
                nio_schema.model_tasks.collect_billing_statistics,
                nio_schema.model_tasks.health_check_kvm_process
            ],
            bco_schema.PRIORITY.user_facing
        )


def _log_and_update_metrics_for_queue(queue, log_prefix):
    processing, queued, deferred = mariadb.get_work_queue_length(queue)
    LOG.with_fields({
        'processing': processing,
        'queued': queued,
        'deferred': deferred,
        'queue': queue
    }).debug(f'{log_prefix} queue length')


def log_cluster_queue_lengths():
    for queuename in get_general_user_facing_node_queues():
        _log_and_update_metrics_for_queue(queuename, 'Cluster user facing')

    for queuename in get_general_background_node_queues():
        _log_and_update_metrics_for_queue(queuename, 'Cluster background')


@util_general.recorded_method
def report_unclaimed_cluster_operation_jobs():
    """Say so when nothing is draining a queue.

    The reaper next door walks rows whose *claim* has gone stale. A row
    nobody has claimed has no claim to go stale, so until this pass
    existed nothing looked at it: an enqueued task which was never
    picked up emitted no event, no metric and no log line. It presented
    to the client as a timeout, and to anyone reading the object's
    history as an operation whose last event was its own creation --
    which is how issue 3493 was reported, an image_fetch which never
    executed and an artifact stuck in ``initial`` with no events.

    This reports; it does not repair. What to do about a queue nothing
    is draining depends on why, and clearing a claim is not available
    here because there is no claim.

    An event is written for each row which crossed the threshold since
    the previous pass -- an age between the threshold and the threshold
    plus the *measured* gap since that pass -- so a row is evented
    about once rather than on every pass for as long as it sits there,
    which is how a 15 minute loop over 4,151 rows became two thirds of
    a cluster's events once before. The gap is measured rather than
    assumed to be ``UNCLAIMED_REPORT_INTERVAL`` because a schedule
    fires at or after its period and the maintenance batch adds its
    own latency, so a window of exactly the period drops every row
    whose age lands in that drift, on every pass. Widening it costs
    nothing: ``UNCLAIMED_REPORT_LIMIT`` already bounds the events a
    pass can write, whatever the window.

    The imprecision which remains is worth naming: the oldest-first
    page can crowd out a newly crossed row during a backlog, and a
    cluster daemon re-elected elsewhere reports from a node whose last
    pass is its own. The gauge and the log line are the complete
    statement; the events are the convenience.
    """
    global _UNCLAIMED_LAST_PASS

    threshold = config.CLUSTER_OP_UNCLAIMED_THRESHOLD
    if threshold <= 0:
        # The stamp is kept fresh while the pass is turned off, so
        # turning it back on reports the rows which crossed in the
        # following minute rather than every row which crossed while
        # it was disabled.
        _UNCLAIMED_LAST_PASS = time.monotonic()
        return

    # A failed read is not a drained queue. The gauge below is what
    # docs/operator_guide/database.md tells operators to alert on, so
    # writing its zero for a read which did not happen reports health
    # at exactly the moment there is none -- and a deep backlog, the
    # condition this pass exists to report, is also what makes the
    # query slow or large enough to fail. The read goes against the
    # same failure streak as every other sweep in this module, and the
    # gauge is left holding whatever the last successful pass saw.
    page, _ = _sweep_read(
        'unclaimed_work_items', 'work_queue',
        lambda: mariadb.list_unclaimed_work_queue_rows(
            threshold, UNCLAIMED_REPORT_LIMIT),
        lambda read: read[0])
    if page is None:
        # The stamp is deliberately not advanced. No row was examined,
        # so the rows which crossed during this window have not been
        # evented, and leaving the stamp where it is makes the next
        # pass which does read cover the whole gap rather than only
        # its own minute.
        return

    # Measured from the previous pass's read to this one's, which is
    # the interval over which a row could have crossed the threshold
    # unseen. There is no previous read on the first pass after a
    # start or a promotion, so the nominal period stands in: it is the
    # width the next pass would have had, and the alternative --
    # treating "unknown" as unbounded -- would re-event a standing
    # backlog on every election.
    now = time.monotonic()
    if _UNCLAIMED_LAST_PASS is None:
        window = float(UNCLAIMED_REPORT_INTERVAL)
    else:
        window = max(now - _UNCLAIMED_LAST_PASS, 0.0)
    _UNCLAIMED_LAST_PASS = now

    rows, more_available = page
    if not rows:
        UNCLAIMED_OLDEST.set(0)
        return

    # Oldest first, so the head of the page is the true oldest.
    UNCLAIMED_OLDEST.set(rows[0]['age_seconds'])
    LOG.with_fields({
        'rows': len(rows),
        'more_available': more_available,
        'threshold': threshold,
        'oldest_age': rows[0]['age_seconds'],
        'queues': sorted({row['queue_name'] for row in rows}),
    }).warning('Work items are eligible but unclaimed: nothing is '
               'draining these queues')

    for row in rows:
        age = row['age_seconds']
        if age >= threshold + window:
            # Reported on the pass which first saw it cross.
            continue

        UNCLAIMED_SEEN.inc()
        payload = row.get('payload') or {}
        op_type = payload.get('operation_type')
        op_uuid = payload.get('operation_uuid')
        fields = {
            'row_id': row['id'],
            'queue_name': row['queue_name'],
            'age_seconds': age,
            'threshold': threshold,
            'operation_type': op_type,
            'operation_uuid': op_uuid,
        }
        LOG.with_fields(fields).warning(
            'Work item has not been claimed by any worker')

        if not op_type or not op_uuid:
            continue

        # One row's event failing must not take the rest of the page
        # with it. from_db() and add_event_multi() both talk to the
        # database, so a tier which goes away mid-page would otherwise
        # drop every row after the first failure -- and, because this
        # propagates to _run_due_scheduled_jobs()'s caller, end the
        # whole maintenance batch and leave this job due, so the same
        # row re-breaks the batch every cycle. NoSuchObject is the
        # rolling-upgrade case: a row enqueued by a newer peer naming
        # an operation type this node does not have. It is not a
        # KeyError, which is what get_object_class() does not raise.
        try:
            cls = get_object_class(op_type)
            op = cls.from_db(op_uuid, suppress_failure_audit=True)
            if op is None:
                continue

            # Against the operation and everything it targets: the
            # operation is swept once it goes terminal, and the
            # artifact or instance a client is awaiting is where this
            # will be looked for.
            eventlog.add_event_multi(
                EVENT_TYPE_AUDIT, op.event_references(),
                'work item has not been claimed by any worker',
                extra={
                    'queue_name': row['queue_name'],
                    'age_seconds': age,
                    'threshold': threshold,
                })
        except NoSuchObject:
            continue
        except DatabaseUnavailable as e:
            # DatabaseCallFailed subclasses this, so both the tier
            # being gone and the tier answering with a failure arrive
            # here.
            LOG.with_fields(fields).warning(
                f'Could not event an unclaimed work item, so the rest of '
                f'the page is reported without it: {e}')
            continue


@util_general.recorded_method
def reap_stuck_cluster_operation_jobs():
    """Re-queue or reject work_queue rows whose claim has gone stale.

    Runs only on the elected cluster node via the scheduled task
    loop in daemons/cluster/main.py. For every row whose
    claimed_at is older than CLUSTER_OP_STUCK_THRESHOLD:

    - If attempts < CLUSTER_OP_MAX_ATTEMPTS, clear the claim so a
      fresh worker re-picks up the job. attempts is left in place
      so the next failure still counts toward the ceiling.
    - Otherwise delete the row, flip the cluster operation to
      STATE_ERROR, and log an audit event. This is the 'job of
      death' guard.

    A second pass errors out cluster operations sitting in a
    non-terminal state for longer than the same threshold with no
    work_queue row referencing them at all (issue 4303). Nothing
    can ever run such an operation, and before the enqueue-side
    dedup learned to skip them it adopted them forever.

    Races with another freshly-elected cluster daemon are
    harmless: the row-level delete / update wins exactly once,
    and the loser's helper returns False so the loser skips the
    state transition.
    """
    threshold = config.CLUSTER_OP_STUCK_THRESHOLD
    max_attempts = config.CLUSTER_OP_MAX_ATTEMPTS

    stuck = mariadb.list_stuck_work_queue_rows(threshold)
    if stuck:
        LOG.info(
            f'Reaper found {len(stuck)} stuck work queue rows '
            f'(threshold={threshold}s, max_attempts={max_attempts})')

    for row in stuck:
        row_id = row['id']
        queue_name = row['queue_name']
        payload = row.get('payload') or {}
        op_type = payload.get('operation_type')
        op_uuid = payload.get('operation_uuid')
        attempts = row['attempts']

        if attempts >= max_attempts:
            if not mariadb.delete_work_queue_row(row_id):
                continue
            REAPER_REJECTED.inc()
            LOG.with_fields({
                'row_id': row_id,
                'queue_name': queue_name,
                'attempts': attempts,
                'claimed_by': row.get('claimed_by'),
                'claimed_at': row.get('claimed_at'),
                'operation_type': op_type,
                'operation_uuid': op_uuid,
            }).warning(
                'Reaper rejected stuck work item: '
                'exceeded max_attempts')

            if not op_type or not op_uuid:
                continue
            try:
                cls = get_object_class(op_type)
            except NoSuchObject:
                # A row enqueued by a newer peer naming an operation
                # type this node does not have, which a rolling
                # upgrade produces. get_object_class() raises
                # NoSuchObject, not KeyError, so the guard this
                # replaces never caught anything and the exception
                # unwound the whole maintenance batch instead.
                continue
            op = cls.from_db(op_uuid)
            if op is None:
                continue
            try:
                op.enter_error_state(
                    BaseClusterOperation.STATE_ERROR,
                    f'rejected by reaper: exceeded {max_attempts} claim '
                    'attempts')
                op.add_event(
                    EVENT_TYPE_AUDIT,
                    'rejected by reaper: exceeded '
                    f'{max_attempts} claim attempts',
                    extra={
                        'queue_name': queue_name,
                        'attempts': attempts,
                        'claimed_by': row.get('claimed_by'),
                        'claimed_at': row.get('claimed_at'),
                    })
            except InvalidStateException as e:
                LOG.with_fields({
                    'operation_type': op_type,
                    'operation_uuid': op_uuid,
                }).warning(
                    f'Reaper cannot transition op to error: {e}')
            continue

        if mariadb.clear_work_queue_claim(row_id):
            REAPER_REQUEUED.inc()
            LOG.with_fields({
                'row_id': row_id,
                'queue_name': queue_name,
                'attempts': attempts,
                'claimed_by': row.get('claimed_by'),
                'claimed_at': row.get('claimed_at'),
            }).info('Reaper re-queued stuck work item')

    # Orphan pass: operations in queued or executing with no work_queue
    # row at all. The stuck-row walk above cannot see these -- there is
    # no row to walk. They cannot make progress, so error them out.
    orphans = mariadb.list_orphaned_cluster_operations(threshold)
    if orphans:
        LOG.info(
            f'Reaper found {len(orphans)} cluster operations with no '
            f'work queue row (threshold={threshold}s)')

    for orphan in orphans:
        op_type = orphan['operation_type']
        op_uuid = orphan['uuid']
        try:
            cls = get_object_class(op_type)
        except NoSuchObject:
            continue
        op = cls.from_db(op_uuid)
        if op is None:
            continue
        try:
            op.enter_error_state(
                BaseClusterOperation.STATE_ERROR,
                'rejected by reaper: no work queue row references this '
                'operation')
            op.add_event(
                EVENT_TYPE_AUDIT,
                'rejected by reaper: no work queue row references '
                'this operation',
                extra={
                    'orphaned_state': orphan['state_value'],
                    'state_update_time': orphan['update_time'],
                })
            REAPER_ORPHANED.inc()
            LOG.with_fields({
                'operation_type': op_type,
                'operation_uuid': op_uuid,
                'orphaned_state': orphan['state_value'],
            }).warning('Reaper errored orphaned cluster operation')
        except InvalidStateException as e:
            # Already terminal -- for example a dispatcher's fold
            # marked it complete between our read and this write.
            LOG.with_fields({
                'operation_type': op_type,
                'operation_uuid': op_uuid,
            }).warning(
                f'Reaper cannot transition orphaned op to error: {e}')


def reap_expired_namespace_keys() -> None:
    """Soft delete namespace keys which expired a while ago.

    Expiry enforcement is check-at-use -- an expired key stops
    authenticating the moment it lapses, without this sweep having run.
    All this does is tidy up, after a grace period during which the
    lapsed key is still listable so an operator can see why their
    automation stopped working.

    The soft delete is all we do here. Hard deletion is
    per_deleted_object_checks' job, which hard deletes any object which
    has sat in a final state for config.CLEANER_DELAY, keys included.
    """
    grace = config.NAMESPACE_KEY_REAP_GRACE
    if grace <= 0:
        return

    cutoff = time.time() - grace
    reaped = 0

    # Which keys can this sweep actually act on? Ask once, in SQL,
    # rather than reading .state per expired key.
    #
    # keys_with_attributes(include_expired=True) deliberately does not
    # filter on object state (see its docstring), so it returns every
    # key this sweep has ever soft deleted -- they stay expired, and
    # stay listed, until the hard delete reaper gets to them -- plus
    # every stateless zombie, which can never be soft deleted at all.
    # Reading .state per key to discard those was ~15,200 uncached
    # GetObjectState round trips per pass on sfcbr, issued in one
    # fifteen minute burst, and it grew with the backlog rather than
    # with the work: 0 to 19 QPS over eleven days (issue 3814).
    #
    # A key not in this set is either already soft deleted or has no
    # state row. Neither is actionable here, and neither needs to be
    # told apart one round trip at a time: stateless keys are
    # reconcile_orphaned_objects' job, and it counts them hourly.
    actionable = mariadb.get_objects_by_state(
        ObjectType.NAMESPACE_KEY, sorted(NamespaceKey.ACTIVE_STATES))
    if actionable is None:
        # Distinct from an empty list, which means "no active keys".
        LOG.warning(
            'Could not list active namespace keys, skipping expiry sweep')
        return
    actionable = set(actionable)

    for ns in Namespaces(filters=[], prefilter='active'):
        # include_expired is the whole point of the sweep, and the
        # accessor joins the attributes row, so expiry costs no extra
        # read here.
        for key, attrs in keys_with_attributes(ns.uuid, include_expired=True):
            if attrs.expiry is None or attrs.expiry >= cutoff:
                continue

            if str(key.uuid) not in actionable:
                continue

            try:
                key.delete()
            except InvalidStateException as e:
                # Raced with something else deleting the key. Not an
                # error, the key is going away either way.
                LOG.with_fields({
                    'namespace': key.namespace,
                    'key': key.name
                }).info(f'Expired namespace key already transitioning: {e}')
                continue

            # The audit event records only a successful delete. Eventing
            # before the attempt meant a key whose delete always failed
            # was re-evented every fifteen minutes forever -- 4,151
            # zombie keys generated ~380k junk audit events/day, two
            # thirds of the cluster's entire event volume (issue 3588).
            key.add_event(
                EVENT_TYPE_AUDIT,
                'the cluster wide cleanup daemon is deleting this '
                'namespace key because it expired',
                extra={'expiry': attrs.expiry})
            reaped += 1

    if reaped:
        LOG.info(f'Soft deleted {reaped} expired namespace keys')


# Keys which could authenticate right now, by namespace (#5015). A
# namespace reading zero cannot be authenticated to at all, and `system`
# reading zero locks out every deploy, every sf-ctl call and the private
# CI conductor at once -- in #3836 the first symptom was a 66 minute
# outage rather than an alert. Nothing in the write path can prevent the
# condition, which is why this is a gauge rather than a guard: an
# operator can delete the last key by hand, and the expiry sweep soft
# deletes the last key if nothing replaced it.
#
# Leader-only, like the gauges above, so it is cleared on demotion.
# examples/prometheus-namespace-key-alert.yaml is the shipped alert. A
# pass costs one object_states listing plus one key listing per
# namespace: the same cadence and the same FindNamespaceKeys operation
# the expiry sweep above already issues, so it roughly doubles a figure
# which sits below the database load budget's inclusion cut.
NAMESPACE_USABLE_KEYS = Gauge(
    'namespace_usable_keys',
    'Keys which could authenticate right now, by namespace: an active '
    'object state, an attributes row, and no lapsed expiry.',
    ['namespace'])

# The namespaces we last published for, so one deleted since the last
# pass has its series removed rather than left at its final value.
_NAMESPACE_KEY_HEALTH_EXPORTED: set[str] = set()


def clear_namespace_key_health_metrics() -> None:
    """Drop the usable key gauge when this node is demoted.

    Only the elected cluster maintainer publishes it, so a demoted node
    would otherwise keep answering with the counts it last saw while the
    new leader answers with the truth. This is the same reasoning as
    ``clear_deleted_object_metrics()``, and it is also what a failed
    count does, for the reason given in publish_namespace_key_health().
    """
    for namespace in _NAMESPACE_KEY_HEALTH_EXPORTED:
        try:
            NAMESPACE_USABLE_KEYS.remove(namespace)
        except KeyError:
            # Never published, or already cleared.
            pass
    _NAMESPACE_KEY_HEALTH_EXPORTED.clear()


def publish_namespace_key_health() -> None:
    """Set the usable key gauge from a count per namespace.

    Published for every active namespace, zeros included, so an alert
    can rely on the series existing. This is deliberately its own pass
    rather than a count folded into reap_expired_namespace_keys(), which
    does not run at all when NAMESPACE_KEY_REAP_GRACE is zero: a health
    signal a reaping setting silently switches off is the failure this
    is meant to end.

    An unreachable tier raises DatabaseUnavailable, which ends the
    maintenance batch for the reason _run_due_scheduled_jobs() gives,
    and leaves the gauge reading what the last pass published. That is
    the safe direction -- a stale reading can only be too high, and the
    alert fires on zero -- and it is the tier's own alerts which should
    be answering for a tier that is gone.
    """
    counts = usable_key_counts()
    if counts is None:
        # A failed read cannot vouch for what it last published, and
        # must not publish zeros either, because zero is the condition
        # the alert fires on. Drop the series instead and let the alert
        # on the metric's absence cover the gap, exactly as
        # publish_deleted_object_backlog() does for a failed count.
        LOG.warning('Could not list active namespace keys, dropping the '
                    'usable namespace key gauge')
        clear_namespace_key_health_metrics()
        return

    for namespace, count in counts.items():
        NAMESPACE_USABLE_KEYS.labels(namespace=namespace).set(count)

    for namespace in _NAMESPACE_KEY_HEALTH_EXPORTED - set(counts):
        try:
            NAMESPACE_USABLE_KEYS.remove(namespace)
        except KeyError:
            pass
    _NAMESPACE_KEY_HEALTH_EXPORTED.clear()
    _NAMESPACE_KEY_HEALTH_EXPORTED.update(counts)

    # One namespace deserves a log line of its own. A namespace with no
    # keys is unremarkable -- a federated one mints them per login --
    # but `system` without one is a cluster nobody can administer, and
    # an operator reading logs should not have to be scraping metrics
    # to find that out. Absent counts the same as zero: either way
    # nothing in `system` can authenticate.
    if not counts.get('system'):
        LOG.warning(
            'The system namespace has no key which can authenticate. Every '
            'deploy, sf-ctl call and cluster administration request will '
            'fail until one is created with sf-ctl bootstrap-system-key.')


# How long after a token's own expiry its replay record is kept.
#
# A replay record only has to outlive the token it describes: once the
# token is expired the exchange refuses it during validation and never
# reaches the replay check. The hour of margin covers clock skew
# between the node running this sweep and whichever node verifies a
# token. A node running behind would otherwise still accept a token
# whose replay record a node running ahead had already deleted, which
# is exactly the replay this table exists to refuse. At the volume this
# endpoint sees, an hour of stale rows costs nothing.
REPLAY_REAP_GRACE = 3600

# How long a closed rate limiting window is kept. Only the current
# window is ever counted against, so anything older is dead weight.
# Two windows of margin keeps the sweep from racing a request which is
# mid-flight across a boundary.
RATE_LIMIT_REAP_GRACE = 120


def reap_federation_records() -> None:
    """Delete spent federated exchange replay and rate limit rows.

    Both tables are write-mostly and neither row is read once it has
    gone stale, so without this they would grow for the life of the
    cluster. Nothing depends on the sweep having run: it removes rows
    that no longer affect any decision.
    """
    replayed = mariadb.reap_federation_replay(
        time.time() - REPLAY_REAP_GRACE)
    if replayed:
        LOG.info(f'Removed {replayed} expired federation replay records')

    windows = mariadb.reap_federation_rate_limits(
        int(time.time()) - RATE_LIMIT_REAP_GRACE)
    if windows:
        LOG.info(f'Removed {windows} closed federation rate limit windows')


def reconcile_namespace_trust() -> None:
    """Revoke trust entries which name a namespace that does not exist.

    Revocation on delete (namespace.revoke_inbound_trust(), called from
    the REST namespace delete handler and Namespace.hard_delete()) is
    forward looking only: it cannot clean up a trust granted before it
    existed, or one granted for a name which never existed, or one
    missed by a delete path which does not call it. A trust naming a
    gone namespace is a latent privilege escalation -- the name is free
    for anybody to create, and whoever does inherits the trust -- so it
    needs a sweep which reconciles rather than reacting.

    Runs only on the elected cluster node.
    """
    revoke_trusts_naming_missing_namespaces('stale trust reconciliation')


# An instance address reservation is only considered leaked once it is
# this much older than the interface which should hold it. An interface
# create reserves the address before it writes the interface row, so a
# short window would race an in-flight create; this is the same margin
# ORPHAN_MINIMUM_AGE gives a row whose state has not landed yet.
INSTANCE_RESERVATION_MINIMUM_AGE = 3600


@util_general.recorded_method
def reconcile_instance_address_reservations() -> None:
    """Release instance address reservations no interface holds.

    An interface create reserves its address and then writes the
    interface row, and deliberately keeps the reservation when that
    write fails with the database unavailable: whether the row
    committed is unknown, and releasing an address a committed row
    holds would hand it to a second guest. Nothing released it
    afterwards, so each of those 503s permanently removed one address
    from the network's pool (issue 4986). The orphan reconciliation
    sweep repairs a committed-but-stateless interface row by writing
    the state directly rather than through NetworkInterface.delete(),
    which is where the release lives, and the addresses API refuses to
    release anything but a manual reservation, so an operator had no
    path either.

    This is what releases them. An instance reservation older than
    INSTANCE_RESERVATION_MINIMUM_AGE whose address no attached
    interface on that network holds is unreachable: every consumer of
    an interface -- Instance.interfaces, Network.networkinterfaces,
    interfaces_for_instance() -- filters on
    NetworkInterface.ACTIVE_STATES, so no guest can be given a device
    for it. It is released into the deletion halo rather than straight
    to free, which keeps it out of random allocation a while longer.

    Runs only on the elected cluster node.
    """
    cutoff = time.time() - INSTANCE_RESERVATION_MINIMUM_AGE

    for ipm in IPAMs([], prefilter='active'):
        # One read of the whole table per IPAM rather than one per
        # address (issue 3655).
        candidates = {
            addr: res
            for addr, res in ipm.get_all_reservations().items()
            if (res.reservation_type == ReservationType.INSTANCE
                and res.reserved_at < cutoff)
        }
        if not candidates:
            continue

        # The network's own list of what is attached, rather than a
        # restatement here of which interface states count as attached.
        n = Network.from_db(ipm.network_uuid, suppress_failure_audit=True)
        if not n:
            # The cluster wide cleanup deletes an IPAM whose network has
            # gone, and its reservation rows go with the IPAM.
            continue
        held = {ni.ipv4 for ni in n.networkinterfaces}

        for addr in sorted(candidates):
            if addr in held:
                continue

            res = candidates[addr]
            # expected_type keeps the release atomic with the check that
            # this is still an instance reservation (issue 4261). An
            # instance delete which released the same address between
            # the read above and here has already moved the row to
            # deletion-halo, and releasing that again would reset the
            # halo's clock and record a second release event for one
            # address.
            if not ipm.release(addr,
                               expected_type=ReservationType.INSTANCE):
                continue

            objects: list[Any] = [ipm]
            if res.user_type and res.user_uuid:
                objects.append((res.user_type, res.user_uuid))
            eventlog.add_event_multi(
                EVENT_TYPE_AUDIT, objects,
                'released an instance address reservation which no '
                'interface holds', extra={'address': addr})
            LOG.with_fields({
                'ipam': str(ipm.uuid),
                'network': str(ipm.network_uuid),
                'address': addr,
                'instance': str(res.user_uuid)
            }).info('Released a leaked instance address reservation')


def prune_events() -> None:
    """Daily prune sweep of the events / event_objects tables.

    Runs on the elected cluster maintainer; the cluster lock makes
    sure only one node calls this per day. The actual prune work
    runs inside the sf-database direct path; this function just
    triggers it and logs the result.

    mariadb.prune_events() raises on failure (issue 3849), so the
    success line below always means the sweep actually ran. A failure
    is swallowed with a warning so a transient database problem does
    not kill the maintainer; there is no sooner retry than the next
    daily fire (retry cadence and pause-after-repeated-failure
    semantics belong to PLAN-recurring-operations).
    """
    try:
        rows = mariadb.prune_events()
        LOG.info(f'Events prune sweep removed {rows} rows.')
    except Exception as e:
        LOG.warning(
            'Events prune sweep failed and will not retry until the '
            f'next daily sweep: {e}')


def _deleted_object_delay(objtype):
    """How long an object of this type stays after reaching a final state.

    Cluster operations get their own, shorter retention because they are
    the highest volume object type in the cluster: sfcbr sees tens of
    thousands of operation arrivals a day against a few hundred of
    everything else.

    It is not as short as it was. A hard delete takes the object's events
    with it (``DatabaseBackedObject.hard_delete()`` calls
    ``delete_object_events()``), and the events are the only record of
    what an operation did -- its audit events, the queue-wait event and
    the execution duration event. At the 30 seconds this used to return,
    an operator looking at an operation which finished a minute ago had
    nothing to read, and the measurement in PLAN-queue-performance had to
    be taken from the log echo because the events could not be read back
    out of the database at all (issue 3864).

    Retention sets how many rows are resident (arrival rate times
    retention), not the rate at which the sweep deletes them, so the
    window is cheap to widen: the same objects are deleted either way,
    just later.
    """
    if objtype.endswith('_op'):
        return config.CLUSTER_OPERATION_RETENTION
    return config.CLEANER_DELAY


def _deleted_object_work_held() -> int:
    """How many entries the deleted-object sweep holds, across every type."""
    return sum(len(work) for work in _DELETED_OBJECT_WORK.values())


@util_general.recorded_method
def per_deleted_object_checks():
    start_time = time.time()
    budget = config.DELETED_OBJECT_SWEEP_SECONDS

    held_before = _deleted_object_work_held()
    if not _fill_deleted_object_work(start_time, start_time + budget):
        # The first read of every entry would spend a whole _grpc_call
        # retry budget against a tier which has just failed one, and fail
        # anyway, so a pass whose fill could not reach the tier does not
        # drain. Whatever it did read waits for the next pass.
        LOG.warning(
            'Skipping per-deleted-object drain, database unavailable '
            'during the fill')
        return
    filled = _deleted_object_work_held() - held_before

    fill_cost = time.time() - start_time
    outcomes: collections.Counter[str] = collections.Counter()
    process_start = time.time()
    drain = _drain_deleted_object_work(budget - fill_cost, outcomes)
    processed = drain.taken
    process_seconds = time.time() - process_start

    # ``stopped_by`` is here because the two limits cannot be told apart
    # from the times: the fill is charged against the budget but is not in
    # ``elapsed_seconds``, so a pass the budget ended logs an elapsed time
    # below the budget (#4878). ``fill_seconds`` and ``budget_seconds`` are
    # the rest of that arithmetic, so a pass says what it spent and what it
    # was allowed.
    fields: dict[str, object] = {
        'total': processed,
        'remaining': _deleted_object_work_held(),
        'filled': filled,
        'stopped_by': drain.stopped_by,
        'fill_seconds': round(fill_cost, 3),
        'budget_seconds': budget,
        'elapsed_seconds': round(process_seconds, 3)
    }
    for outcome in DELETED_OBJECT_OUTCOMES:
        fields[outcome] = outcomes[outcome]
    LOG.with_fields(fields).info(
        f'Processed {processed} items from per-deleted-object queue')


@util_general.recorded_method
def publish_deleted_object_backlog():
    """Set the backlog gauge from a count of final-state objects per type.

    Every type the sweep takes is published, zeros included, so an alert can
    rely on the series existing; the types in
    DELETED_OBJECT_SWEEP_EXCLUDED_TYPES are not, because a backlog nothing
    drains is not a measure of how far behind the sweep is. A failed count
    removes the type's label set rather than leaving a value the failed read
    can no longer vouch for. A tier-wide failure stops the pass for the
    reason given in ``_fill_deleted_object_work()``.
    """
    object_types = list(DELETED_OBJECT_SWEEP_TYPES)
    for objtype in _sweep_object_types('deleted_object_backlog', object_types):
        try:
            with mariadb.rpc_timing_scope('deleted_object_backlog', objtype):
                count = mariadb.count_objects_by_state(
                    ObjectType(objtype), final_object_states(objtype))
        except DatabaseUnavailable as e:
            LOG.with_fields({'object_type': objtype}).warning(
                f'Stopping deleted object backlog pass, database '
                f'unavailable: {e}')
            _record_sweep_stopped(
                'deleted_object_backlog', object_types, objtype)
            break

        if count is None:
            LOG.with_fields({'object_type': objtype}).warning(
                'Could not count deleted objects, dropping backlog gauge')
            try:
                CLUSTER_DELETED_OBJECT_BACKLOG.remove(objtype)
            except KeyError:
                # Never published, or cleared by a demotion.
                pass
            continue

        CLUSTER_DELETED_OBJECT_BACKLOG.labels(objtype).set(count)
    else:
        _record_sweep_completed('deleted_object_backlog')


def _fill_deleted_object_work(now: float, deadline: float) -> bool:
    """Read a page of work for each type whose own work has run out.

    No read is started after ``deadline``, a time.time() value; the types
    not reached are read first by the next pass. Returns False when the
    database tier was unavailable, in which case the caller must not drain.
    """
    # The work holds uuids, not hydrated objects. Hydrating here serialised
    # a gRPC round trip per object inside a single scheduled call, which
    # with a large backlog blew both the fill budget and the watchdog window
    # before any processing happened (issue 3533). The age filter is pushed
    # down to SQL so objects too young to hard delete are never fetched at
    # all.
    object_types = list(DELETED_OBJECT_SWEEP_TYPES)
    for objtype in _sweep_object_types('per_deleted_object', object_types):
        work = _DELETED_OBJECT_WORK.setdefault(objtype, collections.deque())
        if work:
            continue
        if _DELETED_OBJECT_RECHECK_AT.get(objtype, 0.0) > now:
            continue

        # Each read is cheap while MariaDB walks the primary key, but 28 of
        # them back to back are not if it ever chooses to sort instead, and
        # the pass is meant to fit its budget whichever it does. Resuming
        # at this type rather than starting from the top again means a run
        # of slow reads moves along the list rather than starving its tail.
        if time.time() >= deadline:
            previous = object_types[object_types.index(objtype) - 1]
            _record_sweep_stopped('per_deleted_object', object_types, previous)
            return True

        # A per-reply failure for one object type must not stop the sweep
        # for the rest: the other types are still collectable. This is the
        # site where collapsing None into [] silently turned garbage
        # collection off for node_inst_op while its uncollected backlog
        # made each subsequent reply larger still (#3638).
        #
        # A tier-wide failure is the opposite case and must stop the loop.
        # Each DatabaseUnavailable costs a whole _grpc_call retry budget
        # before it is raised, and that budget is split by cost, so what
        # one costs depends on which shape of failure it is:
        #
        #   UNAVAILABLE -- a dead tier, and the status the servicer now
        #   sets for its own transient MariaDB errors -- fails fast and
        #   does not rebuild the channel, so it spends
        #   mariadb.GRPC_UNAVAILABLE_RETRIES attempts and their
        #   escalating mariadb.GRPC_RETRY_DELAY sleeps. This is the
        #   common shape, and the cheaper of the two.
        #
        #   DEADLINE_EXCEEDED -- a tier that is up but not answering --
        #   spends mariadb.GRPC_RETRIES deadlines of mariadb.GRPC_TIMEOUT
        #   each plus sleeps. This is the expensive shape, and the one
        #   the early return is sized for.
        #
        # The costs are not restated here, because they are those
        # constants' to change: read them there.
        #
        # One read per type in DELETED_OBJECT_SWEEP_TYPES is more of them
        # than the watchdog window has room for, because
        # _run_due_scheduled_jobs() pets the watchdog only between jobs
        # and sf-cluster's unit sets WatchdogSec. When this was written
        # that was 28 types against a 300 second window, where the
        # expensive shape cost some 93 seconds a type: continuing past the
        # fourth failure already exceeded the window, and a whole pass
        # would have taken some 45 minutes. Even the cheap shape burned
        # most of the window learning nothing. Either way it risks
        # SIGABRTing the elected maintainer and costing a lock failover,
        # where before it merely skipped a pass, and nothing is gained by
        # asking a tier that is not there once per remaining type. This
        # function has blown the watchdog window once already (issue
        # 3533).
        with mariadb.rpc_timing_scope('per_deleted_object_fill', objtype):
            page = _sweep_work_page(
                'per_deleted_object', ObjectType(objtype),
                final_object_states(objtype),
                DELETED_OBJECT_PAGE_SIZE, _DELETED_OBJECT_CURSOR.get(objtype, ''),
                updated_before=(now - _deleted_object_delay(objtype)))
        if page.uuids is None:
            if page.tier_unavailable:
                _record_sweep_stopped(
                    'per_deleted_object', object_types, objtype)
                return False
            continue

        work.extend(page.uuids)
        if page.more_available and page.uuids:
            _DELETED_OBJECT_CURSOR[objtype] = page.uuids[-1]
        else:
            # The walk is complete, so the next one starts from the top and
            # reaches whatever arrived behind the cursor -- but not until
            # the recheck, or every entry which failed in this walk would
            # be read and fail again in the very next pass.
            _DELETED_OBJECT_CURSOR[objtype] = ''
            _DELETED_OBJECT_RECHECK_AT[objtype] = (
                now + DELETED_OBJECT_WALK_RECHECK)

    _record_sweep_completed('per_deleted_object')
    return True


def _hard_delete_deleted_object(
        objtype: str, obj_uuid: str,
        outcomes: Optional[collections.Counter[str]] = None) -> None:
    """Hard delete one object, if it is still in a final state and old enough.

    If ``outcomes`` is given, the outcome of this entry -- one of
    DELETED_OBJECT_OUTCOMES -- is counted in it.
    """
    # Which way this entry ended, for the histogram and the pass
    # summary. 'too_young' is the implicit else of the age check.
    outcome = 'too_young'
    entry_start = time.monotonic()

    # A failure to hard delete one object must only cost that one
    # object, not the rest of the pass (and the other scheduled
    # tasks sharing the run_pending() invocation).
    try:
        with mariadb.rpc_timing_scope('per_deleted_object', objtype):
            # The object row may have been hard-deleted by a
            # concurrent cleaner between the state query and this
            # lookup; suppress the failure audit so that race does
            # not show up as an ERROR event in the logs.
            obj = get_object_class(objtype).from_db(
                obj_uuid, suppress_failure_audit=True)
            if not obj:
                outcome = 'gone'
                return

            # Work entries can be old by the time we get to them, so
            # re-check the state before acting on it.
            if obj.state.value not in final_object_states(objtype):
                outcome = 'not_final'
                return

            if (time.time() - obj.state.update_time >
                    _deleted_object_delay(objtype)):
                obj.hard_delete()
                outcome = 'hard_deleted'
    except Exception as e:
        outcome = 'failed'
        util_exceptions.ignore_exception(
            f'hard delete of {objtype} {obj_uuid}', e)
    finally:
        CLUSTER_DELETED_OBJECT_SECONDS.labels(objtype, outcome).observe(
            time.monotonic() - entry_start)
        if outcomes is not None:
            outcomes[outcome] += 1


def _hard_delete_deleted_object_batch(
        objtype: str, obj_uuids: list[str],
        outcomes: Optional[collections.Counter[str]] = None) -> None:
    """Hard delete a batch of one type's objects still final and old enough.

    The eligibility check is made by the database in the same transaction as
    the delete, so nothing is read first. If ``outcomes`` is given, the
    outcome of each entry -- 'hard_deleted', 'skipped' or 'failed' -- is
    counted in it.

    Raises DatabaseUnavailable, HardDeleteBatchUnavailable and ValueError
    (a request refused whole, such as one naming a malformed uuid) having
    deleted nothing and counted nothing, for the caller to put the batch
    back or hard delete it another way.
    """
    batch_start = time.monotonic()
    try:
        with mariadb.rpc_timing_scope('per_deleted_object', objtype):
            deleted = mariadb_hard_delete.hard_delete_objects(
                ObjectType(objtype), obj_uuids,
                state_values=final_object_states(objtype),
                updated_before=time.time() - _deleted_object_delay(objtype))
        CLUSTER_DELETED_OBJECT_BATCH_SECONDS.labels(objtype).observe(
            time.monotonic() - batch_start)
    except (DatabaseUnavailable, HardDeleteBatchUnavailable, ValueError):
        raise
    except Exception as e:
        deleted = None
        util_exceptions.ignore_exception(
            f'hard delete of {len(obj_uuids)} {objtype} objects', e)

    deleted_uuids = set(deleted or [])
    share = (time.monotonic() - batch_start) / len(obj_uuids)
    for obj_uuid in obj_uuids:
        if deleted is None:
            # The batch rolled back, so this entry is left for the next walk
            # of its type, after the recheck, to find again.
            outcome = 'failed'
        elif obj_uuid in deleted_uuids:
            outcome = 'hard_deleted'
            # Muted from the log stream like the hard_delete() audit event:
            # the sweep is exactly the high-volume caller the mute exists
            # for (issue 4723). The MariaDB event write is unaffected.
            eventlog.add_event(
                EVENT_TYPE_AUDIT, objtype, obj_uuid, 'hard deleted object',
                suppress_event_logging=True)
        else:
            # No longer final, or not yet old enough. An entry the database
            # deleted on an earlier attempt whose reply was lost, such as one
            # _grpc_call() retried after a deadline, also lands here, and
            # its audit event is never written.
            outcome = 'skipped'
        CLUSTER_DELETED_OBJECT_SECONDS.labels(objtype, outcome).observe(share)
        if outcomes is not None:
            outcomes[outcome] += 1


def _hard_delete_deleted_objects_singly(
        objtype: str, work: collections.deque[str], count: int,
        deadline: float,
        outcomes: Optional[collections.Counter[str]] = None) -> int:
    """Take up to ``count`` entries from ``work`` one at a time.

    No entry is started after ``deadline``, a time.time() value. Returns
    how many entries were taken.
    """
    taken = 0
    while taken < count and work and time.time() <= deadline:
        _hard_delete_deleted_object(objtype, work.popleft(), outcomes)
        taken += 1
    return taken


class DrainOutcome(NamedTuple):
    """How many entries a drain took, and which limit ended it.

    ``stopped_by`` is why the drain returned, and it is the difference
    between a sweep that is capped and a sweep that is out of time:

      ``cap``         DELETED_OBJECT_SWEEP_MAX_OBJECTS was reached, so
                      raising the cap would drain faster.
      ``budget``      the pass's share of DELETED_OBJECT_SWEEP_SECONDS
                      ran out first, so raising the cap would not, and
                      the budget is what needs raising (#4878).
      ``empty``       no type had work left, so the sweep is bound by
                      arrivals and neither limit matters.
      ``unavailable`` the database tier failed mid-pass.

    An operator cannot tell the first two apart from the elapsed time,
    because the pass's reads are charged against the budget and are not
    in the drain's own ``elapsed_seconds``, so a pass ended by the
    budget logs a time below it.
    """
    taken: int
    stopped_by: str


def _drain_deleted_object_work(
        execution_limit: float,
        outcomes: Optional[collections.Counter[str]] = None) -> DrainOutcome:
    """Take a turn from each type with work in turn, within the pass's limits.

    A turn is up to DELETED_OBJECT_BATCH_SIZE entries of one type: one batch
    hard delete for a type which can be deleted in batches, and one object
    at a time otherwise. The pass stops at ``execution_limit`` seconds or
    DELETED_OBJECT_SWEEP_MAX_OBJECTS entries, whichever comes first, and a
    turn never takes more entries than the cap has left.

    Returns how many entries were taken and which limit ended the drain.
    If ``outcomes`` is given it is filled with how many entries ended in
    each of DELETED_OBJECT_OUTCOMES.
    """
    global _DELETED_OBJECT_NEXT_TYPE

    object_types = list(DELETED_OBJECT_SWEEP_TYPES)
    processed = 0
    start_time = time.time()
    deadline = start_time + execution_limit
    batch_unavailable = False
    while True:
        # Limit how long we spend in this loop, and how much we take
        if time.time() > deadline:
            return DrainOutcome(processed, 'budget')
        remaining = config.DELETED_OBJECT_SWEEP_MAX_OBJECTS - processed
        if remaining <= 0:
            return DrainOutcome(processed, 'cap')

        # The first type at or after the rotation's position which has
        # work, wrapping around the end of the list.
        objtype = None
        for offset in range(len(object_types)):
            index = (_DELETED_OBJECT_NEXT_TYPE + offset) % len(object_types)
            if _DELETED_OBJECT_WORK.get(object_types[index]):
                objtype = object_types[index]
                _DELETED_OBJECT_NEXT_TYPE = (index + 1) % len(object_types)
                break
        if objtype is None:
            return DrainOutcome(processed, 'empty')

        work = _DELETED_OBJECT_WORK[objtype]
        count = min(config.DELETED_OBJECT_BATCH_SIZE, remaining)

        # A type whose hard delete does more than delete rows -- an instance
        # releases its placement, a namespace cascades to what it owns -- is
        # hard deleted one object at a time by its own code.
        if (batch_unavailable or
                ObjectType(objtype) not in mariadb_hard_delete.HARD_DELETE_BATCH_FUNCTIONS):
            processed += _hard_delete_deleted_objects_singly(
                objtype, work, count, deadline, outcomes)
            continue

        batch = [work.popleft() for _ in range(min(count, len(work)))]
        try:
            _hard_delete_deleted_object_batch(objtype, batch, outcomes)
        except DatabaseUnavailable as e:
            # As with the fill, every further call would spend a whole
            # _grpc_call retry budget against a tier which has just failed
            # one, so the pass ends. The batch goes back where it was rather
            # than waiting for the next walk; anything in it the database did
            # delete before the reply was lost is skipped next time.
            work.extendleft(reversed(batch))
            LOG.with_fields({'object_type': objtype}).warning(
                f'Stopping per-deleted-object drain, database unavailable: '
                f'{e}')
            return DrainOutcome(processed, 'unavailable')
        except HardDeleteBatchUnavailable:
            # An sf-database which predates the batch. Each object's own
            # hard delete falls back to one delete at a time against it, and
            # the client remembers the answer for a while, so this and every
            # later turn of the pass go that way rather than asking again.
            work.extendleft(reversed(batch))
            LOG.warning(
                'Database service cannot hard delete in batches, hard '
                'deleting deleted objects one at a time for this pass')
            batch_unavailable = True
            processed += _hard_delete_deleted_objects_singly(
                objtype, work, count, deadline, outcomes)
            continue
        except ValueError as e:
            # The request was refused whole, most likely for one malformed
            # uuid. Left as a batch it would fail every entry in it on every
            # walk, so this turn goes one object at a time and only the bad
            # entry fails.
            work.extendleft(reversed(batch))
            LOG.with_fields({'object_type': objtype}).warning(
                f'Batch hard delete refused, hard deleting this turn one '
                f'object at a time: {e}')
            processed += _hard_delete_deleted_objects_singly(
                objtype, work, len(batch), deadline, outcomes)
            continue
        processed += len(batch)


# Orphan reconciliation (issue 3534). Zombie repair is excluded for nodes
# (marking a node deleted cascades deletion of its instances) and
# namespaces (which include 'system'); phantom state rows for those types
# are still removed, as a state row with no static row is garbage
# regardless of type.
ZOMBIE_REPAIR_EXCLUDED_TYPES = {'node', 'namespace'}

# Phantom state rows must be at least this old before removal, so object
# creation -- where the static and state rows land moments apart -- is
# never raced. Zombies are instead confirmed by being observed on two
# consecutive sweeps.
ORPHAN_MINIMUM_AGE = 3600

_ZOMBIE_CANDIDATES: dict[str, set[str]] = {}

# A liveness read which finds the tier gone stops this type's repairs
# before anything is written, which is exactly the silence
# SWEEP_WORK_LIST_FAILURE_STREAK exists to break -- and it is invisible
# to that gauge. The work-list read for this type succeeded, because
# that is how these zombies were found, so _record_sweep_read() has
# just cleared this type's streak to zero. Without a streak of its own,
# a reconciler can repair nothing hour after hour while every failure
# gauge an operator has reads zero.
ZOMBIE_LIVENESS_FAILURE_STREAK = Gauge(
    'cluster_zombie_liveness_failure_streak',
    'Consecutive orphan reconciliation passes which stopped before '
    'repairing an object type\'s zombies because a liveness read found '
    'the database tier unavailable, by object type.', ['object_type'])
_ZOMBIE_LIVENESS_STREAK: dict[str, int] = {}

# A liveness read which fails for any other reason -- a row the object
# model cannot parse, say -- costs only that one object, but it will
# fail the same way on every pass for as long as the row is that shape.
# Counted rather than only logged, because a traceback an hour is not
# something anyone alerts on, and the object stays a candidate forever.
ZOMBIE_LIVENESS_ERRORS = Counter(
    'cluster_zombie_liveness_errors_total',
    'Zombie liveness reads which failed for a reason other than the '
    'database tier being unavailable, by object type.', ['object_type'])

# Where each object type's zombie repairs should begin next pass. This
# is _SWEEP_RESUME_AFTER one scale down: without it a zombie whose
# liveness read keeps failing blocks every zombie of its type that
# sorts after it, for as long as it keeps failing, because the pass
# stops at the first one every time.
_ZOMBIE_RESUME_AFTER: dict[str, str] = {}


def _record_zombie_liveness(objtype: str, stopped: bool) -> None:
    """Account one object type's zombie repairs against its streak.

    Called once for every type whose work list this pass read. A pass
    which stopped on an unavailable tier extends the streak; any other
    pass which read the type clears it, including one which found no
    zombies to confirm -- the zombie may have been repaired or deleted
    by some other route, and a streak left at its last value would keep
    an alert firing against a healthy reconciler. A type whose work list
    could not be read is left alone: nothing about its liveness reads
    is known, and the work-list streak is already speaking for it.
    """
    if not stopped:
        if _ZOMBIE_LIVENESS_STREAK.pop(objtype, None):
            ZOMBIE_LIVENESS_FAILURE_STREAK.labels(object_type=objtype).set(0)
        return

    streak = _ZOMBIE_LIVENESS_STREAK.get(objtype, 0) + 1
    _ZOMBIE_LIVENESS_STREAK[objtype] = streak
    ZOMBIE_LIVENESS_FAILURE_STREAK.labels(object_type=objtype).set(streak)


def _repair_zombies(objtype: str, cls: type[dbo], confirmed: set[str]) -> bool:
    """Repair one object type's confirmed zombies.

    Returns False if a liveness read found the database tier
    unavailable, in which case the caller must end the pass. Nothing is
    written for that zombie or any after it; they are all still in
    _ZOMBIE_CANDIDATES, so the next pass confirms and retries them.
    Guessing instead would risk destroying a live object (issue 3836),
    and a tier-wide failure must not spend another _grpc_call retry
    budget per remaining object inside a job whose watchdog is only
    petted between jobs.

    The next pass begins at the zombie after the one that stopped this
    one, in the same way and for the same reason that the sweep begins
    at the object type after the one that stopped the last pass. In a
    fixed order a zombie whose liveness read keeps failing -- a row
    whose attributes query is the one that times out, say -- would be
    reached first every pass and would block every zombie of its type
    that sorts after it, indefinitely.

    A liveness read which fails any other way costs only that one
    object, and is counted: it is about the row's shape, so nothing
    resolves it on its own and the object stays a candidate forever.
    The write arm below is deliberately not counted. Its zombie has
    already been read, so the row is not the problem; a write which
    fails is the tier failing, and the next zombie's liveness read is
    what notices that, stops the pass and extends the streak.
    """
    order = _resume_from(sorted(confirmed), _ZOMBIE_RESUME_AFTER.get(objtype))
    for obj_uuid in order:
        try:
            repaired_state = cls.zombie_repair_state(obj_uuid)
        except DatabaseUnavailable as e:
            LOG.with_fields({
                'object_type': objtype,
                'object_uuid': obj_uuid,
                'error': str(e)
            }).warning('Orphan reconciliation could not tell whether a '
                       'zombie is live, stopping this pass')
            nxt = (order.index(obj_uuid) + 1) % len(order)
            _ZOMBIE_RESUME_AFTER[objtype] = order[nxt]
            return False
        except Exception as e:
            ZOMBIE_LIVENESS_ERRORS.labels(object_type=objtype).inc()
            util_exceptions.ignore_exception(
                f'zombie repair of {objtype} {obj_uuid}', e)
            continue

        try:
            if not mariadb.set_state(
                    ObjectType(objtype), obj_uuid,
                    State(value=repaired_state,
                          update_time=time.time(),
                          message=('reconciled object with no state '
                                   f'row to {repaired_state}'))):
                continue

            if repaired_state in cls.ACTIVE_STATES:
                audit = ('the orphan reconciliation sweep found this '
                         'object live with no state row and marked it '
                         f'{repaired_state}')
                log_message = ('Orphan reconciliation repaired live '
                               f'zombie object to {repaired_state}')
            else:
                audit = ('the orphan reconciliation sweep marked this '
                         f'object {repaired_state} because it had no '
                         'state row')
                log_message = ('Orphan reconciliation marked zombie '
                               f'object {repaired_state}')
            eventlog.add_event(EVENT_TYPE_AUDIT, objtype, obj_uuid, audit)
            LOG.with_fields({
                'object_type': objtype,
                'object_uuid': obj_uuid,
                'repaired_state': repaired_state
            }).info(log_message)
        except Exception as e:
            util_exceptions.ignore_exception(
                f'zombie repair of {objtype} {obj_uuid}', e)
    _ZOMBIE_RESUME_AFTER.pop(objtype, None)
    return True


def _reconcile_zombies_of(objtype: str, stateless: list[str]) -> bool:
    """Confirm and repair one object type's zombies from its work list.

    Returns False only if a liveness read found the database tier
    unavailable, which is the one outcome that extends the type's
    liveness streak. Every other way through -- no zombie confirmed yet,
    the zombies having gone by some other route, a class lookup that
    failed -- is a pass which reached the type and did not stop on it,
    so it has to read as one. Keeping the confirmation inside this
    function is what lets the caller account every type it read exactly
    once; an early return in the caller is how a streak gets stranded at
    its last value after the zombie it was counting has been deleted.
    """
    current = set(stateless)
    confirmed = current & _ZOMBIE_CANDIDATES.get(objtype, set())
    _ZOMBIE_CANDIDATES[objtype] = current
    if not confirmed:
        return True

    # Which state a zombie is repaired to is the class's decision, not
    # ours (issue 3836). Without the class there is no way to ask, and
    # falling back to deleted is the one answer that can destroy a live
    # object, so this type's zombies are left alone. They stay
    # candidates, so they are confirmed again next pass.
    try:
        cls = get_object_class(objtype)
    except Exception as e:
        util_exceptions.ignore_exception(
            f'zombie repair class lookup for {objtype}', e)
        return True

    return _repair_zombies(objtype, cls, confirmed)


@util_general.recorded_method
def reconcile_orphaned_objects():
    """Remove phantom state rows and repair zombie static rows.

    Phantoms (an object_states row whose static-values row is gone) are
    deleted server-side. Zombies (a static-values row with no
    object_states row) are invisible to every state-driven iterator,
    forever, so once one has been seen on two consecutive passes it is
    given the state its class's zombie_repair_state() returns.

    For most types that is deleted, which makes the zombie visible to
    the regular deleted-object sweep; that sweep then hard deletes it
    through the normal path. A type whose read path honours a stateless
    object (a namespace key, trusted issuer or mapping rule with its
    attributes row present) is instead repaired forward to created, so
    that reconciliation never destroys something a reader would still
    honour (issue 3836). If that liveness read finds the database tier
    unavailable, nothing is written, the pass stops and the zombie is
    retried on the next pass.

    Runs only on the elected cluster node.
    """
    for objtype in mariadb.ORPHAN_RECONCILABLE_OBJECT_TYPES:
        deleted = mariadb.delete_orphaned_object_states(
            ObjectType(objtype), time.time() - ORPHAN_MINIMUM_AGE)
        if deleted:
            LOG.with_fields({
                'object_type': objtype,
                'deleted': deleted
            }).info('Orphan reconciliation removed phantom state rows')

    deleted = mariadb.delete_orphaned_artifact_attributes()
    if deleted:
        LOG.with_fields({'deleted': deleted}).info(
            'Orphan reconciliation removed orphaned artifact attributes')

    zombie_types = [t for t in mariadb.ORPHAN_RECONCILABLE_OBJECT_TYPES
                    if t not in ZOMBIE_REPAIR_EXCLUDED_TYPES]
    for objtype in _sweep_object_types('reconcile_orphans', zombie_types):
        # Same two shapes, same treatment as the deleted-object sweep:
        # a per-reply failure only costs this object type's zombies, but
        # a tier-wide one ends the pass rather than spending another
        # retry budget per remaining type inside a job whose watchdog is
        # only petted between jobs. The next pass resumes after whichever
        # type stopped this one, so a persistently slow type cannot
        # permanently hide the ones behind it.
        work = _stateless_work_list('reconcile_orphans', ObjectType(objtype))
        if work.uuids is None:
            if work.tier_unavailable:
                _record_sweep_stopped(
                    'reconcile_orphans', zombie_types, objtype)
                break
            continue

        stopped = not _reconcile_zombies_of(objtype, work.uuids)
        _record_zombie_liveness(objtype, stopped)
        if stopped:
            # The tier went away mid-pass. Same treatment as a
            # tier-wide work-list failure above, for the same reason.
            _record_sweep_stopped('reconcile_orphans', zombie_types, objtype)
            break
    else:
        _record_sweep_completed('reconcile_orphans')


def clear_scheduler_capacity_metrics() -> None:
    """Drop the capacity gauges when this node stops being the leader.

    The cluster-wide gauges describe singleton cluster state rather than
    this node's own work, so a demoted node that keeps exporting its
    final values leaves two nodes publishing contradictory cluster
    numbers until the demoted one restarts. Counters do not have this
    problem -- they are monotonic and aggregate correctly across nodes --
    but these are gauges, so the demoted node has to stop answering. The
    newly elected node repopulates all of them on its first pass.

    The last-success and last-duration gauges are deliberately left
    alone. They describe this node's own last pass, not cluster state,
    and are worth keeping for debugging ("when did this node last
    reconcile successfully?"). They are also unlabelled, so they cannot
    be removed the way a label set can -- only overwritten. That means a
    freshness alert on them must aggregate across instances or it will
    fire forever on every node that has ever held the lock; see
    docs/operator_guide/database.md for the query.
    """
    for node_uuid in _CAPACITY_EXPORTED_NODES:
        for gauge in (SCHEDULER_CAPACITY_NODE_LIMIT,
                      SCHEDULER_CAPACITY_NODE_USED):
            for resource in mariadb.CAPACITY_DIMENSIONS:
                try:
                    gauge.remove(node_uuid, resource)
                except KeyError:
                    pass
        try:
            SCHEDULER_CAPACITY_NODE_EXPECTED_DEMAND.remove(node_uuid)
        except KeyError:
            pass
    _CAPACITY_EXPORTED_NODES.clear()

    for gauge in (SCHEDULER_CAPACITY_CLUSTER_TOTAL,
                  SCHEDULER_CAPACITY_CLUSTER_CLAIMED,
                  SCHEDULER_CAPACITY_CLUSTER_UNCLAIMED_USED):
        for resource in mariadb.CAPACITY_DIMENSIONS:
            try:
                gauge.remove(resource)
            except KeyError:
                pass


def _event_relocated_holds(message: str, holds: list[dict[str, Any]]) -> None:
    """Record on each claim which of its bookings the pass just moved.

    The reconcile pass runs inside sf-database, which emits no events of
    its own: it reports what it did in the reply and the caller writes
    the history, which is the convention the placement admission
    already follows. Without this a holder whose booking was displaced
    has no way to find out from the claim it paid for.

    Grouped by claim, so a claim that lost several bookings gets one
    event naming them all rather than a burst a reader has to
    correlate -- the same shape a release events in, and for the same
    reason.

    A claim whose object has gone between the pass and here is logged
    and skipped. It cannot be evented, and failing the whole task for
    it would cost the pass's metrics and log line as well.
    """
    by_claim: dict[str, list[dict[str, Any]]] = {}
    for hold in holds:
        by_claim.setdefault(hold['claim'], []).append(hold)

    for claim_uuid, claim_holds in by_claim.items():
        claim = NamespaceClaim.from_db(claim_uuid, suppress_failure_audit=True)
        if not claim:
            LOG.with_fields({
                'namespace_claim': claim_uuid,
                'holds': [hold['hold'] for hold in claim_holds]
            }).warning('Cannot record moved shape holds: the claim has gone')
            continue
        claim.event_relocated_holds(message, claim_holds)


# Which nodes this process has already evented as overbooked, and on
# which dimensions. Overbooking is a standing condition rather than an
# occurrence: nothing corrects it, and it clears only as the instances
# which caused it are deleted. An event is a durable, queryable record
# (AGENTS.md: events and logs are different channels), so eventing it
# per pass would put roughly 288 identical rows a day on a node's own
# history until somebody deleted an instance, and drown the history an
# operator reads it for. This is the same once-per-distinct-condition
# memory _force_capacity_reconcile() keeps, for the same reason.
#
# Process-local and deliberately not persisted. It is rebuilt from the
# first pass after a restart or a change of elected node, which events
# the standing condition once more -- the news is cheap to repeat once
# and a new process has no reason to trust the previous holder's
# observations. _event_overbooked_nodes() is what maintains it.
_OVERBOOKED_EVENTED: dict[str, frozenset[str]] = {}


def _event_overbooked_nodes(nodes: list[dict[str, Any]]) -> None:
    """Record on each node that its counters stand over one of its limits.

    One event per node, however many dimensions are over: the news is
    that this node has been committed past what it has, and the
    dimensions are detail inside that. Three events for one node would
    read as three problems.

    One event per *transition*, not per pass. The event is written the
    first pass which finds a node overbooked, and again when the set of
    dimensions over it changes -- which is a different piece of news --
    and not again while the same condition simply persists. The warning
    log and the counter stay unconditional: the log is the right channel
    for a repeated finding, the counter answers "how often", and
    ``GET /admin/resources``' ``overbooked_nodes`` answers "is it true
    now". The event answers "when did this start", which is what it can
    answer honestly. See _OVERBOOKED_EVENTED above for why the memory is
    process-local.

    **Called on every pass, including one which found nothing**, because
    the memory is what this prunes: a node that stops being overbooked
    is forgotten here, so that becoming overbooked again is a transition
    and events again rather than being swallowed as "already said".

    Nothing is corrected. A ground-truth writer -- the cleaner
    recording a libvirt domain that already exists -- is admitted
    without the guards, so it can book past whatever a holder had
    reserved, and a guard cannot refuse a domain which is already
    running. Displacing a holder's booking for it would punish the
    holder for somebody else's domain, and the condition clears itself
    as the instances which caused it are deleted. So this is history
    for whoever asks why a node refused a create, and nothing more.

    A node whose object has gone between the pass and here is logged
    and skipped, for the reason _event_relocated_holds() skips a
    vanished claim -- and is left out of the memory, so the next pass
    tries again rather than counting an event it could not write as
    said.
    """
    evented: dict[str, frozenset[str]] = {}
    for node in nodes:
        node_uuid = node['node_uuid']
        dimensions = node['dimensions']
        over = frozenset(dimensions)
        LOG.with_fields({
            'node': node_uuid,
            'dimensions': dimensions,
        }).warning('Node capacity counters exceed its limits')

        if _OVERBOOKED_EVENTED.get(node_uuid) == over:
            # The same condition as last pass, already in the node's
            # history. Remembered, not re-evented.
            evented[node_uuid] = over
            continue

        node_obj = Node.from_db(node_uuid, suppress_failure_audit=True)
        if not node_obj:
            LOG.with_fields({'node': node_uuid}).warning(
                'Cannot record an overbooked node: the node has gone')
            continue
        node_obj.add_event(
            EVENT_TYPE_AUDIT,
            'node capacity counters exceed its limits on '
            f'{", ".join(dimensions)}; a ground-truth write has booked past '
            'what this node has, which clears as its instances are deleted',
            extra={'dimensions': dimensions})
        evented[node_uuid] = over

    # Replaced rather than updated, so a node absent from this pass is
    # forgotten. Reached only if nothing above raised: a failed write
    # leaves the whole memory as it was and the next pass says it all
    # again, which is the direction that cannot lose an event.
    _OVERBOOKED_EVENTED.clear()
    _OVERBOOKED_EVENTED.update(evented)


@util_general.recorded_method
def reconcile_scheduler_capacity() -> None:
    """Run the scheduler capacity reconciler cadence.

    Runs only on the elected cluster node. One pass is a single
    mariadb.reconcile_scheduler_capacity() RPC which expires stale
    claims, refreshes the node capacity rows from node_metrics,
    recomputes usage and expected demand, re-places or displaces the
    shape holds of any node which has just lost its capacity row, and
    recomputes the cluster singleton row. Placement admits against the
    counters in those tables, and a counter is only as good as its last
    recompute from ground truth, so this task's job is to keep the
    tables fresh and export what it saw as prometheus metrics and one
    structured log line per pass. It is a reconciler rather than a
    reaper: there are no abandoned rows to steal, only counters to
    correct, and any drift it corrects indicates a bug. See
    docs/plans/PLAN-scheduler-reservations-phase-02-capacity-tables.md.

    The one thing it writes that is not a counter is a claim's event
    history, for the bookings the pass moved: sf-database reports those
    and emits no events, so this is where a holder's record of them is
    made. That writing is best effort and happens after the pass has
    been counted, for the reasons set out where it is done.
    """
    SCHEDULER_CAPACITY_PASSES.inc()

    start_time = time.time()
    try:
        reply = mariadb.reconcile_scheduler_capacity()
    except Exception as e:
        util_exceptions.ignore_exception('scheduler capacity reconcile', e)
        reply = None
    duration = time.time() - start_time
    # Set before the failure return: a slow-then-failing pass is exactly
    # when an operator wants to know how long it ran, and leaving the
    # gauge at the last successful pass's duration hides that.
    SCHEDULER_CAPACITY_LAST_DURATION.set(duration)

    if not reply:
        SCHEDULER_CAPACITY_FAILURES.inc()
        LOG.with_fields({'duration': duration}).warning(
            'Scheduler capacity reconcile pass failed')
        return

    # Drift is the whole point of the reconcile pass: it recomputes the
    # used_* counters from ground truth and silently overwrites whatever
    # the incremental admit/release path had left behind. The reply
    # carries the per-node before/after difference, so summarise it here
    # -- without this the pass logs membership and timing only, and a
    # correction of a used_* counter leaves no trace at all. That made
    # "the reconciler reports zero drift" unverifiable from logs, which
    # is exactly what a soak of a change to the admit/release path needs
    # to check.
    drifted_nodes = 0
    drift_magnitude = {resource: 0 for resource in mariadb.CAPACITY_DIMENSIONS}

    seen_nodes = set()
    for node in reply['nodes']:
        node_uuid = node['node_uuid']
        seen_nodes.add(node_uuid)
        deltas = {resource: node.get('delta_used_%s' % resource, 0)
                  for resource in mariadb.CAPACITY_DIMENSIONS}
        if any(deltas.values()):
            drifted_nodes += 1
            for resource, delta in deltas.items():
                drift_magnitude[resource] += abs(delta)
            LOG.with_fields({
                'node': node_uuid,
                **{'delta_used_%s' % r: d for r, d in deltas.items()}
            }).warning('Scheduler capacity counters drifted, corrected')
        for resource in mariadb.CAPACITY_DIMENSIONS:
            SCHEDULER_CAPACITY_NODE_LIMIT.labels(
                node=node_uuid, resource=resource).set(node[f'limit_{resource}'])
            SCHEDULER_CAPACITY_NODE_USED.labels(
                node=node_uuid, resource=resource).set(node[f'used_{resource}'])
        SCHEDULER_CAPACITY_NODE_EXPECTED_DEMAND.labels(
            node=node_uuid).set(node['expected_demand'])

    # Remove label sets for nodes which have left the cluster since the
    # last pass. Removing a label set which was never exported (for
    # example after a daemon restart) raises KeyError, so guard each.
    for node_uuid in _CAPACITY_EXPORTED_NODES - seen_nodes:
        for gauge in (SCHEDULER_CAPACITY_NODE_LIMIT,
                      SCHEDULER_CAPACITY_NODE_USED):
            for resource in mariadb.CAPACITY_DIMENSIONS:
                try:
                    gauge.remove(node_uuid, resource)
                except KeyError:
                    pass
        try:
            SCHEDULER_CAPACITY_NODE_EXPECTED_DEMAND.remove(node_uuid)
        except KeyError:
            pass
    _CAPACITY_EXPORTED_NODES.clear()
    _CAPACITY_EXPORTED_NODES.update(seen_nodes)

    cluster = reply['cluster']
    for resource in mariadb.CAPACITY_DIMENSIONS:
        SCHEDULER_CAPACITY_CLUSTER_TOTAL.labels(
            resource=resource).set(cluster[f'total_{resource}'])
        SCHEDULER_CAPACITY_CLUSTER_CLAIMED.labels(
            resource=resource).set(cluster[f'claimed_{resource}'])
        SCHEDULER_CAPACITY_CLUSTER_UNCLAIMED_USED.labels(
            resource=resource).set(cluster[f'unclaimed_used_{resource}'])

    # The bookings this pass moved off a node which left service. Read
    # with a default because a reply from an sf-database that predates
    # the fields carries neither, and a pass that cannot report them is
    # still a pass worth counting.
    replaced_holds = reply.get('replaced_holds') or []
    displaced_holds = reply.get('displaced_holds') or []
    SCHEDULER_CAPACITY_HOLDS_REPLACED.inc(len(replaced_holds))
    SCHEDULER_CAPACITY_HOLDS_DISPLACED.inc(len(displaced_holds))
    if displaced_holds:
        # Named individually as well, because this is the outcome an
        # operator or a holder has to act on: the server never re-books
        # a displaced booking, so it defends nothing until its holder
        # books again.
        for hold in displaced_holds:
            LOG.with_fields({
                'namespace_claim': hold['claim'],
                'namespace': hold['namespace'],
                'hold': hold['hold'],
                'left_node': hold['left_node'],
                'cpus': hold['cpus'],
                'memory_mb': hold['memory_mb'],
                'disk_gb': hold['disk_gb'],
            }).warning('Shape hold displaced: no node had room for it')

    # Nodes this pass found committed past a limit. Read with a default
    # for the same reason the two hold lists are: an sf-database that
    # predates the field reports no overbooking rather than failing the
    # pass.
    overbooked_nodes = reply.get('overbooked_nodes') or []
    SCHEDULER_CAPACITY_NODES_OVERBOOKED.inc(len(overbooked_nodes))

    SCHEDULER_CAPACITY_LAST_SUCCESS.set(time.time())

    LOG.with_fields({
        'nodes': len(reply['nodes']),
        'nodes_added': reply['nodes_added'],
        'nodes_removed': reply['nodes_removed'],
        'claims_expired': reply['claims_expired'],
        'drifted_nodes': drifted_nodes,
        **{'drift_%s' % r: m for r, m in drift_magnitude.items()},
        'holds_replaced': len(replaced_holds),
        'holds_displaced': len(displaced_holds),
        'nodes_overbooked': len(overbooked_nodes),
        'duration': duration
    }).info('Scheduler capacity reconcile pass complete')

    # The event history for what this pass did, written after the pass
    # has been counted and declared complete, and guarded in its own
    # right. Both of these read objects and write events, so unlike
    # everything else between the reply and the success gauge -- which
    # is metric setting and logging -- they can raise when the database
    # has gone away since the pass committed.
    #
    # Two things turn on that. The pass has already committed, so the
    # counters are corrected and the bookings moved whatever happens
    # here; letting it raise would leave SCHEDULER_CAPACITY_LAST_SUCCESS
    # stale and emit no completion line, which is exactly what alerting
    # reads as a reconciler that has stopped working. And an exception
    # escaping a scheduled job ends the whole maintenance batch
    # (_run_due_scheduled_jobs(): a job that raises skips the rest of
    # the batch and stays due), so an unwritten event would also cost
    # every job sorted after this one its turn. A lost event history is
    # worth neither. _event_relocated_holds() already says as much
    # about a claim which has gone; this is the same judgement extended
    # to the database being unreachable rather than the object being
    # absent.
    try:
        if replaced_holds:
            _event_relocated_holds(
                'shape holds re-placed because their node left service',
                replaced_holds)
        if displaced_holds:
            _event_relocated_holds(
                'shape holds displaced because their node left service and '
                'no node had room for them', displaced_holds)
        # Unconditional, unlike the two above: this one prunes its own
        # memory of what it has already evented, and a pass which found
        # nothing is exactly the pass that has to forget.
        _event_overbooked_nodes(overbooked_nodes)
    except Exception as e:
        util_exceptions.ignore_exception(
            'scheduler capacity reconcile eventing', e)
