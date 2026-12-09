# Placeable capacity phase 6: client, modules and documentation

## Prompt

Before responding to questions or discussion points in this
document, explore the shakenfist codebase thoroughly and ground
your answers in what the code actually does today. Do not
speculate when you could read instead. Flag uncertainty
explicitly.

This is phase 6 of `PLAN-placeable-capacity.md`, and the last
phase before the push audit. Read that master plan's "Phase 6:
client, modules and documentation" section first, and its `G1`,
`G3`, `G4`, `G7` and `G8` requirements. Read phase 0's `D11`
(`PLAN-placeable-capacity-phase-00-decisions.md:1158-1240`),
which is the design this phase implements: it fixes the shape
expression, the `--hold` option and the `hold:` key, and it
already re-sited the stale claim-verbs prose once. Read phase
2's `D8` (the dry-run CLI verbs were deferred here) and phase
4's deferrals at `PLAN-placeable-capacity-phase-04-holds-lifecycle.md:100-107`
and `:359` (the client and module hold surface was deferred
here). Phase 2 is also the precedent for a cross-repository
phase: it landed a client-python pull request of its own and
recorded it in the master plan's Execution table.

**Several plans number their decisions `D`-something, and the
numbers collide.** In this file, a bare `D`*n* is a decision of
*this* phase plan, and `F`*n* a finding of its survey. A decision
of `PLAN-placeable-capacity-phase-00-decisions.md` is written
"phase 0's `D11`". A decision of phase 2 or phase 4 is written
"phase 2's `D8`".

This phase spans two repositories. Citations into shakenfist are
against `develop` at `2d4a9e4a7b`; citations prefixed `cp:` are
into client-python's `develop` at `633ad73`, which is 41 commits
past `v0.8.5`.

## Planning effort

