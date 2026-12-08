# `shakenfist.shakenfist.hypervisor`

Prepares a host to act as a Shaken Fist hypervisor: detects and enables
nested KVM, configures kernel samepage merging (KSM), loads `vhost_vsock`,
sets up SPICE TLS, and applies the libvirt AppArmor and configuration
tweaks Shaken Fist needs.

Apply it only to hosts where `node_is_hypervisor` is true. It is additional
to the `node` role, not a replacement for it.

## Entry points

| Entry point | Purpose |
|-------------|---------|
| `main` | Prepare the host as a hypervisor. |
| `validate_kvm` | Confirm the host can run KVM, and fail if it cannot. |

## Variables

`ksm_enabled` (default `"1"`) is the only variable: a string `"1"` enables
KSM, any other value disables it.

Every entry point's arguments, with types and defaults, are declared in
[`meta/argument_specs.yml`](meta/argument_specs.yml) and are readable with:

```bash
ansible-doc -t role shakenfist.shakenfist.hypervisor
```

See the [collection README](../../README.md) for how this role composes
with `node`, `network` and `internal_ca`.
