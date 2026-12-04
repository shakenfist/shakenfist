# Registry Proxy: Future Work and Known Issues

Status: In progress. Written 2026-06-20 as the follow-up list for
[PLAN-registry-proxy.md](/components/occystrap/plans/PLAN-registry-proxy/), and left in the
repository root until 2026-12-01, when it was moved here and
registered. The pull-through proxy and `--layer-cache` have since
shipped, the `mix_stderr` known issue has been handled in the
tests, and HEAD-based cache invalidation and the layer cache unit
tests landed in phase 1 on 2026-12-02. The pull-through functional
tests are phase 2 and are the only work item still open. This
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

* `occystrap/proxy.py` is 1400 lines against the 1500-line
  `source-size-ratchet` threshold, and carries 9 of the 10
  `LOG.info` calls `tools/check-log-levels.sh` permits. The
  freshness logic does not fit there.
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

#### Test class: `TestLayerCacheProxy` (in `test_proxy.py`)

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
| `occystrap/proxy.py` | Call sites in both manifest handlers, state, stats |
| `occystrap/main.py` | `--upstream-check-interval` option |
| `occystrap/tests/test_registry_input_digest.py` | New: digest capture tests |
| `occystrap/tests/test_proxy_freshness.py` | New: freshness tests |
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
| 2. Pull-through functional tests | [PLAN-registry-proxy-future-phase-02-functional-tests.md](/components/occystrap/plans/PLAN-registry-proxy-future-phase-02-functional-tests/) | In progress | |
| 3. Push audit | - | Not started | |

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
