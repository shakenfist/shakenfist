import json
import time
from xml.etree import ElementTree

from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


# NOTE(mikal): yes, I know not all objects are represented here yet.
class TestEvents(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'events'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net_one = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net-one' % self.namespace,
            provide_dns=True)
        self._await_networks_ready([self.net_one['uuid']])

    # NOTE(mikal): needs ArtifactsUrlRefEndpoint implemented first
    # def test_artifact_events(self):
    #     a = self.test_client.get_artifact(base.CLUSTER_CI_IMAGE)
    #     self.assertNotEqual(0, len(self.test_client.get_artifact_events(a['uuid'])))

    def test_network_events(self):
        # Events are eventually consistent: emitting daemons (sf-api
        # gunicorn workers, sf-net, sf-queues) enqueue into a local
        # spool that the per-process drainer ships to sf-database in
        # ~100 ms batches. "Network is created" (which is what
        # _await_networks_ready returns on) does not imply "all
        # events for the network are queryable yet". Poll for a few
        # seconds so the assertion does not race the drainer.
        events = []
        deadline = time.time() + 30
        while time.time() < deadline:
            events = self.test_client.get_network_events(self.net_one['uuid'])
            if events:
                break
            time.sleep(1)
        self.addDetail('events', content.text_content(json.dumps(
            events, indent=4, sort_keys=True)))
        self.assertNotEqual(0, len(events))

    def test_instance_events(self):
        inst1 = self.create_instance(
            'test-instance-events', 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid']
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

        # Wait for the instance agent to report in
        self._await_instance_ready(inst1['uuid'])

        # The admission primitive emits an "instance placed" audit event
        # from Instance._admit_placement() on every successful
        # placement, carrying the node it landed on and what the
        # instance drew down. The node's own post-admit counters are on
        # that node's copy of the event instead, because they are
        # administrator-only (issue 5128). Poll for it rather than reading
        # once: events are eventually consistent (see the comment in
        # test_network_events), and _await_instance_ready() returning
        # does not imply the audit event has reached sf-database.
        events = []
        placed = []
        deadline = time.time() + 30
        while time.time() < deadline:
            events = self.test_client.get_instance_events(inst1['uuid'])
            placed = [e for e in events
                      if str(e.get('message', '')) == 'instance placed']
            if placed:
                break
            time.sleep(1)

        self.addDetail('events', content.text_content(json.dumps(
            events, indent=4, sort_keys=True)))
        self.assertNotEqual(0, len(events))
        # Tolerant of extra events, and of more than one placement: a
        # preflight redirect or a cleaner rewrite-to-local legitimately
        # places the same instance again.
        self.assertNotEqual(
            0, len(placed),
            'instance create emitted no "instance placed" audit event')

        # And the namespace's copy carries none of the node's own
        # figures. GET /instance/<ref>/events is gated on ownership
        # alone, so what is on this event is published to whoever asked
        # for the instance -- the node's committed counters and its
        # demand estimate are administrator-only and live on that node's
        # copy of the same event instead (issue 5128). Asserted against
        # a real cluster because the boundary is a property of the
        # deployed API surface rather than of a mocked event call.
        admin_only = ('node_used_cpus', 'node_used_memory_mb',
                      'node_used_disk_gb', 'node_expected_demand')
        for event in placed:
            extra = event.get('extra') or {}
            for key in admin_only:
                self.assertNotIn(
                    key, extra,
                    '"instance placed" publishes %s to the namespace which '
                    'owns the instance' % key)
            # Not merely empty: the instance's own drawdown is still
            # there, so a passing assertion above cannot be an event
            # which lost its payload altogether.
            self.assertIn('cpus', extra)
            self.assertIn('node', extra)

    def test_instance_domain_xml_event(self):
        """The XML libvirt was actually handed carries the silent attributes.

        Unit tests assert the template in this repository has
        freePageReporting on its memballoon and discard='unmap' on its
        writable disks. That is not the same claim as the hypervisor having
        rendered them: the template is an ansible file copied onto each node,
        so a deploy that ships a stale copy, or a node whose copy did not
        update, produces domains without them and nothing else notices --
        both attributes fail by silently wasting a host resource rather than
        by an instance failing to start. Instance._create_domain_xml() emits
        the XML it generated as a mutate event, which is the only view of
        that from outside the hypervisor.
        """
        inst = self.create_instance(
            'test-instance-domain-xml', 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)

        self.addDetail('inst', content.text_content(json.dumps(
            inst, indent=4, sort_keys=True)))
        self._await_instance_ready(inst['uuid'])

        xml = self._await_domain_xml(inst['uuid'])
        self.assertIn(
            "freePageReporting='on'", xml,
            'the domain XML this hypervisor generated has no free page '
            'reporting on its balloon, so the guest cannot hand freed '
            'memory back to the host (issue 3920). The most likely cause '
            'is a hypervisor running an older copy of libvirt.tmpl.')

        # Parse rather than string match: either form of the event can be
        # the newest (see _await_domain_xml), and libvirt rewrites attribute
        # order and quoting in its own. Writable disks must discard, and the
        # cdrom exclusion means the assertion is per device rather than over
        # the whole document. This instance has a root disk and a config
        # drive, both device='disk'.
        root = ElementTree.fromstring(xml)
        writable = [d for d in root.findall('./devices/disk')
                    if d.get('device') == 'disk']
        self.assertNotEqual(
            0, len(writable),
            'the domain XML this hypervisor generated has no writable disks')
        for disk in writable:
            driver = disk.find('./driver')
            self.assertIsNotNone(
                driver, 'a disk in the generated domain XML has no driver')
            self.assertEqual(
                'unmap', driver.get('discard'),
                'a writable disk in the domain XML this hypervisor generated '
                'does not pass guest discards through, so the guest can '
                'never give space back and its image grows to its full '
                'provisioned size (issue 5008). The most likely cause is a '
                'hypervisor running an older copy of libvirt.tmpl.')

    def test_blob_events_are_administrator_only(self):
        """A blob's events describe the cluster, so only admins read them.

        The stream carries "created transfer request", whose extra is the
        transfer row: the source and destination node fqdns, the
        requesting node's mesh IP and the port the transfer listened on.
        A blob's own view has published node identity to administrators
        alone since issue 3862, and this endpoint was the way around that
        (issue 5417). Asserted here rather than only in the unit suite
        because the refusal has to hold for the client a real caller uses,
        on a blob which genuinely exists.
        """
        blobs = self.system_client.get_blobs()
        self.assertNotEqual(
            0, len(blobs),
            'the cluster has no blobs, so the CI image was never fetched')
        blob_uuid = blobs[0]['uuid']

        # The administrator reads them. Without this the refusal below
        # could be a missing blob or a broken route rather than a refusal.
        events = self.system_client.get_blob_events(blob_uuid)
        self.addDetail('admin_events', content.text_content(json.dumps(
            events, indent=4, sort_keys=True)))

        # The tenant can still see the blob itself, which is the part of
        # the "possession of a UUID is enough" model that did not change --
        # and it is what makes the refusal below about the event stream
        # rather than about the blob.
        blob = self.test_client.get_blob(blob_uuid)
        self.addDetail('tenant_blob', content.text_content(json.dumps(
            blob, indent=4, sort_keys=True)))
        self.assertEqual(blob_uuid, blob['uuid'])
        self.assertNotIn(
            'locations', blob,
            'GET /blobs/<uuid> published node names to a tenant, which is '
            'the policy the events endpoint is now guarded to match')

        # The client raises a different exception class per status, and
        # this assertion is about the status, so the raise is unwound back
        # into one as test_console_keys.py does.
        try:
            self.test_client.get_blob_events(blob_uuid)
            status = 200
        except apiclient.APIException as e:
            status = e.status_code

        self.assertEqual(
            401, status,
            'namespace %s read the events of blob %s, which name the nodes '
            'its data has moved between' % (self.namespace, blob_uuid))
