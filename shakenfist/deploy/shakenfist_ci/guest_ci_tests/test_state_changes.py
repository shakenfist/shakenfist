import json
import logging
import time

from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


logging.basicConfig(level=logging.INFO, format='%(message)s')
LOG = logging.getLogger()


# shakenfist.constants.AGENT_INSTANCE_OFF's value, repeated here because this
# suite runs from an installed shakenfist_ci package against a remote cluster
# and cannot import the server's constants module (see
# cluster_ci_tests/test_networking.py's FLOATING_NETWORK_UUID, which does the
# same).
AGENT_INSTANCE_OFF = 'not ready (instance powered off)'
AGENT_INSTANCE_PAUSED = 'not ready (instance paused)'


class TestStateChanges(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'statechanges'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, self.namespace)
        self.addDetail(
            'net',
            content.text_content(json.dumps(self.net, indent=4, sort_keys=True)))
        self._await_networks_ready([self.net['uuid']])

        # We need to start a spare instance on the same node / network so that
        # the network doesn't get torn down during any of the tests. That
        # protection only covers the node the keepalive is on, so every
        # target instance this class starts is pinned there too -- two
        # instances on one hypervisor for the whole of each test.
        #
        # The node is therefore chosen for the pair before the keepalive
        # is created, rather than read back off it afterwards: the
        # scheduler chose for one instance and knew nothing of the
        # target to come, and a node sized for one cannot be waited into
        # room for two while this class's own keepalive sits on it
        # (issue 5385). Room for one is the fallback, which keeps the
        # co-location the keepalive exists for and is no worse than
        # taking whatever the scheduler picked.
        disk = [
            {
                'size': 8,
                'base': base.CLUSTER_CI_IMAGE,
                'type': 'disk'
            }
        ]
        host = (self._hypervisor_with_room(2, 1, 1024, disk)
                or self._hypervisor_with_room(1, 1, 1024, disk))
        self.node = host['name'] if host else None

        inst = self.create_instance(
            'keepalive-statechanges', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                },
            ], disk, None, None, force_placement=self.node)
        self.addDetail(
            'keepalive inst',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))
        self._emit_tracing_event({
            'msg': 'Started keep network alive instance'
        })

    def _start_target(self, suffix):
        self._emit_tracing_event({
            'msg': 'Starting target instance'
        })
        inst = self.create_instance(
            'test-statechanges-%s' % suffix, 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                },
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None,
            force_placement=self.node)
        self._emit_tracing_event({
            'msg': 'Started target instance',
            'instance_uuid': inst['uuid']
        })

        # Wait for our test instance to boot
        self.assertIsNotNone(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after create')

        # We need to refetch the instance to get a complete view of its state.
        # It is also now safe to fetch the instance IP.
        inst = self.test_client.get_instance(inst['uuid'])
        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']

        # The network can be slow to start and may not be available after the
        # instance "system ready" event. We are willing to forgive a few fails
        # while the network starts.
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)
        return inst

    def test_lifecycle_soft_reboot(self):
        inst = self._start_target('softreboot')
        last_boot = inst['agent_system_boot_time']
        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']
        self.assertNotIn(last_boot, [None, 0])

        self.test_client.delete_console_data(inst['uuid'])
        self.test_client.reboot_instance(inst['uuid'])
        self._await_instance_not_ready(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after soft reboot')
        inst = self.test_client.get_instance(inst['uuid'])
        this_boot = inst['agent_system_boot_time']
        self.assertNotIn(
            this_boot, [None, 0, last_boot],
            'Instance %s failed soft reboot' % inst['uuid'])
        last_boot = this_boot
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

    def test_lifecycle_hard_reboot(self):
        inst = self._start_target('hardreboot')
        last_boot = inst['agent_system_boot_time']
        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']
        self.assertNotIn(last_boot, [None, 0])

        self._flush_guest_writes(inst['uuid'])
        self.test_client.delete_console_data(inst['uuid'])
        self.test_client.reboot_instance(inst['uuid'], hard=True)
        self._await_instance_not_ready(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after hard reboot')
        inst = self.test_client.get_instance(inst['uuid'])
        this_boot = inst['agent_system_boot_time']
        self.assertNotIn(this_boot, [None, 0, last_boot],
                         'Instance %s failed hard reboot' % inst['uuid'])
        last_boot = this_boot
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

    def test_lifecycle_reboot_powered_off(self):
        # A powered off instance normally has a defined but inactive libvirt
        # domain. Rebooting it must return the documented 409, not a 500
        # (issue 3630).
        inst = self._start_target('rebootoff')

        self.test_client.power_off_instance(inst['uuid'])
        # Once the API returns the libvirt has powered off the instance or an
        # error has occurred (which CI will catch).
        self._assert_power_state(inst['uuid'], 'off', 'after power off')

        self.assertRaises(
            apiclient.ResourceStateConflictException,
            self.test_client.reboot_instance, inst['uuid'])
        self.assertRaises(
            apiclient.ResourceStateConflictException,
            self.test_client.reboot_instance, inst['uuid'], hard=True)
        self._assert_power_state(inst['uuid'], 'off', 'after rejected reboots')

    def test_lifecycle_power_cycle(self):
        inst = self._start_target('powercycle')
        last_boot = inst['agent_system_boot_time']
        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']
        self.assertNotIn(last_boot, [None, 0])

        # Power off
        self._flush_guest_writes(inst['uuid'])
        self.test_client.power_off_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'off', 'after power off')
        # Once the API returns the libvirt has powered off the instance or an
        # error has occurred (which CI will catch).
        time.sleep(5)
        self._test_ping(inst['uuid'], self.net['uuid'], ip, False)

        # Rapidly powering on an instance has been showing to confuse libvirt
        # in some cases. Let's see if being more patient here makes it work
        # better.
        time.sleep(30)

        # Power on
        self.test_client.delete_console_data(inst['uuid'])
        self.test_client.power_on_instance(inst['uuid'])
        self._await_instance_not_ready(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after power on')
        inst = self.test_client.get_instance(inst['uuid'])
        this_boot = inst['agent_system_boot_time']
        self.assertNotIn(this_boot, [None, 0, last_boot],
                         'Instance %s failed power cycle' % inst['uuid'])
        last_boot = this_boot
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

    def test_lifecycle_power_off_clears_autostart(self):
        # Libvirt's autostart flag says whether a domain should be
        # running, and is what starts it again after a hypervisor reboot.
        # Power on sets it, power off clears it. Node exec is unproven in
        # the Guests suite, so this skips loudly rather than silently when
        # it cannot run commands on the instance's hypervisor -- see
        # _require_node_exec()'s docstring.
        inst = self._start_target('autostart')
        node = self._node_by_identifier(
            self._get_cluster_nodes(), inst['node'])
        self._require_node_exec(node)

        self.assertTrue(
            self._domain_autostart(node, inst['uuid']),
            'Autostart should be enabled after create')

        # Every SF daemon, including the cleaner, is ordered after
        # libvirt-guests.service, so that systemd stops the cleaner before
        # libvirt-guests shuts guests down at host shutdown. Without that
        # ordering, a reboot could have the cleaner record every guest as
        # off and clear its autostart flag, powering off the whole
        # hypervisor instead of only what was already off.
        stdout, _ = self._node_exec(
            node, ['systemctl', 'show', '-p', 'After', 'sf-cleaner.service'])
        self.assertIn(
            'libvirt-guests.service', stdout,
            'sf-cleaner.service should be ordered After libvirt-guests.service, '
            'got: %s' % stdout)

        self._flush_guest_writes(inst['uuid'])
        self.test_client.power_off_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'off', 'after power off')
        self.assertFalse(
            self._domain_autostart(node, inst['uuid']),
            'Autostart should be disabled after power off')

        self.test_client.delete_console_data(inst['uuid'])
        self.test_client.power_on_instance(inst['uuid'])
        self._await_instance_not_ready(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after power on')
        self.assertTrue(
            self._domain_autostart(node, inst['uuid']),
            'Autostart should be enabled again after power on')

    def test_lifecycle_pause_cycle(self):
        inst = self._start_target('pausecycle')
        last_boot = inst['agent_system_boot_time']
        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']
        self.assertNotIn(last_boot, [None, 0])

        # Pause
        self.test_client.pause_instance(inst['uuid'])
        self._emit_tracing_event({
            'msg': 'Paused instance',
            'instance_uuid': inst['uuid']
        })
        self._await_instance_not_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'paused', 'after pause')
        self._emit_tracing_event({
            'msg': 'Instance not ready',
            'instance_uuid': inst['uuid']
        })
        self._test_ping(inst['uuid'], self.net['uuid'], ip, False)

        # Unpause
        self.test_client.unpause_instance(inst['uuid'])
        self._emit_tracing_event({
            'msg': 'Unpaused instance',
            'instance_uuid': inst['uuid']
        })
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after unpause')
        self._emit_tracing_event({
            'msg': 'Instance ready',
            'instance_uuid': inst['uuid']
        })
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

        # A pause made outside Shaken Fist must reach agent_state too. The
        # cleaner is the only thing which notices one, and it used to
        # record power_state alone -- leaving agent_state reading ready on
        # a frozen guest, which passes the readiness gates and has agent
        # operations accepted and then queued until their deadline (issue
        # 4485). The suspend is done with virsh rather than the API
        # precisely because the API path writes agent_state itself.
        #
        # This runs on the instance's hypervisor, so it skips loudly when
        # node exec is unavailable -- see _require_node_exec()'s docstring.
        node = self._node_by_identifier(
            self._get_cluster_nodes(), inst['node'])
        self._require_node_exec(node)
        domain = 'sf:%s' % inst['uuid']

        self._node_exec(node, ['virsh', 'suspend', domain], sudo=True)
        self._emit_tracing_event({
            'msg': 'Suspended instance outside Shaken Fist',
            'instance_uuid': inst['uuid']
        })
        try:
            self._await_out_of_band_agent_state(
                inst['uuid'], AGENT_INSTANCE_PAUSED)
            self._assert_power_state(
                inst['uuid'], 'paused', 'after virsh suspend')
        finally:
            self._node_exec(node, ['virsh', 'resume', domain], sudo=True)

        self._emit_tracing_event({
            'msg': 'Resumed instance outside Shaken Fist',
            'instance_uuid': inst['uuid']
        })
        self._await_agent_state(inst['uuid'], ready=True)
        self._assert_power_state(inst['uuid'], 'on', 'after virsh resume')
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

    def _await_out_of_band_agent_state(self, instance_uuid, expected):
        """Wait for agent_state to reach expected, with a short bound.

        _await_agent_state() is not used here: its windows are sized for
        an instance booting, and this is one daemon pass of work, so a
        regression should fail in a minute rather than renew its progress
        window off the power state writes and run to the ceiling.
        """
        start_time = time.time()
        while time.time() - start_time < 120:
            i = self.system_client.get_instance(instance_uuid)
            if i['agent_state'] == expected:
                return
            time.sleep(5)

        self.fail(
            'Instance %s agent_state is %r, expected %r two minutes after '
            'the guest was frozen outside Shaken Fist'
            % (instance_uuid, i['agent_state'], expected))

    def test_lifecycle_pause_semantics(self):
        # One instance covers every pause/unpause edge the power API
        # defines, rather than one each, to keep the Guests suite's
        # capacity footprint down (functional run 37285857342 ran the
        # suite out of cpus headroom with four pause/power-on tests each
        # starting their own instance).
        #
        # Part 1: pause is idempotent, power on of a paused instance is
        # refused and leaves it paused, and unpause is idempotent and
        # leaves the instance usable again. The final unpause and
        # ready-wait is also the regression check for the unpause monitor
        # restart: a short pause left the agent monitor's cache stale,
        # stranding agent_state at "no contact" rather than recovering to
        # ready.
        inst = self._start_target('pausesemantics')
        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']

        self.test_client.pause_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'paused', 'after first pause')
        self.test_client.pause_instance(inst['uuid'])
        self._emit_tracing_event({
            'msg': 'Paused instance twice',
            'instance_uuid': inst['uuid']
        })
        self._assert_power_state(inst['uuid'], 'paused', 'after second pause')

        paused = True
        try:
            self.assertRaises(
                apiclient.ResourceStateConflictException,
                self.test_client.power_on_instance, inst['uuid'])
            self._emit_tracing_event({
                'msg': 'Power on of paused instance refused',
                'instance_uuid': inst['uuid']
            })
            self._assert_power_state(
                inst['uuid'], 'paused', 'after rejected power on')

            self.test_client.unpause_instance(inst['uuid'])
            paused = False
            self._assert_power_state(inst['uuid'], 'on', 'after first unpause')
            self.test_client.unpause_instance(inst['uuid'])
            self._emit_tracing_event({
                'msg': 'Unpaused instance twice',
                'instance_uuid': inst['uuid']
            })
            self._assert_power_state(
                inst['uuid'], 'on', 'after second unpause')

            # Regression check for the unpause monitor restart: a pause
            # this short must not strand agent_state, so the instance
            # must still come back ready.
            self._await_instance_ready(inst['uuid'])
            self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

        finally:
            if paused:
                # Best effort only: the test has already failed, and that
                # failure is the one to report.
                try:
                    self.test_client.unpause_instance(inst['uuid'])
                except apiclient.APIException as e:
                    LOG.info('Cleanup unpause of %s failed: %s'
                             % (inst['uuid'], e))

        # Part 2: a powered off instance cannot be paused or unpaused.
        # Both must be the documented 409, not a 500, and must leave it
        # off.
        self.test_client.power_off_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'off', 'after power off')

        self.assertRaises(
            apiclient.ResourceStateConflictException,
            self.test_client.pause_instance, inst['uuid'])
        self._emit_tracing_event({
            'msg': 'Pause of powered off instance refused',
            'instance_uuid': inst['uuid']
        })
        self._assert_power_state(inst['uuid'], 'off', 'after rejected pause')

        self.assertRaises(
            apiclient.ResourceStateConflictException,
            self.test_client.unpause_instance, inst['uuid'])
        self._emit_tracing_event({
            'msg': 'Unpause of powered off instance refused',
            'instance_uuid': inst['uuid']
        })
        self._assert_power_state(inst['uuid'], 'off', 'after rejected unpause')

    def test_lifecycle_power_on_failure(self):
        # A power on which fails on the hypervisor answers 500 rather
        # than success, and does not record the instance as on. A missing
        # root disk makes every start attempt fail. Node exec is unproven in
        # the Guests suite, so this skips loudly rather than silently when
        # it cannot run commands on the instance's hypervisor -- see
        # _require_node_exec()'s docstring.
        inst = self._start_target('poweronfail')
        node = self._node_by_identifier(
            self._get_cluster_nodes(), inst['node'])
        self._require_node_exec(node)

        # The path is stored in the instance's block devices, and every
        # power on attempt renders the domain XML from them, so the same
        # path is used again once the disk is restored.
        disk_path = self._domain_root_disk_path(node, inst['uuid'])
        aside_path = disk_path + '.moved-aside'

        self._flush_guest_writes(inst['uuid'])
        self.test_client.power_off_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'off', 'after power off')

        moved = False
        try:
            self._node_exec(node, ['mv', disk_path, aside_path], sudo=True)
            moved = True
            self._emit_tracing_event({
                'msg': 'Moved root disk aside',
                'instance_uuid': inst['uuid'],
                'disk_path': disk_path
            })

            # power_on() makes five attempts a second apart before giving
            # up, well inside the client's request timeout.
            self.assertRaises(
                apiclient.InternalServerError,
                self.test_client.power_on_instance, inst['uuid'])
            self._emit_tracing_event({
                'msg': 'Power on with missing root disk failed',
                'instance_uuid': inst['uuid']
            })

            # Each failed start undefines the domain so the next attempt
            # defines it afresh, so after the last one there is no domain
            # and power_on() records 'off'.
            self._assert_power_state(
                inst['uuid'], 'off', 'after failed power on')

        finally:
            if moved:
                self._node_exec(node, ['mv', aside_path, disk_path], sudo=True)
                self._emit_tracing_event({
                    'msg': 'Restored root disk',
                    'instance_uuid': inst['uuid'],
                    'disk_path': disk_path
                })

        # With the disk back the instance must power on normally: the
        # failed power on left nothing behind that a working one trips on.
        # This is outside the finally so that, if the test has already
        # failed, a second failure here does not hide the first; the
        # namespace cleanup deletes the instance either way.
        self.test_client.delete_console_data(inst['uuid'])
        self.test_client.power_on_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after restored power on')
        self._await_instance_ready(inst['uuid'])

        # And again from a ready agent, which is the shape issue 5351
        # reported: the instance is running with its agent ready, its
        # domain goes away underneath it, and the power on which should
        # bring it back cannot. Recording 'off' without invalidating the
        # agent state left the API answering power state off and agent
        # state ready, which no later pass corrects -- the guest is not
        # there to talk to, and the cleaner finds the power state already
        # written and does no more.
        #
        # The disk is moved aside before the domain is destroyed so that
        # only one command separates the destroy from the power on: the
        # cleaner may still notice the inactive domain first and record
        # the instance off itself, which is a correct outcome too.
        moved = False
        try:
            self._node_exec(node, ['mv', disk_path, aside_path], sudo=True)
            moved = True
            self._node_exec(
                node, ['virsh', 'destroy', 'sf:%s' % inst['uuid']], sudo=True)
            self._emit_tracing_event({
                'msg': 'Destroyed domain of a ready instance',
                'instance_uuid': inst['uuid']
            })

            self.assertRaises(
                apiclient.InternalServerError,
                self.test_client.power_on_instance, inst['uuid'])
            self._assert_power_state(
                inst['uuid'], 'off', 'after failed power on of a ready guest')

            agent_state = self.system_client.get_instance(
                inst['uuid'])['agent_state']
            self.assertFalse(
                agent_state.startswith('ready'),
                'Instance %s reports agent state %r after a power on which '
                'never started the guest' % (inst['uuid'], agent_state))
            self._emit_tracing_event({
                'msg': 'Agent state invalidated by failed power on',
                'instance_uuid': inst['uuid'],
                'agent_state': agent_state
            })

        finally:
            if moved:
                self._node_exec(node, ['mv', aside_path, disk_path], sudo=True)

    def _detected_poweroff_reason(self, instance_uuid, after):
        """Return the libvirt shutoff reason on a 'detected poweroff' event.

        _await_power_off() only returns the matching event's timestamp,
        which is all the cleaner's write order (power state, then agent
        state, then the event) needs. Reading the reason
        out of extra means re-reading the instance's events for the same
        event. The event's human-readable label -- 'detected poweroff' --
        is carried in the events API response's 'message' field: there is
        no 'operation' field (shakenfist.schema.event.EventReadRow has
        none).

        Called only after _await_power_off() has already found the event,
        so the loop below should always find it too; the fail() at the end
        is a defensive backstop, not the expected path.
        """
        for event in self.system_client.get_instance_events(instance_uuid):
            if event['timestamp'] <= after:
                continue
            if event['message'] == 'detected poweroff':
                return event['extra']['reason']

        self.fail(
            'No "detected poweroff" event with an extra payload found for '
            'instance %s after %s' % (instance_uuid, after))

    def test_lifecycle_guest_poweroff(self):
        # A guest which powers itself off (as opposed to being destroyed by
        # our power_off() API) is only ever noticed by the cleaner's second
        # loop, on its next pass -- there is no synchronous write the API
        # can wait on.
        inst = self._start_target('guestpoweroff')
        last_boot = inst['agent_system_boot_time']
        self.assertNotIn(last_boot, [None, 0])
        after = time.time()

        # systemd-run merely schedules the power off and returns at once. A
        # bare "systemctl poweroff" would never reply, because it takes the
        # agent's transport down with the guest.
        self._await_command(
            inst['uuid'], 'systemd-run --on-active=3 systemctl poweroff')

        self._await_power_off(inst['uuid'], after=after)
        # A single read is valid here: the cleaner writes power_state before
        # it writes agent_state or the event, and _await_power_off()
        # above already waited for the event.
        self._assert_power_state(inst['uuid'], 'off', 'after guest power off')

        detected = self.test_client.get_instance(inst['uuid'])
        self.assertEqual(
            AGENT_INSTANCE_OFF, detected['agent_state'],
            'Cleaner did not set agent_state on a guest poweroff')
        self.assertEqual(
            'shutdown', self._detected_poweroff_reason(inst['uuid'], after),
            "A guest poweroff should record libvirt's shutoff reason as "
            "'shutdown'")

        # Power back on through the API and confirm the instance recovers.
        self.test_client.delete_console_data(inst['uuid'])
        self.test_client.power_on_instance(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after power on')
        inst = self.test_client.get_instance(inst['uuid'])
        this_boot = inst['agent_system_boot_time']
        self.assertNotIn(
            this_boot, [None, 0, last_boot],
            'Instance %s failed to reboot after a guest poweroff'
            % inst['uuid'])

    def test_lifecycle_qemu_killed(self):
        # A qemu process killed by a signal is libvirt's other route to an
        # inactive domain, and its shutoff reason is documented (though
        # unverified before this test) as CRASHED. Node exec is unproven in
        # the Guests suite, so this skips loudly rather than silently when
        # it cannot run commands on the instance's hypervisor -- see
        # _require_node_exec()'s docstring.
        inst = self._start_target('qemukilled')
        node = self._node_by_identifier(
            self._get_cluster_nodes(), inst['node'])
        self._require_node_exec(node)
        after = time.time()

        # libvirt's qemu driver names the process "-name guest=<domain
        # name>,...", and libvirt.tmpl sets the domain name to "sf:<uuid>".
        # The bracket keeps the pattern from matching itself: pkill -f reads
        # whole command lines, and the remote shell ssh starts to run this
        # command has the pattern in its own, so "guest=sf:<uuid>" made pkill
        # kill that shell and ssh exit 255.
        self._node_exec(
            node, ['pkill', '-9', '-f', 'guest=s[f]:%s' % inst['uuid']],
            sudo=True)

        self._await_power_off(inst['uuid'], after=after)
        self._assert_power_state(inst['uuid'], 'off', 'after qemu killed')

        detected = self.test_client.get_instance(inst['uuid'])
        self.assertEqual(
            'created', detected['state'],
            'A killed qemu should leave the instance in state created, '
            'not change it')

        # This test deliberately does not verify the reason against a real
        # hypervisor before now: mapping CRASHED to 'crashed' was
        # unverified survey text, and nothing branches on this reason. Do
        # not weaken this assertion to make a flaky run pass -- if libvirt
        # reports a different reason here,
        # docs/operator_guide/power_states.md needs to be revisited, not
        # this test.
        self.assertEqual(
            'crashed', self._detected_poweroff_reason(inst['uuid'], after),
            "A killed qemu should record libvirt's shutoff reason as "
            "'crashed'")

        # The cleaner clears autostart on an inactive domain it finds
        # off, in the same locked block as the 'detected poweroff' event it
        # has already written, so one pass should be enough. Poll
        # anyway, since _await_power_off() above only waited for the event,
        # not for the autostart clear that follows it in the same block.
        deadline = time.time() + 120
        autostart = self._domain_autostart(node, inst['uuid'])
        while autostart and time.time() < deadline:
            time.sleep(5)
            autostart = self._domain_autostart(node, inst['uuid'])
        self.assertFalse(
            autostart,
            'Autostart was not cleared within 120s of the cleaner detecting '
            'the killed qemu as a power off')


class TestDetectReboot(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'detectreboot'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def test_agent_detects_reboot(self):
        # Start our test instance
        inst = self.create_instance(
            'test-rebootdetect', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                },
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        LOG.info('Started test instance %s', inst['uuid'])

        # Wait for our test instance to boot
        self.assertIsNotNone(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after create')

        inst = self.test_client.get_instance(inst['uuid'])
        first_boot = inst['agent_system_boot_time']
        self.assertIsNotNone(first_boot)

        # Hard reboot
        LOG.info('Instance Hard reboot')
        self._flush_guest_writes(inst['uuid'])
        self.test_client.reboot_instance(inst['uuid'], hard=True)
        self._await_instance_not_ready(inst['uuid'])
        self._await_instance_ready(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'on', 'after hard reboot')

        inst = self.test_client.get_instance(inst['uuid'])
        if first_boot == inst['agent_system_boot_time']:
            raise Exception(
                'Instance %s has not updated its start time within 60 seconds. '
                'First boot at %s, still reporting %s.'
                % (inst['uuid'], first_boot, inst['agent_system_boot_time']))
