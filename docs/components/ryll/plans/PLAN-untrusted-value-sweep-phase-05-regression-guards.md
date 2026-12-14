# Phase 5: Regression guards

Master plan: [PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/).
Previous phase: [PLAN-untrusted-value-sweep-phase-04-gateway-validation.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-04-gateway-validation/).

## Planning effort

**High.** The *what* is settled — phase 2 wrote the twelve properties a
guard has to catch and phases 3 and 4 closed eight of them with unit
tests — but every design question in this phase is about *mechanism*,
and the master plan's two open questions on that mechanism were both
asked on premises the survey found incomplete. Open question 1 names a
"detached `fuzz/` workspace" without noticing that the renderer is not
a dependency of it; open question 2 asks whether `RLIMIT_AS` is
portable, when the tool already in the tree offers a better ceiling
than `RLIMIT_AS` can give. Getting those two wrong would cost a
refactor of seven channels' dispatch for a guard that catches nothing.

**Review effort: high.** Step 5a refactors the dispatch of two
channels on the hot path, and decisions 2 and 3 both depart from what
the master plan's open questions anticipated. Decision 3 in particular
reverses which half of the guard carries the memory ceiling.

## Scope

In:

* **A uniform handler-level dispatch entry point** across all seven
  channels, so one harness can drive every channel's message handling
  rather than seven. Today five channels have a `handle_message` and
  two inline the match in `process_messages` (decision 1).
* **An in-tree property gate** over that entry point, running on every
  push, asserting the universal properties: arbitrary bodies panic
  nothing, allocate a bounded multiple of their own length, and leave
  the channel able to handle the next message.
* **The handler-level form of phase 2's properties 1 to 5**, which
  phases 3 and 4 closed with per-fix unit tests rather than with a
  guard that would catch the next instance.
* **A handler-level fuzz target** in the detached fuzz workspace,
  carrying the memory ceiling via libFuzzer's `-malloc_limit_mb`
  (decision 3). This is the half that answers open question 2.
* **A mutation check over the guard itself**: re-break the fixes
  phases 1, 3 and 4 landed and confirm the new guard catches each one
  *with the per-fix unit tests disabled* (decision 5). This is the only
  evidence that a regression guard guards anything.
* **The close-out of phase 4** (the first commit; see *Execution* in
  the master plan and the `plan-phase-landing` shared block), including
  the four stale claims the survey found and one in *Future work*.

Out:

* **The `shakenfist/development` consistency audit.** The master plan's
  phase 5 section asks for "whatever consistency audit can check the
  convention across the ecosystem's repositories". Decision 6 declines
  it for this phase: the convention applies to exactly two repositories
  and the second one has not adopted it, so the check would file a
  `consistency` issue against kerbside for work nobody has agreed to
  do. It is gated on open question 5, which this phase settles in prose
  instead.
* **Open question 4, the guest-to-host clipboard** (phase 2's property
  7). It is still held, and a property cannot be asserted on it until
  the question decides what the right behaviour is. The allocation
  half of property 7 is covered by the universal bounded-allocation
  property in step 5c, which is all that can be asserted today.
* **Coverage-guided fuzzing as a campaign.** Issue #135 owns that. This
  phase adds one target to a nightly lane that is explicitly "a
  build-and-doesn't-panic gate rather than a real fuzz campaign"
  (`.github/workflows/fuzz.yml` header) and does not change that lane's
  character.
* **Issue #136**, schema validation for wire parsers. Adjacent, and a
  different mechanism: it bounds what a parser accepts, where this
  phase bounds what a handler does with what the parser accepted.
* **Any new refusal, bound or counter.** If the guard finds a real
  instance the inventory missed, it is recorded and filed as an issue,
  not fixed here (decision 7).

## What the survey found

The survey read the phase 5 section against `develop` at `52536c93`.
**The section's premises are sound; it is thin rather than wrong.** Its
one-paragraph description of the work holds up. Four things *around* it
have gone stale, and the survey found two facts the section does not
mention that change how the work is done.

### Nothing of this phase's scope is already shipped

Checked by grepping for the thing itself rather than for what should
call it:

* The eleven fuzz targets in `shakenfist-spice-protocol/fuzz/fuzz_targets/`
  every one drive a parser or a pure state machine. `fuzz_client_bound`
  reaches the `PlaybackStart` and `ChannelsList` decoders but never
  calls `playable()` or `linkable()` — it is exactly the blind spot the
  master plan's *Situation* describes.
* The only `proptest` in the tree is
  `shakenfist-spice-compression/src/lz4.rs:696`. There is no
  `arbitrary` dependency anywhere.
* No memory ceiling exists: `rss_limit`, `ulimit`, `RLIMIT`,
  `--memory`, `memory.max` and `malloc_limit` appear nowhere in the
  `Makefile`, `.github/workflows/`, `.devcontainer/` or `tools/`.
* `shakenfist/development` has no check for this convention. The grep
  hits for `warn_once` and `sanitise_untrusted` in its `docs/audits/`
  are about untrusted PR diffs, a different subject.
* The closest thing in tree is `short_messages_that_end_the_channel`
  (`shakenfist-spice-renderer/src/channels/display.rs:5001`), a
  hand-listed table of lengths through `handle_message` with no
  randomness.

### The obstacle is not what open question 1 implies

Open question 1 offers "a new target in the detached `fuzz/`
workspace" as though it were a matter of writing one. The survey
found three facts that sit between here and that:

1. **The fuzz crate has no renderer dependency.** Its dependencies are
   `libfuzzer-sys`, `rsa`, `shakenfist-spice-protocol` and
   `shakenfist-spice-compression` with `default-features = false,
   features = ["lz4"]` (`shakenfist-spice-protocol/fuzz/Cargo.toml:11-27`).
   It is a detached workspace (`[workspace]`, same file).
2. **Dispatch is private on every channel.** `process_messages` is
   `async fn … (&mut self)` on all seven, and the extracted dispatch
   method is private on the six that have one. The only `pub` way in
   is `run()` (`playback.rs:925`, `display.rs:1199`, `cursor.rs:202`,
   `main_channel.rs:667`, `inputs.rs:336`). The survey reported that
   two channels inline the match; checked against the tree before
   step 5a ran, only `playback` does. `inputs` has the method under
   the name `handle_server_message` (`inputs.rs:549`), so six of the
   seven already share the exact signature the guard needs.
