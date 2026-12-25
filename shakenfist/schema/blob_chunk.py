# Pydantic schema for the positional chunk list of a composite blob.
#
# This model is the table source: pydantic_to_sqlalchemy_table() builds
# blob_chunks from it, which keeps _check_table_limits() running over
# the table in the unit suite. It can be builder-made because it has no
# text column and so no collation to declare, which is one of the
# reasons chunks and entries are separate tables.

from typing import Annotated

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import UUID4

from shakenfist.schema.sqlalchemy import SQLIndex
from shakenfist.schema.sqlalchemy import SQLNativeUUID


class BlobChunk(BaseModel):
    """Schema for one chunk of a composite blob in MariaDB.

    A chunk row says that a run of one blob's bytes, starting at a byte
    offset, is another blob. The rows of one blob tile it exactly: a gap
    or an overlap is corruption, not a legal sparse description. That is
    the difference between this table and ``blob_entries``, where gaps
    and overlaps are both ordinary.

    Table: blob_chunks
    Primary key: (blob_uuid, offset) -- compound, declared in mariadb.py
    Index: chunk_blob_uuid, for the reverse lookup

    The key is the offset rather than an abstract position because the
    offset *is* the position: a read at byte N is then one backwards
    index seek rather than a prefix sum over every preceding row, the
    list arrives in order without the caller sorting it, and the
    ordering is numeric so the "10" before "2" trap cannot arise.

    The reverse index is not optional. A blob's reference count has to
    include the chunk lists which name it, and that term is a lookup by
    chunk_blob_uuid taken on every deletion decision; served by a table
    scan it would sit on the cluster daemon reaper's hot path.

    Attributes:
        blob_uuid: The composite blob this chunk belongs to.
        offset: Where this chunk starts in the composite blob's bytes.
        length: How many bytes of the composite blob this chunk covers.
        chunk_blob_uuid: The blob holding those bytes.
    """

    model_config = ConfigDict(frozen=True)

    blob_uuid: Annotated[UUID4, SQLNativeUUID()]
    offset: int
    length: int
    chunk_blob_uuid: Annotated[UUID4, SQLNativeUUID(), SQLIndex()]
