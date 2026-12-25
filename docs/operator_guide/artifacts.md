# Artifacts

## Checksums

As of Shaken Fist v0.7, blob replicas are regularly checksummed to verify that
data loss has not occurred. The following events imply a checksum operation:

* snapshotting an NVRAM template.
* creation of a new blob replica by transfer of a blob from another machine in
  the cluster (the destination is checksummed to verify the transfer).
* transcode of a blob into a new format (the new format is stored as a
  separate blob).
* conversion of an upload to an artifact.

The following events _should_ imply an artifact checksum, but we found that
performance suffered too much for very large blobs:

* download of a new blob from an external source (artifact fetch for example).
* snapshotting a disk.

Additionally, all blob replicas are regularly checksummed and compared with what
the record in the database believes the correct value should be. These comparisons are
rate limited, but should happen with a maximum frequency of
CHECKSUM_VERIFICATION_FREQUENCY seconds, which defaults to every 24 hours. It is
possible if you have a large number of blob replicas on a given node that the node
will be unable to keep up with checksum operations.

If a blob replica fails the checksum verification, CHECKSUM_ENFORCEMENT is set
to True _and is not in use on that node_, then the replica is deleted and the
cluster will re-replicate the blob as required. If the blob replica is in use,
there isn't much Shaken Fist can do without disturbing running instances, so the
error is logged and then ignored for now.

Checksums are also used when a new version of an artifact is created. If the
checksum of the previous version is the same as the checksum for the proposed
new version, the proposed new version is skipped. Artifact uploads from v0.7 can
also skip actual upload of the contents of the artifact if there is already a
blob in the cluster with a matching checksum.

## Verifying a download against the mirror

The checksums above answer "does this replica still hold the bytes we
stored?". They say nothing about whether the download arrived intact —
for that, it has to be compared against a digest the mirror published.

When an image shortcut resolves to a mirror which publishes a digest
file beside its images, Shaken Fist fetches it, hashes the download as
it streams past, and refuses the image if the two disagree. A
mismatched download is deleted rather than registered, so it cannot
become a usable image, and the artifact fetch fails with the
`fetched image does not match its published checksum` event carrying
both the expected and the actual digest.

The digest is only read when the image is about to be fetched from the
mirror. An image the cluster can already serve from a cached blob is
not re-verified against the mirror's digest -- that digest describes
the mirror's copy, and the cached copy was checked when it was fetched
-- so no digest file is requested on that path. Nor is one requested
when a fetch falls back to the cached copy because the source could
not be reached at all: that path is the one which exists for a broken
mirror, and it no longer asks the broken mirror anything.

Which digest is used is whatever the mirror actually publishes,
strongest first. For cirros that is `SHA256SUMS` where it exists and
`MD5SUMS` otherwise: cirros publishes SHA256SUMS only from 0.6.3
onwards, and releases before that have MD5SUMS and nothing else, so
md5 is kept as a fallback rather than dropped. The algorithm which
actually verified an image is recorded on the event, so an operator
can tell a sha256-verified fetch from an md5-verified one without
guessing. (md5 is deliberately absent from `BLOB_HASH_ALGORITHMS` and
is not used for anything else.)

A fetch from a mirror which publishes no digest we can read is
recorded as `fetched image had no published checksum to verify
against`. That is a different fact from a fetch which was checked and
passed, and reading these events back should not require guessing
which happened.

The check fails open by default. A digest file which cannot be read — a
404, a timeout, a connection failure, or a file which does not name the
image — lets the fetch go ahead unverified, with that event as the only
record. So by default anyone able to stop the digest request arriving
turns the check off, on an `https://` mirror as much as a plain
`http://` one. Watch for the `no published checksum` event on a mirror
known to publish digests.

Set `REQUIRE_IMAGE_CHECKSUM` to `True` to ask for the stronger property
instead: a mirror fetch for which no digest could be read is refused
before the download starts, with a `refusing image fetch with no
published checksum` audit event, and the artifact (and any instance
waiting on it) goes to `error`. The default is `False` because much of
an existing fleet points at mirrors which publish nothing at all, and
turning this on there would refuse every fetch. Turn it on when the
mirrors you have configured — `DOWNLOAD_URL_CIRROS` and
`CHECKSUM_URL_CIRROS`, or an `IMAGE_DOWNLOAD_URL` of your own — are
known to publish digests you trust.

