# Phase 2: Inventory

> Citations of `shakenfist-spice-protocol/src/messages/display.rs` below predate #1011, which
> split that file into `messages/display/` (`geometry`, `draw_ops`, `image`, `draw_copy`, `surface`,
> `stream`, `client`); search that directory for the named item.

Master plan: [PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/).

## Planning effort

**High.** The phase decides what the rest of the plan is for.
Phase 1 found three problems in one afternoon's review; this phase
answers whether that means three or thirty, and the answer sets the
size of phases 3, 4 and 5. Getting it wrong in the cautious
direction manufactures a dozen pointless refusal paths; getting it
wrong in the other direction closes the plan over an open hole.

**Review effort: medium.** Every row of the inventory carries a
`file:line`, so a reviewer can check any claim by reading one site
rather than re-deriving the sweep. What needs real attention is not
the rows but the three judgement calls: the verdict vocabulary
(decision 2), the invisible-character answer (decision 3), and
which rows are held back from the public plan (decision 6).

## Scope

In:

* An inventory, in this file, of every server-chosen wire value
  that escapes into renderer state, and every server-supplied
  string, with a verdict each: `bounded`, `narrow` or `open`.
* Coverage, channel by channel, of `main` (including the
  `vd_agent` messages tunnelled through `AGENT_DATA`), `display`,
  `cursor`, `inputs`, the rest of `playback`, `usbredir`,
  `webdav`, the `port`/`spicevmc` message verbs those two carry,
  the arms every channel shares (`PING`, `SET_ACK`, `NOTIFY`,
  `DISCONNECTING`), and the link handshake.
* The two things phase 1 noticed and did not chase:
  `PlaybackStart::format`, and the log-volume and
  notification-store consequences of a 64 KiB `NOTIFY`.
* An answer to the master plan's invisible-character question
  (decision 3).
* A worklist for phase 3: the `open` rows, in the order they
  should be closed, each with the refusal site and the counter
  name it will need.
* Corrections to the master plan's phase 2 section where this
  survey found it wrong, and to its `docs/plans/index.md` row.

Out:

* **Any code change at all.** Not one bound, not one
  `warn_once!`, not one test -- even where the fix is a single
  line and obvious. Every fix is phase 3. The only files this
  phase writes are this plan, the master plan and
  `docs/plans/index.md`. This is the constraint most likely to be
  broken by a sub-agent that finds something alarming, and the
  briefs say so.
* The gateway question. Where ryll re-emits a value to a third
  party, the inventory records that the value is re-emitted and
  stops; validating it is phase 4, which settles open question 3
  first.
* The regression guard. Phase 5 owns open questions 1 and 2; the
  inventory's job is to leave it a list of what the guard has to
  catch, not to design the guard.
* Content a human asked for: audio amplitude, pixel brightness,
  clipboard text the user copied. The master plan's *What is
  deliberately not in scope* governs, and open question 4 stays
  unanswered.
* The 64 KiB `NOTIFY` as a volume problem. Recorded as a row,
  with a pointer to issue #436; see decision 5.
* Record, tunnel and smartcard channels. `session.rs:1310-1313`
  refuses to link all three, so they handle no server messages
  and have no state to escape into.

## What the survey found

The master plan's phase 2 section is accurate on every factual
claim this survey could check, which is worth saying plainly: six
specific assertions were tested against the tree and six hold.
Two things about it are stale or imprecise, and both are already
corrected in the master plan by the commit that added this file --
no step needs to redo them. Measured on `develop` at `cc7c7f6`.

**The six claims that hold.**

1. *"`display` stream create and clip geometry, already largely
   bounded -- confirm rather than assume."* Bounded, and by named
   constants: `MAX_SURFACE_PIXELS` and `MAX_SURFACE_DIMENSION`
   (`shakenfist-spice-renderer/src/display/`), `MAX_SURFACE_ID`
   and `MAX_TOTAL_SURFACE_PIXELS`
   (`shakenfist-spice-renderer/src/surface_mirror.rs:33,42`), and
   `MAX_CLIP_RECTS` (`display/clip.rs:41`). The phase still has to
   confirm each is applied before the allocation it sizes rather
   than merely defined, which is a different question.
2. *"`PlaybackStart::format` is ignored entirely (the data path
   assumes S16)."* Holds, with one nuance: it is read once, at
   `channels/playback.rs:1211`, and used only in the `info!` on
   the next line. The decoder is chosen from `audio_mode`, which
   comes from the separate `MODE` message, and a RAW stream is
   converted by `pcm_bytes_to_i16`
   (`channels/playback.rs:308-314`), which is S16-LE and drops a
   trailing odd byte.
3. *"A 64 KiB `NOTIFY` per message is a log-volume lever even once
   sanitised."* Holds, and is two levers rather than one. The cap
   is `NOTIFY_MAX_MESSAGE_LEN`
   (`shakenfist-spice-protocol/src/messages/common.rs:200`), and
   `main_channel.rs:1227-1250` both `warn!`s the text per message
   and pushes a `NotificationEntry` per message. The second half
   is the one phase 1 did not name: the sanitised text goes into a
   store, not only a log line.
4. *"Phase 1's review swept every `from_utf8_lossy` outside test
   code."* Holds. Eight call sites remain across the four crates.
   Two are sanitised (`proxy.rs:481-482`,
   `channels/usbredir.rs:1126`), one is the sanitising accessor
   itself (`messages/common.rs:256`), four are inside
   `#[cfg(test)] mod tests` in `webdav/server.rs` (the module
   opens at line 71), and one is the guest clipboard at
   `main_channel.rs:2105`, which open question 4 holds
   deliberately.
5. *"`sanitise_untrusted` deliberately passes invisible characters
   ... (zero-width characters, the U+E0000 tag block, the U+FFF9
   to U+FFFB annotation marks)."* Holds: `is_refused`
   (`shakenfist-spice-protocol/src/text.rs:64-85`) refuses C0 and
   `DEL`, C1, `U+2028`/`U+2029`, and the `Bidi_Control` set, and
   nothing else. Decision 3 answers it.
6. *"Two more reached a log or an error unsanitised and were closed
   in Phase 1 itself."* Holds, both of them, at the two sites in
   claim 4.

**Correction 1: ryll has no `port` or `spicevmc` channel, so
"the generic `port`/`spicevmc` paths" is a list of two message
verbs, not a channel to sweep.** `ChannelType::Port` exists in the
enum (`shakenfist-spice-protocol/src/constants.rs:13-25`) but
`session.rs:1310-1313` links it as `Skip("not supported")`,
alongside `Record`, `Tunnel` and `Smartcard`. SPICEVMC is a
transport verb: `spicevmc_server::DATA` and `COMPRESSED_DATA` are
dispatched inside `channels/usbredir.rs` and
`channels/webdav.rs`, and `port_server::INIT | EVENT` is one arm
of `channels/webdav.rs:389-394` that deliberately does nothing.
So that part of the inventory is covered by step 2d's two channels
and needs no separate sweep.

**Correction 2: the sanitiser's refused set is wider than the
phase 1 row describes.** Step 1b's brief says "C0, C1, `DEL` and
bidi formatting characters"; review round 1 of #815 added `U+061C`
(ARABIC LETTER MARK) and the two mandatory line separators
`U+2028`/`U+2029` in commit `b9dcd61`, *Refuse U+061C and the
line separators too.*. `docs/spice-protocol.md:916-921` and
`STYLEGUIDE.md:357` are already right; only the plan's own step
row was behind, and it now says so.

**Sizing, which is why the step split is what it is.** The
renderer dispatches server messages in 82 arms across seven channels
in roughly 19,500 lines of `channels/` code -- `display` 31 arms
in 6,347 lines, `main` 13 in 3,929 (plus about 20 `vd_agent`
sub-messages inside `AGENT_DATA`), `cursor` 11, `playback` 10,
`inputs` 6, `webdav` 6, `usbredir` 5. Three of those arms match
two message verbs each (`INVAL_PALETTE | INVAL_ALL_PALETTES` and
`STREAM_DATA | STREAM_DATA_SIZED` in display, `port_server::INIT
| EVENT` in webdav), so 82 arms cover 85 message verbs. These
numbers were wrong when this plan was written -- 79 and 82 -- for
the reason step 2a found: the counting pattern below originally
required ` =>` directly after one verb, which no two-verb arm can
match. Corrected here and in the *Definition of done*. That is too much for one
sub-agent to hold at once and too interleaved to split by message
type, so the split is by channel, weighted so the two large
channels get a step each.

**Phase 1 is genuinely complete**, which this phase's first commit
records. It landed as pull request #815, merge commit `f452676`,
merged 2026-11-27. Four of its deliverables were spot-checked
against the tree and all four are present:
`PlaybackStart::playable` with its four constants
(`messages/playback.rs:47-74`),
`shakenfist-spice-protocol/src/text.rs` with `sanitise_untrusted`
and `is_refused`, the `starts_refused` counter in the channel,
the snapshot, the control socket and both docs pages
(`docs/channel-diagnostics-audit.md:212`,
`docs/troubleshooting.md:815`), and the two `STYLEGUIDE.md`
sections at lines 325 and 357 with the `AGENTS.md:142` pointer.
No branch or worktree survives it; the remote branch is deleted.

## Decisions

**1. The inventory table lives in this file, as the master plan
directs. Its durable conclusions go to `docs/spice-protocol.md`
in phase 3, not here.** A plan file is retired eventually and its
reasoning migrates into `docs/` then, so a table that must outlive
the plan is in the wrong place -- but relocating the deliverable
now would both contradict the master plan and front-run phase 3,
which is the phase that *changes* the verdicts. Writing a
`docs/` page in this phase would mean publishing a page that says
"open" about rows phase 3 closes a week later. So: the working
table is here, and phase 3's definition of done carries the
migration of the surviving bounds into
`docs/spice-protocol.md`'s "Values a server chooses" section,
which already has the right shape for it.

The repository enforces half of this decision mechanically, which
settles it. The `docs-line-references` pre-commit hook
(`.pre-commit-config.yaml`, hook id `docs-line-references`)
rejects any `file.rs` line reference in a markdown file and
excludes exactly one directory: `plans/`. A table whose every row
cites a line number therefore *cannot* live under `docs/` in the
form this phase writes it, and the migration in phase 3 is a
rewrite that drops the line numbers for named functions and
constants -- which is the right shape for a reference page anyway,
and the one `docs/spice-protocol.md` already uses.

**2. Three verdicts, defined, and every row carries a
`file:line`.** The master plan's vocabulary -- "already bounded,
bounded by narrowness, or open" -- becomes:

* **`bounded`** -- an explicit check refuses or caps the value
  before anything is sized, divided, indexed or allocated from
  it. The citation is the check, not the field.
* **`narrow`** -- no check exists and none is needed, because
  every value the type can hold is harmless at every use. The
  cell must say *what makes it harmless*, naming the uses. "It is
  only a `u8`" does not qualify if that `u8` indexes a `Vec`;
  "it is a `u8` and the only use is a `match` with a `_` arm"
  does.
* **`open`** -- nothing refuses it and something downstream sizes,
  divides, indexes, allocates or re-emits by it.

A row without a citation is an assertion, and the point of the
inventory is that the next reader can check any single row by
reading one site. There is deliberately no fourth verdict for
"probably fine": the discomfort of having to write `open` next to
something that is almost certainly harmless is the mechanism that
stops the sweep rationalising.

**3. Invisible characters stay passed. `sanitise_untrusted`'s
refused set is not widened in this plan.** This answers the
master plan's phase 2 question. The three harms the function
exists to stop are forging a record, driving a terminal, and
reordering what a human sees; hiding text does none of them, and
the raw bytes stay on `Notify::message` for a reader who needs to
know exactly what arrived -- including the bug report capture,
which records them verbatim. Against that, a filter wide enough
to catch hiding characters catches `U+200D` ZERO WIDTH JOINER and
`U+200C` ZERO WIDTH NON-JOINER, which are load-bearing in
Persian, Hindi and every multi-person emoji sequence. Mangling a
localised notify to defend against a server that can already lie
in plain text is the wrong trade, and not mangling localised text
is the property the current set was designed around.

Two candidates would cost no legitimate text and are recorded in
the inventory as `narrow` with this reasoning rather than
silently omitted: `U+FFF9`-`U+FFFB`, the interlinear annotation
marks, which Unicode deprecates for interchange, and `U+E0001`
LANGUAGE TAG, deprecated since Unicode 5.1. Neither appears in
any living script's text. They are not closed here because this
phase changes no code, and they go to the master plan's *Future
work* rather than phase 3's worklist: a plan should not spend a
commit on a character nobody can send on purpose. If a reviewer
wants them, they are a two-line change to `is_refused` and one
test.

**4. `PlaybackStart::format` is `narrow`, and the inventory says
why rather than leaving it unexplained.** Validating `format`
would validate a field ryll does not act on: the decoder comes
from `MODE`, and the RAW path is S16-LE by construction
(`pcm_bytes_to_i16` reads two bytes at a time and drops a
trailing odd byte, so no `format` value can make it read out of
bounds or allocate more than the payload). The real question the
field raises is a *behaviour* one -- if a server declares a
format that is not S16 and sends RAW data, ryll renders noise
rather than refusing -- and that is an audio-correctness bug, not
a boundary one. It goes to the master plan's *Future work*, with
the note that the honest fix is to refuse a `MODE`/`format`
combination ryll cannot play, which is a phase 3 candidate only if
the inventory finds it reachable.

**5. The 64 KiB `NOTIFY` is recorded as two rows and designed
in neither.** The log-volume half belongs to issue #436
(per-channel message size caps), which the master plan's *Future
work* already names: a rate limit is a different mechanism from
value validation, and this plan's mission is what a value
*means*. The notification-store half is different and stays in
scope -- an unbounded store fed one entry per message is state
that a server grows without limit, which is exactly rule 1 of
the mission statement. Step 2b resolves whether
`ryll/src/notifications.rs` already caps it; if it does not, that
is an `open` row for phase 3.

**6. An `open` row whose victim is a third party across the
RDP or WebRTC boundary is not written into this public plan.** It
is reported to the operator in the step's hand-back, named in this
file only as "one gateway row, held, reported", and lands with its
fix in phase 3 or 4 -- the shape phase 1 used, where #815 carried
the finding and the fix in one pull request. Every other `open`
row publishes in full, including the exploitation path.

The asymmetry is deliberate and is the decision most likely to be
argued with. The counter-argument is good: ryll is open source, so
the code *is* the disclosure, and a row saying "field X is
unchecked" tells an attacker who has read `channels/display.rs`
nothing new. For client-side rows that argument wins outright,
which is why they publish -- the victim is the operator of a ryll
that chose to connect to a hostile server, the blast radius is
their own process, and a published row is how the fix gets
reviewed. It stops winning at the gateway boundary, because there
the victim is a third party who never chose to trust the guest,
cannot see ryll's logs, and has no way to act on a disclosure. The
repository has the precedent in the other direction too: the RDP
frontend's phase 7 findings are held unpushed pending an upstream
reply. If no gateway row turns up, this decision costs nothing.

**7. The steps run sequentially, not in parallel.** Every
inventory step appends a section to this one file, so running two
at once buys nothing but a merge conflict. Step 2f depends on all
of 2a-2e.

**8. The inventory asks "how far from here" for every row, in its
own column.** The master plan's framing is that the question is
not "is it parsed safely" but "what does the value do after it is
stored, and how far from here does that happen". That is the
column that makes the table worth writing: the playback finding
was only serious because the channel count crossed a thread
boundary into a real-time callback, and a row that records
"sized a `Vec` three functions away on another thread" is
actionable where "unchecked `u32`" is not.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | Inventory the `display` channel's server-chosen values. Read `shakenfist-spice-renderer/src/channels/display.rs` (6,347 lines, 31 server message arms covering 33 verbs), `shakenfist-spice-renderer/src/surface_mirror.rs`, and `shakenfist-spice-renderer/src/display/` including `clip.rs`. For every arm, list each wire field that is stored into channel state or used to size, divide, index or allocate, and give it a verdict per decision 2 with a `file:line`. The existing bounds to verify are *applied* and not merely defined: `MAX_SURFACE_PIXELS` and `MAX_SURFACE_DIMENSION`, `MAX_SURFACE_ID` and `MAX_TOTAL_SURFACE_PIXELS` (`surface_mirror.rs:33,42`), `MAX_CLIP_RECTS` (`display/clip.rs:41`), and `MAX_CONCURRENT_STREAMS` with its `streams_rejected_total` counter (`display.rs:1792-1808`) -- note that last one bounds the *count* of streams, not any stream's geometry, so stream and clip geometry is a separate question from it. Pay particular attention to `STREAM_CREATE`, `STREAM_CLIP`, `STREAM_DATA_SIZED`, `SURFACE_CREATE`, `MONITORS_CONFIG` and `INVALIDATE_LIST`, and to the stream id and surface id used as map keys. Fill the "how far from here" column per decision 8. Append one `### Display` section to the inventory in `docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md`. **Change no code**, not even an obvious one-line bound -- phase 3 owns every fix. Read `STYLEGUIDE.md`'s "Server-chosen values" section first; it is the convention the verdicts are measured against |
| 2b | high | opus | none | Inventory the `main` channel and the `vd_agent` messages tunnelled through it. Read `shakenfist-spice-renderer/src/channels/main_channel.rs` (3,929 lines, 13 server arms), `shakenfist-spice-renderer/src/channels/agent_queue.rs`, `shakenfist-spice-protocol/src/messages/main.rs`, `vd_agent.rs` and `agent_stream.rs`. Cover `INIT` (the agent token count, the multimedia time, the display sizes), `CHANNELS_LIST`, `MOUSE_MODE`, `MULTI_MEDIA_TIME`, `AGENT_CONNECTED_TOKENS`, `AGENT_TOKEN`, `AGENT_DATA` and `DISCONNECTING`, then every `VD_AGENT_*` sub-message inside `AGENT_DATA`: `MONITORS_CONFIG` (monitor count and per-monitor geometry), `ANNOUNCE_CAPABILITIES`, `CLIPBOARD`, `CLIPBOARD_GRAB`, `CLIPBOARD_REQUEST`, `REPLY`, `ERROR`. Known bounds to verify are applied: `MAX_CLIPBOARD_DATA_SIZE` (100 MiB) and `MAX_AGENT_MESSAGE_SIZE` at `shakenfist-spice-protocol/src/messages/agent_stream.rs:46-53`, and `VD_AGENT_MAX_DATA_SIZE`. Two specific questions to resolve and record: (i) does the agent token accounting let a server-chosen token count drive an unbounded queue in `agent_queue.rs`; (ii) is the notification store in `ryll/src/notifications.rs` capped, given `main_channel.rs:1227-1250` pushes one `NotificationEntry` per `NOTIFY` with no limit visible at the push site -- decision 5 says the store is in scope even though the log volume is not. The guest clipboard at `main_channel.rs:2105` is held by the master plan's open question 4: record it as a row with that pointer and do not design anything. Append one `### Main and vd_agent` section. **Change no code** |
| 2c | medium | opus | none | Inventory `cursor`, `inputs` and the rest of `playback`. Read `shakenfist-spice-renderer/src/channels/cursor.rs` (11 arms), `inputs.rs` (6 arms) and `playback.rs` (10 arms), plus `shakenfist-spice-protocol/src/messages/cursor.rs`, `inputs.rs` and `playback.rs`. For cursor, the interesting arms are `INIT`, `SET`, `MOVE`, `TRAIL`, `INVALIDATE_ONE` and the cursor cache: a server-chosen cache index and a server-chosen cursor width, height and hotspot all reach an allocation or an index. For inputs, `INIT` and `KEY_MODIFIERS`. For playback, everything phase 1 did not do: `MODE`, `LATENCY`, `VOLUME`, `MUTE`, `STOP`, and the `DATA` arm's own fields. Three things are already settled and must be recorded as such rather than re-litigated: `START`'s channel count and frequency are `bounded` by `PlaybackStart::playable` (`shakenfist-spice-protocol/src/messages/playback.rs:72-75`); `format` is `narrow` for the reasons in decision 4 of this plan, which the row should cite; and `PLAYBACK_VOLUME` is recorded for bug reports and never applied, with ryll's own `VolumeControl` clamping to 0-100 -- confirm both halves of that in `channels/volume.rs` and record it, because the master plan asserts it. Append one `### Cursor, inputs and playback` section. **Change no code** |
| 2d | high | opus | none | Inventory `usbredir`, `webdav`, the message verbs they carry, the arms every channel shares, and the link handshake. Read `shakenfist-spice-renderer/src/channels/usbredir.rs` and `webdav.rs`, `shakenfist-spice-renderer/src/webdav/`, the `shakenfist-spice-usbredir` crate, and `shakenfist-spice-protocol/src/link.rs`. Note before you start: there is no `port` or `spicevmc` channel in ryll -- `session.rs:1310-1313` links `Port`, `Record`, `Tunnel` and `Smartcard` as `Skip("not supported")`, so `spicevmc_server::DATA`/`COMPRESSED_DATA` and `port_server::INIT`/`EVENT` are arms of these two channels and nothing else. Cover: the LZ4 decompression of `COMPRESSED_DATA` (a server-chosen uncompressed size is the classic decompression bomb -- find the cap or report its absence), the usbredir device and endpoint indices that select into ryll's device tables, the usbredir hello version string (already sanitised at `channels/usbredir.rs:1126`), and webdav's HTTP framing. Then the arms every channel shares: `PING` (id and timestamp), `SET_ACK` (generation and window -- a server-chosen ack window that sizes anything is a row), `NOTIFY` (one row, pointing at phase 1), and `DISCONNECTING`. Then the link handshake in `link.rs`: `num_common_caps`, `num_channel_caps` and `caps_offset` are read at `link.rs:287-302` and bounded by `MAX_CAP_WORDS` -- verify that and the `sub_reader` offset arithmetic. Append one `### usbredir, webdav, shared arms and the handshake` section. **Change no code** |
| 2e | high | opus | none | Inventory the text half: every server-supplied string that reaches a log, a UI label, a snapshot, a bug report or a third party, across all channels. Phase 1 swept `from_utf8_lossy` and that grep is confirmed clean, so this step's job is the text it does *not* find: a field a parser stores as a `String` or `&str` by any other route. Grep the four crates for `String::from_utf8`, `str::from_utf8`, `from_utf8_unchecked`, `to_string_lossy`, `CStr`, and every struct field of type `String` or `Cow<str>` in `shakenfist-spice-protocol/src/messages/` and `link.rs`, then for each ask where the value came from and where it goes. Apply decision 2's verdicts, where `bounded` means "passed through `shakenfist_spice_protocol::text::sanitise_untrusted` before it is rendered". Read `STYLEGUIDE.md:357-383` ("Server-supplied text") first, including its stated exception for `shakenfist-spice-usbredir`, which cannot depend on the protocol crate. Record, as `narrow` with the reasoning from decision 3 of this plan, the two deprecated character ranges that decision names (`U+FFF9`-`U+FFFB` and `U+E0001`); do not widen `is_refused`. Also check the capture and bug-report paths: `STYLEGUIDE.md` says a capture that records message bytes verbatim is not rendering them and does not sanitise, so confirm the bug report renders only sanitised text and record where it does not. Append one `### Server-supplied text` section. **Change no code** |
| 2f | high | opus | none | Assemble. Merge the five sections written by steps 2a-2e into one table in `docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md` under a single `## The inventory` heading, keeping the per-channel subsections as the table's row groups, and deduplicate the rows that appear in more than one section (`NOTIFY` is handled by seven channels and is one row, not seven). Then write three things the later phases consume: (i) a verdict count -- how many `bounded`, `narrow`, `open` -- which is the number the whole phase exists to produce; (ii) a *Worklist for phase 3* section listing each `open` row in the order it should be closed, each naming the refusal site (the arm, by `file:line`), the predicate's home in the protocol crate, and the snapshot counter name it will need, following the `PlaybackStart::playable` / `starts_refused` pattern; (iii) a *What phase 5's guard has to catch* section, one line per `open` row, phrased as the property a handler-level fuzz or property target would assert -- do not design the guard, which is phase 5's and depends on its open questions 1 and 2. Finally, state in one sentence whether the inventory means "three or thirty", which is the master plan's own question for this phase. **Change no code** |

