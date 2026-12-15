# Copyright 2026 Michael Still and contributors
"""The "sf-ctl operation" command family.

Listing, inspecting and resolving cluster operations. In its own module
rather than in ctl.py because it is its own review unit, and because
ctl.py is within sight of the source size ratchet's threshold.

Every command here reads a cluster operation's three tables --
cluster_operations, cluster_operation_targets and object_states -- and
reports which of them answered, because the combination which wedges a
cluster is the one where they disagree. See "operation" in
docs/operator_guide/database.md for the operator-facing account.
"""

import json
import time
from typing import Any, Optional

import click

from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist import eventlog
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.node import Node
from shakenfist.operations.clusteroperationmapping import OPERATION_NAMES_TO_CLASSES
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation import ACTIVE_OPERATION_STATES
from shakenfist.schema.operations.baseclusteroperation import TERMINAL_OPERATION_STATES


# The in-flight and terminal state vocabularies come from the schema
# module rather than being restated here, so a state added to either set
# becomes listable and abortable without a second edit.
OPERATION_STATES = tuple(ACTIVE_OPERATION_STATES) + tuple(TERMINAL_OPERATION_STATES)

# How many operations one "operation list" will hydrate. Each costs a
# header read, a state read and a target read, so an unbounded listing
# over a deep backlog is thousands of queries against a tier which is
# quite possibly why the backlog exists. Narrowing is the operator's
# call, so the command refuses rather than truncating silently -- and
# the default selection is the in-flight states, where a cluster with
# this many operations outstanding has a problem of its own.
OPERATION_EXAMINE_LIMIT = 500


def _operation_object_types() -> list[ObjectType]:
    """The ObjectType of every cluster operation class, sorted by name."""
    return [ObjectType(t)  # type: ignore[call-arg]
            for t in sorted(OPERATION_NAMES_TO_CLASSES)]


def _operation_states(states: tuple[str, ...]) -> list[str]:
    """Resolve a --state selection, defaulting to the in-flight states."""
    for s in states:
        if s not in OPERATION_STATES:
            raise click.BadParameter(
                '%r is not a cluster operation state. Use one of %s.'
                % (s, ', '.join(sorted(OPERATION_STATES))))
    return list(states) or list(ACTIVE_OPERATION_STATES)


def _operation_node(node_uuid: Optional[str],
                    cache: dict[str, tuple[Optional[str], Optional[str]]]
                    ) -> tuple[Optional[str], Optional[str]]:
    """The (name, state) of the node an operation is assigned to.

    ``(None, None)`` when the operation names no node, and ``(uuid,
    None)`` when the node row has gone -- an operation assigned to a
    node which no longer exists is the shape issue 5281 started from.
    Cached across one listing because many operations share a node.
    """
    if not node_uuid:
        return (None, None)

    node_uuid = str(node_uuid)
    if node_uuid not in cache:
        n = Node.from_db(node_uuid, suppress_failure_audit=True)
        cache[node_uuid] = ((n.fqdn, n.state.value) if n
                            else (node_uuid, None))
    return cache[node_uuid]


def _operation_detail(
        op_type: str, op_uuid: str,
        node_cache: dict[str, tuple[Optional[str], Optional[str]]]
) -> dict[str, Any]:
    """Read all three of an operation's rows and report what answered.

    ``state_read`` is False when the state read itself failed, which a
    diagnostic must not report as "there is no state row": get_state()
    answers None for both, so get_state_checked() is what is asked.
    """
    header = _operation_header(op_uuid)
    state_read, state = mariadb.get_state_checked(
        ObjectType(op_type), op_uuid)  # type: ignore[call-arg]
    targets = mariadb.get_cluster_operation_targets(op_uuid)

    node_uuid = (header or {}).get('node_uuid')
    node_name, node_state = _operation_node(node_uuid, node_cache)

    return {
        'uuid': str(op_uuid),
        'operation_type': op_type,
        'has_header': header is not None,
        'created_at': (header or {}).get('created_at'),
        'priority': (header or {}).get('priority'),
        'request_id': (header or {}).get('request_id'),
        'tasks': list((header or {}).get('tasks') or []),
        'node_uuid': str(node_uuid) if node_uuid else None,
        'node': node_name,
        'node_state': node_state,
        'state_read': state_read,
        'state': state.value if state else None,
        'state_message': state.message if state else None,
        'state_update_time': state.update_time if state else None,
        'age_seconds': (None if state is None
                        else int(time.time() - state.update_time)),
        'targets': [
            {
                'target_object_type': str(t.target_object_type),
                'target_uuid': str(t.target_uuid),
                'observational': bool(t.observational),
            }
            for t in targets],
    }


