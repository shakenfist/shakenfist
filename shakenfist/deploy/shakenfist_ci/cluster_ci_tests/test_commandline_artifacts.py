import json
import sys
import time

from testtools import content

from shakenfist_ci import base
from shakenfist_ci import process


def _exec(cmd, env=None):
    # mask_secrets() on the way to stderr is a backstop, not the
    # protection: _exec_client() hands the namespace key to sf-client
    # through env rather than building it into cmd, so there is nothing
    # here to mask. See process.SECRET_FLAG_RE.
    sys.stderr.write('\n----- Exec: %s -----\n' % process.mask_secrets(cmd))
    out, err = process.execute(cmd, shell=True, env=env)
    for line in out.split('\n'):
        sys.stderr.write('out: %s\n' % line)
    sys.stderr.write('\n')
    for line in err.split('\n'):
        sys.stderr.write('err: %s\n' % line)
    sys.stderr.write('\n----- End: %s -----\n' % process.mask_secrets(cmd))
    return out


class TestArtifactCommandLine(base.BaseNamespacedTestCase):
    """Make sure the command line client works."""

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'artifact-commandline'
        super().__init__(*args, **kwargs)

    def _exec_client(self, cmd):
        # sf-client has read SHAKENFIST_API_URL, SHAKENFIST_NAMESPACE and
        # SHAKENFIST_KEY since v0.2.5. Using them keeps the namespace key
        # out of the command line, which _exec() writes to stderr on every
        # invocation and which the harness prints again on failure.
        return _exec('sf-client %s' % cmd,
                     env={
                         'SHAKENFIST_API_URL': self.test_client.base_url,
                         'SHAKENFIST_NAMESPACE': self.namespace,
                         'SHAKENFIST_KEY': self.namespace_key,
                     })

    def test_artifact_commands(self):
        # Ensure we have a version of cirros in the cache
        self._exec_client('artifact cache cirros')

        # Ensure that cirros appears in the list of artifacts
        cirros_uuid = None
        self.assertRegex(
            self._exec_client('artifact list'), '.*cirros.*')
        artifacts = json.loads(self._exec_client('--json artifact list'))
        self.addDetail('artifacts', content.text_content(json.dumps(
            artifacts, indent=4, sort_keys=True)))
        for a in artifacts:
            if a['source_url'] == 'cirros':
                cirros_uuid = a['uuid']
                self.assertIn(a['state'], ['initial', 'created'])
        self.assertIsNotNone(cirros_uuid)

        # Show the artifact
        self.assertRegex(
            self._exec_client('artifact show %s' % cirros_uuid), '.*image.*')

        # Wait until we have a blob_uuid
        start_time = time.time()
        a = json.loads(self._exec_client(
            '--json artifact show %s' % cirros_uuid))
        while time.time() - start_time < 5 * 60:
            if a.get('blob_uuid'):
                break
            time.sleep(5)
            a = json.loads(self._exec_client('--json artifact show %s'
                                             % cirros_uuid))

        self.addDetail('a', content.text_content(json.dumps(
            a, indent=4, sort_keys=True)))
        self.assertIn('blob_uuid', a)

        # Show artifact versions
        versions = json.loads(self._exec_client(
            'artifact versions %s' % cirros_uuid))
        self.addDetail('versions', content.text_content(json.dumps(
            versions, indent=4, sort_keys=True)))
        self.assertEqual(1, len(versions))

    def test_artifact_commands_multiple_versions(self):
        url = 'https://sfcbr.shakenfist.com/cgi-bin/uuid.cgi'
        self._exec_client('artifact cache "%s"' % url)
        time.sleep(5)
        self._exec_client('artifact cache "%s"' % url)
        time.sleep(5)
        self._exec_client('artifact cache "%s"' % url)
        time.sleep(5)
        self._exec_client('artifact cache "%s"' % url)
        time.sleep(5)
        self._exec_client('artifact cache "%s"' % url)

        # Ensure that our download appears in the list of artifacts
        artifact_urls = []
        artifact_uuid = None
        artifacts = json.loads(self._exec_client('--json artifact list'))
        self.addDetail('artifacts', content.text_content(json.dumps(
            artifacts, indent=4, sort_keys=True)))
        for a in artifacts:
            artifact_urls.append(a['source_url'])
            if a['source_url'] == url:
                artifact_uuid = a['uuid']
                self.assertIn(
                    a['state'], ['initial', 'created'],
                    'Artifact %s was not created' % a['uuid'])
        self.assertIsNotNone(artifact_uuid)

        # Wait for downloads
        time.sleep(30)

        # Ensure we have the right number of versions
        start_time = time.time()
        while time.time() - start_time < 5 * 60:
            versions = json.loads(self._exec_client(
                'artifact versions %s' % artifact_uuid))
            # Number of versions will be limited to the max_versions setting
            if len(versions) == 3:
                return
            time.sleep(30)

        self.addDetail('versions', content.text_content(json.dumps(
            versions, indent=4, sort_keys=True)))
        self.fail('Never received the correct number of versions. I have %d'
                  % len(versions))

    def test_artifact_show(self):
        # NOTE(mikal): blobs use strings as indexes in this test as the
        # output from the command line client is JSON not a python dict.

        # inst2 below boots from a snapshot of inst1's disk, so the two
        # are deliberately co-located: the pin is what keeps that blob
        # local instead of pulling it across the mesh. The node is
        # therefore chosen for both of them before either exists, rather
        # than taken from wherever the scheduler put inst1 -- a node with
        # room for one instance is not a node with room for two, and
        # nothing in the test frees inst1 to make the second fit (issue
        # 5385). With no such node both go unpinned, which costs a blob
        # transfer and asserts the same thing.
        disk = [
            {
                'size': 8,
                'base': base.CLUSTER_CI_IMAGE,
                'type': 'disk'
            }
        ]
        host = self._hypervisor_with_room(2, 1, 1024, disk)
        placement = host['name'] if host else None
        self.addDetail('placement', content.text_content(str(placement)))

        # Create an instance
        inst1 = self.create_instance(
            'test-artifact-show', 1, 1024, None, disk, None, None,
            force_placement=placement)
        self.addDetail('inst1', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))
        self._await_instance_ready(inst1['uuid'])

        # Take a snapshot
        snap1 = json.loads(self._exec_client(
            '--json --async block instance snapshot %s' % inst1['uuid']))
        self.addDetail('snap1', content.text_content(json.dumps(
            snap1, indent=4, sort_keys=True)))
        self.assertIn('vda', snap1)
        self.assertIn('artifact_uuid', snap1['vda'])
        snap_uuid = snap1['vda']['artifact_uuid']

        # Ensure the snapshot is ready
        self._await_artifacts_ready([snap_uuid])

        # Check the blobs information for the first version
        show_info = json.loads(self._exec_client(
            '--json artifact show %s' % snap_uuid))
        self.addDetail('show_info', content.text_content(json.dumps(
            show_info, indent=4, sort_keys=True)))
        self.assertEqual('created', show_info['state'])
        self.assertIn('blobs', show_info)
        self.assertEqual(1, len(show_info['blobs']))
        self.assertIn('1', show_info['blobs'])

        self.assertIn('size', show_info['blobs']['1'])
        self.assertIsInstance(show_info['blobs']['1']['size'], int)
        self.assertGreater(show_info['blobs']['1']['size'], 100000)

        self.assertIn('instances', show_info['blobs']['1'])
        self.assertEqual(0, len(show_info['blobs']['1']['instances']))

        # Start an instance on the snapshot
        inst2 = self.create_instance(
            'test-cirros-boot-no-network', 1, 1024, None,
            [
                {
                    'size': 8,
                    'base': 'sf://snapshot/%s' % snap_uuid,
                    'type': 'disk'
                }
            ], None, None, force_placement=placement)
        self.addDetail('inst2', content.text_content(json.dumps(
            inst2, indent=4, sort_keys=True)))
        self._await_instance_ready(inst2['uuid'])

        # Test instance is listed against blob in snapshot listing
        show_info = json.loads(self._exec_client(
            '--json artifact show %s' % snap_uuid))
        self.addDetail('show_info_with_inst', content.text_content(json.dumps(
            show_info, indent=4, sort_keys=True)))
        self.assertIn('blobs', show_info)
        self.assertEqual(1, len(show_info['blobs']))

        self.assertIn('instances', show_info['blobs']['1'])
        self.assertEqual(1, len(show_info['blobs']['1']['instances']))
        self.assertEqual(
            inst2['uuid'], show_info['blobs']['1']['instances'][0])

        # Take a second snapshot of the original instance
        self._exec_client(
            '--json --async block instance snapshot %s' % inst1['uuid'])

        # Check the second snapshot is listed
        show_info = json.loads(self._exec_client(
            '--json artifact show %s' % snap_uuid))
        self.addDetail('show_info_final', content.text_content(json.dumps(
            show_info, indent=4, sort_keys=True)))
        self.assertIn('blobs', show_info)
        self.assertEqual(2, len(show_info['blobs']))

        self.assertIn('1', show_info['blobs'])
        self.assertIn('instances', show_info['blobs']['1'])
        self.assertEqual(1, len(show_info['blobs']['1']['instances']))
        self.assertEqual(
            inst2['uuid'], show_info['blobs']['1']['instances'][0])

        self.assertIn('2', show_info['blobs'])
        self.assertIn('size', show_info['blobs']['2'])
        self.assertIsInstance(show_info['blobs']['2']['size'], int)
        self.assertGreater(show_info['blobs']['2']['size'], 100000)

        self.assertIn('instances', show_info['blobs']['2'])
        self.assertEqual(0, len(show_info['blobs']['2']['instances']))
