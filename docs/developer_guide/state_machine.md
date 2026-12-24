# Shaken Fist's State Machine

Shaken Fist implements a state machine for each object type. This page documents
the possible states for each object, and which transitions between states are
valid.

Shaken Fist rigidly enforces the state model defined for each object, and will
raise an exception if an unexpected transition occurs. The state model for a
given object is defined in the `state_targets` map in the object class for those
keen on reading code. An entry in that map is a tuple of the states which may
be reached, a bare string where only one can be, or `None` where none can;
`transition_permitted()` is the only reader and normalises all three, so the
answer does not depend on which was written.

Each diagram below draws the map and nothing else.
`shakenfist/tests/test_state_machine_doc.py` parses every `stateDiagram-v2`
block on this page and compares its edges with the `state_targets` of the
object the section names, so a transition added to the code without the
diagram, or drawn here and refused by the runtime, fails the unit suite. A
section which grows a diagram no object claims fails it as well.

Objects marked as `deleted` are removed from MariaDB after sitting deleted for
some period of time. This is called a "hard deletion" and the period of time is
configured with the CLEANER_DELAY configuration option. Once an object is hard
deleted it will no longer appear in any API request, as it no longer exists in
the database. The exception is that it will still appear in relevant events that
have not yet aged out.

## Error states always carry a reason

Every object type has at least one error state, and an object in one always
records why it got there. That reason is published as `error_message` in the
object's API view, and it is written at the same moment as the state itself:
`enter_error_state(state, reason)` on the object is the supported way in, and
it takes both.

This matters because the alternative leaves no record at all. Setting the state
and then the message as two separate writes leaves a window in which the object
says it failed and nothing says what failed, and loses the reason entirely if
the process dies in between. CI observed exactly that -- an instance in `error`
with `error_message` null, and no way to tell what had put it there.

Three rules follow. The first two are enforced -- by `_state_update()` and by
the `test_error_state_reasons` audit -- and the third says what the backstop
does when a caller gets it wrong anyway:

* A transition from one error state to another keeps the earlier reason, since
  the move to `error` from a `*-error` transition state has nothing new to say.
* A caller which enters an error state without a reason has `no reason
  recorded, see the node logs` recorded in its place, and an error is logged
  naming the line which set the state. The location goes to the log rather than
  the message because the message is visible to anyone who can read the
  object. The `test_error_state_reasons` audit reads the tree and fails on any
  write of a state -- an assignment to `.state`, `setattr()` or a direct
  `_state_update()` -- whose value is not provably a non-error state, so the
  fallback is a backstop rather than a supported path.
* `enter_error_state()` given an empty reason -- usually the text of an
  exception which had none -- still enters the error state, through the same
  backstop, and keeps the reason the object already had if it was in an error
  state already. Refusing the transition left the object in the state it was
  failing out of, and raised out of the error handler which was dealing with
  the failure.

## A retry which fails again is the `error` self-loop

An instance, a network, a network interface and an artifact each declare
`error` as one of `error`'s own targets, and the diagrams below draw that
self-loop. It is the state model saying that a second failure of an object
which has already failed is an outcome and not a corruption: deleting an
errored network is permitted, and a delete which fails again errors the
network again rather than wedging it.

Such a retry writes the reason and not the state. `_state_update()` returns
early when the new state is the one the object is already in, so
`enter_error_state()` takes its own branch for that case and records the newer
message. That is deliberately the opposite of the rule above about keeping the
earlier reason, which governs the move from a `*-error` transition state to
`error`: there the later write has nothing new to say, while here it is the
only record that the retry failed at all.

A type which omits the self-loop is not thereby refusing a repeated failure --
the same short circuit applies to every object, and only a caller which asks
`transition_permitted()` before writing sees the difference. It is saying its
`error` has somewhere else to be: a blob's is a waypoint the cluster daemon
moves on to `deleted`, a node's is cleared by an operator, and an agent
operation's is terminal. Each section below says which.

