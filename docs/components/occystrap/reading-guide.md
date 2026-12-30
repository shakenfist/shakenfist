# Reading guide

An order to read occystrap's code in, for somebody who has never
opened the repository before. Read it top to bottom and you will have
seen every major module and how they connect. It names code by symbol
rather than by line number, so it survives the next refactor.

Keep [pipeline.md](/components/occystrap/pipeline/) open beside the first half and
[internals.md](/components/occystrap/internals/) beside the second. This guide says what to
look at; those two say why the code is shaped that way.

## Conventions that hold everywhere

State these to yourself once, rather than deducing them a file at a
time:

- **Everything is a pipeline.** One input, zero or more filters, one
  output. A filter *is* an output (`ImageFilter` subclasses
  `ImageOutput`), which is what lets filters chain and what lets the
  last filter be the output.
- **The unit of flow is `ImageElement`**, in `constants.py`: a config
  file or one layer, carrying a file-like `data` and sometimes a
  `temp_path`. An element whose `data` is `None` was skipped by the
  input's fetch callback, and every output has to cope with that.
- **Layers travel uncompressed, keyed by diff_id.** Inputs decompress
  and outputs recompress. A digest in the code is either a diff_id
  (uncompressed) or a registry digest (compressed) and the two are
  never interchangeable; most registry bugs in this repository have
  been one used where the other belonged.
- **occystrap is a CLI, never imported as a library.** `__init__.py`
  monkeypatches a logging handler at import time on that basis, and
  says what to do if it stops being true.
- **Logs go to stderr, results to stdout.** `tools/check-log-levels.sh`
  enforces a budget on how much a run may say; see
  *Log level check* in [development.md](/components/occystrap/development/).
- Python is wrapped at 120 characters, which is set in
  `tools/flake8wrap.sh` rather than in a flake8 config file, and uses
  single quotes except in docstrings. `AGENTS.md`'s *Key Patterns* has
  the patterns a reader cannot infer from one file.

## The order

### 1. The front door

