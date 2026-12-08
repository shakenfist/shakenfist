# `shakenfist.shakenfist.node`

The core per-node Shaken Fist role, and the one role every node in a
cluster gets. It installs the OS packages, creates the `/srv/shakenfist`
virtualenv and installs the server and client packages into it, writes
`/etc/sf/config`, `sfrc` and the global auth file, installs all of the
`sf-*` systemd units, and registers the node and its daemons with the
cluster.

The database capability is folded in rather than split out: when
`node_is_database_node` is true the role also writes, registers and starts
`sf-database`.

The role reads only role variables -- never an inventory group name, and
never another host's facts -- so it composes with any inventory layout.
Your playbook is what maps your groups onto these variables.

Re-running the role is **restart-on-change**: a node's daemons are
restarted only when the installed code, `/etc/sf/config` or a systemd unit
actually changed, so a redeploy on a day nothing moved leaves a running
cluster undisturbed. What exactly counts as a change is in the [collection
README](../../README.md#idempotence-and-restart-on-change).

## Entry points

| Entry point | Purpose |
|-------------|---------|
| `main` | Everything below, in order, for one node. |
| `bootstrap` | Install OS packages and base services, and the Shaken Fist packages into the virtualenv. |
| `config` | Write the node's config, `sfrc`, auth file and systemd units. |
| `register` | Register the node and its daemons, and start them. |
| `kerbside_preflight` | Refuse a Kerbside configuration that a `cluster_config` row would shadow. |
| `kerbside_credentials` | Mint the Kerbside signing key and the system namespace credential. |
| `kerbside_source` | Describe this cluster to a Kerbside running on this host. |

Run `bootstrap`, `config` and `register` as separate plays when you need
the database-tier hosts to reach a given stage before the rest of the
cluster does.

## Variables

There are too many to usefully restate here, and
[`meta/argument_specs.yml`](meta/argument_specs.yml) declares every one of
them with its type, default and description. That file is the reference for
this role; read it directly or with:

```bash
ansible-doc -t role shakenfist.shakenfist.node
```

They group as: the node's own identity (`node_name`, the `node_egress_*`
and `node_mesh_*` pairs), its roles in the cluster (`node_is_hypervisor`,
`node_is_network_node`, `node_is_database_node`), cluster-wide facts it
needs (`network_node_ip`, `all_mesh_hosts`, `mariadb_gateway_hosts`,
`deploy_name`, `api_url`, `floating_network_ipblock`), the capacity it
holds back (`node_*_reservation_*`), credentials and the database
connection (`system_key`, `vault_system_key_path`, the `mariadb_*`
family), log shipping (the `loki_*` family), Kerbside (the `kerbside_*`
family), and which packages to install (`server_package`,
`client_package`, `pip_extra`).

See the [collection README](../../README.md) for requirements, the modules
this collection ships, and a worked playbook.