## Agent Operations

* `initial`: the first state for an agent operation. A UUID has been allocated,
  and a placeholder database entry created.
* `preflight`: some agent operations require additional queued steps such as
  fetching `blob`s to the correct `node`. These operations will be in `preflight`
  during this background work.
* `queued`: awaiting execution on the `instance`.
* `executing`: means the Agent Operation is now executing on the `instance`.
* `complete`: the Agent Operation has finished executing on the `instance`.
  Specifically, this means we have received a result from the agent for each
  command. If the agent crashes or a command never returns, this means the Agent
  Operation will never be marked as complete.
* `deleted`: the Agent Operation has been deleted.
* `error`: an error occurred while processing the Agent Operation.
* `expired`: a timing budget the caller set was exhausted -- either the
  wall-clock deadline (`deadline_seconds`), or the progress timeout
  (`progress_timeout_seconds`) while a command which reports progress was
  in flight. This is deliberately distinct from `error`, which means the
  Agent Operation itself failed. The reason is recorded as the state's
  message and as an audit event on the operation. Note that the two
  states are terminal in the same way, but of the two only `expired` is
  swept for hard deletion.
* `abort`: something this Agent Operation declared a `depends_on`
  dependency on failed, so the operation itself will never run. This is
  deliberately distinct from both `error`, which means the Agent
  Operation itself failed, and `expired`, which means a timing budget
  the caller set ran out. Like `expired`, and unlike `error`, an aborted
  operation is swept for hard deletion, because `abort` is one of
  `constants.FINAL_OBJECT_STATES`. The sidechannel dispatcher moves an
  operation into this state, and nothing else does: when an operation
  reaches the head of its instance's queue the dispatcher evaluates its
  `depends_on` edges, and aborts it instead of running it if a dependency
  failed, is gone, or has not finished within
  `AGENT_OPERATION_DEPENDENCY_WAIT`.

The `executing --> queued` edge is a retry of a stalled attempt, not a
failure: it fires when the executor made no progress rather than when it
reported an error, is bounded both by `AGENT_OPERATION_MAX_ATTEMPTS` and by
the operation's own deadline, and is never taken by `execute` operations.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial
  [*] --> error

  initial --> preflight
  initial --> queued
  initial --> deleted
  initial --> error
  initial --> expired
  initial --> abort

  preflight --> queued
  preflight --> deleted
  preflight --> error
  preflight --> expired
  preflight --> abort

  queued --> executing
  queued --> deleted
  queued --> error
  queued --> expired
  queued --> abort

  executing --> complete
  executing --> queued
  executing --> deleted
  executing --> error
  executing --> expired

  complete --> deleted

  error --> deleted

  expired --> deleted

  abort --> deleted

  deleted --> [*]
```

## Artifacts

* `initial`: the first state for an artifact. A UUID has been allocated,
  and a placeholder database entry created.
* `created`: the artifact has at least one version.
* `deleted`: the artifact has been deleted.
* `error`: the artifact is in an error state.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial

  initial --> created
  initial --> deleted
  initial --> error

  created --> deleted
  created --> error

  error --> deleted
  error --> error

  deleted --> [*]
```

## Blobs

* `initial`: the first state for an blob. A UUID has been allocated,
  and a placeholder database entry created.
* `created`: the blob has data associated with it.
* `deleted`: the blob has been deleted.
* `error`: the blob is in an error state. This is not a resting place: a
  blob reaches it when a snapshot fails, or when the last copy of its
  data is lost, and the cluster daemon's per-blob sweep moves it on to
  `deleted` an hour later. That transition is what removes the
  references the blob holds -- a thin snapshot's `depends_on` keeps the
  blob it was taken from alive -- so a blob left in `error` forever
  would pin another blob's data forever with it.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial

  initial --> created
  initial --> deleted
  initial --> error

  created --> deleted
  created --> error

  error --> deleted

  deleted --> [*]
