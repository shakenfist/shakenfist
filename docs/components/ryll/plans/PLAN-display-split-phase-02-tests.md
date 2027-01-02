# Splitting the display.rs files, phase 2: renderer tests out

Master plan: [PLAN-display-split.md](/components/ryll/plans/PLAN-display-split/).

**Planning effort:** medium. **Review effort:** medium; the move is
checked by script, so read the headers and the JPEG commit.

Line numbers below are those of `2a92bd29`.

## Scope

In: moving the inline `mod tests` of
`shakenfist-spice-renderer/src/channels/display.rs` (3705-7043) into
files under `channels/display/tests/`; and rehousing its three
`jpeg_decoder_rs_*` tests, which test the compression crate.

Out: all production code, including its visibility; any change to what
a moved test asserts; `stream_compositing.rs`, which is not edited.

## What the survey found

The module is 3,339 lines: 105 tests, 46 helpers and one nested module,
`stream_compositing`, with 14 tests of its own. The commit that adds
this file corrects the first three points in the master plan.

1. **Seven test files are not enough.** The image tests alone are about
   1,480 lines, past the 850 target.
2. **Two of the three JPEG tests repeat existing ones, and the third
   does not.** In `shakenfist-spice-compression/src/jpeg.rs`,
   `jpeg_decoder_rs_decodes_the_fixture_within_the_bound` (2263) makes
   the same assertions as `..._valid_jpeg_returns_rgba` on a 32x32
   image rather than 2x2, and `jpeg_decoder_rs_rejects_non_jpeg_payloads`
   (2311) covers the empty input. Nothing there feeds
   `JpegDecoderRsDecoder` a truncated JPEG.
3. **That crate cannot encode the test JPEG.** Its dev-dependencies are
   `tokio` and `proptest`.
4. **`stream_compositing.rs` can stay as it is.** `mod
   stream_compositing;` finds the same file from `display/tests.rs` as
   from the inline module. It takes everything through `use super::*;`,
   so `tests.rs` must keep today's four `use` lines. Two of the names,
   `StreamDataSized` and `stream_create_payload_full`, are used by it
   alone.
5. **Private items stay reachable.** `stream_compositing.rs` already
   uses `display.rs`'s private items from where the new files will sit.
6. **Seven items carry a `cfg(feature)`**, all in `streams.rs` below
   (5096-5283). `make lint` builds the tests without them, and with each
   alone.

Nothing outside the module names these tests, apart from the mutation
tables in `PLAN-untrusted-value-sweep-phase-03-close-the-gaps.md`, which
record what was run then and are left alone. No open pull request
touches the file.

### The partition

| File | Lines of `display.rs` | Size | Tests |
|---|---|---:|---:|
| `support.rs` | 4529-4574, 4643-4714, 5487-5591, 5754-5772, 6401-6418 | 283 | 0 |
| `draw_decode.rs` | 3771-4283 | 516 | 17 |
| `telemetry.rs` | 4284-4358 | 78 | 5 |
| `stream_report.rs` | 4359-4517, 4760-4868 | 271 | 14 |
| `dispatch.rs` | 4575-4642, 5010-5091 | 153 | 6 |
| `streams.rs` | 4518-4528, 4715-4759, 4869-5009, 5094-5356 | 461 | 10 |
| `draw_ops.rs` | 5357-5383, 6067-6205, 6798-6838 | 208 | 9 |
| `glz.rs` | 5384-5477, 5806-6066 | 358 | 12 |
| `images.rs` | 5478-5486, 5592-5753, 6352-6400, 6538-6797, 6839-6865 | 510 | 13 |
| `image_cache.rs` | 5773-5805, 6206-6351, 6419-6537 | 301 | 10 |
| `link_up.rs` | 6866-7042 | 181 | 6 |

That is 102 tests, and the three JPEG tests make 105. Sizes were
measured on a scratch copy after `rustfmt`; it was not compiled. Every
helper outside `support.rs` is used only by the file it goes to.

## Decisions

