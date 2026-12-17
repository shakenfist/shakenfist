# HTTP input phase 9: tests and fuzzing

## Status: In progress

## Planning effort

High. The master plan's section for this phase was six lines
(`PLAN-http-input.md:1238-1243`) and named four things. The survey found
three of them already shipped -- by phases 2, 4 and 5 -- and the fourth,
a claim about what the privileged process parses, is false. So the phase
had to be re-scoped before it could be planned, and what remains is the
security-load-bearing half rather than the scaffolding: every claim this
plan makes about what the sandbox *prevents* is untested today, and
proving one requires a process that deliberately violates a policy, which
is a shape this repository has nowhere else.

## Scope

**In scope.**

* Tests that prove the confinement **denies** what it claims to deny -- a
  forbidden syscall killed, a forbidden path refused -- against the real
  policy code rather than a copy of it.
* `cargo-fuzz` targets for the two parses in the **privileged** process
  that the master plan said did not exist: the URL parser and the
  resolved-address classifier.
* A fixture that can vary its behaviour per request, which is what
  reaching `compare`'s untested "no result received" arm needs, and the
  faults that only become expressible once it can.
* The `subTest` reporting decision the master plan deferred to this phase.
* Correcting the master plan's phase 9 section at source, so the next
  reader does not re-plan a phase that has mostly shipped.

**Out of scope.**

* **Building the integration HTTP fixture, the five named faults, the
  `/proc/<pid>/fd` reads and the framing-parser fuzz target.** All four
  shipped in earlier phases. See *What the survey found*; the phase 9
  section is corrected in this phase's planning commit rather than left
  to mislead.
* **Fuzzing the fetcher-side header parsers** (`src/fetch/src/remote/headers.rs:35`,
  the `Content-Range`, `ETag` and `Last-Modified` parses). They read bytes
  an attacker chooses, which is exactly why they are in the confined half:
  the partition's justification is that a compromise there degrades to
  instar's baseline assumption that its input bytes are hostile. Fuzzing
  them is worth doing one day and is recorded in Future work; it is not
  what makes this phase's security argument checkable. See decision 5.
* **A whole-operation wall-clock deadline, and total byte or request
  caps.** Phase 8 declined all three with reasons
  (`PLAN-http-input-phase-08-failures.md:300-309`). A rig that can stall
  and fail repeatedly makes it tempting to reopen that by accident; this
  phase does not.
* **Mid-body continuation**, **HTTP/2**, and **deliberately split
  headers** (the fixture omits the last on purpose,
  `tests/helpers/range_server.py:100-114`).
* **`docs/security.md`'s partition section, `ARCHITECTURE.md` and the
  README's documentation links** -- phase 10's, and this phase does not
  pre-empt them. A test that proves a confinement claim does change what
  phase 10 is entitled to assert, so this phase records which claims are
  now evidenced; it does not write that page.
* **Chain fetcher reuse** (phase 11), which wants this phase's rig and
  phase 6's replay harness before it can show it saves anything
  (`PLAN-http-input-phase-07-scope.md:398-403`).

## What the survey found

The headline: **three of the four things this phase was told to build
already exist, and the fourth's justification is wrong.** The rig is not
the work. The work is that nothing in the tree proves the sandbox stops
anything.

### The integration fixture shipped in phase 5

`tests/helpers/range_server.py` (516 lines) is a `RangeServer` over
`ThreadingHTTPServer`, bound to loopback on a kernel-chosen port. It
serves ranged 206 replies with `If-Range` handling against an `ETag`,
serves over TLS with a minted chain, counts requests, and records
`(start, end, If-Range)` per read. `fetch_environment(allow_loopback=True)`
at `:499-513` sets `INSTAR_FETCH_ALLOW_LOOPBACK=1`, the variable
`src/vmm/src/fetch/address.rs:361` reads. Phase 5's own plan said "the
full rig is phase 9" (`PLAN-http-input-phase-05-http.md:69,394`); most of
it arrived with the fixture instead.

### All five named faults are injected today

The master plan names no-range, truncation, an `ETag` change mid-transfer,
429 and a stall. Each has an integration behaviour and a test, across
phases 5 and 8. The thirteen `BEHAVIOUR_*` constants are at
`tests/helpers/range_server.py:40-80`:

| Fault | Behaviour | Integration test |
|---|---|---|
| no-range | `BEHAVIOUR_IGNORE_RANGE` (`:43`) | `tests/test_info_http.py:482-492`, asserting the refusal names `--spool` |
| truncation | `BEHAVIOUR_SHORT_BODY` (`:55`), `_PAST_METADATA` (`:62`) | `test_info_http.py:566,721-736`; `test_remote_redaction.py:294,331-363` |
| `ETag` change mid-transfer | `BEHAVIOUR_CHANGE_ETAG` (`:48`), flipping after the one-byte probe | `test_info_http.py:545` |
| 429 | `BEHAVIOUR_RATE_LIMITED` (`:73`), `_UNAVAILABLE` (`:74`), `_PAST_PROBE` (`:80`) | `test_info_http.py:651` at open, `:690,702` mid-read |
| stall | `BEHAVIOUR_STALL` (`:64`) | `test_info_http.py:590` |

Each also has a Rust-level analogue against a mock, in
`src/fetch/src/remote/tests.rs` and `src/fetch/tests/remote_source.rs`.
Nothing in the master plan's list is unfaulted.

### The framing-parser fuzz target shipped in phase 2

