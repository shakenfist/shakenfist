# Copyright 2019 Michael Still and contributors
"""Regression tests for sf-queues startup restore.

startup_tasks() used to call restore_instances() inline. The network
restore enqueues cluster operations on this node's own
clusteroperation queues and waits up to 600 seconds per operation for
them to complete -- but the only consumer of those queues is this
same daemon's worker pool, which starts after startup_tasks()
returns. Under Type=notify with TimeoutStartSec=90 systemd killed the
daemon before READY whenever the node hosted instances, making
sf-queues unstartable (observed during the first in-flight sfcbr
upgrade on 2026-07-12). The restore must run on a background thread
so its waits complete once the main loop is consuming.

The restore also starts the instances this node was running, once its
networks are back. libvirt's autostart flag cannot do that on its own:
libvirtd starts its autostart domains before this daemon recreates the
node's br-vxlan-* bridges, so every domain on a Shaken Fist network
fails to start there (issue 4625).
"""

import contextlib
import json
import threading
from unittest import mock
from xml.etree import ElementTree

from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.daemons.queues import startup_tasks
from shakenfist.tests import base
from shakenfist.util import libvirt as util_libvirt


BLOB_UUID = 'ac3fb7a5-3d7a-40c7-a692-161aed39b46e'


class FakeInstance:
    """A deliberately minimal instance stand-in.

    This is a plain class rather than a MagicMock so that accessing an
    attribute which does not exist on real Instance objects (such as the
    etcd-era ``inst.etcd``) raises AttributeError, just like production.

    ``power_state`` defaults to off so that a test which is not about the
    power on half of the restore does not trigger it.
    """

    def __init__(self, uuid, power_state='off', state='created'):
        self.uuid = uuid
        self.delete_errors = []
        self.events = []
        self.power_on_calls = 0
        self.power_on_error = None
        self.power_on_while_locked = []

        # The restore powers on an instance in state created which the
        # database records as running. ``writes`` records every power and
        # agent state write in order, because a writer of a "not running"
        # power state must write power_state before agent_state -- see
        # docs/developer_guide/agent_protocol.md.
        self.power_state = {'power_state': power_state}
        self._agent_state = 'ready'
        self.writes = []
        self.state = mock.MagicMock()
        self.state.value = state
        self.locked = False
        self.lock_calls = []

        # The placement reconciliation at the end of restore_instances()
        # records where each instance is through the admission RPC, which
        # needs the instance's namespace and its resource sizes.
        self.namespace = 'unittest'
        self.cpus = 1
        self.memory = 1024
        self.disk_spec = [{'base': 'cirros', 'size': 8}]
        self.placement = {'node': 'fake-node-uuid', 'placement_attempts': 1}

        # The network restore reads the instance's interfaces from the
        # instance itself. No test here is about them, so the default is
        # an instance with none.
        self.interfaces = []

        # The restore refuses to start an instance whose backing files
        # are not on this node, which it reads off the backing chain each
        # disk was created with. The default is a disk with no chain,
        # which is what a blank disk, a cdrom and an nvme flat layer all
        # look like, so a test which is not about that gets a startable
        # instance.
        self.block_devices = {'finalized': True, 'devices': [{}]}

    @contextlib.contextmanager
    def get_lock(self, timeout=None, op=None, global_scope=False,
                 node_timeout=None):
        self.lock_calls.append((op, global_scope, node_timeout))
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    @property
    def agent_state(self):
        return self._agent_state

    @agent_state.setter
    def agent_state(self, new_value):
        self._agent_state = new_value
        self.writes.append(('agent_state', new_value))

    def update_power_state(self, state):
        if self.power_state.get('power_state') == state:
            return False
        self.power_state = {'power_state': state}
        self.writes.append(('power_state', state))
        return True

    def power_on(self):
        self.power_on_calls += 1
        self.power_on_while_locked.append(self.locked)
        if self.power_on_error:
            raise self.power_on_error

    def add_event(self, event_type, message, extra=None):
        self.events.append((event_type, message, extra))
        self.writes.append(('event', message))

    def enqueue_delete_due_error(self, error_msg):
        self.delete_errors.append(error_msg)

    def __str__(self):
        return 'instance(%s)' % self.uuid


