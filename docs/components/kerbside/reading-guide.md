# Reading Kerbside

An order to read Kerbside's code in, and what to look at in each file.
It is for someone who knows Python and a little Rust, who has read
[index.md](/components/kerbside/index/) and so knows what a SPICE console broker is for,
and who has not read this code before. It starts at the daemon's entry
point, follows a console from discovery through to a relayed session,
crosses into the Rust proxy at the gRPC seam, and ends with the tests
and the tooling.

Each entry says what a file is for, its main types and functions, and
what to look at closely. "Look at" is the part worth slowing down for:
the invariant a file keeps, and the place where a mistake would be
subtle rather than loud. Code is named by symbol, never by line number,
so that this guide can be maintained; `docs-line-references` holds the
rest of `docs/` to the same rule.

Kerbside is two programs that share a database. Read the Python first:
the Rust proxy makes much more sense once you know what the control
plane tells it.

**Review tracking.** `tools/review-tracking.sh next` picks an
unreviewed file at random here rather than in this guide's order --
`.vscode/review-scope.toml` does not set `order = 'listed'` -- so the
two are independent. Use this guide to read and `next` to review.

## Conventions that hold everywhere

Worth knowing before you start, because you will otherwise deduce them
a file at a time.

- **Nothing coordinates by RPC between nodes.** API and proxy nodes may
  be different machines behind a load balancer, so the API cannot reach
  a particular proxy. Cross-node intent -- terminating a session is the
  only one -- is written to MariaDB as a row and polled by each node.
  The daemon-to-proxy gRPC in `kerbside/rpc/` is local to one node,
  over a unix socket, and is not an exception to this.
- **Single quotes, absolute imports, 120 columns.** The lint gate
  refuses `from . import db`. Much of the tree sits nearer 80 columns
  by habit and nothing asks you to reflow it.
- **`log = LOG.with_fields({...})` once**, bound where the subject of
  the work is known, and logged through. Objects go in fields, not in
  the message text.
- **A security-sensitive operation writes an audit event.** If you find
  one that does not, that is a finding rather than a style question.
- **A source's secrets never leave `db.py` by accident.** Every reader
  that can return them takes a keyword-only `include_secrets`, default
  false. Check which one you are calling.
- **Values out of `sources.yaml` are hostile until coerced.**
  `kerbside/util.py` is where that happens, and the reason it exists.

## Two flows worth holding in your head

**Discovery.** `daemon_run` runs a maintenance pass every sixty
seconds. Each pass re-reads `sources.yaml`, builds a driver per source,
calls it, and reconciles what it yields against the `consoles` table:
new rows are added and audited, rows the source no longer lists are
deleted and audited. OpenStack is the exception and has no driver at
all -- its consoles appear at exchange time instead.

**A session.** A user asks their cloud for a console and gets a `.vv`
file naming Kerbside's address and a token. The proxy accepts the TCP
connection, terminates TLS, reads the SPICE link handshake, and asks
the control plane over the unix socket whether the token is good. The
control plane decrypts it, resolves the hypervisor, mints a backend
ticket if the platform needs one, and replies with a `Target` and a
firewall policy. The proxy dials the hypervisor and relays, inspecting
every message against that policy.

## Orientation

Start with the documents, so the code has a shape to hang on.

### [index.md](/components/kerbside/index/) and [proxy-architecture.md](/components/kerbside/proxy-architecture/)

The broker model and the connection flow, then the proxy's internals in
depth. `proxy-architecture.md` is the reference the Rust sections below
lean on; read its *Why the proxy has this shape* and *Connection State
Machine* before `session.rs`.

### `ARCHITECTURE.md`

The component inventory and how data moves between the components. It
is a map rather than a tour: read it for the names, come back to it
when you lose your place.

## The Python control plane

### `kerbside/main.py`

The `click` CLI and the daemon. `cli` is the group; `daemon_run` is the
whole control plane's event loop, and the file's centre.

*Look at* `_parse_sources`, which re-opens `SOURCES_PATH` on every call
and is therefore what makes the console list hot-reloadable, and the
field tuples above it (`_SOURCE_REQUIRED_FIELDS`,
`_SOURCE_OPTIONAL_FIELDS`, `_SOURCE_BOOL_FIELDS`) which are the whole
of what a source entry may contain. Then the maintenance pass: the
order of discovery, cleanup and the reapers
(`_reap_expired_console_tokens`, `_clear_expired_backend_tickets`,
`_reap_expired_sf_token_jtis`, `_reap_session_terminations`) is the
order in which state expires. `_run_rust_proxy` and
`RUST_PROXY_SIGTERM_DEADLINE` are the supervision half; the 15 seconds
there is deliberately longer than the proxy's own 10-second drain.