`src/fuzz/fuzz_targets/fuzz_fetch_protocol.rs`, registered at
`src/fuzz/Cargo.toml:319-320` and in the nightly list at
`.github/workflows/coverage-fuzz.yml:241`. It feeds arbitrary bytes to
every decoder, to `negotiate_block_size`, `Status::from_u32`,
`Scheme::from_u32`, `expect_fd_count` and `accepted_block_size`. The
master plan already records the move out of this phase
(`PLAN-http-input.md:649-651`), and the phase 9 sentence was never
updated to match.

### The `/proc/<pid>/fd` reads shipped in phase 4, and the premise that
would have blocked them is moot

Phase 4 declined `PR_SET_DUMPABLE 0`, with the reasoning at
`src/vmm/src/fetch/spawn.rs:313-319`: it is not a boundary, because a
process of the same uid can attach to instar itself just as easily, and
it would cost the parent the diagnostics. So the parent can read
`/proc/<pid>` of its child, and four tests in `src/vmm/src/fetch/mod.rs`
do: `:893` asserts the exact descriptor set
`{0, 1, 2, CHILD_SOCKET_FD, CHILD_FILE_FD}`, `:944` reads `limits` for
`RLIMIT_NPROC` and `RLIMIT_CORE`, `:970` reads `status` for
`no_new_privs`, and `:998` covers the `SIGSYS` report note. Three more in
`src/fetch/tests/remote_source.rs` observe from the fetcher's side
(`:313`, `:383`, `:815`), gated by `INSTAR_REQUIRE_LANDLOCK` and
`INSTAR_REQUIRE_SECCOMP` so a kernel without the feature fails rather
than skips.

### The actual gap: every confinement test runs in the false-positive direction

This is the finding that reshapes the phase. Of the two end-to-end
confinement tests, `src/fetch/tests/end_to_end.rs:740`
(`a_fetcher_confined_as_instar_confines_it_serves_every_byte_and_exits_zero`)
and `:766`
(`a_confined_fetcher_refuses_what_it_should_and_is_not_killed_for_it`),
**both ask whether the policy lets the fetcher do its job.** The second
is about protocol refusals, not sandbox denials: it proves the fetcher can
refuse a bad request and exit cleanly *under* the policy. The `/proc`
tests above assert policy *state* -- which descriptors are open, what the
rlimits say, that `Seccomp` and `NoNewPrivs` are set -- not policy
*effect*.

Greps for `EACCES`, `SIGSYS`, `EPERM` and signal assertions across
`src/fetch/tests/` and `src/vmm/src/fetch/mod.rs` find no test that
attempts something the policy forbids and asserts it was stopped. So:

* the deny-all Landlock ruleset is never shown to deny a path;
* the syscall allowlist is never shown to kill on a call outside it;
* `RLIMIT_NPROC 0` is never shown to prevent a fork.

Each of those is a claim this plan's security argument rests on, and each
is asserted from the policy's description rather than from its behaviour.
A policy that was accidentally permissive -- a filter installed in the
wrong order, a ruleset whose handled-access mask dropped a bit, an
allowlist with one entry too many -- would pass every test in those two
places today.

**The generalisation from those two places to the tree was wrong, and
this paragraph said it anyway.** `src/fetch/src/confine/tests.rs` has
asserted denial since phase 4, and the grep above never looked there.
See the execution notes for what that leaves as genuinely new.

### "The only new untrusted parse in the privileged process" is false

The master plan's justification for the framing-parser fuzz target says it
is the only new untrusted parse on the privileged side. Two others are:

* `parse_http_url` (`src/vmm/src/fetch/url.rs:234`, 714 lines in the file)
  parses user-supplied URL text -- userinfo, host, port, target, ASCII and
  control characters. User-influenced rather than attacker-influenced, and
  pure, which makes it cheap to fuzz.
* The resolved-address classifier (`src/vmm/src/fetch/address.rs`, 815
  lines) classifies **DNS answers**, which an attacker does choose. It is
  the loopback, link-local and RFC1918 deny that phase 5 made a boundary
  rather than advice, by having the privileged side resolve, police, pin
  and connect. A classifier that mis-parses an address is a hole in that
  boundary.

Neither has a fuzz target: `src/fuzz/Cargo.toml` references nothing under
`src/vmm/src/fetch/`. The part of the premise that *is* right is that the
privileged side never parses HTTP response headers -- those are in the
confined half at `src/fetch/src/remote/headers.rs:35`, and the only
HTTP-looking text under `src/vmm/src/fetch/` is a test fixture.

### The fixture cannot vary behaviour per request

`RangeServer`'s behaviour is fixed for the server's lifetime, with one
special case: the `_PAST_PROBE` and `_PAST_METADATA` variants key on the
probe range `(0, 0)`. So it cannot express "the eighth read fails", "one
stall among otherwise good reads", a 416, or a `Content-Range` that
disagrees with itself. That is why `compare`'s "no result received" arm is
untested: reaching it needs a server that fails only after N requests
(`PLAN-http-input.md:1222-1226`).

### What phase 8 and earlier phases pushed into this one

* `compare`'s generic, untested "no result received" arm
  (`PLAN-http-input.md:1222-1226`;
  `PLAN-http-input-phase-08-failures.md:590-600`), called "a real
  remaining gap" and "a candidate issue".
