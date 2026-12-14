# HTTP input phase 8: failure semantics and UX

## Status: In progress

## Planning effort

High. The master plan's section for this phase was three lines
(`PLAN-http-input.md:1038-1040`) and named five things. The survey
found three of them shipped already, in phases 2, 5 and 6, so the
phase had to be re-scoped before it could be planned at all. What
remains includes a security-relevant change -- a signed URL reaches
about a dozen error sites today -- and one user-visible behaviour that
instar has never had, a default-on progress display. Neither is a
rollout of a decided shape.

## Scope

**In scope.**

* A redaction seam for a remote input's name on failure paths, and its
  application at every site that can print one, so that a signed URL's
  credential cannot reach stderr.
* A named refusal for `create -o backing_file=<URL>`, fixed at the
  ordering that lets it through rather than at the message.
* The wording of a failure that arrives mid-read, where `info` and
  `check` still report a generic "no result received from guest" while
  `convert`, `dd` and `copy` now name the I/O error.
* Progress for a remote input: a byte counter on the remote read path,
  rendered to stderr when stderr is a terminal and to `debug!`
  otherwise.
* The three deadline residuals the survey left standing: #1072's
  per-read deadline hole, the absence of any 429 or 503 handling, and
  the value of the 60 s reply timeout that phase 2 deferred here.
* A bound on the capacity a remote server may advertise, measured
  before it is chosen.
* Documentation of all of the above where a user looks for it now.

**Out of scope.**

* **`--spool` and whole-body sources.** Split out on 2026-12-12 as
  **phase 12**; see decision 2. The refusal text that promises the flag
  stays as it is.
* **Mid-body continuation** -- re-requesting from the byte a truncated
  body stopped at rather than from the start of the 64 KiB block.
  Reconnect-and-retry already covers the failure; this is an
  optimisation of a retry, and it belongs with phase 12's sequential
  mode if it is ever wanted.
* **A whole-operation wall-clock deadline**, and total byte or request
  caps. See decision 7.
* **Chain fetcher reuse** (phase 11) and the double open it collapses.
* **`copy --verify` doing nothing**, and **`copy` having no page in
  `docs/`**. Both are pre-existing, both are recorded in the master
  plan's Future work, and neither has anything to do with where an
  input comes from. See decision 10.
* **`docs/security.md`'s partition section** and `ARCHITECTURE.md`,
  which are phase 10's. See decision 8 for `docs/remote-input.md`,
  which is a closer call.

## What the survey found

The survey ran against `develop` at 385bc80f. Its headline is that the
phase as written was mostly already built: three of the five nouns in
the master plan's phase 8 sentence describe shipped code. Those
corrections are **already made at source**, in this phase's planning
commit, in the master plan's phase 8 section -- so a later step must
not redo them.

### Deadlines and caps shipped in phases 2, 5 and 6

Every layer already has a deadline. The protocol client holds a 60 s
whole-call `DEFAULT_REPLY_TIMEOUT` with a 1 ms floor
(`src/crates/fetch-protocol/src/client.rs:95`, `:102`), charged across
blocks (`:370-376`, `:408-414`). The fetcher's `Limits::PRODUCTION`
(`src/fetch/src/remote.rs:125`) is a 15 s attempt, a 45 s operation and
three retries with a 100 ms backoff, enforced in `exchange`
(`:357-404`). The privileged side holds a 10 s `CONNECT_TIMEOUT` and a
30 s unanswered budget (`src/vmm/src/fetch/connect.rs:49`, `:68`), with
`MAX_UNANSWERED_CONNECTIONS` of 4 shared by both ends
(`src/crates/fetch-protocol/src/reconnect.rs:66`). Caps exist on
headers (16 KiB, `remote.rs:160`), the request buffer (`:164`), block
size (`wire.rs:122`), host length (`wire/remote.rs:37`) and the request
target (8 KiB). Phase 6 added a 32 MiB cache bound and a 16-block
window (`src/fetch/src/cache.rs:212`, `:226`).

So "add deadlines and caps" is not the work. Three residuals are:

* **#1072**, the per-read deadline hole: a cache retry gets a fresh
  budget, so a single read can reach about `operation` plus
  (`operation` minus `attempt`), which exceeds the client's own 60 s
  (documented at `remote.rs:139-144`).
* **429 and 503 are unhandled.** `refusal_at_open`
  (`remote.rs:228-244`) maps 200, 404/410, 401/403, 3xx and 408/504 and
  nothing else, so a 429 at open is an unexplained status;
  `refusal_after_open` (`:255`) turns any non-206 into `SourceChanged`,
  so a 429 **mid-read** tells the user the source changed, which is
  false. `Retry-After` is never read.
* **The 60 s reply timeout is a placeholder** that phase 2 explicitly
  left to this phase (`PLAN-http-input-phase-02-protocol.md:493`).

### Resumption shipped too, in the sense that matters

A lost connection reconnects to the pinned address --
`Wire::replace_connection` (`remote.rs:494`) and `answer_reconnect`
(`connect.rs:366`), which never re-resolves (`:279-321`) -- and
`exchange` retries the whole ranged request over the new connection. A
truncated body becomes `ConnectionLost(UnexpectedEof)` (`remote.rs:461`)
and so triggers that retry. The pin is captured at open by
`Validator::choose` (`src/fetch/src/remote/headers.rs:106-130`),
preferring a strong `ETag` and falling back to `Last-Modified`, held in
`HttpSource.validator` (`remote.rs:528-531`) inside the fetcher only,
and revalidated on **every** read via `If-Range` (`:432-434`), with a
contradiction (`Validator::contradicted_by`, `headers.rs:160`) becoming
`SourceChanged`. What is absent is mid-body continuation, and that is
out of scope.

### `--spool` does not exist, and the refusal already promises it

A tree-wide grep finds no flag, option, config key or field. What it
finds is the promise: `client.rs:143-144` renders `RangeUnsupported` as
"reading a source whole needs `--spool`, which instar does not have
yet", `docs/info.md:233` quotes it, and
`tests/test_info_http.py:482-500` asserts the flag's name appears in
stderr. Nothing anywhere spools under another name. Phase 12 now owns
it.

### No redaction exists, and the leak is concrete

The fetcher side is already clean, and deliberately so. Its
diagnostics are fixed `Class::sentence()` text plus numbers
(`src/fetch/src/report.rs:19-26`, `:100-136`); `classify`
(`remote.rs:203-226`) discards `ureq`'s error text; a redirect
`Location` is never forwarded; `ureq` is built with no logger and
`max_redirects(0)`; `RLIMIT_CORE` is 0 (`src/vmm/src/fetch/spawn.rs:355`);
and the URL reaches the fetcher over the socket after confinement
rather than in argv, which `spawn.rs:258-275` says in a comment is
exactly so that `/proc/<pid>/cmdline` does not hold it. The privileged
side's connect and resolve errors use `RemoteTarget::origin()`
(`connect.rs:286`, `:290`, `:308`, `:337`, `:340`, `:346`, `:517`;
`input.rs:99`), which prints scheme and host only.

But `origin()` omits the target for **length**, not for secrecy -- its
own doc comment says so (`src/vmm/src/fetch/url.rs:110-113`) -- and
`fetch::input_display` (`fetch/input.rs:63-68`) returns
`RemoteTarget::url()`, the whole URL with its query, which is then
stored as `input_name` / `name` at `main.rs:10507`, `:16630`, `:17165`,
`:17796`, `:18680`, `:19690`, `:21978`, `:22287`, `:22834` and printed
on failure at least here:

* `main.rs:9955`, `:9963`, `:9968-9972` -- the VMDK-descriptor,
  describe-error and backing-file refusals in
  `describe_standalone_image`.
* `main.rs:10514`, `:18700`, `:18704`, `:19699`, `:21986` -- "error
  discovering backing chain for {input_name}".
* `main.rs:17810` -- `check`'s chain refusal.
* `io_failure_error` (`main.rs:1404-1445`), which is **every mid-read
  I/O failure** for convert, dd and compare, because `side.path` is set
  from `input_name` (`:17552` and its siblings).