## Risks and mitigations

* **A sub-agent fixes something.** The single most likely failure:
  a step finds a missing bound in a 30-line arm and closes it,
  because that is the obvious thing to do. Every brief says
  "change no code" in bold. Mitigation: the management session
  runs `git diff --name-only develop` after every step and
  rejects the step if it names anything outside `docs/plans/`.
  That is a done-criterion below, not a habit.
* **The sweep rationalises.** "Probably fine" rows get written as
  `narrow` because `open` implies work. Mitigation: decision 2
  gives `narrow` a burden of proof -- the cell must name the uses
  that make the value harmless -- and the management session
  spot-checks three `narrow` rows per step against the cited
  lines. A `narrow` row whose cell only restates the type is sent
  back.
* **The inventory is wrong in the quiet direction and nobody
  notices.** A missed field reads exactly like a field that was
  judged safe. Mitigation: coverage is measured mechanically, not
  claimed. The done criteria below count the dispatch arms in each
  channel and require that the inventory account for every one,
  including the arms whose answer is "this arm stores nothing".
* **Rows go stale between this phase and phase 3.** Other work
  lands on `develop` meanwhile; `display.rs` is under active
  change by the app-split and stream-caps plans. Mitigation: every
  row cites `file:line` *and* the inventory records the `develop`
  commit it was measured at, so phase 3 can re-anchor with a grep
  rather than guessing whether a line moved or a check appeared.
* **The gateway hold (decision 6) swallows a row.** A held row
  that is only in a hand-back message is a row that can be
  forgotten. Mitigation: this file names the count of held rows
  even though it does not describe them, and `plan-blockers`
  records the hold against this plan so the session-start scan
  reports it.

## Definition of done

* Every server message arm in every linked channel is accounted
  for in the inventory, including the arms that store nothing.
  This command prints the arm count per channel, and each
  channel's row group accounts for that many arms:

  ```
  P='^\s+[a-z_]+_server::[A-Z_0-9]+( \| [a-z_]+_server::[A-Z_0-9]+)* =>'
  for f in main_channel display cursor inputs playback usbredir webdav; do
      printf '%s: ' "$f"
      grep -cE "$P" shakenfist-spice-renderer/src/channels/$f.rs
  done
  ```

  The alternation in that pattern is load-bearing: without it the
  two-verb arms are missed, which is how this plan's first draft
  came to understate display by two arms. Measured on `cc7c7f6`
  the counts are main 13, display 31, cursor 11, inputs 6,
  playback 10, webdav 6, usbredir 5: 82 arms covering 85 message
  verbs, because three arms match two verbs each. If the count has
  moved when the phase runs, the new count is what must be
  accounted for, and the inventory says so.
* Every row has a verdict from exactly the vocabulary in decision
  2, and a citation of the form `path:line`. This command prints
  nothing:

  ```
  awk '/^### /{ins=1} /^## /{ins=0}
       ins && /^\| / && $0 !~ /^\| *Message *\|/ && $0 !~ /^\|[-: ]*\|[-: |]*$/ {
           n++
           if ($0 !~ /\| (bounded|narrow|open) \|/ ||
               $0 !~ /[A-Za-z0-9_\/.-]+\.(rs|md|toml|yaml|sh):[0-9]+/) {
               bad++; print "BAD: " substr($0, 1, 120)
           }
       }
       END { printf "rows=%d bad=%d\n", n, bad }' \
      docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md
  ```

  It must print `bad=0`. The guard on `## ` is what keeps the step
  table and this file's own prose out of the count; an earlier
  spelling of this check matched the step table and reported five
  false positives.
* No row's verdict cell is `narrow` with nothing but a type name
  as its justification. Checked by reading, on three rows per
  step, against the cited lines.
* The inventory states the `develop` commit it was measured at,
  and the verdict counts: *N* `bounded`, *N* `narrow`, *N* `open`.
* A *Worklist for phase 3* section exists and has one entry per
  `open` row, each naming an arm by `file:line`, a predicate name
  and a counter name. If there are no `open` rows, the section
  says so in one sentence and phase 3 closes on that -- the master
  plan already provides for a clean inventory being a real result.
* A *What phase 5's guard has to catch* section exists with one
  line per `open` row.
* `git diff --name-only develop` lists only
  `docs/plans/PLAN-untrusted-value-sweep.md`,
  `docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md`
  and `docs/plans/index.md`. No `.rs` file, no `Cargo.toml`, no
  `docs/` page outside `docs/plans/`.
* The master plan's *Future work* carries the three items this
  phase deferred: the two deprecated character ranges (decision
  3), the `format`/`MODE` audio-correctness question (decision 4),
  and the `NOTIFY` log-volume pointer to #436 (decision 5). Step
  2f writes these; the two survey corrections, the phase 1
  `Complete`/`f452676` row and the phase 2 link are already in
  place from the planning commits.
* The master plan's invisible-character question is marked
  answered in its phase 2 section, with decision 3's answer. Step
  2f writes this.
* `docs/plans/index.md`'s row for this plan links this phase file
  and its description reflects what the survey found.
* `pre-commit run --all-files` passes.
* No code changed, so `make test` is not a criterion for this
  phase. It is run once at the end anyway, to prove the tree is
  the tree.

## The inventory

Measured on `develop` at `cc7c7f6`, the base of this phase's
branch. No code is changed by this phase.

**Verdict counts: 77 `bounded`, 134 `narrow`, 12 `open`, over 223
rows.** Steps 2a-2e wrote 255 rows in five sections and assembly
merged 32 of them. Most of that is one cause: every channel
dispatches `PING`, `SET_ACK` and `NOTIFY`, and an unknown opcode,
so step 2d inventoried those arms once as the brief directed while
steps 2a-2c each inventoried their own channel's copy. Those 40
rows become the 11 in *Shared arms* below. The other three merges
are findings written up twice from different ends: the guest
clipboard's content reaching the host clipboard (step 2b's row and
step 2e's), `MainInit::session_id` (step 2b's row for the field and
step 2d's for the use it is put to in the link header), and the
usbredir hello's version string (step 2d's and step 2e's). Nothing
else appears twice. A value with two destinations and two verdicts
-- webdav's request path, `bounded` into the filesystem and `open`
into a log -- is two rows on purpose, because under decision 2 a
verdict is a property of a use and not of a field.

**Arm accounting.** The arm-count command in the *Definition of
done* still prints what it printed for the steps, and every arm is
still accounted for; the shared three per channel are now accounted
for once, in the group that holds them:

| Channel | Arms | In the channel's group | In *Shared arms* |
|---------|------|------------------------|------------------|
| `display` | 31 | 28 | 3 |
| `main` | 13 | 10 | 3 |
| `cursor` | 11 | 8 | 3 |
| `inputs` | 6 | 3 | 3 |
| `playback` | 10 | 7 | 3 |
| `usbredir` | 5 | 2 | 3 |
| `webdav` | 6 | 3 | 3 |
| **Total** | **82** | **61** | **21** |

The 82 arms cover 85 message verbs, because three arms match two
verbs each. The `_` unknown-opcode arm is outside that count, as
the command's pattern cannot match it, and is a shared row.

### Shared arms

Every channel dispatches the three arms in this group, and every
channel falls back to the same `_` arm, so these rows are written
once for all seven rather than once per channel. The two framing
values at the top of the group are here for the same reason: they
are read in every channel's receive loop, from the same six-byte
mini header, before any arm is chosen. Where a channel's treatment
of a field genuinely differs, the row says which channels differ
and how, rather than asserting one behaviour for seven.

