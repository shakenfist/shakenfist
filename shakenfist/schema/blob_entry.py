# Pydantic schema for one named member of a blob container.
#
# This model is a DTO and nothing else: blob_entries is hand built in
# shakenfist.mariadb because pydantic_to_sqlalchemy_table() cannot
# express a column collation, and the name column needs one. So the
# column widths here are the declarations the API enforces, while the
# table's own widths come from the same two constants; nothing in this
# file builds a column.

from typing import Annotated

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import UUID4

from shakenfist.constants import BLOB_ENTRY_NAME_MAX_LENGTH
from shakenfist.constants import NAMESPACE_NAME_MAX_LENGTH


class BlobEntry(BaseModel):
    """Schema for a named member of a blob container in MariaDB.

    An entry names a byte range of one blob (the container) and says
    which blob holds those bytes already extracted (the member). The
    range may overlap another entry's or leave gaps: a container is a
    sparse description of bytes which already exist, not a definition
    of what they are.

    Table: blob_entries
    Primary key: (container_blob_uuid, namespace, name) -- compound

    The namespace is in the key because a name means something only in
    one tenant's view of a container, so two namespaces may each have
    their own entry called ``disk1.vmdk`` in the same container.

    Only the member is a reference *to* a blob. A container's own rows
    are not references to the container, so nothing here keeps a
    container alive; getting that backwards makes every container with
    entries permanently undeletable.

    Attributes:
        container_blob_uuid: The blob the range is read from.
        namespace: The namespace whose view this name belongs to.
        name: The name of the member within that view.
        member_blob_uuid: The blob holding the extracted range.
        offset: Where the member's bytes start in the container.
        length: How many bytes the member covers.
        created_at: Unix timestamp the entry was written.
    """

    model_config = ConfigDict(frozen=True)

    container_blob_uuid: UUID4
    namespace: Annotated[str, Field(max_length=NAMESPACE_NAME_MAX_LENGTH)]
    name: Annotated[str, Field(max_length=BLOB_ENTRY_NAME_MAX_LENGTH)]
    member_blob_uuid: UUID4
    offset: int
    length: int
    created_at: float
