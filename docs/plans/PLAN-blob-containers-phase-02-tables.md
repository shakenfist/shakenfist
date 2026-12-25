# Blob containers phase 2: the entries and chunks tables

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly and ground your answers in what
the code actually does today. Do not speculate when you could read instead.
Flag uncertainty explicitly.

This is phase 2 of `PLAN-blob-containers.md`. Read that master plan's
Execution item 2 first, then phase 0's `D10`, `D11`, `D12`, `D16`, `D17`,
`D18`, `D19`, `D24`, `D26`, `D27` and `D28`
(`PLAN-blob-containers-phase-00-decisions.md`), and that file's *What the
eleven answers do not settle* section, whose items 1 and 2 this phase
answers.

**Decision numbers continue phase 0's sequence.** Phase 0 produced `D10` to
`D30` and records that the next number is `D31`, so a bare `D`*n* below is
a decision of this plan where *n* is 31 or more, and of phase 0 where it is
30 or less. There is no per-phase renumbering and no collision.

Citations below are into `develop` at `1ed86a3fde` unless stated otherwise.
Phase 0's own citations have drifted by hundreds of lines and `F7` to `F10`
record the current positions of the ones this phase needs.

## Planning effort

High, as the master plan's *Agent guidance* specifies for schema design,
and the review effort is high too. This phase adds two tables, a term to
the reference count that decides whether a blob is deleted, and a composed
transaction that must be correct under concurrency. Each has a silent
failure mode: a migration that creates a table on a fresh database and not
on an upgraded one; a count term that reads as zero and so licenses a
delete, which is the whole of #5181; and a budget guard that is exact only
while it is taken under the right lock. None of those fails a test that
does not exist to catch it, which is why the `DoD` below is mostly
arithmetic identities and mutations rather than feature checks.

## Scope

In:

- `blob_entries`, hand-built per `D11` with `D12`'s collation, and
  `blob_chunks`, builder-made per `D10`. Both at schema version 1, both
  created rather than migrated.
- The full registration surface both tables need, which is larger than
  the master plan's section says: `EXPECTED_SCHEMA_VERSIONS`,
  `EXPECTED_TABLE_NAMES`, `register_all_tables()`, the recorded schema
  fingerprints, and an `_ensure_*_schema()` apiece (`F2`).
- The entry and chunk terms in `_direct_count_references_to`, which `D27`
  makes the only place the sum may be computed, raising rather than
  returning zero (`D38`).
- Both paged listing accessors of `D17`, with `D18`'s byte budget (`D34`).
- The `CompleteBlobExtraction` RPC of `D16`, with `D26`'s guard inside the
  same transaction, in the corrected arithmetic of `D31` and with the
  single commit path of `D32`.
- The two config values that guard needs, moved here from phase 4 (`D35`).
- Deletion: the container-delete hook, two `HARD_DELETE_BATCH_FUNCTIONS`
  entries with everything that implies (`F3`), and the namespace-delete
  path phase 0 left unowned (`D36`).
- The `upgrades.md` migration note `D28` owes, tied into the general
  *Upgrade sf-database before the rest of the tier* section that landed
  after phase 0 (`F10`).

Out:

- **Every REST route, the `blob-extract` capability, and client-python.**
  Phase 4. Nothing an API caller can reach writes an entry in this phase;
  `CompleteBlobExtraction` is reachable from sf-database's RPC and from
  tests.
- **The extraction cluster operation itself**, `Blob.from_range()`, the
  single-pass hashing of `D14` and the `last_used` heartbeat of `D15`.
  Phase 3. This phase writes the RPC the operation will call and exercises
  it from tests.
- **Writing any `blob_chunks` row.** The table, its index and its count
  term land here (`D37`); what fills it is the blob storage roadmap's
  phase 2.
- **`external_view()`'s `references_to` and `references_from`.** They will
  not show entries after this phase. `D39` says why that is deliberate.
- **The 429 and the outstanding-operation cap** of `D26`, and its third
  config value. Phase 4, with the endpoint that returns the status
  (`D35`).
- **Rate limiting** (`D26`, deferred) and **a completeness marker**
  (`D23`, deferred). Both are now Future work entries on the master plan,
  added by this phase's close-out commit.

## What the survey found

The phase 2 section's named code sites all exist and are spelled as it
spells them, and **none of its scope has shipped**: a repository-wide grep
for `blob_entries`, `blob_chunks`, `BlobEntry`, `BlobChunk`,
`CompleteBlobExtraction`, `BLOB_EXTRACT` and `blob-extract` hits only the
plan files. So the survey's useful output is not a list of things that
moved; it is four gaps and two outright contradictions, the latter inside
phase 0's own decisions rather than in the master plan's summary of them.

**`F1`. #5181 and #5182 are both fixed, so phase 2 has no prerequisite
commit.** The master plan said "if #5181 has not landed by then, phase 2's
first commit is that fix". It landed: PR #5189, merge `b3be88cde3`,
`_direct_count_references_to` now raises `DatabaseUnavailable`
(`mariadb.py:9807-9867`) and the servicer answers UNAVAILABLE or INTERNAL
(`daemons/database/main.py:1917-1968`), with both reapers skipping the blob
(`daemons/cluster/main.py:502-517`,
`daemons/cluster/scheduled_tasks.py:835-840`). #5182 landed as PR #5188
(`5cb00491b1`), so `D15`'s queue-latency window is closed too
(`daemons/cluster/main.py:552`, `scheduled_tasks.py:706-733`). What phase 2
inherits is the *obligation* rather than the fix, which is `D38`. Five
places still described #5181 as outstanding; this phase's close-out commit
corrected all five at source.

**`F2`. Registering a table takes four things the section does not
mention.** The section names `EXPECTED_SCHEMA_VERSIONS` and
`EXPECTED_TABLE_NAMES`. A new table also needs a line in
`register_all_tables()` (`mariadb.py:5055-5122`), a re-recorded
`tests/schema/schema_fingerprints.json`, an `_ensure_<name>_schema()` wired
into `ensure_schema()` (`mariadb.py:4955`, calls at `:4985-5036`), and a
getter named exactly `_get_<table_name>_table()` because the fingerprint
test reaches it with `getattr` (`tests/schema/test_schema_fingerprints.py:67-78`).
Phase 0 mentions only the "metadata prewarm". A table that misses the
fingerprint recording fails a test; one that misses `register_all_tables()`
fails `tests/test_mariadb_schema_concurrency.py:291-300`. Neither is
subtle, but both are easy to leave until a confusing failure finds them.