class FakeDomain:
    def __init__(self, active):
        self._active = active
        self.autostart_calls = []

    def isActive(self):
        return self._active

    def setAutostart(self, flag):
        self.autostart_calls.append(flag)


class FakeLibvirtConnection:
    """Stands in for util_libvirt.LibvirtConnection, as a context manager."""

    def __init__(self, domains):
        self.domains = domains

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_domain_from_sf_uuid(self, u):
        return self.domains.get(u)


def fake_libvirt(domains):
    """A stand-in for the util_libvirt module, with these domains defined."""
    module = mock.MagicMock()
    module.LibvirtConnection.side_effect = (
        lambda: FakeLibvirtConnection(domains))

    # backing_store_paths() is a pure string function which the restore
    # depends on to tell a missing backing file from a present one, so the
    # stand-in keeps the real one. A MagicMock here would answer every
    # instance's backing chain with something unhelpful rather than fail.
    module.backing_store_paths = util_libvirt.backing_store_paths
    return module


class RestorePowersOnWhatWasRunningTestCase(base.ShakenFistTestCase):
    """The restore starts the instances this node was running.

    libvirt's autostart flag is the first attempt and cannot be the only
    one: libvirtd runs it before this daemon has recreated the node's
    br-vxlan-* bridges, so every domain on a Shaken Fist network fails to
    start, and before issue 4625 nothing retried it -- the cleaner
    recorded each instance off and cleared its flag, leaving a rebooted
    hypervisor with every instance powered off.

    Also guards what the restore must not do. The loop which was deleted
    in favour of autostart was a no-op: ``inst.power_state`` is a dict, so
    ``not in started`` was always true, and the method it then called no
    longer existed on Instance. Fixing only its comparison would have
    raised AttributeError for every instance and enqueued a delete for
    each, deleting every instance on the node. So nothing here deletes or
    errors an instance, whatever the hypervisor says.
    """

    def _run(self, instances, domains=None):
        fake_config = mock.MagicMock()
        fake_config.NODE_NAME = 'fake-node'

        fake_instance_module = mock.MagicMock()
        fake_instance_module.Instances.return_value = instances
        fake_instance_module.Instance.STATE_CREATED = 'created'

        fake_node = mock.MagicMock()
        fake_node.instances = []
        fake_node_class = mock.MagicMock()
        fake_node_class.from_db.return_value = fake_node

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                startup_tasks, 'config', fake_config))
            stack.enter_context(mock.patch.object(
                startup_tasks, 'instance', fake_instance_module))
            stack.enter_context(mock.patch.object(
                startup_tasks, 'Node', fake_node_class))
            stack.enter_context(mock.patch.object(
                startup_tasks, 'util_libvirt',
                fake_libvirt(domains or {})))
            mock_ignore = stack.enter_context(mock.patch.object(
                startup_tasks.util_exceptions, 'ignore_exception'))
            admit = stack.enter_context(mock.patch.object(
                startup_tasks.mariadb, 'admit_instance_placement',
                return_value={'success': True, 'error': '',
                              'admitted': True, 'unguarded': False,
                              'clamped': False, 'failing_stage': '',
                              'dimensions': [], 'node_used_cpus': 0,
                              'node_used_memory_mb': 0,
                              'node_used_disk_gb': 0,
                              'node_expected_demand': 0.0}))

            startup_tasks.restore_instances()

        return mock_ignore, admit

    def test_an_instance_recorded_on_is_powered_on(self):
        inst = FakeInstance('uuid-running', power_state='on')

        self._run([inst], domains={'uuid-running': FakeDomain(False)})

        self.assertEqual(1, inst.power_on_calls)
        # Holding the instance lock, as every other power state writer
        # does, with a bounded wait so a stuck lock cannot hang startup.
        self.assertEqual([True], inst.power_on_while_locked)
        self.assertEqual(
            [('Instance restore', False, 120)], inst.lock_calls)
        self.assertEqual(
            [(EVENT_TYPE_AUDIT, 'instance restored', None)], inst.events)

    def test_an_instance_with_no_domain_is_powered_on(self):
        # power_on() defines the domain again, which is the only way an
        # instance whose domain was lost comes back at all.
        inst = FakeInstance('uuid-undefined', power_state='on')

        self._run([inst])

        self.assertEqual(1, inst.power_on_calls)

    def test_an_instance_recorded_off_is_left_alone(self):
        inst = FakeInstance('uuid-off', power_state='off')

        self._run([inst], domains={'uuid-off': FakeDomain(False)})

        self.assertEqual(0, inst.power_on_calls)
        self.assertEqual([], inst.lock_calls)
        self.assertEqual([], inst.events)

    def test_an_instance_being_created_is_left_alone(self):
        # Its own create holds the instance lock and powers it on.
        inst = FakeInstance(
            'uuid-creating', power_state='on', state='creating')

        self._run([inst], domains={'uuid-creating': FakeDomain(False)})

        self.assertEqual(0, inst.power_on_calls)

    def test_a_running_domain_is_left_alone(self):
        # Which is why a restart of sf-queues, or of libvirtd, still
        # starts nothing: both leave running domains running.
        inst = FakeInstance('uuid-up', power_state='on')

        self._run([inst], domains={'uuid-up': FakeDomain(True)})

        self.assertEqual(0, inst.power_on_calls)
        self.assertEqual([], inst.events)

    def test_a_power_off_during_the_network_restore_wins(self):
        # The candidate list is a snapshot taken before the network
        # restore, which can take minutes, so the power state is read
        # again inside the lock: an instance powered off while the
        # networks were coming back is not started again behind the
        # operator's back. Called directly, because that is what a
        # candidate whose power state has since changed looks like.
        inst = FakeInstance('uuid-raced', power_state='off')

        with mock.patch.object(
                startup_tasks, 'util_libvirt',
                fake_libvirt({'uuid-raced': FakeDomain(False)})):
            startup_tasks._restore_powered_on_instances([inst])

        self.assertEqual(0, inst.power_on_calls)
        self.assertEqual([('Instance restore', False, 120)], inst.lock_calls)

    def test_a_failed_power_on_is_reported_not_deleted(self):
        first = FakeInstance('uuid-broken', power_state='on')
        first.power_on_error = RuntimeError('no such bridge')
        second = FakeInstance('uuid-fine', power_state='on')

        mock_ignore, admit = self._run(
            [first, second],
            domains={'uuid-broken': FakeDomain(False),
                     'uuid-fine': FakeDomain(False)})

        # The failure is recorded on the instance, and nothing deletes or
        # errors it: a restore which could not start an instance is not
        # evidence that the instance is bad.
        self.assertEqual(
            [(EVENT_TYPE_AUDIT, 'instance restore failed',
              {'error': 'no such bridge'})], first.events)
        self.assertEqual([], first.delete_errors)
        self.assertEqual([], second.delete_errors)
        mock_ignore.assert_not_called()

        # The instances after it are still restored, and the placement
        # reconciliation still runs, without enforcing the capacity
        # guard.
        self.assertEqual(1, second.power_on_calls)
        self.assertEqual(2, admit.call_count)
        for call in admit.call_args_list:
            self.assertFalse(call.kwargs['enforce'])


