"""A blob an instance on a node needs is fetched back when it goes missing.

The cleaner used to answer "this blob is not here after all" by dropping
the node's location and nothing else. That makes the database honest and
it is also the end of the matter: the dropped location takes the blob out
of the node's blob list, so nothing ever asks again, and when the last
location goes there is nothing left to replicate from.
docs/operator_guide/artifacts.md, under "When a blob goes missing from a
node", is the single account of how that gap opens on a running cluster
(issue 5273).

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
the transcode went and the blob store copy stayed, is
test_a_transcode_which_went_missing_is_rebuilt() below (issue 5279).

The instance which needs the blob also carries a blank extra disk, which
is not decoration. A disk with no backing blob used to reach the recovery
loop as a blob uuid of None, so the loop reported a running instance as
having lost its data and created /srv/shakenfist/blobs/No on the way to
saying so (issue 5295). Both are asserted here rather than in a test of
their own because the fetch back above is the proof that a recovery pass
actually ran in the window -- an absence assertion over a pass which never
happened is vacuously green, and a second ten minute cluster test to buy
the same proof is not worth the cloud time.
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

IMAGE_CACHE = '/srv/shakenfist/image_cache'

# A repair waits for a cleaner pass (300 seconds) and then a qemu-img
# convert of the blob; the backoff only delays a second attempt, since the
# first is enqueued in the pass which finds the gap. This covers one pass,
# the convert, and room for one backed-off retry. Generous against that
# rather than tight against a measurement, for the same reason
# RECOVERY_WAIT is.
TRANSCODE_WAIT = 900

# What the cleaner writes on the blob when it asks for a transcode back.
# docs/operator_guide/artifacts.md names this string to operators.
TRANSCODE_MISSING_MESSAGE = (
    'image cache transcode missing for a blob instances on this node boot '
    'from, rebuild requested')

# str(None)[0:2], which is the shard directory a blob uuid of None names.
# Nothing should ever create it: a shard is the first two characters of a
# uuid, and no uuid begins 'No'.
NONE_SHARD_NAME = 'No'

# What the cleaner writes on an instance whose backing blob it believes is
# gone. Durable, and readable by the instance's own namespace.
LOSS_MESSAGE = 'instance cannot start until its backing blob is restored'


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
        # The blank second disk is the issue 5295 subject: it has a size
        # and no base, so Instance._populate_block_devices() records it
        # with a blob_uuid of None.
        inst2 = self.create_instance(
            'blob-recovery-user', 1, 1024,
            [{'network_uuid': self.net['uuid']}],
            [{'size': 20, 'base': 'sf://blob/%s' % blob_uuid,
              'type': 'disk'},
             {'size': 1, 'type': 'disk'}],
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

        # A recovery pass demonstrably ran in the window above, so the two
        # absences below are a statement about that pass rather than about
        # nothing having happened yet.
        self._assert_no_blank_disk_data_loss(victim, inst2['uuid'])

        # And the location record says so again, so the next node to want
        # a copy can find this one.
        for identity in (victim.get('fqdn'), victim.get('name')):
            if identity in self.system_client.get_blob(
                    blob_uuid).get('locations', []):
                return
        self.fail('Blob %s is on disk on %s but is not recorded there'
                  % (blob_uuid, victim.get('name')))

    def _image_cache_entry_on_node(self, node, blob_uuid):
        """The transcode's path in a node's image cache, or None.

        Found rather than computed for the same reason the blob store path
        is: a test which hard coded the layout would start passing
        vacuously the day the layout changed. The .partial name a
        conversion in progress uses is not an entry and is skipped, which
        is also what makes finding nothing mean the conversion has not
        finished.
        """
        out, _ = self._node_exec(
            node, ['find', IMAGE_CACHE, '-name', '%s.*' % blob_uuid],
            sudo=True, check_exit_code=False)
        for line in out.splitlines():
            path = line.strip()
            if path.endswith('.qcow2') or path.endswith('.iso'):
                return path
        return None

    def test_a_transcode_which_went_missing_is_rebuilt(self):
        """A node which lost only the transcode gets it back by itself.

        The usual shape after a disk failure: the cleaner removes a blob
        and its cache entry together, the blob comes back, the transcode
        does not, and the instance still cannot start because its disks
        chain to the transcode rather than to the blob. Nothing rebuilt
        that before issue 5279, and the operator guide's answer was a
        qemu-img recipe for a human. This asserts the cleaner now asks for
        it, that the entry it writes is a finished one, and that the
        instance starts from it again.
        """
        inst1 = self.create_instance(
            'transcode-recovery-source', 1, 1024,
            [{'network_uuid': self.net['uuid']}],
            [{'size': 8, 'base': base.CLUSTER_CI_IMAGE, 'type': 'disk'}],
            None, None)
        self._await_instance_ready(inst1['uuid'])

        blob_uuid = self._snapshot_blob_uuid(inst1['uuid'])
        self.addDetail('blob_uuid', content.text_content(blob_uuid))

        # The instance whose backing chain is the transcode of that blob.
        inst2 = self.create_instance(
            'transcode-recovery-user', 1, 1024,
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

        entry = self._image_cache_entry_on_node(victim, blob_uuid)
        self.assertIsNotNone(
            entry, 'Blob %s has no image cache entry on %s, so the instance '
            'using it is not booting from one'
            % (blob_uuid, victim.get('name')))

        # The gap this test is about is the transcode-only one, so the blob
        # store copy has to stay. If it is not there the cleaner is looking
        # at the other half of the loss and the assertion below would be
        # about a different repair.
        blob_path = self._blob_file_on_node(victim, blob_uuid)
        self.assertIsNotNone(
            blob_path, 'Blob %s is not in %s\'s blob store, so this is the '
            'blob store half of the loss rather than the transcode half'
            % (blob_uuid, victim.get('name')))

        # Powered off first: the repair is what makes the instance
        # startable again, and starting it is how that is asserted.
        self._flush_guest_writes(inst2['uuid'])
        self.test_client.power_off_instance(inst2['uuid'])
        self._await_instance_not_ready(inst2['uuid'])
        self._assert_power_state(inst2['uuid'], 'off', 'after power off')

        self._emit_tracing_event({
            'msg': 'Removing an image cache transcode an instance needs',
            'node': victim.get('name'), 'blob': blob_uuid, 'path': entry})
        self._node_exec(victim, ['rm', '-f', entry], sudo=True)
        self.assertIsNone(self._image_cache_entry_on_node(victim, blob_uuid))

        # The blob store copy is untouched, which is what makes this the
        # transcode-only case the cleaner has to repair on its own.
        self.assertIsNotNone(self._blob_file_on_node(victim, blob_uuid))

        deadline = time.time() + TRANSCODE_WAIT
        while time.time() < deadline:
            if self._image_cache_entry_on_node(victim, blob_uuid):
                break
            time.sleep(10)

        self.assertIsNotNone(
            self._image_cache_entry_on_node(victim, blob_uuid),
            'The image cache transcode of blob %s was not rebuilt on %s '
            'within %d seconds, so the instance using it cannot start'
            % (blob_uuid, victim.get('name'), TRANSCODE_WAIT))

        # The repair is recorded on the blob, which is where the operator
        # guide tells an operator to look for it.
        messages = [e.get('message') for e in
                    self.system_client.get_blob_events(blob_uuid)]
        self.assertIn(
            TRANSCODE_MISSING_MESSAGE, messages,
            'The transcode was rebuilt but no event on blob %s says a '
            'rebuild was requested' % blob_uuid)

        self.test_client.power_on_instance(inst2['uuid'])
        self._await_instance_ready(inst2['uuid'])
        self._assert_power_state(inst2['uuid'], 'on', 'after power on')

    def _assert_no_blank_disk_data_loss(self, node, instance_uuid):
        """A disk with no blob is not a blob whose copies are all gone.

        Two symptoms of one defect, asserted together because they were
        produced by the same call in the same instant: the report, and the
        shard directory that computing a path for a uuid of None created
        (issue 5295).
        """
        out, _ = self._node_exec(
            node,
            ['find', BLOB_STORE, '-maxdepth', '1', '-name', NONE_SHARD_NAME],
            sudo=True, check_exit_code=False)
        found = [line.strip() for line in out.splitlines()
                 if line.strip().endswith('/%s' % NONE_SHARD_NAME)]
        self.assertEqual(
            [], found,
            '%s/%s exists on %s, so something asked where a blob with no '
            'uuid would live' % (BLOB_STORE, NONE_SHARD_NAME,
                                 node.get('name')))

        # Read the instance's own eventlog, which is where a tenant sees
        # this. An event naming a blob is a real report about a real blob
        # and is not this defect; one with no blob in it is.
        # Filtered to audit and read deep, because a booting instance emits
        # well over a hundred events and an absence assertion over the
        # default page would pass by not looking far enough.
        blobless = [
            e for e in self.system_client.get_instance_events(
                instance_uuid, event_type='audit', limit=1000)
            if e.get('message') == LOSS_MESSAGE
            and (e.get('extra') or {}).get('blob') is None]
        self.assertEqual(
            [], blobless,
            'Instance %s was told its backing blob is gone without being '
            'told which blob, which is a blank disk reported as data loss'
            % instance_uuid)
