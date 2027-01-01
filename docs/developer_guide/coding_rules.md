# Coding rules learned the hard way

Each rule below came out of a real defect. They are not style
preferences: breaking one has previously shipped a bug. Read this before
touching authorisation predicates, parsers, lookup keys, or metrics.

## Never restate a visibility predicate

A listing endpoint filters; a single-object endpoint cannot, because it has
already resolved the object by the time it knows who is asking. The two must
still agree, so the single-object guard calls *the same function* the listing
filters with rather than open-coding the equivalent test.

For artifacts that function is `namespace_or_shared_filter(namespace, obj)`:
own namespace, a namespace whose trust list names the caller, `system`, or
`shared`. `requires_artifact_access` calls it.

The ownership predicate has a function too, and it is
`api_base.namespace_owns(obj_namespace, caller_namespace)`: the caller's own
namespace, or `system`. `requires_artifact_ownership` is the deliberately
stricter mutation guard and calls it, as do
`requires_instance_ownership`, `requires_network_ownership`,
`requires_operation_ownership`, the label and artifact write routes, and
`safe_get_network_interface`. It consults neither the `shared` flag nor the
trust list: sharing publishes an object for reading, and a trust is a
visibility grant, so neither one hands out a delete button. Creating an object
*in* a namespace that trusts you is a separate question and is still allowed.

Access and ownership are two predicates and not one. Do not reach for
`namespace_or_shared_filter` on a route which changes the object, and do not
reach for `namespace_owns` on a read route — that is the inversion this rule
records, in each direction.

Neither predicate is enforced by memory. The unit test
`test_namespace_ownership_predicate.py` parses every file in the package and
fails the build if the body of `namespace_owns` — any membership test against
a literal naming `'system'` — reappears outside the helper itself. That guard
is what stops the restatement count climbing past the twelve sites #3640 and
#4887 converted; the predicate had been open-coded at all twelve, across
instances, networks, artifacts, labels, agent operations and network create.

This is not a style preference. `requires_artifact_access` used to restate the
rule as `if a.shared and requestor not in [a.namespace, 'system']`, which is
inverted in both directions, and because `arg_is_artifact_ref` resolves a UUID
straight to `Artifact.from_db` with no namespace filter, that decorator was the
only guard on the path. Any caller who knew a UUID could read any namespace's
unshared artifacts. Refuse with `404` rather than `403` so the refusal does not
confirm the object exists, and pair every new refusal test with a control that
shows the same request succeeding when the one thing under test changes.

The same predicate governs how a *name* resolves on the read routes, not just
whether a resolved object is allowed through. `arg_is_visible_artifact_ref`
(paired with `requires_artifact_access`) resolves through
`Artifact.from_db_by_ref_visible_to`, which searches the caller's own
namespace first and only then widens to what `namespace_or_shared_filter`
admits. Two rules to preserve if you touch this:

- The caller's own namespace must win, or sharing an object silently
  retargets every tenant who already used that name.
- Routes which change an object use plain `arg_is_artifact_ref` and resolve
  names narrowly. The ownership guard already refuses the write whichever way
  the object was named, so this is defence in depth rather than the only
  gate — but a name must never resolve into someone else's namespace on a
  route that then deletes what it found. New route, ownership guard, narrow
  ref decorator — the pairing goes together.

The same split applies to *url* resolution, and this is where it was missed.
`Artifact.from_url` filters by `namespace_or_shared_filter`, so it can return
an artifact belonging to whoever shares with or trusts the caller. That is the
right answer for a caller which will read the result and the wrong one for a
caller which will write to it: the upload and cache routes used it to pick a
write target, so a trusted namespace could name the owner's `source_url` and
have its own blob added as the newest version — and because `add_index` ends in
`delete_old_versions`, the owner's older versions went with it. Write paths use
`Artifact.owned_from_url()`, which resolves by ownership and does not create.

Two rules fell out of fixing it, and both generalise past artifacts:

- **A predicate is part of a function's contract, not an implementation
  detail.** If one lookup serves both intents, say which it is in the name and
  make the other one a separate function. A default that silently suits readers
  is how a write path inherits a read's authorisation.
- **Creating and modifying are different grants.** A trust may let a namespace
  *give* you an object it did not have — additive, and the operator guide
  promises it. It must not let that namespace replace what an object you
  already own resolves to. When a route can do either, authorise the two cases
  separately rather than once at the top, and put the audit event *after* the
  check so a refused caller cannot write to the event log of a namespace it is
  about to be told does not exist.

The remaining call sites were narrowed in #3640, and one of them was
worse than the sweep recorded. `LabelEndpoint.post` had been read as safe
because it builds its URL from the request — but `_label_url` accepts
`<namespace>/<label>` and hands back the namespace it was given, so any
authenticated caller could push a version into any namespace's label. The
`requires_admin=True` in its `swag_from` is documentation and enforces
nothing, and the route carried no ownership decorator, so nothing stopped it.
Two lessons worth carrying:

- **"Built from the request" is not the same as "not caller-controlled."**
  The URL was assembled by our code out of a value the caller chose. Follow
  the value, not the construction.
- **A read path can be broken in a way that hides the write path's bug.**
  `LabelEndpoint.get` and `delete` had answered 500 to every request since
  2024 (a pair handed to a filter expecting a string, and a 404 that was
  computed but never returned), so nobody exercised the endpoint hard enough
  to notice what `post` would accept.

The instance path is the case where the obvious narrowing was the wrong fix,
and it is worth knowing why before someone "simplifies" it:

- **Resolving `disk.base` by ownership alone would have broken sharing.**
  Reuse is the entire point of a shared image, and `transfer_image` treats an
  artifact with no versions as "cluster does not have a copy", so giving every
  namespace its own artifact would have meant its own download and its own
  stored copy of every shared image.
- The split is therefore per verb, not per artifact. A visible foreign
  artifact is resolved to a blob and booted from — the same move the label and
  snapshot branches already made — and never fetched into. `owned_from_url()`
  picks the write target; `from_url()` still picks what you may read.

`Artifact.owned_from_url_or_new()` exists for the write paths whose target
namespace is fixed as the caller's own, or already authorised: they have no
two cases to tell apart, so they get the create for free. Routes which accept
a caller-nominated namespace must still authorise creating and modifying by
hand, which is why `owned_from_url()` itself does not create. The artifact
fetch and upload routes both spell the two cases out for that reason, and the
apparent duplication between them is the authorisation rather than a missing
abstraction.

One more lesson, from the review of that change:

- **A sweep is only as wide as the directory it was run over.** The original
  #3640 audit listed three sites because it looked at `external_api/` and
  `operations/`. `Instance.snapshot()` is a fourth, in the core object, and
  neither the issue nor the first draft of the fix saw it. It was not
  exploitable — the URL carries the instance UUID and `type_filter` pins the
  type — but "not reachable today" is an argument for the guard being cheap,
  not for going without it. Grep for the *sink* (`add_index`), not for the
  callers of the resolver you happen to be changing.

## Credential-carrying routes are not logged, not redacted

Two independent loggers see a request body: `app.py`'s `before_request` audit
event, and `log_request` in `base.py`, which merges the parsed body into the
decorated method's kwargs and logs those. Both ask
`api_base.handles_credentials()` — one predicate, in one place — and drop the
whole body when it answers yes.

Redacting by field name was tried and is wrong. `key` means a metadata key
name on most endpoints and a secret on a few, so a name-based rule has to know
which route it is on anyway, and it silently starts leaking the day somebody
adds a route it has not heard of. That is exactly what happened: the federated
exchange's credential field is `token`, which was on neither redaction list,
so identity tokens were logged verbatim at INFO and shipped to the log
aggregator.

Every route which takes a credential lives under `/auth/`. Keep it that way,
or extend the predicate — never the redaction lists.

## A failed RPC names itself, and says nothing else

The database servicer in `shakenfist/daemons/database/main.py` has two ways
to report a failure, and both of them leave the database tier: the gRPC status
detail, which reaches the client inside `str(grpc.RpcError)`, and a reply's
`error` field, which the `mariadb.py` wrappers read back by name. Neither may
carry the exception.

`str(e)` on a SQLAlchemy error is the statement which failed followed by its
bound parameters, and `DatabaseUnavailable` wraps that rendering into its own
message, so a reader which fails closed carries the SQL too. The client folds
what it received into its own exception message and log lines, and the
placement and claim wrappers put a reply's `error` straight into
`add_event()`'s extra -- a tenant-readable record. That is how a `SELECT` and
the uuid bound into it got from the database tier to an instance's event log.

So a handler calls `_rpc_error('<RpcName>')`, which is the whole of what a
client is told, and records the exception here with `ignore_exception()` --
on the node which can act on it, next to the failing query. A handler with
something specific and safe to say is free to say it, as long as it wrote the
message rather than derived it from the exception:
`GetNamespaceClaims`'s `INVALID_ARGUMENT` arm names the argument the caller
got wrong.

The reply's `error` field has a second source which never passes through a
servicer handler's exception: the placement, claim, hold and enqueue
handlers copy it out of a `mariadb._direct_*()` result
(`error=result['error']`). So the same rule binds those functions, and the
gRPC wrappers which build the same shape on the client side: a result's
`error`, or the reason in a returned `(success, error)` tuple, never carries
a database or transport exception. They use `_RESULT_ERROR_DATABASE` or
`_RESULT_ERROR_UNAVAILABLE` and log the exception where it happened. A
validation message the code wrote itself -- a malformed uuid, an unbookable
hold shape -- is still returned, because the caller needs it.

The habit came back one handler at a time as the service grew -- 194 sites by
the time anyone counted -- so
`shakenfist/tests/test_database_servicer_error_details.py` holds it closed
structurally: inside an `except ... as e` handler in that file, the name the
handler bound -- or any name assigned from it, such as `msg = str(e)` -- may
not appear in a `set_details()` or `abort()` argument or an `error=` keyword.
`str(e)`, `repr(e)` and `f'...{e}'` all fail it, because what matters is the
exception reaching the client rather than how it was stringified. The same
test scans `mariadb.py`: in a handler for a SQLAlchemy, gRPC or catch-all
exception, the bound name may not reach `result['error']`, an `error=`
keyword or the reason of a returned tuple.

## A check that runs after the parse is not a check

The endpoint-method decorators are not the outermost thing in a request.
`log_request` calls `get_json(force=True)` before any method body runs, so a
size or shape check written inside a `post()` cannot prevent work that has
already happened. Anything protecting an *unauthenticated* endpoint from
attacker-controlled input has to be an `@app.before_request` hook registered
ahead of `log_request_info` — see `limit_federated_body_size`.

While you are there: `flask.request.content_length` is `None` for chunked
transfer encoding. Treating unknown as small enough lets any caller opt out of
a size limit by choosing a header, so refuse with 411 rather than measuring.

## Two records must not claim one lookup key

`federation.issuer_for_token` resolves a trusted issuer by scanning for a
matching `issuer_url`. Uniqueness on that column is therefore a correctness
property, not tidiness: two live records claiming one URL make which
provider's signing keys are trusted depend on listing order, so an
administrator repointing an issuer would believe they had while some requests
kept verifying against the old JWKS. The create and update endpoints refuse a
duplicate by calling `federation.issuer_claiming_url`, the same function the
resolution path uses.

A check-then-write is not an invariant on its own. `issuer_url` lives in the
attributes row and has no unique index -- and cannot easily get one, because a
soft-deleted issuer keeps its row and its URL is deliberately reusable -- so
both endpoints hold `_issuer_url_lock()` across the check *and* the write it
guards. Without that, two administrators configuring one provider at the same
moment both read "free" and both write. This is the `vsock_cids` pattern from
`instance.py`: where a unique index cannot be the arbiter, a cluster lock
around the check-then-act has to be.

Where it can be the arbiter, it should be. A network interface's `order` is
its per-instance device index, and `interfaces_for_instance()` keys a dict on
it while the libvirt device naming turns it into `ethN`, so it is a lookup key
too. The hot plug endpoint used to read the highest index in use and then
create the interface, and two overlapping plugs both took the same next one;
one of the pair then disappeared from everything that reads the instance
through `interfaces_for_instance()`, which is the hypervisor-side view. The
fix is
`uq_network_interfaces_instance_order_active` plus a re-read and retry in
`NetworkInterface.new()`, which is the shape the MAC collision retry one field
over already had. Prefer that over a lock at the call site: a lock is only an
invariant for as long as every future writer remembers to take it, and the
soft-delete nuance comes out in the wash either way -- `active` is NULL on a
deleted row, and NULLs do not collide, so a deleted interface stops holding
the index it used to have.

The re-read has to see every row the constraint holds, or the retry never
converges. The first version of this fix read the next index through the
state-filtered `find_network_interfaces()`, but a row claims its slot at
INSERT and is given a state only afterwards, so a loser could not see the
sibling which had just beaten it and offered the same index again until its
retry budget was gone. Read a superset of the constraint's key -- here every
row on the instance, whatever its state -- and each lost race moves the next
guess past the winner.

## Put the meter above the expensive thing, not below it

`/auth/federated` is unauthenticated, so every step above the rate limit is a
step an anonymous caller gets for free, as often as they can send. Ordering
there is a security property, and the question to ask of each step is not "is
this cheap?" but "does this touch the database or the network?". Issuer
resolution reads once per configured issuer, so it belongs *below* the meter
even though there are only ever a handful of issuers; only the argument
checks, which touch nothing but the request, belong above it. The original
ordering had this backwards on its own stated logic -- it placed the meter
below the lookup to avoid writing a counter row, when the lookup it was
skipping cost more than the row did. If you add a step to that endpoint, place
it relative to `enforce_rate_limit` on that basis, and say why in a comment.

