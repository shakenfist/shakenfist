# Blobs as containers phase 0: the decisions pass

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly and ground your answers in
what the code actually does today. Do not speculate when you could read
instead. Flag uncertainty explicitly.

This is phase 0 of [`PLAN-blob-containers.md`](PLAN-blob-containers.md).
Read that master plan in full first: its *Situation*, its *What a survey
of `develop` found*, its *Mission and problem statement*, its *Sketch of
a direction* points 1 to 8, and all eleven of its open questions. The
eleven questions are the work of this phase; the sketch is a set of
leanings this phase confirms or overturns.

Read also the [blob storage roadmap](blob-storage-roadmap.md), phase 2
("Composite Blobs and Lazy Deduplication") and its *Chunk Storage*
warning box. **That phase is recorded as `Blocked` on this phase**, so
this is not a plan that only serves its own master plan.

**Numbering.** In this file a bare `D`*n* is a decision of this phase
plan, about how the phase runs. A question of the master plan is written
"`OQ1`" through "`OQ11`", numbered as that plan numbers them. A sketch
leaning of the master plan is written "sketch point 3". A decision of the
blob storage roadmap is written "the roadmap's" and named.

Citations below are into `develop` at `1e4deca8aa` unless stated
otherwise.

## Planning effort

High, as the master plan's Execution list specifies for this phase
("Decisions pass ... (high effort)"), and the review effort is high too.

Three of this phase's answers are expensive to get wrong in a way that
is cheap to get wrong now. `OQ1` picks a table shape that two plans
build on and that a migration makes permanent. `OQ7` decides where a
reference count is computed, and the failure mode of deciding it wrongly
is deleting a member blob that is still in use. `OQ6` picks a name
column whose width and collation cannot be widened later without
restructuring a primary key, which `blob_hashes` already demonstrates
(`shakenfist/schema/blob_hash.py:62-70`: its key costs 3,060 of
InnoDB's 3,072 bytes, and the model's own comment says none of the three
columns can be widened past 255 "without restructuring the key").

## Scope

In:

- Answer `OQ1` to `OQ11` against current `develop`, or record which are
  deferred and why, as numbered decisions this phase *produces* into its
  Results section.
- Settle the parts-table shape jointly with the blob storage roadmap's
  chunk list (`OQ1`), write the answer into that roadmap's phase 2
  section, and clear the blocker that phase carries.
- Leave the later phases, in this plan and in that roadmap, a decisions
  document they cite by this plan's own `D` numbers.
- File issues for the two live defects the survey confirmed, so that
  neither plan has to carry them (`D7`).

Out:

- **Any production code, schema, API, proto or client change.** Those are
  phases 1 to 6. A throwaway Pydantic model declared only to make the
  schema builder accept or refuse a key (`D4`) is a probe, not a change,
  and is not committed.
- Fixing the two live defects. This phase decides what they are and
  files them; the fixes land as their own pull requests, outside both
  plans (`D7`).
- Deciding how an S3-compatible API or a blob-backed filesystem uses
  entries. The master plan's non-goals keep mutable containers out, and
  this phase must only avoid precluding them.
- The OVA plugin's own design. That is phase 5 and it lives in
  client-python-ova.
- Content-defined chunking itself. This phase decides the table the
  roadmap's phase 2 will use; it does not design chunking.

## What the survey found

Surveyed against `develop` at `1e4deca8aa` on 2026-12-02. The master
plan was surveyed at `33be36b8aa` on 2026-10-17, 1,358 commits earlier,
and most of its code citations had moved. **Those citations have been
re-grounded in the master plan as part of this planning commit, so this
section records what changed rather than listing edits still to make.**
Three of its factual claims were wrong rather than merely stale, and
four survey findings change what the questions mean.

### What was wrong, not just moved

- **Blobs have no `creating` state.** Sketch point 3 says the new blob
  "reports `creating` until it is done, as uploads do". Neither half
  holds. `Blob.state_targets` is initial/created/error/deleted
  (`shakenfist/blob.py:106-112`); `creating` is an *Artifact* state
  (`baseobject.py:198`). And an upload does not report progress at all:
  `POST /artifacts/upload/<name>` converts synchronously —
  `shutil.move`, `Blob.new`, `state = CREATED`, `observe()`,
  `verify_checksum()` inline, `request_replication()`
  (`external_api/artifact.py:666-690`) — and returns the finished
  artifact view. A 10 GB copy and hash inside one request is the
  existing precedent, not an asynchronous one. Corrected in the master
  plan.
