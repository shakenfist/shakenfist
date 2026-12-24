# Copyright 2019 Michael Still
import json
import os
import re
import socket
import sys
from collections.abc import Iterator
from typing import Annotated
from typing import Any
from typing import Literal
from typing import NoReturn
from typing import Optional

from pydantic import AnyHttpUrl
from pydantic import BeforeValidator
from pydantic import Field
from pydantic import SecretStr
from pydantic import ValidationError
from pydantic_settings import BaseSettings
from pydantic_settings import NoDecode


# Configuration keys whose values are secrets, matched by name.
#
# Three callers need the same answer and must not disagree about it,
# which is why this lives here rather than in any one of them: sf-ctl's
# show-config redacts matches by default so its output is safe to log
# (and set-config avoids echoing their values), and both sites which
# dump every configuration item -- the daemon startup banner in
# daemons/queues/startup_tasks.py and _config_failure() below -- render
# through redacted_config_items(). The banner writes its lines at INFO,
# and INFO and above is shipped to Loki, so a secret which reaches it
# leaves the cluster. The same reasoning puts handles_credentials() in
# external_api/base.py rather than in app.py.
#
# Matched against the canonical (upper-case) spelling of the name, see
# canonical_config_key_name() below; a lower-case row is the same row.
#
# Match generously -- under-matching leaks a credential, while
# over-matching merely hides a value. The name pattern does in fact
# over-match today, catching the integer API_TOKEN_DURATION,
# FEDERATION_MAX_TOKEN_BYTES and KERBSIDE_TOKEN_DURATION. Callers
# should therefore decide through config_value_is_secret() below, which
# exempts the fields SFConfig declares as numbers, rather than testing
# this pattern against a key name alone.
#
# This is deliberately belt-and-braces with the SecretStr types on the
# secret-carrying fields themselves. The dumping sites iterate every
# configuration item rather than named ones, so a name check is what
# covers a secret option which does not exist yet; the types are what
# cover every other way a field might be stringified. Removing either
# one re-opens a hole the other does not close.
#
# The match is case-insensitive because the names tested against it are
# not all ours to choose. pydantic-settings reads the environment
# case-insensitively, so a lowercase cluster_config row -- say
# auth_secret_seed -- is live configuration, and while this pattern
# matched uppercase names only such a row was printed by show-config
# and exported into every daemon environment (#4702). This is paired
# with the declared-field test in _exportable_cluster_config_key()
# normalising to uppercase: matching more names here without that would
# withhold a declared field's lowercase row from the environment, and
# AUTH_SECRET_SEED is exactly such a field.
SECRET_CONFIG_KEY_RE = re.compile(
    r'(SECRET|PASSWORD|PASSPHRASE|TOKEN|AUTH_HEADER|_SEED$|_KEY$)',
    re.IGNORECASE)


def canonical_config_key_name(key_name: str) -> str:
    """The spelling of a cluster_config row name every comparison uses.

    Row names are case-insensitive identifiers whose canonical spelling
    is upper case. Nothing else is consistent with how the rows are
    consumed: pydantic-settings matches environment variable names
    case-insensitively, so a row named ``kerbside_url`` exported as
    ``SHAKENFIST_kerbside_url`` sets the ``KERBSIDE_URL`` field exactly
    as the upper-case row would, and the table's primary key is a
    utf8mb4 string column, which under MariaDB's default collations
    compares case-insensitively too. A name check which compares the
    spelling as written therefore disagrees with the loader about which
    field a row sets: the pattern above did not match
    ``auth_secret_seed``, so such a row was printed by show-config and
    exported into every daemon's environment unredacted, and the deploy
    preflight did not see a lower-case row shadowing a Kerbside
    variable.

    sf-ctl stores the canonical spelling, and every name comparison in
    this module -- the export filter, the secret predicate -- is made
    on it, so a row written before that, by hand or by an older sf-ctl,
    behaves exactly like its upper-case spelling.
    """
    return key_name.upper()


# The sentinel AUTH_SECRET_SEED carries until an operator sets one, which
# verify_config() refuses to start on.
#
# Named rather than written twice because the field is a SecretStr, and
# SecretStr('x') == 'x' is False. Comparing the field against a bare
# string literal is therefore always false, silently, which would turn
# that refusal into a cluster happily signing tokens with the shipped
# default. The comparison must unwrap, and there are exactly two places
# which legitimately read this value: verify_config() below, and
# external_api/app.py where it becomes JWT_SECRET_KEY.
UNCONFIGURED_AUTH_SECRET_SEED = '~~unconfigured~~'


def get_node_name() -> str:
    return socket.getfqdn()


def _parse_comma_separated_hosts(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(',') if item.strip()]
    return value


def _exportable_cluster_config_key(key_name: str) -> bool:
    """May this cluster_config row be exported into os.environ?

    The cluster_config table is not only the backing store for SFConfig
    fields. It is also a general cluster-wide key/value store, and
    things which are not configuration options live in it -- most
    importantly KERBSIDE_JWT_SIGNING_KEY, whose value is a JSON
    document containing an unencrypted Ed25519 PKCS8 private PEM.

    load_cluster_config() used to export every row unconditionally,
    which put that private key into the environment of every Shaken
    Fist daemon on every node -- including nodes which are neither API
    nodes nor hypervisors and have no business holding it -- and, since
    daemons/privexec/main.py spawns children with env=None, into every
    privileged child process too, where it is readable from
    /proc/<pid>/environ. Anyone who can read it can forge a console
    token for any instance in the cluster, and kerbside verifies
    offline, so the forgery would never be visible to Shaken Fist. The
    only reader of that row is shakenfist/util/vdi_tokens.py, which
    reads it through mariadb.get_cluster_config_value() -- a database
    read which does not consult os.environ -- so nothing needs it here.

    The rule is therefore: a row which corresponds to a declared
    SFConfig field is always exported, because that is what the
    environment-variable mechanism is for; a row which does not, and
    whose name matches SECRET_CONFIG_KEY_RE, is not.

    The declared-field test comes first, and that ordering is
    load-bearing rather than incidental. AUTH_SECRET_SEED matches
    SECRET_CONFIG_KEY_RE via ``_SEED$`` and is a real secret, but it is
    also a declared field which SFConfig reads from the environment,
    and it has to keep being exported or every daemon in the cluster
    signs and verifies JWTs with the unconfigured sentinel. So a
    "never export a secret" filter -- the obvious simplification of
    this function -- breaks authentication cluster-wide. Do not make
    it. KERBSIDE_JWT_SIGNING_KEY is caught because it matches via
    ``_KEY$`` *and* is not a declared field.

    Both tests are case-insensitive, because pydantic-settings reads
    the environment case-insensitively and so a lowercase row is live
    configuration (#4702). A lowercase row naming a declared field
    must keep being exported -- an operator who set auth_secret_seed
    has a working cluster today, and a case-sensitive declared-field
    test paired with a case-insensitive secret pattern would silently
    withhold it on upgrade -- while a lowercase row naming an
    undeclared secret is just as much a credential as its uppercase
    twin. The uppercase normalisation is total because every SFConfig
    field name is uppercase, which a unit test pins.
    """
    key_name = canonical_config_key_name(key_name)
    if key_name in SFConfig.model_fields:
        return True
    return SECRET_CONFIG_KEY_RE.search(key_name) is None


