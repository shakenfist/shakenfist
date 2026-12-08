# `shakenfist.shakenfist.network`

Prepares a host to act as the Shaken Fist network node: removes the distro
`dnsmasq` unit so Shaken Fist can run its own, installs the DHCP and DNS
templates, enables IPv4 forwarding, and validates the mesh interface's MTU.

Apply it only to the host where `node_is_network_node` is true. It is
additional to the `node` role, not a replacement for it.

## Entry points

| Entry point | Purpose |
|-------------|---------|
| `main` | Prepare the host as the network node. |
| `validate_mtus` | Determine the mesh interface MTU and fail if it is too small. |

## Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `node_mesh_nic` | `"undefined"` | The mesh interface whose MTU is validated. Set it from the host's per-node identity. |
| `ignore_mtu` | `"0"` | When `"1"`, skip the check. Any other value enforces a minimum mesh MTU of 2000. |

Every entry point's arguments, with types and defaults, are declared in
[`meta/argument_specs.yml`](meta/argument_specs.yml) and are readable with:

```bash
ansible-doc -t role shakenfist.shakenfist.network
```

See the [collection README](../../README.md) for how this role composes
with `node`, `hypervisor` and `internal_ca`.
