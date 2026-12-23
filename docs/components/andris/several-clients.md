# Several clients at once

Andris serves up to `--max-clients` clients at once, three by
default, and the flag accepts no fewer than one. This page is what
changes once a second client arrives: which session makes way for a
new one, what the client that makes way is told, and the parts of
the desktop the clients then have to share -- its size, its
clipboard and its lock keys. A rule that holds for a single client
is in [running.md](/components/andris/running/), which also documents the flags
themselves.

## How many clients, and who makes way

When `--max-clients` clients already hold the desktop, a client that
authenticates evicts the one that has been quiet longest, meaning
longest since andris last received any message on any of its
channels, a `PONG` included. Linking a channel counts as well, so a
client still opening its channels is never the quiet one. Two
sessions quiet equally long resolve to the one that began first: of
two clients andris has heard from equally recently, the newer keeps
its slot. With a limit of 1 each new client replaces the one before
it.

## What the evicted client is told

The evicted client is told why on its main channel: first a `NOTIFY`
(severity warn, visibility high) whose text gives the IP address
that took the session over, then `DISCONNECTING` with reason
`SPICE_LINK_ERR_OK`. spice-server never sends `DISCONNECTING`, so a
client can read it as "andris ended this session on purpose; do not
reconnect by yourself". Otherwise an auto-reconnecting client takes
the desktop straight back from the client that has just taken it,
and the two fight over it.

From the moment of the eviction, the old client's input no longer
reaches the desktop. Its other channels close as soon as the two
messages are written, so the client hears why before it sees any
channel go. Its main channel closes once the client closes it, or 2
seconds after the replacement if it does not. A session that ends
for any other reason, such as andris shutting down, closes without
either message, so a client still reconnects after a restart.

The log line for a replacement gives both clients' addresses and
ports, and the old session's `session ends` line says which address
replaced it.

## A client that goes quiet

