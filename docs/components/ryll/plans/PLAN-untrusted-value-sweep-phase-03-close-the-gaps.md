# Phase 3: Close the gaps

Master plan: [PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/).
Previous phase: [PLAN-untrusted-value-sweep-phase-02-inventory.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-02-inventory/).

## Planning effort

**High.** Phase 2 handed this phase a worklist, so the *what* is
settled and the phase could have been planned at medium. The *how*
is not settled, and three of the seven rows turned out to want a
different fix from the one the worklist proposed — in one case
because the proposed fix cannot be made sound. Those are design
calls with a convention attached, which is what high effort is
for.

**Review effort: medium.** The master plan asks for no particular
review effort here. Four of the six code commits are the phase 1
shape and read quickly. What wants attention is decisions 2, 4, 6
and 7: two of them depart from the convention phase 1 established
or from the worklist's own proposal, and one restructures a
channel task.

## Scope

In:

* The seven actionable `open` rows from phase 2's *Worklist for
  phase 3*, in its four groups, one commit per group plus one for
  the split-out usbredir counter gap.
* The migration of the surviving bounds into
  `docs/spice-protocol.md`'s *Values a server chooses* section,
  per decision 1 of the phase 2 plan, and the counters into
  `docs/channel-diagnostics-audit.md` and
  `docs/troubleshooting.md`.
* One stated exception to `STYLEGUIDE.md`'s "refuse, do not
  clamp" rule, with its reasoning (decision 7).
* A mutation check over every new predicate, bound and refusal
  path, in the shape phase 1's step 1d used.
* The close-out of phase 2 (the first commit; see *Execution* in
  the master plan and the `plan-phase-landing` shared block).

Out:

* **The five held rows.** Four are gateway rows that phase 4
  owns and whose exploitation detail is deliberately not written
  into this plan; the fifth is the guest clipboard, held by the
  master plan's open question 4. Phase 2's *Held rows* section is
  the authority. A sub-agent that finds one of these alarming
  does not fix it here.
* **The regression guard.** Phase 5 owns it. This phase leaves
  unit and refusal tests beside each fix, which is not the same
  thing as a handler-level property target.
* **Issue #692.** Phase 4's.
* **The `format`/`MODE` audio-correctness question**, the two
  deprecated character ranges, and `NOTIFY` log volume. All three
  are in the master plan's *Future work* and stay there.
* **The incidental gaps phase 2 found** that are not boundary
  bugs: `STREAM_CLIP` parsed and discarded, `STREAM_CREATE` and
  `STREAM_DATA_SIZED` fields parsed and never read,
  `CURSOR_INIT`'s trail fields. They are already in the master
  plan's *Future work* as issue candidates and this phase does
  not touch them. The one exception is the usbredir LZ4 counter,
  which the worklist explicitly folds into group 1 row 3 and
  which decision 8 splits into its own commit.
* **Any control-socket protocol version bump.** See decision 2.

## What the survey found

No code has changed since the inventory was measured:
`git diff cc7c7f6 develop` touches `Cargo.lock` (a `sha2` patch
bump), `renovate.json` and the three plan files phase 2 wrote.
Every `file:line` in phase 2's worklist therefore still resolves,
and all seven rows were re-read at their cited lines and all seven
hold. That is the headline: **the inventory is accurate and the
bugs are all still there.**

What the survey changed is the *shape* of three fixes and the cost
of one convention. Six findings, each with its citation.

1. **`display.rs` in the worklist means
   `shakenfist-spice-renderer/src/channels/display.rs`, not
   `shakenfist-spice-renderer/src/display/mod.rs`.** Both exist.
   The line numbers the worklist gives (`:240-250` for the clamp,
   `:2231-2241` for the arm, `:1792` for
   `streams_rejected_total`) are the `channels/` file's, and they
   are right there. Corrected in the master plan's phase 3
   section by the planning commit; no step needs to redo it.

2. **The `BULK_PACKET` predicate cannot live on the wire type.**
   The worklist proposes `BulkPacket::fits_transfer(remaining)` on
   `shakenfist-spice-usbredir/src/messages.rs`. The type there is
   `BulkPacketHeader` (`messages.rs:502`), reached as the
   `UsbredirPayload::BulkPacket { header, data }` variant
   (`parser.rs:123`), and it carries only the packet's own length.
   `remaining` is mass-storage state — it is set from the CBW's
   `transfer_blocks` at `usb/virtual_msc.rs:635-641` and lives in
   `BotState::DataOut`, which the usbredir crate knows nothing
   about. A predicate taking `remaining` as an argument would
   compile and would be in the wrong crate for the wrong reason.
   Decision 5 puts the check where the state is. This also makes
   the worklist's note about repeating `STYLEGUIDE.md`'s
   no-dependency exception moot: there is no protocol-crate
   predicate to except.

3. **A dictionary membership test cannot be made sound, and a
   per-image wait budget can.** The worklist asks for "a
   membership test that fails a reference to an id the dictionary
   has never held". `GlzDictionary` tracks what it holds
   (`images`) and what it evicted (`evicted_ids`, used by
   `was_evicted` at `glz.rs:161-166`), and the gap the inventory
   found is real: a never-inserted id falls through the
   `was_evicted` fast path at `glz.rs:488-506` into the waiting
   arm at `:508-545`. But "never held" is not knowable. The whole
   reason that wait exists is that another display channel may
   insert the image a moment later, and the ids are
   server-chosen `u64`; distinguishing "not yet" from "never"
   needs an unbounded record of every id ever seen. Decision 4
   achieves phase 5's property 1 exactly, in O(1), without it.

4. **Three of the five proposed counters land in a snapshot no
   control-socket verb serves.** `StatsResult`
   (`control/protocol.rs:356-363`) has exactly two members,
   `display` and `playback`. There is no `main`, `usbredir` or
   `webdav` object, so `channel_lists_refused`,
   `bulk_writes_refused` and the webdav counter would be visible
   only in the bug report, where `ChannelSnapshots` serialises
   every channel. `DisplayStats` (`control/protocol.rs:438-466`)
   is a curated subset of `DisplaySnapshot`, not a mirror, so the
   two display counters would not appear there either without
   being added by hand. Phase 1's `starts_refused` reached the
   control socket because `playback` was already in `stats` and a
   field there cost a `#[serde(default)]` and a version note.
   That was cheap and is not general. Decision 2 settles it.

5. **The `tracing-log` bridge really is installed, and the filter
   really does admit every target.** Both halves of group 4 rest
   on this and neither was checkable from the inventory's
   citations alone. `tracing-subscriber 0.3.23` carries
   `tracing-log 0.2.0` (both in `Cargo.lock`) and `ryll`'s
   `Cargo.toml:115` does not set `default-features = false`, so
   `SubscriberInitExt::init` — called at `ryll/src/main.rs:227`
   and `:231` — installs `LogTracer`. `dav-server 0.12.0` depends
   on `log` (`Cargo.lock`). The filter is
   `EnvFilter::new(directive)` at `ryll/src/main.rs:199`, and
   `log_directive` (`:1236-1258`) hands it a bare `"debug"` under
   `--verbose`. One practical note the inventory could not give:
   the target the filter matches is `dav_server`, with an
   underscore, because it is derived from the module path.

6. **A counter is cheap, and a `file:line` in the docs is
   forbidden.** Every `*Snapshot` derives `Default`
   (`snapshots.rs:150`, `:497`, `:888`, `:951`) and the four
   literal construction sites are tests plus
   `ryll/src/streaming_state.rs:295`, so a new field breaks
   nothing. The documentation side is the cost, and the
   `docs-line-references` pre-commit hook excludes `plans/` only
   — so this plan may cite lines freely and step 3g's edits to
   `docs/spice-protocol.md`, `STYLEGUIDE.md`,
   `docs/troubleshooting.md` and
   `docs/channel-diagnostics-audit.md` may not cite a single one.

Nothing else in the master plan's phase 3 section or in phase 2's
worklist was found wrong.

## Decisions

1. **Six code commits, not four.** The master plan's four groups
   stand as the grouping, but group 1 becomes three commits — one
   per row — because its three rows touch three unrelated
   subsystems (main channel and session link planning, the
   display channel's report cadence, the virtual mass-storage
   device) and share nothing but a shape. A commit that changes
   all three is not self-contained in any useful sense. Groups 2,
   3 and 4 are one commit each. The usbredir counter gap is its
   own commit (decision 8). Docs and the mutation check follow.

2. **Refusal counters go to the bug-report snapshot only. No
   control-socket version bump in this phase.** All five new
   counters land as `*Snapshot` fields and nothing is added to
   `StatsResult`, `DisplayStats` or `PROTOCOL_VERSION`, which
   stays at `1.7`. Three of the five have no `stats` object to go
   in; adding `main`, `usbredir` and `webdav` objects is a larger
   protocol change than this phase should carry, and adding only
   the two display ones would leave the surface inconsistent for
   no gain. The reader of a refusal counter is a human triaging a
   bug report, and `ChannelSnapshots` already puts every channel
   in there. If phase 5's guard needs to observe a refusal over
   the control socket, it bumps once for all of them, which is
   cheaper than bumping twice. Phase 3 writes this reasoning into
   the phase 5 hand-off rather than leaving it implicit.