def load_cluster_config() -> None:
    """Load cluster-wide config into environment variables.

    Not every cluster_config row is exported --
    ``_exportable_cluster_config_key()`` above is the filter, and the
    reason it exists. Both read paths below apply it, and neither may
    stop applying it.

    If MARIADB_HOST is set, this process has direct MariaDB
    access available and uses it. Direct access is preferred
    when available because it avoids a self-loop through the
    sf-database gRPC tier.

    NOTE: this is the one MariaDB dispatch in the codebase which
    is not per-caller. Everywhere else only the daemons named in
    ``mariadb.DIRECT_MARIADB_CALLERS`` may act on MARIADB_HOST;
    here any process which can see it uses it, so on a
    database-tier node every daemon makes one direct MariaDB
    connection at startup. That is a deliberate exception rather
    than an oversight: this runs at ``shakenfist.config`` import
    time, before any entry point has been able to call
    ``set_caller_identity()``, so there is no identity to
    consult. The cost is one connection per daemon start, which
    is invisible to the tier's metrics and connection
    accounting. Anything which needs to be visible there must go
    through mariadb.py rather than being added here.

    Otherwise, if MARIADB_GATEWAY_HOSTS is set, the process
    reaches the sf-database tier via gRPC, over the same
    client-side load-balanced channel (across every endpoint in
    the list) that the rest of the code uses.

    Falls back silently on any failure so that fresh-install
    nodes with no database daemon yet can still start.

    Built inline to avoid a circular import (mariadb.py imports
    config.py, so the bootstrap channel cannot route through it).
    """
    mariadb_host = os.getenv('SHAKENFIST_MARIADB_HOST')
    if mariadb_host:
        try:
            import sqlalchemy as sa

            port = int(os.getenv('SHAKENFIST_MARIADB_PORT', '3306'))
            user = os.getenv('SHAKENFIST_MARIADB_USER', 'shakenfist')
            password = os.getenv('SHAKENFIST_MARIADB_PASSWORD', '')
            database = os.getenv(
                'SHAKENFIST_MARIADB_DATABASE', 'shakenfist')

            url = (
                f'mariadb+mysqldb://{user}:{password}'
                f'@{mariadb_host}:{port}/{database}'
            )
            engine = sa.create_engine(url)
            with engine.connect() as conn:
                rows = conn.execute(sa.text(
                    'SELECT key_name, value_json FROM cluster_config'
                )).fetchall()

            for key_name, value_raw in rows:
                if not _exportable_cluster_config_key(key_name):
                    # Withheld silently and on purpose: this runs at
                    # import time, before logging is configured, so
                    # there is nowhere to say so. `sf-ctl show-config`
                    # lists every row (redacting the values) and is the
                    # diagnosis path for an operator whose undeclared,
                    # secret-named row is not reaching a daemon.
                    continue
                # Raw SQL gets the stored string; JSON-decode so we
                # match the gRPC path's behavior.
                try:
                    value = json.loads(value_raw)
                except (TypeError, ValueError):
                    value = value_raw
                if isinstance(value, (dict, list)):
                    value = json.dumps(value)
                os.environ['SHAKENFIST_%s' % canonical_config_key_name(
                    key_name)] = str(value)
            return

        except Exception:
            # Table may not exist yet on a fresh install; or
            # MariaDB may not be reachable. Fall through silently
            # so bootstrap keeps working.
            return

    hosts_raw = os.getenv('SHAKENFIST_MARIADB_GATEWAY_HOSTS', '')
    if not hosts_raw:
        return
    hosts = [h.strip() for h in hosts_raw.split(',') if h.strip()]
    if not hosts:
        return

    db_port = os.getenv('SHAKENFIST_MARIADB_GATEWAY_PORT', '13005')

    try:
        from shakenfist.protos import database_pb2
        from shakenfist.protos import database_pb2_grpc
        from shakenfist.util.grpc_channel import make_database_channel

        channel = make_database_channel(hosts, int(db_port))
        stub = database_pb2_grpc.DatabaseServiceStub(channel)
        request = database_pb2.ClusterConfigRequest()

        response = stub.GetClusterConfig(request, timeout=5)

        for entry in response.entries:
            if not _exportable_cluster_config_key(entry.key_name):
                # See the direct branch above for why this is silent.
                continue
            value = json.loads(entry.value_json)
            os.environ['SHAKENFIST_%s' % canonical_config_key_name(
                entry.key_name)] = str(value)

        channel.close()

    except Exception:
        # Match current behavior: silently ignore unavailable
        # database service. On fresh installs the database
        # service may not be running yet.
        return


