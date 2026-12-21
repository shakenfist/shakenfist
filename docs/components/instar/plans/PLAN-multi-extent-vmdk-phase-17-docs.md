# Multi-extent VMDK phase 17: documentation

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (VMM structure, guest operation layout,
shared crate conventions, call table ABI, format parsing, test
infrastructure), and ground your answers in what the code actually does
today. Do not speculate about the codebase when you could read it
instead. Where a question touches on external concepts (QCOW2, VMDK,
VHD/VHDX, LUKS, KVM, virtio, disk image formats), research as needed to
give a confident answer. Flag any uncertainty explicitly rather than
guessing.

## Planning effort

Medium. The master plan calls phase 17 mechanical, and the survey shows
it is more mechanical than the intent describes, because phases 3 to 16
each documented their own work as they landed. What is left is a sweep
of statements that later phases falsified, a handful of cross-references
and one prose rewrite. The one judgement call, where the `ddb.*`
documentation lives, is settled under decision 3 below.

## Scope

In:

- Correct every statement in `docs/` that a later phase of this plan
  made false. The survey found nine, listed below with their lines.
- Finish documenting the `ddb.*` inconsistency from open question 3.
  The section exists; it misdescribes convert, and three pages that
  should point at it do not.
- Link the open issues behind limitations the docs already describe in
  prose: #1119, #1115 and #1125.
- Rewrite `ARCHITECTURE.md`'s output-extent paragraph, which grew by
  accretion across phases 6, 8, 10 and 11, and remove its pointer into
  `docs/plans/`.
- Correct the master plan's phase 17 intent and the end of open
  question 3, the `index.md` row, and the body of issue #964, each of
  which describes this phase's work wrongly.

Out:

- A `CHANGELOG.md` entry. The repository keeps none and a pre-commit
  hook refuses one (decision 1).
- New documentation of the device model. Phase 6 wrote it (decision 2).
- `docs/create.md`, `docs/measure.md`, `docs/resize.md` and
  `docs/check.md`, beyond the single issue link in `check.md`. The
  intent names all four; the survey found each already complete and
  correct.
- `docs/dd.md`. `dd` has no subformat option (`DdArgs`,
  `src/vmm/src/main.rs:9963`) and writes monolithicSparse only, which
  the page already says at `:141`.
- Issue #948, narrowing the host-side extent header reads. It is a code
  change and stays filed. `ARCHITECTURE.md`'s list of host reads
  (`:52-59`) is accurate: it does not claim the reads are `info`-only.
- The five Future work items phase 16 recorded without issue numbers.
  They are recorded in that phase's plan, which is the record
  `retire-plans` files from. Filing them is not documentation work.

## What the survey found

Two read-only sub-agents ran: one checked phase 16's completion and one
checked this section of the master plan against the tree. The management
session re-read every claim this plan relies on, and one of the survey's
claims did not hold (the last bullet below).

