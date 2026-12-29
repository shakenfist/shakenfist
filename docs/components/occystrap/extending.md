# Extending occystrap

How to add a filter, an input, an output, a command or a proxy route,
and which existing class to copy for each. This page moved out of
`AGENTS.md`, which is loaded into every session and so pays for each
line on every task, whether or not the task extends anything.

Read [reading-guide.md](/components/occystrap/reading-guide/) first if you have not read
the code before: it gives the order, this page gives the recipes. The
contracts the recipes rest on are in [pipeline.md](/components/occystrap/pipeline/), and
the invariants you must not break while following them stay in
`AGENTS.md`.

## Adding to the pipeline

### Adding a New Filter

1. Create a new file in `occystrap/filters/` (e.g., `myfilter.py`)
2. Subclass `ImageFilter` from `occystrap.filters.base`
3. Implement `process_image_element(element)` taking an `ImageElement`
4. Export from `occystrap/filters/__init__.py`
5. Register in `PipelineBuilder.build_filter()` in `occystrap/pipeline.py`

Template for a filter that modifies layers:

```python
from occystrap import constants
from occystrap.filters.base import ImageFilter

class MyFilter(ImageFilter):
    def __init__(self, wrapped_output, option=None,
                 temp_dir=None, diff_id_map=None):
        super().__init__(wrapped_output, temp_dir=temp_dir,
                         diff_id_map=diff_id_map)
        self.option = option

    def process_image_element(self, element):
        if element.element_type == constants.CONFIG_FILE:
            self._buffer_config(element)
        elif (element.element_type == constants.IMAGE_LAYER
                and element.data is not None):
            # Process the layer, return modified data and new name
            new_data, new_name = self._process_layer(element.data)
            self._record_new_diff_id(
                new_name, element.layer_index,
                original_hex=element.name)
            try:
                self._wrapped.process_image_element(
                    constants.ImageElement(
                        element.element_type, new_name,
                        new_data,
                        layer_index=element.layer_index))
            finally:
                # Clean up temporary files
                pass
        else:
            if element.element_type == constants.IMAGE_LAYER:
                self._skip_layer(element.layer_index)
            self._wrapped.process_image_element(element)
```

Content-modifying filters must accept `diff_id_map` and forward it to the
base class. This enables cross-image diff_id tracking in proxy mode (see
`_forward_buffered_config` in `filters/base.py`). The `original_hex`
parameter to `_record_new_diff_id` records the `original -> filtered`
mapping. Register the `diff_id_map` kwarg in `PipelineBuilder.build_filter`.

### Adding a New Input Source

1. Create a new file in `occystrap/inputs/`
2. Subclass `ImageInput` from `occystrap.inputs.base`
3. Implement `image`, `tag` properties and `fetch()` method
4. Register in `PipelineBuilder.build_input()` in `occystrap/pipeline.py`

### Multi-Image Input (quay:// pattern)

The `quay://` scheme is a **multi-image resolver**, not an `ImageInput`
subclass. It resolves a single URI into a list of `(registry, image, tag)`
tuples, then the command (`info` or `process`) loops over them, creating a
standard `registry.Image` input for each. The `PipelineBuilder` has no
knowledge of `quay://` — resolution happens before the pipeline is built.

Key files:
- `occystrap/quay.py` - `QuayClient` (API v1 wrapper) and `resolve_quay_uri()`
- `occystrap/uri.py` - `parse_quay_uri()` and `quay` in `INPUT_SCHEMES`
- `occystrap/main.py` - `_resolve_quay_images()`, `_info_multi()`,
  `_process_multi()`

To add a similar multi-image scheme for another registry (e.g., Docker Hub,
ghcr.io), follow the same pattern: add a client module, a URI parser, a
resolver function, and detect the scheme in `_resolve_quay_images()` (or
rename it to a more generic helper).

### Adding a New Output Writer

1. Create a new file in `occystrap/outputs/`
2. Subclass `ImageOutput` from `occystrap.outputs.base`
3. Implement `fetch_callback()`, `process_image_element()`, `finalize()`
4. Optionally override `verify(full=False)` for post-write output verification.
   Record expectations during `process_image_element()` and check them in
   `verify()`. See `DirWriter` for a reference implementation.
5. Register in `PipelineBuilder.build_output()` in `occystrap/pipeline.py`
6. Add the scheme to `OUTPUT_SCHEMES` in `occystrap/uri.py`

## Which class to copy

For anything the pipeline already does once, copy the existing class
rather than writing from the base class:

- **Search for files in layers**: Use `SearchFilter` as reference
- **Modify layer contents**: Use `TimestampNormalizer` or `ExcludeFilter` as
  reference (they rewrite tarballs)
- **Record layer metadata**: Use `InspectFilter` as reference (accumulates
  state across elements and writes output in `finalize()`)
- **Passthrough filter**: Check element type, process if needed, always call
  `self._wrapped.process_image_element()` to pass data through
- **Write to Docker daemon**: Use `DockerWriter` as reference (builds tarball
  in memory and posts via API)
- **Push to registry**: Use `RegistryWriter` as reference (uploads blobs and
  manifest via Docker Registry HTTP API V2)
- **Layer caching**: Use `LayerCache` in `layer_cache.py` for cross-invocation
  caching of processed layers. Integrated into `RegistryWriter` via
  `fetch_callback` (skip cached layers) and `_compress_and_upload_layer`
  (record new entries). Cache is filter-aware via `filters_hash`.
- **Handle layer compression**: Use `compression.py` module for detecting and
  handling gzip/zstd compressed layers. Media type constants are in `constants.py`.
- **Add new compression format**: Extend `compression.py` with detection magic,
  `StreamingDecompressor`/`StreamingCompressor` classes, and media type mapping
- **Access image metadata without downloading layers**: Use
  `get_manifest()` and `get_config()` on the input source. Registry inputs
  provide both, docker/tarfile inputs provide config only, dockerpush provides
  neither. See `_build_info()` in `main.py` for an example of handling all
  cases gracefully.
- **Add a new metadata-only command**: Follow the `info` command pattern --
  take a `SOURCE` argument, use `PipelineBuilder.build_input()` to get an
  input, call `get_manifest()`/`get_config()` for metadata, and use the
  `-O`/`--output-format` global option for text/JSON output
- **Add a new validation command**: Follow the `check` command pattern --
  use `check.py` module with `CheckResults` accumulator for errors/warnings/
  info, separate metadata checks (fast mode) from layer checks (full mode),
  and exit non-zero on errors for CI integration
- **Add a new standalone command**: Follow the `proxy` command pattern in
  `main.py` (`proxy_cmd`) -- add a Click command that doesn't use the
  standard `process` SOURCE/DESTINATION arguments. The proxy command builds
  its own pipeline per received image using `PipelineBuilder` directly
- **Create a synthetic input**: Follow `_ProxyInput` in `proxy.py` as a
  reference for creating an `ImageInput` subclass that yields
  `ImageElement`s from data already in memory or on disk (rather than
  fetching from a remote source)

Proxy work has invariants of its own -- what must be mutated under
`state.lock`, what the push path is allowed to trust, and which helper
a new read path must go through. Those stay in `AGENTS.md` under
*Common Tasks*, because getting one wrong is a defect rather than a
style mismatch.
