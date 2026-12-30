# Bound the size of DatabaseService gRPC replies phase 1: audit and measure

## Prompt

Read the master plan
([PLAN-grpc-bounded-replies.md](PLAN-grpc-bounded-replies.md)) before
anything else, and in particular its Situation, its open questions Q1
to Q4, and the inventory of call sites it names for this phase. Then
read what this phase plan's survey found, because several of the
master plan's factual claims are wrong and one of its dependencies has
already landed in full.

The work is in three places. The histogram goes in the gRPC server in
`shakenfist/daemons/database/main.py`, beside the two interceptors
that are already wired into `grpc.server()`. The `repeated`-field
registry is derived from the generated protobuf descriptors in
`shakenfist/protos/database_pb2.py`, not from the text of
`protos/database.proto`. The caller classification is a reading task
over `shakenfist/mariadb.py`'s public list-returning wrappers and
their call sites, plus the twelve `DatabaseBackedObjectIterator`
subclasses in `shakenfist/baseobject.py` and the modules that
instantiate them.

`docs/developer_guide/coding_rules.md:441-477` carries the taxonomy
this phase has to turn into an inventory ("`or []` is a decision about
what a failed read means"). `docs/developer_guide/database_internals.md:518-547`
carries the nearest thing to a per-wrapper register that already
exists, and is the table this phase's output sits beside.

**Planning effort: high.** The master plan says phase 1 is "broad but
mechanical once its classification criteria are written down". The
criteria are the hard part and they are written down here; the
measurement hook also turns on a grpcio detail (where a server
interceptor can see a reply's serialised size without paying for a
second serialisation) that is cheap to get wrong and expensive to
notice.

**Review effort: high**, for step 1a only. The rest is reviewable by
reading tables against the code.

## Scope

**In:**

- A per-RPC reply-size histogram exported by sf-database, measured in
  a server interceptor at zero marginal serialisation cost, with a
  bucket layout chosen so that "would this have failed before the
  stopgap?" and "how close is this to the current cap?" are both
  directly readable.
- A registry of every `repeated` field reachable from a
  `DatabaseService` reply message, each with a disposition and a
  written reason, whose *completeness* is derived from the generated
  descriptors so a new field fails CI until it is registered.
- A classification of every production caller of a list-returning
  `mariadb.py` wrapper, and of every `DatabaseBackedObjectIterator`
  subclass call site, as iterate / complement / gate — recorded per
  wrapper, with each caller that is not plain iteration named.
- Unit coverage of the histogram end to end against a real gRPC
  server, including a deliberately oversized reply.
- The reply-size contract written up in
  `docs/developer_guide/database_internals.md`, and three stale or
  incomplete documentation claims corrected.

**Out:**

- **Any bound.** This phase measures and classifies. It changes no
  reply's size, adds no `page_size` to any RPC, and converts no
  caller. The one exception is that it registers the dispositions,
  which is a statement about the present, not a change to it.
- **The server-side send cap.** `grpc.max_send_message_length` is
  unset (`daemons/database/main.py:7688-7692`) and the master plan's
  Future work wants it. Setting it would turn a transport failure into
  a query failure, which is a behaviour change, and the right value is
  a phase 0 decision informed by this phase's histogram. Recorded, not
  done.
- **Lowering the client receive cap.** Phase 5's job. The survey found
  a constraint phase 5 does not yet know about and it is recorded in
  F10 below.
- **Fixing any of the call sites the classification finds wanting.**
  `Node.instances` returning `[]` on a failed read is a defect; so is
  `Node.external_view()`'s `or []`. This phase records them with a
  disposition. Phase 2 and phase 3 fix them. A classification pass
  that fixes what it finds stops being an inventory and becomes an
  unreviewable diff.
- **The caller-side enforcement test.** Phase 4's job. This phase
  builds the *field*-side ratchet, because the reader it needs is the
  same work either way; see D4 for why that line was drawn there.

## What the survey found

The master plan's Situation is sound in its argument and wrong in
several of its numbers. More importantly, the dependency it treats as
pending has landed, which narrows this phase and settles a question
phase 0 was going to have to decide.

### F1 — The scale is larger than the plan says, and the registry surface is smaller

The plan says 226 RPCs and 68 `repeated` fields. `protos/database.proto`
(3,711 lines, one service at `:7`) actually holds **245 RPCs** and
**104 `repeated` field declarations**. Neither figure is the thing
this phase owns, though. Walking the generated descriptors — 245
methods, 116 distinct reply message types — gives **73 top-level
`repeated` fields across 62 reply messages**, and **74** once the walk
goes transitive through non-repeated submessages (the one addition is
`OverbookedNode.dimensions`, reached via
`ReconcileSchedulerCapacityReply.overbooked_nodes`). None of the 73 is
a protobuf map field, so the count is clean.

So: 104 is the whole-file figure including requests, 73 is the reply
surface, 74 is the reply surface reached transitively, and 74 is the
registry size. The remaining 28 `repeated` declarations are in request
messages and 3 are in messages used in neither position. This was
re-derived in this session rather than taken from the survey, because
the registry's size is the thing step 1b is briefed against. The
counts have been corrected in the master plan.

### F2 — The pagination mechanism has already landed, in the exact shape the master plan specified

This is the finding that changes the phase. The master plan's
Dependencies section says
[PLAN-deleted-object-sweep.md](PLAN-deleted-object-sweep.md) phase 2
"adds `page_size` and `after_uuid` to `GetObjectsByStateRequest` and
`more_available` to its reply". It has: that plan is **Complete in
all five phases**, phase 2 merged at `dd5723c3db`, and the shape is

- `GetObjectsByStateRequest.page_size` (`protos/database.proto:897`)
  and `.after_uuid` (`:899`), `GetObjectsByStateReply.more_available`
  (`:905`). `page_size` 0 keeps the unbounded reply, so every other
  caller is unchanged.
- Keyset, not `OFFSET`: `_direct_get_objects_by_state_page()`
  (`mariadb.py:5335`) filters `object_uuid > after_uuid`, orders by
  `object_uuid`, and takes `LIMIT page_size + 1` so more-available is
  known without a second count (`:5364-5370`).
- A named tuple rather than a bare bool at the public layer:
  `ObjectsByStatePage(uuids, more_available)` (`:5324-5332`), with
  `None` still meaning a failed read.
- **The loop lives in the caller, not the wrapper.** `get_objects_by_state()`
  (`:5871`) is untouched and still unbounded; a separate
  `get_objects_by_state_page()` (`:5898`) sits beside it and refuses
  `page_size < 1` with a `ValueError` that names the unbounded
  accessor (`:5933-5936`). The cursor is a per-type dict in
  `daemons/cluster/scheduled_tasks.py` (`_DELETED_OBJECT_CURSOR`,
  advanced at `:1879-1890`, page size 500 at `:126`).
- A mixed-version rule the master plan never asked for and phase 3
  will need: an sf-database too old to know the paging fields drops
  them and answers with every match in no order, so a reply longer
  than `page_size` is returned **whole with `more_available=False`**
  rather than trimmed, because "trimming an unordered list would hand
  the caller a cursor that skips arbitrary rows"
  (`mariadb.py:5566-5574`, `:5589-5593`).

Q1's choice is therefore not open for the `Get*Uuids` family — it has
a working precedent in-tree with a rolling-upgrade story. Phase 1's
job narrows to measuring and classifying rather than gathering
evidence for a choice already made by example.

### F3 — There are two more pagination shapes in the tree, and they disagree about the more-available signal

`ListUnclaimedWorkQueueRows` is bounded by construction: `limit`
(`protos/database.proto:588`) and `more_available` (`:605`), with the
comment at `:585-588` citing #3638 by name, and a caller-side cap
`UNCLAIMED_REPORT_LIMIT = 20` (`scheduled_tasks.py:249`). That is
exactly phase 2's intended shape, already shipped once.

But `GetObjectEvents` (`limit`, `:831`, defaulted to 100 at
`mariadb.py:7928-7929`, reaching 1000), `Dequeue` (`limit`, `:495`)
and `GetRecentTerminalOpStatesForTarget` (`limit`, `:2730`) all carry
a plain cap with **no more-available signal at all**. `GetObjectEvents`
is the RPC that failed most often in #3638. A caller cannot tell a
full page from an exhausted one, which is precisely the confusion the
master plan's mission statement says must be impossible. The
disposition vocabulary in D3 has to be able to say this, and does:
these are `capped`, not `bounded`.

### F4 — #3638 is closed, there were five occurrences not two, and the growth rate is measured

The issue the plan is built on reads **CLOSED as completed**, closed
2026-08-17 by PR #3786 (`c56d86c538`, "Raise gRPC receive cap; make GC
read failures loud"). That is the stopgap, not a fix, and the plan's
own Situation says so — but the issue's state does not, and it is one
`gh issue view` away from being read as solved. The master plan now
says the issue is closed and why.

Its comments record **five** failures, not the two the plan names, and
the three it omits all post-date the ones it cites: 2026-08-04 at
4,419,628 bytes, then 2026-08-16 07:32 at 7,081,756 and 14:04 at
7,166,876, all on `GetObjectsByState(node_inst_op)`. That is **~60%
growth in twelve days** on one RPC, which is the ratchet the plan
describes, measured rather than argued.

**Nothing is recorded anywhere about whether the 32MiB cap has been
crossed since.** 38 in-repo references to `RESOURCE_EXHAUSTED` are all
the stopgap's own code, tests injecting the status, or documentation
of the known cases; three post-August commits reference it, each
hardening a different caller rather than reporting a new occurrence.
This phase's histogram is the instrument built to answer that
question, and until it answers, the honest framing of the plan is
latent exposure rather than active outage.

### F5 — The measurement hook already exists; it needs one more interceptor, not 245 edits

`grpc.server()` at `daemons/database/main.py:7685-7693` is already
constructed with `interceptors=[_CallerMetricsInterceptor(), _CallRefInterceptor()]`.
`_CallerMetricsInterceptor` (`:7182`) cannot see a reply — it never
wraps the behaviour. `_CallRefInterceptor` (`:7140`) does wrap it, and
in doing so passes `response_serializer=handler.response_serializer`
through by name (`:7174-7177`). That is the seam: a wrapper around the
response serialiser sees the exact bytes the framework was going to
produce anyway, so the measurement costs one `len()`.

Its docstring also records the constraint that forced that shape —
`intercept_service` runs on the server's event-dispatch thread rather
than a pool thread — and confirms that **of DatabaseService, no
handler is anything but unary-unary**, so one interceptor covers all
245. `grep -c '^    def [A-Z]' daemons/database/main.py` is 245,
matching the RPC count exactly.

`grep 'Histogram(' daemons/database/main.py` returns **zero**: there
is no histogram in that daemon at all. The whole metric inventory is
`DATABASE_REQUESTS` (`:7062`, labels `operation` / `caller_daemon` /
`caller_task`), an unlabelled per-operation counter built in a loop
(`:7442-7446`), and an unlabelled `database_events_rows` gauge
(`:7447-7450`), all on the default registry, served from
`MARIADB_GATEWAY_METRICS_PORT` (default 13006, `config.py:1309-1312`)
bound to the mesh IP (`:7456`). The only histogram in the database
path anywhere is client-side: `DATABASE_CLIENT_RPC_SECONDS`
(`mariadb.py:166-172`), and its bucket set is the only one to copy
from.

Cardinality discipline there is strict and documented: `_caller_from_metadata`
(`:7081-7096`) allowlists against `KNOWN_CALLERS` because "an
unfiltered label here is an unbounded prometheus cardinality leak".
D2 is written against that.

### F6 — A real-gRPC-server test harness already exists, so the unit half of the coverage is cheap

`shakenfist/tests/test_database_call_ref.py:156-209`
(`CallRefOverARealServerTestCase`) stands up `grpc.server()` with the
real interceptor, registers a generic handler on
`shakenfist.protos.DatabaseService`, binds `127.0.0.1:0`, and drives
it over a loopback channel with `('grpc.enable_http_proxy', 0)`. Its
docstring says why a mocked continuation cannot substitute.
`test_database_health_integration.py:54` does the same for health.

So a deliberately oversized reply, and a cap set low for the test, are
both available in the unit suite without a cluster. The master plan's
deferred-coverage note said phase 1 would be "the first point at which
a deliberately oversized reply can be produced as a test fixture
rather than as an outage" — correct, and the harness is already
written. Nothing in the tree currently builds a large gRPC reply;
`RESOURCE_EXHAUSTED` is always injected as a *status*
(`test_database_unavailable.py:180` and seven more), never produced.

The functional half is as bad as the plan says: `grep -rl 'fault_inject|chaos'`
over `shakenfist/` and `deploy/` finds nothing. See D7.

### F7 — Two enforced registries already exist on this service, and one is a much closer model than the plan's chosen precedent

The master plan points phase 4 at `STRUCTURED_PARAMETERS`
(`tests/external_api/test_openapi_spec.py:110`), whose completeness is
derived from the published OpenAPI spec. Since the plan was written,
issue **#5186** ("50 database servicer handlers answer an OK status
with a reply that cannot say the call failed", closed 2026-12-08)
produced `SILENT_FAILURE_ARMS`
(`tests/test_database_servicer_silent_failures.py:56`) — a 46-entry
`dict[str, str]` keyed by handler name, each value a reason that must
begin `fail-safe` or `unconverted`, with completeness derived by
AST-walking `daemons/database/main.py` and **four** tests: the set
cannot grow, an entry must be deleted once its RPC is fixed, every
entry must give a reason, and a negative control proving the reader
finds anything at all.

That is the same service, keyed the same way, with a per-entry
disposition, and it derives from source rather than from a published
artefact. It is the pattern, and D3 copies it. Its own docstring
(`:28-31`) says it followed `STRUCTURED_PARAMETERS`, so this is one
step further down the same lineage rather than a departure.

It also already registers `GetObjectEvents` as "unconverted: an empty
list reads as an object with no event history" (`:133`), which means
the master plan's Future-work deferral on that RPC is machine-tracked
and will fail CI if someone fixes it without deleting the entry. The
master plan now records that overlap.

A third pattern is worth naming because Q3 may want it:
`shakenfist/data/database_load_budget.yaml` is 1,290 lines of shipped
YAML carrying *measured* numbers with a `_doc` block recording
derivation method, window and sample count, generated by
`tools/derive-database-load-budget.py` and read by 15 modules. If the
bound turns out to be per-RPC and numeric, that is where the numbers
belong — not in a test file. Its header rule applies directly: "DO NOT
hand-edit levels to make a check pass. A budget that tracks whatever
the code currently does is not a budget."

### F8 — The caller enumeration is mechanical and smaller than "every caller" implies

`mariadb.py` is 35,430 lines with 253 `_direct_*`, 250 `_grpc_*` and
268 public functions. Of the public ones, **59 are annotated to return
a `list`**, 58 excluding `ensure_schema`. Every one routes through
`_use_database_service()` to a `_grpc_*` / `_direct_*` pair, so the
surface is enumerable by symbol with no hand reading.

Those 58 wrappers have **106 production call sites** across 46 of them
(12 are called only from within `mariadb.py` or the servicer), plus
119 test call sites. The heaviest are `get_references_from` (10),
`get_objects_by_state` (9), `get_references_to` (7); the tail is one
or two each.

The iterator layer is a separate multiplier: `_find()` is one call
site to `get_objects_by_state` but fans out to twelve subclasses whose
production call sites total **53** — `Nodes` 16, `Instances` 9,
`Networks` 7, `Artifacts` 6, `Namespaces` 5, and a tail. Each needs
classifying individually, because the iterate-versus-complement
property belongs to the caller and not to the iterator, which is
`baseobject.py:1356-1358`'s own point.

So the judgement work is ~160 call sites of reading. That sizes the
step table at three classification steps split by subsystem, not one.

Separately enumerable, and useful to phase 2: `mariadb.py` has **244**
`except OperationalError as e:` handlers, of which **36 return `[]`**
and 43 return `None`. The 36 are the list-shaped per-reply failure
sites, and `get_all_states_for_type()` (`:5998`) is the only *public*
one among them.

### F9 — Most of the inventory the master plan names is unchanged, and three items in it are wrong

Verified unchanged and as described: `_direct_get_expired_blob_uuids()`
(`mariadb.py:11959`, `return []` at `:12003-12006`) and
`_direct_get_stale_transcoded_blob_uuids()` (`:12010`, `:12075-12079`);
`Node.instances` (`node.py:907-924`, calling the *tolerant*
`get_references_from()` whose `or []` is at `mariadb.py:10903`, with
no `None` check); `DatabaseBackedObjectIterator._find()`
(`baseobject.py:1329`, `DatabaseUnavailable` propagating,
`uuids is None` → bare `return` at `:1349-1360`);
`_direct_get_node_daemon_state()` (`:13102`) and `Node.get_daemon_state()`
(`node.py:819`); `get_registered_daemons()` (`node.py:621`) returning
`None`, which is the shape to copy; `in_service_fqdn_by_mesh_ip()`
(`node.py:1065`) with `Blob.incomplete_healthy_locations`
(`blob.py:455`, `:473-475`) and `request_replication()`
(`blob.py:1034-1036`, `:1068-1070`); `_read_departing_node_holds()`
(`mariadb.py:28377`, no `LIMIT` at `:28431-28435`); and
`_grpc_get_object_events()` (`:7896`, `return []` at `:7938-7947`)
with exactly two production callers, `external_api/base.py:3679` and
`node_health.py:197`.

Three corrections, all now made in the master plan:

- **There is no `Blobs()` iterator.** The plan says catching
  `DatabaseUnavailable` in `_find()` "would rebuild the #3638 hazard
  … in every `Blobs()`, `IPAMs()` and `AgentOperations()` caller".
  `blob.py` imports only `DatabaseBackedObject` and
  `…WithOperations`; no `class Blobs` exists anywhere. The twelve
  real subclasses are `Nodes`, `Instances`, `Networks`,
  `NetworkInterfaces`, `Artifacts`, `IPAMs`, `AgentOperations`,
  `Namespaces`, `NamespaceKeys`, `NamespaceClaims`, `MappingRules`,
  `TrustedIssuers`. `Nodes` (`node.py:1042`) overrides only
  `_resolve_prefilter_to_states()`, so it uses the default `_find()`
  — which is exactly why `in_service_fqdn_by_mesh_ip()` is exposed.
- **`ReconcileSchedulerCapacityReply` carries three unbounded lists,
  not two.** Besides `replaced_holds` (`:3052`) and `displaced_holds`
  (`:3053`) it has gained `repeated OverbookedNode overbooked_nodes = 9`
  (`:3057`), one entry per over-limit node and so cluster-sized. The
  plan does not name it.
- **`Node.external_view()` is at `node.py:581`, not 604.** The plan
  cited the defect's line and called it the function's line; `:604` is
  indeed the `or []`, and `:605-607` is where every `VALID_DAEMONS`
  entry becomes `None`. Line references for `_grpc_call` (`:938`),
  `_get_database_stub` (`:874`), the `GetNodeDaemonState` hop
  (`main.py:2988-2990`) and the `GetAllNodeDaemonStates` flatten
  (`:3018-3019`) have all drifted by one to three lines and are
  corrected.

### F10 — Two constraints the later phases do not know about

**Phase 5 cannot lower the cap without moving a test.**
`tests/test_grpc_channel.py:99-119` pins
`grpc.max_receive_message_length` to the *band* `16MiB <= cap <= 64MiB`
rather than to a constant. Q4 contemplates taking it below the 4MiB
default, which that test refuses. Recorded in the master plan's Q4 so
phase 5 does not discover it in CI.

**The watchdog counterweight has softened.** The master plan's "a read
that becomes N round trips has an N-times-larger worst case" risk is
now generically mitigated: `_grpc_call` pets the systemd watchdog
between attempts (`mariadb.py:920-934`, issue 3789), so the longest
unpetted stretch is one attempt's deadline plus one backoff sleep, not
the whole retry budget. A client-side pagination loop is still N
budgets of wall time, but it no longer SIGABRTs a daemon main loop.
That materially weakens Q1's argument against looping in the wrapper —
though F2 shows the question was settled the other way regardless.

### F11 — One success criterion is already met, and three documentation claims are wrong

`docs/operator_guide/database.md:1545-1575` already documents
`cluster_sweep_work_list_failure_streak`, its labels, the leader-only
publication, the "no samples is healthy" warning and the sample alert
`max by (sweep, object_type) (cluster_sweep_work_list_failure_streak) > 2`.
The master plan lists that as a success criterion still to be met; it
is done. Its documented label list names four sweeps and **omits
`unclaimed_work_items`**, which the code emits
(`scheduled_tasks.py:1070`) and which the same page mentions
separately at `:1251`.

`docs/developer_guide/database_internals.md:698-700` says "All object
iterators handle this by falling back to unfiltered scans, ensuring
that such failures do not silently drop objects from iteration
results". That is **false** against `baseobject.py:1349-1360`, which
returns an empty iteration. The next sentence (`:702`) is correct
about `DatabaseUnavailable`, which is probably how the error survived.

The claim that "every channel comes from `make_database_channel()`"
is true of DatabaseService channels but two further callers build a
`HealthStub` (`external_api/health.py:79`, `client/ctl.py:602`).
Neither reads list-shaped data, so neither is in scope, but the
sentence should say "of DatabaseService".

### What the survey did not find

No open issue mentions `RESOURCE_EXHAUSTED`, reply size, or unbounded
replies. OpenTelemetry has **not** landed and has no plan file —
`grep -i opentelemetry` over `*.py` finds zero imports, zero config
options and no dependency in `pyproject.toml`; every hit is
aspirational prose, including `docs/operator_guide/logging.md:59-61`,
which reads out of context as though SF already has it. So the master
plan's fallback applies and the histogram stands alone.
`shakenfist/database.py` is indeed deleted. No reply-size or per-RPC
size metric exists anywhere to extend. #1974 (open since 2023) wants
REST-side `limit`/`offset` pagination on the artifact listing and is
arguably the user-facing half of this plan, but it is not a dependency.

## Decisions

**D1. The histogram is measured by wrapping the response serialiser in
a new server interceptor, not by `ByteSize()` and not in the
servicers.** Three options exist (F5). `SerializeToString()` in an
interceptor is a second full serialisation — for a 6.9MB
`GetObjectEvents` reply that is a second 6.9MB buffer on a 64-thread
pool, and it is the one option whose cost is worst exactly where the
measurement matters most. `.ByteSize()` is one native size pass with
no buffer, cheaper, but still scales with reply size. Wrapping
`handler.response_serializer` and taking `len()` of the bytes the
framework was going to produce anyway costs nothing that was not
already being spent, and the seam is already open because
`_CallRefInterceptor` passes that callable through by name
(`main.py:7174-7177`).

The new interceptor goes **last** in the `interceptors=[...]` list, so
it is innermost and wraps the real handler's serialiser before
`_CallRefInterceptor` passes it through. Placed first it would still
work today, but it would then depend on what the interceptors above it
choose to forward, including `_CallRefInterceptor`'s
`except Exception: return handler` escape. Innermost is the position
that does not depend on anyone else's behaviour.

**D2. One histogram, labelled by `operation` only, with boundaries at
the two caps.** Labelling by `caller_daemon` as well would multiply
the series count by `len(KNOWN_CALLERS)` for a question nobody is
asking: the size of a reply is a property of the result set, not of
who asked for it. `operation` reuses `_method_to_operation()`
(`main.py:7070-7079`) so the label values match `database_requests_total`
exactly and the two can be joined.

Buckets, in bytes:

```
256, 1Ki, 4Ki, 16Ki, 64Ki, 256Ki, 1Mi, 4Mi, 8Mi, 16Mi, 32Mi
```

Eleven boundaries plus `+Inf`. Two of them are chosen rather than
geometric: **4Mi is the pre-stopgap default**, so the count above it
is "replies that would have failed before PR #3786", and **32Mi is the
current cap**, so the count above it is "replies failing right now".
That makes F4's unanswered question — has anything crossed 32MiB since
August — a single Prometheus query rather than a log grep. The
geometric run below 1Mi is there because the overwhelming majority of
replies are small and a histogram that cannot resolve them tells us
nothing about where the distribution actually sits, which is what Q3
needs.

Worst case is 245 operations × 14 series, but prometheus_client
creates children lazily, so the real count is the set of RPCs a given
daemon actually serves.

**D3. The registry is keyed `MessageName.field_name` and carries a
four-term disposition, following `SILENT_FAILURE_ARMS`.** Not
`STRUCTURED_PARAMETERS`, for the reasons in F7: the silent-failures
registry is the same service, keyed the same way, derives completeness
from source rather than from a published artefact, and already carries
a per-entry disposition. The vocabulary:

| Disposition | Means |
|---|---|
| `bounded` | A request field caps it *and* the reply carries a more-available signal, so a caller can tell a page from the end. `GetObjectsByStateReply.object_uuids`, `ListUnclaimedWorkQueueRowsReply.rows`. |
| `capped` | A request field caps it and the reply carries **no** more-available signal, so a full page is indistinguishable from an exhausted one. `GetObjectEventsReply`, `DequeueReply`, `GetRecentTerminalOpStatesForTargetReply`. |
| `inherent` | Structurally small, with the reason naming what caps it — one row per daemon, one per `VALID_DAEMONS` entry, one per interface on an instance. Not "it is small in practice". |
| `unbounded` | Known exposure, not yet addressed. The reason must name the phase or issue that will address it. |

`capped` is a term the master plan does not have and F3 shows it
needs: three RPCs sit in exactly that state and calling them `bounded`
would hide the defect the mission statement is about. These four are
also the backlog vocabulary — phase 4's ratchet is "`unbounded` and
`capped` may not grow", and the plan's completion is "no entry reads
`unbounded`".

**D4. The field registry gets its completeness ratchet now, in this
phase, rather than in phase 4.** The master plan puts enforcement in
phase 4. Taking it forward is the decision in this plan a reviewer is
most likely to argue with, so the argument: the reader is the
expensive half and this phase has to write it anyway to produce the
74-entry inventory at all. Once the reader exists, the ratchet is
roughly thirty lines. Against that, a 74-entry hand-written registry
with no test is precisely the artefact that rots — and the precedent
this registry copies says so in its own test name,
`test_no_registered_handler_has_been_converted`, which exists because
"the registry cannot rot into a list of problems that were fixed years
ago". Between this phase and phase 4 sit phases 2 and 3, both of which
change reply shapes. Leaving the registry unenforced across exactly
the two phases that will edit it is the worst available moment for it
to be unenforced.

What this leaves phase 4 is the *caller*-side enforcement, which is
the harder half and the one that needs the taxonomy settled. Phase 4's
row is not rewritten here — a phase re-scopes itself when it is
planned, against what is then true — but its scope has shrunk and this
plan says so.

**D5. Completeness is derived from the generated descriptors, not by
parsing `protos/database.proto`.** A text parse is easier to read and
is what a reviewer will expect. It is also wrong in three ways the
descriptor is right: the descriptor says authoritatively which
messages are reply types (116 of them, versus every message in the
file), it resolves submessages so the walk can be transitive, and it
cannot drift from the generated code the server actually runs, because
`tox -e genprotos` regenerates both together. The transitive walk is
what finds `OverbookedNode.dimensions`, which a top-level-only reading
of the proto text misses.

One concrete gotcha for the implementer, found while sizing this:
protobuf is pinned at 7.37.0 (`pyproject.toml:115`), where
`FieldDescriptor.label` **no longer exists**. Use `field.is_repeated`.
A map field would also report `is_repeated`, so the reader must
exclude `field.message_type.GetOptions().map_entry` — today none of the
73 is a map, and the exclusion is there so that adding one does not
silently enter the registry as a list.

**D6. The caller classification is recorded per wrapper, not per call
site, with every non-iterating caller named.** 160 rows is not a table
anyone reads. Keying by wrapper gives 58 rows, and the interesting
content — which callers complement or gate rather than iterate — lives
in the row that owns them. A wrapper all of whose callers iterate gets
one row and no names; a wrapper with one gating caller names that
caller, its file and line, and what the gate decides. That compression
is safe only because the classification work still reads all 160
sites, which is why the step briefs say so explicitly and why the
definition of done counts sites rather than rows.

It lives in `docs/developer_guide/database_internals.md`, beside the
existing "Wrappers whose absent answer is authoritative" table
(`:518-547`), following the precedent of
`test_mariadb_rpc_error_clauses.py`: the machine-checkable part in the
test, the long prose reasons in the docs with the code carrying a
pointer.

**D7. Functional coverage is declined, with a reason, and the unit
coverage is delivered in full.** The master plan's deferred-coverage
section expects the functional half here. F6 found the unit harness
already written and the fault-injection surface still absent — `grep -rl 'fault_inject|chaos'`
finds nothing across `shakenfist/` and `deploy/`. Building a
fault-injection surface for `deploy/shakenfist_ci` is its own change,
not a rider on an audit. What makes declining defensible rather than
convenient is that there is nothing yet to test functionally: no RPC
in this phase gains a bound, so there is no multi-page read for a
functional test to walk. Phase 3 creates the first one and is where
the functional test belongs. Recorded in the master plan's Future
work.

**D8. This phase states what the histogram must be able to answer, and
decides nothing about the bound.** Q3 asks whether the bound is global
or per-RPC. That is phase 0's, and answering it here from a histogram
that has not yet run would repeat the mistake the 4MiB default
represents. What this phase owes phase 0 is a histogram that can
distinguish the three cases: a long flat tail across many RPCs (one
global budget suffices), a tail concentrated in a handful (per-RPC
budgets), or a tail that grows monotonically on one RPC (the ratchet,
which needs bounding before budgeting). D2's buckets are chosen to
make all three legible.

## Step plan

Steps run in sequence. 1c, 1d and 1e all append to one table in
`database_internals.md` and must not be run in parallel.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | **Add a per-RPC reply-size histogram to sf-database, measured by wrapping the response serialiser in a new server interceptor.** In `shakenfist/daemons/database/main.py`, add `REPLY_BYTES = Histogram('database_reply_bytes', <help>, ['operation'], buckets=(256, 1024, 4096, 16384, 65536, 262144, 1048576, 4194304, 8388608, 16777216, 33554432))` beside `DATABASE_REQUESTS` at `:7062-7066`; `Histogram` is not yet imported, the import block is `:25-27`. Write the help string to say the boundaries at 4Mi and 32Mi are the pre-stopgap default and the current client cap respectively, and why. Then add `class _ReplySizeInterceptor(grpc.ServerInterceptor)` modelled closely on `_CallRefInterceptor` (`:7140-7179`) — read it first, including its docstring, which explains why it wraps the handler's behaviour rather than acting in `intercept_service`. Your interceptor wraps `handler.response_serializer` instead: take the handler from `continuation()`, skip and return it untouched if `handler_call_details.method` starts with `/grpc.health.v1.Health/` (as `_CallerMetricsInterceptor` does at `:7196`) or if `handler.request_streaming or handler.response_streaming or handler.unary_unary is None`, then return `grpc.unary_unary_rpc_method_handler(handler.unary_unary, request_deserializer=handler.request_deserializer, response_serializer=<wrapper>)` where the wrapper calls the original serialiser, observes `len(result)` into `REPLY_BYTES.labels(operation=_method_to_operation(handler_call_details.method))`, and returns the bytes. Reuse `_method_to_operation` (`:7070`) — do not write a second name mapper. Wrap the whole body in `try/except Exception: return handler` and the observation itself in `try/except Exception: pass`, matching the best-effort posture both existing interceptors document. Register it **last** in the `interceptors=[...]` list at `:7687` so it is innermost; a comment must say why that position is load-bearing. Then write `shakenfist/tests/test_database_reply_size.py` using the real-server harness at `tests/test_database_call_ref.py:156-209` as the template — copy its `grpc.server` + `add_generic_rpc_handlers` + `add_insecure_port('127.0.0.1:0')` + `('grpc.enable_http_proxy', 0)` shape. Cover: (i) a small reply records a sample in the expected bucket; (ii) a deliberately oversized reply — build one, do not inject a status — records in the `+Inf` or 32Mi bucket, and verify the client receiving it with a low `grpc.max_receive_message_length` fails while **the server still recorded the size**, which is the whole point of measuring server-side; (iii) a health RPC records nothing; (iv) a handler that sets a non-OK status still records whatever was serialised, or, if grpcio skips serialisation in that case, assert the actual behaviour and write a comment stating it — find out which rather than assuming. Read the metric with `REPLY_BYTES.collect()` rather than scraping. Do not touch the servicers. |
| 1b | high | opus | none | **Build the `repeated`-reply-field registry and its completeness ratchet.** Create `shakenfist/tests/test_database_reply_bounds.py`, modelled closely on `shakenfist/tests/test_database_servicer_silent_failures.py` — read that file in full first, including its docstring at `:28-31` and all four of its tests (`:228`, `:245`, `:258`, `:272`); you are reproducing its structure with a different reader. Module-level `REPLY_FIELD_BOUNDS: dict[str, str]`, keys `'MessageName.field_name'`, values a reason string that must begin with one of `bounded:`, `capped:`, `inherent:` or `unbounded:` — the four dispositions are defined in D3 of `docs/plans/PLAN-grpc-bounded-replies-phase-01-audit.md`; read it. The reader walks the **generated descriptors**, not the proto text: `from shakenfist.protos import database_pb2`, `database_pb2.DESCRIPTOR.services_by_name['DatabaseService']`, collect `method.output_type` for all 245 methods (116 distinct), then walk each reply message transitively through `field.message_type`, guarding against recursion with a visited set of `full_name`. A field counts when `field.is_repeated` — **`FieldDescriptor.label` does not exist in protobuf 7.37.0, which is what `pyproject.toml:115` pins** — and is excluded when it is a map, i.e. `field.message_type is not None and field.message_type.GetOptions().map_entry`. The walk must find exactly 74 fields today: 73 on reply messages plus `OverbookedNode.dimensions`, reached via `ReconcileSchedulerCapacityReply.overbooked_nodes`. Four tests: no unregistered field; no registered field that the walk no longer finds; every entry's reason carries a known disposition prefix; and a negative control asserting the walker finds a substantial number of fields, so a reader that silently matched nothing cannot make the others pass. Then populate all 74 entries. Most are `inherent` and the reason must name what caps the set — "one row per daemon in VALID_DAEMONS", "one per interface on an instance" — never "small in practice". `bounded`: `GetObjectsByStateReply.object_uuids` (page_size + more_available, see `protos/database.proto:888-906`) and `ListUnclaimedWorkQueueRowsReply.rows` (`:588`, `:605`). `capped`: the reply fields of `GetObjectEvents` (`:831`), `Dequeue` (`:495`) and `GetRecentTerminalOpStatesForTarget` (`:2730`) — a limit with no more-available signal. `unbounded` must name the issue -- a plan phase cannot be cited in code, the "nothing cites plan phases, decisions or steps" hook rejects it -- and includes at least `GetDisplacedNamespaceClaimHoldsReply.holds` (`:3680`), `ReconcileSchedulerCapacityReply.replaced_holds` (`:3052`), `.displaced_holds` (`:3053`) and `.overbooked_nodes` (`:3057`). Where a disposition is not obvious from the proto, read the servicer in `daemons/database/main.py` and the client wrapper in `mariadb.py` before writing the reason. Do not change any proto or any reply. |
| 1c | high | opus | none | **Classify the sweep and cleaner callers.** The first of three passes building the caller taxonomy; read D6 and F8 of this phase plan first, and `docs/developer_guide/coding_rules.md:441-477`, which is the rule you are turning into an inventory. Scope: every production call site, in `shakenfist/daemons/cluster/` and `shakenfist/daemons/cleaner/`, of the 58 public list-returning wrappers in `mariadb.py` (enumerate them by their `-> list[...]` return annotation; do not work from a hand-written list). For each site decide **iterate**, **complement** or **gate**, in the sense `coding_rules.md` defines: iterate means a short list costs a skipped pass, complement means the list names what to *keep* so absence is an instruction to act, gate means a decision branches on the list's contents or length. Create the table "Reply fields and their callers" in `docs/developer_guide/database_internals.md`, placed immediately after the existing "Wrappers whose absent answer is authoritative" table at `:518-547` and matching its column style; one row per wrapper, naming each non-iterating caller with `file:line` and what it decides. The known-interesting ones in this subsystem, which must each appear with a verdict: `get_active_blob_uuids()` and `get_node_blob_uuids()` (both now raise, and the cleaner's deletion test is an OR over both lists); `_direct_get_expired_blob_uuids()` (`mariadb.py:11959`) and `_direct_get_stale_transcoded_blob_uuids()` (`:12010`), both still `except OperationalError: return []` and both consumed by `_cluster_wide_cleanup()`; the five `_sweep_work_list()` / `_sweep_work_page()` label values at `scheduled_tasks.py:696`, `:942`, `:1868`, `:2367`, `:1070`. Record a verdict for every site you read even when it is plain iteration — the count is a definition-of-done item. Change no code. |
| 1d | high | opus | none | **Classify the API, client and remaining-daemon callers.** Second of three; same instructions, same table, append only — 1c created it, do not restructure it. Scope: production call sites of the same 58 wrappers in `shakenfist/external_api/`, `shakenfist/client/`, `shakenfist/daemons/queues/`, `shakenfist/daemons/network/`, `shakenfist/daemons/resources/`, and anything under `shakenfist/` not covered by 1c or 1e. Must appear with a verdict: `Node.external_view()` (`node.py:581`, the `or []` at `:604`, rendering every `VALID_DAEMONS` entry as `None` at `:605-607` — this reaches the REST API and `sf-ctl`, so say what a reader of that output concludes); `get_registered_daemons()` (`node.py:621`) and `get_degraded_daemons()` (`:829`), both returning `None`, which is the shape the others should copy; `Node.get_daemon_state()` (`:819`) turning `None` into `State(value=None, update_time=0)`; and `_grpc_get_object_events()`'s two callers, `external_api/base.py:3679` and `node_health.py:197`. Note where a verdict differs from what `mariadb.py`'s own docstring for that wrapper claims — `get_references_from()`'s docstring at `mariadb.py:10880-10903` names four callers the `or []` is "only safe because" they iterate, and the master plan says one of them is wrong. Change no code. |
| 1e | high | opus | none | **Classify the object-iterator call sites.** Third of three; same table, append only. Scope: the twelve `DatabaseBackedObjectIterator` subclasses — `Nodes` (`node.py:1042`), `Instances` (`instance.py:4215`), `Networks`, `NetworkInterfaces`, `Artifacts`, `IPAMs` (`ipam.py:471`), `AgentOperations` (`operations/agentoperation.py:897`), `Namespaces`, `NamespaceKeys`, `NamespaceClaims`, `MappingRules`, `TrustedIssuers` — and all 53 of their production call sites (`Nodes` 16, `Instances` 9, `Networks` 7, `Artifacts` 6, `Namespaces` 5, and a tail of one to three). Read `DatabaseBackedObjectIterator._find()` (`baseobject.py:1329`) and its comment at `:1349-1360` first: `DatabaseUnavailable` propagates deliberately, but a `None` from the per-reply failure shape truncates to an empty iteration, and the comment's own point is that iterate-versus-complement is a property of the caller. Classify each of the 53 individually. The known exception is `node.in_service_fqdn_by_mesh_ip()` (`node.py:1065`, returning a membership map built from `Nodes([], prefilter='active')` at `:1076`), consumed by `Blob.incomplete_healthy_locations` (`blob.py:455`, missing key read as out-of-service at `:473-475`) and by `request_replication()`'s give-up guard (`blob.py:1034-1036`, `:1068-1070`) — say for each what an empty iteration asserts. Also give a verdict on `Node.instances` (`node.py:907-924`), which the master plan calls "the one to look at hardest". Five subclasses override `_find()` (`namespace_key.py:651`, `artifact.py:972`, `instance.py:4233`, `network/network.py:1341`, `network/interface.py:407`); note where an override changes the failure shape. Change no code. |
| 1f | medium | sonnet | none | **Write the reply-size contract and correct three documentation claims.** In `docs/developer_guide/database_internals.md`: add a "Reply size" section covering the four dispositions from D3 of the phase plan, the registry's location and its ratchet, the `database_reply_bytes` histogram with its label and why 4Mi and 32Mi are boundaries, and the fact that `page_size`/`after_uuid`/`more_available` on `GetObjectsByState` is the worked pagination precedent (`protos/database.proto:888-906`), including its mixed-version rule — an old server's unordered over-long reply is returned whole with `more_available=False` rather than trimmed (`mariadb.py:5566-5574`). Then fix: (1) `:698-700`, which claims "All object iterators handle this by falling back to unfiltered scans, ensuring that such failures do not silently drop objects from iteration results" — false against `baseobject.py:1349-1360`, which returns an empty iteration; rewrite the sentence, do not append a correction to it, and keep `:702`'s correct `DatabaseUnavailable` statement. (2) The "every channel comes from `make_database_channel()`" claim, which should say "every *DatabaseService* channel" — `external_api/health.py:79` and `client/ctl.py:602` build a `HealthStub` from the same factory. (3) In `docs/operator_guide/database.md:1546-1548`, add the missing `unclaimed_work_items` sweep label, which the code emits at `scheduled_tasks.py:1070` and which the same page already mentions at `:1251`. Finally add the new histogram to the operator guide's metric list beside the existing sf-database metrics, with a sample query for "replies above the pre-stopgap 4MiB default". `ARCHITECTURE.md` and `AGENTS.md` need **no** change — the reply-size contract is subsystem detail that belongs in `database_internals.md`, and neither file currently says anything about reply bounds. State that in the commit message so a reviewer does not read the omission as an oversight. |

