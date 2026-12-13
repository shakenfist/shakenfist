"""A blob an instance on a node needs is fetched back when it goes missing.

The cleaner used to answer "this blob is not here after all" by dropping
the node's location and nothing else. That makes the database honest and
it is also the end of the matter: the dropped location takes the blob out
of the node's blob list, so nothing ever asks again, and when the last
location goes there is nothing left to replicate from. qemu holds its open
file descriptor across the unlink, so the instance keeps running and the
loss only surfaces at the next start -- which on a real cluster was
fourteen days later, by which time no copy existed anywhere (issue 5273).

This runs in the cluster tier because it needs more than one node to
replicate between, and because it has to reach into a hypervisor's blob
store as root.

The blob it damages is a snapshot this test took, so it is nobody else's:
no other test in the run can put the copy back, which is what makes the
assertion mean something rather than merely be green.

What it asserts is the blob store half of the loss, deliberately. The
instance's backing chain points at a transcode of the blob in
image_cache, which for a qcow2 blob with the cluster size Shaken Fist
uses is a hard link to the blob file -- so removing the blob store path
here drops one link and leaves the instance bootable, and getting the
file back is the whole of what the cleaner can do. The other half, where
the transcode went too, is not recovered by anything today and so cannot
be asserted here: see issue 5279.
"""

import json
import time

from testtools import content

from shakenfist_ci import base


# The cleaner looks for blobs its instances need once every 300 seconds,
# and then a transfer has to be queued, dispatched and completed. This is
# generous against that rather than tight against a measurement, because
# the failure it is guarding is permanent data loss and a slow pass is
# not a defect.
RECOVERY_WAIT = 600

BLOB_STORE = '/srv/shakenfist/blobs'


class TestBlobRecovery(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'blob-recovery'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.248.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def _snapshot_blob_uuid(self, instance_uuid):
        """Take a snapshot of an instance and return its blob uuid."""
        snap = self.test_client.snapshot_instance(instance_uuid)
        self.addDetail('snapshot', content.text_content(json.dumps(
            snap, indent=4, sort_keys=True)))
        blob_uuid = snap['vda']['blob_uuid']

        deadline = time.time() + 600
        while time.time() < deadline:
            b = self.system_client.get_blob(blob_uuid)
            if b['state'] == 'created':
                return blob_uuid
            time.sleep(5)

        self.fail('Snapshot blob %s never reached the created state'
                  % blob_uuid)

    def _blob_file_on_node(self, node, blob_uuid):
        """The blob's path in a node's blob store, or None.

        The store is sharded, so the path is found rather than computed:
        a test which hard coded the sharding would start passing
        vacuously the day the sharding changed.
        """
        out, _ = self._node_exec(
            node, ['find', BLOB_STORE, '-name', blob_uuid], sudo=True,
            check_exit_code=False)
        for line in out.splitlines():
            if line.strip().endswith(blob_uuid):
                return line.strip()
        return None

    def test_a_blob_an_instance_needs_is_fetched_back(self):
        inst1 = self.create_instance(
            'blob-recovery-source', 1, 1024,
            [{'network_uuid': self.net['uuid']}],
            [{'size': 8, 'base': base.CLUSTER_CI_IMAGE, 'type': 'disk'}],
            None, None)
        self._await_instance_ready(inst1['uuid'])

        # Neither instance is deleted through addCleanup().
        # BaseNamespacedTestCase's tearDown() already deletes every
        # instance in the namespace, blocks until they are gone, and then
        # deletes the namespace -- and testtools runs tearDown() before
        # cleanups. A cleanup registered here therefore runs against a
        # namespace which no longer exists, so delete_instance() cannot
        # even authenticate and raises UnauthenticatedException, failing
        # a test whose body passed. database_tier.py carries the same
        # note for the same reason.

        blob_uuid = self._snapshot_blob_uuid(inst1['uuid'])
        self.addDetail('blob_uuid', content.text_content(blob_uuid))

        # An instance which needs that blob, because needing it is the
        # whole reason the cleaner asks for it back.
        inst2 = self.create_instance(
            'blob-recovery-user', 1, 1024,
            [{'network_uuid': self.net['uuid']}],
            [{'size': 20, 'base': 'sf://blob/%s' % blob_uuid,
              'type': 'disk'}],
            None, None)
        self._await_instance_ready(inst2['uuid'])

        nodes = self._get_cluster_nodes()
        victim = self._node_by_identifier(nodes, inst2['node'])
        self.assertIsNotNone(
            victim, 'Could not resolve the node hosting %s' % inst2['uuid'])
        self._require_node_exec(victim)
        self._require_node_sudo(victim)

        # A copy somewhere else is what makes this recoverable at all. A
        # cluster which has not finished replicating the snapshot yet
        # cannot answer the question this test asks, so say so out loud
        # rather than destroy the only copy and fail.
        b = self.system_client.get_blob(blob_uuid)
        self.addDetail('blob_before', content.text_content(json.dumps(
            b, indent=4, sort_keys=True)))
        elsewhere = [loc for loc in b.get('locations', [])
                     if loc != victim.get('fqdn') and loc != victim.get('name')]
        if not elsewhere:
            self.skipTest(
                'Blob %s has no copy outside %s, so there is nothing to '
                'fetch it back from. Locations: %s'
                % (blob_uuid, victim.get('name'), b.get('locations')))

        path = self._blob_file_on_node(victim, blob_uuid)
        self.assertIsNotNone(
            path, 'Blob %s is not in %s\'s blob store, so the instance '
            'using it cannot be booting from it' % (blob_uuid,
                                                    victim.get('name')))

        # This is the pre-34b27d72d9 reaper's effect, reproduced: the
        # file goes while a running instance has it open as a backing
        # file, which the instance does not notice.
        self._emit_tracing_event({
            'msg': 'Removing a blob an instance needs',
            'node': victim.get('name'), 'blob': blob_uuid, 'path': path})
        self._node_exec(victim, ['rm', '-f', path], sudo=True)
        self.assertIsNone(self._blob_file_on_node(victim, blob_uuid))

        deadline = time.time() + RECOVERY_WAIT
        while time.time() < deadline:
            if self._blob_file_on_node(victim, blob_uuid):
                break
            time.sleep(10)

        self.addDetail('blob_after', content.text_content(json.dumps(
            self.system_client.get_blob(blob_uuid), indent=4,
            sort_keys=True)))
        self.assertIsNotNone(
            self._blob_file_on_node(victim, blob_uuid),
            'Blob %s was not fetched back to %s within %d seconds, so the '
            'instance using it would fail to start at the next reboot'
            % (blob_uuid, victim.get('name'), RECOVERY_WAIT))

        # And the location record says so again, so the next node to want
        # a copy can find this one.
        for identity in (victim.get('fqdn'), victim.get('name')):
            if identity in self.system_client.get_blob(
                    blob_uuid).get('locations', []):
                return
        self.fail('Blob %s is on disk on %s but is not recorded there'
                  % (blob_uuid, victim.get('name')))