- **#4559 is fixed.** The master plan says `relationship_value` is
  "capped at 64 characters by the model but not on write". It is capped
  at 255 (`RELATIONSHIP_VALUE_MAX_LENGTH`,
  `schema/object_reference.py:29`) and enforced on write
  (`validate_relationship_value`, `:36`, called from `mariadb.py:9567`
  and `:10808`), by PR #4803. The master plan's Execution list still
  carries that work in phase 1; corrected. 255 is still too short for a
  tar member name over 100 characters or a 1024-byte S3 key, so the
  conclusion survives its premise.
- **`cascading_delete` no longer exists.** The master plan describes it
  as the only path that removes a deleted blob's references, and only
  for `TRANSCODE` and `DEPENDS_ON`. That was true before #4558;
  `Blob._state_update` (`blob.py:683-705`) now calls
  `_remove_references_held()` (`:707-712`), which removes every
  relationship, and `mariadb_hard_delete.py:394-400` is the backstop.
  The master plan already said "since fixed" but kept the present-tense
  account around it; rewritten into the past tense.

### What changes what the questions mean

- **A 1024-character name cannot be in any index, at all.** This is the
  finding that most constrains the design, and it is arithmetic, not
  judgement. InnoDB's index key limit is 3,072 bytes
  (`MAX_INDEX_KEY_BYTES`, `schema/sqlalchemy.py:328`) and utf8mb4 costs
  four bytes per character, so a lone `VARCHAR(1024)` is 4,096 bytes and
  over the limit by itself, before any companion column. The schema
  builder enforces this at definition time (`_check_table_limits`,
  `sqlalchemy.py:533-582`), so the unit suite refuses the declaration
  rather than MariaDB refusing the DDL. The builder also honours only
  *widening* of a `str` field, so a `max_length` below 255 still builds
  `VARCHAR(255)` (`sqlalchemy.py:473-492`), and it supports **no prefix
  index length at all**. `D4` turns this into a decision.
- **The reference count is computed inside sf-database.** `Blob.ref_count`
  (`blob.py:453-465`) calls `mariadb.count_references_to` (`:10914`),
  which on any node without direct MariaDB goes over gRPC to the
  `CountReferencesTo` servicer (`daemons/database/main.py:1813`) and into
  `_direct_count_references_to` (`mariadb.py:9768`), a `COUNT(*)`
  executed in the gateway. This relocates `OQ7` almost entirely: see
  `D6`.
- **The reaper deletes `initial` blobs, and would delete one mid-copy.**
  The cluster pass walks `get_active_blob_uuids()` (initial and created)
  and deletes at `ref_count < 1` once `last_used or fetched_at` is more
  than 300 seconds old (`daemons/cluster/main.py:449-468`). Sketch point
  3 writes the entry only *after* the copy, so a 10 GB extraction is an
  unreferenced `initial` blob for longer than the grace period and is
  reaped mid-copy. The answer is already in the tree: that code's own
  comment names the precedent, because `http_fetch()` refreshes
  `last_used` as a heartbeat while data flows, for exactly this reason
  (issue 4000). The per-blob sweep is not a second exposure — it only
  visits created and error blobs (`daemons/cluster/scheduled_tasks.py:599-600`).
- **A blob-targeted cluster operation is admin-only.** Non-system
  namespaces cannot read a cluster operation whose only target is a blob,
  either by operation uuid or by `?target_object_type=blob`
  (`external_api/clusteroperation.py:64-100`, `:396-415`). `GET /blobs`
  is admin-only too (`external_api/blob.py:333`). So "the client polls the
  operation" is not available to the caller who would be extracting,
  which `OQ2` has to answer around.

### Smaller findings the decisions rest on

- **There is no server-side deduplication by hash.** `find_blob_by_hash`
  (`mariadb.py:11096`) is `LIMIT 1` with one real caller, the
  `/blob_checksums/<algorithm>/<hash>` endpoint
  (`external_api/blob.py:438`). Deduplication today is client-driven:
  the client looks a hash up and passes `blob_uuid` to
  `POST /artifacts/upload/<name>` (`external_api/artifact.py:567-575`).
  Sketch point 5 says "identical uploads are deduplicated by sha512",
  which is true of the client, not the server. The reasoning in that
  point still holds, because the client's deduplication is what makes a
  creating-namespace field on the blob unreliable.
- **No listing endpoint pages, and the roadmap `OQ5` defers to is not a
  paging design.** The [API query batching
  roadmap](api-query-batching-roadmap.md) is about N+1 `external_view()`
  batching and has landed no phase. Paging is open issue #1974, and
  [bounded gRPC replies](PLAN-grpc-bounded-replies.md) (not started)
  covers the oversized-reply half, which a large entries listing would
  hit. `OQ5` cannot "follow" the batching roadmap, because there is
  nothing there yet to follow.