## A guard has to sit where the exception is raised

`CorruptMappingRule` comes from decoding `bound_claims` or `scopes`, which
only happens on the *attributes* read. `MappingRule.from_db_by_name` reads the
static row and the object state, so wrapping the lookup in a `try` looks like
protection and is none. Before writing a guard, find the raise site; before
believing a regression test, check that the thing it patches is on the path
that can actually fail. Use `MappingRule.policy()` to read the whole policy in
one go when you need more than one field -- it is also the single place to
catch this.

The same guard has to answer differently in different places, and that is not
inconsistency. The exchange endpoint *refuses* a damaged rule, because bound
claims it cannot read are bound claims it cannot check and minting anyway would
be authorising on a guess. `MappingRule.external_view()` *describes* one, with
an explicit `unusable` marker, because the CRUD routes exist to tell an owner
which rule is broken -- raising there turned one bad row into a 500 that hid
every healthy rule in the namespace, and made a successful delete report
failure on the one call that would have cleaned it up. Ask what the caller will
do with the answer before choosing.

The network namespace cases are the same rule read from the other end, and
they are where it is most tempting to get wrong. `ip netns exec` raises
`ProcessExecutionError` with an exit code of its own
(`util_network.NETNS_MISSING_EXIT_CODE`) when the namespace is absent, and
`os.path.exists('/var/run/netns/<uuid>')` looks like it prevents that. It does
not: the namespace can go away between the check and the exec, which is why
`DnsMasq.remove_lease` guards the exception and `restart()`'s pre-check is not
the pattern to copy (issue 4921). `NetworkPingEndpoint.get` is the same guard
answering differently, as the paragraph above asks: a daemon tearing down a
lease *tolerates* a vanished namespace and carries on, while an operator
asking for a ping is *refused*, with a retryable 503, because an empty ping
result is not an answer about the network (issue 5472). Either way the exit
code is read rather than guessed at, so a command which failed inside a
namespace which is there still raises.

## A cleanup step must not be abortable by its own instrumentation

`psutil.Process.wait()` documents `NoSuchProcess` and `TimeoutExpired`, and
`ManagedExecutable._wait_for_exit()` caught both. On Linux it waits with
`pidfd_open()` and falls back to its own `waitpid()` loop for exactly four
errnos, re-raising anything else as a bare `OSError`. A process which has been
SIGKILLed but not yet reaped can still be found by pid while no longer having a
thread group leader, and `pidfd_open()` answers EINVAL in that window rather
than ESRCH -- so roughly once in 1,600 kills on sfcbr, waiting for a dying
dnsmasq threw `OSError` out of `ManagedExecutable.terminate()`. The
configuration directory `terminate()` removes next was left behind, and the
network operation worker caught it as "Ignored error in net_op" and skipped the
rest of that network's node teardown (#4753).

Two lessons, and the second is the general one. Catch what a library's
implementation can raise, not only what its documentation names. And a step
added to make a teardown *safer* -- this wait exists because dnsmasq's
replacement raced the dying process's sockets (#4472) -- must not be able to
abort the teardown it was added to. Observing an exit is instrumentation; when
instrumentation cannot answer, it says so and the cleanup still runs.

## Releasing a lock is not part of the work

