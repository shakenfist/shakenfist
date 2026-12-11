# Phase 3: Arbitrating the unshareable

Three things two clients cannot both have: the desktop's size, the
lock keys and the clipboard. Give each a stated rule, make the one
that needs enforcing enforceable, and tell a client when it is
refused instead of letting the refusal be silent.

Master plan:
[PLAN-multi-client.md](/components/andris/plans/PLAN-multi-client/), phase 3 of six.

**Planning effort: high.** The master plan assigns high effort to
phases 1, 2 and 3, as the phases that "turn on concurrency and
protocol semantics". This one adds the first message andris sends
for a reason other than a session ending, and it is the phase that
decides what two clients may do to each other's view of the
desktop.

## Scope

In scope:

- **The desktop size is refused while more than one session is
  live**, per open question 3. A resize that would not change the
  size still succeeds, however many clients are connected.
- **A refused resize tells the client why**, as a main-channel
  `NOTIFY`. This is new behaviour, not a new message type: the
  replaced-client farewell already sends one.
- **The lock keys keep the rule they have** -- whoever
  synchronised last -- confirmed against two clients rather than
  reasoned about, and `docs/xrdp.md` corrected where it states a
  ryll behaviour that has since been withdrawn.
- **The clipboard's rule is stated and pinned**: the desktop's
  text is offered to every session, a client's text goes to the
  desktop last-setter-wins, and N agents cannot loop text between
  each other. The survey found this already holds and found the
  one line that makes it hold, so the work is a test that fails if
  that line goes, not a mechanism.
- **The rules are documented** in `docs/running.md`, with input
  interleaving stated rather than changed.

Out of scope, and why:

- **The too-frequent-resize refusal stays silent to the client.**
  It is a second caller of the same refusal path and giving it the
  same `NOTIFY` was offered and declined on 2026-11-30, as wider
  than this phase. Decision 3 records the inconsistency that
  leaves, and it is in Future work.
- **Re-applying a size when the second client leaves.** The
  desktop keeps the size it had, and nothing restores the
  remaining client's preference. Decision 7 explains why, and what
  the operator sees.
- **Per-client sizes or views.** Already Future work in the master
  plan; it would dissolve this arbitration rather than state it.
- **A shared capture, and the cost of a second client** -- phase
  4.
- **The `docs/` page on sharing a desktop between clients** --
  phase 5, which owns the documentation reversal and is the right
  place for one page that gathers all three rules. This phase puts
  each rule where that rule already lives, so phase 5 has
  something true to gather.
- **Anything in `andris/src/server/stats.rs`.** As in phase 2, an
  arbitration decision is not a rate over an interval.

## What the survey found

The master plan's phase 3 section was written on 2026-11-17, before
phases 1 and 2 executed. Four of its claims are wrong, and the
first of them is load-bearing. All four are corrected at source in
the master plan's own section and in `docs/plans/index.md` as part
of the planning commit, so the next reader does not trip over them;
no later step need redo that.

### 1. There is no refusal `NOTIFY` to put the reason in

The section says to refuse a resize "with the reason in the
existing refusal `NOTIFY`", and open question 3 says to "say so in
the `NOTIFY` andris already sends when a resize is refused".