**Phase 16 is complete.** 81f2c81f is a first-parent merge on `develop`
(#1133). Its definition-of-done items 1, 2, 4, 5, 6, 9 and 13 were
spot-checked against the tree and hold:
`tools/ci/check-fuzz-targets.sh` reports 49 targets, and
`scripts/differential-fuzz.py:69-72` imports `helpers.vmdk_structure`.
Its worktree was clean and an ancestor of `develop`, and has been
removed. Its deferred work is in its own plan's Future work; only
#1134 has an issue.

**The intent is wrong on three counts.** The master plan's phase 17
section (`PLAN-multi-extent-vmdk.md:1207-1212`) was written before
phase 3 ran:

1. *"the CHANGELOG"*: false. There is no `CHANGELOG.md`, and
   `.pre-commit-config.yaml:358-369` refuses one. AGENTS.md says the
   same. Phase 4's plan already noticed this.
2. *"`ARCHITECTURE.md` ... because rotation changes the shape of the
   device model"*: the premise is false and the conclusion was already
   met. Rotation was abandoned on 2026-12-02 in favour of concatenating
   extent files behind one device, and phase 6 wrote that into
   `ARCHITECTURE.md:148-177`. What the file needs now is a tidy, not
   new content.
3. *"Documents the `ddb.*` inconsistency ... explicitly"*: largely done.
   `docs/create.md:777-795` ("VMDK descriptors omit qemu's DDB lines")
   has been the section since the docs restructure moved it there
   (204dff35). That section is wrong about convert, and some pages that
   should point at it do not; see below.

The other pages the intent names all exist at the paths given:
`docs/create.md`, `convert.md`, `measure.md`, `resize.md`, `check.md`,
`format-internals.md` and `docs/vmdk/vmdk-format.md`.

**Statements a later phase falsified.** Each was re-read by the
management session:

| Where | Says | True today |
|---|---|---|
| `docs/format-internals.md:79` and `:86` | `(input, \`create\` output)` | convert writes both subformats too |
| `docs/format-internals.md:84` and `:91-92` | "`convert` refuses the subformat" | `docs/convert.md:135-167` documents both being written |
| `docs/format-coverage.md:175-176` | "`measure` refuses both" | measure predicts both as an output target (`docs/measure.md:105-108`) and refuses a descriptor only as a *source*; `format-coverage.md:371-372` says so |
| `docs/convert.md:143-144` | "`measure` still refuses both." | as above |
| `docs/vmdk/vmdk-extents.md:411-413` | "`measure` refuses both subformats. The remaining operations are tracked by PLAN-multi-extent-vmdk.md" | as above. The plan pointer is in a user doc, which AGENTS.md rules out ("Documentation describes what the software does today") |
| `docs/vmdk/vmdk-format.md:259-262` | "`create -o subformat=twoGbMaxExtentSparse` is the only operation that asks for a multi-extent output; `convert` ... do[es] not" | `convert` publishes the output extent table for both split subformats (`ARCHITECTURE.md:158-163`; `vmdk-extents.md:401-406`) |
| `docs/vmdk/vmdk-format.md:403` | "`create -o subformat=twoGbMaxExtentSparse` is its one caller" | `src/vmm/src/vmdk_convert.rs:27-28` imports `open_vmdk_split_extents` from `vmdk_create`, so convert is a second caller |
| `docs/output-formats.md:327-328` | "(of which `instar create` can write `twoGbMaxExtentFlat`)" | `create` and `convert` both write both subformats |
| `docs/format-coverage.md:372` | refused extent shapes are "the other three shapes `docs/quirks.md` lists" | no quirks page mentions them. The list moved to `docs/convert.md:538` ("VMDK extents instar refuses and qemu-img reads") in 204dff35 and this pointer was not updated |

**The `ddb.*` section misdescribes convert.**
`docs/create.md:784-788` says the split subformats are "the exceptions,
and the only ones: `create -f vmdk -o subformat=twoGbMaxExtentFlat` and
`-o subformat=twoGbMaxExtentSparse`". But convert's split descriptor
comes from `vmdk_split_descriptor_for_finished_extents`
(`src/vmm/src/vmdk_convert.rs:28`, `:383`), which is the same builder,
so convert writes the `ddb.*` block too. `docs/convert.md`,
`docs/format-coverage.md` and `docs/format-internals.md` have no `ddb`
text at all.

**Issue #964's body points at the wrong page.** At its lines 12 and 27
it says the inconsistency "is documented in `docs/quirks.md`", which
stopped being true at 204dff35.

**Limitations described without their issue.**
- `docs/check.md:194-198` describes #1119 (which extent holds the
  errors) with no link.
- `docs/format-coverage.md:372` describes #1115 ("`info` still
  describes a descriptor whose sparse extent is damaged") with no link.
- `docs/measure.md:268` quotes the "not yet supported" refusal that
  #1125 is about, with no link.

**`ARCHITECTURE.md`.** Lines 148-177 are accurate but read as accreted.
"The ABI is defined — ... —" is a sentence assembled across several
phases, and lines 173-174 link `docs/plans/PLAN-multi-extent-vmdk.md`,
which `retire-plans` will delete.

