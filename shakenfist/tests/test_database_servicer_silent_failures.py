# Copyright 2026 Michael Still and contributors

"""No new servicer handler may answer a failed call with a silent reply.

Issue 5186 counted the database servicer's ``except`` arms by what each
one answers with. 92 set a gRPC status, 113 answer OK with a reply
which *says* it failed (``success=False`` plus a reason, or
``read_failed=True``), and 50 answer OK with a reply which has nowhere
to say so at all -- an empty list, a zero count, ``found=False``. The
client wrapper cannot tell that last group's replies from real answers,
so it returns them as data. ``CountReferencesTo`` was the instance that
mattered (#5181: a failed count read as "nothing uses this blob", and
both reapers delete on zero); ``GetReferencesTo`` was the list-shaped
twin, and is fixed with this test.

Sweeping the remainder is per-RPC work, because the failure is usually
already flattened by the direct accessor in ``mariadb.py`` before the
handler sees it, and because a reply which starts setting a status
makes the client wrapper raise where it used to return. So this test
does not demand the sweep. It demands that the inventory stay honest:

* a handler which answers a silent reply and is not registered below
  fails the build, so the set cannot grow; and
* a registered handler which no longer answers one fails the build
  too, so an entry is deleted as its RPC is converted and the registry
  cannot rot into a list of problems that were fixed years ago.

The derivation follows ``STRUCTURED_PARAMETERS`` in
``test_openapi_spec.py``: the *completeness* of the registry is
computed from the source, while the reason on each entry is written by
hand.
"""

import ast
import os

from shakenfist.tests import base


SERVICER_SOURCE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'daemons', 'database', 'main.py')


