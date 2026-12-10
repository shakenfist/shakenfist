# ARCHITECTURE.md - Shaken Fist System Architecture

## Overview

Shaken Fist is a minimal cloud orchestration platform for VM and network
management, designed to be understood in its entirety by a single developer.

This document is the map: the components, how they fit together, and the
decisions that shaped them. Subsystem detail lives in `docs/`, indexed
below.

The table below covers the shape of the system only. Working conventions
-- code style, the rules learned from past defects, CI and the bot
commands -- are indexed by [AGENTS.md](AGENTS.md) instead, so the two
tables do not need to be kept in step with each other.

## Where the detail lives

| Topic | Document |
|-------|----------|
| Database internals: object cache, filter pushdown, gRPC reliability, cluster operations | [docs/developer_guide/database_internals.md](docs/developer_guide/database_internals.md) |
| Deployment, table inventory, schema system | [docs/operator_guide/database.md](docs/operator_guide/database.md) |
| Network operation dispatch, queue families, error handling | [docs/developer_guide/network_dispatcher.md](docs/developer_guide/network_dispatcher.md) |
| REST API contracts, scheduler capacity arithmetic, node and API health surfaces, daemon watchdog, object references | [docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md) |
| Security model and trust boundaries | [docs/developer_guide/security_model.md](docs/developer_guide/security_model.md) |
| Scheduler pipeline and placement diagnosis | [docs/operator_guide/scheduler.md](docs/operator_guide/scheduler.md) |
| Object state machines | [docs/developer_guide/state_machine.md](docs/developer_guide/state_machine.md) |
| Authentication and federated identity | [docs/developer_guide/authentication.md](docs/developer_guide/authentication.md) |
| Logging and log shipping | [docs/operator_guide/logging.md](docs/operator_guide/logging.md) |
| Node health recovery and operator runbook | [docs/operator_guide/node_health.md](docs/operator_guide/node_health.md) |
| Supported host operating systems and the python floor | [docs/operator_guide/installation.md](docs/operator_guide/installation.md), declared as data in [shakenfist/data/supported_platforms.yaml](shakenfist/data/supported_platforms.yaml) |

