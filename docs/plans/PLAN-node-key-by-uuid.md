# One rule for how a node names itself

> **Status: proposed.** This is a problem statement, a verified inventory
> and a sketch of a direction, not a costed, phased plan. It was written
> while fixing [#5045](https://github.com/shakenfist/shakenfist/issues/5045)
> as one member of a themed batch, when the verification gate found the
> issue describes about a third of the work. The Execution section is
> deliberately a stub: the open questions below decide the phase cut, and
> two of them are wire-format questions that are not mine to answer.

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

A node names itself two different ways in the database, depending on which
table is asked, and the split is a legacy of the pre-UUID era rather than a
decision anyone made.

`object_references` rows sourced from a node are the visible case.
`BLOB_LOCATION` rows key the node by FQDN; `INSTANCE_LOCATION` rows key it
by UUID, which is what the plan that added them chose deliberately rather
than copying the older shape. The cost is written into the code in three
places:

* `Node.blobs` queries `get_references_from(ObjectType.NODE, self.fqdn,
  BLOB_LOCATION)` while `Node.instances` queries the same function with
  `str(self.uuid)` (`shakenfist/node.py:813` and `:831`);
* `Node.external_view()` issues *four* reference queries rather than two,
  under both identifiers, and merges the results, with a comment saying why
  (`shakenfist/node.py:577-585`);
* two call sites convert an FQDN back to a node UUID because the thing they
  must call takes a UUID -- `shakenfist/external_api/blob.py:405-412` and
  `shakenfist/daemons/cluster/scheduled_tasks.py:836-841`, each carrying a
  comment apologising for it.

### What a survey of `develop` found

#5045 proposes converting `BLOB_LOCATION` to UUID keying with a migration
and a dual-read transition, "the same dual-read transition the
`instance_location` migration used". Checked against `develop` at
`b55795c809`, that is necessary but not sufficient, in two ways the issue
does not mention. Either of them, left out, turns the change from a cleanup
into a defect.

**1. `Blob.locations` is in the blob's external view, so this is a wire
format change.** `shakenfist/blob.py:303` publishes it for the `system`
namespace, and the two lines after it append `incomplete_locations` entries
to the same list, which are node *names* read from
`blob_transfers.requesting_node`. Re-keying the references alone gives an
operator a `locations` list holding node UUIDs and node names in one array.
Thirteen call sites consume `Blob.locations` as a node name, not as an
opaque key: `blob.py:303`, `:820`, `:976`, `:979` and `:1015`,
`operations/node_blob_op.py:127` and `:136`,
`external_api/artifact.py:422`, `external_api/blob.py:271`, `:342` and
`:405`, `daemons/cluster/main.py:493`, and
`daemons/cluster/scheduled_tasks.py:796`. Two of them compare a user
supplied `node` query parameter against the list
(`external_api/artifact.py:422`, `external_api/blob.py:342`), which is a
documented API filter taking a node name.

**2. Two other tables key a node by FQDN, and in both it is part of the
primary key.** `blob_hashes` has `(blob_uuid, node, algorithm)`, where
`node` is documented as "The node FQDN where this hash was computed or
verified" (`shakenfist/schema/blob_hash.py:35`). `blob_transfers` has
`(source_node, transfer_name)`, where `source_node` is "The node FQDN that
has the blob" and `requesting_node` is a node *IP* -- a third spelling
again (`shakenfist/schema/blob_transfer.py:36-38`).

The second of those is not merely untidy, it is a trap.
`daemons/cluster/scheduled_tasks.py:796-845` schedules checksum
verification by comparing `b.locations` against
`last_verified_by_node[h.node]`, which is keyed from `blob_hashes.node`.
Convert `BLOB_LOCATION` to UUIDs without converting `blob_hashes.node` in
the same change and every location looks never verified, so the sweep
enqueues a `verify_size_and_checksum` operation for every blob on every
node on every pass, for ever. It fails open and silently, as a load
regression on the busiest I/O path the cluster has, and no unit test would
notice because the comparison still type-checks and still runs.

So the real subject is not `BLOB_LOCATION`. It is that the cluster has
three spellings of "which node" -- UUID, FQDN and IP address -- spread over
`object_references`, `blob_hashes` and `blob_transfers`, two of them inside
primary keys, with one of them published through the API.

## Mission and problem statement

A node names itself exactly one way in the database: by UUID. Every table
which records "this thing is on that node" keys it the same way, so a
reader needs no knowledge of which table it is reading to know what the
value means, and no call site converts between spellings.

Two things this is explicitly not. It is not a database load reduction:
prior measurement in `PLAN-database-load-reduction-phase-06-residual-load.md`
put `external_view()`'s duplicated queries at roughly four calls per sweep,
which was judged not worth a change on its own, and that judgement stands.
And it is not an argument that FQDNs should disappear from the API: what an
operator reads and what a primary key holds are separate questions, and the
first of the open questions below is which of them this plan changes.

## Open questions

1. **Does the API's `locations` field change?** The honest options are to
   keep publishing node names and resolve UUIDs to names in
   `external_view()` -- which costs a node read per location on a path
   that already reads the blob -- or to publish UUIDs and change what
   `sf-client blob show` prints. The second is a visible break for anyone
   reading that field, and the `node` query-parameter filters on
   `GET /artifacts` and `GET /blobs` make it worse, because they take a
   name. A capability token may be needed, as `#4100` found for a
   different field.
2. **Is `requesting_node` in `blob_transfers` an IP for a reason?** It is
   documented as a node IP while `source_node` beside it is an FQDN. If the
   IP is load bearing -- a transfer handshake addressing a peer -- then this
   plan converts two of the three spellings and records why the third
   stays.
3. **How many phases, and in what order?** The checksum-scheduler trap
   means `object_references` and `blob_hashes` cannot be converted in
   separate releases without a compatibility shim spanning them. Either
   they convert together, or the shim is designed first and is itself a
   phase.
4. **Is a primary-key change on `blob_hashes` and `blob_transfers` a
   migration this repository is comfortable with?** Both are rewrite-in-place
   migrations on tables with per-node rows, not additive column work, and
   `ensure-mariadb-schema` runs at deploy time on a live cluster.
5. **What proves it?** The failure mode above is invisible to unit tests, so
   the definition of done needs a functional assertion that the checksum
   sweep does not re-enqueue work for an already verified location -- which
   nothing asserts today.

## Execution

> **Still to be cut.** No phase has been planned or costed; the open
> questions above decide the decomposition. A decisions phase is the
> obvious first one, and would answer questions 1 and 2 in writing before
> any table is touched.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 0. Decisions pass | _to be created_ | Not started | — |
| (later phases) | _to be created_ | Not started | — |

The `Merged` column records what put each phase on `develop`: the merge
commit of its pull request, or an explicit `first..last` range where the
phase landed over several, and `—` where nothing has landed yet.

### Push audit

However the later phases are cut, the last one is the push audit. It runs
`PUSH-AUDIT.md` over what every phase of this plan landed, taken together,
read from the recorded landings, one pass per recorded merge rather than over
a union of the ranges. Findings land as their own pull request, and this plan
is not complete until each is resolved or declined in writing here. If the
audit finds nothing, that is recorded in one sentence.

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

1. No table in the schema keys a node by FQDN, or each one which still does
   records in its schema docstring why.
2. `Node.external_view()` issues two reference queries rather than four,
   and the merge comment at `shakenfist/node.py:577` is gone.
3. `Node.blobs` and `Node.instances` query `get_references_from()` with the
   same identifier.
4. Neither `shakenfist/external_api/blob.py` nor
   `shakenfist/daemons/cluster/scheduled_tasks.py` converts an FQDN to a
   node UUID.
5. A functional assertion exists that the checksum sweep does not
   re-enqueue verification for a location which has a valid recent hash,
   and it fails if the location and hash keys disagree.
6. Whatever question 1 decides about the API's `locations` field is
   documented in `docs/user_guide/` and, if it is a break, carries a
   release note.

### Future work

Nothing yet; it accumulates as the phases are cut.

### Bugs fixed during this work

Nothing yet.

### Documentation index maintenance

This plan is registered in `docs/plans/index.md` and `docs/plans/order.yml`.
Any phase which changes what the API publishes updates
`docs/developer_guide/api_reference/` and the user guide in the same commit.

### Back brief

Not yet written; the first phase plan carries it.
