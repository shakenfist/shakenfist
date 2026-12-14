# AGENTS.md - Guide for AI Coding Assistants

Conventions and gotchas for working on Shaken Fist that you cannot infer
by reading the code. Everything else is documented elsewhere; this file
points you there rather than restating it.

## Project context

Shaken Fist is a minimal cloud orchestration platform for VM and network
management, designed to be understood in its entirety by a single
developer. The component map is [ARCHITECTURE.md](ARCHITECTURE.md).

## Where the documentation lives

| Question | Document |
|----------|----------|
| What are the components, and how do they fit together? | [ARCHITECTURE.md](ARCHITECTURE.md) |
| What are the code conventions, and how do I test? | [docs/developer_guide/standards.md](docs/developer_guide/standards.md) |
| What rules exist because of a past bug? | [docs/developer_guide/coding_rules.md](docs/developer_guide/coding_rules.md) |
| How does CI work, what gates a PR, what bot commands exist? | [docs/developer_guide/ci.md](docs/developer_guide/ci.md) |
| How are the CI clouds sized, and what gates on headroom? | [docs/developer_guide/ci_cloud_sizing.md](docs/developer_guide/ci_cloud_sizing.md) |
| How do I write an endpoint? | [docs/developer_guide/writing_an_endpoint.md](docs/developer_guide/writing_an_endpoint.md) |
| How does the database layer behave? | [docs/developer_guide/database_internals.md](docs/developer_guide/database_internals.md) |
| How are network operations dispatched? | [docs/developer_guide/network_dispatcher.md](docs/developer_guide/network_dispatcher.md) |
| How do the scheduler, the health surfaces, the daemon watchdog and REST contracts work? | [docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md) |
| What is the security model? | [docs/developer_guide/security_model.md](docs/developer_guide/security_model.md) |
| How does authentication work? | [docs/developer_guide/authentication.md](docs/developer_guide/authentication.md) |
| How do object state machines work? | [docs/developer_guide/state_machine.md](docs/developer_guide/state_machine.md) |
| How do I update the documentation? | [docs/developer_guide/updating_docs.md](docs/developer_guide/updating_docs.md) |
| What work is already planned for the code I am about to change? | [docs/plans/index.md](docs/plans/index.md) |

