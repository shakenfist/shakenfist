# SPICE protocol handling

This page describes how ryll speaks SPICE on the wire: the channel model
and handshake, mouse-mode negotiation, the image encodings it decodes, the
display channel capabilities it advertises, and the keyboard scancode
mapping. See [Architecture](https://github.com/shakenfist/ryll/blob/develop/ARCHITECTURE.md) for where these pieces
sit in the crate layout.

## SPICE Protocol

### Connection Sequence

```mermaid
sequenceDiagram
    participant R as ryll
    participant S as SPICE server

    R->>S: TCP connect (plus TLS handshake on a secure port)
    R->>S: SpiceLinkMess (common and per-channel capabilities)
    S->>R: SpiceLinkReply (capabilities, RSA public key)
    R->>S: Auth mechanism, then RSA-OAEP encrypted password
    S->>R: Auth result
    S->>R: MAIN INIT (session id, mouse modes, agent state)
    R->>S: MAIN ATTACH_CHANNELS
    S->>R: MAIN CHANNELS_LIST
    R->>S: Link and auth again per secondary channel<br/>(display, cursor, inputs, ...)
    loop Event loop
        S->>R: Display, cursor and audio messages
        R->>S: Keyboard and pointer events
    end
```

Ryll sends `ATTACH_CHANNELS` from its `INIT` handler, as spice-gtk does,
without waiting for anything else from the server. spice-server runs a
network test of three `PING`s straight after `INIT`, and ryll used to wait
for the first of them before asking, so a server that sent no `PING` was
never asked and the connection hung. Once the main channel has linked, the
server has 15 seconds in all to send `INIT` and `CHANNELS_LIST`. Past that,
the connection fails with an error naming the message that never came.

### Link capabilities

The link message carries two capability arrays, common and
per-channel, each a list of 32-bit words (word `n` holds bits
`32n` to `32n+31`). By default `perform_link` and
`SpiceClient::connect_channel` advertise ryll's own set: one
common word (`AUTH_SELECTION | AUTH_SPICE | MINI_HEADER`) and one
channel word chosen by channel type (see
[Display Channel Capabilities](#display-channel-capabilities)).

The main channel advertises `SEMI_SEAMLESS_MIGRATE`,
`AGENT_CONNECTED_TOKENS` and `SEAMLESS_MIGRATE`. With
`AGENT_CONNECTED_TOKENS`, the server sends `AGENT_CONNECTED_TOKENS`
instead of `AGENT_CONNECTED` when the guest agent (re)connects, carrying
a fresh agent token window. spice-server resets its token accounting
whenever the agent detaches, so ryll adopts that window rather than
keeping its old count, which could leave both ends waiting on each
other. Channels without their own default (inputs, cursor and the rest)
still advertise the word they always have, without
`AGENT_CONNECTED_TOKENS`, because capability bits mean different things
on each channel type. Playback has its own word, `DEFAULT_PLAYBACK`,
which is `PLAYBACK_OPUS` alone. Ryll plays only Opus and raw PCM, so it
does not offer `PLAYBACK_CELT_0_5_1`; a server with no Opus falls back to
raw PCM, which needs no cap. It does not advertise `PLAYBACK_VOLUME`
either, so a server sends it no `VOLUME` or `MUTE`.

The inputs channel's only capability, `INPUTS_KEY_SCANCODE` (bit 0),
belongs to the server role: spice-server sets it in the word it sends
and handles the raw-scancode key message, and a client tests the
*server's* word before sending one. It never reads a client's copy of
the bit, so ryll -- which sends `KEY_DOWN` and `KEY_UP` only -- means
nothing by the bit its inputs word happens to set, and a server that
leaves the capability out tells every client to use `KEY_DOWN` and
`KEY_UP` instead. The protocol crate names the bit in its
`capabilities` module, so a server-role consumer need not write it
down itself. The cursor channel has no capabilities at all:
spice-protocol defines an enum for every other channel's and none for
it, so there is no bit to name, and a comment in the same module says
so.

A proxy that must forward a real client's capabilities to the
server instead uses `perform_link_with_caps`, or
`SpiceClient::connect_channel_with_caps`, which take the common
and channel words as slices, sent verbatim, and return the
server's `SpiceLinkReply` so the caller can see what the server
offers. Two common capabilities are mandatory on this path. The
server decides whether to expect an auth mechanism selector, and
whether to frame messages with the mini header, from what the
*client advertised*, and this crate only speaks the
selector-then-ticket auth exchange and the mini header. So
advertised caps missing `AUTH_SELECTION` or `MINI_HEADER` are
refused before anything is sent (as are more than 16 words in
either array, the limit ryll's own parsers accept).

The server's reply lists the capabilities it supports, not the
intersection with what was advertised. A reply must list
`AUTH_SELECTION`, `MINI_HEADER` and `AUTH_SPICE` (a server with
SASL enabled offers `AUTH_SASL` instead, and refuses SPICE ticket
auth, which is the only mechanism this crate implements), or it
fails `SpiceLinkReply::check_client_requirements`, which
`connect_channel_with_caps` (and so `connect_channel`) runs before
authenticating. Both refusals are a typed
`LinkError::MissingRequiredCaps` naming what is missing.

A server that refuses the link outright answers with a non-`Ok` error
code in its reply instead, and that reaches the caller as a typed
`LinkRefusal`: `NeedSecured` -- the server will only link over TLS --
has its own variant, and every other code is `LinkRefusal::Other`
carrying the code. The distinction is there for a caller that acts on
it: kerbside's proxy retries the backend leg over TLS for
`NeedSecured` and must not retry any other refusal, and before the
type existed it had only the message text to tell them apart.

### Message Format

All SPICE messages use a 6-byte mini-header, immediately followed
by the payload:

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `message_type` (u16 LE) |
| 2 | 4 | `message_size` (u32 LE) |
| 6 | `message_size` | payload |

### Channel Types

| Channel | Purpose | Message Examples |
|---------|---------|------------------|
| Main (1) | Session control | init, channels_list, ping/pong |
| Display (2) | Graphics | surface_create, draw_fill, draw_copy, draw_blackness, draw_whiteness, draw_invers, copy_bits, draw_opaque, draw_blend, draw_transparent, draw_alpha_blend, mark |
| Inputs (3) | User input | key_down, key_up, mouse_position, mouse_motion (see "Mouse-Mode Negotiation" below) |
| Cursor (4) | Pointer | cursor_set, cursor_move, cursor_hide |
| Playback (5) | Audio playback | playback_start, playback_data, playback_mode, playback_stop |
| Usbredir (9) | USB redirection | vmc_data, vmc_compressed_data (SpiceVMC transport) |
| WebDAV (11) | Folder sharing | vmc_data, vmc_compressed_data (SpiceVMC transport), port_init, port_event |

### Mouse-Mode Negotiation

The SPICE server can drive input dispatch in either of two
mouse modes, and which mode is in effect changes how ryll
sends pointer events:

- **SERVER mode (1, "relative")** — the server expects
  `MOUSE_MOTION` messages with `(dx, dy)` deltas. Common
  on minimal setups without a guest agent. While the server
  has two bunches of pointer messages to acknowledge, deltas
  are added up, and sent when a `MOUSE_MOTION_ACK` makes room
  or before a button event; dropping them would leave the
  pointer short of where the user moved it. spice-gtk does
  this too, with two differences. It sends on every ack, where
  ryll first checks that the ack made room, as clicks can have
  filled the window beyond it. And at a button event it changes
  the button state before it sends the motion, where ryll does
  so after: the pointer moved before the button did.
- **CLIENT mode (2, "absolute")** — the server expects
  `MOUSE_POSITION` messages with `(x, y)` in screen
  coordinates. Required for the cursor to track a
  windowed client cleanly. CLIENT is what ryll asks for
  whenever the server says it is supported.

#### Wire format

Both directions use 16-bit fields, even though the
in-memory C struct is `u32` — `spice.proto` declares
`mouse_mode` as `flags16`, and the marshaller narrows it
on the wire. Misreading the wire as `u32` produces
nonsense values like 131075 (`0x00020003` for
supported=3 / current=2) which fail every mode check.

| Direction | Message | Payload |
|-----------|---------|---------|
| Server → client | `MAIN_MOUSE_MODE` (`SpiceMsgMainMouseMode`) | Two little-endian u16: `supported_modes`, then `current_mode` |
| Client → server | `MAIN_MOUSE_MODE_REQUEST` (`SpiceMsgcMainMouseModeRequest`) | One little-endian u16: requested mode flags |

`parse_mouse_mode_payload` and
`build_mouse_mode_request_payload` in
[`main_channel.rs`](https://github.com/shakenfist/ryll/blob/develop/shakenfist-spice-renderer/src/channels/main_channel.rs)
own the read and write sides; both have unit tests next
to them.

#### Negotiation flow

1. **At session INIT**, the server announces both
   `supported_modes` (a bitmask) and `current_mode`. Ryll
   calls `maybe_request_client_mouse_mode`, which sends a
   `MOUSE_MODE_REQUEST(CLIENT)` if CLIENT is supported but
   not current.
2. **On any subsequent `MAIN_MOUSE_MODE`** — typically
   triggered by guest events such as a guest reboot
   (which often reverts the server to SERVER/relative
   while the agent reattaches) — ryll re-evaluates the
   same predicate. This is the recovery path that keeps
   absolute pointer events working without a manual
   reconnect.

#### Request-loop guard

`MainChannel::mouse_mode_request_pending` tracks whether
a `MOUSE_MODE_REQUEST` is outstanding.
`maybe_request_client_mouse_mode` skips sending if this
flag is already set, and the flag clears when a
subsequent `MAIN_MOUSE_MODE` arrives announcing
`current_mode == CLIENT`. This caps outbound requests at
one per round trip, so a flappy or buggy server that
never honours the request cannot amplify its
`MAIN_MOUSE_MODE` traffic into a storm of client-side
requests.

The predicate `should_request_client_mouse_mode` and the
encoder `build_mouse_mode_request_payload` are pure
functions with their own tests — three branches and a
byte-shape assertion respectively — so a regression in
either the negotiation logic or the wire format fails
loudly during `cargo test`.

#### Agent flow control and stall detection

Each `AGENT_DATA` chunk the client sends costs one agent token. MAIN_INIT
grants `REDS_AGENT_WINDOW_SIZE` (10), and spice-server returns them in
batches of `REDS_TOKENS_TO_SEND` (5) as the guest consumes the data, or at
once for data the server consumes itself. ryll queues agent messages
(`channels/agent_queue.rs`), sends one chunk per token, and never abandons
a message part-way: spice-server reassembles messages by byte count and
disconnects a client whose next message overruns the one it is still
expecting.

A client at zero tokens with messages queued has at least six chunks the
guest has not read, so the main channel treats 5 seconds of that as a
stalled agent. Replies are not used for this. On QXL guests spice-server
diverts `VD_AGENT_MONITORS_CONFIG` to the display device
(`agent-msg-filter.c`, `reds_on_main_agent_monitors_config`), so the agent
never sees it and never sends `VD_AGENT_REPLY`. Reply counts and lags are
still recorded on `MainSnapshot` as passive diagnostics, next to the token
and queue fields; the "Guest agent diagnostics" section in
[troubleshooting.md](/components/ryll/troubleshooting/) explains each one.

#### Display size requests

Every frontend asks for a display size the same way: it puts the size
on the main channel's resize queue (the GUI when its window changes,
web mode for the browser's viewport, and the control socket's `resize`
verb). The main channel waits for 200 ms of quiet so that a drag
reaches the guest as the size it ended on, then sends a
`VD_AGENT_MONITORS_CONFIG`. If the agent is not connected, or ryll has
not yet announced its capabilities to it, the size is held, and sent
once the agent connects or the guest announces its own capabilities,
which is when spice-gtk sends its display configuration too. A size
equal to the last one sent is not sent again. A size with either side
above 16384, the largest surface ryll displays, is ignored with a
warning. The GUI and the control socket refuse such a size before it
is queued; the main channel's check also covers the sizes that are
not checked first, web mode's browser viewport and the RDP client's
size. With `--monitors`, each monitor's position is the requested
width times its index, so this check also keeps those positions
within the protocol's 32-bit field.

The GUI also tells the main channel when it has fitted its window to
a new guest surface, as a size the guest already has rather than one
it asks for. That sends nothing: the main channel records the size as
the agent's and drops any size it was still holding. Otherwise a
guest that booted without its agent would, when the agent started, be
resized to the window's size from before the fit, away from the size
it chose.

#### Clipboard line endings

The guest agent says which line ending its clipboard text uses by
announcing `VD_AGENT_CAP_GUEST_LINEEND_LF` or
`VD_AGENT_CAP_GUEST_LINEEND_CRLF` (a Windows guest announces CRLF), and
leaves any conversion to the client. Clipboard text on ryll's host side
always uses LF, in every mode. For a guest that announced CRLF, the main
channel turns each LF into CRLF on the way to the guest, leaving a CRLF
that is already there alone, and turns each CRLF back into LF on the way
out. A lone CR is passed through in both directions. spice-gtk does the
same with `spice_unix2dos` and `spice_dos2unix`. Text for any other guest
passes through unchanged. The guest's announcement is forgotten when its
agent disconnects, so a new agent starts from LF until it announces again.

#### Guest agent message reassembly

The other direction is split the same way. A guest agent message is a
20-byte `VDAgentMessage` header followed by `size` bytes of body, and
spice-server forwards guest agent data in `AGENT_DATA` messages of at most
`VD_AGENT_MAX_DATA_SIZE` (2048) bytes. A guest clipboard copy larger than
about 2 KB therefore arrives as several `AGENT_DATA`s, and only the first
carries the header. The main channel feeds every `AGENT_DATA` body to an
`AgentReassembler` (`messages::agent_stream` in the protocol crate), which
hands back each message once all of its bytes are in.

The reassembler treats the bodies as one byte stream, as spice-gtk does: a
header may be split between two `AGENT_DATA`s, and one `AGENT_DATA` may
carry the end of one message and the start of the next. spice-server never
does either, because its own filter (`agent-msg-filter.c`) starts every
message on an `AGENT_DATA` boundary, but other servers may. Because the
server is untrusted, the reassembler also differs from spice-gtk in three
ways:

- **Size cap.** A message whose header declares a body over
  `MAX_AGENT_MESSAGE_SIZE` is not buffered. That cap is spice-gtk's default
  `max-clipboard` (100 MiB) plus 4 KiB for the clipboard headers in front
  of the data, so any clipboard spice-gtk accepts, ryll accepts too. The
  oversized message's bytes are counted off and dropped as they arrive, as
  spice-server's filter discards a message it will not forward, so the
  message after it is still found. ryll logs the drop once per session
  (`main:agent_data:oversized`).
- **No allocation from the header alone.** A message's buffer grows as its
  bytes arrive, so a header claiming a large body costs nothing until the
  data behind it does.
- **Protocol check.** A header whose `protocol` is not `VD_AGENT_PROTOCOL`
  means the stream is out of step; spice-server forwards nothing else. The
  rest of that `AGENT_DATA` is dropped and reassembly restarts at the next
  one, where spice-server starts a message (`main:agent_data:bad_protocol`).

A message cut short when the agent goes away must not be completed by the
next agent's data, so `AGENT_DISCONNECTED`, `AGENT_CONNECTED` and
`AGENT_CONNECTED_TOKENS` all reset the reassembler. A reconnect builds a new
main channel, and with it a new reassembler.

## Server role

The protocol crate serves both ends of the wire: ryll uses it as a client,
and the kerbside SPICE proxy uses its link handshake to speak to clients as
a server. The message types a server sends or receives therefore have both
a reader and a writer, whichever direction ryll itself needs: the common
and main channel messages, the vdagent messages, the cursor and inputs
channels, the display channel's surfaces, monitors config, streams and
`DRAW_COPY`, and the playback channel's `START`, `MODE`, `DATA`, `VOLUME`,
`MUTE` and `LATENCY`. They implement `WireType` (or `ClipboardWireType`),
and each is tested against itself and against hand-written bytes laid out
from spice.proto. The other draw operations (`SpiceFill`, `SpiceOpaque`,
`SpiceTransparent`, `SpiceAlphaBlend`, `SpiceBlackness` and the brushes)
still have readers only, since only a client parses them.

`DRAW_COPY` is the one message whose layout is not a flat sequence of
fields. Its image and mask are reached through offsets, which are measured
from the start of the message body (the mini header is excluded) and are
zero for a null pointer. The writer lays out the fixed fields first, then
the source image, then the mask, as spice-server does. `DrawCopy` stores
its images already demarshalled rather than as raw offsets, and the reader
and the writer share one layout function, so a value read from any accepted
layout writes out in the canonical one and reads back unchanged. Image
types the crate does not model are carried as an opaque payload bounded by
the next pointee.

### Encoding images (server role)

A server that sends image data can build the `BinaryData` bodies with the
compression crate's `encode` feature, which is not on by default. It has
two encoders, `encode_spice_lz4` and `encode_spice_jpeg`, and both take a
`Bgrx`: a borrowed 32-bit B,G,R,X image with a row stride, such as an X11
ZPixmap at depth 24. Each returns the body of a `BinaryData` (the bytes
after `data_size`), to be wrapped as `ImagePayload::Lz4` or
`ImagePayload::Jpeg`. The LZ4 body follows the framing described under
[Wire format differences](#wire-format-differences).

- The encoded result can be larger than the raw pixels. As spice-server
  does, send an uncompressed BITMAP instead when it is.
- Send LZ4 only to a client that advertises the LZ4 display capability
  (cap 5).
- A JPEG's dimensions must equal the image descriptor's; spice-common
  asserts it. `encode_spice_jpeg` encodes exactly the `Bgrx` dimensions,
  so describe the image with the same width and height.

## Image Types and Compression

SPICE uses several image types for display updates. The type is
specified in the `ImageDescriptor` that precedes each image's data.
Values from `spice-protocol/spice/enums.h`:

| Type | Name             | Status in ryll |
|-----:|------------------|----------------|
|    0 | Pixmap           | Supported (BitmapData header + raw BGRX/RGBA) |
|    1 | Quic             | Supported (Golomb-coded wavelet compression) |
|  100 | LZ_PLT           | Not implemented |
|  101 | LZ_RGB           | Supported |
|  102 | GLZ_RGB          | Supported (with cross-frame dictionary) |
|  103 | FromCache        | Supported (image cache lookup) |
|  104 | Surface          | Not implemented |
|  105 | Jpeg             | Supported (per-platform JPEG decoder) |
|  106 | FromCacheLossless| Supported (image cache lookup) |
|  107 | ZlibGlzRgb      | Supported (zlib-wrapped GLZ) |
|  108 | JpegAlpha        | Supported (JPEG colour + LZ alpha plane) |
|  109 | LZ4              | Supported (dependent LZ4 blocks) |

Streaming video codecs (MJPEG and H.264) are handled separately: they are not
`ImageType`s but delivered via `STREAM_DATA` / `STREAM_DATA_SIZED` messages.
The codec type byte in the stream header selects the decoder. At `STREAM_CREATE`,
`shakenfist_spice_compression::video::for_stream(codec_type, jpeg_decoder)`
constructs a boxed `VideoDecoder` stored on `StreamState`. Each `STREAM_DATA`
packet is dispatched through `stream.video_decoder.decode(packet)` regardless
of codec — the per-codec logic lives in the impl, not the dispatch.

A decoded frame is composed into its dest rect (the `STREAM_DATA_SIZED`
dest, else the stream's) as soon as it arrives, by
`shakenfist-spice-renderer/src/channels/stream_compose.rs`, which does four
things in this order:

1. **Crops the padding.** A decoder may hand back a picture larger than the
   message declared — `STREAM_DATA_SIZED`'s own width and height, else
   `STREAM_CREATE`'s — because H.264 dimensions round up to whole
   macroblocks.
   The surplus is padding, not picture, and scaling it in would squash the
   real pixels by the padding's width.
2. **Flips the rows**, unless `STREAM_CREATE` set `TOP_DOWN`. spice-server
   and andris both set it, so nothing in this ecosystem takes the other
   path.
3. **Scales to the dest**, by nearest-neighbour sampling, when the picture's
   size is not the dest's. A server scales a region down to save bandwidth
   and expects the client to scale it back; painting the frame at its own
   size filled the dest's top-left corner and left the rest of the region
   stale. Only the part of the dest on its surface is built: the server
   picks the dest, and scaling a tiny frame into the whole of a huge one
   would allocate hundreds of megabytes per frame for pixels nothing shows.
4. **Applies the stream's clip** — from `STREAM_CREATE`, replaced by each
   `STREAM_CLIP` — reduced by `display::clip::clip_area`, the same reducer
   the draw path uses, and painted one image per rectangle of its union, as
   a clipped draw is.

A frame with nowhere to be painted is still decoded, because an H.264
decoder that misses a packet loses its reference state, but nothing is
scaled or painted, and the frame is counted in the stream's
`frames_dropped_empty_dest` rather than its `frames_decoded_ok`. The
stream's warning, once per reason, says which of these applied:

- the dest rect encloses no pixels (`right <= left`, or `bottom <= top`);
- the stream's surface was never created, or has been destroyed;
- the dest lies wholly outside its surface;
- the part of the dest on its surface is larger than any surface could
  hold, because the surface is;
- the clip leaves none of the dest visible;
- the clip is too complex to merge, which skips a draw too.

Currently supported codec types:
- `1` (MJPEG): decoded by `MJpegVideoDecoder`, which wraps the
  platform-optimised JPEG backend and maintains a DHT cache for frames
  that omit the Huffman tables after the first. The backend selection is
  described below.
- `3` (H.264): decoded via `H264VideoDecoder` using the openh264 software
  decoder. H.264 is typically more bandwidth-efficient than MJPEG for
  sustained video playback, but H.264 from spice-server's GStreamer
  encoder does not decode yet
  ([#398](https://github.com/shakenfist/ryll/issues/398)).

**Which codec a server picks.** Each display channel advertises
`CODEC_MJPEG` and `CODEC_H264`, and at link-up sends
`PREFERRED_VIDEO_CODEC_TYPE` listing MJPEG then H.264.
`--experimental-h264` reverses that order. `--no-h264` drops both the
capability and H.264 from the list (see [configuration.md](/components/ryll/configuration/)).

A server that encodes only H.264, such as andris, streams H.264 whenever
the capability is there, whatever the order. spice-server still streams
MJPEG to ryll by default, which keeps #398 out of the way. Its
behaviour, read from spice-server's `server/` sources, is this:

- `dcc_update_preferred_video_codecs` (`dcc.cpp`) sorts the server's own
  codec list by the client's preference.
- `dcc_create_video_encoder` (`video-stream.cpp`) walks that sorted list.
  It skips codecs whose capability the client did not advertise, and
  takes the first whose encoder starts. If none starts, it falls back
  to its built-in MJPEG encoder, provided the client has `CODEC_MJPEG`.
- The default list (`default_video_codecs` in `reds.cpp`) is
  `spice:mjpeg;gstreamer:mjpeg;gstreamer:h264;gstreamer:vp8;gstreamer:vp9`.
  Sorted with MJPEG first, the built-in `spice:mjpeg` comes first, and
  it always starts.

Two cases still reach H.264 from spice-server, and with it #398:

- **A server whose codec list has no MJPEG.** The preference only
  reorders the list; it never removes anything from it. Without
  `CODEC_H264` spice-server would skip H.264 and fall back to its
  built-in MJPEG encoder, so `--no-h264` restores MJPEG. The one such
  list QEMU sets is for `-spice gl=on` with a network port
  (`ui/spice-core.c`): `gstreamer:h264`, or the GStreamer codec named by
  `video-codec`. That remote-GL stream carries the whole display, and
  only a GStreamer encoder can encode it (`encode_dmabuf`, used by
  `red_marshall_gl_draw_stream` in `dcc-send.cpp`), so the built-in
  fallback never served it. `--no-h264` does not help there, but
  `video-codec=mjpeg` does.
- **The streaming-agent path.** spice-server's stream channel
  (`stream_channel_get_supported_codecs` in `stream-channel.cpp`) offers
  the guest's spice-streaming-agent every codec all clients have the
  capability for. It stores the client's preference but never uses it,
  so the agent may choose H.264. `--no-h264` keeps it on MJPEG.

**JPEG decoder selection** (used by `MJpegVideoDecoder`) runs once per
display channel at startup and selects the fastest available backend:
- **macOS**: ImageIO (uses Apple Silicon's dedicated media block when available)
- **Windows**: WIC (uses hardware codec support where available)
- **Linux**: VA-API (hardware-accelerated JPEG via libva, probed at runtime
  via dlopen; gracefully unavailable on systems without VA-API drivers)
- **Fallback**: libjpeg-turbo via the `mozjpeg` crate (vendored, no runtime
  dependency), then pure-Rust `jpeg-decoder` crate as a last resort

The active decoder backend name is exposed in the channel snapshot as
`mjpeg_decoder_backend` (from `video_decoder.name()`) so bug reports identify
which path was used. Aggregate decode-duration statistics (min/max/mean) are
tracked per display channel and included in bug reports for performance analysis.

### Wire format differences

- **LZ_RGB and GLZ_RGB**: preceded by a 4-byte `data_size` (u32 LE),
  then the LZ/GLZ stream with its own big-endian header.
- **ZLIB_GLZ_RGB**: preceded by `glz_data_size` (u32 LE) +
  `compressed_size` (u32 LE), then zlib-compressed GLZ data.
- **LZ4**: preceded by a 4-byte `data_size` (u32 LE), as a
  `BinaryData` (the `LZ4` case of spice.proto's `Image`). Its data
  starts with a 1-byte top-down flag and a 1-byte
  `SPICE_BITMAP_FMT_*` value, then one or more LZ4 blocks, each with a
  4-byte big-endian length prefix.
- **Pixmap**: preceded by a `BitmapData` header (format u8, flags u8,
  x u32, y u32, stride u32), then the palette reference, then raw pixel
  rows. The palette reference is a 4-byte `palette_addr` normally,
  making the header 18 bytes. When `PAL_FROM_CACHE` is set in the flags
  it is instead a u64 palette id, making the header 22 bytes
  (the `pal` switch in spice.proto's `BitmapData`). ryll draws only
  32-bit bitmaps, which carry no palette. Only 32-bit formats (BGRX=8,
  RGBA=9) are supported. The `top_down` flag (bit 2 of flags) controls
  row ordering.
- **JPEG**: preceded by a 4-byte `data_size` (u32 LE), then a standard
  JPEG stream. Decoded by the per-platform JPEG decoder that
  `best_for_platform()` in the compression crate's `jpeg` module
  selects (see "JPEG decoder selection" above), which returns RGBA.
- **JPEG_ALPHA**: preceded by a 9-byte header, then a JPEG and an LZ
  alpha stream, as described under "Compression algorithms" below.
- **FromCache** and **FromCacheLossless**: no data at all after the
  descriptor; `image_id` names a previously cached decompressed image.
  spice-server marshals a draw's source image after its fixed fields
  and before any mask, so on a draw without a mask the descriptor ends
  the message. The server sends FromCacheLossless instead of FromCache
  when JPEG is enabled and the cached copy is lossless.

### Image cache flags

The descriptor's `flags` byte controls the client's image cache, which
holds decoded images keyed by the descriptor's `image_id` (GLZ images go
to the GLZ dictionary as well, under the id in their own header, whether
or not they are to be cached):

- **CACHE_ME** (bit 0): cache this image after decoding it.
- **HIGH_BITS_SET** (bit 1): not used by ryll.
- **CACHE_REPLACE_ME** (bit 2): overwrite the entry already cached under
  this id. spice-server sets it, instead of CACHE_ME, when it resends a
  lossy cached image losslessly so a later FromCacheLossless finds the
  lossless pixels.

spice-server only caches images whose guest driver asked for it with
`QXL_IMAGE_CACHE`. The Linux KMS qxl driver never does, so Linux guests
on that driver produce no cache hits; Xorg's `xf86-video-qxl` and the
Windows QXL drivers do.

### Compression algorithms

**GLZ** -- Dictionary-based compression that can reference pixels from
previous images (cross-frame). The GLZ decompressor maintains a cache
of decompressed images keyed by `image_id`. Cross-frame references
use `image_dist` to compute the source image ID. Each GLZ header
includes a `win_head_dist` field that defines the reference window
size; after decompressing an image, the display channel evicts all
cached images whose id falls below `image_id - win_head_dist`. In
multi-monitor configurations, the GLZ dictionary is shared across
all display channels via a `GlzDictionary` struct (in the
`shakenfist-spice-compression` crate) that wraps the image HashMap
with a `tokio::sync::Notify`. When one channel inserts a decoded
image, any other channel waiting on a cross-frame reference to
that image is woken immediately instead of polling. The dictionary
holds each image's rows in the order they were sent, since that is what
references count in, while the image cache holds them from the top
down. `INVALIDATE_LIST`, `INVAL_ALL_PIXMAPS` and `RESET` affect only the
image cache; like spice-gtk, ryll leaves the GLZ dictionary alone for all
three.

**LZ** — Simpler variant that only references pixels within the
current image. No cross-frame dependencies.

**ZLIB_GLZ_RGB** — GLZ data compressed with zlib for additional
bandwidth savings. Common for incremental updates from QEMU/KVM
through kerbside.

**LZ4** — Fast byte-oriented compression, which spice-server sends
only to a client whose `PREFERRED_COMPRESSION` asks for exactly LZ4.
The image is a `BinaryData` (the `LZ4` case of spice.proto's
`Image`), so a 4-byte little-endian `data_size` follows the
descriptor. Its data is:

- a top-down byte: 1 when the first decoded row is the top row, 0
  when it is the bottom row (ryll treats any nonzero value as 1);
- a `SPICE_BITMAP_FMT_*` byte (the `SpiceBitmapFmt` enum in
  spice-protocol's `enums.h`): 6 is 16-bit x555, a little-endian u16
  per pixel; 7 is 24-bit B,G,R; 8 is 32-bit B,G,R,X; and 9 is
  B,G,R,A. ryll refuses any other value;
- one or more blocks, each a **big-endian** u32 length followed by
  one raw LZ4 block, with no frame header and no checksum.

The blocks are not independent. spice-common decodes them in order
with one LZ4 stream decoder into one buffer, so a block may refer
back into the output of the blocks before it, up to LZ4's 64 KiB
window. ryll decodes each block with the preceding output as its
dictionary into one buffer of `height` rows of `width` pixels, with
no row padding, and then converts it to RGBA. Alpha is kept only for
format 9; the 16-bit format widens each 5-bit channel to 8 bits by
repeating its top bits. The framing was confirmed against captures
of spice-server 0.15.2: every LZ4 image decoded this way matched the
guest's screen exactly. The fixtures and the capture method are in
[the compression crate's test
fixtures](https://github.com/shakenfist/ryll/blob/develop/shakenfist-spice-compression/tests/fixtures/lz4/README.md).

Decoding is all-or-nothing, and stricter than spice-common in two
places: the blocks must decode to exactly the image's size, and a
block length that runs past the data is refused. A payload with no
blocks, a truncated block or length, an unknown format, or a block
that fails to decompress is rejected outright and the frame is
dropped. It is not painted. An earlier implementation returned the
rows it had managed to decode with the remainder left as zeros,
which rendered as a partial image above a black band and gave the
caller no way to tell a short frame from a genuinely dark one. Since
a client cannot distinguish a server bug from a hostile server
truncating deliberately, the safe reading of a partial image is that
it is not an image.

**QUIC** -- SPICE's proprietary image codec based on the SFALIC
algorithm (Simple Fast Adaptive Lossless Image Compression). Not
to be confused with the IETF QUIC network protocol. Each colour
channel (R, G, B, and optionally A) is coded independently with
adaptive Golomb coding. The decoder is a pure-Rust port of the
canonical C implementation in `spice-common/common/quic.c` — no
pre-existing Rust crate provides SPICE QUIC decoding (the
`spice-client` crate on crates.io only handles JPEG/PNG, and
`spice-client-glib` wraps the C library via FFI). The decoder
clamps Golomb coding parameters to safe bounds to prevent panics
on malformed data. QUIC images are preceded by a 4-byte
`data_size` (u32 LE), then a QUIC header containing the image
dimensions, version (major=0, minor=1), and codec type.

All decompressors output RGBA pixels (BGRX/BGRA/BGR on the wire
is converted to RGBA with alpha=255 for opaque formats), except
`decompress_lz_alpha`, which returns the alpha plane below.

A JPEG_ALPHA image is two streams behind a 9-byte header (`flags` u8,
`jpeg_size` u32 LE, `data_size` u32 LE, the latter covering both): a JPEG
of the colour, then an LZ stream of type `XXXA` with the alpha.
spice-server may send one in place of an RGBA bitmap it would have sent
as QUIC, if JPEG is enabled, as it is by default over a link it finds
slow. Two things are easy to get wrong:

- The JPEG's rows are always top-down. The alpha's are in the bitmap's
  own order, which `flags` bit 0 (`TOP_DOWN`) and the LZ header both give.
- An `XXXA` literal is one byte, and a match is two pixels longer than
  the same length code means for RGB24 or RGB32.

### Decode limits

The image dimensions come from the server, so every image decoder
(QUIC, LZ, GLZ, zlib-GLZ, LZ4, JPEG, H.264/video, pixmap and
cursor) refuses an image over a shared per-side and total-pixel cap
before allocating its RGBA output. The constants
(`MAX_IMAGE_DIMENSION` and `MAX_IMAGE_PIXELS`) and the `rgba_len`
size helper live in the [`limits`
module](https://github.com/shakenfist/ryll/blob/develop/shakenfist-spice-compression/src/limits.rs)
of `shakenfist-spice-compression`. A refused image is dropped and
not painted, in the same way as a truncated LZ4 image above.

Display surfaces are clamped rather than refused. Each side is
clamped to `MAX_IMAGE_DIMENSION`, then the height is clamped to
keep the surface within `MAX_IMAGE_PIXELS`. The surface mirror that
every mode shares also caps how many surfaces exist. It refuses a
surface id of 1024 or more: spice-server keeps its surfaces in an
array of that size (`NUM_SURFACES`) and never sends a larger id. It
also refuses a new surface that would take the total across all
surfaces past twice `MAX_IMAGE_PIXELS`. Draws to a refused surface
are dropped, and the first refusal of each kind is logged once as a
protocol gap.

The cursor channel's cache of `CACHE_ME` cursors is bounded the same
way. It holds at most 256 cursors, the client cache size spice-server
assumes (`CLIENT_CURSOR_CACHE_SIZE`), and at most 32 MiB of RGBA in
all. When either limit is reached, the least recently used cursor is
evicted. A cursor larger than the whole budget is shown but not
cached. If the server later asks for an evicted cursor `FROM_CACHE`,
that is an ordinary cache miss: the cursor shape is left unchanged.

Decoders that wrap a codec library (H.264, and the WIC and ImageIO
JPEG backends) only learn the dimensions once the library has parsed
the frame. For the JPEG backends ryll's RGBA output is still capped,
but the library's own intermediate buffers are bounded only by its
own limits. The zlib layer of `ZLIB_GLZ_RGB` is inflated against a
bound slightly above the RGBA size, because a GLZ stream can be a
little larger than the pixels it decodes to.

## Display Channel Capabilities

During the link handshake, ryll advertises per-channel capability flags
to the server. The display channel capabilities are particularly
important:

| Flag | Bit | Effect |
|------|----:|--------|
| SIZED_STREAM | 0 | Streaming video support |
| MONITORS_CONFIG | 1 | Multi-monitor configuration |
| COMPOSITE | 2 | Compositing operations (DRAW_COMPOSITE opcode 318) |
| A8_SURFACE | 3 | Alpha-only surface support |
| STREAM_REPORT | 4 | Streaming video diagnostics (stream lifecycle notifications) |
| LZ4_COMPRESSION | 5 | LZ4-compressed image payloads (fallback from Zlib) |
| PREF_COMPRESSION | 6 | Client preference messaging for image compression algorithm |
| MULTI_CODEC | 8 | Multiple video codec support in streaming |
| CODEC_MJPEG | 9 | MJPEG video codec for streaming |
| CODEC_H264 | 11 | H.264 video codec for streaming. Dropped by `--no-h264`; see "Which codec a server picks" above |
| PREF_VIDEO_CODEC_TYPE | 12 | Client preference messaging for video codec selection |

Without **COMPOSITE**, the guest QXL driver falls back to a slow
software rendering path that produces only `draw_copy` messages with
Pixmap images. With it, the driver uses hardware-accelerated
compositing and sends compressed image types (GLZ, LZ, JPEG). This
was the root cause of an earlier issue where keyboard input appeared
to have no effect -- the server was rendering via the slow path and
flooding the client with uncompressed data.

The correct display server opcodes are:
- `SURFACE_CREATE` = 314 (not 1, as some references suggest)
- `MONITORS_CONFIG` = 317
- `DRAW_COMPOSITE` = 318

### Draw-op coverage

The display channel handles the full set of
`DRAW_*` / `COPY_BITS` opcodes that modern QXL emits in
practice. Each opcode parses through a protocol struct in
`shakenfist-spice-protocol`, runs through a per-op
`decode_*` classifier (a
pure free function that returns an `Outcome` enum), and
emits a typed `ChannelEvent` that the app-side handler
turns into a `DisplaySurface` mutation.

| Opcode | Status | Channel event | Surface helper |
|--------|--------|---------------|----------------|
| `COPY_BITS` (104) | implemented | `CopyBits` | `copy_bits` (snapshot-safe for overlap) |
| `DRAW_FILL` (302) | implemented | `FillRect` | `fill_rect` |
| `DRAW_OPAQUE` (303) | implemented | `ImageReady` | `blit` |
| `DRAW_COPY` (304) | implemented | `ImageReady` | `blit` |
| `DRAW_BLEND` (305) | implemented | `ImageReady` | `blit` |
| `DRAW_BLACKNESS` (306) | implemented | `FillRect` (colour `[0,0,0,255]`) | `fill_rect` |
| `DRAW_WHITENESS` (307) | implemented | `FillRect` (colour `[255,255,255,255]`) | `fill_rect` |
| `DRAW_INVERS` (308) | implemented | `Invert` | `invert_rect` |
| `DRAW_ROP3` (309) | warn-once | — | — |
| `DRAW_STROKE` (310) | warn-once | — | — |
| `DRAW_TEXT` (311) | warn-once | — | — |
| `DRAW_TRANSPARENT` (312) | implemented | `ImageReadyChroma` | `blit_chroma` (chroma-key) |
| `DRAW_ALPHA_BLEND` (313) | implemented | `ImageReadyAlpha` | `blit_alpha` (constant-alpha source-over) |
| `DRAW_COMPOSITE` (318) | warn-once | — | — |

Implemented ops silently ignore a handful of sub-features
that modern QXL rarely uses (non-`SPICE_ROPD_OP_PUT`
rops, non-solid brushes in `DRAW_FILL`/`DRAW_OPAQUE`,
non-null `SpiceQMask`). Each such fallback fires a
`warn_once!` with a stable registry key (see
STYLEGUIDE.md §"warn_once for protocol gaps" for the
convention) so the fallback is visible exactly once per
session. The `--pedantic` mode and the notification bell
surface these the moment they happen, and Menu → Protocol
gaps lists the distinct keys fired so far. See the
pedantic-mode entry below.

### What the draw ops deliberately do not do

The reference clients differ on how much of a draw op to honour:
spice-html5 warns and ignores any non-`SPICE_ROPD_OP_PUT` ROP and
any non-null mask (and does not implement `DRAW_TRANSPARENT` or
`DRAW_ALPHA_BLEND` at all), while spice-gtk implements the ROPs and
masks through Cairo and pixman. ryll sits closer to spice-html5 on
those two sub-features and past it on opcode coverage. The rule that
decides each case is what the ignored feature would have changed:

- **A feature that changes which pixels are touched is ignored and the
  draw still paints.** A non-null `SpiceQMask` on `DRAW_FILL`,
  `DRAW_BLACKNESS`, `DRAW_WHITENESS` and `DRAW_INVERS` is warned about
  once and the rectangle is painted unmasked. Firmware and the
  framebuffer drivers use these ops to clear whole regions, where the
  mask is null, so painting something is better than leaving the
  previous stage's pixels on screen. Non-zero `alpha_flags` on
  a visible `DRAW_ALPHA_BLEND` is warned about once and painted anyway:
  the straight-alpha path already respects a source's per-pixel alpha,
  and ryll always writes a blend opaque, so to it the
  destination-has-alpha flag changes nothing.
- **A feature that changes what colour lands is skipped.** A
  non-`OP_PUT` ROP or a non-solid brush on `DRAW_FILL`, and a
  non-`OP_PUT` ROP on `DRAW_BLEND` and `DRAW_OPAQUE`, skip the draw
  after one warning, because painting the source unmodified would put
  wrong pixels on screen where leaving the old ones is merely stale.
  The brush on `DRAW_OPAQUE` is ignored on `OP_PUT` without a warning,
  since spice-gtk's `canvas_draw_opaque` reads it only when the ROP
  names the pattern source.
- **`DRAW_COPY` is the exception: it paints whatever its ROP says,** and
  ignores its mask without a warning. It was handled before any of this
  and is by far the commonest op, so changing what it does for a
  non-`OP_PUT` ROP is a behaviour change to the hot path that nothing
  has asked for. `DRAW_BLEND` skips where `DRAW_COPY` paints because
  the ROP is the whole point of the op.

`DRAW_ROP3`, `DRAW_STROKE`, `DRAW_TEXT` and `DRAW_COMPOSITE` are not
rendered. Linux guests under QXL rarely emit the first three, and each
is a subsystem of its own: ROP3 needs a 256-entry ternary truth-table
evaluator (spice-gtk's `rop3.c`), stroke a line rasteriser with dash
patterns, text a glyph unpacker and compositor. They fire a `warn_once!`
and a one-time hex dump of the payload, so a guest that does use one
shows up in the session's gap list and in a `--pedantic` report with
bytes to implement against. `DRAW_COMPOSITE` is different in that ryll
advertises the `COMPOSITE` capability; see
"Display channel capabilities" in
[design-decisions.md](/components/ryll/design-decisions/) for why the capability is
sent.

The ones that are implemented, each checked against spice-common:

- **Colour and alpha.** `DRAW_TRANSPARENT` compares only the lower 24
  bits of the colour against the source (`pixman_utils.c`'s
  `(0xffffff & val) != transparent_color`), so the alpha byte of either
  side is ignored; its deprecated `true_color` field is ignored without
  a warning because spice-gtk ignores it on 32-bpp surfaces and it
  would warn on every op. `DRAW_ALPHA_BLEND` with `alpha == 0` draws
  nothing, but an image that is to be cached, or is GLZ, is still decoded,
  as `canvas_draw_alpha_blend` does through `canvas_touch_image`: the
  server may name it later. spice-common also decodes one whose palette
  is to be cached (`image_has_palette_to_cache`); ryll leaves that out, as
  it has no palette cache and decodes no format with a palette. Blending
  is straight (non-premultiplied) alpha, which is what egui's
  `ColorImage::from_rgba_unmultiplied` takes, so no conversion is needed
  at render time; each channel is rounded with `(s*a + 127) / 255`, which
  is within one of the exact value, and the written alpha is always 255.
- **The primary surface is opaque.** An image drawn on surface 0 has its
  alpha set to 255 as it is emitted, since spice-gtk's xRGB primary has
  none to copy into, and the Windows QXL display driver sends its bitmaps
  as RGBA. `DRAW_ALPHA_BLEND` is the one exception, as it blends with the
  alpha. The image cache and the other surfaces keep it for a later blend.
- **`COPY_BITS` reads before it writes.** The source rectangle is
  copied to a scratch buffer, then written to the destination, which is
  what spice-html5's `getImageData`/`putImageData` does and is simpler
  to get right than a direction-aware in-place copy. That holds across
  the rectangles of a clip too: all are read before any is written, as
  one's source may lie under another. The scratch holds only the pixels
  that are copied, not those between the rectangles. The wire
  `src_pos` is a signed `int32` (as is `SpiceQMask.pos`), kept signed in
  the parser; `COPY_BITS` clamps negative source coordinates to zero
  instead of rejecting the draw, which a conforming QXL never sends.
- **A fresh surface is opaque black, not grey.** The surface used to
  start at `(50, 50, 50)` so that a missing draw op was obvious; the
  grey showed between the glyph rows of the BIOS and boot console,
  where nothing drew over it, and spice-gtk's canvas starts black.
  Fixing it was kept separate from the draw ops themselves so it could
  be reverted alone.
- **The BIOS and boot-console stripes had two causes, and fill and
  copy fixed only one.** Adding `DRAW_FILL`, `DRAW_BLACKNESS`,
  `DRAW_WHITENESS` and `COPY_BITS` fixed the missing clears and
  scrolls. A "static" artefact remained after them, and was a
  separate GLZ cross-frame decode bug, not a missing op (see Q6 in
  [open questions](/components/ryll/plans/OPEN-QUESTIONS/)): a capture of the
  affected window had no `DRAW_FILL` or `COPY_BITS` at all and was about
  99% GLZ-family images.

### Clip rectangles

A draw's `RECTS` clip is a list of rectangles whose union is
the area the draw may touch. The message size is the only
bound on the count, and the rectangles may overlap, repeat
or reach outside the destination. `DRAW_COPY`, `DRAW_BLEND`,
`DRAW_FILL`, `DRAW_BLACKNESS`, `DRAW_WHITENESS`,
`DRAW_INVERS` and `COPY_BITS` reduce the clip the way
spice-common's canvas does (`canvas_clip_pixman()` builds a
pixman region and intersects it with the destination): each
rectangle is clamped to the destination, empty and duplicate
ones are dropped, and their union is taken as disjoint
rectangles. A draw therefore touches each destination pixel
at most once however many rectangles the server sends, so a
hostile server can no longer turn one message into millions
of full-size copies, and an overlap is not inverted twice. A
`RECTS` clip with no rectangles, or none that meet the
destination, draws nothing.

Neither spice-common nor spice-gtk caps the count, so ryll
sets its own: a clip that needs more than 1024 rectangles
(`MAX_CLIP_RECTS`), as distinct rectangles or in its union,
is refused. The draw is skipped and a `warn_once!` fires
under `display:decode_failure:<op>:clip_too_complex`. A real
clip is the visible part of a drawable after others have
covered it, usually a handful of rectangles. The code is in
[`display/clip.rs`](https://github.com/shakenfist/ryll/blob/develop/shakenfist-spice-renderer/src/display/clip.rs).

`DRAW_OPAQUE`, `DRAW_TRANSPARENT` and `DRAW_ALPHA_BLEND`
ignore the clip and draw the whole destination.

### Colour byte-order convention

All SPICE colour fields (brush colours, chroma keys, etc.)
are BGRX on the wire: a `u32` read little-endian gives
bytes `[B, G, R, X]`. `DisplaySurface` stores pixels as
RGBA. **The BGRX → RGBA conversion happens in the channel
handler, not in the surface helpers** — surfaces trust
their inputs. This means:

* `FillRect.colour`, `ImageReadyChroma.chroma_rgba`, and
  every `ImageReady*.pixels` buffer is RGBA by the time
  it reaches the app-side handler.
* The conversion idiom at the channel site is:
  `[r, g, b, a] = [(c>>16)&0xff, (c>>8)&0xff, c&0xff, 0xff]`
  where `c` is the wire `u32`. Decoded image pixels are
  byte-swapped (when the source format isn't already
  RGBA) at decode time in `decode_image_and_emit`.

### `--pedantic` mode and the warn_once registry

Every protocol gap — truly-unknown opcode, known-but-
unimplemented opcode, ignored sub-feature on an
implemented op, recoverable decode failure — is
registered in the process-global warn_once registry
defined in
[shakenfist-spice-protocol/src/logging.rs](https://github.com/shakenfist/ryll/blob/develop/shakenfist-spice-protocol/src/logging.rs).
Each call site holds a stable `&'static str` key shaped
`"<channel>:<kind>:<detail>"`; the registry fires
`tracing::warn!` exactly once per key per session.

The registry has a subscribe-and-replay hook
(`register_gap_observer`). `--pedantic` mode registers
an observer that writes one bug-report zip per new gap
into `--pedantic-dir` (default `./ryll-pedantic-reports/`,
capped at 50 zips per session). The observer runs inside
the app constructor (`RyllApp::new` for the GUI,
`run_headless` for headless) so the zips capture live
`TrafficBuffers` and `ChannelSnapshots` at the moment
the gap fires.

In the GUI each new key also raises a notification on the
bell, through the same observer hook, and Menu → Protocol
gaps opens a floating window that reads `warn_once_keys()`
on demand and lists every fired key. Both work without
`--pedantic` — `--pedantic` only adds the
bug-report-per-gap automation on top.

The design choices behind that, so they are not reopened:

- **The registry takes a callback, not a channel.** That keeps it free
  of any tokio dependency; each observer picks its own concurrency
  model, and the pedantic one spawns a task per gap so the thread that
  hit the gap, usually a channel task, never waits on disk I/O or the
  one-second metrics sample.
- **Late observers are replayed** every key already present, so a gap
  that fired during connection set-up is not lost because the observer
  registered a moment later. The race that results (a key firing between
  the observer being added and the registry snapshot, so the observer
  sees it twice) is accepted: observers must be idempotent per key, the
  window is microseconds, and the pedantic observer does not de-duplicate
  because the worst case is one extra zip.
- **Reports are local files only,** capped at 50 a session by a
  hard-coded constant (`PEDANTIC_REPORT_CAP`) rather than a flag, so a
  dedupe key that explodes cannot fill a disk. Nothing is uploaded and
  nothing persists across sessions: the registry is per-process, and
  the user decides what to file. `--pedantic` and `--capture` are
  independent.
- **The keys are flat and their second segment is always the gap
  category** (`unimpl`, an op name for an ignored sub-feature,
  `decode_failure`, `hexdump`), so a consumer can split on `:`. A
  decode-failure key is `display:decode_failure:<op>:<failure>` with
  `<op>` from the call site, which is why op-parameterised keys go
  through `intern_key`: it leaks one string per distinct key, bounded
  by channel times opcode (tens), and must never be given per-message
  data. A key must not vary by instance count or payload.
- **The observer is registered where the live handles exist**
  (`RyllApp::new` and `run_headless`), not in `main.rs`, because the
  traffic capture is what makes a report debuggable: the key says
  which decoder failed and the capture says on which message. Headless
  has live traffic and channel snapshots but no app-level snapshot,
  which only the GUI loop fills (see
  [multi-mode-parity.md](/components/ryll/multi-mode-parity/)). Disabling `--pedantic`
  in headless was rejected, since unattended runs are where it is most
  useful.

## Values a server chooses

Parsing a message proves it was well formed, not that what it says is
usable. A `BoundedReader` refuses a body that is too short or a length
that runs past the data, and the fuzz targets keep it panic-free, but a
field whose every bit pattern is in range — a `u32` channel count, a
`u32` sample rate — survives parsing whatever a server put in it. Those
values are not inert: ryll sizes buffers from them, divides by them, and
hands them to threads a long way from the message they arrived in. So
each is checked where it is **stored into channel state**, not where it
is eventually used, because by then the check has no way to refuse the
message that supplied it.

The property gate in `shakenfist-spice-renderer/src/channels/properties.rs`
exercises every channel's handler with generated messages and catches a bound
whose breach is observable, but not a refusal that logs and returns `Ok(())`,
so each refusal below keeps its own unit test.

The rules that follow from that are the same rule in several places:

- **Image geometry** is bounded by the shared caps in [Decode
  limits](#decode-limits), applied before the allocation they size.
- **Audio geometry** is bounded by `PlaybackStart::playable()`: 1 to 8
  channels, and 4 kHz to 384 kHz. A `PLAYBACK_START` outside either
  range is dropped whole and counted in `starts_refused`, leaving any
  stream already playing untouched — a clamped value would set up an
  output for a stream the server never described, and silently. The
  danger is concrete: the channel count reaches a per-frame `Vec` and a
  resampling ratio on the audio thread, where `0xffffffff` channels is an
  8 GiB allocation inside a real-time callback, and a zero sample rate is
  the numerator of a ratio that never advances. The `format` field is
  *not* checked here; it selects the layout of the `DATA` that follows,
  which the data path has to recognise anyway.
- **The channel list** is bounded by `ChannelsList::linkable()`: at most
  `MAX_CHANNEL_ENTRIES` (64) entries. Each entry is two bytes, so a
  64 KiB `CHANNELS_LIST` parses with about 32,000 of them, and a client
  turns every entry into a TCP connection, a read task and a per-channel
  memory budget. A longer list is dropped whole and counted in
  `channel_lists_refused`; the session carries on with whatever list it
  had already accepted, which if the refused list was the first is the
  main channel alone and no picture. A list inside the cap is then
  narrowed by the link planner: display and cursor channels are linked
  at most `MAX_HEADS` (16) of each, and a later one is skipped with the
  reason `too many heads`, while playback, inputs, usbredir and webdav
  are linked once each and any repeat is skipped. A skip refuses nothing
  else in the list, because a multi-monitor guest legitimately lists
  several displays with distinct ids.
- **The stream-report window** in `STREAM_ACTIVATE_REPORT` is raised to
  a floor of 5 frames (`STREAM_REPORT_MIN_WINDOW_SIZE`), and its
  timeout is held to 100 to 60,000 ms. A window of zero or one makes the
  `num_frames >= max_window_size` test true on every frame, so a server
  could force a `STREAM_REPORT` marshal, a socket flush and a snapshot
  publish for each inbound `STREAM_DATA`. Unlike the rules around it
  this one clamps rather than refuses, and counts each message that
  needed it in `activate_reports_clamped`; the style guide says why that
  is safe here and nowhere else.
- **The mass-storage transfer length** is the length the `WRITE(10)`
  command block declared. A data-out phase that delivers more than that
  is refused: nothing is written, the command ends with a failed status
  and the sense `ILLEGAL REQUEST` / `DATA PHASE ERROR`, and the refusal
  is counted in `bulk_writes_refused`. The block-count checks only ever
  saw the declared length, so an overshoot would otherwise reach the
  backing file as extra bytes at the declared LBA, past the end of the
  image whenever the transfer ended at the last block. It is refused
  rather than truncated because a truncating write would report success
  for a transfer that was malformed.
- **The GLZ cross-reference wait** is a budget per image, not per
  reference. A cross-image reference to an id the dictionary does not
  hold waits up to `CROSS_REF_TIMEOUT_MS` (100 ms) for another display
  channel to insert it, and the decode is awaited on the display
  channel's own task, so one image naming many missing ids could hold
  that task for many timeouts. The first miss opens a 100 ms deadline
  shared by the whole image; every later miss in that image is skipped
  without waiting, exactly as a reference to an evicted id is, and
  counted in `glz_dictionary_cross_refs_abandoned`. Nothing is refused.
  A distance of zero is not a cross-image reference at all (it is a
  back-reference within the same image), so the budget does not apply
  to it.
- **Server-supplied text** is passed through `sanitise_untrusted`, which
  replaces every C0 and C1 control, `DEL`, `U+2028` and `U+2029`, and
  Unicode `Bidi_Control` character with `U+FFFD`. `SPICE_MSG_NOTIFY` is
  the message that carries it, and `Notify::message_text()` is the only
  accessor any channel uses, so the sanitising happens once rather than
  at seven call sites. The length cap (`NOTIFY_MAX_MESSAGE_LEN`, 64 KiB)
  bounds the bytes on the wire; it does nothing about what is in them.
  Sanitising keeps the character count but not the byte count — each
  one-byte control becomes the three-byte `U+FFFD` — so the sanitised
  text can be up to 192 KiB, and anything that re-emits it under a byte
  cap must cap the result. Unsanitised, a notify reaches past the
  message it was given: a newline forges log lines, an `ESC[` or the 8-bit CSI
  drives the terminal of whoever reads the log or watches `stderr`, and a
  bidi override reorders what a human sees without changing a byte. The
  raw bytes stay on `Notify::message` for a capture or a bug report.
- **The clipboard text** is bounded in both directions by one number,
  `MAX_CLIPBOARD_DATA_SIZE` (100 MiB), the most one clipboard message to
  the guest's agent can carry. The direction toward the guest was
  bounded first; the direction toward an RDP client was not, and handed
  over whatever the guest had copied. The guest's text is now measured
  *after* its line endings are converted to CRLF, because that is what
  reaches the client and a text of LF lines grows by a byte a line on
  the way. Over the limit the client's request is answered with the same
  error response as a request for a format that was never offered, and
  the refusal is counted in `guest_texts_refused` on the clipboard,
  which the control socket's `stats` publishes. It is refused rather
  than truncated: a short paste the client reports as a complete one is
  worse than no paste, because nothing tells the user which it was.
- **Cursor geometry** sent to a browser is bounded to 96 pixels on the
  longest side (`MAX_CURSOR_SIDE`). The web frontend PNG-encodes each
  shape, base64s it and puts it in a JSON message on the control data
  channel, so the guest's width and height decided how many bytes one
  shape put there; the cursor cache bounded the cache, not any single
  shape. A larger shape is scaled down to fit by nearest neighbour,
  keeping its aspect ratio, with the hot spot scaled in the same
  proportion and clamped inside the result, since left alone it would
  point at a pixel that no longer exists. This one is scaled rather
  than refused, because a cursor is presentation: a refused shape
  leaves a stale pointer on screen with nothing to explain it. A shape
  with a zero side, or with fewer pixels than its geometry claims, is
  refused, because the scaling reads those pixels. The scaling is
  logged once and not counted: the web frontend has no published
  diagnostic surface to count it on. The RDP frontend has a limit of
  its own with the same value, but that one is what the RDP pointer
  format can encode, a different question, and the two are separate
  constants.

What ryll deliberately does *not* police is the content a human asked
for. A guest is entitled to play loud audio and to draw a bright screen,
and nothing in a sample or a pixel distinguishes a hostile one from a
game. Note that `PLAYBACK_VOLUME` is recorded for bug reports and never
applied, so a server has no lever on output level at all: ryll's own
volume control is the only one, and it is clamped to 0–100.

## Keyboard Scancodes

Ryll maps egui key events to AT keyboard scancodes for the SPICE protocol.
Keys in the navigation cluster (arrow keys, Home, End, Insert, Delete,
PageUp, PageDown) require the E0 extended prefix to distinguish them from
their numpad equivalents. These are encoded in the u32 scancode field as
`(scancode << 8) | 0xE0`, matching spice-gtk's `spice_make_scancode()`.
The mapping table uses the 0x1xx convention internally (bit 8 set = extended).

## Reference source trees

When implementing a protocol detail, these local trees are the
references to read rather than guess from. They are checkouts on the
development host, not dependencies of the build.

| Source | Path | Use for |
|--------|------|---------|
| Kerbside Python proxy | `shakenfist/kerbside/` | Protocol docs in that repository's `docs/`, packet parsing in `kerbside/spiceprotocol/packets/`, reference test client in `testclient/ryll/` |
| SPICE protocol headers | `/srv/src-reference/spice/spice-protocol/` | Canonical enum definitions, message structures, capability flags |
| SPICE common library | `/srv/src-reference/spice/spice-common/` | Shared marshalling code used by both server and client |
| SPICE GTK client | `/srv/src-reference/spice/spice-gtk/` | Reference client implementation (C/GTK) |
| spice-html5 | `/srv/src-reference/spice/spice-html5/` | JavaScript SPICE client (useful for LZ/GLZ decompressor reference) |
| virt-viewer | `/srv/src-reference/spice/virt-viewer/` | The standard SPICE client, .vv file handling |
| QEMU | `/srv/src-reference/qemu/qemu/` | Server-side SPICE implementation in `ui/spice-*` |
| Linux kernel | `/srv/src-reference/torvalds/linux/` | QXL driver in `drivers/gpu/drm/qxl/` |
