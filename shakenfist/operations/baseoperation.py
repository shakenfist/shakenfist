import time
from enum import Enum
from types import ModuleType
from typing import Any, Optional, Union, cast

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_STATUS
from shakenfist.constants import EVENT_TYPE_USAGE
from shakenfist import eventlog
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.operations.error_report import ErrorReport
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations.baseclusteroperation import TERMINAL_OPERATION_STATES
from shakenfist.util import exceptions as util_exceptions


class BaseOperationException(Exception):
    def __init__(self, message: str) -> None:
        self.message = message


class InvalidPriorityException(BaseOperationException):
    def __init__(self, task: str, priority: str) -> None:
        super().__init__(f'{priority} is not a valid priority')


class CannotDeferUnqueued(Exception):
    ...


# The dependency-wait silence budget, in defers: how long a dependency
# may go without showing progress before its dependants give up on it
# (see ``dependency_wait_exhausted``). Without a bound a dependency which
# never reaches a terminal state parks its dependants invisibly until the
# client's own timeout fires (issue 3992). Both dispatchers share the
# same back-off ladder (0.1s doubling to a 15s cap), so 30 defers is
# 355.5 seconds -- inside a typical client-side create timeout, so the
# abort is what the client sees rather than its own deadline.
DEPENDENCY_DEFER_BUDGET = 30

# DEPENDENCY_DEFER_BUDGET in seconds of the back-off ladder, asserted
# against the ladder by a test so that the figure cannot drift.
DEPENDENCY_DEFER_BUDGET_SECONDS = 355.5

# The ceiling on a whole dependency wait, in defers, whatever progress
# the dependency reports. Progress resets the silence budget, so without
# a ceiling a dependency which reports progress forever parks its
# dependants forever, which is issue 3992 by a different road. 240 defers
# is 3505.5 seconds of the ladder, over three times the slower of issue
# 4748's two measured transfers (443 MB at 0.46 MB/s, 961 seconds). The
# same issue records fetches of 50 to 74 minutes, two of them past this
# ceiling, in an episode whose transfers all finished together, which is
# the signature of a stalled server. A stalled transfer reports no
# progress, so the silence budget, not this ceiling, ends such a wait.
DEPENDENCY_WAIT_CEILING = 240

# The work item keys which carry an operation's dependency-wait record
# from one defer to the next. Written by ``dependency_wait_record()``
# and read by ``restore_dependency_wait()``, and named only there, so
# that the writer and the dispatchers' reads cannot disagree.
_WORK_ITEM_PROGRESS_TOKEN = 'dep_progress_token'
_WORK_ITEM_PROGRESS_SEEN_AT = 'dep_progress_seen_at'
_WORK_ITEM_WAIT_STARTED = 'dep_wait_started'


class BaseOperation(dbo):
    # docs/developer_guide/state_machine.md has a description of these states.
    STATE_QUEUED = 'queued'
    STATE_PREFLIGHT = 'preflight'
    STATE_EXECUTING = 'executing'
    STATE_COMPLETE = 'complete'
    STATE_ABORT = 'abort'

    ACTIVE_STATES = {dbo.STATE_CREATED, STATE_QUEUED, STATE_EXECUTING,
                     STATE_COMPLETE}


# How a cluster-operation dispatcher classifies a dependency's state.
# Both shakenfist/daemons/queues/workitem.py and
# shakenfist/daemons/network/workitem.py walk depends_on and runs_after
# the same way, and each used to carry its own copy of these two lists
# inline -- which is how the two could come to disagree about a state,
# and why a derived test could not hold either of them to the
# vocabulary. One classification, one test.
#
# STATE_COMPLETE is the only state which satisfies a depends_on edge,
# and the walks name it rather than it being a third tuple here: a
# state in neither tuple below has to be *held*, not satisfied, so
# there is nothing a third tuple could be used for.
#
# STATE_INITIAL and STATE_PREFLIGHT are classified as pending although
# BaseClusterOperation.state_targets can reach neither -- a cluster
# operation is created already queued. They are base-object states a
# row could physically carry, and "wait for it" is the right answer for
# both, so they are named rather than left to the unknown-state arm.
DEPENDENCY_FAILED_STATES = (
    dbo.STATE_ERROR,
    dbo.STATE_DELETED,
    BaseOperation.STATE_ABORT,
)
DEPENDENCY_PENDING_STATES = (
    dbo.STATE_INITIAL,
    BaseOperation.STATE_QUEUED,
    BaseOperation.STATE_PREFLIGHT,
    BaseOperation.STATE_EXECUTING,
)


def dependency_wait_exhausted(
        op: 'BaseClusterOperation', dep_op: 'BaseClusterOperation') -> bool:
    """Has op waited long enough for dep_op that it should give up?

    True once either budget is spent:

    * ``DEPENDENCY_WAIT_CEILING`` defers in total, whatever the
      dependency claims. Checked first, so it is the exact bound.
    * ``DEPENDENCY_DEFER_BUDGET`` defers since the dependency last
      showed progress. A dependency whose ``progress_token()`` is None
      has never shown any, so for it this is the whole wait.

    The dependency is only asked for its token once the silence budget
    has run out, so below that this costs two integer comparisons.
    ``progress_token()`` costs database reads for the operations which
    implement it, and asking on every defer would put a fixed-rate read
    on the tier for every waiting operation.

    Updates op's progress record as a side effect, and ``defer()``
    carries the record into the next work item. There is one record per
    operation, not per dependency, and it is scoped by the dependency's
    uuid so that one dependency completing and handing the wait to the
    next reads as progress. The depends_on walks stop at the first unmet
    dependency, so there the record always describes the one being
    waited on. The runs_after walks do not: they warn past a dependency
    whose budget is spent and ask the next, so a second runs_after
    dependency which is making progress refreshes the silence budget of
    a wedged sibling. ``DEPENDENCY_WAIT_CEILING`` bounds that.

    A module function rather than a method because much of the suite
    drives the walks with a ``MagicMock`` operation, which would answer
    a method call truthily.
    """
    if op.dependency_wait_started is None:
        op.dependency_wait_started = time.time()

    if _at_wait_ceiling(op):
        return True

    silent_defers = op.current_defer_count - op.dependency_progress_seen_at
    if silent_defers < DEPENDENCY_DEFER_BUDGET:
        return False

    token = dep_op.progress_token()
    if token is not None:
        observed = f'{dep_op.uuid}:{token}'
        if observed != op.dependency_progress_token:
            op.dependency_progress_token = observed
            op.dependency_progress_seen_at = op.current_defer_count
            return False

    return True


def _at_wait_ceiling(op: 'BaseClusterOperation') -> bool:
    """Whether op has spent ``DEPENDENCY_WAIT_CEILING``, which both
    the decision to give up and the report of why ask."""
    return op.current_defer_count >= DEPENDENCY_WAIT_CEILING


def dependency_wait_record(
        op: 'BaseClusterOperation') -> dict[str, Union[str, int, float]]:
    """The work item fields which carry op's dependency wait to its next
    defer. Empty when there is nothing to carry, so a work item for an
    operation which never waited is unchanged."""
    record: dict[str, Union[str, int, float]] = {}
    if op.dependency_progress_token is not None:
        record[_WORK_ITEM_PROGRESS_TOKEN] = op.dependency_progress_token
        record[_WORK_ITEM_PROGRESS_SEEN_AT] = op.dependency_progress_seen_at
    if op.dependency_wait_started is not None:
        record[_WORK_ITEM_WAIT_STARTED] = op.dependency_wait_started
    return record


