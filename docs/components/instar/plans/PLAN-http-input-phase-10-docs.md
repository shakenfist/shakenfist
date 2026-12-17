# HTTP input phase 10: documentation and threat model

## Status: In progress

## Planning effort

Planned at high effort. The work itself is prose, but what the prose
must claim is a security judgement: this phase is where instar states,
in a document a reader will cite, what the host/fetcher partition
guarantees and what it does not. Getting that wrong in the
overclaiming direction is the specific failure a threat model exists to
prevent, and nine phases of measurement are the evidence it has to
summarise without restating.

The master plan specifies no review effort for this phase.

## Scope

**In.**

* A new threat-model section in `docs/security.md` describing the
  privileged VMM / confined `instar-fetch` partition: what the boundary
  is, what crosses it, what the fetcher can still do, what it cannot,
  and which of those claims rest on a test rather than an argument.
* Repairing the pointer at `docs/security.md:40-41`, which promises
  `remote-input.md` describes the second confined process and which
  `remote-input.md` does not keep.
* A row for remote input in `ARCHITECTURE.md`'s *Where the detail
  lives* table.
* Naming the second containment boundary in the README's `## Security`
  section, which today describes only the KVM sandbox.
* A standing security property for the partition in
  `docs/security-audits.md`.
* A cross-link from `docs/remote-input.md` to the new section.

**Out, and why.**

* **Restating any mechanism.** The confinement layers, the denied
  address classes, the deadline values and the descriptor table are
  already documented, each in exactly one place. This phase links to
  them. See decision 2.
* **A page for `copy`.** `copy` has no `docs/` page at all; its row in
  `remote-input.md` is the only one with no link. That is a phase 7
  discovery already recorded as a non-goal, it predates this plan, and
  it is not about remote input.
* **`--spool`.** `docs/info.md:233` says instar "does not have [it]
  yet", which is true and stays true until phase 12. The threat model
  describes the refusal, not the future flag.
* **#1041.** `check` on a source with no bytes still reports `no result
  received` where qemu-img exits 63. This phase must not describe it as
  fixed; fixing it needs a guest change and belongs nowhere near a
  documentation phase. See *What the survey found*, which also records
  that the issue is wrongly closed.
* **Any code change.** If the survey or a step finds a defect, it is
  recorded and filed, not fixed.

## What the survey found

A sub-agent verified every factual claim in the master plan's phase 10
section (`PLAN-http-input.md:1444-1452`) against the tree, and the
management session re-checked each finding that changes the phase's
shape. Two of the section's four claims are false. The corrections are
made at source in the master plan as part of this phase's planning
commit, so a later step should not redo them.

### The partition section does not exist, and the master plan says both things

The phase 10 paragraph says the phase extends "the partition section of
`docs/security.md`". There is no such section. `docs/security.md` is
710 lines with three process-model headings — `## Threat model`,
`### The KVM sandbox` and `### Parser vulnerability containment` — and
every occurrence of the word "partition" in the file is a disk
structure: MBR/GPT partition tables at lines 590, 592 and 596. The
string `instar-fetch` does not appear in the file at all.

The master plan contradicts itself about this across sixty lines.
Phase 9's own text at `PLAN-http-input.md:1388` says plainly
"`docs/security.md` has no partition section yet; phase 10 writes it",
and three phase plans agree that phase 10 owns it
(`PLAN-http-input-phase-04-confinement.md:78`,
`-phase-08-failures.md:55`, `-phase-09-tests.md:56`). Only the phase 10
paragraph reads as though the section already existed. Phase 9's
version is the correct one.

### `docs/security.md` carries a pointer the target does not keep

`docs/security.md:40-41` reads: "An input read over the network adds a
second confined process, described in" and then links to
`remote-input.md`. That page does not describe it. Its seven headings cover which arguments accept a URL,
what a refusal says, what a remote input cannot do, what you see while
it runs, what a failure says, deadlines and retries, and the two
environment variables; the process split, the confinement layers and
the trust boundary are not among them, and it delegates the transport
to `docs/info.md`. So a reader following the security page's only
mention of the partition lands on a page that points somewhere else
again.

