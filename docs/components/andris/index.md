# Andris Documentation

## What is Andris?

Andris is a SPICE server, written in Rust, that exports an
existing X11 desktop -- such as the Xorg session behind an xrdp
connection -- so that it can be reached from the
[ryll](https://github.com/shakenfist/ryll) SPICE client, directly
or through the [kerbside](https://github.com/shakenfist/kerbside)
SPICE proxy.

Andris serves the main, display, inputs, cursor and playback
channels to several clients at once, and shares text clipboards
and resizes the desktop through the main channel. Areas of the desktop
that play video go to clients that support it as H.264 streams, and
the desktop's sound goes over the playback channel. This documentation covers how to run
andris, how to build and test it, and the plans that describe what it
is meant to become.

## Documentation Index

- [Running andris](/components/andris/running/) - Building, options, the ticket file,
  TLS, video streams, audio, metrics, connecting with ryll and fronting
  andris with kerbside
- [Running andris alongside xrdp](/components/andris/xrdp/) - The systemd user unit, what
  happens when the session ends, how RDP and SPICE input,
  clipboard and resizing interact, and how to give both clients sound
- [Several clients at once](/components/andris/several-clients/) - What changes once
  more than one client holds the desktop: up to `--max-clients` clients
  at once, three by default, which session makes way for a new one and
  what it is told, the fixed desktop size, the shared clipboard and the
  lock keys
- [Running andris on a desktop of its own](/components/andris/own-session/) - Starting an
  X server and a desktop session for andris to export, as systemd user
  units, and how that desktop differs from the xrdp session
- [Performance](/components/andris/performance/) - What a SPICE client costs andris, measured: the
  CPU, memory and bandwidth of one, two and three clients, how that
  tracks how much of the desktop changes, and choosing `--max-clients`
- [Development](/components/andris/development/) - Building, testing, mutation
  testing, pre-commit, CI, the merge queue and fork pull requests
- [Releasing andris](/components/andris/releasing/) - Publishing the wheels to PyPI:
  the one-time setup, the two-stage release, and what it produces
- [Reading andris](/components/andris/reading-guide/) - An order to read the code in,
  from the binary through the server, its channels and the platform
  backends, with what to look at in each file
- [Flow-control baseline](/components/andris/performance/flow-control-baseline/) - Running
  the shaped-link rig against andris: how to build its inputs, the exact
  invocations, how to read the results, and what each run recorded
- [Serving a Wayland desktop](/components/andris/wayland/) - What the portal, PipeWire
  and libei actually deliver, read from Mutter's source and then
  measured against a headless GNOME session: how coarse and how sound
  the damage is for each session source, what a restore token survives,
  and where input, the cursor and the clipboard stop
- [Plans index](/components/andris/plans/index/) - Every planning document, with its
  intent and status
- [X11 desktop over SPICE](/components/andris/plans/PLAN-x11-desktop/) - The master
  plan: why andris exists, its design commitments, and the order in
  which it will be built

## Project Files

- [README](https://github.com/shakenfist/andris/blob/develop/README.md) - What andris is and its current status
- [ARCHITECTURE](https://github.com/shakenfist/andris/blob/develop/ARCHITECTURE.md) - Andris's components, data flow and relationship to ryll and kerbside
- [AGENTS](https://github.com/shakenfist/andris/blob/develop/AGENTS.md) - Guide for AI coding assistants