`NodeLock.__exit__` was the whole unlock request and nothing else, so a
nodelock daemon which went away between the acquire and the release turned a
*completed* operation into a failed one. On sfcbr during an ordinary rolling
restart, `_apply_delete_on_hypervisor` ran its whole teardown, left the
`with` block, and then raised `ConnectionResetError` out of the unlock: the
instance was gone, the network teardown had run, and the delete operation was
marked failed anyway, so the client retried into an operation which found
everything already deleted (#4902). Three milliseconds later the enclosing
instance lock's release failed the same way.

A context manager's `__exit__` has a second, worse failure mode: an exception
raised there replaces whatever the body raised. The real error becomes a
message about tidying up after it.

So a release failure is logged, not raised — `ClusterLock.__exit__` has
swallowed its own `LockNotHeld` for this reason far longer. For a node lock
that is also *safe*, and the reason is worth stating because it is a property
of the daemon rather than of the lock: `daemons/nodelock/main.py` holds its
lock table as a plain dict local to `main()` and deletes a key before it
answers, so a daemon which cannot answer an unlock has either dropped every
lock it held or has already released this one. There is nothing leaked to
clean up.

The exception is a request which never arrived, because a nodelock has no
lease and so would stay held until its holder exited or the daemon restarted
— and a refused connection is not proof the daemon is gone, since a healthy
daemon with a full listen backlog refuses connections too. `__exit__`
therefore retries the unlock `NODELOCK_UNLOCK_ATTEMPTS` times before it gives
up and logs. The holder's exit is the backstop, not the retry: the daemon
records the requesting process from `SO_PEERCRED` and releases a lock whose
holder has gone, which is what [Node locks](../operator_guide/locks.md#node-locks)
describes. A still-running process whose unlock never arrived keeps the lock,
which is why the retry is there at all.

`UnknownNodeLockReplyException` is deliberately outside
`NODELOCK_TRANSPORT_ERRORS`, the one list of what a restarting nodelock daemon
looks like to a client: a reply which parses but carries no known field is a
bug in this protocol, not a daemon blip, and it stays loud in `__exit__` and in
`health_check_nodelock()` alike.

## A work item has no `wait_for_nodelock()`

Every long-lived daemon blocks in `Daemon.wait_for_nodelock()` before it does
any work, and its docstring says why: the nodelock daemon is briefly unhealthy
during startup or node churn. On an ordinary rolling restart of sfcbr that
window is six to fourteen seconds, and sf-net, sf-resources and sf-sidechannel
all log that they waited it out and then carried on.

A cluster operation running on sf-queues gets none of that. `NodeLock.__enter__`
retries `NODELOCK_ACQUIRE_ATTEMPTS` times over well under a second and then
raises `NodeLockUnavailable`, and a `dispatch_task()` handler which catches
`Exception` and calls `enter_error_state()` turns the same self-healing
few-second blip into a terminally errored operation --
`node_net_op.dispatch_task` did, on a `network_destroy` whose
`_apply_delete_on_hypervisor` takes a node lock (#5058).

So a task which takes a node lock catches `NodeLockUnavailable` *before* its
general handler and spends `defer_with_backoff()`'s retry budget on it, erroring
out only once the budget is gone. That is the same shape
`artifact_fetch_op._image_fetch` uses for a transient upstream fetch, and it is
the work-item path's equivalent of the daemon's wait: the operation goes back to
`queued` with a delay rather than occupying a worker thread for the duration.
Note that the budget is shared with the dependency-wait defers the dispatchers
spend on the same `defer_count`, so an operation which already waited on a
dependency has less of it.

The classification matters more than the retry. `NodeLockUnavailable` means
"this node's own lock daemon did not answer", which says nothing about whether
the work would have succeeded; anything else out of the task is a failure of the
work and is still terminal on its first occurrence.

## Fail closed on a field, not on a formatting accident

A reply that says "this went wrong" must say so in a field set only on the
success path. `CountFederatedAttemptReply` used to signal failure by carrying a
non-empty `error`, and the client read anything else as an answer -- so an
exception raised with no args, whose `str()` is empty, arrived as
`attempts=0, error=''` and was read as "nobody has tried this minute, allow".
That is the one direction a rate limiter must never fail, on the one endpoint
anybody may call.

Both federation replies now carry `bool ok`, set only where the work actually
succeeded, and the client tests that. `error` is diagnostics. When you add an
RPC whose reply has a permissive-looking default -- a zero count, an empty
list, a `False` that means "go ahead" -- carry an explicit success field rather
than inferring one, and write the test that returns the empty-error reply and
asserts the refusal. The invariant is not that today's code produces a message;
it is that no reply can be mistaken for a permissive one.

## A state an object can leave is not a terminal state

A guard which asks "is this object gone?" must answer yes only for a state the
object cannot leave. The namespace delete handler used to count an instance in
`error` as already gone, alongside `deleted`. But `error` is where an instance
whose delete failed ends up, and that instance still holds its disks, its
interfaces and its placement. Its row is reachable only through its namespace,
so deleting the namespace over the top of it left a row with no owner and
nothing which would ever sweep it (issue 4847).

Worse, the refusal expired into permission. A failing delete walks
`delete-wait` -> `delete-wait-error` -> `error`, and only the middle state
blocked, so a caller who retried the namespace delete a moment later got
through over exactly the instance the first refusal had protected.

The same handler had the same hole for networks, and there the trap carries a
name which invites it. `Network.is_dead()` answers yes for `deleted`,
`delete-wait` and `error`, and it is right to: "dead" means "do not act on this
network". It does not mean "this network is gone": a network in `delete-wait`
or `error` still holds real resources, and
[the state machine](state_machine.md#networks) names what each of them holds
(issue 4863). So a guard asking whether a network is gone must test
`state.value == STATE_DELETED` itself rather than call `is_dead()`, however
much the helper's name reads like the question being asked. A predicate named
for one question is not an answer to a different one.

When a guard lists the states it lets through, check each one against the
state machine: can an object leave this state, and does it still hold anything
while it is in it? `deleted` is the only state which answers no to both.
Test the guard against every state on the failing path, not just the one the
guard was written for: each of those is a moment a caller can retry. See the
comment in `AuthNamespaceEndpoint.delete()` in `shakenfist/external_api/auth.py`.

## `or []` is a decision about what a failed read means

`mariadb.get_objects_by_state()` returns `None` when the read failed and `[]`
when nothing matched, and says so in its docstring. Every `or []` at a call
site erases that distinction, and the erasure is not neutral: it asserts that
the caller treats "we could not find out" and "there is nothing" the same way.
Sometimes that is true. Decide it deliberately, because for one caller in this
codebase it was catastrophically false.

`get_active_blob_uuids()` ended in `or []`. The cleaner uses its result as a
*complement* set -- it unlinks every blob file on disk whose uuid is not in the
list -- so a failed read arrived as "no blobs are active", which is an
instruction to delete the node's entire blob store. The trigger was not exotic:
an oversized `GetObjectsByState` reply (issue 3638) is a non-retryable
`RESOURCE_EXHAUSTED`, raised as-is by `_grpc_call`, mapped to `None` by the
client wrapper, and flattened to `[]` one line later. The same call in the
cluster daemon only ever *iterates* the list, so there the empty list was
merely a skipped pass. One accessor, two callers, opposite consequences.

So the rule is about the caller, not the accessor. Before collapsing an error
into a value, ask what each caller does with it. A caller that iterates can
usually tolerate a skipped pass -- catch explicitly, log, and move on. A caller
that complements, gates, or diffs against the list cannot, and must see the
failure. `get_active_blob_uuids()` now raises `exceptions.DatabaseUnavailable`,
which is the same shape as the fix for issue 3373 (an unreachable database must
not be indistinguishable from a missing object) and gets the REST path a clean
503 for free via `handle_database_unavailable`.

The blob store was not the only spool with a complement-set sweep over it.
`get_uploads()` had the same `except OperationalError: return []` on its direct
path, and the cleaner unlinks every file in a node's upload directory whose
uuid is not in the node-filtered list, so a lock wait timeout deleted the whole
spool (issue 5425). Finding the second one took an audit rather than an
outage, which is the argument for auditing the rest: the pattern is a *shape*,
not a fact about blobs.

A sweep that reads a work list has a quieter version of the same problem: it
does not delete anything wrongly, it just does nothing, reports a healthy pass
over an empty queue, and lets the backlog grow -- which in issue 3638 grew the
very reply that could not be read. `_sweep_work_list()` in the cluster daemon's
scheduled tasks is the shared answer: a failed read returns `None`, is counted
into `cluster_sweep_work_list_failure_streak`, and is logged as a skipped pass.
The general form: **silence is not success, and an empty result set is not the
absence of an answer.**

A failed read from the `mariadb` client therefore arrives as an *exception*,
not as a return value. `_grpc_call()` raises `exceptions.DatabaseUnavailable`
once its retry budget is spent, and `exceptions.DatabaseCallFailed` (a subclass
of it) for a non-retryable status code -- `INTERNAL`, `INVALID_ARGUMENT`,
`RESOURCE_EXHAUSTED` and the rest. Neither is a `grpc.RpcError` subclass
(issue 3373), so neither can be caught by the wrappers' `except grpc.RpcError`
clauses and turned into the `None`/`False`/`[]` they use for a missing object.
Code which is meant to ride out a database that cannot answer catches
`DatabaseUnavailable` explicitly and says so; `Daemon.check_daemon_state()` and
`ClusterLock.__enter__` are the examples to copy, and because
`DatabaseCallFailed` is a subclass they need no second clause *for safety*.

They may need one for progress. `DatabaseUnavailable` is transient and
tier-wide; `DatabaseCallFailed` is usually permanent and specific to the one
call. A handler which answers the first by pausing and retrying the *same*
work -- a dispatcher which sleeps with the item still at the head of its
queue, a drain which puts the batch back where it was, a scheduled job left
due so it sorts first next cycle -- will retry a refused call forever and
starve everything queued behind it. Catch `DatabaseCallFailed` by name ahead
of such a handler and treat it as a per-item failure: skip the item, count it
failed, or log it and carry on. The network dispatcher's routing loop, its
Dequeue, its `_release_claims()`, `_run_due_scheduled_jobs()`,
`_grpc_hard_delete_objects()` and sf-queues' main loop all do, and each has a
test raising `DatabaseCallFailed` beside the one raising `DatabaseUnavailable`.
The two Dequeue loops are the ones to study for the shape that is easy to
miss. sf-queues' outage handler waits until the tier is healthy, and a tier
which refused a call *is* healthy, so the wait returned at once and the loop
reissued the same Dequeue with no sleep. sf-net's paused five seconds and
reissued it, which looks like a bound and is not one. A refusal in either now
backs off as an empty queue does.

What needs the clause is an *unbounded* retry of the same work, and a sleep
between attempts does not bound it: ask what stops the retry, not how often it
runs. A retry with a bound of its own does not need the clause: sf-queues' `Job.execute()` leaves a refused item
claimed, so the stuck-row reaper retries it and errors it after
`CLUSTER_OP_MAX_ATTEMPTS`, and a one-shot worker holds nothing up while it
waits. `ClusterLock.__enter__` likewise retries a refused acquire only until
its caller's timeout, sleeping between attempts. Each still fails closed, and
each stops.

The same question has a second direction: a fail-safe reader's answer is only
as bounded as the loop which consumes it. `is_vsock_cid_in_use()` answers "in
use" for a read which did not happen, which is the right answer for one draw
and was the wrong answer for `_allocate_vsock_cid()`'s `while`, where during
an outage every draw came back "in use" and the loop spun at full speed inside
the cluster-wide `vsock_cids` lock, blocking every other allocation on the
cluster for as long as the database was down (issue 5208). That is also why
the gRPC half of that reader kept the narrow clause after its siblings were
widened: closing it would have reproduced the spin on the other transport.
Bound the caller first — a draw count and a deadline inside the lock's own
timeout, raising when they are spent — and the reader can then fail closed on
`DatabaseUnavailable` like everything else. A fail-safe which cannot be
widened is usually telling you the loop above it has no bound.

There is a third direction, and it is about who reads the answer. A fail-safe
is a decision made on a caller's behalf, so it is only honest for a caller
which *acts* on it. `has_pending_cluster_operation_target()` answers "pending"
for a read which did not happen, which is right for the blob reapers, the
network maintain pass and `Network.delete()`: they act on "not pending" by
deleting or reconciling, and deferring costs a pass. The same primitive backs
the `has_pending_operations` field of the instance, network and artifact
views, and there the caller does not act on the answer at all -- it publishes
it. A client cannot tell a fabricated `true` from a real in-flight operation,
so it waits on an idle object instead of retrying, and the one thing a view
can honestly say about a read it could not make -- a 503 -- is the one thing
the fail-safe prevented it from saying (issue 5214). So a reader with both
kinds of caller carries a `raise_on_error` parameter: the fail-safe stays the
default for the gate, and every caller which only reports the answer asks for
the exception. `latest_cluster_operation()` and
`get_cluster_operation_targets_for_object()` are the same shape.

`UNIMPLEMENTED` arrives as a `DatabaseCallFailed` like every other
non-retryable code (issue 5019). It is how an sf-database older than an RPC
answers, so the wrappers with a mixed-version fallback have to recognise it:
they test `DatabaseCallFailed.code()`, which is a method rather than an
attribute for that reason, and re-raise every other code. A wrapper *without*
such a fallback must not report it as absence either -- the call did not
happen, so it failed.

So a `None`/`False`/`[]` return from a wrapper now means one of two things: a
genuinely absent object, or a failed read from one of the wrappers which
report a failed read *distinguishably* and catch `DatabaseCallFailed` to keep
doing so -- `get_state_checked()`'s `(False, None)`, the `None`-rather-than-`[]`
list readers behind `_log_failed_read()`, and the documented fail-safes such as
`_grpc_is_vsock_cid_in_use()`. If you add a wrapper to that set, say in a
comment why its sentinel cannot be confused with an answer. If you cannot say
that, let the exception propagate. Prove either shape with a test that sets
`side_effect = DatabaseUnavailable(...)` or `DatabaseCallFailed(...)` rather
than a `None` return.

Having covered both, do not then treat them alike inside a loop. The two shapes
differ in blast radius. A `None` return is per-reply, so the next object type is
still worth reading. A `DatabaseUnavailable` is tier-wide: every remaining read
will fail identically, and each will spend a full `_grpc_call` retry budget
before it does. Continuing therefore costs one budget per iteration, and both
the deleted-object sweep (28 object types) and orphan reconciliation run inside
a single scheduled job whose watchdog is only petted *between* jobs. The
tolerant `continue` that is right for the per-reply case would turn a database
outage into a `SIGABRT` of the elected cluster maintainer and a lock failover.
Continue on the per-reply shape; stop the loop on the tier-wide one. The
general form: when one read becomes N reads, recompute the caller's worst-case
wall time rather than inheriting it.

And when you stop a loop early, ask what it does to whatever is behind the stop.
Both of those loops iterate a fixed list of object types from the start of the
list every pass, so `break` on its own would mean a single persistently slow
type hides every type after it forever -- and the backlog that then accumulates
makes that type slower still, which is the #3638 ratchet rebuilt one level up.
They keep a resume offset and begin the next pass after whichever type stopped
the last one, so the pass stays bounded *and* every type is reached within a
bounded number of passes.

The same rule applies to the reply itself, one layer down. A gRPC reply whose
only payload is a `repeated` field has nowhere to put "the read failed", so
returning `object_uuids=uuids or []` from a servicer hands the client the same
ambiguity the `or []` at a call site does -- except the client cannot even see
that a decision was made. `DatabaseServicer.GetObjectsByState` did exactly this,
which left the blob-store deletion hazard fully reachable through the *likelier*
failure (MariaDB down while sf-database is up and answering) after the
client-side half had been fixed. Signal it on the status instead:
`context.set_code(grpc.StatusCode.UNAVAILABLE)` for a transient database error,
which `_grpc_call` retries and converts to `DatabaseUnavailable`, and `INTERNAL`
for a handler bug, which is non-retryable and so becomes a `None` return. When
you fix an empty-means-failure bug, check both ends of the wire.

And check every operand of the decision, not just the one that led you there.
The cleaner's test is an *or*:

```python
if (blob_uuid not in active_blob_uuids
        or blob_uuid not in all_node_blobs):
    os.unlink(entpath)
```

Hardening `get_active_blob_uuids()` fixed the first operand and left the store
exactly as deletable through the second, which reads the node's own blob
locations and flattened failure to `[]` at all three layers. Worse, the second
operand fails *more* often than the first, because a plain MariaDB
`OperationalError` -- a lock wait timeout, a deadlock, a dropped connection --
breaks it while sf-database itself stays healthy and answers everything else
normally. A guard on one input of a multi-input decision is not a guard on the
decision. Enumerate the inputs, and write the negative-control test for each.

That said, the fix is per-caller and not per-accessor, so it does not follow
that every accessor should raise. `get_references_from()` still collapses a
failed read to `[]`, deliberately and with the reasoning in its docstring,
because every one of its callers iterates. The complement-set caller gets its
own raising accessor, `get_node_blob_uuids()`, built on the truthful internal
`_get_references_from()`. Two accessors over one read, named for what their
callers may assume, beats one accessor with a `raise_on_failure` flag that
every call site has to remember to set.

## A reply with nowhere to say it failed is not an answer

The rule above is about the client. This one is about the other end of the
same call. A `DatabaseService` handler has exactly two ways to report a
failure: a gRPC status code, or a field in the reply. A handler which catches
an exception and answers an OK status with a reply that has no such field --
an empty list, a zero count, `found=False` -- has told the client wrapper a
lie it cannot detect, and the wrapper returns it as data. Fixing the caller
cannot help, because there is nothing for the caller to test.

`CountReferencesTo` answered `CountReply(count=0)` for every exception. Both
blob reapers delete a blob whose reference count is zero, so a database error
on one gateway arrived at every node as a genuine-looking "nothing uses this
blob" (issue 5181). `GetReferencesTo` was the same defect on the list rather
than the count: `Blob.locations` *is* that read, and the cluster daemon marks
a created blob errored -- permanently -- when it has no remaining locations
and therefore no possible replication source, so one `OperationalError`
condemned every blob the pass examined (issue 5186).

So: set `UNAVAILABLE` for a transient MariaDB failure, which `_grpc_call`
retries and then surfaces as `DatabaseUnavailable`; `INVALID_ARGUMENT` for a
request this build cannot decode, which is a bad request and not an object
with nothing attached to it; and `INTERNAL` for an unexpected exception,
which no retry improves. Move the `_direct_` accessor in the same change, or
the exception never reaches the handler at all -- it has been flattened into
the sentinel on the way out, and the handler's new status arm is dead code.
`GetObjectsByState`, `ListUnclaimedWorkQueueRows` and `GetReferencesTo` are
the worked examples.

A handler which already sets a status is not thereby fixed, which is the half
of "move the accessor in the same change" that is easy to read past.
`GetNodeDaemonState` had an `INTERNAL` arm all along and so never appeared in
the registry below, but `_direct_get_node_daemon_state()` returned `None` for
an `OperationalError` *and* for a row which is not there, so the exception the
arm exists to catch was never raised and the handler answered an OK
`found=False`. The client maps that back to `None`, callers read an absent
daemon row as "that daemon is not running", and the blob fetch path drops a
location on it -- so one unreadable read condemned every copy of a blob
(issue 5419). The list-shaped version of the same thing was wider still:
`FindInstances`, `FindArtifacts`, `FindNetworks` and `FindNetworkInterfaces`
were made consistent about setting `INTERNAL` by issue 4944, and all four
accessors beneath them still ended `except OperationalError: return []`, so
an unreadable instance listing arrived at the namespace delete guard, the
blob in-use map and the node cascades as a successful RPC which found
nothing (issue 5471). The registry is derived from the handlers' `except`
arms, so it cannot see this shape: ask what the accessor below the handler
returns, not what the handler would do with an exception. For the
`_direct_find_*` family that question is now asked by a second registry,
`FIND_ACCESSOR_SILENT_ARMS` in the same test file, derived from `mariadb.py`
rather than from the servicer.

A deliberately *fail-safe* value is a legitimate answer and stays:
`IsVsockCidInUse(in_use=True)` never hands out a CID which may be taken. The
difference is recorded per handler in `SILENT_FAILURE_ARMS` in
`shakenfist/tests/test_database_servicer_silent_failures.py`, which derives
the set of silent handlers from the servicer source. A new one fails the
build until it is converted or registered with its reasoning; a converted one
fails the build until its entry is deleted.

## A failure reported with the wrong code is a failure nobody retries

The rule above is satisfied by *any* status. This one is about choosing it.
`_grpc_call` retries `UNAVAILABLE`, `DEADLINE_EXCEEDED` and `CANCELLED`, and
fails the call on its first attempt for everything else. A handler which
answers `INTERNAL` for a transient MariaDB error has therefore told the truth
and still broken the caller: it has opted out of the retry budget, and out of
the `round_robin` balancing that would have asked a gateway whose own MariaDB
connection still worked.

`GetInstance` read with `strict=True` so a MariaDB error could not present as
`found=False` -- the cleaner deletes an unknown domain's disks on a miss -- and
then answered `INTERNAL`, which is equally not-a-miss and additionally not
retried. A two minute loss of the database network on a six node cluster failed
423 instance reads outright, each of which had five surviving gateways to ask
(#5452). The guarantee was never the problem; `UNAVAILABLE` keeps it and
restores the retry.

Two things follow from the same issue. The first is that the fix does not
belong in `_grpc_call`: its non-retryable handling is deliberate, because a
non-retryable code must not reach a wrapper which would translate it into
`None`, `False` or `[]` (#3373). The second is "move the accessor in the same
change" once more, in its sharpest form.
`_direct_get_network_floating_gateways()` deliberately did not swallow errors,
but it let SQLAlchemy's `OperationalError` out unwrapped, so the handler's
bare `except Exception` was the only arm it could land in -- an arm naming
`exceptions.DatabaseUnavailable` would have been dead code. A handler can only
classify an exception it can name.

`TRANSIENT_AS_INTERNAL` in
`shakenfist/tests/test_database_servicer_transient_status.py` is the inventory,
derived from the source: a handler which calls a `mariadb.py` function that
raises `DatabaseUnavailable`, without an arm naming it, fails the build until
it is converted or registered. A registered entry is `deliberate` -- the
failure is reported in the reply body on purpose, as `GetClusterConfig` does
with `read_failed` -- or `unconverted`, which is the remaining worklist.

## Cluster CI tests only run in the merge queue

The functional cluster lanes in `Functional tests` -- everything under
`deploy/shakenfist_ci/cluster_ci_tests/` -- are skipped on `pull_request` and
run on `merge_group`. A green PR therefore says nothing about whether those
tests pass, or whether they can even reach their first assertion. Some lanes
do not run in the merge queue at all, only weekly: the Ubuntu base image, the
`slim-tier` topology with Kerbside, and a single machine (see
[Merge lanes and weekly lanes](ci.md#merge-lanes-and-weekly-lanes)). The
Ansible modules and Node lifecycle suites (`ansiblemoduletests.sh` and
`nodelifecycletests.sh`, shell scripts rather than `cluster_ci_tests/`
lanes) also run only weekly, so neither a pull request nor a retest in the
merge queue exercises them. To run any of those against a branch, dispatch
`scheduled-tests.yml` on it.

`cluster_ci_tests/test_federation.py` sat through four commits registering a
trusted issuer with an `http://` `jwks_uri` while the API had refused
non-HTTPS `jwks_uri` since the object was added. Every test in the class died
in `setUp` on a 400, and nothing said so until the branch entered the queue.

Two habits follow. When you add or change a cluster CI test, run it, or at
minimum drive the validator it depends on directly -- these tests import
cleanly given `pip install shakenfist-client testtools oslo.concurrency
prettytable` in a scratch venv, so "the client is not installed" is not a
reason to skip verification. And when a test needs input that a validator
rejects, the validator is usually right: change the test, never carve a
loopback or test-only exemption into a security check. If that makes the test
unrunnable, make it skip loudly and file the issue -- see #3639 for the JWKS
certificate case.

That issue is a worked example of how the second habit tends to resolve. The
test needed the cluster to trust a certificate it had minted, and the tempting
fix was a test-only exemption in the deploy. What it became instead was
`FEDERATION_JWKS_CA_BUNDLE` -- extra trust anchors for JWKS fetches, which a
self hosted Authentik or Keycloak needs anyway -- with CI as its first user.
When a test cannot run because a security check is doing its job, the useful
question is usually "what would a real operator need here", not "how do we get
around this in CI".

Two traps it also left behind, both of which cost a debugging round:

- **`ssl.create_default_context(cafile=...)` replaces the system trust store
  rather than adding to it.** Build the default context and then call
  `load_verify_locations` on it. The wrong spelling passes every test that
  only checks the new anchor is present.
- **Python 3.13 enables `ssl.VERIFY_X509_STRICT` by default**, so a leaf
  certificate with no Authority Key Identifier is refused with "Missing
  Authority Key Identifier". If you generate certificates in a test, give
  them AKI, SKI and basic constraints -- and be aware the symptom is
  indistinguishable from the CA not being trusted at all.

### If a cluster test can run on one node, share it with the smoke suite

`cluster_ci_tests/test_database_tier.py` landed with two independent defects at
once (#3694, #3708) and blocked the merge queue for four days, because the
merge queue was the first place it ever ran. Both defects were reproducible on
a single node.

The two suites are disjoint directories -- `smoke-ci.conf` discovers only
`smoke_ci_tests/`, `cluster-ci.conf` only `cluster_ci_tests/` -- so "add it to
smoke" cannot mean moving it without losing the multi-node coverage. Define the
test bodies once in a mixin under `deploy/shakenfist_ci/` (not in either suite
directory, or stestr collects it twice from one run) and subclass the mixin
from both suites. `database_tier.DatabaseTierTestsMixin` is the worked example:
the two tests needing one sf-database run in both, and the load-balancer test
needing N>=2 stays in the cluster suite where its skip is honest.

Prefer this whenever a cluster test's preconditions are met by the single-node
`localhost` topology. Sometimes that topology is also the *better* test: the
API and sf-database share a machine there, so it is the most exposed to the
direct-MariaDB routing regression #3708 was about.

The smoke and guest suites are the same problem with the same answer, and
`test_agentops.py` is where it has now been answered twice. Issue 4318 moved
the interface hot plug tests both suites ran into
`instance_hotplug.InstanceHotplugTestsMixin`; issue 5244 moved the six agent
operation tests which were still duplicated behind it into
`agent_operations.AgentOperationTestsMixin`. The cost of the second had
already been paid by then: `a0cc243ad` fixed a shared poll clock in the smoke
copy only, and the guest copy's failures were roughly 9% of merge-queue runs
until somebody read the two files side by side. Both mixins are held in place
by `shakenfist/tests/tools/test_ci_agentops_shared.py`, which fails if either suite
class stops inheriting one, shadows a shared test, or grows a test of its own
which is not on its allowed list -- so a test which belongs to both suites
cannot be written into one of them without the pull request saying so.

### tearDown runs before addCleanup, and the base class already deletes

`BaseNamespacedTestCase.tearDown()` deletes every instance in the namespace and
blocks until they are gone, swallowing `ResourceNotFoundException` as it goes.
testtools runs `tearDown()` *before* the `addCleanup` stack:

```
ORDER: ['tearDown', 'cleanup_from_test', 'cleanup_from_setUp']
```

So `self.addCleanup(self.test_client.delete_instance, uuid)` in a namespaced
test can only ever 404, and unlike tearDown's own deletes it is not guarded --
it fails the test after the assertions have passed. This is what kept
`test_instance_get_fetches_the_attributes_row_once` red even once its
measurement bug was fixed. Do not register instance cleanups in a namespaced
test; the base class already reaps them. Reserve `addCleanup` for state the
base class knows nothing about, such as the host devices in
`test_stray_vxlan.py` or a namespace the test made itself.

The last thing `tearDown()` does is delete the namespace, so anything
reached through a `/auth/namespaces/<namespace>/...` route -- a key, a
claim, a federation mapping rule -- has to be removed *before*
`super().tearDown()` is called, not from a cleanup. `ClaimAPIMixin` in
`test_namespace_claims.py` and `TestLoki` in `test_loki.py` are both
written that way, and both say why in a comment.

That was not true until 2026. `_remove_namespace()` asked whether a
namespace name was `in` the result of `get_namespaces()`, which is a list
of `external_view()` dicts, so the answer was always no and no namespaced
test deleted its namespace for six years. The rule above was correct
advice for the wrong reason, and it will be correct advice for the right
one only as long as the comparison stays fixed --
`smoke_ci_tests/test_ci_harness.py` is what holds it there. When a
helper's failure mode is to succeed quietly, the guard has to assert the
effect on the cluster rather than that the helper returned.

## A signal handler only sets flags

Python runs a signal handler on the main thread, between any two of that
thread's bytecodes, so the handler shares every lock the main thread might be
holding at that instant -- and a non-reentrant one it needs means waiting for
itself forever. Logging takes one (the Loki handler enqueues under the logship
spool's lock, and the main thread logs all the time), and so does the
database client. sf-api's drain handler logged and deadlocked its worker until
gunicorn SIGKILLed it (#3495). Every daemon's `exit_gracefully()` logged and
wrote its state to the database, and sf-database, stopping under a slow
MariaDB, never got as far as its drain (#4601). Neither looked wrong.

A handler assigns, writes the abort file with `daemon.write_abort_file()`, or
calls a function marked `@signal_safe` (`shakenfist/util/signals.py`); the
main thread notices and does the real work. `tools/check-signal-handlers.py`
enforces this in pre-commit for every `signal.signal()` handler and, through
`@signal_safe`, every helper they call. When it cannot see that a call is
safe -- `Event.set()` on an event only another thread waits on -- end the
line with `# signal-safe: <why>`, and make the why something a reviewer can
check.

## A column-to-column comparison has no bind processor

SQLAlchemy coerces a *bound* value through the column type on its way into
the statement. It cannot do that for a comparison between two columns,
because there is no Python value to coerce. Any join whose two sides store
the same logical value in different physical forms therefore matches
nothing, silently, and a query that returns no rows is
indistinguishable from a feature with no work to do.

Both of `object_states`' join columns have that problem:

* `object_states.object_uuid` is a `sa.String` object key holding the
  dashed uuid form (or, for a namespace, its name), while the static
  tables use `sa.Uuid`, which is undashed CHAR(32) on MariaDB. Join through `_dashed_uuid_expr()`, never a bare `sa.cast`.
* `object_states.object_type` is `sa.Enum(ObjectType)`, which SQLAlchemy
  stores by enum *name* (`'NET_OP'`), while the operation and object
  tables carry the enum *value* (`'net_op'`). Bind an `ObjectType`
  member; do not compare the two columns.

The second is the subtler one, because binding a plain `'net_op'` string
*does* work -- `ObjectType` subclasses `str`, so the member and its value
hash identically in the Enum type's `_valid_lookup` -- which makes every
other `object_states` query in `mariadb.py` correct by accident and makes
the broken join look like all of them.

The two coalescing primitives in `mariadb.py` had both defects in one
`ON` clause, each individually fatal, and shipped that way for three
months of green CI (issue #3878). Every test mocked either the primitive
or the engine, so nothing ever ran the statement against a table. The
operator-facing symptom was documented before the cause was: the
`coalesced sibling ops` event simply never fired. Both queries now share
`_coalescible_states_join()`, and `shakenfist/tests/test_mariadb_coalescing.py`
runs them against a real database.

The general rule: a query which can fail by matching nothing needs a test
that proves it matches something. Asserting the statement's *shape*
against a mocked engine cannot do that, and neither can a test that
rewrites the query to suit sqlite -- register the missing SQL functions
instead, so the statement under test is the statement that ships.

The same rule has a write-side form, and it cost longer to find. A test
which mocks the write helper and asserts it was *called* the right number
of times proves nothing about what the database kept. The v1
`cluster_operation_targets` table declared `unique=True` on
`operation_uuid` alone, so a multi-target operation's second and third
target rows raised `IntegrityError`, which the writer swallowed as
idempotency -- one row stored out of three. The test enqueued a hot plug
and asserted three calls with the right arguments, and passed, for months.
The symptom surfaced from the network side only: the first declared target
is the one that survives, so instance-side gates read correctly while
`has_pending_cluster_operation()` on the network returned False and the
network maintainer recreated a bridge an in-flight operation was about to
build. A constraint is part of the statement under test; a call count is
not a row count. What holds the invariant now is structural rather than a
test: every target travels as one `targets=` list into
`create_and_enqueue_cluster_operation`, written in the same transaction
as the operation, and the table's uniqueness is the composite
`uq_cot_op_target` on operation and target.

## A uuid column's type is `uuid_column_type()`, never a bare `sa.Uuid()`

`sa.Uuid()` decides how to bind, read and render itself per dialect.
SQLAlchemy 2.0 treated MariaDB as having no native UUID type, so every
`sa.Uuid()` column became CHAR(32) holding undashed hex, and that is what
every existing Shaken Fist table contains. SQLAlchemy 2.1 made the MariaDB
dialect report native UUID support, and a bare `sa.Uuid()` stopped
converting: `uuid.UUID` binds reached the driver unconverted instead of as
the hex those CHAR(32) columns hold, reads came back as plain strings, and
newly created columns would have been MariaDB `UUID`. Nothing raised. The
coalescing keys on `cluster_operations.network_uuid` and `node_uuid`
simply matched no rows, and the SQLAlchemy 2.1 upgrade failed only in the
merge queue, as the coalescing cluster tests reporting the #3878 symptom
again.

`shakenfist.schema.sqlalchemy.uuid_column_type()` returns
`sa.Uuid(native_uuid=False)`, which keeps the CHAR(32) behaviour on every
SQLAlchemy version. Use it for every uuid column, including the
`SQLNativeUUID` marker's (whose name predates this and is misleading: it
has never been a native UUID). `shakenfist/tests/test_uuid_column_type.py`
builds every table `mariadb.py` defines and fails on any `sa.Uuid` column
that could go native, and checks the bind, result and DDL behaviour
against the MariaDB dialect itself. The sqlite-backed coalescing tests
could not catch this: sqlite has no native UUID, so a bare `sa.Uuid()`
still behaves there exactly as it used to on MariaDB.

## A frozen model is not a deep frozen model

`mariadb.get_<type>()` returns a Pydantic model with
`model_config = ConfigDict(frozen=True)`, and that model is the one
entry the process-wide static object value cache holds for its whole
TTL. Every reader in the process gets the same object. `frozen=True`
stops attribute *assignment* on it; it does not stop mutation of the
*contents* of a list or dict field. So `data.commands.pop(0)` succeeds,
and it edits what every other reader on the node is about to see.

Two obligations follow, and they are two different obligations:

* **Copy the container you hand out.** A `_db_get()` or
  `_static_values_to_dict()` copying `list(data.commands)` is the
  containment boundary. Without it, every object built from one cache
  hit shares one list, so a mutation anywhere is a mutation everywhere
  until the entry ages out.
* **Do not mutate an element of a container you were handed.** The copy
  above is shallow, which is deliberate -- a deep copy would defend
  against a mutation no code performs and would cost an allocation per
  element per read -- so the dicts inside a copied list are still the
  cache's. Consume a command list by copying it and popping the copy,
  the way `SideChannelExecutorJob.__init__` does; build the dict you
  intend to edit locally, the way `add_result()`'s callers do.

`SideChannelExecutorJob` did the popping (issue #3516, PR #3970). It
aliased `agentop.commands` as its work queue and popped each command as
it dispatched, which drained the operation and, through it, the cache.
The visible damage was an inverted decision: `operation_is_retryable()`
opens by refusing an empty command list, so a single-command `get-file`
declared itself unretryable the instant its only command went out --
precisely the operation shape the retry path exists for. The second
consequence was quieter: `NodeAgentopOp._preflight()` iterates the same
list looking for `put-blob` commands whose blobs it must make local, and
against a drained cache entry it would find none and skip the
preparation with nothing logged.

Note what did *not* catch this. The class is covered by unit tests which
build the executor and drive a dispatch, but they hand-set
`job.commands` rather than going through the constructor, so the alias
was created in a line no test executed. A regression test for this class
of bug has to build the object the way production does and then assert
on what a *second* reader sees.

The static-values models with container fields today are
`AgentOperationData.commands` and `InstanceData`'s `disk_spec`, `video`
and `side_channels`; all four are copied at their boundary. A new
container field on a cached model joins that list.

## A per-item convenience wrapper does not belong in a loop

`instance_usage_for_blob_uuid()` answers "which instances use this
blob?". It does so by calling `instance_blob_usage()`, which walks
every healthy instance in the cluster: one `FindInstances`, then a
`block_devices` attribute read per instance and a `get_references_from`
per link of every disk's dependency chain. The wrapper is a single line
over a cluster-wide scan, and nothing about the call site says so.

Called once per request that is fine. Called once per item rendered it
multiplies the whole scan by the length of the response, and the cost
is invisible in the handler:

```python
# Wrong: one cluster-wide instance walk per version.
for idx in ev['blobs']:
    ev['blobs'][idx]['instances'] = instance_usage_for_blob_uuid(
        ev['blobs'][idx]['uuid'])

# Right: one walk, indexed per version.
blob_usage = instance_blob_usage()
for idx in ev['blobs']:
    ev['blobs'][idx]['instances'] = blob_usage.get(
        str(ev['blobs'][idx]['uuid']), [])
```

Issue #3502 found this in the cluster cleanup loop and fixed it there,
and left a docstring on `instance_blob_usage()` saying which form to
use. Four API handlers kept the per-blob form anyway -- an artifact GET
walked once per version, the artifact and snapshot listings once per
artifact and once per version of every snapshot -- and it took issue
#3876, filed against an unrelated symptom, to find them. The lesson is
not "read the docstring": it is that a function whose cost is
proportional to the size of the cluster must be *seen* to be, so a
per-item wrapper over one needs the bulk form to be the obvious thing
to reach for and the loop body to be plainly an index lookup.

The same shape of trap exists wherever a property hides a query.
`Blob.depends_on` and `Blob.transcoded` each ran their own filtered
`get_references_from` while the caller had already read the same rows
unfiltered; that was the other half of #3876.

## Two attributes of one row are read inside one memo

Every MariaDB-backed `Instance` attribute -- the set in
`Instance.MARIADB_ATTRIBUTES` -- lives in one `instance_attributes`
row, and reading one of them fetches that row. Reading two therefore
fetches it twice, for no reason at all:

```python
# Wrong: two GetInstanceAttributes RPCs for one row.
block_devices = inst.block_devices
ports = inst.ports

# Right: one.
with inst.attribute_memo():
    block_devices = inst.block_devices
    ports = inst.ports
```

The memo is per call, not a cache: it is discarded when the block
exits, including on an exception, and any attribute write inside the
block invalidates it so the write's own read-modify-write starts from
fresh data. Nothing outside the block sees different staleness.

The counter-rule matters just as much. A re-read whose *purpose* is to
see a change -- the power state read again after taking the instance
lock, so a power off which finished while we waited is noticed, or the
one `record_observed_agent_state()` does after its write -- must not be
memoized, because the memo would answer with the value from before.
Those methods are named in `MUST_NOT_MEMOIZE` in
`shakenfist/tests/test_instance_attribute_memo_sweep.py`, which fails
if one of them grows a memo block.

That same test is the sweep: a method reading two of these attributes
outside a memo either gets one or gets an entry in `EXEMPT` saying why
it cannot. It is lexical, so it does not follow calls -- a method whose
memo its caller entered, or whose second read happens inside a helper,
has to say so there.

## A `no_log` default is a cluster-wide redaction

An option declared `no_log: true` in a role's `meta/argument_specs.yml` is not
a per-task setting. Ansible registers whatever value the argument spec
validated as a secret for the rest of the run, and from ansible-core 2.22
every later occurrence of that exact string anywhere in the output -- task
names, assert messages, variables which have nothing to do with the option --
comes out as `$REDACTED$`.

The value validated is usually the role's own default, because an option an
operator did not set still gets validated. The node role defaulted
`system_key`, which the `kerbside_credentials` entry point declares `no_log`,
to `"unknown"`, so a deploy which left it alone -- any deploy reading the key
from Vault, for one -- masked an ordinary English word out of every message of
the run. Upstream, the `shakenfist.kerbside` collection declared the whole
`kerbside_sources` list `no_log`, which registered each source's
`type: shakenfist` and turned a passing task header into
`TASK [$REDACTED$.kerbside.kerbside : ...]`; that failed the Kerbside wiring
test on every pull request in this repository until ansible-core was held
below 2.22 (issue #4773, kerbside#687). The role fix shipped in
`shakenfist.kerbside` 0.9.0, and the sanity job now pins ansible-core and
ansible-lint exactly, so a new release of either arrives as its own Renovate
pull request.

So the default of a `no_log` option must be a string which cannot occur
anywhere else: empty, which the masker ignores, or a `change-me-<thing>`
placeholder matching the example inventories. `defaults/main.yml` has to agree
with the spec, since it is the value a run actually validates.
`test_collection_no_log_defaults.py` checks both. Narrow `no_log` to the
fields which are secret rather than declaring a structure that contains one,
and remember that `no_log` on a *task* is a different thing -- it suppresses
that task's own output and registers nothing.

## A collection module's parameters are written down three times

Each native module declares its parameters in its `argument_spec`, which is
what decides whether a parameter is accepted; in its `DOCUMENTATION` block,
which is what `ansible-doc` renders and what Ansible treats as prose; and as a
table in `docs/user_guide/ansible.md`, which is what a user reads. Nothing in
Ansible compares the first two, and nothing compared any of them to the guide
until [issue #3270](https://github.com/shakenfist/shakenfist/issues/3270)
reported the guide listing only some of `sf_instance`'s parameters. That took
four hand-written corrections to discharge, over three months.

`test_ansible_module_docs.py` now holds all three together on parameter
*names*, in both directions: a parameter the module accepts and the guide does
not mention is undiscoverable, and one the guide documents and the module does
not accept is a lie a user will act on. Wording is not compared -- the guide's
prose is deliberately longer than the module's -- so adding a parameter means
adding a row, in whatever words suit the audience.

The guide's per-module section is cut at its `### Parameters` heading, so a
return-value field is not read as a parameter. A new module needs an entry in
that test's `GUIDE_SECTIONS` and a section of its own; shipping one with no
user documentation fails the suite rather than the review.

## A backfill cannot finish while the old writers are still running

A migration which adds a column, fills it from somewhere else and then
advances the schema version has only filled the rows that existed when
it ran. On a rolling upgrade the schema moves first and the daemons
restart one at a time after it, so for the length of the deploy every
new row is written by code which does not know about the column and
takes its `DEFAULT`. Once the version reads the new number the
migration never runs again, and those rows keep the default forever.

`event_objects.timestamp` shipped exactly that way. Its v1 to v2
migration backfilled from `events` and its backfill was properly
restartable, which is what made it look complete; the rows it could not
have reached were the ones not yet written. One production deploy left
30,658 rows at `timestamp = 0`, and because the per-object read orders
on that column they sorted as the oldest events those objects had and
dropped out of the recent page (issue #4782).

So when a migration changes how rows are written, something which runs
*after* the restarts has to finish it. For `event_objects` that is the
first stage of the daily events prune sweep
(`_direct_backfill_event_object_timestamps()`), which repairs
default-valued rows in bounded batches and, once there are none, costs
one candidate query which finds nothing: a sweep that finds nothing is
the proof the deploy is over.
Re-running `sf-ctl ensure-mariadb-schema` is not an answer on its own,
because the version has already advanced and because an operator has to
remember to do it.

Two details worth copying. The repair must be *first* in a sweep with a
wall-clock budget, or a cluster whose other stages exhaust the budget
never reaches it. And it must not be a single table-wide `UPDATE ...
JOIN`: that next-key locks every row it examines while every node in the
cluster is trying to insert events, which is the defect
`_direct_prune_events_by_type()` already carries the measurements for.

## A schema backfill runs in bounded batches

The previous rule's last paragraph says a *repair* must not be a single
table-wide `UPDATE ... JOIN`. Neither may the migration. `sf-ctl
ensure-mariadb-schema` runs from play 5 of the site playbook, before any
node restarts onto the new code, so every daemon in the cluster is
reading and writing the table a backfill is rewriting. Under REPEATABLE
READ one unbounded `UPDATE` next-key locks every row it examines, in
every table it touches, until it commits -- and a migration-time
backfill commits once, at the end.

The `event_objects.timestamp` backfill did that on a production cluster
and held 71.9 million row locks for 31 minutes. For all 31 of them every
node's event writes failed with MariaDB 1205 `Lock wait timeout
exceeded` (1,454 of them), clients saw 388 `RecordEventBatch`
`DEADLINE_EXCEEDED` errors, and object hard deletes -- which delete the
object's events -- waited on the same locks (issue #4797). Nothing was
wrong with the infrastructure and nothing in the migration failed; it
simply held its locks for as long as it took.

So a migration which rewrites more rows than fit comfortably in one
transaction calls `_migration_backfill_batched()`, which walks the table
in an indexed column's order and runs the backfill once per batch with
`:cursor_from` and `:cursor_to` bound to that batch's inclusive range.
Each batch is its own transaction, so a concurrent writer waits for one
batch at worst, and only if its row falls in the range currently held.
`test_mariadb_migration_backfills.py` reads the source of every
`_ensure_*`/`_migrate_*` function in `mariadb.py` and fails on an
`UPDATE` which is not bounded that way, because a new migration with
this defect would not fail any other test.

Two things to get right when you write one. The walk has to be a
*cursor*, not a repeated "which rows still need work?" query: a
candidate query scans past everything already done to find the next
batch, which is quadratic in the size of the table and much slower than
the statement it replaced. And the backfill statement keeps its own "not
done yet" predicate alongside the range, which is what makes a batch
idempotent and the whole migration restartable.

## A sample taken before the work is not a decision

`NodeInstOp._instance_delete()` decided whether to tear a network's bridge
and vxlan device off the hypervisor from a list of "networks the node's other
instances use" that it built *before* it deleted the instance. Between the
sample and the teardown ran the whole of `inst.delete()` and one
`update_dnsmasq()` enqueue per network, and in that window an interface hot
plug or an instance create landing on the node attaches to one of those
networks. The sample says nobody else is using it, so a live domain loses its
network -- which does not announce itself as a race, it looks like the bridge
going missing for no reason (issue 4958).

The shape to copy was already in the same loop: it re-reads each `Network`
from the database and skips one in `delete-wait` rather than trusting
anything sampled earlier. So ask the question at the point of decision, or
hold across both the check and the act whatever lock the thing you are racing
takes. A sample is only as good as the window after it, and "it is only a few
statements later" is a statement about today's code.

Then, because the records are records and not observations, the host gets a
veto. `util_network.foreign_bridge_members()` asks `ip` which devices are
enslaved to `br-vxlan-<vxid>` and subtracts the ones Shaken Fist put there
itself; anything left is a guest tap, which is proof that a domain is
attached right now whatever the records say. The stray vxlan reaper
(`daemons/network/maintain.py`) has applied that veto before mutating for
longer, and the two share one definition of which devices are ours so they
cannot drift apart. A host which cannot be asked counts as in use, because
the two errors are not equal: a bridge left behind is reaped by a later
maintain pass, while a bridge taken from a live domain is an outage.

## A grace period is not a guard

Both blob reapers deleted an unreferenced blob 300 seconds after `last_used
or fetched_at`, and the only thing keeping an in-flight fetch alive was
`http_fetch()` refreshing `last_used` on every progress tick (issue 4000).
That covers one writer, while it is running. It does not cover the window
between enqueueing an operation and starting it -- nothing is ticking there,
and queue latency alone can outlast the window -- and it makes every future
long-running blob writer responsible for remembering to heartbeat, with
silent data loss as the cost of forgetting (issue 5182).

A timer is a guess about how long the work takes. The question the reaper
actually wants answered is whether the work is still outstanding, and that is
recorded: `has_pending_cluster_operation_target()` is one indexed query over
`cluster_operation_targets`, and a read which fails answers "in flight", so a
database wobble defers a delete rather than performing one. Keep the timer as
well, because it is what tells a live writer from a stalled one, but the guard
is the pending operation. Widening the window instead only moves the cliff,
and makes the remaining failures rarer and harder to diagnose -- the delete is
attributed to the reaper and the failure to the task, in different daemons and
different log streams.

Ask the question only of an object you would otherwise delete, so the extra
query lands on the handful of reap candidates rather than on every object the
pass visits. And observational operations do not count, deliberately: a sweep
which only measures what is already there is not the work which will attach a
missing reference, and because such sweeps are scheduled on a cadence against
every object, counting them would stop the reaper reclaiming anything at all.

The same argument reaches past work in flight to data in use. A blob a
healthy instance is booted from is not unused however the count reads, and
issue 5326 is the case where the count was genuinely zero and the blob
genuinely in use -- see
[A reference is written where the value is resolved](#a-reference-is-written-where-the-value-is-resolved).
Both reapers now ask `instance_blob_usage()` as well, for the same reason
and on the same terms: only of a blob they would otherwise delete, and a
walk which fails answers "in use".

## An arm which blames the caller catches the caller's own exception type

The database servicer's `GetNamespaceClaims` validates `coverage_state` and
`ReleaseNamespaceClaimHolds` refuses a request which names no holds, and each
answered that with `INVALID_ARGUMENT` out of an `except ValueError` arm around
the handler's whole body. `ValueError` is not the fault, it is the *type of*
the fault, and the body raises it from elsewhere too: a stored claim or hold
row which will not fit its wire message raises `ValueError` out of
`NamespaceClaim(**claim)`, and anything added to the body later brings its own.
Those are the database tier's faults. Reported as `INVALID_ARGUMENT` with a
message naming a parameter, they send a caller away to fix a request which was
correct, with the one status code that says no retry will help (issue 5074).

So the validator raises its own type -- `exceptions.InvalidClaimState`,
`NoHoldsNamed`, `RelationshipValueTooLong`, each a `ValueError` subclass so
that callers which already catch `ValueError` are unaffected -- and the arm
catches that type. Everything else falls through to the generic arm, which
records the exception on the node that can act on it and reports `INTERNAL`.

This is the "[a guard has to sit where the exception is
raised](#a-guard-has-to-sit-where-the-exception-is-raised)" rule read from the
other end: before writing a handler arm which blames the caller, list what
else inside the `try` can raise that type. If the answer is "anything", the
arm is a label, not a diagnosis. The width and the message compound: a
`str(e)` reply at least described whatever had been raised, so narrowing the
arm is a prerequisite for replacing it with written prose -- which is what
the work on not returning SQL text to a caller (issue 5027) does to every
one of these handlers.

## Changing which exception a client raises narrows every `except` downstream

`client-python` added `AgentAwaitTimeout` and raised it where
`await_agent_command()`'s timeout path used to raise `AgentCommandError`. No
caller broke, no test failed, and nothing in either repository reported
anything -- and the CI suite's cloud-init retry loop silently stopped
retrying a timed-out health check, on every test in the suite that boots an
instance, because its `except` tuple named only the old exception. The
regression lasted from the client change merging until somebody read the
tuple for an unrelated reason.

An `except` clause is a contract written at the catch site about what the
call site raises, and renaming or adding to what a function raises edits that
contract remotely. So a change to a client exception comes with a grep for
every `except` which names the old one, in this repository and the other
consumers, and that grep is part of the change rather than follow-up work.

The companion rule is about what a tuple of them is *for*. A catch site and
an assertion site want opposite things from the same list.
`AGENT_OPERATION_FAILURES` in `shakenfist/deploy/shakenfist_ci/base.py` names
all three exceptions an agent await can raise, because its consumers mean
"this attempt gave us no usable answer, retry", and narrowing it to the most
likely one would let the commonest failure shape escape the retry. The two
`test_get_missing_file` assertions name one exception directly, because a
three-member tuple there would also pass if the operation timed out or
succeeded and returned garbage. A list which is right for catching is
usually wrong for asserting; say which job it has where it is defined.

## An environment variable is not a test fixture

Whether a unit test logs to stdout or to the host's syslog was decided by
`SHAKENFIST_LOG_TO_STDOUT`, which `tox.ini` sets in `[testenv]`.
`shakenfist_utilities.logs.setup()` reads it and installs a
`StreamHandler(sys.stdout)` when it is `'1'` and a
`SysLogHandler('/dev/log')` otherwise, so under tox the syslog branch is
unreachable and the suite looks correctly behaved.

That variable describes *how the suite was invoked*, not the fact that a test
is running, and the two are not the same set. Each way of losing it has been
found separately, after the fact:

- `tools/ci-enum-widening-test.sh` ran `stestr` directly, so the setenv never
  applied and every test's records went to the CI runner's journal, putting
  its log stream over the ingest budget (issue 4725). Fixed by exporting the
  variable in that script, plus `test_ci_stestr_logging.py` to require it of
  every `tools/*.sh` which invokes stestr.
- `testenv:cover` did not inherit `{[testenv]setenv}`, so the environment CI
  actually ran had neither `OS_TEST_TIMEOUT` nor this variable. Fixed by
  naming the parent setenv -- see the comment above `setenv` under
  `[testenv:cover]` in `tox.ini`.
- A venv interpreter driven directly -- an IDE test explorer, a hand-typed
  `stestr run`, an agent -- has no file in this repository to patch, because
  the caller is a person or a tool. On one workstation that wrote 97-100% of
  the machine's syslog volume, 14.8 GB in a week (issues 5106, 5107).

Three sites, one defect: the decision was taken somewhere that does not know
whether a test is running. So it moved to two places that do.
`shakenfist/tests/__init__.py` defaults the variable, because importing the
test package is the one thing every invocation has in common and discovery
does it before the modules under test; and `ShakenFistTestCase`'s log capture
lifts a `/dev/log` handler off its logger for the duration of each test,
which holds even for a handler installed mid-test by a module imported for
the first time inside it. `tox.ini` still sets the variable and the shell
guard still runs -- they are cheap and they document the intent -- but
nothing now depends on them being remembered.

The general form: when behaviour must differ under test, key it on something
only true under test. A `conftest`, a package `__init__`, a base class or a
fixture all qualify. The invoking command line does not, and a guard written
for one invocation site only covers the sites that are files.

## `makedirs(exist_ok=True)` is not an existence check

`os.makedirs(path, exist_ok=True)` is a provisioning call, and it raises
`FileExistsError` for the one case it cannot provision: the path exists and
`isdir()` says no. Three very different things produce that -- somebody left a
regular file where a directory belongs, the path is a dangling symlink, or the
filesystem under it is dead and `stat()` no longer answers -- and using the
call as a per-pass existence check reports all three identically, as a
traceback out of a catch-all handler, once per pass for as long as the fault
lasts.

An SSD left the bus under `/srv/shakenfist/blobs` on sf-1, XFS shut its log
down, and `sf-resources` and `sf-cleaner` logged 3,418 identical tracebacks
naming `makedirs` in the following hour: 3,418 of the 3,419 error events the
whole cluster recorded that night, which buried everything else in the window.
Neither daemon published anything about the disk, because neither of them knew
there was one in the message (issue 5285).

So separate the two jobs, which is what `shakenfist/util/storage.py` is for.
`describe_path()` names which of the states a path is in, including the errno
`stat()` refused with, and `StorageDirectories.ensure()` provisions a path
which is merely absent, reports anything else *once per change* rather than
once per pass, and answers its caller with a bool. A pass which cannot reach
its storage has a decision to make -- skip the sweep, omit the metric -- and a
decision is not an exception. The same split already existed one layer up:
`resource_health.PathCheck` provisions in `ensure_present()` at daemon startup
and only ever detects in `check()`, precisely so that a later absence is
unambiguously a fault.

Two corollaries. A skipped metric must fail closed where it is read -- a
missing `disk_free_blobs` is read as no free space, so the node stops being
given blobs rather than being given them blind. And a sweep which deletes
what it does not recognise must abandon the pass outright, because "I could
not look" turning into "there was nothing there" is [the same hazard as a
failed read flattened to an empty
list](#or-is-a-decision-about-what-a-failed-read-means).

A third: a function which *computes a path* does not provision it either.
`Blob.filedir()` ran `os.makedirs()` as it built the path, so every caller
which only wanted to know whether a blob was present created a shard
directory to ask -- including for a uuid which was never a uuid, because
`str(None)[0:2]` is `'No'` and `/srv/shakenfist/blobs/No` is what the
nightly layout check found (issue 5295). The pair is now split the same way
`util/storage.py` splits it: `filedir()` and `filepath()` answer, and
`ensure_filedir()` and `ensure_filepath()` provision, with only the write
sites calling the second pair. A path helper which creates something turns
every bad lookup into a mark on disk, and makes the one question an operator
asks -- is this blob here? -- unanswerable without changing the answer.

## An event on a tenant's object is published to the tenant

`GET /instance/<ref>/events` is gated by `requires_instance_ownership` and
nothing else. There is no event-type filter on it, no per-field redaction
anywhere in `object_events_response()`, and no plan for either: an event is a
durable record, so the only place the audience of one can be decided is where
it is written. Before putting a figure in an event's `extra`, ask who can read
the object it is addressed to.

The scheduling refusal path got this wrong in both directions at once. A
capacity denial carries the guard's working -- for the `node` stage the
candidate's own `limit`, `used`, `held`, `cpu_load_1` and `expected_demand`,
and for the `cluster` stage the cluster's totals net of what every other
namespace has claimed -- and all of it was evented against the instance, which
is to say published to the namespace that asked for the instance. The HTTP
responses on the same path were already careful: the 507 says only how many
candidates refused, and `claim_capacity_error()` filters a claim denial down to
the caller's own claim's dimension, limit, used, requested and shortfall -- the
fields `published_capacity_dimensions()` publishes for every capacity refusal,
which deliberately exclude the guard's working. So the leak was
the event and not the response, which is exactly the shape this rule is for
(issue 5111).

The question is who may read the object, which is not the same question as
whether the figure looks like capacity data. The `claim` stage is the third
case and goes the other way: its dimensions are built from the namespace's own
active claim, so they are the tenant's own data, and the 403 body already
returns them. Redacting those would have left the instance's record and the
refusal the client read disagreeing about one fact (issue 4568) while hiding
nothing -- over-redaction is a defect of the same rule, not a safe default. So
a claim denial's figures ride the tenant's copy as `claim_dimensions`, the key
`_event_claim_over_limit()` already uses for namespace-denominated figures on a
tenant-readable event, and `instance.tenant_claim_dimensions()` is the one
place that decides which stage is which. They stay on the admin copy under
`dimensions` as well, because `tools/ci_headroom_report.py` reads that key for
every stage and counts an event missing it as *malformed* rather than as a
denial with nothing exceeded.

The line was already drawn for the same data, one module away.
`POST /placement` publishes its per-node answer only to
`caller_has_admin_rights()`, because "a tenant learning which node UUIDs
exist, how much room each has and which filter stage each failed is a cluster
topology disclosure no other endpoint gives a non-administrator". When two
surfaces carry the same figures, the stricter one is the project's position and
the looser one is the defect -- not a judgement to be re-made per call site.

The fix is not to stop recording the figures. Every event on this path which
carries them is written twice: once against the instance (and the operation,
for the start redirect) naming the node and the stage, and once against the
refusing node itself carrying the `dimensions`. Node events are admin-only
(`NodeEventsEndpoint` is `@caller_is_admin`), so nothing is lost to an
operator. There are three such pairs, and the split belongs at each of them
because each is a separate writer:

- `Instance.place_on_candidates()`, for the walk's per-candidate refusal.
- `Instance.place_instance()`, for the admission which actually refused. This
  is the one every denial of every caller passes through, so it is also the
  one a caller that does not walk candidates would otherwise leak through.
- `Instance._event_admission_over_limit()`, for a ground-truth write recorded
  *past* a guard. Nothing refused it, but the limits it exceeded are still the
  node's own.

The set level events then render through `instance.tenant_denial_extra()`,
which is the one place that decides what a namespace may read about a walk,
rather than three call sites each spreading a `denials` dict into an `extra`.

The node's copy is the half that keeps the Loki echo, and the tenant's copy
passes `suppress_event_logging=True` -- the same one-fact-two-events shape
`_event_claim_over_limit()` uses for its namespace copy, with the suppression
on the other half because here it is the node that may read the figures. So
one refusal is still one line on the log stream, and it is the line with the
figures on it. That matters beyond log budget: `tools/ci_headroom_report.py`
censuses its three guard messages out of that stream by message alone and
tallies each occurrence's `dimensions`, so a pair of echoes under one message
would double every count and report half the denials as having had no
dimensions recorded. It also moves which object labels the line: the echo now
carries `node=<uuid>` with the instance uuid inside `extra`, so a stream query
keyed on the instance field must read `extra.instance` instead.

### Where a decision's working lives

The denial path was the first half of this. The filter, affinity and
ranking pipeline in front of it is the second, and it had a question to
settle before it could be split at all: a pre-filter drops a candidate
*before* any node is chosen, so unlike a refusal there is no refusing
node to address the figures to, and the "Diagnosing a placement
decision" procedure in `docs/operator_guide/scheduler.md` reads a
stage's `dropped` reasons as one trace. Addressing each candidate's
reason to that candidate would have scattered one decision across as
many event logs as the cluster has nodes -- a better boundary and a
much worse diagnostic.

The answer is the node which *made* the decision. It is always known,
even when no candidate is; it is one object, so one decision is still
one trace, in the order its stages ran; and `NodeEventsEndpoint` is
`@caller_is_admin`, so the working is admin-only.
`scheduler._publish_decision()` is the one place which splits it, and
the namespace's half draws the line `tenant_denial_extra()` already
drew for the refusal half: which candidates a stage left standing and
what the stage was, with none of the arithmetic behind it. The admin
half keeps the Loki echo and names the instance in `extra.instance`,
exactly as the node side of a refusal does, so the census in
`tools/ci_headroom_report.py` still reads one line per stage.

Everything the rule names now holds it (issue 5128):

- `schedule at stage <s>` and `schedule has no candidates at stage <s>,
  aborting`, for each dropped candidate's reason dict.
- `schedule have highest affinity`, for `by_affinity` and
  `affinity_detail` -- which also carried another namespace's name for
  a neighbour skipped as foreign.
- `schedule have lowest cpu load` and `schedule final candidates`, for
  `load_detail` and the selection `weights`.
- `instance placed`, `instance placement released` and `capacity
  counter clamped at zero`, whose `node_used_*`, `node_expected_demand`
  and `clamps` go to the node they are denominated in.
  `Instance._event_node_figures()` splits those, and takes the two
  halves as two dicts rather than filtering one, because a filter
  publishes a key it does not recognise to the tenant -- failing open
  on exactly the decision it exists to make. A caller with figures and
  no node to address them to drops them for the same reason.

One residue is deliberate rather than left over, and it is worth stating
at its real strength rather than at the strength it first reads as. A
tenant still gets node *identity*: the starting candidate list from
`schedule initial candidates` or `schedule forced candidates`, the
survivors each stage left standing, and the node its instance landed
on. Those are consecutive, so a namespace which diffs them attributes
every dropped node to the *exact* stage which dropped it -- and since a
stage is named for what it tests, that is a coarse per-node capacity
fact: "node7 was short of idle memory". Not how short, which is the
arithmetic; but more than "some stage dropped some node".

That is the choice the denial split already made when it kept `node` on
the tenant's copy -- what a namespace may not read is the arithmetic,
not the fact that a cluster has other nodes in it, and a per-stage
survivor list is the shape a decision trace has. `schedule keeping
affinity despite transient load` is this residue restated and not a
further disclosure: its `load_shed_candidates` is the set the two
load-shedding stages left standing, which each of those stages has
already published to the instance as its own `candidates`
(`test_the_load_shedding_fallback_discloses_no_new_node_state` pins
that, so a change which makes it something else fails rather than
quietly widening the surface).

Narrowing the residue further is a separate question from this rule,
and would have to start with `instance placed`. What the rule does
enforce mechanically is that nothing *else* joins it:
`test_no_tenant_half_carries_a_field_outside_the_vocabulary` schedules
every shape the pipeline has a writer for and fails on any field in a
tenant-addressed `extra` which is not in an allow-list, and
`test_no_ledger_event_publishes_a_figure_to_the_namespace` does the
same for the four placement-ledger writers. An allow-list and not a
list of banned figure names, because the next leak is a key nobody has
thought of yet -- which is how the four exemptions this change closes
came to exist. Both derive what they must cover rather than listing
it: the scheduler's from `scheduler.py`'s own stage literals, so a
stage added to the pipeline needs a scenario before the guard passes
again.

## A host pattern does not filter a delegation

`examples/_shared/site.yml` probes every inventory host first, puts the ones
which answered into a `reachable` group, and targets every later play with
`'<pattern>:&reachable'`. That is the whole reason a deploy survives a node
being switched off, which is usually the circumstance an operator is
redeploying *in order to* work around.

`delegate_to` is not subject to that pattern. It names a host, and ansible
connects to that host whether or not it is in the play, in `reachable`, or in
the inventory at all. So a delegation target computed from a raw
`groups[...]` list walks straight through the quarantine, and the failure is
an `UNREACHABLE!` on a host the preflight had already excluded, reported with
`failed=0` on every node in the recap.

`delegate_to: "{{ database_tier_hosts[0] }}"` did exactly that. With the first
`[database_node]` entry powered off, the schema and cluster-configuration
plays died on it mid-run: the hypervisors had been reconfigured, the database
tier had not been registered, and the node which had just taken over the
network node role never created its egress bridge or took the floating
gateway, so every instance in the cluster was off the network (issue 5280).
The playbook exits 4, which reads as "one node was down, as expected" rather
than "the cluster was not configured".

So every delegation target in that file is derived from `reachable`:
`database_tier_reachable` for the database-tier delegations, and the same
selection written out again in each Kerbside play, neither of which can read
that fact: the validation play runs before it is set, and a dedicated Kerbside
host is not in `allsf`, so it never gets it. `database_tier_hosts` stays unfiltered because it is also the
`node_is_database_node` membership test and the `mariadb_gateway_hosts`
list -- a node does not stop being a database node, or a gateway its peers
should know about, because it is switched off today. The two uses are
different questions and the lists are now named for which question they
answer.

Pick the host with `select('in', groups['reachable'])` and not with
`intersect`. `intersect` is `list(set(a) & set(b))`, so it answers in
set-iteration order: two derivations of the same list can disagree about
which host is first, and the Kerbside plays compare a key hash taken from
`hostvars[kerbside_db_host]` against the key minted on `cluster_db_host`.
`select('in', ...)` answers in the order of the list it filters, which is the
inventory's, so "the first database host which answered" is a rule a reader
can check.

`shakenfist/tests/test_site_yml_delegation.py` pins this: it resolves every
`delegate_to` in the file through the variables it is derived from, and fails
one which reads an inventory group without also filtering on `reachable`.
`tools/ci-test-cross-node-reductions.sh` case 5 runs the inventory where the
first database node is the absent one.

## A per-node queue has exactly one drainer

`{node_uuid}-clusteroperation-{priority}` is drained by the named node's
queue dispatcher. `{node_uuid}-network-{priority}` is drained by the named
node's network dispatcher. Nothing else drains either of them, by design --
`daemons/network/workitem.dispatcher_queue_names()` says so, and the
partitioned-worker invariant beside it depends on it. So the moment a node
leaves the cluster, every work item left in a queue it owns has no executor
and never will, and *nothing* reclaims those items on age: an item nobody
claimed has no claim for the stuck reaper to expire, the unclaimed reporter
only reports, and the orphan reaper looks for an operation with no work
queue row, which this is the exact opposite of.

The only thing which reaps them is sf-cluster's deleted-node cleanup, which
makes the list of queues it drains a correctness statement rather than
housekeeping. It has been wrong twice: first keyed by fqdn while the queues
are keyed by uuid, which drained none of the dead node's work and all of the
shared `any-*` queues' live work (issue 4655), and then naming only the
`clusteroperation` family, which left every per-node *network* operation
behind (issue 5281). The second cost 40 minutes of a CI network being off
the LAN after its network node role moved, because a queued
`network_ensure_mesh` which could never run is still a pending operation,
and
[the maintain pass's per-network gate](network_dispatcher.md#guard-2-per-network-gating)
is unconditional -- correctly, because
[A grace period is not a guard](#a-grace-period-is-not-a-guard). The bound
belongs on the operation, not on the object waiting for it.

Two rules follow. A new per-node queue family is added to that drain in the
same commit which introduces it. And what the drain does with an item is
decided by the item's payload, not by its queue's name: the test which read
the name was `'-clusteroperation-' in queue_name`, which is false for every
`-network-` queue, so widening the queue list alone would have dequeued
those items and left their operations queued against a node which no longer
exists -- the same freeze, with the work item gone as well.

## A key which is present is not a value which is there

`instance_blob_usage()` asked `if 'blob_uuid' not in d: continue`, reading
"this disk has no blob" off the shape of the dictionary. Its producer,
`Instance._populate_block_devices()`, writes `'blob_uuid': d.get('blob_uuid')`
for every extra disk unconditionally, so a blank data disk -- a disk with a
size and no image at all -- arrives with the key present and the value
`None`. The guard passed it, and `None` became a key of the map, with a
healthy instance's uuid in its list.

Nothing read that key for as long as the map was only ever consulted for a
blob somebody already had. The cleaner's blob recovery loop then started
iterating it, and `None` walked the whole function: no file on disk, no
`.partial`, `Blob.from_db(None)` answering `None`, an empty peer list, and
so the one branch the function reserves for real data loss. Five running
instances whose agents were connected were reported as having lost their
backing blob, with a durable audit event in each tenant's eventlog saying
the instance could not start (issue 5295).

So read the value, not the key: `if not d.get('blob_uuid')`. Every other
reader of `block_devices` in `instance.py` already did, which is why this
was the only one that broke. And where a map is built for someone else to
walk, say in its docstring what its keys are -- a consumer cannot see a
producer's `.get()` from the other end of a daemon, and the conclusions it
draws from a key it was handed are only as good as the promise it was given.
The general form is the same as
[Fail closed on a field, not on a formatting accident](#fail-closed-on-a-field-not-on-a-formatting-accident):
the shape of the data is not the fact, and a check written against the shape
is answering a different question from the one asked.

## A state reconcile runs from an allowlist

`Node.set_daemon_state()` reconciles the node's own state when a daemon
reports in: if a registered daemon is not running, the node is degraded. It
decided whether to do that by skipping a denylist of node states --
`degraded`, `stopping`, `stopped`, `error` -- which is a list of the states
that had already broken something, in the order they broke it.

`deleted` was not on it. sf-1's blob store was replaced, and because deleting
a node is how you force the instances it hosted to be marked gone, the node
was deleted first. Every daemon on it then crash looped, about once every six
seconds, because `state_targets` declares exactly one transition out of
`deleted` -- to `created` -- and the reconcile attempted `deleted ->
degraded`. The `InvalidStateException` escaped `record_start()`, then escaped
`record_exit()`, and systemd restarted the unit; sf-cleaner reached restart
counter 461 over two and a half days, and nine other daemons were in
auto-restart with it (issue 5302).

That was the third instance of one mechanism. Issue 4507 was `degraded ->
stopped` refused on every rolling restart, closed by adding states to the
denylist; `daemon.record_exit()` carried a third, swallowed by matching the
text of its exception message, which covered that one instance and re-raised
the next. A denylist and a message prefix are both found the same way: in
production, one state at a time.

So name the states a reconcile is *for*, and leave everything else alone.
`Node.RECONCILE_FROM_STATES` is `initial`, `created` and `missing` -- the
states in which "a daemon is not running" says something about a node which is
supposed to be in service. A node state added later defaults to no write at
all, instead of to a transition the table may not declare. Two of the excluded
states also matter on their own merits, and that is the second half of the
rule: `degraded` is a schedulable `ACTIVE_STATE`, so a reconcile from `error`
or from `deleted` would have silently returned a node with failed storage, or
one whose instances had just been marked gone, to the scheduler -- the crash
loop was the state machine refusing to do that.

A state write which a daemon's start path or a systemd `ExecStop` cannot
survive is not a write to attempt and catch. Ask first:
`transition_permitted()` is the one reader of `state_targets`, so a caller
which must not raise -- `Node.set_lifecycle_state()`, which the sentinels and
`sf-ctl stop` drive -- asks the same question `_state_update()` asks, records
an event saying what it left alone, and lets the daemon get on with starting
or stopping. And a state which only an operator returns a node from
(`Node.OPERATOR_RETURN_STATES`) needs a command which implements that return:
`state_targets` said a node came back from `deleted` for years while nothing
in the code or the CLI did it, so the recovery on sfcbr was a hand-written
database write.

Asking first only helps while the answer can be given. The tables are not
uniform -- of the 87 entries, 72 are tuples, seven are a parenthesised bare
string and eight are `None` for a state with no targets -- and
`dict.get(key, default)` returns a *present* `None` rather than the default,
so a `None` entry reached `to_state in None`: a `TypeError` raised inside the
function written so a caller would not have to catch, at the caller written
so it would not have to (issue 5313). It was latent only because all eight
sit on `deleted`, where the undelete guard refuses before the table is read.

So the direction, which the codebase had taken without anyone saying so: the
reader normalises, and the tables stay as they are. A tuple is the house form
for a new entry, but a bare string and a `None` both mean what they look
like, because a fail-closed check must not turn on how somebody punctuated a
row. That is why the alternative -- an audit requiring every entry to be a
collection -- was declined: it makes the punctuation the thing being checked,
where a reader which is total over the shapes the tables hold needs no audit
at all. The test which replaces it asserts the totality itself, over every
key of every table in the tree.

Two pieces of the same incident outlived all of that, and both are about
what the refusal *said*. `_state_update()` raised with the format string and
its arguments as separate arguments to the exception, so `str()` rendered the
argument tuple with the format string unexpanded: the sentence a human greps
for -- 'Invalid state change from deleted to degraded' -- existed nowhere, in
the log stream or in `/srv/shakenfist/exceptions`, and finding the signature
of ten crash looping daemons meant searching the logs for a `%s`. And because
`record_exception()` logs the *first* occurrence of a traceback hash at
WARNING and every repeat at DEBUG, sixteen warnings were the whole visible
record of 7,780 restarts, which read like a second, unexplained cause and was
simply the deduplication working (issue 5317). So interpolate the message at
the raise: an exception's text is an operator's only index into the event, and
nothing downstream expands it for them.

The second piece is what a message prefix costs when nobody can read the
message. The database daemon overrides `record_exit()` and carried its own
copy of the workaround issue 5302 removed from the base class -- a catch which
re-raised unless the text began with 'Invalid state change from stopping to
degraded'. That prefix had never matched anything, because the text began with
a `(`, so sf-database re-raised every refusal and exited non-zero with the
rest. It is gone rather than repaired: a reconcile which attempts only
declared transitions leaves nothing to swallow, and the next copy of a message
prefix is found the same way the denylist was.

Last, leaving a node alone is correct and silent, and silence is its own
defect. A node in `OPERATOR_RETURN_STATES` runs its daemons perfectly well
while the cluster schedules nothing to it, so re-adding a repaired node to the
deploy inventory brings the node's daemons back without bringing the node
back, and the only signal is the absence of instances. `set_daemon_state()`
therefore says so once per daemon start, on both channels -- an audit event on
the node and a log line on the unit -- naming the state and
`sf-ctl return-node-to-service`. A guard which declines to act has to say
what it declined, or the operator debugging the consequence starts from
nothing.

## A claim name is configuration, not a literal

The per-request summary line read the caller's identity out of a decoded
JWT as `dt.get('identity')`. The identity is minted by
`create_access_token(identity=...)`, which files it under the claim named
by `JWT_IDENTITY_CLAIM` -- a Flask-JWT-Extended default, `identity` in its
3.x series and `sub` from 4.x. So the read was correct the day it was
written in 2021, and stopped being correct in July 2022 when the pin moved
to 4.4.3. Nothing in the tree had to change for it to break, and nothing
failed when it did: `identity` was simply `None` on every request for four
years, which is indistinguishable from an unauthenticated one.

Two things kept it invisible. The reader sat inside a bare
`except Exception: pass`, so no arm existed that could have said "there is
a token here and I cannot read it". And the field has exactly one
consumer, a human reading the log, so a null read as "this caller had no
credential" rather than as a defect -- it was eventually found by a plan
whose measurement wanted caller attribution and could not get it
(issue 5312).

So read the name from the configuration the writer used --
`flask.current_app.config['JWT_IDENTITY_CLAIM']` -- rather than restating
it, and keep the mint and the read in one module so a reviewer can see
both halves at once. The general form is wider than JWTs: a dependency's
*defaulted* configuration value is not a constant, and hardcoding today's
default is a bet that the dependency will never change its mind. Where the
literal cannot be avoided, the test that pins it has to drive the real
dependency rather than a fixture that agrees with you.

## A node's name is not a node, and the collection of them is not a set

`Blob.incomplete_healthy_locations()` existed to drop the in-flight
transfers whose destination node had gone away. It read
`if loc['node'] not in Nodes([], prefilter='inactive')`, and
`Blob.request_replication()` counted its in-flight transfers the same way
against a `list()` of the same iterator. `Node` defines no `__eq__` and
`Nodes` no `__contains__`, so each test compared a string with a sequence
of objects and was false every time: neither filter had ever excluded
anything. The membership test also consumed the iterator, so even a
working comparison would have examined only the first transfer.

Nothing failed. The cluster daemon adds those transfers to the completed
copies before deciding whether a blob is under replicated, so a transfer
row whose node had been deleted went on counting as a pending replica and
the blob was never copied again -- for as long as the stale row survived
(issue 5360). This is the third time the class has been found in the same
few hundred lines: blob locations against instance placements, where
"comparing the two directly never matched" (issue 4626), and the FQDN
versus UUID split underneath both (issue 5045).

So compare the spelling you hold against a collection of that spelling,
materialised once -- `in_service_fqdn_by_mesh_ip()` is the roster read made
once and keyed by the mesh IP `blob_transfers` records, with the FQDN a blob
location uses as its value, so a caller can both test membership and hand
the answer on in the spelling the next comparison needs. Say which spelling
a dict key or a returned list holds, in its name where that is possible --
`node_ip`, not `node` -- because a caller cannot see the producer from the
other end of a daemon: `replication_target_available()`'s docstring
promised it FQDNs on both sides while it was handed one mesh IP per
transfer in flight.
And where several places ask the same question of a node, put the answer on
`Node` once (`Node.in_service`) rather than spelling the state test out
again: a predicate with one home cannot drift into three, and three were
what made this worth a rule.

## A reference is written where the value is resolved

An instance's `disk` references were written from `disk_spec`, the request
as the tenant made it. For the overwhelmingly common instance -- one
booted from an image URL -- that specification has no blob uuid in it at
all: `Instance.create()` resolves the URL to the artifact's most recent
index, and writes the result onto the *finalized* block devices, long
after `_populate_block_devices()` has written the references. So the
reference was written for the disks that happened to name a blob already,
and the image every other instance boots from was never referenced by
anything.

Nothing failed, because something else was keeping those blobs alive: the
artifact which supplied the image holds its own `artifact_index`
reference. That is not a guarantee, it is a coincidence of lifetime.
`Artifact.delete_old_versions()` drops the reference the moment a newer
version of the image lands, and on a cluster which refreshes its images
that happens routinely -- leaving a blob two healthy instances were
running on with a reference count of zero, and nothing but a 300-second
`last_used` timer between it and an irreversible delete. On sfcbr the
reaper took it 396 seconds after the last recorded use, and the cleaners
then reported two running instances as having lost their backing image,
once every five minutes for a day and a half (issue 5326).

So write the reference from the structure the rest of the system reads,
not from the request. `instance_blob_usage()` reads `block_devices`, the
backing chain is built from `block_devices`, and the reference now comes
from `block_devices` too; the earlier pass over `disk_spec` stays, because
it pins a blob named directly in a request while the instance is still
being built, and the two agree because both index by position in
`disk_spec`.

Two corollaries. A reference written only at creation is never written
for an object which already exists, so a fix of this shape leaves every
object created before it landed uncovered -- which is why the reapers
also ask `instance_blob_usage()` directly, and why a deletion this
irreversible should corroborate rather than take one signal's word (see
[A grace period is not a guard](#a-grace-period-is-not-a-guard)). And a
lifetime which depends on somebody else's reference is a bug waiting for
a scheduling change: say which reference keeps a thing alive, and check
that it is the one being written.

## A hard delete removes the references which name the object

An object's delete transition removes the references it *holds*. That is
`Blob._remove_references_held()`, and it is deliberately one direction
only: a deleted blob keeps its `BLOB_LOCATION` rows, because they are how
each node's cleaner still finds the copy on its disk and removes it.

The rows then had nothing left to remove them. The hard-delete sequence
for `ObjectType.BLOB` filtered `object_references` on `source_uuid`, so a
row whose *target* was the blob was untouched, and the loop that would
have dropped the location -- `_find_missing_blobs()` in sf-cleaner --
read `Blob.from_db()`, got `None` for a blob whose row was gone, and did
nothing. So the location outlived the blob, and the next pass read the
missing blob again, for ever. On sfcbr that one caller's `GetBlob` rate
rose from 0.99 to 2.55 qps over five weeks with the instance count flat,
against 60 genuine findings in 24 hours: about 750 rows naming blobs
which no longer existed, re-read every pass (issue 5431).

So the rule is about the asymmetry. A reference the object does not hold
is not removed when the object is deleted, by design, which makes the
hard delete the last and only thing which can remove it -- so it has to,
and `remove_all_references_to` is in the `HARD_DELETE_BATCH_FUNCTIONS`
sequence for that reason. Two corollaries. The removal goes *before* the
delete of the object's own row, so a failure aborts the hard delete with
the object still readable rather than leaving rows naming something
nothing can look up. And it must not answer "there was nothing to remove"
on a failed delete, which is why `_direct_remove_all_references_to()`
raises where its `_from` sibling returns zero: a hard delete which
believed a failed removal is how the orphans were made in the first
place.

A sweep which reads a reference is also the place to collect one which is
wrong, when it can do so for nothing. `_find_missing_blobs()` has already
proved the file is absent, locally, with no database involved, so the
location is wrong whichever way the blob read lands; the read decides only
what to say about it. That is what makes it safe to act on a read which
cannot tell an absent blob from an unreadable one -- both arms remove the
same row -- and it is the only shape in which that is true. See
[A key which is present is not a value which is there](#a-key-which-is-present-is-not-a-value-which-is-there).

## A copy on its way is a copy

`Blob.request_replication()` asks for
`BLOB_REPLICATION_FACTOR + allow_excess` copies, less the copies the blob
already has, less the copies which are being transferred to it right now.
For four years it *added* the transfers in flight instead:
`targets = BLOB_REPLICATION_FACTOR + current_transfers + allow_excess -
replica_count`, which asks for two extra copies of the blob per transfer
already running. The comment immediately above it said the transfers were
counted "to avoid over replicating very large blobs", and the log line
immediately below it printed the contradiction in full — "we have 1, and 1
inflight ... target is therefore 2 new copies" (issue 5416).

Two things kept it invisible for four years. The give-up guard beneath it
returns when the completed copies plus the transfers in flight account for
every node in the cluster, so on any cluster with no more nodes than the
replication factor — a single node deployment, and every CI lane — the
arithmetic is never reached with a transfer outstanding. And an
over-replicated blob is not a visible fault: the extra copies are
deliberately tolerated, and are reclaimed later from whichever node runs
low on disk, so the symptom is disk and inter-node bandwidth rather than
an error.

So a pending copy is subtracted from what is needed, never added to it,
and the subtraction has a second half which is easy to omit: the node
receiving that copy is not a candidate for another one. Counting a
transfer against the target and then handing its destination the request
anyway spends the request and leaves the blob genuinely short. For the
same reason the pending copies are counted by destination node and
against the completed copies — two transfer rows naming one node, or a
transfer to a node which already holds a copy, are one copy of the blob
and not two. See
[A node's name is not a node, and the collection of them is not a set](#a-nodes-name-is-not-a-node-and-the-collection-of-them-is-not-a-set),
which is the same function's previous defect, and
`docs/user_guide/artifacts.md`, which has promised a user the correct
arithmetic throughout.

## A credential is minted from the CSPRNG

`sf_random.random_id()` is `''.join(random.choices(...))` over the
`random` module's global Mersenne Twister. That generator is the right
one for an identifier — a queue entry's name, a lock id, an event uuid
— and the wrong one for anything a holder can present as proof. Its
state is recoverable from enough of its output, and from then on every
draw is predictable.

The blob transfer token was minted from it. The token is a bearer
credential: the transfers daemon compares it against the first 64 bytes
an inbound connection sends and then streams the blob, so holding it is
reading the blob. Worse, the draw immediately before it was
`transfer_name`, which the `created transfer request` audit events
publish to anybody who can read the blob's events. So an observer was
handed output from the same stream that minted the credential, one draw
away from it (issue 5413). The namespace key nonce was minted the same
way; a nonce is inside a signed JWT, so predicting one forges nothing,
but it is secret material and revokes a token, and the two had no reason
to differ.

So a secret comes from `shakenfist.util.credentials`:
`generate_internal_secret()` for the cluster's own machinery, or
`generate()` for a key secret an operator will see, both of which draw
on `secrets` and therefore on the operating system's CSPRNG. The
distinction a reviewer has to make is not about the value's name but
about what holding it does, and the tree answers it the same way the
rest of the secret-handling rules do: `SecretStr` is how this project
marks a value as secret-carrying, so
`shakenfist/tests/tools/test_secret_generators.py` fails any
`SecretStr` in the tree wrapped around a draw from the predictable
stream.

What this is not about is choice among equals. `random.shuffle()`
picking which of a blob's locations to fetch from stays exactly as it
is: every candidate passed the same filter and is equally authorised,
so predicting the choice reveals nothing the caller cannot already read
from the blob's locations.

## A line logged from a retry loop is rate limited, not flagged

`NodeLock.__enter__()` retries five times a second, and past five seconds of
waiting it logged `Waiting to acquire lock` on every pass. It was written to
log once -- there was a `slow_warned` flag and a `not slow_warned` guard --
but nothing ever set the flag, so the guard was a comment. On one cluster
that was 3,373,916 INFO lines from a single node in a day while waiters sat
on an orphaned blob transfer lock, and on its own it took that cluster's Loki
tenant past its whole budget (issue 5492).

A boolean which suppresses a repeat is the fragile way to write this,
because the suppression lives in an assignment somewhere other than the
branch it governs, and nothing fails when that assignment is missing or is
lost in a later edit: the code keeps working, it just logs a million times.
Carry the next time the line is allowed instead, and set it where the line
is emitted:

```python
next_slow_log = NODELOCK_SLOW_WAIT_SECONDS
...
    if duration >= next_slow_log:
        self.log.with_fields({'duration': duration}).info(
            'Waiting to acquire lock')
        next_slow_log = duration + NODELOCK_SLOW_WAIT_REMINDER_SECONDS
```

The threshold and the interval are named constants, because the interval is
the thing a reader has to weigh against the loop's own cadence. And prefer a
cadence to a single line: one line for a wait which never ends says a
condition started and never says it is still there, so the periodic repeat
is what distinguishes a slow holder from an orphaned lock. See
[the operator guide](../operator_guide/logging.md#a-slow-lock-wait-is-reported-on-a-cadence)
for what that cadence is used for.

## A peer which hangs up is not an exception on this node

`sf-transfers` streamed a blob to the node which asked for it and did not
handle `ConnectionResetError` from the send. When the requester went away
mid-transfer -- its `sf-queues` abandons workers when it restarts -- the
worker thread died with a traceback and the process recorded an exception
under `/srv/shakenfist/exceptions/`, six times in twenty-two days on one
cluster (issue 5508). Nothing was broken: `execute()`'s `finally` removed
the transfer row, and the requester asks again when it next wants the blob.
What the recorded exception cost was the signal from the resets which do
mean something.

Decide which side of a connection a failure belongs to before writing a
handler for it. A peer vanishing is that peer's business and this node's
normal outcome, so it is logged as a plain line naming the work and the
peer, at the level an operator can ignore. Catch the whole condition rather
than the error you happened to see: a gone peer surfaces as
`ConnectionResetError` or as `BrokenPipeError` depending only on whether
the kernel has already seen the RST, so enumerate both in one named tuple
beside the socket -- `PEER_GONE_ERRORS` in
`shakenfist/daemons/transfers/main.py`, next to
`NODELOCK_TRANSPORT_ERRORS` in `shakenfist/util/concurrency.py` as the
pattern -- and catch that. Put the guard at the raise site: the send loop
and the token `recv()` are both places a requester can disappear, and a
guard around only the one in the traceback leaves the other to be found by
the next pull.

The reverse also holds. A reset from something this node depends on *is*
this node's problem -- `health_check_privexec()` catches the same error
class from the privsep socket and reports the daemon unhealthy -- so the
same exception is a log line in one place and a health failure in another.

## A missing target is an outcome, not a raise

Every cluster operation's `dispatch_task()` loads the object its task
acts on, and nine of the thirteen types raised when that object was
gone -- `NoSuchNetwork`, `NoSuchBlob`, `NoSuchInstance`,
`NoSuchAgentOperation`, `NoSuchNetworkInterface`. Each of those raises
sat *above* the `try` which records an outcome, so the operation was
left `executing` with no final state at all. The work item is resolved
on the way out, which leaves nothing referencing the operation, so the
only thing that ever ended it was the stuck-row reaper's orphan pass --
about half an hour later, for an operation which had already decided
what it was going to do. One sfcbr node draining a 19 hour backlog
logged 471 `NoSuchNetwork`, 95 `NoSuchInstance` and one `NoSuchBlob`
traceback that way (issues 5493 and 5507).

`from_db()` answering None means the row is not there and nothing else:
a read which did not happen raises `DatabaseUnavailable` instead (issue
3373), and the deleted-object sweep only hard deletes an object it has
re-read in a final state. So the target being gone is a fact about the
cluster, which the operation is in a position to act on, and not an
error in the operation, which it is not in a position to fix.

Call `BaseClusterOperation.end_for_missing_target()` and return:

```python
n = Network.from_db(self.network_uuid)
if not n:
    self.end_for_missing_target(task, 'network', self.network_uuid)
    return
```

The classification which decides between the two arms is a per-class
`tasks_satisfied_by_missing_target`, and it is about the *task*: a
destroy, an unroute, a lease removal or a defloat has the end state it
asked for once its target is gone, and an observational task has
nothing left to measure, so those complete. A create, an attach or a
fetch does not, so those error -- the caller waiting on that work has
to hear that it did not happen. Adding a task to an operation's schema
is a decision about this set, which
`shakenfist/tests/test_operation_missing_target.py` pins for every
model; it also fails a `dispatch_task()` which raises anything but
`NoSuchTask` before its `try`, because this shape spread by copy and
would again. The mechanics are in
[the database internals](database_internals.md#an-operation-whose-target-is-gone).
