# Node resource health

Shaken Fist watches whether the storage a node depends on is actually
working, and takes an unhealthy node out of service automatically. This
is separate from the two older notions of node health:

- **`missing`** — the node has not checked in within
  `NODE_CHECKIN_MAXIMUM`. This is about the node being *reachable*.
- **`degraded`** — one of the node's daemons is self-reporting as not
  running. A degraded node is still a scheduling candidate.
- **`error`** — a resource the node depends on has failed (or the node
  has been missing for a long time). An errored node is **not** a
  scheduling candidate, and its blob replicas stop counting toward
  replication targets.

Node resource health drives that `error` state from the health of the
node's storage. It exists because of a real incident: a hypervisor lost
the NVMe drive backing its blob store, every access to
`/srv/shakenfist/blobs` returned `EIO`, and yet the scheduler kept
placing new instances there for hours because nothing it consulted
looked at the blob store.

## What is checked

Each object type declares the local storage paths it depends on to be
healthy. sf-resources works out which object types this node hosts from
its role flags and probes the union of their paths (de-duplicated, so a
shared path is probed once):

| Object type | Paths (under `STORAGE_PATH`) | Hosted on |
|-------------|------------------------------|-----------|
| Instance | `instances`, `image_cache`, `blobs` | hypervisor nodes |
| Blob | `blobs` | every node (any node can hold a replica) |
| Upload | `uploads` | every node (any node can receive an upload) |

So a hypervisor probes `instances`, `image_cache`, `blobs` and
`uploads`; a database-only node probes only `blobs` and `uploads`. Paths
are `STORAGE_PATH`-relative (default `/srv/shakenfist`).

Each path is checked two ways:

- **Cheap check, every cycle** (`NODE_HEALTH_CHECK_INTERVAL`, default
  60s): a `statvfs` of the path. A raised error (the store is gone) or a
  read-only mount (`ST_RDONLY`) is unhealthy. This bounds how quickly a
  fully-dead path is noticed.
- **Write heartbeat, less often** (`NODE_HEALTH_WRITE_INTERVAL`, default
  300s): a write-plus-`fsync` of a `_heartbeat` file in the path. This
  catches write-only failures a read cannot see (a directory can
  `statvfs` fine while writes fail), and doubles as a forensic
  "last seen live" timestamp on disk. The write interval is deliberately
  longer than the check interval so the heartbeat does not consume write
  endurance on flash unnecessarily.

## The NFS subtlety

sfcbr and similar deployments mount storage over NFS with the `hard`
option. **A `hard` NFS mount hangs indefinitely when the server dies**,
rather than returning an error. A `statvfs` or write on such a mount
blocks forever.

Because of that, every probe runs under a deadline
(`NODE_HEALTH_PROBE_TIMEOUT`, default 30s) on a separate thread, and **a
probe that times out is itself the unhealthy signal**. A path whose
previous probe is still outstanding is not probed again, so a hung mount
leaks at most one blocked thread per path.

This also means that for NFS-backed storage, the node-level probe — not
the instance-level qemu pause — is the primary detector. A qemu disk
error policy pauses a domain on `EIO`, but a hung `hard` mount produces
no `EIO`: the I/O just blocks. The node probe's timeout is what catches
it.

## What happens when a path fails

sf-resources moves the node to `error`. From that alone, by existing
mechanics:

- the scheduler stops placing new instances on the node (an errored node
  is not an "active" candidate); and
- the node's blob copies stop counting as replicas, so the replicator
  rebuilds them to `BLOB_REPLICATION_FACTOR` on other nodes.

The diagnosis is recorded as a `health` event on the node, naming the
failed path, the object types that depend on it, and the failure detail
(for example `timeout` for a hung mount, or `readonly` for a read-only
remount). If metrics are enabled, the `node_resource_health` gauge on
the resources metrics port reads `0` for an unhealthy node and `1`
otherwise — a scrapeable signal you can alert on.

Then the cluster daemon, running on a surviving node, cascades the
failure, **gated on which object type was affected**:

- if instance storage failed, the node's instances are moved to
  `<state>-error` (terminal — not deleted; you can still snapshot them);
- if the blob store failed, the node's blob location records are dropped
  and re-replication is requested.

An `uploads`-only failure errors nothing and drops no replicas, but the
node still goes `error` and out of scheduling. This is why the blast
radius follows the dependency lists rather than a blanket "node is bad"
flag.

Separately from the health verdict, the daemons which *use* a path say
so in the log when it stops being usable, once when it breaks and once
when it recovers:

```
Storage path /srv/shakenfist/blobs is unusable: it is unstatable
  (Input/output error, errno 5)
```