* The `subTest` decision (`PLAN-http-input.md:2001-2011`). Found while
  proving a mutation in phase 4: every test in `TestInfoFileUrl` loops
  fixtures inside `with self.subTest(...)`, and when one subtest fails the
  test's own result never arrives. The mutated run reported
  `Ran: 7, Passed: 3, Failed: 1` with three workers at `N/A`, and the one
  test alone under `--concurrency 1` reported that no tests ran, although
  every subtest failure printed in full. `tools/ci/check-stestr-run.sh` is
  what refuses that. The master plan says phase 9 should decide whether
  the loop stays a `subTest`. There are seven such loops in
  `tests/test_info_http.py` and one in `tests/test_scope_http.py`.
* The fault-injection rig as a dependency of phase 11
  (`PLAN-http-input-phase-07-scope.md:398-403`).

### Corrections made at source in this phase's planning commit

The master plan's phase 9 section is rewritten to say what shipped where,
so it no longer asks for four things that mostly exist, and its claim
about the only untrusted privileged parse is corrected. `docs/plans/index.md`'s
row gains the same, in the running narrative style it already uses. One
stale fact from phase 8 is fixed in the same commit: the row says
`src/fetch/src/remote/tests.rs` "sits exactly at the source-size
ratchet's 1500-line threshold", which was true when written and is not now
-- the file is 1,628 lines with a baseline entry to match
(`tools/source-size-baseline:28`). Later steps must not redo any of this.

### Nothing else was wrong

Every other factual claim in the phase 9 section checked out, and the
infrastructure the step briefs rely on is as the earlier phases left it.

## Decisions

**1. The phase keeps its slot and changes its content.** With three of
four items shipped, the cheap conclusion is that phase 9 is nearly done
and should be collapsed into phase 10. That is wrong, and the reason is
the shape of what shipped: the parts that exist are the *scaffolding* --
a server that can lie, a target that can be fuzzed, a way to read
`/proc`. The part that does not exist is any evidence for what the
sandbox prevents. This plan's whole justification for putting a TLS
stack, a header parser and a redirect follower in a second process is
that the second process is confined; the tests show only that the
confinement does not get in the way. A phase that closes that is worth
more than the one that was scheduled.

**2. The denial tests run against the real policy, in a fresh process,
driven by a purpose-built helper binary.** Four shapes were considered.

* *Assert harder on policy state* -- read the installed filter back and
  compare it to the allowlist. This is what the tree already does, one
  level down, and it still never executes the policy. Declined.
* *Have `instar-fetch` itself attempt the forbidden thing under a hidden
  flag.* Declined outright: it puts code whose purpose is to violate the
  policy inside the binary that holds the policy, in the untrusted half
  of the partition. The sandbox's value is that this binary contains no
  such path.
* *Fork inside the test harness and apply the policy in the child.*
  Tempting, because `Confinement::apply` (`src/fetch/src/confine.rs:672`)
  is right there. Declined: the test harness is multi-threaded, and
  `apply` allocates and takes locks, which is precisely what a forked
  child of a threaded process may not do. It would work until it
  deadlocked on someone else's machine.
* **Chosen:** a purpose-built helper binary that
  includes the real `confine` module, applies the policy named in its
  argv, attempts the one forbidden operation named in its argv, and
  exits. The driving integration test spawns it with
  `env!("CARGO_BIN_EXE_<name>")` -- the pattern `end_to_end.rs:186` and
  `remote_source.rs:248` already use -- and asserts on the wait status:
  `SIGSYS` for a syscall the allowlist kills, `EACCES` for a path
  Landlock refuses, the fork failing for `RLIMIT_NPROC 0`. The policy
  under test is the shipped source, compiled from the same file, in a
  single-threaded process that reached it by `exec` exactly as the
  fetcher does.

  The operator was asked at the back brief whether the helper should be
  a second `[[bin]]` in `instar-fetch`, as this decision first said, or
  a crate of its own, and chose a crate: a binary whose purpose is to
  violate the sandbox does not belong in the untrusted half's package,
  which is the same argument that declined the hidden-flag option above.
  It is `src/crates/confine-probe/`. Nothing else in this decision
  changed; the rejected three stay rejected, though see the execution
  notes on the fork.

**3. The helper is always built, never feature-gated.** A
`required-features` gate would mean `make test-rust` had to pass the
feature, and a test that needs a flag to run is a test that silently does
not. This repository has been bitten by that shape more than once -- a
missing oracle producing a green run that asserted nothing. The cost is a
test-only binary in the package; the step must *verify* it is excluded
from the packaging manifests rather than assume it, because those
manifests have been wrong about a source tree before. The denial tests
themselves follow the existing `INSTAR_REQUIRE_LANDLOCK` /
`INSTAR_REQUIRE_SECCOMP` convention, so a kernel without the feature
fails the run instead of skipping it quietly.

**4. Fuzz the address classifier as well as the URL parser, and treat the
classifier as the more important of the two.** The URL parser reads what
the user typed; the classifier reads what DNS answered, which an attacker
picks. Since phase 5 made the privileged side resolve and police,
the classifier *is* the boundary that keeps a fetcher off the loopback
interface and off RFC1918. A target for it is the highest-value new fuzz
target in this phase, and the master plan's claim that no such parse
exists is the reason it has none.

**5. The fetcher-side header parsers stay unfuzzed, and that is a
position rather than an omission.** They read attacker-chosen bytes,
which sounds like the strongest case in the tree for a fuzz target. The
reason they are out of scope is the partition: they run with a deny-all
Landlock ruleset, a syscall allowlist holding no `socket`,
`connect` or `open`, `RLIMIT_NPROC 0`, and none of the user's authority.
A memory-safety bug there buys an attacker a process that can already
only read bytes they sent. Fuzzing them is cheap and worth doing; it is
recorded in Future work with this reasoning, so that a later reader can
disagree with the ranking rather than guess at it. **This is the decision
a reviewer is most likely to contest**, and the contest is legitimate: if
decision 2's denial tests were to fail, this ranking would invert on the
spot, because it is the confinement that makes the fetcher's bugs cheap.
Steps 9a and 9d are therefore ordered so that the denial result is known
before this plan's Future work entry is written.

