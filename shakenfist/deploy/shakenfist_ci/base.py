import base64
import copy
import datetime
import json
import logging
import os
import random
import re
import shlex
import string
import sys
import time
from xml.etree import ElementTree

import testtools
from testtools import content
from prettytable import PrettyTable
from shakenfist_client import apiclient

from shakenfist_ci import accounting
from shakenfist_ci import process
from shakenfist_ci import retries


logging.basicConfig(level=logging.INFO, format='%(message)s')
LOG = logging.getLogger()
TRACE_PATH = '/srv/ci/traces'

# One JSON object per capacity wait, appended as a line by
# _append_capacity_wait_trace() below (D14). smoke-cluster.yml:212 in
# shakenfist/actions creates TRACE_PATH on the primary and chowns it to the
# base image user before the suite runs, and :550 scp's the whole directory
# into the artifact bundle, so this file reaches the bundle with no change
# needed there. A module-level constant so the path is greppable and
# overridable (a test points it at a tempdir rather than the real path).
# BaseTestCase.setUp() touches the file into existence, so an empty file
# means "the suite ran and no create was refused" -- see
# ensure_capacity_wait_trace() below.
CAPACITY_WAIT_TRACE_FILE = os.path.join(TRACE_PATH, 'instance-waits.jsonl')


CLUSTER_CI_IMAGE = 'sf://upload/system/debian'


# How long create_instance() waits out a capacity refusal before failing
# the test with it: the capacity a create needs is usually being held by
# a sibling test which is already deleting it, and deletion returns
# capacity asynchronously. This is the single definition --
# cluster_ci_tests/test_namespace_claims.py retries a refused claim
# request for the same span and for the same reason, and imports it from
# here rather than keeping a second copy of the number.
# Comfortably longer than any sibling test holds its instances, far
# shorter than the job timeout.
#
# This does not make refusals rarer. It makes them survivable, and each
# wait is recorded so that a run which spent its time waiting says so.
#
# cluster_ci_tests/test_nodes.py's STRUCTURAL_MINIMUM_WAIT is the same
# number for a different reason -- how long a topology reading smaller
# than it is gets to settle -- and is deliberately not derived from this
# one. Neither constrains the other, but a change to either is worth a
# look at the other.
CLUSTER_HEADROOM_WAIT = 420

# How long _test_ping() rides out the ping endpoint's 503 before failing
# with it in hand. Why the endpoint answers one at all is under "The ping
# endpoint's missing namespace" in docs/developer_guide/network_dispatcher.md.
# Short, because the only thing being waited on is one node's own queue,
# and a wait this does not clear is a network which is not coming up.
NETWORK_PLUMBING_WAIT = 60

# How often to re-read /admin/resources while waiting. The poll is
# activity-coupled: it runs only while a create is being retried, so it
# adds nothing to an idle cluster and adds load in proportion to how
# full the cluster already is.
CAPACITY_POLL_INTERVAL = 10

# A ceiling on how many creates one wrapped call may issue. The pacing
# floor create_instance() passes to wait_for_capacity() already bounds
# the loop at about one attempt per poll interval, so this should never
# be what stops it -- but the bound is derived from two other constants
# and a predicate's behaviour, and a create which is refused for a
# reason the predicate cannot see is exactly the case where derived
# reasoning is least trustworthy. Each attempt leaves an error-deleted
# instance behind, so the failure mode this closes is expensive.
MAX_CREATE_ATTEMPTS = CLUSTER_HEADROOM_WAIT // CAPACITY_POLL_INTERVAL + 2

# external_api/instance.py rejects an instance name longer than 63
# characters, or one which is not a valid hostname, with a 400. A retry
# appends '-' and an 8 character uniquifier, so a base name is trimmed
# to leave room for that: otherwise a caller near the limit sees its
# capacity retry come back as a RequestMalformedException which escapes
# this wrapper and reads as an unrelated failure. No current caller is
# close, but TestDistroBoots builds its name from a base image name, so
# the length is not entirely under the suite's control.
MAX_INSTANCE_NAME_LENGTH = 63
RETRY_SUFFIX_LENGTH = 9


# await_agent_command() and await_agent_fetch() can raise three unrelated
# exceptions, sharing no base class beyond Exception, so this tuple has to
# enumerate them:
#
# - AgentOperationFailed -- the operation reached a terminal failure state.
#   Raised from _await_agentop() in the client.
# - AgentAwaitTimeout -- the operation never completed within the caller's
#   own budget.
# - AgentCommandError -- the operation completed but the result is unusable:
#   no results, unexpected stderr, or no stdout/content blob.
#
# This tuple exists for catching, not asserting. Its two consumers, the
# cloud-init retry loop and its debug-gathering loop in
# _await_instance_ready() below, both mean "this attempt gave us no usable
# answer, retry" -- so it is deliberately not narrowed to AgentOperationFailed
# alone, even though client-python#380 has now merged and the getattr() shim
# that used to accommodate an older client (which lacked AgentOperationFailed
# entirely) is gone. Narrowing it would let a health check whose command
# writes to stderr escape the retry on its first attempt. Assertion sites
# want the opposite and use AgentOperationFailed directly.
AGENT_OPERATION_FAILURES = (
    apiclient.AgentCommandError,
    apiclient.AgentOperationFailed,
    apiclient.AgentAwaitTimeout)


# Some functional assertions need to observe real host state (network
# namespaces, links, iptables, libvirt) on a *specific* cluster node, which is
# not necessarily the node running the suite. The node-exec helpers on
# BaseTestCase reach those nodes over the management mesh as this user with
# this key. See "Why assertions run on a named node, over the mesh" in
# docs/developer_guide/ci.md.
SF_CI_SSH_USER = os.environ.get('SF_CI_SSH_USER', 'debian')
SF_CI_SSH_KEY = os.environ.get(
    'SF_CI_SSH_KEY', os.path.expanduser('~/.ssh/id_rsa'))

# How long a node-exec command may run before it is killed. These are
# introspection commands -- ip, iptables, virsh -- so any of them taking
# minutes means the node is wedged, which is a thing a test may well have
# just done to it. ssh's ConnectTimeout bounds the TCP connect only: a
# session which connects and then stops responding, because the node's
# storage has hung, would otherwise stall the job until the CI runner's
# own timeout killed it with no indication of which test was to blame.
SF_CI_NODE_EXEC_TIMEOUT = int(
    os.environ.get('SF_CI_NODE_EXEC_TIMEOUT', '300'))


def kerbside_expected():
    """Return True if this CI run's cluster is deployed with Kerbside.

    A deploy profile which installs Kerbside exports
    SF_CI_EXPECT_VDI_CONSOLE_PROXY=1 into the test run. Tests which would
    otherwise skip when the vdi-console-proxy capability is not advertised
    must fail instead when this is true: a cluster which was told to run
    Kerbside and does not is a deploy failure, not a legitimate feature-off
    cluster.
    """
    return os.environ.get('SF_CI_EXPECT_VDI_CONSOLE_PROXY') == '1'


# The delete endpoint refuses a namespace which still owns a live
# instance or network with one of "you cannot delete a namespace with
# instances" or "...with networks". Both are 400s, and so is every other
# way a request can be malformed, so the prefix is what distinguishes a
# refusal which will clear from one which will not.
NAMESPACE_NOT_EMPTY = 'you cannot delete a namespace with'


class TimeoutException(Exception):
    pass


class StartException(Exception):
    pass


class WrongEventException(Exception):
    pass


class RetryException(Exception):
    pass


