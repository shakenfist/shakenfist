# Floating IP reconciliation: audit it, and find out why a batch loses all but the first

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly. Read the network
maintainer's reconciliation pass
(`shakenfist/daemons/network/maintain.py`, particularly the drift
classification around `network_okay` / `mesh_okay` / `missing_routes`
and the network-node recreate branch that enqueues
`network_add_floating_ip`), the auditors it calls
(`Network.is_okay`, `is_created`, `is_nat_okay`, `is_mesh_okay` in
`shakenfist/network/network.py`, and `missing_routed_address_routes`),
the dispatch path (`shakenfist/operations/net_op.py`
`_network_add_floating_ip` and `shakenfist/operations/net_iface_op.py`
`_interface_float`), the apply layer
(`BridgedVXLanNetwork._apply_add_floating_ip` in
`shakenfist/network/bridged_vxlan_network.py`), and the privileged
implementation (`shakenfist/daemons/privexec/main.py`
`_add_floating_ip` with the helpers it uses from
`shakenfist/daemons/privexec/util.py`: `create_interface`,
`check_for_interface`, `get_interface_addresses`,
`add_address_to_interface`). Ground your answers in what the code
actually does today rather than guessing.

Where a question touches on external concepts (Linux network
namespaces, veth pair semantics and what happens to a pair when one
end's namespace is destroyed, `IFNAMSIZ`, iptables DNAT in a
namespace, gratuitous ARP), research as needed to give a confident
answer. Flag any uncertainty explicitly rather than guessing -- this
plan exists partly because its motivating issue's own hypothesis was
confidently wrong.

Consult `ARCHITECTURE.md` for the system architecture overview and
`AGENTS.md` for project conventions. `docs/plans/PLAN-network-carrier-model.md`
is the plan that eventually removes the network-node singleton this
defect lives inside; this plan must not pre-empt its design decisions.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