### `kerbside/config.py`

Pydantic `BaseSettings`, layered over an ini file and the `KERBSIDE_`
environment prefix by `load_ini_settings`.

*Look at* `UNCONFIGURED` and `is_unconfigured`. A secret nobody set
carries a sentinel string, and every guard on an unset secret asks
`is_unconfigured` rather than restating the literal, so they cannot
disagree about whether blank counts. Comparing against the sentinel by
hand is the mistake; a deployment that authenticated with the
placeholder is issue #131.

### `kerbside/util.py`

Logging setup, and the YAML coercions.

*Look at* `_SourcesLoader` and `_SPELLED_TAGS`: the loader refuses
YAML's implicit typing, so `password: 12345` arrives as a string rather
than an int, and `yaml_string`, `yaml_bool` and `yaml_port` do the rest
of the coercion with `YAMLScalarError` on refusal. Then
`escape_control_characters`, which is what keeps a hostile source name
out of a log line.

### `kerbside/sources/base.py` and `kerbside/sources/__init__.py`

`BaseSource` is the driver contract: implement `__call__` to yield
console entries, set `MINTS_TICKETS` and implement
`mint_console_ticket` if the platform issues per-session tickets.
`driver_class` maps a `type:` string to a class.

*Look at* `driver_class`. Both minting paths and the scrape loop
resolve drivers through it, so a class that is not registered there is
never instantiated and nothing says so.

### `kerbside/sources/minting.py`

Ticket minting with a deadline, shared by every driver that mints.

*Look at* `MINT_DEADLINE` against `MINT_STUCK_AFTER`, and what
`MintDeadlineExceeded` and `SourceErrored` mean to the caller: a source
that hangs must not hold a connection open indefinitely, and the
distinction between "slow" and "broken" is what the proxy reports.

### The drivers: `static.py`, `shakenfist.py`, `ovirt.py`, `proxmox.py`

Read them in that order -- simplest first, and each adds one idea.

`StaticSource` reads a list out of `sources.yaml` and yields it: no
control plane at all. `ShakenFistSource` scrapes a cluster with a
`system` credential and fetches the signing keys that
`kerbside/sf_token.py` verifies against (`fetch_signing_keys`,
`refresh_all_signing_keys`). `oVirtSource` adds ticket minting
(`mint_console_ticket`, `get_console_for_vm`) and a per-VM host lookup
-- *look at* how `host_subject` comes out of the host cache, and what
it yields for a VM the engine reports with no host id. `ProxmoxSource`
adds a tunnel: every backend connection is reached through
`spiceproxy`, so *look at* `console_uuid`/`parse_console_uuid` (a
Proxmox identifier is synthesised from the vmid and the SMBIOS uuid)
and `spice_host_subject`.

### `kerbside/db.py`

Every table and every query. SQLAlchemy models with module-level
functions around them; there is no repository layer.

*Look at* the primary keys first. `Console` is keyed on the
`(source, uuid)` pair, and the comment on it says why -- an identifier
is only unique within the source that published it, and a static
source's identifiers are whatever the operator typed. Then
`check_console_target` and the `_check_host`/`_check_port`/`_check_text`
helpers, which are the validation boundary for anything a driver
yields. Then `session_ticket` and `_ticket_reusable`: the reuse window
and `REUSE_MARGIN` decide whether a second channel of one session mints
again or shares. The exceptions at the top (`ReusedToken`,
`ReusedChannel`, `ReusedJti`) are the single-use properties this file
enforces, and each is a security control rather than a consistency
check.

### `kerbside/consoletoken.py`

The `kbt_`-prefixed console token: `generate_token`, `looks_valid`,
`create_token`.

*Look at* `_checksum` and `looks_valid`. The checksum is what lets the
proxy reject a malformed token without a database round trip, so
`looks_valid` is a cheap filter and not an authorization decision.

### `kerbside/sf_token.py`

Shaken Fist's VDI tokens, verified offline with Ed25519 rather than by
calling back to the cloud.

*Look at* `verify_sf_token` and the exception hierarchy under
`SfTokenError`, which is deliberately fine-grained because which
rejections are audited differs by kind. Then the refetch:
`_REFETCH_COOLDOWN_SECONDS` debounces a refetch on an unknown `kid`,
because a key may have rotated -- so verification is offline on the hot
path but not unconditionally offline, which is the distinction a
careless sentence gets wrong.