Note that "no digest could be read" includes an artifact whose source
URL is an arbitrary one, because nothing publishes a digest beside it
for us to find: with `REQUIRE_IMAGE_CHECKSUM` set, those fetches are
refused too. The rule is simply that wherever the fail-open event above
would have been recorded, the fetch is refused instead. A copy served
from elsewhere in the cluster is not a mirror fetch, so it is
unaffected — including the fallback to an already cached version when
the source cannot be reached.

What this establishes is integrity, not authenticity. It catches a
truncated or corrupted download and a mirror serving the wrong file. It
does not catch a deliberate substitution: the digest is fetched from
the same mirror, by the same route, as the image, so anyone able to
replace one can replace the other. The default cirros URLs
(`DOWNLOAD_URL_CIRROS` and `CHECKSUM_URL_CIRROS`) are already
`https://`, which keeps someone on the path from replacing either, but
not the mirror itself or whoever controls it: that the two agree only
says they came from the same place. An override pointing at a plain
`http://` mirror loses even the protection from someone on the path.
md5 adds nothing against an adversary either way, which is one more
reason sha256 is preferred when a release publishes it.

Each digest is labelled by its length (32 hex characters is md5, 64 is
sha256, 128 is sha512), never by the name of the file it came from, so
a mirror serving `MD5SUMS` under the name `SHA256SUMS` costs a warning
rather than failing every fetch as a mismatch. A `CHECKSUM_URL_CIRROS`
override written before the template took `%(digest_file)s` — one
pointing at `.../%(vernum)s/MD5SUMS`, which was the shipped default —
is still honoured: the one file it names is read, and its digest is
used under whatever algorithm its length identifies.

A copy served from elsewhere in the cluster is not a mirror fetch, and
does not carry the mirror's digest: that blob was verified when it was
originally fetched, and the mirror's digest describes the mirror's
copy rather than this one.

## Transient fetch failures

A fetch which fails on the network rather than on the content is retried
before the artifact is given up on. An unreachable mirror, a 5xx, a DNS
hiccup, or a blob replication whose every source timed out awaiting our
transfer connection, re-queues the fetch after 15, then 30, then 60
seconds. Each attempt is recorded on the artifact as a `transient fetch
failure, will retry` or `transient blob replication failure, will retry`
event carrying the attempt number. Only once that budget is spent does
the artifact enter `error`, and only then is an instance waiting on the
fetch torn down.

So an artifact which sat in `creating` for a couple of minutes and then
succeeded hit a blip rather than anything wanting attention, and one
which errored was unreachable for the better part of two minutes. The
retry exists because the alternative was worse than the outage: a
one-second blip during an `instance create` errored the artifact within
about fifteen seconds and deleted the instance with it, so a patch
reboot of a mirror cost a user manual cleanup.

Neither path errors an artifact which already has a good version, since
other nodes still hold valid copies: only one still in `initial` or
`creating` is errored. An upstream fetch which was updating such an
artifact falls back to the already cached version first, and retries
only if that cached copy is unusable too.