[#5346](https://github.com/shakenfist/shakenfist/issues/5346) reports
that after a network-node restart every `network_add_floating_ip`
operation logs success while only the first floating IP of each
network is actually installed into the network namespace. The report
is accurate about what was observed. It is wrong about why, and its
timestamps are wrong, both in ways that would cost a reader time.

### What the eventlog shows

The authoritative record is the object eventlog, not syslog: the
`add floating IP` lines the issue quotes are `add_event_multi` audit
events, and privexec logs nothing per add. Read back on 2026-12-19
for `static-runners` (`c15aef30-f03d-4844-a5e1-7cac549da3de`), the
batch is:

| Time (AEDT) | Event |
|---|---|
| 06:30:22 | `net_op` created with `network_apply_create_network_node` |
| 06:30:22 | eight `net_op`s created with `network_add_floating_ip` |
| 06:30:22 | `creating network on network node` |
| 06:30:23 | `creating network on network node` (again) |
| 06:30:23 | `add floating IP` 192.168.10.77 |
| 06:30:26 | `add floating IP` 192.168.10.85 |
| 06:30:28 | `add floating IP` 192.168.10.239 |
| 06:30:30 | `add floating IP` 192.168.10.30 |
| 06:30:32 | `add floating IP` 192.168.10.124 |
| 06:30:35 | `add floating IP` 192.168.10.175 |
| 06:30:37 | `add floating IP` 192.168.10.209 |
| 06:30:39 | `add floating IP` 192.168.10.197 |

Three things to carry forward. The addresses match the issue's list
exactly, so this is the same batch, but it ran at **06:30**, not the
06:38 the issue gives -- a reader grepping for 06:38 finds nothing.
`creating network on network node` appears **twice**, and the
survivor's add lands in the same second as the second one. And the
adds are **2 to 3 seconds apart**, which is privexec doing real work
per add, not a tight loop.

### Why there is no live state left to look at

The issue asked for the 2026-12-19 state to be left in place. It is
gone, and not because anyone repaired it:

- At **07:00:50-07:02:26** all eight floating IPs were *removed*, and
  at **07:04:34-07:06:05** eight different ones were added (.76, .34,
  .205, .173, .253, .26, .35, .192). CI recycled its static runners
  about twenty minutes after the issue was filed. The addresses the
  issue names are no longer allocated, so probing them proves nothing.
- The other affected network, `71ce7afc-ff1c-4a7c-97a8-7db789782103`,
  **no longer exists** -- the k3s cluster that could not reach its own
  API server was torn down and rebuilt.
- An ansible deploy restarted `sf-net` and `sf-privexec` on sf-2 at
  **13:17-13:19**, and `sf-net` had already restarted at 08:06.

All eight of the *current* `static-runners` floating IPs answer ICMP
from outside the cluster as of 13:40. The cluster is healthy; it was
the post-reboot batch that failed, and those eight floats were each
added singly on the instance-create path 10 to 16 seconds apart, which
is the path that works.

So the forensic window has closed. Anything further has to come from a
deliberate reproduction, which is why phase 1 below is a reproduction
and not an investigation.

### What the deploy at 13:19 proves on its own

That deploy recreated `static-runners` on all six nodes -- six
`network_apply_create_hypervisor` operations, six batches of
`network_ensure_mesh` -- and enqueued **not one**
`network_add_floating_ip`. That is not a bug in the deploy. It is the
design, and it is the second half of this issue.

## Mission and problem statement

Two defects, one of which is the reason the other is expensive.

**The missing auditor.** `Network.is_okay()` audits four things: the
network is created (`is_created`, which checks `vx_bridge` is up),
dnsmasq is running, dnsmasq is answering DHCP, and the namespace NAT
hairpin rule is present (`is_nat_okay`). `is_mesh_okay()` audits the
VXLAN flood FDB. The maintainer separately audits routes for *routed*
addresses via `missing_routed_address_routes`. Per-interface floating
IPs are audited by **nothing**. The consequences:

- Floating IPs are installed only by `net_iface_op._interface_float`
  (on demand) and by the maintainer's network-node *recreate* branch.
  Once `is_okay()` returns True -- which it does as soon as the bridge
  and dnsmasq are back -- the recreate branch never runs again, so a
  float missed in that one batch is missing **permanently**, not until
  the next pass. The 13:19 deploy is the proof.
- The issue's "a monitoring check cannot ask Shaken Fist whether its
  floats are up" is exactly right, and it is right because there is no
  code that could answer. Nothing disagrees with itself because
  nothing looks.

Fixing this makes the defect visible and self-healing, and it is a
fourth drift class alongside mesh and routed addresses -- the same
shape, in the same loop, landing once. It is worth doing **whether or
not** the first-of-batch mechanism is ever explained.

**The first-of-batch loss.** Seven of eight adds reported success and
installed nothing, with no error anywhere. The mechanism is not known.
It is a silent-success bug in a privileged path, so it is worth
understanding rather than only papering over with an auditor that
repairs it on the next pass.

### What has been ruled out

Recorded because each of these is a plausible-sounding dead end, and
one of them is the issue's own stated hypothesis:

- **The sentinel UUID is not a clue.** The issue notes that every
  `add floating IP` event is recorded against
  `f10a7f10-a7f1-4a7f-a10a-7f10a7f10a7f` and suggests the worker may
  resolve the network from it. It does not. That is
  `constants.FLOATING_NETWORK_UUID`, and `net_op._network_add_floating_ip`
  passes it deliberately as the *second* target of a multi-target
  audit event, alongside the real network, so float adds correlate on
  the floating network as well as on their own. Nothing resolves a
  network from it. There is no shared or cached network object.
- **Coalescing did not fold the batch.** `network_add_floating_ip` is
  explicitly excluded from `COALESCIBLE_TASKS` (`shakenfist/schema/
  operations/net_op.py`), and both the enqueue-side dedup and
  `BaseClusterOperation.execute`'s fold match on task name as well as
  on `(network_uuid, node_uuid)`. Eight adds cannot collapse into one.
  The eventlog agrees: eight distinct ops were created and eight
  distinct adds ran, each carrying its own address.
- **The dispatch path carried the right values.** Each event's `extra`
  holds that op's own `floating` and `inner` address, read from the
  op's static values. The handler was not called eight times with the
  first op's parameters.
- **It is not a privexec hard failure.** Every failure path in
  `_add_floating_ip` returns a non-OK reply, which
  `util_concurrency.add_floating_ip` turns into `AddFloatingIPFailed`,
  which the worker records as an ErrorReport. Seven of those would
  have produced seven errors; the issue counted one ERROR across all
  three daemons since boot. privexec returned OK.

That leaves: privexec returned OK without the interface existing, or
the interfaces were created and then destroyed. Phase 1 decides which.

### Leading hypotheses

1. **Something destroys the namespace, or the pairs in it, after the
   adds.** `creating network on network node` ran twice, and the
   survivor's add landed between the second one and the rest. If a
   namespace rebuild can land mid-batch, every pair installed before
   it dies with it -- destroying a veth's peer namespace destroys the
   pair. This fits the "no errors" observation perfectly, because the
   adds that died had already returned OK. It does *not* obviously fit
   "the **first** survives", which is the part to attack: on this
   hypothesis the survivor should be the one added *after* the last
   rebuild, and .77 was added before the other seven.
2. **privexec's idempotence checks pass against the wrong thing.**
   `create_interface` returns success without acting if the *outer*
   end already exists in the root namespace, and `_add_floating_ip`
   skips `add_address_to_interface` if the address is already on the
   inner end. Both ends of both checks are per-address, so a collision
   needs a name clash or a check answering about a different
   namespace -- `check_for_interface(ns)` returns False when
   `/var/run/netns/<ns>` is absent, which is a real state during a
   rebuild. Both `ip link set ... up` calls are explicitly best-effort
   and only WARN, so an add can complete "successfully" having done
   nothing but add an iptables rule.

The two are not exclusive: a rebuild (1) could be what makes privexec
see the inconsistent state (2).

## Open questions

- Is the first-of-batch ordering real, or an artefact of a single
  observation? It was seen on two networks on one morning. A
  reproduction that shows eight adds and one survivor twice is a
  pattern; one that shows a random survivor each time points at a
  race, and one that shows all eight present points at something about
  that morning (the reboot sequence of all six hypervisors) rather
  than about batches.
- Should the auditor repair by re-enqueuing `network_add_floating_ip`
  per missing float, or by routing through the existing "network not
  okay" recreate branch? Per-float is narrower and matches what the
  routed-address repair does, but the recreate branch is what the
  reboot path already uses.
- What is the right cost ceiling? The routed-address probe is gated to
  networks that have routed addresses at all, on the node whose
  namespaces they are, because reading the tables costs execs. A float
  audit has the same shape and needs the same gate: one
  `ip netns exec <ns> ip -json addr` per float-carrying network per
  pass, not one per float.
- Does the audit belong in `is_okay()` or beside it? `is_okay()` is
  consulted by paths other than the maintainer, and making it False
  for a missing float would send those paths down a full network
  recreate. The routed-address precedent -- audited in the maintainer,
  not in `is_okay()` -- suggests beside it.

## Execution

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

!!! note "In this project"

    The same term is written twice: once in the phase table below,
    and once in the row this plan carries in `docs/plans/index.md`.
    Keep them in step -- the index row is the whole-plan status, so
    it only reaches `Complete` once every phase has been completed,
    abandoned or superseded.

The phases are sections of this file rather than separate phase
files, so the table has no `Plan` column.

| Phase | Status | Merged |
|-------|--------|--------|
| 1. Reproduce and characterise | Not started | |
| 2. Audit floating IPs as a fourth drift class | Not started | |
| 3. Fix the silent success | Not started | |
| 4. Documentation | Not started | |
| 5. Push audit | Not started | |

Phase 2 does not depend on phase 1 finding the mechanism. If phase 1
cannot reproduce the loss, phase 2 still lands -- an unaudited drift
class is a defect on its own -- and phase 3 becomes `Blocked` with
phase 1's negative result recorded here as the reason.

### Phase 1: Reproduce and characterise

Deliberate reproduction, because the live evidence is gone. Build a
cluster with two networks, each carrying several instances with
floating IPs, restart the network node, and compare the `flt-*`
interfaces in each namespace against the floating addresses the API
reports -- the diff the issue says is the only way to see this.

The discriminating observations, in order of what they rule out:

- **Which float survives**, over at least three runs. First every
  time, last every time, or random: three different bugs.
- **Whether the outer ends exist in the root namespace.** This is the
  single most informative datum and nobody has looked. A veth dies
  with its peer, so an outer `flt-XXXXXXXX` present in the root
  namespace with no inner end in the target namespace means privexec
  created the pair and the inner end was lost or never moved; no
  outer end either means the pair is wholly gone, which points at a
  namespace rebuild (hypothesis 1).
- **How many times `creating network on network node` runs**, and
  where each lands relative to the adds. Two were seen; find out
  whether a third can land mid-batch.
- **What privexec actually did.** `_add_floating_ip` currently
  reports nothing on the success path, which is why this is
  unknowable after the fact. Phase 3 fixes that; phase 1 may need a
  temporary debug build to get through the reproduction.

Definition of done: a written characterisation in this section saying
which hypothesis survived, with the three runs' survivor addresses and
the root-namespace interface state for each. Record a failure to
reproduce just as explicitly, with the topology and the number of
attempts -- a negative result here changes phase 3, and an unrecorded
one invites the next reader to repeat it.

### Phase 2: Audit floating IPs as a fourth drift class

The root fix, and the one that lands once and stops the class
recurring. Add floating-IP drift to the maintainer's reconciliation
pass alongside mesh drift and routed-address drift:

- A probe that compares the floating addresses the database holds for
  a network's interfaces against the addresses actually present on
  `flt-*` interfaces in that network's namespace, following
  `missing_routed_address_routes`' shape: network node only, gated to
  networks that carry floating IPs, one namespace read per network
  per pass rather than one per float.
- A repair that re-enqueues what is missing, respecting the
  reconciliation guard and the pending-operation gate the other
  repairs sit behind, so a float add cannot be enqueued on top of an
  in-flight network recreate.
- A status event naming the floats being restored, so the repair is
  visible in the eventlog the way `restoring in-namespace routes for
  routed addresses` is.
- Answer the two placement questions from Open Questions in this
  section before writing code: in `is_okay()` or beside it, and
  per-float re-enqueue or recreate branch.

Definition of done: a unit test that drives the maintainer with a
network whose database floats and namespace floats disagree and
asserts the repair is enqueued for exactly the missing ones; a test
that a network with no floats pays for no namespace read; and
mutation testing on both, per the `mutation-check` skill, because
these assertions are the ones that claim to prove the fix.

### Phase 3: Fix the silent success

Shaped by phase 1's result, so it is deliberately not specified in
detail here. Whatever the mechanism turns out to be, two things are
true now and should land regardless:

- An add that installs nothing must not report success. The
  `ip link set ... up` calls are best-effort by design and that is
  defensible, but there is no post-condition check at all: privexec
  returns OK without ever confirming the address is on the inner end
  in the target namespace. A verification step at the end of
  `_add_floating_ip`, returning a non-OK reply when the address is
  absent, converts this whole class from silent to loud.
- The success path should say what it did. A single structured log
  line per add -- created or already present, address added or
  already there, rule added or already there -- is what would have
  made this issue a ten-minute diagnosis instead of a closed forensic
  window.

Definition of done: the post-condition check, a test that it fires
when the interface is missing, and mutation testing on that test.

### Phase 4: Documentation

The operator-facing half. `docs/` gains a note on how to check
floating IPs against the database by hand (the diff the issue
describes) and on what the new audit repairs automatically.
ARCHITECTURE.md changes only if the drift-class inventory is
described there; AGENTS.md almost certainly does not change at all.

### Phase 5: Push audit

<!-- shared-block: plan-push-audit-phase v6 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

## Out of scope

- **The network-node singleton.** This defect lives inside it, and
  [PLAN-network-carrier-model.md](PLAN-network-carrier-model.md)
  removes it. That plan's lease-based carrier with VIP advertisement
  changes where floating addresses live and how they are announced,
  so this plan deliberately does not redesign the float datapath --
  it audits and repairs the one we have. Anything learned here about
  what a float add has to guarantee is an input to that plan.
- **Replacing the execs.**
  [PLAN-replace-exec-with-netlink.md](PLAN-replace-exec-with-netlink.md)
  owns `_add_floating_ip`'s `ip` and `arping` calls, including the
  `arping` site `_announce_floating_ip` uses. Phase 3 adds a
  post-condition check inside the existing exec-based implementation
  rather than rewriting it.
- **Two incidental defects found while gathering evidence**, neither
  of which belongs in this plan:
    - `sf-client network addresses f10a7f10-a7f1-4a7f-a10a-7f10a7f10a7f`
      raises `KeyError: 'user'` at
      `shakenfist_client/commandline/network.py:269` -- the floating
      network's allocations have no `user` key. A client-python issue.
    - [#5326](https://github.com/shakenfist/shakenfist/issues/5326) is
      firing on sf-2 right now, once every five minutes, for blob
      `750825b5-b7e9-4c17-888c-02fa5becf26f` needed by instance
      `2a2830f2-63d0-430f-915c-f6b8b3463790`. Noted here only because
      it was found in the same journals; it is its own issue.