**Already correct, and left alone:** `docs/create.md` (except the
convert sentence above), `docs/measure.md`, `docs/resize.md:646-661`,
`docs/map.md:366-371`, `docs/chain-config.md`, `docs/info.md:478-500`
and `docs/dd.md`. The 64-extent / 128 GiB bound is stated consistently
on every page that states it. No "15 extents" or "30 GiB" claim
survives outside `docs/plans/`.

**What the survey got wrong:** it reported that
`docs/guest-architecture.md`'s memory map omits the output config page.
The page is there, at `:898` (`0x000F_4000 4 KiB Output config`).

The planning commit corrects the false claims at their source: the
master plan's phase 17 intent, the end of its open question 3, and the
`index.md` row. Execution does not need to redo that. Issue #964's body
is corrected in step 17b.

## Decisions

1. **No CHANGELOG.** The intent asks for one and the repository refuses
   it. Release notes are written on the GitHub release, so the commit
   messages of this phase are what the release author reads.

2. **`ARCHITECTURE.md` is tidied, not extended.** The device-model
   change the intent wanted recorded is already recorded. The paragraph
   is rewritten for reading order, keeping every fact it states today,
   and its link into `docs/plans/` is replaced with a link to the
   `docs/` page that owns each detail. It must not get longer: that file
   is a summary and an index.

3. **The `ddb.*` section stays in `docs/create.md`, and #964's body is
   corrected to match.** Phase 4's plan and #964's body both expect
   `docs/quirks.md`. Moving it there is the choice a reviewer is most
   likely to argue for, and it is declined for two reasons.
   - The quirk pages classify qemu behaviours that instar mimics or
     refuses under `--ignore-quirks` and `--unsafe-quirks`
     (`docs/quirks.md:5-47`). The missing `ddb.*` lines are instar's own
     output divergence, and no flag controls them.
   - Since the 204dff35 restructure, the convention is that an output
     divergence lives on the page of the command that produces it.
     `docs/convert.md:504-592` holds three split-VMDK divergences in
     exactly that form.

   So the fix is to correct the section's convert sentence, point at it
   from `convert.md`, `format-coverage.md` and `format-internals.md`,
   and make #964 say where the section is. When #964 lands, the section
   is deleted from one page instead of being kept in step across two.

4. **Link issues only where the prose already describes the
   limitation.** This phase adds no new limitation text. The three links
   go on the existing sentences, so a reader can follow the issue to
   find out whether it is still open.

5. **Plan pointers leave user docs.** Both the `vmdk-extents.md` pointer
   and the `ARCHITECTURE.md` pointer go. Neither is a provenance
   citation: each points at the plan for "the remaining operations" or
   "the plan", which reads as if work were outstanding. None is.

6. **Verification is a script, not a promise.** The definition of done
   below is a list of greps whose expected output is stated. The
   management session runs them itself.

## Steps