**6. `TestInfoFileUrl`'s fixture loops become one test per fixture.** The
master plan asks this phase to decide. The `subTest` form loses the
test's result when a subtest fails, so a regression is red as a truncated
run rather than as a named failure, and the only thing that refuses it is
a run-integrity script. A generated test per fixture names the failing
fixture in the result stream, which is what a reader of a CI log needs.
The cost is churn in tests three phases old and a longer test list; the
benefit is that the next mutation run reports what broke. Scoped to the
remote-input suites this plan owns -- seven loops in
`tests/test_info_http.py`, one in `tests/test_scope_http.py` -- and not
swept across the repository, which is a separate change with a separate
argument.

**7. The fixture gains per-request behaviour, not a scripting language.**
The need is "fail after N requests" and "one bad read among good ones".
A behaviour that is a sequence consumed per request covers both, keeps
the existing fixed-behaviour constructor working unchanged, and adds no
DSL for a future test to misuse. The probe-keyed special cases
(`_PAST_PROBE`, `_PAST_METADATA`) stay as they are; they express
something a sequence cannot, because the probe's position is not fixed.

**8. `compare`'s arm is tested here, not filed as an issue.** Phase 8
called it a candidate issue because it could not reach it. This phase
builds the thing that reaches it, so filing an issue would be filing a
ticket against work in the same pull request.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 9a | high | opus | none | **Prove the confinement denies what it claims to deny.** Read decision 2 of this plan before starting; its shape is chosen and the three rejected alternatives are rejected for reasons, so do not substitute one of them. Today every confinement test runs in the false-positive direction: `src/fetch/tests/end_to_end.rs:740` proves a confined fetcher serves every byte and exits zero, `:766` proves it can refuse a protocol request without being killed, and the four tests at `src/vmm/src/fetch/mod.rs:893,944,970,998` assert policy *state* read out of `/proc/<pid>/{fd,limits,status}`. Nothing asserts that the policy stops anything: greps for `EACCES`, `SIGSYS` and `EPERM` across `src/fetch/tests/` and `src/vmm/src/fetch/mod.rs` find no such assertion. Add the helper as its own workspace crate -- `instar-fetch` is a binary crate with no `[lib]`, so share the policy by `#[path = ".../fetch/src/confine.rs"] mod confine;` or equivalent, never by copying it; a test against a copied policy is a test of the copy. The helper takes the layer list in the form `Confinement::parse` accepts (`src/fetch/src/confine.rs:634`, and see `layers_instar_would_name` at `end_to_end.rs:642` for how a test picks layers the running kernel actually has), applies it with `Confinement::apply` (`:672`), then attempts exactly one forbidden operation named by its second argument and exits. Cover at least: an `openat` of a path that exists and is readable without the policy, expecting Landlock to refuse it; a syscall on neither of the backend's two lists, expecting `SECCOMP_RET_KILL_PROCESS`; and a `fork`, expecting `RLIMIT_NPROC 0` to refuse it. Pick the out-of-allowlist syscall by reading the allowlist rather than guessing, and choose one with no side effect if it were permitted. The driving test goes in `src/fetch/tests/` and spawns the helper with `env!("CARGO_BIN_EXE_<name>")`, the pattern at `end_to_end.rs:186` and `remote_source.rs:248`; it asserts on the wait status -- killed by `SIGSYS` for the syscall case, a non-zero exit carrying `EACCES` for the path case -- and the failure message must name which layer was expected to stop what, so a future reader of a red CI log knows which claim broke. Gate the tests on `INSTAR_REQUIRE_LANDLOCK` / `INSTAR_REQUIRE_SECCOMP` the way `src/fetch/tests/remote_source.rs:313,815` already do, so a kernel without the feature fails rather than skips. Per decision 3 the helper is **not** feature-gated: verify, by reading the packaging manifests and saying what you read, that a test-only binary in this package is not shipped -- do not assume it, because these manifests have been wrong about a source tree before. **Report the results as measurements**, including any attempt the policy did *not* stop: a surprise here is the most valuable thing this phase can produce and must not be smoothed over into a passing test. Commit subject: "Prove the fetcher's sandbox refuses what it must." |
| 9b | high | opus | none | **Fuzz the two privileged-side parses the master plan said did not exist.** The master plan justified its framing-parser target by calling it "the only new untrusted parse in the privileged process"; that is false, and this step closes the gap. Add two `cargo-fuzz` targets. The first covers `parse_http_url` (`src/vmm/src/fetch/url.rs:234`, `pub fn parse_http_url(scheme: Scheme, rest: &str) -> Result<RemoteTarget, String>`); feed it arbitrary bytes as the `rest` argument across both `Scheme` values, and where it returns `Ok`, assert the invariants a `RemoteTarget` is supposed to carry -- read the type and its accessors in that file, and round-trip through `RemoteTarget::url()` where that is meaningful. The second, and the more important of the two per decision 4, covers the resolved-address classifier in `src/vmm/src/fetch/address.rs` (815 lines): it classifies DNS answers, which an attacker chooses, and it is the loopback, link-local and RFC1918 deny that phase 5 made a boundary by having the privileged side resolve, police, pin and connect. Read the module and fuzz the classification entry points over arbitrary address bytes and families; the property to assert is the one that matters -- that an address the classifier accepts is never one of the denied classes -- rather than merely that it does not panic. Note `INSTAR_FETCH_ALLOW_LOOPBACK` (`address.rs:361`) deliberately relaxes the loopback rule, so a fuzz target must either not set it or account for it; say which you chose. Register both in `src/fuzz/Cargo.toml` next to `fuzz_fetch_protocol` (`:319-320`) **and** in the nightly target list at `.github/workflows/coverage-fuzz.yml:241` -- a target registered in only one of the two is a target that never runs, and the budgets come from `tools/ci/fuzz-tier.sh`. Do not add a target for `src/fetch/src/remote/headers.rs`: decision 5 declines it with reasoning. Run each new target locally for a bounded time under `timeout` and report the iteration counts and any crash; file a crash you find as an issue rather than fixing an unrelated parser in this phase, and say in the execution notes what you ran. Commit subject: "Fuzz the URL and address parses instar runs itself." |
| 9c | medium | sonnet | none | **Let the fixture vary its behaviour per request, then reach `compare`'s untested arm.** `tests/helpers/range_server.py` (516 lines) fixes its behaviour for the server's lifetime; the thirteen `BEHAVIOUR_*` constants are at `:40-80`, and only `BEHAVIOUR_RATE_LIMITED_PAST_PROBE` (`:80`) and `BEHAVIOUR_SHORT_BODY_PAST_METADATA` (`:62`) vary at all, by keying on the probe range `(0, 0)`. Per decision 7, add the ability to give a **sequence** of behaviours consumed one per request, leaving the existing fixed-behaviour constructor working exactly as it does -- every current caller must be untouched, and `tests/test_info_http.py`, `test_scope_http.py`, `test_remote_progress.py` and `test_remote_redaction.py` all use it. Do not add a scripting language or a callback DSL; a list consumed per request is the whole feature. The server already counts requests (`requests`, `:385`) and records `(start, end, If-Range)` per read (`conditions`, `:389`), so the bookkeeping exists. Then use it for the thing phase 8 could not test: `compare`'s "no result received" arm, which `PLAN-http-input.md:1222-1226` records as the last of the three left generic and untested, and which needs a server that fails only after N requests. Write that test, assert the message names the I/O failure rather than being generic, and assert the signed-query redaction holds on that path too -- the pattern is in `tests/test_remote_redaction.py`, which drives a URL carrying `?sig=SUPERSECRET` and asserts the secret is absent. While the machinery is new and cheap, add the faults the fixture previously could not express, each with a test: a 416 reply, a `Content-Range` whose parts disagree with each other, and a stall partway through a body rather than at its start. Use `fetch_environment(allow_loopback=True)` (`:499-513`) as every existing test does. Run the affected classes with `stestr` and classify the run with `tools/ci/check-stestr-run.sh`, never by reading the totals block -- it prints `Failed: 0` for a run that lost a worker. Commit subject: "Fail a fetch only after the eighth read." |
| 9d | medium | sonnet | none | **Replace the `subTest` fixture loops with one test per fixture.** `PLAN-http-input.md:2001-2011` records the defect and defers the decision here; decision 6 of this plan settles it. Every test in `TestInfoFileUrl` loops fixtures inside `with self.subTest(...)`, and when a subtest fails the test's own result never arrives: the mutated run that found this reported `Ran: 7, Passed: 3, Failed: 1` with three workers at `N/A`, and the one test alone under `--concurrency 1` reported that no tests ran, although every subtest failure printed in full. Convert the loops to a generated test per fixture, so a failure names the fixture in the result stream. There are seven `subTest` loops in `tests/test_info_http.py` and one in `tests/test_scope_http.py`; **those are the only ones in scope** -- do not sweep the rest of the repository, which is a separate change with its own argument. Generate the methods rather than writing them out by hand where the fixture list is data, following whatever generation pattern already exists in `tests/` if there is one, and keep each generated name derived from the fixture so the name is stable across runs and reorderings. Python style for this repository: single quotes except docstrings, never triple-single quotes, wrap at 120 columns, no trailing whitespace. Verify the change does what it is for by making one fixture fail on purpose, running the class, and confirming the run now names that fixture and reports a correct test count -- restore from a copy afterwards, never with `git checkout` of a directory, and paste the before-and-after run lines into the execution notes. Classify every run with `tools/ci/check-stestr-run.sh`. Commit subject: "Name the fixture that failed." |
| 9e | medium | sonnet | none | **Fold this phase's findings back into the master plan.** Add to `docs/plans/PLAN-http-input.md`'s phase 9 section what the implementation discovered that this plan did not predict, in the style of the phase 5 to 8 sections, which each carry what the phase did and which premises changed. **The survey's corrections are already made** in this phase's planning commit: the phase 9 section already records that the fixture, the five faults, the `/proc/<pid>/fd` reads and the framing-parser fuzz target shipped in phases 2, 4 and 5, already corrects the claim that the framing parser is the only untrusted parse in the privileged process, and `docs/plans/index.md`'s row already carries the same plus the corrected line count for `src/fetch/src/remote/tests.rs`. Do not redo any of that. Leave the landed phase plans' own copies alone, including phase 4's and phase 5's statements about what phase 9 would build: those are each phase's record of what was true when written, and phase 7 set the precedent of not rewriting a landed plan's lineage. Write this plan's Future work entry for fuzzing the fetcher-side header parsers (`src/fetch/src/remote/headers.rs:35`) **after** reading step 9a's result, per decision 5: if the denial tests found the sandbox weaker than claimed, the ranking that put those parsers out of scope inverts, and the entry must say so rather than repeat decision 5 unchanged. Record which of `docs/security.md`'s eventual partition claims are now evidenced by a test and which are still asserted, as a list phase 10 can use -- but do **not** edit `docs/security.md` or `ARCHITECTURE.md`, which are phase 10's. Do not set this phase's Execution status or `Merged` cell: phase 10's first commit closes it out. Commit subject: "Record what phase 9 found." |

