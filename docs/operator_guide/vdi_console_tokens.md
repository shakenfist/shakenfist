# VDI console tokens (Kerbside integration)

Since v0.8, Shaken Fist can hand a user a proxied graphical console instead
of requiring direct network access to the hypervisor. Rather than exposing
the raw SPICE port, Shaken Fist mints a short lived, cryptographically
signed token and points the user's viewer at a
[Kerbside](/components/kerbside/) proxy, which validates the token and
relays the SPICE session on the user's behalf.

This page is the operator runbook for that integration: what it is, how to
enable it, how the signing key is stored and rotated, and how the per-node
certificate subject flows through to the proxy. The user-facing side (how a
person actually opens a console) lives in the
[consoles user guide](/user_guide/consoles/).

## What the integration does

When a user requests a proxied console, `sf-api` mints an Ed25519 JSON Web
Token (JWT, algorithm `EdDSA`) describing the instance, the requesting
namespace, and an expiry. It returns a URL of the form
`<KERBSIDE_URL>/sf-console.vv?token=<jwt>`. The user's viewer fetches that
URL from Kerbside, which:

* verifies the token's signature **offline** against the public key Shaken
  Fist publishes — there is no callback to `sf-api` on the connection hot
  path;
* checks the audience, expiry, and single-use identifier (`jti`); and
* proxies the SPICE session to the correct hypervisor, pinning the backend
  certificate subject to the value Shaken Fist published for that node.

The trust model is therefore **offline signature verification**: Shaken
Fist is the sole signer, Kerbside is a verifier that never holds private
key material, and a compromised proxy cannot mint valid console tokens.

???+ note

    Two unrelated `KERBSIDE_*` configuration namespaces exist and must not
    be conflated. `KERBSIDE_URL` and `KERBSIDE_TOKEN_DURATION` described on
    this page are **Shaken Fist cluster configuration** (set via
    `SHAKENFIST_`-prefixed environment, `cluster_config`, or `sf-ctl`). The
    Kerbside proxy daemon has its own, separate `KERBSIDE_`-prefixed
    environment variables (documented in the
    [Kerbside configuration page](/components/kerbside/configuration/)),
    such as `KERBSIDE_SF_CONSOLE_TOKEN_AUDIENCE`. When you see a
    `KERBSIDE_*` name, check which side owns it.

### Why a signed token rather than a callback

This is not how the other clouds Kerbside proxies do it, and the
difference is worth knowing because it is what makes the integration
resilient. OpenStack hands Kerbside an opaque token and Kerbside calls
Nova back to validate it, which means no new console can be opened
while Nova's API is unavailable, and Nova must persist every token it
issues. Shaken Fist signs instead, which it can do and Nova cannot,
because the same project owns both sides: asymmetric signing lets
Kerbside hold only a public key, and the validation is arithmetic
rather than a request. The practical consequences for you are that
`sf-api` can be down, restarting or rolling while consoles continue to
open, and that Shaken Fist stores nothing per token -- it mints and
forgets, keeping only an audit event.

Three other arrangements were considered and rejected, and each
rejection is a property you can rely on:

* **Shaken Fist pushing each issued token to Kerbside**, so Kerbside
  could still validate locally. That inverts the dependency: Shaken
  Fist would need Kerbside credentials and reachability, and a console
  would fail whenever Kerbside's control plane was briefly
  unreachable even though its data plane was fine. Signing gets local
  validation without any channel between the two at mint time.
* **Shaken Fist writing the proxy `.vv` itself**, skipping the
  exchange. The SPICE password field is too small to carry a JWT --
  Kerbside's 48-character session tokens exist precisely because of
  that -- and Shaken Fist would have to know Kerbside's CA, ports and
  proxy host subject to author the file, which smears Kerbside's TLS
  identity into Shaken Fist's configuration. Kerbside stays the author
  of its own `.vv`, as it is for Nova, so a Kerbside you re-key or move
  needs no Shaken Fist change.