3. **The test scaffolding is invisible outside the crate's own unit
   tests.** `channels/mod.rs:8-9` declares `#[cfg(test)] pub(crate) mod
   test_support`, and every per-channel constructor is a private
   `#[cfg(test)]` helper (`display.rs:4518`, `cursor.rs:1415`,
   `playback.rs:1767`, `main_channel.rs:2728`, `usbredir.rs:1288`,
   `webdav.rs:1202`).

**Two corrections to that picture, both established in this session
rather than by the survey, and both load-bearing:**

* **The C builds are not an obstacle.** The survey reported that the
  renderer's default features pull in cpal, nusb, mozjpeg and openh264
  C builds. They are all behind optional features
  (`shakenfist-spice-renderer/Cargo.toml:25`), and the crate's
  unconditional dependencies are pure Rust: `opus-decoder` ("Opus
  decode for the playback channel, in every build. Pure Rust.",
  line ~78), `lz4_flex`, and the compression crate with
  `default-features = false, features = ["quic", "glz", "lz", "lz4",
  "jpeg"]`. The `usbredir` and `webdav` features add `nusb`,
  `shakenfist-spice-usbredir`, `dav-server`, `hyper` and `hyper-util`,
  all pure Rust. So a fuzz target can depend on the renderer with
  `default-features = false, features = ["usbredir", "webdav"]` and
  reach all seven channels with no C toolchain in the fuzz
  devcontainer.
* **The in-tree property gate needs no visibility change at all.** A
  `#[cfg(test)]` child module inside `display.rs` already calls the
  private `handle_message` — that is how
  `short_messages_that_end_the_channel` works. Rust's privacy is
  module-scoped, so a property test living beside each channel's
  existing test module reaches dispatch today. Only the *fuzz* target,
  which is a separate crate, needs the entry point exported.

The cost of the loopback harness is real but bounded: `loopback()`
binds a real `127.0.0.1` `TcpListener`, connects and accepts
(`test_support.rs:65-75`). That is fine at proptest rates and poor at
libFuzzer rates, which is decision 2.

### Phase 2's twelve properties, re-scored after phases 3 and 4

From `PLAN-untrusted-value-sweep-phase-02-inventory.md:1527-1582`:

| # | Property | State after phases 3 and 4 |
|---|---|---|
| 1 | One image's GLZ decode holds its task no longer than a single cross-reference timeout | Unit test only (phase 3, paused-time test) |
| 2 | No `STREAM_ACTIVATE_REPORT` makes ryll send more than one `STREAM_REPORT` per *N* inbound frames | Unit test only (phase 3) |
| 3 | No single message opens more than *N* sockets, spawns more than *N* tasks or commits more than *N* of cache budget | Unit test only (phase 3) |
| 4 | No sequence writes more to a virtual disk than the SCSI command declared, nor outside its block count | Unit test only (phase 3) |
| 5 | No sequence of mux frames leaves webdav unable to answer a `PING` | Unit test only (phase 3) |
| 6 | No guest byte reaches a log line outside what `is_refused` permits, whichever crate emits it | Answered in prose by phase 3's `STYLEGUIDE.md` subscriber rule |
| 7 | Guest clipboard into the *host* clipboard | **Still open**, held by open question 4 |
| 8 | `VD_AGENT_CLIPBOARD` `data` across the RDP boundary | Closed, phase 4 `ad3f0e11` |
| 9 | `CURSOR_INIT`/`CURSOR_SET` geometry across the WebRTC boundary | Closed, phase 4 `2c994f63` |
| 10 | `PLAYBACK_DATA` `data` across a third-party boundary | Closed, phase 4 `65c7e6a5` |
| 11 | `PLAYBACK_DATA` Opus frame count | Closed, phase 4 `65c7e6a5` |
| 12 | A question: does the convention need a rule about foreign crates' `debug` targets | Half-answered by phase 3; the guard half is this phase's |

So the work is properties 1 to 5 in their *generic* form, property 12's
guard half, and the universal properties that would have caught phase
1's two findings in the first place. Properties 8 to 11 are closed and
property 7 cannot be asserted yet.

### The five stale claims, corrected at source in this phase's first commit

| Where | Was | Now |
|---|---|---|
| `PLAN-untrusted-value-sweep.md:250` | Phase 4 `In progress`, empty `Merged` | `Complete`, `50283f61` |
| `PLAN-untrusted-value-sweep.md:426-431` | "only `display` and `playback` appear in the control socket's `stats` result … leaving a single bump for Phase 5 if its guard needs one" | `stats` also carries `clipboard` since v1.9 (`control/protocol.rs:386`); `PROTOCOL_VERSION` is `"1.9"` (`protocol.rs:78`) because phase 4 spent that bump. A guard that wants refusals over the socket needs 1.10 |
| `PLAN-untrusted-value-sweep.md:464-472` | Phase 5 described in one paragraph | Points at this file |
| `PLAN-untrusted-value-sweep.md:977-980` | #866 "stays on the issue" | The issue closed on 2026-12-10 |
| `docs/plans/index.md:72` | Describes phase 4 as the live work, no phase 5 link | Phase 5 named and linked; status stays `In progress` because phases 5 and 6 are not done |

## Decisions

**1. All seven channels get a `handle_message`, extracted where it does
not exist.** Six channels already have an extracted dispatch method
with the identical signature `async fn handle_message(&mut self,
msg_type: u16, payload: &[u8]) -> Result<()>`; `inputs` is one of them
but calls it `handle_server_message` (`inputs.rs:549`), so it needs a
rename rather than an extraction. Only `playback` inlines the match
inside `process_messages` (`playback.rs:1015-1338`). A guard
that has to drive two channels differently from the other five is a
guard that will be written for five. The extraction is a pure
refactor — move the match arms into `async fn handle_message(&mut
self, msg_type: u16, payload: &[u8]) -> Result<()>` and call it from
the read loop — and the existing tests are the check that it changed
nothing. The alternative, driving every channel by writing framed
bytes to the loopback peer and letting `process_messages` read them,
needs no refactor and additionally exercises `ReceiveBuffer` framing;
it is rejected as the *primary* entry point because a failure then
cannot be attributed between the framer and the handler, which is the
one distinction this plan's whole premise rests on. Step 5c adds a
framed-bytes property as a second, coarser entry point for exactly the
framing coverage that argument identifies.