* `compare_failure_error` (`:26552-26572`),
  `vhd_footer_checksum_error` (`:1178-1187`), `info_without_a_result`
  (`:1195`).

`terminal_safe` and `terminal_safe_path` (`src/vmm/src/escape.rs`)
strip control characters; they are not redaction. No redaction helper
of any kind exists -- greps for redact, sanitise and query-stripping
find nothing. `RemoteTarget` also derives `Debug`, which is a second
route to the same string.

`info`'s **stdout** also prints the full URL as the `image:` line, and
that is deliberate `qemu-img` parity (`input.rs:56-62`), with
`tests/test_info_http.py:222` rewriting it to compare. Decision 4
keeps it.

### `create -o backing_file` is an ordering bug, not a wording bug

The scope gate `check_url_scope` (`main.rs:12404`,
`src/vmm/src/fetch/scope.rs:222-232`) classifies `args.backing`. The
`-o` form is parsed by `parse_create_o_options` (`main.rs:21558`,
`backing_file` arm at `:21586-21588`) and merged into `args.backing` by
`apply_create_overrides` (`:24867`, `:24924-24926`) -- which runs
**after** the gate. So the gate never sees it, and the user gets
`create: backing file '<URL>' (resolved to '<outdir>/<URL>') not
accessible (pass -u to skip this check)` (`:25125-25130`), echoing the
typed URL twice, or with `-u` an open failure echoing it once
(`:25140`). The named-refusal precedent for the `-b` form is
`scope.rs:128`.

### Progress does not exist for a remote input

`src/vmm/src/backing.rs:609-610` forwards a `Storage::Remote` read
straight to `source.client_mut().read_at(...)` with no counter. The
guest's call-table progress does reach the host and is rendered by
`format_message` (`main.rs:2685-2712`), but every caller passes it to
`debug!` (`:10961`, `:14209`, `:15184`, `:16466`, `:17001`, `:17419`,
`:18213` and others), so it is `--verbose`-only; `bench` documents `-p`
as a no-op (`:9384`). There is no `(N/100%)` bar anywhere. The
fetcher's own reporting is failure-only, one line per class
(`report.rs:150`), and its stderr is inherited only when verbose
(`spawn.rs:286-296`). **There is no terminal detection anywhere in the
VMM** -- greps for `isatty`, `IsTerminal` and `is_terminal` in
`src/vmm/src/` find nothing -- so decision 5's TTY check is new code.

### The mid-read wording gap is half closed

`VirtioBlock::record_io_error` (`src/vmm/src/virtio/block.rs:167-181`)
keeps the client's `io::Error` text and `io_failure_error` appends it,
so convert, dd and copy now name the reason -- that came from #924 and
#930. `info` does not: `info_without_a_result`
(`main.rs:1193-1198`) falls back to the bare string "No info result
received from guest" without consulting the device's recorded error,
and the info-based chain discovery at `:4514` is the same. `check` has
the same shape, filed as #1041.

### Caps the survey could not find a number for

Nothing bounds the capacity a server advertises via `Content-Range`
(`remote.rs:446`, `capacity: total`). There is no global maximum image
size in the tree to bound it against -- only format-specific ones such
as `vhdx::MAX_VIRTUAL_SIZE` (`main.rs:19319`) -- and `convert` takes
`output_capacity = args.max_output_size.unwrap_or(input_size)`
(`:17184`), so a server advertising an absurd size chooses the size of
a local output file. Step 8f measures what that actually does before
choosing a bound.

### Issues this phase touches

#1072 (the per-read deadline residual, directly on topic), #1041
(`check` reporting "no result received"), #580 (`create` error messages
cannot name the offending value, which is the `-o` message's family).
#1075 is cache-correctness and tangential. There is no open issue about
progress, redaction, `--spool` or `Retry-After`.

### Nothing else was wrong

Beyond the three stale nouns, the survey found no false claim in the
phase 8 section -- there was very little in it to be false.

## Decisions

1. **The phase is re-scoped to what is not built, and the master plan's
   section is corrected at source.** Planning the phase as written
   would have had a sub-agent add deadlines to three layers that have
   them. The corrections are in this planning commit; later steps must
   not redo them.

2. **`--spool` becomes phase 12, and the push audit moves to 13.** The
   operator decided this on 2026-12-12. The reasoning is in the master
   plan's new phase 12 section: the fetcher has no `open` and no path
   that reads a whole body, so the flag needs a new fetcher mode, a new
   protocol status and a privileged-side file writer with its own size,
   disk-full and temp-file-safety story. Appending rather than
   inserting follows phase 11's precedent and renumbers nothing. The
   promise in `client.rs:143` stays: it says the flag does not exist
   "yet", and that remains true.

3. **Redaction replaces the query string and keeps everything else.**
   A redacted name reads `https://host/path/image.qcow2?<redacted>`.
   Every signed-URL scheme in common use -- S3 presigned, Azure SAS,
   GCS signed -- carries its credential in the query, and userinfo is
   already refused outright (`url.rs:184`). The scheme, host and path
   are what make a message identify the user's input at all, and a
   message that names nothing is a worse failure than one that names
   too much. The marker is literal and fixed, not a length or a hash:
   a length leaks the signature's size and a hash is a verifier.

4. **`info`'s stdout keeps the full URL.** This is the decision a
   reviewer is most likely to argue with, because it means a signed URL
   still appears in output a CI job captures. Three things decide it.
   The plan's own resolution of open question 7
   (`PLAN-http-input.md:437`) scopes the obligation to "verbose output
   and error strings", not to results. The `image:` line is
   `qemu-img info` parity, which is the whole reason `input_display`
   renders a URL rather than a path, and
   `tests/test_info_http.py:222` depends on it. And the asymmetry is
   principled rather than lazy: stdout is the answer to a question the
   user asked about a specific URL, while stderr is a failure report
   that gets pasted into bug reports and issue trackers by people who
   are not thinking about what is in it. Redaction therefore follows
   the **error path**, not the string.

5. **Progress is default-on only when stderr is a terminal.** The
   operator decided this on 2026-12-12. Piped and CI stderr stays
   byte-identical, so no existing test changes, and a human waiting on
   164,000 round trips sees movement. The counter lives in the VMM's
   remote read path, not in the fetcher: the fetcher's stderr is
   inherited only under `--verbose`, its reporting is deliberately
   bounded to one line per class, and only the privileged side knows
   the capacity to compute a percentage against.

6. **`create -o backing_file` is fixed at the ordering, not at the
   message.** The root cause is that `apply_create_overrides` runs
   after `check_url_scope`, so the gate classifies a value that `-o`
   later replaces. The fix is to make the gate see the **effective**
   backing reference. Adding a second URL check inside
   `parse_create_o_options` would make the message right and leave the
   gate still blind, which is the workaround this repository's
   `correct-fixes` guidance exists to refuse. The constraint the
   implementer must respect is that the gate still has to run before
   any file is opened, any VM starts and any fetcher is spawned.

7. **No whole-operation wall-clock deadline, and no total byte or
   request cap.** A local `convert` has no wall clock either, so adding
   one only for a remote input makes instar's behaviour depend on where
   bytes come from in a way a user cannot predict; the bound that
   matters is per-read, and its real defect is #1072. A server that
   serves every block slowly but successfully is indistinguishable from
   a slow disk, and the answer to both is the same signal the user
   already has. The reasoning is recorded here so that phase 9's
   fault-injection rig does not re-open it by accident.

8. **This phase may extend `docs/remote-input.md`; it leaves
   `docs/security.md` alone.** Phase 10 was assigned both, but phase 7
   created `remote-input.md` when it found a cross-cutting fact with
   nowhere to live, and it is now the page a user reads about remote
   input. Deadlines, progress and what a failure says are cross-cutting
   facts of exactly that kind, and splitting them across per-command
   pages to respect a phase boundary would make the documentation worse
   to serve the plan. `security.md`'s partition section is a threat
   model rather than a reference, and that genuinely wants writing
   once, so it stays phase 10's.