Anything not in that table is still in `docs/`. The complete list of
pages, in reading order, is the `nav:` section of
[mkdocs.yml](mkdocs.yml), rendered at
[shakenfist.com](https://shakenfist.com/).

## System Components

### Daemons

Shaken Fist runs these daemons on each cluster node, every one of them a
systemd unit under `sf.target`:

| Daemon | Purpose | Port |
|--------|---------|------|
| `sf-api` | REST API server (Flask/Gunicorn) | 13000 |
| `sf-database` | Database microservice (MariaDB access; runs on database-tier nodes) | 13005 |
| `sf-cleaner` | Resource cleanup | - |
| `sf-cluster` | Cluster maintenance | - |
| `sf-net` | Network daemon | - |
| `sf-queues` | Job queue processing | - |
| `sf-resources` | Resource tracking; also drives `node.state` from storage health ([node resource health](docs/developer_guide/subsystem_internals.md#node-resource-health)) | - |
| `sf-sidechannel` | Talks to each local instance's in-guest agent over its virtio serial port, records what the agent reports, and runs agent operations ([agent protocol](docs/developer_guide/agent_protocol.md)) | - |
| `sf-transfers` | Blob transfers | - |
| `sf-privexec` | Privileged execution | - |
| `sf-nodelock` | Machine-local advisory locks, served over a unix socket instead of a litter of on-disk lock files | - |
| `sf-sentinel-first` | Starts first and stops last, recording a graceful whole-node stop ([daemon start ordering](docs/developer_guide/subsystem_internals.md#daemon-start-ordering)) | - |
| `sf-sentinel-last` | Starts last and stops first, declaring the node up once every other daemon is, and stopping rather than missing on the way down | - |

The two sentinels run no cloud function of their own. They exist because
systemd stops units in the reverse of their start order, so bracketing the
control plane with a unit at each end is what lets a node tell a graceful
shutdown from a crash. The reasoning is in the comment at the top of
`shakenfist/deploy/collection/roles/node/templates/sf.service`.

### Optional components

Kerbside, the VDI console proxy, is a separate project and an optional
component. `site.yml` deploys it onto the `kerbside` inventory group through
Kerbside's `shakenfist.kerbside` collection. `sf-api` mints console tokens
which Kerbside exchanges, and Kerbside scrapes the cluster with its own key in
the `system` namespace. See [Running Kerbside beside a
cluster](docs/operator_guide/kerbside.md) and [VDI console
tokens](docs/operator_guide/vdi_console_tokens.md).

### Database layer

Object state, cluster operations and work queues all live in MariaDB,
reached through the `sf-database` microservice. The static object value
cache, the SQL filter-pushdown discipline, gRPC reliability, and the
cluster operation tracking and work-queue machinery are documented in
[docs/developer_guide/database_internals.md](docs/developer_guide/database_internals.md);
deployment, the table inventory and the schema system are in
[docs/operator_guide/database.md](docs/operator_guide/database.md).

### Protocol Buffers and gRPC

The gRPC interface is defined in `protos/*.proto` files. Generated Python code
and type stubs are stored in `shakenfist/protos/`.

To regenerate after modifying `.proto` files or Python enum definitions:

```bash
tox -e genprotos
```

This tox environment ensures the correct versions of `grpcio-tools` and
`mypy-protobuf` are used, matching the versions in `pyproject.toml`.

#### Enum Generation

Protobuf enums are auto-generated from Python enum definitions to avoid
duplication. The Python enums in `shakenfist/schema/` are the source of truth:

- `schema/object_types.py` defines `ObjectType` with both string values and
  stable protobuf integer IDs
- `schema/ipam_reservation.py` defines `ReservationType` similarly
- `schema/relationship_types.py` defines `RelationshipType` for object
  references

Each enum member uses a `NamedTuple` value type containing:
- `string`: The string value used in databases and APIs
- `proto_id`: The stable integer ID used in protobuf messages (never reordered)

The `protos/_generate_enums.py` script uses AST parsing to extract these values
and generates `shakenfist_enums.proto`. This is run automatically by
`_make_stubs.sh` before compiling the proto files.

To add a new enum value:
1. Add the member to the Python enum with the next available `proto_id`
2. Run `tox -e genprotos` to regenerate the protobuf definitions
3. Never change or reuse existing `proto_id` values

### Network operations

Network work is dispatched through queue families with dependency
waiting, exponential back-off, deferred re-queue and a terminal-state
check at dequeue. The dispatcher, its queue families and its error
handling at the queue boundary are documented in
[docs/developer_guide/network_dispatcher.md](docs/developer_guide/network_dispatcher.md).

### REST API surface

Network delete endpoints follow a 202+poll contract, cluster operations
are discoverable through `/clusteroperations/`, and the VDI console
proxy endpoints mint short-lived Ed25519 JWTs. The contracts, the
`redirect_to_network_node` status, and the matching client-python
behaviour are in
[docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md).

### Networking

Shaken Fist uses VXLAN mesh networking:

```mermaid
flowchart TB
    subgraph node1["Node 1"]
        vma["VM A"] --- tap1["veth/tap"] --- br1["br-vxlan"]
    end
    subgraph node2["Node 2"]
        vmb["VM B"] --- tap2["veth/tap"] --- br2["br-vxlan"]
    end
    br1 <-->|VXLAN mesh| br2
```

### Storage

Content-addressable blob storage with replication:

- Blobs are stored by SHA512 hash
- Automatic deduplication
- Configurable replication factor
- Used for disk images, snapshots, etc.

### Object references

Typed relationships between objects are stored in `object_references`
rather than as JSON columns on each object. See
[docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md).

### Logging and log shipping

Daemons log structured JSON via `shakenfist_utilities.logs`, one object
per line. Shaken Fist does not aggregate logs onto a primary node: when
`LOKI_BASE_URL` is configured each daemon ships its own logs to that
operator-provided Loki through an in-process, on-disk-spooled, batched
HTTP push; otherwise it logs to the local systemd journal. See
[docs/operator_guide/logging.md](docs/operator_guide/logging.md).

## Instance Scheduling

The scheduler (`shakenfist/scheduler.py`) is in-process in each `sf-api`
worker; there is no scheduler daemon. It filters candidate hypervisors
against the `node_metrics` table (hard pre-filters: hypervisor role,
CPU/RAM/disk headroom, and hard affinity constraints), scores soft
affinity, sheds load (queue health, disk bandwidth), then ranks by
**load per schedulable thread** in coarse buckets with
headroom-weighted selection so differently sized machines share work
proportionally. Affinity sits between the pre-filters and load
shedding deliberately: a node that cannot fit the instance is never
scored, while a busy node is still one the user asked for, so load
shedding may narrow the winning affinity group but never moves
placement out of it. These stages order and prune the candidate list
from a metrics snapshot up to a minute stale; they are not themselves
the admission decision. The CPU/RAM/disk filters read the same counters
the guard draws down, but only as a cheap prune of the candidates.

Admission is a separate, atomic step. Once the pipeline has picked a
candidate, `Instance.place_instance()` makes one guarded capacity claim
against the `scheduler_node_capacity` counters, in the same database
transaction that writes the placement — so a placement cannot be recorded
without the capacity it consumes. A single shared walk,
`Instance.place_on_candidates()`, is used by both the create path and
the start-redirect operation: a refusal moves it to the next candidate,
and every candidate refusing is the ordinary 507 outcome.

Capacity is reservation-aware: the resources daemon reserves hardware
threads and RAM for the operating system on every hypervisor, and
publishes the schedulable remainder (`cpu_schedulable`,
`memory_reserved_mb`) in `node_metrics`. The pre-filters and the
`/admin/resources` API share the same arithmetic through common helpers.
`CPU_OVERCOMMIT_RATIO` is denominated in vCPUs per schedulable thread
(default 3.0, measured on a CI-dominated cluster).

See [`docs/operator_guide/scheduler.md`](docs/operator_guide/scheduler.md)
for the full pipeline, the configuration knobs, the admission RPCs at the
bottom of it, and how to diagnose a placement decision from audit events.
Atomic reservation-table scheduling was built per
[`docs/plans/PLAN-scheduler-reservations.md`](docs/plans/PLAN-scheduler-reservations.md);
the capacity tables and their reconciler are described under
[Guarded counters for finite resources](docs/developer_guide/database_internals.md#guarded-counters-for-finite-resources).
Placement admission consumes those tables, and per-namespace capacity
claims exist and their ceilings are enforced: a namespace over its claim is
refused with a 403 rather than the 507 of a full cluster. That the
pre-filters above still run in Python is by design, not work the plan left
undone.

## State Machines

Objects follow defined state machines. Key states:

### Instance States
- `initial` -> `preflight` -> `creating` -> `created`
- `created` -> `deleted` (soft delete)
- `created` -> `error` (on failure)

### Network States
- `initial` -> `created`
- `created` -> `deleted`

### Namespace Key States
- `initial` -> `created`
- `created` -> `deleted` (soft delete)

A `NamespaceKey` (`shakenfist/namespace_key.py`) is the credential a namespace
authenticates with, and is a database-backed object owned by its namespace.
There is no error state, because key operations are atomic. Expiry is not a
state: it is enforced when the key is used, and the cluster daemon separately
soft-deletes long-expired keys so that the standard reaper hard-deletes them.

### Trusted Issuer and Mapping Rule States
- `initial` -> `created`
- `created` -> `deleted` (soft delete)

Both follow the `NamespaceKey` recipe. A `TrustedIssuer`
(`shakenfist/trusted_issuer.py`) is a cluster-level record of an external
identity provider whose tokens this cluster will accept, managed through
`/auth/issuers` by the `system` namespace only. A `MappingRule`
(`shakenfist/mapping_rule.py`) is owned by the namespace it targets, managed
under `/auth/namespaces/{namespace}/rules` by that namespace's owner, and hard
deleted with its namespace.

See `docs/developer_guide/state_machine.md` for complete documentation.

## Federated Identity

Two unauthenticated routes trade an externally issued identity token for
Shaken Fist credentials, and a third tells a client how to obtain one. All
are `@api_base.public`, because the caller by definition has no Shaken Fist
credential yet.

`POST /auth/federated` (`shakenfist/external_api/auth.py`) is the workload
exchange: a token, a namespace and a mapping rule name in, one scoped,
expiring `NamespaceKey` out.

`POST /auth/login` is the human one. It takes a token and neither a namespace
nor a rule name, matches it against every live mapping rule bound to the
issuer that signed it, and answers with a *credential set* -- one key per
matching rule, so one person's identity can reach several namespaces in one
request. The expected
`aud` differs between the two: an exchange checks the issuer's `audience`, a
login checks its `client_id`, because an identity token's `aud` is the client
registration it was issued to and the person does not choose it. The set is
capped by `FEDERATION_MAX_LOGIN_CREDENTIALS`, because each key costs a bcrypt
hash and the route is anonymous.

`GET /auth/login` is the metadata a client needs before any of that: which
issuers are login capable and where their authorisation and device endpoints
are. An issuer is login capable only with a `client_id` and at least one of
those endpoints, and one predicate decides it for both the listing and the
mint, so what is advertised is what is accepted.

Those endpoints are learned rather than configured.
`shakenfist/oidc_discovery.py` fetches the provider's OpenID Connect
discovery document when an administrator creates, updates or refreshes an
issuer -- never on a request path and never on a timer. The document is
attacker controlled input until one comparison proves otherwise: its own
`issuer` member must equal the configured `issuer_url` exactly. The fetch is
bounded by a byte cap and a deadline over the whole transfer, because a
response at that path is not necessarily a discovery document at all.

Token validation lives in `shakenfist/federation.py`, which is deliberately
Flask-free: issuer resolution from an unverified `iss`, signature checking
against a `PyJWKClient` cache (one client and one lock per issuer, so an
unreachable provider cannot delay tokens from a healthy one), audience and
lifetime checks, and claim matching against a rule. A token naming a key id
we have not seen forces a JWKS refetch, which is how key rotation is picked
up without configuration, but no more often than
`FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS` — the endpoint is
unauthenticated, so an unrecognised key id is free for a stranger to invent.
See [when an issuer rotates its signing
keys](docs/operator_guide/authentication.md#when-an-issuer-rotates-its-signing-keys).

The endpoint composes these in a fixed order — cheap local rejections before
anything that costs a network round trip — and that order is a security
property rather than a style, asserted by tests.

The JWKS fetch verifies TLS against the system trust store, plus whatever
`FEDERATION_JWKS_CA_BUNDLE` names, for a provider behind a private CA. Those
anchors are added to the system set rather than replacing it —
`ssl.create_default_context(cafile=...)` would replace it, and quietly stop a
public issuer verifying — and nothing else is relaxed: `jwks_uri` must be
`https://`, and there is no skip-verification option.

The rate limit is the dividing line in that order, and only the argument
checks sit above it. Issuer resolution in particular sits *below* it: it scans
the configured issuers and reads state and attributes per row, so although a
cluster only ever has a handful of issuers, leaving that above the meter gave
an anonymous caller a way to multiply one request into database work with
nothing counting it. The rule for anything added to this endpoint is that the
meter goes above whatever touches the database or the network, not merely
above whatever is slow.

Two plain (non-DBO) tables back the abuse resistance, both reaped by the
cluster daemon's `reap_federation_records`:

- `federation_replay` makes an identity token single-use per thing it was
  spent on: a mapping rule for an exchange, a trusted issuer for a human
  login. Its second key column holds whichever applies and keeps the name
  it was created with. The composite primary key does the arbitration, so a
  failing insert *is* the replay detection.
- `federation_rate_limits`, keyed `(source, window_start)`, counts attempts
  per source per minute in the database rather than in the worker, so the
  limit is cluster-wide. The exchange, `GET /auth/login` and
  `POST /auth/login` each count against their own prefixed key, so a burst of
  one cannot throttle the others.

Both fail closed: a database error refuses the exchange rather than being read
as "not seen before" or "under the limit".

The replay record is keyed on the token's `jti` when the issuer supplies one,
and otherwise on a hash of the token's *signed material* — header and payload.
Not the signature: base64url leaves four don't-care bits in the final
character of an RS256 signature and the padding is optional, so one signature
has dozens of spellings which all verify, and keying on the text would have
given an attacker one replay slot per spelling. The signature commits to the
signed material, so an attacker cannot vary it without invalidating the token.

Because the endpoint is unauthenticated, its input bound is enforced in an
`@app.before_request` hook (`limit_federated_body_size`) rather than in the
method. By the time a `flask_restful` method runs, `log_request` has already
parsed the body, so a check there cannot prevent the work it exists to
prevent.

## Configuration

Configuration uses Pydantic with a two-stage bootstrap:

1. **Stage 1**: Environment/file configuration (for the initial MariaDB
   connection or database service gRPC address)
2. **Stage 2**: Cluster configuration stored in MariaDB (loaded after the
   database service is reachable)

Key configuration sources:
- `/etc/sf/config` - Local configuration file
- MariaDB `cluster_config` table - Cluster-wide configuration
- Environment variables (highest priority)

The Kerbside VDI console proxy integration is configured here too, and its
signing key is a `cluster_config` row. The settings, the key's custody and
its rotation are in
[docs/operator_guide/vdi_console_tokens.md](docs/operator_guide/vdi_console_tokens.md).

### Node Identity

Each node has a real UUID (not FQDN-based) stored in MariaDB. The UUID is
persisted locally to `{STORAGE_PATH}/node_uuid` on first run so that
subsequent daemon starts can look up the node directly by UUID rather than
performing an FQDN-to-UUID indirection. The UUID can also be set explicitly
via the `NODE_UUID` config field or `SHAKENFIST_NODE_UUID` environment
variable.

Node UUIDs are used throughout the system:
- **Metrics**: Stored in MariaDB `node_metrics` table (keyed by `node_uuid`), stale after 120s
- **Scheduler**: Returns node UUIDs as placement candidates
- **Instance placement**: `placement['node']` stores the node UUID
- **Operation queues**: Queue paths use node UUIDs
- **Operation schemas**: `node_uuid` field typed as `UUID4`

Note: `BLOB_LOCATION` references in `object_references` still use FQDNs
as the source identifier (separate from node UUID usage).

## API Architecture

REST API built with Flask-RESTful:

```
Client
   |
   v
Operator-provided load balancer / reverse proxy (adds /api/ prefix)
   |  (probes /readyz on port 13000 for readiness)
   v
Gunicorn (port 13000)
   |
   v
Flask app (external_api/app.py)
   |
   +-> /livez    - Liveness probe (unauthenticated, always 200)
   +-> /readyz   - Readiness probe (unauthenticated, 200/503)
   +-> /healthz  - Alias of /readyz
   +-> /auth/* - Authentication endpoints
   +-> /instances/* - Instance management
   +-> /networks/* - Network management
   +-> /artifacts/* - Image management
   +-> /blobs/* - Blob storage
   +-> /nodes/* - Cluster management
```

## Security model

Trust boundaries, the authentication and authorisation model, namespace
isolation, and the VDI console token trust model are documented in
[docs/developer_guide/security_model.md](docs/developer_guide/security_model.md).

## Key directories

- `shakenfist/` - Core package
- `shakenfist/daemons/` - Background services
- `shakenfist/external_api/` - REST API
- `.github/workflows/` - CI workflows
- `.github/exported-config/` - Exported GitHub settings
