# HTTP input phase 7: operation scope and the refusal policy

## Status: In progress

## Planning effort

High. The master plan's section for this phase is four lines
(`PLAN-http-input.md:939-943`) and it describes the *enforcement* of a
policy, as though the policy were already written and only needed
extending. The survey found there is no policy: outside `info`, nothing
in the tree knows that a URL is a URL. The classification the phase
needs does not exist, and it cannot be a single predicate per operation
because two of the seventeen subcommands straddle the read/write line by
mode and one takes two inputs. On top of that the phase cannot reach two
of its operations until a recorded obstacle is cleared. That is design
work, not a rollout of a decided shape.

## Scope

**In scope.**

* A single classification, exhaustive over the `Commands` enum, that
  gives every image-bearing argument of every subcommand one verdict:
  a URL is accepted here, or it is refused here with a stated reason.
* A gate that consults it immediately after argument parsing, before any
  file is opened, any VM is started and any fetcher is spawned.
* Wiring the URL input path into the operations whose verdict is accept
  and which do not yet have it: `copy`, `convert`, `dd`, `measure`,
  `map`, `bench`, `snapshot list`, `check` and `compare`.
* Refusal by name, with a reason, for every in-place mutation
  (`resize`, `rebase`, `commit`, `amend`, `bitmap`, and `snapshot`'s
  mutating modes), for `check --repair`, and for **every output
  argument**.
* Refusal by name for an image-supplied backing reference that carries a
  scheme, enforced in the chain code and tested, rather than resting on
  the accident that the chain code has no URL handling.
* Clearing the obstacle the master plan records at
  `PLAN-http-input.md:1652-1656`: `run_check`, `run_compare` and
  `compare_images` call `std::process::exit`, which runs no `Drop`, so
  the fetcher would never be reaped.
* Correcting, at source, the stale and over-stated claims the survey
  found in the master plan and in this plan's own lineage.

**Out of scope.**

* **Fetcher reuse across chain discovery's per-level launches**, which
  the master plan's phase 7 sentence also asked for. Split out on
  2026-12-10 into **phase 11**; see decision 11.
* Remote output, authentication and remote backing chains. All three are
  answered "never" or "not this plan" by open question 9
  (`PLAN-http-input.md:446-453`) and the Future work entries at
  `:1394-1398`. This phase refuses them by name; it does not implement
  them.
* Progress reporting, deadlines, caps, `--spool`, resumption and the
  wording of mid-transfer failures. Phase 8 owns failure semantics, and
  this phase should not improve an error path it merely newly reaches.
* `docs/remote-input.md` and the `docs/security.md` partition section,
  which are phase 10's. This phase documents the scope rule where a user
  looks for it now (`docs/info.md`, `docs/crates/fetch-protocol.md`) and
  leaves the threat model alone.
* The fault-injection rig. Phase 9's.
* #1071 (per-cluster re-reads), #1070 (the guest's busy poll), #1072 (no
  per-read deadline), #948 (VMDK extent header reads on every
  operation), #1045 (block-device inputs measured as empty outside
  `info`, `map` and `measure`). Each is reachable from this phase's new
  code paths and none is caused by it. #948 and #1045 in particular will
  become *more* visible once six more operations accept a URL, which is
  worth knowing while reviewing and is not a reason to widen the phase.

## What the survey found

The survey ran against `develop` at `4e579ebd`. It read code and docs
and ran nothing. Of its twelve items, four were wrong in the plan's
favour, three were wrong against it, and one claim the plan has carried
since phase 3 is simply false. The load-bearing references below were
re-checked by hand in the planning session rather than taken on the
survey's word.

### The headline: there is no refusal today, and three plan files say there is

`fetch::classify_input` (`src/vmm/src/fetch/mod.rs:223`) is the only
thing in the tree that recognises a URL, and its only non-test caller is
`main.rs:14624`, inside `run_info`. Every other operation passes its
argument through as a path. `instar convert https://h/x.qcow2 out`
reaches `File::open` with the relative path `https:/h/x.qcow2` and the
user is told `No such file or directory (os error 2)`.

`RemoteTarget::unsupported_here` (`src/vmm/src/fetch/url.rs:143`) renders
the sentence a refusal would use, and **has no non-test caller at all**.
It is reachable only through `InputSource::local_path()`
(`fetch/mod.rs:118-123`), whose only caller is `main.rs:14642`, behind
`info --chain`'s own `matches!` check at `main.rs:14637` — which has
already refused the URL by then.

So the mechanism was built and never connected, and the plan lineage
records it as done:
`PLAN-http-input-phase-03-backing.md:222-226` says its decision 9 "makes
every unwired operation say what is actually wrong". It does not; that
decision covers `info` alone. There is no test anywhere asserting a
refusal sentence for a non-`info` operation.

### "Eighteen `Kvm::new()` sites" is wrong, and has been since phase 1

`grep -c "Kvm::new()" src/vmm/src/main.rs` is **17**, and was 17 at every
one of this plan's six merge commits. The eighteenth match in a
tree-wide grep is a comment, `src/vmm/src/kvm_stats.rs:120`. The figure
appears as "eighteen" at `PLAN-http-input.md:672` and as "the other
seventeen" at `:881` (which should be sixteen others), and also at
`PLAN-http-input-phase-03-backing.md:228`,
`PLAN-http-input-phase-05-http.md:62` and
`PLAN-http-input-phase-06-prefetch.md:360`. Corrected in the master plan
by this phase; see decision 10 for why the three landed phase plans are
left alone.

### The sites are not the unit of work

More useful than the count: there is **one** dispatch,
`main.rs:10404-10420`, with one arm per subcommand, and each `run_*`
takes its own argument struct whose image argument is called `input` or
`filename` depending on the operation. A gate placed at the dispatch
covers all seventeen in one place; seventeen edits to seventeen
input-opening preambles is the shape this phase is trying not to take.

### There is no read-only/write classification in the tree

No enum, trait, flag or table distinguishes a reading operation from a
writing one. `enum Commands` (`main.rs:7083-7118`) is the only inventory
of operations, and `ChainUse` (`main.rs:4451`) classifies chain *uses*,
not operations. The classification is therefore something this phase
invents, which is why it is a decision and not a detail.

Two subcommands straddle the line by **mode**, not by name:

* `check` has a repair mode, and repair writes to the image it checked.
* `snapshot` splits across two functions already — `run_snapshot_list`
  (`main.rs:21395`) reads, `run_snapshot_mutating_guest`
  (`main.rs:21881`) writes.

And `compare` takes **two** inputs, so a verdict per operation is not
expressive enough; it has to be per argument.

### An output URL is a latent write, not just a bad error

There is no output-side parse site at all. `convert`'s `output: String`
(`main.rs:7777`) goes straight to `BackingStore::open(path, false, ...)`,
which at `src/vmm/src/backing.rs:114-128` does
`OpenOptions::new().read(true).write(true).create(true).truncate(true)`.
`https://h/out.img` is the relative path `https:/h/out.img`, so it fails
`ENOENT` **unless a directory `./https:/h/` exists**, in which case
instar creates and truncates a file inside it. Low severity, since it
needs that directory to exist, but it is a write to a path the user did
not name, and it is the reason the output refusal belongs at the parse
site rather than at the open.

### The backing half is nearly free, and the plan over-estimated it

Image-supplied backing references cannot reach the fetcher today.
`validate_backing_path` (`src/vmm/src/chain.rs:933`) and its helpers are
path-only and allowlist-based, with no scheme handling anywhere in
`chain.rs`; a reference like `https://x/y` is joined onto the image's
directory as a relative path by `lexical_backing_candidate`
(`chain.rs:550`) and ends in not-found or an allowlist refusal. The VHD
parent locator is returned verbatim and never opened, which
`src/crates/vhd/src/lib.rs:3550-3556` and `:3815` already assert against
`http://attacker.example/probe`. Neither `PLAN-611-backing-path-oracle`
nor `PLAN-differencing` shipped a guard this phase would duplicate.

