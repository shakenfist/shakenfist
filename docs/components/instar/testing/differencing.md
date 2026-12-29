# Testing: differencing oracles and the mutation harness

The independent oracle the VHD and VHDX differencing tests are checked
against, and the mutation harness that proves those tests catch the
bugs they are meant to. Part of [testing](/components/instar/testing/).

## Differencing oracle cross-check

`tests/test_differencing.py`'s `TestDifferencingLibvhdiOracle`
runs `vhdiinfo` against a differencing VHD or VHDX child that `instar
create` wrote through the real CLI. It exists because `qemu-img`
cannot serve as the oracle for this output — it reads a differencing
image as though the parent were absent, surfacing no parent at all —
so `vhdiinfo` is the only external cross-check of the parent linkage
instar wrote, and this suite is the only place anything other than
instar's own parser reads a differencing image instar wrote.

The assertions are structural only: the disk type, the parent
filename for VHD, and the parent identifier for both formats,
each compared against what `vhdiinfo` reports for the parent itself
rather than a hardcoded GUID. No composed content is read by this
class — that is the data oracle's job, below. One limitation is
recorded rather than worked around: `vhdiinfo` prints no `Parent
filename` line for a VHDX, with or without `-v`, so the VHDX parent
locator's path key cannot be checked through this tool — the Rust
round-trip test pins it instead
(`src/crates/create/tests/round_trip.rs`).

The suite runs inside the `instar-build` devcontainer, which installs
`libvhdi-utils`, so locally these tests skip when `vhdiinfo` is absent
(`_require_vhdiinfo` in `tests/base.py`), the same bargain
`_require_qemu_img` strikes. In CI that same absence is a failure
instead: `INSTAR_REQUIRE_LIBVHDI=1` is set on the integration job's
test step and passed through by the `Makefile` to the container,
because a skipped test and a passing test look identical in a green
run and `stestr` does not name skipped tests in its output — parsing
the log could not have caught it. Removing `libvhdi-utils` from the
devcontainer turns that job red instead of leaving it quietly green.

### The data oracle: composed content, not just structure

`vhdiinfo` has no way to answer "what does this chain compose to" —
`libvhdi-utils` ships exactly two binaries, `vhdiinfo` and
`vhdimount`, a FUSE mount that is a worse thing to put in an
integration suite's path than a Python import. The `pyvhdi` binding
(package `python3-libvhdi`, installed in
`src/.devcontainer/Dockerfile` beside `libvhdi-utils` because both
come from the same upstream release) can: `pyvhdi.file.set_parent()`
stacks a parent behind a child so the pair reads as one image, making
libvhdi a second, independent reader of composed *bytes*.
`tests/base.py`'s `_require_pyvhdi` is modelled on
`_require_vhdiinfo` and honours the same `INSTAR_REQUIRE_LIBVHDI`
variable rather than a second one, so there is still one switch and
one place to look.

Two test classes in `tests/test_differencing.py` use it:

- **`TestDifferencingOracleComposes`** drives every real chain the
  project has — two formats, two and three images deep — through
  `set_parent` and compares the result, byte for byte, against both
  the recorded `*-composed.raw` golden and `instar convert -O raw`,
  three independent readers of the same bytes. `set_parent` chains
  cleanly to three levels, in either order, and still refuses a chain
  given only in part, so the depth-three chains add no new exception
  beyond the one below.
- **`TestDifferencingCreatedChildComposes`** closes a different gap:
  nothing previously read a byte back through a child
  `instar create -f {vpc,vhdx} -b PARENT` itself wrote, only its
  recorded identity fields. A freshly created child allocates
  nothing, so all three readers must agree with the parent's own
  content exactly — the one case here where a disagreement would
  indict the writer rather than the reader. A created VHD child
  composes exactly; a created VHDX child does not, for a reason that
  is libvhdi's rather than instar's (defect D, below).

**The one pinned exception.** libvhdi decodes a VHD per-block sector
bitmap with an unmasked shift, so once a higher bit in a bitmap byte
is set, every later sector that byte covers reads as present in the
child. `vhd-diff-child-mixed` is the fixture built to put parent-owned
and child-owned sectors in one bitmap byte, and sector 2 is where that
lands: libvhdi returns 512 **zero** bytes there, not the child's data
and not the parent's — it is reading the child's own (unwritten)
block, not merely using the wrong source. `vhd-diff-child-aligned` is
the fixture built to keep ownership out of shared bitmap bytes, and
libvhdi agrees with it on all 16,777,216 bytes, which is the control
that pins the fault on libvhdi's decoder rather than on the harness,
the generator, or instar. The test asserts the exception positively,
in both directions — that sector must differ, and the oracle's bytes
there must be exactly zero — so a disagreement anywhere else fails
loudly and an upstream fix turns this one test red rather than quietly
passing.

**Four libvhdi defects have been measured against this project's
fixtures in total**, recorded in `tests/manifest.json` and in the
docstrings of `TestDifferencingLibvhdiOracle`,
`TestDifferencingOracleComposes` and
`TestDifferencingCreatedChildComposes` in `tests/test_differencing.py`.
None is an instar defect — each is isolated from instar's own reader
and from the fixture generator by a control described at its source:

| Defect | What libvhdi gets wrong |
|---|---|
| A | Decodes a VHD per-block sector bitmap with an unmasked shift, so a higher set bit makes every later sector in that byte read as present in the child (`vhd-diff-child-mixed`, sector 2, above) |
| B | Looks up a VHDX parent locator's `relative_path` key with the wrong length, so `get_parent_filename()` returns `None` for a VHDX child instar wrote — instar writes that one key for the relative path `-b` was given, and the lookup never matches it |
| C | Over-reads two bytes past an unterminated 512-byte parent unicode name into the following locator table, reporting a 257th character (`vhd-diff-locator-overlong`) |
| D | Ignores a sector-bitmap BAT entry's `SB_BLOCK_NOT_PRESENT` state and reads the bitmap from file offset zero instead, misreading 56 of a freshly created, wholly unallocated VHDX child's 32768 sectors |

## Mutation harness for the differencing tests