- **`GET /blobs/<uuid>` already leaks across namespaces.** It is open to
  any authenticated caller (`external_api/blob.py:116-126` only 404s) and
  already returns `references_to` and `references_from` grouped dicts
  (`blob.py:311-315`), filtered only for Node endpoints
  (`schema/object_reference.py:157-204`). So an `artifact_index`
  reference already discloses other namespaces' artifact uuids, and
  `instances` lists every instance using the blob. `OQ5`'s "using the
  existing visibility rules" therefore has no rule to inherit for blobs:
  a namespace filter on entries would be new work, and the existing
  disclosure is a separate matter this phase notes rather than fixes.
- **There is no cluster-wide "every node runs new code" gate**, and the
  nearest thing fails open twice. `get_minimum_object_version()`
  (`baseobject.py:152`) tracks *object versions*, not code versions; its
  `minimum` starts at `inf` and only shrinks when a node reports a
  version, and nodes whose metrics are older than 300 seconds are
  skipped entirely (`baseobject.py:100-125`). So a cold cache and a
  single stale node both read as "everything is upgraded". A capability
  predicate built naively on it would advertise during exactly the
  window it was meant to guard. `ConditionalCapability`
  (`external_api/app.py:435`) is a real mechanism and its one user is
  `vdi-console-proxy` gated on `config.KERBSIDE_URL`, but the project
  already accepts that tokens can be one rolling deploy stale, on the
  premise that a stale request "fails safely" (`app.py:408-428`, issue
  4076) — a premise that does not cover extraction.
- **No per-namespace storage quota was found** to count extracted bytes
  against. The fetch path emits `EVENT_TYPE_USAGE` events carrying
  `bytes` but nothing enforces a limit. The survey did not search
  exhaustively, so `OQ11` treats this as unverified and `D5` makes
  confirming it a step.
- **`Blob.from_range()` does not exist**, but the read half does:
  `GET /blobs/<uuid>/data?offset=&limit=` seeks and reads
  (`external_api/blob.py:232-320`, `_read_file` at `:46-55`) and proxies
  to a node holding the blob when this one does not
  (`_open_remote`, `:58-100`).
- **Nothing of this plan has shipped.** No `blob-extract` token, no
  `from_range`, no entries table, no CHUNK or ENTRY relationship type, no
  branch, worktree or pull request.
- Two further citation groups moved without their claims changing: the
  three `RelationshipType(row.relationship)` sites that catch only
  `OperationalError` are now `mariadb.py:9690`, `:9746` and `:9933`, and
  the servicer behaviours are at `daemons/database/main.py:1749-1753`
  (returns `[]`) and `:1803-1812` (INTERNAL), with the unknown-filter
  behaviour at `:1724-1727` and `:1771-1774`. #4557 is closed. The full
  re-grounded set is in the master plan.

Nothing else in the master plan's survey section or sketch was found
wrong: the `object_references` primary-key argument, the chunk-list
claim, the mission, the non-goals and the success criteria all stand.

## Decisions this phase makes about how it runs

- **`D1`. The deliverable is decisions, not code.** The phase is complete
  when each of `OQ1` to `OQ11` has a numbered answer or a recorded
  deferral in this file's Results section, the joint `OQ1` answer is
  written into the blob storage roadmap, and the two issues of `D7` are
  filed. Nothing in `shakenfist/` changes.
- **`D2`. This file is the decisions document.** The answers are written
  into a Results section here as the phase executes, and later phases of
  both plans cite them as "phase 0's `D`*n*". There is no separate
  successor file. **Each answer gets a heading of exactly the form
  ``### `OQ7`: what the rolling upgrade contract is``** — the question's
  own number first, one heading per question — because the Definition of
  done greps for that shape to prove each question was answered once and
  only once. An answer buried in prose under somebody else's heading is
  not counted. This follows
  [`PLAN-placeable-capacity-phase-00-decisions.md`](PLAN-placeable-capacity-phase-00-decisions.md),
  whose `Q3`-`Q8` answers live in its own Results section and are cited
  by number from its later phases.
- **`D3`. `OQ1` is answered first, and it gates the rest.** The table
  shape is the only question two plans share, and `OQ5`, `OQ6`, `OQ8` and
  `OQ11` all read differently depending on its answer. It is therefore
  step `0a`, alone, and no other step starts until the management session
  has accepted its answer. The answer is recorded in three places: here,
  in the master plan's sketch point 1, and in the blob storage roadmap's
  phase 2 section, which is `Blocked` on it.