This was written at phase 7, when `remote-input.md` was created, and it
has been a dangling claim ever since. It is the natural hook for the
new section and is repaired in the same change.

### `ARCHITECTURE.md` has no component inventory, and already describes the fetcher

The phase 10 paragraph says the phase updates "`ARCHITECTURE.md`'s
component inventory -- a second process is a change in the shape of the
system". There is no component inventory in the file. What there is, at
`ARCHITECTURE.md:69-89`, is a `### Reading an input over the network`
section that already names `instar-fetch`, states that the seccomp
policy contains no `socket`, `connect` or `openat`, describes the
deny-all Landlock ruleset and the `SCM_RIGHTS` hand-off, explains why a
TLS trust anchor arrives as bytes, and links to
`docs/crates/fetch-protocol.md`, `remote-input.md` and `info.md`.
Phase 7 added it. The shape-of-the-system change the paragraph
anticipates has already landed.

What is missing is one row: the *Where the detail lives* table at
`ARCHITECTURE.md:193-207` has a Security row pointing at
`security.md` and no row for remote input or the fetch protocol.

### The claims already live in five places, and that is the hazard

The single most useful thing the survey returned is the inventory of
where facts about remote input are already stated, because the risk
this phase runs is not omission but contradiction. Each of these is
currently the only place its fact is stated:

* `docs/info.md:112-118` — the privileged side "resolves nothing,
  connects to nothing and opens no path" from the fetcher's view, and
  why DNS rebinding "does not arise".
* `docs/info.md:164-202` — the complete denied address-class list, and
  the deliberate choice that the refusal message never names the
  address.
* `docs/info.md:204-224` — URL refusals: credentials, fragment,
  bytes, port, host length.
* `docs/info.md:226-269` — open-time refusals, including the `--spool`
  promise at `:233`.
* `docs/info.md:271-320` — TLS and `INSTAR_FETCH_TRUST_ANCHOR`.
* `docs/info.md:72-85` — the confinement summary, the `--verbose` layer
  lines, and what a `SIGSYS` means.
* `docs/crates/fetch-protocol.md:585-660` — the Confinement section:
  the two-stage split, the rlimits, `no_new_privs`, deny-all Landlock,
  the per-backend allowlist table, and why a filesystem denial cannot
  precede the `exec`.
* `docs/crates/fetch-protocol.md:520-548` — the spawn ordering
  ("before it opens `/dev/kvm`") and the descriptor table.
* `docs/remote-input.md:191-211` — the 15 s attempt, 45 s operation,
  four attempts, 60 s reply, and the honest limit that there is no
  whole-operation deadline and no byte or request cap.
* `AGENTS.md:110-121` — the invariant, for agents.

The confinement triad (deny-all Landlock, no `socket`/`connect`, a
per-backend syscall allowlist) is the one fact already stated in four
places: `ARCHITECTURE.md:77-78`, `AGENTS.md:110-121`,
`docs/info.md:72-85` and `fetch-protocol.md:585-660`. This phase adds
no fifth.

### What is genuinely undocumented

Two of the claims phase 9 enumerated exist nowhere under `docs/`:

* That a compromised fetcher "degrades to the attacker controls the
  image", which is the argument the whole partition rests on, and the
  reason the partition is cheap: instar already assumes its input bytes
  are hostile.
* That a hostile response header cannot reach the privileged process,
  because that process never parses one. The property is the absence of
  code.

Neither is tested, and neither can be. They are the two sentences a
threat model most needs and the two least suited to a test, which is
why decision 4 makes the evidence split part of the document rather
than a thing the plan knows and the reader does not.

A third is documented but only for a developer: the fork refusal's
"unprivileged only" caveat, which review added to phase 9 after the
first implementation skipped silently on a privileged harness, lives in
`docs/testing/harness.md:75-80` and in no security page.

