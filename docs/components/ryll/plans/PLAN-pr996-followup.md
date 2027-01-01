# PR 996 follow-up: bottom-up GLZ references

## Situation

PR [#996](https://github.com/shakenfist/ryll/pull/996) fixed
cross-image GLZ references into bottom-up images. The GLZ
dictionary now holds the as-sent orientation while the drawn
buffer holds the display orientation, via a new
`decompress_glz_and_insert` entry point and a private
`flipped()` helper. It also did two things its title does not
mention: it caches GLZ images flagged `CACHE_ME` or
`CACHE_REPLACE_ME` in `image_cache`, and it stops
`INVALIDATE_LIST` and `INVAL_ALL_PIXMAPS` clearing the GLZ
dictionary.

The contributor revised the branch after the review and
before it merged. Two things this plan raised were settled on
their branch and are marked below: RESET no longer clears the
GLZ dictionary, and the unreproducible "368 of 400" figure was
replaced by 94 images from spice-server's own GLZ encoder with
a generator and a pinned recipe. The expected pixels in that
fixture were checked here by reimplementing the generator
independently and reproducing them byte for byte.

The headline fix was verified against the reference end to
end -- `canvas_utils.c:190-192` negates the stride for a
bottom-up image, `decode-glz.c:62-63` walks the pointer back
to the allocation base, and `decode-glz.c:166` indexes that
as-sent base flat -- so spice-gtk's window really does hold
as-sent while the surface it draws from is flipped by the
sign. The patch reproduces that with two buffers instead of
one buffer and a negative stride. The `INVAL_*` claim was
confirmed twice independently: `display_handle_inv_list` and
`display_handle_inv_pixmap_all` touch `c->images` alone, and
`glz_decoder_window_clear` has only three callers outside
new/destroy, all session-level.

Two things count in the PR's favour and should not be lost.
It removes a server-triggerable stall: the old
`glz_dictionary.remove(&id)` used **pixmap** ids against a
dictionary keyed by **GLZ header** ids, and `remove` does not
tombstone, so a cross-reference to a removed id missed
`was_evicted` and took the full `CROSS_REF_TIMEOUT_MS` wait
path -- 100 ms per image, awaited inline on the display
channel's own task, at a server's choosing. And the fix is a
small allocation win, not a cost: bottom-up previously
allocated a flip buffer in the decoder *and* a clone in
`display.rs`; now it allocates one.

## Must fix

None.

## Should fix

All four of these are ours, and all are documentation that
this PR makes wrong or leaves incomplete. An operator sizing
a host from our docs would now be wrong.

- **`ryll/src/config.rs:376-397` -- the two caps now add
  up.** These doc comments are also the `--help` text.
  Neither is false, but neither says that a GLZ image flagged
  for caching is now held in *both* stores as two separate
  copies, so a GLZ workload from a guest that asks for
  caching can fill `--glz-dictionary-cap-mib` and
  `--image-cache-cap-mib` at once (512 MiB of pixels by
  default), where before it filled one.
- **`docs/troubleshooting.md`, "Schema change: caches
  reported separately" -- this PR makes it wrong.** It tells
  the reader to compare with an older report by adding
  `image_cache_bytes + glz_dictionary_bytes`. That now counts
  a flagged GLZ image twice, so the sum is an upper bound on
  the older figure, not an equivalent, and "roughly an order
  of magnitude smaller" need not hold for such a workload.
- **`docs/troubleshooting.md`, "Display image cache
  pressure"** needs the same "budget for the sum" sentence,
  and the `image_cache_bytes` material needs a line saying it
  includes GLZ images flagged for caching, which
  `glz_dictionary_bytes` counts too.
- **Two places say the dictionary holds only `CACHE_ME`
  images.** `docs/configuration.md:54` and the opening of
  "Glz dictionary pressure" in `docs/troubleshooting.md`.
  Both were already wrong before this PR -- every decoded
  GLZ image goes in, flagged or not -- but it matters now,
  because the flag is what decides the second copy.

One correction to how this was first framed, so nobody
repeats it: the two caps were always separate, additive
stores. What is new is the *second copy* of a flagged image,
not the arithmetic. Unflagged GLZ images still go only to the
dictionary, and per `docs/spice-protocol.md` the Linux KMS
qxl driver never asks for caching, so those guests see no
change at all. The "about 2x cap" figure in
`byte_bounded_lru.rs` is also the worst case for streams of
tiny images, not typical RSS.

## Should consider

- **RESOLVED on the contributor's branch, and confirmed
  here: spice-server never sends `DISPLAY_RESET` at all. The
  `RESET` divergence, which this PR newly blesses as
  deliberate.** ryll clears both stores on display `RESET`;
  spice-gtk's `display_handle_reset` clears the primary
  surface and the palette cache and nothing else, and clears
  the GLZ window only at `spice_session_connect`,
  `spice_session_open_fd` and `cache_clear_all` (migration).
  The PR writes ryll's behaviour into
  `docs/spice-protocol.md` as a position without arguing it,
  and the PR's own reasoning tells against it: the
  dictionary is a `SharedGlzDictionary` created once per
  connection and cloned into every display channel, so a
  RESET on channel 0 wipes entries channel 1 may still
  reference -- exactly the cross-channel damage this PR
  removes for `INVAL_*`, for the same reason. `clear()` does
  not tombstone either, so a reference into a wiped id burns
  the 100 ms budget rather than failing fast. Worth raising
  with the contributor rather than changing unilaterally. We
  could not settle which server events emit `DISPLAY_RESET`
  because `/srv/src-reference/spice/spice-server/` is empty.
- **`GlzDictionary::remove` is now orphaned.** Its only
  non-test caller was the `INVALIDATE_LIST` arm this PR
  deletes; the remaining callers are two `#[cfg(test)]` sites
  in `glz.rs`. It is a `pub` method on a published library
  type, so no dead-code lint fires. Either drop it with those
  tests or say in its doc that ryll has no caller -- a public
  API whose only reason to exist was just deleted is how a
  future reader reintroduces the bug this PR fixes.
  `was_evicted`'s doc still names `remove` as a live concept.
- **The window policy is split across crates.** `insert` and
  the waiter notification now happen inside the compression
  crate's decoder, while `evict_older_than` stays in
  `display.rs`, documented as the caller's job. A caller that
  uses the new entry point and forgets the eviction grows
  silently to the byte cap. The decoder already parses
  `win_head_dist`, so folding the eviction in would make the
  entry point whole.
- **RESOLVED on the contributor's branch by a real encoder
  corpus. The "368 of 400 images" measurement is
  unverifiable from the tree.** No fixture, corpus or
  `tools/` script produces it, and `tests/fixtures` holds
  only `lz4` and `swatches.jpg`. The number is not
  self-contradictory -- a bottom-up image with no inbound
  reference draws identically before and after, so "368
  wrong" must mean 368 resolved at least one reference into
  a bottom-up source, and 368 > 284 is explained by top-down
  images referencing bottom-up ones -- so it is plausible
  and unfalsified. But it will sit in `git log` forever. Ask
  for either the rig or a commit message that says where it
  was measured and that it does not reproduce from the
  repository.
- **`decompress_glz_and_insert` leaves a `pub` footgun.** The
  "never insert `decompress_glz`'s pixels" rule is documented
  in four places and the repetition is proportionate -- the
  mistake is invisible from the types, both being `Vec<u8>`,
  which is exactly the case `comment-proportion`'s lesson
  exception covers -- but nothing in the type system prevents
  a third caller pairing them wrongly.
- **`flipped()` would truncate, not panic, if its invariant
  weakened.** `chunks_exact(row_bytes)` panics at
  `row_bytes == 0`, which `new_glz`'s `rgba_len` makes
  unreachable, but the worse failure mode is that
  `chunks_exact` silently drops a partial row rather than
  panicking. The old indexed copy panicked loudly. A
  `debug_assert_eq!(pixels.len() % row_bytes, 0)` or looping
  on `height` would make the dependency explicit.
- **`shakenfist-spice-compression/README.md:34`** still lists
  only `decompress_glz`, `decompress_lz` and
  `decompress_spice_lz4` as returning a `DecompressedImage`;
  `src/lib.rs:43` was updated and the README's parallel
  sentence was not. The README's usage example *was* updated.
- **`docs/rendering-pipeline.md`** has one unwrapped line
  inconsistent with the rest of the file. Cosmetic; no
  markdown line-length hook exists.

Inherited and out of scope, recorded so a later reader does
not mistake them for new: ryll's `image_cache` is
per-DisplayChannel where spice-gtk's is session-wide, so a
server that caches on display 0 and reads on display 1 misses
(this PR strictly improves matters, since before a `FromCache`
for a GLZ image painted nothing on any channel);
`CACHE_REPLACE_ME` is folded into the same mask as `CACHE_ME`
where spice-gtk routes it to `replace_lossy` with an explicit
refusal for a lossy descriptor; a cap-refused insert clears
its own tombstone, so an image larger than the whole cap is
left neither stored nor tombstoned and a later cross-reference
pays the full 100 ms; and `win_head_dist == 0` disables window
eviction entirely, which is bounded by the byte cap but is now
the only routine shrink path.

## Test coverage gaps

Coverage of the changed behaviour is good. The fixtures were
hand-checked against the real parser field by field and they
are faithful, the compression tests assert the *same* result
for both orientations of the first image (which is the whole
point, and what fails on base), and the renderer test goes
through `DRAW_COPY` with no new API so it would fail on base
too. `CACHE_ME` landing in both stores is pinned with the
descriptor id deliberately different from the header id, and
both `INVAL_*` messages leaving the dictionary alone are
pinned.

- **`win_head_dist` eviction in the display channel is
  untested, and it is now the only routine way an image
  leaves the dictionary.** The insert also moved out of the
  block just above the `evict_older_than` call and into the
  decoder, so deleting or off-by-one-ing that block would
  likely go unnoticed. Only `GlzDictionary::evict_older_than`
  itself is unit-tested. This is the gap worth closing first.
- **NO LONGER APPLIES -- the contributor made `RESET` leave
  the dictionary alone, and pinned that instead. `RESET`
  clearing both stores is unpinned**, though the PR's docs
  now state it as a contract.
- **A truncated stream is still inserted.** The decode loop
  breaks when data runs out and returns `Ok` with zero-filled
  pixels, replacing any good entry under that id; the same
  applies to unresolved cross-references.
  `an_image_that_fails_to_decode_leaves_the_dictionary_alone`
  covers the `Err` path only, so it does **not** establish
  that a malformed image cannot poison the dictionary. No
  test states either behaviour.
- The new function's documented "larger than the cap is
  returned but not inserted" is not tested through it, and
  waking a cross-channel waiter through
  `decompress_glz_and_insert` is not tested (its `insert`'s
  wake path is).
- The hand-built fixtures cannot catch disagreement between
  ryll's decoder and the real encoder -- long lengths, long
  offsets, or distances combined with bottom-up -- because
  they are written to the decoder's own reading of the
  format. A few real encoder outputs with expected pixels
  would close both this and the "368 of 400" item above.

## Administration

### Tracking

- Original PR: https://github.com/shakenfist/ryll/pull/996
- Contributor: geiman (Matt Geiman)
- Reviewed under `MERGE-TEMPLATE.md` on 2026-12-31, teachy
  level **light**, range
  `b160e38faffd..3f9e0e63518f`.

### Context

- This is the batch's riskiest change: it alters the GLZ
  dictionary's lifecycle. The premise it rests on was
  confirmed against spice-gtk rather than taken from the
  commit message.
- Related: [PLAN-pr739-followup.md](/components/ryll/plans/PLAN-pr739-followup/)
  covers the GLZ cross-image reference sharing this builds
  on, and `OPEN-QUESTIONS.md` Q6 is the band-corruption
  entry this PR rewrites.
