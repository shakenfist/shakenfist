# Configuration Guide

This document describes instar's configuration options, including command-line
flags and configuration files.

## Command-Line Flags

### Output Control

| Flag | Description |
|------|-------------|
| `--output=human` | Human-readable output (default) |
| `--output=json` | Machine-parseable JSON output |
| `--extra-detail` | Include format-specific details not provided by qemu-img |

#### `--extra-detail`

Includes additional format-specific information that qemu-img does not output.
This provides more comprehensive details about the disk image while maintaining
compatibility with standard output.

Currently supported extra details:

- **VDI format**: image-type, block-size, blocks-in-image, blocks-allocated, uuid
- **LUKS format detection**: Detects LUKS encrypted volumes (qemu-img reports these as "raw")

```bash
# Default: matches qemu-img output
instar info image.vdi

# With --extra-detail: includes VDI-specific fields
instar info --extra-detail image.vdi
# format specific information:
#     image-type: dynamic
#     block-size: 1048576
#     blocks-in-image: 1024
#     blocks-allocated: 0
#     uuid: 12345678-1234-1234-1234-123456789abc
```

**LUKS Detection**

LUKS (Linux Unified Key Setup) encrypted volumes are detected by their magic
bytes but qemu-img does not recognize them, reporting them as "raw" format.
With `--extra-detail`, instar correctly identifies LUKS volumes:

```bash
# Default: matches qemu-img (reports as unknown due to no partition table)
instar info encrypted.luks
# file format: unknown

# With --extra-detail: detects LUKS format
instar info --extra-detail encrypted.luks
# file format: luks
```

### Quirk Control

instar categorizes qemu-img behaviors as "safe quirks" (formatting differences)
and "unsafe quirks" (security-affecting behaviors). See [quirks.md](/components/instar/quirks/)
for the full classification.

| Flag | Safe Quirks | Unsafe Quirks | Use Case |
|------|-------------|---------------|----------|
| (default) | Enabled | Disabled | Production use |
| `--ignore-quirks` | Disabled | Disabled | Unrounded output |
| `--unsafe-quirks` | Enabled | Enabled | Compatibility testing |

#### `--ignore-quirks`

Disables safe quirks, reporting unrounded values:

- Reports actual file sizes instead of block-rounded values
- Uses standard rounding instead of banker's rounding
- Shows precise values instead of 3-significant-figure formatting

This flag is useful when you want accurate filesystem information rather
than qemu-img-compatible output.

```bash
# Default: matches qemu-img output
instar info image.qcow2
# disk size: 196 KiB (rounded to 4K blocks)

# With --ignore-quirks: actual values
instar info --ignore-quirks image.qcow2
# disk size: 191.2 KiB (actual file size)
```

#### `--unsafe-quirks`

Enables unsafe quirks that match qemu-img's behavior but introduce security
vulnerabilities. **Use only for compatibility testing, never in production.**

The primary unsafe quirk is "RAW as fallback format" - treating any file
without a recognized format header as a valid raw disk image. This behavior
enables backing file disclosure attacks (CVE-2015-5163, CVE-2024-32498).

```bash
# Default: rejects files without valid format or partition table
instar info /etc/passwd
# Error: Unknown format (no valid disk image header or partition table)

# With --unsafe-quirks: matches qemu-img's output
instar info --unsafe-quirks /etc/passwd
# file format: raw
# virtual size: 2.5 KiB
```

**Warning**: Never use `--unsafe-quirks` when processing untrusted images.
It exists solely for verifying qemu-img output compatibility in test suites.

### Format Specification

| Flag | Description |
|------|-------------|
| `-f FORMAT` / `--format=FORMAT` | Explicitly specify input format |

When format is specified explicitly, instar skips format auto-detection and
parses the file using the specified format's parser directly.

```bash
instar info --format=qcow2 image.qcow2
```

### Convert Options