def restore_dependency_wait(
        op: 'BaseClusterOperation', work_item: dict[str, Any]) -> None:
    """Set op's dependency-wait record from a dequeued work item, which
    both dispatchers do before walking op's dependencies. Absent fields
    -- a work item from before the record existed, or a dependency with
    no progress to show -- leave the silence budget running from the
    start of the wait."""
    op.dependency_progress_token = work_item.get(_WORK_ITEM_PROGRESS_TOKEN)
    op.dependency_progress_seen_at = work_item.get(
        _WORK_ITEM_PROGRESS_SEEN_AT, 0)
    op.dependency_wait_started = work_item.get(_WORK_ITEM_WAIT_STARTED)


def get_all_node_queues(node_uuid: str) -> list[str]:
    return (get_node_user_facing_node_queues(node_uuid) +
            get_general_user_facing_node_queues() +
            get_node_background_node_queues(node_uuid) +
            get_general_background_node_queues())


def get_all_user_facing_node_queues(node_uuid: str) -> list[str]:
    return (get_node_user_facing_node_queues(node_uuid) +
            get_general_user_facing_node_queues())


def get_all_background_node_queues(node_uuid: str) -> list[str]:
    return (get_node_background_node_queues(node_uuid) +
            get_general_background_node_queues())


def get_node_user_facing_node_queues(node_uuid: str) -> list[str]:
    return [
        f'{node_uuid}-clusteroperation-user_waiting',
        f'{node_uuid}-clusteroperation-user_facing',
        f'{node_uuid}-clusteroperation-user_facing_high_io'
    ]


def get_node_background_node_queues(node_uuid: str) -> list[str]:
    return [
        f'{node_uuid}-clusteroperation-background',
        f'{node_uuid}-clusteroperation-background_high_io'
    ]


def get_general_user_facing_node_queues() -> list[str]:
    return [
        'any-clusteroperation-user_waiting',
        'any-clusteroperation-user_facing',
        'any-clusteroperation-user_facing_high_io'
    ]


def get_general_background_node_queues() -> list[str]:
    return [
        'any-clusteroperation-background',
        'any-clusteroperation-background_high_io'
    ]


def get_all_network_queues() -> list[str]:
    return [
        'networknode-clusteroperation-user_waiting',
        'networknode-clusteroperation-user_facing',
        'networknode-clusteroperation-user_facing_high_io',
        'networknode-clusteroperation-background',
        'networknode-clusteroperation-background_high_io'
    ]


def get_node_network_queues(node_uuid: str) -> list[str]:
    return [
        f'{node_uuid}-network-user_waiting',
        f'{node_uuid}-network-user_facing',
        f'{node_uuid}-network-user_facing_high_io',
        f'{node_uuid}-network-background',
        f'{node_uuid}-network-background_high_io',
    ]


