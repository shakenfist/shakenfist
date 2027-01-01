# Things that will bite you

The traps which are neither in the code nor in a defect-derived rule: a
generated file which looks hand-editable, a budget which is a contract, a
harness which fails on the next person's change. Each entry says what the
trap is and sends you to the page which owns the subject;
[coding_rules.md](coding_rules.md) is the companion list of rules which came
out of a real defect.

`AGENTS.md` carries these headlines and nothing else, because it is loaded
into every session whether or not the task touches the subject. A new trap
is a headline there and a section here.

## The database load budget is not a knob

`shakenfist/data/database_load_budget.yaml` is what functional CI, the
shipped Prometheus rules and `sf-ctl database-load` all measure against.
Raising a number in it to make a check pass defeats every one of them at
once; if load moved, either fix it or change the model in a commit that says
so. It is generated -- `tools/derive-database-load-budget.py` re-derives it
and `tools/generate-database-load-rules.py` re-renders
`examples/prometheus-database-load-rules.yaml` from it. A test fails if the
rules file is edited alone, if the budget's prose drifts from the constants
in the tool that writes it, or -- where promtool is installed -- if the
generated PromQL does not parse. A new consumer must evaluate the model
against what it was fitted against -- nodes and instances as
`instances_active` reports them, per `_doc.method` in the budget -- or it
will silently compute a different ceiling from the same file. See
[the operator guide](../operator_guide/database.md#understanding-database-load).

## The supported host operating systems are declared once

`shakenfist/data/supported_platforms.yaml` is the matrix, and every page
which restates it -- the installation guide, `python_versions.md` and the
v0.8 release notes -- brackets its claim with `[//]: # (<kind>: begin)`
markers that `shakenfist/tests/test_supported_platforms.py` checks against
the matrix, along with `requires-python` and the under-cloud images the
functional lanes boot. Four pages used to give four different lists, because
all that held them together was a comment asking the next editor to
remember. Adding a platform means a functional CI lane for it too. See
[the installation guide](../operator_guide/installation.md).

## Attribute updates use field masks

Read [standards.md](standards.md) before writing an attribute update; a
whole-object write races.

## A guarded UPDATE must be the transaction's first statement

From MariaDB 11.6.2 `innodb_snapshot_isolation` defaults ON, and a
transaction whose read view was opened by a plain `SELECT` aborts with
ER_CHECKREAD rather than blocking and re-evaluating. The live MariaDB suite
runs against 11.8 in the merge queue and catches it there, not on the pull
request -- see
[standards.md](standards.md#a-guarded-update-must-be-the-transactions-first-statement).

## SQLAlchemy's `values()` renders an `UPDATE`'s `SET` clause in table column order, not call order

MariaDB evaluates that `SET` left to right, so when one assignment's
expression reads a column another assignment also sets -- a running peak read
against the counter it tracks, for example -- `values()` silently uses the
*column order*, not the order you wrote the keyword arguments in, to decide
which one sees the pre- or post-update value. Use `ordered_values()` and list
the one that must read the old value first. See
[subsystem_internals.md](subsystem_internals.md#the-peak-high-water-mark),
where getting this wrong recorded a peak one whole allocation too high on
every admission.

## Protobuf enums are generated, not hand-written

`shakenfist/schema/` is the source of truth. Add a member with the next
available `proto_id`, run `tox -e genprotos`, and never change or reuse an
existing `proto_id`. Never run `grpc_tools.protoc` directly: the tox
environment pins the library versions and rewrites the generated
`import foo_pb2` lines into `from shakenfist.protos import foo_pb2`. Moving
the `grpcio` pins is a regeneration too, and the whole of what `genprotos`
writes is committed, not just the families you touched: the stubs record the
generator which wrote them and a unit test compares that against the pin. See
[grpc-stub-regeneration.md](grpc-stub-regeneration.md), and `DEVELOPER.md`
in the repository root.

## A new entry point calls `set_caller_identity()` before anything that touches the database

Whether a process may go direct to MariaDB is decided by that identity, not
by `MARIADB_HOST`; see
[database_internals.md](database_internals.md#caller-identity-decides-direct-access).

## Secret-carrying fields are `SecretStr`

Stringifying one yields `**********`; unwrap with `.get_secret_value()` only
at named boundaries. A `SecretStr` never compares equal to a `str`, and the
obvious leak assertions pass vacuously -- see
[standards.md](standards.md#secret-carrying-fields-are-secretstr).

## Native MariaDB ENUM columns freeze their value list at `CREATE TABLE` time

Adding a Python enum member therefore works on a fresh install and breaks
every existing database with "Data truncated for column" -- which greenfield
CI does not catch. You do not write a migration for it, because
`_ensure_native_enum_columns()` reconciles; see
[standards.md](standards.md#native-enum-columns-and-python-enums).

## A long daemon pass that never reaches `idle()` must call `pet_watchdog()`

systemd kills the process at `WatchdogSec` otherwise, while it is working
normally. See
[subsystem_internals.md](subsystem_internals.md#daemon-liveness-systemd-watchdog).

## A new on-disk object type declares its `health_dependencies`

Otherwise node health will not notice when the storage it lives on fails. See
[subsystem_internals.md](subsystem_internals.md#node-resource-health).

## In-memory only objects never touch the database

That, and API parameter declarations being enforced at import time, are both
easy to violate without a local failure. See [standards.md](standards.md).

## Request validation is check-only, so a handler reads the raw body

A declared `boolean` must be read with `validation.declared_boolean()`:
`if flag:` calls the string `"false"` true, which is the opposite of what the
published schema promises. The exception is a handler which must tell an
omitted parameter from an explicit false: `provide_dhcp`, `provide_nat` and
`provide_dns` on network create do, and reading an omitted one as False would
take DHCP and NAT away from every caller who did not mention them. All of
them are enumerated in
[writing_an_endpoint.md](writing_an_endpoint.md). A declared `integer` is the
same story with `validation.declared_integer()`: a JSON string is a valid
integer to the schema, so a handler which does arithmetic on one, or hands it
to an object which keeps it, reads it first.

## An import needs a declaration, not a transitive pin

Everything we import is declared in `pyproject.toml` above the
`# START_OF_INDIRECT_DEPS` marker, test-only imports included. The block
below that marker is regenerated from whatever the direct dependencies
resolve to, so an import resting on it fails the day the intermediate library
drops the requirement, on a branch which changed nothing. See
[standards.md](standards.md#an-import-needs-a-declaration-not-a-transitive-pin).

## Events and logs are different channels

An event is a durable, queryable record on an object; a log line is not. See
[the operator guide](../operator_guide/events.md).

## Capacity arithmetic lives in three places that must stay in sync

`_compute_reservations()` in the resources daemon, the module-level
`scheduler._schedulable_threads()` / `_memory_reserved_mb()`, and the
reconciler's limit-derivation helpers in `mariadb.py`. Changing one means
changing all three. A fourth rule rides on top, in both directions: a figure
any capacity filter reads must also be debited in
`scheduler.PlacementSnapshot.charge()`, or placing a set of shapes in one
decision spends the same headroom twice through whichever figure was missed;
and an exemption a filter applies must be applied to the charge as well, or
the filter and the charge disagree about the same node -- see
[subsystem_internals.md](subsystem_internals.md).

## `agent_state` is written against `power_state`

The sidechannel monitor records what the agent said with
`Instance.record_observed_agent_state()`, not by assigning `agent_state`, and
every writer of a paused or off `power_state` writes it before `agent_state`.
Breaking either leaves `agent_state` reading ready on a frozen guest, which
the agent operation endpoints gate on -- see
[agent_protocol.md](agent_protocol.md#recording-what-the-agent-said).

## Node error never clears automatically, and nor does node deleted

`sf-ctl return-node-to-service` is the operator recovery path for both, and
`clear-node-error` is an alias for it; see
[the operator guide](../operator_guide/node_health.md).

## A raw `create_instance()` in the CI suite needs a `# raw-create: <reason>` comment

Otherwise an `ast`-based unit test fails the build. That covers a bare
reference passed to `assertRaises` as well as a call; use
`self.create_instance()` instead unless the test must see a 507 directly. See
[ci.md](ci.md#creating-instances-in-the-functional-suite).

## A pinned create in the CI suite names a node chosen for every instance it will hold

`force_placement` takes the choice away from the scheduler, so a pinned create
cannot fall through to a node with room and cluster-wide slack buys it nothing.
Pinning a second instance onto `inst['node']` therefore asks a node the
scheduler chose for one instance to take another, and no wait clears that
because the test's own first instance is part of what fills it. Choose the node
with `BaseTestCase._hypervisor_with_room()` before the first create, for the
number of instances the test will put there; an `ast`-based unit test fails the
build on a pin read back off a placement. See
[ci.md](ci.md#a-pin-names-a-node-chosen-for-the-instances-it-will-hold).

## A CI suite request body names declared parameters only

An undeclared body key is refused with a 400 before the handler runs, so a
functional test which sends one never reaches its assertions -- which is how
the only test of the OIDC audience contract asserted nothing for as long as
its weekly lane took to run. A derived unit test compares the suite's bodies
against the declarations; a test whose subject is the refusal carries an
`# undeclared-body: <reason>` comment. See
[ci.md](ci.md#request-bodies-in-the-functional-suite).

## A unit test's log output is captured, and a test must not add a second log handler to an already-handled logger

The handlers `logs.setup()` installs bind the process's stdout at import
time, and in a stestr worker that is the subunit result stream: uncaptured,
one run wrote 82 MB into it and a test which logged heavily ran at whatever
speed the consumer drained it. Off tox they are `/dev/log` syslog handlers
instead, contained the same way. `ShakenFistTestCase` redirects those
handlers per test and reports the capture only for a failing test, and fails
the test which duplicates one. See
[standards.md](standards.md#a-tests-log-output-is-captured-and-reported-only-if-it-fails).

## A unit test holds on to what it allocates at its own peril

The suite bounds a `stestr` run's memory and fails the test which grew the
worker, so an allocation still referenced from the test instance when the
test returns is a failure rather than something the next test inherits. See
[standards.md](standards.md#a-test-run-is-bounded-and-growth-is-attributed).

## The unit suite has a cpu budget, and slowing it down is a line in the diff

The suite's cost is ratcheted in *cpu-seconds*, not wall-clock, because the
same work takes 1.52x as long on the runner pool depending on what it is
sharing a node with -- the extra is spent waiting for a core, so a wall-clock
ratchet would be a flake. `tools/bounded-test-run.sh` records the cost and
`tools/unit-suite-cost-ratchet.py` reports it against
`tools/unit-suite-cost-baseline.json`; a change that spends more than the
tolerance wants `--update` and the baseline committed with it. A figure is
only comparable with one measured the same way, so the baseline comes from a
coverage-instrumented run (`tox -ecover`) on the runner pool, and never from
a starved one: re-seed it with `--init`, or move it with `--update`, from a
run of the pool and never from a developer machine. There is one answer to
how many workers a run has: `bounded-test-run.sh` works it out from
`SF_TEST_CONCURRENCY` (or `nproc`) and substitutes it for the `@WORKERS@`
that `tox.ini` passes to stestr, so the count stestr uses and the count the
memory bound divides by cannot disagree. See
[ci.md](ci.md#the-unit-suites-budget-and-why-it-is-measured-in-cpu-seconds).

## An unlanded plan may already own the code you are changing

A fix landed across a partially implemented plan has to be unpicked later,
which is why the automated fixer reads `docs/plans/` before writing code and
declines when an outstanding phase is the proper home for the change. Check
[the plan index](../plans/index.md) first; the reasoning is in
[ci.md](ci.md).

## The network node is configured, not elected

"Elected" is accurate for the cluster maintainer and the `sf-database`
leader, which acquire a cluster lock and hand the role on when the holder
goes away. The network node does neither: `node_is_network_node` in the
deployment becomes `config.NODE_IS_NETWORK_NODE` at process start and nothing
reassigns it, so with the role unfilled the `networknode-*` queues go
undrained rather than draining somewhere else. A guard
(`shakenfist/tests/tools/test_network_node_not_elected.py`) fails the build on a
comment or page which calls it elected, because a reader who knows the word
is used literally elsewhere will believe it here. See
[network_dispatcher.md](network_dispatcher.md#sf-net-daemon-topology) for
the topology and
[state_machine.md](state_machine.md#namespaces) for what an unfilled role
does to a network delete.

## A whole-tree guard lists its files with git, not `os.walk()`

The two unit tests which scan the whole working tree for a string -- the
committed-credential guard and the network node one above -- take their
file list from `shakenfist/tests/tools/tracked_files.py`, which asks git.
`os.walk()` reads build output, so `tox -edocs` writing `site/` made the
network node guard fail on mkdocs' heading anchors wrapped around the
page that denies the role is elected, and both are wired into the same
`pre-commit` run (issue #5418). A new guard of this shape uses the same
listing; see
[standards.md](standards.md#a-whole-tree-guard-reads-the-files-git-tracks).

## Only a commit whose merge queue run passed can be released

Merge through the queue, never around it; see
[release_process.md](release_process.md#the-ci-gate).

## `with_fields()` takes a dict, and silently drops anything else

`shakenfist_utilities.logs`' adapter normalises its argument with
`{k.lower(): v for k, v in fields.items()} if isinstance(fields, dict) else {}`,
so a non-dict is not an error and not a single field -- it is no fields at
all. `NodeLock` passed the JSON string it sends to the nodelock daemon, and
every line it logged lost `caller`, `lock_id` and `request_id` (issue 5492).
Render the wire form from the dict and log the dict.