1. **Delete the two duplicate JPEG tests, and move only the truncated
   one.** This is the choice most open to argument, since the plan
   otherwise promises to lose no test. Keeping the 2x2 case would mean a
   new dev-dependency on `image`, for a test that checks only the
   decoded size. The commit names the two tests that cover the ground.
   If the operator would rather keep it, step 2a adds `image` as a
   dev-dependency and moves that test too.
2. **`display/tests.rs`, not `display/tests/mod.rs`.** It matches how
   `display.rs` sits beside `display/`.
3. **Files follow the subject under test, not the message that carries
   it.** `dispatch.rs` holds what `handle_message` answers itself:
   surface creation, palette invalidation and short messages. `glz.rs`
   and `image_cache.rs` take what would overfill `images.rs`.
4. **`support.rs` holds only helpers that more than one file needs**, as
   `pub(super)`, plus the helpers those are built from or belong beside.
   `tests.rs` has `use support::*;`, so each file needs only `use
   super::*;`.
5. **The note saying the DHT tests moved away (3715-3719) is dropped**
   with the JPEG tests. It records history, not a constraint.
6. **Lower the size baseline by hand** to the new length. `--update`
   could tighten other files' entries too.

## Step plan

The steps run in order in one tree, and one sub-agent can carry 2b to
2e. Each commit builds and passes tests.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | low | sonnet | none | Move `jpeg_decoder_rs_truncated_input_returns_none` (3763-3770) into `dimension_guard_tests` in `shakenfist-spice-compression/src/jpeg.rs`, dropping its inner `use`, which `use super::*` covers. Delete the other two JPEG tests, both banners above them (3715-3724), and nothing else. Check whether the renderer's `image` dev-dependency comment still holds. Commit: `Rehome the renderer's JPEG decoder tests.` |
| 2b | medium | sonnet | none | Create `display/tests/support.rs` from its spans. Put `mod support;` and `use support::*;` in the inline `mod tests`; the path already resolves. Give each item `pub(super)`. Cut and paste whole lines, dedent by four, then `cargo fmt`: no rewording or reordering. Start the file with a one or two line `//!` and `use super::*;`. Commit: `Move display test helpers to a module.` |
| 2c | medium | sonnet | none | The same, without `pub(super)`, for `draw_decode.rs`, `telemetry.rs`, `stream_report.rs`, `dispatch.rs` and `streams.rs`, one commit each. Keep every `#[cfg(...)]` with its item. A section banner moves with the lines it is in. |
| 2d | medium | sonnet | none | The same for `draw_ops.rs`, `glz.rs`, `images.rs`, `image_cache.rs` and `link_up.rs`, one commit each. |
| 2e | low | sonnet | none | What is left of the inline module is `use` and `mod` lines. Move it to `display/tests.rs` with a short `//!`, leaving `#[cfg(test)] mod tests;`. Set the `channels/display.rs` line in `tools/source-size-baseline` to the file's new length by hand. Commit: `Move display's test module to its own file.` |

## Checking the move

`BASE` is `2a92bd29`, or the last commit before step 2a if `display.rs`
has changed; the spans then need deriving again. This compares each span
with its new file in order, ignoring only what dedenting, `rustfmt` and
`pub(super)` change. Expect each file to have nothing left over but its
header. It was tried on a scratch copy, where it passed the faithful
move and caught one altered `assert!`.

```python
import re, subprocess, sys
D = 'shakenfist-spice-renderer/src/channels/display'
SPANS = {
    'support': [(4529, 4574), (4643, 4714), (5487, 5591), (5754, 5772), (6401, 6418)],
    'draw_decode': [(3771, 4283)],
    'telemetry': [(4284, 4358)],
    'stream_report': [(4359, 4517), (4760, 4868)],
    'dispatch': [(4575, 4642), (5010, 5091)],
    'streams': [(4518, 4528), (4715, 4759), (4869, 5009), (5094, 5356)],
    'draw_ops': [(5357, 5383), (6067, 6205), (6798, 6838)],
    'glz': [(5384, 5477), (5806, 6066)],
    'images': [(5478, 5486), (5592, 5753), (6352, 6400), (6538, 6797), (6839, 6865)],
    'image_cache': [(5773, 5805), (6206, 6351), (6419, 6537)],
    'link_up': [(6866, 7042)],
}
# Drop what dedenting, rustfmt and pub(super) may change, and nothing else.
def norm(s):
    return re.sub(r',(?=[)\]}])', '', re.sub(r'\s+|pub\(super\) ', '', s))