class SFConfig(BaseSettings):
    ###################
    # Deployment Wide #
    ###################

    # API Options
    API_ASYNC_WAIT: int = Field(
        60,
        description=(
            'Default deadline for ``BaseClusterOperation.raise_for_error()``: '
            'how long an internal caller (or REST handler) will block waiting '
            'for an enqueued cluster operation to reach a terminal state. The '
            'earlier 15 s value was too aggressive for the cascading '
            'wait-on-op patterns -- under cluster load a ``net_op`` that '
            'took 16 s to dispatch tripped '
            'a 15 s waiter even though the op itself was healthy. Long-running '
            'startup paths still override this explicitly.'
        )
    )
    API_DRAIN_GRACE: int = Field(
        25,
        description=(
            'On SIGTERM, how long sf-api keeps serving while /readyz reports '
            '503 so the load balancer drops this node on its next probe before '
            'workers stop. systemd TimeoutStopSec must exceed this plus '
            'gunicorn graceful_timeout.'
        )
    )
    # SecretStr so that dumping the configuration -- which the sf-queues
    # startup banner does for every field -- renders asterisks rather
    # than the seed every JWT in the cluster is signed with. Read the
    # real value with .get_secret_value(); there are two such reads,
    # both listed on UNCONFIGURED_AUTH_SECRET_SEED below.
    AUTH_SECRET_SEED: SecretStr = Field(
        SecretStr(UNCONFIGURED_AUTH_SECRET_SEED),
        description='A random string to seed auth secrets with.'
    )
    API_TOKEN_DURATION: int = Field(
        15,
        description='How long in minutes an API token is valid for.'
    )
    # Literal rather than str so a typo fails at config load. 'Enforce'
    # or 'enforced' silently meaning warn is exactly the operator error
    # that would otherwise go unnoticed until an incident.
    API_VALIDATION_MODE: Literal['off', 'warn', 'enforce'] = Field(
        'enforce',
        description=(
            'What the request validation layer does with input which does '
            'not match an endpoint\'s published parameter declarations. '
            '"enforce" -- the default -- answers 400 in the API error '
            'shape, naming the offending parameter, for every finding -- '
            'a missing-required one included, so a parameter declared '
            'required but omitted, or sent as an explicit null, is '
            'refused too; "warn" records what it would have '
            'rejected and leaves the response to the handler; "off" '
            'disables the layer entirely. "warn" and "off" are the '
            'rollback for an operator whose callers send input the '
            'published declarations do not describe. Neither restores the '
            'pre-validation behaviour exactly: an undeclared body key '
            'answers 500 rather than 400, and the handler guards refuse in '
            'every mode -- see '
            'docs/developer_guide/writing_an_endpoint.md.'
        )
    )
    API_MAX_REQUEST_BODY_BYTES: int = Field(
        1048576,
        description=(
            'The largest request body the API accepts on JSON-carrying '
            'routes, in bytes. Refused with a 413 before any reader: '
            'the request validation layer walks everything the body '
            'parser produces, so its cost is bounded by bounding what '
            'is parsed (issue 4249). Routes which declare the raw '
            'request body (the upload data endpoint) are exempt, '
            'because their bodies are binary chunks streamed to disk '
            'rather than JSON walked in memory. A request carrying a '
            'Transfer-Encoding header but no Content-Length is refused '
            'with 411, so chunked encoding cannot opt out of the '
            'limit; a bodyless request without a declared length still '
            'passes. The default comfortably exceeds any request the '
            'shipped client sends.'
        )
    )
    AGENT_OPERATION_DEFAULT_DEADLINE: int = Field(
        600,
        description=(
            'The wall-clock budget in seconds applied to an agent operation '
            'whose creator did not ask for one. The API server converts it '
            'to an absolute timestamp at request receipt, so queue time and '
            'preflight time both count against it. A client may pass an '
            'explicit deadline_seconds of 0 to ask for no wall-clock '
            'deadline; then only the progress timeout, or failing that '
            'AGENT_OPERATION_MAX_DEADLINE, bounds it. Enforced in four places: an expired operation '
            'is retired when the sidechannel daemon looks for work, '
            'when a preflight task promotes it to queued, and by the '
            'executor while it runs; and the reaper in the sidechannel daemon '
            'expires one still awaiting preflight a minute past its '
            'deadline, in case its preflight task never ran. An operation which runs out of '
            'budget moves to the expired state, which is distinct from '
            'error. This replaced a hardcoded 900 second backstop in '
            'the sidechannel daemon, so the effective default is now '
            'tighter than it used to be.'
        )
    )
    AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT: int = Field(
        30,
        description=(
            'Seconds without forward progress which are fatal to an agent '
            'operation, applied to operations containing a progress-capable '
            'command when the creator did not ask for one. A client may '
            'pass an explicit progress_timeout_seconds of 0 to disable it. '
            'The value comes from a measurement recorded in '
            'docs/operator_guide/agent_operations.md: across 50 '
            'transfers in five merge-queue CI runs the worst complete '
            'transfer was 625 MB in 2.83 s and 48 of 50 finished in under '
            '0.44 s, so 30 seconds is roughly ten times the worst total '
            'duration -- let alone any gap within one -- while detecting the '
            '#3516 sidechannel wedge thirty times faster than the 900 '
            'second constant it replaced. Enforced by the sidechannel '
            'executor, and only while a command which can actually '
            'report progress is in flight -- an execute of a long '
            'running command reports nothing until it finishes and is '
            'never subject to it. An operation which stalls moves to '
            'the expired state, which is distinct from error.'
        )
    )
    AGENT_OPERATION_DEPENDENCY_WAIT: int = Field(
        300,
        ge=1,
        description=(
            'How long in seconds an agent operation may sit at the head of '
            'its instance\'s queue waiting for an operation it declared a '
            'dependency on, before it is given up on and moved to the abort '
            'state. The clock is wall-clock, anchored on the first dispatch '
            'pass which found the operation blocked and recorded on the '
            'operation itself, rather than a count of passes -- so how '
            'often the dispatcher gets around to looking does not change '
            'how long a caller waits. It is also the ceiling a per-edge '
            'settle delay is refused against, because the dispatcher adds a '
            'declared settle to this budget once the dependency has been '
            'seen to finish: an operation with a settle can therefore hold '
            'the queue head for this budget plus the settle, and capping '
            'the settle here caps that hold at twice this value. That '
            'extension covers the edge being settled while it is the '
            'last thing holding the operation; an operation with '
            'another unfinished edge has already spent this budget by '
            'the time a long settle elapses, so that edge gives up as '
            'soon as it is reached. Lowering this option is also a '
            'client visible API change, because it is the published '
            'ceiling on settle_seconds. A '
            'dependency wait legitimately '
            'contains the dependency\'s own queue wait as well as its '
            'execution, so the default is roughly twice the worst single '
            'hop latency a production cluster has produced; a chain several '
            'hops deep against a busy instance can legitimately exceed it '
            'and will be aborted. Raising it buys those chains room at '
            'somebody else\'s expense, which is the trade worth '
            'understanding before changing it: a blocked operation keeps '
            'its place in its instance\'s queue and blocks the operations '
            'behind it, so this is also the longest one caller\'s stalled '
            'chain may hold up operations another caller submitted against '
            'the same instance.'
        )
    )
    # An attempt is counted at the point the operation transitions to
    # executing, which is immediately before its first command is
    # written to the socket. Two consequences worth knowing, neither
    # of which belongs in text an operator reads:
    #
    # A dispatch which never reaches the agent -- the channel will not
    # open, or the agent never welcomes us -- leaves the operation
    # queued and costs nothing, because the transition never happens.
    # Counting dispatches instead would let an instance with a flaky
    # agent channel burn the whole cap in seconds without a command
    # ever being sent.
    #
    # A socket error on that first send does cost an attempt, since
    # the counter moves with the state machine rather than with the
    # wire. That is deliberate: an operation which is executing with
    # an uncounted attempt would compare against the cap wrongly for
    # the rest of its life.
    #
    # ge=1 rather than ge=0 because 0 does not mean "no retries", it
    # makes the first cap comparison true and disables retry entirely
    # while reporting "after 1 attempts" -- indistinguishable in the
    # logs from a working configuration.
    AGENT_OPERATION_MAX_ATTEMPTS: int = Field(
        3,
        ge=1,
        description=(
            'The number of times an agent operation may be dispatched '
            'to the agent before it is allowed to reach a terminal '
            'state, counting the first attempt plus retries -- so the '
            'default of 3 means one attempt and two retries. It bounds '
            'retries of an operation which reached the agent, and is '
            'not a bound on how many times the sidechannel daemon will '
            'try to dispatch one whose agent it cannot talk to. '
            'Retrying restarts the command list from index 0, which an '
            'execute operation cannot do without repeating a side '
            'effect the agent cannot take back, so execute operations '
            'are never retried whatever this is set to.'
        )
    )
    AGENT_OPERATION_MAX_DEADLINE: int = Field(
        86400,
        ge=1,
        description=(
            'The largest number of seconds a caller may pass as '
            'deadline_seconds or progress_timeout_seconds when creating an '
            'agent operation. A larger value is refused with a 400, and the '
            'published API specification carries this as those parameters\' '
            'maximum. It is also the backstop for an operation whose caller '
            'disabled both budgets at once -- a deadline_seconds of 0 with '
            'no live progress timeout, which every agent/execute created '
            'with a deadline_seconds of 0 is -- because such an operation '
            'would otherwise hold its instance\'s single agent executor '
            'slot for as long as the guest command cared to run (issue '
            '#4074): instead it is expired this many seconds after it last '
            'changed state. A deadline_seconds of 0 alongside a live '
            'progress timeout still means no wall-clock deadline at all, so '
            'a very large transfer which keeps making progress is never '
            'expired by this. Set it to at least '
            'AGENT_OPERATION_DEFAULT_DEADLINE, or an omitted '
            'deadline_seconds will be granted more time than an explicit '
            'one may ask for.'
        )
    )
    FEDERATION_MAX_TOKEN_BYTES: int = Field(
        16384,
        description=(
            'The largest federated exchange request body accepted, in '
            'bytes. Refused before any parsing, because /auth/federated is '
            'unauthenticated and parsing an attacker-sized JWT is work '
            'done on their behalf. Comfortably above a real identity '
            'token, which is typically one to two kilobytes.'
        )
    )
    FEDERATION_JWKS_CACHE_SECONDS: int = Field(
        300,
        # ge=1 because PyJWKClient refuses a lifespan of zero or less in
        # its constructor, and that constructor runs inside
        # JWKSCache._client_and_lock rather than at startup -- so
        # without the bound a mistyped value is a 500 and a traceback on
        # every exchange instead of a configuration error.
        ge=1,
        description=(
            'How long in seconds a trusted issuer\'s JWKS is cached before '
            'being refetched. Lower values shorten the window in which a '
            'key the issuer has revoked is still accepted; higher values '
            'reduce load on the issuer. An unknown key id can also trigger '
            'a refetch before this expires, subject to '
            'FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS, so raising this '
            'does not by itself delay recognising a newly rotated key.'
        )
    )
    FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS: int = Field(
        30,
        # Zero is meaningful and documented, negative is not -- and
        # PyJWKClient refuses a negative value in a constructor which
        # runs per exchange rather than at startup. See
        # FEDERATION_JWKS_CACHE_SECONDS above.
        ge=0,
        description=(
            'The shortest interval in seconds between a successful JWKS '
            'fetch and a refetch forced by an unrecognised key id. The '
            'window is measured from any successful fetch, including the '
            'first one and a refetch after FEDERATION_JWKS_CACHE_SECONDS '
            'expires, not only from a previous forced fetch. A token '
            'signed with a key we have never seen is how an issuer key '
            'rotation announces itself, so it is worth a fetch -- but it '
            'is also something any anonymous caller of the exchange '
            'endpoint can fabricate, and without a floor each fabricated '
            'key id is another fetch held under that issuer\'s lock. The '
            'cost is that a rotation landing inside the window is not '
            'recognised until it elapses. Zero disables the floor and '
            'fetches on every unrecognised key id, which is what PyJWT '
            'did before 2.14. Setting this at or above '
            'FEDERATION_JWKS_CACHE_SECONDS disables forced refetches '
            'altogether, because the cache expiry fetch restarts the '
            'window before it can elapse; rotation is then only picked '
            'up when the cache expires.'
        )
    )
    FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS: int = Field(
        5,
        # ge=1 for the same reason as its discovery sibling below: 0
        # does not mean 'no timeout' here. Every socket operation would
        # fail immediately and the body deadline would expire before
        # the first chunk, so every exchange would be refused with a
        # message blaming the identity provider.
        ge=1,
        description=(
            'How long in seconds to wait for a trusted issuer\'s JWKS '
            'endpoint before giving up. The fetch happens while holding '
            'that issuer\'s refetch lock, so this is also the longest one '
            'unreachable identity provider can pin an API worker. PyJWT '
            'defaults to 30 seconds, which is long enough that a provider '
            'blackholing traffic exhausts the worker pool. The value is '
            'applied three times, as the discovery timeout is: as the '
            'connect timeout, as the timeout for each individual read, '
            'and as a deadline over the whole body transfer once the '
            'response has started. The third is needed because the first '
            'two are all the HTTP library offers, and a provider sending '
            'one byte just inside each read timeout would otherwise be '
            'bounded only by FEDERATION_JWKS_MAX_BYTES -- which on the '
            'defaults is days rather than seconds. So the worst case for '
            'one fetch is roughly this value for the connect plus this '
            'value for the body.'
        )
    )
    FEDERATION_JWKS_MAX_BYTES: int = Field(
        65536,
        # ge=1 for the same reason as the timeout above: 0 does not mean
        # 'unlimited', it refuses every key set on the first chunk.
        ge=1,
        description=(
            'The largest JWKS document accepted from a trusted issuer, in '
            'bytes. The body is read up to this much and refused beyond '
            'it, rather than being measured by its Content-Length, which '
            'is what the provider claims rather than what it sends. '
            'Nothing else bounds a response which is not a key set at all '
            '-- an HTML login page, or a tarball behind a misconfigured '
            'reverse proxy. A real key set is a few kilobytes. This is the '
            'anonymous half of the pair: unlike '
            'FEDERATION_DISCOVERY_MAX_BYTES, which bounds a fetch an '
            'administrator asked for, this fetch happens inside an API '
            'worker on behalf of an unauthenticated caller of '
            '/auth/federated or /auth/login.'
        )
    )
    FEDERATION_DISCOVERY_FETCH_TIMEOUT_SECONDS: int = Field(
        5,
        # ge=1 because 0 does not mean "no timeout" here: the HTTP
        # library would fail every connect immediately, and the body
        # deadline below would expire before the first chunk, so every
        # fetch would be refused with a message blaming the provider.
        ge=1,
        description=(
            'How long in seconds to wait for a trusted issuer\'s OpenID '
            'Connect discovery document before giving up. Separate from '
            'FEDERATION_JWKS_FETCH_TIMEOUT_SECONDS, whose value is tied to '
            'the request path hazard of one unreachable provider pinning an '
            'API worker per queued anonymous exchange: discovery runs only '
            'when an administrator creates, updates or refreshes an issuer, '
            'where a slow provider costs that administrator their own '
            'request and nothing else. One setting for both would mean an '
            'operator who lengthens the administrative timeout lengthens '
            'the anonymous one too. The value is applied three times: as '
            'the connect timeout, as the timeout for each individual read, '
            'and as a deadline over the whole body transfer once the '
            'response has started. The third is needed because the first '
            'two are all the HTTP library offers, and a provider which '
            'sends one byte just inside each read timeout would otherwise '
            'be bounded only by FEDERATION_DISCOVERY_MAX_BYTES -- which on '
            'the defaults is days rather than seconds. So the worst case '
            'for one fetch is roughly this value for the connect plus this '
            'value for the body.'
        )
    )
    FEDERATION_DISCOVERY_MAX_BYTES: int = Field(
        65536,
        # ge=1 for the same reason as the timeout above: 0 does not mean
        # "unlimited", it refuses every document on the first chunk.
        ge=1,
        description=(
            'The largest OpenID Connect discovery document accepted from a '
            'trusted issuer, in bytes. The body is read up to this much and '
            'refused beyond it, rather than being measured by its '
            'Content-Length, which is what the provider claims rather than '
            'what it sends. Nothing else bounds a response which is not a '
            'discovery document at all -- an HTML login page, or a tarball '
            'behind a misconfigured reverse proxy. A real document is a few '
            'kilobytes. Distinct from FEDERATION_MAX_TOKEN_BYTES, which '
            'bounds a request body we are sent rather than a response we '
            'fetch.'
        )
    )
    FEDERATION_JWKS_CA_BUNDLE: str = Field(
        '',
        description=(
            'Path to a PEM file of extra certificate authorities to trust '
            'when fetching a trusted issuer\'s JWKS. Empty, the default, '
            'means the system trust store alone. Set this when the identity '
            'provider is behind a private CA -- a self hosted Authentik or '
            'Keycloak usually is. The anchors are added to the system ones '
            'rather than replacing them, so configuring this does not stop '
            'a public issuer like GitHub from verifying. It also does not '
            'relax anything else: jwks_uri must still be https, and a '
            'certificate which chains to neither set is still refused.'
        )
    )
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(
        600,
        ge=0,
        description=(
            'Attempts allowed per source address per minute at POST /auth, '
            'the unauthenticated route which trades a namespace key for an '
            'access token. 0 disables it. Separate from '
            'FEDERATION_RATE_LIMIT_PER_MINUTE, and far larger, because this '
            'is the ordinary authentication path every client takes rather '
            'than an occasional exchange: a CI fleet behind one NAT address '
            'legitimately reaches it many times a minute, and a budget '
            'sized for the exchange would answer 429 to all of them. '
            'Counted on its own prefixed key in the same table, so a burst '
            'here cannot throttle an exchange or a login, or the reverse. '
            'Size it knowing what one request costs: the handler compares '
            'the presented secret against every live key in the namespace '
            'named, because it cannot know which of them the secret is '
            'meant to match. This bounds how often a source may ask, not '
            'what one ask costs; what keeps that cost affordable is the '
            'hash each key is stored under, which is microseconds for a '
            'cluster minted secret and a bcrypt comparison for an operator '
            'chosen one.'
        )
    )
    FEDERATION_RATE_LIMIT_PER_MINUTE: int = Field(
        60,
        description=(
            'How many federated exchange attempts one source address may '
            'make per minute before being refused with a 429. Counted in '
            'MariaDB rather than in the worker, so the limit is cluster '
            'wide rather than per gunicorn worker. Set to 0 to disable '
            'rate limiting entirely. Note that behind a reverse proxy '
            'which does not rewrite the source address every request '
            'appears to come from the proxy, which makes this a single '
            'global limit -- size it accordingly.'
        )
    )
    FEDERATION_MAX_LOGIN_CREDENTIALS: int = Field(
        16,
        # ge=1 because a cap of zero refuses every login on a cluster
        # which has any matching mapping rule at all, which is not how
        # anybody would choose to turn human login off -- removing the
        # rules, or the issuer's client identifier, is.
        ge=1,
        description=(
            'The most namespace keys one human login may mint. A person\'s '
            'entitlements are every mapping rule their identity satisfies, '
            'one key per rule, and each key costs a hash, a pair of '
            'database rows and an event: with no cap, one valid identity '
            'token commands as much of that work as the cluster happens to '
            'have matching rules. A '
            'login which matches more rules than this is refused outright '
            'rather than truncated, because a person cannot tell a short '
            'credential set from a complete one and would discover the '
            'difference as a permission denied in whichever namespace fell '
            'off the end. The default is twice the largest credential set '
            'measured in use. Raising it raises the work one token can '
            'command; FEDERATION_RATE_LIMIT_PER_MINUTE bounds how often a '
            'source may try.'
        )
    )
    API_ADVERTISED_HOST: str = Field(
        'localhost',
        description='The DNS name of the REST API host as advertised to users.'
    )
    API_ADVERTISED_BASE_PATH: str = Field(
        '/',
        description='The URL at API_ADVERTISED_HOST that the API is rooted at.'
    )
    API_ADVERTISED_HTTP_SCHEMES: str = Field(
        'http',
        description='Space separated list of schemes (http, https) for the API.'
    )

    # Monitoring Options
    RESOURCES_METRICS_PORT: int = Field(
        13001,
        description='Where to expose internal metrics from the resources daemon.'
    )
    CLUSTER_METRICS_PORT: int = Field(
        13007,
        description='Where to expose internal metrics from the cluster daemon.'
    )

    # Scheduler Options
    SCHEDULER_CACHE_TIMEOUT: int = Field(
        5, description='How long the scheduler should cache things for.'
    )
    OBJECT_CACHE_TTL_IMMUTABLE: int = Field(
        300,
        description=(
            'Seconds to cache the static values of objects whose static '
            'row changes only on create, delete, or a version-upgrade '
            'persist (instance, network, networkinterface, agentoperation, '
            'ipam). Some of these do have an update_<type> -- it evicts, '
            'which is what keeps the tier correct -- so an updater added to '
            'a type in this tier must evict too. Only cross-process '
            'deletion can make these stale, so the TTL can be long. '
            '0 disables this cache tier.'
        )
    )
    OBJECT_CACHE_TTL_MUTABLE: int = Field(
        30,
        description=(
            'Seconds to cache the static values of objects whose row can be '
            'rewritten by an online version upgrade (node, blob, artifact, '
            'upload, dnsmasq, namespace). Kept short to bound cross-process '
            'upgrade staleness. 0 disables this cache tier.'
        )
    )
    OBJECT_CACHE_MAX_ENTRIES: int = Field(
        20000,
        description=(
            'Maximum entries held in the in-process static object cache. '
            'TTL expiry is lazy -- an entry is only reclaimed when its own '
            'key is read again -- so without this bound the cache retains '
            'every object a process has ever read, not its working set. On '
            'overflow, expired entries are dropped first and then the '
            'entries with the least remaining fraction of their own TTL, so '
            'that the two TTL tiers compete for the space on equal terms. '
            '0 disables the bound.'
        )
    )
    SCHEDULER_TARGET_LOAD: float = Field(
        0.75,
        description=(
            'The target sustained load per schedulable thread (logical '
            'CPU) used to weight candidate selection during scheduling. '
            'Nodes with more headroom below this target draw a larger '
            'share of new instances.'
        )
    )
    SCHEDULER_DEMAND_PER_VCPU: float = Field(
        0.6,
        description=(
            'The expected-demand feedforward term for scheduler '
            'reservations: each placement adds this much anticipated '
            'load per requested vCPU to the target node\'s '
            'expected_demand, closing the actuation-to-observation gap '
            'for correlated placement bursts before their load shows in '
            'measured metrics. The capacity reconciler decays each '
            'placement\'s contribution linearly to zero over '
            'SCHEDULER_DEMAND_DECAY_SECONDS of instance age. The '
            'default is the conservative burst figure measured on a '
            'CI-dominated cluster, where steady-state demand ran '
            '0.12-0.35 load per allocated vCPU and a burst peak was '
            'estimated at 0.6; the burst figure is the relevant one '
            'because bursts are what the term exists to spread. A node '
            'is refused only once its measured load plus expected '
            'demand exceeds SCHEDULER_TARGET_LOAD per schedulable '
            'thread, so this value sets how many '
            'placements a quiet node absorbs before the scheduler '
            'prefers its neighbours.'
        )
    )
    SCHEDULER_DEMAND_DECAY_SECONDS: int = Field(
        600,
        description=(
            'How long, in seconds, a placement contributes to a node\'s '
            'expected_demand. Each placement starts at vcpus x '
            'SCHEDULER_DEMAND_PER_VCPU and the capacity reconciler '
            'decays that contribution linearly to zero over this window '
            'of instance age, by which time the real load is assumed to '
            'be visible in measured metrics. The default is an '
            'unmeasured provisional seed: no time-to-visible-load '
            'figure has been taken for it yet.'
        )
    )
    CPU_OVERCOMMIT_RATIO: float = Field(
        3.0,
        description=(
            'How many vCPUs to admit per schedulable logical CPU (thread). '
            'The schedulable thread count is published by the resources '
            'daemon and excludes the threads reserved by '
            'NODE_CPU_RESERVATION_THREADS. The '
            'default was measured on a CI-dominated cluster; the historic '
            'default of 16 assumed many mostly-idle instances and in '
            'practice never rejected a node.'
        )
    )
    RAM_OVERCOMMIT_RATIO: float = Field(
        3.0,
        description=(
            'How much vRAM per real unit of RAM, that is if Kernel Shared '
            'Memory (KSM) is enabled, how much to overcommit memory because '
            'of shared pages. The default of 3.0 assumes KSM deduplicates '
            'most guest memory, which holds only for fleets of many '
            'near-identical, mostly-idle guests. Workloads which dirty '
            'most of their allocation with unique pages (CI, databases, '
            'container hosts) get little KSM profit and should run much '
            'closer to 1.0-1.25, or the hosts will swap and eventually '
            'OOM-kill instances.'
        )
    )
    SCHEDULER_DISK_OVERCOMMIT: float = Field(
        5.0,
        description=(
            'Disk capacity claims are virtual disk sizes, which heavily '
            'over-claim actual usage for sparse images. This ratio '
            'multiplies the free-space headroom term of the node disk '
            'limit derivation, so admission can overcommit empty space '
            'while a genuinely full disk still admits nothing.'
        )
    )
    NODE_RAM_RESERVATION_GB: float = Field(
        2.0,
        description=(
            'How much RAM (in GB) is reserved for the operating system and '
            'host-level system services on this node. This is a single '
            'absolute per-node value; Ansible templates it per host, '
            'adding a bump for network and database nodes, and an '
            'operator may override it from the inventory.'
        )
    )
    NODE_CPU_RESERVATION_THREADS: int = Field(
        2,
        description=(
            'How many hardware threads (not physical cores) are reserved '
            'for the operating system and host-level system services on '
            'this node. This is a single absolute per-node value; Ansible '
            'templates it per host, doubling it on network and database '
            'nodes, and an operator may override it from the inventory.'
        )
    )
    NODE_DISK_RESERVATION_GB: float = Field(
        20.0,
        description=(
            'How much free disk (in GB) to keep on every filesystem the '
            'resources daemon tracks on this node. A single absolute '
            'per-node value that Ansible templates per host and an '
            'operator may override from the inventory.'
        )
    )

    # Network Options
    FLOATING_NETWORK: str = Field(
        '192.168.20.0/24',
        description=(
            'Network block used for NAT egress from VMs and floating IPs.'
        )
    )
    NETWORK_NODE_IP: str = Field(
        '',
        description='Mesh IP of the node which will egress all traffic.',
    )
    DNS_SERVER: str = Field(
        '8.8.8.8',
        description='The DNS server to pass to instances via DHCP.'
    )
    HTTP_PROXY_SERVER: str = Field(
        '',
        description='The URL to an option HTTP proxy used for image downloads.'
    )
    MAX_HYPERVISOR_MTU: int = Field(
        8000,
        description='Maximum network MTU our hypervisors can safely set.'
    )
    NETWORK_OPERATION_WORKERS: int = Field(
        4,
        description=(
            'Number of concurrent network cluster-operation worker threads '
            'in the net daemon. Operations are partitioned across workers '
            'by target network, so ops for the same network always execute '
            'in order on the same worker while different networks proceed '
            'in parallel. Set to 1 to restore fully serial execution.'
        )
    )
    IP_DELETION_HALO_DURATION: int = Field(
        300,
        description='How long an IP is unusable for after being released.'
    )
    MAINTAIN_QUEUE_DEPTH_THRESHOLD: int = Field(
        50,
        description=(
            'Maintain pass is skipped if the combined depth of the network '
            'queue family exceeds this threshold. Prevents piling '
            'reconciliation requests on top of an already backed-up queue.'
        )
    )
    DHCP_PROBE_TIMEOUT: float = Field(
        2.0,
        description=(
            'How long the dnsmasq readiness probe waits for a DHCPACK '
            'before reporting that dnsmasq is not answering DHCP. The '
            'probe is a DHCPINFORM sent inside the network namespace, '
            'so the round trip is local and a healthy server answers '
            'in milliseconds. It is sent three times within this '
            'window, so one dropped datagram is not mistaken for a '
            'wedge. This is a wedge detector, not a latency '
            'budget. Raising it delays detection of a wedged dnsmasq; '
            'lowering it risks reporting a loaded network node as '
            'broken, which rebuilds the network.'
        )
    )
    # ge=0 rather than merely a float: zero means "no bound", which is
    # checked for before the comparison, but a negative value is truthy
    # and makes "health_seconds >= budget" true on the very first
    # network of every pass. That defers every network forever -- no
    # health checks, no rebuilds, no mesh repairs and no routed address
    # routes restored -- while the daemon keeps running and logging
    # passes. It is not undiagnosable once it is running: the deferral
    # node event interpolates the budget with %.1f, so the event stream
    # reads "spent its -1.0 second health check budget and deferred 112
    # networks", which names both the symptom and the cause. What the
    # bound is for is that nothing refuses the value where it is set --
    # sf-ctl set-config writes the row without validating it against
    # this class -- so without the bound the only thing standing between
    # a typo and a cluster which reconciles nothing is an operator
    # reading that event. A small positive value is safe by contrast,
    # because the first network of a pass is always checked before the
    # budget is consulted.
    MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS: float = Field(
        10.0,
        ge=0,
        description=(
            'How long one maintain pass spends health checking networks '
            'before it stops starting new checks and defers the rest to '
            'later passes; the budget is tested before each check, so a '
            'pass can overshoot it by the check in flight. Zero disables '
            'the bound. On the network node a healthy network costs tens of '
            'milliseconds to check -- four execs, one of them the DHCP '
            'probe\'s interpreter start, plus database reads -- so the '
            'default reaches somewhere between one and a few hundred '
            'healthy networks per pass. A network node with more networks '
            'than that defers some of them even when every one is well, and '
            'reaches them over several passes. What the bound is for is the '
            'degraded case, where each unreachable dnsmasq costs a full '
            'DHCP_PROBE_TIMEOUT and a node with many networks can take '
            'longer to check them than the thirty second interval the pass '
            'runs at. The default is a third of that interval, which leaves '
            'the rest of the pass -- the reconciliations it enqueues and the '
            'stray vxlan check -- room to finish inside the cadence. It '
            'bounds only the health checks, not the pass: every network, '
            'deferred or not, is still loaded from the database each pass, '
            'and the pending-operation reads and routed address route '
            'reads for drifted and routed networks are outside the bound '
            'too, so a badly degraded node can still overrun. The '
            'Maintenance pass complete log line\'s '
            'health_check_seconds divided by its networks is what one check '
            'costs on a given node. Networks with a guest or a routed '
            'address on them are checked first, then the longest-waiting, '
            'so a pass which runs out of budget defers networks to a later '
            'pass rather than starving them within each of those tiers. If '
            'that first tier alone exhausts the budget, the remaining '
            'networks go unchecked until it is no longer scarce, which is '
            'the intended trade: a network with neither has no guest which '
            'can fail to get a lease and no routed address whose routes '
            'can go missing.'
        )
    )
    MAINTAIN_RECONCILE_COOLDOWN_SECONDS: int = Field(
        60,
        description=(
            'If the most recent terminal reconciliation op for a network '
            'ended in ERROR within this many seconds, maintain skips '
            'enqueueing another reconciliation for that network. Lets a '
            'previous failure breathe before retrying.'
        )
    )
    MAINTAIN_RECONCILE_CIRCUIT_K: int = Field(
        5,
        description=(
            'If the last K terminal reconciliations for a network all '
            'ended in ERROR, maintain quiesces that network with an '
            'operator-visible event. The next maintain pass naturally '
            're-checks once a fresh reconciliation succeeds, which closes '
            'the circuit.'
        )
    )
    MAINTAIN_STRAY_VXLAN_GRACE_SECONDS: int = Field(
        300,
        description=(
            'How long an on-host vxlan device which matches no network '
            'this node should be on must persist before maintain acts on '
            'it. The grace period exists so devices seen mid-create or '
            'mid-delete are not mistaken for strays. Lowering it makes '
            'the functional test for stray reaping faster and is not '
            'otherwise useful.'
        )
    )

    # Database Options
    CLEANER_DELAY: int = Field(
        3600,
        description=(
            'How long to wait before removing old data from the database.'
        )
    )
    DELETED_OBJECT_SWEEP_SECONDS: int = Field(
        20,
        ge=1,
        description=(
            'The time budget, in seconds, of each pass of the cluster '
            'daemon\'s deleted-object sweep, which runs every minute and '
            'hard deletes objects which have been in a final state for '
            'longer than CLEANER_DELAY. Reading the sweep\'s work from the '
            'database counts against the budget. It caps the work rather '
            'than spending it: a pass with nothing to delete finishes at '
            'once. At the default cap a pass stops at '
            'DELETED_OBJECT_SWEEP_MAX_OBJECTS first, but the budget '
            'becomes the binding limit as the cap is raised -- measured '
            'at a cap of 400, a quarter of passes ended on a 20 second '
            'budget -- so raise this with a cap much above the default. '
            'The per-pass log line says which limit ended a pass in its '
            'stopped_by field.'
        )
    )
    DELETED_OBJECT_SWEEP_MAX_OBJECTS: int = Field(
        100,
        ge=1,
        description=(
            'The most deleted objects one pass of the cluster daemon\'s '
            'deleted-object sweep takes, which with a pass every minute '
            'sets how fast a backlog of deleted objects drains. Each '
            'object taken is either hard deleted or found no longer '
            'eligible. Raise it to drain a large backlog faster, watching '
            'the load on the database tier as you do; lower it to reduce '
            'that load. A pass takes the lower of this and what '
            'DELETED_OBJECT_SWEEP_SECONDS allows, so past a few hundred '
            'objects a pass the budget is what limits the drain and wants '
            'raising alongside this.'
        )
    )
    DELETED_OBJECT_BATCH_SIZE: int = Field(
        25,
        ge=1,
        le=1000,
        description=(
            'How many objects of one type the deleted-object sweep takes '
            'at a time. Most types are hard deleted that many to a '
            'database transaction; instances, namespaces, namespace '
            'claims and nodes are still hard deleted one at a time. '
            'Larger batches mean fewer commits for the same number of '
            'objects but longer transactions. The sweep moves on to the '
            'next type with work after each batch, so this is also how '
            'many objects one type can take before another is served.'
        )
    )
    CLUSTER_OPERATION_RETENTION: int = Field(
        900,
        ge=0,
        description=(
            'How long (in seconds) a finished cluster operation is kept '
            'before the deleted-object sweep may hard delete it, which '
            'takes its events with it. This is the window in which an '
            'operator can read back why an operation did what it did: its '
            'audit events, its queue-wait event and its execution '
            'duration are unreachable once the operation is gone. '
            'Operations are the highest volume object type in the '
            'cluster, which is why they do not simply use CLEANER_DELAY, '
            'but retention sets the number of rows resident (arrival rate '
            'times retention) rather than the rate at which the sweep '
            'deletes them, so raising it costs rows and not sweep '
            'throughput. Before this was tunable the cluster used a '
            'fixed 30 seconds, so set 30 to restore that. Values below '
            'about a minute are for load testing rather than production. '
            'What matters is the gap between an operation erroring and '
            'the next look at it: a dependent operation re-checks its '
            'dependencies at least every 15 seconds while it waits, and a '
            'client polls on its own interval. An errored operation '
            'removed inside that gap makes the dependent cancel for a '
            'missing dependency rather than abort for a failed one, and '
            'gives the client a 404 rather than the error. A minute '
            'covers both with margin; how long the dependent has already '
            'been waiting does not matter. 0 makes an operation eligible '
            'as soon as the sweep sees it.'
        )
    )
    CLUSTER_OPERATION_TARGET_RETENTION: int = Field(
        7 * 24 * 3600,
        description=(
            'How long (in seconds) to retain rows in the '
            'cluster_operation_targets history table for completed or '
            'aborted operations. Active (queued/preflight/executing) '
            'operations are never pruned regardless of age. Set to 0 '
            'to disable pruning.'
        )
    )
    CLUSTER_OP_STUCK_THRESHOLD: int = Field(
        30 * 60,
        description=(
            'Seconds a cluster operation work queue row may remain '
            'claimed before the cluster daemon reaper considers it '
            'stuck. Stuck rows are re-queued, or rejected if they '
            'have exceeded CLUSTER_OP_MAX_ATTEMPTS claims.'
        )
    )
    CLUSTER_OP_UNCLAIMED_THRESHOLD: int = Field(
        300,
        description=(
            'Seconds a cluster operation work queue row may sit '
            'eligible and unclaimed before the cluster daemon reports '
            'it. A row nobody claims is not stuck in the sense '
            'CLUSTER_OP_STUCK_THRESHOLD means -- it has no claim to go '
            'stale -- so nothing else notices it. Reporting only: the '
            'row is not touched. Set to 0 to disable.'
        )
    )
    CLUSTER_OP_MAX_ATTEMPTS: int = Field(
        5,
        description=(
            'Maximum number of times a cluster operation work queue '
            'row may be claimed before the reaper rejects it and '
            'marks the underlying operation as errored.'
        )
    )
    NAMESPACE_KEY_REAP_GRACE: int = Field(
        3600,
        description=(
            'How long (in seconds) after a namespace key expires before '
            'the cluster daemon soft deletes it. An expired key stops '
            'authenticating immediately regardless of this setting; the '
            'grace period only delays the tidy up, so that a key which '
            'has just lapsed is still visible to an operator wondering '
            'why their automation broke. Set to 0 to disable reaping, '
            'in which case expired keys are retained forever.'
        )
    )
    NODE_CHECKIN_MAXIMUM: int = Field(
        120,
        description=(
            'How long to wait before declaring a node to be offline due to '
            'failure to check in.'
        )
    )

    # Image resolver options
    DOWNLOAD_URL_CIRROS: AnyHttpUrl = Field(
        (
            'https://download.cirros-cloud.net/%(vernum)s/'
            'cirros-%(vernum)s-x86_64-disk.img'
        ),
        description='Default download mirror for Cirros images.'
    )
    CHECKSUM_URL_CIRROS: AnyHttpUrl = Field(
        'https://download.cirros-cloud.net/%(vernum)s/%(digest_file)s',
        description=(
            'Default checksum URL for Cirros images. Takes both the '
            'release version and the name of the digest file, because '
            'which digest files a release publishes varies: cirros '
            'publishes SHA256SUMS only from 0.6.3 onwards, and older '
            'releases have MD5SUMS and nothing else. The strongest '
            'digest a release actually publishes is used.'
        )
    )
    LISTING_URL_CIRROS: AnyHttpUrl = Field(
        'https://download.cirros-cloud.net/',
        description='A URL listing all Cirros releases.'
    )

    IMAGE_DOWNLOAD_URL: AnyHttpUrl = Field(
        'https://images.shakenfist.com',
        description='Default download server for Shaken Fist images.'
    )
    REQUIRE_IMAGE_CHECKSUM: bool = Field(
        False,
        description=(
            'Refuse an image fetch from a mirror when no published digest '
            'could be read for it. The default fails open: a digest file '
            'which 404s, times out, or does not name the image lets the '
            'fetch go ahead unverified and records an audit event saying '
            'so. That is right for a fleet whose mirrors publish nothing, '
            'but it means anyone able to stop the digest request arriving '
            'turns the check off. Set this where the configured mirrors '
            'are known to publish digests. A copy served from elsewhere '
            'in the cluster is not a mirror fetch and is unaffected.'
        )
    )

    MAX_IMAGE_TRANSFER_SECONDS: int = Field(
        1800,
        description=(
            'How long to wait for an image transfer to occur before giving up.'
        )
    )

    COMPRESS_SNAPSHOTS: bool = Field(
        True,
        description='Compress snapshots taken of instances.'
    )

    SNAPSHOTS_DEFAULT_TO_THIN: bool = Field(
        False,
        description=(
            'Whether snapshots are thin (just changes from base image) or '
            'thick.'
        )
    )

    # Artifact options
    ARTIFACT_MAX_VERSIONS_DEFAULT: int = Field(
        3,
        description='Default number of versions to keep within an artifact.'
    )
    ARCHIVE_INSTANCE_CONSOLE_DURATION: int = Field(
        0,
        description=(
            'The number of days to archive instance consoles for after '
            'deletion.'
        )
    )

    # Database Service Options
    # NoDecode prevents pydantic-settings from attempting to JSON-decode
    # the env value before the BeforeValidator runs. Without it, a bare
    # comma-separated string like "10.0.0.10" raises JSONDecodeError
    # ("Extra data") because the source treats list[str] as a complex
    # type and tries json.loads() first.
    MARIADB_GATEWAY_HOSTS: Annotated[
        list[str], NoDecode, BeforeValidator(_parse_comma_separated_hosts)
    ] = Field(
        default_factory=list,
        description=(
            'List of sf-database tier endpoints clients connect to. A '
            'single-instance deployment sets this to a one-element list. '
            'When supplied via environment variable, comma-separated '
            'values are parsed into the list.'
        )
    )
    MARIADB_GATEWAY_PORT: int = Field(
        13005,
        description='Port the sf-database gRPC service listens on.'
    )
    MARIADB_GATEWAY_METRICS_PORT: int = Field(
        13006,
        description='Prometheus metrics port for the sf-database daemon.'
    )
    DATABASE_DRAIN_GRACE: int = Field(
        10,
        description=(
            'On shutdown, how many seconds sf-database lets in-flight gRPC '
            'calls finish (having already flipped its health status to '
            'NOT_SERVING and stopped accepting new calls) before it forces '
            'the server down. A cap, not a fixed delay: the server stops as '
            'soon as the last in-flight call ends. Must stay below the '
            'generic sf.service TimeoutStopSec (30s) with margin, or systemd '
            'SIGKILLs the daemon mid-drain.'
        )
    )

    # Loki log shipping options
    LOKI_BASE_URL: str = Field(
        '',
        description=(
            'Base URL of the Loki instance log lines are shipped to (for '
            'example "http://loki.example.com:3100"). When empty, log '
            'shipping is dormant and the library\'s per-module syslog '
            'handlers remain in place (logs go to /dev/log locally).'
        )
    )
    LOKI_TENANT: str = Field(
        '',
        description=(
            'Loki tenant id sent as the X-Scope-OrgID header. Only sent '
            'when non-empty (single-tenant Loki deployments leave this '
            'blank).'
        )
    )
    # A SecretStr, so "treat as a secret" is enforced by the type rather
    # than left as an instruction to the next reader. Unwrapped once,
    # where the push request's headers are assembled.
    LOKI_AUTH_HEADER: SecretStr = Field(
        SecretStr(''),
        description=(
            'Opaque value sent verbatim as the Authorization header on '
            'every Loki push (for example "Bearer <token>" or a Basic '
            'credential). Only sent when non-empty. Treat as a secret: '
            'this value is never logged.'
        )
    )
    LOKI_MAX_LINE_AGE: int = Field(
        518400,
        description=(
            'Maximum age in seconds of a spooled log line the drainer will '
            'still attempt to ship. Older rows are discarded at drain time '
            '(counted by logship_expired_lines_total) because Loki rejects '
            'samples older than its reject_old_samples_max_age (one week by '
            'default) and a permanently-rejected row at the head of the '
            'FIFO spool would otherwise block everything behind it. Keep '
            'this below the Loki server\'s configured maximum age; the '
            'default is six days.'
        )
    )
    LOG_EVENTS_TO_LOKI: bool = Field(
        True,
        description=(
            'When True, the "Added event" diagnostic log line is emitted '
            'so events also flow to the log stream. The authoritative '
            'event record is always written to MariaDB regardless of this '
            'setting.'
        )
    )
    USAGE_EVENT_FREQUENCY: int = Field(
        60,
        description='How frequently to collect usage events.'
    )

    MAX_AUDIT_EVENT_AGE: int = Field(
        3600 * 24 * 90,
        description='How long to retain audit events.'
    )
    MAX_MUTATE_EVENT_AGE: int = Field(
        3600 * 24 * 90,
        description='How long to retain mutate events.'
    )
    MAX_STATUS_EVENT_AGE: int = Field(
        3600 * 24 * 7,
        description='How long to retain status events.'
    )
    MAX_USAGE_EVENT_AGE: int = Field(
        3600 * 24 * 30,
        description='How long to retain usage events.'
    )
    MAX_RESOURCES_EVENT_AGE: int = Field(
        3600 * 24 * 7,
        description='How long to retain resources events.'
    )
    MAX_PRUNE_EVENT_AGE: int = Field(
        3600 * 24 * 30,
        description='How long to retain prune events.'
    )
    MAX_HEALTH_EVENT_AGE: int = Field(
        3600 * 24 * 90,
        description=(
            'How long to retain node resource-health events. This must exceed '
            'the longest time a node is expected to sit in the error state: '
            'the diagnosis the cluster cascade reads back lives in this event, '
            'so pruning it while the node is still errored would strand the '
            'cascade after a cluster-daemon restart.')
    )
    MAX_HISTORIC_EVENT_AGE: int = Field(
        3600 * 24 * 90,
        description='How long to retain historic events.'
    )

    MAX_API_REQUEST_EVENT_AGE: int = Field(
        3600 * 24, description=(
            'How long to retain events for the api-request object type. These '
            'events are very verbose, so are special cased for cleanup.'
        )
    )

    # Blob options
    BLOB_REPLICATION_FACTOR: int = Field(
        2,
        description='How many copies of each blob we like to have.'
    )
    CHECKSUM_VERIFICATION_FREQUENCY: int = Field(
        24 * 3600,
        description='How often we verify blob checksums, in seconds.'
    )
    BLOB_TRANSCODE_MAXIMUM_IDLE_TIME: int = Field(
        24 * 3600,
        description=(
            'How long we keep a unused cached transcode of a blob before '
            'reaping.'
        )
    )
    BLOB_EXTRACT_BYTES_MULTIPLE: int = Field(
        2,
        ge=0,
        description=(
            'The byte budget for extracting members out of one blob, as a '
            'multiple of that blob\'s own size, per namespace. 0 disables '
            'it, as 0 disables AUTH_RATE_LIMIT_PER_MINUTE. A namespace may '
            'hold extracted members summing to at most this multiple of the '
            'size of the blob they came out of, counting each member once '
            'however many names it has. It is a multiple rather than a size '
            'because the legitimate demand scales with the thing being '
            'extracted and nothing else does: a faithful extraction of an '
            'archive\'s members sums to slightly less than the archive, so '
            'the default of 2 admits that with headroom for a member whose '
            'first extraction failed and was reaped. The budget is spent '
            'permanently while the container lives, because entries are '
            'append-only, so raise this rather than expecting a namespace '
            'to free its own room and retry.'
        )
    )
    BLOB_EXTRACT_MAX_ENTRIES: int = Field(
        500,
        ge=0,
        description=(
            'How many named members one namespace may have in one blob. 0 '
            'disables it. This bounds rows where the byte budget bounds '
            'stored bytes, and the two are not the same bound: a member '
            'named a million times costs one copy and a million rows. 500 '
            'is chosen as the largest round number a single page of a '
            'listing always shows, whatever the names cost, so an operator '
            'can always see the whole of what a namespace has.'
        )
    )

    # Other options
    ZONE: str = Field(
        'shakenfist',
        description=(
            'What nova called an availability zone. Note that this '
            'value is also used as the issuer name for JWT authentication '
            'tokens and should be unique to each Shaken Fist cluster. '
            'This value is also used as the DNS domain for DNS within '
            'virtual networks.'
        )
    )
    KERBSIDE_URL: str = Field(
        '',
        description=(
            "The kerbside deployment's public base URL, for example "
            'https://kerbside.example.com. An empty value disables the VDI '
            'console proxy integration. This value is also the token '
            'audience.'
        )
    )
    # gt=0 because a token which has already expired when it is minted
    # cannot open a console, and nothing about the symptom points here.
    KERBSIDE_TOKEN_DURATION: int = Field(
        300,
        gt=0,
        description=(
            'Lifetime in seconds of a minted Kerbside VDI console token.'
        )
    )

    #################
    # Node Specific #
    #################

    NODE_IS_HYPERVISOR: bool = Field(
        False,
        description=(
            'True if this node is a hypervisor. This controls if VMs are '
            'started on this node or not.'
        )
    )
    NODE_IS_NETWORK_NODE: bool = Field(
        False,
        description='True if this node is the network node.'
    )
    NODE_IS_DATABASE_NODE: bool = Field(
        False,
        description=(
            'True if this node is part of the database tier, that is it '
            'runs sf-database and has direct access to MariaDB.'
        )
    )

    DISK_BUS: str = Field(
        'virtio',
        description=(
            'The default bus to use for disk devices. One of virtio, '
            'sata, scsi, usb or nvme. ide was supported before v0.7 '
            'and is now rejected.'
        )
    )
    NODE_NAME: str = Field(
        default_factory=get_node_name, description='FQDN of this node.'
    )
    NODE_UUID: Optional[str] = Field(
        None,
        description=(
            'UUID of this node. Auto-assigned on first run and '
            'persisted to {STORAGE_PATH}/node_uuid. Can also be '
            'set via SHAKENFIST_NODE_UUID environment variable.'
        )
    )
    NODE_EGRESS_IP: str = Field(
        '',
        description='Egress IP of this node.'
    )
    NODE_EGRESS_NIC: str = Field(
        'eth0',
        description='NIC for outbound traffic.'
    )
    NODE_MESH_IP: str = Field(
        '',
        description='Mesh network IP of this node.'
    )
    NODE_MESH_NIC: str = Field(
        'eth0',
        description='NIC for virtual network mesh traffic.'
    )
    STORAGE_PATH: str = Field(
        '/srv/shakenfist',
        description='Where on disk instances are stored.'
    )

    NODE_HEALTH_CHECK_INTERVAL: int = Field(
        60,
        description=(
            'How often, in seconds, sf-resources evaluates the health of the '
            'storage paths this node depends on. Bounds detection latency for '
            'a fully-dead path (the cheap statvfs check runs every '
            'evaluation).'
        )
    )
    NODE_HEALTH_WRITE_INTERVAL: int = Field(
        300,
        description=(
            'How often, in seconds, the node health check writes an '
            'authoritative heartbeat (write plus fsync) to each monitored '
            'path. This catches write-only failures a read cannot, and leaves '
            'a forensic last-seen-live timestamp.'
        )
    )
    NODE_HEALTH_PROBE_TIMEOUT: int = Field(
        30,
        description=(
            'Deadline, in seconds, for a single node health probe. A probe '
            'that does not return in time is treated as unhealthy -- this is '
            'how a hung hard-NFS mount (which blocks rather than erroring) is '
            'detected.'
        )
    )

    LIBVIRT_USER: str = Field(
        'libvirt-qemu',
        description='Name of the libvirt user.'
    )
    LIBVIRT_GROUP: str = Field(
        'libvirt-qemu',
        description='Name of the libvirt group.'
    )
    LIBVIRT_LOG_PATH: str = Field(
        '/var/log/libvirt/qemu',
        description='Path to libvirt logs.'
    )

    # Logging. One entry per daemon; daemon.apply_log_level() applies
    # the value to the whole shakenfist logger namespace at daemon
    # startup, so a single daemon can be turned up to debug without
    # drowning the cluster's syslog and Loki streams in every
    # daemon's debug records.
    LOGLEVEL_API: str = 'info'
    LOGLEVEL_CLEANER: str = 'info'
    LOGLEVEL_CLUSTER: str = 'info'
    LOGLEVEL_DATABASE: str = 'info'
    LOGLEVEL_MAIN: str = 'info'
    LOGLEVEL_NET: str = 'info'
    LOGLEVEL_NODELOCK: str = 'info'
    LOGLEVEL_PRIVEXEC: str = 'info'
    LOGLEVEL_QUEUES: str = 'info'
    LOGLEVEL_RESOURCES: str = 'info'
    LOGLEVEL_SIDECHANNEL: str = 'info'
    LOGLEVEL_TRANSFERS: str = 'info'

    # MariaDB
    MARIADB_HOST: str = Field(
        '',
        description='Hostname or IP of the MariaDB server.'
    )
    MARIADB_PORT: int = Field(
        3306,
        description='Port for the MariaDB server.'
    )
    MARIADB_USER: str = Field(
        'shakenfist',
        description='Username for MariaDB connections.'
    )
    # SecretStr for the same reason as AUTH_SECRET_SEED. Unwrapped once,
    # where the SQLAlchemy connection URL is built in mariadb.py.
    MARIADB_PASSWORD: SecretStr = Field(
        SecretStr(''),
        description='Password for MariaDB connections.'
    )
    MARIADB_DATABASE: str = Field(
        'shakenfist',
        description='Database name for Shaken Fist data.'
    )

    class Config:
        env_prefix = 'SHAKENFIST_'


