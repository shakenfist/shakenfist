# PR 998 follow-up: clipped COPY_BITS

## Situation

PR [#998](https://github.com/shakenfist/ryll/pull/998) made a
clipped `COPY_BITS` read every clip rectangle before writing
any, replacing the private `copy_subrect` with
`copy_subrects` and snapshotting the box around the
rectangles. It added a model-based unit test, a `proptest!`
block and a gap test.

The contributor revised the branch after the review and
before it merged. **The one Must fix in this plan was fixed on
their branch** and is marked below: the scratch is now the
packed sum of the rectangles copied rather than their bounding
box. Verified here -- `union` cuts at every distinct top and
bottom edge and merges spans per band, so `event_clip`'s
rectangles are disjoint by construction, and `copy_bits`
clamps them into the final dest, so the scratch is both
exactly bytes-copied and still bounded by the surface.

The fix is correct and load-bearing: in the base code each
clip rect was snapshotted and written in turn, so rect B's
*source* could be rect A's *destination*, and A's write was
read back by B. That is reachable through production code,
not just the public API -- `handle_copy_bits` -> `event_clip`
-> `clip_area` -> `union` emits disjoint banded rects, and a
differential sweep found base disagreeing with an independent
oracle in 378 of 47,740 `clip_area`-shaped cases (0.8%), the
realistic shape being two vertically separated thin bands with
a scroll distance exceeding the gap. The reference agrees this
is the hazard: `sw_canvas.c`'s `copy_region` exists in four
direction cases precisely for it. ryll's read-before-write is
order-independent and therefore strictly stronger than
upstream's ordering, which depends on pixman returning rects
in band order.

The index arithmetic was proved sound two independent ways --
a hand proof of every bound and a 400k-case fuzz of a faithful
port -- with no memory-safety defect, and the new code matched
the oracle in 147,740 of 147,740 differential cases.

## Must fix

**Routed to the contributor as a teach item (light teachy),
and fixed by them before the merge. Nothing here is
outstanding; it is kept for the record of what was asked and
why.**

- **RESOLVED on the contributor's branch. Size the scratch
  by the rectangles copied, not by their bounding box.**
  `copy_subrects` reduces the rects to one box and allocates
  `row_bytes * (b - t)`. The comment's claim that this is
  "bounded by the surface however many rects there are" is
  true, and that is the problem: the old bound was the
  individual clip rect, a console line; the new bound is the
  surface. The ratio of bytes allocated and read to bytes
  copied is unbounded. Two far-apart 1x1 clip rects on a
  1920x1080 surface -- an ~80-byte message, fully reachable
  through `clip_area`, which clamps each wire rect to the
  dest bbox and bands them -- allocate and read 8.29 MB to
  copy 8 bytes, about 10^5x. At a modest 1000 msg/s that is
  ~16 GB/s of memory traffic. Worst case, an 8192x8192
  surface gives a 256 MiB transient on top of the surface's
  own 256 MiB, and a failed Rust allocation aborts rather
  than unwinding, so on a memory-tight host it is a crash
  rather than a degraded frame.

  The fix keeps the PR's design: snapshot *per rect*, reading
  all of them before writing any, into one backing `Vec` with
  per-rect offsets. Total scratch then equals the area
  actually copied. Two things make this a safe ask. It was
  verified semantically identical -- reads are side-effect
  free, the snapshot precedes all writes so every value
  written is the pre-draw value either way, and the superset
  read can never leave the surface because the bbox is a
  subset of the step-2-clipped destination; empirically the
  per-rect variant was byte-identical to the bbox variant in
  all 147,740 cases. And the PR's own tests are
  mechanism-agnostic: all three pass unchanged against the
  per-rect variant in simulation, because they go through the
  public `copy_bits` and assert the read-before-write
  *property*. That is a point in the contributor's favour.

  Not asked for: the reference's zero-allocation
  direction-aware in-place copy.
  `docs/spice-protocol.md` already records the deliberate
  choice not to do that, and this PR makes that rationale
  *better* supported, not worse.

## Should fix

- **RESOLVED on the contributor's branch.
  `docs/spice-protocol.md`'s scratch sentence.** "The
  scratch is bounded by the wire rectangle, typically a
  console line" is still literally true but no longer means
  what a reader takes it to mean. If the bound is tightened
  as above the sentence becomes accurate again and needs no
  change; if the bounding box stays, the doc must say so and
  own the cost. The `copy_subrects` doc comment would need
  the same treatment.

## Should consider

- **NO LONGER APPLIES -- the `reduce` is gone with the
  bounding box. `else { return; }` on the `reduce` should be
  `expect(...)`.** It is unreachable -- `copy_bits` already
  returns on `rects.is_empty()` and the doc comment says the
  rects are not empty -- and STYLEGUIDE.md's unwrap policy
  says a provably infallible case takes `expect("why this
  cannot fail")` so the invariant is documented. A silent
  `return` on an impossible branch is the one shape that
  hides a future regression.
- **`#[allow(clippy::too_many_arguments)]` on `copy_subrects`
  suppresses nothing.** It looks carried over from
  `copy_subrect`; the new signature has six inputs counting
  `&mut self` against clippy's default threshold of seven,
  which `clippy.toml` does not override. The one on
  `copy_bits` is still needed.
- **RESOLVED on the contributor's branch; the docstring now
  states the disjointness precondition. `copy_subrects`'s
  contract is under-stated.** The comment says only that the
  rects are not empty. Its slice indexing is in range only
  because each rect is within the bounds-clipped destination
  and the bbox's source is on-surface -- invariants
  established some 250 lines away in `copy_bits` steps 1 and
  2. A future caller violating them panics (safe, not UB),
  but the helper should say what it requires.
- **Proptest import style.** The new block uses
  fully-qualified `proptest::proptest!`,
  `proptest::collection::vec` and `proptest::prop_assert*`,
  where every other property test in the workspace does
  `use proptest::prelude::*`. Consistency only; no document
  requires it. The missing `#![proptest_config(...)]` is
  *not* a breach -- `properties.rs` caps cases at 64 because
  each binds a socket pair, which does not apply to a pure
  in-memory test, and the default 256 is ample here (the
  chance of missing the old bug is about 0.02%).
- **The spice-html5 attribution is stale, and predates this
  PR.** "which is what spice-html5's
  `getImageData`/`putImageData` does" -- upstream commit
  `4be0ef1` (2026-08-23) replaced that with a clipped
  `drawImage` from the canvas onto itself. That still
  snapshots the source first, so the behavioural comparison
  holds and only the API names are wrong. Ours to fix.
- **`docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md:623`**
  describes current behaviour in terms of `copy_subrect` and
  cites line numbers this patch shifts. The mention in
  `PLAN-rdp-frontend-phase-01-renderer-prep.md:393` reads as
  a historical record and should be left.
- Positive, worth not losing: `stride` changed from
  `(self.width * 4) as usize` to `self.width as usize * 4`,
  removing a theoretical u32 overflow path.

Inherited and out of scope: `canvas_copy_bits` skips the
whole op when source equals destination
(`if (dx != 0 || dy != 0)`), where ryll performs an identity
copy and marks damage, so a no-op `COPY_BITS` costs a
spurious damage rect and possibly a frame. Never wrong
pixels.

## Test coverage gaps

The tests are good and they prove the fix. Run against base,
the hand test fails in 4 of its 8 permutations -- each
geometry is wrong under exactly one of the two rect
orderings, which is why iterating both orders is what catches
the bug rather than passing by luck -- and the proptest
exposes the old bug in about 3.3% of generated cases. The gap
test passes on base, so it is not an aliasing guard; it is
the guard for the *new* risk, that the bbox snapshot reads
the gap but must not write it, which is the right test to
have added.

- **The proptest's damage assertion is weak.**
  `!changed || !damage.rects().is_empty()` asserts that
  damage exists *somewhere*, not that it covers the change.
  Damage is in fact exact here -- writes happen only inside
  `rects`, `add` is called for each, and `Damage::add` only
  unions or falls back to `bounding_box()`, so
  under-reporting is impossible -- so the assertion hides no
  present defect. It would not catch a regression that
  dropped damage for some rects while still emitting one. It
  should assert that every changed pixel lies inside some
  damage rect, and that damage stays within the destination.
  Do *not* assert damage equals the union of the clipped
  rects: `DamageRegion` can merge overlapping rects into a
  box covering extra pixels. The existing
  `copy_bits_damages_each_clipped_destination_rect` already
  checks exact damage for disjoint rects, which limits how
  much this matters.
- **No test guards the scratch size bound** that the doc
  comment claims. A per-rect version with overlapping rects
  would lose that bound and the tests would not notice --
  relevant directly to the teach item above.
- **The dirty flag is not tested for `copy_bits`.** The PR
  rewrote that logic, replacing the `wrote` flag with an
  early return on empty `rects`. Nothing asserts that a clip
  missing the destination entirely leaves the surface neither
  dirty nor damaged, or that a real copy sets dirty. The
  proptest reaches the miss case often and checks neither;
  one line after the damage checks would do it.

## Administration

### Tracking

- Original PR: https://github.com/shakenfist/ryll/pull/998
- Contributor: geiman (Matt Geiman)
- Reviewed under `MERGE-TEMPLATE.md` on 2026-12-31, teachy
  level **light**, range
  `b160e38faffd..bb5c4218559b`.
- The scratch-bound item is the one blocking-class finding in
  the #995-#999 batch, routed to the contributor rather than
  fixed by us, on the operator's call.

### Context

- `copy_subrect` -> `copy_subrects` is a private rename; the
  only callers of the old one were the two sites inside
  `copy_bits` that the patch rewrites. `copy_bits`'s external
  caller, `surface_mirror.rs:331`, keeps its signature.