def _refusal_body(e):
    """The JSON object a 507 carries, or None.

    Read from e.text, which every client release sets. A proxy's HTML 507, a
    truncated body, or JSON which is not an object is not a body the server
    wrote, and reads as None.
    """
    try:
        body = json.loads(getattr(e, 'text', None))
    except (TypeError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    return body


def _transient_refusal(e):
    """Did the server say this 507 is worth waiting out?

    Only a body whose transient field is exactly true. The server sets it
    only for a scheduler stage a wait can clear, so this leaves out the
    permanent stages (a request for more vCPUs than any node has), the
    unmarked 507s an exhausted address pool returns, and a 507 from an older
    server which predates the marker. The exception class alone is not
    enough, as every one of those is an InsufficientResourcesException too
    (shakenfist/shakenfist#4474). This mirrors the rule in the sf_instance
    Ansible module, deliberately duplicated because the suite does not import
    from the collection.
    """
    body = _refusal_body(e)
    return body is not None and body.get('transient') is True


def namespace_names(namespaces):
    """The name of each namespace in a get_namespaces() result.

    get_namespaces() returns a list of external_view() dicts, not a list
    of names, so asking whether a name is ``in`` its result is always
    false. That mistake had been made independently in four places, one
    of which meant no namespaced functional test deleted its namespace
    between 2020 and 2026. Everything asking the question goes through
    here now, so there is one place to be wrong.
    """
    return [ns['name'] for ns in namespaces]


def load_userdata(suite, name):
    test_dir = os.path.dirname(os.path.abspath(__file__))
    with open(f'{test_dir}/{suite}/files/{name}_userdata') as f:
        return base64.b64encode(f.read().encode('utf-8')).decode('utf-8')


def ensure_capacity_wait_trace():
    """Create CAPACITY_WAIT_TRACE_FILE, empty, if it does not exist yet.

    _append_capacity_wait_trace() opens the file 'a', so before this
    existed a run in which no create was ever refused left no file at
    all -- the same on-disk signature as a component ref predating the
    wrapper and as a run whose every write failed.
    tools/ci_headroom_report.py --waits is right to read an absent file
    as unknown rather than as zero, so 92% of the first window measured
    to decide whether the server should queue creates that do not fit
    was unknown (issue 4337). Touching the file at start-up gives "no waits" its own
    signature: an empty file is a real zero, and absence keeps only the
    other two meanings. The report tool already keeps 'empty' apart from
    'absent', so nothing downstream changes.

    Called from BaseTestCase.setUp(), so any run which executes at least
    one test writes it. Opened 'a', which creates without ever
    truncating, so concurrent stestr workers and later tests can never
    lose a line a sibling already wrote. Every failure is swallowed: an
    instrument may never fail the thing it measures, exactly as the
    append path swallows its own failures.
    """
    try:
        os.makedirs(os.path.dirname(CAPACITY_WAIT_TRACE_FILE), exist_ok=True)
        with open(CAPACITY_WAIT_TRACE_FILE, 'a'):
            pass
    except Exception as e:
        LOG.info('Failed to create the capacity wait trace: %s' % e)


class BaseTestCase(testtools.TestCase):
    def setUp(self):
        super().setUp()

        ensure_capacity_wait_trace()
        self.system_client = apiclient.Client(async_strategy=apiclient.ASYNC_PAUSE)
        self._emit_tracing_event({
            'msg': 'Test starts'
        })

    def tearDown(self):
        super().tearDown()
        self._emit_tracing_event({
            'msg': 'Test ends'
        })

    def _make_namespace(self, name, key):
        # This deliberately does not delete an existing namespace of the
        # same name first, though it used to appear to. Namespace
        # deletion is a soft delete and the create endpoint refuses any
        # name whose row still exists whatever its state, so
        # delete-then-create would answer 403 "namespace exists" -- which
        # reads as though the delete had failed. Removing the call changes
        # nothing in practice: it could never fire, because the name it
        # was given was always compared against dicts. Every caller
        # uniquifies, so a collision here is something the author of the
        # test needs to be shown rather than have tidied away.
        self.system_client.create_namespace(name)
        self.system_client.add_namespace_key(name, 'test', key)
        return apiclient.Client(
            base_url=self.system_client.base_url,
            namespace=name, key=key,
            async_strategy=apiclient.ASYNC_PAUSE)

    def _remove_namespace(self, name, timeout=120):
        if name not in namespace_names(self.system_client.get_namespaces()):
            return

        # The API refuses to delete a namespace which still owns a live
        # instance or network, and our callers delete those through a
        # non-blocking client -- so a namespace whose objects have
        # stopped being listed can still be a few seconds short of
        # deletable. Retry rather than either failing the test on a
        # timing artefact or ignoring a refusal that will not clear.
        #
        # Only those two refusals, though. This runs at the end of a
        # teardown which has already spent up to ten minutes waiting for
        # instances and networks, so retrying a 400 which will never
        # clear -- a malformed request, a client and server which
        # disagree -- would add two silent minutes to it and then report
        # the same error anyway.
        start_time = time.time()
        reported = False
        while True:
            try:
                self.system_client.delete_namespace(name)
                return
            except apiclient.ResourceNotFoundException:
                # Gone between the listing and the delete, which is the
                # outcome we wanted.
                return
            except apiclient.RequestMalformedException as e:
                if NAMESPACE_NOT_EMPTY not in str(e.text):
                    raise
                if time.time() - start_time > timeout:
                    raise
                if not reported:
                    # Say why on the first retry rather than only at the
                    # timeout, so a teardown which is going to be slow
                    # says so while it is happening.
                    LOG.info('Namespace %s is not yet deletable, retrying '
                             'for up to %ds: %s' % (name, timeout, e.text))
                    reported = True
                time.sleep(5)

    def _uniquifier(self):
        return ''.join(random.choice(string.ascii_lowercase) for i in range(8))

    def _now(self):
        """The wall clock, as a seam a unit test can script.

        create_instance()'s deadline arithmetic reads this rather than
        calling time.time() directly, so a test can move the clock past
        the deadline without patching the process-wide one. Patching it
        is not an option here, and the reason is worth writing down
        because it cost a red CI run: this method logs between two of
        its own clock reads, and on Python 3.11 logging.LogRecord reads
        time.time() once per record, so a scripted sequence sized for
        the reads below is silently consumed by that log line and the
        next read raises StopIteration. Python 3.13 reads time.time_ns()
        instead and does not consume it, so the same test passes on a
        3.13 workstation and fails on CI's 3.11 -- which looks like
        flakiness and reads like a bug in this method.
        """
        return time.time()

    def _sleep(self, seconds):
        """The sleep create_instance()'s wait uses, as a seam.

        Beside _now(), and there for the same reason: a unit test which
        drives the whole wrapper loop against the real
        retries.wait_for_capacity() -- rather than against a canned wait
        record -- would otherwise take the deadline in wall clock time to
        assert anything at all.
        """
        time.sleep(seconds)

    def create_instance(self, name, cpus, memory, network, disk, sshkey,
                        userdata, *, client=None, force_placement=None,
                        **kwargs):
        """Create an instance, waiting out a transient capacity refusal.

        Every create in this suite goes through here. A 507 in CI is
        usually a statement about a moment rather than about the
        cluster: the instance the refusing node is holding is very
        often already being deleted by a sibling test, and deletion
        returns its capacity asynchronously. Failing the test on that
        makes a run's pass/fail a coin flip on sibling timing.

        So a 507 is waited out for up to CLUSTER_HEADROOM_WAIT, and
        only a 507 -- see retries.wait_for_capacity() for what "there
        is room now" is read against. Even a 507 is waited out only
        when its body parses to a JSON object whose ``transient``
        field is exactly true, which is the server's statement that
        the scheduler stage which refused can clear. A 507 with no such
        marker (a request larger than any node, an exhausted address
        pool, or a server which predates the marker) is re-raised at
        once, because no wait will change the answer and the exception
        class alone cannot tell those apart (shakenfist/shakenfist#4474).
        In particular the 409 from an
        unsatisfiable affinity constraint is not caught here. Server
        side that refusal is raised by a *subclass* of the low resource
        exception and is kept distinct only by the ordering of two
        except clauses (external_api/instance.py); an affinity
        constraint does not become satisfiable by waiting, and
        catching the family rather than the exact capacity exception
        would turn a clear failure into a seven minute one.

        Arguments are the client's, plus two:

        * client -- which client to create as. Defaults to
          self.test_client, which is what almost every caller wants; a
          test creating in another namespace passes its own.
        * force_placement is named explicitly rather than left in
          kwargs because it is also the node the wait watches.

        Everything else is forwarded to the client untouched, so this
        wrapper does not have to track the client's defaults.
        """
        # self.test_client is set up by BaseNamespacedTestCase. A caller
        # on a class without one has to say which client it means, and
        # the AttributeError says so.
        client = client or self.test_client
        deadline = self._now() + CLUSTER_HEADROOM_WAIT
        disk_gb = retries.requested_disk_gb(disk)
        # Resolved lazily and then remembered: once per create that is
        # actually refused, never for one that is not. Almost every
        # create in a run succeeds first time, and making each of them
        # pay a GET /nodes to answer a question no one asked would put
        # a node listing behind every instance the suite builds. The
        # mapping cannot change usefully within one create, so once is
        # also enough for a create which is refused repeatedly.
        roster_key = None
        roster_key_resolved = None

        attempts = 0
        waits = []
        while True:
            attempts += 1
            if attempts == 1:
                attempt_name = name
            else:
                # The refused instance was created and then
                # enqueue_delete_due_error'd. That delete takes it to
                # the error state, not to deleted, and error is an
                # active state, so the record keeps the caller's name
                # until someone deletes it explicitly -- nothing here
                # does, and a second record under the same name would
                # make lookups by name ambiguous. Retry under a fresh
                # name instead; the caller only ever learns of it from
                # a failure message or a wait record, both of which
                # state it.
                attempt_name = '%s-%s' % (
                    name[:MAX_INSTANCE_NAME_LENGTH - RETRY_SUFFIX_LENGTH],
                    self._uniquifier())

            try:
                # raw-create: this is the wrapper itself, and is the one
                # place in the suite which has to issue the create.
                return client.create_instance(
                    attempt_name, cpus, memory, network, disk, sshkey,
                    userdata, force_placement=force_placement, **kwargs)

            except apiclient.InsufficientResourcesException as e:
                if not _transient_refusal(e):
                    raise
                refusal = e

            if self._now() > deadline:
                self._fail_capacity_wait(
                    name, cpus, force_placement, refusal, waits, attempts)

            if attempts >= MAX_CREATE_ATTEMPTS:
                self._fail_capacity_wait(
                    name, cpus, force_placement, refusal, waits, attempts,
                    reason='The attempt ceiling (%d) was reached before the '
                           'deadline was, which means the wait kept reporting '
                           'capacity the create was then refused for anyway. '
                           'The refusal is for something the predicate cannot '
                           'see -- see retries.wait_for_capacity().'
                           % MAX_CREATE_ATTEMPTS)

            # The first wait may hand control straight back: capacity
            # returned between the refusal and the poll is the common
            # case, and sleeping on it would add an interval to every
            # refusal in the run. Every wait after that is paced, because
            # a second refusal after a satisfied wait means the predicate
            # cannot see what is being refused, and an unpaced loop there
            # spins until the deadline leaving an error-deleted instance
            # behind on every turn.
            if roster_key_resolved is None:
                roster_key, roster_key_resolved = self._placement_roster_key(
                    force_placement)

            wait = retries.wait_for_capacity(
                self.system_client.get_cluster_resources, cpus, memory,
                disk_gb, roster_key, deadline,
                clock=self._now, sleep=self._sleep,
                interval=CAPACITY_POLL_INTERVAL,
                minimum_sleep=0 if attempts == 1 else CAPACITY_POLL_INTERVAL,
                blind=not roster_key_resolved)
            wait['instance_name'] = name
            wait['attempt'] = attempts
            # Both, because they are different facts and a reader of the
            # trace needs each: what the test asked for, and which roster
            # entry the wait actually watched.
            wait['pinned_to'] = force_placement
            wait['roster_key'] = roster_key
            waits.append(wait)
            self._record_capacity_wait(wait)

            if not wait['satisfied'] and self._now() > deadline:
                self._fail_capacity_wait(
                    name, cpus, force_placement, refusal, waits, attempts)

    def _record_capacity_wait(self, wait):
        """Say that a create waited, and for how long.

        An instrument may never fail the thing it measures, so nothing
        here is allowed to raise into the test. This is also the seam
        the CI bundle's JSONL record hooks into -- see
        _append_capacity_wait_trace() below.
        """
        self._append_capacity_wait_trace(wait)

        try:
            self._capacity_waits = getattr(self, '_capacity_waits', 0) + 1
            self.addDetail(
                'capacity-wait-%d' % self._capacity_waits,
                content.text_content(
                    json.dumps(wait, indent=4, sort_keys=True, default=str)))
            LOG.info(
                'Creating %s waited %.1fs for %s capacity on %s (%s, '
                'headroom %s -> %s)'
                % (wait.get('instance_name'), wait.get('seconds_waited', 0),
                   wait.get('binding_dimension') or 'no dimension of',
                   wait.get('node') or 'any node', wait.get('mode'),
                   wait.get('headroom_at_start'), wait.get('headroom_at_end')))
        except Exception as e:
            LOG.info('Failed to record a capacity wait: %s' % e)

    def _append_capacity_wait_trace(self, wait):
        """Append one line describing this wait to CAPACITY_WAIT_TRACE_FILE.

        One line per wait, not per run: concurrent stestr workers
        never have to agree on anything, because the file is opened 'a' and
        each write is one line, and a worker which crashes mid-wait loses
        at most its own in-flight line.

        Most of the record is read straight off ``wait``, the dict
        wait_for_capacity() returns -- 'node', the three request
        dimensions, 'binding_dimension', 'mode', 'seconds_waited',
        'headroom_at_start' and 'headroom_at_end' -- plus 'instance_name'
        and 'attempt' which create_instance() adds before calling here.
        The one field with no source in that dict is the test id, which
        only BaseTestCase knows, via self.id().

        'attempt' is written out as 'attempt_number' rather than
        'attempts', because it is a 1-indexed position and not a count: a
        create refused three times writes three lines carrying 1, 2 and 3,
        and a reader who summed a field called 'attempts' would get six.
        The headroom fields are dicts keyed by dimension, for the same
        reason wait_for_capacity() models three of them.

        Every failure here is swallowed. An instrument may never fail the
        thing it measures, for the same reason ci_headroom_collect.sh's
        header gives for never failing a job, and the caller above
        already guarantees this property -- this must not weaken it.
        """
        try:
            record = {
                'test_id': self.id(),
                'instance_name': wait.get('instance_name'),
                # What the test asked for, which is what a person reading
                # the bundle recognises. The roster is keyed by uuid, so
                # the entry actually watched is recorded beside it rather
                # than in place of it -- see _placement_roster_key().
                'node': wait.get('pinned_to'),
                'roster_key': wait.get('roster_key'),
                'cpus': wait.get('cpus'),
                'memory_mb': wait.get('memory_mb'),
                'disk_gb': wait.get('disk_gb'),
                'binding_dimension': wait.get('binding_dimension'),
                'seconds_waited': wait.get('seconds_waited'),
                'mode': wait.get('mode'),
                'attempt_number': wait.get('attempt'),
                'headroom_at_first_refusal': wait.get('headroom_at_start'),
                'headroom_at_admission': wait.get('headroom_at_end'),
            }
            with open(CAPACITY_WAIT_TRACE_FILE, 'a') as f:
                f.write(json.dumps(record, sort_keys=True, default=str))
                f.write('\n')
        except Exception as e:
            LOG.info('Failed to append a capacity wait trace: %s' % e)

    def _fail_capacity_wait(self, name, cpus, node, refusal, waits, attempts,
                            reason=None):
        roster = None
        errors = []
        bindings = []
        for wait in waits:
            if wait.get('per_node') is not None:
                roster = wait['per_node']
            errors.extend(wait.get('poll_errors', []))
            if wait.get('binding_dimension'):
                bindings.append(wait['binding_dimension'])

        waited = sum(wait.get('seconds_waited', 0) for wait in waits)
        self.fail(
            'Creating instance %s (%d cpus, %s) was refused for insufficient '
            'resources and the cluster did not free enough before its '
            '%ds deadline. %d attempts, %.1fs waited.\n\n'
            '%s'
            'The last refusal was:\n%s\n\n'
            'The node waited for was: %s\n\n'
            'What the waits were short of: %s\n\n'
            'The resource roster at the last successful poll was:\n%s\n\n'
            'Polls which failed:\n%s'
            % (name, cpus,
               'pinned to %s' % node if node else 'unpinned',
               CLUSTER_HEADROOM_WAIT, attempts, waited,
               '%s\n\n' % reason if reason else '',
               getattr(refusal, 'text', None) or str(refusal),
               node or '(unpinned, any node would have done)',
               ', '.join(sorted(set(bindings))) or
               '(nothing -- every wait said there was room)',
               json.dumps(roster, indent=4, sort_keys=True, default=str),
               '\n'.join(errors) or '(none)'))

    def _emit_tracing_event(self, event):
        # This method implements a simple tracing scheme to help work out what
        # the slow bits of a unit test are. This isn't really a complete thing,
        # its more of a proof of concept at this point.
        event['ts'] = time.time()
        event['ts_pretty'] = str(datetime.datetime.now())

        if 'error' in event:
            try:
                json.dumps(event['error'])
            except TypeError:
                # Exception classes are not JSON serializable for example...
                event['error_type'] = type(event['error']).__name__
                event['error'] = str(event['error'])

        os.makedirs(TRACE_PATH, exist_ok=True)
        with open(os.path.join(TRACE_PATH, f'{self._testMethodName}.json'),
                  'a') as f:
            f.write(json.dumps(event))
            f.write('\n')

    def _log_console(self, instance_uuid):
        """ Log the console of the instance so that we can debug. """
        sys.stderr.write(
            '----------------------- start %s console -----------------------\n'
            % instance_uuid)
        for line in self.system_client.get_console_data(instance_uuid, -1).split('\n')[-20:]:
            sys.stderr.write('Instance console: %s\n' % line)
        sys.stderr.write(
            '----------------------- end %s console -----------------------\n'
            % instance_uuid)

    def _log_guest_diagnostics(self, instance_uuid):
        """Log the guest's own view of its network and boot health.

        The console tail rarely says why a guest is unreachable, but the
        agent talks over vsock and so usually still answers when the guest
        has no network at all. This is best effort: it must never replace
        the failure being debugged, so agent failures are logged and
        swallowed.
        """
        sys.stderr.write(
            '----------------------- start %s guest diagnostics '
            '-----------------------\n' % instance_uuid)
        try:
            _, data = self.system_client.await_agent_command(
                instance_uuid,
                'ip -4 addr; ip -4 route; systemctl --failed --no-legend; '
                'ls -l /etc/ssh/ssh_host_*',
                exit_codes=list(range(256)), ignore_stderr=True, timeout=60)
            for line in data.split('\n'):
                sys.stderr.write('Guest diagnostics: %s\n' % line)
        except AGENT_OPERATION_FAILURES as e:
            sys.stderr.write('Failed to gather guest diagnostics: %s\n' % e)
        sys.stderr.write(
            '----------------------- end %s guest diagnostics '
            '-----------------------\n' % instance_uuid)

    def _flush_guest_writes(self, instance_uuid):
        """Flush the guest's page cache before a hard power event.

        A hard reboot or power off is a pulled plug: whatever the guest has
        not yet written back to its disk is lost, and Linux holds dirty
        pages for about 30 seconds before writing them back. Tests make
        these calls moments after first boot, when cloud-init has only just
        written the guest's ssh host keys and network configuration, so
        without this the guest came back with zero length host keys and no
        network (issue 4407). Tests of SF's power plumbing should not depend
        on the guest surviving that.
        """
        _, data = self.system_client.await_agent_command(
            instance_uuid, 'sync && echo synced')
        self.assertIn('synced', data)
        self._emit_tracing_event({
            'msg': 'Flushed guest writes',
            'instance_uuid': instance_uuid
        })

    def _log_instance_events(self, instance_uuid):
        # If we've failed, log all events and then raise an exception
        self._log_events(instance_uuid,
                         self.system_client.get_instance_events(instance_uuid))

    def _log_image_events(self, image_uuid):
        self._log_events(
            image_uuid, self.system_client.get_artifact_events(image_uuid))

    def _log_events(self, uuid, event_source):
        x = PrettyTable()
        x.field_names = ['timestamp', 'node', 'duration', 'message']
        for e in event_source:
            e['timestamp'] = datetime.datetime.fromtimestamp(e['timestamp'])
            x.add_row([e['timestamp'], e['fqdn'], e['duration'], e['message']])

        sys.stderr.write(
            '----------------------- start %s events -----------------------\n'
            % uuid)
        sys.stderr.write(str(x))
        sys.stderr.write('\n')
        sys.stderr.write(
            '----------------------- end %s events -----------------------\n'
            % uuid)

    def _log_netns(self):
        """Log the current net namespaces."""
        sys.stderr.write(
            '----------------------- netns -----------------------\n')
        out, _ = process.execute('sudo ip netns', shell=True,
                                 check_exit_code=[0, 1])
        sys.stderr.write(out)
        sys.stderr.write(
            '----------------------- end netns -----------------------\n')

    # -----------------------------------------------------------------
    # Cluster node discovery and remote command execution.
    #
    # The suite is not necessarily running on the node whose host state a
    # test needs to inspect (the network node, or a particular hypervisor).
    # These helpers discover the cluster's nodes from the API -- so tests
    # carry no knowledge of the CI IP plan or node names -- and run a
    # command on a chosen node, directly if it is this host and otherwise
    # over ssh on the management mesh. Why it works this way, and why the
    # API's own ping endpoint cannot answer for a floating address, is
    # under "Why assertions run on a named node, over the mesh" in
    # docs/developer_guide/ci.md.
    # -----------------------------------------------------------------
    def _get_cluster_nodes(self):
        """Return the cluster's nodes as reported by the API."""
        return self.system_client.get_nodes()

    def _node_by_identifier(self, nodes, identifier):
        """The node dict for a placement identifier, or None.

        This is how an instance's ``node`` field becomes the node dict
        ``_node_exec()`` wants. ``Instance.placement['node']`` is written by
        the placement RPC and read back through ``Node.from_db()``, which
        accepts either a node uuid or a node name -- and both forms have
        been in that field. Match on both rather than picking one and being
        subtly wrong on a cluster which uses the other.

        Pass the roster from ``_get_cluster_nodes()``, or the one the caller
        already holds. Unlike ``_network_node()``, which finds the one node
        flagged as the network node, this resolves an arbitrary identity.
        """
        if not identifier:
            return None
        for node in nodes:
            if identifier in (node.get('uuid'), node.get('name'),
                              node.get('fqdn')):
                return node
        return None

    def _placement_roster_key(self, force_placement):
        """Which /admin/resources per_node key this pin refers to.

        Returns a (key, resolved) pair. per_node is keyed by node UUID --
        summarize_resources() builds it from the metrics dict, which
        get_active_node_metrics() keys by str(n.uuid) and says so in a
        comment (scheduler.py) -- while force_placement is almost always
        a node *name*: 'sf-2' in test_networking.py, node['name'] in
        test_nodes.py and test_placement.py, socket.getfqdn() in
        test_instance_placement.py.

        Handing the name straight to the wait made per_node.get(target)
        miss on every poll, so the target read as zero headroom in every
        dimension and no dimension was ever recorded as binding. The wait
        could then never be satisfied however empty the cluster was: one
        transient 507 on a name-pinned create became a guaranteed
        CLUSTER_HEADROOM_WAIT failure, whose message said there was room
        everywhere and so pointed at the predicate rather than at the pin.

        A pin which is already a UUID is passed through. An unresolvable
        pin returns (None, False), which the caller waits blind on rather
        than reading as a node with no room -- not knowing which entry to
        read is not evidence that the entry is empty.
        """
        if not force_placement:
            return None, True

        try:
            nodes = self._get_cluster_nodes()
        except Exception as e:
            # Listing nodes is not this method's job to insist on. A
            # failure here is the same kind of ignorance as a name which
            # does not resolve, and is reported the same way.
            LOG.info('Could not list nodes to resolve the pin %s: %s'
                     % (force_placement, e))
            return None, False

        for n in nodes:
            if force_placement in (n.get('uuid'), n.get('name')):
                return n.get('uuid'), True

        LOG.info('The pin %s matched no node, so its wait is blind'
                 % force_placement)
        return None, False

    def _hypervisor_with_room(self, count, cpus, memory, disk,
                              exclude=None):
        """A hypervisor with room for ``count`` creates of this shape.

        Returns a node dict, or None when no hypervisor in the roster
        has room for all of them.

        A test which puts more than one instance on a node it pins has
        to choose that node for the whole set, before the first create.
        Letting the scheduler place the first instance and then pinning
        the rest onto ``inst['node']`` hands the choice to a decision
        which was made for one instance and knew nothing of the others:
        on `slim-primary` that is very often the network node, whose
        whole ledger is three vCPU, and the wrapper's wait cannot clear
        the refusal which follows because the test's own first instance
        is part of what fills the node (issue 5385).

        ``disk`` is the create's disk spec rather than a gigabyte count,
        so a caller passes the same list it passes to create_instance().
        ``exclude`` is node dicts this caller has already chosen, for a
        test which needs two different hypervisors.

        The ranking is retries.nodes_with_room()'s, which reads both of
        the CPU ledgers /admin/resources publishes exactly as the pinned
        wait does. A node whose capacity row is full still *measures* as
        idle until its domains start, so a target chosen from the live
        figure alone is chosen against a ledger admission does not use.
        """
        excluded = {n.get('uuid') for n in (exclude or [])}
        by_uuid = {n['uuid']: n for n in self._hypervisor_nodes()}
        resources = self.system_client.get_cluster_resources()
        per_node = {
            key: entry
            for key, entry in (resources.get('per_node') or {}).items()
            if key in by_uuid and key not in excluded}

        ranked = retries.nodes_with_room(
            per_node, cpus, memory, retries.requested_disk_gb(disk),
            count=count)
        return by_uuid[ranked[0]] if ranked else None

    def _network_node(self):
        """Return the node dict for the cluster's network node, or None."""
        for n in self._get_cluster_nodes():
            if n.get('is_network_node'):
                return n
        return None

    def _hypervisor_nodes(self, exclude_network_node=False):
        """Return node dicts for hypervisors.

        When exclude_network_node is set, the network node is omitted even
        if it is also a hypervisor. This is what lets a caller reason about
        network plumbing that is present *only* because an instance is
        hosted there, uncontaminated by the network node's always-present
        DHCP/NAT namespace.
        """
        nodes = []
        for n in self._get_cluster_nodes():
            if not n.get('is_hypervisor'):
                continue
            if exclude_network_node and n.get('is_network_node'):
                continue
            nodes.append(n)
        return nodes

    @staticmethod
    def _parse_ipv4_addresses(ip_json):
        """The set of IPv4 addresses in `ip -json addr show` output."""
        addresses = set()
        for link in json.loads(ip_json):
            for addr in link.get('addr_info', []):
                if addr.get('family') == 'inet' and addr.get('local'):
                    addresses.add(addr['local'])
        return addresses

    def _local_ipv4_addresses(self):
        """The set of IPv4 addresses configured on the local host."""
        out, _ = process.execute('ip', '-json', 'addr', 'show')
        return self._parse_ipv4_addresses(out)

    def _node_ipv4_addresses(self, node):
        """The set of IPv4 addresses configured on a cluster node.

        The nodes API reports only a node's mesh IP; this asks the node
        itself, so it also sees its egress address.
        """
        out, _ = self._node_exec(node, ['ip', '-json', 'addr', 'show'])
        return self._parse_ipv4_addresses(out)

    def _node_is_local(self, node):
        """Whether node is the host the suite is running on.

        Decided by mesh IP rather than name, to sidestep the SF node name
        (config.NODE_NAME, e.g. sf1) versus OS fqdn (e.g. t-6dFds-1)
        mismatch.
        """
        return node.get('ip') in self._local_ipv4_addresses()

    def _node_exec(self, node, args, sudo=False, check_exit_code=True):
        """Run a command on a cluster node and return (stdout, stderr).

        args is a list of command arguments. The command runs directly when
        node is this host, otherwise over ssh to the node's mesh IP. Raises
        process.ProcessExecutionError on an unexpected exit code;
        check_exit_code may be True (only 0), False (any), or a list of
        acceptable codes. A command which runs longer than
        SF_CI_NODE_EXEC_TIMEOUT is killed and raises
        process.ProcessTimeoutError, which is a subclass of the same.
        """
        if sudo:
            args = ['sudo', *args]

        if check_exit_code is True:
            acceptable = [0]
        elif check_exit_code is False:
            acceptable = list(range(256))
        else:
            acceptable = check_exit_code

        if self._node_is_local(node):
            return process.execute(*args, check_exit_code=acceptable,
                                   timeout=SF_CI_NODE_EXEC_TIMEOUT)

        remote = ' '.join(shlex.quote(a) for a in args)
        return process.execute(
            'ssh', '-i', SF_CI_SSH_KEY,
            '-o', 'StrictHostKeyChecking=no',
            '-o', 'UserKnownHostsFile=/dev/null',
            '-o', 'LogLevel=ERROR',
            '-o', 'ConnectTimeout=10',
            '%s@%s' % (SF_CI_SSH_USER, node['ip']), '--', remote,
            check_exit_code=acceptable, timeout=SF_CI_NODE_EXEC_TIMEOUT)

    def _require_node_exec(self, node):
        """Skip the test loudly if commands cannot be run on node.

        A visible skip -- not a silent no-op -- is deliberate: silently
        skipping host assertions is exactly what let the floating lifecycle
        test look healthy while asserting nothing.
        """
        if node is None:
            self.skipTest(
                'No network node reported by the API; cannot run host-level '
                'assertions.')

        try:
            self._node_exec(node, ['true'])
        except process.ProcessExecutionError as e:
            self.skipTest(
                'Cannot exec on node %s (%s) over the mesh: %s. The CI key '
                'is deployed to the suite host by every functional job (the '
                '"Authorise the primary to reach other nodes over the mesh" '
                'step of shakenfist/actions\' smoke-cluster.yml), so this is '
                'the mesh or the key being broken rather than an expected '
                'skip; see docs/developer_guide/ci.md.'
                % (node.get('name'), node.get('ip'), e))

    def _require_node_sudo(self, node):
        """Skip the test loudly if node cannot run a command as root.

        The counterpart of ``_require_node_exec()`` for an assertion
        which reads root-only host state -- a configuration directory
        under STORAGE_PATH, an instance's disks, a libvirt domain. Those
        are read as root rather than relying on their modes, so that a
        deploy which tightens a mode makes the test skip rather than
        report state it cannot see as absent.
        """
        try:
            self._node_exec(node, ['true'], sudo=True)
        except process.ProcessExecutionError as e:
            self.skipTest(
                'Cannot exec as root on node %s (%s): %s'
                % (node.get('name'), node.get('ip'), e))

    def _node_path_present(self, node, path, test='-e'):
        """Whether path exists on node, read as root.

        test is the shell file test to apply, so a caller which means a
        directory can say so. Returns a boolean, and fails the test if
        the node answered something other than the two words it was
        asked for: a command which could not run at all would otherwise
        read as an absent path, which is the answer a teardown assertion
        most wants to be wrong about.
        """
        out, _ = self._node_exec(
            node,
            ['sh', '-c',
             'if [ %s %s ]; then echo present; else echo absent; fi'
             % (test, shlex.quote(path))],
            sudo=True)
        answer = out.strip()
        self.assertIn(
            answer, ['present', 'absent'],
            'Could not tell whether %s exists on node %s: %r'
            % (path, node.get('name'), out))
        return answer == 'present'

    def _node_link_names(self, node):
        """The names of the network links in node's root namespace."""
        out, _ = self._node_exec(node, ['ip', '-json', 'link', 'show'])
        return [link['ifname'] for link in json.loads(out) if link]

    def _domain_autostart(self, node, instance_uuid):
        """Whether instance_uuid's libvirt domain has autostart set.

        Reads libvirt's autostart flag with ``virsh dominfo`` on node,
        the hypervisor the domain is defined on. That flag is what
        decides whether the domain starts again after the hypervisor
        reboots: power on sets it, and power off or the cleaner detecting
        a powered off guest clears it. Returns True for 'enable' and False
        for 'disable'; fails the test, with the command's output
        attached, if the ``Autostart:`` line is missing or has some
        other value.
        """
        out, _ = self._node_exec(
            node, ['virsh', 'dominfo', 'sf:%s' % instance_uuid], sudo=True)
        for line in out.splitlines():
            if line.startswith('Autostart:'):
                value = line.split(':', 1)[1].strip()
                if value == 'enable':
                    return True
                if value == 'disable':
                    return False
                self.fail(
                    'Unexpected Autostart value %r for instance %s on node '
                    '%s. Full dominfo output:\n%s'
                    % (value, instance_uuid, node.get('name'), out))

        self.fail(
            'No Autostart line in virsh dominfo for instance %s on node '
            '%s. Full dominfo output:\n%s'
            % (instance_uuid, node.get('name'), out))

    def _node_sf_domains(self, node):
        """Sample the Shaken Fist domains libvirt has active on node.

        Returns what ``accounting.parse_domain_sample()`` returns: the
        node's own clock before the enumeration, each active ``sf:``
        domain's vCPU count and memory keyed by instance uuid, and the
        domains which were listed but could not be read. One command per
        node, and one ssh round trip, because a reading is only worth
        comparing with a published measurement if nothing changed while
        it was being taken.

        Unlike ``_domain_autostart()`` and ``_domain_root_disk_path()``,
        which read one named domain, this asks the node what it is
        running -- so it answers for the instances this suite knows
        nothing about as well, which is what makes it comparable with
        ``/admin/resources``.

        A failed ``dominfo`` is reported in ``unreadable`` rather than
        raised, so check_exit_code is off: the loop's exit code is its
        last command's, and a domain which stops mid-sample is a retry,
        not a failure.
        """
        out, _ = self._node_exec(
            node, ['sh', '-c', accounting.DOMAIN_SAMPLE_COMMAND],
            sudo=True, check_exit_code=False)
        try:
            return accounting.parse_domain_sample(out)
        except ValueError as e:
            self.fail(
                'Could not read the libvirt domains on node %s: %s. Full '
                'output:\n%s' % (node.get('name'), e, out))

    def _domain_root_disk_path(self, node, instance_uuid):
        """The path of instance_uuid's root disk on node, its hypervisor.

        The API does not expose disk paths, so this reads them from the
        libvirt domain with ``virsh domblklist --details``, which works on
        an inactive domain too. The root disk is the first row whose
        device is 'disk': the domain XML lists disks in block device
        order, root first, and libvirt keeps disks on one bus sorted by
        target. Fails the test, with the command's output attached, if
        there is no such row, or if its source is not inside the
        instance's own directory -- callers move this file aside as root,
        and a shared file such as a backing image must never be the one
        moved.
        """
        out, _ = self._node_exec(
            node, ['virsh', 'domblklist', '--details', 'sf:%s' % instance_uuid],
            sudo=True)
        for line in out.splitlines():
            fields = line.split()
            if len(fields) != 4 or fields[1] != 'disk':
                continue

            path = fields[3]
            if '/instances/%s/' % instance_uuid not in path:
                self.fail(
                    'Root disk %r of instance %s on node %s is not in the '
                    "instance's directory. Full domblklist output:\n%s"
                    % (path, instance_uuid, node.get('name'), out))
            return path

        self.fail(
            'No disk in virsh domblklist for instance %s on node %s. Full '
            'domblklist output:\n%s' % (instance_uuid, node.get('name'), out))

    def _domain_disks(self, node, instance_uuid):
        """instance_uuid's libvirt disks on node, keyed by target device.

        Reads the live domain definition with ``virsh dumpxml`` on node,
        the hypervisor the domain is defined on, and returns one dict per
        ``<disk>`` element: its ``device`` (libvirt's device type, so
        'disk' or 'cdrom'), its target ``bus``, and its driver's
        ``format`` and ``cache`` mode. That is the only view of what a
        disk actually became: the API reports the disk spec back as it
        was asked for, and the guest only ever sees the result, so a
        spec which asked for one bus and got another boots and looks
        healthy from both.

        The domain, not the event-recorded XML, because this is the
        definition the hypervisor will act on -- including a stale
        libvirt.tmpl on the node -- and because it is readable whether
        or not the domain is running.

        Disks on the nvme bus are deliberately absent. libvirt has no
        ``<disk>`` element for them, so ``_initialize_block_devices()``
        renders them as ``qemu:commandline`` arguments and nothing here
        can see them; a caller asserting on an nvme disk has to read the
        domain's qemu arguments instead.

        Fails the test, with the command's output attached, if the XML
        does not parse, if the domain has no disks at all, or if a disk
        has no target device name to key it by -- each of which a caller
        would otherwise read as "the disk I asked for is missing". A
        target device name claimed twice fails too rather than
        collapsing into one entry here: the device names come from
        ``instance._get_disk_device()``, and two disks which collide on
        one is a defect in that naming a caller would otherwise see as a
        disk having simply vanished.
        """
        out, _ = self._node_exec(
            node, ['virsh', 'dumpxml', 'sf:%s' % instance_uuid], sudo=True)

        try:
            domain = ElementTree.fromstring(out)
        except ElementTree.ParseError as e:
            self.fail(
                'virsh dumpxml for instance %s on node %s is not XML (%s). '
                'Full dumpxml output:\n%s'
                % (instance_uuid, node.get('name'), e, out))

        disks = {}
        for element in domain.findall('./devices/disk'):
            target = element.find('./target')
            if target is None or not target.get('dev'):
                self.fail(
                    'A disk of instance %s on node %s has no target device '
                    'name. Full dumpxml output:\n%s'
                    % (instance_uuid, node.get('name'), out))

            if target.get('dev') in disks:
                self.fail(
                    'Two disks of instance %s on node %s both claim target '
                    'device %s. Full dumpxml output:\n%s'
                    % (instance_uuid, node.get('name'), target.get('dev'),
                       out))

            driver = element.find('./driver')
            disks[target.get('dev')] = {
                'device': element.get('device'),
                'bus': target.get('bus'),
                'format': None if driver is None else driver.get('type'),
                'cache': None if driver is None else driver.get('cache'),
            }

        if not disks:
            self.fail(
                'No disks in virsh dumpxml for instance %s on node %s. Full '
                'dumpxml output:\n%s'
                % (instance_uuid, node.get('name'), out))

        return disks

    def _domain_nvram_path(self, node, instance_uuid):
        """The path of instance_uuid's UEFI nvram on node, its hypervisor.

        Read out of the domain with ``virsh dumpxml`` rather than derived
        from STORAGE_PATH, because the nvram file is libvirt's rather
        than Shaken Fist's: libvirt.tmpl asks for it inside the
        instance's own directory, so a check of that directory alone
        would stop seeing it the day libvirt or the template put it
        somewhere else.

        Fails the test, with the command's output attached, if the domain
        declares no ``<nvram>``. Every UEFI domain does, and a caller
        asserting the file is gone must not be handed a path of None to
        assert nothing about.
        """
        out, _ = self._node_exec(
            node, ['virsh', 'dumpxml', 'sf:%s' % instance_uuid], sudo=True)
        try:
            domain = ElementTree.fromstring(out)
        except ElementTree.ParseError as e:
            # self.fail() raises, so nothing below runs on this path.
            self.fail(
                'virsh dumpxml for instance %s on node %s is not XML (%s). '
                'Full dumpxml output:\n%s'
                % (instance_uuid, node.get('name'), e, out))

        nvram = (domain.findtext('./os/nvram') or '').strip()
        if not nvram:
            self.fail(
                'The libvirt domain for instance %s on node %s declares no '
                'UEFI nvram. Full dumpxml output:\n%s'
                % (instance_uuid, node.get('name'), out))
        return nvram

    def _domain_is_defined(self, node, instance_uuid):
        """Whether libvirt on node still has a domain for instance_uuid.

        ``virsh domstate`` exits non-zero for a domain libvirt does not
        know, so the exit code is the answer -- turned into a word by the
        shell, because ``_node_exec()`` returns output rather than a
        status. Any other reason the command could fail also reads as
        undefined, so use this only where the domain has been observed to
        exist first.
        """
        out, _ = self._node_exec(
            node,
            ['sh', '-c',
             'if virsh domstate %s >/dev/null 2>&1; then echo defined; '
             'else echo undefined; fi'
             % shlex.quote('sf:%s' % instance_uuid)],
            sudo=True)
        answer = out.strip()
        self.assertIn(
            answer, ['defined', 'undefined'],
            'Could not tell whether instance %s has a libvirt domain on node '
            '%s: %r' % (instance_uuid, node.get('name'), out))
        return answer == 'defined'

    def _await_power_off(self, instance_uuid, after=None):
        return self._await_instance_event(
            instance_uuid, 'detected poweroff', after=after)

    def _assert_power_state(self, instance_uuid, expected, after):
        """Assert the API's reported power_state, reading it exactly once.

        Every power transition this harness drives is written synchronously
        by the call under test before it returns, so the correct value is
        already there on the first read. It does not poll: a wait would
        let a later writer such as the cleaner correct a wrong value
        first, and pass a call that returned without recording what it
        did.
        """
        observed = self.system_client.get_instance(instance_uuid).get('power_state')
        if observed == expected:
            self._emit_tracing_event({
                'msg': 'Power state asserted',
                'instance_uuid': instance_uuid,
                'power_state': observed,
            })
            return

        self._log_instance_events(instance_uuid)
        message = (
            f'Instance {instance_uuid} reports power_state {observed!r} {after}, '
            f'expected {expected!r}.')
        self.fail(message)

    def _cloud_init_health_check_json(self, instance_uuid):
        exit_code, data = self.system_client.await_agent_command(
            instance_uuid, 'cloud-init status --wait --format json',
            exit_codes=[0, 1, 2])

        j = json.loads(data)

        if exit_code == 0:
            if j.get('status') == 'done':
                self._emit_tracing_event({
                    'msg': 'Instance ready (cloud-init status)',
                    'instance_uuid': instance_uuid,
                    'data': data
                })
                return
            else:
                raise RetryException()

        # Older versions of cloud-init have a top level "error" key...
        # https://discourse.ubuntu.com/t/spec-improve-error-and-warning-visibility/39765
        if len(j.get('errors', [])) > 0:
            self._emit_tracing_event({
                'msg': 'cloud-init reports fatal errors',
                'instance_uuid': instance_uuid,
                'data': data
            })
            self.fail('cloud-init reports fatal errors')

        # Newer versions of cloud-init have it per module.
        for module in ['init-local', 'init', 'modules-config',
                       'modules-final']:
            if len(j.get(module, {}).get('errors', [])) > 0:
                self._emit_tracing_event({
                    'msg': f'cloud-init {module} reports fatal errors',
                    'instance_uuid': instance_uuid,
                    'data': data
                })
                self.fail(
                    f'cloud-init {module} reports fatal errors')

            if len(j.get(module, {}).get('recoverable_errors', [])) > 0:
                self._emit_tracing_event({
                    'msg': f'cloud-init {module} reports recoverable errors',
                    'instance_uuid': instance_uuid,
                    'data': data
                })

    def _cloud_init_health_check_older(self, instance_uuid):
        exit_code, data = self.system_client.await_agent_command(
            instance_uuid, 'cloud-init status --wait --long',
            exit_codes=[0, 1, 2])
        if exit_code == 0:
            self._emit_tracing_event({
                'msg': 'Instance ready (cloud-init status)',
                'instance_uuid': instance_uuid,
                'data': data
            })
            return

        if data.find('status: error') != -1:
            self._emit_tracing_event({
                'msg': 'cloud-init reports fatal errors',
                'instance_uuid': instance_uuid,
                'data': data
            })
            self.fail('cloud-init reports fatal errors')

        if data.find('status: done') != -1:
            return

        raise RetryException()

    def _await_instance_ready(self, instance_uuid):
        self._await_agent_state(instance_uuid, ready=True)
        self._emit_tracing_event({
            'msg': 'Instance ready (agent ready state)',
            'instance_uuid': instance_uuid
        })

        # Probe to determine if cloud-init supports JSON output...
        exit_code, data = self.system_client.await_agent_command(
            instance_uuid, 'cloud-init status --format json 2> /dev/null',
            exit_codes=[0, 1, 2])
        has_json = exit_code == 0
        self._emit_tracing_event({
            'msg': 'cloud-init JSON support probe',
            'instance_uuid': instance_uuid,
            'has_json': has_json
        })

        retries = 0
        while retries < 3:
            try:
                if has_json:
                    return self._cloud_init_health_check_json(instance_uuid)
                else:
                    return self._cloud_init_health_check_older(instance_uuid)

            except RetryException:
                time.sleep(30)
                retries += 1

            except AGENT_OPERATION_FAILURES as e:
                self._emit_tracing_event({
                    'msg': 'Instance ready (cloud-init status) attempt failed',
                    'instance_uuid': instance_uuid,
                    'attempt': retries,
                    'error': e
                })

                time.sleep(30)
                retries += 1

        # Gather debug information when this fails
        self._emit_tracing_event({
            'msg': ('Instance ready (cloud-init status) attempt failed. '
                    'Gathering debug information and then raising '
                    'TimeoutException'),
            'instance_uuid': instance_uuid
        })

        for log_file in ['/var/log/cloud-init.log',
                         '/var/log/cloud-init-output.log',
                         '/var/log/syslog']:
            try:
                _, data = self.system_client.await_agent_command(
                    instance_uuid, f'tail -50 {log_file}')
                self._emit_tracing_event({
                    'msg': f'Debug data from {log_file}',
                    'data': data
                })
            except AGENT_OPERATION_FAILURES as e:
                self._emit_tracing_event({
                    'msg': f'Failed to gather debug data from {log_file}',
                    'error': e
                })

        raise TimeoutException(
            'repeated attempts to detect cloud-init completion for '
            f'instance {instance_uuid} failed')

    def _await_instance_not_ready(self, instance_uuid):
        self._await_agent_state(instance_uuid, ready=False)

    def _await_instance_deleted(self, instance_uuid):
        start_time = time.time()
        while time.time() - start_time < 300:
            i = self.system_client.get_instance(instance_uuid)
            if not i:
                return
            if i['state'] in ('deleted', 'error'):
                return
            time.sleep(5)
        self.fail(f'Failed to delete instance after 5 minutes {instance_uuid}')

    # The event types which mean an object actually moved forward, used to
    # renew the progress windows in the awaits below.
    #
    # Issue 3770: those windows used to be renewed from the most recent event
    # of *any* type, which makes them not a bound at all. node_inst_op
    # (shakenfist/operations/node_inst_op.py) writes an EVENT_TYPE_USAGE event
    # against every instance on a timer, so an instance going nowhere renewed
    # its own window forever. In run 31856630647 that consumed the entire 60
    # minute Guests job budget, and because the step was killed rather than
    # failed stestr wrote no results and the job named no failing test.
    #
    # The set below was checked against what is actually written, rather than
    # assumed from the vocabulary in shakenfist/constants.py:
    #
    # - mutate covers every phase boundary of everything waited on here.
    #   _state_update() ends in _log_attribute_mutation() (baseobject.py), so
    #   a state change is always a mutate, as is every attribute write --
    #   including the agent_state transitions the sidechannel daemon makes.
    # - status covers the slow parts: image and blob fetch percentages
    #   (blob.py, images.py) and 'connected to agent'.
    # - audit is in the set because networks need it. Between a network
    #   reaching initial and reaching created, the only events on the network
    #   object are audit ('creating network on hypervisor' and friends in
    #   network/bridged_vxlan_network.py); with status and mutate alone a
    #   network create is covered only by its two bracketing state changes.
    # - usage is the timer channel that caused this bug. resources and health
    #   are written only against nodes, and prune and historic are never
    #   written at all, so excluding all four costs nothing.
    #
    # This is a filter, not a proof. Two known writers still emit a
    # progress-typed event on a timer while nothing progresses: blob.py's
    # 'waiting for existing download to complete' audit every 10 seconds
    # while another node holds a partial, and the network maintain daemon
    # re-emitting 'network not ok' status every 30 seconds. That is the
    # argument for the ceilings below rather than an argument for a narrower
    # set -- no event filter can distinguish a wait that is progressing from
    # one that is only being talked about.
    PROGRESS_EVENT_TYPES = ('audit', 'mutate', 'status')

    # Read a handful of events per poll rather than exactly one, so that a
    # burst of periodic events cannot hide the progress event behind it.
    #
    # Deliberately not a server side event_type filter, which would be the
    # obvious way to do this: the client's event getters take a single
    # event_type string, so narrowing to three types means three HTTP
    # requests per poll per object, and this suite's events polling rate is
    # already high enough that load_budget.py excludes it from the database
    # load budget by hand. Tripling it to save a list comprehension is a bad
    # trade.
    PROGRESS_EVENT_LIMIT = 10

    def _renew_progress(self, event_callback, reference, last_event,
                        time_since_last_progress):
        """Renew a progress window from an object's most recent events.

        Returns the most recent event of any type -- which is what a timeout
        message should report, because it is what tells a human what the
        object was actually doing -- and the renewed progress timestamp.
        """
        events = event_callback(reference, limit=self.PROGRESS_EVENT_LIMIT)
        if not events:
            return last_event, time_since_last_progress

        # Events arrive newest first, so the first match is the newest event
        # which represents progress.
        for event in events:
            if event.get('event_type') in self.PROGRESS_EVENT_TYPES:
                # Never move the window backwards. A progress event older
                # than the last renewal is not new progress.
                time_since_last_progress = max(
                    time_since_last_progress, event['timestamp'])
                break

        return events[0], time_since_last_progress

    def _await_expired(self, start_time, time_since_last_progress,
                       progress_timeout, ceiling):
        """Describe which bound on an await has been exceeded, if either.

        A progress window is not a deadline. It is renewed by activity, so on
        its own it bounds nothing; the ceiling is measured from the start of
        the await, is renewed by nothing, and is what converts a stalled wait
        from a silently consumed CI budget into a diagnosable test failure.
        The two are reported distinctly so a reader of a CI log can tell which
        one fired. Returns None while both bounds still hold.
        """
        now = time.time()
        if now - time_since_last_progress > progress_timeout:
            return f'has seen no progress in {progress_timeout} seconds'
        if now - start_time > ceiling:
            return f'did not finish within {ceiling} seconds overall'
        return None

    def _instance_error_detail(self, instance_uuid, i):
        """Capture why an instance errored, before raising StartException.

        Issue 3603: raising as soon as an instance showed state error
        reported nothing about why, which left one-off CI failures
        undiagnosable. Attach the instance view and its event log to the
        test result, and return the error message for the exception text.
        """
        self.addDetail(
            f'errored instance {instance_uuid}',
            content.text_content(json.dumps(i, indent=4, sort_keys=True)))
        try:
            events = self.system_client.get_instance_events(instance_uuid)
            self.addDetail(
                f'errored instance {instance_uuid} events',
                content.text_content(json.dumps(
                    events, indent=4, sort_keys=True, default=str)))
        except Exception as e:
            self.addDetail(
                f'errored instance {instance_uuid} events',
                content.text_content(f'unavailable: {e}'))
        return i.get('error_message')

    # An instance has to be created, boot, and have its in-guest agent report
    # in, so the window here is generous and the ceiling more so.
    AGENT_STATE_PROGRESS_TIMEOUT = 500
    AGENT_STATE_CEILING = 1800

    def _await_agent_state(self, instance_uuid, ready=True):
        # Wait the instance to be created and enter the desired agent running state
        if ready:
            desired = 'ready'
        else:
            desired = 'not ready'

        last_event = None
        start_time = time.time()
        time_since_last_progress = start_time
        while True:
            i = self.system_client.get_instance(instance_uuid)
            if i['state'] == 'error':
                error_message = self._instance_error_detail(instance_uuid, i)
                raise StartException(
                    f'Instance {instance_uuid} failed to start (marked as '
                    f'error state): {error_message}')

            if i['agent_state'] and i['agent_state'].startswith(desired):
                return

            last_event, time_since_last_progress = self._renew_progress(
                self.system_client.get_instance_events, instance_uuid,
                last_event, time_since_last_progress)

            time.sleep(5)

            expiry = self._await_expired(
                start_time, time_since_last_progress,
                self.AGENT_STATE_PROGRESS_TIMEOUT, self.AGENT_STATE_CEILING)
            if expiry:
                break

        cd = self.system_client.get_console_data(instance_uuid)
        cd = '\n'.join(cd.split('\n')[-10:])
        raise TimeoutException(
            f'Instance {instance_uuid} failed to start and enter the agent '
            f'{desired} state, and {expiry}. Agent state is '
            f'{i["agent_state"]} and the last recorded event was '
            f'{last_event}. Last console lines were:\n\n{cd}\n...END...')

    # Instance creation is the scheduler, the image fetch and libvirt define
    # path only, not boot, so both bounds are tighter than the agent ones.
    INSTANCE_CREATE_PROGRESS_TIMEOUT = 180
    INSTANCE_CREATE_CEILING = 900

    def _await_instance_create(self, instance_uuid):
        # Wait for the instance to be created
        last_event = None
        start_time = time.time()
        time_since_last_progress = start_time
        while True:
            i = self.system_client.get_instance(instance_uuid)
            if i['state'] == 'error':
                error_message = self._instance_error_detail(instance_uuid, i)
                raise StartException(
                    f'Instance {instance_uuid} failed to start (marked as '
                    f'error state): {error_message}')

            if i['state'] == 'created':
                # Issue 3897: an instance allocated the same port for two of
                # its consoles cannot start, because libvirt refuses to
                # reserve the port twice. Assert distinctness here so any
                # recurrence fails with a clear message rather than an
                # opaque start failure.
                ports = [i.get(p) for p in
                         ('console_port', 'vdi_port', 'vdi_tls_port')
                         if i.get(p)]
                self.assertEqual(
                    len(ports), len(set(ports)),
                    f'Instance {instance_uuid} was allocated duplicate '
                    f'console ports: {ports}')
                return

            last_event, time_since_last_progress = self._renew_progress(
                self.system_client.get_instance_events, instance_uuid,
                last_event, time_since_last_progress)

            time.sleep(5)

            expiry = self._await_expired(
                start_time, time_since_last_progress,
                self.INSTANCE_CREATE_PROGRESS_TIMEOUT,
                self.INSTANCE_CREATE_CEILING)
            if expiry:
                break

        raise TimeoutException(
            f'Instance {instance_uuid} failed to start and enter the created '
            f'state, and {expiry}. Instance state is {i["state"]} and the '
            f'last recorded event was {last_event}.')

    def _await_instance_event(self, instance_uuid, operation, after=None):
        self._await_instance_create(instance_uuid)

        # Once created, we shouldn't need more than another 5 minutes for boot.
        #
        # Events carry their label in 'message' -- what add_event()'s callers
        # pass as "message", e.g. "detected poweroff". There is no 'operation'
        # field (shakenfist.schema.event.EventReadRow has none), so matching
        # on it raises KeyError on the first event seen after "after".
        start_time = time.time()
        while time.time() - start_time < 5 * 60:
            for event in self.system_client.get_instance_events(instance_uuid):
                if after and event['timestamp'] <= after:
                    continue

                if event['message'] == operation:
                    return event['timestamp']

            time.sleep(5)

        self._log_console(instance_uuid)
        self._log_instance_events(instance_uuid)
        raise TimeoutException(
            f'After time {after}, instance {instance_uuid} had no event '
            f'"{operation}"')

    # How long an event its emitter has already written may take to become
    # readable. add_event() only enqueues into the emitting daemon's local
    # spool, and a per-process drainer ships the spool to sf-database in
    # ~100 ms batches -- slower under load or while the drainer backs off
    # from a failed write -- so an event emitted before a state change can
    # still be unreadable once the API reports that change. The wait is
    # paid only when the event is late or missing, so it is generous.
    EVENT_VISIBLE_DEADLINE_SECONDS = 30
    EVENT_VISIBLE_POLL_SECONDS = 1

    def _await_instance_event_extra(self, instance_uuid, message, field):
        """The values of ``field`` in the extra of an instance's events.

        Polls until at least one event whose ``message`` matches carries
        ``field`` in its extra. Unlike _await_instance_event() this does
        not wait for the instance to be created: it is for an event whose
        emitter is known to have run, which is the case where reading
        once races the eventlog drainer (issue 4919).

        Returns ``(values, bare)``: every value of ``field`` from the
        matching events in event order, and how many matching events
        carried no ``field`` at all. ``bare`` is returned rather than
        filtered away because the two ways of arriving at no values are
        different findings and used to report identically -- "no matching
        event is visible yet", which is the eventlog spool, against "a
        matching event arrived without the field", which for a poweron is
        a real code path in Instance.power_on() (issue 4934). The failure
        message is still the caller's: both counts are returned so it can
        say which happened. ``bare`` is counted in the read which ended
        the wait rather than accumulated across polls, so it describes
        the eventlog as the caller sees it.
        """
        deadline = time.time() + self.EVENT_VISIBLE_DEADLINE_SECONDS
        while True:
            matching = [
                (e.get('extra') or {}).get(field)
                for e in self.system_client.get_instance_events(instance_uuid)
                if e.get('message') == message]
            values = [v for v in matching if v is not None]
            if values or time.time() >= deadline:
                return values, len(matching) - len(values)
            time.sleep(self.EVENT_VISIBLE_POLL_SECONDS)

    def _await_domain_xml(self, instance_uuid):
        """The newest libvirt domain XML a hypervisor recorded for an instance.

        Two mutate events carry the message "libvirt domain XML", and they
        are the only view of the domain from outside the hypervisor -- and
        therefore the only way a test can tell a stale copy of libvirt.tmpl
        on a node from a correct template in this repository.
        Instance._create_domain_xml() emits the XML it rendered from the
        template, and Instance._record_domain_xml() emits libvirt's own
        XMLDesc() once the domain exists. libvirt rewrites what it was handed
        -- it adds indexes, PCI addresses and the devices it implies, and
        collapses or expands elements -- so the second does not contain the
        template's text verbatim. Once an instance is up the newest event is
        normally the second, but a caller cannot rely on which it gets:
        assert on the XML's structure (parse it), or on an attribute both
        forms share, never on a line copied from libvirt.tmpl.

        Filter to mutate events rather than reading the default page of
        everything: a booting instance emits well over a hundred events and
        the domain XML is written early, so an unfiltered read can
        legitimately not contain it. Poll for eventual consistency.
        """
        xml_events = []
        deadline = time.time() + 30
        while time.time() < deadline:
            xml_events = [
                e for e in self.test_client.get_instance_events(
                    instance_uuid, event_type='mutate', limit=1000)
                if str(e.get('message', '')) == 'libvirt domain XML']
            if xml_events:
                break
            time.sleep(1)

        self.addDetail('domain xml events', content.text_content(json.dumps(
            xml_events, indent=4, sort_keys=True, default=str)))
        self.assertNotEqual(
            0, len(xml_events),
            'instance create emitted no "libvirt domain XML" mutate event')

        # Events come back newest first, and a power on retry can generate
        # more of each, so [0] is the most recent view of the domain.
        # "extra" can be present and null, hence the or rather than a default.
        return (xml_events[0].get('extra') or {}).get('xml', '')

    def _await_object_operations_complete(
            self, object_type, object_uuid, poll_interval, label):
        # last_cluster_operation names only the newest operation, so a
        # later background op reaching a final state can mask an earlier
        # one which is still queued, and a helper following the pointer
        # returns before the operation under test has run.
        # has_pending_operations covers every mutating operation, and
        # leaves out observational work such as the billing and health
        # sweep, which must neither hold a wait open nor fail it.
        #
        # The field is a boolean and an operation in error is not
        # pending, so a wait on it alone would return happily after the
        # operation under test had failed. Errors therefore come from
        # listings taken either side of the wait.
        if not self.system_client.check_capability(
                'object-pending-operations'):
            self.fail(
                'The functional suite expects a server at its own revision '
                'which advertises object-pending-operations, and this one '
                'does not')

        def errored():
            return {
                op['uuid']: op for op in
                self.system_client.list_cluster_operations_for_target(
                    object_type, object_uuid)
                if op['state'] == 'error'}

        # An operation which was already in error before the wait began
        # is history, and must not poison every subsequent await.
        already_errored = set(errored())

        try:
            self.system_client.await_no_pending_operations(
                object_type, object_uuid, timeout=5 * 60,
                interval=poll_interval)
        except apiclient.TimeoutException:
            self.fail(
                f'{label.capitalize()} operations did not complete within 5 '
                f'minutes for {object_uuid}')
        except apiclient.IncapableException:
            self.fail(
                'The server advertises object-pending-operations, but the '
                f'view of {label} {object_uuid} does not report '
                f'has_pending_operations')
        except apiclient.ResourceNotFoundException:
            # No caller waits on an object it has just deleted, so a
            # vanished object is a failure of the test, not a settled one.
            self.fail(
                f'{label.capitalize()} {object_uuid} disappeared while '
                f'waiting for its operations to complete')

        for op_uuid, op in errored().items():
            if op_uuid in already_errored or op.get('observational', False):
                continue
            self.fail(
                f'Cluster operation {op_uuid} for {label} '
                f'{object_uuid} ended in error state')

    def _await_instance_operations_complete(self, instance_uuid):
        self._await_object_operations_complete(
            'instance', instance_uuid, 10, 'instance')

    def _await_network_operations_complete(self, network_uuid):
        # Network mutation API endpoints (DNS updates, route updates, NAT
        # changes) write the static DB state synchronously but enqueue
        # the actual network-node-side reconcile as a cluster op that
        # runs later. Tests that assert on the post-mutation network
        # node state must wait for that op to drain or they will race
        # the dnsmasq/iptables/etc reload.
        self._await_object_operations_complete(
            'network', network_uuid, 5, 'network')

    def _await_image_download_success(self, image_uuid, after=None):
        return self._await_image_event(image_uuid, 'fetch', 'success', after)

    def _await_image_event(
            self, image_uuid, operation, message=None, after=None):
        start_time = time.time()
        while time.time() - start_time < 900:
            for event in self.system_client.get_artifact_events(image_uuid):
                if after and event['timestamp'] <= after:
                    continue

                if event['operation'] == operation:
                    if message in str(event['message']):
                        return event['timestamp']

                    self._log_image_events(image_uuid)
                    raise WrongEventException(
                        'After time %s, image %s expected event "%s:%s" got %s'
                        % (after, image_uuid, operation, message, event['message']))

            time.sleep(5)

        self._log_image_events(image_uuid)
        raise TimeoutException(
            'After time %s, image %s had no event type "%s" (waited 5 mins)'
            % (after, image_uuid, operation))

    # This backs the network, artifact and blob readiness helpers, so it is on
    # the path of nearly every test in the suite. A blob can be replicating a
    # large image, hence the generous ceiling.
    OBJECTS_READY_PROGRESS_TIMEOUT = 300
    OBJECTS_READY_CEILING = 1800

    def _await_objects_ready(self, get_callback, event_callback, items):
        waiting_for = list(enumerate(items))
        results = [None] * len(items)

        last_event = None
        start_time = time.time()
        time_since_last_progress = start_time
        while waiting_for:
            for idx, item in copy.copy(waiting_for):
                try:
                    n = get_callback(item)
                    if n.get('state') in ['created', 'deleted', 'error']:
                        waiting_for.remove((idx, item))
                        results[idx] = n
                        time_since_last_progress = time.time()
                    else:
                        last_event, time_since_last_progress = (
                            self._renew_progress(
                                event_callback, item, last_event,
                                time_since_last_progress))

                except apiclient.ResourceNotFoundException:
                    # Its likely this exception can be removed once PR #1314 (or
                    # equivalent) is merged. The issue right now is that blobs
                    # aren't created in the database until they're ready on disk,
                    # which means they initially 404 here.
                    pass

            if waiting_for:
                time.sleep(5)

                expiry = self._await_expired(
                    start_time, time_since_last_progress,
                    self.OBJECTS_READY_PROGRESS_TIMEOUT,
                    self.OBJECTS_READY_CEILING)
                if expiry:
                    remaining = []
                    for _, item in waiting_for:
                        remaining.append(item)
                    remaining_string = ', '.join(remaining)

                    raise TimeoutException(
                        f'Items {remaining_string} never became ready: the '
                        f'wait {expiry}. The last recorded event was '
                        f'{last_event}.')

        return results

    def _await_networks_ready(self, network_uuids):
        return self._await_objects_ready(
            self.system_client.get_network,
            self.system_client.get_network_events,
            network_uuids)

    def _await_artifacts_ready(self, artifact_uuids):
        return self._await_objects_ready(
            self.system_client.get_artifact,
            self.system_client.get_artifact_events,
            artifact_uuids)

    def _await_blobs_ready(self, blob_uuids):
        return self._await_objects_ready(
            self.system_client.get_blob,
            self.system_client.get_blob_events,
            blob_uuids)

    # How long _await_command() will wait for an agent operation. It
    # only has to exceed the server's own budget: an operation which
    # runs out of one lands in expired and is caught by the terminal
    # state check below long before this fires. This is the backstop
    # for the operation never reaching a terminal state at all.
    AGENT_OPERATION_TIMEOUT = 900

    # Everything an agent operation can end up in which is not
    # success. expired is new as of the deadline enforcement work, and
    # is why this loop grew a terminal state check: before it, an
    # operation which was never going to complete simply never
    # completed, and there was no state to notice.
    #
    # This is the suite's copy of the server's
    # AgentOperation.TERMINAL_STATES (shakenfist/operations/agentoperation.py)
    # minus complete. There are three copies of that list in the
    # ecosystem, so whoever adds a terminal state must update all of them:
    # this one; TERMINAL_AGENT_OPERATION_STATES in client-python's
    # shakenfist_client/apiclient.py; and AGENT_OP_FAILED_STATES in
    # client-python-k3s's shakenfist_client_k3s/cluster.py. An aborted
    # operation is already finished, so a wait which does not know abort is
    # terminal burns its whole window on an operation that will never change.
    AGENT_OPERATION_FAILED_STATES = ('error', 'expired', 'deleted', 'abort')

    def _await_command(self, instance_ref, command):
        aop = self.system_client.instance_execute(instance_ref, command)
        start_time = time.time()

        while aop['state'] != 'complete':
            if aop['state'] in self.AGENT_OPERATION_FAILED_STATES:
                self._raise_agent_operation_failure(
                    instance_ref, command, aop,
                    f"agent operation {aop['uuid']} for command "
                    f"'{command}' finished in state {aop['state']} "
                    'instead of completing')

            if time.time() - start_time > self.AGENT_OPERATION_TIMEOUT:
                self._raise_agent_operation_failure(
                    instance_ref, command, aop,
                    f"agent operation {aop['uuid']} for command "
                    f"'{command}' was still in state {aop['state']} after "
                    f'{self.AGENT_OPERATION_TIMEOUT} seconds')

            time.sleep(1)
            aop = self.system_client.get_agent_operation(aop['uuid'])

        return aop['results']['0']

    def _raise_agent_operation_failure(self, instance_ref, command, aop,
                                       message):
        """Emit what is known about a failed agent operation, then fail.

        The operation's own view carries its error_message, results,
        attempts and last_progress. The reason an expired operation
        expired is not on that view -- it is the state row's message --
        but expire() also audits it against the instance, so the
        instance's recent events are where the "deadline passed while
        queued" versus "no progress from the agent" distinction is
        readable.
        """
        self._emit_tracing_event({
            'msg': 'Agent operation failed',
            'instance_uuid': instance_ref,
            'command': command,
            'agent_operation': aop
        })

        try:
            events = self.system_client.get_instance_events(
                instance_ref, limit=50)
            self._emit_tracing_event({
                'msg': 'Recent instance events',
                'instance_uuid': instance_ref,
                'events': events
            })
        except Exception as e:
            self._emit_tracing_event({
                'msg': 'Failed to gather instance events',
                'instance_uuid': instance_ref,
                'error': str(e)
            })

        raise TimeoutException(
            f'{message}. The operation was: '
            f'{json.dumps(aop, indent=4, sort_keys=True, default=str)}')

    def _test_ping(self, instance_uuid, network_uuid, ip, expected):
        # NOTE(mikal): each call to client.ping() sends 10 ICMP packets
        packet_loss_re = re.compile(r'.* ([0-9\.]+)% packet loss.*')
        self._emit_tracing_event({
            'msg': 'Executing test ping',
            'instance_uuid': instance_uuid,
            'network_uuid': network_uuid,
            'ip': ip,
            'expected': expected
        })

        # A 503 means the network node which answered has no namespace for
        # this network yet, which is a wait rather than a verdict on the
        # network: it is ridden out, and reported with the body in hand if
        # the deadline passes. Every other status, including one a test
        # means to assert, is left to the client to raise.
        def _ping_once():
            try:
                return 200, self.system_client.ping(network_uuid, ip)
            except apiclient.APIException as e:
                if e.status_code != 503:
                    raise
                return 503, {'stdout': [], 'stderr': [str(e.text)]}

        packet_loss = None
        status, output = retries.retry_while_transient(
            _ping_once, (503,), time.time() + NETWORK_PLUMBING_WAIT,
            interval=5)
        if status == 503:
            self._emit_tracing_event({
                'msg': 'Test ping never left the network node',
                'network_uuid': network_uuid,
                'output': output
            })
            self._log_netns()
            self.fail(
                'Ping test failed. The network node still had no namespace '
                'for %s after %d seconds: %s'
                % (network_uuid, NETWORK_PLUMBING_WAIT, output['stderr']))

        for line in output.get('stdout', []):
            m = packet_loss_re.match(line)
            if m:
                packet_loss = int(m.group(1))
                break

        failed = False
        if expected and packet_loss > 10:
            failed = True
        elif not expected and packet_loss != 100:
            failed = True

        self._emit_tracing_event({
            'msg': 'Executed test ping',
            'output': output,
            'packet_loss': packet_loss,
            'failed': failed,
            'expected': {
                True: 'pass',
                False: 'failure'
            }
        })

        if failed:
            self._log_console(instance_uuid)
            if expected:
                # Only a guest expected to be up has an agent to ask.
                self._log_guest_diagnostics(instance_uuid)
            self._log_instance_events(instance_uuid)
            self._log_netns()
            sys.stderr.write('Current time: '+time.ctime()+'\n')
            self.fail('Ping test failed. Expected %s != actual %s.\nout: %s\nerr: %s\n'
                      % (expected, packet_loss, output['stdout'], output['stderr']))

    def assertInstanceOk(self, instance_uuid):
        inst = self.system_client.get_instance(instance_uuid)
        self.assertTrue(inst['state'] == 'created')

    def assertInstanceConsoleAfterBoot(self, instance_uuid, contains):
        self.assertIsNotNone(instance_uuid)
        LOG.info('Waiting for %s to be ready' % instance_uuid)
        self._await_instance_ready(instance_uuid)

        # Wait for the console log to have any data (i.e. boot commenced)
        start_time = time.time()
        while True:
            LOG.info('Waiting for console of %s' % instance_uuid)
            console = self.test_client.get_console_data(instance_uuid, 100)
            if len(console) > 0:
                break

            if time.time() - start_time > 300:
                raise TimeoutException(
                    'Instance %s console never became ready' % instance_uuid)
            time.sleep(30)

        # And then ensure that what we're expecting is in the console log
        start_time = time.time()
        while True:
            LOG.info('Verifying console log of %s' % instance_uuid)
            console = self.test_client.get_console_data(instance_uuid, 100000)
            if console.find(contains) != -1:
                return
            LOG.info('Console of %s did not match. We searched for %s in:'
                     '\n\n-----\n%s\n-----\n'
                     % (instance_uuid, contains, console))

            if time.time() - start_time > 300:
                LOG.info('Instance %s: \n%s'
                         % (instance_uuid,
                            json.dumps(self.test_client.get_instance(instance_uuid),
                                       indent=4, sort_keys=True)))
                raise TimeoutException(
                    'Instance %s never became ready. We searched for %s in:'
                    '\n\n-----\n%s\n-----\n'
                    % (instance_uuid, contains, console))
            time.sleep(30)

    def assertRefusedAtStage(self, response, stage):
        """Assert a create was refused at a scheduler stage, per D27.

        The contract asserted here, as of 2026-09 (the scheduler's
        ``LowResourceException`` raise, and the create path's ``except
        exceptions.LowResourceException`` clause in
        ``external_api/instance.py``):

        * HTTP status 507.
        * A body whose ``error`` field is ``No nodes remaining at
          scheduling stage <stage>``, optionally followed by
          ``: <detail>`` -- the stage can append a detail, and the bare
          message is just as valid without one.

        ``response`` is either the ``shakenfist_client.apiclient.APIException``
        (in practice almost always its ``InsufficientResourcesException``
        subclass, since that is the 507 case) the client raised, or an
        explicit ``(status, body)`` pair -- the shape
        ``test_namespace_claims.py``'s ``_claim_api()`` already returns,
        where ``body`` is the decoded JSON error body or the raw response
        text.

        Returns the ``<detail>`` suffix when the message carried one, else
        None, so a caller that wants to assert on it does not have to
        re-parse the message itself.

        As of 2026-09-17,
        ``PLAN-transient-capacity-refusals-phase-04-retry-after.md`` (D34)
        added a machine-readable body to this contract: ``body['stage']``
        equals ``stage`` and ``body['transient'] is True``, asserted
        unconditionally below because both arrive in ``APIException.text``,
        which every released client already carries. The response also
        carries a fixed ``Retry-After: 15`` header, but that is asserted
        only when the exception exposes one -- see the guard below for why.

        Do not route the request behind this assertion through
        ``shakenfist_ci.retries``. A refusal assertion must never retry:
        doing so risks retrying the very refusal under test away if the
        cluster frees up between attempts, which is exactly backwards from
        what a saturation test is trying to prove. See the "Why success
        assertions retry 507" section of ``test_namespace_claims.py``'s
        module docstring (lines 35-52) for the full reasoning -- that file
        draws the same line between requests whose success is asserted
        (retried) and requests whose refusal is asserted (not retried).
        """
        if isinstance(response, apiclient.APIException):
            status, body = response.status_code, response.text
        else:
            status, body = response

        # body arrives decoded (a dict, from a caller following the
        # test_namespace_claims.py::_claim_api() convention), or as raw
        # text (an exception's .text, or a body that was not JSON) -- try
        # the decode once here rather than making every caller do it.
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except (TypeError, ValueError):
                pass

        self.assertEqual(
            507, status,
            f'Expected a 507 refusal at scheduling stage {stage}, got HTTP '
            f'{status} with body {body}')

        message = body.get('error', '') if isinstance(body, dict) else (body or '')

        expected = f'No nodes remaining at scheduling stage {stage}'
        match = re.fullmatch(f'{re.escape(expected)}(?:: (?P<detail>.*))?', message, re.DOTALL)
        self.assertIsNotNone(
            match,
            f'Expected refusal message {expected!r} (optionally with a '
            f'": <detail>" suffix) at scheduling stage {stage}, got {message!r}')

        # The body fields are asserted unconditionally --
        # they arrive in APIException.text, which every released client
        # already carries. Read them the same guarded way as 'error'
        # above: against a server predating this contract, or one whose
        # body is not a dict at all, an unguarded index reports a bare
        # KeyError from inside this helper instead of the message the
        # rest of the function goes to trouble to build.
        #
        # Every stage this helper is called with is one a retry can
        # clear, so transient is always true here. A structural stage
        # such as cpu_max_per_instance publishes transient: false and
        # would need its own assertion.
        fields = body if isinstance(body, dict) else {}
        self.assertTrue(
            fields.get('transient') is True,
            f'Expected body[\'transient\'] is True at scheduling stage {stage}, got {body!r}')
        self.assertEqual(
            stage, fields.get('stage'),
            f'Expected body[\'stage\'] == {stage!r}, got {body!r}')

        # The Retry-After header, unlike the body fields, is only visible
        # through APIException.headers, which does not exist on every
        # released client -- the suite installs shakenfist-client from
        # PyPI (deploy/collection/roles/node/defaults/main.yml), and the
        # headers attribute was added by client-python commit 80019a0
        # ("Carry response headers on APIException."), which is in v0.8.4
        # and later. The suite pins no client version, so it installs
        # whatever PyPI serves and cannot assume the attribute is there --
        # so this assertion stays conditional until a released client
        # carrying it becomes the suite's declared floor.
        # Once it does, drop the guard and assert Retry-After
        # unconditionally too (see Future work in
        # PLAN-transient-capacity-refusals-phase-04-retry-after.md).
        headers = getattr(response, 'headers', None)
        if headers:
            self.assertEqual(
                '15', str(headers.get('Retry-After')),
                f'Expected Retry-After: 15 at scheduling stage {stage}, got {headers!r}')

        return match.group('detail')


class BaseNamespacedTestCase(BaseTestCase):
    def __init__(self, *args, **kwargs):
        namespace_prefix = kwargs.get('namespace_prefix')
        del kwargs['namespace_prefix']
        self.namespace = f'ci-{namespace_prefix}-{self._uniquifier()}'
        self.namespace_key = self._uniquifier()

        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.test_client = self._make_namespace(
            self.namespace, self.namespace_key)

    def tearDown(self):
        super().tearDown()

        non_blocking_client = apiclient.Client(
            base_url=self.system_client.base_url,
            namespace=self.namespace, key=self.namespace_key,
            async_strategy=apiclient.ASYNC_CONTINUE)
        for inst in non_blocking_client.get_instances():
            try:
                non_blocking_client.delete_instance(inst['uuid'])
            except apiclient.ResourceNotFoundException:
                ...

        start_time = time.time()
        last_retry = start_time
        while time.time() - start_time < 5 * 60:
            remaining = list(self.test_client.get_instances())
            if not remaining:
                break

            if time.time() - last_retry > 60:
                last_retry = time.time()
                for inst in remaining:
                    try:
                        non_blocking_client.delete_instance(inst['uuid'])
                    except apiclient.ResourceNotFoundException:
                        ...

            time.sleep(5)

        remaining_instances = list(non_blocking_client.get_instances())
        if remaining_instances:
            self.fail('Failed to delete instances: %s' % remaining_instances)

        start_time = time.time()
        while time.time() - start_time < 5 * 60:
            for net in non_blocking_client.get_networks():
                try:
                    non_blocking_client.delete_network(net['uuid'])
                except (apiclient.ResourceStateConflictException,
                        apiclient.ResourceNotFoundException):
                    ...

            time.sleep(5)

            if not list(non_blocking_client.get_networks()):
                break
            time.sleep(5)

        remaining_networks = list(non_blocking_client.get_networks())
        if remaining_networks:
            self.fail('Failed to delete networks: %s'
                      % remaining_networks)

        self._remove_namespace(self.namespace)

    def _await_agentop_complete(self, instance_uuid, aop, timeout,
                                description='agent operation'):
        # Poll a single agent operation to completion with its own independent
        # timeout window. Previously test_instance_put_and_get_blob shared one
        # start_time across three sequential operations, so the last and
        # heaviest of them (get-file, which reads, hashes and uploads a blob
        # back to the cluster) was left only whatever budget the earlier
        # operations had not already consumed. Under under-cloud contention
        # that remainder collapsed and get-file "timed out" while still
        # legitimately executing -- the intermittent merge-queue flake.
        #
        # Hoisted here from guest_ci_tests/test_agentops.py because
        # a0cc243ad fixed this bug in that
        # file's copy of test_instance_put_and_get_blob but never in the
        # smoke suite's near-identical copy, which runs on every pull
        # request and kept the flake alive. A shared implementation is what
        # stops a fix from half-landing again. This is also where the
        # terminal-state check lives -- an operation which reaches expired
        # or error now fails immediately instead of burning the rest of its
        # window and then reporting a bare timeout.
        #
        # It sits on BaseNamespacedTestCase rather than beside _await_command
        # on BaseTestCase because it polls as self.test_client, which only
        # the namespaced class creates. Polling as the system client instead
        # would work -- it is admin -- but it would be a different assertion
        # about what a namespaced caller can see, which is not this helper's
        # to make.
        start_time = time.time()
        while aop['state'] != 'complete':
            if aop['state'] in self.AGENT_OPERATION_FAILED_STATES:
                self._raise_agent_operation_failure(
                    instance_uuid, description, aop,
                    f"agent operation {aop['uuid']} for {description} "
                    f"finished in state {aop['state']} instead of "
                    'completing')

            if time.time() - start_time > timeout:
                self._raise_agent_operation_failure(
                    instance_uuid, description, aop,
                    f"agent operation {aop['uuid']} for {description} was "
                    f"still in state {aop['state']} after {timeout} "
                    'seconds')

            time.sleep(5)
            aop = self.test_client.get_agent_operation(aop['uuid'])

        return aop

    def _await_agentop_state(self, instance_uuid, aop, states, timeout,
                             description):
        """Poll one agent operation until it reaches one of states.

        _await_agentop_complete() above only knows how to wait for success,
        which is what most of the suite wants. The timing and dependency
        tests wait for failures they induced on purpose -- an operation
        expired on its deadline, or aborted because something it depended on
        failed -- so they need a version which is told which states count as
        arrival.

        Hoisted here, like the waiter above, once there were two callers.
        The timing tests had the only copy and said in as many words that
        base.py is where a helper with one caller goes to be copied later;
        the dependency tests then copied it, which is the moment to stop.

        Reaching some *other* terminal state fails immediately rather than
        burning the rest of the window, and every failure routes through
        _raise_agent_operation_failure() so it prints the operation and the
        instance's recent events. That matters because the external view
        carries only the machine readable reason -- expiry_reason, or
        dependency_failure -- while the prose version, and the audit of an
        expiry or a cascade against the instance, are events. An operation
        which failed for a reason its test did not expect is legible there
        and nowhere else.
        """
        terminal = tuple(self.AGENT_OPERATION_FAILED_STATES) + ('complete',)
        wanted = ', '.join(states)
        start_time = time.time()

        while aop['state'] not in states:
            if aop['state'] in terminal:
                self._raise_agent_operation_failure(
                    instance_uuid, description, aop,
                    f"agent operation {aop['uuid']} for {description} "
                    f"finished in state {aop['state']}, but this test "
                    f'expected it to reach one of {wanted}')

            if time.time() - start_time > timeout:
                self._raise_agent_operation_failure(
                    instance_uuid, description, aop,
                    f"agent operation {aop['uuid']} for {description} was "
                    f"still in state {aop['state']} after {timeout} seconds "
                    f'without reaching one of {wanted}')

            time.sleep(5)
            aop = self.test_client.get_agent_operation(aop['uuid'])

        return aop


class TestDistroBoots(BaseNamespacedTestCase):
    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([self.net['uuid']])

    def _test_distro_boot(self, base_image):
        inst = self.create_instance(
            base_image.replace(':', '-').replace('.', ''), 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base_image,
                    'type': 'disk'
                }
            ], None, None)

        self._await_instance_ready(inst['uuid'])

        ip = self.test_client.get_instance_interfaces(inst['uuid'])[0]['ipv4']
        self._test_ping(inst['uuid'], self.net['uuid'], ip, True)

        self.test_client.delete_instance(inst['uuid'])
        inst_uuids = []
        for i in self.test_client.get_instances():
            inst_uuids.append(i['uuid'])
        self.assertNotIn(inst['uuid'], inst_uuids)
