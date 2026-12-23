# Ansible modules

Shaken Fist ships native Ansible modules for orchestration of cloud
resources as part of the `shakenfist.shakenfist` collection:
`sf_namespace`, `sf_network`, `sf_instance`, `sf_snapshot` and `sf_claim`.
Earlier releases shipped the modules as bash shims that redirected to the
command line client; those shims have been removed, and this documentation
covers the native collection modules.

## Installation

Install the collection and the Shaken Fist client SDK on your Ansible
control node:

```bash
ansible-galaxy collection install shakenfist.shakenfist
pip3 install shakenfist-client
```

The modules import the `shakenfist_client` python SDK and call the Shaken
Fist REST API directly — they do not shell out to `sf-client`, and the
control node never needs the Shaken Fist server package installed.

`sf_claim` needs a newer client than the other modules do, and some of its
features need one which is not released yet. See
[Shaken Fist client versions](#shaken-fist-client-versions) for which
client carries which verbs. The module checks the client for the verbs it
needs and fails naming the one it could not find, rather than raising an
`AttributeError`. Every other module works with the released client.

???+ note
    This example installs the Shaken Fist client in the system pip so that it
    is globally available to all Ansible users. The system pip is protected on
    modern Linux distributions, and you may need to include the
    `--break-system-packages` flag if your chosen Linux distribution does not
    package the Shaken Fist client, or install into a virtual environment and
    point `ansible_python_interpreter` at it.

    You'll know you need to do this if you see an error like this:

    ```bash
    $ sudo pip3 install shakenfist-client
    error: externally-managed-environment

    × This environment is externally managed
    ╰─> To install Python packages system-wide, try apt install
        python3-xyz, where xyz is the package you are trying to
        install.

        If you wish to install a non-Debian-packaged Python package,
        create a virtual environment using python3 -m venv path/to/venv.
        Then use path/to/venv/bin/python and path/to/venv/bin/pip. Make
        sure you have python3-full installed.

        If you wish to install a non-Debian packaged Python application,
        it may be easiest to use pipx install xyz, which will manage a
        virtual environment for you. Make sure you have pipx installed.

        See /usr/share/doc/python3.11/README.venv for more information.

    note: If you believe this is a mistake, please contact your Python
    installation or OS distribution provider. You can override this, at
    the risk of breaking your Python installation or OS, by passing
    --break-system-packages.
    hint: See PEP 668 for the detailed specification.
```

## Shaken Fist client versions

This is the one place which says which `shakenfist-client` release carries
which verbs. Everywhere else in the collection's documentation points here.

| Client verbs | Carried by |
|--------------|------------|
| `get_namespace_claims`, `create_namespace_claim`, `update_namespace_claim` and `delete_namespace_claim`, which `sf_claim` uses to hold a claim | 0.8.4 or later |
| `create_instance(timeout=)`, which `sf_instance` probes for | 0.8.4 or later |
| `retry_transient_capacity` on `Client` | 0.8.4 or later |
| `get_namespace_claim_holds`, `book_namespace_claim_holds`, `release_namespace_claim_hold` and `create_instance(hold=)`, which `sf_claim` uses for `shapes:` and `sf_instance` for `hold:` | **No release yet.** They are on client-python's `develop` branch, and 0.8.5, the latest release, does not have them. |

A control node which needs the verbs in the last row installs the client from
git until a release carries them:

```bash
pip3 install git+https://github.com/shakenfist/client-python@develop
```

which is how the Shaken Fist CI conductor installs it. A control node which
does not use `shapes:` or `hold:` needs only the released client.

## Referencing the modules

Reference the modules from your playbooks by their fully-qualified
collection name (FQCN), for example `shakenfist.shakenfist.sf_network`.

## Authentication

Every module accepts three optional connection parameters: `api_url`, a
key, and an identity naming the namespace to authenticate as. Supply all
three and they are used verbatim. Supply none and the module
auto-discovers credentials from the environment and `sfrc` /
`~/.shakenfist` / `/etc/sf/shakenfist.json` exactly like the `sf-client`
command line client does (see
[Authentication and Namespaces](../developer_guide/authentication.md)).

Supplying `api_url` or `key` without the full set is an error. There is
nothing sensible a module can do with half a connection: the values
cannot be used on their own, so falling back to discovery would point the
play at whatever cluster the control node happens to be configured for
while the playbook says otherwise. Failing is the only honest answer.

Which parameter carries the identity, and whether it may be supplied on
its own, depends on the module:

| Module | Identity parameter | Identity alone |
|---|---|---|
| `sf_claim` | `auth_namespace` | An error |
| `sf_namespace` | `namespace` | An error |
| `sf_snapshot` | `namespace` | An error |
| `sf_instance` | `namespace` | Allowed |
| `sf_network` | `namespace` | Allowed |

In `sf_instance` and `sf_network`, `namespace` does double duty: as well
as naming the identity it names the namespace the instance or network
belongs to, and it is passed to the API as such. Supplying it alone
therefore means something — "work in this namespace, and find the
credentials the usual way" — and is how the deployment playbooks have
always called these modules.

In the other three it is an identity and nothing else. `sf_namespace`
acts on `name`, `sf_snapshot` on `instance_uuid`, and `sf_claim` uses
`namespace` for the namespace the claim covers, which is why its identity
parameter is renamed to `auth_namespace` in the first place. Supplying
the identity alone in these modules says only "authenticate as this",
which is precisely the instruction discovery would discard, so it is
held to the same all-or-nothing rule as `api_url` and `key`.

Each module checks this rule as soon as Ansible has parsed the task's
arguments, before it does anything else -- including the `--check` paths
that return without ever needing a client. A `--check` run therefore
reports the same failure a real run would, rather than reporting success
for a task that fails as soon as it is run in earnest.

A parameter supplied as an empty string counts as not supplied. A
playbook writing `api_url: "{{ sf_url | default('') }}"` against unset
inventory therefore auto-discovers rather than failing, which is the same
thing it would do had the parameter been omitted; use `omit` if you want
to say that explicitly. Mixing the two -- one of the three empty and the
others set -- is a partial set, and fails.

## Namespaces

### Parameters

| **Parameter** | **Comments** |
|---|---|
| name<br/>*string* | The name of the namespace. This must always be specified. |
| state<br/>*string* | The state of the resource. Valid states are `present` or `absent`, defaults to `present`. |
| api_url<br/>*string* | The base URL of the Shaken Fist API, for example `http://sf-1:13000`. Optional: when it is not supplied the module discovers the API from the environment and `sfrc` exactly like the `sf-client` CLI. `api_url`, `namespace` and `key` must be supplied together or not at all -- see [Authentication](#authentication). |
| namespace<br/>*string* | The namespace to authenticate as. In this module it names the identity and nothing else -- the resource acted on is named by `name` -- so it may not be supplied on its own: alone it would say only "authenticate as this", which is exactly the instruction credential discovery would discard. See [Authentication](#authentication). |
| key<br/>*string* | The key to authenticate with. Optional, and carries the same all-or-nothing rule as `api_url` -- see [Authentication](#authentication). |

### Return value

Unless an error is experienced the full REST API information for the namespace is
returned in a dictionary element called `meta`. An example returned dictionary is:

```python
{
    "changed": true,
    "failed": false,
    "log": [...],
    "meta": {
        "keys": [],
        "metadata": {},
        "name": "ci-003-peephie6Oo",
        "state": "created",
        "trust": {
            "full": [
                "system"
            ]
        },
        "version": 5
    },
    "msg": null
}
```

### Examples

Create a namespace:

```yaml
- name: Create a namespace
  shakenfist.shakenfist.sf_namespace:
    name: "{{ namespace_name }}"
    state: present
```

Delete a namespace:

```yaml
- name: Delete the namespace
  shakenfist.shakenfist.sf_namespace:
    name: "{{ namespace_name }}"
    state: absent
```

## Networks

### Parameters

| **Parameter** | **Comments** |
|---|---|
| dhcp<br/>*boolean* | Whether to provide DHCP services on the network. Defaults to `true`. Changing this value from what is present in the Shaken Fist cluster if the network already exists implies re-creation of the network. |
| dns<br/>*boolean* | Whether to provide DNS services on the network. Defaults to `false`. Changing this value from what is present in the Shaken Fist cluster if the network already exists implies re-creation of the network. |
| name<br/>*string* | The name of the network. Either `name` or `uuid` must be included in all requests. When both `name` and `uuid` are specified, `uuid` is used for existing resource lookups. If a network is identified by its `uuid`, then the network will be recreated if you specify a `name` which does not match the network in the Shaken Fist cluster. |
| nat<br/>*boolean* | Whether to provide NAT services on the network. Defaults to `true`. Changing this value from what is present in the Shaken Fist cluster if the network already exists implies re-creation of the network. |
| netblock<br/>*string* | The IP block for the network, for example `10.0.0.0/24`. Required when creating a network. Changing this value from what is present in the Shaken Fist cluster if the network already exists implies re-creation of the network. |
| state<br/>*string* | The state of the resource. Valid states are `present` or `absent`, defaults to `present`. |
| uuid<br/>*string* | The UUID for the network. Either `name` or `uuid` must be included in all requests with `state: absent`. If you specify a UUID and the network does not exist in the Shaken Fist cluster, this argument will be ignored as UUIDs are randomly assigned on network creation. |
| api_url<br/>*string* | The base URL of the Shaken Fist API, for example `http://sf-1:13000`. Optional: when it is not supplied the module discovers the API from the environment and `sfrc` exactly like the `sf-client` CLI. `api_url`, `namespace` and `key` must be supplied together or not at all -- see [Authentication](#authentication). |
| namespace<br/>*string* | The namespace the network belongs to, which is also the namespace to authenticate as. May be supplied on its own, which means "work in this namespace and discover the credentials the usual way" -- but supplying `api_url` or `key` requires all three. See [Authentication](#authentication). |
| key<br/>*string* | The key to authenticate with. Optional, and carries the same all-or-nothing rule as `api_url` -- see [Authentication](#authentication). |

### Return value

Unless an error is experienced the full REST API information for the network is
returned in a dictionary element called `meta`. An example returned dictionary is:

```python
{
    'changed': False,
    'failed': False,
    "log": [...],
    'msg': None,
    'meta': {
        'floating_gateway': '192.168.10.230',
        'metadata': {},
        'name': 'ci',
        'namespace': 'system',
        'netblock': '10.0.0.0/24',
        'provide_dhcp': True,
        'provide_nat': True,
        'provide_dns': False,
        'state': 'created',
        'uuid': 'a8a52ac5-49b6-4444-80d0-3ab6573343ad',
        'version': 4,
        'vxid': 1436254
    }
}
```

### Examples

Create a network:

```yaml
- name: Create a network for CI infrastructure
  shakenfist.shakenfist.sf_network:
    netblock: "10.0.0.0/24"
    name: "ci"
  register: ci_network
```

Delete a network:

```yaml
- name: Delete the CI network
  shakenfist.shakenfist.sf_network:
    uuid: "{{ ci_network['meta']['uuid'] }}"
    state: absent
```

## Instances

### Parameters

| **Parameter** | **Comments** |
|---|---|
| cpu<br/>*integer* | The number of vCPUs the instance should have. |
| disks<br/>*list of strings* | A simpler format for specifying what disks an instance has that follows the same behaviour as the `-d` flag in the command line client. Specifications are of the form: `size@base` where base is optional and size is in GB. That is, `100@debian:11` is valid, but so is `100` for an empty 100gb disk. |
| diskspecs<br/>*list of strings* | A more verbose format for specifying what disks an instance has that models the `-D` flag in the command line client. Specifications are of the form: `size=20,base=debian:11,bus=sata;type=cdrom` where all elements are optional except for `size`. A more complete definition of this format is in the [developer reference documentation](/developer_guide/api_reference/instances/#diskspec). |
| name<br/>*string* | The name of the instance. Either `name` or `uuid` must be included in all requests. When both `name` and `uuid` are specified, `uuid` is used for existing resource lookups. If a instance is identified by its `uuid`, then the instance will be recreated if you specify a `name` which does not match the instance in the Shaken Fist cluster. |
| networks<br/>*list of strings* | A simpler format for specifying the networks an instance is attached to, following the same behaviour as the `-n` flag in the command line client: a list of network references, each a name or a UUID. A name is resolved to its UUID before the instance is compared, so naming a network does not make the instance look changed on a later run. A reference which does not resolve to a network is an error: the module reports it when it compares an existing instance, and otherwise the server refuses it when the instance is created. |
| networkspecs<br/>*list of strings* | A more verbose format for specifying the networks an instance is attached to that models the `-N` flag in the command line client, for example `network_uuid=...,address=10.0.0.5`. As with `networks`, the network reference may be a name or a UUID. |
| ram<br/>*integer* | The amount of RAM the instance should have, in MB. |
| ssh_key<br/>*string* | An ssh public key to place into the instance's config drive. |
| user_data<br/>*string* | Base64-encoded user data to place into the instance's config drive. |
| placement<br/>*string* | Force placement of the instance onto a named node. |
| video<br/>*dictionary* | The instance's video card and console, as a [videospec](/developer_guide/api_reference/instances/#videospec): `model` (default `cirrus`), `memory` in KiB (default `16384`) and `vdi`, which is one of `vnc`, `spice`, `spiceconcurrent` or `spicedebug` (default `spice`). A key left out takes its default, so `video: {model: vga}` asks for a vga card with 16384 KiB of memory and a SPICE console. Like the other specifications it may also be written as a `key=value` string, for example `model=qxl,memory=65536`. Unset, the server applies its default videospec, and an existing instance's video is not compared. |
| nvram_template<br/>*string* | The NVRAM template to use (for UEFI / secure boot). |
| configdrive<br/>*string* | The config drive style to use. |
| side_channels<br/>*list of strings* | A list of side channel names to expose to the instance. |
| uefi<br/>*boolean* | Whether to boot the instance with UEFI firmware. |
| secure_boot<br/>*boolean* | Whether to enable UEFI secure boot for the instance (implies UEFI). |
| metadata<br/>*dictionary* | Metadata key-value pairs to set on the instance. |
| hold<br/>*string* | The UUID of a hold to consume: room already booked on a particular node inside a capacity claim. Used only when a create happens and never compared against an existing instance, so setting it does not cause an unchanged instance to be replaced. Needs a server with the `claim-shape-holds` capability and a client which accepts `hold`. |
| state<br/>*string* | The state of the resource. Valid states are `present` or `absent`, defaults to `present`. Instances are immutable, so `present` means an instance which can run the requested specification: one whose specification differs is deleted and recreated, and so is one which exists in a state it will never leave on its own. Only an instance in `initial`, `preflight`, `creating` or `created` is adopted unchanged. A record in an error state (where the server parks a refused create, and where it stays until somebody deletes it), in `delete-wait`, or already `deleted` holds the name but is not an instance the specification is satisfied by, so it is replaced however well its fields match: the module waits for it to settle in `error`, deletes it, waits for that delete to finish, and then creates. |
| uuid<br/>*string* | The UUID for the instance. Either `name` or `uuid` must be included in all requests with `state: absent`. If you specify a UUID and the instance does not exist in the Shaken Fist cluster, this argument will be ignored as UUIDs are randomly assigned on network creation. |
| await<br/>*boolean* | Whether to wait for the instance to be created. Only works for when state is `present`. Default is `false`. The wait is bounded by `await_timeout`, as is the creation which precedes it. |
| await_placement<br/>*boolean* | Whether to wait only until the scheduler has placed the instance, rather than until it is created. Only works for when state is `present`. Default is `false`. After an accepted create, the module polls the instance until its state leaves `initial` and `preflight`, that is until it is `creating` or `created`, or until preflight has aborted it. An instance found in any other state, such as `deleted`, fails the task. The wait spends `await_timeout`, budgeted as for `await`, and an instance still unplaced when it runs out fails the task. `await` supersedes this option: with both set the full `await` runs, which already covers placement. With `capacity_wait` above 0 it lets an unawaited create replay a preflight capacity abort, which the client's blocking create cannot otherwise see because it returns while the instance is still in `preflight`. Any other preflight abort fails the task at once with the instance's error message. |
| await_timeout<br/>*integer* | How many seconds an `await` or an `await_placement` may take, counted from the start of the operation rather than from the start of the wait. Where an instance is being replaced, the time spent deleting the old one and creating the new one is deducted from this number before the wait begins. It is a budget rather than a hard deadline: a deletion or creation already underway is not interrupted, and a `shakenfist-client` of v0.8.3 or earlier cannot be told not to wait while creating. Defaults to 600. |
| capacity_wait<br/>*integer* | How many seconds to keep replaying a create which the cluster refused for lack of capacity. Defaults to 0, which turns the wait off: the task then fails on the first refusal. Only refusals which waiting can clear are replayed: a 507 from the create which is marked transient, and (with `await` or `await_placement`) an instance which preflight aborted and whose record carries `error_transient` true. Against a server which does not publish `error_transient` the second is instead an instance aborted with the error message `Unable to find suitable node` or `Too many start attempts`. Any other refusal fails at once, as does a preflight capacity abort when `capacity_wait` is 0. A refused create leaves an instance record in state `error` which holds the name, so before each replay the module deletes that record (by UUID) and waits for it to be deleted. Replays are at least 60 seconds apart, plus up to 15 seconds of jitter, so a value under 60 never replays. This budget is separate from `await_timeout`, not taken out of it, so a task's worst case is `capacity_wait` plus `await_timeout`. See [Waiting for capacity](#waiting-for-capacity). |
| dependency_wait<br/>*integer* | How many seconds to keep waiting past `await_timeout` for an instance whose image is still being fetched. Defaults to 0, which turns the wait off: the task then fails on the await timeout as it always has. Only a full `await` is extended: `await_placement` on its own never draws on this, because placement does not wait for the image. When the await times out, the module asks whether an `artifact_fetch_op` still targets the instance -- the cluster lists an operation there only while it is outstanding -- and if one does, waits a further 60 seconds and asks again. An instance which is merely slow, or stuck on anything other than an image fetch, is not extended. This budget is separate from `await_timeout` and never shares seconds with it, because it only starts once `await_timeout` is spent, so a task's worst case is `capacity_wait` plus `await_timeout` plus `dependency_wait`. A server or client library too old to list an instance's outstanding operations, or a listing which fails, cannot answer, which is read as no fetch, so the task fails on `await_timeout` as it would without this option; the task log says which. See [Waiting for a slow image](#waiting-for-a-slow-image). |
| api_url<br/>*string* | The base URL of the Shaken Fist API, for example `http://sf-1:13000`. Optional: when it is not supplied the module discovers the API from the environment and `sfrc` exactly like the `sf-client` CLI. `api_url`, `namespace` and `key` must be supplied together or not at all -- see [Authentication](#authentication). |
| namespace<br/>*string* | The namespace the instance belongs to, which is also the namespace to authenticate as. May be supplied on its own, which means "work in this namespace and discover the credentials the usual way" -- but supplying `api_url` or `key` requires all three. See [Authentication](#authentication). |
| key<br/>*string* | The key to authenticate with. Optional, and carries the same all-or-nothing rule as `api_url` -- see [Authentication](#authentication). |

### Return value

With `state: present`, an instance task returns `capacity_waited`, whether or not `capacity_wait` is set. A failed task returns it only once a create has been refused, whether the wait ran out or the task then failed for some other reason. A successful task also returns `dependency_waited`, whether or not `dependency_wait` is set, and a task whose await failed returns it when `dependency_wait` is above 0.

| **Field** | **Comments** |
|---|---|
| capacity_waited.seconds<br/>*integer* | Seconds spent waiting for capacity, rounded up, from the start of the first refused attempt to the start of the accepted one (or to the moment the wait gave up). When the task failed for another reason, it runs to the start of the last attempt, or to the failure itself if that came while waiting for the refused record to be deleted. 0 when nothing was refused. |
| capacity_waited.attempts<br/>*integer* | How many creates the task sent. 0 when no create was needed. |
| capacity_waited.outcome<br/>*string* | `not_refused` when no create was refused, `placed` when a replay was accepted, `exhausted` when the budget ran out, or `failed` when a create was refused and the task then failed for some other reason. `failed` covers both a replay which was accepted and then failed, and a replay refused for a reason waiting cannot clear, so it is not evidence that capacity was still short: the failure message gives the cause. |
| capacity_waited.refusals<br/>*list* | One entry per refusal, each with `at` (UTC, ISO 8601), `kind` (`api` for a 507 from the create, `preflight` for a preflight abort), `stage` (the 507 body's stage, or null) and `message`. |
| capacity_waited.namespace_instances<br/>*integer* | How many other active instances the namespace held at the first refusal, or null when nothing was refused or the listing failed. |
| dependency_waited.budget<br/>*integer* | The `dependency_wait` value the task ran with. |
| dependency_waited.seconds<br/>*integer* | Seconds committed to waiting for an image fetch, 60 per extension, and 0 when the await did not time out. Seconds are charged when an extension is granted rather than when it is used, so this is what the wait was promised and never more than `budget`. |
| dependency_waited.extensions<br/>*integer* | How many times the await was extended because a fetch was still outstanding. 0 means the option changed nothing about this task, either because it is off or because nothing timed out. |

### Consuming a hold

`hold:` names a hold booked by [`sf_claim`](#capacity-claims) with `shapes:`.
The create is placed on the node the hold is booked on and takes the room
booked there, rather than competing with every other placement for it. The
scheduler's live checks still run, so a hold is not a promise that the create
cannot be refused.

The parameter applies only when the module creates an instance. It takes no
part in deciding whether an existing instance is dirty: an instance which
matches the rest of the specification is left alone however it was created, so
adding or changing `hold:` never replaces a running instance. When the instance
is replaced for some other reason, the replacement create names the hold again.
That works because deleting an instance returns its hold unconsumed, so the same
UUID is free to be consumed once more. A hold that does not exist, belongs to
another namespace, was released, or is displaced is refused by the server and
fails the task.

### Waiting for capacity

When the budget runs out, the task fails with the server's last refusal followed by how long it waited, how many attempts it made and why it stopped. `capacity_wait` bounds one task. To bound a whole play, give each create what is left of a run-wide budget and add up what each one reports in `capacity_waited.seconds`:

```yaml
- name: Start with nothing spent of a one hour budget
  ansible.builtin.set_fact:
    capacity_spent: 0

- name: Create the first worker
  shakenfist.shakenfist.sf_instance:
    name: "ci-worker-1"
    cpu: 2
    ram: 2048
    disks:
    - "20@debian:12"
    await: true
    capacity_wait: "{{ [3600 - (capacity_spent | int), 0] | max }}"
  register: worker_1

- name: Account for the time spent waiting
  ansible.builtin.set_fact:
    capacity_spent: "{{ (capacity_spent | int) + worker_1.capacity_waited.seconds }}"

- name: Create the second worker
  shakenfist.shakenfist.sf_instance:
    name: "ci-worker-2"
    cpu: 2
    ram: 2048
    disks:
    - "20@debian:12"
    await: true
    capacity_wait: "{{ [3600 - (capacity_spent | int), 0] | max }}"
  register: worker_2

- name: Account for the time spent waiting
  ansible.builtin.set_fact:
    capacity_spent: "{{ (capacity_spent | int) + worker_2.capacity_waited.seconds }}"
```

A `capacity_wait` of 0 turns the wait off, so once the budget is spent the remaining creates fail on their first refusal rather than waiting. Each task can still take up to its `capacity_wait` plus its `await_timeout`. A preflight abort is only seen by a task which waits for placement, so a create without `await` needs `await_placement` for its capacity aborts to be replayed.

### Waiting for a slow image

An instance cannot start until the image it boots from has been fetched to the node it was placed on, and a cold image on a slow link can take longer than the ten minute default `await_timeout`. A 443 MB image copied between two nodes at 0.46 MB/s has taken 961 seconds to arrive. When that happens without `dependency_wait`, the task fails on a transfer the cluster was still making progress on, and the instance is torn down with it.

`dependency_wait` gives that one case a budget of its own:

```yaml
- name: Build from an image which may not be cached anywhere yet
  shakenfist.shakenfist.sf_instance:
    name: "image-build"
    cpu: 4
    ram: 8192
    disks:
    - "40@https://example.com/very-large-base-image.qcow2"
    await: true
    await_timeout: 600
    dependency_wait: 1800
  register: build
```

The budget is only drawn on when the await times out *and* an image fetch for the instance is still outstanding, so it costs a normal create nothing: `build.dependency_waited.extensions` is 0 on every task which did not need it. Set it where a slow first fetch is expected -- a scheduled rebuild, a new image, a node with no local copy -- and leave it off where a slow create should fail fast.

What it does not do is wait for anything else. An instance stuck for any other reason fails on `await_timeout` exactly as before, and a fetch which stops making progress is abandoned by the cluster itself, which errors the instance and ends the wait regardless of the budget left.

### Examples

Create an instance attached to a network:

```yaml
- name: Create an instance
  shakenfist.shakenfist.sf_instance:
    name: "ci-worker"
    cpu: 2
    ram: 2048
    disks:
    - "20@debian:12"
    networks:
    - "{{ ci_network['meta']['uuid'] }}"
    await: true
  register: ci_worker
```

Create an instance in room a claim has already booked, where `hold_uuid` is the
UUID of one of the claim's holds:

```yaml
- name: Create an instance in booked room
  shakenfist.shakenfist.sf_instance:
    name: "ci-worker"
    cpu: 4
    ram: 8192
    disks:
    - "100@debian:12"
    hold: "{{ hold_uuid }}"
    await: true
```

Delete an instance:

```yaml
- name: Delete the instance
  shakenfist.shakenfist.sf_instance:
    uuid: "{{ ci_worker['meta']['uuid'] }}"
    state: absent
```

## Snapshots

### Parameters

| **Parameter** | **Comments** |
|---|---|
| instance_uuid<br/>*string* | The UUID of the instance to snapshot. Required when `state` is `present`. |
| uuid<br/>*string* | The UUID of the snapshot artifact to delete. Required when `state` is `absent`. |
| all<br/>*boolean* | Whether to snapshot all of the instance's disks rather than only the first. Defaults to `false`. |
| label<br/>*string* | An artifact label name to point at the new snapshot. |
| delete_after_label<br/>*boolean* | Whether to delete the snapshot artifact after applying the label. Defaults to `false`. |
| async<br/>*boolean* | When `true`, do not block waiting for the snapshot to be created (ignored when `label` is set, which always blocks). Defaults to `false`. |
| state<br/>*string* | The state of the resource. Valid states are `present` or `absent`, defaults to `present`. |
| api_url<br/>*string* | The base URL of the Shaken Fist API, for example `http://sf-1:13000`. Optional: when it is not supplied the module discovers the API from the environment and `sfrc` exactly like the `sf-client` CLI. `api_url`, `namespace` and `key` must be supplied together or not at all -- see [Authentication](#authentication). |
| namespace<br/>*string* | The namespace to authenticate as. In this module it names the identity and nothing else -- the resource acted on is named by `instance_uuid` -- so it may not be supplied on its own: alone it would say only "authenticate as this", which is exactly the instruction credential discovery would discard. See [Authentication](#authentication). |
| key<br/>*string* | The key to authenticate with. Optional, and carries the same all-or-nothing rule as `api_url` -- see [Authentication](#authentication). |

### Examples

Snapshot an instance and update a label:

```yaml
- name: Snapshot and update the "ciimage" label
  shakenfist.shakenfist.sf_snapshot:
    instance_uuid: "{{ ci_worker['meta']['uuid'] }}"
    label: ciimage
    state: present
```

## Capacity claims

A capacity claim reserves aggregate cluster capacity for a namespace, so that
placements the namespace makes later are drawn from capacity the cluster has
already promised it rather than won from whatever happens to be free at the
time. Claim management requires cluster administrator rights.

The server permits only one **active** claim per namespace and refuses a
second creation, so `sf_claim` has no separate "update" state: with
`state: present` it creates the claim when the namespace holds no active one,
and re-dates the existing claim (adjusting its limits if they differ) when it
does.

### Parameters

| **Parameter** | **Comments** |
|---|---|
| namespace<br/>*string* | The namespace the claim covers. This must always be specified, and is **not** the namespace the module authenticates as — see `auth_namespace`. |
| limit_cpus<br/>*integer* | The number of vCPUs the namespace may hold at once. Required when `state` is `present`. |
| limit_memory_mb<br/>*integer* | The instance memory, in megabytes, the namespace may hold at once. Required when `state` is `present`. |
| limit_disk_gb<br/>*integer* | The instance disk, in gigabytes, the namespace may hold at once. Required when `state` is `present`. |
| shapes<br/>*list* | The instance shapes the claim should hold room for, as a list of mappings with the keys `cpus`, `memory` (megabytes), `disk` (gigabytes, zero when omitted) and `count` (defaults to one). Each shape books one hold per instance it describes — room on the node the scheduler would have placed a create of that shape on, which no other placement can then take. Optional, and omitting it leaves the claim's holds alone; an explicit empty list releases every one of them, including those running instances have consumed. A run books what it is short of in one request, which the cluster refuses outright above 64 holds, so keep the expanded total at 64 or fewer. |
| expires_in_seconds<br/>*integer* | How long the claim should cover placements for, in seconds from now. Required when `state` is `present`, and must be positive. A duration rather than a timestamp: the expiry is computed from the cluster's clock, which is the only clock the expiry sweep ever compares against. Every run re-dates the claim to exactly this far in the future, which can shorten a claim as well as extend one. |
| renew_within_seconds<br/>*integer* | Re-date the claim only when it has less than this long left to run. Optional, must be positive when set, and ignored when `state` is `absent`. See [Idempotence](#idempotence). |
| state<br/>*string* | The state of the resource. Valid states are `present` or `absent`, defaults to `present`. |
| auth_namespace<br/>*string* | The namespace to authenticate as, which is normally `system`. This module is the only one that names the identity separately, because `namespace` is already the namespace the claim covers. See [Authentication](#authentication). |
| api_url<br/>*string* | The base URL of the Shaken Fist API, for example `http://sf-1:13000`. Optional: when it is not supplied the module discovers the API from the environment and `sfrc` exactly like the `sf-client` CLI. `api_url`, `auth_namespace` and `key` must be supplied together or not at all -- see [Authentication](#authentication). |
| key<br/>*string* | The key to authenticate with. Optional, and carries the same all-or-nothing rule as `api_url` -- see [Authentication](#authentication). |

### Idempotence

The module reports `changed` when it created a claim, when any of the three
limits differed from the claim on the server, or when a re-date actually moved
the claim's expiry. A re-date alone is therefore reported as a change, because
it is one: the claim now holds cluster capacity for longer than it did, and
admission decisions elsewhere on the cluster depend on that. The test is made
against the server's own `expires_at` before and after the write, so the
control node's clock is never compared against the cluster's. A play which
renews on a schedule and does not want the renewal in its change count should
set `changed_when` on the task.

Re-dating on every run is the default because it is what a scheduled
reconcile wants: every run is another chance to re-date before the claim
lapses, so a weekly play against a thirty day expiry has four of them. A play
which would rather converge than renew sets `renew_within_seconds`, and the
module then leaves the claim alone — writing nothing and reporting no
change — while it is further from its expiry than that window and its limits
already match. Check mode says the same, so `--check` converges too. The
remaining life is measured as the server's own `expires_at` against the
control node's clock, which is the only comparison the module makes that
spans two clocks and is deliberately a coarse one: skew moves the moment the
renewal happens by the amount of the skew and decides nothing else, and never
decides what is reported as changed. Choose a window comfortably larger than
both the play's cadence and any plausible skew.

### Holds

A claim says how much a namespace may hold, not that any one node can host an
instance of a given size. `shapes:` books that second promise: each shape asks
the cluster to place it as a create would be placed and to book the room it
landed on, so a later create of that shape, naming the hold with `hold:` on
[`sf_instance`](#instances), has somewhere to go which no other placement can
take first. A shape takes no affinity key: a hold is booked on a node rather
than against a rule, and the affinity a create is filtered against is its own.
The verbs involved need the client described under
[Shaken Fist client versions](#shaken-fist-client-versions), and a cluster
which advertises the `claim-shape-holds` capability. Those are two separate
requirements: a current client against an older cluster has the verbs and
nowhere to send them, and the client refuses such a call before it leaves
the control node. The task then fails naming the capability, and the task
log says what the run had already done to the claim — so a `shapes:` task
against a cluster which cannot book holds is a clean failure rather than a
traceback. A task which does not mention `shapes:` is unaffected, because a
claim is not a hold.

The holds are reconciled the way the limits are, and four facts decide whether
a run reports `changed`:

* **Shapes are a multiset, with `count` expanded.** The server books one hold
  per instance, not one per shape, so a shape with a `count` of 3 is three
  holds and two of one shape is not one of it. The order the shapes are listed
  in does not matter, and neither does the order the server lists the holds in,
  which it is under no obligation to keep. A run which asks for the shapes
  already booked writes nothing.
* **Omitting `shapes:` and giving an empty list are different.** Left out, the
  module does not manage holds at all and leaves whatever the claim has booked
  alone, so a play written before holds existed does not release them. An
  explicit `shapes: []` is a request for none, and releases every hold the
  claim has, consumed ones included: the room under a running instance is
  then no longer booked for it, and its next rebuild competes for room like
  any other create. The cost is not symmetric, which is why the default is to
  leave them be.
* **A consumed hold still fills its slot.** The server keeps listing a hold an
  instance has taken, and returns it to unconsumed when that instance is
  deleted, so the room stays booked across a replacement. Counting a consumed
  hold as absent would book a second one on every run.
* **A displaced hold does not fill its slot.** A hold whose node left the
  cluster is booked on no node and defends nothing, and the server does not
  re-book it. The module releases it and books a replacement, which is a
  change.

When holds have to be given back, unconsumed ones go first and, within that,
the newest. Releasing a consumed hold would take away the booking which holds
that room again once its instance is gone. Booking is all or nothing: if the
claim's limits are too small for the shapes, or no node has the room, nothing
is booked and the task fails with a `refusal` as described below. A run books
everything it is short of in one request, and the cluster refuses a request
for more than 64 holds outright rather than booking part of it, so keep a
task's shapes, with `count` expanded, at 64 or fewer.

A run which lowers a limit while managing `shapes:` reads the holds again
after the claim is written, because the server releases holds, newest first,
when a claim shrinks below what they add up to, and those need not be the
holds `shapes:` dropped. The run then releases and books against what is
actually left, and if the smaller claim has no room for the shapes the
booking is refused like any other.

### A lapsed claim

The server refuses to re-date a claim which is no longer active, and says to
delete it and create a new one. The module does that, in that order — it
creates the replacement first and only then removes the lapsed rows, so a
capacity refusal leaves the namespace exactly as it was found. An expired
claim holds no cluster capacity, so nothing is released by the removal and
nothing is lost by the failure.

Lapsed rows are reaped beside an active claim as well, so that a namespace
which expired and was recreated out of band does not accumulate them — the
server has no sweep which removes them, and otherwise somebody has to delete
them by hand. That reaping is deliberately **not** reported as a change: an
expired claim holds no cluster capacity and no admission decision anywhere
depends on it, so removing the row alters nothing an operator can observe
about the namespace's coverage. It is recorded in `log`.

### Refusals

Creating or growing a claim is a guarded admission against the cluster, so the
cluster may refuse it with HTTP 507 when there is not enough capacity to
promise. That is an answer about the cluster, not a fault in the module: the
task fails and `refusal` carries the status code and the server's
per-dimension detail, so a play which can proceed without the claim should
rescue it explicitly. HTTP 503 means the cluster capacity accounting is not
ready yet, or the claim row was contended, and is worth retrying with `until`.
HTTP 409 on a change to an existing claim means either that the shrink asked
for is below what the namespace is already using, or that the claim stopped
being active between the read and the write; the module says both rather than
reporting a bare failure, because the first is a likely operator mistake.

A refusal happens before anything is written, so it leaves the namespace
exactly as it was found. The one exception is a failure while reaping lapsed
rows, which happens after the claim itself was created or re-dated: the task
fails, `meta` carries the claim that was written so the failure does not hide
the half which succeeded, and the lapsed rows are still there. They hold no
capacity, and the next run reaps them.

!!! warning
    Removal is not symmetric with creation. `state: absent` hands the reserved
    capacity straight back to the general pool, which takes effect
    immediately, while getting it back is a fresh admission decision which a
    busy cluster may refuse. Deleting a standing claim is easy to do and may
    not be possible to undo.

### Return value

Unless an error is experienced the full REST API information for the claim is
returned in a dictionary element called `meta`. An example returned dictionary
is:

```python
{
    "changed": true,
    "failed": false,
    "log": [...],
    "meta": {
        "uuid": "0b1c1bbf-2b04-4e67-9b35-9fc1b27c0d40",
        "namespace": "static-runners",
        "state": "created",
        "coverage_state": "active",
        "limit_cpus": 32,
        "limit_memory_mb": 65536,
        "limit_disk_gb": 1200,
        "used_cpus": 32,
        "used_memory_mb": 65536,
        "used_disk_gb": 1200,
        "peak_used_cpus": 32,
        "peak_used_memory_mb": 65536,
        "peak_used_disk_gb": 1200,
        "expires_at": 1755300000.0,
        "updated_at": 1755213600.0
    }
}
```

### Examples

Hold a standing claim for a fleet of static instances, renewing it on every
reconcile run:

```yaml
- name: Hold a standing claim for the static runner fleet
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    state: present
```

Renew only once the claim is inside its last week, so that a play which runs
more often than that converges instead of re-dating every time:

```yaml
- name: Hold a standing claim for the static runner fleet
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    renew_within_seconds: 604800
    state: present
```

Book room for a set of instances on particular nodes, inside the claim. Two of
the first shape means two holds:

```yaml
- name: Hold room for four runners and a builder
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    shapes:
    - cpus: 4
      memory: 8192
      disk: 100
      count: 4
    - cpus: 8
      memory: 16384
      disk: 200
    state: present
```

Give the reserved capacity back to the cluster:

```yaml
- name: Release the static runner claim
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    state: absent
```