### The partition is not total, and the right word is narrower

The master plan's open question at `PLAN-http-input.md:266` asks
whether the documentation "can state that the partition is total". It
cannot, and the descriptor table is why. For a remote input the fetcher
holds descriptors 0, 1, 2 and 3 across the `exec` — `/dev/null`,
`/dev/null`, stderr or `/dev/null`, and its end of the socket — and
then receives one more over the socket: the connected network socket
the privileged side dialled. `MAX_PASSED_FDS` is 1
(`src/crates/fetch-protocol/src/socket.rs:57`), and `RLIMIT_NOFILE`
stays at 8 for both backends because a failed connection is closed
before a replacement is asked for, so two network descriptors never
coexist.

So the fetcher holds exactly one capability that matters: a connected
socket to one pinned address. That is a stronger and more useful
statement than "total", because it is both true and checkable, and it
is what makes the degradation argument work — a fetcher that can only
talk to the server it was pointed at, and only return bytes, cannot do
more than lie about the image.

### Four documentation hooks couple docs to code

A documentation phase needs these up front:

* **`docs-line-references`** (`.pre-commit-config.yaml:259-265`) bans
  `file.rs:123`, `/blob/<branch>#L12`, and the `lines N-M` forms in
  `docs/`, `.claude/`, `README.md`, `AGENTS.md` and `ARCHITECTURE.md`.
  It excludes `(^|/)plans/`, which is why this plan may cite lines and
  the documents it produces may not. Name functions and test names
  instead.
* **`fuzz-target-counts`** (`tools/ci/check-fuzz-targets.sh`) has
  `docs/security-audits.md` in its `files:` filter, so touching that
  file runs the whole fuzz-target check. The count is 47 and the script
  passes today.
* **`doc-links`** (`check-doc-links.py`, `always_run`) requires every
  relative link and `#anchor` to resolve, so a new heading's slug has
  to match what the links to it use.
* **`doc-order`** (`check-doc-order.py`, `always_run`) requires a new
  `docs/` page to be listed in `order.yml`. This phase adds no page, so
  it will not fire — which is itself a reason not to add one.

### Nothing else was wrong