3. **`CHANNELS_LIST` is bounded at 64 entries, and the link plan
   caps per type rather than de-duplicating.** `check_count`
   (`messages/main.rs:91`) already bounds the entry count to half
   the body length, which for a 64 KiB message is about 32,000
   channels — each of which `plan_channel_links`
   (`session.rs:1280-1316`) turns into a TCP connection, a task
   and an image-cache budget for `Display`, `Cursor` and
   `Playback`, because only `Inputs`, `Usbredir` and `Webdav` go
   through `seen_single`. So `ChannelsList::linkable` bounds the
   list at `MAX_CHANNEL_ENTRIES = 64`, which is roughly an order
   of magnitude above anything spice-server sends (one `Main`,
   one `Display` and one `Cursor` per head, one each of the
   rest), and the link plan gains a per-type cap: `Playback`
   joins `seen_single`, because more than one playback channel is
   meaningless, and `Display` and `Cursor` are capped at
   `MAX_HEADS = 16` each. Not de-duplication: a guest with four
   monitors legitimately offers four `Display` entries with
   distinct ids, so dropping repeats would break a real
   configuration. There is no existing monitor cap in the tree to
   reuse — `MAX_SURFACE_ID` is 1024 and is a different quantity —
   so `MAX_HEADS` is new and belongs beside the link planner it
   governs.

4. **The GLZ fix is a per-image wait budget, not a membership
   test.** One deadline is created when an image's decode first
   hits an unsatisfied cross-reference and is shared by every
   later reference in that same image. Once it expires, each
   remaining unsatisfied reference takes the immediate-miss path
   the `was_evicted` arm already uses
   (`skip_unsatisfied_reference`, `glz.rs:506`) without waiting.
   This is phase 5's property 1 word for word — "no sequence of
   messages makes one image's decode hold its display channel's
   task for longer than a single cross-reference timeout,
   whatever ids its GLZ stream references" — it is O(1) in
   bookkeeping.

   **Correction, from step 3d.** This decision also claimed the
   budget covers `image_dist == 0`, where `source_id ==
   image_id` would make an image wait the full timeout for
   itself. That is wrong: the decoder tests `image_dist == 0`
   before the cross-image arm and routes a zero distance to the
   same-image back-reference branch (`glz.rs:480`), so
   `source_id == image_id` is unreachable and no image ever
   waits for itself. The claim came from reading the
   `wrapping_sub` that computes `source_id` without checking
   for a guard ahead of it -- the kind of thing the survey step
   exists to catch and did not. Nothing about the budget
   depended on it, so the fix is unaffected, and step 3d pinned
   the real behaviour in a test rather than dropping the case.

   The counter counts references abandoned without
   waiting, which is not a refusal, so it is named for what it
   does: `glz_dictionary_cross_refs_abandoned`, beside
   `glz_dictionary_evictions_total` (`snapshots.rs:336`), fed by
   an accessor on `GlzDictionary` in the shape of
   `evictions_total` (`glz.rs:211`).

5. **The `BULK_PACKET` overshoot is refused, not truncated, and
   the check lives in `virtual_msc.rs`.** `handle_data_out`
   (`virtual_msc.rs:456-470`) accumulates into `write_buf` and,
   once `received >= remaining`, writes the whole buffer; the
   check becomes "`received > remaining` is a protocol error",
   and on that path nothing is written, `write_buf` is cleared,
   and the CSW reports `CSW_STATUS_FAILED`
   (`virtual_msc.rs:37`) with `SENSE_ILLEGAL_REQUEST` and a
   residue of `remaining`. Refusing rather than writing
   `write_buf[..remaining]` follows `STYLEGUIDE.md`'s "Server-
   chosen values" rule and is the honest answer: a truncating
   write reports success for a transfer that was malformed, and
   the guest never learns. Per finding 2 there is no
   protocol-crate predicate; the brief says so explicitly so a
   sub-agent does not go looking for one. Counter:
   `bulk_writes_refused` in `UsbredirSnapshot`.

6. **webdav gets a per-client writer task, not a timeout.** The
   cycle is: the channel task awaits
   `write_half.write_all(&frame.data)` at
   `channels/webdav.rs:434` into a 65536-byte duplex
   (`:471`), while being the only drainer of the 256-slot
   `response_tx` (`:130`, drained at `:262`) that the client's
   own server task is trying to fill. A timeout breaks the
   deadlock after the fact and loses bytes from the middle of an
   HTTP stream; moving the write off the channel task breaks the
   cycle. So each client gains an outbound `mpsc` queue and a
   task that owns the duplex write half, and the channel task
   `try_send`s. A full queue is treated exactly as the existing
   code treats a write error (`:435-443`): the client is removed
   and its tasks aborted, so the guest sees EOF and reconnects,
   rather than receiving a stream with a hole in it. The counter
   is therefore named for what happens —
   `mux_clients_dropped_backpressure` in `WebdavSnapshot` — not
   `mux_writes_timed_out`, because nothing times out.

7. **`STREAM_ACTIVATE_REPORT` is clamped, not refused, and that
   exception is written into `STYLEGUIDE.md`.** This is the one
   place phase 3 departs from the convention phase 1 established.
   The bug is real and is as the inventory describes: the clamp
   at `channels/display.rs:240-248` substitutes
   `STREAM_REPORT_DEFAULT_WINDOW_SIZE` (5) only for a window of
   *zero*, so a window of **1** passes, and
   `stream_report_should_send`'s `num_frames >= max_window_size`
   (`:226`) is then always true because `report_num_frames` is
   already at least 1 — one `STREAM_REPORT` marshal, socket flush
   and snapshot publish per inbound `STREAM_DATA`, which is the
   exact behaviour the constant's own comment at `:135-141` says
   it exists to prevent. The fix is a named floor,
   `STREAM_REPORT_MIN_WINDOW_SIZE = 5`, applied with
   `max_window_size.max(..)` so zero and one and anything below
   the floor all land on it. Refusing the message instead would
   leave the stream reporting nothing at all, and a server that
   gets no `STREAM_REPORT`s cannot adapt its bitrate — a
   correctness regression for every honest server, bought to
   punish a malformed one. What makes clamping acceptable here,
   and what the `STYLEGUIDE.md` exception has to say, is that the
   clamped value configures *ryll's own* reporting cadence rather
   than describing a stream: there is no state set up for
   something the server never sent, and the clamp already warns
   (`:2233-2239`). The counter records it as what it is:
   `activate_reports_clamped`, not `..._refused`.

8. **The usbredir LZ4 counter gap is its own commit.** The
   worklist folds it into group 1 row 3 as "the natural place".
   It is a different bug in a different file — the 64 MiB cap at
   `channels/usbredir.rs:388-395` exists and works, it simply
   increments nothing, where webdav's equivalent at `:581-592`
   feeds `decompressed_size_limit_exceeded_count` — and bundling
   a diagnostic gap into a correctness fix makes the correctness
   fix harder to read and to revert. Same `UsbredirSnapshot`,
   adjacent commit. Counter name mirrors webdav's:
   `decompressed_size_limit_exceeded_count`.

9. **`--verbose` stops meaning `debug` for dependencies.**
   `log_directive` (`ryll/src/main.rs:1236`) builds `"debug"` for
   `--verbose`, which the `tracing-log` bridge then applies to
   `dav_server` and everything else ryll did not write. The fix
   scopes it to ryll's own targets from a `const` list of the
   workspace crates, beside `RUST_LOG_BASE_LEVEL`. This is the
   general fix rather than blacklisting `dav_server`: the next
   dependency that logs a guest-supplied string gets no new
   finding. `RUST_LOG=debug` still turns on everything, and that
   stays — it is an operator asking explicitly, and step 3g
   documents that asking for it admits guest-chosen text from
   crates ryll does not own into the log. The assertion is a unit
   test over `log_directive`, because per phase 2 there is no
   refusal to count here and inventing a counter would be
   dishonest.

