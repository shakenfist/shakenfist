import json
import random
import time

from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


class TestImages(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'images'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def test_cache_image(self):
        url = ('https://sfcbr.shakenfist.com/gw-basic/gwbasic.qcow2')

        img = self.system_client.cache_artifact(url)

        # Get all artifacts once to make sure we get added to the list
        image_urls = []
        for image in self.system_client.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls', content.text_content(json.dumps(
            image_urls, indent=4, sort_keys=True)))
        self.assertIn(url, image_urls)

        # And then just lookup the single artifact
        start_time = time.time()
        while time.time() - start_time < 7 * 60:
            img = self.system_client.get_artifact(img['uuid'])
            if img['state'] == 'created':
                return
            time.sleep(5)

        self.addDetail('img', content.text_content(json.dumps(
            img, indent=4, sort_keys=True)))
        self.fail('Image was not downloaded after seven minutes: %s'
                  % img['uuid'])

    def test_cache_invalid_image(self):
        url = ('http://nosuch.shakenfist.com/centos/6/images/'
               'CentOS-6-x86_64-GenericCloud-1604.qcow2.xz')
        img = self.system_client.cache_artifact(url)

        start_time = time.time()
        while time.time() - start_time < 7 * 60:
            img = self.system_client.get_artifact(img['uuid'])
            if img['state'] == 'error':
                # The reason for the failure must be recoverable from the
                # artifact itself, not just from its event log (issue 3899).
                # The message is written immediately after the state, so
                # keep polling briefly if it has not appeared yet.
                if img.get('error_message'):
                    return
            time.sleep(5)

        self.addDetail('img', content.text_content(json.dumps(
            img, indent=4, sort_keys=True)))
        self.fail('Image was not placed into an error state with an error '
                  'message after seven minutes: %s' % img['uuid'])

    def test_instance_invalid_image(self):
        # Start our test instance
        inst = self.create_instance(
            'nosuch', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                },
            ],
            [
                {
                    'size': 8,
                    'base': 'https://nosuch.shakenfist.com/foo',
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))
        self.assertRaises(base.StartException,
                          self._await_instance_ready, inst['uuid'])
        i = self.test_client.get_instance(inst['uuid'])
        self.addDetail('i', content.text_content(json.dumps(
            i, indent=4, sort_keys=True)))
        self.assertEqual('error', i['state'])

    def test_resize_image_too_small(self):
        inst = self.create_instance(
            'resizetoosmall', 2, 2048,
            [],
            [
                {
                    'size': 1,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst['uuid'])

        while inst['state'] in ['initial', 'preflight', 'creating']:
            time.sleep(1)
            inst = self.test_client.get_instance(inst['uuid'])

        self.addDetail('inst_final', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))
        self.assertTrue(inst['state'] in ['creating-error', 'error'])

    def test_artifact_ref_count_label(self):
        # Use a URL not used by other tests in order to control the ref count
        url = ('https://sfcbr.shakenfist.com/gw-basic-again.qcow2')

        img = self.test_client.cache_artifact(url)

        # Get all artifacts once to make sure we get added to the list
        image_urls = []
        for image in self.test_client.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls', content.text_content(json.dumps(
            image_urls, indent=4, sort_keys=True)))
        self.assertIn(url, image_urls)

        # Ensure the artifact is ready
        results = self._await_artifacts_ready([img['uuid']])
        img = results[0]

        self.addDetail('img', content.text_content(json.dumps(
            img, indent=4, sort_keys=True)))
        self.assertIn('blobs', img)
        self.assertEqual(1, len(img['blobs']))
        self.assertIn(1, img['blobs'])
        self.assertIn('reference_count', img['blobs'][1])
        self.assertEqual(1, img['blobs'][1]['reference_count'])
        # A single version artifact is inside its maximum, and the one
        # version it has is the one a new instance would be given.
        self.assertEqual('current', img['blobs'][1]['retention'])

        self.assertIn('blob_uuid', img)
        blob_uuid = img['blob_uuid']

        # Create a label artifact pointing at the blob
        label_name1 = 'test_label_01'
        lbl = self.test_client.update_label(label_name1, blob_uuid)
        self.addDetail('lbl', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertIn('blobs', lbl)
        self.assertEqual(1, len(lbl['blobs']))
        self.assertIn(1, lbl['blobs'])
        self.assertIn('reference_count', lbl['blobs'][1])
        self.assertEqual(2, lbl['blobs'][1]['reference_count'])

        # Create second label also pointing at the blob
        label_name2 = 'test_label_02'
        lbl2 = self.test_client.update_label(label_name2, blob_uuid)
        self.addDetail('lbl2', content.text_content(json.dumps(
            lbl2, indent=4, sort_keys=True)))
        self.assertIn('blobs', lbl2)
        self.assertEqual(3, lbl2['blobs'][1]['reference_count'])

        # Delete the first label
        self.assertIn('uuid', lbl)
        self.test_client.delete_artifact(lbl['uuid'])
        lbl_del = self.test_client.get_artifact(img['uuid'])
        self.addDetail('lbl_del_first', content.text_content(json.dumps(
            lbl_del, indent=4, sort_keys=True)))
        self.assertEqual(2, lbl_del['blobs'][1]['reference_count'])

        # Delete the second label
        self.assertIn('uuid', lbl2)
        self.test_client.delete_artifact(lbl2['uuid'])
        lbl_del = self.test_client.get_artifact(img['uuid'])
        self.addDetail('lbl_del_second', content.text_content(json.dumps(
            lbl_del, indent=4, sort_keys=True)))
        self.assertEqual(1, lbl_del['blobs'][1]['reference_count'])

        # Delete image artifact
        self.test_client.delete_artifact(img['uuid'])

        # Check reference count is now zero
        img_del = self.test_client.get_artifact(img['uuid'])
        self.addDetail('img_del', content.text_content(json.dumps(
            img_del, indent=4, sort_keys=True)))
        self.assertEqual(0, img_del['blobs'][1]['reference_count'])
        self.assertEqual('deleted', img_del['state'])

        # Delete image artifact again (this is idempotent)
        self.test_client.delete_artifact(img['uuid'])
        img_del = self.test_client.get_artifact(img['uuid'])
        self.addDetail('img_del_idempotent', content.text_content(json.dumps(
            img_del, indent=4, sort_keys=True)))
        self.assertEqual(0, img_del['blobs'][1]['reference_count'])

    def test_artifact_ignores_duplicate_blobs(self):
        url = ('https://sfcbr.shakenfist.com/gw-basic/gwbasic.qcow2')

        img = self.system_client.cache_artifact(url)
        results = self._await_artifacts_ready([img['uuid']])
        self.addDetail('results', content.text_content(json.dumps(
            results, indent=4, sort_keys=True)))
        self.assertEqual('created', results[0].get('state'))

        self.assertIn('blob_uuid', results[0])
        blob_uuid = results[0]['blob_uuid']

        # Create a label artifact pointing at the blob and try to use the
        # same blob twice.
        label_name = 'test_duplicate_blobs'
        lbl = self.test_client.update_label(label_name, blob_uuid)
        lbl = self.test_client.update_label(label_name, blob_uuid)
        self.addDetail('lbl', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertEqual(1, len(lbl.get('blobs')))

    def test_artifact_max_versions(self):
        def _fetch_to_blob():
            img = self.system_client.cache_artifact(
                'https://sfcbr.shakenfist.com/cgi-bin/uuid.cgi?uniq=%06d'
                % random.randint(-999999, 999999))
            results = self._await_artifacts_ready([img['uuid']])
            self.addDetail('fetch_results', content.text_content(json.dumps(
                results, indent=4, sort_keys=True)))
            self.assertEqual('created', results[0].get('state'))
            self.assertIn('blob_uuid', results[0])
            return results[0]['blob_uuid']

        # Create a label artifact pointing at the blob
        label_name = 'test_label_max_versions'
        lbl = self.test_client.update_label(label_name, _fetch_to_blob())
        self.addDetail('lbl_initial', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertIsNot(
            0, lbl.get('max_versions'),
            'Artifact uuid %s should have a version' % lbl['uuid'])

        expected_versions = lbl.get('max_versions')
        for i in range(expected_versions - 1):
            lbl = self.test_client.update_label(label_name, _fetch_to_blob())
            self.addDetail('lbl_iter_%d' % i, content.text_content(json.dumps(
                lbl, indent=4, sort_keys=True)))
            self.assertEqual(
                i + 2, len(lbl.get('blobs')),
                'Artifact uuid %s should have %d versions' % (lbl['uuid'], i + 2))

        self.addDetail('lbl_after_loop', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertEqual(expected_versions, len(lbl.get('blobs')))
        for i in range(expected_versions):
            self.assertIn(
                i + 1, lbl['blobs'],
                'Artifact uuid %s is missing blob %d' % (lbl['uuid'], i + 1))

        # Check that the blob count remains static
        lbl = self.test_client.update_label(label_name, _fetch_to_blob())
        self.addDetail('lbl_static_check1', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertEqual(expected_versions, len(lbl.get('blobs')))
        for i in range(expected_versions):
            self.assertIn(i + 2, lbl['blobs'])
        self.assertNotIn(1, lbl['blobs'])

        # Again, check that the blob count remains static
        lbl = self.test_client.update_label(label_name, _fetch_to_blob())
        self.addDetail('lbl_static_check2', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertEqual(expected_versions, len(lbl.get('blobs')))
        for i in range(expected_versions):
            self.assertIn(i + 3, lbl['blobs'])
        self.assertNotIn(1, lbl['blobs'])
        self.assertNotIn(2, lbl['blobs'])

        # Delete a version in middle of the list
        if expected_versions > 2:
            self.test_client.delete_artifact_version(lbl['uuid'], '4')

            img = self.system_client.get_artifact(lbl['uuid'])
            self.addDetail('img_after_delete', content.text_content(json.dumps(
                img, indent=4, sort_keys=True)))
            self.assertEqual(expected_versions-1, len(img['blobs']))

            # Add extra version
            lbl = self.test_client.update_label(label_name, _fetch_to_blob())
            self.addDetail('lbl_final', content.text_content(json.dumps(
                lbl, indent=4, sort_keys=True)))
            self.assertEqual(expected_versions, len(lbl.get('blobs')))
            self.assertIn(3, lbl['blobs'])


class TestCirrosFetchTransport(base.BaseNamespacedTestCase):
    """The cirros shortcut is fetched over TLS (issue 4970).

    Asserted against a real fetch rather than only against the
    configuration default, because what matters is the URL the fetch
    actually used: the shortcut is expanded on the hypervisor from
    three configuration options, and the published digest the fetch is
    checked against comes from the same place by the same route, so it
    cannot tell a substituted image from the real one. Only the
    transport can.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'cirrostransport'
        super().__init__(*args, **kwargs)

    def test_the_cirros_shortcut_fetches_over_https(self):
        img = self.test_client.cache_artifact('cirros')
        self.assertEqual('cirros', img['source_url'])

        # The fetch event names the expanded URL, and is written before
        # the bytes move, so this does not wait for the whole image.
        urls = []
        start_time = time.time()
        while time.time() - start_time < 7 * 60:
            for event in self.system_client.get_artifact_events(img['uuid']):
                if 'HTTP fetch' not in str(event['message']):
                    continue
                url = (event.get('extra') or {}).get('url')
                if url:
                    urls.append(url)

            if urls:
                break
            time.sleep(5)

        self.addDetail('fetch_urls', content.text_content(json.dumps(
            urls, indent=4, sort_keys=True)))
        self.assertNotEqual(
            [], urls,
            'The cirros artifact recorded no HTTP fetch within seven '
            'minutes: %s' % img['uuid'])
        for url in urls:
            self.assertTrue(
                url.startswith('https://'),
                'The cirros image was fetched over plaintext HTTP: %s' % url)


class TestSharedImages(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'sharedimages'
        super().__init__(*args, **kwargs)

    def test_sharing(self):
        url = ('https://sfcbr.shakenfist.com/gw-basic-shared.qcow2')

        # Cache a non-shared version of the image
        art = self.system_client.cache_artifact(url)

        image_urls = []
        for image in self.test_client.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls_non_shared', content.text_content(json.dumps(
            image_urls, indent=4, sort_keys=True)))
        self.assertNotIn(url, image_urls)

        # The listing filter and the by-uuid fetch are separate guards,
        # so the second is checked as well as the first. A uuid is not
        # a secret -- it turns up in logs, in error messages, and in
        # any API response that mentions the object -- and knowing one
        # must not be a way around the listing.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client.get_artifact, art['uuid'])

        # Cache a shared version of the image
        shared = self.system_client.cache_artifact(url, shared=True)

        image_urls = []
        for image in self.test_client.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls_shared', content.text_content(json.dumps(
            image_urls, indent=4, sort_keys=True)))
        self.assertIn(url, image_urls)

        # ... and now the fetch works, which is the point of sharing:
        # a tenant that can see an image in the list has to be able to
        # go and read it.
        fetched = self.test_client.get_artifact(shared['uuid'])
        self.addDetail('shared_fetch', content.text_content(json.dumps(
            fetched, indent=4, sort_keys=True)))
        self.assertEqual(url, fetched['source_url'])

        # And by name, which is what a caller who has just read the
        # listing actually has to hand. An artifact cached from a URL
        # takes its name from the last path element.
        by_name = self.test_client.get_artifact(url.split('/')[-1])
        self.assertEqual(shared['uuid'], by_name['uuid'])

        # Sharing publishes an artifact for reading. It is not a
        # transfer of ownership, so the write paths stay closed.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client.delete_artifact, shared['uuid'])

        # Try to cache a shared version when not admin
        self.assertRaises(
            apiclient.UnauthorizedException,
            self.test_client.cache_artifact, url, shared=True)


class TestTrusts(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'trusts'
        super().__init__(*args, **kwargs)

    def test_trusts(self):
        url = ('https://sfcbr.shakenfist.com/gw-basic-trust.qcow2')

        self.test_client_one = self._make_namespace(
            self.namespace + '-1', self.namespace_key)
        self.test_client_two = self._make_namespace(
            self.namespace + '-2', self.namespace_key)

        # Cache a non-shared version of the image in the first namespace
        art = self.test_client_one.cache_artifact(url)

        image_urls = []
        for image in self.test_client_two.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls_before_trust', content.text_content(
            json.dumps(image_urls, indent=4, sort_keys=True)))
        self.assertNotIn(url, image_urls)

        # The by-uuid fetch is checked alongside the listing at every
        # step, because it is guarded separately and the two have
        # disagreed before.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client_two.get_artifact, art['uuid'])

        # Add a trust
        self.test_client_one.add_namespace_trust(
            self.namespace + '-1', self.namespace + '-2')

        image_urls = []
        for image in self.test_client_two.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls_after_trust', content.text_content(
            json.dumps(image_urls, indent=4, sort_keys=True)))
        self.assertIn(url, image_urls)

        fetched = self.test_client_two.get_artifact(art['uuid'])
        self.assertEqual(url, fetched['source_url'])

        by_name = self.test_client_two.get_artifact(url.split('/')[-1])
        self.assertEqual(art['uuid'], by_name['uuid'])

        # A trust grants visibility and nothing else. Namespace two can
        # see the artifact and cannot destroy it, by uuid or by name.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client_two.delete_artifact, art['uuid'])
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client_two.delete_artifact, url.split('/')[-1])
        self.assertEqual(
            url, self.test_client_two.get_artifact(art['uuid'])['source_url'])

        # Remove trust
        self.test_client_one.remove_namespace_trust(
            self.namespace + '-1', self.namespace + '-2')

        image_urls = []
        for image in self.test_client_two.get_artifacts():
            image_urls.append(image['source_url'])
        self.addDetail('image_urls_after_remove', content.text_content(
            json.dumps(image_urls, indent=4, sort_keys=True)))
        self.assertNotIn(url, image_urls)

        # Revoking a trust closes the fetch path too, and not just the
        # listing. This is the assertion that a cached authorisation
        # decision, or a guard reading a stale trust list, would fail.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client_two.get_artifact, art['uuid'])
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.test_client_two.get_artifact, url.split('/')[-1])

        self.system_client.delete_namespace(self.namespace + '-1')
        self.system_client.delete_namespace(self.namespace + '-2')


class TestLabelWriteTargets(base.BaseNamespacedTestCase):
    """Which namespace's label a POST /label is allowed to land on.

    A label may be named as `<namespace>/<label>`, and until v0.8
    nothing checked the namespace in it: any authenticated caller could
    make its blob the newest version of anybody's label, and since
    add_index ends in delete_old_versions the versions underneath went
    too. Updating one now takes the owning namespace or system.

    Creating is still additive and a trust is still enough for it. That
    split is the whole design and neither half proves the other, so
    both are asserted here, against a real cluster and real keys.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'labelwrites'
        super().__init__(*args, **kwargs)

    def _blob(self):
        """A blob to hang a label off, via a URL nothing else uses."""
        img = self.system_client.cache_artifact(
            'https://sfcbr.shakenfist.com/cgi-bin/uuid.cgi?uniq=%06d'
            % random.randint(-999999, 999999))
        results = self._await_artifacts_ready([img['uuid']])
        self.assertEqual('created', results[0].get('state'))
        return results[0]['blob_uuid']

    def test_label_write_targets(self):
        one = self.namespace + '-1'
        two = self.namespace + '-2'
        client_one = self._make_namespace(one, self.namespace_key)
        client_two = self._make_namespace(two, self.namespace_key)

        blob = self._blob()

        # One owns a label. The control: the owner reaches the write.
        lbl = client_one.update_label('%s/thing' % one, blob)
        self.addDetail('label', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertEqual(one, lbl['namespace'])

        # A stranger cannot replace it. 404 rather than 403, matching
        # every other artifact route: a caller who may not touch an
        # object should not learn that it exists.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            client_two.update_label, '%s/thing' % one, blob)

        # Nor can somebody one trusts. This is the case which makes the
        # change more than theoretical -- a trust is set up on purpose,
        # expecting it to grant sight, and replacing what a label points
        # at is not a smaller version of being able to see it.
        client_one.add_namespace_trust(one, two)
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            client_two.update_label, '%s/thing' % one, blob)

        # But the trust does let two seed a label one does not have,
        # which is the creating-is-a-gift half of the same rule.
        created = client_two.update_label('%s/brandnew' % one, blob)
        self.assertEqual(one, created['namespace'])

        # And system can still fix a tenant's label, or it is not an
        # administrative namespace.
        fixed = self.system_client.update_label('%s/thing' % one, blob)
        self.assertEqual(one, fixed['namespace'])

        # A bare name still means one of your own, unchanged.
        mine = client_two.update_label('ownlabel', blob)
        self.assertEqual(two, mine['namespace'])

        self.system_client.delete_namespace(one)
        self.system_client.delete_namespace(two)


class TestInstanceLabelNamespace(base.BaseNamespacedTestCase):
    """Which namespace's label a `label:` on instance create means.

    POST /instances takes a namespace which need not be the caller's
    own, and a diskspec's `base` accepts a `label:<name>` shorthand.
    Until v0.8 the two disagreed: the URL was built from the caller's
    namespace and then resolved scoped to the target's, so system
    creating an instance in a tenant namespace looked for
    `sf://label/system/<name>` inside the tenant and found nothing,
    answering 404 for a label the tenant owned (issue 4830).

    The shorthand means a label in the namespace the instance is being
    created in. Both halves of that are asserted here, and the first is
    asserted on the blob that was resolved rather than on the status
    code: with a label of the same name in each namespace, a create
    which answered 200 against the wrong one would satisfy every
    status assertion and boot the administrator's image.

    The instance is never booted. Its base is a sixteen-byte blob
    standing in for an image, which is enough to answer which artifact
    the handler reached and not enough to be a disk, so it is deleted
    as soon as its disk spec has been read.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'labelinstns'
        super().__init__(*args, **kwargs)

    def _blob(self):
        """A blob to hang a label off, via a URL nothing else uses."""
        img = self.system_client.cache_artifact(
            'https://sfcbr.shakenfist.com/cgi-bin/uuid.cgi?uniq=%06d'
            % random.randint(-999999, 999999))
        results = self._await_artifacts_ready([img['uuid']])
        self.assertEqual('created', results[0].get('state'))
        return results[0]['blob_uuid']

    def _safe_delete_artifact(self, artifact_uuid):
        try:
            self.system_client.delete_artifact(artifact_uuid)
        except apiclient.ResourceNotFoundException:
            pass

    def _safe_delete_instance(self, instance_uuid):
        try:
            self.system_client.delete_instance(instance_uuid)
        except apiclient.ResourceNotFoundException:
            pass

    def test_label_shorthand_means_the_target_namespace(self):
        # The label names are prefixed with this test's own namespace
        # because one of them lives in `system`, which is shared with
        # every other test in the run.
        name = '%s-thing' % self.namespace
        ours = self._blob()
        theirs = self._blob()

        # The same bare name in each namespace, pointing at different
        # blobs. A bare name on the write path means one of your own,
        # so these two calls are all it takes to build the collision.
        lbl = self.test_client.update_label(name, ours)
        self.addDetail('label', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        self.assertEqual(self.namespace, lbl['namespace'])

        decoy = self.system_client.update_label(name, theirs)
        self.addCleanup(self._safe_delete_artifact, decoy['uuid'])
        self.assertEqual('system', decoy['namespace'])

        # 128MB because this instance is never booted and the
        # scheduler's ledger is the scarce thing in CI.
        inst = self.create_instance(
            'labelinstns', 1, 128, None,
            [
                {
                    'size': 8,
                    'base': 'label:%s' % name,
                    'type': 'disk'
                }
            ], None, None, client=self.system_client,
            namespace=self.namespace)
        self.addCleanup(self._safe_delete_instance, inst['uuid'])
        self.addDetail('instance', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))

        self.assertEqual(self.namespace, inst['namespace'])
        self.assertEqual(ours, inst['disk_spec'][0].get('blob_uuid'))
        self.system_client.delete_instance(inst['uuid'])

        # And the other half of the decision: a label only the caller
        # has is not what the shorthand means, so this is a 404 even
        # though `system` owns a label by that name and can see it
        # perfectly well from its own namespace.
        sysonly = '%s-sysonly' % self.namespace
        only = self.system_client.update_label(sysonly, theirs)
        self.addCleanup(self._safe_delete_artifact, only['uuid'])

        self.assertRaises(
            apiclient.ResourceNotFoundException,
            # raw-create: asserts the 404 a label the target namespace
            # does not have gets, which no amount of waiting for
            # capacity turns into a success.
            self.system_client.create_instance,
            'labelinstns-sysonly', 1, 128, None,
            [
                {
                    'size': 8,
                    'base': 'label:%s' % sysonly,
                    'type': 'disk'
                }
            ], None, None, namespace=self.namespace)


class TestTypoedLabel(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'sharedimages'
        super().__init__(*args, **kwargs)

    def test_typo_is_error(self):
        self.assertRaises(apiclient.ResourceNotFoundException,
                          # raw-create: asserts the 404 a label which does not exist gets,
                          # which no amount of waiting for capacity turns into a success.
                          self.test_client.create_instance,
                          'typoedlabel', 1, 1024, None,
                          [
                              {
                                  'size': 20,
                                  'base': 'label:doesnotexist',
                                  'type': 'disk'
                              }
                          ],
                          None, None)


class TestArtifactLookupByName(base.BaseNamespacedTestCase):
    """Functional tests for Artifact.from_db_by_ref name-based lookup.

    These tests verify name lookups now that they run as one indexed SQL
    query filtering on state, namespace and name together; see "SQL
    Filter Pushdown" in docs/operator_guide/database.md.

    A) Same-name-different-namespace: each namespace resolves its own artifact.
    B) System-namespace cross-visibility: the system client sees at least one
       of the two artifacts when querying by the shared name.
    C) Same-name-same-namespace: skipped because the REST creation path
       de-duplicates on source_url (which embeds the namespace and name), so
       two live artifacts with the identical (namespace, name) pair cannot be
       created via the REST API, so the MultipleObjects branch of
       Artifact.from_db_by_ref is unreachable from here.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'artlookup'
        super().__init__(*args, **kwargs)

    def _upload_tiny_artifact(self, client, artifact_name):
        """Upload a 16-byte placeholder blob and convert it to a named artifact.

        Returns the artifact dict returned by the server.
        """
        # Create the upload slot
        up = client.create_upload()
        upload_uuid = up['uuid']
        self.addDetail(
            'upload_uuid_%s' % artifact_name,
            content.text_content(upload_uuid))

        # Send a tiny placeholder payload (16 null bytes)
        client.send_upload(upload_uuid, b'\x00' * 16)

        # Convert the upload to a named artifact
        art = client.upload_artifact(artifact_name, upload_uuid)
        self.addDetail(
            'artifact_%s' % artifact_name,
            content.text_content(json.dumps(art, indent=4, sort_keys=True)))
        return art

    def test_same_name_different_namespace(self):
        """Part A: two namespaces each own an artifact called 'shared-name'.

        get_artifact('shared-name') from each namespace's client must return
        the artifact that belongs to *that* namespace (verified by UUID).
        """
        artifact_name = 'shared-name'

        # Create a second namespace alongside the one provided by the base class
        ns_b_name = self.namespace + '-b'
        ns_b_key = self._uniquifier()
        client_b = self._make_namespace(ns_b_name, ns_b_key)

        try:
            # Upload the same-named artifact in namespace A (self.namespace)
            art_a = self._upload_tiny_artifact(self.test_client, artifact_name)
            self.addDetail(
                'art_a_uuid', content.text_content(art_a['uuid']))

            # Upload the same-named artifact in namespace B
            art_b = self._upload_tiny_artifact(client_b, artifact_name)
            self.addDetail(
                'art_b_uuid', content.text_content(art_b['uuid']))

            # The two artifacts must be distinct objects
            self.assertNotEqual(
                art_a['uuid'], art_b['uuid'],
                'Expected different UUIDs for same name in different namespaces')

            # Part A: each namespace client resolves its own artifact by name
            resolved_a = self.test_client.get_artifact(artifact_name)
            self.addDetail(
                'resolved_a', content.text_content(
                    json.dumps(resolved_a, indent=4, sort_keys=True)))
            self.assertEqual(
                art_a['uuid'], resolved_a['uuid'],
                'Namespace A client should resolve to its own artifact')

            resolved_b = client_b.get_artifact(artifact_name)
            self.addDetail(
                'resolved_b', content.text_content(
                    json.dumps(resolved_b, indent=4, sort_keys=True)))
            self.assertEqual(
                art_b['uuid'], resolved_b['uuid'],
                'Namespace B client should resolve to its own artifact')

            # Part B: system-namespace cross-visibility.
            #
            # When the system client queries by name both artifacts match
            # (namespace='system' means no namespace filter). The current
            # from_db_by_ref raises MultipleObjects in that situation;
            # external_api/artifact.py:arg_is_artifact_ref wraps that as a
            # 400 RequestMalformedException. We assert the no-404 outcome:
            # either a 400 (ambiguous) or a 200 (first match silently
            # returned) are acceptable here. A 404 would be a regression.
            try:
                resolved_sys = self.system_client.get_artifact(artifact_name)
                # If we reach here the API returned one result silently.
                # Assert it is one of the two known UUIDs.
                self.addDetail(
                    'resolved_sys', content.text_content(
                        json.dumps(resolved_sys, indent=4, sort_keys=True)))
                self.assertIn(
                    resolved_sys['uuid'],
                    {art_a['uuid'], art_b['uuid']},
                    'System client resolved an unexpected artifact UUID')
            except apiclient.RequestMalformedException:
                # This is the expected path: the API surfaces
                # MultipleObjects as a 400 when the system client sees both.
                pass

        finally:
            # Clean up namespace B (namespace A is cleaned up by tearDown)
            try:
                self.system_client.delete_namespace(ns_b_name)
            except apiclient.ResourceNotFoundException:
                pass

    def test_artifact_system_creds_namespace_scoped(self):
        """System creds + explicit `namespace=` scope strictly (artifacts).

        Companion to the instance/network versions in test_object_names.
        Regression test for the bug where a system caller passing
        ``namespace=A`` could receive a same-named artifact from
        namespace B. The fix lives in `arg_is_artifact_ref`.

        The Python client `get_artifact` helper does not accept
        ``namespace=`` (the artifact endpoint historically had no
        scoped form), so this test drives the body parameter via
        ``_request_url`` directly.
        """
        artifact_name = 'shared-name'

        ns_b_name = self.namespace + '-b'
        ns_b_key = self._uniquifier()
        client_b = self._make_namespace(ns_b_name, ns_b_key)

        try:
            art_a = self._upload_tiny_artifact(
                self.test_client, artifact_name)
            art_b = self._upload_tiny_artifact(client_b, artifact_name)
            self.assertNotEqual(art_a['uuid'], art_b['uuid'])

            # System creds, explicit namespace=A → must be A's UUID.
            scoped_a = self.system_client._request_url(
                'GET', '/artifacts/' + artifact_name,
                data={'namespace': self.namespace}).json()
            self.addDetail(
                'scoped_a', content.text_content(
                    json.dumps(scoped_a, indent=4, sort_keys=True)))
            self.assertEqual(
                art_a['uuid'], scoped_a['uuid'],
                'System client with namespace=A should resolve A, not B')

            # System creds, explicit namespace=B → must be B's UUID.
            scoped_b = self.system_client._request_url(
                'GET', '/artifacts/' + artifact_name,
                data={'namespace': ns_b_name}).json()
            self.addDetail(
                'scoped_b', content.text_content(
                    json.dumps(scoped_b, indent=4, sort_keys=True)))
            self.assertEqual(
                art_b['uuid'], scoped_b['uuid'],
                'System client with namespace=B should resolve B, not A')

            # Tenant A attempting to query namespace B by name must fail.
            self.assertRaises(
                apiclient.ResourceNotFoundException,
                self.test_client._request_url,
                'GET', '/artifacts/' + artifact_name,
                data={'namespace': ns_b_name})
        finally:
            try:
                self.system_client.delete_namespace(ns_b_name)
            except apiclient.ResourceNotFoundException:
                pass


class TestBulkArtifactDelete(base.BaseNamespacedTestCase):
    """Functional test for the bulk DELETE /artifacts endpoint.

    The delete-all-artifacts-in-a-namespace form used to perform the
    deletions and then 500 while serializing its own response, because
    the uuid list it returned contained raw uuid.UUID objects (issue
    3657). This exercises the documented 200 response: a list of the
    artifact uuids that were deleted.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'bulkartdel'
        super().__init__(*args, **kwargs)

    def _upload_tiny_artifact(self, artifact_name):
        up = self.test_client.create_upload()
        self.test_client.send_upload(up['uuid'], b'\x00' * 16)
        art = self.test_client.upload_artifact(artifact_name, up['uuid'])
        self.addDetail(
            'artifact_%s' % artifact_name,
            content.text_content(json.dumps(art, indent=4, sort_keys=True)))
        return art

    def test_bulk_delete_returns_deleted_uuids(self):
        created = {
            self._upload_tiny_artifact('bulk-delete-1')['uuid'],
            self._upload_tiny_artifact('bulk-delete-2')['uuid']
        }

        deleted = self.test_client.delete_all_artifacts(self.namespace)
        self.addDetail(
            'deleted', content.text_content(json.dumps(
                deleted, indent=4, sort_keys=True)))

        self.assertEqual(created, set(deleted))
        for artifact_uuid in created:
            self.assertEqual(
                'deleted',
                self.system_client.get_artifact(artifact_uuid)['state'])


class TestArtifactVersionInUse(base.BaseNamespacedTestCase):
    """Retention does not evict the version an instance is booting from.

    An instance's disk is a copy on write layer over its image's blob,
    so deleting that blob leaves the instance unable to ever start
    again -- invisibly, because a running qemu holds the deleted file
    open and keeps serving reads from it. Version retention used to
    evict the oldest versions without asking what was using them, which
    for an image refreshed daily meant every long lived instance built
    from it became unbootable within max_versions days (issue 5352).

    Asserted on the artifact's version list rather than on the blob,
    because the version list is the decision: the blob survives an
    eviction of its index only while something else still references it.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'artifactinuse'
        super().__init__(*args, **kwargs)

    def _throwaway_blob(self):
        """A blob to hang a label version off, via a URL nothing else uses."""
        img = self.system_client.cache_artifact(
            'https://sfcbr.shakenfist.com/cgi-bin/uuid.cgi?uniq=%06d'
            % random.randint(-999999, 999999))
        results = self._await_artifacts_ready([img['uuid']])
        self.assertEqual('created', results[0].get('state'))
        return results[0]['blob_uuid']

    def _ci_image_blob(self):
        """The blob behind the cluster CI base image.

        A real image, because the instance below has to reach the
        created state for its disks to name a blob at all, and a
        sixteen byte stand in will not boot.
        """
        for a in self.system_client.get_artifacts():
            if a['source_url'] == base.CLUSTER_CI_IMAGE:
                return a['blob_uuid']
        self.fail('Cluster CI base image %s is not in the artifact list'
                  % base.CLUSTER_CI_IMAGE)

    def _safe_delete_artifact(self, artifact_uuid):
        try:
            self.system_client.delete_artifact(artifact_uuid)
        except apiclient.ResourceNotFoundException:
            pass

    def _safe_delete_instance(self, instance_uuid):
        try:
            self.system_client.delete_instance(instance_uuid)
        except apiclient.ResourceNotFoundException:
            pass

    def test_a_version_in_use_outlives_the_retention_window(self):
        label_name = '%s-pinned' % self.namespace
        lbl = self.test_client.update_label(
            label_name, self._ci_image_blob())
        self.addCleanup(self._safe_delete_artifact, lbl['uuid'])
        maximum = lbl['max_versions']
        self.assertGreater(maximum, 1)

        inst = self.create_instance(
            'artifactinuse', 1, 1024, None,
            [
                {
                    'size': 8,
                    'base': 'label:%s' % label_name,
                    'type': 'disk'
                }
            ], None, None)
        self.addCleanup(self._safe_delete_instance, inst['uuid'])
        self._await_instance_create(inst['uuid'])

        # Enough new versions to push version 1 out of the window.
        for i in range(maximum):
            lbl = self.test_client.update_label(
                label_name, self._throwaway_blob())
            self.addDetail('lbl_iter_%d' % i, content.text_content(json.dumps(
                lbl, indent=4, sort_keys=True)))

        self.assertEqual(
            maximum + 1, len(lbl['blobs']),
            'Artifact %s should be holding one version above its maximum'
            % lbl['uuid'])
        self.assertIn(
            1, lbl['blobs'],
            'Artifact %s evicted the version its instance boots from'
            % lbl['uuid'])

        # The view says why it is above its maximum, and names the
        # instance which put it there. Without this the only record of
        # the decision is an audit event the periodic pass does not
        # write, next to a reference_count of zero which reads as the
        # opposite of the truth (issue 5379).
        self.assertEqual(
            'in_use', lbl['blobs'][1].get('retention'),
            'Artifact %s does not say why it holds a surplus version'
            % lbl['uuid'])
        self.assertIn(
            inst['uuid'], lbl['blobs'][1].get('retained_by', []),
            'Artifact %s does not name the instance pinning version 1'
            % lbl['uuid'])
        self.assertEqual(
            'current', lbl['blobs'][max(lbl['blobs'])].get('retention'),
            'Artifact %s does not name its current version' % lbl['uuid'])

        # Once the instance is gone it no longer pins version 1. Nothing
        # else is promised: version 1 is the cluster CI base image, which
        # every concurrently running test boots from, so retention may
        # rightly keep it for them. Only the throwaway versions are this
        # test's alone to count.
        self.test_client.delete_instance(inst['uuid'])
        self._await_instance_deleted(inst['uuid'])

        retentions_before = len(self._retention_events(lbl['uuid']))
        lbl = self.test_client.update_label(
            label_name, self._throwaway_blob())
        self.addDetail('lbl_after_delete', content.text_content(json.dumps(
            lbl, indent=4, sort_keys=True)))
        # Versions 1 to maximum + 2 now exist, and the window is the newest
        # maximum of them.
        versions = sorted(int(i) for i in lbl['blobs'])
        self.assertEqual(
            list(range(3, maximum + 3)), [v for v in versions if v != 1],
            'Artifact %s kept a throwaway version beyond its maximum'
            % lbl['uuid'])
        if 1 not in versions:
            return

        holders = self._await_retention_holders(
            lbl['uuid'], retentions_before)
        self.assertNotIn(
            inst['uuid'], holders,
            'Artifact %s still counts deleted instance %s as using version 1'
            % (lbl['uuid'], inst['uuid']))

    def _retention_events(self, artifact_uuid):
        return [
            e for e in self.system_client.get_artifact_events(artifact_uuid)
            if 'retained artifact versions in use' in str(e['message'])]

    def _await_retention_holders(self, artifact_uuid, seen):
        """The instances the newest retention decision named for version 1.

        Waits for a retention event beyond the first `seen`, because event
        writes can land after the API call which caused them returns.
        """
        deadline = time.time() + 60
        while True:
            events = self._retention_events(artifact_uuid)
            if len(events) > seen or time.time() > deadline:
                break
            time.sleep(5)

        self.addDetail('retention_events', content.text_content(json.dumps(
            events, indent=4, sort_keys=True, default=str)))
        self.assertGreater(
            len(events), seen,
            'Artifact %s kept version 1 without recording why' % artifact_uuid)
        newest = max(events, key=lambda e: e['timestamp'])
        return (newest.get('extra') or {}).get('versions', {}).get('1', [])