def _operation_header(op_uuid: str) -> Optional[dict[str, Any]]:
    """The cluster_operations row, or None when there is not one.

    get_cluster_operation() raises rather than answering None for a
    failed read, which is the distinction these commands are built on:
    "the header has gone" is a finding and "the tier did not answer" is
    not.
    """
    try:
        return mariadb.get_cluster_operation(op_uuid)
    except exceptions.DatabaseUnavailable as e:
        raise click.ClickException(
            f'could not read cluster operation {op_uuid}: {e}')


def _resolve_operation_type(op_uuid: str) -> Optional[str]:
    """Which operation type this uuid names, from whichever row survives.

    The header names its own type, and so does every target row, so an
    operation missing either is still identifiable. When both have gone
    the state row is the last witness, and finding it costs one read per
    operation type -- the price of answering at all for the half-deleted
    shape these commands exist for.
    """
    header = _operation_header(op_uuid)
    if header:
        return _known_operation_type(str(header['operation_type']))

    for t in mariadb.get_cluster_operation_targets(op_uuid):
        return _known_operation_type(str(t.operation_type))

    for ot in _operation_object_types():
        read, state = mariadb.get_state_checked(ot, op_uuid)
        if not read:
            raise click.ClickException(
                f'could not read {ot.value} state for {op_uuid}, so this '
                'operation could not be identified and nothing was '
                'reported.')
        if state is not None:
            return str(ot.value)

    return None


def _known_operation_type(op_type: str) -> str:
    """Refuse an operation type this release does not have.

    The type comes off a database row, and a rolling upgrade can leave a
    row written by a newer peer naming an operation type this node does
    not know. Saying so beats the KeyError or ValueError every read
    below it would raise -- the same reason the reaper catches
    NoSuchObject rather than assuming the map has every type in it.
    """
    if op_type not in OPERATION_NAMES_TO_CLASSES:
        raise click.ClickException(
            f'{op_type} is not an operation type this release knows, so it '
            'cannot be read or aborted from this node. It was most likely '
            'written by a newer peer: run this from an upgraded node.')
    return op_type


def _operation_stuck_reasons(detail: dict[str, Any],
                             threshold: int) -> list[str]:
    """Why this operation looks stuck, or an empty list.

    Three signs, each of which the cluster already knows: an operation
    no reaper can reach, one whose state has not moved for longer than
    the cluster daemon's unclaimed threshold, and one assigned to a node
    which is not in service. A terminal operation is never stuck,
    whatever its age.
    """
    if detail['state'] not in ACTIVE_OPERATION_STATES:
        return []

    reasons = []
    if not detail['has_header']:
        reasons.append(
            'no cluster_operations row, so nothing can run or reap it')

    age = detail['age_seconds']
    if threshold > 0 and age is not None and age > threshold:
        reasons.append(
            'state unchanged for %ds, past CLUSTER_OP_UNCLAIMED_THRESHOLD '
            '(%ds)' % (age, threshold))

    if detail['node_uuid'] and detail['node_state'] is None:
        reasons.append('node %s has no node row' % detail['node'])
    elif (detail['node_state'] is not None
            and detail['node_state'] not in Node.ACTIVE_STATES):
        reasons.append('node %s is in state %s'
                       % (detail['node'], detail['node_state']))

    return reasons


