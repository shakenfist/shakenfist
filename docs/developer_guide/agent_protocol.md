# Agent protocol v2

v2 of the Shaken Fist agent protocol is serialized protobufs sent down
virtio-vsock channels to the in-guest agent. This page documents the expected
flow of messages between the hypervisor and this in-guest agent.

There is some attempt to enforce these particular flows via unit testing in the
agent code base at `shakenfist_agent.tests.daemom.DaemonAgentV2TestCase`, but
the reality is there might be drift over time.

## Initial connection to the agent

The sidechannel daemon process on the hypervisor wants to maintain an open
connection to each instance with an in-guest agent for the lifetime of that
instance. This is implemented in
`shakenfist.daemons.sidechannel.main.SideChannelMonitorJob`. No AgentOperations
use this initial connection, it is entirely occupied with health checking the
instance.

When the hypervisor connects to the agent for the first time, it will send a
`HypervisorWelcome` message. This message contains the version of the
hypervisor, and the agent replies with an `AgentWelcome` message containing the
version of the agent and the boot time of the instance in return.

This initial connection is then held open for the life of the hypervisor's
sidechannel process, with `PingRequest` messages being sent to periodically.
These are responded to by `PingReply` messages, and indicate that the
connection is still alive.

The hypervisor also initially wants to determine the state of the instance. It
does this by issuing `IsSystemRunningRequest` messages until the agent
indicates via a `IsSystemRunningReply` that instance startup has hit a stable
state. When the hypervisor receives a response to a `IsSystemRunningRequest`
that indicates a change of state for the instance, it will attempt to gather
facts about the instance by sending a `GatherFactsRequest` which should receive
a `GatherFactsResponse`.

When then sidechannel daemon process is instructed to terminate by systemd, it
will silently terminate the connection to the in-guest agent and sends no
further packets.

### Recording what the agent said

