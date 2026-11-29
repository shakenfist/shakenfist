import json

from testtools import content

from shakenfist_ci import base
from shakenfist_ci import sizing
from shakenfist_client import apiclient


class TestScheduleInputsFreshness(base.BaseNamespacedTestCase):
    """The schedule inputs event describes the metrics the decision used.

    Issue 4521: the event published the scheduler's cache age measured
    before the refresh that exceeding the cache timeout triggers, so a
    decision made on freshly loaded metrics read from the event log as
    placement on hour-old data -- 3415 seconds, in the triage that led
    to a retracted diagnosis. The bounds here are deliberately loose:
    they hold on any healthy cluster, and only an age from before the
    refresh can breach them.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'schedfresh'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def test_schedule_inputs_age_is_the_snapshot_used(self):
        inst = self.create_instance(
            'freshness', 1, 1024,
            [{'network_uuid': self.net['uuid']}],
            [{'size': 8, 'base': base.CLUSTER_CI_IMAGE, 'type': 'disk'}],
            None, None)
        self._await_instance_create(inst['uuid'])

        events = [
            e for e in self.system_client.get_instance_events(
                inst['uuid'], event_type='audit', limit=1000)
            if str(e.get('message', '')) == 'schedule inputs']
        self.addDetail(
            'schedule inputs events',
            content.text_content(json.dumps(
                events, indent=4, sort_keys=True, default=str)))
        self.assertTrue(events, 'no schedule inputs event was recorded')

        # Every scheduling pass for this instance -- the create pass and
        # any preflight re-run -- must describe the snapshot it used.
        for event in events:
            extra = event.get('extra') or {}
            self.assertIn('metrics_refreshed', extra)
            self.assertIn(extra['metrics_refreshed'], (True, False))

            # The snapshot's age after any refresh is bounded by the
            # cache timeout (5 seconds by default); 60 allows for slow
            # CI without readmitting the pre-refresh ages.
            self.assertLessEqual(
                extra['metrics_age_seconds'], 60,
                'metrics_age_seconds describes data from before the '
                'refresh, not the snapshot the decision used')

            # Rows older than 120 seconds are discarded at fetch rather
            # than offered, so the oldest row behind a decision is
            # bounded by that cutoff plus the cache timeout. None means
            # no node carried a usable row, which a successful placement
            # rules out.
            oldest = extra.get('oldest_node_metrics_age_seconds')
            self.assertIsNotNone(oldest)
            self.assertLessEqual(
                oldest, 300,
                'a node metrics row older than the fetch cutoff was '
                'offered to the decision')


class TestAffinity(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'affinity'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def _scheduler_events(self, instance_uuid):
        """The scheduler's audit trail for an instance, both halves.

        Read with event_type='audit' and the API's maximum limit rather
        than its default of 100. The rows come back newest first, and
        the scheduling events are the *oldest* an instance has -- behind
        all of its networking, image, boot and agent events -- so a
        default read returns the newest hundred and drops exactly the
        ones this test needs. Both arguments matter: 1000 is the
        endpoint's hard cap, so the audit filter is what keeps a busy
        create inside it rather than being tidiness.

        The arithmetic behind each stage -- the dropped maps, the
        affinity breakdown, the load detail and the selection weights --
        is not on the instance at all. It is recorded against the node
        which *made* the decision, because per-node capacity and load
        figures are administrator-only and an instance's events are
        readable by the namespace which owns it (issue 5128). Which node
        that was is not knowable from here, so every node's audit trail
        is read and the copies belonging to this instance are selected
        by the instance uuid each one carries in its extra. Both halves
        are returned as one list: a reader which wants the arithmetic
        asks for the half carrying extra.instance.
        """
        events = [
            e for e in self.system_client.get_instance_events(
                instance_uuid, event_type='audit', limit=1000)
            if str(e.get('message', '')).startswith('schedule')]

        for node in self.system_client.get_nodes():
            events.extend(
                e for e in self.system_client.get_node_events(
                    node['name'], event_type='audit', limit=1000)
                if str(e.get('message', '')).startswith('schedule')
                and (e.get('extra') or {}).get('instance') == instance_uuid)
        return events

    def _add_scheduler_detail(self, name, events):
        """Attach the scheduler's audit trail for an instance.

        The scheduler records its candidate set, each filter stage's
        dropped map and the full per-candidate affinity breakdown as
        audit events with an "extra" payload. base._log_events() renders
        only the message column, so the payload is attached here instead:
        without it a placement assertion failure dies with the ephemeral
        CI cluster and cannot be diagnosed afterwards.
        """
        self.addDetail(
            '%s scheduler events' % name,
            content.text_content(json.dumps(
                events, indent=4, sort_keys=True, default=str)))

    def _unforced_affinity_event(self, name, events):
        """The 'schedule have highest affinity' event of the create pass.

        find_candidates() runs more than once per instance: unforced
        from the create path, forced when the instance is already
        placed, and forced again by preflight against the node it landed
        on. Each forced call publishes its own affinity event carrying a
        single candidate, so matching on the message alone finds a pass
        that had no choice to make and reads as a degenerate run.

        The unforced pass is identified by its 'schedule inputs' event,
        which publishes forced_candidates=False, and then paired to the
        affinity event by request_id. That id is set for every API
        request by the RequestID WSGI middleware, and is absent for the
        preflight calls because they run in the queue daemon with no
        flask request at all -- which is what makes it a discriminator
        rather than merely an identifier.
        """
        # Oldest first, because there can be more than one unforced
        # pass. forced_candidates is bool(candidates) and not "was an
        # argument supplied", so the preflight redirect -- which builds
        # its list by excluding the current node -- publishes a second
        # unforced event whenever that exclusion empties the list, as it
        # does on a single node cluster. The create path's pass is
        # always the oldest of them. _scheduler_events() returns the
        # API's newest-first order, so sort rather than index into it.
        inputs = sorted(
            [e for e in events
             if str(e.get('message', '')) == 'schedule inputs'
             and not (e.get('extra') or {}).get('forced_candidates')],
            key=lambda e: e.get('timestamp') or 0)
        # Only the deciding node's copy of the event, which is the half
        # carrying affinity_detail -- the instance's copy has the
        # winning score and tier and none of the breakdown this test
        # reads (issue 5128). extra.instance is what marks it, because
        # the object it is addressed to is a node.
        affinity = [
            e for e in events
            if str(e.get('message', '')) == 'schedule have highest affinity'
            and (e.get('extra') or {}).get('instance')]

        if not inputs or not affinity:
            self.fail(
                '%s: no unforced scheduling pass in its events (%d inputs, '
                '%d affinity). A missing event means the read is wrong, not '
                'that the run was degenerate.' % (
                    name, len(inputs), len(affinity)))

        # Pair on request_id where there is one to pair on. A null id on
        # both sides would match every candidate event, and taking the
        # first or last could select a forced pass -- whose single-entry
        # affinity_detail then reads as a degenerate run and skips
        # forever. Fall back to adjacency only when there is no id, and
        # fail rather than skip if that cannot identify a pass either.
        request_id = inputs[0].get('request_id')
        if request_id:
            matched = [
                e for e in affinity if e.get('request_id') == request_id]
            if matched:
                return matched[0]
            self.fail(
                '%s: no affinity event shares request_id %s with the '
                'unforced schedule inputs event' % (name, request_id))

        ordered = sorted(events, key=lambda e: e.get('timestamp') or 0)
        try:
            index = ordered.index(inputs[0])
        except ValueError:
            index = -1
        for candidate in ordered[index + 1:]:
            if str(candidate.get('message', '')) == \
                    'schedule have highest affinity':
                return candidate

        self.fail(
            '%s: the unforced schedule inputs event carries no request_id '
            'and no affinity event follows it' % name)

    def test_affinity(self):
        nodes = self.system_client.get_nodes()
        self.addDetail('nodes', content.text_content(json.dumps(
            nodes, indent=4, sort_keys=True)))
        if len(nodes) < 3:
            self.skipTest('Insufficient nodes for test')

        # Create an instance with a tag
        inst1 = self.create_instance(
            'inst1', 1, 1024,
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
            ], None, None, metadata={
                'tags': ['first-node']
                }
            )
        self._await_instance_create(inst1['uuid'])

        # Now create two more instances, one with affinity one without
        inst2 = self.create_instance(
            'inst2', 1, 1024,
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
            ], None, None, metadata={
                'affinity': {
                    'first-node': 100
                    }
                }
            )
        inst3 = self.create_instance(
            'inst3', 1, 1024,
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
            ], None, None, metadata={
                'affinity': {
                    'first-node': -100
                    }
                }
            )

        self._await_instance_create(inst2['uuid'])
        self._await_instance_create(inst3['uuid'])

        # Refresh out view of the instances
        inst1 = self.test_client.get_instance(inst1['uuid'])
        inst2 = self.test_client.get_instance(inst2['uuid'])
        inst3 = self.test_client.get_instance(inst3['uuid'])

        self.addDetail('inst1', content.text_content(json.dumps(
            inst1, indent=4, sort_keys=True)))
        self.addDetail('inst2', content.text_content(json.dumps(
            inst2, indent=4, sort_keys=True)))
        self.addDetail('inst3', content.text_content(json.dumps(
            inst3, indent=4, sort_keys=True)))

        events = {}
        for name, inst in [('inst1', inst1), ('inst2', inst2),
                           ('inst3', inst3)]:
            events[name] = self._scheduler_events(inst['uuid'])
            self._add_scheduler_detail(name, events[name])

        # What follows asserts what soft affinity actually promises: that
        # the scorer preferred, or avoided, the node inst1 is on. It does
        # not assert final co-location. A preference is consulted when
        # there is a choice, and the scheduler is free to place elsewhere
        # when there is not -- so an assertion on where inst2 landed passes or
        # fails on whether the cluster happened to offer a choice, which
        # is what made issue 3565 look like an affinity bug for months.
        self._assert_affinity_tier(
            'inst2', events['inst2'], inst1['node'], expected=True)
        self._assert_affinity_tier(
            'inst3', events['inst3'], inst1['node'], expected=False)

    def _assert_affinity_tier(self, name, events, affine_node, expected):
        """Assert whether the scorer put affine_node in the winning tier.

        Two degeneracies make a run say nothing about affinity, and
        neither may pass: the assertion cannot fail, so a pass would not
        be evidence. Which of the two it is does not decide what happens
        -- whether the scheduler's own filter stages account for it
        does. A candidate a resource filter took away is a choice the
        scorer never had and the run skips; a candidate which went away
        with no stage owning the drop is the scheduler misbehaving and
        the run fails. Both used to skip, so a regression in the
        admission filters read as a green run (issue 5110).

        The verdict is reached by sizing.affinity_reading(), a pure
        function of the two payloads, so it is checked in pre-commit
        rather than only in the merge queue. Every run reports the
        reading it reached, passing runs included, because "which branch
        did this take" is otherwise only answerable for the runs which
        stopped.
        """
        event = self._unforced_affinity_event(name, events)
        extra = event.get('extra') or {}

        # The candidate count comes from affinity_detail, which has one
        # entry per node the scorer actually considered. It does not come
        # from extra['candidates'], which is the *winning tier* after
        # scoring and is 1 whenever affinity works -- the trap being that
        # 'candidates' means a real candidate list in the sibling events.
        detail = extra.get('affinity_detail') or {}
        drops = sizing.stage_drops(events, request_id=event.get('request_id'))
        status, because = sizing.affinity_reading(detail, affine_node, drops)
        self.addDetail(
            '%s affinity reading' % name,
            content.text_content('%s: %s' % (status, because)))

        if status == sizing.AFFINITY_SCARCE:
            self.skipTest('%s: %s' % (name, because))
        if status != sizing.AFFINITY_SCORED:
            self.fail('%s: %s' % (name, because))

        # extra['candidates'] is the winning tier, which is the wrong
        # source for the count above and the right one for this.
        tier = extra.get('candidates') or []
        if expected:
            self.assertIn(
                affine_node, tier,
                '%s asked to be near %s, and the scorer had a choice of %d '
                'nodes, but that node is not in the winning affinity tier '
                '%s (scoring detail: %s)' % (
                    name, affine_node, len(detail), tier, detail))
        else:
            self.assertNotIn(
                affine_node, tier,
                '%s asked to avoid %s, and the scorer had a choice of %d '
                'nodes, but that node is in the winning affinity tier %s '
                '(scoring detail: %s)' % (
                    name, affine_node, len(detail), tier, detail))

    def _disks(self):
        return [{'size': 8, 'base': base.CLUSTER_CI_IMAGE, 'type': 'disk'}]

    def _networks(self):
        return [{'network_uuid': self.net['uuid']}]

    def test_binary_affinity_prefers_the_tagged_node(self):
        """prefer_with_tag ranks, exactly as a positive weight did.

        The binary model's soft half, asserted the same way
        test_affinity asserts the weighted one -- from the scorer's own
        event, with the same two skips, because the same two
        degeneracies make a run uninformative.
        """
        nodes = self.system_client.get_nodes()
        if len(nodes) < 3:
            self.skipTest('Insufficient nodes for test')

        inst1 = self.create_instance(
            'binst1', 1, 1024, self._networks(), self._disks(), None, None,
            metadata={'tags': ['binary-tag']})
        self._await_instance_create(inst1['uuid'])

        inst2 = self.create_instance(
            'binst2', 1, 1024, self._networks(), self._disks(), None, None,
            metadata={'affinity': {'prefer_with_tag': ['binary-tag']}})
        self._await_instance_create(inst2['uuid'])

        inst1 = self.test_client.get_instance(inst1['uuid'])
        inst2 = self.test_client.get_instance(inst2['uuid'])

        events = self._scheduler_events(inst2['uuid'])
        self._add_scheduler_detail('binst2', events)
        self._assert_affinity_tier(
            'binst2', events, inst1['node'], expected=True)

    def test_unsatisfiable_require_with_tag_is_refused(self):
        """require_with_tag names a tag nothing carries, so nothing fits.

        This is the bootstrapping case documented in the user guide, and
        it is the cheapest possible functional assertion of the hard
        half: no instance has to be created successfully, and no
        candidate count matters, because a constraint no instance in the
        namespace can satisfy ejects every node on any cluster of any
        size. The weighted form would have placed this anywhere.

        409 rather than 507 is the whole point. A 507 would report the
        cluster as full, which it is not.
        """
        self.assertRaises(
            apiclient.ResourceStateConflictException,
            # raw-create: asserts the 409 an unsatisfiable affinity constraint
            # gets, and a 507 instead is the failure this test exists to catch.
            # Waiting one out would hide it behind a seven minute timeout.
            self.test_client.create_instance,
            'binst-refused', 1, 1024, self._networks(), self._disks(),
            None, None,
            metadata={'affinity': {
                'require_with_tag': ['no-instance-carries-this-tag']}})