Anything not in that table is still in `docs/`. The complete list of
pages, in reading order, is the `nav:` section of
[mkdocs.yml](mkdocs.yml), rendered at
[shakenfist.com](https://shakenfist.com/).

[PUSH-AUDIT.md](PUSH-AUDIT.md) is the pre-push audit runbook — two waves
of build, lint and test checks followed by parallel code-quality, test,
documentation and security review — and it runs as the last phase of every
master plan, over the accumulated diff of all of that plan's phases. When it
runs for a plan, its `$RANGE` comes from that plan's `Merged` column, not
from `develop...HEAD`, which is empty once the phases have merged.

## The rules that exist because we broke something

[docs/developer_guide/coding_rules.md](docs/developer_guide/coding_rules.md)
is not a style guide — every rule in it came out of a real defect. Read
it before touching authorisation predicates, parsers, lookup keys, or
metrics. The headlines:

- Never restate a visibility predicate; call the one that already exists.
- A check that runs after the parse is not a check.
- Two records must not claim one lookup key.
- Put the meter above the expensive thing, not below it.
- A guard has to sit where the exception is raised.
- Releasing a lock is not part of the work.
- A work item has no `wait_for_nodelock()`.
- A sample taken before the work is not a decision.
- A grace period is not a guard.
- Fail closed on a field, not on a formatting accident.
- Credential-carrying routes are not logged, not redacted.
- A failed RPC names itself, and says nothing else.
- A reply with nowhere to say it failed is not an answer.
- Cluster CI tests only run in the merge queue.
- A signal handler only sets flags.
- A backfill cannot finish while the old writers are still running.
- A schema backfill runs in bounded batches.
- An arm which blames the caller catches the caller's own exception
  type.
- An environment variable is not a test fixture.
- An event on a tenant's object is published to the tenant.
- A host pattern does not filter a delegation.
- A per-node queue has exactly one drainer.
- `makedirs(exist_ok=True)` is not an existence check.

## Things that will bite you

- **The database load budget is not a knob.** `shakenfist/data/
  database_load_budget.yaml` is what functional CI, the shipped
  Prometheus rules and `sf-ctl database-load` all measure against.
  Raising a number in it to make a check pass defeats every one of them
  at once; if load moved, either fix it or change the model in a commit
  that says so. It is generated —
  `tools/derive-database-load-budget.py` re-derives it and
  `tools/generate-database-load-rules.py` re-renders
  `examples/prometheus-database-load-rules.yaml` from it. A test fails if
  the rules file is edited alone, if the budget's prose drifts from the
  constants in the tool that writes it, or — where promtool is installed
  — if the generated PromQL does not parse. A new consumer must evaluate
  the model against what it was fitted against — nodes and instances as
  `instances_active` reports them, per `_doc.method` in the budget — or it
  will silently compute a different ceiling from the same file. See
  [docs/operator_guide/database.md](docs/operator_guide/database.md#understanding-database-load).

- **The supported host operating systems are declared once.**
  `shakenfist/data/supported_platforms.yaml` is the matrix, and every page
  which restates it -- the installation guide, `python_versions.md` and the
  v0.8 release notes -- brackets its claim with `[//]: # (<kind>: begin)`
  markers that `shakenfist/tests/test_supported_platforms.py` checks against
  the matrix, along with `requires-python` and the under-cloud images the
  functional lanes boot. Four pages used to give four different lists,
  because all that held them together was a comment asking the next editor
  to remember. Adding a platform means a functional CI lane for it too. See
  [docs/operator_guide/installation.md](docs/operator_guide/installation.md).

- **Attribute updates use field masks.** Read
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md)
  before writing an attribute update; a whole-object write races.

- **A guarded UPDATE must be the transaction's first statement.** From
  MariaDB 11.6.2 `innodb_snapshot_isolation` defaults ON, and a
  transaction whose read view was opened by a plain `SELECT` aborts with
  ER_CHECKREAD rather than blocking and re-evaluating. The live MariaDB
  suite runs against 11.8 in the merge queue and catches it there, not
  on the pull request — see
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md#a-guarded-update-must-be-the-transactions-first-statement).

- **SQLAlchemy's `values()` renders an `UPDATE`'s `SET` clause in table
  column order, not call order.** MariaDB evaluates that `SET`
  left to right, so when one assignment's expression reads a column
  another assignment also sets — a running peak read against the
  counter it tracks, for example — `values()` silently uses the
  *column order*, not the order you wrote the keyword arguments in, to
  decide which one sees the pre- or post-update value. Use
  `ordered_values()` and list the one that must read the old value
  first. See
  [docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md#the-peak-high-water-mark),
  where getting this wrong recorded a peak one whole allocation too
  high on every admission.

- **Protobuf enums are generated, not hand-written.**
  `shakenfist/schema/` is the source of truth. Add a member with the next
  available `proto_id`, run `tox -e genprotos`, and never change or reuse
  an existing `proto_id`. Never run `grpc_tools.protoc` directly: the
  tox environment pins the library versions and rewrites the generated
  `import foo_pb2` lines into `from shakenfist.protos import foo_pb2`.
  Moving the `grpcio` pins is a regeneration too, and the whole of what
  `genprotos` writes is committed, not just the families you touched: the
  stubs record the generator which wrote them and a unit test compares
  that against the pin. See
  [DEVELOPER.md](DEVELOPER.md#regenerating-protobuf-and-grpc-code).

- **A new entry point calls `set_caller_identity()` before anything that
  touches the database.** Whether a process may go direct to MariaDB is
  decided by that identity, not by `MARIADB_HOST`; see
  [docs/developer_guide/database_internals.md](docs/developer_guide/database_internals.md#caller-identity-decides-direct-access).

- **Secret-carrying fields are `SecretStr`.** Stringifying one yields
  `**********`; unwrap with `.get_secret_value()` only at named
  boundaries. A `SecretStr` never compares equal to a `str`, and the
  obvious leak assertions pass vacuously — see
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md#secret-carrying-fields-are-secretstr).

- **Native MariaDB ENUM columns freeze their value list at `CREATE
  TABLE` time.** Adding a Python enum member therefore works on a fresh
  install and breaks every existing database with "Data truncated for
  column" — which greenfield CI does not catch. You do not write a
  migration for it, because `_ensure_native_enum_columns()` reconciles;
  see
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md#native-enum-columns-and-python-enums).

- **A long daemon pass that never reaches `idle()` must call
  `pet_watchdog()`.** systemd kills the process at `WatchdogSec`
  otherwise, while it is working normally. See
  [docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md#daemon-liveness-systemd-watchdog).

- **A new on-disk object type declares its `health_dependencies`**, or
  node health will not notice when the storage it lives on fails. See
  [docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md#node-resource-health).

- **In-memory only objects never touch the database**, and **API
  parameter declarations are enforced at import time** — both are easy to
  violate without a local failure. See
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md).

- **Request validation is check-only, so a handler reads the raw body.**
  A declared `boolean` must be read with
  `validation.declared_boolean()`: `if flag:` calls the string `"false"`
  true, which is the opposite of what the published schema promises. The
  exception is a handler which must tell an omitted parameter from an
  explicit false: `provide_dhcp`, `provide_nat` and `provide_dns` on
  network create do, and reading an omitted one as False would take DHCP
  and NAT away from every caller who did not mention them. All of them are
  enumerated in
  [docs/developer_guide/writing_an_endpoint.md](docs/developer_guide/writing_an_endpoint.md).
  A declared `integer` is the same story with
  `validation.declared_integer()`: a JSON string is a valid integer to
  the schema, so a handler which does arithmetic on one, or hands it to
  an object which keeps it, reads it first.

- **An import needs a declaration, not a transitive pin.** Everything
  we import is declared in `pyproject.toml` above the
  `# START_OF_INDIRECT_DEPS` marker, test-only imports included. The
  block below that marker is regenerated from whatever the direct
  dependencies resolve to, so an import resting on it fails the day the
  intermediate library drops the requirement, on a branch which changed
  nothing. See
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md#an-import-needs-a-declaration-not-a-transitive-pin).

- **Events and logs are different channels.** An event is a durable,
  queryable record on an object; a log line is not. See
  [docs/operator_guide/events.md](docs/operator_guide/events.md).

- **Capacity arithmetic lives in three places that must stay in sync**:
  `_compute_reservations()` in the resources daemon, the module-level
  `scheduler._schedulable_threads()` / `_memory_reserved_mb()`, and the
  reconciler's limit-derivation helpers in `mariadb.py`. Changing one
  means changing all three. A fourth rule rides on top, in both
  directions: a figure any capacity filter reads must also be debited
  in `scheduler.PlacementSnapshot.charge()`, or placing a set of shapes
  in one decision spends the same headroom twice through whichever
  figure was missed; and an exemption a filter applies must be applied
  to the charge as well, or the filter and the charge disagree about
  the same node — see
  [docs/developer_guide/subsystem_internals.md](docs/developer_guide/subsystem_internals.md).

- **`agent_state` is written against `power_state`.** The sidechannel
  monitor records what the agent said with
  `Instance.record_observed_agent_state()`, not by assigning
  `agent_state`, and every writer of a paused or off `power_state` writes
  it before `agent_state`. Breaking either leaves `agent_state` reading
  ready on a frozen guest, which the agent operation endpoints gate on —
  see
  [docs/developer_guide/agent_protocol.md](docs/developer_guide/agent_protocol.md#recording-what-the-agent-said).

- **Node error never clears automatically.** `sf-ctl clear-node-error` is
  the operator recovery path; see
  [docs/operator_guide/node_health.md](docs/operator_guide/node_health.md).

- **A raw `create_instance()` in the CI suite needs a `# raw-create:
  <reason>` comment**, or an `ast`-based unit test fails the build. That
  covers a bare reference passed to `assertRaises` as well as a call; use
  `self.create_instance()` instead unless the test must see a 507
  directly. See
  [docs/developer_guide/ci.md](docs/developer_guide/ci.md#creating-instances-in-the-functional-suite).

- **A CI suite request body names declared parameters only.** An
  undeclared body key is refused with a 400 before the handler runs, so
  a functional test which sends one never reaches its assertions —
  which is how the only test of the OIDC audience contract asserted
  nothing for as long as its weekly lane took to run. A derived unit
  test compares the suite's bodies against the declarations; a test
  whose subject is the refusal carries an `# undeclared-body: <reason>`
  comment. See
  [docs/developer_guide/ci.md](docs/developer_guide/ci.md#request-bodies-in-the-functional-suite).

- **A unit test's log output is captured, and a test must not add a
  second log handler to an already-handled logger.** The handlers
  `logs.setup()` installs bind the process's stdout at import time, and
  in a stestr worker that is the subunit result stream: uncaptured, one
  run wrote 82 MB into it and a test which logged heavily ran at
  whatever speed the consumer drained it. Off tox they are
  `/dev/log` syslog handlers instead, contained the same way.
  `ShakenFistTestCase` redirects those handlers per test and reports
  the capture only for a failing test, and fails the test which
  duplicates one. See
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md#a-tests-log-output-is-captured-and-reported-only-if-it-fails).

- **A unit test holds on to what it allocates at its own peril.** The
  suite now bounds a `stestr` run's memory and fails the test which
  grew the worker, so an allocation still referenced from the test
  instance when the test returns is a failure rather than something the
  next test inherits. See
  [docs/developer_guide/standards.md](docs/developer_guide/standards.md#a-test-run-is-bounded-and-growth-is-attributed).

- **The unit suite has a cpu budget, and slowing it down is a line in
  the diff.** The suite's cost is ratcheted in *cpu-seconds*, not
  wall-clock, because the same work takes 1.52x as long on the runner
  pool depending on what it is sharing a node with -- the extra is
  spent waiting for a core, so a wall-clock ratchet would be a flake.
  `tools/bounded-test-run.sh` records the cost and
  `tools/unit-suite-cost-ratchet.py` reports it against
  `tools/unit-suite-cost-baseline.json`; a change that spends more than
  the tolerance wants `--update` and the baseline committed with it.
  A figure is only comparable with one measured the same way, so the
  baseline comes from a coverage-instrumented run (`tox -ecover`) on
  the runner pool, and never from a starved one: re-seed it with
  `--init`, or move it with `--update`, from a run of the pool and
  never from a developer machine.
  There is one answer to how many workers a run has:
  `bounded-test-run.sh` works it out from `SF_TEST_CONCURRENCY` (or
  `nproc`) and substitutes it for the `@WORKERS@` that `tox.ini` passes
  to stestr, so the count stestr uses and the count the memory bound
  divides by cannot disagree. See
  [docs/developer_guide/ci.md](docs/developer_guide/ci.md#the-unit-suites-budget-and-why-it-is-measured-in-cpu-seconds).

- **An unlanded plan may already own the code you are changing.** A fix
  landed across a partially implemented plan has to be unpicked later,
  which is why the automated fixer reads `docs/plans/` before writing
  code and declines when an outstanding phase is the proper home for
  the change. Check
  [docs/plans/index.md](docs/plans/index.md) first; the reasoning is in
  [docs/developer_guide/ci.md](docs/developer_guide/ci.md).

- **Only a commit whose merge queue run passed can be released.** Merge
  through the queue, never around it; see
  [docs/developer_guide/release_process.md](docs/developer_guide/release_process.md#the-ci-gate).

## Documentation

`docs/` is the home for anything a human would also want to read. This
file and `ARCHITECTURE.md` are a summary and an index into it: put new
detail in `docs/` and link to it from here rather than growing either
file. `docs/components/` is an automated import of the sibling
repositories' documentation — never edit it here, fix it at the source.

Conventions for editing the documentation, including the mkdocs nav, are
in [docs/developer_guide/updating_docs.md](docs/developer_guide/updating_docs.md).