What the monitor learns about the agent is recorded in the instance's
`agent_state` attribute, which the power methods in `instance.py` and the
cleaner write too, with no lock between them. The monitor therefore writes
through `Instance.record_observed_agent_state()` rather than assigning
`agent_state` directly: nothing the agent said is still true of a guest whose
vCPUs are frozen, so a reading which disagrees with the recorded `power_state`
is replaced by the value that power state demands. Without that, an
`IsSystemRunningReply` in flight as a guest froze could land after `pause()` or
`power_off()`, leaving `agent_state` reading ready on a paused or powered off
instance until the next unpause or power on — and a ready `agent_state` is what
the agent operation endpoints gate on
([issue 4485](https://github.com/shakenfist/shakenfist/issues/4485)).

Two rules follow for anyone adding a writer:

- **A writer of a "not running" power state writes `power_state` before
  `agent_state`.** That order is what lets the monitor's write be reconciled
  without a lock: it re-reads `power_state` after writing, so either it sees
  the new power state and corrects itself, or the power method's own
  `agent_state` write is still to come and wins. It must write both: a guest
  which is not running has no monitor connection to correct a stale reading,
  and the cleaner's reconciliation does nothing once the power state it would
  have written is already recorded, so a writer which skips `agent_state`
  leaves `ready` in place for good — which is how an instance that could not
  start was served as power state `off`, agent state `ready`
  ([issue 5351](https://github.com/shakenfist/shakenfist/issues/5351)). The
  value each power state demands is `instance.AGENT_STATE_WHEN_NOT_RUNNING`,
  which has no entry for `crashed`, so that power state leaves `agent_state`
  alone.
- **The monitor does not cache a reading which was refused.** `power_state` is
  a cache as well, and can be stale in the other direction — a guest resumed
  with `virsh` is running while `power_state` still says paused — so the
  monitor asks the agent again, and records the truth once the cleaner has
  caught up.

## AgentOperation execution

AgentOperations are executed with a separate connection to the in-guest agent.
For any instance which has a healthy initial connection and no AgentOperations
already executing, the sidechannel daemon checks if there are any queued
AgentOperations for the instance. If there are, the first one is dequeued and
send to the in-guest agent for processing.  This is implemented in
`shakenfist.daemons.sidechannel.main.SideChannelExecutorJob`. Given that Shaken
Fist guarantees that only one AgentOperation will be executing on an instance
at a given time (AgentOperations for a single instance are a strict linear FIFO
queue), there will only ever be one `SideChannelExecutorJob` thread for a given
instance at any one time.

Similar to the initial connection, the sidechannel daemon sends a
`HypervisorWelcome` message on connection. The agent replies with an
`AgentWelcome` message as before. If the channel between the sidechannel daemon
and the in-guest agent has been idle for more than two seconds, then a
`PingRequest` is send and a `PingReply` received. This can happen if a
particular AgentOperation takes a while to execute, for example a slow command.

### Command execution

Commands are executed using `ExecuteRequest`, which receives a single
`ExecuteReply`. For large stdout and stderr responses, they are converted to
blobs before a result is recorded in the database. Smaller responses are stored
inline in the database.

### Upload a file to an instance

File uploads into an instance are implemented with the `PutBlob` message. This
message includes the destination filename, optionally the required file mode,
and so forth. It also includes the first `FileChunk` message. A series of other
`FileChunk` messages are then send to the in-guest agent, until the entire file
has been sent. A final `FileChunk` with no data is then sent to indicate the end
of the transfer.

The sidechannel daemon will send a batch of `FileChunk` messages initial, and
then send single messages as outstanding messages are acknowledged by the
in-guest agent. At the time of writing, not more than five `FileChunk` messages
should be in flight at any one time.

### chmod

Changes of file mode which are not embedded in a file upload are implemented
using the `ChmodRequest` message, which receives a `ChmodReply` message.

### Adding a command

The hypervisor side of each command is a handler class on the executor, and
each one declares whether the command can report progress and whether it may
be retried. Two things about that shape surprise people.

The handler owns dispatch and those capabilities, and deliberately does not
own reply handling. Replies are dispatched on the protobuf field they carry
rather than on a command name, and the two do not map one to one:
`file_chunk_reply` acknowledges a put-blob chunk while `file_chunk` carries a
get-file payload, and the same reply handler serves whichever command is in
flight. So a new command declares its capabilities on its handler and
observes progress inside whichever reply handler its replies arrive in.

`last_data` is not a progress signal, however much its name reads like one.
It is refreshed by any traffic on the socket, and the hypervisor sends a ping
whenever the channel has been idle for two seconds, so it never ages past
about two seconds whatever the guest is doing. A progress window measured
against it is dead code. Progress has to be observed where a reply that
represents forward movement is handled, which is why the progress hooks sit
in the reply handlers rather than in the socket loop. The hooks also sit
*below* each handler's in-flight guard, so a reply for a transfer which is
not in flight does not count as progress for the one which is.

A third point is about when the window starts rather than what moves it. It
is armed immediately after the commands are sent, not before the handler's
dispatch method runs, because dispatch can do arbitrarily slow hypervisor
side work first -- a put-blob whose blob is not local calls
`Blob.ensure_local()`, which may fetch gigabytes from another node. A window
started before that reports "no progress from the agent" for a delay the
agent never saw.

## Handling agent errors

For either type of connection between Shaken Fist and the in-guest agent, if
the agent experiences an error while processing a command message it will
return a `CommandError` message.
## Abandoning a connection, and what the agent does

The hypervisor abandons an executor's connection whenever the executor
exits: a deadline fires, a transfer stalls, an exception escapes, or the
reaper aborts a wedged thread. The connection is scoped to the executor job,
so the exit closes the hypervisor side on its own. Nothing in the protocol
tells the agent that this happened, and no cancellation message exists.
Recovery is by reconnection instead, and that works at the transport level
today, which is what makes abandon-and-retry safe without any protocol
change:

* The agent accepts **concurrent connections**, spawning a worker thread per
  `accept()`. A retried dispatch therefore connects and is welcomed even
  while a previous worker is still wedged; a stuck worker does not block the
  listener.
* A worker blocked in `recv()` sees EOF on the close and exits cleanly. A
  worker mid-transfer hits `BrokenPipeError` on its next send, catches it,
  abandons the command, and then exits on EOF.
* The one worker which does not recover is one wedged in something that
  neither sends nor receives: an `execute` child, since the agent waits on
  it with no timeout and no cancellation on connection close, or a file read
  hung in the guest kernel. That thread stays wedged and any in-guest side
  effects continue. Because workers are per-connection daemon threads this
  costs the guest a thread rather than blocking the operation path.

Two consequences follow for anyone changing the hypervisor side. A retried
attempt may run concurrently with a zombie prior attempt inside the guest,
which is harmless for concurrent reads of one file and is why an `execute`
is never retried -- re-running it could land the side effects of both
attempts. And a guest which stops making progress cannot be distinguished
from one which has died, from the hypervisor's side of a connection the
agent is still holding open and answering pings on.