- **`D4`. The key arithmetic is a constraint, and the answer must be
  proved by the builder, not by arithmetic alone.** `OQ6`'s name column
  cannot hold 1,024 characters inside any index. Step `0a` must choose
  between three shapes and say which, with the cost of each:
  1. cap the name at a width that fits — at most 768 characters with no
     companion columns at all, and 673 with a `CHAR(32)` container and a
     `VARCHAR(63)` namespace, which itself needs a hand-built table
     because the builder floors a `str` at `VARCHAR(255)`;
  2. hand-build the table, which is the only route to a key costed
     in bytes rather than characters: `sa.LargeBinary(1024)` renders as
     `VARBINARY(1024)` and costs 1,024 bytes rather than 4,096, which
     gives byte-exact, case-sensitive, no-PAD comparison matching S3's
     "1,024 bytes of UTF-8" and a key of 1,404 bytes beside a
     `CHAR(32)` container and a `VARCHAR(63)` namespace. Nothing in the
     tree uses `VARBINARY` today, and the builder maps a `bytes` field
     to an unbounded `sa.LargeBinary()` (`schema/sqlalchemy.py:292`),
     which is a `BLOB` and is listed as an off-page type (`:344`), so
     this is new ground rather than a precedent to follow. What
     `federation_replay` is the precedent for is the *other* half of
     the problem: a hand-built table whose text column names its
     collation, `sa.String(128, collation='utf8mb4_nopad_bin')`
     (`mariadb.py:2890-2899`). A collation does not change the byte
     width, so hand-building a `String(1024)` would fix the comparison
     rules and leave the key limit broken;
  3. key on a fixed-width digest of the name, with the name itself
     unindexed and a hand-written prefix index for prefix queries.
  Whichever is chosen, the step declares a throwaway Pydantic model and
  confirms the builder accepts it, because `_check_table_limits` refuses
  an over-limit key at definition time. An arithmetic argument that the
  builder has not agreed with is not an answer.
  **The step must also decide collation.** A builder-made column inherits
  the database default, which may be `utf8mb4_general_ci` and PAD SPACE
  (`mariadb.py:1636-1644`), so `Disk1` would collide with `disk1` and
  `x ` with `x`. For names that are byte-exact keys that is wrong, and
  the live test suite already runs `utf8mb4_bin` for this reason
  (`mariadb.py:28584`).
- **`D5`. The remaining questions are decided in four groups**, each a
  step, because within a group the answers constrain each other and
  deciding them apart produces a contradiction:
  - **extraction lifecycle** — `OQ2` (what an extraction returns and how
    a client waits), `OQ3` (checksums now or lazily), `OQ10` (what reaps
    a failed or orphaned member). These are one question wearing three
    hats: all three turn on whether extraction is synchronous like an
    upload or asynchronous like a fetch.
  - **surface and naming** — `OQ5` (what the API shows and how it pages),
    `OQ6` (name rules), `OQ8` (whether a container is marked complete).
    `OQ6` is partly settled by `0a`; this step settles the rest.
  - **reuse and abuse** — `OQ4` (reuse an existing blob), `OQ9` (how a
    re-import finds the earlier container), `OQ11` (what limits
    extraction). These interact directly: making exact-range reuse
    mandatory is simultaneously `OQ4`'s narrow answer and `OQ11`'s
    cheapest mitigation, so deciding them separately would either
    double-count the mitigation or miss it. This step also confirms or
    refutes the survey's unverified finding that no per-namespace storage
    quota exists.
  - **upgrade safety** — `OQ7`, plus where the entry count is computed,
    plus what the capability token guards if it is still needed.
- **`D6`. `OQ7` is answered by choosing a layer, not by inventing a
  version gate.** The master plan offers two options — gate the
  capability on an upgrade check, or have members carry an `expires_at`
  refresh old code respects. The survey makes a third available and it is
  better than both: because the count executes inside sf-database
  (`_direct_count_references_to`, `mariadb.py:9768`), counting entries
  *there* protects an old cluster daemon calling an upgraded gateway
  automatically, with no gate and no new mechanism. What remains is the
  reverse case, a new daemon against an old gateway, which the documented
  upgrade order already closes by rolling gateways first
  (`docs/operator_guide/upgrades.md:540-570`). Step `0e` must state
  plainly whether that documented ordering is *enforced* or merely
  documented, and if merely documented, whether this plan is content to
  rely on it — that is a judgement, and it is the one place `OQ7` can
  still go wrong. The step must not build its answer on
  `get_minimum_object_version()` without addressing both fail-open paths
  above.