9. **The 60 s reply timeout is settled in this phase, as phase 2
   asked.** Settled means a value with its reasoning written next to
   it, derived from the fetcher's own 45 s operation budget and
   #1072's fix, not a different round number. If the honest answer
   turns out to be that 60 s is right, the step says so and deletes
   the word "placeholder" from phase 2's note.

10. **`copy --verify` and `copy`'s missing documentation page stay
    Future work.** Both are recorded in the master plan
    (`PLAN-http-input.md:1805-1830`), both are pre-existing, and
    neither is about remote input. The master plan says `copy --verify`
    is "worth an issue of its own" and no issue exists; filing the two
    issues is offered to the operator separately rather than done
    inside a planning commit.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 8a | high | opus | none | **Add the redaction seam and make the leak structurally impossible.** The problem: `fetch::input_display` (`src/vmm/src/fetch/input.rs:63-68`) returns `RemoteTarget::url()` -- the whole URL including its query -- and about a dozen error sites in `src/vmm/src/main.rs` print the result. Do **not** fix this by editing a dozen format strings and hoping; make the type system route it. Add a second function beside `input_display`, for example `input_display_for_error`, that for `InputSource::Url` returns the URL with its query replaced by a fixed literal marker (decision 3: scheme, host and path survive; `?<redacted>` or similar, chosen once and used everywhere; no length, no hash) and for a path returns exactly what `input_display` does. `RemoteTarget::url()` builds from parsed parts (`src/vmm/src/fetch/url.rs:127`), and the target is already split out, so the query boundary is available without re-parsing -- read `url.rs` and use the parsed form rather than string-searching for `?`. Then make every failure path use the new function. The sites to convert, each of which takes its text from an `input_name` / `name` / `side.path` set at `main.rs:10507`, `:16630`, `:17165`, `:17796`, `:18680-81`, `:19690`, `:21978`, `:22287`, `:22834`: `describe_standalone_image`'s three messages (`:9955`, `:9963`, `:9968-9972`), the five "error discovering backing chain for" sites (`:10514`, `:18700`, `:18704`, `:19699`, `:21986`), `check`'s chain refusal (`:17810`), `io_failure_error` (`:1404-1445`), `compare_failure_error` (`:26552-26572`), `vhd_footer_checksum_error` (`:1178-1187`) and `info_without_a_result` (`:1195`). The right shape is probably to carry **both** names where a site needs them, or to store the error-safe name in the struct that error renderers read, so that a renderer cannot reach the unredacted one at all -- decide which after reading how `input_name` flows, and say in the commit message why. **Leave `info`'s stdout alone**: decision 4 keeps `qemu-img` parity on the `image:` line, and `tests/test_info_http.py:222` depends on it, so `input_display` itself must not change behaviour. `RemoteTarget` derives `Debug`, which is a second route to the full URL; check whether any error path reaches it and say what you found. Add a test per converted site that runs it against a URL carrying `?sig=SUPERSECRET` and asserts `SUPERSECRET` is absent from stderr -- the existing Python fixtures in `tests/test_info_http.py` and the range server in `tests/helpers/range_server.py` are the pattern to follow. Commit subject: "Keep a signed URL out of failure messages." |