* **Per-console access control inside Kerbside**, mapping Kerbside's
  own users to consoles. That duplicates Shaken Fist's identity model
  in a second database which must be kept in sync, against an identity
  layer which is one coarse group with no relationship to Shaken Fist
  namespaces. Authorisation belongs to the cloud that owns the
  instance, which is why the only check that matters is the same
  instance-ownership check the direct console path applies.

A corollary of the last point is worth stating plainly, because it is a
surface and not an oversight: the token path is per-instance
authorisation, but Kerbside's own operator interface is not. Anyone in
Kerbside's access group can still mint a session for any console
Kerbside has scraped, and the cluster-wide scrape means that is every
instance in the cluster. That path is the operator break-glass and it is
audited on the Kerbside side. If you need it narrower, the control is in
Kerbside rather than here.

## Enabling the integration

The integration is **disabled by default**: `KERBSIDE_URL` is empty, and
every mint request returns HTTP 404 while it stays empty. Instances still
offer the direct-to-hypervisor console described in the
[consoles user guide](/user_guide/consoles/); enabling this integration only
adds the proxied path.

!!! note

    The collection can deploy Kerbside itself onto hosts in an optional
    `kerbside` inventory group, using the `shakenfist.kerbside` collection
    from Kerbside (see [Installation](installation.md)); if you
    deploy it some other way, see the
    [Kerbside component documentation](/components/kerbside/). Either way the
    collection handles the Shaken Fist side: the URL, the token duration, the
    signing key and the Kerbside credential, as below.

To enable it, set `KERBSIDE_URL` to your Kerbside deployment's public base
URL. For a cluster deployed with the collection, set the `kerbside_url`
variable in your `group_vars/all.yml` (see [Installation](installation.md)),
which renders it into every node's `/etc/sf/config`:

```yaml
kerbside_url: https://kerbside.example.com
```