10. **Phase 2's counter names are superseded where they describe
    something that does not happen.** `cross_refs_refused` →
    `glz_dictionary_cross_refs_abandoned`,
    `mux_writes_timed_out` → `mux_clients_dropped_backpressure`,
    `activate_reports_refused` → `activate_reports_clamped`.
    `channel_lists_refused` and `bulk_writes_refused` keep the
    worklist's names because those two really do refuse a
    message. A counter whose name claims a refusal that did not
    occur is worse than no counter: it is read in a bug report by
    someone deciding whether a server is adversarial.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | **`CHANNELS_LIST` fan-out.** Add `MAX_CHANNEL_ENTRIES: usize = 64` and `ChannelsList::linkable(&self) -> bool` to `shakenfist-spice-protocol/src/messages/main.rs`, beside the `check_count` parse bound at `:91`; model the predicate and its doc comment on `PlaybackStart::playable` in `shakenfist-spice-protocol/src/messages/playback.rs:72-75`. Refuse in the `main_server::CHANNELS_LIST` arm at `shakenfist-spice-renderer/src/channels/main_channel.rs:1139-1173` — **before** the `channels_avail_signal.take()` send at `:1167` and the `ChannelEvent::ChannelsAvailable` emit at `:1171`, because both hand the list onward — with `warn_once!("main:channels_list:unlinkable", ...)` and a `channel_lists_refused` counter on the channel published into `MainSnapshot` (follow `starts_refused`: field on the channel struct, init, `saturating_add`, and the publish into the snapshot, as `channels/playback.rs:870`, `:962`, `:1196`, `:1613` do). Second half, same commit: in `plan_channel_links` (`shakenfist-spice-renderer/src/session.rs:1276-1318`) add `ChannelType::Playback` to the `seen_single` arm, and cap `Display` and `Cursor` at a new `MAX_HEADS: usize = 16` each with `ChannelLink::Skip("too many heads")`; keep distinct ids linking, since four monitors legitimately send four `Display` entries. Tests: a refusal test at 65 entries, an acceptance test at 64, a link-plan test with 17 displays, and a test that the refusal leaves no `ChannelsAvailable` event. Do **not** add anything to `StatsResult`, `DisplayStats` or `PROTOCOL_VERSION` (decision 2). Do not touch `docs/` — step 3g owns documentation |
| 3b | medium | opus | none | **`STREAM_ACTIVATE_REPORT` window floor.** In `shakenfist-spice-renderer/src/channels/display.rs`, add `STREAM_REPORT_MIN_WINDOW_SIZE: u32 = 5` beside `STREAM_REPORT_DEFAULT_WINDOW_SIZE` at `:142` and change `clamp_stream_report_params` (`:240-248`) so the window is `max_window_size.max(STREAM_REPORT_MIN_WINDOW_SIZE)` — which subsumes the existing zero case; keep `STREAM_REPORT_DEFAULT_WINDOW_SIZE` only if something else still reads it, otherwise fold the two constants into one and update the doc comment at `:135-141`, which already states the reasoning. The bug this fixes: a window of 1 makes `stream_report_should_send`'s first branch (`:226`) unconditionally true because `report_num_frames` is already >= 1. Add an `activate_reports_clamped` counter to `DisplaySnapshot` and increment it in the arm at `channels/display.rs:2231-2239`, where the existing `warn!` about clamping already fires — put the increment beside that `warn!` and count once per clamped message, not once per clamped field. Tests: `clamp_stream_report_params(1, t)` returns 5; a table test over windows 0, 1, 4, 5, 6; and a test that `stream_report_should_send` with the clamped output of window 1 is false at `num_frames == 1`. Read decision 7 of this plan before starting: this row **clamps rather than refuses**, deliberately, and the `STYLEGUIDE.md` exception for it is step 3g's, not yours |
| 3c | high | opus | none | **Virtual mass-storage data-out overshoot.** In `shakenfist-spice-renderer/src/usb/virtual_msc.rs`, `handle_data_out` (`:456-490`) accumulates bulk-out data into `self.write_buf` and, once `received >= remaining`, calls `do_write(lba, &self.write_buf.clone())` — writing the whole accumulated buffer rather than the `remaining` bytes the CBW declared. `remaining` comes from `transfer_blocks * BLOCK_SIZE` at `:635-641`, and the bounds that exist there (`MAX_TRANSFER_BLOCKS`, and `lba + transfer_blocks > block_count`) govern the *declared* length only, so an overshooting final packet writes past the declared transfer and can write past the image's own block count. Fix: treat `received > remaining` as a protocol error — write nothing, clear `write_buf`, return a CSW with `CSW_STATUS_FAILED` (`:37`), `self.sense_key = SENSE_ILLEGAL_REQUEST`, an appropriate ASC, and `remaining as u32` as the residue. Do **not** truncate to `write_buf[..remaining]`: a truncating write reports success for a malformed transfer (decision 5). Fire `warn_once!("usbredir:msc:data_out_overshoot", ...)` and add a `bulk_writes_refused` counter to `UsbredirSnapshot`, published the way `channels/usbredir.rs` publishes its existing counters. **There is no predicate to add to `shakenfist-spice-usbredir`** — the type there is `BulkPacketHeader` (`shakenfist-spice-usbredir/src/messages.rs:502`) and it cannot see `remaining`, which is `BotState::DataOut` state in the renderer; do not add one, and do not add a dependency on `shakenfist-spice-protocol`. Tests: a data-out phase whose packets sum to exactly `remaining` still writes and passes; one that overshoots by a byte writes nothing and fails; and the file length afterwards is unchanged on the failing case |
| 3c2 | low | sonnet | none | **The usbredir LZ4 refusal counter gap.** Added during execution: decision 8 says this is its own commit, but the step table as written produced no row for it. `shakenfist-spice-renderer/src/channels/usbredir.rs` caps a declared decompressed size at 64 MiB and drops the message with a `warn!`, but increments nothing, where `channels/webdav.rs`'s equivalent cap feeds `decompressed_size_limit_exceeded_count` and calls `update_snapshot()`. Mirror webdav's name and shape exactly: a `decompressed_size_limit_exceeded_count` field on `UsbredirChannel`, initialised, `saturating_add` at the cap, `update_snapshot()` after it, and the field on `UsbredirSnapshot` beside `bulk_writes_refused`. One test: an over-cap declared size increments the counter and the snapshot, and an in-cap one does not. No predicate and no `warn_once!` — the cap and its `warn!` already exist and work; this closes a diagnostic gap, not a boundary bug |
| 3d | high | opus | none | **GLZ per-image cross-reference wait budget.** In `shakenfist-spice-compression/src/glz.rs`, the decoder's unsatisfied-cross-reference arm at `:508-545` waits up to `CROSS_REF_TIMEOUT_MS` *per reference*; the tombstone fast path at `:488-506` covers only ids the byte cap evicted after an insert (`was_evicted`, `:161-166`), so an id that was never inserted pays the full wait, and one image's reference loop (`:342`) can carry hundreds. It is awaited inline on the display channel's own task (`shakenfist-spice-renderer/src/channels/display.rs:2624`). Fix: give the decode of one image a **single** wait deadline, created lazily when it first hits an unsatisfied reference and shared by every reference afterwards; once it has expired, every remaining unsatisfied reference takes the `skip_unsatisfied_reference` path at `:506` immediately. Do **not** implement a dictionary membership test: "never inserted" is not knowable, since the wait exists precisely because another display channel may insert the image a moment later and the ids are server-chosen `u64` (decision 4). Add a counter of references abandoned without waiting as `cross_refs_abandoned` on `GlzDictionary`, with an accessor in the shape of `evictions_total` (`:211`), and surface it as `glz_dictionary_cross_refs_abandoned` in `DisplaySnapshot` beside `glz_dictionary_evictions_total` (`shakenfist-spice-renderer/src/snapshots.rs:336`), published where the display channel publishes the other `glz_dictionary_*` fields. Tests: a GLZ stream with N references to a never-inserted id completes in roughly one timeout rather than N; a self-reference (`image_dist == 0`) does not reach the cross-image wait at all, because the decoder routes a zero distance to the same-image back-reference branch ahead of it; a reference satisfied by a concurrent insert still resolves; and the counter equals the number abandoned. Use `tokio::time` pause/advance rather than real sleeps |
| 3e | high | opus | none | **webdav mux write off the channel task.** Read decision 6 of this plan first — it names the cycle. In `shakenfist-spice-renderer/src/channels/webdav.rs`, the channel task awaits `client.write_half.write_all(&frame.data)` at `:434` into the 65536-byte duplex created at `:471`, while being the only drainer of the 256-slot `response_tx` created at `:130` and drained in the `select!` at `:262`; a client's server task filling that queue therefore blocks the task that must empty it. Fix: give each client an outbound `mpsc::Sender<Vec<u8>>` and a spawned writer task that owns the duplex write half and does the `write_all`; the channel task `try_send`s and never awaits a client. On `try_send` failure (queue full or writer gone), do exactly what the existing error path at `:435-443` does — remove the client from `self.clients` and abort its `server_handle` and `reader_handle`, so the guest sees EOF and reconnects — rather than dropping bytes from the middle of an HTTP stream. Store the new handle beside the existing ones on the client struct and abort it on every teardown path, including the guest-initiated close at `:420-425` and the 64-client cap at `:461-468`. Add a `mux_clients_dropped_backpressure` counter to `WebdavSnapshot`, published beside `decompressed_size_limit_exceeded_count`. Tests: with the per-client writer stalled, the channel task still answers a `PING` and still drains `response_rx` (this is the liveness property phase 5 will assert); a full outbound queue removes the client and increments the counter; normal data still reaches the dav server. Keep the 65536 duplex and the 64-client cap as they are |
| 3f | medium | opus | none | **Scope `--verbose` to ryll's own log targets.** `log_directive` in `ryll/src/main.rs:1236-1258` returns a bare `"debug"` for `--verbose`, and because `tracing-subscriber 0.3.23` carries the `tracing-log` bridge by default (`ryll/Cargo.toml:115` does not disable it) and `SubscriberInitExt::init` installs `LogTracer` (`main.rs:227`, `:231`), that admits `log` records from every dependency into ryll's own log at `debug`. Two of those carry guest-supplied bytes verbatim: `dav-server 0.12.0` logs the percent-decoded WebDAV request path and, on a method refusal, `req.uri()` before normalisation — and the `http` crate's path scanner admits every byte at or above `0x80`, so 8-bit CSI and bidi controls reach the line. ryll never holds those strings, so `sanitise_untrusted` cannot reach them (`STYLEGUIDE.md`'s "Server-supplied text"); the only lever is which targets the subscriber admits. Fix: add a `const` list of ryll's own log targets beside `RUST_LOG_BASE_LEVEL` and build the `--verbose` directive as `{base},{target}=debug` for each, so a dependency stays at the base level. Note the target names are the crate names with underscores (`shakenfist_spice_renderer`, `dav_server`), not hyphens. Leave `RUST_LOG` handling exactly as it is: an explicit `RUST_LOG=debug` still turns on everything, and that is deliberate. Add unit tests over `log_directive` asserting that `--verbose` produces a directive that does **not** put `dav_server` at `debug`, that it does put ryll's own crates there, and that `RUST_LOG=debug` is still passed through unchanged. No counter — nothing is refused here, and phase 2 says so explicitly |
| 3g | medium | sonnet | none | **Documentation.** Six files, no new facts — every bound and counter already exists in the tree by the time this step runs, so read the code rather than this plan for the numbers. (1) `docs/spice-protocol.md`, *Values a server chooses* (opens at `:887`): extend the three-rule list with the bounds steps 3a-3f added — the channel-list entry cap, the stream-report window floor, the mass-storage transfer length, and the GLZ cross-reference budget — in the voice the existing audio-geometry bullet uses, each saying what the value does downstream and what happens when it fails. (2) `STYLEGUIDE.md`, *Server-chosen values* (opens at `:334`): add the clamp exception, stating that `STREAM_ACTIVATE_REPORT`'s window is clamped to a floor rather than refused, and why that does not contradict the rule — the value configures ryll's own reporting cadence rather than describing a stream, so no state is set up for something the server never sent — and that the exception does not extend to a value that sizes or describes anything. (3) Same file, *Server-supplied text*: add that the rule cannot reach text a dependency logs, with the `dav-server` case as the worked example and the directive-scoping fix as the answer. (4) `docs/channel-diagnostics-audit.md` and (5) `docs/troubleshooting.md`: document all six new counters the way `starts_refused` is documented at `channel-diagnostics-audit.md:212` and `troubleshooting.md:815` — what non-zero means and what to do about it. (6) `docs/diagnostics.md` or `docs/troubleshooting.md`, wherever `--verbose` is described: say that `--verbose` no longer raises dependencies to `debug`, that `RUST_LOG=debug` still does, and that doing so admits guest-chosen text from crates ryll does not own into the log. **Constraint:** the `docs-line-references` pre-commit hook forbids `path.rs:123`-style references in every markdown file outside `docs/plans/`, so cite names, not lines. Do not update `ARCHITECTURE.md` (the shape of the system has not changed) and do not add bullets to `README.md` |
| 3h | medium | opus | none | **Mutation check.** Follow the `mutation-check` skill, as phase 1's step 1d did. Break, one at a time and restoring between each, every bound and refusal path this phase added: `MAX_CHANNEL_ENTRIES` and `ChannelsList::linkable`'s comparison; `MAX_HEADS` and the `Playback` arm of `seen_single`; `STREAM_REPORT_MIN_WINDOW_SIZE` and the `.max()` call; the `received > remaining` comparison in `handle_data_out` and its "write nothing" branch; the GLZ shared deadline (both its creation and its expiry test); the webdav `try_send` failure branch; and each ryll target in the `log_directive` list. Each must make a test fail, and the brief must record **which** test — a mutant killed by an unrelated test is a gap, not a pass. Also mutate each new counter's `saturating_add` to confirm a test asserts the count and not merely the behaviour. Run each mutant under `timeout` (see the user's process guidance) and count a timed-out mutant as killed. Write the result into this plan's *Execution notes* as phase 1 did: mutants, killed, and the test that killed each |

