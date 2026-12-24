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

   (Run without `--node-name` to act on the local node.
   `sf-ctl clear-node-error` is an alias for the same command.) This moves
   the node from `error`, `deleted` or `missing` back to `created`, and
   refuses a node in any other state. If the storage is still bad,
   sf-resources will re-error the node within one check interval, so a
   premature return is safe — it simply will not stick.

Returning the node to service returns only the **node** to scheduling. Any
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

### Returning a deleted node

A node you deleted to force its instances to be marked gone comes back the
same way:

```
sf-ctl return-node-to-service --node-name <node>
```

This is the only thing which makes the `deleted` → `created` transition. The
node's daemons do not: a daemon starting on a deleted node records its own
state and leaves the node deleted, because a decommissioned node must not
return to the scheduler just because something restarted on it. Before this
command existed the daemons tried, failed, and crash looped the node instead
(issue 5302), so a node on a version without it should be upgraded rather
than repaired in place.

You will see each daemon say so as it starts, once per unit, in its journal
and as an audit event on the node:

```
queues daemon is running, but this node is in state deleted and will not be
scheduled to until an operator runs sf-ctl return-node-to-service
```

That is the signal that the node record still needs reviving. The same line
appears for a node in `error`. If you see it after running the command,
something re-errored the node -- check the health events with
`sf-client node show <node>`.

The instances which were deleted with the node do not come back, and the
blob locations which were dropped stay dropped for as long as the node is out
of service: its cleaner does not re-record the blob files still on its disk,
so that it does not fight sf-cluster's drop of those same locations. The node
rejoins as a fresh target. A replaced disk therefore rejoins empty and the
replicator refills it like any other node. A disk which was *not* replaced has
its blobs rediscovered by the first five minute cleaner pass after the return
to service, which may leave those blobs over-replicated, since the replicator
will have refilled them elsewhere in the meantime, until the cluster prunes
the extra copies. Anything you wanted from the deleted instances had to be
snapshotted before the delete.

Deleting the node also drains the work still queued to it and aborts the
cluster operations that work belonged to — including the network operations
a network node is given, which no other node's dispatcher will ever pick up.
This matters when a role moves between hosts: until the operation is aborted
it still counts as in flight against whatever it targeted, and the object it
targeted is skipped by reconciliation for as long as that lasts. An aborted
operation is not retried in place; the thing which wanted it notices the
drift again and asks the node which now holds the role.

## Network link health

Storage is not the only resource a node can degrade without dying. A
node's network is in its storage path — blobs replicate node to node, a
running instance's backing file is read over the network whenever this
node holds no replica, volumes can come from NFS, and on a deployment
whose database tier is off the hypervisors every database round trip
crosses the management interface. A NIC which has renegotiated to 100
Mbps, or which is dropping frames, is a poor place for new work, and
node liveness cannot see it: the node still checks in.

sf-resources therefore publishes the network's *health* alongside the
byte counters it has always published, as metrics on each node's
resources port and in its `node_metrics` row:

| Metric | Meaning |
|--------|---------|
| `network_read_errors`, `network_write_errors` | Interface errors, summed across the node's interfaces, as counters. Each also carries a `_delta` and a `_delta_per_second` beside it, like the byte counters. |
| `network_read_drops`, `network_write_drops` | Dropped packets, on the same terms. |
| `network_mesh_up`, `network_egress_up` | `1` if the interface named by `NODE_MESH_NIC` or `NODE_EGRESS_NIC` is up, else `0`. |
| `network_mesh_speed_mbits`, `network_egress_speed_mbits` | Negotiated link speed in Mbit/s, or `0` if the driver does not report one. |
| `network_mesh_duplex`, `network_egress_duplex` | `0` unknown, `1` half, `2` full. |
| `network_mesh_mtu`, `network_egress_mtu` | The interface MTU, which the mesh needs headroom in for the VXLAN encapsulation. |

Two things about that table are deliberate.

The error and drop counters are **node-wide sums**, because
`net_io_counters()` is read without `pernic=True`. A node's mesh and
management traffic are summed into one figure, which is enough to say
"this node is losing frames" and not enough to say which interface is
losing them. Splitting them would change the shape of the two byte
counters consumers already read, so it is a separate change.

The link figures are published **per role, not per device**. A
hypervisor's tap and bridge devices come and go with its instances, so a
gauge per device would name a Prometheus metric after a device which no
longer exists and go on reporting its last reading forever. Where
`NODE_MESH_NIC` and `NODE_EGRESS_NIC` name the same device — the default
— both roles report the same figures. Where either names a device this
node does not have, **its keys are absent entirely** rather than
published as zero, on the same reasoning as a `disk_free_*` for an
unreadable path: a published `up` of `0` would read as a NIC which had
fallen over, when what has actually happened is that the node's
configuration names the wrong device. If a role's keys are missing from
a node, check that setting against `ip link show`.

A change in any of these link figures writes one audit event on the node
(`network mesh link state changed`, `network egress link speed changed`,
and so on, each carrying the device name and the before and after
values), and a link going down also logs a warning. The event is written
on the transition only, not every cycle, so a node with a dead NIC
carries one findable event rather than one a minute — read them with
`sf-client node show <node>`. The first publish after the daemon
restarts has nothing to compare against and so announces nothing; the
metric still says what the link is doing.

**None of this takes a node out of scheduling.** Unlike a failed storage
path, a NIC which is down or slow does not error the node and does not
remove it from the candidate list — the figures are there to be alerted
on and to diagnose with. Shedding work from a node because of its error
rate is a less safe inference than shedding it for disk busy time, and
there is no tuned threshold for it yet (issue 5383). A node whose
network is genuinely gone is still caught by liveness.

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
