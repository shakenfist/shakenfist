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
plan. `D1` to `D9` are decisions about how the phase runs, and the
answers the phase produces continue the same sequence from `D10`, so
that later phases of either plan can cite any of them as "phase 0's
`D`*n*". A question of the master plan is written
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
  (`external_api/artifact.py:665-686`) — and returns the finished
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
  2. hand-build the table **and extend the builder**, which is what a
     name costed in bytes rather than characters actually takes, there
     being no route to a `VARBINARY` today. `sa.LargeBinary(1024)`
     compiles to `BLOB(1024)` rather than `VARBINARY(1024)`, and
     `_column_bytes()` returns `(None, 12)` for any `sa.LargeBinary`
     because `OFF_PAGE_COLUMN_TYPES` is matched before the length is
     read (`schema/sqlalchemy.py:344`, `:515`), so
     `_check_table_limits()` refuses it in *any* index.
     `mysql.VARBINARY` does render `VARBINARY(1024)`, but it is a
     sibling of `sa.LargeBinary` rather than a subclass and is no kind
     of `sa.String`, so the same function refuses to cost it at all.
     This shape therefore means a change to the builder, plus a binary
     name carried through the model, the REST API, the proto and
     client-python, and a rule for a name that is not valid UTF-8. What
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
| 0b | high | opus | none | **Answer `OQ2`, `OQ3` and `OQ10`: the extraction lifecycle.** Read `D5`'s first group and the survey findings on the `creating` state, the admin-only operation surface and the reaper. The pivot is synchronous or asynchronous. Synchronous has a real precedent — the upload conversion copies and hashes a multi-gigabyte file inside one request (`external_api/artifact.py:665-686`) — and it makes `OQ2` and `OQ10` nearly vanish. Asynchronous follows the artifact fetch, which returns immediately with `last_cluster_operation` and `has_pending_operations` (`artifact.py:446-515`) and is polled through `GET /artifacts/<ref>/clusteroperations`; but a blob's `external_view()` carries neither field (`blob.py:276-317`), and a blob-targeted operation is admin-only (`external_api/clusteroperation.py:64-100`), so asynchronous means designing a non-admin wait surface for blobs that does not exist. Decide, and say what the caller polls if asynchronous. For `OQ3`, note that only sha512 is guaranteed synchronously: `verify_checksum(urgent=True)` records sha512 inline and queues the rest as a background `NodeBlobOp` (`blob.py:1096-1241`, `BLOB_HASH_ALGORITHMS` at `constants.py:135`), while OVA manifests use sha256 — so decide whether extraction hashes eagerly, and with which algorithms, given `http_fetch` already hashes while streaming and passes `hash=` (`blob.py:1283-1316`, `:1394`; the transfer path does the same at `blob.py:905-950`), which is the precedent for not re-reading the bytes. For `OQ10`, the reaper deletes unreferenced `initial` blobs after 300 seconds (`daemons/cluster/main.py:449-468`) and the fix is the `http_fetch` heartbeat that code's own comment names (issue 4000); decide whether extraction heartbeats, writes its entry first, or is covered some other way, and state the transactional check that stops an entry appearing under a container deleted mid-copy. Output: three answers into Results. Commit subject: "Decide the extraction lifecycle." |
| 0c | high | opus | none | **Answer `OQ5`, `OQ6` and `OQ8`: surface, names and completeness.** Read `D5`'s second group and `0a`'s answer, which has already fixed the name column's width and collation — this step decides the rules on top of it: maximum length as a documented API constraint, bytes or characters, whether `/` is given meaning or left to S3 and a future filesystem, and whether existing precedent binds (artifact names are `VARCHAR(255)` indexed, `schema/artifact_data.py:57`; labels permit at most one `/`; `NAMESPACE_NAME_MAX_LENGTH` is 63, `constants.py:30`). Declare the rules where `validation.py` can compile them, as `external_api/base.py:1616` does for other constraints. For `OQ5`, the master plan says paging should follow the API query batching roadmap; it cannot, because that roadmap has landed no phase and is about N+1 batching, while paging is open issue #1974 and oversized gRPC replies are [bounded gRPC replies](PLAN-grpc-bounded-replies.md), not started. So decide what paging this plan needs, where it comes from, and whether an entries listing must wait on either. Decide the namespace filter on `entries` and `contained_by`, noting that this is new work rather than inherited: `GET /blobs/<uuid>` is open to any authenticated caller and already discloses other namespaces' artifact uuids and instances through `references_to`/`references_from` (`blob.py:311-315`, filtered only for Node endpoints, `schema/object_reference.py:157-204`). Record that pre-existing disclosure as a finding; do not fix it. For `OQ8`, `D9` expects a deferral — if you defer, say what brings it back. Output: three answers into Results. Commit subject: "Decide the entries API surface and name rules." |
| 0d | high | opus | none | **Answer `OQ4`, `OQ9` and `OQ11`: reuse, re-import and limits.** Read `D5`'s third group. These three are one trade: mandatory exact-range reuse answers `OQ4` narrowly and is simultaneously `OQ11`'s cheapest mitigation, so decide them together and do not count the mitigation twice. For `OQ4`, note there is no server-side deduplication by hash at all — `find_blob_by_hash` is `LIMIT 1` with one caller (`mariadb.py:11096`, `external_api/blob.py:438`), and today's deduplication is the client looking up a hash and passing `blob_uuid` to the upload endpoint (`external_api/artifact.py:567-575`) — so sha512 reuse on extraction would be the server's first, and belongs to the blob storage roadmap if anywhere. The narrow form needs no hashing: an extraction matching an existing `(container, offset, length)` is identical by construction. For `OQ9`, the master plan frames this as needing a checksum lookup, but name lookup already works: an upload's default source URL is `sf://upload/<namespace>/<name>` (`external_api/artifact.py:616-618`), `owned_from_url` resolves it, and `GET /artifacts/<ref>` returns `blob_uuid` — so decide whether a re-import finds its container by name, by label, or by checksum via `/blob_checksums/<algorithm>/<hash>` (`external_api/blob.py:417-450`, which returns JSON null with HTTP 200 rather than 404 when unknown, a detail a client must handle). For `OQ11`, first **confirm or refute** that no per-namespace storage quota exists — the survey did not search exhaustively and flagged this unverified. Then decide among the master plan's four options, remembering that until chunking lands every extraction is a full copy and any reader of a container may ask for one. Output: three answers into Results, including the quota verdict. Commit subject: "Decide extraction reuse and limits." |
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

## Execution notes

- **2026-12-02.** The phase runs on branch
  `blob-containers-phase-00-decisions`, which carries the blob storage
  roadmap's corrections commit (`e2c7eb0dab`) as its own first commit
  rather than leaving it on a branch of its own. The *Risks* entry above
  expected two branches landing in a stated order; folding them turned
  out to be necessary rather than merely tidy, because the roadmap's
  `Status: Blocked` line that step `0f` and the Definition of done's
  item 2 exist to clear was only ever on that branch. Branch
  `blob-storage-survey-2026-12-02` and its worktree are retired.
- **Five citations in this plan were wrong when it was written**, and
  were corrected in the same commit that added it: `_check_table_limits`
  is at `schema/sqlalchemy.py:533-582` and not `:323-420` (cited twice),
  the per-blob sweep is `daemons/cluster/scheduled_tasks.py:599-600`,
  and `_validated_constraints` is in `external_api/base.py`, there being
  three files named `base.py` in the tree.
- **`D4`'s shape 2 was wrong on both halves and is corrected above.**
  Step `0a`'s probe is what established it: `sa.LargeBinary(1024)`
  compiles to `BLOB(1024)` and is refused in any index, and
  `mysql.VARBINARY` cannot be costed by the builder at all. No decision
  changes, because shape 2 was already the shape not taken — but that
  paragraph has now been wrong twice, which is the argument for `D4`
  requiring a probe rather than arithmetic better than anything the
  paragraph itself says.
- **`D4` asked for one collation decision and `0a` made two**, one per
  column, on the grounds that `name` is data while `namespace` is a
  reference to another table's key under the database default collation.
  Recorded as `D12`.
- **`D3` requires the `OQ1` answer in three places and `0a` wrote one.**
  The master plan's sketch point 1 and the roadmap's phase 2 section are
  left to `0f`, which owns both edits, so they are written once the
  shape is agreed rather than written twice.
- **2026-12-03: the back brief's gate is answered.** Michael agreed
  `0a`'s shape as decided — two tables, `blob_entries` hand-built with a
  512-character `utf8mb4_nopad_bin` name, `blob_chunks` keyed
  `(blob_uuid, offset)` — over the three alternatives put to him: the
  same shape at the 673-character maximum, `D4`'s digest key, and one
  shared table. Steps `0b` to `0f` are unblocked. He also settled the
  one outward-facing question: the two issues `D7` requires are drafted
  by `0e` and filed by the management session after review, not filed by
  a sub-agent.
- **`0b` found two more wrong citations, both of them handed to it by
  the management session's own brief.** The upload conversion is
  `external_api/artifact.py:665-686` (`:687-690` is the `else:` branch),
  and `blob.py:905-950` is inside `_attempt_transfer` (`blob.py:814`)
  rather than `http_fetch` (`blob.py:1260`). Both paths do hash while
  streaming, so no decision moved. That is seven corrections to this
  plan's citations in two days: five were line numbers or path prefixes,
  and two were claims — both of those in `D4`'s shape 2, wrong in two
  different ways in two successive drafts. `D8`'s requirement that every
  answer name its falsifier is doing the work it was put there for.
- **`D13`'s HTTP 202 is a house convention, not a new one.** `0b`
  flagged it as a judgement it had made without cover; the management
  session checked, and network delete and bulk network delete both
  return 202 and both call it "the 202+poll contract" in their own
  comments (`external_api/network.py:181-198`, `:435-441`). The answer
  now records the precedent and the one way it departs from it, which is
  the response body rather than the status.
- **`D14` implies a signature change the master plan does not carry.**
  Hashing every algorithm in the copy's single pass requires
  `verify_checksum()` to accept precomputed digests for algorithms other
  than sha512 — the gap that makes `http_fetch()` discard a digest it
  has already computed. `0f` adds it to the master plan's Execution
  decomposition.
- **One finding recorded and left alone:** the upload conversion holds
  the artifact lock for `MAX_IMAGE_TRANSFER_SECONDS`, 1,800 seconds
  (`config.py:1224`), inside a gunicorn worker whose own timeout is 300
  (`deploy/collection/roles/node/templates/sf-api.service:40`), so a
  conversion that genuinely needed twenty minutes is killed mid-request
  today. It belongs to neither plan and is not `D7`'s to carry either.
- **`0c` found no wrong citation, which is the first step that can say
  so.** Every `file:line` the management session's brief handed it
  resolved, including the two it was asked to weigh: `artifact_data.py`
  really does declare `name` with no `max_length`
  (`schema/artifact_data.py:57`), and the cross-namespace disclosure
  through `references_to` is real. The brief's "seven wrong citations
  in two days" count therefore stands at seven.
- **`0c` overturned a sketch leaning rather than confirming it.**
  Sketch point 5 puts the entries listing on `GET /blobs/<uuid>`;
  `D17` gives it its own endpoint instead, because that view is
  rendered once per blob by the admin `GET /blobs` and already carries
  two unbounded lists. `0f` amends sketch point 5.
- **`0c` could not declare the name rules the way its brief expected.**
  The brief says to declare them "where `external_api/validation.py`
  can compile them, as `external_api/base.py:1616`'s
  `_validated_constraints` does". That mechanism supports exactly three
  constraint keys — `minimum`, `maximum` and `pattern`
  (`external_api/base.py:987`) — and **no `maxLength`**, so the length
  bound had to go inside the pattern, and the structural rules had to go
  in the handler because a schema check is rolled back by
  `API_VALIDATION_MODE=warn/off`. `D21` records both, with
  `external_api/auth.py:350-363` as the precedent for declaring and
  enforcing the same rule twice.
- **One finding recorded and left alone:** the cross-namespace
  disclosure on `GET /blobs/<uuid>` is wider than the master plan's
  `OQ5` says. Beyond `references_to`/`references_from`, the `instances`
  field (`external_api/blob.py:196`) is an unfiltered, cluster-wide
  walk of every healthy instance using the blob
  (`instance.py:4136-4173`), returned to any authenticated caller.
  Recorded under `OQ5`; not this plan's to fix.
- **Two notes on `0c` from the management session.** Its own notes
  bullets above are its work and are kept as written. The one
  correction made here is that the REST side's missing size limit is
  explicit rather than absent — the example load balancer sets
  `client_max_body_size 0` (`examples/nginx-loadbalancer.conf:74-76`),
  which is unlimited — so `D18`'s conclusion stands and is slightly
  stronger. `D20`'s rule 3 was re-run here rather than read:
  `json.loads('"\\ud800"')` does yield a one-character `str`, and
  encoding it raises `UnicodeEncodeError`, so that rule is guarding a
  reachable 500.
- **`0d` found no wrong claim, and two line ranges that had drifted.**
  The upload's default source URL is `external_api/artifact.py:616-618`
  (the step table says `:615-617` and the management session's brief
  `:613-617`), and `pending_cluster_operation_dependencies()` runs to
  `baseobject.py:1232` rather than the `:1215` `0b`'s constraint cites.
  Both ranges still land inside the thing they name, so no decision
  moved and the count of *wrong* citations stands at seven.
- **The quota question's wording is corrected in both directions.** A
  namespace quota does exist — `namespace_claims` with `limit_cpus`,
  `limit_memory_mb` and `limit_disk_gb` — and none of its three
  dimensions counts a byte of blob storage, because `used_disk_gb` is
  summed from instances' `disk_spec`. So the survey's "No
  per-namespace storage quota was found" is confirmed in substance and
  was too strong as written. `D5`'s confirmation step is discharged,
  with the search method recorded under `OQ11`.
- **`0d` added a limit the master plan's `OQ11` does not list.** All
  four options that plan offers bound an *outcome* — bytes, rows, or
  requests per minute. None bounds the copying, which is what `0c`'s
  `D18` explicitly does not cover either. `D26` therefore serialises
  extractions from one container through `runs_after` and caps the
  queue depth, both from primitives that already exist.
- **Mandatory reuse opens a shape as well as closing one**, which is
  `D5`'s "do not count the mitigation twice" pointing the other way. A
  repeat of a range under a different name now costs no bytes at all,
  so the entry-count cap exists *because* of reuse rather than beside
  it, and the two had to be decided in the same breath exactly as `D5`
  predicted — just not for the reason it gave.
- **The refusal status codes came from this repository's convention,
  not from HTTP.** A refusal against the caller's own declared ceiling
  is a 403 with a published `stage`, deliberately not the 507 a cluster
  shortage gets (`constants.py:318-334`). Both of `D26`'s per-pair caps
  are that kind, and neither is transient.
- **Four documentation defects, where the brief named two**, both of
  the extra ones on the per-blob checksum route rather than the search
  route — which matters more, because `D25` puts the per-blob route on
  the confirmation path. Plus five rather than three sites naming an
  index that was never built. All recorded under `OQ9`, all one-line
  edits, none of them `D7`'s.
- **Two more drifted ranges, found by `0d` and fixed here.** The
  source-URL block is `external_api/artifact.py:616-618`, which the step
  table had as `artifact.py:615-617` and this session's brief had as
  `:613-617`; and `pending_cluster_operation_dependencies()` runs to
  `baseobject.py:1232` rather than `:1215`. Neither moved a claim. That
  is nine corrections in three days, and the two steps whose briefs
  carried none of their own were `0c` and `0d`.
- **`0d` was asked to confirm a negative, and the answer is sharper than
  the premise.** `OQ11` assumed no per-namespace storage quota exists. A
  namespace quota does exist, over placement capacity
  (`namespace_claims.limit_cpus`, `limit_memory_mb`, `limit_disk_gb`,
  `mariadb.py:4450-4453`), and none of its dimensions counts a byte of
  blob storage: `used_disk_gb` is a `JSON_TABLE` sum over instances'
  `disk_spec` (`mariadb.py:28374-28392`) and the published description
  calls `limit_disk_gb` "the instance disk"
  (`docs/user_guide/ansible.md:422`). The management session read all
  four of those plus `docs/features.md:139`, which lists Quotas as "No
  plans". So the right form of words is that no namespace quota counts
  blob bytes, not that no namespace quota exists.
- **`D26`'s 403 is this repository's convention rather than a new one.**
  `constants.py:318-334` documents why a refusal caused by a namespace's
  own declared limit answers 403 with a published stage while every
  other capacity refusal answers 507 — the request is not asking for
  capacity the cluster lacks. Read here before the choice was accepted.
- **One citation in this file deliberately points outside the
  repository**, into the sibling `client-python` at a stated commit
  (`shakenfist_client/apiclient.py:1657-1658` at `0095058`). The
  citation checker the Definition of done describes resolves paths
  against this repository only, so it reports that line as missing; it
  was checked by hand instead, and `get_blob_by_sha512` is there. A
  later reader running the check should expect that one hit.
- **`0e` found a third and fourth fail-as-zero site, where `D7` names
  two.** The brief and `D7` cite `mariadb.py:9806` and `:10477`. The
  `CountReferencesTo` servicer flattens the same failure twice more,
  and over an OK gRPC status so the caller cannot tell: any exception
  returns `CountReply(count=0)` (`daemons/database/main.py:1835-1838`)
  and so does an object type that does not decode (`:1822-1823`).
  Fixing only the two client-side arms would leave the path every
  node without direct MariaDB access actually uses. The issue draft
  carries all four. One precision note on `D7`'s own citations: 9806
  is the `LOG.warning` inside the `OperationalError` arm and `return
  0` is 9807, so the range is `:9805-9807`; `:10477` is exact.
- **`0e` found no wrong claim, and one wrong-by-a-line range.** Every
  other `file:line` the management session's brief handed it
  resolved, including the two it was told to weigh: `upgrades.md`
  really does work both directions for `cluster_operation_targets` v3
  and then name the ordering (`:555-562`), and
  `external_api/app.py:404-430` really does argue the stale request
  "fails safely" and draw the new-parameters-only consequence. So the
  count of *wrong* citations in this plan stands at nine, and the
  tenth correction is the one-line slip above rather than a claim.