```

## Instances

* `initial`: this is the first state for an instance. A UUID has been allocated,
  a placeholder database entry created, and a request to create the instance has
  been queued.
* `preflight`: the instance creation request has been dequeued and is being
  validated against the current state of the cluster by the scheduler. At this
  point any required resources (transfers of blobs inside the cluster and
  fetching of images from outside the cluster) also occurs.
* `creating`: the instance is being created on the `node`.
* `created`: the instance is now running.
* `delete-wait`: the instance is being deleted on its `node`.
* `deleted`: the instance is now deleted.
* `error`: the instance is unable to be used.

Any instance may enter the `error` state, which happens when something bad has
happened. That process involves the instance being moved to a transition state
named for the instance's previous state, so for example an instance which was
`created` that went into Error would transition through `created-error`. This is
done because the `error` transition is a queue job and happens sometime later.
Instances in the `error` state are not removed like those in the `deleted` state,
as we assume a caller must acknowledge an error occurred. To remove them, delete
the instance in `error` state.

The error message recorded when the instance entered its `*-error` transition
state is carried across the move to `error`, so an errored instance still
reports why it failed. Leaving the error states, for example by a delete which
ends in `deleted`, clears the message.

An error which was a placement refusal carries two more fields beside the
message: `error_stage`, the scheduling stage which refused the instance, and
`error_transient`, whether waiting can clear that refusal. Both are published
in the instance's API view and survive the move to `error` the same way the
message does. Callers rely on this: the `sf_instance` Ansible module replays a
create which preflight aborted when `error_transient` says a wait can clear it,
rather than matching the message text. See
[capacity refusals](../operator_guide/capacity_refusals.md#the-refusal-on-the-instance).

An instance whose start can never run is errored the same way. If the
operation carrying its preflight, start and create tasks is ended by a
`depends_on` dependency that is missing, failed, or never reaches a terminal
state, the instance moves to `initial-error` (and then `error`) with the reason
`instance start abandoned: ...`, rather than staying in `initial` indefinitely.
See [dependency waiting](network_dispatcher.md#dependency-waiting-and-deferred-re-queue)
for when that happens.

The state model also permits a `creating` or `created` instance to move directly
to `error`, and any of the `*-error` transition states to move on to `delete-wait`
or `deleted` as well as to `error`. An instance in `error` (or one of the
transition states) may likewise be sent to `delete-wait` or `deleted` when the
caller deletes it.

A delete which cannot stop the instance's domain stops there, and the instance
stays in `delete-wait`, keeping its disks, interfaces and placement: removing
the disks of a running guest, or releasing the memory and CPU it still holds,
would be worse than a slow delete. An instance deleted from an error state is
moved to `delete-wait` too. Five minutes later the cleaner starts stopping the
domain, one attempt a pass: a power off for two passes, then `virsh destroy` for
two, then SIGKILL for two, after which it gives up with an error event. Once
the domain stops it enqueues the delete again, which finishes as any delete of a
stopped instance does, ending in `deleted`. An instance in `delete-wait-error`
has no transition to `delete-wait`, so it stays errored, with its disks and
placement, until it is deleted again.

The following transitions are possible (note that hyphens have been replaced with
underscores in some state names due to limitations in the diagram renderer):

```mermaid
stateDiagram-v2
  [*] --> initial
  [*] --> error

  initial --> preflight
  initial --> delete_wait
  initial --> deleted
  initial --> initial_error

  preflight --> creating
  preflight --> delete_wait
  preflight --> deleted
  preflight --> preflight_error

  creating --> created
  creating --> delete_wait
  creating --> deleted
  creating --> creating_error
  creating --> error

  created --> delete_wait
  created --> deleted
  created --> created_error
  created --> error

  initial_error --> error
  initial_error --> delete_wait
  initial_error --> deleted
  preflight_error --> error
  preflight_error --> delete_wait
  preflight_error --> deleted
  creating_error --> error
  creating_error --> delete_wait
  creating_error --> deleted
  created_error --> error
  created_error --> delete_wait
  created_error --> deleted
  delete_wait_error --> error

  error --> delete_wait
  error --> deleted
  error --> error

  delete_wait --> deleted
  delete_wait --> delete_wait_error

  deleted --> [*]
