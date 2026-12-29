# Registry Proxy: Future Work and Known Issues

Status: Complete. Written 2026-06-20 as the follow-up list for
[PLAN-registry-proxy.md](https://github.com/shakenfist/occystrap/blob/f1157cfab66d9fb22b4ba8847304788c9b7b1b2f/docs/plans/PLAN-registry-proxy.md), and left in the
repository root until 2026-12-01, when it was moved here and
registered. The pull-through proxy and `--layer-cache` have since
shipped, the `mix_stderr` known issue has been handled in the
tests, and HEAD-based cache invalidation and the layer cache unit
tests landed in phase 1 on 2026-12-02. The pull-through functional
tests landed in phase 2 on 2026-12-04, which also fixed the
truncated-body bug they found. Every work item of this plan has now
shipped, and the push audit over both landings ran on 2026-12-04. Its
findings were filed as issues #222 to #228, and the follow-up pull
request this sentence was edited in resolved six of them and declined
the rest in writing -- see *Findings resolution* below, which is where
to look for what happened to each one. This
document predates `PLAN-TEMPLATE.md`, so it does not carry the
Prompt, Situation and Mission sections a new plan would; it has
since acquired the Execution table those conventions require.

On 2026-12-02 this document was surveyed against the tree and
several of its claims were found stale or wrong. They have been
corrected in place rather than left for the next reader to trip
over, and each correction below says what it previously claimed.
The most consequential: the original design for cache invalidation
compared the wrong two digests, and would have disabled the cache
it was meant to validate.

On 2026-12-03 the surviving section -- *3. Functional Tests* -- was
surveyed in turn while planning phase 2, and most of its detail did
not hold either. Its test code placed a group-level option where
Click rejects it, assumed an ephemeral port the proxy has no way to
report, specified a cache-hit test that asserts nothing, and shared
one downstream tag between five tests that CI runs concurrently.
That section now records what it got wrong and defers to phase 2.
Both surveys found the same pattern: the plan was written before
the code and reads as though it were written after.

## Known Issues

### CliRunner mix_stderr in tests

Click 8.0 and 8.1 default `CliRunner(mix_stderr=True)`, which
mixes stderr (logging) into `result.output` and `result.stdout`.
Tests that parse JSON from `result.stdout` after real (non-mocked)
I/O will fail if the command produces log output.

**Corrected 2026-12-02.** This section previously said to pass
`CliRunner(mix_stderr=False)`. Click 8.2 removed the `mix_stderr`
parameter altogether -- stderr is separate by default -- so that
advice raises `TypeError` on a current Click, and `pyproject.toml`
pins only `click>=7.1.1`, which permits both. The repository's
actual convention is a `_make_cli_runner()` helper that tries the
keyword and falls back:

```python
def _make_cli_runner():
    try:
        return CliRunner(mix_stderr=False)
    except TypeError:
        return CliRunner()
```

See `occystrap/tests/test_check.py:22-31` and
`occystrap/tests/test_quay.py:480-487`. Any new test that
exercises real I/O and parses JSON from stdout should use that
helper rather than constructing a `CliRunner` directly.

## Planned Work

### 1. Cache Invalidation (HEAD-based freshness)

#### Design

**Rewritten 2026-12-02. The original design did not work.** It
said: "On a downstream cache hit, HEAD the upstream manifest to
compare `Docker-Content-Digest`. If the digest differs, treat as a
cache miss and re-fetch/re-filter/re-push."

That compares two unrelated values. The downstream registry never
holds the upstream bytes: `RegistryWriter` builds a fresh manifest
dict and serialises it with
`json.dumps(manifest, separators=(',', ':'))`
(`occystrap/outputs/registry.py:539-550`), always as Docker
manifest V2. So the downstream digest differs from the upstream
digest whenever the upstream is OCI, whenever the upstream is
multi-arch (resolved to a single platform by
`occystrap/inputs/registry.py:171-261`), whenever a filter changes
a layer or config digest, and in practice whenever upstream
serialises its JSON differently. The check would have reported
stale on effectively every request, re-fetching every image every
time.

The correct comparison is against **the upstream digest recorded
when the cache was filled**. Capturing it means retaining
`Docker-Content-Digest` in `occystrap/inputs/registry.py`, whose
`get_manifest()` currently reads the response body and discards
that header. For a multi-arch image the digest to keep is the
index digest from the response to the tag, not the platform
manifest fetched afterwards -- a later HEAD on the tag returns the
index digest, so keeping the platform digest would compare two
different things and report stale forever.

The check must also cover `_handle_head_manifest`
(`occystrap/proxy.py:1154-1205`), which this section did not
previously mention. That handler serves downstream
unconditionally, and a Docker client HEADs a manifest before
pulling and stops if the digest matches what it already holds --
so a GET-only freshness check never runs for the commonest case.

The full design -- where the freshness state lives, and why an
absent record is treated as stale -- is in phase 1:
[PLAN-registry-proxy-future-phase-01-freshness.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-01-freshness/).

New CLI option: `--upstream-check-interval N` (default 0 = check
every request). When N > 0, skip the HEAD check if the last
check for that repo:tag was < N seconds ago.

#### Implementation notes

The implementation, including the restructuring the two cache-hit
branches of `_handle_pull_manifest` need and the re-processing path
`_handle_head_manifest` needs, is planned in phase 1:
[PLAN-registry-proxy-future-phase-01-freshness.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-01-freshness/).

This section previously carried pseudo-code for
`_ProxyState.__init__`, `_get_upstream_image`,
`_upstream_manifest_url`, `_check_upstream_freshness` and a patch
to `_handle_pull_manifest`. It was removed on 2026-12-02: it
implemented the broken digest comparison described above, and it
had drifted from the real signatures in `occystrap/proxy.py`.

Two constraints it did not anticipate:

* `occystrap/proxy.py` was 1400 lines against the 1500-line
  `source-size-ratchet` threshold when this was written, and
  carried 9 of the 10 `LOG.info` calls
  `tools/check-log-levels.sh` permits. The freshness logic does
  not fit there, which is why `occystrap/proxy_freshness.py`
  exists. The file is now 1520 lines, over the threshold, with a
  hand-raised baseline entry: phase 2's review round took it
  across, and phase 3 audits that.
* The upstream HEAD must send the same four manifest media types
  `Image.get_manifest()` sends
  (`occystrap/inputs/registry.py:191-199`). A narrower `Accept`
  header can make a registry answer with a different manifest, and
  so a different digest, producing a permanent false-stale on
  every multi-arch image.

#### Unit tests

`occystrap/tests/test_proxy.py` is pinned at its exact current
length by `tools/source-size-baseline`, so these tests cannot be
added to it, as this section previously assumed.

- **test_freshness_check_serves_when_fresh**: Downstream hit,
  upstream HEAD returns the recorded digest -> serve from cache
- **test_freshness_check_refetches_when_stale**: Downstream hit,
  upstream HEAD returns a different digest -> re-fetch from
  upstream, increment `pull_cache_stale`
- **test_freshness_check_interval_skips**: With interval=60, a
  second request within 60s skips the upstream HEAD
- **test_freshness_check_upstream_failure_serves_cache**:
  Upstream HEAD raises -> serve cached (graceful degradation)
- **test_freshness_check_no_record_is_stale**: No recorded
  upstream digest -> treated as stale
- **test_head_manifest_does_not_serve_stale**: A HEAD whose
  upstream digest has changed must not serve the downstream answer

### 2. Layer Cache Unit Tests

#### Layer cache test classes, in `test_proxy_layer_cache.py`

**Corrected 2026-12-04.** This heading read "Test class:
`TestLayerCacheProxy` (in `test_proxy.py`)", which contradicted
the paragraph eighteen lines above it: `tools/source-size-baseline`
pins `test_proxy.py` at its exact length, so these tests could not
go there and did not. The test names below are the plan's original
specification and do not map one to one onto what landed; read
`occystrap/tests/test_proxy_layer_cache.py` for what exists.

- **test_layer_cache_passed_to_pipeline**: Push an image
  through the proxy. Mock `PipelineBuilder.build_output` to
  capture the `layer_cache` and `filters_hash` kwargs. Verify
  non-None layer_cache is passed when `state.layer_cache` set.

- **test_layer_cache_not_passed_without_config**: When
  `state.layer_cache` is None, verify `build_output` receives
  `layer_cache=None`.

- **test_filters_hash_computed**: Push with filters set **and a
  layer cache configured**. Verify `filters_hash` passed to
  `build_output` is a 16 character hex digest (not 'none').
  `_compute_filters_hash` truncates the sha256 to 16 characters;
  this section previously said the full digest.

- **test_filters_hash_none_without_layer_cache**: Push with
  filters set but **no** layer cache. Verify
  `filters_hash='none'`.

**Corrected 2026-12-02.** Those two tests previously read "push
with filters set" and "push without filters", which gets the
causation backwards: `_build_output_pipeline`
(`occystrap/proxy.py:785-825`) leaves `filters_hash` as `'none'`
unless `layer_cache is not None`, regardless of whether filters
are set. The first test would have failed as written, and the
second would have passed for the wrong reason. Note also that
patching `occystrap.proxy.PipelineBuilder` wholesale -- as
`TestBuildOutputPipeline` does -- replaces `_compute_filters_hash`
with a mock, so a test asserting a real sha256 must patch only
`build_output` or use `autospec`.

- **test_layer_cache_shared_across_images**: Push two images.
  Verify both calls to `build_output` receive the same
  `LayerCache` instance.

- **test_pull_through_uses_layer_cache**: Pull-through an
  image with layer_cache set. Mock
  `PipelineBuilder.build_output` to verify layer_cache is
  passed for pull path too.

### 3. Functional Tests

**Rewritten 2026-12-03.** This section was surveyed against the
tree at `b91b43e` while planning phase 2, and most of its detail
did not survive. The specification below is replaced by phase 2:
[PLAN-registry-proxy-future-phase-02-functional-tests.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-02-functional-tests/),
which carries the corrected tests and the reasoning. What follows
records what was wrong, so that the next reader does not
reconstruct it.

The shape of the work holds: a second, empty registry on port 5001
to act as the proxy's downstream cache, and a new
`deploy/occystrap_ci/tests/test_pull_through.py` with
`_start_proxy` / `_stop_proxy` helpers and five tests. The
`docker run -d -p 5001:5000 --restart=always --name
registry-downstream mirror.gcr.io/registry:2` line is correct as
written, including the image and flags, and `GET /v2/` is a sound
readiness probe (`occystrap/proxy.py:426-440`). There is no
existing proxy-starting helper to reuse, so those two are
genuinely new, and a subprocess is required rather than an
in-process server, because `run_proxy` installs signal handlers
(`occystrap/proxy.py:1387-1396`) and `signal.signal` only works on
the main thread.

Five things it got wrong:

* **`--insecure` is not a `proxy` option.** It is a group-level
  option on `cli` (`occystrap/main.py:108-109`) and must precede
  the subcommand. This section previously wrote
  `occystrap process registry://... tar://temp.tar --insecure` and
  `occystrap info --insecure registry://localhost:5001/...`; the
  first is rejected by Click. The correct form is
  `occystrap --insecure process ...`, as every existing functional
  test already does (`deploy/occystrap_ci/tests/test_check.py:31-37`).
  One flag covers upstream and downstream both; there is no
  per-registry scheme selection.
* **The proxy cannot report its ephemeral port.** This section
  said "ephemeral port via `--listen`". Port 0 parses
  (`occystrap/main.py:1160-1168`) and binds
  (`occystrap/proxy.py:1362-1364`), but the resulting port appears
  only in a human-readable log line
  (`occystrap/proxy.py:1367-1369`). There is no port file and no
  machine-readable output, so a harness must parse stdout -- and
  must set `PYTHONUNBUFFERED=1` in the child, because console
  logging is `print()` and block-buffers into a pipe.
* **`test_cache_hit_on_second_pull` asserted nothing.** Its steps
  were "pull, pull again, both succeed", which passes with caching
  entirely broken. Hit, miss and stale counts are observable only
  from the shutdown summary (`occystrap/proxy.py:1436-1447`),
  printed on SIGTERM. Phase 1's freshness rule also means a fresh
  proxy treats every tag as stale, so the hit and the miss must
  happen within one proxy lifetime.
* **The five tests cannot share one downstream tag.** CI runs
  `stestr run --concurrency=5`
  (`.github/workflows/functional-tests.yml:206`), which partitions
  by test id, so these tests can run simultaneously in separate
  processes. All five as specified pulled
  `library/busybox:latest` and so wrote the same downstream
  `repo:tag`, with the filter test writing *filtered* content to
  the tag the others read. This section did not mention isolation.
  Phase 2 gives each test its own upstream tag.
* **`_stop_proxy`'s 10 second kill was too short.** The graceful
  SIGTERM path is allowed 300 seconds for in-flight images
  (`occystrap/proxy.py:1415-1431`), and killing early discards the
  stats line the cache test needs.

Two smaller notes. `deploy/requirements.txt` carries no HTTP
client -- `oslo.concurrency`, `testtools` and `stestr` only -- so
the blob test uses stdlib `urllib.request`. And
`deploy/ansible/ci.yml:163-164` starts its own registry on 5000 and
is referenced by no workflow; phase 2 leaves it alone and files an
issue asking whether it is still live.

## Files Modified

| File | Changes |
|------|---------|
| `occystrap/inputs/registry.py` | Retain and expose the upstream manifest digest |
| `occystrap/proxy_freshness.py` | New: the freshness checker and its state |
| `occystrap/proxy_paths.py` | New: V2 path parsing, so a rejected path is answered rather than renamed. Added in phase 1's review round as `f6e7a76` and missing from this table until 2026-12-04 |
| `occystrap/proxy.py` | Call sites in both manifest handlers, state, stats |
| `occystrap/main.py` | `--upstream-check-interval` option |
| `occystrap/tests/test_registry_input_digest.py` | New: digest capture tests |
| `occystrap/tests/test_proxy_freshness.py` | New: freshness tests |
| `occystrap/tests/test_proxy_paths.py` | New: V2 path parsing tests. Added with `occystrap/proxy_paths.py` and likewise missing from this table until 2026-12-04 |
| `occystrap/tests/test_proxy_layer_cache.py` | New: layer cache wiring tests |
| `occystrap/tests/test_proxy_streaming.py` | New: that downstream responses are copied with the httpx API |
| `deploy/occystrap_ci/tests/test_pull_through.py` | New: functional pull-through tests |
| `.github/workflows/functional-tests.yml` | Add second registry on port 5001 |
| `tools/push-pull-through-tags.sh` | New: per-test upstream tags, so concurrent tests do not share a downstream tag |
| `docs/development.md` | Document both CI registries and how to run the pull-through tests locally |
| `docs/command-reference.md`, `docs/internals.md` | Document freshness; fix the manifest-list claim |

`occystrap/tests/test_proxy.py` carries no *new* tests for that
reason, though phase 1 did have to grow it by two lines: two of its
existing pull-through tests assert that a cache hit is served
without consulting upstream, which freshness checking deliberately
makes untrue for an unrecorded tag. Its baseline entry was raised
from 2085 to 2087 to match. It is otherwise absent from that
list: `tools/source-size-baseline` pins it at its exact current
length, so new tests go in new modules.

## Execution

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Upstream freshness and layer cache tests | [PLAN-registry-proxy-future-phase-01-freshness.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-01-freshness/) | Complete | b91b43e (#216) |
| 2. Pull-through functional tests | [PLAN-registry-proxy-future-phase-02-functional-tests.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-02-functional-tests/) | Complete | dc4aa1c (#219) |
| 3. Push audit | [PLAN-registry-proxy-future-phase-03-push-audit.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-03-push-audit/) | Complete | fa23c5f (#229) |
| 4. Findings resolution | No phase plan: a themed batch of the audit's issues, not a planned phase | Complete | PR #230; a themed batch records no phase commit |

Phase 1 covers the cache invalidation work of *Planned Work* item 1
together with the unit tests of item 2, which share the test
modules the size ratchet forces them into. Phase 2 covers item 3:
the second CI registry and
`deploy/occystrap_ci/tests/test_pull_through.py`. Phase 3 runs
`PUSH-AUDIT.md` over the accumulated diff of both, per the
push-audit phase convention in `PLAN-TEMPLATE.md`.

This table replaced a flat implementation sequence on 2026-12-02.
The plan predates `PLAN-TEMPLATE.md` and had no phase structure, so
there was nowhere to record a phase's status, nor the merge commit
the push-audit phase needs to know what to audit.

Phase 4's *Merged* cell names its pull request rather than a merge
commit. The commits of phases 1 to 3 are there because a later phase
has to audit them: `git diff b91b43e^1 b91b43e` is what phase 3 read.
Nothing audits phase 4 -- it *is* the audit's resolution -- so the
pull request, where the dispositions are argued, is the useful
reference.

## Push audit

Run 2026-12-04 as phase 3, over the accumulated work of phases 1 and 2.
The phase plan is
[PLAN-registry-proxy-future-phase-03-push-audit.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-03-push-audit/);
the runbook is [PUSH-AUDIT.md](https://github.com/shakenfist/occystrap/blob/develop/PUSH-AUDIT.md).

### Scope

Two merges, read against their first parents. The range is re-runnable:

```bash
git diff b91b43e^1 b91b43e   # phase 1, PR #216: 18 files, +3622 / -270
git diff dc4aa1c^1 dc4aa1c   # phase 2, PR #219: 13 files, +1801 / -95
```

`git log --first-parent --oneline b91b43e^1..dc4aa1c` is exactly those two
merges, so no commit of this plan landed directly and no unrelated work
sits between them to exclude. About 1,160 lines of new production code
against 2,480 lines of new tests.

Findings were judged against the tree at `dc4aa1c`, not against the diff,
because a later phase may have fixed an earlier one's defect -- phase 2
did exactly that to an eight-month-old bug. Whole files were read where
the diff touched them, as `PUSH-AUDIT.md:63-70` requires.

The audit ran as five read-only sub-agents across the sixteen audit
blocks, after one mechanical step gathered the greps and the builds once.
Every finding was re-verified in the management session against the tree
before being recorded; the verifications are in this phase's pull request
discussion rather than here. Two reported findings did not survive that
check unchanged and are recorded below as they stand after it.

**No fix landed in this phase.** Per `PLAN-TEMPLATE.md`'s
`plan-phase-landing`, findings land as their own pull request after this
one merges, so the dispositions below are issues rather than commits.

### Verdicts, by block

| Block | Lines | Verdict |
|---|---|---|
| Code quality | 4-14 | **Findings 3, 4.** No TODO/FIXME/XXX in added lines; nothing over 120 columns; no double-quoted non-docstring strings added. The extraction phase 1 performed is real: it deleted ~103 lines duplicated three times across the manifest handlers, and `_parse_v2_path` was moved, not copied. |
| comment-proportion v1 | 16-36 | **Advisory 20.** |
| source-file-size v2 | 38-89 | **Finding 2.** Process clean: the baseline was raised by hand in the pull request that grew the file, with the reason in PR #219's body as 68-70 requires. |
| plan-references-in-code v1 | 91-123 | **Finding 7.** One hit. |
| Style conformance | 125-135 | **Clean.** `logs.setup_console(__name__)` in both new modules, per-request detail at DEBUG, the outage at WARNING, new modules at `occystrap/` top level beside `layer_cache.py`. `--upstream-check-interval` matches the non-credential option pattern and is stricter than its neighbours (`IntRange(min=0)`). CLI and pipeline sub-bullets do not apply: the diff adds no pipeline component. The registry-auth sub-bullet does not apply: phase 1's 28 lines in `inputs/registry.py` expose `manifest_digest`, not auth. |
| python-version-discipline v1 | 137-158 | **Clean on the floor, typing unmet tree-wide.** No syntax or API newer than `requires-python = ">=3.7"` (`pyproject.toml:17`) in any target. `time.monotonic()` is the right clock. Typing is a stated gap, below. |
| Tests | 160-169 | **Finding 1.** `tox -epy3` is 446 passed, 0 failed, 0 skipped; all seven pre-commit hooks pass; `flake8 --max-line-length=120 occystrap/` run literally reports nothing. |
| functional-test-coverage v1 | 171-195 | **Findings 1, 10, 11** and a recorded gap. |
| Documentation | 197-286 | **Findings 6, 12, 14, 15, 16, 17, 21.** The deferred-work check (284-285) passes: the Deferred Work section below carries `/stats`, multi-arch, containerd TLS and the ansible question, and the issue numbers are now named. |
| readme-discipline v1 | 211-227 | **Does not apply.** `README.md` is in neither phase's diff. Its existing proxy mentions are generic and already link into `docs/`. |
| llm-doc-discipline v1 | 229-251 | **Findings 7, 18.** `ARCHITECTURE.md`'s two added lines are module-inventory entries, which is its genre. |
| diagram-discipline v1 | 253-281 | **Clean.** Both phases' documentation diffs contain no box-drawing characters and no new ASCII diagram. The only new fence is captured shell commands, which the block exempts. |
| plan-phase-references v1 | 287-308 | **Clean.** `phase [0-9]` across `README.md`, `docs/` excluding `docs/plans/`, `AGENTS.md` and `ARCHITECTURE.md` returns nothing, and no `PLAN-` citation appears in `docs/` outside the plans directory. |
| Security review | 310-316 | **Findings 5, 8, 19.** No shell anywhere in the proxy path. Header injection is closed twice over: `SafeHeaderMixin` is the first base so every `send_header` strips CR/LF, and call sites also call `sanitize_header_value`. |
| path-traversal-review v1 | 318-343 | **Nothing found,** and that is a real result. No filesystem path in `proxy.py`, `proxy_paths.py` or `proxy_freshness.py` is built from request data: uploads and decompressed layers are `tempfile.NamedTemporaryFile(dir=temp_dir)`, the blob store is a dict of digest to process-generated path consumed by key, and the layer cache is one operator-given JSON file whose client data are keys inside it. So `safe_path_join()` is genuinely not needed here rather than missing. Percent-encoding is never decoded before parsing -- `urlparse().path` does not unquote -- so `%2e%2e` and `%2f` survive as literals and the grammar rejects them, and nothing normalises anywhere. |
| Build verification | 345-348 | **Clean.** `pip install -e .` succeeds in a fresh venv; `tox` passes. |

### Findings and dispositions

No finding was fixed in this pull request. Each is either filed as an
issue or declined in writing below.

| # | Finding | Severity | Disposition |
|---|---|---|---|
| 1 | `occystrap/tests/test_proxy_freshness.py:914-916` patches `input_registry.Image` without `autospec`, so `UpstreamManifestProbe` can be entirely dead and all 446 tests stay green. `is_fresh` (`occystrap/proxy_freshness.py:231-245`) then catches the failure and returns `True`, so freshness checking switches off for ever and the proxy looks like a perfect cache. Proven by mutation: renaming `Image.__init__`'s `retries=` to `max_retries=` leaves the suite at 446 passed, 0 failed, against a control at the same count. | High | #222 |
| 2 | `occystrap/proxy.py` is 1520 lines, over the 1500-line threshold, with `tools/source-size-baseline:13` hand-raised to pin it at exactly that. The seam is costed in the issue: the pull-through read path, `occystrap/proxy.py:906-1339`, 434 lines, into a new `occystrap/proxy_pull.py`, which drops the file off the baseline entirely. | Moderate | #224 |
| 3 | The push path counts in-flight work before acquiring the concurrency semaphore (`occystrap/proxy.py:759`, `:763`); the pull path, new in phase 1, acquires first and counts second (`occystrap/proxy_freshness.py:511`, `:513`). A pull thread blocked on the semaphore is invisible to the shutdown drain (`occystrap/proxy.py:1472-1486`), which can reach zero and proceed to save the cache, log the summary and unlink blobs while that thread begins a full pull -- then kills it mid-push, uncounted, because `daemon_threads` is `True`. | Moderate | #225 |
| 4 | The four manifest media types are hand-listed twice, at `occystrap/inputs/registry.py:212-215` and `occystrap/proxy_freshness.py:361-364`. Divergence makes the probe content-negotiate to a different manifest with a different digest, so `is_fresh` returns `False` for ever and every request re-pulls the whole image. Nothing raises; only `pull_cache_stale` climbs. | Moderate | #226 |
| 5 | `occystrap/proxy_paths.py:37-39` admits a digest reference, `occystrap/proxy.py:834-835` rejoins repository and reference with a colon, and `occystrap/uri.py:191-196` splits on the last one -- so a validated repository of `foo` with reference `sha256:<64 hex>` becomes repository `foo:sha256`. That name reaches downstream URLs and the auth scope sent with the downstream credentials, and a pull-by-digest that misses downstream can never be read back, answering 502. Verified by composing and re-parsing the URI. | Medium-high | #223 |
| 6 | `docs/internals.md:394-395` states outage tolerance unconditionally. It holds only once a freshness record exists: an absent record short-circuits to stale before any probe, so after a restart an outage means 502 on GET and 404 on HEAD for content downstream holds, with none of the promised rate limiting. | Moderate | #227 |
| 7 | `AGENTS.md` contains no mention of `_parse_v2_path`, `V2PathMixin` or `proxy_paths`, so the invariant that a new proxy route must validate client paths before any downstream or upstream request is recorded nowhere an agent would look. | Moderate | #227 |
| 8 | `REFERENCE_RE`'s digest branch is unbounded in both halves while the tag branch is capped at 128 and the repository name at 255, so a 65,000-character reference is accepted and becomes a permanent key in `_ProxyState.pull_locks`. | Low-medium | #223 |
| 9 | No proxy test outside `occystrap/tests/test_proxy_streaming.py` asserts a response body; the surviving guard against #217 elsewhere depends incidentally on a `Content-Length` in a fixture, and removing that line lets the regression pass 50 of 50. | Low-medium | #222 |
| 10 | `deploy/occystrap_ci/tests/test_pull_through.py:420` asserts only that `occystrap check` exits 0, so it passes whether or not the filter chain is wired into the pull-through pipeline. | Low-medium | #221 |
| 11 | The blob functional test (`:478-481`) asserts only a non-empty body, so a truncated copy or a length mismatch passes. | Low-medium | #221 |
| 12 | Phase 2 changed proxy HTTP behaviour -- truncate-and-close on a mid-copy failure, and the narrowed blob 404 -- and added nothing to `docs/`. The operator-visible signal of the bug it fixed is described only in code comments and a plan. | Low-medium | #227 |
| 13 | A recorded gap rather than a defect: no functional test issues a HEAD at all, so the HEAD manifest pull-through path and its freshness check are covered by unit tests only -- the commonest real request shape, since a Docker client HEADs before pulling. | Low-medium | #221 |
| 14 | `docs/internals.md:355-356` lists three pull statistics; four are logged at shutdown, including the `pull_cache_stale` phase 1 added and which the same page explains 95 lines later. | Minor | #227 |
| 15 | `docs/command-reference.md:218-225` offers `--upstream-check-interval` as the latency remedy without saying the first request per `repo:tag` after start re-fetches whatever it is set to. | Minor | #227 |
| 16 | `docs/internals.md:334-339`'s pull-through flow still says a downstream 200 is served, which freshness checking made untrue. | Minor | #227 |
| 17 | `docs/command-reference.md:192-194` over-claims the push path's rejection: only the manifest PUT validates, while the upload handlers never parse the repository name. | Minor | #227 |
| 18 | `AGENTS.md:222-226` restates `docs/internals.md`'s digest reasoning instead of linking to it. | Minor | #227 |
| 19 | `occystrap/proxy_freshness.py:151-161`: `_mark_checked()` updates whatever record the key holds, so with an interval set one thread's in-flight probe can mark another's just-written record as checked and the next request skips a check that never happened. **Declined.** It errs toward serving a just-fetched copy, so the cost is one skipped check on a tag known to be current. Recorded here rather than filed; carrying the record's revision into `_mark_checked` is the fix if it ever matters. | Informational | Declined |
| 20 | The two new modules are 69% and 77% comment and docstring by non-blank line, against 27-38% in the modules they came from. **Declined.** Most of that length is genuine rationale and the runbook makes these findings advisory only. Four spots restate the code rather than explain it (`occystrap/proxy_freshness.py:43-56`, `:459-465`, `:469-479`, `:529-542`), about 25 lines; worth trimming on the next visit, not worth a pull request. | Advisory | Declined |
| 21 | `occystrap/proxy_paths.py`'s only prose is 24 lines under an **Upstream freshness** heading in `docs/internals.md`, though its subject is which request paths the proxy acts on and it guards every downstream URL. | Minor | #227 |

### Findings resolution

The findings landed as one themed pull request, grouped by the failure
mode they share: an invariant the proxy depends on was maintained by
hand with nothing proving it, so drift was silent. One commit per
issue, each with its tests proven by mutation.

| Issue | Outcome |
|---|---|
| #222 | **Fixed.** Every patch of the `Image` class is autospecced and every instance specced; response fixtures are `mock.create_autospec(httpx.Response)` with `Content-Length` derived from the body; two tests that asserted a header now assert the bytes, and a new one reads the socket, because a client discards whatever a HEAD answers with. Finding 9 is fixed by the same commit. |
| #223 | **Fixed.** The repository and reference are passed to `build_output()` as the arguments it takes, and the destination URI carries the downstream host alone, so nothing a client supplied is in a string another parser will take apart. `MAX_REFERENCE_LEN` is 256, which closes finding 8. The review round that followed found that the same change had started reading the whole of `--downstream` as that host, dropping a repository prefix; see below. |
| #225 | **Fixed.** `_ProxyState.processing()` is the one ordering: count under the lock, then wait for a slot. Both paths call it. |
| #226 | **Fixed.** `constants.MANIFEST_ACCEPT_TYPES`, offered through a new `Image.head_manifest_digest()`, which also removes the third copy of the manifest URL template. The tests assert the relationship -- the GET's offer is the HEAD's -- rather than one side of it. |
| #227 | **Fixed.** All seven items, in one visit to the three pages: findings 6, 7, 12, 14, 15, 16, 17, 18 and 21. |
| #228 | **Resolved by decision.** The operator chose the audit's first recommendation -- write down the threat model -- over verifying `diff_id`s on the push path or splitting the cache namespaces. `docs/internals.md` now carries a **Trust model** block saying that a client allowed to push through the proxy is trusted as far as the operator is, what follows from that, and what an operator should therefore not do. No code changed. |
| #224 | **Left open deliberately.** The split is its own plan, as the issue asks and as the phase 3 back brief decided; nothing moved out of `occystrap/proxy.py` here. Its stated prerequisite did land: the duplicated `served_manifests` responder is now one `_serve_session_manifest()`, so the split does not have to begin with it. Finding 2 is if anything stronger now -- this batch raised the baseline entry for `occystrap/proxy.py` from 1520 to 1547 and `occystrap/tests/test_proxy.py` from 2087 to 2112, both justified in the pull request body. |
| #221 | **Left open.** Five functional tests against two real registries, each needing its own upstream tag pushed by `tools/push-pull-through-tags.sh`: a phase, not a batch member. Findings 10, 11 and 13 wait with it. |
| #220 | **Left open.** Latent, and with no reproducer available in the suite: it needs a downstream which content-encodes, which the CI registry does not. It belongs with #221's coverage. |
| #215 | **Left open.** Its documentation half landed in phase 1; the behaviour half is the multi-architecture decision, tracked as Priority 3 in [PLAN-compatibility.md](/components/occystrap/plans/PLAN-compatibility/). |

Findings 19 and 20 were declined in this plan when the audit ran and
are unchanged. Of finding 20's four spots worth trimming, none was
touched: `occystrap/proxy_freshness.py` grew a little less than it
shrank, and a prose trim is still its own visit.

The batch's own review found one regression in it, which is recorded
here because it is the kind of thing a reader of #223 will want: moving
the repository name out of the destination URI took the destination
*host* from `--downstream` as well, and `--downstream ghcr.io/myorg`
is a host plus a repository prefix. The prefix was dropped, so a push
went to `ghcr.io/kolla/nova-api`. `uri.split_registry_spec()` and
`_ProxyState.downstream_repository()` now hold that split in one place
each -- the same shape of fix as the rest of the batch -- which also
made a prefixed `--downstream` work on the pull path, where it never
had: those URLs put the prefix before `/v2/`. A new finding of the
batch's own, that a pull by digest cannot fill a cold cache while a
filter is configured, is filed as #231 and documented rather than
fixed: the fix is an API behaviour change.

### Stated gaps

Two things the runbook asks for that this repository cannot currently
satisfy. Neither is a finding against this plan's work, and neither was
fixed here -- adding a type checker to satisfy an audit is a feature.

* **mypy.** `PUSH-AUDIT.md:149-151` expects mypy clean on new code. There
  is no mypy configuration in `pyproject.toml`, `tox.ini` or
  `.github/`, and the tree carries no type hints anywhere, so the check
  cannot be run or met. The new code is consistent with the tree.
* **The Python floor.** `pyproject.toml:17` declares
  `requires-python = ">=3.7"`. The diff complies -- no 3.8-or-newer
  syntax or API in any target -- against a floor that is itself worth
  revisiting.

One process note: `tox -eflake8` runs `tools/flake8wrap.sh -HEAD`, which
checks only files in the HEAD patch, so the literal
`flake8 --max-line-length=120 occystrap/` that `PUSH-AUDIT.md:167-168`
asks for has to be run separately. An audit that relies on `tox -eflake8`
checks almost nothing.

### Problems that predate this plan

Per the push-audit convention these are issues, not findings. The first
is filed; the rest are recorded here, and the security pair in particular
is worth filing if anyone picks this area up.

* **Filed as #228, graded high.** Push and pull share one layer cache and
  one `filters_hash`, and `diff_id`s taken from a pushed config are never
  verified against the layer bytes, so a push can seed a mapping a later
  pull-through consumes and can assemble a manifest from blobs it never
  supplied. Dates to `bc48bb6`; phase 1's `TestPushSharesLayerCache` pins
  the sharing as intended, so closing it needs a decision about the
  threat model before a patch.
* **Not filed, security, worth filing.** The token realm is taken from
  the registry's own `Www-Authenticate` and the configured credentials
  are sent there with no same-host or https check
  (`occystrap/inputs/registry.py:148-177`,
  `occystrap/outputs/registry.py:156-178`). Phase 1's probe widens who
  can trigger it.
* **Not filed, security, worth filing.** `occystrap/outputs/directory.py:499`,
  `:504` and `occystrap/outputs/mounts.py:171` call `tarfile.extract()`
  with no `filter=` and no member-name check. The base is
  `safe_path_join`'d; the member is not. Unreachable from the proxy,
  which always builds a `registry://` destination, but it is exactly the
  case `PUSH-AUDIT.md:338-340` names.
* Unbounded caches keyed by a client-supplied string: one
  `input_registry.Image` -- a thread pool plus httpx clients -- per
  distinct repository name (`occystrap/proxy.py:908-946`), never evicted
  or closed, and `pull_locks` likewise. The probe's equivalent is
  documented as deliberate and needs a successful pull first; these two
  do not.
* The 24-line push-only `served_manifests` responder is duplicated
  verbatim at `occystrap/proxy.py:1093-1117` and `:1228-1251`, differing
  only by the body write HEAD correctly omits. Present at `b91b43e^1`.
  Factoring it out is a prerequisite for #224's seam.
* `occystrap/inputs/dockerpush.py` -- the tree's other Registry V2 server
  -- still splits paths by hand at `:198`, `:258`, `:281`, `:316` and
  `:356` with no grammar check. `V2PathMixin` is exactly the shared logic
  `PUSH-AUDIT.md:9-10` asks about.
* `occystrap.inputs.registry.Image.clear_manifest_cache()`
  (`occystrap/inputs/registry.py:86-90`) has had no production caller
  since phase 1 removed its only one, and phase 1 extended it in the same
  pull request. It is now exercised only by tests.
* `occystrap/main.py` is 1485 lines, fifteen under the threshold; noted
  in #224 because the next option or two meets the ratchet mid-review.
* `_make_cli_runner` is defined twice, at
  `occystrap/tests/test_check.py:21` and
  `occystrap/tests/test_quay.py:481`. The new tests add no third copy.
* `--concurrency` takes a bare `type=int` where `Semaphore(0)` would
  deadlock; the new option's `IntRange(min=0)` sets the better precedent.

### What the audit did not find

Worth stating, because a clean result is a result and this diff produced
several. There is **no cross-phase damage**: no helper or constant is
defined twice across the two phases' additions, no test module duplicates
another's coverage, and no documentation page phase 1 wrote was made
wrong by phase 2 -- the documentation findings above are omissions and
inherited inaccuracies, not collisions between the phases. Neither phase
deleted rationale comments from a baselined file; comment lines in
`occystrap/proxy.py` went 123 to 168 to 187, so both phases traded line
count for rationale in the direction the runbook wants.

## Verification

```bash
# Unit tests
tox -epy3

# All pre-commit hooks, including the source size ratchet and the
# log level check
pre-commit run --all-files

# Functional tests. These need Docker and two registries: a
# populated upstream on 5000 and an empty downstream on 5001. CI
# starts both, and they can be started by hand to run these
# locally -- see docs/development.md.
cd deploy && stestr run test_pull_through
```

The "CI only" note this section previously carried was wrong, and
it mattered: it discouraged running these tests before pushing
them. Two `docker run` commands and
`tools/push-pull-through-tags.sh` reproduce the CI fixture on any
host with Docker.

## Bugs fixed during this work

### Pull-through served a truncated body from the cache

`_proxy_downstream_response` iterated the downstream registry's
response with `iter_content()`, the `requests` API, on what
`util.request_url()` returns as an httpx response. The call raised
`AttributeError` after the status line and headers had already been
sent, so every serve from the downstream cache failed and the
client received a truncated body. Both pull-through read paths
reach it, which means pull-through only ever appeared to work when
it went to upstream instead.

Broken by `db9e826` (2026-03-24, "Replace requests with httpx for
HTTP/2 and pooling"), which rewrote `occystrap/util.py` and did not
touch `occystrap/proxy.py`. It survived eight months because every
unit test covering those paths mocked `iter_content`, and a
`MagicMock` answers whatever attribute it is asked for, so the
tests passed against a response API that does not exist.

Found by phase 2's functional tests on their first run against
real registries, which is the case for writing them. Fixed in
phase 2 as a deliberate exception to its own scope, with
`occystrap/tests/test_proxy_streaming.py` covering it using real
httpx responses and an autospec of `httpx.Response` that raises
for any method httpx does not define. Recorded as issue #217.

The general lesson is worth keeping: a `MagicMock` standing in for
a library object will satisfy an API that library does not have,
so a mock is not evidence that a call is right. Where the shape of
a third-party object is the thing under test, autospec it.

## Deferred Work

### A machine-readable view of the proxy's own state

The proxy's cache counters -- images pulled, cache hits, misses and
stale re-fetches -- exist only in the shutdown summary it prints on
SIGTERM (`occystrap/proxy.py:1436-1447`), and the port it bound when
given `--listen host:0` exists only in a startup log line
(`occystrap/proxy.py:1367-1369`). Neither has an interface.

Phase 2 works around both by parsing the proxy's stdout, which
couples its functional tests to two log messages' wording. The
better answer is a small JSON endpoint on the registry port -- a
`/stats` or `/healthz` returning the counters and the bound address
-- which anyone operating the proxy would also want, since today
there is no way to ask a running proxy how its cache is doing.

It was not built in phase 2 because that phase exists to test what
phase 1 shipped, and adding production surface to make tests
cleaner is how a testing phase becomes a feature phase. It also
needs a decision this plan has not taken: whether exposing
internals on the same port that serves the registry API is
acceptable, or whether it wants its own listener. Raised here so
that the next person to touch the proxy's observability finds the
reasoning rather than the workaround.

### containerd-snapshotter TLS compatibility

Docker's `containerd-snapshotter: true` feature (default on some
distributions, including the kerbside-patches CI runners) causes
Docker to use containerd's own push resolver for image pushes.
This resolver ignores Docker's `insecure-registries` daemon.json
setting, always attempting HTTPS even to `127.0.0.1`. The error
manifests as:

```
tls: first record does not look like a TLS handshake
```

We tried three approaches, none of which worked:

1. **`insecure-registries` in daemon.json** -- ignored by
   containerd's push resolver
2. **containerd `hosts.toml`** at
   `/etc/containerd/certs.d/127.0.0.1:5050/hosts.toml` with
   `server = "http://127.0.0.1:5050"` -- not read by Docker's
   containerd integration (Docker doesn't use CRI)
3. **CRI `config_path`** in `/etc/containerd/config.toml` --
   Docker doesn't use the CRI plugin, so this has no effect

The current workaround in kerbside-patches CI is to replace
daemon.json entirely, dropping `containerd-snapshotter: true` so
Docker uses its native push path which honors `insecure-registries`.

Possible future solutions to investigate:

- **HTTPS proxy mode**: Add `--tls-cert` / `--tls-key` options to
  `occystrap proxy` (or auto-generate a self-signed cert like
  `dockerpush://` does). Docker skips cert verification for
  `127.0.0.0/8` regardless of snapshotter setting, so HTTPS with
  a self-signed cert would work universally.
- **Docker source code**: Investigate how Docker's containerd
  image store resolver (`daemon/containerd/` in moby) discovers
  registry host configuration. There may be a mechanism we missed,
  or a future Docker release may fix this.
- **containerd transfer service config**: containerd 2.x has a
  transfer service that may have its own registry config path
  separate from CRI. This needs investigation.

### Multi-architecture support

The **push** path rejects manifest lists (multi-arch images) with
a 400 error (`occystrap/proxy.py:650-657`). The **pull** path does
not: it has no such check, and
`occystrap/inputs/registry.py:171-261` silently resolves a
manifest list to the single platform matching the input's
os/architecture/variant. This paragraph previously claimed the
restriction applied to both paths; it was corrected on 2026-12-02.
`docs/command-reference.md` made the same false claim and was
corrected in phase 1. The pull path's silent resolution is filed as
GitHub issue #215, which records the behaviour and documentation
mismatch so it is not lost while the multi-arch work waits; the
documentation half is now done and the behaviour half needs the
multi-arch decision first.

The pull path's silent resolution is arguably a bug in its own
right -- a client asking the proxy for a multi-arch image gets a
single-platform image without being told -- but deciding what the
proxy should do instead *is* the multi-arch question below, so it
is tracked there rather than separately.

Supporting multi-arch would require:

- Parsing manifest list to identify platform-specific manifests
- Processing each platform manifest independently
- Reassembling and pushing the manifest list to downstream

This is tracked in PLAN-compatibility.md as Priority 3.
