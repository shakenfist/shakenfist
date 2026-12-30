# Implementation internals

The parts of occystrap that are neither pipeline structure (see
[pipeline.md](/components/occystrap/pipeline/)) nor user-facing command surface (see
[command-reference.md](/components/occystrap/command-reference/)): bulk image discovery on
Quay, the Docker daemon and registry integrations, the filtering proxy,
the parallelism and caching machinery, and the HTTP layer.

Several topics appear in both this file and `pipeline.md`, at different
altitudes. **`pipeline.md` owns what a behaviour is and why it exists;
this file owns how the modules implement it.** When you change one of
those behaviours, a change to the observable contract belongs in
`pipeline.md` and a change to the mechanism belongs here — and if the
mechanism change makes `pipeline.md`'s description wrong rather than
merely brief, `pipeline.md` is the one that has to move.

## Quay.io Bulk Image Discovery

The `quay://` URI scheme enables discovering and fetching multiple images
from a quay.io organization by tag. Unlike all other input sources (which
produce exactly one image), `quay://` is a **multi-image** input that
resolves to zero or many images.

It has to use quay.io's proprietary API rather than the Docker Registry
V2 one because V2 has no organization-level enumeration at all, and the
`/v2/_catalog` endpoint that comes closest is disabled on quay.io. Tag
existence is likewise asked of the API, with `specificTag`, rather than
discovered by attempting a pull and handling the 404: that way the
number of matching images is known before anything is fetched, and a
repository without the tag is not an error in the log.

### Resolver architecture

The `quay://` scheme is not implemented as an `ImageInput` subclass.
Instead, it is a **resolver** that expands a single URI into a list of
standard `(registry, image, tag)` tuples:

```mermaid
flowchart TD
    uri["quay://kolla/*:latest"]
    resolve["resolve_quay_uri('kolla', '*', 'latest')"]
    list["QuayClient.list_repositories('kolla')<br/>quay.io API v1, paginated"]
    glob["fnmatch filter by glob pattern"]
    hastag["QuayClient.has_tag(...) for each match<br/>in parallel, -j workers"]
    tuples["[('quay.io', 'kolla/nova-api', 'latest'),<br/>('quay.io', 'kolla/keystone', 'latest'), ...]"]
    pipeline["For each tuple, concurrently up to -J workers:<br/>build a registry.Image input and run it<br/>through the existing pipeline"]

    uri --> resolve
    resolve --> list --> glob --> hastag --> tuples
    tuples --> pipeline
```

### Module: `occystrap/quay.py`

- `QuayClient` - Wraps the quay.io proprietary REST API v1
  (`/api/v1/`), providing `list_repositories()` (paginated, opaque
  cursor tokens) and `has_tag()` (uses `specificTag` filter). Accepts
  an optional bearer token for private organizations.
- `resolve_quay_uri()` - Orchestrates the discovery flow: lists repos,
  filters by glob, checks tags in parallel via `ThreadPoolExecutor`
  (concurrency controlled by `-j` flag), returns tuples.
- `_check_one_repo()` - Per-repo tag check helper, designed to run in
  the thread pool. Handles tag existence and since-date filtering.

### Why `since` filters twice

`?since=` is applied at two stages, and both are needed. The repository
listing asks for `last_modified=true` and drops any repository whose
timestamp is older than the date, so the per-repository tag checks are
never made for most of them. Then `_check_one_repo()` compares the
tag's own `start_ts` against the same date.

The second check is not redundant: a repository's `last_modified` means
*some* tag in it was updated recently, not the tag that was asked for,
so the listing filter can only ever be a cheap over-approximation. The
first is not redundant either -- it was added after the tag-level filter
alone proved too slow against an organization of 1,876 repositories,
where it still made 1,876 tag calls before filtering anything. Repository
level for speed, tag level for precision.

### Command integration

The `info` and `process` commands in `main.py` detect the `quay` scheme
before calling `PipelineBuilder`. A helper `_resolve_quay_images()`
parses the URI and runs the resolver. The commands then process images
concurrently using `ThreadPoolExecutor` (controlled by the `-J` /
`--image-parallel` flag, default 3), creating a fresh `registry.Image`
input and pipeline for each image. Each image gets its own independent
output writer instance.  The `PipelineBuilder` itself has no knowledge
of `quay://`.

Thread safety for concurrent multi-image processing:
- `DirWriter` with `unique_names=true`: each image writes to its own
  manifest file. `catalog.json` updates are serialized via a module-level
  `threading.Lock`, because `finalize()` reads it, adds this image's
  entry and writes it back, so two images finalizing at once would lose
  one entry. The layer files need no lock: `fetch_callback()` skips a
  layer whose digest-named file is already there, and two images that
  race past that check write identical bytes to the same path -- by
  `os.rename()` on the same filesystem, which is atomic, and otherwise
  by a copy whose every offset holds the same byte either way.
- `RegistryWriter`: each image has its own instance with independent
  `httpx.Client` and thread pool.
- `LayerCache`: already thread-safe via `threading.Lock`.

## Metadata-Only Commands