```

## Mapping Rules

A mapping rule binds claims from a trusted issuer to a set of scopes in one
namespace. Writing a rule is atomic, so there is no error state.

* `initial`: the first state for a mapping rule. A UUID has been allocated and
  a database entry exists, but the rule's attributes have not been written yet.
* `created`: the rule is complete and may be used to exchange identity tokens.
* `deleted`: the rule has been deleted. It matches nothing from this point on,
  but keys it has already minted keep working until they expire.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial
  initial --> created
  initial --> deleted
  created --> deleted
  deleted --> [*]
```

## Namespace Claims

A namespace claim reserves aggregate cluster capacity for one namespace. Every
mutation is a single guarded database transaction, so there is no error state.

* `initial`: the first state for a claim. The guarded transaction has granted
  the claim and written its row, but the object's creation is not complete.
* `created`: the claim exists.
* `deleted`: the claim has been deleted. Claims are never *soft* deleted --
  the transaction which removes the claim's row is the one which returns its
  capacity to the cluster, because a claim sitting in `deleted` while its row
  still held capacity would promise that capacity to a namespace which no
  longer wanted it. This state is still reachable, because the orphan
  reconciliation sweep writes it to repair a claim row whose state row was
  lost, after which the usual reaper collects it.

Note that a claim carries a *second* state which is not this one. This state
machine describes the claim's existence; whether the claim still covers
placements is published separately as `coverage_state` (`active` or `expired`)
and is owned by the capacity reconciler's expiry sweep. An expired claim is
still a `created` object. See
[the scheduler operator guide](../operator_guide/scheduler.md#namespace-capacity-claims).

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial
  initial --> created
  initial --> deleted
  created --> deleted
  deleted --> [*]
```

## Namespaces

* `created`: the namespace exists.
* `deleted`: the namespace has been deleted.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> created
  created --> deleted
  deleted --> [*]
```

A namespace may only be deleted once it holds no instances and no networks,
and only an object in state `deleted` counts as gone — one in `error` is a
live row which merely failed at something. That matters more than it looks: an
instance or a network is reachable only through its namespace, so a namespace
deleted over the top of one leaves a row with no namespace, no owner, and no
sweep which would ever find it. An errored object has to be deleted first
(which is permitted from `error`, and may be retried) before its namespace can
be. For a network the question has to be asked as "is this `deleted`?" rather
than through `is_dead()`, which is true of `error` and `delete-wait` as well;
[Networks](#networks) says why. As a backstop, `Namespace.hard_delete()`
enqueues the delete of any instance or network which reaches it anyway,
alongside the keys, mapping rules, trusts and capacity claims it sweeps
(issues 4847 and 4863).

Which node carries that delete out differs between the two, and so does what
happens when that node is gone. An instance's delete is carried out by its own
node, so when the node is gone for good deleting the node is what clears the
instance instead: sf-cluster's deleted-node sweep deletes every instance placed
there which has not reached `deleted`, and does so twice in the one pass,
because the first delete of an instance in a `*-error` state only takes it to
`error` and there is nobody left to acknowledge the error to. A network needs
no equivalent sweep, because it is not placed on a node at all — its delete is
enqueued to the network node's queue rather than to any particular node's, so
the orphan the deleted-node sweep exists for cannot arise. What can happen
instead is that no node is configured as the network node: the role is static
configuration and nothing elects a replacement, so the enqueued delete is
drained by nobody and the namespace goes on refusing its own delete until the
role is filled again.

## Networks

* `initial`: first state for a network. A UUID has been allocated, database entry
  created, and a request to create the network on the `networknode` has been queued.
* `created`: the network has been created on the `networknode`.
* `delete-wait`: the network has been scheduled for deletion. Waiting for
  instances on the network to be deleted.
* `deleted`: the network is now deleted.
* `error`: the network has encountered an error and cannot be used.

A network is regarded as "dead" when it is in state `deleted`, `delete-wait` or
`error`. "Dead" means "do not act on this network", not "this network is gone":
a network in `error` still holds its vxlan, its network namespace, its dnsmasq,
its NAT rules and its IPAM reservations, and so does one in `delete-wait` until
its teardown actually runs. That is not the same as still waiting for its
interfaces to drain, because the wait is bounded: the delete operation defers
for roughly nine minutes while interfaces remain attached
(`_DELETE_DRAIN_DELAYS` in `shakenfist/operations/net_op.py`) and then errors
the operation out. Nothing on that path writes the network's own state, so a
network whose drain budget ran out stays in `delete-wait` holding everything
and no longer waiting for anything. A guard which asks "is this network gone?"
therefore has to ask for `deleted` specifically rather than calling `is_dead()`
— which is why a namespace may only be deleted once every network it holds is
`deleted`, and why `DELETE /networks/<ref>` accepts a network in `error`
(`error` → `deleted` is a permitted transition, and the teardown checks for
each thing before removing it, so it is safe to run against a partly built
network). As a backstop, `Namespace.hard_delete()` enqueues the delete of any
network which reaches it anyway.

The following transitions are possible (note that hyphens have been replaced with
underscores in some state names due to limitations in the diagram renderer):

```mermaid
stateDiagram-v2
  [*] --> initial

  initial --> created
  initial --> deleted
  initial --> error

  created --> deleted
  created --> delete_wait
  created --> error

  delete_wait --> deleted
  delete_wait --> error

  error --> deleted
  error --> error

  deleted --> [*]
```

## Network Interfaces

* `initial`: the first state for a network interface. A UUID has been allocated,
  and a placeholder database entry created.
* `created`: the network interface has data associated with it.
* `deleted`: the network interface has been deleted.
* `error`: the network interface is in an error state.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial

  initial --> created
  initial --> deleted
  initial --> error

  created --> deleted
  created --> error

  error --> deleted
  error --> error

  deleted --> [*]
```

## Nodes

* `initial`: the first state for a node. A UUID has been allocated and a
  placeholder database entry created, but the node has not yet completed its
  first check in. A node is promoted to `created` once its daemons report in.
* `created`: the node has checked in and is available for scheduling.
* `stopping`: the node is gracefully shutting down.
* `stopped`: the node has gracefully shut down.
* `deleted`: the node was manually evacuated and removed. The `node` object is
  the only object type that is never hard deleted. Unlike every other object, a
  `node` can also be returned from `deleted` to `created`: you delete a node to
  force the instances hosted on it to be marked as gone (instances only -- a
  network is not hosted on a node; see [Namespaces](#namespaces)), then, once
  the hardware is repaired, return the node to service with `sf-ctl
  return-node-to-service`. Nothing else makes that transition -- a daemon
  starting on a deleted node leaves it deleted, because the alternative is
  silently handing a decommissioned node back to the scheduler.
* `missing`: the node has not checked in within the NODE_CHECKIN_MAXIMUM deadline.
* `degraded`: one of the node's daemons is self-reporting as not running. A
  degraded node is still a scheduling candidate.
* `error`: a resource the node depends on has failed -- for example its blob or
  instance storage is unreadable, remounted read-only, or a hung NFS mount (see
  [Node resource health](../operator_guide/node_health.md)). An errored node is
  not a scheduling candidate, and its blob replicas stop counting toward
  replication targets. Resource-health errors never clear automatically; an
  operator runs `sf-ctl return-node-to-service` (also spelled
  `clear-node-error`) once the underlying problem is fixed. The `node` object is
  the only object which can return from an `error` state to other states.

Two node states are reached only by an operator's return journey, and nothing
in the code moves a node out of them: `error` and `deleted`
(`Node.OPERATOR_RETURN_STATES`). Everything else a node's own daemons write is
reconciled only from `Node.RECONCILE_FROM_STATES` -- `initial`, `created` and
`missing`, the states in which "a daemon is not running" says something about
a node which is supposed to be in service. That is an allowlist on purpose: a
node state added later defaults to being left alone, rather than to a
transition the table below may not declare, which raises out of every daemon's
start path and crash loops the node (issue 5302). `Node.set_lifecycle_state()`
asks `transition_permitted()` for the same reason, and records nothing rather
than failing a systemd `ExecStop`.

Leaving such a node alone is silent from outside, so `set_daemon_state()` says
it: a daemon reporting itself running on a node in `OPERATOR_RETURN_STATES`
logs, and records an audit event on the node, naming the state it is in and
`sf-ctl return-node-to-service`. Once per daemon start, and on both channels,
because the event is the durable record and the log line is what an operator
restarting the unit reads (issue 5317). A refused transition now also says
what it refused in words rather than handing the exception an unexpanded
format string, so 'Invalid state change from deleted to degraded' is a string
the log stream actually contains.

### In service, and able to serve

The list above is the node's lifecycle. Two further questions are asked of a
node constantly -- may it be scheduled on, and may its copy of a blob be read
-- and neither is answered by reading that list top to bottom.

**Which states count as in service?** `Node.ACTIVE_STATES`: `initial`,
`created` and `degraded`, defined once as `constants.NODE_ACTIVE_STATES`, and
asked through `Node.in_service` by the blob replicator, the fetch path and the
transfer accounting rather than each listing the states it excludes. A few
callers still test `ACTIVE_STATES` directly and have not been converted: the
floating IP reaper, `net_op`, and `sf-ctl`, which reads an API dict and has no
`Node` to ask. `noderesourcehealthtests.py` re-declares the literal set for
the same reason, with a comment pointing back at the constant.
`degraded` is in the set deliberately -- a node with one daemon down still
schedules, and still serves the blobs it holds -- and `initial` is in it
because a node which has a UUID but has not finished checking in is on its way
into service rather than out of it.

**That set is not the inverse of `Node.INACTIVE_STATES`**, which is `deleted`,
`error` and `missing`. `stopping` and `stopped` are in neither set, so code
which subtracts the inactive states admits a node which is shutting down or
has already shut down. Filter positively on the active set; never subtract
the inactive one. This is not a hypothetical: the blob fetch path subtracted
`INACTIVE_STATES` for years, so a blob whose only copy was on a stopped node
spent four transfer attempts on a node which could not answer before
reporting a failure which did not say so.

**Node state and daemon state are different facts with different authors**,
and that is why neither answers the question on its own. A node's lifecycle
state is in large part what the *cluster* concluded about the node: the
cluster daemon writes `missing` when a node misses `NODE_CHECKIN_MAXIMUM`,
and that write happens whether or not the node is in a position to agree. The
`node_daemon_states` rows under `Node.get_daemon_state()` are the opposite:
they are written by the node they describe, by `Daemon.record_start()` and
`record_exit()`, the sentinels, `sf-queues`, `net`, the database daemon and
`sf-ctl`, all of which run node-local and key on `config.NODE_NAME`. No
cluster-side pass rewrites another node's daemon rows. The one exception
proves the rule rather than breaking it: `sf-ctl register-daemon --node-name
<other>` creates another node's first row, for bootstrapping from a node with
direct database access, and it only ever creates that row at
`daemon-stopped`. Nothing anywhere asserts on another node's behalf that a
daemon is *running*, which is the claim the fetch path relies on.

So each half is blind to one failure:

* A node which loses power, panics or is partitioned never retracts its last
  claim about itself. It reads `missing` -- written for it, on its behalf --
  while its daemon rows still say `daemon-running`. **Daemon state alone
  keeps a dead node.**
* A node whose transfers daemon alone has died is reconciled to `degraded` by
  `set_daemon_state()`, and `degraded` is in `ACTIVE_STATES`. It is in
  service, and it cannot serve a transfer. **Node state alone keeps a node
  which cannot answer.**

A question like "may this node serve a copy of this blob?" therefore takes
both tests, which is what `Blob._attempt_transfer()` asks: `Node.in_service`,
and then `get_daemon_state('transfers')`. `initial` passes the first and is
refused by the second, since a node with no daemon row has not said anything
about itself yet -- and in practice a node is out of `initial` before any
daemon starts at all. Registration is what does it: `register_daemon()`
creates each row at `daemon-stopped`, and `set_daemon_state()` reconciles on
that very write, finding `initial` in `RECONCILE_FROM_STATES` and a
non-empty degraded set. A deploy runs `sf-ctl register-daemon` for every
daemon before it starts the first unit, so the window is closed by the time
anything could publish `daemon-running`. `sf-sentinel-first` then reports
itself running and asks for `degraded` through `set_lifecycle_state()`, which
keeps the node there rather than moving it.

Both reads distinguish "absent" from "unreadable", because the two have
opposite safe answers. `get_daemon_state()` returns
`State(value=None, update_time=0)` for a row which is not there, which reads
as not running, and raises `DatabaseUnavailable` for a row which could not be
read. It used to answer both with that same `State`, so a database error read
as not running: the fetch path dropped every location, raised `BlobMissing`
-- which `ensure_local()` does not retry -- and wrote a durable audit event
saying the blob had no sources anywhere. Closing it took both ends of the
wire, because the servicer is itself a direct caller and turned the
accessor's sentinel into an OK reply with `found=False`, which the client maps
back to the same `None` (issue 5419). `get_degraded_daemons()` returns `None` when the rows could
not be read at all, on the direct read and on a gRPC transport failure, so
that a database error cannot make the positive claim that nothing is
degraded. A database error behind the gRPC servicer is still flattened to
an empty reply there and so does make that claim -- the all-rows read has not
had the same treatment -- and that half is recorded with the rest of the
family in the audit in
[`PLAN-grpc-bounded-replies.md`](../plans/PLAN-grpc-bounded-replies.md).

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial

  initial --> created
  initial --> error
  initial --> missing
  initial --> degraded

  created --> deleted
  created --> error
  created --> missing
  created --> stopping
  created --> degraded

  stopping --> stopped
  stopping --> deleted
  stopping --> error
  stopping --> created
  stopping --> degraded

  stopped --> created
  stopped --> deleted
  stopped --> error
  stopped --> degraded

  degraded --> created
  degraded --> deleted
  degraded --> error
  degraded --> missing
  degraded --> stopping

  error --> created
  error --> deleted
  error --> degraded

  missing --> created
  missing --> deleted
  missing --> error
  missing --> degraded

  deleted --> created
```

## Trusted Issuers

A trusted issuer is an external identity provider whose tokens the cluster is
willing to validate. Configuring one is atomic, so there is no error state.

* `initial`: the first state for a trusted issuer. A UUID has been allocated
  and a database entry exists, but the issuer's attributes have not been
  written yet.
* `created`: the issuer is complete, and mapping rules may name it.
* `deleted`: the issuer has been deleted. Tokens from it are refused
  immediately, which is the fastest way to disown a compromised provider.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> initial
  initial --> created
  initial --> deleted
  created --> deleted
  deleted --> [*]
```

## Upload

* `created`: the upload has data associated with it.
* `deleted`: the network interface has been deleted.

The following transitions are possible:

```mermaid
stateDiagram-v2
  [*] --> created
  created --> deleted
  deleted --> [*]
```