- **`D7`. The two live defects are filed as issues and fixed outside both
  plans.** They are: a failed reference count reading as zero
  (`count_references_to` returns 0 on error, `mariadb.py:9806` and
  `:10477`), and the 300-second reaper window that would delete an
  in-flight extraction (`daemons/cluster/main.py:449-468`). Both exist
  today, both are made acute by *either* plan, and neither plan owns
  them. Filing them separately means the roadmap's phase 2 does not wait
  on this plan's phase 1 to be safe, and the fixes can land on their own
  merits — the first is a latent data-loss bug regardless of whether
  either plan ever ships. The master plan's sketch point 7 claims this
  plan "fixes it rather than inheriting it"; `0e` amends that to say
  where the fix actually lands. Phase 1 of the master plan then narrows
  to the entries table's own garbage collection.
- **`D8`. Every answer names the code it rests on and what would falsify
  it.** Each decision cites `file:line` at a stated commit, and says what
  observation would make it wrong. This is why the phase is worth its
  effort level: the master plan's own survey was accurate when written
  and three of its claims were false fourteen months later, so an answer
  that cannot be rechecked is an answer that will quietly rot the same
  way.
- **`D9`. Deferral is an allowed answer, recorded as one.** `OQ8` is the
  likely candidate: no client needs it, no "view complete" concept exists
  anywhere, and the marker is additive, so deciding it later costs
  nothing. A deferral must say what would bring the question back.

The answers to `OQ1` to `OQ11` are the decisions this phase *produces*.
They are written into the Results section as it executes, and are not
pre-empted here. Two places where the evidence already points hard are
noted above (`D4`'s arithmetic, `D6`'s layer) because the pointing is
arithmetic and code reading rather than preference; the steps may still
overturn them with reasons.

## Step plan

All steps run in this phase's worktree, `../shakenfist-wt-bc-p00`, and
**strictly in sequence**. Two reasons, both learned elsewhere in this
repository: `pre-commit`'s stash is repository-wide, so two agents in one
worktree silently revert each other, and this phase's steps all write to
one file, so a concurrent write loses an answer.

`0a` gates everything (`D3`). `0c` depends on `0a` for the name column.
`0e` depends on `0a` for where entries live. `0b` is independent of `0a`
in principle but runs after it anyway, so that every step writes into a
Results section whose table shape is settled.