class BaseClusterOperation(BaseOperation):
    # Note that cluster operations are created in etcd transactions and don't
    # have .new() methods. They therefore jump straight to queued as an initial
    # state.

    # Tasks whose effect is idempotent against a single target -- i.e. running
    # one op suffices for any number of sibling ops with the same task on the
    # same target. The canonical example is ``network_apply_update_dnsmasq``:
    # the config is regenerated from current DB state, so 6 enqueued ops on
    # the same network produce the same final config as 1. Subclasses
    # override with a frozenset of their schema's ``model_tasks``; the base
    # default is empty (no coalescing).
    #
    # ``coalescible_key_columns`` names the indexed columns on the
    # ``cluster_operations`` table which together identify "the same
    # work" when finding sibling ops -- typically the foreign keys for
    # the target objects (``network_uuid``, ``instance_uuid``,
    # ``node_uuid``). A sibling has to match every column in the tuple,
    # so a two-column key is strictly narrower than a one-column one: a
    # key of ``('network_uuid', 'node_uuid')`` can tell one hypervisor's
    # work on a network apart from another's, which the network alone
    # cannot. The value for each column is read off the operation as an
    # attribute of the same name; an attribute which is ``None`` binds
    # as ``IS NULL``, which narrows the key rather than dropping it --
    # a cluster-wide NetOp has no ``node_uuid``, and folds only the
    # other operations which also have none.
    #
    # It must be non-empty whenever ``coalescible_tasks`` is non-empty;
    # both are read together by the dispatcher (worker-side fold) and by
    # ``create_and_enqueue`` (enqueue-side dedup). The *first* column is
    # also the operation's routing key in the sf-net dispatcher, and is
    # the object the fold's audit event is recorded against.
    coalescible_tasks: 'frozenset[Enum]' = frozenset()
    coalescible_key_columns: tuple[str, ...] = ()

    # The dependency-wait progress record, set by both dispatchers from
    # the work_item payload and carried into the next one by defer().
    # ``dependency_progress_token`` is the last progress token observed
    # on the dependency this operation is waiting for, and
    # ``dependency_progress_seen_at`` the defer count at which it was
    # observed. Together they let the silence budget be spent from the
    # last sign of life rather than from the start of the wait, and both
    # survive a daemon restart for the same reason current_defer_count
    # does: they live in the work item, not in a worker's memory.
    #
    # Class attributes rather than ``__init__`` assignments, which is
    # where ``current_defer_count`` sits, because ``defer()`` reads them
    # on every path and a good deal of the codebase builds an operation
    # with ``__new__`` to avoid needing database rows. An instance
    # assignment shadows these on the first write, so nothing is shared.
    dependency_progress_token: Optional[str] = None
    dependency_progress_seen_at: int = 0

    # When this operation first deferred for the dependency it is now
    # waiting on, as a wall clock. Carried in the work item beside the
    # rest, and reported when the wait is abandoned. The work item can
    # move between nodes, so clock skew shows up in the reported wait,
    # as it does in ``queue_seconds``.
    #
    # Real elapsed seconds rather than a figure derived from the defer
    # ladder, because the two are not the same number: the ladder says
    # what the delays add up to, and a busy dispatcher takes longer than
    # that. The abandon message is read by whoever is holding five
    # identical issues wondering how long the thing actually waited, so
    # it should say, not estimate.
    dependency_wait_started: Optional[float] = None

    # Whether this operation may be re-run from its first task after
    # being interrupted at a point it did not choose.
    #
    # ``defer_with_backoff()`` also moves an operation from executing
    # back to queued, but a task defers where it decided to, having
    # either not yet done or already undone anything which matters.
    # sf-queues' startup recovery re-queues an operation the previous
    # process was killed in the middle of (#4543), and that SIGKILL can
    # land anywhere: part way through a libvirt attach, between writing
    # a blob and recording it, or after enqueuing a follow-up operation
    # but before the operation which enqueued it completed. A type
    # whose tasks converge on a desired state does not care; one which
    # creates or appends applies its side effects a second time.
    #
    # ``False`` means "error me rather than re-run me", which is what
    # the reaper's orphan pass did before startup recovery existed. The
    # audit behind each declaration is in
    # docs/developer_guide/database_internals.md, and a new operation
    # type has to make the same decision -- which
    # test_queues_startup_recovery pins by enumerating every class.
    RESTARTABLE: bool = True

    # The tasks which a missing target has already satisfied, declared by
    # each operation class against its own schema's ``model_tasks``. The
    # base default is empty, which means every task of an unclassified
    # operation type errors when its target is gone -- a final state,
    # which is the part that matters. See ``end_for_missing_target``.
    tasks_satisfied_by_missing_target: 'frozenset[Enum]' = frozenset()

    def execution_duration_extra(
            self,
            start_time: float,
            queue_name: Optional[str],
            dequeued_at: Optional[float] = None,
            deliveries: Optional[int] = None
    ) -> dict[str, Any]:
        """Build the ``extra`` payload for the end-of-op event.

        One end-of-op event carries the queue-wait time, the execution
        duration and the coalescing instrumentation, because both
        dispatchers can see all of it here and a second event would
        double the eventlog cost on the critical path -- which
        profiling identified as the largest per-op overhead the
        queue-performance work added.

        This lives on the operation rather than in either dispatcher
        because both of them emit it and
        ``tools/queue-wait-report.py`` reads one stream carrying
        events from both. Two copies of the field names is two chances
        for them to drift apart, and a report which silently sees a
        field from only one dispatcher understates whatever it
        measures.

        ``wait_seconds`` and its companions are only populated when
        the op carries a ``created_at`` -- that is, when it was loaded
        from the cluster_operations table rather than constructed
        in-memory outside the dispatch path.

        ``dequeued_at`` is when the dispatcher's claim returned this
        item, which splits ``wait_seconds`` into the two things it used
        to conflate: ``queue_seconds`` is time the row sat in the
        database queue unclaimed, and ``dispatch_seconds`` is time this
        daemon held it after claiming it. Without the split the only
        intermediate events an operation emits are its deferrals, so an
        operation which never deferred -- about nine in ten of the long
        waits -- had its whole wait as a single bracket with nothing
        inside it, and "nobody asked for this queue" could not be told
        from "we had it and sat on it" (issue 3974). Both ends of
        ``dispatch_seconds`` are this node's clock, but ``created_at``
        may have been taken on another node, so ``queue_seconds``
        carries any skew between the two and can come out negative.
        Neither half is clamped, so they still sum to ``wait_seconds``,
        which has always had the same exposure.

        ``deliveries`` is how many times the work item has been handed
        out, this delivery included. ``defer_count`` counts deliberate
        deferrals only, so without it a redelivery after a crashed or
        lost worker is indistinguishable from a first delivery. Zero
        means an sf-database too old to report it, and is left out
        rather than reported as a first delivery.
        """
        extra: dict[str, Any] = {'seconds': time.time() - start_time}
        if self.created_at is not None:
            extra['wait_seconds'] = start_time - self.created_at
            extra['defer_count'] = self.current_defer_count
            extra['queue_name'] = queue_name
            if dequeued_at is not None:
                extra['dequeued_at'] = dequeued_at
                extra['queue_seconds'] = dequeued_at - self.created_at
                extra['dispatch_seconds'] = start_time - dequeued_at

        if deliveries:
            extra['deliveries'] = deliveries

        if self.coalesce_outcome is not None:
            extra['coalesce_outcome'] = self.coalesce_outcome
        if self.coalesce_seconds is not None:
            extra['coalesce_seconds'] = self.coalesce_seconds
        if self.coalesce_folded is not None:
            extra['coalesce_folded'] = self.coalesce_folded
        return extra

    def ended_without_executing_extra(
            self, outcome: str, reason: str) -> dict[str, Any]:
        """Build the ``extra`` payload for an operation a dependency ended.

        An operation which a ``depends_on`` dependency ends before it
        runs never emits ``execution duration``, so without this event
        it is indistinguishable, in the log stream, from one which has
        not run yet. ``tools/operation-timeline.py`` reads this event to
        report those operations as their own row instead of counting
        them as "ran after the window, or not yet", and the operations
        which spend the dependency defer budget are exactly the
        six-minute-tail population that tool exists to explain (#4640).

        ``outcome`` is one of ``abandoned`` (the defer budget was spent),
        ``aborted`` (the dependency errored, aborted or was deleted) or
        ``cancelled`` (the dependency does not exist). The queue fields
        follow ``execution_duration_extra``'s rule: present only when
        the operation was loaded from the table, so that a wait can be
        measured against its ``created_at``.
        """
        extra: dict[str, Any] = {
            'outcome': outcome,
            'defer_count': self.current_defer_count,
            'reason': reason,
        }
        if self.created_at is not None:
            extra['wait_seconds'] = time.time() - self.created_at
            extra['queue_name'] = self.queue_name
        return extra

    def event_references(self) -> list[Any]:
        """This operation, and every object it targets.

        The reference list for an event which has to outlive the
        operation. The operation is eligible for hard delete
        CLUSTER_OPERATION_RETENTION seconds after it goes terminal and
        takes its events with it (#3864), and the object an operator
        actually looks at is the target -- the artifact or the instance
        a client is awaiting -- so an event recorded only against the
        operation is soon unreadable and was never where it was wanted.

        Targets come from the schema model's ``target_fields`` map, the
        same declaration ``enqueue_cluster_operation`` writes
        ``cluster_operation_targets`` rows from.
        """
        references: list[Any] = [(str(self.object_type), str(self.uuid))]
        model_class = getattr(self._schema, 'model', None)
        target_fields = getattr(model_class, 'target_fields', {})
        for target_column, target_object_type in target_fields.items():
            target_uuid = getattr(self, target_column, None)
            if target_uuid is not None:
                references.append((str(target_object_type), str(target_uuid)))
        return references

    def _coalescible_target_reference(
            self
    ) -> Optional[tuple[str, str]]:
        """The (object_type, uuid) this operation coalesces against.

        Returns None when the operation declares no coalescing key,
        when the first key column is unset on this instance, or when
        the schema does not say which object type that column names.

        Only the *first* key column is used, deliberately. The event
        this reference is for has to outlive the operation -- which is
        eligible for hard delete CLUSTER_OPERATION_RETENTION seconds
        after going terminal (#3864) -- and the object an operator
        queries afterwards is the
        network, not the node the work happened to run on.

        The object type is resolved through the schema model's
        ``target_fields`` map -- the same declaration
        ``schema/operations/util.py:enqueue_cluster_operation`` uses to
        write ``cluster_operation_targets`` rows. Nothing is added to
        that map for the extra key columns: a column added there starts
        writing a ``cluster_operation_targets`` row for every operation
        and changes what ``has_pending_cluster_operation()`` reports.
        """
        key_columns = type(self).coalescible_key_columns
        if not key_columns:
            return None
        target_column = key_columns[0]

        target_uuid = getattr(self, target_column, None)
        if target_uuid is None:
            return None

        model_class = getattr(self._schema, 'model', None)
        target_fields = getattr(model_class, 'target_fields', {})
        target_object_type = target_fields.get(target_column)
        if target_object_type is None:
            return None

        return (str(target_object_type), str(target_uuid))

    @classmethod
    def _db_get(cls, object_uuid: str) -> Optional[dict[str, Any]]:
        o = mariadb.get_cluster_operation(object_uuid)
        if not o:
            return None

        if o.get('version', 0) != cls.current_version:
            if not cls.upgrade_supported:
                raise exceptions.BadObjectVersion(
                    f'Unsupported object version - '
                    f'{cls.object_type}: {o}')
        return o

    @classmethod
    def state_only_handle(cls, object_uuid: str) -> 'BaseClusterOperation':
        """A handle good only for this operation's state row and events.

        ``from_db()`` answers None when the ``cluster_operations`` row
        has gone while the ``object_states`` row remains -- the shape
        issue 5281 ended in, where a state row still claimed an
        operation was queued after the operation's own row had been
        removed, so ``has_pending_cluster_operation_target()`` gated the
        target network for ever. Nothing will ever run such an
        operation, and nothing can hydrate it either, which is why
        clearing one meant an UPDATE against ``object_states`` by hand.

        State and events are keyed by object type and uuid alone, so a
        handle carrying only those two can still make the transition
        through the state machine -- with its validation, its message
        and its mutate event -- which is what ``sf-ctl operation abort``
        does for an operation whose header has gone. Every other
        attribute of an operation comes from the row which is missing,
        so reading one raises AttributeError: this is an operator repair
        handle and nothing else should use it.
        """
        op = cls.__new__(cls)
        dbo.__init__(op, object_uuid, cls.current_version)
        return op

    def abort(self, message: str) -> None:
        """Move this operation to abort, recording why in one write.

        ``self.state = STATE_ABORT`` is the same transition without a
        reason, which is all the dispatchers need: they abort an
        operation whose own event stream has just said why. An operator
        abort has no such context and the operation's events are hard
        deleted with it, so the reason goes on the state row, where
        ``sf-ctl operation show`` reads it back.
        """
        self._state_update(self.STATE_ABORT, message=message)

    state_targets: dict[Optional[str], Optional[tuple[str, ...]]] = {  # type: ignore[assignment]
        None: (BaseOperation.STATE_QUEUED,),
        BaseOperation.STATE_QUEUED: (BaseOperation.STATE_EXECUTING,
                                     dbo.STATE_DELETED, dbo.STATE_ERROR,
                                     BaseOperation.STATE_ABORT),
        BaseOperation.STATE_EXECUTING: (BaseOperation.STATE_COMPLETE,
                                        dbo.STATE_DELETED, dbo.STATE_ERROR,
                                        BaseOperation.STATE_ABORT,
                                        BaseOperation.STATE_QUEUED),
        BaseOperation.STATE_COMPLETE: (dbo.STATE_DELETED,),
        BaseOperation.STATE_ABORT: (dbo.STATE_DELETED,),
        dbo.STATE_ERROR: (dbo.STATE_DELETED,),
        dbo.STATE_DELETED: None,
    }

    def __init__(
            self,
            static_values: dict[str, Any],
            schema: ModuleType
    ) -> None:
        super().__init__(static_values['uuid'], static_values.get('version'))
        self.__priority = PRIORITY[static_values['priority']]
        self.__request_id: Optional[str] = static_values.get('request_id')
        self.__depends_on: Optional[list[dict[str, Any]]] = \
            static_values.get('depends_on')
        self.__runs_after: Optional[list[dict[str, Any]]] = \
            static_values.get('runs_after')

        # ``created_at`` is overlaid onto the static_values dict by
        # ``_cluster_operation_row_to_dict`` in shakenfist.mariadb and is the
        # canonical "this op was first inserted" timestamp. It is the
        # baseline the dispatcher subtracts from execute-start time to
        # report queue-wait latency in the per-op "started executing"
        # event. ``None`` is tolerated for backwards compatibility with
        # any in-flight payload written before the column existed; the
        # dispatcher just skips emitting wait_seconds in that case.
        self.__created_at: Optional[float] = static_values.get('created_at')

        # The schema module this operation was built from. Kept so
        # ``BaseClusterOperation`` can read ``model.target_fields`` and
        # resolve which object a coalescible target column points at,
        # rather than hard-coding one object type per operation class.
        self._schema: ModuleType = schema

        # We only know this if we have been dequeued
        self._queue_name: Optional[str] = None

        # Set by the queue dispatcher from the work_item payload so that
        # defer_with_backoff() knows how many times this operation has
        # already been deferred. Each defer() bumps the counter that gets
        # written into the next work_item.
        self.current_defer_count: int = 0

        # Set by the queue dispatcher to the number of items it dequeued in
        # the same batch as this op. ``None`` means the op was loaded
        # outside the queue dispatch path (e.g. from a unit test or a REST
        # endpoint). The cross-op coalescing branch in ``execute()`` reads
        # this to skip the ``fold_coalescible_siblings`` SQL when the
        # dispatcher just observed an empty queue (``batch == 1`` -- this
        # op is the only ready item), since no sibling could possibly be
        # ready to fold. A new sibling enqueued after our dequeue will be
        # picked up by the next dispatcher cycle with a batch >= 2, where
        # the fold will run.
        self.dispatcher_batch_size: Optional[int] = None

        # Coalescing instrumentation, read by both dispatchers after
        # execute() returns and reported on the per-op 'execution
        # duration' event.
        #
        # THE OUTCOME INVARIANT. ``coalesce_outcome`` says whether the
        # cross-op fold ran or which guard skipped it, because a
        # measurement which cannot tell "the fold ran and found
        # nothing" from "the fold never ran" is how #3878 stayed
        # invisible for three months: zero looked exactly like
        # disabled. Every outcome the fold below records is justified
        # by this paragraph, which is the only statement of it --
        # execute() used to restate it twice more, and a reason
        # written three times drifts in two of them.
        #
        # ``coalesce_seconds`` is the cost of the
        # fold_coalescible_siblings call, which baseoperation asserted
        # to be ~200 ms under load until it was measured at a 3.7 ms
        # median over 42 hours of sfcbr.
        # It is measured with a monotonic clock: it is a pure interval,
        # never differenced against a stored timestamp the way
        # ``wait_seconds`` is, so an NTP step during the call must not
        # be able to turn it into a negative number in the report.
        self.coalesce_outcome: Optional[str] = None
        self.coalesce_seconds: Optional[float] = None
        self.coalesce_folded: Optional[int] = None

        # Convert tasks names back into enum entries
        self.__tasks: list[Enum] = []
        for task_name in static_values['tasks']:
            try:
                self.__tasks.append(schema.model_tasks[task_name])
            except KeyError as e:
                self.enter_error_state(
                    self.STATE_ERROR, f'unknown task {task_name}: {e}')
                self.add_event(
                    EVENT_TYPE_AUDIT, f'unknown task {task_name}: {e}')
                raise e

    @property
    def priority(self) -> PRIORITY:
        return self.__priority

    @property
    def created_at(self) -> Optional[float]:
        return self.__created_at

    @property
    def request_id(self) -> Optional[str]:
        return self.__request_id

    @property
    def depends_on(self) -> list[dict[str, Any]]:
        if not self.__depends_on or len(self.__depends_on) == 0:
            return []
        return self.__depends_on

    @property
    def runs_after(self) -> list[dict[str, Any]]:
        if not self.__runs_after or len(self.__runs_after) == 0:
            return []
        return self.__runs_after

    @property
    def queue_name(self) -> Optional[str]:
        return self._queue_name

    @queue_name.setter
    def queue_name(self, name: str) -> None:
        self._queue_name = name

    @property
    def tasks(self) -> list[Enum]:
        return self.__tasks

    # Methods
    def external_view(self) -> dict[str, Any]:
        tasks = []
        for t in self.__tasks:
            tasks.append(t.name)

        return {
            'operation_type': self.object_type,
            'uuid': str(self.uuid),
            'state': self.state.value,
            'tasks': tasks
        }

    def end_for_missing_target(self, task: Enum, target_type: str,
                               target_uuid: Any) -> None:
        """Put this operation in a final state because its target is gone.

        Called from ``dispatch_task()`` when the object the task was to
        act on cannot be loaded, which means the row is not there and
        nothing else: a read which did not happen raises
        DatabaseUnavailable instead (issue 3373). A task in
        ``tasks_satisfied_by_missing_target`` has the end state it asked
        for, or nothing left to measure, so the outcome is an audit
        event and ``execute()`` completes the operation. Any other task
        is work which did not happen, so the operation errors.

        What both arms have in common is the point: they reach a final
        state here. Raising, which every ``dispatch_task()`` did above
        its own ``try`` until issues 5493 and 5507, left the operation
        ``executing`` for the stuck-row reaper to error half an hour
        later. See
        docs/developer_guide/coding_rules.md for the rule and
        docs/developer_guide/database_internals.md for the mechanics.
        """
        log = self.log.with_fields({
            f'{target_type}_uuid': str(target_uuid),
            'task': task.name
        })

        if task in type(self).tasks_satisfied_by_missing_target:
            log.info(f'{target_type.capitalize()} missing, this task has '
                     'nothing left to do')
            self.add_event(
                EVENT_TYPE_AUDIT,
                f'{task.name} task has no {target_type}, it is already gone')
            return

        log.warning(f'{target_type.capitalize()} missing')
        try:
            self.enter_error_state(
                BaseClusterOperation.STATE_ERROR,
                f'{target_type} {target_uuid} is missing')
        except exceptions.InvalidStateException:
            # Already terminal, so it already has the final state this
            # method exists to give it -- an abort which landed while
            # the task was dispatched, for example. Raising out of here
            # would hand the worker a traceback for an operation which
            # has ended, which is the shape of the defect rather than a
            # report of it.
            self.add_event(
                EVENT_TYPE_AUDIT, 'failed to mark operation as errored',
                extra={'state': self.state.value})

    def execute(self) -> None:
        self.state = BaseClusterOperation.STATE_EXECUTING  # type: ignore[misc]

        # Coalescing happens here at the entry to execute() rather than
        # in the dispatcher because both sf-net and sf-queues invoke
        # this method -- doing it once here keeps the behaviour uniform
        # across all op types and both daemons. The two passes are:
        #
        # 1. Within-job: if our own task list repeats a coalescible task,
        #    drop the duplicates. Today's enqueue sites mostly send a
        #    unique task per op so this is defensive, but a call site may
        #    legitimately send ``[update_dnsmasq, update_dnsmasq, ...]``.
        # 2. Cross-op: ask MariaDB to fold any *other* pending ops on
        #    the same target whose entire task list is a single
        #    coalescible task we're about to run. Their state moves to
        #    ``executing``, which is what they are: their work is being
        #    done, here. Only once every one of our own tasks has
        #    succeeded do we move them on to ``complete``, so nothing
        #    waiting on a sibling is released before the work is done,
        #    or released at all if it fails (#4638). On any other
        #    outcome they are left ``executing``, and each one runs
        #    itself when its work_queue row is dequeued. Logged as a
        #    single "coalesced sibling ops" status event on the
        #    survivor and on its coalescing target.
        coalescible = type(self).coalescible_tasks
        key_columns = type(self).coalescible_key_columns

        if coalescible:
            unique_tasks: list[Enum] = []
            seen_coalescible: set[Enum] = set()
            for t in self.tasks:
                if t in coalescible:
                    if t in seen_coalescible:
                        self.add_event(
                            EVENT_TYPE_STATUS,
                            'within-job: dropped duplicate coalescible task',
                            extra={'task': t.name})
                        continue
                    seen_coalescible.add(t)
                unique_tasks.append(t)
        else:
            unique_tasks = list(self.tasks)

        # Skip the cross-op fold when the dispatcher just dequeued only us
        # (``dispatcher_batch_size == 1``). The ``fold_coalescible_siblings``
        # call almost always returns empty in the uncontended case, so
        # skipping a query which cannot help is free.
        #
        # This guard used to be justified by a "~200 ms under load" cost
        # taken from a CI bundle profile. Measuring the call on sfcbr over
        # 42 hours found a 3.7 ms median, a 5.2 ms p90 and a 149.5 ms
        # maximum -- the old figure was measured while #3878 made every one
        # of those queries unmatchable, so it was timing the wrong thing.
        # Keep the guard for tidiness; do not justify anything else with
        # the cost of this call without measuring it again.
        #
        # A ``None`` value (e.g. op loaded outside the queue path) is
        # treated as "we don't know, be conservative" and the fold runs.
        skip_due_to_empty_queue = self.dispatcher_batch_size == 1

        # Skip the cross-op fold when the coalescing key cannot tell
        # this operation's work apart from work on another queue. The
        # fold's SQL is blind to queues -- ``cluster_operations`` has no
        # queue column -- so the key is what has to do it, and there are
        # exactly two ways it can:
        #
        #   * A cluster-wide ``networknode-*`` queue is drained by a
        #     single worker, so any sibling the fold finds is one this
        #     same worker would otherwise have processed itself.
        #   * A key which names ``node_uuid`` matches only operations
        #     carrying that node's uuid, every one of which was enqueued
        #     to that node's own ``{node_uuid}-network-*`` queue, drained
        #     by exactly one dispatcher process, within which every
        #     operation for the same network hashes to one worker thread.
        #     The full argument, and why it does not extend to
        #     ``sf-queues``, is the PARTITIONED-WORKER SAFETY INVARIANT
        #     comment in ``shakenfist/daemons/network/workitem.py``.
        #
        # Without one of those, a fold claims a sibling on a *different*
        # node's queue, and a successful survivor then marks it complete
        # with that node's apply work undone. That is the bug which broke
        # ``test_single_virtual_networks_work`` on the network-facade
        # branch: with ``Network.ensure_mesh`` fanned out to every
        # participating hypervisor, hypervisor A's worker folded away
        # hypervisor B's pending ensure_mesh and B's FDB was never
        # updated.
        #
        # The node branch tests the queue name as well as the key, and
        # both halves of that name matter. ``enqueue_cluster_operation``
        # builds it as ``{target}-{family}-{priority}``, so a per-node
        # operation on the ``network`` family goes to
        # ``{node_uuid}-network-*``, drained only by that node's
        # net-worker -- which is links (ii) and (iii) of the argument
        # above. The default family is ``clusteroperation``, whose
        # per-node queues are drained by sf-queues instead, and
        # sf-queues starts one worker per claimed item with no routing
        # key at all: link (iv) simply does not exist there. A key which
        # names ``node_uuid`` is necessary for the fold to be safe but
        # is not sufficient, so do not reduce this to a test of the key.
        queue_is_cluster_wide = (
            self.queue_name is not None
            and self.queue_name.startswith('networknode-'))
        node_uuid = getattr(self, 'node_uuid', None)
        key_distinguishes_node = (
            'node_uuid' in key_columns
            and node_uuid is not None
            and self.queue_name is not None
            and self.queue_name.startswith(f'{node_uuid}-network-'))
        key_distinguishes_queue = (
            queue_is_cluster_wide or key_distinguishes_node)

        # A key column which is not an attribute of this operation at
        # all is a different thing from one which is present and
        # ``None``, and only the second is legitimate. ``None`` binds
        # ``IS NULL``, which is how a cluster-wide NetOp -- no
        # ``node_uuid`` -- folds only the other cluster-wide operations
        # on its network. A column the class does not have is NULL on
        # every row as well, so binding ``IS NULL`` for it would
        # silently degenerate the key to whichever columns did resolve:
        # for a NetOp, back to the network alone, which would fold
        # different hypervisors' node-local operations together -- the
        # cross-node fold the multi-column key exists to make impossible.
        # The enqueue side catches its own version of this with the
        # ``KeyError`` in ``_coalescible_keys``; this is the fold's.
        #
        # It skips rather than raises because a fold is an optimisation
        # and killing the operation would be the worse outcome, and it
        # gets its own recorded outcome rather than borrowing
        # ``key_cannot_distinguish_queue`` so a mis-declaration is
        # visible as a mis-declaration in the queue-wait report.
        missing_key_columns = [
            column for column in key_columns if not hasattr(self, column)]

        # Each branch records the guard which decided the outcome, so
        # the guards exist exactly once and the instrumentation cannot
        # report an outcome the code did not take. See the outcome
        # invariant where ``coalesce_outcome`` is declared.
        #
        # 'type_not_coalescible' and 'no_coalescible_tasks' are
        # deliberately different outcomes. The first is "this operation
        # type declares no coalescing at all", which is every cluster
        # operation that is not a NetOp and so the overwhelming
        # majority of them; the second is "this job could have
        # coalesced and happened not to contain anything coalescible".
        # Merging them buries the interesting case under the boring one
        # in the by-queue-class table, and the point of recording an
        # outcome at all is that "coalescing is doing nothing" stays
        # answerable.
        folded: list[str] = []
        if not coalescible or not key_columns:
            self.coalesce_outcome = 'type_not_coalescible'
        elif skip_due_to_empty_queue:
            self.coalesce_outcome = 'batch_size_one'
        elif not key_distinguishes_queue:
            self.coalesce_outcome = 'key_cannot_distinguish_queue'
        elif missing_key_columns:
            self.log.with_fields({
                'missing_columns': missing_key_columns,
                'key_columns': list(key_columns),
            }).error(
                'Coalescing key names columns this operation does not '
                'have, skipping the fold rather than widening the key')
            self.coalesce_outcome = 'key_column_missing'
        else:
            survivor_coalescible_tasks = [
                t for t in unique_tasks if t in coalescible]

            if not survivor_coalescible_tasks:
                self.coalesce_outcome = 'no_coalescible_tasks'
            else:
                # Every declared column goes into the key, including the
                # ones which are unset on this operation: ``None`` binds
                # as ``IS NULL``, which is a *narrower* key rather than
                # an absent one. A cluster-wide NetOp has no
                # ``node_uuid``, so it folds only the other cluster-wide
                # operations on its network, exactly as a per-node
                # operation folds only its own node's. Abandoning the
                # fold instead would switch off the only coalescing the
                # cluster currently does the moment the key widens.
                # ``getattr`` with no default: every declared column
                # is known to resolve, because ``missing_key_columns``
                # above already skipped the fold if one did not.
                keys: list[tuple[str, Optional[str]]] = []
                for column in key_columns:
                    value = getattr(self, column)
                    keys.append(
                        (column, None if value is None else str(value)))

                # Recorded before the call, not after it. If
                # fold_coalescible_siblings raises, a caller which
                # catches and continues would otherwise emit an event
                # with no outcome at all, which the report reads as
                # "from a build predating the instrumentation" rather
                # than as a fold which was attempted.
                self.coalesce_outcome = 'ran'
                coalesce_start = time.monotonic()
                try:
                    folded = mariadb.fold_coalescible_siblings(
                        operation_type=self.object_type,
                        keys=keys,
                        task_names=[
                            t.name for t in survivor_coalescible_tasks],
                        exclude_op_uuid=str(self.uuid))
                except exceptions.CoalescingUnavailable:
                    # A rolling upgrade against an sf-database which
                    # predates the fold RPC. Overwrite the optimistic
                    # 'ran' rather than leaving it: the outcome
                    # invariant is the whole reason an upgrade window
                    # gets an outcome of its own rather than borrowing
                    # the healthy one. The task still runs below; only
                    # the optimisation is lost, and only for the length
                    # of the upgrade.
                    folded = []
                    self.coalesce_outcome = 'coalescing_unavailable'
                self.coalesce_seconds = time.monotonic() - coalesce_start
                self.coalesce_folded = len(folded)
                if folded:
                    # Emitted against the coalescing target as well as
                    # the operation. An operation is hard deleted
                    # CLUSTER_OPERATION_RETENTION seconds after it
                    # reaches a final state and takes its event_objects
                    # rows with it (#3864), so an event recorded only
                    # against the survivor is unreadable soon after the
                    # fold happens -- which, when that window was thirty
                    # seconds, is why nothing noticed this event had
                    # never fired at all (#3878). The target outlives
                    # the operation, so the same event on the target is
                    # still there to be queried and asserted on. The
                    # enqueue-side dedup emits against both for the same
                    # reason; see ``net_op.create_and_enqueue``.
                    references: list[Any] = [
                        (str(self.object_type), str(self.uuid))]
                    target_reference = self._coalescible_target_reference()
                    if target_reference:
                        references.append(target_reference)

                    if not self.in_memory_only:
                        eventlog.add_event_multi(
                            EVENT_TYPE_STATUS,
                            references,
                            'coalesced sibling ops',
                            extra={
                                'sibling_count': len(folded),
                                'sibling_uuids': folded,
                                'tasks': [
                                    t.name
                                    for t in survivor_coalescible_tasks],
                            })

        for t in unique_tasks:
            self.dispatch_task(t)  # type: ignore[attr-defined]
            if self.state.value in [BaseClusterOperation.STATE_ABORT,
                                    BaseClusterOperation.STATE_DELETED,
                                    BaseClusterOperation.STATE_ERROR,
                                    BaseClusterOperation.STATE_QUEUED]:
                return

        # The check above is a read and this is a write, so another process
        # can take this operation terminal in between the two -- an instance
        # delete aborting what targets it is the one which does (issue
        # 4722). A terminal state is not undone, so the refusal is recorded
        # and the operation left where it was put, rather than raising a
        # traceback out of a job which did its work. The folded siblings are
        # deliberately not completed: this operation was not completed
        # either, and each of them runs itself instead.
        try:
            self.state = BaseClusterOperation.STATE_COMPLETE  # type: ignore[misc]
        except exceptions.InvalidStateException:
            self.add_event(
                EVENT_TYPE_AUDIT,
                'operation ended while its last task ran, not completing it',
                extra={'state': self.state.value})
            return

        self._complete_folded_siblings(folded)

    def _complete_folded_siblings(self, folded: list[str]) -> None:
        """Move the siblings this operation folded on to ``complete``.

        Called only once this operation itself is ``complete``, because
        that is the only outcome which did the siblings' work. Each goes
        through the normal validated state transition from ``executing``.

        A sibling which is no longer ``executing`` -- deleted while this
        operation ran, say -- has ended some other way and is left alone.
        A failure to complete one, of any kind, is logged and swallowed
        rather than raised: this operation's work is done and its work
        item must still resolve, and the siblings after it in the list
        must still be tried. The sibling is then still ``executing`` with
        its own work_queue row, so it runs itself when that row is
        dequeued, exactly as it would had this operation failed.

        Reading ``executing`` and then completing is two steps rather
        than one guarded write, and no state message could make it one:
        a sibling running itself never rewrites its state, so its row
        still names this operation. It is safe because of link (iv) of
        the PARTITIONED-WORKER SAFETY INVARIANT in
        ``daemons/network/workitem.py``: the only thread which could be
        running the sibling is this one. While a dispatcher restart
        breaks that link (#4645) a sibling could be running itself as it
        is completed here. Its work has still been done, by this
        operation, but an error from its own run would then be lost,
        because ``complete`` has no transition to ``error``.
        """
        for sibling_uuid in folded:
            try:
                sibling = type(self).from_db(
                    sibling_uuid, suppress_failure_audit=True)
                if sibling is None:
                    self.log.with_fields({
                        'sibling_uuid': sibling_uuid,
                    }).info('Folded sibling no longer exists, not completing it')
                    continue
                if sibling.state.value != BaseClusterOperation.STATE_EXECUTING:
                    continue
                sibling._state_update(
                    BaseClusterOperation.STATE_COMPLETE,
                    message=f'coalesced into {self.uuid}')
            except Exception as e:
                self.log.with_fields({
                    'sibling_uuid': sibling_uuid,
                    'error': str(e),
                }).warning(
                    'Failed to complete a folded sibling, it will run '
                    'itself instead')

    def defer(
            self,
            waiting_on: Optional[list[dbo]] = None,
            delay: float = 15.0
    ) -> None:
        if not self.queue_name:
            raise CannotDeferUnqueued(
                'You cannot defer a cluster operation which has not been '
                'queued')

        # Re-enqueue this operation for a retry after delay seconds
        wo: Optional[list[tuple[str, str]]] = None
        if waiting_on:
            wo = []
            for wobj in waiting_on:
                wo.append(wobj.unique_label())

        next_defer_count = self.current_defer_count + 1

        # The state write comes first, because it is the one thing here
        # which can be refused. Both dispatchers check that this operation
        # is still runnable before they walk its dependencies, and that
        # check is a read: an instance delete aborting the operations which
        # target it can take this one terminal while the walk is still
        # running, and a terminal state has no transition back to queued
        # (issue 4888, the same race as issue 4722 at the sibling call site
        # in execute()). A terminal state is not undone, so the refusal is
        # recorded and the operation left where it was put, rather than
        # raising a traceback out of a normal race. Doing it before the
        # enqueue also means an operation which has ended does not leave a
        # work item behind which exists only to be discarded, and before
        # the event means the defer event still records deferrals only.
        try:
            self.state = self.STATE_QUEUED  # type: ignore[misc]
        except exceptions.InvalidStateException:
            self.add_event(
                EVENT_TYPE_AUDIT,
                'operation ended before it could be deferred, not '
                'deferring it',
                extra={
                    'state': self.state.value,
                    'waiting_on': wo,
                    'defer_count': next_defer_count,
                    'delay': delay
                })
            return

        self.add_event(
            EVENT_TYPE_STATUS, f'Execution deferred for {delay} seconds',
            extra={
                'waiting_on': wo,
                'defer_count': next_defer_count,
                'delay': delay
            })
        work_item = {
            'operation_type': self.object_type,
            'operation_uuid': str(self.uuid),
            'defer_count': next_defer_count
        }
        work_item.update(dependency_wait_record(self))
        mariadb.enqueue_work_item(
            self.queue_name, work_item, delay=delay)

    def defer_with_backoff(
            self,
            delays: tuple[int, ...] = (15, 30, 60),
            reason: Optional[str] = None
    ) -> bool:
        """Schedule a retry of this operation with backoff.

        Uses self.current_defer_count to look up the next delay from
        delays. Returns True if a retry was scheduled (and the op is
        now back in STATE_QUEUED), or False if the retry budget has
        been exhausted (in which case the caller should error the op
        out itself).

        True also covers an operation which ended underneath this call,
        because defer() declines to re-queue a terminal operation rather
        than raising. That is deliberate: False is read as "error this
        operation out", and erroring out an operation which has already
        been aborted is the very write defer() just refused to make.
        """
        if self.current_defer_count >= len(delays):
            self.add_event(
                EVENT_TYPE_STATUS,
                'retry budget exhausted, will not defer further',
                extra={
                    'defer_count': self.current_defer_count,
                    'max_defers': len(delays),
                    'reason': reason
                })
            return False

        delay = delays[self.current_defer_count]
        self.add_event(
            EVENT_TYPE_STATUS,
            'scheduling retry after transient failure',
            extra={
                'defer_count': self.current_defer_count + 1,
                'max_defers': len(delays),
                'delay': delay,
                'reason': reason
            })
        self.defer(delay=delay)
        return True

    def progress_token(self) -> Optional[str]:
        """What this operation can show for forward progress, or None.

        Read by this operation's dependants, through
        ``dependency_wait_exhausted()``, to tell a dependency which is
        still working from one which is wedged (issue 4748). An
        operation which does measurable work over a long time overrides
        this to return a value which changes as that work advances.

        None means "no progress to show", which is the right answer for
        an operation which finishes quickly or does one indivisible
        thing. Once a dependant's silence budget is spent, None ends the
        wait just as an unchanged token does.

        The token is compared, never interpreted, so any stable value
        which changes on progress will do -- a byte count, a percentage,
        a sequence number. It must not change when nothing has happened,
        or the dependency keeps its dependants waiting by standing
        still.
        """
        return None

    def dependant_gone(self) -> Optional[str]:
        """Why this operation has nothing left to run for, or None.

        A ``depends_on`` edge says what this operation waits for; this
        says who it waits *on behalf of*, and the two fail in opposite
        directions. The dependency walk notices a dependency which ended
        badly. Nothing noticed the dependant -- the instance whose
        create asked for this work -- being deleted while the operation
        was already running, so an image fetch spent twenty one minutes
        of a thirty minute lock wait working for an instance which no
        longer existed, and then took an error path which deletes one
        (issue 5286).

        None means "still wanted", which is the right answer for an
        operation with no dependant of its own: most operations target
        the object they are for, and deleting that object already
        cancels them (see ``Instance.enqueue_delete``). An operation
        type which is deliberately *not* cancelled that way overrides
        this.

        The answer is prose, because it is only ever recorded or
        compared against None -- the caller does not branch on which
        dependant went. It reads fresh from the database on every call,
        since the whole point is that it is asked again during a long
        wait, and it is asked by:

        * ``ClusterLock.__enter__`` through ``abandon_if``, which ends a
          wait for a lock somebody else holds rather than running out
          the clock, and
        * the operation's own failure arms, which must not drive an
          instance into error because of a failure which happened after
          the instance had gone.

        It may raise if the database cannot be read. Each caller decides
        what that means for it: the lock wait keeps waiting, because it
        cannot show that the wait is pointless.
        """
        return None

    def abandon_dependency_wait(self, dep_op: 'BaseClusterOperation') -> None:
        """Abort this operation because a dependency never went terminal.

        Called by the dispatchers once the dependency-wait defer budget
        is exhausted (issue 3992). This lives on the operation rather
        than in either dispatcher for the same reason
        ``execution_duration_extra`` does: both of them call it, and two
        copies is two chances for the event shape to drift apart.

        The give-up event is mirrored onto every object this operation
        targets (via the schema model's ``target_fields``, the same
        declaration ``enqueue_cluster_operation`` writes
        ``cluster_operation_targets`` rows from). The operation is
        eligible for hard delete CLUSTER_OPERATION_RETENTION seconds
        after going terminal and takes its events with it (#3864), so an
        event recorded only here
        would soon be unreadable -- and it is the target (the instance
        a client is awaiting) that an operator will actually look at.
        """
        references = self.event_references()

        waited = None
        if self.dependency_wait_started is not None:
            waited = round(time.time() - self.dependency_wait_started, 1)
        silent_defers = (
            self.current_defer_count - self.dependency_progress_seen_at)
        bound = 'ceiling' if _at_wait_ceiling(self) else 'silence'

        if not self.in_memory_only:
            eventlog.add_event_multi(
                EVENT_TYPE_AUDIT, references,
                'aborting operation, as dependency wait defer budget is '
                'exhausted',
                extra={
                    'dep_object_type': dep_op.object_type,
                    'dep_object_uuid': str(dep_op.uuid),
                    'dep_object_state': dep_op.state.value,
                    'defer_count': self.current_defer_count,
                    # What the wait actually cost, and what the
                    # dependency had to show for it. Five scheduled
                    # image rebuilds died here and quoted this event's
                    # message verbatim, and not one of them could say
                    # whether the fetch had been moving (issue 4748).
                    'bound': bound,
                    'waited_seconds': waited,
                    'silent_defers': silent_defers,
                    'dep_last_progress': self.dependency_progress_token,
                    'dep_progress_seen_at': self.dependency_progress_seen_at,
                })

        self._end_for_dependency(
            BaseClusterOperation.STATE_ABORT, 'failed to abort operation',
            f'gave up waiting for dependency {dep_op.object_type} '
            f'{dep_op.uuid}, which was still {dep_op.state.value}'
            f'{self._dependency_wait_summary(bound, waited, silent_defers)}',
            outcome='abandoned')

    def _dependency_wait_summary(
            self, bound: str, waited: Optional[float],
            silent_defers: int) -> str:
        """The tail of the abandon message, which a client reads.

        It ends up in an instance's ``error_message``, which is often all
        an operator has to go on, so it says which bound ended the wait,
        how long the wait was and whether the dependency moved during it
        (issue 4748). Without the bound, a dependency stopped by the
        ceiling just after reporting progress reads as a contradiction.
        """
        parts = []
        if waited is not None:
            parts.append(f'after {waited}s')
        if self.dependency_progress_token is None:
            parts.append('having never reported progress')
        else:
            parts.append(
                f'having last reported progress {silent_defers} defers ago')
        prefix = ' at the dependency wait ceiling,' if bound == 'ceiling' else ''
        return prefix + ' ' + ' and '.join(parts)

    def abort_for_unsuitable_dependency(
            self, dep_op: 'BaseClusterOperation') -> None:
        """Abort this operation because a dependency failed.

        Called by the dispatchers when a ``depends_on`` operation is in
        error, aborted or deleted. It lives here rather than in either
        dispatcher for the reason ``abandon_dependency_wait`` gives.
        """
        self.add_event(
            EVENT_TYPE_AUDIT,
            'aborting operation, as dependency is unsuitable',
            extra={
                'dep_object_type': dep_op.object_type,
                'dep_object_uuid': dep_op.uuid,
                'dep_object_state': dep_op.state.value
            })

        self._end_for_dependency(
            BaseClusterOperation.STATE_ABORT, 'failed to abort operation',
            f'dependency {dep_op.object_type} {dep_op.uuid} is '
            f'{dep_op.state.value}',
            outcome='aborted')

    def cancel_for_missing_dependency(self, dep: dict[str, Any]) -> None:
        """Error this operation because a dependency no longer exists.

        Called by the dispatchers when a ``depends_on`` operation cannot
        be loaded. It lives here rather than in either dispatcher for
        the reason ``abandon_dependency_wait`` gives.
        """
        self.add_event(
            EVENT_TYPE_AUDIT,
            'cancelling operation, as dependency does not exist',
            extra={
                'dep_object_type': dep['op_type'],
                'dep_object_uuid': dep['op_uuid']
            })
        self._end_for_dependency(
            BaseClusterOperation.STATE_ERROR,
            'failed to mark operation as errored',
            f'dependency {dep["op_type"]} {dep["op_uuid"]} does not exist',
            outcome='cancelled')

    def _end_for_dependency(self, new_state: str, failure_message: str,
                            reason: str, outcome: str) -> None:
        """End this operation because of a ``depends_on`` dependency.

        Shared by the three helpers above. Only an operation still
        queued has never run, so only then are its targets told, and
        only then is the ``ended without executing`` event recorded
        once the state write succeeds (see
        ``ended_without_executing_extra``). An
        operation the dispatcher sees again after it started (a worker
        crash, or a resolve the stuck-row reaper retries) did not fail
        to run, and an instance it already finished starting must not
        be errored because a dependency has since been cleaned up.

        The targets are told before the state write rather than after.
        Both dispatchers skip operations already in a terminal state, so
        a hook which raised DatabaseUnavailable after the operation had
        gone terminal would never be retried. Raising with the operation
        still queued leaves the work item to the stuck-row reaper, and
        the retry calls the hook again.

        That only holds for the two exceptions the dispatchers hand to
        the reaper. Any other exception from the hook would resolve the
        work item with the operation still queued and nothing behind it
        -- stuck forever, which is the outcome the hook exists to
        prevent -- so it is recorded and the state write goes ahead.

        A transition which is no longer legal is recorded, not raised:
        the operation has already ended some other way, and it is not
        this call which ended it, so no ending event is recorded.
        """
        current = self.state.value
        was_queued = current == BaseClusterOperation.STATE_QUEUED
        if was_queued:
            try:
                self._dependency_failed(reason)
            except (exceptions.DatabaseUnavailable,
                    exceptions.StateWriteFailed):
                raise
            except Exception as e:
                util_exceptions.ignore_exception('dependency_failed', e)
                self.add_event(
                    EVENT_TYPE_AUDIT,
                    'failed to tell targets the operation will never run',
                    extra={'error': str(e)})

        # Already ended this way, so not by this call. An operation
        # which failed for a reason of its own keeps that reason:
        # enter_error_state() would replace it with the dependency's.
        if current == new_state:
            return

        # cancel_for_missing_dependency() ends in error, and the reason
        # is already in hand: a bare assignment recorded "no reason
        # recorded" for an operation whose dependency is known to be
        # missing. Abort is the only other ending, and is written as a
        # constant so test_error_state_reasons can see it is not an
        # error state.
        try:
            if new_state == BaseClusterOperation.STATE_ABORT:
                self.state = BaseClusterOperation.STATE_ABORT  # type: ignore[misc]
            else:
                self.enter_error_state(new_state, reason)
        except exceptions.InvalidStateException:
            self.add_event(EVENT_TYPE_AUDIT, failure_message)
            return

        if was_queued:
            self.add_event(
                EVENT_TYPE_USAGE, 'ended without executing',
                extra=self.ended_without_executing_extra(outcome, reason))

    def _dependency_failed(self, reason: str) -> None:
        """Tell this operation's targets that it will never run.

        Each of the three ways a ``depends_on`` dependency can end an
        operation (missing, unsuitable, or a wait abandoned once the
        defer budget is spent) calls this, but only for an operation
        which has never started -- see ``_end_for_dependency``. A
        ``runs_after`` wait never calls it, because the operation still
        runs. Ending the operation alone says nothing to a client
        watching the object the operation was meant to change: an
        instance whose start was abandoned stays in ``initial``,
        indistinguishable from one still being built (issue 4542).

        The default does nothing, which suits operations whose targets
        are left usable by the operation never running. Operations
        whose targets are not, override it. An override may be called
        more than once for the same operation (the stuck-row reaper
        retries one which raised), so it must be idempotent.
        """
        pass

    def is_outstanding(self) -> bool:
        # The same terminal set mariadb's queries use, so that this reader
        # and the SQL filter in get_cluster_operations() cannot disagree.
        return self.state.value not in TERMINAL_OPERATION_STATES

    @property
    def error_report(self) -> Optional[ErrorReport]:
        """The structured ErrorReport persisted for this op, if any.

        Reads fresh from MariaDB on every access -- no caching --
        because the worker may persist the report after this object
        was loaded from the database. Returns ``None`` if no report
        has been written (the common case for COMPLETE/ABORT ops).
        """
        return mariadb.get_cluster_operation_error(self.uuid)

    def raise_for_error(self, timeout: Optional[float] = None) -> None:
        """Block until terminal, then raise on ERROR.

        Polls until this operation reaches a terminal state (bounded
        by ``timeout`` -- defaults to ``config.API_ASYNC_WAIT``). On
        ``STATE_ERROR`` raises :class:`NetworkOperationFailed` carrying
        the persisted :class:`ErrorReport`. On any other terminal
        state (``COMPLETE``, ``ABORT``, ``DELETED``) returns silently;
        callers that need to distinguish ``ABORT`` from ``COMPLETE``
        inspect ``op.state.value`` explicitly. Raises
        :class:`OperationTimeout` if the deadline elapses without a
        terminal transition.
        """
        refreshed = poll_until_terminal(self, timeout)
        if refreshed.state.value == dbo.STATE_ERROR:
            report = refreshed.error_report
            if report is None:
                # Fallback: error state with no persisted report. This
                # shouldn't happen in practice -- the dispatcher writes
                # the report before flipping state to ERROR -- but a
                # race or an older worker could leave the row missing.
                # Build a minimal report so callers still get a
                # structured failure to branch on.
                report = ErrorReport(
                    code='internal.unknown',
                    message=(
                        f'operation {refreshed.uuid} ended in error '
                        f'state'),
                    details={},
                    origin_class='',
                    traceback='',
                )
            raise exceptions.NetworkOperationFailed(report)


