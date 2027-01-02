from shakenfist_utilities import logs  # noreorder

from shakenfist import mariadb
from shakenfist.schema.operations import net_macaddr_ip_op as schema
from shakenfist.network.bridged_vxlan_network import BridgedVXLanNetwork
from shakenfist.network.network import Network
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import BaseOperationException
from shakenfist.operations.error_report import ErrorReport
from shakenfist.util import exceptions as util_exceptions


LOG, HANDLER = logs.setup(__name__)


class NetMacaddrIPOpException(BaseOperationException):
    def __init__(self, op, message):
        super().__init__(message)
        self.op_type = op.object_type
        self.op_uuid = op.uuid
        self.network_uuid = op.network_uuid
        self.mac_address = op.mac_address
        self.ip = op.ip


class NoSuchTask(NetMacaddrIPOpException):
    def __init__(self, op, task):
        super().__init__(op, f'no such task {task}')


class NetMacaddrIPOp(BaseClusterOperation):
    object_type = schema.object_type
    initial_version = schema.initial_version
    current_version = schema.current_version

    # A lease lives in the dnsmasq configuration of a network, and the
    # network's teardown removes that configuration wholesale, so a
    # removal whose network is gone has the end state it asked for.
    tasks_satisfied_by_missing_target = frozenset({
        schema.model_tasks.remove_dhcp_lease})

    def __init__(self, static_values):
        self.upgrade(static_values)
        super().__init__(static_values, schema)

        self.__network_uuid = static_values['network_uuid']
        self.__mac_address = static_values['mac_address']
        self.__ip = static_values['ip']

        self.log = LOG.with_fields({
            'operation_type': self.object_type,
            'operation_uuid': self.uuid,
            'network_uuid': self.network_uuid,
            'mac_address': self.mac_address,
            'ip': self.ip,
            'tasks': self.tasks
        })

    # Static values
    @property
    def network_uuid(self):
        return self.__network_uuid

    @property
    def mac_address(self):
        return self.__mac_address

    @property
    def ip(self):
        return self.__ip

    # API
    def external_view(self):
        retval = super().external_view()
        retval.update({
            'network_uuid': self.network_uuid,
            'mac_address': self.mac_address,
            'ip': self.ip
        })
        return retval

    # Tasks
    def dispatch_task(self, task):
        if task not in schema.model_tasks:
            self.log.warning(f'Task {task} not in {schema.model_tasks}')
            raise NoSuchTask(self, task)

        n = Network.from_db(self.network_uuid)
        if not n:
            # A missing network is an outcome and not a failure, and the
            # outcome is recorded here rather than raised (issue 5507).
            # See BaseClusterOperation.end_for_missing_target().
            self.end_for_missing_target(task, 'network', self.network_uuid)
            return

        try:
            self.__getattribute__(f'_{task.name}')(n)
        except Exception as e:
            util_exceptions.ignore_exception('net_macaddr_ip_op', e)
            mariadb.set_cluster_operation_error(
                str(self.uuid), ErrorReport.from_exception(e))
            self.enter_error_state(
                NetMacaddrIPOp.STATE_ERROR,
                f'{task.name} task raised {e.__class__.__name__}: {e}')

    def _remove_dhcp_lease(self, n):
        if n.is_dead():
            # The network has been deleted (or is on its way out)
            # between this op being enqueued and now. Its dnsmasq is
            # going with it, so the lease no longer needs explicit
            # removal -- this is a benign teardown race, not an error.
            # Returning here lets dispatch_task mark the op complete
            # rather than routing through ignore_exception, which
            # would write a traceback to syslog and trip the CI
            # forbidden-string checks.
            self.log.info('Network is dead; skipping DHCP lease removal')
            return

        BridgedVXLanNetwork(n)._apply_remove_dhcp_lease(
            self.ip, self.mac_address)