## Risks and mitigations

- **Wrapping the response serialiser changes the bytes on the wire if
  the wrapper is wrong.** The serialiser's return value *is* the
  message; a wrapper that returns the wrong thing corrupts every reply
  from the tier. *Mitigation:* step 1a's test drives a real server
  over a real channel and asserts the client deserialises what the
  handler returned, not merely that a metric moved. The management
  session reads the wrapper's `return` statement specifically. This is
  the one step whose review effort is high.
- **A non-OK reply may never reach the serialiser, making the metric
  silently incomplete for exactly the failures we care about.** grpcio
  may skip serialisation when a handler sets a non-OK code.
  *Mitigation:* 1a's brief requires the implementer to find out which
  and assert the real behaviour with a comment, rather than assume.
  The management session checks that the test asserts an observed
  behaviour rather than a hoped-for one.
- **245 operations × 14 buckets is a cardinality claim, not a
  measurement.** *Mitigation:* prometheus_client creates children
  lazily, so the series count is the set of RPCs actually served, and
  D2 drops the `caller_daemon` label that would multiply it. The
  management session checks the label set is `['operation']` and
  nothing more; the operator guide entry in 1f states the worst case so
  an operator can size scrape storage.
- **A hand-populated 74-entry registry is only as good as the reasons
  in it, and `inherent` is the disposition that invites laziness.** A
  reason reading "small in practice" is a guess wearing a disposition.
  *Mitigation:* 1b's brief forbids that phrasing and requires each
  `inherent` reason to name the structural cap. The management session
  spot-checks ten `inherent` entries against the servicer, and any
  whose cap is "however many rows the cluster has" is reclassified
  `unbounded`.