So the work here is to make the refusal *explicit and tested* rather
than emergent. One live exposure does exist: `info` on a remote image
whose backing name is relative prints a fabricated
`full-backing-filename`, because `print_info_result` (`main.rs:3282`)
falls back to the URL string when `canonicalize` fails and then
`main.rs:4099-4107` joins the backing name onto its `parent()`. Nothing
is fetched; the output is simply wrong.

### Chain discovery starts zero fetchers, and only level 0 can ever be remote

`discover_backing_chain` (`main.rs:4679`) takes `&Path` and
canonicalises it at `:4687`, so a URL cannot reach it; `info --chain`
refuses first. It launches one VM per level through
`execute_info_operation` at `:4775`, whose `Kvm::new()` is at `:4225`.
Because backing levels stay local **by policy**, the per-level refetch
the master plan's sentence worries about cannot happen. What can happen
is a *double* open of level 0: for `convert`, `check` and `compare`, a
remote top would be opened once by chain discovery's probe and again by
the operation's own VM. Two fetchers for one URL, not N.

### Reuse is a VMM ownership change, not a fetcher change

The fetcher cannot serve a second source: `serve`
(`src/fetch/src/main.rs:360-440`) opens one source at `:419` and then
loops, with no reopen path; `MAX_PASSED_FDS` is 1
(`src/crates/fetch-protocol/src/socket.rs:57`); `HttpSource` holds a
single validator (`src/fetch/src/remote.rs:525-529`); and `CachingSource`
is built per fetcher (`src/fetch/src/main.rs:427`) and keyed by block
index with no URL in the key. Reuse therefore means the *VMM* keeping one
`BackingStore` alive across several guest VMs — and today the store is
moved by value into the VM (`main.rs:14709`), with `RemoteSource` living
in `backing.rs:52` and reaped by `impl Drop` at `fetch/mod.rs:394`. That
is a lifetime and ownership change in the privileged process. It is the
reason decision 11 splits it out.

A fresh fetcher's startup cost is also smaller than "refetching
headers" suggests: `HttpSource::open`
(`src/fetch/src/remote.rs:538-565`) issues exactly **one** HTTP request,
a ranged GET for byte 0, and never a `HEAD`. What a relaunch really
loses is the TLS handshake, the pin, and the warm cache.

### Two bookkeeping gaps from phase 6, found by the completion check

Neither blocks this phase; both are corrected in this phase's close-out
commit because this is the moment they are in hand.

* `PLAN-http-input-phase-06-prefetch.md:1074` says the decision not to
  add `RLIMIT_AS` is "Recorded in Future work". It is recorded nowhere:
  there is no such entry in the phase plan or the master plan.
* Issue **#1075** (a 512-aligned, non-power-of-two negotiated block) is
  referenced nowhere in `docs/` or `src/` on `develop`. It exists only
  inside the still-open pull request #1076, so until that merges the
  issue is tracked by no plan and no code comment.

### Nothing else had shipped

No earlier phase widened the operation set; phases 5 and 6 left
`classify_input` with its single caller.
`docs/crates/fetch-protocol.md:32` and `:842` say "no other operation
does yet", which is accurate, and `docs/info.md:365-371` accurately
refuses `--chain`. `ARCHITECTURE.md:44-62` and `AGENTS.md:99-110`
describe the partition and say nothing about operation scope, so neither
over-claims. `docs/security.md` has no fetcher section at all, which is
phase 10's to add.

One doc comment does mislead: `REFUSED_SCHEMES` (`fetch/mod.rs:139`) says
the table lets a later phase word refusals "per operation", but the table
is keyed by scheme and `classify_input` takes no operation. Decision 6
resolves that without changing `classify_input`'s signature.

## Decisions

**1. The classification is one exhaustive `match` over `Commands`, not a
check at each site.** A new module, `src/vmm/src/fetch/scope.rs`, maps
each subcommand to the verdict for each of its image-bearing arguments.
The `match` has no `_` arm and no `..` rest pattern, so adding a
subcommand to `Commands` does not compile until somebody classifies it.

