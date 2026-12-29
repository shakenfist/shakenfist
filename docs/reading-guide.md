# Reading guide

This is an order to read Shaken Fist's code in, written for somebody who
has never opened the repository before. It is a path, not an inventory:
follow it top to bottom and you will have seen every major module and,
more importantly, how they connect.

[ARCHITECTURE.md](https://github.com/shakenfist/shakenfist/blob/develop/ARCHITECTURE.md) is the map -- the component
inventory, the daemon table, and an index into the subsystem documents
under `docs/`. This guide assumes you have skimmed it, and does not
repeat it. [AGENTS.md](https://github.com/shakenfist/shakenfist/blob/develop/AGENTS.md) is the other half: the working
conventions, and the rules learned from past defects. Read its
[coding rules](developer_guide/coding_rules.md) and
[gotchas](developer_guide/gotchas.md) before you change anything, as
opposed to before you read.

Code is named by symbol here, never by line number, so that this
document can survive the next edit to the code it describes.

## Four things that hold everywhere

State these to yourself once, and you will not be deducing them a file
at a time.

**Every persistent thing is a database-backed object.** It subclasses
`DatabaseBackedObject` in `shakenfist/baseobject.py`, its attributes
live in rows rather than in Python, and it has a state machine whose
legal transitions are declared as `state_targets` on the class. There
is no ORM in front of this and there is not meant to be.

**Only `sf-database` and `sf-ctl` talk to MariaDB.** Every other process
reaches the database over gRPC through the `sf-database` microservice.
`shakenfist/mariadb.py` is the whole seam: its ordinary functions are
the client side, and its `_direct_*` functions are the arm that runs
wherever direct access is permitted -- `DIRECT_MARIADB_CALLERS`, or
everything when `MARIADB_GATEWAY_HOSTS` is unset, as in unit tests.
`_use_database_service()` is the switch.

**Work is queued, and queued work is idempotent.** A node is told to do
something by a work item rather than by a call, so every handler must
survive being run twice and must survive its object having moved to a
terminal state while the item sat in the queue.

**Audit is not logging.** `add_event()` in `shakenfist/eventlog.py`
writes events against an object, and operators read them to diagnose
what a cluster did. Log lines are for engineers; events are a product
surface, and the distinction is enforced in review.

## The order

### 1. The vocabulary

Start with the three files everything imports, and only skim them --
you are learning what exists, not memorising it.

* `shakenfist/config.py` -- every configuration value in the system,
  each with a type, a default and prose. This is the closest thing to
  a specification of what Shaken Fist can be told to do. Look at how a
  value is declared and remember that `config.FOO` is read at use, not
  at import.
* `shakenfist/constants.py` -- the enumerated state names, event types
  and unit multipliers. Note `EVENT_TYPE_AUDIT`: it marks the events
  above.
* `shakenfist/exceptions.py` -- the failure vocabulary. Worth reading
  properly rather than skimming, because which exception a layer
  raises is how the API decides what HTTP status a caller sees.

### 2. The object model

`shakenfist/baseobject.py` is the single most important file in the
repository, and the one to read most slowly.

* `DatabaseBackedObject` -- construction from a database row, the
  attribute accessors, `state` and its guarded transitions, and the
  soft-delete convention. Watch how a read-modify-write on a whole row
  is avoided; several past defects were lost updates from exactly that.
* `DatabaseBackedObjectWithOperations` -- the objects that can have
  cluster operations attached, and `targeted_cluster_operations()`
  beside it.
* `DatabaseBackedObjectIterator` and the `state_filter`,
  `state_age_filter` and `namespace_filter` helpers at the end --
  filters are pushed into SQL rather than applied in Python, and the
  helpers are the sanctioned way to say so.

Then read `shakenfist/schema/object_state.py`,
`shakenfist/schema/object_types.py` and
`shakenfist/schema/object_reference.py`. `object_types.py` carries the
stable protobuf integer for each type, which is never reordered or
reused -- the comment in [ARCHITECTURE.md](https://github.com/shakenfist/shakenfist/blob/develop/ARCHITECTURE.md) on enum
generation explains why.

### 3. The database seam

Read `protos/database.proto` first, as the contract, then the two
sides of it.

* `shakenfist/mariadb.py` is very large. Do not read it end to end.
  Read `ensure_schema()` and the schema-versioning comment at the top
  of the file, then pick one object type and follow its functions from
  the client call to the matching `_direct_` implementation.
* `shakenfist/daemons/database/main.py` -- the gRPC servicer. Look at
  how a request is counted and how a transient database failure is
  reported, because the answer a caller gets decides whether it
  retries or gives up.
* `shakenfist/schema/sqlalchemy.py` and the rest of
  `shakenfist/schema/` -- the table definitions. One file per object,
  split into `_data` (the row) and `_attributes` (the typed accessors).

[docs/developer_guide/database_internals.md](developer_guide/database_internals.md)
is the companion document: the object cache, filter pushdown, the
guarded counters, and the cluster-operation machinery.

### 4. The API

* `shakenfist/external_api/app.py` -- the Flask application, the
  request and response logging hooks, the body-size limits, and
  `ConditionalCapability`, which is how the API advertises what this
  particular cluster can do. `Livez` and `Readyz` are here, and are
  deliberately the only routes a load balancer probes.
* `shakenfist/external_api/base.py` -- the decorator stack every
  endpoint wears: `verify_token`, `caller_is_admin`, `log_token_use`,
  the `arg_is_*_ref` resolvers, and `swagger_helper`, which is where
  the published API reference comes from. Endpoints authenticate by
  default through `api_base.Resource.method_decorators`; the `public`
  marker opts out, and `tools/check-endpoint-authentication.sh`
  enforces both. `handles_credentials()` is a separate seam: it keeps
  credential-carrying routes out of the request log.
* `shakenfist/external_api/validation.py` and `declarations.py` --
  parameter declaration and validation. The declaration is the single
  source for the schema, the documentation and the runtime check.
* Then one endpoint module to see the shape:
  `shakenfist/external_api/network.py` is a good choice, because its
  delete path shows the 202-plus-poll contract.
  [Writing an endpoint](developer_guide/writing_an_endpoint.md) is the
  how-to, and
  [subsystem internals](developer_guide/subsystem_internals.md) has
  the contracts.

### 5. Instances and placement

* `shakenfist/instance.py` -- the `Instance` class, the libvirt domain
  XML it renders, its disk specifications, and the console and agent
  plumbing. `place_instance()` is the atomic admission step: one
  guarded capacity claim in the same transaction as the placement.
  `place_on_candidates()` is the shared walk both the create path and
  the start redirect use.
* `shakenfist/scheduler.py` -- the candidate pipeline that runs
  *before* admission: `PlacementSnapshot` and `PlacementCandidates`,
  the hard pre-filters, affinity scoring, load shedding, and the
  banded ranking in `_pressure_band()` and `_weighted_shuffle()`.
  `_publish_decision()` is how a placement decision becomes an audit
  event an operator can read back.

Read these two as one subject. The distinction that matters, and the
one that has caused real confusion, is that the scheduler *prunes and
orders* from a metrics snapshot up to a minute stale, while
`place_instance()` is the only thing that actually claims capacity.
[docs/operator_guide/scheduler.md](operator_guide/scheduler.md) has
the full pipeline.

### 6. Storage

* `shakenfist/blob.py` -- content-addressable storage keyed by SHA512.
  `Blob`, `http_fetch()`, `snapshot_disk()` and `observe_local_blobs()`
  cover fetching, creating and reconciling. Replication is a property
  of the blob rather than of a disk.
* `shakenfist/artifact.py` -- the named, versioned thing a user asks
  for, which resolves to blobs.
* `shakenfist/images.py` and `shakenfist/upload.py` -- the fetch and
  upload paths into that storage.
* `shakenfist/daemons/transfers/main.py` -- moving blobs between
  nodes.

### 7. Networking

* `shakenfist/network/network.py` and
  `shakenfist/network/bridged_vxlan_network.py` -- the VXLAN mesh, one
  bridge per network, and what is created on a network node as opposed
  to on every hypervisor.
* `shakenfist/network/interface.py` and `shakenfist/ipam.py` --
  interfaces and address allocation.
* `shakenfist/daemons/network/main.py` and its siblings
  (`maintain.py`, `mtus.py`, `stray_nics.py`, `floating_ip_reaper.py`)
  -- the reconcilers. `workitem.py` is the dispatch.
  [network dispatcher](developer_guide/network_dispatcher.md) explains
  the queue families and the terminal-state check at dequeue, which is
  the part that is not obvious from the code.

### 8. The daemons

`shakenfist/daemons/daemon.py` first: the `Daemon` base class, the
systemd watchdog notification, `IdlePollBackoff`, the abort-path
mechanism and the health checks. Every daemon's `main.py` is thin on
top of this, so once you have read it the rest are quick:
`cleaner/`, `cluster/`, `queues/`, `resources/`, `sidechannel/`,
`transfers/`, `nodelock/`, `privexec/`, and the two sentinels. The
sentinels run no cloud function at all -- they exist so a node can
tell a graceful shutdown from a crash, and the reasoning is in the
comment at the top of
`shakenfist/deploy/collection/roles/node/templates/sf.service`.

`shakenfist/node.py` belongs beside them: node state, `VALID_DAEMONS`
and the roster accessors the scheduler, the cleaner and blob replication
all read.

`shakenfist/locks.py` belongs here too. Locks are leased rows in
`cluster_locks` with a background refresher, so a node that dies hard
strands nothing.

### 9. Cluster operations

`shakenfist/operations/baseoperation.py`, then
`clusteroperationmapping.py`, then any one of the `node_*_op.py`
family. These are the units of multi-node work: a record of what the
cluster was asked to do, who is doing it, and how far it has got.
Handlers are dispatched by name, so grep will not find a caller for
one -- that is expected, not dead code.

### 10. Authentication and federated identity

* `shakenfist/namespace.py`, `namespace_key.py` and
  `namespace_claim.py` -- the tenancy model and its credentials.
* `shakenfist/trusted_issuer.py`, `mapping_rule.py`,
  `federation.py` and `oidc_discovery.py` -- trading an externally
  issued token for Shaken Fist credentials. Read `oidc_discovery.py`
  with [the security model](developer_guide/security_model.md) open:
  the discovery document is attacker-controlled input until one
  comparison proves otherwise.
* `shakenfist/external_api/auth.py` -- the routes, including the three
  deliberately unauthenticated ones.

### 11. The guest agent seam

`shakenfist/daemons/sidechannel/main.py` and
`shakenfist/operations/agentoperation.py`, with
[the agent protocol](developer_guide/agent_protocol.md) and
[agent operations](developer_guide/agent_operations.md). The agent
itself is a separate repository; what lives here is the virtio serial
channel, what the agent reports, and the operation queue that drives
it.

### 12. Deployment

`shakenfist/deploy/collection/` is the `shakenfist.shakenfist` Ansible
collection, published to Galaxy from this repository. Read
`roles/node/` first (it installs the daemons and their systemd units),
then `common/`, `hypervisor/`, `network/` and `internal_ca/`. The
modules under `plugins/modules/` are an Ansible-native interface to the
API, and are not faithful ports of the client library -- treat them as
their own code.

### 13. Tests, then tooling

`shakenfist/client/` (`sf-ctl` and `sf-client`) is the operator's
surface, and `sf-ctl` is the second direct-MariaDB caller.

End here, not at the beginning.

* `shakenfist/tests/base.py`, `dbfixture.py`, `mock_mariadb.py`,
  `fakeclock.py` and `logcapture.py` -- the fixtures. Read these
  before any test, because almost every test is mostly fixture.
* `shakenfist/tests/` and `shakenfist/tests/external_api/` -- the
  product tests.
* `shakenfist/tests/tools/` -- tests of this repository's own
  machinery: CI scripts, workflows and documentation structure. Kept
  separate so that a failure says which kind it is.
* `shakenfist/deploy/shakenfist_ci/` -- the functional suite, which
  runs against a real deployed cluster.
* `tools/` -- the helper scripts, including the pre-commit checks that
  enforce several of the conventions above.

## When this guide stops making sense

If a file cannot be explained without apologising for it -- a seam
whose shape only makes sense from how it came to be, a flow a reader
has to be walked around rather than through -- then the finding is not
in this document. The code is due a refactor. Write the explanation
down and treat it as the bug report it is, rather than growing a
paragraph here to cover for it.

Keeping this guide honest is a review question, not an automated one:
a guide describing files a branch has moved is worse than no guide.
Whoever moves the files a section names is expected to fix the section in the same change.
