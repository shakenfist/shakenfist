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
- **Steps `0c` to `0f` have not started.**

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
  `pending_cluster_operation_dependencies()` (`baseobject.py:1197-1215`)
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