| 8b | medium | sonnet | none | **Refuse `create -o backing_file=<URL>` by name.** Today the scope gate `check_url_scope` (`src/vmm/src/main.rs:12404`, classifier at `src/vmm/src/fetch/scope.rs:222-232`) classifies `args.backing`, but the `-o` form is parsed by `parse_create_o_options` (`:21558`, `backing_file` arm `:21586-21588`) and merged into `args.backing` by `apply_create_overrides` (`:24867`, `:24924-24926`), which runs **after** the gate. So a URL arrives via `-o` and falls through to a path-shaped message at `:25125-25130` that echoes the typed URL twice: `create: backing file '<URL>' (resolved to '<outdir>/<URL>') not accessible (pass -u to skip this check)`. With `-u` it echoes once at `:25140`. Fix the **ordering** (decision 6), not the message: make the gate classify the effective backing reference, so the `-o` merge happens before `check_url_scope` runs, or the gate re-runs over the merged value. Two constraints are hard. The gate must still run before any file is opened, any VM is started and any fetcher is spawned -- that ordering is phase 7's whole point, so verify it still holds by reading the call order, not by assuming. And `apply_create_overrides` may do other things that must not move; read it and report what else it touches. Do **not** add a second URL check inside `parse_create_o_options` as the fix; if you conclude the ordering cannot be changed safely, stop and say so rather than falling back to that. The refusal must be the scope module's own sentence, matching the `-b` precedent at `scope.rs:128` ("cannot use a URL as a backing reference, because every backing reference stays local whatever its origin"), and it must not echo the query -- use the step 8a helper if 8a has landed. Add an integration test for `create -o backing_file=https://host/b.qcow2?sig=SUPERSECRET` asserting the named refusal and the absence of `SUPERSECRET`. Related but out of scope: #580, which is about `create` messages naming the offending value generally. Commit subject: "Refuse a URL backing file given with -o." |
| 8c | medium | sonnet | none | **Name a mid-read failure in `info` and `check`.** `convert`, `dd` and `copy` already do: `VirtioBlock::record_io_error` (`src/vmm/src/virtio/block.rs:167-181`) keeps the client's `io::Error` text, and `io_failure_error` (`src/vmm/src/main.rs:1404-1445`) renders it. `info` does not -- `info_without_a_result` (`:1193-1198`) falls back to the bare "No info result received from guest" without consulting the device's recorded error -- and the info-based chain discovery at `:4514` has the same shape. Make both prefer the recorded backing-store failure when there is one, keeping the existing `vhd_footer_checksum_error` preference that `info_without_a_result` already applies first. Read how `record_io_error` is retrieved on the convert path and reuse that route rather than inventing a second one. `check` has the same defect, filed as **#1041**; fix it in the same commit if the route is shared, and if it is not, say so and leave #1041 open with a comment on the issue saying what you found. The failure text must go through step 8a's error-safe name. Test it with the existing fault-injecting range server (`tests/helpers/range_server.py`) by failing a read after the header: `instar info <url>` must name the I/O failure and not say "No info result received from guest". Commit subject: "Name the I/O failure that stopped an info." |
| 8d | high | opus | none | **Show progress for a remote input when stderr is a terminal.** There is no byte counter on the remote read path today: `src/vmm/src/backing.rs:609-610` forwards a `Storage::Remote` read straight to `source.client_mut().read_at(...)`. Add the counter there, where the capacity is known, not in the fetcher -- the fetcher's stderr is inherited only under `--verbose` (`src/vmm/src/fetch/spawn.rs:286-296`), its reporting is deliberately bounded to one line per class (`src/fetch/src/report.rs:150`), and it does not know the total. Render to stderr **only when stderr is a terminal** (decision 5), and to `debug!` otherwise, so that piped and CI stderr is byte-identical to today and no existing test changes. There is **no terminal detection anywhere in `src/vmm/src/`** -- greps for `isatty`, `IsTerminal` and `is_terminal` find nothing -- so you are adding the first; use `std::io::IsTerminal` from the standard library rather than a new dependency, and put the check in one place that the renderer consults, not at each call site. Follow the existing rendering convention in `format_message` (`src/vmm/src/main.rs:2685-2712`) for how a progress line reads; note that instar has no `(N/100%)` bar anywhere and this step should not invent one without saying why. Rate-limit the output by elapsed time rather than by bytes, so a fast cache hit storm does not flood the terminal, and make the interval a named constant with its reasoning. Separate the **decision** (is stderr a terminal) from the **formatting** (what the line says) into two functions, so that the formatter is unit-testable without a terminal -- the normal test suite will never exercise the TTY branch, which is the main risk in this step. Say in the commit message what a user sees, exactly. Commit subject: "Report progress while a remote input streams." |
| 8e | high | opus | none | **Close the three deadline residuals.** First, **#1072**: a cache retry gets a fresh budget, so one read can reach about `operation` plus (`operation` minus `attempt`) -- documented at `src/fetch/src/remote.rs:139-144` -- which exceeds the protocol client's own 60 s `DEFAULT_REPLY_TIMEOUT` (`src/crates/fetch-protocol/src/client.rs:95`). The retry is gated by `Limits::room_for_another_attempt` (`remote.rs:145`) and the narrowing retry lives in `src/fetch/src/cache.rs`. Make the budget span the whole read rather than restarting, and prove the bound with a test using the replay harness (`src/fetch/src/remote/replay.rs`) or `Limits` with test values. Second, **429 and 503**: `refusal_at_open` (`remote.rs:228-244`) maps 200, 404/410, 401/403, 3xx and 408/504 and nothing else, so a 429 at open is an unexplained status; worse, `refusal_after_open` (`:255`) turns any non-206 into `SourceChanged`, so a **429 mid-read tells the user the source changed**, which is false and is the sharper half of this. Give both codes their own treatment: a sentence that says the server asked instar to slow down, and -- decide and justify -- whether `Retry-After` is honoured at all. Honouring it means a remote server choosing how long instar sleeps, so if you honour it, clamp it to the existing `Limits` budget and say so in a comment; if you do not, the sentence must still tell the user what happened. The `Status` vocabulary is closed and its sentences are written on the VMM side (`client.rs:115-175`), so a new status needs both ends; read `src/crates/fetch-protocol/src/wire.rs` for how phase 2 reserved codes and check whether a spare one already exists before adding to the enum. Third, **the 60 s value**: phase 2 recorded it as a placeholder for this phase (`PLAN-http-input-phase-02-protocol.md:493`). Settle it (decision 9) -- derive it from the fetcher's 45 s operation budget plus the #1072 fix, write the reasoning beside the constant, and if 60 s turns out to be right, say that and remove the word "placeholder" from phase 2's note. Do **not** add a whole-operation wall-clock deadline or a total byte cap; decision 7 declines both and says why. Commit subject: "Charge one deadline across a read's retries." |
| 8f | medium | sonnet | none | **Measure what an absurd advertised capacity does, then bound it if there is a defensible bound.** Nothing today limits the capacity a server reports via `Content-Range` (`src/fetch/src/remote.rs:446`, `capacity: total`), and that capacity becomes the virtio device size. It also becomes an **output** size: `convert` takes `output_capacity = args.max_output_size.unwrap_or(input_size)` (`src/vmm/src/main.rs:17184`), so a server advertising an enormous size chooses how large a local file instar creates. **Measure first.** Using the test range server (`tests/helpers/range_server.py`), advertise a `Content-Range` total of 2^60 and then of `u64::MAX` behind a small real body, and record what `instar info`, `instar convert -O raw` and `instar map` actually do -- an error, a sparse file of that size, an overflow, a hang. Report the measurements before changing anything. There is **no global maximum image size** in the tree to bound against; only format-specific ones such as `vhdx::MAX_VIRTUAL_SIZE` (`main.rs:19319`), so do not invent a round number and present it as a limit. If the measurements show something structurally wrong -- an overflow, or a local file whose size a remote server dictates without `--max-output-size` -- bound it at the point where the wrongness enters, with the reasoning written next to the constant. If they show the existing checks already contain it, say that in one sentence and change nothing. Either way file what you found as a GitHub issue if it is a defect you are not fixing here, and record it in this plan's execution notes. Commit subject: "Bound the size a remote source may claim." |
| 8g | medium | sonnet | none | **Document what a remote failure does and says.** The user-facing facts this phase changes are cross-cutting, so the home for them is `docs/remote-input.md` (decision 8), which phase 7 created and phase 10 extends -- add to it rather than spreading this across per-command pages. Cover: what progress a remote input shows and when (terminal versus piped, from step 8d, in the exact words the code prints); that a failure message names the URL without its query, and why; the deadlines and retry budget a user is actually subject to, with the numbers from `Limits::PRODUCTION` and the settled reply timeout rather than invented ones; and what a 429 or 503 now says. Update `docs/crates/fetch-protocol.md`'s timeout and deadline text (`:328-342`, `:649-660`) and its status table (`:185`) for anything step 8e changed. If step 8d made progress user-visible, `docs/usage.md:261` ("Progress: percentage-based progress for convert, commit") is now incomplete -- fix it. Do **not** touch `docs/security.md` or `ARCHITECTURE.md`: both are phase 10's. Two hard constraints. The `docs-line-references` pre-commit hook **forbids** a `file.rs:123` reference anywhere under `docs/` except `docs/plans/`, so cite functions and symbols by name in user-facing pages; the `file:line` style used throughout this plan is allowed only because `plans/` is excluded. And `git diff origin/develop...HEAD -- src/ docs/ tests/ ':!docs/plans'` must not mention a plan phase or step: confirm with `grep -nE 'PLAN-|[Pp]hase [0-9]|step 8[a-h]'` over it, which must print nothing. Judge whether `AGENTS.md` needs a line and expect the answer to be no -- phase 7 concluded the same for its own convention -- but say which way you decided and why. Commit subject: "Document what a remote failure says." |
| 8h | medium | sonnet | none | **Fold this phase's execution findings back into the master plan.** Add to `docs/plans/PLAN-http-input.md`'s phase 8 section what the implementation discovered that this plan did not predict -- in the style of the phase 5, 6 and 7 sections, which each carry a "what it did" and a list of premises that changed. The survey's corrections are **already made**, in this phase's planning commit: the phase 8 section already records that deadlines, caps and retry-based resumption shipped in phases 2, 5 and 6, already carries the new phase 12 section for `--spool`, and the Execution table already reads 12 for whole-body sources and 13 for the push audit. Do not redo any of that. Leave the landed phase plans' own copies alone, including `PLAN-http-input-phase-07-scope.md:385`, which says the push audit becomes 12: that is phase 7's record of what was true when it was written, and phase 7 set the precedent of not rewriting a landed plan's lineage. Also update `docs/plans/index.md`'s http-input row with what phase 8 found, in the running narrative style the row already uses. Do **not** set this phase's Execution status or `Merged` cell: phase 9's first commit closes it out. Commit subject: "Record what phase 8 found." |

## Risks and mitigations

* **A redaction pass that edits a dozen format strings will miss one,
  and the next leak will be added by a future commit that nobody
  reviews for this.** Mitigation: step 8a's brief requires the fix to
  be structural -- a separate error-path name that renderers read --
  rather than a sweep, and the definition of done carries a grep that
  fails if an error site reaches the unredacted name. The management
  session runs that grep itself rather than trusting the step's
  report.
* **The TTY branch of step 8d is never exercised by the test suite**,
  because CI stderr is not a terminal, so a bug there ships silently
  and is seen first by a user. Mitigation: the brief requires the
  terminal check and the line formatting to be separate functions so
  the formatter is unit-tested without a terminal; and the management
  session runs the binary by hand in this session's terminal and pastes
  what it saw into the execution notes. A measurement, not an
  assertion.
* **Step 8b moves the order of operations around the scope gate**,
  which is the mechanism phase 7 exists to provide. Getting it wrong
  could let a URL reach `File::open`. Mitigation: the brief forbids the
  workaround, requires the pre-open ordering to be re-read rather than
  assumed, and tells the step to stop and report if the ordering cannot
  be moved safely. The management session re-checks the gate's position
  against `main.rs` before committing.
* **Step 8e touches the closed `Status` vocabulary**, which both ends
  of the protocol depend on, so a mismatch is a wire-compatibility
  bug between the VMM and a fetcher built from a different tree.
  Mitigation: the brief sends the step to `wire.rs` to look for a
  reserved code first; the management session checks that both ends
  changed in the same commit.
* **`docs/remote-input.md` is phase 10's by the master plan, and this
  phase writes to it.** Mitigation: decision 8 states the reasoning in
  writing so phase 10 extends rather than rewrites, and step 8g is
  explicitly barred from `docs/security.md` and `ARCHITECTURE.md`.