- **`0e` did not file anything, by instruction, and the management
  session has now filed both.** The drafts under `OQ7` were posted
  unchanged after review: the failed count reading as zero is
  [#5181](https://github.com/shakenfist/shakenfist/issues/5181), and
  the reaper deleting a blob with an operation pending against it is
  [#5182](https://github.com/shakenfist/shakenfist/issues/5182). Both
  are open. `0e` ran no `gh` write command; `0f` substitutes the two
  numbers in the master plan.
- **`0e` did not amend sketch point 7**, which its row in the step
  table asks for. `0f` owns every master-plan edit and will have the
  real numbers; what it must write there is recorded as a constraint
  under `OQ7`.
- **The master plan's framing of `OQ7` was wrong in a way worth
  recording.** It presents the hazard as "an old cluster daemon's
  `Blob.ref_count` counts only `object_references`", which is the one
  direction that does not exist, because no daemon counts anything:
  the `COUNT(*)` runs in the gateway. The real hazard is a tier of
  two or more gateways part way through its own `serial: 1` roll,
  where one gateway commits an entry and another serves a count that
  omits it. `D28` works it; `0f` should not leave the old framing
  standing in the master plan.
- **One finding recorded and left alone:** `_grpc_count_references_to`
  catches only `grpc.RpcError` (`mariadb.py:10475`), while the
  neighbouring `_grpc_get_references_from` also catches
  `exceptions.DatabaseCallFailed` (`:10445`). It is folded into the
  first `D7` issue draft rather than filed separately, because the
  same change touches that line.
- **Two enforcement facts the plan did not know it had.**
  `verify_schema_versions()` compares with `actual != expected`
  (`mariadb.py:1672`), not a floor, and `_get_table_version()` returns
  0 for a table with no version record (`:1401-1421`), so registering
  the new tables in `EXPECTED_SCHEMA_VERSIONS` makes a new
  `sf-database` refuse to start against an un-migrated database. And
  the deploy's ordering is partly executable rather than only prose:
  `examples/_shared/site.yml` converges the whole database tier
  (`:905`) before any other node (`:916`), the node role states the
  contract (`deploy/collection/roles/node/tasks/register.yml:11-18`),
  and within a node the gateway starts and is waited on before sf-api
  (`:72`, `:90`, `:108`, `:129`, `:169-199`), which is why a repeated
  basename is written as a bare `:line` here: the Definition of done's
  citation check resolves a `path:line` against this repository, so a
  shorthand that looks like a path reports a miss it should not.
- **The four fail-as-zero sites were verified here before anything was
  posted.** `D7` named two and `0e` found four, which is the kind of
  escalation a review has to confirm rather than relay, because the two
  extra ones are what make the issue worth filing: the
  `CountReferencesTo` servicer returns `CountReply(count=0)` both for an
  undecodable object type (`daemons/database/main.py:1822-1823`) and
  from a bare `except Exception` (`:1835-1838`), in each case over an OK
  gRPC status, so a caller cannot distinguish either from a genuine
  zero. Every other claim in both drafts was checked against the tree
  too, including the `get_active_blob_uuids()` docstring quoted as the
  precedent and the `DEPENDS_ON` hazard behind rejecting a second
  lifetime anchor. The drafts were posted unchanged.
- **`0f`'s cross-check passed, with one inconsistency and two stray
  citations.** The counts: each of `OQ1` to `OQ11` has exactly one
  `###` heading in Results, and each of `D10` to `D30` is defined
  exactly once there — the further bold `D`*n* mentions are all
  falsifier-list entries, which is what a naive grep counts twice.
  `D1` to `D9` remain the how-the-phase-runs set and are each stated
  once. The three pairs `0f`'s brief names all agree: `0c`'s name
  rules sit on top of `0a`'s column rather than beside it (512
  characters, one constant, `/` left meaningless to the key as `0a`
  said it was), `0d`'s mandatory reuse is consistent with `0b`'s
  lifecycle in its externals (`D24` keeps the 202 and puts the
  completion fact in the body, where `D13` already had it), and `0e`'s
  count location is `0a`'s constraint adopted verbatim. The
  inconsistency and the citations are the next three notes.
- **One real inconsistency, recorded as a gap and not decided.** `D24`
  said the exact-range reuse lookup "is part of `D16`'s single
  transaction" — a claim the management session has since removed from
  `D24`, since it was false rather than unspecified — and `D16`'s
  transaction is the one that moves the
  member from `initial` to `created` *after* the copy. But `D24` also
  requires that a reuse copies nothing and that the extract response
  body already carries `state: created`, which can only be true if the
  match is found at admission, before a member is created and an
  operation enqueued. Both cannot hold as written. The decisions
  themselves do not conflict — reuse is mandatory, no copy is made, the
  status stays 202 and the body carries the state — so `0f` has not
  touched them; what is unsettled is *where* the lookup runs, and the
  likely answer is both places, as `D26` already does for its caps
  (cheap refusal at admission, authoritative check under the lock).
  Phase 2 decides it, and `D31` onwards is where that goes.
- **The leaning `0c` overturned was in `OQ5`, not in sketch point 5.**
  `0c`'s own note, and this plan's step table, both say sketch point 5
  put the entries listing on `GET /blobs/<uuid>`. It does not; it is
  about namespace keying. The "probably an `entries` listing on
  `GET /blobs/<uuid>`" sentence is in the master plan's open question
  5. `0f` amended both places, since `D17` bears on each.
- **Two wrong citations found in the blob storage roadmap, and one
  conflated range in the master plan.** The roadmap's costing paragraph
  cited `mariadb.py:9684` and `:9738` for the
  `RelationshipType(row.relationship)` sites; those lines are a
  `sa.select` and an `if`, and the real sites are `:9690`, `:9746` and
  `:9933`, as this plan already records. Corrected, with the third site
  added. The master plan cited `external_api/artifact.py:666-690` for
  the upload conversion, which spans the conversion and the
  `blob_uuid` `else:` branch `0b` separated; narrowed to `:665-686`.
  The count of *wrong* citations in this plan still stands at nine:
  these two were in a different document, and neither moved a claim.
- **The citation check's one expected miss was its only miss.** 445
  `path:line` citations across the three files resolve to a file and a
  line inside it, with paths tried bare and then under `shakenfist/`
  and the abbreviated prefixes the plans use. The one unresolvable
  citation is the deliberate `shakenfist_client/apiclient.py:1657-1658`
  into the sibling `client-python`, which an earlier note predicted; it
  is reported three times because this file now talks about it twice as
  well as citing it once;
  `get_blob_by_sha512` is at those lines at `0095058`, checked by hand
  again here. A path-and-length check is not a content check, which is
  why the roadmap's two wrong line numbers above were found by reading
  rather than by the script.
- **The roadmap's blocker is cleared and its progress notes retired.**
  `plan-blockers resolve b1 --plan blob-storage-roadmap --repo
  shakenfist/shakenfist` resolves it, and the plan then reports
  `READY` with nothing outstanding. Note `n2` said the failed-count
  bug was "filed nowhere yet", which is now false, so it is superseded
  by one note saying what the next reader starts from. **The `--force`
  gotcha `n2` records is real but does not reach `resolve`**, which is
  worth recording because this step was told the flag was required:
  `resolve` accepts only `--plan` and `--repo`, and refuses `--force`
  as an unrecognised argument. `block` and `note` do need it for this
  plan, for the reason `n2` gives — the file is
  `blob-storage-roadmap.md` with no `PLAN-` prefix and the existence
  check only tries the prefixed form — and the replacement note was
  written with it, restating the gotcha with this correction.
- **`pre-commit run --all-files` is green, and two hooks cry wolf on a
  cold cache.** `Test the Kerbside wiring` and `Style check with
  flake8` both reported "files were modified by this hook" on the
  first full run — while also reporting "14 of 14 cases passed" and
  "No python files in change" respectively — because the run rebuilt
  the `.tox` environment and the wiring test's work tree. Both pass on
  a second run with nothing else changed, the working tree is clean
  apart from the four staged plan files, and neither hook looks at
  `docs/` at all. Noted so the next step does not chase it.
- **`0f` made no decisions and wrote no code.** The next phase of
  either plan starts at `D31`. `git diff --stat develop -- shakenfist/`
  is empty, and the only files this step touched are the three plan
  documents and `docs/plans/index.md`.
- **The contradiction `0f` found is corrected at source as well as
  recorded as a gap.** `D24`'s claim that the reuse lookup runs inside
  `D16`'s transaction is removed, because it was false rather than
  merely unspecified: a reuse performs no copy, so it cannot be decided
  by the transaction that closes one. The decision `D24` makes is
  untouched and no `D` number moved. A cross-check step that had found
  nothing would have been the weaker result, which is the argument for
  having had one.
- **The two hook warnings were checked here, not taken on report.** A
  hook that rewrites a file during a verification run would invalidate
  the verification, so the management session confirmed independently
  that the worktree matches the index exactly, that nothing is
  untracked, and that `git diff --stat develop -- shakenfist/` is
  empty. It is cold-cache noise.
- **The Definition of done is run by the management session**, after
  the last step rather than inside one, and its results are recorded in
  the commit that closes the phase. Its citation check has **exactly
  one** expected miss, the `client-python` line above; `0f` reported one
  and there were two, the second being a repeated basename now written
  as a bare `:line`. A later reader who sees any second miss has found
  something real.

## Results

Every citation in this section was re-checked against this worktree on
2026-12-02. The two commits this branch carries (`e2c7eb0dab`,
`91ef454f2b`) touch `docs/` only, so the code being read is still
`develop` at `1e4deca8aa` and `git diff --stat develop -- shakenfist/`
is empty. Paths are relative to `shakenfist/` as elsewhere in this
plan.

### `OQ1`: one parts table or two, and the key that follows

**`D10`. Two tables.** `blob_entries` for named containment, keyed
`(container_blob_uuid, namespace, name)`, and `blob_chunks` for the
positional chunk list, keyed `(blob_uuid, offset)`. They share an
arithmetic and nothing else.

#### What the two actually are

Written out on their own terms first, because "can these share a table?"
invites yes:

| | `blob_entries` | `blob_chunks` |
|---|---|---|
| Coverage of the parent | sparse; gaps and overlaps both legal | exact tiling; a gap or an overlap is corruption |
| Identity of a row | a name, in one namespace's view | a byte offset |
| Namespace | in the key (sketch point 5) | none; chunks are machine-made |
| Relation to the parent's bytes | *describes* bytes that already exist | *defines* what the bytes are |
| Cost of losing a row | a name, and a member's last reference | the composite blob now decodes to different bytes |
| Rows per parent | single digits for an OVA | ~1,000 for a 10 GB image at 10 MB chunks (phase 3 of the roadmap) |
| Written by | a client's extraction request | the deduplication or chunking pass |
| Read pattern | name prefix within one container and namespace | the whole list, in offset order, on every read of the blob |

#### Why that is two tables and not one with a kind column

1. **A single primary key cannot be both, and the fallback enforces
   nothing.** MariaDB implies `NOT NULL` on every primary-key column —
   the builder encodes that invariant itself, at
   `schema/sqlalchemy.py:678`, where a column is nullable only if it is
   optional *and not* part of the key. So a shared table cannot make
   either tuple its primary key, because `namespace` and `name` are null
   on a chunk row and `offset` means something different on an entry
   row. What is left is the builder's surrogate `id`
   (`schema/sqlalchemy.py:658-662`) with two unique indexes over
   nullable columns — and InnoDB treats NULLs in a unique index as
   distinct, so neither index constrains the other kind's rows. The
   uniqueness invariant *is* the point of the key in both cases: one row
   per offset, one row per `(container, namespace, name)`. A table that
   enforces neither is worse than either table on its own, and the
   failure is silent, which is precisely the failure mode that put
   `object_references` out of the running in the first place
   (`mariadb.py:3766-3775` keyed without `relationship_value`, duplicate
   insert keeping the first value at `mariadb.py:9579-9588`).
2. **The key budgets are two orders of magnitude apart.** `blob_chunks`
   needs 136 bytes of InnoDB's 3,072 (`MAX_INDEX_KEY_BYTES`,
   `schema/sqlalchemy.py:328`); `blob_entries` needs 2,428 in the shape
   chosen below. Sharing means the chunk list's key either carries a
   name column it never populates or is a second index on the same
   table, and `blob_entries` inherits the chunk list's row volume in
   every table-level operation. There is no version of one table in
   which both keys are cheap.
3. **Only one of them has a text column, so only one of them has a
   collation problem.** `pydantic_to_sqlalchemy_table()` cannot express
   a collation at all (`schema/sqlalchemy.py:620-737` takes no such
   parameter), so `blob_entries` has to be hand-built, as
   `federation_replay` is and for the same reason
   (`mariadb.py:2861-2877`, `:2890-2899`). `blob_chunks` has no text
   column, so it can be a plain builder-made model and keep
   `_check_table_limits()` running over it in the unit suite
   (`schema/sqlalchemy.py:533-582`, called from `:720`). One table would
   drag the chunk list into hand-building for a collation it does not
   need, and lose that guard.
4. **The two risk levels want different code.** Removing the wrong
   `blob_chunks` row changes a blob's bytes. Removing the wrong
   `blob_entries` row loses a name. Two tables give two hard-delete
   batch entries under `ObjectType.BLOB`
   (`mariadb_hard_delete.py:394-400`) and let the roadmap add a tiling
   consistency check — "the rows of X cover X exactly, once" — which is
   meaningless for entries and would have to be conditional on a kind
   column in a shared table.
5. **They land in different plans at different times.** The
   `_ensure_*_schema()` functions create from the model only when the
   table is absent and have no implicit ALTER path
   (`mariadb.py:3955-3961` is the pattern), so adding the second kind's
   columns to a shared table means a hand-written
   `ALTER TABLE ... ADD COLUMN` migration against a populated
   production table. That is a well-worn pattern
   here rather than a blocker — there are 48 `_ensure_*_schema()`
   functions and many carry ALTER steps (`mariadb.py:4679`, `:4746`,
   `:4862`) — but it is a migration on every existing cluster, bought
   for nothing. Two tables means each plan creates at version 1.
6. **The chunk list is a shape this tree has already built once.**
   `artifact_indexes` is it: a `(artifact_uuid, index_number)` compound
   key over a uuid and an integer, with a reverse index on `blob_uuid`
   (`mariadb.py:4178-4186`). `blob_chunks` is that table with byte
   offsets instead of version numbers, which is why its key costs 136
   bytes and raises no question at all. `artifact_indexes` happens to be
   hand-built, with its Pydantic model as a DTO
   (`schema/artifact_index.py:22`); `blob_chunks` needs no collation, so
   it can be builder-made and keep the guard of point 3.

#### The strongest case against, which is the reference count

One table makes `Blob.ref_count` structurally complete. The count is a
single `COUNT(*)` inside sf-database today (`blob.py:453-465` →
`count_references_to`, `mariadb.py:10914` → `CountReferencesTo`,
`daemons/database/main.py:1813` → `_direct_count_references_to`,
`mariadb.py:9768`), and `OQ7`'s failure mode is a count that forgets a
source and so deletes a live member. Two tables makes the count a sum
over three sources, and every future reaper has to remember all three.
One table makes forgetting impossible. One table is also half the
boilerplate: one schema version, one servicer method, one set of
three-layer accessors, one hard-delete entry, one `EXPECTED_TABLE_NAMES`
row. And sketch point 4 wants `Blob.from_range()` to become a chunk
splice under chunking with no API change, which is tidier if an
extraction writes rows of a kind it already writes.

That argument is real and it is the reason to ask Michael rather than
just decide. The answer to it is that the count wants one *function*,
not one table, and that function already exists and already runs in the
right place. `_direct_count_references_to` is the single site, no reaper
computes its own count, and `0e` can require that counting entries and
chunks is added there rather than anywhere else. Two tables with one
count function is strictly safer than one table with one count
function, because the shared table does not enforce the counting either
— it is still application code that has to add the predicate. The
structural-completeness claim is an illusion; the boilerplate saving is
real and is the cost being accepted.

#### The `blob_entries` key: `D4` shape 1, at 512 characters

**`D11`. `blob_entries` is hand-built, keyed
`(container_blob_uuid CHAR(32), namespace VARCHAR(63), name VARCHAR(512))`,
with `member_blob_uuid`, `offset`, `length` and `created_at` outside the
key.** This is `D4`'s shape 1. The arithmetic, taken from the builder's
own `_column_bytes()` (`schema/sqlalchemy.py:505-530`):

| Column | Type | Index key bytes |
|---|---|---|
| `container_blob_uuid` | `CHAR(32)` via `uuid_column_type()` | 128 |
| `namespace` | `VARCHAR(63)` | 252 |
| `name` | `VARCHAR(512)` | 2,048 |
| | **total** | **2,428** of 3,072 |

512 rather than the 673 that shape would allow because the extra 161
characters buy nothing toward the only known larger requirement. 673 is
exactly the limit — the probe below confirms 3,072 bytes at 673 and a
refusal at 674 — and a table sitting on the limit is how `blob_hashes`
reached the state its own model comments on, 3,060 of 3,072 with none of
its three key columns wideable (`schema/blob_hash.py:62-70`). 512 leaves
644 bytes, which is five more `CHAR(32)` columns of key headroom.

512 is enough for the driving case by a wide margin. A ustar path is at
most 256 bytes (`name` 100 plus `prefix` 155 plus a separator), and an
OVA's members are filenames inside that archive. It is *not* enough for
a 1,024-byte S3 key, and that is deliberate: no VARCHAR shape reaches
1,024 bytes of UTF-8 inside this key, because 1,024 utf8mb4 *characters*
cost 4,096 bytes on their own, before the container uuid. Mutable
containers are an explicit non-goal of the master plan, and a bucket
design needs `(bucket, version, key)` — a different key, so it brings
its own table. Not precluding S3 does not require this key to hold an S3
key.

What the other two shapes cost:

- **Shape 2, a byte-costed `VARBINARY` name.** `D4` as first written
  described this as "`sa.LargeBinary(1024)` renders as `VARBINARY(1024)`
  and costs 1,024 bytes rather than 4,096", giving a 1,404-byte key.
  **Both halves of that were wrong, the probe is what showed it, and
  `D4` above now says so.** `sa.LargeBinary(1024)`
  compiles to `BLOB(1024)` under the MariaDB dialect, not
  `VARBINARY(1024)`; and `_column_bytes()` returns `(None, 12)` for any
  `sa.LargeBinary`, because it is matched by `OFF_PAGE_COLUMN_TYPES`
  (`schema/sqlalchemy.py:344`, tested at `:515-516`) before its length
  is ever looked at, so `_check_table_limits()` refuses it in *any*
  index with "a TEXT or BLOB column, which InnoDB cannot index without a
  prefix length". The type that does render `VARBINARY(1024)` is
  `mysql.VARBINARY`, which is a sibling of `sa.LargeBinary` rather than
  a subclass and is neither `sa.String` nor fixed-width, so
  `_column_bytes()` refuses to cost it at all: "cannot cost a
  VARBINARY(length=1024) column ... add its storage size to
  `_column_bytes()`". So shape 2 is not "hand-build the table"; it is
  hand-build the table *and* extend `_column_bytes()` *and* carry a
  binary name through the Pydantic model, the REST API, the proto and
  client-python, and decide what happens to a name that is not valid
  UTF-8. For a non-goal.
- **Shape 3, a fixed-width digest key.** This is the shape that never
  bakes a width into a key, and it is the serious alternative. Its key
  is 2,168 bytes builder-made (the digest is floored to `VARCHAR(255)`
  like any `str`) or 636 hand-built, the `name` column can then be
  `VARCHAR(1024)` or wider, and widening it later is a column change
  rather than a key restructure. What it costs: the key enforces "one
  row per `(container, namespace, digest)`", which is the invariant we
  want *only if* `digest = H(name)` — an equality no constraint in
  MariaDB can express, so the table can hold a row whose digest does not
  match its name and nothing notices. The master plan's mission is that
  an entry is "true by construction"; a uniqueness invariant that
  depends on application code computing a column correctly is the
  opposite of that. It also needs a hand-written prefix index for name
  prefix queries (expressible in a hand-built table via `mysql_length`
  on `sa.Index`, but another moving part), makes `ORDER BY name` a
  filesort without it, and turns a digest collision into an operator-
  visible impossible error.

Shape 1 is not cheaply reversible and this plan should not pretend
otherwise: moving to shape 3 later means dropping and recreating the
primary key on a populated table — the `blob_hashes` restructure this
phase's *Planning effort* section warns about. What makes it survivable
is row count: entries are single digits per container, so the rewrite is
cheap right up until a bucket-scale consumer lands on this table, at
which point it is not. That is the trade being accepted.

#### Collation

**`D12`. `name` is declared `utf8mb4_nopad_bin`; `namespace` declares no
collation and inherits the database default.** The two columns want
different rules because one is data and the other is a reference to
another table's key. A collation does not change a column's byte width,
so neither choice moves the arithmetic above.

- **`name` — `utf8mb4_nopad_bin`.** *Case sensitivity:* names inside a
  tar, an OVA or a bucket are case-distinct, and a deployment may be
  running any `utf8mb4_*` default, since that is all SF checks
  (`mariadb.py:1641-1644`). Under `utf8mb4_general_ci`, or
  `utf8mb4_uca1400_ai_ci` which is MariaDB's default from 11.4,
  `Disk1.vmdk` and `disk1.vmdk` are one primary key, so the second
  extraction is either refused as a duplicate or — worse, under sketch
  point 3's rule that a repeat of the same name and range returns the
  existing entry — silently returns another member's entry. *PAD SPACE:*
  every utf8mb4 collation except the `_nopad_` family ignores trailing
  spaces, so `'x '` and `'x'` are one key, and a trailing space is legal
  in both a tar member name and an S3 key. Plain `utf8mb4_bin` is
  case-sensitive but still PAD SPACE, which is exactly why
  `federation_replay` chose `utf8mb4_nopad_bin` for its own opaque
  identifier (`mariadb.py:2861-2877`); that comment also records that
  the collation has existed since MariaDB 10.2, well below
  `MIN_MARIADB_VERSION` of 10.11 (`mariadb.py:715`). Comparing bytes is
  also what "is this the same entry name" means.
- **`namespace` — the database default, deliberately.** This column is
  matched against `namespaces.name`, which is a builder-made
  `VARCHAR(255)` primary key under the database default collation
  (`schema/namespace_data.py:48`). Matching it any *other* way is the
  hazard: a `_bin` column would compare case-sensitively against a key
  whose own table does not, so a namespace whose stored spelling differs
  in case from the spelling in a request would silently match no rows —
  the same class of failure the reconcile queries carry comments about
  (`mariadb.py:28362-28363`, `:28604`), and which the live suite runs
  under `utf8mb4_bin` to catch (`mariadb.py:28586`). Inheriting the
  default makes this column track `namespaces.name` whatever a given
  deployment's default is. Case insensitivity and PAD SPACE are both
  harmless here as a consequence: because `namespaces.name` is subject
  to the same collation, two namespaces differing only in case or in a
  trailing space cannot both exist, so there is only ever one spelling
  to match. The namespace is bounded at 63 characters by
  `NAMESPACE_NAME_MAX_LENGTH` (`constants.py:30`), which is where the
  `VARCHAR(63)` comes from; note that `schema/namespace_data.py:48`
  declares 255, so the column and the API bound already disagree in the
  `namespaces` table — not this plan's to fix, but a reason to take 63
  from the constant rather than from that model.

`blob_chunks` has no text column, so it has no collation question.

#### The `blob_chunks` key