### `kerbside/localauth.py`

scrypt password hashing for the single local administrator account.

*Look at* `parse`, which raises rather than returning `None` so that a
malformed setting is refused at startup with a reason instead of
becoming a login that can never succeed. The cost parameters are stored
with the hash, so an old hash stays verifiable after they move --
and `MAX_MEMORY` is what stops a hand-edited parameter from costing
256 MiB of memory per login attempt.

### `kerbside/api.py`

Flask-RESTful. The resource classes and the `api.add_resource` block at
the bottom are the surface; read the block first, as a table of
contents.

*Look at* the three token exchanges, which are the only unauthenticated
routes and differ in trust model. `NovaToken` (`/nova-console.vv`)
validates by calling Nova back and is the entire OpenStack
implementation -- there is no `sources/openstack.py`. `SfToken`
(`/sf-console.vv`) verifies a signature offline and deliberately
carries no `@verify_token` decorator. `ConsolesDirectVirtViewer` and
`ConsolesProxyVirtViewer` are the authenticated pair, and *look at* why
their `get` takes `@verify_bearer_token` rather than a cookie: issuing
a `.vv` changes state -- it mints a token, and for a ticket-minting
source replaces the console's SPICE password and drops live sessions --
so the web UI posts with its cookie and the CSRF header instead. Then
`ConsolesTerminate` and `SessionTerminate`, which write a
`session_terminations` row rather than signalling a proxy, for the
reason in the conventions above.

### `kerbside/api/templates/`

Jinja templates for the admin UI. `base.html` is the sfui base every
page extends, and wraps content in `<main id="kb-content">`.

*Look at* that element: every `refresh=True` page morphs a freshly
fetched `#kb-content` onto the live one, so a listener attached to
content inside it accumulates a duplicate on every tick. Delegate from
`#kb-content` or above. Every inline `<script>` and `<style>` carries
`nonce="{{ csp_nonce }}"`; a block without it is silently refused by
the browser, and inline handlers cannot be nonced at all.

## The seam

### `kerbside/rpc/kerbside.proto`

The `KerbsideProxy` service. Read it before either side of it: it is
the contract both the Python servicer and the Rust client are written
against.

### `kerbside/rpc/servicer.py` and `kerbside/rpc/server.py`

`KerbsideProxyServicer` is the Python half. `server.serve` hosts it on
a unix socket.

*Look at* `build_firewall_policy`, which is where Python's ownership of
policy actually lives -- the proxy enforces, and never decides -- and
`CHANNEL_NAME_TO_DISCRIMINANT` beside it. Then `_mint_backend_ticket`
and `TICKET_SLACK`, and the `ProxyControl` stream constants
(`PROXY_CONTROL_HEARTBEAT_SECONDS`, `PROXY_CONTROL_POLL_SECONDS`):
that stream is the last hop of the only path by which a terminated
session's live channels are dropped.

### `kerbside/rpc/contract.py` and `kerbside/proxy_supervisor.py`

`CONTRACT_HASH` is the sha256 of the proto. `proxy_supervisor` finds
the binary (`find_proxy_bin`), checks that hash against it
(`check_contract`), builds its argv (`build_proxy_argv`) and launches
it.

*Look at* `PROXY_ENV_ALLOWLIST` and `build_proxy_env`: the child gets a
filtered environment rather than the daemon's. And note that the
firewall knobs are deliberately absent from `build_proxy_argv` -- they
arrive per connection over gRPC, which is why a policy change needs no
proxy restart.

## The Rust proxy

`rust/kerbside-proxy/`, its own crate. Read
[proxy-architecture.md](/components/kerbside/proxy-architecture/) alongside it.

### `src/main.rs`, `src/listen.rs`, `src/tls.rs`

`Args` is the CLI the supervisor builds; `shared_state` assembles
`SharedState` from it. `listen` binds the two VDI ports and
`tls::load_acceptor` terminates client TLS.

*Look at* `run_insecure` and `handle_insecure`: the plaintext port
reads the client's link message, answers `need_secured` and closes. It
relays nothing, and that is the whole of its job. Then
`drain_in_flight` and `shutdown_signal` in `main.rs` for the 10-second
drain.

### `src/session.rs`

`handle_connection` is the connection's whole life, and `SharedState`
is what every part of it reaches through. `SessionRegistry` holds one
cancellation token per session.