The steps are sequential, in one worktree, because every step runs
`pre-commit run --all-files` and 17b edits pages that 17a also touches.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 17a | medium | sonnet | none | Correct statements in `docs/` that the multi-extent VMDK work made false. Every location and the true state are in the table under "What the survey found" in `docs/plans/PLAN-multi-extent-vmdk-phase-17-docs.md`. Read that table first, then make each edit. (1) `docs/format-internals.md:79-92`: both twoGbMaxExtent entries become "(input, `create` and `convert` output)", and "`convert` refuses the subformat" becomes a short statement that convert writes it, with a link to `convert.md#split-vmdk-output`. Add the 64-extent / 128 GiB bound once, in the same words `docs/convert.md:146-149` uses. (2) `docs/format-coverage.md:175-176`: replace "`measure` refuses both" with "`measure` predicts both as an output target", and keep the `-c` clause. (3) `docs/convert.md:143-144`: delete "`measure` still refuses both." The paragraph is about convert's output. (4) `docs/vmdk/vmdk-extents.md:411-413`: replace the measure clause the same way, and delete the sentence linking `PLAN-multi-extent-vmdk.md`. The paragraph already covers create and convert. (5) `docs/vmdk/vmdk-format.md:259-262`: name both `create -o subformat=twoGbMaxExtentSparse` and `convert -O vmdk` with either split subformat as the operations that publish an output extent table. Convert's flat path publishes the table against a Raw target (`ARCHITECTURE.md:161-163`). Keep the existing fact that `create`'s flat subformat writes with no guest and no table. (6) `docs/vmdk/vmdk-format.md:403`: "its one caller" becomes both callers: `src/vmm/src/vmdk_create.rs` and `src/vmm/src/vmdk_convert.rs`, which imports `open_vmdk_split_extents` at `:27-28`. Check whether the rest of that paragraph (to about `:410`) names only the create test module, and if so add `tests/test_convert_split_*.py` (ls the files first). (7) `docs/output-formats.md:327-328`: drop the parenthesis, or say both subformats are written by `create` and `convert`. (8) `docs/format-coverage.md:372`: "the other three shapes `docs/quirks.md` lists" becomes a link to `convert.md#vmdk-extents-instar-refuses-and-qemu-img-reads`. Count the shapes in that section first, and only keep "three" if it is still right. Rules: change nothing else on those pages; do not cite a plan, phase or step number in any added line; wrap prose as the surrounding text does. Before committing, run `tools/mermaid-lint.sh` only if you touched a mermaid fence (you should not), then `pre-commit run --all-files`. Commit subject: `Correct split VMDK claims later work overtook.` |
| 17b | medium | sonnet | none | Finish documenting the `ddb.*` divergence and link three issues. (1) `docs/create.md:784-788`: the sentence says the split subformats' descriptors are written by `create` only. Convert writes them through the same builder (`src/vmm/src/vmdk_convert.rs:28` and `:383` call `vmdk_split_descriptor_for_finished_extents` from `vmdk_create.rs`), so name `convert -O vmdk --subformat twoGbMaxExtentFlat` / `twoGbMaxExtentSparse` as well. Keep the section's heading unchanged, because its anchor is linked from `create.md:200`. (2) Add a one-sentence pointer to that section (`create.md#vmdk-descriptors-omit-qemus-ddb-lines`; verify the anchor against the heading) in three places. In `docs/convert.md`'s "Split VMDK output" list (`:135-167`): the split descriptor carries the `ddb.*` block that convert's monolithicFlat descriptor omits. In `docs/format-coverage.md`'s vmdk summary paragraph (`:170-180`). In `docs/format-internals.md`'s monolithicFlat or twoGbMaxExtent entries (`:72-95`). (3) Issue links, each on the sentence that already describes the limitation, in the form `[#N](https://github.com/shakenfist/instar/issues/N)` used at `docs/check.md:193`: #1119 at `docs/check.md:194-198`; #1115 on "`info` still describes a descriptor whose sparse extent is damaged" in `docs/format-coverage.md:372`; #1125 beside the quoted "not yet supported" refusal at `docs/measure.md:268`. Add no new limitation text. Do **not** edit the GitHub issue; the management session does that. Run `pre-commit run --all-files`. Commit subject: `Point every split VMDK page at the DDB divergence.` |
| 17c | medium | opus | none | Rewrite `ARCHITECTURE.md:148-177`, the paragraph that begins "Writing an output as a set of extent files concatenated behind a single device". It grew across several changes and reads that way: the "The ABI is defined — ... —" sentence and the line breaks at `:149-151` and `:163` show it. Keep every fact it states today: the `OutputConfig` page at `OUTPUT_CONFIG_ADDR`; each extent's reserved run; the host lays out runs, writes the page and routes a write to the one extent containing it, refusing rather than dividing a write that spans two; the guest resolves and gates a position with `OutputConfig::locate_virtual` and `verify_output_config` in `src/shared`; the callers (create and convert for twoGbMaxExtentSparse, convert's flat path against a Raw target with the table published, create's flat subformats on the host with no guest and no table); descriptor-last ordering, so each operation keeps its own cleanup (create removes what it made, convert keeps a partial output for qemu-img parity) and neither leaves a descriptor pointing at a half-written set. Replace the link to `docs/plans/PLAN-multi-extent-vmdk.md` at `:173-174` with nothing, or with the `docs/` page that owns the detail (`docs/vmdk/vmdk-format.md` for the write side, `docs/vmdk/vmdk-extents.md` for the read side, both already linked). The result must be no longer than the current paragraph in lines (`wc -l` before and after): this file is a summary loaded by every reader, and detail belongs in `docs/`. Order it as: what the mechanism is, who uses it, what failure leaves behind. Change nothing else in the file. Run `pre-commit run --all-files`. Commit subject: `Tidy the output extent paragraph.` |
| 17d | low | n/a | n/a | Management session, not a sub-agent. Edit issue #964's body with `gh issue edit 964 --body-file`. Replace both references to `docs/quirks.md` (its lines 12 and 27) with `docs/create.md`'s "VMDK descriptors omit qemu's DDB lines" section, and change nothing else in the body. Fetch the body first with `gh issue view 964 --json body -q .body` and diff it before sending. Then run the definition-of-done script below and record its output in Execution notes. Commit the execution notes. Subject: `Record multi-extent VMDK phase 17 results.` |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| An edit fixes one stale sentence and leaves a sibling saying the same thing elsewhere. | The definition-of-done greps are page-wide rather than per line, and the management session runs them after 17b and again after 17c. |
| The `ARCHITECTURE.md` rewrite drops a fact while tidying. | 17c's brief lists every fact to keep. The management session diffs the paragraph and checks each fact off before committing. Item 6 below checks the line count. |
| Changing a heading breaks an anchor that another page links. | The briefs forbid heading changes. Item 8 below greps for every anchor the steps add. |
| Editing #964 changes a public record. | It is this project's own issue, and only a pointer changes. The back brief puts the edit to Mikal before 17d runs. |
| An added line cites a plan or phase number, which AGENTS.md rules out. | Item 9 below. |