Isolation is `none` throughout: every step is a bounded change to
files no other step touches, except that 3c and 3e both add a
field to a snapshot struct and 3a, 3c and 3e each add one to a
different one. Run them in order; the step table's order is the
commit order.

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| A sub-agent "helpfully" fixes a held gateway row — the clipboard across the RDP boundary, `PLAYBACK_DATA`, the cursor geometry across WebRTC — because it looks worse than what it was asked to fix | Every brief is scoped to named files, and *Scope / Out* names the held rows. The management session checks `git diff --name-only` after each step: a diff touching `ryll/src/rdp.rs`, the WebRTC crate or `main_channel.rs:2105` is wrong by construction. Phase 4 owns them |
| Decision 7's clamp exception is read as a general licence to clamp | Step 3g's `STYLEGUIDE.md` wording is reviewed by the management session specifically for the sentence that bounds the exception, and it must say what the exception does *not* cover. The counter name (`activate_reports_clamped`) carries the same signal into the bug report |
| Step 3e's restructure breaks webdav in a way the tests do not see — the channel works in unit tests and a real guest's file manager hangs | The back-brief gate below holds 3e until its shape is agreed. The liveness test in the brief is the specific one; beyond that, webdav is exercised by the desktop-guest smoke path, and the management session asks Michael to run a real `nautilus`/Explorer session against the shared directory before the pull request, the way phase 4 of the app-split plan was run against the XFCE guest |
| `MAX_HEADS = 16` or `MAX_CHANNEL_ENTRIES = 64` turns out to be below a real configuration | Both are roughly an order of magnitude above what spice-server sends, and both refuse with a named `Skip` reason and a `warn_once!`, so the symptom in a bug report names the constant that caused it. Neither is a silent failure |
| Step 3f's directive scoping loses a dependency's `debug` output that somebody was relying on for an unrelated investigation | `RUST_LOG=debug` is unchanged and is documented in 3g as the way back. The const list is in one place, so adding a target is a one-line change |
| The mutation check in 3h finds a bound with no test behind it, late | 3h is last by necessity but each of 3a-3f carries its own tests in its brief, so 3h should find gaps rather than absences. A gap it does find is fixed in the step that owns it, as an amend, not in 3h's commit |

## Definition of done

* The three group 1 rows refuse: a `CHANNELS_LIST` of 65 entries,
  a `STREAM_ACTIVATE_REPORT` with `max_window_size = 1`, and a
  data-out phase that overshoots its declared transfer by one
  byte each have a test that asserts the refusal or clamp *and*
  the counter.
* `git grep -n 'STREAM_REPORT_MIN_WINDOW_SIZE\|MAX_CHANNEL_ENTRIES\|MAX_HEADS'`
  finds each constant defined once and used, and no magic
  literal left behind at the site it replaced.
* A GLZ stream carrying 100 references to a never-inserted id
  completes in approximately one `CROSS_REF_TIMEOUT_MS`, asserted
  with paused time, not in 100 of them.
* With a webdav client's writer stalled, the channel task answers
  a `PING` — the liveness property, tested.
* This command prints nothing:

  ```
  cargo run -q -p ryll -- --help >/dev/null 2>&1
  git grep -nE '\b[A-Za-z0-9_./-]+\.(rs|toml|sh|ya?ml):[0-9]+' -- \
      docs/spice-protocol.md STYLEGUIDE.md docs/troubleshooting.md \
      docs/channel-diagnostics-audit.md docs/diagnostics.md
  ```

  It is the `docs-line-references` hook's rule applied to exactly
  the five files step 3g edits, checked here because the hook
  covers the whole tree and a reviewer reading this plan wants
  the narrow answer.
* Every one of the six new counters appears in all four of:
  the `*Snapshot` struct, the channel that publishes it, and both
  `docs/channel-diagnostics-audit.md` and
  `docs/troubleshooting.md`. This prints six lines, each with
  four or more hits:

  ```
  for c in channel_lists_refused activate_reports_clamped \
           bulk_writes_refused glz_dictionary_cross_refs_abandoned \
           mux_clients_dropped_backpressure \
           decompressed_size_limit_exceeded_count; do
      printf '%s: %s\n' "$c" "$(git grep -l "$c" | wc -l)"
  done
  ```

* `grep -c 'PROTOCOL_VERSION: &str = "1.7"' shakenfist-spice-renderer/src/control/protocol.rs`
  is 1 — decision 2 held and no control-socket version was spent.
* `git diff --name-only develop` touches no file under
  `ryll/src/rdp.rs`, the WebRTC crate, or
  `shakenfist-spice-renderer/src/channels/main_channel.rs`'s
  clipboard path at `:2105`. The held rows are still held.
