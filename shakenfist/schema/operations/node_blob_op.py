from enum import Enum
from typing import ClassVar
from typing import List
from typing import Optional
from uuid import uuid4

from pydantic import BaseModel
from pydantic import field_serializer
from pydantic import Field
from pydantic import UUID4
from pydantic import ValidationError
from shakenfist_utilities import logs  # noreorder

from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation import _convert_deps
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations.baseclusteroperation import dependency
from shakenfist.schema.operations.util import enqueue_cluster_operation


LOG, HANDLER = logs.setup(__name__)


object_type = ObjectType.NODE_BLOB_OP
initial_version = 1
# Version 2 added the ensure_image_cache task. A blob fetched back onto a
# node is not by itself something an instance can start from, because the
# instance's disks chain to the transcode of the blob in the image cache
# rather than to the blob store copy, and nothing rebuilt that transcode
# once it was lost (issue 5279). A node running an older version of this
# schema refuses the operation rather than running only part of it, which
# is the loud failure rather than a silent half recovery.
current_version = 2


class model_tasks(Enum):
    verify_size_and_checksum = 1
    ensure_local = 2
    ensure_image_cache = 3


class model(BaseModel):
    target_fields: ClassVar[dict[str, ObjectType]] = {
        'blob_uuid': ObjectType.BLOB,
    }

    # Tasks that only observe their blob. The ClassVar annotation is
    # required: without it pydantic makes this a field and
    # is_observational() sees nothing. See "When is a task observational?"
    # in docs/developer_guide/database_internals.md.
    observational_tasks: ClassVar[frozenset[model_tasks]] = frozenset({
        # Measures a replica and records hashes. On a mismatch it drops
        # this node's replica, which corrects a location record that was
        # already false. The blob checksum endpoint also enqueues it for a
        # user waiting on a hash, but that caller polls the endpoint for
        # the hash rather than the operation.
        #
        # The blob gate this classification asked to be revisited for now
        # exists: both blob reapers refuse to delete a blob with a pending
        # mutating operation against it (issue 5182). The classification
        # stands. A verification measures a replica of a blob which
        # already has its data and its references; it is not the thing
        # which will attach a missing reference, so it has no business
        # holding an otherwise unreferenced blob alive -- and because it
        # is scheduled against every replica on a cadence, counting it
        # would stop the reaper reclaiming anything.
        model_tasks.verify_size_and_checksum,
    })

    uuid: UUID4
    node_uuid: UUID4
    blob_uuid: UUID4
    priority: PRIORITY
    request_id: Optional[str]
    tasks: List[model_tasks]
    depends_on: Optional[List[dependency]]
    runs_after: Optional[List[dependency]]
    version: int = Field(ge=initial_version, le=current_version)

    @field_serializer('priority')
    def serialize_priority(self, priority: PRIORITY, _info):
        return priority.name

    @field_serializer('tasks')
    def serialize_tasks(self, tasks: List[model_tasks], _info):
        return [t.name for t in tasks]


def create_and_enqueue(node_uuid, blob_uuid, tasks, priority, request_id=None,
                       depends_on=None, runs_after=None):
    operation_uuid = str(uuid4())

    try:
        runs_after_as_deps = _convert_deps(runs_after)
        m = model(
            uuid=operation_uuid,
            node_uuid=node_uuid,
            blob_uuid=blob_uuid,
            priority=priority,
            request_id=request_id,
            tasks=tasks,
            depends_on=depends_on,
            runs_after=runs_after_as_deps,
            version=current_version
        )
    except ValidationError as exc:
        LOG.with_fields({
            'uuid': operation_uuid,
            'node_uuid': node_uuid,
            'blob_uuid': blob_uuid,
            'priority': priority,
            'request_id': request_id,
            'tasks': tasks,
            'depends_on': depends_on,
            'runs_after': runs_after,
            'version': current_version
        }).error(f'schema validation error: {exc}')
        raise exc

    enqueue_cluster_operation(
        object_type, m.model_dump(mode='json'), model_class=model)

    return object_type, operation_uuid