**Part of `D10`.** `(blob_uuid, offset)`, with `length` and
`chunk_blob_uuid` outside the key and a secondary index on
`chunk_blob_uuid` for the reverse lookup. 128 + 8 = 136 bytes. Keyed on
the offset rather than an abstract position because the offset *is* the
position and is monotonic, so: a read at byte N is one backwards index
seek (`WHERE blob_uuid=? AND offset <= N ORDER BY offset DESC LIMIT 1`)
rather than a prefix sum; the list needs no sorting by the caller, which
is one of the two smaller problems the roadmap's own warning box
records; and the string-ordering bug that box describes, where `"10"`
sorts before `"2"`, cannot arise because the column is a `BIGINT`. The
tiling invariant is then checkable in SQL, which it is not against an
abstract position without a length prefix sum. The rest of that table —
the blob `type` discriminator, chunk sizing, whether `length` is stored
or derived — belongs to the roadmap's phase 2 and is not decided here.

#### Conventions the implementing phases must follow

A list of places to touch, with the exemplar to copy. No code is written
in this phase.

- **Models** in `shakenfist/schema/`: `blob_entry.py` and
  `blob_chunk.py`. `BlobChunk` is the table source, built by
  `pydantic_to_sqlalchemy_table()`. `BlobEntry` is a DTO only, as
  `ArtifactIndexData` is (`schema/artifact_index.py:22`), because its
  table is hand-built.
- **Compound indexes** via `model_config`'s `sql_indexes`, as
  `schema/blob_hash.py:45-60` does; names are generated
  `idx_{table}_{columns}` (`schema/sqlalchemy.py:703`), so do not write
  an index name into a comment — the roadmap's `idx_hash_lookup`
  entry under its *Future work* is what that mistake looks like.
- **Table getters** `_get_blob_entries_table()` and
  `_get_blob_chunks_table()`, double-checked under
  `TABLE_CREATION_LOCK`: `mariadb.py:3917-3941` for the builder-made
  form, `mariadb.py:2884-2900` (`federation_replay`) for the hand-built
  form with a collation.
- **`_get_blob_entries_table()` should call `_check_table_limits()` on
  its own hand-built columns.** It is a module-level function taking
  `(table_name, columns, indexes)` (`schema/sqlalchemy.py:533-535`), so
  a hand-built table can have exactly the builder's verdict in the unit
  suite. `federation_replay` does not do this and so has no guard at
  all; this table is near enough the key limit to want one.
- **Versions**: `BLOB_ENTRIES_VERSION` and `BLOB_CHUNKS_VERSION` beside
  `mariadb.py:595-672`, entries in `EXPECTED_SCHEMA_VERSIONS`
  (`mariadb.py:729`), `_ensure_blob_entries_schema()` /
  `_ensure_blob_chunks_schema()` modelled on `mariadb.py:3944-3980`,
  appended to `ensure_schema()`'s list (`mariadb.py:4929-4931` is the
  neighbourhood) and to the metadata prewarm (`mariadb.py:4993-5020`).
- **Three-layer accessors**, `_direct_` / `_grpc_` / public, as
  `artifact_indexes` does: `_direct_get_all_artifact_indexes`
  (`mariadb.py:17934`), `_grpc_get_all_artifact_indexes`
  (`mariadb.py:18281`), `get_all_artifact_indexes` (`mariadb.py:18569`)
  branching on `_use_database_service()`. `_direct_` functions carry
  `@util_callstack.restrict_caller('shakenfist.daemons.database',
  'shakenfist.mariadb')` (`mariadb.py:9764-9767`). Note that the public
  `get_references_from` collapses a failed read to `[]`
  (`mariadb.py:10911`); a chunk-list reader must not do that, because an
  empty chunk list is a different blob.
- **Servicer methods** in `daemons/database/main.py`, each incrementing
  its monitor counter on entry as `CountReferencesTo` does
  (`daemons/database/main.py:1820`), with the counter name added to the
  registration list (`daemons/database/main.py:7120`), and messages in
  `protos/database.proto` regenerated with `tox -e genprotos`.
- **Deletion**: register the removal functions in
  `HARD_DELETE_BATCH_FUNCTIONS` under `ObjectType.BLOB`
  (`mariadb_hard_delete.py:394-400`) and clear a deleted container's
  rows from `Blob._remove_references_held()` (`blob.py:707-712`), which
  is the single path every state transition to deleted goes through
  (`blob.py:683-705`) — sketch point 6.
- **Tests**: add both table names to `EXPECTED_TABLE_NAMES`
  (`tests/test_mariadb_schema_concurrency.py:154`), which exists to
  catch exactly the drift of adding a table in two of the three places.
- **No new `RelationshipType` member is needed**, which is the point of
  a separate table: the rolling-upgrade read failures the master plan
  records (`mariadb.py:9690`, `:9746`, `:9933`;
  `daemons/database/main.py:1749-1753`, `:1803-1812`, `:1724-1727`,
  `:1771-1774`) are all reached through that enum and are avoided
  entirely here.

#### What would falsify this

- **The two tables.** A reaper or a reconcile pass that has to treat
  entries and chunks identically in more places than it treats them
  differently; or a measurement showing the three-source reference count
  is a latency problem in sf-database, which would argue for one table
  and one query.
- **The 512-character name.** A concrete consumer needing a longer entry
  name — an S3 gateway built on `blob_entries` rather than its own
  table, a blob-backed filesystem with deep paths, or a real archive
  with a GNU long name over 512 characters. The migration then is shape
  3, and it is a key restructure.
- **`utf8mb4_nopad_bin` on `name`.** A client that normalises names
  before sending them and so wants case-insensitive matching, which
  would make byte-exactness a source of duplicate entries rather than a
  guard against collisions.
- **The default collation on `namespace`.** Finding a path that stores a
  namespace name in a spelling other than the one `namespaces.name`
  holds, which would mean the inheritance is matching the wrong row
  rather than the right one.
- **`(blob_uuid, offset)` for chunks.** A chunking design in which a
  chunk's extent in the composite is not known when the row is written,
  which would force a position and a later offset fixup.

#### The probe

Declared in
`/srv/nobackups/claude-tmp/claude-1000/-srv-kasm-profiles-mikal-vscode-src-shakenfist-shakenfist/a2fe7863-57e2-4344-aa92-225126462b85/scratchpad/step-0a/probe.py`,
outside the checkout, and run as
`.tox/py3/bin/python -I <that path>` from this worktree. Nothing of it
was ever in the tree.
`tox -epy3 -- shakenfist.tests.schema.test_sqlalchemy` also passes
unchanged (`py3: OK (16.55=...)`), which is where the existing limit
behaviour is already pinned, including
`test_a_primary_key_is_an_index_too`
(`tests/schema/test_sqlalchemy.py:488-494`). Verbatim, abridged to the
load-bearing lines:

```
1. Builder-made blob_entries, PK (container_blob_uuid, namespace, name)
name=VARCHAR(1024) namespace declared 63: REFUSED
    index PRIMARY on table blob_entries_probe_1024 (container_blob_uuid,
    namespace, name) would need a 5244 byte key at utf8mb4, over InnoDB's
    3072 byte index key limit; lower the max_length of its str fields (768
    characters is the most a lone VARCHAR may index) or index a shorter column
name=VARCHAR(512) namespace declared 63: REFUSED
    ... would need a 3196 byte key ...
name=VARCHAR(482) namespace declared 63: REFUSED
    ... would need a 3076 byte key ...
name=VARCHAR(481) namespace declared 63: ACCEPTED

2. Hand-built blob_entries, the shape actually proposed
--- name=VARCHAR(512) COLLATE utf8mb4_nopad_bin, namespace=VARCHAR(63) ---
    container_blob_uuid    CHAR(32)                            128 bytes
    namespace              VARCHAR(63)                         252 bytes
    name                   VARCHAR(512) COLLATE utf8mb4_nopad_bin 2048 bytes
    TOTAL                                                      2428 bytes (limit 3072)
    _check_table_limits: ACCEPTED
--- name=VARCHAR(673) ... ---
    TOTAL                                                      3072 bytes (limit 3072)
    _check_table_limits: ACCEPTED
--- name=VARCHAR(674) ... ---
    TOTAL                                                      3076 bytes (limit 3072)
    _check_table_limits: REFUSED

3. D4 shape 2: can a VARBINARY name be keyed at all?
    sa.LargeBinary(1024) compiles to: BLOB(1024)
    _column_bytes(sa.LargeBinary(1024)) = (None, 12)
    mysql.VARBINARY(1024) compiles to: VARBINARY(1024)
    isinstance(mysql.VARBINARY(1024), sa.LargeBinary) = False
    isinstance(mysql.VARBINARY(1024), sa.String) = False
    _column_bytes(mysql.VARBINARY(1024)): REFUSED
        cannot cost a VARBINARY(length=1024) column against the row and
        index key limits; add its storage size to _column_bytes()
    hand-built columns with a sa.LargeBinary(1024) name in the key:
    _check_table_limits: REFUSED
        index PRIMARY on table blob_entries_binary includes name, a TEXT or
        BLOB column, which InnoDB cannot index without a prefix length

4. D4 shape 3: a fixed-width digest key
    builder-made digest-keyed blob_entries: ACCEPTED
    container_blob_uuid    CHAR(32)       128 bytes
    namespace              VARCHAR(255)   1020 bytes
    name_digest            VARCHAR(255)   1020 bytes
    TOTAL                                 2168 bytes (limit 3072)

5. blob_chunks, the positional table, builder-made
    blob_chunks PK (blob_uuid, offset): ACCEPTED
    blob_uuid              CHAR(32)       128 bytes
    offset                 BIGINT         8 bytes
    TOTAL                                 136 bytes (limit 3072)
```

The DDL the hand-built table would emit, from the same run:

```sql
CREATE TABLE blob_entries (
    container_blob_uuid CHAR(32) NOT NULL,
    namespace VARCHAR(63) NOT NULL,
    name VARCHAR(512) COLLATE utf8mb4_nopad_bin NOT NULL,
    member_blob_uuid CHAR(32) NOT NULL,
    `offset` BIGINT NOT NULL,
    length BIGINT NOT NULL,
    created_at DOUBLE NOT NULL,
    PRIMARY KEY (container_blob_uuid, namespace, name)
)
```

#### Constraints this answer puts on later steps

Noted here as constraints, not answered:

- **`0c` (`OQ6`).** The column fixes the name at 512 utf8mb4
  *characters*, byte-exact and case-sensitive in comparison but
  character-counted in its bound. `0c` decides whether the documented
  API limit is the same number or lower, and whether it is stated in
  characters or bytes — it cannot be stated in bytes above 512 without
  changing this column. `/` has no meaning to the key, so giving it one
  is purely an API and listing decision.
- **`0d` (`OQ4`).** Mandatory exact-range reuse needs a secondary index
  on `(container_blob_uuid, offset, length)` — 144 bytes, no problem —
  and that index is deliberately *not* namespace-scoped, because the
  master plan's narrow reuse rule is "whatever the name or namespace".
- **`0e` (`OQ7`).** Two tables means `Blob.ref_count` sums three
  sources. The requirement this answer hands `0e` is that the sum is
  computed in exactly one place, `_direct_count_references_to`
  (`mariadb.py:9768`), inside sf-database — not in any reaper.
