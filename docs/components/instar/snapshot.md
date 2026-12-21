# `instar snapshot` — manage internal qcow2 snapshots

`instar snapshot` lists, creates, applies, and deletes the
internal snapshots of a qcow2 image. It is the safe, sandboxed
equivalent of `qemu-img snapshot`: list output is byte-identical
to `qemu-img snapshot -l`, in the layout of the qemu-img it detects
(the columns changed at 9.0), and the three
mutating modes produce images that are bit-for-bit identical to
qemu-img's given identical inputs, modulo the documented
freed-cluster and file-tail notes below.

`--list` accepts an `http://` or `https://` URL and the mutating modes refuse one; see [remote-input.md](/components/instar/remote-input/).

The `snapshot.bin` guest runs in the KVM sandbox. The host opens
the image read-write as input device 0 and dispatches; the guest
does every parse, every refcount mutation, every L1 copy, and
every header rewrite via `write_input_sector(0, ...)`, with
explicit `fsync_input` barriers between write groups. Untrusted
image metadata never touches the host.

## Synopsis

```
instar snapshot [OPTIONS] FILENAME
```

Mode flags (mutually exclusive; omitting all of them defaults to
list, like qemu-img):

```
  -l, --list               List snapshots (read-only, default)
  -c, --create <NAME>      Create a snapshot named NAME; the ID
                           is auto-assigned (max existing ID + 1)
  -a, --apply <SNAPSHOT>   Apply ("goto") a snapshot by ID or name
  -d, --delete <SNAPSHOT>  Delete a snapshot by name
```

Common options:

```
  -f, --format <FMT>       Format hint; must be qcow2 (any other
                           format is refused with qemu's "does not
                           support image snapshots" error)
  -q, --quiet              Accepted for qemu-img compatibility.
                           No visible effect for any snapshot mode
                           under either tool: success is always
                           silent, errors always print.
  -U, --force-share        List-only no-op (instar takes no image
                           locks). Combined with -c/-d/-a it is
                           refused host-side before any file
                           access, matching qemu's substance.
      --output <FORMAT>    human (default) | json. JSON is an
                           instar extension; qemu-img snapshot -l
                           is human-only.
      --qemu-version <V>   Emulate this qemu-img version's list
                           layout (the columns changed at 9.0).
```

`--image-opts` is rejected with a clear error (consistent with
`measure`, `map`, etc.). The full flag surface is reported by
`instar snapshot --help`.

## Matcher semantics: `-d` and `-a` are asymmetric

