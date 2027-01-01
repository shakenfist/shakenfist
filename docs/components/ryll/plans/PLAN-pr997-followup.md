# PR 997 follow-up: alpha-zero blends

## Situation

PR [#997](https://github.com/shakenfist/ryll/pull/997) made
`DRAW_ALPHA_BLEND` with `alpha == 0` still decode an image
that is kept for later -- one flagged `CACHE_ME` or
`CACHE_REPLACE_ME`, or a GLZ image -- so the cache and the
GLZ dictionary are filled even though nothing is painted. It
also carried the `SpiceAlphaBlend` `flags8` fix (`SIZE`
23 -> 22), byte-identical to the one in #995.

The contributor revised the branch after the review and
before it merged. Everything this plan asked of them was done
and is marked below: the fifth touch condition is named in the
docs and the docstring, a visible blend is now driven through
the handler, `alpha_flags` became `u8`, and the one-variant
enum became a struct. What remains here is ryll's own, chiefly
the premultiplied-alpha question in `blit_alpha`.

Wave 0 was clean, Wave 1 found no critical or high issue, and
the wire fix was verified against `spice.proto:486` and the
field order at `spice.proto:900-906`: 1 + 1 + 4 + 16 = 22.
A sweep for the same bug elsewhere in the protocol crate
found none -- `cursor.rs:121` reads `flags16`, which
`spice.proto:1129` genuinely declares as 16 bits.

**The reachability story is the heart of this PR, and it
matters more than the title suggests.** Before the `flags8`
commit, every real DRAW_ALPHA_BLEND parsed a byte late, so
`alpha` was the low byte of `src_bitmap` and the offset
itself straddled `src_bitmap[1..4]` and `src_area[0]`. For
`src_area.top == 0` the old code saw `src_bitmap == 0` and
bailed at `warn_null_src_bitmap`; for any other `top` it saw
at least 16 MiB and bailed at `warn_short_img_desc`. Every
real alpha blend bailed by one of those two paths. So the
whole blend path, `Surface::blit_alpha` included, goes live
against real servers for the first time here. That is where
the follow-up work is.

## Must fix

None.

## Should fix

- **RESOLVED on the contributor's branch, in both the docs
  and the docstring. Name the fifth touch condition in the
  docs.** This needs stating carefully, because the first
  reading of this PR got it backwards. `is_kept_for_later`
  is **not** narrower than the reference in any way that
  matters. `canvas_get_image_internal`'s very first
  statement (`canvas_base.c:1267-1278`) gates on exactly
  `CACHE_ME | CACHE_REPLACE_ME | image_has_palette_to_cache
  | GLZ_RGB | ZLIB_GLZ_RGB`, and the PR reproduces four of
  those five verbatim, with the constants checked
  (`IMAGE_FLAGS_CACHE_ME = 1<<0`, `CACHE_REPLACE_ME = 1<<2`
  against `spice.proto:395-399`). The one omission is
  `image_has_palette_to_cache`, which cannot arise in ryll:
  palette invalidation is an explicit no-op
  (`display.rs:1714-1719`), the pixmap arm rejects anything
  but `BIT32`/`RGBA`, `LzPalette` images are not decoded at
  all, and `bitmap_flags::PAL_CACHE_ME` has zero consumers
  repo-wide. So the docstring's claim is accurate as it
  stands; what it should add is the fifth condition and why
  it is absent, because a future reader comparing against
  `canvas_base.c:1267` will otherwise think the port is
  incomplete.

## Should consider

- **`blit_alpha` composites with straight alpha where pixman
  `OP_OVER` assumes premultiplied.** This is the most
  important item in the whole batch, and it is ours, not the
  contributor's. ryll computes
  `out = (s*a + d*(255-a) + 127)/255` with
  `a = (sa * overall + 127)/255`. spice-common composites
  with `PIXMAN_OP_OVER` against a source obtained with
  `want_original = TRUE`, so a 32-bit ARGB bitmap stays
  `PIXMAN_a8r8g8b8`, which by pixman convention is
  premultiplied -- `OP_OVER` then does **not** re-multiply
  the colour by `s_a`. The two agree exactly at `sa == 255`
  and `sa == 0` and diverge for every source pixel in
  between, where ryll darkens by a second factor of `sa`. A
  Windows guest's GDI `AlphaBlend` source is premultiplied by
  the `AC_SRC_ALPHA` contract, so spice's reading is very
  likely right and ours very likely wrong. It is not
  introduced here -- both the formula and
  `docs/spice-protocol.md`'s "Blending is straight
  (non-premultiplied) alpha" predate the PR, and it is tied
  to egui's `ColorImage::from_rgba_unmultiplied` -- but it
  is the first thing that will be visibly wrong on a real
  server now the path is live. Fixing it means premultiplying
  at decode or using `from_rgba_premultiplied` at render
  time, which reaches well beyond this PR. **File as its own
  issue.**
- **`blit_alpha` discards destination alpha and ignores
  `DEST_HAS_ALPHA`.** It reads only `dr/dg/db` and writes
  `pixels[dp + 3] = 255` unconditionally, matching spice's
  `!dest_has_alpha` case alone. Documented as acceptable
  because "the surface is always opaque", which is true of
  the primary surface but not self-evidently true of
  off-screen ones -- `blit` writes the source's alpha
  straight through, so a non-primary surface can carry
  non-255 alpha. #995 tightens the primary case and leaves
  the off-screen case as-is.
- **`blit_alpha` damages unconditionally.** Unlike `blit` and
  `blit_chroma`, which track a `wrote` flag, it always calls
  `damage.add` and sets `dirty` once the clip is non-empty,
  so a blend of a fully transparent image forces a redraw for
  no pixel change. And `if sp + 4 > pixels.len() { break; }`
  breaks only the inner loop, so a short buffer gives a
  silently partial blit with full damage. Neither is
  reachable today.
- **RESOLVED on the contributor's branch. `alpha_flags`
  should be `u8`** -- shared with #995, see
  [PLAN-pr995-followup.md](/components/ryll/plans/PLAN-pr995-followup/).
- **RESOLVED on the contributor's branch; it is now an
  `AlphaBlend` struct. `AlphaBlendOutcome` is now a
  one-variant enum** destructured by an irrefutable `let`. A
  plain struct would read better and let the derive go.
- **RESOLVED on the contributor's branch; the docstring now
  wraps at 73. One over-long doc comment** on
  `AlphaBlendOutcome`, about 88 columns against neighbours
  at 50-70, reads as an appended edit never rewrapped.
  Within the 120 limit, so CI will not catch it;
  `comment-proportion`'s "rewrite rather than append" is the
  closest rule. The same rewrite could note that the warning
  now fires only when `alpha != 0`.
- **`docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md`
  lines 638-639** are stale: "Zero is short-circuited to a
  skip" with line references this PR invalidates. That
  inventory is a dated sweep under a plan still in progress,
  so annotate rather than block.

Verified and needing nothing: the two
`matches!(composite, CompositeMode::AlphaBlend { alpha: 0 })`
guards cannot suppress another op's draw, because
`CompositeMode::AlphaBlend` is constructed at exactly one
site; `DRAW_COPY` passes `Overwrite` and `DRAW_TRANSPARENT`
passes `ChromaKey`. The empty-clip ordering is harmless --
ryll's side effects on an empty clip are a *superset* of the
reference's, never less. Suppressing the `alpha_flags != 0`
warning for an invisible blend is right, since the old
message ("painting with straight alpha") would be a lie when
nothing is painted, and `warn_once` fires on first *reach*,
so an invisible blend cannot burn the key and silence a later
real one.

## Test coverage gaps

The two changes this PR makes are well pinned: `SIZE` 23 -> 22
fails three separate tests if regressed, and the gate is
proven behaviourally for `CACHE_ME` (through a later
`FromCache` `DRAW_COPY` with real pixels), for GLZ (through a
cross-image reference) and for plain-uncached (through
`decode_total_count == 0`). The gaps are all in the path the
PR brings into real use.

- **RESOLVED on the contributor's branch by
  `a_visible_blend_is_drawn_with_its_alpha`. No visible
  blend ever goes through the handler.** The only
  `handle_message(DRAW_ALPHA_BLEND, ..)` calls are the new
  alpha-0 ones; the base tree had none besides a random-body
  property test. Nothing checks that `alpha > 0` emits
  `ImageReadyAlpha` with the right alpha, position, size and
  pixels, and the `AlphaBlend` arm of `build_image_event`
  plus source crop and clip under that composite mode are
  unexercised. A handler passing the wrong alpha, or
  emitting `ImageReady`, would pass the suite.
  `invisible_blend` only needs an alpha parameter to fix
  this. **Highest-value gap in this PR.**
- **`blit_alpha` never blends over a non-black
  destination.** Every existing test draws onto a fresh black
  surface or at full opacity, and the `zero` case returns
  early, so the `dst * inv_a` term is effectively untested --
  an implementation computing `src * a / 255` and ignoring
  the destination would pass. The sources are also pure red,
  so a G/B mix-up would pass. One half-alpha blit of a
  multi-channel colour over a non-black fill closes both.
- **Source stride under clipping** uses a uniform source, so
  `src_stride = clip_w * 4` in place of `width * 4` would
  pass. Needs distinct pixels.
- Removing `ZlibGlzRgb`, or the `CACHE_REPLACE_ME` bit, from
  `is_kept_for_later` fails no test. A `zlib_glz_image`
  helper already exists, so both are cheap. The
  `CACHE_REPLACE_ME` consequence would be a later
  `FromCacheLossless` drawing the stale lossy image with no
  warning.
- No test documents the deliberate choice *not* to touch a
  plain `FromCache` with no `CACHE_ME`.
- `SurfaceMirror` applying `ImageReadyAlpha` is checked only
  for the `Drawn` outcome with all-zero pixels, so dropping
  the `blit_alpha` call or swapping its arguments would pass.

Note on `make test-qemu`: worth one manual smoke run because
the path is new against real servers, but check the logs for
`draw_alpha_blend` before counting a clean run -- it is not
established that the test guest emits the op at all.

## Administration

### Tracking

- Original PR: https://github.com/shakenfist/ryll/pull/997
- Contributor: geiman (Matt Geiman)
- Reviewed under `MERGE-TEMPLATE.md` on 2026-12-31, teachy
  level **light**, range
  `b160e38faffd..9cce96b1c16f`.

### Context

- **Land this before #995.** Both carry the identical
  `flags8` fix and both rewrite the same
  `docs/spice-protocol.md` paragraph in incompatible
  directions: #995 *documents* the alpha-0 decode gap while
  #997 *closes* it, so if #995 lands second the merged doc
  asserts something false about the shipped code. Landing
  #997 first and dropping #995's version of that paragraph on
  rebase leaves the tree correct. Expect a textual conflict
  in `build_draw_alpha_blend_payload` either way, since #997
  inserts lines above it.
- The premultiplied-alpha question is ryll's own
  long-standing decision, not the contributor's to answer.