def _operation_consistency(detail: dict[str, Any]) -> list[str]:
    """What an operation's three tables say about each other.

    Only what was actually read is claimed. A failed target read reads
    as no rows, because get_cluster_operation_targets() answers an empty
    list either way, so the absence of a target row is reported as "none
    was read" rather than as a deletion.
    """
    if not detail['state_read']:
        return ['The object_states read failed, so nothing here says '
                'whether this operation is in flight.']

    notes = []
    active = detail['state'] in ACTIVE_OPERATION_STATES

    if detail['state'] is None:
        notes.append(
            'There is no object_states row, so this operation is invisible '
            'to every state driven listing, the reaper included.')
    elif not detail['has_header'] and active:
        notes.append(
            'The cluster_operations row is gone while object_states still '
            'says %s. Nothing will ever run this operation and no reaper '
            'can reach it, but has_pending_cluster_operation() still counts '
            'it against every object it targets. This is the issue 5281 '
            'shape: clear it with "sf-ctl operation abort %s".'
            % (detail['state'], detail['uuid']))
    elif not detail['has_header']:
        notes.append(
            'The cluster_operations row is gone, and object_states says %s, '
            'which is terminal. Nothing is gated on this operation.'
            % detail['state'])

    if detail['has_header'] and not detail['targets']:
        notes.append(
            'No cluster_operation_targets row was read, so no object this '
            'operation works on reports it.')

    if active and detail['stuck_reasons']:
        notes.append('Looks stuck: %s.' % '; '.join(detail['stuck_reasons']))

    if not notes:
        notes.append('All three rows agree.')
    return notes


@click.group(name='operation')
def operation() -> None:
    """Inspect and resolve cluster operations.

    An operation's state lives in object_states, its header in
    cluster_operations and its targets in cluster_operation_targets, and
    the three can disagree: issue 5281 ended with a state row claiming
    an operation was queued after the operation's own row had gone,
    which gated a network for ever and was visible nowhere. These
    commands read all three and say what they found, and "abort" is the
    supported way to end such an operation instead of writing
    object_states by hand.
    """


@operation.command(name='list')
@click.option('--state', 'states', multiple=True,
              help='Only operations in this state (repeatable). The '
                   'default is every in-flight state.')
@click.option('--node', default=None,
              help='Only operations assigned to this node, by name or uuid.')
@click.option('--target', default=None,
              help='Only operations targeting this object uuid.')
@click.option('--stuck', is_flag=True, default=False,
              help='Only operations with a sign of being stuck: no header '
                   'row, a state older than CLUSTER_OP_UNCLAIMED_THRESHOLD, '
                   'or an executor node which is not in service.')
@click.option('--limit', default=20, type=int,
              help='The most operations to print, oldest first. 0 prints '
                   'every operation which matched.')
@click.option('--json', 'as_json', is_flag=True, default=False,
              help='Emit JSON rather than a table.')