qemu 10.x resolves the two mutating arguments through
*different* matchers, and instar matches each exactly (the
cross-version notes are under
[`snapshot -d` (delete) quirks](#snapshot--d-delete-quirks) and
[`snapshot -a` (apply) quirks](#snapshot--a-apply-quirks)):

| Mode | qemu matcher | Semantics |
|------|--------------|-----------|
| `-d` | `bdrv_snapshot_find` | **name only**, first match in table order |
| `-a` | `find_snapshot_by_id_or_name` | one full pass over the table comparing **IDs**, then — only if no ID matched — a second full pass comparing **names** |

The two-full-pass structure means a *later* entry matching by ID
beats an *earlier* entry matching by name. On an image with
`id=1 name="2"` and `id=2 name="x"`, `-a 2` applies the snapshot
with **ID 2** (the one named "x"), while `-d 2` deletes the one
**named** "2"; a pure-ID argument (`-a 1`) works for apply but is
not-found for delete. `instar convert --snapshot` uses the same
ID-then-name resolver as `-a` (it mirrors `qemu-img convert -l`;
see [convert's `--snapshot` divergence](/components/instar/convert/#--snapshot-resolves-id-then-name-over-a-bounded-16-entry-table),
including its bounded 16-entry lookup cap).

## List mode

```
instar snapshot -l image.qcow2
TZ=UTC instar snapshot -l image.qcow2     # deterministic DATE column
instar snapshot --output=json image.qcow2
```

Human output is byte-identical to `qemu-img snapshot -l`. In the
modern (qemu ≥ 9.0) layout that means: `Snapshot list:` prefix (only when at
least one snapshot exists; an empty table prints nothing and
exits 0), the `ID TAG VM_SIZE DATE VM_CLOCK ICOUNT` header, dates
rendered in **local time** (pin `TZ=UTC` for reproducible
output), 4-digit-hour VM clock, `--` for an absent icount, and
ID/TAG columns padded by **byte** length so multibyte UTF-8 names
lay out exactly as qemu's C `printf` does. Names up to the
255-byte on-disk maximum list in full. A hand-crafted zero
`date_sec` renders the Unix epoch, exactly like qemu. Details and
history for each of these behaviours are under
[Parity with qemu-img](#parity-with-qemu-img).

### The column layout changed at qemu 9.0

qemu-img reworked the list layout in **9.0.0**, and instar emits
whichever form matches the qemu-img it detects. The difference is more
than the column titles: the older layout concatenates its fields with
no separators at different widths, and its VM clock has 2-digit hours.

```
$ instar snapshot -l --qemu-version 8.2 image.qcow2      # 6.0 - 8.2
Snapshot list:
ID        TAG               VM SIZE                DATE     VM CLOCK     ICOUNT
1         first                 0 B 2026-01-01 00:00:00 00:00:00.000          0

$ instar snapshot -l --qemu-version 9.0 image.qcow2      # 9.0 and later
Snapshot list:
ID      TAG               VM_SIZE                DATE        VM_CLOCK     ICOUNT
1       first                 0 B 2026-01-01 00:00:00  0000:00:00.000          0
```

Both forms are byte-identical to the corresponding real qemu-img, and
the cross-version baselines record both families.

`--output=json` emits a flat array whose key names mirror qemu's
QMP `SnapshotInfo` (`id`, `name`, `vm-state-size`, `date`,
`vm-clock`, `icount` — `null` when absent), so QMP consumers can
reuse their parsers. The `date` object carries the raw numeric
seconds (since the Unix epoch) and nanoseconds subsecond
component, independent of TZ, so JSON consumers do not need to
round-trip the human-readable column to recover the underlying
timestamp.

## Mutating modes

```
instar snapshot -c before-upgrade image.qcow2
instar snapshot -a before-upgrade image.qcow2
instar snapshot -d before-upgrade image.qcow2
```

All three modes are qcow2 v2/v3 only and run entirely in the
guest. Success is silent (exit 0); failures print to stderr and
exit 1 with the image untouched up to the documented commit
points.

### Feature gates and refusals

The mutating modes share a uniform gate set (list mode works on
all of these; the gates protect the write path). Each is refused
with `ERROR_UNSUPPORTED_FEATURE`:

- `refcount_bits != 16` (a different `refcount_order`) — refused
  (`-c`/`-d`/`-a` use the v1 16-bit-refcount allocator; 16 is the
  qemu default for v3 and the only width v2 uses).
- Compressed clusters (zstd header bit, or any zlib-compressed
  cluster found during the walk) — refused; refcounting a
  compressed extent needs a multi-cluster walk deferred to
  future work.
- Encrypted images, external data files, dirty bitmaps —
  refused (these change refcount semantics or need write paths
  instar does not have yet).
- Dirty / corrupt images — refused; qemu auto-repairs a dirty
  lazy-refcounts image on RW open, instar will not mutate on top
  of untrustworthy refcounts. Run `qemu-img check -r all` first to
  clear the dirty bit, then retry.

### v1 limits

- **16-snapshot cap**: `-c` refuses to create the 17th snapshot;
  see [`snapshot -c` (create) quirks](#snapshot--c-create-quirks).
- **No refcount-structure growth**: allocation comes only from
  the refblocks already present in the image; see
  [`snapshot -c` (create) quirks](#snapshot--c-create-quirks).
- **Names**: longer than 255 bytes refused loudly (qemu silently
  truncates); empty names refused on create (qemu accepts), but
  `-d ''` still deletes an empty-named snapshot for parity. See
  [`snapshot -c` (create) quirks](#snapshot--c-create-quirks) and
  [`snapshot -d` (delete) quirks](#snapshot--d-delete-quirks).
- **Apply after resize refused**: see
  [`snapshot -a` (apply) quirks](#snapshot--a-apply-quirks).

### Crash safety

Each mutating mode writes back in `fsync`-separated groups with
a single commit point, adopting qemu's ordering (condensed here
from the guest's module docs; the full group-by-group breakdown
lives in
[docs/qcow2/qcow2-snapshots.md](/components/instar/qcow2/qcow2-snapshots/)):

- **create**: data/L2 refcount increments, the L1 copy, and the
  rewritten active L1 first; then the new snapshot table; then
  the 12-byte header write at offset 60 (`nb_snapshots` +
  `snapshots_offset`) — the commit point; then the old table is
  freed.
- **delete**: a read-only precheck before any write; the
  compacted table; the header write (commit point); then the
  decrements, the COPIED-flag refresh, and the surviving L2
  write-backs.
- **apply**: refcount increments; the snapshot's raw L1 over the
  active L1 (commit point); then decrements plus a final-state
  COPIED refresh. Apply touches no timestamps, no snapshot-table
  bytes, and no header bytes.

A crash before a commit point leaves the old state
authoritative with at worst orphaned clusters; a crash after
leaves the new state authoritative with repairable leaks and/or
stale COPIED flags — `qemu-img check -r` repairs either side;
no ordering ever produces a dangling reference.

## Parity with qemu-img

- **List**: byte-identical to `qemu-img snapshot -l` across the
  baselined fixtures and every name shape qemu can create.
- **Mutations**: byte-identical post-op images given
  byte-identical inputs, when the qemu side runs with
  `--image-opts driver=qcow2,file.filename=...,file.discard=ignore`
  (see freed-cluster bytes under
  [`snapshot -d` (delete) quirks](#snapshot--d-delete-quirks)).
  All *live* metadata (snapshot table, L1 copies, refcounts,
  COPIED flags) is identical either way and `qemu-img check` is
  clean.

The remaining notes cover the divergences, each with its
discovery history. The sector-granular file tail and the
inter-entry table padding are in
[`snapshot -c` (create) quirks](#snapshot--c-create-quirks) and
[Inter-entry snapshot-table padding bytes may differ](#inter-entry-snapshot-table-padding-bytes-may-differ).

### Bare `snapshot FILE` defaults to list mode

`qemu-img snapshot` documents `-l` as "the default" — running
`qemu-img snapshot image.qcow2` without a mode flag lists the
snapshot table and exits 0. Previously, instar's clap ArgGroup
had `required = true`, so the bare form produced a clap usage error
(exit 2). This is now fixed: the ArgGroup is `required = false`,
and `run_snapshot` routes an absent mode flag to the real list path
(`run_snapshot_list`), producing byte-identical output to the
explicit `-l` form.

### `--force-share` (`-U`) is list-only

`qemu-img` refuses `-U` combined with any mutating mode (`-c`, `-d`,
`-a`) with exit 1 and the message:

```
qemu-img: Could not open 'IMAGE': force-share=on can only be used with read-only images
```

Previously, instar accepted `-U` with mutating modes and
performed the mutation (the flag was plumbed to the guest but
unenforced at the host). A host-side gate exists in
`run_snapshot` that fires before any file access: `-U` combined with
`-c`, `-d`, or `-a` exits 1 with:

```
snapshot: --force-share (-U) can only be used with read-only operations; -l is the only sharing-safe mode
```

The message wording differs from qemu's (which mentions
`force-share=on` and "read-only images" — artefacts of qemu's
open-flags machinery). The substance is the same: refusal, exit 1,
image untouched.

`-U -l` is accepted by both tools. instar takes no image locks, so
the flag is a no-op for the read-only path; the bit is still
forwarded to the guest via `FLAG_FORCE_SHARE` but the guest likewise
ignores it.

### `-q` is a no-op for all snapshot modes

`-q` (quiet) has no visible effect on any snapshot mode under either
tool:

- `-c` (create): success is always silent (no stdout line exists to
  suppress; `qemu-img snapshot -c` prints nothing on success and
  exits 0, and instar matches that). `-q` changes nothing.
- `-d` (delete): success is always silent. Error messages (e.g.
  "snapshot not found") are printed to stderr and are **not**
  suppressed by `-q` under either tool; both exit 1.
- `-a` (apply): success is always silent. Error messages not
  suppressed.
- `-l` (list): the snapshot table goes to stdout regardless of `-q`.

The flag is accepted for CLI compatibility and forwarded to the guest
via `FLAG_QUIET`, but the guest likewise ignores it for all modes
implemented so far.

### Mixed mode flags: clap exits 2, qemu exits 1

Supplying two or more mode flags (`-c snap -d snap`, `-l -c snap`,
etc.) is a mutually-exclusive-argument violation under both tools,
but the exit codes and messages differ:

- `qemu-img`: prints `Cannot mix '-l', '-a', '-c', '-d'`, exits 1.
- `instar`: clap detects the conflict at parse time, prints its own
  usage-error message, exits 2.

The behaviours agree in substance (refusal, non-zero exit, no image
access); the exit code and message differ cosmetically. Fighting clap
for a one-digit exit-code delta buys nothing — instar's other
subcommands already expose clap usage-error semantics — so this
divergence is documented rather than fixed.

### `DATE` column is rendered in local time

`instar snapshot -l` formats the `DATE` column using the host's
local timezone, matching `qemu-img snapshot -l`'s behaviour
(both use `strftime("%Y-%m-%d %H:%M:%S", localtime(&date_sec))`).
For deterministic output (CI runs, cross-version baselines, byte-
exact diff harnesses), set `TZ=UTC` in the environment before
invoking either tool. Without `TZ=UTC` the rendered date depends
on the operator's locale and the two tools' output will only
match when they're invoked under the same TZ.

The `--output=json` form is an instar extension; see
[List mode](#list-mode) for its `date` object.

### TAG / ID columns pad to a byte-measured minimum width

qemu's `qemu-img snapshot -l` renders rows with C
`printf("%-7s %-16s …")`, whose minimum field widths count
**bytes**. Rust's `{:<7}` / `{:<16}` count chars, which over-pads
multibyte UTF-8 names (`snäp-名前` is 7 chars but 12 bytes).
instar's renderer pads the ID and TAG columns by byte length so
the row layout is byte-identical to qemu's for any name. Found
by the snapshot differential fuzzer on its first
smoke run — the fixture names were all ASCII, where
the two semantics agree.

### Inter-entry snapshot-table padding bytes may differ

Snapshot-table entries start 8-aligned, leaving up to 7 padding
bytes between an entry's unaligned end and the next entry's
start. instar serializes the whole table with zeroed gaps;
qemu's `qcow2_write_snapshots` writes each entry field-by-field
and never touches the pad bytes. On a table allocated into a
**reused** (previously freed, dirty) cluster — e.g. a create or
delete following an apply that freed data clusters — qemu's
padding therefore retains stale bytes while instar's reads zero.
Both images are valid: the padding is dead bytes no parser
reads. Unreachable in the byte-identity matrices
(their tables always landed in fresh zero clusters); found by
the differential fuzzer, whose comparator zeroes the
live table's pad bytes on both sides per step, alongside its
date normalization.

### Snapshot names are rendered raw, like qemu-img

`instar snapshot -l` writes snapshot IDs and names to stdout
byte-for-byte as stored in the image, exactly as `qemu-img
snapshot -l` does (qemu `printf`s them raw). A hostile image can
therefore embed terminal control characters (ANSI escapes,
carriage returns, newlines) in a snapshot name and have them
reach the operator's terminal — a cosmetic output-spoofing
vector, raised by a pre-push security review and
**accepted deliberately as qemu-img parity**: sanitizing would
break the byte-identical `-l` contract the cross-version
baselines and harnesses pin. The JSON output path escapes per
the JSON spec (`"`, `\`, and C0 controls) and is the right
choice for untrusted automation. Pipe human output through
`less` or similar when listing images you do not trust.

### Zero `date_sec` renders the epoch (since fixed)

For a snapshot-table entry whose `date_sec` is 0, `instar
snapshot -l` renders the Unix epoch in local time
(`1970-01-01 00:00:00` under `TZ=UTC`), byte-identical to
`qemu-img snapshot -l`, which feeds 0 through `localtime` like
any other value. instar originally early-returned a blank
`DATE` column here; the divergence was resolved
in favour of parity (the project's standing
principle) and removed the early return — the `localtime_r`
path handles 0 fine, and the JSON output path carries raw
numeric date fields either way.

The input is degenerate: it is unreachable via qemu-created
images — both `qemu-img snapshot -c` and `instar snapshot -c`
always stamp the wall-clock creation time, so a zero `date_sec`
requires a hand-crafted table. The original divergence was
found by the date-normalization probes,
which is why the differential fuzzer's comparator normalizes
`date_sec`/`date_nsec` to a fixed **nonzero** sentinel
(`0x60000000`/`0`): with the nonzero value both tools rendered
identically even before the fix, and nothing depends on the
zero case, so the sentinel stays as-is.

### `vm_state_size == 0` renders as `0 B`

qemu's `qemu-img snapshot -l` uses `size_to_str()` for the
`VM_SIZE` column, which emits the literal string `"0 B"` for a
zero `vm_state_size`. The shared `format_size_human(_, qemu_compat
= true)` helper used elsewhere in instar (e.g. `instar info`)
returns the bare string `"0"` for zero bytes, matching qemu-img's
**info** output. The snapshot renderer therefore wraps the helper
with a `0`-byte short-circuit so the `VM_SIZE` column matches the
qemu-img snapshot dump rather than the qemu-img info dump.

### Cross-version listing format: instar follows the detected qemu-img

`qemu-img snapshot -l` output changed format between qemu 8.x and
9.0 (see [The column layout changed at qemu
9.0](#the-column-layout-changed-at-qemu-90) for an example of each
form). The cross-version baseline matrix captures exactly
two profile families:

- **Old format** (qemu 6.0.0 through 8.2.x): column headers `VM
 SIZE` and `VM CLOCK` (space-separated), clock rendered with
 2-digit hours (`00:00:00.000`).
- **New format** (qemu 9.0.0 onward): column headers `VM_SIZE` and
 `VM_CLOCK` (underscore-separated), clock rendered with 4-digit
 hours (`0000:00:00.000`), matching instar's renderer.

instar renders both, choosing from the detected qemu-img's
profile (`snapshot_underscored_columns`, true from 9.0). The
integration tests (`tests/test_snapshot.py:TestSnapshotListHuman`)
compare `instar snapshot -l` byte for byte against the baseline
for the profile the host's qemu-img resolves to, old or new. The
raw per-version baselines for all 80
matrix versions live in
`instar-testdata/expected-outputs/snapshot-list-human/`.

### Snapshot names up to 255 bytes are listed in full

`SnapshotEntry::name` was widened from `[u8; 64]` to `[u8; 256]`
and the parser's copy cap raised from `.min(63)` to `.min(255)`.
The wire record's `name` field is 256 bytes, so no truncation
occurs for any name qemu-img can produce (qemu caps creation at
255 bytes). Fixture `snap-qcow2-longname` (200-byte name) in the baseline matrix produces byte-identical output to
`qemu-img snapshot -l`.

**Residual note**: names longer than the 256-byte wire buffer
(i.e. longer than 255 usable bytes) would still be silently
truncated at the converter. This is unreachable via `qemu-img
snapshot -c`, which caps creation at 255 bytes; instar's own
create path refuses 256+ byte names with an error.

### `snapshot -c` (create) quirks

The following apply to `instar snapshot -c NAME` (create mode).
The feature gates (`refcount_bits != 16`, dirty / corrupt images,
compressed clusters, external data file / encryption / dirty
bitmaps) are the uniform set described under
[Feature gates and refusals](#feature-gates-and-refusals); `-c`
refuses them with `ERROR_UNSUPPORTED_FEATURE`, and list mode still
works on those images. `-q` is covered by
[`-q` is a no-op for all snapshot modes](#-q-is-a-no-op-for-all-snapshot-modes).

- **Duplicate names are allowed.** Creating two snapshots with the
  same `NAME` succeeds and yields two distinct entries (IDs `1`
  and `2`, both tagged `NAME`), matching `qemu-img snapshot -c`
  exactly. There is *no* "already exists" error — that message
  belongs to QEMU's HMP `savevm`, not to `qemu-img snapshot -c`.
  (`ERROR_DUPLICATE_NAME` remains reserved in the ABI for a future
  savevm-style mode.)

- **16-snapshot cap.** instar v1 refuses to create the 17th
  snapshot (`ERROR_SNAPSHOT_TABLE_FULL`). The qcow2 spec allows up
  to 65536; raising the cap is future work. Delete a snapshot
  first, or use `qemu-img` for images that need more than 16.

- **Create may exhaust the image's existing refblocks.** instar
  v1 allocates new clusters (the snapshot's L1 copy, the
  reallocated snapshot table) only from the refblocks already
  present in the image's refcount table — it never allocates a
  new refblock and never grows the refcount table. When no free
  run remains in the present refblocks, `-c` fails with
  `ERROR_ALLOCATION_FAILED` ("no free clusters available") and
  the image is untouched; `qemu-img snapshot -c` grows the
  refcount structures and succeeds. In practice this bites at
  small cluster sizes, where per-create allocations are many
  clusters (at `cluster_size=512` a 64M image's L1 copy alone is
  32 clusters) and each refblock covers little file range. Found
  by the differential fuzzer; its chain generator pairs
  512-byte clusters only with 4M images (the matrix
  pairing). instar does not yet grow refcount structures during a
  snapshot create.

- **Names longer than 255 bytes are refused (not truncated).**
  The qcow2 on-disk `name` field tops out at 255 usable bytes.
  `qemu-img snapshot -c` *silently truncates* a longer name to 255
  bytes and exits 0; instar refuses loudly with a clear host-side
  error instead, on the principle that silently dropping bytes the
  user typed is surprising. An **empty** name is likewise refused
  (qemu-img accepts an empty name); supply a non-empty `NAME`.

- **The created file may be physically larger than `qemu-img`'s.**
  instar writes through 64 KiB virtio sectors, so the final
  snapshot-table write rounds the file up to the next sector
  boundary; `qemu-img` writes at byte granularity and leaves the
  trailing cluster sparse. The result is a benign difference in
  `qemu-img info`'s `disk size` / `file length` — the trailing
  bytes are zero, `qemu-img check` is clean with no leaks, and the
  qcow2 structure (snapshot table, L1 copy, refcounts, COPIED
  flags) is byte-for-byte identical to `qemu-img`'s. This is an
  instar-wide property of its sector-granular I/O, not specific to
  snapshots.

### `snapshot -d` (delete) quirks

The following apply to `instar snapshot -d SNAPSHOT` (delete
mode). The feature gates are the same uniform set as `-c` above
(see [Feature gates and refusals](#feature-gates-and-refusals)).

- **`-d` matches by NAME only, first match in table order.** The
  modern `qemu-img` this tracks (10.x) resolves the `-d` argument
  via `bdrv_snapshot_find`, which is a plain name comparison —
  **there is no ID matching on the delete path**. On an image
  whose snapshots are `alpha` (id 1) and `gamma` (id 3),
  `qemu-img snapshot -d 3` fails with "snapshot not found", and
  instar matches that exactly. With duplicate names, the first
  entry in table order is deleted; with a snapshot *named* "2"
  and another with *ID* 2, `-d 2` deletes the one named "2".
  *Cross-version note:* older `qemu-img` releases resolved IDs
  first (the since-removed `bdrv_snapshot_delete_by_id_or_name`);
  instar follows 10.x, and the cross-version baseline phases must
  pin delete baselines accordingly. The matcher pair is tabulated
  under [Matcher semantics](#matcher-semantics--d-and--a-are-asymmetric).

- **Deleting never truncates the file.** Freed clusters (the
  snapshot's L1, the old snapshot table, and any data / L2
  cluster whose refcount reaches 0) remain in the file until
  reused, matching qemu.

- **Freed-cluster bytes may differ from `qemu-img`'s.** By
  default qemu-img passes a *discard* down to the file for the
  clusters a delete frees (`QCOW2_DISCARD_SNAPSHOT` /
  `QCOW2_DISCARD_ALWAYS` default on), punching holes so those
  regions read back as zeros; qemu's `-1` refcount walk also
  rewrites COPIED flags inside the about-to-be-freed L1/L2
  clusters. instar never writes to freed clusters at all — their
  stale bytes remain. All *live* metadata is byte-for-byte
  identical: running the qemu side with
  `--image-opts driver=qcow2,file.filename=…,file.discard=ignore`
  (which disables only the protocol-level hole punching) yields
  post-delete images that are **bit-for-bit identical** to
  instar's, modulo the sector-granular file-tail quirk above.
  `qemu-img check` is clean either way.

- **An empty `-d` argument is passed through.** `qemu-img
  snapshot -c ''` happily creates an empty-named snapshot, and
  `-d ''` deletes it; instar refuses *creating* empty names (see
  the `-c` quirks) but still deletes them for parity. There is no
  host-side validation of the delete argument; an argument longer
  than the 256-byte wire buffer cannot name any matchable
  snapshot (qemu-img truncates names to 255 bytes at creation)
  and resolves to the same not-found error.

### `snapshot -a` (apply) quirks

The following apply to `instar snapshot -a SNAPSHOT` (apply /
"goto" mode). The feature gates
are the same uniform set as `-c` / `-d` above (see [Feature gates
and refusals](#feature-gates-and-refusals)).

- **Snapshot argument matching is asymmetric between `-d` and
  `-a`.** qemu 10.x resolves the two modes' arguments through
  *different* matchers, and instar matches each exactly; the
  table and the worked example are under
  [Matcher semantics](#matcher-semantics--d-and--a-are-asymmetric).
  *Cross-version note:* as with delete (above), older `qemu-img`
  releases resolved delete arguments differently; instar follows
  10.x and the cross-version baseline phases must pin per-version
  behaviour.

- **Applying a snapshot to a since-resized image is refused.**
  Modern `qemu-img` allows `resize` on images with internal
  snapshots, and a later `qemu-img snapshot -a` **truncates the
  image** back to the snapshot's stored `disk_size`
  (`blk_truncate` inside `qcow2_snapshot_goto`). instar refuses
  instead (`ERROR_L1_SIZE_MISMATCH`) and leaves the image
  untouched — a full virtual-size truncate embedded in apply is
  out of scope for v1. Workaround: `qemu-img resize` the image
  back to the snapshot's size, then apply. (A snapshot entry
  with *absent* extra data carries no `disk_size`; qemu defaults
  it to the current virtual size, so such entries always pass
  the check — instar mirrors that.) For the same reason a
  hand-crafted snapshot whose L1 is *larger* than the active L1
  is refused (qemu would grow the active L1); a *smaller*
  snapshot L1 is supported via zero-padding, like qemu.

- **Apply is best-effort crash-consistent, like qemu.** Apply
  rewrites the active L1 in place; it writes no timestamps, no
  snapshot-table bytes and no header bytes (see
  [Crash safety](#crash-safety)). instar's write order
  is: refblock increments (group A), fsync; the snapshot's raw
  L1 over the active L1 — the commit point (group B), fsync;
  refblock decrements + refreshed COPIED flags (group C), fsync.
  A crash before B leaves the image unchanged except
  over-referenced refcounts (repairable leaks); a crash between
  B and C leaves the active view switched with leaks and stale
  COPIED flags — `qemu-img check` reports repairable issues,
  never a dangling reference. qemu's goto has the same
  best-effort character; one window differs cosmetically (qemu
  scrubs the snapshot's stored L1 before its active-L1
  overwrite, instar after), but both orders leave only
  repairable states and the final bytes are identical.

- **Freed-cluster bytes may differ from `qemu-img`'s.** Same as
  delete: qemu punches holes over the clusters the apply frees
  (the old active chain's exclusive L2/data clusters) unless run
  with `file.discard=ignore`, while instar never writes freed
  clusters. With the protocol-level discard disabled, post-apply
  images are **bit-for-bit identical** to instar's across every
  scenario the matrices verified, including diverged
  applies — with one cache-pressure exception the differential
  fuzzer later surfaced (issue #381): qemu's `-1` refcount walk
  refreshes COPIED flags inside the old active chain's L2s
  through its metadata cache, and when cache pressure (512-byte
  clusters mean tiny L2/refcount caches) forces an eviction
  flush mid-walk, a **partially refreshed** L2 lands on disk
  before the cluster is freed and its remaining dirty flags are
  discarded with the cache entry. instar never writes freed L2s,
  so the two tools leave different residue in a cluster both
  agree is free (refcount 0, `check` clean, `compare`
  identical). The differential fuzzer's snapshot comparator
  handles this with its dead-cluster rule: byte differences
  confined to clusters with refcount 0 in *both* images are
  residue, not divergence.

## Verification

- **Shell harnesses** (`tools/snapshot-*.sh`, seven scripts, 241
  assertions): live differential verification against the host
  qemu-img — create/delete/apply byte-identity matrices over the
  fixture grid, refusal batteries, and CLI parity. Run them all
  with `make snapshot-harnesses` (requires a built instar and
  `/dev/kvm`); CI runs the same target in the functional-tests
  workflow's `snapshot-harnesses` job.
- **Integration tests** (`tests/test_snapshot.py`, 94 tests):
  the list matrix against cross-version baselines, JSON goldens
  (`tests/golden/snapshot-list/`), mutation round-trips with
  post-op `qemu-img check`, error paths and qcow2-only
  enforcement, and empty-table behaviour.
- **Cross-version baselines**: `qemu-img snapshot -l` captured
  for 80 qemu-img versions (6.0.0 through 10.2.0) over 12
  fixtures in
  `instar-testdata/expected-outputs/snapshot-list-human/`.
- **Coverage-guided fuzzing**: `fuzz_snapshot_parse` (the
  streaming table parser against adversarial qcow2 fragments)
  and `fuzz_snapshot_refcount` (the refcount mutators, COPIED
  walker, allocator, and table round-trip under semantic
  invariants), both in the nightly coverage-fuzz rotation.
- **Differential fuzzing**: `scripts/differential-fuzz.py`'s
  `op_snapshot` runs random create/delete/apply/write chains
  against qemu-img with byte-identity asserted after every chain
  element. Its first runs caught a real multibyte list-padding
  bug and the delete surviving-L2 COPIED gap; both are fixed and
  documented.

## Future work

- Compressed clusters, dirty bitmaps, external data files and
  encrypted images are all refused by `-c` / `-d` / `-a`; each
  needs its own refcount-update handling, and none has been asked
  for. The refusals are uniform and listed under "Mutating modes"
  above.
- The 16-entry cap family: `-c` refuses a seventeenth snapshot and
  `convert --snapshot` cannot see past the sixteenth table entry,
  where qcow2 allows 65536. List mode already streams to the spec
  cap. Tracked as
  [#1012](https://github.com/shakenfist/instar/issues/1012).
- Refcount-structure growth on create, so `-c` stops refusing when
  the existing refcount blocks are full. Tracked as
  [#1004](https://github.com/shakenfist/instar/issues/1004), with
  `bitmap` and `check --repair`, which hit the same ceiling.
- A `disk_size`-mismatch apply. qemu truncates the image to the
  snapshot's `disk_size` inside `qcow2_snapshot_goto`; instar
  refuses and tells the operator to resize back first. Composing
  the resize planner with apply would close it, and is worth doing
  only if someone hits the refusal.
- `fsync_input` for `commit`. snapshot's mutating modes issue the
  call-table write barrier between write groups; `commit` writes
  through the output device, which has no fsync primitive at all,
  so its barriers degrade to ordering. See the barrier-strength
  discussion in
  [qcow2/qcow2-write-planner.md](/components/instar/qcow2/qcow2-write-planner/).

## Examples

List (deterministic dates for diffing against qemu-img):

```
TZ=UTC instar snapshot -l image.qcow2
```

JSON for scripting:

```
instar snapshot -l --output=json image.qcow2
```

Snapshot before a risky change, then roll back:

```
instar snapshot -c pre-change image.qcow2
...
instar snapshot -a pre-change image.qcow2
```

Clean up an old snapshot before transferring an image:

```
instar snapshot -d pre-change image.qcow2
```

Bare filename defaults to list, like qemu-img:

```
instar snapshot image.qcow2
```
