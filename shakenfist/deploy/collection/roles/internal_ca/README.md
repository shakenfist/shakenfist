# `shakenfist.shakenfist.internal_ca`

Manages Shaken Fist's internal certificate authority. It generates the
deployment's CA on the control node, issues a certificate for a host --
SPICE TLS by default -- and distributes the CA and that certificate onto
the host.

The CA private key stays on the control node: only the CA certificate and
a host's own certificate and key are ever copied to a host. Certificates
are renewed when they are within `cert_renew_days` of expiry, so re-running
the role routinely is both safe and how renewal happens.

## Entry points

| Entry point | Purpose |
|-------------|---------|
| `main` | Bootstrap the CA, then issue and distribute a host certificate. |
| `bootstrap` | Create the deployment's CA on the control node, if it does not exist. |
| `host_certificate` | Issue or renew one host's TLS certificate. |
| `distribute_certificates` | Copy the CA and host certificate onto the host. |

Use the individual entry points when a playbook needs the CA created once,
in a `run_once` play, before issuing certificates host by host.

## Variables

The variables fall into four groups: the deployment identity
(`deploy_name`, `hostname`), the CA's paths on the control node (`ca_path`
and the `ca_*_path` family), what the certificate asserts (`cert_cn`,
`cert_san_dns`, `cert_san_ip`, `cert_expiration_days`, `cert_renew_days`),
and where it lands on the host (the `cert_dest_*` family plus
`cert_owner`, `cert_group`, `cert_mode` and `cert_key_mode`).

Each one's type, default and description are declared in
[`meta/argument_specs.yml`](meta/argument_specs.yml), which is the
reference for this role, and are readable with:

```bash
ansible-doc -t role shakenfist.shakenfist.internal_ca
```

Requirements, and how the collection uses the certificates this role
issues, are in the [collection README's Certificates
section](../../README.md#certificates).