| Flag | Description |
|------|-------------|
| `-O FORMAT` / `--output-format=FORMAT` | Output format (raw, qcow2, vmdk, vpc, vhdx) |
| `-c` / `--compress` | Enable zlib compression for QCOW2 output |
| `-S` / `--skip-zeros` | Skip writing zero-filled clusters (default, sparse output) |
| `--no-skip-zeros` | Write all clusters including zeros (dense output) |
| `--cluster-size=N` | Output cluster size for QCOW2 (512 to 65536, default 65536) |
| `-p N` / `--progress=N` | Report progress every N seconds |

#### `-c` / `--compress`

Enables zlib (raw deflate) compression for QCOW2 output, equivalent to
`qemu-img convert -c`. Each non-zero data cluster is compressed and packed
at sector-aligned (512-byte) positions. Clusters that don't compress smaller
than the cluster size are written uncompressed as a fallback.

```bash
# Compressed QCOW2 output
instar convert -c -O qcow2 input.raw output.qcow2

# Requires -O qcow2 (compression only applies to QCOW2 output)
instar convert -c input.raw output.raw  # Error: -c requires -O qcow2
```

#### `-S` / `--skip-zeros` (default)

Skips writing zero-filled clusters to the output, producing a sparse file.
This is enabled by default, matching `qemu-img convert` behavior. The
default can be overridden via the config file:

```toml
[convert]
sparse = false  # Disable sparse output by default
```

Resolution order (first match wins):
1. `--no-skip-zeros` on the command line (forces dense output)
2. `--skip-zeros` / `-S` on the command line (forces sparse output)
3. `convert.sparse` in the config file
4. Default: `true` (sparse output)

For raw output, the output file is truncated to the image's virtual size
after conversion so the apparent file size matches the source image.

### Compare Options

| Flag | Description |
|------|-------------|
| `-s` / `--strict` | Fail immediately if images differ in size |
| `-q` / `--quiet` | Suppress output (exit code only) |

In non-strict mode (default), images of different sizes are considered
identical if the extra sectors in the larger image are all zeros. Strict
mode fails immediately on any size difference, matching `qemu-img compare -s`.

### Backing Chain

| Flag | Description |
|------|-------------|
| `--chain` | Discover and report backing file chain |

See [chain-discovery.md](/components/instar/chain-discovery/) for details on secure backing
chain discovery.

---

## Configuration File

instar reads two TOML files, if they exist. Neither has an extension:

- `/etc/instar/config` (system configuration)
- `~/.config/instar/config` (user configuration)

There is no environment variable or flag naming another file.

### Sections and keys

Keys are kebab-case. `instar config` prints every key with its effective
value, and `instar config --show-sources` also names the file each value
came from.

| Key | Type | Default | Effect |
|-----|------|---------|--------|
| `security.backing-path-allowlist` | list of strings | `["$IMAGE_DIR"]` | Directories a backing file may be opened from. `$IMAGE_DIR` is the input image's directory and `$CWD` the current directory. Read by every operation that walks a chain except `rebase` (see below). See [chain-discovery.md](/components/instar/chain-discovery/#path-validation) |
| `security.max-chain-depth` | integer | `16` | Maximum backing chain depth. Read by every operation that walks a chain except `rebase` (see below) |
| `convert.sparse` | boolean | `true` | Default for `convert`'s `-S` / `--no-skip-zeros`; see [`-S` / `--skip-zeros`](#-s-skip-zeros-default) |