**2. The in-tree property test is the per-push gate; the fuzz target is
nightly and narrow.** This is open question 1's own guess ("probably
both, with the in-tree one as the gate") and the survey's facts
support it, for a reason the question did not state. `loopback()` binds
and accepts a real TCP socket pair per channel construction. At
proptest rates — hundreds of cases per property — that is microseconds
of overhead against a test suite that already takes minutes. At
libFuzzer rates it is ruinous: coverage-guided fuzzing wants
10<sup>5</sup> executions per second and a socket pair plus a tokio
runtime per iteration will not clear 10<sup>4</sup>. The nightly lane
gives each target 30 seconds (`Makefile`, `fuzz-smoke-%`), so a slow
handler target there buys a build check and a few hundred thousand
inputs, which is worth having and is not worth optimising for.
Structured `proptest` strategies over real message types find more, per
unit of machine time, than libFuzzer's byte mutation will on an input
space this structured.

**3. The memory ceiling is libFuzzer's `-malloc_limit_mb`, not
`RLIMIT_AS`.** This reverses what open question 2 assumed, and it is
the decision most worth a reviewer's attention. Three reasons:

* **`RLIMIT_AS` would not catch the canonical bug.** Phase 1's finding
  was `vec![0i16; 0xffffffff]`, an 8 GiB *zeroed* allocation. Linux
  overcommits and zero pages are lazy, so RSS may never approach 8 GiB
  and `RLIMIT_AS` bounds address space rather than allocation
  requests. `-malloc_limit_mb` hooks the allocator and aborts on any
  single request above the limit, whether or not a page is ever
  touched. It catches the alloc bomb by its shape rather than by its
  consequences.
* **Setting `RLIMIT_AS` in a test binary is self-harm.** The limit
  would apply to the tokio runtime, the test harness and the
  allocator's own arenas, so a ceiling tight enough to be meaningful
  is a ceiling that makes the suite flaky, and a ceiling loose enough
  to be stable catches nothing a reviewer would miss.
* **It costs nothing.** libFuzzer already enforces a default
  `-rss_limit_mb=2048`. Making both limits explicit in the
  `fuzz-smoke-%` rule documents the ceiling instead of inheriting it,
  and that is a one-line change plus a comment.