base = subprocess.check_output(['git', 'show', f'{sys.argv[1]}:{D}.rs'], text=True).split('\n')
covered = sorted(n for v in SPANS.values() for a, b in v for n in range(a, b + 1))
assert covered == [n for n in range(3771, 7043) if n not in (5092, 5093)], 'spans do not tile'
bad = False
for name, spans in SPANS.items():
    rest, at = norm(open(f'{D}/tests/{name}.rs').read()), 0
    for a, b in spans:
        want = norm('\n'.join(base[a - 1:b]))
        at = rest.find(want, at)
        if at < 0:
            bad, at = True, 0
            print(f'{name}: {a}-{b} missing, altered or out of order')
            continue
        rest = rest[:at] + rest[at + len(want):]
    print(f'{name}: left over: {rest}')
sys.exit(bad)
```

Test names, before and after. Expect exactly the three
`jpeg_decoder_rs_*` names to go from the renderer, leaving 116 from 119,
and the truncated one to appear in the compression crate:

```bash
make fetch target-dir
eval "$(make -s print-DOCKER_RUN_OFFLINE) ryll-dev \
    cargo test --frozen --workspace --features \
    shakenfist-spice-compression/encode,ryll/rdp,shakenfist-spice-renderer/harness \
    --lib -- --list" \
    | sed -n 's/: test$//p' \
    | grep -E '^channels::display::|jpeg_decoder_rs' \
    | sed 's/.*:://' | sort
```

Then `pre-commit run --all-files`, `make lint`, `make test` and, on a
clean tree, `make package-check`.

## Risks and mitigations

* **An attribute is cut from its function.** A lost `#[tokio::test]`
  turns a test into dead code. The spans were checked to start and end
  between items, and the name comparison catches it.
* **A gated test vanishes from one feature set.** The name list covers
  the full set; `make lint` compiles the tests in the others.
* **Another pull request edits the file.** The management session checks
  open pull requests for this path before step 2b and before the push.
* **Phase 3 reuses these file names for production modules.** A test
  file's `images` then means `tests::images`. Phase 3's section in the
  master plan says so.

## Definition of done

- [x] The script exits 0 and reports only headers left over.
- [x] The test name lists differ only by the JPEG tests, as above.
- [x] `channels/display.rs` has no inline tests, and lines 1 to 3704 are
      unchanged from `BASE`.
- [x] No file under `display/tests/` is over 850 lines, and
      `stream_compositing.rs` is unchanged.
- [x] The `channels/display.rs` baseline entry equals its length, and no
      other entry changed.
- [x] Pre-commit, `make lint`, `make test` and `make package-check`
      pass.

## Execution notes

* 2027-01-02 (AEDT): the operator confirmed decision 1, so both duplicate
  JPEG tests go and `image` is not added to the compression crate. The
  pull request may be opened once every check below passes.
* The partition first sent two section banners, on `STREAM_CREATE` bounds
  and `DRAW_COPY` decode, to `support.rs` with the helpers under them.
  They describe tests, so they went to `streams.rs` and `images.rs`
  instead. The table and the script above are corrected to match.
* Checked on 2027-01-02 on top of `a006167f`: `make test` passed 2,312
  tests, two fewer than before, and the name lists differ by the two
  deleted ones. Each move commit passed the 116 display tests. The banner
  correction was made after those runs and changed only comments; the full
  checks ran on the corrected tree.

## Back brief

Before step 2a, confirm that `display.rs` still matches `2a92bd29`, and
settle decision 1, the two deleted tests. Ask whether to push and open
the pull request once the definition of done passes.