load_cluster_config()
config = SFConfig()


def config_value_rejection(key: str, value: Any) -> Optional[str]:
    """Why SFConfig would refuse this value for this item, or None.

    A cluster_config row is not just stored, it is read back by this
    module at every process start: load_cluster_config() exports it
    into os.environ and ``config = SFConfig()`` above builds the
    settings object from it. A value which violates a field's declared
    constraint is therefore not a bad row an operator can go and fix,
    it is a row which makes importing shakenfist.config raise -- in
    every daemon, and in sf-ctl itself, including the ``sf-ctl
    unset-config`` which would take the row back out again. The only
    remaining remedy is a DELETE against MariaDB by hand (#5183), so
    the write has to be refused before it happens and sf-ctl
    set-config asks here first.

    The candidate is validated as the string load_cluster_config()
    will export, not as the Python object set-config coerced it to,
    because the string is what SFConfig will actually see. Those differ
    in both directions: pydantic will not coerce an int into a ``str``
    field, so validating the object would refuse ``NODE_NAME 12345``,
    which the environment path accepts quite happily.

    None for a name SFConfig does not declare. The table is also a
    general cluster-wide key/value store (see
    _exportable_cluster_config_key() above), and set-config is how a
    row is seeded before the code which reads it ships; neither kind of
    row has a declared constraint to check.

    Only pydantic's ``msg`` is returned, never its ``input``: the
    caller prints this, and the value may be a credential.
    """
    field_name = canonical_config_key_name(key)
    if field_name not in SFConfig.model_fields:
        return None

    # model_construct() skips validation, so this instance is cheap and
    # cannot fail over some unrelated field's value; validate_assignment
    # then runs exactly the named field's validators and constraints.
    scratch = SFConfig.model_construct()
    try:
        SFConfig.__pydantic_validator__.validate_assignment(
            scratch, field_name, str(value))
    except ValidationError as e:
        return '; '.join(error['msg'] for error in e.errors())
    return None