**`F3`. A `HARD_DELETE_BATCH_FUNCTIONS` entry is five edits, not one.**
The dict is `mariadb_hard_delete.py:351-441` and the `ObjectType.BLOB`
tuple is `:394-401`. Each name added to it needs a public `mariadb.<name>`
with its own direct, gRPC and servicer layers, because the per-call
fallback calls it by name (`:683-699`); a `HARD_DELETE_STATEMENTS[name]`
entry, typically `_delete_where_uuid_in(getter, column)` (`:118-125`); and
a literal copy in `tests/hard_delete_expected.py:84-91`. The tests that
enforce this are `tests/test_mariadb_hard_delete_objects.py:61-72`,
`tests/test_hard_delete_batch_parity.py` from about `:255`, and
`tests/hard_delete_cases.py`, which seeds rows per delete name.
`mariadb_hard_delete.py` is also a separate module from `mariadb.py`, which
the section's phrasing does not suggest.

**`F4`. `D26`'s guard contradicts itself, and the master plan repeats the
wrong half.** The decision's reasoning says the sum is "over the distinct
`member_blob_uuid` values in the pair's entries — distinct, so that the
thing reuse was adopted to make free is not then charged for twice"
(phase 0, about `:2722`). Its enforcement paragraph then prescribes "a
single `SELECT COALESCE(SUM(length), 0), COUNT(*)` over a left prefix of
`0a`'s primary key" (phase 0 `:2744-2748`), and the master plan's section
repeats it as "`D26`'s `SUM`/`COUNT` guard". A plain `SUM(length)` over
entry rows charges a reused member once per name, which is exactly the
double-charging the first passage forbids. `D31` resolves it.

**`F5`. `D16`'s transaction cannot insert a reused entry as written.**
Step 1 is `UPDATE object_states SET state_value='created' ... WHERE
object_uuid=:member AND state_value='initial'`, and phase 0 says "nought
rows matched means the member is no longer `initial` ... so the transaction
aborts and nothing is inserted" (phase 0 `:1596-1607`). Under `D24` a reuse
adds an entry for a member that is already `created`, so that guard matches
no row and **every reuse aborts**. Phase 0's gap list item 1 (about
`:3683`) hands "where the reuse lookup runs" to this phase; the master
plan's phase 2 section does not mention reuse at all. `D32` and `D33`
resolve it.

**`F6`. Two more gaps phase 0 left and the section does not carry.**
Phase 0's gap item 2 (about `:3690`) records that nothing removes a
namespace's entries when the namespace is deleted, although sketch point 6
requires it; namespace is not batch-hard-deleted, and its paths are the API
delete (`external_api/auth.py:468-547`) and `Namespace.hard_delete()`
(`namespace.py:389`). Neither `D19`'s index nor the primary key leads with
`namespace`, so a delete by namespace scans. `D36` decides both halves.
Separately, the section says "the paged `_direct_` accessor", singular,
where `D17` defines two listings with two different cursors; `D34` decides
that both land here.

**`F7`. The section's ordering dependency on phase 4.** `D26`'s guard
needs `BLOB_EXTRACT_BYTES_MULTIPLE` and `BLOB_EXTRACT_MAX_ENTRIES`, and the
master plan assigns "the three config values of `D26`" to phase 4. Neither
exists in `config.py`. The guard also needs the container's `size`, which
lives in `blob_attributes` and not in `blobs` (`blob.py:362`,
`schema/blob_attributes.py:84-109`); phase 0's `blob.py:349` is stale.
`D35` moves two of the three values here.

**`F8`. Line numbers that have drifted since phase 0, for the sites this
phase touches.**

| Cited by phase 0 as | Now |
|---|---|
| `_direct_count_references_to` `mariadb.py:9768` | `:9807-9867` |
| `CountReferencesTo` servicer `daemons/database/main.py:1813` | `:1917-1968` |
| `count_references_to` `mariadb.py:10914` | `:10906` |
| `Blob.ref_count` `blob.py:453-465` | `:483-500` |
| `Blob._state_update` / `_remove_references_held` `blob.py:683-712` | `:719-741` / `:743-748` |
| container `size` `blob.py:349` | `:362` |
| keyset paging `mariadb.py:5247` / `:5842` | `_direct_get_objects_by_state_page` `:5335` / `get_objects_by_state_page` `:5898` |
| `cluster_operation_targets` v3 note `upgrades.md:526-569` | `:562-605` |

**`F9`. The three-layer pattern, with the two exemplars this phase should
copy.** It is `_direct_` / `_grpc_` / public in `mariadb.py`, plus a proto
RPC and a servicer method, and the house procedure is the repository's own
`.claude/skills/add-grpc-service/SKILL.md`.

| Layer | `GetAllArtifactIndexes` (a list read) | `CountReferencesTo` |
|---|---|---|
| proto (`protos/database.proto`) | `:208`, messages `:1818-1824` | `:112`, `:1230-1238` |
| servicer (`daemons/database/main.py`) | `:5660-5680` | `:1917` |
| direct (`mariadb.py`) | `:17667` | `:9807` |
| gRPC client (`mariadb.py`) | `:17953` | `:10471` |
| public (`mariadb.py`) | `:18223` | `:10906` |

Counter names are registered at about `daemons/database/main.py:7260-7270`,
which is the registration that is easiest to miss. The precedent for a
composed transaction with no Python fallback composition is
`AdmitInstancePlacement` (`protos/database.proto:424`, and the comment at
`mariadb.py:29387-29388`), which is what `D16` is asking for.

**`F10`. The `cluster_operation_targets` v3 note has a new neighbour.**
It is `docs/operator_guide/upgrades.md:562-605`, under *Known migration
notes* (`:534`), and its structure is: what the migration changes; run
`ensure-mariadb-schema` before rolling and which daemon checks versions;
online cost and re-run safety; mixed-version behaviour in both directions,
ending "so roll the `sf-database` gateways first"; and the removed-RPC
consequence. Since phase 0, commit `4e4c21026e` added a general section,
*Upgrade sf-database before the rest of the tier* (`:111-145`), which names
v3 as an instance of the rule. `D28`'s note should tie into it rather than
restate it. It does not cover the gateway-to-gateway window, which is what
`D28` is actually about.

**`F11`. Source-size ratchets will block this phase if it is not
expected.** `.pre-commit-config.yaml:224-255` ratchets file sizes against
`tools/source-size-baseline`, which lists `mariadb.py` (35430),
`daemons/database/main.py` (7734), `blob.py` (1664) and
`tests/mock_mariadb.py` — every file this phase grows. The baseline needs a
hand edit with a justification in the pull request;
`tools/comment-block-baseline` constrains long comment blocks and has a
`mariadb.py` entry too.

