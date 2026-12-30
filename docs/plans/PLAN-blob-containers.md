# Blobs as containers: server-side extraction and a record of what contains what

> **Status: the decisions pass has answered the open questions.** This is a
> problem statement, the facts a survey of `develop` established, and a sketch
> of a direction which [phase 0](PLAN-blob-containers-phase-00-decisions.md)
> has now confirmed, narrowed or overturned point by point. Every open question
> below carries its answer, recorded as a numbered decision `D10` to `D30` in
> that file's Results section, which later phases of either plan cite by
> number. This is still not a costed, phased plan beyond phase 0: the later
> rows of the Execution table are a stub, and the decomposition above them is
> what the answers leave those phases to work from.
>
> Phase 0 also settled the parts-table shape for the
> [blob storage roadmap](blob-storage-roadmap.md), whose phase 2 was `Blocked`
> on open question 1 below and no longer is. The answer is two tables, and it
> is written into that roadmap's own *Chunk Storage* section as well as here.

## Prompt

Before responding to questions or discussion points in this
document, explore the shakenfist codebase thoroughly. Read
relevant source files, understand existing patterns (object
lifecycle, state machines, MariaDB storage via the three-layer
direct/gRPC/public pattern, Pydantic schemas, daemon
architecture, operation queue system, event logging), and
ground your answers in what the code actually does today. Do
not speculate about the codebase when you could read it
instead. Where a question touches on external concepts
(KVM/libvirt, VXLAN networking, MariaDB/Galera, gRPC/protobuf),
research as needed to give a confident answer. Flag any
uncertainty explicitly rather than guessing.

All planning documents should go into `docs/plans/`.

Consult `ARCHITECTURE.md` for the system architecture
overview, object types, and daemon structure. Consult
`AGENTS.md` for build commands and project conventions, and
through it `docs/developer_guide/standards.md` and
`docs/developer_guide/database_internals.md` for coding
standards and database access patterns. Consult `GOALS.md` for current
development priorities. Key references inside the repo
include `shakenfist/blob.py` (blob lifecycle, references and
deletion), `shakenfist/mariadb.py` (three-layer database
access pattern, and the `object_references` table),
`shakenfist/schema/` (Pydantic models),
`shakenfist/external_api/blob.py` and `artifact.py` (the
blob and upload API), and `shakenfist/daemons/cluster/`
(blob garbage collection).

When we get to detailed planning, I prefer a separate plan
file per detailed phase. These separate files should be named
for the master plan, in the same directory as the master
plan, and simply have `-phase-NN-descriptive` appended before
the `.md` file extension. Tracking of these sub-phases should
be done via a table in this master plan under the Execution
section.

I prefer one commit per logical change, and at minimum one
commit per phase. Do not batch unrelated changes into a
single commit. Each commit should be self-contained: it
should build, pass tests, and have a clear commit message
explaining what changed and why.

## Situation