A session that goes quiet gets no farewell either. Andris ends a
session it has heard nothing from for `--client-timeout` seconds,
measured as above so that a `PONG` counts: 90 seconds by default,
which is three ping intervals, and `0` disables the deadline. With
no deadline only the connection itself can free the slot: a client
that goes without closing it, on a host that still acknowledges
andris's pings, holds its slot until andris restarts.
Nothing shorter than two ping intervals is accepted, because a
client is only asked anything once an interval: at one, the deadline
would fall as the next `PING` was written and no answer to it could
arrive in time, so every idle session would end however healthy it
was. The client is sent nothing and its socket simply closes,
because the farewell exists to stop a client reconnecting, and one
that went quiet because its machine slept must be free to reconnect
when it wakes. The session's slot is free as soon as it ends, and
its `session ends` line says how long it had been quiet. The
deadline counts messages received, so it does not reclaim a
connection that keeps answering pings with nobody behind it; ryll
currently opens two connections per reconnect attempt, and a leaked
one may answer pings and keep its slot
([ryll#810](https://github.com/shakenfist/ryll/issues/810)).

## Input

Input from several clients interleaves in the desktop's queue in the
order it arrives, as it already does between RDP and SPICE (see
[xrdp.md](/components/andris/xrdp/)). There is nothing in andris to arbitrate it:
every inputs channel injects into the one desktop.

The keys and buttons a client holds down are its own, and are
released when its inputs channel ends, however it ends. A client
that has been evicted has them released at the moment of the
eviction rather than when its channel closes, so it cannot lift a
key the new client has since pressed.

## The desktop's size is fixed

While more than one client holds the desktop its size is fixed (with
one exception, below), so that two windows of different sizes do not
fight over it. A client that asks for a different size is refused
with the error reply any refused resize gets, and is told why on its
main channel with a notification. Only that client is told, not the
other one, and it is told once per spell of being refused rather than
once per request: the next resize that is applied ends the spell, so
a refusal after that is notified again. A client that asks for the
size the desktop already has is not refused, however many clients are
connected, which is what a client re-sending its configuration on a
window event is doing. Nor is one refused when andris cannot read the
desktop's current size, as can happen while the desktop is itself
being resized: it cannot tell whether the size would change, so the
resize goes through, and the log says so at debug level. When the
other client leaves, the desktop keeps the size it had until the
remaining client asks again, which it does on its next window event
or when it reconnects. A refused resize counts against the resize
allowance (see [running.md](/components/andris/running/#what-a-client-gets)), so a
client that keeps asking runs into the same limit as one whose
resizes are being applied.

A resize is refused for a second reason as well, and the two are
easy to confuse: an X server that will not let a client change the
screen size at all refuses every resize, however many clients are
connected. That is what xorgxrdp does (see
[xrdp.md](/components/andris/xrdp/#resizing)), and what andris does on a server
without RandR. So if a client's resizes are refused while it holds
the desktop by itself, sharing is not the cause.

## The clipboard

With more than one client connected, four rules apply. The desktop's
text is offered to every client. A client's text goes to the
desktop, and the last client to set it wins. A client's text is also
offered to every *other* client, so a copy on one machine pastes on
another; andris hands it to them itself, because the desktop cannot
report back text andris put there. And text does not come back to
the client that sent it. Text identical to what last crossed is not
sent again, in any of those directions, which is what breaks the loop
a shared clipboard would otherwise make.

Three limits are worth knowing. A client that connects after another
has copied is not offered that text. It is on the desktop's
clipboard, so pasting on the desktop still works, and the next copy
anywhere reaches it.

Text that has crossed from one client to the others is also never
retracted from them: a desktop clipboard clear or another program
taking `CLIPBOARD` does not withdraw it, because andris put that text
on the desktop itself and is not told when it is taken. It stays
until some other text is offered in its place, which the next copy
anywhere does. Copy something harmless after a password if that
matters. ("When an offer is withdrawn" in
[running.md](/components/andris/running/#what-a-client-gets) covers the single-client
case.)

And the comparison that breaks the loop is against the *last* text
that crossed, one text per client, not against every text that has
crossed. With three or more clients and copies interleaved with the
desktop's, a slow echo can arrive after newer text has crossed, no
longer be recognised, and cross again -- so a text can come round
once more rather than never. It is a flap and not an endless loop:
it needs an echo that outlived a newer copy, and each pass needs
another. Keeping one text per client is deliberate -- the
alternative is holding a record of every text that has crossed for
the life of the session, which is the opposite of what the rest of
andris's clipboard handling is for (see
[running.md](/components/andris/running/#what-a-client-gets)).

## Lock keys

The desktop has one set of lock keys and every client sets them for
everybody. `KEY_MODIFIERS` names the locks a client wants on; andris
reads the desktop's live state and presses and releases each lock
key whose state differs, as spice-server does. There is no
per-session lock state to merge, so the last client to send
`KEY_MODIFIERS` replaces what the client before it asked for rather
than adding to it: a client that asks for Caps Lock alone turns off
the Num Lock another client had set. A lock whose own key the
sending client is holding down at that moment is left as it is,
which is per client and also spice-server's behaviour.

A client is told the desktop's lock state once, in the `INPUTS_INIT`
it gets when its inputs channel opens, so a client that connects
second is told the first one's locks. Nothing tells it afterwards
that another client has changed them.

How often a client sends `KEY_MODIFIERS` is the client's own choice,
and it decides whether the clients hand the locks over or take them
from each other. Andris never sends a lock state back to a client,
and a state that matches the desktop injects nothing, so a client
that synchronises once and says nothing more keeps the locks until
another client speaks. Ryll, at the revision andris pins, sends its
host keyboard's locks when it connects and again whenever its window
takes the focus, since the host's locks can move while another application has the keyboard. So
with two ryll windows on one desktop the locks follow the window
focused last, and moving between the windows hands them over. That
is a hand-off the operator causes and not a fight -- nothing repeats
on its own -- but a client that re-sent its locks on a timer would
keep taking them back for as long as both were connected.
