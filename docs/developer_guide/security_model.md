# Security model

The trust boundaries Shaken Fist enforces, and the authorisation model
that backs them. The rules below are properties the code is expected to
hold; the ones which exist because a real defect broke them are written
up in [coding_rules.md](coding_rules.md).

- Multi-tenant with namespace isolation
- JWT-based authentication, minted from namespace keys and bound to the
  minting key's nonce so that rotating or deleting a key revokes its
  outstanding tokens immediately
- Namespace keys are database-backed objects with optional expiry, enforced
  when the key is used rather than by a sweep
- Credentials never enter events, which are shipped to syslog and Loki;
  events record the key name, and neither of the two request loggers records
  a body for routes under `/auth`. Both consult one predicate,
  `api_base.handles_credentials()`, and drop the body wholesale rather than
  redacting named fields — a name-based rule leaks the day a route arrives
  whose credential field it has not heard of
- Secret-carrying fields are `pydantic.SecretStr`, so stringifying one
  anywhere yields `**********` and the plaintext comes back only from an
  explicit `.get_secret_value()` call. This covers the namespace key hash
  and nonce, the blob transfer token, and `AUTH_SECRET_SEED`,
  `MARIADB_PASSWORD` and
  `LOKI_AUTH_HEADER`, and complements rather than replaces the structural
  rules above: the request-body rule catches a credential arriving before
  any model exists, and the `sf-queues` startup banner redacts by
  configuration key name because it iterates every option, including ones
  not yet typed. Both leaks closed during this work — that banner, and
  `BlobTransfer.external_view()` publishing a transfer's authorisation
  token into events — were found by querying Loki for the credential
  rather than by review. See
  [`authentication.md`](authentication.md), which also explains why
  assertions about secrets must compare `.get_secret_value()`: both
  obvious alternatives make a leak guard pass while checking nothing