Steps 9a and 9b are independent of each other and of 9c and 9d, and none
of them writes to a file another touches, so they may run in parallel.
9e runs last and alone, because decision 5 makes its Future work entry
depend on 9a's result.

## Risks and mitigations

* **A denial test that passes for the wrong reason is worse than no
  test.** A helper that fails to apply the policy at all, or that dies
  of something other than the denial, produces a non-zero status and a
  green test. Mitigation: step 9a's brief requires the assertion to be
  on the *specific* failure -- killed by `SIGSYS`, or `EACCES` from the
  refused path -- and not merely on a non-zero exit; and the helper has a
  control mode, run with no layers, that must succeed at the same
  operation. The management session runs the helper by hand in both modes
  and pastes both outcomes into the execution notes rather than trusting
  the step's report.
* **The policy under test could drift from the policy shipped.** The
  whole value of these tests is that they exercise the real thing.
  Mitigation: the brief forbids copying `confine.rs` and requires a
  `#[path]` include or equivalent; the management session checks the
  helper's source for a second definition of any policy constant before
  committing.
* **A test-only binary could reach a package.** Mitigation: decision 3
  accepts the binary deliberately rather than feature-gating it, and the
  brief requires the packaging manifests to be read and quoted. The
  management session re-reads them itself; this repository's manifests
  have failed to track a source tree before.