Every step re-checks its own citations against `develop` before relying
on them, and records the commit it checked at.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 0a | xhigh | opus | none | **Answer `OQ1`: one parts table or two, and the key that follows.** Read `D3` and `D4`, the master plan's sketch point 1 and `OQ1`, and the blob storage roadmap's *Chunk Storage* section with its warning box. The two candidates differ more than the plans say, so characterise them before choosing: a chunk list is positional, tiles its composite exactly with no gaps, is namespace-free, and *defines* the composite's bytes, so losing a row corrupts the blob; an entry list is sparse, named, namespace-scoped, and *describes* bytes that already exist, so losing a row loses a name and nothing else. State whether one table with a kind column, or two tables, serves both — and if one table, say which columns are null for which kind and what the primary key is for each, since a single key cannot be both `(composite, position)` and `(container, namespace, name)`. Then settle the key per `D4`: pick one of its three shapes, show the byte arithmetic against `MAX_INDEX_KEY_BYTES` (`schema/sqlalchemy.py:328`), **declare a throwaway Pydantic model and run the unit suite to confirm `_check_table_limits` (`sqlalchemy.py:533-582`) accepts it**, and delete the probe. Decide collation explicitly (`D4`'s second paragraph). Follow the repository's table conventions, naming them for later phases: model in `shakenfist/schema/`, `sql_indexes` via `model_config` as `schema/blob_hash.py:47-61` does, a `_get_<x>_table()` getter under `TABLE_CREATION_LOCK` (`mariadb.py:3917-3941`), an `X_VERSION` constant with an `EXPECTED_SCHEMA_VERSIONS` entry and `_ensure_x_schema()` (`mariadb.py:3944-3985`), the three-layer `_direct_`/`_grpc_`/public accessors, a servicer method with its monitor counter, and registration in `HARD_DELETE_BATCH_FUNCTIONS` under `ObjectType.BLOB` (`mariadb_hard_delete.py:394-400`) and in `EXPECTED_TABLE_NAMES` (`tests/test_mariadb_schema_concurrency.py:154`). Do not write any of that code. Output: the `OQ1` answer, the key and collation decision, and the conventions list, into the Results section. Commit subject: "Decide the blob parts table shape." |
| 0b | high | opus | none | **Answer `OQ2`, `OQ3` and `OQ10`: the extraction lifecycle.** Read `D5`'s first group and the survey findings on the `creating` state, the admin-only operation surface and the reaper. The pivot is synchronous or asynchronous. Synchronous has a real precedent — the upload conversion copies and hashes a multi-gigabyte file inside one request (`external_api/artifact.py:666-690`) — and it makes `OQ2` and `OQ10` nearly vanish. Asynchronous follows the artifact fetch, which returns immediately with `last_cluster_operation` and `has_pending_operations` (`artifact.py:446-515`) and is polled through `GET /artifacts/<ref>/clusteroperations`; but a blob's `external_view()` carries neither field (`blob.py:276-317`), and a blob-targeted operation is admin-only (`external_api/clusteroperation.py:64-100`), so asynchronous means designing a non-admin wait surface for blobs that does not exist. Decide, and say what the caller polls if asynchronous. For `OQ3`, note that only sha512 is guaranteed synchronously: `verify_checksum(urgent=True)` records sha512 inline and queues the rest as a background `NodeBlobOp` (`blob.py:1096-1241`, `BLOB_HASH_ALGORITHMS` at `constants.py:135`), while OVA manifests use sha256 — so decide whether extraction hashes eagerly, and with which algorithms, given `http_fetch` already hashes while streaming and passes `hash=` (`blob.py:905-950`), which is the precedent for not re-reading the bytes. For `OQ10`, the reaper deletes unreferenced `initial` blobs after 300 seconds (`daemons/cluster/main.py:449-468`) and the fix is the `http_fetch` heartbeat that code's own comment names (issue 4000); decide whether extraction heartbeats, writes its entry first, or is covered some other way, and state the transactional check that stops an entry appearing under a container deleted mid-copy. Output: three answers into Results. Commit subject: "Decide the extraction lifecycle." |
| 0c | high | opus | none | **Answer `OQ5`, `OQ6` and `OQ8`: surface, names and completeness.** Read `D5`'s second group and `0a`'s answer, which has already fixed the name column's width and collation — this step decides the rules on top of it: maximum length as a documented API constraint, bytes or characters, whether `/` is given meaning or left to S3 and a future filesystem, and whether existing precedent binds (artifact names are `VARCHAR(255)` indexed, `schema/artifact_data.py:57`; labels permit at most one `/`; `NAMESPACE_NAME_MAX_LENGTH` is 63, `constants.py:30`). Declare the rules where `validation.py` can compile them, as `external_api/base.py:1616` does for other constraints. For `OQ5`, the master plan says paging should follow the API query batching roadmap; it cannot, because that roadmap has landed no phase and is about N+1 batching, while paging is open issue #1974 and oversized gRPC replies are [bounded gRPC replies](PLAN-grpc-bounded-replies.md), not started. So decide what paging this plan needs, where it comes from, and whether an entries listing must wait on either. Decide the namespace filter on `entries` and `contained_by`, noting that this is new work rather than inherited: `GET /blobs/<uuid>` is open to any authenticated caller and already discloses other namespaces' artifact uuids and instances through `references_to`/`references_from` (`blob.py:311-315`, filtered only for Node endpoints, `schema/object_reference.py:157-204`). Record that pre-existing disclosure as a finding; do not fix it. For `OQ8`, `D9` expects a deferral — if you defer, say what brings it back. Output: three answers into Results. Commit subject: "Decide the entries API surface and name rules." |
| 0d | high | opus | none | **Answer `OQ4`, `OQ9` and `OQ11`: reuse, re-import and limits.** Read `D5`'s third group. These three are one trade: mandatory exact-range reuse answers `OQ4` narrowly and is simultaneously `OQ11`'s cheapest mitigation, so decide them together and do not count the mitigation twice. For `OQ4`, note there is no server-side deduplication by hash at all — `find_blob_by_hash` is `LIMIT 1` with one caller (`mariadb.py:11096`, `external_api/blob.py:438`), and today's deduplication is the client looking up a hash and passing `blob_uuid` to the upload endpoint (`external_api/artifact.py:567-575`) — so sha512 reuse on extraction would be the server's first, and belongs to the blob storage roadmap if anywhere. The narrow form needs no hashing: an extraction matching an existing `(container, offset, length)` is identical by construction. For `OQ9`, the master plan frames this as needing a checksum lookup, but name lookup already works: an upload's default source URL is `sf://upload/<namespace>/<name>` (`artifact.py:615-617`), `owned_from_url` resolves it, and `GET /artifacts/<ref>` returns `blob_uuid` — so decide whether a re-import finds its container by name, by label, or by checksum via `/blob_checksums/<algorithm>/<hash>` (`external_api/blob.py:417-450`, which returns JSON null with HTTP 200 rather than 404 when unknown, a detail a client must handle). For `OQ11`, first **confirm or refute** that no per-namespace storage quota exists — the survey did not search exhaustively and flagged this unverified. Then decide among the master plan's four options, remembering that until chunking lands every extraction is a full copy and any reader of a container may ask for one. Output: three answers into Results, including the quota verdict. Commit subject: "Decide extraction reuse and limits." |
| 0e | high | opus | none | **Answer `OQ7` and place the two defect fixes.** Read `D6` and `D7`, and `0a`'s answer. Establish where the entry count must be computed so that a rolling upgrade cannot delete a live member: the count runs inside sf-database today (`Blob.ref_count` at `blob.py:453-465` → `count_references_to` at `mariadb.py:10914` → gRPC → `CountReferencesTo` at `daemons/database/main.py:1813` → `_direct_count_references_to` at `mariadb.py:9768`), so counting entries there protects an old cluster daemon against an upgraded gateway with no gate at all. Work through all three directions — old daemon/new gateway, new daemon/old gateway, and old reaper meeting rows it cannot interpret — and state which the documented upgrade order covers (`docs/operator_guide/upgrades.md:540-570`, gateways first, schema first) and whether it is *enforced* or only documented. If your answer relies on documentation rather than a check, say so explicitly: that is the judgement `D6` asks for, and a reviewer will press on it. If you reach for `get_minimum_object_version()` (`baseobject.py:152`), you must address both fail-open paths — `inf` on a cold cache, and nodes with metrics older than 300 seconds being skipped (`baseobject.py:100-125`) — and `ConditionalCapability` (`external_api/app.py:435`) evaluates its predicate on every root-page render, so a fail-open predicate advertises during the window it guards. Then decide what `blob-extract` is still for, given the project already accepts one-rolling-deploy staleness on the premise that a stale request fails safely (`app.py:408-428`, issue 4076), a premise that does not cover an extraction whose result an old reaper deletes. Finally, per `D7`, file the two issues (failed count reads as zero; the 300-second window for an in-flight extraction), record their numbers, and amend the master plan's sketch point 7, which currently claims this plan fixes the first. Output: the `OQ7` answer, the three-direction analysis, the issue numbers. Commit subject: "Decide the rolling upgrade contract for entries." |
| 0f | high | opus | none | **Assemble, cross-check, and unblock the roadmap.** Confirm each of `OQ1` to `OQ11` is answered or deferred exactly once, and that no answer contradicts another — in particular that `0c`'s name rules match `0a`'s column, that `0d`'s mandatory-reuse decision is consistent with `0b`'s lifecycle, and that `0e`'s count location is consistent with `0a`'s table. Check every answer against the master plan's non-goals and against the blob storage roadmap's phase 2, and amend both plans where an answer moved them: the master plan's sketch points 1, 3, 5, 6 and 7 and its Execution decomposition, and the roadmap's phase 2 *Chunk Storage* section, its `Prerequisites` line and its `Status`. Run the citation check of the Definition of done over this file and the two master plans. Then clear the roadmap's blocker: `plan-blockers resolve b1 --plan blob-storage-roadmap --repo shakenfist/shakenfist`, and supersede this phase's progress notes with one note saying what the next phase starts from. Do not touch code. Commit subject: "Close out the blob containers decisions pass." |