## Definition of done

Run from the worktree root. Each item states its expected output.

1. `grep -n "convert\` refuses the subformat" docs/format-internals.md`
   prints nothing.
2. `grep -rn 'measure\` \(still \)\?refuses both' docs --include=*.md |
   grep -v docs/plans/` prints nothing.
3. `grep -n 'only operation that\|is its one caller'
   docs/vmdk/vmdk-format.md` prints nothing.
4. `grep -rn 'PLAN-multi-extent-vmdk' docs ARCHITECTURE.md
   --include=*.md | grep -v '^docs/plans/'` prints nothing.
5. `grep -n "docs/quirks.md\` lists" docs/format-coverage.md` prints
   nothing.
6. The paragraph `ARCHITECTURE.md` begins at "Writing an output as a
   set of extent files" is no longer in lines than the 30 it is at
   db22b918, and every fact 17c's brief lists is present.
7. `grep -c 'vmdk-descriptors-omit-qemus-ddb-lines' docs/convert.md
   docs/format-coverage.md docs/format-internals.md` reports at least 1
   for each file, and `sed -n 777,800p docs/create.md | grep -c
   'convert -O vmdk'` is at least 1.
8. Every anchor added by 17a and 17b resolves: for each
   `](<page>#<anchor>)` in `git diff develop -- docs`, the target page
   has a heading that slugifies to `<anchor>`. The management session
   checks these by hand; there are about six.
9. `git diff develop -- docs ARCHITECTURE.md | grep '^+' | grep -v
   '^+++' | grep -i 'phase [0-9]\|step [0-9]\+[a-z]\|decision [0-9]'`
   prints nothing outside `docs/plans/`.
