# PR 995 follow-up: JPEG_ALPHA images

## Situation

PR [#995](https://github.com/shakenfist/ryll/pull/995) added
JPEG_ALPHA (image type 108) decoding: a new
`shakenfist-spice-renderer/src/channels/jpeg_alpha.rs`, a
`decompress_lz_alpha` LZ `XXXA` decoder in the compression
crate, a `JpegAlphaHeader` wire type, an opaque pass for the
primary surface, and a `fuzz_jpeg_alpha` target. It also
carried the `SpiceAlphaBlend` `flags8` fix (`SIZE` 23 -> 22),
byte-identical to the one in #997.

After the review the contributor revised the branch, then
rebased it onto develop once #997 had landed. Both things
this plan suggested were done on their branch and are marked
below: `alpha_flags` became `u8`, and the channel-level
fixture became 8x32 instead of square. The rebase also
rewrapped the over-long `docs/spice-protocol.md` line that
#997 left behind, reused #997's merged `alpha_blend` test
helper rather than keeping a duplicate, and turned the
JPEG_ALPHA test into a #995 x #997 integration test.

Wave 0 was clean on all six scanners, Wave 1 found no critical
or high issue, and the LZ alpha control-byte decoding, the
far-distance condition, the bottom-up flip and the 9-byte
header were each verified field by field against
`lz_decompress_tmpl.c`, `lz_common.h`, `lz.c` and
`spice.proto`. What remains is below.

The single most consequential thing in that PR is worth
recording: the `flags8` fix is not cosmetic. `src_bitmap` is
an absolute byte offset into the message body, so reading
`alpha_flags` one byte too wide made `alpha` the low byte of
that offset and left the offset itself straddling
`src_bitmap[1..4]` and `src_area[0]`. Every DRAW_ALPHA_BLEND
resolved its source image at a wrong offset and bailed.

## Must fix

None. No correctness or security defect was found that this
PR introduces.

## Should fix

- **`docs/spice-protocol.md`, "Decode limits": add the new
  decoder.** That section is our only inventory of which
  decoders apply the allocation guard before allocating.
  `decompress_lz_alpha` applies `limits::rgba_len` and is not
  listed. It also outputs a one-byte plane rather than RGBA,
  so "its RGBA output" needs rewording in the same sentence.
  A security inventory that silently goes incomplete is worse
  than one that was never written.
- **`shakenfist-spice-compression/README.md`, "Return
  types".** `src/lib.rs` gained a note for
  `decompress_lz_alpha`; the README's parallel sentence did
  not, and the README is the crate's published page.

## Should consider

- **RESOLVED on the contributor's branch.
  `SpiceAlphaBlend::alpha_flags` should be `u8`.** The PR
  establishes the field is `flags8` on the wire and reads it
  with `read_u8`, then widens it with `u16::from`. The
  justification given is that the field is public, but `grep
  -rn SpiceAlphaBlend --include=*.rs` finds consumers only
  in this crate and the renderer, both inside this
  workspace, and the type has a reader and no writer, so
  nothing can widen it back onto the wire. Taking `u8` would
  also delete the doc comment that currently exists to
  explain the discrepancy. #997 makes the identical change,
  so this is one edit to both.
- **A SOF-header dimension pre-check for JPEG_ALPHA.** The
  alpha plane is bounded by the descriptor; the JPEG is
  decoded in full and only then compared with it. A 1x1
  descriptor plus a few KB of uniform-grey 16384x4096 JPEG
  makes us allocate 256 MiB and decode 64 megapixels, then
  discard it. spice-common does better:
  `canvas_get_jpeg_alpha_impl` calls `begin_decode` for the
  header, compares against the descriptor, and only then
  decodes. We cannot follow it today because `JpegDecoder`
  exposes only `decode` and `name`, and the header-only
  helpers are private to `jpeg.rs` -- a `dimensions()` method
  means implementing it on five `cfg`-gated backends, three
  of which no CI leg reaches. The existing `ImageType::Jpeg`
  arm is looser still: it takes the decoder's dimensions and
  never compares them to the descriptor at all. So this is
  not a regression, and the new path is the stricter of the
  two.
- **`width.saturating_mul(4)` in `decompress_lz_alpha`.** The
  `stride != width * 4` check is safe only because
  `limits::rgba_len` on the line above has already refused
  `width > 16384`. The comment names that dependency, which
  is the right instinct, but a saturating multiply or a `u64`
  comparison would make it unconditional and cost nothing.
  The ordering is pinned by a test, not only by the comment:
  `lz_alpha_header_that_does_not_fit_the_image_is_refused`
  includes `(u32::MAX, 1)` and writes the stride with
  `wrapping_mul`, so moving the stride check above `rgba_len`
  panics the test -- but only in a debug build, which is what
  `make test` and CI use.
- **Two spellings of "primary surface" in one file.** The new
  opaque pass keys on `PRIMARY_SURFACE_ID`, i.e.
  `surface_id == 0`, where `display.rs:1443` tests
  `channel_id == 0 && surface_id == 0`. The new spelling is
  the right one -- each display channel's surface 0 is that
  monitor's screen, and the `channel_id == 0` at 1443 is
  about which monitor drives the window size -- but nothing
  connects the two, so the next reader may reconcile them the
  wrong way. One cross-reference fixes it.
- **The `fuzz/Cargo.toml` comment.** It runs to ~100 columns
  in a block that wraps at ~76, and its claim that the tree
  "compiles no C at all" is overstated: `libfuzzer-sys`
  compiles C++ in its own build script. The wording predates
  this PR, so it is ours, not the contributor's. Reflow and
  narrow it to "no C from the decoders" in the same edit.
- **`jpeg_alpha.rs`'s module header** repeats most of the new
  `docs/spice-protocol.md` text, and its sentence about
  Windows QXL RGBA has no bearing on decoding in that file.
  `comment-proportion` would trim it.
- **`decompress_lz` and `decompress_lz_alpha` compute run
  length in two idioms.** `(ctrl >> 5) + 2` for `XXXA` and
  `(ctrl >> 5)` for RGB24/RGB32 are both correct against the
  reference, which applies `len += 3` and `len += 1`
  respectively, but neither cross-references the other.
- **The new fuzz target runs contributor-authored code on a
  self-hosted VM runner.** `tools/fuzz-targets.sh` reads the
  target list from the manifest, so `fuzz_jpeg_alpha` joins
  the nightly `fuzz.yml` run automatically on merge.
  `fuzz.yml`'s top-level permission is `contents: read` and
  this is normal for merged code, but nobody chose it
  explicitly.

## Test coverage gaps

Coverage is strong: every guard the new decoder adds is
pinned, including the stride check, the header fields, both
row orders, literal and match overruns, the 8191/8192/8193
distance boundary, and the JPEG dimension mismatch with its
specific `warn_once` key. The gaps are narrow.

- **RESOLVED on the contributor's branch; the fixture is now
  8x32. Every channel-level JPEG_ALPHA image is 16x16.**
  Swapping width and height in the call to
  `decompress_lz_alpha` would go undetected. One non-square
  case closes it, and this is the one gap worth asking the
  contributor for.
- **Alpha/pixel pairing is checked by row only.** Colour and
  alpha are constant within each row, so a horizontal mirror
  or a column offset would pass. The code is a plain `zip`,
  so the risk is small.
- **Dimension mismatch is tested by width only.** A
  height-only or same-area mismatch (8x32 in 16x16) would
  still pass a weakened tuple comparison.
- Bytes left over after the alpha plane is full are accepted,
  and no test states that this is intended.
- The fuzz target covers the parser and `decompress_lz_alpha`
  but not the renderer's `decode_jpeg_alpha`, so the JPEG
  decode, the size comparison and the pairing are not fuzzed.
- No test checks that the GLZ dictionary keeps its alpha
  after a primary-surface draw; the opaque pass currently
  sits after the insert.

## Administration

### Tracking

- Original PR: https://github.com/shakenfist/ryll/pull/995
- Contributor: geiman (Matt Geiman)
- Reviewed under `MERGE-TEMPLATE.md` on 2026-12-31, teachy
  level **light**, range
  `b160e38faffd..0ef8daa79ff7`.

### Context

- #995 and #997 both carry a byte-identical `flags8` fix to
  `shakenfist-spice-protocol/src/messages/display.rs`, and
  both rewrite the same `docs/spice-protocol.md` paragraph in
  incompatible directions. Land #997 first and drop #995's
  version of that paragraph on rebase, keeping its
  independent doc changes. See
  [PLAN-pr997-followup.md](/components/ryll/plans/PLAN-pr997-followup/).
- The `alpha_flags` type change is shared with #997.