The two remaining claims in the phase 10 paragraph hold.
`docs/remote-input.md` does exist, was created by phase 7 (commit
`076d1d57`, "Document which operations accept a URL", in PR #1079), and
is 250 lines, so the phase extends it rather than writing it. "Nine
more operations accepted a URL" is right: ten read a URL in total
(`docs/remote-input.md:22-37`), which is what the master plan says at
`:1150`. The README's documentation links are real and do lack a remote
input entry. `.claude/skills/` holds twelve directories and the README
says twelve, so the skills-mention policy is satisfied.

### An issue is wrongly closed, and this plan closed it

#1041 — `check` on a source with no bytes reports `no result received`
where qemu-img exits 63 — is **CLOSED as COMPLETED**, and should not
be. It still reproduces: the issue's own comment records it, and
`src/vmm/src/main.rs:18604` still holds the string.

It was closed at `2026-12-14T00:57:14Z`, one second after PR #1099
merged at `:13`, with no commit attached to the close event. PR #1099
is titled "Stop the plan claiming #1041 is fixed" and exists only to
delete that false claim from this plan; its body describes the edit it
makes as ``"which fixes #1041" becomes ...``, and GitHub's parser took
the quoted `fixes #1041` as a closing keyword. The pull request whose
sole purpose was to stop the plan claiming the issue was fixed closed
the issue as completed, by quoting the claim it was removing.

Reopening it is an operator action on GitHub and is gated in the back
brief. This phase's only obligation is not to describe the behaviour as
fixed.

## Decisions

**1. The threat model is a section of `docs/security.md`, not a new
page and not `docs/security-audits.md`.** It becomes a third `###`
under `## Threat model`, beside `### The KVM sandbox` and `### Parser
vulnerability containment`, so that instar's three containment
boundaries are described in one place and in the same voice. A reader
asking "what contains a hostile input?" should find all three answers
together. `security-audits.md` is the wrong home because it is a ledger
of *resolved* findings and says so explicitly at its head; a standing
threat model is not an audit result. A new page is the wrong answer
because `doc-order` would require an `order.yml` entry and the index
would gain a fourth security-ish page, when what exists is one page
with a gap in it.

**2. The section states boundaries and claims; it links for
mechanism.** This is the decision that keeps the phase from doing
damage. Every fact about *how* the confinement works is already
documented in exactly one place, and the inventory above lists them.
The new section says what the boundary guarantees, what crosses it, and
what remains possible; where a reader wants the mechanism it links to
the page that owns it. Concretely: it does not list the denied address
classes, it does not restate the rlimits or the allowlist sizes, it
does not repeat the deadline values, and it does not reproduce the
descriptor table. A threat model that restates its evidence is a second
copy that will drift from the first.

The tension is real — a document that only links is useless — so the
rule is the boundary between claim and mechanism, not a word budget.
"The fetcher cannot open a path" is a claim and belongs here. "Because
its Landlock ruleset is deny-all and its allowlist contains no
`openat`" is a mechanism and belongs in `fetch-protocol.md`, with a
link.

**3. The partition is described by what the fetcher holds, never as
"total".** Decided against the master plan's open question. The fetcher
holds four descriptors across the `exec` and receives one connected
socket afterwards, so "total" is false, and a security document that
overclaims by one word is worse than one that says less. The document
instead states the narrower and stronger thing: the fetcher's only
capability that matters is a connected socket to one pinned address,
and everything else it might want was either never granted or is
refused by a layer named here and specified elsewhere.

**4. The document carries the evidence split, in plain language.** This
is the decision most likely to be argued with, so the reasoning is
worth stating. Phase 9 produced a three-way split of the partition's
security claims — evidenced by a denial test, evidenced only by policy
state, still only asserted — and that split currently lives in a plan
file, which no reader of `docs/security.md` will ever open. A threat
model whose claims are indistinguishable in strength invites exactly
the trust it has not earned: a reader cannot tell that "a call outside
the allowlist is killed" is proved by a test that makes the call and
watches it die, while "a hostile response header cannot hurt the
privileged process" is an argument from the absence of code.

The argument against is that a security page admitting what it has not
tested reads as weaker than a competitor's page that admits nothing,
and that the distinction is a developer's concern. I think that is
backwards. The claims resting on structure rather than tests are
instar's *strongest* ones — the privileged process cannot be hurt by a
header it never parses, and no test can demonstrate an absence as well
as the design does — and saying which is which is what makes the whole
document citable. It goes in as prose, not as a table of test names,
and it names no test file: decision 2's link rule applies.

**5. The dangling pointer is repaired in the same change.**
`docs/security.md:40-41` is rewritten to point at the new section
instead of at `remote-input.md`. It is the same fact, it is wrong
today, and leaving it for a later phase means shipping a change that
makes the page internally inconsistent in a new way.

**6. `ARCHITECTURE.md` gets one table row and nothing else.** The
fetcher is already described there, and the user's documentation policy
is that `ARCHITECTURE.md` changes only when the shape of the system
changes — which happened in phase 7, not here. The master plan's
"component inventory" framing is rejected because no inventory exists.
One row in *Where the detail lives*.

**7. The README names the second boundary.** Its `## Security` section
opens "Beyond the KVM sandbox, instar tightens qemu-img's riskiest
behaviours", and then lists backing-file validation and audits. The
security story now has two containment boundaries and the README names
one. This is a clause and a link, not a paragraph.

**8. `security-audits.md` gains a standing property.** Its *Standing
Security Properties* list has KVM isolation as item 1 and no entry for
the process partition, though every audit since phase 4 has had one to
verify. Accept the `fuzz-target-counts` coupling this triggers; the
script passes and the step runs it.

**9. Findings are recorded and filed, never fixed.** The survey turned
up a wrongly-closed issue and a dangling pointer. The pointer is in
scope because it is the hook the section attaches to. The issue is not,
and the only code-adjacent thing this phase may do about it is decline
to call the behaviour fixed.

**10. The no-contradiction criterion is a step, not a promise.** Done
criterion 3 is the one that can rot quietly, so step 10c reads every
factual sentence the phase added and locates the page that owns each
fact, reporting any it cannot place or that disagrees. A criterion
checked by a reader is worth more than one asserted by the writer.

## Steps

Sequential. All three write to or read the same working tree, 10b links
to an anchor 10a creates, and 10c has to read finished text.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 10a | high | opus | none | Write `### The host/fetcher partition` as a third `###` under `## Threat model` in `docs/security.md`, after `### Parser vulnerability containment`, and add it to the Table of Contents. State: what the two processes are and which holds `/dev/kvm`; that the socket is the trust boundary; that the fetcher's only capability that matters is a connected socket to one pinned address (decision 3 — never say "total"); what it therefore cannot do; and the degradation argument, that a compromised fetcher can only lie about the image, which instar already assumes is hostile. Then a plain-language passage distinguishing claims proved by a test that performs the forbidden act and watches it fail, claims resting on read-back policy state, and claims resting on the absence of code — decision 4. The two claims documented nowhere today are the fetcher's degradation to "the attacker controls the image" and that the privileged process never parses a response header; both belong here and both are arguments, not tests. Also state what the partition does not cover: there is no whole-operation deadline and no byte or request cap, and a pin detects a change only if the server supplies a validator. **Link, do not restate** (decision 2): mechanism lives in `docs/crates/fetch-protocol.md` (Confinement, spawn ordering, descriptor table), denied address classes and URL refusals in `docs/info.md`, deadlines and user-facing limits in `docs/remote-input.md`. Do not list the denied classes, the rlimits, the allowlist sizes or the deadline numbers. Repair `docs/security.md:40-41`, which claims `remote-input.md` describes the second confined process, to point at the new section (decision 5). Constraints: `docs-line-references` forbids `file.rs:123`, `/blob/<branch>#L12` and `lines N-M` anywhere in `docs/` — name functions and tests instead; `doc-links` requires every anchor to resolve, so check the slug you link to; no plan, phase or decision references in shipped documentation. Commit subject: `Document the host and fetcher partition.` |
| 10b | medium | sonnet | none | The small edits around 10a's section, each one or two lines. Add a remote-input row to `ARCHITECTURE.md`'s *Where the detail lives* table pointing at `docs/remote-input.md` and `docs/crates/fetch-protocol.md`, and change nothing else in that file (decision 6). In the README's `## Security` section, name the second confined process as instar's other containment boundary and link the new section (decision 7); keep it to a clause. Add a *Standing Security Properties* item to `docs/security-audits.md` for the process partition, matching the voice of the KVM isolation item above it and renumbering the list (decision 8) — note this file is in `fuzz-target-counts`'s `files:` filter, so run that hook and confirm it still reports 47. Add one sentence and a link from `docs/remote-input.md` to the new section, without restating the layers. Update the `docs/index.md` description of `security.md` so it mentions the partition. Same documentation constraints as 10a. Commit subject: `Point the index and the README at the partition.` |
| 10c | high | opus | none | Read-only audit of criterion 3, changing nothing. Take every factual sentence steps 10a and 10b added — `git diff develop...HEAD -- docs/ ARCHITECTURE.md README.md` — and for each, locate the page that owns that fact and confirm the two agree. Report every sentence you cannot place, every disagreement in value or wording, and any mechanism that was restated rather than linked. Check specifically that the denied address classes, the rlimit values, the per-backend allowlist sizes, the deadline values and the descriptor table appear nowhere in the added text. Also verify every anchor the new text links to resolves, and that no added sentence describes `check` on a source with no bytes as fixed. Report findings with `file:line`; do not edit. Commit subject for any fix the management session makes from it: `Correct what the partition audit found.` |

Step 10d is the management session's: the execution notes, the *Built*
block in the master plan's phase 9 and 10 sections, and the Future work
entries for anything this phase declined.

## Risks and mitigations

**A fact gets restated and the two copies drift.** The likeliest
failure, because the honest instinct when writing a threat model is to
make it self-contained. Mitigated by decision 2 giving a bright line
between claim and mechanism, by the briefs naming the four facts most
at risk, and by step 10c reading the result against its sources. The
management session re-runs a sample of 10c's placements rather than
trusting the report.

**The document overclaims.** A security page is cited by people who
will not read the tests. Mitigated by decision 3 removing the one word
that was already wrong in the plan, and decision 4 making the evidence
split part of the text. The management session checks every claim in
the new section against phase 9's three-way list and asks of each
whether the document's wording promises more than the list grants.

**`docs-line-references` rejects the natural way to cite evidence.**
Writing "the test at `confine/tests.rs:838`" is both the clearest
citation and forbidden in `docs/`. Mitigated by the briefs stating the
constraint and the alternative — name the function — and by
`pre-commit run --all-files` before any commit. The risk is not that it
fails but that an agent works around it by dropping the citation
entirely; 10c reports claims with no attribution.

**A claim cited from phase 9's list has gone stale.** Phase 9's plan
names tests that review then changed: the fork-denial test gained an
`INSTAR_REQUIRE_UNPRIVILEGED` gate because it skipped silently on a
privileged harness. Mitigated by 10a verifying every test or behaviour
it cites against the tree rather than against the phase 9 plan, and the
management session spot-checking two.

**The phase quietly grows into the pages it links to.** `info.md` and
`fetch-protocol.md` are the real homes of most of this material and
both could be improved. Mitigated by the scope section naming them as
link targets only, and by criterion 7, which bounds the diff to the six
files named.

## Definition of done

1. `docs/security.md` contains a `###` section under `## Threat model`
   describing the partition, and `grep -c instar-fetch
   docs/security.md` is greater than 0, where it is 0 today.
2. The Table of Contents at the head of `docs/security.md` lists the
   new section, and `pre-commit run --all-files` passes `doc-links`,
   so the anchor resolves.
3. None of these appears in the text this phase adds: a denied address
   class, an rlimit value, a per-backend allowlist size, a deadline
   value in seconds, or the descriptor table. Checked by step 10c,
   which lists what it looked for and what it found.
4. `docs/security.md` no longer states that `remote-input.md`
   describes the second confined process.
5. `grep -rin 'partition is total\|total partition' docs/ README.md
   ARCHITECTURE.md --exclude-dir=plans` returns nothing. The directory is
   excluded for the same reason the `docs-line-references` hook excludes
   it: this plan has to quote the phrase it forbids in order to explain
   why it forbids it.
6. Every claim the new section makes that phase 9's list places under
   "still only asserted" or "evidenced by policy state only" is marked
   in the text as an argument or a read-back rather than a
   demonstration. Enumerated one by one in the execution notes, with
   the sentence that does the marking.
7. The shipped documentation the branch changes is only
   `docs/security.md`, `docs/security-audits.md`,
   `docs/remote-input.md`, `docs/index.md`, `ARCHITECTURE.md` and
   `README.md`: `git diff --stat develop...HEAD -- . ':!docs/plans'`
   shows no other path. `docs/plans/` is excluded because the branch's
   first commit is the previous phase's close-out, which touches that
   phase's files and not this one's.
8. `ARCHITECTURE.md`'s *Where the detail lives* table has a remote
   input row, and `git diff develop...HEAD -- ARCHITECTURE.md` shows no
   other hunk.
9. The README's `## Security` section names the second confined
   process.
10. `docs/security-audits.md`'s *Standing Security Properties* list has
    an item for the partition, and `tools/ci/check-fuzz-targets.sh`
    exits 0 still reporting 47 targets.
11. No sentence this phase adds describes `check` on a source with no
    bytes as fixed. `grep -rn 'no result received' docs/` is unchanged
    outside `docs/plans/`.
12. `git diff -U0 develop...HEAD -- docs/ README.md ARCHITECTURE.md |
    grep '^+' | grep -E '\.(rs|py|sh|toml):[0-9]+'` returns nothing, so
    no source line reference was added outside the plans directory.
13. No plan, phase, step or decision reference appears in any shipped
    document: `git diff -U0 develop...HEAD -- docs/ README.md
    ARCHITECTURE.md | grep '^+' | grep -iE 'phase [0-9]|PLAN-|decision
    [0-9]'` returns nothing outside `docs/plans/`.
14. `pre-commit run --all-files` passes.

Items 3 and 6 are the two that cannot be checked by a grep alone and
are reported with their evidence rather than ticked.

## Execution notes

### The back brief, 2026-12-17 AEDT (+1100)

Three gates were put to the operator before any step ran, and all three
were answered in one round.

**The section's shape.** The plan left this open deliberately, because
an outline is cheap to propose and a written section is expensive to
restructure. Decided: prose paragraphs matching the voice and density
of `### The KVM sandbox` and `### Parser vulnerability containment`
beside it, with no `####` sub-headings, even though the section carries
seven distinct claims and is longer than either neighbour. The
alternative considered and rejected was a sub-heading per claim, which
scans better and links more precisely but would have made this the only
structurally different section in the file. A third option, splitting
the tested-versus-argued passage out into `docs/security-audits.md`
beside the standing properties, was rejected for the reason decision 4
gives: the evidence split is what makes the claims citable, and moving
it to the audit ledger puts it where fewer readers look.

**The README.** Confirmed that `## Security` should name the confined
fetcher as instar's other containment boundary, as a clause in the
existing paragraph with a link, rather than being left describing one
boundary where there are now two.

**#1041.** The plan gated reopening it, because the issue is closed and
should not be and reopening is an action on GitHub rather than in the
tree. Done on 2026-12-17, with a comment recording that the pull
request which closed it existed only to delete this plan's claim that
it was fixed, and closed it by quoting the wording it was removing. The
behaviour still reproduces, so no document this phase writes may
describe it as fixed.

### Step 10a, 2026-12-17 AEDT (+1100)

Written by an opus sub-agent at high effort. One file, `docs/security.md`,
gained the section and lost the dangling sentence.

**What the step proved wrong in this plan.** The plan's seventh claim said a
pin detects a change only when the server supplies a validator. That
understates what the code does: a source offering neither a strong entity
tag nor a modification date is refused outright at open, reported as not
pinnable, so there is no unpinned read to worry about. The residual gap is
narrower and more interesting -- a source pinned by its modification date
can be rewritten inside that date's one-second resolution without anything
noticing -- and the section states that instead, linking to the known
limitation that already documents it. Verified at the refusal site in the
fetcher's remote module and the message the client renders for it.

**Two corrections the management session made.** The section said a fork is
"refused once the process limit is zero", which states an rlimit value and so
breaks this phase's own rule that mechanism lives on the mechanism page; it
now says the fork is refused by the process limit the fetcher sets on itself,
which is the claim without the number. And one sentence read "degrades to the
attacker controls the image", which needed rewriting rather than rewrapping.
Four paragraphs were reflowed after those edits.

**One criterion was wrong and is corrected at source.** Criterion 5 grepped
`docs/` for the word this phase refuses to use, which this plan necessarily
quotes in order to explain why it refuses it, so the criterion failed on its
own plan file. It now excludes the plans directory, for the same reason the
`docs-line-references` hook does.

**An extra, kept deliberately.** The brief asked for the new section to be
listed in the table of contents. The sub-agent added nested entries for all
three subsections of the threat model, not just the new one, which makes that
the only one of the file's ten top-level sections whose children are listed.
It is kept: the threat model is the analytical part of a page whose remaining
sections are a catalogue of individual vulnerabilities, and a reader scanning
the contents for whether a network input is contained should not have to open
the section to find out. Whether the rest of the file follows is a question
this phase does not answer.

**Not claimed.** The descriptor read-back test covers a file-backed fetcher
only; nothing reads a remote fetcher's descriptor set. The section says a
live fetcher without claiming the remote case.


### Step 10b, 2026-12-17 AEDT (+1100)

Written by a sonnet sub-agent at medium effort. Five files, each gaining a
line or two, all of them pointing at the section step 10a wrote.

The standing-property list in `docs/security-audits.md` was renumbered from
eight items to nine. Checked afterwards that nothing anywhere cites a
standing property by number, and that the list runs 1 to 9 without a gap.

**One correction the management session made.** The README clause arrived as
a parenthetical nested inside a sentence that already ends in a
parenthetical, which read badly. It is now a plain "beyond the KVM sandbox,
and the confined fetcher process that keeps network and TLS code out of the
process holding `/dev/kvm`" clause, which is what the operator asked for.

### Step 10c, 2026-12-17 AEDT (+1100)

A read-only audit by an opus sub-agent at high effort, which changed nothing
and reported. It took every factual sentence the two step commits added and
looked for the page that owns each fact. It is the step that earned its
place: six claims were wrong or overreaching and are corrected in a commit
of their own.

**The audit caught an error the management session had introduced.** Step
10a wrote that a fork is "refused once the process limit is zero", which
states an rlimit value and so breaks this phase's own rule about where
mechanism lives. The management session rewrote it as "the process limit the
fetcher sets on itself" -- and that is false. The privileged side sets the
limit between the fork and the exec, because it is enforced at fork rather
than at exec and so has to be in place before the fetcher starts. Rewriting
a claim to drop a number changed the claim, which is the general lesson
worth keeping: a rewrite made for a style rule still needs checking against
the code.

**What else it found.** The allowlist was described as the calls a backend
was measured making, where each policy is that list plus a margin of calls
never seen. "The one message it does parse from the fetcher" was wrong,
since the privileged side parses a reply to every request it sends. The
degradation argument claimed the fetcher "can do nothing but return bytes"
three paragraphs after saying it holds standard error, which under
`--verbose` is the user's terminal; both the escape-sequence write and the
chosen exit status are now named. The kernel-support caveat was applied to
every refusal including the one a resource limit enforces. And "cannot read
the user's files" needed the `file://` exception, where the fetcher is
handed the input it was told to read.

**A gap the audit surfaced that was not in the plan.** Only three resource
limits are set on the fetcher, and neither address space nor processor time
is among them, so a compromised fetcher can consume both without bound. The
section now says so beside the absent whole-operation deadline. It is a real
gap rather than a documentation defect, so it is recorded in the master
plan's Future work rather than fixed here.

**One claim kept although it has no owning page.** That the privileged
binary gains no HTTP, TLS or async-runtime dependency is stated nowhere else
under `docs/`. It is true of the manifest today and is exactly the kind of
structural claim this section exists to record, so it stays.

**A criterion this phase disproved.** Criterion 7 enumerated the files the
branch may touch and named only this phase's, forgetting that the branch's
first commit is the previous phase's close-out, which necessarily touches
four more plan files. It now counts the shipped documentation and says why
`docs/plans/` is excluded.

## Back brief

Before executing any step, back brief the operator on your
understanding of this plan and how the work you intend to do aligns
with it.

Three gates need the operator's answer before step 10a writes prose.

1. **The section's shape.** 10a is cheap to outline and expensive to
   rewrite, so propose the headings and one line on what goes in each
   before writing the prose, and get them agreed.
2. **#1041 is wrongly closed and reopening it is a GitHub action.** The
   issue was closed by PR #1099's body quoting a closing keyword it was
   deleting. Reopening it, and leaving a comment saying why it closed,
   is outside what this phase may do unasked.
3. **The README change is the most user-visible edit here.** Confirm
   that naming the second confined process in `## Security` is wanted,
   rather than leaving the README describing one boundary and the docs
   describing two.
