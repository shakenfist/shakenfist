# Pydantic schema for NamespaceKey mutable attributes in MariaDB.
#
# This schema defines the structure for storing NamespaceKey mutable
# attributes. These are the values that change during the lifetime of
# a key: the hash and nonce change when the key is rotated, and expiry
# / scopes / provenance are all mutable policy.
#
# This model serves as both:
# 1. The source of truth for the namespace_key_attributes table schema
# 2. A typed data transfer object for NamespaceKey attributes

from typing import Annotated
from typing import Any
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import SecretStr
from pydantic import UUID4

from shakenfist.schema.sqlalchemy import SQLNativeUUID


class NamespaceKeyAttributesData(BaseModel):
    """Schema for NamespaceKey mutable attributes in MariaDB.

    Table: namespace_key_attributes
    Primary key: uuid (references namespace_keys.uuid)

    Attributes:
        uuid: The NamespaceKey's unique identifier (FK to
            namespace_keys).
        key: The base64-encoded hash of the key's secret. Never
            the plaintext, and never exposed by external_view(). A
            SecretStr, so stringifying it anywhere -- an f-string, a
            log line, an event's extra dict -- yields asterisks rather
            than the hash. Read the real value with
            .get_secret_value(), which is deliberately conspicuous.
        nonce: The nonce embedded in tokens minted from this key.
            Rotating the key changes the nonce, which invalidates
            every outstanding token that referenced the old one. Also
            a SecretStr: publishing a nonce tells a reader which of
            their captured tokens are still live and confirms no
            rotation has happened, so it is a secret in its own right.
        expiry: Nullable epoch seconds after which the key may no
            longer mint or validate tokens. NULL means the key never
            expires.
        scopes: Nullable JSON list of scope strings. NULL means
            unscoped, and mints a wildcard token; an empty list grants
            nothing. The vocabulary is in external_api/scopes.py.
        provenance: Nullable JSON dict recording where the key came
            from. Written by the federated token exchange (the
            mapping-rule reference and the satisfied claims); NULL for
            keys an operator created directly.
    """

    # NOTE: Not frozen - attributes are mutable
    model_config = ConfigDict(frozen=False)

    # The NamespaceKey's UUID - primary key
    uuid: Annotated[UUID4, SQLNativeUUID()]

    # Base64-encoded hash of the key secret -- bcrypt or SHA-256
    # depending on where the secret came from, see
    # namespace_key.hash_secret(). Both forms are ASCII and well short
    # of this length. SecretStr maps to the same VARCHAR(255) a plain
    # str does (see PYTHON_TO_SQLALCHEMY in schema/sqlalchemy.py), so
    # this is a Python-side type change with no schema consequence --
    # the table is still at version 1.
    key: Annotated[SecretStr, Field(max_length=255)]

    # Nonce, compared on every token validation
    nonce: Annotated[SecretStr, Field(max_length=255)]

    # Nullable epoch seconds; NULL means "never expires"
    expiry: Optional[float] = None

    # Nullable JSON list of scopes; NULL means unscoped (wildcard)
    scopes: Optional[list[str]] = None

    # Nullable JSON dict of provenance metadata
    provenance: Optional[dict[str, Any]] = None
