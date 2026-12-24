# Installation

Pre-built x86_64 Linux artifacts are published on every release at
[GitHub Releases](https://github.com/shakenfist/instar/releases). Pick
the format that matches your distro.

The published packages require **glibc 2.31 or newer** and **Linux 5.6 or
newer**. The kernel is the binding requirement: opening a path named by an
image uses `openat2`, with no fallback, and a host that satisfies the glibc
floor does not necessarily satisfy the kernel one. Ubuntu 20.04 LTS is the
case that excludes -- its glibc is 2.31, but its stock kernel is 5.4, and the
failure comes at the first backing-chain open rather than at startup. A
container seccomp profile that blocks `openat2` has the same effect. The
release binary is built on Debian 11 (bullseye), so a single artifact runs
across Debian 11+, Ubuntu 22.04 LTS and 24.04 LTS, Fedora, and
Rocky/RHEL 9 and 10. (glibc is forward-compatible: a binary runs on
any host whose glibc is at least the one it was built against.)

## Debian / Ubuntu (.deb)

```bash
VERSION=0.3.0
curl -sLO "https://github.com/shakenfist/instar/releases/download/v${VERSION}/instar_${VERSION}-1_amd64.deb"
sudo apt install "./instar_${VERSION}-1_amd64.deb"
instar --help
```

## Fedora / RHEL / SUSE (.rpm)

```bash
VERSION=0.3.0
curl -sLO "https://github.com/shakenfist/instar/releases/download/v${VERSION}/instar-${VERSION}-1.x86_64.rpm"
sudo dnf install "./instar-${VERSION}-1.x86_64.rpm"
instar --help
```

The packages install the VMM at `/usr/bin/instar` and the sixteen guest
binaries (`.bin` files, loaded into the KVM sandbox at runtime) at
`/usr/lib/instar/`.

They also install a host-side executable, `instar-fetch`, at
`/usr/lib/instar/instar-fetch` (mode 755). It is not a guest binary: instar
starts it as a separate, confined process to serve an input given as a
`file://`, `http://` or `https://` URL (see [info.md](/components/instar/info/)).

## Tarball (any Linux)

```bash
VERSION=0.3.0
curl -sL "https://github.com/shakenfist/instar/releases/download/v${VERSION}/instar-v${VERSION}-x86_64-unknown-linux-gnu.tar.gz" \
  | sudo tar xz -C /usr/local/bin/
instar --help
```

The tarball contains the VMM, the guest `.bin` files and the host-side
`instar-fetch` executable together; instar finds them by looking in the
directory containing the executable, as it does for the packages.

## System requirements

- **Linux** (instar uses KVM for sandboxed image processing)
- **KVM access**: `/dev/kvm` must be accessible
- Your user must be in the `kvm` group (`sudo usermod -aG kvm $USER`)

## Build from source

If you prefer to build from source, see the
[development guide](/components/instar/development/). This requires Docker and a
nightly Rust toolchain (handled automatically by the build container).