**`rebase` does not read either `security` key.** It builds its chain
with the built-in defaults — the allowlist `["$IMAGE_DIR"]` and the
depth 16 — so widening the allowlist or lowering the depth in a file
changes every other operation and not that one, silently. The values
`instar config` prints are the configured ones either way. This is
[#1086](https://github.com/shakenfist/instar/issues/1086); it is a bug
rather than a design, and this note goes when it is fixed.

The file format also accepts the keys below, and `instar config` displays
them, but no operation reads them yet: setting one changes nothing.

| Section | Keys |
|---------|------|
| `[global]` | `output-format`, `ignore-quirks`, `qemu-version`, `output`, `verbose` |
| `[convert]` | `progress` |
| `[copy]` | `skip-zeros`, `verify` |

### Example Configuration

```toml
# /etc/instar/config or ~/.config/instar/config

[security]
backing-path-allowlist = ["$IMAGE_DIR", "/var/lib/libvirt/images"]
max-chain-depth = 16

[convert]
sparse = true
```

### Configuration Precedence

The files are merged key by key, so a key set in the user file overrides
the same key in the system file and leaves the others alone:

1. Command-line flags (highest priority), where a flag exists for the
   setting; today that is only `convert.sparse`
2. User configuration (`~/.config/instar/config`)
3. System configuration (`/etc/instar/config`)
4. Built-in defaults (lowest priority)

### Invalid files

A mistake in a configuration file is never fatal, so a file that
narrows `security.backing-path-allowlist` can silently stop doing so.
There are two cases, and they need different checks:

- **A key the format does not know is ignored, and the rest of the file
  still applies.** This is the likely typo —
  `backing_path_allowlist` for `backing-path-allowlist`, say — and the
  allowlist falls back to the next layer down, or to the built-in
  `["$IMAGE_DIR"]`. `instar config --validate` does *not* report it:
  it only parses the file, and an unknown key parses. `instar config
  --show-sources` is the check that catches it, because it prints the
  file each value came from, and a key that was dropped reads as
  `(default)` or as the other file.
- **A file that is not valid TOML, or that gives a key a value of the
  wrong type, is ignored as a whole**, without a message, including
  its `security.*` keys. `instar config --validate` reports this file
  and exits non-zero.

So run `instar config --validate` and `instar config --show-sources`
after changing either file: the first finds a file that was thrown
away, the second a key that was.

---

## Environment Variables

| Variable | Description |
|----------|-------------|
| `INSTAR_TESTDATA_PATH` | Test data directory (for development) |
| `INSTAR_BINARY_PATH` | Override instar binary path (for testing) |
| `INSTAR_FETCH_ALLOW_LOOPBACK` | Lets a remote input name a **loopback** address on this machine. It only ever *widens* what instar will dial, and it forgives loopback and nothing else: the cloud metadata address, the private ranges and every other refused class stay refused. Honoured only when set to `1`, `true`, `yes` or `on`. See [Two environment variables](/components/instar/remote-input/#two-environment-variables) |
| `INSTAR_FETCH_TRUST_ANCHOR` | Path to a file holding **one DER-encoded certificate** to trust for an `https://` input *instead of* the compiled-in public roots, not in addition to them. See [Two environment variables](/components/instar/remote-input/#two-environment-variables) |

---

## Security Considerations

### Default Secure Configuration

instar's defaults are chosen for security:

1. **Format validation**: Files must have recognized format headers or valid
   partition tables to be accepted as disk images

2. **Backing files are opened only from the allowlist**: the guest never
   opens a file itself. The host checks each backing reference against
   `security.backing-path-allowlist` (by default, the image's own
   directory) before opening it; see
   [chain-discovery.md](/components/instar/chain-discovery/#path-validation). `rebase`
   checks against the default allowlist rather than the configured one
   ([#1086](https://github.com/shakenfist/instar/issues/1086)), so a
   configuration that widens it does not widen what `rebase` opens

3. **Resource limits**: Operations are bounded by guest memory (32MB) and
   timeout mechanisms

### When to Use `--unsafe-quirks`

The only legitimate use case for `--unsafe-quirks` is compatibility testing
against qemu-img output. For example:

```bash
# In test suite: verify instar matches qemu-img for arbitrary files
instar info --unsafe-quirks test-file.bin > instar.out
qemu-img info test-file.bin > qemu.out
diff instar.out qemu.out
```

Never use `--unsafe-quirks` when:
- Processing user-uploaded images
- Running in production environments
- Handling images from untrusted sources

---

## Related Documentation

- [quirks.md](/components/instar/quirks/) - Detailed quirk documentation and classification
- [format-detection-safety.md](/components/instar/format-detection-safety/) - Security model
- [chain-discovery.md](/components/instar/chain-discovery/) - Backing chain discovery
- [output-formats.md](/components/instar/output-formats/) - Output format details