Setting it also makes the deploy ensure the console token signing key exists
(see [Signing key custody](#signing-key-custody)). The optional
`kerbside_system_key` variable mints the credential Kerbside uses to talk to
Shaken Fist (see [The Kerbside credential](#the-kerbside-credential)).

To have the collection deploy Kerbside as well, put hosts in the optional
`kerbside` inventory group and set the further variables described in
[Installation](installation.md). For a Kerbside you deploy some other way, see
[Running Kerbside beside a cluster](kerbside.md#bring-your-own) and Kerbside's
[console sources page](/components/kerbside/console-sources/#shaken-fist).

For a cluster not deployed with the collection, use `sf-ctl` instead (a
`cluster_config` value overrides the rendered file at process start):

```bash
sf-ctl set-config KERBSIDE_URL https://kerbside.example.com
```

!!! warning "Do not set these in both places"

    A `cluster_config` row overrides `/etc/sf/config`, so a `KERBSIDE_URL` or
    `KERBSIDE_TOKEN_DURATION` row which differs from the variable would make
    every daemon ignore it. When `kerbside_url` is set, the collection deploy
    therefore stops, before it writes anything, if either row exists with a
    different value, or if `extra_config` sets either name. The message names
    the fix: remove the row with `sf-ctl unset-config KERBSIDE_URL` (or
    `KERBSIDE_TOKEN_DURATION`) and deploy again, relying on the variable. A row
    equal to its variable does not stop the deploy; it is reported as a warning
    and can be removed the same way. An `sf-ctl` older than the collection
    shows the row as `<redacted>`, which the deploy treats as different. Row
    names are case-insensitive, so a `kerbside_url` row, or a lower-case
    `extra_config` entry, is caught too.

`KERBSIDE_URL` is both the base for the returned console URL and the token
**audience** (`aud`) claim. Kerbside's expected audience — its own
`SF_CONSOLE_TOKEN_AUDIENCE`, or a value derived from its `PUBLIC_FQDN` if
that is unset — must equal this string exactly, or verification fails.

Optionally set `KERBSIDE_TOKEN_DURATION`, the lifetime in seconds of a
minted token. It defaults to 300 seconds (five minutes), which is ample for
a viewer to redeem the URL. With the collection, set the
`kerbside_token_duration` variable, which must be positive and is rendered
only alongside `kerbside_url`. Otherwise:

```bash
sf-ctl set-config KERBSIDE_TOKEN_DURATION 300
```

Both values are read from cluster configuration at `sf-api` start, so change
them before (or restart `sf-api` after) enabling the integration.

## Signing key custody

The private key that signs console tokens lives in a single
`cluster_config` row named `KERBSIDE_JWT_SIGNING_KEY`. Treat its custody the
same way you treat `AUTH_SECRET_SEED`: it is cluster-wide secret material,
and anyone who can read it can mint console tokens for any instance.

The stored value is a small JSON document holding the active key id and a
newest-first list of Ed25519 keypairs (private and public PEM). Because the
configuration name ends in `_KEY`, `sf-ctl show-config` redacts it by
default; never pass `--show-secrets` where the output could be logged, and
never print or event private key material.

The row is also excluded from the cluster configuration Shaken Fist exports
into each daemon's environment at startup. A row is withheld when its name
looks like a secret and it is not a declared configuration option; ordinary
rows, including options this release does not know about, are still exported.
So the signing key no longer sits in every daemon's `/proc/<pid>/environ` on
every node, and is no longer inherited by the processes privexec spawns.
Nothing an operator does turns that off.

It is worth being precise about what that does and does not buy, because the
distinction matters if you are reasoning about blast radius. Shaken Fist
reads cluster configuration a whole table at a time, so the key is still
sent to every daemon at startup and to the cluster daemon on each
maintenance pass — it is simply no longer *retained* in their environment.
An attacker who can read a daemon's memory is therefore not shut out by this
change; one who can read its environment, or the environment of a command
privexec ran, now is.

Shaken Fist never creates the key lazily while minting: until it exists, the
`vdiconsoleproxy` endpoint returns HTTP 500 naming the command to run below.
A deploy with the collection ensures the key whenever `kerbside_url` is set.
It does so in the cluster configuration play, which runs before the plays that
restart daemons, so an `sf-api` restarted with `KERBSIDE_URL` set always finds
a key behind it. It creates the key if it is absent and otherwise changes
nothing.

For a cluster not deployed with the collection, provision it explicitly before
the first console is opened — for example so you can publish the public key to
Kerbside before anyone opens a console — with the idempotent:

```bash
sf-ctl ensure-kerbside-signing-key
```

This prints whether it created a key or found one already stored, the active
key id and how many keys are published; it never prints private material and
does nothing if a key already exists. If the stored key cannot be read -- the
database is unreachable, say -- it exits non-zero rather than minting a
replacement key over the stored set, which would invalidate every in-flight
console token.

!!! warning "Provision the key before upgrading a cluster Kerbside already scrapes"

    Do this *before* you roll the daemons, if Kerbside is already
    configured with this cluster as a console source. A collection deploy
    with `kerbside_url` set already does, in that order; otherwise run the
    command above yourself.

    Until the key exists, `GET /admin/vditokenpubkey` returns HTTP 404.
    **Kerbside v0.5.0 and earlier** treat that failure as making the whole
    source unusable: the scrape is abandoned before it enumerates any
    consoles, and the cleanup pass that follows then removes every console
    Kerbside had previously recorded for this cluster. That deletes the
    direct and proxy console routes too, not only the token-based ones, so
    users lose consoles which have nothing to do with this feature.

    Provisioning the key first avoids it entirely. If you have already hit
    it, provision the key and let Kerbside scrape again — the inventory is
    rebuilt from Shaken Fist, so the loss is an outage rather than
    permanent damage.

    **Kerbside v0.6.0 fixes this**, in two parts. A missing key is
    downgraded to "this source has no token consoles yet" rather than
    failing the source
    ([kerbside#412](https://github.com/shakenfist/kerbside/pull/412)), and
    the cleanup pass no longer removes consoles belonging to a source it
    did not successfully enumerate
    ([kerbside#413](https://github.com/shakenfist/kerbside/pull/413)). The
    second half matters on its own: before it, *any* early exit from a
    scrape — an unreachable cluster, an error fetching the cluster CA —
    deleted that source's consoles, whether or not tokens were involved.
    On v0.5.0 and earlier, provision the key before you upgrade.

## The Kerbside credential

Kerbside's Shaken Fist source authenticates to the cluster with a key in the
system namespace, using the username `system`. This is separate from the
signing key: the signing key lets Shaken Fist mint tokens, the credential lets
Kerbside read the cluster's consoles and fetch the public keys below. Enter
the same value as the password when you configure the source in Kerbside (see
the [Kerbside console sources page](/components/kerbside/console-sources/)).

With the collection, set `kerbside_system_key` (a secret; at least 16
characters, different from `system_key`, and only valid with `kerbside_url`).
The deploy mints it as the `kerbside` key in the system namespace on every
run, the same way `system_key` is minted as the `deploy` key. Each mint issues
a new nonce, which Kerbside's client absorbs with one re-authentication, so
Kerbside is not disturbed.

* **Rotate** it by changing the variable and deploying, then update the
  value in Kerbside's source configuration.
* **Removing** the variable does not delete the key, because a secrets file
  which failed to decrypt looks the same as a removed variable. Revoke the
  credential explicitly:

  ```bash
  sf-client namespace delete-key system kerbside
  ```

Clusters not deployed with the collection create the key by hand, on a
database node, the same way the deploy does -- on stdin, so the key never
appears in the process table or shell history, and with the same scopes, so
the credential can read the whole cluster but cannot change it:

```bash
sf-ctl bootstrap-system-key --key-from-stdin \
    --scope cluster-admin --scope admin.read --scope node.read \
    --scope instance.read kerbside < kerbside-key-file
```

Those four scopes are least privilege for what Kerbside reads: `cluster-admin`
for the administrative axis, `admin.read` for the CA and the public signing
key, and `node.read` and `instance.read` for the console list. Omitting
`--scope` altogether records no scopes, which is a wildcard -- a full
cluster-administrator key, as every key minted before 0.8 is. Clusters
upgrading from 0.7 should re-mint the `kerbside` key with the scopes above.

The list is least privilege for the Kerbside releases
`examples/_shared/requirements.yml` pins, which read four endpoints and no
more. A Kerbside which read a fifth would be answered `403` by this
credential, with the scrape failing and the console list going stale, so the
merge-queue Kerbside lane mints a key with exactly these scopes and completes
a whole scrape with it -- the CA, the public signing key, the node list and
the cluster-wide instance list. If you run a Kerbside newer than the pinned
range and its source reports errors, check its logs for a `403` before
widening anything: the fix is the scope the new endpoint derives, not
`--scope` removed.

## Publishing the public keys

Kerbside verifies tokens with the **public** half of the signing key, which
Shaken Fist serves to any authenticated caller at
[`GET /admin/vditokenpubkey`](https://openapi.shakenfist.com/#/admin/get_admin_vditokenpubkey).
The response is the active key id and every currently published public key:

```json
{
    "active_kid": "3f2a9c1e",
    "keys": [
        {
            "kid": "3f2a9c1e",
            "alg": "EdDSA",
            "public_pem": "-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----\n",
            "created": 1789000000
        }
    ]
}
```

It returns HTTP 404 until a signing key exists (run
`sf-ctl ensure-kerbside-signing-key` first). Kerbside fetches this endpoint
to learn the verification keys; a token is accepted if it is signed by
**any** published key, which is what makes rotation safe.

## Rotation runbook

Rotation publishes a fresh signing key while keeping the previous one
verifiable, so a rotation never invalidates tokens that are still in flight.
The stored key list is a **two-key window**: rotation prepends a new key,
marks it active, and trims the list to the two newest entries.

To rotate:

```bash
sf-ctl rotate-kerbside-signing-key
```

This prints the new active key id and the published key count (which is 2
after the first rotation). New tokens are signed only with the active key;
tokens signed by the previous key still verify because Kerbside accepts any
published key.

!!! warning

    Do not rotate more often than `KERBSIDE_TOKEN_DURATION`. Each rotation
    drops the third-oldest key from the two-key window, and any token signed
    by a dropped key immediately becomes unverifiable. Waiting at least one
    token lifetime between rotations guarantees every in-flight token was
    signed by a key that is still published. Rotating twice in quick
    succession can strand live sessions.

!!! note

    Run the signing-key commands (`ensure-kerbside-signing-key`,
    `rotate-kerbside-signing-key`) one at a time. Both perform an unlocked
    read-modify-write of the `KERBSIDE_JWT_SIGNING_KEY` cluster config, so two
    running concurrently could lose one write and strand a key that should
    still be published. These are manual, infrequent operator actions, so
    serialising them is trivial — just don't fire two at once.

A safe cadence is therefore: rotate, wait for Kerbside to refresh its
published keys and for at least `KERBSIDE_TOKEN_DURATION` to elapse, then
rotate again if needed.

## Host subject enforcement

Kerbside pins the backend it connects to by certificate subject, so a
misdirected or spoofed hypervisor address cannot silently receive a session.
The subject it enforces for a given node is the value Shaken Fist publishes
as that node's `spice_server_cert_subject` attribute.

Each hypervisor reads its own SPICE server certificate at node-observation
time and publishes the parsed subject (for example
`C=US,O=Shaken Fist,CN=hv1`). Nodes without a SPICE server certificate — a
non-hypervisor node, or a hypervisor whose certificate is missing or
unreadable — publish nothing, which leaves host-subject enforcement disabled
for that backend rather than breaking the node. Kerbside consumes this value
during its cluster-wide scrape and uses it as the connection `host_subject`.
See the
[Kerbside console sources page](/components/kerbside/console-sources/) for
the proxy-side view.

There is a second way to publish nothing, and it is easier to hit on your
own PKI than on the one the deployer builds: Shaken Fist can only render a
subject whose every attribute has a SPICE host-subject short name (`C`,
`ST`, `L`, `O`, `OU`, `CN`, `DC`, `emailAddress`). A subject qualified with
anything else — a `serialNumber`, a custom OID — cannot be rendered exactly,
and a partial rendering would wrongly reject the backend, so the node
publishes nothing and enforcement is disabled for it. If your CA issues such
subjects this happens on every node at once. It is not silent: each node
logs a warning naming the offending attribute and its OID once per episode
rather than once per read — a certificate which is repaired and later
regresses warns a second time, because that recurrence is the event you
need to see. Grep your logs for `no SPICE host-subject short name` if
`spice_server_cert_subject` is unexpectedly absent from a node in
`GET /nodes`.

A certificate with an empty subject — a SAN-only certificate, which some
modern CAs issue by default — has nothing to pin and is treated the same
way: nothing is published, enforcement is disabled for that node, and the
node logs `empty subject`.

## Related pages

* [Consoles (user guide)](/user_guide/consoles/) — how a user opens a
  proxied console.
* [Installation](installation.md) — where `extra_config` and cluster
  variables are set.
* [Running Kerbside beside a cluster](kerbside.md) — where to place Kerbside,
  the network it needs, and load balancing.
* [Kerbside component documentation](/components/kerbside/) — the proxy,
  its console sources, and its own configuration.
* [`GET /admin/vditokenpubkey`](https://openapi.shakenfist.com/#/admin/get_admin_vditokenpubkey)
  and
  [`GET /instances/{instance_ref}/vdiconsoleproxy`](https://openapi.shakenfist.com/#/instances/get_instances__instance_ref__vdiconsoleproxy)
  in the API reference.