- **Three sequential classification steps appending to one table will
  drift in style and verdict standard.** *Mitigation:* 1c creates the
  table and 1d and 1e are told to append without restructuring; the
  management session re-reads the whole table after 1e and normalises
  it rather than asking a fourth sub-agent to.
- **The classification compresses 160 call sites into 58 rows, so an
  unread site is invisible.** *Mitigation:* the definition of done
  counts sites, not rows, and each step reports its site count; the
  totals must reconcile to 106 wrapper sites plus 53 iterator sites.
  A step reporting fewer has skipped something.
- **Taking phase 4's ratchet forward (D4) could leave phase 4 with
  too little to be worth a phase.** *Mitigation:* phase 4 still owns
  caller-side enforcement, which is the harder half; if it turns out
  to be thin when planned, it merges into phase 5 rather than being
  padded. Recorded here so the decision is visible then.

## Definition of done

Each item is checkable; the command is given where there is one.

- [ ] `database_reply_bytes` is exported by sf-database, labelled
      `operation` only, with boundaries including 4194304 and 33554432.
      *Check:* `grep -n "database_reply_bytes" -A12 shakenfist/daemons/database/main.py`
      shows the label list and both boundaries.
- [ ] The histogram is observed from a server interceptor registered
      last in the list, with a comment saying why that position
      matters. *Check:* `grep -n "interceptors=\[" -A1 shakenfist/daemons/database/main.py`
      shows `_ReplySizeInterceptor()` last.