def _backing(*paths):
    """A block device list whose one disk has this backing chain.

    The fragment is built by the same function Instance.
    _configure_block_devices() builds it with, so a change to its
    spelling cannot leave these tests passing against a shape production
    no longer writes. ``paths`` is in chain order, outermost last, as
    that function passes it.
    """
    return {'finalized': True,
            'devices': [{'blob_uuid': 'ignored',
                         'backing': util_libvirt.backing_store_xml(
                             list(paths))}]}


class RestoreTellsNotYetFromNeverTestCase(base.ShakenFistTestCase):
    """A missing backing file is permanent, and said so.

    The restore deliberately does not retry a failure, because issue
    4625's failure is transient: the br-vxlan-* bridge does not exist yet
    and will exist shortly. An absent backing file is the other class. It
    cannot be fixed by asking libvirt again, so power_on() spent ten
    attempts on it and then reported it as an ordinary restore failure,
    with the one fact an operator needed -- which blob to restore -- in a
    log line on a hypervisor and nowhere else (issue 5273).
    """

    def setUp(self):
        super().setUp()

        # Blob.filepath() answers with a path under /srv/shakenfist, which
        # on a test host holds nothing. The stand-in answers with a real
        # file for the blobs this node is meant to be holding and a path
        # which cannot exist for the rest.
        self.local_blobs = set()
        patch = mock.patch.object(
            startup_tasks.Blob, 'filepath',
            side_effect=lambda blob_uuid: (
                __file__ if blob_uuid in self.local_blobs
                else '/does/not/exist/%s' % blob_uuid))
        patch.start()
        self.addCleanup(patch.stop)

    def _run(self, inst, active=False):
        with mock.patch.object(
                startup_tasks, 'util_libvirt',
                fake_libvirt({inst.uuid: FakeDomain(active)})):
            startup_tasks._restore_powered_on_instances([inst])

    def test_an_instance_with_a_missing_backing_file_is_not_started(self):
        inst = FakeInstance('uuid-blobless', power_state='on')
        inst.block_devices = _backing(
            '/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID)

        self._run(inst)

        # Not ten attempts which cannot succeed.
        self.assertEqual(0, inst.power_on_calls)

        # And the blob uuid is on the instance as a durable record,
        # because that is the thing which has to be restored.
        self.assertEqual(
            [(EVENT_TYPE_AUDIT,
              'instance cannot start until its backing blobs are restored',
              {'blobs': [BLOB_UUID],
               'paths': ['/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID],
               'transcode_only': []})],
            inst.events)

        # Nothing deletes or errors it: an instance error state is
        # terminal, so erroring it here would make an instance whose blob
        # comes back unrecoverable, which is worse than the state the
        # incident left behind.
        self.assertEqual([], inst.delete_errors)

    def test_an_instance_which_will_not_start_is_recorded_off(self):
        """The decision not to try is recorded, not just logged.

        This is the only writer which can record it: the cleaner's
        inactive domain pass exempts a domain which failed to start,
        deliberately, so that this restore decides (issue 4625). When this
        path recorded nothing, an instance libvirt had shut off and which
        could never start again was served as power state on, agent state
        ready and no error, for as long as the blob stayed missing (issue
        5351) -- so the tooling written to find instances which did not
        survive a reboot reported the reboot clean.
        """
        inst = FakeInstance('uuid-blobless', power_state='on')
        inst.block_devices = _backing(
            '/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID)

        self._run(inst)

        self.assertEqual('off', inst.power_state['power_state'])
        self.assertEqual('not ready (instance powered off)', inst.agent_state)

        # power_state before agent_state, and both before the event
        # callers wait on.
        self.assertEqual(
            [('power_state', 'off'),
             ('agent_state', 'not ready (instance powered off)'),
             ('event',
              'instance cannot start until its backing blobs are restored')],
            inst.writes)

    def test_the_autostart_flag_is_left_to_the_cleaner(self):
        """Recording the power state does not reach for libvirt here.

        An inactive domain recorded off with its autostart flag still set
        is exactly what the cleaner's _clear_autostart_of_powered_off()
        exists for, and it does that under the instance lock on a domain
        it looked up itself. Clearing the flag here as well would be a
        second writer of it on a path which has no domain in hand.
        """
        inst = FakeInstance('uuid-blobless', power_state='on')
        inst.block_devices = _backing(
            '/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID)
        domain = FakeDomain(False)

        with mock.patch.object(
                startup_tasks, 'util_libvirt',
                fake_libvirt({inst.uuid: domain})):
            startup_tasks._restore_powered_on_instances([inst])

        self.assertEqual([], domain.autostart_calls)

    def test_a_whole_chain_is_reported(self):
        """A thin snapshot's parents are backing files too.

        Each is its own blob, and an operator restoring only the one the
        error message happened to name would still have an instance which
        cannot start.
        """
        parent = '2f0d1b3c-4a5e-4f6a-8b9c-0d1e2f3a4b5c'
        inst = FakeInstance('uuid-chain', power_state='on')
        # Chain order, so the disk's own backing file is last and ends up
        # the outermost element -- and therefore the first one read back.
        inst.block_devices = _backing(
            '/srv/shakenfist/image_cache/%s.qcow2' % parent,
            '/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID)

        self._run(inst)

        self.assertEqual([BLOB_UUID, parent], inst.events[0][2]['blobs'])

    def test_a_blob_which_is_here_but_not_transcoded_is_called_out(self):
        """Fetching the blob back is not enough, and the event says so.

        The backing chain points at the image cache, which holds a
        transcode of the blob rather than the blob itself, and the cleaner
        removes both together. So the usual shape of a lost disk is a blob
        the cleaner can fetch back and a transcode nothing rebuilds: the
        instance still cannot start, and only an operator can change that
        (issue 5279).
        """
        inst = FakeInstance('uuid-transcode', power_state='on')
        inst.block_devices = _backing(
            '/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID)

        # The blob store copy is here; its transcode is not.
        self.local_blobs.add(BLOB_UUID)

        self._run(inst)

        self.assertEqual(0, inst.power_on_calls)
        self.assertEqual([BLOB_UUID], inst.events[0][2]['transcode_only'])

    def test_an_instance_whose_backing_files_are_here_is_started(self):
        inst = FakeInstance('uuid-fine', power_state='on')
        # A path which really does exist on the test host, so the check
        # is doing a filesystem test rather than always answering absent.
        inst.block_devices = _backing(__file__)

        self._run(inst)

        self.assertEqual(1, inst.power_on_calls)
        self.assertEqual(
            [(EVENT_TYPE_AUDIT, 'instance restored', None)], inst.events)

    def test_a_disk_with_no_backing_chain_is_started(self):
        """A blank disk, a cdrom and an nvme flat layer have no chain.

        None of them can produce a false positive, which matters: a false
        positive here is a running instance refused a restore it would
        have survived.
        """
        inst = FakeInstance('uuid-blank', power_state='on')
        inst.block_devices = {'finalized': True,
                              'devices': [{'path': '/does/not/exist'}]}

        self._run(inst)

        self.assertEqual(1, inst.power_on_calls)

    def test_a_path_which_is_not_a_blob_is_still_reported(self):
        """The paths are reported whether or not a uuid can be read.

        The chain is built from blob uuids today, so a path which is not
        named for one means something has changed -- and dropping it
        would leave the event saying nothing at all.
        """
        inst = FakeInstance('uuid-odd', power_state='on')
        inst.block_devices = _backing('/srv/shakenfist/image_cache/odd.qcow2')

        self._run(inst)

        self.assertEqual(0, inst.power_on_calls)
        self.assertEqual([], inst.events[0][2]['blobs'])
        self.assertEqual(['/srv/shakenfist/image_cache/odd.qcow2'],
                         inst.events[0][2]['paths'])

    def test_the_reader_agrees_with_what_the_writer_writes(self):
        """The two halves of the fragment's spelling are one module.

        The restore reads paths out of a string built in instance.py. If
        the two disagree -- an attribute added before ``file``, single
        quotes, whitespace inside the tag -- the reader answers "nothing
        is missing", which is indistinguishable from the truth, and the
        restore silently reverts to ten doomed power_on() attempts. So
        this asserts the round trip rather than either side's shape.
        """
        chain = ['/srv/shakenfist/image_cache/%s.qcow2' % BLOB_UUID,
                 '/srv/shakenfist/image_cache/odd.qcow2']
        fragment = util_libvirt.backing_store_xml(chain)

        self.assertEqual(list(reversed(chain)),
                         util_libvirt.backing_store_paths(fragment))

        # And the fragment really is nested libvirt XML, not whatever
        # shape happens to satisfy the regular expression.
        root = ElementTree.fromstring(fragment)
        self.assertEqual('backingStore', root.tag)
        self.assertEqual(chain[-1], root.find('source').get('file'))
        self.assertEqual(
            chain[-2], root.find('backingStore/source').get('file'))

    def test_a_disk_with_no_chain_renders_nothing(self):
        """A blank disk, a cdrom and an nvme flat layer have no chain.

        An empty fragment has to stay empty: libvirt is given this string
        verbatim inside the disk element.
        """
        self.assertEqual('', util_libvirt.backing_store_xml([]))
        self.assertEqual([], util_libvirt.backing_store_paths(''))
        self.assertEqual([], util_libvirt.backing_store_paths(None))


class StartupRestoreThreadTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        fake_config = mock.MagicMock()
        fake_config.NODE_UUID = 'fake-node-uuid'
        fake_config.NODE_NAME = 'fake-node'
        fake_config.NODE_MESH_IP = '10.0.0.1'
        fake_config.model_dump.return_value = {}

        fake_mariadb = mock.MagicMock()
        fake_mariadb.get_work_queue_length.return_value = (0, 0, 0)

        self.patchers = [
            mock.patch.object(startup_tasks, 'config', fake_config),
            mock.patch.object(startup_tasks, 'mariadb', fake_mariadb),
            mock.patch.object(startup_tasks, '_resolve_node_uuid'),
            mock.patch.object(startup_tasks, 'Node'),
            mock.patch.object(startup_tasks, 'daemon'),
            mock.patch.object(startup_tasks, 'locks'),
            mock.patch.object(startup_tasks, 'util_general'),
            mock.patch.object(startup_tasks, 'util_concurrency'),
            mock.patch.object(startup_tasks, 'upgrade_blob_datastore'),
        ]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)

    def test_startup_does_not_block_on_restore(self):
        release = threading.Event()
        restore_threads = []

        def slow_restore():
            restore_threads.append(threading.current_thread())
            release.wait(30)

        with mock.patch.object(
                startup_tasks, 'restore_instances',
                side_effect=slow_restore):
            restore_thread = startup_tasks.startup_tasks()

            # startup_tasks() must return while the restore is still
            # blocked; the daemon's worker pool (the only consumer of
            # the operations the restore waits on) starts after this.
            self.assertIsNotNone(restore_thread)
            self.assertTrue(restore_thread.daemon)
            self.assertTrue(restore_thread.is_alive())

            release.set()
            restore_thread.join(10)
            self.assertFalse(restore_thread.is_alive())

        # And the restore ran off the main thread.
        self.assertEqual(1, len(restore_threads))
        self.assertNotEqual(
            threading.current_thread(), restore_threads[0])

    def test_restore_exception_is_captured(self):
        with mock.patch.object(
                startup_tasks, 'restore_instances',
                side_effect=RuntimeError('boom')):
            with mock.patch.object(
                    startup_tasks.util_exceptions,
                    'ignore_exception') as mock_ignore:
                restore_thread = startup_tasks.startup_tasks()
                restore_thread.join(10)
                self.assertFalse(restore_thread.is_alive())

        mock_ignore.assert_called_once()
        self.assertEqual(
            'startup instance restore', mock_ignore.call_args.args[0])


class RestorePlacementReconciliationTestCase(base.ShakenFistTestCase):
    """The startup placement reconciliation goes through the RPCs.

    It used to write INSTANCE_LOCATION reference rows directly, which
    could leave an instance recorded on two nodes at once. Every write
    now goes through the admission and release RPCs, whose
    delete-all-then-insert makes duplicate placement rows unproducible,
    and none of them enforce the capacity guard: this path records
    where libvirt domains already are.
    """

    NODE_UUID = 'fake-node-uuid'

    def _run(self, restored=None, current=None, known=None):
        fake_config = mock.MagicMock()
        fake_config.NODE_NAME = 'fake-node'

        fake_instance_module = mock.MagicMock()
        fake_instance_module.Instances.return_value = restored or []
        fake_instance_module.Instance.STATE_INITIAL = 'initial'
        fake_instance_module.Instance.STATE_CREATED = 'created'
        fake_instance_module.Instance.TERMINAL_STATES = {'deleted'}
        fake_instance_module.Instance.from_db.side_effect = (
            lambda u: (known or {}).get(u))

        fake_node = mock.MagicMock()
        fake_node.instances = current or []
        fake_node.uuid = self.NODE_UUID
        fake_node_class = mock.MagicMock()
        fake_node_class.from_db.return_value = fake_node

        admit_reply = {
            'success': True, 'error': '', 'admitted': True,
            'unguarded': False, 'clamped': False, 'failing_stage': '',
            'dimensions': [], 'node_used_cpus': 0, 'node_used_memory_mb': 0,
            'node_used_disk_gb': 0, 'node_expected_demand': 0.0}
        release_reply = {
            'success': True, 'error': '', 'released': True, 'clamped': False,
            'counters_node_uuid': '', 'node_used_cpus': 0,
            'node_used_memory_mb': 0, 'node_used_disk_gb': 0,
            'node_expected_demand': 0.0}

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(
                startup_tasks, 'config', fake_config))
            stack.enter_context(mock.patch.object(
                startup_tasks, 'instance', fake_instance_module))
            stack.enter_context(mock.patch.object(
                startup_tasks, 'Node', fake_node_class))
            stack.enter_context(mock.patch.object(
                startup_tasks, 'util_libvirt', fake_libvirt({})))
            admit = stack.enter_context(mock.patch.object(
                startup_tasks.mariadb, 'admit_instance_placement',
                return_value=admit_reply))
            release = stack.enter_context(mock.patch.object(
                startup_tasks.mariadb, 'release_instance_placement',
                return_value=release_reply))

            startup_tasks.restore_instances()

        return admit, release

    def test_a_missing_reference_is_recorded_here(self):
        inst = FakeInstance('uuid-here')
        inst.placement = {'node': self.NODE_UUID, 'placement_attempts': 3}
        admit, release = self._run(restored=[inst])

        admit.assert_called_once()
        args, kwargs = admit.call_args
        self.assertEqual(
            ('uuid-here', 'unittest', self.NODE_UUID, 1, 1024, 8), args[:6])
        self.assertEqual('', kwargs['old_node_uuid'])
        self.assertFalse(kwargs['enforce'])
        self.assertFalse(release.called)

        # The placement attribute is the authority here and is rewritten
        # unchanged -- this is a repair, not a new placement attempt.
        self.assertEqual(
            {'node': self.NODE_UUID, 'placement_attempts': 3},
            json.loads(args[6]))

    def test_a_stale_reference_moves_to_the_real_node(self):
        # The instance is alive but placed elsewhere, so our reference
        # row is stale. Recording it where it really is removes our row
        # as a side effect of the admission's delete-all-then-insert.
        elsewhere = FakeInstance('uuid-moved')
        elsewhere.placement = {'node': 'other-node-uuid',
                               'placement_attempts': 2}
        elsewhere.state = mock.MagicMock()
        elsewhere.state.value = 'created'

        admit, release = self._run(
            current=['uuid-moved'], known={'uuid-moved': elsewhere})

        args, kwargs = admit.call_args
        self.assertEqual('other-node-uuid', args[2])
        self.assertEqual(self.NODE_UUID, kwargs['old_node_uuid'])
        self.assertFalse(kwargs['enforce'])
        self.assertFalse(release.called)

    def test_a_deleted_instance_has_its_capacity_released(self):
        gone = FakeInstance('uuid-gone')
        gone.placement = {'node': self.NODE_UUID, 'placement_attempts': 1}
        gone.state = mock.MagicMock()
        gone.state.value = 'deleted'

        admit, release = self._run(
            current=['uuid-gone'], known={'uuid-gone': gone})

        self.assertFalse(admit.called)
        release.assert_called_once_with(
            'uuid-gone', 'unittest', 1, 1024, 8, node_uuid=self.NODE_UUID)

    def test_a_vanished_instance_has_its_reference_dropped(self):
        # No instance row at all, so there is nothing to read resource
        # sizes from: drop the row and let the capacity reconciler
        # recompute the counters rather than guessing at amounts.
        admit, release = self._run(current=['uuid-vanished'])

        self.assertFalse(admit.called)
        release.assert_called_once_with(
            'uuid-vanished', '', 0, 0, 0, node_uuid=self.NODE_UUID)