*Look at* `register`/`deregister` and the refcount: one session has
several channels, so the token outlives any one of them, and
`terminate_all` is what the drain uses.

### `src/rpc.rs`

The client side of the seam. `KerbsideRpc::authorize_connection` and
`register_channel`; `AuthzOutcome` is the reply.

*Look at* `ControlStreamUp` and its `Drop`: the metric it sets is how
an operator finds out that a node has lost the stream, which otherwise
looks like nothing at all while that node goes on relaying sessions the
API has terminated.

### `src/backend.rs`

The hypervisor leg. `run` and `dial` pick between two shapes.

*Look at* this file before writing any sentence about backend TLS, and
read `tools/lint/check-backend-tls-claims.py`'s docstring with it: a
direct target is dialled on its plaintext port first and escalates only
on `is_need_secured` with a secure port to escalate to
(`connect_direct`); `secure_port_only` is the exception; and
`build_config` maps an empty `host_subject` or `ca_cert` to `None`,
so pinning happens only when the source supplied a subject. A tunnelled
target is dialled once, TLS only, and refused without a subject. Five
consecutive documentation phases got this wrong, which is why there is
a CI guard.

### `src/relay.rs`, `src/policy.rs`, `src/allowlist.rs`

`relay::run` and `pump` move bytes; `Policy::inspect` is consulted for
every framed message before it is forwarded, and `allowlist::classify`
is the per-channel, per-direction message-type table.

*Look at* `Verdict` and `EnforcementMode`: warn-only downgrades every
blocking verdict to forward-and-log, which is how a deployment is
validated against its real traffic before enforcing. Then `MsgClass`
and `is_common_base` in `allowlist.rs` -- the channels with no modeled
grammar are denied at the channel gate rather than by message type, and
knowing which is which is the difference between a grammar bug and a
policy decision.

### `src/limits.rs`, `src/caps.rs`, `src/ackwindow.rs`, `src/metrics.rs`

`PreauthLimiter` bounds admission before authorization, globally and
per address, and refuses; the session cap is taken after authorization
and queues. *Look at* `try_admit` and `Refusal` and keep that
asymmetry in mind -- it is what stops an unauthenticated peer pinning
the session cap by stalling.

`caps.rs` is capability negotiation between the client's offer and the
backend's: `backend_common_caps` and `backend_channel_caps` are where
Kerbside decides what to pass through. `ackwindow.rs` is display-channel
flow control. `metrics.rs` is the Prometheus surface, served on its own
address because it is unauthenticated.

### `src/transcode/`

The experimental transcoding display channel, built only with the
`transcode` cargo feature and never in a release wheel. Read it last,
or not at all on a first pass: nothing else depends on it. `mod.rs`,
`geometry.rs`, `switch.rs` and `updates/` are the bulk of it, and
[proxy-architecture.md](/components/kerbside/proxy-architecture/#transcoding-the-display-channel-experimental)
is the design.

## Tests

`kerbside/tests/unit/kerbside/` tests what an operator runs;
`kerbside/tests/unit/tools/` tests the development and CI machinery,
and the split is enforced. `kerbside/tests/functional/` needs a
database. Rust tests are `#[cfg(test)]` modules at the foot of each
file.

Read the test names before the test bodies: they are usually the
clearest statement of what the code promises. `test_docs_links.py` and
`test_check_backend_tls_claims.py` are worth knowing about specifically
-- they are why a dangling documentation link and an overstated TLS
claim fail CI rather than review.

[testing.md](/components/kerbside/testing/) is the authority on the lanes, the CI tiers
and what gates a pull request.

## The rest

A map of what remains rather than a sequence.

- `tools/` -- one directory per job, indexed in
  [`tools/README.md`](https://github.com/shakenfist/kerbside/blob/develop/tools/README.md).
  The end-to-end lane drivers (`sf-e2e/`, `ovirt-e2e/`, `proxmox-e2e/`,
  `direct-qemu/`, `kolla-e2e/`) are the most code; `lint/`, `audit/`,
  `release/` and `ci/` are the gates.
- `ansible/` -- the deployment collection, including the systemd units
  that decide how Kerbside runs and with which privileges.
- `tempest-plugin/` -- the Tempest tests the OpenStack lane runs.
- `demo/` -- the compose stack, and the worked example
  [installation.md](/components/kerbside/installation/#try-it-the-demo-stack) walks
  through.
- `loadtests/`, `docs/performance/` -- the measurement rigs and what
  they found.