- [ ] No servicer method was edited to add the measurement.
      *Check:* `git diff develop -- shakenfist/daemons/database/main.py`
      touches no line inside a `def [A-Z]` body.
- [ ] A reply the client cannot receive is still recorded by the
      server. *Check:* the named test in
      `shakenfist/tests/test_database_reply_size.py` asserts both the
      client-side failure and the server-side observation in one test.
- [ ] The interceptor does not alter any reply. *Check:* the
      real-server test asserts the deserialised reply equals what the
      handler returned.
- [ ] `REPLY_FIELD_BOUNDS` holds exactly 74 entries and the
      descriptor walk finds exactly the same set.
      *Check:* `python -m pytest shakenfist/tests/test_database_reply_bounds.py`
      (or the stestr equivalent) passes all four tests.
- [ ] The registry's completeness is derived from the generated
      descriptors and uses `is_repeated`, not `label`.
      *Check:* `grep -n "is_repeated\|\.label" shakenfist/tests/test_database_reply_bounds.py`
      shows the former and not the latter.
- [ ] Adding a `repeated` field to a reply message fails CI until it
      is registered. *Check:* mutation — add `repeated string probe = 99;`
      to any `*Reply` in `protos/database.proto`, run `tox -e genprotos`,
      confirm `test_no_unregistered_field` fails naming it, then revert
      both the proto and the regenerated stubs.