Andris sends exactly one `NOTIFY`, and it is the replaced-client
farewell (`server/main_channel.rs:280`, built by `replaced_notify`
at `:295-303`). A refused resize sends `VD_AGENT_REPLY` with
`VD_AGENT_ERROR` (`server/agent.rs:681-689`) and logs the reason
server-side, once per connection
(`refusal_logged`, `:364-365`; `throttle_logged`, `:368`). That
reply is eight bytes and cannot carry a reason at all:
`VdAgentReply` is `{ reply_type: u32, error: u32 }`
(ryll's `shakenfist-spice-protocol/src/messages/vd_agent.rs:298-308`).

So the phase has to decide what it sends, not where to put a
sentence. Two facts make the answer cheap:

- **Kerbside already passes it.** Its allowlist treats
  `MIGRATE`(1) through `NOTIFY`(7) as the server base messages,
  valid on every channel
  (`kerbside/rust/kerbside-proxy/src/allowlist.rs:46-51`). No
  kerbside change, which the master plan's prompt requires
  checking for every message andris adds.
- **Ryll shows it to the user.** It decodes a main-channel
  `NOTIFY`, logs it at the severity given, and emits a
  `NotificationEntry` into its notification UI
  (`shakenfist-spice-renderer/src/channels/main_channel.rs:1050-1083`
  at the pinned revision).

### 2. The agent cannot see how many clients are connected

`ChannelContext` carries the session, the platform, the caps, the
channel id and the display options, and nothing else
(`server/channel.rs:107-119`). `Agent::new` takes a session id and
a `&Platform` (`server/main_channel.rs:168`;
`server/agent.rs:393-400`). Neither can answer "how many clients
hold the desktop".

The registry can: `SessionRegistry::len()` shipped in phase 1
(`server/session.rs:593`). What is missing is a path from it to
the agent. The cost is small and known:

- The only production `ChannelContext` is built in `serve_channel`
  (`server/mod.rs:766-772`), where `shared.registry` is already in
  hand -- two lines later it is lent to `EndSessionOnDrop`.
- The other three construction sites are all inside `mod tests`:
  `server/main_channel.rs:383` and `:430`, and
  `server/inputs.rs:522`.
- `Shared.registry` is an owned `SessionRegistry`
  (`server/mod.rs:317`), so a handle that outlives the call needs
  it behind an `Arc`.

### 3. ryll#517 is fixed, and a documentation page still describes it

The section asks this phase to confirm lock keys do not fight
"given ryll repeats its lock state on an idle inputs channel
(shakenfist/ryll#517)". That issue closed on 2026-10-13 -- before
the master plan was written -- and the fix is in the revision
andris pins: ryll `2355c97` ("Stop restating lock keys as an inputs
keepalive"), and at pin `38c51ef` the opening `KEY_MODIFIERS` is
commented as "the only KEY_MODIFIERS ryll sends", with a test
asserting an idle inputs channel sends nothing after it.

That makes the phase's lock-key work smaller than the section
thought, and it makes `docs/xrdp.md:294-299` wrong: it states the
10-second repeat as current behaviour and cites the issue as a
known gap. Two ryll clients do not fight over the locks, because
neither repeats anything.

### 4. The clipboard is already loop-safe, and one line is why

The section says "the phase must check that N agents cannot loop
text between each other". It cannot, and the reason is narrow
enough to be worth pinning: `offer` records the text in
`last_crossed` *as it offers it* (`server/agent.rs:1021`), not
only when a client sends text in. So

1. client A sends `T`; agent A sets `last_crossed = T` and puts it
   on the desktop (`:917-938`);
2. the desktop change wakes every agent's own receiver
   (`Clipboard::changes`, one per agent, taken in `Agent::new`);
3. agent A suppresses its own echo on `last_crossed` (`:982`);
4. agent B offers `T` to client B **and records it**, so if client
   B's clipboard manager grabs and offers `T` back, agent B
   suppresses that too.

Remove line `:1021` and step 3c's test must fail: that is the
mutation this phase owes.

Two smaller things, for the briefs rather than the decisions:

- **Line numbers.** The master plan's "What is not ready" cites
  `server/agent.rs:549` for the monitors-config-to-`set_size`
  path. It is `monitors_config` at `:648` and `resize` at `:714`,
  which calls `DisplayControl::set_size` at `:717`.
  `server/inputs.rs:456` for the lock merge is right:
  `set_locks` is at `:455`.
- **Input interleaving needs no work.** The claim that input from
  several clients interleaves in the platform's queue by arrival
  is true by construction: there is one `input: Arc<dyn
  InputSink>` on the platform (`platform/mod.rs:758`) and every
  session's inputs channel injects into it. Documented, not
  changed.
- **Nothing tracks a client's requested size.** `ClientWindow`
  (`server/agent.rs:261-274`) is the agent token window, not a
  window geometry. This is why decision 7 is a deferral rather
  than a small addition.

## Decisions

1. **A resize is refused while more than one session is live.**
   Open question 3, answered 2026-11-30 in favour of the master
   plan's recommendation. Two differently-sized client windows
   otherwise fight over the RandR mode frame by frame, and a
   thrashing desktop is worse for both users than a fixed one.
   This remains the decision most likely to be argued with, and it
   is reversible in either direction: the condition is one
   comparison in one place.

2. **The refusal reaches the client as a main-channel `NOTIFY`**,
   severity `Warn`, visibility `High`, `what = SPICE_WARN_GENERAL`
   -- the same shape as `replaced_notify`
   (`server/main_channel.rs:295-303`), which is the only other
   `NOTIFY` andris sends. Answered 2026-11-30. A refusal the user
   cannot see is the failure mode that produced this whole plan:
   the 2026-11-17 journal is a record of an operator unable to
   tell why his desktop kept going away. The `VD_AGENT_REPLY`
   error is still sent, unchanged, for clients that act on it.

3. **The too-frequent-resize refusal is left silent.** It was
   offered the same `NOTIFY` on 2026-11-30 and declined as wider
   than this phase. The inconsistency is real and worth naming:
   after this phase one of two refusal paths tells the client and
   the other does not, which a reviewer should expect to see
   argued. It is in Future work rather than hidden, and the
   mechanism this phase builds is the thing that would make it a
   one-line change later.

4. **The agent reads the count from the registry, through
   `ChannelContext`.** `Shared.registry` becomes
   `Arc<SessionRegistry>`, `ChannelContext` gains a `registry:
   Arc<SessionRegistry>`, and `Agent::new` takes it. Two
   alternatives were considered and rejected:

   - *An `Arc<AtomicUsize>` the registry maintains.* It would
     duplicate what `len()` already answers, giving two sources of
     truth for one number and a way for them to disagree.
   - *An opaque `Arc<dyn Fn() -> usize>`.* It hides which
     quantity is being read, so a reader cannot tell from the
     agent whether the count includes a session that is still
     linking.

   The objection to the chosen shape is that it hands the agent
   more than it needs. The answer is a doc comment saying the
   agent reads only `len()`, and a reviewer check that it does.

5. **Only a resize that would change the size is refused.** A
   request for the size the desktop already has is a RandR query
   and nothing more, which the code already recognises
   (`Resized::Unchanged`, and the refund at
   `server/agent.rs:655-665`). Several clients re-send their whole
   monitors configuration on every window event and on reconnect,
   so refusing those would mean telling a client off for asking
   for what it already has, repeatedly. The condition is therefore
   "more than one session, and the size would change", and the
   ordering falls out: ask the desktop only when the count is one,
   and compare against the desktop's current size otherwise.

6. **The count is read when the request arrives, and the race is
   benign.** A second client can link immediately after a resize
   was applied, and then the desktop is a size that client did not
   ask for. Nothing is corrupted by that: the desktop simply keeps
   a size, which is the state this rule exists to protect. Locking
   the two together would mean holding the registry across a
   blocking `set_size`, which is worse than the race.

7. **Nothing re-applies a size when the count drops back to one.**
   When a second client leaves, the desktop keeps whatever size it
   had. Doing better would mean remembering each client's last
   requested geometry -- state nothing keeps today (survey) -- and
   waking the remaining agent on a registry change, which the
   registry cannot signal. What the operator sees instead: any
   window event on the remaining client re-sends its monitors
   configuration, and with the count back to one that resize is
   applied. So it self-heals on the first window move or
   reconnect, and stays wrong until then. `docs/running.md` says
   so, and Future work carries the better version.

8. **The client is told once per spell of being refused.** A flag
   on the agent, set when the first refusal is notified and
   cleared the next time a resize is applied. Sending a `NOTIFY`
   per refused request would put one notification per mouse-move
   into ryll's UI while a window is being dragged; telling the
   client once per connection, as the log does, would say nothing
   to a user who tries again an hour later after the other client
   has come and gone. Clearing on an applied resize gives one
   notification per period during which resizing does not work,
   which is the thing the user wants to know.

9. **The lock-key rule does not change.** "Whoever synchronised
   last" is already the behaviour and already the documented rule
   (`docs/xrdp.md:289-293`), and `set_locks`
   (`server/inputs.rs:455-470`) already exempts a lock whose key
   the client is holding. With ryll#517 fixed, N clients
   synchronise once each at connect and never again, so there is
   nothing to arbitrate. The phase confirms this with a test and
   corrects the page, rather than choosing a rule.

10. **The clipboard's rule does not change either**, and is
    stated: the desktop's text is offered to every session; a
    client's text goes to the desktop last-setter-wins; and no
    text loops, because `offer` records what it offered. The phase
    adds the test that makes the third claim falsifiable.

## Step plan

The steps run **in sequence**, not in parallel. 3b tests what 3a
builds, 3d documents what 3a to 3c established, and all four write
to one worktree and run cargo in one devcontainer, which two
concurrent steps would trip over. 3c is independent of 3a's code
and could in principle go first; it runs third so that a defect it
finds reaches 3d before the documentation is written.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | The mechanism. Read decisions 1 to 8 and survey findings 1 and 2 of this plan first. (i) Make the registry reachable. `andris/src/server/mod.rs:317`: `Shared.registry` becomes `Arc<SessionRegistry>`, built at `:373`. Two places borrow it: `EndSessionOnDrop.registry` is `&'a SessionRegistry` (`:697-700`) and so is `HandshakeContext.registry` (`:671`), and both take `shared.registry.as_ref()`. Neither has to: a struct literal field is a coercion site, so `&shared.registry` would still compile. `HandshakeContext` is the site to watch, because survey finding 2 enumerates `ChannelContext`'s sites and not that one. Add `registry: Arc<SessionRegistry>` to `ChannelContext` (`andris/src/server/channel.rs:107-119`), doc-commented as being there for the count of live sessions and read only through `len()`. Set it at the production site (`mod.rs:766-772`) **and at the three sites inside `mod tests`**: `main_channel.rs:383`, `main_channel.rs:430`, `inputs.rs:522`, each of which already builds a registry a line or two above. Do this in the same commit: phase 2 recorded leaving an equivalent struct-literal fix to a later step as a departure that would have produced a commit that does not compile. (ii) `Agent::new` (`andris/src/server/agent.rs:393-400`) takes the registry as a third parameter and stores it; pass `ctx.registry.clone()` at `main_channel.rs:168`. (iii) Thread the connection to the refusal. `handle` (`agent.rs:582`) has no `conn`, but its only caller `data` (`:440`) does, and already calls `self.handle(message).await` inside the `self.reassembler.push(chunk)` loop, so the borrow is already proven. Give `handle` and `monitors_config` a `conn: &mut ChannelConn<MainOpcode>` parameter. (iv) In `monitors_config` (`:648-690`), inside the `Ok(size)` arm, before the budget is spent: if `self.registry.len() > 1` and `size` differs from the desktop's current size, refuse -- do not call `self.resize`, and charge the budget, because telling a changing resize from a repeated one costs a size read and nothing else paces those -- then send the `NOTIFY` per decisions 2 and 8 and leave `applied` false so the existing `VD_AGENT_REPLY` carries `VD_AGENT_ERROR` unchanged. Per decision 5 a request for the current size must still reach the `Resized::Unchanged` path, so read the desktop's size rather than inferring it; `DisplayControl` cannot read a size -- it has only `set_size` (`andris/src/platform/mod.rs:693-699`) -- so give `Agent` an `Arc<dyn DisplayGeometry>` beside its `display_control`, from the `&Platform` `Agent::new` already takes, and read `size()` (`platform/mod.rs:577-581`) on the blocking pool as `read_size` does at `andris/src/server/inputs.rs:146-152`. That read returns a `Result`: fail open, because a client that cannot resize at all because andris could not tell whether the size would change is worse off than one that resizes into decision 6's race. Build the `NOTIFY` with a module-level helper beside the refusal, mirroring `replaced_notify` (`main_channel.rs:295-303`) for severity, visibility and `what`; its text names how many clients hold the desktop and that the size is fixed while more than one does. Reuse the `SPICE_WARN_GENERAL` constant (`main_channel.rs:72`) rather than writing 0, making it `pub(crate)` if it is not. Decision 8's flag is a new `bool` field beside `refusal_logged` (`:364-365`), set when the `NOTIFY` goes out and cleared on `Resized::Applied` in `resize` (`:720-726`). Log the refusal too, at warn, once per connection like its neighbours. Unit tests in `agent.rs`'s own test module: with a registry of two sessions a changing resize is refused, sends one `NOTIFY` and asks the platform for nothing; with two sessions a request for the current size is **not** refused and sends no `NOTIFY`; with one session a changing resize is applied; a second refusal on the same connection sends no second `NOTIFY`; and a refusal after an applied resize does send one. Do **not** touch `andris/src/server/stats.rs`, and do not give the too-frequent refusal a `NOTIFY` (decision 3). Commit: "Fix the desktop size while clients share it." |
| 3b | high | opus | none | The two-client tests. `andris/tests/multi_client.rs` is phase 1's file and the pattern to follow; the rig helpers you need are `start_with_max_clients` (`andris/tests/support/mod.rs:147`), `open_main` (`:402`), `open_new_main` (`:411`), `open` (`:345`), `live_ids` (`:446`) and `Captured` (`:649`). `andris/tests/agent.rs` has the existing single-client resize tests: read them for how a monitors config is sent and how the `VD_AGENT_REPLY` is read, and follow them rather than inventing a second idiom. Add to `multi_client.rs` (not a new file: these are two-client behaviours and that is what the file is for): with `--max-clients 2` and two clients linked, a resize from one is refused, the `VD_AGENT_REPLY` carries `VD_AGENT_ERROR`, a `NOTIFY` arrives on that client's main channel whose text says the size is fixed, and the desktop's size is unchanged; the second client's main channel receives **no** `NOTIFY`, since only the asker is told; with the second client's session ended, a resize from the first is applied and its reply carries `VD_AGENT_SUCCESS`, which is decision 7's self-healing path and the test that stops the refusal becoming permanent; with two clients, a monitors config naming the desktop's current size succeeds and sends no `NOTIFY` (decision 5 -- this is the one that would fail if 3a refused on the count alone); and two refusals in a row produce one `NOTIFY` (decision 8). Assert on what arrives, never on a timeout alone, and use the rig's bounded waits: time cannot be paused because the rig uses real sockets, as phase 2's survey finding 5 recorded. Commit: "Test the desktop size with two clients." |
| 3c | high | opus | none | Confirm the clipboard and the lock keys across two sessions, and report rather than fix. Read decisions 9 and 10 and survey findings 3 and 4. **Clipboard**: with `--max-clients 2` and two clients, each with a main channel, assert that text put on the desktop is offered to both; that text sent in by one client reaches the desktop and is offered to the other; that the sender is not offered its own text back; and that the second client does not send it back again -- the loop the master plan asked to be ruled out. Then prove the test is load-bearing by mutation: delete `self.last_crossed = Some(text.clone())` from `offer` (`andris/src/server/agent.rs:1021`) and confirm a test fails and names the right thing. Run the mutant on a copy of the tree, restore from the copy and never with `git checkout <dir>`, keep the mutants in a runnable script under the scratch directory you are given, run each under `timeout`, and count a timeout as killed. The project's `$HOME/bin/mutation-check` and the `mutation-check` skill are the house tooling for this. **Lock keys**: with two clients, each with an inputs channel, assert that a `KEY_MODIFIERS` from one sets the desktop's locks and that a later one from the other overrides it -- "whoever synchronised last" -- and that neither client's idle inputs channel sends anything that undoes the other, which is survey finding 3's claim about the pinned ryll. The existing single-client lock tests are in `andris/tests/inputs.rs` and the merge being exercised is `set_locks` (`andris/src/server/inputs.rs:455-470`). **If either audit finds a defect, report it and stop; do not fix it.** The management session decides whether it belongs in this phase, and a clipboard or lock defect found here is exactly the kind of thing that grows a phase past its scope. Expect to add no `andris/src/` changes at all; say so if you do. Commit: "Test the clipboard and lock keys with two clients." |
| 3d | medium | sonnet | none | Documentation. Four edits, no more. (i) `docs/running.md`, the resize prose at `:591-620`: the desktop's size is fixed while more than one client holds it, a client that asks for a change is refused and told so, a client that asks for the size the desktop already has is not (decision 5), and when the other client leaves the desktop keeps its size until the remaining client asks again, which it does on its next window event or reconnect (decision 7). Keep it beside the existing refusal and throttle paragraphs rather than starting a section. (ii) `docs/running.md`, the clipboard prose at `:541`: the desktop's text is offered to every client, a client's text goes to the desktop last-setter-wins, and text does not come back to the client that sent it. It also does not reach the other client: andris is not told about text it set itself, so a copy in one client is pasteable on the desktop and in that client, and reaches the second client only once a program on the desktop copies something. Step 3c established this and it is a limit an operator will meet, so say it plainly rather than leaving the page to imply a shared clipboard. (iii) `docs/running.md`, the connection-limits prose phases 1 and 2 wrote (`:404-430`): one sentence that input from several clients interleaves in the desktop's queue by arrival, as it already does between RDP and SPICE, linking to `docs/xrdp.md`. (iv) `docs/xrdp.md:294-299`: delete the sentences describing ryll's 10-second lock repeat and the ryll#517 citation. That behaviour was withdrawn in ryll `2355c97` and the revision andris pins has it; the paragraph's first three sentences (`:289-293`) stay, because "whoever synchronised last" is still the rule. Also correct `ARCHITECTURE.md:26`, whose main-channel row says monitors config "becomes a resize request to the platform", with a clause saying it is refused while more than one client holds the desktop -- one clause, because that row would otherwise state something false; nothing else in `ARCHITECTURE.md` changes, no component was added and no data moves differently. `AGENTS.md` does not change: no convention changed. Do **not** write the `docs/` page that gathers all three rules in one place, which is phase 5's, and leave `docs/plans/` alone. Wrap prose as the surrounding file does. Commit: "Document how two clients share a desktop." |

## Execution notes

Written as the phase runs: departures from the briefs above,
premises that were checked, and anything a later step should not
re-derive.

**2026-11-30 (AEDT), back brief.** Decisions 4, 5 and 8 were put to
the operator and confirmed as planned. The session also has
permission to push the branch and open the pull request once the
steps are done.

**Premises checked before 3a was briefed, and two found wrong.**
`DisplayControl` cannot read a size: it has one method, `set_size`
(`platform/mod.rs:693-699`). Decision 5's comparison therefore
needs `DisplayGeometry::size()` (`platform/mod.rs:577-581`), which
`server/inputs.rs:146-152` already wraps in `spawn_blocking`, and
the agent gained an `Arc<dyn DisplayGeometry>` for it. That read
can fail, which the row did not cover; it fails open. Separately,
`main_channel.rs:383`'s test built its registry as a temporary
rather than binding it, so that site needed more than a field.
Both are corrected in 3a's row.

**3a: a fifth borrow site, and the coercion claim was wrong.**
`HandshakeContext.registry` (`mod.rs:671`) borrows the registry
too, which survey finding 2 does not list. The row's claim that
`&Arc<T>` "does not coerce in a struct field position" is false --
a struct literal field is a coercion site -- so neither borrow site
had to change, although both now say `as_ref()` explicitly.

**3c: text does not cross from one client to another**, which the
definition of done above claimed it did. That item was wrong, and
is corrected there. `Agent::offer` has two callers
(`server/agent.rs:545` and `:682`) and both are driven by the
desktop's own clipboard; nothing carries one agent's inbound text
to another agent. That is the platform's documented contract --
"text andris sets with `Clipboard::set` is not reported back to
it" (`platform/mod.rs:706-713`) -- and both backends implement it
deliberately, the synthetic one reporting the text another program
had as gone (`platform/synthetic/mod.rs:731-733`) and the X11 one
publishing `None` as it takes the selection, with a comment saying
a client connecting later would otherwise be offered andris's own
text as the desktop's (`platform/x11/clipboard.rs:962-964`). So
this is a stated limit rather than a defect, it predates this plan,
and fixing it is a mechanism this phase does not have in scope. It
is filed as an issue and carried in the master plan's Future work,
and a test pins what andris does today so that a change which made
text cross would turn that test around. The management session
reproduced all three sites before accepting the finding.

**3a: the refusal is charged to the resize budget**, departing from
the row as written, which said not to spend it. The row believed a
refusal asked the desktop for nothing. Decision 5 means a refusal
reads the desktop's size, and agent flow control bounds how many
chunks are in flight rather than how fast they arrive -- a token is
handed back as each chunk is handled -- so the resize budget is the
only thing pacing client-driven work on the desktop. A refusal
ahead of the budget would let a client buy an unbounded number of X
round trips by sending monitors configurations as fast as the
socket allows. Charged, a client dragging a window is told once and
then met with silence, and its reply is `VD_AGENT_ERROR` either
way. The management session made this change when reviewing 3a.

## Risks and mitigations

| Risk | Mitigation, and who checks |
|------|---------------------------|
| The `NOTIFY` floods a client's notification UI while a window is dragged. Each drag step is a monitors config, and decision 5 means every one of them that changes the size is refused. | Decision 8: one `NOTIFY` per spell, cleared on an applied resize. Step 3a unit-tests that a second refusal is silent and 3b asserts it end to end. The management session checks the flag is cleared in `resize`'s applied arm and not somewhere a failed resize also reaches. |
| Refusing on the count alone would refuse the configs clients re-send on every window event, so a two-client desktop would log and notify constantly while nothing was being asked for. | Decision 5 refuses only a size that would change. This is the one property with a test in two steps on purpose: 3a's unit test and 3b's integration test. |
| Giving the agent the whole registry invites a later change to call more of it -- `sessions()`, `end()` -- from inside a message handler. | Decision 4's doc comment says `len()` only. The management session greps the agent for `self.registry.` when reviewing 3a and rejects anything else. |
| A reviewer argues decision 3: one refusal path tells the client and the other does not. | It is recorded as a declined option with its date and reason, and as Future work, rather than left to be discovered. If the argument lands, the mechanism 3a builds makes it a small change. |
| The desktop stays at a departed client's size, and a user who does not move the window sees no way back. | Decision 7, documented in 3d, and 3b's test proves the next resize is applied so the state is not sticky. Named in Future work. |
| Step 3c finds a real clipboard or lock defect and the phase grows to fix it. | The brief says report and stop. The management session decides, and would rather land this phase with an issue filed than fold an unplanned fix into it. |
| Adding a field to `ChannelContext` or to `Shared` breaks construction sites that are easy to miss, as adding one to `ServerOptions` did in phase 2. | Survey finding 2 enumerates all four `ChannelContext` sites, and 3a's brief names the `EndSessionOnDrop` line that will not compile. `make lint` catches the rest. |
| The size read that decision 5 needs blocks the runtime if `DisplayControl` is synchronous. | 3a's brief points at `resize`'s own `spawn_blocking` (`agent.rs:715-717`) as the pattern. The management session checks the read is not done inline. |

## Definition of done

Falsifiable items only.

- With `--max-clients 2` and two clients linked, a monitors config
  that would change the desktop's size is refused: the desktop's
  size does not change, the `VD_AGENT_REPLY` carries
  `VD_AGENT_ERROR`, and a `NOTIFY` arrives on the asking client's
  main channel.
- The other client receives no `NOTIFY` for that refusal.
- With two clients linked, a monitors config naming the desktop's
  current size is **not** refused and produces no `NOTIFY`.
- With one client linked, a monitors config that changes the size
  is applied, and the reply carries `VD_AGENT_SUCCESS`.
- After the second client's session ends, a resize from the
  remaining client is applied.
- Two refused resizes on one connection produce one `NOTIFY`; a
  refusal after an applied resize produces another.
- `git diff develop -- andris/src/server/stats.rs` is empty.
- No new SPICE message type is sent: every `send_msg` the diff
  adds names `MainOpcode::Notify`.
- `self.registry` is read in `andris/src/server/agent.rs` only
  through `len()`, checked by grep.
- Deleting `self.last_crossed = Some(text.clone())` from `offer`
  (`agent.rs:1021`) makes a test in step 3c's set fail, and the
  failure names the clipboard crossing. Recorded with the mutation
  script's path and the running count across phases.
- Text put on the desktop is offered to both of two clients; text
  from one client reaches the desktop and does not come back to
  its sender. It does **not** reach the other client, which is
  what the platform's clipboard contract says and is pinned by a
  test of its own; the earlier form of this item claimed it did,
  and was wrong.
- A `KEY_MODIFIERS` from one of two clients sets the desktop's
  locks, and a later one from the other overrides it.
- No sentence in `docs/xrdp.md` says ryll repeats its lock state
  on an idle inputs channel, and no link to ryll#517 remains in
  that paragraph.
- `docs/running.md` states, in the resize prose, that the size is
  fixed while more than one client holds the desktop, that asking
  for the current size is still allowed, and what happens when the
  other client leaves.
- `ARCHITECTURE.md`'s main-channel row does not say a monitors
  config becomes a resize without saying when it does not.
- `make lint` and `make test` pass, and `pre-commit run
  --all-files` is clean. Cargo runs in Docker, never on the host.

## Back brief

Before executing any step, back brief the operator on the
understanding of this phase and how the intended work aligns with
it.

**Gate before step 3a.** Three of this phase's decisions are cheap
to agree now and expensive to redo once the tests and
documentation are written against them. Open question 3 and the
shape of the refusal were both answered on 2026-11-30 and are
recorded as decisions 1 and 2; what remains to confirm is:

1. **Decision 4, the registry handle.** `Arc<SessionRegistry>` on
   `ChannelContext` touches four construction sites and `Shared`.
   Reversing it later means revisiting all of them.
2. **Decision 5, refusing only a changing resize.** It decides
   what the agent reads before it refuses, and therefore whether
   the agent needs the desktop's size at all.
3. **Decision 8, one `NOTIFY` per spell.** The alternatives --
   every refusal, or once per connection -- change 3a's field,
   3a's and 3b's assertions and 3d's paragraph.