# Handlers which answer an OK status with a reply that cannot report the
# failure, and why each is still here. Two dispositions:
#
# 'fail-safe' -- the value answered is deliberately the safe one, so
# the caller does the conservative thing on a failure it cannot see.
# These are correct as they stand and are expected to remain.
#
# 'unconverted' -- the reply is a lie on a failed call, and converting
# it is the rest of #5186. Each needs its direct accessor in mariadb.py
# moved in the same change, and each of its callers checked.
SILENT_FAILURE_ARMS: dict[str, str] = {
    'AcquireLock':
        'unconverted, but honest in effect: acquired=False is what the '
        'caller needs to know and ClusterLock retries',
    'ClaimCoalescibleSiblingsV2':
        'unconverted: an empty list reads as no siblings claimed',
    'DeleteAllArtifactIndexes':
        'unconverted: count=0 reads as an artifact which had no indexes',
    'DeleteBlobTransfersForBlob':
        'fail-safe: count=-1, which is not a count of rows and so '
        'cannot be mistaken for one',
    'DeleteExpiredNamespaceKeys':
        'unconverted: count=0 reads as no key having expired',
    'DeleteReservationsForIPAM':
        'unconverted: count=0 reads as a delete with nothing to do',
    'DeleteStaleClusterOperationTargets':
        'unconverted: count=0 reads as a prune with nothing to do',
    'DeleteStaleTransfers':
        'unconverted: count=0 reads as a sweep with nothing to do',
    'Dequeue':
        'unconverted: an empty claim reads as an empty queue',
    'FindBlobByHash':
        'unconverted: found=False reads as "no blob has this hash", so '
        'a failed read can produce a duplicate blob',
    'FindExistingCoalescibleOpV2':
        'unconverted: an empty op_uuid reads as nothing to coalesce '
        'with, so the work is done twice rather than wrongly',
    'FoldCoalescibleSiblings':
        'unconverted: an empty list reads as no siblings folded',
    'GetAddressesInUse':
        'unconverted: an empty list reads as an address range with '
        'nothing in it',
    'GetAllArtifactIndexes':
        'unconverted: an empty list reads as an artifact with no versions',
    'GetAllArtifacts':
        'unconverted: an empty list reads as a cluster with no artifacts',
    'GetAllBlobUuids':
        'unconverted, and currently uncalled in tree: an empty list '
        'reads as a cluster with no blobs',
    'GetAllNamespaceNames':
        'unconverted: an empty list reads as a cluster with no '
        'namespaces. The orphan artifact sweep already treats an empty '
        'list as unreadable and skips the pass, which is a caller-side '
        'guard rather than a fix',
    'GetAllNodeMetrics':
        'unconverted: an empty list reads as a cluster reporting no metrics',
    'GetAllNodeUuids':
        'unconverted, and currently uncalled in tree: an empty list '
        'reads as a cluster with no nodes',
    'GetBlobHashes':
        'unconverted: an empty list reads as an unhashed blob',
    'GetBlobTransfer':
        'unconverted: found=False reads as no such transfer',
    'GetBlobTransfersForBlob':
        'unconverted: an empty list reads as a blob with no transfers',
    'GetBlobTransfersForNode':
        'unconverted: an empty list reads as a node with no transfers',
    'GetClusterCapacity':
        'fail-safe: degraded=True, which the caller treats as unusable',
    'GetClusterOperationsByNode':
        'unconverted: an empty list reads as a node with no operations',
    'GetConsumedPortsForNode':
        'unconverted: an empty list reads as a node with no consumed '
        'ports, so a port can be handed out twice',
    'GetDnsMasqs':
        'unconverted: an empty list reads as no dnsmasq records',
    'GetExistingLocks':
        'unconverted: an empty list reads as no locks held',
    'GetExpiredBlobUuids':
        'unconverted: an empty list reads as no blob having expired',
    'GetLockHolder':
        'unconverted: held=False reads as "nobody holds this lock"',
    'GetMappingRuleAttributes':
        'fail-safe: corrupt=True, which the caller refuses to act on',
    'GetNetworkInterfacesByInstance':
        'unconverted: an empty list reads as an instance with no interfaces',
    'GetNetworkInterfacesByNetwork':
        'unconverted: an empty list reads as a network with no interfaces',
    'GetObjectEvents':
        'unconverted: an empty list reads as an object with no event history',
    'GetReservationsForIPAM':
        'unconverted: an empty list reads as an IPAM with no reservations',
    'GetSchedulerNodeCapacity':
        'fail-safe: degraded=True, which the scheduler treats as '
        'unplaceable',
    'GetStaleBlobHashes':
        'unconverted: an empty list reads as nothing needing reverification',
    'GetStaleTranscodedBlobUuids':
        'unconverted: an empty list reads as no stale transcode',
    'IsVsockCidInUse':
        'fail-safe: in_use=True, so an unreadable allocation table '
        'never hands out a CID which may be taken',
    'ListOrphanedClusterOperations':
        'unconverted: an empty list reads as no orphans',
    'ListStuckWorkQueueRows':
        'unconverted: an empty page reads as no stuck rows. The '
        'ListUnclaimedWorkQueueRows sibling above it is converted and '
        'is the shape to copy',
    'ReapFederationRateLimits':
        'unconverted: removed=0 reads as a reap with nothing to do',
    'ReapFederationReplay':
        'unconverted: removed=0 reads as a reap with nothing to do',
    'ReleaseHaloedAddresses':
        'unconverted: count=0 reads as a release with nothing to do',
    'RemoveAllReferencesFrom':
        'unconverted: count=0 reads as "there was nothing to remove", '
        'the delete side of #5181. Five callers in four modules drive '
        'it from a delete transition, so each needs its own review',
}

# Handlers which have been converted, and must stay converted.
# Deliberately absent from the registry above, and proven below to set a
# status instead. GetReferencesTo and GetStaleReferences came with the
# test; GetUploads followed in #5425, where an empty list read as a node
# with no uploads and the cleaner deleted its whole upload spool;
# RemoveAllReferencesTo was written converted in #5431, because a hard
# delete which read count=0 as a clean sweep would go on to delete the
# object's row and orphan every reference naming it.
CONVERTED_HANDLERS = ('GetReferencesTo', 'GetStaleReferences', 'GetUploads',
                      'RemoveAllReferencesTo')