- Every secret the cluster mints for itself comes from
  `shakenfist.util.credentials`, and so from the operating system's
  CSPRNG: `generate()` for a key secret, `generate_internal_secret()`
  for the machinery's own credentials — the blob transfer token and the
  namespace key nonce. Nothing a holder can present as proof is drawn
  from `random_id()`, whose stream is predictable to a reader of enough
  of its other draws, and that is a tree-wide guard rather than a
  convention (see [`coding_rules.md`](coding_rules.md#a-credential-is-minted-from-the-csprng))
- The blob transfer socket is a mesh service, and the mesh is trusted.
  A transfer server binds `NODE_MESH_IP` on an ephemeral port, refuses a
  connection from any address but the requesting node's and then checks
  the bearer token, so reaching it at all means being on the mesh with
  the ability to spoof or occupy a node's mesh address. That is the same
  posture the `sf-database` tier is deployed under (see the [database
  operator guide](../operator_guide/database.md)), and the token is a
  second factor on a private network rather than the only thing between
  a stranger and a blob. It is still a credential, which is why it is
  minted and handled as one
- Some cached static values are secret-bearing and are not `SecretStr`: an
  `instance`'s `ssh_key` and `user_data`, which the API publishes to the
  owning namespace and cloud-init user data routinely fills with
  credentials. The static object cache therefore keeps them in every process
  that reads an instance, which is a secret-lifetime property rather than an
  access-control one, and is bounded: `mariadb.py`'s expiry reap drops the
  cache's reference to an entry within its TTL plus one reap interval rather
  than at the end of the process. That bounds how long the secret is
  reachable, not how long its bytes are in memory: CPython does not zero a
  freed string, so the bytes stay in the process's heap until something
  reuses that memory, and a core dump, a read of `/proc/<pid>/mem` or swap
  can still find them after the reap. Anything else still holding the model,
  such as a response being built from it, keeps it reachable too. Treat a
  core dump of an `sf-api` or `sf-*` process as able to contain any instance
  secret the process has read. The reap bound holds only in a process which reaches a reap call site --
  every `sf-*` daemon through `Daemon.idle()`, and each `sf-api` worker
  through its readiness checker thread -- so a new long-lived process which
  reads instances needs one too. See the cache section of
  [`database_internals.md`](database_internals.md) and issue #3944
- RBAC with admin/user roles
- Network isolation via VXLAN

## Object visibility and the two artifact guards

Namespace isolation is enforced at two different granularities, and the
artifact endpoints are where both are visible.

Listing endpoints filter in the query or in a filter callable —
`namespace_or_shared_filter(namespace, obj)` for artifacts, which admits the
caller's own namespace, any namespace whose trust list names the caller,
`system`, and anything flagged `shared`.

Single-object endpoints cannot filter, because they resolve the object before
they know who is asking. `arg_is_artifact_ref` short-circuits a UUID straight
to `Artifact.from_db` with no namespace filter at all — deliberately, since
system callers legitimately reach across namespaces — so the whole of the
authorization decision rests on the decorator that runs next. There are two:

- `requires_artifact_access` guards the read-only routes (the artifact, its
  events, versions and cluster operations) and calls
  `namespace_or_shared_filter`, the same predicate the listing uses. That
  reuse is deliberate: "appears in the list" and "is readable by UUID" have to
  be one rule, and for as long as they were two copies of a rule they
  disagreed.
- `requires_artifact_ownership` guards everything that mutates, and tests
  `request_namespace() not in [a.namespace, 'system']` — the caller's own
  namespace, or the cluster admin. It consults neither the `shared` flag nor
  the trust list. Sharing publishes an artifact for reading rather than
  transferring it, and a trust is a visibility grant: the operator guide
  introduces it as the system namespace's cross-namespace *sight* on a
  smaller scale, and being able to delete somebody's artifacts is not a
  smaller-scale version of being able to see them. This matches
  `requires_instance_ownership` and `requires_network_ownership`, which have
  always read exactly this way; artifacts were the one object type where
  trust reached past reading.

Creating an object *in* a namespace which trusts you is a different question
and remains allowed — see the `namespace_is_trusted` checks on the artifact
cache and upload routes, and on instance creation. That is the "gifting"
pattern the operator guide's `ci-images` example is built on. It is additive,
the receiving namespace opted in by extending the trust, and nothing it
already had is lost.

Both refuse with `404` rather than `403`, so a refusal does not confirm that
the object exists. Scope enforcement is a separate and earlier gate — a caller
who fails the scope check gets `403` without either decorator running.

### An object's events are as visible as the object

`requires_instance_ownership` guards `GET /instance/<ref>/events` and nothing
further filters it: `object_events_response()` reads the rows and returns them,
with no event-type filter and no per-field redaction. So an event addressed to
an instance is readable by the namespace which owns that instance, and the
decision about who may see a figure has to be taken where the event is written
rather than where it is read.

That is the whole of why the scheduler's capacity denials are evented twice.
The node and the stage go to the instance; the dimensions the guard compared —
a node's own `limit`, `used`, `held` and load, or the cluster's totals net of
every namespace's claims — go to the refusing node, whose events endpoint is
`@caller_is_admin`. The same split is made at each of the three places that
know those figures: the walk's per-candidate refusal, the admission which
refused, and a ground-truth write recorded past a guard. `POST /placement`
draws the same line at read time for the same figures, and
[the coding rule](coding_rules.md#an-event-on-a-tenants-object-is-published-to-the-tenant)
records what happened when the two surfaces disagreed.

A *claim* denial is the exception, and deliberately so. Its figures are the
namespace's own `limit_*`/`used_*` with the request and the shortfall, which is
the namespace's own data rather than the cluster's shape, and
`claim_capacity_error()` already returns them to the caller in the 403 body. So
those travel as `claim_dimensions` on the tenant's copy as well: withholding
them would leave the record and the refusal disagreeing about one fact while
hiding nothing from anybody. `instance.tenant_claim_dimensions()` is the one
place that decides which of the three stages qualifies.

The same split covers the whole of the placement path, not only its
refusals. A decision's per-node working -- each dropped candidate's reason
dict, the affinity scorer's breakdown, the ranking's load detail and the
selection weights -- is published against the node the decision was *made*
on, because a pre-filter drops a candidate before any node is chosen and
there is no refusing node to address it to. One decision therefore stays one
trace on one admin-only event log rather than being scattered across every
candidate. `instance placed`, `instance placement released` and `capacity
counter clamped at zero` split the same way, against the node their
`node_used_*`, `node_expected_demand` and `clamps` are denominated in (issue
5128).

What a namespace still reads is node *identity*: the starting candidate list,
which candidates each stage left standing, and the node its own instance
landed on. Those lists are consecutive, so diffing them attributes each
dropped node to the exact stage which dropped it, and a stage is named for
the dimension it tests -- so the residue is a coarse per-node capacity fact
("node7 was short of idle memory") and not merely "a cluster has other nodes
in it". The figures are what the boundary is drawn around: how short, by how
much, against which limit. That is the same choice the denial split made in
keeping `node` on the tenant's copy, and
[the coding rule](coding_rules.md#an-event-on-a-tenants-object-is-published-to-the-tenant)
records both the reasoning and the test which stops anything else joining it.

### Resolving a name

Guarding a lookup is a separate problem from performing one, and for a name
the two have to agree. `{artifact_ref}` accepts a UUID or a name; a UUID
identifies one artifact, but names are unique only within a namespace, so
resolution needs a scope and the obvious scope — the caller's own namespace —
is narrower than what the caller can see. That gap is visible from outside: a
tenant reads a shared image's name out of `GET /artifacts` and then gets a
`404` asking for it by that name.

`Artifact.from_db_by_ref_visible_to(ref, requestor)` closes it in two phases,
and the ordering carries more weight than the widening:

1. `from_db_by_ref(ref, requestor)`, unchanged, including raising
   `MultipleObjects` when the name is ambiguous inside the caller's own
   namespace. Whatever your own namespace resolves to wins. Without this,
   sharing an artifact called `debian-11` would silently retarget every
   tenant who already had one of their own by that name.
2. Only on a miss, an unscoped query by name filtered through
   `namespace_or_shared_filter` — the same predicate the listing and the read
   guard use. More than one survivor raises `MultipleObjects`, because a
   tenant cannot disambiguate with the `namespace` body field (they may only
   name their own) and picking one would be a guess. The error points at the
   UUID, which is never ambiguous.

Phase one is the fast path and stays free of phase two's per-candidate trust
lookups.

Widening applies to reading only, and the split is expressed as two decorators
over one shared body (`_resolve_artifact_ref`) so the pairing is visible at
each route:

| Decorator | Pairs with | A name resolves to |
|-----------|------------|--------------------|
| `arg_is_visible_artifact_ref` | `requires_artifact_access` | anything you can see, own namespace first |
| `arg_is_artifact_ref` | `requires_artifact_ownership` | your own namespace only |

The split follows the authorization guard, not the HTTP verb — `GET
/artifacts/{ref}/metadata` is ownership-guarded and therefore resolves
narrowly. Either decorator also drops back to the narrow behaviour when the
caller named a namespace in the request body, since that caller asked about
one namespace specifically.

Since `requires_artifact_ownership` no longer honours trust, narrow resolution
mostly agrees with the guard that follows it, and the split is defence in
depth rather than the only thing standing between a name and somebody else's
artifact. It still earns its place twice over. It keeps resolution from
silently following if the guard is ever widened again, and it is observable:
faced with a name matching two artifacts the caller can see but does not own,
the read route must answer `400` and ask which one, while a write route
answers a flat `404` rather than confirming that two exist.

Instances and networks have the same shape in `arg_is_instance_ref` and
`arg_is_network_ref` and have not been widened. Sharing is an artifact-only
concept by design, so only the trust half would apply to them.

### Resolving a url

The same read/write split applies to URLs, and that is the one that went
unnoticed for longer. `Artifact.from_url` filters by
`namespace_or_shared_filter`, so it can return an artifact belonging to
whoever shares with or trusts the caller. Right for a caller which will read
the result; wrong for one which will write to it, because the write is
`add_index` and `add_index` ends in `delete_old_versions`.

| Resolver | Answers | Predicate | Creates |
|----------|---------|-----------|---------|
| `from_url()` | what may I read | visibility | optionally |
| `owned_from_url()` | what may I write to | ownership | never |
| `owned_from_url_or_new()` | as above, target namespace already settled | ownership | yes |

`owned_from_url()` deliberately does not create, because a route which accepts
a caller-nominated namespace has two cases to authorise apart: a trust is
enough to gift a namespace an artifact it did not have, and not enough to
replace what one it already owns resolves to. `owned_from_url_or_new()` exists
for the callers which have no such split — their target namespace is their own
or has already been checked — so they need not restate it. The artifact fetch
and upload routes are the ones which do have the split, and spell it out
deliberately; the resemblance between them is the authorisation, not a
duplication waiting to be factored out.

`owned_from_url()` also passes the namespace to SQL as a query criterion, not
only to the Python predicate. Ownership is a plain equality, and this runs on
the instance create path. The predicate is still there, and has to be: the
object iterator drops a namespace criterion of `system` so that listing as
system sees the whole cluster, so a pushdown standing on its own would turn an
ownership test into no test at all. Visibility cannot be pushed down the same
way — it is a trust graph walk, and narrowing the query to one namespace would
drop the shared and trusted rows `from_url()` exists to find.

Instance creation from a plain URL is where the two verbs meet, and it is
worth knowing why it is not simply the ownership call. Resolving `disk.base`
by ownership alone would give every namespace its own artifact for a shared
image's URL, and `transfer_image` treats an artifact with no versions as
"cluster does not have a copy" — so each namespace would download and store
its own copy of every shared image, which is the opposite of what sharing one
is for. A visible foreign artifact is therefore resolved to a blob and booted
from, exactly as the label, snapshot and upload branches of the same loop
already do, and never fetched into. Read theirs, write only your own.

`Instance.snapshot()` is the fourth write path, and was missed by the original
sweep because that only covered `external_api/` and `operations/`. It is not
reachable across namespaces — the URL carries the instance UUID and the type
filter pins it to `TYPE_SNAPSHOT` — but it resolves by ownership anyway, so
the next artifact type minted against an instance URL does not have to
rediscover the rule. When looking for write paths, grep for the sink
(`add_index`) rather than for callers of the resolver.

## Namespace names are validated on create only

`NAMESPACE_NAME_PATTERN` (`shakenfist/external_api/auth.py`, issue
#4250) is published in the OpenAPI specification and re-checked by a
handler guard, so it holds at every `API_VALIDATION_MODE`. It exists
because the name is rendered verbatim into dnsmasq's configuration
(`dhcp.tmpl` under `shakenfist/deploy/collection/roles/network/files/`),
where a newline injects directives. The guard is create-time only:
the template does not escape the name at render time, and a namespace
created before the guard landed was neither migrated nor re-checked on
use. A deployment which already has a namespace whose name contains a
newline or other dnsmasq-significant character keeps the injection
until that namespace is deleted. Closing this properly means escaping
or re-validating at render time, not widening the create guard. Issue
#4250 is closed; the residual gap is tracked in #5481.

Related: `shakenfist/deploy/apivalidationrollbacktests.py` exercises the
`warn` rollback against a real cluster from the node-lifecycle job,
but not `off`, so `off` mode has no functional coverage (#4253 is closed; the gap is
tracked in #5481).

## Trusts do not outlive the namespace they name

A trust names a namespace by *name*, not by uuid, and namespace names
are reusable: the REST create handler refuses a name whose static row
still exists, but the cluster maintainer hard deletes deleted
namespaces after a delay and that removes the row. A trust which
outlived the namespace it named would therefore be inherited by
whoever created that name next, without the granting namespace acting
or being told — the same hazard `Namespace.hard_delete()` already
removes mapping rules to avoid.

So deleting a namespace revokes every trust naming it. This happens in
two places on purpose:

- `DELETE /auth/namespaces/<namespace>` calls
  `namespace.revoke_inbound_trust()` before it moves the namespace to
  `deleted`. This is the path that matters: the trust goes when the
  namespace does, not whenever the hard delete catches up.
- `Namespace.hard_delete()` sweeps again, as a backstop for a namespace
  which reached a final state by some path that did not revoke.

Only active namespaces are swept. Deleting a namespace requires it to
hold no instances or networks and cascade deletes its artifacts, so a
deleted namespace has nothing left for an inherited trust to expose.

Both revocations are audited: the trusting namespace records
`trust revoked, trusted namespace is gone`, and the namespace being
deleted records which namespaces it was removed from.

Revoking on delete is necessary and not sufficient, because it is
event driven: it only ever fires for a namespace deleted after it was
written, from one of those two call sites. Two more things therefore
hold the invariant up (issue 4829):

- **A trust cannot be granted for a name which does not exist.**
  `POST /auth/namespaces/<namespace>/trust` refuses with a 404 unless
  the namespace named in the body exists and is not deleted, tested
  with the same predicate `arg_is_namespace` applies to the path.
  Without it the hazard simply arrives by the other door — any string
  went into the trust list, and a string with no namespace behind it is
  a name anybody may create.
- **The cluster maintainer reconciles hourly.**
  `scheduled_tasks.reconcile_namespace_trust()` calls
  `namespace.revoke_trusts_naming_missing_namespaces()`, which removes
  every trust entry naming a name no namespace static row carries —
  which is precisely the condition under which the create handler
  will let somebody else take it. It knows nothing about how an entry
  came to be wrong, so it covers residue from before the delete-time
  revocation existed, anything granted before the check above, and any
  future delete path which forgets to revoke. Entries naming an
  existing-but-deleted namespace are left alone: that name is not
  reusable yet, and `hard_delete()` revokes at the moment it becomes
  so. An empty namespace listing is treated as a failed read rather
  than an empty cluster, because the alternative is revoking every
  trust in the cluster when the database tier hiccups.

## A namespace name is rendered into a dnsmasq configuration

A namespace name is not only a lookup key. Every network in the
namespace renders it into that network's dnsmasq conf-file on the
network node, as the value of `domain=`, `local=` and
`dhcp-option=15` (`deploy/collection/roles/network/files/dhcp.tmpl`),
through a `jinja2.Template` with autoescape off. A name carrying a
newline would therefore end one directive and start another of its own
— and dnsmasq runs as root inside the network's namespace, so the
directives it would gain are not cosmetic. Comma, slash and hash all
carry meaning in that file too.

Three things hold that closed, and it takes all three:

- **`POST /auth/namespaces` refuses a name outside
  `constants.NAMESPACE_NAME_PATTERN`.** The pattern is published in the
  OpenAPI specification *and* re-checked with `re.fullmatch()` in the
  handler, because a schema check is rolled back by
  `API_VALIDATION_MODE=warn`/`off` and this refusal must not be
  (issue #4250). It is checked on create alone: every other namespace
  route resolves the name against the database and answers 404, which
  is a stronger check than a format one.
- **`Namespace.new()` refuses the same names**, so the guard covers the
  writer rather than one route. Deliberately after its own existence
  lookup, so a namespace which already carries such a name can still be
  read, and therefore still be deleted.
- **The render substitutes anything left.** A name created before the
  create guard landed was never migrated nor re-checked, so
  `managedexecutable.namespace_safe_for_config()` replaces every
  character outside the set with a hyphen at the point the name enters a
  template (issue 5481). Substituted rather than refused because
  refusing leaves the network with no DHCP server, which is worse than a
  domain suffix that reads oddly; a hyphen rather than a deletion so
  that two names cannot collapse into one rendered domain.

What none of that does is rename the namespaces an upgraded cluster
already holds. The name is the key every object the namespace owns is
filed under, so a rename is not something the cluster can safely do to
itself. `sf-ctl namespace-name-health` reports which active namespaces
have one, and the remedy is an operator's: move the workload into a
conformant namespace and delete the old one.

An instance name reaches the same node by a different file — the DHCP
hosts file and the DNS addn-hosts file, as a record rather than a
directive — and has no published pattern at all. The render drops
commas and line breaks from it (`dnsmasq.CONFIG_RECORD_BREAK`) and
narrows it no further: it is a DNS hostname where a dot is meaningful,
and narrowing it would rename hosts in deployments which already have
such names.

## VDI console token trust model

The Kerbside VDI console proxy integration uses **offline signature
verification**. Shaken Fist is the sole signer: `sf-api` mints short lived
Ed25519 (`EdDSA`) JWTs describing the instance, namespace, audience, expiry,
and a single-use `jti`. The Kerbside proxy is a pure verifier — it holds only
the public key (fetched from `GET /admin/vditokenpubkey`) and never any
private material, so a compromised proxy cannot mint valid tokens. There is
no callback to `sf-api` on the connection hot path.

The private signing key lives in a single `cluster_config` row,
`KERBSIDE_JWT_SIGNING_KEY`, with custody parallel to `AUTH_SECRET_SEED`. The
row holds a newest-first, two-key window of Ed25519 keypairs; rotation
(`sf-ctl rotate-kerbside-signing-key`) prepends a fresh key and trims to two,
so tokens signed by the previous key stay verifiable until the next rotation.
`shakenfist/util/vdi_tokens.py` is the only module that parses the row, and
reads just that row through `mariadb.get_cluster_config_value()`:
`config.load_cluster_config()` withholds a `cluster_config` row from the
daemon environment when its name matches `SECRET_CONFIG_KEY_RE` *and* is not
a declared `SFConfig` field; every other row, declared or not, is still
exported, so a new option reaches a daemon without a code change. The
declared-field test comes first deliberately: `AUTH_SECRET_SEED` matches the
secret pattern via `_SEED$` but is a declared field and must keep being
exported, so a plain "never export a secret" rule would break authentication
cluster-wide. `KERBSIDE_JWT_SIGNING_KEY` is withheld because it matches via
`_KEY$` and is not declared. Both tests are case-insensitive, matching the
case-insensitivity with which pydantic-settings reads the environment: a
lowercase `auth_secret_seed` row is live configuration and keeps being
exported, and a lowercase `kerbside_jwt_signing_key` row is withheld just as
its uppercase twin is ([issue
4702](https://github.com/shakenfist/shakenfist/issues/4702)).

That keeps the private key out of every process's environment, and out of
the privexec children which inherit it. Single-key readers use the keyed
`mariadb.get_cluster_config_value()` / `GetClusterConfig(key_name=...)`
read added for [issue
4096](https://github.com/shakenfist/shakenfist/issues/4096), so neither the
public-key endpoint nor the cluster daemon's scheduled-task stamp reads
pull the row into their process or across the wire any more. The remaining
residue is `load_cluster_config()` itself, which by construction reads the
whole table once at daemon startup (it must see every row to decide what to
export) and filters after receipt.
Per-node `spice_server_cert_subject` (published by `shakenfist/node.py`) is
consumed by Kerbside as the enforced backend `host_subject`. See the
[VDI console tokens operator guide](../operator_guide/vdi_console_tokens.md)
for the operator runbook.