def operation_list(states: tuple[str, ...], node: Optional[str],
                   target: Optional[str], stuck: bool, limit: int,
                   as_json: bool) -> None:
    """List cluster operations, in flight by default.

    Each row carries the operation's age, the node which should be
    executing it, and why it looks stuck when it does. An operation with
    no cluster_operations row is listed too -- it is the one shape
    nothing else in the cluster reports.
    """
    state_values = _operation_states(states)
    threshold = config.CLUSTER_OP_UNCLAIMED_THRESHOLD

    candidates: list[tuple[str, str]] = []
    for ot in _operation_object_types():
        uuids = mariadb.get_objects_by_state(ot, state_values)
        if uuids is None:
            # Never collapsed into an empty list. This listing is read as
            # "what is in flight", and a failed read reported as nothing
            # in flight is the answer which sends an operator looking
            # somewhere else entirely.
            raise click.ClickException(
                f'could not list {ot.value} operations by state, so this '
                'listing would understate what is in flight. Nothing was '
                'reported.')
        candidates.extend((ot.value, u) for u in uuids)

    if len(candidates) > OPERATION_EXAMINE_LIMIT:
        raise click.ClickException(
            '%d operations are in state(s) %s, which is more than this '
            'command reads in one pass (%d). Narrow it with --state, or '
            'read the backlog from the cluster_op_unclaimed_oldest_age_'
            'seconds gauge.'
            % (len(candidates), ', '.join(state_values),
               OPERATION_EXAMINE_LIMIT))

    node_cache: dict[str, tuple[Optional[str], Optional[str]]] = {}
    rows = []
    for op_type, op_uuid in candidates:
        detail = _operation_detail(op_type, op_uuid, node_cache)
        detail['stuck_reasons'] = _operation_stuck_reasons(detail, threshold)

        if node and node not in (detail['node'], detail['node_uuid']):
            continue
        if target and target not in [t['target_uuid']
                                     for t in detail['targets']]:
            continue
        if stuck and not detail['stuck_reasons']:
            continue
        rows.append(detail)

    rows.sort(key=lambda r: -(r['age_seconds'] or 0))
    shown = rows[:limit] if limit > 0 else rows
    hidden = len(rows) - len(shown)

    if as_json:
        click.echo(json.dumps({
            'states': state_values,
            'unclaimed_threshold': threshold,
            'operations': shown,
            'matched': len(rows),
            'not_shown': hidden,
        }, indent=4, sort_keys=True))
        return

    if stuck and threshold <= 0:
        click.echo('CLUSTER_OP_UNCLAIMED_THRESHOLD is 0, so the age test is '
                   'off and --stuck reports only the other two signs.')

    if not rows:
        click.echo('No operation matched state(s) %s.'
                   % ', '.join(state_values))
        return

    click.echo('%-24s %-36s %-10s %8s  %s'
               % ('TYPE', 'UUID', 'STATE', 'AGE', 'NODE'))
    for r in shown:
        click.echo('%-24s %-36s %-10s %8s  %s'
                   % (r['operation_type'], r['uuid'], r['state'] or '-',
                      '-' if r['age_seconds'] is None
                      else '%ds' % r['age_seconds'],
                      r['node'] or '-'))
        if r['tasks']:
            click.echo('    tasks: %s' % ', '.join(r['tasks']))
        for t in r['targets']:
            click.echo('    target: %s %s%s'
                       % (t['target_object_type'], t['target_uuid'],
                          ' (observational)' if t['observational'] else ''))
        if r['stuck_reasons']:
            click.echo('    stuck: %s' % '; '.join(r['stuck_reasons']))

    if hidden:
        click.echo('')
        click.echo('%d more operation(s) matched and were not shown; raise '
                   '--limit.' % hidden)


@operation.command(name='show')
@click.argument('operation_uuid')
@click.option('--json', 'as_json', is_flag=True, default=False,
              help='Emit JSON rather than a report.')
def operation_show(operation_uuid: str, as_json: bool) -> None:
    """Report one cluster operation, and whether its rows agree.

    The consistency verdict is the point of this command: an operation
    is described by rows in three tables, and the combination which
    wedges a cluster -- a state row saying "queued" for an operation
    whose own row has been removed -- reads as a perfectly ordinary
    object everywhere else in the API.
    """
    op_type = _resolve_operation_type(operation_uuid)
    if op_type is None:
        raise click.ClickException(
            f'No cluster operation {operation_uuid} is known: it has no '
            'header row, no target row and no state row. Either it never '
            'existed, or it has been swept entirely.')

    detail = _operation_detail(op_type, operation_uuid, {})
    detail['stuck_reasons'] = _operation_stuck_reasons(
        detail, config.CLUSTER_OP_UNCLAIMED_THRESHOLD)
    report = mariadb.get_cluster_operation_error(operation_uuid)
    detail['error_report'] = report.model_dump(mode='json') if report else None
    detail['consistency'] = _operation_consistency(detail)

    if as_json:
        click.echo(json.dumps(detail, indent=4, sort_keys=True))
        return

    click.echo('uuid:       %s' % detail['uuid'])
    click.echo('type:       %s' % detail['operation_type'])
    click.echo('state:      %s' % (detail['state'] or 'none'))
    if detail['state_message']:
        click.echo('message:    %s' % detail['state_message'])
    click.echo('age:        %s'
               % ('unknown' if detail['age_seconds'] is None
                  else '%ds' % detail['age_seconds']))
    click.echo('node:       %s%s'
               % (detail['node'] or 'none',
                  '' if detail['node_state'] is None
                  else ' (%s)' % detail['node_state']))
    click.echo('priority:   %s' % (detail['priority'] or 'unknown'))
    click.echo('tasks:      %s' % (', '.join(detail['tasks']) or 'unknown'))
    for t in detail['targets']:
        click.echo('target:     %s %s%s'
                   % (t['target_object_type'], t['target_uuid'],
                      ' (observational)' if t['observational'] else ''))
    click.echo('rows:       cluster_operations=%d, '
               'cluster_operation_targets=%d, object_states=%d'
               % (1 if detail['has_header'] else 0, len(detail['targets']),
                  1 if detail['state'] else 0))
    if detail['error_report']:
        click.echo('error:      %s' % json.dumps(detail['error_report'],
                                                 sort_keys=True))
    click.echo('')
    for note in detail['consistency']:
        click.echo(note)