10. `grep -c 'issues/1119' docs/check.md`,
    `grep -c 'issues/1115' docs/format-coverage.md` and
    `grep -c 'issues/1125' docs/measure.md` are each at least 1.
11. `gh issue view 964 --json body -q .body | grep -c quirks.md` is 0.
12. `pre-commit run --all-files` exits 0 with no `Failed` line.
13. No `CHANGELOG.md` exists.

## Execution notes

Executed 2026-12-21 (AEDT), in step-table order, with each step's work
reviewed and committed by the management session.

The back brief was answered before any step ran. The `ddb.*` section
stays in `docs/create.md` (decision 3 as proposed). Issue #964's body
may be edited, pointers only. This session may push the branch and open
the pull request once the definition of done passes.

Each step's review changed something small, recorded in that step's
commit message.
- **17a:** its 64-extent bound was a stand-alone list item in
  `format-internals.md` that read as a fourth subformat, so it was
  folded into the twoGbMaxExtentSparse entry, and the two entries'
  ragged wrapping was evened out. Its `vmdk-format.md` caller sentence
  ("calls it from") had no clear antecedent and was reworded. 17a also
  named the two convert split test modules beside the create one, which
  its brief allowed. It checked that "the other three shapes" is still
  right: the `convert.md` section lists five, and the sentence already
  names two.
- **17b:** left two over-long lines in `create.md` and `measure.md`,
  which were rewrapped. It also added a second stand-alone list item to
  `format-internals.md`, folded the same way. It checked `map.md` for
  the quoted "not yet supported" refusal and found the page describes
  it without quoting it, so #1125 is linked from `measure.md` only.
- **17c:** found nothing inaccurate in the old paragraph, having checked
  each fact against `src/shared`, `vmdk_create.rs` and
  `vmdk_convert.rs`. Its opening of the second paragraph, "The split
  VMDK subformats are its callers", counted `create`'s flat subformat
  among the table's users, which it is not, and was reworded.

Step 17d edited #964's body: both `docs/quirks.md` pointers now name
`docs/create.md`, and nothing else changed. One consequence for #964
itself, recorded here rather than added to the issue: `convert.md`,
`format-coverage.md` and `format-internals.md` now each carry a sentence
saying only the split descriptors carry `ddb.*`. Those sentences go
stale when the retrofit lands, along with the `create.md` section the
issue body names.

Local `pre-commit` needs shellcheck on PATH, and this host has none.
Every run used `shellcheck-py==0.11.0.1` from a scratch venv. 0.12.0
adds SC2337, which flags `functional-tests.yml` and
`test-drift-fix.yml`, files this branch does not touch; CI's older
shellcheck does not.

Definition of done, run by the management session on 4dbfac59. All 13
pass:

| Item | Result |
|---|---|
| 1-5 | Each grep prints nothing |
| 6 | The output-extent paragraphs are 29 lines, against 30 at db22b918; the fact checklist was ticked by the step agent and re-read in review |
| 7 | One pointer in each of the three pages; the `create.md` section names `convert -O vmdk` |
| 8 | Five anchors in added lines, each resolving to a heading: `check.md#vmdk-validation`, `convert.md#split-vmdk-output`, `convert.md#vmdk-extents-instar-refuses-and-qemu-img-reads`, `create.md#vmdk-descriptors-omit-qemus-ddb-lines`, `vmdk/vmdk-extents.md#instar-support` |
| 9 | Prints nothing |
| 10 | 1, 1, 1 |
| 11 | 0 |
| 12 | `pre-commit run --all-files` exits 0 |
| 13 | No `CHANGELOG.md` |

## Back brief

Before executing any step of this plan, back brief the operator on the
understanding of it. These points need an answer first:

1. **Where the `ddb.*` section lives (decision 3).** Keep it in
   `docs/create.md` and correct #964's body, or move it to a quirks page
   as #964 and phase 4's plan expect?
2. **Editing issue #964 (step 17d).** The body is changed to point at
   the right page and nothing else. Agree?
3. **Whether this session may push and open the pull request** once the
   steps are done and verified.