* **Step 9b's fuzz targets could be registered in one place and not the
  other**, which produces a target that is never run and a plan that
  believes it is covered. Mitigation: the brief names both
  `src/fuzz/Cargo.toml` and `.github/workflows/coverage-fuzz.yml:241`,
  and the definition of done greps for each new target's name in both
  files.
* **Step 9d's conversion could quietly reduce coverage**, by generating
  fewer tests than there were fixtures. Mitigation: the done criterion
  counts the fixtures before and after and requires the numbers to match;
  and the brief requires a deliberate failure to be injected and the run
  output pasted, so the improvement is measured rather than asserted.
* **A new fault in step 9c could make an existing test flaky** rather
  than add a new one, because the per-request sequence changes how the
  fixture is constructed. Mitigation: the brief requires every existing
  caller to be untouched and the fixed-behaviour constructor to keep its
  behaviour; the definition of done runs the four remote suites and
  classifies the run with the integrity script.
* **`src/fetch/src/remote/tests.rs` is 1,628 lines, over the
  source-size ratchet's 1,500-line threshold**
  (`tools/source-size-ratchet.py`), carried by a baseline entry at
  `tools/source-size-baseline:28`. Mitigation: no step in this phase
  adds to that file -- new Rust tests go in `src/fetch/tests/`, new
  Python in `tests/` -- and raising a baseline entry is a deliberate
  hand edit, so a step that needs one must say so rather than do it
  silently.
* **Other sessions are live in this repository.** Worktrees exist for
  `multi-extent-vmdk-phase-11-convert`, `consistency-fixes-2026-12-12`
  and `retire-plans-2026-12-12`, and the last of those edits
  `docs/plans/index.md`. Mitigation: expect a conflict in the index row
  and rebase rather than reapply; the close-out commit is deliberately
  separate and small so re-resolving it is cheap.

## Definition of done

1. A test attempts an `openat` of a readable path under the Landlock
   layer and asserts it was refused with `EACCES`. Falsifiable: removing
   the Landlock layer from the helper's argv makes that test fail, and
   the execution notes quote both runs.
2. A test attempts a syscall outside the allowlist and asserts the
   process was killed by `SIGSYS`. Falsifiable: the assertion names the
   signal, not merely a non-zero status; and the control run with no
   layers completes the same syscall successfully.
3. A test attempts a `fork` and asserts `RLIMIT_NPROC 0` refused it.
4. The policy the helper applies is the shipped source. Falsifiable:
   `grep` finds exactly one definition of each policy constant and one
   `Confinement::apply` in `src/fetch/`, and the helper's source contains
   neither a copy of `confine.rs` nor a redefinition of a layer name.
5. The denial tests fail, rather than skip, on a kernel that has the
   feature: `INSTAR_REQUIRE_LANDLOCK=1 INSTAR_REQUIRE_SECCOMP=1` is set
   for the run recorded in the execution notes, and the notes say which
   kernel it was.
6. A test-only binary is not packaged. Falsifiable: the packaging
   manifests are quoted in the execution notes, and the quote shows
   either that they enumerate binaries and do not name this one, or that
   they do not enumerate binaries at all.
7. Two new fuzz targets exist, one for `parse_http_url` and one for the
   address classifier. Falsifiable: each target's name appears in both
   `src/fuzz/Cargo.toml` and `.github/workflows/coverage-fuzz.yml`, and
   the greps are quoted.
8. The address-classifier target asserts a property, not just the absence
   of a panic. Falsifiable: its source contains an assertion that an
   accepted address is not in a denied class, quoted in the notes.
9. Each new fuzz target has been run locally under `timeout` and its
   iteration count is recorded. A crash is filed as an issue, with the
   number in the notes.