@operation.command(name='abort')
@click.argument('operation_uuid')
@click.option('--reason', default=None,
              help='Why this operation is being aborted. Recorded on the '
                   'state row and as an audit event.')
def operation_abort(operation_uuid: str, reason: Optional[str]) -> None:
    """Move an in-flight cluster operation to the abort state.

    This is the verb which replaces hand-written SQL. It goes through
    the object layer, so the state machine validates the transition, the
    reason is stored on the state row, and an audit event is recorded
    against the operation and every object it targets -- where an
    operator looks, and where it survives the operation being swept.

    An operation whose cluster_operations row has gone is aborted too.
    That is the case which needed the SQL: nothing can hydrate such an
    operation, so nothing could abort it, while its state row went on
    gating every object it targeted.
    """
    op_type = _resolve_operation_type(operation_uuid)
    if op_type is None:
        raise click.ClickException(
            f'No cluster operation {operation_uuid} is known, so there is '
            'nothing to abort.')

    read, state = mariadb.get_state_checked(
        ObjectType(op_type), operation_uuid)  # type: ignore[call-arg]
    if not read:
        raise click.ClickException(
            f'could not read the state of {op_type}/{operation_uuid}, so '
            'nothing was changed.')
    if state is None or state.value not in ACTIVE_OPERATION_STATES:
        raise click.ClickException(
            'operation %s is in state %s, which is not in flight; there is '
            'nothing to abort.'
            % (operation_uuid, state.value if state else 'none'))

    cls = OPERATION_NAMES_TO_CLASSES[op_type]
    op = cls.from_db(operation_uuid, suppress_failure_audit=True)
    if op is None:
        # The half-deleted shape. from_db() reads cluster_operations, so
        # it cannot hydrate an operation whose header has gone -- but the
        # state row, which is the thing gating the targets, is keyed by
        # type and uuid and is still reachable.
        op = cls.state_only_handle(operation_uuid)
        click.echo(
            'Operation %s has no cluster_operations row; aborting the state '
            'row, which is what gates its targets.' % operation_uuid)

    message = reason or 'operator aborted a stuck cluster operation'
    try:
        op.abort(message)
    except exceptions.InvalidStateException as e:
        raise click.ClickException(
            f'operation {operation_uuid} would not move to abort: {e}')

    # After the transition, not before: an event announcing an abort
    # which the state machine then refused is a record of something that
    # did not happen.
    references: list[Any] = [(op_type, str(operation_uuid))]
    for t in mariadb.get_cluster_operation_targets(operation_uuid):
        references.append((str(t.target_object_type), str(t.target_uuid)))
    eventlog.add_event_multi(
        EVENT_TYPE_AUDIT, references, message,
        extra={'previous_state': state.value, 'via': 'sf-ctl operation abort'})

    click.echo('Operation %s is now in state %s.'
               % (operation_uuid, op.state.value))