`info` and `check` are read-only consumers of an input source. Neither
builds an output writer, and in `--fast` mode neither downloads a layer.
Both rely on `get_manifest()` and `get_config()` returning `None` when a
source cannot answer, rather than raising — see the input contract in
[pipeline.md](/components/occystrap/pipeline/#input-sources).

### Why these commands exist

`skopeo inspect`, `crane manifest` and `regctl image inspect` all dump
image metadata, and `crane validate` checks compressed layer digests
against the manifest, diff_ids against the config, and the config blob's
own digest. `check` exists because none of them look at the things
occystrap's layer manipulation can break:

- **History against layer count.** Filtering layers means filtering the
  config's `history` array too, and no external validator checks that
  the non-empty history entries still equal the layer count.
- **Declared mediaType against the blob's actual compression.** A
  manifest that says gzip over a zstd blob is an interoperability trap
  that nothing else reports.
- **Whiteout preservation.** An `exclude` filter that removes a `.wh.*`
  entry silently corrupts the filesystem view rather than producing an
  invalid image.
- **Docker versus Podman compatibility.** Media type differences,
  deprecated `ArgsEscaped` and the zstd support floor are warnings no
  validator emits.

The first of those is not hypothetical: `check` found that `process`
was forwarding the original `diff_ids` after a content-modifying filter
had rewritten the layers, which is the bug the commands were built to
catch and the reason `ImageFilter` buffers the config (see the
[diff_id contract](/components/occystrap/pipeline/#the-diff_id-contract)).

`info` is the summary half of the same argument. The external tools
present raw data well, and none of them answer "how many layers, how
many compressed with zstd, how large uncompressed".

### The info command

`_build_info(input_source)` in `main.py` assembles a dict from whatever
metadata the source can provide, degrading as the source allows: a
registry input yields both manifest and config, a docker or tarfile input
config only, and `dockerpush://` neither. `_print_info_text(info)` renders
the human-readable form, and the `-O/--output-format` global option
selects text or JSON. Sizes are formatted by `util.format_size()`, shared
with `check.py` rather than reimplemented.

### The check command

`check.py` separates the accumulator from the checks. `CheckResults`
collects `error()`, `warning()` and `info()` entries, each tagged with a
check id, and exposes `has_errors`, `error_count` and `warning_count`.

The checks split along the fast/full boundary:

| Function | Mode | What it needs |
|----------|------|---------------|
| `check_metadata(...)` | both | Manifest and config blob only |
| `check_layers(...)` | full only | Downloads and decompresses every layer |

`check_metadata()` calls `validate_manifest_structure()` and compares
manifest layers against config `diff_ids`. `check_layers()` verifies each
diff_id by decompressing the layer, and scans tar entries via
`_check_tar_entry()` and `_check_whiteout()`.

`check_cmd` always runs `check_metadata()` and adds `check_layers()` only
when `--fast` is absent. It exits non-zero when `results.has_errors` is
true, which is what makes the command usable as a CI gate.

`check` validates one platform. `get_manifest()` resolves a manifest
list to the platform selected by `--architecture` and `--variant`, so a
multi-architecture image is checked for that platform alone and the
others are not reported on at all
([occystrap#256](https://github.com/shakenfist/occystrap/issues/256);
the proxy pull path has the same gap, as
[occystrap#215](https://github.com/shakenfist/occystrap/issues/215)).

Two checks are deliberately absent. `check` does not recompute
`sha256(compressed_blob)` against `manifest.layers[i].digest`, because
the input sources verify that as they download; a reader should not
take `check` for a standalone validator of an image occystrap did not
fetch. It also does not compare each blob's compression magic bytes
against its declared mediaType, which needs raw blob access the
`fetch()` interface does not offer since it yields decompressed data
([occystrap#257](https://github.com/shakenfist/occystrap/issues/257)).

## Docker Daemon Hybrid Streaming

The Docker daemon input (`inputs/docker.py`) uses a hybrid streaming approach
to minimize disk usage when exporting images. It also uses the Docker Engine
inspect API to pre-compute manifest information, avoiding the need to wait
for `manifest.json` (which arrives near the end of the tarball stream).

### Pre-Computed Manifest

Before streaming begins, `fetch()` calls the inspect API
(`GET /images/{name}/json`) to extract:

- **Config hash** from `Id` field (e.g., `sha256:abc123...`)
- **DiffIDs** from `RootFS.Layers` (SHA256 hashes of uncompressed layers)

For Docker 25+ OCI format (detected when tarball entries start with
`blobs/`), DiffIDs directly correspond to blob paths
(`blobs/sha256/<diffid>`), so the full manifest can be pre-computed before
any data arrives. This eliminates buffering entirely.

For Docker 1.10-24.x content-addressable format, the config file can be
identified early (`<config-hex>.json`) and yielded immediately, but layer
directory names (v1-compat IDs) cannot be predicted from inspect data.
Layers are still buffered until `manifest.json` arrives for ordering.

When inspect data is unavailable or the pre-computed manifest differs from
the actual `manifest.json`, occystrap falls back to buffered processing.

See [docker-tarball-formats.md](/components/occystrap/docker-tarball-formats/) for detailed
documentation on tarball formats, entry ordering, and the inspect API.

### Streaming Pipeline

```
fetch() generator
    └── Call inspect API to get config hash and DiffIDs
    └── Stream tarball sequentially (mode='r|')
    └── Detect format from first entry (blobs/ prefix = OCI)
    └── If OCI: pre-compute manifest from DiffIDs
    └── If legacy: identify config early from inspect hash
    └── For each file in stream:
        ├── If ordered=True:
        │   ├── If next expected layer: yield directly (no disk I/O)
        │   └── If out-of-order: buffer to temp file for later
        └── If ordered=False:
            └── Any known layer: yield immediately with layer_index
    └── After stream ends: yield remaining buffered layers
```

Key design considerations:
- Uses tarfile streaming mode (`r|`) - files read sequentially as they appear
- Pre-computed manifest enables zero-buffering for Docker 25+ OCI format
- Early config identification reduces blocking for Docker 1.10-24.x format
- Optimistic case: layers in order are streamed directly with no temp files
- Pessimistic case: out-of-order layers buffered to individual temp files
- Temp files are cleaned up immediately after yielding each layer
- Temp file location is configurable via `--temp-dir` CLI option
- Graceful fallback when inspect data is unavailable or incorrect

## Docker Push via Embedded Registry

The `dockerpush` input (`inputs/dockerpush.py`) takes a fundamentally different
approach to fetching images from a local Docker daemon. Instead of using the
Docker Engine API's `/images/{name}/get` endpoint (which returns a single
sequential tarball), it starts an embedded HTTPS server implementing the Docker
Registry V2 push-path API, then uses Docker's own push mechanism to transfer
layers.

```
fetch() generator
    └── Generate ephemeral self-signed TLS certificate (via openssl)
    └── Start ThreadingHTTPServer on 127.0.0.1:0 (ephemeral port, TLS-wrapped)
    └── Tag image for localhost push
    └── POST /images/{name}/push (Docker pushes in parallel)
    └── Wait for manifest event from registry handler
    └── Parse manifest and config
    └── For each layer:
        ├── If fetch_callback returns False: yield with data=None
        └── If True: read blob, decompress, yield ImageElement
    └── Cleanup: untag, stop server, delete temp files
```

The embedded registry implements six V2 push-path endpoints:
- `GET /v2/` - Version check
- `HEAD /v2/{name}/blobs/{digest}` - Blob existence check
- `POST /v2/{name}/blobs/uploads/` - Start upload
- `PATCH /v2/{name}/blobs/uploads/{uuid}` - Receive chunks
- `PUT /v2/{name}/blobs/uploads/{uuid}?digest=...` - Complete upload
- `PUT /v2/{name}/manifests/{tag}` - Receive manifest

Key design considerations:
- Docker push uploads layers in parallel using the V2 protocol, providing
  significantly better throughput than the sequential tarball export
- Docker treats `127.0.0.0/8` as insecure (skips cert verification), but
  some Docker versions don't fall back from HTTPS to HTTP, so we serve
  HTTPS with an ephemeral self-signed certificate generated via `openssl`
- Blobs are stored as temp files during the push, then read and decompressed
  when yielding elements. A manifest may list the same blob at more than one
  position (two layers with byte-identical diffs, such as a `COPY` followed
  by a `chmod` that changes nothing), and Docker uploads such a blob only
  once, so each temp file is deleted only after the last layer that
  references it has been yielded
- Thread-safe shared state (`_RegistryState`) coordinates between the HTTP
  handler threads and the main fetch() thread
- Both `EmbeddedRegistryHandler` and `ProxyRegistryHandler` inherit from
  `SafeHeaderMixin` (`util.py`), which overrides `send_header()` to strip
  `\r` and `\n` from values, preventing HTTP response splitting (CWE-113).
  User-controlled values are also wrapped in `sanitize_header_value()` at
  each call site so CodeQL sees the sanitization on the data flow path
- Cleanup is robust: untag, stop server, and delete temp files all happen
  in nested try/finally blocks
- When `--layer-cache` is used with a `registry://` output, the embedded
  registry returns `200` for HEAD checks on cached layers, causing Docker
  to skip their upload entirely. A persistent digest mapping file
  (`{cache_path}.digests`) translates between Docker's compressed digests
  and the DiffIDs used as cache keys

## Filtering Registry Proxy

The `proxy` command (`proxy.py`) runs a persistent Docker Registry V2 server
on localhost that receives pushes, applies filters, and forwards images to a
downstream registry. Unlike `dockerpush://` (which is a single-image-per-session
embedded registry), the proxy handles multiple images concurrently across its
lifetime.

```
occystrap proxy --listen 127.0.0.1:5050 \
    --downstream ghcr.io/myorg \
    -f normalize-timestamps
```

**Architecture:**

The proxy consists of four main components:

- `_ProxyState` - Shared state between HTTP handler threads and the main
  process. Holds temp_dir, the downstream registry's host and repository
  prefix (see *The downstream registry's name*), filter_strs, layer_cache, in-progress
  uploads, completed blobs, blob reference counts, diff_id_map (cross-image
  diff_id tracking for filtered layers), and statistics. All mutations
  protected by a lock. A processing semaphore limits concurrent manifest
  processing (configurable via `--concurrency`, default 4).

- `_ProxyInput(ImageInput)` - Synthetic input that yields `ImageElement`s from
  already-received blobs. Decompresses layers via `StreamingDecompressor` to
  feed uncompressed tar data into the pipeline, matching the interface that
  filters and outputs expect.

- `ProxyRegistryHandler` - HTTP request handler implementing the V2 push-path
  endpoints. The manifest PUT blocks the HTTP response while the image is
  processed through the pipeline and pushed downstream. Multiple manifests
  can be processed concurrently. Returns 201 on success, 500 on failure,
  giving Docker direct error feedback.

- `_KeepAliveHTTPServer` - `ThreadingHTTPServer` subclass that enables
  `SO_KEEPALIVE` on accepted connections, preventing TCP drops during long
  manifest processing.

**Manifest processing flow:**

```
1. Client pushes blobs (layers + config) via standard V2 upload flow
2. Client PUTs manifest
3. Handler parses manifest, extracts referenced blob set
4. Under lock: increment blob refcounts, snapshot blob paths,
   increment active_processing counter
5. Acquire processing semaphore (backpressure)
6. Handler creates _ProxyInput from received blobs
7. PipelineBuilder builds output + filters (fresh per image)
8. Pipeline runs: _ProxyInput.fetch() -> filters -> RegistryWriter
9. Release semaphore, decrement refcounts, delete blobs at refcount 0,
   decrement active_processing
10. On success: 201 to client
11. On failure: 500 to client
```

**Concurrent processing and blob reference counting:**

`ThreadingHTTPServer` creates a new thread for each HTTP request, so
multiple manifest PUTs can arrive simultaneously. A configurable
semaphore (`--concurrency`, default 4) limits how many manifests are
processed concurrently, providing backpressure when many images are
pushed at once.

When two concurrent pushes share blob digests (common for base layers),
reference counting prevents premature deletion. Blob refcounts are
incremented *before* acquiring the semaphore, so blobs are protected
even while a manifest is waiting for a processing slot. Blobs are only
deleted when their refcount reaches zero (i.e., no in-flight manifest
references them).

**Key design considerations:**

- Blocking manifest processing provides natural backpressure and error
  propagation. Docker sees success or failure directly.
- Each image gets a fresh pipeline (PipelineBuilder creates new instances),
  so there is no cross-image state leakage in filters or outputs -- except
  for `diff_id_map`, which intentionally persists across images to track
  how filters transform layer identities.
- A shared `LayerCache` across images enables cross-image layer dedup:
  the first image pays full cost, subsequent images with shared base
  layers skip those layers entirely. `LayerCache` is internally
  thread-safe via its own lock.
- Blob namespace is flat and content-addressed. Two images sharing a
  base layer push the same digest, giving cross-image dedup for free.
- Blob reference counting ensures shared blobs survive until all
  referencing manifests complete processing.
- `run_proxy()` handles SIGINT/SIGTERM gracefully, waiting up to 5
  minutes for in-flight image processing to complete before saving
  the layer cache and exiting.

**Pull-through / full proxy:**

When `--upstream` is specified, the proxy also serves as a pull-through
cache. Clients can pull images via standard Docker V2 GET endpoints.
The proxy checks the downstream registry first (acting as a persistent
cache); on a miss, and on a hit upstream has changed since it was
cached, it fetches from the upstream registry, applies filters, pushes
the filtered image to downstream, then serves it from there.

```mermaid
flowchart TD
    req["Client GET or HEAD<br/>/v2/name/manifests/ref"]
    parse["_parse_v2_path validates the<br/>repository and the reference"]
    reject["404, before any downstream<br/>or upstream request"]
    probe["Probe downstream for the reference"]
    held{"Does downstream hold it?"}
    headmiss["HEAD: 404, and no upstream fetch"]
    fresh{"Does upstream still report the digest<br/>recorded when this process cached the tag?"}
    serve["Serve the downstream copy"]
    lock["Take the per-tag pull lock<br/>and a --concurrency slot"]
    fetch["Fetch upstream, filter, push<br/>downstream, read it back"]
    failed["GET: 502. HEAD: 404.<br/>Counted in images_failed"]

    req --> parse
    parse -->|rejected| reject
    parse -->|accepted| probe
    probe --> held
    held -->|"no, on a HEAD"| headmiss
    held -->|"no, on a GET"| lock
    held -->|yes| fresh
    fresh -->|"fresh, or a digest reference"| serve
    fresh -->|stale| lock
    lock --> fetch
    fetch -->|"downstream answers for the tag"| serve
    fetch -->|"raised, or still not there"| failed
```

A downstream hit is not served unconditionally: *Upstream freshness*
below is what decides, and a HEAD can therefore trigger a full pull.
The downstream probe is a GET or a HEAD according to what the client
asked for, which is why the flowchart does not name a method for it.

Pull-through reuses the existing pipeline infrastructure:
- `_build_output_pipeline()` constructs the filter chain + registry
  output (shared with the push path)
- `_run_pipeline()` executes the fetch/filter/output loop
- `input_registry.Image` provides authenticated upstream reads
- Cached `input_registry.Image` instances per repo provide
  authenticated downstream reads (token caching, streaming)

Per-image locks (`pull_locks`) prevent duplicate upstream fetches
when multiple clients request the same image concurrently. A
double-check pattern re-verifies the downstream cache after
acquiring the lock. The processing semaphore is shared between
push and pull paths for unified backpressure.

Pull statistics (`images_pulled`, `pull_cache_hits`,
`pull_cache_misses`, `pull_cache_stale`) are logged at shutdown
alongside push stats. That shutdown summary is the only place the
proxy reports them; a `/stats` endpoint is deferred work.

A copy which fails after the response has started cannot be reported
in the response: the status line and the headers have gone out, so a
second status line would be written into the middle of the body.
`_proxy_downstream_response()` therefore logs the cause, stops
copying and closes the connection, which leaves the client with a
short body on a closed connection -- how a truncated transfer is
signalled. For the same reason the blob GET and HEAD handlers answer
a 404 only while the response has not started yet.

**Trust model: who may push through the proxy:**

`occystrap proxy` can serve two populations at once -- clients which
push images through it to be filtered, and, with `--upstream`, clients
which pull through it from an upstream registry. Both share one layer
cache and one `filters_hash`, and that sharing is deliberate: it is
what lets a pull-through reuse a layer a push already filtered.

The cache is keyed on `diff_id`, the digest of a layer's *uncompressed*
bytes. On the push path that value is read from the config blob the
pushing client supplied, and it is not verified against the layer bytes
which arrived -- hashing every decompressed layer again on a hot path
is real work, and the proxy exists to filter images for an operator who
already controls what is pushed to it. **A client allowed to push
through the proxy is therefore trusted as far as the operator who
started it is.**

Two things follow from that, and both are the cache working as designed
with a key nobody checked:

- A push which claims a `diff_id` it does not have installs that
  association in the shared cache. A later pull-through whose upstream
  image genuinely has that `diff_id` takes the cache hit and writes the
  pusher's blob digest into the manifest it pushes downstream, without
  ever fetching the real layer from upstream.
- On a cache hit the layer is not uploaded and the recorded digest goes
  into the manifest, so a pusher can assemble a manifest referencing
  content it never supplied.

So, operationally: do not expose a proxy's push endpoints to clients
you would not trust with its downstream credentials, and do not mix a
push population and a pull-through population on one proxy unless both
are trusted equally. Separating them costs two proxies and the layer
cache sharing between them, which is the only thing that sharing buys.

Verifying the claimed `diff_id` against the bytes received -- hashing
the decompressed layer on the push path and rejecting a mismatch --
would remove the assumption rather than document it. That is the change
to make if mixed populations are ever wanted; the position recorded
here is the one the code implements today.

Nothing enforces that trust in the proxy itself. There is no
authentication on any endpoint and no TLS on the listener: the whole
access control is the `127.0.0.1:5050` default for `--listen`, which
Docker trusts without certificate configuration. `--listen` takes any
address `socket.bind()` will accept, and binding a routable one serves
an unauthenticated registry that writes to the downstream registry with
the operator's credentials. Nothing warns
([occystrap#262](https://github.com/shakenfist/occystrap/issues/262)).
Token authentication was ruled out when the proxy was designed, on the
grounds that localhost binding was the deployment, and the answer to a
wider one is still a reverse proxy in front rather than auth in here.

Two capabilities are absent on purpose. The proxy implements no catalog
or tag-listing endpoint, because `docker push` queries neither, and it
has no resumability: if it dies mid-image the push is re-run, and
`kolla-build` can be configured to retry. Neither is a gap to be
filled by anyone who has not first found a client that needs it.

**Request path validation:**

Which request paths the proxy will act on at all is decided in one
place, `occystrap/proxy_paths.py`, before any handler asks anything of
the downstream or upstream registry. A reader asking why a push got a
400, or what repository names the proxy accepts, should look here
rather than under freshness: the answer guards every downstream URL,
not just the freshness probe.

- `V2PathMixin._parse_v2_path()` validates both halves of a V2 path
  against the registry API's grammar: repository components of
  `[a-z0-9]+` joined by `.`, `_`, `__` or runs of `-`, the whole
  repository name bounded at 255 characters, and a reference which is
  either a tag of at most 128 characters or a digest, with the whole
  reference bounded at 256 characters -- the digest branch of the
  pattern bounds neither of its halves, so the length is checked
  separately. Anything else returns `(None, None)`.
- That is not cosmetic. Every handler interpolates both halves into a
  URL the proxy then requests of its own accord -- the downstream
  manifest and blob URLs, and the credentialed upstream freshness
  probe -- and httpx resolves dot segments before sending, so a path
  component of `..` does not reach the registry as a literal: it moves
  that request, with its credentials, to an unrelated path on that
  host. Validating where the two halves are first extracted is what
  keeps every caller safe, rather than each URL builder having to
  remember.
- The rejection is `(None, None)` rather than a placeholder repository
  name because every name the grammar admits is also a repository a
  client may legitimately ask for, so a placeholder leaves the callers
  unable to tell a rejection from a real request for that name. Each
  handler answers the rejection itself: 400 from the manifest PUT, and
  404 from the manifest and blob GET and HEAD handlers. A rejected PUT
  answered any other way is pushed to downstream under the
  placeholder's name and the client is told 201; a rejected GET spends
  a `--concurrency` slot and an upstream round trip.
- The blob upload handlers (`do_POST`, `do_PATCH` and the upload
  `PUT`) do not parse the repository name, and `do_HEAD`'s local-blob
  branch answers from `state.blobs` before any validation. The
  manifest PUT is where a push is refused, which is the point at which
  a repository name would otherwise reach the downstream registry.

**The downstream registry's name:**

`--downstream` is a registry host optionally followed by a repository
prefix, which `ghcr.io/myorg` -- the form every example here uses --
makes the documented default rather than an edge case. The two halves
are not interchangeable: the host is a URL's authority, while the
prefix is part of a repository name, so it belongs after `/v2/` in a
URL, in the name written downstream, and in the auth scope asked of
the downstream registry.

`uri.split_registry_spec()` splits them, `_ProxyState` does that once
at construction and keeps no un-split value, and
`_ProxyState.downstream_repository()` is what composes a client's
repository name with the prefix. Every downstream read, write and auth
scope goes through it, so a prefix reaches all of them or none: the
push destination, the cached `input_registry.Image` used for
authenticated reads, and the manifest and blob URLs. Passing the
un-split value where a host belonged pushed `ghcr.io/myorg` plus
`kolla/nova-api` to `ghcr.io/kolla/nova-api`, and built pull URLs of
`https://ghcr.io/myorg/v2/...`, which no registry serves -- a registry
answers its API at the host root.

**Upstream freshness:**

A downstream hit only means downstream holds a manifest for the tag,
not that upstream still agrees. The logic that decides whether a cached
manifest may be served lives in `occystrap/proxy_freshness.py`:

- `FreshnessChecker` records, per `repo:tag`, the upstream manifest
  digest observed when the cache was filled and when upstream was last
  consulted, and does the comparison. The upstream request reaches it
  as an injected callable, so it is testable without a network.
- `UpstreamManifestProbe` is that callable, and the request itself is
  `Image.head_manifest_digest()` in `occystrap/inputs/registry.py`: a
  HEAD for the tag, returning its `Docker-Content-Digest`. It offers
  `constants.MANIFEST_ACCEPT_TYPES`, which is also what the proxy's own
  fetch of a tag offers, because a narrower `Accept` makes a registry
  answer a multi-arch tag with a platform manifest instead of the
  index, and that digest would never match the recorded one. The list
  is one constant rather than a copy per call site for that reason: two
  copies which drifted apart would report every multi-architecture tag
  stale on every request for ever, with nothing raised and only
  `pull_cache_stale` climbing.
- `FreshCacheReadMixin` is the read path the manifest GET and HEAD
  handlers share: probe downstream, check freshness, and on a stale
  copy take the per-tag lock and fetch again.

The comparison is between upstream's digest now and the upstream
digest recorded when the cache was filled. It is never made against the
digest of the manifest downstream holds. The downstream manifest is
regenerated by the push path rather than copied: it is serialised
afresh, always as a Docker manifest V2, with layer and config digests
reflecting whatever the filter chain did. Its digest therefore differs
from upstream's for OCI images, for multi-arch images resolved to one
platform, and for any filtered image. Comparing the two would report
stale on essentially every request and turn the cache off.

Behaviour:

- `--upstream-check-interval` of 0 (the default) checks on every
  request; a higher value rate-limits checks per `repo:tag`. The
  interval is measured from when upstream was last consulted, whether or
  not it had changed. It has no effect without `--upstream`.
- An unreachable upstream serves the cached content rather than
  failing, for any tag this process has already fetched: an upstream
  outage does not take those tags down. It is not a fallback to the
  cache in general, though. A tag with no freshness record is stale
  before the probe is reached -- which after a restart is every tag
  downstream holds -- and the fetch that follows fails hard: 502 on a
  GET, 404 on a HEAD, for content the downstream registry is still
  holding, each attempt having taken the per-tag lock and a
  `--concurrency` slot. Nor does the rate limiting apply to it, since
  that path never records a check time. A check which could be
  completed but failed does still count as a check, so
  `--upstream-check-interval` rate-limits the retrying rather than
  letting an outage mean a failed probe on every request. The probe's
  `Image` is built with `retries=0` for the same reason: a check whose
  failure is non-fatal by design buys nothing by retrying, and the
  default budget would spend seconds of backoff sleeps inside a
  handler thread on every probe while upstream was down.
- Records are in memory only, so a proxy restart causes one re-fetch
  per `repo:tag`. This is a known cost and deliberate: the alternative
  is serving content whose freshness is unknown.
- The records and the probe's per-repository `Image` cache are
  session-lifetime, in the same spirit as the proxy's
  `served_manifests`: neither is pruned. A record is one small dict
  entry per tag, but each `Image` holds per-thread httpx clients, so a
  deployment fronting very many repositories should bound the Image
  cache (LRU or TTL). The probe is built lazily and only when
  `--upstream` is set, so a push-only proxy pays nothing for it.
- If upstream omitted `Docker-Content-Digest` when the cache was
  filled, freshness is unverifiable and the tag is re-fetched. The
  check time is still updated, so `--upstream-check-interval`
  rate-limits these re-fetches like any other check.
- HEAD requests are checked too. A HEAD on a tag whose upstream digest
  changed re-processes before answering, because a client that already
  holds an image HEADs first and stops if the digest matches. A HEAD on
  a tag downstream does not hold at all is still a 404 and triggers no
  upstream fetch.
- That makes a stale HEAD as expensive as a pull. It takes the per-tag
  pull lock, acquires `processing_semaphore` and blocks until the image
  has been fetched, filtered and pushed, which for a multi-GB tag can
  exceed the shorter timeout a client usually applies to a manifest
  HEAD. HEAD traffic can therefore occupy all `--concurrency` slots and
  starve concurrent pushes, which share that budget.
  `--upstream-check-interval` is the lever for a HEAD-heavy workload:
  within the interval a HEAD is answered from the cache without
  touching upstream or the semaphore.
- A reference which is a digest rather than a tag
  (`/v2/name/manifests/sha256:...`, which containerd and Kubernetes
  request routinely) is never checked. A digest names immutable
  content, so upstream cannot answer it with anything other than what
  downstream already holds: a downstream hit on one is a hit by
  definition, with no upstream request at all. Checking it would spend
  a probe which can never report a change, and the first request for
  each digest -- which has no freshness record -- would be
  unverifiable and re-fetch the whole image for nothing.
- A failure during a HEAD is answered as a 404, as it was before
  freshness checking existed, but the region that covers is now the
  whole read path. Such a failure is logged at warning level and
  counted in `images_failed`, so a silently 404-ing HEAD is
  diagnosable rather than indistinguishable from a tag which does not
  exist. The GET path guards the same region for the same reason and
  answers 502: left unguarded, a non-404 failure from either
  downstream probe escaped the handler to `ThreadingHTTPServer`, so
  the client saw a dropped connection rather than a status and
  `images_failed` did not account for it.
- The shutdown summary includes a count of stale re-fetches
  (`pull_cache_stale`), counted once per re-fetch by both manifest
  handlers. It counts every re-fetch the freshness check provoked and
  which then produced something to serve, not only the ones upstream
  had really changed: an absent record (every tag after a restart) and
  a recorded digest of `None` both count, so on a freshly started
  proxy the figure is dominated by tags whose freshness was merely
  unknown. A re-fetch which raised, or which succeeded but left
  downstream unable to answer for the tag, is counted in
  `images_failed` instead, so the two counts partition the re-fetches
  rather than overlapping. A GET's re-fetch is counted as a cache miss
  as well; a HEAD's is not, because a HEAD is not a pull, so this
  count is not a subset of the misses and can exceed them under
  HEAD-heavy traffic.
- The probe is a credentialed request built from the repository and
  reference the client's own path supplied, which is why those are
  validated where they are extracted: see *Request path validation*
  above.
- Staleness is decided once per request, before the per-tag pull lock
  is taken, and the verdict is not revisited under it. What the thread
  holding the lock checks instead is whether the tag's freshness
  record has been replaced since, which says that another thread
  re-fetched the tag and that what downstream holds now is what it
  put there. Asking the checker a second time cannot answer that
  question: the check is rate limited, so inside the interval the
  second call answers from the first call's timestamp and reports a
  tag the first call had just found stale as fresh. That is a
  re-fetch which never happens and a stale copy served for the life
  of the record, in the mode `--upstream-check-interval` exists to
  enable.

## Parallel Downloads

The registry input (`inputs/registry.py`) uses `ThreadPoolExecutor` for parallel
layer downloads:

```
fetch() generator
    └── Yield config file first (synchronous)
    └── Submit all layer downloads to ThreadPoolExecutor
    └── If ordered=True: yield layers in manifest order
    └── If ordered=False: yield layers as downloads complete
        (each with layer_index for reordering)

_download_layer() worker
    └── Fetch layer blob from registry
    └── Decompress to temp file with hash verification
    └── Retry on connection failures (exponential backoff)
```

Key design considerations:
- All layers are downloaded in parallel to maximize throughput
- When `ordered=True`, layers are yielded in manifest order despite
  parallel download
- When `ordered=False`, layers are yielded as downloads complete via
  `as_completed()`, with `layer_index` set for manifest reconstruction
- Authentication token updates are protected by a threading lock
- The `max_workers` parameter controls parallelism (default: 4)
- Temp files are cleaned up after each layer is processed
- Temp file location is configurable via `--temp-dir` CLI option

## Parallel Compression and Uploads

The registry output (`outputs/registry.py`) uses `ThreadPoolExecutor` for both
layer compression and uploads in parallel:

```
process_image_element() called for each layer
    └── Read layer data
    └── Submit (compress + upload) task to ThreadPoolExecutor (non-blocking)
    └── Main thread continues to next layer immediately

finalize()
    └── Wait for all compression/upload futures to complete
    └── Collect layer metadata from futures (in submission order)
    └── Check for any failures
    └── Push manifest only after all blobs uploaded
```

Key design considerations:
- Both compression and upload run in the thread pool, allowing multiple layers
  to compress simultaneously on multi-core systems
- Layer order is preserved by tracking `layer_index` on each future and
  sorting at finalize time
- Progress is reported every 10 seconds during the wait phase
- Authentication token updates are protected by a threading lock for
  thread-safety
- The `max_workers` parameter controls parallelism (default: 4)
- Granular timing is collected per-layer (compress time, upload time, input
  size) using a thread-safe lock, and reported in the summary line
- Upload skip count tracks how many blobs already existed in the registry
- Cross-invocation layer cache (`--layer-cache`) skips layers that were
  previously processed with the same filter configuration and whose
  compressed blobs still exist in the target registry

## Where parallelism was deliberately not added

The parallelism above is on the input side and inside the registry
output. The output writers themselves write synchronously, and that was
measured rather than overlooked: an attempt to parallelise them was
analysed and scoped down to one change, `os.rename()` in `DirWriter`
(see *`dir://` output* in [performance.md](/components/occystrap/performance/)).

- **Parallel `DirWriter` writes.** The input's thread pool is not
  blocked by the write; only the *yield* of the next completed download
  is. So a synchronous write costs something only when several layers
  finish downloading at once *and* the disk is slower than the download
  rate, which is the reverse of the usual case. Writing layers from a
  pool would add a copy, not remove one, because the data is already in
  a temp file and `os.rename()` already places it in O(1).
- **Batching `RegistryWriter`'s blob-exists checks.** The HEAD check
  runs inside the thread pool already, so the pool does not stall on
  it; there is nothing to batch.
- **Input buffer-ahead for `tar://` and `docker://`.** Both write a
  single stream and cannot be parallelised internally. Buffering the
  input ahead of them does not help either: the input already downloads
  in parallel, and what waits is the yield of an element the writer has
  not consumed yet. A producer-consumer queue between input and output
  moves that wait without removing it.
- **Writing layers through in their compressed form** when no
  content-modifying filter is configured would save the decompress and
  recompress. It is not done, and is not simply deferred: `--compression`
  means the output's bytes are chosen rather than copied, and post-write
  verification checks `diff_id`s, which are digests of the
  *uncompressed* bytes. Nothing has measured CPU as the bottleneck --
  every measurement so far has pointed at the network -- so the
  complexity has no evidence behind it yet.

The concurrency primitive throughout is `ThreadPoolExecutor` rather
than asyncio or multiprocessing. Every stage is I/O-bound on a socket
or a disk, so the GIL is not what limits throughput, and threads keep
one model across layer downloads, multi-image processing, compression
and uploads. Moving to `httpx.AsyncClient` is the change to reach for
if a measurement ever shows thread contention capping throughput at
high `-j`; none has.

`tools/benchmark.sh` is deliberately not a CI job and deliberately not
a `--benchmark` flag on the CLI. CI runners here are shared and
ephemeral, so a timing job would measure the runner at least as much as
the code, and regression detection would need a dedicated stable
machine. Keeping it a script in `tools/` also keeps a testing concern
out of the command surface and lets it change outside the release cycle.

## Out-of-Order Layer Delivery

The pipeline supports out-of-order layer delivery to maximize throughput.
Outputs declare whether they need layers in manifest order via the
`requires_ordered_layers` property:

| Output | `requires_ordered_layers` | Reason |
|--------|---------------------------|--------|
| `dir` (expand=True) | `True` | Whiteout processing needs order |
| `oci` | `True` | Inherits from DirWriter with expand |
| `dir` (expand=False) | `False` | Just writes files |
| `tar` | `False` | Manifest built at finalize |
| `docker` | `False` | Manifest built at finalize |
| `registry` | `False` | Manifest built at finalize |
| `mounts` | `False` | Just writes files |

When the output declares `requires_ordered_layers = False`:
1. `_fetch()` in `main.py` passes `ordered=False` to the input's
   `fetch()` method
2. The input yields `ImageElement` objects with `layer_index` set to the
   layer's position in the manifest
3. The output stores layers with their indices and reconstructs the
   correct manifest order in `finalize()`

This eliminates unnecessary waiting in the registry input (layers are
yielded via `as_completed()` instead of waiting for each in sequence)
and reduces temp file buffering in the Docker input.

Filters propagate `requires_ordered_layers` from their wrapped output,
so the entire filter chain respects the final output's ordering needs.

## Cross-Invocation Layer Cache

The `layer_cache.py` module provides a persistent cache that maps input layer
DiffIDs to their compressed output digests. Under `occystrap proxy` a
DiffID is whatever the pushing client's config blob claimed, which is
why that command assumes its pushing clients are trusted: see *Trust
model* under the proxy above. When pushing multiple images that
share base layers (common in CI), the cache allows subsequent invocations to
skip layers entirely -- no fetch, no filter, no compress, no upload.

```
fetch_callback(digest)        # one call per yielded layer element
    └── Record digest on the original-DiffID FIFO
    └── Check cache for (digest, filters_hash)
    └── If found: HEAD request to verify registry still has blob
    └── If registry has blob: skip layer entirely
    └── If not: process normally

skip_probe(digest)            # pre-fetch probe only; no FIFO side effect
    └── Same cache + HEAD check as fetch_callback, without recording

_compress_and_upload_layer()
    └── After successful compress + upload: record to cache

finalize()
    └── Save cache to disk (atomic write via temp file + rename)
```

Key design considerations:
- Cache keyed by `(input_diffid, filters_hash)` so different pipeline
  configurations get separate entries
- Original DiffIDs are tracked via a FIFO queue appended to in
  `fetch_callback` and consumed in `process_image_element`, because
  content-modifying filters (ExcludeFilter, TimestampNormalizer)
  recalculate the layer hash — the cache must record under the original
  DiffID, not the transformed one. This relies on exactly one
  `fetch_callback` per yielded layer, so the dockerpush pre-fetch skip
  probe calls `skip_probe` instead (a side-effect-free variant that makes
  the same decision without touching the FIFO); using `fetch_callback`
  there would misalign the queue and record layers under the wrong DiffID
- `filters_hash` is computed from the serialized filter chain **and**
  compression type, so gzip vs zstd pipelines do not share entries
- Registry blob existence is verified on each run (`HEAD` request) to handle
  registry garbage collection
- Cache file is JSON, stored at the path specified by `--layer-cache`
- Atomic save via temporary file and `os.replace` prevents corruption
- Cache statistics (hits) are included in the summary line

## Layer Compression

The `compression.py` module provides unified handling for layer compression
formats:

- **Detection**: Magic byte and media type detection for gzip/zstd
- **Streaming decompression**: Used by registry input for downloading layers
- **Streaming compression**: Used by registry output for uploading layers
- **Configurable output**: `--compression` CLI option (gzip default, zstd
  optional)
- **Deterministic output**: gzip uses `mtime=0` to suppress header timestamps;
  zstd is inherently deterministic (no timestamps in format)

Deterministic compression is important for blob deduplication: the registry
output checks if a blob already exists before uploading (`HEAD` on the blob
digest), and this only works when identical input always produces the same
compressed output with the same SHA256 digest.

Media type constants in `constants.py` define Docker and OCI layer types:
- `MEDIA_TYPE_DOCKER_LAYER_GZIP` / `MEDIA_TYPE_DOCKER_LAYER_ZSTD`
- `MEDIA_TYPE_OCI_LAYER_GZIP` / `MEDIA_TYPE_OCI_LAYER_ZSTD`

## HTTP Layer

Registry HTTP communication uses httpx (`util.py`), providing connection
pooling, HTTP/2 support, and structured retry/rate-limiting.

### httpx and Connection Pooling

All registry-facing HTTP requests go through `util.request_url()`, which uses
httpx instead of requests. Since `httpx.Client` is not thread-safe, each
worker thread in a `ThreadPoolExecutor` gets its own client via the
`ThreadSafeClientMixin` in `util.py`. The main thread is seeded with the
primary client, and worker threads lazily create their own:

```python
# util.py — shared mixin used by Image and RegistryWriter
class ThreadSafeClientMixin:
    def _init_thread_clients(self): ...
    def _get_thread_client(self): ...
    def _close_thread_clients(self): ...
```

The `create_client()` factory in `util.py` creates each client with connection
pooling and optional HTTP/2:

```python
limits = httpx.Limits(
    max_connections=20,
    max_keepalive_connections=10)
client = httpx.Client(
    http2=True,
    limits=limits,
    follow_redirects=True,
    timeout=httpx.Timeout(30.0, connect=10.0))
```

When no client is provided to `request_url()`, a temporary client is created
and closed after the request — this is the fallback for one-off calls.

**Docker daemon communication** (`inputs/docker.py`, `inputs/dockerpush.py`,
`outputs/docker.py`) still uses `requests-unixsocket` for Unix domain socket
access, since httpx does not natively support Unix sockets. This code is not
affected by the httpx migration.

### HTTP/2

httpx negotiates HTTP/2 via ALPN during TLS handshake. If the registry
supports HTTP/2, it is used automatically; otherwise, httpx falls back to
HTTP/1.1. HTTP/2 provides multiplexed streams over a single connection, which
can reduce latency when many requests are in flight (e.g., parallel layer
downloads/uploads).

### Retry Logic

`request_url()` retries on transient failures with exponential backoff
(base 2 seconds):

- **429 (Too Many Requests)**: Respects the `Retry-After` header when present;
  otherwise uses exponential backoff. Retried up to `retries` times.
- **5xx (Server Errors)**: Retried with exponential backoff.
- **Connection errors** (`httpx.ConnectError`, `httpx.RemoteProtocolError`,
  `httpx.ReadError`): Retried with exponential backoff.

The retry count defaults to 3 and is configurable via the `--retries` CLI
flag or `OCCYSTRAP_RETRIES` environment variable.

### Rate Limiting

The `RateLimiter` class in `util.py` implements a simple token-bucket algorithm
that enforces a maximum request rate (requests per second). It is thread-safe,
using a lock to ensure correct spacing across parallel download/upload threads.

Rate limiting is enabled via the `--rate-limit` CLI flag or
`OCCYSTRAP_RATE_LIMIT` environment variable. When set, every call to
`request_url()` calls `rate_limiter.acquire()` before making the HTTP request,
blocking if needed to maintain the configured rate.

### CLI integration for retries and rate limiting

The `--retries` and `--rate-limit` global CLI options are stored in the Click
context and passed through `PipelineBuilder` to `Image`, `RegistryWriter`, and
`QuayClient` constructors, which forward them to `create_client()` and
`request_url()`.