Everything else the section claims is confirmed: `_check_table_limits()`
(`schema/sqlalchemy.py:533-582`, `MAX_INDEX_KEY_BYTES` at `:328`, called
only from the builder at `:720` and by no hand-built table today),
`EXPECTED_SCHEMA_VERSIONS` (`mariadb.py:729-779`, checked strictly by
`verify_schema_versions()` at `:1668-1705`), `EXPECTED_TABLE_NAMES`
(`tests/test_mariadb_schema_concurrency.py:154-203`), the hand-built versus
builder-made distinction and its exemplars (`_get_federation_replay_table`
`mariadb.py:2847` with its collation at about `:2910`;
`_get_blob_hashes_table` `:3974-3998` for the builder-made form), and both
of `D19`'s and `D24`'s indexes as costed.

## Decisions

**`D31`. The two halves of `D26`'s guard count different things: the byte
budget sums over distinct members, the entry cap counts rows.** This
resolves `F4`, and the resolution is that the single-statement formulation
is what collapsed two different questions into one. The budget exists to
bound *stored bytes*, so a member reused under five names must be charged
once; the cap exists to bound *rows*, and phase 0 says so in as many words
— "a million names over one reused member is a million rows for the price
of one copy. The entry cap exists because of reuse, not beside it." A
single `SUM(length)` over entry rows cannot be both.

So the guard is one statement with two scalar subqueries:

```sql
SELECT
  (SELECT COALESCE(SUM(d.length), 0)
     FROM (SELECT DISTINCT member_blob_uuid, length
             FROM blob_entries
            WHERE container_blob_uuid = :container
              AND namespace = :namespace) AS d),
  (SELECT COUNT(*)
     FROM blob_entries
    WHERE container_blob_uuid = :container
      AND namespace = :namespace)
```

**Amended during step 2d: there is a third subquery, and without it the
budget still double-charges.** The two above measure the rows already in the
table, which are the state *before* the insert, so charging the new row as
`bytes_used + length` re-charges a member that is already in the sum -- the
same double-charge in a new place. With a multiple of 1 it refuses the second
of five names, which is exactly the case `D24` adopted reuse to make free. So
a third subquery counts this pair's existing rows for *this member*, and the
new row is charged `0 if that count else length`. The entry cap still adds 1
per row, because the cap counts names. This was a defect in this decision
rather than in phase 0's, and step 2d's
`test_a_member_under_five_names_costs_bytes_once` is what holds it.

Both subqueries read the same left prefix of the primary key, so phase 0's
exactness argument is untouched: the statement is taken after the
container's state row is locked, every entry commit for one container
serialises behind that lock, and no concurrent pair can both pass. The
`DISTINCT` is over `(member_blob_uuid, length)` rather than the uuid alone
so that it is a valid projection; under `D24` reuse is exact-range, so a
member has one length and the pair collapses to one row per member anyway.
`COALESCE` because `SUM` over no rows is `NULL`, which is the trap phase 0
flags elsewhere and this statement inherits.

**`D32`. The commit transaction's first statement guards on
`state_value IN ('initial', 'created')` and writes `update_time`, so one
code path serves a fresh member and a reused one.** This resolves `F5`.
`D16`'s step 1 exists to do three things at once: satisfy the ER_CHECKREAD
invariant by opening with a write, validate the `initial` → `created`
transition in SQL, and prove the member has not been reaped. Widening the
guard keeps all three. For a fresh member it is exactly the transition
`D16` specifies. For a reused member it matches a row whose value is
already `created` and changes nothing but the timestamp, and the abort
condition becomes "the member is neither `initial` nor `created`", which is
precisely "reaped, errored, or deleted" — the condition step 1 was written
to catch.

Two alternatives were rejected, and the second is the one worth recording:

- *Branch the transaction on whether this is a reuse.* Two first
  statements means two orderings to argue about under ER_CHECKREAD, and
  the branch is taken on a value read outside the transaction, so it can
  be wrong by the time it is used. One statement whose guard covers both
  cases cannot be wrong about which case it is in.
- *Open with a guarded `UPDATE` on the **container's** state row instead,
  collapsing `D16`'s steps 1 and 2.* This is the tidier shape and it is
  wrong, because `object_states.update_time` is read as an *age* by at
  least five sites: `baseobject.py:1410`
  (`(time.time() - o.state.update_time) > delay`),
  `daemons/cluster/scheduled_tasks.py:810`, the hard-delete sweep's
  `update_time < updated_before` filter (`mariadb_hard_delete.py:503`,
  `mariadb.py:5313`) and `daemons/cluster/main.py:313`. Bumping the
  container's state row on every entry commit would reset the
  container's apparent age under the reapers — an entry write silently
  extending a container's life is a worse bug than the one it tidies.
  `D16`'s step 2 therefore stays a `SELECT ... FOR UPDATE` on the
  container, as written.

Writing `update_time` rather than nothing is deliberate: a self-assignment
that changes no value is reported as zero *changed* rows by some MariaDB
driver configurations and one *matched* row by others, and the code's abort
test reads a row count. Making the statement a real change removes the
question. The cost is that the **member's** state row ages from its last
entry write, which is aligned with `D15`'s intent that a member's recency
reflect use rather than against it. Step 2d must still assert which of
matched-or-changed this connection reports, rather than assuming it.

**`D33`. The reuse lookup runs twice: advisory at admission, authoritative
inside the transaction.** This is `D26`'s own two-site pattern, and for the
same reason. At admission the lookup is a cheap `SELECT` that lets an
honest client learn it will get the existing member without paying for a
copy, and it may be stale. Inside the transaction, after the container's
state row is locked, the lookup is repeated and *that* answer is the one
acted on. A reuse decided only at admission would race a concurrent commit
of the same range and produce two copies; one decided only inside the
transaction would make every caller pay for a copy before learning it was
not needed.

**`D34`. Both listing accessors land in this phase.** `D17` defines
`entries` (cursor `after_name`) and `contained_by` (cursor
`after_container_blob_uuid`); the master plan's section says "the paged
`_direct_` accessor", singular (`F6`). Both, because `D19`'s secondary
index `(member_blob_uuid, namespace, container_blob_uuid)` exists *only* to
serve the second one, and an index whose only reader arrives two phases
later is an index nothing has ever shown to be used. Building both here
means the index is exercised by the same phase that creates it. The paging
precedent to mirror is `_direct_get_objects_by_state_page`
(`mariadb.py:5335`) and `get_objects_by_state_page` (`:5898`), and `D18`'s
1 MiB byte budget belongs in the `_direct_` function, where it can be
enforced against rows actually read.

**`D35`. `BLOB_EXTRACT_BYTES_MULTIPLE` and `BLOB_EXTRACT_MAX_ENTRIES` move
from phase 4 into this phase; the outstanding-operation cap and its 429
stay in phase 4.** This resolves `F7`. A guard cannot land without the
values it reads, and the guard is this phase's. The third value bounds
concurrent operations rather than stored rows, is enforced at admission
rather than at commit, and is returned to a caller as a 429 by an endpoint
that does not exist yet, so it has nothing to attach to until phase 4. Both
values follow `AUTH_RATE_LIMIT_PER_MINUTE`'s convention that `0` disables
(`config.py:685-691`), which phase 0's `D26` already cites.