* `STYLEGUIDE.md`'s *Server-chosen values* section states the
  clamp exception and bounds it: a reader can tell from that
  section alone whether a new value they are adding may be
  clamped.
* No fact about a bound is stated differently in
  `docs/spice-protocol.md` and in the constant's own doc comment.
* Phase 2's five `Held rows` are still named, unchanged, in the
  phase 2 plan, and this phase's hand-off to phase 5 records
  decision 2's reasoning so phase 5 does not rediscover it.
* `pre-commit run --all-files` passes, and `make test` passes.
* Step 3h's mutation result is written into *Execution notes*
  with per-mutant attribution: mutants, killed, and the test that
  killed each.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

Three gates, because each is cheap to agree and expensive to
redo:

1. **Before 3b**, confirm decision 7 — that
   `STREAM_ACTIVATE_REPORT` is clamped to a floor rather than
   refused, and that `STYLEGUIDE.md` gains a bounded exception
   saying so. The alternative is to refuse the message and accept
   that the server gets no stream reports for that stream.
2. **Before 3d**, confirm decision 4 — a per-image shared wait
   deadline rather than the dictionary membership test phase 2's
   worklist asked for, on the grounds that "never inserted" is
   not soundly knowable.
3. **Before 3e**, confirm decision 6's shape — a per-client
   writer task with client removal on backpressure, rather than a
   timeout on the existing inline write. This is the restructure,
   and it is the one worth agreeing before any editing starts.

Decision 2 (no control-socket version bump) does not gate a step,
but it is the one a reviewer is most likely to want revisited, so
say so at the back brief rather than at the pull request.

## Execution notes

