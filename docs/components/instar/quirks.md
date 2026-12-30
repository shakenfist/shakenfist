# qemu-img Quirks

This page describes qemu-img behaviors that instar's default output
reproduces, those it deliberately does not, and how instar handles each case.
It holds the classification of quirks and the flags that control them; the
quirks themselves are on the pages listed under
[The quirks, by subject](#the-quirks-by-subject) and
[Divergences of each subcommand](#divergences-of-each-subcommand).

## Quirk Classification: Safe vs Unsafe

Quirks are classified into two categories based on their security implications:

### Safe Quirks

Safe quirks affect output formatting or calculation methods but do not introduce
security vulnerabilities. Examples include:

- Size rounding (to block or sector boundaries)
- Number formatting (banker's rounding, significant figures)
- VHD size calculation methods

instar **mimics safe quirks by default** for qemu-img compatibility. Use
`--ignore-quirks` to report unrounded values instead.

### Unsafe Quirks

Unsafe quirks are behaviors that can enable security vulnerabilities or
reduce format identification accuracy. Examples include:

- **RAW as fallback format** - Treating any unrecognized file as a valid
  raw disk image, which enables backing file disclosure attacks
- **ISO reported as RAW** - Not detecting ISO 9660 format, reducing format
  visibility for policy decisions

instar **does NOT mimic unsafe quirks by default**. Instead, instar applies
additional validation (e.g., requiring MBR/GPT partition tables for raw images,
detecting ISO 9660 format). Use `--unsafe-quirks` to match qemu-img's behavior
for compatibility testing.

### Summary

| Flag | Safe Quirks | Unsafe Quirks |
|------|-------------|---------------|
| (default) | Enabled (qemu-img compatible) | Disabled (raw needs a partition table) |
| `--ignore-quirks` | Disabled (unrounded output) | Disabled (raw needs a partition table) |
| `--unsafe-quirks` | Enabled (qemu-img compatible) | Enabled (any unrecognised file is raw) |

See [configuration.md](/components/instar/configuration/) for full flag documentation.

## Summary of `--ignore-quirks` Effects

When `--ignore-quirks` is specified:

| Field | Default (qemu-img compatible) | With --ignore-quirks |
|-------|------------------------------|---------------------|
| disk size | Block-rounded (4096 bytes) | Actual file size |
| file length | max(actual, metadata calc) | Actual file size |
| Size formatting | 3 significant figures | 1 decimal place |

## The quirks, by subject

| Page | What it covers |
|------|----------------|
| [Sizes and output](/components/instar/quirks/output/) | Extra detail mode, disk size and file length calculations, block rounding, the size grammar on the command line, human-readable sizes, VHD virtual size, `check` JSON, a raw source's virtual size, and the durability of a finished output |
| [Format detection](/components/instar/quirks/detection/) | Raw as a fallback format, ISO 9660, format handling in `check`, fixed VHD footer probing, Parallels, Bochs, cloop and DMG detection, and QED read refusal |
| [Block tables and copy-on-write](/components/instar/quirks/image-structure/) | The VHDX partial last block, the scope of `check --repair=leaks`, copy-on-write for snapshot-bearing qcow2 images, and invalid qcow2 subcluster entries |
| [VDI](/components/instar/quirks/vdi/) | The VDI read path |
| [Parallels](/components/instar/quirks/parallels/) | The Parallels read path |
| [QCOW1](/components/instar/quirks/qcow1/) | The QCOW1 read path |
| [DMG](/components/instar/quirks/dmg/) | The DMG read path |
| [VHD and VHDX differencing images](/components/instar/quirks/differencing/) | Where instar refuses a differencing image qemu-img reads |

## Divergences of each subcommand

A divergence that belongs to one subcommand is documented on that
subcommand's page:

- [`instar measure`](/components/instar/measure/#known-divergences-from-qemu-img)
- [`instar map`](/components/instar/map/#known-divergences-from-qemu-img)
- [`instar create`](/components/instar/create/#known-divergences-from-qemu-img-create)
- [`instar resize`](/components/instar/resize/#known-divergences-from-qemu-img-resize)
- [`instar rebase`](/components/instar/rebase/#known-divergences-from-qemu-img-rebase)
- [`instar commit`](/components/instar/commit/#known-divergences-from-qemu-img-commit)
- [`instar convert`](/components/instar/convert/#known-divergences-from-qemu-img-convert)
- [`instar dd`](/components/instar/dd/#known-divergences-from-qemu-img-dd)
- [`instar amend`](/components/instar/amend/#known-divergences-from-qemu-img-amend)
- [`instar bitmap`](/components/instar/bitmap/#known-divergences-from-qemu-img-bitmap)
- [`instar bench`](/components/instar/bench/#known-divergences-from-qemu-img-bench)
- [`instar snapshot`](/components/instar/snapshot/#parity-with-qemu-img)

## Adding a quirk

A newly found quirk goes on the page above that it belongs to: a
subcommand's own divergences section, or the subject page here. Add a row
to the tables on this page only when a new subject page is created.
