# Blob Storage Roadmap

This document describes the planned evolution of Shaken Fist's blob storage system, from the current etcd-based hash tracking to a fully content-addressable, deduplicated storage layer with support for content-defined chunking.

## Vision

The end state is a storage system where:

- **Content-addressable**: Blobs can be looked up by hash in O(1) time
- **Deduplicated**: Identical content is stored once, regardless of how many blobs reference it
- **Chunked**: Large blobs are broken into content-defined chunks that can be shared across blobs
- **Efficient**: Hash lookups, duplicate detection, and verification are all database-indexed operations

```
End state architecture:

Instance → Blob A (composite) → [Chunk1, Chunk2, Chunk3]
Artifact → Blob B (composite) → [Chunk1, Chunk4, Chunk5]
                                    ↑
                            Shared chunk (stored once)
```

## The state before any changes

Before this work, blob storage had several limitations:

- **Hash storage in etcd**: Hashes stored at `attribute/blob/{uuid}/checksums` with O(n) lookup
- **No deduplication**: Two users uploading identical content get two copies on disk
- **Separate tracking systems**: Hashes in etcd, locations in `object_references` table
- **Brute-force hash lookup**: Finding a blob by hash iterates through ALL blobs

Key code locations:
- Hash verification: `shakenfist/blob.py:915-977`
- Hash lookup API: `shakenfist/external_api/blob.py:345-358`
- Scheduled verification: `shakenfist/daemons/cluster/scheduled_tasks.py:95-111`

## Roadmap

The `Merged` line under each phase records what put that phase on `develop`, so that phase 4's
audit has a range to read once the phases have merged and a diff against `develop` is empty. The
phase 1 entry was reconstructed after the fact, from the merged pull request list cross-checked
against the first-parent history rather than from a path-filtered `git log`. Each SHA is the merge
commit of the pull request named beside it, so `<sha>^1..<sha>` is the whole of what that pull
request landed. Phase 1 took three: #2929 added the migration framework, #2930 the hash storage
itself, and #3089 finished the residual etcd usage in the scheduled tasks.

### Phase 1: Hash Tracking in MariaDB

**Goal**: Move hash storage from etcd to MariaDB with proper indexes, enabling O(1) hash lookups.

**Status**: Complete

