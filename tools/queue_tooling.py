# Copyright 2026 Michael Still and contributors

"""What tools/queue-wait-report.py and tools/operation-timeline.py share.

The two tools read the same events out of the same logs, so they parsed
queue names, decoded log lines and computed percentiles with six copies
of the same code between them. Only ``classify_queue`` had a parity test
(#4644); the other five would have drifted silently, and the comment in
``operation-timeline.py`` nominating ``queue-wait-report.py`` as "the
source of truth for what a queue name means" was a convention rather
than a mechanism.

This module is that mechanism. It is loaded by path rather than
imported, because both tools have a hyphen in the name and so cannot be
imported themselves -- which is also how
``shakenfist/tests/test_operation_timeline.py`` loads them, and in that
case ``tools/`` is not on ``sys.path`` at all.

It deliberately imports nothing from ``shakenfist``. Both tools run
under a stock python3 on a CI runner, against a file pulled out of a log
bundle, with no Shaken Fist installed.
"""

import json
import re
from typing import Any
from typing import Optional


#: A queue name is ``{target}-{family}-{lane}``. The target is a node
#: uuid, the literal ``networknode`` (the cluster-wide queue only the
#: elected network node drains), or the literal ``any`` (work any node
#: may claim, such as an artifact fetch -- see
#: shakenfist/schema/operations/artifact_fetch_op.py). It is the uuids
#: which make raw queue names useless for aggregation: every busy node
#: would be its own row.
#:
#: There is no per-network queue family. See get_node_network_queues()
#: in shakenfist/operations/baseoperation.py, which keys the 'network'
#: family by node uuid.
QUEUE_NAME_RE = re.compile(
    r'^(?P<target>.+)-(?P<family>clusteroperation|network)-(?P<lane>[^-]+)$')

UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')

CLASS_NETWORKNODE = 'networknode'
CLASS_ANY_NODE = 'any-node'
CLASS_PER_NODE_CLUSTER_OP = 'per-node (cluster op)'
CLASS_PER_NODE_NETWORK = 'per-node (network)'
CLASS_UNKNOWN = 'unknown'


def classify_queue(queue_name: Optional[str]) -> tuple[str, str]:
    """Return (queue_class, lane) for a queue name.

    The class is one of 'networknode' (the cluster-wide queue which only the
    elected network node drains), 'any-node' (work any node may claim),
    'per-node (cluster op)' (a node's own cluster operation queue),
    'per-node (network)' (a node's own network queue), or 'unknown' for
    anything which does not parse. The lane is the priority suffix.

    Both per-node classes are keyed by *node* uuid -- the split between them
    is which dispatcher drains the queue, not what the work is about. There
    is no per-network queue.
    """
    if not queue_name:
        return CLASS_UNKNOWN, CLASS_UNKNOWN

    match = QUEUE_NAME_RE.match(queue_name)
    if not match:
        return CLASS_UNKNOWN, CLASS_UNKNOWN

    target = match.group('target')
    family = match.group('family')
    lane = match.group('lane')

    if family == 'network':
        return CLASS_PER_NODE_NETWORK, lane
    if target == 'networknode':
        return CLASS_NETWORKNODE, lane
    if target == 'any':
        return CLASS_ANY_NODE, lane
    if UUID_RE.match(target):
        return CLASS_PER_NODE_CLUSTER_OP, lane
    return CLASS_UNKNOWN, lane


def load_json_object(line: str) -> Optional[dict[str, Any]]:
    """Return the first decodable JSON object in a line, or None.

    Retries at each subsequent '{' rather than giving up on the first,
    because some log viewers print a label set ahead of the line itself --
    Grafana's logcli emits '<ts> {job="shakenfist", host="..."} <line>', so
    the first brace opens something which is not the record at all.
    """
    start = line.find('{')
    while start >= 0:
        try:
            record = json.loads(line[start:])
        except (ValueError, TypeError):
            start = line.find('{', start + 1)
            continue
        return record if isinstance(record, dict) else None
    return None


def percentile(values: list[float], fraction: float) -> Optional[float]:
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


def format_seconds(value: Optional[float]) -> str:
    if value is None:
        return '-'
    return f'{value:.2f}'