- [ ] Removing the registry's reader does not leave the suite passing.
      *Check:* mutation — make the walker return an empty dict,
      confirm the negative-control test fails.
- [ ] No `inherent` reason says "small in practice", "typically
      small", or similar. *Check:*
      `grep -n "inherent:" shakenfist/tests/test_database_reply_bounds.py | grep -iE "in practice|typically|usually|should be"`
      returns nothing.
- [ ] Every `unbounded` entry names the issue.
      *Check:* every `unbounded:` reason in
      `shakenfist/tests/test_database_reply_bounds.py` carries `#3638`.
      The plan originally asked for "a phase or an issue"; citing a
      plan phase in code is rejected by the
      "nothing cites plan phases, decisions or steps" hook, so the
      issue number is the only available form.
- [ ] The caller table accounts for every wrapper call site and every
      iterator call site, and each step states its own count.
      *Check:* the wrapper arithmetic closes as 106 = 18 + 82 + 6, and
      the iterator pass reports its own total. The plan predicted 159
      reads in all; the actual figure is **170**, because the iterator
      pass classified 23 consumer reads on top of the 47 construction
      sites rather than the construction sites alone. The prediction
      was low, not the coverage: no site went unread.
- [ ] `Node.instances`, `Node.external_view()`,
      `in_service_fqdn_by_mesh_ip()`, `get_active_blob_uuids()`,
      `get_node_blob_uuids()`, `_direct_get_expired_blob_uuids()` and
      `_direct_get_stale_transcoded_blob_uuids()` each have an explicit
      verdict in the table. *Check:* grep the table for each name.