**Merged**: `5b1483be2` (#2929), `47ccb2d4a` (#2930), `3c413ddc4` (#3089)

**Prerequisites**: PLAN-reference-counts.md (COMPLETE)

**What it enables**:
- O(1) "find blob by hash" queries via the `(algorithm, hash_value)` index
- Proper separation of hash values from verification metadata
- Foundation for duplicate detection in Phase 2
- Room in the `algorithm` column for additional hash algorithms (BLAKE3, etc.), though adding one
  is not only a schema question: see phase 3's note

#### Schema

```sql
CREATE TABLE blob_hashes (
    blob_uuid UUID NOT NULL,
    node VARCHAR(255) NOT NULL,
    algorithm VARCHAR(32) NOT NULL,
    hash_value VARCHAR(256) NOT NULL,
    file_size BIGINT NOT NULL,
    computed_at TIMESTAMP NOT NULL,
    last_verified_at TIMESTAMP NOT NULL,
    verification_status VARCHAR(16) NOT NULL DEFAULT 'pending',
    error_message TEXT,
    PRIMARY KEY (blob_uuid, node, algorithm),
    INDEX idx_blob_status (blob_uuid, verification_status),
    INDEX idx_node (node),
    INDEX idx_last_verified (last_verified_at),
    INDEX idx_status (verification_status),
    INDEX idx_hash_lookup (algorithm, hash_value)
);
```

!!! note "The index names above are not the names that were built"

    This block is the design sketch, kept as history. The table is declared as a Pydantic model
    (`shakenfist/schema/blob_hash.py:21`) and the indexes come from its `sql_indexes` config
    (`:47-58`), which `pydantic_to_sqlalchemy_table()` names `idx_{table}_{columns}`
    (`shakenfist/schema/sqlalchemy.py:703`). So the index that serves the hash lookup is
    `idx_blob_hashes_algorithm_hash_value`, not `idx_hash_lookup`. The name `idx_hash_lookup`
    was never created in any database: it survives only in this document and in five code
    comments (`mariadb.py:3921`, `:10067`, `:11099`, `schema/blob_hash.py:5`,
    `external_api/blob.py:437`). Correcting those comments is a cleanup this roadmap has not
    taken; it is recorded under Future work.

#### Migration Strategy

Hard cutover using `sf-client migrate-checksums-to-mariadb`:

1. Run migration command to copy existing checksums from etcd to MariaDB
2. Deploy updated code that reads/writes only to MariaDB
3. Delete old `checksums` attributes from etcd

The migration command is idempotent and can be run multiple times safely.

#### Implementation Steps

1. Create Pydantic schema for BlobHash
2. Add MariaDB table and access functions (following `object_references` patterns)
3. Add gRPC handlers in database daemon
4. Create migration command
5. Update `verify_checksum()` to write to MariaDB
6. Update `checksums` property to read from MariaDB
7. Remove etcd checksum code

---

### Phase 2: Composite Blobs and Lazy Deduplication

**Goal**: Enable storage deduplication by converting duplicate blobs to composites that reference shared content.

**Status**: Not started

**Merged**: —

**Prerequisites**: Phase 1 (the `blob_hashes` table and its `(algorithm, hash_value)` index). The
parts-table shape this phase was blocked on has been decided: it belonged to
[blobs as containers](PLAN-blob-containers.md) open question 1, that plan's phase 0 decisions pass
ran on 2026-12-03, and the answer is written into *Chunk Storage* below. Chunks get their own
`blob_chunks` table rather than `object_references` rows, so this phase can now be planned. One
thing it should settle before it is: the ownership question under *Open Questions*, which the
decisions pass deliberately did not answer.
[#5181](https://github.com/shakenfist/shakenfist/issues/5181) is no longer a prerequisite of
either plan. It is fixed — `_direct_count_references_to()` raises `DatabaseUnavailable` rather
than answering a failed read with a number, landed as `b65a784abc` (#5212) on 2026-12-08 — so the
hold is discharged rather than merely satisfied, and this phase should not be re-planned around
it.

**What it enables**:
- Storage savings when identical content is uploaded multiple times
- Incremental deduplication (happens lazily, no big migration)
- Foundation for content-defined chunking in Phase 3

#### Key Concept: Composite Blobs

Add a `type` field to blobs: `content` (default) or `composite`. A composite blob's content is defined by references to other blobs (chunks).

```
Before deduplication:
  Blob A (type=content, 10GB file)  ←── Instance disk
  Blob B (type=content, 10GB file)  ←── Artifact index
  # Identical content, stored twice

After lazy dedup detects A.hash == B.hash:
  Blob A (type=composite) → [C]     ←── Instance disk (resolves to C)
  Blob B (type=composite) → [C]     ←── Artifact index (resolves to C)
  Blob C (type=content, 10GB file)  ←── System-owned content blob
  # Only one copy on disk
```

#### Ownership Model

!!! danger "This section describes an ownership model that does not exist, and inventing one is the
    largest single piece of work in this phase"

    Blobs have no namespace and no owner today, by design. `BlobData`
    (`shakenfist/schema/blob_data.py`) carries uuid, modified, fetched_at and version, and nothing
    else; `docs/developer_guide/authentication.md:36-42` states the rule plainly — blobs are not
    within namespaces, and knowing a blob's UUID implies you can access it. Ownership and
    permissions live on the artifacts, instances and labels that *reference* blobs. The word
    "system" in this codebase is a request-namespace identity used to widen what an API response
    shows (`blob.py:302`, `artifact.py:318`), not a thing that owns bytes.

    So "system-owned content blob" and "user-owned composite" are not a use of existing
    machinery. They would give blobs their first ownership concept, and that change lands on the
    authentication model rather than on blob storage. Treat what follows as a sketch of a
    direction to be decided, not as a description of how it will work. Whether deduplication needs
    blob ownership at all is itself open: content is already shared across namespaces today, via
    artifacts that reference the same blob, without any blob-level owner.

The sketch, retained for the shape of the argument:

- When User A uploads content, system creates content blob C (system-owned) and composite blob A (user-owned) pointing to C
- When User B uploads identical content, system reuses C and creates composite blob B (user-owned) pointing to C
- When User A deletes blob A, composite A is deleted, C's ref_count decreases
- Content blob C only deleted when ref_count hits 0 (no composites reference it)

The intent is to separate user identity and permissions (on composite blobs) from content storage
(on content blobs). The last two bullets are the parts that already work: `Blob.ref_count`
(`blob.py:454-465`) is computed live from `object_references` and excludes only `BLOB_LOCATION`, so
a new reference type counts towards it without further change, and a blob's transition to
`STATE_DELETED` calls `_remove_references_held()` (`blob.py:703-712`), which drops every reference
it held. Note that a `blob_chunks` table is not a reference type, so this phase has to add a chunk
term to the count itself — in `_direct_count_references_to` (`mariadb.py:9768`) and nowhere else,
which is the containers plan's own rule and the whole of its rolling-upgrade answer.

One exposure remains: `count_references_to` returns 0 on a database error
(`mariadb.py:10914`), and a content blob referenced only by chunks has no artifact refreshing its
`last_used`, so a single failed count followed by the 300 second grace period would delete it. The
two reapers are `daemons/cluster/main.py:451-466` and
`daemons/cluster/scheduled_tasks.py:647-662`. That is now filed as
[#5181](https://github.com/shakenfist/shakenfist/issues/5181), which found four sites rather than
two, and it is fixed outside both plans precisely so that neither has to land before it is safe.

#### How Deduplication Works

1. Lazy hashing computes hashes for blobs (existing behavior)
2. The `(algorithm, hash_value)` index finds blobs with matching hashes
3. Create system-owned content blob (or reuse existing)
4. Convert user blobs to composites pointing to content blob
5. Delete duplicate files, keep only one copy

Steps 1 and 2 lean on less than they appear to. Hashing exists, but it is a periodic
re-verification of whole blobs, not a duplicate-detection pass: the cluster sweep
(`daemons/cluster/scheduled_tasks.py:589-740`) queues a `verify_size_and_checksum` operation per
*location* when that node's sha512 row is older than `CHECKSUM_VERIFICATION_FREQUENCY`, and
`blob_hashes` is keyed on `(blob_uuid, node, algorithm)`, so a blob with N replicas has N rows per
algorithm. A duplicate-detection pass has to decide whether it requires agreement between nodes
before it will collapse two blobs into one. The lookup is also single-row: `find_blob_by_hash`
(`mariadb.py:11096`, direct version `:10061-10091`) is `WHERE algorithm=? AND hash_value=? AND
verification_status='valid' LIMIT 1`, with one caller, the `/blob_checksums/<algorithm>/<hash>`
endpoint (`external_api/blob.py:437`). Finding *all* blobs sharing a hash is a new query.

That new query is also what the containers plan's server-side extraction would have needed, and it
is why that plan declined by-hash reuse rather than deferring it: extraction reuses a member blob
only when the request matches an existing `(container, offset, length)` exactly, which needs no
hash at all, and it will not grow a by-hash path. So this phase should design lazy deduplication
without assuming an extraction path has pre-empted any of it. If this phase lands a working "every
blob with this hash" query with an agreement rule, extraction becomes a caller of that machinery
rather than a second implementation of it.

#### Chunk Storage

**Decided on 2026-12-03, jointly with [blobs as containers](PLAN-blob-containers.md), whose open
question 1 this was. Chunks get a table of their own, `blob_chunks`, and not `object_references`
rows — and not a shared "blob parts" table with the containers plan's named entries either. Two
tables, which share an arithmetic and nothing else.**

```sql
CREATE TABLE blob_chunks (
    blob_uuid CHAR(32) NOT NULL,       -- the composite
    `offset` BIGINT NOT NULL,          -- where this chunk starts in the composite
    length BIGINT NOT NULL,
    chunk_blob_uuid CHAR(32) NOT NULL, -- the content blob holding the bytes
    PRIMARY KEY (blob_uuid, `offset`),
    INDEX (chunk_blob_uuid)            -- the reverse lookup
);
-- The index names are generated idx_{table}_{columns}, as the phase 1 note
-- above records, so do not write one into a comment.
```

The key costs 128 + 8 = 136 bytes of InnoDB's 3,072 (`MAX_INDEX_KEY_BYTES`,
`schema/sqlalchemy.py:328`), confirmed by running the schema builder's own `_check_table_limits()`
over a throwaway model rather than by arithmetic alone. The reasons that bear on *this* phase
rather than on the containers plan:

- **A repeated chunk records correctly.** Each position is its own row, so a composite holding the
  same content blob at two offsets — which disk images do constantly, in runs of zeros — stores
  both. That is the failure the warning box below describes, and it is the whole reason this
  decision was needed.
- **Keyed on the byte offset, deliberately, not on an abstract position.** The offset *is* the
  position and it is monotonic, so a read at byte N is one backwards index seek
  (`WHERE blob_uuid=? AND offset <= N ORDER BY offset DESC LIMIT 1`) rather than a prefix sum over
  the whole list. This also kills the two smaller complaints in the warning box outright: the list
  needs no sorting by the caller because the key orders it, and the `"10"` sorts before `"2"`
  problem cannot arise because the column is a `BIGINT`.
- **The tiling invariant becomes checkable in SQL.** "The rows of X cover X exactly, once" is
  expressible against offsets and lengths; it is not expressible against an abstract position
  without a prefix sum, and it would be meaningless against the containers plan's sparse, named
  entries — which is one of the arguments against sharing a table with them.
- **No new `RelationshipType` member is needed**, which removes a rolling-upgrade hazard rather
  than managing one. The three sites that read a relationship back with
  `RelationshipType(row.relationship)` catch only `OperationalError` (`mariadb.py:9690`, `:9746`,
  `:9933`), and the servicer answers `[]` or INTERNAL for a type it does not know
  (`daemons/database/main.py:1749-1753`, `:1803-1812`); an old daemon never sees a `blob_chunks`
  row at all, because it does not know the table exists. The cost of that, stated plainly, is the
  other direction: a table only new code declares is absent from an old gateway's
  `EXPECTED_SCHEMA_VERSIONS`, so an old gateway starts happily against a forward-migrated
  database. The hazard that remains is a count served by a gateway that does not know about
  chunks, which is why the chunk term belongs in `_direct_count_references_to` and nowhere else.
- **It can be a plain builder-made Pydantic model**, because it has no text column and therefore
  no collation question, so `_check_table_limits()` keeps running over it in the unit suite. The
  containers plan's `blob_entries` has to be hand-built for its collation and loses that guard; a
  shared table would have dragged this one into hand-building for a collation it does not need.
- **This phase creates it at version 1.** A shared table would have meant a hand-written
  `ALTER TABLE ... ADD COLUMN` migration against every populated production cluster, bought for
  nothing, because the two plans land at different times.
- **The shape already exists in this tree.** `artifact_indexes` is an `(artifact_uuid,
  index_number)` compound key over a uuid and an integer with a reverse index on `blob_uuid`
  (`mariadb.py:4178-4186`); `blob_chunks` is that table with byte offsets instead of version
  numbers. Its three-layer accessors are the pattern to copy — with one caveat this phase must
  honour: the public `get_references_from` collapses a failed read to `[]`
  (`mariadb.py:10911`), and a chunk-list reader must not, because an empty chunk list is a
  different blob.

Still this phase's to decide, and not decided here: the blob `type` discriminator, chunk sizing,
whether `length` is stored or derived, and whether a duplicate-detection pass requires agreement
between nodes before it collapses two blobs.

What the table gives the queries this section originally wanted:

- "What chunks make up blob X?" → the rows of `blob_chunks` for X, in key order, no sort needed
- "What blobs use chunk C?" → the reverse index on `chunk_blob_uuid`
- Ref counting still works, but not for free: the chunk term is added to
  `_direct_count_references_to`, in that one function, so that every reader of an upgraded gateway
  counts chunks whatever version the reader is

!!! warning "Why not `object_references`: that shape cannot record a repeated chunk"

    This is the design that was planned until 2026-12-03, kept because it is the argument for the
    table above. Chunk references were to be `object_references` rows with the position as
    `relationship_value`:

    ```sql
    -- RelationshipType.CHUNK added to enum
    source_type=BLOB, source_uuid=composite_blob,
    relationship=CHUNK, relationship_value="0",
    target_type=BLOB, target_uuid=content_blob
    ```

    `object_references` is keyed on `(source_object_type, source_uuid, relationship,
    target_object_type, target_uuid)`, and `relationship_value` is not part of that key
    (`mariadb.py:3766-3775`, restated at `schema/object_reference.py:4-6`). The write path is a
    single `INSERT ... ON DUPLICATE KEY UPDATE last_active = VALUES(last_active)`
    (`_direct_record_relationship`, `mariadb.py:9579-9588`), so a duplicate insert refreshes
    `last_active` and leaves `relationship_value` as first written: the first position wins and
    the second is dropped silently, with no error for a caller to notice. So a composite that
    holds the same chunk at two positions, which disk images do constantly, can record only one of
    them. [Blobs as containers](PLAN-blob-containers.md) found the same limitation for named
    entries, and its open question 1 asked whether the two should share one positional parts
    table. They should not, and the section above is the answer.

    Two smaller consequences of the same shape, found by the survey below, and both removed by
    that answer. A reference row carries no ordering, so a chunk list read through
    `get_references_from` must be sorted by the caller, and `relationship_value` is a string
    (`String(64)` column, capped at 255 characters by `RELATIONSHIP_VALUE_MAX_LENGTH`,
    `schema/object_reference.py:29`), so `"10"` sorts before `"2"` unless positions are
    zero-padded or the column is given a type. And `object_references` has nowhere to put an
    offset and a length, which a byte-range member needs — the gap that led the containers plan to
    propose a table of its own.

#### What the survey found

This section was written in January 2026 and surveyed against `develop` at `1e4deca8aa` on
2026-12-02, when an attempt was made to plan the phase. The attempt stopped, because the warning
box's instruction was unmet and the decision it deferred to belonged to another plan. That
decision has since been taken — see *Chunk Storage* above, decided 2026-12-03 — so the survey
below is the state of the tree a planning run starts from rather than a reason it cannot start.
The false claims the survey found have been corrected in place above, so this is a record of what
changed and what was checked, not a list of outstanding edits.

Still true: no part of this phase has shipped anywhere. Blobs have no `type` field or any other
discriminator (`Blob` is at `current_version = 11`, `blob.py:97`, with states
initial/created/error/deleted); `RelationshipType` has no `CHUNK` member
(`schema/relationship_types.py`, members `DISK` through `INSTANCE_LOCATION`, proto ids 1-8); and
the only matches in the tree for composite, chunk, dedup or FastCDC are unrelated — HTTP chunk
iteration and cluster-operation coalescing. `get_references_from` and `get_references_to` exist
with the optional `relationship` filter the section assumes (`mariadb.py:10883` and `:10849`), with
the caveat that the public `get_references_from` collapses a failed read to `[]`, so a chunk-list
reader wants the raising `_get_references_from` (`:10866`) instead. The warning box's description
of the primary key was correct; only its citation had moved.

Corrected above: the index name (`idx_hash_lookup` was never built), the warning box's line
citation, the ownership model (blobs have no owner), and the "existing behavior" of lazy hashing.

Costed, so a later plan does not re-derive it: adding a `RelationshipType` member needs no database
migration, because the column is a plain `String(64)` written as a string
(`schema/sqlalchemy.py:457`). It does need a `proto_id`, a matching value in
`protos/shakenfist_enums.proto` beside `RELATIONSHIP_TYPE_INSTANCE_LOCATION = 8` (`:81`), a
`tox -e genprotos` run, and an extension to the hard-coded expected list in
`tests/schema/test_object_reference.py:36`. Adding a blob `type` field does need a schema version
bump and a migration. The `RelationshipType` route carries a rolling-upgrade hazard that the
`blob_chunks` table of *Chunk Storage* avoids: reads do `RelationshipType(row.relationship)` and
catch only `OperationalError` (`mariadb.py:9690`, `:9746`, `:9933`), so an old node meeting a new
member raises `ValueError`. Those two line numbers were wrong when this paragraph was written —
they named a `sa.select` and an `if` — and are corrected here, with the third site added.

The containers plan raised the same concern as its open question 7 and attached a worse case, an
old reaper deleting a member kept alive only by a new reference type. Its phase 0 found that
worse case cannot happen as described: no reaper and no daemon computes a reference count, because
the `COUNT(*)` executes inside `sf-database`. The hazard that survives is a mixed tier of
`sf-database` gateways part way through its own `serial: 1` roll, where one gateway commits a row
the other does not count, and that applies to a chunk exactly as it does to an entry. A blob
`type` discriminator adds a second shape of the same problem, because no code reads a blob's bytes
through a discriminator today, there being none to read. Both are this phase's to work through
when it is planned, in the three directions the containers plan's phase 0 uses.

Documentation that would need to change if composites landed:
`docs/developer_guide/subsystem_internals.md:1089-1130` (the `object_references` section),
`docs/developer_guide/api_reference/blobs.md` and `blob_checksums.md`,
`docs/developer_guide/authentication.md:36-42` (the rule that blobs are not in namespaces),
`docs/developer_guide/state_machine.md`, `docs/operator_guide/database.md:1753`,
`docs/user_guide/artifacts.md`, and `ARCHITECTURE.md:156` and `:389`.

---

### Phase 3: Content-Defined Chunking

**Goal**: Break large blobs into variable-sized chunks based on content boundaries, enabling cross-blob deduplication.

**Status**: Not started

**Merged**: —

A prototype was recorded as existing in `src/private/flywheel`. It is not on the machine this
roadmap was last surveyed from (2026-12-02), under either `src/` root, so it cannot be relied on
as a starting point until someone confirms where it lives.

**Prerequisites**: Phase 2 (composite blobs)

**What it enables**:
- Deduplication at sub-blob granularity
- Efficient storage of similar but not identical images
- Reduced transfer sizes for incremental updates

#### Key Concept

Instead of storing a 10GB VM image as one blob, break it into ~1000 chunks of ~10MB each based on content boundaries (using algorithms like FastCDC with BLAKE3 hashing).

```
Blob X (composite) → [C1, C2, C3, C4, ...]  ←── Ubuntu 22.04 image
Blob Y (composite) → [C1, C2, C5, C6, ...]  ←── Ubuntu 22.04 with customizations
                       ↑   ↑
                 Shared chunks (base OS)
```

#### Implementation Notes

- Uses same composite blob infrastructure from Phase 2
- Chunks are just content blobs referenced via CHUNK relationships
- BLAKE3 hashing for efficient chunk identification. Only the schema supports it: `algorithm` is a
  free-form `VARCHAR(32)` (`schema/blob_hash.py:69`), so a new row value needs no DDL, but
  `BLOB_HASH_ALGORITHMS` (`constants.py:135`) lists sha1, sha256, sha512 and xxh128, and both the
  mapping in `util/concurrency.py:242` and the `HashAlgorithm` enum in `protos/privexec.proto:6-11`
  hard-code those four. Adding BLAKE3 means a proto change and a hasher in privexec
- Content-defined chunking only for new uploads; existing blobs can be lazily re-chunked

---

### Phase 4: Push audit

**Goal**: Run the checks in `PUSH-AUDIT.md` over the accumulated diff of every phase in this
roadmap against `develop`, rather than the last phase's diff alone, so that what the phases did
to each other is caught.

**Status**: Not started

**Merged**: —

**Prerequisites**: Phases 1-3

Findings land as their own pull request, and this roadmap is not complete until each is resolved
or declined in writing here. If the audit finds nothing, that is recorded in one sentence.

---

## Design Decisions

### Why Composite Blobs Instead of a Separate ContentStore?

We considered several approaches to deduplication:

| Approach | Description | Tradeoffs |
|----------|-------------|-----------|
| **A: Blob → ContentStore** | Two-layer: Blob (UUID) references ContentStore (hash) | Clean separation, but requires new object type and migration |
| **B: Hash as Identity** | Blobs identified by hash, not UUID | Matches Docker, but breaking API change |
| **C: Defer** | Keep current model, revisit later | Safe, but delays benefits |
| **D: Composite Blobs** | Single type with `content` or `composite` flag | Incremental, API-compatible, unifies dedup and chunking |

**Decision**: Option D (Composite Blobs)

Key insight: Option D achieves Option A's architecture using a single object type. Chunks *are* blobs - they just play a different role (system-owned, only referenced via CHUNK relationships, hold actual bytes).

```
Option A: Blob (public) → ContentStore (internal, new type)
Option D: Blob (composite, user-owned) → Blob (content, system-owned)
```

This allows incremental migration:
- Day 1: All blobs are `type=content` (current state)
- Day N: Lazy dedup converts some to `type=composite`
- Day M: Content-defined chunking creates composites from the start
- End: Most user-facing blobs are composites, most storage is in shared chunks

### Why Store Chunks in object_references?

We considered three options for chunk list storage:

| Option | Storage | Pros | Cons |
|--------|---------|------|------|
| File content | Composite blob file = JSON manifest | Consistent | Two reads minimum |
| Blob attribute | etcd/MariaDB metadata | Single read | Large for many chunks; etcd scaling |
| **object_references** | CHUNK relationship type | Queryable; ref counting works | Another relationship type |

**Decision**: Use `object_references` table

This avoids creating another "two storage locations" problem and leverages infrastructure already built for PLAN-reference-counts.md.

**Superseded on 2026-12-03.** A fourth option was not considered here and is the one taken: a
`blob_chunks` table of its own, decided jointly with
[blobs as containers](PLAN-blob-containers.md) and recorded under *Chunk Storage*. This decision
does not survive because `object_references` cannot record a repeated chunk at all — its primary
key excludes `relationship_value`, so a second position is dropped silently — which the "Cons"
column above did not know. The "two storage locations" objection does not reach a purpose-built
table in the same database, read through the same three-layer accessors and registered in the same
hard-delete batch.

### Why VARCHAR Instead of ENUM for Status?

The `verification_status` column uses `VARCHAR(16)` instead of `ENUM('valid', 'invalid', 'pending')` because ENUMs are painful to modify in MySQL. Using VARCHAR allows adding states like `'quarantined'` or `'verifying'` without schema migration.

---

## Open Questions

### REST API Hash References

Should the REST API accept hash-based references? e.g., `GET /blob/sha512:abc123...`

This would enable Docker-style content-addressable access but requires:
- Streaming hash computation on upload
- Decision on what to return if multiple composites share the same content

### Chunk Size Strategy

For content-defined chunking, what's the optimal target chunk size?
- Smaller chunks = more deduplication, more metadata overhead
- Larger chunks = less deduplication, simpler management
- Need benchmarking with real workloads

### Does deduplication need blob ownership at all?

Phase 2's ownership model gives blobs their first owner. The alternative is that it does not need
to: blobs are already shared between namespaces today, through artifacts that reference the same
blob, and the thing a user holds is the artifact. A deduplication design that leaves blobs
ownerless would be a smaller change and would not touch the authentication model.

This was recorded as belonging with the table-shape decision, since both are about what a blob is.
The table-shape decision has now been taken and did **not** answer it, which is a result rather
than an omission: `blob_chunks` is namespace-free because chunks are machine-made, and the
containers plan's `blob_entries` keys the namespace that *asked* for an entry rather than one that
owns a blob. So neither table needs a blob owner, and the question is now standalone and entirely
this phase's. Two things it inherits. The containers plan rejected charging extracted bytes to a
namespace quota partly because there is no owner to charge, so if this phase invents one, that
rejection is worth revisiting. And a member blob can be shared by entries in several namespaces,
so an owner would have to say what happens to a blob two namespaces have a claim on.

---

## Future work

- **The `idx_hash_lookup` comments are wrong.** Five code comments name an index that was never
  created (`mariadb.py:3921`, `:10067`, `:11099`, `schema/blob_hash.py:5`,
  `external_api/blob.py:437`). The index they mean is
  `idx_blob_hashes_algorithm_hash_value`. A comment-only fix, worth doing the next time any of
  those files is touched rather than on its own.
- **A failed reference count reads as zero.** Now filed as
  [#5181](https://github.com/shakenfist/shakenfist/issues/5181), so this entry is a pointer rather
  than a finding. `count_references_to` returns 0 on a database error (`mariadb.py:10914`), and
  the reapers delete at `ref_count < 1` after a 300 second grace period on `last_used`. Today
  every blob that matters is kept warm by an artifact; a content blob referenced only by chunks
  would not be, so this becomes a data-loss path exactly when this roadmap's phase 2 lands. The
  issue carries four sites rather than the two recorded here: two inside the `CountReferencesTo`
  servicer flatten the same failure over an OK gRPC status, so a caller cannot tell them from a
  genuine zero, and that is the path every node without direct MariaDB access uses. It is fixed
  outside both plans, on its own merits, and phase 2 should treat it as a prerequisite.
- **The reapers delete a blob with an operation pending against it.** Filed as
  [#5182](https://github.com/shakenfist/shakenfist/issues/5182), found by the same decisions pass.
  Neither reaper consults a blob's cluster operations, so any work that creates a blob and takes
  longer than the 300 second grace period to attach a reference can have it deleted mid-write.
  `http_fetch()` is protected by a hand-written `last_used` heartbeat; nothing else is. It matters
  to this phase for the same reason as #5181: a chunk-producing pass is exactly such work.

