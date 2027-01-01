import os
import time
from uuid import uuid4

from shakenfist_utilities import logs  # noreorder

from shakenfist.blob import Blob
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_STATUS
from shakenfist.schema.operations import imgcache_op as schema
from shakenfist.eventlog import add_event_multi
from shakenfist.exceptions import BlobDeleted
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import BaseOperationException
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general


LOG, HANDLER = logs.setup(__name__)


class ImageCacheOpException(BaseOperationException):
    def __init__(self, op, message):
        super().__init__(message)
        self.op_type = op.object_type
        self.op_uuid = op.uuid
        self.node_uuid = op.node_uuid
        self.blob_uuid = op.blob_uuid
        self.cache_path = op.cache_path
        self.transcode_description = op.transcode_description


class NoSuchTask(ImageCacheOpException):
    def __init__(self, op, task):
        super().__init__(op, f'no such task {task}')


class ImageCacheOp(BaseClusterOperation):
    object_type = schema.object_type
    initial_version = schema.initial_version
    current_version = schema.current_version

    def __init__(self, static_values):
        self.upgrade(static_values)
        super().__init__(static_values, schema)

        self.__node_uuid = static_values['node_uuid']
        self.__blob_uuid = static_values['blob_uuid']
        self.__cache_path = static_values['cache_path']
        self.__transcode_description = static_values['transcode_description']

        self.log = LOG.with_fields({
            'operation_type': self.object_type,
            'operation_uuid': self.uuid,
            'node_uuid': self.node_uuid,
            'blob_uuid': self.blob_uuid,
            'cache_path': self.cache_path,
            'transcode_description': self.transcode_description,
            'tasks': self.tasks
        })

    # Static values
    @property
    def node_uuid(self):
        return self.__node_uuid

    @property
    def blob_uuid(self):
        return self.__blob_uuid

    @property
    def cache_path(self):
        return self.__cache_path

    @property
    def transcode_description(self):
        return self.__transcode_description

    # API
    def external_view(self):
        retval = super().external_view()
        retval.update({
            'node_uuid': self.node_uuid,
            'blob_uuid': self.blob_uuid,
            'cache_path': self.cache_path,
            'transcode_description': self.transcode_description
        })
        return retval

    # Tasks
    def dispatch_task(self, task):
        if task not in schema.model_tasks:
            self.log.warning(f'Task {task} not in {schema.model_tasks}')
            raise NoSuchTask(self, task)

        b = Blob.from_db(self.blob_uuid)
        if not b:
            # Nothing here is satisfied by a missing blob: both tasks
            # read the cached image the blob names. See
            # BaseClusterOperation.end_for_missing_target().
            self.end_for_missing_target(task, 'blob', self.blob_uuid)
            return
        if b.state.value != Blob.STATE_CREATED:
            self.enter_error_state(
                ImageCacheOp.STATE_ERROR,
                f'blob {self.blob_uuid} is in state {b.state.value}, not '
                f'{Blob.STATE_CREATED}')
            return

        if not os.path.exists(self.cache_path):
            self.enter_error_state(
                ImageCacheOp.STATE_ERROR,
                f'cached image {self.cache_path} is missing from this node')
            return

        try:
            self.__getattribute__(f'_{task.name}')(b)
        except Exception as e:
            util_exceptions.ignore_exception('imgcache_op', e)
            self.enter_error_state(
                ImageCacheOp.STATE_ERROR,
                f'{task.name} task raised {e.__class__.__name__}: {e}')

    def _archive_transcode(self, b):
        try:
            transcode_blob_uuid = str(uuid4())
            transcode_blob_path = Blob.ensure_filepath(transcode_blob_uuid)
            util_general.link_or_copy(self.cache_path, transcode_blob_path)
            st = os.stat(transcode_blob_path)

            transcode_blob = Blob.new(
                transcode_blob_uuid, time.time(), time.time())
            transcode_blob.size = st.st_size
            transcode_blob.state = Blob.STATE_CREATED
            transcode_blob.observe()
            transcode_blob.verify_checksum()

            if b.add_transcode(self.transcode_description, transcode_blob_uuid):
                transcode_blob.request_replication()
                add_event_multi(
                    EVENT_TYPE_AUDIT,
                    [b, transcode_blob],
                    'recorded transcode',
                    extra={
                        'description': self.transcode_description
                    }
                )
            else:
                # We get a false back if someone else beat us and
                # has already recorded the same transcoding. In
                # that case just delete our attempt.
                add_event_multi(
                    EVENT_TYPE_STATUS,
                    [b, transcode_blob],
                    'lost the transcode race!')
                transcode_blob.state = Blob.STATE_DELETED

        except BlobDeleted:
            add_event_multi(
                EVENT_TYPE_STATUS,
                [b, transcode_blob],
                'transcode blob deleted, perhaps parent blob was reaped?')