- **`occystrap/main.py`** -- every CLI command, in `click`. Read
  `cli()` for the global options, then `process_cmd()`, which is the
  whole product in one place: it resolves a `quay://` source to a list
  of images, then hands one image to `_process_single()` or many to
  `_process_multi()`, and prints a summary. Follow `_process_single()`
  into the pipeline. Then skim `search_cmd()`, `info_cmd()`,
  `check_cmd()` and `proxy_cmd()` for what else the tool does. Stop at
  the *Legacy commands* banner near the bottom: everything after it is
  a deprecated alias kept for compatibility and delegates to the same
  code you have just read. Note that `search_cmd()` takes
  `--script-friendly` where the rest of the CLI takes `-O`
  (occystrap#258).
- **`occystrap/uri.py`** -- how `registry://`, `docker://`,
  `dockerpush://`, `quay://`, `tar://`, `dir://` and `oci://` are
  parsed, and `parse_filter()` for the filter mini-language. Small,
  self-contained, and worth reading in full before anything that
  consumes a parsed URI.
- **`occystrap/pipeline.py`** -- `PipelineBuilder` turns those parsed
  URIs into objects. This is the map from scheme to class; read it and
  you know which file to open for any command line.

### 2. The contracts

Three short abstract base classes. Read all three before any concrete
implementation, because every later file is a variation on them:

- **`occystrap/inputs/base.py`** -- `ImageInput`, and `always_fetch()`,
  the default fetch callback. The callback is how an output tells an
  input not to bother fetching a layer it already has.
- **`occystrap/outputs/base.py`** -- `ImageOutput`, its summary
  counters, and `verify()`. Read the paragraphs in
  [pipeline.md](/components/occystrap/pipeline/) about what `verify()` does *not* do: it
  checks the output against what the writer recorded, not against the
  source, and that is deliberate because a filter is allowed to change
  the bytes.
- **`occystrap/filters/base.py`** -- `ImageFilter`, the decorator that
  makes chaining work, and the diff_id recalculation a filter must do
  when it changes a layer's contents.

### 3. Inputs

In increasing order of how much registry protocol they contain:

- **`occystrap/inputs/tarfile.py`** -- the simplest; a good place to
  see the element stream without any HTTP.
- **`occystrap/inputs/registry.py`** -- the Docker Registry V2 client:
  manifest lists, platform selection, authentication.
- **`occystrap/inputs/docker.py`** -- talks to a local Docker or Podman
  daemon over its socket. It is one of three files using
  `requests_unixsocket` rather than the `httpx` client everything else
  goes through, which is the second HTTP stack issue occystrap#268 is
  about.
- **`occystrap/inputs/dockerpush.py`** -- the largest input. It accepts
  a push *from* a Docker daemon rather than pulling, which inverts the
  usual control flow; read it last.

### 4. Filters

Read `normalize_timestamps.py` first, since it is the clearest example
of a filter that rewrites layer contents and therefore has to
recalculate a diff_id. Then `exclude.py`, `inspect.py` and
`search.py`, which read rather than rewrite. The *Security
Sanitization* section of [pipeline.md](/components/occystrap/pipeline/) names the gaps
these deliberately do not close.

### 5. Outputs

- **`occystrap/outputs/tarfile.py`** and **`outputs/directory.py`** --
  the two everyday destinations. In `DirWriter`, look at what the lock
  protects and what it does not: `catalog.json` needs it, layer files
  do not, and [internals.md](/components/occystrap/internals/) says why.
- **`occystrap/outputs/docker.py`**, **`outputs/mounts.py`**,
  **`outputs/ocibundle.py`** -- smaller, each with one trick.
  `mounts.py` is the one that cares about the host filesystem.
- **`occystrap/outputs/registry.py`** -- the push path, and the only
  output that uploads. It is where the layer cache and the compressed
  digest contract meet.

### 6. The proxy

The largest single subsystem, and the one with the most invariants.
Read [internals.md](/components/occystrap/internals/)'s proxy sections first, then:

- **`occystrap/proxy_paths.py`** -- read this *before* `proxy.py`. It
  is the whole answer to "is this a path this proxy will act on?", and
  its module docstring explains why validation lives at extraction
  rather than in each URL builder.
- **`occystrap/proxy_freshness.py`** -- `FreshnessChecker` and
  `UpstreamManifestProbe`. The key invariant is in the docstring: the
  comparison is upstream-now against upstream-when-cached, never
  against the downstream manifest, because the push path regenerates
  that manifest and its digest legitimately differs.
- **`occystrap/proxy.py`** -- the HTTP handler and the pull-through
  cache. Read the *Trust model* section of
  [internals.md](/components/occystrap/internals/) beside it: nothing in this file
  enforces the trust it assumes, and `--listen` takes any address
  (occystrap#262).

### 7. Supporting modules

Open these when a file above sends you to one, or read them together
at the end:

- **`occystrap/util.py`** -- the HTTP layer: `create_client()`,
  `request_url()`, retries, rate limiting, `ThreadSafeClientMixin`.
  Also `execute()`, which runs an interpolated string through a shell
  (occystrap#265), and `safe_path_join()`.
- **`occystrap/compression.py`** -- gzip and zstd detection and
  streaming, by magic bytes and by media type.
- **`occystrap/tarformat.py`** -- why a member is written as USTAR when
  it fits and PAX when it must be. Read
  [tar-format-selection.md](/components/occystrap/tar-format-selection/) beside it.
- **`occystrap/layer_cache.py`** -- the cross-invocation cache. The
  cache key is `(input_diffid, filters_hash)`; the second half is what
  stops a differently filtered layer being served from the cache.
- **`occystrap/quay.py`** -- quay.io's proprietary v1 API, used only by
  `quay://`. [internals.md](/components/occystrap/internals/) explains why the V2 API
  cannot do this job.
- **`occystrap/check.py`** -- the validation rules behind `occystrap
  check`. It validates one platform of a multi-arch image
  (occystrap#256) and does not compare a blob against its declared
  mediaType (occystrap#257).
- **`occystrap/common.py`**, **`occystrap/constants.py`** -- small and
  self-explanatory.
- **`occystrap/progress.py`** -- branches on `sys.stderr.isatty()` at
  construction and behaves differently on each side of that branch, so
  read `occystrap/tests/test_progress.py` beside it: the tests are where
  the throttled non-TTY fallback and the tqdm path are pinned. Two known
  defects are open: manual use without `with` never creates a bar
  (occystrap#276), and the non-TTY path never logs a completion line
  (occystrap#277).

### 8. The tests

- **`occystrap/tests/`** -- the unit suite, `testtools` and
  `CliRunner`. Read `test_filters_diffid.py` first for how carefully
  the diff_id contract is held: a layer already in a filter's
  canonical form comes out byte-identical and keeps its diff_id, so
  the "N of M layers modified" count has to be of the layers that
  changed rather than the layers processed. `test_proxy_paths.py` and
  `test_verify.py` are the other two worth reading as specifications
  rather than as tests.
- **`deploy/occystrap_ci/`** -- the functional suite, which runs
  against real local registries that CI starts. Its
  `tests/tools/` subdirectory holds the tests of this repository's own
  tooling rather than of occystrap.
- **`tools/`** -- CI glue and the source size ratchet. Nothing here is
  read in order; open a script when a workflow sends you to it.

## When the guide stops making sense

If a section here has to apologise for a seam rather than explain it,
that is a finding about the code and not about the document. Write it
down and treat it as the bug report it is.