The retry budget is a general cluster-operation facility rather than
something artifacts have of their own; [the database
internals](../developer_guide/database_internals.md#the-transient-failure-retry-budget-rides-on-the-work-item)
describe where the counter lives and why.

A fetch which never got as far as the network is retried on the same
budget. Only one fetch of an artifact runs at a time, and a second one
waits up to `MAX_IMAGE_TRANSFER_SECONDS` for the first to finish, so a
two gigabyte image arriving at 289 KB/s is a fetch that times out
waiting rather than a fetch that failed. That is a capacity condition
and the holder usually goes on to succeed -- it recorded a
`timed out waiting for a lock` retry rather than erroring the artifact
and tearing down the instance on the first timeout, which is what used
to happen.

### When no copy of the blob is online

A replication which failed and a replication which was refused now read
differently. When every node holding a copy of the blob is out of service --
stopped, shutting down, deleted, missing, errored, or in service but with no
transfers daemon reporting itself running -- the fetch does not attempt a
transfer at all. It records `there are no online sources for this blob` as an audit event on the
blob, and on the instance when one is waiting, and gives up on that attempt
immediately rather than opening a connection to a node which cannot answer.
Which node states count as in service, and why the answer takes both the
node's state and its daemons' own reports, is in [the node state
machine](../developer_guide/state_machine.md#in-service-and-able-to-serve).

The retry budget above is unchanged and still applies: the fetch is re-queued
after 15, then 30, then 60 seconds, so a node brought back within about a
minute and three quarters still satisfies the fetch, and only after that does
the artifact error and an instance waiting on it get torn down. What changed
is what each attempt costs. A blob whose only copy was on a stopped node used
to be asked for anyway -- a transfer request was created, the fetch waited
thirty seconds for a server which was not running to set it up, and that was
repeated four times before the attempt failed, which is about two and a half
minutes an attempt and something over ten minutes before the artifact
errored. The same outage now reads as four refusals inside two minutes, each
naming the actual problem.

Two things worth knowing when reading those events. The condition is a
database answer rather than a network one, so the event means the rows were
read and said the sources are offline. A read which could not happen at all
is a different failure and says so: the fetch raises a database error and the
operation is retried, rather than recording that the blob has no sources
anywhere, which it has no way to know. That distinction is why a burst of
`there are no online sources for this blob` across the cluster points at the
nodes holding the blob rather than at the database tier. It is also why the
fetch does not
retry it in a tight loop the way it retries a refused connection: ten seconds
later the same rows say the same thing, and the retry which can help is the
operation-level one, minutes apart, because what has to change is a node
coming back. And `BlobMissing` is not one condition -- the fetch path raises
it for "no online source holds this blob", which starting a node clears, the
image cache raises it for "no cached version satisfies this request", and
several paths raise it for "this blob does not exist at all", which nothing
clears. That last group is the one most often met: an artifact being
re-indexed reports a version it cannot retrieve, an image fetch cannot
resolve an `sf://blob/` reference, and an instance start cannot find a
backing blob, all with the same exception. The event text rather than the
exception is what tells those apart.

The repair is a node rather than a blob: return the node holding the copy to
service, or give the blob a second copy. A blob whose locations are all on
nodes which will never come back is the case the cleaner reports
separately, under [When a blob goes missing from a
node](#when-a-blob-goes-missing-from-a-node).

## A fetch which is no longer wanted stops waiting

A fetch waiting for another fetch of the same artifact re-reads, once
every thirty seconds, whether anybody still wants the image: the
instance whose create asked for it must still be in a state it can boot
from, and the namespace the fetch runs for must still exist. If either
of those has gone the wait ends there, with an `abandoning image fetch,
as it is no longer wanted` audit event naming which one, and the
operation ends in `abort` rather than `error` -- nothing failed, the
work simply stopped being wanted.

The wait is the one place this is worth re-checking, because whoever
holds the lock is putting a version into the very artifact this fetch
wanted: abandoning the wait costs the cluster nothing. Before this
existed, a fetch whose namespace was deleted nine minutes into a
thirty minute wait spent the remaining twenty one minutes waiting on
behalf of an instance which no longer existed, and then took the
failure path above -- which deletes a dependent instance.

The same question is asked again if a fetch fails for any reason: an
instance which has already gone is not driven into error by a fetch
which failed after it went.

## Deleting an instance does not cancel its image fetch

Deleting an instance cancels the outstanding cluster operations which
target it, so that none of them runs on against an instance which is
going away. The image fetch its create enqueued is an exception, for the
reason a snapshot is: the blob being fetched is cluster wide, it is
mostly paid for already, and the next instance which wants that image
gets it for nothing. So the fetch runs to completion and registers its
artifact version even though the instance which asked for it is gone,
and the instance records an `image fetch left running by enqueued delete
request` audit event saying so.

Cancelling it would not have stopped the transfer in any case. An abort
is read between an operation's tasks rather than during one, so a fetch
which is already moving bytes keeps moving them. What the abort did stop
was the operation recording its own result: an aborted operation is
hard deleted `CLUSTER_OPERATION_RETENTION` seconds later, which used to
happen while the transfer was still running, and the completion write
then had no operation left to write to.

A fetch which has not started moving bytes gives itself up instead, and
the delete still has nothing to do with it: see [a fetch which is no
longer wanted stops waiting](#a-fetch-which-is-no-longer-wanted-stops-waiting)
above. The rationale for leaving a fetch alone -- that the transfer is
mostly paid for already -- does not describe a fetch still queued behind
another fetch of the same artifact, and that other fetch is bringing the
image in regardless.

The delete does not wait for the fetch, which is the one way this differs
from a snapshot. A fetch touches none of the instance's disks, so there
is nothing for a delete to overtake by running first, and waiting would
hold the instance's CPU, memory and disk for the length of a download.

## What an image fetch cost, and whether it was cached

An instance which needs an image either gets it from a copy the cluster
already holds, or the node pulls it from the source. Which way it went
has always been visible as a status event on the artifact -- `fetching
image from within the cluster` or `fetching image from the internet` --
but only as a message, so a hit rate, or the bytes a cluster pulls from
the internet, meant reading every fetch by hand.

Each fetch now also records an `image fetch complete` usage event
carrying:

* `source` -- where the image came from:
    * `node` -- the blob was already on this node, so nothing moved;
    * `cluster` -- the cluster held a copy elsewhere, and it was
      replicated to this node;
    * `internet` -- the node pulled it from the source.
* `bytes` -- the size of the blob. It is the same whatever the source,
  so it is traffic only where `source` says something moved: summing it
  over `cluster` gives the bytes replicated inside the cluster, and over
  `internet` the bytes the cluster pulled from outside. Both describe
  the image's own blob only. An image which is a thin snapshot depends
  on a chain of parent blobs, and those are replicated to the node
  alongside it -- each marked by a `fetching dependency` status event
  -- without being counted here, in `bytes` or in `source`. A leaf
  reported as `node` can still have had a parent replicated for it, so
  for clusters with thin snapshots these sums are a lower bound. It is
  absent for a blob with no recorded size, so a sum over events which
  lack it is a lower bound too.
* `seconds` -- how long the fetch took, to the millisecond.
* `blob_uuid` -- the blob the fetch produced.

The event is written each time an instance is created from the artifact
on a node, not once per artifact version per node: the original image
is checked for even when a transcoded copy is already cached. On a node
creating many instances from one image most of these events are
therefore `node`, which is why that case is told apart from `cluster` --
counted together, the cluster hit rate would follow instance churn
rather than replication. `cluster` against `internet` is the hit rate
of the cluster's cache as a whole. A create already writes a handful of
status events, so one more per create is in proportion with them, and
nothing like the rate at which a maintenance pass or a poll writes
events.

A fetch which fails records no `image fetch complete` event, so these
rates are over fetches which succeeded; the failure itself is in the
artifact's audit events.

This covers the image fetch only. The transcode cache -- the separate
decision about whether a post-transcode version of an image already
exists -- is not instrumented, so a transcode hit rate still has to be
read out of the surrounding events.

## Sharing artifacts

Artifacts in the system namespace can be shared with all other namespaces.
Artifacts shared like this appear to the other namespaces as if they are local
to the other namespace, although non-system namespaces should not be able to
update such an artifact. This is useful if you have official or commonly used
images which you want to provide all users of a cluster -- for example an
official CentOS image that many users will want.

???+ info

    Another option for sharing artifacts is the "trusts" relationship between two
    namespaces, which is discussed in the [authentication section of the operator guide](authentication.md).

To share an artifact, use the command line client like this:

`sf-client artifact share ...uuid...`

To unshare an artifact, do this:

`sf-client artifact unshare ...uuid...`

## When a blob goes missing from a node

A blob file can disappear from a node without anything in the cluster
being asked to remove it: a disk which lost it, a filesystem which came
back empty, or a deletion which should not have happened. A running
instance does not notice, because qemu holds its open file descriptor
across the unlink, so the guest keeps serving and the loss only becomes
visible the next time that domain has to start.

`sf-cleaner` looks for this twice over, once every five minutes.

The first question is whether a blob the database says is on this node
is actually there. A "no" is answered by dropping the location, which
makes the database honest, and logs:

```
Blob missing from node  blob=<uuid>
```

That line on its own is routine. A node which has just had a disk
replaced produces a lot of them, and nothing is wrong beyond the copies
that disk was holding.

The same loop answers a second kind of "no": a location whose blob has
been deleted outright and whose database row has since been collected by
the deleted-object sweep. There is no blob left to record anything
against, so the location is removed by uuid and the pass logs:

```
Dropping the location of a deleted blob  blob=<uuid>
```

That is bookkeeping rather than a loss -- the blob was deleted, and this
is the record of it going. It appears in a burst the first time a node
runs this version against a cluster which has accumulated such rows, and
should then be rare: the hard delete removes the locations with the blob,
so a new one should only appear if a node was down when its blob was
deleted.

The second question is the one that matters for a running instance: does
an instance on this node need a blob which is not here? That question
has to be asked separately, because dropping the location above also
takes the blob out of the node's blob list, so nothing would ask about
it again. There are three answers:

- **A copy exists on another node.** The node asks for it back, as an
  ordinary `node_blob_op` with the `ensure_local` task, and logs
  `Re-fetching a blob instances on this node need`. The blob gets an
  event saying a re-fetch was requested, once per discovery rather than
  once per pass. The request itself is repeated, because an operation
  which terminated without fetching anything -- too little disk space on
  the node, say -- has to be made again, but it is repeated on a backoff
  which doubles from one pass to one an hour: the other reason an
  operation terminates without fetching anything is that every remaining
  copy is on a node which is down, and that does not improve by being
  asked 288 times a day. A transfer already in flight is not asked for a
  second time, whether it is a cluster operation or an inline fetch
  writing its `.partial` file, so a large blob does not accumulate one
  operation per pass while it arrives. A blob which arrives and goes
  missing again starts the backoff over.

- **A copy exists, but in a state nothing will replicate.** A blob which
  is deleted or errored is one `ensure_local()` refuses to copy, so no
  operation would move it even though other nodes still hold it. This is
  logged once at `error` as `A blob instances on this node need is not
  in a replicable state`, with the blob's state and the number of other
  locations, and recorded as an event on the node, the blob and each
  affected instance. **This is not data loss**: the copies are still
  there, and restoring the blob's state -- usually by finding out what
  deleted it while an instance still needed it -- brings the instance
  back without going to backups.

- **No copy exists anywhere.** The data is gone and nothing in the
  cluster can bring it back. This is logged once at `error` as `No copy
  remains of a blob instances on this node need`, and is recorded as an
  event on the node (which also names the affected instances), on the
  blob, and on each affected instance.

Both of the last two write the same event on the affected instances --
*instance cannot start until its backing blob is restored* -- because the
instance cannot start either way and the blob's state is not something a
tenant can act on. That is what a tenant asking "why will my instance not
boot?" needs to see.

Both the events and the `error` log line are written once per discovery
rather than once per pass. A gap only an operator can close lasts as long
as they take to close it, so a line per pass is 288 a day per blob, which
buries the discovery rather than repeating it; the events are the durable
record that the gap is still open, and the log line is the notice that it
opened. A blob which moves from the second answer to the third -- its last
other copy goes too -- is a new discovery and is reported again, and so is
one which is restored and lost a second time. Restarting `sf-cleaner`
forgets what it has reported, so each gap which is still open is reported
once more.

The affected instances are not errored or deleted. Every instance error
state is terminal, so erroring one would make an instance unrecoverable
the moment an operator restored its blob -- which is the opposite of what
is wanted. They stay as they are, running if they were running, and fail
only at their next start.

At that next start `sf-queues`' instance restore checks the backing files
each disk was created with before it tries, so an absent backing file is
reported precisely rather than retried. It logs `Not restoring instance,
its backing files are missing from this node` with the paths and the blob
uuids, and writes the same fact as an event on the instance. This is the
one restore failure the daemon treats as permanent: the ordering failure
it normally sees -- a `br-vxlan-*` bridge which does not exist yet -- goes
away by itself moments later, and a missing backing file never does.

### A blob which is back but still not startable

Re-fetching the blob is not always enough, and the restore says which
case it is in. An instance's disks do not have the blob store as their
backing chain; they have the *transcode* of each backing blob, in
`$STORAGE_PATH/image_cache/<blob uuid>.qcow2`. The cleaner's blob sweep
removes a blob's cache entry whenever it removes the blob file, and a
lost disk takes both, so the usual shape after a disk failure is a blob
which comes back and a transcode which does not.

The cleaner rebuilds that transcode itself now, on the same backoff as
the blob re-fetch: a pass which finds the blob present and its cache
entry absent asks for the same work an instance create would do. The
blob's events say when that happened --
`image cache transcode missing for a blob instances on this node boot
from, rebuild requested` -- and it is written once per gap rather than
once per pass. What the repair restores is the backing file, not the
running guest: the instance was recorded powered off when its restore
found the gap, and nothing starts it again, so it still needs starting
once the entry is back.

The cleaner does not give up: it asks again on a backoff which doubles to
an hour and then stays there, for as long as an instance on the node
needs the blob. So the signal that the automatic repair is not going to
close the gap is a second event, after several attempts --
`image cache transcode of a blob instances on this node boot from could
not be rebuilt after 5 attempts, an operator is needed` -- and that is
what the manual recipe below is the fallback for (see [issue
5279](https://github.com/shakenfist/shakenfist/issues/5279)).

The `transcode_only` field in the log line and the instance's event lists
exactly the blobs in that position: present in this node's blob store,
absent from its image cache. Those need you, and the recipe below is what
they need.

A blob in `blobs` but not in `transcode_only` is missing from the blob
store as well, which is either a blob the cleaner is fetching back or one
it has nothing to fetch from -- and the two look identical from the
restore's point of view, because neither is on disk yet. The blob's own
events are the discriminator: `sf-client blob events <uuid>` and look for
`blob missing from a node whose instances need it, re-fetch requested`
(on its way), `blob needed by an instance here is not in a replicable
state` (other copies exist but the blob's state stops them moving), or
`blob lost, no copy remains in the cluster` (restore from backup, or
accept the loss). A blob with no copy left anywhere is the one case on
this page where nothing the cluster does will help, so it is worth
checking rather than assuming the fetch is still in flight.

To put a transcode back by hand -- only when the automatic repair has
not closed the gap, because converting onto the same path by hand races
the cleaner's own conversion -- run this on the node hosting the instance
for each blob the event named, with the same cluster size Shaken Fist
transcodes with -- a backing file with a different one still works,
but every instance built on it then differs from the rest of the cluster:

```
qemu-img convert -t none -o cluster_size=2048K -O qcow2 \
    $STORAGE_PATH/blobs/<first two characters of uuid>/<blob uuid> \
    $STORAGE_PATH/image_cache/<blob uuid>.qcow2 -c
```

`2048K` is `QCOW2_CLUSTER_SIZE` in `shakenfist/constants.py`; check it
there rather than trusting this page, because the page cannot follow the
constant.

Where the blob is already qcow2 with that cluster size Shaken Fist hard
links it rather than converting, which is cheaper and equivalent:

```
ln $STORAGE_PATH/blobs/<first two characters of uuid>/<blob uuid> \
    $STORAGE_PATH/image_cache/<blob uuid>.qcow2
```

Check with `qemu-img info` before choosing. Either way, finish with the
ownership change Shaken Fist makes on every cache entry it creates
itself, so that the restored one is not the odd entry out on the node:

```
chown libvirt-qemu:libvirt-qemu $STORAGE_PATH/image_cache/<blob uuid>.qcow2
```

The user and group are `LIBVIRT_USER` and `LIBVIRT_GROUP` in the node's
configuration, and those are their defaults. Then start the instance.
