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

**Status**: Blocked

**Merged**: —

**Prerequisites**: Phase 1 (the `blob_hashes` table and its `(algorithm, hash_value)` index), and
the decision named in the warning box at the end of this section, which belongs to
[blobs as containers](PLAN-blob-containers.md) open question 1. That plan's phase 0 decisions pass
has not run, so this phase cannot be planned. It is `Blocked` on that pass, not merely unstarted.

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
it held. One exposure remains: `count_references_to` returns 0 on a database error
(`mariadb.py:10914`), and a content blob referenced only by chunks has no artifact refreshing its
`last_used`, so a single failed count followed by the 300 second grace period would delete it. The
two reapers are `daemons/cluster/main.py:451-466` and
`daemons/cluster/scheduled_tasks.py:647-662`. [Blobs as containers](PLAN-blob-containers.md) raises
the same hazard as its sketch point 7; it is unfixed, and it applies to both plans.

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

#### Chunk Storage

Chunk references stored in `object_references` table:

```sql
-- RelationshipType.CHUNK added to enum
source_type=BLOB, source_uuid=composite_blob,
relationship=CHUNK, relationship_value="0",
target_type=BLOB, target_uuid=content_blob
```

This provides:
- "What chunks make up blob X?" → `get_references_from(BLOB, X, relationship=CHUNK)`
- "What blobs use chunk C?" → `get_references_to(BLOB, C, relationship=CHUNK)`
- Ref counting works naturally - chunk can't be deleted while referenced

!!! warning "This shape cannot record a repeated chunk"

    `object_references` is keyed on `(source_object_type, source_uuid, relationship,
    target_object_type, target_uuid)`, and `relationship_value` is not part of that key
    (`mariadb.py:3766-3775`, restated at `schema/object_reference.py:4-6`). The write path is a
    single `INSERT ... ON DUPLICATE KEY UPDATE last_active = VALUES(last_active)`
    (`_direct_record_relationship`, `mariadb.py:9579-9588`), so a duplicate insert refreshes
    `last_active` and leaves `relationship_value` as first written: the first position wins and
    the second is dropped silently, with no error for a caller to notice. So a composite that
    holds the same chunk at two positions, which disk images do constantly, can record only one of
    them. [Blobs as containers](PLAN-blob-containers.md) found the same limitation for named
    entries, and its open question 1 asks whether the two should share one positional parts table.
    Settle that before this phase is planned.

    Two smaller consequences of the same shape, found by the survey below. A reference row carries
    no ordering, so a chunk list read through `get_references_from` must be sorted by the caller,
    and `relationship_value` is a string (`String(64)` column, capped at 255 characters by
    `RELATIONSHIP_VALUE_MAX_LENGTH`, `schema/object_reference.py:29`), so `"10"` sorts before
    `"2"` unless positions are zero-padded or the column is given a type. And
    `object_references` has nowhere to put an offset and a length, which a byte-range member
    needs — the gap that led the containers plan to propose a table of its own.

#### What the survey found

This section was written in January 2026 and surveyed against `develop` at `1e4deca8aa` on
2026-12-02, when an attempt was made to plan the phase. The attempt stopped: the warning box's
instruction is unmet, and the decision it defers to belongs to another plan. The false claims the
survey found have been corrected in place above, so this is a record of what changed and what was
checked, not a list of outstanding edits.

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
bump and a migration. There is a rolling-upgrade hazard either way: reads do
`RelationshipType(row.relationship)` and catch only `OperationalError` (`mariadb.py:9684`,
`:9738`), so an old node meeting a new member raises `ValueError`. The containers plan raises the
same concern as its open question 7, with a worse case attached — an old reaper deleting a member
kept alive only by a new reference type.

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
ownerless would be a smaller change and would not touch the authentication model. Whichever way it
goes, the answer belongs with the table-shape decision, since both are about what a blob is.

---

## Future work

- **The `idx_hash_lookup` comments are wrong.** Five code comments name an index that was never
  created (`mariadb.py:3921`, `:10067`, `:11099`, `schema/blob_hash.py:5`,
  `external_api/blob.py:437`). The index they mean is
  `idx_blob_hashes_algorithm_hash_value`. A comment-only fix, worth doing the next time any of
  those files is touched rather than on its own.
- **A failed reference count reads as zero.** `count_references_to` returns 0 on a database error
  (`mariadb.py:10914`), and the reapers delete at `ref_count < 1` after a 300 second grace period
  on `last_used`. Today every blob that matters is kept warm by an artifact; a content blob
  referenced only by chunks would not be, so this becomes a data-loss path exactly when this
  roadmap's phase 2 lands. [Blobs as containers](PLAN-blob-containers.md) records the same hazard
  as its sketch point 7. It wants fixing before either plan ships member blobs, and it is worth
  fixing on its own merits regardless.