def poll_until_terminal(
        op: 'BaseClusterOperation',
        timeout: Optional[float] = None) -> 'BaseClusterOperation':
    """Block until ``op`` reaches a terminal state, then return it refreshed.

    Polls ``cls.from_db(op.uuid)`` (where ``cls`` is the concrete op
    type) at a 0.1 second cadence so each iteration sees the freshest
    state written by the worker. The terminal state set is
    ``{STATE_COMPLETE, STATE_ABORT, STATE_DELETED, STATE_ERROR}``.

    ``timeout`` defaults to ``config.API_ASYNC_WAIT`` (60 seconds) when
    ``None`` is passed; callers can override for long-running ops.
    Raises :class:`OperationTimeout` if the deadline elapses without
    observing a terminal state.
    """
    if timeout is None:
        timeout = config.API_ASYNC_WAIT
    terminal_states = {
        BaseClusterOperation.STATE_COMPLETE,
        BaseClusterOperation.STATE_ABORT,
        dbo.STATE_DELETED,
        dbo.STATE_ERROR,
    }
    cls = type(op)
    deadline = time.time() + timeout
    while True:
        refreshed = cls.from_db(op.uuid)
        if refreshed is not None and refreshed.state.value in terminal_states:
            return cast('BaseClusterOperation', refreshed)
        if time.time() >= deadline:
            raise exceptions.OperationTimeout(
                f'operation {op.uuid} did not reach terminal state '
                f'within {timeout}s')
        time.sleep(0.1)