**`D36`. Deleting a namespace deletes its entries, in this phase, and
`blob_entries` gets a third index on `(namespace)` to make that possible.**
This resolves the first half of `F6`. Sketch point 6 requires it and phase 0
left it unowned, and this is the phase that creates the table, so leaving
it would ship a table with a known leak. The hook is `Namespace.hard_delete()`
(`namespace.py:389`).

**Corrected during step 2e: the API delete does not reach that method
directly.** `external_api/auth.py` ends at
`namespace_from_db.state = dbo.STATE_DELETED` (`:547`), and the hard delete
arrives later from the deleted-object sweep
(`daemons/cluster/scheduled_tasks.py:1931`), because a namespace is not
batch-hard-deleted. The conclusion this decision drew is unaffected -- one
hook, no API change -- but the removal is *deferred* rather than immediate,
so a deleted namespace's entries, and the members they keep alive, survive
until the sweep runs. That is the conservative direction and no data is
lost, but it is a fact the operator documentation should state.

The index is the part worth arguing about. Neither the primary key nor
`D19`'s index leads with `namespace`, so a delete by namespace is a table
scan. A scan is defensible today — entries are single digits per container
— and indefensible later, because the master plan's own motivation points
at a bucket-scale consumer eventually landing on this table, and a full
scan inside a namespace-delete transaction is the kind of landmine that
only goes off on the largest deployment. `(namespace)` alone costs 252 of
`MAX_INDEX_KEY_BYTES`' 3,072, the table's write volume is low, and a
namespace delete is the only access path that leads with the column. The
cost accepted is a third secondary index on an append-only table.

**`D37`. `blob_chunks`, its `chunk_blob_uuid` index and its count term land
here, although this plan never writes a chunk row.** The master plan's
section lists `D24`'s and `D19`'s indexes and omits the `chunk_blob_uuid`
secondary index that `D10` specifies (phase 0, about `:1144-1147`). It is
needed by this phase, not by the roadmap: `D27` puts the chunk term in
`_direct_count_references_to`, and that term is a lookup by
`chunk_blob_uuid`. A count term served by a table scan on the hot path of
every blob deletion decision is not acceptable, so the index is not
optional and not deferrable.

**`D38`. Both new count terms raise rather than returning zero, and
`exclude_relationships` does not apply to them.** This is #5181's contract,
inherited rather than re-litigated (`F1`):
`_direct_count_references_to` now raises `DatabaseUnavailable`
(`mariadb.py:9807-9867`) and the servicer maps it
(`daemons/database/main.py:1917-1968`), so a new query inside that function
that swallows an error and contributes zero would reopen the exact defect
#5181 closed, at a third and fourth site. The function is generic over
target type, so both terms are conditional on
`target_type == ObjectType.BLOB`. `exclude_relationships` filters
`object_references` rows by their relationship value and has no meaning for
an entry or a chunk; it must not silently exclude either.
`Blob.ref_count` excludes `BLOB_LOCATION` through that parameter
(`blob.py:483-500`), and that exclusion must keep applying to the
`object_references` term alone.

**`D39`. `external_view()` does not learn about entries in this phase.**
After this phase a blob's `references_to` and `references_from` will not
mention its entries, so the published view and the count that decides
deletion will disagree. That is deliberate and it is phase 4's to fix:
`external_view()` is API surface, changing its shape is a published
contract change, and this phase deliberately ships no API change at all so
that the schema can land and be migrated ahead of anything a client can
see — which is the whole of `D28`'s rolling-upgrade argument. The
disagreement is recorded here so the next reader does not file it as a bug,
and it is a `DoD` item for phase 4 rather than a Future work entry.

## Step plan

Every step runs in this phase's worktree,
`../shakenfist-wt-bc-p02`, and they run **strictly in sequence**. Two
reasons, both learned in this repository: `pre-commit`'s stash is
repository-wide, so two agents in one worktree silently revert each other,
and a mutation run that overlaps a check leaves a killed mutant in place
with its own test gone quiet. One step at a time, one `tox`/`pre-commit`
at a time.

