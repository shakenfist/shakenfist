# Backing Chain Discovery

The `instar info --chain` command discovers and displays the complete backing
file chain for disk images. `qemu-img info --backing-chain` does the same job;
instar differs in where each header is parsed and in checking every backing
path before following it (see [Comparison with qemu-img](#comparison-with-qemu-img)).

## Overview

QCOW2 images can have backing files - a chain of images where each overlay
contains only the changed data relative to its parent. When processing such
images, it's critical to know the full chain for security validation and
correct data handling.

```
top.qcow2 (overlay)
    └── middle.qcow2 (intermediate)
            └── base.qcow2 (base image, no backing file)
```

## Usage

```bash
# Discover and display the backing chain
instar info --chain image.qcow2
```

### Example Output

```
Chain: 3 image(s)
  [0] /path/to/top.qcow2 (qcow2) -> middle.qcow2
      virtual size: 10 GiB (10737418240 bytes)
      disk size: 512 KiB (524288 bytes)
      cluster size: 65536 bytes
  [1] /path/to/middle.qcow2 (qcow2) -> base.qcow2
      virtual size: 10 GiB (10737418240 bytes)
      disk size: 1 MiB (1048576 bytes)
      cluster size: 65536 bytes
  [2] /path/to/base.qcow2 (qcow2)
      virtual size: 10 GiB (10737418240 bytes)
      disk size: 500 MiB (524288000 bytes)
      cluster size: 65536 bytes
```

For images without backing files, the chain has a single entry:

```
Chain: 1 image(s)
  [0] /path/to/standalone.qcow2 (qcow2)
      virtual size: 10 GiB (10737418240 bytes)
      disk size: 500 MiB (524288000 bytes)
      cluster size: 65536 bytes
```

### JSON output

`instar info --chain --output json` renders the same chain as a JSON
array, one object per member, top image first. Key names match the
non-chain `--output json` form: `filename`, `format`, `virtual-size`,
`actual-size`, `cluster-size` (omitted when the format has none, as
for raw) and `backing-filename` (the unresolved reference from that
image's own header, present on every member whose header names a
parent). The resolved path of a followed backing file is the next
element's `filename`, not repeated on the referencing element.

`backing-filename` on the **last** element therefore means the listing
is truncated: the walk stopped before resolving that reference, and
the reason is on stderr. A complete chain ends on a member whose
header names no parent, and that member has no `backing-filename`
key. A script that treats the last element as necessarily resolved
will read a truncated chain as a complete one — check for the key, or
check the exit path's stderr, rather than assuming.

```
$ instar info --chain --output json top.qcow2
[
    {
        "filename": "/path/to/top.qcow2",
        "format": "qcow2",
        "virtual-size": 10737418240,
        "actual-size": 524288,
        "cluster-size": 65536,
        "backing-filename": "middle.qcow2"
    },
    {
        "filename": "/path/to/middle.qcow2",
        "format": "qcow2",
        "virtual-size": 10737418240,
        "actual-size": 1048576,
        "cluster-size": 65536,
        "backing-filename": "base.qcow2"
    },
    {
        "filename": "/path/to/base.qcow2",
        "format": "qcow2",
        "virtual-size": 10737418240,
        "actual-size": 524288000,
        "cluster-size": 65536
    }
]
```

## Security

Backing file paths are **untrusted data** embedded in image headers. A
malicious image could reference sensitive system files (e.g., `/etc/shadow`)
in an attempt to exfiltrate data during processing.

### Path Validation

The `--chain` command validates all backing file paths against a security
allowlist before following them. By default, only files in the same directory
as the input image are allowed.

```bash
# This would fail if base.qcow2 tries to reference /etc/passwd
instar info --chain malicious.qcow2
# Error: Backing file '/etc/passwd' is outside allowed paths: ["/path/to/images"]
```

A reference is checked in this order:

1. Its spelling is normalised (`.` and `..` components are resolved
   lexically) and compared with the allowlist before anything on disk is
   looked at. A relative `../` escape is "outside allowed paths" whether
   or not its target exists. A relative reference is joined to the
   image's directory with its symlinks resolved. `$IMAGE_DIR` matches
   that resolved directory and also the directory as you spelled it on
   the command line, unless your spelling contains `..`, so absolute
   references written through a symlinked image directory still work.
2. The reference as written is then resolved one component at a time,
   so symlinks are followed and a `..` after a symlink applies to the
   link's target, just as the kernel and qemu-img apply it. Any step
   that would leave the allowlist, whether through a link or a `..`, is
   refused as outside before the path it leads to is looked at, and the
   error names the reference as spelled and normalised, never the
   link's target.
3. An absolute reference outside the allowlist is never probed. Instar
   instead tries the file of the same name beside the image, for images
   built on another host, and announces it on stderr:
   `instar: using '<name>' beside the image in place of '<reference>'`.
   The same line appears when an absolute reference inside the allowlist
   is missing and the fallback is used. If there is no such file, the
   result is "outside allowed paths", even if the absolute path does not
   exist. `instar commit` never uses the fallback for the file it writes
   into; see [Commit](/components/instar/commit/#-b-resolution).
4. The file is opened with `openat2(RESOLVE_NO_SYMLINKS)`, which repeats
   step 2's finding as a condition the kernel enforces at the moment of
   the open. Validation returns a path, and the open is a second
   resolution of that name, so a component replaced by a symlink in
   between would otherwise be followed out of the allowlist; this way the
   open fails instead. A component replaced by a different *real*
   directory is not refused, and does not need to be: the path is still
   one the allowlist admits. The length instar gives the guest comes from
   that descriptor rather than from a third look at the path. A reference
   naming a FIFO or a socket is refused as what it is, from the
   descriptor the open returned, since neither holds an image (a FIFO is
   not waited on: the open does not block, and a socket cannot be opened
   at all); see [Security](/components/instar/security/#what-a-path-may-name).

Which of those two opens a path gets is carried rather than inferred.
`discover_backing_chain` is told the origin of the image it was handed --
an argument for every caller but `commit`, which hands it a backing
reference it has already resolved -- and sets it to walked at each hop it
takes. A hop left tagged as an argument opens the reference by name and
blocking, which is how a FIFO named as a backing file waited for a writer
that never came; `tools/mutate-differencing.sh` restores exactly that in
`vmm-chain-hop-origin-not-carried`, and the test it names fails by
timing out.

A chain carries the origin of its own top image for the same reason, rather
than letting a reader take index 0 for an argument. `rebase` and `commit`
each attach a parents-only sub-chain, built by stripping the top off a
discovered chain: every entry of one, the first included, is a reference an
image named. A writable slot is the place where the two rules disagree
visibly, because such a slot is opened by name and so may only ever hold a
path the operator typed; `vmm-chain-top-origin-derived-from-position`
restores the positional rule and that refusal is what catches it.

### Configuration

The allowlist can be configured via the config file:

```toml
# ~/.config/instar/config
[security]
# Directories allowed for backing file resolution
# Special markers:
#   $IMAGE_DIR - directory containing the input image
#   $CWD       - current working directory
backing-path-allowlist = [
    "$IMAGE_DIR",                    # Default: same directory as image
    "/var/lib/libvirt/images",       # Add production image directories
]

# Maximum backing chain depth (default: 16)
max-chain-depth = 16
```

### Chain Depth Limit

To prevent infinite loops from circular references, the chain discovery
enforces a maximum depth (default: 16 levels). This is configurable via
`security.max-chain-depth`.

### Circular Reference Detection

If an image chain contains a circular reference (e.g., A → B → A), the
discovery will detect and report it:

```
Error discovering backing chain: Circular reference detected: /path/to/A.qcow2
```

## How It Works

Unlike host-side parsing approaches, instar's chain discovery maintains the
security model by using the **sandboxed info operation** for all format parsing:

1. Run `instar info` (inside KVM sandbox) on the top image
2. Extract the backing file path from the result
3. Validate the path against the security allowlist (on the host)
4. If valid, run `instar info` on the backing file
5. Repeat until reaching an image with no backing file

The one exception is a VMDK descriptor, a text file with no binary header
for the guest to find: the host reads it, and each sparse extent's header,
to resolve the extent files and the `parentFileNameHint`
(`resolve_vmdk_flat_descriptor` in `src/vmm/src/chain.rs`).
[ARCHITECTURE.md](https://github.com/shakenfist/instar/blob/develop/ARCHITECTURE.md#instars-approach)
lists every read the host makes before the guest launches.

A monolithicSparse VMDK's parent is found differently: its descriptor is
embedded in the binary header, so `info` reports the `parentFileNameHint`
as the backing file and discovery follows it like a qcow2 backing file.
Reads of a sparse overlay therefore resolve unallocated grains through
the parent, and an unresolvable parent fails discovery for every caller.
What counts as a recorded parent is `vmdk::parent_hint_from_line`, which
the host's descriptor walk and the guest's `info` both apply, so the two
cannot disagree about whether an image has one.

**Divergences from qemu in how the hint is found.** qemu locates
`parentFileNameHint` with `strstr` over the whole descriptor: the *first*
occurrence wins, and it matches anywhere on a line, including as the tail
of another field's value. instar takes the *last* line whose first
non-whitespace text is the field, so a descriptor carrying the line twice
can name a different parent under each tool. qemu also fails the open on
an unquoted or unterminated value, where instar reads the image as having
no parent; likewise for a value over 1024 bytes (qemu's bound is
`PATH_MAX`) or a hint past the single input sector the guest reads. For
`commit` that is the safe direction, since it then refuses without `-b`;
for `convert`, `dd`, `compare` and `bench` it means unallocated grains
read as zeros where qemu-img would read the parent. Closing this would
need a flag carried across the sandbox boundary so discovery can refuse
such a descriptor; it is not done.

## Supported Formats

Chain discovery works with any format that supports backing files:

| Format | Chain Discovery | Chain Composition |
|--------|------------------|--------------------|
| QCOW2  | ✓ Yes | ✓ Yes |
| QCOW1  | ✓ Yes | ✓ Yes |
| Raw    | No | No |
| VMDK   | ✓ Yes (descriptor parentFileNameHint) | ✓ Yes |
| VHD    | ✓ Yes | ✓ Yes (`convert`, `dd`, `compare`, `bench`, `rebase`) |
| VHDX   | ✓ Yes | ✓ Yes (`convert`, `dd`, `compare`, `bench`, `rebase`) |

Chain discovery resolves a differencing VHD or VHDX parent for `instar
info --chain` and for the five operations listed, each of which composes
the parent's sectors into its own read. `commit` and `check` discover
the same chain but never resolve a differencing parent in it — they
record the reference without following it, because neither composes
sector data from one. `map` and `measure` do not use chain discovery at
all. See "Known limitations" below for the detail.

## Comparison with qemu-img

qemu-img has the same feature. Its manual at QEMU 10.0.0
([`docs/tools/qemu-img.rst`](https://gitlab.com/qemu-project/qemu/-/blob/v10.0.0/docs/tools/qemu-img.rst))
says:

> If a disk image has a backing file chain, information about each disk
> image in the chain can be recursively enumerated by using the option
> `--backing-chain`.

and that `info` "can output in the format *OFMT* which is either `human`
or `json`", where "with `--backing-chain`, it is an array of `ImageInfo`
objects". Both forms walk the chain: run on 2026-12-11, qemu-img 10.0.13
(Debian 13) listed every member of a two-image qcow2 chain in its default
human output too.

What instar's `--chain` does differently:

1. **Where headers are parsed.** Each image's header is parsed by the
   `info` operation inside the KVM guest, and the host handles only the
   result, except for a VMDK descriptor (see
   [How It Works](#how-it-works)). qemu-img parses headers in its own
   process on the host.
2. **Which backing files are opened.** instar checks every reference
   against the allowlist described under [Path Validation](#path-validation)
   before it opens anything. The qemu-img manual describes no restriction
   on where a backing file may be, and on the same day qemu-img 10.0.13
   followed a qcow2 header's absolute reference to a raw file in an
   unrelated directory and reported it as the next chain member.

## Error Handling

| Error | Cause | Resolution |
|-------|-------|------------|
| `Backing file not found` | Referenced file doesn't exist | Check path in image header |
| `Extent file not found` | A VMDK descriptor names an extent file that doesn't exist | Restore the extent file beside the descriptor, or fix the extent line |
| `Backing file outside allowed paths` | Path fails allowlist check | Add directory to `backing-path-allowlist` |
| `Chain depth exceeds maximum` | Chain has too many levels | Increase `max-chain-depth` or investigate chain |
| `Circular reference detected` | Chain loops back to itself | Fix the image chain |
| `Info operation failed` | Image parsing error | Check if image is corrupted |
| `records a reference in Windows convention` | The image names its backing, its external data file or a VMDK parent in Windows convention (`C:\images\base.qcow2`, `C:/images/base.qcow2`, `C:base.qcow2`, `\\server\share\base.qcow2`) | Rewrite the reference as a POSIX path, with `instar rebase -u -b`. The same name is also a legal POSIX file name, so instar refuses it rather than opening whatever sits beside the image under that name; `qemu-img` refuses it too, as an unknown protocol. `create -b` and `rebase -b` refuse to *write* one of these for the same reason, so the remediation cannot hand back the same image |
| `file length of N bytes cannot be rounded up to a whole 512-byte sector` | A source, typically a remote one, advertises a length within 511 bytes of `u64::MAX`, so rounding it up to a sector would wrap to zero | None: the length is impossible. `info` and `convert` refuse the same value, naming what was being rounded |

## Operations Using Chain Discovery

The chain discovery infrastructure is used by the following operations:

- **`instar info --chain`** - Discover and display the full backing chain,
  resolving a differencing VHD or VHDX parent as well as a qcow2 or vmdk one.
- **`instar check --chain`** - Validate entire backing chains for consistency.
  Each backing image is loaded as a separate virtio-block device in the KVM
  guest and checked for format consistency, non-zero virtual size, and QCOW2
  header integrity. Chain errors are reported separately from primary image
  errors. A differencing VHD or VHDX parent in the chain is recorded but not
  resolved — `check` refuses a differencing source outright, so it has
  nothing to validate through one.
- **`instar check`, without `--chain`** - Runs discovery once to confirm the
  image's backing chain opens, because `qemu-img check` opens the whole chain
  and exits 1 when a backing file does not. A `--repair` runs it before the
  guest starts, since a repair writes. Only the refusals that mean a backing
  reference will not open end the command — a missing backing file, one
  outside the allowlist, a circular reference, a chain past the depth limit,
  and a reference in Windows or URL convention. Discovery's other refusals,
  including a format it will not describe and an image its `info` probe
  cannot parse, are left to the guest, which reports them as `check`'s own
  findings.
- **`instar commit`** - Discovers the backing chain to merge an overlay into
  its parent, and resolves the overlay's recorded parent, the image it
  writes into, through the same path validation. A differencing VHD or VHDX
  parent is recorded but not resolved, for the same reason as `check`.
- **`instar compare`** - Automatically discovers backing chains for both images
  being compared, resolving a differencing VHD or VHDX parent in either
  chain as well as a qcow2 or vmdk one. All chain images are loaded as
  separate virtio-block devices in the KVM guest. Unallocated clusters are
  resolved by walking the backing chain, so overlay images compare correctly
  against their flattened equivalents. Supports multi-level chains (e.g.,
  top -> mid -> base) and chains on both sides of the comparison.
- **`instar convert`** / **`instar dd`** - Discover the backing chain for the
  input image, resolving a differencing VHD or VHDX parent as well as a
  qcow2 or vmdk one, and load all chain images as separate virtio-block
  devices for flattening. The guest walks the chain to resolve unallocated
  or parent-owned sectors, producing a standalone output image with no
  backing dependencies.
- **`instar bench`** / **`instar rebase`** - Also resolve a differencing VHD
  or VHDX parent in the chain they read, so the sectors the top image
  leaves to its parent are served from the parent rather than silently
  skipped. A rebase detach covers the whole virtual size; a benchmark
  covers only the offsets it was asked to read.

## External data files at any depth

A qcow2 anywhere in the chain may have an external data file. Discovery
resolves each against the allowlist and records it on the image that
owns it; the device table then places it in the slot directly after its
owner and writes that slot's index into the owner's `data_device_idx`,
which is the arrangement the top image has always had. The guest's chain
reader steps over a slot marked as a data device whatever its depth, so
nothing in the guest distinguishes the top image's data file from a
backing image's.

A *reporting* caller resolves only the top image's. It reads no member's
content, so a backing image's data file would occupy a device slot
nothing reads, and resolving it would let a data file outside the
allowlist turn a chain listing into an error. `instar info --chain` is
how an operator diagnoses a chain they cannot otherwise open, so it
goes on describing one it would refuse to read.

Until #806 a composing caller was refused by name instead ("external
data files are only supported on the top image of a chain"), which had
replaced an earlier in-guest failure that gave no reason at all --
"convert operation failed", "Input/output error", a rebase blaming the
overlay's header.

## Known limitations

### A differencing VHD or VHDX parent is resolved only by the operations that read it

`discover_backing_chain` takes two things that together decide what it
does with a VHD (`disk_type == 4`) or VHDX (`HasParent` set) parent: what
the caller will do with the chain (report it, or compose sector data from
it), and, for a composing caller, whether that specific operation can
read a differencing parent at all. An operation that will read the
parent's sectors — `convert`, `dd`, `compare`, `bench` and `rebase` —
resolves it through the same allowlist and depth-limit checks described
above for a qcow2 backing file. An operation that discovers the chain but
will not read a differencing parent — `check` and `commit`, each of which
refuses or does not reach such a source — records the reference (so
`instar info` can still report it) without resolving or opening it. This
split exists so that a refusal is never contingent on whether the parent
file happens to exist: an operation that cannot compose a differencing
source refuses it before the parent's presence or absence could change
the answer, rather than resolving it just to throw the result away. The
*reporting* walk behind `instar info --chain` resolves the parent
unconditionally, whatever the checked-out image's own operation could do
with one, because it has no refusal to make contingent on the parent's
presence — and continues the listing into it:

```
$ instar info --chain vhd-diff-child-aligned.vhd
Chain: 2 image(s)
  [0] /abs/path/vhd-diff-child-aligned.vhd (vpc) -> vhd-diff-parent.vhd
      virtual size: 16 MiB (16777216 bytes)
      disk size: 4 MiB (4198912 bytes)
      cluster size: 2097152 bytes
  [1] /abs/path/vhd-diff-parent.vhd (vpc)
      ...
```

When the reporting walk cannot resolve a parent, it ends the listing at
the last image it did resolve — that image's own unresolved reference
stays in the printed line (`-> vhd-diff-parent.vhd`) exactly as it
always has — and `instar info --chain` still exits 0. A single line
names the reason on stderr:

```
instar: backing chain stops at <child absolute path>: parent '<reference>' <reason>
```

`<reason>` is one of: the reference is written in Windows convention and
cannot be resolved on this host; it is outside the backing file
allowlist; it was not found; it would exceed the maximum backing chain
depth; it is already in the chain (circular reference); or it could not
be resolved, for any other reason. `absolute_win32_path` and
`volume_path` VHDX locator values (`C:\images\parent.vhdx`,
`\\?\Volume{GUID}\...`) are reported verbatim, by design, and are
deliberately never rewritten into POSIX convention before that check
runs — inventing a host path out of a drive letter and then testing the
invention against the allowlist would be a path-traversal primitive, not
a convenience, so a locator of this kind always ends the walk with the
Windows-absolute-path reason, never a "not found" one. Only the Windows
conventions are classified this way. A protocol-style reference
(`http://host/path`, `nbd:host:port`, `json:{...}`) is something
`qemu-img` would hand to a protocol driver, but instar treats it as a
relative POSIX file name, joins it onto the image's directory and
resolves it like any other — so a file planted at
`<dir>/http:/host/path` would be opened. The allowlist still bounds
where that can land, and treating these as file names rather than
protocols is the safer choice the CVE-2024-4467 tests pin; whether to
refuse a leading `<scheme>:` outright is an open policy question rather
than something this check decides. A relative VHDX
locator does not have this problem: it arrives already rendered into
POSIX convention (`vhdx-diff-parent.vhdx`, not `.\vhdx-diff-parent.vhdx`)
before the host ever sees it, and resolves like any other relative name.

Resolving a reference answers only from filesystem state inside the
allowlist. Whether a path outside it exists changes neither the result
nor the message, so the reasons above reveal nothing about the rest of
the host and are safe to return to whoever supplied the image. The
trade-off is that a reference spelled outside the allowlist which would
only reach it through a symlink outside the allowlist is refused (or
takes the same-name fallback described under Path Validation), because
proving otherwise would mean probing outside the allowlist. See
[issue #611](https://github.com/shakenfist/instar/issues/611).

The fail-soft covers resolving the parent reference and one step past
it: a parent that resolved and then turned out to be unusable. Both
specifications require a differencing child's parent to be the same
format as the child, which instar now checks — before the parent is
listed, and before it is attached as a device. Measured against
`vhd-diff-child-aligned.vhd` with a file of the parent's name
substituted:

| Resolved parent | `info --chain` | an operation that reads it |
|---|---|---|
| a VHD or VHDX, as the format requires | lists it, exits 0 | reads it |
| a self-contained qcow2 | ends the listing at the child, exits 0 | refuses, naming both images |
| an unidentifiable file | ends the listing at the child, exits 0 | refuses, naming both images |
| a qcow2 whose own backing file is missing | ends the listing at the child, exits 0 | refuses, naming both images |
| a detected-but-unsupported format such as qed | ends the listing at the child, exits 0 | refuses, as it does at any chain position |
| anything, when instar cannot start a guest at all | fails, naming the sandbox failure | fails the same way |

```
$ instar info --chain child.vhd
Chain: 1 image(s)
  [0] /abs/path/child.vhd (vpc) -> vhd-diff-parent.vhd
      ...
instar: backing chain stops at /abs/path/child.vhd: its parent
/abs/path/vhd-diff-parent.vhd is qcow2, and a differencing vpc child's
parent must be vpc too

$ instar convert -O raw child.vhd out.raw
Error: "error discovering backing chain for child.vhd: /abs/path/child.vhd
is a differencing vpc image, so its parent must be vpc too, but
/abs/path/vhd-diff-parent.vhd is qcow2"
```

The last three rows used to exit non-zero for `info --chain`, and the
first two of them used to be *listed*: a qcow2 was reported as a VHD's
parent and `convert` of that chain exited 0, composing a qcow2's bytes
through the VHD parent arm
([issue #608](https://github.com/shakenfist/instar/issues/608)). The
softening is confined to a differencing link, like the resolution
fail-soft above it: a qcow2 chain whose own backing file is missing
still exits non-zero for every caller, because that is not a
differencing hop and those formats compose.

The last row is not the image's business at all. `execute_info_operation`
raises one error type for two unrelated things: the guest ran and could
not describe the image, and instar could not run a guest -- `/dev/kvm`
gone, a guest binary missing, a register ioctl the kernel refused, a
vCPU that would not enter. The error says which it is, and only the
first is a dead end the walk may swallow; swallowing the second would
report instar's own breakage as the chain's shape
(issue #982). It reaches that arm rarely, because the same environment
usually fails the top-of-chain call first, which propagates; the window
is a failure that starts between the child's info run and the parent's.

`instar info` reports and refuses nothing (see [info.md](/components/instar/info/)), so
`info --chain` exiting non-zero because a parent happened to be absent
would be a worse regression than the one-image listing it replaces.
Contrast qcow2 and VMDK: `info --chain` on either with a missing backing
file still exits non-zero, deliberately, because those formats compose
today — a listing that quietly stopped short would disagree with what
the very next `convert` of the same image does. VHD and VHDX now carry
the same disagreement to protect for five operations, and `info --chain`
resolves their parent unconditionally regardless.

This is no longer "discovery, not composition" for every caller: `convert`,
`dd`, `compare`, `bench` and `rebase` read a resolved VHD or VHDX
parent's sector data, exactly like any other chain member. The invariant
that survives is the one the differencing work established at the
outset: an operation must never resolve a parent it will not go on to
read. An
operation that cannot compose a differencing source refuses it before the
parent's presence or absence could change the answer — resolving the
parent only to discard the result would make the same differencing image
give a typed refusal when its parent happened to sit beside it and a path
error when it did not, and a refusal that depends on a file the operation
is not going to read is not a refusal. That is why `check` and `commit`
still record the reference without resolving it, and why `instar info
--chain`, which has no refusal to protect, resolves unconditionally.

Three lists worth keeping distinct, because they are not the same set.
The operations that *resolve* a differencing parent — composing sector
data from it — are `convert`, `dd`, `compare`, `bench` and `rebase`, plus
`info --chain`'s reporting walk, which resolves one without composing
anything. The operations that discover a chain but never resolve a
differencing parent in it are `check` and `commit`. The operations that
refuse *every* differencing source outright are `measure` and `map`,
neither of which uses chain discovery at all; `check` also refuses one,
through its own guest-side check rather than through chain discovery, so
it refuses regardless of whether `--chain` walked anything. `commit` and
`rebase` separately reject a VHD or VHDX source before any parent is
considered, for an unrelated reason: neither operation supports those
formats as the file being acted on at all (`commit` and `rebase` are
qcow2 and VMDK only) — so that refusal is not a differencing refusal and
would stand even for a VHD with no parent. See the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for the full per-op
record.