## Risks and mitigations

- **`OQ1` is decided for two plans by the plan that happens to be
  planned first, and the roadmap's phase 2 inherits it.** This is the
  structural risk of the whole phase. Mitigation: `0a`'s brief forces the
  two candidates to be characterised on their own terms before a shape is
  chosen, rather than asked "can these share a table?", which invites
  yes. The answer is written into the roadmap's own section rather than
  only here, so its next reader sees the decision where they need it.
  Who checks: the management session reviews `0a` before any other step
  runs (`D3`), and this is the gate named in the back brief.
- **A decisions phase produces agreement and no evidence.** Eleven
  questions answered persuasively in one file is a document that reads
  well and may be wrong. Mitigation: `D8` requires each answer to cite
  code and name its falsifier, `D4` requires the key answer to be proved
  by running the schema builder rather than by arithmetic, and the
  Definition of done's citation check is a script rather than a promise.
  Who checks: the management session rejects any answer whose citation
  does not resolve, which the script makes cheap.
- **The phase decides the easy questions well and the dangerous one
  loosely.** `OQ7`'s failure mode is deleting a member blob, and it is
  also the question where an agent is most likely to reach for a
  mechanism that looks like a gate and is not. Mitigation: `D6` names the
  third option and the two fail-open paths explicitly, and `0e`'s brief
  requires all three upgrade directions to be worked and requires the
  step to say outright if its answer rests on documentation rather than
  enforcement. Who checks: the management session, against the three
  directions as a checklist.
