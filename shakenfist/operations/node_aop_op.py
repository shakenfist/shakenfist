from shakenfist_utilities import logs  # noreorder

from shakenfist.blob import Blob
from shakenfist.schema.operations import node_aop_op as schema
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import BaseOperationException
from shakenfist.util import exceptions as util_exceptions


LOG, HANDLER = logs.setup(__name__)


class NodeAgentopOpException(BaseOperationException):
    def __init__(self, op, message):
        super().__init__(message)
        self.op_type = op.object_type
        self.op_uuid = op.uuid
        self.node_uuid = op.node_uuid
        self.agentoperation_uuid = op.agentoperation_uuid


class NoSuchTask(NodeAgentopOpException):
    def __init__(self, op, task):
        super().__init__(op, f'no such task {task}')


class NodeAgentopOp(BaseClusterOperation):
    object_type = schema.object_type
    initial_version = schema.initial_version
    current_version = schema.current_version

    def __init__(self, static_values):
        self.upgrade(static_values)
        super().__init__(static_values, schema)

        self.__node_uuid = static_values['node_uuid']
        self.__agentoperation_uuid = static_values['agentoperation_uuid']
        self.__instance_uuid = static_values['instance_uuid']

        self.log = LOG.with_fields({
            'operation_type': self.object_type,
            'operation_uuid': self.uuid,
            'node_uuid': self.node_uuid,
            'agentoperation_uuid': self.agentoperation_uuid,
            'instance_uuid': self.instance_uuid,
            'tasks': self.tasks
        })

    @classmethod
    def _upgrade_step_1_to_2(cls, static_values):
        # Version 2 added instance_uuid, so that the preflight targets the
        # instance its agent operation runs on and a delete of that
        # instance cancels it. Target rows are written at enqueue, so a
        # version 1 row gains no instance target here; the value is
        # recovered from the agent operation so that the view is
        # truthful, and is None if the agent operation has gone.
        aop = AgentOperation.from_db(
            static_values['agentoperation_uuid'], suppress_failure_audit=True)
        static_values['instance_uuid'] = (
            str(aop.instance_uuid) if aop else None)

    # Static values
    @property
    def node_uuid(self):
        return self.__node_uuid

    @property
    def agentoperation_uuid(self):
        return self.__agentoperation_uuid

    @property
    def instance_uuid(self):
        return self.__instance_uuid

    # API
    def external_view(self):
        retval = super().external_view()
        retval.update({
            'node_uuid': self.node_uuid,
            'agentoperation_uuid': self.agentoperation_uuid,
            'instance_uuid': self.instance_uuid
        })
        return retval

    # Tasks
    def dispatch_task(self, task):
        if task not in schema.model_tasks:
            self.log.warning(f'Task {task} not in {schema.model_tasks}')
            raise NoSuchTask(self, task)

        aop = AgentOperation.from_db(self.agentoperation_uuid)
        if not aop:
            # A missing agent operation is an outcome and not a failure,
            # and the outcome is recorded here rather than raised (issue
            # 5507). Preflight is the only task and it promotes the agent
            # operation, which a missing one cannot satisfy, so the base
            # class's empty classification stands. See
            # BaseClusterOperation.end_for_missing_target().
            self.end_for_missing_target(
                task, 'agent operation', self.agentoperation_uuid)
            return

        try:
            self.__getattribute__(f'_{task.name}')(aop)
        except Exception as e:
            util_exceptions.ignore_exception('node_aop_op', e)
            self.enter_error_state(
                NodeAgentopOp.STATE_ERROR,
                f'{task.name} task raised {e.__class__.__name__}: {e}')
            aop.fail(f'{task.name} task raised an exception')

    def _preflight(self, aop):
        """Promote an agent operation from preflight to queued.

        This is a deadline enforcement point. Preflight's
        ensure_local() copy is the longest pre-queue delay in the
        system, and a deadline runs from when the REST request was
        received, so it is precisely the wait a deadline exists to
        count. Expiring here does not fail this cluster operation:
        the operation ran out of the caller's budget, which is not a
        preflight failure.
        """
        if aop.state.value != AgentOperation.STATE_PREFLIGHT:
            return

        if aop.deadline_passed():
            aop.expire('the operation deadline passed before preflight',
                       AgentOperation.EXPIRY_REASON_DEADLINE)
            return

        for command in aop.commands:
            if command['command'] == 'put-blob':
                b = Blob.from_db(command['blob_uuid'])
                if not b:
                    self.enter_error_state(
                        NodeAgentopOp.STATE_ERROR,
                        'preflight failure, blob missing: '
                        f'{command["blob_uuid"]}')
                    aop.fail('preflight failure, blob missing: '
                             f'{command["blob_uuid"]}')
                    return
                b.ensure_local()

                # Checked before the state re-read below, because an
                # operation expired here is no longer in preflight and
                # would otherwise be swallowed by that guard with no
                # explanation recorded anywhere.
                if aop.deadline_passed():
                    aop.expire(
                        'the operation deadline passed during preflight',
                        AgentOperation.EXPIRY_REASON_DEADLINE)
                    return

                # This agent operation could have been deleted while we copied
                # this blob?
                if aop.state.value != AgentOperation.STATE_PREFLIGHT:
                    return

        aop.state = AgentOperation.STATE_QUEUED