The wording tells the cases apart, because they want different
responses: `unstatable (..., errno 5)` or `errno 19` is the storage
itself gone (a shut-down filesystem or a device which has left the bus,
and the errno is what you correlate against the host's kernel log), `a
regular file where a directory belongs` is something a person or a
stray process put there, and `a dangling symlink to ...` names the
target it points at. While a path is unusable, sf-resources omits its
`disk_free_*` metric — which every consumer reads as no free space, so
the node is given no new work needing it — and sf-cleaner skips its blob
sweep entirely rather than mistake a store it cannot read for an empty
one.

## Recovery

**A node's resource-health error never clears automatically.** A marginal
disk that flaps in and out of readiness would otherwise flap the node in
and out of scheduling, which is worse than staying out until a human
looks. Recovery is deliberately an operator action:

1. Fix the underlying storage (replace the disk, remount, restore the
   NFS server) and confirm the path is healthy.
2. Return the node to service:

   ```
   sf-ctl return-node-to-service --node-name <node>
   ```

   (Run without `--node-name` to return the local node. `clear-node-error`
   is the former name of this command and still works.) This moves the
   node from `error` back to `created`. If the storage is still bad,
   sf-resources will re-error the node within one check interval, so a
   premature return is safe — it simply will not stick.

Returning the node returns only the **node** to scheduling. Any
instances that were errored when the node failed stay in `<state>-error`
— snapshot or delete them as you see fit; they are not automatically
revived.

An errored instance still counts against its namespace: a namespace cannot
be deleted while it holds an instance in any state but `deleted`, so delete
the errored instances first. That delete is carried out by the instance's own
node, so it needs the node back in service. If the node is gone for good,
delete the node instead — `sf-client node delete <node>` — and sf-cluster
deletes every instance placed on it, whatever state it is in, releasing their
placements and interfaces and freeing their namespace to be deleted. Nothing
is recoverable from those instances afterwards, so snapshot anything you want
to keep while the node is still only errored.

Deleting the node also drains the work still queued to it and aborts the
cluster operations that work belonged to — including the network operations
a network node is given, which no other node's dispatcher will ever pick up.
This matters when a role moves between hosts: until the operation is aborted
it still counts as in flight against whatever it targeted, and the object it
targeted is skipped by reconciliation for as long as that lasts. An aborted
operation is not retried in place; the thing which wanted it notices the
drift again and asks the node which now holds the role.

## Returning a repaired node to service

Taking a node out by deleting it — the paragraphs above — is how a node
comes out of the cluster for repair, because deleting it is what marks its
instances gone. Putting it back is the same command as clearing an error:

```
sf-ctl return-node-to-service --node-name <node>
```

It works from `error` and `deleted`, and refuses anything else.
There is no ordering requirement: the daemons on a `deleted` node start
normally, and neither they nor the sentinel start handshake move the node, so
it stays out of service until this command is run and no restart is needed
afterwards.

What comes back and what does not:

- The **node** returns to `created`, and the scheduler will place on it
  again.
- Its **blob locations were dropped** when it was deleted, so the cluster
  no longer believes it holds any blob. A replica held only on that node
  is gone; the rest are re-fetched from other nodes as they are used. This
  is the right answer for the case that prompts most deletes — a replaced
  blob store disk, which really is empty. While the node stays out of
  service its cleaner does not re-record any blob files still on disk, so
  if the disk was *not* replaced those blobs are only rediscovered, within
  five minutes, after the node is returned to service.
- **Instances** placed on it were deleted along with the node and are not
  revived. Snapshot anything worth keeping before the delete, not after.
- Queued **work and cluster operations** for the node were drained and
  aborted. Whatever wanted them notices the drift again and asks the node
  which now holds the role.

A node that is `missing` rather than deleted needs nothing: once it checks in
again sf-cluster returns it to `created` on its own. This command does not
take a `missing` node, because sf-cluster would re-mark one that is not
checking in as `missing` within one maintenance pass. For a node that is gone
for good, use `sf-client node delete`.

Returning a node while sf-cluster is part way through cleaning up after its
delete can let the tail of that pass finish. It only removes instances and
blob locations the delete had already doomed, so nothing is lost that was not
already going.

## Configuration

| Setting | Default | Purpose |
|---------|---------|---------|
| `NODE_HEALTH_CHECK_INTERVAL` | `60` | Seconds between health evaluations. Bounds detection latency for a fully-dead path. |
| `NODE_HEALTH_WRITE_INTERVAL` | `300` | Seconds between authoritative write heartbeats. Catches write-only failures; kept long to limit writes to flash. |
| `NODE_HEALTH_PROBE_TIMEOUT` | `30` | Deadline for a single probe. A probe that overruns is treated as unhealthy — this is how a hung `hard`-NFS mount is caught. |
| `MAX_HEALTH_EVENT_AGE` | `90 days` | Retention for the `health` diagnosis event. Must exceed the longest time a node is expected to sit errored — the cluster cascade reads the blast radius back from this event, so pruning it while a node is still errored would strand the cascade after a cluster-daemon restart. |

The checked paths are `STORAGE_PATH`-relative subdirectories and are not
individually configurable; they follow the object types a node hosts. Each
is created once when the resources daemon starts (a subdirectory such as
`uploads` may not exist yet on a node that has never received an upload), so
during probing an I/O error, a read-only remount, a hung mount, or a
vanished directory all mark the node errored.

One case is deliberately **not** detected: if `STORAGE_PATH` is a network
mount that is *cleanly* unmounted (rather than failing with an I/O error or
hanging), the mount point reverts to a writable local directory and the
probe cannot tell it apart from healthy shared storage. Shaken Fist targets
the failure modes a dead or hung store actually produces (I/O errors,
read-only remounts, hangs); use a `hard` mount, which hangs rather than
silently detaching, and monitor the mount separately if this matters to your
deployment.

## See also

- [Scheduler](scheduler.md) — why an errored node is not a placement
  candidate.
- The node state machine in the developer guide documents the full set
  of node states and transitions.