def _sets_a_status(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if (isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr in ('set_code', 'abort')):
            return True
    return False


def _says_it_failed(call: ast.Call) -> bool:
    """Whether the reply being built has a field for the failure.

    ``success`` counts only when it is literally False, so a handler
    cannot be excused by an arm reporting a success it did not have.
    """
    for kw in call.keywords:
        if kw.arg in ('error', 'read_failed'):
            return True
        if kw.arg == 'success':
            return (isinstance(kw.value, ast.Constant)
                    and kw.value.value is False)
    return False


def _handler_arms() -> dict[str, list[int]]:
    """Every DatabaseService except arm which answers a silent reply.

    Returns a map of handler name to the line numbers of the offending
    return statements, so a failure names where to look.
    """
    with open(SERVICER_SOURCE) as f:
        tree = ast.parse(f.read())

    offenders: dict[str, list[int]] = {}
    for cls in ast.walk(tree):
        if not isinstance(cls, ast.ClassDef) or cls.name != 'DatabaseService':
            continue
        for fn in cls.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for handler in ast.walk(fn):
                if not isinstance(handler, ast.ExceptHandler):
                    continue
                if _sets_a_status(handler):
                    continue
                for ret in ast.walk(handler):
                    if not isinstance(ret, ast.Return):
                        continue
                    if (isinstance(ret.value, ast.Call)
                            and _says_it_failed(ret.value)):
                        continue
                    offenders.setdefault(fn.name, []).append(ret.lineno)
    return offenders


class ServicerSilentFailureInventoryTestCase(base.ShakenFistTestCase):
    def test_no_unregistered_silent_handler(self):
        unregistered = {
            name: lines for name, lines in _handler_arms().items()
            if name not in SILENT_FAILURE_ARMS
        }
        self.assertEqual(
            {}, unregistered,
            'These DatabaseService handlers answer an OK gRPC status with '
            'a reply which cannot say the call failed, and are not '
            'registered in SILENT_FAILURE_ARMS. Set a status instead -- '
            'UNAVAILABLE for a transient MariaDB failure, INTERNAL for an '
            'unexpected exception, INVALID_ARGUMENT for a request this '
            'build cannot decode -- following GetReferencesTo and '
            'GetObjectsByState. If the value answered is deliberately the '
            'fail-safe one, register it with that reasoning. See #5186.')

    def test_no_registered_handler_has_been_converted(self):
        arms = _handler_arms()
        stale = sorted(
            name for name in SILENT_FAILURE_ARMS if name not in arms)
        self.assertEqual(
            [], stale,
            'These handlers are registered in SILENT_FAILURE_ARMS but no '
            'longer answer a silent reply. Delete their entries: the '
            'registry is the remaining work for #5186, and an entry which '
            'outlives its defect makes that work look larger than it is.')

    def test_every_registered_entry_gives_a_reason(self):
        for name, reason in SILENT_FAILURE_ARMS.items():
            self.assertTrue(
                reason.startswith(('fail-safe', 'unconverted')),
                f'{name} needs a reason beginning "fail-safe:" or '
                f'"unconverted:"')

    def test_the_converted_handlers_set_a_status(self):
        # The positive half of the ratchet: an RPC which has been moved
        # must stay moved. Without this, reverting its status handling
        # would only need a registry entry to pass.
        arms = _handler_arms()
        for name in CONVERTED_HANDLERS:
            self.assertNotIn(
                name, arms,
                f'{name} has gone back to answering a failed call with '
                f'an empty list (#5186)')
            self.assertNotIn(name, SILENT_FAILURE_ARMS)

    def test_the_reader_finds_something(self):
        # The negative control for the AST reader itself. A reader which
        # silently matched nothing would make every assertion above pass.
        arms = _handler_arms()
        self.assertNotEqual({}, arms)
        self.assertIn('GetLockHolder', arms)