**One brief correction: `DISCONNECTING` is not a shared arm.** Only
the main channel handles it (`main_channel.rs:1263`, step 2b's row).
`spicevmc_server` does not name the opcode at all, so on usbredir and
webdav -- and on display, cursor, inputs and playback -- a
`DISCONNECTING` reaches the `_` arm and is counted and hex-dumped
once. It is therefore not a shared row.

**The shared arms, and what they do.** `PING`'s id and timestamp
are echoed into the `PONG` and logged, and no channel does arithmetic
on the timestamp: the `last_ping_recv_ts_secs` in every snapshot is
ryll's own `traffic.elapsed()`, not the server's value
(`usbredir.rs:302`, `webdav.rs:337`). The padding `Ping::read`
consumes is skipped rather than copied, and no channel reads
`padding_len`. `SET_ACK`'s generation is echoed in the `ACK_SYNC` and
its window decides when an empty six-byte `ACK` goes out; a window of
1 buys a 1:1 ACK ratio with no allocation behind it, which is the
answer display, cursor, playback, usbredir and webdav all gave, and
main and inputs do not even store the pair. `NOTIFY` is one row,
closed by phase 1: `message_len` is refused above
`NOTIFY_MAX_MESSAGE_LEN` in the reader and the text is sanitised in
`Notify::message_text`, so a channel cannot forget to, and the entry
lands in the store step 2b found capped at 500 with a 30-second
duplicate fold.

Two shared transport values belong with them, because they are read
in the same loop and are server-chosen in exactly the same way. The
mini header's `message_size` is refused above `MAX_MESSAGE_BODY`
before the body is buffered, but `MAX_MESSAGE_BODY` is
`MAX_IMAGE_PIXELS * 4 + 1 MiB` = 257 MiB -- a cap sized for the
display channel's largest uncompressed pixmap, applied unchanged to a
channel whose largest legitimate message is a 16 MiB usbredir packet
or a 65545-byte mux frame. And the header's `message_type` reaches two
maps, both of which a hostile enumeration would otherwise grow: the
opcode counters stop at 64 distinct keys and the unknown-opcode
hex-dump log stops at 64 distinct opcodes per channel.

A detail that is not a row because no server value drives it: both
channels compare `message_count - last_ack` with the ack window on
`u32`s, and `message_count` wraps after 2^32 messages, at which point
the subtraction underflows -- a panic in a debug build, a spuriously
large difference and one extra `ACK` in a release build. It needs
about 25 GB of minimum-size messages to reach.

| Message | Field | What it reaches | Verdict | Evidence |
|---------|-------|-----------------|---------|----------|
| any message, every channel | `message_size` (mini header `u32`) | The channel's `ReceiveBuffer`, which accumulates until the whole body has arrived. Refused above `MAX_MESSAGE_BODY` when the six-byte header is read, so at most one 64 KiB read lands before the channel errors out. The cap is 257 MiB, sized for the display channel's largest pixmap, and the same number governs a channel whose largest real message is 16 MiB (usbredir) or 65545 bytes (webdav): a server can hold that much per channel by declaring a large body and dribbling it. Rate, not value: issue #436 | bounded | `shakenfist-spice-protocol/src/messages/common.rs:484-493`, cap `shakenfist-spice-renderer/src/channels/mod.rs:59`, used `usbredir.rs:243`, `webdav.rs:278`, `display.rs:1398`, `playback.rs:1075`, `main_channel.rs:941` |
| any message, every channel | `message_type` (`u16`) | Two maps and a log. `OpcodeCounters::record_recv` folds an unnamed opcode into the unknown fields rather than adding a key, and stops at 64 distinct keys; `log_unknown_once` hex-dumps the first occurrence per `(channel, opcode)` and stops recording after 64 distinct opcodes per channel. Neither grows under enumeration | bounded | `shakenfist-spice-renderer/src/opcode_counters.rs:55`, `:145-150`; `shakenfist-spice-protocol/src/logging.rs:147`, `:178` |
| `PING` | `id`, `timestamp` | Copied straight into the `PONG` payload sent back to the same server, plus one verbose log line. Neither is stored and no arithmetic touches either; the snapshot's ping timestamp is ryll's own `traffic.elapsed()`. Identical in all seven channels | narrow | `main_channel.rs:1183-1197`, `display.rs:1634-1652`, `cursor.rs:432-450`, `inputs.rs:614-634`, `playback.rs:1122-1132`, `usbredir.rs:300-315`, `webdav.rs:335-350`; `Ping::pong` `shakenfist-spice-protocol/src/messages/common.rs:75` |
| `PING` | trailing padding (body remainder) | `Ping::read` advances the reader over it and records only its length; no channel reads `padding_len`, and the bytes are never copied. Its size is bounded by the framing row above | narrow | `shakenfist-spice-protocol/src/messages/common.rs:84-92` |
| `SET_ACK` | `generation` | Stored on the channel and echoed verbatim in the `ACK_SYNC` reply to the same server. No arithmetic anywhere. Display and cursor also copy it into their snapshots; main and inputs store nothing and only echo | narrow | `display.rs:1623`, `:1628-1632`; `cursor.rs:421`, `:426-429`; `playback.rs:1113-1116`; `usbredir.rs:283-298` (the assignment at `:291`); `webdav.rs:318-333` (at `:326`); echo-only `main_channel.rs:1209-1225`, `inputs.rs:596-613` |
| `SET_ACK` | `window` | Stored, then used only in `message_count - last_ack >= window`, which decides when an empty six-byte `ACK` is sent. A window of 1 is one ACK per inbound message, a 1:1 ratio with nothing allocated behind it; zero disables acking entirely, and the interval ring it feeds on display is capped at 32. Main and inputs keep neither field, so the variation is in what the channel stores, not in what the value can do | narrow | `display.rs:1624`, applied `:1411-1415`, ring cap `:258-271`; `cursor.rs:422`, applied `:274-276`; `playback.rs:1113-1116`, applied `:1097-1101`; `usbredir.rs:292`, applied `:250`; `webdav.rs:327`, applied `:285`; not stored `main_channel.rs:1209-1225`, `inputs.rs:596-613` |
| `NOTIFY` | `message` (up to 64 KiB), through `message_text()` | Four destinations, and the accessor is before all four: a `warn!` or `info!` per message in the channel, a `NotificationEntry` in the host store, the egui notifications panel, and `notifications.json` in every bug-report zip. `message_len` is refused above `NOTIFY_MAX_MESSAGE_LEN` before the text is copied, and the text is sanitised once in the protocol crate, so no channel can forget. This is phase 1's row | bounded | cap `shakenfist-spice-protocol/src/messages/common.rs:200`, `:280-287`; accessor `:255-265`; the seven callers at `main_channel.rs:1230`, `display.rs:1657`, `cursor.rs:455`, `inputs.rs:637-638`, `playback.rs:1136`, `usbredir.rs:317-320`, `webdav.rs:352-355`; store `ryll/src/notifications.rs:34` |
| `NOTIFY` | `what` (`u32`), `severity`, `visibility` | `what` is stored on the entry's `NotificationSource::Spice`, rendered as a number, and joins the store's dedup key, so a server varying it defeats the fold -- which costs entries up to the 500 cap and nothing beyond it. `severity_kind` maps every value with an Info default and only picks a log level; `visibility_kind` returns an `Option` that sets a UI flag | narrow | `shakenfist-spice-protocol/src/messages/common.rs:234-245`; `main_channel.rs:1229`, `:1251-1254`, `:1257`; `display.rs:1656`, `:1678-1690`; `cursor.rs:454`, `:476-486`; `inputs.rs:636-682`; `playback.rs:1135-1167`; `usbredir.rs:317-351`; `webdav.rs:352-384`; dedup key `ryll/src/notifications.rs:86-89` |
| `NOTIFY` | the entry pushed per message (the store, decision 5) | One `NotificationEntry` is pushed per `NOTIFY` with no limit at the push site, but every frontend's push lands in the same ring, which evicts from the front at 500 entries and folds a duplicate within 30 seconds into the existing entry instead of adding one. With the 64 KiB text cap, the store's worst case is bounded in bytes as well as in entries | bounded | cap `ryll/src/notifications.rs:34`, eviction `:107-110`, dedup `:76-103`; pushes at `main_channel.rs:1249-1260`, `shakenfist-spice-renderer/src/session.rs:1118`, `ryll/src/web/notifications.rs:43` |
| `NOTIFY` (capture half) | `message`, the raw bytes | The verbatim wire bytes of the whole message in `traffic.pcap` inside every bug-report zip. A capture records bytes and renders nothing, which `STYLEGUIDE.md`'s "Server-supplied text" section exempts by name; the raw field is kept on the struct precisely so a reader can see what arrived | narrow | field `shakenfist-spice-protocol/src/messages/common.rs:224`, written as binary pcap records by `ryll/src/bugreport.rs:188` |
| unknown opcode (`_` arm, every channel) | whole payload | Stores nothing, and two caps keep an enumeration from growing anything: the interned warn-once keys stop at `UNKNOWN_OPCODE_CAP_PER_CHANNEL` distinct opcodes per channel and `OpcodeCounters` folds unnamed opcodes together rather than adding a key each. What is rendered is a `debug!` hex dump per 16 bytes, once per opcode per channel, whose printable column admits only `0x20`-`0x7e` and writes `.` for every other byte -- so the one generic path that turns arbitrary server bytes into characters cannot carry a newline, an escape or a bidi override | bounded | `main_channel.rs:1400-1404`, `cursor.rs:490-494`, `inputs.rs:684-688`, `playback.rs:1378-1381`; caps `shakenfist-spice-protocol/src/logging.rs:169-184`, `:196`; printable column `:294-300` |

### Display

Measured on `develop` at `cc7c7f6`, the base of this phase's branch;
no code is changed by this step.

**Arm count.** The command in this step's brief prints 29, but that
grep matches only arms whose pattern is a single verb. It cannot
match either of the two-verb arms, because the alternation puts
` |` where the pattern needs ` =>`:

```
display_server::INVAL_PALETTE | display_server::INVAL_ALL_PALETTES => {
display_server::STREAM_DATA | display_server::STREAM_DATA_SIZED => {
```

at `display.rs:1741` and `display.rs:1915`. The dispatch therefore
has **31 arms covering 33 message verbs**, plus the `_`
unknown-opcode arm. All 31 are accounted for: 28 in this group,
and the shared `PING`, `SET_ACK` and `NOTIFY` arms in *Shared
arms* above, which also holds the `_` arm. Widening
the alternation in the pattern prints 31:

```
grep -cE '^\s+[a-z_]+_server::[A-Z_0-9]+( \| [a-z_]+_server::[A-Z_0-9]+)* =>' \
    shakenfist-spice-renderer/src/channels/display.rs
```

**Gateway rows (decision 6): none.** No display wire value is
re-emitted to an RDP or WebRTC client. Both gateways read pixels
from the surface mirror and re-encode them, and the RDP desktop
size is derived from the mirror's already-clamped surface
(`shakenfist-spice-rdp/src/display.rs:694-715`), so nothing the
display channel parses crosses the boundary unvalidated. Zero rows
are held.

**The four named bounds are applied, not merely defined.**
`MAX_SURFACE_ID` and `MAX_TOTAL_SURFACE_PIXELS` are applied in
`refusal` (`surface_mirror.rs:454` and `:458`), which both
`SurfaceMirror::admits` (`:322`) and `SurfaceLedger::admit`
(`:541`) call before `DisplaySurface::new` allocates.
`MAX_SURFACE_DIMENSION` and `MAX_SURFACE_PIXELS` are applied in
`DisplaySurface::clamped_size` (`display/surface.rs:54` and `:61`),
called from `new` at `:70` before the pixel `Vec` is built at
`:87`. `MAX_CLIP_RECTS` is applied twice in `clip_area`, on the
distinct rectangles at `display/clip.rs:82` and on their union at
`:169`, before any draw is emitted. `MAX_CONCURRENT_STREAMS` is
applied at `display.rs:1791`, before `video::for_stream` builds a
decoder, with `streams_rejected_total` at `:1792`.

As the brief warns, `MAX_CONCURRENT_STREAMS` says nothing about
geometry, and stream geometry turns out not to need it: a stream's
`dest` rect is bounded where it lands, by `crop_frame_to_dest`'s
`min` (`display.rs:484-485`) and by the mirror's clamps. The real
gap in the stream path is that `STREAM_CLIP` is parsed and
discarded, so a stream's clip is never applied at all — a
correctness gap, not a boundary one.

| Message | Field | What it reaches | Verdict | Evidence |
|---------|-------|-----------------|---------|----------|
| `SURFACE_CREATE` | `surface_id` | Two hops: the `SurfaceCreated` event key, and from there a `HashMap` key in the mirror and the ledger, one task away over the event bus. Refused at or above 1024 before any surface is inserted | bounded | `surface_mirror.rs:454`, reached from `display.rs:1450-1489` |
| `SURFACE_CREATE` | `width`, `height` | Same two hops, then `DisplaySurface::new`'s pixel `Vec`. Each side is capped to 16384 and the height again so the surface stays within 64 Mi pixels, and the create is refused outright if it would take the mirror past twice that across all surfaces | bounded | `display/surface.rs:54`, `:61`; `surface_mirror.rs:458` |
| `SURFACE_CREATE` | `width`, `height` (second use) | Also published raw, unclamped, to `PrimarySurfaceSize` for channel 0 surface 0, where the main channel compares them with the size ryll asked the guest for and logs them. No arithmetic, no allocation | narrow | `display.rs:1472`, consumed at `main_channel.rs:1690` and `:1765` |
| `SURFACE_CREATE` | `format` | One `info!` and one verbose `log_detail`. ryll decodes only 32-bit surfaces and never reads this field again, so no value selects a code path | narrow | `display.rs:1452-1468` |
| `SURFACE_CREATE` | `flags` | As `format`: logged and nowhere else, so the PRIMARY bit does not select anything | narrow | `display.rs:1452-1468` |
| `SURFACE_DESTROY` | `surface_id` | One hop to a `SurfaceDestroyed` event, then a `HashMap::remove` key in the mirror and the ledger. An id not held reports `UnknownSurface`; a remove cannot allocate or index | narrow | `display.rs:1486-1502`, `surface_mirror.rs:147` |
| `COPY_BITS`, `DRAW_FILL`, `DRAW_OPAQUE`, `DRAW_COPY`, `DRAW_BLEND`, `DRAW_BLACKNESS`, `DRAW_WHITENESS`, `DRAW_INVERS`, `DRAW_TRANSPARENT`, `DRAW_ALPHA_BLEND` (shared `DrawBase`) | `surface_id` | Carried on every draw event to the mirror, one task away. The non-image draws (`FillRect`, `CopyBits`, `Invert`) only look the key up and report `UnknownSurface` on a miss; `ImageReady` is the one variant that may auto-create, and that path goes through the same id refusal | bounded | `surface_mirror.rs:176-184` and `:454`; miss paths at `surface_mirror.rs:265`, `:286`, `:300` |
| the same ten arms (shared `DrawBase`) | `bbox` (four `i32` edges, read as `u32`) | The draw's destination rect: used as `dest` for the clip reduction in the same function, then clamped to the surface inside the mirror's op. Every edge is re-derived against the surface's own size before a pixel is touched | bounded | `display.rs:442-449` (`ltrb`), `display/clip.rs:108-119`, `display/surface.rs:108`, `:458` |
| the same ten arms (shared `DrawBase`) | `clip.clip_type`, `clip.rects` (`u32` count then 16 bytes each) | The rect list is bounded at parse time against the bytes left in the body, then reduced to at most 1024 disjoint rectangles inside the destination, or the whole draw is skipped as too complex. A million duplicate full-size rects cost one entry | bounded | parse bound `shakenfist-spice-protocol/src/messages/display.rs:92`; applied `display/clip.rs:82`, `:169`; skip at `display.rs:551-566` |
| `COPY_BITS` | `src_pos.x`, `src_pos.y` (`i32`) | Negatives clamp to 0 at the decoder, then the source rect is shrunk edge by edge against the surface before `copy_subrect` reads a byte | bounded | `display.rs:652-653`, applied `display/surface.rs:213-250` |
| `DRAW_FILL` | `rop_descriptor` | A `match` against `OP_PUT`; anything else is a `warn_once!` and a skip | narrow | `display.rs:581-585`, `:3094-3100` |
| `DRAW_FILL` | `brush` colour (`u32`) | Three bytes become the RGBA the mirror fills with; the fourth is forced to 0xff. No value sizes or indexes anything | narrow | `display.rs:587-600` |
| `DRAW_FILL` | `mask.flags`, `mask.bitmap_offset` | Only tested for non-zero, to fire a `warn_once!` saying the fill is painted unmasked. The mask bitmap is never read | narrow | `display.rs:593`, `:3117-3123` |
| `DRAW_OPAQUE` | `rop_descriptor` | As `DRAW_FILL`'s: matched against `OP_PUT`, else skipped | narrow | `display.rs:3260-3268` |
| `DRAW_OPAQUE`, `DRAW_TRANSPARENT`, `DRAW_ALPHA_BLEND` | `src_bitmap` offset (`u32`) | Used as an index into the message body one function away, to find the `ImageDescriptor`. Refused unless the descriptor's 18 bytes fit within the body from that offset, so the slice that follows is in range | bounded | `display.rs:2416-2420` |
| `DRAW_OPAQUE`, `DRAW_TRANSPARENT`, `DRAW_ALPHA_BLEND` | `src_area` edges | The crop rect applied to the decoded image two functions away. Each edge is clamped to the decoded image's own width and height before any copy | bounded | `display.rs:2991-3010` |
| `DRAW_COPY`, `DRAW_BLEND` | `src_bitmap` offset (`u32`) | Resolved by the protocol crate into a sub-reader over the body, bounded by the next pointer or the body's end; a pointer into the fixed fields is refused by name | bounded | `shakenfist-spice-protocol/src/messages/display.rs:831-846`, called from `display.rs:2351` |
| `DRAW_COPY`, `DRAW_BLEND` | `src_area` edges | As the other image arms': the crop is clamped to the decoded image | bounded | `display.rs:2991-3010` |
| `DRAW_COPY`, `DRAW_BLEND` | `scale_mode`, `mask.flags`, `mask.pos`, `mask.bitmap_offset` | Parsed through and used only in a verbose `debug!`. ryll does not scale and does not read the mask bitmap, so no value picks a path | narrow | `display.rs:2317-2331` |
| `DRAW_BLEND` | `rop_descriptor` | Matched against `OP_PUT`, else a `warn_once!` and a skip | narrow | `display.rs:684-690`, `:3296-3304` |
| `DRAW_BLACKNESS` | `mask.flags`, `mask.bitmap_offset` | Non-zero only fires a `warn_once!`; the colour is ryll's constant black | narrow | `display.rs:625-631`, `:3154-3159` |
| `DRAW_WHITENESS` | `mask.flags`, `mask.bitmap_offset` | As `DRAW_BLACKNESS`, with ryll's constant white | narrow | `display.rs:625-631`, `:3191-3199` |
| `DRAW_INVERS` | `mask.flags`, `mask.bitmap_offset` | As `DRAW_BLACKNESS`; the arm carries no colour at all | narrow | `display.rs:625-631`, `:3209-3215` |
| `DRAW_TRANSPARENT` | `src_color` (`u32`) | Becomes the chroma key the mirror compares each source pixel's RGB against. A comparand, never an index | narrow | `display.rs:756-797`, `display/surface.rs:329-392` |
| `DRAW_ALPHA_BLEND` | `alpha` (`u8`) | A per-pixel multiplier in the mirror's blend, one task away. Zero is short-circuited to a skip; every other value is arithmetic on bytes | narrow | `display.rs:3343-3345`, `display/surface.rs:393-456` |
| `DRAW_ALPHA_BLEND` | `alpha_flags` (`u16`) | Non-zero only fires a `warn_once!` saying the flags are ignored | narrow | `display.rs:3356-3362` |
| `DRAW_ROP3` | whole payload | Unimplemented: a `warn_once!` and a 64-byte hex dump, once per opcode per session. Nothing is parsed or stored | narrow | `display.rs:1544-1550`, `shakenfist-spice-protocol/src/logging.rs:196` |
| `DRAW_STROKE` | whole payload | As `DRAW_ROP3`: warn once, dump 64 bytes, store nothing | narrow | `display.rs:1552-1558` |
| `DRAW_TEXT` | whole payload | As `DRAW_ROP3`: warn once, dump 64 bytes, store nothing | narrow | `display.rs:1560-1566` |
| `DRAW_COMPOSITE` | whole payload | As `DRAW_ROP3`: warn once, dump 64 bytes, store nothing | narrow | `display.rs:1568-1574` |
| Shared image path (`DRAW_COPY`, `DRAW_BLEND`, `DRAW_OPAQUE`, `DRAW_TRANSPARENT`, `DRAW_ALPHA_BLEND`) | `ImageDescriptor.width`, `.height` | The pixel budget for every decoder, two functions from the arm. `limits::rgba_len` refuses the pair before the pixmap allocation, the GLZ inflate limit, the LZ4 and QUIC decodes, and the cached-image fit check, and `DecompressedImage::new` re-checks the buffer against them | bounded | `display.rs:2525` (pixmap), `:395` (zlib-GLZ limit), `:2781` (from-cache fit), `shakenfist-spice-compression/src/glz.rs:327`, `limits.rs:50-56` |
| Shared image path | `ImageDescriptor.image_type` | `ImageType::from_u8` then a `match` with a `None` arm that warns once; six of the thirteen types are deliberately unimplemented and warn | narrow | `display.rs:2460`, `:2895-2901` |
| Shared image path | `ImageDescriptor.image_id` (`u64`) | A key in the image cache and, for GLZ, in the shared dictionary, which outlive the message and are read by the other display channels. Both are byte-bounded LRUs, so an unbounded spread of ids evicts rather than grows | bounded | `display.rs:2960-2983`, `image_cache.rs:36-40`, `shakenfist-spice-compression/src/glz.rs:109-140` |
| Shared image path | `ImageDescriptor.flags` | Two bits (`CACHE_ME`, `CACHE_REPLACE_ME`) tested to decide whether to insert into the cache; the rest are logged | narrow | `display.rs:2979-2983` |
| Shared image path, `Pixmap` | `BitmapHeader.format` | Refused unless 32-bit BGRX or RGBA, before any row is read | bounded | `display.rs:2507-2514` |
| Shared image path, `Pixmap` | `BitmapHeader.stride` | The row pitch for the de-swizzle loop. `stride * height` must not overflow and must fit the pixel data, and `width * 4` must fit the stride, so each row slice is in range | bounded | `display.rs:2536`, `:2550-2552`, `:2571-2580` |
| Shared image path, `Pixmap` | `BitmapHeader.flags` (`TOP_DOWN`) | One bit, read as a bool that picks the row order; both orders stay inside the checked buffer | narrow | `display.rs:2497`, `:2575-2579` |
| Shared image path, `ZLIB_GLZ_RGB` | `glz_data_size` | The exact inflated length of the inner GLZ stream, and the bound the inflate is taken to. Refused if it exceeds the RGBA size the descriptor's dimensions allow plus a quarter, so a zlib bomb cannot inflate past that | bounded | `display.rs:395-396`, `:406` (`take(declared + 1)`) |
| Shared image path, `ZLIB_GLZ_RGB` | `compressed_size` | Only narrows the slice handed to the inflater, with a `min` against the bytes actually present | bounded | `display.rs:2670-2672` |
| Shared image path, `GLZ_RGB` and `ZLIB_GLZ_RGB` | GLZ header `width`, `height` | The output buffer's size, inside the compression crate. `rgba_len` refuses the pair before the `vec![0u8; output_size]` | bounded | `shakenfist-spice-compression/src/glz.rs:327-334` |
| Shared image path, `GLZ_RGB` and `ZLIB_GLZ_RGB` | GLZ header `image_id` | The dictionary key the image is inserted under, and the base from which every cross-image reference's source id is computed. Byte-bounded LRU | bounded | `display.rs:2960`, `shakenfist-spice-compression/src/glz.rs:313-314` |
| Shared image path, `GLZ_RGB` and `ZLIB_GLZ_RGB` | GLZ header `win_head_dist` | The eviction floor: entries older than `image_id - win_head_dist` are dropped. A zero means no eviction, but the dictionary's byte cap still bounds it | bounded | `display.rs:2965-2976`, `shakenfist-spice-compression/src/glz.rs:109-140` |
| Shared image path, `GLZ_RGB` and `ZLIB_GLZ_RGB` | GLZ stream `image_dist` (cross-image reference distance) | **Open.** `source_id = image_id - image_dist` indexes the shared dictionary inside `decompress_glz`, on the display channel's own task. A source id that is in the dictionary, or that the byte cap has tombstoned, resolves at once; an id that was *never* inserted falls to a wait of up to `CROSS_REF_TIMEOUT_MS` (100 ms) **per reference**, with no tombstone to short-circuit it. The reference count in one image is bounded only by the GLZ stream's length (three bytes buys a reference) and by the output pixel budget, so one DRAW_COPY can hold its display channel in 100 ms waits for hours. The code already knows the shape of this: the tombstone branch exists precisely because "a segment-heavy image can carry hundreds of references, each of which would otherwise cost the full CROSS_REF_TIMEOUT_MS", and it covers only the evicted case | open | `shakenfist-spice-compression/src/glz.rs:478` (source id), `:488-506` (the tombstone fast path), `:508-545` (the per-reference wait), loop at `:342`; reached from `display.rs:2624` and `:2673` |
| Shared image path, `GLZ_RGB` and `ZLIB_GLZ_RGB` | GLZ stream `pixel_offset`, `length` | Back-reference source and run length. A self-reference before the image start is refused rather than wrapped, and every copy loop re-checks both cursors against the output and the source each iteration | bounded | `shakenfist-spice-compression/src/glz.rs:440-446`, `:448-474`, `:569-578` |
| Shared image path, `LZ_RGB`, `LZ4`, `JPEG`, `QUIC` | `data_size` of the `BinaryData` wrapper | The length of the compressed stream. Each is either read through `BinaryData::read_data`, which refuses a size past the body, or `min`-ed against the bytes present before the slice | bounded | `display.rs:2743` (LZ4), `:2821` (JPEG), `:2852-2853` (QUIC), `shakenfist-spice-protocol/src/messages/display.rs:712-717` |
| Shared image path, `FROM_CACHE` and `FROM_CACHE_LOSSLESS` | `image_id` with the descriptor's `width`, `height` | The cached buffer is cloned only if `rgba_len(width, height)` equals its length exactly, so a mismatched id cannot pair pixels with the wrong geometry or make every draw copy a large buffer to throw away | bounded | `display.rs:2781-2792` |
| Shared image path | emitted `left`, `top`, `width`, `height` of each `ImageReady` | The crop and clip sub-copies are cut from the decoded buffer and emitted one task away, where `ImageReady` may auto-create a surface sized `left + width` by `top + height`. The saturating adds, the id refusal and the surface clamps bound that; `blit` then returns early for an origin off the surface | bounded | `display.rs:3024-3025`, `surface_mirror.rs:176-200`, `display/surface.rs:108` |
| `MONITORS_CONFIG` | head count (`u16`) | A `Vec::with_capacity`, bounded at parse time against the bytes left in the body, then `heads.len()` in one `info!`. Nothing is stored: ryll's own monitor config comes from the agent, not from here | bounded | `shakenfist-spice-protocol/src/messages/display.rs:1271-1273`, consumed at `display.rs:1578-1601` |
| `MONITORS_CONFIG` | `max_allowed`, and each head's `monitor_id`, `surface_id`, `width`, `height`, `x`, `y`, `flags` | One `info!` line per head and nothing else — no state, no arithmetic. The cost is log volume: the `u16` count admits 65535 lines for one message, which is the `NOTIFY` lever of decision 5 in another place, and belongs with issue #436 | narrow | `display.rs:1586-1599` |
| `MARK` | (no fields) | Stores nothing. Emits `DisplayMark` carrying ryll's own elapsed clock | narrow | `display.rs:1604-1612` |
| `INVALIDATE_LIST` | entry count (`u16`) | A loop bound, nothing more: the loop breaks the moment an entry's 8 id bytes would run past the payload, so the real bound is the body, and each iteration does two `HashMap::remove`s | narrow | `display.rs:1695`, break at `:1701-1703` |
| `INVALIDATE_LIST` | per-entry type byte, `id` (`u64`) | The type byte is skipped unread; the id is a removal key in the image cache and the GLZ dictionary. A remove neither allocates nor indexes | narrow | `display.rs:1700-1710` |
| `INVAL_ALL_PIXMAPS` | (payload unread) | Stores nothing: clears both caches and logs their prior sizes | narrow | `display.rs:1725-1739` |
| `INVAL_PALETTE` / `INVAL_ALL_PALETTES` | (payload unread, both verbs) | Stores nothing. ryll decodes no palette formats, so there is no palette cache; the arm exists to keep the two verbs off the unknown-opcode path (#446) | narrow | `display.rs:1741-1743` |
| `RESET` | (payload unread) | Stores nothing: clears the image cache and the GLZ dictionary | narrow | `display.rs:1745-1749` |
| `STREAM_CREATE` | `id` (`u32`) | The `HashMap` key for a `StreamState` that owns a video decoder costing megabytes. Refused once 16 streams are open, before the decoder is built, and counted; a re-create on a live id replaces rather than grows | bounded | `display.rs:1791-1812`, counter at `:1792` |
| `STREAM_CREATE` | `surface_id` (`u32`) | Stored on the stream, then carried on every `ImageReady` the stream's frames produce, one task away, where it is the mirror's key and goes through the same id refusal as a create | bounded | `display.rs:1869`, `surface_mirror.rs:454` |
| `STREAM_CREATE` | `codec_type` (`u8`) | Selects a decoder through `video::for_stream`, which returns `UnsupportedCodec` for anything but MJPEG and H.264 and the stream is then skipped. Also compared against the two codec constants to pick a duration ring | bounded | `display.rs:1827-1851`, `:2046-2068` |
| `STREAM_CREATE` | `stream_width`, `stream_height` | Stored on the stream, and from there into the channel snapshot, where the GUI stats bar and the control socket's JSON render them as numbers. Nothing sizes, divides or indexes by them: the frame's geometry comes from the decoder and its destination from `dest` | narrow | stored `display.rs:1872-1873`, only use `display.rs:1146-1147`, rendered at `ryll/src/app/ui/stats_bar.rs:254` and `control/protocol.rs:534` |
| `STREAM_CREATE` | `dest` (four `i32` edges, read as `u32`) | Stored, then two arms later becomes the default destination of every `STREAM_DATA` frame: `right - left` and `bottom - top` saturate, feed `crop_frame_to_dest`'s `min` (so an oversized dest crops nothing rather than over-reading), and an empty rect is counted and dropped. `left` and `top` then reach the mirror, where the surface clamps apply | bounded | stored `display.rs:1874-1877`; applied `display.rs:2013-2023`, `:484-485`, `surface_mirror.rs:176-200` |
| `STREAM_CREATE` | `src_width`, `src_height`, `flags`, `stamp` | Parsed and dropped: none is stored, logged or read. No value can reach anything | narrow | struct at `shakenfist-spice-protocol/src/messages/display.rs:1297-1312`, arm reads only the fields at `display.rs:1755-1762` |
| `STREAM_CREATE` | `clip` | Parsed — and bounded at parse time against the body — then dropped unread, like `src_width`. A stream's clip is not applied | narrow | `shakenfist-spice-protocol/src/messages/display.rs:92`, arm at `display.rs:1751-1762` |
| `STREAM_DATA` / `STREAM_DATA_SIZED` | `base.id` (`u32`) | Three `HashMap` lookups in the same arm. A miss is counted as an orphan and the frame dropped; no insert, so it cannot grow the map past the create cap | narrow | `display.rs:1948`, `:2004`, `:2163` |
| `STREAM_DATA` / `STREAM_DATA_SIZED` | `base.multi_media_time` | Stored in the stream's report window, differenced against ryll's mm-clock through `i64` with explicit wrapping, and echoed in the STREAM_REPORT sent back to the same server. Every counter it feeds is `saturating_add` | narrow | `display.rs:1949-1972`, `:3545-3546` |
| `STREAM_DATA` / `STREAM_DATA_SIZED` | frame `data` (`u32` size then bytes) | Borrowed from the body, never copied, and handed to the codec's decoder in the same arm. The size is refused if it runs past the body, the body itself by `MAX_MESSAGE_BODY`, and both decoders size their output with `rgba_len` | bounded | `shakenfist-spice-protocol/src/messages/display.rs:712-717`, `display.rs:1398`, `shakenfist-spice-compression/src/video.rs:470-476` |
| `STREAM_DATA_SIZED` | `dest` (four `i32` edges) | Overrides the stream's stored destination for this frame only, through exactly the same saturating subtraction, `min` crop and mirror clamps | bounded | `display.rs:1919-1923`, `:2013-2023`, `:484-485` |
| `STREAM_DATA_SIZED` | `width`, `height` | Parsed into `StreamDataSizedRef` and then ignored: the arm destructures only `base`, `dest` and `data`, so neither field reaches any code | narrow | struct `shakenfist-spice-protocol/src/messages/display.rs:1443-1449`, arm `display.rs:1919-1937` |
| `STREAM_CLIP` | `id` (`u32`) | One `debug!` and nothing else. Not even looked up | narrow | `display.rs:2172-2177` |
| `STREAM_CLIP` | `clip` | Parsed, bounded at parse time against the body, then dropped with the rest of the message. The stream's clip is never applied, so a server cannot use it to make ryll draw outside the stream's dest either | narrow | `shakenfist-spice-protocol/src/messages/display.rs:92`, `display.rs:2174-2176` |
| `STREAM_DESTROY` | `id` (`u32`) | A `HashMap::remove`; a hit retires the stream into a ring capped at 16, a miss logs. No allocation sized by the id | narrow | `display.rs:2179-2194`, ring cap `display.rs:161` |
| `STREAM_DESTROY_ALL` | (payload unread) | Stores nothing: drains the stream map into the same capped ring | narrow | `display.rs:2196-2214` |
| `STREAM_ACTIVATE_REPORT` | `stream_id` (`u32`) | A `HashMap` lookup; an unknown id warns and returns | narrow | `display.rs:2241-2244`, `:2258-2262` |
| `STREAM_ACTIVATE_REPORT` | `unique_id` (`u32`) | Stored on the stream and echoed verbatim in each STREAM_REPORT to the same server. No arithmetic | narrow | `display.rs:2247`, `:3548` |
| `STREAM_ACTIVATE_REPORT` | `max_window_size` (`u32`) | Stored, then compared against a frame counter to decide when to marshal a 32-byte STREAM_REPORT and flush the socket. The clamp substitutes 5 for zero, and its own comment says why: zero makes `num_frames >= max_window_size` unconditionally true, so a server forces a marshal and a flush per inbound 18-byte `STREAM_DATA`. A window of **1** does exactly the same thing, because `report_num_frames` is already at least 1 when the predicate runs — the clamp is off by one against the behaviour it was written to prevent. Allocates nothing, and the snapshot half is throttled to one publish per 50 ms, so what is left is a 1:1 uplink amplification | open | `display.rs:2231-2241`, clamp `:240-250`, predicate `:219-228`, the clamp's own reasoning `:135-141` |
| `STREAM_ACTIVATE_REPORT` | `timeout_ms` (`u32`) | Stored, then cast to `i32` in the same predicate, where a value above `i32::MAX` would cast negative and fire every frame. Clamped to 100 ms to 60 s before it is stored | bounded | `display.rs:2231-2241`, `:250` |

### Main and vd_agent

Measured on `develop` at `cc7c7f6`, the base of this phase's branch;
no code is changed by this step.

**Arm count.** The command in this step's brief prints 13 for
`main_channel.rs`, and all 13 are accounted for: 10 in this group,
and the shared `PING`, `SET_ACK` and `NOTIFY` arms in *Shared arms*
above, which also holds the `_` unknown-opcode arm. Inside
`AGENT_DATA` the dispatch is a second
`match`, on the vd_agent message type
(`main_channel.rs:1944-2056`): it handles the four clipboard verbs,
`ANNOUNCE_CAPABILITIES` and `REPLY`, and sends every other type to a
`_` debug log, inbound `VD_AGENT_MONITORS_CONFIG` included. The
brief's eighth sub-message does not exist as a message:
`VD_AGENT_ERROR` is the value 2 of `VdAgentReply::error`
(`shakenfist-spice-protocol/src/constants.rs:776`), so it is a field
of `VD_AGENT_REPLY` and has a row as one. Seven sub-message types and
that field are below.

**Gateway rows (decision 6): one, held and reported.** It is
`AGENT_DATA / VD_AGENT_CLIPBOARD`'s `data`, at the point where it
crosses the RDP boundary. The field is named in the table and its
detail went to the operator in this step's hand-back instead of here.
It is the only main-channel value that reaches a third party: no
clipboard path reaches the browser (nothing under `ryll/src/web`
mentions one, and web mode's clipboard is the control socket's, read
by the operator rather than pushed to a client), and a web-mode
notification goes to the host's own store rather than to the browser
(`ryll/src/web/notifications.rs:43`).

**The named bounds are applied, except that one of the three does not
govern anything a server sends.** `MAX_AGENT_MESSAGE_SIZE` (100 MiB
plus 4 KiB) is applied in `AgentReassembler::start_body`
(`shakenfist-spice-protocol/src/messages/agent_stream.rs:227`) before
the `Body` state exists at all, and the body's buffer then grows with
the bytes that arrive rather than from the declared size (`grow`,
`agent_stream.rs:247-253`), so a header costs nothing until the data
behind it does. The reassembler is built with that default at
`main_channel.rs:589`. `MAX_CLIPBOARD_DATA_SIZE` (100 MiB) is the
figure the other is derived from, and it is applied directly only on
the *outbound* paths: the guest's answer to a paste
(`main_channel.rs:2307`), the RDP client's copy
(`shakenfist-spice-rdp/src/clipboard.rs:61`, applied at `:403`) and
the control socket's `clipboard_set`
(`shakenfist-spice-renderer/src/control/server.rs:1648`). Inbound
guest clipboard data is bounded by `MAX_AGENT_MESSAGE_SIZE` instead,
which is that cap plus room for the clipboard message's own header.

`VD_AGENT_MAX_DATA_SIZE` (2048) is not applied to anything a server
sends. Its one production use is `MAX_AGENT_CHUNK`
(`shakenfist-spice-renderer/src/channels/agent_queue.rs:18`), the size
ryll cuts *its own* `AGENT_DATA` bodies to because spice-server
refuses more. An inbound `AGENT_DATA` is bounded at the framing by
`MAX_MESSAGE_BODY`
(`shakenfist-spice-renderer/src/channels/mod.rs:59`, 257 MiB),
and the reassembler deliberately treats the bodies as one byte
stream, so a server may deliver a single 257 MiB `AGENT_DATA` where
spice-server would have sent 131,000 of 2048.
Nothing is sized by a chunk's own length, so that is a row below
rather than a finding.

**Question 1, agent token accounting: no, the queue is bounded by
something ryll chose.** A token count is stored
(`main_channel.rs:1014`, `:1310`, `:1383`) and its only use is the
loop condition in `flush_agent_queue` (`main_channel.rs:1860-1868`),
which sends one already-queued chunk per token and breaks the moment
`next_chunk` returns `None`. Nothing is reserved, indexed or divided
by the count, and the queue it drains is capped at
`MAX_QUEUED_AGENT_MESSAGES` (32) by `AgentSendQueue::push`
(`agent_queue.rs:26`, `:53`), which refuses the 33rd message and
leaves the queue unchanged. `u32::MAX` tokens therefore buys a server
nothing it does not already have: it drains at most 32 queued
messages, all of them ryll's own.

**Question 2, the notification store: it is capped.** All three
frontends funnel `ChannelEvent::Notification` into one
`NotificationStore::push` — the GUI through
`app::events::handle_notification`, headless at `session.rs:1118`,
web through the relay at `ryll/src/web/notifications.rs:43` — and that
function evicts from the front until the ring is back at
`NOTIFICATION_STORE_CAP`, 500 entries (`ryll/src/notifications.rs:34`,
`:107-110`). A duplicate `(source, severity, message, visibility)`
inside a 30-second window folds into the existing entry and bumps its
count rather than adding one (`ryll/src/notifications.rs:76-103`), so
a server repeating one `NOTIFY` adds no entries at all. The store is a
`bounded` row rather than the `open` one decision 5 provided for.

| Message | Field | What it reaches | Verdict | Evidence |
|---------|-------|-----------------|---------|----------|
| `INIT` | `session_id` | Stored, sent down the orchestrator's oneshot, emitted as `SessionInitialized`, and from there written into the link header of every secondary channel ryll opens -- so it goes back to the server that chose it, as the `connection_id` that `serialize` copies into four bytes. No arithmetic, no indexing, and nothing on this side compares it | narrow | `main_channel.rs:1012`, `:1020`, `:1043`; consumed `shakenfist-spice-renderer/src/session.rs:393`, `:424`; written `shakenfist-spice-protocol/src/link.rs:203` |
| `INIT` | `multi_media_time` | Seeds the shared `MmClock` base, which the display channel reads on another task to compute `last_frame_delay` for `STREAM_REPORT`, and which the snapshot renders. Every use is `wrapping_add` on a `u32` or a deliberately wrapping difference; nothing sizes or divides by it | narrow | `main_channel.rs:993-994`, `shakenfist-spice-renderer/src/mm_clock.rs:111-115` |
| `INIT` | `agent_tokens` | The channel's starting token budget, consumed only by `flush_agent_queue`'s loop condition; see the `AGENT_TOKEN` row for why no count can drive an allocation | narrow | `main_channel.rs:1014`, used `main_channel.rs:1861-1867` |
| `INIT` | `agent_connected` | Compared against zero into a `bool`, published on a watch and used to decide whether to greet the agent. Every value is one of two booleans | narrow | `main_channel.rs:1013`, `:1038`, `:1483` |
| `INIT` | `current_mouse_mode`, `supported_mouse_modes` | Stored, published on a watch two crates from here, and re-emitted to a browser client as a JSON integer. Every consumer is an equality test: ryll's pointer logic asks whether the mode is `MOUSE_MODE_SERVER`, the browser asks whether it is `MOUSE_MODE_CLIENT`, and both treat anything else as absolute. Nothing indexes, sizes or divides | narrow | stored `main_channel.rs:1056`, `:1061`; `shakenfist-spice-renderer/src/session_state.rs:147`; `shakenfist-spice-renderer/src/pointer.rs:58`; re-emitted `ryll/src/web/inputs.rs:267`, consumed `ryll/src/web/assets/app.js:406` |
| `INIT` | `display_channels_hint`, `ram_hint` | One verbose `log_detail` line each and nothing else. Neither is stored, and ryll's channel set comes from `CHANNELS_LIST`, not from the hint | narrow | `main_channel.rs:996-1010` |
| `CHANNELS_LIST` | `num_of_channels`, with the per-entry `channel_type` | **Open.** The count is bounded at parse time only by the body — two bytes an entry, against a `MAX_MESSAGE_BODY` of 257 MiB — and nothing refuses it afterwards. The list is cloned onto the orchestrator's oneshot and onto the event bus, and `run_connection` then walks it one entry at a time, a task boundary and three functions from the arm. Every `Display`, `Cursor` and `Playback` entry is linked unconditionally, with no de-duplication and no cap: a list repeating `(Display, 0)` *n* times costs *n* TCP connections, *n* link handshakes, *n* `tokio::spawn`ed tasks and *n* `DisplayChannel`s, each with its own `ReceiveBuffer` and its own `--image-cache-cap-mib` budget, 256 MiB by default. Only `Inputs`, `Usbredir` and `Webdav` are held to one apiece, by `seen_single`. A 20 KiB list is 10,000 channels | open | parse bound `shakenfist-spice-protocol/src/messages/main.rs:90`; arm `main_channel.rs:1139-1173`; link loop `shakenfist-spice-renderer/src/session.rs:374`, `:388-438`; `seen_single` `shakenfist-spice-renderer/src/session.rs:1301-1308`; per-channel cache `ryll/src/config.rs:345` |
| `CHANNELS_LIST` | per-entry `channel_type` (as a value) | `ChannelType::from_u8` maps eleven values and `filter_map` drops every other, so an unknown type cannot reach the link plan at all | bounded | `shakenfist-spice-protocol/src/constants.rs:28-43`, applied `main_channel.rs:1149` |
| `CHANNELS_LIST` | per-entry `channel_id` (`u8`) | Carried into the channel's link header, stored on the handler and logged. The display channel's only test of it is `== 0`, which decides whether that channel publishes `PrimarySurfaceSize`. Not an index | narrow | `main_channel.rs:1149`, `shakenfist-spice-renderer/src/channels/display.rs:1471` |
| `MOUSE_MODE` | `supported_modes`, `current_mode` (`u16` each) | As `INIT`'s pair, plus one outbound `MOUSE_MODE_REQUEST`: `mouse_mode_request_pending` is cleared only when the mode actually becomes CLIENT, so a server flapping `current_mode` below CLIENT gets exactly one request for the session. A short payload is warned about and skipped rather than read as a `u32` | narrow | `main_channel.rs:1085-1113`, request guard `:1543-1565` |
| `MULTI_MEDIA_TIME` | `time` | The `MmClock` base again, on the same wrapping arithmetic. One `debug!` per message, which is the log-volume lever of decision 5 in another place and belongs with issue #436 | narrow | `main_channel.rs:1127-1130`, `shakenfist-spice-renderer/src/mm_clock.rs:111-115` |
| `AGENT_CONNECTED` | (empty body) | Stores nothing from the wire. Resets the reassembler, sets a bool, and sends `AGENT_START` plus any pending announce: one message out per message in, no allocation sized by anything | narrow | `main_channel.rs:1292-1298`, `:1611-1625` |
| `AGENT_CONNECTED_TOKENS` | `num_tokens` | Replaces the token budget outright, as spice-server resets its own accounting (#452), then flushes the queue. Same single use as `AGENT_TOKEN`'s. A short payload keeps the old count | narrow | `main_channel.rs:1306-1323`, used `:1861-1867` |
| `AGENT_DISCONNECTED` | `error_code` | One `info!`. `error_code_kind` exists but the arm does not call it, and nothing is stored | narrow | `main_channel.rs:1329-1332` |
| `AGENT_TOKEN` | `num_tokens` | `saturating_add` into the budget, whose only use is `while self.agent_tokens > 0` in `flush_agent_queue`; the loop breaks as soon as the queue has no chunk left, so a huge grant drains at most the 32 messages ryll itself queued. A short payload counts as one token, deliberately. Each token spent also triggers `maybe_send_announce_capabilities`, which is idempotent on `agent_caps_announced` | narrow | `main_channel.rs:1380-1397`, loop `:1860-1868`, queue cap `shakenfist-spice-renderer/src/channels/agent_queue.rs:26`, `:53` |
| `AGENT_DATA` | body bytes | Pushed into the reassembler as one byte stream, borrowed rather than copied. Bounded at the framing by `MAX_MESSAGE_BODY`, which is the display channel's pixmap cap and so very loose here: a server may send one 257 MiB `AGENT_DATA` where spice-server sends 2048 bytes. Nothing is sized by a chunk's length | bounded | `shakenfist-spice-renderer/src/channels/mod.rs:59`, applied `main_channel.rs:941`; stream `main_channel.rs:1375-1377` |
| `AGENT_DATA` | agent header `size` | The length of the buffer the reassembler accumulates, which is the one place a server's number becomes a long-lived allocation on this channel. Refused above 100 MiB plus 4 KiB before the `Body` state is entered, and counted off and dropped rather than buffered when it is refused, so the message after it is still found. The buffer doubles as bytes arrive and never past the declared total | bounded | `shakenfist-spice-protocol/src/messages/agent_stream.rs:227`, `:229`, `grow` at `:247-253`; built with the default at `main_channel.rs:589` |
| `AGENT_DATA` | agent header `protocol` | Refused unless it equals `VD_AGENT_PROTOCOL`; the rest of that `AGENT_DATA` is dropped and reassembly restarts at the next one, with a `warn_once!` | bounded | `shakenfist-spice-protocol/src/messages/agent_stream.rs:223`, reported `main_channel.rs:1928-1934` |
| `AGENT_DATA` | agent header `message_type` | The selector of the inner `match`, which has a `_` arm that only `debug!`s. Six types are handled and every other value falls through | narrow | `main_channel.rs:1944`, `:2054-2056` |
| `AGENT_DATA` | agent header `opaque` (`u64`) | Parsed and never read: no consumer touches the field | narrow | `shakenfist-spice-protocol/src/messages/vd_agent.rs:35`, consumers at `main_channel.rs:1911-1917` |
| `DISCONNECTING` | `reason` | One `info!`, and a `bool` on the channel that changes how the end of the read loop is reported. A short body still announces | narrow | `main_channel.rs:1266-1273` |
| `AGENT_DATA / VD_AGENT_MONITORS_CONFIG` | `num_of_monitors`, and each head's `width`, `height`, `depth`, `x`, `y` | Nothing: in ryll this type travels client-to-agent only, so an inbound one reaches the `_` arm and is debug-logged unparsed. The parser's own count bound is real and is applied — `check_count` against the body, counting the physical-size table when the flag asks for it, before the `Vec::with_capacity` — but on this channel it governs only ryll's own encode and the tests | narrow | arm `main_channel.rs:2054-2056`; bound `shakenfist-spice-protocol/src/messages/vd_agent.rs:186` before `:188`; no production decode (`MonitorsConfig::decode` appears only inside `main_channel.rs:2378`'s test module) |
| `AGENT_DATA / VD_AGENT_ANNOUNCE_CAPABILITIES` | capability word count | A `Vec<u32>` sized by the body's remaining bytes divided by four, so a 100 MiB agent message buys about 25 million words. The count comes from the body rather than from a field, the enclosing message is already refused above `MAX_AGENT_MESSAGE_SIZE`, and the vector is read only by `has_capability`'s `get`-then-bit-test and dropped with the message — the channel keeps two `bool`s, not the bitmap | bounded | `shakenfist-spice-protocol/src/messages/vd_agent.rs:282-283`, `has_capability` `:248-252`; enclosing cap `shakenfist-spice-protocol/src/messages/agent_stream.rs:227`; consumed `main_channel.rs:1988-1995` |
| `AGENT_DATA / VD_AGENT_ANNOUNCE_CAPABILITIES` | `request` | Compared against 1; when set, clears `agent_caps_announced` so ryll announces once more. The re-announce is one queued message, against the 32-message cap, so a server asking repeatedly gets one reply each and no growth | narrow | `main_channel.rs:2001-2004`, `:1627-1643`, cap `shakenfist-spice-renderer/src/channels/agent_queue.rs:53` |
| `AGENT_DATA / VD_AGENT_ANNOUNCE_CAPABILITIES` | the `CLIPBOARD_SELECTION` and `GUEST_LINEEND_CRLF` bits | Two `bool`s on the channel that outlive the message. The first decides whether every later clipboard body is read with its four-byte selection header, the second whether guest text gets a CRLF-to-LF pass. Both are bit tests with a two-way outcome | narrow | `main_channel.rs:1991-1995`, read at `shakenfist-spice-protocol/src/messages/vd_agent.rs:358-364` and `main_channel.rs:2106` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD` | `data` length | The one large allocation chain on this channel, and every link of it is behind the 100 MiB refusal: the reassembled body, then a `to_vec` copy in the parser, then a lossy UTF-8 `String`, which for wholly invalid bytes is three times the input, then a `to_string` and a CRLF pass that each copy again. So one capped 100 MiB message can cost several hundred MiB transiently before `set_text` stores it, and the figure is a product of ryll's own conversions rather than of anything the server declares twice | bounded | refusal `shakenfist-spice-protocol/src/messages/agent_stream.rs:227`; copies `shakenfist-spice-protocol/src/messages/vd_agent.rs:455` and `main_channel.rs:2105-2111` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD` | `data` content (host clipboard) | Decoded lossily and put into the host OS clipboard unsanitised through `cb.set_text`, one `spawn_blocking` away, where a later paste into a shell runs whatever newlines or escapes it carries. Only the byte count is logged, deliberately, and nothing of it reaches a snapshot or a bug report. Deliberately so: the master plan's *What is deliberately not in scope* counts clipboard text the user copied as content, and its open question 4 holds the decision, so this row names the field and nothing in this plan closes it. Phase 3 must not treat it as a worklist item until that question is answered, and the same field crossing the RDP boundary is the held row below rather than this one | open | `main_channel.rs:2105`, byte-count log `:2110`, stored `:2112-2119` (the `set_text` at `:2113`); held by open question 4 of `PLAN-untrusted-value-sweep.md` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD` | `data` across the RDP gateway | Held under decision 6: reported to the operator in this step's hand-back and not described here | open | `main_channel.rs:2105` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD` | `clipboard_type` | Compared against `VD_AGENT_CLIPBOARD_UTF8_TEXT`; anything else is a `debug!` and a return before the data is looked at | narrow | `main_channel.rs:2098-2101` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD`, `_GRAB`, `_REQUEST`, `_RELEASE` | `selection` (`u8`) | Read only when the guest announced the selection capability, and then compared against `VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD`. Any other value is logged and ignored, except that a REQUEST for it is answered NONE with the byte echoed back to the guest that sent it. Not an index | narrow | `shakenfist-spice-protocol/src/messages/vd_agent.rs:358-364`, applied `main_channel.rs:2074-2086` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD_GRAB` | offered-type count | A `Vec<u32>` sized by the body's remaining bytes over four, like the capability bitmap and bounded by the same enclosing refusal. Its only use is one `contains` scan for `UTF8_TEXT`, which is linear in the count but does no allocation and is dropped with the message | bounded | `shakenfist-spice-protocol/src/messages/vd_agent.rs:401-402`, `offers` `:392-394`; enclosing cap `shakenfist-spice-protocol/src/messages/agent_stream.rs:227`; used `main_channel.rs:2090` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD_GRAB` | the grab itself | A grab offering UTF-8 text makes ryll queue one CLIPBOARD_REQUEST, against the 32-message queue cap. One message out per message in | narrow | `main_channel.rs:2089-2095`, `:2283-2291`, cap `shakenfist-spice-renderer/src/channels/agent_queue.rs:53` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD_REQUEST` | `clipboard_type` | Compared against `UTF8_TEXT`; a request for anything else is answered NONE without reading the host clipboard. A matching request costs one `spawn_blocking` host-clipboard read under a one-second timeout and one queued reply, so a request storm is bounded by the queue cap rather than by the requests | narrow | `main_channel.rs:2126-2146`, read `:2160-2178`, cap `shakenfist-spice-renderer/src/channels/agent_queue.rs:53` |
| `AGENT_DATA / VD_AGENT_CLIPBOARD_RELEASE` | (selection only) | Stores nothing: one `debug!`. A body too short for the negotiated layout is malformed and skipped | narrow | `main_channel.rs:2148-2150` |
| `AGENT_DATA / VD_AGENT_REPLY` | `reply_type` | A `HashMap::remove` key in `agent_request_send_ts`, never an insert key — the inserts are keyed by the types ryll itself sends — so no server value can grow that map. A hit also pushes one lag sample into a ring trimmed to 16 | narrow | `main_channel.rs:2030-2036`, insert at `:1848`, ring cap `:284` |
| `AGENT_DATA / VD_AGENT_REPLY` | `error` (`VD_AGENT_SUCCESS` / `VD_AGENT_ERROR`) | `is_success` tests it against 1; the only consequence is which of two `saturating_add` counters moves and what the snapshot shows | narrow | `shakenfist-spice-protocol/src/messages/vd_agent.rs:313-315`, used `main_channel.rs:2019-2022` |

### Cursor, inputs and playback

Measured on `develop` at `cc7c7f6`, the base of this phase's branch;
no code is changed by this step.

**Arm count.** The command in this step's brief prints 11, 6 and 10,
and all 27 arms are accounted for: 18 in this group, and each
channel's shared `PING`, `SET_ACK` and `NOTIFY` arms in *Shared
arms* above, which also holds the three `_` unknown-opcode arms.
No arm in these three channels matches two
verbs, so 27 arms cover 27 message verbs. Cursor's eleven are
`INIT`, `SET`, `MOVE`, `HIDE`, `RESET`, `TRAIL`, `INVALIDATE_ONE`,
`INVALIDATE_ALL`, `SET_ACK`, `PING` and `NOTIFY`; inputs' six are
`INIT`, `KEY_MODIFIERS`, `MOUSE_MOTION_ACK`, `SET_ACK`, `PING` and
`NOTIFY`; playback's ten are `SET_ACK`, `PING`, `NOTIFY`, `START`,
`MODE`, `DATA`, `STOP`, `VOLUME`, `MUTE` and `LATENCY`. The three
channels contribute 37 rows once assembly moved their shared arms
into the group above: 8 `bounded`, 26 `narrow`, 3 `open`.

**Gateway rows (decision 6): three, held and reported.** Two are
playback's `DATA`, at the pre-decode sink tap: the packet's own
bytes, and the frame count `opus_packet_samples_48k` reads out of
its TOC byte. The third is the cursor shape's `width` and `height`
where they cross into web mode's browser relay. Each is named in
the table by its message and field and nothing more; the detail
went to the operator in this step's hand-back. Issue #692 is the
already-filed half of the first and belongs to phase 4, so nothing
here designs its gate. The RDP cursor path is *not* among them:
`rdp_pointer` scales any cursor down to `MAX_POINTER_SIDE` (96) and
clamps the hot spot inside the result before the pointer is built
(`shakenfist-spice-rdp/src/cursor.rs:28`, `:147-167`), which is at
the boundary and is the same narrowness `fits_pcm` gives audio.

**What bounds a cursor.** Two separate caps, each applied before the
allocation it governs, and neither in the shape `STYLEGUIDE.md`'s
"Server-chosen values" section asks for.

One cursor's pixel buffer is bounded by `limits::rgba_len`
(`shakenfist-spice-compression/src/limits.rs:50-56`): a zero side, a
side above 16384, or a pixel count above 64 Mi is refused, and the
refusal is at `channels/cursor.rs:732`, twenty lines before the
`vec![0u8; rgba_size]` at `:752`. `CursorFormat::data_len`
(`cursor.rs:687-702`) then refuses a message whose data is shorter
than the chosen format needs, which is what keeps every `split_at`,
`indices[i / 2]` and `mask_bit` in the six decoders in range. So a
cap defined in the compression crate covers an allocation in the
renderer, which decision 2 still calls `bounded` -- but the check is
in the decoder rather than on `CursorHeader` in the protocol crate,
there is no `CursorHeader::decodable` for another consumer to share,
and the refusal fires a `warn_once!` with no counter in
`CursorSnapshot`. The ceiling is also generous for a cursor: 64 Mi
pixels is 256 MiB of RGBA, and because MONO needs only
`ceil(w / 8) * h * 2` bytes for a `w * h * 4` buffer, a 17 MiB mono
`SET` of 8192x8191 buys a 268 MiB allocation, per message, and an
egui texture upload of the same size one task later.

The cursor cache is bounded by both of its own caps,
`MAX_CURSOR_CACHE_ENTRIES` (256) and `MAX_CURSOR_CACHE_BYTES`
(32 MiB), applied in `CursorCache::insert` (`cursor.rs:85`,
`:94-106`) before the entry is added: an image larger than the whole
byte cap is not cached at all, and otherwise entries are evicted
least-recently-used until both caps hold. Those two are defined and
applied in the same module. The cache is keyed by the server's
`unique_id`, but only `CACHE_ME` inserts, so neither
`INVALIDATE_ONE` nor `FROM_CACHE` can grow it.

**What the inputs modifier bits reach: a log line, and nothing
else.** `INIT` and `KEY_MODIFIERS` each decode one `u16` and either
`log_detail` or `debug!` it (`inputs.rs:561-582`). The guest's
lock-key state is not stored on the channel, not folded into ryll's
own modifier state, not put in the snapshot -- `recent_events` is
pushed only from `handle_input_event`, so it holds ryll's outbound
events -- and not re-emitted to an RDP or browser client. The
channel also stores neither half of `SET_ACK`: it has no
`ack_window` field and counts no messages against one, so it
replies ACK_SYNC and forgets.

**The playback distance, which is what decision 8 is for.** `START`'s
`channels` is stored on the channel at `playback.rs:1210`, read
again by `spawn_audio_thread` at `:1498`, handed to
`AudioThread::spawn`, and crosses onto a dedicated OS thread named
"audio" at `:487-500`. There it becomes `cpal::StreamConfig.channels`
(`:619`) and `Resampler.channels` (`:631`, `:641`), and the
resampler's `vec![0i16; ch]` is built on *every* device callback, on
the platform's real-time audio thread (`:276`, `:295`). `frequency`
travels the same route into the numerator of the resampler's ratio
(`:224`). Three functions, one thread boundary and one real-time
callback from the message that supplied it: that is the distance the
plan exists for, and `PlaybackStart::playable` is the refusal that
now covers it.

**The `PLAYBACK_VOLUME` assertion holds, both halves.** The arm
stores `volume.volumes` in `last_volume_per_channel` and clones it
into the snapshot (`playback.rs:1360-1363`, `:1657`), and does
nothing else: `VolumeControl` is never touched from the playback
dispatch, and the only `set_volume` and `set_muted` callers outside
test code are the GUI's stats bar
(`ryll/src/app/ui/stats_bar.rs:182`, `:190`). `set_volume` stores
`v.min(100)` (`channels/volume.rs:32`), so `effective_volume` is
0.0 to 1.0 by construction (`volume.rs:44-49`). `MUTE` has the same
shape, and the wire's count is a `u8`, so the stored vector is at
most 255 entries. A server has no influence on output level, as the
master plan says.

| Message | Field | What it reaches | Verdict | Evidence |
|---------|-------|-----------------|---------|----------|
| `INIT` (cursor) | `x`, `y`, `visible` | A `CursorPosition` event on the bus. The GUI stores it and places the overlay on the GUI thread; the RDP relay reads only `visible`, so the position never crosses that boundary; the web relay divides x and y by the mirror's already-clamped primary surface size, with a `max(1)` on each, into an f32 for the browser. spice.proto's signed Point16 is read and handed on as `u16`. No index, no allocation | narrow | `cursor.rs:312-332`; consumed `ryll/src/app/events.rs:49-52`, `shakenfist-spice-rdp/src/cursor.rs:114`, `ryll/src/web/cursor.rs:161-168` |
| `INIT` (cursor) | `trail_length`, `trail_frequency` | Nothing. `CursorInitHead` parses both and the arm destructures only `x`, `y` and `visible`, so neither field reaches any code | narrow | parsed `shakenfist-spice-protocol/src/messages/cursor.rs:182-183`, arm `cursor.rs:313-331` |
| `SET` | `x`, `y`, `visible` | As `INIT`'s position: the same event, the same three consumers | narrow | `cursor.rs:334-354` |
| `INIT`, `SET` (shared `SpiceCursor`) | `flags` (`u16`) | Three bit tests with two-way outcomes: `NONE` decides whether a header is read at all, `CACHE_ME` whether the decoded image is cached, `FROM_CACHE` whether it is looked up instead of decoded. Every other bit is only logged | narrow | `shakenfist-spice-protocol/src/messages/cursor.rs:122`, `cursor.rs:525-526` |
| `INIT`, `SET` | `header.cursor_type` (`u8`) | Selects one of six decoders through `CursorFormat::from_type`; the other 250 values fire a `warn_once!` and return before anything is allocated. The type only picks which `data_len` formula the message must satisfy, so no value escapes the length check that follows | narrow | `cursor.rs:656-666`, `:716-726` |
| `INIT`, `SET` | `header.width`, `header.height` | The cursor's RGBA buffer, allocated in the cursor channel's own task, and from there an egui texture upload sized by the same pair on the GUI thread one task away. `limits::rgba_len` refuses a zero side, a side above 16384 and a pixel count above 64 Mi, and `data_len` refuses a message whose data is shorter than the format needs, both before the `vec!`. Bounded, loosely: 256 MiB of RGBA, and mono costs a sixteenth of that on the wire | bounded | refused `cursor.rs:732`, allocated `:752`; `shakenfist-spice-compression/src/limits.rs:50-56`; `data_len` `cursor.rs:687-702`; GUI texture `ryll/src/app/ui/cursor.rs:21-32` |
| `INIT`, `SET` | `header.width`, `header.height` across the WebRTC gateway | Held under decision 6: reported to the operator in this step's hand-back and not described here | open | `ryll/src/web/cursor.rs:147-156` |
| `INIT`, `SET` | `header.hot_spot_x`, `header.hot_spot_y` | An f32 subtraction that places the overlay rect in the GUI, a `place` that scales it and clamps it inside the pointer for the RDP client, and a `hot_x`/`hot_y` JSON offset for the browser. Also copied into the snapshot's `CursorCacheEntry`. Never an index and never a size | narrow | `ryll/src/app/ui/cursor.rs:60-61`, `shakenfist-spice-rdp/src/cursor.rs:164-167`, `ryll/src/web/cursor.rs:138-139`, snapshot `cursor.rs:571-581` |
| `INIT`, `SET` | `header.unique_id` (`u64`) | The cursor cache's `HashMap` key: an insert key on `CACHE_ME` and a lookup key on `FROM_CACHE`. The cache is capped at 256 entries and 32 MiB with least-recently-used eviction, both applied in `insert` before the entry is added; an image larger than the byte cap is not cached at all, and a `FROM_CACHE` miss leaves the shape unchanged and warns once | bounded | caps `cursor.rs:33`, `:41`; applied `:85`, `:94-106`; miss `:546-552` |
| `INIT`, `SET` | `cursor.data` (runs to the end of the body) | Borrowed from the message body, never copied. The chosen format's `data_len` must fit inside it before a pixel is read, which is what keeps the `split_at`s, `indices[i / 2]` and `mask_bit`'s `mask[index / 8]` inside their slices for all six formats | bounded | `shakenfist-spice-protocol/src/messages/cursor.rs:127`, checked `cursor.rs:741-750` |
| `MOVE` | `x`, `y` | As `INIT`'s position. A body too short to hold both is ignored rather than ending the channel | narrow | `cursor.rs:356-370` |
| `HIDE` | (payload unread) | Stores nothing: emits a `CursorPosition` of ryll's own (0, 0, invisible) | narrow | `cursor.rs:372-381` |
| `RESET` | (payload unread) | Stores nothing: clears the cursor cache and logs its prior size | narrow | `cursor.rs:383-389` |
| `TRAIL` | (payload unread) | Stores nothing: one `debug!`. The protocol crate deliberately has no type for it, because no server ryll talks to sends it | narrow | `cursor.rs:391-393`, `shakenfist-spice-protocol/src/messages/cursor.rs:5-6` |
| `INVALIDATE_ONE` | `id` (`u64`) | A `HashMap::remove` key, which neither allocates nor indexes; a miss is silent. Not an insert key, so no id can grow the cache | narrow | `cursor.rs:395-401`, `:112-116` |
| `INVALIDATE_ALL` | (payload unread) | Stores nothing: clears the cursor cache | narrow | `cursor.rs:403-409` |
| `INIT` (inputs) | `keyboard_modifiers` (`u16`) | One `debug!` line. Not stored, not compared, not re-emitted; ryll's modifier state comes from the host keyboard. A body too short to hold the field logs the bare fact of the message, deliberately | narrow | `inputs.rs:561-570` |
| `KEY_MODIFIERS` | `modifiers` (`u16`) | The same: one `log_detail` or one `debug!`, then discarded. All sixteen bits reach a log line and nothing else -- no channel state, no snapshot field (`recent_events` is pushed only from `handle_input_event`), no RDP or browser client | narrow | `inputs.rs:572-582`, ring pushes `:701`, `:726`, `:751`, `:842`, `:885` |
| `MOUSE_MOTION_ACK` | (empty body) | Stores nothing from the wire, but it does move ryll's own accounting: `motion_count` saturating-subtracts the bunch size, the wedge detector resets, and `MotionRoundTrip::note_ack` refuses an ack for a bunch ryll has not sent (`acks >= sent / MOTION_ACK_BUNCH`), so an unsolicited flood cannot pop an empty queue, grow the pending ring or fabricate a round-trip figure. Its only effect is that ryll will send up to eight more pointer messages | narrow | `inputs.rs:583-595`, guard `:157-163`, throttle `:765` |
| `START` | `channels`, `frequency` | Settled by phase 1 and not re-litigated: `PlaybackStart::playable` refuses anything outside 1-8 channels and 4 kHz-384 kHz, the whole message is dropped rather than clamped, and the refusal is counted in `starts_refused` with a `warn_once!`. The distance it covers is the longest in the inventory: stored on the channel, read by `spawn_audio_thread`, carried onto a dedicated OS thread named "audio", and there sizing `cpal::StreamConfig.channels`, the `Resampler`'s channel count, and a `vec![0i16; ch]` rebuilt on every device callback on the platform's real-time audio thread, with `frequency` as the numerator of the resampling ratio | bounded | predicate `shakenfist-spice-protocol/src/messages/playback.rs:72-75`, applied `channels/playback.rs:1195-1209`, counter `:1196`; thread `:1494-1499`, `:487-500`; config `:619`, `:631`; callback `vec!` `:276`, `:295`; ratio `:224` |
| `START` | `format` (`u16`) | Settled as `narrow` by decision 4 of this plan, which the row cites rather than re-deriving. The survey established that it is read once, at `channels/playback.rs:1211`, and used only in the `info!` on the next line: the decoder comes from `MODE`, and the RAW path is S16-LE by construction. The behaviour question -- a server declaring a non-S16 format and sending RAW data renders noise rather than being refused -- is audio correctness, and goes to the master plan's *Future work* | narrow | `channels/playback.rs:1211-1217`; decision 4 above; `pcm_bytes_to_i16` `:308-314` |
| `START` | `time` (`u32`) | Copied into `PlaybackSessionInfo.mm_time_at_start` for the snapshot and into one `info!`. No consumer differences it, divides by it or waits on it | narrow | `playback.rs:1213`, `:1220-1226` |
| `START` | `channels` into the Opus decoder | `OpusDecoder::new(48000, channels)` and then `vec![0i16; MAX_FRAME_SIZE_48K * ch]` per packet, which is 5760 samples a channel. `playable` holds the count to 8, and the decoder crate itself refuses anything but 1 or 2, so 3 to 8 leaves `opus_decoder` at `None` and every Opus `DATA` is counted as a decode failure -- the outcome `MAX_CHANNELS`' own comment predicts | bounded | `playback.rs:1230-1242`, `:1413`; refusal `.cargo-cache/registry/src/index.crates.io-1949cf8c6b5b557f/opus-decoder-0.1.1/src/lib.rs:292`; comment `shakenfist-spice-protocol/src/messages/playback.rs:43-47` |
| `MODE` | `mode` (`u16`) | The selector of the whole data path, stored into channel state with no check: `RAW` picks `pcm_bytes_to_i16`, `OPUS` picks the decoder and the pre-decode sink tap, and every other value falls to a drop. It also reaches `codec_from_mode`'s `Other(u16)` in the snapshot and `PlaybackFormat.mode`, which the RDP relay publishes and only `debug!`s. Nothing is sized, divided or indexed by it, and the one way a `u16` could have cost something is already closed in the arm: the unsupported-mode `warn_once!` uses a fixed key behind a `bool`, with a comment saying a key per mode value would let a server intern one key and write one `--pedantic` report for each of 65536 values | narrow | stored `playback.rs:1251`, used `:1277`, `:1288`; fixed key and its reasoning `:1326-1338`; `codec_from_mode` `:1680-1686`; `PlaybackFormat` `:1463-1469` |
| `MODE` | `time` (`u32`) | Nothing: parsed and never read, as the arm's own comment says | narrow | `playback.rs:1249-1250`, field `shakenfist-spice-protocol/src/messages/playback.rs:105` |
| `MODE` | the mid-session mode change itself | Re-announces the stream to the sink as a fresh `on_start` carrying the new `PlaybackFormat`, one call per message, and refreshes the session's codec in the snapshot. No state grows with the number of changes | narrow | `playback.rs:1256-1263` |
| `DATA` | `time` (`u32`) | Nothing: samples play in arrival order and the field is never read, as the arm's comment says | narrow | `playback.rs:1267`, field `shakenfist-spice-protocol/src/messages/playback.rs:140` |
| `DATA` | `data` length, RAW path | `pcm_bytes_to_i16`'s `reserve(len / 2)` sizes `raw_samples`, which is bounded only by the framing cap `MAX_MESSAGE_BODY` -- about 257 MiB, the display channel's uncompressed-pixmap budget, some thousands of times any legitimate audio packet. The buffer is deliberately reused across packets and `clear()` keeps its capacity, so one oversized packet leaves that allocation resident on the channel for the rest of the session. What consumes it is a fixed 192,000-slot ring that counts and drops the overflow, so the samples do not accumulate beyond it | bounded | cap `shakenfist-spice-renderer/src/channels/mod.rs:59`, applied `playback.rs:1075`; conversion `:308-314`; reuse `:1279-1287`; ring `:33`, `:1491` |
| `DATA` | `data` length, Opus path | The decode output buffer is `5760 * channels` whatever the input length, so no payload size scales the allocation: an oversized "packet" is simply rejected by the decoder and counted in `data_packets_decode_failed` | bounded | `playback.rs:1410-1432` |
| `DATA` | `data` bytes across the RDP and WebRTC gateways | Held under decision 6: reported to the operator in this step's hand-back and not described here. Issue #692 is the filed half of it and belongs to phase 4 | open | `playback.rs:1291-1294` |
| `DATA` | `samples_in_packet` (from the TOC byte) across the RDP and WebRTC gateways | Held under decision 6: reported to the operator in this step's hand-back and not described here | open | `playback.rs:1292`, derived `:331-350` |
| `DATA` | `data[0]`, `data[1]` as read by `samples_per_frame_48k` | The Opus TOC byte, read before any decode. Every shift is by `(toc >> 3) & 0x03`, so at most 3; the code-3 frame count is `packet[1] & 0x3F`, so at most 63; and the product is `saturating_mul`'d and `min`'d into a `u32`. An empty or short packet returns the 960 default rather than indexing. Locally the result reaches only the sink call | narrow | `playback.rs:331-373` |
| `DATA` | decoded or converted samples into local output | `push_local_output` pushes sample by sample into the fixed-size ring and bumps `ring_overflow_count` for each one the ring refuses, so a fast server loses samples rather than growing a buffer | narrow | `playback.rs:1392-1405` |
| `STOP` | (empty body) | Stores nothing from the wire: takes the session, stops the audio thread, drops the Opus decoder, and passes `on_stop` to a sink only if a stream was actually running, so a STOP flood costs one join of a thread that is already gone | narrow | `playback.rs:1342-1356` |
| `VOLUME` | `volumes` (a `u8` count, then that many `u16`s) | Settled, and both halves confirmed against the code. The count is a `u8`, so at most 255, and `check_count` refuses one the body cannot hold before the `Vec::with_capacity`. The vector is stored in `last_volume_per_channel` and cloned into the snapshot for the control socket and bug reports -- and that is all it reaches: the arm never touches `VolumeControl`, whose only `set_volume` caller outside tests is the GUI's stats bar, and whose setter stores `v.min(100)` so `effective_volume` is 0.0 to 1.0 by construction | bounded | parse `shakenfist-spice-protocol/src/messages/playback.rs:248-250`; stored `channels/playback.rs:1360-1363`, snapshot `:1657`; clamp `channels/volume.rs:32`, `:44-49`; only setter `ryll/src/app/ui/stats_bar.rs:190` |
| `MUTE` | `mute` | A `u8 != 0` at the parser, stored in `last_mute` and rendered in the snapshot, never applied: muting local output is `VolumeControl::set_muted`, which only the GUI calls | narrow | `shakenfist-spice-protocol/src/messages/playback.rs:292`, stored `channels/playback.rs:1366-1369`, snapshot `:1658`, only setter `ryll/src/app/ui/stats_bar.rs:182` |
| `LATENCY` | `latency_ms` (`u32`) | Stored in `last_latency_ms` and copied into the snapshot as a number. Nothing buffers by it, sleeps on it or divides by it: ryll does not implement the latency hint, and spice-server has not sent the message since 0.16.0 | narrow | `channels/playback.rs:1372-1376`, `:1659`, field `shakenfist-spice-protocol/src/messages/playback.rs:306` |

### usbredir, webdav and the handshake

Measured on `develop` at `cc7c7f6`, the base of this phase's branch;
no code is changed by this step.

**Arm count.** The command in this step's brief prints 5 for usbredir
and 6 for webdav, and all 11 arms are accounted for: 5 in this
group, and each channel's shared `PING`, `SET_ACK` and `NOTIFY`
arms in *Shared arms* above, which also holds the `_`
unknown-opcode arm. One webdav arm matches two
verbs (`port_server::INIT` and `EVENT` at `webdav.rs:389`), so 11 arms
cover 12 message verbs. usbredir's five are `DATA`,
`COMPRESSED_DATA`, `SET_ACK`, `PING` and `NOTIFY`; webdav's six are
those five plus the two-verb port arm. The brief's correction 1 holds
exactly: `spicevmc_server` has no other verbs
(`shakenfist-spice-protocol/src/constants.rs:522-528`), and
`port_server` has only those two (`:544-550`).

The rows for the arms every channel shares were written once here, as
the brief directed, and assembly moved them into the *Shared arms*
group above along with the per-channel copies steps 2a-2c wrote. What
remains in this group is the two channels' own arms and the link
handshake.

**Gateway rows (decision 6): none. Zero rows are held.** Nothing
either channel parses crosses the RDP or WebRTC boundary. The RDP
frontend and the web shell contain no reference to either channel
(`shakenfist-spice-rdp/src`, `ryll/src/web` -- the single mention is
`ryll/src/web/notifications.rs:4`, whose relay pushes
`ChannelEvent::Notification` into the *host's* notification store and
not to the browser, as its own module comment says). The link
handshake's inbound half faces a client rather than a server, but its
victim is the ryll process doing the parsing, which decision 6 says
publishes in full. So the checking was worth doing and the answer is
zero.

**The LZ4 cap exists, in both channels, and it is applied before the
allocation.** `uncompressed_size` is a `u32` taken from bytes 1..5 of
the `COMPRESSED_DATA` body and refused above 64 MiB
(`usbredir.rs:389`, `webdav.rs:582`) before it reaches
`lz4_flex::decompress` (`usbredir.rs:408`, `webdav.rs:605`). That
matters because `decompress`'s second argument is the output buffer's
size, not a hint: ryll depends on lz4_flex with its default features
(`ryll/Cargo.toml:131`, `shakenfist-spice-renderer/Cargo.toml:89`),
which include `safe-decode`, so the call allocates
`vec![0; min_uncompressed_size]` and writes through a bounds-checked
`SliceSink` rather than a raw pointer sink. A declared size smaller
than the block's real output therefore fails the decode instead of
writing past the buffer, and a declared size larger than it costs a
zeroed allocation of that size and a length-mismatch `warn!`. So: no
decompression bomb, but a 64 MiB zeroed allocation and 64 MiB of
memset for a six-byte message -- the shortest body the arm accepts --
per message, on the channel's own task: an amplification of about ten
million to one in work, for a bounded peak in memory. The rows record
it as `bounded` because an explicit check caps the value before the
allocation, which is what decision 2 asks; the amplification is a rate
problem of the kind decision 5 sends to issue #436, not an unrefused
value.

Two asymmetries at those two sites are worth phase 3's attention
without being verdict-changing. webdav counts the refusal in its
snapshot (`decompressed_size_limit_exceeded_count`, `webdav.rs:587`,
published at `:771`) and usbredir counts nothing. And both refuse with
a bare `warn!` rather than a `warn_once!`, so the refusal path is
itself a log line per message, which is the lever decision 5 names.

**The first open row: a virtual-disk write is as long as the bulk
packet, not as long as the SCSI transfer it belongs to.** `WRITE(10)`
sets up a data-out phase whose `remaining` is the SCSI transfer
length, bounded to 2048 blocks (1 MiB) by `MAX_TRANSFER_BLOCKS` and
checked to lie inside the image by `lba + transfer_blocks >
block_count` (`virtual_msc.rs:627-636`). The data then arrives on bulk
OUT, and `handle_data_out` appends it and, as soon as the total
reaches `remaining`, writes **the whole accumulated buffer**
(`virtual_msc.rs:463-468`), not `remaining` bytes of it. The
accumulated buffer is as long as the server made the bulk packet's
payload, which the usbredir parser bounds at 16 MiB. `do_write` seeks
to `lba * 512` and `write_all`s it (`virtual_msc.rs:660-664`) into a
file opened read-write (`:259-267`), so the write runs up to 16 MiB
past the image's end and `write_all` extends the file to fit. A
`WRITE(10)` of one block at the last LBA, followed by a 16 MiB bulk
OUT, therefore grows the operator's disk image by 16 MiB; repeating it
fills the host filesystem. Both bounds beside it -- the transfer cap
and the range check -- guard the declared length and not the length
that is written, which is the shape review flagged in step 2a: the
clamp does not cover the quantity it was written for. Reachable only
when a virtual disk is attached read-write (`--usb-disk` or the GUI),
which is the operator's own choice, and the victim is the operator's
host rather than a third party.

**The second open row: webdav's channel task awaits a guest-sized
write with no timeout, behind a bounded response queue.** Request
bytes for an existing mux client are written with
`client.write_half.write_all(&frame.data).await` *inline on the
channel's own task* (`webdav.rs:434`) into a `tokio::io::duplex`
whose capacity is 65536 (`webdav.rs:471`). Nothing times that await
out. While it is pending the `select!` is not re-entered, so the
channel reads no further messages, answers no `PING`, and drains
nothing from `response_rx` -- whose capacity is 256
(`webdav.rs:130`). That closes a cycle a guest can drive: fill the
response queue by pipelining requests for large files, which blocks
each per-client reader task in `tx.send`, which stops that client's
hyper task writing, which stops it reading its request duplex, which
leaves the channel task blocked in `write_all` on a full duplex with
nothing left to drain the queue. The channel then stops permanently
rather than slowly. Even short of the full cycle, one client whose
hyper is not reading stalls every other client on the channel. The
blast radius is the webdav channel and the share, not the process.

**usbredir's device and endpoint indices are bounded, and each bound
is applied before the index.** There are four index sites and all four
are guarded:

* `StartInterruptReceiving::endpoint` (a `u8`) indexes
  `ep_info.ep_max_packet_size`, a `[u16; 32]`, at `real.rs:400`. The
  guard is `find_interface_for_endpoint`, which returns `None` for
  `idx >= 32` (`real.rs:214-218`) and is called first, at
  `real.rs:396`, with the `else` arm bailing out. So the index is
  reached only for `endpoint < 32`. The bound is incidental -- it
  lives in a lookup helper rather than beside the index -- but it is
  real and it is first.
* `SetAltSetting::interface` indexes `alt_settings`, a `[u8; 32]`,
  behind an explicit `if (interface as usize) < 32`
  (`real.rs:256-258`).
* `GetAltSetting::interface` indexes the same array behind
  `if idx < 32`, erroring otherwise (`real.rs:267-272`).
* `StartInterruptReceiving::endpoint` is also a `HashMap<u8, _>` key,
  and the map is capped at 32 live polls before an insert
  (`usbredir.rs:907-911`).

The virtual backend answers any endpoint other than its own two with
a stall (`virtual_msc.rs:757`, `:764`), so no endpoint value selects
anything there.

**What webdav's HTTP framing is bounded by: hyper and dav-server, not
ryll.** ryll hands each mux client's duplex to
`http1::Builder::new().serve_connection(...)` with no options set
(`webdav/server.rs:58-67`), so hyper's defaults apply: at most 100
headers and a read buffer that stops at 8192 + 4096 * 100 bytes
before the connection is failed as too large. A request line or header
block bigger than that kills that one client's connection and nothing
else; nothing in ryll sizes a buffer from a request or header length,
because ryll never looks at the HTTP bytes. Paths are normalised by
dav-server's `DavPath`, which refuses a non-printable-ASCII path, a
`NUL` or `/` inside a decoded segment, and a `..` that would climb
above the share. The one thing a hostile guest can unlock is a
`Depth: infinity` PROPFIND, which dav-server answers 501 unless the
request also carries an `X-Litmus` header -- a test-suite escape
hatch, not a ryll decision, and it buys no more than a guest could get
by walking the tree one `Depth: 1` request at a time.

**The link handshake is bounded everywhere the brief asks, and the
offset arithmetic is panic-free by construction.** On the reply side
-- the half a server drives -- the declared `size` is refused above
`MAX_LINK_MESSAGE_SIZE` (4096) twice: once in the driver, before
`vec![0u8; 16 + size]` is allocated (`link.rs:842-850`), and again in
the parser (`link.rs:377-385`). `num_common_caps` and
`num_channel_caps` are passed to `read_vec_u32` with `MAX_CAP_WORDS`,
which refuses the count *before* `Vec::with_capacity`
(`reader.rs:284-292`), so the fuzz finding its doc comment records
stays closed. The reply's `caps_offset` is read and deliberately
discarded (`link.rs:401`). The 162-byte `pub_key` is parsed by
`parse_public_key`, which bounds the raw fallback's modulus at 256
bytes and its exponent at 8 (`link.rs:529-540`) and then requires
`key.size()` to be exactly 128 (`link.rs:501`), so no key width a
server picks can change the ticket's cost. The reply's `error` goes
through a total `from_u32` whose unmatched arm is `Error`
(`constants.rs:79-93`). And the unbounded `read_exact` both drivers
document is bounded by the caller: the link and the auth exchange each
run inside `tokio::time::timeout(self.handshake_timeout, ...)`
(`client.rs:515`, `client.rs:556`).

On the inbound side -- `SpiceLinkMess::parse`, which faces a client --
the `caps_offset` arithmetic cannot panic or address outside the body.
`caps_len` is `size.checked_sub(caps_offset)`, so an offset past the
declared body is `BadOffset` (`link.rs:295-299`); the `sub_reader`
that follows resolves through `slice_at`, whose
`offset.checked_add(len)` is filtered against the buffer length
(`reader.rs:339-349`), and
`caps_offset + (size - caps_offset)` is exactly the body length it was
cut from, so it is always in range. An offset *inside* the 18 fixed
bytes is tolerated rather than refused: the capability words are then
read over the connection id and channel type, which is harmless
because `read_vec_u32` still stops at 16 words and the parsed
capability words feed nothing but bit tests. Worth knowing that this
half has no production caller in this repository -- `read_link_mess`
and `SpiceLinkMess::parse` appear only in tests and in external
consumers -- so its rows describe a library contract rather than a
live ryll path.

| Message | Field | What it reaches | Verdict | Evidence |
|---------|-------|-----------------|---------|----------|
| `COMPRESSED_DATA` (usbredir) | `uncompressed_size` (`u32`) | The output buffer `lz4_flex::decompress` builds: with lz4_flex's default `safe-decode` feature this is `vec![0; n]` plus a bounds-checked sink, so a short declaration fails the decode rather than overrunning. Refused above 64 MiB nineteen lines before the call, and the decompressed bytes then go straight into the usbredir parser on this task. Bounded in peak memory; a 5-byte message still buys a 64 MiB zeroing, which is rate (#436) rather than value | bounded | refusal `usbredir.rs:389`, allocation `usbredir.rs:408` |
| `COMPRESSED_DATA` (usbredir) | `compression_type` (`u8`) | A `match` with three arms: 1 decompresses, 0 treats the rest as raw, everything else is a `warn!` and a drop. No value selects an allocation of its own | narrow | `usbredir.rs:382`, `:406-421` |
| `COMPRESSED_DATA` (webdav) | `uncompressed_size` (`u32`) | As usbredir's, into the mux demuxer instead of the usbredir parser, and with the refusal counted in the channel snapshot rather than only logged | bounded | refusal `webdav.rs:582`, counter `webdav.rs:587-589` published at `:771`, allocation `webdav.rs:605` |
| `COMPRESSED_DATA` (webdav) | `compression_type` (`u8`) | As usbredir's: a three-arm `match` with a `warn!` default | narrow | `webdav.rs:576`, `:603-618` |
| `DATA` (usbredir) | the payload bytes | Appended to `UsbredirParser::buf` and parsed into whole usbredir messages, which are drained off the front. The buffer therefore holds at most one incomplete message plus whatever one `DATA` or one decompression delivered, bounded by the 257 MiB framing cap and the 64 MiB LZ4 cap; `Vec::drain` keeps capacity, so the high-water mark is retained for the life of the channel | bounded | `usbredir.rs:365`, `shakenfist-spice-usbredir/src/parser.rs:36`, `:60-67` |
| usbredir header (inside `DATA`) | `length` (`u32`) | The message boundary, and the `to_vec` of the payload. Refused above `MAX_PAYLOAD_SIZE` (16 MiB) with the header drained so the buffer cannot accumulate, before the copy | bounded | `shakenfist-spice-usbredir/src/parser.rs:13`, `:47-56` |
| usbredir header (inside `DATA`) | `msg_type` (`u32`) | A `match` in `parse_payload` whose default arm copies the payload into `UsbredirPayload::Unknown`, and whose handler logs the length and discards it. Every arm's own `read` checks its fixed size first | narrow | `shakenfist-spice-usbredir/src/parser.rs:77-141`, handler `usbredir.rs:739-747` |
| usbredir header (inside `DATA`) | `id` (`u32`) | Echoed as the id of the response this request gets, and logged. Never stored, never arithmetic | narrow | `usbredir.rs:482`, `:991-1001` |
| `HELLO` (usbredir) | `version` (64 bytes, NUL-trimmed) | One `info!` on the usbredir channel and nothing else: not stored on the channel, not put in `UsbredirSnapshot`, and not re-emitted. Sanitised at `hello_version_for_log`, whose doc comment says why it is not an accessor -- `shakenfist-spice-usbredir` cannot depend on the protocol crate, which is `STYLEGUIDE.md`'s single stated exception -- with exactly one production consumer that says so at the call, and a test proving a newline and an escape cannot forge a log line | bounded | sanitiser `usbredir.rs:1125-1127`, its single consumer `usbredir.rs:448`, decode `shakenfist-spice-usbredir/src/messages.rs:85`, `STYLEGUIDE.md:376` |
| `HELLO` (usbredir) | `capabilities` (`u32`) | Stored as `server_caps`, published in the snapshot and logged as hex. ryll never tests a bit of it: the caps it honours are its own `RYLL_CAPS`, sent in its hello | narrow | `usbredir.rs:445`, `:1085` |
| `SET_CONFIGURATION` (usbredir) | `configuration` (`u8`) | A real device gets a USB SET_CONFIGURATION with it, which the kernel validates and may refuse; the virtual disk answers Success and ignores it. Nothing in ryll is sized or indexed by it, and the status is echoed back | narrow | `usbredir.rs:469-495`, `shakenfist-spice-renderer/src/usb/real.rs:239-243`, `virtual_msc.rs:724-726` |
| `SET_ALT_SETTING` (usbredir) | `interface`, `alt_setting` (`u8`) | `interface` selects a claimed interface by number through a linear `find`, then indexes `alt_settings`, a `[u8; 32]`, behind an explicit `< 32` test; `alt_setting` is handed to the device and echoed. The virtual disk ignores both | bounded | `shakenfist-spice-renderer/src/usb/real.rs:249-262`, arm `usbredir.rs:506-528` |
| `GET_ALT_SETTING` (usbredir) | `interface` (`u8`) | Indexes the same `[u8; 32]` behind `if idx < 32`, with an error for anything else | bounded | `shakenfist-spice-renderer/src/usb/real.rs:266-273`, arm `usbredir.rs:529-556` |
| `START_INTERRUPT_RECEIVING` (usbredir) | `endpoint` (`u8`) | Three uses, each bounded before it acts: a `HashMap<u8, JoinHandle>` key whose map is capped at 32 live polls before an insert; an interface lookup that returns `None` for any value at or above 32; and an index into `ep_max_packet_size`, a `[u16; 32]`, which is reached only after that lookup has already rejected the out-of-range values. The polling task it starts then allocates one buffer of that endpoint's max packet size per transfer, on a spawned task | bounded | cap `usbredir.rs:907-911`, guard `shakenfist-spice-renderer/src/usb/real.rs:214-218` applied at `:396`, index `:400` |
| `STOP_INTERRUPT_RECEIVING` (usbredir) | `endpoint` (`u8`) | A `HashMap::remove` key and an `abort` on the handle if one is there; an unknown endpoint does nothing. The status is echoed | narrow | `usbredir.rs:943-949`, arm `usbredir.rs:723-737` |
| `CONTROL_PACKET` (usbredir) | `endpoint`, `request`, `request_type`, `value`, `index` | A control transfer on the attached device. For a real device `request_type` goes through a total `decode_request_type` and the rest are passed to nusb, which hands them to the kernel on the first claimed interface -- arbitrary control access to the device the operator chose to redirect, which is what redirection is; ryll has no device filter and ignores `FILTER_REJECT`. The virtual disk matches them against its own small request set and stalls the rest. Nothing in ryll is sized, divided or indexed by any of them | narrow | `usbredir.rs:575-620`, `shakenfist-spice-renderer/src/usb/real.rs:66-80`, `:279-331`, `virtual_msc.rs:307-376` |
| `CONTROL_PACKET` (usbredir) | `length` (`u16`) | For an IN transfer it is nusb's `ControlIn::length`, so at most 64 KiB is allocated for the response; for the virtual disk it only truncates a descriptor with `min`. The response's own length is ryll's, not the server's | narrow | `usbredir.rs:578-586`, `virtual_msc.rs:336-370` |
| `CONTROL_PACKET` (usbredir) | the data after the header | Copied once by the parser, then sent to the device as the OUT payload, or ignored by the virtual disk. Bounded by the 16 MiB payload cap | bounded | `shakenfist-spice-usbredir/src/parser.rs:110-117`, use `usbredir.rs:585` |
| `BULK_PACKET` (usbredir) | `endpoint` (`u8`) | `is_ep_in` splits the 0-31 numbering into directions by a single comparison, then the interface lookup rejects anything at or above 32 and nusb refuses an endpoint the device does not have. The virtual disk stalls anything that is not its own two endpoints | bounded | `shakenfist-spice-renderer/src/usb/mod.rs:406-408`, guard `usb/real.rs:214-218` applied at `:335` and `:363`, `virtual_msc.rs:757`, `:764` |
| `BULK_PACKET` (usbredir) | `length` and `length_high` (`actual_length()`) | The IN transfer's buffer: `nusb::transfer::Buffer::new(actual_len)` for a real device, a `min` against the pending data for the virtual disk. Refused above 16 MiB before either, with a status reply rather than a silent clamp | bounded | refusal `usbredir.rs:629-645`, use `usb/real.rs:350`, `virtual_msc.rs:490-499` |
| `BULK_PACKET` (usbredir) | `stream_id` (`u32`) | Echoed in the response header and nowhere else | narrow | `usbredir.rs:664-670` |
| `BULK_PACKET` (usbredir) | the data after the header, during a `WRITE(10)` data-out phase | `handle_data_out` appends it and, once the total reaches the SCSI transfer length, writes *the whole accumulated buffer* to the disk image at `lba * 512`. The length written is the server's packet length, up to 16 MiB, not the `remaining` the SCSI command declared, so `MAX_TRANSFER_BLOCKS` (1 MiB) and the `lba + transfer_blocks > block_count` range check both bound a quantity that is not the one used. `write_all` past the end of a read-write image extends the file, so one `WRITE(10)` at the last LBA plus a 16 MiB bulk OUT grows it by 16 MiB, repeatably | open | `virtual_msc.rs:463-468`, write `:660-664`, bounds that miss it `:627-636`, file opened read-write `:259-267` |
| `BULK_PACKET` (usbredir) | the data after the header, as a CBW | `Cbw::parse` refuses anything under 31 bytes and a wrong signature, and copies a fixed 16-byte command block, so every `cb[n]` read in the SCSI dispatch is in range. `cb_length` and `lun` are parsed and never read | bounded | `virtual_msc.rs:156-179`, dispatch `:514-531` |
| CBW command block (usbredir) | `lba`, `transfer_blocks` of `READ(10)` | `do_read`'s `vec![0u8; byte_count]` and a seek. `transfer_blocks` is refused above 2048 (1 MiB) and the range is refused unless `lba + transfer_blocks` is inside the image, both before the allocation; `read_exact` then fails rather than returning short | bounded | `virtual_msc.rs:594-612`, allocation `:653-658` |
| CBW command block (usbredir) | `data_transfer_length`, `tag` | The CSW's residue is a `saturating_sub` of the length against what was produced, and the tag is echoed. Neither sizes anything | narrow | `virtual_msc.rs:431-442` |
| CBW command block (usbredir) | the allocation lengths of `REQUEST_SENSE` and `INQUIRY` | A `truncate` to `min(len, alloc_len)` of a fixed-size buffer ryll built. A short length only shortens the reply | narrow | `virtual_msc.rs:547`, `:568` |
| `INTERRUPT_PACKET` (usbredir) | `endpoint`, the data after the header | An IN endpoint from a server is ignored with a `debug!`; an OUT endpoint writes the data to the device through the same bounded interface lookup. The reply's length field is zero | narrow | `usbredir.rs:681-706`, `usb/real.rs:214-218` |
| `DEVICE_CONNECT`, `EP_INFO`, `INTERFACE_INFO`, `ALT_SETTING_STATUS`, `CONFIGURATION_STATUS`, `INTERRUPT_RECEIVING_STATUS`, `DEVICE_DISCONNECT`, `FILTER_REJECT`, `CANCEL_DATA_PACKET` (usbredir) | every field | Parsed into a typed payload by fixed-size readers and then dropped: these reach either the `_` arm's one `debug!` or an arm that only logs. `InterfaceInfo::interface_count` and the four `EpInfo` arrays are inbound-parsed and never read, since ryll is the side that sends them | narrow | arms `usbredir.rs:566-569`, `:749-751`; readers `shakenfist-spice-usbredir/src/messages.rs:165-250` |
| `DEVICE_DISCONNECT_ACK` (usbredir) | the message itself | Drops the backend (`self.backend = None`) with no further bookkeeping, so a spurious one leaves `redirected_devices` claiming a device that is gone until the next connect or disconnect. A state-tracking wart, not a boundary: nothing is sized or indexed | narrow | `usbredir.rs:570-573` |
| `DATA` (webdav) | the payload bytes | Appended to `MuxDemuxer::buf` and cut into whole mux frames, which are drained off the front. Bounded by the 257 MiB framing cap and the 64 MiB LZ4 cap, with the same retained high-water mark as the usbredir parser | bounded | `webdav.rs:406`, `shakenfist-spice-renderer/src/webdav/mux.rs:47`, `:54-72` |
| `DATA` (webdav) | mux `client_id` (`i64`) | A `HashMap<i64, MuxClient>` key. New ids are refused once 64 clients are live, each existing entry owns a 64 KiB duplex and two spawned tasks, and both the guest's zero-length close frame and the reader task's completion remove the entry and abort its tasks. An id for a client that is not there is a `debug!` | bounded | cap `webdav.rs:456-463`, insert `:529-537`, removal `:419-428`, `:552-558` |
| `DATA` (webdav) | mux `data_size` (`u16`) | The frame's `to_vec`, so at most 65535 bytes per frame, and a zero means "client closed" rather than a zero-length write. A frame straddling two `DATA` messages is held until complete | narrow | `shakenfist-spice-renderer/src/webdav/mux.rs:60-70` |
| `DATA` (webdav) | mux frame data for a live client | `write_all` into a 65536-byte `tokio::io::duplex`, awaited inline on the channel task with no timeout, ahead of a 256-slot response queue the same task is the only drainer of. A guest that fills the queue while a client's request duplex is full deadlocks the channel permanently; short of that, one client whose hyper is not reading stalls every other client, the `PING` replies and the message loop | open | `webdav.rs:434`, duplex `:471`, queue `:130`, drain `:262` |
| `DATA` (webdav) | mux frame data for an unknown client while no directory is shared | One unconditional `warn!` per frame, and a frame can be eleven bytes, so a 64 KiB read can emit about six thousand warn lines. No state and no allocation: a log-volume lever of exactly the kind decision 5 assigns to issue #436, and the default configuration is the one that has it | narrow | `webdav.rs:445-453` |
| `DATA` (webdav) | the HTTP request bytes inside the frames | hyper's HTTP/1.1 parser, with every option left at its default: at most 100 headers and a read buffer that stops at 8192 + 4096 * 100 bytes before the connection is failed. ryll never reads the HTTP bytes itself, so no ryll buffer is sized by a request or header length, and an oversized request kills one client's connection | bounded | `shakenfist-spice-renderer/src/webdav/server.rs:58-67` |
| `DATA` (webdav) | the HTTP request path | dav-server's `DavPath` normalisation, which refuses a path with any byte outside printable ASCII, a `NUL` or `/` in a decoded segment, and a `..` that would climb above the share, before `LocalFs` resolves it under the shared root | bounded | `shakenfist-spice-renderer/src/webdav/server.rs:35-46`, through dav-server's `DavPath::normalize_path` |
| `DATA` (webdav) | the HTTP method and body of a write request | `LocalFs` under the shared directory: a `PUT` body of any length becomes a file there, and `DELETE`, `MOVE` and `MKCOL` act on it. The only gate is the share's `read_only` flag, which switches dav-server to its read-only method set and returns 403; the capability itself -- fill or empty the directory the operator shared read-write -- is the feature, and no wire value sizes a ryll buffer | narrow | `shakenfist-spice-renderer/src/webdav/server.rs:40-42`, tests `:204-241` |
| `DATA` (webdav) | the `Depth` and `X-Litmus` request headers | dav-server answers a `Depth: infinity` PROPFIND with 501 unless the request also carries `X-Litmus`, in which case it walks the shared tree recursively on that client's own task and streams the result through the 64 KiB duplex. A hostile guest can take that path, but it yields no more than one `Depth: 1` request per directory would, and nothing in ryll is sized by either header | narrow | `shakenfist-spice-renderer/src/webdav/server.rs:58-67` (the handler ryll hands them to), channel path `webdav.rs:471-486` |
| `port_server::INIT`/`EVENT` (webdav) | the whole body, including the port name | Nothing at all. The arm is empty by design so the two verbs are counted and logged as known traffic, and the protocol crate has no type for either message, so the port name string and the open flag are never parsed. There is no SPICE value here to validate | narrow | `webdav.rs:389-394`, absence of a reader `shakenfist-spice-protocol/src/constants.rs:544-550` |
| link reply (handshake) | `size` (`u32`) | `vec![0u8; 16 + size]`, the body buffer. Refused above `MAX_LINK_MESSAGE_SIZE` (4096) in the driver before the allocation, and again in the parser before the body sub-reader | bounded | cap `shakenfist-spice-protocol/src/link.rs:24`, driver `:842-850` before the allocation at `:852`, parser `:377-385` |
| link reply (handshake) | `error` (`u32`) | A total `SpiceError::from_u32` whose unmatched arm is `Error`, then a `match` that turns `NeedSecured` into one message and everything else into an `anyhow` string. No arithmetic, no state | narrow | `shakenfist-spice-protocol/src/constants.rs:79-93`, read at `shakenfist-spice-protocol/src/link.rs:391`, used `shakenfist-spice-protocol/src/client.rs:537-545` |
| link reply (handshake) | `pub_key` (162 bytes) | The RSA key ryll encrypts the ticket to. Read as a fixed 162 bytes; DER is tried first, and the raw fallback refuses a modulus over 256 bytes or a zero one and an exponent over 8 bytes, before the `BigUint`s are built. The result is then refused unless its modulus is exactly 128 bytes, so no server-chosen key width can change the cost of the one encryption or the width of the ticket blob | bounded | `shakenfist-spice-protocol/src/link.rs:499-504`, `:529-540`, read at `:394` |
| link reply (handshake) | `num_common_caps`, `num_channel_caps` (`u32`) | `read_vec_u32`, which refuses a count above `MAX_CAP_WORDS` (16) before `Vec::with_capacity` and then reads word by word, so a truncated body is `Truncated` rather than a 4 GiB reservation. This is the site the parser's fuzz target closed | bounded | `shakenfist-spice-protocol/src/reader.rs:284-297`, used `shakenfist-spice-protocol/src/link.rs:403-404`, cap `link.rs:29` |
| link reply (handshake) | `caps_offset` (`u32`) | Read into `_caps_offset` and discarded: the reply's capability words are read sequentially from the current position, as the reference server writes them. Nothing addresses by it | narrow | `shakenfist-spice-protocol/src/link.rs:396-401` |
| link reply (handshake) | the capability words | Bit tests only. `check_client_requirements` tests word 0 for three bits and names the missing ones in an error; the renderer then drops the whole reply (`let (stream, _reply) = ...`), so no server capability reaches channel state | narrow | `shakenfist-spice-protocol/src/link.rs:349-350`, `:656-676`, dropped at `shakenfist-spice-renderer/src/session.rs:391` |
| link reply (handshake) | the reply's arrival, and the auth result's | Both `read_exact` loops wait indefinitely by design, and the caller is what bounds them: the link exchange and the auth exchange each run inside `tokio::time::timeout(self.handshake_timeout, ...)`, so a server that opens a socket and says nothing costs one timeout rather than a parked task | bounded | `shakenfist-spice-protocol/src/client.rs:515-534`, `:556-570` |
| link message (inbound half, no production caller) | `size`, `caps_offset`, `num_common_caps`, `num_channel_caps` | The body sub-reader and the capability words, for the client-facing role this crate exports but ryll does not use. `size` is capped at 4096 before the body is allocated; `caps_offset` past the body is `BadOffset` via `checked_sub`; the sub-reader resolves through `slice_at`, whose `checked_add` is filtered against the buffer length, and `caps_offset + (size - caps_offset)` is exactly the body length, so the region is always in range and no input can panic. An offset inside the 18 fixed bytes is tolerated, not refused: the words are then read over the connection id, which only changes which bits the caller tests | bounded | `shakenfist-spice-protocol/src/link.rs:255-302`, `shakenfist-spice-protocol/src/reader.rs:339-349`, `:284-292` |
| auth ticket (inbound half, no production caller) | the mechanism selector and the 128-byte blob | A `u32` compared against `AUTH_MECHANISM_SPICE` and refused otherwise, then a fixed-size `[u8; 128]` read and RSA-OAEP decrypted; a failed decrypt is `DecryptFailed` and a non-UTF-8 plaintext is `BadUtf8`. No length on the wire chooses anything | bounded | `shakenfist-spice-protocol/src/link.rs:1027-1033`, `:620-631` |

### Server-supplied text

Measured on `develop` at `cc7c7f6`, the base of this phase's branch;
no code is changed by this step.

**What was swept.** Phase 1's `from_utf8_lossy` sweep is confirmed,
with one addition the four-crate framing hid: the grep across all
six workspace crates and `examples/` finds eleven call sites, of
which `ryll/src/web/signalling.rs:787` is the extra one and is
inside `#[cfg(test)] mod tests` (the module opens at
`signalling.rs:575`). The other ten are the eight the plan
already names plus `shakenfist-spice-usbredir/src/messages.rs:85`,
which is the hello version's own decode and so the far end of the
row phase 1 closed in the renderer. The companion greps add
nothing: `from_utf8_unchecked` and `char::from_u32` have no hits at
all; `String::from_utf8` adds `ryll/build.rs:52` (a `git` child
process's own output), `link.rs:633` (the inbound auth ticket) and
`control/server.rs:488` (a line from the operator's own control
socket), the rest being test code; `str::from_utf8` adds
`ryll/src/web/inputs.rs:153`, plus a `dlsym` symbol name ryll
chose itself in the compression crate's VA-API probe
(`jpeg.rs:1257`); and
`to_string_lossy` and `CStr` add only `metrics.rs` thread names,
`usb/mod.rs:433` (a local file name) and `jpeg.rs:1336` (libva's
own error string). `CString` has no hits.

**The accessor rule has nothing else to cover in the protocol
crate, and that is the sweep's main structural finding.** No
message type in `shakenfist-spice-protocol/src/messages/` has a
field of type `String`, `&str` or `Cow<'_, str>` -- the grep for
one returns nothing across all nine modules -- and neither
`SpiceLinkMess` nor `SpiceLinkReply` has one either
(`shakenfist-spice-protocol/src/link.rs:151`, `:316`). The only
text any of them exposes is `Notify::message_text()`
(`messages/common.rs:255`), which sanitises, over a
`message: Vec<u8>` that stays raw for a capture. So the whole of
ryll's SPICE text surface is one accessor plus the usbredir hello,
and the places text still reaches a human unsanitised are outside
the protocol crate entirely.

**Two conventions do the work the accessor does, in places the
accessor cannot reach, and both are worth naming because rows below
lean on them.** First, `{:?}` on a `str` escapes every character
`is_refused` refuses: Rust's `escape_debug` escapes `\t`, `\r`,
`\n`, the quote and backslash, and then every character that is not
printable, which by general category is Cc, Cf, Cs, Co, Cn, Zl, Zp
and Zs other than space. That covers C0, C1 and `DEL` (Cc),
`U+2028` (Zl) and `U+2029` (Zp), and the whole `Bidi_Control` set
(Cf) -- checked by running the 79 characters `is_refused` refuses
through `format!("{:?}", ..)` and confirming none survives. Second,
`logging::hex_dump`'s printable column admits only `0x20`-`0x7e`
and writes `.` for everything else
(`shakenfist-spice-protocol/src/logging.rs:294-300`), so the
generic unknown-opcode dump that every channel falls back to cannot
carry a control character into a log line.

**Gateway rows (decision 6): none from this step.** The RDP
clipboard bridge is step 2b's held row and is not re-reported here.
Nothing else server-supplied crosses to a third party: the
`shakenfist-spice-webrtc` crate holds no server-derived string at
all (its only `String`s are the browser's own SDP at
`bridge.rs:1064` and `:2126` and ryll's own gathering progress at
`gathering.rs:56`), the browser control channel's whole vocabulary
is two payloads with no text in either (`ryll/src/web/control.rs:
58-72`), and the RDP frontend's client-facing paths carry pixels,
PCM and cursor bitmaps. The RDP clipboard's other direction, the
client's text going to the guest, logs only a byte count
(`shakenfist-spice-rdp/src/clipboard.rs:404-407`). So zero rows
are held.

**The alarming row is webdav, and it is not in ryll's own code.**
`dav-server` logs the guest's request target at `debug!`, which
`--verbose` turns on -- and `--verbose` is what every
troubleshooting instruction and every bug report asks for. The two
rows below give the detail. The bridge that makes a dependency's
`log` record reach ryll's own log is
`tracing_subscriber`'s default `tracing-log` feature, which ryll
does not disable (`ryll/Cargo.toml:115`) and whose
`SubscriberInitExt::init` installs a `LogTracer`, so the
`info`/`debug` directive `log_directive` builds
(`ryll/src/main.rs:1237`) applies to every target rather than only
to ryll's.

**The two deprecated character ranges decision 3 names are
recorded below as `narrow`, with that decision's reasoning.** They
are not closed here, this phase changes no code, and they go to the
master plan's *Future work* rather than to phase 3's worklist. The
zero-width question is settled by the same decision and is not
reopened.

| Message | Field | What it reaches | Verdict | Evidence |
|---------|-------|-----------------|---------|----------|
| `NotificationEntry` (the store) | `message` | The only text field the type has, and every SPICE path fills it from the sanitising accessor's output; the non-SPICE paths fill it from ryll's own format strings (`app/events.rs:360`, `auto_snapshot.rs:314`, `session.rs:318`). It is rendered in the egui panel and serialised into `notifications.json` | bounded | type `shakenfist-spice-renderer/src/notification.rs:59`, rendered `ryll/src/app/ui/notifications_panel.rs:119`, serialised `ryll/src/bugreport.rs:1819` |
| bug report `metadata.json` | `description`, for a notification-triggered report | The report's own summary line, which the `STYLEGUIDE.md` section calls a rendered destination. It is built as `format!("notification: [{}] {}", sev_label, notification.message)`, and that message is the sanitised accessor's output, so the report renders sanitised text -- the claim checks out | bounded | `ryll/src/bugreport.rs:2283`, into `metadata_json` at `:1930` and the zip entry at `:2320` |
| `webdav` guest HTTP (via `spicevmc_server::DATA`) | the request target's percent-decoded path | `dav-server`'s `debug!("== START REQUEST {method:?} {path}")`, which is ryll's stderr and `/tmp/ryll.log` under `--verbose`. `normalize_path` requires the raw target to be printable ASCII and *then* percent-decodes each segment, refusing only NUL and `/` in the result, so `%0A` is a newline and `%1B` is an ESC in the logged text; `DavPath`'s `Display` is `as_pathbuf().display()`, which writes those bytes through. Nothing between the mux and hyper sanitises | open | ryll's site `shakenfist-spice-renderer/src/webdav/server.rs:60`, reached from `channels/webdav.rs:478`; the decode is `dav-server-0.12.0` `src/davpath.rs:101-150` and the log line `src/davhandler.rs:605` |
| `webdav` guest HTTP (via `spicevmc_server::DATA`) | the raw request URI | `dav-server`'s three method-refusal `debug!`s, which log `req.uri()` before any path normalisation. The `http` crate's path scanner admits every byte at or above `0x80` as long as the whole target is UTF-8, so the 8-bit CSI `U+009B` and the `Bidi_Control` characters reach the log line verbatim, where C0 and `DEL` do not. Same destinations and same `--verbose` condition as the row above | open | ryll's site `shakenfist-spice-renderer/src/webdav/server.rs:60`; the scanner is `http-1.5.0` `src/uri/path.rs:467-513` and the log lines `dav-server-0.12.0` `src/davhandler.rs:475`, `:496`, `:506` |
| `webdav` hyper connection error | the `anyhow` message from `serve_client` | One `debug!` per client task. hyper's `Error` names which framing or parse rule failed and carries no request bytes, and neither does `httparse`'s, so no guest byte reaches this line | narrow | `shakenfist-spice-renderer/src/webdav/server.rs:67`, logged at `channels/webdav.rs:479` |
| HTTP proxy CONNECT response | the status line, in all four error variants | `ConnectError`'s `Display`, which reaches the connection error, a log line and the GUI's error modal. Every one of the four variants carries `quote_status_line`'s output, which lossily decodes, passes `sanitise_untrusted` and truncates to a character cap, and the variants then quote it with `{0:?}` on top | bounded | `shakenfist-spice-protocol/src/proxy.rs:480-487`, applied at `:442` and carried by the variants at `:169`, `:175`, `:183`, `:187` |
| TLS server certificate | a subject attribute's own value | `HostSubjectError::Mismatch`'s `reason`, which reaches a `warn!` and the connection error the GUI shows. The value is the certificate's, so the server chose it, and it is not sanitised -- but it is interpolated as `{got:?}`, and `str`'s `Debug` escapes every character `is_refused` refuses, as the prose above establishes by test | narrow | `shakenfist-spice-protocol/src/host_subject.rs:221-223`, rendered at `shakenfist-spice-protocol/src/client.rs:114` |
| any channel's failure | `ChannelEvent::Error`'s `message`, and `DisconnectCause::error_message` | An `error!`, a connection notification, and both `metadata.json`'s `description` and `channel-state.json` in an auto-disconnect bug-report zip -- a rendered destination three ways. Every channel error is a static `.context()` or `anyhow!` over a `LinkError` or an `io::Error`, and `LinkError`'s `Display` interpolates only integers, hex byte arrays and `&'static str`, so no server byte reaches it | narrow | built `shakenfist-spice-renderer/src/session.rs:583-590`, variants `shakenfist-spice-protocol/src/reader.rs:21-113`, consumed `ryll/src/bugreport.rs:2176-2179` |
| auth ticket (inbound half) | the decrypted plaintext `String` | Returned to the caller of `read_auth_ticket` and nowhere else. This is the server-role half of the handshake that the crate exports and ryll does not use, so the string has no production consumer at all, let alone a rendered one; a non-UTF-8 plaintext is `BadUtf8` rather than a lossy decode | narrow | `shakenfist-spice-protocol/src/link.rs:633`, returned at `:1019` |
| usbredir device strings | `UsbDeviceInfo::name`, and `backend.description()` | `label()` into the egui USB panel, an `info!` on connect, and a `UsbDeviceConnected` notification. Unsanitised -- and not server-supplied: `name` is the host's own USB descriptor read through `nusb`'s `product_string()`, or a local file name for a virtual disk, so the SPICE server has no influence over it. `RedirectedDevice`, the one that does reach the snapshot, carries no string at all. A hostile *physical* device is a different threat model and is not in this plan's scope | narrow | filled `shakenfist-spice-renderer/src/usb/real.rs:105-108` and `usb/mod.rs:430-437`, rendered `ryll/src/app/ui/usb_panel.rs:366`, snapshot type `shakenfist-spice-renderer/src/snapshots.rs:848` |
| channel snapshots | `mjpeg_decoder_backend`, `video_decoder_backend`, `image_type`, `event_type`, `device`, `sample_format`, `output_error` | `channel-state.json` in every bug-report zip and parts of the egui stats bar. These are the only `String` fields in the whole snapshot tree, and not one is filled from a wire field: five are labels ryll chose for an enum it decoded, and `device` and `output_error` are `cpal`'s strings for the local audio device | narrow | `shakenfist-spice-renderer/src/snapshots.rs:116`, `:123`, `:130`, `:382`, `:681`, `:689`, `:790` |
| `runtime-metrics.json` | per-thread names | The zip entry a bug report writes, and a rendered one. The names are ryll's own threads, read from `/proc/self/task/*/comm` or `pthread_getname_np`; no server value names a thread | narrow | `shakenfist-spice-renderer/src/metrics.rs:272`, `:702-703`, written `ryll/src/bugreport.rs:2338` |
| visual digest (`digest-decode`, off by default) | `Event::Keypress::unicode`, a `char` | A `serde_json` value on the control socket's `digest_updated` event. One `char` per record, from a QR code in the guest's own framebuffer, and it reaches no log line and no UI label -- the `debug!` beside it logs counts and hashes only, and the control socket's consumer is an automation client reading JSON | narrow | `shakenfist-spice-renderer/src/digest.rs:98-112`, emitted `shakenfist-spice-renderer/src/control/server.rs:974`, field `shakenfist-visual-digest-0.1.1` `src/events.rs:79` |
| browser control channel | an undecodable control payload | One `debug!` when the JSON does not parse. The payload is the browser's rather than the server's, so it is outside this sweep's threat model either way, and it is interpolated as `{:?}` on an `Option<&str>`, which escapes every refused character | narrow | `ryll/src/web/inputs.rs:147-155` |
| `sanitise_untrusted` | `U+FFF9` to `U+FFFB`, the interlinear annotation marks | Every destination a sanitised string reaches, unchanged. Deprecated for interchange and absent from every living script, so refusing them would cost no legitimate text -- but they can only hide text from a reader, not forge a record, drive a terminal or reorder the rendering, which is what the function exists to stop. Recorded rather than closed, per decision 3, and deferred to the master plan's *Future work* | narrow | `shakenfist-spice-protocol/src/text.rs:64-84` |
| `sanitise_untrusted` | `U+E0001` LANGUAGE TAG | As the row above: deprecated since Unicode 5.1, costs no legitimate text to refuse, and hides rather than forges. Same disposition under decision 3 | narrow | `shakenfist-spice-protocol/src/text.rs:64-84` |

**Verdict count for this group: 16 rows -- 3 `bounded`, 11
`narrow`, 2 `open`**, after assembly moved this step's `NOTIFY` and
unknown-opcode rows into *Shared arms* and merged its usbredir
hello and guest clipboard rows with the rows steps 2d and 2b wrote
for the same fields. Both remaining `open` rows are the webdav
request target, which is one problem with two log sites. Nothing in
ryll's own SPICE message handling reaches a log, a label or a
report with unsanitised server text, which is the convention
working -- the hole is in a dependency that ryll's log directive
turns on and its accessor rule never touches.

## Three or thirty

**Three, and not in the shape the plan expected: 223 rows end at
12 `open`, of which only three are an unrefused message value of
the kind phase 1 found -- the other four actionable rows are a
decompressor's dictionary, a deadlocked task and a dependency's
own log lines -- while four of the five held rows are gateway
rows, which is more than phase 1 found in one afternoon, so the
client-side boundary is in better repair than three-in-an-afternoon
suggested and the gateway position is where the work actually is.**

The numbers behind that sentence. 77 rows are `bounded` by an
explicit check applied before the thing it governs and 134 are
`narrow` -- a value whose every bit pattern is harmless at every
use -- which is what a boundary in repair looks like. `cursor`,
`inputs` and everything in `playback` that is not re-emitted have
no `open` row against ryll itself at all, and no message type in
the protocol crate turned out to have a `String`, `&str` or
`Cow<str>` field at all, so the whole text half of the mission
reduces to the two accessors phase 1 closed. Against
that, four of the twelve `open` rows are values ryll re-emits to a
third party, and the inventory could not even publish them. On the
one side of ryll the convention phase 1 wrote is nearly finished;
on the other it has not started, and the master plan's framing --
that the gateway position is what makes this worth doing now -- is
what the table found.

## Worklist for phase 3

Seven of the twelve `open` rows are actionable in phase 3. The
other five are in *Held rows* below. The entries are grouped by the
shape of the fix rather than by message type, because only the
first group is the shape the phase 1 convention describes, and
phase 3's commits follow these groups.

### Group 1: message-value refusals

These three are the `PlaybackStart::playable` / `starts_refused`
pattern exactly: a named predicate on the message type, a refusal
of the whole message in the arm that parsed it, a `warn_once!` key
and a snapshot counter. Phase 3 does these first, because the
convention already covers them and `STYLEGUIDE.md` needs no change
to accommodate them.

1. **`CHANNELS_LIST.num_of_channels` -- unbounded channel fan-out.**
   Refuse in the arm at `main_channel.rs:1139-1173`, before the
   list is cloned onto the orchestrator's oneshot and the event
   bus. Predicate: `ChannelsList::linkable` on
   `shakenfist-spice-protocol/src/messages/main.rs`, beside the
   parse bound at `:90`, bounding the entry count to something a
   real server sends (spice-server sends one `Display` per monitor
   and one of each other type). Counter: `channel_lists_refused` in
   the main channel's snapshot. The second half is not a message
   value and belongs in the same commit: `plan_channel_links`
   (`shakenfist-spice-renderer/src/session.rs:1286-1308`) holds
   `Inputs`, `Usbredir` and `Webdav` to one each through
   `seen_single` and lets `Display`, `Cursor` and `Playback`
   repeat, so a de-duplicated or capped link plan is the thing that
   actually bounds the sockets, tasks and per-channel image-cache
   budgets.
2. **`STREAM_ACTIVATE_REPORT.max_window_size` -- the clamp is off
   by one against its own stated purpose.** Fix at the clamp,
   `display.rs:240-250`, reached from the arm at `:2231-2241` and
   read by the predicate at `:219-228`; the clamp's own comment at
   `:135-141` says preventing one report per inbound frame is why
   it exists, and a window of 1 does exactly that because
   `report_num_frames` is already at least 1 when the predicate
   runs. Predicate: `StreamActivateReport::reportable` on
   `shakenfist-spice-protocol/src/messages/display.rs`, so the
   floor is a named constant next to the message rather than a
   magic 5 in the renderer. Counter: `activate_reports_refused` in
   the display snapshot, beside the existing
   `streams_rejected_total` at `display.rs:1792`.
3. **`BULK_PACKET` data-out length -- the virtual MSC writes the
   accumulated buffer, not the declared transfer.** Fix at
   `shakenfist-spice-renderer/src/usb/virtual_msc.rs:463-468`,
   which must write `remaining` bytes rather than `self.write_buf`
   whole before `do_write` seeks and `write_all`s at `:660-664`;
   the bounds that exist, `MAX_TRANSFER_BLOCKS` and the
   `lba + transfer_blocks > block_count` check at `:627-636`,
   govern the declared length and not the written one. Predicate:
   `BulkPacket::fits_transfer(remaining)` on
   `shakenfist-spice-usbredir/src/messages.rs`, beside the existing
   `MAX_PAYLOAD_SIZE` refusal in
   `shakenfist-spice-usbredir/src/parser.rs:47-56`. This is the one
   row where the predicate cannot live in
   `shakenfist-spice-protocol`: `shakenfist-spice-usbredir` must
   not depend on that crate, which is the exception
   `STYLEGUIDE.md:376` already states for the hello version string,
   and phase 3 should record the same reason beside it. Counter:
   `bulk_writes_refused` in `UsbredirSnapshot`, which is also the
   natural place to close the counter gap step 2d found -- usbredir
   counts its 64 MiB LZ4 refusal nowhere, where webdav counts it at
   `webdav.rs:587`.

### Group 2: a dictionary-membership check in the decompressor

4. **GLZ `image_dist` -- 100 ms wait per cross-reference to a
   never-inserted id.** Fix inside the decompressor, at the
   per-reference wait
   (`shakenfist-spice-compression/src/glz.rs:508-545`), where the
   tombstone fast path at `:488-506` already exists for ids the
   byte cap evicted after an insert and covers nothing for an id
   that was never inserted at all; the source id is computed at
   `:478` and the reference loop is at `:342`, awaited inline on
   the display channel's own task at `display.rs:2624`. There is no
   predicate to propose and no message type to put one on: the
   value is a field of a compressed stream rather than of a SPICE
   message, so the check belongs on the dictionary itself -- a
   membership test that fails a reference to an id the dictionary
   has never held, rather than waiting for it to arrive. Counter:
   `cross_refs_refused` in the display snapshot. Phase 3 should
   record in the commit that this row is why the convention's
   "validate where it is stored" wording does not reach every
   `open` row: there is no store and no message, only a decoder's
   own input.

### Group 3: concurrency

5. **webdav mux `DATA` -- the channel task deadlocks, with no
   timeout in the cycle.** Fix at `channels/webdav.rs:434`, the
   inline `write_half.write_all(&frame.data).await` on the
   channel's own task, into the 65536-byte duplex built at `:471`,
   ahead of the 256-slot response queue at `:130` that the same
   task is the only drainer of at `:262`. No predicate and no wire
   value: nothing a guest sends is out of range, and the fix is
   structural -- a timeout on that await, a `try_send` with a drop
   policy, or moving the write onto the per-client task that owns
   the duplex. Counter: `mux_writes_timed_out` in the webdav
   snapshot, beside the existing
   `decompressed_size_limit_exceeded_count` published at
   `webdav.rs:771`.

### Group 4: dependency configuration

These two rows are one fix. Neither is a value ryll parses: the
string never exists in ryll's memory, so no accessor and no
predicate can reach it, and the only lever is which targets ryll's
own subscriber admits at `debug`.

6. **webdav percent-decoded request path reaching ryll's log.**
   ryll's own site is
   `shakenfist-spice-renderer/src/webdav/server.rs:60`, where the
   request is handed to `dav-server`, reached from
   `channels/webdav.rs:478`; the log line is `dav-server-0.12.0`
   `src/davhandler.rs:605` and the decode that puts a newline in
   the path is `src/davpath.rs:101-150`. The fix is in ryll's
   logging configuration: the `log_directive` built at
   `ryll/src/main.rs:1237` applies `--verbose`'s `debug` to every
   target, and the `tracing-log` bridge that carries a
   dependency's `log` record into ryll's subscriber is a default
   feature of `tracing-subscriber` that `ryll/Cargo.toml:115` does
   not disable. Scoping the directive to ryll's own targets, or
   filtering the `dav-server` target specifically, closes it.
7. **webdav raw request URI reaching ryll's log.** The same fix
   and the same site: `dav-server`'s three method-refusal
   `debug!`s at `src/davhandler.rs:475`, `:496` and `:506` log
   `req.uri()` before normalisation, and the `http` crate's path
   scanner (`http-1.5.0` `src/uri/path.rs:467-513`) admits every
   byte at or above `0x80`, so the 8-bit CSI and the
   `Bidi_Control` characters reach the line verbatim.

   **No counter applies to either row**, and that is worth stating
   rather than inventing one. A counter counts refusals, and
   nothing is refused here: ryll does not see the string, so there
   is no site at which to increment anything. The observable the
   fix changes is which targets the subscriber admits, which is a
   configuration assertion and belongs in a test over
   `log_directive`, not in a snapshot.

## Held rows

Five `open` rows are not in the phase 3 worklist, and this section
says what holds each. They are counted in the verdict totals above
and named in the table by message and field, which is what decision
6 permits.

**Four are held under decision 6, because their victim is a third
party across the RDP or WebRTC boundary.** The exploitation detail
went to the operator in each step's hand-back and is not written
into this plan or the master plan. Phase 4 owns all four, and the
operator confirmed during step 2d that they stay held for phase 4
rather than having their fixes pulled forward into phase 3:

* `AGENT_DATA / VD_AGENT_CLIPBOARD`, field `data`, across the RDP
  boundary (step 2b).
* `CURSOR_INIT` and `CURSOR_SET`, fields `header.width` and
  `header.height`, across the WebRTC boundary (step 2c).
* `PLAYBACK_DATA`, field `data`, across the RDP and WebRTC
  boundaries (step 2c). Issue #692 is the filed half of this one.
* `PLAYBACK_DATA`, the frame count read from the Opus TOC byte,
  across the same two boundaries (step 2c).

**One is held by the master plan's own scope.** The guest
clipboard's content reaching the host clipboard
(`AGENT_DATA / VD_AGENT_CLIPBOARD`, `data` content, at
`main_channel.rs:2105`) is `open` on decision 2's mechanical test,
but open question 4 of
[PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/)
holds the decision and the master plan's *What is deliberately not
in scope* counts clipboard text the user copied as content. Phase 3
must not treat it as a worklist item until that question is
answered; the current answer is to do nothing, log byte counts
only, and record the reasoning.

## What phase 5's guard has to catch

One line per `open` row, phrased as the property a handler-level
fuzz or property target would assert. This is a list of what the
guard must catch, not a design: phase 5 owns open questions 1 and
2 and decides where the target lives and whether CI can hold it to
a memory ceiling.

1. No sequence of messages makes one image's decode hold its
   display channel's task for longer than a single cross-reference
   timeout, whatever ids its GLZ stream references.
2. No `STREAM_ACTIVATE_REPORT` makes ryll send more than one
   `STREAM_REPORT` per *N* inbound stream frames, for a stated *N*
   greater than one.
3. No single message makes ryll open more than *N* sockets, spawn
   more than *N* tasks, or commit more than *N* of image-cache
   budget, for a message of *M* bytes.
4. No sequence of messages makes ryll write more bytes to a virtual
   disk image than the SCSI command that opened the data-out phase
   declared, or write outside the image's own block count.
5. No sequence of mux frames leaves the webdav channel unable to
   answer a `PING` -- the liveness property, which is the one a
   value-oriented guard would miss entirely.
6. No byte a guest sends reaches a log line as a character outside
   the set `is_refused` permits, whichever crate emits the line.
   (Covers both webdav log rows.)
7. For `VD_AGENT_CLIPBOARD`'s `data` into the host clipboard, no
   property can be asserted until open question 4 decides what the
   host clipboard may receive; until then the guard's assertion is
   the allocation one -- a message at the 100 MiB cap costs a
   bounded multiple of its own length and not an unbounded one.
8. No sequence of messages makes ryll re-emit
   `AGENT_DATA / VD_AGENT_CLIPBOARD`'s `data` across the RDP
   boundary without the validation phase 4 settles on.
9. No sequence of messages makes ryll re-emit `CURSOR_INIT` or
   `CURSOR_SET`'s `header.width` and `header.height` across the
   WebRTC boundary without the validation phase 4 settles on.
10. No sequence of messages makes ryll re-emit `PLAYBACK_DATA`'s
    `data` across the RDP or WebRTC boundary without the
    validation phase 4 settles on.
11. No sequence of messages makes ryll re-emit `PLAYBACK_DATA`'s
    Opus frame count across the RDP or WebRTC boundary without the
    validation phase 4 settles on.
12. **A question, not a property, and the one this phase's own
    findings put to phase 5:** does the convention need a second
    half about what reaches ryll's subscriber from crates ryll does
    not own? "Sanitise in the accessor" cannot cover text a
    dependency logs, because ryll never holds the string, and a
    handler-level target that drives ryll's own parsers will never
    see it. The two webdav log rows are the worked example: the
    bytes arrive as a SPICE message, are handed to `dav-server`
    unread, and come back out of ryll's own log. Phase 5 should
    decide whether the guard asserts something about the
    subscriber's admitted targets, whether that is a consistency
    audit rather than a test, or whether the convention simply
    gains a rule about enabling `debug` for foreign targets.

## Execution notes

**2026-11-28 (+1100).** Back brief answered before any step ran:
decision 6 (hold a gateway row) and decision 3 (invisible
characters stay passed) both stand as planned. Steps run in
`../ryll-wt-untrusted-p02` on branch
`untrusted-value-sweep-phase-02-inventory`, sequentially.

* **Step 2a** (Opus 5, high effort) inventoried `display` in 81
  rows. The management session reproduced its GLZ finding against
  the tree, re-ran both done-criteria commands, and spot-checked
  four `narrow` rows (`SURFACE_CREATE.flags`, `DRAW_ROP3`,
  `INVALIDATE_LIST`'s entry count and `STREAM_DESTROY.id`) against
  their cited lines. All four hold.

* **Two counting errors in this plan were the step's finding, not
  its mistake.** The arm-count command in the brief and in the
  *Definition of done* required ` =>` immediately after a single
  verb, so it could not match a two-verb arm. The real counts are
  82 arms over 85 verbs, not 79 over 82, and display is 31 arms
  over 33 verbs rather than 29. The command, the counts and the
  step 2a brief are corrected above. The `awk` citation check was
  wrong in the same way -- it matched the step table and reported
  five false positives -- and is replaced by one that prints
  `rows=81 bad=0`.

* **One verdict was changed in review, from `bounded` to
  `open`:** `STREAM_ACTIVATE_REPORT`'s `max_window_size`. The step
  called it `bounded` and said in the same cell that a window of 1
  still means one report per frame; that is the definition of
  `open` under decision 2, and the clamp's own comment
  (`display.rs:135-141`) says preventing exactly that behaviour is
  why the clamp exists. Substituting 5 for zero is off by one
  against its stated purpose. Display therefore ends at 32
  `bounded`, 47 `narrow`, 2 `open`.

* **The GLZ cross-reference row is the serious one, and it is
  reachable today.** A never-inserted `source_id` has no tombstone,
  so it falls to a 100 ms wait *per reference*
  (`shakenfist-spice-compression/src/glz.rs:508-545`), awaited
  inline on the display channel's own task
  (`display.rs:2624`). `skip_unsatisfied_reference` advances the
  output index by `length * 4`, so a stream of minimum-length
  references stalls the channel for hours on one image, and
  `was_evicted` is true only for ids the cap dropped after an
  insert. Its fix is not shaped like a message refusal -- it is a
  tombstone or a dictionary-membership check in the decompressor,
  not a predicate on a message type -- so whether it belongs in
  phase 3 or in an issue of its own is a question for the gate
  before step 2f.

* **Two incidental correctness gaps**, recorded by the step and
  neither a boundary problem: `STREAM_CLIP` is parsed and
  discarded, so a stream's clip is never applied, and several
  `STREAM_CREATE` and `STREAM_DATA_SIZED` fields are parsed and
  never read. Out of scope for this plan; candidates for issues.

* **Step 2b** (Opus 5, high effort) inventoried `main` and the
  `vd_agent` sub-messages in 43 rows: 9 `bounded`, 31 `narrow`, 3
  `open`, with one of the three held under decision 6. The
  management session reproduced the `CHANNELS_LIST` finding, the
  two answers below and the held row against the tree.

* **The second serious row is `CHANNELS_LIST`, and it is the
  playback finding's shape exactly.** `check_count`
  (`shakenfist-spice-protocol/src/reader.rs:310-325`) bounds the
  channel count only by the bytes left in the body, two per entry
  against a `MAX_MESSAGE_BODY` of `MAX_IMAGE_PIXELS * 4 + 1 MiB`,
  and nothing refuses it afterwards: `plan_channel_links`
  (`session.rs:1286-1288`) returns `ChannelLink::Open` for every
  `Display` and `Cursor` entry unconditionally, with no
  de-duplication, where `seen_single` holds `Inputs`, `Usbredir`
  and `Webdav` to one each. A repeated entry therefore costs a TCP
  connect, a link handshake, a spawned task and a channel with its
  own receive buffer and image-cache budget, per repeat, a task
  boundary and three functions from the arm that parsed the count.

* **The two questions the brief set are answered, and one of them
  closes a provision this plan made.** Agent tokens: no, a
  server-chosen count's only use is `while agent_tokens > 0` in
  `flush_agent_queue`, and the queue is capped at 32 by ryll's own
  `MAX_QUEUED_AGENT_MESSAGES`. The notification store: capped, at
  `NOTIFICATION_STORE_CAP` of 500 with a 30-second duplicate fold
  (`ryll/src/notifications.rs:34,76-110`), so it is `bounded` and
  the `open` row decision 5 provided for does not exist.

* **The master plan said the RDP clipboard bridge was already
  handled correctly, and it is not, in one direction.** Its
  *Situation* section listed the bridge as one of two worked
  examples of narrowness, "size-capped" among them. The cap guards
  one direction only. The master plan's bullet is corrected in the
  same commit as this step: the narrowness of *format* still holds
  and is still the pattern, the size claim is withdrawn, and the
  bridge is now named as an open question for phase 4 rather than
  as an example. The detail stays held under decision 6.

* **One row is `open` and held by the master plan's own scope**,
  which step 2f's worklist has to handle: the guest clipboard's
  content reaching the host clipboard unsanitised is `open` on
  decision 2's mechanical test, but open question 4 holds the
  design and the plan counts clipboard text as content a human
  asked for. A held-open row does not go into the phase 3
  worklist; it goes into a list of its own, with what holds it.

* **Three brief corrections from the step, all mine.** There is no
  `VD_AGENT_ERROR` message type -- it is value 2 of
  `VdAgentReply::error`, recorded as a field. An inbound
  `VD_AGENT_MONITORS_CONFIG` is never parsed in production, being
  client-to-agent only, so it reaches the `_` debug arm and its
  count bound governs only ryll's own encode. And
  `VD_AGENT_MAX_DATA_SIZE` is not applied to anything a server
  sends: its one production use is the outbound chunk size.

* **Step 2c** (Opus 5, **high** effort, where its row says
  medium) inventoried `cursor`, `inputs` and the rest of
  `playback` in 53 rows: 14 `bounded`, 36 `narrow`, 3 `open`, all
  three of the `open` rows held under decision 6. The effort was
  raised because both earlier steps found a reachable availability
  problem in a place a lighter pass would have written off as
  narrow; on the evidence of what this step found, the raise paid
  for itself. Later steps keep the effort their rows give them
  unless the same argument applies.

* **Playback is where the gateway rows are, and this is the
  evidence that phase 4 is the serious phase, not phase 3.** All
  three of this step's `open` rows cross the RDP or WebRTC
  boundary and are therefore held and reported rather than
  described. Nothing in cursor, inputs or playback is `open`
  against ryll itself. The master plan's framing -- that the
  gateway position is what makes this plan worth doing now -- is
  what the inventory is finding.

* **`MAX_MESSAGE_BODY` is 257 MiB, not 269.** It is
  `MAX_IMAGE_PIXELS * 4 + 1 MiB` with `MAX_IMAGE_PIXELS` at 64 Mi
  (`shakenfist-spice-compression/src/limits.rs:32`), which is
  exactly 257 MiB. Step 2b's rows said "about 269 MiB", a decimal
  conversion of the same number; corrected everywhere it appeared.

* **The `PLAYBACK_VOLUME` assertion checks out, both halves.** The
  arm stores `volume.volumes` and clones it into the snapshot and
  does nothing else (`channels/playback.rs:1360-1363`, `:1657`);
  `VolumeControl` is never touched from the playback dispatch, its
  only non-test callers being the GUI stats bar, and `set_volume`
  stores `v.min(100)` (`channels/volume.rs:32`). `MUTE` is the
  same shape. The master plan is right, and now checked.

* **Two brief corrections from the step.** `cursor_server::TRAIL`
  has an arm but no message type: it logs one `debug!` and parses
  nothing (`channels/cursor.rs:391-393`), so listing it as a place
  where a server-chosen value lands was wrong. And `CURSOR_INIT`'s
  trail fields are parsed and never read.

* **Step 2d** (Opus 5, high effort) inventoried `usbredir`,
  `webdav`, the shared arms and the link handshake in 57 rows: 26
  `bounded`, 29 `narrow`, 2 `open`, no held rows. Both `open` rows
  were reproduced against the tree before the commit. Michael's
  answer on the gateway rows, given during this step, is that they
  stay held for phase 4 as decision 6 planned.

* **The virtual mass-storage write is the same bug as the
  `STREAM_ACTIVATE_REPORT` row: the clamp guards the wrong
  quantity.** `handle_data_out` writes `self.write_buf` whole
  (`shakenfist-spice-renderer/src/usb/virtual_msc.rs:463-468`),
  not the `remaining` bytes the SCSI command declared, so the
  written length is whatever the server's bulk-OUT payload
  delivered -- up to the parser's 16 MiB -- while
  `MAX_TRANSFER_BLOCKS` and the `lba + transfer_blocks >
  block_count` check bound only the declared length (`:627-636`).
  `do_write` seeks to `lba * BLOCK_SIZE` and `write_all`s the
  buffer (`:660-664`), so a one-block `WRITE(10)` at the last LBA
  carrying a 16 MiB payload grows the image past its own block
  count, repeatably. It needs an operator who shared a writable
  image -- `read_only` is refused with `DATA_PROTECT` at `:620` --
  and the row says so.

* **webdav's channel task can deadlock, and nothing times it
  out.** The channel's `select!` loop is the only drainer of a
  256-slot response queue (`channels/webdav.rs:130`, drained at
  `:262`), and one of its own branches `write_all`s request bytes
  inline into a 64 KiB duplex (`:434`). Fill the response queue
  and hyper stops reading, so `write_all` parks the loop, so the
  queue is never drained. A cycle with no timeout anywhere in it.

* **Three brief corrections from the step, all mine, all
  checked.** `DISCONNECTING` is not a shared arm: `main_channel.rs`
  is the only channel with one. The handshake lines I pointed at
  (`link.rs:287-302`) are the *inbound*, client-facing parse with
  no production caller in the repository; the server reply's
  counts are read at `:396-404`, where `MAX_CAP_WORDS` bounds them
  and `caps_offset` is explicitly advisory. And the usbredir
  endpoint bound is applied before the index it governs, not after:
  `find_interface_for_endpoint`'s `idx >= 32` check runs first.

* **The LZ4 question the brief set is answered: no bomb, but a
  cheap allocation.** Both channels cap the declared uncompressed
  size at 64 MiB before calling `lz4_flex::decompress`
  (`usbredir.rs:389,408`, `webdav.rs:582,605`), and ryll uses
  `lz4_flex`'s default `safe-decode`, so a short declared size
  errors rather than overruns. A six-byte message still buys a
  64 MiB zeroed allocation, per message, and usbredir counts that
  refusal nowhere where webdav does (`webdav.rs:587`) -- a
  consistency gap worth a phase 3 row rather than a bound.

* **Step 2e** (Opus 5, high effort) inventoried the text half in
  21 rows: 5 `bounded`, 13 `narrow`, 3 `open`, no new held rows.
  Both of the STYLEGUIDE claims it was sent to check hold: the
  usbredir version string has exactly one production consumer and
  says at it why it is not an accessor, and the bug report renders
  only sanitised text, the verbatim bytes appearing solely in the
  binary `traffic.pcap`.

* **The structural result is the one to carry forward: no message
  type in `shakenfist-spice-protocol/src/messages/` has a
  `String`, `&str` or `Cow<str>` field at all, and neither does
  `SpiceLinkMess` or `SpiceLinkReply`.** The management session
  re-ran that grep: its only hit anywhere in `messages/` or
  `link.rs` is a `&'static str` ryll chose itself. So ryll's whole
  SPICE text surface is `Notify::message_text()` plus the usbredir
  hello, both of which phase 1 closed. That is why phase 3 has no
  text work, and it is a stronger statement than phase 1's
  `from_utf8_lossy` sweep could make.

* **And it is why the one text `open` row is not in ryll's code at
  all.** A guest's WebDAV request target reaches ryll's own log
  unsanitised through `dav-server` 0.12.0, which logs
  `== START REQUEST {method:?} {path}`
  (`davhandler.rs:605`) with `log::debug!` -- the crate does
  `#[macro_use] extern crate log` at `lib.rs:211`. Its
  `normalize_path` (`davpath.rs:101-150`) checks for printable
  ASCII and *then* percent-decodes each segment, refusing only NUL
  and `/`, so `%0A` arrives in the logged path as a newline. The
  records reach ryll because `tracing-log` is one of
  `tracing-subscriber`'s default features and `ryll/Cargo.toml`
  does not disable defaults, so `init` installs a `LogTracer`, and
  `--verbose`'s global `debug` directive applies to every target.
  It needs an operator who shared a folder and ran `--verbose`,
  which is what troubleshooting asks for.

* **That row is the phase's lesson for phase 5.** "Sanitise in the
  accessor" cannot cover text a dependency logs, because ryll
  never holds the string. A guard that only drives ryll's own
  parsers will not see it; the question phase 5 inherits is
  whether the convention needs a second half about what reaches
  the subscriber from crates ryll does not own.

* **One brief correction from the step.** The usbredir device
  strings are not server-supplied: `UsbDeviceInfo::name` comes
  from the host's own USB descriptor through `nusb`
  (`usb/real.rs:105-108`), and `RedirectedDevice`, the type that
  reaches the snapshot, has no string field. A hostile physical
  device is a different threat model and not this plan's.

* **The gate before step 2f.** The operator was shown the five
  sections' verdict counts and a representative row of each
  verdict, and took two decisions. Phase 3 takes all seven
  actionable `open` rows and drops its "one commit per message
  type" framing, grouping its commits by the shape of the fix
  instead, which step 2f wrote into the master plan's Phase 3
  section. And the dependency-log finding is recorded as a
  question for phase 5 rather than designed now, with nothing
  added to `STYLEGUIDE.md`. He also confirmed, during step 2d,
  that the gateway rows stay held for phase 4 rather than having
  their fixes pulled forward.

  The vocabulary survived contact with the code: no step asked for
  a fourth verdict. One thing turned out to be orthogonal rather
  than missing -- *held* is a publication state, not a verdict, and
  a row can be `open` and held for either of two reasons -- so the
  table needed no new column.

* **Step 2f** (Opus 5, high effort) merged the five sections into
  one table under *The inventory*, and wrote *Three or thirty*,
  *Worklist for phase 3*, *Held rows* and *What phase 5's guard
  has to catch*. **223 rows: 77 `bounded`, 134 `narrow`, 12
  `open`.** 32 rows merged from 255, and no row lost: the
  management session re-ran the citation check (`rows=223 bad=0`)
  and the arm-count command, which still agrees with the
  per-channel accounting table in the inventory's preamble.

* **The dedup was four families, not the two the brief named.**
  Beyond `NOTIFY` and the guest clipboard, the seven channels'
  `PING`, `SET_ACK` and `_` unknown-opcode rows and step 2d's two
  framing rows all collapse into one `### Shared arms` group, 40
  rows down to 11. `MainInit::session_id` and the usbredir hello
  version were each written twice, by different steps for
  different uses. webdav's request path deliberately stays two
  rows -- `bounded` into the filesystem, `open` into a log --
  because under decision 2 a verdict is a property of a use, not
  of a field.

* **Two corrections to step 2f's brief, both mine, both checked.**
  The `BULK_PACKET` predicate cannot live in
  `shakenfist-spice-protocol` as the brief said: `BulkPacket` is a
  `shakenfist-spice-usbredir` type and that crate depends only on
  `anyhow` and `byteorder`, which is the exception
  `STYLEGUIDE.md` already records. The predicate is proposed in
  that crate instead. And the GLZ and dependency-log rows have no
  message type to hang a predicate on at all, which the worklist
  states rather than inventing one.

* **Section order.** Step 2f appended its five new sections after
  the *Back brief*. The management session moved the block to sit
  after the *Definition of done* and before the *Execution
  notes*, so the file keeps the template's order with the back
  brief last.

* **Phase 2 is complete and the phase's own answer is "three".**
  Only three of the 12 `open` rows are an unrefused message value
  of phase 1's kind. Four more actionable rows are a decompressor's
  dictionary, a deadlocked task and a dependency's own log lines,
  and four of the five held rows are gateway rows. The client-side
  boundary is in better repair than three findings in one
  afternoon suggested; the gateway is where the work is, and phase
  4 is the phase that matters.

## Back brief

Before executing any step of this plan, back brief the operator on
your understanding of it and how the work you intend to do aligns
with it.

**There is one gate, before step 2f.** Assembly is cheap to
propose and expensive to redo: once five sections are merged,
deduplicated and renumbered into one table, re-deciding the
verdict vocabulary or the column set means rewriting every row.
So after 2a-2e and before 2f, show the operator the five sections'
raw verdict counts and one representative row of each verdict,
and confirm the vocabulary survived contact with the code. If a
step found it needed a fourth verdict, that is a decision for the
operator, not a thing to introduce during assembly.

Two things worth confirming before step 2a starts:

* That decision 6 is the disposition the operator wants for a
  gateway row, given the repository already holds the RDP
  frontend's phase 7 findings unpushed for a related reason.
* That decision 3 -- invisible characters stay passed -- is
  accepted as the answer to the master plan's question, rather
  than something to revisit once the inventory shows how much
  text actually reaches a human.