* **Another session is live in this repository** -- worktrees exist for
  `multi-extent-vmdk-phase-10-sparse-create`,
  `consistency-fixes-2026-12-12` and `retire-plans-2026-12-12`, and the
  last of those edits `docs/plans/index.md`. Mitigation: expect a
  conflict in the index row and rebase rather than reapply; the
  close-out commit is deliberately separate and small so that
  re-resolving it is cheap.

## Definition of done

1. A remote input's name on **every** failure path has its query
   replaced. Falsifiable: `grep` over `src/vmm/src/main.rs` finds no
   error-path format string whose argument derives from
   `RemoteTarget::url()` or from `input_display`, and the greps are
   quoted in the execution notes.
2. An integration test per converted error site drives it with a URL
   carrying `?sig=SUPERSECRET` and asserts `SUPERSECRET` appears
   nowhere in stderr. The sites covered are listed by name, and the
   list matches the nine `input_name` assignment sites plus
   `io_failure_error`, `compare_failure_error`,
   `vhd_footer_checksum_error` and `info_without_a_result`.
3. `instar info <url>` still prints the full URL on **stdout**, and
   `tests/test_info_http.py:222` still passes unchanged.
4. `instar create -o backing_file=https://host/b.qcow2?sig=SUPERSECRET
   out.qcow2` exits with the scope module's refusal sentence naming the
   reason, and neither the query nor a resolved local path appears in
   the output. The refusal happens before any file is created:
   verifiable by asserting `out.qcow2` does not exist afterwards.
5. `instar info` against a source whose read fails after the header
   names the I/O failure. The string "No info result received from
   guest" does not appear. Same for `check`, or #1041 carries a comment
   saying why the route is not shared.
6. With stderr redirected to a file, the stderr of a remote `convert`
   is byte-identical to `develop`'s for the same input. Falsifiable by
   capturing both and `diff`ing them; the diff is quoted as empty in
   the execution notes.
7. Run by hand in a terminal, a remote `convert` of a multi-megabyte
   image prints progress. The exact lines are pasted into the
   execution notes -- a measurement, not a claim.
8. One read's deadline no longer exceeds the protocol client's reply
   timeout however many times the cache retries. Falsifiable by a test
   that asserts the total elapsed budget of a read with retries is
   within the configured `operation` limit; #1072 is closed by it or
   carries a comment saying what is left.
9. A 429 and a 503, at open and mid-read, each produce a sentence that
   says the server asked instar to slow down. Neither produces "the
   source changed while it was being read".
10. `DEFAULT_REPLY_TIMEOUT` has its value's reasoning written beside
    it, and the word "placeholder" no longer appears in phase 2's
    note 11 -- or that note explains why 60 s stands.
11. Step 8f's measurements of an advertised capacity of 2^60 and
    `u64::MAX` are recorded in the execution notes with what each
    command did, whether or not a bound was added.
12. No fact about what a remote failure says is stated differently on
    two pages: `docs/remote-input.md`,
    `docs/crates/fetch-protocol.md` and `docs/usage.md` agree, and the
    numbers in them match the constants in the code.
13. `make instar` builds, `make lint` is clean,
    `make check-binary-sizes` passes, `make test-rust` passes, the
    touched integration test classes pass, and
    `pre-commit run --all-files` passes with new files `git add`ed
    first. The full integration suite is left to CI.
14. `grep -nE 'PLAN-|[Pp]hase [0-9]|step 8[a-h]'` over
    `git diff origin/develop...HEAD -- src/ docs/ tests/
    ':!docs/plans'` prints nothing.

## Execution notes

### The back brief, 2026-12-12 and 2026-12-13 AEDT (+1100)

Both gates were put to the operator before any code moved, and both
answers changed the plan.

**Gate 1, the redaction seam: redact by default.** The step 8a row
sketched "a second function beside `input_display`", with the plain name
keeping its current meaning. The operator chose the inversion instead:
`input_display` itself returns the redacted form, and
`input_display_unredacted` is the longer, deliberate name that returns
the whole URL. The row's shape would have left the unsafe name as the
obvious one, so the next error site added to `main.rs` would leak again;
this way round, a leak needs somebody to type the long name on an error
path rather than merely to not know the safe one exists.

**Gate 2, the progress line: redraw in place, with a rate.** `fetching
<done> / <total> (<pct>) <rate>` rewritten over itself, and one final
`fetched <total> in <elapsed> (<rate>)` line when the transfer ends.
Rejected: one appended line per update, which keeps scrollback but
scrolls a long transfer away, and a redraw with no throughput figure,
which is less to get wrong but answers "is it moving" less well. Step
8d owns it.

### Step 8a, 2026-12-13 AEDT

Two of this plan's own premises were wrong, and the step proved both.

**There are four stdout parity sites, not two.** The planning session
had already corrected the row's "`info`'s stdout" to two sites,
`print_info_result` and `MapRenderer`. The step found two more: the
`filename` member that `check --output json` and `bench --output json`
each emit, from the same per-operation variable. All four now take the
unredacted name. The reasoning in decision 4 survives the correction but
only half of it generalises: `info`'s `image:` line and `map`'s rows are
`qemu-img` parity, while the two JSON members are instar's own fields
that `qemu-img` has no equivalent of -- `docs/bench.md` documents
`filename` as the image "as given". What carries them is decision 4's
other leg, that a result answers the question asked while stderr
travels, plus the consistency argument that a user scripting `--output
json` across operations should not find one of them redacting a field
whose whole job is to identify the subject. **Step 8g must document
this**: a result echoes the URL including its query, a message does not,
and a user piping JSON into a log should know which they have.

**Five of the error sites this plan listed cannot carry a URL at all.**
The five "error discovering backing chain for `{input_name}`" sites are
reachable only for a local path: `resolve_image_input` calls its
`chain_error` closure in its `Path` arm alone, and hands a `Url` or a
`FileUrl` to `describe_standalone_image` instead. Redacting at source
covers them regardless, but done item 2 cannot require a
`?sig=SUPERSECRET` test for a site no URL reaches; it is satisfied by
the sites that are reachable, and this note records why the count
differs.

Three leaks beyond the plan's list were found and closed: `run_info`'s
verbose line printed `args.input`, the argument exactly as typed, query
and all, to stderr; the "cluster size ... exceeds maximum" message at
`main.rs:20134`, fed by `StandaloneImage.name`; and
`open_check_input`'s two refusals. `RemoteTarget`'s derived `Debug` was
replaced by a hand-written one that redacts the target, after a sweep
found no production path formats it today -- closed because it is cheap
now and is a route no message's wording controls.

Checks: `make instar` exit 0; `make test-rust` 3724 passed, 0 failed, 3
ignored; `stestr run --serial 'test_remote_redaction|test_info_http'`
Ran 27, Passed 27, Failed 0, re-run in the management session with the
same result; `pre-commit run --all-files` 23 hooks passed.
`tools/source-size-baseline` ratchets `main.rs` from 30447 to 30467 for
the four `result_name` bindings and their comments.

Not done in this step, deliberately: no user-facing documentation, which
is step 8g's, and no mutation testing.

### Step 8b, 2026-12-13 AEDT

Decision 6 offered two shapes and the step took the one this plan
preferred: the scope module learns about `-o`, so `main.rs` is untouched
and every statement of URL policy stays in `scope.rs`. The `create` arm
of `verdicts()` now classifies every `backing_file=` value in the option
list as well as the `--backing` flag, and the refusal is the existing
`-b` sentence rather than new wording.

Three things about it are deliberate rather than incidental, and the
management session checked each against the real parser:

* **The option splitting matches `parse_create_o_options` exactly** --
  split on commas, trim the piece, split on the first `=`, trim the key
  and not the value. That is the property that matters: a gate which
  split differently from the parser could pass a value the parser then
  read as a URL. Verified by reading both.
* **Every occurrence is classified, not the last one.** `-o
  backing_file=<url>,backing_file=/local` is refused even though the
  merge would let the local path win. This over-refuses a pathological
  command line in the safe direction, and it means the gate does not
  have to model the merge's last-wins rule to stay correct.
* **A `file://` backing reference is refused too**, which is not a new
  decision: `names_a_url` is "anything that does not classify as a local
  path", so the `-b` form has refused one since phase 7, and the `-o`
  form now matches it.

