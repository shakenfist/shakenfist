# Phase 1: Build without X11

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository, and the ryll crates it
builds on, thoroughly. Read relevant source files, understand
existing patterns (the platform traits for capture, input and
display control, the channel handlers, how wire types are read and
written through ryll's `shakenfist-spice-protocol`), and ground
your answers in what the code actually does today. Do not
speculate about either codebase when you could read it instead.
Where a question touches on external concepts (cargo features and
their polarity, clap's derive API, rustix, Linux and unix
portability), research as needed to give a confident answer. Flag
any uncertainty explicitly rather than guessing.

Andris is a SPICE *server*. Consult `ARCHITECTURE.md` for the
shape of the repository and its relationship to ryll and kerbside,
`AGENTS.md` for project conventions and invariants, and
[`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) for this
phase's place in its master plan. Andris is built with `make`,
which runs cargo inside a Docker devcontainer; cargo is never run
on the host.

This phase touches no SPICE code at all. Nothing in
`andris/src/server/` changes, no wire type moves, and no message
andris sends is added or removed. If a step finds itself editing
a channel handler, the step has gone wrong.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

The master plan's phase 1 asks for three things: gate
`platform/x11` and `x11rb` the way the qemu backend is gated,
replace the `/proc/self/status` read in `config.rs`, and reshape
the platform validation if open question 7 says it needs it.

### What the survey found

Surveyed 2026-12-13 against `origin/develop` at db5afd2. The
master plan was written on 2026-11-30 and has not been touched
since, so the drift below is thirteen days of unrelated work. The
false claims have been corrected at source, in
[`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) and in the
plan's row in [`index.md`](/components/andris/plans/index/), as the first commit of this
phase; they are recorded here so that a reader of this file does
not have to diff the master plan to see what changed.

**One premise is wrong, and it changes why this phase exists.**
The master plan says "a target without X11 headers cannot build
andris at all today". That is false: `x11rb` is pure Rust here.
`Cargo.lock` carries no `libxcb`, and x11rb's only dependencies
are `gethostname`, `rustix` and `x11rb-protocol`
(`Cargo.lock:2312-2323`). Nothing about the X11 backend stops
andris compiling for another target.

This does not retire the phase, it re-aims it. What the gate buys
is still worth having, and the master plan's own sentence for it
survives intact -- it is the difference between "andris is a
Linux program" and "andris has a Linux backend". Concretely:

- The seam stops being a claim and becomes a thing the compiler
  checks. `ARCHITECTURE.md:189-192` says the traits exist "so that a
  Wayland backend can be added later without restructuring". Today
  nothing tests that, and `lib.rs:43` imports `X11Platform`
  unconditionally, so a backend could grow a dependency on X11
  without anyone noticing.
- The test suite stops depending on a display in more places than
  anyone had counted (see below).
- The real non-Linux blockers become visible, because the X11
  backend currently hides them. Two were found: `lib.rs:37` uses
  `tokio::signal::unix` unconditionally, and the private-file
  check in `config.rs` is unix-only by construction.

**The claims as they stand today:**

| Claim in the master plan | Verdict | Where |
|---|---|---|
| `x11rb` and `platform/x11` compile unconditionally, no `cfg`, no feature gate | Confirmed | `andris/Cargo.toml:56`, `platform/mod.rs:66`, `lib.rs:43`; the only `[features]` entry is `qemu`, and there is no `default` |
| A target without X11 headers cannot build andris | **False** | x11rb is pure Rust; `Cargo.lock:2312-2323` |
| `config.rs:452-458` reads `/proc/self/status` | Drifted | That range is now the `X11` arm of `validate`. The read is `effective_uid()` at `config.rs:577-581`, parsed at `:585-592` |
| `install.rs` embeds the systemd unit | Confirmed | `install.rs:36`, `include_str!` of `packaging/systemd/andris@.service` |
| `build-andris-wheel-in-container.sh` builds a manylinux wheel | Confirmed | `--compatibility manylinux_2_28` at its line 44 |
| `ci.yml` is entirely `[self-hosted, ...]` Debian 13 | Drifted | All self-hosted, but four jobs are `[self-hosted, static]` and the rest split between `debian-13` and `debian-13-docker` |
| `release.yml` adds `ubuntu-latest` and `ubuntu-24.04-arm` | Confirmed | `release.yml:156` (aarch64 wheel), `:245` (`sign-tag`) |
| Outside `platform/`, only `lib.rs` and `config.rs` name X11 | Confirmed | The apparent hits in `server/keymap.rs:278` and `server/cursor.rs:173` are hex `0x11` literals. Two code sites sit in `platform/` but outside `platform/x11/`: `platform/mod.rs:66` and a test string at `:954` |
| 15 integration tests, only `x11.rs` needs a display | **Understated** | 15 files is right. `x11.rs` already self-skips, but `tests/cli.rs` is the larger breakage and `tests/pulse.rs` self-skips on its own variable |
| The seven traits are at `platform/mod.rs:578-760` | Drifted | `:579`, `:594`, `:620`, `:672`, `:694`, `:723`, `:853`; `Platform` at `:865-880`. The range is about `579-880` |
| Line counts: x11 6,235, qemu 3,230, synthetic 2,026, `clipboard.rs` 1,362 | All drifted | 6,527 / 4,554 / 2,277 / 1,509. `damage.rs` is unchanged at 1,296 |

**What the master plan did not mention, and this phase has to
handle:**

1. **The x11rb dev-dependency is not optional and cannot be.**
   `andris/Cargo.toml:150-153` carries `x11rb` with the `res`
   feature under `[dev-dependencies]`. Cargo has no optional
   dev-dependencies, so gating the normal dependency still leaves
   x11rb compiled for `cargo test`. The consequence that matters
   is not the build time: it is that `tests/x11.rs` would still
   compile and still `use andris::platform::x11::{...}`
   (`tests/x11.rs:42`), which under a gated build does not exist.
2. **`tests/cli.rs` is the real test breakage, not `tests/x11.rs`.**
   It spawns the real binary and depends on x11 being the default
   platform: `--display` at `:119` and `:228`, `DISPLAY=:99` at
   `:436`, and a probe of `/tmp/.X11-unix/X{n}` at `:75-82`. It
   tests wait-for-display, the absent-display exit status, and
   `--display` taking its value from `DISPLAY`. Its
   `--platform synthetic` cases at `:278` and `:298` are fine.
3. **`tests/x11.rs` already skips rather than breaks.**
   `tests/x11.rs:92-110` reads `ANDRIS_TEST_DISPLAY` and, when it
   is unset, prints a skip notice and returns `None`; with
   `ANDRIS_TEST_REQUIRED` set it panics instead (`:99-103`). So
   half of the master plan's definition of done is already true.
   What this phase adds is that the file must not *compile* with
   the backend gated out.
4. **Unit tests inside the crate name X11 too.**
   `config.rs:1028-1036` asserts `PlatformKind::X11` is the
   default; `config.rs:1268-1395` use a `parse_x11` helper;
   `lib.rs:438-548` build `PlatformConfig::X11`, and `lib.rs:466`
   reaches for `x11rb::errors::ConnectError` directly.
5. **The Makefile cannot express this build.** `FEATURES` only
   ever appends `--features X` (`Makefile:50-53`), and nothing
   passes `--no-default-features`. `make lint` ignores `FEATURES`
   altogether and hard-codes its second clippy run as
   `--features qemu` (`:267-270`).
6. **`rustix` is optional today, and the fix for `effective_uid`
   needs it unconditionally.** `Cargo.toml:98` pins it with the
   justification "the version x11rb already pulls in", which stops
   being true the moment x11rb is optional.
7. **A second `/proc` read exists, and it is already gated
   correctly.** `server/process.rs:13-62` reads `/proc/self/stat`
   and `/proc/self/status` for resident memory behind
   `#[cfg(target_os = "linux")]` with `None` fallbacks. This is
   the repository's own precedent, and the master plan does not
   cite it. It needs no change.
8. **The wheel's metadata claims X11.**
   `andris/pyproject.toml:28` and `:40` (the classifier
   `Environment :: X11 Applications`), and `Cargo.toml:3`. The
   default build and wheel must not change, so these stay.
9. **`tools/source-size-baseline` is a ratchet.** It has entries
   for `x11/clipboard.rs` (1509) and `tests/x11.rs` (1646). Any
   step that grows a tracked file past its entry fails until the
   entry is raised by hand.
10. **CI step order matters.** `scripts/wheel-smoke.sh --binary`
    runs against `target/debug/andris` and checks its exit status
    with no libpulse and no X server. A comment in `ci.yml` near
    `:205-213` says it must stay before the qemu step, whose build
    replaces the binary. A no-X11 test step replaces it too, so it
    goes after wheel-smoke for the same reason.

The survey found nothing wrong with the master plan's account of
the seam itself: the seven traits, the three that may be declined,
and the platform-independent `damage.rs`, `resize.rs` and
`input.rs` are all as described.

## Mission and problem statement

Make the X11 backend optional at compile time, so that the
platform seam is enforced by the compiler rather than asserted in
a document, and so that a build with no X11 backend compiles,
lints and passes its tests.

The deliverable is the gate and the proof, not a useful binary.
With `--no-default-features` and no `qemu`, the only platform left
is `synthetic`, so the resulting binary can serve a test pattern
and nothing else. That is the point: it demonstrates that nothing
outside `platform/x11/` needs X11, which is the premise every
later phase of the master plan rests on. Saying so plainly here is
cheaper than having a reviewer ask.

Two things this phase must not do. It must not change the default
build, the published wheel, or anything a current user sees -- the
gate is a default-on feature, and `cargo build` with no arguments
produces what it produces today. And it must not fix the other
portability blockers it uncovers: `tokio::signal::unix`, the
systemd unit, and the unix-only private-file check are recorded
under *Future work* and left alone.

## Open questions

The master plan's open question 7 -- "does `--display` survive?"
-- is this phase's to answer, and it is answered below in decision
D3 rather than left open: `--display` survives, but it stops being
a global flag and becomes one that exists only when the X11
backend is compiled in.

No question is left open for the implementer. Where a choice was
available, this plan makes it in *Decisions*; where a choice
belongs to Mikal, it is a gate in the *Back brief*.

## Decisions

**D1. The feature is `x11`, default-on.** `Cargo.toml` gains
`default = ["x11"]` and `x11 = ["dep:x11rb"]`, and `x11rb` becomes
`optional = true`.

This is the opposite polarity from `qemu`, which is opt-in with no
`default` table at all, and the master plan's phase-1 text asks
for the qemu pattern to be copied. Copying it literally would be
wrong: an opt-in `x11` feature would mean `cargo build` no longer
produces a working andris, which breaks every existing
invocation, the wheel, and `make e2e`. Default-on is the only
polarity that satisfies "the default build is unchanged", which is
a success criterion of the master plan. The *mechanism* is copied
from qemu -- an optional dependency, a feature that enables it,
and `#[cfg(feature = ...)]` on the module and its call sites. Only
the default differs.

**D2. With `x11` off, `--platform` has no default and must be
given.** Today `config.rs:171` is
`#[arg(long, value_enum, default_value_t = PlatformKind::X11)]`,
and `PlatformKind::X11` (`config.rs:77-78`) is one of the variants
being gated, so the default would name a variant that does not
exist. Three answers were available:

- Default to `synthetic` when x11 is compiled out. Rejected: a
  production binary whose default is a test pattern is a binary
  that can silently serve a moving gradient to a real client who
  forgot a flag. The failure is quiet and it reaches a user.
- Keep `x11` in the enum always and refuse it at run time.
  Rejected: it puts a flag in `--help` that cannot work, and it
  is exactly the "paper over it at the receiver" shape that
  `CLAUDE.md` says to avoid.
- Make the flag required when there is no sensible default.
  Chosen.

Mechanically this is one `cfg_attr`:
`#[cfg_attr(feature = "x11", arg(default_value_t = PlatformKind::X11))]`
beside the existing `#[arg(long, value_enum)]`. The default build
is unchanged, and a no-X11 build refuses to start without
`--platform`, which is both correct and self-documenting.

**D3. `--display` becomes X11-scoped.** This answers the master
plan's open question 7. The field at `config.rs:166-168` is global
today and reads the `DISPLAY` environment variable even under
`--platform synthetic`, which is already slightly wrong: it is a
backend's option living in the shared argument struct. The whole
field, its `env = "DISPLAY"` binding, and the `PlatformConfig::X11
{ display }` variant go behind `#[cfg(feature = "x11")]`.

This is the correct fix rather than the small one, in the sense
`CLAUDE.md` asks for: the flag belongs to the backend that reads
it. It does mean `--display` disappears from `--help` on a no-X11
build, which is the intended outcome.

`--share-clipboard-secrets` gets the same treatment for the same
reason: `config.rs:498-504` already refuses it for any platform
but X11, so with X11 gone its only consumer is gone. Gate the flag
rather than keeping a flag that is always refused.

**D4. `effective_uid()` becomes `rustix::process::geteuid()`, and
`rustix` becomes a non-optional dependency.** The current
implementation (`config.rs:575-592`) reads and parses
`/proc/self/status`, and its own comment gives the motive: "this
needs no new dependency, nor an `unsafe` call to libc's
`geteuid`". Both halves of that motive still bind. `libc::geteuid`
is out, because the crate is `#![deny(unsafe_code)]` outside three
named modules. `rustix::process::geteuid()` is safe, needs no new
crate in the tree -- rustix is already there -- and works beyond
Linux.

The `cfg(target_os = "linux")` treatment that `server/process.rs`
uses is deliberately *not* copied here. That precedent works
because resident memory has a sensible absent value, `None`. The
effective uid does not: it feeds a security check that refuses a
world-readable ticket file (`config.rs:541`,
`install.rs:30`/`:559`), and a check that cannot find out who it
is running as must not quietly pass.

The cost is that `rustix` moves out of the optional block, and the
comment at `Cargo.toml:98` justifying its pin as "the version
x11rb already pulls in" has to be rewritten, because that
justification evaporates when x11rb becomes optional. Pin to the
same version it resolves to today so the default dependency tree
does not move.

**D5. `tests/x11.rs` is excluded with `required-features`, not
`#![cfg]`.** Add to `Cargo.toml`:

```toml
[[test]]
name = "x11"
required-features = ["x11"]
```

A `#![cfg(feature = "x11")]` at the top of the file would also
work, but `required-features` keeps the reason in the manifest
where a reader looking for "what does this feature change" will
find it, and it leaves `make e2e`'s explicit
`cargo test --no-run --test x11` working unchanged on the default
build. The x11rb dev-dependency still compiles under
`--no-default-features`, because cargo has no optional
dev-dependencies. That is a wart, not a problem -- x11rb is pure
Rust and builds anywhere -- and it is recorded under *Future
work* rather than worked around.

**D6. `tests/cli.rs` is split, not gated wholesale.** Its
display-dependent cases move behind `#[cfg(feature = "x11")]`
individually; the `--platform synthetic` cases and everything
testing ticket files, TLS validation and exit codes stay
unconditional. Gating the whole file would lose real coverage of
the no-X11 build, which is the one thing this phase is trying to
gain.

**D7. The Makefile gets a composable knob, not a bespoke target.**
`NO_DEFAULT_FEATURES`, alongside the existing `FEATURES`:

```make
CARGO_NO_DEFAULT := $(if $(strip $(NO_DEFAULT_FEATURES)),--no-default-features)
```

applied wherever `CARGO_FEATURES` already is -- `build`
(`:250`), `release` (`:256`) and `test` (`:263`). A dedicated
`test-no-x11` target was rejected because the same knob is wanted
for `build` and for clippy, and three targets would drift. `make
lint` additionally gains a third clippy run,
`--no-default-features`, beside the existing default and
`--features qemu` runs; `lint` continues to ignore `FEATURES`, so
the new run is spelled out there rather than parameterised.

**D8. The documentation lands in `docs/running.md`, modelled on
the qemu paragraph.** `docs/running.md:210-212` is how this
repository already documents a cargo feature, so the no-X11 build
is documented the same way and in the same place.
`ARCHITECTURE.md` gains a clause on the X11 row of its component
table and on the platform-seams commitment, because a backend
being compile-time optional is a fact about the shape of the
system. `AGENTS.md` gains one line beside its existing qemu
sentence, because "how to build without the default backend" is a
convention an agent cannot infer from the code. `README.md:24`
stays exactly as it is: it describes what andris serves, which
this phase does not change.

## Execution

Steps run in order; 1d assumes 1c has landed, because which tests
compile depends on which flags exist. Each step is one commit.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | Make the X11 backend a default-on cargo feature. In `andris/Cargo.toml`: change the `x11rb` dependency at line 56 to `optional = true` keeping its existing feature list (`damage`, `randr`, `shm`, `xfixes`, `xkb`, `xtest`) and its version `0.14`; add to the `[features]` table at line 77, which currently holds only `qemu`, both `default = ["x11"]` and `x11 = ["dep:x11rb"]`. Mirror the comment style of the existing qemu feature comment above it, saying that x11 is default-on because the default build and the published wheel must not change. Add a `[[test]]` section with `name = "x11"` and `required-features = ["x11"]`. In `andris/src/platform/mod.rs`, line 66 is a bare `pub mod x11;` -- put `#[cfg(feature = "x11")]` on it, copying the form used for qemu at `:62-63` exactly. Do not touch `lib.rs` or `config.rs` in this step; the build will not compile until 1c, which is expected and fine -- verify only that `cargo build` with default features still works (`make build`). The crate is `#![deny(unsafe_code)]` outside three named modules; add no `unsafe`. |
| 1b | medium | sonnet | none | Replace andris's `/proc/self/status` read for the effective uid with rustix. In `andris/src/config.rs:575-592`, `effective_uid()` reads `/proc/self/status` and `parse_effective_uid()` takes the second whitespace field of the `Uid:` line; its doc comment explains the motive as avoiding both a new dependency and an `unsafe` libc call. Replace the body with `rustix::process::geteuid()`, converting to the `u32` the signature returns (rustix returns a `Uid`; use its `as_raw()`), keep the function's signature and its `Result` so callers at `config.rs:541` and `andris/src/install.rs:30` and `:559` need no change, delete `parse_effective_uid` and its unit tests at `config.rs:917-949`, and rewrite the doc comment to say why rustix rather than `/proc` -- it is safe code, so it holds under `#![deny(unsafe_code)]`, and it is not Linux-only. In `andris/Cargo.toml`, `rustix` is currently optional inside the qemu block near line 98 with the comment "the version x11rb already pulls in"; move it to the non-optional `[dependencies]` list, keep the exact version it resolves to today so `Cargo.lock` does not move for the default build, keep the `net` feature that qemu needs, remove it from the `qemu = [...]` feature list's `dep:rustix` entry only if it is no longer optional (an optional-turned-required dependency must not stay in a feature list), and rewrite the pin comment since x11rb is becoming optional and can no longer justify it. Run `make test` and confirm `Cargo.lock` shows no version changes for the default build. Do not touch `andris/src/server/process.rs`, whose separate `/proc` reads are already correctly gated behind `#[cfg(target_os = "linux")]` and are out of scope. |
| 1c | high | opus | none | Gate every X11 reference outside `platform/` so the crate compiles with and without the `x11` feature that step 1a added. This is the judgement-heavy step; the full inventory is below and you should not need to search for more. In `andris/src/config.rs`: gate `PlatformKind::X11` (`:77-78`) and `PlatformConfig::X11 { display }` (`:263-264`) with `#[cfg(feature = "x11")]`, copying the form used for the `Qemu` variants at `:83` and `:268`. Change the `platform` field at `:171` from `#[arg(long, value_enum, default_value_t = PlatformKind::X11)]` to an ungated `#[arg(long, value_enum)]` plus `#[cfg_attr(feature = "x11", arg(default_value_t = PlatformKind::X11))]`, so that with the feature off `--platform` is required rather than defaulting to a variant that does not exist -- this is decision D2 and the reasoning is in the plan. Gate the whole `display` field including its `env = "DISPLAY"` binding (`:166-168`) and the `share_clipboard_secrets` field (`:243-249`), which has no consumer without X11 since `:498-504` already refuses it for every other platform. Gate the X11 arms of the audio match (`:407-419`), the X11 arm of the platform match (`:451-458`), and the secrets check in `Args::clipboard` (`:492-504`). The three error messages that name x11 as the remedy are at `:416-419`, `:453-457` and `:499-503`; the first, which tells a synthetic user to "use --platform x11", must still make sense when x11 does not exist, so make that arm's message cfg-dependent or reword it to not name a platform. In `andris/src/lib.rs`: gate the `use platform::x11::{self, X11Options, X11Platform}` at `:43`, the `x11::DISPLAY_POLL` sleep at `:199`, the `PlatformConfig::X11` arm of `announce_desktop` at `:218`, `display_to_wait_for` at `:230-236`, `x11_options` and its doc at `:240-256`, and the `X11Platform::connect_with` arm of `open_platform` at `:268-270`; the doc comment at `:135-136` links `platform::x11::display_absent` and `local_display` with intra-doc links that will not resolve with the feature off, so make the comment cfg-dependent or reword it without the links. Leave every unit test in these two files alone -- step 1d handles tests. Verify with `make build`, `make test`, `make build NO_DEFAULT_FEATURES=1` and `make lint`, but note that the Makefile knob does not exist until step 1e, so for this step use the container invocation the Makefile uses, with `--no-default-features` added, and say in the commit message that the Makefile support follows. The crate forbids `unwrap()` in production code and `unsafe` outside three named modules; neither should be needed here. |
| 1d | high | sonnet | none | Make andris's test suite compile and pass both with and without the `x11` feature. Four sites, all inventoried. (i) `andris/tests/cli.rs` is the main job: it spawns the real binary and assumes x11 is the default platform. Put `#[cfg(feature = "x11")]` on the individual tests that need it -- those using `--display` at `:119` and `:228`, the one setting `DISPLAY=:99` at `:436`, and whatever uses the `/tmp/.X11-unix/X{n}` socket probe helper at `:75-82` (gate the helper too if nothing else calls it) -- and leave everything else unconditional, including the `--platform synthetic` tests at `:278` and `:298` and all the ticket-file, TLS and exit-code tests. Read each test before deciding: the criterion is whether it needs an X display or the x11 platform to exist, not whether the word display appears. Do not gate the whole file. (ii) `andris/src/config.rs:1028-1036` is `x11_needs_a_display`, which asserts x11 is the default; `:1268-1395` use a `parse_x11` helper; `:1008` iterates `["x11", "synthetic"]`; `:1220` also refers to x11. Gate the x11-specific tests and helper, and for the loop at `:1008` either gate the x11 element or split the test. (iii) `andris/src/lib.rs:438-548`: `:466` constructs `x11rb::errors::ConnectError::IoError` directly, `:472` and `:482` build `PlatformConfig::X11`, `:500` asserts on a message string, and `:525-548` is `every_clipboard_configuration_reaches_the_x11_backend`. Gate these. (iv) `andris/tests/x11.rs` needs no change -- step 1a's `required-features` excludes it, and its existing `ANDRIS_TEST_DISPLAY` skip at `:92-110` stays as it is. Verify both `make test` and a no-default-features test run pass, and that the no-X11 run reports fewer tests rather than zero. `tools/source-size-baseline` is a ratchet with entries for `tests/x11.rs` (1646) and others; if a file you edit grows past its entry, raise the entry by hand and say so in the commit message. |
| 1e | medium | sonnet | none | Teach the build and CI about the no-X11 build, and document it. In `Makefile`: beside `FEATURES ?=` and `CARGO_FEATURES` at `:50-53`, add `NO_DEFAULT_FEATURES ?=` and `CARGO_NO_DEFAULT := $(if $(strip $(NO_DEFAULT_FEATURES)),--no-default-features)`, and pass `$(CARGO_NO_DEFAULT)` everywhere `$(CARGO_FEATURES)` is already passed: `build` (`:250`), `release` (`:256`) and `test` (`:263`). In the `lint` target (`:267-270`), which deliberately ignores `FEATURES` and hard-codes a second clippy run with `--features qemu`, add a third hard-coded run with `--no-default-features`, keeping `-D warnings` and `--all-targets` as the others have. In `.github/workflows/ci.yml`, the `build-test` job has a `make test FEATURES=qemu` step at `:215-217` and `merge-build` has the same at `:352-354`; add an equivalent `make test NO_DEFAULT_FEATURES=1` step to both. Placement matters: a comment near `:205-213` says the `scripts/wheel-smoke.sh --binary` step must stay before the qemu step because that build replaces `target/debug/andris`, and a no-X11 build replaces it for the same reason, so put the new step after wheel-smoke, beside the qemu step. The CI job tables in `docs/development.md:706` and `:725` mirror these steps and must gain the new line too, as must the make-target and FEATURES documentation at `docs/development.md:31` and `:528`. Add a short subsection to `docs/running.md` on building without the X11 backend, modelled closely on the qemu feature paragraph at `:210-212` -- say that the default build includes X11, that `--no-default-features` omits it, that such a build has only the synthetic platform unless `--features qemu` is also given, and that `--platform` is then required because there is no default; also update the `--platform` and `--display` rows of the options table at `:57-58` to say that `--display` exists only in a build with the X11 backend. In `ARCHITECTURE.md`, add a clause to the X11 platform row of the component table (`:36`) saying it is behind the default-on `x11` feature, and a clause to the platform-seams design commitment at `:189-192` saying the seam is now enforced at compile time. In `AGENTS.md`, add one sentence beside the existing qemu feature sentence in "What andris is". Do not touch `README.md`, `andris/pyproject.toml` or the crate description: they describe what andris serves, which has not changed. `AGENTS.md` forbids citing plan phase numbers outside `docs/plans/`, so describe the build, not the phase. Docs links inside `docs/` must resolve within `docs/`; links outside it need absolute `https://github.com/shakenfist/andris/blob/develop/...` URLs. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| A `cfg` is missed and the no-X11 build breaks only in CI, after the phase has landed | Step 1e adds the `make test NO_DEFAULT_FEATURES=1` lane to both `build-test` and `merge-build`, so the build is exercised on every pull request and every merge-queue run from this phase onward, not just once. The management session runs the five-command matrix in the definition of done before proposing the final commit |
| Gating changes the default build by accident -- a dependency version moves, a flag disappears from `--help` | `Cargo.lock` must show no change for the default build, which step 1b verifies explicitly and the management session re-checks with `git diff Cargo.lock`. The wheel is built and smoke-tested in CI by the existing `wheel` job and `scripts/wheel-smoke.sh`, unchanged |
| Over-gating `tests/cli.rs` silently drops coverage of things that have nothing to do with X11 | Step 1d is briefed to gate individual tests and told not to gate the file. The management session diffs the test count of a default `make test` before and after, and the no-X11 run must report fewer tests rather than zero |
| The `rustix` promotion pulls a different version into the default tree | Step 1b pins the version that resolves today and checks `Cargo.lock`. `cargo deny`'s `[graph] targets` are linux x86_64 and aarch64 only (`deny.toml:1-5`), so the default tree stays within what the existing supply-chain lanes check |
| `--platform` becoming required on a no-X11 build surprises someone later | It is documented in `docs/running.md` by step 1e, and no shipped artefact is affected: the wheel and the default build keep their x11 default |
| The phase quietly grows into fixing the other portability blockers | `tokio::signal::unix`, the systemd unit and the unix-only private-file check are named in *Future work* with the reason they are out of scope. A step that edits `install.rs` beyond `effective_uid`'s caller has left its brief |

## Definition of done

Falsifiable, and all five commands are runnable:

1. `make build` and `make test` pass, and `git diff Cargo.lock`
   shows no version change for the default build.
2. `make build NO_DEFAULT_FEATURES=1` and
   `make test NO_DEFAULT_FEATURES=1` pass, and the latter reports
   a smaller test count than the default run rather than zero
   tests.
3. `make test NO_DEFAULT_FEATURES=1 FEATURES=qemu` passes, which
   proves the two gates are independent rather than accidentally
   coupled.
4. `make lint` passes, and its output shows three clippy runs:
   default, `--features qemu`, and `--no-default-features`.
5. `pre-commit run --all-files` passes.
6. `tests/x11.rs` is excluded by `required-features` on a no-X11
   build, and still runs -- and still self-skips without
   `ANDRIS_TEST_DISPLAY` -- on the default build. `make e2e`'s
   `cargo test --no-run --test x11` is unaffected.
7. `andris --help` on the default build lists `--display` and
   defaults `--platform` to `x11`, exactly as it does today;
   on a no-X11 build it lists no `--display` and requires
   `--platform`.
8. No page of documentation states that andris cannot be built
   without X11, and `docs/running.md` says how to do it.
9. `rg -n 'proc/self/status' andris/src` returns only
   `server/process.rs`.

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

### Planning effort

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

!!! note "In this project"

    Phases that turn on SPICE protocol semantics, concurrency, flow
    control or encoding heuristics, or that change ryll's shared
    crates, should be planned at high effort. Phases that follow an
    established pattern -- packaging, CI, a further implementation
    of an existing platform trait -- can be planned at medium
    effort.

The master plan allots this phase medium planning effort. It was
planned at high effort instead, because the survey turned the
phase from a mechanical gate into one with a wrong premise and
three choices to make -- the feature's polarity, what `--platform`
defaults to when its default is compiled out, and whether
`--display` stays a global flag. Reviewing it needs no more than
medium effort: the decisions are stated with their reasoning, and
the step briefs are inventories rather than judgement.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

!!! note "In this project"

    A worked brief for this codebase: instead of "handle keyboard
    input", write "in andris's inputs channel handler, read
    `KEY_DOWN` and `KEY_UP` with the readers in ryll's
    `shakenfist-spice-protocol`, map the PC scancode to an X
    keycode, and inject it through the XTEST extension using
    `x11rb`. For how a server treats key repeat and modifier
    state, read `server/inputs-channel.cpp` in
    `/srv/src-reference/spice/spice/` -- for behaviour only; do
    not translate its code."

One thing to watch across every step of this phase: a sub-agent
asked to make a build compile will reach for the shortest path,
and the shortest path here is often to delete a test or to widen
a `cfg` to a whole file. Both lose coverage silently. The briefs
say so where it matters, and the review checklist below checks
it.

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

Only step 1c gets opus. It is the one step whose output is a
design -- which flags exist in which build -- rather than an
inventory to work through, and a wrong `cfg` there produces a
binary that compiles and then refuses a flag a user expects. The
other four steps are inventories with line numbers, which is
what sonnet is for.

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

!!! note "In this project"

    The project-specific checks referred to above are:

    - [ ] `pre-commit run --all-files` passes.
    - [ ] `make lint` and `make test` pass (cargo runs in Docker,
          never on the host).
    - [ ] Andris emits no SPICE message type absent from ryll's
          `logging::message_names` tables.
    - [ ] No code was translated from x11spice or spice-server.

For this phase specifically:

- [ ] `git diff Cargo.lock` is empty for the default build, or
      every line of it is explained in the commit message.
- [ ] No test was deleted. Tests that moved behind a `cfg` are
      counted: the default `make test` reports the same number of
      tests as it did on `develop`.
- [ ] No `cfg` was applied to a whole test file except
      `tests/x11.rs`, which is excluded by `required-features`
      instead.
- [ ] `andris --help` on the default build is unchanged, compared
      against the same command on `develop`.
- [ ] The two SPICE checks above are confirmed by inspection
      rather than by test: this phase touches no `server/` file,
      so a diff that includes one has gone wrong.

## Administration and logistics

### Success criteria

We will know when this phase has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files`.
* `make lint` (rustfmt, and clippy with `-D warnings`) and
  `make test` pass. Cargo runs inside Docker, never on the host.
* Every item of the *Definition of done* above holds.
* The default build, the published wheel and `andris --help` are
  unchanged, and `Cargo.lock` does not move for the default
  dependency tree.
* New code follows existing patterns: the feature gate copies the
  mechanism of the `qemu` feature, and the uid read follows the
  crate's no-`unsafe` rule.
* Documentation in `docs/` describes how to build without the X11
  backend.
* `ARCHITECTURE.md` records that the backend is compile-time
  optional, because that is a fact about the shape of the system,
  and `AGENTS.md` gains the one sentence an agent needs to build
  it.
* No SPICE message type andris sends has changed, which for this
  phase is checked by the absence of any `andris/src/server/`
  file in the diff.
* No code was translated from x11spice or spice-server.

### Documentation index maintenance

This phase's row in the *Master plans* table of
[`index.md`](/components/andris/plans/index/) links this file and reaches `Complete` when
the work has merged and the definition of done holds. The master
plan's own Execution table carries the same status. Neither
reaches `Complete` for the plan as a whole until the push-audit
phase and every finding it raises have.

### Future work

Found while surveying, deliberately out of scope, and worth
keeping:

- **`tokio::signal::unix` is unconditional.** `lib.rs:37` imports
  `Signal`, `SignalKind` and `signal` from it with no `cfg`. It is
  a real blocker for a Windows build and it has nothing to do with
  X11, so gating it belongs to whichever phase first targets
  Windows. A no-X11 Linux build does not exercise it.
- **The private-file check is unix-only by construction.**
  `config.rs:7` and `:526-541` use `MetadataExt`, `OpenOptionsExt`
  and unix mode bits to refuse a world-readable ticket. After this
  phase the only Linux-specific part is gone, but the check is
  still unix-only, and macOS and Windows want different answers.
- **`install.rs` is systemd-shaped.** The unit template, the
  directory modes and the symlink handling are Linux-only. launchd
  and the Windows service manager are a different shape.
- **The x11rb dev-dependency still compiles under
  `--no-default-features`,** because cargo has no optional
  dev-dependencies. Harmless -- x11rb is pure Rust -- but it means
  a no-X11 `cargo test` is not quite a no-x11rb build. A
  `[[test]]`-only dependency would need the test moved into its
  own crate, which is not worth it today.
- **The wheel's metadata still claims X11.**
  `andris/pyproject.toml:28` and the `Environment :: X11
  Applications` classifier at `:40`, plus the crate description at
  `Cargo.toml:3` and `README.md`. Correct while X11 is the only
  shipped backend; the phase that ships a second one revisits
  them.
- **#15, splitting the X11 clipboard thread's module,** is carried
  in the master plan's own *Future work* and is untouched here.

### Bugs fixed during this work

None expected: this phase moves code behind feature gates and
replaces one implementation of `effective_uid` with another, and
neither is a bug fix.

One thing found during the survey is worth recording even though
it is not a bug: the master plan's claim that andris cannot be
built without X11 headers was wrong, because x11rb is pure Rust.
That has been corrected in the master plan as this phase's first
commit, and the phase's justification restated accordingly.

The open issue list was scanned on 2026-11-30 for the master plan
and none of the then-14 open issues was a portability bug; that
has not been re-scanned for this phase, because nothing in this
phase's scope would close one.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

Two gates in particular, both cheap to ask and expensive to
redo:

1. **Before step 1b**, confirm that promoting `rustix` to a
   non-optional dependency is acceptable. It is the one change in
   this phase that touches the default dependency tree, and the
   alternative -- keeping the `/proc` read behind
   `#[cfg(target_os = "linux")]` -- is cheaper but leaves a
   security check with no answer on any other platform. The plan
   chooses rustix; Mikal may prefer to defer the whole question to
   the phase that first builds for a non-Linux target.
2. **Before step 1c**, confirm decision D2, that `--platform`
   becomes a required flag when the X11 backend is compiled out,
   and decision D3, that `--display` disappears from that build's
   `--help`. These are the phase's only user-visible choices. They
   affect no shipped artefact today, but they set the shape every
   later backend inherits, and reversing them after three more
   backends exist would be a much larger edit.