def config_field_is_numeric(key: str) -> bool:
    """Whether SFConfig declares this item as a bool, int or float.

    False for a name SFConfig does not declare: an undeclared row's type
    is whatever was stored, which says nothing about what it holds.
    """
    field = SFConfig.model_fields.get(canonical_config_key_name(key))
    return field is not None and field.annotation in (bool, int, float)


def config_value_is_secret(key: str, value: Any) -> bool:
    """Whether a configuration item's value must be masked when displayed.

    True when the name matches SECRET_CONFIG_KEY_RE and SFConfig does
    not declare the field as a bool, int or float. The name pattern
    over-matches by design, but the numeric fields are exempted:
    API_TOKEN_DURATION, FEDERATION_MAX_TOKEN_BYTES and
    KERBSIDE_TOKEN_DURATION all match the name pattern, none of them can
    be a credential, and all three are tunables an operator reads this
    output to confirm.

    The exemption is by the field's declared type, not the value's
    runtime type. sf-ctl set-config coerces an all-digit value to int
    before storing it, so a credential which happens to be all digits
    (an AUTH_SECRET_SEED, say) arrives here as a number; it is still a
    credential, and the deploy logs show-config's output. The declared
    type is the only thing which says a field cannot hold one, and the
    ``value`` argument is kept so that callers which have it to hand
    need not change.
    """
    del value
    if not SECRET_CONFIG_KEY_RE.search(canonical_config_key_name(key)):
        return False
    return not config_field_is_numeric(key)