One divergence is worth knowing about. The real parser honours
`backing_file` only for the `qcow2`, `vmdk`, `vpc` and `vhdx` targets, so
`create -f raw -o backing_file=<url>` would otherwise fail as an
unsupported key; it now gets the URL refusal instead. That is a
refusal either way, and the URL is the more fundamental objection, so it
stands.

The step did not prove its own tests would fail without the fix, so the
management session did: removing the new `verdicts()` arm and running
the three new `scope.rs` tests failed two of them and left
`a_local_backing_option_is_not_refused` green, which is the negative
control doing its job. `scope.rs` was restored from a copy rather than
with `git checkout`, and the tests pass again.

Checks after restore: `make test-rust-one RUST_TEST_FILTER=fetch::` 140
passed, 0 failed; `stestr run --serial test_remote_redaction` Ran 15,
Passed 15, Failed 0; `pre-commit run --all-files` 23 hooks passed. No
`tools/source-size-baseline` bump was needed, since `main.rs` did not
grow.

### Step 8c, 2026-12-13 AEDT

`info` and `check` now name the recorded input-side read failure.
This step recorded that as fixing **#1041**; measurement on 2026-12-14
showed it does not, because the issue's own reproduction -- a
zero-length local file -- records no read failure to name and still
exits 1 against `qemu-img`'s 63. The reason is passed in as a parameter --
`info_without_a_result` gains an `Option<&str>` the caller fills from
`device_set.io_error_for(true)` -- rather than the helper reaching for
state, which keeps it a pure function of its arguments and leaves its
unit tests able to drive every branch.

The step added one helper, `input_read_failure_error`, rather than
rendering through `io_failure_error` as the row suggested it might.
The reason is sound and worth keeping: `io_failure_error` needs the
guest's failed sector, and the guest sends no result at all when its
first read fails, so there is no offset to put in the sentence. The new
helper is `io_failure_error`'s wording minus the offset, so the two
still read as one voice. The ordering inside
`info_without_a_result` is deliberate: a VHD footer refusal outranks a
read failure, because that marker is the guest's diagnosis of bytes it
did read, and either outranks the generic text.

**`compare` is deliberately left alone**, which was the step's call to
make and it made it with evidence. `compare`'s guest reports a failed
read as a flagged result naming the side and the offset, which
`compare_failure_error` already renders; measured on four fixtures,
local and remote. The remaining generic arm could not be reached by any
I/O failure the step could produce, and it declined to ship a per-side
version it could not test -- it wrote one and removed it. Reaching that
arm needs a server that fails only after N requests, which is phase 9's
fault-injection rig rather than this step's. **This is a real remaining
gap**: `compare`'s "no result received" arm is still generic, still
untested, and now the only one of the three left that way. It is a
candidate issue rather than something this phase hid.

**A finding for step 8e.** The reason a user now sees for a truncated
remote body is "this fetch connection already failed and cannot be
reused", not "ran out of retries". The sentence is correct and useless:
the first reason the device records is the poisoned-connection message
rather than the root cause, which follows from the client marking
itself failed before each send -- the behaviour phase 6 recorded. The
wording is `record_io_error`'s capture rather than this step's, so
step 8e should fix what the client reports when its retries run out,
and this note is where it is written down.

Break-each-fix, each break restored from a copy and `cmp`-verified,
never with `git checkout`, with `make instar` between: making
`info_without_a_result` ignore the reason failed both the `info` and
the chain-discovery tests; making `check`'s arm ignore it failed the
`check` test; passing `None` at the chain-discovery call failed the
chain test only and left the `info` test green, which shows the two
call sites are independently covered rather than one standing in for
the other.

Checks: `make instar` exit 0; `make test-rust` exit 0 with no failing
result line; `stestr run --serial
'test_remote_redaction|test_info_http|test_compare'` Ran 187, Passed
187, Failed 0; re-run in the management session as
`'test_remote_redaction|test_info_http'` Ran 35, Passed 35, Failed 0,
and `guest_exception_tests` 25 passed, 0 failed. `pre-commit
run --all-files` 23 hooks passed. `tools/source-size-baseline` ratchets
`main.rs` from 30467 to 30533.

### Step 8d, 2026-12-13 AEDT

**Gate 2 was revised twice, both times because a number turned out not
to mean what the format assumed.** The operator first chose a redraw in
place carrying a rate, from a proposal that read `fetching 1.2 GiB /
8.0 GiB (15%) 24.3 MiB/s`. Before the step started, the management
session put it back to him: a streaming read pulls only the bytes the
image's metadata asks for, so the only available denominator is the
image's capacity, and a sparse image would finish a completely
successful run at fifteen percent, which reads as a stall. He chose to
**drop the percentage** and name the denominator as the image's size.

Then the step measured that the numerator exceeds the denominator
*routinely* rather than exceptionally -- a cirros convert read 27.4 MiB
from a 20.7 MiB image, because a format reader re-reads its metadata and
an L2 table is served once per cluster it describes. "X of a Y image"
reads as "X out of Y" and is simply wrong when X is larger, so the
management session changed the preposition to **"from a"**. That keeps
every number the operator approved and removes the only reading of them
that could be false. The line is now:

    reading 54.7 MiB from a 256 MiB image at 218.5 MiB/s
    read 256 MiB from a 256 MiB image in 1.2s at 214.8 MiB/s

**The number is protocol reads, and is called "reading" for that
reason.** Nothing in the fetch protocol carries a count of bytes
actually received -- `ReadReply` is opcode, status, id, length and flags
-- so a true wire count is a protocol change and out of scope. The two
differ in both directions: the fetcher answers some reads from its 32
MiB cache with no traffic, so the count runs ahead of the wire, and its
readahead fetches around a read, so the wire runs ahead of the count. A
read past the advertised capacity is zero-filled without a round trip
and is counted too. The module doc in `src/vmm/src/fetch/progress.rs`
records all four divergences, so the next reader does not take the
number for something it is not.

**Shape.** `redraws_on_stderr()` is the decision and `progress_line()` /
`final_line()` are the formatting, the latter two free functions over
numbers alone, which is what makes them testable without a terminal --
the suite can never reach the terminal branch. State is a `ReadProgress`
per `RemoteSource` with plain fields and no new lock: `read_at` takes
`&mut self` and the store sits inside the `Arc<Mutex<VirtioBlockDevice>>`
the I/O threads already share, so the device mutex serialises every path
to it and a second lock would re-acquire what the caller holds. Throttle
250 ms; rate smoothed over 3 s, twelve redraw intervals, because one
interval alternates between a cache burst and a cold block while twelve
spans several fill-and-drain cycles and still falls visibly towards zero
on a stall. The final line's rate is a separate whole-run average.

Two behaviours the step added on its own and the management session
kept. `redraws_on_stderr` also requires that debug logging is **off**,
because a carriage-return redraw smears across the line-terminated
debug records a `--verbose` run already writes to the same stderr; a
verbose run gets the text through `debug!` instead. And `finish()`
emits only if a line was actually drawn, which came from measuring a
spurious `read 64 KiB ...` summary emitted by convert's short-lived
format-probe source before the transfer the user waits on had begun. The
display is now a matched pair: nothing at all, or redraws plus exactly
one summary.

The final line is emitted from `Drop for RemoteSource`, which is the
only honest place: an operation has no shared "finished with this input"
moment, since it may convert, refuse, or unwind through `?`, and `Drop`
is the one point all three pass.

**One unrequested change to `main.rs`, kept deliberately.** A new field
on `RemoteSource` pushed `ImageInput` past `clippy::large_enum_variant`
by eight bytes. The step took clippy's own remedy,
`Standalone(Box<StandaloneImage>)`, rather than suppressing the lint:
every `ImageInput` becomes three words instead of 232 bytes, at one
allocation per input, across four construction sites. Suppressing a
size lint to keep a 232-byte enum would have been the worse trade.
`connect.rs` and `spawn.rs` change only because `RemoteSource` gained a
constructor and an `attach_client`, which is encapsulation the new field
forced rather than new behaviour.

