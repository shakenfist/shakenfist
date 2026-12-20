import json

from testtools import content

from shakenfist_ci import base


class TestDiskSpecifications(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'diskspecs'
        super().__init__(*args, **kwargs)

    def test_default(self):
        inst = self.create_instance(
            'test-default-disk', 1, 1024, None,
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'inst',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))

        self.assertIsNotNone(inst['uuid'])
        self._await_instance_ready(inst['uuid'])

        results = self._await_command(inst['uuid'], 'df -h')
        self.addDetail(
            'results',
            content.text_content(json.dumps(results, indent=4, sort_keys=True)))
        self.assertEqual(0, results['return-code'])
        self.assertEqual('', results['stderr'])
        self.assertTrue('vda' in results['stdout'])

        # The instance references the blob it actually boots from. A disk
        # given as an image URL carries no blob uuid in the instance's
        # disk specification -- create() resolves it from the artifact's
        # most recent index, long after the instance's references were
        # written -- so nothing referenced the backing blob, and once
        # delete_old_versions() dropped the artifact's own reference the
        # reapers saw a running instance's backing image as unused
        # (issue 5326). Asserted on this instance rather than on one of
        # its own, because it is already the shape the bug needed and a
        # second create does not buy more proof.
        inst = self.test_client.get_instance(inst['uuid'])
        self.addDetail(
            'inst ready',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))

        blob_uuids = [d['blob_uuid'] for d in inst['disks']
                      if d.get('blob_uuid')]
        self.assertEqual(1, len(blob_uuids))

        disk_refs = inst['references_from'].get('disk', [])
        self.assertEqual(
            blob_uuids, [r['target_uuid'] for r in disk_refs],
            'the instance does not reference the blob it boots from')

        # The index is the disk's position in the instance's disk
        # specification, which is what makes the reference written once
        # the blob is resolved refresh the earlier row rather than add a
        # second one for the same disk.
        self.assertEqual('0', disk_refs[0]['relationship_value'])