- [ ] `database_internals.md` no longer claims object iterators fall
      back to unfiltered scans. *Check:*
      `grep -n "unfiltered scans" docs/developer_guide/database_internals.md`
      returns nothing, and the surrounding paragraph describes the
      empty iteration instead.
- [ ] The operator guide's sweep label list names all five sweeps.
      *Check:* `grep -n "unclaimed_work_items" docs/operator_guide/database.md`
      returns both `:1251` and the label list.
- [ ] No fact about reply bounds is stated differently in
      `database_internals.md` and `operator_guide/database.md`.
      *Check:* read both sections in one sitting; the cap values, the
      disposition names and the histogram's boundaries must agree
      word for word.
- [ ] `pre-commit run --all-files` passes.
- [ ] No reply got smaller, no `page_size` was added, no caller was
      converted. *Check:* `git diff develop --stat -- protos/` is
      empty.

## Back brief

Before executing any step, back brief the operator on your
understanding of this phase and how the work aligns with it.

**Gates — do not proceed past these without explicit agreement:**

- **D4, taking phase 4's field-side ratchet forward into this phase.**
  It moves scope between phases and shrinks a phase that has not been
  planned yet. Agree it before step 1b, because 1b is where it is
  spent.
- **The disposition vocabulary in D3**, and `capped` in particular. It
  is a term the master plan does not have, and every one of the 74
  registry entries is written against it. Changing it after 1b means
  rewriting the registry.
- **The bucket boundaries in D2.** A histogram's buckets cannot be
  changed without discarding the series' history, so the operator
  cluster will carry whatever is chosen here for the life of the plan.

**Surfaced as information, no decision needed:**

- F2, that pagination has already landed on `GetObjectsByState`, and
  what that does to Q1.
- F4, that #3638 reads closed, that there were five occurrences, and
  that whether the 32MiB cap has been crossed since is **unanswered**
  — this phase builds the instrument, it does not yet have the answer.
- F10, that `test_grpc_channel.py:99-119` will block phase 5's cap
  reduction, and that the watchdog counterweight has softened.
- D7, that functional coverage is declined until phase 3 creates a
  multi-page read to test.

## Execution notes

**2026-12-24 (AEDT), back brief.** All three gates were put to the
operator and all three were agreed as proposed: D4's ratchet is taken
forward into this phase, D3's four-term disposition vocabulary stands
with `capped` included, and D2's eleven bucket boundaries are as
written. The operator also granted this session permission to push the
branch and open the pull request when the definition of done passes.

