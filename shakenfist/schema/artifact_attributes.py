# Pydantic schema for artifact attributes storage in MariaDB.
#
# This schema defines the structure for storing artifact mutable attributes.
# Attributes are values that can change during the artifact's lifetime,
# unlike static values which are immutable after creation.
#
# This is separate from ArtifactData (static values) per the architecture
# decision to keep mutable and immutable data in separate tables.
# See docs/operator_guide/database.md for the rationale.
#
# This model serves as both:
# 1. The source of truth for the artifact_attributes table schema
# 2. A typed data transfer object for artifact attributes

from typing import Annotated

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import UUID4

from shakenfist.schema.sqlalchemy import SQLIndex
from shakenfist.schema.sqlalchemy import SQLNativeUUID


class ArtifactAttributesData(BaseModel):
    """Schema for artifact attributes in MariaDB.

    This model represents the mutable attributes for an artifact object.
    Unlike ArtifactData (static values), these can be updated after
    creation.

    Table: artifact_attributes
    Primary key: uuid (references artifacts.uuid)

    Attributes:
        uuid: The artifact's unique identifier (references artifacts.uuid).
        max_versions: Maximum number of versions to keep.
        shared: Whether the artifact is shared across namespaces.
        highest_index: The current highest version index number.
        fetch_progress: Bytes received so far by the external fetch most
            recently in flight for this artifact.
    """

    # NOTE: Not frozen - attributes are mutable
    model_config = ConfigDict(frozen=False)

    # Primary key - references artifacts.uuid
    uuid: Annotated[UUID4, SQLNativeUUID()]

    # Maximum number of versions to retain (0 = use default)
    max_versions: int = 0

    # Whether this artifact is shared with other namespaces
    shared: Annotated[bool, SQLIndex()] = False

    # The current highest version index number
    highest_index: int = 0

    # How many bytes the external HTTP fetch most recently in flight for
    # this artifact has received. Written by blob.http_fetch() at the
    # cadence it already heartbeats last_used at (every ten percent, or
    # every thirty seconds of flowing data), and read by
    # ArtifactFetchOp.progress_token() so that a dependant can tell a
    # slow mirror from a dead one (issue 5272). An intra-cluster
    # replication has a blob_transfers row to read instead and does not
    # write here.
    #
    # It is a progress signal, not a size: it is compared with itself
    # between two reads and never interpreted. The value a completed or
    # abandoned fetch left behind is deliberately not cleared -- a
    # dependant only treats a token as progress when it *changes*, so a
    # stale figure reads as silence, while clearing it would make a
    # finished download look like a fetch which went backwards.
    fetch_progress: int = 0
