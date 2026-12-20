# Remote input

An input to instar may be a URL instead of a path. `instar convert
https://images.example.com/cloud/disk.qcow2 disk.raw` reads the image from the
web server, fetching the bytes the conversion asks for rather than downloading
the file first, and writes a local `disk.raw`. This page is the one place that
says which operations accept a URL, which arguments of them do not, and what
you are told when you try. The transport itself -- how the fetch is
sandboxed, which addresses are refused, what TLS trusts, what each failure
says -- is in [the `info` guide](/components/instar/info/#an-http-or-https-input), and the wire
protocol is in [fetch-protocol.md](/components/instar/crates/fetch-protocol/). Why the process
that speaks to the server is kept apart from the one holding `/dev/kvm` is in
[the host/fetcher partition](/components/instar/security/#the-hostfetcher-partition).

**The rule is that instar reads from a URL and never writes to one.** An
argument accepts a URL when its operation only reads the bytes behind it. An
argument is refused when the operation would write to what it names, whether
by creating it, by modifying it in place or by repairing it. The refusal comes
straight after the command line is parsed, before anything is opened, so a
refused command has touched nothing.

## Which arguments accept a URL

| Operation | Accepts a URL | Refuses a URL |
|-----------|---------------|---------------|
| [`info`](/components/instar/info/) | the image | |
| [`convert`](/components/instar/convert/) | the input image | the output image |
| [`dd`](/components/instar/dd/) | `if=` | `of=` |
| [`compare`](/components/instar/compare/) | both images | |
| [`measure`](/components/instar/measure/) | the input image | |
| [`map`](/components/instar/map/) | the image | |
| [`bench`](/components/instar/bench/) | every image, for a read test | every image under `-w` |
| [`check`](/components/instar/check/) | the image, for a check | the image under `--repair` |
| [`snapshot`](/components/instar/snapshot/) | the image under `--list` | the image under `--apply`, `--create` or `--delete`, or with no mode |
| `copy` | the input image | the output image |
| [`create`](/components/instar/create/) | | the new image and `--backing` |
| [`resize`](/components/instar/resize/) | | the image |
| [`rebase`](/components/instar/rebase/) | | the image and the new backing reference |
| [`commit`](/components/instar/commit/) | | the image and `--base` |
| [`amend`](/components/instar/amend/) | | the image |
| [`bitmap`](/components/instar/bitmap/) | | the image and `--source-file` |

`info`, `convert`, `dd`, `compare`, `measure`, `map`, `bench`, `check`,
`snapshot --list` and `copy` read a URL; the rest never do. `measure --size`
names no image and so has nothing to refuse.

A few of these depend on a flag, so the same argument is accepted or refused
by what else is on the command line. `bench -w` writes test data into the
image it benches, so it is an in-place modification and is refused, while a
read test is accepted. `check --repair` writes to the image it checked, so it
is refused. `snapshot` accepts only when `--list` is given and none of the
mutating flags are.

Accepting is the whole of what this table says. It does not make a URL the
right thing to pass: an operation that is not able to read a particular
remote image still tells you why.

## What a refusal says

Every refusal names the operation, says what cannot be done, gives the reason
and ends with `pass a local path`. For example:

```
Error: "convert: instar cannot write the output image to a URL, because instar never writes to a URL; pass a local path"
Error: "resize: instar cannot modify an image given as a URL, because resize writes to the image and instar writes only to a local file; pass a local path"
Error: "check: instar cannot repair an image over a URL, because a repair writes to the image it checked; pass a local path"
```

The command exits 1 and has created nothing: in particular, `https://host/out.img`
given as an output does not create a directory called `https:`.

**The refusals are permanent.** None of them says "yet", because none of them
is waiting on something. An operation that writes cannot write to a URL, and
instar does not intend to learn to. A backing reference stays local whatever
it came from, so `create --backing`, `rebase`'s new backing, `commit --base`
and `bitmap --source-file` refuse a URL even though a read-only operation
might have accepted that URL as an input. (The refusals that do say "not yet",
such as `s3://` and `nbd://`, are about schemes instar does not serve at all.)

The reason is deliberate and not a missing feature. The only URL instar ever
fetches is the one you typed as an input. A URL that came out of an image's
own metadata, such as a qcow2 backing-file name, is untrusted and is never
followed.

## What a remote input cannot do

* **No backing chain over a URL.** `info --chain` and `check --chain` are
  refused for a URL, as for `file://`. A backing reference is resolved
  against the directory of the image that names it, and a URL has no
  directory. This applies to `file://` as much as to `https://`: a chain that
  succeeded over `file://` would never read a byte through the fetcher, and
  would look like a supported feature when it is not.
* **A differencing image is refused, not read as if it stood alone.**
  `bench`, `convert` and `dd` read a remote image on its own, and an overlay
  read without its backing image reports its unwritten clusters as zeros.
  Rather than exit 0 on numbers belonging to the wrong image, they refuse a
  remote image whose header names a backing file or an external data file,
  and say which. Give them a local path to have the chain composed.
* **No VMDK descriptor.** A descriptor names its extents as files beside
  itself, and nothing resolves a sibling of a URL. A remote input that turns
  out to be one is refused by name, on what its first bytes are rather than on
  what the URL ends in.
* **No remote output, ever.** See the rule above.
* **No credentials in the URL.** See [the URL rules](/components/instar/info/#what-is-refused-in-the-url-itself).

A remote run costs more requests than the same run on a local file, because a
format reader goes back to metadata that a local read would have taken from
the page cache. It does not cost a second open: the parse that reads an
input's header in the sandbox hands that same open input on to the operation's
own sandbox, rather than opening the URL again. That is what makes an
operation's answer about one object -- a source pins the version it is serving
when it opens, so two opens of one URL can be two different objects with
nothing comparing them. `compare` over two URLs runs two fetchers at once, one
per input, which is two objects by definition.

## What you see while it runs

When stderr is a terminal and debug logging is off, a remote input draws one
line on stderr, redrawn in place about four times a second:

```
reading 54.7 MiB from a 256 MiB image at 218.5 MiB/s
```

and replaces it, when the input is finished with, by a summary that stays:

```
read 256 MiB from a 256 MiB image in 1.2s at 214.8 MiB/s
```

Read it as "how much has been asked of the source so far, from an image of
this size". It is deliberately not a percentage, and the first number is
routinely larger than the second. The count is the bytes the operation read,
and an operation reads some of them more than once: a format reader returns
to its metadata, and a lookup table is served once for each cluster it
describes, so a conversion of a 20.7 MiB image can read 27.4 MiB. That is the
display working. The size is the image's size and not a target, because a
sparse image is read to the end having touched a fraction of it, which a
percentage would present as a stall. It is also a count of reads rather than
of bytes on the network: the fetcher answers some reads from its own cache
with no traffic, and it fetches ahead of others, so the two differ in both
directions. The rate is averaged over the last three seconds, so a stall
drags it towards zero; the summary's rate is the average over the whole run.

A command that shows no line is the normal case, not a fault. Nothing is
drawn when stderr is redirected to a file or a pipe, which is what CI is, so
captured stderr is byte-identical to a run that never had the feature; nothing
is drawn under debug logging, because a redraw smears across the debug
records, which carry the same text as ordinary lines instead; and nothing is
drawn, and no summary either, for a run that ends before the first redraw
falls due a quarter of a second in, which is every probe and any input small
enough to finish in that time. Progress never goes to stdout.

The display follows the fetcher rather than the network, so a `file://` input
draws it too: the same file named as a plain path is read by instar itself and
shows nothing, while named as a URL it is read by a fetcher and is counted
like any other. The counter is a count of what was asked of a source over the
fetch protocol, and `file://` is that protocol over a local file.

## What a failure says

**A result names the URL you gave; a message does not.** The text on stdout
that answers a question about one URL -- `info`'s `image:` line, `map`'s extent
rows, and the `filename` that `check --output json` and `bench --output json`
print -- repeats the URL exactly as typed, query included, because that is
what `qemu-img` prints and because a report that names a different string than
the one you passed is one your tooling cannot match to its request. A failure
message goes to stderr, which is what gets pasted into a bug report or a CI
log, and a query is where a signed URL keeps its signature. So a failure names
the URL with everything after the `?` replaced:

```
https://images.example.com/disk.qcow2?<redacted>
```

The scheme, host and path survive, so the message still says which input
failed. A URL with no query is named unchanged. Nothing about the query
survives in a message: not its length, not a hash of it. This holds for every
failure path that names the input, including a mid-read failure in `info` and
`check`, which name the read that stopped them rather than reporting that no
result arrived. A read that fails during the header parse ends the run even
when the parse still produced a result: the connection that served the parse
cannot serve the operation, and the run is not restarted against a second open
of the URL. `create -o backing_file=<URL>` is refused by name, the same
as `-b`, rather than being reported as a missing local file.

A server asking to be read more slowly is its own sentence. A `429` or `503`,
at open or in the middle of a read, reports that the source asked instar to
slow down because it is rate-limiting requests or is temporarily unavailable,
and that it is a source to read again later. instar does not retry it or
wait out a `Retry-After` header: a limiter asks for longer than a read has,
and the next read would meet the same limit.

A server that states a size above the largest signed file offset
(9223372036854775807 bytes, `i64::MAX`) in `Content-Range` is refused when the
input is opened, as a reply that is not usable. No object has more bytes than
an offset can name, so that is a malformed reply and not a large image; it is
not a limit on how big an image may be.

## Deadlines and retries

These are fixed, not options. One request is given **15 seconds**, start to
last byte, so a server that says nothing fails inside the bound rather than
hanging. One read is given **45 seconds** over all its attempts, pauses and
replacement connections, and that budget is spent once per read: a retry that
narrows a readahead window draws on what the read has left. A request whose
connection is lost is retried until the read has made four attempts, with
pauses of 0.1, 0.4 and 1.6 seconds, each over a replacement connection the
privileged side makes on request and takes at most 10 seconds to make. A
request the server does answer is not retried, whatever it answers: a refusal
is reported as the refusal it is, rather than asked again in the hope of a
different answer. The privileged side waits 60
seconds for any reply, which is the 45 plus the 10 with 5 seconds to spare
for the round trip itself. Past any of these the read fails with a message
naming what happened, and the run exits non-zero.

There is no deadline on the whole operation, and no cap on the bytes or
requests a run may use. A local `convert` has neither, and a server that
answers every block slowly but correctly is indistinguishable from a slow
disk. The derivation is in [fetch-protocol.md](/components/instar/crates/fetch-protocol/).

## Two environment variables

| Variable | What it does |
|----------|--------------|
| `INSTAR_FETCH_ALLOW_LOOPBACK` | Forgives a **loopback** denial, and nothing else |
| `INSTAR_FETCH_TRUST_ANCHOR` | Names one DER certificate to trust instead of the compiled-in anchors |

Both are environment variables rather than flags because `info`'s flags are
held to `qemu-img`'s, and `SSL_CERT_FILE` is the precedent for the second.
Both apply to every operation in the table above.
`INSTAR_FETCH_ALLOW_LOOPBACK` is honoured only when it is set to `1`, `true`,
`yes` or `on`, in any case. It is read that strictly because it only ever
widens what instar will dial: a reading that took any non-empty value as a yes
would turn `INSTAR_FETCH_ALLOW_LOOPBACK=false` into permission. `0`, `false`,
`no`, `off` and an empty value are each the same as not setting it, and any
other value allows nothing and says so:

```
instar: INSTAR_FETCH_ALLOW_LOOPBACK is set to something that is not one of 1, true, yes or on, so it allows nothing and a loopback address is still refused
```

`INSTAR_FETCH_TRUST_ANCHOR` is a path, and a path that cannot be read -- or
that names an empty or oversized file -- ends the run naming the variable and
the file. A path that is read prints a line saying so; see
[TLS](/components/instar/info/#tls) for what it replaces and how to make the file.

`INSTAR_FETCH_ALLOW_LOOPBACK` exists because every address a server can be
bound to on a developer machine or a build runner is on the deny list, so
without it there is no address a local server could listen on that instar
would dial. It forgives a loopback denial and only that: the metadata
address, the private ranges and every other class stay refused whatever the
environment says. A run that honours it says so on stderr at any verbosity,
because a run that reached the machine it is running on because of an
environment variable is one whose output should admit it:

```
instar: INSTAR_FETCH_ALLOW_LOOPBACK is set, so a remote input may name a loopback address on this machine. Nothing else the address policy refuses is allowed by it
```
