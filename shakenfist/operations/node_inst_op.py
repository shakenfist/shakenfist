import os
from typing import Any

import psutil
from shakenfist_utilities import logs  # noreorder

from shakenfist import exceptions
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_USAGE
from shakenfist.schema.operations import node_inst_op as schema
from shakenfist.schema.operations.util import is_observational
from shakenfist.instance import Instance
from shakenfist.instance import Instances
from shakenfist.instance import this_node_filter
from shakenfist.network.bridged_vxlan_network import BridgedVXLanNetwork
from shakenfist.network.network import Network
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import BaseOperationException
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import libvirt as util_libvirt
from shakenfist.util import network as util_network


LOG, HANDLER = logs.setup(__name__)


class NodeInstOpException(BaseOperationException):
    def __init__(self, op, message):
        super().__init__(message)
        self.op_type = op.object_type
        self.op_uuid = op.uuid
        self.node_uuid = op.node_uuid
        self.instance_uuid = op.instance_uuid


class NoSuchTask(NodeInstOpException):
    def __init__(self, op, task):
        super().__init__(op, f'no such task {task}')


class NodeInstOp(BaseClusterOperation):
    object_type = schema.object_type
    initial_version = schema.initial_version
    current_version = schema.current_version

    # The tasks a missing instance has already satisfied. An instance row
    # only disappears once the deleted-object sweep has re-read the
    # instance in a final state, so instance_delete has the end state it
    # was asked for, and an observational task has nothing left to
    # measure. The observational half is taken from the schema rather
    # than relisted, so a task classified there is classified here too.
    # Any other task is work which did not happen, and errors.
    tasks_satisfied_by_missing_instance = frozenset(
        {schema.model_tasks.instance_delete}) | schema.model.observational_tasks

    def __init__(self, static_values):
        self.upgrade(static_values)
        super().__init__(static_values, schema)

        self.__node_uuid = static_values['node_uuid']
        self.__instance_uuid = static_values['instance_uuid']

        self.log = LOG.with_fields({
            'operation_type': self.object_type,
            'operation_uuid': self.uuid,
            'node_uuid': self.node_uuid,
            'instance_uuid': self.instance_uuid,
            'tasks': [t.name for t in self.tasks]
        })

    # Static values
    @property
    def node_uuid(self):
        return self.__node_uuid

    @property
    def instance_uuid(self):
        return self.__instance_uuid

    # API
    def external_view(self):
        retval = super().external_view()
        retval.update({
            'node_uuid': self.node_uuid,
            'instance_uuid': self.instance_uuid
        })
        return retval

    # Tasks
    def dispatch_task(self, task):
        if task not in schema.model_tasks:
            self.log.warning(f'Task {task} not in {schema.model_tasks}')
            raise NoSuchTask(self, task)

        inst = Instance.from_db(self.instance_uuid)
        if not inst:
            # A read which did not happen raises DatabaseUnavailable rather
            # than answering None (issue 3373), so the instance really is
            # gone. This used to raise, which ran before the try below and
            # so left the operation executing with no final state at all,
            # until the stuck-row reaper errored it half an hour later
            # (issue 5493).
            if task in self.tasks_satisfied_by_missing_instance:
                self.log.with_fields({'task': task.name}).info(
                    'Instance missing, this task has nothing left to do')
                self.add_event(
                    EVENT_TYPE_AUDIT,
                    f'{task.name} task has no instance, it is already gone')
                return

            self.log.with_fields({
                'instance_uuid': self.instance_uuid,
                'task': task.name
            }).warning('Instance missing')
            self.enter_error_state(
                NodeInstOp.STATE_ERROR,
                f'instance {self.instance_uuid} is missing')
            return

        try:
            self.__getattribute__(f'_{task.name}')(inst)
        except Exception as e:
            util_exceptions.ignore_exception('node_inst_op', e)
            self.enter_error_state(
                NodeInstOp.STATE_ERROR,
                f'{task.name} task raised {e.__class__.__name__}: {e}')

            # An observational operation only measures the instance, so
            # failing to measure it says nothing about the guest. The cluster
            # daemon enqueues these for every created instance on every
            # sweep, and a transient database error while recording a usage
            # event would otherwise error a healthy instance.
            #
            # The question is asked of the whole operation, as
            # is_observational() asked it when the target rows were
            # stamped, not of the failing task. A failing task in a
            # mutating operation ends the operation (execute() stops at
            # the error state), so the mutating work behind it never runs
            # and the instance must show that, whatever the failing task
            # itself was.
            if is_observational(schema.model, self.tasks):
                self.log.with_fields({'task': task.name}).warning(
                    'Observational task failed, instance state unchanged')
                return

            if inst and inst.state.value not in (Instance.STATE_DELETED,
                                                 Instance.STATE_HARD_DELETED):
                # A blind STATE_ERROR is an invalid transition from states
                # with a specific error variant (delete-wait must go to
                # delete-wait-error) and would raise out of this handler,
                # abandoning the instance in its current state. Use the
                # same suffix-then-fallback pattern as
                # Instance.enqueue_delete_due_error.
                instance_reason = (
                    f'{task.name} failed on this instance: '
                    f'{e.__class__.__name__}: {e}')
                try:
                    inst.enter_error_state(
                        f'{inst.state.value}-error', instance_reason)
                except Exception:
                    inst.enter_error_state(
                        Instance.STATE_ERROR, instance_reason)

    def _collect_billing_statistics(self, inst):
        # The sweep enqueues this only for created instances, but the
        # instance may have moved on: enqueue_delete() aborts the queued
        # operations it finds, but a sweep enqueued after that walk, or one
        # already executing, still runs. There is nothing useful to measure
        # on a guest that is being deleted, and its disks may vanish while we
        # stat them.
        if inst.state.value != Instance.STATE_CREATED:
            return

        # The pass reads block_devices and kvm_pid, which live in one
        # instance_attributes row: inside the memo that row is fetched
        # once rather than once per attribute (issue #3695). This runs for
        # every created instance on every billing sweep, so the saving is
        # per instance per pass.
        with util_libvirt.LibvirtConnection() as lc, inst.attribute_memo():
            try:
                # The basic structure
                statistics: dict[str, Any] = {
                    'cpu usage': {},
                    'disk usage': {},
                    'network usage': {}
                }

                # Runtime libvirt statistics exist only while the domain
                # runs. A powered off instance still has a power state, disks
                # and a console log worth recording, so only skip the part
                # libvirt cannot answer. The domain can also stop between the
                # isActive() check and the statistics calls.
                domain = lc.get_domain_from_sf_uuid(inst.uuid)
                if domain:
                    if domain.isActive():
                        try:
                            statistics.update(util_libvirt.extract_statistics(domain))
                        except lc.libvirt.libvirtError as e:
                            if not lc.is_state_invalid(e):
                                raise
                            self.log.debug(f'Domain stopped while its statistics were read: {e}')

                    # Power information
                    statistics['libvirt_raw_power_state'] = \
                        lc.extract_power_state_pretty(domain)
                    statistics['power_state'] = \
                        lc.extract_power_state(domain)

                # Add in actual size on disk
                bd = inst.block_devices
                if bd:
                    for disk in bd.get('devices', [{}]):
                        disk_path = disk.get('path')
                        disk_device = disk.get('device')
                        if not disk_path or not disk_device:
                            continue

                        # A delete can remove the file at any moment, so
                        # stat it rather than checking it exists first.
                        try:
                            disk_size = os.stat(disk_path).st_size
                        except FileNotFoundError:
                            continue

                        # Because nvme disks don't exist as full libvirt
                        # disks, they are missing from the statistics
                        # results.
                        if disk_device not in statistics['disk usage']:
                            statistics['disk usage'][disk_device] = {
                            }

                        statistics['disk usage'][disk_device][
                            'actual bytes on disk'] = disk_size

                # Console log size
                console_path = os.path.join(inst.instance_path, 'console.log')
                try:
                    statistics['console_log_size'] = os.stat(console_path).st_size
                except FileNotFoundError:
                    statistics['console_log_size'] = 0

                # Add in OOM details
                try:
                    pid = inst.kvm_pid
                    if pid:
                        with open('/proc/%s/oom_score' % pid) as f:
                            statistics['oom_score'] = f.read()
                        with open('/proc/%s/oom_score_adj' % pid) as f:
                            statistics['oom_score_adj'] = f.read()

                except FileNotFoundError:
                    ...

                inst.add_event(
                    EVENT_TYPE_USAGE, 'usage', extra=statistics,
                    suppress_event_logging=True)

            except lc.libvirt.libvirtError as e:
                # A delete which finished after the state check above
                # undefines the domain; there is nothing left to measure.
                if lc.is_domain_gone(e):
                    self.log.debug(f'Domain went away while being measured: {e}')
                else:
                    self.log.warning('Ignoring libvirt error: %s' % e)

    def _health_check_kvm_process(self, inst):
        # Dispatched by name from dispatch_task() above, for the
        # health_check_kvm_process task that the cluster daemon's
        # scheduled tasks enqueue for every created instance on every
        # instance-check cycle (shakenfist/daemons/cluster/scheduled_tasks.py).
        # It must keep this name and keep existing, even though nothing
        # calls it directly -- a previous "nothing calls this" grep led to
        # it being deleted, which broke dispatch for every instance.
        #
        # This deliberately only clears a stale kvm_pid and does not
        # delete or error the instance when qemu is gone. A missing qemu
        # process is just a guest that powered itself off, which the
        # cleaner already records as such -- error-deleting it here would
        # be wrong.
        #
        # Like the billing task, skip an instance that is no longer created:
        # a delete may have started since the sweep queued this.
        if inst.state.value != Instance.STATE_CREATED:
            return

        pid = inst.kvm_pid
        if pid:
            try:
                psutil.Process(pid)
            except (psutil.NoSuchProcess, FileNotFoundError):
                inst.kvm_pid = None

    def _defer_delete(self, inst, error):
        """Leave a delete whose domain would not stop to the cleaner.

        An instance deleted from an error state skipped delete-wait above,
        so it is moved there now: delete-wait is what the cleaner looks
        for. delete-wait-error has no transition to delete-wait, so that
        instance stays as it is, still errored, with its disks and
        placement, for the operator to delete again.
        """
        self.log.with_fields({
            'instance': inst,
            'error': str(error),
        }).warning('Instance power off failed during delete, deferring '
                   'the delete to the cleaner')
        if (inst.state.value != Instance.STATE_DELETE_WAIT and
                Instance.STATE_DELETE_WAIT in
                (Instance.state_targets.get(inst.state.value) or ())):
            inst.state = Instance.STATE_DELETE_WAIT
        inst.add_event(
            EVENT_TYPE_AUDIT, 'delete deferred, domain still running',
            extra={'message': str(error)})

    def _network_in_use_on_node(self, n, inst):
        """Is this network still in use on this hypervisor?

        Asked immediately before the bridge and vxlan device are torn off
        this node, and never from a snapshot taken earlier.
        ``_instance_delete`` used to sample the whole set of networks the
        node's other instances used *before* ``inst.delete()``, which
        left that delete plus one ``update_dnsmasq()`` enqueue per
        network between the sample and the teardown. An interface hot
        plug, or an instance create landing here, attaches to one of
        those networks inside that window, and the teardown then removed
        the bridge from underneath a running domain (issue 4958).

        Two questions, in the order they become true during an attach.
        The records first: both attach paths write an active
        NetworkInterface row and the instance's placement before they
        call ``_apply_create_on_hypervisor``, so a read here sees an
        attach from the moment it is requested. Then the host gets a
        veto, which is the cross-check the stray vxlan reaper already
        applies before it mutates (``maintain._foreign_bridge_members``):
        a guest tap enslaved to the bridge is proof that a domain is
        attached right now, whatever the records say.

        A host which cannot be asked counts as in use. The two errors are
        not equal: a bridge left behind is reaped by a later maintain
        pass, while a bridge removed from a live domain is an outage
        which looks like the network going missing for no reason.
        """
        for i in Instances([this_node_filter], prefilter='active'):
            if str(i.uuid) == str(inst.uuid):
                continue
            for ni in i.interfaces:
                if str(ni.network_uuid) == str(n.uuid):
                    self.log.with_fields({
                        'network': n.uuid,
                        'instance': i.uuid,
                    }).debug('Another instance on this node uses this '
                             'network, leaving it on the hypervisor')
                    return True

        try:
            foreign = util_network.foreign_bridge_members(n.vxid)
        except Exception as e:
            util_exceptions.ignore_exception('node_inst_op', e)
            self.log.with_fields({
                'network': n.uuid,
            }).warning('Could not list the bridge members for this network, '
                       'leaving it on the hypervisor')
            return True

        if foreign:
            self.log.with_fields({
                'network': n.uuid,
                'enslaved': foreign,
            }).warning('Devices which are not ours are enslaved to the '
                       'bridge, leaving this network on the hypervisor')
            return True

        return False

    def _instance_delete(self, inst):
        with inst.get_lock(op='Instance delete', global_scope=False):
            # There are two delete state flows:
            #   - error transition states (preflight-error etc) to error
            #   - created to deleted

            # If the instance is deleted already, we're done here.
            if inst.state.value == Instance.STATE_DELETED:
                return

            # We don't need delete_wait for the error states as they're already
            # in a transition state.
            if inst.state.value not in Instance.ERROR_STATES:
                inst.state = Instance.STATE_DELETE_WAIT

            # Create list of networks used by instance. ``inst.interfaces``
            # is a live, instance-scoped query of network_interfaces, so an
            # instance which never got as far as being fully created (an
            # image fetch failure, for example) still reports whatever
            # interfaces it does have.
            interfaces = inst.interfaces
            instance_networks = []
            for ni in interfaces:
                if ni.network_uuid not in instance_networks:
                    instance_networks.append(ni.network_uuid)
            self.log.with_fields({
                'interfaces': interfaces,
                'networks': instance_networks
            }).debug('Instance networking before delete')

            # Stop the instance. A domain which is still running after this
            # must keep its disks, interfaces and placement, so the delete
            # stops here and leaves the instance in delete-wait. The
            # cleaner escalates a delete-wait instance's running domain and
            # enqueues the delete again once it has stopped, and that
            # delete then finds the interfaces and networks this one would
            # have cleaned up. Returning rather than raising matters: a
            # failed task moves the instance to delete-wait-error, which
            # the cleaner does not escalate.
            try:
                inst.power_off()
            except exceptions.InstancePowerOffFailed as e:
                self._defer_delete(inst, e)
                return

            # Delete the instance's interfaces
            for ni in interfaces:
                ni.delete()

            inst.delete()

            # Check each network used by the deleted instance. A failure
            # cleaning up one network must not abandon cleanup of the
            # others -- for a multi-homed instance that would leave the
            # remaining networks' bridge and vxlan devices behind as
            # strays (issue 4165). Record the first failure and re-raise
            # it once every network has been processed, so the operation
            # still lands in the error state.
            first_failure: Exception | None = None
            for network_uuid in instance_networks:
                try:
                    n = Network.from_db(network_uuid)
                    if not n:
                        continue

                    if n.state.value == Network.STATE_DELETE_WAIT:
                        continue

                    # dnsmasq config files live on the network node only,
                    # so invoking the worker's ``_apply_update_dnsmasq``
                    # method directly from this hypervisor mutates nothing
                    # useful. Enqueue a net_op instead so the network
                    # node's dispatcher picks up the stale lease prune
                    # after the instance is gone.
                    n.update_dnsmasq()

                    if (not config.NODE_IS_NETWORK_NODE and
                            not self._network_in_use_on_node(n, inst)):
                        # We are not the network node and the network is
                        # not used by any other instance on this
                        # hypervisor, therefore clean it up
                        self.log.with_fields({
                            'network': network_uuid,
                        }).debug('Last instance on host using this network, '
                                 'deleting on hypervisor')
                        BridgedVXLanNetwork(n)._apply_delete_on_hypervisor()

                except Exception as e:
                    util_exceptions.ignore_exception('node_inst_op', e)
                    self.log.with_fields({
                        'network': network_uuid,
                    }).error('Network cleanup failed during instance delete, '
                             'continuing with remaining networks')
                    if first_failure is None:
                        first_failure = e

            if first_failure is not None:
                raise first_failure