This is the decision a reviewer is most likely to argue with, because the
alternative — a check in each operation's existing input-opening preamble
— is less code to write and needs no new module. I am choosing the table
anyway, for three reasons. The policy is a security boundary and the
master plan treats it as one ("refused by name rather than left to fail
obscurely", `PLAN-http-input.md:194`), and a boundary that is enforced in
sixteen places is sixteen places to forget. Phase 5 already set this
precedent in the same subsystem for the same reason, making the syscall
filter's size assertion take the longest of an array of policies "so a
third backend is covered without anyone remembering to extend it"
(`PLAN-http-input.md:874-877`). And the failure mode of forgetting is
silent acceptance of a URL by an operation that will write to it, which
is the one outcome the whole partition exists to prevent. An exhaustive
match converts that from a review question into a compile error.

**2. The axis is "does this operation write to the bytes behind this
argument", not "is this operation read-only".** The master plan's
sentence says "read-only operations", which read literally would exclude
`convert` — and `convert` is the feature's headline case, the one the
mission statement contrasts with `curl -o image.qcow2 && instar convert`
(`PLAN-http-input.md:145-146`). The mission's own exclusions are the
real axis: "Remote output; any in-place mutation over the network"
(`:192-194`). So an operation that reads an input and writes a separate
local output accepts a URL on the input and refuses one on the output.
This is recorded here because the master plan's four-line section does
not say it, and a reasonable implementer could read "read-only
operations" the narrow way and ship a phase that misses the point.

**3. The verdict is per argument and per mode.** Three consequences,
each forced by the survey rather than chosen: `compare`'s two inputs each
get their own verdict (both accept); `check --repair` refuses although
plain `check` accepts, because repair writes to the image; and
`snapshot list` accepts although `snapshot`'s mutating modes refuse. The
gate is consulted **after** mode resolution, so `--repair` is visible to
it.

I considered refusing `check` and `snapshot` wholesale by name, which is
simpler and would be defensible. I am not doing it: `check` over a remote
image is one of the most plausible uses of the whole feature — validate
an image before committing to a multi-gigabyte download — and refusing it
to avoid classifying one flag would gut the phase for tidiness. For
`snapshot list` the argument is weaker (it is a narrow use) but the cost
is one table row and one wiring, since `run_snapshot_list` is already its
own function with its own `Kvm::new()`.

**4. `bench` accepts a URL.** It is read-only, so no policy excludes it.
What it then measures is HTTP latency and the block cache rather than the
image's own I/O characteristics, which is a documentation problem and not
a correctness one. Refusing a read-only operation would need a
justification this plan does not have, and silently letting it produce
misleading numbers is worse than saying what the numbers mean. Noted for
phase 10; one sentence in this phase's doc step.

**5. Output arguments are refused at the gate, before any open.** Not at
`BackingStore::open`, where a refusal would arrive after the operation
had started, and not by inspecting the string for a scheme at each
writer. The gate already has the parsed arguments and runs before
anything is opened, which is also what closes the `./https:/h/` latent
write. An output verdict is "refused, always": there is no accepting
output anywhere in the table, and the table says so explicitly rather
than by omission.

Corrected at the back brief before any code was written: that phrasing
("every output argument of every operation") badly overstates the set.
Only **three** image outputs exist, `copy`'s, `convert`'s and `dd`'s
`of=`, and the field named `output` on the other eleven subcommands is
the *report format*, `human` or `json`. Gating on the field's name would
therefore both refuse legitimate report formats and miss `dd` entirely.
A verdict is keyed to the argument's role, never to its name.

**6. The gate carries the operation; `classify_input` keeps its
signature.** The `REFUSED_SCHEMES` doc comment anticipates wording
refusals per operation and implies `classify_input` would grow an
operation parameter. It should not: `classify_input` answers "what kind
of thing is this string", which is operation-independent and is already
unit-tested as such. The gate answers "is that kind of thing allowed
here", which is where the operation belongs. The doc comment is corrected
to say so.

**7. The refusal sentences drop "yet" and give the reason.**
`unsupported_here` currently renders "instar does not accept `{}://`
inputs yet; pass a local path". After this phase nothing is waiting on a
later phase, so "yet" would be false in every remaining case. Each
refusal states which operation and why it is permanent: that instar
never writes to a URL, that an in-place modification cannot be done over
a network, that a repair writes to the image it checked, that a backing
reference inside an image is attacker-controlled data. The exact wording
is this phase's to write but not to perfect — phase 8 owns failure
message quality, and this phase should not start a second pass over error
prose.

**8. `check` and `compare` stop calling `std::process::exit`, and `main`
carries the code instead.** The five sites are `main.rs:16137`, `:16143`,
`:16147` (`run_check`), `:16424` (`run_compare`) and `:17013`
(`compare_images`). A typed error carries the intended code up to
`main`, which becomes a thin wrapper returning `std::process::ExitCode`
after every frame has unwound and every `Drop` has run. The error is not
printed as a message; the codes are qemu-img parity and must not move
(`check`: 0 clean, 2 errors, 3 leaks only, 63 unsupported; `compare`: 1
for a difference, printed by the operation itself rather than as an
error).

This is the root-cause fix rather than a workaround such as reaping the
fetcher explicitly before each exit, or leaking it deliberately on the
grounds that the process is ending anyway. Both would work today and
both would break the next time an RAII resource appears on these paths,
which is exactly how this one arrived. Note also that the comment at
`main.rs:16122` *argues* the exit is safe — "there is no critical work
left after this point — the function would otherwise just return" — so
the fix has to correct a stated invariant, not just a call.

**9. The image-supplied backing refusal is enforced in the chain code,
even though nothing can reach the fetcher.** A test and an explicit
refusal in `validate_reference` cost little and convert a property that
currently holds by accident — `chain.rs` happens to contain no URL
handling — into one that holds by construction. Open question 9 answers
this "never", and a "never" that is enforced by the absence of code is
one refactor away from being untrue.

**10. The stale "eighteen" is corrected in the master plan and left
alone in the three landed phase plans.** `PLAN-http-input.md:672` and
`:881` are corrected, and so is the index row. The copies at
`PLAN-http-input-phase-03-backing.md:228`,
`PLAN-http-input-phase-05-http.md:62` and
`PLAN-http-input-phase-06-prefetch.md:360` are not: a landed phase plan
records what that phase believed and decided at the time, and rewriting
it would falsify the record rather than correct it. The same reasoning
applies to phase 3's over-claim at
`PLAN-http-input-phase-03-backing.md:222-226`. Both discrepancies are
named in this plan's survey section instead, which is the live document a
reader reaches from the master plan's current phase.

The master-plan corrections this decision calls for are made in this
phase's **planning commit**, not deferred to step 7h, so that the next
reader of `PLAN-http-input.md` does not trip over a figure this survey
already disproved. Step 7h's fold-back is therefore about what the
*implementation* discovers, not about the survey.

**11. The fetcher-reuse half of the master plan's phase 7 sentence
becomes phase 11, and the push audit becomes phase 12.** The operator
chose the split on 2026-12-10, on the survey's finding that the two
halves are unequal: the refusal half is a broad rollout plus a new
classification, and the reuse half is a lifetime change in the
privileged process whose benefit is one avoided double-open for three
operations.

It is numbered **11**, after tests and documentation, rather than
inserted as 8. Two reasons, one practical and one substantive. Phases 8,
9 and 10 are referred to by number in the master plan and in four landed
phase plans, so inserting a phase at 8 would either break those
references or require rewriting landed history; phase 11, the push
audit, is referred to by number nowhere, so moving it to 12 costs
nothing. Substantively, reuse is an optimisation with no observable
behaviour change — the same bytes, fewer processes — so documentation
written at phase 10 is not falsified by it, and it genuinely wants
phase 9's fault-injection rig and phase 6's replay harness
(`src/fetch/src/remote/replay.rs`) in place to show whether it saves
anything measurable. Landing it before those would mean asserting a
benefit instead of measuring one.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 7a | high | opus | none | **Stop `check` and `compare` exiting the process.** Five call sites in `src/vmm/src/main.rs`: `:16137` (exit 63, unsupported), `:16143` (2, corruptions/refcount/chain errors), `:16147` (3, leaks only) in `run_check`; `:16424` in `run_compare`, which prints `Error: {err:?}` then exits `compare_error_exit_code(err)`; and `:17013` in `compare_images`, which exits 1 when images differ and prints nothing. Introduce one private error type in `main.rs` carrying a `u8`, implementing `std::error::Error` and `Display`; each site becomes `return Err(<that type>(code).into())`. Rename the current `fn main` (`:10386`) to a fallible inner function and add `fn main() -> std::process::ExitCode` that calls it, downcasts the boxed error to the new type to get a code, and otherwise prints `Error: {err:?}` and returns `ExitCode::FAILURE` — preserving today's message exactly, since the runtime currently prints a returned `Err` that way. The new type must never be printed: exit 1 from `compare` is silent today and must stay silent. Correct the comment at `:16122`, which argues the exit is safe because "there is no critical work left after this point"; that argument is about to stop being true, and the comment should say the code travels to `main` so that every `Drop` runs. Do not touch any other behaviour and do not wire any URL here. Verify the exit codes are unchanged by running the existing check and compare integration test classes (find them under `tests/`; `grep -rln "exit_code\|returncode" tests/ \| xargs grep -ln "check\|compare"`), not the whole suite — see AGENTS.md on never running the full suite locally. Commit subject: "Return check and compare exit codes through main." |
| 7b | high | opus | none | **The scope table and the gate, refusing everything except `info`.** New module `src/vmm/src/fetch/scope.rs`. Define the verdict for each image-bearing argument of each subcommand as a `match` on `&Commands` (`main.rs:7083-7118`) with **no `_` arm and no `..` rest pattern**, so a new subcommand fails to compile until classified. Accept: `info` (as today), `copy`, `convert`, `dd`, `measure`, `map`, `bench`, `snapshot list`, `check` without `--repair`, and **both** of `compare`'s inputs. Refuse: every output argument of every operation, always; `resize`, `rebase`, `commit`, `amend`, `bitmap`, `snapshot`'s mutating modes; `check --repair`. `create` has no image input and `config` is not an image operation — both still need an explicit arm. Wire the gate into the dispatch at `main.rs:10404-10420`, after clap has parsed and after mode resolution (so `--repair` is visible), and before anything opens a file, starts a VM or spawns a fetcher. **The gate takes resolved arguments, not an args struct**, for two reasons found at the back brief: `DdArgs` carries `operands: Vec<String>` verbatim, so `dd`'s `if=` and `of=` exist only after `parse_dd_operands` (`main.rs:19616`), which the `dd` arm must call first (pure string parsing, so the before-anything-opens property holds); and the field named `output` is the report format on eleven subcommands and a path on only `copy` and `convert`, so a gate keyed to that name would refuse report formats and miss `dd`. Also: `BenchArgs.filename` is a `Vec<String>` and every element is an image, `MeasureArgs.input` is an `Option`, `snapshot`'s modes are flags on one struct rather than subcommands (accept only `list` with no `apply`, `create` or `delete`), and `BitmapArgs.source_file` is a second image path. Credential paths (`password_file`, `luks_passphrase_file`) are not image arguments and stay out of scope, authentication being excluded by open question 7. Refusal sentences follow decision 7: name the operation, give the permanent reason, no "yet". Use `fetch::classify_input` (`fetch/mod.rs:223`) to decide whether a string is a URL and **do not change its signature** (decision 6); correct the `REFUSED_SCHEMES` doc comment at `fetch/mod.rs:139` where it says a later phase will word refusals per operation. In this step **no new operation accepts a URL yet** — an accept verdict simply means the gate does not refuse, and the operation then fails as it does today; 7c to 7e wire the opens. Unit-test every pair: a plain relative path and a plain absolute path are accepted everywhere (a regression here breaks all seventeen operations), every refused pair renders its sentence, and `https://h/out.img` as `convert`'s output is refused before any open. Commit subject: "Classify every operation's URL scope." |
| 7c | high | opus | none | **Wire the pure readers: `measure`, `map`, `bench`, `snapshot list`.** Their `Kvm::new()` sites are `main.rs:20080` (`run_measure`), `:20608` (`run_map`), `:8762` (`run_bench_guest`) and `:21395` (`run_snapshot_list`). Follow `run_info` exactly: `fetch::classify_input` on the argument, then `fetch::open_info_input` (`src/vmm/src/fetch/input.rs:159`) to get a `BackingStore`, which for a URL spawns the fetcher via `connect::spawn_remote_fetcher` (`fetch/connect.rs:450`) and is moved into the VM as `run_info` does at `:14709`. The non-obvious constraint: `InputSource::Url` carries no path, so any code in these preambles that stats the input, reads its apparent size, or derives a directory from it will not compile against it — that is deliberate (phase 3 built it that way) and each such site needs a decision, not a `local_path()` call. Where an operation genuinely needs a size, take it from the `BackingStore`, not the path. Note #948 and #1045 are pre-existing and will become more visible here: do not fix them, and do not let them block the step. Commit subject: "Let the read-only probes take a URL input." |
| 7d | high | opus | none | **Wire the output-bearing readers: `convert`, `copy`, `dd`.** `Kvm::new()` at `main.rs:18236` (`execute_convert`, which serves both `convert` and `dd` — confirm that before relying on it) and `:15195` (`run_copy`). Same pattern as 7c for the input, except for `dd`, whose input and output come off `parse_dd_operands` (`main.rs:19616`) rather than the args struct; 7b has already gated them there, so consume the parsed result and do not re-derive it. The output stays a local path and is already refused by the 7b gate, so this step must **not** add a second refusal at the open; check that `BackingStore::open(path, false, ...)` (`src/vmm/src/backing.rs:114-128`) is now unreachable with a scheme-bearing string and say how you checked. This is the phase's headline case — `instar convert https://host/image.qcow2 local.raw` — so end the step by confirming by hand that it works against the phase 5 HTTP fixture, and record what you ran in the plan's execution notes. Commit subject: "Let convert, copy and dd read a remote input." |
| 7e | high | opus | none | **Wire `check` and `compare`.** Depends on 7a: do not start until it has landed, because until then the fetcher is never reaped on these paths. `Kvm::new()` at `main.rs:15699` (`run_check`) and `:16527` (`compare_images`). `compare` takes two inputs and either, neither or both may be a URL — which means two fetchers alive at once in the same process, each its own `RemoteSource` with its own `Drop`; confirm that the two spawns do not collide over descriptor numbers (phase 3 found the staging of descriptors clear of 3 and 4 before the fork is load-bearing, `PLAN-http-input.md:687-689`) and that both are reaped. `check --repair` is refused by the gate, so `run_check`'s repair path should be unreachable with a URL; assert that rather than assuming it. Commit subject: "Let check and compare read remote inputs." |
| 7f | medium | sonnet | none | **Refuse an image-supplied backing reference that carries a scheme, and stop `info` fabricating a backing path.** In `src/vmm/src/chain.rs`, add an explicit refusal for a reference containing `://` to `validate_reference` (near `validate_backing_path` at `:933`), with a reason naming that a reference inside an image is attacker-controlled data; today such a reference is merely joined on as a relative path by `lexical_backing_candidate` (`:550`) and dies as not-found, so the refusal makes an accidental property deliberate. Add a unit test. Separately, fix the display bug: for a remote input `print_info_result` (`main.rs:3282`) falls back to the URL string when `canonicalize` fails, and `main.rs:4099-4107` then joins the image's backing name onto `Path::new(<the URL>).parent()`, printing a `full-backing-filename` that does not exist. Print no `full-backing-filename` for a remote input rather than inventing one. **Both output formats carry this fault, not just the JSON one**: the human format prints `backing file: base.qcow2 (actual path: http://127.0.0.1:PORT/base.qcow2)` from the same join, measured during step 7e, so fix the two together or the field simply moves from one format to the other. Nothing is fetched in either case — this is output correctness, not a security fix, and the existing VHD assertions at `src/crates/vhd/src/lib.rs:3550-3556` and `:3815` already cover the locator case. Commit subject: "Refuse a scheme in an image's backing reference." |
| 7g | medium | sonnet | none | **Integration tests for the scope policy.** Extend the phase 5 HTTP fixture rather than building a new one — start from `tests/test_info_http.py` and the `file://` refusal tests in `tests/test_info_safe.py:806` (`TestInfoFileUrl`). Cover: one accepted operation end to end over HTTP that is not `info` (use `convert`, the headline case); one refusal per refused class, asserting the sentence and a non-zero exit — an in-place mutator (`resize`), `check --repair`, and an output URL; and that an output URL creates nothing on disk, which is the latent-write case from the survey (`https://h/x` is the relative path `https:/h/x`, so assert no `https:` directory appears). Read AGENTS.md first: do **not** run `make test-integration` or `make test-ci` on this host, run only the classes you add, and classify the run with `tools/ci/check-stestr-run.sh` rather than reading the totals block. Commit subject: "Test the URL scope policy end to end." |
| 7h | medium | sonnet | none | **Document the scope rule and fold this phase's findings back into the master plan.** `docs/info.md` currently documents remote input inside `info`'s page; add the scope rule where a user will find it — which operations accept a URL, which refuse and why, that outputs never do, and the sentence from decision 4 about what `bench` measures over a URL. `docs/crates/fetch-protocol.md:32` and `:842` say "no other operation does yet" and are now false; correct them. Judge whether `AGENTS.md` needs a line: "a new subcommand must classify its URL scope in `fetch/scope.rs` or it will not compile" is a convention an agent cannot infer from one file, so it probably does — one line, detail in `docs/`. Do **not** create `docs/remote-input.md` or touch `docs/security.md`; both are phase 10's. Then fold **this phase's execution findings** back into `PLAN-http-input.md`'s phase 7 section — what the implementation discovered that the plan did not predict. The survey's own corrections are **already made**, in this phase's planning commit: "eighteen" at `:672` and "the other seventeen" at `:881` are already 17 and 16, and the phase 7 section already records what the survey found, so do not redo them. Leave the three landed phase plans' copies alone (decision 10). Note that the `docs-line-references` hook **forbids** a `file.rs:123` reference in anything under `docs/` except `docs/plans/`, so cite a function or a symbol by name in the user-facing pages, never a line number — the `file:line` style used throughout this plan is allowed only because `plans/` is excluded, since it validates line references in docs, and confirm `git diff origin/develop...HEAD -- src/ docs/ tests/ ':!docs/plans' \| grep -nE 'PLAN-\|[Pp]hase [0-9]\|step 7[a-h]'` prints nothing — landed code must not cite plan phases or steps. Do not set this phase's Execution status; phase 8's first commit closes it out. Commit subject: "Document which operations accept a URL." |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The gate is a new early-exit on the path of **all seventeen** operations. A bug that refuses a plain path breaks the entire tool, not just the remote feature. | 7b's unit tests assert that a plain relative path and a plain absolute path are accepted for every subcommand and argument, before any wiring exists. The management session re-reads the gate's default branch — a string with no `://` must reach the operation untouched — rather than trusting that the tests cover it. |
| 7a changes process exit codes, which are qemu-img parity and are what scripts depend on. A regression is invisible to a test that only checks output text. | 7a lands as its own commit with nothing else in it, and is verified against the existing check and compare integration classes that assert return codes. The four `check` codes (0/2/3/63) and `compare`'s 0/1/2 are enumerated in the brief so the implementer cannot infer them. |
| The per-mode cases are where a mistake silently **accepts** a URL for an operation that writes: `check --repair` and `snapshot`'s mutating modes. Silent acceptance is the one failure the partition exists to prevent. | The gate runs after mode resolution, and 7b tests `--repair` and each mutating `snapshot` mode by name. 7e additionally asserts `run_check`'s repair path is unreachable with a URL rather than assuming the gate caught it. |
| `compare` holds two `RemoteSource`s at once, a configuration nothing has exercised. Phase 3 found that staging descriptors clear of 3 and 4 before the fork is load-bearing and that only an end-to-end run catches it. | 7e's brief names the constraint and requires confirming both fetchers are reaped; 7g's integration tests run a real two-input case over the fixture, not a unit test with stubs. |
| An accept verdict in 7b with no wiring until 7c-7e leaves a window where an operation neither refuses a URL nor handles it, failing with today's bare `ENOENT`. | That is the state on `develop` today for those operations, so the window makes nothing worse, and each of 7c-7e closes part of it. The phase is not shippable until 7e lands, which the Definition of done enforces rather than leaving to judgement. |
| The classification drifts as flags are added — a future `--write-back` on a reading operation, say. | The exhaustive `match` catches a new *subcommand* but not a new *flag*, which is a real limit and is stated here rather than papered over. The mitigation is the per-mode tests: a flag that makes a reader write has to pass through the gate's mode resolution, and the reviewer of that change sees the scope table in the diff. |

## Definition of done

Each item is checkable by a command or by reading a named file.

1. `grep -c "Kvm::new()" src/vmm/src/main.rs` is 17, and `fetch/scope.rs`
   gives a verdict for every image-bearing argument of every arm of
   `enum Commands`.
2. The scope `match` contains no `_` arm and no `..` rest pattern, so
   adding a subcommand does not compile until it is classified. Check by
   reading the match; state in the commit that you did.
3. `grep -n "process::exit" src/vmm/src/main.rs` shows no call inside
   `run_check`, `run_compare` or `compare_images`.
4. `check`'s exit codes are still 0 clean, 2 errors, 3 leaks only, 63
   unsupported, and `compare`'s are still 0 identical, 1 different, 2
   error and **4 a read that failed mid-comparison** (`compare` has four
   codes, not three; this item said three until step 7a found the fourth
   in `COMPARE_EXIT_READ_ERROR`, and injecting it needs `blkdebug`, so it
   is the one code carried by the suite rather than reproduced by hand) — demonstrated by the named existing integration classes
   passing, with the run classified by
   `tools/ci/check-stestr-run.sh` rather than by its totals block.
5. `instar resize <URL> +1G`, `instar check --repair <URL>` and
   `instar convert in.qcow2 <URL>` each print a refusal naming the
   operation and the reason, and exit non-zero.
6. No refusal the **scope policy** renders contains the word "yet", and
   `fetch::scope` carries a test asserting it. This item said "anywhere"
   until step 7b pointed out that the word is honest in two other
   places: the `s3://` and `nbd://` scheme refusals, and `bitmap`'s
   unimplemented `--image-opts` and cross-file merge, all of which
   genuinely are waiting on work. Decision 7's reasoning was only ever
   about scope refusals, where nothing is waiting on a later phase.
7. `instar convert in.qcow2 https://h/out.img` creates no file and no
   directory: after the run, no `https:` entry exists in the working
   directory.
8. `instar convert <URL> local.raw` completes against the phase 5 HTTP
   fixture, and the command that was run is recorded in the execution
   notes.
9. `instar compare <URL> <URL>` completes and both fetchers are reaped —
   no `instar-fetch` process survives the command.
10. A backing reference containing `://` inside an image is refused by
    `validate_reference`, with a unit test that fails if the refusal is
    removed.
11. `instar info <URL>` on an image with a relative backing name prints
    no `full-backing-filename` rather than a fabricated one.
12. `docs/crates/fetch-protocol.md` no longer says that no other
    operation accepts a URL, and `docs/info.md` states which operations
    accept one and which refuse.
13. `PLAN-http-input.md` says 17 `Kvm::new()` sites, not eighteen, and
    no fact about operation scope is stated differently in
    `docs/info.md`, `docs/crates/fetch-protocol.md` and the master plan.
14. `git diff origin/develop...HEAD -- src/ docs/ tests/ ':!docs/plans'`
    contains no reference to a plan file, a phase number or a step
    letter.
15. `pre-commit run --all-files` is clean, with new files `git add`ed
    first — it does not see untracked files.
16. `make lint` is clean and `make test-rust` passes. `make instar` is
    run **before** `make test-rust` on a cold tree, per AGENTS.md.
17. Phase 6's `Merged` cell names #1076's merge commit alongside
    `4e579ebd` once #1076 lands, or this plan records that it did not
    land and why. The push audit reads that cell to know what to audit,
    so a comment-only follow-up that is missing from it is work the
    audit never sees.

## Execution notes

### The back brief, 2026-12-10 18:14 AEDT (+1100)

Both gate questions answered as recommended, and the scope table agreed
before any code was written.

**Command-line backing references are refused permanently**, not as
"not yet implemented". The question arose because open question 9's
reasoning is about a reference read *out of an image* -- following one
is server-side request forgery from the process an attacker is trying to
reach -- and `create --backing <ref>` and `rebase <filename> <backing>`
take a reference the user typed, where neither that argument nor "every
writer seeks backwards" applies. The operator chose one rule for every
backing reference whatever its origin: the only URL instar ever fetches
is the input on the command line. So those two arguments refuse with a
permanent reason and no "yet", and decision 7 stands unqualified. The
Future work entry "Remote backing chains" remains the place this would
be revisited.

**The three contested rows stand as planned**: `check` accepts without
`--repair` and refuses with it, `snapshot --list` accepts while the
mutating flags refuse, and `bench` accepts with the documentation saying
what it then measures.

### The agreed scope table

Accept, because the operation reads the bytes and never writes them:
`info.input` (already wired), `copy.input`, `convert.input`, `dd`'s
`if=`, `check.input` when `repair.is_none()`, `compare.image1` and
`compare.image2`, `measure.input`, `map.input`, every element of
`bench.filename`, and `snapshot.filename` when `list` is set and
`apply`, `create` and `delete` are not.

Refuse, with the reason given: `resize.filename`, `commit.filename`,
`amend.filename`, `bitmap.filename`, `rebase.filename` and
`snapshot.filename` in a mutating mode, because the operation writes to
the image and instar writes only to a local file;
`create.filename`, because the operation writes the image it names;
`copy.output`, `convert.output` and `dd`'s `of=`, because instar never
writes to a URL; `create.backing` and `rebase.backing`, because every
backing reference stays local; `check.input` under `--repair`, because
a repair writes to the image it checked; and `commit.base`, which this
table omitted when it was agreed and step 7b found -- it is the backing
file `commit` commits into, so it refuses for the same reason
`rebase.backing` does. `config` has no image argument
and takes an explicit arm so the match stays exhaustive.

### Six things the plan's summary of that table got wrong

Found while building it, all before step 7a ran, and corrected at source
in decision 5 and the briefs for 7b and 7d rather than left for an
implementer to trip over.

1. **`dd`'s input and output are invisible to a gate that reads argument
   structs.** `DdArgs` carries `operands: Vec<String>` captured
   verbatim; `if=` and `of=` exist only once `parse_dd_operands`
   (`main.rs:19616`) has run. The gate therefore takes resolved
   arguments and the `dd` arm parses first.
2. **The field named `output` is overloaded**, and gating on the name
   would be wrong in both directions: it is the report format on eleven
   subcommands and a path on only `copy` and `convert`. Decision 5's
   "every output argument of every operation" overstated a set of three.
3. `BenchArgs.filename` is a `Vec<String>`: `bench` takes several
   images, so the verdict applies per element.
4. `snapshot`'s modes are flags on a single argument struct, not
   subcommands, so the read mode is `list` with no `apply`, `create` or
   `delete` rather than a separate arm.
5. `BitmapArgs.source_file` is a second image path, which no part of
   the plan had named.
6. The `std::process::exit` hazard is already documented correctly at
   `src/vmm/src/fetch/mod.rs:60` and `:263`, which say an operation
   serving a remote input returns its errors through `main`. Those two
   comments need no change; only the one at `main.rs:16122`, which
   argues the exit is safe, does.

### Step 7a, 2026-12-10 AEDT

Landed as planned, with three departures worth recording.

**`compare` has four exit codes, not three.** The brief for this step,
and done item 4, both enumerated 0, 1 and 2 and missed
`COMPARE_EXIT_READ_ERROR`, which is 4 and is returned for a read that
failed mid-comparison. The step handled it correctly anyway, because it
routed every compare failure through `compare_error_exit_code` rather
than enumerating codes at the call site, which is the reason that
omission cost nothing. Done item 4 is corrected above. Injecting a read
failure needs `blkdebug`, so 4 is the one code the suite verifies and
hand testing does not.

**Two constants and a function changed from `i32` to `u8`**:
`COMPARE_EXIT_OPEN_ERROR`, `COMPARE_EXIT_READ_ERROR` and
`compare_error_exit_code`. `std::process::ExitCode::from` takes a `u8`,
so the alternative was a fallible cast at the one call site. Values are
unchanged and the constants have no other consumer. Kept deliberately:
an exit code is a `u8`, and saying so in the type is the correct fix
rather than casting at the boundary.

**One documentation page was wrong the moment `main` changed, and the
step caught it.** `docs/output-formats.md` said a fatal error message is
printed "with the same escaping by the Rust runtime". After this step
`main` prints it, not the runtime, so the clause naming the runtime is
gone. The escaping itself is unchanged, and deliberately so: `main`
prints with `{:?}`, whose `String` Debug form escapes control
characters, so a backing name quoted in an error still cannot drive the
terminal. This was not in the brief; it is kept.

`main.rs` grew 54 lines, so `tools/source-size-baseline` is raised from
28,105 to 28,159 — checked against `wc -l` rather than taken on trust.

Verified in the management session rather than from the step's report:
all seven reachable codes reproduced by hand with the release binary
(`check` 0, 2, 3, 63 against the `check-validation` fixtures and
`format-coverage/vdi-simple.vdi`; `compare` 0, 1, 2), with `compare`'s
exit 1 confirmed to write **exactly zero bytes** to stderr, which is the
property most easily lost in this refactor. `grep process::exit
src/vmm/src/main.rs` now matches only a doc comment, and both dispatch
arms return straight into `run()`, so nothing between an operation and
`main` can double-print a message.

That the `Drop` now actually runs is still unproven, and cannot be
proven until step 7e wires a URL into these two operations: done item 9
is where it gets checked.

### Step 7b, 2026-12-10 AEDT

The gate and the table landed as designed: `src/vmm/src/fetch/scope.rs`
holds `verdicts(&Commands)` as a seventeen-arm match, and
`check_url_scope` runs in `run()` after the logger and before the
dispatch. Five things are worth recording.

**`commit --base` was missing from the table agreed at the gate**, and
the step found it. `CommitArgs.base` is the backing file `commit`
commits into; the table was built by extracting argument fields with a
pattern that did not include `base`, so the omission was the planning
session's and not the step's. It refuses as a backing reference. That
one miss prompted a full sweep of every `String`, `Option<String>` and
`Vec<String>` field on all seventeen argument structs, which found no
further image argument: the remaining string fields are formats, sizes,
counts, snapshot names, `--object` definitions, and credential paths,
and credentials are excluded by open question 7.

**`create -o backing_file=<URL>` is a second channel for a backing
reference**, arriving through `option: Vec<String>` rather than the
`backing` field the gate reads, and `parse_create_o_options` accepts
that key for qcow2, vmdk, vpc and vhdx. Measured rather than assumed: it
is refused today on both paths, by the accessibility check without `-u`
("not accessible (pass -u to skip this check)") and by the open with
`-u` ("open backing ... failed"), so no URL can become a backing
reference this way. `measure -o backing_file` is rejected outright and
`amend -o` takes only `compat` and `lazy_refcounts`. What is missing is
a *named* refusal rather than a path-shaped one, which is message
quality and not a policy gap; left for phase 8, which owns wording.

**The in-place refusal said something false and was reworded in review.**
It gave the reason as "an in-place modification cannot be done over a
network", which is untrue for `file://` -- a URL with no network behind
it, and the one scheme that resolves locally. It now says the operation
writes to the image and instar writes only to a local file, which is
true of every scheme. The first attempt at this ended "pass one" and
broke two tests that assert every refusal ends in `pass a local path`;
the tests were right, the uniform shape is deliberate, and the wording
was changed again to keep it.

**Done item 6 was too broad** and is narrowed above. It demanded that no
refusal "anywhere" say "yet", which would have forced a false claim onto
the `s3://` and `nbd://` scheme refusals and onto `bitmap`'s
unimplemented `--image-opts` and cross-file merge. Those genuinely are
waiting on work. `RemoteTarget::unsupported_here` did carry the word
without cause and now says "here".

**Exhaustiveness is proven structurally rather than by mutation.** The
match has seventeen arms for seventeen `Commands` variants, no `_` arm,
no `..` rest pattern, and no bare-identifier catch-all -- that last
checked specifically, since `other =>` is a wildcard that a grep for
`_ =>` would miss. Given those, a new variant cannot compile until it is
classified by Rust's own exhaustiveness rule, so a mutation adding a
variant would be testing the language rather than this code. The step
separately mutated `resize` to accept, which fails four tests.

Two deliberate narrowings, both kept. A `file://` URL is refused on a
refused argument like any other scheme, because accepting it would mean
wiring an open path for an operation whose verdict is refuse. And
`snapshot` with no mode at all refuses, which follows the agreed rule
literally. Also noted: `bitmap --source-file <URL>` now gets the scope
refusal where it used to get "cross-file merge (-b/-F) is not yet
supported". Both sentences are true, the user reaches the second one with
a local path, and dropping the verdict to preserve the old message would
have left a real gap in the table.

### Step 7c, 2026-12-10 AEDT

`measure`, `map`, `bench` and `snapshot --list` now read a remote input.
Verified in the management session against `tests/helpers/range_server`
on loopback with `INSTAR_FETCH_ALLOW_LOOPBACK=1`: all four exit as they
do locally, `measure -O qcow2` and `snapshot -l` produce byte-identical
output remote and local, and `map` differs only in its File column,
which names the URL because that is the source. Request counts observed:
`info` and `snapshot` 2, `map` and `measure` 4, `bench` 6.

**`bench -w` writes in place, and the table agreed at the gate accepted
`bench` unconditionally.** `BenchArgs.write` runs a write test, which
writes sector-sized buffers into the image the user named. That is the
one outcome the scope policy exists to refuse, and the table said accept.
Fixed at the gate rather than in the operation, as a flag-dependent
verdict in the `Bench` arm, which is the shape `check --repair` already
had. Confirmed: `bench -w <URL>` exits 1 with the in-place sentence and
the server logs no request at all, so the refusal lands before the
address policy and before any fetcher starts.

**Why the table kept being wrong, which is the lesson worth keeping.**
Three errors have now been found in it: `commit --base` (7b),
`create -o backing_file` (7b, harmless), and `bench -w` (here). The
first two came of building the table by extracting *string-typed*
argument fields, and the third of the same method, which structurally
cannot see a `bool`. After this step the other axis was swept too --
every `bool` field on all sixteen image-bearing argument structs -- and
`bench.write` was the only remaining flag that turns a reading operation
into a writing one. `map` and `measure` carry only `image_opts`;
`copy` and `convert`'s booleans are all output-side. The table is now
complete along both axes, and a verdict that depends on a flag is the
normal case rather than the exception: three of the seventeen
subcommands have one.

**What each operation needed from the path it no longer has.**
`snapshot --list` used `metadata().len()` and `map` used
`input_byte_length(path)`; both now take `device_size`, the length the
protocol reported, so the config's length and the device's capacity
cannot disagree. `map`'s display name goes through
`fetch::input_display`. `measure`'s whole open-or-stub block moved above
`Kvm::new()`, which is not a tidy-up but a requirement: a fetcher is
started there and a child cannot inherit a descriptor its parent has not
opened, so no VM descriptor may precede it.

`measure`'s qcow2-v3 test for the `bitmaps` field also had to move out
of the render path, because by then the store has been moved into the
device. The magic-and-version test is now `chain::head_is_qcow2_v3`,
which `peek_is_qcow2_v3` delegates to, so there is one definition rather
than two that could drift; a test asserts the two agree.

**`bench` needed a backing chain, which a URL cannot have.**
`discover_backing_chain` canonicalises the top image and resolves each
reference against the directory of the image that named it, and a URL has
no directory. So a non-`Path` input takes a new standalone arm: no chain,
the format from the sandboxed parse, and a **named refusal if the header
names a backing file or an external data file**. That refusal is the
substance of the change, not a detail -- read standalone, a differencing
image's unwritten clusters would be reported as its own bytes and the run
would exit 0 on numbers measured against the wrong image. The
image-supplied name is escaped with `terminal_safe` before it is printed.

This makes `file://` chainless in `bench` exactly as `https://` is.
That looked like a gratuitous divergence on review and is not: `info
--chain` already refuses anything but `InputSource::Path`, and its
comment gives the reason -- a URL naming a local file "would succeed
while never reading a byte through the fetcher", a feature that looks
supported and is not.

**The double open is now measured, not predicted.** A remote `bench`
opens the URL twice, once for the sandboxed parse and once for the
operation's VM, which is the cost the survey already attributed to
`convert`, `check` and `compare` and the thing phase 11 exists to
collapse. Six requests against two fetchers, the first reaped when the
probe's device drops.

`execute_info_operation` was split so an already-open store can be
described, with the path wrapper keeping its own stat, so chain
discovery still measures a block-device member exactly as before and
#1045 is unchanged. `tools/mutate-differencing.sh` needed its search
literals re-indented: it mutates `main.rs` by literal text, bench's
chain block moved inside a match arm, and a literal that no longer
matches is a mutation case that silently stops applying. The
`source-size-ratchet` baselines were re-checked against `wc -l` rather
than taken on trust.

### Step 7d, 2026-12-10 AEDT

`convert`, `copy` and `dd` read a remote input and write a local output.
No output handling was touched: the gate already refuses all three
outputs, and that was re-checked rather than assumed -- `convert -O raw
<local> https://h/out.img` is refused and **no `https:` directory is
created**, which is the latent write the survey found at
`src/vmm/src/backing.rs:114-128`.

Verified in the management session against `tests/helpers/range_server`
on loopback: `convert -O raw`, `convert -O qcow2`, `copy` and `dd`
each produce output byte-identical by sha256 to the same operation run
from a local path.

**The three were not one job.** `copy` discovers no chain and parses no
header, so it took the same change `snapshot --list` took. `convert` and
`dd` both discover the input's backing chain, which is the case step 7c
met in `bench`: a backing reference is resolved against the directory of
the image that named it, and a URL has no directory.

**So 7c's machinery was lifted rather than copied a third time.**
`BenchInput` became `ImageInput`, and `resolve_image_input` and
`attach_image_input_read_only` are now what `bench`, `convert` and `dd`
all call. Worth recording that this collapse is behaviour-preserving:
all three call sites passed `ChainUse::Compose` with
`DifferencingComposition::Supported`, identically, so the policy the
shared function states is the policy each one already had. Each keeps
its own chain-error wording, through a closure, because the message
names the operation.

**`dd` was discovering the chain twice**, once in `run_dd` for the
window's virtual size and again in `execute_convert`. On a path that
costs a second walk; on a URL it would have cost four opens against
`convert`'s two. It now resolves once and hands the result over, so a
remote `dd` costs what a remote `convert` costs.

**A fault in step 7c's own code, found here.** `describe_standalone_image`
did not test whether a pathless input is a VMDK descriptor. A
descriptor names its extents as siblings of itself, so it is the same
case as an external data file, and read standalone its *text* would be
read as the image's bytes. It is now refused by name, asked of the bytes
rather than of what the URL ends in, and `bench` inherits the refusal.

**The double open is measured, not predicted.** `convert` and `dd` open
a URL twice -- once for the sandboxed parse, once for the operation's VM
-- and `copy` once, because it needs no parse. On a small image that is
7 requests against 5; the two fetchers are what phase 11 exists to
collapse.

**`copy --verify` does nothing, and is not this phase's to fix.** The
host sets `COPY_CONFIG_FLAG_VERIFY` in the guest config
(`src/vmm/src/main.rs:15892`), and the guest operation reads
`should_skip_zeros()` and never `should_verify()`
(`src/operations/copy/src/main.rs:44-49`;
`src/shared/src/lib.rs:1866` has no caller anywhere). So `--verify`,
documented as "read back and compare", is accepted and silently
ignored. It predates this plan, no issue covers it, and it is recorded
in the master plan's Future work. The sub-agent reported it as "re-reads
nothing at all", which is right about the effect; the flag *is* set,
which is why the defect is invisible from the host side.

`convert -n` into a flat VMDK is refused inside `execute_convert`, after
the input is resolved, so for a bad input the input's error now wins the
race to be reported. Both are refusals of the same command and neither
is wrong; noted rather than reordered.

### Step 7e, 2026-12-10 AEDT

`check` and `compare` read a remote input, and the phase's one unproven
claim is now proved.

**The fetcher is reaped, measured rather than asserted.** Step 7a removed
the `std::process::exit` calls on these paths so that `Drop` would run,
and until this step no URL could reach `check` or `compare`, so nothing
had ever shown the reaping happen. The sub-agent's rig sampled
`/proc/<instar>/task/*/children` every 2 ms to learn every fetcher pid,
then re-read each pid the instant `wait()` returned: across 30
scenarios every child was gone from `/proc` before instar exited, by
between 24 and 494 ms, and the only zombie windows were the 4.8 to
9.4 ms between a child's exit and the parent's wait.

Confirmed independently in the management session, including the paths
that would actually leak. A remote `check` of a clean qcow2 exits 0 with
stdout byte-identical to the local run; `compare` of a remote against
its local original reports them identical and exits 0; and `compare`
with **both** inputs remote, against an image with one byte flipped at
its midpoint, exits 1 and reports `Content mismatch at offset
52428800`, which is that midpoint -- so it is reading the served bytes
and not inferring. After every one of those runs `pgrep -x
instar-fetch` was empty, and it was empty at the end.

**`compare`'s exit 1 is still silent.** Two remote inputs produce 656
bytes of stderr against 328 for one, which is exactly two loopback
allowance notices and nothing else; the differing-images exit prints
nothing of its own, as it did before step 7a moved the code to `main`.

**Two sources at once, which nothing in the tree had ever done.** All
four combinations run. Each remote input costs two children, the
sandboxed parse and the operation's VM, so both-remote holds four; no
descriptor collision, staging being per spawn with both socket ends
`SOCK_CLOEXEC`. The behavioural argument is the stronger one: two
copies of one image compare identical and two differing ones differ
over the same pair of fetchers, which could not happen if the devices
had crossed sources.

**`check --chain` over a URL is refused**, following `info --chain`'s
precedent and for the same reason: a backing reference is resolved
against the directory of the image that named it, and a URL has not got
one, so checking only the top image while the user asked for the chain
is a feature that looks supported and is not. Worded without "yet",
because nothing is pending. `force_chain_for_descriptor` is now
unreachable with a URL, a pathless descriptor being refused by name
before the open; measured both ways, since locally it still forces the
chain.

**The repair path is asserted, not assumed.** The gate refuses `check
--repair` with a URL, and `open_check_input` refuses a non-`Path`
source as well. The sub-agent proved the second is real rather than
decorative by mutating the scope arm to accept and rebuilding: the
defensive refusal fired and the server logged no request.

`compare_failure_error` now takes the two display names rather than
`&CompareArgs`, because for a remote input the name to print is the URL
and not an argument path. `attach_image_input_read_only` was split so
that `compare` can open both inputs before `/dev/kvm` and then write
both config entries; the single-input wrapper is unchanged in
behaviour.

Incidentally, `check` now takes its device size from the shared open, so
a block-device input gets a real length instead of zero. That is part of
#1045 and was not sought here.

### Step 7g, 2026-12-10 AEDT

Six integration tests in `tests/test_scope_http.py` (`TestUrlScope`),
and no production code. Run and classified in the management session:
`cd tests && ./.venv/bin/stestr run --concurrency 4 TestUrlScope`, then
`tools/ci/check-stestr-run.sh`, which reported "6 of 6 tests executed, 0
skipped, against 6 discovered; no worker lost". The existing
`TestInfoOverHttp` class still runs 17 of 17. The full suite was not
run, per AGENTS.md.

The accepted case is `convert` of a served cirros image to a local raw,
asserted equal by size and sha256 to the same conversion from a path,
with `server.requests > 0` so that a conversion that never read through
the server cannot pass. Satisfies done item 8; the command is the one
above. A second test runs `compare` over two servers at once, which is
the two-fetcher case.

**A timing worth recording, because it looked like a fault.** The six
tests run in about 1.2 seconds, which read as far too fast for two
VM-backed conversions of a 21 MB image, and the obvious suspicion was a
test that skips and reports success -- the failure this project has met
before. It is not: `check-stestr-run.sh` reports zero skipped, and a
single local `convert` of that image to a 112 MB raw measures 0.394 s,
so two conversions plus server overhead is about what it should be.
instar is simply that fast.

The three refusal tests and the output-URL test start no server at all,
because the refusal lands before any connection; a test that needs no
network is the better test. `_assert_refused` checks four things
together -- non-zero exit, the reason on stderr, nothing on stdout, and
an empty working directory. The output-URL test asserts the working
directory is still *empty* rather than merely free of an `https:` entry,
which is stronger than done item 7 asks.

The loopback and trust-anchor environment moved to
`range_server.fetch_environment`, which both test files now call rather
than each building it. Its value is not the deduplication but that it
*clears* both variables from the inherited environment first, so a
variable set in the shell running the suite cannot make a refusal test
pass for the wrong reason.

**Done item 10's bite requirement is satisfied by measurement.** The
item asks for a unit test that fails if the scheme refusal is removed.
Proved in the management session: with the refusal block removed from
`validate_reference`,
`chain::tests::a_reference_carrying_a_scheme_is_refused_before_anything_is_probed`
fails; `chain.rs` was then restored from a copy taken beforehand and is
byte-identical to the committed version, and the test passes again.

### Step 7h, 2026-12-10 AEDT

Documentation only; nothing under `src/` or `tests/` changed.

**The step's row placed this in `docs/info.md`, and that was right when
`info` was the only operation accepting a URL and wrong by the time the
step ran.** A reader of `docs/convert.md` would never have learnt that
`convert` takes one, and copying the facts onto ten per-command pages
is what manufactures the contradictions done item 13 forbids. So the
decision taken in the management session was one authoritative page,
`docs/remote-input.md`, holding the accept and refuse table, what a
refusal says and why it is permanent, the two environment variables and
the limits; a row in `docs/index.md`; and one sentence and a link on
each per-command page. `docs/info.md` keeps what is true of `info` and
points at the page for the rest.

The master plan had already assigned `docs/remote-input.md` to phase
10. Phase 10's section now says it extends the page rather than writing
it, and the reason the page arrived early is recorded there: phase 7 is
what made the fact cross-cutting.

**The brief said nine operations accept a URL. Ten do.** The sub-agent
derived the set from `verdicts()` in `fetch/scope.rs`, as the brief told
it to, and found the number disagreed. Nine is the count of operations
*newly* wired by this phase; `info` was already one, so ten accept. The
docs say ten. `Commands::Config` returns no verdicts at all, being no
image operation, which is why a crude count of accepting arms gives
eleven.

**`copy` has no page in `docs/`, and is the only subcommand without
one.** Found by trying to add a link to it. It appears in the new
page's table with no link, and the gap is recorded in the master plan's
Future work rather than filled here.

Two false statements fixed: `docs/crates/fetch-protocol.md` said a URL
reaches `info` and "no other operation does yet", at `:32` and `:842`.
A Future work entry that described the `std::process::exit` obstacle as
blocking this phase now records that step 7a removed it.

Two corrections made in the management session. The protocol spec's
status section, once its "no other operation does yet" clause was
removed, read "as do the other operations that only read their input",
which quietly excluded `convert`, `copy` and `dd` -- the three that
read a URL *and* write a local output, and so do start a fetcher. And
`docs/info.md` links a plan file from user-facing documentation at
`:371`; that is pre-existing on `develop`, not introduced here, and the
new page cites no plan at all.

`ARCHITECTURE.md` has one retargeted link, because it sent
environment-variable questions to `info.md`. Its component inventory is
untouched: a second process was already in it from phase 2, and this
phase changed which operations use it rather than the shape of the
system. `AGENTS.md` is untouched, no convention having changed.

## Back brief

Before executing any step, back brief the operator on your understanding
of this phase and how the work you intend to do aligns with it.

**One gate, before step 7b is written.** Bring the operator the scope
table itself — the full list of (subcommand, argument, verdict, reason)
rows, including the `create` and `config` arms — and agree it before any
code is written. Steps 7c, 7d and 7e all wire against those verdicts, so
a changed verdict after 7b means redoing part of three later steps,
while changing a row in a proposed table costs nothing. The rows most
worth arguing about are `check --repair`, `snapshot list` and `bench`
(decisions 3 and 4), and whether any output anywhere should be
accepted — decision 5 says none, and that is the row to challenge if it
is going to be challenged.
