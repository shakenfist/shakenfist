# Kerbside Documentation

Welcome to the Kerbside documentation.

## Documentation Version

This documentation covers:

- **SPICE Protocol Version**: 2.2 (current as of spice-protocol 0.14)
- **Kerbside Version**: Verified against the ryll `shakenfist-spice-protocol` crate used by the Rust proxy
- **OpenStack Integration**: Nova 2025.1 (Epoxy) and later

Protocol documentation is derived from the official SPICE protocol sources at
`gitlab.freedesktop.org/spice/spice-protocol` and verified against Kerbside's
implementation. Message IDs and constants reflect Kerbside's internal mappings.

## Introduction

Kerbside is a [SPICE](https://spice-space.org/) protocol native VDI proxy
responsible for providing rich VDI experiences to users of Shaken Fist, oVirt,
OpenStack, or any other cloud where the hypervisor is capable of providing SPICE
consoles over the network.

The SPICE protocol has existed for a long time, and still represents the
richest and most performant option for remote desktops using Open Source
technologies. Before Kerbside, consoles were generally provided by a HTML5
transcoded interface in a web client. Unfortunately, HTML5 interfaces do not
support many of the more novel features of the SPICE protocol, nor do they
support high resolution desktops. By avoiding transcoding to a HTML5 client,
we avoid these problems.

Novel features of SPICE include high resolution desktops, multi-screen desktops,
USB device passthrough, sound, multiple user connections to a single console,
adaptive compression, and more.

### Kerbside is Experimental

Kerbside is currently considered experimental. While it works, it has not yet
seen large scale deployment and it is likely that it will need modifications
as it is hardened for production use.

### Kerbside is a Proxy, Not a Complete User Interface

Whilst Kerbside presents a simple administrative interface over HTTP and has
REST APIs for orchestrating consoles, it is not intended as a complete SPICE
desktop VDI solution. It is intended that Kerbside itself is orchestrated by
an external system. That is, in order for a desktop to be presented to a user
the following steps need to occur:

1. The user requests a desktop via an external user interface that we call "the
   Broker". In Shaken Fist's case the broker is embedded in Shaken Fist itself
   and is initiated via a Shaken Fist REST API. In the OpenStack case Nova
   performs this role itself: it mints a console token and returns a URL
   that points at Kerbside.

2. The cloud boots the instance that runs the desktop. The Broker waits for the
   instance to be booted. In some cases the broker needs to perform additional
   configuration on the instance once it has booted -- for example for OpenStack
   the broker must request a console access token that is then provided to
   Kerbside as proof of the right to connect to that specific instance.

3. The Broker requests a `.vv` virt-viewer compatible ini file from Kerbside,
   and delivers that to the requesting user. The configuration file describes a
   connection to Kerbside, along with short lived access token.

4. The user opens the `.vv` file with a SPICE client such as `remote-viewer` or
   [`ryll`](https://shakenfist.com/components/ryll/). This client connects to
   Kerbside.

5. Kerbside uses the access token to determine which instance in the cloud is
   the requested desktop and initiates a proxied connection to the hypervisor.

6. The user then happily uses their SPICE console, largely unaware of these
   various steps.

7. Kerbside monitors the SPICE protocol traffic as it flows between the client
   and the hypervisor and enforces simple packet validity and security rules
   on the traffic. This stops the client from attempting to exploit the
   hypervisor by sending deliberately malformed requests.

8. A Kerbside administrator may choose to terminate a session for various
   business reasons. If requested, Kerbside will tear down the channel between
   the client and the hypervisor, and the hypervisor will detect a client
   disconnect.

### Connection Flow Diagram

```mermaid
flowchart TD
    broker["External Broker<br/>(SF/Nova)"]
    client["User's SPICE Client<br/>(remote-viewer, ryll)"]
    kerbside["Kerbside<br/>SPICE Proxy"]
    hypervisor["Hypervisor<br/>(QEMU/KVM)"]

    broker -- "3. Request .vv file" --> kerbside
    broker -- "3. Deliver .vv file" --> client
    client -- "4. Open .vv file, connect<br/>with access token" --> kerbside
    kerbside -- "5. Connect to console" --> hypervisor
```

Edge numbers match the steps above. Steps 1, 2, and 6 happen outside
the components shown, and steps 7 and 8 happen inside Kerbside on the
established client to hypervisor path, so they have no arrow of their
own.

## Documentation Index

### Use Cases

One page per cloud or topology: what Kerbside is worth in that
setting, how the pieces fit together, and how to set it up. The last
column names the CI lane that exercises the scenario end to end; see
[testing.md](/components/kerbside/testing/) for what the lanes do and what the tiers mean.

| Scenario | Description | Tested in Kerbside CI |
|----------|-------------|-----------------------|
| [Standalone / static source](/components/kerbside/use-cases/standalone/) | The static driver (`kerbside/sources/static.py`) for labs, demos, and direct-qemu style fleets. The [compose demo](/components/kerbside/installation/#try-it-the-demo-stack) is the worked example | `direct-qemu`, smoke tier and nightly |
| [Shaken Fist](/components/kerbside/use-cases/shakenfist/) | Broker embedded in Shaken Fist itself; Ed25519 VDI console tokens exchanged offline at `/sf-console.vv` | `sf-e2e`, smoke tier and nightly |
| [OpenStack](/components/kerbside/use-cases/openstack/) | Nova 2025.1 spice-direct consoles, with Kerbside as the endpoint Nova's console URL names | `openstack_matrix`, nightly tier |
| [oVirt](/components/kerbside/use-cases/ovirt/) | Replaces oVirt's SPICE proxy (squid) with a protocol-aware front door: discovery via the engine API, TLS to the hypervisor with the engine-supplied subject pinned where the engine supplies one, and the engine, network, and account prerequisites | `ovirt_matrix`, nightly tier |
| [Proxmox VE](/components/kerbside/use-cases/proxmox/) | Puts a protocol-aware front door before Proxmox's `spiceproxy`: discovery and per-session tickets from the PVE API with a two-privilege token, and every backend connection reached only through `spiceproxy`, with the SPICE session inside the tunnel over TLS and pinned to the node's certificate subject | `proxmox-functional`, nightly tier, advisory on Proxmox-path pull requests |
| [Multi-cloud aggregation](/components/kerbside/use-cases/multi-cloud/) | One Kerbside brokering several sources at once, so users keep a single console entry point as workloads move between providers | Not covered |
| [Placement topologies](/components/kerbside/use-cases/placement/) | Kerbside instances placed by user population rather than by cloud — one per regional office, close to its users, with the WAN hop as the inspected backend leg | Not covered |

The `direct-qemu` lane runs the full daemon + API + MariaDB stack
against a local qemu SPICE server via the static source, so it is the
end-to-end exercise of the standalone scenario. See
[direct-qemu-harness.md](/components/kerbside/direct-qemu-harness/) for the lane and its
standalone mock-control-plane sibling, `verify-rust-proxy.sh`.

### Deployment Options

The use cases say what Kerbside sits in front of; this section says how
it is installed and run. The default worth reaching for is a Kerbside
deployed in front of the clouds rather than by one of them, because
[multi-cloud aggregation](/components/kerbside/use-cases/multi-cloud/) and
[placement](/components/kerbside/use-cases/placement/) both assume one. Kolla-Ansible is
the exception: it deploys Kerbside inside one OpenStack cloud.

| Mechanism | Description | Sources it configures | Tested in Kerbside CI |
|-----------|-------------|-----------------------|-----------------------|
| [By hand: pip, venv and systemd](/components/kerbside/deployment/manual/) | The package installed into a venv, with the REST API (gunicorn) and the daemon run as services; the pieces are listed in [installation.md](/components/kerbside/installation/) | Any | Every lane except `sf-e2e`, by CI scripts rather than as a documented procedure |
| [Ansible role](/components/kerbside/deployment/ansible/) | The `kerbside` role in Kerbside's own `shakenfist.kerbside` ansible collection (`ansible/`, published to Ansible Galaxy with each release), on co-located or dedicated hosts, for any source type, with a bring-your-own-Kerbside path for a Kerbside it does not deploy | Any: the role installs the client libraries each configured source type's driver imports | A rootless test of the role's entry points (`tools/ansible/ci-test-ansible-role.sh`) and a lint, release-build and `galaxy-importer` check in the sanity job. `sf-e2e`, smoke tier and nightly, deploys a pull request's Kerbside through its own role, co-located on a Shaken Fist node, and checks a second deploy restarts nothing |
| [Kolla-Ansible (kerbside-patches)](/components/kerbside/deployment/kolla-ansible/) | Kerbside as a Kolla control-plane service, from patches carried in kerbside-patches while upstream review is open and maintained by rebase | OpenStack | `openstack_matrix`, nightly tier |
| [Containers](/components/kerbside/deployment/containers/) | The `demo/` compose stack today, with no first-party image yet, so no production compose or Kubernetes support | Static (the compose demo) | `demo-compose`, advisory, path-filtered |

### Operator Documentation

Guides for deploying and configuring Kerbside:

- [Installation](/components/kerbside/installation/) - From `pip install` to a proxied
  console: what a running Kerbside needs, the compose demo, and a
  pointer to the deployment pages: by hand, Ansible, Kolla-Ansible and
  containers. Its
  [Upgrading](/components/kerbside/installation/#upgrading) section covers the upgrades
  which need an operator action, including the credential rotation
  required when coming from v0.6.0 or earlier

- [Configuration](/components/kerbside/configuration/) - Configuration reference for all Kerbside
  settings including TLS, Keystone, API, and monitoring options

- [Network Ports](/components/kerbside/network-ports/) - Every port Kerbside listens on or
  dials, who needs to reach it, and why the plaintext redirect port
  cannot be skipped

- [Console Sources](/components/kerbside/console-sources/) - Configuring console sources
  (sources.yaml) for Shaken Fist, oVirt, OpenStack, Proxmox VE, and the
  static driver, including the Shaken Fist offline token exchange

- [Database Schema](/components/kerbside/schema/) - Database tables, columns, and relationships

### Developer Documentation

Guides for working on Kerbside itself:

- [Development](/components/kerbside/development/) - Database migrations, building and
  packaging the Rust proxy, dependency pinning, review tracking,
  vendored web assets, and debugging

- [Releasing](/components/kerbside/releasing/) - Cutting a release: what to check before
  tagging, what `release.yml` does, the two-package lockstep, dev
  releases and pruning them, verification, and the one-time PyPI,
  GitHub and Ansible Galaxy setup

- [Testing](/components/kerbside/testing/) - Running the test suite, the CI tiers and lane
  mechanics, the credential scan and how to accept a finding, the
  Ryll-based harnesses, the oVirt console probe, the Tempest plugin,
  and the load-test container images

- [Direct-qemu Harness](/components/kerbside/direct-qemu-harness/) - Exercising the Rust
  proxy locally against qemu with a mock control plane: end-to-end
  relay, firewall capture, and session-termination checks

- [Proxy backpressure on a shaped link](/components/kerbside/performance/proxy-backpressure/) -
  The shaped-link keypress-to-draw rig (`tools/shaped-link/`) and its
  first results: where the display backlog sits on a slow client link,
  and why the proxy's socket options do not shorten it

- [Streaming and the qemu damage series on a shaped link](/components/kerbside/performance/streaming-rebaseline/) -
  The same rig with spice-server streaming on and the qemu and Linux
  damage patches: most of the slow-link latency was qemu's default
  `streaming-video=off`

- [spice-server's ACK window, observed from the proxy](/components/kerbside/performance/ack-window/) -
  The relay's observation of the display ACK window on the same rig:
  it bounds the slow-link backlog at 2W+1 messages, but does not cap
  throughput on a long, fast link

- [The transcoding display channel on a shaped link](/components/kerbside/performance/transcoding-measurements/) -
  The experimental transcoder against relaying, with and without streaming,
  on links down to 2 Mbit: latency, proxy CPU and memory, and image quality

- [Switching a display channel between relaying and transcoding](/components/kerbside/performance/transcoding-switching/) -
  Moving a live session's display channel between the two modes: what a
  switch costs, and what breaks in remote-viewer and Ryll

- [Transcoding the display channel: the spike's verdict](/components/kerbside/performance/transcoding-spike/) -
  Why the transcoder is not being productised, what it costs per
  session, and what would change the answer

- [A SPICE helper on qemu's D-Bus display, on a shaped link](/components/kerbside/performance/dbus-helper-measurements/) -
  andris on qemu's D-Bus display against qemu's own spice-server, with
  and without streaming, on links down to 2 Mbit: latency, qemu and
  helper CPU and memory, and image quality

- [A SPICE helper on qemu's D-Bus display: the spike's verdict](/components/kerbside/performance/dbus-display-spike/) -
  Why a D-Bus helper is worth productising, on a December 2026
  re-measurement that turned an October no-go; why the slow-link latency
  that decided the first verdict was andris's rather than qemu's, which
  sources could attach a helper, and what remains to be done

- [spice-server patches on a shaped link](/components/kerbside/performance/spice-server-patches/) -
  Which codec the streaming pages really used, the connect crash in every
  released spice-server and its fix, hardware encoding on any GPU, and
  what upgrading 0.15.2 to master gains

- [QUIC against per-channel TCP on a shaped link](/components/kerbside/performance/quic-transport-bench/) -
  A transport-only bench of one QUIC connection with a stream per
  channel against today's connection per channel, under loss: what a
  shared congestion window costs the interactive round trip, and why
  the kernel's BBR is the more interesting result

- [A QUIC client leg: the experiment's verdict](/components/kerbside/performance/quic-experiment/) -
  Why the client leg stays on a TCP connection per channel, what one
  connection per session would have bought and what was never priced,
  the recommendation on exposing UDP, and the kernel congestion
  control finding that came out of it

### Architecture Documentation

Internal design of the Kerbside proxy:

- [Proxy Architecture](/components/kerbside/proxy-architecture/) - Internal architecture including
  the process model, the connection state machine, the relay, and the SPICE
  firewall

- [ARCHITECTURE.md](https://github.com/shakenfist/kerbside/blob/develop/ARCHITECTURE.md) -
  High-level system architecture overview (in project root)

### SPICE Protocol Documentation

Core protocol specifications covering connection handshake, authentication, and
channel message formats:

- [Protocol Overview](/components/kerbside/spice/protocol-overview/) - Introduction to SPICE
  protocol fundamentals including channel types, message structure,
  capabilities, and security model

- [Link Protocol](/components/kerbside/spice/spice-link-protocol/) - Connection handshake details
  including SpiceLinkMess/SpiceLinkReply formats, RSA key exchange, and
  authentication flow

- [Capabilities](/components/kerbside/spice/capabilities/) - Channel capability negotiation
  including common, display, audio, and input capabilities with recommended
  settings, what Kerbside offers and forwards on each leg of a proxied
  channel, and why the reply mask is not a security boundary

- [Channel Protocols](/components/kerbside/spice/channel-protocols/) - Detailed message formats
  for each SPICE channel:
  - Main channel - Session control, channel negotiation
  - Display channel - Screen updates, drawing operations, video streaming
  - Inputs channel - Keyboard and mouse input
  - Cursor channel - Cursor shape and position
  - Playback/Record channels - Audio streaming
  - Smartcard channel - Smart card redirection

- [Compression Protocols](/components/kerbside/spice/compression-protocols/) - LZ and GLZ image
  compression formats used by the display channel, including header formats,
  command encoding, and dictionary-based decompression

- [Keyboard Scancodes](/components/kerbside/spice/scancodes/) - Complete reference for IBM PC XT
  scancodes used by the inputs channel, including standard keys, extended keys
  (E0 prefix), and media/browser keys

### Guest Agent Protocol

Protocol for advanced guest integration features:

- [VD Agent Protocol](/components/kerbside/spice/vd-agent-protocol/) - Guest agent protocol for
  clipboard sharing, file transfer, display configuration, and volume sync

### Device Redirection Protocols

Protocols for redirecting client devices to the virtual machine:

- [USB Redirection](/components/kerbside/spice/usb-redirection/) - USB device redirection
  protocol (usbredir) including all control and data message formats,
  capability negotiation, and device filter rules

### Connection File Extensions

Extensions and interpretations layered on the standard
virt-viewer console.vv format:

- [console.vv Extensions](/components/kerbside/spice/console-vv-extensions/) - ryll-specific
  console.vv keys (`ticket-valid-until`) and standard-key interpretations
  (`delete-this-file=1` as a signal that the ticket is not worth
  replaying). Producers (Kerbside, oVirt, custom gateways) populate these
  to drive client-side behaviour.

## Protocol Implementation Status

| Feature | Status | Notes |
|---------|--------|-------|
| SPICE Link Handshake | Full | Token-based auth extension |
| Main Channel | Full | Session control, agent passthrough |
| Display Channel | Full | All drawing ops, video streaming |
| Inputs Channel | Full | Keyboard, mouse, scancodes |
| Cursor Channel | Full | Shape, position, trail |
| Playback Channel | Proxy | Audio passthrough |
| Record Channel | Proxy | Audio passthrough |
| Smartcard Channel | Proxy | Passthrough |
| USB Redirection | Proxy | Passthrough with hello decoding |
| Port Channel (VMC) | Full | USB redir encapsulation |
| WebDAV Channel | Proxy | Passthrough |
| VD Agent | Proxy | Clipboard/file transfer passthrough |

**Full**: the channel's message types are modelled in the L1 firewall
allowlist (`rust/kerbside-proxy/src/allowlist.rs`); its framed traffic is
classified per message type.
**Proxy**: relayed and framed, but the channel is not individually modelled
(treated as an unmodelled channel by the firewall policy). Message bodies are
relayed opaquely in both cases; the proxy does not decode or log them.

## Quick Reference

### Channel Types

| ID | Channel   | Purpose |
|---:|-----------|---------|
|  1 | main      | Session control |
|  2 | display   | Screen updates |
|  3 | inputs    | Keyboard/mouse |
|  4 | cursor    | Cursor rendering |
|  5 | playback  | Audio output |
|  6 | record    | Audio input |
|  7 | tunnel    | Obsolete |
|  8 | smartcard | Smart card |
|  9 | usbredir  | USB devices |
| 10 | port      | VMC protocol |
| 11 | webdav    | File sharing |

### Error Codes

See [Protocol Overview - Error Codes](/components/kerbside/spice/protocol-overview/#error-codes) for the
complete list of SPICE link error codes.

### Common Capabilities

| Bit | Capability | Description |
|----:|------------|-------------|
| 0 | AuthSelection | Auth mechanism selection |
| 1 | AuthSpice | SPICE native auth |
| 2 | AuthSASL | SASL auth |
| 3 | MiniHeader | Compact message headers |

## Related Projects

[ryll](https://github.com/shakenfist/ryll) is a purpose-built SPICE test
client, written in Rust, originally built to performance-test Kerbside. It
runs on Linux, macOS, and Windows in three modes: a desktop GUI, a headless
mode suited to automation and benchmarking, and a `--web` mode that hosts a
browser frontend tunnelling SPICE over WebRTC (serving the signalling page
directly over HTTPS via `--web-tls-cert`/`--web-tls-key`, with no reverse
proxy required). It operates independently of Kerbside — no Kerbside
installation is needed — but Kerbside operators may find it useful both for
exercising the proxy under realistic workloads from headless mode and, via
the web mode, for providing browser-based access to the same SPICE consoles
in scenarios where installing a native client is not practical. See the
[ryll documentation](https://github.com/shakenfist/ryll/blob/main/docs/index.md)
for an overview, or the
[ryll web frontend guide](https://github.com/shakenfist/ryll/blob/main/docs/web-frontend.md)
for browser-deployment specifics.

## External References

Official SPICE protocol resources:

- [SPICE Protocol Documentation](https://www.spice-space.org/spice-protocol.html)
- [SPICE Protocol Source](https://gitlab.freedesktop.org/spice/spice-protocol)
- [SPICE Server Source](https://gitlab.freedesktop.org/spice/spice)
- [USB Redirection Protocol](https://www.spice-space.org/usbredir.html)
- [usbredir Source](https://gitlab.freedesktop.org/spice/usbredir)
- [usbredir Protocol Spec](https://gitlab.freedesktop.org/spice/usbredir/-/blob/main/docs/usb-redirection-protocol.md)

## Contributing

When adding new protocol support or modifying existing implementations:

1. Update the relevant documentation in this directory
2. Include binary format descriptions with field offsets
3. Document any deviations from the official SPICE protocol
4. Reflect any wire-format changes in the ryll `shakenfist-spice-protocol`
   crate (the proxy's SPICE implementation) and the L1 allowlist in
   `rust/kerbside-proxy/src/allowlist.rs`

## Document Conventions

Throughout this documentation:

- **Binary formats** use little-endian byte order unless noted otherwise
- **Offset** values are in bytes from the start of the structure
- **Size** values are in bytes
- **uint32**, **uint16**, **uint8** refer to unsigned integers
- **int32**, **int16**, **int8** refer to signed integers
- **bytes** refers to raw binary data
- **string** refers to null-terminated ASCII/UTF-8 text
- **S->C** means server to client direction
- **C->S** means client to server direction