**2026-11-29 (+1100).** Back brief answered before any step ran. All
four questions came back as planned, so no decision changed: decision
7 (`STREAM_ACTIVATE_REPORT` clamps to a named floor of 5 rather than
refusing, with a bounded exception written into `STYLEGUIDE.md`),
decision 4 (one shared wait deadline per image rather than the
dictionary-membership test phase 2's worklist asked for), decision 6
(a per-client writer task with client removal on backpressure rather
than a timeout on the inline write), and decision 2 (all five counters
to the bug-report snapshot only; `PROTOCOL_VERSION` stays at `1.7`).
Steps run in `../ryll-wt-untrusted-p03` on branch
`untrusted-value-sweep-phase-03-close-the-gaps`, sequentially, because
every step writes to the one worktree.

**The source-size ratchet is raised by hand in each step's own
commit.** Every code step in this phase adds a predicate, a refusal, a
counter and tests to a file that is already past the ratchet's
1,500-line threshold, so `tools/source-size-baseline` needs the
affected entries raised. The operator chose to do that in the commit
that grows each file rather than in one commit at the end, so that each
commit passes `pre-commit` on its own. `tools/source-size-ratchet.py
--update` is *not* used: it would also tighten the unrelated
`shakenfist-spice-protocol/src/client.rs` entry from 1,962 to 1,961.
The pull request description carries the grow-rather-than-split
justification the ratchet asks for; the growth is roughly
three-quarters tests and rationale comments in every step so far.

**Step 3a restructured `plan_channel_links` more than the brief
asked.** To let `Playback` join the `seen_single` arm, its
audio-feature gate moved from a nested `match playback` into a match
guard, which is the shape the `Usbredir` and `Webdav` gates already
use. The feature-gating behaviour is unchanged and
`playback_follows_the_audio_feature` still passes. Kept: the
alternative was a `Playback` arm that duplicated the `seen_single`
bookkeeping.

**The step table was missing a row.** Decision 8 says the usbredir
LZ4 counter gap is its own commit, and step 3c's brief duly told its
sub-agent to leave it alone -- but no row of the step table produced
it, so the decision promised a commit nothing would write. Found while
reviewing step 3c. Row 3c2 was added to the step table during
execution rather than folded into another row's brief, because
decision 8's whole point is that a diagnostic gap should not ride along
with a correctness fix.

**Step 3c's refusal counter needed machinery the plan did not
anticipate.** A virtual disk is dropped when the guest detaches it,
while the snapshot counts for the whole session, so the device's own
counter is drained into a channel-level total immediately after each
bulk OUT and that total is what is published. The management session
made the drain accessor crate-private: `shakenfist-spice-renderer`
exports `usb::virtual_msc`, so as written it was public API of a
published crate, and an external caller reading a draining accessor
would take counts the channel's own total would never see.

**Known wart, left alone deliberately.** Once a `CHANNELS_LIST` is
refused, `run_connection`'s wait on `channels_avail_rx` can only end
at its deadline, and the error it then reports is that the server sent
no `CHANNELS_LIST` within the timeout. That is true as far as it goes
-- no usable list arrived -- but it names the wrong cause for a reader
who has not seen the `warn_once!`. Tying the two together would mean
reading the refusal counter from the snapshot in `session.rs`, which
is more plumbing than the diagnostic is worth inside this phase. The
`MainSnapshot::channel_lists_refused` doc comment says plainly that a
refusal before the first accepted list leaves the session with main
alone and no picture, so a bug report carries the counter, the warning
and the explanation even though the timeout message does not.

### Step 3h: mutation check

Run with the `mutation-check` skill's helper (`~/bin/mutation-check`),
28 mutants, each applied to the worktree one at a time and restored
before the next. Every mutant ran the **whole workspace** suite —
`cargo test --frozen --workspace --no-fail-fast --features
shakenfist-spice-compression/encode,ryll/rdp`, which is `make test`
plus `--no-fail-fast` so that a failure in one test binary does not
stop the binary holding the expected test — inside the devcontainer,
under `timeout --signal=KILL 1500` in the container and the helper's
own 1800 s per-mutant timeout outside it. No mutant timed out. The
helper verified afterwards that every file was byte-for-byte as it
found it.

**21 killed, 0 timed out, 7 survived.**

| # | Mutant | Outcome | Killed by |
|---|--------|---------|-----------|
| 1 | `ChannelsList::MAX_CHANNEL_ENTRIES` 64 → 8 | **SURVIVED** | — |
| 2 | `linkable`: `<=` → `<` | killed | `messages::main::tests::channels_list_is_linkable_up_to_the_entry_cap`, `channels::main_channel::tests::channel::a_channel_list_at_the_cap_is_handed_on` |
| 3 | `linkable`: `<=` → `>=` | killed | `messages::main::tests::channels_list_is_linkable_up_to_the_entry_cap`, `channels::main_channel::tests::channel::an_over_long_channel_list_is_refused_before_it_is_handed_on` |
| 4 | `session.rs` `MAX_HEADS` 16 → 4 | **SURVIVED** | — |
| 5 | `Playback` leaves the `seen_single` arm (every playback channel links) | killed | `session::tests::only_one_playback_channel_is_linked` |
| 6 | `STREAM_REPORT_MIN_WINDOW_SIZE` 5 → 2 | killed | `channels::display::tests::clamp_raises_every_window_below_the_floor` |
| 7 | `clamp_stream_report_params`: `.max()` replaced by the old zero-only substitution | killed | `channels::display::tests::clamp_raises_a_window_of_one_to_the_floor`, `clamp_raises_every_window_below_the_floor`, `a_clamped_window_of_one_does_not_report_on_every_frame`, `an_activate_report_below_the_window_floor_is_clamped_and_counted` |
| 8 | `handle_data_out`: `received > remaining` → `>=` | killed | `usb::virtual_msc::tests::data_out_of_exactly_the_declared_length_writes`, `data_out_split_across_packets_still_writes`, `channels::usbredir::tests::a_well_formed_data_out_leaves_the_counter_alone` |
| 9 | `handle_data_out`: `received > remaining + 1` | killed | `usb::virtual_msc::tests::data_out_overshooting_the_declared_length_writes_nothing`, `a_refused_data_out_leaves_the_device_ready`, `channels::usbredir::tests::an_overshooting_data_out_is_counted_in_the_snapshot` |
| 10 | the refusal writes `write_buf` anyway before clearing it | killed | `usb::virtual_msc::tests::data_out_overshooting_the_declared_length_writes_nothing`, `a_refused_data_out_leaves_the_device_ready` |
| 11 | GLZ budget made per reference (`get_or_insert_with` → `insert`) | killed | `glz::tests::many_cross_refs_to_an_unknown_id_cost_one_timeout_for_the_image` |
| 12 | GLZ budget made process-global (a `static Mutex<Option<Instant>>`) | killed | `glz::tests::many_cross_refs_to_an_unknown_id_cost_one_timeout_for_the_image`, `cross_ref_to_unknown_id_still_waits`, `cross_reference_to_a_cleared_id_waits_instead_of_short_circuiting`, `timed_out_cross_reference_longer_than_the_output_is_skipped_whole`, `concurrent_insert_resolves_after_an_earlier_image_spent_its_budget` |
| 13 | webdav `try_send` failure drops the bytes and keeps the client | killed | `channels::webdav::tests::a_full_request_queue_drops_the_client` |
| 14 | `MuxClient::abort` forgets `writer_handle.abort()` | killed | `channels::webdav::tests::a_full_request_queue_drops_the_client`, `a_guest_close_aborts_every_client_task`, `a_finished_client_aborts_every_client_task`, `stopping_the_share_aborts_every_client_task` |
| 15 | `"ryll"` removed from `RYLL_LOG_TARGETS` | killed | `tests::verbose_puts_every_ryll_target_at_debug` |
| 16 | `"shakenfist_spice_compression"` removed | **SURVIVED** | — |
| 17 | `"shakenfist_spice_protocol"` removed | **SURVIVED** | — |
| 18 | `"shakenfist_spice_rdp"` removed | **SURVIVED** | — |
| 19 | `"shakenfist_spice_renderer"` removed | killed | `tests::verbose_puts_every_ryll_target_at_debug` |
| 20 | `"shakenfist_spice_usbredir"` removed | **SURVIVED** | — |
| 21 | `"shakenfist_spice_webrtc"` removed | **SURVIVED** | — |
| 22 | `"dav_server"` added to `RYLL_LOG_TARGETS` | killed | `tests::verbose_keeps_dependencies_off_debug` |
| 23 | `channel_lists_refused.saturating_add(1)` removed | killed | `channels::main_channel::tests::channel::an_over_long_channel_list_is_refused_before_it_is_handed_on` |
| 24 | `activate_reports_clamped.saturating_add(1)` removed | killed | `channels::display::tests::an_activate_report_below_the_window_floor_is_clamped_and_counted`, `an_activate_report_with_both_values_clamped_counts_once` |
| 25 | `bulk_writes_refused.saturating_add(1)` removed | killed | `usb::virtual_msc::tests::data_out_overshooting_the_declared_length_writes_nothing`, `a_refused_data_out_leaves_the_device_ready`, `channels::usbredir::tests::an_overshooting_data_out_is_counted_in_the_snapshot` |
| 26 | `decompressed_size_limit_exceeded_count.saturating_add(1)` removed | killed | `channels::usbredir::tests::an_oversized_declared_decompression_is_counted_in_the_snapshot` |
| 27 | `GlzDictionary::note_cross_ref_abandoned`'s `fetch_add` removed | killed | `glz::tests::many_cross_refs_to_an_unknown_id_cost_one_timeout_for_the_image` |
| 28 | `mux_clients_dropped_backpressure.saturating_add(1)` removed | killed | `channels::webdav::tests::a_full_request_queue_drops_the_client` |

Every refusal, every predicate, every branch and all six counters are
killed, each by a test written for it. No mutant was killed only by an
unrelated test: in every row above the test named in the mutant's
`expect` is among the failures.

#### The seven survivors

All seven are the *value* of a constant, not a predicate or a refusal
path, and they fall into two groups. Neither is a missing refusal —
the code that uses each constant is pinned — but in both the number
itself could be changed without the suite noticing.

* **Mutants 1 and 4 — `MAX_CHANNEL_ENTRIES` and `MAX_HEADS` have no
  test of their value.** Every test refers to the constant
  symbolically (`MAX_CHANNEL_ENTRIES + 1`, `(0..=MAX_HEADS)`), which
  is deliberate and is what makes mutants 2, 3 and 5 land, but it
  means 64 and 16 could become 8 and 4 — numbers *below* a real
  configuration, which is exactly the risk this plan's risk table
  names — and `make test` would stay green. The documented reasoning
  for each number lives in its doc comment and in
  `docs/spice-protocol.md`; nothing executable holds it. By contrast
  `STREAM_REPORT_MIN_WINDOW_SIZE` is pinned both ways (mutant 6 dies),
  because `clamp_raises_every_window_below_the_floor` names the
  literal `4` and `clamp_leaves_sane_activate_report_values_alone`
  names the literal `5`. That is the pattern the other two lack.
* **Mutants 16, 17, 18, 20 and 21 — five of the seven `--verbose` log
  targets can be dropped silently.**
  `verbose_puts_every_ryll_target_at_debug` iterates
  `RYLL_LOG_TARGETS`, so removing a member removes its assertion along
  with it; only `ryll` and `shakenfist_spice_renderer` are spot-checked
  by name against the filter, which is why mutants 15 and 19 die. The
  iteration is there on purpose — it makes adding a workspace member
  to the list impossible to half-do — but on its own it cannot notice
  a *removal*. The security property in group 4 is the other
  direction (`dav_server` must not be admitted) and mutant 22 shows
  that one is guarded.

#### One flaky test, which no verdict rests on

`channels::webdav::tests::a_request_still_reaches_the_dav_server_and_its_response_the_guest`
failed in 4 of the 28 mutant runs (5, 22, 24, 25), none of which
touches webdav, and failed two full-workspace baselines before the
recorded run. It passed 25/25 in isolation and 8/8 in `--lib`-only
whole-workspace runs, so it is load-dependent rather than wrong: the
test drives a real hyper/dav-server over a duplex with a 10 s
`TEST_TIMEOUT`. No verdict above depends on it — in all four runs the
mutant's own expected test failed too — but it is the only test of the
webdav happy path after step 3e's restructure, and a test that fails
~15% of the time under load is one that will eventually be waved
through as noise.

#### Closing the survivors

Both groups were closed with tests, after the run above, as two
follow-up commits. No production code changed.

* **The cap values.** `a_real_multi_head_guest_list_is_linkable` in
  `shakenfist-spice-protocol/src/messages/main.rs` builds the list an
  eight-head guest sends -- main, eight display/cursor pairs, and one
  each of inputs, playback, usbredir and webdav, 21 entries, built
  from `ChannelType` rather than bare numbers -- and asserts it is
  `linkable()`. `a_real_multi_head_guest_links_every_display_and_cursor`
  in `shakenfist-spice-renderer/src/session.rs` plans the same guest's
  displays and cursors and asserts every one opens and that no entry
  is skipped with `"too many heads"`. Neither test names 64 or 16:
  they assert the property the numbers exist to provide, which is that
  a real session still works, so they kill a cap that shrinks below a
  real configuration without pinning it against growing. Eight heads
  because the planner's own doc comment is written against a
  four-monitor guest, so this is twice the documented configuration
  and still an order of magnitude under the numbers the caps refuse.
* **The log targets.** `ryll_log_targets_are_the_workspace_crates` in
  `ryll/src/main.rs` asserts `RYLL_LOG_TARGETS`, sorted, equals a
  seven-name literal written in the test. The duplication is the
  point: the iterating test's assertions are generated from the
  constant, so only a copy that lives in the test survives a deletion
  from it. The iteration and the two filter spot-checks are unchanged.

Re-running the seven survivors against these tests kills all seven,
each by the test written for it and by no other: mutants 1 and 4 by
the two cap tests, mutants 16, 17, 18, 20 and 21 by the log-target
test. Two already-killed mutants were re-checked and still die, so
nothing was masked: `linkable`'s `<=` to `<` still kills
`channels_list_is_linkable_up_to_the_entry_cap`, and dropping
`"ryll"` still kills `verbose_puts_every_ryll_target_at_debug`. The
new cap tests correctly pass under the `<` mutant -- they are floor
tests, not boundary tests, and the boundary is the other test's job.

#### What the flaky test turned out to be

Not flakiness. `channels/webdav.rs` incremented
`http_response_bytes_sent` and `last_response_ts_secs` *after* the
`send_mux_frame` call that ends by flushing the snapshot, with
nothing flushing afterwards, so the published figures lagged a
response chunk and read zero for a response delivered in a single
chunk. Whether a response arrives in one chunk depends on whether the
reader task is polled between hyper's head and body writes, which is
thread scheduling, which is machine load -- so the test's `> 0`
assertion was measuring the load average. The bug predates this phase
(it is in the counters step 3e did not touch), and the fix is one
`update_snapshot()` call, committed separately with a test that
asserts the published value against the bytes the guest received.
Evidence: 24 of 24 full-suite passes at load average 43 to 70 with 11
runs hitting the previously-always-failing single-chunk case, and
reverting only the production line fails the new assertion three
times out of three on an idle machine.

Scripts and logs were written to this session's scratchpad, which is
not durable; the table above is the record.

### Review round 1

**2026-12-03 (+1100).** The automated reviewer raised 12 items on the
pull request: 2 `fix`, 1 `document`, 6 `consider` and 3 `none`. Both
`fix` items are taken, the `document` item is taken, four of the
`consider` items are taken as the one-line or doc-only change each
offered, one is filed as shakenfist/ryll#861, and one is declined.

**Item 1, the `fix` that mattered: a client dropped for backpressure
was never closed towards the guest.** Step 3e's drop path removed the
client and aborted its tasks but sent no mux close frame, and
aborting the reader task guarantees the EOF-driven close path cannot
fire either -- so `spice-webdavd` kept the connection open and kept
sending, and `handle_mux_frame`'s final `else` arm treats an unknown
id as a new client, which would start a fresh hyper/dav-server
instance on the middle of an HTTP request. Both the
`channel-diagnostics-audit.md` entry and the `troubleshooting.md`
entry this phase wrote claimed the guest sees a clean EOF and
reconnects, which the code did not do.

Rather than adding the one call the review asked for, every path
where ryll -- not the guest -- ends a client now goes through one
`close_client`, for the reason `MuxClient::abort` is one function.
The review found the backpressure drop; three more paths had the same
gap and it named none of them: the concurrent-client cap, a frame
arriving with no directory shared, and the initial-queue failure. All
three returned `Ok(())` silently, leaving the guest holding a
connection nothing would answer and re-deciding the same refusal for
every frame of the request it kept sending.

The resurrection half is closed with a bounded window of ids ryll
closed itself (`RECENTLY_CLOSED_IDS`, `MAX_CONCURRENT_CLIENTS`
entries, oldest evicted). A non-empty frame for an id in it is
discarded and counted in a new `mux_frames_discarded_after_close`
rather than starting a client, and the guest's own disconnect frame
releases the id -- which is also the frame the pre-existing "stale
close" arm was already written for, so an honest guest frees its own
ids. `shutdown_all_clients` is deliberately left without closes: the
socket-close path has nowhere to send them, and after `StopSharing`
the no-share path tells the guest the moment it writes again.

**Item 3, the second `fix`: three of the six counters warned on every
occurrence**, which made this phase's own "the log carries the first
occurrence only" sentence false and left a server able to drive
unbounded warn-level output. Taken by converting the log sites rather
than narrowing the sentence, because `STYLEGUIDE.md`'s level table
already says `warn_once!` is for "anything a server can send again
and again" -- the three sites were style-guide violations, not a
documentation error. Swept by shape rather than by the three lines
the review cited: the display clamp, both VMC compressed-data
handlers (webdav and usbredir: short payload, size cap, size
mismatch, unknown compression type in each) and the whole webdav
client lifecycle. Two of the conversions are pinned by a test
asserting the `warn_once` key is in the registry, so a regression to
`warn!` fails rather than waiting for the next reviewer. Left alone,
and said here rather than left to be inferred: usbredir's
device-path `warn!`s (no device connected, transfer too large, reset
failed) are the same violation, pre-existing, outside this counter
group, and a sweep of them belongs in its own commit.

**Item 4's check was run rather than argued.** The claim this phase
wrote -- that holding dependencies at `RUST_LOG_BASE_LEVEL` is "the
only lever there is" -- is true of `debug` and says nothing about
`info` and above, where a dependency's log record reaches the default
log with no `--verbose` at all. Nothing in the tree does it today:
hyper's own `info!`/`warn!`/`error!` macros expand to nothing unless
its `tracing` feature is on, which is a `compile_error!` without
`RUSTFLAGS='--cfg hyper_unstable_tracing'` and therefore provably off
in any build that links, and dav-server's three error-level lines
carry a unit-variant `FsError` and two fixed strings, no path.
`STYLEGUIDE.md` and `docs/configuration.md` now say that target
admission is a lever over `debug` and nothing above it, and name what
to re-check on a dependency bump.

**Items 5, 8 and 12 were taken as the smallest honest change each
offered.** The GLZ budget's doc comment now says that a slow but
honest peer channel loses the rest of the image, which is the trade
the per-image budget makes deliberately; the deadline is *not*
refreshed on a successful wait, because that reopens the hold the
budget exists to bound. `channel-diagnostics-audit.md` no longer says
a clamped `STREAM_ACTIVATE_REPORT` "was acted on" -- the increment
sits ahead of the stream lookup, so the counter records what the
server asked for, and a report naming a stream that does not exist is
counted and then dropped. The increment was left where it is for that
reason: a hostile server sending clamped reports for streams that do
not exist is exactly what the counter is read to find. Item 12's
literal `starts_with("info,")` assertion is in, and a mutant that
changes the base level inside `verbose_directive` shows it is not
vacuous -- the pre-existing `chosen.directive == verbose_directive()`
assertions hold under that mutant by construction.

**Item 6 is filed, not fixed: shakenfist/ryll#861.** A `WRITE(10)`
declaring zero blocks sets `BotState::DataOut { remaining: 0 }`,
`handle_cbw` skips the CSW for any data-out state, and the guest's
bulk IN for the status falls into `handle_bulk_in`'s `_` arm, so the
command never completes until a BOT reset. Verified in the code, and
pre-existing: step 3c added only the overshoot check in
`handle_data_out`. Completing a zero-length transfer early in
`scsi_write_10` is a BOT behaviour change and wants its own commit and
test.

**Item 2 is declined.** Moving the duplex write off the channel task
does remove the end-to-end backpressure the inline `write_all`
provided, and the review is right that only a real transfer answers
whether `CLIENT_WRITE_QUEUE_DEPTH` plus the duplex is headroom
enough. That run is already this phase's mitigation for the same risk
(the `nautilus`/Explorer session in *Risks and mitigations*) and is
Michael's to do. Deferring the SPICE ACK behind a queue high-water
mark would be a redesign of the fix this round is verifying, which is
not what an optional item buys.

**Found while here, and not by the review.**
`docs/device-redirection.md` still described the pre-3e shape: the
duplex write half "held in `MuxClient`" with the main loop writing
into it, and two tasks per client rather than three. Step 3e made both
false and did not touch that file. Corrected, together with a
known-gap note claiming no test drives mux frames through the channel
to a served file -- which step 3e's own
`a_request_still_reaches_the_dav_server_and_its_response_the_guest`
does. #776 stays open for the part that is still true: nothing tests
the 64 MiB decompression cap.

#### Round 1's mutation check

Eight mutants on the round's own guards, run the same way as step 3h
(`~/bin/mutation-check`, one mutant at a time, files restored and
verified afterwards) but against a narrower command -- `cargo test
--frozen --no-fail-fast -p shakenfist-spice-renderer -p ryll --lib
--bins` in the devcontainer, under `timeout --signal=KILL 1200`
inside it -- because every guard this round added lives in those two
packages. That brings the phase to 36 mutants.

**All eight killed, each by a test written for it.**

| # | Mutant | Outcome | Killed by |
|---|--------|---------|-----------|
| 29 | `close_client` sends no mux close frame | killed | `channels::webdav::tests::a_full_request_queue_drops_the_client`, `the_client_cap_rejects_without_disturbing_the_open_clients`, `an_in_flight_frame_does_not_resurrect_a_closed_client` |
| 30 | `close_client` does not remember the id it closed | killed | `channels::webdav::tests::an_in_flight_frame_does_not_resurrect_a_closed_client` |
| 31 | the stale-frame branch removed, so in-flight bytes start a new client | killed | `channels::webdav::tests::an_in_flight_frame_does_not_resurrect_a_closed_client` |
| 32 | `forget_closed` made a no-op, so a closed id is never released | killed | `channels::webdav::tests::an_in_flight_frame_does_not_resurrect_a_closed_client` |
| 33 | `mux_frames_discarded_after_close.saturating_add(1)` removed | killed | `channels::webdav::tests::an_in_flight_frame_does_not_resurrect_a_closed_client` |
| 34 | the drop's `warn_once!` key changed, so it logs once per frame | killed | `channels::webdav::tests::a_full_request_queue_drops_the_client` |
| 35 | the clamp's `warn_once!` key changed, so it logs once per message | killed | `channels::display::tests::an_activate_report_below_the_window_floor_is_clamped_and_counted` |
| 36 | `verbose_directive`'s base level changed under the helper | killed | `tests::rust_log_unset_keeps_verbose_all_or_nothing`, `tests::verbose_keeps_dependencies_off_debug` |

Mutant 36 is the one that matters for item 12: the pre-existing
`chosen.directive == verbose_directive()` assertions hold under it by
construction, so only the new literal `starts_with("info,")` and the
filter spot-check in `verbose_keeps_dependencies_off_debug` catch it.

**Mutant 29 hung on its first run, and that was a finding.**
`read_mux_close` read the frame with `TestChannelPeers::read_sent`,
which is a bare `read_exact`, so a close that is never sent left the
test waiting rather than failing: the mutant came back UNRECOGNISED
after the container's own 1,200 s kill, with no test name. The read is
now wrapped in `TEST_TIMEOUT`, which is what that constant exists for,
and the mutant dies in seconds naming all three tests. A test asserting
that something is sent has to fail when it is not, not hang.

### Review round 2

**2026-12-04 (+1100).** The reviewer raised 13 items on the second
head: 1 `fix`, 1 `document`, 9 `consider` and 2 `none`. The `fix` and
the `document` items are taken, four `consider` items are taken, five
are declined, and one adjacent defect found while checking the `fix`
is filed as shakenfist/ryll#866.

| Action | N | Outcome |
|---|---|---|
| fix | 1 | taken, as a bound on the hold rather than on the path that sets it |
| document | 1 | taken |
| consider | 9 | 4 taken (items 2, 6, 7, 8), 5 declined (items 3, 4, 5, 9, 11 -- 11 taken as a rename) |
| none | 2 | informational |

**Item 1, the `fix`: the closed-id window outlived the process whose
ids it was holding.** Round 1 added `recently_closed` to stop the tail
of a request being read as a new client, bounded by a count of 64 ids
and released by the guest's own disconnect frame. The reviewer is
right that correctness then rested on the guest never reusing an id,
and that nothing cleared the window on teardown. Both halves are real:
`spice-webdavd` numbers its connections from a per-process counter, and
the SPICE channel is to the server rather than to the daemon, so it
survives a daemon restart -- which then asks for the low ids ryll is
still holding.

The review's second suggestion, scoping `note_closed` to the paths
where ryll gave up, was **not** taken: the normal-completion path needs
the hold just as much, because dav-server answering and closing while
the guest is still streaming a body is how a rejected PUT ends, and the
rest of that body is exactly what must not start a new client. Fixing
the reported instance that way would have reopened the bug round 1
closed.

Taken instead by bounding the hold in *time* as well as in count
(`CLOSED_ID_HOLD`, five seconds) and clearing it in
`shutdown_all_clients`. Nothing in the mux protocol distinguishes the
tail of a dead daemon's request from the first frame of a new daemon's
connection, so the two are told apart by age: the tail arrives within
one channel buffer's worth of reads, a restart takes orders of
magnitude longer. The hold is a field rather than a constant read
directly, so `a_reused_client_id_is_served_once_the_hold_has_lapsed`
asserts that the hold lapses without measuring the machine it runs on
-- the failure mode this phase has already been bitten by once.

**The port channel's `EVENT` would be the exact signal, and is
deliberately not used.** The guest opening and closing the virtio port
is what distinguishes a dead daemon from a slow one. Phase 2's
inventory recorded `port_server::INIT | EVENT` as an arm that is empty
by design, with no value parsed and therefore nothing to validate, and
parsing a server-controlled byte to drive client teardown is a new
untrusted input and a new lever for a hostile server. Reversing that
decision inside a review round, for a case the age bound already
recovers from, is not the trade to make here. shakenfist/ryll#866
carries the choice to phase 4.

**Found while checking item 1, and filed as shakenfist/ryll#866.** The
same class has a second instance that the age bound does not reach: a
client whose request was only partly sent when the daemon died stays in
`clients` for the life of the channel, because nothing times out an
idle client and hyper has no read timeout, and it keeps one of the 64
concurrent-client slots. Sixty-four such deaths and the share stops
working altogether. Pre-existing -- step 3e changed which tasks a
client owns, not when one is removed -- and it needs one of the two
mechanisms above, so it is filed rather than fixed.

**Item 2 is taken: `TrySendError::Closed` is no longer counted as
backpressure.** The reviewer's reading of the code is right, and the
claim that made it a defect rather than a nicety is this phase's own
decision 10: a counter must not say something that did not happen.
`Closed` means the writer task has already exited, which it does when
hyper drops the read end of the duplex -- the response closed before
the guest finished sending. The client is still closed, because the
bytes still cannot be delivered, but `mux_clients_dropped_backpressure`
now counts only a full queue, and the snapshot doc,
`troubleshooting.md` and `channel-diagnostics-audit.md` all say which
of the two the counter carries. No new counter: the drop logs, and a
response that closed early is an ordinary end to a request rather than
something an operator has to diagnose.

**Items 6, 7 and 8 are taken as the test each asks for.** The display
channel's publish of `glz_dictionary_cross_refs_abandoned` is now
driven by a real GLZ image with three references to an id the
dictionary never held, so deleting the publish line fails
(`abandoned_glz_cross_refs_reach_the_published_snapshot`); the phase's
standard is that every counter is pinned by a test that asserts the
count. The webdav 64 MiB decompression cap now has the mirror of
usbredir's test -- item 7 called it out as tracked by #776, which was
closed as completed on 2026-12-03, so the tracker the deferral rested
on had gone, and `docs/device-redirection.md` no longer points at a
closed issue for a gap that is now covered. And
`ryll_log_targets_are_the_workspace_crates` now derives its expected
set from the root manifest's `members` at test time rather than from a
second hand-written list, which closes the case the hand-written copy
could not see: a crate added to the workspace and not to
`RYLL_LOG_TARGETS` silently stays at `RUST_LOG_BASE_LEVEL` under
`--verbose`. Item 11's rename came with it
(`rust_log_unset_uses_the_verbose_directive`).

**Items 4 and 10 are both the documentation over-promising, and are
fixed there.** The reviewer is right that an image with exactly one
unsatisfied cross-reference leaves `glz_dictionary_cross_refs_abandoned`
at zero, and that the troubleshooting section's "the log carries the
first occurrence only, at `warn`" is false for the GLZ path. Not taken
as a counter change: the distinction the counter draws is deliberate
and test-pinned -- `cross_ref_to_evicted_id_does_not_wait` and
`a_tombstoned_reference_does_not_spend_the_image_wait_budget` both
assert that a miss which never paid for a wait is *not* an
abandonment -- so counting every unsatisfied reference would rewrite a
decision and three tests to make a bullet true. The bullet now says
what the counter counts: zero means "no image named more than one id
the dictionary did not hold", the reference that spent the budget is
reported by the timeout warning instead, and the abandonments
themselves log at `debug`.

**Items 3, 5 and 9 are declined, each for a reason in the code.**

* **Item 3** (bound the per-client queue in bytes rather than chunks)
  is the sizing trade step 3e made knowingly, and the reviewer says so.
  Changing it is a redesign of the fix this round is still verifying,
  and the figure is in the constant's doc comment for whoever revisits
  it.
* **Item 5** (increment the response counters before `send_mux_frame`
  and drop the extra publish) would have the snapshot claim bytes that
  a failed send never delivered. `send_mux_frame` returns `Result` and
  its error ends the channel, so the cheaper shape is cheaper by
  publishing a figure that can be wrong -- the same principle as item
  2, in the other direction. The extra publish is one lock per 64 KiB
  chunk and buys a counter that is true.
* **Item 9** (surface a refused `CHANNELS_LIST` as something other
  than a connection timeout) is an API change to how the main channel
  reports an outcome to the session, which the plan deferred with
  written reasoning and which belongs in its own commit with its own
  test.

**2026-12-09 (+1100), at phase 4's close-out.** One criterion in
this phase's *Definition of done* has a stale literal: it greps for
`PROTOCOL_VERSION: &str = "1.7"`, and the tree carries `"1.8"`.
Commit `c105813` ("Let a driver screenshot every monitor",
2026-12-03) bumped it, and that commit is an ancestor of this
phase's branch point `b3888f5`, so it landed before this phase
started. `git diff 320fd49^1 320fd49` leaves `control/protocol.rs`
untouched: decision 2 held and this phase spent no version. The
criterion's intent — that this phase bump nothing — was met; only
its literal was wrong.

#### Round 2's mutation check

Ten mutants, run as rounds 1 and 3h were (`~/bin/mutation-check`, one
at a time, against `cargo test --frozen --no-fail-fast -p
shakenfist-spice-renderer -p ryll --lib --bins` in the devcontainer
under `timeout --signal=KILL 1200`). That brings the phase to 46.

**All ten killed, each by a test written for it.**

| # | Mutant | Outcome | Killed by |
|---|--------|---------|-----------|
| 37 | the closed-id hold never lapses (`Duration::MAX`) | killed | `channels::webdav::tests::a_closed_id_is_held_for_the_hold_and_no_longer`, `a_reused_client_id_is_served_once_the_hold_has_lapsed` |
| 38 | the closed-id hold holds nothing | killed | the two above plus `an_in_flight_frame_does_not_resurrect_a_closed_client` |
| 39 | a share teardown leaves the closed ids held | killed | `channels::webdav::tests::stopping_the_share_frees_every_closed_id` |
| 40 | `CLOSED_ID_HOLD` raised to 600 s | killed | `channels::webdav::tests::the_closed_id_hold_outlasts_a_request_tail_but_not_an_operator` |
| 41 | `CLOSED_ID_HOLD` lowered to 100 ms | killed | as above |
| 42 | a writer that has gone is counted as backpressure again | killed | `channels::webdav::tests::a_client_whose_writer_has_gone_is_dropped_without_counting_backpressure` |
| 43 | the display channel publishes no abandoned-reference count | killed | `channels::display::tests::abandoned_glz_cross_refs_reach_the_published_snapshot` |
| 44 | a workspace crate missing from `RYLL_LOG_TARGETS` | killed | `tests::ryll_log_targets_are_the_workspace_crates` |
| 45 | the manifest parse reads the separators, not the members | killed | as above |
| 46 | the webdav decompression cap admits any declared size | killed | `channels::webdav::tests::an_oversized_declared_decompression_is_counted_in_the_snapshot` |

Mutants 40 and 41 are the pair that matters for a constant whose value
is the fix: the hold is asserted as a range with a reason at each end
-- below a second it could lapse while a request's tail is still
arriving, above thirty it is a share that stays broken after a daemon
restart -- rather than pinned to five, so the test kills a value that
breaks the property without forbidding a later tuning inside it.
Mutant 45 is what makes 44 non-vacuous: it shows the derived list is
parsed from the manifest rather than happening to match.