- **`0b` (`OQ10`).** An entry write must check the container still
  exists in the same transaction (the master plan's `OQ10`). With a
  separate table there is no foreign key doing that for free, so it is a
  guarded insert, which is the snapshot-isolation convention this
  repository already requires of placement transactions.
- **Numbering.** This step produced `D10`, `D11` and `D12`. The next
  step's decisions start at `D13`.

### `OQ2`: what an extraction returns, and how a client waits

Citations in these three answers were re-checked against this worktree
on 2026-12-03. The branch's three commits touch `docs/` only, so the
code read is still `develop` at `1e4deca8aa`.

**`D13`. Extraction is asynchronous. `POST /blobs/<uuid>/extract`
returns the member blob's `external_view()` with HTTP 202, and the
caller waits by polling `GET /blobs/<member_uuid>` until its `state`
is `created` or `error`. It polls the blob, never the operation.**

202 is not a new convention here. Network delete and the bulk network
delete both return it, and both call it "the 202+poll contract" in their
own comments (`external_api/network.py:181-198`, `:435-441`). What `D13`
changes is the body, not the status: those endpoints return an operation
handle, `{op_type, op_uuid}`, for the client to poll on the
cluster-operations endpoints, and that handle would be useless to a
non-admin caller here, because a blob-targeted operation is hidden from
them (`external_api/clusteroperation.py:64-71`). So the member's own
view is returned instead, and the thing polled is the member.

#### Why asynchronous, in one fact

sf-api is five *synchronous* gunicorn workers behind a 300 second
worker timeout (`--workers 5 ... --timeout 300`,
`deploy/collection/roles/node/templates/sf-api.service:40`), so the
10 GB member this plan's own risk list worries about cannot be copied
inside a request at all — the worker is killed before the copy
finishes — and while it tried it would hold a fifth of the node's
entire API capacity.

The upload precedent does not transfer, because its in-request work is
not a copy. `shutil.move` moves the upload out of
`config.STORAGE_PATH/uploads` (`external_api/artifact.py:671-676`)
into `Blob.filepath()` under the same `STORAGE_PATH`
(`blob.py:1066-1068`), which on the default single-store layout is a
rename; its comment keeps `shutil` only because the two paths *might*
be on different filesystems. The only byte-touching work left in the
request is `verify_checksum()`'s single sha512 read
(`artifact.py:685`). An extraction is a read pass *and* a write pass
over the same number of bytes, so it is two to three times the upload's
in-request I/O for the same member size.

The upload path is in fact already over that cliff, which is a finding
rather than a precedent: it takes the artifact lock with a timeout of
`config.MAX_IMAGE_TRANSFER_SECONDS` (`artifact.py:665`), which is 1800
seconds (`config.py:1224`) — six times the worker's own lifetime. A
conversion that genuinely needed twenty minutes of hashing is killed
mid-request today. Recorded here; not
this plan's to fix.

#### What the request does, and what the caller polls

- `POST /blobs/<container_uuid>/extract` with `offset`, `length` and
  `name` validates the range against the container's `size`
  synchronously (so a bad range is a 400, not a failed operation),
  allocates the member uuid, creates the member with `Blob.new()` —
  which leaves it `initial` (`blob.py:243-268`) — sets `size = length`,
  enqueues the extraction on a node holding the container at
  `PRIORITY.user_waiting`, and returns the member's `external_view()`.
- The caller waits on `GET /blobs/<member_uuid>`. That endpoint is open
  to any authenticated caller: `BlobEndpoint.get`
  (`external_api/blob.py:187-198`) carries no admin decorator and
  `arg_is_blob_uuid` only 404s (`:116-126`). `state` is in every
  object's external view (`baseobject.py:966-983`). `created` means the
  extraction finished *and* the entry exists, because `D16` writes both
  in one transaction; `error` means it failed, with the reason readable
  at `GET /blobs/<member_uuid>/events`
  (`external_api/blob.py:362-377`, also not admin-gated).
- Nothing about cluster-operation visibility changes. Blob-targeted
  operations stay admin-only (`external_api/clusteroperation.py:64-71`),
  and a blob's `external_view()` gains no operation fields
  (`blob.py:276-317`).

Polling the resource rather than the operation is not an invention for
this plan; it is what this tree already does for a user waiting on blob
work whose operation they cannot see. `GET /blobs/<uuid>/checksums/
<algorithm>` enqueues a `verify_size_and_checksum` `NodeBlobOp` at
`PRIORITY.user_waiting` and returns null for the caller to poll for
(`external_api/blob.py:393-414`), and that classification is deliberate
and documented: `schema/operations/node_blob_op.py:43-51` names the
caller that "polls the endpoint for the hash rather than the
operation", and says to revisit if a blob gate is ever built on
`has_pending_cluster_operation`.

The artifact fetch's surface was the alternative and it is not
available. `last_cluster_operation` and `has_pending_operations` are on
`Artifact.external_view()` (`artifact.py:573-574`) and are useful there
because an artifact has a namespace. A blob does not, so
`_namespace_for_target` returns None and every blob-targeted operation
is `HIDDEN_CLUSTER_SCOPED` to a non-system caller
(`external_api/clusteroperation.py:64-100`). Copying the fetch would
mean either giving blobs a namespace or relaxing that rule; both are
larger than this plan, and the first is the blob storage roadmap's own
open ownership question.

#### The vehicle

`NodeBlobOp` is the right shape — a blob-targeted cluster operation
that runs on a named node, with a task enum
(`operations/node_blob_op.py:40-108`). Its model's static fields are
fixed at `uuid`, `node_uuid`, `blob_uuid`, `priority`, `request_id`,
`tasks` (`schema/operations/node_blob_op.py:34-61`), so an extraction
task needs either a model version bump carrying the member uuid,
offset, length, name and namespace, or an operation type of its own.
Phase 3 picks; this answer only requires that the extraction task is
**not** in `observational_tasks` (`:43-51`), because it makes a blob.

#### What would falsify it

A measurement on the storage Shaken Fist is actually deployed on
showing that a realistic OVA member extracts well inside 300 seconds,
*together with* a judgement that holding one of five workers for that
long is acceptable, would make the synchronous shape viable and this
answer over-built. So would blobs gaining a namespace: the fetch's
operation surface becomes available at that point, and polling a state
field becomes the lesser answer.

### `OQ3`: are checksums computed on extraction, or lazily

**`D14`. Eagerly, and for every algorithm in `BLOB_HASH_ALGORITHMS`, in
the same single pass that copies the bytes. The member does not reach
`created` until its hashes are recorded.** This requires widening
`verify_checksum()` to accept precomputed digests for algorithms other
than sha512.

Today only sha512 can be handed in. `verify_checksum(self, hash=None,
urgent=True)` (`blob.py:1096`) treats `hash` as the sha512 and then
either computes each missing algorithm with its own full read of the
file (`urgent=False`, `blob.py:1116-1124`) or enqueues a background
`verify_size_and_checksum` `NodeBlobOp` for them (`urgent=True`,
`blob.py:1156-1165`). `BLOB_HASH_ALGORITHMS` is `['sha1', 'sha256',
'sha512', 'xxh128']` (`constants.py:135`).

Eager is right here for three reasons:

1. **The bytes are already in hand, once.** An extraction reads every
   byte of the range and writes every byte of the member. Hashing in
   that pass is CPU over data already in flight; hashing later is a
   second full read of a multi-gigabyte member, on a background
   priority with no deadline, for a result the OVA plugin needs
   immediately to check its manifest.
2. **Hashing several algorithms in one pass is already the house
   answer to exactly this.** `http_fetch()` hashes sha512 *and* the
   mirror's published algorithm in the same pass, and its comment says
   why: "the alternative is re-reading the whole image off disk to
   check it" (`blob.py:1283-1316`). It then has to throw the second
   digest away, passing only the sha512 to `verify_checksum(hash=...)`
   (`blob.py:1394`), because there is no parameter for the other one.
   That discarded digest is the gap this decision closes.
3. **It makes the completion signal honest.** `D13`'s caller treats
   `created` as "done", and `/blob_checksums/<algorithm>/<hash>`
   already refuses any blob not in `created`
   (`external_api/blob.py:445-446`). Recording the hashes before the
   transition means "the member is `created`" implies "its checksums
   are readable", with no second poll.

Algorithm coverage for the driving case: an OVF manifest names SHA1,
SHA256 or SHA512, and all three are in `BLOB_HASH_ALGORITHMS`. Note
what is *not*: there is no `md5` and no `blake3`. A container whose
manifest names either cannot be verified against server-computed
hashes at all, and that is phase 5's problem rather than this one's —
the plugin verifies such a member locally against the file it uploaded.
Adding an algorithm is not only a schema question (the blob storage
roadmap's phase 1 notes say so, and point at its phase 3).

The non-urgent path stays as the fallback for a member whose hashing
failed, so nothing regresses if the single-pass hashing is skipped for
some future reason.

#### What would falsify it

Measuring the three SHA passes plus xxh128 as the extraction's
bottleneck rather than its I/O — in which case sha512 goes in the pass,
`urgent=True` keeps today's background enqueue for the rest, and the
OVA plugin polls `/blobs/<uuid>/checksums/sha256` as
`external_api/blob.py:393-414` already invites. Also: a client that
hashes while it uploads (the master plan's *Future work*) would move
this work off the server entirely, at which point eager extraction
hashing is still right but is no longer the only source of a member's
digests.

### `OQ10`: what reaps a failed or orphaned member, and the entry's guard

Two decisions: the member's own lifecycle, and the insert that records
it.

**`D15`. An extraction heartbeats its member's `last_used` while bytes
flow, exactly as a fetch does, and a failed extraction leaves the
member in `error` with a reason, which the existing per-blob sweep
collects.**

`D13` creates the member `initial` and keeps it there for the whole
copy, so the member is an unreferenced `initial` blob for minutes and
the cluster reaper would delete it: `get_active_blob_uuids()` covers
initial and created, and `ref_count < 1` plus `last_used or fetched_at`
older than 300 seconds is a delete (`daemons/cluster/main.py:449-468`).
The answer is the one that code's own comment names: `http_fetch()`
calls `b.record_usage()` on every progress tick for precisely this
reason (`blob.py:1331-1339`, issue 4000), which persists `last_used`
(`blob.py:605-612`). The extraction task does the same, on the member,
on the same tick as its progress events.

Two residual windows, stated rather than waved at:

- **Queue latency.** The API creates the member row and returns, and
  the operation starts later, so a queue backlog longer than 300
  seconds reaps a member no heartbeat has started refreshing yet.
  `PRIORITY.user_waiting` makes this unlikely, not impossible. The
  correct fix is the one `D7` already takes out of both plans: a blob
  that is the target of a pending, non-observational cluster operation
  must not be reaped. The primitive exists —
  `has_pending_cluster_operation()` (`baseobject.py:1168-1179`) over
  `mariadb.has_pending_cluster_operation_target` — so the issue `0e`
  files for the 300-second window should carry that requirement in its
  text, not merely "the window is too short".
- **The per-blob sweep.** It visits created and error blobs
  (`daemons/cluster/scheduled_tasks.py:599-600`) and deletes on
  `ref_count == 0` after the same 300 seconds
  (`:647-662`). This answer is only safe from it because `D16` makes
  the member's transition to `created` and the entry insert one
  transaction, so no member is ever `created` and unreferenced for
  longer than that transaction. This phase's survey calls the sweep
  "not a second exposure" on the grounds that it never visits
  `initial`; that is true, but it is the asynchronous lifecycle plus
  `D16` that keeps it true, and a design that wrote the entry after the
  transition would be exposed to it.

A failed extraction sets the member to `error` with a message
(`initial` → `error` is a permitted transition, `blob.py:110`) and
unlinks the partial file, using the existing `<path>.partial`
convention (`blob.py:1074-1075`). The per-blob sweep then deletes an
error blob after `BLOB_ERROR_RETENTION`, 3600 seconds
(`daemons/cluster/scheduled_tasks.py:83`, `:636-645`). So an orphaned
member needs no new reaper at all: it is either heartbeated and
finished, or `error` and swept.

**`D16`. The entry is written by a guarded insert: one sf-database
transaction whose first statement is a guarded `UPDATE` of the member's
state row, whose second takes a write lock on the container's state
row, and whose third inserts the `blob_entries` row.** `0a`'s
constraint is the premise — a separate table means no foreign key does
this for free.

In order, on one connection inside `engine.begin()`:

1. `UPDATE object_states SET state_value='created', update_time=:now
   WHERE object_type='blob' AND object_uuid=:member AND
   state_value='initial'`. A write first, per the ER_CHECKREAD
   invariant this repository already requires of its placement
   transactions (the block comment above `_probe_admission_rows()`,
   `mariadb.py:31103`, and `mariadb.py:31556-31562`). Nought rows
   matched means the member is no longer `initial` — reaped, or already
   completed by a retry of this same operation — so the transaction
   aborts and nothing is inserted. The `AND state_value='initial'`
   clause is the transition validation, in SQL: writing the state row
   directly bypasses `BaseObject._state_update()`
   (`baseobject.py:726-810`), which is safe for this transition —
   `Blob._state_update()`'s extra work fires only on `deleted`
   (`blob.py:703-705`) — but the task must still add the state event
   itself.
2. `SELECT state_value FROM object_states WHERE object_type='blob' AND
   object_uuid=:container FOR UPDATE`. No row (hard deleted) or any
   value but `created` means the container went away mid-copy: abort.
   It must be a locking read and not a plain `SELECT`, because a
   snapshot read would return `created` from the transaction's read
   view for a container another transaction has already deleted — which
   is the exact failure `OQ10` asks about. Holding the write lock on
   that row is what orders this insert against the delete: a container
   deletion writes `object_states` first and removes what the container
   holds afterwards (`Blob._state_update`, `blob.py:683-705` →
   `_remove_references_held`, `blob.py:707-712`), so either we commit
   first and the delete's own sweep removes our entry, or the delete
   commits first and we see `deleted` and refuse.
3. `INSERT INTO blob_entries (...)`. The `(container_blob_uuid,
   namespace, name)` primary key does the rest of the work:
   a duplicate key is sketch point 3's repeat — the same range returns
   the existing entry, a different range is a 409.

The lock order is member state row, then container state row, then
`blob_entries`, which is a canonical order of the same kind the
admission transaction keeps for the same reason
(`mariadb.py:31459-31463`).

**When it loses**, the transaction rolls back; the task sets the member
to `error` with the reason, unlinks the partial file, and `D15`'s sweep
collects it. A loss to contention rather than to a deletion is retried
first: 1213, 1205 and 1020 (ER_CHECKREAD) are already the transient set
that re-runs a whole transaction (`mariadb.py:29885`), and a `FOR
UPDATE` under `innodb_snapshot_isolation` is exactly the statement that
can raise 1020.

This must be **one** RPC — call it `CompleteBlobExtraction` — composed
in sf-database, not Python-composed from the single-table calls.
`AdmitInstancePlacement` is the precedent and says so in terms: "There
is deliberately no fallback Python composition of the existing
single-table RPCs: the whole point is that these are one transaction"
(`mariadb.py:29861-29863`).

#### What would falsify these two

- **The heartbeat.** The `D7` issue landing with the pending-operation
  guard described above would make the heartbeat belt and braces rather
  than the protection, which is a better place to be and would let the
  extraction task drop its tick.
- **The guarded insert.** Finding any path that deletes a container
  blob *without* writing `object_states` first would break the
  ordering argument in step 2 — the guard would then be testing a row
  the deleter does not take. `mariadb_hard_delete.py:394-400` is the
  path to check when the entries removal is registered there.
- **The composed RPC.** If phase 2 finds the member's state transition
  cannot be moved out of `BaseObject`'s setter without losing something
  (version bumps, event ordering), the shape becomes a guarded insert
  that tests the container only, with the member's transition before it
  — which reopens a window between `created` and the entry, and so
  reopens the per-blob sweep exposure in `D15`.

#### Constraints these answers put on later steps

Noted as constraints, not answered:

- **`0c` (`OQ5`).** `D13` gives the caller no listing-based wait, so an
  `entries` listing is not on the critical path of an extraction and
  need not be cheap to poll. It also means a member blob's view is the
  completion signal for a *non-admin* caller while `GET /blobs` stays
  admin-only, so `OQ5`'s namespace filtering question is about the
  entries and `contained_by` views only.
- **`0c` (`OQ8`).** A caller polling each member's state learns when
  *its own* extractions have finished without any container-level
  completeness marker, which is one more argument for `D9`'s expected
  deferral.
- **`0d` (`OQ4`).** `D14` hashes eagerly, so an exact-range reuse that
  returns an existing member blob returns one whose hashes are already
  recorded; reuse costs no hashing and skips the copy entirely. `D13`'s
  202-plus-poll shape must then also cover the reuse case, where the
  member is `created` the moment the request returns.
- **`0d` (`OQ11`).** The extraction task is not observational, so
  `pending_cluster_operation_dependencies()` (`baseobject.py:1197-1232`)
  already offers a `runs_after` chain over a container's outstanding
  mutating operations — a serialisation lever for `OQ11` that needs no
  new mechanism. Five sync workers per node is also the real reason
  extraction must not be synchronous *and* a reason to bound how many
  extractions one namespace may have in flight.
- **`0e` (`OQ7`).** `D15` asks that the issue `0e` files for the
  300-second reaper window require the reaper to skip a blob with a
  pending non-observational operation targeting it, not merely to
  lengthen the window. `D16` puts the member's `initial` → `created`
  transition inside sf-database, which is the same layer `0a` requires
  the entry count to be computed in.
- **Phase 2 and 3 work this implies.** `verify_checksum()`
  (`blob.py:1096`) widens to accept precomputed digests for the
  non-sha512 algorithms; a `CompleteBlobExtraction` servicer method and
  its three-layer accessors are added as `0a`'s conventions list
  prescribes; and `NodeBlobOp`'s model either gains static fields or an
  extraction operation type is added beside it.
- **Numbering.** This step produced `D13`, `D14`, `D15` and `D16`. The
  next step's decisions start at `D17`.

### `OQ5`: what the API shows, and how it pages

Citations in these three answers were re-checked against this worktree
on 2026-12-03. Every commit on this branch touches `docs/` only, so
the code read is still `develop` at `1e4deca8aa` and
`git diff --stat develop -- shakenfist/` is empty.

**`D17`. Entries are not a field of a blob's view. They are two new
endpoints of their own: `GET /blobs/<uuid>/entries`, the entries of
this container in the caller's namespace, and
`GET /blobs/<uuid>/contained_by`, the containers holding this member in
the caller's namespace. `Blob.external_view()` gains nothing except the
`reference_count` change `0a` and `0e` already require.** This
overturns sketch point 5's "probably an `entries` listing on
`GET /blobs/<uuid>`".

#### Why not a field of the blob view

The blob view is rendered in a loop. `GET /blobs` is admin-only
(`external_api/blob.py:332-333`) and calls `external_view()` once per
active blob (`:335-346`), so any list added to that view is multiplied
by the cluster's blob count. The view is also already the wrong place
to put an unbounded list, twice over, which is the argument rather than
an analogy:

- `references_to` and `references_from` are already unbounded there
  (`blob.py:311-315`). A blob used by ten thousand instances renders
  ten thousand reference dicts.
- `instances` is worse. `BlobEndpoint.get` adds it for every caller
  (`external_api/blob.py:196`), and `instance_usage_for_blob_uuid`
  (`instance.py:4176-4177`) calls `instance_blob_usage`
  (`instance.py:4136-4173`), which walks every healthy instance and
  every disk's dependency chain — per blob, which is the N+1 its own
  docstring warns about (issues 3502 and 3876).

Embedding entries would add a third such list, and would make it
impossible to page, because a page inside a composite object has no
cursor to carry. Separate endpoints page, cost nothing when they are
not called, and keep `GET /blobs` the same size it is today.

The same reasoning rules out an `entry_count` on the view: it would be
one more query per blob rendered in the admin listing. The only view
change this plan makes is that `reference_count` (`blob.py:296`) starts
summing entries, because `Blob.ref_count` must
(`blob.py:453-465`, and `0a`'s constraint to `0e`). That integer is
namespace-blind on purpose — it is a storage-lifetime count, not a
visibility statement — and it already counts other namespaces'
artifact references, so it discloses no new class of thing.

#### What the listing is actually for

`0b`'s `D13` took away the reason to make this cheap to poll: a caller
waits for an extraction on `GET /blobs/<member_uuid>`, not by listing
entries. What is left is four uses, and all four are lookups rather
than scans:

1. **A re-import deciding what it still has to do.** `OQ9` and `0d`
   give the client a way to find an existing container; the entries
   listing is how it then learns which members are already extracted,
   so that the master plan's "extracts nothing" success criterion is
   reachable.
2. **Resuming a client that lost its own record** of the member uuids
   an earlier import returned.
3. **An operator asking why a blob is alive.** `contained_by` plus
   `reference_count` answers it; today a member kept alive only by an
   entry would look unreferenced in the view.
4. **The master plan's future "boot this stored appliance" path**,
   which reads a container somebody else extracted.

So the shape to optimise is "the entry named `n`, or the entries under
prefix `p`, in this container and namespace" — which is exactly a left
prefix of `0a`'s primary key `(container_blob_uuid, namespace, name)`,
index-served with no sort. A full listing is the degenerate case of an
empty prefix, and for an OVA it is one page.

**`D18`. Both endpoints are keyset-paged from their first commit.
`limit` defaults to 100 and is capped at 1,000; the cursor is
`after_name` (`after_container_blob_uuid` for `contained_by`); the
reply carries `more_available`; and the server stops a page early once
the names it has accumulated exceed 1 MiB, always returning at least
one row. There is no unbounded mode.**

The parameters are body parameters on a GET, as the events endpoints'
`limit` is (`external_api/blob.py:362-378`), and `limit` is declared
with the one constraint form the validation layer supports for an
integer, `{'minimum': 1, 'maximum': 1000}` (`:370-371`,
`external_api/base.py:987`). 100 and 1,000 are that endpoint's
published pair, adopted rather than invented.

Three details that are the whole contract:

- **The row limit is the published bound; the byte budget is the
  guarantee.** A row is variable-width by a factor of nineteen (see the
  arithmetic below), so a row count alone does not bound a reply. The
  budget lives in the `_direct_` accessor, not in the servicer, because
  on a node with direct MariaDB access `_use_database_service()` is
  false and no gRPC frame is involved at all
  (`mariadb.py:5880-5886` is the branch). A page whose first row's name
  exceeds the whole budget returns that row anyway; otherwise a walk
  could never advance past it.
- **No looping wrapper.** The public accessor returns one page, as
  `get_objects_by_state_page` does (`mariadb.py:5842-5885`), including
  its `ValueError` for a `page_size` below 1 (`:5876-5879`) and its
  docstring's "a page is never a complete answer" contract
  (`:5848-5859`). A wrapper that looped would be N round trips behind a
  caller who thinks it made one call, which is the watchdog-budget
  hazard the bounded-replies plan names
  (`docs/plans/PLAN-grpc-bounded-replies.md`, its *Mission* section).
  client-python exposes a single-page method and an explicit generator
  the caller opts into; that work is in the sibling repository, in the
  master plan's phase 4.
- **The cursor needs no token, and that is a property of this table.**
  Under `0a`'s `utf8mb4_nopad_bin` (`D12`) the `name > :after_name`
  comparison is a byte comparison, so the order is total and stable
  across pages whatever the deployment's default collation. And entries
  are append-only while the container exists (sketch point 2), so a
  walk can gain rows behind the cursor but can never skip a row that
  existed when it started. That is stronger than the general
  rows-change-between-pages contract, and it is why an opaque cursor
  buys nothing here.

The prefix filter is a half-open range, `name >= :prefix AND
name < :successor`, not a `LIKE`. Two reasons: a `LIKE` needs the
caller's `%` and `_` escaped, and a missed escape on `_` makes a prefix
match quietly *wrong* rather than merely wide; and the range form is
guaranteed to use the primary key. If the implementing phase prefers
`LIKE` for the successor arithmetic, the escaping is mandatory and a
test must cover a prefix containing both wildcards.

#### The reply-size arithmetic

This is the failure the bounded-replies plan exists for, so it is
costed rather than asserted. One entry in a protobuf reply, with
`container_blob_uuid` omitted because it is the request's own
parameter:

| Field | Worst case | Typical |
|---|---|---|
| `name` (tag, length, bytes) | 1 + 2 + 2,048 | 1 + 1 + 50 |
| `member_blob_uuid` | 1 + 1 + 32 | 34 |
| `namespace` | 1 + 1 + 63 | 1 + 1 + 8 |
| `offset`, `length` (uint64) | 2 + 20 | 2 + 8 |
| `created_at` (double) | 1 + 8 | 9 |
| repeated field framing | 1 + 2 | 1 + 1 |
| **per row** | **2,184** | **117** |

Worst case is `0a`'s column at its limit: 512 characters all outside
the BMP, so 2,048 bytes of UTF-8. Typical is a 50-character ASCII tar
member name in an 8-character namespace.

- 1,000 typical rows: 117,000 bytes, ~114 KiB.
- 1,000 worst-case rows would be ~2.08 MiB, so the 1 MiB name budget
  stops that page at 512 rows (1,048,576 / 2,048) and 1,118,208 bytes,
  ~1.07 MiB.

Against the caps that exist: the client receive cap is 32 MiB
(`util/grpc_channel.py:58`), so 30x headroom; against the 4 MiB gRPC
default that the bounded-replies plan's phase 5 wants to return to,
3.7x; against a 2 MiB cap, 1.9x. **1 MiB is the floor this bound is
compatible with**, and that is the one number that plan's phase 5 has
to check against this one. For scale, the largest reply that has
actually failed on sfcbr was 6,940,655 bytes of `GetObjectEvents`
(issue 3638, recorded in that plan's *Situation*), so a bounded entries
page is about a sixth of a reply this cluster has already survived.

The REST side has no size limit at all, and that is explicit rather
than accidental: nothing in the tree sets `MAX_CONTENT_LENGTH`, and the
example load balancer configuration sets `client_max_body_size 0` with
`proxy_buffering off` (`examples/nginx-loadbalancer.conf:74-76`), where
0 means unlimited. So the gRPC bound above is the only ceiling in the
system. That is the reason it has
to be a real bound and not a convention.

#### Where paging comes from, and what this waits on

The master plan says paging "should follow the API query batching
roadmap". It cannot, and the roadmap is not where to look anyway: it is
about N+1 `external_view()` batching and has landed no phase
(`docs/plans/api-query-batching-roadmap.md`). The sources that do
exist:

- **Keyset paging over gRPC is already in the tree**, landed by the
  deleted-object sweep plan: `page_size`, `after_uuid` and
  `more_available` on `GetObjectsByState`
  (`protos/database.proto:860-878`), `_direct_get_objects_by_state_page`
  with its `LIMIT page_size + 1` and its index-order docstring
  (`mariadb.py:5247-5289`), the public accessor at `mariadb.py:5842`,
  and a sweep consuming it at
  `daemons/cluster/scheduled_tasks.py:399-421` with
  `DELETED_OBJECT_PAGE_SIZE = 500` (`:124`). `D18` is that pattern with
  a name as the cursor instead of a uuid. Nothing new is invented.
- **A published REST row bound is already in the tree**: the events
  endpoints' `limit`, default 100 and capped 1,000.

What this plan does *not* wait on:

- **Issue #1974** (open; "Add pagination to artifact (and object)
  listing endpoints", filed 2023-06-08) is about retrofitting paging
  onto listings that shipped without it. A new endpoint can be born
  paged, which is cheaper than being retrofitted, so this plan neither
  waits on #1974 nor adds to it. The risk accepted is that #1974
  eventually standardises a different cursor spelling; `after_name` is a
  parameter name rather than a schema, so a generic cursor can be added
  beside it.
- **The bounded gRPC replies plan** (not started) is not a dependency
  either, because `D18` *is* that plan's own phase 2 answer —
  "next N, oldest first, with an explicit more-available signal",
  bounded by construction, which its Q1 calls the cheapest option. The
  obligation runs the other way: shipping an unbounded `GetBlobEntries`
  would add a new row to that plan's phase 3 inventory, and `D18` is
  what stops that. Its phase 4 enforcement should find these replies
  already registered.
- **The batching roadmap** is avoided rather than deferred, and the
  decision that avoids it is `D17` plus the row shape: an entry row is
  `(name, member_blob_uuid, offset, length, created_at)` read from one
  table, and the listing renders **no member blob's `external_view()`**.
  Rendering them would be the worst N+1 in the tree, because each would
  add a checksum read, two reference reads and — through
  `BlobEndpoint.get`'s `instances` — a walk of every healthy instance.
  A client that wants a member's view fetches `GET /blobs/<uuid>` for
  the members it cares about.

**`D19`. Both endpoints filter to the caller's namespace. A system
caller sees every namespace's rows and may narrow with a `namespace`
body parameter. This is new work, not inherited.**

For `entries` the filter is free: `namespace` is the second column of
the primary key, so the filtered read is a key prefix. For
`contained_by` it is not, and the requirement this hands phase 2 is a
secondary index on
`(member_blob_uuid, namespace, container_blob_uuid)` — 128 + 252 + 128
= 508 of `MAX_INDEX_KEY_BYTES`'s 3,072 (`schema/sqlalchemy.py:328`),
which is no problem beside `0d`'s 144-byte reuse index.

The filter is what makes these two endpoints disclosure-free by
construction, which matters because there is no read authorisation on a
blob at all: `GET /blobs/<uuid>` is open to any authenticated caller
(`external_api/blob.py:187-198`, and `arg_is_blob_uuid` only 404s,
`:116-126`), so `GET /blobs/<uuid>/entries` will be too. A caller can
therefore name any blob — but can only ever be shown rows its own
namespace wrote, so the endpoint tells it nothing it did not already
know. Sketch point 5's reasoning is what this rests on: a namespace can
only claim a name in its own view, so a namespace-scoped listing is the
complete truth about that view.

`OQ5` as written says this uses "the existing visibility rules". There
are none to inherit for a blob. `references_to_grouped_dict`
(`schema/object_reference.py:157-204`) is the nearest thing and its own
docstring says what it does and does not do: references with a Node
endpoint are system-only, and "all other references link objects
reachable via the object whose `external_view()` is being rendered,
which the caller has already been authorised to see"
(`:160-171`) — an authorisation that, for a blob, nothing performed.

#### The pre-existing disclosure, recorded and not fixed

Confirmed, and it is wider than the master plan's `OQ5` implies.
`GET /blobs/<uuid>`, open to any authenticated caller, returns:

- `references_to` and `references_from` (`blob.py:311-315`), filtered
  only for Node endpoints, so an `artifact_index` reference discloses
  other namespaces' artifact uuids;
- `instances` (`external_api/blob.py:196`), every healthy instance
  cluster-wide using the blob, with no namespace filter anywhere in
  `instance_blob_usage()` (`instance.py:4136-4173`).

So a caller who learns a blob uuid learns who else uses it. This is not
`D19`'s to fix and this plan does not fix it: it is pre-existing,
unrelated to entries, and a fix is an API behaviour change for every
existing consumer of that view. It is recorded here because the
*reason* `D19` filters is not "to match the blob view" — the blob view
would be the wrong thing to match.

#### What would falsify these three

- **`D17`.** A consumer that genuinely needs the entries of many
  containers in one call, which an endpoint per container cannot serve
  and a field on a batched blob listing could. The answer then is a
  listing keyed on the containers, not a field on the view.
- **`D18`.** Measuring a real reply whose per-row cost is far from both
  columns of the table above — names averaging over 500 bytes would
  make 1,000 rows unreachable in practice and the row limit decorative.
  Also, the bounded-replies plan's phase 5 lowering the client cap below
  1 MiB, which would make the name budget the thing that has to move.
- **`D19`.** A client that needs to see entries a *different* namespace
  extracted — the "boot this stored appliance" path, if appliances are
  published by one namespace and booted by others. That is a sharing
  model this plan does not have, and it would need an explicit grant
  rather than a relaxed filter.

### `OQ6`: name rules

`0a` fixed the column: `VARCHAR(512)` utf8mb4, `utf8mb4_nopad_bin`,
in the primary key (`D11`, `D12`). These are the rules on top of it.

**`D20`. The bound is 512 *characters*, not bytes, and it is one
constant: `BLOB_ENTRY_NAME_MAX_LENGTH = 512` in
`shakenfist/constants.py`, read by both the column declaration and the
published pattern. An empty name is refused, so the range is 1 to 512.**

Characters because that is the unit the column counts: a utf8mb4
`VARCHAR(512)` holds 512 characters whatever they cost in bytes, and
Python's `len()` counts code points, so the two agree exactly with no
conversion anywhere. Stating the bound in bytes would be *safe* —
512 bytes always fits a 512-character column — but it would be a second
number that is not the column's, and two numbers is the defect this
rule exists to avoid.

One constant, because the published ceiling and the column width
disagreeing is a defect this tree has already shipped and fixed.
`NAMESPACE_NAME_MAX_LENGTH` exists in `constants.py:30` precisely for
that: the create handler published and enforced 63 while
`object_states.object_uuid` was `VARCHAR(36)`, so every name between 37
and 63 characters was accepted by the API and refused by MariaDB with
error 1406 — an opaque 500 leaving a namespace row with no state
(issue 4856, and the comment at `constants.py:20-29`). The constant
lives in `constants.py` for the reason that comment gives, so that
`shakenfist.mariadb` and `shakenfist.external_api.blob` can both read
it without importing each other. The guard is a copy of
`test_the_published_name_ceiling_is_the_column_width`
(`tests/test_mariadb_object_key_width.py:153-168`), which reads the
ceiling back out of the pattern with a regex and asserts it equals the
constant.

**`D21`. The character set is a deny-list, not an allow-list. The
length and the control-character refusal are declared as a `pattern`
constraint; the structural refusals are enforced in the handler. Both,
not either.**

A deny-list because an allow-list refuses real archive members. A
namespace name may be `[a-zA-Z0-9_-]` (`external_api/auth.py:83-84`)
because namespaces are chosen by operators and travel into dnsmasq
configuration; an entry name is a filename inside somebody's OVA, and
spaces, accents and CJK are all ordinary there. An allow-list would
make the driving case fail on a legitimate archive.

Declared *and* enforced because a declaration is not enforcement. The
pattern is compiled by the validation layer
(`external_api/validation.py:573-591`, with `re.fullmatch`), but that
whole layer is rolled back by `API_VALIDATION_MODE=warn` or `off`,
which is the operator's documented escape hatch (`config.py:339-352`).
`external_api/auth.py:350-363` is the precedent and states the rule in
terms: the namespace pattern is published, and the handler re-checks it
with `re.fullmatch` anyway, because what it refuses is injection and a
schema check "is rolled back by `API_VALIDATION_MODE=warn/off`". The
same applies here, for the same class of input.

Two mechanical constraints shape where each rule lands:

- **There is no `maxLength` constraint key.** `CONSTRAINT_KEYS` is
  `frozenset(['minimum', 'maximum', 'pattern'])`
  (`external_api/base.py:987`) and `_validated_constraints` refuses
  anything else (`:1616-1633`). So the length bound goes *inside* the
  pattern as `{1,512}`, exactly as `NAMESPACE_NAME_PATTERN` does.
  Adding `maxLength` to the vocabulary was the alternative and is
  rejected: it is a change to the validation layer for one parameter,
  and the pattern already expresses it.
- **The pattern must be ECMA-262 clean.** `_validated_constraints`
  requires `^...$` anchoring (`external_api/base.py:1717-1723`) and
  refuses Python-only escapes and group extensions (`:1746-1844`).
  `\x` and `\u` are both in `ECMA_262_ESCAPE_LETTERS` (`:997`), so a
  control-character class is expressible; lookaheads are permitted
  (`:1824-1825`), so the structural rules *could* go in the pattern
  too. They are not, because a single lookahead-heavy regex gives one
  message — "String does not match expected pattern" — for six
  different refusals, and a 400 naming the rule is worth more.

#### The rules, as a list a validator could be written from

Given `name`, a `str` decoded from the request body:

1. **Length.** `1 <= len(name) <= BLOB_ENTRY_NAME_MAX_LENGTH` (512),
   counted in Unicode code points. *Declared* in the pattern.
2. **No C0 controls, DEL, or C1 controls.** No character in
   `U+0000`-`U+001F`, `U+007F`, or `U+0080`-`U+009F`. *Declared* in the
   pattern, as a negated class. This is the rule that covers NUL —
   which cannot appear in a tar member name at all and truncates in
   every C string context — and the newline, which breaks a log line
   and an event message, the same class of injection as issue 4250.
   The published pattern is therefore
   `'^[^\\x00-\\x1f\\x7f-\\x9f]{1,%d}$' % BLOB_ENTRY_NAME_MAX_LENGTH`,
   built from the constant as `external_api/auth.py:83-84` builds its
   own.
3. **No lone surrogate.** No character in `U+D800`-`U+DFFF`. *Handler.*
   This is reachable and today would be a 500: `json.loads('"\\ud800"')`
   yields a `str` Python holds happily, and the UTF-8 encode inside the
   MariaDB driver or the protobuf serialiser then raises
   `UnicodeEncodeError`. Checked in the handler rather than the pattern
   because ECMA-262 outside unicode mode matches code units, so the two
   dialects would not read a surrogate class the same way.
4. **No leading or trailing whitespace.** `name == name.strip()`.
   *Handler.* `str.strip()` removes exactly the characters for which
   `str.isspace()` is true, so this covers NBSP and the other
   `Zs` characters, not just the ASCII space. This is a judgement and
   it is the one rule here with a real cost: see below.
5. **No leading `/`.** *Handler.* An entry name is a relative name.
6. **No trailing `/`, and no empty path segment.** `'//' not in name`
   and `not name.endswith('/')`. *Handler.*
7. **No `.` or `..` as a whole path segment.** `'.' not in
   name.split('/')` and `'..' not in name.split('/')`, which also
   refuses the bare names `.` and `..`. *Handler.*
8. **Internal spaces, `/`, `:`, `\`, unicode, mixed case: all legal.**
   Nothing is normalised, case-folded, percent-decoded or
   NFC-normalised. The bytes the client sent are the key, which is what
   `0a`'s `utf8mb4_nopad_bin` means.

Rules 5 to 7 are about *consumers*, not about the database — the column
stores any string. The consumers are the ones `OQ6` itself names: a
future S3 gateway, a blob-backed filesystem, and more immediately any
client that writes a member to disk under its entry name. Accepting
`../../etc/passwd` now means every one of those has to re-derive the
refusal, and one of them will not. Refusing it where names enter the
system is the one place it is cheap.

The cost of that is honest: an S3 key legitimately permits `..` and a
leading `/`, so these rules narrow what a future gateway could store
here. That is accepted, because `0a` already concluded a bucket design
needs a different key, `(bucket, version, key)`, and so brings its own
table. The master plan's non-goal is not to *preclude* mutable
containers, not to serve them from this table.

Rule 4 is the judgement. `utf8mb4_nopad_bin` makes `'x '` and `'x'`
distinct primary keys (`0a`'s `D12`), so accepting a trailing space
gives two entries that render identically in every listing, log line
and event, and makes sketch point 3's "same name and range returns the
existing entry" behave surprisingly for a client that trimmed.
Stripping silently is worse than either, because the client's manifest
then does not match the name the server stored. So: refuse, with a 400
that says so. What it costs is the ability to record an archive member
whose name genuinely has leading or trailing whitespace. For the
driving case — OVA members named in a manifest — that case does not
arise, and it is recorded as the falsifier.

A 512-character name in a failure message is safe: `clip_state_message`
clips a state message to the 255-character column with an ellipsis
(`schema/object_state.py:33-45`), which is the guard put there after an
over-long instance error message escaped as a `DataError` and skipped
cleanup entirely (issue 4112).

**`D22`. `/` is an ordinary character with no server-side meaning. It
is not a delimiter, it creates no parent entries, and the prefix filter
is a byte prefix over the whole name. An entry name is never a URL path
parameter.**

No meaning now, because the server does not understand container
formats — the master plan's first non-goal — so it cannot be the thing
that decides what a path means. `vmdisks/disk1.vmdk` must be storable
verbatim or the OVA case fails.

Not precluded later, and this is why a byte prefix is the right
primitive rather than a weak one: S3's own model is prefix plus
delimiter, and prefix-only is its subset. A `delimiter` parameter can
be added to `D18`'s listing later without changing the key, the column
or any stored name. A filesystem layer likewise derives directories
from names; it does not need the server to have stored them.

Never a path parameter, because this tree has already shown what that
costs. `/label/<path:label_name>` (`external_api/app.py:859`) accepts a
`/` in the path and then has to refuse more than one of them, because
there `/` is a structural separator between a namespace and a label:
"label names may contain at most one /" (`external_api/label.py:68-72`,
`_label_url` at `:30-47`). An entry name containing `/` is a path
inside an archive, not a namespace reference, so the two meanings would
collide. The name therefore travels in the request body on
`POST /blobs/<uuid>/extract`, and as the `prefix` body parameter on the
listing; a member is addressed by uuid, never by name in a URL.

#### A name the API accepts that a tar member could not carry

Nothing happens, by design. The server validates what storage and the
consumers above need; it does not validate representability in a format
it has explicitly decided not to understand. A 512-character name, or a
name with a character `ustar` cannot encode, is accepted and stored, and
a client that must round-trip the name through an archive applies its
own format limit before it asks.

For the driving case the asymmetry only ever runs the safe way. A
`ustar` path is at most 256 bytes (`name` 100, `prefix` 155, and a
separator), and bytes are never fewer than characters, so every legal
`ustar` path is at most 256 characters and always fits in 512. The one
name this loses is a GNU or pax long name over 512 characters, which is
already the falsifier `0a` recorded for the column width.

#### What would falsify these three

- **`D20`.** A member name over 512 characters from a real archive,
  which is `0a`'s falsifier and a key restructure, not a rule change.
- **`D21` rule 4.** A real container whose member names carry leading or
  trailing whitespace — at which point refusing them is the thing
  blocking a faithful import, and the answer becomes accepting them and
  rendering them unambiguously (quoted) in every listing and log line.
- **`D21` rules 5 to 7.** A consumer that wants `..` or an absolute name
  stored verbatim and resolves paths safely itself. An S3 gateway is the
  candidate, and `0a` already routes it to its own table.
- **`D22`.** A client that needs the server to enumerate "directories"
  within a container — a filesystem layer that cannot derive them
  itself. That is a `delimiter` parameter on the listing, not a change
  to what is stored.

### `OQ8`: does a container need to be marked complete

**`D23`. Deferred. No completeness marker is built, and in exchange the
listing is required never to imply completeness: no field named
`complete`, no total, and `more_available` means "more rows in this
walk" and nothing else. Four observations bring it back, named below.**

`D9` expected this deferral and the evidence supports it. Deferring is
genuinely cheap here, which is the test a deferral has to pass:

- **It is additive.** The marker is a new row in a new place, not a
  column on an entry, so adding it later migrates nothing. Entries are
  append-only (sketch point 2), so no existing row's meaning changes.
- **No client needs it yet.** `0b`'s `D13` has the extracting client
  poll each member blob, so it learns when *its own* extractions
  finished with no container-level concept at all. The OVA plugin reads
  the archive's manifest locally (the master plan's mission), so it
  knows what it asked for; nothing else reads entries in phases 1 to 5.
- **Nothing in the tree has a "view complete" concept** to copy or to
  be consistent with. An object has a state; a `(container, namespace)`
  pair is not an object.

The guard costs nothing and is what makes the deferral safe rather than
merely cheap. The hazard of deferring is not the absent marker, it is a
listing that *reads* as complete: a client that sees ten entries and no
`more_available` would reasonably conclude the container has ten
members. So `D18`'s reply and the endpoint's documentation say what the
rows are — "the entries this namespace has extracted from this
container so far" — and `more_available` is documented as a statement
about the page, never about the extraction. Two different facts that a
loosely named field would merge.

#### What brings it back

Any one of these, and the fourth is the likely one:

1. **Any consumer other than the extracting client makes a decision
   from the entry list's completeness.** The master plan's "boot this
   stored appliance" path is the named candidate: it would need to know
   that the disks it can see are all the disks.
2. **One extraction request creates more than one entry.** Then a
   partial set means a *failed request* rather than an unfinished
   client, and the distinction becomes server-side state that only the
   server can record.
3. **Entries become visible across namespaces** (`D19`'s falsifier), so
   that a reader did not write the rows it is reading and cannot know
   what is missing.
4. **Phase 5 finds it cannot resume an interrupted import.** This is
   the concrete, observable one, and it follows from `0b`'s `D15`: a
   failed extraction leaves the member in `error` with no entry, and
   the per-blob sweep deletes an error blob after `BLOB_ERROR_RETENTION`
   of 3,600 seconds (`daemons/cluster/scheduled_tasks.py:83`,
   `:636-645`). So for one hour a failed member is distinguishable from
   a never-attempted one, and after that hour the two look identical.
   A plugin resuming a day-old import cannot tell "this member was
   never extracted" from "this member's extraction failed and was swept"
   — and it does not need a *completeness* marker to fix that, it needs
   to re-extract, which is idempotent by `0a`'s `D11` key and `0d`'s
   reuse rule. If phase 5 finds re-extraction is not an acceptable
   answer, that is the observation that reopens this question.

#### What it would look like if it came back

Recorded so a later phase does not redesign it: a second table
`blob_entry_sets`, keyed `(container_blob_uuid, namespace)`, carrying
`complete_at` and nothing else. A table rather than a column on
`blob_entries`, because the fact is about the pair and not about any
one entry — there is no row to hang it on when a namespace has
extracted nothing — and because `0a`'s argument against overloading one
table with two meanings applies again. Its key is 128 + 252 = 380 of
3,072 bytes. Marking it would be a `PUT`, and it would be advisory: it
says "this namespace has stopped extracting", never "these are all the
container's members", which only the client's own manifest can say.

#### What would falsify this deferral

Finding that a marker is *not* additive after all — a design in which a
client's correctness depends on the marker having existed from the
first entry, so that containers extracted before the marker landed are
permanently ambiguous. The audit to run before building it is whether
any already-extracted container would need backfilling, and if the
answer is yes, the deferral cost more than it saved.

#### Constraints these answers put on later steps

Noted as constraints, not answered:

- **`0d` (`OQ4`).** `D18`'s listing is how a client discovers that a
  range is already extracted, so the reuse rule and the listing are
  each other's clients. Mandatory exact-range reuse also means a
  caller can learn, from a reuse that returns somebody else's member
  blob, that *some* namespace extracted that range — an existence fact,
  not a name or a namespace. `D19`'s filter does not cover it, because
  it is in the extract response rather than in a listing. `0d` should
  say whether that is acceptable; the alternative is that reuse is
  invisible and the second extractor pays for a copy.
- **`0d` (`OQ9`).** Neither endpoint is a discovery mechanism, and
  `OQ9` must not be answered as though it were. `D18`'s listing is
  keyed on a container blob uuid the caller already has, and there is
  no reverse index from a name to a container: `0a`'s key starts with
  the container, so "which container holds an entry named `x`" is a
  full scan and this plan does not offer it. So `OQ9`'s re-import has
  to find its container by artifact name, by label or by checksum
  before the entries listing is reachable at all, and the listing is
  the step *after* discovery rather than the discovery itself.
- **`0d` (`OQ11`).** `D18` bounds what a listing *returns*, not how many
  entries a container may hold. Nothing in `OQ5`'s answer limits a
  caller to one page's worth of extractions, so the entries per
  `(container, namespace)` cap that `OQ11` lists as an option is still
  entirely `0d`'s to decide. If `0d` picks a cap, it should be a number
  a single page can show.
- **`0e` (`OQ7`).** `D17` makes `reference_count` in
  `Blob.external_view()` (`blob.py:296`) the only user-visible effect of
  entries on an existing surface. An old sf-api rendering that field
  against an upgraded gateway shows a count that includes entries,
  which is correct and harmless; the hazard `0e` works is the reverse
  direction, and this answer adds nothing to it.
- **Phase 2 and 4 work this implies.** Phase 2 adds the
  `(member_blob_uuid, namespace, container_blob_uuid)` secondary index
  of `D19` and a paged `_direct_` accessor carrying `D18`'s byte
  budget, with `get_objects_by_state_page` (`mariadb.py:5842-5885`) as
  the exemplar for the public accessor's contract and its `ValueError`.
  Phase 4 adds the two endpoints, `BLOB_ENTRY_NAME_MAX_LENGTH` in
  `constants.py`, `BLOB_ENTRY_NAME_PATTERN` in `external_api/blob.py`,
  the handler checks of `D21` rules 3 to 7, the ceiling-equals-column
  test copied from `tests/test_mariadb_object_key_width.py:153-168`,
  and the client-python accessors in the sibling repository.
- **Numbering.** This step produced `D17` through `D23`. The next
  step's decisions start at `D24`.

### `OQ4`: does an extracted member reuse an existing blob

Citations in these three answers were re-checked against this worktree
on 2026-12-03. Every commit on this branch touches `docs/` only, so the
code read is still `develop` at `1e4deca8aa` and
`git diff --stat develop -- shakenfist/` is empty. One citation is into
the sibling `client-python` repository and says so.

**`D24`. The narrow form is mandatory and the wide form is not this
plan's. An extraction whose `(container_blob_uuid, offset, length)`
matches a row of `blob_entries` returns that row's
`member_blob_uuid` instead of copying anything — whatever the name, and
whatever the namespace that first extracted it. Reuse by sha512 across
unrelated blobs is refused as out of scope and routed to the blob
storage roadmap.** This confirms the narrow half of the master plan's
`OQ4` and declines the wide half.

#### Why the narrow form needs no hashing, and is therefore free

Two extractions of the same byte range of the same immutable blob
produce the same bytes. That is the master plan's own
"true by construction" argument used twice: the server made the first
member from the container's bytes, so a second request for the same
range is asking for a member it already has. No digest is read, no
file is opened, and the only new row is the asking namespace's own
entry.

The index this needs is the one `0a` already costed: a secondary index
on `(container_blob_uuid, offset, length)`, 128 + 8 + 8 = 144 of
`MAX_INDEX_KEY_BYTES`'s 3,072 (`schema/sqlalchemy.py:328`),
deliberately not namespace-scoped. The lookup is a left prefix of it.

Reuse is **mandatory** rather than offered, for two reasons. A caller
cannot tell whether a range is already extracted without a listing
round trip it would have to make per member, and a rule the client
opts into is a rule the abusive client opts out of — which is the
whole of its value as `OQ11`'s first mitigation.

#### What reuse does to the rest of the answer set

- **The entry is still the asking namespace's own.** `(container, ns2,
  name)` is a new row pointing at the shared `member_blob_uuid`. No
  namespace learns another's entry names, so `0c`'s `D19` filter is
  untouched, and sketch point 5's reasoning survives intact.
- **The member's reference count now has two entries pointing at it**,
  possibly in different namespaces, so neither namespace deleting its
  own entry frees the member. That is `0a`'s three-source count doing
  its job and it needs nothing new — but see the constraint to `0e`
  below, because reuse makes the entry-only member *more* common, not
  less.
- **`D13`'s 202-plus-poll shape covers reuse unchanged, and stays
  202.** `0b`'s constraint asked how. The answer is that the status
  code does not carry the information; the body does. A reuse returns
  the existing member's `external_view()` with `state` already
  `created`, so a client that reads the body it has been handed never
  polls. Answering 200 on reuse and 202 on a copy would put the same
  fact in two places and oblige every client to branch on a status
  code to learn what one field already tells it.
- **Hashes are already recorded**, because `D14` hashes in the copy
  pass and the first extraction has finished. Reuse therefore costs no
  hashing either, which is `0b`'s constraint restated.
- **A matched entry whose member is not usable falls through to a real
  copy.** The match tests the member's state row for `created` under
  the container's lock, so a member in `error`, `deleted`, or gone
  (hard deleted, with its entry row removed by the same pass) is not
  reused. This bullet first said the lookup "is part of `D16`'s single
  transaction", and the cross-check showed that cannot hold: `D16`'s
  transaction runs *after* the copy, and the point of reuse is that
  there is no copy. What `D24` decides is unaffected — reuse is
  mandatory, copies nothing, and answers with a `created` member — but
  *where* the lookup runs is not settled here. It is the first item
  under *What the eleven answers do not settle*.

#### Why the existence disclosure is acceptable

`0c`'s constraint asked whether it is acceptable that a reuse tells the
second extractor that *some* namespace already extracted that range.
It is, and the reason is not "the fact is small" — it is that the same
caller can already obtain strictly more without this plan:

1. `GET /blobs/<uuid>/data?offset=&limit=` is open to any
   authenticated caller — `BlobDataEndpoint`
   (`external_api/blob.py:232`) carries no admin decorator, and
   `GET /blobs` at `external_api/blob.py:332-333` is the only route in
   that file that does. So a caller who can name the container can
   read the exact range's bytes.
2. It hashes them locally and asks
   `GET /blob_checksums/sha512/<hash>`, which returns the matching
   blob's full `external_view()` plus `instances`
   (`external_api/blob.py:448-450`) for any blob in `created` with a
   valid recorded hash (`_direct_find_blob_by_hash`,
   `mariadb.py:10083-10089`).

That is the member's uuid, its reference count and the cluster-wide
list of instances using it — more than a reuse discloses, available
today, to the same caller. Mandatory reuse therefore opens no new
class of disclosure. The pre-existing one `0c` recorded is the thing
worth fixing, and it is still not this plan's to fix.

#### Why the wide form belongs to the blob storage roadmap

- **It would be the server's first deduplication by hash.** Confirmed,
  not assumed: `find_blob_by_hash` (`mariadb.py:11096`) has exactly one
  non-servicer caller, `external_api/blob.py:438`, the other three
  matches in the tree being its own three-layer accessors and the
  `FindBlobByHash` servicer (`daemons/database/main.py:1998-1999`).
  Deduplication today is the *client* looking a hash up and passing
  `blob_uuid` to `POST /artifacts/upload/<name>`, which the parameter's
  own published description says in terms — "used by the command line
  client if an upload would have created a duplicate blob to one
  already in existence" (`external_api/artifact.py:567-571`) — and
  which the handler implements by skipping the conversion entirely
  (`external_api/artifact.py:688-691`).
- **It would not save the expensive half.** To know a range's sha512
  you must read every byte of it. `D14` hashes in the copy's single
  pass, so the digest arrives at the *end* of the work: the discovery
  that a duplicate exists would come after the read and after the
  write, and the only saving is unlinking the file you just made. That
  is lazy deduplication — detect afterwards, collapse later — which is
  precisely the roadmap's phase 2, and doing it inside an extraction
  buys a worse version of it.
- **It needs a query that does not exist.** The roadmap already says
  so: `find_blob_by_hash` is `LIMIT 1`, and "finding *all* blobs
  sharing a hash is a new query"
  (`docs/plans/blob-storage-roadmap.md:208-211`). It also needs the
  agreement rule that roadmap names, because `blob_hashes` is keyed
  `(blob_uuid, node, algorithm)` and a blob with N replicas has N rows
  per algorithm.

So the wide form is declined here rather than deferred: it is not a
question this plan can answer better by waiting. `0f` should say so in
the roadmap's phase 2, so that its planner does not find an extraction
path that has quietly pre-empted the design.

#### What would falsify `D24`

- **The narrow form.** A container format whose members legitimately
  overlap, so that one range is extracted under two names with
  genuinely different intended meanings — at which point sharing one
  member blob is still correct, but the entry-level consequences
  (`0c`'s listing showing two names for one blob) want documenting
  rather than discovering.
- **Mandatory rather than offered.** A client that must have a
  *private* copy of a member — one it may delete without another
  namespace's entry holding it alive. Nothing in phases 1 to 5 wants
  that, and if one did the answer is a `no_reuse` parameter, not a
  change to the default.
- **The wide form staying out.** The roadmap's phase 2 landing first
  and giving the server a working "all blobs with this hash" query
  with an inter-node agreement rule. Extraction then gets by-hash
  reuse for free, as a caller of that machinery, and this decision
  becomes "reuse by range here, by hash there" rather than
  "range only".

### `OQ9`: how a re-import finds the earlier container

**`D25`. By the artifact name, which already works and needs no server
change at all. The client resolves `GET /artifacts/<name>`, reads
`blob_uuid` from the view, and confirms the match with
`GET /blobs/<blob_uuid>/checksums/<algorithm>` against a digest of its
local file. Checksum *search* and labels are both rejected as the
discovery mechanism.** The master plan frames `OQ9` as needing a
checksum lookup; that framing is wrong, and the correction is that the
lookup it needs already exists under a different name.

#### Name lookup, end to end, in code that is already there

1. **The name is already derived and already recorded.** An upload with
   no explicit `source_url` is given
   `sf://upload/<namespace>/<artifact_name>`
   (`external_api/artifact.py:616-618`, `UPLOAD_URL = 'sf://upload/'`
   at `artifact.py:40`), and `Artifact.owned_from_url`
   (`artifact.py:402`) is what the upload handler resolves it with
   (`external_api/artifact.py:642-643`). So the first import's own
   naming is what the second import looks up, with no new convention
   invented by the plugin.
2. **`GET /artifacts/<ref>` accepts the name.** `ArtifactEndpoint.get`
   carries `@arg_is_visible_artifact_ref`
   (`external_api/artifact.py:328`), which resolves a name across
   everything the caller can see (`:125-138`) through
   `Artifact.from_db_by_ref` (`artifact.py:243-258`), pushing state,
   namespace and name into one indexed query.
3. **The view carries `blob_uuid`.** `Artifact.external_view()` folds
   in `most_recent_index` (`artifact.py:578-581`), which is
   `{'index': ..., 'blob_uuid': ...}` (`artifact.py:537-542`).
4. **The entries listing is then reachable**, which is where `0c`'s
   `D17` takes over: `GET /blobs/<blob_uuid>/entries` says which
   members this namespace has already extracted, and the client
   extracts only the rest. That is the path by which the master plan's
   "re-importing the same OVA extracts nothing" criterion is reached.

Two edges a client must handle, both pre-existing: a name that
resolves to more than one artifact is a 400 rather than a pick
(`external_api/artifact.py:80-81`), and the widening resolver can land
on a *shared* artifact owned by another namespace, which is the right
answer for the future "boot this stored appliance" path and the wrong
one for a plugin that meant "mine" — such a plugin names its namespace
in the body, which turns the widening off (`:70-72`).

#### Why name, and not checksum search

Name lookup answers the question actually being asked. "Where is the
container I imported before?" is a question about *this namespace's
naming*, and `/blob_checksums/<algorithm>/<hash>` answers a different
one: "does the cluster hold a blob with these bytes?" A hit there may
be any blob — an unrelated artifact's index, somebody else's upload —
and is not evidence that a container, with entries, exists. It is the
upload-deduplication question, and the master plan's own fallback
sentence already routes that to the blob storage roadmap.

The practical costs on top of that, each checked:

- **It requires hashing the whole OVA before asking anything.** The
  master plan says this and it is the decisive cost for a multi-
  gigabyte appliance, because name lookup costs one request.
- **The endpoint's published declaration does not admit the algorithm
  an OVF manifest uses.** See the defects below.
- **The client has no accessor for anything but sha512.**
  `get_blob_by_sha512()` hard-codes the path
  (`shakenfist_client/apiclient.py:1657-1658`, in the sibling
  `client-python` repository at `0095058`, read 2026-12-03), and the
  documented example is sha512-only
  (`docs/developer_guide/api_reference/blobs.md:87-110`). Choosing
  checksum search would add client work to reach a worse answer.

Labels are rejected for a smaller reason: a label is an artifact under
another URL scheme, with its own structural rule that a label name may
contain at most one `/` (`external_api/label.py:38-41`, `:70-72`), so
using labels means the plugin inventing and maintaining a second naming
convention over the mechanism `D25` already uses. It
reaches `blob_uuid` the same way and adds a rule.

#### Checksums still have a job, and it is confirmation

A name resolves to whatever that namespace last uploaded under it, so
name lookup finds a *candidate*, not a proof. The client confirms with
the container blob's size and one digest, read from
`GET /blobs/<blob_uuid>/checksums/<algorithm>`
(`BlobChecksumEndpoint`, `external_api/blob.py:380-414`), compared
against a digest of its local file. Two properties make this the right
half of the split: the comparison is optional for a client that trusts
its own naming, and the endpoint is the per-blob one, which works for
every algorithm in `BLOB_HASH_ALGORITHMS` — including the sha256 an
OVF manifest usually names (`constants.py:135`).

Note the shape of that endpoint, which is already `0b`'s precedent for
polling a resource rather than an operation: an unknown hash enqueues
`verify_size_and_checksum` at `PRIORITY.user_waiting` and returns
`None`, for the caller to poll (`external_api/blob.py:394-413`). A
client confirming a re-import may therefore have to ask twice.

#### Two documentation defects on the search endpoint, and two more

Recorded as findings. Not fixed here, and not `D7`'s to carry —
neither is made acute by either plan, and both are one-line
documentation edits.

| Where | Defect |
|---|---|
| `external_api/blob.py:421-422` | `algorithm` is published as "one of sha1, sha512, or xxh128". The handler accepts anything in `BLOB_HASH_ALGORITHMS`, which includes `sha256` (`:432-433`, `constants.py:135`). A client coding against the declaration would not know it may ask for the algorithm an OVF manifest names. |
| `external_api/blob.py:428` | A `404` is declared and never returned. Every unknown case returns `None` (`:440`, `:444`, `:446`), which is HTTP 200 with a JSON `null` body. |
| `external_api/blob.py:385-386` | The **per-blob** endpoint carries the same wrong algorithm list, so the defect is on both routes rather than only the search one. This matters more than the search endpoint's copy, because `D25` puts the per-blob route on the confirmation path. |
| `external_api/blob.py:419` | The search endpoint's summary is "Search for a blob by sha512 hash", though the route is `/blob_checksums/<algorithm>/<hash>` and any of the four works. |

The first two are the ones this brief named and both are confirmed as
written. The third and fourth are additions from reading the
neighbourhood. A fifth, already recorded in the blob storage roadmap
and repeated here only so it is not re-filed: five sites name an index
`idx_hash_lookup` that was never built (`schema/blob_hash.py:5`,
`mariadb.py:3921`, `:10067`, `:11099`, `external_api/blob.py:437`) —
the index exists, under the generated name
`idx_blob_hashes_algorithm_hash_value` (`schema/sqlalchemy.py:703`).

#### What would falsify `D25`

- A plugin that cannot choose its own artifact name — importing on
  behalf of a caller who supplies the name, with no guarantee it is
  stable between imports. Checksum search becomes the only discovery
  mechanism at that point, and its cost (a full local hash) is paid.
- Upload deduplication landing in the blob storage roadmap, which
  would make "uploads nothing" true without any discovery step at all:
  the client uploads, the server recognises the bytes, and `OQ9`
  becomes a question about saving the *request* rather than the
  transfer.
- An OVA whose container blob is not the artifact's most recent index.
  `most_recent_index` is the highest index number, so a namespace that
  uploads a second, different OVA under the same name moves what the
  name resolves to. The confirmation step is what catches it, which is
  why it is in the answer rather than optional.

### `OQ11`: what limits extraction

The quota verdict first, because the master plan's first option
depends on it.

#### The quota verdict

**A namespace quota exists; nothing in it counts bytes of blob
storage.** The survey's unverified finding is confirmed in substance
and its wording was too strong.

What exists is a quota over *placement capacity*. `namespace_claims`
carries `limit_cpus`, `limit_memory_mb` and `limit_disk_gb`
(`mariadb.py:4450-4453`), the model's own header calls a claim "a
namespace's promise of aggregate capacity from the cluster: so many
cpus, so much memory and so much disk"
(`schema/namespace_claim_data.py:3-6`), and the admission code calls
it a quota throughout — "a namespace-wide quota must count it once"
(`mariadb.py:28429-28431`), "a namespace quota covers the namespace's
instances wherever they are stranded" (`:28444-28445`), and
"neither namespace quota exhaustion nor a booking somebody is holding
is something a wait clears" (`constants.py:391-392`). So "no namespace
quota exists" would be false.

What that quota counts is instances. `used_disk_gb` is a
`SUM` over each instance's `disk_spec` JSON, through `JSON_TABLE`
(`mariadb.py:28374-28392`, with `disk_spec_virtual_gb` at `:28226` as
the reference semantics), and the published description of the limit
says so in one line: `limit_disk_gb` is "the instance disk, in
gigabytes, the namespace may hold at once"
(`docs/user_guide/ansible.md:422`). Blobs, artifacts and uploads
contribute nothing to it.

How this was searched, so the next reader can redo it:

1. Identifier search for a storage quota by every plausible name —
   `disk_quota`, `storage_quota`, `blob_quota`, `max_storage`,
   `bytes_quota` — over `*.py`, `*.md` and `*.yml` in the whole tree.
   Zero hits of any kind.
2. `grep -rni quota` over `shakenfist/` excluding tests: eleven lines
   in five files, every one of them about placement capacity. They are
   the citations above plus `instance.py:301`,
   `external_api/base.py:227`, `external_api/instance.py:292`,
   `constants.py:328` and `mariadb.py:29632`, `:29653`, `:29942`.
3. The claim table's columns and the query that fills them, read
   rather than inferred (above).
4. `docs/` for the same word: the project's own feature matrix lists
   "Quotas" against "No plans" (`docs/features.md:139`), which is the
   published statement that general quotas are not a thing Shaken Fist
   has.

#### `D26`

**`D26`. Three limits are adopted and one is deferred. Per
`(container_blob_uuid, namespace)`: the sum of the distinct member
blobs' lengths may not exceed `BLOB_EXTRACT_BYTES_MULTIPLE` (default
2) times the container's `size`, and the entry count may not exceed
`BLOB_EXTRACT_MAX_ENTRIES` (default 500). Both are a 403 with a
published stage, not a 507. Per container, extraction operations are
serialised through `runs_after` and the number outstanding is capped
at `BLOB_EXTRACT_MAX_OUTSTANDING` (default 16), which is a 429.
Counting bytes against a namespace quota is rejected; rate limiting is
deferred with a named trigger.**

Mapping onto the master plan's four options, once each:

| Option | Verdict |
|---|---|
| Count extracted bytes against the namespace's quota | **Rejected.** No quota counts bytes (above), and building one needs a blob owner. |
| Cap the entries per `(container, namespace)` | **Adopted**, and joined by a byte budget, because an entry cap alone bounds rows and not bytes. |
| Make exact-range reuse mandatory | **Adopted.** It is `D24`, and it is counted as an `OQ11` mitigation here and only here. |
| Rate-limit the operation | **Deferred**, mechanism named, trigger named. |

**Mandatory reuse is counted once, as the first mitigation, and it is
not sufficient.** This is the double-counting `D5` warned about, so it
is stated plainly: `D24` decides reuse, `D26` counts it, and no other
answer counts it again. What it kills is the master plan's first abuse
shape, "the same 10 GB range under many names" — one copy, then
metadata. What it does nothing about is the second shape, "many
overlapping ranges": offsets 0, 1, 2 for the same length are three
distinct keys and three real copies, and reuse cannot tell them apart
from three legitimate members. Worse, reuse *creates* a third shape.
Because a repeat under a different name now costs no bytes at all, a
million names over one reused member is a million rows for the price
of one copy. The entry cap exists because of reuse, not beside it.

**The byte budget is the bound that matters, and it is scale-free.**
The sum is over the distinct `member_blob_uuid` values in the pair's
entries — distinct, so that the thing reuse was adopted to make free
is not then charged for twice — against a multiple of the container's
own `size` (`blob.py:349`), which the extract endpoint already reads to
validate the range (`D13`). The consequence worth keeping is
cluster-wide: extraction can inflate stored bytes by at most a
constant multiple of the container bytes that already exist, whatever
any caller does, because a container that does not exist cannot be
extracted from and a container's budget is spent permanently — entries
are append-only while the container lives (sketch point 2), so a
namespace cannot free its own budget and retry.

Two is the multiple because a faithful extraction of an archive's
members sums to slightly *less* than the archive (headers, padding,
the members not extracted), so 1 would admit the driving case with no
headroom at all, and the one case that needs headroom is real: a
member whose extraction failed and whose error blob was swept has to
be extracted again (`0c`'s `D23`, point 4). A multiple rather than an
absolute size because the legitimate demand scales with the container
and nothing else does. `0` disables it, as `AUTH_RATE_LIMIT_PER_MINUTE`
is disabled by `0` (`config.py:685-691`).

**Where both caps are enforced, and why that makes them exact.** The
authoritative check is inside `D16`'s transaction, which already holds
a write lock on the container's state row (`D16` step 2). Every entry
commit for one container therefore serialises behind that lock, so a
single `SELECT COALESCE(SUM(length), 0), COUNT(*)` over a left prefix
of `0a`'s primary key, taken after the lock, cannot be raced: the caps
are exact, never overshot, and no concurrent pair of requests can both
pass. A request that fails the check rolls back, the member goes to
`error` and `D15`'s sweep deletes it, so over-budget storage never
persists. The same check also runs at admission, before the copy, as a
cheap refusal — the counters only rise, so a request refused at
admission would certainly be refused at commit, and admission is where
an honest client learns without paying for a copy.

**403, not 507, and this tree says which.** A refusal because the
namespace has already used capacity its own claim declared is a 403
with a published `stage`, deliberately "a different status code from
the 507 every other capacity refusal gets, because the request is not
asking for capacity the cluster lacks"
(`constants.py:318-334`, and the 507 mapping it contrasts with at
`external_api/auth.py:2209-2211`). Both of `D26`'s per-pair caps are
exactly that: the caller's own ceiling, not a shortage. They are also
not transient in that convention's sense — no wait clears them — so
they must not be published as retryable.

**What bounds the *work*, which nothing else in this plan does.**
`0c`'s `D18` bounds what a listing returns; the byte budget bounds what
is stored; neither bounds the copying. Two mechanisms do, and both
exist:

- **Serialisation through `runs_after`.** The extraction operation
  targets *both* blobs. Targets are declared by a model's
  `target_fields` map (`schema/operations/node_blob_op.py:35-37`), one
  operation may target many objects — "one op can target many objects
  (e.g. node_inst_net_iface_op targets instance, network, and
  interface)" (`mariadb.py:2291-2296`, the three-target example at
  `schema/operations/node_inst_net_iface_op.py:39-43`) — so an
  extraction declaring `container_blob_uuid` and `member_blob_uuid`
  gets a target row for each. The container's rows then make
  `container.pending_cluster_operation_dependencies()`
  (`baseobject.py:1197-1232`) a working `runs_after` list, which is
  `0b`'s lever, and extractions from one container execute one at a
  time. That bounds the copying to one member per container at a time
  with no counter, no refusal and no new mechanism — and it is
  probably faster in aggregate, since the parallel case contends for
  one node's disk. It depends on the extraction task not being
  observational, which `0b`'s `D13` already requires.
- **A cap on outstanding extraction operations per container.** With
  the caps above exact and serialisation in place, what a flood still
  costs is *wasted* copies: a caller may queue thousands of
  extractions that each copy bytes and then fail the commit check. The
  depth cap bounds that waste. It is one indexed `COUNT(*)` on
  `cluster_operation_targets` — `idx_cot_target`, whose trailing
  `observational` column exists so the filtered readers are served by
  the index (`mariadb.py:2306-2310`) — with no operation objects
  loaded, and 16 is chosen so an OVA's handful of members never meets
  it. A 429, because unlike the per-pair caps this one *is* cleared by
  waiting.

The depth cap is namespace-blind, and that is its known cost: one
namespace's queued extractions delay another's from the same shared
container. Narrowing it to a pair needs the operation's static values
read per row, which is the load the count was shaped to avoid. Taken
knowingly, with the falsifier below.

**500 entries, because that is what a single page always shows.**
`0c`'s constraint says a cap should be a number one page can show.
`D18` publishes a 1,000-row limit but stops a page early at a 1 MiB
name budget, which at the worst-case 2,048-byte name is 512 rows. 500
is therefore the largest round number that is *always* one page
whatever the names cost, and it is already a page size this tree uses
(`DELETED_OBJECT_PAGE_SIZE`,
`daemons/cluster/scheduled_tasks.py:124`). An OVA has single digits.

**Rate limiting is deferred, not rejected, because the mechanism is
already general.** `federation.enforce_rate_limit(source, limit,
what)` (`federation.py:845-883`) counts attempts per source per
60-second window (`RATE_LIMIT_WINDOW_SECONDS`, `federation.py:796`) in
a MariaDB table, cluster-wide rather than per gunicorn worker
(`mariadb.py:2934-2966`), and its docstring already states that
callers pass a prefixed source so each route gets its own budget and
that `POST /auth` is a caller that "is not a federation route at all"
(`external_api/auth.py:227`, `:3161`, `:3505`, `:3647`). Adopting it
for extraction is a config value and one call. It is deferred because
the three adopted limits leave only one shape uncharged — a client
retrying a *failing* extraction, which writes no entry and so consumes
no budget — and the depth cap already bounds how much of that is in
flight at once. **The trigger** is observing repeated failed
extractions from one source in production or CI; the fix is
`enforce_rate_limit('blob-extract:%s' % source)` with its own config
value and a 429, declared as `external_api/auth.py:194` declares its
own.

One mechanical note for whoever adopts it: the counter's `source`
column is `VARCHAR(64)` (`mariadb.py:2961`), sized for an IPv6 address
with room for a prefix, and `NAMESPACE_NAME_MAX_LENGTH` is 63
(`constants.py:30`). So the key can be a prefixed source address, as
every existing caller's is, but it cannot be a prefixed *namespace*
without widening that column.

#### Why the quota option is rejected rather than deferred

The quota verdict is only half the reason. The other half is that
charging a namespace for extracted bytes requires knowing which
namespace owns a member blob, and blobs have no owner: the rule is
stated as a rule in `docs/developer_guide/authentication.md:36-42`,
and the blob storage roadmap's own danger box says inventing one "is
the largest single piece of work in this phase" and that such a change
"lands on the authentication model rather than on blob storage"
(`docs/plans/blob-storage-roadmap.md:157-173`). A member blob reused
across namespaces (`D24`) has no single namespace to charge in the
first place.

`D26`'s byte budget gets the same protection without any of that,
because it is keyed on the pair that *asked* rather than on an owner,
and the asking is recorded in `blob_entries` already. If a real storage
quota is ever built, the budget is the thing it subsumes, and the
multiple becomes a special case of a general limit.

#### What would falsify `D26`

- **The byte budget's multiple.** A legitimate container from which one
  namespace must extract more than twice its own size — a format whose
  members overlap heavily, or a workflow that extracts the same
  container under many distinct ranges on purpose. The answer is a
  larger multiple, which is a config change, not a design change. The
  falsifier for the *shape* is stronger: finding that the demand does
  not scale with the container at all, which would make a multiple the
  wrong unit.
- **The 500-entry cap.** A real archive with more than 500 members that
  somebody wants fully extracted. The cap then has to rise past what
  one page shows, and `D18`'s single-page property is what is lost;
  `0c`'s reasoning for that property should be re-read before it is
  given up.
- **403 rather than 507.** Finding that clients in practice treat a 403
  from this route as an authentication failure and re-authenticate in a
  loop. The published `stage` field is what is supposed to prevent
  that, and it is the thing to check.
- **Serialisation.** A measurement showing that two extractions from
  one container on one node are meaningfully faster in parallel — which
  would mean the node's storage is not the bottleneck the serialisation
  assumes, and the bound should move to a small concurrency allowance
  instead of one.
- **The namespace-blind depth cap.** One namespace observably delaying
  another's import of a shared container. The fix is to carry the
  extracting namespace into the count, which the operation already has
  to hold for `D16` to write the entry, at the cost of loading the
  outstanding operations rather than counting rows.
- **The whole set.** Chunking landing (the roadmap's phase 3) makes an
  extraction a splice rather than a copy, at which point the byte
  budget is measuring something that is no longer spent and the work
  bound is pointless. The entry cap survives, because rows are rows.

#### Constraints these answers put on later steps

Noted as constraints, not answered:

- **`0e` (`OQ7`).** `D24` makes the rolling-upgrade hazard *worse*, not
  better, and `0e` should say so rather than inherit the master plan's
  framing. A reused member is by construction a blob that some other
  namespace already had an entry for, and reuse is most valuable
  exactly for the members that never become artifacts — an OVA's
  descriptor, manifest and certificate, which `OQ7` already names as
  the silent-data-loss case. So mandatory reuse concentrates the
  entry-only members rather than diluting them, and makes a single
  deletion by an old reaper cost two namespaces instead of one.
- **`0e` (`OQ7`).** `D26`'s limits are enforced in sf-api at admission
  and inside `D16`'s sf-database transaction. No reaper and no cluster
  daemon enforces them, so there is no third upgrade direction here: an
  old sf-api does not have the endpoint at all, and a new sf-api
  against an old gateway fails hard on a missing
  `CompleteBlobExtraction` RPC rather than silently skipping a limit.
  `0e` may use that as the easy half of its three-direction analysis,
  and should note that a *limit* failing open costs storage while a
  *lifetime* failing open costs data — which is why the capability
  token's job here is to stop a client calling an endpoint that is not
  there, not to protect anything.
- **`0e` (`OQ7`).** The extraction operation must target the container
  as well as the member (`D26`). That gives the container a pending
  mutating operation during every extraction from it, which is also
  what `D15`'s requested reaper guard would read
  (`has_pending_cluster_operation`, `baseobject.py:1168-1179`). `0e`'s
  issue text for the 300-second window should therefore cover the
  container, not only the member.
- **`0f` (master plan).** Three amendments. `OQ4`'s text ("may be
  better left to that plan") is now settled in both halves and should
  say so. Sketch point 3's repeat rule gains a companion — a different
  name for the same range is a *new entry over a reused member*, not a
  conflict — and the conflict case stays "same name, different range".
  And the success criterion "Extraction beyond whatever limit open
  question 11 sets is refused" now has three limits and two status
  codes behind it, so it should name them or say "the limits of phase
  0's `D26`".
- **`0f` (blob storage roadmap).** Its phase 2 should record that
  extraction does *not* do by-hash deduplication and will not, so that
  its planner designs lazy deduplication without assuming an
  extraction path has pre-empted it; and that the "find all blobs
  sharing a hash" query it already identifies as new is the thing
  extraction would have needed.
- **`0f` (Execution decomposition).** Phase 2 gains the
  `(container_blob_uuid, offset, length)` secondary index of `D24`, and
  the `SUM`/`COUNT` guard inside `CompleteBlobExtraction`. Phase 4
  gains three config values in `config.py`, the 403 stage token, the
  429, and the reuse branch's effect on the extract endpoint's
  published responses. Phase 5 gains nothing server-side for `OQ9`,
  which is the point of `D25`.
- **Findings for the management session, not for `D7`.** The four
  documentation defects on the two checksum routes
  (`external_api/blob.py:385-386`, `:419`, `:421-422`, `:428`) and the
  five stale `idx_hash_lookup` mentions. One-line edits, no plan owns
  them, and neither plan makes them acute.
- **Numbering.** This step produced `D24`, `D25` and `D26`. The next
  step's decisions start at `D27`.

### `OQ7`: what the rolling upgrade contract is

Citations in this answer were re-checked against this worktree on
2026-12-03. Every commit on this branch touches `docs/` only, so the
code read is still `develop` at `1e4deca8aa` and
`git diff --stat develop -- shakenfist/` is empty. Paths are relative
to `shakenfist/` as elsewhere in this plan, except `docs/` and
`examples/`, which are at the repository root — `deploy/` is *not*,
it is `shakenfist/deploy/`.

**`D27`. The entry count is a sum computed in exactly one place:
`_direct_count_references_to` (`mariadb.py:9768-9807`), inside
sf-database. No reaper, no cluster daemon and no API handler computes
its own. That is `D6`'s third option and `0a`'s constraint, adopted
unchanged, and it is the whole of the answer for an old reader.**

**`D28`. Of the three upgrade directions, two are closed in code and
one is not. The residual is a tier of two or more `sf-database`
gateways part way through its own roll, and this plan relies on
deploy ordering for it — knowingly, with four conditions, and with
the window written into `upgrades.md` as a migration note rather
than left as a reviewer's inference.**

**`D29`. `blob-extract` is a client fallback token and nothing else.
It is a plain string in `API_CAPABILITIES`, not a
`ConditionalCapability`, and this plan must not describe it as a
safety mechanism.**

**`D30`. The two defects of `D7` are drafted below, verbatim and ready
to post, and are filed by the management session rather than by this
step.** They were filed on 2026-12-03, unchanged from the drafts:
**[#5181](https://github.com/shakenfist/shakenfist/issues/5181)** for
the failed count reading as zero, and
**[#5182](https://github.com/shakenfist/shakenfist/issues/5182)** for
the reaper deleting a blob with an operation pending against it. `0f`
substitutes both numbers in the master plan, where sketch point 7
still claims this plan fixes the first.

#### Direction 1: an old reader against a new gateway

This is the master plan's "worse case" — an old cluster daemon whose
`Blob.ref_count` counts only `object_references`, deleting a member
kept alive only by an entry. It does not arise, because no daemon
counts anything. `Blob.ref_count` (`blob.py:453-465`) is a call to
`mariadb.count_references_to` (`mariadb.py:10914-10937`), which either
goes over gRPC to the `CountReferencesTo` servicer
(`daemons/database/main.py:1813-1838`) and into
`_direct_count_references_to`, or calls that function directly. Either
way the `COUNT(*)` executes in the process that holds MariaDB
credentials, which on any cluster with a database tier is a gateway.
`_direct_count_references_to` carries
`@util_callstack.restrict_caller('shakenfist.daemons.database',
'shakenfist.mariadb')` (`mariadb.py:9764-9767`), so that is not a
convention a later caller can quietly break.

So when `D27`'s sum lands in that one function, every reader of a new
gateway gets a count that includes entries, *whatever version the
reader is*. An old `sf-cluster` on an un-rolled hypervisor sees the
member as referenced and leaves it alone. Nothing is gated, nothing is
advertised, and no node version is consulted. **Enforced in code**, and
the enforcement is the call graph rather than a check.

The master plan's two offered answers are both declined as a
consequence. Gating extraction on "every node runs the new code"
(option one) has no mechanism that works: `get_minimum_object_version()`
returns `inf` from `VERSION_CACHE_MINIMUM.get(objname, inf)` on a cold
cache (`baseobject.py:152-154`) and `_maintain_version_cache()` skips
every node whose metrics are more than 300 seconds old
(`baseobject.py:120-125`), so a cold cache and one stale node both read
as "everything is upgraded". Those are object versions rather than code
versions in any case. An `expires_at` or `last_used` refresh old code
respects (option two) would have to be written by something, and the
only candidate is the cluster daemon — which in the one window that
matters is the daemon that may still be old. Neither option is needed
once the count is in the right layer.

#### Direction 2: a new writer against an old gateway

This splits into three cases that behave quite differently, and the
master plan's single framing hides the split.

**2a. A new gateway against an un-migrated database.** `sf-database`
calls `verify_schema_versions()` at startup
(`mariadb.py:1652-1683`), which compares every entry of
`EXPECTED_SCHEMA_VERSIONS` against `schema_versions` with `actual !=
expected` (`:1672`) — equality, not a floor — and
`_get_table_version()` returns 0 for a table with no version record
(`mariadb.py:1401-1421`). So once phase 2 adds `BLOB_ENTRIES_VERSION`
and `BLOB_CHUNKS_VERSION` to that dict (`0a`'s conventions list), a new
gateway started against a database where `sf-ctl ensure-mariadb-schema`
has not run refuses to start and names the table. **Enforced in code**,
and it is the only part of this area that is genuinely checked. It is
also why `upgrades.md`'s "schema first" instruction is more than
advice: skip it and the database tier simply does not come up
(`docs/operator_guide/upgrades.md:692-711`).

Note what this check does *not* do. It is two-sided only for a table
both versions know about. A table only the new code declares is absent
from an old gateway's `EXPECTED_SCHEMA_VERSIONS`, so an old gateway
iterates its own shorter dict, finds every entry matching, and starts
happily against a forward-migrated database. Two new tables are
therefore invisible to an old gateway rather than fatal to it, which is
the price of `D10`'s shape and is paid again in 2c.

**2b. A single-gateway cluster.** The entry is written by `D16`'s one
composed transaction, `CompleteBlobExtraction`, which is a new RPC. A
new sf-api whose call reaches a gateway that predates it gets
`UNIMPLEMENTED` — the same behaviour
`docs/operator_guide/upgrades.md:564-569` already records for a
removed RPC in the other direction — so the extraction
fails and no entry exists. Nothing is half-written, because the entry
and the member's transition to `created` are the same transaction
(`D16`). And on a single-gateway cluster the overlap cannot happen at
all: the node role starts `sf-database` (`deploy/collection/roles/node/
tasks/register.yml:72`), waits for its gateway to accept connections
(`:90`), waits for it to report `SERVING` (`:108`) and lets clients
reconnect (`:129`) before it starts the base daemons (`:136`) or
sf-api (`:169-199`). **Enforced in code**: fails closed, by the gRPC
status.

**2c. A tier of two or more gateways, part way through its own roll.**
This is the residual and it is the only real hazard in `OQ7`.

Every client round-robins across all of `MARIADB_GATEWAY_HOSTS`
(`mariadb.py:816-818`, and the mechanism in
`util/grpc_channel.py`). The deploy's database-tier play is
`serial: 1`, deliberately, because restarting the gateways in parallel
takes the whole tier down at once
(`examples/_shared/site.yml:889-914`). So on a two-gateway cluster
there is an interval in which host A has converged — new `sf-database`
*and* new sf-api — while host B's gateway is still running the old
code. In that interval:

1. A client calls `POST /blobs/<uuid>/extract` on host A.
2. `CompleteBlobExtraction` round-robins to host A's new gateway and
   commits the member and its `blob_entries` row.
3. Some reader's `ref_count` for that member round-robins to host B's
   old gateway, which counts `object_references` only and returns 0.
4. 300 seconds after the member's `fetched_at`, the reaper deletes it
   (`daemons/cluster/main.py:451-469`, or
   `daemons/cluster/scheduled_tasks.py:647-663`).

Nothing refuses any step. The member is gone, the entry row remains
pointing at a deleted blob, and the container is quietly unusable.
**Documented only.**

The ordering that closes it is real and partly executable, which is
worth being precise about rather than calling it "prose":

- `docs/operator_guide/upgrades.md:555-562` states the rule in prose, for the
  `cluster_operation_targets` v3 migration — both directions worked,
  "Nothing breaks", "so roll the `sf-database` gateways before the
  other daemons". That is the house precedent for the *form* of this
  analysis, and it is also the proof that the ordering is guidance: no
  component reads it.
- `examples/_shared/site.yml` converges the whole database tier
  (play at `:905`) before any other node (play at `:916`), and the
  node role's own ordering contract says so in terms
  (`deploy/collection/roles/node/tasks/register.yml:11-18`). That is
  executable, for a deployer who uses the shipped playbook — but it
  orders *tiers*, and the window above is *inside* the tier's own
  `serial: 1` roll, which no ordering can remove.
- `docs/operator_guide/upgrades.md:712-716`'s manual per-node procedure gives no
  cross-node ordering at all beyond "one node at a time", so a
  hand-rolled multi-gateway cluster has a window as wide as the
  operator's pace.

#### Direction 3: an old reaper meeting rows it cannot interpret

Two sub-cases, and neither is data loss.

**Rows it cannot decode: none exist.** `0a`'s shape adds no
`RelationshipType` member, so the three sites that read a relationship
back with `RelationshipType(row.relationship)` and catch only
`OperationalError` (`mariadb.py:9690`, `:9746`, `:9933`) never see an
unknown string, and the servicer behaviours those would trigger —
`[]` from `GetReferencesTo` (`daemons/database/main.py:1749-1752`),
INTERNAL from `GetReferencesFrom` (`:1803-1811`) — are never reached.
An old daemon does not read `blob_entries` or `blob_chunks` at all; it
does not know the tables exist. **Enforced by construction**, and it
is the reason the master plan chose a separate table in the first
place.

**Rows it does not know to clear: a bounded, self-healing leak.** New
code removes a deleted container's entries from
`Blob._remove_references_held()` (`blob.py:707-712`), reached from
`Blob._state_update()` on the transition to deleted
(`blob.py:703-705`) — sketch point 6. An old cluster daemon deleting a
container during the window runs the old `_remove_references_held()`,
which clears `object_references` rows and leaves the entry rows. Those
rows then keep their members alive, which is a storage leak rather
than a loss, and it self-heals: the hard-delete batch for
`ObjectType.BLOB` (`mariadb_hard_delete.py:394-400`) exists precisely
as the backstop "for one deleted before it did, or whose removal
failed then (issue 4558)" (`:391-393`), so once the entries removal is
registered there — which `0a`'s conventions list requires — the next
hard-delete pass after the roll collects them. **Documented, with an
enforced backstop**; the failure mode is reclaimable bytes, so this
plan is content with it without further argument.

#### The three directions as a table

| Direction | What would go wrong | What stops it | Enforced or documented |
|---|---|---|---|
| 1. Old reader, new gateway | old `ref_count` omits entries, deletes an entry-only member | the count is a sum inside sf-database, `D27` | **Enforced in code** (the call graph, plus `restrict_caller`) |
| 2a. New gateway, un-migrated schema | gateway queries a table that is not there | `verify_schema_versions()` strict `!=`, `mariadb.py:1652-1683` | **Enforced in code** (gateway refuses to start) |
| 2b. New sf-api, old gateway, one gateway | entry written where old code cannot see it | `CompleteBlobExtraction` answers `UNIMPLEMENTED`; register.yml starts the gateway before sf-api | **Enforced in code** (fails closed) |
| 2c. New sf-api, mixed gateway tier | one gateway commits the entry, another serves a count omitting it, reaper deletes the member | `serial: 1` tier roll; `upgrades.md` prose | **Documented only** |
| 3a. Old reaper, undecodable rows | `RelationshipType()` raises, reads return `[]` or INTERNAL | no new relationship type; separate tables | **Enforced by construction** |
| 3b. Old deleter, entry rows it does not clear | members pinned by a deleted container's entries | hard-delete backstop under `ObjectType.BLOB` | **Documented, enforced backstop** |

#### The judgement `D6` asks for, stated as one

**2c rests on documentation, and this plan is content to rely on it.
I would not be, were it not for the four facts below; the judgement is
contingent on all four, and if any of them is wrong the answer should
change rather than be defended.**

1. **The window needs two or more gateways.** A single-gateway cluster
   — the single-node example, and every CI cluster — has no exposure
   at all, by 2b. The deployments at risk are the ones with an
   operator who chose a multi-gateway database tier, which is also the
   population most likely to be following `upgrades.md`.
2. **The reaper's own grace period is a 300-second shield.** A member
   created by an extraction has a fresh `fetched_at`, and both reapers
   require `last_used or fetched_at` to be older than 300 seconds
   (`daemons/cluster/main.py:460-462`,
   `daemons/cluster/scheduled_tasks.py:654-657`). So loss needs the
   mixed tier to persist for more than five minutes *after* an
   extraction commits. The `serial: 1` roll of one more host can
   exceed that — a venv upgrade is not fast — so this narrows the
   window rather than closing it.
3. **The alternatives are worse, and I looked for a cheap one.** Three
   were considered and rejected:
   - *A capability predicate.* `ConditionalCapability`
     (`external_api/app.py:435-453`) evaluates its predicate on every
     root-page render, so it must be cheap, and the only cheap
     cluster-wide signal fails open in exactly the window it guards
     (direction 1 above). A per-gateway probe would fail closed but
     cannot run on every render, and `MARIADB_GATEWAY_HOSTS` is one
     round-robin channel rather than N addressable ones
     (`mariadb.py:874-886`), so it is new plumbing in
     `util/grpc_channel.py`. If 2c is ever judged unacceptable, this
     is the shape to build — in the extract handler's admission path,
     cached briefly, failing closed — and not a predicate on the root
     page.
   - *A version gate on `Node.installed_version`.* It is recorded and
     refreshed every fifteen seconds alongside `is_database_node`
     (`node.py:526`, `:534`, `:544-547`), so "every active database
     node reports at least release X" is expressible. It fails open
     where it matters most: `get_version()` returns `'unreleased
     development version'` for a source checkout
     (`util/general.py:72-84`), which is every development and CI
     cluster, so the gate would be untested exactly where it would
     first be exercised.
   - *An `object_references` row as a second lifetime anchor*, so that
     old code counts the member without knowing about entries. This is
     the one that looks like it solves 2c outright, and it does not.
     A new `RelationshipType` member is the hazard the separate table
     was chosen to avoid. Reusing `DEPENDS_ON` is positively unsafe:
     it is declared `Blob -> Blob, value is NULL`
     (`schema/relationship_types.py:70`) and
     `_depends_on_from_references()` returns the *first* such row as a
     scalar (`blob.py:328-334`), which `Blob.depends_on`
     (`blob.py:336-345`) and `external_view()`'s `depends_on` field
     (`blob.py:294`) publish as the single blob this blob is a
     copy-on-write child of. A container with four members would
     publish an arbitrary one of them as its backing file. So the
     anchor idea costs correctness in an existing field, which is
     worse than the window it closes.
4. **The failure is reachable only through a new endpoint a client
   must deliberately call.** Extraction is not a background pass. No
   existing workload begins extracting during an upgrade by itself, so
   the exposure is an import started by a human or a plugin inside a
   five-minute window of a tier roll. That is a real risk and a small
   one, and it is the kind of risk `upgrades.md` exists to tell an
   operator about.

**What being content costs, and what it buys instead.** Three
requirements, all of which are this plan's to carry:

- **A migration note in `upgrades.md`, written in the
  `cluster_operation_targets` v3 house style** (`:526-569`): both
  directions worked, the window named, and the instruction to roll the
  whole `sf-database` tier before any sf-api — including, for a
  multi-gateway tier, the sentence that paragraph does not have to
  say, that an extraction must not be issued until the tier roll is
  complete. Phase 2's work, not phase 4's, because it is the schema
  change that creates the window.
- **`D27`'s sum must raise rather than return a number it could not
  compute.** This is the first `D7` issue and it is a hard
  prerequisite rather than a neighbouring tidy-up: every argument
  above assumes a count of zero means zero. Phase 2 must not land the
  entries table while a failed count still reads as zero, because the
  mixed-gateway window then stops being the narrowest path to losing a
  member and becomes the widest.
- **The second `D7` issue's guard covers the container too**, per
  `0d`'s constraint: `D26`'s extraction operation targets both blobs,
  so a pending extraction is readable on the container as well as on
  the member.

**`0d` made this worse and the answer must say so.** `D24`'s mandatory
exact-range reuse means one member blob can be the member of several
entries, in several namespaces. Reuse is most valuable for exactly the
members that never become artifacts — an OVA's descriptor, manifest
and certificate, which the master plan's `OQ7` already names as the
silent-loss case — so it concentrates entry-only members rather than
diluting them, and a single deletion in the 2c window now costs every
namespace that reused that member, not one. It does not widen the
window; it raises the cost of entering it. That is an argument for the
`upgrades.md` note being explicit, and it is the strongest single
reason a reviewer might reject `D28` — if they do, the answer is the
admission-path gateway probe of point 3 above, not a wider grace
period.

#### What `blob-extract` is for

**`D29`, in full.** The token tells a client whether the server has
the endpoint, so that the OVA plugin can fall back to today's per-disk
upload without entries. It protects nothing. It is a plain string in
`API_CAPABILITIES` (`external_api/app.py:456`), pinned by
`tests/external_api/test_root.py`, and it is **not** a
`ConditionalCapability`.

The brief's question was whether the project's accepted
one-rolling-deploy staleness covers extraction, given that the premise
is defeatable. The answer is that it covers it, for a reason the
comment does not give, and the defeat does not reach it:

- `external_api/app.py:415-430` accepts a stale token because
  "the stale request fails safely: the enforce-mode validation layer
  refuses an undeclared body key with a 400 naming the parameter
  before any handler runs", and draws the consequence that "a token
  must only ever gate *new* parameters — one which changed the meaning
  of an already-accepted parameter would misfire across that window
  instead of being refused."
- That safety argument does have a dependency the comment leaves out.
  `API_VALIDATION_MODE` defaults to `enforce` but `warn` and `off` are
  the documented operator rollback (`config.py:339-356`), and under
  them an undeclared body key answers 500 rather than 400 — which is
  why `0c`'s `D21` put its structural rules in the handler as well as
  in the declaration, and why `external_api/auth.py:350-363` is its
  precedent for declaring and enforcing the same rule twice.
- It does not reach `blob-extract`, because `blob-extract` gates a
  *route*, not a parameter. A client that learned the token from a
  rolled worker and sends `POST /blobs/<uuid>/extract` to an un-rolled
  one is refused by Flask's router with a 404 before any Shaken Fist
  code runs, and no setting of `API_VALIDATION_MODE` changes that. So
  this token is in the safest class the comment describes: its
  backstop is routing rather than validation, and it is operator-proof
  where the general case is not. Phase 4 should say so where it adds
  the token, because the next person to add a *parameter* under a
  token does not get this property.

What the token must not be asked to do is close 2c. A client that
believes `blob-extract` means "extraction is safe here" is wrong in
exactly the window that matters, because the token is rendered by the
same sf-api that already has the endpoint. Making it a
`ConditionalCapability` would be worse than useless: the predicate
would have to be cheap enough for every root-page render, and the
cheap signals fail open, so the token would be advertised during the
window it was meant to guard. That is the trap `D6` names, and `D29`
is the decision not to walk into it.

**And a limit failing open is not a lifetime failing open.** `0d`'s
constraint is adopted as written: `D26`'s limits live in sf-api's
admission and in `D16`'s transaction, nothing in a reaper enforces
them, an old sf-api has no endpoint at all, and a new sf-api against
an old gateway fails hard on the missing RPC. So the limits add no
fourth upgrade direction — and where a limit failing open costs
storage, a lifetime failing open costs data, which is why all of the
care above is spent on the count and none on the caps.

#### What would falsify this answer

- **`D27`.** Finding a second place a reference count is computed, or
  a reaper that does its own arithmetic. There is none today —
  `restrict_caller` on `_direct_count_references_to`
  (`mariadb.py:9764-9767`) is what keeps it that way — and a new one
  would reopen direction 1 entirely.
- **`D28`'s contingency on a single gateway.** A deployment pattern in
  which a single-gateway cluster can nonetheless serve a new sf-api
  from an old gateway, which would remove the 2b argument and leave
  2c as the general case rather than the multi-gateway case.
- **`D28`'s contingency on the grace period.** A change making the
  reaper act sooner than 300 seconds after `fetched_at`, or an
  extraction path that leaves `fetched_at` unset, which would remove
  the shield that makes the window survivable.
- **`D28` as a whole.** An observed loss, in CI or in production, of a
  member whose only reference was an entry; or a measured tier-roll
  duration that routinely exceeds the grace period by enough that
  "five minutes" stops being the right description. Either one means
  building the admission-path gateway probe.
- **`D29`.** A client that cannot distinguish "the route is not there"
  from "the route refused me", which would be an argument for a token
  that carries more than route presence — though the fix for that is a
  clearer refusal, not a conditional token.

#### The `D7` issue drafts

Per `D30` these are posted by the management session, not by this
step. Each is copy-pasteable as it stands. They carry no plan phase or
decision citations, which is both a requirement of the repository's
`check-plan-citations` hook and the point: a reader who has never seen
either plan can act on them.

Both are now filed, and the drafts are kept as the record of what was
posted: issue 1 is
[#5181](https://github.com/shakenfist/shakenfist/issues/5181) and
issue 2 is
[#5182](https://github.com/shakenfist/shakenfist/issues/5182).

##### Issue 1 of 2 — title

```
A failed blob reference count reads as zero, so the reapers delete the blob
```

##### Issue 1 of 2 — body

```markdown
## What happens

`Blob.ref_count` is the only input to both blob reapers, and every
function behind it returns `0` when the read fails rather than
raising. A count of zero means "nothing uses this blob", so a database
error, a gRPC error or an unexpected exception anywhere in the count
path is read as an instruction to delete the blob and all of its
replicas.

## The code path

`Blob.ref_count` (`shakenfist/blob.py:453-465`) calls
`mariadb.count_references_to` (`shakenfist/mariadb.py:10914-10937`),
which branches on `_use_database_service()`. Four sites flatten a
failure to zero, and a fix needs all four:

* `shakenfist/mariadb.py:9805-9807` — `_direct_count_references_to`
  catches `OperationalError` and returns `0`. Its own docstring says
  "The count of references, or 0 on error".
* `shakenfist/mariadb.py:10475-10477` — `_grpc_count_references_to`
  catches `grpc.RpcError` and returns `0`.
* `shakenfist/daemons/database/main.py:1835-1838` — the
  `CountReferencesTo` servicer catches *every* exception and returns
  `CountReply(count=0)` with an OK gRPC status, so the caller cannot
  tell this from a genuine zero. This is the site that matters on
  every node without direct MariaDB access, and fixing only the two
  client-side arms leaves it in place.
* `shakenfist/daemons/database/main.py:1822-1823` — the same servicer
  returns `CountReply(count=0)` when the requested object type does
  not decode from its protobuf id.

Both consumers then delete on that number:

* `shakenfist/daemons/cluster/main.py:451-469` sets
  `Blob.STATE_DELETED` when `ref_count < 1` and
  `last_used or fetched_at` is more than 300 seconds old.
* `shakenfist/daemons/cluster/scheduled_tasks.py:647-663` does the
  same on `ref_count == 0` after the same 300 seconds.

There is also an inconsistency worth fixing in the same change:
`_grpc_count_references_to` catches only `grpc.RpcError`, while the
neighbouring `_grpc_get_references_from`
(`shakenfist/mariadb.py:10445-10447`) also catches
`exceptions.DatabaseCallFailed`.

## What breaks, and when

A blob whose references are all refreshed survives this today by
accident. The cluster pass refreshes `last_used` on artifact-backed
blobs on every pass, so the 300-second age test fails and the delete
does not happen even when the count is wrong.

A blob with no such refresher does not get that luck. One failed count
— a MariaDB restart, a gateway restart mid-pass, an `OperationalError`
from a lock wait, a transient `UNAVAILABLE` on the gRPC tier — is
enough, and the deletion is silent: the audit event the reaper writes
says "reference count is zero and unused for >300s", which is exactly
what it would say if the blob really were unreferenced. There is no
log line anywhere that distinguishes a blob deleted because it was
unused from one deleted because the database could not be read.

The exposure grows. Any future feature that keeps a blob alive by
something other than a refreshed reference — composite blobs holding
their chunks, containers holding their members — makes a successful
read the only thing standing between a transient database error and
permanent data loss.

## Why the current default is wrong, with the precedent for the fix

`get_active_blob_uuids()` (`shakenfist/mariadb.py:9270-9285`) is the
same class of bug, already fixed, the other way round, and its
docstring says why in terms:

> Raises exceptions.DatabaseUnavailable if the read failed, and never
> returns [] to mean "the read did not happen". The distinction is
> load bearing: the cleaner uses this list as a *complement* set and
> unlinks every blob file on disk that is not in it, so a read
> failure flattened to an empty list is an instruction to delete the
> node's entire blob store.

A reference count flattened to zero is the same instruction, one blob
at a time. That function is the precedent the fix should cite and
follow.

## Suggested fix

1. Give the count the same contract as `get_active_blob_uuids()`:
   raise `exceptions.DatabaseUnavailable` rather than returning a
   number, at all four sites. The servicer should set a gRPC error
   status rather than returning `CountReply(count=0)`, so that the
   failure survives the hop.
2. Make `Blob.ref_count`'s own docstring state the new contract, and
   remove "or 0 on error" from the three docstrings that promise it.
3. Teach both reapers to skip the blob and log, rather than delete,
   when the count cannot be read. A skipped pass costs one cycle; a
   wrong delete costs the data.
4. Audit the other callers of `count_references_to` for ones that
   tolerate a zero and would now see an exception.
5. Test it with a mocked count that raises, asserting the blob's state
   is unchanged — one test per reaper, since they are separate code
   paths with separate comparisons (`< 1` and `== 0`).
```

##### Issue 2 of 2 — title

```
The blob reapers delete a blob with a cluster operation pending against it
```

##### Issue 2 of 2 — body

```markdown
## What happens

Both blob reapers delete an unreferenced blob 300 seconds after
`last_used or fetched_at`, with no regard for whether an operation is
in flight against that blob. Any work that creates a blob and takes
longer than the grace period to attach a reference to it can have the
blob deleted out from under it, mid-write.

## The code path

* `shakenfist/daemons/cluster/main.py:451-469` walks the active blobs
  (`initial` and `created`) and sets `Blob.STATE_DELETED` when
  `ref_count < 1` and `last_used or fetched_at` is more than 300
  seconds old.
* `shakenfist/daemons/cluster/scheduled_tasks.py:647-663` does the
  same for `created` and `error` blobs on `ref_count == 0`, after the
  same 300 seconds.

Neither consults the blob's cluster operations.

One path is already protected, by hand. `http_fetch()` calls
`record_usage()` on every progress tick so that `last_used` keeps
moving while data flows (`shakenfist/blob.py:1331-1339`), which is the
fix for issue 4000, and the reaper's own comment says so:

> For fetches which outlive that grace period, http_fetch()
> refreshes last_used as a heartbeat while data is flowing
> (issue 4000), so reaching here with a stale last_used means the
> fetcher is dead or stalled, not merely slow.

That protects one caller. It does not protect a blob whose operation
has been enqueued but has not started — queue latency alone can exceed
300 seconds under load, and nothing is ticking in that window — and it
obliges every future long-running blob writer to remember to
heartbeat, with silent data loss as the cost of forgetting.

## What breaks, and when

A multi-gigabyte copy, or any blob-producing operation that waits in
the queue, is deleted at 300 seconds and the producing task then fails
against a blob that no longer exists. The failure is confusing rather
than obvious, because the delete is attributed to the reaper and the
failure to the task, in different daemons and different log streams.

## Suggested fix

The requirement is a guard, not a wider window: a blob that is the
target of a pending, non-observational cluster operation must not be
reaped, however long the operation takes. A longer grace period only
moves the cliff and makes the remaining failures rarer and harder to
diagnose.

The primitive already exists. `has_pending_cluster_operation()`
(`shakenfist/baseobject.py:1168-1179`) is on every
`DatabaseBackedObject` and runs
`mariadb.has_pending_cluster_operation_target()`
(`shakenfist/mariadb.py:6874`), one indexed query over
`cluster_operation_targets`, whose trailing `observational` column
exists so that the filtered readers are served by the index. Its
docstring records that it replaced the racy
`last_cluster_operation` pattern, which a later terminal operation
against the same object could mask.

So:

1. In both reapers, skip a blob for which
   `has_pending_cluster_operation()` is true, before testing the
   reference count. The check is one query per candidate blob, on the
   same pass that already reads the blob's state and reference count.
2. Apply it to the *container* of a long-running copy as well as to
   its product, where an operation declares more than one blob target
   — the targets are per object, so both are covered by the same
   check.
3. Keep `http_fetch()`'s heartbeat. It becomes belt and braces rather
   than the protection, and it is also what distinguishes a live copy
   from a stalled one for diagnosis.
4. Note one classification caveat before relying on the check.
   `verify_size_and_checksum` is deliberately classified as
   observational (`shakenfist/schema/operations/node_blob_op.py:43-51`)
   and the pending-operation check ignores observational rows, so a
   blob whose only pending operation is a checksum verification is
   still reapable. That is the right answer — the operation only
   measures a replica — but that comment asks in terms to be revisited
   if a blob gate is ever built on `has_pending_cluster_operation`,
   and this is that gate.
5. Test it with a blob carrying a pending non-observational operation
   and a stale `last_used`, asserting the state is unchanged; and a
   second with an observational operation only, asserting it is still
   reaped.
```

#### Constraints this answer puts on later steps

Noted as constraints, not answered:

- **`0f` (master plan, sketch point 7).** This step deliberately did
  **not** amend it, because `0f` owns every master-plan edit and will
  have the real issue numbers. What `0f` must write there: replace
  "phase 0 records the number" with the two numbers; keep the
  sentence that the fixes land outside both plans; and add that the
  first fix is a *prerequisite* of phase 2 rather than a neighbour of
  it, per `D28`.
- **`0f` (master plan, sketch point 8).** `D29` narrows it. The token
  is a client fallback only, is a plain string rather than a
  `ConditionalCapability`, and the sketch should not leave a reader
  thinking it gates safety.
- **`0f` (master plan, `OQ7`).** Both of its offered answers are
  declined — an upgrade gate, because no mechanism exists that does
  not fail open, and an `expires_at`/`last_used` refresh, because the
  only thing that could write it is the daemon that may still be old.
  The answer is the layer, plus a named residual.
- **`0f` (Execution decomposition).** Phase 2 gains three items: the
  entry and chunk terms in `_direct_count_references_to`;
  `BLOB_ENTRIES_VERSION` and `BLOB_CHUNKS_VERSION` in
  `EXPECTED_SCHEMA_VERSIONS`, which is what makes `D28`'s 2a
  enforced; and the `upgrades.md` migration note of `D28`, written in
  the `cluster_operation_targets` v3 style. Phase 4 gains the
  `blob-extract` token as a plain string with the `D29` comment
  explaining why routing rather than validation is its backstop.
- **`0f` (success criteria).** The master plan's rolling-upgrade
  criterion should name what is enforced and what is not, rather than
  implying the whole of `OQ7` is closed in code. `D28`'s table is the
  shape to copy.
- **Phase 2's ordering.** Phase 2 must not land the entries table
  while a failed count still reads as zero. If the first `D7` issue
  is not fixed by then, phase 2's first commit is that fix.
- **Numbering.** This step produced `D27`, `D28`, `D29` and `D30`.
  `0f` makes no new decisions; the next phase starts at `D31`.

## Cross-check and handover

`0f`'s own output. It makes no decisions; `D31` is the next number
either plan may use.

### The cross-check

| Check | Result |
|---|---|
| `OQ1` to `OQ11` each answered or deferred exactly once | Yes, one `###` heading each |
| `D10` to `D30` each defined exactly once | Yes; later bold mentions are falsifier entries |
| `0c`'s name rules against `0a`'s column | Agree: 512 characters, one constant, `/` meaningless to the key |
| `0d`'s mandatory reuse against `0b`'s lifecycle | Agree in externals; one gap in where the lookup runs (below) |
| `0e`'s count location against `0a`'s tables | Agree: `0a`'s constraint adopted verbatim as `D27` |
| Answers against the master plan's non-goals | No answer serves a non-goal; two narrow one, knowingly |
| Answers against the roadmap's phase 2 | Consistent; `blob_chunks` is written into its own section |
| Citations resolve | 445 checked, one expected miss into `client-python` |

Two narrowings of a non-goal, recorded because "must not preclude" is
weaker than "must serve" and the difference is where a reader is most
likely to think a decision overreached. `D11`'s 512-character name
cannot hold a 1,024-byte S3 key, and `D21`'s rules 5 to 7 refuse a
leading `/` and a `..` segment, which S3 permits. Both are consistent
with the master plan's non-goal, because `0a` routes a bucket design to
its own `(bucket, version, key)` table rather than to `blob_entries`.
Neither precludes mutable containers; both mean they will not be served
from this table.

### What `0f` amended

In `PLAN-blob-containers.md`: the status banner; the survey's
failed-count bullet and its chunk-list bullet; sketch points 1 to 8,
each now marked confirmed, narrowed or overturned, with points 1, 3, 5,
7 and 8 substantially rewritten; an answer under every one of the eleven
open questions, including the two whose *framing* was wrong (`OQ7`'s
account of an old daemon counting references, and `OQ9`'s assumption
that only a checksum lookup could find an earlier container) and the one
whose premise was wrong (`OQ5`'s paging and its "existing visibility
rules"); the Execution decomposition, where phase 1 now dissolves into
phase 2 and phases 2 to 5 carry the work the answers hand them; three
success criteria; and the bug list, with #5181 and #5182 substituted
wherever the plan previously said "phase 0 records the number".

In `blob-storage-roadmap.md`: phase 2's `Status` and `Prerequisites`;
its *Chunk Storage* section, which now leads with the decided
`blob_chunks` table and keeps the `object_references` sketch as the
argument against itself; the by-hash deduplication note under *How
Deduplication Works*; the ownership-model paragraph's exposure, now
#5181; the "Why Store Chunks in object_references?" decision, marked
superseded; the ownership open question, which the table-shape decision
deliberately did not answer; and the *Future work* entries, one of which
is now a pointer to #5181 and one of which is new for #5182.

In `docs/plans/index.md`: the roadmap's row, `Blocked` to `In progress`
with a description that says what was decided rather than what is
outstanding, and the containers row's description. Both keep their
`Phases` arithmetic: the roadmap is hand-counted at 1 of 4 and its phase
count did not change, and this plan's table is a placeholder, so it
publishes none.

### What the eleven answers do not settle

For `D31` onwards, in the phase that needs them:

1. **Where the exact-range reuse lookup runs.** `D24` places it inside
   `D16`'s post-copy transaction and simultaneously requires that a
   reuse copies nothing and answers with a `created` member. Phase 2
   settles it; `D26`'s pattern of a cheap admission check plus an
   authoritative check under the container's lock is the obvious
   candidate and is not chosen here.
2. **What removes a namespace's entries when the namespace is
   deleted.** Sketch point 6 requires it and no decision covers the
   path. `D10`'s conventions list registers the entries removal under
   `ObjectType.BLOB` only, so namespace deletion has no hook today.
3. **The `stage` token string for `D26`'s 403**, and the three config
   values' final names. The numbers are decided; the published
   vocabulary is not.
4. **Whether `NodeBlobOp` gains static fields or extraction gets its
   own operation type.** `D13` names the choice and leaves it to phase
   3 deliberately.
5. **Everything about the chunk list except its key.** `D10` decided
   `(blob_uuid, offset)` and nothing else: the blob `type`
   discriminator, chunk sizing, whether `length` is stored or derived,
   and whether a duplicate-detection pass requires inter-node agreement
   are all the roadmap's phase 2.
6. **Whether a blob needs an owner.** The roadmap expected that answer
   to come with the table shape. It did not have to, because neither
   table needs one, so the question is now standalone and is recorded
   in the roadmap rather than here.
7. **One number another plan has to agree to.** `D18`'s 1 MiB name
   budget is the floor these replies are compatible with; the bounded
   gRPC replies plan's phase 5 has to check its own cap against it.