**Step 1a.** Two findings worth carrying forward.

grpcio's behaviour around a failed call was measured rather than
assumed, as the step brief required. It **does** call the response
serialiser when a handler sets a non-OK code with `set_code()` and
returns — including when it returns `None` — so the reply behind a
failed read is measured like any other. It does **not** when the
handler calls `context.abort()` or raises, because there is then no
reply. Both halves are asserted. The consequence is operator-facing
and step 1f must state it: `database_reply_bytes` counts replies
*sent*, not calls served, so its count reads lower than
`database_requests_total` by the number of aborted calls, and a reader
comparing the two should not treat the difference as lost samples.

The interceptor's registration position is defended by a comment and
by nothing else. Moving `_ReplySizeInterceptor` to first in the list
leaves the whole 10,600-test suite green. On review the comment's
original justification was also wrong — it claimed an earlier position
would miss replies served through `_CallRefInterceptor`'s exception
escape, but that escape returns the real handler, whose serialiser is
the real one, so those replies would still be measured. The comment
has been rewritten to the accurate reason: last is the only position
handed the real handler, so it is the only one guaranteed to measure
what the tier actually sent rather than what an interceptor added
later might produce. A source-inspection guard was considered and
declined as disproportionate to a risk no present code creates.

`tools/source-size-baseline` was raised for
`shakenfist/daemons/database/main.py`, which the ratchet hook requires
and which the pull request description must justify.

**Step 1b.** 74 entries, matching the descriptor walk exactly:
**52 unbounded, 17 inherent, 3 capped, 2 bounded**. The proportion is
the phase's main finding and it is larger than the master plan's
Situation implies -- the plan names a handful of unbounded replies, and
the registry finds that seven in ten of the reply surface has no bound
of any kind.

That number turns on where the line between `inherent` and `unbounded`
was drawn, so the rule is recorded: a cap counts as `inherent` only
when a schema, an enumeration, a message's own field list, or the
request's own repeated field fixes it. Anything whose length is a row
count is `unbounded`, including every one-row-per-node reply
(`GetAllNodeMetricsReply.items`, `GetAllNodeUuidsReply.uuids`,
`GetSchedulerNodeCapacityReply.rows`,
`ReconcileSchedulerCapacityReply.nodes`,
`GetNetworkFloatingGatewaysReply.gateways`). The master plan forces
that reading: F9 records `overbooked_nodes` as unbounded and it is
literally one per node, so node-count-sized cannot be `inherent`
without contradicting it.

Two reasons were corrected by reading the code rather than the proto,
and both would have been wrong as `inherent`:
`ClusterConfigReply.entries` looks like one row per declared config
option, but `config_value_rejection()` (`config.py:1651-1655`)
documents the table as a general cluster-wide key/value store, so
nothing restricts the key space; and
`GetConsumedPortsForNodeReply.ports` looks capped by the 30000-50000
draw range (`instance.py:2659`), but the query filters on the placement
JSON rather than on object state, so a soft-deleted instance's row
still contributes.

The row's instruction that an `unbounded` reason "name a phase or an
issue" was wrong and has been corrected at source: citing a plan phase
in code is rejected by the "nothing cites plan phases, decisions or
steps" hook, so every one of the 52 names `#3638` and describes the
remaining work in prose.