`tools/mutate-differencing.sh` answers one question about
differencing support, on both sides of it — writing an image with
`instar create -f {vpc,vhdx} -b PARENT`, and composing one back
against its parent in the guest chain walker: **can the tests that
guard it actually fail?** It is not a coverage tool and it measures
nothing. Each case breaks one specific behaviour in `src/` and
requires one named test to notice; a test that still passes against a
deliberately broken emitter is not guarding what its name says it
guards. See the VHD and VHDX notes in
[chain-config.md](/components/instar/chain-config/#format-specific-notes) for the
composing path being guarded.

There are **294 cases**, in twenty-six groups. The prose below
describes each group, with sub-totals nested inside the larger ones; this
table is the flat version, so the sum can be checked in one pass. The
headline, `EXPECTED_CASES` and the case count the script itself reports
are checked against each other by `--check-patterns`, as are the reader
and survivor figures and every group figure that `check_case_count` has
a spec line for. A group with no spec line is checked only through the
total, so it is the figure to re-derive if two numbers disagree.

| Group | Cases |
|-------|------:|
| writer | 47 |
| fixed VHDX measure | 3 |
| reader | 47 |
| `compare` with two chains | 5 |
| `bench` and `rebase` | 6 |
| `commit` | 1 |
| `map`, `measure` and `check` | 15 |
| device count | 2 |
| subcluster | 3 |
| data device | 12 |
| descriptor attachment | 7 |
| host-side open discipline | 9 |
| split descriptor | 7 |
| split flat create | 5 |
| data-file entry | 8 |
| host-offset refusal | 2 |
| VHDX metadata | 6 |
| VHD footer copy | 4 |
| partial last block | 4 |
| output extent table | 12 |
| output locate and verify | 16 |
| multi-extent output, host side | 24 |
| split sparse create | 4 |
| split convert | 14 |
| split measure | 6 |
| split check | 25 |
| **total** | **294** |

Forty-seven cover the writer. Twenty-four mutate a library crate
(`create`, `vhd`, `vhdx`) and are caught by a Rust unit or round-trip
test. Two of those twenty-four guard the region table and metadata table
every VHDX writer shares: one sets Required on the region entries
again, and one flags a virtual-disk metadata item IsRequired alone,
both of which qemu-img writes differently and no reader notices. Five
more guard a fixed VHDX's data start and the filler that writes its
BAT one buffer at a time: dropping the 5 MiB qemu-img leaves after the
BAT region, interleaving sector bitmap slots every `chunk_ratio`
entries instead of every `chunk_ratio + 1`, keeping a block offset on
a `ZERO` entry, writing a payload entry into a sector bitmap slot, and
writing one into the padding past the last entry. Each of those
produces a BAT `qemu-img info` accepts, so only the pinned qemu-img
structure and the forward map `p + p / chunk_ratio` catch them. Two
more guard the File Parameters `LeaveBlocksAllocated` bit, which
qemu-img sets for a fixed VHDX and only for one: setting it on a
dynamic image, caught because a fixed plan's metadata must then
differ from a dynamic one's by that bit alone, and clearing it on a
fixed one, caught by reading a fixed image back against its pin. One
more mutates the host: it removes the host's refusal of a backing file
for a fixed VHDX, which a host unit test of the argument resolution
catches, because the guest's own refusal of that combination does not
say what is wrong. The remaining twenty-two writer cases are caught by a
Python integration test through the real binary. Thirteen of those
twenty-two mutate the `create` guest operation, which is excluded from
`cargo test --workspace`, so a unit test written beside that code
would never run. Three of the thirteen are a fixed VHDX's: the
subformat read as dynamic whatever the host sent, the host's
`block_state_zero=off` ignored, and the BAT stream stopped one 64 KiB
slot early. One more mutates the host, opening a fixed output sparse
at the dynamic capacity hint, so the file ends with the metadata
region instead of at qemu-img's length. All four write a file every
reader opens, and are caught only by comparing it with the pinned
qemu-img structure. One more mutates the host too: it reports an
`EFBIG` from extending a fixed output as an ordinary open failure,
which does not say the file was too long and leaves the empty file
behind. The test that catches it reaches `EFBIG` through a file-size
limit, so it runs on every filesystem, not only where ext4 refuses a
16 TiB image. Five more are a fixed VHDX convert's, three in the
convert guest operation and two in the host. The first four are the
fixed subformat flag ignored so a dynamic image is written, the BAT
stream stopped one 64 KiB slot early, the payload packed at the data
region start instead of each block's fixed slot, and the host sizing
and opening the output as a dynamic convert would; all four are caught
by comparing instar's fixed convert with a live `qemu-img convert`, or
by the convert the guest refuses when the device is too short. The
fifth mutates the host too, and mirrors create's: it reports an `EFBIG`
from extending a fixed convert output as an ordinary open failure,
which does not say the file was too long and leaves the empty file
behind, and the test that catches it reaches `EFBIG` through a
file-size limit, so it runs on every filesystem, not only where ext4
refuses a 16 TiB convert. The other two mutate the `create` crate but
break something only an external parser can see.
Going through the real binary means `make instar` before the test and
again after the source is restored.

Three more are fixed VHDX **measure** cases, outside both the writer and
reader groups: `measure -O vhdx -o subformat=fixed` is a predictor, not
a writer. qemu-img cannot measure VHDX at all, so the oracle is the
length of the file instar's own fixed `convert` writes, and the test
(`TestMeasureVhdxFixed.test_matches_the_convert_output`) requires the
prediction to equal it exactly. One drops the host's flag bit, so a
fixed target is measured as a dynamic one. One returns the data region
start where the whole file length belongs, leaving the payload out. One
restores the old refusal of `subformat=fixed`. All three go through the
real binary.

The other **47 reader cases** cover the reader — the VHD and VHDX arms of
`read_chain_virtual_cluster`, the sector-bitmap helpers in the `vhd`
and `vhdx` crates, and the per-chain judgement in `init_chain_states`
that decides whether a differencing child composes or is refused.
Eight of them are on that judgement alone, four per format: widening
it back to an unconditional refusal, removing it, deriving it from the
device-array bound instead of the chain segmentation, and naming the
wrong format in the refusal it raises.

Five more cover the one thing only `compare` does: packing two
independent backing chains into the single device array the guest
walks, with one `ChainSegment` per chain and image2's first device
derived by adding the two chain lengths. Two mutate the host's
segmentation, collapsing both chains into one segment and giving each
segment the other chain's length. One reads image2 from image1's chain
start. One asks "is there a parent behind me" with a device's array
index instead of its offset within its own chain, which is identical
for the chain that begins at index 0 and wrong for the other. The
fifth reverts `init_chain_states`' per-chain judgement to the
array-bound form the segmentation replaced — the same clause two of
the reader cases mutate, caught here as a wrong verdict on the command
line rather than inside the crate, because that is the form issue #614
was reported in.

All five are caught by `TestDifferencingCompareTwoChains` in
`tests/test_differencing.py`, through the real binary: the host half is
unreachable from a guest unit test, and the wrong answers are verdicts
rather than errors — "identical", or a difference at an offset other
than the one that was altered — so an integration test that reads the
verdict is what has to notice. None of them can be caught by a
single-chain test.

The remaining **six cover `bench` and `rebase`**, the two operations
that read through the shared chain walker with no guest code of their
own to mutate. One reverts `run_bench`'s own host-side discovery call
to `DifferencingComposition::Unsupported`, caught by the test that
reads to the end of a chain's full declared virtual size. The other
five are `rebase`'s: its Cargo.toml never gaining the `vhd-input` /
`vhdx-input` features, its own chain reader's format allowlist
narrowed back to qcow2/raw, `compressed_buf` pointed back at
`CHAIN_CACHES` — aliasing the first chain device's own L1/BAT cache
slot, which a differencing VHD chunk's mixed-ownership arm genuinely
writes through, corrupting the cached sector mid-lookup, the actual
defect this pass of cases found — the new
`differencing_refusal_error` call site in `run_rebase_guest` removed,
so a differencing refusal in the chain renders the pre-existing
generic "the overlay's header could not be parsed" instead of naming
the format, and the second of two chains losing its `ChainSegment`,
which only a rebase given a real `-b` target rather than a detach can
reach. All six run through the real binary, caught by
`TestDifferencingBenchComposes` and `TestDifferencingRebaseThroughChain`
in `tests/test_differencing.py`.

**One case covers `commit`**, which reads through no shared chain
walker at all — its guest reads only the overlay and the backing it is
committed into, and the host never lets a differencing parent further
back in the backing's own chain reach it. The case reverts the
direction the other six go: `run_commit`'s own discovery call is
correct at `Unsupported`, and the mutation flips it to `Supported`, so
the host tries to resolve a differencing ancestor's own parent instead
of leaving it unresolved. The fixture that notices has that parent
missing on purpose — `TestDifferencingCommitDoesNotOpenTheAncestor`
builds a qcow2 overlay over a qcow2 backing whose own backing is a real
differencing VHD or VHDX with its own parent absent — so the mutated
walk fails during host-side chain discovery, before KVM is even opened,
where the unmutated walk never tried to resolve that file at all.

**15 cases guard `map`, `measure` and `check`**, which read through
none of the machinery above: each reads its source on its own and
declines a differencing one outright, so composing it is not a guest
change those operations can inherit. **6 refusal cases** are the first
of them, one per operation per format — a VHD arm testing the footer's
disk type, a VHDX arm testing the metadata's `has_parent` flag — and
every case disables its guard with an added `&& false` rather than
deleting it, so the mutation is a one-line, easily reviewed change to a
condition that already compiles. All six run through the real binary
and are caught by the existing
refusal test for that operation in `tests/test_differencing.py`
(`TestDifferencingMapStillRefuses`, and `TestDifferencingRefusal`'s
`measure` and `check` tests), which already iterates every differencing
fixture rather than one. These six exist so that a later change lifting
one of these three operations' refusals — the way the composition rollout lifted
`convert`, `dd`, `compare`, `bench` and `rebase` — cannot happen by
accident: removing a guard here must fail a named test before it can
land.

The other nine guard the one place these operations were not merely
non-composing but were answering differently from the readers. `map`
and `measure` never call `block_lookup`: each walks the whole BAT once,
through `VhdxState::map_extents` and `VhdxState::scan_allocation`
respectively. `block_lookup` refuses a present payload block on two
independent grounds — a file offset of zero, which is where the
headers live, and a byte range overlapping a region the image declares
— and until both reached both walks, `map` reported such a block as
data living at that offset and `measure` counted its bytes, while
`convert` refused to read it.

That is two cases per walk, one per guard, because neither guard
subsumes the other: in the fixture geometry a block at offset zero ends
exactly where the first declared region begins, so it touches without
overlapping and the overlap test does not catch it, while a block
inside a region has a perfectly non-zero offset. One case per walk
would have let either guard be deleted silently. All four are
`rust_case` rather than `integration_case` because the walks are crate
functions a unit test can drive directly, and because the fixture is a
hand-patched BAT entry no image in `instar-testdata` carries. Each
reverts one call site only, so the verdict names the walk and the guard
that was lost.

Two more are on the shared walk rather than on either guard, and exist
because those four cannot cover them. A refusal case cannot see a
miscount: disabling the sector-bitmap skip in
`for_each_payload_bat_entry` -- the arithmetic both the scanner and
the allocation counter go through -- leaves all four passing, because
a walk whose payload bookkeeping has drifted still reaches the
malformed entry and still refuses it. What a drift changes is where
the walk stops, since the "all payload blocks seen" cap then arrives
one slot early per chunk group. So these cases are caught by counts
taken from a **well-formed** two-group image with a block declared
either side of the group boundary, which reports one block instead of
two under the mutation -- once at 512-byte sectors and once at 4096.
They are the only cases in this group whose fixtures are not
malformed.

The last three are `check`'s, which was the fourth answer to the same
question and for a long time gave none: it builds no `VhdxState` and
runs its own file identifier, header CRC-32C, region table 1+2
cross-validation, metadata and BAT validation, so neither reader guard
reached it. Measured at the CLI before it had them, an image whose
first payload BAT entry was repointed at the metadata region, at the
BAT region or at file offset zero was refused by `convert`, `map` and
`measure` and reported by `check` as "No errors were found on the
image." with exit 0. Two of the three cases are one per guard, for the
reason above. The third is the one no "inside a region" case can
catch: an overlap test degraded into a high-water mark refuses every
block below the highest region's end, which leaves every malformed
case passing, and only a region declared *after* the blocks --
which SPEC(VHDX) permits -- tells the two apart. All three are
`integration_case`, because the arm lives in a `no_std` guest binary
with no test harness to drive it and the only observable verdict is
the real command's exit code.

Then **2 device-count cases**, guarding `bench` and
`check`'s own chain-device-count check (issue #633). Every other
operation that attaches a backing
chain -- `convert`/`dd`, `commit`, `rebase`, `compare` -- refuses one
whose device count exceeds `MAX_CHAIN_DEVICES` (16) before KVM opens;
`bench` and `check` did not, and reaching `DeviceSet::add_device` with
the device set already past that budget trips its own defensive
`assert!`, panicking with KVM and the VM already created rather than
failing cleanly. A plain backing chain cannot exercise this: a 17-image
chain is already refused by `discover_backing_chain`'s own, unrelated
`security.max_chain_depth` control (also defaulting to 16) before
either operation's code runs. The fixture has to make the chain's
*device* count exceed 16 while its *image* count does not, which a
qcow2 top image carrying an external data file (`-o data_file=`) does:
it contributes two devices for one backing-pointer hop. Both cases
disable the guard with `if false` and are caught, through the real
binary, by `TestAdversarialChainDeviceCount` in `tests/test_adversarial.py`
-- the same test module that builds the fixture, since no static
`instar-testdata` image has this shape.

Then **3 subcluster cases**, the first of the three groups not about
a differencing format at all. It is here because the defect it
guards is the same class as the rest -- a span the reader never wrote,
returned to the caller under a successful read -- and because the
differencing work's own fuzz target is what found it. An extended-L2
qcow2 entry can mark a subcluster allocated while naming host offset
zero, which is a contradiction: there is no host cluster to read it
from. The wide arm of the fill loop, taken when the device's sector
size exceeds `cluster / 32`, once matched no arm for it and left the
caller's buffer untouched (issue #650). qemu calls the entry INVALID
and fails the read, and instar now does the same, by name. One case
removes that refusal, so the read reports success over a buffer
nothing wrote; the other removes the classifier's alloc-bit check,
which is the vacuity guard -- without it a green test would prove only
that the read never reached the refusal. Both are `rust_case` against
the crate's in-memory subcluster fixture, whose test reads through
both the narrow and the wide arm. `docs/quirks/image-structure.md` records the
refusal. The third removes the split that cuts a chunk at a qcow2
device's own cluster boundaries: without it, a run of unallocated
subclusters handed to a qcow2 backing file with smaller clusters reads
one backing cluster's worth from the wrong place and leaves the rest of
the buffer unwritten. Its test reads over backing files whose clusters
are stored in reverse order on the host, so a read that runs on into
the next host cluster cannot land on the right bytes by accident.

Then **12 data-device cases**, guarding the fix for issue
#792. The host puts a qcow2's external data file in the device slot
immediately after the image that owns it, inside its chain segment.
Before the chain config marked it, the reader took the slot after a
data-file image for the layer under it, and a cluster the image left
unallocated read the data file at the virtual offset instead of the
backing file or zeros, under success. Now the host sets
`FLAG_DATA_DEVICE` on each data device, the reader steps over a marked
device at the top of its device loop, `init_chain_states` refuses a
config whose marks are not where the host puts them
(`ChainConfig::data_devices_are_owned`), and a descriptor's extent walk
is bounded by its own slice of the extent table
(`ChainConfig::device_extents`) -- the extents take no device slots of
their own, so a descriptor and all of them are one device.

Three cases remove the reader's skip, each caught by a different test
in the crate's subcluster fixture, which now lays its devices out as the
host does: a wholly unallocated cluster with a backing file behind the
data device, the same with none, and a run of unallocated subclusters,
which reaches the next device by descending rather than by `continue`.
One removes the extent walk's bound, caught by a read past a
descriptor's last extent whose next device is the other input's image,
which is `compare`'s layout. Six remove one clause each of the layout
rule, caught through `init_chain_states` by a config that breaks only
that clause; one of the six loosens "the slot after the owner" to "any
later slot". The last two are the host's half, in `write_chain_device_entries`:
writing a data device unmarked, and passing an info operation's flags
through with the mark intact. Both are caught by a `vmm` unit test that
reads the host's config back as the guest's own type and checks it
against the same rule.

Then **7 descriptor-attachment cases**, on the host side of reading a
VMDK descriptor made of separate extent files. The extents are laid out
into the one device they make up twice over -- once for the table the
guest reads, once to open the files as that device -- so the first case
measures the files per pass instead of reading the one measurement
chain discovery took: a file rewritten between the passes then puts the
same extent at two offsets, and the guest reads inside the wrong extent
and is told it succeeded. The second reads an extent the host could not
measure as zero bytes long, which stacks every later extent on top of
it. The third guesses `FLAT` for an extent that reached attachment with
no kind, so a sparse extent's header is served as data. The fourth
attaches a descriptor for writing, where a write crossing a member
boundary cannot be routed to a file. The fifth and sixth restore an
unguarded `open` on a path the descriptor named -- the allowlist
constrains where such a path may point, not what kind of file it may
point at -- in the extent-header read `instar info` reaches and in the
device the extents make up; each is caught by a test that opens a FIFO
on a thread and fails if the answer does not come back, so the
regression is a failure rather than a suite that stops (issue #936).
The last stops the device requiring each member to be a regular file.
Only a regular file has a length to compare against the span the
descriptor declares, so a FIFO, a block device or a character device
among the extents would contribute its whole span as zero padding and
the read would succeed -- a wrong answer reported as a success, where
qemu-img cannot get the node's length and errors out.

Then **9 host-side open discipline cases**, on the places where the
host opens a path an image chose, and on the gate that stands in front of
the ones it did not. The first restores the open-by-name of
the backing file `commit` probes for writability, which with no `-b` is
the overlay's own recorded reference: the probe then answers for
whatever a symlink planted since the allowlist walk points at, and the
commit writes somewhere else. The second drops the read side of the
`data_file` classification, which is what keeps a FIFO named as an
external data file from reaching the blocking open the argument gate
exists to close; the key is refused by every parser today, so the case
guards the classification rather than a live path. The third tags a hop
the walk took `Argument` rather than `Walked`, which is how every path
in a chain was treated before the origin was carried: the probe of that
image opens the reference by name and blocking, so a FIFO named as a
backing file waits there for a writer. It is the only case in the group
caught by a hang rather than by a verdict -- the test's timeout is the
assertion, which is also why it is the group's slowest.

The fourth makes the argument gate skip a relative backing reference
instead of stat'ing it beside the image the operation will resolve it
against. That is the state in which `rebase -b base.qcow2 overlay.qcow2`
reached the chain probe with a FIFO of that name beside the overlay and
blocked there: the same hang as the third case, through the one argument
shape the gate did not resolve. The fifth derives a chain image's origin
from its position rather than reading it off the chain, which calls index
0 an argument in every chain -- including the parents-only sub-chain
`rebase` attaches, whose first entry is a reference an image named. Both
are caught by a verdict, because the path a writable slot is refused on is
where the position rule and the carried one disagree observably. The sixth
zeroes the length a VMDK descriptor resolution reports for the descriptor
itself, which is what a re-open of the name reported when it failed; nothing
read that field before the case was written, because `info --chain`
re-measures a descriptor where it prints it and the guest's own device table
is the only other reader.

The last three concern the open of a walked or argument path. The seventh canonicalises a
walked top again inside chain discovery, which is the second,
symlink-following resolution of the name the allowlist walk already proved
and handed over physical; `commit` with no `-b` is the caller that arrives
that way, so a symlink planted at the proved backing path between the walk
and the discovery was followed and the file behind it attached for reading.
The eighth flattens the descriptor peek's open failure back to "not a
descriptor" for a walked path as well as an argument, which hides a kernel
without `openat2`, a seccomp policy that blocks it, and that same planted
symlink -- the caller then reads the path as an ordinary image and detects
its format from bytes nothing managed to read. Both are caught by the same
test, which separates them by the error it demands: the seventh reaches the
guest probe at all, and the eighth reaches it with the peek's answer
already thrown away. The ninth opens an argument's input by name again
instead of through the shared image opener, so the file type is taken from
the argument gate's earlier `stat` rather than from the descriptor; a
regular file swapped for a FIFO in between then reaches a blocking open
with the gate's protection already spent, and the test's timeout is again
the assertion.

Then **7 split-descriptor cases**, on the emitter that writes a
`twoGbMaxExtentSparse` or `twoGbMaxExtentFlat` descriptor. The
descriptor is compared byte for byte against what every pinned qemu-img
build writes, so most of these are caught by that comparison; what the
group is really checking is that a narrow test notices each one too,
because a single broad golden comparison tells you something broke
without saying what. They are described here in the order the script
runs them, so the group can be checked against `rust_case` entries
without matching prose to code by hand.

The first drops the `ddb.toolsVersion` line qemu has written since
6.2.0. The second gives a sparse layout the flat `-f` name infix, so
every extent line names a file that was never written. The third
formats the extent index to a floor of two digits instead of three,
turning `image-s001.vmdk` into `image-s01.vmdk`. The fourth stops
clamping the final extent to the remainder, so a 5 GiB image claims
three full 2 GiB extents and over-reports its own size; it is caught in
the layout rather than the descriptor, because that is where the clamp
lives. The fifth removes the blank line between `#DDB` and the first
`ddb.` line, which is the one piece of whitespace the three
single-extent emitters do not have and so the easiest to copy wrongly.
The sixth drops the ` 0` start offset from a flat extent line, the only
one of the four differences between the two subformats that had no
narrow test of its own until that case was added. The last makes a
`put` that does not fit copy the bytes that do, instead of skipping the
write whole, which is the buffer contract every descriptor builder in
the crate shares and the one thing a short-buffer test can check that a
full-buffer test cannot.

The third case is why the group exists in this form. The test named for
the padding rule asserted only that `image-s999.vmdk` and
`image-s1000.vmdk` appear, which checks that three digits is not a
*cap* -- both print in full at any width -- and never that it is a
*floor*. The mutant survived it, and only the broad golden comparison
failed. The test now also asserts `image-s001.vmdk` and
`image-s099.vmdk`, and kills it.

Then **4 split-flat-create cases**, on the host path that writes a
`twoGbMaxExtentFlat` image: the previous group guards the descriptor's
bytes, these guard what `create` refuses before it writes any. Three
turn a refusal into a plan that succeeds, which each named test sees as
an `unwrap_err` on an `Ok` rather than as a different assertion or a
build error. The first lets the extent count exceed what the guest's
extent table holds, by bounding at one past the limit instead of at it:
sixty-five extents stop being refused while sixty-four stay accepted,
so the mutant is confined to the boundary the test is named for. The
second disables the zero-size guard, which would otherwise emit a
descriptor with no extent lines at all. The third stops a derived
extent that already exists being refused, which is the divergence from
qemu-img this subformat chose deliberately.

The last is on the cleanup rather than a refusal. It records every
opened file as one this run created, which is what the code did before:
a failed create then deletes the descriptor it truncated even though
the user had it beforehand. It is caught by an assertion on the
surviving file rather than by an error, because the create fails either
way -- what differs is what is left on disk afterwards.

Then **8 data-file entry cases**, guarding the fix for
issue #803. qemu applies two rules to the L2 entries of an image with
an external data file, after an entry has classified as valid: a
compressed entry is refused, and so is a host cluster offset that is
not the guest cluster offset, because qemu maps a data file one to one.
Without the second rule instar read the data file at the entry's offset
and returned the wrong bytes under success. Two cases remove one rule
each, and each is caught through the chain reader by a test that reads
every entry shape the rule covers through both the narrow and the wide
arm. One removes the rules' deference to the invalid-entry refusal,
which qemu reaches first, caught by an entry that is both invalid and
moved. One removes the reader's refusal arm, so a refused entry reads
as success over a buffer nothing wrote. Two remove the rule from the
classic `measure` walk and the extended `map` walk, caught by a unit
test of the metadata walkers. The last two are the host's half: the
`vmm` decoder no longer captures the refusal, or the run loops no longer
see it, and the reason falls back to the generic failure text.

Then **2 host-offset refusal cases**, guarding the host's half of the
fix for issue #812. qemu applies two further rules when it turns any
L2 entry into a host offset, in `qcow2_get_host_offset` rather than in
its subcluster classifier: a host cluster offset that is not a multiple
of the cluster size, and the all-zeroes flag in an image whose version
predates it. Neither is a data-file rule, so the host renders them from
their own function behind the same entry point, and both cases break
that path rather than the rules themselves: the `vmm` decoder no longer
captures the refusal, or `l2_entry_refused` no longer reports it, so a
refusal the guest raised reaches the user as the generic failure text.
That is #665 again, which is why the data-file pair above exists, and
the pair here keeps the third refusal from drifting out of the same
guard. The rules' own guest-side half is checked by the `qcow2` crate's
unit tests and is not yet mutated here.

Then **6 VHDX metadata cases**, guarding the rules that decide whether
a VHDX metadata table and its parent locator are sound (#576, #662).
Three are the metadata table's: a recognised item listed twice
accepted, an item's extent taken from its declared Length even when
that is shorter than the bytes the reader reads, and the overlap check
itself removed. The overlap check is only as good as the extents it is
given, which is why the two rules that decide them are cases of their
own. The other three are `VhdxParentLocator::usable`: a locator with
more entries than the parser retains refused (a bound of instar's, not
a fault of the image), a locator whose `key_value_count` exceeds its
own item accepted, and a foreign `LocatorType` accepted. All six are
caught by `vhdx` crate unit tests. Writing the overlap case found that
the test it names had been passing for the wrong reason: it laid the
locator over File Parameters, so the image was refused for an invalid
block size whether or not the overlap was checked.

Then **4 VHD footer-copy cases**, guarding the refusal of a VHD whose
footer copy at offset 0 fails its checksum (#583). Detection probes a
cookie at offset 0 as a VHD, as qemu does, and the reader refuses; the
cases break each link in turn. One gates header detection on the
checksum again, which made every operation treat the file as raw and
had `convert` exit 0 writing the VHD's own structures out as disk
content; a `shared` unit test catches it. One stops the host capturing
`info`'s refusal marker, caught by a host unit test of the rendered
wording. The other two go through the real binary: `info` no longer
verifying the copy, and the host exiting 0 when `info` sends no result,
which is what `instar info` did for every refusal before this group
existed. Both are caught by
`TestVhdFooterCopyChecksum.test_a_differencing_child_is_refused`.

Another group is **4 partial-last-block cases**, guarding how `check`
sizes a VHDX's partial last block (#797) and how many BAT entries a
VHDX without a parent has (#626). When the virtual size is not a
multiple of the block size, the last payload block holds only the
remainder, and qemu allocates a fixed image's partial last block only
that far. `check` bounds that block by its short length against the
end of the file, but tests it against the declared regions as a whole
block, because its slot is still a whole block and a dynamic grow
makes the block whole in place. One case clamps the block to the
whole block size, which calls qemu's own fixed image truncated. One
takes the length from the BAT index instead of the payload index;
the two agree inside the first chunk only, so it is caught by the
image whose partial block lies past the first chunk, which the host
`qemu-img` writes at test time. One sizes the overlap test by the
short length, caught by a copy of the 17 MiB fixture whose region
tables declare a region in the unused tail of the slot. These three
run through the real binary and are caught by `TestVhdxFixedReads`
in `tests/test_vhdx_fixed_fixtures.py`. The fourth counts
`n + n / chunk_ratio` entries for `n` payload blocks instead of
`n + (n - 1) / chunk_ratio`, one too many whenever the blocks exactly
fill their last chunk, and is caught by the `vhdx` crate's test at
each group edge.

The last group is **12 output-extent cases**, guarding the table of
extents the host hands the guest to describe a multi-extent output. Ten
weaken one of the ten rules the guest checks before it trusts the
table, and each is caught by the one unit test in the `shared` crate that
breaks only that rule: the count dropping its non-zero check, the first
extent allowed away from offset zero, a zero kind accepted, a zero
reserved length accepted, a reserved length or a virtual span that is
not a whole 512-byte sector accepted, a zero virtual span accepted, and
the run-end and span-sum `checked_add`s made wrapping. One of the ten
weakens exact tiling to merely ascending, which is the rule the read
side applies. It matters most, because the
host computes this layout and a run one byte past the end of the one
before it means the two sides disagree about where bytes go; only a
test with exactly that gap tells the two rules apart.

The eleventh is not a table rule but the skew gate on the page itself:
it drops the version check from `OutputConfig::is_valid`, which is the
only thing in the tree that refuses a page written to a layout this
build does not know. The two sector-alignment cases are there because
the read side holds that invariant by rounding every extent's file
length up to a sector before laying the next extent after it, and a
boundary inside a sector would leave a sector of the output that no
write could reach.

The twelfth is not a table rule either. `OutputExtent::run_holds` is
the room rule a writer of sparse extents asks before it writes a byte:
whether an extent's reserved run holds the whole of its span as well as
the metadata length the caller states. The caller states that length
because the `shared` crate has no dependencies and cannot compute a
VMDK geometry, which is also why the rule is a method here and not a
clause of `extents_are_sound`. The case narrows `<=` to `<`, refusing a
run its span and metadata exactly fill — which is every run instar lays
out, since the host reserves each one as the span plus the metadata
rounded up to a sector. That reservation rule is why the `create`
operation's call is unreachable from the command line, and the rule
moved to the `shared` crate for exactly that reason: with the
comparison inline in the operation, replacing the whole condition with
`true` left all 17 integration tests of the split sparse subformat
passing, because the operation is excluded from the workspace and has
no unit tests where it lives. The guest's call stays as defence in
depth against a host that disagrees with itself, and the arithmetic is
now tested where a test can run.

The next group is **16 output-locate and verify cases**, guarding
`OutputConfig::locate_virtual` and `verify_output_config`. Four weaken
the resolver: the span walk, the device-address `checked_add` made
wrapping, the reserved-run refusal and the `remaining_in_span`
subtraction. Eight weaken the gate, one per refusal (a null pointer, a
zero length, a page shorter than the structure, an invalid page, an
unsound table, the capacity bound exactly and the capacity refusal
altogether) plus the sector-size multiplication that makes the
comparison one in bytes.

Three more guard the gate's rule that every reserved run is a whole
number of the *output device's* sectors, which is the gate's alone:
`extents_are_sound` holds a run to a whole 512-byte VMDK sector, and
takes `&self`, so it cannot ask the device how large its sectors are.
One removes the rule, one holds the run to the VMDK sector instead of
the device's — the bug the rule was written for — and one spells the
test as a remainder, which faults on the zero sector size the third
test hands it rather than refusing. `create` forces a 512-byte output
sector, so these unit tests are the whole of what exercises the rule.

The sixteenth is the survivor
`output-verify-reserved-total-overflow` described below.

The next group is **24 multi-extent output, host side cases**,
guarding the host's half of a multi-extent output. Three weaken the
concatenated writer: the refusal of a write that leaves its member's
run, the refusal of a write that begins past the last run, and the
half-open boundary that decides which member a write belongs to. Four
weaken the output config page writer: the whole-device-sector rule for
runs and for the capacity, and the two comparisons of the reserved
total against the capacity (widened by a whole device sector, and
tightened to refuse equality). The over-capacity case is widened by a
sector and not a byte because a total and a capacity are both whole
sectors by then, so a one-byte widening cannot change an outcome.

Three guard the refusals that run before anything is created: the
pairing of exactly one extent file with each of the laid-out table's
runs, a derived extent that already exists, and the extent ceiling.
Four more guard the store constructor's own rules: a reserved run of no
bytes and one that is not whole sectors, both of which the guest's
extent table refuses too; the mode a member is created with, which an
extent shares with the descriptor that names it; and the `?` on the
extension, which is the only thing refusing a member that is not a
regular file.

Eight guard the ordering that keeps a descriptor from naming
unfinished extents: a failed write being recorded, the same for a
write whose end overflows, the finalised state being entered, a second
finalise, a finalise after a failure, a write after a failure, a final
length past the member's run, and the wrong number of final lengths.
The last two are the token's extent-count cross-check, and the
decision that makes a pre-open refusal of the store constructor a
refusal to the caller rather than a raw errno.

One thing in this group is deliberately unguarded and worth naming:
nothing mutates away the `self.sync()` call in `finish_extents`. The
`fsync` is not observable from a test, here or in the store's own
`sync` tests, and the project has no portable way to inject a failed
one, so the case would be a documented survivor whose reason is "a
missing fsync cannot be seen" -- which is this paragraph. What holds
"every member is synced" is that the function reuses the store's own
`sync` loop rather than keeping a second one; what nothing holds is
that it calls it at all.

The last group is **4 split sparse create cases**, guarding the
per-extent planner each extent of a `twoGbMaxExtentSparse` create is
written from. Three are about the two grain directories, which hold
different entries because each addresses the grain tables immediately
following itself: one fills both copies as the redundant one, one
fills both as the primary, and the third hands the header builder a
redundant-directory offset of zero, which clears `FLAG_USE_RGD` and
declares an extent with no redundant copy. The fourth drops the rule
that an extent's file begins on a whole 512-byte sector. Each names a
unit test in the `create` crate, which is where the directories'
entries are asserted against the geometry the qemu pin corroborates --
the one property a structural comparison with `qemu-img` cannot
check, since the structural parser reads neither directory.

The final group is **14 split convert cases**, guarding the refusals
and the sparse writer behind `convert -O vmdk --subformat
twoGbMaxExtentFlat` and `twoGbMaxExtentSparse`. Four remove or loosen the
64-extent ceiling, which both subformats share: once as the host's own
unit test, once through each subformat's integration test, and once as
an off-by-one that admits 65 extents. Two let `-c` through for each
subformat, and two misspell a subformat so the allowlist no longer
admits it.

Three mutate the straddling-sector rule and name the `vmdk` crate's own
unit test, not the integration path. Convert gives the output device the
smaller of `--sector-size` and the grain, so the metadata region always
ends on a device-sector boundary and no convert produces a straddling
sector; a mutant judged through convert would survive because nothing
reaches it, which looks the same as a missing test. The three emit the
sector early (so it is written twice), never write it, and let the first
grain overwrite the room the metadata tail needs.

Three guard the table entry for an unallocated grain, which must stay 0:
the crate's unit test, the same mutation through a rebuilt guest against
the pinned bytes, and a guest that writes an all-zero grain instead of
skipping it. A writer that populated every entry reads back correctly and
differs from qemu-img only in bytes, so the byte comparison is the one
that matters.

There are **6 split measure cases**, guarding the arithmetic behind
`measure -O vmdk` for `twoGbMaxExtentFlat` and `twoGbMaxExtentSparse`.
Five break a term in the `measure` crate and name that crate's own unit
test: the short tail extent being charged a full extent's overhead (the
2049 MiB case), the count of full extents, the descriptor bound's
per-extent coefficient (lowered to 16, which is below what the pinned
11-extent descriptor needs), and the flat extent count and span. The
sixth restores the guest's old `_ => MonolithicSparse` fallback in
place of the two split arms. The guest is excluded from `cargo test
--workspace`, so that case alone is judged through the real binary by
`tests/test_measure_vmdk_split.py`: with the fallback a split target is
measured as the wrong layout and reported with exit 0.

There are **25 split check cases**, guarding the validation `check` does
of a `twoGbMaxExtentSparse` or `twoGbMaxExtentFlat` descriptor, which
covers every extent and not the first alone. Thirteen are host-side unit
mutants and four more break the same host guards through the real binary.
The host guards are the VMDK4 magic check in `read_sparse_extent_header`,
its `read_exact` and the short-file message that depends on it, the
regular-file test, the three arms that refuse an extent whose header was
unusable or never arrived, the extent-not-found mapping and wording, and
the truncation comparison in `layout_descriptor_extents`. That comparison
has four mutants: removed, off by one, applied to the first extent only,
and made against the raw file length instead of the length rounded up to
a whole sector. The last is the one that matters, because it refuses a
file one byte into the last metadata sector, which `qemu-img` opens.
Eight break the guest walk in the `check` operation, which `cargo test
--workspace` excludes, so they are judged through the real binary by
`tests/test_check_vmdk_split.py`: walking the first extent only, not
folding a later extent's errors into the result, and three that read
the wrong place: dropping the base offset that places an extent's reads
in the device, not passing it to the walk, and reading the first extent's
header for every extent. The last two are judged by the sound-image test
rather than a damage test on purpose: they make every later extent report
errors, and a damage test that only asks for exit 2 is satisfied for the
wrong reason (the damage tests still pass against both).

The two bound mutants (the whole device instead of the extent's file, and
the file length not rounded up to a sector) are each killed by a different
test from the one that seems obvious: an entry damaged in the next-extent
test is also a mismatch with the redundant grain table, so that test
exits 2 without the bound.

The eighth guest mutant guards the skip of a flat extent: only a descriptor led by a
sparse extent reaches the walk, so the test rewrites a split-sparse image
to name a flat extent second, and a walk that read that extent's payload
as a header would report errors on a sound image.

Most of the reader cases name a test in the `qcow2` crate and run it
with the full input-format feature list, because the
arms are behind `vhd-input` and `vhdx-input` and a run without those
compiles the mutation away and reports a pass nobody earned. Several
also break a unit test in the `vhd` or `vhdx` crate, which is
deliberate duplication: the crate test pins the helper and the case
here pins the arm that calls it. Running one named test in one package
is what keeps them separate, since `make test-rust` stops at the first
failing crate and would otherwise never reach the arm.

Some name a `vhd` or `vhdx` test instead, because the property is
genuinely the crate's and not the arm's — `--list` shows which, so
the number is deliberately not written here. The arm calls the
ownership coalescer once per run, each time with a correct starting
byte, so a coalescer that stops at a bitmap byte boundary serves the
same bytes in two runs instead of one and no arm test can see the
difference. The same goes for a chunk group of no sectors, which is a
property of the state's geometry rather than of any read. That is not
a weak arm test; it is where the property lives. Each such case says
so where it is defined, and each was established by watching the case
fail while it named an arm test.

**3 survivor cases** are among them: `rust_survivor_case` asserts that
a mutation is *not* caught, with the reason recorded at the case.
`output-extent-count-non-zero` drops the zero half of the output
extent table's count rule; it survives because a count of zero leaves
the extent slice empty, so the first-entry rule refuses the table
anyway. The explicit check is kept so that the count rule does not
depend on a later rule's ordering, which makes the redundancy
deliberate rather than dead.
`output-verify-reserved-total-overflow` makes the capacity check's
overflow arm accept; it survives because the arm is unreachable once
`extents_are_sound` has passed, the runs then tiling exactly from zero
so that their total is the last run's end and cannot wrap. The arm is
kept because a wrapped total compares small and would admit the one
table nothing before it refuses.
`vhd-read-classify-stops-at-the-first-mixed-verdict` applies an early
exit a review suggested for `classify_vhd_chunk_ownership`; it
survives because the classifier's full walk is also the chunk's
validation, and `read_vhd_child_runs` repeats that walk and refuses an
undescribed stretch by itself. The change is therefore
behaviour-preserving, and declining it keeps two independent checks on
a fail-closed path rather than one. The verdict is inverted for these:
surviving scores `SURVIVOR` and passes, and being *killed* scores
`FAIL` — not because catching a bug is bad, but because it means the
recorded reason no longer holds and the comment is now lying. A
surviving mutation is a real result about the tests, and keeping it as
a case means the next person to meet it reads the reason instead of
concluding the test is weak.

Four of the integration cases (`oracle-*`) name the libvhdi
cross-check in `tests/test_differencing.py`, which skips without
`vhdiinfo` on `PATH` (Debian: `libvhdi-utils`). A skipped test scores
`BROKEN`, not `PASS`, so the harness needs that package installed to
report a clean run; it warns once up front when it is missing.

A full run took **4m59s** on a warm tree with `vhdiinfo` present and
everything passing, and 4m43s when it held 57 cases; an earlier run
of the same tree took 9m38s because it also had to build a docker
image. Before the reader cases existed the writer cases alone took
2m32s, 2m44s and 3m35s on three measured runs. Those are observations rather than estimates:
an earlier "about two minutes" here was a guess, and an understated
figure invites the reader to assume a run has hung. Expect a spread,
which is cargo and docker layer caching. The writer cases are
dominated by the 24 `make instar` rebuilds their integration tests
need; the reader cases need no rebuild but each recompiles the
`qcow2` crate in release with the full feature list. The five compare
cases are integration cases too, so they add ten more rebuilds: four
of them together measured 1m51s on a warm tree.

Both devcontainer images must already exist, because
`tools/cargo-in-container.sh` and the integration cases run them
rather than building them. On a machine that has neither, `make
instar-devcontainer` and `make instar` build them first, and that is
tens of minutes rather than minutes.

```bash
tools/mutate-differencing.sh          # every case
tools/mutate-differencing.sh --list   # the case names, run nothing
tools/mutate-differencing.sh NAME...  # only the named cases
tools/mutate-differencing.sh --self-test        # check the verdict classifier
tools/mutate-differencing.sh --check-patterns  # do the mutations still land?
```

Three things run in the `ci-tooling` job, because a full run needs
docker, testdata and `/dev/kvm` and so never runs on a pull request —
which would leave the harness free to rot unnoticed, and a harness
that has rotted quietly is worse than none, because its green is
trusted.

| Guard | Answers | Cost |
|---|---|---|
| `--self-test` | does the verdict classifier classify correctly? | milliseconds |
| `--check-patterns` | does every mutation still have exactly one place to land, and do the case, reader and survivor counts here and in the script still agree? | a few seconds |
| `tools/ci/test-replace-once.sh` | does the literal replace helper still refuse zero and multiple matches, and count them correctly? | milliseconds |

None of them needs docker, a venv, testdata or a build.

`--check-patterns` does not check test ids.
`tools/ci/check-mutation-test-ids.py` does, for this harness and every
harness in `tools/mutate/`. A case naming a test that does not exist
proves nothing, because the load failure can look like a caught
mutation. The check takes each harness's `--list`, which names every
case and its targets and changes and builds nothing, and looks up the
integration targets in `stestr list`. A harness in `tools/mutate/`
without `--list` fails it; `backups.sh` is a library and is exempt.
`tools/ci/check-test-partition.sh` runs it, in the `ci-tooling` job.

`tools/mutate/output-integrity.sh` is a second, smaller harness, for
the output-integrity guards (#883, #946, #951, #985): which files a
finished conversion flushes, what a `--no-create` target is measured
against -- a regular file by the stat before the open, a device by a
seek to the end of the descriptor -- and whether its length, its own
bytes under the guest's zero-padded final sector, and its zero ranges
survive, which files a failed `create` removes, what a failed flush
does to each subcommand's output, and what the three passes that finish
an output do when the output is not a regular file. It also holds the
one guard on the JSON report's punctuation: the comma after the
`format` key, which only a remote source of a dirty-flag-omitting
format can make wrong. Twenty-one cases as
of round five. Each case breaks
one guard, rebuilds and requires a named test to fail -- an integration
test for most, and `make test-rust-one` for the three mutants only a
Rust unit test can reach. One is a reopen that waits for a FIFO reader,
which is not a state the integration suite can arrive at, because a
FIFO refuses a structured writer's first non-sequential write long
before any post-pass; it is killed by its timeout rather than by an
assertion, which is why every case runs under one. The other two are
the `-n` finishing pass acting on a file it never measured, and holding
a device to a length -- a replacement between the guest's last write
and the post-pass, and a block device, are both outside what the
integration suite can arrange.

Where it keeps the pristine copy of a file it is about to corrupt is
`tools/mutate/backups.sh`, shared with the differencing harness rather
than written twice: a copy inside the repository, gitignored so it
outlives a `kill -9`, named by the file's full relative path, and found
again at the start of the next run, which refuses to start on top of
one. Both properties were learned the hard way in the older harness --
a mutation compiles and passes pre-commit, so a tree left mutated is a
tree nothing else in the workflow objects to, and a run that backs the
mutant up as pristine turns a crash into a guard that silently stopped
being checked.

A full run needs docker, a venv and `/dev/kvm`, so like a full
differencing run it is a developer tool rather than a CI job.
`--check-patterns` needs none of them: it counts each case's search
literal and reports the ones with nowhere to land, in about a second,
and it runs in pre-commit and in the `ci-tooling` job. That exists
because the literals are pinned byte for byte, indentation included --
three cases drifted when the output-finishing passes moved out of
`main.rs` into `src/vmm/src/output_finish.rs`, and nothing said so
until the harness was next run by hand.

The harness is kept rather than improvised per round because a guard
whose mutant was never run is a guard nobody has shown can fail -- and
one of the first nine cases did survive its first run, which is how
`convert -n` into a symlink to a too-small target turned out to be
accepted rather than refused. The case count deliberately does not
appear here: a count in prose is one more place to go stale, which is
what it did. `--check-patterns` prints it.

`tools/mutate/address-policy.sh` is a third harness, for the remote
input's address policy, its two environment variables and the fetcher's
diagnostic bitset: the NAT64
and tunnel prefixes that carry an IPv4 address inside an IPv6 one, the
IANA special-purpose IPv4 ranges, the reading of
`INSTAR_FETCH_ALLOW_LOOPBACK`, the reading of
`INSTAR_FETCH_TRUST_ANCHOR` -- its bound, its refusal of an empty file
and the line it prints about having replaced the public roots -- the
refusal the fetcher owes a peer whose init datagram the socket layer
would not take, and the shift that chooses the bit a
reported failure class is recorded by. It is, with the
descriptor-bound harness below, one of the two cheapest to run: every
guard it breaks is reachable from a Rust unit test, so a
case is a crate rebuild and one test module, with no `instar` binary, no
integration suite and no `/dev/kvm`. It shares
`tools/mutate/backups.sh` with the others and has the same
`--check-patterns`, which pre-commit runs.

Some of its cases widen a range rather than removing a check, because a
deny list's tests are the ones most likely to be satisfied by a function
that does nothing: a table of refused addresses passes against a screen
that refuses everything, and a table of permitted ones against a screen
that refuses nothing, so both halves of the table need a mutant of their
own.

`tools/mutate/image-lock.sh` is a fourth harness, for the advisory
write lock: how a refusal reaches the user, what a refused multi-file
output leaves behind, the enumeration of lock sites both security pages
derive their subcommand list from, and the LUKS structured-target
refusal marker. Some of its cases exist because a weaker check passes
against the broken tree: a test matching the message's first words
passes against a Rust `Custom { .. }` dump, and a documented count of
lock sites goes stale without any test noticing.
It shares `tools/mutate/backups.sh` with the other four and has the
same `--check-patterns`, which pre-commit and CI run.

One of its cases mutates `docs/security.md` rather than source, and is
checked by running `tools/ci/check-image-lock-sites.py` rather than a
test: the property is that both security pages name every function that
takes the lock and agree on how many there are, and a script is what
keeps that true. A harness that could only mutate code could not check
it. The `warn!` on a filesystem that cannot lock has no case, because
reaching it needs a mount whose `fcntl` answers ENOLCK or EOPNOTSUPP
and the suite has none to offer.

`tools/mutate/descriptor-bound.sh` is a fifth harness, for the bound
on the VMDK descriptor the host reads (#1158): the comparison that
refuses a descriptor longer than `MAX_DESCRIPTOR_BYTES`, its direction,
the cap's own value, the check that the path is a regular file, and the
one byte read past the bound that tells "longer than it" from "exactly
on it". Most of its fixtures are sized off that one constant, which is
the shape whose tests stop discriminating: a guard refusing everything
satisfies the two over-the-bound cases, and one refusing nothing
satisfies the case on the bound, so the direction gets a mutant of its
own. The cap's value needs the one fixture that is not sized off it -- a
fixed 16 KiB descriptor with an extent line past the old 8 KiB cap,
which is the shape #1158 was reported as -- because every fixture that
scales with the constant survives a cap put back to 8 KiB. The
regular-file check needs its message asserted rather than its refusal,
since a FIFO reads as an empty descriptor and is refused for declaring
no extents either way. That the read runs to EOF rather than trusting
one `read` has no case, because a read of a regular file returns the
whole request and no unit test can tell the two apart.
It shares `tools/mutate/backups.sh` with the other four, and
`--check-patterns` is run by pre-commit and CI.

`tools/check-no-capability-claims.py` is a related but separate tool,
not one of the five above: it fails, naming the line, if anything in
the tree says instar cannot read or compose a differencing image — a
claim that was true when it was written and became false once
five operations learned to compose one. It runs in the `ci-tooling`
job, with its `--self-test` beside it; until #663 it ran nowhere, and
the only evidence the convention held was a one-off `exit 0` recorded
in a plan file.

It reads whole paragraphs — runs of non-blank lines, flattened —
across `src/**/*.rs`, `tests/**/*.py`, `docs/**/*.md`,
`tools/**/*.py` and `scripts/**/*.py`, so
Rust comments and block comments, Python docstrings, assertion
messages and Markdown prose all fall out of one pass. That breadth is
not incidental. A line-granular grep missed a claim in
`src/shared/src/lib.rs` that wrapped mid-phrase, and a
comment-granular version of the script then missed a second one in a
`tests/` assertion message, which is why it reads string literals and
prose rather than comments alone. Expect it to flag a docs page or a
test message, not only a `//` comment.

One tree is excluded on purpose: `docs/plans/` records what was true
when each plan was written and prescribes the sweeps that made it
false. Editing it to satisfy the script would falsify a record.

Build trees are excluded for a duller reason: `src/target/` and
`tests/.venv/` are inside two of the globs, and pathlib matches dotted
directories, so a developer who had built the tree scanned 1,199 files
where CI's fresh checkout scans 277. Those 922 extra files are
generated and vendored code, where a claim would be reported against a
path nobody can edit — and the two counts disagreeing makes the figure
the script prints useless as evidence.

Which trees those are is git's answer and not a list here: the scan
asks `git check-ignore` about everything its globs matched and drops
what git ignores. The first version of the exclusion was a hardcoded
prefix tuple and had already drifted — `.gitignore` is `**/target/`
and `src/fuzz` carries its own, so `src/fuzz/target/`, where the
cargo-fuzz crate builds outside the main workspace, was ignored by git
and scanned here. A tree git cannot be asked about, such as an
exported source drop, falls back to the prefixes, and the self-test
reports that check as skipped rather than failing on it.

The pattern is anchored on what a claim says instar cannot act *on*
rather than on the verb, because that is what decides whether the
claim is false. An unscoped claim naming a differencing image or a
parent as the thing instar cannot read or compose is flagged; a scoped
one that happens to use the same words is not — "a chain instar cannot
compose", said of a differencing image whose own parent is itself
differencing, is still true and stays clean, as does a statement about
any unsupported source. The script's own docstring and `--self-test`
carry the specimens; this page deliberately does not spell the flagged
form out, because a page containing it verbatim is indistinguishable,
to anyone skimming, from a page making the claim — and the checker
reads this page too.

`--self-test` pins sixteen checks: nine claim forms it must flag or
clear, each one that actually appeared in this repository, and seven
about the scan itself. That it reads files at all from a working
directory other than the repository root exists because the script
globbed relative to the current directory and reported a clean tree,
exit 0, having read nothing, whenever it was run from anywhere else;
it now resolves the repository from its own path and refuses to report
a clean tree on a scan that matched almost no files.

The other six are about what the widened scan reads, which the claim
forms cannot see: that every glob matches at least one file, that a
docs page below `docs/` itself is read, that nothing under
`docs/plans/` is, that nothing named in `EXCLUDED` is, that the
ignore filter drops the build trees git ignores and only those, and
that the prefix fallback drops the same two. The per-glob floor is the
load-bearing one.

The fallback is checked because git answers in every checkout, so the
branch that runs when it cannot be asked is the one nobody reaches --
and it is the half that has already rotted once. One expectation over
both halves means a prefix tuple that stops covering a build tree git
ignores fails here, rather than in an exported source drop where
nobody is running the self-test.
The aggregate floor was sized for three globs, and with five any
single glob could stop matching -- the precise failure a floor exists
to catch -- while the other four held the total in the hundreds. The
real scan refuses for the same reason: a glob that matches nothing it
may read means whatever that glob covers is not being checked, which
is reported rather than passed. The nested-docs check is there because
the glob *was* `docs/*.md`, non-recursive, which hid 36 pages
including every commentary page while the docstring presented the
`docs/plans/` exclusion as the deliberate one.

`--self-test` exists because the classifier is the one part of the
harness nothing else checks — everything else is checked *by* it — and
it shipped misreading `FAILED (errors=1)` as a caught mutation, which
no run of the harness itself would have revealed.

`--check-patterns` exists because every search string is pinned to
`src/` byte for byte, indentation included. A `rustfmt` change that
moves a space turns a case `BROKEN`, and without this nothing would
say so until someone spent the full run. It runs as the
`mutation-patterns` pre-commit hook on any `.rs` change, and as a step
of the `ci-tooling` job, which is the backstop for a commit made with
the hooks uninstalled. It reports `LANDS` and
`DRIFT` rather than `PASS` and `BROKEN`, because it applies no
mutation and runs no test and those words are defined above as facts
about a run that did both.

It also reads the case count out of *this page* and compares it with
the script's own constant, so the two cannot drift apart. That is a
recent correction: the check previously compared the script against
itself while the documentation claimed otherwise, which is the exact
species of unverified claim the rest of this section is about.

The verdicts are the point of the script:

| Verdict | Meaning |
|---|---|
| `PASS` | The mutation applied and the named test failed. The test guards the property. |
| `FAIL` | The mutation applied and the test still passed. The test does not guard the property. |
| `BROKEN` | The case proved nothing: the mutation could not be applied, the test never ran (a wrong package name, a build error, a filter that matched no test), the test skipped, or the test does not pass against unmutated source. |

`BROKEN` exists because the interesting failure mode of a mutation
harness is not a test that fails to fire, it is a case that scores a
pass without having earned it. There are three ways that happens, and
the harness closes each:

* **The mutation never lands.** A substitution matching nothing leaves
  the code unchanged, the test passes for the ordinary reason, and a
  naive harness calls that a pass. Every edit therefore goes through
  `tools/replace-once.py`, a **literal** find-and-replace — no regex,
  no `sed`, no escaping rules — that exits non-zero unless the search
  string occurs exactly once in the target file.
* **The test was already red.** A test broken on `develop`, or red for
  an environmental reason, fails again with the mutation applied and
  the failure gets credited to the mutation. Each named test is
  therefore run once against unmutated source first, and a case whose
  baseline does not pass is `BROKEN` rather than `PASS`. Baselines are
  cached per target, so the baseline cost is one run per distinct
  target rather than one per case, and no extra rebuilds
  — the integration baselines reuse the clean binary each case
  restores anyway.
* **The test errored rather than failed.** `unittest` reports an
  exception raised outside an assertion as `FAILED (errors=1)` — the
  same `FAILED` line a caught mutation produces. Matching on the word
  alone meant a missing testdata checkout, which makes `setUpClass`
  raise, scored `PASS` for every integration case without one
  assertion being evaluated. A genuine catch always says `failures=`,
  so `errors=` is now `BROKEN`, and the script refuses to start
  without testdata at all.

The script exits non-zero if any case is `FAIL` or `BROKEN`.

The log of any case that does not pass is kept under
`.mutation-backups/logs/` and named in the report, because the scratch
directory dies with the process and the one moment the `cargo` or
`unittest` output is wanted is when something went wrong. Those logs
are cleared at the start of each run, so a stale one cannot be read as
current.

Naming a case that does not exist is an error rather than an empty
pass: a mistyped name used to run nothing and report `0 cases: 0 PASS,
0 FAIL, 0 BROKEN` with exit 0.

Originals are copied into `.mutation-backups/` (gitignored) before each
edit and copied back afterwards, including on interrupt. Restoring with
`git checkout <path>` is deliberately avoided: it discards uncommitted
work. After a run, `git status --short` should be unchanged and the
`instar` binary rebuilt from clean source.

The backup lives inside the repository rather than in a `mktemp -d`
because a `mktemp -d` dies with the process: a run that is **killed**
rather than interrupted leaves its mutation applied with nothing to
restore from. Since a mutation is a small change that still compiles,
`pre-commit` and `cargo build` both pass on it and nothing downstream
would notice. So the script also **refuses to start when `src/` has
uncommitted modifications**, listing what changed and printing the
exact command to put it back — the surviving backup where there is one,
`git checkout -- src/` otherwise. That turns a killed run into a
refusal at the next invocation instead of a surprise at some later
commit. Pass `--allow-dirty-src` when the modifications are your own
work in progress and you want the harness to mutate on top of them.

Two properties in this area are deliberately **not** mutation-tested.
The `(_, true) => ERROR_PARENT_FORMAT_MISMATCH` arms of
`vhd_opts_from` and `vhdx_opts_from` are unreachable by construction —
the operation refuses a wrong-format parent, and then a format-right
but identity-less parent, before either arm can be reached — so no
single substitution in them changes observable behaviour. And a
fixed-subformat `vpc` child with `-b` is refused on the host before the
emitter sees it, so it is a host-argument case rather than an emitter
one.
