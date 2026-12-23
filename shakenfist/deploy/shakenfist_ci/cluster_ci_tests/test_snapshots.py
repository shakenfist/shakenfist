import json
import time

from testtools import content

from shakenfist_ci import base


class TestSnapshots(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'snapshots'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def test_single_disk_snapshots(self):
        inst1 = self.create_instance(
            'test-snapshots', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst1', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst1['node'])
        self._await_instance_ready(inst1['uuid'])

        # Take a snapshot
        self._emit_tracing_event({
            'msg': 'Start snapshot'
        })
        snap1 = self.test_client.snapshot_instance(inst1['uuid'])
        self.addDetail('snap1', content.text_content(json.dumps(
            snap1, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap1)
        self._emit_tracing_event({
            'msg': 'Finished snapshot',
            'snapshot': snap1
        })

        # Wait until the blob uuid specified above is the one used for the
        # current snapshot
        start_time = time.time()
        while time.time() - start_time < 600:
            snapshots = self.test_client.get_instance_snapshots(inst1['uuid'])
            if snapshots and snapshots[-1].get('blob_uuid') == snap1['vda']['blob_uuid']:
                break
            time.sleep(5)

        self.addDetail('snapshots', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertEqual(1, len(snapshots))
        self.assertEqual(
            'created', snapshots[0]['state'],
            'snapshot %s is not in a created state' % snapshots[0]['uuid'])
        self._emit_tracing_event({
            'msg': 'Snapshot in created state',
            'snapshots': snapshots
        })

        # Check blob exists and has correct reference count
        snapshot_uuid = snapshots[-1]['uuid']

        # Wait until snapshot is in the created state
        start_time = time.time()
        while time.time() - start_time < 600:
            snap1_info = self.test_client.get_artifact(snapshot_uuid)
            if snap1_info['state'] == 'created':
                break
            time.sleep(5)

        self.addDetail('snap1_info', content.text_content(json.dumps(
            snap1_info, indent=4, sort_keys=True)))
        self.assertEqual('created', snap1_info['state'])
        self.assertEqual(1, len(snap1_info.get('blobs', [])))

        # The requester should not be able to see location information
        blob_uuid = snap1_info['blobs'][1]['uuid']
        blob1_info = self.test_client.get_blob(blob_uuid)
        self.addDetail('blob1_info', content.text_content(json.dumps(
            blob1_info, indent=4, sort_keys=True)))
        self.assertFalse('blob_location' in blob1_info['references_to'])
        self.assertFalse('locations' in blob1_info)

        # ... but non-Node references such as the snapshot artifact's index
        # entry should still be visible to the owning namespace (issue 3862)
        self.assertTrue('artifact_index' in blob1_info['references_to'])

        # Admins _should_ be able to see location information
        blob1_admin_info = self.system_client.get_blob(blob_uuid)
        self.addDetail('blob1_admin_info', content.text_content(json.dumps(
            blob1_admin_info, indent=4, sort_keys=True)))
        self.assertTrue('blob_location' in blob1_admin_info['references_to'])
        self.assertTrue('locations' in blob1_admin_info)

        self.assertEqual(1, snap1_info['blobs'][1]['reference_count'],
                         'blob %s does not have a reference count of 1'
                         % snap1_info['blobs'][1]['uuid'])
        self.assertEqual(None, snap1_info['blobs'][1]['depends_on'],
                         'blob %s should not depend on another blob'
                         % snap1_info['blobs'][1]['uuid'])
        self._emit_tracing_event({
            'msg': 'Snapshot blob in created state',
            'snapshots': snapshots
        })

        # Take another snapshot, we only get the new snapshot returned
        self._emit_tracing_event({
            'msg': 'Start snapshot'
        })
        snap2 = self.test_client.snapshot_instance(inst1['uuid'])
        self._emit_tracing_event({
            'msg': 'Finished snapshot',
            'snapshot': snap2
        })

        # Wait until the blob uuid specified above is the one used for the
        # current snapshot
        start_time = time.time()
        while time.time() - start_time < 600:
            snapshots = self.test_client.get_instance_snapshots(inst1['uuid'])
            if snapshots and snapshots[-1].get('blob_uuid') == snap2['vda']['blob_uuid']:
                break
            time.sleep(5)

        self.addDetail('snapshots_after_snap2', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertEqual(2, len(snapshots))
        self.assertEqual('sf://instance/%s/vda'
                         % inst1['uuid'], snapshots[0]['source_url'])
        self._emit_tracing_event({
            'msg': 'New snapshot is current snapshot',
            'snapshots': snapshots
        })

        # Now attempt to boot the snapshot via blob uuid
        inst2 = self.create_instance(
            'cirros-from-blob', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': 'sf://blob/%s' % snap2['vda']['blob_uuid'],
                    'type': 'disk'
                }
            ], None, None)
        self._emit_tracing_event({
            'msg': 'Start instance from snapshot blob uuid',
            'instance_uuid': inst2['uuid']
        })

        self.addDetail('inst2', content.text_content(json.dumps(
            inst2, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst2['uuid'])
        self.assertIsNotNone(inst2['node'])
        self._await_instance_ready(inst2['uuid'])

        # Now attempt to boot the snapshot via snapshot uuid
        inst3 = self.create_instance(
            'cirros-from-snapshot', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': 'sf://snapshot/%s' % snap2['vda']['artifact_uuid'],
                    'type': 'disk'
                }
            ], None, None)
        self._emit_tracing_event({
            'msg': 'Start instance from snapshot artifact uuid',
            'instance_uuid': inst2['uuid']
        })

        self.addDetail('inst3', content.text_content(json.dumps(
            inst3, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst3['uuid'])
        self.assertIsNotNone(inst3['node'])
        self._await_instance_ready(inst3['uuid'])

        # Test deleting snapshot versions
        versions = self.test_client.get_artifact_versions(snapshot_uuid)
        self.addDetail('versions', content.text_content(json.dumps(
            versions, indent=4, sort_keys=True)))
        self.assertEqual(2, len(versions))

        # Each version says why the artifact still holds it, and the
        # newest is the one a new instance would be given (issue 5379).
        self.assertEqual(
            ['within_limit', 'current'],
            [v['retention'] for v in sorted(versions, key=lambda v: v['index'])])

        self.test_client.delete_artifact_version(snapshot_uuid, 2)
        versions = self.test_client.get_artifact_versions(snapshot_uuid)
        self.addDetail('versions_after_delete', content.text_content(json.dumps(
            versions, indent=4, sort_keys=True)))
        self.assertEqual(1, len(versions))
        self._emit_tracing_event({
            'msg': 'Deleted a snapshot'
        })

        # Take another snapshot
        self._emit_tracing_event({
            'msg': 'Start snapshot'
        })
        snap2 = self.test_client.snapshot_instance(inst1['uuid'])
        self._emit_tracing_event({
            'msg': 'Finished snapshot',
            'snapshot': snap2
        })

        # Wait for the index to increment (it happens after the snapshot IO)
        start_time = time.time()
        while time.time() - start_time < 600:
            versions = self.test_client.get_artifact_versions(snapshot_uuid)
            if len(versions) == 2:
                break
            time.sleep(5)
        self.addDetail('versions_after_snap3', content.text_content(json.dumps(
            versions, indent=4, sort_keys=True)))
        self.assertEqual(2, len(versions))
        self._emit_tracing_event({
            'msg': 'New snapshot is current snapshot',
            'snapshots': snapshots
        })

        # Delete that new snapshot -- note it's index 3 because we deleted
        # index 2 above and indexes shouldn't be reused.
        self.test_client.delete_artifact_version(snapshot_uuid, 3)

        # Delete only version in artifact
        self.test_client.delete_artifact_version(snapshot_uuid, 1)
        versions = self.test_client.get_artifact_versions(snapshot_uuid)
        self.addDetail('versions_final', content.text_content(json.dumps(
            versions, indent=4, sort_keys=True)))
        self.assertEqual(0, len(versions))

        snap_info = self.test_client.get_artifact(snapshot_uuid)
        self.addDetail('snap_info', content.text_content(json.dumps(
            snap_info, indent=4, sort_keys=True)))
        self.assertEqual('deleted', snap_info['state'])

        self.test_client.delete_instance(inst1['uuid'])
        self.test_client.delete_instance(inst2['uuid'])
        self.test_client.delete_instance(inst3['uuid'])

    def test_multiple_disk_snapshots(self):
        inst = self.create_instance(
            'test-multi-snapshots', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                },
                {
                    'size': 8,
                    'type': 'disk'
                },
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'cdrom'
                }
            ], None, None)

        self.addDetail('inst', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst['uuid'])
        self.assertIsNotNone(inst['node'])
        self._await_instance_ready(inst['uuid'])

        snap1 = self.test_client.snapshot_instance(inst['uuid'], all=True)
        self.addDetail('snap1', content.text_content(json.dumps(
            snap1, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap1)

        # Wait until all blob uuids in the returned snapshot are created
        waiting_for = []
        for device in snap1:
            waiting_for.append(snap1[device]['blob_uuid'])
        self.addDetail('waiting_for', content.text_content(json.dumps(
            waiting_for, indent=4, sort_keys=True)))
        self.assertEqual(2, len(waiting_for))
        self._await_blobs_ready(waiting_for)

        start_time = time.time()
        while time.time() - start_time < 120:
            snapshots = self.test_client.get_instance_snapshots(inst['uuid'])
            if len(snapshots) == 2:
                break
            time.sleep(5)

        snapshot_blob_uuids = []
        for s in snapshots:
            snapshot_blob_uuids.append(s['blob_uuid'])

        self.addDetail('snapshots', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertTrue(snap1['vdc']['blob_uuid'] in snapshot_blob_uuids)
        self.assertEqual(
            2, len(snapshots), 'Snapshot list %s is incomplete' % snapshots)

        snap2 = self.test_client.snapshot_instance(inst['uuid'], all=True)
        self.addDetail('snap2', content.text_content(json.dumps(
            snap2, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap2)

        # Wait until all blob uuids in the returned snapshot are created
        waiting_for = []
        for device in snap2:
            waiting_for.append(snap2[device]['blob_uuid'])
        self._await_blobs_ready(waiting_for)

        start_time = time.time()
        while time.time() - start_time < 120:
            snapshots = self.test_client.get_instance_snapshots(inst['uuid'])
            if len(snapshots) == 4:
                break
            time.sleep(5)
        self.addDetail('snapshots_final', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertEqual(4, len(snapshots))

        for snap in snapshots:
            self.assertIn(snap['source_url'].split('/')[-1], ['vda', 'vdc'])
            self.assertTrue(snap['source_url'].startswith(
                'sf://instance/%s' % inst['uuid']))

        self.test_client.delete_instance(inst['uuid'])

    def test_labels(self):
        inst1 = self.create_instance(
            'test-labels', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst1', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst1['node'])

        self._await_instance_ready(inst1['uuid'])

        # Take a snapshot
        snap = self.test_client.snapshot_instance(
            inst1['uuid'], label_name='testlabel')
        self.addDetail('snap', content.text_content(json.dumps(
            snap, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap)

        # Now attempt to boot the snapshot via snapshot uuid
        inst2 = self.create_instance(
            'cirros-from-snapshot', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': 'label:testlabel',
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst2', content.text_content(json.dumps(
            inst2, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst2['uuid'])
        self.assertIsNotNone(inst2['node'])
        self._await_instance_ready(inst2['uuid'])

        self.test_client.delete_instance(inst1['uuid'])
        self.test_client.delete_instance(inst2['uuid'])

    def test_labels_with_deleted_snapshot(self):
        inst1 = self.create_instance(
            'test-deleted-snapshot', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst1', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst1['node'])

        self._await_instance_ready(inst1['uuid'])

        # Take a snapshot
        snap = self.test_client.snapshot_instance(
            inst1['uuid'], label_name='anotherlabel', delete_snapshot_after_label=True)
        self.addDetail('snap', content.text_content(json.dumps(
            snap, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap)

        # Wait for the label, we cannot use _await_artifacts_ready here because
        # we don't know the UUID for the label artifact
        start_time = time.time()
        artifact_uuid = None
        while not artifact_uuid:
            for a in self.test_client.get_artifacts():
                if a['source_url'] == 'sf://label/%s/anotherlabel' % self.namespace:
                    artifact_uuid = a['uuid']
                    break

            if not artifact_uuid:
                time.sleep(20)
                if time.time() - start_time > 600:
                    raise base.TimeoutException('Label never appeared')

        self._await_artifacts_ready([artifact_uuid])

        # Ensure the snapshot is gone
        for a in self.test_client.get_artifacts():
            if a['uuid'] == snap['vda']['artifact_uuid']:
                self.fail('Snapshot remains')

    def test_specific_device_snapshots(self):
        inst = self.create_instance(
            'test-device-snapshots', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                },
                {
                    'size': 8,
                    'type': 'disk'
                },
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst['uuid'])
        self.assertIsNotNone(inst['node'])
        self._await_instance_ready(inst['uuid'])

        snap1 = self.test_client.snapshot_instance(inst['uuid'], device='vdc')
        self.addDetail('snap1', content.text_content(json.dumps(
            snap1, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap1)

        # Wait until the blob uuid specified above is the one used for the
        # current snapshot
        target_uuid = snap1['vdc']['blob_uuid']
        start_time = time.time()
        while time.time() - start_time < 600:
            snapshots = self.test_client.get_instance_snapshots(inst['uuid'])
            if snapshots and snapshots[-1].get('blob_uuid') == target_uuid:
                break
            time.sleep(5)
        self.addDetail(
            'wait1',
            content.text_content(f'We waited {time.time() - start_time} seconds '
                                 f'for blob uuid {target_uuid}'))

        self.addDetail('snapshots', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertEqual(1, len(snapshots))

        snap2 = self.test_client.snapshot_instance(
            inst['uuid'], device='vdc', label_name='foo')
        self.addDetail('snap2', content.text_content(json.dumps(
            snap2, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap2)

        # Wait until the blob uuid specified above is the one used for the
        # current snapshot
        target_uuid = snap2['vdc']['blob_uuid']
        start_time = time.time()
        while time.time() - start_time < 600:
            snapshots = self.test_client.get_instance_snapshots(inst['uuid'])
            if snapshots and snapshots[-1].get('blob_uuid') == snap2['vdc']['blob_uuid']:
                break
            time.sleep(5)
        self.addDetail(
            'wait2',
            content.text_content(f'We waited {time.time() - start_time} seconds '
                                 f'for blob uuid {target_uuid}'))

        self.addDetail('snapshots_final', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertEqual(2, len(snapshots))

        for snap in snapshots:
            self.assertEqual('vdc', snap['source_url'].split('/')[-1])
            self.assertTrue(snap['source_url'].startswith(
                'sf://instance/%s' % inst['uuid']))

        self.test_client.delete_instance(inst['uuid'])

    def test_thin_snapshots(self):
        inst1 = self.create_instance(
            'thin-original', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 20,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, base.load_userdata('cluster_ci_tests', 'writedata'))

        self.addDetail('inst1', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst1['node'])

        self._await_instance_ready(inst1['uuid'])
        self.assertInstanceConsoleAfterBoot(inst1['uuid'], 'System booted ok')

        # Determine the id of the blob backing the instance disk
        backing_blob = inst1['disk_spec'][0]['blob_uuid']

        # Take a snapshot
        snap1 = self.test_client.snapshot_instance(inst1['uuid'], thin=True)
        self.addDetail('snap1', content.text_content(json.dumps(
            snap1, indent=4, sort_keys=True)))
        self.assertIsNotNone(snap1)

        # Ensure the snapshot is ready
        self._await_artifacts_ready([snap1['vda']['artifact_uuid']])

        # Wait until the blob uuid specified above is the one used for the
        # current snapshot
        start_time = time.time()
        while time.time() - start_time < 600:
            snapshots = self.test_client.get_instance_snapshots(inst1['uuid'])
            if snapshots and snapshots[-1].get('blob_uuid') == snap1['vda']['blob_uuid']:
                break
            time.sleep(5)

        self.addDetail('snapshots', content.text_content(json.dumps(
            snapshots, indent=4, sort_keys=True)))
        self.assertEqual(1, len(snapshots))
        self.assertEqual('created', snapshots[0]['state'])

        # Check blob exists, has correct reference count, and depends on previous
        # blob
        snapshot_uuid = snapshots[-1]['uuid']
        snap1_info = self.test_client.get_artifact(snapshot_uuid)
        self.addDetail('snap1_info', content.text_content(json.dumps(
            snap1_info, indent=4, sort_keys=True)))
        self.assertEqual('created', snap1_info['state'])
        self.assertEqual(1, len(snap1_info.get('blobs', [])))
        self.assertEqual(1, snap1_info['blobs'][1]['reference_count'])
        self.assertEqual(backing_blob, snap1_info['blobs'][1]['depends_on'])

        # Refresh our view of the instance
        inst1 = self.test_client.get_instance(inst1['uuid'])
        self.addDetail('inst1_refreshed', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))

        # We wrote 50mb of data in our boot script, but there will also be other
        # changes (disk resize, log files, etc). Let's just make sure the snapshot
        # is a lot smaller than the base image.
        b = self.test_client.get_blob(inst1['disks'][0]['blob_uuid'])
        self.addDetail('blob', content.text_content(json.dumps(
            b, indent=4, sort_keys=True)))
        self.assertNotEqual(None, b['size'])
        self.assertLess(snap1_info['blobs'][1]['size'], b['size'])

        # Try booting an instance with the thin snapshot
        inst2 = self.create_instance(
            'thin-snapshot', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 20,
                    'base': 'sf://blob/%s' % inst1['disks'][0]['blob_uuid'],
                    'type': 'disk'
                }
            ], None, base.load_userdata('cluster_ci_tests', 'writedata'))

        self.addDetail('inst2', content.text_content(json.dumps(
            inst2, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst2['uuid'])
        self.assertIsNotNone(inst2['node'])

        self._await_instance_ready(inst2['uuid'])
        inst2 = self.test_client.get_instance(inst2['uuid'])
        self.addDetail('inst2_refreshed', content.text_content(json.dumps(
            inst2, indent=4, sort_keys=True)))
        self.assertNotIn(inst2['agent_system_boot_time'], [None, 0])

        # Cleanup
        self.test_client.delete_instance(inst1['uuid'])
        self.test_client.delete_instance(inst2['uuid'])