10. `compare` reporting a mid-read failure names the I/O error rather
    than saying no result was received, proven by a test that fails the
    server only after N requests. Falsifiable: the test exists, and the
    string "no result received" does not appear in its expected output.
11. That test also asserts a signed query is redacted on `compare`'s
    failure path: it drives a URL carrying `?sig=SUPERSECRET` and asserts
    `SUPERSECRET` is absent from the output.
12. The fixture serves a 416, a self-contradictory `Content-Range`, and a
    stall partway through a body, each with a test.
13. Every existing caller of `RangeServer` is unchanged. Falsifiable:
    `git diff` over `tests/` shows no edit to a `RangeServer(...)`
    construction outside the new tests.
14. No `subTest` loop remains in `tests/test_info_http.py` or
    `tests/test_scope_http.py`. Falsifiable: `grep -c subTest` returns 0
    for both.
15. The conversion did not lose a fixture: the count of generated tests
    equals the count of fixtures the loops covered, and both numbers are
    in the notes.
16. A deliberately failed fixture is named in the run output. Falsifiable:
    the before-and-after `stestr` lines are pasted in the execution
    notes, and the after line names the fixture and reports a correct
    test count.
17. Every `stestr` run reported in this phase is classified by
    `tools/ci/check-stestr-run.sh`, not by its totals block, and the
    classification is quoted.
18. `make test-rust` passes, `make instar` builds, `make lint` is clean
    and `pre-commit run --all-files` passes, each quoted with its exit
    status. `make test-ci` and `make test-integration` are **not** run on
    this host.
19. No landed code or documentation outside `docs/plans/` cites a plan,
    phase or step. Falsifiable:
    `git diff origin/develop...HEAD -- src/ docs/ tests/ tools/ ':!docs/plans'`
    over added lines, grepped for `PLAN-`, `[Pp]hase [0-9]` and
    `step 9[a-e]`, prints nothing.
20. No file under `docs/` outside `docs/plans/` gains a `file.rs:123`
    style reference, which the `docs-line-references` pre-commit hook
    forbids.

## Future work

* **Fuzz the fetcher-side header parsers.** `src/fetch/src/remote/headers.rs`
  parses `Content-Range`, `ETag` and `Last-Modified` from bytes the server
  chooses, and has no fuzz target. This phase left them unfuzzed on the
  ground that a bug there is cheap while the sandbox holds, and then measured
  whether it holds: Landlock refused an `openat` of a readable path with
  `errno=13`, seccomp killed a call outside the allowlist with signal 31 for
  both backends, and `RLIMIT_NPROC 0` refused a fork with `errno=11`, on kernel
  6.12.121+deb13-amd64, each with a control that succeeded with the layer
  removed and a test that failed, naming the layer, when the layer was removed.
  So the sandbox was measured to hold, and that is what keeps a bug in those
  parsers cheap: a memory-safety bug buys a process that can read only the
  bytes the attacker sent and cannot open a path, make a descriptor or fork.
  The ranking stands, and the target is still worth writing because it is
  cheap. The condition that reverses the ranking is a denial test going red or
  a layer becoming unavailable on a supported kernel, and in either case the
  parsers move from "worth doing one day" to "do before the next release".

## Execution notes

Implemented 2026-12-16 and 2026-12-17 AEDT, on branch
`http-input-phase-09-tests` cut from `develop` at `90796e3b`.

*The back brief's answers.* The operator chose a **separate test-only
crate** for the helper rather than a second `[[bin]]` in `instar-fetch`,
which supersedes decision 2's chosen shape and is corrected there. The
consequence is mechanical and worth stating: the crate is
`src/crates/confine-probe/`, a workspace member in `src/Cargo.toml` with
`publish = false`, and its binary carries `test = false`, because
building it under `cfg(test)` would compile the `mod tests` that
`confine.rs` ends with, which resolves beside the policy and needs
`instar-fetch`'s dev-dependencies. The driving test spawns it through
`env!("CARGO_BIN_EXE_confine-probe")`. The operator also chose to
convert the `subTest` loops in this phase rather than defer them, and
granted this phase permission to push and open the pull request.

*Step order.* 9a first. 9b ran alongside 9c, and 9d after 9c, because
the plan's claim that 9c and 9d may run in parallel is wrong: both write
`tests/test_info_http.py`. 9e ran last and alone, as the plan requires,
since decision 5 makes its Future work entry depend on 9a's result.

*Facts corrected at source, in this phase's plan and the master plan's
phase 9 section.*

* The allowlist is not eleven. It is per backend, measured plus a
  margin: `FILE_SOURCE_MEASURED` (11) with `FILE_SOURCE_MARGIN` (10) is
  21 calls for `Backend::File`, and `HTTP_SOURCE_MEASURED` (15) with
  `HTTP_SOURCE_MARGIN` (10) is 25 for `Backend::Remote`.
* The type is `Confinement`, with `parse` and `apply`, not `Policy`.
* This phase's central premise was partly false. The survey behind it
  grepped only `src/fetch/tests/` and `src/vmm/src/fetch/mod.rs`, and
  missed `src/fetch/src/confine/tests.rs`, which has asserted denial
  since phase 4. Its
  `the_syscall_policy_kills_every_call_that_reaches_past_what_it_was_handed`
  loops both backends over `socket`, `socketpair`, `connect`, `bind`,
  `openat` and a legacy `open`, asserting `Ended::Killed(libc::SIGSYS)`,
  with `without_the_syscall_policy_every_one_of_those_calls_succeeds` as
  its control; a Landlock denial is asserted as `EACCES`; and
  `a_call_made_through_another_abi_is_killed_whatever_its_number`
  covers i386 and x32. **This phase did not write the first denial
  test.** What it added is a denial test for `RLIMIT_NPROC 0` refusing a
  fork, which existed nowhere -- `grep -rn RLIMIT_NPROC src/` finds only
  the fetcher's `spawn.rs` and the new test -- and denial of all three
  layers proved in the single-threaded `exec`'d process the fetcher
  actually is.
