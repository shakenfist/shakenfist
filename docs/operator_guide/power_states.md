Instance power states
=====================

Shaken Fist version 0.2.1 introduced power states for instances. Before this, you could power on or off an instance, or pause it, but you couldn't tell what power state the instance was actually in. That was pretty confusing and was therefore treated as a bug.

The following power states are implemented:

* **on**: the instance is running
* **off**: the instance is not running
* **paused**: the instance is paused, either by an operator request or by the hypervisor because a disk I/O error occurred (see below)
* **crashed**: the hypervisor reports the domain as crashed while it is still active. Shaken Fist's domain configuration prevents this in practice (see below), so it is not seen.

There are additionally a set of "transition states" which are used to indicate that you have requested a change of state that might not yet have completed. These are:

* transition-to-on
* transition-to-off
* transition-to-paused

We're hoping to not have to implement a transition-to-crashed state, but you never know.

Detecting power changes made outside the API
---------------------------------------------

Not every power off goes through the API: a guest can power itself off from inside, or the qemu process backing it can die on its own. Shaken Fist's cleaner notices either of these within one or two of its passes, each about a minute apart (passes are deferred while the cluster is not stable). When it does, it records the instance's power state as `off`, sets the agent state to "not ready (instance powered off)", and adds a "detected poweroff" audit event, whose `extra` carries `reason` (libvirt's shutoff reason for the domain) and `previous_power_state` (the power state recorded just before).

The instance's own state does not change -- it is still `created`. A power on through the API recovers it normally.

The exception is a domain libvirt shut off because it *failed to start* (shutoff reason `failed`): that guest never ran, so it did not power off. Where the instance is in state `created` and recorded as `on` -- which is exactly what the `sf-queues` restore described below starts -- the cleaner leaves its recorded power state and autostart flag exactly as they are, logs a warning each pass, and adds no event. Any other inactive domain is recorded `off` however it came to be inactive, because nothing is going to start it.

That exception makes the restore the only thing which can record such an instance, so every way the restore can end records one: a power on which works records `on`, a power on which fails records what the domain really is, and a restore which refuses to try because the instance's backing files are missing (see "Autostart and a hypervisor reboot" below) records `off` itself. Before it did, an instance whose backing blob had been deleted sat shut off in libvirt while the API served power state `on`, agent state `ready` and no error message indefinitely, so the tooling written to find instances which did not survive a hypervisor reboot reported the reboot clean ([issue 5351](https://github.com/shakenfist/shakenfist/issues/5351)).

The reason strings, and what each means:

* **unknown**: libvirt could not determine why the domain stopped
* **shutdown**: the guest shut itself down, for example a guest-initiated poweroff
* **destroyed**: the domain was destroyed, for example by the power off API. The cleaner does not normally emit a "detected poweroff" event for this case, because the API already recorded the instance as `off`
* **crashed**: the qemu process died unexpectedly, for example killed by the OOM killer or by a signal. See below: this is reported as power state `off`, not as the `crashed` power state
* **migrated**: the domain stopped here because it migrated elsewhere
* **saved**: the domain was saved (suspended to disk)
* **failed**: the domain failed to start, so the guest never ran. This is the one reason which is not always recorded as a power off -- see "Autostart and a hypervisor reboot" below
* **from snapshot**: the domain was started from a snapshot that left it shut off
* **daemon**: libvirtd shut the domain down

Crashed is not seen in practice
--------------------------------

The `crashed` power state above is written only for a domain libvirt reports as crashed while it is still running, and Shaken Fist's domain configuration prevents that: `on_crash` is `restart` in the domain template, and there is no panic device configured. So in practice this power state is not seen.

A qemu process which dies is instead recorded as power state `off`, with reason `crashed` (see above). It is not terminal: a power on through the API recovers it.

Instance files missing
-----------------------

If an instance's files are missing from its hypervisor while its domain is powered off, the cleaner moves it to an error state once, with error message "instance files missing".

Disk I/O errors
---------------

Instance disks are configured with a "stop" error policy: when the storage backing a disk fails (for example a dying NVMe device or an unreachable NFS mount), qemu pauses the instance instead of passing I/O errors through to the guest. Shaken Fist notices the pause reason and marks the instance as errored, recording per-disk error detail in the instance's error message and event log.

Note that this is deliberately permanent -- even a transient storage error pauses the guest and errors the instance, because an instance which has taken disk errors is not trustworthy. The errored instance is terminal (it cannot return to the created state), but it can still be snapshotted to salvage data. The paused domain is left in place as forensic state until the operator deletes the instance.

Autostart and a hypervisor reboot
----------------------------------

Two things bring an instance back when a hypervisor reboots: libvirt's own autostart flag on each domain, and `sf-queues` starting the instances the database says this node was running. Power on sets the flag. Power off clears it, whether the power off came through the API or was found by the cleaner (see "Detecting power changes made outside the API" above): an instance the database records as `off` has its autostart flag cleared either way. If a power off fails to stop the domain, its autostart flag is left set. The cleaner also clears the flag on an inactive domain it finds already recorded as `off` with the flag still set, which is how a domain that was powered off before this behaviour existed, or whose own clear on power off failed, gets fixed. That clear is logged as an "autostart cleared" audit event, with `extra={'reason': 'instance is powered off'}`, once per domain.

If the libvirt call to clear autostart on power off itself fails, the power off still completes and the instance is still recorded as `off`; the failure is instead recorded as an "instance autostart configuration error" audit event, and the cleaner's own check retries the clear on a later pass.

This reconciliation only runs one way: the cleaner clears a stale flag on a powered off domain, but it never sets the flag on a running domain which lacks it. The result is that after a hypervisor reboots, none of the instances the database last recorded as off come back, and every instance which was powered on through Shaken Fist and not powered off since does -- by autostart if its domain needs nothing Shaken Fist builds, and otherwise by the `sf-queues` restore described below.

This depends on the distribution's own `libvirt-guests` service, which Shaken Fist does not configure. On Debian 13 and Ubuntu 24.04 it is enabled by default, with `ON_BOOT=ignore` and `ON_SHUTDOWN=shutdown`; Ubuntu additionally sets `PARALLEL_SHUTDOWN=10` and `SHUTDOWN_TIMEOUT=120`. With these defaults `libvirt-guests` asks every running guest to shut down cleanly when the host shuts down, and starts nothing itself at boot -- the autostart flag and the `sf-queues` restore below decide what comes back. An operator who changes `ON_BOOT` to `start` would have `libvirt-guests` restart the guests that were running at shutdown itself, which the autostart flag already does. An operator who changes `ON_SHUTDOWN` to `suspend` would have guests saved to a managed save image at shutdown instead of shut down, which Shaken Fist does not currently handle.

Every Shaken Fist daemon's systemd unit also orders itself after `libvirt-guests.service`. systemd stops units in the reverse of their start order, so this guarantees that every Shaken Fist daemon, including the cleaner, has stopped before `libvirt-guests` shuts guests down at host shutdown. Without that ordering, the cleaner could see guests going down for the reboot, record each as a detected power off, and clear its autostart flag in response -- turning a reboot into every instance on that hypervisor coming back powered off.

The autostart flag on its own is not enough, because libvirtd starts its autostart domains while libvirtd itself starts -- which is seconds before `sf-queues` recreates the node's `br-vxlan-*` bridges. A domain on a Shaken Fist network therefore fails to autostart, with "Cannot get interface MTU on 'br-vxlan-...': No such device" in the journal. libvirt cannot see a dependency Shaken Fist creates, so Shaken Fist owns the ordering: once `sf-queues` has restored this node's networks, it powers on every instance in state `created` whose recorded power state is `on` and whose domain is not running. Autostart is the first attempt; this is the one that works for an instance on a virtual network.

Each of those power ons holds the instance lock and re-reads the recorded power state inside it, so an instance powered off through the API while the networks were being restored stays off. A domain which is already running is left alone, so a restart of `sf-queues`, or of `libvirtd`, still starts nothing: both leave running domains running. An instance which cannot be started logs a warning and records an "instance restore failed" audit event carrying the hypervisor's error; it is not retried, deleted or errored, and `power_on()` has already recorded what its domain really is. An instance which is started records an "instance restored" audit event after the usual "poweron" one.

An instance whose disk backing files are not on this node is not started at all, because that failure is permanent where the bridge ordering above is transient. It records an "instance cannot start until its backing blobs are restored" audit event, naming the blobs and paths which are missing and which of them are in the blob store but missing only their image cache transcode, and it is recorded as power state `off` with agent state "not ready (instance powered off)" -- an instance nothing is going to start is not running, and saying otherwise is a durable lie no later pass corrects. It is deliberately not errored: every instance error state is terminal, so erroring it would make an instance whose blob comes back unrecoverable. The cleaner clears its autostart flag on a later pass, as it does for any domain recorded `off` with the flag set, so an operator who restores the blob powers the instance on through the API rather than waiting for another reboot.

This is also why the cleaner does not treat shutoff reason `failed` as a power off for an instance it can see the restore will start. If it did, the failed autostart above would have it record every instance on the node as `off` and clear every autostart flag about a minute after the reboot -- which is exactly what happened before [issue 4625](https://github.com/shakenfist/shakenfist/issues/4625) was fixed, with nothing above INFO to say so. The restore is normally finished well before the cleaner's first pass; the cleaner's restraint is what makes the ordering safe when the network restore is slow, or when `sf-queues` is not running at all.

Failed power on and power off
------------------------------

A power on retries starting the domain several times, and a power off's own `destroy()` call can itself fail. When every power on attempt fails, or a power off's `destroy()` fails while the domain is still running, the API answers an error rather than its usual success response -- see [what each power operation answers](/developer_guide/api_reference/instances/#what-each-power-operation-answers) for the status codes. Either way, the instance's recorded power state is updated to match what the domain actually is at that point, not the state that was requested: a failed power on does not leave an earlier `on` behind, and a failed power off does not record `off` while the domain is still running. A failed power on which records `off` or `paused` also writes the agent state that power state demands, because the guest never ran: nothing the agent said before can still be true, and nothing else would correct it -- there is no guest for the sidechannel monitor to talk to, and the cleaner finds the power state already recorded and does no more.

The API's error response does not include the hypervisor's error, which can name disk, nvram or qemu paths on the hypervisor; it points at the instance's events instead. These failures add audit events: `power on failed` and `power off failed`, each carrying the error as `error`; and, for a power off specifically, a `poweroff failed` event on the instance with the error as `message`. If even reading the domain's own state back fails, no power state is written at all, and the instance instead records `failed to determine instance power state after failed power on` or `... after failed power off` (in place of `poweroff failed`) -- the cleaner settles the instance's recorded state on a later pass.

Pausing or unpausing a powered off instance is refused (409), the same as rebooting one. Pause and unpause are otherwise idempotent: pausing an already paused instance, or unpausing an already running one, succeeds without calling libvirt again.