Step 2a may not be reordered: every later step reads the tables it creates.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | **The two tables and their whole registration surface.** Read `D10`, `D11`, `D12` and `D37` in phase 0, and `F2` and `F11` above. Two models in `shakenfist/schema/`: `blob_chunk.py` with a `BlobChunk` model that is the table source for `pydantic_to_sqlalchemy_table()`, and `blob_entry.py` with a `BlobEntry` model that is a **DTO only**, as `ArtifactIndexData` is (`schema/artifact_index.py:22`), because its table is hand-built. `blob_entries` is keyed `(container_blob_uuid CHAR(32) via uuid_column_type(), namespace VARCHAR(63), name VARCHAR(512))` with `member_blob_uuid`, `offset`, `length` and `created_at` outside the key; `name` is declared `utf8mb4_nopad_bin` and `namespace` declares **no** collation so it inherits the database default — read `D12` for why those differ, it is not an oversight. Take 63 from `NAMESPACE_NAME_MAX_LENGTH` (`constants.py:30`), not from `schema/namespace_data.py:48`, which disagrees with it. `blob_chunks` is keyed `(blob_uuid, offset)` with `length` and `chunk_blob_uuid` outside the key, plus a secondary index on `chunk_blob_uuid` (`D37` — not optional). Entries also get `D19`'s `(member_blob_uuid, namespace, container_blob_uuid)`, `D24`'s `(container_blob_uuid, offset, length)` and `D36`'s `(namespace)`. Getters `_get_blob_entries_table()` and `_get_blob_chunks_table()` named exactly so, double-checked under `TABLE_CREATION_LOCK`: copy `_get_federation_replay_table()` (`mariadb.py:2847`, collation at about `:2910`) for the hand-built form and `_get_blob_hashes_table()` (`:3974-3998`) for the builder-made one. **`_get_blob_entries_table()` must call `_check_table_limits()` on its own columns** (`schema/sqlalchemy.py:533-582`) — it is the only hand-built table in the tree that does, so there is no exemplar; pass the primary key as `('PRIMARY', (...))` in `indexes`, which the builder's call at `:720` shows is required, and assert the total is 2,428 of 3,072. Builder-made compound indexes go through `model_config`'s `sql_indexes` as `schema/blob_hash.py:45-60` does; names are generated, so do not write an index name into a comment. Then the registration surface, all of it: `BLOB_ENTRIES_VERSION = 1` and `BLOB_CHUNKS_VERSION = 1` beside the other blob constants (`mariadb.py:601-604`), both in `EXPECTED_SCHEMA_VERSIONS` (`:729-779`), both in `EXPECTED_TABLE_NAMES` (`tests/test_mariadb_schema_concurrency.py:154-203`), both in `register_all_tables()` (`mariadb.py:5055-5122`), an `_ensure_blob_entries_schema()` and `_ensure_blob_chunks_schema()` modelled on `mariadb.py:3955-3961` with the `current_ver <= 0` create-at-current-version branch and nothing else since version 1 has no prior shape, each with its `results.append(...)` in `ensure_schema()` (`:4955`, calls `:4985-5036`), and a re-recorded `tests/schema/schema_fingerprints.json`. Update `tests/mock_mariadb.py` if it enumerates tables. Tests in a new `shakenfist/tests/test_mariadb_blob_entries_schema.py`: both tables' column types and index sets; that `name`'s collation is `utf8mb4_nopad_bin` and `namespace` has none; that the entries key costs 2,428 bytes by `_check_table_limits()`'s own arithmetic; both tables present in `EXPECTED_SCHEMA_VERSIONS` at 1; and that `ensure_schema()` names both ensure functions. **`F11`:** this step grows `mariadb.py` past its ratchet, so edit `tools/source-size-baseline` by hand and say in the commit body why. Checks: `tox -epy3`, `tox -eflake8`, `tox -emypy`, then `pre-commit run --all-files` from the repository root. Commit subject: `Add the blob entries and chunks tables.` |
| 2b | medium | sonnet | none | **The proto surface and both paged listing accessors.** Read `D17`, `D18` and `D19` in phase 0, `D34` above, `F9`, and `.claude/skills/add-grpc-service/SKILL.md`, which is the house procedure and is more specific than this brief. In `protos/database.proto` add a `BlobEntry` message carrying `D11`'s columns and a `BlobChunk` message carrying `D10`'s, then request/reply pairs for the two listings of `D17` — `entries` for one container and namespace, cursor `after_name`; `contained_by` for one member, cursor `after_container_blob_uuid` — modelled on the `GetAllArtifactIndexes` block (`:208`, messages `:1818-1824`). New field numbers only, never reuse one. Regenerate with `tox -e genprotos` and commit the generated files. Then the three layers for each listing, mirroring `GetAllArtifactIndexes` at `mariadb.py:17667` (direct), `:17953` (gRPC) and `:18223` (public, which branches on `_use_database_service()`), and the servicer at `daemons/database/main.py:5660-5680` — **including a counter per new RPC in the Monitor operations list at about `:7260-7270`**, which is the registration most easily missed. Keyset paging follows `_direct_get_objects_by_state_page` (`mariadb.py:5335`) and `get_objects_by_state_page` (`:5898`); phase 0's `:5247`/`:5842` are stale. `D18`'s 1 MiB byte budget is enforced in the `_direct_` function against rows actually read, not by the caller, and a page that hits the budget returns a cursor rather than truncating silently. The `contained_by` listing must use `D19`'s index — assert that, do not assume it. Tests: each listing returns rows in cursor order; a cursor resumes exactly after the last row returned and never skips or repeats one; a page that exceeds the byte budget stops and returns a usable cursor; an entry name containing a trailing space and one differing only in case are distinct rows that both come back (which is `D12`'s collation doing its job through the accessor rather than only in a schema assertion). Checks as 2a, plus name the regenerated `*_pb2*` files in your summary; leave everything uncommitted for the management session to stage. Commit subject: `List blob entries and their containers.` |
| 2c | high | opus | none | **The entry and chunk terms in the reference count.** Read `D27` in phase 0 and `D38` above in full before writing a line, and read `_direct_count_references_to` (`mariadb.py:9807-9867`) and the `CountReferencesTo` servicer (`daemons/database/main.py:1917-1968`) including the #5181 handling, because this step's whole risk is undoing it. Add two terms to that function so the returned count is `object_references` plus entries referencing the blob as a **member** plus chunks referencing it as a **chunk**, both conditional on `target_type == ObjectType.BLOB`. A container's own rows are not references *to* the container — only membership is a reference — so the entry term matches `member_blob_uuid`, not `container_blob_uuid`; getting this backwards makes a container undeletable and is the single most likely error in this step. The chunk term matches `chunk_blob_uuid` and uses `D37`'s index. `exclude_relationships` applies to the `object_references` term **only** (`D38`): `Blob.ref_count` passes it to exclude `BLOB_LOCATION` (`blob.py:483-500`) and that must not start excluding entries. Every new query goes inside the existing raise-don't-return-zero handling; if a query fails, the function raises as it does today and does not contribute zero. Prefer one statement over three round trips if it can be done without making the generic path pay for it, and say which you chose and why. Tests in `shakenfist/tests/` beside the existing reference-count tests, plus a live counterpart: a blob referenced only by an entry has a non-zero count and is therefore not reapable; a container with entries but no references to itself still counts zero; a blob referenced only by a chunk counts; `exclude_relationships=['blob_location']` still excludes only locations; and a failing entry query raises rather than returning the `object_references` subtotal — that last one is the #5181 regression test and it is the reason this step is high effort. Checks as 2a. Commit subject: `Count entries and chunks as blob references.` |
| 2d | xhigh | opus | none | **The composed commit RPC, and the budget guard that makes it safe.** Read `D16`, `D24` and `D26` in phase 0 and `D31`, `D32`, `D33` and `D35` above in full; then the block comment above `_probe_admission_rows()` and the `AdmitInstancePlacement` precedent (`protos/database.proto:424`, comment at `mariadb.py:29387-29388`), which is the only composed-transaction-with-no-Python-fallback in the tree and is the shape to copy. Add `CompleteBlobExtraction` as a proto RPC with its servicer, direct and public layers (no Python composition in the fallback path — say so in a comment, as `:29387` does). In one transaction on one connection inside `engine.begin()`, in this order: (1) `D32`'s guarded `UPDATE object_states SET state_value='created', update_time=:now WHERE object_type='blob' AND object_uuid=:member AND state_value IN ('initial','created')` — **`D32` is a correction to `D16` step 1, read it before you write the `WHERE`**; nought rows matched aborts. (2) `D16` step 2's `SELECT state_value ... WHERE object_uuid=:container FOR UPDATE`, unchanged — no row or any value but `created` aborts. (3) `D33`'s authoritative reuse lookup. (4) `D31`'s guard, verbatim, as the two scalar subqueries — **not** the single `SUM`/`COUNT` phase 0's enforcement paragraph prescribes, which `F4` shows is wrong. (5) the `blob_entries` insert. Add `BLOB_EXTRACT_BYTES_MULTIPLE` (default 2, per `D26`) and `BLOB_EXTRACT_MAX_ENTRIES` to `config.py` with `0` disabling, following `AUTH_RATE_LIMIT_PER_MINUTE` (`:685-691`); the container's `size` comes from `blob_attributes` (`blob.py:362`, `schema/blob_attributes.py:84-109`), **not** from `blobs`. A refusal rolls back and reports which cap was hit, distinguishably, because phase 4 turns that into a 403 with a published stage. The task still adds the member's state event itself, as `D16` requires, since writing `object_states` directly bypasses `BaseObject._state_update()`. **Verify, do not assume, whether this connection's row count reports matched or changed rows** (`D32`) and write a test that pins it, because a self-assigning reuse depends on the answer. Tests in a new `shakenfist/tests/test_mariadb_blob_entries_commit.py` and a live counterpart run with `--serial`: a fresh member commits and moves `initial`→`created`; **a reuse of an already-`created` member commits** (the `F5` regression test); a reaped member aborts with nothing inserted; a deleted container aborts; a member reused under five names is charged its bytes **once** and its rows **five times** (the `D31` test, and it must assert both halves); a commit that would exceed the byte budget is refused whole with no row written; one that would exceed the entry cap likewise; and two concurrent commits for one container cannot both pass the guard — the live test, which is the only place that can show it. Read `docs/developer_guide/database_internals.md` for running the live suite against a local MariaDB. Checks as 2a. Commit subject: `Commit a blob entry in one transaction.` |
| 2e | high | opus | none | **Deletion, on all three paths.** Read `D36` above and `F3`, and phase 0's sketch point 6. (1) *Container and member delete.* `Blob._state_update()` (`blob.py:719-741`) calls `_remove_references_held()` (`:743-748`), which today only calls `remove_all_references_from`; entry and chunk removal joins it. Note it is skipped for `in_memory_only` objects, which is correct and must stay. A deleted container's entries go; a deleted member's entries go too, which is the same statement with the other column. (2) *Batch hard delete.* Add `delete_blob_entries_for_blob` and `delete_blob_chunks_for_blob` to the `ObjectType.BLOB` tuple in `HARD_DELETE_BATCH_FUNCTIONS` (`mariadb_hard_delete.py:394-401`) — and then everything `F3` says that implies, which is where this step's effort goes: a public `mariadb.<name>` for each with its direct, gRPC and servicer layers because the per-call fallback calls it by name (`:683-699`); a `HARD_DELETE_STATEMENTS[name]` entry each, following `_delete_where_uuid_in(getter, column)` (`:118-125`); the literal copy in `tests/hard_delete_expected.py:84-91`; and rows seeded per delete name in `tests/hard_delete_cases.py`. The enforcing tests are `tests/test_mariadb_hard_delete_objects.py:61-72` and `tests/test_hard_delete_batch_parity.py` from about `:255`. An entry must be removed for *either* uuid, so decide and state whether that is one batch function with two statements or two functions — the parity test will tell you which the framework tolerates. (3) *Namespace delete* (`D36`). Hook `Namespace.hard_delete()` (`namespace.py:389`), which the API path (`external_api/auth.py:468-547`) goes through, so the API path needs no separate change — confirm that rather than assuming it. The delete uses `D36`'s `(namespace)` index; assert it does. Tests: each of the three paths removes the rows it should and leaves the rows it should not; deleting a member removes its entries in every container; deleting a container removes its entries in every namespace; deleting a namespace removes its entries and no other namespace's; an `in_memory_only` blob still skips the hook; and the batch and per-call hard-delete paths agree, which the parity test already frames. Checks as 2a. Commit subject: `Delete blob entries with their blob or namespace.` |
| 2f | medium | sonnet | none | **The migration note, and the developer documentation.** Read `D28` in phase 0 and `F10` above. In `docs/operator_guide/upgrades.md`, add a `#### blob_entries and blob_chunks at version 1` note under *Known migration notes* (`:534`), in the house style of the `cluster_operation_targets v2 to v3` note at `:562-605`: what the migration adds; that `ensure-mariadb-schema` runs before rolling and which daemon checks versions; that creating two empty tables is online and re-running is a no-op; and mixed-version behaviour in **both** directions — a new gateway against an un-migrated database refuses to start, which is what `EXPECTED_SCHEMA_VERSIONS` buys, and an old gateway against a migrated database is unaffected because nothing reads the tables yet. Tie into the general *Upgrade sf-database before the rest of the tier* section (`:111-145`) rather than restating it, and cover the thing that section does not: `D28`'s gateway-to-gateway window, where a new gateway writes entries that an old gateway's reference count cannot see, which is why the count terms of 2c and the tables of 2a must be deployed before anything writes a row. In `docs/developer_guide/subsystem_internals.md` describe what an entry is, that `blob_entries` is hand-built for its collation and `blob_chunks` is builder-made, why the two are separate tables (summarise `D10`, do not transcribe it), and that `_direct_count_references_to` is the only place the reference sum may be computed. In `docs/operator_guide/database.md` record both new tables, as the success criteria require for a schema change. Say plainly that no operator-facing way to create an entry exists yet — a reader who finds two new tables and no verb needs that sentence. Do **not** name a plan or a phase number anywhere outside `docs/plans/`; the `Check documentation cites no plan phase numbers` hook enforces it. Leave `AGENTS.md` and `ARCHITECTURE.md` alone: two tables in an existing subsystem are not a new component and no convention changed. Checks: `pre-commit run --all-files`, with `Check documentation links and anchors resolve` passing. Commit subject: `Document the blob entries schema migration.` |
| 2g | medium | sonnet | none | **Prove the new assertions bite.** Use the `mutation-check` skill's method over steps 2a to 2e only. Each mutation is applied by replacement from a pristine copy held **outside** the worktree and restored in a `finally` — never with `git checkout` on a directory, which has discarded uncommitted work in this repository before — and each runs under `timeout 900`, one at a time, never beside a `pre-commit` run. Run the tests with `python -B` so a same-size mutant restored within a second cannot leave live bytecode behind. At least these: change 2c's entry term from `member_blob_uuid` to `container_blob_uuid` (the error this plan calls most likely); make a failing entry count return the `object_references` subtotal instead of raising (the #5181 regression); narrow 2d's first guard back to `state_value='initial'` (the `F5` regression — a reuse test must fail); replace `D31`'s distinct-member subquery with a plain `SUM(length)` over rows (a five-name reuse must be over-charged and fail); drop the `COALESCE` so an empty container fails its own guard; make `exclude_relationships` filter the entry term too; drop `D37`'s `chunk_blob_uuid` index and confirm something notices, or report that nothing does; remove `(namespace)` from the entry indexes; and remove one table from `register_all_tables()`. Record which test failed and on which assertion for each, and compare the tree byte-for-byte against the pristine copy afterwards. A mutation no test catches is a **finding**: report it with the test that should have caught it and do not write the test yourself. Change no file under `shakenfist/`. Commit subject: none — the management session records this in this plan's Results. |

## Risks and mitigations

**`R1`. The entry count term matches the wrong column, and containers
become undeletable.** An entry row names two blobs, and only the member is
a reference. Matching `container_blob_uuid` instead gives every container
a reference to itself, so no container with entries is ever reaped — a leak
that looks like correct conservative behaviour and would survive review.
*Mitigation:* step 2c's brief names the trap; the `DoD` requires a test
asserting a container with entries counts zero for itself; step 2g mutates
exactly this and the test must fail.

**`R2`. A new count query swallows an error and contributes zero,
reopening #5181 at a third site.** The fix that closed #5181 is a
convention inside one function, not a mechanism, so a query added to that
function can quietly opt out of it. *Mitigation:* `D38`; a `DoD` item
requiring a test where a failing entry query raises rather than returning a
subtotal; and the step 2g mutation that makes it return one.

**`R3`. The reuse path is never exercised, because the plan's own tests
only commit fresh members.** `F5` is a defect in phase 0's specification
that would reproduce itself in the implementation if every test created a
member first. *Mitigation:* a named `DoD` item for a commit against an
already-`created` member, and a step 2g mutation that narrows the guard
back to `='initial'`; if no test fails under that mutation, the reuse path
is untested whatever the suite's coverage says.

**`R4`. The byte budget is enforced correctly and charges reuse twice
anyway, because the implementer follows phase 0's enforcement paragraph
rather than `D31`.** The wrong formulation is written in two places —
phase 0 and the master plan's section — and the right one in one.
*Mitigation:* `D31` quotes the SQL to use; step 2d's brief says explicitly
not to use the phase 0 form and why; the `DoD` requires a test asserting
both halves of the five-name case; and the close-out commit corrected the
master plan's repetition at source, so only phase 0's own historical text
still carries it.

**`R5`. `_check_table_limits()` has never been called by a hand-built
table, so step 2a is using it off its only path.** It is called from the
builder (`schema/sqlalchemy.py:720`) with arguments the builder constructs,
including the primary key spelled `('PRIMARY', (...))`. A hand-built caller
that omits the primary key from `indexes` gets a silent pass rather than
the 2,428-byte check the decision relies on. *Mitigation:* the `DoD`
requires the test to assert the computed total is 2,428, not merely that
the call did not raise — a check that cannot fail is the failure mode here.

**`R6`. The source-size ratchet blocks the phase late, after several
steps have grown `mariadb.py`.** *Mitigation:* `F11` names it up front and
step 2a edits the baseline with its own commit, so the ratchet is dealt
with once rather than rediscovered per step.

**`R7`. Two tables ship with a known gap between the published view and
the count that deletes.** `D39` accepts this deliberately. *Mitigation:*
it is written down as a decision rather than left to be discovered, and it
is named as a phase 4 `DoD` item rather than a Future work entry, so the
phase that adds the API cannot close without closing it.

## Definition of done

1. `blob_entries` and `blob_chunks` both exist at schema version 1, with
   `D11`'s and `D10`'s columns and every index of `D19`, `D24`, `D36` and
   `D37`. `grep -c "_ensure_blob_entries_schema" shakenfist/mariadb.py` is
   at least 2 — the definition and the `ensure_schema()` call — and the
   same for `_ensure_blob_chunks_schema`.
2. The full registration surface of `F2` is complete: both tables in
   `EXPECTED_SCHEMA_VERSIONS`, in `EXPECTED_TABLE_NAMES`, in
   `register_all_tables()`, and in a re-recorded
   `tests/schema/schema_fingerprints.json`.
   `tests/test_mariadb_schema_concurrency.py` passes, which is what checks
   the last two agree.
3. `name` is `utf8mb4_nopad_bin` and `namespace` declares no collation. A
   test asserts both, and a second test proves the consequence through an
   accessor rather than only in the schema: two entry names differing only
   in case, and two differing only in a trailing space, are distinct rows
   that both come back from the `entries` listing.
4. The entries primary key costs **2,428** of 3,072 bytes by
   `_check_table_limits()`'s own arithmetic, asserted as that number, with
   the primary key passed in `indexes` as `('PRIMARY', (...))`.
5. A container with entries counts **zero** references to itself, and a
   member with one entry counts **one**. Step 2g's
   `member_blob_uuid` → `container_blob_uuid` mutation fails this.
6. A failing entry or chunk count raises rather than returning the
   `object_references` subtotal, proved by a test that makes the query
   fail. `exclude_relationships=['blob_location']` still excludes only
   locations, and a test asserts an entry is not excluded by it.
7. **A commit against an already-`created` member succeeds.** This is the
   `F5` regression test and the single most important item here: without
   it the phase ships `D24`'s reuse as dead code. Step 2g's narrowing of
   the guard back to `='initial'` fails it.
8. A member reused under five names is charged its bytes **once** and its
   rows **five times**, asserted as both halves in one test. Step 2g's
   plain-`SUM` mutation fails it.
9. An empty container passes its own guard — the `COALESCE` case — and a
   test covers it.
10. A commit that would exceed either cap is refused whole: no entry row
    written and no member state changed, asserted for both caps
    separately, and the refusal says which cap it was.
11. Two concurrent commits for one container cannot both pass the guard,
    proved in the live suite against a real MariaDB run with `--serial`.
    A step whose live test could not be run says so rather than being
    reported as passing.
12. Whether this connection reports matched or changed rows is pinned by
    a test rather than assumed (`D32`).
13. All three delete paths are covered: deleting a member removes its
    entries in every container, deleting a container removes its entries
    in every namespace, and deleting a namespace removes its entries and
    no other namespace's. An `in_memory_only` blob still skips the hook.
14. The batch and per-call hard-delete paths agree —
    `tests/test_hard_delete_batch_parity.py` passes with the two new
    delete names, and `tests/hard_delete_expected.py` lists them.
15. **No REST route, no capability, no client method.** `git diff` touches
    no file under `shakenfist/external_api/` except `auth.py`'s namespace
    delete if 2e proves that necessary, and `API_CAPABILITIES` is
    unchanged.
16. `docs/operator_guide/upgrades.md` carries a version 1 note in the
    `cluster_operation_targets` v3 house style, covering both mixed-version
    directions and `D28`'s gateway-to-gateway window, and tying into
    *Upgrade sf-database before the rest of the tier* rather than
    restating it. `docs/operator_guide/database.md` records both tables.
17. No fact about the two tables is stated differently on two pages: the
    key widths, the collation and the "two tables, not one" reasoning
    appear in `subsystem_internals.md` and nowhere else outside
    `docs/plans/`, with the other pages linking rather than repeating.
18. Step 2g reports at least nine mutations with a verdict each, the
    failing test and assertion named for every one that was caught, and
    the worktree byte-identical to its pristine copy afterwards. A
    mutation nothing caught is reported as a finding rather than fixed.
19. Proto stubs were regenerated with `tox -e genprotos` and committed, and
    no proto field number was reused.
20. `tox` and `pre-commit run --all-files` pass from the repository root,
    including the source-size ratchet with its hand-edited baseline
    justified in the pull request, and `tools/check-plan-status.py` agrees
    with the index.
21. The master plan corrections this phase's close-out commit made are in
    place and are not re-litigated by a later step: #5181 and #5182 read as
    fixed in all five places, the Execution table carries real phase rows
    with phase 0 `Complete` at `0212701d0b`, and Future work carries
    `D23`'s completeness marker and `D26`'s rate limiting.

## Execution notes

**2026-12-24 (AEDT), steps 2a to 2d.** Run with `/implement-phase` after the
back brief was answered: steps sequential, one sub-agent each, live MariaDB
tests against a local throwaway container rather than any real cluster.

* **The live suite needs MariaDB 11.8, not 10.11.**
  `tools/ci-enum-widening-test.sh` hard-fails unless
  `innodb_snapshot_isolation` is ON, which is the default only from 11.6.2,
  and that setting is what makes the guarded-write concurrency test mean
  anything. Every live test in this phase ran against 11.8.10 with it ON.
* **`D31` was incomplete** and is amended above: the two subqueries measure
  the state before the insert, so the new row needed a third subquery to
  avoid being charged for a member already in the sum. Found by step 2d.
* **A second ordering rule was found by measurement in step 2d**, and
  `docs/developer_guide/standards.md` stated its mechanism backwards. What
  opens a consistent-read snapshot is the first plain `SELECT`; neither a DML
  statement nor a locking read pins one. A guard which is an aggregate over
  rows the transaction has not written therefore depends on every plain read
  sitting below the lock that makes it exact, and hoisting one above was
  measured letting 2 commits pass a cap of 1, 12 pass a cap of 3, and 12,288
  bytes stored against a budget of 8,192. The page is corrected, and
  `test_a_hoisted_plain_read_is_what_the_order_is_defending` holds it.
* **This connection reports matched rows, not changed rows**
  (`CLIENT_FOUND_ROWS`), pinned by a live test. `D32` writes `update_time` so
  that correctness does not rest on the answer, but a later reader would have
  assumed one.
* **Step 2d also implements `D16` step 3's duplicate-key handling**, which is
  not a `DoD` item: the same name with the same range is idempotent, a
  different range refuses at a `conflict` stage. Without it a repeat
  extraction surfaces as a 500.
* **The limits ride in on the request**, following `AdmitInstancePlacement`.
  Nothing but tests calls the RPC in this phase; **phase 4 must read them
  from config in sf-api rather than accepting them from an API caller**.
* **`D36`'s claim that the API delete route reaches `Namespace.hard_delete()`
  was wrong** and is corrected above. It reaches it through the
  deleted-object sweep, so a namespace's entries go on a delay. Step 2f
  documents the delay.
* **The chunk delete is keyed on `blob_uuid` alone**, deliberately asymmetric
  with the entry delete, which matches either of its two blobs. Deleting the
  composite removes its chunk rows; deleting a blob that *holds* a run does
  not remove the rows naming it, because a composite whose surviving rows
  still claim to tile it completely is a worse lie than one naming a blob a
  reader can see is gone. Nothing should reach that state anyway, since such
  rows make the holder's reference count non-zero.
* An earlier `pre-commit` run reported a hook modifying files while another
  session's `pre-commit` ran in a different worktree of this repository. The
  hooks share state across worktrees, so the two cannot overlap.

## Results

### The mutation sweep

Step 2g ran 14 mutations, **all killed, no survivors.** Each was applied by
replacement from a pristine copy held outside the worktree, restored in a
`finally` and checked with `md5sum`; the tree was byte-identical afterwards.

| Mutation | Caught by |
|---|---|
| Entry term reads `container_blob_uuid` | `test_a_container_holds_no_reference_to_itself`, and 10 others |
| A failed entry count returns the references subtotal | `test_an_unreadable_entries_table_raises` |
| A failing entries *getter* returns the subtotal | `test_an_entries_getter_which_raises_is_not_answered_with_a_count` |
| First guard narrowed to `= 'initial'` | `test_a_member_which_is_already_created_commits`, unit and live |
| Plain `SUM(length)` over rows | the five-names tests, unit and live, plus the guard's SQL shape test |
| `COALESCE` dropped | `test_an_empty_container_passes_its_own_guard`, and 30 others |
| New row charged unconditionally | the five-names tests, refused one name earlier |
| A plain read hoisted above the container lock | the statement-order test and all three concurrency tests |
| `exclude_relationships` filters the entry term | `test_excluding_locations_leaves_an_entry_counting` |
| `(namespace)` index removed | `test_a_namespace_delete_reads_its_own_index`, and the fingerprint |
| `chunk_blob_uuid` index removed | `test_reverse_index_exists`, and the fingerprint |
| Either table unregistered | `test_register_all_tables_builds_both` |
| A failed namespace entry delete ignored | `test_a_failed_entry_delete_does_not_release_the_name` |

### What the sweep found that was not a mutation

**The branch failed four live tests, and the summary line said it had not.**
`hard_delete_cases.py` covers the two new tables but
`test_mariadb_hard_delete_objects_live.py` did not list them in `ENSURES` or
`TEST_TABLES`, so four tests failed with `Table 'shakenfist.blob_entries'
doesn't exist`. CI's `schema_enum_widening` job would have failed.

The reason it survived earlier checking is worth recording: **`stestr` printed
`Failed: 0` while exiting 1.** A test that fails in `setUp` is reported as an
`inprogress` line, counted in `Ran:` and in none of `Passed:`, `Skipped:` or
`Failed:`, so the totals understate the run and the only reliable signal is the
exit code. The management session had read the resulting arithmetic gap as a
counting artefact when reviewing step 2e. It was four real failures. Fixed by
registering both tables in that module; the whole live selection is now 361
passed, 0 failed, exit 0.

## Back brief

Before executing any step of this plan, please back brief the operator as
to your understanding of the plan and how the work you intend to do aligns
with that plan.

**A gate before step 2d.** That step is the one that is cheap to propose
and expensive to redo: it composes a transaction whose statement order,
guard shape and refusal reporting are all decided here rather than by the
implementer, and it corrects two of phase 0's own decisions while doing it.
Back brief `D31`, `D32` and `D33` specifically — what the first statement's
`WHERE` clause will be, and what the guard's two subqueries count — and
wait for agreement before editing, rather than after.