Medium, as the master plan specifies ("Phase 6 is medium where it
mirrors existing client verbs and doc pages"), and that holds for
most of the phase: the shape expression follows the repeatable
`key=value` idiom `--networkspec` and `--diskspec` already use,
and the documentation extends pages that already exist.

Two parts of it are not medium, and they are why the step table
raises them individually. The hold verbs are a client surface
that does not exist at all rather than one that mirrors a sibling
(`F1`), and `sf_claim` gaining `shapes:` puts a multiset into a
reconcile loop whose dirtiness checks have a history of latent
bugs. Review effort is high for `6a`, `6b` and `6f`, because a
module that re-books holds on every idempotent run is a defect
that only shows up in production and only as churn.

## Scope

**In scope.**

- The client-python hold surface: `apiclient` verbs to book, list
  and release holds, `hold=` on `create_instance`, and capability
  probes for `claim-shape-holds` and `placement-query` (`F1`,
  `D1`).
- The `sf-client` CLI: `--shape` on `namespace claim create` and
  `claim update`, hold book/list/release verbs, `--hold` on
  `instance create`, and a command wrapping `check_placement`
  (phase 2's `D8`).
- `sf-client node capacity` showing held room, displaced holds
  and overbooked nodes, which `G8` requires and which no client
  renders today (`F8`, `D7`).
- The ansible collection: `shapes:` on `sf_claim` with hold
  booking, and `hold:` on `sf_instance`.
- The stale claim-verbs prose, at five sites rather than the four
  the master plan names, plus the unit test pinned to its wording
  (`F4`, `D3`, `D4`).
- Documentation: the user guide's ansible, placement and affinity
  pages, the operator guide's scheduler page, the admin API
  reference, and one line in `database.md`.
- `docs/user_guide/placement.md` joining the site navigation,
  which phase 2 shipped it without (`F7`, `D10`).
- The client's `instance create` help, which teaches the
  deprecated weighted affinity form `G4` exists to retire (`F9`,
  `D8`).

**Out of scope.**

- **Cutting a client-python release.** The new verbs will be
  unreleased when this phase's code lands, and that is a fact the
  prose states rather than a problem the plan solves (`D4`).
  Whether and when to tag is Michael's, and the plan is written
  so that nothing blocks on it.
- **Adopting holds** in 33fl's `static-runners` and `static-ci`
  or the conductor's `ci-images` builder. Those are their
  owners' changes, and the master plan already lists them under
  Future work.
- **An affinity key on a shape or a hold.** The server refuses
  it, deliberately (`F3`, `D5`).
- **The preflight redirect's guard stage**, the disk ledger in
  the pre-filter, and `book_claim_holds`' retry budget
  ([#5139](https://github.com/shakenfist/shakenfist/issues/5139)).
  All three are in the master plan's Future work and none is a
  client or documentation question.
- **A second home for the held-only classifier**, or any change
  to a refusal body. Phase 5 settled the refusal contract; this
  phase reads it and documents it.

## What the survey found

The master plan's phase 6 section was written before phases 1 to
5 executed, and the survey re-checked every factual claim it
makes. **The section's own statements are almost all true; what
it gets wrong is the size of the phase.** Each correction below
has been made at source, in the master plan's phase 6 section and
`Q7` and in the plan's `docs/plans/index.md` row, as part of this
phase's first commits, so a later step need not redo it.

### `F1`. The client has no hold surface at all, and the master plan does not mention it

The section says phase 6 adds "shape expression to
`sf_claim`/`sf-client`". That understates the work by most of it.
`cp:shakenfist_client/apiclient.py` contains **no** `/holds` URL
and no hold verb of any kind: the two matches for "holds" in that
file are English prose at `:378` and `:2955`. `create_instance()`
(`cp:apiclient.py:1327-1330`) has no `hold` argument, and nothing
in the client mentions the `claim-shape-holds` capability.

Phase 4 shipped the whole REST surface — `GET`/`POST` on
`.../claims/<claim_ref>/holds` (`shakenfist/external_api/auth.py:3038`
onwards), `DELETE` on `.../holds/<hold_ref>`, and the `hold` body
field on `POST /instances` (`external_api/instance.py:1025`, with
its refusals at `:795-822`) — and deferred every client of it to
this phase. So the largest single item of phase 6's work is
absent from the sentence describing phase 6. The master plan's
section now says so.

### `F2`. Shape expression is absent, as claimed

`sf_claim`'s `argument_spec`
(`shakenfist/deploy/collection/plugins/modules/sf_claim.py:565-578`)
takes `namespace`, the three `limit_*` fields, `expires_in_seconds`,
`renew_within_seconds` and `state`, and nothing else. `sf_instance`
has no `hold` parameter. The `sf-client` claim group
(`cp:shakenfist_client/commandline/namespace.py`, from about `:481`)
has no `--shape`. `instance create --placement`
(`cp:commandline/instance.py:404`) is force-placement onto a named
node, not the dry run, and must not be confused with it.

What does exist is `check_placement(shapes)`
(`cp:apiclient.py:2945-2995`), which phase 2 shipped: it posts
`/placement`, probes `placement-query`, and takes shape keys
`cpus`, `memory`, `disk`, `disk_spec`, `count` and `affinity`.
That is the published shape vocabulary and the constraint on
`--shape`'s spelling.

### `F3`. Affinity is done server-side, and a hold refuses it

`G4` is satisfied in the server and the documentation already.
The binary keys are `Instance.AFFINITY_BINARY_KEYS`
(`shakenfist/instance.py:644-646`), the scheduler reads them at
`scheduler.py:662-760` and `_satisfies_hard_affinity()` near
`:1257`, and `docs/user_guide/affinity.md:138-141` carries the
table with the hard-constraint caveats at `:151-175`.

The load-bearing part is a limit, not a gap: **a hold refuses an
affinity document** (`external_api/auth.py:2910-2935`), because a
booking has nowhere to keep one and affinity is evaluated at
consume time from the create's own metadata. Phase 4's survey
reached the same place from the other direction — the hard
affinity filter has already run over every candidate, so matching
holds against candidates satisfies the requirement by
construction. So `--shape` must **not** grow an affinity key, and
the asymmetry with `check_placement`, which does take one, is
worth a sentence in the documentation.

`test_affinity`
(`shakenfist/deploy/shakenfist_ci/cluster_ci_tests/test_scheduler.py:141`)
goes through the Python client's instance-`metadata` path, not
through any shape or claim interface, so nothing in this phase
changes what it exercises. Its binary-model siblings are in the
same file at about `:320-352` and `:354`.

### `F4`. The stale prose is real, at shifted lines, and there are five sites not four

Every one of the master plan's four cited sites is still stale,
and every one still tells the operator to install the client from
git. The line numbers have moved:

| Master plan cites | Actually at | Quoted |
|---|---|---|
| `docs/user_guide/ansible.md:24-30` | `:24-36` | "which are on the client's `develop` branch and are not in any release yet" |
| `shakenfist/deploy/collection/requirements.txt:16-20` | `:13-25` | "which are on client-python's develop branch and are in no release yet -- there is no version to name" |
| `sf_claim.py:27-32` | `:27-32`, correct | "No release carries them yet, so" |
| `sf_claim.py:275-302` | `:273-302` | "They are not in a released client yet, so install the client from git" |

Two things the master plan does not say:

- **A fifth site, and it is a different feature.**
  `docs/operator_guide/capacity_refusals.md:526-534` says
  `retry_transient_capacity` "is **not** in any tagged release:
  the latest is v0.8.3". Both halves are wrong: the flag appears
  four times in `v0.8.4` and `v0.8.5`'s `apiclient.py`, and the
  latest release is `v0.8.5` (2026-11-21). A sixth site,
  `shakenfist/deploy/collection/README.md:116-127`, repeats the
  claim-verbs paragraph verbatim. Fixing four instances of one
  fault and leaving two is what a push audit catches.
- **`requirements.txt` already contradicts itself.** Lines 13-25
  say the verbs are in no release; lines 44-61 of the same file
  discuss `0.8.3` and `0.8.4` as releases with known
  capabilities. The rot is not uniform, and a sweep that only
  matches on "develop" will miss half of it.

`v0.8.4` (2026-10-28, as the plan says) is the first release
carrying the verbs, via commit `cp:34aee79`; `v0.8.3` (2026-07-24)
does not have them. **The latest release is `v0.8.5`, not
`v0.8.4`**, so prose should read "0.8.4 or later", which is what
`docs/operator_guide/scheduler.md:652` already says.

`shakenfist/tests/test_ansible_sf_claim.py:578-600` asserts
`client-python@develop` appears in the failure message. It breaks
the moment the message changes, so it changes in the same commit.

### `F5`. `scheduler.md` was already fixed, and `Q7`'s line number for it is stale

`docs/operator_guide/scheduler.md:650-653` reads "Claims are
administered with `sf-client namespace claim` ... which need
`shakenfist-client` 0.8.4 or later", and a grep of that file for
`git+`, "no release" and "released client" finds nothing. The
master plan's claim is true. Its citation is not: `Q7` points at
`:445-449`, and the text is now at `:650-653`. Corrected at
source.

### `F6`. `/admin/resources`' new fields are documented; the API reference is the gap

The section says the endpoint's new fields need documenting.
Almost all of them already are. `AdminResourcesEndpoint.get`
(`external_api/admin.py:192-201`) returns
`summarize_cluster_resources()` (`scheduler.py:1192`), and of
what phases 3 to 5 added:

- the held trio `cpu_held`, `ram_held_mb` and `disk_held_gb` is
  at `docs/operator_guide/scheduler.md:498-506`, including the
  fact that `disk_available` is deliberately not netted, and
  again at `docs/developer_guide/subsystem_internals.md:713-719`;
- `displaced_holds` and `overbooked_nodes` are at
  `scheduler.md:1567-1597`, linked from `:1129`, and at
  `subsystem_internals.md:722-760`.

The one real gap is
`docs/developer_guide/api_reference/admin.md:30-72`, which names
only `per_node`, `excluded` and `cluster_capacity`, prints an
example without the new keys, and defers meaning to the scheduler
guide. `database.md` has a smaller one: its
`scheduler_node_capacity` row (`:878`) describes "limits ...
usage counters, and a decaying expected-demand signal" without
naming the `held_*` columns, though the `namespace_claim_holds`
row at `:879` does cover the table phase 3 added, as the master
plan claims.

So this is a correction *downwards*: the documentation task here
is two pages, not a survey of every new field.

### `F7`. Phase 2 shipped an orphaned page

`docs/user_guide/placement.md` exists and is good — it documents
the shape keys, points `affinity` at `affinity.md`, and shows the
Python `check_placement` call, correctly noting at `:40` that it
needs client-python `v0.8.5` or newer. It appears in **neither**
`mkdocs.yml` nor `mkdocs.yml.tmpl`: the User Guide navigation
(`mkdocs.yml.tmpl:90-98`) lists Usage, Authentication, Ansible,
Artifacts, Affinity, Consoles, Events, Objects and Object
Metadata, and not Placement. The two `placement.md` hits in
`mkdocs.yml` are kerbside's, unrelated. The page has been
unreachable from navigation since phase 2.

### `F8`. The client's capacity view omits held room, and its own comment forbids the fix

This is the `G8` failure the master plan warned about, landing in
the one place nobody checked. The server does its half: it nets
holds out and publishes the held trio (`scheduler.py:1096`,
`:1141`, `:1180-1181`). But `CAPACITY_SIMPLE_KEYS`
(`cp:shakenfist_client/commandline/node.py:207-215`) — whose
comment at `:204-206` says it is "Every per_node key of
`/admin/resources`, in the order the server publishes them" —
lists 24 keys and **none of the held trio**. Neither
`displaced_holds` nor `overbooked_nodes` appears anywhere in
`cp:shakenfist_client/`.

So `sf-client node capacity` shows a client-side ledger model
that counts booked room as free, which is the exact sentence `G8`
is written to prevent.

The fix is constrained by the same comment: "Scripts read that
output by position, so a key is only ever appended here, never
inserted." The server publishes `cpu_held` *between*
`cpu_committed` and `cpu_available`, so the tuple cannot both
match server order and avoid an insert. `D7` resolves it.

### `F9`. The client's own help teaches the deprecated affinity form

`cp:shakenfist_client/commandline/instance.py:425` documents
`-m/--metadata` with the example
`affinity='{"fastdisk":10}'` — the weighted form, whose magnitude
the scheduler already ignores and which
`docs/user_guide/affinity.md:43-49` marks deprecated. `G4` names
that form as the thing not to use, so the client's only affinity
example contradicts the requirement this phase is meant to
deliver.

### `F10`. Cross-repository mechanics, and the sequencing hazard

The server repository pins no client except
`shakenfist/deploy/collection/requirements.txt:62`
(`shakenfist-client>=0.7.5`), a floor whose own comment (`:40-43`)
records that `ansible-galaxy` does not read the file at all — "a
collection's Python requirements are documentation, not
dependencies". The modules therefore gate on feature presence at
runtime instead, which is what `_require_claim_verbs()`
(`sf_claim.py:280`, called at `:614`) and
`sf_instance._create_accepts_timeout()` are for. Functional CI
and the conductor install client-python `develop` rather than
PyPI (`docs/developer_guide/ci.md:383-403`), so a new `apiclient`
verb is usable by a shakenfist test the moment it merges.

The hazard is in the prose, not the code: this phase deletes five
statements that a feature is unreleased while adding a feature
that genuinely is. `D3` and `D4` are the answer.

## Decisions

### `D1`. The client hold surface is in scope, and the master plan is corrected to say so

`F1` found that phase 6's defining sentence omits most of phase
6. The alternative readings are both worse than fixing it. Taking
the sentence literally would ship shape expression on a claim
while leaving no way to book, list or release the holds that
shape expression exists to create — the capability `G8` calls
"inspectable" would have no client, and the plan would reach its
push audit with `G3`'s hold reference on `POST /instances`
unreachable from anything an operator runs. Deferring it to a
phase 8 would add a phase after the push audit, which the audit
phase's own rule forbids.

So the hold verbs are phase 6's, the master plan's phase 6
section now names them, and this plan's step table treats them as
the largest item rather than an afterthought.

### `D2`. Two pull requests, client first, in that order

Phase 2's precedent, and the only order that works. The server
needs no change to serve these verbs — phase 4 shipped the REST
surface — so the client pull request is self-contained and lands
first. The collection modules then probe for the client verbs at
runtime, so the server pull request can land whether or not a
release has been cut.

The master plan's Execution table records the client-python
landing in its own cell, in the `client-python <sha> (#pr)` form
phase 2 used, and phase 7's push audit cites that pull request's
own audit rather than re-running it.

### `D3`. One home for the client-version statement, referenced from everywhere else

This is the root-cause fix, and it is the decision most likely to
be argued with, so the reasoning is worth stating plainly.

The same paragraph — "these verbs are on `develop`, in no release
yet, install from git" — was copy-pasted into five files. It then
rotted in all five simultaneously when `v0.8.4` shipped, and the
one place that was corrected (`scheduler.md`) was corrected
alone, which is why the master plan had to re-site its own
citation once already (phase 0's `D11`). A sweep that fixes five
copies leaves five copies to rot again the next time a release
changes the answer, and there will be a next time within this
phase.

So: **one page states which client version carries which claim
and hold verbs, and every other site links to it.** The page is a
new section in `docs/user_guide/ansible.md`, because that is
where an operator installing the collection already looks, and
the collection's `requirements.txt`, its `README.md`, `sf_claim`'s
`requirements:` block and `_require_claim_verbs()`'s failure
message each carry one sentence and a pointer instead of a
paragraph.

The objection is that a module's `fail_json` message cannot
usefully link to a documentation page an operator may not be able
to reach, and that is fair. So the failure message keeps naming
the verb it could not find and the one install command — the
operational minimum — and drops only the version claim, which is
the part that rots. What a reader loses is a version number in a
traceback; what they gain is that the number is right.

### `D4`. "Says a released thing is unreleased" is the fault; "says an unreleased thing is unreleased" is not

The sweep must not be a keyword hunt for "develop" or "git+".
Two statements look identical and are opposites:

- *The claim verbs are in no release.* **False** since
  2026-10-28. Fix it to "0.8.4 or later", and
  `retry_transient_capacity` likewise, which `F4` found claiming
  `v0.8.3` is the latest release.
- *The hold and shape verbs are in no release.* **True** when
  this phase lands, and it stays true until Michael tags one.

Writing the second sentence into the files we are cleaning up
looks like reintroducing the bug. It is not: the bug was a false
claim, not a mention of git. What makes it safe is `D3` — there
is one copy, so when the release is cut there is one line to
change — and a tracking issue filed in step `6k` that says which
line, so cutting a release does not depend on anyone remembering
this plan.

The alternative, blocking the server pull request on a release,
was rejected: it stalls a finished phase on a judgement that is
not the plan's to make, and the runtime probe already protects
the operator from a client that is too old. That is what a probe
is for.

### `D5`. `--shape` takes no affinity key; the placement query does

`F3`: the server refuses an affinity document on a hold, so a
`--shape` that accepted one would be inventing a parameter the
API rejects. `check_placement` does take affinity, because a
dry-run query is answered against the create's own policy. The
shape vocabulary therefore differs between the two by exactly one
key, which is a thing a reader will trip over, so the
documentation says it in a sentence rather than leaving it to be
discovered from a 400.

### `D6`. The shape spelling is phase 0's `D11`; its *placement* is not

The spelling stands: `--shape 'cpus=4,memory=8192,disk=200,count=3'`,
repeatable once per shape, with `memory` in MB and `disk` in GB —
the units the claim's own `limit_memory_mb` and `limit_disk_gb`
already use, so a shape and a limit are denominated the same way
in one command. `sf_claim` takes `shapes:` as a list of mappings
with those keys. `--hold <uuid>` on `instance create`, `hold:` on
`sf_instance`. The idiom holds: `--networkspec` and `--diskspec`
are repeatable comma-separated `key=value` options
(`cp:commandline/instance.py:356-364`, parsed by
`_parse_detailed_netspec()` at `:331-361`), and `F2` confirms the
key names from `check_placement`'s own vocabulary, which is the
server's contract rather than this plan's choice. Phase 0
rejected a positional triple (`--shape 4:8192:200`) as unreadable
and nothing has changed that.

**What does not stand is `D11`'s placement of the option.** `D11`
put `--shape` on `sf-client namespace claim create` and `claim
update`. That was written before phase 4 designed holds as a
sub-resource, and phase 4 then **rejected exactly that shape of
thing** under the heading *Rejected: a `shapes` key on claim
create and update*
(`PLAN-placeable-capacity-phase-04-holds-lifecycle.md:338-349`):
it "reads like one round trip and is not one", because booking is
its own transaction, so a claim create carrying shapes either
leaves a claim with no holds when the second transaction fails or
needs a schema-order change phase 3 declined. The server bears
that out — its claim create and update endpoints
(`external_api/auth.py:2530` and `:2621`) accept the three limits
and the expiry, and the string `shapes` appears in neither.

The reasoning carries to the CLI unchanged, and that is the part
worth stating: a CLI command making two API calls has **no
reconcile loop**, so a half-done create-then-book leaves an
operator to clean up by hand. So `--shape` goes on `claim hold
book` and nowhere else in the CLI. Phase 4 deferred the
one-round-trip convenience to `sf_claim` specifically, "which is
declarative and composes create-then-book into one task" — the
module can repair a partial failure on its next run, which is the
whole difference. Step `6f` is where that composition belongs.

Phase 0's `D11` is left as it was written: it recorded a sound
decision on the information of its day, and rewriting a completed
phase's decision would hide that the design moved. This is where
the correction lives.

### `D7`. The held keys are appended to `CAPACITY_SIMPLE_KEYS`, and the comment's promise of server order is withdrawn

`F8` is a straight conflict between two promises the same comment
makes: the tuple is in server-publication order, and keys are
only ever appended. The server inserts `cpu_held` mid-sequence,
so one promise has to go.

**The positional promise wins.** It is the one with consumers —
the comment says scripts read the simple output by position, and
breaking those silently reorders columns in whatever is parsing
them. The ordering promise has no consumer; it was a convenience
for whoever maintains the tuple. So the three held keys go on the
end, and the comment is rewritten to say the tuple is append-only
and therefore *not* in server order, with a line saying why — so
the next person does not helpfully re-sort it.

`displaced_holds` and `overbooked_nodes` are cluster-level rather
than per-node, so they are not in this tuple at all; they render
beside `cluster_capacity`.

A test asserts the first 24 entries are unchanged. That is the
regression that would otherwise be invisible.

### `D8`. The deprecated weighted affinity example is replaced, not merely supplemented

`F9`: the client's only affinity example teaches the form `G4`
exists to retire. Adding a second example beside it leaves a
reader a coin to flip. The help string shows a `require_*`/
`prefer_*` document instead, and the weighted form is not shown
in the client at all — it remains documented, as deprecated, in
`affinity.md`, which is where a reader meeting an old
specification will look.

### `D9`. No new capability token; the client probes the two that exist

`G5` allows one token for `C` and one for `A`, and both are
already advertised: `placement-query`
(`shakenfist/external_api/app.py:631-641`) and
`claim-shape-holds` (`:523-542`). The client probes them, as
`check_placement` already does for `placement-query`, and raises
`IncapableException` against a server that predates them. This
phase adds nothing to `app.py`.

### `D10`. `placement.md` joins the navigation in this phase

`F7`: phase 2 shipped it unreachable. It is one line in each of
`mkdocs.yml` and `mkdocs.yml.tmpl`, it belongs to this plan's
work, and the alternative is a page nobody finds.

### `D11`. `sf_claim` reconciles the shape multiset order-insensitively

Shapes join the set `sf_claim` reconciles, as phase 0's `D11`
says: a run whose shape multiset differs from the server's is a
change, exactly as a differing limit is (`LIMIT_FIELDS`,
`sf_claim.py:265`). The comparison is over a **multiset**, not a
list: two of the same shape is not one of it, and the server is
under no obligation to return them in the order they were sent.

This is stated as a decision because the failure mode is quiet
and expensive. A module that compares ordered lists reports
`changed` on every run, re-books every hold on every run, and the
churn looks like cluster instability rather than a module bug.
The repository has met this family before — the collection's
modules are not faithful ports, and the port activated dormant
dirtiness checks with latent bugs — so step `6f` is reviewed at
high effort and step `6j` mutates the comparison specifically.

## Step plan

Steps `6a` to `6e` are in **client-python** and land as one pull
request; `6f` to `6k` are in **shakenfist** and land as a second.
The client pull request merges before the server steps begin
(`D2`).

Every shakenfist step runs in this phase's worktree,
`../shakenfist-wt-pc-p06`, and the steps run **strictly in
sequence** within each repository. The reason is carried from
phases 3 to 5: `pre-commit`'s stash is repository-wide, so two
agents in one worktree silently revert each other, and a mutation
run that overlaps a check leaves a killed mutant in place with
its own test gone quiet. One step at a time, one `tox` or
`pre-commit` at a time.

`6a` must precede `6b` and `6d`, which call what it adds. `6f`
must precede `6h`, because `6h` rewrites the failure message
`6f` extends. `6k` is last.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | high | opus | none | **client-python: the `apiclient` hold surface.** Read `D1`, `D5`, `D6` and `D9`. In `shakenfist_client/apiclient.py`, add verbs for the holds sub-resource phase 4 shipped: book (`POST .../namespaces/<ns>/claims/<claim_ref>/holds`, body `{'shapes': [...]}` with keys `cpus`, `memory`, `disk` or `disk_spec`, and `count`), list (`GET` the same URL) and release (`DELETE .../holds/<hold_ref>`). Mirror `check_placement()` at `:2945-2995` exactly for structure: it is the closest sibling and it already shows the capability-probe pattern — probe `claim-shape-holds` and raise `IncapableException` against a server without it, as `check_placement` does for `placement-query`. Add `hold=` to `create_instance()` (`:1327-1330`), passed through to the `POST /instances` body as the `hold` field; the server's refusals are at shakenfist `external_api/instance.py:795-822` and the 404/409 cases belong in the docstring. **Do not accept an `affinity` key on a hold shape** — the server refuses it (shakenfist `external_api/auth.py:2910-2935`) and `D5` says why; `check_placement`'s shapes keep theirs. Tests go beside the `check_placement` tests in the client's test file. Do not touch the CLI — that is `6b`. |
| 6b | high | opus | none | **client-python: the CLI verbs.** Read `D6`, including its correction: `--shape` goes on the hold `book` command, **not** on claim `create` or `update`, which the server does not accept shapes on and which phase 4 rejected for a reason that carries to the CLI. In `shakenfist_client/commandline/namespace.py`, add the hold `book`, `list` and `release` commands under the claim group (`:436`), with a repeatable `click` option `--shape` on `book` whose value is a comma-separated `key=value` list with keys `cpus`, `memory` (MB), `disk` (GB) and `count`. Follow the existing idiom rather than inventing one — `--networkspec` and `--diskspec` in `commandline/instance.py:356-364`, parsed by `_parse_detailed_netspec()` at `:331-361`. Mirror that parser's `click.BadParameter` branch rather than its print-and-return-None one, and **coerce each value to `int`**: the server types `cpus`, `memory`, `disk` and `count` as integer, so a CLI string `'4'` is a 400. Because the parser must know which keys are integers to coerce them, it knows the key set, so reject an unknown key with a message naming the valid ones. Put the parser where `6c` can reuse it rather than duplicating it. In `commandline/instance.py`, add `--hold <uuid>` to `instance create`, passed to `create_instance(hold=)`. Keep `--placement` (`:404`) distinct and untouched: it is force-placement onto a node, not a hold and not the dry run, and conflating the two in help text is the likely mistake here. Units in every help string: memory MB, disk GB. |
| 6c | medium | sonnet | none | **client-python: a CLI command for the placement dry run.** Phase 2 deferred this (its `D8`). Wrap `check_placement()` (`apiclient.py:2945-2995`) in a CLI command taking repeatable `--shape` — the same parser `6b` adds, so factor it where both can call it rather than writing it twice — plus `affinity` as a JSON option, which this command *does* accept and a hold does not (`D5`). Print the per-node answer when the caller is admin and the aggregate answer otherwise; the server decides which it returns, so render what came back rather than predicting it. The user-facing page `docs/user_guide/placement.md` in the shakenfist repository documents the Python call already and gets the CLI example in `6i`; this step writes only the client's own docs. |
| 6d | medium | sonnet | none | **client-python: held room in `node capacity`.** Read `D7` and `F8`. In `shakenfist_client/commandline/node.py`, append `cpu_held`, `ram_held_mb` and `disk_held_gb` to `CAPACITY_SIMPLE_KEYS` (`:207-215`) — **append, do not insert**, even though the server publishes `cpu_held` between `cpu_committed` and `cpu_available`. Rewrite the comment at `:204-206`: it currently promises both server order and append-only, which `D7` explains cannot both hold; keep append-only, withdraw the ordering claim, and say why so nobody re-sorts it. Render `displaced_holds` and `overbooked_nodes` (both cluster-level, beside `cluster_capacity`, not in the per-node tuple) — the server's shapes are `{count, holds, degraded}` and a list of `{node_uuid, dimensions}`, published from shakenfist `scheduler.py:1007-1020`. Add a test asserting the **first 24 entries of `CAPACITY_SIMPLE_KEYS` are unchanged**, which is the positional contract `D7` chose to keep. |
| 6e | medium | sonnet | none | **client-python: documentation and the deprecated affinity example.** Read `D8`. Replace the `-m/--metadata` help example at `commandline/instance.py:425` — today `affinity='{"fastdisk":10}'`, the deprecated weighted form — with a `require_*`/`prefer_*` document; do not show both (`D8`). Update `docs/namespace-claims.md` for shapes and holds, and check its `:12-16` claim that "exceeding a claim is recorded as an audit event rather than refused", which is probably stale now that `CLAIM_ENFORCEMENT_HARD` is `True` (shakenfist, landed `31f3350c1c`) — verify against the server before rewriting, and say which you found. Update `ARCHITECTURE.md` as phase 2's client pull request did. Write no minimum client version for the new verbs: they are unreleased, and `D4` governs how that is stated. |
| 6f | high | opus | none | **shakenfist: `sf_claim` takes `shapes:` and books holds.** Read `D6` and `D11`. In `shakenfist/deploy/collection/plugins/modules/sf_claim.py`, add `shapes:` to the `argument_spec` (`:565-578`) as a list of mappings with keys `cpus`, `memory`, `disk` and `count`, and join it to the reconcile set alongside `LIMIT_FIELDS` (`:265`). **Compare as a multiset, order-insensitively** — `D11` explains the failure mode, and a module that reports `changed` on every run re-books every hold on every run. Extend `_require_claim_verbs()` (`:280`, verb list at `:276-277`, called at `:614`) to probe the new hold verbs too, since `requirements.txt` is documentation and cannot enforce them (`F10`). Do not rewrite the failure message's prose — `6h` owns that, and two steps editing the same string will conflict. Add unit tests beside `shakenfist/tests/test_ansible_sf_claim.py`, including the same-shape-twice case and a reordered-response case, both of which must report unchanged. |
| 6g | medium | sonnet | none | **shakenfist: `hold:` on `sf_instance`.** Add a `hold` parameter to `sf_instance`'s `argument_spec` (the module is `shakenfist/deploy/collection/plugins/modules/sf_instance.py`; its metadata plumbing is at `:153` and `:1250-1254`, `:1326`), passed to `create_instance(hold=)`. Probe for the client's `hold=` support the way `_create_accepts_timeout()` (near `:1455`) probes for `timeout=`, and degrade with a clear failure rather than an `AttributeError`. A hold is only meaningful on create, so it is not part of any reconcile comparison — state that in the parameter's documentation. While there, the comment near `:1455` saying `create_instance(timeout=)` is "not in any release up to and including v0.8.3" is borderline stale given `requirements.txt:34-35` names 0.8.4 correctly; fix it if it is wrong. |
| 6h | medium | sonnet | none | **shakenfist: the stale-prose sweep, with one home for the version statement.** Read `D3` and `D4` carefully — this step is the one where a keyword sweep gives the wrong answer. Create the single statement of which client version carries which verbs as a section of `docs/user_guide/ansible.md`, then reduce each of these to one sentence plus a pointer: `docs/user_guide/ansible.md:24-36`; `shakenfist/deploy/collection/requirements.txt:13-25` (and note `:44-61` of the same file already treats 0.8.4 as released — the file contradicts itself); `shakenfist/deploy/collection/README.md:116-127`; `sf_claim.py:27-32` (the `requirements:` block) and `:273-302` (the `_require_claim_verbs()` comment, docstring and `fail_json` message). Also fix `docs/operator_guide/capacity_refusals.md:526-534`, which says `retry_transient_capacity` is unreleased and that `v0.8.3` is the latest — it is in `v0.8.4` and `v0.8.5`, and the latest is `v0.8.5`. The claim verbs read "0.8.4 or later" (matching `docs/operator_guide/scheduler.md:652`); the **new** hold and shape verbs are genuinely unreleased and say so, in one place only. `shakenfist/tests/test_ansible_sf_claim.py:578-600` asserts `client-python@develop` in the message and must change in this same commit. `_require_claim_verbs()` itself stays — it is a probe against the client that was actually built. |
| 6i | medium | sonnet | none | **shakenfist: documentation.** Read `D5`, `D7` and `D10`, and `F6`. Extend: `docs/user_guide/ansible.md`'s "Capacity claims" section (parameters table at `:415`, idempotence `:430`, refusals `:473`, examples `:532`) for `shapes:` and hold booking, and its "Instances" table at `:261-292` plus "Waiting for capacity" at `:304-345` for `hold:`; `docs/user_guide/placement.md` with the `6c` CLI example, **and add it to the User Guide navigation in both `mkdocs.yml` and `mkdocs.yml.tmpl`** (`:90-98`), where it has never appeared (`D10`); `docs/user_guide/affinity.md` with the sentence that a hold takes no affinity document while a placement query does, and why (`D5`); `docs/operator_guide/scheduler.md`'s "Shape holds" section (`:916-1137`) with how a holder books through the client and the module; `docs/developer_guide/api_reference/admin.md:30-72`, which names only `per_node`, `excluded` and `cluster_capacity` and needs the held trio, `displaced_holds` and `overbooked_nodes`; and one line in `docs/operator_guide/database.md:878` naming the `held_*` columns on `scheduler_node_capacity`. **Cite no plan phase, decision or step numbers anywhere in `docs/` outside `docs/plans/`** — `tools/check-plan-phase-references.py` enforces it as a pre-commit hook. Write the reason the code is this way instead. Add a release note if the repository's convention requires one for a new client surface. |
| 6j | high | opus | none | **shakenfist: mutation sweep.** Use the `mutation-check` skill. The assertions that must be proved are `D11`'s multiset comparison (break it to an ordered comparison and confirm the same-shape-twice and reordered-response tests fail), `6f`'s extended verb probe, `6g`'s `hold=` probe, and `6d`'s first-24-keys assertion if it can be reached from this repository — if it cannot, say so and record that it was proved in the client pull request instead. Run tests with `-B`, one at a time, and never concurrently with `pre-commit`: a same-size mutant restored within a second leaves live bytecode, and a killed mutant that overlaps a check survives a skipped restore. Record the sweep under a Results heading in this plan. |
| 6k | low | sonnet | none | **shakenfist: file the release-tracking issue.** Read `D4`. File one issue on shakenfist/shakenfist with `gh issue create` recording that the hold and shape client verbs are merged to client-python `develop` and unreleased, naming the **single** line in `docs/user_guide/ansible.md` that states it and must change when a release is tagged, and listing the client-python pull request. Do not describe it as a plan phase — the hook does not read issues, but the issue outlives the plan. Report the number; it goes into this plan and the pull request body. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| `sf_claim` compares shapes as an ordered list, reports `changed` every run, and re-books every hold every run. The churn reads as cluster instability, not a module bug. | `D11` makes the multiset comparison a decision rather than an implementation detail; `6f` is reviewed at high effort with two specific tests (same shape twice, reordered response, both unchanged); `6j` mutates the comparison and must see those tests fail. The management session reads the comparison itself, not the summary. |
| `D4`'s honest "unreleased" sentence is mistaken by a later reader for the bug this phase fixed, and swept away or left to rot. | `D3` means there is exactly one copy. `6k` files an issue naming that line, so the release does not depend on anyone rereading this plan. The pull request body states the distinction `D4` draws. |
| `6d` inserts the held keys in server order and silently reorders the columns a script parses. | `D7` chose the positional promise explicitly; `6d`'s brief says append and not insert; the test asserting the first 24 entries unchanged fails if anyone inserts. The management session diffs the tuple rather than reading the summary. |
| The client pull request merges and the server pull request stalls, leaving the collection unable to use verbs that exist. | The modules probe at runtime (`6f`, `6g`), so a new client with an old collection degrades with a diagnosable message rather than a traceback, and an old client with a new collection does too. Neither repository's landing is a prerequisite for the other working. |
| `6h` sweeps on a keyword and corrupts a true statement into a false one, or misses the two sites the master plan does not name. | `D4` states the test to apply per site, `6h`'s brief enumerates all six sites with line numbers, and the Definition of done greps for the result rather than trusting the step. |
| Documentation cites a plan phase number and fails the commit late, after the work is done. | `6i`'s brief names the hook and the file pattern. The hook excludes `docs/**/plans/`, so this plan file is exempt and the docs are not. |
| `docs/user_guide/placement.md` stays orphaned because nav registration looks like someone else's job. | `D10` puts it in scope, `6i`'s brief names both `mkdocs.yml` and `mkdocs.yml.tmpl`, and the Definition of done greps for it. |

## Definition of done

Each item is checkable, and the commands are written out so they
can be run rather than asserted.

**The stale prose, as a single grep (`D3`, `D4`).**

```bash
# No file may claim the CLAIM verbs are unreleased.
grep -rn "in no release yet\|No release carries them yet\|not in any release yet\|not in a released client yet" \
    docs/ shakenfist/deploy/ --include='*.md' --include='*.py' --include='*.txt'
```

- That grep returns **only** matches that are about the hold and
  shape verbs, and all of them in the one file `D3` nominates.
- `grep -rn "client-python@develop" docs/ shakenfist/deploy/ shakenfist/tests/`
  returns at most the single centralised statement, the one
  `fail_json` install command, and the test that asserts it — and
  the test's expected string matches the message.
- `grep -rn "v0.8.3" docs/operator_guide/capacity_refusals.md`
  returns nothing claiming `v0.8.3` is the latest release.
- No fact about which client version carries which verb is stated
  differently on two pages, checked by reading every hit of
  `grep -rn "0\.8\.[0-9]" docs/ shakenfist/deploy/`.

**The client surface (`D1`, `D6`, `D9`).**

- `shakenfist_client/apiclient.py` defines hold book, list and
  release verbs and `create_instance(..., hold=)`;
  `grep -c "/holds" shakenfist_client/apiclient.py` is non-zero,
  where it is `0` today.
- Each new verb probes `claim-shape-holds` and raises
  `IncapableException` against a server without it, asserted by a
  test.
- `sf-client namespace claim hold book --shape 'cpus=4,memory=8192,disk=200,count=3'`
  parses; each value arrives at the API as an **integer**, not the
  string the shell gave; an unknown key is an error naming the
  valid keys rather than silently dropped; and a malformed element
  is an error rather than a silently empty request. All asserted
  by tests. `claim create` and `claim update` take no `--shape`
  (`D6`), and `sf-client namespace claim list` still lists claims,
  which is asserted because registering a bare `list` on the claim
  group would have replaced it.
- A hold shape carries no `affinity` option, and `sf-client
  placement check` does, pairing `--affinity` with `--shape` by
  position and refusing a count mismatch (`D5`). Any affinity
  example in the client is the flat constraint-key form, never the
  deprecated weighted form, checked by
  `grep -rn 'require_with_tag\|prefer_with_tag' shakenfist_client/`
  returning no nested document.

**The capacity view (`D7`).**

- `CAPACITY_SIMPLE_KEYS` contains `cpu_held`, `ram_held_mb` and
  `disk_held_gb`, and its **first 24 entries are identical** to
  today's, asserted by a test that fails on an insert.
- The comment above it no longer claims server-publication order,
  and says why.
- `sf-client node capacity` renders `displaced_holds` and
  `overbooked_nodes`.

**The modules (`D11`).**

- `sf_claim` accepts `shapes:` and reports `changed: false` for a
  run whose shapes differ from the server's only in order, and
  for one containing the same shape twice, both asserted by unit
  tests.
- `sf_claim` and `sf_instance` each fail with a message naming the
  missing verb, not an `AttributeError`, against a client that
  lacks the new surface.
- `6j`'s mutation sweep killed every mutant of the comparison and
  both probes, recorded under Results with which test caught
  which.

**Documentation.**

- `grep -rn "user_guide/placement.md" mkdocs.yml mkdocs.yml.tmpl`
  returns a User Guide navigation entry in each (`D10`).
- `grep -rn "fastdisk" shakenfist_client/` returns nothing (`D8`).
- `docs/developer_guide/api_reference/admin.md` names the held
  trio, `displaced_holds` and `overbooked_nodes`.
- `docs/operator_guide/database.md` names the `held_*` columns on
  `scheduler_node_capacity`.
- `docs/user_guide/affinity.md` states that a hold takes no
  affinity document and a placement query does.
- `python3 tools/check-plan-phase-references.py` passes, so no
  documentation outside `docs/plans/` cites a phase, decision or
  step number.

**Both repositories.**

- `pre-commit run --all-files` passes in each.
- The master plan's Execution table records phase 5's `Merged`
  cell, phase 6's status, and the client-python landing in the
  `client-python <sha> (#pr)` form; `docs/plans/index.md` agrees
  with it.
- The issue from `6k` exists and names the one line a release must
  change.

## Back brief

Before executing any step of this plan, back brief the operator
on your understanding of it and how the work you intend to do
aligns with it.

Two gates, both before code is written:

- **`D3`, before `6h` runs.** Consolidating five copies of the
  client-version paragraph into one page with pointers is cheap
  to propose and expensive to redo, and it changes a `fail_json`
  message an operator reads in a traceback. The shape of the
  consolidation — which page, what each site keeps — is agreed
  before any of the six files is edited.
- **`D1`, before `6a` runs.** This plan treats the client hold
  surface as phase 6's largest item on the strength of the survey
  finding that the master plan's own sentence omits it. If
  Michael reads phase 6 as the narrower thing its section
  describes, the step table is wrong by five steps and should be
  cut before any of it is built, not after.

One thing deliberately not gated: whether to tag a client-python
release. `D4` is written so that the phase lands either way, and
the question is Michael's to answer whenever it suits.

## Execution notes

Implementation began 2026-12-09 (AEDT). The back brief settled four
questions: the phase is built on `D1`'s broad reading, `D3`
consolidates the version statement onto one page, this session may
push both branches and open both pull requests, and `6k` files its
tracking issue. The client-python work runs in its own worktree,
`../client-python-wt-pc-p06` on branch
`placeable-capacity-phase-06-client`, because another session was
already working in that repository and `pre-commit`'s stash is
repository-wide.

### `--shape` is not an option on claim create or update (`6b`)

The step table told `6b` to put `--shape` on `sf-client namespace
claim create` and `claim update`, carrying phase 0's `D11` forward.
That was wrong, and the plan's `D6` has been corrected at source
rather than left for a reader to trip over.

Two findings, in increasing order of weight. The server's claim
create and update endpoints (`external_api/auth.py:2530` and
`:2621`) accept `limit_cpus`, `limit_memory_mb`, `limit_disk_gb`
and `expires_in_seconds`; the string `shapes` appears in neither.
And phase 4 did not merely leave this unbuilt, it **rejected** it:
*Rejected: a `shapes` key on claim create and update*
(`PLAN-placeable-capacity-phase-04-holds-lifecycle.md:338-349`),
because it "reads like one round trip and is not one" and a failed
second transaction leaves a claim with no holds.

That reasoning carries to a CLI command making two API calls, with
nothing to repair a partial failure, so `--shape` lives on `claim
hold book`. Phase 4 deferred the one-round-trip convenience to
`sf_claim`, which is declarative and can repair itself on the next
run; `6f` owns it. Phase 0's `D11` is deliberately left as written,
since it recorded a sound decision on the information of its day.

### Two corrections to `6a`'s brief, found by the step itself (`6a`)

The brief cited `external_api/instance.py:795-822` as the hold
refusal contract. That range is the refusal *token table*; the
published contract is `:1020-1110` and the handler `:1604-1612`.

More substantially, the brief described the dropped-node case as a
409 throughout. It is a split, which phase 5 shipped: a hold whose
booked node was dropped at a **transient** stage is a 507 naming
that stage and carrying `Retry-After`
(`instance.py:1766-1783`), and only a durable conflict is the 409
with `reason: node_not_a_candidate`. Both carry `hold` and
`hold_retained`. The client's docstrings document the split, which
is the contract as it actually stands.

### The hold commands are a sub-group, and `placement` is top level (`6b`, `6c`)

Two command-tree decisions the step table did not make.

`6b`'s brief said to register `book`, `list` and `release` on the
claim group. That would have **silently destroyed `sf-client
namespace claim list`**: click keeps a group's commands in a dict
keyed by name, so a second registration of `list` replaces the
first and nothing warns. Confirmed directly before accepting the
change. The commands live under a `hold` sub-group instead, which
is also how `D6`'s corrected wording reads, and a test asserts the
claim listing still lists claims.

`6c`'s command is a new top-level `placement` group with one
`check` command, rather than a subcommand of `instance`. It
mirrors `POST /placement`; a placement query is not an object
lifecycle verb; and `instance create --placement` already means
force-placement onto a named node, so a placement verb in that
group would read as a relative of an option it has nothing to do
with. The capability token lives in the server's `instances`
family, but that is a feature-detection grouping rather than a CLI
taxonomy.

`placement check` **exits zero when the set does not fit.** The
server answers a refusal with a 200 carrying `fits: false`, the
stage and the shape index, specifically so a caller can tell a
full cluster from a failed query; a non-zero exit would collapse
that distinction again. A script reads `fits`, not `$?`. An
incapability still exits one, because that is a failed query. This
is cheap to revisit while no caller depends on it.

### Review corrections made in the management session

- `6c`'s help text showed an affinity document nested under a tag
  name (`{"cpu": {"require_with_tag": [...]}}`). An affinity
  document is flat, its keys being the four constraint names
  (`docs/user_guide/affinity.md:116-126`). Corrected, and the
  sweep for the same mistake found it in the step's own test
  fixture, which was corrected with it.

### The client pull request is open, not merged, when the server steps begin

`D2` said the client pull request merges before the server steps
start. Michael asked instead for both branches to be pushed and
both pull requests opened in the same session, so the server steps
run against an open client pull request
(shakenfist/client-python#483, five commits, 919 unit tests). This
costs nothing the decision was protecting: the modules probe the
client at runtime, so a new collection with an old client fails
diagnosably rather than with a traceback, and the risk table
already records that neither repository's landing is a
prerequisite for the other working. The two pull requests may
therefore land in either order.

### What `6f` read out of the server, where the plan left it open

The plan required an order-insensitive multiset comparison but did
not say that the two sides are spelled differently. A booking asks
for `cpus`, `memory` and an optional `disk`; a hold reads back as
`cpus`, `memory_mb` and `disk_gb`; and `count` books that many
separate holds rather than one hold that size. All three had to be
canonicalised, and any one of them left alone would have produced
exactly the every-run churn `D11` exists to prevent.

Two semantics the step was asked to determine rather than assume:

- **A consumed hold still fills its slot.**
  `_direct_get_namespace_claim_holds()` filters on no
  `instance_uuid`, and consumption only sets that column: a
  release sets it back to null and credits the residue
  (`mariadb.py:31444-31460`). The booking outlives the instance.
- **A displaced hold does not.** `_reconcile_replace_holds()`
  (`mariadb.py:28539`) says a displaced booking is booked on no
  node, is "never dropped and never re-tried by the server", and
  that "the holder re-books", while still counting against the
  claim's aggregate limits. So it is released and re-booked, and
  release necessarily precedes booking.

The release order for a surplus — unconsumed first, then newest —
matches the order the holds query's own docstring says a claim
shrink releases in.

## Results

Step `6j`'s mutation sweep, run with the `mutation-check` skill
against `shakenfist/tests/test_ansible_sf_claim.py` and
`shakenfist/tests/test_ansible_sf_instance.py` (219 tests, green
baseline). The command was
`PYTHONDONTWRITEBYTECODE=1 .tox/py3/bin/python -B -m stestr run
'test_ansible_sf_(claim|instance)'`, one mutant at a time, each
restored from a saved copy and the two files confirmed
byte-identical afterwards.

**15 mutants, 15 killed, none survived, none killed only by the
wrong tests.** `sf_claim.py` is abbreviated to `sf_claim` and
`sf_instance.py` to `sf_instance` below; the "right test" column
names the test the mutant was aimed at, and the count is how many
tests failed in all.

| # | File | Edit | Right test failed | Tests failed | Verdict |
| - | ---- | ---- | ----------------- | -----------: | ------- |
| 1 | `sf_claim` | `_plan_holds()` compares ordered lists (with `count` still expanded), so a response in another order releases every hold and books the whole request again | `test_a_reordered_response_is_not_a_difference`, `test_a_reordered_response_reports_unchanged` | 9 | killed |
| 2 | `sf_claim` | `_requested_slots()` adds 1 per shape whatever `count` says | `test_the_same_shape_twice_is_not_one_of_it`, `test_the_same_shape_twice_reports_unchanged` | 7 | killed |
| 2b | `sf_claim` | `_requested_slots()` assigns instead of accumulating: a set, not a multiset, while `count` still expands | `test_two_identical_entries_are_two_holds` | 1 | killed |
| 3 | `sf_claim` | `_hold_slot()` reads `memory` and `disk` (the request's spelling) instead of `memory_mb` and `disk_gb` | `test_the_request_and_the_hold_spell_the_figures_differently` | 17 | killed |
| 4 | `sf_claim` | `_shape_slot()` uses `int(disk_gb)` rather than `int(disk_gb or 0)`, so an omitted disk is `None` | `test_an_omitted_disk_matches_a_hold_of_zero` | 1 | killed |
| 5 | `sf_claim` | `_hold_is_displaced()` always returns `False` | `test_a_displaced_hold_is_released_and_rebooked` | 3 | killed |
| 6 | `sf_claim` | `_plan_holds()` skips a hold with a non-empty `instance_uuid` | `test_a_consumed_hold_fills_its_slot` | 2 | killed |
| 7 | `sf_claim` | `_hold_plan()` reads an absent `shapes` as an empty list | `test_absent_shapes_leave_the_holds_alone` | 1 | killed |
| 8 | `sf_claim` | `CLAIM_VERBS` drops the three hold verbs | `test_a_client_without_the_hold_verbs_names_them` | 1 | killed |
| 11 | `sf_claim` | `_release_order()` no longer puts a consumed hold last | `test_a_surplus_releases_the_unconsumed_newest_first` | 1 | killed |
| 12 | `sf_claim` | `_apply_hold_plan()` books before it releases | `test_a_displaced_hold_is_given_back_before_its_replacement` | 5 | killed |
| 9 | `sf_instance` | `_create_accepts_hold()` always returns `True` | `test_a_client_without_hold_fails_clearly`, `test_hold_detection` | 2 | killed |
| 9b | `sf_instance` | the `hold=` refusal is no longer behind `and dirty` | `test_an_old_client_does_not_stop_a_play_which_makes_no_create` | 2 | killed |
| 10 | `sf_instance` | `'hold'` joins the single-string dirtiness loop (`placement`, `nvram_template`, `configdrive`, `namespace`) | `test_setting_a_hold_does_not_make_a_matching_instance_dirty`, `test_an_old_client_does_not_stop_a_play_which_makes_no_create` | 2 | killed |
| 13 | `sf_instance` | `instance_kwargs['hold']` is never set | `test_a_hold_is_carried_when_the_instance_is_dirty` | 3 | killed |

Nothing survived, so there is no test to go and write. Three
things the sweep settled are worth keeping.

**`D11`'s assertion needs three mutants, not one.** The step was
written expecting a single ordered-comparison mutant to fail both
the same-shape-twice and the reordered-response tests. It does
not, and that is right rather than a gap: an ordered comparison
which still expands `count` agrees with the multiset whenever the
server happens to list the holds in the order they were asked
for, which is exactly the same-shape-twice case. Ordering is
caught by mutant 1 and expansion by mutant 2, and mutant 2b
separates "a set" from "an unexpanded count" by way of
`test_two_identical_entries_are_two_holds`. All three failure
modes `D11` describes are therefore covered, by three tests
rather than two.

**Mutant 10 is confirmed.** Adding `'hold'` to the dirtiness loop
fails exactly two tests,
`test_setting_a_hold_does_not_make_a_matching_instance_dirty` and
`test_an_old_client_does_not_stop_a_play_which_makes_no_create`.
This is the mutant that matters most in the phase: the server does
not report a hold on an instance, so the comparison could never
match and every instance in the fleet would be deleted and
recreated on every run.

**The `hold=` probe has two claims and they are proved
separately.** Mutant 9 (the probe always says yes) is caught by
`test_a_client_without_hold_fails_clearly` and `test_hold_detection`,
not by the old-client test, because a clean instance makes no
create and never reaches the probe. What the old-client test
proves is the probe's *position* — behind `and dirty` — which is
mutant 9b. The sweep's first pass recorded mutant 9 as
`WRONG-TESTS` for aiming at the old-client test, and the
expectation was corrected rather than the mutant.

**`6d`'s first-24-keys positional assertion could not be mutated
here.** It lives in client-python, not this repository. It was
proved in the client pull request instead: inserting `cpu_held`
into the server's publication order there failed four tests,
including the positional one.

### The release-tracking issue

[#5251](https://github.com/shakenfist/shakenfist/issues/5251),
"Update the client version table when a release carries the hold
verbs". It names the file, the section and the table row whose
"Carried by" cell reads "No release yet", and it says plainly that
correcting that one cell is the whole change. It also records what
must *not* change with the release: the runtime probe, which starts
passing on its own, and its failure message, which makes no version
claim; and that the placement page's statement about `check_placement`
needing 0.8.5 is correct and about a different verb.

### Definition of done

Run in full after `6k`. Every item passed. Two are worth recording
because the result needs a sentence rather than a tick.

The grep for a false "unreleased" claim returns matches only inside
`docs/plans/`: this plan's own survey table, which quotes the old
wording as evidence of what it found, and the definition of done's
own grep string. Neither is a claim about the software, so the item
passes, but it passes by reading the hits rather than by the grep
being empty.

The `client-python@develop` grep returns the one centralised
statement, the one failure message, the test which asserts it — the
test's expected string is a substring of the live message, and its
four probe tests pass — and `docs/developer_guide/ci.md`, where it
is correct because the CI conductor really does install from the
branch. Plan files match as well, which is expected of a record.

Every statement of which client version carries which verb was read,
not just counted: the claim verbs read "0.8.4 or later" in the
version table, the scheduler guide, the capacity-refusals note and
the release notes, and nothing contradicts anything.

The master plan's `Merged` cell for this phase stays `—`. Both pull
requests are open, and the cell is filled at close-out, which is the
first commit of the phase after this one.