* Decision 2 declined "fork inside the test harness" as liable to
  deadlock. That is the shape `confine/tests.rs` has used successfully
  for two phases. The `exec`'d helper is still the better evidence,
  because it removes the caveat rather than managing it, but the reason
  given for declining the alternative was wrong.

*Criterion 10, which turned out to be about a premise rather than a
message.* The criterion as written passes: `compare` names the I/O
error, and "no result received" is absent. What is disproved is the
surrounding claim that the generic arm was reachable and wanted fixing.
It is reached only when no result arrives at all; a flagged result
returns the failure that names the side and the offset first. A
`compare` whose source fails after eight good reads exits 4 with
"compare: reading the first image, <url, query redacted>, failed at
virtual offset 24117248 (0x1700000); the images were not compared".
Step 9c swept N = 1 to 30 across four failure modes without reaching the
generic arm, and the management session reproduced that independently.
Phase 8's comment on `input_read_failure_error` already said as much. No
message changed and `src/vmm/` is untouched by this phase. The generic
sentence that remains belongs to `check`, is issue #1041, and needs a
guest change.

*A defect the review found and fixed.* Step 9c moved the fixture's
behaviour lookup onto the handler instance but left `do_HEAD` reading
the class default, so a `HEAD` would answer with `BEHAVIOUR_CORRECT`
whatever the server was built with, and under keep-alive would inherit
the previous `GET`'s behaviour. instar issues no `HEAD`, so nothing was
red, but the fixture is shared. The management session fixed it and 9c's
own `test_a_head_does_not_consume_an_entry` pins the semantics. 9c also
left the new module out of `docs/testing/harness.md`, which the
`test-module-list` hook catches; the entry is the management session's.
The commit subject the step table gives 9b is fifty-one characters and
the hook enforces fifty, so it landed one word shorter.

*The one change to shipped code, and it is one line.* Sharing the policy
by `#[path]` turned out to need `src/fetch/src/confine.rs` to spell its
own test module's path. `rustfmt` follows the include and then resolves
the child `mod tests;` against the directory the `#[path]` string points
into, without pushing the module's own name onto it, so `make lint` died
with "failed to resolve mod `tests`:
.../crates/confine-probe/src/../../../fetch/src/tests.rs does not
exist". The declaration is now `#[path = "confine/tests.rs"]`, which
resolves to the same file it always did for the fetcher's own build and
to the right one for any includer. The alternative was to include the
policy with `include!`, which `rustfmt` does not follow; that hides the
problem at one includer instead of removing it, and it would have made
the probe's view of the policy a macro expansion rather than a module.

*Verification.* Measurements for the denial tests were taken on kernel
6.12.121+deb13-amd64: an `openat` of a readable path succeeds with no
layers and fails `errno=13` under Landlock; `getpid` succeeds with no
layers and is killed by signal 31 under seccomp, for both backends; a
`fork` succeeds with no layers and fails `errno=11` under
`RLIMIT_NPROC 0`. Removing each layer in turn made its test fail with a
message naming the layer. `INSTAR_REQUIRE_LANDLOCK=1
INSTAR_REQUIRE_SECCOMP=1 make test-rust` ran the whole workspace to 3836
passed, 0 failed, 3 ignored, the three ignored being pre-existing
doc-tests in `shared/src/lib.rs`; `tests/denials.rs` reported 3 of 3.
`fuzz_fetch_url` ran 2,896,195 iterations in 121 s and
`fuzz_fetch_address` 5,226,829, both clean, each falsified by a
deliberately wrong entry in the target's own oracle.
`tools/ci/check-fuzz-targets.sh` reports 47 targets agreeing across
`fuzz_targets/`, `src/fuzz/Cargo.toml` and the nightly workflow, with
both new targets in the fast tier. Every `stestr` run was classified
with `tools/ci/check-stestr-run.sh`.

*Attribution.* 9a and 9b ran on Claude Opus 5 at high effort, and 9c, 9d
and 9e on Claude Sonnet 5.5 at medium effort, as the step table
specifies. The corrections above, the `do_HEAD` fix, the `confine.rs`
path and these notes are the management session's, on Claude Opus 5.

## Back brief

Before any step runs, back brief the operator on the understanding of
this plan. Two points need an answer first, because both are cheap to
propose and expensive to redo:

1. **Decision 2's helper-binary shape.** A second `[[bin]]` in the
   `instar-fetch` package, always built, that applies the real policy and
   then deliberately violates it. The alternatives and why each was
   rejected are in decision 2; the one worth re-examining is whether a
   binary whose purpose is to violate the sandbox should live in that
   package at all, given the package is the untrusted half.
2. **Decision 6's scope.** Converting eight `subTest` loops is churn in
   tests three phases old, for a reporting improvement rather than a
   correctness one. It is in scope because the master plan put the
   decision here; whether it is worth doing now, or worth recording as a
   decision and deferring, is the operator's call.

Steps 9a and 9b can then run in parallel with 9c and 9d; 9e runs last,
because decision 5 makes its Future work entry depend on what 9a found.