def redacted_config_items() -> Iterator[tuple[str, Any]]:
    """The configuration as (key, value) pairs, with secrets masked.

    Both callers dump every configuration item. The sf-queues startup
    banner writes them at INFO, and INFO and above is shipped off the
    node to Loki (see shakenfist/logship.py), so a secret which reaches
    that loop leaves the cluster and lands in log aggregation.
    AUTH_SECRET_SEED and MARIADB_PASSWORD did exactly that until this
    was added. _config_failure() below prints them to the operator's
    terminal, and to the journal when a daemon is what failed.

    The test is on the key name rather than the value's type because
    this iterates *every* configuration item, including options which
    do not exist yet. The secret-carrying fields are separately typed
    SecretStr, which covers every other path one might be stringified
    on; the two mechanisms are complementary rather than redundant, and
    removing either re-opens a hole the other does not close.

    The decision is made by config_value_is_secret(), which is shared
    with sf-ctl show-config.

    Field order is deliberately left as the model reports it, because
    operators grep this output.
    """
    for key, value in config.model_dump().items():
        if config_value_is_secret(key, value):
            yield key, '<redacted>'
        else:
            yield key, value


def _config_failure(failures: list[str]) -> NoReturn:
    print('Configuration failed validation!')
    print()
    print('Configuration as read:')
    for key, value in redacted_config_items():
        print(f'    {key} = {value}')
    print()
    print('Errors:')
    for failure in failures:
        print('    * %s' % failure)
    sys.exit(1)


def verify_config(skip_auth_seed: bool = False) -> None:
    failures: list[str] = []

    if not skip_auth_seed:
        # get_secret_value() is required, not stylistic. AUTH_SECRET_SEED
        # is a SecretStr, and SecretStr('x') == 'x' is False, so
        # comparing the field directly against the sentinel would be
        # false for every possible configuration -- including an
        # unconfigured one -- and this refusal would never fire again.
        # The failure mode is a cluster signing every token in its zone
        # with the value shipped in this file.
        if (config.AUTH_SECRET_SEED.get_secret_value()
                == UNCONFIGURED_AUTH_SECRET_SEED):
            failures.append('You must configure AUTH_SECRET_SEED!')

    if failures:
        _config_failure(failures)