**Step 1c.** 18 syntactic call sites in `daemons/cluster/` and
`daemons/cleaner/`, classified as 20 reads (one site serves two sweeps,
and `get_objects_by_state_page()` was added although it is not
annotated to return a list, because it reads the same reply field and
is a named sweep's work-list read). Split: **8 iterate, 5 complement,
7 gate**. The enumeration was done by an AST walk rather than a grep
and found 59 public list-returning wrappers, 58 excluding
`ensure_schema` -- matching F8 exactly.

Three findings to carry:

- **One wrapper is hardened at one call site and not at the other, one
  argument apart.** `get_cluster_operation_targets_for_object()` is
  called with `raise_on_error=True` from `daemons/cleaner/main.py:117`,
  which answers "busy" when the read fails, and with the default from
  `daemons/cluster/scheduled_tasks.py:890`, where the same read is used
  as a complement and a failure schedules duplicate checksum requests.
  Verified in this session against both call sites. The cluster side's
  error direction is benign -- duplicated I/O, not lost data -- so it is
  recorded rather than fixed here.
- **`get_references_from()`'s docstring names an incomplete caller
  list.** It claims its `or []` is safe because four named callers
  iterate; production callers also include `Node.blobs`
  (`node.py:902`), `Node.external_view()`'s pair (`node.py:614-615`),
  `agentoperation.py:323`, `instance.py:1078`, `blob.py:301` and
  `artifact.py:668`. A safety claim resting on an enumeration of
  callers is only as good as the enumeration. Step 1d owns the verdict,
  because none of the four named callers has a call site in 1c's scope.
- **`Blob.locations` gates on length.** It routes through
  `get_references_to()`, which raises rather than tolerating since
  issue 5186, and its consumer at `daemons/cluster/main.py:589` gates
  on `len(locations)` for the replication arithmetic. The call site is
  `blob.py:393`, so the row belongs to step 1d; recorded here so it is
  not lost between passes.

**Step 1d.** 82 call sites read across the API, the client and the
remaining daemons. Split: **35 iterate, 12 complement, 34 gate**, plus
one wrapper (`overbooked_dimensions`, `scheduler.py:924`) which is
annotated to return a list but reads no reply at all, recorded so a
later sweep does not mistake it for unclassified.

**The site arithmetic reconciles exactly**: F8's 106 production call
sites = 18 (step 1c) + 82 (step 1d) + 6 left to step 1e. A bare
attribute grep inflates that by ten, all of them
`shakenfist_client.apiclient` calls in `deploy/collection` and the CI
tests rather than `mariadb` calls, so the count holds only when the
receiver is checked.

**`get_references_from()`'s docstring claim does not hold, and was
verified in this session rather than taken from the report.** It says
the `or []` "is only safe because every caller of this function
iterates the result", and names four: `hard_delete()` reference
cleanup, `Blob.depends_on`, `Blob.transcoded`, `Node.instances`. There
are **eleven** production call sites, across `artifact.py:668`,
`node.py:614`, `:615`, `:902`, `:921`, `agentoperation.py:323`,
`instance.py:1078`, `blob.py:301`, `:356` and `:515`. No `hard_delete`
implementation in the tree reaches the accessor at all -- checked
against all ten `hard_delete` definitions. And of the three named
callers that do exist, two do not iterate in the sense the claim needs:
`Node.instances` (`node.py:921`) is the sole record of placement, so an
empty answer says the node holds nothing, and `Blob.depends_on`
(`blob.py:356`) feeds `_blob_dependency_chain()` (`instance.py:4306`)
and thence the in-use map the cluster daemon's artifact retention
decides against, so a truncated chain drops a base image out of it.
Only `Blob.transcoded` holds. Which failure arrives decides whether it
bites: `DatabaseUnavailable` raises through every caller, and it is the
in-band `None` from an `OperationalError` that the `or []` erases.

Correcting that docstring is **added to step 1f's scope**. It is a
documentation defect rather than a call site, so it does not breach
this phase's "no fixes" scope boundary, and leaving a false safety
claim in the code while publishing a table that contradicts it would be
worse than either.

**A new defect of the motivating class, out of scope and to be filed as
an issue.** `get_uploads()` at `upload.py:176` is an unhardened
complement of exactly the `get_active_blob_uuids()` shape:
`remove_stale_uploads_for_this_node()` unlinks every upload file whose
uuid is absent from the list, the gRPC path raises, but
`_direct_get_uploads()` ends `except OperationalError: return []`
(`mariadb.py:8754`). On a node reading MariaDB directly, a lock wait
timeout therefore deletes that node's entire upload spool. Both halves
were verified in this session. Two lesser ones alongside it:
`external_api/clusteroperation.py:109` reads `[]` as
`HIDDEN_UNRECORDED` on both transports, hiding a live operation from
its owning namespace; and `get_consumed_ports_for_node()` is the only
wrapper in this pass whose direct accessor carries no
`except OperationalError` clause at all.

**Classification line, settled here so step 1e draws it the same way.**
A list rendered to a human is a **gate** where its emptiness *is* the
published answer that something concludes from -- daemon states, object
events -- and **iterate** where it is one field among many in a view,
such as the `references_to`/`references_from` pairs and the artifact
indexes. The test is whether a reader or a caller acts on the absence,
not whether a human can see it.

**Step 1e.** 47 iterator construction sites plus 23 consumer reads =
**70 reads**. Split: **27 iterate, 8 complement, 35 gate**. The
per-subclass weighting reconciles with F8's.

**Four `_find()` overrides change the failure shape, and which four
matters.** `Instances`, `Artifacts`, `Networks` and `NetworkInterfaces`
reach `find_*`, which has no `except` on the gRPC path, so they raise
where the base `_find()` truncates. **The second half of that sentence
was wrong and is corrected here**: it read "only sf-database and sf-ctl
take the direct `[]` half", but sf-database *is* the server, so it took
the direct path on behalf of every client -- the `Find*` servicers call
the `_direct_find_*` accessor, which had already turned the
`OperationalError` into `[]` and an OK status. Filed as issue 5471 and
fixed there by raising `DatabaseUnavailable` from all four accessors,
so the claim now holds on both transports. `NamespaceKeys` raises when namespaced (issue
3522) and falls back to the truncating base when not. `NamespaceClaims`
overrides `get_iterator()` rather than `_find()` and reads an accessor
that raises on both transports. The consequence is the useful part: the
iterators that can still truncate on a tier failure are exactly the
auth and placement ones -- `TrustedIssuers`, `MappingRules`,
`Namespaces`, `Nodes` -- while the destructive complement sets sit
behind raising overrides.

**The one unsafe-direction defect this phase found, verified in this
session and out of scope to fix.** `federation.issuer_claiming_url()`
(`federation.py:440`) iterates `TrustedIssuers([])`, which uses the
base `_find()` and so truncates to empty on a per-reply failure. On the
token-exchange path an empty iteration refuses a token, which is safe.
But `external_api/auth.py:1374` asks the same function whether an
issuer URL is already claimed, and `if not existing ... return None`
admits the write. A truncated read therefore permits a second
`TrustedIssuer` record for one `iss` -- which the function's own
docstring (`federation.py:454-459`) says makes the answer depend on
listing order, so "the cluster could verify against either provider's
keys from one request to the next". This is the
`_grpc_get_all_trusted_issuers()` hardening reached around by a
different accessor. To be filed as an issue.

`Artifact._trusted_blob_usage()` (`artifact.py:756`) is the only caller
in the tree that guards the truncation rather than the exception, and
is the shape for the others to copy.

**`in_service_fqdn_by_mesh_ip()`.** `blob.py:470` asserts every node
has left service, dropping in-flight transfers so a blob looks
under-replicated and more copies are made. `request_replication()`'s
ceiling compares `replica_count + current_transfers` against the same
roster's length, so an empty roster is the give-up premise -- but
`replica_count == 0` has already returned at `blob.py:1057`, so the
over-replication brake is the half that cannot fire. In a whole-pass
failure all three `Nodes` reads fail together and nothing is enqueued;
the damage case is a *partial* failure, which is the harder one to
reason about and the reason this is recorded per consumer.

**`Node.instances` consumers.** `scheduler.py:1315` gates: a node
reading as holding nothing scores as empty in the affinity pass, which
is the observed failure its own docstring records.
`startup_tasks.py:198` complements: it re-places everything and
releases nothing, leaving a stale placement row.

**`NamespaceKeys` has no production caller.** Checked for name-based
dispatch -- the string form, `getattr()` on the module, and
object-type-to-class maps -- before recording that; the auth path uses
`keys_with_attributes()` and `find_namespace_keys()` instead.

**Line-number drift corrected:** the five `_find()` overrides are at
`namespace_key.py:651`, `artifact.py:972`, `instance.py:4233`,
`network/network.py:1341` and `network/interface.py:407`, one line
below the numbers F9 recorded.

## Results

Phase 1 landed in two pull requests, both on 2026-12-24: #5424
(`7390dbed80`), and #5432 (`5a314d6e60`) correcting two claims the
first got wrong. Everything the phase set out to build exists on
`develop`: the `database_reply_bytes` histogram and its
`_ReplySizeInterceptor`, the 74-entry `REPLY_FIELD_BOUNDS` registry
with the completeness ratchet D4 brought forward from phase 4, the
60-row "Reply fields and their callers" table, and the reply-size
contract in `database_internals.md`.

**The histogram answered the question the phase was built to ask.**
Measured on 2026-12-28, four days after the metric first reached
sfcbr: 19,824,426 observations from the two database gateways, 164 of
the service's operations actually served, every one of D2's eleven
boundaries present. The cumulative distribution is 83.2% at or below
256 bytes, 97.9% below 16KiB, 99.99% below 256KiB, and **100.00% below
1MiB** -- the 4Mi, 8Mi, 16Mi, 32Mi and `+Inf` buckets are all empty.
So in the measured window nothing came within a factor of four of the
pre-stopgap 4MiB default, let alone the 32MiB cap. That is a
three-and-a-half-day window on one cluster, not a statement about
August onwards, and it should be cited that way.

Two things in it are worth more than the headline. The entire tail
above 256KiB is **one RPC, `FindInstances`** -- 1,840 of its 50,217
replies, mean 66.8KiB -- which no part of this plan names. And
`GetObjectsByState`, the RPC that failed at 7,166,876 bytes in August,
now serves 267,067 calls at a 488-byte mean, which is the
deleted-object sweep's keyset pagination working, measured rather than
argued. The master plan's success criterion that "the operator
cluster's tail is flat rather than growing" is met.

The reading that matters for phase 0 is that this measures exposure
*realised*, not exposure. Both August offenders have since been
paginated or capped, so the quiet tail is partly the stopgaps' own
doing, while 53 of the 74 registry entries are still `unbounded` by
construction -- quiet because sfcbr is small, not because anything
bounds them.

### Corrections to this plan's own record

- **The registry split recorded in the execution notes is wrong.** The
  notes say 52 unbounded, 17 inherent, 3 capped, 2 bounded. At both
  merge commits it was **53 / 16 / 3 / 2**, and "every one of the 52
  names #3638" should read 53. Later work has since taken the registry
  to 76 entries (53 / 16 / 3 / 4), the four `bounded` being the two
  blob-container RPCs added after this phase.
- **The `issuer_claiming_url()` finding was retracted after the notes
  were written.** The notes describe `TrustedIssuers([])` reaching the
  truncating base `_find()`. It does not: `TrustedIssuers` overrides
  `get_iterator()` (`trusted_issuer.py:494`), so every read behind the
  duplicate-issuer check fails closed. #5426 was re-verified and
  rewritten as a constraint on phase 3 -- do not paginate
  `GetAllTrustedIssuers` without deciding that call site -- rather than
  a live defect.
- **The caller table's verdict on `Instances()` was wrong, and it was
  the row with the widest blast radius.** It closed by arguing the
  hazard was averted because "`find_instances()` raises on the gRPC
  path, and only `sf-database` and `sf-ctl` take the direct path".
  sf-database *is* the server, so it takes the direct path on behalf of
  every client, and `_direct_find_instances()` answers an
  `OperationalError` with `[]` beneath the servicer's unreachable
  `INTERNAL` arm. Four accessors share the shape. Filed as **#5471**
  and corrected in the table.
- **The verdict on `get_consumed_ports_for_node` was inverted.** The
  table said its direct accessor "carries no `except OperationalError`
  clause at all, so the error propagates on both transports". It has
  one, and it returns the partial set. The defect was already
  registered in `SILENT_FAILURE_ARMS`, so only the table was wrong.
- **Two passages about `get_uploads()` went stale when #5425 was
  fixed** (`988673fc62`, merged after this phase's own pull requests)
  and still described the unhardened accessor. Corrected; the
  handler's registry entry has correctly moved to
  `CONVERTED_HANDLERS`.
- **The site arithmetic does not quite close.** The definition of done
  claims 170 reads; the per-step figures are 20, 82 and 70, which sum
  to 172, or 171 once the one wrapper that reads no reply is removed.
  No site went unread -- the discrepancy is in the tally, not the
  coverage.

### Deferred work, and where it went

`#5425` (a failed uploads read deleting a node's whole upload spool)
was filed and fixed. `#5426` is open as a constraint on phase 3.
`#5471` is open and is the one this phase should have caught. Three
smaller findings are recorded in the caller table only, with no issue
and no Future-work entry: the `get_cluster_operation_targets_for_object()`
hardening asymmetry between its two call sites, `clusteroperation.py:109`
reading `[]` as `HIDDEN_UNRECORDED`, and the console-port exclusion set
above. The functional coverage D7 declined is still phase 3's.