The OVA import plugin
([shakenfist/client-python-ova](https://github.com/shakenfist/client-python-ova))
reads an `.ova` locally, checks it against its manifest, and uploads each disk
as its own `image` artifact. The OVA itself, its OVF descriptor, its manifest
and any signing certificate never reach the cluster. Once the import is done,
nothing in Shaken Fist records which appliance a disk came from. A second
import repeats the work, and nothing can boot the appliance again without the
original file.

The motivating idea is to keep the whole appliance in the cluster: upload the
OVA once, record each member as a blob of its own, and record that the OVA
*contains* each member under its name. Later imports and boots can then reuse
that work. The idea generalises well beyond OVAs. Any format that stores its
members as contiguous byte ranges (tar, an uncompressed zip, most of an ISO)
fits, and so does a planned S3-compatible API, where a bucket version contains
keys and a folder is a prefix. A blob-backed filesystem fits too: a directory
version contains entries.

### What a survey of `develop` found

Surveyed at 33be36b8aa on 2026-10-17, and its code citations re-grounded
against `1e4deca8aa` on 2026-12-02 when
[phase 0](PLAN-blob-containers-phase-00-decisions.md) was planned. These facts
constrain the design.

* **Blobs are immutable and have no namespace.** The documented access model
  is that knowing a blob's UUID implies you may read it
  (`docs/developer_guide/authentication.md:39-42`). There is no ownership
  check anywhere a blob is referenced: booting from `sf://blob/<uuid>`
  (`external_api/instance.py:1316-1317`) and wrapping one in an artifact with
  `blob_uuid=` (`external_api/artifact.py`) both accept any blob. Artifact
  ownership (`@requires_artifact_ownership`) is the only ownership check
  near blobs.
* **No public endpoint creates a blob without an artifact.** The routes to a
  blob are an artifact upload or fetch, a snapshot, and agent output. No
  endpoint lets a client create a relationship, and `transcode` and
  `depends_on` are written only by server internals.
* **`object_references` cannot hold named containment.** Its primary key is
  `(source_object_type, source_uuid, relationship, target_object_type,
  target_uuid)` (`mariadb.py:3766-3775`). `relationship_value` is not part of
  it, and an insert of a duplicate key keeps the first value
  (`mariadb.py:9579-9588`). So a container can name a given member blob only
  once, and two members with identical bytes, or two S3 keys pointing at one
  object, lose every name but the first. `relationship_value` is capped at 255
  characters (`RELATIONSHIP_VALUE_MAX_LENGTH`, `schema/object_reference.py:29`),
  and since [#4559](https://github.com/shakenfist/shakenfist/issues/4559) (fixed
  by PR #4803) the cap is enforced on write as well as read
  (`validate_relationship_value`, `schema/object_reference.py:36`, called from
  `mariadb.py:9567` and `:10808`). A tar member name can exceed 100 characters,
  and an S3 key can be 1024 bytes, so 255 is still too short for either. There
  is also nowhere to put an offset and length.
* **The same primary key breaks the blob storage roadmap's chunk list.** That
  roadmap stores a composite blob's chunks as `CHUNK` rows in
  `object_references`, with the position as `relationship_value`
  ([blob storage roadmap](blob-storage-roadmap.md), "Chunk Storage"). A
  composite that holds the same chunk at two positions, which disk images do
  constantly (runs of zeros), can record only one of them. Containment and
  chunking hit the same limitation, and phase 0's `D10` settled it once for
  both plans: two tables rather than one shared table, decided together and
  written into that roadmap's own *Chunk Storage* section.
* **A new relationship type is unsafe in a rolling upgrade.** Old code reads
  rows back with `RelationshipType(row.relationship)` and catches only
  `OperationalError` (`mariadb.py:9690, 9746, 9933`). An old `sf-database`
  meeting a new type returns `[]` or INTERNAL
  (`daemons/database/main.py:1749-1753, 1803-1812`). An unknown relationship
  *filter* silently becomes an unfiltered query (`daemons/database/main.py:1724-1727, 1771-1774`). A
  separate table avoids these read failures. It does not remove the
  upgrade risk, though, which moves into garbage collection instead (open
  question 7).
* **Garbage collection would leak a deleted container's members.**
  `Blob.ref_count` counts every reference except `BLOB_LOCATION`
  (`blob.py:453-465`), so anything a container points at stays alive. Before
  [#4558](https://github.com/shakenfist/shakenfist/issues/4558) was fixed, only
  `cascading_delete` removed references a deleted blob held, and only
  `TRANSCODE` and `DEPENDS_ON`; the per-blob task and the expiry path set
  `STATE_DELETED` directly, and `hard_delete` removed nothing. Since fixed by
  PR #4609: `cascading_delete` no longer exists, the transition to
  `STATE_DELETED` goes through `Blob._state_update` (`blob.py:683-705`) which
  calls `_remove_references_held()` (`:707-712`) to remove every relationship a
  blob holds, and the hard-delete backstop is `mariadb_hard_delete.py:394-400`.
* **A failed reference count reads as "unreferenced".** `count_references_to`
  returns 0 on error (`mariadb.py:9768-9806` direct, `:10450-10477` gRPC). Artifact-backed blobs survive
  that, because the cluster pass refreshes their `last_used` every time
  (`daemons/cluster/main.py:348-366, 582-587`). A blob kept alive only by a
  container would not be refreshed, so one failed count would delete it once
  its 300-second grace period had passed (`daemons/cluster/main.py:449-468`), and the per-blob sweep at
  `daemons/cluster/scheduled_tasks.py:647-662` deletes on the same zero count.
  Phase 0 found two more sites of the same failure inside the
  `CountReferencesTo` servicer, each returning a zero count over an OK gRPC
  status, and filed all four as
  [#5181](https://github.com/shakenfist/shakenfist/issues/5181). It is fixed
  outside both plans, and sketch point 7 records why.
* **Uploads can create `other` artifacts on the server, but the client never
  asks for one.** `POST /artifacts/upload/<name>` accepts
  `artifact_type='other'` (`external_api/artifact.py:623-628`, capability
  `artifact-upload-types`). client-python's `upload_artifact()` never sends
  the field, and `blob_artifact()` has no such parameter
  ([client-python#430](https://github.com/shakenfist/client-python/issues/430)).
* **Capability detection is a token list.** A client detects a server feature
  only by its token on the root page (`external_api/app.py:401-660`: the `API_CAPABILITIES` dict at `:456`,
  `ConditionalCapability` at `:435`). Tokens
  are append-only, and are pinned by `tests/external_api/test_root.py`.
* **The plugin's source URLs are not fetchable.** The plugin labels each disk
  artifact `ova://<path>/<member>`. That boots only through the cached-version
  fallback of issue 3603 (`operations/artifact_fetch_op.py:194`). The plugin
  is changing to the server's default `sf://upload/<namespace>/<name>`.
  Refusing an unfetchable base when an instance is created was
  [#4557](https://github.com/shakenfist/shakenfist/issues/4557), now closed.

## Mission and problem statement

Let a blob be a container. Specifically:

* A record that blob Y is the entry named `n`, in one namespace's view,
  inside container blob X, at bytes `[offset, offset + length)` (sketch
  point 5 explains the namespace). Each container can list its entries, a
  prefix query over the names. Entries keep their members alive exactly as
  long as the container exists.
* A server-side extraction call: "cut this byte range of blob X into a new
  blob, and record it as entry `n` of X". The server never needs to
  understand the container's format, and an entry is true by construction,
  because the server made the member from the container's own bytes.
* A client (the OVA plugin first) that uploads an archive once, reads its
  layout locally, asks the server to extract the members, and checks the
  checksums the server computes against the archive's own manifest.

Non-goals, at least initially:

* **Understanding any container format on the server.** The client knows
  where the members are; the server cuts where it is told.
* **Compressed containers.** A gzipped member is not a byte range of its
  archive. A later "transform" call could handle that.
* **Mutable containers (S3 buckets, directories).** Blobs are immutable, so a
  mutable container is an artifact whose versions are container blobs, each
  with its own fixed set of entries. This plan must not preclude that, but
  does not build it.
* **Content-defined chunking.** That is the
  [blob storage roadmap](blob-storage-roadmap.md). It interacts with this plan
  (see the decisions below), but neither waits for the other.

## Sketch of a direction

These were leanings from the discussion that produced this placeholder. Phase
0 has confirmed, narrowed or overturned each of them, and says so inline.

1. **Entries live in their own table, not in `object_references`.**
   *Confirmed, and the shape is now decided.* Phase 0's `D10` settles open
   question 1 as **two tables, not one with a kind column**: `blob_entries`
   for named containment and `blob_chunks` for the blob storage roadmap's
   positional chunk list. A single primary key cannot be both
   `(container, namespace, name)` and `(composite, offset)`, and the
   surrogate-key fallback enforces neither, because InnoDB treats NULLs in a
   unique index as distinct — the same silent failure that put
   `object_references` out of the running.

   `blob_entries` is hand-built (`D11`), keyed
   `(container_blob_uuid CHAR(32), namespace VARCHAR(63), name VARCHAR(512))`
   with `member_blob_uuid`, `offset`, `length` and `created_at` outside the
   key, which costs 2,428 of InnoDB's 3,072 index key bytes. The name is 512
   characters and **not** sized for a 1024-byte S3 key: 1,024 utf8mb4
   characters cost 4,096 bytes on their own, so no `VARCHAR` shape reaches an
   S3 key inside this index at all, and a bucket design needs
   `(bucket, version, key)` and so brings its own table. `name` is declared
   `utf8mb4_nopad_bin` and `namespace` inherits the database default (`D12`),
   for the reasons that answer gives. `blob_chunks` is builder-made and keyed
   `(blob_uuid, offset)` at 136 bytes. `Blob.ref_count` counts entries that
   point at the blob, as a sum computed in one place (point 7 and `D27`). This
   avoids the primary-key, 255-character and rolling-upgrade problems above.
2. **Containers are always blobs, so they are always immutable.** *Confirmed.*
   Their entries are append-only: an entry is added by an extraction and is
   never changed or removed while its container exists. Entries arrive
   one extraction at a time, so a reader can see a partial set. Open question
   8 asked whether that needs a completeness marker, and `D23` defers it:
   none is built, and in exchange the listing is required never to imply
   completeness. Append-only is also what makes the listing's cursor need no
   token (`D18`). Mutability lives where it already does, in artifact
   versions.
3. **Extraction is the only way to create an entry.** *Confirmed, and the
   lifecycle is now decided.* A client can name an entry but cannot claim
   one, so the containment record cannot lie. The shape is
   `POST /blobs/<uuid>/extract` with `offset`, `length` and `name`, and it is
   **asynchronous**: `D13` has it answer HTTP 202 with the member blob's
   `external_view()`, and the caller waits by polling
   `GET /blobs/<member_uuid>` until `state` is `created` or `error`. It polls
   the member, never the operation, because a blob-targeted cluster operation
   is hidden from a non-system caller. Synchronous was the alternative and is
   refused: sf-api is five synchronous gunicorn workers behind a 300-second
   worker timeout, so a 10 GB copy cannot finish inside a request and would
   hold a fifth of the node's API capacity while it tried. A blob has no
   `creating` state -- that is an artifact state -- and an upload does not
   report progress at all: it converts synchronously and the blob goes
   straight to `created` (`external_api/artifact.py:665-686`), but that is a
   rename plus one hash read rather than a copy, so it is not the precedent
   it looks like.

   It runs as a cluster operation on a node that holds the container, because
   extracting a 10 GB member is a real copy, and that copy hashes every
   algorithm in `BLOB_HASH_ALGORITHMS` in its single pass (`D14`), so a
   member that reaches `created` has readable checksums with no second poll.
   The new blob stays `initial` until it is done and heartbeats its
   `last_used` while bytes flow, exactly as a fetch does, which is what stops
   the reaper collecting an in-flight extraction (`D15`; open question 10 has
   the residual windows). A failed copy leaves the member in `error` with a
   reason and no entry, and the existing per-blob sweep collects it. The
   entry and the member's transition to `created` are one guarded
   sf-database transaction, `CompleteBlobExtraction` (`D16`), which takes a
   write lock on the container's state row so a container deleted mid-copy
   cannot gain an entry afterwards.

   The server checks that the range lies inside the blob, synchronously, so a
   bad range is a 400 rather than a failed operation. Repeating an extraction
   with the same name and range in the same namespace returns the existing
   entry; the same name with a different range is a conflict. A *different*
   name for the same range is neither: under `D24`'s mandatory exact-range
   reuse it is a new entry over the member blob that already holds those
   bytes, and no copy is made at all.
4. **Extraction is one storage-layer primitive.** *Confirmed, untouched by
   phase 0 beyond `D24`'s reuse branch, which returns an existing member
   without calling it at all.* It is implemented as a
   function such as `Blob.from_range(container, offset, length)`, not as a
   file copy inside an API handler. Today it copies bytes. Under
   content-defined chunking, the same function splices chunk references and
   makes at most two new edge chunks, with no API change. That is a
   requirement this plan hands to the blob storage roadmap, not a dependency
   on it.
5. **Entry names belong to the namespace that extracted them.** *Confirmed as
   the key, and the surface it implied is overturned.* The namespace is the
   second column of `blob_entries`' primary key (`D11`), so the
   namespace-filtered read of `D19` is a key prefix rather than a filter. What
   phase 0 overturned is where the listing lives: open question 5 below
   proposed an `entries` field on `GET /blobs/<uuid>`, and `D17` gives entries
   two endpoints of their own instead, `GET /blobs/<uuid>/entries` and
   `GET /blobs/<uuid>/contained_by`, because that view is rendered once per
   blob by the admin `GET /blobs` and already carries two unbounded lists. An
   ownership test cannot work here: blobs have no namespace, and anyone
   who knows a blob's UUID can wrap it in an artifact of their own with
   `blob_uuid=`, so "owns an artifact that references the container" is a
   test an outsider passes. Recording a creating namespace on the blob
   would not work either, because identical uploads are deduplicated by
   sha512 and a second namespace legitimately reuses the first one's
   blob. So entries are keyed on `(container, namespace, name)`: any
   caller who can read the container may extract from it, the entry's
   bytes are still true by construction, and the names a namespace gives
   are visible to that namespace (and to system callers) and to nobody
   else. A second namespace cannot claim `disk1.vmdk` in somebody else's
   OVA before its owner does, because it can only claim it in its own
   view. The member blob itself may be shared between namespaces, since
   identical ranges give identical bytes.
6. **Every deletion path clears entries.** *Confirmed, with the paths now
   named.* Every path that deletes a blob, and `hard_delete`, removes the
   entries a deleted container holds. The fix for
   [#4558](https://github.com/shakenfist/shakenfist/issues/4558) left the
   natural home for that, and `D10`'s conventions list requires both ends of
   it: clearing entries in `Blob._remove_references_held()`
   (`blob.py:707-712`), which every transition to deleted goes through
   (`blob.py:683-705`), and registering the removal in
   `HARD_DELETE_BATCH_FUNCTIONS` under `ObjectType.BLOB`
   (`mariadb_hard_delete.py:394-400`) as the backstop. That backstop is also
   what makes `D28`'s third upgrade direction survivable: an old daemon
   deleting a container during a roll leaves entry rows behind, which pins
   bytes rather than losing them, and the next hard-delete pass after the roll
   collects them. Deleting a namespace should remove that namespace's entries
   too — otherwise a deleted namespace's entries would keep members, and their
   storage, alive for as long as somebody else's container lives — and phase 0
   decided nothing about that path, so phase 2 owns it.
7. **A failed count must not read as zero.** *Confirmed as a defect, and this
   plan does not fix it.* `count_references_to`, or the cluster pass's use of
   it, must treat an error as "in use". This is an existing defect that this
   plan makes acute. Phase 0's `D7` takes the fix *out* of this plan: the
   defect is a latent data-loss bug whether or not either plan ships, the
   [blob storage roadmap](blob-storage-roadmap.md)'s phase 2 makes it acute by
   the same route, and neither plan should have to land before it is safe. So
   both defects are filed as their own issues and fixed on their own merits:
   [#5181](https://github.com/shakenfist/shakenfist/issues/5181) for the
   failed count reading as zero, at four sites rather than the two this plan's
   survey found, and
   [#5182](https://github.com/shakenfist/shakenfist/issues/5182) for the
   reaper deleting a blob with a cluster operation pending against it, which
   is the 300-second window an in-flight extraction would fall into.

   #5181 was a **prerequisite** of this plan's phase 2 rather than a
   neighbour of it, per `D28`: every argument that the rolling-upgrade
   hazard is narrow assumes a count of zero means zero. It is discharged --
   PR #5189 merged as `b3be88cde3`, `_direct_count_references_to` now raises
   `DatabaseUnavailable` (`mariadb.py:9807-9867`) and the servicer answers
   UNAVAILABLE or INTERNAL (`daemons/database/main.py:1917-1968`) -- so
   phase 2 inherits the obligation rather than the fix: its entry and chunk
   count terms must sit inside that same raise-rather-than-return-zero
   handling.
8. **Capability `blob-extract`.** *Confirmed, and narrowed.* Clients detect
   support and fall back: the OVA plugin keeps today's per-disk upload,
   without entries, against a server that does not offer it. `D29` narrows
   it to exactly that. The token is a plain string in `API_CAPABILITIES`, not
   a `ConditionalCapability`, it protects nothing, and nothing in this plan
   may describe it as a safety mechanism. Its backstop is Flask's router —
   a client that learned the token from a rolled worker and posts to an
   un-rolled one gets a 404 before any Shaken Fist code runs, whatever
   `API_VALIDATION_MODE` is set to — which is a property this token has and
   a token gating a *parameter* would not.

## Open questions

These were the questions a phase-0 decisions pass had to answer before any
implementation phase could be cut. They have been answered, at high effort,
by [phase 0](PLAN-blob-containers-phase-00-decisions.md), whose Results
section carries one heading per question, `OQ1` to `OQ11`. Each question is kept
here as written, with the answer named under it, so that a later reader can
see what was asked as well as what was decided. The answers are authoritative;
where a question's own framing turned out to be wrong, that is said.

1. **Should entries and the roadmap's chunk list share one table?** Both say
   that bytes `[a, b)` of blob X are blob Y. They differ in that a chunk list
   tiles its composite exactly and is positional, while entries are sparse and
   named. One "blob parts" table with a kind column, or two tables, are both
   viable. The answer changes the blob storage roadmap's phase 2 design,
   which is not started, so this is the cheapest moment to decide it.
   As of 2026-12-02 this is no longer only an opportunity: an attempt to
   plan that roadmap's phase 2 stopped on this question, and the phase is
   now recorded as `Blocked` on this decisions pass
   ([blob storage roadmap](blob-storage-roadmap.md), phase 2). So this
   pass gates two plans, and the decision should be taken with both the
   named, sparse entry requirement and the positional, gap-free chunk
   list in view. That survey also found three things this plan should
   weigh here: `object_references` has nowhere to put an offset and a
   length, which is the gap that led to proposing a table of its own;
   `relationship_value` is now capped at 255 characters rather than the
   64 this plan records (`schema/object_reference.py:29`); and whether a
   member or content blob needs an owner at all is open, because blobs
   have no namespace today and content is already shared between
   namespaces through the artifacts that reference it.

   **Answered by `D10`, `D11` and `D12`:** two tables, with the keys and the
   collations sketch point 1 now records. The blob-ownership half of this
   question was *not* answered and did not need to be — `blob_chunks` is
   namespace-free and `blob_entries` keys the namespace that asked — so it
   remains open in the roadmap, which is where it is recorded.
2. **What does an extraction return, and how does the client wait?** The
   options are a blob in `creating` state to poll, a cluster operation, or
   both. The answer should match how uploads and artifact fetches report
   progress today.

   **Answered by `D13`:** HTTP 202 with the member blob's `external_view()`,
   and the caller polls `GET /blobs/<member_uuid>` for its `state`. The
   question's first option does not exist (a blob has no `creating` state) and
   its second is unavailable to the caller who would be extracting, because a
   blob-targeted cluster operation is hidden from a non-system namespace.
   Sketch point 3 records the shape and why synchronous was refused.
3. **Are checksums computed on extraction, or lazily?** The OVA plugin
   verifies members against the manifest using the server's sha256 or
   sha512, so it needs them promptly. Under chunking, a whole-blob hash still
   reads every byte, because sha256 does not compose across chunks.

   **Answered by `D14`:** eagerly, for every algorithm in
   `BLOB_HASH_ALGORITHMS`, in the same pass that copies the bytes, and the
   member does not reach `created` until they are recorded. This needs
   `verify_checksum()` widened to accept precomputed digests for algorithms
   other than sha512 — the gap that makes `http_fetch()` throw away a digest
   it has already computed.
4. **Should an extracted member with the same sha512 as an existing blob
   reuse that blob?** That is deduplication by another route, and it
   overlaps the roadmap's lazy deduplication. A narrower form needs no
   hashing at all, and could be adopted even if sha512 reuse is not: an
   extraction that exactly matches an existing `(container, offset, length)`
   reuses that member blob, whatever the name or namespace. The bytes are
   identical by construction, and this is the common case, where every
   namespace that imports the same public appliance would otherwise copy
   every disk.

   **Answered by `D24`, in both halves.** The narrow form is **mandatory**,
   not offered, because a rule a client opts into is a rule an abusive client
   opts out of; it needs a secondary index on
   `(container_blob_uuid, offset, length)`, 144 index key bytes, deliberately
   not namespace-scoped. The wide form is **declined** rather than deferred
   and routed to the [blob storage roadmap](blob-storage-roadmap.md): it would
   be the server's first deduplication by hash, it would not save the
   expensive half (the digest arrives only at the end of the copy), and it
   needs a "find every blob with this hash" query that does not exist. "It
   may be better left to that plan" is therefore settled: it is.
5. **What does the API show?** Probably an `entries` listing on
   `GET /blobs/<uuid>` with a name-prefix filter and paging, a
   `contained_by` view on the member, and client-python accessors. Both the
   listing and `contained_by` filter by the caller's namespace (system
   callers excepted), using the existing visibility rules. A member blob
   can be shared between namespaces, so an unfiltered `contained_by` would
   reveal other namespaces' names and containers.

   **Answered by `D17`, `D18` and `D19`, and two of this question's premises
   were wrong.** Entries are not a field of the blob view but two endpoints of
   their own (`D17`, and sketch point 5). They are keyset-paged from their
   first commit (`D18`): `limit` defaults to 100 and caps at 1,000, the cursor
   is `after_name`, the reply carries `more_available`, and the server stops a
   page early once accumulated names exceed 1 MiB. Both endpoints filter to
   the caller's namespace, with a system caller seeing every namespace's rows
   (`D19`).

   The first wrong premise is paging: this plan said it should follow the
   [API query batching roadmap](api-query-batching-roadmap.md), which it
   cannot, because that roadmap is about N+1 `external_view()` batching and
   has landed no phase. Keyset paging over gRPC is already in the tree, landed
   by the deleted-object sweep plan, and `D18` copies it. Nothing here waits
   on that roadmap, on paging issue #1974, or on
   [bounded gRPC replies](PLAN-grpc-bounded-replies.md) — `D18` *is* the
   bounded answer that plan's own phase 2 asks for, so the obligation runs the
   other way. The second wrong premise is "using the existing visibility
   rules": there are none to inherit for a blob, so the filter is new work.
   `GET /blobs/<uuid>` is open to any authenticated caller and already
   discloses other namespaces' artifact uuids and a cluster-wide list of
   instances using the blob. That disclosure is recorded as a finding in phase
   0 and is not this plan's to fix.
6. **Name rules.** What is the maximum length, is the name bytes or UTF-8,
   and are `/`-separated paths given meaning, or left for S3 and the
   filesystem to interpret?

   **Answered by `D20`, `D21` and `D22`:** 512 *characters*, from one
   constant `BLOB_ENTRY_NAME_MAX_LENGTH` read by both the column and the
   published pattern, with an empty name refused. The character set is a
   deny-list, not an allow-list, because an entry name is a filename inside
   somebody's archive: the length and a control-character refusal are
   declared as a `pattern` (there is no `maxLength` constraint key), and the
   structural refusals — lone surrogates, leading or trailing whitespace, a
   leading or trailing `/`, an empty path segment, `.` or `..` as a whole
   segment — are enforced in the handler as well, because a schema check is
   rolled back by `API_VALIDATION_MODE=warn/off`. `/` is an ordinary
   character with no server-side meaning: not a delimiter, creating no parent
   entries, and never a URL path parameter. The prefix filter is a byte
   prefix, which is the subset of S3's prefix-and-delimiter model, so a
   `delimiter` parameter can be added later without changing a stored name.
7. **What happens in a rolling upgrade?** The capability token can be visible
   one deploy early, so an extraction might be routed to an old node. How is
   that refused cleanly? And what stops an old reader seeing a member kept
   alive only by an entry (an OVA's descriptor, manifest or certificate,
   which never become image artifacts) as unreferenced, and deleting it once
   the grace period has passed? That is silent data loss.

   **The question's own account of that hazard was wrong, not merely stale.**
   It said "an old cluster daemon's `Blob.ref_count` counts only
   `object_references`", and that is the one direction which cannot happen,
   because no daemon counts anything: `Blob.ref_count` is a call that ends in
   a `COUNT(*)` executed inside `sf-database`, in the process holding the
   MariaDB credentials. Both of the answers this question then offered are
   declined for the same reason. Gating on "every node runs the new code" has
   no mechanism that does not fail open — `get_minimum_object_version()`
   returns `inf` on a cold cache and skips nodes whose metrics are over 300
   seconds old, and it tracks object versions rather than code versions — and
   an `expires_at` or `last_used` refresh old code respects would have to be
   written by the very daemon that may still be old.

   **Answered by `D27`, `D28` and `D29`.** The count is a sum computed in
   exactly one place, `_direct_count_references_to` inside `sf-database`, and
   no reaper, cluster daemon or API handler computes its own. That closes the
   hazard above for *every* reader whatever its version, with no gate and no
   new mechanism. `D28` then works all three upgrade directions and finds two
   closed in code, one closed by construction, and one residual: a tier of two
   or more gateways part way through its own `serial: 1` roll, where one
   gateway commits an entry and another serves a count that omits it. This
   plan relies on deploy ordering for that window, knowingly, and owes
   `upgrades.md` a migration note saying so. `D29` is what the capability
   token is for, and it is not this (sketch point 8).
8. **Does a container need to be marked complete?** Entries arrive one
   extraction at a time, so a listing can show a partial set. Is that
   acceptable to clients such as a future "boot this stored appliance"
   path, or does a namespace need to mark its view of a container as
   fully extracted?

   **Deferred by `D23`,** which is the answer `D9` expected: the marker is
   additive, no client in phases 1 to 5 needs it, and nothing in the tree has
   a "view complete" concept to be consistent with. In exchange the listing is
   required never to imply completeness — no `complete` field, no total, and
   `more_available` documented as a statement about the page and never about
   the extraction. Four named observations bring it back, the likely one being
   phase 5 finding it cannot resume an interrupted import.
9. **How does a re-import find the earlier one?** For a re-import to
   upload nothing, the client must find the existing container blob before
   it uploads, by the `other` artifact's name or a label, or by checksum.
   Checksum lookup (`/blob_checksums/<algorithm>/<hash>`) exists, but the
   client must hash the whole OVA first. If neither is good enough, the
   success criterion narrows to "extracts nothing", and upload
   deduplication is left to the blob storage roadmap.

   **Answered by `D25`, and this question's framing was wrong too:** the
   lookup it wants already exists under a different name. An upload with no
   explicit `source_url` is given `sf://upload/<namespace>/<name>`, so the
   client resolves `GET /artifacts/<name>`, reads `blob_uuid` from the view,
   and confirms the candidate with
   `GET /blobs/<blob_uuid>/checksums/<algorithm>` against a digest of its
   local file. No server change at all. Checksum *search* is rejected as the
   discovery mechanism — it answers "does the cluster hold these bytes?",
   which is the upload-deduplication question, and it costs a full local hash
   first — and labels are rejected as a second naming convention over the
   same mechanism. Upload deduplication stays with the blob storage roadmap.
10. **What happens to a member whose extraction fails, or whose container
    is deleted mid-copy?** Point 3 writes the entry only after the copy, so
    a failed copy leaves an unreferenced `initial` blob. Does the
    existing reaper collect it, and on what timer? A container deleted
    during the copy must not gain an entry afterwards: the entry write has
    to check that the container still exists in the same transaction.

    **Answered by `D15` and `D16`.** The reaper *would* collect an in-flight
    extraction, 300 seconds after `fetched_at`, so the extraction heartbeats
    its member's `last_used` while bytes flow, which is the fix
    `http_fetch()` already carries for the same reason. A failed extraction
    leaves the member in `error` with a reason and unlinks the partial file,
    and the per-blob sweep collects an error blob after `BLOB_ERROR_RETENTION`
    — so no new reaper is needed. The container check is a guarded insert:
    one transaction whose first statement is a guarded `UPDATE` of the
    member's state row, whose second takes a write lock on the container's
    state row with `FOR UPDATE` (a snapshot read would see a container
    another transaction has already deleted), and whose third inserts the
    entry. Two residual windows are named rather than waved at, and the
    queue-latency one was #5182's to close. It is closed, by PR #5188
    (`5cb00491b1`): a blob that is the target of a pending mutating
    operation is no longer reaped
    (`daemons/cluster/main.py:552`, `scheduled_tasks.py:706-733`).
11. **What limits extraction?** Any reader of a container may extract
    from it, and until chunking lands every extraction is a full copy.
    One caller could ask for the same 10 GB range under many names, or
    for many overlapping ranges, and fill the cluster with blobs that
    live as long as somebody else's container. The options are to count
    extracted bytes against the extracting namespace's quota, cap the
    entries per (container, namespace), make exact-range reuse (question
    4) mandatory, or rate-limit the operation.

    **Answered by `D26`:** three limits adopted, one option rejected, one
    deferred. Per `(container, namespace)`, the distinct member blobs'
    lengths may not exceed `BLOB_EXTRACT_BYTES_MULTIPLE` (default 2) times
    the container's size, and the entry count may not exceed
    `BLOB_EXTRACT_MAX_ENTRIES` (default 500, which is what one page always
    shows); both are a 403 with a published stage rather than a 507, because
    the caller is hitting its own ceiling and no wait clears it. Per
    container, extractions are serialised through `runs_after` and the
    outstanding count is capped at `BLOB_EXTRACT_MAX_OUTSTANDING` (default
    16), which is a 429. Mandatory exact-range reuse is adopted as the first
    mitigation and counted once, here — and it is not sufficient, because a
    repeat under a different name now costs no bytes at all, so the entry cap
    exists *because* of reuse rather than beside it. Counting bytes against a
    namespace quota is **rejected**: a namespace quota exists but covers
    placement capacity only, and charging blob bytes would need a blob owner,
    which blobs do not have. Rate limiting is **deferred** with its mechanism
    and its trigger named.

## Execution

> **Still to be cut.** Phase 0 has resolved the open questions, so the
> decomposition below is no longer speculative about *what* each phase
> contains, but no phase after 0 has been planned or costed. Each item below
> carries the work phase 0's answers hand it.
>
> 0. Decisions pass: resolve the open questions, and settle the table shape
>    jointly with the blob storage roadmap's chunk list. (high effort) Done,
>    as [phase 0](PLAN-blob-containers-phase-00-decisions.md); its answers are
>    `D10` to `D30`.
> 1. Garbage-collection groundwork: **nothing of its own is left.** Every
>    deletion path already clears references
>    ([#4558](https://github.com/shakenfist/shakenfist/issues/4558), fixed by
>    PR #4609), over-long reference values are already refused on write
>    ([#4559](https://github.com/shakenfist/shakenfist/issues/4559), fixed by
>    PR #4803), and phase 0's `D7` moves the failed-count fix out of this plan
>    entirely into
>    [#5181](https://github.com/shakenfist/shakenfist/issues/5181), which was
>    fixed by PR #5189 and is on `develop`. What remains is the entries
>    table's own garbage collection, which is phase 2's deletion work, so this
>    phase dissolves into phase 2 rather than being planned. #5181 was a
>    prerequisite of phase 2 (sketch point 7) and is discharged, so phase 2
>    starts on its own first commit.
> 2. The two tables of `D10`, their three-layer access functions, `ref_count`
>    integration, and deletion. Specifically: `blob_entries` hand-built with
>    its own `_check_table_limits()` call and `blob_chunks` builder-made,
>    both with a schema version in `EXPECTED_SCHEMA_VERSIONS` (which is what
>    makes a new gateway refuse to start against an un-migrated database) and
>    both registered in `HARD_DELETE_BATCH_FUNCTIONS` and
>    `EXPECTED_TABLE_NAMES`; the entry and chunk terms added to
>    `_direct_count_references_to`, which is the only place the sum may be
>    computed (`D27`); the secondary indexes of `D19`
>    (`(member_blob_uuid, namespace, container_blob_uuid)`) and `D24`
>    (`(container_blob_uuid, offset, length)`); the paged `_direct_` accessor
>    carrying `D18`'s byte budget; the composed `CompleteBlobExtraction` RPC
>    of `D16`, with `D26`'s `SUM`/`COUNT` guard inside the same transaction;
>    and the `upgrades.md` migration note `D28` owes, written in the
>    `cluster_operation_targets` v3 house style, because it is the schema
>    change that creates the window.
> 3. `Blob.from_range()` and the extraction cluster operation: the single-pass
>    hashing of `D14`, which widens `verify_checksum()` to accept precomputed
>    digests for algorithms other than sha512; the `last_used` heartbeat of
>    `D15`; and either static fields on `NodeBlobOp` carrying the member
>    uuid, offset, length, name and namespace, or an operation type of its
>    own. The extraction task targets both blobs (`D26`) and must not be
>    classified observational.
> 4. The REST API and the client. `POST /blobs/<uuid>/extract` answering 202
>    (`D13`), the two listing endpoints of `D17` paged per `D18` and filtered
>    per `D19`, `BLOB_ENTRY_NAME_MAX_LENGTH` in `constants.py` with
>    `BLOB_ENTRY_NAME_PATTERN` beside the endpoint and the handler checks of
>    `D21`, a copy of the ceiling-equals-column test, the three config values
>    of `D26` with its 403 stage token and its 429, the reuse branch's effect
>    on the endpoint's published responses, and the `blob-extract` token as a
>    plain string with the comment `D29` asks for. Plus client-python methods
>    — a single-page accessor and an explicit generator, not a looping
>    wrapper — including the `artifact_type` fix
>    ([client-python#430](https://github.com/shakenfist/client-python/issues/430)).
> 5. The OVA plugin: upload the OVA as an `other` artifact, extract its
>    members, verify them against the manifest, and make bootable artifacts
>    from the disks. This phase's file lives in client-python-ova, because
>    the code does. It gains nothing server-side for open question 9, which
>    is the point of `D25`.
> 6. Push audit.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 0. Decisions pass | [phase 0](PLAN-blob-containers-phase-00-decisions.md) | Complete | 0212701d0b (#5184) |
| 1. Garbage-collection groundwork | — | Superseded | — |
| 2. The entries and chunks tables | [phase 2](PLAN-blob-containers-phase-02-tables.md) | In progress | — |
| 3. Extraction and `Blob.from_range()` | _to be created_ | Not started | — |
| 4. The REST API and the client | _to be created_ | Not started | — |
| 5. The OVA plugin | _to be created_ | Not started | — |
| 6. Push audit | _to be created_ | Not started | — |

Phase 1 is `Superseded` rather than `Abandoned` because its scope was done
rather than dropped: #4558 by PR #4609, #4559 by PR #4803, and the failed-count
fix by PR #5189 under `D7`. What was left of it is phase 2's deletion work, so
phase 2 is what replaced it.

The `Merged` column records what put each phase on `develop`: the merge commit
of its pull request, or an explicit `first..last` range where the phase landed
directly. It is filled in as each phase lands, so `—` means the phase has not
landed yet. A phase that lands in another repository records
`<repo> <sha> (#pr)`.

### Push audit

However the later phases are cut, the last one is the push audit. It runs
`PUSH-AUDIT.md` over what every phase of this plan landed, taken together
rather than the last phase alone, read from the recorded landings. Findings
land as their own pull request, and this plan is not complete until each is
resolved or declined in writing here. If the audit finds nothing, that is
recorded in one sentence.

## Agent guidance

This plan follows the standard Shaken Fist planning workflow described in
`PLAN-TEMPLATE.md`: all implementation work is done by sub-agents, the
management session plans and reviews, the master plan is created at high
effort, and each phase plan specifies per-step effort/model/isolation and a
detailed brief. See the template for the full execution model, planning-effort
guidance, step-level table format, and the management-session review
checklist. Nothing about this plan deviates from that model.

## Administration and logistics

### Success criteria

We will know this plan has been successfully implemented when:

* An OVA imported with the plugin is one `other` artifact. Its descriptor,
  manifest, certificate and disks are blobs recorded as its entries, and each
  disk is also a bootable `image` artifact.
* Re-importing the same OVA extracts nothing, found by artifact name and
  confirmed by one checksum (`D25`). It still uploads the OVA: `D25` declines
  checksum search as the discovery mechanism, and upload deduplication
  belongs to the blob storage roadmap.
* No deletion path leaves entries, or other references, behind a deleted blob
  or a deleted namespace, and a test proves it for each path.
* Extraction beyond the limits of phase 0's `D26` is refused: the per-pair
  byte budget and entry cap with a 403 and a published stage, and the
  outstanding-operation cap with a 429.
* A failed reference count never deletes a blob, and a test proves it. That
  was [#5181](https://github.com/shakenfist/shakenfist/issues/5181)'s to
  deliver rather than this plan's, and it has delivered it (PR #5189). Phase
  2's own count terms must raise on failure in the same way rather than
  returning zero.
* The rolling-upgrade contract holds, and is stated as `D28`'s table states
  it: an old reader against a new gateway, a new gateway against an
  un-migrated schema, and a new sf-api against a single old gateway are
  enforced in code; an old reaper meeting rows it cannot interpret is closed
  by construction, with a hard-delete backstop for rows it does not clear;
  and a mixed gateway tier part way through its own roll is covered by
  deploy ordering and a note in `upgrades.md`, not by code.
* Extraction is refused for a range outside the blob.
* A second namespace extracting from the same container cannot add, change
  or see the first namespace's entry names, and a test proves it.
* The code passes `pre-commit run --all-files` (flake8, stestr unit tests,
  mypy).
* New code follows existing patterns: object lifecycle in `baseobject.py`,
  MariaDB access via the three-layer direct/gRPC/public pattern, Pydantic
  schemas in `shakenfist/schema/`. Filtering is pushed down to SQL.
* There are unit tests and functional CI coverage, including an extraction
  whose member checksum is compared with one computed independently.
* Lines wrap at 120 characters; single quotes for strings, double quotes for
  docstrings.
* gRPC proto changes are regenerated with `tox -e genprotos`.
* `docs/user_guide/artifacts.md` and the developer guide's
  `subsystem_internals.md` describe entries and extraction.

### Future work

* **Mutable containers.** An S3-compatible API and a blob-backed filesystem,
  built as artifacts whose versions are container blobs.
* **Server-side transforms** for compressed members, such as gunzip of a
  member into a new blob.
* **Booting a stored appliance** from its OVA artifact, without the original
  file, by reading the descriptor entry from the cluster. This belongs to the
  OVA plugin's instance-creation work.
* **A client that hashes members while it uploads,** so that the server need
  not re-read a member to checksum it. This is worth designing together with
  the blob storage roadmap's checksum handling under chunking.
* **A completeness marker on a container,** deferred by phase 0's `D23`,
  which records the four triggers that would bring it back. Nothing stores
  whether every member of a container has been extracted, so a reader cannot
  tell a partial extraction from a complete one.
* **Rate limiting extraction,** deferred by phase 0's `D26` with its
  mechanism and its trigger named. `D26`'s byte budget and entry cap bound
  what one namespace can store per container; neither bounds the rate at
  which it asks.

### Bugs fixed during this work

_To be filled in as we go._ The survey for this placeholder filed
[#4558](https://github.com/shakenfist/shakenfist/issues/4558) (references
outlive a deleted blob),
[#4559](https://github.com/shakenfist/shakenfist/issues/4559) (over-long
`relationship_value` breaks reads) and
[client-python#430](https://github.com/shakenfist/client-python/issues/430)
(`artifact_type` is never sent). One further finding was reported
privately. The first two are fixed, by PR #4609 and PR #4803.

Phase 0 filed two more, and `D7` keeps both fixes outside this plan:
[#5181](https://github.com/shakenfist/shakenfist/issues/5181) (a failed blob
reference count reads as zero, so the reapers delete the blob) and
[#5182](https://github.com/shakenfist/shakenfist/issues/5182) (the reapers
delete a blob with a cluster operation pending against it). Both are now
fixed and on `develop`, by PR #5189 (`b3be88cde3`) and PR #5188
(`5cb00491b1`) respectively. Phase 0 also
recorded four findings it deliberately did not fix and no plan owns: the
cross-namespace disclosure on `GET /blobs/<uuid>`, the upload conversion
holding the artifact lock for six times the gunicorn worker's own timeout,
four documentation defects on the two blob-checksum routes, and five code
comments naming a `blob_hashes` index that was never built.

### Documentation index maintenance

This plan has been added to `docs/plans/index.md` (*Master plans* table) and
`docs/plans/order.yml`. Phase files, once created, are linked from the
Execution table above only -- not from `index.md`, which lists master plans
only, and not from `order.yml`. That table is the only path to them.

### Back brief

Before executing any step of this plan, please back brief the operator as to
your understanding of the plan and how the work you intend to do aligns with
that plan.