- **`D7` reads as scope-dodging.** Moving two defects out of both plans
  could be a way of not fixing them. Mitigation: `0e` files them as
  issues with numbers recorded here, and the Definition of done requires
  the numbers, so the handover is visible rather than implied. The
  argument for it is that the first defect is a latent data-loss bug
  whether or not either plan ships, and tying its fix to a plan that is
  blocked is what keeps it unfixed.
- **The master plan's remaining citations rot again.** Fourteen months
  moved almost every line reference in it. Mitigation: this planning
  commit re-grounds them and stamps the commit they were checked at, and
  `D8` requires the same of every new answer. This does not stop the rot;
  it makes the next survey cheap.
- **Two branches touch `PLAN-blob-containers.md`.** The corrections on
  `blob-storage-survey-2026-12-02` edit its open question 1 while this
  branch edits its citations and Execution table. Mitigation: they are
  different hunks and land in a stated order, corrections first; this
  branch rebases.

## Definition of done

Falsifiable, and checked in this order:

1. Each of `OQ1` through `OQ11` appears in the Results section exactly
   once, with either a numbered answer or a deferral that says what
   brings it back. Checkable:
   ```
   for n in $(seq 1 11); do
     c=$(grep -c "^### \`OQ$n\`" \
         docs/plans/PLAN-blob-containers-phase-00-decisions.md)
     [ "$c" = 1 ] || echo "OQ$n appears $c times"
   done
   ```
2. The `OQ1` answer appears in all three places `D3` requires: this
   file's Results, the master plan's sketch point 1, and the blob storage
   roadmap's phase 2 section. The roadmap's phase 2 `Status` is no longer
   `Blocked` and its `Prerequisites` line no longer says the decision is
   outstanding.
3. `plan-blockers status --plan blob-storage-roadmap` reports no
   outstanding blocker.
4. The chosen key is accepted by the schema builder, demonstrated by the
   probe of `D4` having been run, with its output quoted in Results. The
   arithmetic in Results sums to at most 3,072 bytes.
5. Collation is stated explicitly for every text column of the chosen
   table, with a reason, and the reason addresses case sensitivity and
   PAD SPACE.
6. Every `file:line` citation in this file and in the two master plans
   resolves to content matching its claim, at a commit named in each
   file. Checkable: extract each `` `path:line` `` and
   `` `path:line-line` `` citation and confirm the path exists and the
   line is within the file's length, then spot-read the ten that carry
   the most weight. A citation that points past the end of its file is a
   hard failure.
7. `OQ7`'s answer works all three upgrade directions — old daemon with
   new gateway, new daemon with old gateway, old reaper meeting rows it
   cannot interpret — and states for each whether the protection is
   enforced in code or documented in `upgrades.md`.
8. The two issues of `D7` exist, their numbers are recorded in Results,
   and the master plan's sketch point 7 no longer claims this plan fixes
   the failed-count defect.
9. No file under `shakenfist/` changed: `git diff --stat develop -- shakenfist/`
   is empty. The `D4` probe is not in the tree.
10. `pre-commit run --all-files` passes, including
    `check-plan-status`, so the index arithmetic and the master plan's
    Execution table agree.
11. The master plan's three wrong claims stay corrected: no text says a
    blob has a `creating` state, none says `relationship_value` is capped
    at 64 or unenforced on write, and none describes `cascading_delete` in
    the present tense. Mechanical, so that a later edit cannot quietly
    reintroduce one — each count must be zero:
    ```
    grep -c 'reports `creating` until' docs/plans/PLAN-blob-containers.md
    grep -c 'capped at 64' docs/plans/PLAN-blob-containers.md
    grep -c '`cascading_delete` removes' docs/plans/PLAN-blob-containers.md
    ```
    The surviving mentions of `cascading_delete` are past-tense ("removed",
    "no longer exists"), which is why the third pattern is the present-tense
    verb rather than the identifier.

## Back brief

Before executing any step of this plan, back brief the operator on your
understanding of the plan and how the work you intend to do aligns with
it.

**One gate, before `0b` through `0f` run.** Step `0a`'s answer to `OQ1`
is cheap to propose and expensive to redo: it fixes a table shape that
two plans build on, that a migration makes permanent, and that the blob
storage roadmap's phase 2 is currently blocked waiting for. Every other
step reads differently depending on it. So `0a` stops, reports its
answer with the arithmetic and the builder's verdict, and does not
proceed — and the remaining steps do not start — until Michael has
agreed the shape. If `0a` concludes that one shared table serves both,
that conclusion in particular wants his agreement before five more steps
are written on top of it, because it is the reading the master plan's own
open question 1 leans towards and the one the survey gives the least
support to.
