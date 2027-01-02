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
| What traps are there that reading the code will not show me? | [docs/developer_guide/gotchas.md](docs/developer_guide/gotchas.md) |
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
master plan, once per merge recorded in that plan's `Merged` column. Each
pass takes its range from that column, because the default,
`origin/develop...HEAD`, is empty once the phases have merged.
[MERGE-TEMPLATE.md](MERGE-TEMPLATE.md) is the runbook for merging an external
contribution.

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
- A failure reported with the wrong code is a failure nobody
  retries.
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
- A state reconcile runs from an allowlist.
- A key which is present is not a value which is there.
- A claim name is configuration, not a literal.
- A node's name is not a node, and the collection of them is not a
  set.
- A reference is written where the value is resolved.
- A hard delete removes the references which name the object.
- A copy on its way is a copy.
- A credential is minted from the CSPRNG.
- A line logged from a retry loop is rate limited, not flagged.
- A peer which hangs up is not an exception on this node.
- A missing target is an outcome, not a raise.

## Things that will bite you

[docs/developer_guide/gotchas.md](docs/developer_guide/gotchas.md) is the
list of traps which are neither in the code nor in a defect-derived rule,
and it says what each one is and which page owns it. The headlines:

- The database load budget is not a knob
- The supported host operating systems are declared once
- Attribute updates use field masks
- A guarded UPDATE must be the transaction's first statement
- SQLAlchemy's `values()` renders an `UPDATE`'s `SET` clause in table
  column order, not call order
- Protobuf enums are generated, not hand-written
- A new entry point calls `set_caller_identity()` before anything that
  touches the database
- Secret-carrying fields are `SecretStr`
- Native MariaDB ENUM columns freeze their value list at `CREATE TABLE`
  time
- A long daemon pass that never reaches `idle()` must call
  `pet_watchdog()`
- A new on-disk object type declares its `health_dependencies`
- In-memory only objects never touch the database
- Request validation is check-only, so a handler reads the raw body
- An import needs a declaration, not a transitive pin
- Events and logs are different channels
- Capacity arithmetic lives in three places that must stay in sync
- `agent_state` is written against `power_state`
- Node error never clears automatically, and nor does node deleted
- A raw `create_instance()` in the CI suite needs a `# raw-create:
  <reason>` comment
- A pinned create in the CI suite names a node chosen for every
  instance it will hold
- A CI suite request body names declared parameters only
- A unit test's log output is captured, and a test must not add a second
  log handler to an already-handled logger
- A unit test holds on to what it allocates at its own peril
- The unit suite has a cpu budget, and slowing it down is a line in the
  diff
- An unlanded plan may already own the code you are changing
- The network node is configured, not elected
- A whole-tree guard lists its files with git, not `os.walk()`
- Only a commit whose merge queue run passed can be released
- `with_fields()` takes a dict, and silently drops anything else

## Documentation

`docs/` is the home for anything a human would also want to read. This
file and `ARCHITECTURE.md` are a summary and an index into it: put new
detail in `docs/` and link to it from here rather than growing either
file. That is a budget and not a preference — this file is capped at 300
lines and 2500 words, `ARCHITECTURE.md` at 500 and 4000, and
`shakenfist/tests/tools/test_llm_doc_structure.py` fails the change which goes
over. A new entry in either headline list above is a line here and a
section in the page which owns it. `docs/components/` is an automated
import of the sibling repositories' documentation — never edit it here,
fix it at the source.

Conventions for editing the documentation, including the mkdocs nav, are
in [docs/developer_guide/updating_docs.md](docs/developer_guide/updating_docs.md).