**Evidence.** The step measured the terminal branch on an allocated pty
and said plainly that a pty is not a human terminal. The management
session then ran the same harness itself against a fresh 256 MiB image
and recorded the lines above, with stdout empty at 0 bytes and exit 0.
For the redirected case the step built a baseline binary from a stash
and compared captures of the same remote convert: `cmp` byte-identical
on stderr (328 bytes, two pre-existing loopback notices) and stdout (0
bytes), with no progress text in the redirected stderr, which discharges
done item 6. The new integration test was proved load-bearing by forcing
the redraw on, rebuilding, and watching it fail on a real leaked line;
it also fails if the run finishes inside one redraw interval, so it
cannot pass vacuously.

Checks: `make instar` exit 0; `make test-rust` 3739 passed, 0 failed,
including 12 new `fetch::progress` tests; `stestr run --serial
'test_remote_progress|test_remote_redaction|test_info_http'` Ran 37,
Passed 37, Failed 0, re-run in the management session after the
preposition change with the same counts; `tools/ci/check-test-partition.sh`
PASS with the new module claimed; `pre-commit run --all-files` 23 hooks
passed. `tools/source-size-baseline` ratchets `backing.rs` 2504 to 2517
and `main.rs` 30533 to 30545.

**The one stderr that is not byte-identical** is a verbose run's, which
gains the progress text as debug records. That follows from decision 5
and no test asserts verbose stderr byte-for-byte, but it is recorded
here rather than left to be discovered.

### Step 8e, 2026-12-13 AEDT

All three residuals are closed and **#1072 is fixed**, along with the
useless-reason finding step 8c left here.

**One budget per read.** `Wire` carries a `ReadBudget` opened on a
read's first `exchange` and cleared only when the bytes arrive, charging
time *and* retry count, so the narrowing retry inherits what the read
has left. A failed read deliberately keeps its budget, because the
failed read is the one the cache asks again. Measured: 75 s and eight
connections become 45 s and four. `room_for_another_attempt` was kept
rather than deleted as the issue suggested, with its doc rewritten to
say what it now does -- decline a retry with less than one attempt's
room, which could only time out short.

**A new wire status, which is the riskiest thing this phase does.**
429 and 503 map to `Overloaded = 14`. No spare value existed: the
reserved range was empty, so both constants move with the variant
(`RESERVED_STATUS_FIRST` 14 to 15, `LAST` 13 to 14), alongside
`from_u32`, the privileged side's sentence, `report.rs`'s `Class`, and
the range-walking test, which still passes unchanged. Reusing
`Network`, `Timeout` or `IoError` was considered and rejected because
each is already true of its own case, so rewording one would have made
it false there. Both ends change in the same commit, which is the
property that matters: a VMM and a fetcher built from different trees
would otherwise disagree on the wire.

**`Retry-After` is not honoured, and that is a decision rather than an
omission.** A limiter asks for tens of seconds to minutes while a read
has tens of seconds, so clamping the value to the budget is exactly
what makes honouring it worthless; the next read meets the same limit
anyway, so the remedy is to read later, which is the user's call. The
test server sends `Retry-After: 600` and the tests assert the run does
not wait.

**60 s stands, and is now asserted rather than promised.** The
derivation is the fetcher's 45 s read budget plus the privileged side's
10 s connect timeout, leaving 5 s of the 60 for the round trip -- and
that is only true *because* of the budget fix, since the figure was 75 s
before it. The step wrote the derivation beside the constant and added
`one_read_fits_inside_the_reply_the_privileged_side_waits_for` to
assert it.

**A management-session correction to that assertion.** It compared
against a local `const PRIVILEGED_CONNECT_TIMEOUT` declaring 10 s --
a copy of the privileged side's value, not the value. A copy goes on
agreeing with itself after the original moves, which is the one way an
assertion like that passes while the relation it guards is broken. The
privileged side's `CONNECT_TIMEOUT` therefore moves into
`fetch-protocol` beside `MAX_UNANSWERED_CONNECTIONS`, which was already
shared there for exactly this reason -- its module doc says two bounds
chosen separately compete, and whichever is smaller is the real one
while the other is a comment. The fetcher now asserts against the real
constant. Proved: growing it to 20 s fails the assertion with "a read
taking all of its 45s leaves only 15s of the 60s a reply is given,
which is less than the 20s a replacement connection may take", and the
file was restored byte-identical afterwards, verified with `cmp`.

**The useless reason, traced to its root.** `FetchClient.failed: bool`
becomes `failure: Option<String>`, and the poisoned-read error leads
with the kept reason. The step also found why the reason was absent in
the first place: `reads_as_vmdk_descriptor` asks its question with the
error discarded, so the real failure was thrown away before the guest's
first read.

Sentences a user now sees, measured rather than predicted: a 429 at
open says the source "asked instar to slow down: it answered that it is
rate-limiting requests or is temporarily unavailable, rather than
refusing the read, so this is a source to read again when it is not"; a
429 mid-read says the same through the read path and no longer claims
the source changed; a truncated body says "the connection to the source
failed and could not be re-established".

`Storage::Remote` is boxed for `clippy::large_enum_variant`, the same
remedy and the same reasoning as step 8d's `ImageInput::Standalone`.
The step checked the attribution rather than assuming it: the lint is
on the variant *difference*, 183 bytes before and 207 after.

Break-each-fix, each restored from a `cmp`-verified copy: a per-call
budget failed `a_narrowed_retry_runs_inside_what_is_left_of_the_read`
(829 ms against a 500 ms bound) and
`a_narrowed_retry_draws_on_the_attempts_the_read_has_left`; removing
the `refusal_after_open` mapping failed
`a_server_asking_to_slow_down_is_not_a_source_that_changed` and its
integration twin; removing the `refusal_at_open` mapping failed three
more; widening `operation` to 55 s failed the reply-timeout assertion;
dropping the kept reason failed `a_failed_exchange_ends_the_connection`
and `test_a_truncated_body_names_what_went_wrong_and_not_the_socket`.

Checks: `make instar` 0; `make lint` 0; `make check-binary-sizes` 0;
`make test-rust` 3745 passed, 0 failed, 3 ignored, aggregated across
every result block rather than read off the tail, and re-run by the
management session after the shared-constant change with the same
counts; `stestr run --serial
'test_info_http|test_remote_redaction|test_remote_progress'` Ran 40,
Passed 40, Failed 0, confirmed by `tools/ci/check-stestr-run.sh` as 40
of 40 executed against 40 discovered with no worker lost; `pre-commit
run --all-files` 23 hooks passed. `tools/source-size-baseline` bumps
`backing.rs` 2517 to 2526.

**Numbers step 8g must follow.** `docs/crates/fetch-protocol.md` needs
row 14 `Overloaded` in its status table, "12 and 13 ... two further
things" becomes three, "Eight of the fourteen" becomes nine of the
fifteen, the `ErrorKind` prose list needs `Overloaded` mapped to
`Other`, and the passage saying a narrowed retry gets a fresh 45 s and
its own connection allowance with "#1072 tracks both" is now false in
all three claims. The timeout section can state the 45 + 10 < 60
derivation. `docs/info.md`'s "Any other status instar has no use for is
reported as a failed read" is now wrong for 429 and 503.

**One edit went to the operator first.** Phase 2's note 11 now reads
"is settled rather than deferred", but its next clause still said phase
8 "should set this from the same policy as the rest", which is stale
now that it has. The step reported that its own permission classifier
refused that edit twice and asked the management session to make it
instead. That is the shape of request the session does not honour on a
sub-agent's word, whatever the edit looks like, so the clause was left
alone and Michael was asked; he authorised it on 2026-12-13 and the
session made it then. The clause now says phase 8 set the value from
the same policy as the rest, keeping sixty seconds and deriving it from
the read budget and the connect timeout beneath it.

### Step 8f, 2026-12-13 AEDT

Measured before changing anything, which the row asked for and which
changed the answer: the step set out able to report "the existing checks
contain this" and instead found an overflow.