The in-tree gate still asserts allocation, but as a *relative*
property — a message of *M* bytes costs a bounded multiple of *M* —
measured by a counting allocator rather than by a ceiling. That is the
property phase 2 actually wrote (item 3 and item 7's allocation half),
and it is stronger than any absolute limit because it scales with the
input.

**4. The fuzz target depends on the renderer with
`default-features = false, features = ["harness", "usbredir",
"webdav"]`.** This reaches all seven channels and pulls no C build, as
*What the survey found* establishes. The `harness` feature is new and
exists only to export what the guard needs: `channels::test_support`
as a `pub mod`, and each channel's `handle_message` as `pub` under
`#[cfg(any(test, feature = "harness"))]`. The feature is not in
`default`, so no shipped binary carries it. The alternative —
`#[doc(hidden)] pub` with no feature — is rejected because it puts the
harness in the published crate's API surface, and this crate is
published (`version = "0.3.0"`, path+version dual-spec).

**5. The phase is not done until the guard catches the bugs this plan
already fixed.** Phases 1, 3 and 4 each landed a mutation check over
their own fix, and each confirmed the *unit test beside the fix*
notices a regression. That is not evidence about a guard. Step 5f
re-breaks each of those fixes in turn with the per-fix unit tests
disabled, and the guard must fail for each. A fix the guard cannot
catch is a finding to record, not a step to retry silently: it means
either the property is wrong or the guard does not reach that code
path, and both belong in the plan. The target is the eight value
refusals and bounds phases 1, 3 and 4 landed: `playable()`,
`linkable()`, the stream-report clamp, the mass-storage overshoot, the
GLZ deadline, the webdav backpressure drop, the clipboard bound and
the cursor clamp.

**6. The `shakenfist/development` consistency check is declined, and
open question 5 is settled instead.** The master plan asks for
"whatever consistency audit can check the convention". The survey
established the mechanism (six files in the development repo, a
`Check` subclass plus registration, spec, tests and frozen metadata —
`development: docs/consistency-audits.md:612-710`) and the obstacle:
the interesting half of the convention, "refuse in the arm that parsed
it", is not greppable. The closest existing model,
`docs/audits/security-sanitization.md`, does a presence check and
delegates the un-greppable half to a `PUSH-AUDIT.md` reviewer block.

That model would work. The reason not to build it now is different and
simpler: **the convention applies to two repositories and the second
one has not adopted it.** Every other ecosystem repository is Python
and parses no untrusted wire protocol, so a cross-repo check would
`skip()` everywhere except ryll and kerbside — and kerbside has not
done the sweep, which is open question 5. A check filed today would
open a `consistency` issue against kerbside for work nobody has agreed
to, and the issue title is frozen metadata, so renaming it later
orphans whatever it opened.

So this phase settles open question 5 as follows: **kerbside wants the
same sweep and should get it as its own plan, not as a phase of this
one.** It is in the same gateway position for the same messages, its
protocol firewall is the sibling of ryll's, and the convention is
already written down in a form another repository can adopt. What this
phase does about it is file one issue against kerbside pointing at
ryll's `STYLEGUIDE.md` sections and this plan's inventory, and record
in *Future work* that the consistency check becomes worth building
once a second repository has adopted the convention — because a check
with one subject is a lint, and ryll's own lint belongs in ryll.

**7. A real finding is recorded and filed, not fixed.** If the guard
finds a value the inventory scored `narrow` or `bounded` that is
actually open, the phase records it in this plan and files an issue.
Fixing it here would mean an unreviewed behaviour change arriving
inside the pull request that was supposed to be proving the tests
work, and it would make step 5f's mutation result unreadable. The one
exception is a finding that makes the guard itself wrong — a property
asserted incorrectly — which is a bug in this phase's own work.

**8. The seven channels are covered by one shared harness, not seven
copies.** `channels/test_support.rs` grows a `drive_arbitrary` helper
parameterised by a channel-constructing closure, so each channel's
property module is a handful of lines naming its constructor and its
message-type range. The per-channel constructors stay where they are;
what moves out of `#[cfg(test)]` is `test_support` itself, under the
`harness` feature.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | high | opus | worktree | Give all seven channels a dispatch method with the identical signature `async fn handle_message(&mut self, msg_type: u16, payload: &[u8]) -> Result<()>`. Two pieces of very different risk. **`inputs` is a rename only:** `handle_server_message` (`inputs.rs:549`) already has that signature and is already extracted, so rename it and its call site. **`playback` is the real extraction:** its match is inline in `process_messages` (`playback.rs:1015-1338`), and it is the only channel where that is true — `main_channel.rs:970`, `display.rs:1403`, `cursor.rs:283`, `usbredir.rs:274` and `webdav.rs:489` already match. **Pure refactor: no behaviour change, no test edited.** Move the arms verbatim and leave playback's per-message preamble in `process_messages`, where it must keep running for a refused message too: `opcodes.record_recv`, the verbose log, `message_count` and the ack-window `ACK`, and `traffic.record_received`. The match holds exactly one `continue`, at `playback.rs:1149` — phase 1's `playback:start:unplayable` refusal — which becomes `return Ok(())`; both that `continue` and the refusal are mutation-tested by phase 1's step 1d, so a mistake here regresses a tested behaviour. `make test` passing with no test edited is the whole check. Commit subject: "Give every channel a handle_message." |
| 5b | high | opus | none | Add a `harness` feature to `shakenfist-spice-renderer/Cargo.toml`, not in `default`, documented in the voice of the existing feature comments, and make `channels/mod.rs`'s `test_support` `#[cfg(any(test, feature = "harness"))] pub mod` with `loopback()`, `NullTraffic` and `TestChannelPeers` `pub`. **Do not export the per-channel `#[cfg(test)]` constructors and do not change any `handle_message`'s visibility** -- see the execution note below for why both were wrong. Instead add a `HarnessDispatch` trait to `test_support.rs` with one method, implemented for all seven channels beside their own dispatch, so a private method is reached from another crate without becoming crate surface and the guard is written once; plus one `harness_*_channel()` constructor per channel in `test_support.rs`, the usbredir and webdav ones gated on their own features so `--features harness` alone still builds. Register `harness` in `tools/check-slim-renderer.sh`'s `FEATURES`, which lints each feature in isolation under `-D warnings` and is the only lane that compiles this one at all. **Constraints:** default, `--no-default-features`, `--features harness` alone and `--features harness,usbredir,webdav` all build and lint clean; no new third-party dependency; no `mod tests` block edited. Commit subject: "Add a harness feature for channel dispatch." |
| 5c | high | opus | none | Add `proptest` as a renderer `[dev-dependencies]`, spelled as the compression crate spells it. **Two homes, not one** -- see the execution note below. In `shakenfist-spice-renderer/src/channels/properties.rs`, `#[cfg(test)]`, the properties that need no allocator: no panic, liveness (the channel still answers a well-formed `PING` after a sequence it accepted), and a coarser framing property that writes *framed* bytes to the loopback peer so `ReceiveBuffer` is covered rather than bypassed. In `shakenfist-spice-renderer/tests/handler_allocation.rs`, an integration test with `required-features = ["harness"]` following the `encoder_smoke` pattern, the allocation property, with the counting `#[global_allocator]` copied from `shakenfist-spice-compression/tests/glz_shared_source.rs` -- a thread-local `Cell` with a const initialiser, so the allocator never allocates. **The strategy is the thing that decides whether this gate means anything:** a uniformly random `u16` opcode reaches the unknown-opcode arm nearly every time, so sweep each channel's named server opcodes exhaustively against a fixed body corpus and use arbitrary opcodes only as a second property. State the case budget and the allocation bound as named constants with their reasoning. Add `shakenfist-spice-renderer/harness` to `make test`'s feature list, or cargo skips the allocation target without a word. Commit subject: "Add a handler-level property gate over every channel." |
| 5d | high | opus | none | Assert phase 2's properties 1 to 5 in their generic form in `properties.rs`, reading the exact wording from `docs/plans/PLAN-untrusted-value-sweep-phase-02-inventory.md:1527-1582` and the per-fix unit tests phases 3 and 4 left as the model for each. Property 1 (GLZ: one image's decode holds its task no longer than a single cross-reference timeout) needs tokio paused time, as phase 3's own test does. Property 2 is a rate: one `STREAM_REPORT` per *N* inbound frames. Property 3 bounds sockets, tasks and cache budget per message. Property 4 is the mass-storage write bound against the SCSI declared length. Property 5 is the webdav `PING` liveness property — phase 3's step 3e test is the model and phase 2 called this "the one a value-oriented guard would miss entirely", so it is the most important of the five. Each property names the phase 2 item number in a comment. Where a property cannot be expressed generically, say so in the plan's *Execution notes* rather than weakening it into something that passes. Commit subject: "Assert the inventory's five held properties generically." |
| 5e | high | opus | none | Add `fuzz_handler_dispatch` to `shakenfist-spice-protocol/fuzz/`: a dependency on `shakenfist-spice-renderer` with `default-features = false, features = ["harness", "usbredir", "webdav"]` (pulls no C build — see this plan's survey section), and a target that picks a channel from the first input byte, constructs it via the `harness` constructors, and feeds the rest as `(msg_type, payload)` through `handle_message` on a current-thread tokio runtime. Comment the per-iteration cost honestly: a loopback socket pair and a runtime per iteration, so this is a build-and-doesn't-panic gate like its siblings. Add explicit `-rss_limit_mb` and `-malloc_limit_mb` to the shared `fuzz-smoke-%` rule in the `Makefile` (around line 625) with a comment saying why `-malloc_limit_mb` is the one that matters: a zeroed 8 GiB `vec!` may never raise RSS, and it is the shape of phase 1's finding. `tools/fuzz-targets.sh` discovers targets from the manifest, so the nightly workflow needs no edit — confirm that by running it. Check the fuzz devcontainer still builds. Commit subject: "Fuzz channel dispatch under an allocation ceiling." |
| 5f | high | opus | worktree | Mutation-check the guard, per the `mutation-check` skill, with the twist that this phase's subject is the *guard* and not a fix. For each of the eight refusals and bounds phases 1, 3 and 4 landed — `PlaybackStart::playable` (`shakenfist-spice-protocol/src/messages/playback.rs:72`), `ChannelsList::linkable` (`messages/main.rs:104`), the `STREAM_REPORT_MIN_WINDOW_SIZE` clamp (`display.rs:158`), the mass-storage overshoot refusal (`usb/virtual_msc.rs:261`), the GLZ cross-reference deadline, the webdav backpressure drop, the RDP clipboard bound (`shakenfist-spice-rdp/src/clipboard.rs:383`) and the web cursor clamp (`ryll/src/web/cursor.rs:198`) — break it, **disable the per-fix unit test that phases 1/3/4 wrote for it**, and confirm the new property gate fails anyway. Run each mutant under `timeout`, one per run, and count a timeout as killed. Record a table of mutant, which property caught it, and whether the per-fix test was needed. A mutant the guard cannot catch is a finding for the plan's *Execution notes*, not a step to retry: say whether the property is wrong or the guard does not reach that path. Restore every file afterwards and confirm `git status --short` is clean. Commit subject: "Record the guard's mutation results." |
| 5g | medium | sonnet | none | Documentation, once 5a-5f have settled what is true. In `STYLEGUIDE.md`, add a short subsection under the existing "Server-chosen values" block (lines 325-374) saying that a new refusal is expected to be caught by the property gate in `channels/properties.rs` and how to add it there. In `docs/development.md` (or `docs/testing.md` if one exists), document the `harness` feature, how to run the property gate, and the `proptest` case budget. In `docs/ci.md`, add `fuzz_handler_dispatch` to whatever enumerates the fuzz targets and record the two libFuzzer limits. In `docs/spice-protocol.md`'s "Values a server chooses" section (line 941), add one sentence pointing at the guard. Update `AGENTS.md` only if 5a-5f changed a *convention* an agent cannot infer — the `harness` feature's existence probably qualifies as one line in its protocol-handling list; nothing else does. Do not touch `ARCHITECTURE.md`: no component or data flow changed. Commit subject: "Document the regression guard and its harness." |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| **Step 5a changes behaviour on a hot path.** Extracting the match out of a read loop is exactly where a `continue` silently becomes a `return` and a message stops being processed. | The brief states the control-flow trap explicitly, and no test may be edited in 5a — the existing suite is the oracle. The management session reads the diff of both `process_messages` bodies against their originals before committing, rather than trusting the summary. The step is isolated in a worktree so a bad refactor is discarded rather than unpicked. |
| **The property gate passes because it asserts nothing.** The classic failure of a generated-input test: the strategy never produces an input that reaches the interesting arm, and the property is vacuously true. | This is what step 5f is for, and it is why 5f disables the per-fix unit tests: a guard that cannot catch the eight bugs this plan already fixed is measurably not a guard. The mutation table is the phase's primary evidence, not a formality. |
| **The allocation property is flaky.** A counting allocator sees allocations from tokio, the test harness and `proptest` itself, not only from the handler. | Measure a delta around the `handle_message` call on a current-thread runtime, not a total; state the bounded multiple as a named constant with its reasoning; and include a canary case asserting a known-good message stays well inside the bound. If it still proves flaky, 5c reports that and the property moves to the fuzz target's `-malloc_limit_mb`, which does not have this problem. |
| **The proptest budget inflates CI time.** Seven channels times a few hundred cases times a socket pair each. | 5c states the budget in a comment and the management session checks the suite's runtime against its current figure before committing. The nightly fuzz target, not the per-push gate, is where more inputs get bought. |
| **The fuzz devcontainer gains a C toolchain by accident.** A feature flag typo pulls `mozjpeg` or openh264 into the detached workspace and the nightly's build time jumps. | 5e's brief names the exact feature set, and the step verifies by building the fuzz target and confirming the devcontainer is unchanged. `cargo tree` over the fuzz workspace is the check: no `mozjpeg-sys`, no `openh264-sys`. |
| **Step 5b widens the published crate's API.** `shakenfist-spice-renderer` is published, so a `pub mod` is a compatibility surface. | The `harness` feature is off by default and documented as test-only. 5b's constraint includes building with `--no-default-features` and with default features and confirming no `harness` symbol is reachable without the feature. |
| **Open question 5 is settled by this plan without kerbside's agreement.** Decision 6 says kerbside wants the sweep and files an issue saying so. | An issue is a proposal, not a change: it is filed against kerbside pointing at ryll's written convention, and nothing in kerbside is edited. If the answer there turns out to be no, the *Future work* entry records it and the consistency check stays unbuilt, which is the same outcome by a different route. |

## Definition of done

Falsifiable items only.

1. `git grep -n 'async fn handle_message' -- shakenfist-spice-renderer/src/channels/` lists all seven channels.
2. `make test` passes, and the diff of step 5a edits no file under a `#[cfg(test)]` module.
3. `cargo build --no-default-features`, `cargo build`, and `cargo build --no-default-features --features harness,usbredir,webdav` all succeed. (Via the Makefile's wrappers; this repo builds in Docker.)
4. `git grep -n 'pub mod test_support'` shows it gated on `any(test, feature = "harness")`, and `harness` does not appear in the renderer's `default` feature list.
5. `shakenfist-spice-renderer/src/channels/properties.rs` exists and contains one property module per channel, each naming its channel, for all seven.
6. Every one of phase 2's properties 1 to 5 is either asserted in `properties.rs` with a comment naming its item number, or recorded in this plan's *Execution notes* with a stated reason it cannot be expressed generically. No item is silently absent.
7. `tools/fuzz-targets.sh shakenfist-spice-protocol/fuzz/Cargo.toml` lists `fuzz_handler_dispatch`, and `make fuzz-build-fuzz_handler_dispatch` and `make fuzz-smoke-fuzz_handler_dispatch` both succeed.
8. `cargo tree` over the detached fuzz workspace names neither `mozjpeg-sys` nor `openh264-sys`.
9. `grep -n 'malloc_limit_mb' Makefile` matches, and the comment beside it says why `-malloc_limit_mb` and not `-rss_limit_mb` alone.
10. The mutation table from step 5f is in this plan, with a row per mutant naming which property caught it, and every row reads either "killed" or carries a written finding. All eight of the listed refusals and bounds appear.
11. For at least one mutant, the table records that the guard caught it **with the per-fix unit test disabled**. Without that row the phase has not demonstrated anything.
12. No fact about the control socket's version is stated differently on two pages: `PROTOCOL_VERSION` in `control/protocol.rs`, `docs/control-socket-protocol.md`, and the master plan agree.
13. The five stale claims in *What the survey found* are corrected, and `docs/plans/index.md`'s row links this file.
14. An issue exists in `shakenfist/kerbside` proposing the convention, and the master plan's *Future work* records the consistency check as gated on a second adopter.
15. `pre-commit run --all-files` is clean.
16. Nothing this phase touched left a process running: `claude-leaked-processes` reports none.

## Back brief

Before executing any step of this plan, back brief the operator on the
understanding of the plan and how the intended work aligns with it.

Two gates where a wrong shape is cheap to propose and expensive to
redo, so stop and get agreement rather than proceeding:

* **After step 5a, before 5b.** The extracted `handle_message` in
  playback and inputs is the shape every later step builds on, and it
  is a refactor of two hot-path read loops. Show the diff of both
  `process_messages` bodies and the new methods, and confirm the
  control-flow mapping is right, before anything depends on them.
* **After step 5c, before 5d.** The universal property gate decides
  what "a property" looks like in this codebase — the harness's shape,
  the allocation measurement, the case budget. Five more properties get
  written against it in 5d, so a wrong shape gets copied five times.
  Show one channel's property module in full.

A third, weaker checkpoint: if step 5f's mutation table comes back with
any row the guard did not catch, stop and report it rather than
adjusting the property until it passes. That result is the most
informative thing this phase can produce and it must not be tuned away.

## Execution notes

**2026-12-13 (AEDT), back brief.** The operator answered the three
gating questions before any step ran:

* **Both back-brief gates are honoured.** The run stops after 5a to
  show the refactored read loop, and again after 5c to show one
  channel's property module in full, before 5d copies its shape.
* **The kerbside issue is filed during the run**, without a review
  round on its wording. Decision 6 and done-criterion 14 called for it
  but no step owned it, which the back brief surfaced; it is handled in
  the management session rather than added to a step, because filing an
  issue in another repository is not work a step's sub-agent should do.
* **The pull request may be opened by this session** once the
  *Definition of done* has been checked.

**Step 5a's scope was smaller than the plan claimed, and the plan is
corrected at source above.** The plan said `playback` and `inputs` both
inline their message match. Checked against the tree before briefing,
only `playback` does: `inputs` has an extracted dispatch method with
exactly the signature the guard needs, under the name
`handle_server_message` (`inputs.rs:549`). Six of the seven channels
already share that signature. So 5a is one real extraction and one
rename rather than two extractions, and the hot-path risk the gate
exists for applies to `playback` alone. Decision 1, the step 5a row and
the survey's second finding have all been corrected to say so.

**2026-12-13 (AEDT), step 5b took a different route to the same
property, and the plan's 5b row is corrected above.** The row asked for
two things the tree does not support.

It asked that each channel's `#[cfg(test)]` constructor be hoisted out
of `cfg(test)` and made `pub`. Those helpers live inside `mod tests`
blocks -- `main_channel`'s and `inputs`' inside a nested module -- with
inconsistent names and shapes, and `inputs.rs` has two different
functions both named `test_inputs_channel`. Hoisting the set would have
restructured seven test modules and renamed to break a collision, for
scaffolding the guard can own outright. So `test_support.rs` gained
seven `harness_*_channel()` constructors of its own and every `mod
tests` helper was left untouched.

It also asked that each channel's `handle_message` be `pub` under the
feature. That is unnecessary: a trait implemented in the same module
can call a private method, so `HarnessDispatch` gives the guard and the
fuzz target one `pub` entry point while `handle_message` stays private
on all seven channels exactly as step 5a left it. That is a better
answer to decision 8 than the row's, because the guard is now written
once against a trait rather than seven times against seven
constructors.

Two further notes. The trait returns `impl Future<Output = Result<()>>
+ Send` rather than using `async fn`: `-D warnings` implies
`-D async-fn-in-trait`, which refuses an `async fn` in a public trait
because auto-trait bounds cannot be specified. The implementations are
ordinary `async fn`, which that bound accepts. And the harness builds
the playback channel with a discarding sink rather than
`PlaybackOutput::Local`, so that constructing one never opens the
host's audio device in a build that has the `audio` feature on --
which matters once the guard starts feeding it arbitrary START
messages.

`tools/source-size-baseline` rises for six channel files, 10 or 11
lines each, which is the trait impl. The ratchet never lowers a
baseline by itself, so these are hand edits; each was checked against
the file's real line count.

**2026-12-13 (AEDT), step 5c is in two files rather than one, and the
plan's 5c row is corrected above.** The row put the allocation property
in `src/channels/properties.rs` with the rest. It cannot go there: the
measurement needs a `#[global_allocator]`, which replaces the allocator
for an entire test binary, and in `src/` under `cfg(test)` that is every
other unit test in the renderer. This repository had already answered
the same question once, in
`shakenfist-spice-compression/tests/glz_shared_source.rs`, whose header
says why it is an integration test; 5c follows that file's pattern
rather than inventing another, including its thread-local `Cell`
counter with a const initialiser so that no allocation happens inside
the allocator, and its `try_with` guard for thread teardown.

**`make test` would have skipped the new gate silently.** The
allocation test carries `required-features = ["harness"]`, and cargo
skips a target whose required features are off without printing
anything. `make test` named only
`shakenfist-spice-compression/encode,ryll/rdp`, so the gate would have
been compiled by the lint lane and run by nothing. The Makefile now
names `shakenfist-spice-renderer/harness` too. This is the same
silent-under-run shape that `tools/fuzz-targets.sh` and
`tools/check-slim-renderer.sh` both carry comments about, and it is
worth naming a third time because it is the failure mode a guard phase
is most exposed to: a gate that does not run looks exactly like a gate
that passes.

**What makes the gate non-vacuous, and what it does not prove.** Two
tests per channel carry the evidence. The first asserts that the
opcode list the properties sweep is exactly the set the protocol crate
has a name for, by scanning the whole `u16` space through
`message_names::*_server`; a new `*_server` constant therefore fails
the build until it is swept, which is what stops the properties
drifting into testing only the unknown-opcode arm. The second drives
every swept opcode against a fixed body corpus and requires a floor
of opcodes to *refuse* at least one body -- 5 of 25 on main, 14 of 42
on display, 5 of 15 on cursor, 3 of 14 on playback, 3 of 10 on inputs,
5 of 9 on usbredir, 4 of 11 on webdav. Every channel's catch-all logs
the opcode and returns `Ok`, checked across all seven, so an `Err` can
only have come from a named arm. The floors are what the sweep measures
today, so they are a ratchet: a fall means an arm that used to refuse
something has stopped.

Those floors are a *lower bound* on arm coverage, not a coverage
figure. An arm that refuses by returning `Ok` is reached without being
counted -- playback's unplayable `START` is exactly that shape -- so the
definitive non-vacuity evidence is still step 5f's mutation table.

**What the allocation bound does and does not catch.** It is
`16 KiB + 32 x body_len`, with a canary that runs first and requires a
well-formed `PING` to allocate more than nothing and no more than
8 KiB, so a bound that had grown accidentally enormous fails even
though the sweep would still pass. Thirty-two is four times the worst
ratio measured (webdav's mux demuxer, about eight times a 16 KiB
`SPICEVMC_DATA` body; usbredir about four), so the bound will not
notice a decoder that starts allocating twice what it did. It is not
meant to: the class this phase exists for is four to six orders of
magnitude out, an 8 GiB request from a fourteen-byte message.

**Two paths are measured by nothing here, and go to the fuzz target.**
The counter is per thread, so work a handler moves off the calling
thread under-reports silently rather than failing. Checked per channel:
display, cursor, playback, inputs and usbredir spawn nothing from
dispatch; `main` uses `spawn_blocking` for host-clipboard reads but
returns at once with no backend attached, and the harness attaches
none; `webdav` spawns a hyper task and a reader task per mux client,
but only when a directory is shared, and the harness shares none. So
webdav's shared-directory path is unmeasured, and step 5e's
`-malloc_limit_mb` is where it gets covered, because that hooks the
allocator process-wide.

`tools/test-crates-standalone.sh` is deliberately unchanged: its
resolutions are the ones a crates.io consumer lives in, and `harness`
is off by default and test-only, so it is not one of those. The
`#[cfg(test)]` half of the gate already runs in both of its renderer
resolutions.

**2026-12-13 (AEDT), step 5d: four of the five inventory properties are
asserted in full and one is narrower than its item.** The verdicts, which
are the step's real output:

| Item | Verdict | Test |
|---|---|---|
| 1, GLZ decode holds its task for one timeout | Full | `one_images_glz_decode_holds_its_task_for_one_cross_reference_timeout` |
| 2, one `STREAM_REPORT` per *N* frames | Full, *N* = 3 | `no_activate_report_buys_more_than_one_report_per_three_frames` |
| 3, sockets, tasks and cache budget per message | **Narrower** | `no_channels_list_hands_more_channels_onward_than_a_session_can_link`, `no_sequence_of_cacheable_images_overruns_the_image_cache_budget` |
| 4, no write past what the SCSI command declared | Full | `no_sequence_writes_past_what_a_scsi_command_declared` |
| 5, mux frames leave webdav answering a `PING` | Full | `no_sequence_of_mux_frames_stops_the_webdav_channel_answering_a_ping` |

**Item 3 is the one that is not what it says, and the gap is recorded
rather than papered over.** Of its three clauses: the *socket* clause is
asserted as entries handed onward in `ChannelsAvailable`, not as
sockets, because the orchestrator that opens them is not in this
harness; the *task* clause is **not asserted at all**, because a
spawned-task count is not observable from inside a test; and the *cache
budget* clause is asserted as an absolute cap rather than as *N* per
*M*-byte message, the per-message relative bound being step 5c's
allocation property. Item 3's own number is carried only by what is
actually checked, and the test's doc comment says which clause it does
not cover.

Item 2's *N* is 3, which is the consecutive-drop limit rather than the
window floor of 5: the drop limit is smaller, so it is the one that
sets the real frame rate. The bound carries a second derived term for
the timeout trigger, which runs on `std::time::Instant` through the
mm-clock and so cannot be frozen under a paused runtime.

Item 5 reuses step 5c's `PING`/`PONG` helpers and asserts the same
thing; what differs is that the channel has a directory shared, so the
frames reach the demultiplexer, the per-client duplex and the response
pump rather than the no-share path. It had to be driven through the
framed read loop because `run_loop` is the only thing that turns a
shared directory into a server, so a channel driven directly through
dispatch still has no server at all. That is why it is a separate
property rather than another `$build` in 5c's macro.

**A vacuity bug in this step's own work, found and fixed here.** Item
3's channels-list property first drew its entry count uniformly from
`0..200`, and at this step's case budget that reaches the cap of 64 too
seldom: a `ChannelsList::linkable() -> true` mutant **survived it**. The
strategy now draws from the cap's neighbourhood and the mutant dies.
A property about a cap that rarely reaches the cap is a property that
passes, which is the failure this phase's whole design is trying to
avoid, so it is worth recording that it very nearly happened here.

**Confirmed in the management session, and it settles done-criterion
11.** The `linkable() -> true` mutant was re-run here with the
*pre-existing* per-fix unit test disabled, and
`no_channels_list_hands_more_channels_onward_than_a_session_can_link`
fails on its own. So the guard catches that regression without the test
written beside the fix.

That run also turned up something step 5f has to know: **`make test`
stops at the first failing test binary**, because nothing passes
`--no-fail-fast`. With `linkable()` broken and its own unit test left
in place, the protocol crate's suite fails and the renderer's guard
never runs at all -- so a naive mutation run would record "killed" and
learn nothing about the guard. 5f must disable the per-fix test, pass
`--no-fail-fast`, or both, for every mutant it scores.

**Item 5 is not mutation-checked yet.** Its natural mutant is the
webdav backpressure drop, and filling a 32-deep client queue is not
reachable from an eight-frame generated sequence. Whether the property
kills it is step 5f's measurement, and nothing is claimed about it here.

`tools/source-size-baseline` gains `properties.rs` at 1,820 lines,
which crosses the 1,500-line threshold. The guard is one subject and
5c's helper set is deliberately shared across every property, so
splitting it would scatter that set; it is listed rather than split.

**Done-criterion 14 is satisfied: kerbside#825** proposes the
convention there, pointing at `STYLEGUIDE.md`'s three sections and the
phase 2 inventory. It is explicitly a proposal -- it says that nobody
has run the inventory on kerbside, that this is the suggestion that
somebody should, and that no is a fine answer -- and nothing in that
repository was changed.

### Step 5f: what the guard actually catches

Each mutant was applied from a pristine copy by a driver script, run
as one `timeout make test` in a throwaway detached worktree at the
phase head, and restored from the copy. `~/bin/mutation-check` could
not express these mutants: each needs the edit *and* the per-fix tests
disabled in the same run, and the helper takes one edit.

| # | Site, and the edit | Caught by | Per-fix test needed? |
|---|---|---|---|
| 1 | `PlaybackStart::playable` body to `true` | **nothing -- survived** | n/a |
| 2 | `ChannelsList::linkable` body to `true` | `no_channels_list_hands_more_channels_onward_than_a_session_can_link` | no |
| 3 | `STREAM_REPORT` clamp: drop the `.max(STREAM_REPORT_MIN_WINDOW_SIZE)` | `no_activate_report_buys_more_than_one_report_per_three_frames` | no |
| 4 | Mass-storage overshoot: `if received > remaining` to `if false` | `no_sequence_writes_past_what_a_scsi_command_declared`, and its canary | no |
| 5 | GLZ deadline: `get_or_insert_with` to `insert`, making the budget per-reference | `one_images_glz_decode_holds_its_task_for_one_cross_reference_timeout`, and its canary | no |
| 6 | webdav backpressure: `try_send` back to an awaited `send` | **nothing in the guard** -- every one of the 52 `properties::*` tests passed; webdav's own unit tests hung, and the run was killed at 1200s | yes |
| 7 | RDP clipboard bound | **not run** -- out of the guard's reach by construction, see below | n/a |
| 8 | web cursor clamp | **not run** -- out of the guard's reach by construction, see below | n/a |

**Four of the six are killed by the guard with every per-fix test
disabled**, which is what this phase was for. Two are not, and both are
findings rather than steps to retry.

**The two the plan listed outside the renderer were never reachable.**
`shakenfist-spice-renderer/Cargo.toml` names neither
`shakenfist-spice-rdp` nor `ryll`; both of those depend on the
renderer, not the reverse. A guard under
`shakenfist-spice-renderer/src/channels/` cannot execute the RDP
clipboard bound or the web cursor clamp at any input, so they are out
of reach by construction and no mutant was run for them.

**Finding: the guard is blind to a soft refusal, not just to
`playable`.** `drive_one` scores a handler as `Ok(result.is_ok())`, so
a refusal that logs and returns `Ok(())` is indistinguishable from a
handler that accepted the value. Phase 1's own `playback:start`
refusal is exactly that shape, which is why mutant 1 survived: the
no-panic, liveness and arm-coverage properties all see success either
way, and the per-channel "refusing opcodes" floors count only the arms
that return `Err`. The allocation property does not cover it either,
because the harm an unplayable `START` would do is paid off-handler.

This is the finding that matters most, because it bounds what the
guard promises. It does **not** say the guard is weak against the class
this plan is about: mutants 2 to 5 are bounds whose breach is
observable, and the guard killed all four unaided. It says the guard
sees a refusal only when the refusal is a hard one. A convention that
says "a new refusal is caught by the property gate" would therefore be
false as written, and `STYLEGUIDE.md` must say which kind.

**Finding: item 5's property is right and its inputs cannot reach the
bound**, as the note above predicted before 5f ran. The property sends
one to seven mux frames; `CLIENT_WRITE_QUEUE_DEPTH` is 32. Seven frames
cannot fill a thirty-two slot queue whatever they contain, and the
wedge needs a client whose duplex nobody drains, which only a
hand-built test arranges. Mutant 6 was caught, but by webdav's own
unit tests, and as a 1200-second timeout rather than an assertion.

**Decision 5 is therefore met in part, and the shortfall is stated
rather than rounded up.** The guard catches four of the six reachable
bugs phases 1, 3 and 4 fixed, with their own tests disabled. It does
not catch phase 1's playback refusal, and it does not catch the webdav
backpressure drop. Closing either is a change to the guard's design --
scoring refusals by observable effect rather than by return value, and
a hand-built queue-filling test -- and both are out of this phase's
scope.

**2026-12-14 (AEDT), merge CI found the guard's own harness reading an
empty socket.** The webdav liveness property failed in the merge queue
on macOS, on an input of one mux frame and a `PING`, saying the channel
had accepted the `PING` and never sent the `PONG`. The channel had sent
it. `peer_drain` collected the reply with `tokio`'s `try_read`, which
answers from the readiness flag the IO driver sets and returns
`WouldBlock` *without making the syscall* while that flag is unset
(`runtime/io/registration.rs:194`) -- so the drain reported an empty
socket whenever the driver had not yet seen the write, however long the
bytes had been in the receive queue. The helper's comment justified
itself on the kernel's behaviour ("a loopback write completes into the
reader's buffer"), which is true and which `try_read` never consults.

The race is with the IO driver, not with the channel, so it is not a
macOS bug: a socket pair, a flushed write and a drain with no await
between them returns nothing on Linux too, every time. That is now
`peer_drain_sees_a_write_with_no_intervening_await`, which fails
deterministically against the old helper on Linux -- the bug was always
reproducible here and the macOS runner was only the first to be unlucky.

What it cost is the more useful half. Of the three call sites, the
webdav property is the one that flaked, because it asserted the `PONG`
was present. The other two count `STREAM_REPORT`s against an upper
bound, and a short drain makes that count too low -- so the rate
property would have *passed* on a truncated read, measuring nothing.
This is the "a gate that does not run looks exactly like a gate that
passes" shape a third time, and the first instance of it inside the
guard's own scaffolding rather than around it. The fix is in the
helper, so all three sites are covered: `peer_drain` now awaits the
read under a short quiet window, and the webdav property waits for the
`PONG` by needle through `peer_wrote` instead of draining and
searching, which costs a passing case nothing.