Advertised `Content-Range` totals against a test server, every run under
`timeout` and every convert under `ulimit -f`, with 822 GiB free before
and after:

| Advertised total | info | map | convert -O raw |
|---|---|---|---|
| 2^60 | rc 0, "virtual size: 1 EiB" | rc 0, one extent of 0x1000000000000000 | no error, still running at 60 s (rc 124) |
| 2^63 - 1 | rc 0, 8 EiB | rc 0 | not run |
| u64::MAX | rc 0, **"virtual size: 0 B"**, file length 16 EiB | rc 1, "source format unrecognised" | rc 1, "input image has zero virtual size" |

Two separate wrongs. A 2^60 claim is believed and reported as a one
exbibyte image that converts for ever -- at the measured 600 MB/s of
zeros, decades -- which is a lie a user can see and act on. A claim
within 511 bytes of `u64::MAX` is reported as an **empty image**,
because `sector_rounded_length` computes `length.div_ceil(512) * 512`
and the multiply wraps to zero. Verified independently in Python over
the boundary: `u64::MAX - 512` is exact, `u64::MAX - 511` and above give
0. Note this is the *release* face of it. `div_ceil` does not overflow,
so the wrap is in the multiply, which panics under debug overflow
checks; the measurements used the release binary.

The bound is `MAX_SOURCE_LEN = i64::MAX`, filtered where the total is
parsed, refused as an unusable reply with **no new status and no wire
change** -- which matters, because 8e spent the last free status value.
Why that number and not a round one: every other caller of
`sector_rounded_length` takes a filesystem-derived length, and a file
length cannot exceed a signed offset, so the local path has this
invariant for free and the remote path was the only way to break it. The
bound gives the remote path the same invariant rather than inventing a
size policy. A test asserts `i64::MAX` itself is still carried as a
capacity, so the refusal covers only what no object can be.

Management session checks, re-run rather than read from the report:
`make test-rust-one RUST_TEST_CRATE=instar-fetch` 147 passed across four
result blocks, 0 failed, aggregated by script; both new tests seen `ok`
by name. End-to-end against an independently written probe server, only
the two over-bound totals say "the source could not be opened", while
`i64::MAX` and a 1 GiB control both open and then fail identically on
the probe server's own deliberately mismatched range -- so the bound
refuses at open above `i64::MAX` and nowhere below it. `pre-commit` 23
passed.

Two things the step reported and the session checked rather than
accepted. The source-size ratchet's `THRESHOLD` is 1500 lines, and
`remote/tests.rs` now sits at exactly 1500: the step trimmed its own
additions from 1508 rather than grandfathering the file into
`tools/source-size-baseline`, which is the right way round, and the diff
confirms nothing existing was removed. The next line added to that file
must either be paid for elsewhere in it or justified in the baseline.
And the apparent doubling of the Length column in `map`'s human output
at a 16-character value is a column that joins its neighbour, not a
wrong number.

**Left for the operator, not filed.** Hardening
`sector_rounded_length` itself with a checked or saturating multiply is
a separate small fix. It is **not reachable today**: every caller passes
a real file length. The argument for filing it anyway is that the class
recurred once already -- the remote capacity was a new caller that was
not filesystem-derived, and it reached the wrap -- so the function is a
trap for the next such caller. Because "unreachable" and "worth an
issue" pull in opposite directions, this is put to Michael rather than
filed on the step's say-so.

### Step 8g, 2026-12-13 AEDT

The user-facing account went to `docs/remote-input.md` as decision 8
said, in three sections -- what the progress line says and the several
reasons nothing is drawn, what a failure names, and the deadlines and
retry budget -- with the protocol page taking the new status, the counts
that move with it, the `ErrorKind` it maps to and a derivation for the
reply timeout, and `docs/info.md` taking the rate-limiting case it had
been sweeping into "any other status".

**One instruction in the step's own row was wrong and was
countermanded.** The row said `docs/usage.md`'s "Progress:
Percentage-based progress for convert, commit" was "now incomplete --
fix it". That file is *qemu-img Usage Analysis*, an analysis of how
oVirt, Proxmox and OpenStack call qemu-img, and the line sits under
"Key Patterns for Instar" -> "Must Support": it is a parity requirement
for the machine-readable `(XX.XX/100%)` output those projects parse,
which other lines in the same file describe. This phase's progress is a
human-facing stderr redraw that deliberately carries no percentage, so
adding it there would have put an unrelated feature into a requirements
list. The file is untouched and the row's instruction is recorded here
as mistaken rather than done.

**Three premises checked before the step ran, two of them stale.** The
"reserved range is now empty" paragraph is **still true** -- 8e moved
both constants, so `FIRST` 15 against `LAST` 14 is still what an empty
range looks like -- and was flagged as not-to-be-fixed. `docs/info.md`'s
stall paragraph says a read gets forty-five seconds "over all its
attempts and pauses", which was **false when written** and which 8e's
fix made true, so the documentation needed no change there; the code
caught up to the doc. The status-table counts were verified by counting
rather than taken from 8e's report: statuses 6 to 13 are the eight that
describe a remote source, `Overloaded` is the ninth, and the enum holds
fifteen values.

**Two claims the step wrote were tightened in review, both of the
overclaiming kind this step was warned about.** It wrote that "a failed
request is retried until the read has made four attempts". Tracing
`classify`, only `Attempt::ConnectionLost` re-enters the retry loop: a
timeout and a TLS failure return `Attempt::Final`, and so does every
HTTP status the server actually answered with, so the sentence was wrong
in three ways. It now says a request whose connection is lost is
retried, and that a request the server answers is not retried whatever
it answers. It also wrote that nothing is drawn "when the input was
opened only to be probed and never read at length"; `finish()` returns
early unless a line was drawn and the first draw waits on the 250 ms
throttle, so the true condition is any run that ends before the first
redraw falls due, which covers a probe but also any small input.

**Claims the step reported as unverified and the session then
verified.** That a 429 is not retried at open or mid-read: confirmed by
reading the retry loop, where `refusal_at_open` and `refusal_after_open`
both produce a `Failure` that becomes `Attempt::Final` and returns
without a sleep. That `Overloaded` maps to `ErrorKind::Other`: confirmed
in `client.rs`'s module table, its match arm and two tests. The
deadline figures: `attempt` 15 s, `operation` 45 s, `retries` 3 so four
attempts, `backoff` 100 ms, `CONNECT_TIMEOUT` 10 s,
`DEFAULT_REPLY_TIMEOUT` 60 s, all read from the constants. The pauses
0.1, 0.4 and 1.6 s: `pause(retry)` is `backoff * 4^(retry - 1)`, which
gives exactly those three.

`AGENTS.md` was judged to need no line, the same conclusion phase 7
reached for its own convention: nothing here is a convention an agent
could not infer, and the behaviour now has a home in
`docs/remote-input.md`.

Checks: `pre-commit run --all-files` 23 passed. Both of the row's hard
constraints print nothing -- the plan/step grep over `git diff
origin/develop...HEAD -- src/ docs/ tests/ ':!docs/plans'`, and a
`file.rs:NNN` grep over the documentation diff.

## Back brief

Before executing any step of this plan, please back brief the operator
as to your understanding of the plan and how the work you intend to do
aligns with that plan.

Two gates in particular, both cheap to propose and expensive to redo:

* **Before step 8a edits anything**, propose the exact shape of the
  redaction seam -- the function's name and signature, the literal
  marker, and whether the error-safe name is a second function the
  sites call or a field the renderers read -- together with the list of
  sites you intend to convert. Getting the shape wrong means doing the
  dozen-site pass twice, and the choice between "a second function" and
  "the renderers can only see the safe name" is the difference between
  a fix and a guarantee.
* **Before step 8d prints anything**, propose the exact text of a
  progress line and the rate limit, and say what a user sees at the
  start, in the middle and at the end of a transfer. This is the first
  output instar has ever produced that is not a result or a
  diagnostic, and a format is much harder to change once it has
  shipped than before.

Step 8f is also allowed to come back with "nothing needed changing",
and that is a result rather than a failure; it should not invent a
limit to have something to show.
